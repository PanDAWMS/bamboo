"""How a container a kept object is handed on in was filled from what its function was handed
(:attr:`KeptHop.sorts <bamboo.codemap.models.KeptHop.sorts>`).

The querier's HR-c (2), NJ-defined-stuck (pin s): the Setupper plugin's arms write ``job.jobStatus = "failed"``, and
the jobs reach ``Setupper.update_jobs`` (setupper.py 132), whose loop over ``job_list`` sorts them into four lists by
``job.jobStatus`` and ``job.dispatchDBlock`` (161-175) and hands each list on -- ``updateJobs(failed_jobs, True)`` at
224, ``keepJobs(waiting_jobs)`` at 227, ``activateJobs(activate_jobs)`` at 218 and others.  The kept hops of each
arm's :class:`~bamboo.codemap.models.KeyFrom` go through every one of those calls; no record said which list each
call hands, or which tests put a job there.

For each call of a hop's *via* that the corpus places in the function holding the next one, the container the next
call hands on is traced back: a name the value reader holds to a list made empty in the function, filled by
``x.append(element)`` where *element* is the target of a loop over another such list (``new_activate_jobs`` filled
from ``for job in activate_jobs``), or over a parameter of the function -- the sort; a ``[element]`` display under such
a loop the same way.  Each way of fills is a :class:`~bamboo.codemap.models.KeptSort` with the ``if`` s around each
fill and the handing call.  A container not traced so (another change of a list, a value not made empty there, a
deeper chain) leaves the hop with no sort: nothing is said of what is not read.  The tests are recorded, not decided:
the reader applies the value it holds -- an arm's literal, a case's status."""

from __future__ import annotations

import ast
from typing import Any, Optional, Sequence

from bamboo.codemap import callfacts
from bamboo.codemap.models import (
    KEY_PARAMETER,
    KeptSort,
    MapFragment,
    SortTest,
)
from bamboo.codemap.panda import mustprints

#: How many lists a container is traced back through before the loop over the parameter.
DEPTH = 4
#: The comparison operators a test of an element's attribute against literals is read with.
_OPS: dict[type, str] = {ast.In: "in", ast.NotIn: "not in", ast.Eq: "==", ast.NotEq: "!="}

#: One way of fills while it is read: the fills from the sort's on, the list the first fills, the tests.
_Path = tuple[list[str], str, list[SortTest]]


def attach(fragment: MapFragment, modules: Sequence[Any], values: Any) -> int:
    """Fill :attr:`KeptHop.sorts` on every kept hop of :attr:`MapFragment.key_froms`.  *values*: the value reader
    (:func:`heldfrom.value_reader`); none, no sort.  Returns how many hops have one."""
    if values is None:
        return 0
    trees = {module.rel_path: module.tree for module in modules}
    read: dict[tuple[str, str], list[KeptSort]] = {}
    sorted_hops = 0
    for record in fragment.key_froms:
        for hop in record.kept_hops:
            found: list[KeptSort] = []
            for into, out in zip(hop.via, hop.via[1:], strict=False):
                if (into, out) not in read:
                    read[(into, out)] = _sorts(values, trees, into, out)
                found.extend(one.model_copy(deep=True) for one in read[(into, out)])
            hop.sorts = found
            sorted_hops += bool(found)
    return sorted_hops


def _sorts(values: Any, trees: dict[str, ast.AST], into: str, out: str) -> list[KeptSort]:
    """The ways of fills of what the call at *out* hands on, where the call at *into* hands the object into the
    function holding *out*; none where it does not, or a container the call hands is not traced."""
    in_file, _sep, in_line = into.rpartition(":")
    out_file, _sep, out_line = out.rpartition(":")
    in_tree, out_tree = trees.get(in_file), trees.get(out_file)
    if in_tree is None or out_tree is None or not in_line.isdigit() or not out_line.isdigit():
        return []
    mustprints._parented(in_tree)
    mustprints._parented(out_tree)
    func = mustprints._function_at(out_tree, int(out_line))
    caller = mustprints._function_at(in_tree, int(in_line))
    if func is None or caller is None:
        return []
    if values._route_call(in_file, caller, int(in_line), func) is None:
        return []
    statement = mustprints._statement_at(func, int(out_line))
    if statement is None:
        return []
    found: list[KeptSort] = []
    for node in ast.walk(statement):
        if not (isinstance(node, ast.Call) and node.lineno == int(out_line)):
            continue
        for arg in node.args:
            if not isinstance(arg, (ast.Name, ast.List, ast.Tuple)):
                continue
            paths = _traced(values, out_file, func, arg, statement, DEPTH)
            if paths is None:
                return []
            for fills, into_list, tests in paths:
                found.append(
                    KeptSort(fills=fills, into=into_list, tests=_once(tests + _tests(out_file, statement, func, arg)))
                )
    return found


