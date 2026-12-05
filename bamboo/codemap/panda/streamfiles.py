"""The file a process's stdout or stderr lands in, where a service template of the corpus starts it with a redirect.

A logger with a ``StreamHandler`` writes to the process's stream (:attr:`PrintStatement.log_streams`); which file that
is, the code does not say -- the template starting the process does: the daemon master's systemd unit runs
``python -u .../pandaserver/daemons/master_systemd.py >> /var/log/panda/panda_daemon_stdout.log 2>> ...``, its init.d
script ``$PROGNAME --pidfile $PIDFILE >> $LOGSTDOUT 2>> $LOGSTDERR`` with the variables set above.  :func:`redirects`
reads each template under the source root's ``templates`` as shell, a line at a time; :func:`attach` places a stream
print of each process an entry so started runs in the file its stream goes to.

The process is the functions the entry module's own body calls or hands on (the roots: the map's records leave a
module's body out, here it only says where the process starts), every function the reach graph reaches from them --
a thread, and a child process started or forked, inherit the descriptors 0-2 -- and the functions a module dispatch
in one of them can run (:class:`ModuleDispatch`).  Nothing where the map is built from an installed distribution:
the templates are not in the packages.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional

from bamboo.codemap import reach
from bamboo.codemap.calls import Calls, Target, def_ids
from bamboo.codemap.models import (
    MODULE_BODY,
    FunctionPrintsNode,
    ModuleDispatch,
    ProcessEnd,
    SourceModule,
    StreamRedirect,
)

TEMPLATES = "templates"
STDOUT = "stdout"
STDERR = "stderr"

#: ``NAME='value'``, ``NAME="value"`` or ``NAME=value`` alone on its line.
_ASSIGN = re.compile(r"""^\s*(?:export\s+)?([A-Za-z_]\w*)=(?:'([^']*)'|"([^"]*)"|([^\s'";]*))\s*(?:#.*)?$""")
_VARIABLE = re.compile(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)")
#: The interpreter run on a script: ``python``, ``python3.11``, with its options.
_SCRIPT = re.compile(r"\bpython[\d.]*(?:\s+-\w+)*\s+(\S+?\.py)(?=[\s'\"]|$)")
#: Where the command running the script ends: a pipe, a list operator, a background ``&``, the closing quote of
#: ``sh -c '...'``.
_COMMAND_END = re.compile(r"\|\|?|;|&&|(?<![>&\d])&(?![>&\d])|'|\"")
#: ``>> T``, ``> T``, ``2>> T``, ``2> T``; ``2>&1`` and ``>&2`` send a stream to another stream, not a file.
_REDIRECT = re.compile(r"(?<![\w&>])(2)?>>?\s*(&\d|[^\s'\"|;&>]+)")


def redirects(source_root: Optional[Path], modules: list[SourceModule]) -> list[StreamRedirect]:
    """Every template line under *source_root*'s ``templates`` running a corpus script with its stdout or stderr sent
    to a file (:class:`StreamRedirect`), the script and the file read through the variables the template sets once."""
    if source_root is None:
        return []
    root = Path(source_root).expanduser().resolve()
    files = sorted(module.rel_path for module in modules)
    found: list[StreamRedirect] = []
    for path in sorted((root / TEMPLATES).rglob("*")) if (root / TEMPLATES).is_dir() else []:
        if not path.is_file():
            continue
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        found.extend(_read(path.relative_to(root).as_posix(), lines, files))
    return found


def _read(template: str, lines: list[str], files: list[str]) -> list[StreamRedirect]:
    assigned: dict[str, list[tuple[int, str]]] = {}
    for number, text in enumerate(lines, 1):
        held = _ASSIGN.match(text)
        if held:
            value = next(one for one in held.groups()[1:] if one is not None)
            assigned.setdefault(held.group(1), []).append((number, value))
    once = {name: values[0] for name, values in assigned.items() if len(values) == 1}
    found: list[StreamRedirect] = []
    for number, text in enumerate(lines, 1):
        if text.lstrip().startswith("#") or _ASSIGN.match(text):
            continue
        expanded, used = _expanded(text, once)
        script = _SCRIPT.search(expanded)
        entry = _entry(script.group(1), files) if script else None
        if script is None or entry is None:
            continue
        rest = expanded[script.end():]
        end = _COMMAND_END.search(rest)
        for redirect in _REDIRECT.finditer(rest[: end.start()] if end else rest):
            target = redirect.group(2)
            if target.startswith("&") or "$" in target:
                continue
            target_used = sorted(line for name, line in used if name in _named(text, redirect, once))
            found.append(
                StreamRedirect(
                    template=template,
                    line=number,
                    entry=entry,
                    stream=STDERR if redirect.group(1) else STDOUT,
                    file=PurePosixPath(target).name,
                    path=target,
                    at=sorted({*target_used, *(line for name, line in used if name in _script_names(text, once))}),
                )
            )
    return found


