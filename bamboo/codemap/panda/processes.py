"""Where the corpus's functions run: the processes and threads it starts, and the modules it runs by a name it does
not spell.

A log line carries the mark of the process that printed it: daemon_loop's ``worker_pid=`` is the daemon worker's
pid, add_main's ``pid=`` is the pid of the child ``AdderThread.proc_launch`` started.  To tie a line to the run it
belongs to, a reader needs where each process starts and what runs inside it.  The reach graph already holds a
start as an edge -- a starter handed its target (``handed``), ``start()`` on a thread's object (``thread``) -- but
not that the edge crosses into a process of its own, and daemon_loop's call of each daemon's script is unplaced: the
script is imported by a name the deploy config gives.  These records say both, and move no edge.
"""

from __future__ import annotations

import ast
import re
from typing import Optional, Sequence

from bamboo.codemap import callfacts, pathcond, reach, reaching
from bamboo.codemap.calls import (
    LAUNCHED_BY,
    MODULE_TARGET,
    Calls,
    CallSite,
    Target,
    def_ids,
    own_nodes,
)
from bamboo.codemap.models import (
    EXIT_BREAK,
    EXIT_END,
    EXIT_RAISE,
    EXIT_RETURN,
    START_PROCESS,
    START_THREAD,
    EnteredFrom,
    EnteredSite,
    KillWay,
    ModuleCall,
    ModuleDispatch,
    ProcessEnd,
    ProcessExit,
    ProcessKill,
    ProcessStart,
    ReachCall,
    ReachNode,
    RunEnd,
    SignalHandler,
    SourceModule,
    UncaughtRow,
)
from bamboo.codemap.panda import entered

#: The library starters and what they start their target in (:data:`callfacts.STARTERS`).
_KINDS = {("multiprocessing", "Process"): START_PROCESS, ("threading", "Thread"): START_THREAD}


class _Ids:
    """``<file>::<id>`` of a definition, as the reach graph names it (:func:`calls.def_ids`)."""

    def __init__(self, calls: Calls) -> None:
        self.calls = calls
        self._ids: dict[str, dict[int, str]] = {}

    def of(self, file: str, node: ast.AST) -> Optional[str]:
        ids = self._ids.get(file)
        if ids is None:
            tree = self.calls.types.tree(file)
            ids = self._ids[file] = def_ids(tree) if tree is not None else {}
        one = ids.get(id(node))
        return None if one is None else f"{file}::{one}"


def _built_on(calls: Calls, declared: tuple[str, ast.ClassDef]) -> Optional[tuple[str, str]]:
    """The library starter *declared* is built on (:data:`_KINDS`), through its bases; ``None`` where none."""
    for where, holder in calls.types.mro(*declared):
        for base in holder.bases:
            library = calls.types.library_class(where, base)
            if library in _KINDS:
                return library
    return None


def _started_by(calls: Calls, ids: _Ids, site: CallSite) -> Optional[tuple[str, str]]:
    """``(by, kind)`` of the starter *site* builds: a library starter, or a class of the corpus built on one."""
    library = calls.types.library_class(site.file, site.call.func)
    if library in _KINDS:
        return ".".join(library), _KINDS[library]
    declared = calls.types.class_named(site.file, site.call.func)
    if declared is None:
        return None
    library = _built_on(calls, declared)
    spelled = ids.of(*declared)
    if library is None or spelled is None:
        return None
    return spelled, _KINDS[library]


def process_starts(calls: Calls, modules: list[SourceModule]) -> list[ProcessStart]:
    """Every start of a function in a process or on a thread of its own, made in a function of the build's modules.

    Two shapes, both Python's rule as :class:`Calls` reads it: a starter built with ``target=`` naming a definition
    (:meth:`Calls.launched`: ``multiprocessing.Process(target=self.run)``, ``ProcessWrapper(target=self.launcher,
    args=...)``), the record at the construction; and ``start()`` on an object of a class built on a starter, placed
    at its ``run`` (:attr:`Placed.thread`), the record at the call.  A call in a module's own body is left out, as
    :func:`plugin._call_stops` leaves it."""
    files = {module.rel_path for module in modules}
    ids = _Ids(calls)
    found: dict[tuple[str, int, str], ProcessStart] = {}
    for name, sites in sorted(calls.every_call().items()):
        for site in sites:
            if site.file not in files or site.in_module:
                continue
            owner = ids.of(site.file, site.func)
            if owner is None:
                continue
            made = calls.launched(site.file, site.func, site.call)
            if made is not None:
                by = _started_by(calls, ids, site)
                if by is None:
                    continue
                placed = calls.callees(site.file, site.func, made)
                targets = sorted({spelled for one in placed.targets if (spelled := ids.of(one.file, one.func))})
                if targets:
                    found[(owner, site.call.lineno, by[0])] = ProcessStart(
                        owner=owner, file=site.file, line=site.call.lineno, targets=targets, kind=by[1], by=by[0]
                    )
                continue
            if name != callfacts.START:
                continue
            placed = calls.callees(site.file, site.func, site.call)
            if not placed.thread or not placed.targets:
                continue
            for one in placed.targets:
                classes = list(one.bound) or ([(one.file, one.cls)] if one.cls is not None else [])
                for declared in classes:
                    library = _built_on(calls, declared)
                    spelled = ids.of(*declared)
                    target = ids.of(one.file, one.func)
                    if library is None or spelled is None or target is None:
                        continue
                    key = (owner, site.call.lineno, spelled)
                    held = found.get(key)
                    if held is None:
                        found[key] = ProcessStart(
                            owner=owner, file=site.file, line=site.call.lineno, targets=[target],
                            kind=_KINDS[library], by=spelled,
                        )
                    elif target not in held.targets:
                        held.targets = sorted({*held.targets, target})
    return [found[key] for key in sorted(found)]


# -- a module imported by a name the code does not spell ------------------------------------------------------------


def _imports(tree: ast.Module) -> tuple[frozenset[str], frozenset[str]]:
    """The names *tree* binds the ``importlib`` module to, and the names it binds ``importlib.import_module`` to."""
    modules, functions = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {one.asname or one.name for one in node.names if one.name == "importlib"}
        elif isinstance(node, ast.ImportFrom) and node.module == "importlib" and not node.level:
            functions |= {one.asname or one.name for one in node.names if one.name == "import_module"}
    return frozenset(modules), frozenset(functions)


