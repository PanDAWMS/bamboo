"""What a constant expression a function reads holds, by value, where the corpus binds it once (R4).

A status a function returns and its caller tests is spelled more ways than one -- ``Interaction.SC_FAILED`` in
JobGenerator.doGenerate's ``failedRet``, ``self.SC_FAILED`` in a class ``Interaction.installSC`` fills -- and two
spellings of one constant are one value.  :meth:`Constants.value` reads each to what the corpus binds it to: a
literal, or an object of a corpus class built of literals (``StatusCode(1)``, a :class:`Made`); else
:data:`UNRESOLVED`, which decides nothing.  Read: a module's own single top-level binding of a name, a name imported
from a module, a module's attribute; ``self``'s or ``cls``'s attribute to its class's single class-body binding, or to
what a function the module hands the class to sets on it from a dict literal (``installSC``'s ``for sc, val in
statusCodeMap.items(): setattr(cls, sc, val)``), through the class's bases in order.
"""

from __future__ import annotations

import ast
from typing import Any, NamedTuple, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.calls import Calls, own_nodes

#: What :meth:`Constants.value` gives an expression it cannot read to one value.
UNRESOLVED: Any = object()
_DEPTH = 6


class Made(NamedTuple):
    """An object of the corpus class *cls* (``file::Name``) built of the literal arguments *args*: equal to another
    of the same class and arguments, and the same object (:meth:`Constants.value` keeps one of each)."""

    cls: str
    args: tuple


