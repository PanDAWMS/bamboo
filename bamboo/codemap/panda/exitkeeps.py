"""What each exit of a function keeps a run from: the junction arms, the prints and the calls into arms a run leaving
there can no longer reach, and could have reached had it gone on past it (:class:`~bamboo.codemap.models.ExitKeeps`);
and what a run reaching each exit, or falling off a body's end, passed on every way there.

A reader of a pass that ran none of a junction's arms has two reasons to tell apart: the pass left by an exit before
the arms, or it went past every exit and a test on the way sent it another way.  The exits it may have left by are
the function's own ``return``, ``raise``, ``continue`` and ``break`` statements; what each keeps a run from is a
question on the flow the map reads values by (:func:`bamboo.codemap.panda.flow.kept_from`) -- a ``return`` or a
raise over the call's pass, a ``continue`` or a ``break`` over one turn of its loop -- and over one turn of each loop
holding it, for a reader whose pass is one turn of the loop its entry row's print is in (each print's loops are said
too, :class:`~bamboo.codemap.models.PrintLoops`).

A reader of a pass that stopped printing asks the other side: which way out did it take?  Each exit says the prints
on every way from the entry to it (mustprints' rule: no way there passes none of them) and the callees every way, or
some way, runs a call of; each turn of a loop holding it the same from the turn's start, with the print holes holding
the loop's target (:class:`~bamboo.codemap.models.TargetName`) -- the row key a turn's lines carry; the ``if`` it sits
under; and, for a raise, the handler of its own function catching it.  The ends a run falls off with no exit
statement are read the same way (:class:`~bamboo.codemap.models.FallOff`), so every way a pass or a turn ends is a
record; a loop's turn ends at its body's end too.  A turn's prints on every way are the entry's that its body holds:
every way from the entry to a point in the body passes the turn's start, and a way from the start skipping a print,
prefixed by the entry's way to the start, would skip it from the entry.  A callee is read per turn: its call before
the loop is on every way from the entry, not from the turn's start.

The functions read are those holding an arm (located as :mod:`mustprints` locates a branch's statements) or a print
(:class:`~bamboo.codemap.models.FunctionPrintsNode`); every exit of each is listed, keeping a run from nothing or not.
A call into arms is an edge of the reach record whose callee holds an arm -- the function the record places an arm's
line in -- or reaches one through the record's edges.  The flow is path-insensitive: every branch both ways, every
loop any number of times; an exception out of a call is not an exit -- any call may raise one --, and a reader whose
pass shows none of its ways' prints tells it from the run's records.
"""

from __future__ import annotations

import ast
import builtins
import collections
import logging
from typing import NamedTuple, Optional, Sequence

from pydantic import BaseModel

from bamboo.codemap import callfacts, pathcond, reach
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import def_name, own_nodes
from bamboo.codemap.models import (
    TURN_ENDS_LOOP,
    TURN_ENDS_TURN,
    ChangePoint,
    EnclosingTest,
    ExitKeeps,
    FallOff,
    FunctionPrintsNode,
    HeldChange,
    JunctionNode,
    LoopTarget,
    MapFragment,
    PointTurn,
    PrintLoops,
    PrintStatement,
    SourceModule,
    TargetName,
    TurnKeeps,
    TurnRun,
)
from bamboo.codemap.panda import flow, mapentries, mustprints, sql
from bamboo.codemap.reaching import catches_all, reaching

logger = logging.getLogger(__name__)

#: The statements leaving a pass or a turn.
EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_TRIES: tuple[type[ast.Try], ...] = (ast.Try, getattr(ast, "TryStar", ast.Try))
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


class _Function:
    """One function read: its arms' and prints' statements, each with the lines it stands for."""

    __slots__ = ("func", "file", "arms", "prints", "calls", "callees", "records")

    def __init__(self, func: ast.AST, file: str) -> None:
        self.func = func
        self.file = file
        #: id(statement) -> (statement, the branch lines it stands for)
        self.arms: dict[int, tuple[ast.stmt, set[int]]] = {}
        self.prints: dict[int, tuple[ast.stmt, set[int]]] = {}
        self.calls: dict[int, tuple[ast.stmt, set[int]]] = {}
        #: callee (the reach record's ``to``) -> id(statement) -> (statement, the call lines it stands for)
        self.callees: dict[str, dict[int, tuple[ast.stmt, set[int]]]] = {}
        #: id(print statement) -> its records (holes)
        self.records: dict[int, list[PrintStatement]] = {}


def attach(
    fragment: MapFragment, modules: Sequence[SourceModule], record: Optional[reach.ReachGraph] = None, calls=None
) -> int:
    """Fill *fragment*'s :attr:`~bamboo.codemap.models.MapFragment.exit_keeps`,
    :attr:`~bamboo.codemap.models.MapFragment.print_loops`, :attr:`~bamboo.codemap.models.MapFragment.fall_offs` and
    :attr:`~bamboo.codemap.models.MapFragment.loop_targets`; the calls into arms from *record*, none without it.
    *calls*, the corpus's, resolves the classes a caught raise's handler tests (:func:`_class_arms`), none without
    it.  Returns how many exits keep a run from an arm."""
    trees = {module.rel_path: module.tree for module in modules}
    functions = _functions(fragment.junctions, fragment.function_prints, trees)
    if record is not None:
        _calls(functions, fragment.junctions, record, _writers(fragment, trees, record))
    found: list[ExitKeeps] = []
    loops: list[PrintLoops] = []
    ends: list[FallOff] = []
    targets: list[LoopTarget] = []
    for held in sorted(functions.values(), key=lambda one: (one.file, getattr(one.func, "lineno", 0))):
        found += _keeps(held, calls)
        found += _uncaught(held)
        loops += _print_loops(held)
        ends += _fall_offs(held)
        targets += _loop_targets(held)
    fragment.exit_keeps = found
    fragment.print_loops = loops
    fragment.fall_offs = ends
    fragment.loop_targets = targets
    if record is not None:
        _handled_by(functions, found, ends, record, calls)
    fragment.change_points = _change_points(fragment, functions, trees)
    return sum(1 for one in found if one.arms)


def attach_turn_runs(fragment: MapFragment, modules: Sequence[SourceModule], calls, reader=None) -> int:
    """Fill each loop's :attr:`~bamboo.codemap.models.LoopTarget.keyed_runs`: the calls in a turn into functions
    whose run is keyed by what the call hands them of the turn's value (:class:`~bamboo.codemap.models.TurnRun`).
    Read after the runs are (:func:`bamboo.codemap.panda.runs.attach` keys them by parameters); *reader*, the value
    reader the guards were read with (:func:`bamboo.codemap.panda.heldfrom.value_reader`), reads what a call's value the
    turn binds is (:func:`_admitted`), none without it.  Returns how many loops have one."""
    from bamboo.codemap.setters import Setters

    trees = {module.rel_path: module.tree for module in modules}
    # By the function's file and first line: a call's target and the prints' owner spell the function apart.
    keyed: dict[tuple[str, int], tuple[str, list]] = {}
    for node in fragment.function_prints:
        runs = [run for run in node.runs if any(key.expression for key in run.key)]
        if runs and node.anchor is not None:
            keyed[(node.owner.partition("::")[0], node.anchor.line_start)] = (node.owner, runs)
    turns = _TurnWalk(calls, keyed, Setters(calls), trees, reader)
    found = 0
    for target in fragment.loop_targets:
        if not target.targets:
            continue
        file, _sep, name = target.owner.partition("::")
        tree = trees.get(file)
        if tree is not None:
            mustprints._parented(tree)
        func = _named(tree, name)
        loop = (
            next(
                (one for one in own_nodes(func) if isinstance(one, (ast.For, ast.AsyncFor)) and one.lineno == target.line),
                None,
            )
            if func is not None
            else None
        )
        if loop is None or func is None:
            continue
        target.keyed_runs = _turn_runs(loop, _turn_names(loop, func, set(target.targets), turns.kept_out), file, func, turns)
        found += bool(target.keyed_runs)
    # Where the walk stops while the value is still handed on -- the cap, a function already on the way, a value that
    # may change on the way -- and the names a turn binds that hold another value too, a target bound again otherwise:
    # limits said, not dropped silently.
    for said, stops in (
        (f"still handed on at {_HANDED_HOPS} functions", turns.cut),
        ("handing on to a function already on the way", turns.looped),
        ("stopped where the value may change on the way", turns.changed),
    ):
        logger.info("exitkeeps: %d turn chain(s) %s: %s", len(stops), said, "; ".join(stops[:10]))
    logger.info(
        "exitkeeps: %d name(s) a turn binds from its value also bound otherwise, or a target it binds again otherwise,"
        " not the turn's where that may come first: %s",
        len(turns.kept_out),
        "; ".join(turns.kept_out[:10]),
    )
    logger.info(
        "exitkeeps: %d value(s) a call gives the turn admitted by their ways, kept out: %s",
        turns.admitted,
        ", ".join(f"{why} {count}" for why, count in turns.refused.most_common()),
    )
    return found


class _TurnWalk:
    """What a walk from the loops' turns reads with (:func:`_handed_on`), and where it stopped."""

    def __init__(
        self, calls, keyed: dict[tuple[str, int], tuple[str, list]], setters, trees: dict[str, ast.AST], reader=None
    ):
        self.calls = calls
        self.keyed = keyed
        self.setters = setters
        self.trees = trees
        self.reader = reader
        self.cut: list[str] = []
        self.looped: list[str] = []
        self.changed: list[str] = []
        self.kept_out: list[str] = []
        #: The values a call gives the turn (:func:`_admitted`): how many are the turn's by their ways, and why the rest
        #: are not.
        self.admitted = 0
        self.refused: collections.Counter = collections.Counter()


class _Held(NamedTuple):
    """What a parameter holds of the turn: the turn's expression as its code spells it, and the loop target's
    expression it equals where the ways say so (:attr:`~bamboo.codemap.models.TurnRun.same_as`), else ``None``."""

    text: str
    same: Optional[str] = None