def _imports_by_name(call: ast.Call, imports: tuple[frozenset[str], frozenset[str]]) -> bool:
    """Whether *call* imports a module by a name it is handed that is not a literal: ``importlib.import_module(name,
    package)``, ``import_module(...)`` imported so, or ``__import__(name)``."""
    called = call.func
    importing = (
        isinstance(called, ast.Attribute)
        and called.attr == "import_module"
        and isinstance(called.value, ast.Name)
        and called.value.id in imports[0]
    ) or (isinstance(called, ast.Name) and (called.id in imports[1] or called.id == "__import__"))
    if not importing or not call.args:
        return False
    return not (isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str))


def _bound_to(func: ast.AST, name: str) -> list[ast.expr]:
    """The values *func*'s own statements bind the local *name* to: ``name = value``."""
    return [
        node.value
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == name
    ]


def _put_into(func: ast.AST, name: str) -> list[ast.expr]:
    """The values *func*'s own statements put into the container *name*: ``name[key] = value``."""
    return [
        node.value
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Subscript)
        and isinstance(node.targets[0].value, ast.Name)
        and node.targets[0].value.id == name
    ]


def _module_imports(
    func: ast.AST, name: str, imports: tuple[frozenset[str], frozenset[str]], seen: frozenset[str] = frozenset()
) -> Optional[list[ast.Call]]:
    """The imports by a name (:func:`_imports_by_name`) the local *name* of *func* holds the module of, on every way
    its own statements bind it: the import itself, another local holding one, or an element of a local container
    every put of which is one.  ``None`` where some way binds it to anything else, or none does."""
    if name in seen:
        return []
    values = _bound_to(func, name)
    if not values:
        return None
    found: list[ast.Call] = []
    for value in values:
        if isinstance(value, ast.Call) and _imports_by_name(value, imports):
            found.append(value)
        elif isinstance(value, ast.Name):
            held = _module_imports(func, value.id, imports, seen | {name})
            if held is None:
                return None
            found += held
        elif isinstance(value, ast.Subscript) and isinstance(value.value, ast.Name):
            puts = _put_into(func, value.value.id)
            if not puts:
                return None
            for put in puts:
                if not isinstance(put, ast.Name):
                    return None
                held = _module_imports(func, put.id, imports, seen | {name})
                if held is None:
                    return None
                found += held
        else:
            return None
    return found


