"""The writes of a turn's row a put of the turn's key, or a call handed it, comes after: :class:`PutWrites`.

The querier's KW (HT-pending-late 3): getTasksToExecCommand_JEDI puts each task it hands back into ``retTaskIDs``
at 4529, keyed by the turn's ``jediTaskID``, only after 4487's ``UPDATE`` of that task's ``JEDI_Tasks`` row set its
status to ``toretry`` / ``toincexec``: every way to the put passes the ``UPDATE``, and the put waits on its count
(``if nRow != 1: toSkip = True``, the put under ``if not toSkip:``).  A reader of what the caller is handed -- a
command taken up by TaskCommando 311 -- reads that the task's row already moved, and that 4514's record wrote the
history row of the move.

Per function with a write keyed by a name a ``for`` binds (:attr:`ReachNode.writes`, the key's path that binding's):

* a **put** of the turn's key into a container the function returns, directly or one loop hop (a container a loop
  walks whose turn puts into a returned one): ``ret[key] = ...``, ``ret.append(...)`` / ``ret.add(...)`` of a value
  naming the key;
* a **call** handed the turn's key, whose callee the reach rows place (:attr:`ReachNode.call_bindings`) -- not one into
  a history writer (:func:`bamboo.codemap.panda.runs.history_writers`): those are the records, which the history
  pairs hold.

Each earlier write is a statement of the same turn writing a row keyed by the turn's key, before the place on every
way of the turn -- read two ways, as neither reads every case: :func:`bamboo.codemap.panda.flow.passes_before` (a
``for`` over a non-empty display runs a turn: updateRelatedEventServiceJobs' ``for tableName in [...]``), else the
flag walk from the turn's first statement with the write a stop (:func:`bamboo.codemap.pathcond.flag_reaches`: a test
its flags decide walks one arm -- 4529's way skipping 4487 sets ``sync_action_only = True``, which 4528 tests).  Every
write keyed by the key is kept, with its table and its keys: which of them name the turn's row and which others under
it (``JEDI_Datasets`` by ``jediTaskID`` and ``datasetID``) needs the schema, and is the reader's.

Each write is read alone: writes on alternative arms, each on some ways only, give none.  undoPreassignedTasks_JEDI
runs one of two ``UPDATE`` texts of the task's row (``if force:`` 5019, else 5023) and puts the task at 5028 under
``if nRow == 1:``; every way passes one of them, neither alone, and the put has no record -- which is not that no
write came before it.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from typing import TYPE_CHECKING, NamedTuple, Optional

from bamboo.codemap import calls as C
from bamboo.codemap import pathcond
from bamboo.codemap.models import (
    HISTORY_AFTER,
    HISTORY_ROW_SAME,
    DbWrite,
    EarlierWrite,
    MapFragment,
    PutTie,
    PutWrites,
    WriteArm,
)
from bamboo.codemap.panda import flow, heldfrom, rowcounts

if TYPE_CHECKING:
    from bamboo.codemap.panda.runs import _Reader

#: The methods putting a value into a container they are called on.
_PUTS = frozenset({"append", "add"})
#: The views a loop walks a container by.
_VIEWS = frozenset({"items", "keys", "values"})
#: The calls that run a statement.
_RUNS = frozenset({"execute", "executemany"})
#: A path a write's value or key is read from: a name, at the line of the binding it holds.
_PATH = re.compile(r"([A-Za-z_]\w*)(?:@(\d+))?")


def attach(fragment: MapFragment, reader: "_Reader") -> int:
    """Set :attr:`MapFragment.put_writes` from the reach rows, the junctions' history pairs and the key froms, read
    after :func:`bamboo.codemap.panda.runs.attach` with its *reader* (its functions and history writers).  Returns how
    many places have an earlier write."""
    # By file and line: a line is one function's, whichever way an owner spells it.
    recorded: dict[tuple[str, int], set[int]] = defaultdict(set)
    for junction in fragment.junctions:
        for branch in junction.branches:
            for pair in branch.history or []:
                if pair.level == 0 and pair.row == HISTORY_ROW_SAME and pair.order == HISTORY_AFTER:
                    for line in (branch.line, *branch.other_lines):
                        if line is not None:
                            recorded[(junction.owner.partition("::")[0], line)].add(pair.call)
    arms: dict[tuple[str, int], set[int]] = defaultdict(set)
    for key_from in fragment.key_froms:
        if not key_from.reads:
            for lines in key_from.writes.values():
                arms[(key_from.owner.partition("::")[0], key_from.statement)].update(lines)
    found: list[PutWrites] = []
    for row in fragment.reach_graph:
        writes = [write for write in row.writes if write.keys]
        held = reader.funcs.get(row.owner)
        if not writes or held is None:
            continue
        file, func = held
        owner = heldfrom.owner_of(file, func)
        for place in _Places(func, row, reader.writers).found:
            earlier = _earlier(func, place, writes)
            for one in earlier:
                one.recorded_at = sorted(
                    {call for arm in arms.get((file, one.line), ()) for call in recorded.get((file, arm), ())}
                )
                one.arms = _arms(func, place, sorted(arms.get((file, one.line), ())), _keyed(func, row, reader, place))
            if earlier:
                found.append(
                    PutWrites(
                        owner=owner,
                        line=place.node.lineno,
                        kind=place.kind,
                        into=place.into,
                        key=f"{place.key}@{place.loop.lineno}",
                        loop=place.loop.lineno,
                        value_keys=place.value_keys,
                        earlier=earlier,
                    )
                )
    fragment.put_writes = sorted(found, key=lambda one: (one.owner, one.line))
    return len(found)


class _Place:
    """A put of a turn's key, or a call handed it: *key* the name *loop*'s target binds."""

    def __init__(
        self, kind: str, node: ast.stmt, into: str, key: str, loop: ast.For, value_keys: Optional[list[str]] = None
    ):
        self.kind = kind
        self.node = node
        self.into = into
        self.key = key
        self.loop = loop
        self.value_keys = value_keys or []


class _Places:
    """The puts and calls of *func* (:class:`_Place`), each under a ``for`` binding its key."""

    def __init__(self, func: ast.AST, row, writers: dict[str, str]):
        self.func = func
        self.returned = _returned(func)
        self.callees: dict[int, set[str]] = defaultdict(set)
        for binding in row.call_bindings:
            if binding.to:
                self.callees[binding.line].add(binding.to)
        self.writers = writers
        self.found: list[_Place] = []
        for node in _own_statements(func):
            self._read(node)

    def _read(self, node: ast.stmt) -> None:
        loops = _loops(node, self.func)
        if not loops:
            return
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript):
            target = node.targets[0]
            if isinstance(target.value, ast.Name) and target.value.id in self.returned and isinstance(target.slice, ast.Name):
                loop = _binding(loops, target.slice.id)
                if loop is not None:
                    keys = (
                        [key.value for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)]
                        if isinstance(node.value, ast.Dict)
                        else []
                    )
                    self.found.append(_Place("put", node, target.value.id, target.slice.id, loop, keys))
                return
        call = node.value if isinstance(node, (ast.Expr, ast.Assign)) and isinstance(node.value, ast.Call) else None
        if call is None:
            return
        callee = call.func
        if (
            isinstance(callee, ast.Attribute)
            and callee.attr in _PUTS
            and isinstance(callee.value, ast.Name)
            and callee.value.id in self.returned
        ):
            if call.args:
                for name in _names(call.args[0]):
                    loop = _binding(loops, name)
                    if loop is not None:
                        self.found.append(_Place("put", node, callee.value.id, name, loop))
                        return
            return
        tos = self.callees.get(node.lineno)
        if not tos or any(to in self.writers for to in tos):
            return
        handed = [name for one in (*call.args, *(keyword.value for keyword in call.keywords)) for name in _names(one)]
        for loop in loops:
            bound = _targets(loop)
            key = next((name for name in sorted(set(handed)) if name in bound), None)
            if key is not None:
                self.found.append(_Place("call", node, ",".join(sorted(tos)), key, loop))
                return


def _earlier(func: ast.AST, place: _Place, writes: list[DbWrite]) -> list[EarlierWrite]:
    """The writes of *place*'s turn keyed by its key, each before it on every way of the turn."""
    start = place.loop.body[0]
    if place.node is start:
        return []
    reached = pathcond.flag_reaches(func, start, place.node)
    found: list[EarlierWrite] = []
    for line in sorted({line for write in writes for line in write.lines}):
        texts = [write for write in writes if line in write.lines]
        paths = {place.key, f"{place.key}@{place.loop.lineno}"}
        if not any(key.path in paths for text in texts for key in text.keys):
            continue
        statement = _statement(func, line)
        if (
            statement is None
            or statement.lineno >= place.node.lineno
            or not any(statement is one or _under(statement, one) for one in place.loop.body)
        ):
            continue
        if flow.passes_before(place.node, [statement], once=flow.turn_loops(statement, place.node)):
            read = "flow"
        elif reached and not pathcond.flag_reaches(func, start, place.node, [statement]):
            read = "flags"
        else:
            continue
        found.append(
            EarlierWrite(
                line=line,
                table=texts[0].table,
                keys=sorted({f"{key.column}={key.path or key.value}" for text in texts for key in text.keys}),
                columns=sorted({column.column for text in texts for column in text.columns}),
                ties=_ties(func, place, statement),
                values=_values(place, texts),
                read=read,
            )
        )
    return found