def _named(tree: Optional[ast.AST], name: str) -> Optional[ast.AST]:
    """The function of *tree* :func:`def_name` spells *name*."""
    if tree is None:
        return None
    return next(
        (one for one in ast.walk(tree) if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and def_name(one) == name),
        None,
    )


def _turn_names(loop: ast.AST, func: ast.AST, targets: set[str], kept_out: Optional[list[str]] = None) -> set[str]:
    """*targets* and the names *loop*'s body binds from them, to a fixed point: as the value itself, an attribute or
    subscript of it, an element of one unpacked (``taskSpec, cloudName, inputChunk = tmpInputItem``), or the element
    of a ``for`` over one -- only where every binding of the name in *func* is such a one in the loop's body.  A call's
    value, an operator's, a constant are not the turn's; nor a name bound before the loop or to another value too,
    which may hold that at the call (*kept_out*, ``file``-less ``name@line``, says those)."""
    names = set(targets)
    inside = {id(one) for one in walk(loop)}
    turned = True
    while turned:
        turned = False
        for node in (one for statement in loop.body for one in [statement, *own_nodes(statement)]):  # type: ignore[attr-defined]
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                from_turn = _chain_root(node.value) in names
                bound = [one for target in _targets(node) for one in _stored(target)]
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                from_turn = _chain_root(node.iter) in names
                bound = _stored(node.target)
            else:
                continue
            for name in bound:
                if name in names or not from_turn:
                    continue
                sites = [one.site for one in pathcond.bindings(func, name) if not one.nested]
                if all(id(site) in inside and _from_turn(site, names) for site in sites):
                    names.add(name)
                    turned = True
                elif kept_out is not None and f"{name}@{node.lineno}" not in kept_out:
                    kept_out.append(f"{name}@{node.lineno}")
    return names


def _targets(node: ast.AST) -> list[ast.expr]:
    return list(node.targets) if isinstance(node, ast.Assign) else [node.target]  # type: ignore[attr-defined]


def _stored(target: ast.AST) -> list[str]:
    """The plain names *target* binds, at any depth of unpacking."""
    return [one.id for one in ast.walk(target) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store)]


def _from_turn(site: ast.AST, names: set[str]) -> bool:
    """Whether the binding statement *site* gives its names a value of *names* (:func:`_turn_names`' rule)."""
    if isinstance(site, (ast.Assign, ast.AnnAssign)):
        return site.value is not None and _chain_root(site.value) in names
    if isinstance(site, (ast.For, ast.AsyncFor)):
        return _chain_root(site.iter) in names
    return False


def _chain_root(node: Optional[ast.AST]) -> Optional[str]:
    """The name an attribute / subscript chain hangs from (``taskSpec`` for ``taskSpec.jediTaskID``, ``jobs`` for
    ``jobs[0].jediTaskID``), the name itself for a name; ``None`` else."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


class _TurnHeld:
    """Which of a turn's names (:func:`_turn_names`) hold the turn's value where a statement of *loop*'s body runs.  A
    target the body binds again otherwise (:func:`_from_turn` false: ``workflow_spec = locked_workflow_spec``, a
    call's value, ``+=``, a ``for`` or ``with ... as`` of it) does not where such a binding may come first within the
    turn (:func:`pathcond.leads_to`, not through the loop's top); a name bound from a turn name does not where a
    binding of it whose root did not hold there may.  *kept_out* says each such binding of a target (``name@line``)."""

    def __init__(self, loop: ast.AST, func: ast.AST, names: set[str], kept_out: Optional[list[str]] = None):
        self.loop = loop
        self.func = func
        self.names = names
        self.targets = set(_target_names(loop)) & names
        self.inside = {id(one) for one in walk(loop)}
        self.rebound: dict[str, list[ast.AST]] = {}
        for name in sorted(self.targets):
            for one in pathcond.bindings(func, name):
                if one.nested or one.site is loop or id(one.site) not in self.inside or _from_turn(one.site, names):
                    continue
                self.rebound.setdefault(name, []).append(one.site)
                said = f"{name}@{getattr(one.site, 'lineno', 0)}"
                if kept_out is not None and said not in kept_out:
                    kept_out.append(said)
        self._holds: dict[tuple[str, int], bool] = {}

    def at(self, node: ast.AST) -> set[str]:
        """The turn's names holding its value where *node* (a statement, or an expression in one) runs."""
        statement = _statement_of(node)
        if not self.rebound or statement is None:
            return self.names
        return {name for name in self.names if self._held(name, statement, ())}

    def _held(self, name: str, statement: ast.AST, seen: tuple[tuple[str, int], ...]) -> bool:
        key = (name, id(statement))
        if key in self._holds:
            return self._holds[key]
        if key in seen:
            return True
        holds = not any(pathcond.leads_to(site, statement, (self.loop,)) for site in self.rebound.get(name, ()))
        if holds and name not in self.targets:
            for one in pathcond.bindings(self.func, name):
                if one.nested or id(one.site) not in self.inside:
                    continue
                value = one.site.iter if isinstance(one.site, (ast.For, ast.AsyncFor)) else one.value
                root = _chain_root(value)
                if (
                    root in self.names
                    and pathcond.leads_to(one.site, statement, (self.loop,))
                    and not self._held(root, one.site, (*seen, key))
                ):
                    holds = False
                    break
        self._holds[key] = holds
        return holds


def _turn_runs(loop: ast.AST, names: set[str], file: str, func: ast.AST, turns: _TurnWalk) -> list[TurnRun]:
    """The keyed runs the calls in *loop*'s body start, each callee's run once per route with every call's line --
    the callee's own, or one a function of the corpus the call enters starts with the turn's value handed on
    (:func:`_handed_on`).  *names*: the turn's (:func:`_turn_names`), each where it holds the turn's value at the call
    (:class:`_TurnHeld`); a value of another name the body binds by a call is the turn's where its ways say so
    (:func:`_admitted`)."""
    from bamboo.codemap.calls import bind

    inside = {id(one) for one in walk(loop)}
    bound = {
        name
        for name in {one.id for one in walk(loop) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store)}
        if name not in names and any(id(site.site) in inside for site in pathcond.bindings(func, name) if not site.nested)
    }
    turn = _TurnHeld(loop, func, names, turns.kept_out)
    # By route too: a run reached directly and through a wrapper is two rows, each saying its own way.
    held: dict[tuple[str, int, tuple[str, ...]], TurnRun] = {}
    for node in (one for statement in loop.body for one in [statement, *own_nodes(statement)]):  # type: ignore[attr-defined]
        if not isinstance(node, ast.Call):
            continue
        try:
            placed = turns.calls.callees(file, func, node)
        except Exception:  # noqa: BLE001 -- a call not placed starts no run read here
            continue
        holding = turn.at(node)
        for callee_target in placed.targets:
            try:
                handed = bind(node, callee_target, placed.on_class)
            except Exception:  # noqa: BLE001 -- not bound: nothing said of its parameters
                continue
            given: dict[str, _Held] = {}
            for parameter, value in handed.items():
                if value is None:
                    continue
                mentioned = {one.id for one in ast.walk(value) if isinstance(one, ast.Name)}
                text = ast.unparse(value)
                if mentioned & holding:
                    given[parameter] = _Held(text, text if _chain_root(value) in holding else None)
                elif mentioned & bound:
                    same = _admitted(value, node, file, func, loop, turn, turns)
                    if same is not None:
                        given[parameter] = _Held(text, same)
            # A one-element list of the turn's value: its element, where the callee walks it (killJobs([pandaID])).
            listed = {
                parameter: _Held(
                    ast.unparse(value.elts[0]),
                    ast.unparse(value.elts[0]) if _chain_root(value.elts[0]) in holding else None,
                )
                for parameter, value in handed.items()
                if isinstance(value, ast.List)
                and len(value.elts) == 1
                and any(isinstance(one, ast.Name) and one.id in holding for one in ast.walk(value.elts[0]))
            }
            _handed_on(
                callee_target, given, listed, [f"{file}:{node.lineno}"], node.lineno, _every_turn(loop, node), turns,
                held, 0,
            )
    return sorted(held.values(), key=lambda one: (one.lines[0], one.callee, one.route))


def _admitted(
    value: ast.expr,
    node: ast.AST,
    file: str,
    func: ast.AST,
    loop: ast.AST,
    turn: _TurnHeld,
    turns: _TurnWalk,
) -> Optional[str]:
    """The turn's expression *value* equals, where *value* is a chain of a name the body binds by a call handed a
    turn's name holding the turn's value there (*turn*: a target, a name :func:`_turn_names` gives):
    ``first = pick(group)`` handed on as ``first``.
    Only where every binding of the name reaching the call reaches it within the turn (none over the loop's back
    edge: a value carried from the turn before is another turn's), each is such a call, and every way of *value* read
    at the call ends where a way of a turn name that call is handed ends, with that way's steps first and one same rest
    after them -- ``pick(group)``'s ``items[0]`` is ``group[0]``.  ``None`` else, each refusal counted by why
    (:attr:`_TurnWalk.refused`): a value of the container rather than of the turn's name, a second call of one
    function, another turn's value all end where the turn's way ends but are not its."""
    if turns.reader is None:
        return None
    root = _chain_root(value)
    statement = next((one for one in [node, *pathcond.ancestors(node)] if isinstance(one, ast.stmt)), None)
    if root is None or statement is None:
        turns.refused["not a chain of one name"] += 1
        return None
    sites = [one.site for one in pathcond.bindings(func, root) if not one.nested]
    around = [loop, *(one for one in pathcond.ancestors(loop) if isinstance(one, _LOOPS) and one is not func)]
    reached = reaching(statement, sites)
    if not reached or {id(one) for one in reaching(statement, sites, once=around)} != {id(one) for one in reached}:
        turns.refused["a binding from another turn"] += 1
        return None
    handed: list[tuple[str, ast.stmt, ast.Name]] = []
    for site in reached:
        call = getattr(site, "value", None)
        arguments = [*call.args, *(one.value for one in call.keywords)] if isinstance(call, ast.Call) else []
        holding = turn.at(site)
        given = [one for one in arguments if isinstance(one, ast.Name) and one.id in holding]
        if not given:
            turns.refused["a binding not a call handed a turn's name"] += 1
            return None
        handed += [(one.id, site, one) for one in given]  # type: ignore[misc]
    try:
        ways = turns.reader.read(value, statement, file, func)
        own = [(name, way) for name, site, argument in handed for way in turns.reader.read(argument, site, file, func)]
    except Exception:  # noqa: BLE001 -- a reading that fails admits nothing
        turns.refused["not read"] += 1
        return None
    if not ways or not all(_names_value(one) for one in ways):
        turns.refused["a way naming no value"] += 1
        return None
    rests = set()
    for one in ways:
        end = (one.kind, one.name, one.site_owner, one.site_line, one.line)
        found = next(
            (
                (name, tuple(one.steps[len(way.steps) :]))
                for name, way in own
                if _names_value(way)
                and (way.kind, way.name, way.site_owner, way.site_line, way.line) == end
                and tuple(one.steps[: len(way.steps)]) == tuple(way.steps)
            ),
            None,
        )
        if found is None:
            turns.refused["a way ending elsewhere"] += 1
            return None
        rests.add(found)
    if len(rests) != 1:
        turns.refused["more than one value"] += 1
        return None
    ((name, rest),) = rests
    turns.admitted += 1
    # The ways of *value* hold its own steps past the name: the rest is the whole of it.
    return name + "".join(rest)


def _names_value(way) -> bool:
    """Whether a reader's way ends at a value: not a stop, a literal made empty, an unknown or a container's own way."""
    from bamboo.codemap.panda.heldfrom import _STOP

    return way.kind not in (_STOP, "unknown", "container") and not way.made_empty


#: How many functions of the corpus a turn's value is followed through to a keyed run.
_HANDED_HOPS = 6


def _handed_on(
    target,
    given: dict[str, _Held],
    listed: dict[str, _Held],
    route: list[str],
    line: int,
    every: bool,
    turns: _TurnWalk,
    held: dict[tuple[str, int, tuple[str, ...]], TurnRun],
    hops: int,
    chain: tuple[tuple[str, int], ...] = (),
) -> None:
    """The keyed runs *target* starts where its parameters hold the turn's value (*given*: parameter -> the turn's
    expression and what it equals, :class:`_Held`; *listed*: a parameter handed a one-element list of it): its own run
    keyed by them -- a key that is a
    parameter, or a chain read off one (``taskSpec.jediTaskID`` of ``updateTask_JEDI``'s run), the turn's expression
    with the chain's steps -- and, up to :data:`_HANDED_HOPS` functions on, those of the functions it hands them on to:
    a parameter never bound again, a chain read off one, or the element of a ``for`` over one, none already on the way
    (*chain*: each function's file and line).  A chain read off holds only where nothing on a way to its read may
    change it (:func:`_changed_before`).  TaskBuffer.isValidMergeJob hands pandaID and jediTaskID to the proxy's
    isValidMergeJob, whose run is keyed by them; *route* is the calls the value went through, in its order."""
    from bamboo.codemap.calls import bind

    func = target.func
    callee, runs = turns.keyed.get((target.file, getattr(func, "lineno", 0)), ("", []))
    function = isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef))
    for run in runs:
        keys: dict[str, _Held] = {}
        for key in run.key:
            if key.parameter:
                parameter = key.parameter.rpartition(".")[2]
                if parameter in given:
                    keys[key.expression] = given[parameter]
                continue
            read = _parsed(key.expression)
            root = _chain_root(read)
            if read is None or isinstance(read, ast.Name) or root not in given or not function:
                continue
            if root in _parameter_names(func) and not _bound_again(func, root):
                statement = _statement_at_line(func, run.line)
                if statement is not None and _changed_before(target.file, func, read, statement, turns.setters):
                    turns.changed.append(f"{target.file}::{def_name(func)} {key.expression} after {' -> '.join(route)}")
                    continue
                keys[key.expression] = _substituted(read, root, given[root])
        if not keys:
            continue
        one = held.setdefault(
            (callee, run.line, tuple(route[1:])), TurnRun(callee=callee, run=run.line, mark=run.mark, route=route[1:])
        )
        one.keys.update({expression: value.text for expression, value in keys.items()})
        one.same_as.update({expression: value.same for expression, value in keys.items() if value.same})
        if line not in one.lines:
            one.lines.append(line)
        one.every = one.every or every
    if not (given or listed) or not function:
        return
    unchanged = {name for name in given if not _bound_again(func, name)}
    elements = _elements_of(func, listed)
    for name, expression in _any_elements_of(func, {one: given[one] for one in unchanged}).items():
        elements.setdefault(name, expression)
    chain = (*chain, (target.file, getattr(func, "lineno", 0)))
    for node in own_nodes(func):
        if not isinstance(node, ast.Call):
            continue
        try:
            placed = turns.calls.callees(target.file, func, node)
        except Exception:  # noqa: BLE001 -- as above
            continue
        for inner in placed.targets:
            try:
                handed = bind(node, inner, placed.on_class)
            except Exception:  # noqa: BLE001 -- as above
                continue
            passed: dict[str, _Held] = {}
            for parameter, value in handed.items():
                if isinstance(value, ast.Name) and value.id in unchanged:
                    passed[parameter] = given[value.id]
                elif isinstance(value, ast.Name) and value.id in elements:
                    passed[parameter] = elements[value.id]
                elif value is not None and not isinstance(value, ast.Name):
                    root = _chain_root(value)
                    if root in unchanged or root in elements:
                        # A chain read off a value carried in, where nothing on the way may change it.
                        if _changed_before(target.file, func, value, node, turns.setters):
                            turns.changed.append(
                                f"{target.file}::{def_name(func)} {ast.unparse(value)} after {' -> '.join(route)}"
                            )
                            continue
                        passed[parameter] = _substituted(value, root, given.get(root) or elements[root])
            if not passed:
                continue
            # A function already on the way hands on nothing new: replacePlaceHolders calling itself is not followed.
            if (inner.file, getattr(inner.func, "lineno", 0)) in chain:
                turns.looped.append(
                    f"{inner.file}::{def_name(inner.func)} again after {' -> '.join(route)} -> {target.file}:{node.lineno}"
                )
                continue
            if hops >= _HANDED_HOPS:
                turns.cut.append(f"{target.file}::{def_name(func)} after {' -> '.join(route)}")
                return
            _handed_on(
                inner, passed, {}, [*route, f"{target.file}:{node.lineno}"], line,
                every and _every_of(func, node), turns, held, hops + 1, chain,
            )


