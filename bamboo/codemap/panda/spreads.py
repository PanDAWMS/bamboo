"""Where a method sets attributes of ``self`` by a name computed at run time: a spec's ``__init__``, ``pack`` and
``__setstate__`` (:class:`~bamboo.codemap.models.SpreadSet`).

The junctions read named assignments, ``job.destinationDBlock = ...``; a spec class also sets every attribute it
lists in ``_attributes`` at once, by name, in a loop::

    def __setstate__(self, state):
        for i in range(len(self._attributes)):
            if i + 1 < len(state):
                object.__setattr__(self, self._attributes[i], state[i])

So ``JobSpec.__setstate__`` writes ``destinationDBlock`` with ``state``'s element, and a job the client hands
``job/submit`` as JSON comes in that way (``load_jobs_json`` -> ``load_from_json_serializable`` ->
``__setstate__``).  These records say each such call once, read off the syntax tree alone: which names it sets (every
attribute where the name ranges over the class's ``_attributes``), and what -- a constant, or an element of one of
the method's parameters, whose callers the parameter's :class:`~bamboo.codemap.models.ParameterFrom` follows.  Not
junction arms: an arm is a named write with its own value, and these are every attribute of the class at once.

A ``__setattr__`` or ``__delattr__`` itself is not one: it writes the name its caller assigned.
"""

from __future__ import annotations

import ast
from typing import Iterator, Optional

from bamboo.codemap.models import SPREAD_EVERY, SourceModule, SpreadSet
from bamboo.codemap.pathcond import attach_parents, functions_with_owner, qualified_name

#: The methods that write the name their caller assigned, not names of their own.
_OWN_SETTERS = frozenset({"__setattr__", "__delattr__"})
#: The attributes a spec class lists its columns in: the server's specs ``_attributes``, JEDI's ``attributes``.
_ATTRIBUTES = frozenset({"_attributes", "attributes"})


def spread_sets(modules: list[SourceModule]) -> list[SpreadSet]:
    """Every call in a method of a class that sets an attribute of ``self`` by a computed name, sorted."""
    found: list[SpreadSet] = []
    for module in modules:
        attach_parents(module.tree)
        for func, cls in functions_with_owner(module.tree):
            if cls is None or func.name in _OWN_SETTERS or not func.args.args:
                continue
            receiver = func.args.args[0].arg
            for call in _own_calls(func):
                handed = _set_on(call, receiver)
                if handed is None:
                    continue
                name, value = handed
                if isinstance(name, ast.Constant) and isinstance(name.value, str):
                    continue
                parameter, steps, said = _value(func, value)
                under, under_else = _under(func, call)
                found.append(
                    SpreadSet(
                        cls=f"{module.rel_path}::{cls}",
                        owner=f"{module.rel_path}::{qualified_name(func)}",
                        function_line=func.lineno,
                        line=call.lineno,
                        names=SPREAD_EVERY if _every(func, name, receiver, cls) else ast.unparse(name),
                        value=said,
                        parameter=parameter,
                        steps=steps,
                        under=under,
                        under_else=under_else,
                    )
                )
    return sorted(found, key=lambda one: (one.owner, one.line))


def _own_calls(func: ast.AST) -> Iterator[ast.Call]:
    """The calls in *func*'s own body, not in a function or class defined in it."""
    todo = list(ast.iter_child_nodes(func))
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            yield node
        todo.extend(ast.iter_child_nodes(node))


def _set_on(call: ast.Call, receiver: str) -> Optional[tuple[ast.expr, ast.expr]]:
    """``(name, value)`` where *call* sets an attribute of *receiver*: ``object.__setattr__(self, name, value)``,
    ``setattr(self, name, value)``, ``self.__setattr__(name, value)``."""
    target = call.func
    args = call.args
    if isinstance(target, ast.Name) and target.id == "setattr":
        on, rest = (args[0], args[1:]) if args else (None, [])
    elif isinstance(target, ast.Attribute) and target.attr == "__setattr__":
        if isinstance(target.value, ast.Name) and target.value.id == "object":
            on, rest = (args[0], args[1:]) if args else (None, [])
        else:
            on, rest = target.value, args
    else:
        return None
    if not (isinstance(on, ast.Name) and on.id == receiver) or len(rest) != 2 or call.keywords:
        return None
    if any(isinstance(one, ast.Starred) for one in rest):
        return None
    return rest[0], rest[1]


def _loop_over(func: ast.AST, name: str, node: ast.AST) -> Optional[ast.For]:
    """The ``for`` holding *node* inside *func* whose target binds *name*."""
    at = getattr(node, "parent", None)
    while at is not None and at is not func:
        if isinstance(at, ast.For) and any(
            isinstance(one, ast.Name) and one.id == name for one in ast.walk(at.target)
        ):
            return at
        at = getattr(at, "parent", None)
    return None


def _bound_in_loop(func: ast.AST, name: ast.Name) -> Optional[ast.expr]:
    """The value *name* is bound to where the innermost ``for`` holding it binds it once, by a plain assignment in its
    body before the statement holding *name*, and the loop's target is not it: ``attr = self._attributes[i]`` and
    ``val = values[i]`` before ``object.__setattr__(self, attr, val)`` in ``JobSpec.pack``."""
    at, statement = getattr(name, "parent", None), None
    while at is not None and at is not func and not isinstance(at, ast.For):
        if isinstance(at, ast.stmt):
            statement = at
        at = getattr(at, "parent", None)
    if not isinstance(at, ast.For) or statement is None or statement not in at.body:
        return None
    if any(isinstance(one, ast.Name) and one.id == name.id for one in ast.walk(at.target)):
        return None
    found = [
        one
        for one in at.body[: at.body.index(statement)]
        if isinstance(one, ast.Assign)
        and len(one.targets) == 1
        and isinstance(one.targets[0], ast.Name)
        and one.targets[0].id == name.id
    ]
    rebound = [
        one
        for one in at.body
        for node in ast.walk(one)
        if isinstance(node, ast.Name) and node.id == name.id and isinstance(node.ctx, ast.Store)
    ]
    return found[0].value if len(found) == 1 and len(rebound) == 1 else None


