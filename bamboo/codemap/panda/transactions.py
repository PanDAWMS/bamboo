"""Where each function begins and ends its transactions, and the row locks each statement it runs takes.

A row lock is held until the transaction that took it ends.  ``reactivatePendingTasks_JEDI`` begins one at 4694, runs
its select's rows one by one -- each ``UPDATE`` at 4729 locking the task's row -- and commits at 4749, after the last
row: a second pass over the same rows waits at its ``UPDATE`` until the first one commits.  ``UPDATE``, ``DELETE``
and ``MERGE`` lock the rows they change, ``SELECT ... FOR UPDATE`` the rows it picks; each waits while another
transaction holds one, unless ``NOWAIT`` makes it fail at once or ``SKIP LOCKED`` passes the rows another holds.

A statement's transaction is read in its function: the ``begin()`` calls it can run after with no commit, rollback or
other begin between, and the commit and rollback calls it can run before with none between (:func:`flow.runs_after`).
A function that runs statements with none of these around them leaves the transaction to its caller --
``checkParentTask_JEDI(..., use_commit=False)`` inside ``reactivatePendingTasks_JEDI``'s.

The statements are read as written, in Oracle's spelling: ``WrappedCursor`` rewrites ``FOR UPDATE NOWAIT`` to ``FOR
UPDATE SKIP LOCKED`` only for a PostgreSQL backend.  A statement run in two texts at one call (``sqlTU`` or ``sqlTO``
at 4729) is one row where both say the same.

A statement stored to run later (:attr:`sql.Execution.deferred`) takes no lock and runs in no transaction where it is
stored: ``insertNewJob``'s ``UPDATE`` of ``T_TASK`` stored at 3563 runs in the transaction of
``bulk_insert_new_jobs``' ``executemany`` at 3732, which runs it.
"""

from __future__ import annotations

import ast
import re
from typing import Callable, Iterable, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import (
    LOCK_NOWAIT,
    LOCK_SKIP_LOCKED,
    LOCK_WAIT,
    FunctionTransactions,
    LockedRun,
    SourceModule,
)
from bamboo.codemap.panda import flow, sql, sqltext

#: The calls that begin, commit and roll back a transaction: ``self.conn.begin()``; ``self._commit()`` or
#: ``self.conn.commit()``; ``self._rollback()`` or ``self.conn.rollback()``.
_BEGIN = frozenset({"begin"})
_COMMIT = frozenset({"_commit", "commit"})
_ROLLBACK = frozenset({"_rollback", "rollback"})

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_FOR_UPDATE = re.compile(r"\bFOR\s+UPDATE\b(?P<rest>.*)$", re.S)
_NOWAIT = re.compile(r"\bNOWAIT\b")
_SKIP_LOCKED = re.compile(r"\bSKIP\s+LOCKED\b")
_WAIT_SECONDS = re.compile(r"\bWAIT\s+(\d+)\b")


def read(
    modules: Iterable[SourceModule], owner_of: Optional[Callable[[ast.AST], Optional[str]]] = None
) -> list[FunctionTransactions]:
    """A :class:`FunctionTransactions` for each function of *modules* that begins, commits or rolls back a
    transaction, or runs a statement taking locks.  *owner_of* names a function as the reach record does; a function
    it does not name is ``file::qualified.name``."""
    found: list[FunctionTransactions] = []
    for module in modules:
        tree = module.tree
        if tree is None:
            continue
        for func, _cls in pathcond.functions_with_owner(tree):
            if getattr(func, "parent", None) is None:
                pathcond.attach_parents(tree)
            one = _function(func)
            if one is None:
                continue
            owner = (owner_of(func) if owner_of is not None else None) or (
                f"{module.rel_path}::{pathcond.qualified_name(func)}"
            )
            found.append(one.model_copy(update={"owner": owner}))
    return found


def _function(func: ast.FunctionDef | ast.AsyncFunctionDef) -> Optional[FunctionTransactions]:
    begins, commits, rollbacks = _ends_of(func)
    ends = [*commits, *rollbacks]
    runs: dict[tuple, LockedRun] = {}
    for execution in sql.executions(func):
        if execution.deferred:
            continue
        verb, tables, lock, seconds = lock_of(execution.reading)
        statement = _statement_of(execution.call)
        if statement is None:
            continue
        began, ended = _around(statement, begins, ends)
        run = LockedRun(
            line=execution.call.lineno,
            verb=verb,
            tables=tables if lock else [],
            lock=lock,
            seconds=seconds,
            begins=began,
            ends=ended,
        )
        runs.setdefault(
            (run.line, run.verb, tuple(run.tables), run.lock, run.seconds, tuple(run.begins), tuple(run.ends)), run
        )
    if not begins and not ends and not any(run.lock for run in runs.values()):
        return None
    return FunctionTransactions(
        owner="",
        begins=sorted({one.lineno for one in begins}),
        commits=sorted({one.lineno for one in commits}),
        rollbacks=sorted({one.lineno for one in rollbacks}),
        runs=sorted(runs.values(), key=lambda run: run.line),
    )


def around(func: ast.FunctionDef | ast.AsyncFunctionDef, statement: ast.stmt) -> tuple[list[int], list[int]]:
    """The transaction *statement* of *func* runs in, as :class:`LockedRun` says a statement's: the ``begin()``
    calls it can run after with no commit, rollback or other begin between, and the commits and rollbacks it can run
    before with none between."""
    begins, commits, rollbacks = _ends_of(func)
    return _around(statement, begins, [*commits, *rollbacks])