def _parsed(expression: str) -> Optional[ast.expr]:
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError:
        return None


def _parameter_names(func: ast.AST) -> set[str]:
    args = func.args  # type: ignore[attr-defined]
    return {one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]}


def _bound_again(func: ast.AST, name: str) -> bool:
    return bool([one for one in pathcond.bindings(func, name) if not one.nested])


def _statement_at_line(func: ast.AST, line: int) -> Optional[ast.stmt]:
    """The innermost statement of *func* holding *line*."""
    found: Optional[ast.stmt] = None
    for node in walk(func):
        if (
            isinstance(node, ast.stmt)
            and node is not func
            and node.lineno <= line <= (node.end_lineno or node.lineno)
            and (found is None or node.lineno >= found.lineno)
        ):
            found = node
    return found


def _substituted(value: ast.expr, root: str, given: _Held) -> _Held:
    """*value*, a chain on *root*, spelled on the turn's expression *given* in its place, and on what it equals:
    ``taskSpec.jediTaskID`` of ``spec`` handed ``taskSpec`` is ``taskSpec.jediTaskID``."""
    return _Held(_spelled(value, root, given.text), _spelled(value, root, given.same) if given.same else None)


def _spelled(value: ast.expr, root: str, given: str) -> str:
    """*value*'s text with *root* spelled *given*; a *given* that is not itself a chain is parenthesized."""
    text = ast.unparse(value)
    held = _parsed(given)
    if held is not None and _chain_root(held) is None and not isinstance(held, ast.Call):
        given = f"({given})"
    return given + text[len(root) :] if text.startswith(root) else text


