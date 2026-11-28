"""The plugins JEDI's factories hand out, and the processes its master starts, as an instance's record configures them.

``WatchDog.__init__`` hands ``FactoryBase.__init__`` the string ``jedi_config.watchdog.modConfig``, and
``FactoryBase.initializeMods`` loads one plugin per vo, label and sub type the string names.  Which plugin a call
of ``getImpl`` returns is in that string alone: the code declares the family (``FactoryBase[WatchDogBase]``), and
every subclass of the base is a candidate until a deployment's configuration is read.  ``JediMaster.start`` reads
``jedi_config.<section>.procConfig`` the same way to start its processes, each handed the fields of one item.

Both strings are the instance's.  The section objects are made at import time from ``panda_jedi.cfg``, so the
values come from the instance record (:func:`~bamboo.codemap.calls.read_recorded`), under the module names the
code reads them by -- ``{"file": "pandajedi/jediconfig/jedi_config.py", "name": "watchdog", "value":
{"modConfig": ..., "procConfig": ...}}``.  Without a record nothing is read.

What the code says is read from the code: which classes hand which recorded string to the factory base
(:meth:`~bamboo.codemap.calls.Calls.callers` of its ``__init__``), which module a process loop launches and the
names it binds each field to.  The two formats are the parsers':
``FactoryBase.initializeMods`` splits items at ``,`` and fields at ``:``, lists at ``|``; ``JediMaster.convParams``
splits fields at ``:`` (the loop itself names the item separator).
"""

from __future__ import annotations

import ast
from typing import Callable, Optional

from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import Calls, CallSite, Target
from bamboo.codemap.models import (
    PluginChoice,
    PluginFactory,
    ProcessField,
    ProcessItem,
    SourceModule,
)

#: The factory base: its ``__init__`` takes the string as :data:`MOD_CONFIG`, and ``initializeMods`` loads it --
#: ``<vos>:<labels>:<module>:<class>[:<sub types>]`` items joined by ``,``, each list ``|``-separated.
FACTORY = ("pandajedi/jedicore/FactoryBase.py", "FactoryBase")
#: The parameter of its ``__init__`` taking the string, and the recorded attribute it is read off.  Which factory
#: a call of its ``getImpl`` is made on is not listed here: ``TaskBrokerThread`` declares its ``implFactory``
#: ``FactoryBase[TaskBrokerBase]``, and read by its class every factory would claim the call.
MOD_CONFIG = "modConfig"
#: The recorded attribute a master's loop reads its processes from.
PROC_CONFIG = "procConfig"
#: The separator ``JediMaster.convParams`` splits an item's fields at.
FIELD_SEPARATOR = ":"
#: The sub type an item naming none is loaded under, and the key a lookup falls back to.
ANY = "any"
#: The fields of an item :func:`_choices` reads into a :class:`PluginChoice`, by index: ``initializeMods`` loops
#: over ``items[0].split("|")`` for the vo and ``items[1].split("|")`` for the label.
CHOICE_FIELDS = {0: "vo", 1: "label"}


def recorded_string(calls: Calls, file: str, expression: Optional[ast.expr], attribute: str) -> Optional[tuple[str, str]]:
    """``(<file>::<name>, string)`` where *expression*, in *file*, is ``<module>.<name>.<attribute>`` and the
    instance's record holds *attribute* of that module's *name* as a string; ``None`` otherwise."""
    if not (
        isinstance(expression, ast.Attribute)
        and expression.attr == attribute
        and isinstance(expression.value, ast.Attribute)
    ):
        return None
    section = expression.value
    module = calls.types.module_named(file, section.value)
    if module is None:
        return None
    held = calls.types.recorded.get((module, section.attr))
    if not isinstance(held, dict) or not isinstance(held.get(attribute), str):
        return None
    return f"{module}::{section.attr}", held[attribute]


