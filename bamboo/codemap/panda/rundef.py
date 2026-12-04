"""Running a definition of the corpus a reader may run (:class:`~bamboo.codemap.models.Runnable`) with what a run's
row gives the object it runs on: ``taskSpec.cloud_as_vo()`` in ``JobGenerator.doGenerate``'s test is what
``JediTaskSpec.cloud_as_vo`` returns for the task's ``splitRule``.

The map says which definitions may be run (:mod:`bamboo.codemap.panda.runnable`), and the evaluator decides a test
from what is known (:mod:`bamboo.codemap.evaluate`); a test calling such a definition needs it run in between.  This
runs it as Python would on what the reader hands -- the object's fields by their attribute names, typed as the row
holds them -- reading the corpus from the source root as the build does, and says what it read:

- **Only what the map says runnable.**  The definition's record says runnable (no stop); what it calls is runnable
  by the same reading, and is run too.
- **A few statements.**  ``if`` / ``elif`` / ``else``, ``return``, an assignment or an augmented assignment to local
  names, a docstring, ``pass``.  Any other is not run: the value is unknown, and *why* names the statement.  So is a
  test the values handed do not decide.
- **Names.**  A parameter or a local; a module's or a class's constant -- what runnable's rule admits, made of
  literals and constants -- made here from its binding the same way; a module.
- **The object's fields.**  ``self.<attr>`` is the field handed where one is -- ``None`` is a value --, else a constant
  of the class or a base where one binds it and no method stores it on the object, else unknown, *why* naming the
  field.  Every field asked is said (*reads*), by its attribute name.
- **Operators** on known values are Python's; ``and`` / ``or`` / ``not`` and the comparisons are the evaluator's three
  values.
- **Calls.**  A method of a known value: a ``str``'s (:data:`callfacts.TEXT_METHODS`), a builtin container's that
  reads it, a match's or a pattern's (:data:`_METHODS`); a function of :mod:`re` (:data:`_LIBRARY`); a few builtins
  (:data:`_BUILTINS`); a definition of the corpus the call is placed at by the classes the code declares -- each it
  may land at the same value, else unknown.  Anything else, and a call that raises, is unknown.
"""

from __future__ import annotations

import ast
import builtins
import functools
import operator
import re
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Optional, Sequence

from bamboo.codemap import callfacts
from bamboo.codemap.calls import Calls, Target, Types, bind, def_name
from bamboo.codemap.evaluate import NOT_READ, UNKNOWN, Env, ev
from bamboo.codemap.models import (
    CALL_DRAW,
    CALL_HANDED,
    CALL_LOGGER,
    CALL_MACHINE,
    CALL_TIME,
    Runnable,
)
from bamboo.codemap.panda.runnable import last_binding, read_call

#: How many definitions deep a run goes, one calling the next.
DEPTH = 16
#: How many items a comprehension is run over.
ITEMS = 10000
#: The packages a corpus is read from, as the build reads them (:data:`bamboo.codemap.panda.plugin.PACKAGES`).
PACKAGES = ("pandaserver", "pandajedi", "pandacommon")

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

#: The operators a value is computed by, as Python computes them on known values: no ``**``, whose value can be too
#: large to compute.
_OPERATORS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
}
#: The functions of :mod:`re` a run calls, by the name the imports spell (:func:`callfacts.spelled`).
_LIBRARY: dict[str, Callable[..., Any]] = {
    "re.search": re.search,
    "re.match": re.match,
    "re.fullmatch": re.fullmatch,
    "re.findall": re.findall,
    "re.split": re.split,
    "re.sub": re.sub,
    "re.compile": re.compile,
    "re.escape": re.escape,
}
#: The builtins a run calls on known values: what they are handed alone makes their value.
_BUILTINS: dict[str, Callable[..., Any]] = {
    name: getattr(builtins, name)
    for name in (
        "abs", "all", "any", "bool", "dict", "float", "frozenset", "int", "len", "list", "max", "min", "round",
        "set", "sorted", "str", "sum", "tuple",
    )
}  # fmt: skip
#: How an f-string's hole converts its value before it is formatted, by the code Python gives ``!s``, ``!r``, ``!a``.
_CONVERSIONS: dict[int, Callable[[Any], str]] = {115: str, 114: repr, 97: ascii}
#: The methods a run calls on a known value of each type: those that read it and change nothing.
_METHODS: tuple[tuple[type, frozenset[str]], ...] = (
    (str, frozenset(callfacts.TEXT_METHODS)),
    (dict, frozenset({"get", "items", "keys", "values"})),
    (list, frozenset({"index", "count"})),
    (tuple, frozenset({"index", "count"})),
    (re.Match, frozenset({"group", "groups", "groupdict", "start", "end", "span"})),
    (re.Pattern, frozenset({"search", "match", "fullmatch", "findall", "split", "sub"})),
)


class Ran(NamedTuple):
    """What a run of a definition gave: its *value* (:data:`UNKNOWN` where what was handed does not decide it), the
    fields of its object it asked for by their attribute names (*reads*), why each unknown is (*why*), and what a run
    on laid rows took as given (*premises*): a fresh object's field, a laid answer's order, a callee ended at its
    store."""

    value: Any
    reads: tuple[str, ...]
    why: tuple[str, ...]
    premises: tuple[str, ...] = ()


class Corpus:
    """The corpus a run reads, from a source root as the build reads it: its packages' trees, each parsed when first
    asked for, and where the calls between them land."""

    def __init__(self, source_root: Path, packages: Sequence[str] = PACKAGES):
        base = Path(source_root).expanduser().resolve()
        roots = {package: base / package for package in packages if (base / package).is_dir()}
        self.calls = Calls(Types(roots, {}))
        self.types = self.calls.types

    def object(self, owner: str, fields: Mapping[str, Any]) -> Any:
        """An object of the class *owner* (``file::Class``) holding *fields* by their attribute names: an argument a
        reader hands a run -- the task a refiner built from its parameters."""
        found = _class_of(self, owner)
        if found is None:
            raise LookupError(f"no class {owner}")
        return _Object(fields, (found,))