def _changed_before(file: str, func: ast.AST, chain: ast.expr, node: ast.AST, setters) -> bool:
    """Whether something in *func* may change the chain *chain* (``taskSpec.jediTaskID``) on a way to *node*: a
    statement assigning it or a part of it (:func:`pathcond.chain_writes`), or a call on its root or handed it that is
    not placed or assigns its attribute (:meth:`bamboo.codemap.setters.Setters.on`)."""
    statement = node if isinstance(node, ast.stmt) else next(
        (one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None
    )
    if statement is None:
        return True
    parts: list[str] = []
    part = chain
    while isinstance(part, (ast.Attribute, ast.Subscript)):
        parts.append(ast.unparse(part))
        part = part.value
    writers = [one for text in parts for one in pathcond.chain_writes(func, text)]
    if isinstance(chain, ast.Attribute):
        writers += setters.on(file, func, chain)
    return any(one is not statement and pathcond.leads_to(one, statement) for one in writers)


def _elements_of(func: ast.AST, listed: dict[str, _Held]) -> dict[str, _Held]:
    """The names *func* binds, only, as the element of a ``for`` over a parameter of *listed* never bound again: name
    -> the turn's expression the one-element list held."""
    found: dict[str, _Held] = {}
    for parameter, expression in listed.items():
        if [one for one in pathcond.bindings(func, parameter) if not one.nested]:
            continue
        for node in own_nodes(func):
            if (
                isinstance(node, (ast.For, ast.AsyncFor))
                and isinstance(node.iter, ast.Name)
                and node.iter.id == parameter
                and isinstance(node.target, ast.Name)
            ):
                bound = [one for one in pathcond.bindings(func, node.target.id) if not one.nested]
                if len(bound) == 1:
                    found[node.target.id] = expression
    return found


def _any_elements_of(func: ast.AST, carried: dict[str, _Held]) -> dict[str, _Held]:
    """The names *func* binds, only, as the element of a ``for`` over a parameter of *carried* (any list): name -> the
    turn's expression with ``[*]`` -- TaskBuffer.storeJobs' ``for job in jobs``."""
    found: dict[str, _Held] = {}
    for node in own_nodes(func):
        if (
            isinstance(node, (ast.For, ast.AsyncFor))
            and isinstance(node.iter, ast.Name)
            and node.iter.id in carried
            and isinstance(node.target, ast.Name)
            and len([one for one in pathcond.bindings(func, node.target.id) if not one.nested]) == 1
        ):
            held = _substituted(node.iter, node.iter.id, carried[node.iter.id])
            found[node.target.id] = _Held(f"{held.text}[*]", f"{held.same}[*]" if held.same else None)
    return found


def _every_of(func: ast.AST, call: ast.Call) -> bool:
    """Whether every way through *func* runs *call*: as :func:`_every_turn` with the function's body."""
    return _every_turn(func, call)


def _every_turn(loop: ast.AST, call: ast.Call) -> bool:
    """Whether every turn of *loop* reaches *call*: it is in a simple statement of the loop's body itself, and no
    statement before it there may leave the turn (``continue``, ``break``, ``return``, ``raise``)."""
    statement: Optional[ast.AST] = call
    while statement is not None and getattr(statement, "parent", None) is not loop:
        statement = getattr(statement, "parent", None)
    body = loop.body  # type: ignore[attr-defined]
    if statement is None or statement not in body or isinstance(statement, _COMPOUND):
        return False
    return not any(
        isinstance(one, (ast.Continue, ast.Break, ast.Return, ast.Raise))
        for before in body[: body.index(statement)]
        for one in ast.walk(before)
    )


#: Statements holding others: a call in one runs on some of its ways only.
_COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith, ast.Match)


def _functions(
    junctions: Sequence[JunctionNode], function_prints: Sequence[FunctionPrintsNode], trees: dict[str, ast.AST]
) -> dict[int, _Function]:
    functions: dict[int, _Function] = {}
    for junction in junctions:
        for branch in junction.branches:
            sites = mustprints._sites(junction, branch, trees)
            if isinstance(sites, str):
                continue
            for site in sites:
                held = functions.setdefault(id(site.func), _Function(site.func, site.owner.partition("::")[0]))
                held.arms.setdefault(id(site.statement), (site.statement, set()))[1].add(site.line)
    for node in function_prints:
        file = node.owner.partition("::")[0]
        tree = trees.get(file)
        if tree is None or node.anchor is None:
            continue
        mustprints._parented(tree)
        func = _defined_at(tree, node.anchor.line_start)
        if func is None:
            continue
        held = functions.setdefault(id(func), _Function(func, file))
        for statement in node.statements:
            found = mustprints._statement_at(func, statement.line)
            if found is not None:
                held.prints.setdefault(id(found), (found, set()))[1].add(statement.line)
                held.records.setdefault(id(found), []).append(statement)
    return functions


def _calls(
    functions: dict[int, _Function], junctions: Sequence[JunctionNode], record: reach.ReachGraph, writers: set[str]
) -> None:
    """Each function's calls into arms: the lines of its row's edges whose callee holds an arm or reaches one; and,
    for the callees on the way to a point (:attr:`_Function.callees`), those whose callee holds or reaches an arm or a
    table's write (*writers*, the record's owners) -- ``deleteJobOutputReport``'s ``DELETE`` releases a lock row and
    writes no column."""
    holding = set()
    for junction in junctions:
        file = junction.owner.partition("::")[0]
        for branch in junction.branches:
            for line in [branch.line, *branch.other_lines]:
                owner = record.function_at(file, line) if line is not None else None
                if owner is not None:
                    holding.add(owner)
    callers: dict[str, set[str]] = {}
    for caller_row in record.rows.values():
        for call in caller_row.calls:
            callers.setdefault(call.to, set()).add(caller_row.owner)
    reaching_arms = _reaching(holding, callers)
    reaching_writes = _reaching(holding | writers, callers)
    for held in functions.values():
        owner = record.function_at(held.file, getattr(held.func, "lineno", 0))
        row = record.rows.get(owner) if owner is not None else None
        if row is None:
            continue
        for call in row.calls:
            if call.to not in reaching_writes:
                continue
            for line in call.lines or [call.line]:
                statement = mustprints._statement_at(held.func, line)
                if statement is not None:
                    if call.to in reaching_arms:
                        held.calls.setdefault(id(statement), (statement, set()))[1].add(line)
                    held.callees.setdefault(call.to, {}).setdefault(id(statement), (statement, set()))[1].add(line)


def _reaching(holding: set[str], callers: dict[str, set[str]]) -> set[str]:
    """*holding* and every function whose calls reach one of them."""
    found = set(holding)
    stack = list(holding)
    while stack:
        for caller in callers.get(stack.pop(), ()):
            if caller not in found:
                found.add(caller)
                stack.append(caller)
    return found


def _writers(fragment: MapFragment, trees: dict[str, ast.AST], record: reach.ReachGraph) -> set[str]:
    """The reach record's owners of the functions a table's INSERT, UPDATE or DELETE is in
    (:attr:`~bamboo.codemap.models.EntityNode.created_by`, ``updated_by``, ``deleted_by``)."""
    named = {
        owner for entity in fragment.entities for owner in (*entity.created_by, *entity.updated_by, *entity.deleted_by)
    }
    found: set[str] = set()
    for file in sorted({owner.partition("::")[0] for owner in named}):
        tree = trees.get(file)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and f"{file}::{def_name(node)}" in named:
                owner = record.function_at(file, node.lineno)
                if owner is not None:
                    found.add(owner)
    return found


def _defined_at(tree: ast.AST, line: int) -> Optional[ast.AST]:
    """The ``def`` starting at *line*."""
    func = mustprints._function_at(tree, line)
    return func if func is not None and func.lineno == line else None  # type: ignore[attr-defined]


def _owner(held: _Function) -> str:
    return f"{held.file}::{def_name(held.func)}"


def _keeps(held: _Function, calls=None) -> list[ExitKeeps]:
    owner = _owner(held)
    asked = [statement for statement, _lines in (*held.arms.values(), *held.prints.values(), *held.calls.values())]
    entry = [held.func.args]  # type: ignore[attr-defined]

    def lines(kept: set[int], of: dict[int, tuple[ast.stmt, set[int]]]) -> list[int]:
        return sorted({line for key, (_s, held_lines) in of.items() if key in kept for line in held_lines})

    found = []
    for node in own_nodes(held.func):
        if not isinstance(node, EXITS):
            continue
        kept = {id(statement) for statement in flow.kept_from(node, asked)} if asked else set()
        before = _before(held, node, entry)
        carried, ways = _carried_prints(held, node)
        from_entry = before + [one for one in carried if not any(one is other for other in before)]
        must, may = _callees_before(held, node, entry)
        turns = []
        for loop in flow.loops_around(node):
            over = {id(statement) for statement in flow.kept_from(node, asked, over=loop)} if asked else set()
            in_turn = _in_body(before, loop)
            # A flag's ways print in this turn only where every binding carrying it there is in the turn.
            if carried and all(reaching(node, [way.binding], [loop]) for way in ways):
                in_turn += [one for one in _in_body(carried, loop) if not any(one is other for other in in_turn)]
            turn_must, turn_may = _callees_before(held, node, [loop])
            turns.append(
                TurnKeeps(
                    loop=getattr(loop, "lineno", 0),
                    arms=lines(over, held.arms),
                    prints=lines(over, held.prints),
                    calls=lines(over, held.calls),
                    before=_print_lines(held, in_turn),
                    must_calls=turn_must,
                    may_calls=turn_may,
                    names=_names(held, loop, in_turn),
                    ends=_turn_ends(node, loop),
                )
            )
        under, test, in_else = _under(node)
        handler = _caught(node) if isinstance(node, ast.Raise) else None
        arms = _class_arms(held.file, node, handler, calls) if handler is not None else {}
        after_prints, after_calls = _after_handler(held, handler, arms) if handler is not None else ([], {})
        found.append(
            ExitKeeps(
                owner=owner,
                exit=f"{type(node).__name__.lower()}@{node.lineno}",
                arms=lines(kept, held.arms),
                prints=lines(kept, held.prints),
                calls=lines(kept, held.calls),
                turns=turns,
                before=_print_lines(held, from_entry),
                must_calls=must,
                may_calls=may,
                under=under,
                under_test=test,
                under_else=in_else,
                tests=_tests(node),
                caught=handler.lineno if handler is not None else 0,
                handled=_print_lines(held, _handler_prints(held, handler, arms)[0]) if handler is not None else [],
                after_handler=_print_lines(held, after_prints) if handler is not None else [],
                handler_calls=after_calls if handler is not None else {},
            )
        )
    return sorted(found, key=lambda one: int(one.exit.rpartition("@")[2]))


def _fall_offs(held: _Function) -> list[FallOff]:
    """Each statement a run may fall off the function's body after, and each a turn of one of its loops may."""
    owner = _owner(held)
    entry = [held.func.args]  # type: ignore[attr-defined]
    found: list[FallOff] = []
    bodies: list[tuple[Optional[ast.AST], list[ast.stmt]]] = [(None, held.func.body)]  # type: ignore[attr-defined]
    bodies += [(node, node.body) for node in own_nodes(held.func) if isinstance(node, _LOOPS)]
    for loop, body in bodies:
        for last in dict.fromkeys(_ends(body)):
            if not reaching(last, entry):
                continue
            before = _before(held, last, entry, ran=True)
            if loop is not None:
                before = _in_body(before, loop)
            must, may = _callees_before(held, last, [loop] if loop is not None else entry)
            under, test, in_else = _under(last, ran=True, within=loop)
            found.append(
                FallOff(
                    owner=owner,
                    loop=getattr(loop, "lineno", 0),
                    after=last.lineno,
                    before=_print_lines(held, before),
                    must_calls=must,
                    may_calls=may,
                    names=_names(held, loop, before) if loop is not None else [],
                    under=under,
                    under_test=test,
                    under_else=in_else,
                    tests=_tests(last, ran=True, within=loop),
                )
            )
    return sorted(found, key=lambda one: (one.loop, one.after))


