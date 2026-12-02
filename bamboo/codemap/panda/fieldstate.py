"""The fields of ``self`` a class's tests read, and every change of them its methods make
(:class:`~bamboo.codemap.models.FieldState`).

A kill ends a run, and the master's next steps go by what the kill's chain changed: DaemonMaster re-queues a daemon
only where ``msg_ongoing or dem_running`` is false for its entry of ``self.dem_run_map``, and spawns a worker where
``len(self.worker_pool)`` is short.  Asked of the classes on a kill's ways
(:class:`~bamboo.codemap.models.ProcessKill`): for each test of their methods, the fields it reads -- through locals
bound to them, and keys of a field's entries read through a local bound to an entry (``dem_run_attrs =
self.dem_run_map[dem_name]``) --, and each statement of the class's methods changing one: ``=`` to it, to an entry or
to a key of an entry, a method of its object changing it, ``del``, and an entry built whole with the key before it is
put in the field (``_make_dem_run_map``).
"""

from __future__ import annotations

import ast
from typing import Iterable, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.calls import def_ids, own_nodes
from bamboo.codemap.models import (
    CHANGE_CALL,
    CHANGE_DELETE,
    CHANGE_ENTRY,
    CHANGE_STORE,
    FieldChange,
    FieldState,
    SourceModule,
)

#: The methods of a list, a dict or a set changing it.
_CHANGERS = frozenset(
    {"append", "extend", "insert", "remove", "pop", "clear", "add", "discard", "update", "popitem", "setdefault"}
)


def _self_attribute(node: ast.AST) -> Optional[str]:
    """``F`` where *node* is ``self.F``."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return None


def _key(node: ast.AST) -> Optional[str]:
    """The string a subscript is taken with, where it is a literal."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _bindings(func: ast.AST, name: str) -> list[ast.expr]:
    """The values *func*'s own statements bind the local *name* to: ``name = value``, ``name: T = value``."""
    found = []
    for node in own_nodes(func):
        if isinstance(node, ast.Assign) and any(isinstance(one, ast.Name) and one.id == name for one in node.targets):
            found.append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            if node.value is not None:
                found.append(node.value)
    return found


def _bound_elsewhere(func: ast.AST, name: str) -> bool:
    """Whether *func* binds *name* other than by ``=``: a loop, a ``with``, an import, a parameter, ``:=``."""
    args = getattr(func, "args", None)
    if args is not None and name in {one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]}:
        return True
    for node in own_nodes(func):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            if any(isinstance(one, ast.Name) and one.id == name for one in ast.walk(node.target)):
                return True
        elif isinstance(node, ast.NamedExpr) and node.target.id == name:
            return True
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            if any(isinstance(one, ast.Name) and one.id == name for one in ast.walk(node.optional_vars)):
                return True
    return False


def _entry_of(func: ast.AST, node: ast.AST) -> Optional[str]:
    """``F`` where *node* is an entry of ``self.F``: ``self.F[k]``, or a local every binding of which is one."""
    if isinstance(node, ast.Subscript):
        return _self_attribute(node.value)
    if isinstance(node, ast.Name) and not _bound_elsewhere(func, node.id):
        fields = {
            _entry_of(func, value) if isinstance(value, ast.Subscript) else None for value in _bindings(func, node.id)
        }
        if len(fields) == 1:
            return fields.pop()
    return None


def _reads(func: ast.AST, expression: ast.AST, seen: frozenset[str] = frozenset()) -> set[tuple[str, str]]:
    """``(F, key)`` of each field of ``self`` *expression* reads, ``key`` the key of its entries read or empty: through
    a local bound once by ``=`` and nothing else, and a key through a local bound only to entries of the field."""
    found: set[tuple[str, str]] = set()
    stack = [expression]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Subscript) and (key := _key(node.slice)) is not None:
            field = _entry_of(func, node.value)
            if field is not None:
                found.add((field, key))
                continue
        field = _self_attribute(node)
        if field is not None:
            found.add((field, ""))
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in seen:
            values = _bindings(func, node.id)
            if len(values) == 1 and not _bound_elsewhere(func, node.id):
                found |= _reads(func, values[0], seen | {node.id})
            continue
        stack.extend(ast.iter_child_nodes(node))
    return found


