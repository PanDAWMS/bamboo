"""A callee's row precondition on the object it is handed, carried to the caller's arms.

``setupper``'s ``update_jobs`` sets ``job.jobStatus = "finished"`` and hands ``[job]`` to ``TaskBuffer.updateJobs``
with ``inJobsDefined=True``.  ``updateJobs`` hands each job and its flag on: a finished job to ``archiveJob``, which
deletes the job's row from ``jobsDefined4`` where it is ``assigned`` or ``defined`` when the flag holds and archives
the job only where that removed a row (:mod:`rowgates`), any other to ``updateJob``, whose flush adds the same test
under the same flag (:mod:`~bamboo.codemap.panda.recognizers.flush`).  So the arm writes the job only where its row
held one of them -- a precondition two calls away, which neither the gate nor the flush says at the caller: a flush
is read at a call to it, and ``updateJobs`` is no flush.

**What a function says of a parameter's row.**  A guard -- a term on a column of the object's class, and for each
way the function writes the row the tests it holds under -- comes from a gate on a write of the parameter's row
(:func:`rowgates.parameter_guards`), and from a call handing the parameter, or each element of a list parameter the
function loops over, to a flush (:func:`flush._carried_at`, :func:`flush._guard_at`) or to a function saying one,
read at the call: a forwarder says what its callees say.  A test the call settles is gone or rules the way out; one
it leaves open is spelled in the caller's names, and the tests of the caller's own flags the call is made under join
it.  A function handing the parameter to calls that say different guards on a column says none of them.

**At a caller's arm.**  An arm assigning the column on the object a call hands -- or on an element of a list display
it hands -- whose assignment reaches the call (:func:`sqlwrite._fields_at`) gets the guards the call leaves:
:attr:`~bamboo.codemap.models.Branch.row_precondition` where one holds on every way, ``row_precondition_when`` with
the tests left open and the ones the call is made under.  Only where every such call the arm reaches leaves the same
ones: an arm reaching a call handing ``False`` and one handing ``True`` gets nothing.  A call to a flush method is
:func:`flush.attach`'s, and not read here.
"""

from __future__ import annotations

import ast
from typing import NamedTuple, Optional

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, values
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import ConditionalGuard, JunctionNode, SourceModule
from bamboo.codemap.panda import rowgates, sql
from bamboo.codemap.panda.attribution import SpecAttributor
from bamboo.codemap.panda.recognizers import flush as flush_mod
from bamboo.codemap.panda.recognizers import sqlwrite
from bamboo.codemap.pathcond import (
    attach_parents,
    enclosing_function,
    functions_with_owner,
    path_condition,
    site_of,
)

#: How many calls a guard is carried up through forwarders.
DEPTH = 3

#: The ways a guard holds on: for each, the tests left open; ``()`` where it holds whatever else does.
Ways = tuple[tuple[str, ...], ...]


class Guard(NamedTuple):
    """A term a function's writes of a parameter's row hold, and on which ways; *flush*, the name of the flush method
    whose own guard it is, where every way it comes by is that flush's: :func:`flush.attach` gives it at a call of
    that name, a door's (``taskBufferIF.updateTask_JEDI``) too."""

    spec: str
    column: str
    term: str
    when: Ways
    flush: str = ""


class Held(NamedTuple):
    """A guard on a parameter's row, or on each element's row of a list parameter."""

    parameter: str
    each: bool
    guard: Guard


class _Function(NamedTuple):
    func: ast.FunctionDef | ast.AsyncFunctionDef
    owner: Optional[str]
    file: str
    name: str
    #: the parameters the function never binds again: what a call hands them is what a test of them reads --
    #: ``updateJobs`` hands its ``inJobsDefined`` on without testing it
    flags: frozenset[str]
    parameters: frozenset[str]


def attach(junctions: list[JunctionNode], modules: list[SourceModule], attributor: SpecAttributor) -> int:
    """Give each arm the guards the calls its assignment reaches carry from their callees.  Returns how many."""
    calls = sql._CALLS
    if calls is None:
        return 0
    flushes = {id(one.method): one for one in flush_mod.flush_methods(modules, attributor).values() if one.method}
    functions: dict[int, _Function] = {}
    for module in modules:
        attach_parents(module.tree)
        for func, owner in functions_with_owner(module.tree):
            args = func.args
            parameters = frozenset(a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)) - {"self", "cls"}
            rebound = {
                node.id
                for node in walk(func)
                if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
            }
            functions[id(func)] = _Function(
                func,
                owner,
                module.rel_path,
                f"{module.rel_path}::{calls_mod.def_name(func)}",
                parameters - rebound,
                parameters,
            )
    placed = _Placed(calls, functions)
    settle = values.bind_settler(calls)
    own: dict[int, list[Held]] = {}
    for key, one in functions.items():
        found = [
            Held(parameter, False, Guard(spec, column, term, when))
            for parameter, spec, column, term, when in rowgates.parameter_guards(one.func, one.owner, attributor)
        ]
        if found:
            own[key] = found
    said = dict(own)
    # Forwarders, a call further up each round.
    for _round in range(DEPTH):
        grown = False
        for key, one in functions.items():
            found = list(own.get(key, []))
            for held in _forwarded(one, placed, said, flushes, attributor, settle):
                if held not in found:
                    found.append(held)
            if found and found != said.get(key):
                said[key] = found
                grown = True
        if not grown:
            break
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)
    annotated = 0
    for one in functions.values():
        here = by_owner.get(one.name)
        if here:
            annotated += _arms(one, here, placed, said, attributor)
    return annotated


