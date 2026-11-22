"""A write gated by an earlier statement's row count: the row the earlier statement found held its terms.

``activateJob`` deletes the job's row from ``jobsDefined4`` where it is ``assigned`` or ``defined``, and inserts the
job into ``jobsActive4`` only where that ``DELETE`` removed a row::

    job.jobStatus = "activated"
    ...
    self.cur.execute(sql1 + comment, varMap)   # DELETE ... WHERE PandaID=:PandaID AND (jobStatus=:old1 OR ...)
    n = self.cur.rowcount
    if n == 0:
        tmp_log.debug("Job not found to activate")
    else:
        self.cur.execute(sql2 + comment, job.valuesMap())   # INSERT INTO jobsActive4

So the arm writes the job only where its row held ``assigned`` or ``defined``: the gating statement's term on the
column the arm writes is the arm's :attr:`~bamboo.codemap.models.Branch.row_precondition`, as a statement testing the
column it writes gives one.

**The gate.**  A ``DELETE`` or an ``UPDATE`` whose row count a test reads (:mod:`rowcounts`), the write running only
on the side of the test that says the statement changed a row -- inside it, or after an ``if`` whose other side
leaves (``resetJob``'s ``if retD != 1: return``).  Its terms are the ones written on every way it runs; one written
under a test of the function is no gate's, since the statement may run without it.

**The same row.**  The gate names its row by a value its key's bind is filled with, and the arm's object is that row's
when the value is the object's own attribute of that name (``job.PandaID``), or the value the statement whose rows
filled the object was keyed by (``resetJob`` makes ``job`` from the row it selects by ``pandaID``, then deletes by
``pandaID``: the object's :class:`~bamboo.codemap.models.WriteFrom` says which statement's rows filled it).
"""

from __future__ import annotations

import ast
import re
from typing import NamedTuple, Optional, Sequence, cast

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, values
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import (
    KEY_ROWS,
    ROWS_ONE,
    ROWS_SOME,
    JunctionNode,
    SourceModule,
    WriteFrom,
)
from bamboo.codemap.panda import rowcounts, sql, sqltext
from bamboo.codemap.panda.attribution import SpecAttributor
from bamboo.codemap.panda.recognizers import sqlwrite
from bamboo.codemap.pathcond import (
    attach_parents,
    functions_with_owner,
    path_condition,
    site_of,
    targets_of,
)

#: What a side of a row-count test says where the statement changed a row.
_CHANGED = frozenset({ROWS_SOME, ROWS_ONE})

#: A term naming a column equal to a bind: ``PandaID=:PandaID``, ``tabT.jediTaskID = :jediTaskID``.
_KEY_TERM = re.compile(r"\b(\w+)\s*=\s*(:\w+)")


class _Gate(NamedTuple):
    """A statement whose row count a test reads, and the side of the test that runs where it changed a row."""

    run: sql.Execution
    test: ast.expr
    keeps: bool
    #: ``{column: the term as the SQL slice settles it}`` of its ``WHERE``, each written on every way it runs
    terms: dict[str, str]
    #: ``{column, lower case: the value its bind is filled with, spelled}`` of each key term of one value
    keys: dict[str, str]


def attach(
    junctions: list[JunctionNode],
    modules: list[SourceModule],
    attributor: SpecAttributor,
    write_froms: Sequence[WriteFrom] = (),
) -> int:
    """Give each arm whose write runs only where a gate changed the arm's object's row the gate's term on the arm's
    column.  Returns the branches given one."""
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)
    filled: dict[tuple[str, int, str], set[int]] = {}
    for write in write_froms:
        if write.role != "object":
            continue
        lines = filled.setdefault((write.owner, write.line, write.subject), set())
        for source in write.sources:
            for change in source.changes:
                if change.kind != "row":
                    continue
                lines.update(
                    int(one.name.rpartition("@")[2])
                    for one in change.value
                    if one.kind == KEY_ROWS
                    and one.name.partition(":")[2].rpartition("@")[0] == write.owner
                    and one.name.rpartition("@")[2].isdigit()
                )
    settle = values.resolver(sql._CALLS)
    annotated = 0
    for module in modules:
        attach_parents(module.tree)
        for func, owner in functions_with_owner(module.tree):
            name = f"{module.rel_path}::{calls_mod.def_name(func)}"
            here = by_owner.get(name)
            if not here:
                continue
            runs = list(sql.executions(func))
            gates = [gate for run in runs for gate in _gates(func, run, settle)]
            if not gates:
                continue
            annotated += _gated_arms(func, owner, name, here, runs, gates, filled, attributor)
    return annotated


