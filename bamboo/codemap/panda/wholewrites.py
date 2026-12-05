"""What a whole-spec write writes, way by way: the attributes set on the object before it (:class:`WholeWrite`).

``UPDATE ... SET {spec.bindUpdateChangesExpression()}`` with ``spec.valuesMap(onlyChanged=True)`` writes the columns
of the attributes changed on the object since it was read or made (a spec's ``__setattr__`` records a change of
value): :class:`SetFrom` says each column ``object`` and ``only_changed``, and which ones a run writes is the run's.
What the code says of it is where each attribute is set before the write: in the write's function, and in each
caller up a route (:meth:`Calls.routes`) while the object is the parameter it was handed --
``update_data_carousel_request_JEDI`` (pin j) sets ``modification_time`` at 138 before its ``UPDATE`` at 144, and
``DataCarousel.stage_request`` sets ``status`` and ``start_time`` (2683-2684) on the spec it read under its lock
(``dc_req_spec = locked_spec``, 2634) before handing it on through TaskBuffer.

An attribute is set before the call where a store of it (``obj.attr = value``, ``setattr(obj, "attr", value)``) or
a call of a method storing it on ``self`` (``obj.update_parameters(...)``) can reach the call with no binding of the
object's name between (:func:`bamboo.codemap.reaching.reaching`): the value it holds there, as written.  A call
handed the object (``self.cancel_request(dc_req_spec, ...)``) may set more: it is said, not read.
"""

from __future__ import annotations

import ast
from typing import Optional

from bamboo.codemap import calls as C
from bamboo.codemap import pathcond, reach
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import (
    SET_OBJECT,
    SPEC_SET_CALL,
    SPEC_SET_STORE,
    MapFragment,
    SpecSet,
    SpecWay,
    WholeWrite,
)
from bamboo.codemap.reaching import reaching

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

#: Where a way's walk ends (:attr:`SpecWay.origin`).
ORIGIN_PARAMETER = "parameter {name} of {owner}, no call placed hands it on"
ORIGIN_EXPRESSION = "{at} hands {expression}"
ORIGIN_UNREAD = "{at} {name}: its bindings not read"
ORIGIN_UNBOUND = "{at} {name}: not bound in the function"
#: :attr:`SpecWay.missed` where the route reader stopped going out (:data:`Calls.ROUTE_HOPS`).
MISSED_HOPS = "the routes are read {hops} calls out: the calls placed into {owner} are not followed"


def attach(fragment: MapFragment, calls: C.Calls) -> int:
    """Read :attr:`MapFragment.whole_writes`: one per statement writing an object's changed attributes, with what is
    set on the object before it in its function and on each way in.  The number of records."""
    names = reach._Names(calls.types)
    # A SetFrom names its function as a junction does, the file and the function's name alone: the function is the
    # innermost of the file holding the statement's line.
    by_file: dict[str, list[ast.AST]] = {}
    for file, func, _owner in names.functions:
        by_file.setdefault(file, []).append(func)
    by_statement: dict[tuple[str, int], tuple[str, str]] = {}
    for one in fragment.set_froms:
        if one.value == SET_OBJECT and one.only_changed and "." in one.text:
            by_statement.setdefault((one.owner, one.statement), (one.table, one.text.split(".", 1)[0]))
    found: list[WholeWrite] = []
    for (owner, line), (table, name) in sorted(by_statement.items()):
        file = owner.split("::", 1)[0]
        holding = [
            func
            for func in by_file.get(file, [])
            if getattr(func, "lineno", 0) <= line <= (getattr(func, "end_lineno", 0) or 0)
        ]
        held = max(holding, key=lambda one: getattr(one, "lineno", 0)) if holding else None
        statement = _statement_at(held, line) if held is not None else None
        if held is None or statement is None:
            continue
        func = held
        sets, handed, binding = _before(calls, file, func, name, statement)
        record = WholeWrite(owner=owner, statement=line, table=table, object=name, sets=sets, open=handed)
        if binding is not None:
            record.origin = binding
        elif name in C.parameter_names(func):
            record.ways = _ways(calls, names, file, func, name)
            if not record.ways:
                owned = calls.types.method_class(file, func)
                record.origin = ORIGIN_PARAMETER.format(name=name, owner=names.of(func) or owner)
                record.missed = list(calls.missed(C.Target(file, func, owned[1] if owned else None)))
        found.append(record)
    fragment.whole_writes = found
    return len(found)


