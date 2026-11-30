"""The names a loop's own turns carry, read by a later turn's cut: :class:`TurnCarry` on :class:`LoopTarget`.

The querier's P61 stage 2 (MT-ready-stuck 3), for P26's loop cut turns: getTasksToBeProcessed_JEDI's loop at 3297 (pin
s) cuts a task's turn at 3329 -- ``skipping no pmerge or jumbo`` at 3325 -- under 3301's ``maxNumJobs is not None and
maxNumJobs <= 0 or ...``.  ``maxNumJobs`` is the parameter, printed at 3225 before the loop, and 3495 takes it down by
each chunk a turn took (``maxNumJobs -= ...``): a task's turn is cut for what the turns before it took, which no
record said.

A loop carries a name where a read of it in the loop is reached both by a binding in the loop's body off the name's
own value (``x = f(x)``) or augmented (``x -= n``), and by a binding outside the loop or the function's entry
(:func:`bamboo.codemap.pathcond.held_at`).  Its record (:func:`carry`): the bindings before, the prints before the loop
of the value it starts with, each rebinding -- the loops and ``if``s of the turn holding it, the turn's prints around
it (:class:`TurnPrints`), the calls every way to it passes, the ways of what it takes off (the value reader's, the
carried name's own read left out) --, the tests reading it where a rebinding reaches, and the cuts among them.

:func:`carry` reads any loop and name; :func:`attach` asks it only for the names a :class:`LoopCutNode`'s conditions
read where a rebinding reaches, of the cut's own loop or a loop around it (the cuts in 3370's turns read
``numNewTaskWithJumbo``, which 3297 carries).  Widening to every carried name a test of its loop reads is the one
choice in :func:`attach`: P26 reads cuts, and a record no reader reads is checked by none.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from typing import Any, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.models import (
    CarryStep,
    HeldSource,
    KeyStop,
    LoopTarget,
    MapFragment,
    TurnCarry,
)
from bamboo.codemap.panda import exitkeeps, flow, mustprints

#: What runs elsewhere than the body holding it.
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def attach(fragment: MapFragment, modules: Any, values: Any) -> int:
    """Fill :attr:`LoopTarget.carried` for the names the loop cuts' conditions read where a rebinding of a loop around
    reaches; a carrying loop with no LoopTarget gets one.  *values*: the value reader (:func:`heldfrom.value_reader`),
    none to leave each step's sources out.  Returns how many names are carried."""
    trees = {module.rel_path: module.tree for module in modules}
    prints: dict[str, dict[int, list[str]]] = defaultdict(dict)
    for node in fragment.function_prints:
        for statement in node.statements:
            prints[node.owner.partition("::")[0]][statement.line] = [
                hole.expression for row in statement.rows for hole in row.holes or []
            ]
    callees: dict[tuple[str, int], set[str]] = defaultdict(set)
    for row in fragment.reach_graph:
        for binding in row.call_bindings:
            if binding.to:
                callees[(row.owner.partition("::")[0], binding.line)].add(binding.to)
    targets = {(one.owner.partition("::")[0], one.line): one for one in fragment.loop_targets}
    cut_of: dict[tuple[str, int, str], list[int]] = defaultdict(list)
    held: dict[tuple[str, int], tuple[ast.AST, ast.AST]] = {}
    for cut in fragment.loop_cuts:
        file = cut.owner.partition("::")[0]
        tree = trees.get(file)
        line = cut.anchor.line_start if cut.anchor is not None else None
        if tree is None or line is None:
            continue
        mustprints._parented(tree)
        func = mustprints._function_at(tree, line)
        place = mustprints._statement_at(func, line) if func is not None else None
        loop = _loop_at(func, cut.loop_line) if func is not None else None
        if func is None or place is None or loop is None:
            continue
        tests = [up for up in pathcond.ancestors(place) if isinstance(up, ast.If) and _under(up, *loop.body)]  # type: ignore[attr-defined]
        for carrier in [loop, *_loops_around(loop, func)]:
            for name in sorted({one.id for test in tests for one in ast.walk(test.test) if isinstance(one, ast.Name)}):
                reads = [one for test in tests for one in ast.walk(test.test) if isinstance(one, ast.Name) and one.id == name]
                if any(_carried_at(func, carrier, name, read) for read in reads):
                    cut_of[(file, carrier.lineno, name)].append(line)  # type: ignore[attr-defined]
                    held[(file, carrier.lineno)] = (func, carrier)  # type: ignore[attr-defined]
    found = 0
    for (file, line, name), cuts in sorted(cut_of.items()):
        func, loop = held[(file, line)]
        record = carry(file, func, loop, name, prints.get(file, {}), callees, values)
        if record is None:
            continue
        record.cuts = sorted(set(cuts))
        target = targets.get((file, line))
        if target is None:
            target = LoopTarget(
                owner=f"{file}::{getattr(func, 'name', '')}",
                line=getattr(loop, "lineno", 0),
                iter=ast.unparse(loop.iter) if isinstance(loop, ast.For) else "",
                targets=_target_names(loop),
                last=int(getattr(loop, "end_lineno", 0) or getattr(loop, "lineno", 0)),
            )
            fragment.loop_targets.append(target)
            targets[(file, line)] = target
        target.carried = sorted([*target.carried, record], key=lambda one: one.name)
        found += 1
    return found