def _takes(func: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> bool:
    """Whether *call*'s arguments bind to *func*'s parameters, by Python's rule: no more positional arguments than it
    takes, every keyword one of its parameters' names or taken by ``**``, every parameter without a default given.
    A ``*`` or ``**`` spread may fill anything."""
    args = func.args
    positional = [*args.posonlyargs, *args.args]
    spread = any(isinstance(one, ast.Starred) for one in call.args) or any(one.arg is None for one in call.keywords)
    given = len([one for one in call.args if not isinstance(one, ast.Starred)])
    if given > len(positional) and args.vararg is None:
        return False
    by_name = {one.arg for one in [*args.args, *args.kwonlyargs]}
    keywords = {one.arg for one in call.keywords if one.arg is not None}
    if args.kwarg is None and not keywords <= by_name:
        return False
    if spread:
        return True
    defaulted = len(args.defaults)
    required = [one.arg for one in positional[: len(positional) - defaulted]]
    if any(name not in keywords for name in required[given:]):
        return False
    return all(
        one.arg in keywords for one, default in zip(args.kwonlyargs, args.kw_defaults, strict=True) if default is None
    )


def module_dispatches(calls: Calls, modules: list[SourceModule]) -> list[ModuleDispatch]:
    """Every function of the build's modules calling a function of a module it imports by a name it does not spell,
    and the module-level functions of the corpus that call can run (:class:`ModuleDispatch`).

    The module is read on the function's own statements: the local the call is made on holds, on every way they bind
    it, an import by a name (:func:`_module_imports`) -- daemon_loop's ``the_module = module_map[dem_name]``,
    ``module_map[dem_name] = the_module`` after ``the_module = importlib.import_module(f".{mod_name}",
    mod_package)``.  The candidates: each module-level function of the build's modules with the called name taking
    every such call's arguments (:func:`_takes`).

    And each function :meth:`Calls.by_module` reads -- importing the module its parameter names, ``__import__`` walked
    down by ``getattr`` or ``importlib.import_module``, and calling a function of it with its own arguments
    (``JediMaster.launcher``) --, with each of its calls naming a module of the corpus and the function that runs
    there (:meth:`Calls.module_calls`; *named*), and whether every call is one (*whole*)."""
    ids = _Ids(calls)
    tops: dict[str, list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]] = {}
    for module in modules:
        for node in module.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                tops.setdefault(node.name, []).append((module.rel_path, node))
    found: dict[tuple[str, str, tuple[int, ...]], tuple[CallSite, list[ast.Call], list[ast.Call]]] = {}
    for module in modules:
        imports = _imports(module.tree)
        for node in ast.walk(module.tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            receiver = node.func.value
            if not isinstance(receiver, ast.Name):
                continue
            func = pathcond.enclosing_function(node)
            if func is None:
                continue
            held = _module_imports(func, receiver.id, imports)
            if not held:
                continue
            owner = ids.of(module.rel_path, func)
            if owner is None:
                continue
            key = (owner, node.func.attr, tuple(sorted(one.lineno for one in held)))
            entry = found.setdefault(key, (CallSite(module.rel_path, func, node), held, []))
            entry[2].append(node)
    out = []
    for (owner, function, _lines), (site, held, made) in sorted(found.items(), key=lambda item: item[0]):
        first = held[0]
        package = first.args[1] if len(first.args) > 1 else next(
            (one.value for one in first.keywords if one.arg == "package"), None
        )
        candidates = sorted(
            spelled
            for file, node in tops.get(function, [])
            if all(_takes(node, call) for call in made) and (spelled := ids.of(file, node))
        )
        out.append(
            ModuleDispatch(
                owner=owner,
                file=site.file,
                lines=sorted({call.lineno for call in made}),
                function=function,
                imported_at=sorted({one.lineno for one in held}),
                name=ast.unparse(first.args[0]),
                package="" if package is None else ast.unparse(package),
                candidates=candidates,
            )
        )
    held_owners = {(one.owner, one.function) for one in out}
    for module in modules:
        imports = _imports(module.tree)
        for defined in ast.walk(module.tree):
            if not isinstance(defined, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            launch = calls.by_module(module.rel_path, defined)
            owner = ids.of(module.rel_path, defined) if launch is not None else None
            if launch is None or owner is None:
                continue
            parameter, inner = launch
            function = inner.func.attr  # type: ignore[attr-defined]
            if (owner, function) in held_owners:
                continue
            made = [
                node.value
                for node in own_nodes(defined)
                if isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)
                and _imports_by_name(node.value, imports)
                and isinstance(node.value.args[0], ast.Name)
                and node.value.args[0].id == parameter
            ]
            if not made:
                continue
            package = made[0].args[1] if len(made[0].args) > 1 else None
            named = []
            for site in calls.module_calls(module.rel_path, defined):
                target = getattr(site.call, MODULE_TARGET)
                spelled = ids.of(target.file, target.func)
                caller = ids.of(site.file, site.func)
                if spelled is None or caller is None:
                    continue
                named.append(
                    ModuleCall(
                        at=f"{site.file}:{site.call.lineno}",
                        caller=caller,
                        module=_dotted(target.file),
                        target=spelled,
                        started=getattr(site.call, LAUNCHED_BY, None) is not None,
                    )
                )
            out.append(
                ModuleDispatch(
                    owner=owner,
                    file=module.rel_path,
                    lines=[inner.lineno],
                    function=function,
                    imported_at=sorted({one.lineno for one in made}),
                    name=ast.unparse(made[0].args[0]),
                    package="" if package is None else ast.unparse(package),
                    candidates=sorted(
                        spelled
                        for file, node in tops.get(function, [])
                        if _takes(node, inner) and (spelled := ids.of(file, node))
                    ),
                    named=sorted(named, key=lambda one: (one.at, one.target)),
                    whole=calls.module_calls_whole(module.rel_path, defined),
                )
            )
    return sorted(out, key=lambda one: (one.owner, one.function, one.imported_at))


def _dotted(file: str) -> str:
    """The dotted name of the module *file* is: ``pandajedi/jediorder/PostProcessor.py`` ->
    ``pandajedi.jediorder.PostProcessor``."""
    path = file[: -len(".py")] if file.endswith(".py") else file
    parts = path.split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


# -- a process sent a signal ----------------------------------------------------------------------------------------


def _library(calls: Calls, file: str, expression: ast.expr) -> Optional[tuple[str, str]]:
    """``(module, name)`` *expression* names through *file*'s imports (:meth:`Types.library_class`), or ``None``."""
    return calls.types.library_class(file, expression) if isinstance(expression, (ast.Name, ast.Attribute)) else None


def _constructions(calls: Calls, file: str, values: list[ast.expr]) -> Optional[frozenset[tuple[str, str]]]:
    """The process classes *values* construct, where every one is a construction of one (:data:`PROCESS_CLASSES`)."""
    found = set()
    for value in values:
        library = _library(calls, file, value.func) if isinstance(value, ast.Call) else None
        if library not in callfacts.PROCESS_CLASSES:
            return None
        found.add(library)
    return frozenset(found) or None


def _self_field(func: ast.AST, expression: ast.expr) -> Optional[str]:
    """``F`` where *expression* is ``self.F`` in a method *func* (its first parameter ``self``)."""
    args = getattr(func, "args", None)
    first = (args.posonlyargs + args.args)[:1] if args is not None else []
    if (
        isinstance(expression, ast.Attribute)
        and isinstance(expression.value, ast.Name)
        and first
        and expression.value.id == first[0].arg == "self"
    ):
        return expression.attr
    return None


def _process_classes(
    calls: Calls, file: str, func: ast.AST, receiver: ast.expr
) -> Optional[frozenset[tuple[str, str]]]:
    """The classes *receiver* is read as where each is a process class: declared so (:meth:`Types.library_classes`),
    or a local or a field of ``self`` its function's or class's statements bind only to their constructions
    (``matcher = subprocess.Popen(...)``, ``self.process = multiprocessing.Process(...)``).  An empty set where it is
    read as a class that holds no process; ``None`` where it is read as none."""
    declared = calls.types.library_classes(file, func, receiver)
    if declared:
        return declared if declared <= callfacts.PROCESS_CLASSES else frozenset()
    if isinstance(receiver, ast.Name):
        values = _bound_to(func, receiver.id)
        outer = _enclosing(func, receiver.id) if not values else None
        return _constructions(calls, file, values if outer is None else _bound_to(outer, receiver.id))
    field = _self_field(func, receiver)
    held = calls.types.method_class(file, func) if field is not None else None
    if held is None or field is None:
        return None
    return _constructions(calls, held[0], _field_bindings(held[1], field))


def _field_bindings(cls: ast.ClassDef, field: str) -> list[ast.expr]:
    """The values the methods of *cls* bind ``self.<field>`` to (:func:`pathcond.attribute_expressions`, method by
    method: it enters no nested function)."""
    return [
        value
        for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for value in pathcond.attribute_expressions(node, field)
    ]


def _defines(modules: list[SourceModule], name: str) -> bool:
    """Whether a function of the build's modules is named *name*."""
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        for module in modules
        for node in ast.walk(module.tree)
    )


def _kill_of(calls: Calls, site: CallSite, any_send_signal: bool) -> Optional[tuple[str, str, ast.expr]]:
    """``(by, signal, victim)`` of the call at *site* where it sends a process a signal (:class:`ProcessKill`)."""
    call, called = site.call, site.call.func
    library = _library(calls, site.file, called)
    if library in callfacts.KILL_FUNCTIONS:
        position = callfacts.KILL_FUNCTIONS[library]  # type: ignore[index]
        if len(call.args) <= position:
            return None
        return ".".join(library), ast.unparse(call.args[position]), call.args[0]  # type: ignore[arg-type]
    if library is not None or not isinstance(called, ast.Attribute) or called.attr not in callfacts.KILL_METHODS:
        return None
    sent = callfacts.KILL_METHODS[called.attr]
    signal = sent if sent is not None else (ast.unparse(call.args[0]) if call.args else "")
    classes = _process_classes(calls, site.file, site.func, called.value)
    if classes:
        return ", ".join(f"{module}.{name}.{called.attr}" for module, name in sorted(classes)), signal, called.value
    # An object read as no class, sent a signal by a name only the library's process classes define: kill_proc_tree's
    # ``p``, an element of psutil's children list.
    placed = calls.callees(site.file, site.func, call).targets
    if classes is None and sent is None and not any_send_signal and not placed:
        return called.attr, signal, called.value
    return None


def _signal_default(func: ast.AST, signal: str) -> str:
    """The default of *func*'s parameter named *signal*, as written; empty where it is none or has none."""
    args = getattr(func, "args", None)
    if args is None:
        return ""
    positional = [*args.posonlyargs, *args.args]
    named = [one.arg for one in positional][len(positional) - len(args.defaults):]
    defaults = dict(zip(named, args.defaults, strict=True))
    defaults.update(
        {
            one.arg: default
            for one, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
            if default is not None
        }
    )
    held = defaults.get(signal)
    return ast.unparse(held) if held is not None else ""