def _change_points(
    fragment: MapFragment, functions: dict[int, _Function], trees: dict[str, ast.AST]
) -> list[ChangePoint]:
    """Each :attr:`HeldChange.at` of the fragment's guards, read as a point: the ``if`` over it and the prints on
    every way there, from the entry and from each turn's start."""
    found: list[ChangePoint] = []
    for at in sorted(_change_ats(fragment.guard_froms), key=lambda one: (one.rpartition(":")[0], _line_of(one))):
        file, _, line = at.rpartition(":")
        tree = trees.get(file)
        if tree is None or not line.isdigit():
            continue
        mustprints._parented(tree)
        func = mustprints._function_at(tree, int(line))
        statement = mustprints._statement_at(func, int(line)) if func is not None else None
        if func is None or statement is None:
            continue
        held = functions.get(id(func)) or _Function(func, file)
        before = _before(held, statement, [func.args])  # type: ignore[attr-defined]
        under, test, in_else = _under(statement)
        found.append(
            ChangePoint(
                at=at,
                owner=_owner(held),
                before=_print_lines(held, before),
                turns=[
                    PointTurn(
                        loop=getattr(loop, "lineno", 0),
                        before=_print_lines(held, _in_body(before, loop)),
                        names=_names(held, loop, _in_body(before, loop)),
                    )
                    for loop in flow.loops_around(statement)
                ],
                under=under,
                under_test=test,
                under_else=in_else,
                tests=_tests(statement),
            )
        )
    return found


def _line_of(at: str) -> int:
    line = at.rpartition(":")[2]
    return int(line) if line.isdigit() else 0


def _change_ats(roots: Sequence[BaseModel]) -> set[str]:
    """The :attr:`HeldChange.at` of every change *roots* hold, however deep."""
    found: set[str] = set()
    stack: list[object] = list(roots)
    while stack:
        here = stack.pop()
        if isinstance(here, HeldChange):
            found.add(here.at)
        if isinstance(here, BaseModel):
            for name in type(here).model_fields:
                value = getattr(here, name)
                if isinstance(value, BaseModel):
                    stack.append(value)
                elif isinstance(value, list) and value and isinstance(value[0], BaseModel):
                    stack.extend(value)
    return found


def _loop_targets(held: _Function) -> list[LoopTarget]:
    owner = _owner(held)
    runs = _run_statements(held.func)
    found = []
    for node in own_nodes(held.func):
        if isinstance(node, (ast.For, ast.AsyncFor)):
            found.append(
                LoopTarget(
                    owner=owner,
                    line=node.lineno,
                    iter=ast.unparse(node.iter),
                    targets=_target_names(node),
                    last=node.end_lineno or node.lineno,
                    sure_runs=_sure_runs(node, runs),
                )
            )
        elif isinstance(node, ast.While):
            found.append(
                LoopTarget(
                    owner=owner,
                    line=node.lineno,
                    last=node.end_lineno or node.lineno,
                    sure_runs=_sure_runs(node, runs),
                )
            )
    return sorted(found, key=lambda one: one.line)


def _run_statements(func: ast.AST) -> list[ast.stmt]:
    """The statements of *func* running its own SQL: :func:`sql.executions`' calls, a stored statement's store."""
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    found: dict[int, ast.stmt] = {}
    for run in sql.executions(func):
        statement = mustprints._statement_at(func, run.call.lineno)
        if statement is not None:
            found[id(statement)] = statement
    return list(found.values())


def _sure_runs(loop: ast.For | ast.AsyncFor | ast.While, runs: Sequence[ast.stmt]) -> list[int]:
    """The lines of *runs* every way of one turn of *loop* passes, from the turn's first statement to its end, read as
    :func:`flow.passes_after` reads a run that entered no handler: a ``raise`` ends a way short, and a ``break``,
    ``continue`` or ``return`` before a run is a way that misses it.  getLibForWaitingRunJob_JEDI's turn of 2649 runs
    2656 and 2679 -- the inner loop at 2659 may break -- and not 2667, under that loop's ``if``.  A run of a
    nested loop is in no turn's every way: that loop may go round none."""
    if not loop.body:
        return []
    first = loop.body[0]
    start, end = first.lineno, loop.body[-1].end_lineno or loop.body[-1].lineno
    return sorted(
        {
            one.lineno
            for one in runs
            if start <= one.lineno <= end and (one is first or flow.passes_after(first, one))
        }
    )


def _ends(body: list[ast.stmt]) -> list[ast.stmt]:
    """The statements a run falls off the end of *body* after, with no ``return``, raise, ``continue`` or ``break``."""
    return _ends_of(body[-1]) if body else []


def _ends_of(statement: ast.stmt) -> list[ast.stmt]:
    if isinstance(statement, EXITS):
        return []
    if isinstance(statement, ast.If):
        return _ends(statement.body) + (_ends(statement.orelse) if statement.orelse else [statement])
    if isinstance(statement, _TRIES):
        if statement.finalbody:
            return _ends(statement.finalbody)
        found = _ends(statement.orelse) if statement.orelse else _ends(statement.body)
        for handler in statement.handlers:
            found += _ends(handler.body)
        return found
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return _ends(statement.body)
    if isinstance(statement, _LOOPS):
        breaks: list[ast.stmt] = [
            node
            for node in own_nodes(statement)
            if isinstance(node, ast.Break) and any(loop is statement for loop in flow.loops_around(node)[:1])
        ]
        forever = (
            isinstance(statement, ast.While) and isinstance(statement.test, ast.Constant) and bool(statement.test.value)
        )
        fall = [] if forever else (_ends(statement.orelse) if statement.orelse else [statement])
        return fall + breaks
    if isinstance(statement, ast.Match):
        return [found for case in statement.cases for found in _ends(case.body)] + [statement]
    return [statement]


def _before(held: _Function, point: ast.stmt, start: list, ran: bool = False) -> list[ast.stmt]:
    """The print statements on every way from *start* to *point* -- with *ran*, *point* itself too, a run falling off
    after it having run it.  Empty where no way reaches it."""
    if not reaching(point, start):
        return []
    return [
        statement
        for statement, _lines in held.prints.values()
        if (ran and statement is point) or not reaching(point, start, [statement])
    ]


def _carried_prints(held: _Function, exit_: ast.stmt) -> tuple[list[ast.stmt], list[flow.Carried]]:
    """The prints on every way a flag sends *exit_*'s guard to it (:func:`flow.carried`): those each carrying binding's
    way prints.  copyArchive's ``continue`` at 1152 under ``if hasRecentJobs``: the flag is ``True`` only at 1145,
    after 1146 prints, so every way there printed 1146 though no way from the entry is forced through it.  With the
    carrying ways: a turn holds the prints only where each binding is in it.  None where a carrying way prints
    nothing, or the guard tests no flag."""
    prints = [statement for statement, _lines in held.prints.values()]
    try:
        ways = flow.carried(exit_, prints)
    except ValueError:  # a print of another function among them: none read
        return [], []
    if not ways or not all(way.prints for way in ways):
        return [], []
    first, *others = ways
    return [one for one in first.prints if all(any(one is other for other in way.prints) for way in others)], ways


def _handler_prints(
    held: _Function, handler: ast.ExceptHandler, arms: Optional[dict[int, bool]] = None
) -> tuple[list[ast.stmt], list[ast.stmt]]:
    """*handler*'s print statements on every way through its body, and its call statements so: its statements of its
    own body before any that may leave it (a ``return``, ``raise``, ``continue`` or ``break`` in it), and that one --
    an ``if`` the raised class decides read as its arm's statements (*arms*, :func:`_class_arms`): bridge_recv's
    ``isinstance(e, HarmlessEx)`` prints its debug line for a ``HarmlessEx``."""
    prints: list[ast.stmt] = []
    calls: list[ast.stmt] = []
    for statement in _decided_way(handler.body, arms or {}):
        if id(statement) in held.prints:
            prints.append(statement)
        elif isinstance(statement, (ast.Expr, ast.Assign)) and isinstance(statement.value, ast.Call):
            calls.append(statement)
        if any(isinstance(one, _LEAVING) for one in ast.walk(statement)):
            break
    return prints, calls


#: Statements leaving a body.
_LEAVING = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def _decided_way(statements: Sequence[ast.stmt], arms: dict[int, bool]):
    """*statements* in their order, an ``if`` of *arms* read as the statements of its arm there (``True`` its body,
    ``False`` its ``else``)."""
    for statement in statements:
        if isinstance(statement, ast.If) and id(statement) in arms:
            yield from _decided_way(statement.body if arms[id(statement)] else statement.orelse, arms)
        else:
            yield statement


def _literals_on(way: Sequence[ast.stmt]) -> dict[str, object]:
    """The names *way*'s statements, run in order, leave holding a literal: each ``name = <literal>``, a name bound
    otherwise after it not."""
    held: dict[str, object] = {}
    for statement in way:
        if (
            isinstance(statement, (ast.Assign, ast.AnnAssign))
            and len(pathcond.targets_of(statement)) == 1
            and isinstance(pathcond.targets_of(statement)[0], ast.Name)
            and isinstance(statement.value, ast.Constant)
        ):
            held[pathcond.targets_of(statement)[0].id] = statement.value.value  # type: ignore[attr-defined]
            continue
        for one in walk(statement):
            if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store):
                held.pop(one.id, None)
    return held