def carry(
    file: str,
    func: ast.AST,
    loop: ast.AST,
    name: str,
    prints: dict[int, list[str]],
    callees: dict[tuple[str, int], set[str]],
    values: Any = None,
) -> Optional[TurnCarry]:
    """*loop*'s record of *name* (:class:`TurnCarry`, :attr:`TurnCarry.cuts` left to the caller), or None where its
    turns do not carry it.  *prints*: the function's file's print lines and their holes' expressions; *callees*: the
    placed callees by file and line."""
    sites = _rebindings(loop, name)
    if not sites:
        return None
    reads = [
        one
        for one in _own(loop)
        if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load) and one.id == name
    ]
    before: set[int] = set()
    outside: set[int] = set()
    for read in reads:
        reached = _reached(func, name, read)
        if any(site is one for site in reached for one in sites):
            out = [site for site in reached if site is func.args or not _under(site, loop)]  # type: ignore[attr-defined]
            before |= {0 if site is func.args else site.lineno for site in out}  # type: ignore[attr-defined]
            outside |= {id(site) for site in out}
    if not before:
        return None
    statements = {line: mustprints._statement_at(func, line) for line in prints}
    shown = {line: statement for line, statement in statements.items() if statement is not None}
    before_prints = []
    for line, holes in sorted(prints.items()):
        statement = shown.get(line)
        if statement is None or _under(statement, loop) or not any(name in _names_in(hole) for hole in holes):
            continue
        reached = _reached(func, name, statement)
        if reached and all(id(site) in outside for site in reached):
            before_prints.append(line)
    tests = [
        one
        for one in _own(loop)
        if isinstance(one, (ast.If, ast.While))
        and one is not loop
        and any(
            isinstance(read, ast.Name)
            and read.id == name
            and any(site is mine for site in _reached(func, name, read) for mine in sites)
            for read in ast.walk(one.test)
        )
    ]
    return TurnCarry(
        name=name,
        before=sorted(before),
        before_prints=before_prints,
        rebinds=[_step(file, func, loop, name, site, shown, callees, values) for site in sites],
        reads=sorted({one.lineno for one in tests}),
    )


def _step(
    file: str,
    func: ast.AST,
    loop: ast.AST,
    name: str,
    site: ast.stmt,
    prints: dict[int, ast.stmt],
    callees: dict[tuple[str, int], set[str]],
    values: Any,
) -> CarryStep:
    others = {line: statement for line, statement in prints.items() if statement is not site}
    calls = []
    for statement in _own(loop):
        if (
            isinstance(statement, ast.stmt)
            and not isinstance(statement, (ast.If, ast.For, ast.While, ast.Try, ast.With))
            and statement.lineno < site.lineno
            and callees.get((file, statement.lineno))
            and flow.passes_before(site, [statement], once=flow.turn_loops(statement, site))
        ):
            calls.append(statement.lineno)
    sources: list[HeldSource] = []
    stops: list[KeyStop] = []
    if values is not None:
        at = f"{file}:{site.lineno}"
        ways = [way for operand in _operands(site, name) for way in values.read(operand, site, file, func)]
        sources, stops = values.said(ways, name, at)
    between = [up for up in flow.loops_around(site) if up is not loop and _under(up, loop)]
    return CarryStep(
        line=site.lineno,
        op=f"{_OPERATORS.get(type(site.op), '?')}=" if isinstance(site, ast.AugAssign) else "=",
        loops=[up.lineno for up in between],  # type: ignore[attr-defined]
        tests=exitkeeps._tests(site, within=loop),
        prints=mustprints._turn_prints(func, site, loop, others),
        calls=sorted(set(calls)),
        sources=sources,
        stops=stops,
    )