class _Placed:
    """Where each call of a function lands, among the corpus' functions, and what it hands each parameter."""

    def __init__(self, calls, functions: dict[int, _Function]) -> None:
        self.calls = calls
        self.functions = functions
        self._cache: dict[int, list[tuple[_Function, dict[str, Optional[ast.expr]]]]] = {}

    def __call__(self, one: _Function, node: ast.Call) -> list[tuple[_Function, dict[str, Optional[ast.expr]]]]:
        found = self._cache.get(id(node))
        if found is not None:
            return found
        found = []
        try:
            where = self.calls.callees(one.file, one.func, node)
        except Exception:  # noqa: BLE001 -- a call not placed hands nothing on
            where = None
        if where is not None and not where.forwarded and not where.built:
            for target in where.targets:
                callee = self.functions.get(id(target.func))
                if callee is not None:
                    found.append((callee, calls_mod.bind(node, target, on_class=where.on_class)))
        self._cache[id(node)] = found
        return found


def _calls_of(one: _Function) -> list[ast.Call]:
    return [node for node in walk(one.func) if isinstance(node, ast.Call) and enclosing_function(node) is one.func]


def _forwarded(
    one: _Function,
    placed: _Placed,
    said: dict[int, list[Held]],
    flushes: dict[int, flush_mod.Flush],
    attributor: SpecAttributor,
    settle,
) -> list[Held]:
    """The guards *one*'s calls carry to its parameters' rows: each call handing a parameter, or each element of one
    it loops over, to a flush or to a function saying a guard, read at the call.  A call's guards on a column are a
    conjunction (a flush's and a gate's alike), the calls -- and the functions one may land at -- alternatives:
    none on a column where they say different sets."""
    carried: dict[tuple[str, bool, str, str], list[frozenset[tuple[str, Ways]]]] = {}
    # The flush each (column, term, ways) came from, by every alternative giving it.
    origins: dict[tuple[tuple[str, bool, str, str], str, Ways], set[str]] = {}
    for node in _calls_of(one):
        statement = site_of(node)
        around = tuple(test for test in path_condition(statement) if _reads_only(test, one.flags)) if statement else ()
        for callee, handed in placed(one, node):
            per_callee: dict[tuple[str, bool, str, str], set[tuple[str, Ways]]] = {}
            for name, each, guard, left in _guards_at(node, one, callee, handed, said, flushes, settle):
                passed = _parameter(handed.get(name), one, guard.spec, each, attributor)
                if passed is None:
                    continue
                key = (passed[0], passed[1], guard.spec, guard.column)
                guards = per_callee.setdefault(key, set())
                ways = _joined(left, around)
                if ways is not None:
                    guards.add((guard.term, ways))
                    origins.setdefault((key, guard.term, ways), set()).add(guard.flush)
            for key, guards in per_callee.items():
                carried.setdefault(key, []).append(frozenset(guards))
    found: list[Held] = []
    for (parameter, each, spec, column), outcomes in sorted(carried.items()):
        if any(outcome != outcomes[0] for outcome in outcomes):
            continue
        key = (parameter, each, spec, column)
        for term, ways in sorted(outcomes[0]):
            came = origins.get((key, term, ways), set())
            flush = next(iter(came)) if len(came) == 1 else ""
            found.append(Held(parameter, each, Guard(spec, column, term, ways, flush)))
    return found


