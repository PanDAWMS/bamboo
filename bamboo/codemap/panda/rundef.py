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
from bamboo.codemap.calls import Calls, Target, Types, bind
from bamboo.codemap.evaluate import NOT_READ, UNKNOWN, Env, ev
from bamboo.codemap.models import Runnable
from bamboo.codemap.panda.runnable import last_binding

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
    fields of its object it asked for by their attribute names (*reads*), and why each unknown is (*why*)."""

    value: Any
    reads: tuple[str, ...]
    why: tuple[str, ...]


class Corpus:
    """The corpus a run reads, from a source root as the build reads it: its packages' trees, each parsed when first
    asked for, and where the calls between them land."""

    def __init__(self, source_root: Path, packages: Sequence[str] = PACKAGES):
        base = Path(source_root).expanduser().resolve()
        roots = {package: base / package for package in packages if (base / package).is_dir()}
        self.calls = Calls(Types(roots, {}))
        self.types = self.calls.types


class _Object:
    """The object a run reads the fields of: what the reader handed, by attribute name, and the classes it is."""

    def __init__(self, fields: Mapping[str, Any], classes: tuple[tuple[str, ast.ClassDef], ...]):
        self.fields = dict(fields)
        self.classes = classes


class _Module(NamedTuple):
    """A module a name holds, by its dotted name."""

    dotted: str


class _Defined(NamedTuple):
    """A name bound to a definition or a class -- not a value a run reads, only a call of it."""

    name: str


#: A class attribute no constant binds: a field of the object.
_FIELD = _Defined("a field")


class _Run:
    """One run: the corpus, what it asked for, why what is unknown is, and the constants it made."""

    def __init__(self, corpus: Corpus):
        self.corpus = corpus
        self.reads: list[str] = []
        self.why: list[str] = []
        self.constants: dict[tuple, Any] = {}
        self.depth = 0

    def unknown(self, why: str) -> Any:
        if why not in self.why:
            self.why.append(why)
        return UNKNOWN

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
        if isinstance(func, ast.Attribute):
            receiver = ev(func.value, frame)
            if receiver is UNKNOWN:
                return UNKNOWN
            if not isinstance(receiver, (_Object, _Module, _Defined)):
                allowed = next((names for kind, names in _METHODS if isinstance(receiver, kind)), frozenset())
                if func.attr not in allowed:
                    return self.unknown(f"not run: {ast.unparse(node)} at {at}")
                return self._apply(getattr(receiver, func.attr), frame, node, at)
        name = callfacts.spelled(self.corpus.types, frame.file, func)
        if name in _LIBRARY:
            return self._apply(_LIBRARY[name], frame, node, at)
        if (
            isinstance(func, ast.Name)
            and func.id in _BUILTINS
            and frame.func is not None
            and self.corpus.types.is_builtin(frame.file, frame.func, func.id)
        ):
            return self._apply(_BUILTINS[func.id], frame, node, at)
        if frame.func is not None:
            try:
                placed = self.corpus.calls.callees(frame.file, frame.func, node, frame.bound)
            except Exception:  # noqa: BLE001 -- a placing that fails runs nothing
                placed = None
            if (
                placed is not None
                and placed.targets
                and not placed.unplaced
                and not (placed.thread or placed.forwarded or placed.built)
            ):
                return self._definitions(frame, node, placed.targets, placed.on_class, at)
        return self.unknown(f"not run: {ast.unparse(node)} at {at}")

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
            return self.unknown(f"raises {type(error).__name__} at {at}")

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
                    return self.unknown(f"not run: {ast.unparse(node)} at {at}")
                handed[me] = ev(node.func.value, frame)
            values.append(self.definition(target, handed))
        if any(one is UNKNOWN for one in values) or any(one != values[0] for one in values):
            return UNKNOWN if any(one is UNKNOWN for one in values) else self.unknown(f"the definitions differ at {at}")
        return values[0]

    def definition(self, target: Target, handed: dict[str, Any]) -> Any:
        """What *target* returns run with *handed* (its parameters' values)."""
        if self.depth >= DEPTH:
            return self.unknown(f"not run: deeper than {DEPTH} at {target.owner}")
        me = next((one for one in handed.values() if isinstance(one, _Object)), None)
        bound = target.bound or (me.classes if me is not None else ())
        frame = _Frame(self, target.file, target.func, target.cls, dict(handed), bound)
        self.depth += 1
        try:
            done, value = frame.run(target.func.body)  # type: ignore[attr-defined]
        finally:
            self.depth -= 1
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

    # -- statements ------------------------------------------------------------

    def run(self, body: list[ast.stmt]) -> tuple[bool, Any]:
        """``(True, value)`` where *body* returns, ``(False, None)`` where it falls off its end; ``(True, UNKNOWN)``
        where a statement is not run or a test is not decided."""
        for node in body:
            at = f"{self.file}:{node.lineno}"
            if isinstance(node, ast.Pass) or (
                isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            ):
                continue
            if isinstance(node, ast.Return):
                return True, ev(node.value, self) if node.value is not None else None
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                value = ev(node.value, self)
                if all(_assign(self.local, target, value) for target in targets):
                    continue
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                if node.target.id in self.local:
                    self.local[node.target.id] = self._operate(node.op, self.local[node.target.id], ev(node.value, self), at)
                    continue
            elif isinstance(node, ast.If):
                test = ev(node.test, self)
                if test is UNKNOWN:
                    self.run_.unknown(f"the test at {at} is not decided")
                    return True, UNKNOWN
                done, value = self.run(node.body if test else node.orelse)
                if done:
                    return done, value
                continue
            self.run_.unknown(f"not run: {type(node).__name__} at {at}")
            return True, UNKNOWN
        return False, None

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
        if isinstance(node, (ast.Tuple, ast.Set)):
            items = [ev(one, self) for one in node.elts]
            if any(one is UNKNOWN for one in items) or any(isinstance(one, ast.Starred) for one in node.elts):
                return UNKNOWN
            return tuple(items) if isinstance(node, ast.Tuple) else set(items)
        if isinstance(node, ast.Dict):
            pairs = []
            for key, value in zip(node.keys, node.values, strict=True):
                if key is None:
                    return UNKNOWN  # a ** spread
                pairs.append((ev(key, self), ev(value, self)))
            return UNKNOWN if any(UNKNOWN in pair for pair in pairs) else dict(pairs)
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
                self.run_.read(attr)
                return held.fields[attr]
            found = self.run_.class_attribute(held.classes, attr)
            if found is _FIELD:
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
            return self.run_.unknown(f"raises {type(error).__name__} at {self.file}:{node.lineno}")

    def _operate(self, op: ast.operator, left: Any, right: Any, at: str) -> Any:
        compute = _OPERATORS.get(type(op))
        if compute is None:
            return self.run_.unknown(f"not run: {type(op).__name__} at {at}")
        if left is UNKNOWN or right is UNKNOWN:
            return UNKNOWN
        try:
            return compute(left, right)
        except Exception as error:  # noqa: BLE001 -- what it raises, the value goes no further
            return self.run_.unknown(f"raises {type(error).__name__} at {at}")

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
                return self.run_.unknown(f"raises {type(error).__name__} at {self.file}:{node.lineno}")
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
            return self.run_.unknown(f"raises {type(error).__name__} at {at}")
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
            return dict(made)
        return set(made) if isinstance(node, ast.SetComp) else made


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
) -> Ran:
    """Run *runnable*'s definition on an object holding *fields* -- its attribute names to the values a run's row
    gives them -- with *args* and *kwargs* for its other parameters: what it returns, what it read, and why what is
    unknown is."""
    run = _Run(corpus)
    if not runnable.runnable:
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
    options: list[Optional[tuple[str, ast.ClassDef]]] = [*classes] or [None]
    for bound in options:
        target = Target(file, func, cls, (bound,) if bound is not None else ())
        handed: dict[str, Any] = {}
        positional = [*func.args.posonlyargs, *func.args.args]
        me = _receiver_parameter(target, False)
        if me is not None:
            handed[me] = _Object(fields, target.bound)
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
    if any(one is UNKNOWN for one in values):
        value = UNKNOWN
    elif any(one != values[0] for one in values):
        value = run.unknown("the classes' definitions differ")
    else:
        value = values[0]
    return Ran(value, tuple(run.reads), tuple(run.why))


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