class _Object:
    """The object a run reads the fields of: what the reader handed, by attribute name, and the classes it is.  One
    the run *made* -- built by a class called, or the object a run on laid rows runs on -- takes stores; one *fresh*
    holds, of a field neither handed nor stored, the constant its class's ``__init__`` stores."""

    def __init__(
        self,
        fields: Mapping[str, Any],
        classes: tuple[tuple[str, ast.ClassDef], ...],
        made: bool = False,
        fresh: bool = False,
    ):
        self.fields = dict(fields)
        self.classes = classes
        self.made = made
        self.fresh = fresh
        #: The fields the reader handed: a read of one is said (:attr:`Ran.reads`).
        self.handed = frozenset(self.fields)


class _Logger:
    """A logger a run made (:data:`callfacts.LOGGER_MAKERS`): its methods write a line and give nothing
    (``logger_keeps_nothing``)."""

    def __repr__(self) -> str:
        return "<a logger>"


_LOGGER = _Logger()
#: How a loop's body was left: by ``break``, by ``continue``.
_BREAK = object()
_CONTINUE = object()
#: What a call at a laid select's place gives where it is not the select's ``execute`` or fetch.
_NOT_LAID = object()
#: The methods of a builtin container that change it: run on one the run made only.
_CHANGING_METHODS: dict[type, frozenset[str]] = {
    list: frozenset({"append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse"}),
    dict: frozenset({"setdefault", "update", "pop", "clear"}),
}


class _Module(NamedTuple):
    """A module a name holds, by its dotted name."""

    dotted: str


class _Defined(NamedTuple):
    """A name bound to a definition or a class -- not a value a run reads, only a call of it."""

    name: str


#: A class attribute no constant binds: a field of the object.
_FIELD = _Defined("a field")