def _class_arms(file: str, node: ast.AST, handler: ast.ExceptHandler, calls) -> dict[int, bool]:
    """The ``if``s of *handler* whose test of the caught exception's class the class *node* raises decides, by ``id``,
    with the arm it takes: ``type(e) == C`` / ``is C`` / ``in (C, ...)`` (and their negations) by whether the raised
    class is C, both resolved to their definitions (:meth:`~bamboo.codemap.calls.Types.class_named`, a class
    outside the corpus by its module and name); ``isinstance(e, C)`` true where C is in the raised class's lineage,
    false only where C is a corpus class and the raised class is defined outside it (an outside class cannot derive
    from a corpus one).  ContentsFeeder 415's ``raise Interaction.JEDIFatalError(...)`` takes 457's ``if type(e) ==
    Interaction.JEDIFatalError:``.  None where *calls* is not handed."""
    if calls is None or handler.name is None or not isinstance(node, ast.Raise):
        return {}
    exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    raised = _resolved_class(file, exc, calls) if exc is not None else None
    if raised is None:
        return {}
    found: dict[int, bool] = {}
    for one in walk(handler):
        if isinstance(one, ast.If):
            arm = _class_test(one.test, handler.name, raised, file, calls)
            if arm is not None:
                found[id(one)] = arm
    return found


def _resolved_class(file: str, expression: ast.expr, calls) -> Optional[tuple]:
    """*expression*'s class: ``("corpus", file, ClassDef)`` for one the corpus defines, ``("outside", module, name)``
    for one imported from outside it; ``None`` where it names neither."""
    found = calls.types.class_named(file, expression)
    if found is not None:
        return ("corpus", found[0], found[1])
    outside = calls.types.library_class(file, expression)
    return ("outside", outside[0], outside[1]) if outside is not None else None


def _same_class(one: tuple, other: tuple) -> bool:
    if one[0] != other[0]:
        return False
    return one[1] == other[1] and (one[2] is other[2] if one[0] == "corpus" else one[2] == other[2])


def _class_test(test: ast.expr, name: str, raised: tuple, file: str, calls) -> Optional[bool]:
    """What *test* is for an exception *name* holding an instance of *raised*: ``None`` where it does not say."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _class_test(test.operand, name, raised, file, calls)
        return None if inner is None else not inner
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, right = test.left, test.comparators[0]
        if not _is_type_of(left, name):
            left, right = right, left
        if not _is_type_of(left, name) or _is_type_of(right, name):
            return None
        op = test.ops[0]
        if isinstance(op, (ast.Eq, ast.Is, ast.NotEq, ast.IsNot)):
            same = _named_class_is(right, raised, file, calls)
            return None if same is None else (same if isinstance(op, (ast.Eq, ast.Is)) else not same)
        if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)):
            each = [_named_class_is(one, raised, file, calls) for one in right.elts]
            inside = True if any(one is True for one in each) else (False if all(one is False for one in each) else None)
            return None if inside is None else (inside if isinstance(op, ast.In) else not inside)
        return None
    if (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "isinstance"
        and len(test.args) == 2
        and isinstance(test.args[0], ast.Name)
        and test.args[0].id == name
    ):
        tested = test.args[1].elts if isinstance(test.args[1], ast.Tuple) else [test.args[1]]
        each = [_instance_of(one, raised, file, calls) for one in tested]
        return True if any(one is True for one in each) else (False if all(one is False for one in each) else None)
    return None


def _is_type_of(node: ast.expr, name: str) -> bool:
    """Whether *node* is ``type(<name>)``."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "type"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
    )


def _named_class_is(expression: ast.expr, raised: tuple, file: str, calls) -> Optional[bool]:
    """Whether the class *expression* names is *raised* itself (``type(e) == C``); ``None`` where it is not resolved."""
    tested = _resolved_class(file, expression, calls)
    return None if tested is None else _same_class(tested, raised)


def _instance_of(expression: ast.expr, raised: tuple, file: str, calls) -> Optional[bool]:
    """``isinstance`` of an instance of *raised* and the class *expression* names: true where the class is in the
    raised class's lineage (a corpus base, or a base outside the corpus its bases name), false only where the class is
    the corpus's and *raised* is defined outside it; ``None`` else."""
    tested = _resolved_class(file, expression, calls)
    if tested is None:
        return None
    if _same_class(tested, raised):
        return True
    if raised[0] == "outside":
        return False if tested[0] == "corpus" else None
    for where, cls in calls.types.lineage(raised[1], raised[2]):
        if tested[0] == "corpus" and where == tested[1] and cls is tested[2]:
            return True
        if tested[0] == "outside":
            for base in cls.bases:
                outside = _resolved_class(where, base, calls)
                if outside is not None and _same_class(outside, tested):
                    return True
    return None


def _uncaught(held: _Function) -> list[ExitKeeps]:
    """An exception no handler of the function catches, leaving a turn of each loop or the body: one record each,
    ``uncaught@<the loop's line>`` (``@<the function's line>`` for the body), where a call may raise outside every
    ``try`` of the function catching all.  Its *before*: the prints on every way from the turn's start (the entry) to
    every such call; *may_skip_arms* / *may_skip_prints* / *may_skip_calls*: those reachable from any such call there
    -- under a later ``try`` too, which does not catch what was raised before it -- that the exception may skip.
    process_job_report's first such call (397) is in an early branch that returns: its 472 and the rest raise on the
    other ways, skipping 479 ... 531.  None where nothing may be skipped."""
    owner = _owner(held)
    entry = [held.func.args]  # type: ignore[attr-defined]
    found: list[ExitKeeps] = []
    scopes: list[Optional[ast.AST]] = [None, *(node for node in own_nodes(held.func) if isinstance(node, _LOOPS))]
    for loop in scopes:
        body = loop.body if loop is not None else held.func.body  # type: ignore[attr-defined]
        inside = [node for statement in body for node in (statement, *own_nodes(statement)) if isinstance(node, ast.stmt)]
        raising = [statement for statement in inside if may_raise(statement) and not _caught_all(statement)]
        if not raising:
            continue
        start = [loop] if loop is not None else entry
        killers = [loop] if loop is not None else []
        kept = {id(one) for one in inside}
        arms, prints, calls = (_skipped(of, kept, raising, killers) for of in (held.arms, held.prints, held.calls))
        if not (arms or prints or calls):
            continue
        before = _before_every(held, raising, start)
        found.append(
            ExitKeeps(
                owner=owner,
                exit=f"uncaught@{getattr(loop, 'lineno', 0) or getattr(held.func, 'lineno', 0)}",
                before=_print_lines(held, _in_body(before, loop) if loop is not None else before),
                may_skip_arms=arms,
                may_skip_prints=prints,
                may_skip_calls=calls,
            )
        )
    return found


def _before_every(held: _Function, points: list[ast.stmt], start: list) -> list[ast.stmt]:
    """The print statements on every way from *start* to every one of *points* that a way reaches (:func:`_before`
    of each, kept where each has it)."""
    reached = [point for point in points if reaching(point, start)]
    if not reached:
        return []
    first, *others = sorted(reached, key=lambda one: (one.lineno, one.col_offset))
    found = _before(held, first, start)
    for point in others:
        found = [statement for statement in found if not reaching(point, start, [statement])]
    return found


def _skipped(
    of: dict[int, tuple[ast.stmt, set[int]]], kept: set[int], raising: list[ast.stmt], killers: list[ast.AST]
) -> list[int]:
    """The lines of *of*'s statements among *kept* that are one of *raising* or come after one on a way not passing
    *killers* -- under a ``try`` catching all or not: a raise before that ``try`` is not its to catch."""
    raised = {id(one) for one in raising}
    return sorted(
        {
            line
            for key, (statement, lines) in of.items()
            if key in kept and (id(statement) in raised or reaching(statement, raising, killers))
            for line in lines
        }
    )


def may_raise(statement: ast.stmt) -> bool:
    """Whether *statement* runs a call of its own that may raise into the function -- a simple statement's, a compound
    one's test, iterable, context or ``match`` subject: not a print, a builtin, or a text's or builtin container's
    method.  An explicit ``raise`` is no call that may raise: it is its own exit (``raise@``)."""
    if isinstance(statement, (ast.If, ast.While)):
        parts: list[ast.AST] = [statement.test]
    elif isinstance(statement, (ast.For, ast.AsyncFor)):
        parts = [statement.iter]
    elif isinstance(statement, (ast.With, ast.AsyncWith)):
        parts = [item.context_expr for item in statement.items]
    elif isinstance(statement, ast.Match):
        parts = [statement.subject]
    elif isinstance(statement, (ast.Try, ast.Raise, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) or (
        type(statement).__name__ == "TryStar"
    ):
        return False
    else:
        parts = [statement]
    return any(isinstance(node, ast.Call) and not _quiet(node) for part in parts for node in ast.walk(part))


def _quiet(call: ast.Call) -> bool:
    """Whether *call* is a print, a builtin, or a method of a text literal (``",".join(...)``): a method of any other
    receiver may be the corpus's or a library's, whatever its name."""
    called = call.func
    if isinstance(called, ast.Name):
        return hasattr(builtins, called.id)
    return isinstance(called, ast.Attribute) and (
        called.attr in callfacts.LOG_METHODS or isinstance(called.value, (ast.Constant, ast.JoinedStr))
    )


def _caught_all(node: ast.AST) -> bool:
    """Whether a ``try`` of *node*'s function holds it in its body with a handler catching every exception."""
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, _TRIES) and any(one is child for one in current.body):
            if any(catches_all(handler) for handler in current.handlers):
                return True
        child, current = current, getattr(current, "parent", None)
    return False