def _arms(func: ast.AST, place: _Place, lines: list[int], keyed: Optional[_Keyed] = None) -> list[WriteArm]:
    """Whether a way from each arm line comes to *place* (:class:`WriteArm`): the flags' walk from the arm, the next
    turn's start a stop for an arm in the turn, and the tests holding the place it shuts; for an arm of the turn that
    reaches it, where the turn reads a constant mapping's item by a key (*keyed*), the keys it reaches it by."""
    found = []
    start = place.loop.body[0]
    for line in lines:
        arm = _statement(func, line)
        if arm is None:
            continue
        inside = _under(arm, *place.loop.body)
        stops = [start] if arm is not start and inside else []
        reaches = pathcond.flag_reaches(func, arm, place.node, stops)
        one = WriteArm(
            line=line,
            reaches=reaches,
            shut_at=[test.lineno for test in pathcond.flag_shut(func, arm, place.node, stops)],
        )
        if keyed is not None and reaches and inside:
            one.keyed_by = keyed.key
            one.keys = [key for key in keyed.values if _reached_by(func, start, arm, place, key, keyed)]
        found.append(one)
    return found


class _Keyed(NamedTuple):
    """A turn reading a constant mapping's item by a key name: ``newTaskStatus = commandStatusMap[commandStr]["doing"]``
    (getTasksToExecCommand_JEDI 4446, pin s), ``commandStatusMap`` bound once to what
    JediTaskSpec.commandStatusMap() returns -- a display of constants."""

    key: str
    mapping: str
    values: dict
    names: tuple[str, ...]