class _Victim:
    """What a victim is read from in one function: the process itself, fields of ``self``, the function's
    parameters, and what is read no further."""

    def __init__(self, calls: Calls, file: str, func: ast.AST) -> None:
        self.calls, self.file, self.func = calls, file, func
        self.own = False
        self.fields: set[str] = set()
        self.made: set[str] = set()
        self.parameters: set[str] = set()
        self.open: list[str] = []
        self._seen: set[str] = set()

    def read(self, expression: ast.expr) -> None:
        """Read *expression*: a call naming the process itself; a process class built (its pid handed) or a
        method of a process object (its tree: ``parent.children()``); ``X.pid`` as ``X``; a field of ``self``; a
        list, tuple or set display by its elements; a parameter; a local, by each value its own statements bind it
        to, a loop over it takes from it, or a call puts in it (``children.append(parent)``).  Anything else is
        open."""
        if isinstance(expression, ast.Call):
            library = _library(self.calls, self.file, expression.func)
            if library in callfacts.OWN_PROCESS:
                self.own = True
            elif library == callfacts.PSUTIL_PROCESS:
                for argument in expression.args[:1] or [one.value for one in expression.keywords if one.arg == "pid"]:
                    self.read(argument)
            elif library in callfacts.PROCESS_CLASSES:
                self.made.add(f"{self.file}:{expression.lineno}")
            elif isinstance(expression.func, ast.Attribute) and _process_classes(
                self.calls, self.file, self.func, expression.func.value
            ):
                self.read(expression.func.value)
            else:
                self._open(expression)
            return
        field = _self_field(self.func, expression)
        if field is not None:
            held = self.calls.types.method_class(self.file, self.func)
            spelled = _Ids(self.calls).of(*held) if held is not None else None
            if spelled is None:
                self._open(expression)
            else:
                self.fields.add(f"{spelled}.{field}")
            return
        if isinstance(expression, ast.Attribute) and expression.attr == "pid":
            self.read(expression.value)
            return
        if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
            for element in expression.elts:
                self.read(element)
            return
        if not isinstance(expression, ast.Name):
            self._open(expression)
            return
        name = expression.id
        if name in self._seen:
            return
        self._seen.add(name)
        if name in _parameter_names(self.func):
            self.parameters.add(name)
            return
        values = [*_bound_to(self.func, name), *_iterated(self.func, name), *_appended(self.func, name)]
        outer = _enclosing(self.func, name) if not values else None
        if outer is not None:
            # A nested function's free name is its enclosing function's (pathcond.closure_scope).
            inner = _Victim(self.calls, self.file, outer)
            inner.read(expression)
            self.own = self.own or inner.own
            self.fields |= inner.fields
            self.made |= inner.made
            self.open += inner.open + [f"{self.file}:{outer.lineno} {one}" for one in sorted(inner.parameters)]
            return
        if not values:
            self._open(expression)
        for value in values:
            self.read(value)

    def _open(self, expression: ast.expr) -> None:
        self.open.append(f"{self.file}:{expression.lineno} {ast.unparse(expression)}")


def _enclosing(func: ast.AST, name: str) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The function a name *func* reads and neither binds nor declares global is looked up in, by Python's rule
    (:func:`pathcond.closure_scope`); ``None`` where *func* holds it or no enclosing function does."""
    if pathcond.holds(func, name) or name in pathcond.declared_names(func)[0]:
        return None
    return pathcond.closure_scope(func, name, pathcond.holds)


def _parameter_names(func: ast.AST) -> list[str]:
    """*func*'s parameters but a method's ``self``."""
    args = getattr(func, "args", None)
    if args is None:
        return []
    names = [one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]]
    return [name for name in names if name != "self"]


def _iterated(func: ast.AST, name: str) -> list[ast.expr]:
    """The containers a ``for`` of *func*'s own statements takes the local *name* from: ``for p in children``."""
    return [
        node.iter
        for node in own_nodes(func)
        if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name) and node.target.id == name
    ]


def _appended(func: ast.AST, name: str) -> list[ast.expr]:
    """The values *func*'s own statements put in the list *name*: ``name.append(v)``, ``name.insert(i, v)``."""
    found = []
    for node in own_nodes(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
            and node.args
        ):
            if node.func.attr == "append":
                found.append(node.args[0])
            elif node.func.attr == "insert" and len(node.args) == 2:
                found.append(node.args[1])
    return found


def _edges_into(record: reach.ReachGraph) -> dict[str, list[tuple[ReachNode, ReachCall]]]:
    into: dict[str, list[tuple[ReachNode, ReachCall]]] = {}
    for row in record.rows.values():
        for call in row.calls:
            into.setdefault(call.to, []).append((row, call))
    return into


def _call_at(calls: Calls, file: str, func: ast.AST, line: int, target: ast.AST) -> Optional[ast.Call]:
    """The call of *func*'s own on *line* placed at the definition *target*."""
    for node in own_nodes(func):
        if isinstance(node, ast.Call) and node.lineno == line:
            if any(one.func is target for one in calls.callees(file, func, node).targets):
                return node
    return None


def process_kills(
    calls: Calls,
    modules: list[SourceModule],
    record: Optional[reach.ReachGraph],
    starts: list[ProcessStart],
) -> list[ProcessKill]:
    """Every call of the build's modules sending a process a signal (:func:`_kill_of`), the victim read back
    (:class:`_Victim`) through the ways up the reach record -- each parameter it is read from to what each way hands
    it -- to fields of ``self`` and the starts that build them, and every way into the kill's function and up from
    there, with its tests (:func:`entered.way_in`)."""
    if record is None:
        return []
    trees = {module.rel_path: module.tree for module in modules}
    files = set(trees)
    ids = _Ids(calls)
    into = _edges_into(record)
    any_send_signal = _defines(modules, "send_signal")
    found: list[ProcessKill] = []
    for name in sorted({*callfacts.KILL_METHODS, *(name for _module, name in callfacts.KILL_FUNCTIONS)}):
        for site in calls.every_call().get(name, []):
            if site.file not in files or site.in_module:
                continue
            owner = ids.of(site.file, site.func)
            killed = _kill_of(calls, site, any_send_signal) if owner is not None else None
            if killed is None or owner is None:
                continue
            by, signal, whom = killed
            victim = _Victim(calls, site.file, site.func)
            victim.read(whom)
            ways, fields, own, opened, made = _up(calls, trees, record, into, owner, victim)
            found.append(
                ProcessKill(
                    owner=owner,
                    file=site.file,
                    line=site.call.lineno,
                    by=by,
                    signal=signal,
                    signal_default=_signal_default(site.func, signal),
                    whom=ast.unparse(whom),
                    own=own,
                    fields=sorted(fields),
                    made=sorted(made),
                    started=sorted({*_started(calls, starts, fields), *_built(starts, made)}),
                    open=sorted(set(opened)),
                    conditions=pathcond.arm_condition(site.call),
                    ways=ways,
                )
            )
    return sorted(found, key=lambda one: (one.file, one.line))