def plugin_factories(calls: Calls) -> tuple[list[PluginFactory], list[PluginChoice]]:
    """The factories handed a recorded string, and the plugins each string names (:class:`PluginFactory`,
    :class:`PluginChoice`); both empty where the corpus has no :data:`FACTORY` or the record holds no string."""
    init = _method(calls, "__init__")
    if init is None:
        return [], []
    sites: dict[tuple[str, str], set[str]] = {}
    strings: dict[str, str] = {}
    for site in calls.callers(init):
        found = recorded_string(calls, site.file, calls.handed(site, init).get(MOD_CONFIG), MOD_CONFIG)
        if found is None:
            continue
        config, string = found
        strings[config] = string
        sites.setdefault((_factory(site), config), set()).add(f"{site.file}:{site.call.lineno}")
    factories = [
        PluginFactory(factory=factory, config=config, sites=sorted(held, key=_by_line))
        for (factory, config), held in sorted(sites.items())
    ]
    choices = [choice for config, string in sorted(strings.items()) for choice in _choices(calls, config, string)]
    return factories, choices


def stamps(calls: Calls) -> dict[str, str]:
    """``{attribute: PluginChoice field}`` for each attribute :data:`FACTORY`'s ``initializeMods`` sets on a plugin it
    makes to a field of the item that names it.

    ``impl = cls(*args)`` and then ``_stamp(impl, vo, sourceLabel)``, whose ``setattr(impl, "vo", vo)`` and
    ``setattr(impl, "prodSourceLabel", sourceLabel)`` set the two attributes to the loops' values over
    ``items[0].split("|")`` and ``items[1].split("|")``: ``{"vo": "vo", "prodSourceLabel": "label"}``.  Read off
    the code: a call in ``initializeMods`` handed, first, a name bound there to a call, and landing at a function
    whose ``setattr(<its first parameter>, "<name>", <one of its parameters>)`` sets *name* to what the call hands
    that parameter -- a loop variable over one field (:data:`CHOICE_FIELDS`), bound nowhere else.  ``getImpl``
    hands out these objects; ``instantiateImpl`` stamps a new one with the asked vo and label instead, which is
    the item's own where it names one (:func:`stamped_reader` reads an ``any`` item's as not known).
    """
    loads = _method(calls, "initializeMods")
    if loads is None:
        return {}
    file, func = loads.file, loads.func
    fields = _loop_fields(func)
    made = {
        node.targets[0].id
        for node in walk(func)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Call)
    }
    found: dict[str, str] = {}
    for node in walk(func):
        if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Name)):
            continue
        if node.args[0].id not in made:
            continue
        site = CallSite(file, func, node)
        for target in calls.callees(file, func, node).targets:
            handed = calls.handed(site, target)
            for attribute, parameter in _setters(target.func):
                argument = handed.get(parameter)
                if isinstance(argument, ast.Name) and fields.get(argument.id) in CHOICE_FIELDS:
                    found[attribute] = CHOICE_FIELDS[fields[argument.id]]
    return found


def stamped_reader(
    calls: Calls, choices: list[PluginChoice]
) -> Optional[Callable[[str, ast.AST, ast.Attribute], Optional[list[str]]]]:
    """What ``self.<attribute>`` holds in a method, for an attribute the factory stamps (:func:`stamps`): read as
    :func:`~bamboo.codemap.values.handed` reads a value an expression can take.  ``None`` where nothing is stamped.

    In a method of class C, ``self`` is an object of C or of a subclass (:meth:`Calls.objects_of`).  Where every
    such object is one a factory made, the attribute holds the item's field of one of the rows naming its class
    (:class:`PluginChoice`): ``AtlasProdWatchDog``'s ``self.prodSourceLabel`` is ``managed`` or ``test``, and
    ``TypicalWatchDogBase``'s is one of its two plugins' three.  A class no row names and nothing builds has no
    object, so it adds nothing.  The reader returns no values (``None``) where:

    * no class among them is named by a row -- the attribute is the class's own (``JumboWatchDog``, built with
      its ``vo``);
    * a row's field is ``any`` or empty: ``getImpl`` hands out an object stamped ``any``, while ``instantiateImpl``
      stamps the vo or label it was asked, and which factory a call is made on is not read (:data:`MOD_CONFIG`);
    * one of the classes is built by a call outside the factory base (:meth:`Calls.constructions`), or its
      constructions cannot be listed: that object is not stamped;
    * a method other than ``__init__`` of a class in one of their method resolution orders sets the attribute on
      ``self``: it may run after the stamp.  ``__init__`` runs before it (``cls(*args)``, then the stamp).

    A write to the attribute through another name than ``self`` is not looked for.
    """
    stamped = stamps(calls)
    if not stamped or not choices:
        return None
    rows: dict[str, list[PluginChoice]] = {}
    for choice in choices:
        rows.setdefault(choice.plugin, []).append(choice)
    held: dict[tuple[str, int, str], Optional[list[str]]] = {}

    def read(file: str, func: ast.AST, node: ast.Attribute) -> Optional[list[str]]:
        if node.attr not in stamped or not isinstance(node.value, ast.Name) or node.value.id != _self_name(func):
            return None
        owned = calls.types.method_class(file, func)
        if owned is None:
            return None
        key = (owned[0], owned[1].lineno, node.attr)
        if key not in held:
            held[key] = _stamped(calls, owned, node.attr, stamped[node.attr], rows)
        return held[key]

    return read