class _Run:
    """One run: the corpus, what it asked for, why what is unknown is, and the constants it made.  On laid rows
    (*laid*, with *record*'s :attr:`Runnable.laid` and :attr:`Runnable.built`): the answers it was handed, the
    containers it made, what it took as given, and whether what it changed is still known (*broken*)."""

    def __init__(
        self,
        corpus: Corpus,
        laid: Optional[Callable[[str, str, Any], Any]] = None,
        record: Optional[Runnable] = None,
    ):
        self.corpus = corpus
        self.reads: list[str] = []
        self.why: list[str] = []
        self.constants: dict[tuple, Any] = {}
        self.depth = 0
        self.laid = laid
        held = record.laid if record is not None and laid is not None else []
        self.selects = {one.at: one for one in held}
        self.fetched = {at: one.at for one in held for at in one.fetches}
        self.cuts = {
            (one.by, one.call): int(one.store.rpartition(":")[2])
            for one in (record.built if record is not None and laid is not None else [])
        }
        self.answers: dict[str, Optional[list[tuple[Any, ...]]]] = {}
        self.taken: dict[str, int] = {}
        self.asked: dict[str, int] = {}
        self.premises: list[str] = []
        #: The containers the run made, by id, kept alive while it runs.
        self.containers: dict[int, Any] = {}
        #: How many statements and calls were not run: a call statement ends where one of its own was not.
        self.refused = 0
        self.broken = False

    def unknown(self, why: str) -> Any:
        if why not in self.why:
            self.why.append(why)
        return UNKNOWN

    def refuse(self, why: str) -> Any:
        """A statement or a call not run, or one that raises: unknown -- and, on laid rows, what the run changed is
        no longer known, so its value is not either."""
        self.refused += 1
        if self.laid is not None:
            self.broken = True
        return self.unknown(why)

    def premise(self, text: str) -> None:
        if text not in self.premises:
            self.premises.append(text)

    def keep(self, value: Any) -> Any:
        """*value*, a container the run made: it takes changes."""
        if isinstance(value, (list, dict)):
            self.containers[id(value)] = value
        return value

    def is_made(self, value: Any) -> bool:
        return self.containers.get(id(value)) is value

    def fresh(self, held: _Object, attr: str) -> Any:
        """*attr* of a fresh object: the constant the first ``__init__`` of its classes' MRO storing it at its top
        level stores (``EntityModule.__init__``'s ``self.__t_update_shares = None``), said as a premise."""
        for file, cls in held.classes:
            for base_file, base in self.corpus.types.mro(file, cls) or [(file, cls)]:
                init = next((one for one in base.body if isinstance(one, _FUNCTIONS) and one.name == "__init__"), None)
                if init is None:
                    continue
                stored: Optional[ast.stmt] = None
                for statement in init.body:  # type: ignore[attr-defined]
                    targets = (
                        statement.targets
                        if isinstance(statement, ast.Assign)
                        else [statement.target] if isinstance(statement, ast.AnnAssign) else []
                    )
                    if any(
                        isinstance(one, ast.Attribute) and one.attr == attr and isinstance(one.value, ast.Name)
                        and one.value.id == "self"
                        for one in targets
                    ):
                        stored = statement
                value = getattr(stored, "value", None)
                if stored is None:
                    continue
                where = f"{base_file}:{stored.lineno}"
                if isinstance(value, ast.Constant):
                    held.fields[attr] = value.value
                    self.premise(f"a fresh object: its {attr} is {value.value!r}, as {where} stores it")
                    return value.value
                return self.unknown(f"the field {attr} of a fresh object is not a constant ({where})")
        return self.unknown(f"the field {attr} of a fresh object: no __init__ stores it")

    def laid_premises(self, counts: Sequence[Mapping[str, int]]) -> list[str]:
        """Each laid select asked, with how many times one run asked it (*counts*: one per class the run was run
        for), its rows in the laid order."""
        found = []
        for statement in dict.fromkeys(one for each in counts for one in each):
            said = " or ".join(str(number) for number in sorted({each.get(statement, 0) for each in counts}))
            found.append(
                f"laid: {statement} answered {said} time(s) a run, each in the laid rows' order (no ORDER BY fixes it)"
            )
        return found

    def read(self, attr: str) -> None:
        if attr not in self.reads:
            self.reads.append(attr)

    def constant(self, key: tuple, make: Callable[[], Any]) -> Any:
        """The constant *key* names, made once a run; one reached again while it is made is unknown."""
        if key not in self.constants:
            self.constants[key] = UNKNOWN
            self.constants[key] = make()
        return self.constants[key]

    def made(self, file: str, cls: Optional[ast.ClassDef], bound: ast.expr, before: int) -> Any:
        """The value *bound* -- a class body's (*cls*) or a module's statement *before* binds a name to -- makes."""
        return ev(bound, _Frame(self, file, cls=cls, before=before))

    def module_name(self, file: str, name: str) -> Any:
        """What *name* holds at *file*'s module level: an import's module or constant, its last binding's value."""
        return self.constant(("module", file, name), lambda: _Frame(self, file).global_name(name))

    def class_attribute(self, classes: tuple[tuple[str, ast.ClassDef], ...], attr: str) -> Any:
        """What *attr* of an object of *classes* holds where no field is handed: the constant a class or a base binds,
        a :class:`_Defined` method, or :data:`_FIELD`."""
        types = self.corpus.types
        found: list[Any] = []
        for file, cls in classes:
            value: Any = _FIELD
            for base_file, base in types.mro(file, cls) or [(file, cls)]:
                if _stored_on_object(base, attr):
                    break
                last = last_binding(base.body, attr, None)
                if last is None:
                    continue
                index, bound = last
                if bound is None:
                    value = _Defined(attr)
                else:
                    value = self.constant(
                        ("class", id(base), attr, index), functools.partial(self.made, base_file, base, bound, index)
                    )
                break
            found.append(value)
        if not found or any(one is not found[0] and one != found[0] for one in found):
            return _FIELD
        return found[0]

    def call(self, frame: _Frame, node: ast.Call) -> Any:
        """What *node* gives, as :mod:`this module <bamboo.codemap.panda.rundef>` runs calls."""
        func = node.func
        at = f"{frame.file}:{node.lineno}"
        if self.laid is not None and isinstance(func, ast.Attribute):
            answered = self._laid_call(frame, node, at)
            if answered is not _NOT_LAID:
                return answered
        maker = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if maker in callfacts.LOGGER_MAKERS:
            return _LOGGER  # a logger: it writes lines and keeps nothing, as runnable reads one made
        types = self.corpus.types
        name = callfacts.spelled(types, frame.file, func)
        if name is not None and name.split(".")[0] not in types.roots and callfacts.run_dependent(name, node):
            return self.unknown(f"the clock, a draw or the machine: {name} at {at}")
        if isinstance(func, ast.Attribute):
            receiver = ev(func.value, frame)
            if receiver is _LOGGER:
                return None  # a line written
            if receiver is UNKNOWN:
                return self._unknown_receiver(frame, node, at)
            if isinstance(receiver, _Object) and receiver.made:
                target = self._method(receiver, func.attr)
                if target is None:
                    return self.refuse(f"not run: {ast.unparse(node)} at {at}")
                return self._definitions(frame, node, (target,), False, at)
            if not isinstance(receiver, (_Object, _Module, _Defined)):
                changing = next((names for kind, names in _CHANGING_METHODS.items() if isinstance(receiver, kind)), ())
                if func.attr in changing and self.is_made(receiver):
                    return self._apply(getattr(receiver, func.attr), frame, node, at)
                allowed = next((names for kind, names in _METHODS if isinstance(receiver, kind)), frozenset())
                if func.attr not in allowed:
                    return self.refuse(f"not run: {ast.unparse(node)} at {at}")
                return self._apply(getattr(receiver, func.attr), frame, node, at)
        if name in _LIBRARY:
            return self._apply(_LIBRARY[name], frame, node, at)
        called = func.id if isinstance(func, ast.Name) else ""
        builtin = bool(called) and frame.func is not None and types.is_builtin(frame.file, frame.func, called)
        if builtin and called in _BUILTINS:
            return self._apply(_BUILTINS[called], frame, node, at)
        if builtin and called == "isinstance":
            return self._isinstance(frame, node, at)
        if builtin and called == "setattr":
            return self._setattr(frame, node, at)
        if frame.func is not None:
            try:
                placed = self.corpus.calls.callees(frame.file, frame.func, node, frame.bound)
            except Exception:  # noqa: BLE001 -- a placing that fails runs nothing
                placed = None
            runs = placed is not None and placed.targets and not placed.unplaced
            if placed is not None and runs and not (placed.thread or placed.forwarded):
                if placed.built:
                    return self._build(frame, node, placed.targets, at)
                return self._definitions(frame, node, placed.targets, placed.on_class, at)
        return self.refuse(f"not run: {ast.unparse(node)} at {at}")

    def _laid_call(self, frame: _Frame, node: ast.Call, at: str) -> Any:
        """A laid select's ``execute`` -- the reader's answer asked with the statement and binds the run built --, or
        a fetch of its rows; :data:`_NOT_LAID` for any other call."""
        attr = node.func.attr  # type: ignore[attr-defined]
        select = self.selects.get(at)
        if select is not None and attr in callfacts.CURSOR_RUNS:
            statement = ev(node.args[0], frame) if node.args else UNKNOWN
            binds = ev(node.args[1], frame) if len(node.args) > 1 else None
            self.answers[select.at] = None
            if not isinstance(statement, str) or binds is UNKNOWN:
                return self.refuse(f"not run: the statement or its binds at {at} are not known")
            rows = self.laid(select.statement, statement, binds) if self.laid is not None else None
            if rows is None:
                return self.refuse(f"not laid: {select.statement} with {binds!r}")
            self.answers[select.at] = [tuple(one) for one in rows]
            self.taken[select.at] = 0
            self.asked[select.statement] = self.asked.get(select.statement, 0) + 1
            return None
        execute = self.fetched.get(at)
        if execute is not None and attr in callfacts.FETCHES:
            rows = self.answers.get(execute)
            if rows is None:
                return self.refuse(f"not laid: the rows fetched at {at}")
            index = self.taken.get(execute, 0)
            if attr == "fetchone":
                self.taken[execute] = index + 1
                return rows[index] if index < len(rows) else None
            if attr == "fetchall" and not node.args:
                self.taken[execute] = len(rows)
                return self.keep(list(rows[index:]))
            return self.refuse(f"not run: {attr} at {at}")
        return _NOT_LAID

    def _unknown_receiver(self, frame: _Frame, node: ast.Call, at: str) -> Any:
        """A method of a value not known: unknown, and not run unless what read_call reads of it says it changes
        nothing -- a str's, a container's or a library value's that reads it, a logger's, the clock's."""
        if frame.func is None:
            return self.refuse(f"not run: {ast.unparse(node)} at {at}")
        try:
            made = read_call(self.corpus.calls, frame.file, frame.func, node, frame.bound).made
        except Exception:  # noqa: BLE001 -- a call not read is not run
            made = ""
        if made in (CALL_HANDED, CALL_LOGGER, CALL_TIME, CALL_DRAW, CALL_MACHINE):
            return UNKNOWN
        return self.refuse(f"not run: {ast.unparse(node)} at {at}, on a value not known")

    def _method(self, held: _Object, name: str) -> Optional[Target]:
        """The method *name* of an object the run made, as Python finds it on each of its classes: the one
        definition all find, else None."""
        found: dict[int, Target] = {}
        for file, cls in held.classes:
            for base_file, base in self.corpus.types.mro(file, cls) or [(file, cls)]:
                method = next((one for one in base.body if isinstance(one, _FUNCTIONS) and one.name == name), None)
                if method is not None:
                    found.setdefault(id(method), Target(base_file, method, base, held.classes))
                    break
            else:
                return None
        return next(iter(found.values())) if len(found) == 1 else None

    def _build(self, frame: _Frame, node: ast.Call, targets: tuple[Target, ...], at: str) -> Any:
        """A class of the corpus called: a new object of it the run made, its ``__init__`` run on it."""
        named = (
            self.corpus.types.class_named(frame.file, node.func)
            if isinstance(node.func, (ast.Name, ast.Attribute))
            else None
        )
        if named is None or len(targets) != 1:
            return self.refuse(f"not run: {ast.unparse(node)} at {at}, the class built is not known")
        made = _Object({}, (named,), made=True)
        target = Target(targets[0].file, targets[0].func, targets[0].cls, (named,))
        handed: dict[str, Any] = {}
        arguments = target.func.args  # type: ignore[attr-defined]
        defaults = {id(one) for one in arguments.defaults + arguments.kw_defaults if one}
        for parameter, expression in bind(node, target, False).items():
            if expression is None:
                handed[parameter] = self.unknown(f"not handed: {parameter} of {target.owner} at {at}")
            elif id(expression) in defaults:
                handed[parameter] = ev(expression, _Frame(self, target.file))
            else:
                handed[parameter] = ev(expression, frame)
        me = _receiver_parameter(target, False)
        if me is None:
            return self.refuse(f"not run: {ast.unparse(node)} at {at}, no object to build")
        handed[me] = made
        self.definition(target, handed)
        return made

    def _isinstance(self, frame: _Frame, node: ast.Call, at: str) -> Any:
        """``isinstance`` of a run's value: a builtin type by Python, a class of the corpus by an object's MRO."""
        if len(node.args) != 2 or node.keywords:
            return self.refuse(f"not run: {ast.unparse(node)} at {at}")
        value = ev(node.args[0], frame)
        if value is UNKNOWN:
            return UNKNOWN
        kinds = node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
        types = self.corpus.types
        found = False
        for kind in kinds:
            spelled = kind.id if isinstance(kind, ast.Name) else ""
            builtin = getattr(builtins, spelled, None) if spelled else None
            scope = frame.func
            if isinstance(builtin, type) and scope is not None and types.is_builtin(frame.file, scope, spelled):
                found = found or (
                    not isinstance(value, (_Object, _Module, _Defined, _Logger)) and isinstance(value, builtin)
                )
                continue
            named = types.class_named(frame.file, kind)
            if named is None:
                return self.refuse(f"not run: {ast.unparse(node)} at {at}, the class is not known")
            if isinstance(value, _Object):
                found = found or any(
                    base is named[1]
                    for file, cls in value.classes
                    for _where, base in (types.mro(file, cls) or [(file, cls)])
                )
        return found

    def _setattr(self, frame: _Frame, node: ast.Call, at: str) -> Any:
        """``setattr`` on an object the run made: a store."""
        if len(node.args) != 3 or node.keywords:
            return self.refuse(f"not run: {ast.unparse(node)} at {at}")
        held, name, value = (ev(one, frame) for one in node.args)
        if not (isinstance(held, _Object) and held.made and isinstance(name, str)):
            return self.refuse(f"not run: {ast.unparse(node)} at {at}, on an object the run did not make")
        held.fields[name] = value
        return None

    def _apply(self, function: Callable[..., Any], frame: _Frame, node: ast.Call, at: str) -> Any:
        if any(isinstance(one, ast.Starred) for one in node.args) or any(one.arg is None for one in node.keywords):
            return self.unknown(f"not run: a spread at {at}")
        args = [ev(one, frame) for one in node.args]
        kwargs = {one.arg: ev(one.value, frame) for one in node.keywords if one.arg}
        if any(one is UNKNOWN for one in [*args, *kwargs.values()]):
            return UNKNOWN
        try:
            return function(*args, **kwargs)
        except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
            return self.refuse(f"raises {type(error).__name__} at {at}")

    def _definitions(
        self, frame: _Frame, node: ast.Call, targets: tuple[Target, ...], on_class: bool, at: str
    ) -> Any:
        values = []
        for target in targets:
            handed: dict[str, Any] = {}
            defaults = {id(one) for one in target.func.args.defaults + target.func.args.kw_defaults if one}  # type: ignore[attr-defined]
            for parameter, expression in bind(node, target, on_class).items():
                if expression is None:
                    handed[parameter] = self.unknown(f"not handed: {parameter} of {target.owner} at {at}")
                elif id(expression) in defaults:
                    handed[parameter] = ev(expression, _Frame(self, target.file))
                else:
                    handed[parameter] = ev(expression, frame)
            me = _receiver_parameter(target, on_class)
            if me is not None:
                if not isinstance(node.func, ast.Attribute):
                    return self.refuse(f"not run: {ast.unparse(node)} at {at}")
                handed[me] = ev(node.func.value, frame)
            values.append(self.definition(target, handed, self.cuts.get((_owner(target), at))))
        if any(one is UNKNOWN for one in values) or any(one != values[0] for one in values):
            return UNKNOWN if any(one is UNKNOWN for one in values) else self.unknown(f"the definitions differ at {at}")
        return values[0]

    def definition(self, target: Target, handed: dict[str, Any], until: Optional[int] = None) -> Any:
        """What *target* returns run with *handed* (its parameters' values) -- to the statement at *until*, where a
        :attr:`Runnable.built` field's store ends the call."""
        if self.depth >= DEPTH:
            return self.refuse(f"not run: deeper than {DEPTH} at {target.owner}")
        me = next((one for one in handed.values() if isinstance(one, _Object)), None)
        bound = target.bound or (me.classes if me is not None else ())
        frame = _Frame(self, target.file, target.func, target.cls, dict(handed), bound, until=until)
        self.depth += 1
        try:
            done, value = frame.run(target.func.body)  # type: ignore[attr-defined]
        finally:
            self.depth -= 1
        if until is not None:
            self.premise(
                f"{_owner(target)} run to its store at {target.file}:{until}: nothing after it changes the field"
            )
        if value is _BREAK or value is _CONTINUE:
            return self.refuse(f"not run: a break or a continue outside a loop in {target.owner}")
        return value if done else None