def _up(
    calls: Calls,
    trees: dict[str, ast.AST],
    record: reach.ReachGraph,
    into: dict[str, list[tuple[ReachNode, ReachCall]]],
    owner: str,
    victim: _Victim,
) -> tuple[list[KillWay], set[str], bool, list[str], set[str]]:
    """Every way into *owner* and up from there, and the victim read through the parameters each hands."""
    ways: list[KillWay] = []
    fields, own, opened, made = set(victim.fields), victim.own, list(victim.open), set(victim.made)
    wanted: dict[str, set[str]] = {owner: set(victim.parameters)}
    queue, seen = [owner], {owner}
    while queue:
        to = queue.pop(0)
        target_row = record.rows.get(to)
        target = entered.definition(trees, target_row) if target_row is not None else None
        for caller, call in into.get(to, []):
            caller_func = entered.definition(trees, caller)
            for line in call.lines or [call.line]:
                site = entered.way_in(trees, caller, call, line)
                handed: list[str] = []
                parameters = wanted.get(to, set())
                node = (
                    _call_at(calls, _file_of(caller.owner), caller_func, line, target)
                    if parameters and caller_func is not None and target is not None and call.how == "call"
                    else None
                )
                if parameters and node is None:
                    opened += [f"{_file_of(to)}:{getattr(target, 'lineno', 0)} {one}" for one in sorted(parameters)]
                if node is not None and caller_func is not None and target is not None:
                    calling = CallSite(_file_of(caller.owner), caller_func, node)
                    bound = calls.handed(calling, _target(calls, to, target))
                    reader = _Victim(calls, _file_of(caller.owner), caller_func)
                    for parameter in sorted(parameters):
                        argument = bound.get(parameter)
                        if argument is None:
                            opened.append(f"{_file_of(to)}:{getattr(target, 'lineno', 0)} {parameter}")
                            continue
                        handed.append(f"{parameter}={ast.unparse(argument)}")
                        reader.read(argument)
                    fields |= reader.fields
                    made |= reader.made
                    own = own or reader.own
                    opened += reader.open
                    if reader.parameters:
                        wanted.setdefault(caller.owner, set()).update(reader.parameters)
                ways.append(KillWay(**site.model_dump(), caller=caller.owner, to=to, handed=handed))
            if caller.owner not in seen:
                seen.add(caller.owner)
                queue.append(caller.owner)
    return ways, fields, own, opened, made


def _file_of(owner: str) -> str:
    return owner.partition("::")[0]


def _target(calls: Calls, owner: str, func: ast.AST) -> Target:
    held = calls.types.method_class(_file_of(owner), func)
    return Target(_file_of(owner), func, held[1] if held is not None else None)


def _built(starts: list[ProcessStart], made: set[str]) -> list[str]:
    """``<owner>:<line>`` of each start built at a line of *made* (``<file>:<line>``)."""
    return [f"{start.owner}:{start.line}" for start in starts if f"{start.file}:{start.line}" in made]


def _started(calls: Calls, starts: list[ProcessStart], fields: set[str]) -> list[str]:
    """``<owner>:<line>`` of each start whose construction is the one binding of a field of *fields* in its class."""
    found = []
    for start in starts:
        tree = calls.types.tree(start.file)
        statement = next(
            (
                node
                for node in (ast.walk(tree) if tree is not None else ())
                if isinstance(node, ast.Assign) and node.lineno == start.line and isinstance(node.value, ast.Call)
            ),
            None,
        )
        if statement is None or len(statement.targets) != 1:
            continue
        func = pathcond.enclosing_function(statement)
        field = _self_field(func, statement.targets[0]) if func is not None else None
        held = calls.types.method_class(start.file, func) if field is not None and func is not None else None
        spelled = _Ids(calls).of(*held) if held is not None else None
        if spelled is None or f"{spelled}.{field}" not in fields:
            continue
        bindings = _field_bindings(held[1], field)  # type: ignore[index, arg-type]
        if bindings and all(value is statement.value for value in bindings):
            found.append(f"{start.owner}:{start.line}")
    return sorted(found)


#: :attr:`SignalHandler.kept_premise` where the starts reached after a set keep its handler.
KEPT_FORK = (
    "the start method is fork: the corpus sets none, and Linux's default is fork before Python 3.14; a child started "
    "by fork keeps its parent's handlers, and multiprocessing's fork start sets none"
)
#: The calls choosing a start method other than the default.
_START_METHODS = frozenset({"set_start_method", "get_context"})


def signal_handlers(
    calls: Calls,
    modules: list[SourceModule],
    record: Optional[reach.ReachGraph] = None,
    starts: Sequence[ProcessStart] = (),
    dispatches: Sequence[ModuleDispatch] = (),
) -> list[SignalHandler]:
    """Every ``signal.signal(sig, handler)`` of the build's modules (:class:`SignalHandler`): in a function, or in a
    module's own body (owner ``<file>::<module>``; *script* where its ``__main__`` block sets it).

    With the reach *record*, the *starts* and the *dispatches*: the process starts a run reaches after each set
    (:func:`_after`) that keep its handler, those whose process sets one of its signals itself, and the premise."""
    files = {module.rel_path for module in modules}
    ids = _Ids(calls)
    sites = []
    for site in calls.every_call().get(callfacts.SIGNAL_SETTER[1], []):
        if site.file not in files or len(site.call.args) < 2:
            continue
        if _library(calls, site.file, site.call.func) != callfacts.SIGNAL_SETTER:
            continue
        owner = f"{site.file}::<module>" if site.in_module else ids.of(site.file, site.func)
        if owner is not None:
            sites.append((site, owner, _signals(calls, site, site.call.args[0])))
    chosen = sorted(
        f"{site.file}:{site.call.lineno}"
        for name in _START_METHODS
        for site in calls.every_call().get(name, [])
        if site.file in files
    )
    found = []
    for site, owner, signals in sites:
        handler = site.call.args[1]
        targets = calls.named_callables(site.file, site.func, handler)
        kept: list[str] = []
        replaced: list[str] = []
        premise = ""
        if record is not None:
            kept, replaced, premise = _kept(calls, ids, record, starts, dispatches, sites, site, owner, signals, chosen)
        found.append(
            SignalHandler(
                owner=owner,
                file=site.file,
                line=site.call.lineno,
                signals=signals,
                handler=sorted({spelled for one in targets if (spelled := ids.of(one.file, one.func))}),
                handler_text=ast.unparse(handler),
                script=site.in_module and pathcond.under_main(site.call),
                kept_by=kept,
                replaced_in=replaced,
                kept_premise=premise,
            )
        )
    return sorted(found, key=lambda one: (one.file, one.line))