def _traced(
    values: Any, file: str, func: ast.AST, expr: ast.expr, statement: ast.stmt, depth: int
) -> Optional[list[_Path]]:
    """The ways of fills of the container *expr* holds at *statement*: [] where it is no list made empty in *func*
    (nothing to say), None where one is and is not traced."""
    if isinstance(expr, (ast.List, ast.Tuple)):
        paths: list[_Path] = []
        for element in expr.elts:
            loop = _loop_of(element, statement, func) if isinstance(element, ast.Name) else None
            if loop is None:
                return None
            from_loop = _from_loop(values, file, func, loop, depth)
            if from_loop is None:
                return None
            paths.extend(from_loop)
        return paths
    if not isinstance(expr, ast.Name) or depth <= 0:
        return None
    ways = values.read(expr, statement, file, func)
    made = [way for way in ways if way.made_empty == callfacts.COLLECTION]
    if not made:
        return []
    if len(made) != len(ways):
        return None
    paths = []
    for way in made:
        for change in way.changes:
            filled = _fill(file, func, change)
            if filled is None:
                return None
            fill, loop, into_list = filled
            from_loop = _from_loop(values, file, func, loop, depth - 1)
            if from_loop is None:
                return None
            for fills, first, tests in from_loop:
                paths.append(
                    (fills + [change.at], first or into_list, tests + _tests(file, fill, func, None))
                )
    return paths


def _fill(file: str, func: ast.AST, change: Any) -> Optional[tuple[ast.stmt, ast.For, str]]:
    """``(statement, loop, list)`` where *change* is made in *func* itself by a statement ``list.append(element)``,
    *element* the target of a loop of *func*; None for any other change."""
    where, _sep, line = change.at.rpartition(":")
    if change.via or where != file or not line.isdigit():
        return None
    statement = mustprints._statement_at(func, int(line))
    if not (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "append"
        and isinstance(statement.value.func.value, ast.Name)
        and len(statement.value.args) == 1
        and isinstance(statement.value.args[0], ast.Name)
    ):
        return None
    loop = _loop_of(statement.value.args[0], statement, func)
    if loop is None:
        return None
    return statement, loop, statement.value.func.value.id


def _from_loop(
    values: Any, file: str, func: ast.AST, loop: ast.For, depth: int
) -> Optional[list[_Path]]:
    """The ways of fills of the elements *loop* runs over: the sort, ``[([], "", [])]``, where it runs over a
    parameter of *func* as the call hands it; the container's own ways where it runs over a list."""
    if not isinstance(loop.iter, ast.Name):
        return None
    ways = values.read(loop.iter, loop, file, func)
    if len(ways) == 1 and ways[0].kind == KEY_PARAMETER and ways[0].name == loop.iter.id and not ways[0].steps:
        return [([], "", [])]
    traced = _traced(values, file, func, loop.iter, loop, depth)
    return traced or None


def _loop_of(name: ast.Name, statement: ast.stmt, func: ast.AST) -> Optional[ast.For]:
    """The innermost loop of *func* around *statement* whose target is *name*."""
    current: Optional[ast.AST] = statement
    while current is not None and current is not func:
        parent = getattr(current, "parent", None)
        if isinstance(parent, ast.For) and current in parent.body:
            if isinstance(parent.target, ast.Name) and parent.target.id == name.id:
                return parent
        current = parent
    return None


def _tests(file: str, statement: ast.stmt, func: ast.AST, element: Optional[ast.expr]) -> list[SortTest]:
    """The ``if`` s of *func* around *statement*, outermost first, each read against the target of the loop the
    statement's element is bound by (for a fill, the appended name; for a handing call, its display's)."""
    target = _element_name(statement, element)
    found: list[SortTest] = []
    current: ast.AST = statement
    while current is not func:
        parent = getattr(current, "parent", None)
        if parent is None:
            break
        if isinstance(parent, ast.If):
            found.append(_test(file, parent, holds=current in parent.body, target=target))
        current = parent
    return list(reversed(found))


def _element_name(statement: ast.stmt, element: Optional[ast.expr]) -> str:
    if isinstance(element, (ast.List, ast.Tuple)) and len(element.elts) == 1 and isinstance(element.elts[0], ast.Name):
        return element.elts[0].id
    value = getattr(statement, "value", None)
    if isinstance(value, ast.Call) and len(value.args) == 1 and isinstance(value.args[0], ast.Name):
        return value.args[0].id
    return ""


def _test(file: str, branch: ast.If, holds: bool, target: str) -> SortTest:
    test = branch.test
    one = SortTest(at=f"{file}:{branch.lineno}", text=ast.unparse(test)[:200], holds=holds)
    if not (
        target
        and isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and type(test.ops[0]) in _OPS
        and isinstance(test.left, ast.Attribute)
        and isinstance(test.left.value, ast.Name)
        and test.left.value.id == target
    ):
        return one
    compared = test.comparators[0]
    literals = compared.elts if isinstance(compared, (ast.List, ast.Tuple, ast.Set)) else [compared]
    if not literals or not all(isinstance(item, ast.Constant) for item in literals):
        return one
    one.column = test.left.attr
    one.op = _OPS[type(test.ops[0])]
    one.values = [repr(literal.value) for literal in literals]  # type: ignore[attr-defined]
    return one


def _once(tests: list[SortTest]) -> list[SortTest]:
    seen: set[tuple[str, bool]] = set()
    kept = []
    for one in tests:
        if (one.at, one.holds) not in seen:
            seen.add((one.at, one.holds))
            kept.append(one)
    return kept