def _keyed(func: ast.AST, row, reader: "_Reader", place: _Place) -> Optional[_Keyed]:
    """The key name the turn of *place* reads a constant mapping's item by, with the names it binds so and the
    mapping (:func:`_mapping`); the first by name where several are; None where none."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for node in C.own_nodes(func):
        if not (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and _under(node, *place.loop.body)
        ):
            continue
        value: ast.expr = node.value
        keys: list[ast.expr] = []
        while isinstance(value, ast.Subscript):
            keys.append(value.slice)
            value = value.value
        if isinstance(value, ast.Name) and keys and isinstance(keys[-1], ast.Name):
            found[(value.id, keys[-1].id)].add(node.targets[0].id)
    for (mapping, key), names in sorted(found.items()):
        values = _mapping(func, row, reader, mapping)
        if values is not None:
            return _Keyed(key, mapping, values, tuple(sorted(names)))
    return None


def _mapping(func: ast.AST, row, reader: "_Reader", name: str) -> Optional[dict]:
    """The mapping *name* holds where *func* binds it once, to a display of constants with text keys or to the call of
    a corpus function returning only such a display (the reach rows placing the call); None otherwise."""
    sites = [one.site for one in pathcond.bindings(func, name) if not one.nested]
    if len(sites) != 1 or not isinstance(sites[0], ast.Assign):
        return None
    value = sites[0].value
    if isinstance(value, ast.Call) and not value.args and not value.keywords:
        spelled = ast.unparse(value.func)[:80]
        callees = {
            call.to for call in row.calls if call.callee == spelled and value.lineno in (call.lines or [call.line])
        }
        held = reader.funcs.get(next(iter(callees))) if len(callees) == 1 else None
        if held is None:
            return None
        returns = [one for one in C.own_nodes(held[1]) if isinstance(one, ast.Return)]
        if len(returns) != 1 or returns[0].value is None:
            return None
        value = returns[0].value
    if not isinstance(value, ast.Dict):
        return None
    try:
        found = ast.literal_eval(value)
    except (ValueError, SyntaxError, TypeError):
        return None
    return found if isinstance(found, dict) and found and all(isinstance(key, str) for key in found) else None


def _reached_by(func: ast.AST, start: ast.stmt, arm: ast.stmt, place: _Place, key: str, keyed: _Keyed) -> bool:
    """Whether, with the key name holding *key* and the mapping's name the mapping, the flags' walk from the turn's
    start comes to *arm*, and from *arm* to *place* with what every way came to *arm* with -- the names bound from
    the mapping's item followed; a name *arm* binds is its own, not what it came with."""
    values: dict[str, object] = {keyed.key: key, keyed.mapping: keyed.values}
    arrived = pathcond.flag_arrival(func, start, arm, values, keyed.names)
    if arrived is None:
        return False
    own = {one.id for one in ast.walk(arm) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store)}
    held = {
        name: value
        for name, value in arrived.items()
        if name not in own and value is not pathcond.FLAG_UNKNOWN and value is not pathcond.FLAG_BUILT
    }
    stops = [start] if arm is not start else []
    return pathcond.flag_reaches(func, arm, place.node, stops, {**held, **values}, keyed.names)