def _stamped(
    calls: Calls,
    owned: tuple[str, ast.ClassDef],
    attribute: str,
    field: str,
    rows: dict[str, list[PluginChoice]],
) -> Optional[list[str]]:
    """:func:`stamped_reader`'s values for *attribute* in a method of *owned*."""
    classes = calls.objects_of(owned)
    values: set[str] = set()
    named = False
    for where, cls in classes:
        for row in rows.get(f"{where}::{cls.name}", ()):
            named = True
            value = getattr(row, field)
            if value in ("", ANY):
                return None
            values.add(value)
    if not named:
        return None
    for one in classes:
        built = calls.constructions(one)
        if built is None or any(site.file != FACTORY[0] for site in built):
            return None
        if any(_sets_after_made(holder, attribute) for _where, holder in calls.types.mro(*one)):
            return None
    return sorted(values)


def _loop_fields(func: ast.AST) -> dict[str, int]:
    """``{v: i}`` for each loop ``for v in <x>`` in *func* where ``<x> = <items>[i].split(...)``, and *v* is bound by
    that loop alone."""
    split: dict[str, int] = {}
    bound: dict[str, int] = {}
    for node in walk(func):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound[node.id] = bound.get(node.id, 0) + 1
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            continue
        value = node.value
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "split"
            and isinstance(value.func.value, ast.Subscript)
            and isinstance(value.func.value.slice, ast.Constant)
            and isinstance(value.func.value.slice.value, int)
        ):
            split[node.targets[0].id] = value.func.value.slice.value
    return {
        node.target.id: split[node.iter.id]
        for node in walk(func)
        if isinstance(node, ast.For)
        and isinstance(node.target, ast.Name)
        and isinstance(node.iter, ast.Name)
        and node.iter.id in split
        and bound.get(node.target.id) == 1
    }


def _setters(func: ast.AST) -> list[tuple[str, str]]:
    """``(attribute, parameter)`` for each ``setattr(<first parameter>, "<attribute>", <parameter>)`` *func* makes."""
    arguments = getattr(func, "args", None)
    if arguments is None:
        return []
    names = [one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)]
    if not names:
        return []
    found: list[tuple[str, str]] = []
    for node in walk(func):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "setattr"
            and len(node.args) == 3
            and not node.keywords
        ):
            continue
        receiver, name, value = node.args
        if (
            isinstance(receiver, ast.Name)
            and receiver.id == names[0]
            and isinstance(name, ast.Constant)
            and isinstance(name.value, str)
            and isinstance(value, ast.Name)
            and value.id in names[1:]
        ):
            found.append((name.value, value.id))
    return found


def _self_name(func: ast.AST) -> Optional[str]:
    """The first parameter of *func*, the object a method runs on."""
    arguments = getattr(func, "args", None)
    every = [*arguments.posonlyargs, *arguments.args] if arguments is not None else []
    return every[0].arg if every else None