def _around(statement: ast.stmt, begins: list[ast.stmt], ends: list[ast.stmt]) -> tuple[list[int], list[int]]:
    began = {
        begin.lineno
        for begin in begins
        if flow.runs_after(begin, statement, [*ends, *(one for one in begins if one is not begin)])
    }
    ended = {
        end.lineno for end in ends if flow.runs_after(statement, end, [*begins, *(one for one in ends if one is not end)])
    }
    return sorted(began), sorted(ended)


def lock_of(text: str) -> tuple[str, list[str], str, Optional[int]]:
    """``(verb, tables, lock, seconds)`` of the statement *text*: what it does, the tables whose rows it locks, how
    it waits for a lock another transaction holds (:data:`bamboo.codemap.models.LOCK_WAIT` and the rest; empty where
    it takes none), and ``WAIT n``'s n."""
    plain = _COMMENT.sub(" ", text).upper()
    for verb, read_tables in (
        ("update", sqltext.updates),
        ("delete", sqltext.deletes),
        ("merge", sqltext.merges),
    ):
        tables = read_tables(text)
        if tables:
            return verb, tables, LOCK_WAIT, None
    if sqltext.creates(text):
        return "insert", [], "", None
    locked = _FOR_UPDATE.search(plain)
    if locked is None:
        return "select", [], "", None
    rest = locked.group("rest")
    tables = sqltext.tables_named(text)
    if _NOWAIT.search(rest):
        return "select", tables, LOCK_NOWAIT, None
    if _SKIP_LOCKED.search(rest):
        return "select", tables, LOCK_SKIP_LOCKED, None
    seconds = _WAIT_SECONDS.search(rest)
    return "select", tables, LOCK_WAIT, int(seconds.group(1)) if seconds else None


#: The handler types catching every exception a ``raise`` of the function's own may throw.
_CATCH_ALL = frozenset({"Exception", "BaseException"})


def rolled_back_raises(func: ast.AST) -> frozenset[int]:
    """The ``id`` of each ``raise`` of *func*'s own whose exception the innermost ``try`` holding it in its body
    catches with a handler catching every exception -- its first handler -- that rolls the transaction back and
    commits nothing, nor does the ``try``'s ``finally``: a way ending there leaves no write of the transaction
    standing.  resetDefinedJob's ``raise RuntimeError("Not found for SELECT")`` after its UPDATE, caught by ``except
    Exception:`` running ``self._rollback()``."""
    _begins, commits, rollbacks = _ends_of(func)
    found: set[int] = set()
    for node in walk(func):
        if not isinstance(node, ast.Raise) or pathcond.enclosing_function(node) is not func:
            continue
        child: ast.AST = node
        holder: Optional[ast.Try] = None
        for up in pathcond.ancestors(node):
            if up is func:
                break
            if isinstance(up, ast.Try) and any(one is child for one in up.body):
                holder = up
                break
            child = up
        if holder is None or not holder.handlers:
            continue
        first = holder.handlers[0]
        if first.type is not None and not (isinstance(first.type, ast.Name) and first.type.id in _CATCH_ALL):
            continue
        handled = {id(one) for one in walk(first)}
        closing = {id(one) for part in holder.finalbody for one in walk(part)}
        if any(id(one) in handled for one in rollbacks) and not any(
            id(one) in handled or id(one) in closing for one in commits
        ):
            found.add(id(node))
    return frozenset(found)


def commit_statements(func: ast.AST) -> list[ast.stmt]:
    """The statements of *func*'s own body calling a commit: ``self._commit()``, ``self.conn.commit()``."""
    return _ends_of(func)[1]


def _ends_of(func: ast.AST) -> tuple[list[ast.stmt], list[ast.stmt], list[ast.stmt]]:
    """The statements of *func*'s own body calling ``begin()`` on a connection, a commit, and a rollback."""
    begins: list[ast.stmt] = []
    commits: list[ast.stmt] = []
    rollbacks: list[ast.stmt] = []
    for node in walk(func):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if pathcond.enclosing_function(node) is not func:
            continue
        name, receiver = node.func.attr, node.func.value
        held = (
            begins
            if name in _BEGIN and _is_connection(receiver)
            else commits
            if name in _COMMIT and (_is_connection(receiver) or _is_self(receiver))
            else rollbacks
            if name in _ROLLBACK and (_is_connection(receiver) or _is_self(receiver))
            else None
        )
        statement = _statement_of(node)
        if held is not None and statement is not None and all(statement is not one for one in held):
            held.append(statement)
    return begins, commits, rollbacks


def _is_connection(receiver: ast.expr) -> bool:
    """``conn``, ``self.conn``, ``proxy.conn``: a name or attribute called ``conn``."""
    return (isinstance(receiver, ast.Name) and receiver.id == "conn") or (
        isinstance(receiver, ast.Attribute) and receiver.attr == "conn"
    )


def _is_self(receiver: ast.expr) -> bool:
    return isinstance(receiver, ast.Name) and receiver.id == "self"


def _statement_of(node: ast.AST) -> Optional[ast.stmt]:
    if isinstance(node, ast.stmt):
        return node
    return next((one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None)