def _keys(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> dict[str, str]:
    """``{column, lower case: the value spelled}`` of each term of *run* equating a column to a bind filled with one
    value."""
    found: dict[str, str] = {}
    if run.varmap is None:
        return found
    for column, bind in _KEY_TERM.findall(run.sql):
        filled = sql.bound_values(func, run.varmap, bind, run.window, at=run)
        if len(filled) == 1:
            found.setdefault(column.lower(), ast.unparse(filled[0].value))
    return found


def _gates(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, settle) -> list[_Gate]:
    """The gates *run* makes: one per side of a test of its row count saying it changed a row, where it is a
    ``DELETE`` or an ``UPDATE``."""
    verb = run.sql.lstrip().split(None, 1)[0].upper() if run.sql.strip() else ""
    if verb not in ("DELETE", "UPDATE"):
        return []
    tested = rowcounts.tests_of(func, run.call)
    if not tested:
        return []
    read = sqltext.where_terms(run.sql, deletes=True)
    if not read:
        return []
    execute = site_of(run.call)
    running = set(path_condition(execute)) if isinstance(execute, ast.stmt) else set()
    terms: dict[str, str] = {}
    for column, (raw, spans) in read.items():
        ways = [way for begin, finish, way in run.pieces if any(begin < end and start < finish for start, end in spans)]
        if not ways or any(
            (tests := sqlwrite._tests_on_way(func, way)) is None or any(test not in running for test in tests)
            for way in ways
        ):
            continue
        settled, _done = sql.settled_precondition(" ".join(raw.split()), func, run.varmap, run.window, settle, at=run)
        terms[column] = settled
    if not terms:
        return []
    keys = _keys(func, run)
    found = []
    for node, body, other in tested:
        for keeps, says in ((True, body), (False, other)):
            if says in _CHANGED:
                found.append(_Gate(run, node.test, keeps, terms, keys))
    return found


def _gated_arms(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    name: str,
    here: list[JunctionNode],
    runs: list[sql.Execution],
    gates: list[_Gate],
    filled: dict[tuple[str, int, str], set[int]],
    attributor: SpecAttributor,
) -> int:
    """The arms of *here* whose writes the *gates* let run, given the gate's term on their column."""
    statements: dict[int, ast.stmt] = {}
    for node in walk(func):
        if isinstance(node, ast.stmt) and node is not func:
            statements.setdefault(node.lineno, node)
    by_line = {run.call.lineno: run for run in runs}
    annotated = 0
    for junction in here:
        spec, _, column = junction.subject.rpartition(".")
        if not any(column.lower() in {written.lower() for written in gate.terms} for gate in gates):
            continue
        for branch in junction.branches:
            statement = statements.get(branch.line or 0)
            target = (
                next((one for one in targets_of(statement) if isinstance(one, ast.Attribute) and one.attr == column), None)
                if statement is not None
                else None
            )
            if target is None or attributor.class_of(target.value, func, owner) != spec:
                continue
            spelled = ast.unparse(target.value)
            # The values the statements whose rows filled the object were keyed by, column by column.
            row_keys: dict[str, set[str]] = {}
            for line in filled.get((name, branch.line or 0, junction.subject), ()):
                if line in by_line:
                    for key, value in _keys(func, by_line[line]).items():
                        row_keys.setdefault(key, set()).add(value)
            said: list[str] = []
            for write in runs:
                if statement not in sqlwrite._fields_at(func, target.value, column, [write.call, *_values_maps(write.call)], spec):
                    continue
                at = site_of(write.call)
                if at is None:
                    continue
                sides = {(id(test), keeps) for test, keeps in pathcond._tests_on(at, func)}
                sides |= {(id(node.test), not leaves) for node, leaves in pathcond.early_exit_ifs(at)}
                for gate in gates:
                    if gate.run is write or (id(gate.test), gate.keeps) not in sides:
                        continue
                    same = any(
                        value.lower() == f"{spelled}.{key}".lower() or value in row_keys.get(key, ())
                        for key, value in gate.keys.items()
                        if key != column.lower()
                    )
                    if not same:
                        continue
                    term = next((one for written, one in gate.terms.items() if written.lower() == column.lower()), None)
                    if term is not None and term not in said:
                        said.append(term)
            missing = [term for term in said if term not in branch.row_precondition]
            if missing:
                branch.row_precondition = sorted([*branch.row_precondition, *missing])
                annotated += 1
    return annotated


def _values_maps(call: ast.Call) -> list[ast.Call]:
    """The ``valuesMap()`` calls among *call*'s arguments: an ``INSERT`` handed ``job.valuesMap()``."""
    return [
        cast(ast.Call, node)
        for argument in (*call.args, *(keyword.value for keyword in call.keywords))
        for node in walk(argument)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "valuesMap"
    ]