def _after(site: CallSite) -> list[ast.Call]:
    """The calls a run of *site*'s function -- or module body -- makes after *site*: those of the statements after
    its own in its block and in each block around it, a loop's whole body where it is in one (its next turns run
    the statements before it again); not into a nested function, lambda or class."""
    found: list[ast.Call] = []
    node: ast.AST = site.call
    while node is not site.func:
        parent = getattr(node, "parent", None)
        if parent is None:
            break
        for name in ("body", "orelse", "finalbody"):
            block = getattr(parent, name, None)
            if not isinstance(block, list) or not any(one is node for one in block):
                continue
            index = next(at for at, one in enumerate(block) if one is node)
            loop = isinstance(parent, (ast.For, ast.AsyncFor, ast.While)) and name == "body"
            for statement in block if loop else block[index + 1 :]:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                found += [one for one in (statement, *own_nodes(statement)) if isinstance(one, ast.Call)]
            break
        node = parent
    return found


def _reached(
    record: reach.ReachGraph, owners: list[str], runs: dict[str, list[str]], cut: frozenset[tuple[str, int]]
) -> set[str]:
    """Every function reached from *owners* through the reach record's calls and the functions a module dispatch
    runs (*runs*); not through a call at a place of *cut* (``(owner, line)``)."""
    seen: set[str] = set()
    queue = list(owners)
    while queue:
        owner = queue.pop()
        if owner in seen:
            continue
        seen.add(owner)
        row = record.rows.get(owner)
        for call in row.calls if row is not None else []:
            if not any((owner, line) in cut for line in {call.line, *call.lines}):
                queue.append(call.to)
        queue.extend(runs.get(owner, []))
    return seen


def _overlaps(one: list[str], other: list[str]) -> bool:
    """Whether two sets' signals share one; a signal not read as written (a name) may be any."""
    unread = any(not sig.startswith("signal.") for sig in [*one, *other])
    return unread or bool(set(one) & set(other))


def _kept(
    calls: Calls,
    ids: _Ids,
    record: reach.ReachGraph,
    starts: Sequence[ProcessStart],
    dispatches: Sequence[ModuleDispatch],
    sites: list[tuple[CallSite, str, list[str]]],
    site: CallSite,
    owner: str,
    signals: list[str],
    chosen: list[str],
) -> tuple[list[str], list[str], str]:
    """``(kept_by, replaced_in, kept_premise)`` of the set at *site* in *owner* (:class:`SignalHandler`): from the
    calls after it (:func:`_after`) and the functions *owner*'s own dispatch runs where its call is one of them."""
    after = _after(site)
    forks = [one for one in starts if one.kind == START_PROCESS]
    cut = frozenset((one.owner, one.line) for one in forks)
    places = {f"{one.file}:{one.line}" for one in forks}
    # Where a dispatch's owner runs, other than as a start's target: every candidate where a call is not named, else
    # the targets of the named calls that are not a process start's (those run only in the start's process).
    runs = {
        one.owner: [call.target for call in one.named if call.at not in places] if one.whole else list(one.candidates)
        for one in dispatches
    }
    lines = {call.lineno for call in after}
    owners = sorted(
        {
            spelled
            for call in after
            for target in calls.callees(site.file, site.func, call).targets
            if (spelled := ids.of(target.file, target.func))
        }
        | {
            target
            for one in dispatches
            if one.owner == owner and lines & set(one.lines)
            for target in runs[one.owner]
        }
    )
    here = _reached(record, owners, runs, cut)
    found = [one for one in forks if one.owner in here or (one.owner == owner and one.line in lines)]
    if not found:
        return [], [], ""
    if chosen:
        methods = ", ".join(chosen)
        return [], [], f"the corpus sets a start method ({methods}): which processes keep the handler is not read"
    ids_after = {id(call) for call in after}
    again = sorted(
        f"{other.file}:{other.call.lineno}"
        for other, its_owner, its in sites
        if other is not site
        and _overlaps(signals, its)
        and ((other.file == site.file and id(other.call) in ids_after) or its_owner in here)
    )
    if again:
        return [], [], f"the setting process sets these signals again ({', '.join(again)}): not read"
    # Process by process: a start's process that sets none of these signals keeps the handler, and so do the
    # processes it starts; one that sets one is not followed further (its children take its handler, or the one
    # before its own set: the order is not read).
    kept: list[str] = []
    replaced: list[str] = []
    seen: set[tuple[str, int]] = set()
    queue = list(found)
    while queue:
        start = queue.pop()
        if (start.owner, start.line) in seen:
            continue
        seen.add((start.owner, start.line))
        place = f"{start.file}:{start.line}"
        first = [*start.targets, *(call.target for one in dispatches for call in one.named if call.at == place)]
        inside = _reached(record, first, runs, cut)
        if any(its_owner in inside and _overlaps(signals, its) for other, its_owner, its in sites if other is not site):
            replaced.append(f"{start.owner}:{start.line}")
            continue
        kept.append(f"{start.owner}:{start.line}")
        queue += [one for one in forks if one.owner in inside]
    return sorted(kept), sorted(replaced), KEPT_FORK if kept else ""


def _module_value(calls: Calls, file: str, name: str, depth: int = 0) -> Optional[ast.expr]:
    """The value *file*'s body binds *name* to, once; or, where it binds none, the one the module it imports *name*
    from binds it to."""
    tree = calls.types.tree(file)
    bound = [
        node.value
        for node in (tree.body if isinstance(tree, ast.Module) else [])
        if isinstance(node, ast.Assign) and [ast.unparse(one) for one in node.targets] == [name]
    ]
    if len(bound) == 1:
        return bound[0]
    held = calls.types.imports(file).get(name)
    other = calls.types.module_file(held[0]) if held is not None and held[1] else None
    if bound or other is None or depth > calls.types.DEPTH:
        return None
    return _module_value(calls, other, held[1], depth + 1)  # type: ignore[index]