def _tests(func: ast.AST) -> Iterable[tuple[int, ast.expr]]:
    for node in own_nodes(func):
        if isinstance(node, (ast.If, ast.While, ast.IfExp)):
            yield node.lineno, node.test


def _put_in_field(func: ast.AST, name: str, field: str) -> bool:
    """Whether *func* puts the local *name* in ``self.<field>``: as an entry of it, or of a local it binds the field
    to (``dem_run_map[dem] = attrs`` ... ``self.dem_run_map = dem_run_map``)."""
    holders = {
        one.value.id
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Name)
        and node.value.id == name
        for one in node.targets
        if isinstance(one, ast.Subscript) and isinstance(one.value, ast.Name)
    } | {
        "self"
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Name)
        and node.value.id == name
        and any(isinstance(one, ast.Subscript) and _self_attribute(one.value) == field for one in node.targets)
    }
    if "self" in holders:
        return True
    return any(
        _self_attribute(one) == field and isinstance(node.value, ast.Name) and node.value.id in holders
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        for one in node.targets
    )


def _changes(owner: str, func: ast.AST, field: str, key: str) -> list[FieldChange]:
    found: list[FieldChange] = []

    def change(statement: ast.stmt, how: str, value: ast.AST) -> None:
        found.append(
            FieldChange(
                owner=owner,
                line=statement.lineno,
                how=how,
                value=ast.unparse(value),
                conditions=pathcond.arm_condition(statement),
            )
        )

    for node in own_nodes(func):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            for target in targets:
                if key:
                    if isinstance(target, ast.Subscript) and _key(target.slice) == key:
                        if _entry_of(func, target.value) == field:
                            change(node, CHANGE_STORE, value)  # type: ignore[arg-type]
                        elif isinstance(target.value, ast.Name) and _put_in_field(func, target.value.id, field):
                            change(node, CHANGE_ENTRY, value)  # type: ignore[arg-type]
                    elif (
                        isinstance(target, ast.Subscript)
                        and _self_attribute(target.value) == field
                        and isinstance(value, ast.Dict)
                    ):
                        for one, held in zip(value.keys, value.values, strict=True):
                            if one is not None and _key(one) == key:
                                change(node, CHANGE_ENTRY, held)
                elif _self_attribute(target) == field or (
                    isinstance(target, ast.Subscript) and _self_attribute(target.value) == field
                ):
                    change(node, CHANGE_STORE, value)  # type: ignore[arg-type]
        elif not key and isinstance(node, ast.Delete):
            if any(isinstance(one, ast.Subscript) and _self_attribute(one.value) == field for one in node.targets):
                change(node, CHANGE_DELETE, node)
        elif (
            not key
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr in _CHANGERS
            and _self_attribute(node.value.func.value) == field
        ):
            change(node, CHANGE_CALL, node.value)
    return found


def field_states(modules: list[SourceModule], owners: set[str]) -> list[FieldState]:
    """A :class:`FieldState` for each field of ``self``, or key of its entries, a test of a method of a class holding
    one of *owners* (``<file>::<id>``, as the reach graph names them) reads, with every change of it the class's
    methods make (:mod:`fieldstate`)."""
    found: list[FieldState] = []
    for module in modules:
        ids = def_ids(module.tree)
        for cls in ast.walk(module.tree):
            if not isinstance(cls, ast.ClassDef) or id(cls) not in ids:
                continue
            methods = [
                (f"{module.rel_path}::{ids[id(node)]}", node)
                for node in cls.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and id(node) in ids
            ]
            if not any(owner in owners for owner, _method in methods):
                continue
            tested: dict[tuple[str, str], list[str]] = {}
            for owner, method in methods:
                for line, test in _tests(method):
                    for read in _reads(method, test):
                        tested.setdefault(read, []).append(f"{owner}:{line}")
            for (field, key), tests in sorted(tested.items()):
                found.append(
                    FieldState(
                        cls=f"{module.rel_path}::{ids[id(cls)]}",
                        field=field,
                        key=key,
                        tests=sorted(set(tests)),
                        changes=sorted(
                            (one for owner, method in methods for one in _changes(owner, method, field, key)),
                            key=lambda one: (one.line, one.owner),
                        ),
                    )
                )
    return found