#: An augmented assignment's operator as it is written before ``=``.
_OPERATORS = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
    ast.FloorDiv: "//",
    ast.Mod: "%",
    ast.Pow: "**",
    ast.BitOr: "|",
    ast.BitAnd: "&",
    ast.BitXor: "^",
    ast.LShift: "<<",
    ast.RShift: ">>",
    ast.MatMult: "@",
}


def _rebindings(loop: ast.AST, name: str) -> list[ast.stmt]:
    """The statements of *loop*'s body binding *name* by an augmented assignment or off its own value."""
    found: list[ast.stmt] = []
    for node in _own(loop):
        if not isinstance(node, ast.stmt) or not _under(node, *loop.body):  # type: ignore[attr-defined]
            continue
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            found.append(node)
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == name
            and name in _names(node.value)
        ):
            found.append(node)
    return sorted(found, key=lambda one: one.lineno)


def _operands(site: ast.stmt, name: str) -> list[ast.expr]:
    """What *site* takes off or adds: an augmented assignment's value, or the largest parts of a value read off the
    name that do not read it -- whole where it does not."""
    value = site.value if isinstance(site, (ast.AugAssign, ast.Assign)) else None
    if value is None:
        return []
    found: list[ast.expr] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.expr) and name not in _names(node):
            found.append(node)
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(value)
    return found


def _carried_at(func: ast.AST, loop: ast.AST, name: str, read: ast.Name) -> bool:
    """Whether *read* is reached by a rebinding of *name* in *loop*'s body and by a binding outside the loop."""
    sites = _rebindings(loop, name)
    if not sites:
        return False
    reached = _reached(func, name, read)
    return any(site is one for site in reached for one in sites) and any(
        site is func.args or not _under(site, loop) for site in reached  # type: ignore[attr-defined]
    )


def _reached(func: ast.AST, name: str, read: ast.AST) -> tuple[ast.AST, ...]:
    try:
        return pathcond.held_at(func, name, read).sites  # type: ignore[arg-type]
    except ValueError:
        return ()


def _loop_at(func: ast.AST, line: int) -> Optional[ast.AST]:
    return next((one for one in _own(func) if isinstance(one, (ast.For, ast.While)) and one.lineno == line), None)


def _loops_around(loop: ast.AST, func: ast.AST) -> list[ast.AST]:
    """The loops of *func* holding *loop*, inside out."""
    found: list[ast.AST] = []
    for up in pathcond.ancestors(loop):
        if up is func:
            break
        if isinstance(up, (ast.For, ast.While)):
            found.append(up)
    return found


def _own(scope: ast.AST) -> list[ast.AST]:
    """The nodes of *scope*'s own body: a nested function or class runs elsewhere."""
    found: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))
    return found


def _under(node: ast.AST, *blocks: ast.AST) -> bool:
    return any(node is one or any(up is one for up in pathcond.ancestors(node)) for one in blocks)


def _names(node: ast.AST) -> set[str]:
    return {one.id for one in ast.walk(node) if isinstance(one, ast.Name)}


def _names_in(expression: str) -> set[str]:
    try:
        return _names(ast.parse(expression, mode="eval"))
    except SyntaxError:
        return set()


def _target_names(loop: ast.AST) -> list[str]:
    target = getattr(loop, "target", None)
    return [one.id for one in ast.walk(target) if isinstance(one, ast.Name)] if target is not None else []