class _Frame(Env):
    """One scope a run reads names in: a function's -- its locals --, a class body's up to a statement, a module's."""

    def __init__(
        self,
        run: _Run,
        file: str,
        func: Optional[ast.AST] = None,
        cls: Optional[ast.ClassDef] = None,
        local: Optional[dict[str, Any]] = None,
        bound: tuple[tuple[str, ast.ClassDef], ...] = (),
        before: Optional[int] = None,
        outer: Optional[_Frame] = None,
        until: Optional[int] = None,
    ):
        super().__init__()
        self.run_ = run
        self.file = file
        self.func = func
        self.cls = cls
        self.local = local if local is not None else {}
        self.bound = bound
        self.before = before
        self.outer = outer
        self.until = until

    # -- statements ------------------------------------------------------------

    def run(self, body: list[ast.stmt]) -> tuple[bool, Any]:
        """``(True, value)`` where *body* returns, ``(False, None)`` where it falls off its end; ``(True, UNKNOWN)``
        where a statement is not run or a test is not decided; ``(True, None)`` at the store *until* names."""
        for node in body:
            ended = self._statement(node, f"{self.file}:{node.lineno}")
            if ended is not None:
                return ended
            if self.until is not None and node.lineno == self.until:
                return True, None
        return False, None

    def _statement(self, node: ast.stmt, at: str) -> Optional[tuple[bool, Any]]:
        """Run *node*: None where it ends and the next runs, else what :meth:`run` gives."""
        if isinstance(node, ast.Pass) or (
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        ):
            return None
        if isinstance(node, ast.Return):
            return True, ev(node.value, self) if node.value is not None else None
        if isinstance(node, ast.Break):
            return True, _BREAK
        if isinstance(node, ast.Continue):
            return True, _CONTINUE
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = ev(node.value, self)
            if all(self._store(target, value) for target in targets):
                return None
        elif isinstance(node, ast.AnnAssign):
            return None  # a name declared, nothing bound
        elif isinstance(node, ast.AugAssign):
            if self._augment(node, at):
                return None
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            refused = self.run_.refused
            self.run_.call(self, node.value)
            if self.run_.refused == refused:
                return None
            return True, UNKNOWN
        elif isinstance(node, ast.If):
            test = ev(node.test, self)
            if test is UNKNOWN:
                self.run_.refuse(f"the test at {at} is not decided")
                return True, UNKNOWN
            done, value = self.run(node.body if test else node.orelse)
            return (done, value) if done else None
        elif isinstance(node, ast.For):
            return self._loop(node, at)
        elif isinstance(node, ast.Assert):
            test = ev(node.test, self)
            if test is not UNKNOWN and test:
                return None
            self.run_.refuse(
                f"the assert at {at} is not decided" if test is UNKNOWN else f"raises AssertionError at {at}"
            )
            return True, UNKNOWN
        self.run_.refuse(f"not run: {type(node).__name__} at {at}")
        return True, UNKNOWN

    def _loop(self, node: ast.For, at: str) -> Optional[tuple[bool, Any]]:
        """A ``for`` over a known list, tuple, str or dict, each item in turn as Python takes them -- a list grown
        while it runs is run to its new end --, ``break``, ``continue`` and ``else``."""
        iterable = ev(node.iter, self)
        if not isinstance(iterable, (list, tuple, str, dict)):
            self.run_.refuse(f"not run: the loop at {at} over {ast.unparse(node.iter)}")
            return True, UNKNOWN
        items = list(iterable) if isinstance(iterable, dict) else iterable
        index = 0
        while index < len(items):
            if index >= ITEMS:
                self.run_.refuse(f"not run: more than {ITEMS} items at {at}")
                return True, UNKNOWN
            item = items[index]
            index += 1
            if not self._store(node.target, item):
                self.run_.refuse(f"not run: the loop's target at {at}")
                return True, UNKNOWN
            done, value = self.run(node.body)
            if done and value is _BREAK:
                return None
            if done and value is not _CONTINUE:
                return done, value
        if node.orelse:
            done, value = self.run(node.orelse)
            if done:
                return done, value
        return None

    def _store(self, target: ast.expr, value: Any) -> bool:
        """Bind or store *value* at *target*: a name, a tuple or list of targets, an attribute of an object the run
        made, an item of a container it made; False for another."""
        if isinstance(target, ast.Name):
            self.local[target.id] = value
            return True
        if isinstance(target, (ast.Tuple, ast.List)):
            if any(isinstance(one, ast.Starred) for one in target.elts):
                return False
            if value is UNKNOWN:
                return all(self._store(one, UNKNOWN) for one in target.elts)
            try:
                parts = list(value)
            except TypeError:
                return False
            if len(parts) != len(target.elts):
                return False
            return all(self._store(one, part) for one, part in zip(target.elts, parts, strict=True))
        if isinstance(target, ast.Attribute):
            held = ev(target.value, self)
            if isinstance(held, _Object) and held.made:
                held.fields[target.attr] = value
                return True
            return False
        if isinstance(target, ast.Subscript) and not isinstance(target.slice, ast.Slice):
            held, key = ev(target.value, self), ev(target.slice, self)
            if key is UNKNOWN or not self.run_.is_made(held):
                return False
            try:
                held[key] = value
            except Exception:  # noqa: BLE001 -- a store that raises is not run
                return False
            return True
        return False

    def _augment(self, node: ast.AugAssign, at: str) -> bool:
        """An augmented store on a local, an attribute of an object the run made, or an item of a container it made;
        ``+=`` on a list it made extends that list, as Python does."""
        target, right = node.target, ev(node.value, self)
        if isinstance(target, ast.Name):
            if target.id not in self.local:
                return False
            left = self.local[target.id]
        elif isinstance(target, ast.Attribute):
            held = ev(target.value, self)
            if not (isinstance(held, _Object) and held.made):
                return False
            left = self._attribute(target)
        elif isinstance(target, ast.Subscript) and not isinstance(target.slice, ast.Slice):
            held, key = ev(target.value, self), ev(target.slice, self)
            if key is UNKNOWN or not self.run_.is_made(held) or key not in held:
                return False
            left = held[key]
        else:
            return False
        if isinstance(left, list) and isinstance(node.op, ast.Add):
            if not self.run_.is_made(left) or not isinstance(right, (list, tuple)):
                return False
            left.extend(right)
            return True
        return self._store(target, self._operate(node.op, left, right, at))

    # -- expressions -----------------------------------------------------------

    def value(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Name):
            return self.name(node.id)
        if isinstance(node, ast.Attribute):
            return self._attribute(node)
        if isinstance(node, ast.Subscript):
            return self._subscript(node)
        if isinstance(node, ast.BinOp):
            return self._operate(node.op, ev(node.left, self), ev(node.right, self), f"{self.file}:{node.lineno}")
        if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
            items = [ev(one, self) for one in node.elts]
            if any(one is UNKNOWN for one in items) or any(isinstance(one, ast.Starred) for one in node.elts):
                return UNKNOWN
            if isinstance(node, ast.List):
                return self.run_.keep(items)
            return tuple(items) if isinstance(node, ast.Tuple) else set(items)
        if isinstance(node, ast.Dict):
            pairs = []
            for key, value in zip(node.keys, node.values, strict=True):
                if key is None:
                    return UNKNOWN  # a ** spread
                pairs.append((ev(key, self), ev(value, self)))
            return UNKNOWN if any(UNKNOWN in pair for pair in pairs) else self.run_.keep(dict(pairs))
        if isinstance(node, ast.JoinedStr):
            return self._formatted(node)
        if isinstance(node, ast.IfExp):
            test = ev(node.test, self)
            return UNKNOWN if test is UNKNOWN else ev(node.body if test else node.orelse, self)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self._comprehension(node)
        if isinstance(node, ast.Call):
            return self.run_.call(self, node)
        return NOT_READ

    def name(self, name: str) -> Any:
        if name in self.local:
            return self.local[name]
        if self.outer is not None:
            return self.outer.name(name)
        if self.func is not None:
            if name in _bound_in(self.func):
                return self.run_.unknown(f"not bound yet: {name} at {self.file}")
            return self.run_.module_name(self.file, name)
        if self.cls is not None:
            last = last_binding(self.cls.body, name, self.before)
            if last is not None:
                index, bound = last
                if bound is None:
                    return _Defined(name)
                return self.run_.constant(
                    ("class", id(self.cls), name, index),
                    functools.partial(self.run_.made, self.file, self.cls, bound, index),
                )
        return self.run_.module_name(self.file, name)

    def global_name(self, name: str) -> Any:
        """What *name* holds at this module's level."""
        types = self.run_.corpus.types
        imported = types.imports(self.file).get(name)
        if imported is not None:
            module, attribute = imported
            if not attribute:
                return _Module(module)
            if types.module_file(f"{module}.{attribute}") is not None:
                return _Module(f"{module}.{attribute}")
            source = types.module_file(module)
            if source is None:
                return _Module(f"{module}.{attribute}")
            return self.run_.module_name(source, attribute)
        tree = types.tree(self.file)
        last = last_binding(getattr(tree, "body", []), name, None) if tree is not None else None
        if last is None:
            return self.run_.unknown(f"not bound: {name} in {self.file}")
        index, bound = last
        if bound is None:
            return _Defined(name)
        return self.run_.made(self.file, None, bound, index)

    def _attribute(self, node: ast.Attribute) -> Any:
        held = ev(node.value, self)
        if held is UNKNOWN:
            return UNKNOWN
        attr = node.attr
        if isinstance(held, _Object):
            if attr in held.fields:
                if attr in held.handed:
                    self.run_.read(attr)
                return held.fields[attr]
            found = self.run_.class_attribute(held.classes, attr)
            if found is _FIELD:
                if held.fresh:
                    return self.run_.fresh(held, attr)
                if held.made:
                    return self.run_.refuse(f"raises AttributeError: {attr} at {self.file}:{node.lineno}, not set")
                self.run_.read(attr)
                return self.run_.unknown(f"the field {attr} is not handed")
            return found
        if isinstance(held, _Module):
            source = self.run_.corpus.types.module_file(held.dotted)
            if source is None:
                return self.run_.unknown(f"not read: {held.dotted}.{attr}")
            if self.run_.corpus.types.module_file(f"{held.dotted}.{attr}") is not None:
                return _Module(f"{held.dotted}.{attr}")
            return self.run_.module_name(source, attr)
        if isinstance(held, _Defined):
            named = self.run_.corpus.types.class_named(self.file, node.value)
            if named is not None:
                found = self.run_.class_attribute((named,), attr)
                return self.run_.unknown(f"not read: {ast.unparse(node)}") if found is _FIELD else found
        return self.run_.unknown(f"not read: {ast.unparse(node)} at {self.file}:{node.lineno}")

    def _subscript(self, node: ast.Subscript) -> Any:
        held = ev(node.value, self)
        part = node.slice
        if isinstance(part, ast.Slice):
            bounds = [ev(one, self) if one is not None else None for one in (part.lower, part.upper, part.step)]
            key: Any = UNKNOWN if UNKNOWN in bounds else slice(*bounds)
        else:
            key = ev(part, self)
        if held is UNKNOWN or key is UNKNOWN:
            return UNKNOWN
        try:
            return held[key]
        except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
            return self.run_.refuse(f"raises {type(error).__name__} at {self.file}:{node.lineno}")

    def _operate(self, op: ast.operator, left: Any, right: Any, at: str) -> Any:
        compute = _OPERATORS.get(type(op))
        if compute is None:
            return self.run_.unknown(f"not run: {type(op).__name__} at {at}")
        if left is UNKNOWN or right is UNKNOWN:
            return UNKNOWN
        try:
            return compute(left, right)
        except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
            return self.run_.refuse(f"raises {type(error).__name__} at {at}")

    def _formatted(self, node: ast.JoinedStr) -> Any:
        parts = []
        for one in node.values:
            if isinstance(one, ast.Constant):
                parts.append(str(one.value))
                continue
            if not isinstance(one, ast.FormattedValue):
                return UNKNOWN
            value = ev(one.value, self)
            spec = self._formatted(one.format_spec) if isinstance(one.format_spec, ast.JoinedStr) else ""
            if value is UNKNOWN or spec is UNKNOWN or isinstance(value, (_Object, _Module, _Defined)):
                return UNKNOWN
            converted = _CONVERSIONS.get(one.conversion)
            try:
                parts.append(format(converted(value) if converted else value, spec))
            except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
                return self.run_.refuse(f"raises {type(error).__name__} at {self.file}:{node.lineno}")
        return "".join(parts)

    def _comprehension(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp) -> Any:
        at = f"{self.file}:{node.lineno}"
        if len(node.generators) != 1 or node.generators[0].is_async:
            return self.run_.unknown(f"not run: a comprehension at {at}")
        generator = node.generators[0]
        iterable = ev(generator.iter, self)
        if iterable is UNKNOWN:
            return UNKNOWN
        try:
            items = list(iterable)
        except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
            return self.run_.refuse(f"raises {type(error).__name__} at {at}")
        if len(items) > ITEMS:
            return self.run_.unknown(f"not run: more than {ITEMS} items at {at}")
        made: list[Any] = []
        for item in items:
            inner = _Frame(self.run_, self.file, self.func, self.cls, {}, self.bound, self.before, outer=self)
            if not _assign(inner.local, generator.target, item):
                return self.run_.unknown(f"not run: a comprehension's target at {at}")
            tests = [ev(one, inner) for one in generator.ifs]
            if any(one is UNKNOWN for one in tests):
                return UNKNOWN
            if not all(tests):
                continue
            if isinstance(node, ast.DictComp):
                pair = (ev(node.key, inner), ev(node.value, inner))
                if UNKNOWN in pair:
                    return UNKNOWN
                made.append(pair)
            else:
                value = ev(node.elt, inner)
                if value is UNKNOWN:
                    return UNKNOWN
                made.append(value)
        if isinstance(node, ast.DictComp):
            return self.run_.keep(dict(made))
        return set(made) if isinstance(node, ast.SetComp) else self.run_.keep(made)