def _guards_at(
    node: ast.Call,
    one: _Function,
    callee: _Function,
    handed: dict[str, Optional[ast.expr]],
    said: dict[int, list[Held]],
    flushes: dict[int, flush_mod.Flush],
    settle,
) -> list[tuple[str, bool, Guard, Optional[Ways]]]:
    """``(callee's parameter, each, guard, the ways *node* leaves as *one* spells them -- None where it rules every
    way out)`` of each guard *callee* says: a flush's, and those :func:`attach` found (``archiveJob`` flushes its
    files and its gate guards the job's row).  A flush's guard is said of each parameter the call hands, a tested one
    too (``updateJob`` reads ``job.jobStatus``): :func:`_parameter`'s class test chooses the object."""
    found: list[tuple[str, bool, Guard, Optional[Ways]]] = []
    flush = flushes.get(id(callee.func))
    if flush is not None:
        objects = [name for name in flush.parameters[1:] if handed.get(name) is not None and name != flush.criteria]
        own = getattr(flush.method, "name", "")
        for (spec, column), (term, ways) in sorted(flush.guards.items()):
            left = flush_mod._carried_at(node, flush, ways)
            settled = flush_mod._guard_at(node, one.func, flush, (spec, column), term, settle)
            ways_left: Optional[Ways] = None if left is None else (tuple(tuple(way) for way in left) or ((),))
            for name in objects:
                found.append((name, False, Guard(spec, column, settled, (), own), ways_left))
    for held in said.get(id(callee.func), []):
        found.append((held.parameter, held.each, held.guard, _settled(held.guard.when, callee, handed)))
    return found


def _parameter(
    value: Optional[ast.expr], one: _Function, spec: str, each: bool, attributor: SpecAttributor
) -> Optional[tuple[str, bool]]:
    """Which of *one*'s parameters a call handing *value* hands, and whether each of its elements.  The guard is on
    the object handed (*each* false): the parameter, of *spec*'s class, or the target of a ``for`` over a parameter
    (``for job in jobs``, ``for i, job in enumerate(jobs)``) -- each element of it.  On each element of a list handed
    (*each*): a parameter handed whole.  ``None`` where it is none of them."""
    if not isinstance(value, ast.Name):
        return None
    if each:
        return (value.id, True) if value.id in one.parameters else None
    if attributor.class_of(value, one.func, one.owner) != spec:
        return None
    if value.id in one.parameters:
        return (value.id, False)
    for node in walk(one.func):
        if not isinstance(node, (ast.For, ast.AsyncFor)) or enclosing_function(node) is not one.func:
            continue
        over: ast.expr = node.iter
        target: Optional[ast.expr] = node.target
        if isinstance(over, ast.Call) and isinstance(over.func, ast.Name) and over.func.id == "enumerate" and over.args:
            over = over.args[0]
            target = target.elts[1] if isinstance(target, ast.Tuple) and len(target.elts) == 2 else None
        if (
            isinstance(target, ast.Name)
            and target.id == value.id
            and isinstance(over, ast.Name)
            and over.id in one.parameters
            and _inside(value, node)
        ):
            return (over.id, True)
    return None


def _inside(node: ast.AST, loop: ast.AST) -> bool:
    at = getattr(node, "parent", None)
    while at is not None:
        if at is loop:
            return True
        at = getattr(at, "parent", None)
    return False


def _reads_only(test: str, flags: frozenset[str]) -> bool:
    """Whether *test*, as :func:`path_condition` spells it, reads only *flags*."""
    try:
        parsed = ast.parse(test, mode="eval")
    except SyntaxError:
        return False
    names = {node.id for node in walk(parsed) if isinstance(node, ast.Name)}
    return bool(names) and names <= flags


def _settled(when: Ways, callee: _Function, handed: dict[str, Optional[ast.expr]]) -> Optional[Ways]:
    """*when*, the ways of *callee*'s guard, as a call handing *handed* leaves them: ``None`` where it rules every way
    out, ``((),)`` where one holds whatever else does, else the tests left open spelled with what the call hands.  A
    test reading a name the call does not hand is not the caller's to say, and is left out (:func:`flush._open_at`)."""
    known: dict[str, object] = {}
    for name in callee.flags:
        given = handed.get(name)
        if isinstance(given, ast.Constant):
            known[name] = given.value
        elif (shown := calls_mod._displayed(given)) is not None:
            known[name] = shown
    replaced = {name: handed.get(name) for name in callee.flags}
    left: list[tuple[str, ...]] = []
    for tests in when:
        kept: list[str] = []
        ruled_out = False
        for test in tests:
            try:
                parsed = ast.parse(test, mode="eval").body
            except SyntaxError:
                continue
            verdict = pathcond.decided(parsed, known)
            if verdict is pathcond.UNDECIDED:
                folded = _folded(flush_mod._handed_in(parsed, replaced))
                verdict = bool(folded.value) if isinstance(folded, ast.Constant) else pathcond.UNDECIDED
            if verdict is False:
                ruled_out = True
                break
            if verdict is True:
                continue
            names = {node.id for node in walk(parsed) if isinstance(node, ast.Name)}
            if not names <= callee.flags or any(handed.get(name) is None for name in names):
                continue
            spelled = ast.unparse(_folded(flush_mod._handed_in(parsed, replaced)))
            if spelled not in kept:
                kept.append(spelled)
        if ruled_out:
            continue
        if not kept:
            return ((),)
        if tuple(kept) not in left:
            left.append(tuple(kept))
    return tuple(left) or None