def _sets_after_made(cls: ast.ClassDef, attribute: str) -> bool:
    """Whether a method of *cls* other than ``__init__`` sets *attribute* on its object."""
    for item in cls.body:
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or item.name == "__init__":
            continue
        own = _self_name(item)
        for node in walk(item):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "setattr"
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == own
                and not (isinstance(node.args[1], ast.Constant) and node.args[1].value != attribute)
            ):
                return True
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            if any(
                isinstance(one, ast.Attribute)
                and one.attr == attribute
                and isinstance(one.value, ast.Name)
                and one.value.id == own
                for target in targets
                for one in walk(target)
            ):
                return True
    return False


def process_items(calls: Calls, modules: list[SourceModule]) -> list[ProcessItem]:
    """One row per item of each recorded :data:`PROC_CONFIG` a loop ``for <v> in <module>.<name>.procConfig.split(<sep>)``
    walks, per loop (:class:`ProcessItem`): the fields named by the loop's ``<name> = <items>[i]`` (or one call of
    it), where ``<items>`` is bound to a call handed ``<v>``."""
    found: list[ProcessItem] = []
    for module in modules:
        for loop in walk(module.tree):
            walked = _process_loop(calls, module.rel_path, loop)
            if walked is None or not isinstance(loop, ast.For) or not isinstance(loop.target, ast.Name):
                continue
            config, string, separator = walked
            names = _field_names(loop, loop.target.id)
            launches = _launched(calls, loop)
            for index, item in enumerate(string.split(separator)):
                found.append(
                    ProcessItem(
                        config=config,
                        item=index,
                        loop=f"{module.rel_path}:{loop.lineno}",
                        launches=launches,
                        fields=[
                            ProcessField(index=position, name=names.get(position, ""), text=text)
                            for position, text in enumerate(item.split(FIELD_SEPARATOR))
                        ],
                    )
                )
    return sorted(found, key=lambda one: (one.config, one.loop, one.item))


def process_fields(calls: Calls, file: str, tree: ast.AST) -> dict[int, tuple[str, str, int]]:
    """``{id(subscript): (config, loop, index)}`` for each ``items[i]`` of *file* that is a field of the items of a
    recorded :data:`PROC_CONFIG` list a loop walks -- ``cloud = items[3]`` in ``JediMaster.start``'s ``for itemStr in
    jedi_config.jobgen.procConfig.split(";")``, ``items`` bound to a call handed ``itemStr`` -- where
    :func:`process_items` reads a field's name (:func:`_field_statements`), every such statement: *config* the list's
    ``<file>::<name>`` (:attr:`ProcessItem.config`), *loop* the loop's ``file:line``, *index* the field's.  The
    subscript, not its statement: ``subStr = items[3] if len(items) > 3 else None`` is the field or ``None``.  The
    values are the record's, in :func:`process_items`' rows; none is read here."""
    found: dict[int, tuple[str, str, int]] = {}
    for loop in walk(tree):
        walked = _process_loop(calls, file, loop)
        if walked is None or not isinstance(loop, ast.For) or not isinstance(loop.target, ast.Name):
            continue
        for _statement, subscript, index in _field_statements(loop, loop.target.id):
            found[id(subscript)] = (walked[0], f"{file}:{loop.lineno}", index)
    return found


def _process_loop(calls: Calls, file: str, loop: ast.AST) -> Optional[tuple[str, str, str]]:
    """``(config, string, separator)`` where *loop* is ``for <v> in <module>.<name>.procConfig.split(<separator>)``
    and the record holds the string (:func:`recorded_string`)."""
    if not isinstance(loop, ast.For) or not isinstance(loop.target, ast.Name):
        return None
    split = loop.iter
    if not (
        isinstance(split, ast.Call)
        and isinstance(split.func, ast.Attribute)
        and split.func.attr == "split"
        and len(split.args) == 1
        and isinstance(split.args[0], ast.Constant)
        and isinstance(split.args[0].value, str)
    ):
        return None
    held = recorded_string(calls, file, split.func.value, PROC_CONFIG)
    if held is None:
        return None
    return held[0], held[1], split.args[0].value


def _method(calls: Calls, name: str) -> Optional[Target]:
    """:data:`FACTORY`'s own method *name*, as a :class:`Target`."""
    file, class_name = FACTORY
    cls = calls.types.class_def(file, class_name)
    if cls is None:
        return None
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return Target(file, node, cls)
    return None


