"""Whether a call may change a value an attribute chain holds: ``job.PandaID`` across ``job.valuesMap()``.

A reader that saw a value at one statement asks whether it still holds at another, and a call between the two is
the question: :mod:`mustprints` asks it of a print and the arm it names, the querier of a printed value and a later
statement.  :func:`may_change` answers it for one call, with why (:class:`Change`), or ``None`` where the call
cannot change it.

**The object, followed through the code.**  A call handed the object -- ``job`` for ``job.PandaID``, or ``self``
for ``self.job.PandaID`` -- runs with it under the names it is handed to: the definition's parameter, ``self`` for a
method called on it (:func:`calls.bind`), and the names bound to it there (``j = job``, ``spec = self.job``).  The
call changes the value where something it runs stores the chain's next attribute on one of those names
(``job.PandaID = 3``, ``self.job = other``), writes a name it computes on one (``setattr(job, name, v)``,
``job.__dict__.update(d)``, ``vars(job)``), or hands it on to a call that does.  A store on another object does not
count: ``JobSpec()`` builds a new one, and ``file.status = ...`` is not ``taskSpec.status``.  As :mod:`mustprints`
reads a call it is not handed, an object is taken to change only through the names it is handed under.

**Where it cannot be followed.**  A definition that puts the object where the reading loses it -- into another
object's attribute or a container, a ``return``, a closure, a value that may be the object (``a or b``, a
builtin's ``max(a, b)``, a library's value), a call placed nowhere or one that keeps what it is handed -- may let
code reach it under any name.  The call is then read by the attribute's name instead: it may change the value where
something it runs stores an attribute named one of the chain's, on any object, or writes a name it computes.

**What a call runs.**  The definitions :meth:`Calls.callees` places it at, and what those call, to the end.  A
call no definition is placed for is read so:

- a method on a receiver whose class is not known: every method of the corpus of its name, as
  :meth:`Calls.missed` reads such a call -- save ``execute`` and ``executemany``, which land in the database's
  driver (:data:`sql.CURSOR_RUNNERS`), and a name no method of the corpus has, which is a library's;
- a library's function or method, a class built on one, a builtin class built (``RuntimeError(...)``): stores no
  attribute of the corpus's objects (:data:`callfacts.ASSUMPTIONS` ``library_sets_no_corpus_attribute``), though it
  may keep what it is handed; a function of the corpus it is handed -- ``executor.submit(self.process, job)`` -- is
  read as called;
- a builtin function: as :data:`callfacts.BUILTIN_FUNCTIONS` says it -- one calling a function it is handed
  (``sorted(xs, key=f)``) calls it -- and ``setattr`` and ``delattr`` by the name they are handed; any other builtin
  may write every name;
- a callee chosen at run time, or a name bound to something that is not a function: may write every name.

Read by the name, a store to an attribute a property of the corpus sets runs its setter, and a store to an item runs
the corpus's ``__setitem__`` or ``__delitem__``; a spec's ``__setattr__`` writes the name its caller assigned
(:mod:`specwrites`' ``mechanism``).  An operator on an object of the corpus (``a + b`` running ``__add__``) is not
read.

**Cycles.**  A definition reached again adds nothing new: what a set of definitions that call each other does is
what any of them does, so the answer is the union over all a call reaches.

**Every change of an object, between two statements.**  :func:`object_changes` asks the other question a reader
of a held value has: what may change in place the object a name holds -- not one attribute chain, any item or
attribute of it -- after the name is bound and before it is read, each place said (:class:`ObjectChange`).
:mod:`heldfrom` asks it on each function a guard's way passes: ``taskParamMap["transPath"] = ...`` before
``AtlasAnalTaskRefiner.extractCommon`` hands the map to the base's guard ``'transPath' in taskParamMap``.  The
statements are the ones one call can run between the two (:func:`flow.runs_after`), with no other binding of the
name between; in a definition the object is handed to, every statement.  A change is

- an item or attribute stored or deleted on the object or a name bound to it (``m["k"] = v``, ``del m.x``), or on
  an item or attribute of it (``m["a"]["b"] = v`` changes the item ``"a"`` inside);
- a method of a builtin container that changes its receiver (:data:`callfacts.BUILTIN_METHODS`), called on it --
  ``pop`` and ``setdefault`` of a literal key, ``update`` of a dict literal, said by the key;
- what a definition of the corpus the object is handed to, or called on, does to it, to the end, by the rules
  above, the call on the way (*via*);
- a part of the object put inside what an argument of a call into the corpus makes -- ``updateJobs([self.job])``,
  whose elements this reading does not follow --: a change inside that part, as of a part handed -- save a part
  declared a value no change in place can touch (``jediTaskID: int | None``, :func:`callfacts.immutable_annotation`),
  on the premise that a declaration holds;
- an object put into another object's attribute (``x.attr = obj``, ``x.__setattr__("attr", obj)``): what the
  corpus does through that field of an object of a class ``x`` is -- ``self`` in a method of the class, of a base or
  of a subclass of it, or an expression declared one of them (:meth:`Types.declared`) -- ``self.updatedTaskParams =
  taskParamMap`` is changed by nothing, since the one method reading the field only encodes it; where the class of
  ``x`` is not known, the object escapes: a field's name says no object;
- the object put where this reading loses it -- a container, a closure, a value yielded -- or handed where it
  cannot be followed (a ``*args``, a thread): a change of any key (:data:`EVERY`).

A function or method outside the corpus changes no item of what it is handed or called on, but for the builtin
containers' methods that do (:data:`callfacts.ASSUMPTIONS` ``library_changes_no_item``); whether a method outside
it keeps the object it is handed is what :func:`callfacts.meaning` says -- a library object's keeps it
(``library_keeps_what_it_is_handed``), a logger's, another system's client's and a text's or a number's keep
nothing, a builtin container's what it puts in --, and where that says nothing it keeps it, save a logger's and a
module's function.  The database's driver -- the cursor, or a method of PanDA's wrappers of it
(:data:`callfacts.DRIVER_CLASSES`), a leaf not read through -- running a statement on a map it is handed writes the
keys a ``RETURNING ... INTO`` names (:func:`sql.written_back`), and any key where the statement is not read.  A name
bound to the object -- ``j = job``, a library function's value that may be it, a call of the corpus returning a
parameter it is handed -- is read as the object; a name bound once to a part of it -- ``sub = m["sub"]``, then
``sub["k"] = v`` -- as that part (:class:`_Holds`).  An object put in a local container that hands nothing out -- it
only takes things in and goes to the driver, a logger or a library (``varMap[":id"] = v`` then
``self.cur.execute(sql, varMap)``) -- is not changed through it.  Not read: an object reached through a loop over a
container holding it, or handed back in a ``return``'s tuple.
"""

from __future__ import annotations

import ast
import builtins
import weakref
from collections import deque
from typing import TYPE_CHECKING, Callable, NamedTuple, Optional, cast

from bamboo.codemap import callfacts, pathcond
from bamboo.codemap.astwalk import derived, of_kinds
from bamboo.codemap.calls import BUILTIN as BUILTIN_CLASS
from bamboo.codemap.calls import (
    UNPLACED_FORWARDED,
    UNPLACED_GETATTRIBUTE,
    UNPLACED_NO_INIT,
    UNPLACED_NO_METHOD,
    UNPLACED_OPEN,
    UNPLACED_OUTSIDE,
    UNPLACED_RECEIVER,
    Target,
    bind,
    own_nodes,
    returns,
)
from bamboo.codemap.lowlink import Lowlink
from bamboo.codemap.models import (
    CHANGE_DELETE,
    CHANGE_ESCAPED,
    CHANGE_INNER,
    CHANGE_METHOD,
    CHANGE_ROW,
    CHANGE_STORE,
    CHANGE_UNREAD,
)
from bamboo.codemap.panda import flow, specwrites, sql

if TYPE_CHECKING:
    from bamboo.codemap.calls import Calls, Placed

#: :attr:`Change.name` where every name may be written.
EVERY = "*"
#: :attr:`Change.why`: an attribute of the name stored; a name computed at run time; a call this reading cannot follow.
STORED, COMPUTED, UNREAD = "stored", "computed", "unread"

#: The calls running a statement on the driver's cursor (:data:`sql.CURSOR_RUNNERS`): they land in the driver, never
#: in a function of the corpus of that name.
_DRIVER = frozenset(callfacts.CURSOR_RUNS)
#: Placed nowhere because the receiver's class cannot be said: read by the method's name.
_BY_NAME = frozenset(
    {UNPLACED_RECEIVER, UNPLACED_NO_METHOD, UNPLACED_GETATTRIBUTE, UNPLACED_FORWARDED}
)
#: Placed outside the corpus: a library's.
_OUTSIDE = frozenset({UNPLACED_OUTSIDE, UNPLACED_NO_INIT})
#: The methods writing an attribute by the name they are handed: in one, the write is its caller's assignment.
_SETATTR_METHODS = frozenset({"__setattr__", "__delattr__"})
#: The attribute whose store gives an object another class's attributes, and the one holding them all.
_CLASS, _DICT = "__class__", "__dict__"
#: A builtin handing back what holds every attribute of what it is handed.
_VARS = "vars"
#: A field of objects of some classes: the attribute's name, and each class, by ``(file, line)``, an object holding
#: it may be (:meth:`_Reading.family`).
_Field = tuple[str, frozenset[tuple[str, int]]]
#: What a builtin function's value holds of what it is handed where it holds none of it (:class:`callfacts.Function`).
_KEEPS_NONE = frozenset(
    {
        callfacts.TEXT,
        callfacts.NUMBER,
        callfacts.COMPUTED,
        callfacts.TELLS,
        callfacts.NOTHING,
    }
)
#: Where the value of a test is only tested: what reads ``a or b`` there takes no object from it.
_TESTS = (ast.If, ast.While, ast.Assert, ast.UnaryOp, ast.Compare)
#: Where an object read hands it nowhere: a comparison, a text it is formatted into, a statement of its own.
_READ_ONLY = (
    ast.Compare,
    ast.FormattedValue,
    ast.Expr,
    ast.If,
    ast.While,
    ast.Assert,
    ast.UnaryOp,
)


class Change(NamedTuple):
    """Why a call may change a value: at *file* and *line*, *name* stored (:data:`EVERY` for any) -- *why* is
    :data:`STORED`, :data:`COMPUTED` or :data:`UNREAD`, *detail* the call or builtin not followed."""

    file: str
    line: int
    name: str
    why: str
    detail: str = ""


class ObjectChange(NamedTuple):
    """One place the object a name holds may be changed in place (:func:`object_changes`): at *file* and *line*,
    *kind* one of :data:`models.HELD_CHANGES`, *key* the item (``'transPath'``) or attribute (``.status``) changed or
    :data:`EVERY`, *what* the method, where the object went or the call not followed.  *via*: the calls and
    statements from the function asked of to it, ``file:line`` in the order they run -- one way of them, where
    several reach it.  *func* and *value*: the
    definition holding it and what a store stores or a method puts, for a reader to read the value there; *element*
    the step from *value* to what is put, ``[*]`` where its elements are (``xs.extend(ys)``)."""

    file: str
    line: int
    kind: str
    key: str
    what: str = ""
    via: tuple[str, ...] = ()
    func: Optional[ast.AST] = None
    value: Optional[ast.expr] = None
    element: str = ""
    #: The key as the source spells it where *key* is :data:`EVERY` for one not a literal: ``userName`` for
    #: ``d.setdefault(userName, set())``, ``k`` for ``d[k] = v``.
    key_text: str = ""
    #: The key a put puts under, as an expression for a reader to read there: ``uid`` of ``d.setdefault(uid, {})``,
    #: ``k`` of ``d[k] = v``, a dict literal's key handed to ``update``; on a change inside a part, the key of an item
    #: stored right inside the part (``idx`` of ``m[d][idx] = []``).  ``None`` where none is spelled.
    key_value: Optional[ast.expr] = None