def _joined(left: Optional[Ways], around: tuple[str, ...]) -> Optional[Ways]:
    """The ways *left* with the tests *around* the call joined to each."""
    if left is None:
        return None
    return tuple(tuple(dict.fromkeys([*around, *way])) for way in left)


def _folded(test: ast.expr) -> ast.expr:
    """*test* with the constants a call hands folded away: ``inJobsDefined or False`` is ``inJobsDefined``."""
    if isinstance(test, ast.BoolOp):
        parts = [_folded(one) for one in test.values]
        stop = isinstance(test.op, ast.Or)
        if any(isinstance(one, ast.Constant) and bool(one.value) is stop for one in parts):
            return ast.Constant(stop)
        rest = [one for one in parts if not isinstance(one, ast.Constant)]
        if not rest:
            return ast.Constant(not stop)
        return rest[0] if len(rest) == 1 else ast.BoolOp(op=test.op, values=rest)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _folded(test.operand)
        if isinstance(inner, ast.Constant):
            return ast.Constant(not inner.value)
        return ast.UnaryOp(op=ast.Not(), operand=inner)
    return test


def _arms(
    one: _Function,
    here: list[JunctionNode],
    placed: _Placed,
    said: dict[int, list[Held]],
    attributor: SpecAttributor,
) -> int:
    """Give *one*'s arms the guards the calls their assignments reach leave, where every such call -- and every
    function one may land at -- leaves the same.  A flush's own guards are :func:`flush.attach`'s to give at a call
    of its name: a flush callee's, and one a door of the same name carries (``JobGenerator.runImpl``'s
    ``taskBufferIF.updateTask_JEDI``, whose guard flush.attach settles)."""
    # The attributes the arms assign, by the column a guard spells (its case may differ).
    attributes = {junction.subject.lower(): junction.subject.rpartition(".")[2] for junction in here}
    # (subject, the assignment's line) -> for each call it reaches, the (term, open tests) the call leaves
    reached: dict[tuple[str, int], list[frozenset[tuple[str, tuple[str, ...]]]]] = {}
    for node in _calls_of(one):
        statement = site_of(node)
        around = tuple(path_condition(statement)) if statement else ()
        for callee, handed in placed(one, node):
            per_callee: dict[tuple[str, int], set[tuple[str, tuple[str, ...]]]] = {}
            for held in said.get(id(callee.func), []):
                if held.guard.flush and isinstance(node.func, ast.Attribute) and node.func.attr == held.guard.flush:
                    continue
                subject = f"{held.guard.spec}.{held.guard.column}".lower()
                attribute = attributes.get(subject)
                if attribute is None:
                    continue
                ways = _settled(held.guard.when, callee, handed)
                for obj in _objects(handed.get(held.parameter), held.each):
                    if attributor.class_of(obj, one.func, one.owner) != held.guard.spec:
                        continue
                    for assigned in sqlwrite._fields_at(one.func, obj, attribute, [node], held.guard.spec):
                        key = (subject, assigned.lineno)
                        guards = per_callee.setdefault(key, set())
                        for way in ways or ():
                            guards.add((held.guard.term, tuple(dict.fromkeys([*around, *way]))))
            for key, guards in per_callee.items():
                reached.setdefault(key, []).append(frozenset(guards))
    annotated = 0
    for junction in here:
        for branch in junction.branches:
            outcomes = reached.get((junction.subject.lower(), branch.line or 0))
            if not outcomes or any(outcome != outcomes[0] for outcome in outcomes):
                continue
            missing: list[str] = []
            told: list[ConditionalGuard] = []
            for term, when in sorted(outcomes[0]):
                open_ = [test for test in when if test not in branch.path_condition]
                if not open_:
                    if term not in branch.row_precondition and term not in missing:
                        missing.append(term)
                    continue
                guard = ConditionalGuard(term=term, when=open_)
                if guard not in branch.row_precondition_when and guard not in told:
                    told.append(guard)
            told = [guard for guard in told if guard.term not in branch.row_precondition and guard.term not in missing]
            if missing:
                branch.row_precondition = sorted([*branch.row_precondition, *missing])
            if told:
                branch.row_precondition_when = sorted(
                    [*branch.row_precondition_when, *told], key=lambda guard: (guard.term, guard.when)
                )
            if missing or told:
                annotated += 1
    return annotated


def _objects(value: Optional[ast.expr], each: bool) -> list[ast.expr]:
    """The objects a call hands as *value*: the value itself, or each element of a list display it writes."""
    if value is None:
        return []
    if not each:
        return [value]
    if isinstance(value, (ast.List, ast.Tuple)):
        return [one for one in value.elts if not isinstance(one, ast.Starred)]
    return []