def _assign(local: dict[str, Any], target: ast.expr, value: Any) -> bool:
    """Bind *target* -- a name, or a tuple or list of names -- to *value* in *local*; False for another target."""
    if isinstance(target, ast.Name):
        local[target.id] = value
        return True
    if isinstance(target, (ast.Tuple, ast.List)) and all(isinstance(one, ast.Name) for one in target.elts):
        if value is UNKNOWN:
            for one in target.elts:
                local[one.id] = UNKNOWN  # type: ignore[attr-defined]
            return True
        try:
            parts = list(value)
        except TypeError:
            return False
        if len(parts) != len(target.elts):
            return False
        for one, part in zip(target.elts, parts, strict=True):
            local[one.id] = part  # type: ignore[attr-defined]
        return True
    return False


def _bound_in(func: ast.AST) -> set[str]:
    """The names *func* binds in its own body: its locals."""
    found: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            found.add(node.id)
    return found


def _stored_on_object(cls: ast.ClassDef, attr: str) -> bool:
    """Whether a method of *cls* stores *attr* on the object (``self.attr = ...``): a field, not a constant -- as
    runnable reads a class's constant."""
    for node in ast.walk(cls):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            inner: ast.AST = node
            while isinstance(inner, ast.Subscript):
                inner = inner.value
            if (
                isinstance(inner, ast.Attribute)
                and inner.attr == attr
                and isinstance(inner.value, ast.Name)
                and inner.value.id in ("self", "cls", cls.name)
            ):
                return True
    return False