def _signals(calls: Calls, site: CallSite, sig: ast.expr) -> list[str]:
    """*sig* as written; a loop name's: each element of what the loop runs over, a list display or a module's name
    its body binds once to one, or that the module imports it from does (daemon_loop's ``for sig in END_SIGNALS``,
    master_systemd's, imported from daemons.utils)."""
    if isinstance(sig, ast.Name):
        runs = _iterated(site.func, sig.id)
        if len(runs) == 1:
            over = runs[0]
            if isinstance(over, ast.Name):
                over = _module_value(calls, site.file, over.id) or over
            if isinstance(over, (ast.List, ast.Tuple, ast.Set)):
                return [ast.unparse(one) for one in over.elts]
    return [ast.unparse(sig)]


def kill_ways(kills: list[ProcessKill]) -> list[EnteredFrom]:
    """The kills' ways as the ways into the functions they go into (:class:`EnteredFrom`, sites only): the guard
    sources read their tests' names as an entered function's (:func:`heldfrom.guard_froms`)."""
    into: dict[str, list[EnteredSite]] = {}
    for kill in kills:
        for way in kill.ways:
            site = EnteredSite(**way.model_dump(include=set(EnteredSite.model_fields)))
            if site not in into.setdefault(way.to, []):
                into[way.to].append(site)
    return [EnteredFrom(owner=to, line=0, sites=sites) for to, sites in sorted(into.items())]


# -- how a process and a run in it end -----------------------------------------------------------------------------


def printed_lines(function_prints) -> dict[str, set[int]]:
    """``{file: the lines of its print statements}`` (:class:`FunctionPrintsNode`'s)."""
    found: dict[str, set[int]] = {}
    for node in function_prints:
        found.setdefault(node.owner.partition("::")[0], set()).update(one.line for one in node.statements or [])
    return found


def _block(statement: ast.AST) -> list[ast.stmt]:
    """The block holding *statement*."""
    parent = getattr(statement, "parent", None)
    for name in ("body", "orelse", "finalbody", "handlers"):
        block = getattr(parent, name, None)
        if isinstance(block, list) and any(one is statement for one in block):
            return block
    return []


def _prints_before(statement: ast.AST, printed: set[int]) -> list[int]:
    """The prints before *statement* in its block."""
    block = _block(statement)
    at = next((index for index, one in enumerate(block) if one is statement), 0)
    return [one.lineno for one in block[:at] if one.lineno in printed]


def _prints_after(statement: ast.AST, printed: set[int]) -> list[int]:
    """The prints after *statement* in its block, in its own statements and theirs."""
    block = _block(statement)
    at = next((index for index, one in enumerate(block) if one is statement), len(block))
    return sorted(
        node.lineno
        for one in block[at + 1:]
        for node in [one, *own_nodes(one)]
        if isinstance(node, ast.stmt) and node.lineno in printed
    )


def _exit(statement: ast.stmt, kind: str, printed: set[int]) -> ProcessExit:
    return ProcessExit(
        kind=kind,
        line=statement.lineno,
        conditions=pathcond.arm_condition(statement),
        prints=_prints_before(statement, printed),
    )


def _loop_of(statement: ast.AST) -> Optional[ast.AST]:
    """The loop a ``break`` leaves: the innermost holding it, in its own function."""
    for ancestor in pathcond.ancestors(statement):
        if isinstance(ancestor, (ast.For, ast.AsyncFor, ast.While)):
            return ancestor
        if isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return None
    return None


def _caught(statement: ast.AST, func: ast.AST) -> bool:
    """Whether a raise at *statement* is caught in *func*: a ``try`` of it holds it in its body and has a handler
    catching every exception."""
    child: ast.AST = statement
    for ancestor in pathcond.ancestors(statement):
        if ancestor is func:
            return False
        if isinstance(ancestor, ast.Try) and any(one is child for one in ancestor.body):
            if any(reaching.catches_all(handler) for handler in ancestor.handlers):
                return True
        child = ancestor
    return False