class _Follow(NamedTuple):
    """A definition run with names holding the object asked of: each name, and the attributes from it to the
    value."""

    target: Target
    held: tuple[tuple[str, tuple[str, ...]], ...]


#: Where the object goes where it cannot be followed: the call is read by the attribute's name.
_ESCAPED = Change("", 0, EVERY, UNREAD, "the object goes where it is not followed")


class _Effects(NamedTuple):
    """What one definition's own body does: the attribute names it stores (the first place each), the first place
    it may write every name, and the definitions it runs."""

    stores: dict[str, Change]
    every: Optional[Change]
    runs: list[Target]


def may_change(
    calls: "Calls",
    file: str,
    func: ast.AST,
    call: ast.Call,
    value: ast.expr,
    bound: tuple = (),
) -> Optional[Change]:
    """Why *call*, made in *func* of *file*, may change what *value* holds there -- an attribute chain on a name,
    ``job.PandaID``, ``self.job.PandaID`` -- or ``None`` where it cannot.  *bound*: the classes ``self`` can be in
    *func* (:attr:`Target.bound`)."""
    chain = _chain(value)
    if chain is None:
        return Change(
            file, call.lineno, EVERY, UNREAD, "not an attribute chain on a name"
        )
    root, attributes = chain
    reading = _reading(calls)
    # The name holding the object, with the attributes from it to the value: ``job`` holds it through ``PandaID``.
    found = reading.followed(file, func, call, {root: attributes}, bound)
    if found is not _ESCAPED:
        return found
    asked = frozenset(attributes)
    stores, every, runs = reading.call(file, func, call, bound)
    return _first(stores, every, asked) or reading.reached(runs, asked)


def object_changes(
    calls: "Calls",
    file: str,
    func: ast.AST,
    name: str,
    first: ast.AST,
    last: Optional[ast.stmt],
    bound: tuple = (),
) -> list[ObjectChange]:
    """Each place the object *name* holds in *func* of *file* may be changed in place after *first* -- the binding
    giving it, ``func.args`` for a parameter's value, a statement reading it -- and before the statement *last*
    reads it, or to the function's end where *last* is None: a statement one call can run between the two with no
    other binding of the name between (:func:`flow.runs_after`), or what it runs.  *bound*: the classes ``self``
    can be in *func* (:attr:`Target.bound`)."""
    reading = _reading(calls)
    killers = [
        one.site
        for one in pathcond.bindings(func, name)
        if not one.nested and one.site is not first
    ]
    return [
        change
        for statement, change in reading.own_changes(
            file, func, frozenset({name}), None, bound
        )
        if reading.between(name, first, statement, last, killers)
    ]


def field_changes(
    calls: "Calls",
    file: str,
    func: ast.AST,
    holder: str,
    bound: tuple = (),
) -> list[ObjectChange]:
    """Each place the object a field of *func*'s ``self`` holds -- *holder*, ``self.result`` -- may be changed in
    place anywhere in *func* of *file*, through the field or a name bound to it there, as :func:`object_changes` reads
    a name's, in no order with the field's reads: a reader of the field in another method cannot tell which ran
    first.  ``self.result.set_fatal(...)`` at ``AdderAtlasPlugin.register_files`` 789 stores ``.status_code``.
    *bound*: the classes ``self`` can be in *func* (:attr:`Target.bound`)."""
    return [
        change
        for _statement, change in _reading(calls).own_changes(file, func, frozenset({holder}), None, bound)
    ]


def call_changes(
    calls: "Calls",
    file: str,
    func: ast.AST,
    call: ast.Call,
    name: str,
    bound: tuple = (),
) -> list[ObjectChange]:
    """What *call*, made in *func* of *file*, may change in place of the object *name* holds there, each place said
    by its key (:class:`ObjectChange`) -- the reading :func:`object_changes` takes at each call --; none where it
    cannot change it.  *bound*: the classes ``self`` can be in *func* (:attr:`Target.bound`)."""

    def holds(expression: ast.AST) -> bool:
        return isinstance(expression, ast.Name) and expression.id == name

    return _reading(calls)._call_changes(file, func, call, holds, bound)


def class_field_changes(
    calls: "Calls", file: str, cls: ast.ClassDef, field: str
) -> list[ObjectChange]:
    """Each place the corpus may change in place what *field* holds on an object of *cls* -- ``self`` in a method of
    its family, or an expression declared one of it anywhere (:meth:`_Reading.by_field`):
    ``taskSpec.datasetSpecList.append(datasetSpec)`` in ``getTasksToBeFinished_JEDI``, ``taskSpec`` made there a
    ``JediTaskSpec``.  An object whose class is not said is not taken for it: its reader names those apart."""
    reading = _reading(calls)
    return reading.by_field((field, reading.family(((file, cls),))))


def chain_steps(chain: ast.expr) -> Optional[tuple[str, tuple[str, ...]]]:
    """The name *chain* starts at and the keys of its steps from it, as :class:`ObjectChange` says a key:
    ``("m", ("'k'", ".x"))`` for ``m['k'].x``, ``("job", ())`` for ``job``; ``None`` where it starts at no name."""
    steps: list[str] = []
    here: ast.expr = chain
    while isinstance(here, (ast.Attribute, ast.Subscript)):
        steps.append(_step(here))
        here = here.value
    if not isinstance(here, ast.Name):
        return None
    return here.id, tuple(reversed(steps))


def _chain(value: ast.expr) -> Optional[tuple[str, tuple[str, ...]]]:
    """``("job", ("PandaID",))`` for ``job.PandaID``."""
    attributes: list[str] = []
    while isinstance(value, ast.Attribute):
        attributes.append(value.attr)
        value = value.value
    if not isinstance(value, ast.Name) or not attributes:
        return None
    return value.id, tuple(reversed(attributes))


def _held(
    expression: ast.expr, held: dict[str, tuple[str, ...]]
) -> Optional[tuple[str, ...]]:
    """The attributes from *expression* to the value, where it is a name of *held* or an attribute on the way from
    one -- ``self.job`` for ``self`` holding ``job.PandaID`` -- and not the value itself.  An attribute read by its
    name is that attribute (:func:`_named_read`): ``getattr(self, "job")``."""
    if isinstance(expression, ast.Name):
        return held.get(expression.id)
    if isinstance(expression, ast.Attribute):
        rest = _held(expression.value, held)
        if rest is not None and len(rest) > 1 and expression.attr == rest[0]:
            return rest[1:]
    named = _named_read(expression)
    if named is not None:
        rest = _held(named[0], held)
        if rest is not None and len(rest) > 1 and named[1] == rest[0]:
            return rest[1:]
    return None


def _named_read(expression: Optional[ast.AST]) -> Optional[tuple[ast.expr, Optional[str]]]:
    """The object and the attribute name, ``None`` where it is not a literal, of a builtin's read of an attribute by
    its name (:data:`callfacts.ATTRIBUTE`, not ``vars``): ``getattr(x, "a")``, ``object.__getattribute__(x, "a")``
    -- ``JobSpec.addFile`` reads its raw ``PandaID`` so.  Read as ``x.a``, as the carry reads it."""
    if not isinstance(expression, ast.Call) or len(expression.args) < 2:
        return None
    function = callfacts.builtin_function_at(expression)
    if function is None or function.gives != callfacts.ATTRIBUTE:
        return None
    obj, name = expression.args[0], expression.args[1]
    if isinstance(obj, ast.Starred) or isinstance(name, ast.Starred):
        return None
    return obj, name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None


def _first(
    stores: dict[str, Change], every: Optional[Change], asked: frozenset[str]
) -> Optional[Change]:
    if every is not None:
        return every
    return next((stores[name] for name in sorted(asked) if name in stores), None)


#: One reading per corpus's calls, while they live.
_READINGS: "weakref.WeakKeyDictionary[Calls, _Reading]" = weakref.WeakKeyDictionary()


def _reading(calls: "Calls") -> "_Reading":
    if calls not in _READINGS:
        _READINGS[calls] = _Reading(calls)
    return _READINGS[calls]


def _key(target: Target) -> tuple:
    return (
        target.file,
        id(target.func),
        tuple((file, id(cls)) for file, cls in target.bound),
    )


