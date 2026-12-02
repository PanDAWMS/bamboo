"""Files one function writes into a directory and another lists by a pattern holding their names -- a channel
between two processes the calls do not show (:class:`~bamboo.codemap.models.FileChannel`).

``file_server_api.put_file_recovery_request`` writes ``f"{panda_config.cache_dir}/recov.{str(uuid.uuid4())}"`` and
``recover_lost_files_daemon.main`` lists ``panda_config.cache_dir + "/" + prefixEVP + "*"`` (``prefixEVP =
"recov."``) and hands each file to ``RecoverLostFilesCore.main``: the daemon's run starts where the API's ended.

Each side's path is read as pieces (:class:`~bamboo.codemap.models.PathPiece`): the text the code spells, a
configuration value (:data:`callfacts.CONFIGURATION`, spelled through the module's imports), and a hole for anything
else -- a name followed to each of its bindings that can reach the call (in the function, then the functions and the
module around it), each a spelling of its own.  A pair is a channel where both start from one configuration value and
the pattern's text after it matches the written name with each hole standing for any text: a written name that is a
hole there (an uploaded file's own name) is the request's, and no pattern is said to read it.
"""

from __future__ import annotations

import ast
import fnmatch
import re
from typing import TYPE_CHECKING, Iterable, Optional

from bamboo.codemap import callfacts
from bamboo.codemap.calls import def_name, own_nodes
from bamboo.codemap.models import (
    PIECE_CONFIG,
    PIECE_HOLE,
    PIECE_TEXT,
    FileChannel,
    PathPiece,
    SourceModule,
)
from bamboo.codemap.pathcond import bindings, functions_with_owner, reaching_definitions

if TYPE_CHECKING:
    from bamboo.codemap.calls import Types

#: The calls that write a file by a path, and which positional argument the path is: a copy's or a move's target.
WRITE_CALLS = {
    "shutil.copy": 1,
    "shutil.copy2": 1,
    "shutil.copyfile": 1,
    "shutil.move": 1,
    "os.rename": 1,
    "os.replace": 1,
}
#: ``open`` writes a file where its mode holds one of these.
WRITE_MODES = frozenset("wax")
#: The calls that list files by a pattern, their first argument.
LIST_CALLS = frozenset({"glob.glob", "glob.iglob"})
#: How many names deep a path is followed to its bindings, and how many spellings of one path are kept.
_HOPS = 6
_SPELLINGS = 8
#: What a hole of a written name is matched as: no text of a pattern spells it, a wildcard takes it.
_SAMPLE = "\x00"
#: Repeated separators, one in a path.
_SLASHES = re.compile("/+")


def channels(types: "Types", modules: Iterable[SourceModule]) -> list[FileChannel]:
    """Each (writer, reader) pair of the corpus whose paths start from one configuration value and whose pattern holds
    the written name, sorted by reader, then writer."""
    writes: list[tuple[str, str, list[PathPiece]]] = []
    lists: list[tuple[str, str, list[PathPiece]]] = []
    for module in modules:
        file = module.rel_path
        for func, _owner in functions_with_owner(module.tree):
            owner = f"{file}::{def_name(func)}"
            for node in own_nodes(func):
                if not isinstance(node, ast.Call):
                    continue
                write_at, list_at = _write_path(types, file, node), _list_pattern(types, file, node)
                for path, held in ((write_at, writes), (list_at, lists)):
                    if path is not None:
                        for pieces in _spellings(types, file, func, path, _HOPS)[:_SPELLINGS]:
                            held.append((f"{file}:{node.lineno}", owner, pieces))
    found: dict[tuple[str, str], FileChannel] = {}
    for reader, reader_owner, pattern in lists:
        for writer, writer_owner, written in writes:
            matched = _matched(written, pattern)
            if matched is None or (writer, reader) in found:
                continue
            directory, prefix = matched
            found[(writer, reader)] = FileChannel(
                writer=writer,
                writer_owner=writer_owner,
                written=written,
                reader=reader,
                reader_owner=reader_owner,
                pattern=pattern,
                directory=directory,
                prefix=prefix,
            )
    return sorted(found.values(), key=lambda one: (one.reader, one.writer))


def _write_path(types: "Types", file: str, call: ast.Call) -> Optional[ast.expr]:
    """The path *call* writes a file at: ``open``'s first argument under a writing mode, a copy's or a move's target."""
    name = _called(types, file, call.func)
    if name == "open" and call.args:
        mode = call.args[1] if len(call.args) > 1 else next((one.value for one in call.keywords if one.arg == "mode"), None)
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & WRITE_MODES:
            return call.args[0]
        return None
    index = WRITE_CALLS.get(name or "")
    return call.args[index] if index is not None and len(call.args) > index else None


def _list_pattern(types: "Types", file: str, call: ast.Call) -> Optional[ast.expr]:
    """The pattern *call* lists files by, where it is one of :data:`LIST_CALLS`."""
    return call.args[0] if _called(types, file, call.func) in LIST_CALLS and call.args else None


