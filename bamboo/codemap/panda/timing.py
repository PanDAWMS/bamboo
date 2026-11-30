"""The prints that time a statement's run: a print a reader can take the time of a read site's ``execute`` from.

TCM.reactivatePendingTasks_JEDI prints ``start`` at 4663 and runs its select at 4695; between them the function only
builds the statement's text and map, reads the clock and starts the transaction.  The line's time is then the
select's start, give or take what :attr:`TimedBy.between` names (a driver's ``begin`` may wait on the database): the
select's own run prints nothing.  A print times the run where

- it is before the ``execute`` and every way from the function's entry to the ``execute`` passes it (it is a statement
  of a block holding the ``execute`` or a statement holding it, before that one), or right after the fetch the same
  way round (every way from the fetch to the print);
- no loop holds the ``execute`` that does not hold the print too (each turn's run would have no print of its own);
- no call on a way between them but a builtin, a builtin container's or text's method, a computing or time module's
  function, ``naive_utcnow``, another print, and the driver's ``begin`` -- the last three named in
  :attr:`TimedBy.between` with any module function, so a reader weighs what ran between.  Any other call refuses.
"""

from __future__ import annotations

import ast
import builtins
from typing import NamedTuple, Optional, Sequence

from bamboo.codemap import callfacts
from bamboo.codemap.models import ReadSiteNode, SourceModule, TimedBy
from bamboo.codemap.pathcond import attach_parents

#: Modules whose functions compute a value and wait on nothing.
_TIME_MODULES = frozenset({"datetime", "time", "calendar"}) | callfacts.COMPUTING_MODULES
#: Methods of the builtin containers and of text: they wait on nothing.
_PURE_METHODS = frozenset(name for _type, name in callfacts.BUILTIN_METHODS) | frozenset(
    name for name in dir(str) if not name.startswith("_")
)
#: Functions of the corpus that only read the clock.
_CLOCKS = frozenset({"naive_utcnow"})
#: The driver's call starting a transaction: no statement runs (named where it stands between).
_BEGIN = "begin"
#: The builtins that may wait: a file, the console.
_WAITING_BUILTINS = frozenset({"open", "input", "print", "exec", "eval", "__import__", "breakpoint"})
#: The calls that run or fetch a statement.
_RUNS = frozenset({"execute", "executemany", "fetchall", "fetchone", "fetchmany"})


class Timing(NamedTuple):
    """A print timing a run: its statement, ``before`` or ``after``, and the calls named between."""

    line: int
    where: str
    between: tuple[str, ...]


def attach(read_sites: Sequence[ReadSiteNode], modules: Sequence[SourceModule]) -> int:
    """Fill each read site's :attr:`~bamboo.codemap.models.ReadSiteNode.timed_by`; returns how many have a print."""
    trees = {module.rel_path: module.tree for module in modules}
    parented: set[str] = set()
    # Each file's method calls by line, walked once: a read site asks for the calls on its run's line.
    by_line: dict[str, dict[int, list[ast.Call]]] = {}
    found = 0
    for site in read_sites:
        file = site.owner.partition("::")[0]
        tree = trees.get(file)
        line = site.name.rpartition("@")[2]
        if tree is None or not line.isdigit():
            continue
        if file not in parented:
            attach_parents(tree)
            parented.add(file)
            lines: dict[int, list[ast.Call]] = {}
            for one in ast.walk(tree):
                if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute):
                    lines.setdefault(one.lineno, []).append(one)
            by_line[file] = lines
        run = _run_at(by_line[file].get(int(line), []))
        if run is None:
            continue
        site.timed_by = [
            TimedBy(line=one.line, where=one.where, between=list(one.between)) for one in timed_by(run, _fetch_after(run))
        ]
        found += bool(site.timed_by)
    return found


def _run_at(calls: list[ast.Call]) -> Optional[ast.Call]:
    """Of the method *calls* on a run's line, the one running the statement: ``execute``, else the outermost that is
    no text, container or logging method (a wrapper's: ``self.querySQLS(sql, varMap)``)."""
    for one in calls:
        if one.func.attr in ("execute", "executemany"):  # type: ignore[attr-defined]
            return one
    wrappers = [
        one
        for one in calls
        if one.func.attr not in _PURE_METHODS and one.func.attr not in callfacts.LOG_METHODS  # type: ignore[attr-defined]
    ]
    return min(wrappers, key=lambda one: one.col_offset) if wrappers else None


def _fetch_after(run: ast.Call) -> Optional[ast.stmt]:
    """The statement right after *run*'s in its block where it fetches the rows; ``None`` otherwise."""
    statement = _statement_of(run)
    parent = getattr(statement, "parent", None)
    block = _block_of(parent, statement) if parent is not None and statement is not None else None
    if block is None or statement is None or block.index(statement) + 1 >= len(block):
        return None
    following = block[block.index(statement) + 1]
    fetches = any(
        isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr.startswith("fetch")
        for one in ast.walk(following)
    )
    return following if fetches else None