def _after_handler(
    held: _Function, handler: ast.ExceptHandler, arms: Optional[dict[int, bool]] = None
) -> tuple[list[ast.stmt], dict[str, list[int]]]:
    """Where *handler* falls on -- no statement on its way through may leave it, the arms the raised class decides
    taken alone (*arms*, :func:`_class_arms`) --: the prints on every way from its end to the end of the turn of the
    outermost loop around it in its function, an inner loop going round as often as it may, or of the function's body
    (:func:`pathcond.passed_on_every_way`: each ``if`` the flags decide taking its arm alone, the literals its way
    binds held -- ContentsFeeder 457's ``taskBroken = True`` for a ``JEDIFatalError`` sends 740's ``if taskBroken or
    taskToFinish:`` to 746), and the calls into arms or writes on some such way (the flow's).  A way ends at a
    ``return``, a raise the function does not catch, a ``continue`` / ``break`` of that loop, or its turn's head."""
    way = list(_decided_way(handler.body, arms or {}))
    if any(isinstance(one, _LEAVING) for statement in way for one in ast.walk(statement)):
        return [], {}
    start = [way[-1]]
    loops = flow.loops_around(handler)
    loop = loops[-1] if loops else None
    scope = loop if loop is not None else held.func
    ends: list[ast.AST] = list(dict.fromkeys(_ends(scope.body)))  # type: ignore[attr-defined]
    over: list[ast.AST] = [loop] if loop is not None else []
    for node in own_nodes(scope):
        if isinstance(node, (ast.Continue, ast.Break)):
            around = flow.loops_around(node)
            if around and around[0] is loop:
                ends.append(node)
                over.append(node)
        elif isinstance(node, ast.Return) or (isinstance(node, ast.Raise) and _caught(node) is None):
            ends.append(node)
            over.append(node)
    killers: list[ast.AST] = [loop] if loop is not None else []
    reached = [end for end in ends if reaching(end, start, killers)]
    if not reached:
        return [], {}
    inside = {id(one) for one in ast.walk(handler)}
    passed = {id(one) for one in pathcond.passed_on_every_way(held.func, way[-1], _literals_on(way), ends=over)}
    prints = [
        statement for statement, _lines in held.prints.values() if id(statement) not in inside and id(statement) in passed
    ]
    calls: dict[str, list[int]] = {}
    for callee, statements in held.callees.items():
        lines = sorted(
            {line for statement, held_lines in statements.values() if reaching(statement, start, killers) for line in held_lines}
        )
        if lines:
            calls[callee] = lines
    return prints, calls


def _handled_by(
    functions: dict[int, _Function], found: list[ExitKeeps], ends: list[FallOff], record: reach.ReachGraph, calls=None
) -> None:
    """Fill each caught raise's :attr:`~bamboo.codemap.models.ExitKeeps.handled_by`: the functions its handler calls on
    every way through its body that print on every way through themselves -- every end of theirs (a ``return``, a
    raise no handler of theirs catches, a fall off the body) has the print before it, or, where no one print does,
    has one of their prints before it."""
    ways: dict[str, list[set[int]]] = {}
    for one in found:
        if one.exit.startswith("return") or (one.exit.startswith("raise") and not one.caught):
            ways.setdefault(one.owner, []).append(set(one.before))
    for end in ends:
        if not end.loop:
            ways.setdefault(end.owner, []).append(set(end.before))
    # A print every end has before it; else, where every end has one, those -- each way prints one of them
    # (dump_error_message: one outside an except block, another inside).
    every = {
        owner: sorted(set.intersection(*held) or (set.union(*held) if all(held) else set()))
        for owner, held in ways.items()
        if held
    }
    named = {}
    for held in functions.values():
        reached = record.function_at(held.file, getattr(held.func, "lineno", 0))
        if reached is not None:
            named[reached] = _owner(held)
    keeps = {(one.owner, one.exit): one for one in found if one.caught}
    for held in functions.values():
        row = record.rows.get(record.function_at(held.file, getattr(held.func, "lineno", 0)) or "")
        if row is None:
            continue
        for node in own_nodes(held.func):
            if not isinstance(node, ast.Raise):
                continue
            keep = keeps.get((_owner(held), f"raise@{node.lineno}"))
            handler = _caught(node)
            if keep is None or handler is None:
                continue
            for statement in _handler_prints(held, handler, _class_arms(held.file, node, handler, calls))[1]:
                for call in row.calls:
                    if statement.lineno in (call.lines or [call.line]):
                        callee = named.get(call.to)
                        if callee is not None and every.get(callee):
                            keep.handled_by[callee] = every[callee]


def _in_body(statements: list[ast.stmt], loop: ast.AST) -> list[ast.stmt]:
    """Of *statements*, those *loop*'s body holds: a turn's share of the entry's prints on every way."""
    return [statement for statement in statements if loop in flow.loops_around(statement)]


def _print_lines(held: _Function, statements: list[ast.stmt]) -> list[int]:
    return sorted({line for statement in statements for line in held.prints[id(statement)][1]})


def _callees_before(
    held: _Function, point: ast.stmt, start: list
) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    """The callees every way from *start* to *point* runs a call of, and those only some way does, each with the
    lines of its calls on a way there; a way ends where it comes back to *start* (a turn's loop header).  *point*'s
    own calls ran: an exit's before it leaves, the statement a run fell off after.  A run falling off after a loop's
    header went through its body any number of times: the flow reads a ``for`` at its start, before any turn, so a
    call in the body is on some way there when it is reached at all."""
    must: dict[str, list[int]] = {}
    may: dict[str, list[int]] = {}
    if not reaching(point, start):
        return must, may
    for callee, sites in sorted(held.callees.items()):
        statements = [statement for statement, _lines in sites.values()]
        on_way = [
            statement
            for statement in statements
            if statement is point
            or (
                reaching(statement, start)
                and (point in flow.loops_around(statement) or reaching(point, [statement], start))
            )
        ]
        if not on_way:
            continue
        lines = sorted({line for statement in on_way for line in sites[id(statement)][1]})
        if point in on_way or not reaching(point, start, statements):
            must[callee] = lines
        else:
            may[callee] = lines
    return must, may


def _under(node: ast.stmt, ran: bool = False, within: Optional[ast.AST] = None) -> tuple[int, str, bool]:
    """The innermost ``if`` whose branch holds *node* -- in *within*'s body where it is a loop: a turn's end is not
    decided by a test around the loop --: its line, its test as spelled, and whether *node* is in its ``else``;
    with *ran* and *node* an ``if`` itself -- a run fell off its missing ``else`` -- that ``if``, its ``else``."""
    if ran and isinstance(node, ast.If):
        return node.lineno, ast.unparse(node.test), True
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and current is not within and not isinstance(current, _SCOPES):
        if isinstance(current, ast.If):
            in_else = not any(one is child for one in current.body)
            return current.lineno, ast.unparse(current.test), in_else
        child, current = current, getattr(current, "parent", None)
    return 0, "", False


def _tests(node: ast.stmt, ran: bool = False, within: Optional[ast.AST] = None) -> list[EnclosingTest]:
    """Every ``if`` whose branch holds *node*, outermost first -- in *within*'s body where it is a loop --, as
    :func:`_under` reads the innermost (its last): with *ran* and *node* an ``if`` itself, that ``if``'s ``else``
    innermost.  Each with the innermost loop holding it."""
    found: list[EnclosingTest] = []
    if ran and isinstance(node, ast.If):
        found.append(_enclosing(node, True))
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and current is not within and not isinstance(current, _SCOPES):
        if isinstance(current, ast.If):
            found.append(_enclosing(current, not any(one is child for one in current.body)))
        child, current = current, getattr(current, "parent", None)
    return found[::-1]


def attach_print_tests(function_prints: Sequence[FunctionPrintsNode], modules: Sequence[SourceModule]) -> int:
    """Fill each print's :attr:`~bamboo.codemap.models.PrintStatement.tests`: every ``if`` of its function whose branch
    holds it, outermost first (:func:`_tests`), the statement located as the loop prints locate it
    (:func:`mustprints._statement_at`).  Returns how many prints an ``if`` holds."""
    trees = {module.rel_path: module.tree for module in modules}
    found = 0
    for node in function_prints:
        tree = trees.get(node.owner.partition("::")[0])
        if tree is None:
            continue
        for statement in node.statements:
            func = mustprints._function_at(tree, statement.line)
            held = mustprints._statement_at(func, statement.line) if func is not None else None
            statement.tests = _tests(held) if held is not None else []
            found += bool(statement.tests)
    return found


def _enclosing(test: ast.If, orelse: bool) -> EnclosingTest:
    loops = flow.loops_around(test)
    return EnclosingTest(
        line=test.lineno, test=ast.unparse(test.test), orelse=orelse, loop=getattr(loops[0], "lineno", 0) if loops else 0
    )


def _caught(node: ast.Raise) -> Optional[ast.ExceptHandler]:
    """The handler catching *node*, of the innermost ``try`` of its function holding it in its body with one that
    catches every exception or names the raised class as the raise spells it; None where none does."""
    raised = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    spelled = ast.unparse(raised) if raised is not None else ""
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, _TRIES) and any(one is child for one in current.body):
            for handler in current.handlers:
                if catches_all(handler) or (spelled and spelled in _handled(handler)):
                    return handler
        child, current = current, getattr(current, "parent", None)
    return None


def _handled(handler: ast.ExceptHandler) -> list[str]:
    """The classes *handler* names, as spelled."""
    kind = handler.type
    if kind is None:
        return []
    return [ast.unparse(one) for one in (kind.elts if isinstance(kind, ast.Tuple) else [kind])]


def raise_taken(file: str, node: ast.Raise, calls) -> tuple[bool, list[ast.ExceptHandler]]:
    """Whether a ``try`` of *node*'s function takes what it raises -- one holding it in its body, innermost first, has
    a handler that takes it for sure (:func:`_handler_takes`) --; where none does, the handlers that may, which the map
    cannot tell (a class not resolved; a bare ``raise`` or a raised name under a handler naming classes).  A run
    raising where one takes it goes on in the function: getUserParameter's ``raise RuntimeError("Commit error")``
    (entity_module.py 3003, pin s) is taken by 3006's ``except Exception:``, which hands the values back at 3010.
    ``(False, [])``: what it raises leaves the function."""
    raised_by = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    raised = _exception_class(file, raised_by, calls) if raised_by is not None else None
    spelled = ast.unparse(raised_by) if raised_by is not None else ""
    may: list[ast.ExceptHandler] = []
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, _TRIES) and any(one is child for one in current.body):
            for handler in current.handlers:
                taken = _handler_takes(handler, raised, spelled, file, calls)
                if taken is True:
                    return True, []
                if taken is None:
                    may.append(handler)
        child, current = current, getattr(current, "parent", None)
    return False, may