def _ties(func: ast.AST, place: _Place, statement: ast.stmt) -> list[PutTie]:
    """The tests of *statement*'s row count (:func:`rowcounts.tests_from`) every way of the turn to *place* takes one
    side of: holding it, or the other side's ways never coming to it in the turn (``continue``); and those whose side
    sets a flag, as a statement of its own block, that a test holding *place* reads and is shut by -- the place is on
    the other side."""
    run = next(
        (
            one
            for one in ast.walk(statement)
            if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr in _RUNS
        ),
        statement,
    )
    node = place.node
    holding = [up for up in pathcond.ancestors(node) if isinstance(up, ast.If)]
    found: list[PutTie] = []
    for test, body, other in rowcounts.tests_from(func, run):
        once = flow.turn_loops(test, node)
        if _under(node, *test.body) or _under(node, *test.orelse):
            by_body = _under(node, *test.body)
            by_other = not by_body
        else:
            by_body = bool(test.body) and flow.runs_after(test.body[0], node, once=once)
            by_other = (
                flow.runs_after(test.orelse[0], node, once=once)
                if test.orelse
                else flow.runs_after(test, node, [test.body[0]], once=once)
            )
        side = body if by_body else other
        if by_body != by_other and side is not None:
            found.append(
                PutTie(test=test.lineno, side=side, holding=[test.lineno] if any(test is up for up in holding) else [])
            )
        for block, opposite in ((test.body, other), (test.orelse, body)):
            for one in block:
                flag = _flag_set(one)
                if flag is None or opposite is None:
                    continue
                name, value = flag
                reads = []
                shut = set()
                for up in holding:
                    if name not in _names(up.test) or not any(
                        site is one for site in pathcond.held_at(func, name, up).sites  # type: ignore[arg-type]
                    ):
                        continue
                    outcome = pathcond.decided(up.test, {name: value})
                    if isinstance(outcome, bool):
                        reads.append(up.lineno)
                        shut.add(outcome != _under(node, *up.body))
                # A flag opening the place is no tie: it may be bound again before the test.
                if reads and shut == {True}:
                    found.append(PutTie(test=test.lineno, side=opposite, flag=f"{name}={value}@{one.lineno}", holding=reads))
    return found