def timed_by(run: ast.Call, fetch: Optional[ast.stmt] = None) -> list[Timing]:
    """The prints of *func* timing the run of *run* (an ``execute``): the last before it, and the first after
    *fetch* (the statement fetching its rows; the run's own statement where none), each where the module's rules
    hold."""
    found: list[Timing] = []
    statement = _statement_of(run)
    if statement is None:
        return found
    before = _before(statement)
    if before is not None:
        found.append(before)
    after = _after(fetch if fetch is not None else statement)
    if after is not None:
        found.append(after)
    return found


def _before(statement: ast.stmt) -> Optional[Timing]:
    """The last print before *statement* on every way to it, with only calls that cannot wait between: back through
    the block holding it, then the block holding that block's statement, up to the function's body -- not out of a
    loop's body (the print would not be each turn's), a handler or a ``try``'s ``else`` / ``finally`` (their ways come
    through the ``try`` body)."""
    between: list[str] = []
    here: ast.stmt = statement
    while True:
        parent = getattr(here, "parent", None)
        block = _block_of(parent, here) if parent is not None else None
        if block is None or parent is None:
            return None
        timing = _scan_back(block, block.index(here), between)
        if isinstance(timing, Timing):
            return timing
        if timing is _REFUSED or isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ExceptHandler)):
            return None
        if isinstance(parent, (ast.For, ast.AsyncFor, ast.While)) and block is parent.body:
            return None
        if isinstance(parent, ast.Try) and block is not parent.body:
            return None
        if not isinstance(parent, ast.stmt) or not _header_waits_not(parent, between):
            return None
        here = parent


def _after(statement: ast.stmt) -> Optional[Timing]:
    """The first print after *statement* that every way from it passes before anything that can wait: a statement of
    the block holding it, after it, with only calls that cannot wait between."""
    parent = getattr(statement, "parent", None)
    block = _block_of(parent, statement) if parent is not None else None
    if block is None:
        return None
    between: list[str] = []
    for one in block[block.index(statement) + 1 :]:
        if _is_print(one):
            return Timing(one.lineno, "after", tuple(between))
        if isinstance(one, (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.Return, ast.Raise, ast.Break, ast.Continue)):
            return None
        if not _calls_wait_not(one, between):
            return None
    return None


class _Refused:
    pass


_REFUSED = _Refused()


def _scan_back(block: list[ast.stmt], end: int, between: list[str]):
    """Back from *block*'s statement *end*: the last print, a :class:`Timing`; :data:`_REFUSED` where a statement
    between can wait; ``None`` where the block's start is reached first."""
    for one in reversed(block[:end]):
        if _is_print(one):
            return Timing(one.lineno, "before", tuple(dict.fromkeys(between)))
        here: list[str] = []
        if not _calls_wait_not(one, here):
            return _REFUSED
        between[:0] = here  # in the order they run
    return None


def _block_of(parent: ast.AST, child: ast.AST) -> Optional[list[ast.stmt]]:
    for field in ("body", "orelse", "finalbody", "handlers"):
        block = getattr(parent, field, None)
        if isinstance(block, list) and child in block:
            return block  # type: ignore[return-value]
    return None


def _header_waits_not(parent: ast.AST, between: list[str]) -> bool:
    """Whether what *parent* runs before *child*'s block -- an ``if``'s test, a ``with``'s items, a loop's iterable --
    cannot wait (and an ``else`` of an ``if``: its test ran)."""
    parts: list[ast.AST] = []
    if isinstance(parent, (ast.If, ast.While)):
        parts.append(parent.test)
    elif isinstance(parent, (ast.With, ast.AsyncWith)):
        parts.extend(item.context_expr for item in parent.items)
    elif isinstance(parent, (ast.For, ast.AsyncFor)):
        parts.append(parent.iter)
    here: list[str] = []
    if not all(_calls_wait_not(part, here) for part in parts):
        return False
    between[:0] = here
    return True


def _is_print(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr in callfacts.LOG_METHODS
    )


def _calls_wait_not(node: ast.AST, between: list[str]) -> bool:
    """Whether every call in *node* cannot wait; the ones a reader should see are added to *between*."""
    for call in ast.walk(node):
        if isinstance(call, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return False
        if not isinstance(call, ast.Call):
            continue
        called = call.func
        if isinstance(called, ast.Name):
            if called.id in _CLOCKS:
                between.append(called.id)
                continue
            if hasattr(builtins, called.id) and called.id not in _WAITING_BUILTINS:
                continue
            return False
        if not isinstance(called, ast.Attribute):
            return False
        root = called.value
        while isinstance(root, ast.Attribute):
            root = root.value
        spelled = ast.unparse(called)
        if called.attr in _RUNS:
            return False
        if called.attr == _BEGIN and spelled.endswith("conn.begin"):
            between.append(spelled)
            continue
        if isinstance(root, ast.Name) and root.id in _TIME_MODULES:
            between.append(spelled)
            continue
        if called.attr in callfacts.LOG_METHODS:
            between.append(spelled)
            continue
        if called.attr in _PURE_METHODS and not (isinstance(root, ast.Name) and root.id == "self"):
            continue
        return False
    return True


def _statement_of(node: ast.AST) -> Optional[ast.stmt]:
    here: Optional[ast.AST] = node
    while here is not None and not isinstance(here, ast.stmt):
        here = getattr(here, "parent", None)
    return here
