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
from typing import Optional

from bamboo.codemap import callfacts, pathcond
from bamboo.codemap.calls import Calls, CallSite, def_ids, own_nodes
from bamboo.codemap.models import (
    START_PROCESS,
    START_THREAD,
    ModuleDispatch,
    ProcessStart,
    SourceModule,
)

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
    every such call's arguments (:func:`_takes`)."""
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
    return out