def _values(place: _Place, texts: list[DbWrite]) -> dict[str, list[str]]:
    """Each key of the put's dict whose value names what a column the write writes is read from."""
    found: dict[str, set[str]] = defaultdict(set)
    if place.kind != "put" or not isinstance(place.node, ast.Assign) or not isinstance(place.node.value, ast.Dict):
        return {}
    for key, value in zip(place.node.value.keys, place.node.value.values, strict=True):
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            continue
        names = set(_names(value))
        for text in texts:
            for column in text.columns:
                path = _PATH.fullmatch(column.path or "")
                if path is not None and path.group(1) in names:
                    found[key.value].add(f"{column.column} <- {column.path}")
    return {key: sorted(paths) for key, paths in sorted(found.items())}


def _returned(func: ast.AST) -> set[str]:
    """The names *func*'s ``return`` reads, and a container a loop walks whose turn puts into one of them."""
    names = {
        one.id
        for node in _own_statements(func)
        if isinstance(node, ast.Return) and node.value is not None
        for one in ast.walk(node.value)
        if isinstance(one, ast.Name)
    }
    for loop in _own_statements(func):
        if not isinstance(loop, ast.For):
            continue
        walked = loop.iter
        if isinstance(walked, ast.Call) and isinstance(walked.func, ast.Attribute) and walked.func.attr in _VIEWS:
            walked = walked.func.value
        if not isinstance(walked, ast.Name):
            continue
        if any(
            isinstance(one, ast.Call)
            and isinstance(one.func, ast.Attribute)
            and one.func.attr in _PUTS
            and isinstance(one.func.value, ast.Name)
            and one.func.value.id in names
            for statement in loop.body
            for one in ast.walk(statement)
        ):
            names.add(walked.id)
    return names


def _own_statements(func: ast.AST) -> list[ast.stmt]:
    return [one for one in C.own_nodes(func) if isinstance(one, ast.stmt)]


def _loops(node: ast.AST, func: ast.AST) -> list[ast.For]:
    """The ``for`` loops of *func* holding *node*, inside out."""
    found: list[ast.For] = []
    for up in pathcond.ancestors(node):
        if up is func:
            break
        if isinstance(up, ast.For):
            found.append(up)
    return found


def _binding(loops: list[ast.For], name: str) -> Optional[ast.For]:
    """The innermost of *loops* whose target binds *name*."""
    return next((loop for loop in loops if name in _targets(loop)), None)


def _targets(loop: ast.For) -> set[str]:
    return {one.id for one in ast.walk(loop.target) if isinstance(one, ast.Name)}


def _names(node: ast.AST) -> list[str]:
    return [one.id for one in ast.walk(node) if isinstance(one, ast.Name)]


def _flag_set(node: ast.stmt) -> Optional[tuple[str, bool]]:
    """``(name, value)`` of ``name = True`` / ``name = False``."""
    if (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, bool)
    ):
        return node.targets[0].id, node.value.value
    return None


def _statement(func: ast.AST, line: int) -> Optional[ast.stmt]:
    """The innermost statement of *func* starting at *line*."""
    found = [one for one in _own_statements(func) if one.lineno == line]
    return min(found, key=lambda one: (one.end_lineno or one.lineno) - one.lineno) if found else None


def _under(node: ast.AST, *blocks: ast.AST) -> bool:
    """Whether *node* is one of *blocks* or inside one."""
    return any(node is one or any(up is one for up in pathcond.ancestors(node)) for one in blocks)