def _is_attributes(node: ast.expr, receiver: str, cls: str) -> bool:
    """Whether *node* is the class's attribute list: ``self._attributes``, ``Spec._attributes``,
    ``type(self)._attributes``, ``self.__class__._attributes``."""
    if not (isinstance(node, ast.Attribute) and node.attr in _ATTRIBUTES):
        return False
    base = node.value
    if isinstance(base, ast.Name):
        return base.id in (receiver, cls)
    if isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == "type":
        return len(base.args) == 1 and isinstance(base.args[0], ast.Name) and base.args[0].id == receiver
    return isinstance(base, ast.Attribute) and base.attr == "__class__"


def _every(func: ast.AST, name: ast.expr, receiver: str, cls: str) -> bool:
    """Whether *name* ranges over the class's attribute list: ``self._attributes[i]`` with ``i`` from ``for i in
    range(len(self._attributes))``, or a name a ``for`` takes from ``self._attributes`` or from its ``zip``."""
    if isinstance(name, ast.Subscript) and _is_attributes(name.value, receiver, cls):
        index = name.slice
        if isinstance(index, ast.Name):
            loop = _loop_over(func, index.id, name)
            return loop is not None and _range_of_len(loop.iter, receiver, cls)
        return False
    if isinstance(name, ast.Name):
        bound = _bound_in_loop(func, name)
        if bound is not None:
            return _every(func, bound, receiver, cls)
        loop = _loop_over(func, name.id, name)
        if loop is None:
            return False
        if _is_attributes(loop.iter, receiver, cls):
            return isinstance(loop.target, ast.Name)
        if _enumerated(loop, name.id):
            return _is_attributes(loop.iter.args[0], receiver, cls)  # type: ignore[attr-defined]
        return _zip_place(loop, name.id) == 0 and _is_attributes(loop.iter.args[0], receiver, cls)  # type: ignore[attr-defined]
    return False


def _range_of_len(node: ast.expr, receiver: str, cls: str) -> bool:
    """``range(len(<the class's attribute list>))``."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "range"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Call)
        and isinstance(node.args[0].func, ast.Name)
        and node.args[0].func.id == "len"
        and len(node.args[0].args) == 1
        and _is_attributes(node.args[0].args[0], receiver, cls)
    )


def _enumerated(loop: ast.For, name: str) -> bool:
    """Whether *name* is the element of a ``for i, name in enumerate(x)``."""
    return (
        isinstance(loop.iter, ast.Call)
        and isinstance(loop.iter.func, ast.Name)
        and loop.iter.func.id == "enumerate"
        and len(loop.iter.args) == 1
        and isinstance(loop.target, ast.Tuple)
        and len(loop.target.elts) == 2
        and isinstance(loop.target.elts[1], ast.Name)
        and loop.target.elts[1].id == name
    )


def _zip_place(loop: ast.For, name: str) -> Optional[int]:
    """Where *name* sits in a ``for a, b in zip(x, y)`` target: the position of the ``zip`` argument it takes."""
    if not (
        isinstance(loop.iter, ast.Call)
        and isinstance(loop.iter.func, ast.Name)
        and loop.iter.func.id == "zip"
        and isinstance(loop.target, ast.Tuple)
        and len(loop.target.elts) == len(loop.iter.args)
    ):
        return None
    for place, one in enumerate(loop.target.elts):
        if isinstance(one, ast.Name) and one.id == name:
            return place
    return None


def _parameters(func: ast.AST) -> set[str]:
    args = func.args  # type: ignore[attr-defined]
    return {one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]}


def _value(func: ast.AST, value: ast.expr) -> tuple[str, str, str]:
    """``(parameter, steps, said)`` of what the call sets: an element of one of *func*'s parameters (``state[i]``
    with ``i`` a name, ``val`` from ``zip(self._attributes, values)`` or bound to ``values[i]``) -- ``state``,
    ``[*]``; else the constant or the expression as written, in *said*."""
    parameters = _parameters(func)
    if isinstance(value, ast.Name):
        bound = _bound_in_loop(func, value)
        if bound is not None:
            parameter, steps, _said = _value(func, bound)
            return parameter, steps, ast.unparse(value)
    if isinstance(value, ast.Subscript) and isinstance(value.value, ast.Name) and value.value.id in parameters:
        # An element by a name: a loop's index, or a counter the loop steps (WorkerSpec's ``i += 1``).
        if isinstance(value.slice, ast.Name):
            return value.value.id, "[*]", ast.unparse(value)
    if isinstance(value, ast.Name):
        loop = _loop_over(func, value.id, value)
        if loop is not None:
            place = _zip_place(loop, value.id)
            if place is not None:
                source = loop.iter.args[place]  # type: ignore[attr-defined]
                if isinstance(source, ast.Name) and source.id in parameters:
                    return source.id, "[*]", ast.unparse(value)
    return "", "", ast.unparse(value)


def _under(func: ast.AST, node: ast.AST) -> tuple[str, bool]:
    """The test of the innermost ``if`` inside *func* holding *node*, and whether *node* is in its ``else``."""
    child, at = node, getattr(node, "parent", None)
    while at is not None and at is not func:
        if isinstance(at, ast.If):
            return ast.unparse(at.test), any(child is one for one in at.orelse)
        child, at = at, getattr(at, "parent", None)
    return "", False