def _receiver_parameter(target: Target, on_class: bool) -> Optional[str]:
    """The parameter a method reached through an instance takes its object in; None for a function, a static method,
    and one read off its class (:func:`bind` binds that one)."""
    func = target.func
    if target.cls is None or on_class or not isinstance(func, _FUNCTIONS):
        return None
    if any(isinstance(one, ast.Name) and one.id in ("staticmethod", "classmethod") for one in func.decorator_list):
        return None
    positional = [*func.args.posonlyargs, *func.args.args]
    return positional[0].arg if positional else None


def run_definition(
    corpus: Corpus,
    runnable: Runnable,
    fields: Mapping[str, Any],
    args: Sequence[Any] = (),
    kwargs: Optional[Mapping[str, Any]] = None,
    laid: Optional[Callable[[str, str, Any], Any]] = None,
) -> Ran:
    """Run *runnable*'s definition on an object holding *fields* -- its attribute names to the values a run's row
    gives them -- with *args* and *kwargs* for its other parameters: what it returns, what it read, and why what is
    unknown is.

    **On laid rows** (*laid*: the reader's answer to ``laid(statement, sql, binds)``, the rows of the read site
    *statement* the run built *sql* and *binds* for, each a sequence in the select list's order, or None --
    :func:`bamboo.codemap.panda.laid.from_table` answers one from a table laid whole), a definition the map says is
    not runnable is run too: its :attr:`Runnable.laid` selects asked of the reader, its :attr:`Runnable.built`
    fields' callees run to their stores, on a fresh object of its class holding *fields*.  It changes what it made
    and that object only; a statement or a call not run, or one that raises, leaves its value unknown.  What it took
    as given is said (:attr:`Ran.premises`)."""
    run = _Run(corpus, laid, runnable)
    if not runnable.runnable and laid is None:
        return Ran(UNKNOWN, (), (f"not runnable: {runnable.owner}",))
    file = runnable.owner.partition("::")[0]
    tree = corpus.types.tree(file)
    func = next(
        (node for node in ast.walk(tree) if isinstance(node, _FUNCTIONS) and node.lineno == runnable.line), None
    ) if tree is not None else None
    if func is None:
        return Ran(UNKNOWN, (), (f"not found: {runnable.owner} at {runnable.line}",))
    cls = next((node for node in _ancestors(func) if isinstance(node, ast.ClassDef)), None)
    classes = [one for one in (_class_of(corpus, owner) for owner in runnable.bound) if one is not None]
    if not classes and cls is not None:
        classes = [(file, cls)]
    values = []
    asked: list[dict[str, int]] = []
    options: list[Optional[tuple[str, ast.ClassDef]]] = [*classes] or [None]
    for bound in options:
        run.asked = {}
        target = Target(file, func, cls, (bound,) if bound is not None else ())
        handed: dict[str, Any] = {}
        positional = [*func.args.posonlyargs, *func.args.args]
        me = _receiver_parameter(target, False)
        if me is not None:
            handed[me] = _Object(fields, target.bound, made=laid is not None, fresh=laid is not None)
            positional = positional[1:]
        given = list(args)
        defaults = dict(zip([one.arg for one in positional][len(positional) - len(func.args.defaults):], func.args.defaults, strict=True))
        for parameter in positional:
            if given:
                handed[parameter.arg] = given.pop(0)
            elif kwargs and parameter.arg in kwargs:
                handed[parameter.arg] = kwargs[parameter.arg]
            elif parameter.arg in defaults:
                handed[parameter.arg] = ev(defaults[parameter.arg], _Frame(run, file))
            else:
                handed[parameter.arg] = run.unknown(f"not handed: {parameter.arg}")
        values.append(run.definition(target, handed))
        asked.append(run.asked)
    if run.broken or any(one is UNKNOWN for one in values):
        value = UNKNOWN
    elif any(one != values[0] for one in values):
        value = run.unknown("the classes' definitions differ")
    else:
        value = values[0]
    return Ran(value, tuple(run.reads), tuple(run.why), (*run.premises, *run.laid_premises(asked)))


def _owner(target: Target) -> str:
    """*target* as a :class:`Runnable` names a definition (``file::name``)."""
    return f"{target.file}::{def_name(target.func) or '<lambda>'}"


def _ancestors(node: ast.AST) -> list[ast.AST]:
    found = []
    current = getattr(node, "parent", None)
    while current is not None:
        found.append(current)
        current = getattr(current, "parent", None)
    return found


def _class_of(corpus: Corpus, owner: str) -> Optional[tuple[str, ast.ClassDef]]:
    """The class *owner* (``file::Class``) names."""
    file, _, name = owner.partition("::")
    tree = corpus.types.tree(file)
    if tree is None:
        return None
    found = next((node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == name), None)
    return (file, found) if found is not None else None