class _Reading:
    """The effects of the corpus's definitions, read once each, and which reached sets were found storing none of
    the names asked."""

    def __init__(self, calls: "Calls") -> None:
        self.calls = calls
        self.types = calls.types
        # Keyed by id; each value holds its definition, so the id is not reused while the entry lives.
        self.effects: dict[tuple, tuple[ast.AST, _Effects]] = {}
        self.clean: dict[frozenset[str], set[tuple]] = {}
        self.follows: dict[
            tuple, tuple[ast.AST, tuple[Optional[Change], list[_Follow]]]
        ] = {}
        self.followed_clean: set[tuple] = set()
        self._methods: Optional[dict[str, list[Target]]] = None
        self._functions: Optional[dict[str, list[Target]]] = None
        self._setters: Optional[dict[str, list[Target]]] = None
        # Keyed by ids; each value holds its definition, as *effects* does.  The three read one another through
        # *lowlink*: a value read under a key still being read is not kept until that key is done.
        self.owned: dict[
            tuple, tuple[ast.AST, list[tuple[Optional[ast.stmt], ObjectChange]]]
        ] = {}
        self.handed_to: dict[tuple, tuple[ast.AST, list[ObjectChange]]] = {}
        self.named: dict[_Field, list[ObjectChange]] = {}
        self.lowlink = Lowlink()
        self.runs_between: dict[tuple, bool] = {}
        self._attributes: Optional[dict[str, list[Target]]] = None
        self.holders: dict[tuple, tuple[ast.AST, bool]] = {}

    def followed(
        self,
        file: str,
        func: ast.AST,
        call: ast.Call,
        held: dict[str, tuple[str, ...]],
        bound: tuple,
    ) -> Optional[Change]:
        """The first change *call* makes to the value, following the object the names *held* hold (each with the
        attributes from it to the value) into what it runs; :data:`_ESCAPED` where it goes where it is not
        followed."""
        first = self.handed_objects(file, func, call, held, bound)
        if isinstance(first, Change):
            return first
        seen: set[tuple] = set()
        queue = deque(first)
        while queue:
            node = queue.popleft()
            key = (_key(node.target), node.held)
            if key in seen or key in self.followed_clean:
                continue
            seen.add(key)
            if key not in self.follows:
                self.follows[key] = (node.target.func, self._follow(node))
            found, runs = self.follows[key][1]
            if found is not None:
                return found
            queue.extend(runs)
        # Every definition reached was read with the object and none changes it or loses it.
        self.followed_clean |= seen
        return None

    def handed_objects(
        self,
        file: str,
        func: ast.AST,
        call: ast.Call,
        held: dict[str, tuple[str, ...]],
        bound: tuple,
    ) -> "Change | list[_Follow]":
        """What *call* does with the object the names *held* hold (each with the attributes from it to the value):
        a change it makes itself, :data:`_ESCAPED`, or the definitions it runs with it."""

        def held_by(expression: ast.expr) -> Optional[tuple[str, ...]]:
            return _held(expression, held)

        called = call.func
        receiver = held_by(called.value) if isinstance(called, ast.Attribute) else None
        values = [*call.args, *(keyword.value for keyword in call.keywords)]
        # Handed inside something else -- ``self.sort([job])`` -- the object is lost.
        if any(
            isinstance(one, ast.Name) and one.id in held and _loses(one, held)
            for value in values
            for one in ast.walk(value)
        ):
            return _ESCAPED
        handed = [
            value
            for value in values
            if held_by(value.value if isinstance(value, ast.Starred) else value)
        ]
        if receiver is None and not handed:
            return []
        if any(isinstance(value, ast.Starred) for value in handed) or any(
            keyword.arg is None and held_by(keyword.value) for keyword in call.keywords
        ):
            return _ESCAPED
        by_name = _named_read(call)
        if by_name is not None and receiver is None and [by_name[0]] == handed:
            # An attribute read off the object by its name hands it nothing: ``x.a``, whose value the reading of where
            # it goes reads on (:func:`_held`, :func:`_loses`).  One read by a name not written may be the next
            # object on the way to the value.
            rest = held_by(by_name[0])
            return _ESCAPED if by_name[1] is None and rest is not None and len(rest) > 1 else []
        if isinstance(called, ast.Name) and self.types.is_builtin(
            file, func, called.id
        ):
            return self._builtin_handed(file, call, held_by)
        written = callfacts.named_write(call, _me(func))
        if written is not None:
            # ``x.__setattr__(name, v)``, or read off a class -- ``object.__setattr__(self, name, value)``.
            return self._set_by_name(
                file, call, held_by, written.holder, written.position
            )
        try:
            placed = self.calls.callees(file, func, call, bound)
        except Exception:  # noqa: BLE001 -- a placing that fails says nothing
            return _ESCAPED
        if placed.thread or placed.forwarded:
            return _ESCAPED
        if _on_driver(placed):
            return []
        targets = list(placed.targets)
        if not targets or placed.unplaced == UNPLACED_OPEN:
            if isinstance(called, ast.Attribute) and (
                placed.unplaced in _BY_NAME or placed.unplaced == UNPLACED_OPEN
            ):
                if called.attr in _DRIVER and not targets:
                    return []
                named = (
                    []
                    if self._outside_receiver(file, func, called.value)
                    else self.methods().get(called.attr, [])
                )
                if not named:
                    # Where else it lands is a library's or a builtin's method: it sets no attribute of the
                    # corpus's, and may keep one it is handed, as callfacts.meaning says (any, where it is silent).
                    if (
                        handed
                        and _puts_it(
                            callfacts.meaning(self.calls, file, func, call, placed),
                            call,
                            lambda one: bool(held_by(one)),
                        )
                        is not False
                    ):
                        return _ESCAPED
                    if not targets:
                        return []
                targets += named
            elif placed.unplaced in _OUTSIDE:
                # A library's function: it sets no attribute of the corpus's, but its value may be the object, and a
                # function of the corpus it is handed may be handed the object.
                kept = not isinstance(
                    getattr(call, "parent", None), ast.Expr
                ) or self._handed(file, call)
                return _ESCAPED if kept else []
            else:
                return _ESCAPED
        follows: list[_Follow] = []
        for target in targets:
            try:
                parameters = bind(call, target, placed.on_class)
            except Exception:  # noqa: BLE001
                return _ESCAPED
            given = [
                (name, rest)
                for name, value in parameters.items()
                if value is not None and (rest := held_by(value)) and not self._takes_a_value(target, name)
            ]
            if sum(
                1
                for value in parameters.values()
                if value is not None and held_by(value)
            ) < len(handed):
                # An object handed to no parameter this reading names: a ``*args``.
                return _ESCAPED
            # A call building an object runs its class's __init__ on the new one, not on what holds the class.
            if receiver is not None and not placed.built:
                own = _self_parameter(target, placed.on_class)
                if own is None:
                    return _ESCAPED
                given.append((own, receiver))
            follows.append(_Follow(target, tuple(sorted(set(given)))))
        return follows

    def _builtin_handed(
        self, file: str, call: ast.Call, held_by
    ) -> "Change | list[_Follow]":
        name = call.func.id  # type: ignore[attr-defined]
        written = callfacts.named_write(call)
        if written is not None:
            return self._set_by_name(
                file, call, held_by, written.holder, written.position
            )
        if name == _VARS:
            return Change(file, call.lineno, EVERY, COMPUTED, name)
        said = callfacts.BUILTIN_FUNCTIONS.get(name)
        if said is not None and said.gives in _KEEPS_NONE and not said.calls:
            return []
        return _ESCAPED

    def _set_by_name(
        self, file: str, call: ast.Call, held_by, obj: Optional[ast.expr], position: int
    ) -> "Change | list[_Follow]":
        """``setattr(obj, name, v)``, ``obj.__setattr__(name, v)``: a change where *obj* holds the value and the
        name is the next attribute or is computed; the object lost where it is the value set."""
        rest = held_by(obj) if obj is not None else None
        others = [one for one in call.args if one is not obj and held_by(one)]
        if others or rest is None:
            return _ESCAPED
        named = call.args[position] if len(call.args) > position else None
        if isinstance(named, ast.Constant) and isinstance(named.value, str):
            return (
                Change(file, call.lineno, named.value, STORED)
                if named.value == rest[0]
                else []
            )
        return Change(file, call.lineno, EVERY, COMPUTED, ast.unparse(call.func))

    def _follow(self, node: _Follow) -> tuple[Optional[Change], list[_Follow]]:
        """What a definition run with the object does to it: the first change, :data:`_ESCAPED`, or the definitions
        it hands the object to."""
        target = node.target
        func = target.func
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return _ESCAPED, []
        held = dict(node.held)
        nodes = list(own_nodes(func))
        # The names bound to an object held: ``j = job``, ``spec = self.job``.
        grown = True
        while grown:
            grown = False
            for one in nodes:
                if (
                    not isinstance(one, (ast.Assign, ast.AnnAssign))
                    or one.value is None
                ):
                    continue
                rest = _held(one.value, held)
                if rest is None:
                    continue
                for bound_to in (
                    one.targets if isinstance(one, ast.Assign) else [one.target]
                ):
                    if not isinstance(bound_to, ast.Name):
                        return _ESCAPED, []
                    if held.get(bound_to.id, rest) != rest:
                        return _ESCAPED, []
                    if bound_to.id not in held:
                        held[bound_to.id] = rest
                        grown = True
        for inner in ast.walk(func):
            if inner is not func and isinstance(
                inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
            ):
                if any(
                    isinstance(one, ast.Name) and one.id in held
                    for one in ast.walk(inner)
                ):
                    return _ESCAPED, []

        def held_by(expression: ast.expr) -> Optional[tuple[str, ...]]:
            return _held(expression, held)

        runs: list[_Follow] = []
        for one in nodes:
            line = getattr(one, "lineno", 0)
            if isinstance(one, ast.Attribute) and isinstance(
                one.ctx, (ast.Store, ast.Del)
            ):
                rest = held_by(one.value)
                if rest is not None and one.attr == rest[0]:
                    return Change(target.file, line, one.attr, STORED), []
                if rest is not None and one.attr in (_CLASS, _DICT):
                    return Change(target.file, line, EVERY, COMPUTED, one.attr), []
            elif (
                isinstance(one, ast.Attribute)
                and one.attr == _DICT
                and held_by(one.value)
                and _changed_through(one)
            ):
                return Change(target.file, line, EVERY, COMPUTED, _DICT), []
            elif (
                isinstance(one, ast.Subscript)
                and isinstance(one.ctx, (ast.Store, ast.Del))
                and held_by(one.value)
            ):
                return _ESCAPED, []
            elif (
                isinstance(one, ast.Name)
                and isinstance(one.ctx, ast.Load)
                and one.id in held
            ):
                if _loses(one, held):
                    return _ESCAPED, []
            elif isinstance(one, ast.Call):
                found = self.handed_objects(target.file, func, one, held, target.bound)
                if isinstance(found, Change):
                    return found, []
                runs.extend(found)
        return None, runs

    def reached(self, starts: list[Target], asked: frozenset[str]) -> Optional[Change]:
        """The first change of *asked* anything *starts* runs, to the end, may make."""
        clean = self.clean.setdefault(asked, set())
        seen: set[tuple] = set()
        queue = deque(start for start in starts if _key(start) not in clean)
        while queue:
            target = queue.popleft()
            key = _key(target)
            if key in seen or key in clean:
                continue
            seen.add(key)
            effects = self.of(target)
            found = _first(effects.stores, effects.every, asked)
            if found is not None:
                return found
            queue.extend(effects.runs)
        # Every definition reached was read and none writes the names: none reaches one that does.
        clean |= seen
        return None

    def of(self, target: Target) -> _Effects:
        key = _key(target)
        if key not in self.effects:
            self.effects[key] = (target.func, self._read(target))
        return self.effects[key][1]

    def _read(self, target: Target) -> _Effects:
        stores: dict[str, Change] = {}
        every: Optional[Change] = None
        runs: list[Target] = []
        # A lambda's calls are placed in the definition holding it, whose names it reads.
        lambda_ = isinstance(target.func, ast.Lambda)
        nodes = ast.walk(target.func.body) if lambda_ else own_nodes(target.func)  # type: ignore[attr-defined]
        placing = _enclosing_definition(target.func) if lambda_ else target.func
        for node in nodes:
            line = getattr(node, "lineno", 0)
            if isinstance(node, ast.Attribute) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                if node.attr in (_CLASS, _DICT):
                    every = every or Change(
                        target.file, line, EVERY, COMPUTED, node.attr
                    )
                stores.setdefault(
                    node.attr, Change(target.file, line, node.attr, STORED)
                )
                runs.extend(self.setters().get(node.attr, ()))
            elif (
                isinstance(node, ast.Attribute)
                and node.attr == _DICT
                and _changed_through(node)
            ):
                every = every or Change(target.file, line, EVERY, COMPUTED, _DICT)
            elif isinstance(node, ast.Subscript) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                runs.extend(
                    self.methods().get(
                        "__setitem__"
                        if isinstance(node.ctx, ast.Store)
                        else "__delitem__",
                        (),
                    )
                )
            elif isinstance(node, ast.Call) and placing is not None:
                more, wide, landed = self.call(
                    target.file, placing, node, () if lambda_ else target.bound
                )
                for name, change in more.items():
                    stores.setdefault(name, change)
                every = every or wide
                runs.extend(landed)
        return _Effects(stores, every, runs)

    def call(
        self, file: str, func: ast.AST, call: ast.Call, bound: tuple
    ) -> tuple[dict[str, Change], Optional[Change], list[Target]]:
        """What *call* does itself -- a builtin writing a name -- and the definitions it runs."""
        line = call.lineno
        called = call.func
        if isinstance(called, ast.Name) and self.types.is_builtin(
            file, func, called.id
        ):
            return self._builtin(file, func, call)
        written = callfacts.named_write(call)
        if written is not None:
            # Read off a class -- ``object.__setattr__(self, name, value)`` -- the object comes first.
            return self._named_write(file, func, call, written.position)
        try:
            placed = self.calls.callees(file, func, call, bound)
        except Exception:  # noqa: BLE001 -- a placing that fails says nothing
            return {}, Change(file, line, EVERY, UNREAD, "not placed"), []
        if _on_driver(placed):
            return {}, None, []
        runs = list(placed.targets)
        if placed.targets and placed.unplaced != UNPLACED_OPEN:
            return {}, None, runs
        if isinstance(called, ast.Attribute) and (
            placed.unplaced in _BY_NAME or placed.unplaced == UNPLACED_OPEN
        ):
            if called.attr in _DRIVER:
                return {}, None, runs
            if self._outside_receiver(file, func, called.value):
                return {}, None, runs + self._handed(file, call)
            named = self.methods().get(called.attr, [])
            return {}, None, runs + (named or self._handed(file, call))
        if placed.unplaced in _OUTSIDE:
            return {}, None, runs + self._handed(file, call)
        return (
            {},
            Change(file, line, EVERY, UNREAD, placed.unplaced or "not placed"),
            runs,
        )

    def _builtin(
        self, file: str, func: ast.AST, call: ast.Call
    ) -> tuple[dict[str, Change], Optional[Change], list[Target]]:
        name = call.func.id  # type: ignore[attr-defined]
        written = callfacts.named_write(call)
        if written is not None:
            return self._named_write(file, func, call, written.position)
        if name == _VARS:
            return {}, Change(file, call.lineno, EVERY, COMPUTED, name), []
        said = callfacts.BUILTIN_FUNCTIONS.get(name)
        if said is not None:
            return {}, None, self._handed(file, call) if said.calls else []
        if isinstance(getattr(builtins, name, None), type):
            return {}, None, []
        return {}, Change(file, call.lineno, EVERY, UNREAD, name), []

    def _named_write(
        self, file: str, func: ast.AST, call: ast.Call, position: int
    ) -> tuple[dict[str, Change], Optional[Change], list[Target]]:
        """``setattr(x, "a", v)``, ``x.__setattr__("a", v)``: the name at *position*, or every name where it is
        computed -- save in a ``__setattr__`` itself, which writes the name its caller assigned."""
        handed = call.args[position] if len(call.args) > position else None
        if isinstance(handed, ast.Constant) and isinstance(handed.value, str):
            return (
                {handed.value: Change(file, call.lineno, handed.value, STORED)},
                None,
                [],
            )
        if getattr(func, "name", "") in _SETATTR_METHODS:
            return {}, None, []
        return (
            {},
            Change(file, call.lineno, EVERY, COMPUTED, ast.unparse(call.func)),
            [],
        )

    def _outside_receiver(self, file: str, func: ast.AST, receiver: ast.expr) -> bool:
        """Whether *receiver* is known to be an object of a library's class or of a builtin one -- a literal, or a
        name every value of which is one (``update_msg_dict = {...}``), as :func:`callfacts.meaning` reads it."""
        if isinstance(
            receiver,
            (
                ast.List,
                ast.ListComp,
                ast.Dict,
                ast.DictComp,
                ast.Set,
                ast.SetComp,
                ast.Constant,
            ),
        ):
            return True
        try:
            if self.types.library_classes(file, func, receiver):
                return True
            classes, opened = self.types.candidates(file, func, receiver)
        except Exception:  # noqa: BLE001 -- a reading that fails says nothing
            return False
        return (
            bool(classes)
            and not opened
            and all(where == BUILTIN_CLASS for where, _name in classes)
        )

    def _handed(self, file: str, call: ast.Call) -> list[Target]:
        """The functions of the corpus *call* is handed, read as called: a lambda's body, and every definition of
        the name handed (``self.process`` -- every method ``process``; ``process`` -- every function or method)."""
        found: list[Target] = []
        for value in [*call.args, *(keyword.value for keyword in call.keywords)]:
            if isinstance(value, ast.Starred):
                value = value.value
            if isinstance(value, ast.Lambda):
                found.append(Target(file, value, None))
            elif isinstance(value, ast.Attribute):
                found.extend(self.methods().get(value.attr, ()))
            elif isinstance(value, ast.Name):
                found.extend(self.functions().get(value.id, ()))
                found.extend(self.methods().get(value.id, ()))
        return found

    def methods(self) -> dict[str, list[Target]]:
        """Every method of the corpus by its name."""
        if self._methods is None:
            self._index()
        return self._methods  # type: ignore[return-value]

    def functions(self) -> dict[str, list[Target]]:
        """Every function of the corpus not in a class, by its name."""
        if self._functions is None:
            self._index()
        return self._functions  # type: ignore[return-value]

    def setters(self) -> dict[str, list[Target]]:
        """Every property setter of the corpus, by the property's name."""
        if self._setters is None:
            self._index()
        return self._setters  # type: ignore[return-value]

    def _index(self) -> None:
        """Every module of the corpus (:meth:`Types.corpus_files`), each by the tree the reader holds for it
        (:meth:`Types.tree`): the corpus, not the trees a build handed the reader -- one made with none, as a
        reader of a run makes it, reads every method of a name and every definition by an attribute's name the
        same."""
        self._methods, self._functions, self._setters = {}, {}, {}
        for file in sorted(self.types.corpus_files()):
            tree = self.types.tree(file)
            if tree is None:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for member in node.body:
                        if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            target = Target(file, member, node)
                            self._methods.setdefault(member.name, []).append(target)
                            if any(_is_setter(one) for one in member.decorator_list):
                                self._setters.setdefault(member.name, []).append(target)
                elif isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and not isinstance(getattr(node, "parent", None), ast.ClassDef):
                    self._functions.setdefault(node.name, []).append(
                        Target(file, node, None)
                    )

    # -- every change of an object: object_changes -------------------------------------------------------------

    def between(
        self,
        name: str,
        first: ast.AST,
        statement: Optional[ast.stmt],
        last: Optional[ast.stmt],
        killers: list[ast.AST],
    ) -> bool:
        """Whether one call can run *statement* after *first* and before *last* -- or at all after it, *last* None --
        no binding of *name* in *killers* between; ``True`` where the flow cannot say (a tree without parent links, a
        binding it does not read)."""
        if statement is None:
            return True
        key = (name, id(first), id(statement), id(last))
        held = self.runs_between.get(key)
        if held is None:
            try:
                # A binding the flow reads, not only a statement: ``func.args`` is the entry.
                start: ast.stmt = first  # type: ignore[assignment]
                stops: list[ast.stmt] = killers  # type: ignore[assignment]
                again = [*stops, start] if isinstance(start, ast.stmt) else stops
                held = flow.runs_after(start, statement, stops) and (
                    last is None or flow.runs_after(statement, last, again)
                )
            except Exception:  # noqa: BLE001 -- a flow that cannot say keeps the change
                held = True
            self.runs_between[key] = held
        return held

    def own_changes(
        self,
        file: str,
        func: ast.AST,
        names: frozenset[str],
        field: Optional[_Field],
        bound: tuple,
    ) -> list[tuple[Optional[ast.stmt], ObjectChange]]:
        """Each place *func*'s own body may change in place the object *names* hold there -- a name, or a field of a
        name spelled ``self.result`` -- or what *field* holds on an object of one of its classes: ``self``, where it
        is one there, or an expression declared one (:meth:`_Reading.holder_classes`) -- with the statement it is
        in."""
        key = (
            file,
            id(func),
            names,
            field,
            tuple((where, id(cls)) for where, cls in bound),
        )
        # Reached again on its own way, it is read again: the cycle is cut where it passes a definition run with
        # the object (:meth:`handed_changes`) or a field (:meth:`by_field`).
        return self.lowlink.read(
            self.owned,
            key,
            lambda: (func, self._own_changes(file, func, names, field, bound)),
        )[1]

    def _own_changes(
        self,
        file: str,
        func: ast.AST,
        names: frozenset[str],
        field: Optional[_Field],
        bound: tuple,
    ) -> list[tuple[Optional[ast.stmt], ObjectChange]]:
        nodes = list(own_nodes(func))
        held = set(names)
        # Keyed by the ids of *func*'s nodes, which it holds while this reading runs.
        of_field: dict[int, bool] = {}

        def holds(expression: ast.AST) -> bool:
            if isinstance(expression, ast.Name):
                return expression.id in held
            if not isinstance(expression, ast.Attribute):
                return False
            # ``self.result`` held as such (:func:`field_changes`): that field of that name, not any ``.result``.
            if isinstance(expression.value, ast.Name) and f"{expression.value.id}.{expression.attr}" in held:
                return True
            if field is None or expression.attr != field[0]:
                return False
            if id(expression) not in of_field:
                classes = self.holder_classes(file, func, expression.value, bound)
                of_field[id(expression)] = any((where, cls.lineno) in field[1] for where, cls in classes)
            return of_field[id(expression)]

        held |= self._aliases(file, func, nodes, holds, bound)
        holding = _Holds(holds, dict(_part_aliases(func, nodes, holds)))
        # What a node must spell to read as the object anywhere in it -- a name held, the name a held field is of, a
        # name bound to a part, the field asked as an attribute: every way below reads it through holding() or
        # _as_part() of a node inside the one it is at, so a node spelling none of these changes nothing.
        asked = {name.split(".", 1)[0] for name in held} | set(holding.parts)
        if field is not None:
            asked.add("." + field[0])
        spelled = _spelled(func)
        found: list[tuple[Optional[ast.stmt], ObjectChange]] = []

        def add(node: ast.AST, change: ObjectChange) -> None:
            found.append((_statement(node), change))

        def escaped(node: ast.AST, what: str) -> None:
            line = getattr(node, "lineno", 0)
            add(node, ObjectChange(file, line, CHANGE_ESCAPED, EVERY, what, func=func))

        for node in nodes:
            words = spelled.get(id(node))
            if words is None or words.isdisjoint(asked):
                continue
            line = getattr(node, "lineno", 0)
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete)):
                direct: list[ast.expr] = (
                    list(node.targets)
                    if isinstance(node, (ast.Assign, ast.Delete))
                    else [node.target]
                )
                value = (
                    None
                    if isinstance(node, ast.AugAssign)
                    else getattr(node, "value", None)
                )
                for target, given, step in _flat_targets(direct, value):
                    change = _target_change(file, func, node, target, given, step, holding)
                    if change is not None:
                        add(node, change)
                if value is None:
                    continue
                if _is_object(value, holding):
                    for target, _given, _step in _flat_targets(direct):
                        if (
                            isinstance(target, ast.Name)
                            or holding(target)
                            or _part_of(target, holding)
                        ):
                            # A name bound to it, an attribute it is read by, a part of it: read as the object.
                            continue
                        if isinstance(target, ast.Attribute):
                            for change in self._stored(
                                file, func, line, target.value, target.attr, bound, ast.unparse(target)
                            ):
                                add(node, change)
                        elif not self._holds_only(
                            file, func, nodes, _root_name(target)
                        ):
                            escaped(node, ast.unparse(target))
                elif _inside(value, holding):
                    escaped(node, ast.unparse(direct[0]))
            elif isinstance(node, ast.Call):
                for change in self._call_changes(file, func, node, holding, bound):
                    add(node, change)
            elif (
                isinstance(node, (ast.Yield, ast.YieldFrom)) and node.value is not None
            ):
                if _is_object(node.value, holding) or _inside(node.value, holding):
                    escaped(node, "yielded")
            elif isinstance(node, ast.Lambda):
                for inner in ast.walk(node.body):
                    if isinstance(inner, ast.Call):
                        for change in self._call_changes(
                            file, func, inner, holding, bound
                        ):
                            add(node, change)
        for inner in cast(tuple[ast.FunctionDef | ast.AsyncFunctionDef, ...], of_kinds(func, _DEFS)):
            if (
                inner is not func
                and not _spelled_in(inner).isdisjoint(asked)
                and any(holding(one) or _as_part(one, holding) is not None for one in ast.walk(inner))
            ):
                escaped(inner, f"read in {inner.name}")
        for name in self._copies(file, func, nodes, holds, held):
            for statement, change in self.own_changes(file, func, frozenset({name}), None, bound):
                if change.kind == CHANGE_INNER:
                    found.append((statement, change))
                elif change.kind in (CHANGE_METHOD, CHANGE_ESCAPED, CHANGE_UNREAD):
                    found.append(
                        (statement, change._replace(kind=CHANGE_INNER, key=EVERY, what=f"through the copy {name}: {change.what}"))
                    )
        return found

    def _copies(self, file: str, func: ast.AST, nodes: list[ast.AST], holds, held: set[str]) -> list[str]:
        """The names *func* binds to a shallow copy of the object -- ``tmpBuildFileSpec = copy.copy(buildFileSpec)``
        (JobGenerator 1800, pin s), every binding of the name a ``copy.copy`` of a name held (:data:`callfacts.COPIES`).
        A copy is no alias (:meth:`_aliases`): a store into it, or a row it is filled from, rebinds a field of the copy
        alone.  It shares its fields' values with the object, so what changes one of them in place changes the
        object's -- an inner change of the copy; a method run on it, a call it is handed to and a place it is kept,
        any of them (an inner change of every field).  A deep copy shares nothing: none of its changes is the
        object's."""
        found: list[str] = []
        named = {
            one.targets[0].id
            for one in nodes
            if isinstance(one, ast.Assign)
            and isinstance(one.targets[0], ast.Name)
            and _copy_of(self, file, one, holds, held) is not None
        }
        for name in sorted(named):
            sites = [one.site for one in pathcond.bindings(func, name) if not one.nested]
            if sites and all(_copy_of(self, file, site, holds, held) == "copy" for site in sites):
                found.append(name)
        return found

    def _aliases(
        self, file: str, func: ast.AST, nodes: list[ast.AST], holds, bound: tuple
    ) -> set[str]:
        """The names *func* binds to the object: ``j = job``; a library's value it may be, ``x = copy(m)``; a call of
        the corpus returning a parameter it is handed the object as."""
        found: set[str] = set()

        def gives(value: ast.expr) -> bool:
            if _is_object(value, holds) or (
                isinstance(value, ast.Name) and value.id in found
            ):
                return True
            if not isinstance(value, ast.Call):
                return False
            handed = [
                one
                for one in [*value.args, *(keyword.value for keyword in value.keywords)]
                if _is_object(one, holds)
                or (isinstance(one, ast.Name) and one.id in found)
            ]
            if not handed:
                return False
            if isinstance(value.func, ast.Name) and self.types.is_builtin(
                file, func, value.func.id
            ):
                said = callfacts.BUILTIN_FUNCTIONS.get(value.func.id)
                if said is None or said.gives == callfacts.ONE:
                    return True
                default = said.default
                return (
                    default is not None
                    and len(value.args) > default
                    and any(value.args[default] is one for one in handed)
                )
            if (
                isinstance(value.func, (ast.Name, ast.Attribute))
                and self.calls.types.library_class(file, value.func) in callfacts.COPIES
            ):
                # The copy module's functions make a new object (:meth:`_copies`), not the one handed.
                return False
            try:
                placed = self.calls.callees(file, func, value, bound)
            except Exception:  # noqa: BLE001
                return True
            if not placed.targets:
                # A method of the object's own (``m.copy()``) hands back a part or a copy; a library's function
                # handed it may hand it back.
                return not (
                    isinstance(value.func, ast.Attribute)
                    and _is_object(value.func.value, holds)
                )
            for target in placed.targets:
                try:
                    parameters = bind(value, target, placed.on_class)
                except Exception:  # noqa: BLE001
                    return True
                given = {
                    name
                    for name, one in parameters.items()
                    if one is not None and one in handed
                }
                if any(
                    isinstance(back, ast.Name) and back.id in given
                    for back in returns(target.func)
                ):
                    return True
            return False

        grown = True
        while grown:
            grown = False
            for node in nodes:
                targets: list[ast.expr]
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = (
                        list(node.targets)
                        if isinstance(node, ast.Assign)
                        else [node.target]
                    )
                    value = node.value
                elif isinstance(node, ast.NamedExpr):
                    targets, value = [node.target], node.value
                else:
                    continue
                if (
                    value is not None
                    and len(targets) == 1
                    and isinstance(targets[0], ast.Name)
                    and targets[0].id not in found
                    and not holds(targets[0])
                    and gives(value)
                ):
                    found.add(targets[0].id)
                    grown = True
        return found

    def _call_changes(
        self, file: str, func: ast.AST, call: ast.Call, holds, bound: tuple
    ) -> list[ObjectChange]:
        """What *call* may do to the object: a builtin container's method on it, what a definition it is handed to
        or called on does with it, or a change of any key where it is handed where it cannot be followed.  A part of
        it put inside what an argument makes -- ``updateJobs([self.job])`` -- reaches a definition of the corpus in
        an element this reading does not follow, and may change inside.  A part declared a value no change in place
        can touch changes nothing inside (:meth:`_unchanging`)."""
        called = call.func
        line, here = call.lineno, f"{file}:{call.lineno}"
        values = [*call.args, *(keyword.value for keyword in call.keywords)]
        receiver = called.value if isinstance(called, ast.Attribute) else None
        on_object = receiver is not None and _is_object(receiver, holds)
        within = receiver is not None and not on_object and _part_of(receiver, holds)
        handed = [
            one
            for one in values
            if _is_object(one.value if isinstance(one, ast.Starred) else one, holds)
        ]
        parts = [one for one in values if _part_of(one, holds)]
        parts_inside = _parts_inside(values, holds)
        if not (
            on_object
            or within
            or handed
            or parts
            or parts_inside
            or any(_inside(one, holds) for one in values)
        ):
            return []

        def unread(what: str, kind: str = CHANGE_UNREAD) -> list[ObjectChange]:
            return [ObjectChange(file, line, kind, EVERY, what, func=func)]

        if any(_inside(one, holds) for one in values):
            return unread(f"handed inside to {ast.unparse(called)}", CHANGE_ESCAPED)
        if any(isinstance(one, ast.Starred) for one in handed) or any(
            keyword.arg is None and _is_object(keyword.value, holds)
            for keyword in call.keywords
        ):
            return unread(f"handed spread to {ast.unparse(called)}")
        if isinstance(called, ast.Name) and self.types.is_builtin(
            file, func, called.id
        ):
            return _builtin_changes(file, func, call, holds)
        written = callfacts.named_write(call, _me(func))
        if written is not None and written.holder is not None:
            # Read off a class -- ``object.__setattr__(self, name, value)`` -- the object comes first.
            return self._named_change(
                file, func, call, holds, written.holder, written.position, bound
            )
        slot = callfacts.builtin_slot(self.types, file, func, call)
        if slot is not None:
            return _slot_changes(file, func, call, slot, holds)
        try:
            placed = self.calls.callees(file, func, call, bound)
        except Exception:  # noqa: BLE001 -- a placing that fails says nothing
            return unread("not placed")
        if placed.thread or placed.forwarded:
            return unread(placed.unplaced or "run apart")
        if _on_driver(placed):
            return self._driver_changes(file, func, call, handed, parts, holds)
        if on_object and self._reads_row(call, placed, file, func):
            # A spec's row read (callfacts.ROW_READ): every column from the row it is handed, by its name.
            return [
                ObjectChange(
                    file,
                    line,
                    CHANGE_ROW,
                    EVERY,
                    ast.unparse(called),
                    func=func,
                    value=call.args[0],
                )
            ]
        targets = list(placed.targets)
        found: list[ObjectChange] = []
        if not targets or placed.unplaced == UNPLACED_OPEN:
            if isinstance(called, ast.Attribute) and (
                placed.unplaced in _BY_NAME or placed.unplaced == UNPLACED_OPEN
            ):
                if called.attr in _DRIVER and not targets:
                    return self._driver_changes(file, func, call, handed, parts, holds)
                # A builtin container's method by its name (callfacts.ASSUMPTIONS ``builtin_by_name``).
                named = (
                    []
                    if self._outside_receiver(file, func, called.value)
                    or (
                        placed.unplaced in _BY_NAME
                        and called.attr in _CONTAINER_METHODS
                    )
                    else self.methods().get(called.attr, [])
                )
                if not named:
                    found += self._library_changes(
                        file, func, call, placed, on_object, within, handed, holds
                    )
                    if not targets:
                        return found
                targets += named
            elif placed.unplaced in _OUTSIDE:
                return self._library_changes(
                    file, func, call, placed, on_object, within, handed, holds
                )
            else:
                return unread(placed.unplaced or "not placed")
        found += [
            ObjectChange(
                file,
                line,
                CHANGE_INNER,
                _first_step(one, holds),
                f"handed inside to {ast.unparse(called)}",
                func=func,
            )
            for one in parts_inside
            if not self._unchanging(file, func, _as_part(one, holds) or one)
        ]
        for target in targets:
            if not isinstance(target.func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += unread(f"run as {type(target.func).__name__}")
                continue
            try:
                parameters = bind(call, target, placed.on_class)
            except Exception:  # noqa: BLE001
                found += unread("not bound")
                continue
            # A parameter declared a value no change in place can touch -- ``getWorkersForJob(self, PandaID: int)``
            # -- is changed nothing inside by the definition, whatever the argument is declared (:meth:`_takes_a_value`).
            whole = {
                name
                for name, one in parameters.items()
                if one is not None and _is_object(one, holds) and not self._takes_a_value(target, name)
            }
            pieces = [
                (name, one)
                for name, one in parameters.items()
                if one is not None and _part_of(one, holds) and not self._takes_a_value(target, name)
            ]
            # A static or class method called on it, or a method read off its class, is not handed it as its
            # first parameter: what it is handed is bound above.  Nor is a class's __init__ a call builds an object
            # with: its ``self`` is the new one.
            own = (
                _self_parameter(target, placed.on_class)
                if (on_object or within) and not placed.built
                else None
            )
            if own is not None and on_object:
                whole.add(own)
            elif own is not None:
                pieces.append((own, receiver))  # type: ignore[arg-type]
            if whole:
                found += [
                    change._replace(via=(here,) + change.via)
                    for change in self.handed_changes(target, frozenset(whole))
                ]
            for name, one in pieces:
                if not self._unchanging(file, func, _as_part(one, holds) or one) and self.handed_changes(
                    target, frozenset({name})
                ):
                    found.append(
                        ObjectChange(
                            file,
                            line,
                            CHANGE_INNER,
                            _first_step(one, holds),
                            ast.unparse(called),
                            func=func,
                        )
                    )
        return _once(found)

    def _unchanging(self, file: str, func: ast.AST, part: ast.AST) -> bool:
        """Whether *part* is declared a value no change in place can touch -- ``jediTaskID: int | None``, a spec's
        column ``PandaID: SpecColumn[int]`` read through its descriptor (:meth:`Types.states_immutable`) --, on the
        premise that a declaration holds: nothing a call does changes inside it."""
        if not isinstance(part, ast.expr):
            return False
        declared = self.types._annotation_of(file, func, part)
        return declared is not None and self.types.states_immutable(*declared)

    def _takes_a_value(self, target: Target, parameter: str) -> bool:
        """Whether *target* declares its *parameter* a value no change in place can touch -- ``getWorkersForJob(self,
        PandaID: int)`` in ``Watcher.run``, handed ``job.PandaID`` of a ``job`` whose class no declaration says --
        (:meth:`Types.states_immutable`): what the parameter is handed, the definition changes nothing inside and
        sets no attribute of, on the premise that a declaration holds.  A ``*args`` or ``**kwargs`` is not read."""
        args = getattr(target.func, "args", None)
        for one in (*args.posonlyargs, *args.args, *args.kwonlyargs) if args is not None else ():
            if one.arg == parameter:
                return one.annotation is not None and self.types.states_immutable(target.file, one.annotation)
        return False

    def _driver_changes(
        self, file: str, func: ast.AST, call: ast.Call, handed: list, parts: list, holds
    ) -> list[ObjectChange]:
        """The database's driver running a statement on the map it is handed: a store of each key a ``RETURNING ...
        INTO`` names (:func:`sql.written_back`) -- inside each map of the list ``executemany`` is handed, inside the
        part of the object handed --, a change of any key where a statement the call runs is not read, none where
        no statement returns into a bind."""
        if not (handed or parts):
            return []
        keys: Optional[tuple[str, ...]] = None
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            with sql.across_calls(self.calls):
                keys = sql.written_back(func, call)
        if keys == ():
            return []
        line, what = call.lineno, ast.unparse(call.func)
        many = getattr(call.func, "attr", "") == "executemany"
        found: list[ObjectChange] = []
        if handed and keys is None:
            found.append(
                ObjectChange(file, line, CHANGE_UNREAD, EVERY, what, func=func)
            )
        elif handed and many:
            found.append(ObjectChange(file, line, CHANGE_INNER, EVERY, what, func=func))
        elif handed:
            found += [
                ObjectChange(file, line, CHANGE_STORE, repr(key), what, func=func)
                for key in keys or ()
            ]
        found += [
            ObjectChange(
                file, line, CHANGE_INNER, _first_step(one, holds), what, func=func
            )
            for one in parts
        ]
        return found

    def _reads_row(self, call: ast.Call, placed: "Placed", file: str, func: ast.AST) -> bool:
        """Whether *call* hands one row to a spec's row read (:data:`callfacts.ROW_READ`) and lands at nothing
        else: ``datasetSpec.pack(resDs)``.  One the corpus holds and reads as outside it (SpecBase's ``pack``,
        :data:`callfacts.READ_OUTSIDE`) lands nowhere, whatever reason the placing gives, and is a row read where
        every class the receiver can be finds it first in its order: the workflow module's ``step_spec.pack(res)``
        on a ``WFStepSpec()``, not every method named ``pack``."""
        if not (
            isinstance(call.func, ast.Attribute)
            and call.func.attr in callfacts.ROW_READ
            and len(call.args) == 1
            and not isinstance(call.args[0], ast.Starred)
            and not call.keywords
        ):
            return False
        if not placed.targets:
            # SpecBase's class declares the columns, so an order finding its pack first is a spec's.
            classes = self._receiver_classes(file, func, call.func.value)
            return bool(classes) and all(
                self.types.outside_method(where, cls, call.func.attr) for where, cls in classes
            )
        return placed.unplaced != UNPLACED_OPEN and all(
            getattr(target.func, "name", "") in callfacts.ROW_READ
            and target.cls is not None
            and specwrites.is_spec(self.types, target.file, target.cls)
            for target in placed.targets
        )

    def _receiver_classes(self, file: str, func: ast.AST, receiver: ast.expr) -> list[tuple[str, ast.ClassDef]]:
        """Every class of the corpus *receiver* can be, as :meth:`Calls.callees` reads it: those it is declared as and
        their subclasses, else those it is built from where every way of building it is read; none otherwise."""
        try:
            declared = self.types.declared(file, func, receiver)
            if declared is not None:
                return [one for each in declared for one in self.calls.objects_of(each)]
            candidates, opened = self.types.candidates(file, func, receiver)
        except Exception:  # noqa: BLE001 -- a reading that fails says nothing
            return []
        if opened:
            return []
        found = [
            (where, built)
            for where, name in sorted(candidates)
            if where != BUILTIN_CLASS and (built := self.types.class_def(where, name)) is not None
        ]
        return found if len(found) == len(candidates) else []

    def _named_change(
        self,
        file: str,
        func: ast.AST,
        call: ast.Call,
        holds,
        obj: Optional[ast.expr],
        position: int,
        bound: tuple,
    ) -> list[ObjectChange]:
        """``setattr``'s method, ``obj.__setattr__(name, v)``: a store or delete of the attribute named on the
        object; the object, set on another, put in that attribute (:meth:`_stored`)."""
        line, method = call.lineno, call.func.attr  # type: ignore[attr-defined]
        named = call.args[position] if len(call.args) > position else None
        attribute = (
            named.value
            if isinstance(named, ast.Constant) and isinstance(named.value, str)
            else None
        )
        if obj is not None and _is_object(obj, holds):
            key = EVERY if attribute is None else f".{attribute}"
            if method == "__delattr__":
                return [ObjectChange(file, line, CHANGE_DELETE, key, method, func=func)]
            value = call.args[position + 1] if len(call.args) > position + 1 else None
            return [
                ObjectChange(
                    file, line, CHANGE_STORE, key, method, func=func, value=value
                )
            ]
        if any(_is_object(one, holds) for one in call.args[position + 1 :]):
            if attribute is None:
                return [
                    ObjectChange(file, line, CHANGE_ESCAPED, EVERY, method, func=func)
                ]
            return self._stored(file, func, line, obj, attribute, bound, method)
        return []

    def _holds_only(
        self, file: str, func: ast.AST, nodes: list[ast.AST], name: Optional[str]
    ) -> bool:
        """Whether the local *name* holds a container that hands out nothing put in it: every read of it puts in or
        takes out (``varMap[":id"] = v``, ``xs.append(v)``), hands it to the driver, a logger, a builtin holding
        none of it or a library's function (``self.cur.execute(sql, varMap)``, ``json.dumps(xs)``), or reads it
        whole in a test or a text.  Then nothing put in it is changed through it."""
        if name is None or not _bound_here(func, name):
            return False
        key = (file, id(func), name)
        held = self.holders.get(key)
        if held is None:
            held = self.holders[key] = (
                func,
                all(
                    self._puts_or_reads(file, node)
                    for node in nodes
                    if isinstance(node, ast.Name) and node.id == name
                ),
            )
        return held[1]

    def _puts_or_reads(self, file: str, node: ast.Name) -> bool:
        if isinstance(node.ctx, ast.Store):
            return True
        parent = getattr(node, "parent", None)
        if isinstance(parent, ast.Subscript) and parent.value is node:
            return isinstance(parent.ctx, (ast.Store, ast.Del))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            call = getattr(parent, "parent", None)
            return (
                parent.attr in _PUTTING
                and isinstance(call, ast.Call)
                and call.func is parent
                and isinstance(getattr(call, "parent", None), ast.Expr)
            )
        if isinstance(parent, ast.keyword):
            parent = getattr(parent, "parent", None)
        if isinstance(parent, ast.Call) and parent.func is not node:
            called = parent.func
            if isinstance(called, ast.Attribute):
                return (
                    called.attr in _DRIVER
                    or called.attr in callfacts.LOG_METHODS
                    or (
                        isinstance(called.value, ast.Name)
                        and called.value.id in self.types.imports(file)
                    )
                )
            said = (
                callfacts.BUILTIN_FUNCTIONS.get(called.id)
                if isinstance(called, ast.Name)
                else None
            )
            return said is not None and said.gives in callfacts.HOLDING_NONE
        return isinstance(parent, _READ_ONLY)

    def _library_changes(
        self,
        file: str,
        func: ast.AST,
        call: ast.Call,
        placed: "Placed",
        on_object: bool,
        within: bool,
        handed: list,
        holds,
    ) -> list[ObjectChange]:
        """A function or method outside the corpus: a builtin container's method changing the object it is called
        on (or a part of it) says so; one handed the object changes no item of it, but may keep it, as
        :func:`callfacts.meaning` says (:func:`_puts_it`) -- where that says nothing, a method keeps it, save a
        logger's and a module's function."""
        called = call.func
        found: list[ObjectChange] = []
        if isinstance(called, ast.Attribute) and (on_object or within):
            try:
                library = self.types.library_classes(file, func, called.value)
            except Exception:  # noqa: BLE001 -- a reading that fails says nothing
                library = None
            found += _container_changes(
                file,
                func,
                call,
                None if on_object else _first_step(called.value, holds),
                callfacts.library_method(library, called.attr),
                deep=not on_object and not _one_below(called.value, holds),
            )
        if not (handed and isinstance(called, ast.Attribute) and not on_object):
            return found
        kept = _puts_it(
            callfacts.meaning(self.calls, file, func, call, placed),
            call,
            lambda one: _is_object(one, holds),
        )
        if kept is None:
            kept = called.attr not in callfacts.LOG_METHODS and not (
                isinstance(called.value, ast.Name)
                and called.value.id in self.types.imports(file)
            )
        if kept and not (
            called.attr in _PUTTING
            and self._holds_only(
                file, func, list(own_nodes(func)), _root_name(called.value)
            )
        ):
            found.append(
                ObjectChange(
                    file,
                    call.lineno,
                    CHANGE_ESCAPED,
                    EVERY,
                    f"kept by {ast.unparse(called)}",
                    func=func,
                )
            )
        return found

    def handed_changes(
        self, target: Target, names: frozenset[str]
    ) -> list[ObjectChange]:
        """Each place a definition run with *names* holding the object may change it, in all it runs."""
        # Reached again on its own way, it adds nothing new (:class:`lowlink.Lowlink`).
        return self.lowlink.read(
            self.handed_to,
            (_key(target), names),
            lambda: (
                target.func,
                _once(
                    [
                        change
                        for _statement, change in self.own_changes(
                            target.file, target.func, names, None, target.bound
                        )
                    ]
                ),
            ),
            again=(target.func, []),
        )[1]

    def _stored(
        self,
        file: str,
        func: ast.AST,
        line: int,
        holder: Optional[ast.expr],
        attribute: str,
        bound: tuple,
        what: str,
    ) -> list[ObjectChange]:
        """The object, put at *line* of *func* into the attribute *attribute* of what *holder* is there: each place
        the corpus may change in place what that field holds on an object of *holder*'s classes (:meth:`by_field`),
        the store on the way; where those classes are not known, the object escapes -- the attribute's name says no
        object.  *bound*: the classes ``self`` can be in *func*."""
        classes = self.holder_classes(file, func, holder, bound) if holder is not None else ()
        if not classes:
            return [ObjectChange(file, line, CHANGE_ESCAPED, EVERY, what, func=func)]
        here = f"{file}:{line}"
        return [
            change._replace(via=(here,) + change.via)
            for change in self.by_field((attribute, self.family(classes)))
        ]

    def holder_classes(
        self, file: str, func: ast.AST, holder: ast.expr, bound: tuple
    ) -> tuple[tuple[str, ast.ClassDef], ...]:
        """The classes *holder*, read in *func* of *file*, can be an object of: ``self``'s -- *bound*, else the
        class of the method (:meth:`Types.method_class`) --, or what it is declared (:meth:`Types.declared`); none
        where it is not known."""
        if isinstance(holder, ast.Name) and holder.id == "self":
            if bound:
                return tuple(bound)
            owner = self.types.method_class(file, func)
            return (owner,) if owner is not None else ()
        return tuple(self.types.declared(file, func, holder, bound=bound) or ())

    def family(
        self, classes: tuple[tuple[str, ast.ClassDef], ...]
    ) -> frozenset[tuple[str, int]]:
        """Each class, by ``(file, line)``, whose methods and declared objects may reach an object of one of
        *classes*: each, its bases (:meth:`Types.lineage`) and its subclasses (:meth:`Calls.subclasses`)."""
        return frozenset(
            (where, one.lineno)
            for file, cls in classes
            for where, one in (*self.types.lineage(file, cls), *self.calls.subclasses(file, cls))
        )

    def by_field(self, field: _Field) -> list[ObjectChange]:
        """Each place the corpus may change in place what *field* holds -- its attribute on an object of its classes:
        ``self`` in a method of one, or an expression declared one -- in every definition reading an attribute of
        that name.  An object of another class, or one whose class is not said, is not taken for it."""
        # Reached again on its own way, it adds nothing new (:class:`lowlink.Lowlink`).
        return self.lowlink.read(self.named, field, lambda: self._by_field(field), again=[])

    def _by_field(self, field: _Field) -> list[ObjectChange]:
        found: list[ObjectChange] = []
        for target in self.attributes().get(field[0], ()):
            found += [
                change
                for _statement, change in self.own_changes(
                    target.file,
                    target.func,
                    frozenset(),
                    field,
                    target.bound,
                )
            ]
        return _once(found)

    def attributes(self) -> dict[str, list[Target]]:
        """Every definition of the corpus by the attribute names its own body reads or writes."""
        if self._attributes is None:
            self._attributes = {}
            for targets in (*self.methods().values(), *self.functions().values()):
                for target in targets:
                    for name in {
                        node.attr
                        for node in own_nodes(target.func)
                        if isinstance(node, ast.Attribute)
                    }:
                        self._attributes.setdefault(name, []).append(target)
        return self._attributes


#: The nodes :meth:`_Reading._own_changes` reads a change at, and the definitions it reads an escape into.
_CHANGING = (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete, ast.Call, ast.Yield, ast.YieldFrom, ast.Lambda)
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _words(node: ast.AST) -> frozenset[str]:
    """Each name *node* spells anywhere in it, and each attribute as ``.attr``."""
    return frozenset(
        one.id if isinstance(one, ast.Name) else "." + one.attr
        for one in ast.walk(node)
        if isinstance(one, (ast.Name, ast.Attribute))
    )


def _spelled(func: ast.AST) -> dict[int, frozenset[str]]:
    """:func:`_words` of each node of *func*'s own body :meth:`_Reading._own_changes` reads, by its id: read once for
    each function, where the reading asked each of them again for every object it followed there -- 2 million calls
    a build, nearly all handed nothing it held."""
    return derived(
        func,
        "_change_words",
        lambda: {id(node): _words(node) for node in own_nodes(func) if isinstance(node, _CHANGING)},
    )


def _spelled_in(inner: ast.AST) -> frozenset[str]:
    """:func:`_words` of a definition nested in a function, held on it."""
    return derived(inner, "_change_words_in", lambda: _words(inner))


def _on_driver(placed: "Placed") -> bool:
    """Whether every definition the call is placed at is a method of the driver's wrappers
    (:data:`callfacts.DRIVER_CLASSES`): a leaf, read at the call as the driver's, not through its body."""
    return bool(placed.targets) and all(
        target.cls is not None and target.cls.name in callfacts.DRIVER_CLASSES
        for target in placed.targets
    )


def _puts_it(meant: callfacts.Meaning, call: ast.Call, holds) -> Optional[bool]:
    """Whether the method *meant* reads puts into its object one of what *call* hands it that *holds* says may be
    the object (:func:`callfacts.put_arguments`): a library object's puts all, a logger's, another system's
    client's and a text's none, a builtin container's what its type says; ``None`` where *meant* says nothing."""
    if meant.method is None:
        return None
    return any(
        holds(value) for value, *_rest in callfacts.put_arguments(meant.method, call)
    )


def _me(func: ast.AST) -> Optional[str]:
    """*func*'s first positional parameter: the object ``super().__setattr__`` writes in a method."""
    arguments = getattr(func, "args", None)
    positional = (
        [*arguments.posonlyargs, *arguments.args] if arguments is not None else []
    )
    return positional[0].arg if positional else None


def _root_name(node: ast.AST) -> Optional[str]:
    """``varMap`` of ``varMap[":id"]``, of ``self.x`` none: the local a store or a method lands on."""
    while isinstance(node, (ast.Subscript, ast.Attribute)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _bound_here(func: ast.AST, name: str) -> bool:
    return any(not one.nested for one in pathcond.bindings(func, name))


def _once(found: list[ObjectChange]) -> list[ObjectChange]:
    """Each change once: a place reached by several ways of calls is said with the first."""
    seen: set[tuple] = set()
    kept: list[ObjectChange] = []
    for one in found:
        mark = (one.file, one.line, one.kind, one.key, one.what)
        if mark not in seen:
            seen.add(mark)
            kept.append(one)
    return kept


def _statement(node: ast.AST) -> Optional[ast.stmt]:
    here: Optional[ast.AST] = node
    while here is not None and not isinstance(here, ast.stmt):
        here = getattr(here, "parent", None)
    return here


def _copy_of(reading: "_Reading", file: str, node: ast.AST, holds, held: set[str]) -> Optional[str]:
    """``copy`` / ``deepcopy`` where *node* binds one name to that copy-module function's copy of the object (an
    argument *holds* or a name in *held*); None otherwise."""
    if not (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, (ast.Name, ast.Attribute))
        and len(node.value.args) == 1
    ):
        return None
    library = reading.calls.types.library_class(file, node.value.func)
    if library not in callfacts.COPIES:
        return None
    handed = node.value.args[0]
    if not (holds(handed) or (isinstance(handed, ast.Name) and handed.id in held)):
        return None
    return library[1] if library is not None else None


def _flat_targets(
    targets: list[ast.expr], value: Optional[ast.expr] = None
) -> list[tuple[ast.expr, Optional[ast.expr], str]]:
    """Each target, with what it is given where that is said: *value* and the step from it to the target's part.  A
    target written alone takes *value* itself; one of a tuple's the element at its place -- a literal's own element,
    else *value* stepped by its index: ``(original_task_spec.userName,) = tmp_res`` stores ``tmp_res`` ``[0]``, the
    first column of the row fetched (task_complex_module.py 2272), counted from the end after a starred target.  A
    starred target, which takes a list of several, is given nothing said."""
    found: list[tuple[ast.expr, Optional[ast.expr], str]] = []
    for target in targets:
        found += _given(target, value, "")
    return found


def _given(target: ast.expr, value: Optional[ast.expr], step: str) -> list[tuple[ast.expr, Optional[ast.expr], str]]:
    """:func:`_flat_targets` of one target given *value* stepped by *step*."""
    if isinstance(target, ast.Starred):
        return [(one, None, "") for one, _value, _step in _given(target.value, None, "")]
    if not isinstance(target, (ast.Tuple, ast.List)):
        return [(target, value, step)]
    parts = list(target.elts)
    starred = next((index for index, one in enumerate(parts) if isinstance(one, ast.Starred)), None)
    literal = (
        isinstance(value, (ast.Tuple, ast.List))
        and not step
        and starred is None
        and len(value.elts) == len(parts)
        and not any(isinstance(one, ast.Starred) for one in value.elts)
    )
    found: list[tuple[ast.expr, Optional[ast.expr], str]] = []
    for index, one in enumerate(parts):
        if literal:
            found += _given(one, cast("ast.Tuple", value).elts[index], "")
        elif value is None or isinstance(one, ast.Starred):
            found += _given(one, None, "")
        else:
            place = index - len(parts) if starred is not None and index > starred else index
            found += _given(one, value, f"{step}[{place}]")
    return found


def _step(node: ast.AST) -> str:
    """The item or attribute *node* reads off its value: ``'transPath'``, ``.status``; :data:`EVERY` for an item
    computed."""
    if isinstance(node, ast.Attribute):
        return f".{node.attr}"
    index = getattr(node, "slice", None)
    return repr(index.value) if isinstance(index, ast.Constant) else EVERY


def _target_change(
    file: str,
    func: ast.AST,
    statement: ast.stmt,
    target: ast.expr,
    given: Optional[ast.expr],
    step: str,
    holds,
) -> Optional[ObjectChange]:
    """A store or delete of *target* on the object or on a part of it; a store's value *given* stepped by *step*
    (:func:`_flat_targets`)."""
    here: ast.expr = target
    while (
        isinstance(here, (ast.Subscript, ast.Attribute))
        and not holds(here.value)
        and _as_part(here.value, holds) is None
    ):
        here = here.value
    if not isinstance(here, (ast.Subscript, ast.Attribute)) or holds(here):
        return None
    part = _as_part(here.value, holds)
    if part is not None:
        # Through a name bound to a part: inside that part, as ``impl.taskSpec.status = ...`` is.
        under = _item_under(statement, target, here.value) if _one_below(here.value, holds) else None
        return ObjectChange(
            file,
            statement.lineno,
            CHANGE_INNER,
            _part_step(part, holds),
            ast.unparse(target),
            func=func,
            key_value=under,
        )
    key, line = _step(here), statement.lineno
    if here is not target:
        return ObjectChange(
            file, line, CHANGE_INNER, key, ast.unparse(target), func=func, key_value=_item_under(statement, target, here)
        )
    spelled = _key_text(here)
    if isinstance(statement, ast.Delete):
        return ObjectChange(file, line, CHANGE_DELETE, key, func=func, key_text=spelled)
    under = here.slice if isinstance(here, ast.Subscript) and not isinstance(here.slice, ast.Slice) else None
    if isinstance(statement, ast.AugAssign):
        return ObjectChange(file, line, CHANGE_STORE, key, "computed", func=func, key_text=spelled, key_value=under)
    return ObjectChange(
        file, line, CHANGE_STORE, key, func=func, value=given, key_text=spelled, key_value=under, element=step
    )


def _item_under(statement: ast.stmt, target: ast.expr, part: ast.expr) -> Optional[ast.expr]:
    """The key of the item *statement* stores right inside *part*, a part of the object: ``idx`` of
    ``lfnMap[datasetID][idx] = []`` inside ``lfnMap[datasetID]`` -- a key put into the part, read as a put's
    (:attr:`ObjectChange.key_value`).  ``None`` for a delete, a slice, an attribute, a store deeper inside."""
    if isinstance(statement, ast.Delete) or not isinstance(target, ast.Subscript) or target.value is not part:
        return None
    return None if isinstance(target.slice, ast.Slice) else target.slice


def _one_below(value: ast.AST, holds) -> bool:
    """Whether *value* is a part of the object one step down -- ``m[k]``, ``m.x``, a name bound to one --, not a part
    of a part (``m[k][j]``)."""
    part = _as_part(value, holds)
    if part is not None:
        named = _named_read(part)
        if named is not None and named[1] is not None and holds(named[0]):
            return True
        value = part
    return isinstance(value, (ast.Subscript, ast.Attribute)) and bool(holds(value.value))


def _key_text(node: ast.expr) -> str:
    """A subscript's key as spelled where it is not a literal (:attr:`ObjectChange.key_text`); empty otherwise."""
    index = getattr(node, "slice", None) if isinstance(node, ast.Subscript) else None
    return "" if index is None or isinstance(index, ast.Constant) else ast.unparse(index)


def _is_object(value: Optional[ast.AST], holds) -> bool:
    """Whether *value* may be the object itself: a name holding it, ``a or b`` of one."""
    if value is None:
        return False
    if holds(value):
        return True
    if isinstance(value, ast.BoolOp):
        return any(_is_object(one, holds) for one in value.values)
    if isinstance(value, ast.IfExp):
        return _is_object(value.body, holds) or _is_object(value.orelse, holds)
    if isinstance(value, ast.NamedExpr):
        return _is_object(value.value, holds)
    return False


def _part_of(value: ast.AST, holds) -> bool:
    """Whether *value* is an item or attribute of the object, read: ``m["sub"]``, ``m.x.y``; a name bound once to
    one (:class:`_Holds`), or a part of what it holds."""
    if _as_part(value, holds) is not None:
        return True
    if not isinstance(value, (ast.Subscript, ast.Attribute)) or holds(value):
        return False
    here: ast.AST = value
    while isinstance(here, (ast.Subscript, ast.Attribute)):
        if holds(here.value) or _as_part(here.value, holds) is not None:
            return True
        here = here.value
    return False


def _first_step(value: ast.AST, holds) -> str:
    here = value
    while (
        (part := _as_part(here, holds)) is None
        and isinstance(here, (ast.Subscript, ast.Attribute))
        and not holds(here.value)
    ):
        here = here.value
    return _step(here) if part is None else _part_step(part, holds)


class _Holds:
    """What a reading holds -- *test*: the object by a name, or a field of a name -- with *parts*, the names bound
    once to a part of it (:func:`_part_aliases`), each read as that part where it is: ``tmpTaskSpec.status = ...``
    after ``tmpTaskSpec = impl.taskSpec`` changes inside ``.taskSpec``, as ``impl.taskSpec.status = ...`` does, and
    ``tmpTaskSpec`` handed on is ``impl.taskSpec`` handed on.  Where the name's object goes -- stored, put in a
    container, handed back -- is where the part goes, as for the part itself: not a change of the object."""

    def __init__(self, test: Callable[[ast.AST], bool], parts: dict[str, ast.expr]) -> None:
        self.test = test
        self.parts = parts

    def __call__(self, expression: ast.AST) -> bool:
        return self.test(expression)


def _as_part(expression: ast.AST, holds) -> Optional[ast.expr]:
    """The part of the object *expression* is read as, where it is a name bound once to one (:class:`_Holds`)."""
    parts: Optional[dict[str, ast.expr]] = getattr(holds, "parts", None)
    if parts and isinstance(expression, ast.Name):
        return parts.get(expression.id)
    return None


def _part_aliases(func: ast.AST, nodes: list[ast.AST], holds) -> list[tuple[str, ast.expr]]:
    """The names *func* binds, once and nowhere else, to a part of the object: ``tmpTaskSpec = impl.taskSpec``, or an
    attribute read off it by a name written (:func:`_named_read`), ``k = getattr(self, "job")``."""
    found: list[tuple[str, ast.expr]] = []
    for node in nodes:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            continue
        value = node.value
        named = _named_read(value)
        if not (_part_of(value, holds) or (named is not None and named[1] is not None and holds(named[0]))):
            continue
        name = node.targets[0].id
        if len(pathcond.bindings(func, name)) == 1:  # type: ignore[arg-type]
            found.append((name, value))
    return found


def _part_step(part: ast.expr, holds) -> str:
    """The first step from the object to *part*: ``.taskSpec``; ``.job`` for ``getattr(self, "job")``."""
    named = _named_read(part)
    if named is not None and named[1] is not None and holds(named[0]):
        return f".{named[1]}"
    return _first_step(part, holds)


#: The builtin containers' methods that put in or take out and hand back nothing of what they hold.
_PUTTING = frozenset(
    {"append", "extend", "insert", "update", "add", "discard", "remove", "clear"}
)
#: The builtin containers' methods by their names: what a method of a receiver of no known class is
#: (:data:`callfacts.ASSUMPTIONS` ``builtin_by_name``).
_CONTAINER_METHODS = frozenset(name for _kind, name in callfacts.BUILTIN_METHODS)
#: Where an object read is put in another: a container's element, a comprehension's.
_HOLDERS = (
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.ListComp,
    ast.SetComp,
    ast.GeneratorExp,
    ast.DictComp,
)


def _inside(value: ast.AST, holds) -> bool:
    """Whether the object is put inside what *value* makes: ``[m]``, ``{"k": m}``."""
    return any(
        holds(one) and isinstance(getattr(one, "parent", None), _HOLDERS)
        for one in ast.walk(value)
    )


def _parts_inside(values: list[ast.expr], holds) -> list[ast.AST]:
    """The parts of the object put inside what *values* make: ``self.job`` in ``[self.job]``."""
    return [
        one
        for value in values
        for one in ast.walk(value)
        if isinstance(getattr(one, "parent", None), _HOLDERS) and _part_of(one, holds)
    ]


def _slot_changes(
    file: str, func: ast.AST, call: ast.Call, slot: callfacts.Slot, holds
) -> list[ObjectChange]:
    """What a builtin class's method read off the class does to the object (:func:`callfacts.builtin_slot`): the
    builtin's own runs, no method of the corpus of the name -- ``object.__getattribute__(self, "PandaID")`` in
    ``JobSpec.addFile`` keeps nothing, where ``ConBridge.__getattribute__``, read by its name, kept the job.  One that
    takes the object it runs on first and may change it (``dict.__setitem__(self, item, entry)``) changes that
    argument as a builtin container's method changes the object it is called on -- a part of it inside -- and keeps
    what else it is handed; any other changes nothing it is handed."""
    if not slot.changes:
        return []
    what = f"{slot.cls}.{slot.name}"
    first = call.args[0] if call.args else None
    rest = [*call.args[1:], *(keyword.value for keyword in call.keywords)]
    found: list[ObjectChange] = []
    if first is not None and _is_object(first, holds):
        found.append(ObjectChange(file, call.lineno, CHANGE_METHOD, EVERY, what, func=func))
    elif first is not None and _part_of(first, holds):
        found.append(ObjectChange(file, call.lineno, CHANGE_INNER, _first_step(first, holds), what, func=func))
    if any(_is_object(one, holds) for one in rest):
        found.append(ObjectChange(file, call.lineno, CHANGE_ESCAPED, EVERY, f"kept by {what}", func=func))
    return found


def _builtin_changes(
    file: str, func: ast.AST, call: ast.Call, holds
) -> list[ObjectChange]:
    """A builtin function reads, copies, counts or calls with what it is handed: a change only where it writes an
    attribute by the name it is handed (``setattr``, ``delattr``) or hands back what holds them all (``vars``)."""
    name = call.func.id  # type: ignore[attr-defined]
    written = callfacts.named_write(call)
    if (
        written is not None
        and written.holder is not None
        and _is_object(written.holder, holds)
    ):
        named = written.name
        key = (
            f".{named.value}"
            if isinstance(named, ast.Constant) and isinstance(named.value, str)
            else EVERY
        )
        if written.value is not None:
            return [
                ObjectChange(
                    file,
                    call.lineno,
                    CHANGE_STORE,
                    key,
                    name,
                    func=func,
                    value=written.value,
                )
            ]
        return [ObjectChange(file, call.lineno, CHANGE_DELETE, key, name, func=func)]
    if name == _VARS and any(_is_object(one, holds) for one in call.args):
        return [ObjectChange(file, call.lineno, CHANGE_UNREAD, EVERY, name, func=func)]
    return []


def _container_changes(
    file: str,
    func: ast.AST,
    call: ast.Call,
    inner: Optional[str],
    library: Optional[callfacts.Method] = None,
    deep: bool = False,
) -> list[ObjectChange]:
    """A container's method changing its receiver: a builtin's (:data:`callfacts.BUILTIN_METHODS`, by its name), or
    one outside the corpus *library* says (:data:`callfacts.LIBRARY_METHODS`).  By the key where it names one --
    ``pop`` and ``setdefault`` of a literal, ``update`` of a dict literal and keywords -- else of any key; with what
    it puts where one argument is put as an element or as its elements (``append(v)``, ``extend(vs)``,
    ``WeightedLists.add(weight, list_data)``); on a part of the object (*inner*, its step), a change inside it, with
    what it puts there where it puts one argument so -- but on a part of a part (*deep*: ``lfnMap[d][idx].append(x)``
    puts x into ``lfnMap[d][idx]``, not into ``lfnMap[d]``), no value.  Another method changes nothing."""
    method = call.func.attr  # type: ignore[attr-defined]
    said = library or callfacts.by_name(method)
    if said is None or not said.changes:
        return []
    line = call.lineno
    put = _put_value(said, call)
    if inner is not None:
        # What a part's method puts is read as a put's is: ``return_map[k].append(x)`` puts x into the part.
        if put is not None and not deep:
            return [ObjectChange(file, line, CHANGE_INNER, inner, method, func=func, value=put[0], element=put[1])]
        return [ObjectChange(file, line, CHANGE_INNER, inner, method, func=func)]
    if put is not None:
        return [ObjectChange(file, line, CHANGE_METHOD, EVERY, method, func=func, value=put[0], element=put[1])]
    first = call.args[0] if call.args else None
    if (
        method in ("pop", "setdefault")
        and isinstance(first, ast.Constant)
        and isinstance(first.value, str)
    ):
        value = call.args[1] if method == "setdefault" and len(call.args) > 1 else None
        return [
            ObjectChange(
                file,
                line,
                CHANGE_METHOD,
                repr(first.value),
                method,
                func=func,
                value=value,
                key_value=first if method == "setdefault" else None,
            )
        ]
    if (
        method == "update"
        and (first is None or isinstance(first, ast.Dict))
        and len(call.args) <= 1
    ):
        pairs = (
            list(zip(first.keys, first.values, strict=True))
            if first is not None
            else []
        )
        found = [
            ObjectChange(
                file,
                line,
                CHANGE_METHOD,
                repr(key.value) if isinstance(key, ast.Constant) else EVERY,
                method,
                func=func,
                value=item,
                key_value=key,
            )
            for key, item in pairs
        ]
        found += [
            ObjectChange(
                file,
                line,
                CHANGE_METHOD,
                repr(keyword.arg),
                method,
                func=func,
                value=keyword.value,
            )
            for keyword in call.keywords
            if keyword.arg is not None
        ]
        return found or [
            ObjectChange(file, line, CHANGE_METHOD, EVERY, method, func=func)
        ]
    spelled = ast.unparse(first) if method in ("pop", "setdefault") and first is not None else ""
    under = first if method == "setdefault" else None
    return [ObjectChange(file, line, CHANGE_METHOD, EVERY, method, func=func, key_text=spelled, key_value=under)]


def _put_value(said: callfacts.Method, call: ast.Call) -> Optional[tuple[ast.expr, str]]:
    """What *call* of a method *said* puts, where it puts one argument as an element (``""``) or as its elements
    (``[*]``) and nothing else: ``None`` where it hands a ``*`` or ``**`` argument or puts under a key, a merge or
    several arguments."""
    if any(isinstance(one, ast.Starred) for one in call.args) or any(one.arg is None for one in call.keywords):
        return None
    puts = callfacts.put_arguments(said, call)
    if len(puts) != 1 or puts[0][1].into not in (callfacts.ELEMENT, callfacts.ELEMENTS):
        return None
    value, put, _key, _keyword = puts[0]
    return value, "[*]" if put.into == callfacts.ELEMENTS else ""


def _is_setter(decorator: ast.expr) -> bool:
    return isinstance(decorator, ast.Attribute) and decorator.attr in (
        "setter",
        "deleter",
    )


def _enclosing_definition(node: ast.AST) -> Optional[ast.AST]:
    here = getattr(node, "parent", None)
    while here is not None and not isinstance(
        here, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)
    ):
        here = getattr(here, "parent", None)
    return here