def _may_raise(statement: ast.stmt) -> bool:
    """Whether *statement* can raise by its own expressions, its blocks left out (:func:`reaching.may_raise`)."""
    if isinstance(statement, (ast.If, ast.While)):
        return reaching.may_raise(statement.test)
    if isinstance(statement, (ast.For, ast.AsyncFor)):
        return reaching.may_raise(statement.iter)
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return any(reaching.may_raise(one.context_expr) for one in statement.items)
    if isinstance(statement, (ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    return reaching.may_raise(statement)


def _process_end(start: ProcessStart, target: str, func: ast.AST, printed: set[int]) -> ProcessEnd:
    exits: list[ProcessExit] = []
    uncaught: list[int] = []
    body: list[ast.stmt] = func.body  # type: ignore[attr-defined]
    loops = [index for index, one in enumerate(body) if isinstance(one, (ast.For, ast.AsyncFor, ast.While))]
    last_loop = body[loops[-1]] if loops else None
    leaves = [
        _exit(node, EXIT_BREAK, printed)
        for node in (own_nodes(last_loop) if last_loop is not None else ())
        if isinstance(node, ast.Break) and _loop_of(node) is last_loop
    ]
    for node in own_nodes(func):
        if not isinstance(node, ast.stmt):
            continue
        if isinstance(node, ast.Return):
            exits.append(_exit(node, EXIT_RETURN, printed))
        elif isinstance(node, ast.Raise) and not _caught(node, func):
            exits.append(_exit(node, EXIT_RAISE, printed))
        elif _may_raise(node) and not _caught(node, func):
            uncaught.append(node.lineno)
    if not isinstance(body[-1], (ast.Return, ast.Raise)):
        tail = body[loops[-1] + 1:] if loops else []
        exits.append(
            ProcessExit(
                kind=EXIT_END,
                line=func.end_lineno or body[-1].lineno,  # type: ignore[attr-defined]
                prints=sorted(
                    node.lineno
                    for one in tail
                    for node in [one, *own_nodes(one)]
                    if isinstance(node, ast.stmt) and node.lineno in printed
                ),
            )
        )
    return ProcessEnd(
        start=f"{start.owner}:{start.line}",
        target=target,
        exits=sorted(exits, key=lambda one: one.line),
        leaves=sorted(leaves, key=lambda one: one.line),
        uncaught=sorted(set(uncaught)),
    )


#: :attr:`UncaughtRow.premises`.
PREMISE_BOOTSTRAP = (
    "multiprocessing's BaseProcess._bootstrap writes 'Process <name>:' and the traceback to the process's sys.stderr "
    "when its run raises, and the process exits with code 1; a SystemExit ends it with its code and no traceback"
)
PREMISE_NAME_DEFAULT = "no name= where the start is built: the class's default, '<class>-<n>', n its count"
PREMISE_NAME_GIVEN = "the name= the start is built with; a name set after (p.name = ..., the class's own) is not read"
PREMISE_NAME_UNREAD = "the start is read at its start() call: the name its object was built with is not read"


def _uncaught_rows(trees: dict[str, ast.AST], start: ProcessStart, end: ProcessEnd) -> list[UncaughtRow]:
    """What the runtime writes where *end*'s target raises past its handlers: ``Process <name>:``, the name read off
    the start's construction (:attr:`UncaughtRow.text`); none where the target cannot raise past them."""
    if not end.uncaught and not any(one.kind == EXIT_RAISE for one in end.exits):
        return []
    tree = trees.get(start.file)
    at = [node for node in (ast.walk(tree) if tree is not None else ()) if isinstance(node, ast.Call)
          and node.lineno == start.line]
    built = next((node for node in at if not (isinstance(node.func, ast.Attribute) and node.func.attr == "start")), None)
    named = next((keyword.value for keyword in built.keywords if keyword.arg == "name"), None) if built else None
    cls = start.by.rpartition("::")[2].rpartition(".")[2]
    if built is None:
        text, pattern, premise = "Process {name}:", r"Process\ .*:", PREMISE_NAME_UNREAD
    elif named is None:
        text, pattern, premise = f"Process {cls}-{{n}}:", rf"Process\ {re.escape(cls)}-[\d:]+:", PREMISE_NAME_DEFAULT
    elif isinstance(named, ast.Constant) and isinstance(named.value, str):
        text, pattern, premise = f"Process {named.value}:", re.escape(f"Process {named.value}:"), PREMISE_NAME_GIVEN
    else:
        text, pattern, premise = f"Process {{{ast.unparse(named)}}}:", r"Process\ .*:", PREMISE_NAME_GIVEN
    return [UncaughtRow(text=text, pattern=pattern, premises=[PREMISE_BOOTSTRAP, premise])]


def _run_end(owner: str, file: str, func: ast.AST, call: ast.Call, printed: set[int]) -> RunEnd:
    statement = pathcond.site_of(call)
    returned: list[int] = []
    leaves: list[ProcessExit] = []
    handler: Optional[ast.ExceptHandler] = None
    loop: Optional[ast.AST] = None
    child: ast.AST = statement
    returned += _prints_after(statement, printed)
    for ancestor in pathcond.ancestors(statement):
        if ancestor is func:
            break
        if isinstance(ancestor, ast.Try) and any(one is child for one in ancestor.body):
            handler = next((one for one in ancestor.handlers if reaching.catches_all(one)), None)
            if handler is not None:
                break
        if loop is None and isinstance(ancestor, (ast.For, ast.AsyncFor, ast.While)):
            loop = ancestor
        if isinstance(ancestor, ast.stmt):
            returned += _prints_after(ancestor, printed)
        child = ancestor
    if loop is not None:
        leaves = [
            _exit(node, EXIT_BREAK, printed)
            for node in own_nodes(loop)
            if isinstance(node, ast.Break) and _loop_of(node) is loop
        ]
    raised: list[ProcessExit] = []
    if handler is not None:
        for node in own_nodes(handler):
            if isinstance(node, ast.Break):
                raised.append(_exit(node, EXIT_BREAK, printed))
            elif isinstance(node, ast.Return):
                raised.append(_exit(node, EXIT_RETURN, printed))
            elif isinstance(node, ast.Raise):
                raised.append(_exit(node, EXIT_RAISE, printed))
        if not raised or not isinstance(handler.body[-1], (ast.Break, ast.Return, ast.Raise, ast.Continue)):
            last = handler.body[-1]
            raised.append(ProcessExit(kind=EXIT_END, line=last.end_lineno or last.lineno, prints=[
                one.lineno for one in handler.body if one.lineno in printed
            ]))
    return RunEnd(
        owner=owner,
        file=file,
        line=call.lineno,
        returned=sorted(set(returned)),
        leaves=sorted(leaves, key=lambda one: one.line),
        handler=handler.lineno if handler is not None else 0,
        raised=sorted(raised, key=lambda one: one.line),
    )


def process_ends(
    calls: Calls,
    modules: list[SourceModule],
    starts: list[ProcessStart],
    dispatches: list[ModuleDispatch],
    printed: dict[str, set[int]],
) -> tuple[list[ProcessEnd], list[RunEnd]]:
    """How each process a start of kind ``process`` runs ends (:class:`ProcessEnd`), and each run a dispatch's call
    makes (:class:`RunEnd`), read on the functions' statements."""
    ids = _Ids(calls)
    defs: dict[str, tuple[str, ast.AST]] = {}
    for module in modules:
        for node in ast.walk(module.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (spelled := ids.of(module.rel_path, node)):
                defs[spelled] = (module.rel_path, node)
    trees = {module.rel_path: module.tree for module in modules}
    ends = [
        _process_end(start, target, defs[target][1], printed.get(defs[target][0], set()))
        for start in starts
        if start.kind == START_PROCESS
        for target in start.targets
        if target in defs
    ]
    by_start = {f"{start.owner}:{start.line}": start for start in starts}
    for end in ends:
        end.uncaught_rows = _uncaught_rows(trees, by_start[end.start], end)
    runs: list[RunEnd] = []
    for dispatch in dispatches:
        held = defs.get(dispatch.owner)
        if held is None:
            continue
        file, func = held
        for node in own_nodes(func):
            if isinstance(node, ast.Call) and node.lineno in dispatch.lines and isinstance(node.func, ast.Attribute):
                if node.func.attr == dispatch.function:
                    runs.append(_run_end(dispatch.owner, file, func, node, printed.get(file, set())))
    return ends, runs


def attach_kill_prints(kills: list[ProcessKill], modules: list[SourceModule], printed: dict[str, set[int]]) -> None:
    """Each kill's prints and each of its ways': the owner's, or the caller's, before the call in its block
    (:attr:`ProcessKill.prints`, :attr:`KillWay.prints`)."""
    trees = {module.rel_path: module.tree for module in modules}

    def before(file: str, line: int) -> list[int]:
        tree = trees.get(file)
        statement = next(
            (
                node
                for node in (ast.walk(tree) if tree is not None else ())
                if isinstance(node, ast.stmt) and node.lineno == line and not isinstance(node, ast.Try)
                and _block(node)
            ),
            None,
        )
        return _prints_before(statement, printed.get(file, set())) if statement is not None else []

    for kill in kills:
        kill.prints = before(kill.file, kill.line)
        for way in kill.ways:
            way.prints = before(_file_of(way.caller), way.line)


def kill_owners(kills: list[ProcessKill]) -> set[str]:
    """The functions making each kill and each call on its ways, as the reach graph names them."""
    return {kill.owner for kill in kills} | {way.caller for kill in kills for way in kill.ways}