def _handler_takes(
    handler: ast.ExceptHandler, raised: Optional[tuple], spelled: str, file: str, calls
) -> Optional[bool]:
    """Whether *handler* takes an exception of *raised* (``None``: not resolved, *spelled* as the raise spells it):
    true where it catches every exception or a class it names is *raised* or a base of it, false where every class
    it names is decided not to be; ``None`` else."""
    if catches_all(handler):
        return True
    named = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    each: list[Optional[bool]] = []
    for one in named:
        if one is None:
            continue
        tested = _exception_class(file, one, calls)
        if raised is None or tested is None:
            each.append(True if spelled and ast.unparse(one) == spelled else None)
        else:
            each.append(_derives(raised, tested, calls))
    if any(one is True for one in each):
        return True
    return False if all(one is False for one in each) else None


def _exception_class(file: str, expression: ast.expr, calls) -> Optional[tuple]:
    """*expression*'s class as :func:`_resolved_class` reads it, or ``("builtin", "builtins", name)`` for a builtin
    exception class it names (a name the module neither declares nor imports); ``None`` where it names neither."""
    found = _resolved_class(file, expression, calls) if calls is not None else None
    if found is not None:
        return found
    if isinstance(expression, ast.Name):
        builtin = getattr(builtins, expression.id, None)
        if isinstance(builtin, type) and issubclass(builtin, BaseException):
            return ("builtin", "builtins", expression.id)
    return None


def _derives(raised: tuple, tested: tuple, calls) -> Optional[bool]:
    """Whether *raised* is *tested* or derives from it: a builtin by Python's own classes; a corpus class through its
    lineage (:meth:`~bamboo.codemap.calls.Types.lineage`), false where every base outside the corpus it reaches is a
    builtin none of which derives from *tested*; a class of a library only where it is *tested* (``None`` else -- its
    bases are not read)."""
    if _same_class(raised, tested):
        return True
    if raised[0] == "builtin":
        if tested[0] == "builtin":
            return issubclass(getattr(builtins, raised[2]), getattr(builtins, tested[2]))
        return False
    if raised[0] == "outside":
        return False if tested[0] == "corpus" else None
    unknown = False
    for where, cls in calls.types.lineage(raised[1], raised[2]):
        if tested[0] == "corpus" and where == tested[1] and cls is tested[2]:
            return True
        for base in calls.types.run_bases(where, cls):
            if calls.types.class_named(where, pathcond.unsubscripted(base)) is not None:
                continue
            outside = _exception_class(where, base, calls)
            if outside is None or outside[0] != "builtin":
                if outside is not None and _same_class(outside, tested):
                    return True
                unknown = True
                continue
            if tested[0] == "builtin" and _derives(outside, tested, calls):
                return True
    return None if unknown else False


def _turn_ends(node: ast.stmt, loop: ast.AST) -> str:
    """What *node*, an exit in *loop*'s body, ends of the loop (:attr:`TurnKeeps.ends`)."""
    if isinstance(node, (ast.Continue, ast.Break)):
        if not any(one is loop for one in flow.loops_around(node)[:1]):
            return ""
        return TURN_ENDS_TURN if isinstance(node, ast.Continue) else TURN_ENDS_LOOP
    if isinstance(node, ast.Raise):
        handler = _caught(node)
        if handler is not None and loop in flow.loops_around(handler):
            return ""
    return TURN_ENDS_LOOP


def _target_names(loop: ast.AST) -> list[str]:
    target = getattr(loop, "target", None)
    if target is None:
        return []
    return [node.id for node in ast.walk(target) if isinstance(node, ast.Name)]


def _statement_of(node: ast.AST) -> Optional[ast.AST]:
    current: Optional[ast.AST] = node
    while current is not None and not isinstance(current, (ast.stmt, ast.ExceptHandler)):
        current = getattr(current, "parent", None)
    return current


def _binding_sites(func: ast.AST, name: str) -> list[ast.AST]:
    """The statements of *func* itself binding *name* (a ``for``, an assignment, a handler's ``as``...)."""
    sites: list[ast.AST] = []
    for binding in pathcond.bindings(func, name):
        if binding.nested or isinstance(binding.site, ast.arg):
            continue
        site = binding.site if isinstance(binding.site, (ast.stmt, ast.ExceptHandler)) else _statement_of(binding.site)
        if site is not None and all(site is not one for one in sites):
            sites.append(site)
    return sites


def _this_turns(func: ast.AST, loop: ast.AST, name: str, at: ast.AST) -> bool:
    """Whether *name* read at *at* holds what *loop*'s header bound it to in this turn: its only binding reaching
    *at* is the loop's."""
    live = reaching(at, _binding_sites(func, name))
    return len(live) == 1 and live[0] is loop


def _names(held: _Function, loop: ast.AST, before: list[ast.stmt]) -> list[TargetName]:
    """Of the print statements *before* (on every way from *loop*'s turn start to a point), the holes holding the
    loop's target: a hole spelling it; a bind map printed whole one of whose entries is filled from it; a hole of the
    logger's mark, the logger made from it in the turn."""
    targets = _target_names(loop)
    if not targets:
        return []
    func = held.func
    found: dict[tuple, TargetName] = {}
    for statement in before:
        made = _mark_made(func, loop, statement)
        for record in held.records.get(id(statement), []):
            for row in record.rows:
                for hole in row.holes:
                    named = _hole_names(func, loop, targets, statement, hole.expression)
                    if named is not None:
                        target, map_name, key = named
                        found[(record.line, hole.expression, map_name, key, False)] = TargetName(
                            line=record.line, expression=hole.expression, target=target, map=map_name, key=key
                        )
                if made is None:
                    continue
                for hole in row.prefix_holes:
                    named = _hole_names(func, loop, targets, made, hole.expression)
                    if named is not None and not named[1]:
                        found[(record.line, hole.expression, "", "", True)] = TargetName(
                            line=record.line, expression=hole.expression, target=named[0], mark=True
                        )
    return sorted(found.values(), key=lambda one: (one.line, one.mark, one.expression, one.map))


def _hole_names(
    func: ast.AST, loop: ast.AST, targets: list[str], at: ast.AST, expression: str
) -> Optional[tuple[str, str, str]]:
    """``(target, map, key)`` where *expression*, read at *at*, holds this turn's target: the name itself, or a map
    printed whole one of whose entries every way fills from it (*map*, *key*)."""
    try:
        read = ast.parse(expression, mode="eval").body
    except SyntaxError:
        return None
    if isinstance(read, ast.Name) and read.id in targets and _this_turns(func, loop, read.id, at):
        return read.id, "", ""
    printed = mapentries.printed_map(read)
    if not printed:
        return None
    for target in targets:
        key = _map_filled_from(func, loop, printed, target, at)
        if key:
            return target, printed, key
    return None


def _map_filled_from(func: ast.AST, loop: ast.AST, name: str, target: str, at: ast.AST) -> str:
    """The key of *name*'s entry filled from this turn's *target* on every way from the turn's start to *at*, after
    the map was last bound and after any other fill of the key; empty where none is."""
    fills: dict[str, list[ast.AST]] = {}
    others: dict[str, list[ast.AST]] = {}
    for node in own_nodes(loop):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        aimed = node.targets[0]
        if (
            isinstance(aimed, ast.Subscript)
            and isinstance(aimed.value, ast.Name)
            and aimed.value.id == name
            and isinstance(aimed.slice, ast.Constant)
            and isinstance(aimed.slice.value, str)
        ):
            holds = isinstance(node.value, ast.Name) and node.value.id == target
            if holds and _this_turns(func, loop, target, node):
                fills.setdefault(aimed.slice.value, []).append(node)
            else:
                others.setdefault(aimed.slice.value, []).append(node)
        elif isinstance(aimed, ast.Name) and aimed.id == name and isinstance(node.value, ast.Dict):
            for key_node, value in zip(node.value.keys, node.value.values, strict=True):
                if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                    holds = isinstance(value, ast.Name) and value.id == target
                    if holds and _this_turns(func, loop, target, node):
                        fills.setdefault(key_node.value, []).append(node)
                    else:
                        others.setdefault(key_node.value, []).append(node)
    if not fills or not reaching(at, [loop]):
        return ""
    bound = _binding_sites(func, name)
    for key, filled in sorted(fills.items()):
        stale = [loop, *[site for site in bound if all(site is not fill for fill in filled)], *others.get(key, [])]
        if not reaching(at, stale, filled):
            return key
    return ""


def _mark_made(func: ast.AST, loop: ast.AST, printed: ast.stmt) -> Optional[ast.AST]:
    """The statement making the logger *printed* prints through, where it is a name whose one binding reaching
    *printed* sits in *loop*'s body and every way from the turn's start to *printed* runs it:
    ``tmpLog = MsgWrapper(self.logger, f"<jediTaskID={jediTaskID} ...>")``."""
    call = getattr(printed, "value", None)
    receiver = getattr(getattr(call, "func", None), "value", None)
    if not isinstance(receiver, ast.Name):
        return None
    live = reaching(printed, _binding_sites(func, receiver.id))
    if len(live) != 1 or loop not in flow.loops_around(live[0]):
        return None
    made = live[0]
    if reaching(printed, [loop], [made]):
        return None
    return made


def _print_loops(held: _Function) -> list[PrintLoops]:
    owner = _owner(held)
    found = []
    for statement, lines in held.prints.values():
        loops = [getattr(loop, "lineno", 0) for loop in flow.loops_around(statement)]
        if loops:
            found += [PrintLoops(owner=owner, line=line, loops=loops) for line in sorted(lines)]
    return sorted(found, key=lambda one: one.line)