def _changed_through(node: ast.Attribute) -> bool:
    """Whether ``x.__dict__`` is changed where it is read: an item stored in it, or a method changing a dict called
    on it (:data:`callfacts.BUILTIN_METHODS`)."""
    parent = getattr(node, "parent", None)
    if isinstance(parent, ast.Subscript) and parent.value is node:
        return isinstance(parent.ctx, (ast.Store, ast.Del))
    if isinstance(parent, ast.Attribute) and parent.value is node:
        method = callfacts.BUILTIN_METHODS.get(("dict", parent.attr))
        return method is None or method.changes
    return False


def _self_parameter(target: Target, on_class: bool) -> Optional[str]:
    """The parameter a method called on an object is handed it as: its first, unless it is a static or a class
    method, or read off the class (then the object is an argument, which :func:`calls.bind` binds)."""
    func = target.func
    if (
        target.cls is None
        or on_class
        or not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef))
    ):
        return None
    decorators = {
        getattr(one, "id", getattr(one, "attr", "")) for one in func.decorator_list
    }
    if decorators & {"staticmethod", "classmethod"}:
        return None
    positional = [*func.args.posonlyargs, *func.args.args]
    return positional[0].arg if positional else None


def _loses(name: ast.Name, held: dict[str, tuple[str, ...]]) -> bool:
    """Whether this read of a name holding the object -- or of an attribute on the way from it to the value -- puts
    the object where the reading loses it: anywhere but an attribute read off it, a call it is handed to or made on,
    a name bound to it, a test or a text."""
    here: ast.expr = name
    rest = held[name.id]
    parent = getattr(here, "parent", None)
    while len(rest) > 1 and isinstance(parent, (ast.Attribute, ast.Call)) and (
        (isinstance(parent, ast.Attribute) and parent.value is here and parent.attr == rest[0])
        or _named_read(parent) == (here, rest[0])
    ):
        here, rest = parent, rest[1:]
        parent = getattr(here, "parent", None)
    if isinstance(parent, ast.Attribute) and parent.value is here:
        return False
    if isinstance(parent, ast.Call) and any(one is here for one in parent.args):
        return False
    if isinstance(parent, ast.keyword) and parent.arg is not None:
        return False
    if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is here:
        return False
    if (
        isinstance(parent, ast.Subscript)
        and parent.value is here
        and isinstance(parent.ctx, ast.Load)
    ):
        return False
    if isinstance(parent, (ast.BoolOp, ast.IfExp)):
        return not _only_tested(parent)
    return not isinstance(parent, _READ_ONLY)


def _only_tested(node: ast.expr) -> bool:
    """Whether ``a or b`` here is only tested, its value taken by nothing."""
    parent = getattr(node, "parent", None)
    if isinstance(parent, (ast.BoolOp, ast.IfExp)):
        return _only_tested(parent)
    return isinstance(parent, _TESTS)