def _expanded(text: str, once: dict[str, tuple[int, str]]) -> tuple[str, list[tuple[str, int]]]:
    """*text* with each variable set once replaced by its value, and the (name, line) of each replaced."""
    used: list[tuple[str, int]] = []

    def value(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name not in once:
            return match.group(0)
        used.append((name, once[name][0]))
        return once[name][1]

    for _ in range(3):
        expanded = _VARIABLE.sub(value, text)
        if expanded == text:
            break
        text = expanded
    return text, used


def _named(text: str, redirect: re.Match[str], once: dict[str, tuple[int, str]]) -> set[str]:
    """The variables the line spells where *redirect*'s target stands (a target given through ``$NAME``)."""
    return {name for name in _spelled(text) if name in once and once[name][1] == redirect.group(2)}


def _script_names(text: str, once: dict[str, tuple[int, str]]) -> set[str]:
    """The variables the line spells whose value runs the script."""
    return {name for name in _spelled(text) if name in once and _SCRIPT.search(once[name][1])}


def _spelled(text: str) -> list[str]:
    return [one.group(1) or one.group(2) for one in _VARIABLE.finditer(text)]


def _entry(script: str, files: list[str]) -> Optional[str]:
    """The corpus file *script* names: the longest of *files* its path ends with, at a ``/``."""
    held = [file for file in files if script == file or script.endswith("/" + file)]
    return max(held, key=len) if held else None


def attach(
    function_prints: list[FunctionPrintsNode],
    found: list[StreamRedirect],
    calls: Calls,
    record: reach.ReachGraph,
    dispatches: Iterable[ModuleDispatch] = (),
) -> int:
    """Add to each stream print of a process a template starts the file its stream is sent to
    (:attr:`PrintStatement.log_files`, :attr:`PrintStatement.log_files_from`); the number of prints placed."""
    by_entry: dict[str, list[StreamRedirect]] = {}
    for one in found:
        by_entry.setdefault(one.entry, []).append(one)
    dispatches = list(dispatches)
    placed: set[tuple[str, int]] = set()
    for entry, its in sorted(by_entry.items()):
        process = _process(entry, calls, record, dispatches)
        for node in function_prints:
            if node.owner not in process:
                continue
            touched = False
            for statement in node.statements or []:
                for redirect in its:
                    if redirect.stream not in statement.log_streams:
                        continue
                    statement.log_files = sorted({*statement.log_files, redirect.file})
                    said = f"{redirect.template}:{redirect.line}"
                    statement.log_files_from = sorted({*statement.log_files_from, said})
                    placed.add((node.owner, statement.line))
                    touched = True
            if touched:
                node.log_files = sorted({file for statement in node.statements or [] for file in statement.log_files})
    return len(placed)


#: :attr:`UncaughtRow.premises` of a row placed in a redirect's file.
PREMISE_INHERITED = "a started process writes to the stderr it inherits from the process starting it"


def attach_uncaught(
    ends: list[ProcessEnd],
    found: list[StreamRedirect],
    calls: Calls,
    record: reach.ReachGraph,
    dispatches: Iterable[ModuleDispatch] = (),
) -> int:
    """Add to each uncaught row of a process's end (:attr:`ProcessEnd.uncaught_rows`) the files its stderr is sent
    to: each stderr redirect whose entry's process runs the start's owner -- the process the start's process inherits
    its stderr from; the number of rows placed."""
    rows = [(end.start.rpartition(":")[0], row) for end in ends for row in end.uncaught_rows]
    by_entry: dict[str, list[StreamRedirect]] = {}
    for one in found:
        if one.stream == "stderr":
            by_entry.setdefault(one.entry, []).append(one)
    dispatches = list(dispatches)
    placed: set[int] = set()
    for entry, its in sorted(by_entry.items()) if rows else ():
        process = _process(entry, calls, record, dispatches)
        for owner, row in rows:
            if owner not in process:
                continue
            row.files = sorted({*row.files, *(redirect.file for redirect in its)})
            row.files_from = sorted({*row.files_from, *(f"{redirect.template}:{redirect.line}" for redirect in its)})
            if PREMISE_INHERITED not in row.premises:
                row.premises.append(PREMISE_INHERITED)
            placed.add(id(row))
    return len(placed)


def _process(
    entry: str,
    calls: Calls,
    record: reach.ReachGraph,
    dispatches: list[ModuleDispatch],
    roots: Iterable[str] = (),
) -> set[str]:
    """``<file>::<id>`` of every function a process running *entry* as its script runs, with *roots* -- the functions
    its own routing runs by name (the server's endpoints) --, and the script's own body, ``<entry>::<module>``.  A
    request sent over HTTP (:data:`reach.HOW_SENT`) runs in the server's process, not the sender's:
    ``Client.reassign_jobs`` in a JEDI knight does not run ``job_api.reassign`` there.  Another module's body runs
    where the module is imported, which the record does not say: not counted."""
    tree = calls.types.tree(entry)
    if not isinstance(tree, ast.Module):
        return set()
    ids: dict[str, dict[int, str]] = {}
    queue: list[str] = []
    for node in _module_body_nodes(tree):
        if not isinstance(node, ast.Call):
            continue
        targets: list[Target] = list(calls.callees(entry, tree, node).targets)
        for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
            targets.extend(calls.named_callables(entry, tree, argument))
        for target in targets:
            spelled = _spelled_id(calls, ids, target)
            if spelled is not None:
                queue.append(spelled)
    queue.extend(roots)
    seen: set[str] = {f"{entry}::{MODULE_BODY}"}
    runs: dict[str, list[str]] = {}
    for one in dispatches:
        runs.setdefault(one.owner, []).extend(one.candidates)
    while queue:
        owner = queue.pop()
        if owner in seen:
            continue
        seen.add(owner)
        row = record.rows.get(owner)
        queue.extend(call.to for call in (row.calls if row is not None else []) if call.how != reach.HOW_SENT)
        queue.extend(runs.get(owner, []))
    return seen


def _module_body_nodes(tree: ast.Module) -> Iterable[ast.AST]:
    """The nodes of *tree*'s own body: not inside a function, a lambda or a class."""
    stack: list[ast.AST] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _spelled_id(calls: Calls, ids: dict[str, dict[int, str]], target: Target) -> Optional[str]:
    held = ids.get(target.file)
    if held is None:
        tree = calls.types.tree(target.file)
        held = ids[target.file] = def_ids(tree) if tree is not None else {}
    one = held.get(id(target.func))
    return None if one is None else f"{target.file}::{one}"