def _factory(site: CallSite) -> str:
    """The class the factory object is at a call handing the base's ``__init__`` its string: the class whose method
    calls ``<base>.__init__`` / ``super().__init__`` on its object, else the base, built there."""
    called = site.call.func
    if isinstance(called, ast.Attribute) and called.attr == "__init__":
        owner = _enclosing_class(site.func)
        if owner is not None:
            return f"{site.file}::{owner.name}"
    return "::".join(FACTORY)


def _choices(calls: Calls, config: str, string: str) -> list[PluginChoice]:
    """``FactoryBase.initializeMods``'s parse of *string*: an item of fewer than four fields is skipped, as it logs
    ``wrong config definition`` and goes on."""
    found: list[PluginChoice] = []
    for item in string.split(","):
        fields = item.strip().split(":")
        if len(fields) < 4:
            continue
        plugin = _class_named(calls, fields[2], fields[3])
        sub_types = fields[4].split("|") if len(fields) > 4 else [ANY]
        for vo in fields[0].split("|"):
            for label in fields[1].split("|"):
                for sub_type in sub_types:
                    found.append(PluginChoice(config=config, vo=vo, label=label, sub_type=sub_type, plugin=plugin))
    return found


def _class_named(calls: Calls, module: str, name: str) -> str:
    """``<file>::<name>`` where the corpus defines *name* in *module*, else ``<module>.<name>``."""
    file = calls.types.module_file(module)
    if file is not None and calls.types.class_def(file, name) is not None:
        return f"{file}::{name}"
    return f"{module}.{name}"


def _field_names(loop: ast.For, variable: str) -> dict[int, str]:
    """``{i: name}`` for the loop's ``name = items[i]`` (or ``items[i] if ... else ...``, or a call handed
    ``items[i]`` alone -- ``vos = parse_init_params(items[0])``), first by line, where ``items`` is bound to a call
    handed *variable* (:func:`_field_statements`)."""
    names: dict[int, str] = {}
    for statement, _subscript, index in _field_statements(loop, variable):
        names.setdefault(index, statement.targets[0].id)  # type: ignore[attr-defined]
    return names


def _field_statements(loop: ast.For, variable: str) -> list[tuple[ast.Assign, ast.Subscript, int]]:
    """Each statement of the loop binding a name to ``items[i]`` (or ``items[i] if ... else ...``, or a call handed
    ``items[i]`` alone), with the subscript and *i*, by line, where ``items`` is bound to a call handed *variable*."""
    statements = sorted(
        (node for node in walk(loop) if isinstance(node, ast.Assign) and len(node.targets) == 1),
        key=lambda node: (node.lineno, node.col_offset),
    )
    items = {
        node.targets[0].id
        for node in statements
        if isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Call)
        and any(isinstance(one, ast.Name) and one.id == variable for one in node.value.args)
    }
    found: list[tuple[ast.Assign, ast.Subscript, int]] = []
    for node in statements:
        if not isinstance(node.targets[0], ast.Name):
            continue
        value = node.value.body if isinstance(node.value, ast.IfExp) else node.value
        if isinstance(value, ast.Call) and len(value.args) == 1 and not value.keywords:
            value = value.args[0]
        if (
            isinstance(value, ast.Subscript)
            and isinstance(value.value, ast.Name)
            and value.value.id in items
            and isinstance(value.slice, ast.Constant)
            and isinstance(value.slice.value, int)
        ):
            found.append((node, value, value.slice.value))
    return found


def _launched(calls: Calls, loop: ast.For) -> str:
    """The first string in the loop, by line, naming a module of the corpus: what it hands the launcher."""
    strings = sorted(
        (node.lineno, node.col_offset, node.value)
        for node in walk(loop)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )
    return next((text for _line, _column, text in strings if calls.types.module_file(text) is not None), "")


def _enclosing_class(node: ast.AST) -> Optional[ast.ClassDef]:
    """The class whose body holds *node*'s function, directly."""
    parent = getattr(node, "parent", None)
    return parent if isinstance(parent, ast.ClassDef) else None


def _by_line(place: str) -> tuple[str, int]:
    file, _, line = place.rpartition(":")
    return file, int(line)
