"""The values a function's call hands back, for a function a call in an ``if`` or ``while`` test reads
(:class:`~bamboo.codemap.models.CallReturns`).

EntityModule.get_share_for_task (pin s, entity_module 795) takes the first leaf share for which ``if
self.compare_share_task(share, task):`` holds.  Which leaf a task gets is which of compare_share_task's returns its run
comes to, and no record said a call's value: a guard reads names, not ``self.compare_share_task(...)``; an exit's
record (:class:`~bamboo.codemap.models.ExitKeeps`) is kept for a function holding arms or prints only, and says no
value.

One record per function such a call reads, the call placed by the reach rows (:attr:`ReachNode.calls`, matched to the
test's call by the callee's text and line).  Each ``return`` of the function's own body, with its value -- a
constant's text, else the value reader's ways at the ``return`` --, the ``if``s holding it (as
:func:`exitkeeps._tests` reads them for an exit), and the ``except`` whose body holds it; and each end of the body a
run falls off (:func:`exitkeeps._ends`, reached from the entry), whose value is ``None``.  A generator's or a
coroutine's call hands back no return: such a function has no record."""

from __future__ import annotations

import ast
from collections import defaultdict
from typing import Any, Optional, Sequence

from bamboo.codemap.calls import def_named, own_nodes
from bamboo.codemap.models import CallReturns, MapFragment, ReturnRead
from bamboo.codemap.panda import exitkeeps, mustprints
from bamboo.codemap.reaching import reaching

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def attach(fragment: MapFragment, modules: Sequence[Any], values: Any = None) -> int:
    """Fill :attr:`MapFragment.call_returns`.  *values*: the value reader (:func:`heldfrom.value_reader`), none to
    leave a value that is no constant without its ways.  Returns how many functions have a record."""
    trees = {module.rel_path: module.tree for module in modules}

    def function(owner: str) -> Optional[tuple[str, ast.AST]]:
        file, _sep, name = owner.partition("::")
        tree = trees.get(file)
        if tree is None:
            return None
        mustprints._parented(tree)
        found = def_named(tree, name)
        return (file, found) if found is not None else None

    tests: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for row in fragment.reach_graph:
        held = function(row.owner)
        if held is None:
            continue
        file, func = held
        placed: dict[tuple[str, int], set[str]] = defaultdict(set)
        for edge in row.calls:
            if edge.how == "call":
                for line in edge.lines or [edge.line]:
                    placed[(edge.callee, line)].add(edge.to)
        if not placed:
            continue
        for node in own_nodes(func):
            if not isinstance(node, (ast.If, ast.While)):
                continue
            for call in ast.walk(node.test):
                if isinstance(call, ast.Call):
                    for to in placed.get((ast.unparse(call.func)[:80], call.lineno), ()):
                        tests[to].add((file, node.lineno))
    found: list[CallReturns] = []
    for owner in sorted(tests):
        held = function(owner)
        if held is None:
            continue
        file, func = held
        if isinstance(func, ast.AsyncFunctionDef) or any(
            isinstance(node, (ast.Yield, ast.YieldFrom)) for node in own_nodes(func)
        ):
            continue
        found.append(
            CallReturns(
                owner=owner,
                line=func.lineno,  # type: ignore[attr-defined]
                tests=[f"{at}:{line}" for at, line in sorted(tests[owner])],
                returns=_returns(file, func, values),
            )
        )
    fragment.call_returns = found
    return len(found)


def _returns(file: str, func: ast.AST, values: Any) -> list[ReturnRead]:
    found: list[ReturnRead] = []
    for node in own_nodes(func):
        if not isinstance(node, ast.Return):
            continue
        read = ReturnRead(line=node.lineno, tests=exitkeeps._tests(node), handler=_handler(node))
        if node.value is None:
            read.value = "None"
        elif isinstance(node.value, ast.Constant):
            read.value = ast.unparse(node.value)
        elif values is not None:
            ways = values.read(node.value, node, file, func)
            read.sources, read.stops = values.said(ways, ast.unparse(node.value), f"{file}:{node.lineno}")
        found.append(read)
    entry = [func.args]  # type: ignore[attr-defined]
    for last in dict.fromkeys(exitkeeps._ends(func.body)):  # type: ignore[attr-defined]
        if reaching(last, entry):
            found.append(
                ReturnRead(
                    line=last.lineno, fall=True, value="None", tests=exitkeeps._tests(last, ran=True), handler=_handler(last)
                )
            )
    return sorted(found, key=lambda one: (one.line, one.fall))


def _handler(node: ast.AST) -> int:
    """The line of the innermost ``except`` of *node*'s function whose body holds it; 0 where none does."""
    child: ast.AST = node
    current: Optional[ast.AST] = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, ast.ExceptHandler) and any(one is child for one in current.body):
            return current.lineno
        child, current = current, getattr(current, "parent", None)
    return 0
