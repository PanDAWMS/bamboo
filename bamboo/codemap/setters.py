"""What may set an attribute chain other than an assignment to it: a call of the corpus on its root, or handed it,
whose callee assigns the attribute -- one level, as :class:`bamboo.codemap.excluded.Excluder` reads it, and a reader
of a value carried through calls (:mod:`bamboo.codemap.panda.exitkeeps`) asks it too."""

from __future__ import annotations

import ast
import builtins

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import Calls

#: The builtins that may set an attribute of what they are handed: by name (``setattr``), by what they hand out to be
#: called (``getattr(spec, "set" + key)(value)``), by a callable they call on it or its elements (``map``, ``sorted``),
#: or anything.  The rest -- ``hasattr``, ``isinstance``, ``len``, ``str`` -- set none.
_MAY_SET = frozenset(
    {
        "setattr",
        "delattr",
        "getattr",
        "vars",
        "globals",
        "locals",
        "exec",
        "eval",
        "__import__",
        "map",
        "filter",
        "sorted",
        "min",
        "max",
    }
)
_SETTING_NONE = frozenset(name for name in dir(builtins) if not name.startswith("_")) - _MAY_SET


class Setters:
    """:meth:`on` over the corpus *calls*, each function's assigned attributes read once."""

    def __init__(self, calls: Calls):
        self.calls = calls
        self._setters: dict[int, frozenset[str]] = {}

    def on(self, file: str, func: ast.AST, expression: ast.expr) -> list[ast.stmt]:
        """The statements of *func* calling a function of the corpus, on the chain's root or handed it, that assigns
        the chain's last attribute on its object or a parameter (:meth:`sets`), or a call not placed -- but a builtin
        that sets nothing (``hasattr(taskSpec, tmpKey)``); none for a name."""
        if not isinstance(expression, ast.Attribute):
            return []
        root = pathcond.chain_root(expression)
        attribute = expression.attr
        found: list[ast.stmt] = []
        for call in walk(func):
            if not isinstance(call, ast.Call):
                continue
            on_root = isinstance(call.func, ast.Attribute) and pathcond.chain_root(call.func.value) == root
            handed = any(isinstance(one, ast.Name) and one.id == root for one in [*call.args, *(k.value for k in call.keywords)])
            if not (on_root or handed):
                continue
            try:
                placed = self.calls.callees(file, func, call)
            except Exception:  # noqa: BLE001 -- a call not placed: read as one that may set it
                placed = None
            if (placed is None or not placed.targets) and setting_none(func, call):
                continue
            if placed is None or not placed.targets or any(
                attribute in self.sets(one.func) or "*" in self.sets(one.func) for one in placed.targets
            ):
                statement = next((one for one in pathcond.ancestors(call) if isinstance(one, ast.stmt)), None)
                if statement is not None and statement not in found:
                    found.append(statement)
        return found

    def sets(self, func: ast.AST) -> frozenset[str]:
        """The attributes *func* assigns on any name (``self.jobStatus = ...``, ``job.jobStatus = ...``), and every
        one where it calls ``setattr``."""
        key = id(func)
        if key not in self._setters:
            names: set[str] = set()
            for node in walk(func):
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = [node.target] if isinstance(node, ast.AugAssign) else pathcond.targets_of(node)
                    for target in targets:
                        for one in walk(target):
                            if isinstance(one, ast.Attribute):
                                names.add(one.attr)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr":
                    names.add("*")
            self._setters[key] = frozenset(names)
        return self._setters[key]


def setting_none(func: ast.AST, call: ast.Call) -> bool:
    """Whether *call*, in *func*, calls a builtin that sets no attribute of what it is handed (:data:`_SETTING_NONE`),
    by a name nothing binds there."""
    return isinstance(call.func, ast.Name) and call.func.id in _SETTING_NONE and not _shadowed(func, call.func.id)


def _shadowed(func: ast.AST, name: str) -> bool:
    """Whether something binds *name* where *func* reads it: a parameter or a binding of *func* or a function around it,
    or the module's def, class, assignment or import -- so a call by that name is no builtin's."""
    scopes = [func, *(one for one in pathcond.ancestors(func) if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)))]
    for scope in scopes:
        args = getattr(scope, "args", None)
        if args is not None and any(
            one.arg == name
            for one in [*args.posonlyargs, *args.args, *args.kwonlyargs, *(x for x in (args.vararg, args.kwarg) if x)]
        ):
            return True
        if any(not one.nested for one in pathcond.bindings(scope, name)):
            return True
    module = next((one for one in pathcond.ancestors(func) if isinstance(one, ast.Module)), None)
    if module is None:
        return False
    for node in walk(module):
        if isinstance(node, (ast.Import, ast.ImportFrom)) and any(
            (alias.asname or alias.name.partition(".")[0]) == name for alias in node.names
        ):
            return True
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return True
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = [node.target] if not isinstance(node, ast.Assign) else node.targets
            if any(isinstance(one, ast.Name) and one.id == name for target in targets for one in walk(target)):
                return True
    return False