def _ways(calls: C.Calls, names: reach._Names, file: str, func: ast.AST, name: str) -> list[SpecWay]:
    """Each way into *func*, caller by caller while the object is the parameter the caller was handed."""
    owned = calls.types.method_class(file, func)
    target = C.Target(file, func, owned[1] if owned else None)
    routes, _missed = calls.routes(target)
    found: dict[tuple[str, ...], SpecWay] = {}
    for route in routes:
        way = SpecWay()
        into, parameter, holder = target, name, ""
        for site in route.sites:
            at = f"{site.file}:{site.call.lineno}"
            value = calls.handed(site, into).get(parameter)
            way.chain.append(at)
            if not isinstance(value, ast.Name):
                way.origin = ORIGIN_EXPRESSION.format(at=at, expression=ast.unparse(value) if value is not None else "")
                break
            statement = _enclosing_statement(site.call)
            if statement is None or not isinstance(site.func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                way.origin = ORIGIN_UNREAD.format(at=at, name=value.id)
                break
            way.names.append(value.id)
            sets, handed, binding = _before(calls, site.file, site.func, value.id, statement)
            way.sets.extend(sets)
            way.open.extend(handed)
            if binding is not None:
                way.origin = binding
                break
            owned = calls.types.method_class(site.file, site.func)
            into, parameter = C.Target(site.file, site.func, owned[1] if owned else None), value.id
            holder = names.of(site.func) or f"{site.file}:{getattr(site.func, 'lineno', 0)}"
        else:
            if not way.origin:
                way.origin = ORIGIN_PARAMETER.format(name=parameter, owner=holder)
                way.missed = list(calls.missed(into))
                if len(route.sites) >= calls.ROUTE_HOPS and calls.callers(into):
                    way.missed.append(MISSED_HOPS.format(hops=calls.ROUTE_HOPS, owner=holder))
        found.setdefault(tuple(way.chain), way)
    return list(found.values())


def _before(
    calls: C.Calls, file: str, func: ast.AST, name: str, statement: ast.stmt
) -> tuple[list[SpecSet], list[str], Optional[str]]:
    """``(sets, handed, binding)`` of *name* where *statement* reads it in *func*: each attribute set on it that can
    reach *statement* with the value written; each call handed it that can; and the binding reaching *statement*
    where it is not *func*'s parameter (``<file>:<line> <binding>``), else None."""
    bindings = [binding.site for binding in pathcond.bindings(func, name) if not binding.nested]
    binding: Optional[str] = None
    try:
        held = pathcond.held_at(func, name, statement)  # type: ignore[arg-type]
    except ValueError:
        return [], [], ORIGIN_UNREAD.format(at=f"{file}:{statement.lineno}", name=name)
    arguments = getattr(func, "args", None)
    if held.kind == pathcond.HELD_UNBOUND:
        return [], [], ORIGIN_UNBOUND.format(at=f"{file}:{statement.lineno}", name=name)
    if held.kind != pathcond.HELD_PARAMETER:
        said = [f"{file}:{getattr(site, 'lineno', 0)} {_spelled(site)}" for site in held.sites if site is not arguments]
        if any(site is arguments for site in held.sites):
            said.append(f"the parameter {name}")
        binding = "; ".join(said) or ORIGIN_UNREAD.format(at=f"{file}:{statement.lineno}", name=name)
    stores: dict[str, list[tuple[ast.stmt, str, str]]] = {}
    handed: list[ast.stmt] = []
    for node in walk(func):
        site = _enclosing_statement(node)
        if site is None or site is statement or _scope_of(node) is not func:
            continue
        for attribute, value, how in _sets_on(calls, file, func, name, node):
            stores.setdefault(attribute, []).append((site, value, how))
        if isinstance(node, ast.Call) and any(
            isinstance(argument, ast.Name) and argument.id == name
            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]
        ):
            handed.append(site)
    sets: list[SpecSet] = []
    for attribute, held_stores in sorted(stores.items()):
        sites = [site for site, _value, _how in held_stores]
        for last in reaching(statement, sites, killers=bindings):
            value, how = next((value, how) for one, value, how in held_stores if one is last)
            sets.append(SpecSet(attribute=attribute, at=f"{file}:{getattr(last, 'lineno', 0)}", value=value, how=how))
    reached = [f"{file}:{one.lineno} {_spelled(one)}" for one in handed if reaching(statement, [one], killers=bindings)]
    return sets, sorted(set(reached), key=_line_key), binding


def _sets_on(calls: C.Calls, file: str, func: ast.AST, name: str, node: ast.AST) -> list[tuple[str, str, str]]:
    """The attributes *node* sets on *name*: ``(attribute, value as written, how)``."""
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = ast.unparse(node.value) if node.value is not None else ""
        return [
            (target.attr, value, SPEC_SET_STORE)
            for target in targets
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == name
        ]
    if not isinstance(node, ast.Call):
        return []
    if (
        isinstance(node.func, ast.Name)
        and node.func.id == "setattr"
        and len(node.args) == 3
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return [(node.args[1].value, ast.unparse(node.args[2]), SPEC_SET_STORE)]
    receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
    if not (isinstance(receiver, ast.Name) and receiver.id == name):
        return []
    found: list[tuple[str, str, str]] = []
    for target in calls.callees(file, func, node).targets:
        for attribute in _self_stores(target.func):
            found.append((attribute, ast.unparse(node), SPEC_SET_CALL))
    return found


def _self_stores(func: ast.AST) -> list[str]:
    """The attributes a method stores on its ``self`` in its own body."""
    arguments = getattr(func, "args", None)
    if arguments is None or not arguments.args:
        return []
    me = arguments.args[0].arg
    found: set[str] = set()
    for node in walk(func):
        if _scope_of(node) is not func or not isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            continue
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == me:
                found.add(target.attr)
    return sorted(found)


def _statement_at(func: ast.AST, line: int) -> Optional[ast.stmt]:
    """The innermost statement of *func* starting at *line*."""
    held = [node for node in walk(func) if isinstance(node, ast.stmt) and node.lineno == line and node is not func]
    return held[-1] if held else None


def _enclosing_statement(node: ast.AST) -> Optional[ast.stmt]:
    held: Optional[ast.AST] = node
    while held is not None and not isinstance(held, ast.stmt):
        held = getattr(held, "parent", None)
    return held


def _scope_of(node: ast.AST) -> Optional[ast.AST]:
    parent = getattr(node, "parent", None)
    while parent is not None and not isinstance(parent, _SCOPES):
        parent = getattr(parent, "parent", None)
    return parent


def _spelled(site: ast.AST) -> str:
    """A statement's first line as written, for a reader: ``dc_req_spec = locked_spec``."""
    text = ast.unparse(site).splitlines()
    return text[0] if text else ""


def _line_key(said: str) -> tuple[str, int]:
    at = said.split(" ", 1)[0]
    file, _, line = at.rpartition(":")
    return file, int(line) if line.isdigit() else 0