class Constants:
    """:meth:`value` over the corpus *calls*' modules, each reading kept."""

    def __init__(self, calls: Calls):
        self.types = calls.types
        self._made: dict[Made, Made] = {}
        self._installs: dict[tuple[str, int], dict[str, tuple[str, ast.expr]]] = {}

    def value(self, file: str, func: Optional[ast.AST], expr: ast.expr) -> Any:
        """What *expr*, read in *func* of *file*, holds by value; :data:`UNRESOLVED` where it is not one constant.
        A name *func* binds is its own, not read."""
        if isinstance(expr, ast.Constant):
            return expr.value
        if isinstance(expr, ast.Name):
            if func is not None and any(not one.nested for one in pathcond.bindings(func, expr.id)):
                return UNRESOLVED
            return self._name(file, expr.id, 0)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            if expr.value.id in ("self", "cls"):
                owner = self.types.method_class(file, func) if func is not None else None
                return self._attribute(owner[0], owner[1], expr.attr, 0) if owner is not None else UNRESOLVED
            module = self.types.module_named(file, expr.value)
            if module is not None:
                return self._module_constant(module, expr.attr, 0)
        return UNRESOLVED

    def _literal(self, file: str, value: ast.expr, depth: int) -> Any:
        """*value*, a module's or a class body's binding in *file*, by value."""
        if depth > _DEPTH:
            return UNRESOLVED
        if isinstance(value, ast.Constant):
            return value.value
        if isinstance(value, ast.Name):
            return self._name(file, value.id, depth + 1)
        if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
            module = self.types.module_named(file, value.value)
            return self._module_constant(module, value.attr, depth + 1) if module is not None else UNRESOLVED
        if (
            isinstance(value, ast.Call)
            and not value.keywords
            and all(isinstance(one, ast.Constant) for one in value.args)
        ):
            cls = self.types.class_named(file, value.func)
            if cls is None:
                return UNRESOLVED
            made = Made(f"{cls[0]}::{cls[1].name}", tuple(one.value for one in value.args))  # type: ignore[attr-defined]
            return self._made.setdefault(made, made)
        return UNRESOLVED

    def _name(self, file: str, name: str, depth: int) -> Any:
        """*name* read at the top of *file*'s module: its single top-level binding there, or what it imports."""
        tree = self.types.tree(file)
        if tree is None or depth > _DEPTH:
            return UNRESOLVED
        bound = _single_binding(tree.body, name)
        if bound is not None:
            return self._literal(file, bound, depth + 1) if bound is not False else UNRESOLVED
        held = self.types.imports(file).get(name)
        if held is None or not held[1]:
            return UNRESOLVED
        module = self.types.module_file(held[0])
        return self._module_constant(module, held[1], depth + 1) if module is not None else UNRESOLVED

    def _module_constant(self, file: str, name: str, depth: int) -> Any:
        return self._name(file, name, depth)

    def _attribute(self, file: str, cls: ast.ClassDef, name: str, depth: int) -> Any:
        """*cls*'s attribute *name*: its class body's single binding, what a function sets on it from a dict
        literal, else its bases' in order."""
        if depth > _DEPTH:
            return UNRESOLVED
        bound = _single_binding(cls.body, name)
        if bound is False:
            return UNRESOLVED
        if bound is not None:
            return self._literal(file, bound, depth + 1)
        installed = self._installed(file, cls).get(name)
        if installed is not None:
            return self._literal(installed[0], installed[1], depth + 1)
        for base in cls.bases:
            found = self.types.class_named(file, base)
            if found is not None:
                value = self._attribute(found[0], found[1], name, depth + 1)
                if value is not UNRESOLVED:
                    return value
        return UNRESOLVED

    def _installed(self, file: str, cls: ast.ClassDef) -> dict[str, tuple[str, ast.expr]]:
        """What a call at the top of *file*'s module handing *cls* to a function sets on it, by name: the function's
        loop ``for k, v in D.items(): setattr(p, k, v)`` over a dict literal its own module binds once, *p* the
        parameter the call hands *cls* to -- each key with the module and the expression it maps to."""
        key = (file, id(cls))
        if key in self._installs:
            return self._installs[key]
        found: dict[str, tuple[str, ast.expr]] = {}
        self._installs[key] = found
        tree = self.types.tree(file)
        for node in tree.body if tree is not None else []:
            if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
                continue
            call = node.value
            places = [
                index for index, one in enumerate(call.args) if isinstance(one, ast.Name) and one.id == cls.name
            ]
            target = self._function_named(file, call.func)
            if not places or target is None:
                continue
            where, func = target
            arguments = [one.arg for one in func.args.posonlyargs + func.args.args]
            for index in places:
                if index < len(arguments):
                    found.update(self._set_from_dict(where, func, arguments[index]))
        return found

    def _function_named(self, file: str, expression: ast.expr) -> Optional[tuple[str, ast.FunctionDef]]:
        """The module-level function *expression* names in *file*: ``f`` declared there, ``M.f`` of a module it
        imports."""
        where: Optional[str] = file
        name = None
        if isinstance(expression, ast.Name):
            name = expression.id
        elif isinstance(expression, ast.Attribute) and isinstance(expression.value, ast.Name):
            where, name = self.types.module_named(file, expression.value), expression.attr
        tree = self.types.tree(where) if where is not None else None
        if tree is None or name is None:
            return None
        found = [one for one in tree.body if isinstance(one, ast.FunctionDef) and one.name == name]
        return (where, found[0]) if len(found) == 1 and where is not None else None

    def _set_from_dict(self, file: str, func: ast.FunctionDef, parameter: str) -> dict[str, tuple[str, ast.expr]]:
        found: dict[str, tuple[str, ast.expr]] = {}
        tree = self.types.tree(file)
        for loop in own_nodes(func):
            if not (
                isinstance(loop, ast.For)
                and isinstance(loop.target, ast.Tuple)
                and len(loop.target.elts) == 2
                and all(isinstance(one, ast.Name) for one in loop.target.elts)
                and isinstance(loop.iter, ast.Call)
                and isinstance(loop.iter.func, ast.Attribute)
                and loop.iter.func.attr == "items"
                and isinstance(loop.iter.func.value, ast.Name)
                and not loop.iter.args
            ):
                continue
            key, value = (one.id for one in loop.target.elts)  # type: ignore[attr-defined]
            sets = any(
                isinstance(one, ast.Call)
                and isinstance(one.func, ast.Name)
                and one.func.id == "setattr"
                and len(one.args) == 3
                and [ast.unparse(arg) for arg in one.args] == [parameter, key, value]
                for one in ast.walk(loop)
            )
            bound = _single_binding(tree.body, loop.iter.func.value.id) if tree is not None else None
            if not sets or not isinstance(bound, ast.Dict):
                continue
            for name, held in zip(bound.keys, bound.values, strict=True):
                if isinstance(name, ast.Constant) and isinstance(name.value, str):
                    found[name.value] = (file, held)
        return found


def _single_binding(body: list[ast.stmt], name: str) -> Any:
    """The value of the one statement of the scope *body* opens (a module's, a class body's -- its blocks, not the
    functions or classes it defines) binding *name*, where that is an ``=`` (or an annotated ``=``) to the name
    alone; ``None`` where nothing binds it, ``False`` where more than one statement or another form does -- an
    annotation without a value binds nothing."""
    found: list[ast.expr] = []
    other = False
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            other = other or node.name == name
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == name:
                found.append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == name and node.value is not None:
                found.append(node.value)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            other = other or any((one.asname or one.name.partition(".")[0]) == name for one in node.names)
        else:
            other = other or any(
                isinstance(one, ast.Name) and one.id == name and isinstance(one.ctx, ast.Store)
                for one in ast.walk(node)
                if not isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
            )
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.stmt) and not isinstance(node, (ast.Assign, ast.AnnAssign)):
                stack.append(child)
    if other or len(found) > 1:
        return False
    return found[0] if found else None