def _called(types: "Types", file: str, func: ast.expr) -> Optional[str]:
    """*func* spelled through *file*'s imports; the builtin ``open`` where the name is no import."""
    if isinstance(func, ast.Name) and func.id == "open" and func.id not in types.imports(file):
        return "open"
    return callfacts.spelled(types, file, func)


def _spellings(types: "Types", file: str, func: ast.AST, node: ast.expr, hops: int) -> list[list[PathPiece]]:
    """*node*'s spellings as pieces, adjacent texts joined: a text, an f-string's pieces, a ``+`` of two, an
    ``os.path.join`` with ``/`` between its arguments, a configuration value, a name's bindings reaching *node* (each a
    spelling); a hole for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [[PathPiece(kind=PIECE_TEXT, text=node.value)]]
    if isinstance(node, ast.JoinedStr):
        parts = [
            _spellings(types, file, func, one.value if isinstance(one, ast.FormattedValue) else one, hops)
            for one in node.values
        ]
        return _joined(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _joined([_spellings(types, file, func, node.left, hops), _spellings(types, file, func, node.right, hops)])
    if isinstance(node, ast.Call) and callfacts.spelled(types, file, node.func) == "os.path.join" and not node.keywords:
        joined: list[list[list[PathPiece]]] = []
        for index, one in enumerate(node.args):
            if index:
                joined.append([[PathPiece(kind=PIECE_TEXT, text="/")]])
            joined.append(_spellings(types, file, func, one, hops))
        return _joined(joined)
    if isinstance(node, ast.Attribute):
        name = callfacts.spelled(types, file, node)
        if name is not None and any(name.startswith(f"{one}.") for one in callfacts.CONFIGURATION):
            return [[PathPiece(kind=PIECE_CONFIG, text=name)]]
    if isinstance(node, ast.Name) and hops > 0:
        bound = _bindings(func, node)
        if bound:
            return [spelled for value in bound for spelled in _spellings(types, file, func, value, hops - 1)]
    return [[PathPiece(kind=PIECE_HOLE, text=ast.unparse(node))]]


def _bindings(func: ast.AST, node: ast.Name) -> list[ast.expr]:
    """The values bound to *node*'s name that can reach it in *func*; where *func* binds it nowhere, those of the
    nearest function around it, else of the module, that binds it -- its own bindings, not those of a function inside
    it.  None where the nearest binding has no value spelled (a loop's target, an unpacking)."""
    if any(not one.nested for one in bindings(func, node.id)):
        return reaching_definitions(func, node.id, node)
    scope = getattr(func, "parent", None)
    while scope is not None:
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            held = [one for one in bindings(scope, node.id) if not one.nested]
            if held:
                if any(one.value is None or one.unpacked for one in held):
                    return []
                return [one.value for one in held if one.value is not None]
        scope = getattr(scope, "parent", None)
    return []


def _joined(parts: list[list[list[PathPiece]]]) -> list[list[PathPiece]]:
    """Every spelling of *parts* in order, one spelling of each, adjacent texts joined; at most :data:`_SPELLINGS`."""
    found: list[list[PathPiece]] = [[]]
    for choices in parts:
        found = [[*one, *choice] for one in found for choice in choices][:_SPELLINGS]
    return [_merged(one) for one in found]


def _merged(pieces: list[PathPiece]) -> list[PathPiece]:
    merged: list[PathPiece] = []
    for one in pieces:
        if merged and one.kind == PIECE_TEXT and merged[-1].kind == PIECE_TEXT:
            merged[-1] = PathPiece(kind=PIECE_TEXT, text=merged[-1].text + one.text)
        else:
            merged.append(one)
    return merged


def _matched(written: list[PathPiece], pattern: list[PathPiece]) -> Optional[tuple[str, str]]:
    """``(the configuration value, the pattern's text before its first wildcard)`` where both start from one
    configuration value, the pattern's text after it spells a name's start (not only ``/``), and it matches the
    written name with each hole any text, repeated ``/`` read as one, as a path does (``"/" + "/workflow."``); else
    ``None``.  A pattern with a hole after the value is not read."""
    if len(written) < 2 or len(pattern) != 2:
        return None
    if written[0].kind != PIECE_CONFIG or written[0] != pattern[0] or pattern[1].kind != PIECE_TEXT:
        return None
    text = _SLASHES.sub("/", pattern[1].text)
    prefix = text[: min((index for index, char in enumerate(text) if char in "*?["), default=len(text))]
    rest = written[1:]
    if not prefix.strip("/") or any(one.kind == PIECE_CONFIG for one in rest):
        return None
    name = _SLASHES.sub("/", "".join(one.text if one.kind == PIECE_TEXT else _SAMPLE for one in rest))
    return (written[0].text, prefix) if fnmatch.fnmatchcase(name, text) else None
