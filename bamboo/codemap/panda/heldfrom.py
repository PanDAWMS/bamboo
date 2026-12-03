"""What a name a guard reads holds, way by way, read back across calls: :class:`GuardFrom` and :class:`ParameterFrom`;
what each write gives a column a guard's way ends at, read the same way: :class:`SetFrom`; and what the object an
arm writes, and the value a passthrough arm hands on, hold: :class:`WriteFrom`.

A reader deciding a junction's arm with a run's values -- the querier's H3, reading ``'reqID' in taskParamMap``
in the rows it has -- needs to know what the name *is*: here the task's ``JEDI_TaskParams.taskParams``, decoded.
:func:`pathcond.held_at` answers within one function; this reads on, one way per binding that can reach the read,
the parts the map already has put together:

- **a local**: each binding :func:`pathcond.held_at` says reaches the read is a way, its value read the same way;
- **a parameter**: the function's own ends the way (kind ``parameter``) and is read once, in a
  :class:`ParameterFrom`: each call :meth:`Calls.callers` places at the function, its argument read in the caller;
- **a call's value**: each return of each function :meth:`Calls.callees` places the call at, the callee's
  parameters read back at the call -- not at every caller of the callee -- and the call on the way (*route*);
- **a call outside the corpus** handed one positional argument (``json.loads(inputStr, object_hook=...)``) is gone
  through and named (*through*), with what its value is of the argument as :mod:`callfacts` says it (decoded, a
  copy, the same value as another type ...) and the corpus's functions a JSON maker is handed to make it with; a
  literal one of the standard functions :func:`evaluate.run` runs raises on there (``json.loads('')``,
  ``int(None)``) goes no further: a stop (``raises``), not a way;
- **an item or attribute**: its root's ways, with the step (*steps*): ``taskParamMap["tgtNumEventsPerJob"]`` is an
  item of the decoded task parameters, not the parameters;
- the ends: the function's own statement's rows (:class:`sqlwrite._Filled`, with the column), asked first of any
  value that is not a name, and of a name a fetch binds where the name is read (the rows are seeded after the
  statement); a literal; a field of ``self`` -- not one the function calls the database on: a loop over
  ``self.cur`` gives the statement's rows; an object a corpus class builds; a module's name; a call not read; a
  value not followed.  Where a way cannot be read on, a stop (:class:`KeyStop`).

A way's end says what the value was, not what was done to it on the way: ``AtlasAnalTaskRefiner.extractCommon``
stores ``taskParamMap["transPath"]`` before it hands the map to the base's guard ``'transPath' in taskParamMap``.
So each function a way passes is asked what may change the object in place there, after the name is bound and
before it is read or handed on (:func:`changes.object_changes`), and the way names each such place (*changes*),
what a store stores read as a way is.

A way is read in the order it is met going back from the read; *route*, *through* and *changes* are kept in the
order the value went, as :attr:`KeySource.via` is.

What a guard read may be written back: a :class:`SetFrom` is read the same way, for each write of a column a
guard's way ends at.  Where the two ways end at one statement's rows and column, the guard's way says what may change
the object after the read and before the write (:attr:`HeldSource.after`): each way's calls down from the function
both are on, the deepest -- in the guard's function from the read and in each caller between from its call, to their
ends; in that function between its two calls -- each change with the writes it can run before.  The object is the
way's: in the guard's function the parameter the way ends at, and the guard's name where its value is the object or
a part of it reached by items and attributes, not one built of its parts; a column's value no way decodes is not
changed in place, and its changes are not read.
"""

from __future__ import annotations

import ast
import collections
import itertools
import re
import weakref
from typing import Any, Callable, Iterable, NamedTuple, Optional, Sequence

from bamboo.codemap import callfacts, evaluate, pathcond, values
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import (
    Calls,
    CallSite,
    Target,
    _rebinds,
    bind,
    def_name,
    keyed_setattr,
    own_nodes,
    returns,
    spells,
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
    EXIT_BREAK,
    EXIT_CONTINUE,
    EXIT_RAISE,
    EXIT_RETURN,
    FIELD_ANNOTATED,
    FIELD_ASSIGN,
    FIELD_AUGMENTED,
    FIELD_CLASS,
    FIELD_ROW,
    FIELD_SETATTR,
    HOLE_ROW_ANOTHER,
    HOLE_ROW_OWN,
    HOLE_VALUE_HELD,
    HOLE_VALUE_READ,
    KEY_ATTRIBUTE,
    KEY_CALL,
    KEY_COLUMN_TEXTS,
    KEY_CONSTANT,
    KEY_CONTAINER,
    KEY_DATABASE,
    KEY_GLOBAL,
    KEY_OBJECT,
    KEY_PARAMETER,
    KEY_PROCESS_FIELD,
    KEY_ROWS,
    KEY_SELF_FIELD,
    KEY_SEQUENCE,
    KEY_UNKNOWN,
    ROUTE_KEY_CALL_UNREAD,
    ROUTE_KEY_NO_ELEMENT,
    ROUTE_KEY_NO_HOP,
    ROUTE_KEY_NO_ITEM,
    ROUTE_KEY_NOT_HANDED,
    THROUGH_ADDED,
    THROUGH_COMPUTED,
    THROUGH_CONVERTED,
    THROUGH_COPY,
    THROUGH_DECODED,
    THROUGH_PART,
    THROUGH_TEXT,
    THROUGH_UNKNOWN,
    UNTOUCHED_FILLED,
    UNTOUCHED_MADE,
    VALUE_TEXT_CUT,
    WRITE_INPUT,
    WRITE_OBJECT,
    WRITE_VALUE,
    AfterChange,
    EnteredFrom,
    FieldBinding,
    FieldFrom,
    GuardFrom,
    HeldChange,
    HeldKeyed,
    HeldPrinted,
    HeldSource,
    HeldThrough,
    HoleRow,
    JunctionNode,
    KeptPrinted,
    KeyFrom,
    KeySource,
    KeyStop,
    MapFragment,
    ParameterFrom,
    ReadSiteNode,
    RouteKey,
    RouteRun,
    RowAggregate,
    RowKeyTie,
    RunStart,
    SetFrom,
    WayExit,
    WriteFrom,
)
from bamboo.codemap.panda import changes as changes_mod
from bamboo.codemap.panda import exitkeeps, flow, specwrites, sqltext
from bamboo.codemap.panda.constvalues import UNRESOLVED, Constants
from bamboo.codemap.panda.recognizers import factories
from bamboo.codemap.reaching import reaching, reaching_end
from bamboo.codemap.setters import Setters, setting_none

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
#: The classes ``self`` can be in the function a reading is in, where the call entering it says
#: (:attr:`Target.bound`): ``FactoryBase.getImpl`` entered through ``jobBroker.requireImpl(...)`` is a
#: ``JobBroker``'s, and its ``tmpImpl.refresh()`` runs ``JobBrokerBase.refresh``.  Empty: every class it can be.
_Selves = tuple[tuple[str, ast.ClassDef], ...]


def _selves_key(selves: _Selves) -> tuple[tuple[str, int], ...]:
    """*selves* as a key of what is read once for them."""
    return tuple((file, cls.lineno) for file, cls in selves)


_STOP = "stop"
#: The hooks a JSON maker hands what it parsed: a text the parse cannot read raises with them as without them --
#: ``cls`` parses itself.
_PARSE_HOOKS = callfacts.JSON_HOOKS - {"cls"}


class _Way(NamedTuple):
    """One way's end while it is read: a :data:`HELD_KINDS` kind, or :data:`_STOP` with the KeyStop's kind."""

    kind: str
    name: str = ""
    line: Optional[int] = None
    site_owner: str = ""
    site_line: Optional[int] = None
    paths: tuple[str, ...] = ()
    column: str = ""
    attr: str = ""
    column_unread: str = ""
    stop: str = ""
    what: str = ""
    #: A stop's ``file:line``.
    at: str = ""
    #: As applied to the end: the value is the end's ``steps[0]``, then ``steps[1]``.
    steps: tuple[str, ...] = ()
    #: In the order met going back from the read.
    through: tuple["_Through", ...] = ()
    route: tuple[str, ...] = ()
    #: In the order run.
    changes: tuple["_Change", ...] = ()
    #: Where the end is a container made empty: what it holds (:data:`callfacts.COLLECTION`, :data:`callfacts.MAPPING`).
    made_empty: str = ""
    #: Where the end is an object built: the ways of what its class hands out, as the construction gives it
    #: (:attr:`HeldSource.elements`, :meth:`_Reader._handed_elements`).
    elements: tuple["_Way", ...] = ()
    #: The *paths* are the path carry's (:attr:`KeySource.paths`): the source or a part of it sits there, which one
    #: not known -- not where the reader placed the source itself (:func:`_at`).
    loose: bool = False
    #: The file of the function the end was read in, its *line* among the function's (:func:`_placed_in`): the end
    #: is at ``end_file:line`` (:attr:`HeldSource.at`).  Empty for a parameter, a stop, an end read elsewhere.
    end_file: str = ""
    #: The puts into the value the end sits in at its *paths*, met since the way's last step: what an element step
    #: may take besides the parts (:func:`_taken`).
    puts: tuple["_Change", ...] = ()
    #: ``file:line`` of each binding on the way that was one of several reaching its read, each once
    #: (:attr:`HeldSource.chosen`, :func:`_chosen`).
    chosen: tuple[str, ...] = ()
    #: What the corpus's client sends an endpoint's parameter (:attr:`HeldSource.sent`, :meth:`_Reader._sent`).
    sent: bool = False
    #: ``file:line`` of each put the value was taken from a container by, in the container's function (the put's
    #: first *via*, else where it is), in the order met (:func:`_put_values`): where the way passes, for a call's
    #: constants to rule on (:func:`_places_in`).  Not said in the record.
    put_at: tuple[str, ...] = ()
    #: ``(at, by, key)`` of each selection by a computed key the way went through where the key the end sat under is
    #: known, in the order run (:attr:`HeldSource.keyed`, :func:`_selected`).
    keyed: tuple[tuple[str, str, str], ...] = ()
    #: Where the end is a statement's rows and the item is one column's ``MAX`` or ``MIN`` (:class:`sqltext.Aggregate`).
    aggregate: Optional[Any] = None
    #: In the order met going back from the read (:attr:`HeldSource.printed`, :meth:`_Reader._return_printed`).
    printed: tuple["_Printed", ...] = ()
    #: Where the end is a statement's rows read as no one select item (no *column*): ``(position, paths)`` of each
    #: select item, the parts of the value it sits at, spelled as *paths* and cut by each step as they are
    #: (:func:`_items_cut`).  A position the steps take whole is the item the value is (:meth:`_Reader._item_read`):
    #: a callee's ``return self.cur.fetchall()`` is the rows whole, and its caller's ``for id, lockedby in res``
    #: takes ``[*]`` then ``[0]``, the first select item.
    items: tuple[tuple[int, tuple[str, ...]], ...] = ()
    #: Where the end is a statement's select item whose texts give it different columns (*column_unread* ``texts
    #: differ``): the column, ``table.column`` lowered, on each select list, empty on one with no such item
    #: (:meth:`_Reader._text_columns`).
    texts: tuple[str, ...] = ()
    #: The end is a literal made empty that its function returns itself (``return []``, ``return False, {}``): nothing
    #: on the way there puts into it (:func:`_without_empty_elements`).
    returned_empty: bool = False
    #: :attr:`HeldSource.untouched` (:meth:`_Reader._field_end`).
    untouched: str = ""
    #: The end's own changes were dropped where it was stored (:func:`_without_changes`, :meth:`_Reader._put_value`):
    #: no change on it is known, not that none was made.  Not said in the record.
    levelled: bool = False
    #: The end is the object an ``except X as e`` catches (:meth:`_Reader._caught`): what was done to it between its
    #: making and the raise is not on the way.  Not said in the record.
    caught: bool = False
    #: :attr:`HeldSource._read_through`: each object field the way was read through to this end.
    read_through: tuple = ()
    #: For a stop: where in the value read it sits (:attr:`KeyStop.paths`), given by :func:`_at` as a source's paths
    #: are; kept apart from *paths*, which every other reading takes for a source's.
    stop_paths: tuple[str, ...] = ()
    #: :attr:`HeldSource.iterated`: the way's first step, an element step at its end, came from iterating the value
    #: there (:func:`_taken`'s *iterated*).
    iterated: bool = False
    #: :attr:`HeldSource.values_beside`: the way is a container made empty that :func:`_joined` kept beside the ways
    #: its puts' values give only for a key never put, which the iteration taking its step does not read.
    values_beside: bool = False


class _Printed(NamedTuple):
    """One :class:`HeldPrinted` while it is read.  Made where the callee's ``return`` is read, before the call is
    known; the call fills *at* in as the way leaves the callee (:func:`_called_at`)."""

    statement: str
    hole: int
    expression: str
    steps: tuple[str, ...] = ()
    #: The hole's calls, in the order run.
    through: tuple["_Through", ...] = ()
    at: str = ""
    #: How many of the way's steps were applied before the call's value, as :attr:`_Through.steps` counts.
    steps_before: int = 0


#: What a way may go through and still be the value it came from: a copy, the same value as another type.
_SAME_VALUE = (THROUGH_COPY, THROUGH_CONVERTED)


class RowItem(NamedTuple):
    """A way a binding gives a name that ends at a statement's rows (:meth:`_Reader.binding_rows`)."""

    #: The :class:`ReadSiteNode`'s name, ``panda:<owner>@<line>``.
    site: str
    #: The select item the way names, ``table.column`` lowered (:attr:`KeySource.column`); empty where none.
    column: str
    #: Its subject, ``Class.attribute`` (:attr:`KeySource.attr`), where said.
    attr: str
    #: Why no item is named (:attr:`KeySource.column_unread`).
    why: str
    #: Whether the value is the item itself, not a part of it nor a value holding it somewhere.
    whole: bool
    #: What the first call or operator the way went through that makes another value of it gives
    #: (:attr:`HeldThrough.gives`, ``text`` for ``f"{id},"``); empty where none did.
    made: str = ""
    #: The item is one column's ``MAX`` or ``MIN`` (:class:`sqltext.Aggregate`): that.
    aggregate: Optional[Any] = None
    #: Where the statement's texts give the item different columns: each text's (:attr:`_Way.texts`) -- a reader
    #: whose classes declare them one attribute reads that (``jobsDefined4``'s or ``jobsActive4``'s ``PandaID``).
    texts: tuple[str, ...] = ()


def _placed_in(ways: list[_Way], file: str, func: ast.AST) -> list[_Way]:
    """*ways*, each end not placed yet placed in *file* where its line is among *func*'s: the innermost read that
    made the end places it.  Not a parameter, which no statement binds, nor a stop, nor an end whose line is outside
    *func*.  An end read in another file is placed by the read there: a parameter's default is read in its own
    function (:func:`_where_read`)."""
    first, last = getattr(func, "lineno", None), getattr(func, "end_lineno", None)
    if first is None or last is None:
        return ways
    return [
        one._replace(end_file=file)
        if not one.end_file
        and one.kind not in (_STOP, KEY_PARAMETER)
        and one.line is not None
        and first <= one.line <= last
        else one
        for one in ways
    ]


def _chosen(ways: list[_Way], file: str, site: ast.AST) -> list[_Way]:
    """*ways*, from *site*, one of several bindings reaching a read, each with *site*'s ``file:line`` among its
    *chosen*: which of them a run made is the tests on the way to it (``itemList = ...`` under ``if`` and ``else``).
    Not the function's entry, which no statement is, nor a stop."""
    line = getattr(site, "lineno", None)
    if isinstance(site, ast.arguments) or line is None:
        return ways
    here = f"{file}:{line}"
    return [
        one if one.kind == _STOP or here in one.chosen else one._replace(chosen=(*one.chosen, here))
        for one in ways
    ]


def _status_element(func: ast.AST, value: ast.expr) -> Optional[ast.expr]:
    """The first element of what a ``return`` of *value* hands back: a tuple literal's, or that of the one tuple
    literal *func* binds a returned name to by ``=`` alone (``failedRet``); ``None`` else."""
    if isinstance(value, ast.Name):
        bound = [one for one in pathcond.bindings(func, value.id) if not one.nested]
        site = bound[0].site if len(bound) == 1 else None
        targets = pathcond.targets_of(site) if isinstance(site, (ast.Assign, ast.AnnAssign)) else []
        if len(targets) != 1 or not isinstance(targets[0], ast.Name) or site.value is None:  # type: ignore[union-attr]
            return None
        value = site.value  # type: ignore[union-attr]
    if isinstance(value, ast.Tuple) and len(value.elts) >= 2 and not isinstance(value.elts[0], ast.Starred):
        return value.elts[0]
    return None


def _handed_first(returned: ast.Return, first: ast.Name) -> bool:
    """Whether *first* is the first element of the tuple *returned* hands back itself (``return to_skip, ...``), not
    of a tuple a returned name is bound to elsewhere."""
    return isinstance(returned.value, ast.Tuple) and bool(returned.value.elts) and returned.value.elts[0] is first


def _returned_name_literal(func: ast.AST, name: ast.Name) -> Any:
    """The literal the bare *name* holds where a ``return`` hands it back first: every binding of it reaching the
    return binds a literal to it alone by ``=``, and the tests holding the return rule out every other of those
    literals there (:func:`pathcond.ruled_out_at`).  ``_read_task_with_unprocessed_inputs`` returns ``to_skip,
    orig_task_spec, ...`` at 2151 under 2148's ``if to_skip:``, with to_skip bound ``False`` at 2134 and ``True`` at
    2146: ``True``; at 2126, after 2123's ``to_skip = True`` alone, ``True``.  :data:`UNRESOLVED` where a parameter
    or something computed may reach it, or two literals are left."""
    arguments = getattr(func, "args", None)
    if not isinstance(arguments, ast.arguments):
        return UNRESOLVED
    sites = [one.site for one in pathcond.bindings(func, name.id) if not one.nested]
    literals: dict[tuple[type, Any], Any] = {}
    for site in reaching(name, [arguments, *sites]):
        targets = pathcond.targets_of(site) if isinstance(site, (ast.Assign, ast.AnnAssign)) else []
        value = pathcond.written_value(site) if targets else None
        if not (
            len(targets) == 1
            and isinstance(targets[0], ast.Name)
            and targets[0].id == name.id
            and isinstance(value, ast.Constant)
        ):
            return UNRESOLVED
        literals[(type(value.value), value.value)] = value.value
    kept = [one for one in literals.values() if not pathcond.ruled_out_at(name, func, name.id, one)]
    return kept[0] if len(kept) == 1 else UNRESOLVED


def _returns_from(func: ast.AST) -> list[tuple[ast.expr, Optional[ast.Return]]]:
    """Each value *func* hands back (:func:`~bamboo.codemap.calls.returns`), with its ``return`` where *func* has more
    than one: a way that left the callee by one of several came from it as from one of several bindings
    (:func:`_chosen`) -- which return a run made is the tests on the way to it (``return retWaiting`` under each
    throttle test of ``doBrokerage``, ``return retTmpError`` under the others)."""
    sites = [node for node in own_nodes(func) if isinstance(node, ast.Return)]
    values = returns(func)
    several = len(sites) > 1
    return [(value, site if several else None) for value, site in zip(values, sites, strict=True)]


class _Through(NamedTuple):
    """One :class:`HeldThrough` while it is read, and whether :func:`evaluate.run` runs it as it is called."""

    call: str
    at: str
    gives: str
    hooks: tuple[str, ...] = ()
    runs: bool = False
    #: How many of the way's steps were applied before the call: it is handed the end with ``steps[:steps]``.
    steps: int = 0
    #: The way is the right operand of a ``-``: an element of the value is none of its (:func:`_step`).
    drops: bool = False
    #: The way's paths as it went through the call (:func:`_through`): where an operator's operand held the source.
    #: Other paths at an element step are a container's that took the operator's value whole after it
    #: (:func:`_element_of_operation`).
    held: tuple[str, ...] = ()


class _Change(NamedTuple):
    """One :class:`HeldChange` while it is read: what a store stores, as ways."""

    at: str
    kind: str
    key: str
    what: str
    via: tuple[str, ...]
    value: tuple[_Way, ...]
    #: :attr:`HeldChange.value_text`.
    value_text: str = ""
    #: :attr:`HeldChange.key_text`.
    key_text: str = ""
    #: What a change inside a part of the value puts, read only when asked (:func:`_put_value_of`): a step taken past
    #: an element it is carried onto (:func:`_on_element`), or a record saying that element's put.
    pending: Optional[Callable[[], tuple[_Way, ...]]] = None
    #: The ways of the key a put puts under, read only when a key is taken past the container (:func:`_keys_put`).
    key_pending: Optional[Callable[[], tuple[_Way, ...]]] = None
    #: On a change a stored value carries by identity only (:func:`_identities`): the name of the value's end.  What
    #: the change stores is not read; its record says so (:func:`_change_said`).
    uncarried: str = ""


#: The step a dict's key is taken by: the key of an entry, as the path carry spells it (sqlwrite's ``KEY_STEP``).
_KEY_STEP = "[key]"
#: The methods that may put a key into a dict.
_KEY_PUTTING = frozenset({"setdefault", "update", "fromkeys", "__setitem__", "__ior__"})


def _key_putting(change) -> bool:
    """Whether *change*, of a container, may put a key into it: an item's store, a method putting keys, a change not
    read (the container gone where it is not followed, a call not read)."""
    if change.kind in (CHANGE_ESCAPED, CHANGE_UNREAD):
        return True
    if change.kind == CHANGE_STORE:
        return not change.key.startswith(".")
    return change.kind == CHANGE_METHOD and change.what in _KEY_PUTTING


def _keys_put(change) -> Optional[tuple["_Way", ...]]:
    """The ways of the key *change* puts under: its key's expression read where the put is made, a literal key as it
    is spelled; ``None`` where it puts keys no reading says (``update(other)``, ``d |= other``, the container handed
    to a call)."""
    if change.kind in (CHANGE_ESCAPED, CHANGE_UNREAD):
        return None
    pending: Optional[Callable[[], tuple[_Way, ...]]] = getattr(change, "key_pending", None)
    if pending is not None:
        return pending()
    if change.key not in (changes_mod.EVERY, "") and not change.key.startswith("."):
        return (_Way(KEY_CONSTANT, name=change.key, at=change.at),)
    return None


def _once(read: Callable[[], tuple[_Way, ...]]) -> Callable[[], tuple[_Way, ...]]:
    """*read*, run the first time it is asked and its answer kept."""
    held: list[tuple[_Way, ...]] = []

    def once() -> tuple[_Way, ...]:
        if not held:
            held.append(read())
        return held[0]

    return once


def _put_value_of(change) -> tuple:
    """The ways of what *change* (a :class:`_Change` or a :class:`HeldChange`) puts: its value, or the pending one read
    now."""
    if change.value:
        return tuple(change.value)
    pending: Optional[Callable[[], tuple[_Way, ...]]] = getattr(change, "pending", None)
    return pending() if pending is not None else ()


def _stop(stop: str, name: str = "", what: str = "", at: str = "") -> _Way:
    return _Way(_STOP, name=name, stop=stop, what=what, at=at)


#: A name no function binds or tests: :meth:`_Reader._own_test_kept` asks whether a read runs at all with it.
_NO_NAME = "<no name>"


#: A ``try``, its handlers catching what its body raises (:func:`_caught_in`).
_TRIES: tuple[type[ast.Try], ...] = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)  # type: ignore[assignment]
#: A loop: a ``break`` or ``continue`` in its body is its own (:func:`_jumps_out`).
_LOOPS = (ast.For, ast.AsyncFor, ast.While)


def _jumps_out(statements: Iterable[ast.AST]) -> bool:
    """Whether a ``break`` or ``continue`` in *statements* -- not one of a loop nested there, which stays in it, but
    one in such a loop's ``else`` -- can leave them."""
    stack = list(statements)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Break, ast.Continue)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, _LOOPS):
            stack.extend(node.orelse)
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _caught_in(node: ast.AST, func: ast.AST) -> bool:
    """Whether *node* sits in the body of a ``try`` of *func* with a handler, where a raise there may land."""
    inner = node
    for one in pathcond.ancestors(node):
        if one is func:
            return False
        if isinstance(one, _TRIES) and one.handlers and any(statement is inner for statement in one.body):
            return True
        inner = one
    return False


def _left_after(site: ast.stmt, point: ast.AST, func: ast.AST, name: str, value: Any, known: dict) -> Optional[ast.If]:
    """The ``if`` every pass from the binding *site* of *name* runs before the read *point*, and that leaves the
    function where *name* holds *value* -- ``RefinerUtils.get_initial_global_share``'s ``if gshare == "Undefined":
    raise`` (145) after 144's ``gshare = task_buffer.get_share_for_task(task_spec)``, before the ``return gshare`` at
    148 --, else ``None``.  Narrow on purpose: the ``if`` is in *site*'s own block after it, no statement between
    holds a ``break`` / ``continue`` that can leave it (one binding *name* again between leaves *site*'s value at no
    later read: the value tested is *site*'s on every pass that keeps it); its test, *name* holding *value* (and the
    constants *known*), runs its body; the body ends in a ``raise`` or ``return`` and holds no ``break`` /
    ``continue`` that can leave it (getDatasetsWithJediTaskID_JEDI's ``if retStat is False: break`` goes on to its
    return); a ``raise`` there sits in no ``try`` of the function with a handler; *point* is neither in it nor
    before it."""
    parent = getattr(site, "parent", None)
    block = next(
        (
            held
            for field in ("body", "orelse", "finalbody")
            if isinstance(held := getattr(parent, field, None), list) and any(one is site for one in held)
        ),
        None,
    )
    if block is None:
        return None
    index = next(number for number, one in enumerate(block) if one is site)
    values = {**known, name: value}
    for statement in block[index + 1 :]:
        if statement is point or pathcond._within(point, statement):
            return None
        if (
            isinstance(statement, ast.If)
            and statement.body
            and isinstance(statement.body[-1], (ast.Raise, ast.Return))
            and pathcond.decided(statement.test, values) is True
        ):
            if _jumps_out(statement.body):
                return None
            if isinstance(statement.body[-1], ast.Raise) and _caught_in(statement, func):
                return None
            return statement
        if _jumps_out([statement]):
            return None
    return None


def _own_constant(way: _Way) -> Optional[tuple[Any]]:
    """The constant *way* ends at, taken as the value itself -- no step, no path, nothing made of it on the way but a
    copy or the same value as another type -- in a one-tuple; ``None`` for any other way."""
    if (
        way.kind != KEY_CONSTANT
        or way.steps
        or way.paths
        or any(one.gives not in _SAME_VALUE for one in way.through)
    ):
        return None
    try:
        return (ast.literal_eval(way.name),)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def _own_level(change: _Change) -> _Change:
    """*change*, with the ways of the value it stores carrying their own changes by where and how only
    (:func:`_identities`), not a record of a record, repeated at every level wherever the value is put -- but a
    container made empty, whose puts are all it holds (:func:`_holds_puts`)."""
    if change.pending is not None:
        return change._replace(pending=_levelled(change.pending))
    return change._replace(value=_without_changes(change.value))


def _levelled(read: Callable[[], tuple[_Way, ...]]) -> Callable[[], tuple[_Way, ...]]:
    """*read*'s ways carrying no changes of their own (:func:`_without_changes`), read once -- the same reading each
    time *read* is levelled: ways holding a change compare equal, and are recorded once, only where its readings are
    the same ones."""
    held: Optional[Callable[[], tuple[_Way, ...]]] = getattr(read, "levelled", None)
    if held is None:
        held = _once(lambda: _without_changes(read()))
        read.levelled = held  # type: ignore[attr-defined]
    return held


def _without_changes(ways: Iterable[_Way]) -> tuple[_Way, ...]:
    """*ways* carrying their own changes by identity only (:func:`_identities`) -- a container made empty its puts,
    read so in turn (:func:`_holds_puts`)."""
    return tuple(
        way._replace(changes=tuple(map(_own_level, way.changes))) if _holds_puts(way) else _identities(way)
        for way in ways
    )


def _identities(way: _Way) -> _Way:
    """*way*, a stored value's, with each of its own changes said by where and how it changed -- at, kind, key, what,
    via, the value's and the key's text, in order -- and not by what it stores, which is not read: a record of a
    record at every level it is put is what :func:`_own_level` stops.  ``getTasksToBeProcessed_JEDI`` 3491 appends
    ``(task_spec, cloudName, input_chunk)``, task_spec a copy of the object made at 2130: the object carries the
    store of ``.userName`` at 2272 through the call at 3360, not the row it stores.  A value nothing changes in place
    by itself (:func:`_fixed`) carries none."""
    if way.kind == _STOP or not way.changes:
        return way
    if _fixed(way):
        return way._replace(changes=(), levelled=True)
    name = way.name or way.kind
    return way._replace(
        changes=tuple(
            change._replace(value=(), pending=None, key_pending=None, uncarried=name) for change in way.changes
        ),
        levelled=True,
    )


def _holds_puts(way: _Way) -> bool:
    """Whether *way* ends at a container made empty, whole: what it holds is what its changes put and nothing else, so a
    value stored that is one carries its changes as an object a corpus class builds carries its own (:meth:`_made`):
    ``getTasksToBeProcessed_JEDI``'s ``return_map = {}``, filled by ``return_map[jediTaskID] = []`` and
    ``return_map[jediTaskID].append((task_spec, cloudName, input_chunk))``, put into ``return_list`` by its items."""
    return way.kind != _STOP and bool(way.made_empty) and not way.through and not way.steps


def _on_element(change, key: Optional[str]):
    """*change* (a :class:`_Change` or a :class:`HeldChange`), a container's change inside one of its parts, as the
    part's own where it is the part *key* names (``None``: any part) and puts a value there: an inner put becomes a
    put of the part (``return_map[k].append(x)`` puts x into ``return_map[k]``), an item stored right inside the part
    the part's store under its key, its value not read (``lfnMap[d][idx] = []`` puts the key idx into
    ``lfnMap[d]``); any other as it is."""
    if change.kind != CHANGE_INNER:
        return change
    if change.key not in (changes_mod.EVERY, "[*]") and key is not None and change.key != key:
        return change
    if getattr(change, "key_pending", None) is not None:
        return change._replace(kind=CHANGE_STORE, key=changes_mod.EVERY)
    if not (change.value or getattr(change, "pending", None)) or change.what not in callfacts.PUTTING:
        return change
    if isinstance(change, HeldChange):
        return change.model_copy(update={"kind": CHANGE_METHOD, "key": changes_mod.EVERY})
    return change._replace(kind=CHANGE_METHOD, key=changes_mod.EVERY)


#: A comprehension and the name its value's ``through`` is called by, as Python names its code.
_COMPREHENSIONS = {
    ast.ListComp: "<listcomp>",
    ast.SetComp: "<setcomp>",
    ast.DictComp: "<dictcomp>",
    ast.GeneratorExp: "<genexpr>",
}
_ELEMENT_COMPREHENSIONS = frozenset({"<listcomp>", "<setcomp>", "<genexpr>"})
#: What a ``+``'s value's ``through`` is called by (:data:`THROUGH_ADDED`).
_ADD = "+"
#: What another arithmetic operator's value's ``through`` is called by: its symbol (:func:`_operation`).
_OPERATORS: dict[type, str] = {
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
    ast.FloorDiv: "//",
    ast.Mod: "%",
    ast.Pow: "**",
    ast.LShift: "<<",
    ast.RShift: ">>",
    ast.BitOr: "|",
    ast.BitXor: "^",
    ast.BitAnd: "&",
    ast.MatMult: "@",
}
#: The operators whose value, where it is a set or a sequence, holds its operands' elements: an element of it is an
#: operand's element, the right one's of a ``-`` none (:func:`_step`).
_ELEMENT_OPERATORS = frozenset({_ADD, "-", "|", "&", "^", "*"})
#: What an f-string's value's ``through`` is called by (:data:`THROUGH_TEXT`).
_FORMATTED = "f''"


#: A ``with``'s step: its ``__enter__`` mostly gives the context itself, so a way's paths stay as they are.
_ENTER = ".__enter__()"


def _unread_part(way: _Way, step: str) -> _Way:
    """The part *step* of *way*'s value as a value no way reaches: an attribute's (a ``.field`` step) or an unknown
    value, spelled as the way's end with its steps."""
    kind = KEY_ATTRIBUTE if step.startswith(".") else KEY_UNKNOWN
    return _Way(kind, way.name + "".join(way.steps) + step, way.line)


def _step(
    way: _Way,
    step: str,
    element: bool = False,
    unread: Optional[_Way] = None,
    keys: bool = False,
    select: Optional[tuple[str, str]] = None,
) -> list[_Way]:
    """*way* with *step* taken: an element of a list, set or generator a comprehension made last is its element
    (``[f for f in job.Files][0]`` is ``job.Files``'s ``[*]``, not ``[*][0]``); a dict's elements are its keys, not
    the values it is read as.  An element of a ``+``'s value is an element of one of its sides, the ``+`` left
    (:meth:`_Reader._added`): ``(ret_head + ret_tail)[0]`` is ``ret_head``'s or ``ret_tail``'s ``[0]``; so of the
    other operators a set or a sequence is made by (:data:`_ELEMENT_OPERATORS`), but a ``-``'s right side, whose
    elements its value has none of: ``list(rse_set - excluded)[0]`` is ``rse_set``'s ``[0]``, not ``excluded``'s.
    Only an element of the operator's value is: where a container took the value whole after the operator, the step
    takes the container's part, the operator's value whole (``{"k": a + b}["k"]`` is the ``+``'s value, not ``a``
    itself); parts an operand's value had are the value's (``self.jobs + [None]``'s element is ``None`` itself).

    A way whose source sits at parts of the value (*paths*) is cut by the step, as the path carry takes a part: the
    parts under it, with the rest of their steps; none where no part is under it, the source not in the part
    (``self.adder_plugin.result`` holds none of what the plugin holds at ``.job``).  A part the step takes whole is
    the source itself, a way of its own with no paths, where the reader placed it (``[taskSpec.site][0]`` is
    ``taskSpec.site``); where the paths are the carry's (*loose*) it is the source or a part of it, not known which:
    *unread*, else :func:`_unread_part` (``jobSpec.Files + pseudoFiles``, which the carry says holds ``jobSpec`` at
    ``[*]``, has files, not jobs).  *element*: the step is the element a loop takes, a dict's key too; *keys*: the
    value is known as a dict, so that element is its key alone (``for rse in info`` takes none of ``info``'s
    values).  The puts the value had (:attr:`_Way.puts`) are left behind: they are the value's, not the part's.  A
    literal container's own way (:data:`KEY_CONTAINER`) takes no step: its elements' ways beside it answer it.

    *select*: the step ``[*]`` is a selection by a key computed at run time, ``(at, by)`` (:class:`HeldKeyed`): a part
    the reader placed under a key is taken with that key kept (:func:`_selected`)."""
    if way.puts:
        way = way._replace(puts=())
    if step.startswith("["):
        element_of = _element_of_operation(way)
        if element_of is None:
            return []
        way = element_of
    if way.kind == KEY_CONTAINER and not way.paths and step != _ENTER:
        # The literal's own way: its elements' ways sit beside it at their places and answer the step.
        return []
    if (
        step.startswith("[")
        and not way.paths
        and way.through
        and way.through[0].call in _ELEMENT_COMPREHENSIONS
        and way.through[0].steps == len(way.steps)
    ):
        return [way._replace(through=way.through[1:])]
    if step == _ENTER:
        return [way._replace(steps=way.steps + (step,))]
    if not way.paths:
        return [_items_cut(way._replace(steps=way.steps + (step,)), step, element, keys)]
    if select is not None and step == "[*]" and not way.loose:
        return _selected(way, select, element, keys)
    return _cut(way, step, element, unread, keys)


def _cut(way: _Way, step: str, element: bool, unread: Optional[_Way], keys: bool) -> list[_Way]:
    """*way*, whose source sits at parts of the value (*paths*), cut by *step* as :func:`_step` says."""
    from bamboo.codemap.panda.recognizers.sqlwrite import paths_under

    under = paths_under(step, way.paths, element, keys)
    parts = tuple(path for path in under if path != "()")
    found = [way._replace(paths=parts)] if parts else []
    if "()" in under:
        found.insert(0, unread or _unread_part(way, step) if way.loose else way._replace(paths=()))
    return found


def _items_cut(way: _Way, step: str, element: bool, keys: bool) -> _Way:
    """*way*, whose value is its source itself (no *paths*), with its select items' parts (:attr:`_Way.items`, where
    each sits in the source) cut by *step*: an item no part of which is under the step is gone.  While the source
    sits at parts of the value, a step takes those parts and leaves the items as they are."""
    if not way.items:
        return way
    from bamboo.codemap.panda.recognizers.sqlwrite import paths_under

    items = tuple(
        (position, under) for position, paths in way.items if (under := tuple(paths_under(step, paths, element, keys)))
    )
    return way._replace(items=items)


def _path_key(path: str) -> Optional[str]:
    """The key a spelled path (:attr:`KeySource.paths`) starts under, as a constant's repr (``'resume'``, ``0``);
    ``None`` where its first step names no key: an element not named (``[*]``), a dict's key, a field, any part."""
    from bamboo.codemap.panda.recognizers.sqlwrite import KEY_STEP, unspelled_path

    steps = unspelled_path(path) if path != "()" else ()
    if not steps or not steps[0].startswith("[") or steps[0] in ("[*]", KEY_STEP):
        return None
    return steps[0][1:-1]


def _selected(way: _Way, select: tuple[str, str], element: bool, keys: bool) -> list[_Way]:
    """*way* with a selection by a key computed at run time taken (``d[k]``, ``d.get(k)``, a pair of ``d.items()``):
    where the reader placed the source under a key (*paths* starting ``['resume']``, ``[0]``), the part under each key
    is a way of its own, taken as the step of that key takes it and keyed with it (:attr:`_Way.keyed`, *select* the
    selection's ``(at, by)``): ``commandStatusMap()[commandStr]`` holds ``'dummy'`` under ``'resume'`` and under
    ``'release'``, two ways.  The paths starting with no key are cut by ``[*]`` as before, keyed with nothing."""
    spots: dict[str, list[str]] = {}
    rest: list[str] = []
    for path in way.paths:
        spot = _path_key(path)
        if spot is None:
            rest.append(path)
        else:
            spots.setdefault(spot, []).append(path)
    found: list[_Way] = []
    for spot, paths in spots.items():
        keyed = way._replace(paths=tuple(paths), keyed=(*way.keyed, (*select, spot)))
        found += _cut(keyed, f"[{spot}]", element, None, keys)
    if rest:
        found += _cut(way._replace(paths=tuple(rest)), "[*]", element, None, keys)
    return found


def _computed(key: ast.expr) -> bool:
    """Whether *key* is computed at run time: not a constant's expression (``-1`` is one, read as ``[*]`` all the
    same, and no selection by a value: it counts from the end)."""
    try:
        ast.literal_eval(key)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return True
    return False


def _put_key(change: _Change) -> Optional[str]:
    """The key *change* puts its value under, as a constant's repr; ``None`` where it is computed or not a key."""
    if change.key == changes_mod.EVERY or change.key.startswith("."):
        return None
    return change.key


def _element_of_operation(way: _Way) -> Optional[_Way]:
    """*way* as an element of its value reads it: past the operators the value was last made by that make a set or a
    sequence of their operands' elements (:data:`_ELEMENT_OPERATORS`), and past copies of what they made
    (``list(rse_set - excluded)``), those operators left out -- ``None`` where it is a ``-``'s right side.  An
    operator the way went through with other paths than it has now (:attr:`_Through.held`) is where it stops: a
    container took that operator's value whole after it."""
    kept: list[_Through] = []
    rest = list(way.through)
    while rest and rest[0].steps == len(way.steps):
        if rest[0].call in _ELEMENT_OPERATORS:
            if rest[0].held != way.paths:
                break
            if rest[0].drops:
                return None
        elif rest[0].gives == THROUGH_COPY:
            kept.append(rest[0])
        else:
            break
        rest.pop(0)
    return way._replace(through=(*kept, *rest))


def _then(way: _Way, steps: tuple[str, ...], fall_back: bool = True) -> list[_Way]:
    """*way* with *steps* taken one after another as :func:`_step` takes each, a stop as :func:`_stop_stepped` does;
    where none is left, the part no way reaches (:func:`_unread_part`) -- or nothing, without *fall_back*: a caller
    reading one value's ways falls back once, where the steps leave none of them, as :func:`_taken` does
    (:func:`_onto_each`)."""
    ways = [way]
    for step in steps:
        ways = [
            taken
            for one in ways
            for taken in (_stop_stepped(one, step) if one.kind == _STOP else _step(one, step))
        ]
    return ways if ways or not fall_back else [_unread_part(way, "".join(steps))]


def _taken(
    ways: list[_Way],
    step: str,
    element: bool = False,
    unread: Optional[_Way] = None,
    keys: bool = False,
    select: Optional[tuple[str, str]] = None,
    iterated: bool = False,
) -> list[_Way]:
    """*ways* with *step* taken (:func:`_step`) and joined (:func:`_joined`), a stop as :func:`_stop_stepped` takes
    it.  An element step also
    takes what the value's puts put that it may take (:attr:`_Way.puts`), each put once however many of the ways
    carry it: ``data = {"job_ids": ids}`` then ``data["code"] = code`` -- ``data["code"]`` is ``code``,
    ``data["job_ids"]`` is ``ids``.  Where the step leaves none of them -- every source sits only at other parts, no
    put puts it -- the part is a value no way reaches: *unread*, else :func:`_unread_part` of the first way.
    *unread* is given once where several ways land on it.  *element* and *keys* as :func:`_step` takes them;
    *select*, a selection by a computed key, keys each part with the key it sat under, a put's value with the key it
    was put under (:func:`_selected`); *iterated*, the step comes from iterating the value: a way taking it as its
    first step says so (:attr:`_Way.iterated`)."""
    found: list[_Way] = []
    put: dict[int, tuple[_Change, _Way]] = {}
    for one in ways:
        if one.kind != _STOP and not keys and step.startswith("["):
            for change in one.puts:
                if _puts_at(change, step):
                    put.setdefault(id(change), (change, one))
        for stepped in (
            _stop_stepped(one, step) if one.kind == _STOP else _step(one, step, element, unread, keys, select)
        ):
            if stepped is unread and unread in found:
                continue
            if iterated and stepped.kind != _STOP and not one.steps and stepped.steps:
                stepped = stepped._replace(iterated=True)
            # The step is the way's first only where the end had none: there a put's value is the step's part.
            joined_select = select if len(stepped.steps) == 1 else None
            found += [stepped] if stepped.kind == _STOP else _joined(stepped, keys, joined_select)
    for change, one in put.values():
        found += _put_values([change], one, select)
    if ways and not found:
        return [unread or _unread_part(ways[0], step)]
    return found


def _displayed_whole(ways: list[_Way]) -> bool:
    """Whether *ways* are displays the reading knows whole: each a literal container's own way
    (:data:`KEY_CONTAINER`) or an element the reader placed in one -- paths its own, not the carry's (*loose*), no
    operation on the way --, and one display at least."""
    return any(way.kind == KEY_CONTAINER and not way.paths for way in ways) and all(
        (way.kind == KEY_CONTAINER and not way.paths) or (bool(way.paths) and not way.loose and not way.through)
        for way in ways
    )


def _put_values(puts: list["_Change"], way: _Way, select: Optional[tuple[str, str]] = None) -> list[_Way]:
    """The ways of the values *puts* put into the value *way* reads, as an element of it: each through the calls to
    its put (*via*) after *way*'s route, carrying what may change an element in the container (:func:`_joined`,
    :func:`_taken`).  Taken by a selection by a computed key (*select*, :func:`_selected`), each keyed with the key
    its put put it under, where that key is a constant."""
    found = []
    for one in puts:
        key = _put_key(one) if select is not None else None
        kept = tuple(_on_element(change, one.key) for change in way.changes if change.kind in _ELEMENT_CHANGES)
        for value in _put_value_of(one):
            if value.kind != _STOP:
                value = value._replace(
                    route=way.route + one.via + value.route,
                    changes=value.changes + kept,
                    chosen=_chosen_of(value, way),
                    put_at=(*value.put_at, one.via[0] if one.via else one.at),
                )
                if select is not None and key is not None:
                    value = value._replace(keyed=(*value.keyed, (*select, key)))
            found.append(value)
    return found


def _chosen_of(*ways: _Way) -> tuple[str, ...]:
    """The *chosen* of *ways* together, as one way's that went through them all: each place once."""
    return tuple(dict.fromkeys(place for one in ways for place in one.chosen))


def _onto(
    outer: _Way, inner: _Way, fields: tuple[str, ...], route: tuple[str, ...], fall_back: bool = True
) -> list[_Way]:
    """What a call gives where its callee's way *inner* ends at what the call hands the callee -- *outer*, an
    argument, or the receiver with the *fields* of ``self`` *inner* names: *outer* with *fields* and *inner*'s steps
    taken, held where *inner* says the callee holds its end (*inner*'s paths, before the argument's own: ``return
    (self.SC_FAILED, inputChunk)`` holds the argument at ``[1]``), *route* its route.  Where *outer* sits at parts of
    the argument, :func:`_then` takes the steps, cutting it at the parts and falling back as *fall_back* says, and
    *inner*'s calls follow the steps they come after, the paths they went through with (:attr:`_Through.held`) held
    as *inner*'s are -- its prints of a call's value (:attr:`_Way.printed`) do not --; a stop takes the steps as they
    are.  Otherwise each step is
    taken by :func:`_step` with *inner*'s calls before it in place, so a step reads across the call as it reads in
    one function: ``list(rse_set)[0]`` in a callee handed an ``rse_set`` that ``rse_set &= ...`` made is an element
    of the ``&``'s operands, through no ``&``."""
    steps = fields + inner.steps
    shift = len(fields) + len(outer.steps)
    if outer.paths and outer.kind != _STOP:
        ways = [
            one._replace(
                through=tuple(
                    call._replace(
                        steps=min(call.steps + shift, len(one.steps)),
                        held=tuple(spot + path for spot in call.held for path in one.paths) or call.held or one.paths,
                    )
                    for call in inner.through
                )
                + outer.through
            )
            for one in _then(outer, steps, fall_back)
        ]
        # *inner*'s prints of a call's value are left behind: the steps cut at the argument's parts say no more how
        # far the call's value is from the end.
    elif outer.kind == _STOP:
        through = tuple(call._replace(steps=call.steps + shift) for call in inner.through)
        printed = tuple(one._replace(steps_before=one.steps_before + shift) for one in inner.printed)
        ways = [
            outer._replace(
                steps=outer.steps + steps, through=through + outer.through, printed=printed + outer.printed
            )
        ]
    else:

        def before(one: _Way, place: int, last: bool = False) -> _Way:
            """*one* with *inner*'s calls that come after *place* of the steps (after them all, *last*), before what
            it is made by -- and *inner*'s prints of a call's value, placed as its calls are."""
            calls = tuple(
                call._replace(steps=len(one.steps))
                for call in inner.through
                if call.steps + len(fields) == place or (last and call.steps + len(fields) > place)
            )
            prints = tuple(
                printed._replace(steps_before=len(one.steps))
                for printed in inner.printed
                if printed.steps_before + len(fields) == place
                or (last and printed.steps_before + len(fields) > place)
            )
            if prints:
                one = one._replace(printed=prints + one.printed)
            return one._replace(through=calls + one.through) if calls else one

        ways = [outer]
        for place, step in enumerate(steps):
            ways = [taken for one in ways for taken in _step(before(one, place), step)]
        ways = [before(one, len(steps), last=True) for one in ways]
        if not ways and fall_back:
            ways = [_unread_part(outer, "".join(steps))]
    found = []
    for one in ways:
        if inner.paths and one.kind != _STOP:
            held = tuple(spot + path for spot in inner.paths for path in one.paths) or inner.paths
            one = one._replace(paths=held, loose=inner.loose or one.loose)
        found.append(
            one._replace(
                route=route,
                changes=one.changes + inner.changes,
                chosen=_chosen_of(inner, one),
                keyed=one.keyed + inner.keyed,
                # What *inner* dropped of the callee's changes is not on the caller's way either, and a put it was
                # taken out by is read for changes after it (:meth:`_Reader._changed_after_put`).
                levelled=one.levelled or inner.levelled,
                put_at=(*one.put_at, *inner.put_at),
            )
        )
    return found


def _onto_each(
    outers: list[_Way], inner: _Way, fields: tuple[str, ...], route: tuple[str, ...]
) -> list[_Way]:
    """:func:`_onto` of each of *outers*, the ways of one value a call hands -- an argument or the receiver --, each
    with *route* before its own.  A way the steps cut away is left out; only where they leave none of them is the
    part a value no way reaches, once, of the first way, as :func:`_taken` falls back.  ``ret[site] = {"getJob":
    getJob, "updateJob": updateJob}`` read as ``nWNmap[tmpSiteName]["getJob"]`` is the local ``getJob`` alone, not
    also ``'getJob'['getJob']`` and ``updateJob['getJob']``, the parts the step cuts away."""
    found = [
        one for outer in outers for one in _onto(outer, inner, fields, route + outer.route, fall_back=False)
    ]
    if outers and not found:
        return _onto(outers[0], inner, fields, route + outers[0].route)
    return found


def _stop_stepped(stop: _Way, step: str) -> list[_Way]:
    """*stop* read on by *step*, as :func:`_step` cuts a source's paths: its places (:attr:`_Way.stop_paths`) at or
    under the part the step takes, each with the step taken off, ``[*]`` on either side agreeing with any element
    step -- ``enumerate(ids)``' stop at ``[*][1]``, a loop's ``[*]`` and its target's ``[1]`` taken, stands for the
    element whole.  Nothing where every place is elsewhere: the stop is not in the part (``for k, v in m.items()``
    leaves the keys' stops, at ``[*][0]``, out of ``v``).  A stop with no place, one the step takes whole and one
    read on by an attribute step stand for the part whole."""
    if not stop.stop_paths:
        return [stop]
    if not step.startswith("["):
        return [stop._replace(stop_paths=())]
    under: list[str] = []
    for path in stop.stop_paths:
        parts = _PATH_STEP.findall(path)
        if not parts:
            return [stop._replace(stop_paths=())]
        if parts[0] == step or "[*]" in (parts[0], step):
            if len(parts) == 1:
                return [stop._replace(stop_paths=())]
            under.append("".join(parts[1:]))
    return [stop._replace(stop_paths=tuple(dict.fromkeys(under)))] if under else []


def _at(spot: str, ways: list[_Way]) -> list[_Way]:
    """*ways*, of a value a container holds at *spot* (``[0]``, ``['k']``, ``[*]``), as the container's: each source
    at *spot*, below it where it sits at parts of the value -- placed by the reader, so a step taking *spot* takes
    the source itself (:func:`_step`); a stop at *spot* as its place (:attr:`_Way.stop_paths`)."""
    return [
        one._replace(stop_paths=tuple(spot + path for path in one.stop_paths) or (spot,))
        if one.kind == _STOP
        else one._replace(paths=tuple(spot + path for path in one.paths) or (spot,))
        for one in ways
    ]


#: The changes of a container that may change an element it holds: carried onto the element's ways.
_ELEMENT_CHANGES = frozenset({CHANGE_INNER, CHANGE_ESCAPED, CHANGE_UNREAD})
#: What :func:`callfacts.meaning` reads a call as where a container's method takes out of it.
_TAKING = frozenset({callfacts.LIBRARY, callfacts.BUILTIN, callfacts.ASSUMED})
#: Where what a container's method hands back holds what the container holds (:class:`callfacts.Give`): a view of
#: its values and a copy at each of theirs, a view of its (key, value) pairs at each pair's second, one such pair at
#: its second -- each a value the container holds, none its key.  A view of the keys is not here: what is put into
#: a container is read with its key's spelling (:attr:`HeldChange.key`), not the key's ways.
_HOLDS_ELEMENTS_AT = {
    callfacts.VALUES: "[*]",
    callfacts.SELF: "[*]",
    callfacts.ITEMS: "[*][1]",
    callfacts.ITEM: "[1]",
}


def _puts_at(change, step: str) -> bool:
    """Whether *change* (a :class:`_Change` or a :class:`HeldChange`), of a container, puts a value it reads that
    the element step *step* may take: a method's put or an item's store, under any key or under the step's."""
    if not (change.value or getattr(change, "pending", None)) or change.kind not in (CHANGE_METHOD, CHANGE_STORE) or (
        change.key.startswith(".")
    ):
        return False
    return step == "[*]" or change.key == changes_mod.EVERY or step == f"[{change.key}]"


def _puts_unread(change) -> bool:
    """Whether *change* may put into a container what it does not read: the container gone where it is not followed,
    a call not read, a put or an item's store with no value (``xs.append(*ys)``, ``d[k] += 1``)."""
    if change.kind in (CHANGE_ESCAPED, CHANGE_UNREAD):
        return True
    if change.value or getattr(change, "pending", None):
        return False
    return (change.kind == CHANGE_METHOD and change.what in callfacts.PUTTING) or (
        change.kind == CHANGE_STORE and not change.key.startswith(".")
    )


def _key_kept(made_empty: str, step: str, iterated: bool, changes: Iterable[HeldChange | _Change]) -> bool:
    """For :func:`held_elements`: whether a mapping made empty stays a way beside its puts' values for the element step
    *step*: its ``[*]``, a key maybe never put (``m[k]``) -- but where the step comes from iterating it (*iterated*: a
    ``for``, ``.items()``, ``.values()``), which reads only what was put, and no change of it is a method other than
    the builtin containers' own (:data:`_CONTAINER_OWN`).  A change gone where it is not followed, a call not read
    and a put not read keep it apart (:func:`_puts_unread`); a change of an element is carried onto the element's
    ways.  The build's own reading (:func:`_joined`) keeps such a mapping beside its puts' values and says so by this
    rule (:attr:`HeldSource.values_beside`): leaving it out is the reader's call."""
    if made_empty != callfacts.MAPPING or step != "[*]":
        return False
    return not iterated or any(
        one.kind == CHANGE_METHOD and one.what.rpartition(".")[2] not in _CONTAINER_OWN for one in changes
    )


def _joined(way: _Way, keys: bool = False, select: Optional[tuple[str, str]] = None) -> list[_Way]:
    """*way*, where its end is a container made empty and its first step takes an element: the ways of the values
    its changes put that the step may take, with the rest of the steps -- each through the calls to its put
    (*via*), carrying what may change an element in the container --; *way* too where a put is not read or the step
    may take a mapping's key (``[*]``).  ``TaskBuffer.peekJobs``' ``retJobs = []`` filled by ``retJobs.append(res)``:
    ``retJobs[0]`` is ``res``.  Any other way, itself -- also where that step is a loop's over a value known as a
    dict (*keys*): its element is a key, and a put's key is kept as its spelling only (:attr:`HeldChange.key`), so
    no put gives it (``for tmp_rse in replica_availability_info`` takes none of the dicts put as its values).  Where
    the first step is a selection by a computed key (*select*), each put's value is keyed with its put's key
    (:func:`_put_values`)."""
    if way.kind == _STOP or not way.made_empty or way.through or not way.steps or not way.steps[0].startswith("["):
        return [way]
    if way.steps[0] == _KEY_STEP:
        return _keys_joined(way)
    if keys and len(way.steps) == 1:
        return [way]
    step, rest = way.steps[0], way.steps[1:]
    puts = [one for one in way.changes if _puts_at(one, step)]
    if not puts:
        return [way]
    # Each put's value, the rest of the steps taken; a value they cut away is left out (a put under another key is
    # no source of the key asked), and only where nothing is left -- no value and not the way itself -- is the part
    # a value no way reaches, as :func:`_taken` falls back.
    values = _put_values(puts, way, select)
    found = [
        stepped
        for value in values
        for stepped in _then(value, rest, fall_back=False)
    ]
    unread = any(_puts_unread(one) for one in way.changes)
    if values and not found and not (unread or (way.made_empty == callfacts.MAPPING and step == "[*]")):
        found = _then(values[0], rest)
    if way.paths:
        # The end sits at parts of the value read: what its puts put sits there too, not at the value whole.
        found = [placed for path in way.paths for placed in (found if path == "()" else _at(path, found))]
    if unread or (way.made_empty == callfacts.MAPPING and step == "[*]"):
        # The container stays a way too -- a put not read, a mapping's key --, its puts' values said by the ways
        # beside it: the record keeps where and how each put was made, not the values again, but for a constant
        # (:func:`_valueless`).  A value stored in it may be a container made empty keeping its own puts
        # (:func:`_holds_puts`): a broker's map of candidate lists left beside its read elements held each list's
        # every tuple again.  Kept only for a key never put where the step iterates the mapping and no change of it
        # reaches past its puts (:func:`_key_kept`), with ways beside it, it adds no value: it says so.
        beside = bool(found) and not unread and not _key_kept(way.made_empty, step, way.iterated, way.changes)
        found.append(way._replace(changes=tuple(_valueless(one) for one in way.changes), values_beside=beside))
    return found


def _target_steps(target: Optional[ast.AST], name: str) -> Optional[list[str]]:
    """The slots from a loop's element down to *name* in its target, unpacked at any depth: ``[1]``, ``[0]`` for
    scanSiteList in ``for i_loop, (scanSiteList, checkDataLocality) in ...``.  ``None`` where *name* is not there or a
    ``*`` comes before it (its place is not fixed)."""
    if isinstance(target, ast.Name):
        return [] if target.id == name else None
    if not isinstance(target, (ast.Tuple, ast.List)):
        return None
    for slot, element in enumerate(target.elts):
        if isinstance(element, ast.Starred):
            return None
        inner = _target_steps(element, name)
        if inner is not None:
            return [f"[{slot!r}]", *inner]
    return None


def _ends_at_mapping(way: _Way) -> bool:
    """Whether *way* ends at a dict made empty, whole -- whose keys are its puts' (:func:`_keys_joined`) --, not at an
    element of one: ``lfnMap[datasetID]`` is the dict stored under it, and lfnMap kept beside it (:func:`_joined`)
    ends at its element."""
    return way.made_empty == callfacts.MAPPING and not way.steps and not way.through


def _keys_joined(way: _Way) -> list[_Way]:
    """*way*, ending at a dict made empty and taking a key of it (:data:`_KEY_STEP`): the ways of the keys its puts put
    under, with the rest of the steps, at the container's place -- each through the calls to its put; and *way* too
    where a change may put a key no reading says (``update(other)``, the dict handed to a call), so the keys read are
    not taken for all of them.  getDispatchDatasetsPerUser's ``userDispMap.setdefault(uid, {})``: a key of the map it
    returns is ``uid``, a row's workingGroup or prodUserName.  A list's ``[key]`` is no key: *way* as it is."""
    if way.made_empty != callfacts.MAPPING:
        return [way]
    rest = way.steps[1:]
    found: list[_Way] = []
    unread = False
    for change in way.changes:
        if not _key_putting(change):
            continue
        keys = _keys_put(change)
        if keys is None:
            unread = True
            continue
        for key in keys:
            if key.kind != _STOP:
                key = key._replace(route=way.route + change.via + key.route, chosen=_chosen_of(key, way))
                found += _then(key, rest, fall_back=False)
            else:
                found.append(key)
    if way.paths:
        found = [placed for path in way.paths for placed in (found if path == "()" else _at(path, found))]
    if unread or not found:
        found.append(way)
    return found


def _chains_read(test: ast.expr, name: str) -> list[list[str]]:
    """The attribute steps *test* reads *name* by (:attr:`GuardFrom.chains`): each attribute chain spelled *name*
    and then attributes only, the longest of those nested in one another -- a method called on one ends it at the
    receiver (``task.site.split(",")`` reads ``.site``) --, once each in the order the test spells them."""
    found: list[list[str]] = []
    prefix = f"{name}."
    spelled = sorted(
        (node for node in walk(test) if isinstance(node, ast.Attribute)),
        key=lambda one: (one.lineno, one.col_offset),
    )
    for node in spelled:
        parent = getattr(node, "parent", None)
        if isinstance(parent, ast.Call) and parent.func is node:
            continue  # a method: the chain read ends at its receiver
        if isinstance(parent, ast.Attribute):
            method = getattr(parent, "parent", None)
            if not (isinstance(method, ast.Call) and method.func is parent):
                continue  # inside a longer chain
        steps: list[str] = []
        value: ast.expr = node
        while isinstance(value, ast.Attribute):
            steps.insert(0, f".{value.attr}")
            value = value.value
            if ast.unparse(value) == name:
                break
        if not ast.unparse(node).startswith(prefix) or ast.unparse(value) != name:
            continue
        if steps not in found:
            found.append(steps)
    return found


def _items_read(test: ast.expr, name: str) -> list[list[str]]:
    """The subscript steps *test* reads *name* by (:attr:`GuardFrom.items`): each subscript chain on the name itself,
    its keys as spelled, the longest of those nested in one another, once each in the order the test spells them."""
    found: list[list[str]] = []
    spelled = sorted(
        (node for node in walk(test) if isinstance(node, ast.Subscript)),
        key=lambda one: (one.lineno, one.col_offset),
    )
    for node in spelled:
        parent = getattr(node, "parent", None)
        if isinstance(parent, ast.Subscript) and parent.value is node:
            continue  # inside a longer chain
        steps: list[str] = []
        value: ast.expr = node
        while isinstance(value, ast.Subscript):
            steps.insert(0, f"[{ast.unparse(value.slice)}]")
            value = value.value
        named = (isinstance(value, ast.Name) and value.id == name) or (
            isinstance(value, ast.Attribute) and _self_path(value) is None and ast.unparse(value) == name
        )
        if named and steps not in found:
            found.append(steps)
    return found


#: The methods of a builtin container that change it in place: a class's attribute one is called on is no constant
#: (:func:`_attribute_uses`).
_CHANGING_METHODS = frozenset(
    {
        "append",
        "extend",
        "insert",
        "update",
        "pop",
        "popitem",
        "clear",
        "setdefault",
        "remove",
        "add",
        "discard",
        "sort",
        "reverse",
    }
)
#: The displays :func:`_class_constant` reads a class's attribute's literal value as a container of.
_DISPLAYS = (ast.List, ast.Tuple, ast.Set, ast.Dict)


def _attribute_uses(trees: dict[str, ast.AST]) -> tuple[frozenset[str], frozenset[str]]:
    """``(changed, escaped)``: the attribute names some statement of *trees* binds or changes on any object -- a
    store, ``del`` or augmented assignment of ``x.f``, a store or ``del`` of an item of ``x.f``, a changing method
    called on ``x.f`` or on an item of it, ``setattr`` or ``delattr`` naming ``f`` --, and those some read of ``x.f``
    hands on as a value, where a change through another name could reach it: anything but a subscript's value, a
    comparison's operand, a loop's iterable, the receiver of an attribute or a method.  By name, any object's."""
    changed: set[str] = set()
    escaped: set[str] = set()
    for tree in trees.values():
        for node in walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
                changed.add(node.attr)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
                held = _subscripted(node)
                if isinstance(held, ast.Attribute):
                    changed.add(held.attr)
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and node.func.attr in _CHANGING_METHODS:
                    held = _subscripted(node.func.value)
                    if isinstance(held, ast.Attribute):
                        changed.add(held.attr)
                elif (
                    isinstance(node.func, ast.Name)
                    and node.func.id in ("setattr", "delattr")
                    and len(node.args) > 1
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    changed.add(node.args[1].value)
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Load) and not _read_in_place(node, child):
                    escaped.add(child.attr)
    return frozenset(changed), frozenset(escaped)


def _subscripted(node: ast.expr) -> ast.expr:
    """What the subscripts *node* is spelled of take their items of: ``x.f`` for ``x.f["a"][0]``."""
    while isinstance(node, ast.Subscript):
        node = node.value
    return node


def _read_in_place(parent: ast.AST, child: ast.Attribute) -> bool:
    """Whether *parent* reads *child*'s value where it is, handing it on to nothing: as a subscript's value, an
    operand of a comparison, a loop's iterable, the receiver of an attribute or a method, or the method called."""
    if isinstance(parent, (ast.Subscript, ast.Attribute)):
        return parent.value is child
    if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)):
        return parent.iter is child
    if isinstance(parent, ast.Call):
        return parent.func is child
    return isinstance(parent, ast.Compare)


def _class_binds(cls: ast.ClassDef, name: str) -> list[ast.AST]:
    """What binds *name* in *cls*'s body, its own statements only -- not a method's, a nested class's or a
    comprehension's --: a name stored or deleted, a ``def`` or ``class`` of it, an import of it."""
    found: list[ast.AST] = []
    stack: list[ast.AST] = list(cls.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == name:
                found.append(node)
            continue
        if isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and node.id == name:
            found.append(node)
        elif isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) == name:
            found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _frozen(value: object) -> bool:
    """Whether a literal's value cannot be changed in place: a constant, or a tuple of such values."""
    if isinstance(value, tuple):
        return all(_frozen(one) for one in value)
    return not isinstance(value, (list, dict, set))


def _class_constant(
    calls: Calls, file: str, node: ast.Attribute, changed: frozenset[str], escaped: frozenset[str]
) -> Optional[tuple[str, ast.ClassDef, ast.expr]]:
    """``(file, class, value)`` where *node*, ``C.f`` in *file* with ``C`` a module's name, reads a class's attribute
    the class holds as a constant: ``C`` names a class of the corpus (:meth:`Types.class_named`), the first class of
    its lineage whose body binds ``f`` binds it once, by an assignment of the name alone to a value
    :func:`ast.literal_eval` reads, and nothing in the corpus binds or changes ``f`` on any object (*changed*) -- nor,
    for a list, dict or set, hands a read of ``f`` on (*escaped*), and none of its items is one.  By name: a constant
    so read is never another value, and one another object's ``f`` shares is left out.  None else."""
    if node.attr in changed or not isinstance(node.value, ast.Name):
        return None
    named = calls.types.class_named(file, node.value)
    if named is None:
        return None
    for where, cls in calls.types.lineage(*named):
        binds = _class_binds(cls, node.attr)
        if not binds:
            continue
        # The one binding, an assignment of the name alone: two bindings are no one's targets.
        value = next(
            (
                one.value
                for one in cls.body
                if (isinstance(one, ast.Assign) and one.targets == binds)
                or (isinstance(one, ast.AnnAssign) and [one.target] == binds)
            ),
            None,
        )
        if value is None:
            return None
        try:
            held = ast.literal_eval(value)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            return None
        if not _frozen(held):
            items = list(held.items()) if isinstance(held, dict) else list(held)
            if node.attr in escaped or not all(_frozen(one) for one in items):
                return None
        return where, cls, value
    return None


def _class_constants(
    test: ast.expr,
    file: str,
    func: ast.AST,
    calls: Calls,
    uses: tuple[frozenset[str], frozenset[str]],
) -> dict[str, tuple[ast.Attribute, tuple[str, ast.ClassDef, ast.expr]]]:
    """The class constants *test* reads off a class's name (:func:`_class_constant`), each spelled as read
    (``JediTaskSpec.enum_useJumbo``) at its first read: ``C.f`` where ``C`` is no name of *func*'s -- not a parameter,
    a local, a closure's or a comprehension's, nor ``self`` or ``cls`` --, which :func:`_names` leaves out."""
    inner = {
        target.id
        for node in walk(test)
        if isinstance(node, ast.comprehension)
        for target in walk(node.target)
        if isinstance(target, ast.Name)
    }
    own = _parameters(func)
    found: dict[str, tuple[ast.Attribute, tuple[str, ast.ClassDef, ast.expr]]] = {}
    for node in walk(test):
        if not (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.value, ast.Name)
            and node.value.id not in ("self", "cls")
            and node.value.id not in inner
        ):
            continue
        root = node.value.id
        if root in own or _binds(func, root) or _enclosed(func, root):
            continue
        read = ast.unparse(node)
        if read in found:
            continue
        constant = _class_constant(calls, file, node, *uses)
        if constant is not None:
            found[read] = (node, constant)
    return found


def _constant_ways(reader: "_Reader", func: ast.AST, file: str, cls: ast.ClassDef, value: ast.expr) -> list["_Way"]:
    """The ways of a class constant's literal *value* (:func:`_class_constant`), as the reader reads a literal: a
    display's own way (:data:`KEY_CONTAINER`, the literal as written) and its elements' at their places, else the
    constant's; each placed at the class's body in *file*, the value's own way's *site_owner* the class."""
    ways = reader._placed(value, value, file, func) if isinstance(value, _DISPLAYS) else None
    if ways is None:
        kind = KEY_CONTAINER if isinstance(value, _DISPLAYS) else KEY_CONSTANT
        text = repr(value.value) if isinstance(value, ast.Constant) else ast.unparse(value)
        ways = [_Way(kind, name=text, line=getattr(value, "lineno", None))]
    ways = [ways[0]._replace(site_owner=_class_key(file, cls)), *ways[1:]]
    return _placed_in(ways, file, cls)


def _valueless(change: "_Change") -> "_Change":
    """*change*, a put on a container kept beside its read elements: its value left out where it has ways -- a fact
    of its sources, read on the element ways beside the container --, kept where it is constants only, the store's
    own fact with no source to follow (:func:`_constants_only`).  A pending value is left unread."""
    if change.kind in (CHANGE_METHOD, CHANGE_STORE) and (change.value or change.pending is not None):
        if change.pending is None and _constants_only(change.value):
            return change
        return change._replace(value=(), pending=None)
    return change


def _constants_only(ways: tuple["_Way", ...]) -> bool:
    """Whether *ways*, a put's value, are constants and nothing else: no step, path, call or change on the way."""
    return bool(ways) and all(
        way.kind == KEY_CONSTANT and not way.steps and not way.paths and not way.through and not way.changes
        for way in ways
    )


def held_elements(
    source: HeldSource, step: str, rest: Optional[Sequence[str]] = None, iterated: bool = False
) -> tuple[list[HeldSource], bool]:
    """:func:`_joined` on a record's way, for a step taken past its end (a FieldFrom's or ParameterFrom's way, read on
    with the steps still to take): where *source* ends at a container made empty and is the container whole, the
    ways of the values its changes put that the element step *step* may take -- each with the calls to its put and
    *source*'s route after its own, carrying what may change an element in the container -- and whether *source*
    stays a way too (a put not read, a mapping's ``[*]``).  ``([], True)`` for any other source.

    *rest*, the read's steps after *step*: a put's stop then keeps *source* only where its place
    (:attr:`KeyStop.paths`) is one those steps may reach -- TaskBuffer 476's stops at ``[1]['fileIDPool']`` and
    ``[1]['unprocessedMap']`` are not on a read of ``[0][1]``; the element steps before the first attribute step
    are compared, ``[*]`` agreeing with any, a place deeper than they go reached; a stop with no place stands for
    the whole value.  Without *rest* every stop keeps it.

    *iterated*: the read takes *step* by iterating the container (:attr:`HeldSource.iterated`); a mapping's ``[*]``
    then keeps *source* only where a change reaches past its puts (:func:`_key_kept`).  A way the build joined
    already -- its element step taken, kept beside the ways its puts' values give, its puts said without their values
    (:func:`_valueless`) -- is no container whole: it says by :attr:`HeldSource.values_beside` whether it adds a
    value of its own.

    A way through calls keeping the container's elements is read too (:func:`elements_read`): an element of what
    ``jobSpecList += tmpJobSpecList`` makes is one ``tmpJobSpecList`` was put, through no ``+``."""
    if not elements_read(source) or not step.startswith("["):
        return [], True
    puts = [one for one in source.changes if _puts_at(one, step)]
    values = [
        value.model_copy(
            update={
                "route": [*value.route, *reversed(one.via), *source.route],
                "changes": [
                    *value.changes,
                    *(_on_element(change, one.key) for change in source.changes if change.kind in _ELEMENT_CHANGES),
                ],
                "chosen": list(dict.fromkeys([*value.chosen, *source.chosen])),
            }
        )
        for one in puts
        for value in one.value
    ]
    stays = (
        not puts
        or any(_puts_unread(one) for one in source.changes)
        or any(_stop_reached(stop, rest) for one in puts for stop in one.value_stops)
        or _key_kept(source.made_empty, step, iterated, source.changes)
    )
    return values, stays


def elements_read(source: HeldSource) -> bool:
    """Whether :func:`held_elements` reads what *source*'s puts put: a container made empty, whole -- no steps --, its
    way through no call but those keeping its elements, each handed it whole (:func:`_keeps_elements`), as the
    build's own element step reads past them (:func:`_element_of_operation`).  ``JobGenerator.doGenerate``'s
    ``tmpJobSpecList = []`` (1187), filled at 1846 and added to ``jobSpecList`` by ``+=`` at 1876: what
    ``storeJobs`` takes an element of is a JobSpec 1846 put.  A reader asking an element of a container whole tests
    this before it asks."""
    return bool(source.made_empty) and not source.steps and all(_keeps_elements(one) for one in source.through)


def _keeps_elements(through: HeldThrough) -> bool:
    """Whether an element of what *through* makes of the value it is handed whole is one of the value's: an operator
    a set or a sequence is made by (:data:`_ELEMENT_OPERATORS`) but a ``-`` -- the record does not say which side of
    it the way is, and its right side's elements are none of its value's -- or a copy (:data:`THROUGH_COPY`)."""
    return through.after_steps == 0 and (
        through.gives == THROUGH_COPY or (through.call in _ELEMENT_OPERATORS and through.call != "-")
    )


def _stop_reached(stop: KeyStop, rest: Optional[Sequence[str]]) -> bool:
    """Whether a read with the steps *rest* after the element step may reach the place of *stop* in the value: any
    without *rest* or without a place; else where one of its paths and *rest* agree as far as both go -- ``[*]`` on
    either side agreeing with any element step."""
    if rest is None or not stop.paths:
        return True
    # The element steps the read takes before any attribute step: a field of a part is read off that part.
    lead = list(itertools.takewhile(lambda one: one.startswith("["), rest))
    for path in stop.paths:
        parts = _PATH_STEP.findall(path)
        if all(a == b or "[*]" in (a, b) for a, b in zip(parts, lead, strict=False)):
            return True
    return False


#: One step of a path spelled as :attr:`KeySource.paths`: an element ``[...]``.
_PATH_STEP = re.compile(r"\[[^\]]*\]")


def _empty_literal(expr: ast.expr) -> str:
    """What a literal making an empty container holds: ``[]`` a collection, ``{}`` a mapping; ``""`` for another."""
    if isinstance(expr, (ast.List, ast.Set)) and not expr.elts:
        return callfacts.COLLECTION
    if isinstance(expr, ast.Dict) and not expr.keys:
        return callfacts.MAPPING
    return ""


#: The methods of the builtin containers, which change no element they hold.
_CONTAINER_OWN = frozenset(
    {
        "append", "extend", "insert", "add", "update", "setdefault", "pop", "remove", "clear", "sort", "reverse",
        "discard", "popitem", "copy", "index", "count", "keys", "values", "items", "get",
    }
)


def _put_container_of(put: ast.stmt) -> Optional[str]:
    """The name of the container the statement *put* puts into (``specs`` of ``specs.append(spec)``, ``d`` of
    ``d[k] = spec``), where it is one name."""
    if isinstance(put, ast.Expr) and isinstance(put.value, ast.Call) and isinstance(put.value.func, ast.Attribute):
        receiver = put.value.func.value
        return receiver.id if isinstance(receiver, ast.Name) else None
    if isinstance(put, ast.Assign):
        for target in put.targets:
            if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                return target.value.id
    return None


def _put_values_of(put: ast.stmt) -> Optional[list[ast.expr]]:
    """What the statement *put* puts into its container, not the container: a method call's arguments
    (``specs.append(spec)``, ``retList.append((user, ds, spec))``), a subscript store's value (``d[k] = spec``);
    ``None`` for any other statement."""
    if isinstance(put, ast.Expr) and isinstance(put.value, ast.Call) and isinstance(put.value.func, ast.Attribute):
        return [*put.value.args, *(one.value for one in put.value.keywords)]
    if isinstance(put, ast.Assign) and any(isinstance(one, ast.Subscript) for one in put.targets):
        return [put.value]
    return None


def _put_roots(values: list[ast.expr]) -> list[tuple[str, str]]:
    """Each name a put's *values* read, with the first step of the path read off it there, ``""`` for the name
    itself: ``(spec, "")`` of ``specs.append(spec)``, ``(tmp, ".spec")`` of ``specs.append(tmp.spec)``, ``(self,
    ".spec")`` of ``d[k] = self.spec``, ``(k, "")`` too."""
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST) -> None:
        base, first = node, ""
        while isinstance(base, (ast.Attribute, ast.Subscript)):
            first = f".{base.attr}" if isinstance(base, ast.Attribute) else "[*]"
            if isinstance(base, ast.Subscript):
                visit(base.slice)
            base = base.value
        if isinstance(base, ast.Name):
            if isinstance(base.ctx, ast.Load):
                found.add((base.id, first))
            return
        for child in ast.iter_child_nodes(base):
            visit(child)

    for value in values:
        visit(value)
    return sorted(found)


def _touches_path(change: _Change, first: str) -> bool:
    """Whether *change*, of a name, may reach what a path read off the name from its step *first* holds: a change
    of the whole (a method, an escape, an unread call, a row fill, key ``*``), or one keyed *first* -- any element
    step for an element's."""
    if change.kind in (CHANGE_METHOD, CHANGE_ESCAPED, CHANGE_UNREAD, CHANGE_ROW) or change.key == "*":
        return True
    return change.key == first or (first.startswith("[") and change.key.startswith("["))


def _constant_under_inner(touching: list[_Change], field: str) -> Optional[_Change]:
    """The store of *field* a field end is read through where the changes touching it after that store are inner
    ones and it stores a constant that is no container -- a text, a number, ``None``, a bool: no change in place
    reaches such a value, so the field still holds it.  doGenerate 1801 (pin s): ``runFileSpec.type = "input"`` (2134),
    then what the run copies made at 1800 kept share (inner changes of every field); None where that is not so."""
    if not touching or touching[-1].kind != CHANGE_INNER:
        return None
    for one in reversed(touching):
        if one.kind == CHANGE_INNER:
            continue
        if one.kind != CHANGE_STORE or one.key != f".{field}" or not one.value:
            return None
        stored: _Change = one
        return stored if all(way.kind == KEY_CONSTANT and _immutable_literal(way.name) for way in one.value) else None
    return None


def _immutable_literal(text: str) -> bool:
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False
    return value is None or isinstance(value, (str, bytes, int, float, bool))


def _loop_names(target: ast.expr) -> Optional[list[str]]:
    """The names a loop's *target* binds, where it binds names only (unpacked or not); ``None`` else."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _loop_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        found: list[str] = []
        for one in target.elts:
            names = _loop_names(one)
            if names is None:
                return None
            found += names
        return found
    return None


def _touches(change: _Change, field: str, listed: tuple[str, ...] = ()) -> bool:
    """Whether *change* may touch the field *field* of its object: a store, delete or inner change of it, or a change
    of the whole -- a method, an escape, an unread call, a store by a computed name (key ``*``), and a row fill where
    the class lists the field among the attributes its fill sets (*listed*, every field where it lists none) --, or a
    change keyed by no field: a container's change of the element the object is, carried on its way (``r = pair();
    r[0].lfn = x``: an inner change of ``r`` at ``0``)."""
    if change.kind == CHANGE_ROW:
        return not listed or field in listed
    return (
        change.kind in (CHANGE_METHOD, CHANGE_ESCAPED, CHANGE_UNREAD)
        or change.key == f".{field}"
        or not change.key.startswith(".")
    )


def _columns_call(node: ast.AST, cls: str) -> bool:
    """Whether *node* is ``cls.columnNames()``, no argument."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "columnNames"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == cls
        and not node.args
        and not node.keywords
    )


def _returned_literal(expr: ast.expr) -> bool:
    """Whether *expr* is what its ``return`` gives, or an element of the tuple it gives (``return False, {}``)."""
    parent = getattr(expr, "parent", None)
    if isinstance(parent, ast.Tuple):
        parent = getattr(parent, "parent", None)
    return isinstance(parent, ast.Return)


def _without_empty_elements(ways: list[_Way]) -> list[_Way]:
    """*ways* less each element or key taken of a literal made empty that its function returns itself, nothing put
    into it on the way (no change, no put): it holds none -- the except branch's ``return []`` in
    ``getLibForWaitingRunJob_JEDI``, which a loop over the list never takes an element of.  Where every way is one,
    *ways* as they are: no way at all would read as a value no way was read to, which says less than the known-empty
    ones do."""
    kept = [
        one
        for one in ways
        if not (
            one.returned_empty
            and one.made_empty
            and one.steps
            and one.steps[0].startswith("[")
            and not one.changes
            and not one.puts
            and not one.paths
        )
    ]
    return kept or ways


def _default_of(func: ast.AST, name: str) -> Optional[ast.expr]:
    """The default of *func*'s parameter *name*; ``None`` where it has none."""
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    args = func.args
    positional = [*args.posonlyargs, *args.args]
    for one, value in zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True):
        if one.arg == name:
            return value
    for one, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        if one.arg == name:
            return default
    return None


def _key_sent(request: ast.expr, func: ast.AST, key: str) -> tuple[bool, bool]:
    """Whether a request *func* sends holds *key*, as its spelling says -- at all, and always: a dict literal with
    the key, or a name *func* binds to dict literals only, one of them with the key or a store of the key into the
    name (``data["code"] = code``); always where a literal has it or the store is in *func*'s body outside any
    branch.  A request read otherwise (a parameter, a call's value) may hold it, not always."""

    def has(literal: ast.Dict) -> bool:
        return any(isinstance(one, ast.Constant) and one.value == key for one in literal.keys)

    def stores(node: ast.AST) -> bool:
        return isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Subscript)
            and isinstance(target.value, ast.Name)
            and target.value.id == request.id  # type: ignore[attr-defined]
            and isinstance(target.slice, ast.Constant)
            and target.slice.value == key
            for target in node.targets
        )

    if isinstance(request, ast.Dict):
        return has(request), has(request)
    if not isinstance(request, ast.Name):
        return True, False
    bound = [
        node.value
        for node in walk(func)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and node.value is not None
        and any(
            isinstance(target, ast.Name) and target.id == request.id
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
    ]
    if not bound or not all(isinstance(value, ast.Dict) for value in bound):
        return True, False
    literal = any(has(value) for value in bound)  # type: ignore[arg-type]
    return (
        literal or any(stores(node) for node in walk(func)),
        literal or any(stores(node) for node in getattr(func, "body", [])),
    )


def _where_read(
    given: ast.expr, call: ast.AST, file: str, func: ast.AST, target_file: str, target: ast.AST
) -> tuple[ast.AST, str, ast.AST]:
    """Where to read *given*, what *call* in *func* of *file* binds a parameter of *target* (of *target_file*) to
    (:func:`calls.bind`), as (at, file, function): at the call, else -- one of *target*'s defaults, the call handing
    the parameter nothing -- where it is written, in *target*, its line there (``use_json: bool = False`` at
    ``TaskBuffer.py:1015``, not a line of the caller's file)."""
    args = getattr(target, "args", None)
    if args is not None and any(given is one for one in [*args.defaults, *args.kw_defaults]):
        return given, target_file, target
    return call, file, func


def _added_sides(expr: ast.expr) -> list[ast.expr]:
    """The operands of *expr*'s ``+`` -- ``a + b + c``'s three --, *expr* itself where it is no ``+``."""
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _added_sides(expr.left) + _added_sides(expr.right)
    return [expr]


def _through(ways: list[_Way], made: _Through) -> list[_Way]:
    """*ways*, of what an expression *made* stands for is made of -- an operand, a comprehension's element, an
    f-string's part --, as the expression's value's: each through *made* after its own steps, with its paths, a stop
    as it is."""
    return [
        one
        if one.kind == _STOP
        else one._replace(through=(made._replace(steps=len(one.steps), held=one.paths),) + one.through)
        for one in ways
    ]


def _operation(op: ast.operator, left: ast.expr, place: str) -> _Through:
    """What the value of the arithmetic operator *op* at *place* is of its operands, called by its symbol: a ``+``'s
    is added (:data:`THROUGH_ADDED`: a number or a text computed from them, or a sequence joined of them); a ``%``
    whose *left* is a text literal or an f-string is text (``"%s/%s" % (a, b)``); another's is computed
    (``max_walltime *= ...``, ``nRun - nQueue``)."""
    if isinstance(op, ast.Add):
        return _Through(_ADD, place, THROUGH_ADDED)
    text = isinstance(op, ast.Mod) and (
        isinstance(left, ast.JoinedStr) or (isinstance(left, ast.Constant) and isinstance(left.value, str))
    )
    return _Through(_OPERATORS[type(op)], place, THROUGH_TEXT if text else THROUGH_COMPUTED)


def _right(made: _Through) -> _Through:
    """*made*, an operator's through, as its right operand's way goes through it: a ``-``'s value holds no element of
    its right side (:func:`_step`)."""
    return made._replace(drops=True) if made.call == "-" else made


def _key_spot(key: ast.expr) -> str:
    """Where a dict literal puts the value under *key*, as a subscript reads it: ``['k']`` or ``[0]`` under a text
    or an integer literal, else ``[*]``."""
    if isinstance(key, ast.Constant) and isinstance(key.value, (str, int)) and not isinstance(key.value, bool):
        return f"[{key.value!r}]"
    return "[*]"


def _printed_message(statement: ast.AST) -> Optional[ast.JoinedStr]:
    """The f-string a print statement spells its message as -- ``tmpLog.debug(f"...")`` --, else ``None``."""
    if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
        return None
    call = statement.value
    if not (isinstance(call.func, ast.Attribute) and call.func.attr in callfacts.LOG_METHODS and call.args):
        return None
    message = call.args[0]
    return message if isinstance(message, ast.JoinedStr) else None


def _with_printed(ways: list[_Way], prints: tuple[_Printed, ...]) -> list[_Way]:
    """*ways*, of what a ``return`` gives, with *prints* holding it, after their own steps -- met going back from
    the read, so the last first --; a stop as it is, and a way whose end sits at parts of the value (*paths*): the
    value is not its end with its steps, but a container holding it (``return {"a": n}``), which a step after the
    call cuts rather than takes."""
    if not prints:
        return ways
    return [
        one
        if one.kind == _STOP or one.paths
        else one._replace(
            printed=tuple(printed._replace(steps_before=len(one.steps)) for printed in reversed(prints)) + one.printed
        )
        for one in ways
    ]


def _called_at(ways: list[_Way], here: str) -> list[_Way]:
    """*ways*, of what the call at *here* gives, with the call filled in on the prints its callee's returns made."""
    return [
        one._replace(printed=tuple(printed if printed.at else printed._replace(at=here) for printed in one.printed))
        if any(not printed.at for printed in one.printed)
        else one
        for one in ways
    ]


def _places_in(way: _Way) -> list[str]:
    """``file:line`` of each place *way*, read in a callee, passes in it, as far as it says: the call on its route it
    came out of, else where it ends there (a stop's *at*, an end's line in its file; a parameter's end has none);
    each binding of several it came through (*chosen*) and each put it was taken from a container by (*put_at*).
    Places of other functions among them rule on nothing there (:func:`_ruled_out_in`)."""
    places: list[str] = []
    if way.route:
        places.append(way.route[0])
    elif way.kind == _STOP:
        places.append(way.at)
    elif way.end_file and way.line is not None:
        places.append(f"{way.end_file}:{way.line}")
    if way.kind != _STOP:
        places += [*way.chosen, *way.put_at]
    return places


#: Each function's own statements, kept while its tree is (:func:`_own_statement`).
_OWN_STATEMENTS: "weakref.WeakKeyDictionary[ast.AST, tuple[ast.stmt, ...]]" = weakref.WeakKeyDictionary()


def _own_statement(func: ast.AST, line: int) -> Optional[ast.stmt]:
    """The innermost statement of *func*'s own (:func:`calls.own_nodes`) holding *line*; ``None`` where none does --
    a line of another function."""
    statements = _OWN_STATEMENTS.get(func)
    if statements is None:
        statements = _OWN_STATEMENTS[func] = tuple(node for node in own_nodes(func) if isinstance(node, ast.stmt))
    found: Optional[ast.stmt] = None
    for node in statements:
        if node.lineno <= line <= (node.end_lineno or node.lineno) and (
            found is None or (node.lineno, -(node.end_lineno or node.lineno)) > (found.lineno, -(found.end_lineno or found.lineno))
        ):
            found = node
    return found


def _ruled_out_in(place: str, target: Target, constants: dict[str, object]) -> bool:
    """Whether *place* (``file:line``) is a statement of *target*'s own that *constants*, what a call hands its
    parameters, rule out (:func:`pathcond.ruled_out_by`)."""
    where, _, line = place.rpartition(":")
    if where != target.file or not line.isdigit():
        return False
    statement = _own_statement(target.func, int(line))
    return statement is not None and pathcond.ruled_out_by(statement, target.func, constants)


def _changes_run(way: _Way, target: Target, constants: dict[str, object]) -> _Way:
    """*way* without the changes (and puts) made in *target* -- where it makes them, or the call it hands the object
    on at, its first *via* -- that *constants* rule out (:func:`_ruled_out_in`)."""
    if not way.changes:
        return way
    out = {id(one) for one in way.changes if _ruled_out_in(one.via[0] if one.via else one.at, target, constants)}
    if not out:
        return way
    return way._replace(
        changes=tuple(one for one in way.changes if id(one) not in out),
        puts=tuple(one for one in way.puts if id(one) not in out),
    )


def _aggregate_said(aggregate: Optional[Any]) -> Optional[RowAggregate]:
    """*aggregate* (:class:`sqltext.Aggregate`) as a source's :attr:`HeldSource.aggregate`, its columns spelled as the
    source's *column* is: ``table.column`` lowered."""
    if aggregate is None:
        return None

    def spelled(table: str, column: str) -> str:
        return f"{table}.{column}" if table else column

    return RowAggregate(
        fn=aggregate.fn,
        column=spelled(aggregate.table, aggregate.column) if aggregate.column else "",
        value=aggregate.value,
        group_by=[spelled(*one) for one in aggregate.group_by],
        counted=[spelled(*one) for one in aggregate.counted],
    )


def owner_of(file: str, func: ast.AST) -> str:
    return f"{file}::{def_name(func) or '<module>'}"


def _class_key(file: str, cls: ast.ClassDef) -> str:
    """``file::Class`` -- ``Outer.Inner`` for a nested class, where the tree has parent links."""
    try:
        name = pathcond.qualified_name(cls)
    except Exception:  # noqa: BLE001 -- a tree without parent links names the class alone
        name = cls.name
    return f"{file}::{name or cls.name}"


def _method_class(func: ast.AST) -> Optional[ast.ClassDef]:
    """The class whose method *func* is or is nested in -- the class its ``self`` is of -- by parent links."""
    method = func
    here = getattr(func, "parent", None)
    while here is not None:
        if isinstance(here, ast.ClassDef):
            return here if any(one is method for one in here.body) else None
        if isinstance(here, _FUNCTIONS):
            method = here
        here = getattr(here, "parent", None)
    return None


#: A step that is a field: ``.status_code``, not ``[0]`` nor ``.__enter__()``.
FIELD_STEP = re.compile(r"^\.([A-Za-z_]\w*)$")
#: How many steps past a field a way's end is read on for the FieldFroms further down (``self.a.b.c``).  A record is
#: made once a key; the steps only choose the key asked next.  The asks still need a cap: some grow with no period
#: (``storeJobs``' ``jobs`` takes ``[0][0].PandaID``, ``[0][0].jobsetID``, ... one more each round).  Raised to 24,
#: with a repeated round stopped, the corpus's records came out the same as at 6.
_FIELD_REST = 6


def end_path(source: HeldSource) -> Optional[tuple[str, ...]]:
    """The steps from where *source* ends to the value, from its ``self`` or object: ``(".result", ".x")`` for
    ``self.result`` with the step ``.x``; ``None`` for another end.  An end that may be only a part of the value
    (*paths*: ``self.job`` at ``.job`` of the plugin ``AdderAtlasPlugin(self.job)`` builds) is read as the whole --
    the record keeps no ``()`` beside a part's path to tell them apart --: a FieldFrom too many, never one short."""
    if source.kind == KEY_SELF_FIELD:
        parts = source.name.split(".")
        if parts[0] != "self":
            return None
        return tuple(f".{part}" for part in parts[1:]) + tuple(source.steps)
    if source.kind == KEY_OBJECT:
        return tuple(source.steps)
    return None


def _first_positional(func: ast.AST) -> Optional[str]:
    arguments = getattr(func, "args", None)
    if arguments is None:
        return None
    first = (arguments.posonlyargs + arguments.args)[:1]
    return first[0].arg if first else None


def _is_field(node: ast.AST, me: str, field: str) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == field
        and isinstance(node.value, ast.Name)
        and node.value.id == me
    )


def _with_functions(func: ast.AST) -> Iterable[tuple[ast.AST, ast.AST]]:
    """Each node of *func* with the innermost definition it is in -- not into a nested class, whose methods have
    their own ``self``."""
    todo: list[tuple[ast.AST, ast.AST]] = [(child, func) for child in ast.iter_child_nodes(func)]
    while todo:
        node, inner = todo.pop()
        yield node, inner
        if isinstance(node, ast.ClassDef):
            continue
        onward = node if isinstance(node, _FUNCTIONS) else inner
        todo.extend((child, onward) for child in ast.iter_child_nodes(node))


def _with_methods(tree: ast.AST) -> Iterable[tuple[ast.AST, ast.AST]]:
    """:func:`_with_functions` of *tree*, and of each class in it: every node, a method's with the method."""
    scopes = [tree]
    while scopes:
        for node, inner in _with_functions(scopes.pop()):
            if isinstance(node, ast.ClassDef):
                scopes.append(node)
            yield node, inner


def _parameters(func: ast.AST) -> set[str]:
    arguments = getattr(func, "args", None)
    if arguments is None:
        return set()
    names = {
        one.arg
        for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
    }
    names |= {one.arg for one in (arguments.vararg, arguments.kwarg) if one is not None}
    return names - {"self", "cls"}


def _bound_here(func: ast.AST, name: str) -> bool:
    return any(not binding.nested for binding in pathcond.bindings(func, name))


#: A binding :func:`pathcond.bindings` does not list, by what makes it.
_UNREAD_FORMS = {ast.alias: "an import", ast.FunctionDef: "a def", ast.AsyncFunctionDef: "a def", ast.ClassDef: "a class"}


def _declared_or_unread(func: ast.AST) -> tuple[frozenset[str], dict[str, str]]:
    """The names *func* declares ``global`` or ``nonlocal``, and those it binds by a form
    :func:`pathcond.bindings` does not list -- an import, a nested ``def`` or ``class``, a ``match`` capture --, each
    with its form; *func*'s own statements only, not a nested scope's.  Read once per function and kept on it."""
    kept: Optional[tuple[frozenset[str], dict[str, str]]] = getattr(func, "_heldfrom_declared_or_unread", None)
    if kept is not None:
        return kept
    declared: set[str] = set()
    unread: dict[str, str] = {}
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
        elif isinstance(node, ast.alias):
            unread.setdefault(node.asname or node.name.split(".")[0], _UNREAD_FORMS[ast.alias])
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            unread.setdefault(node.name, "a match capture")
        elif isinstance(node, ast.MatchMapping) and node.rest:
            unread.setdefault(node.rest, "a match capture")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            unread.setdefault(node.name, _UNREAD_FORMS[type(node)])
            stack.extend([*node.decorator_list, *getattr(node, "bases", ()), *getattr(node, "keywords", ())])
            continue
        if isinstance(node, ast.Lambda):
            continue
        stack.extend(ast.iter_child_nodes(node))
    held = (frozenset(declared), unread)
    func._heldfrom_declared_or_unread = held  # type: ignore[attr-defined]
    return held


def _binds(func: ast.AST, name: str) -> bool:
    """Whether *func*'s own statements bind *name* by any form -- an import, a ``def``, a ``match`` capture too --,
    which makes it *func*'s own by Python's rule, or, declared ``global`` or ``nonlocal``, read by those bindings
    (:meth:`_Reader._bound`).  A name it binds by none is an enclosing function's that holds it
    (:func:`pathcond.closure_scope`), else a module's."""
    return _bound_here(func, name) or name in _declared_or_unread(func)[1]


def _holds(scope: ast.AST, name: str) -> bool:
    """Whether *scope* holds *name* for a function it encloses (:func:`pathcond.closure_scope`): a parameter of
    it, or a binding of its own statements by any form (:func:`_binds`)."""
    return name in _parameters(scope) or _binds(scope, name)


def _index(expr: ast.expr) -> Optional[int]:
    """A subscript's constant integer index, else ``None``."""
    if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant):
        value = expr.slice.value
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _field_of(value: ast.expr, field: Optional[str]) -> ast.expr:
    """*value*'s *field* (``value.field``), a node standing where *value* does; *value* itself with no *field*."""
    if not field:
        return value
    node = ast.Attribute(value=value, attr=field, ctx=ast.Load())
    ast.copy_location(node, value)
    node.parent = getattr(value, "parent", None)  # type: ignore[attr-defined]
    return node


def _literal_of(site: ast.AST, name: str) -> Optional[ast.expr]:
    """The tuple or list literal *site*, an ``=`` to *name* alone, gives it; else ``None``."""
    targets = pathcond.targets_of(site)
    value = getattr(site, "value", None)
    if len(targets) == 1 and isinstance(targets[0], ast.Name) and targets[0].id == name:
        return value if isinstance(value, (ast.Tuple, ast.List)) else None
    return None


def _call_of(site: ast.AST, name: str) -> Optional[ast.Call]:
    """The call *site*, an ``=`` to *name* alone, gives it -- ``ret = proxy.isValidMergeJob(...)`` --; else
    ``None``."""
    targets = pathcond.targets_of(site)
    value = getattr(site, "value", None)
    if len(targets) == 1 and isinstance(targets[0], ast.Name) and targets[0].id == name:
        return value if isinstance(value, ast.Call) else None
    return None


def _literal_element(literal: Optional[ast.expr], index: int) -> Optional[ast.expr]:
    """*literal*'s element at *index*, where no starred element puts it out of place; else ``None``."""
    if not isinstance(literal, (ast.Tuple, ast.List)) or any(isinstance(one, ast.Starred) for one in literal.elts):
        return None
    if -len(literal.elts) <= index < len(literal.elts):
        return literal.elts[index]
    return None


#: The functions of :mod:`re`, and the methods of a compiled pattern, whose match takes parts of a text
#: (:meth:`_Reader._regex_part`).
_REGEX_MATCHES = ("search", "match", "fullmatch")


def _regex_constant(pattern: ast.expr, flags: list[ast.expr], types: Any, file: str) -> bool:
    """Whether *pattern* is a string constant and each of *flags* a constant or ``re.<FLAG>``s joined by ``|``."""

    def flag(node: ast.expr) -> bool:
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return flag(node.left) and flag(node.right)
        held = types.library_class(file, node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        return held is not None and held[0] == "re"

    return isinstance(pattern, ast.Constant) and isinstance(pattern.value, str) and all(flag(one) for one in flags)


def _compiled_pattern(func: ast.AST, name: str, tree: Optional[ast.AST]) -> Optional[ast.Call]:
    """The one call *name* is bound to in *func*, or, where *func* binds it nowhere, at the top of its module."""
    sites = [one for one in pathcond.bindings(func, name) if not one.nested]
    if not sites and tree is not None and name not in _parameters(func):
        sites = [one for one in pathcond.bindings(tree, name) if not one.nested]
    if len(sites) != 1 or not isinstance(sites[0].value, ast.Call):
        return None
    return sites[0].value


#: The most sources one record the reader fills keeps as they are (:meth:`_Reader.said`): past it, the ways ending
#: alike through the same f-strings are one source, and past it still, a stop ``sources_capped`` with the count.  On
#: pin s the largest records hold 866 (a GuardFrom of doBrokerage) and 1,500 (a ParameterFrom of setErrDiag); a print
#: hole of AtlasProdJobBroker.doBrokerage's ``tmpNgMsg``, a message made by many appends, holds 13,459.
SOURCES_CAP = 2000


class _Reader:
    """The reading, over one build's calls, reach record and read sites; each function's returns and each
    parameter read once."""

    def __init__(
        self,
        calls: Calls,
        record,
        sites: Iterable[ReadSiteNode],
        owners: set[str],
        trees: dict[str, ast.AST],
        cap: int = SOURCES_CAP,
    ):
        from bamboo.codemap.panda.recognizers import sqlwrite

        self.calls, self.record, self.trees, self._sqlwrite = (
            calls,
            record,
            trees,
            sqlwrite,
        )
        self.reading = sqlwrite._Reading(calls, owners, record)
        self.sites_of: dict[str, list[ReadSiteNode]] = {}
        for site in sites:
            self.sites_of.setdefault(site.owner, []).append(site)
        self._filled: dict[int, object] = {}
        #: A read site's name -> ``(the _Filled of its function, the site)``, as :meth:`_sources` met it: the select
        #: lists a way's :attr:`_Way.items` are of (:meth:`_item_read`).
        self._row_sites: dict[str, tuple[Any, ReadSiteNode]] = {}
        #: Whether a statement selects a class's ``columnNames()`` alone, by the statement and the class.
        self._column_selects: dict[tuple[str, str], bool] = {}
        #: :meth:`_process_field` by file.
        self._process_fields: dict[str, dict[int, tuple[str, str, int]]] = {}
        #: :meth:`said`'s cap.
        self.cap = cap
        #: The object ends a field step was read on (:meth:`_field_end`), by what the last change touching the field
        #: made of them: each end once.
        self.field_ends: dict[str, set] = collections.defaultdict(set)
        #: The reads of a function's ``self`` a call took to its receiver (:meth:`_self_changed`), and of a parameter
        #: the carry says a value holds (:meth:`_formed`), by whether the function may change it before the read: each
        #: read once.
        self.entry_changes: dict[str, set] = collections.defaultdict(set)
        #: The ways of a call's return a caller's test of its status rules out where they are read
        #: (:meth:`_status_kept`), each (call, read, return) once, and the ones a constant status still reaches.
        self.status_ruled: dict[str, set] = collections.defaultdict(set)
        #: The constant ways of a name a test of the name itself rules out where it is read (:meth:`_own_test_kept`),
        #: each (read, constant's place) once, the ones it still reaches, and the reads no way reaches.
        self.own_ruled: dict[str, set] = collections.defaultdict(set)
        self.constants = Constants(calls)
        self._statuses_at: dict[int, dict[str, Any]] = {}
        self._known_in: dict[int, dict[str, Any]] = {}
        self._flag_walks: dict[tuple, dict[int, dict[str, Any]]] = {}
        self._route_calls: dict[tuple, Optional[tuple]] = {}
        self._after_changes: dict[tuple, list] = {}
        self._cursor_fields: dict[int, set[str]] = {}
        #: What a callee returns or yields, by the function and the classes ``self`` is there (:data:`_Selves`).
        self._returns: dict[tuple[int, tuple, Optional[str]], list[_Way]] = {}
        self._returns_at: dict[tuple[int, tuple, int, Optional[str]], list[_Way]] = {}
        #: The field whose elements an object of a class hands out, by the class (:meth:`_element_field`).
        self._element_fields: dict[str, Optional[str]] = {}
        #: The prints holding what a ``return`` gives, by the statement, the element and the classes ``self`` is in.
        self._printed_at: dict[tuple[int, Optional[int], tuple], tuple[_Printed, ...]] = {}
        self._yields: dict[tuple[int, tuple], list[_Way]] = {}
        self._generators: dict[int, bool] = {}
        self._active: set[tuple[int, int]] = set()
        #: Whether an expression reads a local more than one binding gives a value where it reads it
        #: (:meth:`_several_bound`), with the expression asked: a node a read makes for the time it reads
        #: (:func:`_field_of`'s) is freed after, and another may get its id.
        self._several: dict[tuple[int, int], tuple[ast.expr, bool]] = {}
        #: ``(owner, def line, parameter)`` -> its ParameterFrom; the ones a record's way ends at, not yet read;
        #: and the function of each a way has ended at -- a callee's, filled at its call, ends in no record.
        self.parameters: dict[tuple[str, int, str], ParameterFrom] = {}
        #: The API's routes by their endpoint's owner, and the corpus client's sends to them, read once (:meth:`_sent`).
        self._routes: Optional[dict[str, set[str]]] = None
        self._sends: Optional[list[tuple[CallSite, Target, str, str, ast.expr]]] = None
        self._pending: dict[tuple[str, int, str], tuple[str, ast.AST]] = {}
        self._functions: dict[tuple[str, int, str], tuple[str, ast.AST]] = {}
        #: ``(function, name, binding, statement read at)`` -> the changes between, by ids of the build's trees.
        self._hops: dict[tuple, tuple[_Change, ...]] = {}
        #: ``(what, change)`` -> the reading of a change's put value or key (:meth:`_later`), one however many readings
        #: of its object make the change.
        self._laters: dict[tuple[str, changes_mod.ObjectChange], Callable[[], tuple[_Way, ...]]] = {}
        #: The keys of *_hops* still being read: what is read under one is kept once it is done.
        self._lowlink = Lowlink()
        #: ``(parameter, file:line)`` -> the call there handing it, read once (:meth:`hop`).
        self._hop_at: dict[tuple, Optional[_Hop]] = {}
        #: ``(class, field)`` -> its FieldFrom; what is asked of the FieldFroms and ParameterFroms with the steps past
        #: their ends still to be read on (:meth:`_ask`), and what was asked.
        self.fields: dict[tuple[str, str], FieldFrom] = {}
        self._asked: dict[tuple[str, tuple, tuple[str, ...]], None] = {}
        self._asks: list[tuple[str, tuple, tuple[str, ...]]] = []
        self._owners: dict[int, str] = {}
        self._classes: Optional[dict[str, tuple[str, ast.ClassDef]]] = None
        self._stored: Optional[dict[str, list[tuple[str, str]]]] = None
        self._changed_others: Optional[dict[str, list[tuple[str, bool]]]] = None
        #: ``(at, by)`` of each selection by a computed key read (:class:`HeldKeyed`) -> its file, function, the
        #: selection and its key, for the GuardFroms of the names the key reads (:func:`guard_froms`).
        self.selections: dict[tuple[str, str], tuple[str, ast.AST, ast.expr, ast.expr]] = {}
        #: ``(call, callee)`` by ids -> the constants the call hands the parameters the callee's tests read
        #: (:meth:`_handed_constants`).
        self._constants: dict[tuple[int, int], dict[str, object]] = {}

    def _selection(self, file: str, func: ast.AST, node: ast.expr, key: ast.expr) -> tuple[str, str]:
        """``(at, by)`` of *node*, a selection in *func* by *key*, a key computed at run time (``d[k]``,
        ``d.get(k)``); kept so the names *key* reads get GuardFroms at its line."""
        select = (f"{file}:{node.lineno}", ast.unparse(key))
        self.selections.setdefault(select, (file, func, node, key))
        return select

    @staticmethod
    def _pair_selection(file: str, func: ast.AST, call: ast.Call) -> tuple[str, str]:
        """``(at, by)`` of the pairs *call* (``d.items()``) hands out: *by* the name a loop over it binds each pair's
        key to (``for k, v in d.items()``), empty where none does; the key is the pair's own, so no GuardFrom."""
        for node in walk(func):
            if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and node.iter is call:
                target = node.target
                if isinstance(target, ast.Tuple) and len(target.elts) == 2 and isinstance(target.elts[0], ast.Name):
                    return f"{file}:{call.lineno}", target.elts[0].id
                break
        return f"{file}:{call.lineno}", ""

    def filled(self, file: str, func: ast.AST):
        held = self._filled.get(id(func))
        if held is None:
            first, last = func.lineno, func.end_lineno or func.lineno  # type: ignore[attr-defined]
            here = [
                site
                for site in self.sites_of.get(owner_of(file, func), ())
                if first <= site.anchor.line_start <= last
            ]
            assert isinstance(func, _FUNCTIONS)
            held = self._filled[id(func)] = self._sqlwrite._Filled(
                self.reading, file, func, here
            )
        return held

    def class_owner(self, file: str, func: ast.AST) -> str:
        """The class *func*'s ``self`` is of, ``file::Class``; empty where *func* is no method's."""
        held = self._owners.get(id(func))
        if held is None:
            cls = _method_class(func)
            if cls is None and getattr(func, "parent", None) is None and file in self.trees:
                cls = pathcond.class_of(self.trees[file], func)
            held = self._owners[id(func)] = _class_key(file, cls) if cls is not None else ""
        return held

    # -- the ends ----------------------------------------------------------

    def _parameter(
        self, file: str, func: ast.AST, name: str, paths: tuple[str, ...] = ()
    ) -> _Way:
        key = (owner_of(file, func), func.lineno, name)  # type: ignore[attr-defined]
        self._functions.setdefault(key, (file, func))
        return _Way(
            KEY_PARAMETER,
            name=name,
            line=func.lineno,  # type: ignore[attr-defined]
            site_owner=key[0],
            site_line=key[1],
            paths=paths,
        )

    def _sources(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST
    ) -> list[_Way]:
        """What :class:`sqlwrite._Filled` says *expr* holds where *at* runs -- but a field the function calls the
        database on: what a loop over ``self.cur`` gives is the statement's rows, and its ``rowcount`` the
        statement's count, not a field a run's object holds (key sources read them as the field).

        The carry's paths say where the source or a part of it sits (*loose*), but a statement's rows' and a
        sequence's, a part of which is named by its *column*.  The field *expr* reads is the field itself: what the
        carry says sits at its parts is parts of it, which its steps take (``self.siteSpecList`` read as itself at
        ``[*]`` is ``self.siteSpecList[*]``)."""
        found = []
        cursors = self._cursors(file, func)
        read = ast.unparse(expr) if isinstance(expr, ast.Attribute) else ""
        filled = self.filled(file, func)
        for source in filled.sources(expr, at):
            if source.kind == KEY_SELF_FIELD and source.name in cursors:
                continue
            parts = tuple(path for path in source.paths if path != "()")
            if source.kind == KEY_SELF_FIELD and source.name == read:
                parts = ()
            loose = source.kind not in (KEY_ROWS, KEY_SEQUENCE)
            # Where each select item sits in the value, which the way with no paths is: the source itself.
            items = self._row_items(filled, source, expr, at) if source.kind == KEY_ROWS and not source.column else ()
            # The value itself and parts of it too: two ways, the whole (no paths) and the parts -- a way with paths
            # sits at those parts only.
            for paths in ([()] if "()" in source.paths or not parts else []) + ([parts] if parts else []):
                if source.kind == KEY_PARAMETER:
                    found.append(self._parameter(file, func, source.name, paths)._replace(loose=bool(paths) and loose))
                    continue
                found.append(
                    _Way(
                        source.kind,
                        name=source.name,
                        line=source.line,
                        site_owner=(
                            self.class_owner(file, func) if source.kind == KEY_SELF_FIELD else source.site_owner
                        ),
                        site_line=source.site_line,
                        paths=paths,
                        column=source.column,
                        attr=source.attr,
                        column_unread=source.column_unread,
                        loose=bool(paths) and loose,
                        items=() if paths else items,
                    )
                )
        return found

    def _row_items(
        self, filled: Any, source: KeySource, expr: ast.expr, at: ast.AST
    ) -> tuple[tuple[int, tuple[str, ...]], ...]:
        """:attr:`_Way.items` of *source*, a statement's rows *expr* holds where *at* runs and no one select item of
        them: where each select item sits in *expr*'s value, as the carry of that item alone reads it
        (:meth:`sqlwrite._Filled.column` reads the same carries for the item *expr* is)."""
        site = next((one for one in filled.sites if one.name == source.name), None)
        if site is None:
            return ()
        self._row_sites.setdefault(site.name, (filled, site))
        found = []
        for position in self._sqlwrite._positions(filled.items(site)):
            paths = filled._item(site, position).held(expr, at)
            if paths:
                found.append((position, tuple(self._sqlwrite._spelled_paths(paths))))
        return tuple(found)

    def _item_read(self, way: _Way) -> _Way:
        """*way*, a statement's rows its steps took one select item of whole (:attr:`_Way.items`), as that item: its
        column, as :meth:`sqlwrite._Filled.column` chooses it on the statement's select lists, with no steps or
        parts left -- the value is the item, as where the function reading it ran the statement itself.  Any other
        way as it is."""
        if way.kind != KEY_ROWS or way.column or not way.items:
            return way
        held = [position for position, paths in way.items if "()" in paths]
        found = self._row_sites.get(way.name)
        if not held or found is None:
            return way
        filled, site = found
        lists = filled.route_items(site, tuple(reversed(way.route)))
        column, attr, unread = self._sqlwrite._column_choice(lists, held, None, site, filled.attr)
        aggregate = self._sqlwrite._column_aggregate(lists, held) if not column else None
        return way._replace(
            column=column,
            attr=attr or way.attr,
            column_unread=unread,
            aggregate=aggregate,
            steps=(),
            paths=(),
            loose=False,
            items=(),
            texts=self._text_columns(lists, held, site) if unread == KEY_COLUMN_TEXTS else (),
        )

    def _route_column(self, way: _Way) -> _Way:
        """*way*, a statement's rows' item whose texts give it different columns (:attr:`_Way.texts`, one per select
        list of every run), as the runs of the routes it came back by choose it (:meth:`sqlwrite._Filled.route_items`),
        the item having been taken in the statement's function -- setHS06sec's ``startTime`` handed to getHS06sec and
        returned at JCM 1497, ``inActive`` true, is ``jobsactive4``'s.  One column where the routes' lists all give
        it; else the texts of the routes' lists alone, from which a reader names the subject (keycolumns: jobsActive4's
        and jobsDefined4's ``computingSite``, ``JobSpec.computingSite``).  As it is where a route spells a list every
        run's do not: the texts, one per list of every run's, say nothing of it."""
        if way.kind != KEY_ROWS or way.column_unread != KEY_COLUMN_TEXTS or not way.texts:
            return way
        found = self._row_sites.get(way.name)
        if found is None:
            return way
        filled, site = found
        every = filled.items(site)
        lists = filled.route_items(site, tuple(reversed(way.route)))
        if len(way.texts) != len(every) or any(items not in every for items in lists):
            return way
        columns = {text for items, text in zip(every, way.texts, strict=True) if items in lists}
        if not columns or "" in columns:
            return way
        if len(columns) == 1:
            (column,) = columns
            return way._replace(column=column, attr=filled.attr(column) or way.attr, column_unread="", texts=())
        return way._replace(texts=tuple(text for items, text in zip(every, way.texts, strict=True) if items in lists))

    def _field_end(self, way: _Way, depth: int = 0) -> list[_Way]:
        """*way*, an object end whose first step is a field, read through the last change on the way touching the
        field (:func:`_touches`): a store of it, its value (:meth:`_stored_value`); a row fill, the rows' column
        (:meth:`_row_field`), else -- the fill running whenever the making does -- the end marked ``filled``; none, the
        end marked ``made``.  Any other way, and an end the rules leave, as it is: an inner change of the field (an
        append into ``self.Files``) changed its object, not its binding; an end whose changes were dropped where it was
        stored, or an object a handler catches, knows no changes, not that none was made.  Each end once in
        :attr:`field_ends`, by what became of it."""
        if way.kind != KEY_OBJECT or way.paths or not way.steps or not way.steps[0].startswith("."):
            return [way]
        field = way.steps[0][1:]
        mark = (way.kind, way.name, way.line, way.site_owner, way.steps, tuple(one.at for one in way.changes))
        if way.levelled:
            self.field_ends["changes not carried"].add(mark)
            return [way]
        if way.caught:
            self.field_ends["caught: the raise not read"].add(mark)
            return [way]
        after = self._changed_after_put(way, field)
        if after:
            # Taken out of a container: a change made after the put, through the name put, is not among its changes.
            self.field_ends[f"taken out of a container: {after}"].add(mark)
            return [way]
        listed = self._row_attributes(way.site_owner)
        touching = [one for one in way.changes if _touches(one, field, listed)]
        if not touching:
            self.field_ends["untouched since made"].add(mark)
            return [way._replace(untouched=UNTOUCHED_MADE)]
        last = _constant_under_inner(touching, field) or touching[-1]
        through = (way.site_owner, field, tuple(way.steps[1:]))
        if last.kind == CHANGE_ROW:
            named = self._row_field(way)
            if named[0] is not way:
                self.field_ends["the rows' column"].add(mark)
                return [one._replace(read_through=one.read_through + (through,)) for one in named]
            if self._filled_always(way, last):
                self.field_ends["untouched since filled"].add(mark)
                return [way._replace(untouched=UNTOUCHED_FILLED)]
            self.field_ends["a fill not shown to run with the making"].add(mark)
            return [way]
        if last.kind == CHANGE_STORE and last.key == f".{field}":
            stored, why = self._stored_value(way, last) if depth < 3 else (None, "stores read three deep")
            if stored is None:
                self.field_ends[f"a store not taken: {why}"].add(mark)
                return [way]
            self.field_ends["the store's value"].add(mark)
            if any(step.startswith("[") for step in way.steps[1:]):
                # Taken as the read's steps are, without its element / key reading of them (``for k in d``).
                self.field_ends["the store's value, an element step after the field"].add(mark)
            return [
                end._replace(read_through=end.read_through + (through,))
                for one in stored
                for end in self._field_end(one, depth + 1)
            ]
        if last.kind == CHANGE_INNER:
            kind = "an inner change of the field"
        elif last.kind == CHANGE_DELETE:
            kind = "a delete of the field"
        else:
            kind = f"a change of the whole ({last.kind})"
        self.field_ends[kind].add(mark)
        return [way]

    def _changed_after_put(self, way: _Way, field: str) -> str:
        """Why *way*'s changes may miss one of its field, it having been taken out of a container (:attr:`_Way.put_at`):
        read after each put by the reader of changes (:func:`changes.object_changes`, the same calls) -- a change of a
        name the put put that touches the field (:func:`_touches`: a store, a method, an alias's, a call handed it),
        or of the name a path the put put is read off -- ``self`` too -- that may reach the path (:func:`_touches_path`:
        ``specs.append(tmp.spec)`` then ``tmp.spec.lfn = x``); a change of the container that may reach its elements
        (an inner change, an escape, an unread call, a method not of the builtin containers' own); a change touching
        the field of a name the target of a loop over the container binds (``for s in specs: s.lfn = x``, ``for i, s
        in enumerate(specs)``, ``for k, s in d.items()``, which the reader of changes does not give the container) --
        or a put whose values are not read, a loop over the container whose target binds other than names.
        ``specs.append(spec)`` then ``spec.lfn = "x"``: the element's changes end at the put.  Empty where none may."""
        if not way.put_at:
            return ""
        listed = self._row_attributes(way.site_owner)
        for place in way.put_at:
            file, _sep, number = place.rpartition(":")
            tree = self.trees.get(file)
            func = _innermost_function(tree, int(number)) if tree is not None and number.isdigit() else None
            put = _statement_holding(func, int(number)) if func is not None else None
            values = _put_values_of(put) if put is not None else None
            if func is None or put is None or values is None:
                return "the put not read"
            for name, first in _put_roots(values):
                if any(
                    _touches_path(one, first) if first else _touches(one, field, listed)
                    for one in self._object_changes(file, func, name, put)
                ):
                    return "a change after the put"
            container = _put_container_of(put)
            if container is None:
                continue
            if any(
                one.kind in (CHANGE_INNER, CHANGE_ESCAPED, CHANGE_UNREAD)
                or (one.kind == CHANGE_METHOD and one.what.rpartition(".")[2] not in _CONTAINER_OWN)
                for one in self._object_changes(file, func, container, put)
            ):
                return "a change of the container after the put"
            for loop in walk(func):
                if (
                    not isinstance(loop, (ast.For, ast.AsyncFor))
                    or not any(isinstance(one, ast.Name) and one.id == container for one in walk(loop.iter))
                    or not pathcond.leads_to(put, loop)
                ):
                    continue
                bound = _loop_names(loop.target)
                if bound is None:
                    return "a loop over the container not read"
                if any(
                    _touches(one, field, listed)
                    for name in bound
                    for one in self._object_changes(file, func, name, loop)
                ):
                    return "a change through an element after the put"
        return ""

    def _object_changes(self, file: str, func: ast.AST, name: str, first: ast.AST) -> list:
        """:func:`changes.object_changes` of *name* after *first* to the function's end, read once for each; a reading
        that fails is a change of the whole not read."""
        key = (file, id(func), name, id(first))
        held = self._after_changes.get(key)
        if held is None:
            try:
                held = list(changes_mod.object_changes(self.calls, file, func, name, first, None))
            except Exception as error:  # noqa: BLE001 -- as _safely
                held = [
                    changes_mod.ObjectChange(
                        file, getattr(first, "lineno", 0), CHANGE_UNREAD, changes_mod.EVERY, f"{type(error).__name__}: {error}"
                    )
                ]
            self._after_changes[key] = held
        return held

    def _stored_value(self, way: _Way, store: _Change) -> tuple[Optional[list[_Way]], str]:
        """The ways of what *store* puts into *way*'s field, at the read *way* was read at: where the store runs whenever
        the object's making does (:meth:`_filled_always`), read where the store is and taken out through each call
        on *way*'s route from the store's function outwards as a return is (:meth:`_at_call`), the steps after the
        field taken on them -- JobGenerator 1233's ``jobSpec.jediTaskID = taskSpec.jediTaskID``, read at 845 through
        doGenerate's return at 771, is 771's ``taskSpec.jediTaskID``.  ``(None, why)`` where it cannot be: a store not
        shown to run with the making, its value not read, its function not on the route, a call of the route not
        placed again."""
        if store.via or not self._filled_always(way, store):
            return None, "not shown to run with the making"
        ways = list(_put_value_of(store))
        if not ways:
            return None, "its value not read"
        file, _sep, number = store.at.rpartition(":")
        tree = self.trees.get(file)
        inner = _innermost_function(tree, int(number)) if tree is not None and number.isdigit() else None
        if inner is None:
            return None, "its function not on the route"
        resolved: list[tuple] = []
        for place in way.route:
            where, _sep, at = place.rpartition(":")
            caller_tree = self.trees.get(where)
            caller = _innermost_function(caller_tree, int(at)) if caller_tree is not None and at.isdigit() else None
            if caller is None:
                return None, "a call of the route not placed"
            resolved.append((where, caller, int(at)))
        started = False
        callee = inner
        for index in range(len(resolved) - 1, -1, -1):
            where, caller, at = resolved[index]
            found = self._route_call(where, caller, at, callee)
            if found is None:
                if not started:
                    continue
                return None, "a call of the route not placed"
            call, target, on_class = found
            started = True
            ways = self._at_call(ways, call, target, on_class, bind(call, target, on_class), where, caller)
            callee = caller
        if resolved and not started:
            return None, "its function not on the route"
        for step in way.steps[1:]:
            ways = _taken(ways, step)
        return ways, ""

    def _route_call(self, file: str, caller: ast.AST, line: int, callee: ast.AST) -> Optional[tuple]:
        """The call at *line* of *caller* (in *file*) that the corpus places at *callee*, with its target and whether
        it runs on a class: ``(call, target, on_class)``; ``None`` where none there is.  Placed without the classes
        ``self`` may be there (a read gives them; this does not): a ``self.helper()`` placed otherwise is a miss, said
        as a call not placed.  Read once for each."""
        key = (file, id(caller), line, id(callee))
        if key not in self._route_calls:
            self._route_calls[key] = self._route_call_read(file, caller, line, callee)
        return self._route_calls[key]

    def _route_call_read(self, file: str, caller: ast.AST, line: int, callee: ast.AST) -> Optional[tuple]:
        for node in walk(caller):
            if isinstance(node, ast.Call) and node.lineno == line:
                try:
                    placed = self.calls.callees(file, caller, node)
                except Exception:  # noqa: BLE001 -- a call not placed is no route call here
                    continue
                for target in placed.targets:
                    if target.func is callee:
                        return node, target, placed.on_class
        return None

    def _row_field(self, way: _Way) -> list[_Way]:
        """*way*, an object a row read filled whose first step is a field, as that field's column on the rows the read
        took: ``tmpFileSpec.pack(resF)`` at 2671 on the object made at 2670, ``resF`` a row of the statement at 2666,
        makes ``tmpFileSpec.jediTaskID`` the rows' ``jedi_dataset_contents.jeditaskid`` -- the fill's end (its line and
        the statement), the way's route, the steps after the field; one way for each statement whose rows the fill
        takes, each passing these checks.  Only where the fill runs whenever the making does
        (:meth:`_filled_always`); the statement reads one table that has the column, and its select list is the
        class's own ``columnNames()``, no argument (:meth:`_selects_columns_of`) -- the row read fills the attributes
        by position, so a field is the column of its name only there; the class lists the field among them
        (``_attributes``); and no change after the fill touches the field: a store of it or of the whole, a method, an
        escape, an unread call (:func:`_way_ties`' rule).  Any other way as it is."""
        if way.kind != KEY_OBJECT or way.paths or not way.steps or not way.steps[0].startswith("."):
            return [way]
        fills = [index for index, change in enumerate(way.changes) if change.kind == CHANGE_ROW]
        if not fills:
            return [way]
        field = way.steps[0][1:]
        change = way.changes[fills[-1]]
        if any(
            one.kind in (CHANGE_METHOD, CHANGE_ESCAPED, CHANGE_UNREAD) or one.key in ("*", f".{field}")
            for one in way.changes[fills[-1] + 1 :]
        ):
            return [way]
        if change.via or change.pending is not None or not change.value:
            return [way]
        cls = way.site_owner.rpartition("::")[2]
        if field not in self._row_attributes(way.site_owner) or not self._filled_always(way, change):
            return [way]
        ways = []
        # The rows of each statement the fetch takes (an ``if`` running one of two reads before it: sql.tails).
        for filled in change.value:
            if filled.kind != KEY_ROWS or filled.steps or filled.paths or filled.route or filled.through:
                return [way]
            found = self._row_sites.get(filled.name)
            if found is None or len(found[1].tables) != 1:
                return [way]
            reading, site = found
            table = site.tables[0].rpartition(".")[2].lower()
            if field.lower() not in sqltext.table_columns(table) or not self._selects_columns_of(reading, site, cls):
                return [way]
            ways.append(
                filled._replace(
                    column=f"{table}.{field.lower()}",
                    column_unread="",
                    steps=way.steps[1:],
                    route=way.route,
                    items=(),
                    texts=(),
                )
            )
        return ways

    def _filled_always(self, way: _Way, change: _Change) -> bool:
        """Whether the fill *change* runs whenever *way*'s object is made: the two statements in one block of one
        function, the fill after, and nothing between them that may leave the block -- a ``return``, ``continue``,
        ``break`` or ``raise`` in them.  ``tmpFileSpec = JediFileSpec()`` then ``tmpFileSpec.pack(resF)``, side by
        side; not a fill under a test of its own.

        Where the way went through a copy in the fill's function before the fill (:data:`THROUGH_COPY`, the last such),
        the copy is the object made: a copy is a new object, the fills after it are its own.  doGenerateBuild (pin s)
        makes lib_file_spec at 2069 and returns early at 2094 when its insert fails; ``runFileSpec =
        copy.copy(lib_file_spec)`` at 2131, then ``runFileSpec.type = "input"`` at 2134 -- the store runs whenever
        the copy is made."""
        file, _sep, number = change.at.rpartition(":")
        tree = self.trees.get(file)
        if tree is None or not number.isdigit():
            return False
        func = _innermost_function(tree, int(number))
        if func is None:
            return False
        copies = [
            int(at)
            for one in way.through
            if one.gives == THROUGH_COPY
            for where, _sep, at in [one.at.rpartition(":")]
            if where == file and at.isdigit() and int(at) < int(number) and _innermost_function(tree, int(at)) is func
        ]
        if copies:
            making = max(copies)
        # The making's line is its own file's: another file's line says nothing of the change's function.
        elif way.line is None or way.end_file != file or _innermost_function(tree, way.line) is not func:
            return False
        else:
            making = way.line
        made, fill = _statement_holding(func, making), _statement_holding(func, int(number))
        parent = getattr(fill, "parent", None)
        if made is None or fill is None or getattr(made, "parent", None) is not parent:
            return False
        block = next(
            (
                body
                for body in (getattr(parent, name, None) for name in ("body", "orelse", "finalbody"))
                if isinstance(body, list) and any(one is made for one in body) and any(one is fill for one in body)
            ),
            None,
        )
        if block is None:
            return False
        first, last = (next(index for index, one in enumerate(block) if one is node) for node in (made, fill))
        return first < last and not any(
            isinstance(node, (ast.Return, ast.Continue, ast.Break, ast.Raise))
            for between in block[first + 1 : last]
            for node in own_nodes(between)
        )

    def _selects_columns_of(self, reading: Any, site: ReadSiteNode, cls: str) -> bool:
        """Whether each text *site*'s statement runs selects ``cls.columnNames()`` alone, with no argument: every
        piece of its select list came through that call (``f"SELECT {JediFileSpec.columnNames()} FROM ..."``).  An
        argument changes which attributes the columns are (``skipDefaultAttr=True``), and another class's or another
        expression's columns are not the row read's attributes by position."""
        from bamboo.codemap.panda import sql

        key = (site.name, cls)
        held = self._column_selects.get(key)
        if held is not None:
            return held
        runs = [run for run in sql.executions(reading.func) if run.call.lineno == site.anchor.line_start]
        held = bool(runs)
        for run in runs:
            head = re.match(r"\s*SELECT\s+", run.sql, re.IGNORECASE)
            end = run.sql.upper().find(" FROM ", head.end()) if head is not None else -1
            if head is None or end < 0 or not any(start < end and stop > head.end() for start, stop, _way in run.pieces):
                held = False
                break
            if not all(
                any(_columns_call(node, cls) for node in way)
                for start, stop, way in run.pieces
                if start < end and stop > head.end()
            ):
                held = False
                break
        self._column_selects[key] = held
        return held

    def _row_attributes(self, owner: str) -> tuple[str, ...]:
        """The attributes the class *owner* (``file::Class``) lists for its row read to fill, its ``_attributes``
        literal; none where it has no such literal (an expression, a name)."""
        found = self._class_at(owner)
        if found is None:
            return ()
        for node in found[1].body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "_attributes"
                and isinstance(node.value, (ast.Tuple, ast.List))
            ):
                return tuple(
                    one.value for one in node.value.elts if isinstance(one, ast.Constant) and isinstance(one.value, str)
                )
        return ()

    def _text_columns(self, lists: tuple, held: list[int], site: ReadSiteNode) -> tuple[str, ...]:
        """The column, ``table.column`` lowered, the select item at *held* is on each of *lists* (:attr:`_Way.texts`),
        as :func:`sqlwrite._column_choice` chooses it on one; empty on a list with none."""
        return tuple(
            self._sqlwrite._item_choice(items, [number for number in held if number < len(items)], None, site)[0]
            for items in lists
        )

    def _cursors(self, file: str, func: ast.AST) -> set[str]:
        held = self._cursor_fields.get(id(func))
        if held is None:
            held = self._cursor_fields[id(func)] = {
                f"self.{node.func.value.attr}"
                for node in walk(func)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Attribute)
                and isinstance(node.func.value.value, ast.Name)
                and node.func.value.value.id == "self"
                and self.record.is_database(file, node)
            }
        return held

    def _rows(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST
    ) -> list[_Way]:
        return [
            one
            for one in self._sources(expr, at, file, func)
            if one.kind in (KEY_ROWS, KEY_SEQUENCE)
        ]

    # -- the reading ---------------------------------------------------------

    def read(self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()) -> list[_Way]:
        """The ways of *expr*, read where *at* runs in *func*; one ending at *func*'s own parameter is kind
        ``parameter``.  Each end made here is placed in *file* (:func:`_placed_in`).  *selves*: the classes ``self``
        can be in *func*, as the call entering it placed it (:data:`_Selves`); a call there is placed, and what may
        change a name's object in place is read, for them.  A statement's rows whose steps took one select item whole
        are that item (:meth:`_item_read`); a field of an object is read through the last change touching it
        (:meth:`_field_end`); an element of a literal made empty that a function returns itself is none
        (:func:`_without_empty_elements`)."""
        ways = [
            self._route_column(self._item_read(one))
            for one in _placed_in(self._ways_of(expr, at, file, func, selves=selves), file, func)
        ]
        return _without_empty_elements([field for one in ways for field in self._field_end(one)])

    def changed_values(
        self, file: str, func: ast.AST, at: ast.AST, chain: ast.expr
    ) -> tuple[Optional[list[object]], str]:
        """The values an only-changed write of the object puts for the attribute *chain* (``job.jobStatus``) read at
        *at*, and why not where they are not read.  Each way as :meth:`_field_end` leaves the field's end: an assigned
        constant puts itself; the field as its row filled it (the rows' column, the last change touching it the fill)
        or untouched since the object was made or filled puts nothing -- it is not among the changed attributes
        (``peekJob`` packs the row, then sets ``jobParameters`` and adds files, not ``jobStatus``); a ``None`` the
        attribute is read off raises there, so its way reaches no write.  None where a way is none of these
        (:meth:`bamboo.codemap.excluded.Excluder.by_own_text`)."""
        if not isinstance(chain, ast.Attribute):
            return None, "not an attribute"
        ways = self._safely(chain, at, file, func)
        if not ways:
            return None, "no way"
        found: list[object] = []
        for way in ways:
            if way.untouched in (UNTOUCHED_MADE, UNTOUCHED_FILLED):
                continue
            if way.kind == KEY_ROWS and not way.steps and not way.paths:
                continue
            if way.kind == KEY_CONSTANT and not way.paths:
                try:
                    held = ast.literal_eval(way.name)
                except (ValueError, SyntaxError):
                    return None, f"a constant not read: {way.name}"
                if way.steps:
                    if held is None:
                        continue
                    return None, f"a step of a constant: {way.name}{''.join(way.steps)}"
                found.append(held)
                continue
            return None, f"a way ending at {way.kind} {way.name}{''.join(way.steps)}".strip()
        return found, ""

    def binding_rows(self, expr: ast.Name, site: ast.AST, file: str, func: ast.AST) -> tuple[list[RowItem], bool]:
        """What the binding *site* of *func*, reaching the read *expr*, gives it, read as a statement's rows: a
        :class:`RowItem` for each way ending at rows, and whether every way does.  A reader naming the column a
        value is (:mod:`bamboo.codemap.panda.keycolumns`) reads so a binding it reads no further -- a loop's target,
        a call's value -- where the same value is the select item a guard's way names (``for (id,) in res``).  A way
        through a call or an operator that makes another value of the item -- a text holding it, a sum -- is not the
        item whole; a copy and the same value as another type (``int(row[0])``) are (:data:`_SAME_VALUE`)."""
        ways = [self._item_read(one) for one in self._bound(expr, expr, site, file, func) if one.kind != KEY_CONTAINER]
        items = []
        for one in ways:
            if one.kind != KEY_ROWS:
                continue
            made = next((through.gives for through in one.through if through.gives not in _SAME_VALUE), "")
            whole = not made and not one.steps and not one.loose and all(path in ("", "()") for path in one.paths)
            items.append(
                RowItem(one.name, one.column, one.attr, one.column_unread, whole, made, one.aggregate, one.texts)
            )
        return items, bool(ways) and len(items) == len(ways)

    def _ways_of(self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()) -> list[_Way]:
        if isinstance(expr, ast.Constant):
            return [
                _Way(
                    KEY_CONSTANT,
                    name=repr(expr.value),
                    line=getattr(expr, "lineno", None),
                )
            ]
        if not isinstance(func, _FUNCTIONS):
            return [
                _Way(
                    KEY_UNKNOWN,
                    name=ast.unparse(expr),
                    line=getattr(expr, "lineno", None),
                )
            ]
        mark = (id(func), id(expr))
        if mark in self._active:
            return [
                _stop(
                    "cycle",
                    ast.unparse(expr),
                    at=f"{file}:{getattr(expr, 'lineno', '')}",
                )
            ]
        self._active.add(mark)
        try:
            return self._read(expr, at, file, func, selves=selves)
        finally:
            self._active.discard(mark)

    def _read(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        if isinstance(expr, ast.Name):
            return self._name(expr, at, file, func, selves=selves)
        # A literal is read by its elements before the carry is asked whether it is rows: ``return retVal, retMsg``,
        # whose ``retMsg`` holds a row's value, holds ``retVal`` too.
        placed = self._placed(expr, at, file, func, selves=selves)
        if placed is not None:
            return placed
        rows = self._rows(expr, at, file, func)
        if any(not one.paths for one in rows):
            if not self._several_bound(expr, func):
                return rows
            # The carry follows the rows, not a name's other bindings: getScoutJobData_JEDI's ``float(maxWallTime) *
            # 1.5`` at 950 holds the scouts' rows by 942 and ``0`` by 949.  Read by its form, the rows come by their own
            # binding, chosen; the carry's are kept beside only where the form reaches none.
            formed = self._formed(expr, at, file, func, selves=selves)
            if any(one.kind in (KEY_ROWS, KEY_SEQUENCE) for one in formed):
                return formed
            return formed + [one for one in rows if one not in formed]
        # Rows the carry says sit only at parts of the value are not the value -- a task a tuple in a map's list holds,
        # its template fetched: the value is read by its form, and the parts' ways are kept beside it, so a step past
        # them takes the part (``sorted(new_ids)``'s ``[*]`` is the sequence's value).
        formed = self._formed(expr, at, file, func, selves=selves)
        return formed + [one for one in rows if one not in formed]

    def _several_bound(self, expr: ast.expr, func: ast.AST) -> bool:
        """Whether a local *expr* reads is given its value by more than one binding where it reads it
        (:func:`pathcond.held_at`; the function's entry only for a parameter, as it gives a local none): then rows the
        carry says *expr* holds are one of its values, not all of them."""
        key = (id(func), id(expr))
        kept = self._several.get(key)
        if kept is not None and kept[0] is expr:
            return kept[1]
        held = False
        parameters = _parameters(func)
        for node in ast.walk(expr):
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)):
                continue
            if getattr(node, "parent", None) is None or not _binds(func, node.id):
                continue
            try:
                sites = pathcond.held_at(func, node.id, node).sites  # type: ignore[arg-type]
            except ValueError:
                continue
            entry = func.args  # type: ignore[attr-defined]
            giving = [site for site in sites if site is not entry or node.id in parameters]
            if len(giving) > 1:
                held = True
                break
        self._several[key] = (expr, held)
        return held

    def _formed(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of *expr*, not a name or a literal holding values, read by its form: a call's, an element's or
        an attribute's, a comprehension's, an operator's, an f-string's; what the carry says of another."""
        line = getattr(expr, "lineno", None)
        if isinstance(expr, ast.Call):
            return self._call(expr, file, func, selves=selves)
        field = self._process_field(file, expr) if isinstance(expr, ast.Subscript) else None
        if field is not None:
            # A field of a recorded process list's items (factories.process_fields): the record's value, held in
            # process_items -- ``cloud = items[3]`` in JediMaster.start's jobgen loop.
            listed, walked, field_index = field
            loop_file, _, loop_line = walked.rpartition(":")
            return [
                _Way(
                    KEY_PROCESS_FIELD, name=listed, line=line, site_owner=loop_file, site_line=int(loop_line),
                    steps=(f"[{field_index}]",), end_file=file,
                )
            ]
        if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Slice):
            # A slice of a list or a text is one of its kind holding what it holds, not an element: the value itself.
            return self.read(expr.value, at, file, func, selves=selves)
        if isinstance(expr, ast.Subscript):
            parted = self._regex_part(expr, file, func, selves=selves)
            if parted is not None:
                return parted
        if isinstance(expr, (ast.Subscript, ast.Attribute)) and not (
            isinstance(expr.value, ast.Name) and expr.value.id in ("self", "cls")
        ):
            position = _index(expr)
            if position is not None:
                chosen = self._element(expr.value, position, at, file, func, selves=selves)
                if chosen is not None:
                    return chosen
            if isinstance(expr, ast.Attribute):
                returned = self._returned_field(expr, at, file, func, selves=selves)
                if returned is not None:
                    return returned
            select = None
            if isinstance(expr, ast.Subscript):
                index = expr.slice
                step = (
                    f"[{index.value!r}]" if isinstance(index, ast.Constant) else "[*]"
                )
                if step == "[*]" and _computed(index):
                    select = self._selection(file, func, expr, index)
            else:
                step = f".{expr.attr}"
            unread = _Way(KEY_ATTRIBUTE if isinstance(expr, ast.Attribute) else KEY_UNKNOWN, ast.unparse(expr), line)
            ways = self.read(expr.value, at, file, func, selves=selves)
            taken = _taken(ways, step, unread=unread, select=select)
            if getattr(expr, "spread_item", False) and len(taken) == 1 and taken[0] is unread and _displayed_whole(ways):
                # A spread's item no display of the spread holds (calls.spread_items), every way of it a display the
                # reading knows whole: the spread does not fill the parameter -- a list display shorter, a dict
                # display without the key -- and hands it nothing.  Anywhere else the part is not known: unread.
                return []
            return taken
        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # A new collection of the element's values: the element's ways, through the comprehension.
            element = expr.value if isinstance(expr, ast.DictComp) else expr.elt
            made = _Through(_COMPREHENSIONS[type(expr)], f"{file}:{line}", THROUGH_COMPUTED)
            return _through(self.read(element, element, file, func, selves=selves), made)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return self._added(_added_sides(expr), at, f"{file}:{line}", file, func, selves=selves)
        if isinstance(expr, ast.BinOp) and type(expr.op) in _OPERATORS:
            # Another arithmetic operator's value is computed from both operands, not either of them itself.
            made = _operation(expr.op, expr.left, f"{file}:{line}")
            return _through(self.read(expr.left, at, file, func, selves=selves), made) + _through(
                self.read(expr.right, at, file, func, selves=selves), _right(made)
            )
        if isinstance(expr, ast.JoinedStr) and expr.values:
            return self._formatted(expr, at, f"{file}:{line}", file, func, selves=selves)
        found = [
            self._carried_parameter(one, expr, at, file, func, selves=selves) if one.kind == KEY_PARAMETER else one
            for one in self._sources(expr, at, file, func)
        ]
        empty = _empty_literal(expr)
        returned_empty = bool(empty) and _returned_literal(expr)
        if empty:
            found = [
                one._replace(made_empty=empty, returned_empty=returned_empty) if one.kind == KEY_UNKNOWN else one
                for one in found
            ]
        return found or [
            _Way(
                KEY_ATTRIBUTE if isinstance(expr, ast.Attribute) else KEY_UNKNOWN,
                ast.unparse(expr),
                line,
                made_empty=empty,
                returned_empty=returned_empty,
            )
        ]

    def _carried_parameter(
        self, way: _Way, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> _Way:
        """*way*, a parameter the carry says *expr* holds where *at* runs, levelled where the function may change it
        in place from its entry to the read: those changes are not on the way (``return self.held`` after ``self.held
        = spec; spec.lfn = "z"``), so a field of what the call hands it is left as it is (:meth:`_field_end`)."""
        last = _statement_of(expr if getattr(expr, "parent", None) is not None else at)
        if last is None or _unchanging(func, way.name, func.args, [way]):  # type: ignore[attr-defined]
            return way
        changed = self._changed(file, func, way.name, func.args, last, selves=selves)  # type: ignore[attr-defined]
        self.entry_changes["a parameter the carry reads, changed" if changed else "a parameter the carry reads"].add(
            (owner_of(file, func), getattr(at, "lineno", 0), way.name)
        )
        return way._replace(levelled=True) if changed else way

    def _placed(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> Optional[list[_Way]]:
        """The ways of a literal holding values -- a list's, a tuple's or a set's elements, a dict's values and keys,
        no ``*`` or ``**`` among them -- or of an ``if`` expression or an ``or`` / ``and``, read here, not asked of the
        carry, which says only where a source or a part of it sits: each element's ways at its place (:func:`_at`) --
        ``[i]`` of a list or a tuple, ``[*]`` of a set, a dict's value at ``['k']`` (:func:`_key_spot`) and its key
        at ``[key]`` --, after the literal's own way, the value itself (:data:`KEY_CONTAINER`); either branch's of an
        ``if`` expression; each operand's of an ``or`` or an ``and``, whose
        value is one of them (``spec.nFiles or 0`` holds ``spec.nFiles`` or ``0``).  ``[taskSpec.site]`` holds
        ``taskSpec.site``, not ``taskSpec``.  ``None`` for another expression, an empty literal too
        (:func:`_empty_literal`)."""
        if isinstance(expr, ast.IfExp):
            return self.read(expr.body, at, file, func, selves=selves) + self.read(
                expr.orelse, at, file, func, selves=selves
            )
        if isinstance(expr, ast.BoolOp):
            return [
                way
                for one in expr.values
                for way in self.read(one, at, file, func, selves=selves)
            ]
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            if not expr.elts or any(isinstance(one, ast.Starred) for one in expr.elts):
                return None
            spots = [("[*]" if isinstance(expr, ast.Set) else f"[{index}]", one) for index, one in enumerate(expr.elts)]
        elif isinstance(expr, ast.Dict):
            if not expr.keys or any(key is None for key in expr.keys):
                return None
            from bamboo.codemap.panda.recognizers.sqlwrite import KEY_STEP

            spots = []
            for key, value in zip(expr.keys, expr.values, strict=True):
                assert key is not None
                spots += [(_key_spot(key), value), (KEY_STEP, key)]
        else:
            return None
        built = _Way(KEY_CONTAINER, ast.unparse(expr), getattr(expr, "lineno", None))
        return [built] + [
            placed for spot, one in spots for placed in _at(spot, self.read(one, at, file, func, selves=selves))
        ]

    def _added(
        self, sides: Iterable[ast.expr], at: ast.AST, place: str, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of the ``+`` at *place* of *sides* (``a + b + c``'s three), read here, not asked of the carry:
        each side's, through the ``+`` (:func:`_through`, :func:`_operation`) -- a number or a text computed from
        them, or a sequence joined of them, whose element is a side's (:func:`_step`).  ``ret_head + ret_tail`` holds
        the rows both hold; ``job.attemptNr + 1`` is computed from ``job.attemptNr`` and ``1``."""
        made = _Through(_ADD, place, THROUGH_ADDED)
        return _through([one for side in sides for one in self.read(side, at, file, func, selves=selves)], made)

    def _formatted(
        self, expr: ast.JoinedStr, at: ast.AST, place: str, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of the f-string *expr* at *place*, read here, not asked of the carry: each part's -- a ``{}``'s
        value and a literal part, a constant --, through the f-string (:data:`THROUGH_TEXT`, a text holding it).
        ``f'killed by {user}'`` holds ``user`` and ``'killed by '``, not ``user`` itself."""
        parts = [one.value if isinstance(one, ast.FormattedValue) else one for one in expr.values]
        made = _Through(_FORMATTED, place, THROUGH_TEXT)
        return _through([one for part in parts for one in self.read(part, at, file, func, selves=selves)], made)

    def _accumulated(
        self, expr: ast.Name, site: ast.AugAssign, file: str, func: ast.AST, seen: set[int], selves: _Selves = ()
    ) -> list[_Way]:
        """What ``x op= b`` (*site*) leaves *expr*: the operator's value (:func:`_operation`) of what ``x`` held
        before and ``b`` -- a ``+=`` a ``+`` (:meth:`_added`), a ``*=`` computed from both (``max_walltime *= ...``
        holds no ``taskSpec`` itself).  An augmented assignment of the name reaching it is read the same way, each
        once (``scanSiteList += ...`` in a loop), through this one's operator too where its own is another one:
        ``x *= 2`` then ``x += 1`` is a ``+`` of a ``*``."""
        seen.add(id(site))
        made = _operation(site.op, site.target, f"{file}:{site.lineno}")
        found = _through(self.read(site.value, site, file, func, selves=selves), _right(made))
        for before in pathcond.held_at(func, expr.id, site).sites:  # type: ignore[arg-type]
            if id(before) in seen:
                continue
            if (
                isinstance(before, ast.AugAssign)
                and isinstance(before.target, ast.Name)
                and before.target.id == expr.id
            ):
                earlier = self._accumulated(expr, before, file, func, seen, selves=selves)
                found += earlier if type(before.op) is type(site.op) else _through(earlier, made)
                continue
            found += _through(self._site_ways(expr, site, before, file, func, site, selves=selves), made)
        return found

    def _returned_field(
        self, expr: ast.Attribute, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> Optional[list[_Way]]:
        """The ways of a field of what a call of the corpus returns, read in the callee at its returns as that field
        -- a field the callee filled from a row (``taskSpec.pack(res)``) is the row's column --: of the call, of its
        element at a constant index, or of a name every reaching binding of which gives it one of these
        (``tmpStat, taskSpec = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID)``); ``None`` else, for the field's
        step to be taken on the value's ways."""
        value = expr.value
        called = self._called_at(value, file, func, selves=selves)
        if called is not None:
            return self._call(called[0], file, func, called[1], field=expr.attr, selves=selves)
        if not isinstance(value, ast.Name) or value.id in ("self", "cls") or not _bound_here(func, value.id):
            return None
        point = value if getattr(value, "parent", None) is not None else at
        bound: list[tuple[ast.AST, tuple[ast.Call, Optional[int]]]] = []
        for site in pathcond.held_at(func, value.id, point).sites:  # type: ignore[arg-type]
            if not isinstance(site, (ast.Assign, ast.AnnAssign)):
                return None
            given = next(
                (
                    held
                    for target, held in pathcond.assigned_targets(site)
                    if isinstance(target, ast.Name) and target.id == value.id
                ),
                None,
            )
            called = self._called_at(given, file, func, selves=selves) if given is not None else None
            if called is None:
                return None
            bound.append((site, called))
        if not bound:
            return None
        last = _statement_of(point)
        if any(
            _touches(one, expr.attr)
            for site, _called in bound
            for one in self._changed(file, func, value.id, site, last, selves=selves)
        ):
            # The callee's field, read at its returns, is read there through its own changes (:meth:`_field_end`):
            # one the caller makes between may touch it (``x = make(); x.lfn = "set"; x.lfn``) -- the field is taken
            # off the name's ways, which carry them.
            return None
        found: list[_Way] = []
        for site, (call, index) in bound:
            ways = self._call(call, file, func, index, field=expr.attr, selves=selves)
            ways = self._with_changes(value, site, ways, file, func, last, selves=selves)
            found += self._status_kept(value.id, point, site, file, func, ways, selves=selves)
        return found

    def _called_at(
        self, expr: ast.expr, file: str, func: ast.AST, selves: _Selves = ()
    ) -> Optional[tuple[ast.Call, Optional[int]]]:
        """*expr* as a call of the corpus that returns (not the database's, not a generator's), with the constant
        index of its element *expr* takes, if any; else ``None``."""
        index = _index(expr)
        call = expr.value if index is not None else expr  # type: ignore[attr-defined]
        if not isinstance(call, ast.Call):
            return None
        if self.record is not None and self.record.is_database(file, call):
            return None
        placed = self.calls.callees(file, func, call, bound=selves)
        if not placed.targets or placed.thread or any(self._is_generator(one) for one in placed.targets):
            return None
        return call, index

    def _element(
        self,
        value: ast.expr,
        index: int,
        at: ast.AST,
        file: str,
        func: ast.AST,
        field: Optional[str] = None,
        selves: _Selves = (),
    ) -> Optional[list[_Way]]:
        """The ways of *value*'s element at a constant *index* where a tuple or list literal gives it: the literal's
        own, a name's binding to one (each binding: the others' ways with the step ``[index]``), a call's returns
        (each return: the same); ``None`` where nothing does, for the caller to add the step.  ``retEvS, retNewPandaID
        = self.ppEventServiceJob(...)`` reads the call's returned ``(9, jobSpec.PandaID)``'s ``jobSpec.PandaID``, not
        the tuple.  With *field*, the ways of that field of the element (:meth:`_returned_field`)."""
        if isinstance(value, (ast.Tuple, ast.List)):
            element = _literal_element(value, index)
            return self.read(_field_of(element, field), at, file, func, selves=selves) if element is not None else None
        if isinstance(value, ast.Call):
            placed = self.calls.callees(file, func, value, bound=selves)
            if not placed.targets or placed.thread:
                return None
            return self._call(value, file, func, index, field=field, selves=selves)
        if not isinstance(value, ast.Name) or value.id in ("self", "cls") or not _bound_here(func, value.id):
            return None
        point = value if getattr(value, "parent", None) is not None else at
        sites = pathcond.held_at(func, value.id, point).sites  # type: ignore[arg-type]
        # A binding to a call of the corpus gives the call's element: TaskBuffer's ``ret = proxy.f(...)`` then
        # ``return ret`` hands the proxy's ``return retVal, retMsg`` element by element, its prints with it.
        last = _statement_of(point)
        # A name the function may change in place between its binding and the read is read through its ways, which
        # carry those changes, not through the callee's element read at its returns.
        called = {
            id(site): self._element(call, index, site, file, func, field, selves)
            for site in sites
            if (call := _call_of(site, value.id)) is not None
            and not self._changed(file, func, value.id, site, last, selves=selves)
        }
        if not any(
            _literal_element(_literal_of(site, value.id), index) is not None or called.get(id(site)) is not None
            for site in sites
        ):
            return None
        found: list[_Way] = []
        for site in sites:
            element = _literal_element(_literal_of(site, value.id), index)
            from_call = called.get(id(site))
            if element is not None:
                found += self.read(_field_of(element, field), site, file, func, selves=selves)
            elif from_call is not None:
                found += self._status_kept(value.id, point, site, file, func, from_call, selves=selves)
            else:
                ways = self._stepped(
                    self._site_ways(value, point, site, file, func, last, selves=selves), f"[{index!r}]"
                )
                found += self._of_field(ways, field)
        return found

    def _name(
        self, expr: ast.Name, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        if expr.id in ("self", "cls"):
            return [_Way(KEY_SELF_FIELD, name=expr.id, line=expr.lineno, site_owner=self.class_owner(file, func))]
        point = expr if getattr(expr, "parent", None) is not None else at
        if (
            expr.id not in _parameters(func)
            and not _binds(func, expr.id)
            and pathcond.comprehension_clause(func, expr.id, point) is None
        ):
            outer = (
                None
                if expr.id in pathcond.declared_names(func)[0]
                else pathcond.closure_scope(func, expr.id, _holds)
            )
            if outer is not None:
                return self._closure(expr, file, outer)
            return [_Way(KEY_GLOBAL, name=expr.id, line=expr.lineno)]
        last = _statement_of(point)
        if any(one.kind == pathcond.BIND_WALRUS and not one.nested for one in pathcond.bindings(func, expr.id)):
            walrus = _walrus_before(expr.id, point, last)
            if walrus is not None:
                return self._own_test_kept(
                    expr.id, point, file, func, self._site_ways(expr, point, walrus, file, func, last, selves=selves)
                )
        found: list[_Way] = []
        left: list[int] = []
        sites = pathcond.held_at(func, expr.id, point).sites  # type: ignore[arg-type]
        for site in sites:
            ways = self._site_ways(expr, point, site, file, func, last, selves=selves)
            ways, tests = self._left_after_binding(expr.id, point, site, file, func, ways)
            left += tests
            found += _chosen(ways, file, site) if len(sites) > 1 else ways
        if left and not found:
            here = f"{file}:{getattr(point, 'lineno', 0)}"
            return [_stop("ruled_out", expr.id, what=", ".join(map(str, sorted(set(left)))), at=here)]
        return self._own_test_kept(expr.id, point, file, func, found)

    def _left_after_binding(
        self, name: str, point: ast.AST, site: ast.AST, file: str, func: ast.AST, ways: list[_Way]
    ) -> tuple[list[_Way], list[int]]:
        """*ways* of the binding *site* of *name* read at *point*, but each ending at a constant that an ``if`` after
        the binding rules out by leaving the function (:func:`_left_after`): get_initial_global_share's 144 binds
        ``gshare`` to get_share_for_task's ``"Undefined"`` among its values, and 145 raises on it, so its ``return
        gshare`` never gives it -- :meth:`_own_test_kept`'s rule, for a test on the binding's way rather than the
        read's.  Left out, each counted (:attr:`own_ruled`), with the lines of the tests that did."""
        if not isinstance(site, ast.stmt) or not any(_own_constant(one) for one in ways):
            return ways, []
        known = self._known(file, func)
        at = f"{file}:{getattr(point, 'lineno', 0)}"
        kept: list[_Way] = []
        tests: list[int] = []
        for way in ways:
            value = _own_constant(way)
            test = _left_after(site, point, func, name, value[0], known) if value is not None else None
            if test is None:
                kept.append(way)
                continue
            self.own_ruled["left out after its binding"].add((at, name, way.name, way.line, way.route))
            tests.append(test.lineno)
        return kept, tests

    def _closure(self, expr: ast.Name, file: str, outer: ast.AST) -> list[_Way]:
        """The ways of a name *expr*'s function reads from *outer*, the enclosing function holding it
        (:func:`pathcond.closure_scope`): *outer*'s parameter, read as its own, where it is one, and each binding
        of *outer*'s own statements -- the nested function may run after any of them, so none is chosen by where the
        name is read --, each read where it is made, what changes the object in place after it not carried.
        ``AdderThread.run``'s ``time_limit=lock_interval`` is ``add_main.main``'s ``lock_interval = 10`` at 57.  A
        binding by a form not read (an import, a ``def``) is a stop ``unread_binding``, as at a function's entry
        (:meth:`_bound`).  The read's ``self`` bindings are not *outer*'s, so none is carried there."""
        held = expr.id in _parameters(outer)
        sites = [one.site for one in pathcond.bindings(outer, expr.id) if not one.nested]
        several = len(sites) + held > 1
        found: list[_Way] = [self._parameter(file, outer, expr.id)] if held else []
        for site in sites:
            ways = self._site_ways(expr, site, site, file, outer, None)
            found += _chosen(ways, file, site) if several else ways
        form = _declared_or_unread(outer)[1].get(expr.id)
        if form is not None:
            found.append(_stop("unread_binding", expr.id, what=form, at=f"{file}:{expr.lineno}"))
        return found

    def _site_ways(
        self, expr: ast.Name, point: ast.AST, site: ast.AST, file: str, func: ast.AST, last: Optional[ast.stmt],
        selves: _Selves = (),
    ) -> list[_Way]:
        """The ways *site*, a binding reaching the read at *point*, gives *expr*, with what may change the object
        in place between -- but those a test of the status *site* unpacks with them rules out there
        (:meth:`_status_kept`)."""
        ways = self._with_changes(
            expr, site, self._bound(expr, point, site, file, func, selves=selves), file, func, last, selves=selves
        )
        return self._status_kept(expr.id, point, site, file, func, ways, selves=selves)

    def _own_test_kept(self, name: str, point: ast.AST, file: str, func: ast.AST, ways: list[_Way]) -> list[_Way]:
        """*ways* of *name* read at *point* -- every binding's reaching it --, but each ending at a constant -- the value itself: no step taken, nothing
        made of it on the way but a copy or the same value as another type -- that a test of *name* rules out there:
        AtlasBrokerUtils 729's ``workflow_spec``, read under ``if workflow_spec is not None:``, does not hold
        get_workflow's ``return None``.  The tests as :func:`pathcond.ruled_out_on` reads them (an ``if`` holding
        *point*, an ``if`` before it that leaves, no binding of *name* between), the constants they read put by their
        texts (:meth:`_known`) -- :meth:`_status_kept`'s reading, of the read value itself.

        A read no run reaches with those constants -- under ``if DRY_RUN:`` where the module binds ``DRY_RUN = False``
        -- is no test of *name*'s: its ways stay.  A read every way of which, over all its bindings, the tests rule out
        runs on no way a binding reaches it by: a stop ``ruled_out`` says so, with the tests' lines, rather than no
        way.  Each counted (:attr:`own_ruled`)."""
        if not any(_own_constant(one) for one in ways):
            return ways
        known = self._known(file, func)
        at = f"{file}:{getattr(point, 'lineno', 0)}"
        if pathcond.ruled_out_on(point, func, ast.Name(id=_NO_NAME, ctx=ast.Load()), None, known):
            self.own_ruled["a read no way reaches"].add(at)
            return ways
        probe = ast.Name(id=name, ctx=ast.Load())
        kept: list[_Way] = []
        for way in ways:
            value = _own_constant(way)
            if value is None:
                kept.append(way)
                continue
            mark = (at, name, way.name, way.line, way.route)
            if pathcond.ruled_out_on(point, func, probe, value[0], known):
                self.own_ruled["left out"].add(mark)
                continue
            self.own_ruled["a constant the read may hold"].add(mark)
            kept.append(way)
        if ways and not kept:
            tests = sorted(
                {
                    guard.at.lineno
                    for guard in pathcond.guards(point, func)
                    if any(isinstance(one, ast.Name) and one.id == name for one in ast.walk(guard.test))
                }
            )
            return [_stop("ruled_out", name, what=", ".join(map(str, tests)) or "its tests", at=at)]
        return kept

    def _with_changes(
        self, expr: ast.Name, site: ast.AST, ways: list[_Way], file: str, func: ast.AST, last: Optional[ast.stmt],
        selves: _Selves = (),
    ) -> list[_Way]:
        """*ways*, what *site* gives *expr*, with what may change the object in place between it and the read; a way
        whose end sits at parts of the object carries its puts too (:attr:`_Way.puts`)."""
        changed: tuple[_Change, ...] = ()
        if not _unchanging(func, expr.id, site, ways):
            changed = self._changed(file, func, expr.id, site, last, selves=selves)
        if not changed:
            return ways
        puts = tuple(one for one in changed if one.value and one.kind in (CHANGE_METHOD, CHANGE_STORE))
        return [
            one
            if one.kind == _STOP
            else one._replace(changes=one.changes + changed, puts=one.puts + puts if one.paths else one.puts)
            for one in ways
        ]

    def said(self, ways: list[_Way], name: str, at: str) -> tuple[list[HeldSource], list[KeyStop]]:
        """*ways* as a record keeps them (:func:`_said`), for a record of *name* at *at* -- a ParameterFrom, a
        FieldFrom's binding, a GuardFrom, a WriteFrom, a SetFrom, a run key, a route key, a print hole.  Past
        :attr:`cap` sources, the ways that end alike and go through the same f-strings are one source, the first
        (:func:`_merged`), and a stop ``sources_merged`` says how many there were: AtlasProdJobBroker.doBrokerage's
        ``tmpNgMsg``, 13,459 ways of a message made of many appends, keeps each end once per set of the f-strings its
        way is made through -- so a printed line still leads to the f-string that made it, and that to its values'
        ends.  Past :attr:`cap` still, none, and a stop ``sources_capped`` saying how many: a set that big tells a
        reader no value it can use; the stop says it is big, not empty."""
        sources, stops = _said(ways)
        if len(sources) <= self.cap:
            return sources, stops
        merged = _merged(sources)
        stops = [*stops, KeyStop(kind="sources_merged", name=name, what=f"{len(sources)} sources, {len(merged)} kept", at=[at])]
        if len(merged) <= self.cap:
            return merged, stops
        return [], [*stops, KeyStop(kind="sources_capped", name=name, what=f"{len(merged)} sources", at=[at])]

    def _process_field(self, file: str, subscript: ast.AST) -> Optional[tuple[str, str, int]]:
        """``(config, loop, index)`` where *subscript* is a field of a recorded process list's items
        (:func:`factories.process_fields`), read once per file."""
        held = self._process_fields.get(file)
        if held is None:
            tree = self.trees.get(file)
            held = self._process_fields[file] = factories.process_fields(self.calls, file, tree) if tree is not None else {}
        return held.get(id(subscript))

    def _bound(
        self, expr: ast.Name, point: ast.AST, site: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of what *site*, a binding reaching the read, gives *expr*.  The function's entry, reaching the
        read of a local not a parameter, gives none: that way raises ``UnboundLocalError`` or is never taken (a
        test the binding's own test rules out, a statement before it that cannot raise) -- no value comes by it
        (``return retVal`` in the handler of a ``try`` whose first statement binds ``retVal``).  A name the
        function declares ``global`` is the module's by that way, one it declares ``nonlocal`` the enclosing
        function's that holds it (:meth:`_closure`), and a binding of the function that reaches the read gives its
        own value, no other writer being read between (``global_task_buffer = task_buffer`` read on the next
        statement).  Where the function binds the name by a form not read (:func:`_declared_or_unread`), a stop
        ``unread_binding``."""
        if site is func.args:  # type: ignore[attr-defined]
            if expr.id in _parameters(func):
                return [self._parameter(file, func, expr.id)]
            declared, unread = _declared_or_unread(func)
            if expr.id in declared:
                outer = (
                    pathcond.closure_scope(func, expr.id, _holds)
                    if expr.id in pathcond.declared_names(func)[1]
                    else None
                )
                if outer is not None:
                    return self._closure(expr, file, outer)
                return [_Way(KEY_GLOBAL, name=expr.id, line=expr.lineno)]
            form = unread.get(expr.id)
            if form is not None:
                return [_stop("unread_binding", expr.id, what=form, at=f"{file}:{expr.lineno}")]
            return []
        targets = pathcond.targets_of(site)
        value = getattr(site, "value", None)
        if (
            isinstance(site, (ast.Assign, ast.AnnAssign))
            and len(targets) == 1
            and isinstance(targets[0], ast.Name)
            and targets[0].id == expr.id
            and value is not None
        ):
            if (
                isinstance(value, ast.Call)
                and self.record is not None
                and self.record.is_database(file, value)
            ):
                # A fetch: its rows are seeded after the statement, so they are asked where the name is read.
                return self._rows(expr, point, file, func) or [
                    _Way(KEY_DATABASE, ast.unparse(value.func), value.lineno)
                ]
            return self.read(value, site, file, func, selves=selves)
        return self._carried(expr, point, site, file, func, selves=selves)

    def _caught(self, handler: ast.ExceptHandler, file: str) -> list[_Way]:
        """The ways of the name an ``except X as e`` binds: an object of X, as a call building X is
        (:meth:`_call`) -- of each class a tuple names --, so a field of it is read where the class sets it
        (``e.fatal`` from FileRegistrationError's ``self.fatal = fatal``, from each raise's ``fatal=``).  Placed at
        the handler: the raise is not the handler's to name.  Empty where a class caught is not the corpus's
        (``except Exception as e``): what the carry says then.  A subclass's object caught is X's too: X's
        :class:`~bamboo.codemap.models.FieldFrom` reads its corpus subclasses' bindings."""
        caught = handler.type
        named = caught.elts if isinstance(caught, ast.Tuple) else [caught] if caught is not None else []
        found: list[_Way] = []
        for one in named:
            cls = self.calls.types.class_named(file, one)
            if cls is None:
                return []
            found.append(_Way(KEY_OBJECT, cls[1].name, handler.lineno, site_owner=_class_key(*cls), caught=True))
        return found

    def _carried(
        self, expr: ast.Name, point: ast.AST, site: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of what a binding other than an ``=`` to the name alone gives *expr*, read as an assignment's
        value is, so they keep the steps, ``through`` and route an assignment's way has: an unpacking ``=``'s element
        at the name's place (:func:`pathcond.assigned_targets`), a loop's element of its iterable (``[*]``, then the
        name's slot where the target unpacks), a ``with``'s ``__enter__()`` of its context -- a generator's yields
        where the iterable or the context is a call to one (:meth:`_entered`).  A comprehension's ``for`` clause is a
        loop (:func:`pathcond.comprehension_clause`): ``f`` in ``[f for f in self.job.Files]`` is a file there too.

        ``update_jobs``' ``for job in job_list`` read ``job`` as the list whole; ``retEvS, retNewPandaID =
        self.ppEventServiceJob(job, ...)`` read the new job's ``PandaID`` as ``job``.  Where the carry says the value is
        a statement's rows alone -- a fetch unpacked, a loop over fetched rows -- its ways are kept, a loop's slot
        given its select item's column (``for jediTaskID, commandStr, ... in resList``).  Where its answer holds rows
        and other ways, or rows only at parts of the value, the binding is read as any other: the carry says only that
        those sources sit somewhere in the value (``for fileSpec in jobSpec.Files``, refilled with files packed from
        rows, is not ``job``, which ``jobSpec`` copies; ``getTasksToBeProcessed_JEDI``'s ``for tmpJediTaskID,
        tmpTaskDsList in return_map.items()`` holds a row's ``jobParamsTemplate`` only in each tuple's task, its
        ``cloudName`` the parameter).  An augmented assignment is its operator's value of what the name held and
        its value (:meth:`_accumulated`).  A ``:=`` is its value, read as an ``=``'s is -- also where the read is in its
        own statement (:func:`_walrus_before`).  An ``except X as e`` is an object of X where the corpus has the class
        (:meth:`_caught`); another ``except ... as`` keeps what the carry says."""
        binding = (
            pathcond.clause_binding(site, expr.id)
            if isinstance(site, ast.comprehension)
            else next(
                (one for one in pathcond.bindings(func, expr.id) if one.site is site and not one.nested),
                None,
            )
        )
        if binding is not None and binding.kind == pathcond.BIND_EXCEPT:
            caught = self._caught(site, file)  # type: ignore[arg-type]
            if caught:
                return caught
        if binding is not None and binding.kind == pathcond.BIND_WALRUS and binding.value is not None:
            return self.read(binding.value, site, file, func, selves=selves)
        carried = self._sources(expr, point, file, func) or [
            _Way(KEY_UNKNOWN, expr.id, getattr(site, "lineno", None))
        ]
        if binding is None or binding.kind == pathcond.BIND_EXCEPT:
            return carried
        if binding.kind == pathcond.BIND_AUGMENTED:
            if isinstance(site, ast.AugAssign):
                return self._accumulated(expr, site, file, func, set(), selves=selves)
            return carried
        if all(one.kind in (KEY_ROWS, KEY_SEQUENCE) for one in carried) and any(not one.paths for one in carried):
            if binding.kind == pathcond.BIND_FOR and binding.unpacked and binding.slot is not None:
                return [self._slot_column(one, binding.slot, expr, file, func) for one in carried]
            return carried
        if binding.kind in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED):
            value = next(
                (
                    held
                    for target, held in pathcond.assigned_targets(site)
                    if isinstance(target, ast.Name) and target.id == expr.id
                ),
                None,
            )
            return self.read(value, site, file, func, selves=selves) if value is not None else carried
        if binding.kind == pathcond.BIND_FOR:
            # A comprehension's generator has no line: its iterable is read where its statement runs.
            here = site if isinstance(site, ast.stmt) else (_statement_of(site) or point)
            ways = self._entered(site.iter, here, "[*]", file, func, selves=selves)  # type: ignore[attr-defined]
        elif binding.kind == pathcond.BIND_WITH and binding.value is not None:
            ways = self._entered(binding.value, site, _ENTER, file, func, selves=selves)
        else:
            return carried
        if binding.unpacked:
            # A name in a tuple inside the target: each slot down to it (``for i_loop, (scanSiteList,
            # checkDataLocality) in enumerate(...)``), not any element of the element.
            nested = _target_steps(getattr(site, "target", None), expr.id) if binding.slot is None else None
            for step in nested or [f"[{binding.slot!r}]" if binding.slot is not None else "[*]"]:
                ways = self._stepped(ways, step)
        return ways

    def _entered(
        self, value: ast.expr, at: ast.AST, step: str, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        """The ways of the element a loop over *value* takes (*step* ``[*]``) or of the value a ``with`` over it
        enters (``.__enter__()``): *value*'s with *step*; where *value* calls generators only, what they yield
        (:meth:`_call`) -- ``with self.request_lock(request_id) as locked_spec`` holds the request
        ``request_lock`` yields or its ``None``.  A loop over a value known as a dict (the path carry's reading:
        made here, or a name the function holds dicts in) takes its keys alone."""
        if isinstance(value, ast.Call):
            placed = self.calls.callees(file, func, value, bound=selves)
            if placed.targets and not placed.thread and all(self._is_generator(one) for one in placed.targets):
                return self._call(value, file, func, yielded=True, selves=selves)
        element = step == "[*]"
        keys = element and self._sqlwrite._is_dict(value, self.reading.dicts_of(func))
        ways = self.read(value, at, file, func, selves=selves)
        if element:
            # A loop over a dict made empty -- here or in a callee returning it -- takes the keys its puts put under
            # (:func:`_keys_joined`), not its values; another dict, its key alone.  A way ending inside one -- the map
            # kept beside a selection's values (:func:`_ends_at_mapping`) -- is stepped as before: the keys are those
            # of the dicts the ways beside it end at.
            made = [one for one in ways if _ends_at_mapping(one) and not one.paths]
            if made:
                others = [one for one in ways if not any(one is mapped for mapped in made)]
                return self._stepped(made, _KEY_STEP, element=True, keys=True) + self._stepped(
                    others, step, element=element, keys=keys, iterated=element
                )
        return self._stepped(ways, step, element=element, keys=keys, iterated=element)

    @staticmethod
    def _stepped(
        ways: list[_Way],
        step: str,
        element: bool = False,
        keys: bool = False,
        select: Optional[tuple[str, str]] = None,
        iterated: bool = False,
    ) -> list[_Way]:
        return _taken(ways, step, element, keys=keys, select=select, iterated=iterated)

    @classmethod
    def _of_field(cls, ways: list[_Way], field: Optional[str]) -> list[_Way]:
        """*ways* with the step ``.field`` where a *field* is asked."""
        return cls._stepped(ways, f".{field}") if field else ways

    def _slot_column(self, way: _Way, slot: int, expr: ast.Name, file: str, func: ast.AST) -> _Way:
        """*way*, a statement's rows a loop unpacks, with the column of the select item at *slot* where it has none."""
        if way.kind != KEY_ROWS or way.column:
            return way
        filled = self.filled(file, func)
        site = next((one for one in filled.sites if one.name == way.name), None)
        if site is None:
            return way
        items = filled.items(site)
        column, attr, unread = self._sqlwrite._column_choice(items, [slot], expr, site, filled.attr)
        aggregate = self._sqlwrite._column_aggregate(items, [slot]) if not column else None
        texts = self._text_columns(items, [slot], site) if unread == KEY_COLUMN_TEXTS else ()
        return way._replace(column=column, attr=attr or way.attr, column_unread=unread, aggregate=aggregate, texts=texts)

    def _changed(
        self,
        file: str,
        func: ast.AST,
        name: str,
        site: ast.AST,
        last: Optional[ast.stmt],
        selves: _Selves = (),
    ) -> tuple[_Change, ...]:
        """What may change in place the object *site* binds *name* to, before *last* reads it or hands it on --
        ``self`` one of *selves* there: ``tmpImpl.refresh()`` in ``FactoryBase.getImpl``, entered as a ``JobBroker``'s,
        runs ``JobBrokerBase.refresh`` alone."""
        if last is None:
            return ()
        key = (id(func), name, id(site), id(last), _selves_key(selves))
        at = last.lineno

        def read() -> tuple[_Change, ...]:
            try:
                raw = changes_mod.object_changes(self.calls, file, func, name, site, last, bound=selves)
            except Exception as error:  # noqa: BLE001 -- as _safely
                raw = [
                    changes_mod.ObjectChange(
                        file,
                        at,
                        CHANGE_UNREAD,
                        changes_mod.EVERY,
                        f"{type(error).__name__}: {error}",
                    )
                ]
            return self._made(raw)

        # Reached again while its values are read, it adds nothing new (:class:`lowlink.Lowlink`).
        return self._lowlink.read(self._hops, key, read, again=())

    def _made(self, raw: Iterable[changes_mod.ObjectChange]) -> tuple[_Change, ...]:
        """*raw*, each once, a store's value read as a way -- with what changed the value in place before it was put
        (:attr:`_Way.changes`): ``datasetSpec.pack(resDs)`` at 1711 on the object made at 1710 that 1712 appends to
        ``taskSpec.datasetSpecList``, the row read naming which rows filled this object.  An object a corpus class
        builds only, and one level: the values those changes store do not carry theirs (:func:`_own_level`).  Any
        other value carries its own by identity (:func:`_identities`)."""
        seen: set[tuple] = set()
        made: list[_Change] = []
        for one in raw:
            mark = (one.file, one.line, one.kind, one.key, one.what, one.via)
            if mark in seen:
                continue
            seen.add(mark)
            value: tuple[_Way, ...] = ()
            pending: Optional[Callable[[], tuple[_Way, ...]]] = None
            keyed: Optional[Callable[[], tuple[_Way, ...]]] = None
            if one.key_value is not None and isinstance(one.func, _FUNCTIONS):
                keyed = self._later("key", one, self._key_value_later)
            if one.value is not None and isinstance(one.func, _FUNCTIONS):
                if one.kind == CHANGE_INNER:
                    # Read only where an element it puts into is read past: every logger's buffer append and every
                    # broker's candidate tuple would otherwise be read for each way holding the container.
                    pending = self._later("put", one, self._put_value_later)
                else:
                    value = self._put_value(one)
            made.append(
                _Change(
                    f"{one.file}:{one.line}",
                    one.kind,
                    one.key,
                    one.what,
                    one.via,
                    value,
                    _value_text(one.value),
                    one.key_text,
                    pending,
                    keyed,
                )
            )
        return tuple(made)

    def _later(
        self,
        what: str,
        one: changes_mod.ObjectChange,
        make: Callable[[changes_mod.ObjectChange], Callable[[], tuple[_Way, ...]]],
    ) -> Callable[[], tuple[_Way, ...]]:
        """The reading *make* gives of *one*, read once, and the same reading wherever *one* is made again: each is read
        where the put is made, whoever reads its object, and a way is equal to another -- and recorded once with it --
        only where its changes' readings are the same ones (SiteCandidate's ``self.x[k] = v`` seen from each place
        its object is read)."""
        held = self._laters.get((what, one))
        if held is None:
            held = self._laters[(what, one)] = _once(make(one))
        return held

    def _key_value_later(self, one: changes_mod.ObjectChange) -> Callable[[], tuple[_Way, ...]]:
        """The ways of the key the put *one* puts under, read where it is made, to be read when asked: what the key
        holds, a stored value, carrying its own changes by identity (:func:`_identities`): ``retMap[rse]`` after
        ``rse = item["rse"]``, *item* stored with its store of ``'rse'`` (ddm.convert_list_dataset_replicas 1167);
        ``ret_map[dataset]``, *dataset* escaping into the map there (DataCarousel 913)."""

        def later() -> tuple[_Way, ...]:
            assert one.key_value is not None and isinstance(one.func, _FUNCTIONS)
            return tuple(_identities(way) for way in self._safely(one.key_value, one.key_value, one.file, one.func))

        return later

    def _put_value_later(self, one: changes_mod.ObjectChange) -> Callable[[], tuple[_Way, ...]]:
        """:meth:`_put_value` of *one*, to be read when asked."""

        def later() -> tuple[_Way, ...]:
            return self._put_value(one)

        return later

    def _put_value(self, one: changes_mod.ObjectChange) -> tuple[_Way, ...]:
        """The ways of what the change *one* stores or puts, as :meth:`_made` keeps them: an object's and a container
        made empty's own changes one level down (:func:`_own_level`), any other's dropped and said."""
        assert one.value is not None and isinstance(one.func, _FUNCTIONS)
        read = self._safely(one.value, one.value, one.file, one.func)
        if one.element:
            # An element of the value (``(spec.userName,) = tmp_res``: ``[0]``), as a read of ``tmp_res[0]`` is: the
            # select item the step takes whole is read as that item (:meth:`_item_read`).
            read = [self._item_read(way) for way in self._stepped(read, one.element)]
        return tuple(
            way._replace(changes=tuple(map(_own_level, way.changes)))
            if way.kind == KEY_OBJECT or _holds_puts(way)
            else _identities(way)
            for way in read
        )

    def after(
        self,
        file: str,
        func: ast.AST,
        name: str,
        first: ast.stmt,
        last: Optional[ast.stmt],
    ) -> tuple[_Change, ...]:
        """What may change in place the object *name* holds after the statement *first* -- and before *last*, or to
        the function's end -- but what the two do themselves: the call handing the object down to the read, and the
        write's, whose changes the guard's and the write's own ways say."""
        key = ("after", id(func), name, id(first), id(last))
        own = {f"{file}:{first.lineno}"}
        if last is not None:
            own.add(f"{file}:{last.lineno}")

        def read() -> tuple[_Change, ...]:
            try:
                raw = changes_mod.object_changes(
                    self.calls, file, func, name, first, last
                )
            except Exception as error:  # noqa: BLE001 -- as _safely
                raw = [
                    changes_mod.ObjectChange(
                        file,
                        first.lineno,
                        CHANGE_UNREAD,
                        changes_mod.EVERY,
                        f"{type(error).__name__}: {error}",
                    )
                ]
            return self._made(
                one
                for one in raw
                if (one.via[0] if one.via else f"{one.file}:{one.line}") not in own
            )

        return self._lowlink.read(self._hops, key, read, again=())

    def hop(self, key: tuple[str, int, str], at: str) -> Optional["_Hop"]:
        """The call at *at* (``file:line``) that hands the parameter *key* names, as :meth:`_parameter_from` read it."""
        if (key, at) not in self._hop_at:
            found = None
            placed = self._functions.get(key)
            if placed is not None:
                file, func = placed
                tree = self.trees.get(file)
                target = Target(
                    file,
                    func,
                    pathcond.class_of(tree, func) if tree is not None else None,
                )
                for site in self.calls.callers(target):
                    if f"{site.file}:{site.call.lineno}" != at:
                        continue
                    try:
                        handed = self.calls.handed(site, target).get(key[2])
                    except Exception:  # noqa: BLE001 -- as _parameter_from
                        handed = None
                    found = _Hop(
                        site.file,
                        site.func,
                        owner_of(site.file, site.func),
                        site.call,
                        handed,
                    )
                    break
            self._hop_at[(key, at)] = found
        return self._hop_at[(key, at)]

    def _call(
        self,
        call: ast.Call,
        file: str,
        func: ast.AST,
        index: Optional[int] = None,
        yielded: bool = False,
        field: Optional[str] = None, selves: _Selves = (),
    ) -> list[_Way]:
        """The ways of what *call* returns -- of its element at a constant *index*, where one is read
        (:meth:`_element`).  A generator's call is the generator, not what the generator returns: with *yielded*,
        what it yields (:meth:`_yielded`) -- the element a loop over it takes, the value a ``with`` over it enters
        (:meth:`_entered`) --, else a stop.  With *field*, the ways of that field of it, read in the callee at its
        returns (:meth:`_returned_field`)."""
        parted = self._regex_part(call, file, func, selves=selves)
        if parted is not None:
            # A part of a text -- a match's group --, no call of the corpus: an element of it is the caller's step.
            return self._of_field(parted, field)
        placed = self.calls.callees(file, func, call, bound=selves)
        here = f"{file}:{call.lineno}"
        if placed.targets:
            found: list[_Way] = []
            for target in placed.targets:
                if placed.thread or getattr(target.func, "name", "") == "__init__":
                    # The class built: the one the definition was looked up for (``AdderAtlasPlugin(job)`` runs
                    # its base's ``__init__``), else the one defining it.
                    steps = ((f"[{index!r}]",) if index is not None else ()) + ((f".{field}",) if field else ())
                    if target.bound:
                        classes = list(target.bound)
                    elif target.cls is not None:
                        classes = [(target.file, target.cls)]
                    else:
                        classes = []
                    for where, built in classes:
                        elements = (
                            ()
                            if steps or placed.thread
                            else self._handed_elements(call, target, placed.on_class, where, built, file, func, selves)
                        )
                        found.append(
                            _Way(
                                KEY_OBJECT,
                                built.name,
                                call.lineno,
                                site_owner=_class_key(where, built),
                                steps=steps,
                                elements=elements,
                            )
                        )
                    if not classes:
                        found.append(_Way(KEY_OBJECT, owner_of(target.file, target.func), call.lineno, steps=steps))
                    continue
                generator = self._is_generator(target)
                if generator and not yielded:
                    found.append(_stop("generator", owner_of(target.file, target.func), at=here))
                    continue
                handed = bind(call, target, placed.on_class)
                if generator:
                    returned = self._of_field(self._yielded(target), field)
                elif index is not None:
                    returned = self._returned_at(target, index, field)
                else:
                    returned = self._returned(target, field)
                found += self._at_call(returned, call, target, placed.on_class, handed, file, func, selves=selves)
            if placed.unplaced:
                found.append(
                    _stop("open", ast.unparse(call.func), what=placed.unplaced, at=here)
                )
            return _called_at(found, here)
        taken = self._taken(call, placed, file, func, selves=selves)
        if taken is not None:
            return self._of_field(taken, field)
        numbered = self._numbered(call, file, func, selves=selves)
        if numbered is not None:
            return self._of_field(numbered, field)
        # A container made, not a value made of what it is handed: ``WeightedLists(lock)``.
        made = self._made_empty(call, file, func)
        named = None if made else self._through(call, file, func)
        if named is not None:
            ways = [
                one._replace(
                    through=(named._replace(steps=len(one.steps)),) + one.through
                )
                for one in self.read(call.args[0], call, file, func, selves=selves)
            ]
        else:
            ways = [
                _Way(
                    KEY_CALL,
                    ast.unparse(call.func),
                    call.lineno,
                    what=placed.unplaced,
                    made_empty=made,
                )
            ]
        return self._of_field(ways, field)

    def _at_call(
        self,
        inner_ways: list[_Way],
        call: ast.Call,
        target: Target,
        on_class: bool,
        handed: dict[str, Optional[ast.expr]],
        file: str,
        func: ast.AST,
        selves: _Selves = (),
    ) -> list[_Way]:
        """*inner_ways*, read in *target*, as ways at *call* in *func* of *file*, the call first on each route: a
        parameter of *target* is what the call hands it (*handed*, :func:`calls.bind`), read in the caller -- a
        default, in the callee --; a field of the callee's ``self``, that field of the call's receiver; any other
        end, itself.

        What the call cannot run in *target* is left out: a way or stop with a place there (:func:`_places_in`) the
        constants the call hands rule out (:meth:`_handed_constants`, :func:`pathcond.ruled_out_by`), and a change
        made there so (:func:`_changes_run`).  ``Watcher.run`` calls ``peekJobs`` leaving ``use_json`` its default
        ``False``: the way through ``retJobs.append(res.to_dict())`` under ``if use_json:`` is not one of its job's."""
        here = f"{file}:{call.lineno}"
        callee = (owner_of(target.file, target.func), target.func.lineno)  # type: ignore[attr-defined]
        receiver: Optional[list[_Way]] = None
        found: list[_Way] = []
        constants = self._handed_constants(call, target, file, func)
        for inner in inner_ways:
            if constants:
                if any(_ruled_out_in(place, target, constants) for place in _places_in(inner) if place):
                    continue
                inner = _changes_run(inner, target, constants)
            if inner.kind == KEY_PARAMETER and (inner.site_owner, inner.site_line) == callee:
                given = handed.get(inner.name)
                if given is None:
                    found.append(_stop("handed_spread", inner.name, at=here))
                    continue
                read_at, read_file, read_func = _where_read(given, call, file, func, target.file, target.func)
                # A default is read in the callee, ``self`` its classes there; a value handed, in the caller.
                read_selves = target.bound if read_func is target.func else selves
                found += _onto_each(
                    self.read(given, read_at, read_file, read_func, selves=read_selves),
                    inner,
                    (),
                    (here,) + inner.route,
                )
            elif inner.kind == KEY_SELF_FIELD and inner.name.split(".")[0] == "self":
                # The callee's ``self`` is what the call hands it, as a parameter is: its receiver.
                if receiver is None:
                    receiver = self._receiver(call, target, on_class, handed, file, func, selves=selves)
                if not receiver:
                    found.append(_stop("receiver", owner_of(target.file, target.func), at=here))
                    continue
                fields = tuple(f".{part}" for part in inner.name.split(".")[1:])
                found += self._self_changed(inner, target, receiver, fields, (here,) + inner.route)
            else:
                found.append(inner._replace(route=(here,) + inner.route))
        return found

    def _self_changed(
        self, inner: _Way, target: Target, receiver: list[_Way], fields: tuple[str, ...], route: tuple[str, ...]
    ) -> list[_Way]:
        """:func:`_onto_each` of *receiver*, the ways of the object a call runs *target* on, for *inner*, a way of
        *target*'s ``self`` or a field of it -- levelled where *target* may change, from its entry to the read (to the
        call *inner* comes out of, where it comes through one: its route's first place), the field the way reads off
        the receiver, or ``self`` whole where the way reads none (:func:`_touches`).  Those changes are not carried:
        the end is left as it is (:meth:`_field_end`).  ``Closer.check_sub_datasets_in_jobset`` stores
        ``self.all_subscription_finished`` before it returns it: the receiver's field is that store's, not what the
        making left.  Where the read is not placed in *target*, the ways are levelled too."""
        spot = inner.route[0] if inner.route else f"{target.file}:{inner.line}"
        where, _sep, number = spot.rpartition(":")
        last = _own_statement(target.func, int(number)) if where == target.file and number.isdigit() else None
        steps = fields + inner.steps
        field = steps[0][1:] if steps and steps[0].startswith(".") else None
        if last is None:
            said = "self, the read not placed"
        else:
            changed = self._changed(
                target.file, target.func, "self", target.func.args, last, selves=target.bound  # type: ignore[attr-defined]
            )
            if not changed:
                said = "self, unchanged"
            elif field is not None and not any(_touches(one, field) for one in changed):
                said = "self, changed, not the field read"
            else:
                said = "self, the field read changed"
        self.entry_changes[said].add((owner_of(target.file, target.func), spot))
        found = _onto_each(receiver, inner, fields, route)
        if said in ("self, the read not placed", "self, the field read changed"):
            return [one if one.kind == _STOP else one._replace(levelled=True) for one in found]
        return found

    def _status_kept(
        self,
        name: str,
        point: ast.AST,
        site: ast.AST,
        file: str,
        func: ast.AST,
        ways: list[_Way],
        selves: _Selves = (),
    ) -> list[_Way]:
        """*ways*, what *site* gives *name* read at *point*, where *site* unpacks a call's value into a status name
        first (``tmpStat, pandaJobs, ... = self.doGenerate(...)``) -- but each that left the callee by a return whose
        status is a constant the caller cannot read *point* with: a test ``if tmpStat != Interaction.SC_SUCCEEDED:
        continue`` before the read leaves out doGenerate's ``return failedRet`` (``Interaction.SC_FAILED``).  The
        statuses are read by value (:class:`constvalues.Constants`: two spellings of one constant are one value, one
        not read to a value decides nothing), the tests as :func:`pathcond.ruled_out_on` reads them -- an ``if``
        holding *point*, an ``if`` before it that leaves, no binding of the status name between --, the constants
        they read put by their texts (:meth:`_known`) -- and, where a test on the way to *point* reads one of the
        function's flags, the flag's value there given the status (:meth:`_flag_known`): 779's ``goForward = False``
        under ``if tmpStat != Interaction.SC_SUCCEEDED:`` keeps 818's ``readyToSubmitJob = True`` from running, and 829's
        ``if readyToSubmitJob:`` the read at 845.  As :meth:`_at_call` leaves out what a call's constants rule out in its
        callee, nothing is said of it; each is counted (:attr:`status_ruled`)."""
        statuses = self._statuses(site, file, func, selves)
        if not statuses:
            return ways
        status = site.targets[0].elts[0].id  # type: ignore[attr-defined]
        if status == name:
            return ways
        known = self._known(file, func)
        probe = ast.Name(id=status, ctx=ast.Load())
        kept: list[_Way] = []
        for way in ways:
            places = [one for one in way.chosen if one in statuses] if way.kind != _STOP else []
            values = {id(statuses[one]): statuses[one] for one in places}
            if len(values) != 1 or UNRESOLVED in values.values():
                # Left by no return of the call's, by several statuses, or perhaps by one whose status is not read.
                kept.append(way)
                continue
            (value,) = values.values()
            mark = (f"{file}:{getattr(site, 'lineno', 0)}", f"{file}:{getattr(point, 'lineno', 0)}", places[0])
            if pathcond.ruled_out_on(point, func, probe, value, known):
                self.status_ruled["left out"].add(mark)
                continue
            flagged = self._flag_known(name, point, site, func, status, value, known)
            # ruled_out_on reads known as holding at every test on the way: a flag is in it only with one value at
            # every guard of point that reads it (_flag_known).
            if flagged and pathcond.ruled_out_on(point, func, probe, value, {**known, **flagged}):
                self.status_ruled["left out by a flag"].add(mark)
                continue
            self.status_ruled["a constant status the read may run with"].add(mark)
            kept.append(way)
        return kept

    def _flag_known(
        self, name: str, point: ast.AST, site: ast.AST, func: ast.AST, status: str, value: Any, known: dict[str, Any]
    ) -> dict[str, Any]:
        """The flags of *func* (:func:`pathcond.flags_of`) the guards of *point* read, each with the one value it holds
        at every one of them that reads it, the walk from *site* given *status* holding *value*
        (:func:`pathcond.flag_values`, ended where *name* is bound again); none of a flag with two values or one not
        known."""
        guards = pathcond.guards(point, func)
        flags = pathcond.flags_of(func)
        reads = {
            id(guard.test): {one.id for one in walk(guard.test) if isinstance(one, ast.Name)} & flags
            for guard in guards
        }
        if not any(reads.values()):
            return {}
        key = (id(site), name, id(value))
        tests = self._flag_walks.get(key)
        if tests is None:
            stops = [one.site for one in pathcond.bindings(func, name) if not one.nested]
            tests = self._flag_walks[key] = pathcond.flag_values(func, site, {status: value}, known, stops)  # type: ignore[arg-type]
        found: dict[str, Any] = {}
        for flag in set().union(*reads.values()):
            seen = [tests[test].get(flag, pathcond.FLAG_UNKNOWN) for test, read in reads.items() if flag in read and test in tests]
            if seen and all(one is not pathcond.FLAG_UNKNOWN and one == seen[0] for one in seen):
                found[flag] = seen[0]
        return found

    def _statuses(self, site: ast.AST, file: str, func: ast.AST, selves: _Selves = ()) -> dict[str, Any]:
        """``file:line`` of each return of the call *site* unpacks into a status name first, with its status -- the
        returned tuple's first element, or that of the one tuple literal a returned name is bound to (doGenerate's
        ``failedRet``), by value -- or :data:`UNRESOLVED` where it is no constant (``return ret``, a call): a way that
        may have left by such a return is kept.  None where *site* is no such unpacking, or no return's status is a
        constant."""
        key = id(site)
        held = self._statuses_at.get(key)
        if held is not None:
            return held
        found: dict[str, Any] = {}
        self._statuses_at[key] = found
        if not (
            isinstance(site, ast.Assign)
            and len(site.targets) == 1
            and isinstance(site.targets[0], ast.Tuple)
            and site.targets[0].elts
            and isinstance(site.targets[0].elts[0], ast.Name)
            and isinstance(site.value, ast.Call)
        ):
            return found
        placed = self.calls.callees(file, func, site.value, bound=selves)
        if placed.thread:
            return found
        for target in placed.targets:
            for value, returned in _returns_from(target.func):
                if returned is None:
                    continue
                first = _status_element(target.func, value)
                status = self.constants.value(target.file, target.func, first) if first is not None else UNRESOLVED
                if status is UNRESOLVED and isinstance(first, ast.Name) and _handed_first(returned, first):
                    status = _returned_name_literal(target.func, first)
                found[f"{target.file}:{returned.lineno}"] = status
        if all(one is UNRESOLVED for one in found.values()):
            found.clear()
        return found

    def _known(self, file: str, func: ast.AST) -> dict[str, Any]:
        """The constants *func*'s tests read, by value, keyed by their texts (:func:`evaluate.text_of`)."""
        key = id(func)
        held = self._known_in.get(key)
        if held is not None:
            return held
        found: dict[str, Any] = {}
        for node in own_nodes(func):
            if not isinstance(node, (ast.If, ast.While)):
                continue
            for one in walk(node.test):
                if isinstance(one, (ast.Name, ast.Attribute)):
                    value = self.constants.value(file, func, one)
                    if value is not UNRESOLVED:
                        found[evaluate.text_of(one)] = value
        self._known_in[key] = found
        return found

    def _handed_constants(self, call: ast.Call, target: Target, file: str, func: ast.AST) -> dict[str, object]:
        """The constants *call* hands the parameters *target*'s own ``if`` tests read and it never binds again: a
        literal, or the default the call leaves (:func:`objects.route_constants` of the call alone -- a name handed
        is not followed out: this reading is of the call, not of a route into it).  Read once for each call."""
        key = (id(call), id(target.func))
        held = self._constants.get(key)
        if held is None:
            from bamboo.codemap.panda import objects

            held = self._constants[key] = objects.route_constants(self.calls, target, (CallSite(file, func, call),))
        return held

    def _handed_elements(
        self,
        call: ast.Call,
        target: Target,
        on_class: bool,
        where: str,
        cls: ast.ClassDef,
        file: str,
        func: ast.AST,
        selves: _Selves = (),
    ) -> tuple[_Way, ...]:
        """:attr:`HeldSource.elements` of the object *call* builds of *cls* (of *where*), *target* the ``__init__``
        it runs: each value that ``__init__`` binds the field the class hands out to (:meth:`_element_field`), read
        there and taken to the call as a return is (:meth:`_at_call`) -- ``ListWithLock(tmpList)``'s
        ``self.dataList = dataList`` is ``tmpList``.  None where the class hands out no field or the ``__init__``
        binds none."""
        me = _first_positional(target.func)
        field = self._element_field(where, cls) if me is not None else None
        if field is None:
            return ()
        inner: list[_Way] = []
        for node, inside in _with_functions(target.func):
            if inside is not target.func or not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            for bound, value in pathcond.assigned_targets(node):
                if not _is_field(bound, me, field):  # type: ignore[arg-type]
                    continue
                if value is None:
                    inner.append(_stop("element", field, what="a starred unpacking", at=f"{target.file}:{node.lineno}"))
                else:
                    inner += self._safely(value, value, target.file, target.func, selves=target.bound)
        if not inner:
            return ()
        handed = bind(call, target, on_class)
        return tuple(
            _called_at(
                self._at_call(inner, call, target, on_class, handed, file, func, selves=selves),
                f"{file}:{call.lineno}",
            )
        )

    def _element_field(self, file: str, cls: ast.ClassDef) -> Optional[str]:
        """The field whose elements an object of *cls* (of *file*) hands out: the one field that what its ``get``
        returns -- and what its ``__next__`` returns, where its ``__iter__`` returns the object itself -- is, or is
        a part of by its items (``self.dataList[self.dataIndex]``, a slice of it, a copy); ``None`` where they name
        no field or several.  The other values they may return (``get``'s ``0`` for a key not held) name none."""
        key = _class_key(file, cls)
        if key not in self._element_fields:
            iterated = self._returned_of(file, cls, "__iter__")
            itself = bool(iterated) and all(
                one.kind == KEY_SELF_FIELD and one.name == "self" and not one.steps and not one.paths
                for one in iterated
            )
            fields = {
                one.name.split(".")[1]
                for name in ("get", "__next__") if itself or name == "get"
                for one in self._returned_of(file, cls, name)
                if one.kind == KEY_SELF_FIELD
                and one.name.split(".")[0] == "self"
                and len(one.name.split(".")) == 2
                and all(step.startswith("[") for step in one.steps)
                and not one.paths
                and all(made.gives in _SAME_VALUE for made in one.through)
            }
            self._element_fields[key] = fields.pop() if len(fields) == 1 else None
        return self._element_fields[key]

    def _returned_of(self, file: str, cls: ast.ClassDef, name: str) -> list[_Way]:
        """What *cls*'s method *name* returns, read as a call of it on an object of *cls* reads it; none where the
        class and its bases define no such method."""
        found = self.calls.types.method(file, cls, name)
        if found is None:
            return []
        where, method = found
        tree = self.trees.get(where)
        return self._returned(
            Target(where, method, pathcond.class_of(tree, method) if tree is not None else None, ((file, cls),))
        )

    def _taken(self, call: ast.Call, placed, file: str, func: ast.AST, selves: _Selves = ()) -> Optional[list[_Way]]:
        """The ways of what a container's method outside the corpus hands back of its receiver, as callfacts says
        (:class:`callfacts.Give`).  One of what it holds (:data:`callfacts.AT`): the receiver's, with the step of the
        constant key the call names, ``[*]`` where it names none or computes it; and the default's, or ``None``,
        where the value may be either instead (``d.get(k, default)``, ``d.get(k)``, a ``WeightedLists``' ``pop()``).
        A view or a copy holding what the receiver holds (:data:`_HOLDS_ELEMENTS_AT`): the receiver's ``[*]``, placed
        where the value holds it -- ``d.values()``' ``[*]``, ``d.items()``' ``[*][1]`` --, and of a dict made empty the
        keys its puts put under (``d.items()``' ``[*][0]``, ``d.keys()``' ``[*]``; a view of another's keys, a call not
        read).  ``None`` for another call."""
        called = call.func
        if not isinstance(called, ast.Attribute) or any(isinstance(one, ast.Starred) for one in call.args):
            return None
        meant = callfacts.meaning(self.calls, file, func, call, placed)
        gives = meant.method.gives if meant.kind in _TAKING and meant.method is not None else None
        if gives is None:
            return None
        spot = _HOLDS_ELEMENTS_AT.get(gives.part)
        if spot is not None or gives.part == callfacts.KEYS:
            if call.args or call.keywords:
                return None
            receiver = self.read(called.value, call, file, func, selves=selves)
            # A key a dict made empty holds is one its puts put under (:func:`_keys_joined`); a literal's, where it sits.
            keyed = (
                _at(
                    "[*][0]" if spot == "[*][1]" else "[*]",
                    self._stepped(
                        [one for one in receiver if _ends_at_mapping(one) or one.paths],
                        _KEY_STEP,
                        element=True,
                        keys=True,
                    ),
                )
                if spot in (None, "[*][1]")
                else []
            )
            if spot is None:
                # A view of the keys of another value is a call not read, as before.
                unkeyed = not receiver or any(not (_ends_at_mapping(one) or one.paths) for one in receiver)
                return keyed + (
                    [_Way(KEY_CALL, ast.unparse(called), call.lineno, what=placed.unplaced)] if unkeyed else []
                )
            # A pair holds its value with its key: which key, the pair's selection keeps (:func:`_selected`).
            pairs = self._pair_selection(file, func, call) if spot in ("[*][1]", "[1]") else None
            # A view of the values or the pairs holds what was put, each value once: its ``[*]`` iterates the
            # receiver.  A copy (``SELF``) is read by subscript as the receiver is; ``popitem()``'s pair, by neither.
            iterated = gives.part in (callfacts.VALUES, callfacts.ITEMS)
            return _at(spot, self._stepped(receiver, "[*]", select=pairs, iterated=iterated)) + keyed
        if gives.part != callfacts.AT:
            return None
        key = call.args[gives.key] if gives.key is not None and gives.key < len(call.args) else None
        step = f"[{key.value!r}]" if isinstance(key, ast.Constant) else "[*]"
        select = self._selection(file, func, call, key) if key is not None and step == "[*]" and _computed(key) else None
        found = self._stepped(self.read(called.value, call, file, func, selves=selves), step, select=select)
        if gives.default is not None and gives.default < len(call.args):
            found += self.read(call.args[gives.default], call, file, func, selves=selves)
        elif gives.none:
            found.append(_Way(KEY_CONSTANT, name="None", line=call.lineno))
        return found

    def _numbered(self, call: ast.Call, file: str, func: ast.AST, selves: _Selves = ()) -> Optional[list[_Way]]:
        """The pairs the builtin ``enumerate(xs)`` hands out: each pair's ``[1]`` an element of *xs*, its ``[0]`` the
        position, a value the call makes and no element's -- AtlasProdJobBroker's ``for weightIdx, tmpWeight in
        enumerate(weightList)``: weightIdx counts, it is not ``weightList``'s element's ``[0]``.  A start handed is
        said with the call (``enumerate(start=1)``).  ``None`` for another call."""
        if not call.args or len(call.args) > 2 or any(isinstance(one, ast.Starred) for one in call.args):
            return None
        function = callfacts.builtin_function(self.calls.types, file, func, call)
        if function is None or function.gives != callfacts.NUMBERED:
            return None
        start = call.args[1] if len(call.args) > 1 else next((one.value for one in call.keywords if one.arg == "start"), None)
        name = ast.unparse(call.func) + (f"(start={ast.unparse(start)})" if start is not None else "")
        elements = self._stepped(self.read(call.args[0], call, file, func, selves=selves), "[*]")
        return _at("[*][1]", elements) + [_Way(KEY_CALL, name, call.lineno, paths=("[*][0]",))]

    def _made_empty(self, call: ast.Call, file: str, func: ast.AST) -> str:
        """What *call* makes empty holds: a builtin container's of no argument (``dict()``), a class outside the
        corpus callfacts says a container (:data:`callfacts.LIBRARY_CONTAINERS`: ``WeightedLists(lock)``); ``""``
        for another call."""
        called = call.func
        if isinstance(called, ast.Name) and not call.args and not call.keywords:
            made = callfacts.CONTAINERS.get(called.id)
            if (
                made is not None
                and made.builtin == called.id
                and made.holds in (callfacts.COLLECTION, callfacts.MAPPING)
                and self.calls.types.is_builtin(file, func, called.id)
            ):
                return made.holds
        if not isinstance(called, (ast.Name, ast.Attribute)):
            return ""
        library = self.calls.types.library_class(file, called)
        return callfacts.LIBRARY_CONTAINERS.get(library, "") if library is not None else ""

    def _receiver(
        self, call: ast.Call, target: Target, on_class: bool, handed: dict, file: str, func: ast.AST,
        selves: _Selves = (),
    ) -> list[_Way]:
        """The ways of the object *call* runs *target*, a method, on: its receiver (``job`` in ``job.isCancelled()``),
        the caller's ``self`` for ``super().m()``, the first argument of a method read off its class; none for a
        static or class method or a call naming no object (``m = job.isCancelled; m()``)."""
        if target.cls is None or any(
            isinstance(one, ast.Name) and one.id in ("staticmethod", "classmethod")
            for one in getattr(target.func, "decorator_list", ())
        ):
            return []
        if on_class:
            arguments = target.func.args  # type: ignore[attr-defined]
            first = (arguments.posonlyargs + arguments.args)[:1]
            given = handed.get(first[0].arg) if first else None
            return self.read(given, call, file, func, selves=selves) if given is not None else []
        if not isinstance(call.func, ast.Attribute):
            return []
        value = call.func.value
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "super":
            return [_Way(KEY_SELF_FIELD, name="self", line=call.lineno, site_owner=self.class_owner(file, func))]
        return self.read(value, call, file, func, selves=selves)

    def _regex_part(
        self, expr: ast.expr, file: str, func: ast.AST, selves: _Selves = ()
    ) -> Optional[list[_Way]]:
        """The ways of *expr* where it takes a part of a regex match's text -- ``M.group(n)``, ``M.group()``,
        ``M.groups()`` or ``M[n]``, *M* the match or the one binding of a name to it (:meth:`_regex_match`) --: the
        text's ways, through the match spelled with its pattern, flags and group, the text ``_``
        (:data:`THROUGH_PART`): storeJobs' ``userVO = match.group(1)`` after ``match = re.search("^/([^/]+)/",
        tmpFQAN)`` is a part of ``tmpFQAN``, an element of ``fqans``.  The pattern is not run.  ``None`` for any
        other expression, and where the pattern or a flag is no constant or the name has more than one binding."""
        if isinstance(expr, ast.Call):
            called = expr.func
            if not (
                isinstance(called, ast.Attribute)
                and called.attr in ("group", "groups")
                and not expr.keywords
                and all(isinstance(one, ast.Constant) for one in expr.args)
            ):
                return None
            receiver = called.value
        elif isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant):
            receiver = expr.value
        else:
            return None
        made = receiver
        if isinstance(receiver, ast.Name):
            if receiver.id in _parameters(func):
                return None
            sites = [one for one in pathcond.bindings(func, receiver.id) if not one.nested]
            if len(sites) != 1 or not isinstance(sites[0].value, ast.Call):
                return None
            made = sites[0].value
        if not isinstance(made, ast.Call):
            return None
        matched = self._regex_match(made, file, func)
        if matched is None:
            return None
        spelled_match, text = matched
        if isinstance(expr, ast.Call):
            spelled = ast.Call(
                func=ast.Attribute(value=spelled_match, attr=expr.func.attr, ctx=ast.Load()),  # type: ignore[attr-defined]
                args=list(expr.args),
                keywords=[],
            )
        else:
            spelled = ast.Subscript(value=spelled_match, slice=expr.slice, ctx=ast.Load())  # type: ignore[assignment]
        taken = _Through(ast.unparse(spelled), f"{file}:{expr.lineno}", THROUGH_PART)
        return [
            one._replace(through=(taken._replace(steps=len(one.steps)),) + one.through)
            for one in self.read(text, expr, file, func, selves=selves)
        ]

    def _regex_match(self, made: ast.Call, file: str, func: ast.AST) -> Optional[tuple[ast.expr, ast.expr]]:
        """``(the match spelled with its text as _, the text)`` where *made* is ``re.search(P, T, flags)`` (or
        ``re.match`` / ``re.fullmatch``) or ``R.search(T)`` (``.match`` / ``.fullmatch``) on a name bound once, in the
        function or the module, to ``re.compile(P, flags)`` -- spelled so: the pattern a string constant, each flag a
        constant or ``re.<FLAG>`` joined by ``|``; ``None`` otherwise."""
        types = self.calls.types
        called = made.func
        library = types.library_class(file, called)
        if library is not None and library[0] == "re" and library[1] in _REGEX_MATCHES:
            if len(made.args) < 2 or made.keywords or any(isinstance(one, ast.Starred) for one in made.args):
                return None
            pattern, text, flags = made.args[0], made.args[1], made.args[2:]
            if not _regex_constant(pattern, flags, types, file):
                return None
            spelled = ast.Call(
                func=ast.Attribute(value=ast.Name(id="re", ctx=ast.Load()), attr=library[1], ctx=ast.Load()),
                args=[pattern, ast.Name(id="_", ctx=ast.Load()), *flags],
                keywords=[],
            )
            return spelled, text
        if not (
            isinstance(called, ast.Attribute)
            and called.attr in _REGEX_MATCHES
            and isinstance(called.value, ast.Name)
            and len(made.args) == 1
            and not made.keywords
            and not isinstance(made.args[0], ast.Starred)
        ):
            return None
        compiled = _compiled_pattern(func, called.value.id, types.tree(file))
        if compiled is None or types.library_class(file, compiled.func) != ("re", "compile"):
            return None
        if compiled.keywords or not compiled.args or not _regex_constant(compiled.args[0], compiled.args[1:], types, file):
            return None
        spelled = ast.Call(
            func=ast.Attribute(
                value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id="re", ctx=ast.Load()), attr="compile", ctx=ast.Load()),
                    args=list(compiled.args),
                    keywords=[],
                ),
                attr=called.attr,
                ctx=ast.Load(),
            ),
            args=[ast.Name(id="_", ctx=ast.Load())],
            keywords=[],
        )
        return spelled, made.args[0]

    def _through(self, call: ast.Call, file: str, func: ast.AST) -> Optional[_Through]:
        """A call outside the corpus that is handed one positional argument -- a function or a module's
        (``json.loads``), not a method of a value --, with what its value is of the argument; else ``None``."""
        if (
            len(call.args) != 1
            or isinstance(call.args[0], ast.Starred)
            or any(one.arg is None for one in call.keywords)
        ):
            return None
        types = self.calls.types
        called = call.func
        if isinstance(called, ast.Name):
            if called.id in _parameters(func) or _bound_here(func, called.id):
                return None
        elif not (
            isinstance(called, ast.Attribute)
            and isinstance(called.value, ast.Name)
            and called.value.id in types.imports(file)
            and not _bound_here(func, called.value.id)
        ):
            return None
        library = types.library_class(file, called)
        named = ".".join(library) if library is not None else ast.unparse(called)
        hooks: list[str] = []
        if library in callfacts.JSON_MAKERS:
            for one in call.keywords:
                if one.arg in callfacts.JSON_HOOKS:
                    hooks += [
                        owner_of(target.file, target.func)
                        for target in self.calls.named_callables(file, func, one.value)
                    ] or [ast.unparse(one.value)]
        handed = {one.arg for one in call.keywords}
        runs = (
            named in evaluate.RUNS
            and (library is not None or types.is_builtin(file, func, named))
            and handed <= (_PARSE_HOOKS if library in callfacts.JSON_MAKERS else set())
        )
        return _Through(
            named,
            f"{file}:{call.lineno}",
            _gives(types, file, func, call, library),
            tuple(hooks),
            runs,
        )

    def _returned(self, target: Target, field: Optional[str] = None) -> list[_Way]:
        """The ways of what *target* returns -- of its *field*, read at each return, where one is asked --, ``self``
        there each class the call placed it for (:attr:`Target.bound`), read once for each."""
        key = (id(target.func), _selves_key(target.bound), field)
        held = self._returns.get(key)
        if held is not None:
            return held
        self._returns[key] = [
            _stop(
                "cycle",
                owner_of(target.file, target.func),
                at=f"{target.file}:{getattr(target.func, 'lineno', '')}",
            )
        ]
        found: list[_Way] = []
        for value, site in _returns_from(target.func):
            ways = self._safely(_field_of(value, field), value, target.file, target.func, selves=target.bound)
            ways = _chosen(ways, target.file, site) if site is not None else ways
            found += _with_printed(ways, self._return_printed(target, value, None)) if field is None else ways
        self._returns[key] = found
        return found

    def _returned_at(self, target: Target, index: int, field: Optional[str] = None) -> list[_Way]:
        """:meth:`_returned`'s, of each return's element at *index*: the element where a tuple or list literal gives
        it (:meth:`_element`), else the return's ways with the step ``[index]`` -- and its *field*, where one is
        asked."""
        key = (id(target.func), _selves_key(target.bound), index, field)
        held = self._returns_at.get(key)
        if held is not None:
            return held
        self._returns_at[key] = [
            _stop(
                "cycle",
                owner_of(target.file, target.func),
                at=f"{target.file}:{getattr(target.func, 'lineno', '')}",
            )
        ]
        found: list[_Way] = []
        for value, site in _returns_from(target.func):
            try:
                chosen = self._element(value, index, value, target.file, target.func, field, selves=target.bound)
            except Exception as error:  # noqa: BLE001 -- as _safely
                chosen = [
                    _stop(
                        "failed",
                        ast.unparse(value),
                        what=f"{type(error).__name__}: {error}",
                        at=f"{target.file}:{getattr(value, 'lineno', '')}",
                    )
                ]
            if chosen is None:
                whole = self._safely(value, value, target.file, target.func, selves=target.bound)
                chosen = self._of_field(self._stepped(whole, f"[{index!r}]"), field)
            elif field is None:
                chosen = _with_printed(chosen, self._return_printed(target, value, index))
            found += _chosen(chosen, target.file, site) if site is not None else chosen
        self._returns_at[key] = found
        return found

    def _return_printed(self, target: Target, value: ast.expr, index: Optional[int]) -> tuple[_Printed, ...]:
        """The prints of *target* holding what its ``return`` of *value* gives -- the element at *index* of a tuple
        or list it spells, where one is read --, a name: each hole of a print on every way from the function's entry
        to the ``return``, passed once it printed, with no binding of the name and no change in place of what it
        holds between the two (:class:`HeldPrinted`).  The call is filled in where the way leaves the callee."""
        returned = getattr(value, "parent", None)
        if not isinstance(returned, ast.Return):
            return ()
        named: ast.expr = value
        if index is not None:
            if (
                not isinstance(value, (ast.Tuple, ast.List))
                or any(isinstance(one, ast.Starred) for one in value.elts)
                or not 0 <= index < len(value.elts)
            ):
                return ()
            named = value.elts[index]
        if not isinstance(named, ast.Name):
            return ()
        key = (id(returned), index, _selves_key(target.bound))
        held = self._printed_at.get(key)
        if held is None:
            held = self._printed_at[key] = self._read_printed(target, returned, named.id)
        return held

    def _read_printed(
        self, target: Target, returned: ast.stmt, name: str, unchanging: bool = False
    ) -> tuple[_Printed, ...]:
        func, file = target.func, target.file
        found: list[_Printed] = []
        sites: Optional[list[ast.AST]] = None
        for statement in own_nodes(func):
            if not isinstance(statement, ast.Expr) or (message := _printed_message(statement)) is None:
                continue
            holes = [part.value for part in message.values if isinstance(part, ast.FormattedValue)]
            held = [(number, self._hole_of(hole, name, file, func)) for number, hole in enumerate(holes)]
            if all(read is None for _number, read in held):
                continue
            if sites is None:
                sites = [
                    func.args,  # type: ignore[attr-defined]
                    *(one.site for one in pathcond.bindings(func, name) if not one.nested),
                ]
            # On every way to the return, the print printed last of the name's bindings and it.
            if reaching(returned, [*sites, statement]) != [statement]:
                continue
            if not unchanging and changes_mod.object_changes(
                self.calls, file, func, name, statement, returned, target.bound
            ):
                continue
            for number, read in held:
                if read is not None:
                    steps, made = read
                    found.append(
                        _Printed(f"{file}:{statement.lineno}", number, ast.unparse(holes[number]), steps, made)
                    )
        return tuple(found)

    def _hole_of(
        self, hole: ast.expr, name: str, file: str, func: ast.AST
    ) -> Optional[tuple[tuple[str, ...], tuple[_Through, ...]]]:
        """What of *name* a print's *hole* holds: the steps of the part (``x['a']``, ``x.attr``; none for ``x``) and
        the calls outside the corpus it hands that part to, in the order run (``str(x)``, ``len(x)``) -- ``None``
        where it holds none of it as such."""
        made: list[_Through] = []
        while isinstance(hole, ast.Call):
            through = self._through(hole, file, func)
            if through is None:
                return None
            made.insert(0, through)
            hole = hole.args[0]
        steps: list[str] = []
        while isinstance(hole, (ast.Subscript, ast.Attribute)):
            if isinstance(hole, ast.Attribute):
                steps.insert(0, f".{hole.attr}")
            elif isinstance(hole.slice, ast.Slice):
                return None
            else:
                steps.insert(0, _key_spot(hole.slice))
            hole = hole.value
        if not (isinstance(hole, ast.Name) and hole.id == name):
            return None
        return tuple(steps), tuple(one._replace(steps=len(steps)) for one in made)

    def _is_generator(self, target: Target) -> bool:
        """Whether *target*'s own body yields: a call to it makes a generator."""
        held = self._generators.get(id(target.func))
        if held is None:
            held = any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in own_nodes(target.func))
            self._generators[id(target.func)] = held
        return held

    def _yielded(self, target: Target) -> list[_Way]:
        """:meth:`_returned`'s, of a generator: the ways of each value its own body yields -- a bare ``yield``'s
        ``None``, a ``yield from``'s iterable's element (``[*]``)."""
        key = (id(target.func), _selves_key(target.bound))
        held = self._yields.get(key)
        if held is not None:
            return held
        self._yields[key] = [
            _stop(
                "cycle",
                owner_of(target.file, target.func),
                at=f"{target.file}:{getattr(target.func, 'lineno', '')}",
            )
        ]
        found: list[_Way] = []
        for node in own_nodes(target.func):
            if isinstance(node, ast.Yield):
                value = node.value if node.value is not None else ast.Constant(value=None)
                found += self._safely(value, node, target.file, target.func, selves=target.bound)
            elif isinstance(node, ast.YieldFrom):
                stepped = self._safely(node.value, node, target.file, target.func, selves=target.bound)
                found += self._stepped(stepped, "[*]")
        self._yields[key] = found
        return found

    def _safely(
        self, expr: ast.expr, at: ast.AST, file: str, func: ast.AST, selves: _Selves = ()
    ) -> list[_Way]:
        try:
            return self.read(expr, at, file, func, selves=selves)
        except Exception as error:  # noqa: BLE001 -- a reading that fails is a stop, not a failed build
            what = f"{type(error).__name__}: {error}"
            return [
                _stop(
                    "failed",
                    ast.unparse(expr),
                    what=what,
                    at=f"{file}:{getattr(at, 'lineno', '')}",
                )
            ]

    # -- the parameters --------------------------------------------------------

    def queue(self, sources: Iterable[HeldSource], rest: tuple[str, ...] = ()) -> None:
        """The parameters *sources*, a record's ways, end at: to be read; and the field of each ``self`` or object
        one ends at (:class:`FieldFrom`) -- with *rest*, the steps still to be taken past the ends, read on through
        the ParameterFroms and FieldFroms they lead to."""
        for source in sources:
            key = (source.site_owner, source.site_line or 0, source.name)
            if source.kind == KEY_PARAMETER:
                if key not in self.parameters:
                    self._pending.setdefault(key, self._functions[key])
                onward = tuple(source.steps) + rest
                if onward:
                    self._ask("parameter", key, onward)
            elif source.site_owner:
                path = end_path(source)
                if path is not None and path + rest:
                    path += rest
                    field = FIELD_STEP.match(path[0])
                    if field is not None:
                        self._ask("field", (source.site_owner, field.group(1)), path[1:])
            # An object field the way was read through: its FieldFrom, as where the way ended at the object.
            for owner, field, steps in source._read_through:
                self._ask("field", (owner, field), tuple(steps) + rest)
            for change in source.changes:
                self.queue(change.value)
            if rest:
                # A container made empty, read on at an element: what its changes put.
                values, _stays = held_elements(source, rest[0])
                self.queue(values, rest[1:])

    def ask_parameter(self, file: str, func: ast.AST, name: str) -> HeldSource:
        """Read the ParameterFrom of *func*'s parameter *name*: one a way of another reader ends at (a
        :class:`KeyFrom`'s source, :func:`sqlwrite.parameter_ends`).  The way as this reader spells it, its
        *site_owner* and *site_line* the ParameterFrom's."""
        (source,), _stops = _said([self._parameter(file, func, name)])
        self.queue([source])
        return source

    def ask_field(self, owner: str, field: str) -> None:
        """Read the FieldFrom of *owner*'s *field*: one a guard reading ``self.<field>`` off ``self`` names."""
        if owner:
            self._ask("field", (owner, field), ())

    def _ask(self, kind: str, key: tuple, rest: tuple[str, ...]) -> None:
        if len(rest) <= _FIELD_REST and (kind, key, rest) not in self._asked:
            self._asked[(kind, key, rest)] = None
            self._asks.append((kind, key, rest))

    def settle(self) -> None:
        """Read every parameter a record's way ends at, and the ones those reach; and every field asked."""
        while self._pending or self._asks:
            while self._pending:
                key, (file, func) = self._pending.popitem()
                if key in self.parameters:
                    continue
                made = self.parameters[key] = self._parameter_from(key, file, func)
                self.queue(made.sources)
            if not self._asks:
                continue
            kind, asked, rest = self._asks.pop(0)
            if kind == "parameter":
                parameter = self.parameters.get(asked)
                if parameter is not None:
                    self.queue(parameter.sources, rest)
                continue
            owner, name = asked
            field = self.fields.get((owner, name))
            if field is None:
                field = self.fields[(owner, name)] = self._field_from(owner, name)
                for binding in field.bindings:
                    self.queue(binding.sources)
                for change in field.changes:
                    self.queue(change.value)
            if rest:
                for binding in field.bindings:
                    self.queue(binding.sources, rest)

    # -- the fields ------------------------------------------------------------

    def _class_at(self, owner: str) -> Optional[tuple[str, ast.ClassDef]]:
        if self._classes is None:
            self._classes = {}
            for file, tree in self.trees.items():
                for node in walk(tree):
                    if isinstance(node, ast.ClassDef):
                        self._classes.setdefault(_class_key(file, node), (file, node))
        return self._classes.get(owner)

    def _family(self, file: str, cls: ast.ClassDef) -> list[tuple[str, ast.ClassDef]]:
        """*cls*'s corpus bases in its order, and its corpus subclasses: the classes ``self`` may be of."""
        found: dict[tuple[str, int], tuple[str, ast.ClassDef]] = {}
        for one_file, one in self.calls.types.mro(file, cls):
            found.setdefault((one_file, one.lineno), (one_file, one))
        todo = [(file, cls)]
        while todo:
            here_file, here = todo.pop()
            for one_file, one in self.calls.subclasses(here_file, here):
                if (one_file, one.lineno) not in found:
                    found[(one_file, one.lineno)] = (one_file, one)
                    todo.append((one_file, one))
        return list(found.values())

    def _stores(self) -> dict[str, list[tuple[str, str]]]:
        """``{field: [(file:line, class)]}``: each store of a field of the corpus -- ``class`` the method's whose
        ``self`` it is stored on, empty for another object (``x.f = v``, ``setattr(x, "f", v)``,
        ``object.__setattr__(x, "f", v)``: :func:`callfacts.named_write`)."""
        if self._stored is None:
            self._stored = {}
            for file, tree in self.trees.items():
                for node, inner in _with_functions(tree):
                    me = _first_positional(inner) if _method_class(inner) is not None else None
                    stored: list[tuple[ast.expr, str]] = []
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        stored = [(target, "") for target, _value in pathcond.assigned_targets(node)]
                    elif isinstance(node, ast.AugAssign):
                        stored = [(node.target, "")]
                    elif (
                        (written := callfacts.named_write(node, me)) is not None
                        and written.value is not None
                        and written.holder is not None
                        and isinstance(written.name, ast.Constant)
                        and isinstance(written.name.value, str)
                    ):
                        stored = [(written.holder, written.name.value)]
                    for target, named in stored:
                        if named:
                            holder, field = target, named
                        elif isinstance(target, ast.Attribute):
                            holder, field = target.value, target.attr
                        else:
                            continue
                        own = isinstance(holder, ast.Name) and me is not None and holder.id == me
                        self._stored.setdefault(field, []).append(
                            (f"{file}:{getattr(node, 'lineno', 0)}", self.class_owner(file, inner) if own else "")
                        )
        return self._stored

    def _changed_on_others(self) -> dict[str, list[tuple[str, bool]]]:
        """``{field: [(file:line, said)]}``: each place the corpus changes in place what a field holds on an object
        other than its method's ``self`` -- a builtin container's method changing it (:data:`callfacts.BUILTIN_METHODS`)
        or an item stored or deleted: ``taskSpec.datasetSpecList.append(datasetSpec)``, ``x.f[k] = v`` -- *said*
        where the object's class is declared (:meth:`Types.declared`), which :func:`changes.class_field_changes`
        then reads for its class."""
        if self._changed_others is None:
            self._changed_others = {}
            putting = frozenset(name for _kind, name in callfacts.BUILTIN_METHODS)
            for file, tree in self.trees.items():
                for node, inner in _with_methods(tree):
                    if (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr in putting
                    ):
                        held = node.func.value
                    elif isinstance(node, ast.Subscript) and isinstance(
                        node.ctx, (ast.Store, ast.Del)
                    ):
                        held = node.value
                    else:
                        continue
                    me = (
                        _first_positional(inner)
                        if _method_class(inner) is not None
                        else None
                    )
                    if not isinstance(held, ast.Attribute) or (
                        isinstance(held.value, ast.Name) and held.value.id == me
                    ):
                        continue
                    try:
                        said = bool(self.calls.types.declared(file, inner, held.value))
                    except Exception:  # noqa: BLE001 -- a holder not read is not said
                        said = False
                    self._changed_others.setdefault(held.attr, []).append(
                        (f"{file}:{node.lineno}", said)
                    )
        return self._changed_others

    def _field_from(self, owner: str, field: str) -> FieldFrom:
        """What *field* of an object of *owner* may hold: each binding of it in the class's methods and body and in
        its bases' and subclasses', read as a guard's name is; what may change the object it holds there; and why it
        may hold more."""
        place = self._class_at(owner)
        if place is None:
            return FieldFrom(
                owner=owner, field=field, stops=[KeyStop(kind="failed", name=field, what="no class of the corpus", at=[owner])]
            )
        try:
            family = self._family(*place)
        except Exception as error:  # noqa: BLE001 -- as _safely
            family = [place]
            failed = [KeyStop(kind="failed", name=field, what=f"{type(error).__name__}: {error}", at=[owner])]
        else:
            failed = []
        bindings: list[FieldBinding] = []
        immutable: list[bool] = []
        changes: list[_Change] = []
        stops: list[KeyStop] = list(failed)
        for file, cls in family:
            for statement in cls.body:
                if isinstance(statement, _FUNCTIONS) and statement.name == field:
                    stops.append(KeyStop(kind="method", name=field, at=[f"{file}:{statement.lineno}"]))
                elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and getattr(statement, "value", None) is not None:
                    for target, value in pathcond.assigned_targets(statement):
                        if isinstance(target, ast.Name) and target.id == field and value is not None:
                            bindings.append(
                                self._binding(file, statement, _class_key(file, cls), FIELD_CLASS, value, cls, immutable)
                            )
            for method in pathcond.methods_of(cls):
                me = _first_positional(method)
                if me is None or any(
                    isinstance(one, ast.Name) and one.id == "staticmethod" for one in method.decorator_list
                ):
                    continue
                touched = through_dict = False
                for node, inner in _with_functions(method):
                    if _is_field(node, me, field):
                        touched = True
                    if isinstance(node, (ast.Assign, ast.AnnAssign)):
                        how = FIELD_ANNOTATED if isinstance(node, ast.AnnAssign) else FIELD_ASSIGN
                        for target, value in pathcond.assigned_targets(node):
                            if not _is_field(target, me, field):
                                continue
                            if value is None:
                                stops.append(
                                    KeyStop(kind="element", name=field, what="a starred unpacking", at=[f"{file}:{node.lineno}"])
                                )
                                continue
                            bindings.append(self._binding(file, node, owner_of(file, method), how, value, inner, immutable))
                    elif isinstance(node, ast.AugAssign) and _is_field(node.target, me, field):
                        bindings.append(
                            self._binding(file, node, owner_of(file, method), FIELD_AUGMENTED, node.value, inner, immutable)
                        )
                    elif isinstance(node, (ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)):
                        bound = (
                            [node.target]
                            if isinstance(node, (ast.For, ast.AsyncFor))
                            else [item.optional_vars for item in node.items if item.optional_vars is not None]
                        )
                        if any(_is_field(one, me, field) for target in bound for one in walk(target)):
                            stops.append(
                                KeyStop(kind="bound", name=field, what="a loop's or a with's target", at=[f"{file}:{node.lineno}"])
                            )
                    elif (written := callfacts.named_write(node, me)) is not None:
                        if (
                            written.value is not None
                            and isinstance(written.holder, ast.Name)
                            and written.holder.id == me
                        ):
                            name = written.name
                            if isinstance(name, ast.Constant):
                                if name.value == field:
                                    bindings.append(
                                        self._binding(
                                            file,
                                            node,
                                            owner_of(file, method),
                                            FIELD_SETATTR,
                                            written.value,
                                            inner,
                                            immutable,
                                        )
                                    )
                            else:
                                bound_by, stopped_by = self._set_by_name(
                                    file,
                                    method,
                                    inner,
                                    written,
                                    field,
                                    family,
                                    immutable,
                                )
                                bindings += bound_by
                                stops += stopped_by
                    elif isinstance(node, ast.Attribute) and node.attr == "__dict__" and isinstance(node.value, ast.Name) and node.value.id == me:
                        through_dict = True
                if through_dict:
                    # Read -- ``__str__``'s ``for key in self.__dict__`` -- it sets nothing; changed in place, as
                    # the changes reading reads a field's object, it may set any field.
                    try:
                        raw = changes_mod.field_changes(self.calls, file, method, f"{me}.__dict__")
                    except Exception as error:  # noqa: BLE001 -- as _changed
                        raw = [
                            changes_mod.ObjectChange(
                                file, method.lineno, CHANGE_UNREAD, changes_mod.EVERY, f"{type(error).__name__}: {error}"
                            )
                        ]
                    sites = sorted({f"{one.file}:{one.line}" for one in raw})
                    if sites:
                        stops.append(
                            KeyStop(kind="computed", name=field, what=f"{me}.__dict__ changed in place", at=sites)
                        )
                if touched:
                    try:
                        raw = changes_mod.field_changes(self.calls, file, method, f"{me}.{field}")
                    except Exception as error:  # noqa: BLE001 -- as _changed
                        raw = [
                            changes_mod.ObjectChange(
                                file, method.lineno, CHANGE_UNREAD, changes_mod.EVERY, f"{type(error).__name__}: {error}"
                            )
                        ]
                    changes += self._made(raw)
        # What the field holds, changed in place on an object of the class outside its methods -- an expression
        # declared one: ``taskSpec.datasetSpecList.append(datasetSpec)`` (changes.class_field_changes).
        try:
            raw = changes_mod.class_field_changes(self.calls, *place, field)
        except Exception as error:  # noqa: BLE001 -- as _changed
            raw = [
                changes_mod.ObjectChange(
                    place[0],
                    place[1].lineno,
                    CHANGE_UNREAD,
                    changes_mod.EVERY,
                    f"{type(error).__name__}: {error}",
                )
            ]
        changes += self._made(raw)
        outside = sorted(at for at, stored_on in self._stores().get(field, ()) if not stored_on)
        if outside:
            stops.append(KeyStop(kind="outside", name=field, what="stored on another object, by the name", at=outside))
        unsaid = sorted(
            at for at, said in self._changed_on_others().get(field, ()) if not said
        )
        if unsaid:
            stops.append(
                KeyStop(
                    kind="outside",
                    name=field,
                    what="changed in place on another object whose class is not said, by the name",
                    at=unsaid,
                )
            )
        if bindings and all(immutable) and not stops:
            # Each binding holds a value nothing changes in place -- a text, a number, a column's value, a parameter
            # annotated so: the field is only bound again, as its bindings say, and what it is handed to keeps a
            # value no later step can change.
            changes = []
        seen: set[tuple] = set()
        said: list[HeldChange] = []
        for change in changes:
            mark = (change.at, change.kind, change.key, change.what, change.via)
            if mark not in seen:
                seen.add(mark)
                said.append(_change_said(change))
        unique_stops: dict[tuple, KeyStop] = {}
        for stop in stops:
            unique_stops.setdefault((stop.kind, stop.name, stop.what, tuple(stop.at)), stop)
        return FieldFrom(
            owner=owner,
            field=field,
            bindings=sorted(bindings, key=lambda one: (one.at.rsplit(":", 1)[0], int(one.at.rsplit(":", 1)[1]))),
            changes=said,
            stops=list(unique_stops.values()),
        )

    def _binding(
        self,
        file: str,
        statement: ast.AST,
        owner: str,
        how: str,
        value: ast.expr,
        func: ast.AST,
        immutable: list[bool],
    ) -> FieldBinding:
        """The binding of *value* at *statement*; whether it holds a value nothing changes in place goes on
        *immutable* (:func:`_immutable`)."""
        return _field_binding(
            file, statement, owner, how, self._safely(value, statement, file, func), func, immutable, self
        )

    def _set_by_keyword(
        self,
        file: str,
        method: ast.AST,
        inner: ast.AST,
        call: ast.Call,
        field: str,
        family: list[tuple[str, ast.ClassDef]],
    ) -> Optional[list[_Way]]:
        """The ways of what ``setattr(self, key, value)`` in *method* sets *field* to, where the loop over
        ``P.items()`` around it names each key and value and P is *method*'s parameter: at each caller, the value of the
        keyword *field* that P's dict holds (:meth:`_keywords_handed`).  Empty where no caller hands the name; ``None``
        for another setattr, or where a caller cannot be read -- the name may be any."""
        if inner is not method:
            return None
        handed = _items_of_parameter(method, call)
        if handed is None:
            return None
        return self._keywords_handed(file, method, handed, field, family, 1)

    def _set_by_name(
        self,
        file: str,
        method: ast.AST,
        inner: ast.AST,
        written: callfacts.NamedWrite,
        field: str,
        family: list[tuple[str, ast.ClassDef]],
        immutable: list[bool],
    ) -> tuple[list[FieldBinding], list[KeyStop]]:
        """What a write of ``self``'s attribute by a computed name binds *field* to: over a parameter's ``P.items()``,
        each caller's keyword (:meth:`_set_by_keyword`); on a spec, as its role says (:func:`specwrites.write_at`) --
        a ``__setattr__``'s write is its caller's assignment, binding nothing here; one in ``__init__``, in
        ``__setstate__`` or over names read binds the value it writes; a copy read off the other object by the name it
        sets binds that object's field of the name; a field the names leave out is not bound.  Else, or where the
        names are not read and leave the field out, a stop: the name may be any.

        A value ``__setstate__`` restores (what ``__getstate__`` of an object of its class saved) or one a copy reads
        off an object declared of the field's classes puts the field's own value back: it holds what the field's other
        bindings put there, so they say whether anything changes it in place (:func:`_immutable`)."""
        call, owner = written.call, owner_of(file, method)
        stop = KeyStop(
            kind="computed",
            name=field,
            what=ast.unparse(call),
            at=[f"{file}:{call.lineno}"],
        )
        keyed = self._set_by_keyword(file, method, inner, call, field, family)
        if keyed is not None:
            return (
                [
                    _field_binding(
                        file, call, owner, FIELD_SETATTR, keyed, inner, immutable, self
                    )
                ]
                if keyed
                else []
            ), []
        spec = specwrites.write_at(self.calls.types, file, inner, call)
        if spec is not None and spec.role == specwrites.MECHANISM:
            return [], []
        if spec is None or spec.names is None:
            return [], [stop]
        if field not in spec.names:
            return [], ([stop] if spec.reason else [])
        assert written.value is not None
        if spec.role in (specwrites.CONSTRUCT, specwrites.RESTORE, specwrites.NAMES):
            bound = self._binding(
                file, call, owner, FIELD_SETATTR, written.value, inner, immutable
            )
            if spec.role == specwrites.RESTORE:
                # Put back: the field's other bindings decide.
                immutable[-1] = True
            return [bound], []
        copies = (
            _copied_values(inner, written.value) if spec.role == specwrites.COPY else []
        )
        if copies and all(
            len(one.args) > 1 and ast.dump(one.args[1]) == ast.dump(written.name)
            for one in copies
        ):
            # Read off the other object by the name it is set by: that object's field of the name.
            ways: list[_Way] = []
            for copied in copies:
                ways += self._of_field(
                    self._safely(copied.args[0], call, file, inner), field
                )
            bound = _field_binding(
                file, call, owner, FIELD_SETATTR, ways, inner, immutable, self
            )
            if all(self._of_family(file, inner, one.args[0], family) for one in copies):
                # Put back: the field's other bindings decide.
                immutable[-1] = True
            return [bound], []
        row = _row_parameter(inner) if spec.role == specwrites.READS_ROW else None
        if row is not None:
            # The row's item of the field's name (callfacts.ROW_READ): its reader names the column on its table.
            ways = self._of_field([self._parameter(file, inner, row)], field)
            bound = _field_binding(file, call, owner, FIELD_ROW, ways, inner, immutable, self)
            # A column's value, as a rows way's is (:func:`_immutable`): nothing changes it in place.
            immutable[-1] = True
            return [bound], []
        return [], [stop]

    def _of_family(
        self,
        file: str,
        func: ast.AST,
        expression: ast.expr,
        family: list[tuple[str, ast.ClassDef]],
    ) -> bool:
        """Whether *expression*, read in *func* of *file*, is declared an object of *family*'s classes only."""
        declared = self.calls.types.declared(file, func, expression)
        return bool(declared) and set(_selves_key(tuple(declared or ()))) <= set(
            _selves_key(tuple(family))
        )

    def _keywords_handed(
        self,
        file: str,
        func: ast.AST,
        name: str,
        field: str,
        family: list[tuple[str, ast.ClassDef]],
        level: int,
    ) -> Optional[list[_Way]]:
        """The ways of the value each call of *func* hands under the key *field* in its parameter *name*'s dict -- a
        dict of constant keys (a literal, or the keywords :func:`bind` leaves to ``**kwargs``), or the caller's own
        parameter, read on at its callers up to :data:`_KEYWORD_LEVELS` calls -- each with the calls it came through
        on its route.  ``None`` where any caller cannot be read, as a ParameterFrom stops: no caller, a call Calls
        misses, a ``**`` at the call, another value, a level too deep.  A method read off its class that hands its own
        ``self`` from a class outside *family* is skipped: that call sets the field of an object of another class."""
        tree = self.trees.get(file)
        target = Target(file, func, pathcond.class_of(tree, func) if tree is not None else None)
        sites = self.calls.callers(target)
        if not sites or self.calls.missed(target):
            return None
        ways: list[_Way] = []
        for site in sites:
            here = f"{site.file}:{site.call.lineno}"
            try:
                placed = self.calls.callees(site.file, site.func, site.call)
                if placed.on_class and self._hands_other_self(site, family):
                    continue
                given = bind(site.call, target, placed.on_class).get(name)
            except Exception:  # noqa: BLE001 -- as _safely
                return None
            if given is None:
                return None
            at, read_file, read_func = _where_read(given, site.call, site.file, site.func, file, func)
            if isinstance(given, ast.Dict) and all(
                isinstance(key, ast.Constant) and isinstance(key.value, str) for key in given.keys
            ):
                for key, value in zip(given.keys, given.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value == field:
                        ways += [
                            one._replace(route=(here,) + one.route)
                            for one in self._safely(value, at, read_file, read_func)
                        ]
            elif (
                read_func is site.func
                and isinstance(given, ast.Name)
                and given.id in _parameters(site.func)
                and not _rebinds(site.func, given.id)
                and level < _KEYWORD_LEVELS
            ):
                outer = self._keywords_handed(site.file, site.func, given.id, field, family, level + 1)
                if outer is None:
                    return None
                ways += [one._replace(route=(here,) + one.route) for one in outer]
            else:
                return None
        return ways

    def _hands_other_self(self, site: CallSite, family: list[tuple[str, ast.ClassDef]]) -> bool:
        """Whether *site*, a method read off its class, hands its own ``self`` and is a method of a class outside
        *family*."""
        me = _first_positional(site.func)
        if me is None or not site.call.args or not (
            isinstance(site.call.args[0], ast.Name) and site.call.args[0].id == me
        ):
            return False
        tree = self.trees.get(site.file)
        cls = pathcond.class_of(tree, site.func) if tree is not None else None
        return cls is not None and (site.file, cls.lineno) not in {(one, held.lineno) for one, held in family}

    def _parameter_from(
        self, key: tuple[str, int, str], file: str, func: ast.AST
    ) -> ParameterFrom:
        owner, line, name = key
        tree = self.trees.get(file)
        target = Target(
            file, func, pathcond.class_of(tree, func) if tree is not None else None
        )
        ways: list[_Way] = []
        printed: list[HeldPrinted] = []
        sites: list[CallSite] = self.calls.callers(target)
        for site in sites:
            here = f"{site.file}:{site.call.lineno}"
            try:
                handed = self.calls.handed(site, target)
            except Exception as error:  # noqa: BLE001 -- as _safely
                ways.append(
                    _stop(
                        "failed", name, what=f"{type(error).__name__}: {error}", at=here
                    )
                )
                continue
            given = handed.get(name)
            if given is None:
                ways.append(_stop("handed_spread", name, at=here))
                continue
            read_at, read_file, read_func = _where_read(given, site.call, site.file, site.func, file, func)
            ways += [one._replace(route=(here,) + one.route) for one in self._safely(given, read_at, read_file, read_func)]
            if read_func is site.func:
                printed += [
                    _printed_said(one._replace(at=here))
                    for one in self._handed_printed(site, given, callfacts.immutable_annotation(_annotation(func, name)))
                ]
        if not sites:
            ways.append(_stop("no_caller", name, at=f"{owner}:{line}"))
        ways += self._sent(file, func, name)
        for why in self.calls.missed(target):
            ways.append(_stop("missed", owner, what=why, at=f"{owner}:{line}"))
        sources, stops = self.said(ways, name, f"{owner}:{line}")
        return ParameterFrom(
            owner=owner,
            line=line,
            parameter=name,
            sources=sources,
            stops=stops,
            declared=values.declared(func, name),
            printed=printed,
        )

    def _handed_printed(self, site: CallSite, given: ast.expr, unchanging: bool = False) -> tuple[_Printed, ...]:
        """The prints of the function holding the call *site* whose hole holds the name *given* the call hands -- or
        a part of it, as :meth:`_hole_of` reads one --, printed last of the name's bindings and it on every way to the
        call, with no change in place of what it holds between (:meth:`_read_printed`, read at the call as at a
        ``return``) -- none to look for where the parameter is declared of values no change in place can touch
        (*unchanging*, :func:`callfacts.immutable_annotation`).  ``JobGeneratorThread.runImpl`` binds ``cloudName`` at
        614 only, prints ``cloud={cloudName}`` at 627 and hands it to ``doGenerate``'s ``cloudName: str | None`` at
        771, past a call handing it to ``doBrokerage`` at 690: a run's record of 627 says the value the call handed.
        None where *given* is no name, or the call is the print's own."""
        statement = _statement_of(site.call)
        if not isinstance(given, ast.Name) or statement is None:
            return ()
        key = (id(statement), None, ("handed", given.id, unchanging))
        held = self._printed_at.get(key)
        if held is None:
            tree = self.trees.get(site.file)
            caller = Target(site.file, site.func, pathcond.class_of(tree, site.func) if tree is not None else None)
            held = self._printed_at[key] = tuple(
                one
                for one in self._read_printed(caller, statement, given.id, unchanging)
                if one.statement != f"{site.file}:{statement.lineno}"
            )
        return held

    def _sent(self, file: str, func: ast.AST, name: str) -> list[_Way]:
        """The ways of what the corpus's client sends an endpoint's parameter *name* (not ``req``), from each send to
        its route (:func:`endpoints.sent_route`): the request's element ``[name]`` read at the send -- a literal's
        entry, a put into it (``data["code"] = code`` under ``if code:``) --, through the client's method
        (:data:`endpoints.SENDS`: ``post`` decoded, ``get`` converted, ``post_files`` unknown); and where the request
        may lack the key, the parameter's default, which the server binds then.  Each with the send first on its
        route, and sent.  ``Client.kill_jobs`` posts ``{"job_ids": job_ids}`` and puts ``code`` under ``if code:``:
        ``job_api.kill``'s ``code`` is ``Client.kill_jobs``' ``code`` through ``HttpClient.post``, and ``None``.
        The callers outside the corpus stay a stop (``no_caller``)."""
        from bamboo.codemap.panda import endpoints

        if name == "req":
            return []
        if self._routes is None:
            self._routes = {}
            for _version, route, owner in endpoints.routes_in(self.trees):
                self._routes.setdefault(owner, set()).add(route)
        routes = self._routes.get(f"{file}::{def_name(func)}")
        if not routes:
            return []
        default = _default_of(func, name)
        found: list[_Way] = []
        for site, target, method, route, data in self._client_sends():
            if route not in routes:
                continue
            here = f"{site.file}:{site.call.lineno}"
            sent, always = _key_sent(data, site.func, name)
            if sent:
                ways = self._safely(data, *_where_read(data, site.call, site.file, site.func, target.file, target.func))
                made = _Through(f"{endpoints.HTTP_CLIENT_CLASS}.{method}", here, endpoints.SENDS[method])
                found += [
                    one._replace(route=(here,) + one.route, sent=True)
                    for one in _through(_taken(ways, f"[{name!r}]"), made)
                ]
            if not always and default is not None:
                found += [
                    one._replace(route=(here,) + one.route, sent=True)
                    for one in self._safely(default, default, file, func)
                ]
        return found

    def _client_sends(self) -> list[tuple[CallSite, Target, str, str, ast.expr]]:
        """:func:`endpoints.client_sends` that hand a request (``data``), read once."""
        from bamboo.codemap.panda import endpoints

        if self._sends is None:
            self._sends = [
                (site, target, method, route, data)
                for site, target, method, route, data in endpoints.client_sends(self.calls, self.trees)
                if data is not None
            ]
        return self._sends


def _gives(
    types, file: str, func: ast.AST, call: ast.Call, library: Optional[tuple[str, str]]
) -> str:
    """What the value of *call*, outside the corpus, is of its one argument, as :mod:`callfacts` says: a function
    of an imported module's (*library*), else a builtin's."""
    if library is None:
        function = callfacts.builtin_function(types, file, func, call)
        if function is None or function.gives is None:
            return THROUGH_UNKNOWN
        if function.gives in callfacts.CONVERTING:
            return THROUGH_CONVERTED
        return function.gives
    module, name = library
    if library in callfacts.JSON_MAKERS or name in callfacts.READ_AGAIN:
        return THROUGH_DECODED
    if library in callfacts.COPIES:
        return THROUGH_COPY
    if name == callfacts.SERIALIZING:
        return THROUGH_TEXT
    if module.split(".")[0] in callfacts.COMPUTING_MODULES:
        return THROUGH_COMPUTED
    return THROUGH_UNKNOWN


def _raised(literal: str, through: list[_Through]) -> Optional[tuple[_Through, str]]:
    """The call of *through*, in the order run, that raises on the literal *literal* (its repr) and the exception's
    name: each run on what the one before made while :func:`evaluate.run` runs it and no step comes between, a JSON
    maker handed hooks the last (they make its value); ``None`` where none is known to raise."""
    try:
        value = ast.literal_eval(literal)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None
    for call in through:
        if not call.runs or call.steps:
            return None
        made = evaluate.run(call.call, value)
        if isinstance(made, evaluate.Raised):
            return call, made.error
        if made is evaluate.UNKNOWN or call.hooks:
            return None
        value = made
    return None


def _merged(sources: list[HeldSource]) -> list[HeldSource]:
    """*sources* with those ending alike -- the same kind, name, places, site, column, steps and paths -- and made
    through the same f-strings (the ``f''`` entries of their *through*) kept once, in the order each first comes: the
    one of least route, then through, then all it holds (:func:`_kept_first`), so that the kept way does not hang on
    the order the ways were read in."""
    kept: dict[tuple, HeldSource] = {}
    for one in sources:
        key = (
            one.kind,
            one.name,
            one.line,
            tuple(one.at),
            one.site_owner,
            one.site_line,
            one.column,
            one.attr,
            tuple(one.steps),
            tuple(one.paths),
            tuple(step.at for step in one.through if step.call == _FORMATTED),
        )
        held = kept.get(key)
        if held is None or _kept_first(one) < _kept_first(held):
            kept[key] = one
    return list(kept.values())


def _kept_first(source: HeldSource) -> tuple:
    """The order :func:`_merged` keeps one of the ways ending alike by: route, then through, then the whole source."""
    return (
        tuple(source.route),
        tuple((step.call, step.at, step.gives) for step in source.through),
        source.model_dump_json(),
    )


def _said(ways: list[_Way]) -> tuple[list[HeldSource], list[KeyStop]]:
    """*ways* as the record keeps them, each once; *route* and *through* in the order the value went.  A literal a
    call on the way raises on is a stop there."""
    sources: dict[tuple, HeldSource] = {}
    stops: dict[tuple, KeyStop] = {}
    for one in ways:
        route, through = list(reversed(one.route)), list(reversed(one.through))
        raised = (
            _raised(one.name, through) if one.kind == KEY_CONSTANT and through else None
        )
        if raised is not None:
            call, error = raised
            one = _stop("raises", one.name, f"{call.call} raises {error}", call.at)
        if one.kind == _STOP:
            at = [*route, one.at] if one.at else route
            stops.setdefault(
                (one.stop, one.name, one.what, tuple(at), one.stop_paths),
                KeyStop(kind=one.stop, name=one.name, what=one.what, at=at, paths=list(one.stop_paths)),
            )
            continue
        # A ``-``'s right side is the record's way as its left side is: one source where both reach it; so are the
        # paths it went through with.
        unmarked = tuple(call._replace(drops=False, held=()) for call in one.through)
        key = (
            one._replace(
                line=None,
                end_file="",
                through=unmarked,
                puts=(),
                chosen=(),
                printed=(),
                put_at=(),
                returned_empty=False,
                levelled=False,
                caught=False,
                read_through=(),
                iterated=False,
                values_beside=False,
            ),
            tuple(route),
        )
        elements, elements_stops = _said(list(one.elements)) if one.elements else ([], [])
        held = sources.setdefault(
            key,
            HeldSource(
                kind=one.kind,
                line=one.line,
                name=one.name,
                site_owner=one.site_owner,
                site_line=one.site_line,
                paths=list(one.paths),
                column=one.column,
                attr=one.attr,
                column_unread=one.column_unread,
                steps=list(one.steps),
                through=[
                    HeldThrough(
                        call=call.call,
                        at=call.at,
                        gives=call.gives,
                        hooks=list(call.hooks),
                        after_steps=call.steps,
                    )
                    for call in through
                ],
                route=route,
                changes=[_change_said(change) for change in one.changes],
                made_empty=one.made_empty,
                untouched=one.untouched,
                elements=elements,
                elements_stops=elements_stops,
                sent=one.sent,
                keyed=[HeldKeyed(at=at, by=by, key=key) for at, by, key in one.keyed],
                aggregate=_aggregate_said(one.aggregate),
                iterated=one.iterated,
                values_beside=one.values_beside,
            ),
        )
        # Ways the same but for how their first step was taken are one, iterated only where each of them is; so,
        # where each adds no value of its own beside its puts' values.
        held.iterated = held.iterated and one.iterated
        held.values_beside = held.values_beside and one.values_beside
        # A way the same but for the prints of a call's value: the prints of each, once.
        for printed in reversed(one.printed):
            said = _printed_said(printed)
            if said not in held.printed:
                held.printed.append(said)
        if one.end_file and one.line is not None and f"{one.end_file}:{one.line}" not in held.at:
            held.at.append(f"{one.end_file}:{one.line}")
        held.chosen.extend(place for place in one.chosen if place not in held.chosen)
        held._read_through.extend(item for item in one.read_through if item not in held._read_through)
    for held in sources.values():
        held.at.sort(key=_place_order)
        held.chosen.sort(key=_place_order)
    return list(sources.values()), list(stops.values())


def _printed_said(printed: _Printed) -> HeldPrinted:
    return HeldPrinted(
        at=printed.at,
        statement=printed.statement,
        hole=printed.hole,
        expression=printed.expression,
        steps=list(printed.steps),
        through=[
            HeldThrough(call=call.call, at=call.at, gives=call.gives, hooks=list(call.hooks), after_steps=call.steps)
            for call in printed.through
        ],
        after_steps=printed.steps_before,
    )


def _place_order(place: str) -> tuple[str, int]:
    """A ``file:line``'s order: by file, then by line."""
    file, _, line = place.rpartition(":")
    return file, int(line)


def _end_sites(guards: Iterable[GuardFrom], reader: _Reader) -> set[str]:
    """``file:line`` of each place on a way whose tests say which way a run took, on a GuardFrom's, a ParameterFrom's
    or a FieldFrom binding's way, as :func:`_change_sites` reads their changes: where it ends
    (:attr:`HeldSource.at`), the source's own statement; each call outside the corpus it went through
    (:attr:`HeldThrough.at`), an operator's statement among them; each binding it came from that was one of several
    reaching its read (:attr:`HeldSource.chosen`), and each one a value a change on it stores came from; each call of
    the corpus on it (:attr:`HeldSource.route`), the one whose return the value is or the caller's that hands it in;
    each selection by a computed key it went through (:attr:`HeldSource.keyed`).  Every place on the way, then."""
    found: set[str] = set()
    for source in _way_sources(guards, reader):
        found.update(source.at)
        found.update(call.at for call in source.through if call.at)
        found.update(source.chosen)
        found.update(source.route)
        found.update(one.at for one in source.keyed)
        # Which binding a value a change stores came from is the tests at it too: getScoutJobData_JEDI's ``maxWallTime
        # = 0`` under ``if maxWallTime < 60 * 60:`` (949), stored into returnMap at 952 by way of median.
        found.update(place for change in source.changes for value in change.value for place in value.chosen)
    return found


def _way_sources(guards: Iterable[GuardFrom], reader: _Reader) -> list[HeldSource]:
    """The sources of the GuardFroms', the ParameterFroms' and the FieldFrom bindings' ways."""
    return [
        *(source for guard in guards for source in guard.sources),
        *(source for parameter in reader.parameters.values() for source in parameter.sources),
        *(source for field in reader.fields.values() for binding in field.bindings for source in binding.sources),
    ]


def _selections(guards: Iterable[GuardFrom], reader: _Reader) -> set[tuple[str, str]]:
    """``(at, by)`` of each selection by a computed key on a GuardFrom's, a ParameterFrom's or a FieldFrom binding's
    way whose key reads names (:meth:`_Reader._selection`): the names get GuardFroms at its line."""
    return {
        (one.at, one.by)
        for source in _way_sources(guards, reader)
        for one in source.keyed
        if (one.at, one.by) in reader.selections
    }


def _unchanging(func: ast.AST, name: str, site: ast.AST, ways: list[_Way]) -> bool:
    """Whether nothing can change in place what *site* gives *name*: a parameter annotated with such types only, or
    a value every way of which ends at a literal or a column's value, through no call."""
    if site is getattr(func, "args", None):
        return callfacts.immutable_annotation(_annotation(func, name))
    ends = [one for one in ways if one.kind != _STOP]
    return bool(ends) and all(
        one.kind in (KEY_CONSTANT, KEY_ROWS, KEY_SEQUENCE)
        and not one.through
        and not one.steps
        for one in ends
    )


def _field_binding(
    file: str,
    statement: ast.AST,
    owner: str,
    how: str,
    ways: list[_Way],
    func: ast.AST,
    immutable: list[bool],
    reader: "_Reader",
) -> FieldBinding:
    """The binding at *statement* whose value's ways are *ways*, kept as *reader* keeps a record's
    (:meth:`_Reader.said`); whether it holds a value nothing changes in place goes on *immutable*
    (:func:`_immutable`)."""
    immutable.append(_immutable(func, ways))
    sources, stops = reader.said(ways, owner, f"{file}:{getattr(statement, 'lineno', 0)}")
    return FieldBinding(
        at=f"{file}:{getattr(statement, 'lineno', 0)}", owner=owner, how=how, sources=sources, stops=stops
    )


#: How many calls back a parameter's dict of keywords is read for a setattr's name: the plugin's ``__init__(self,
#: job, **params)`` hands its ``params`` on to the base's, and the call that builds the plugin names the keywords.
_KEYWORD_LEVELS = 3


def _items_of_parameter(method: ast.AST, call: ast.Call) -> Optional[str]:
    """P where *call* is ``setattr(self, key, value)`` in a ``for key, value in P.items()`` of *method*'s own body
    (:func:`calls.keyed_setattr`), P a parameter *method* does not bind again (``AdderPluginBase.__init__``'s
    ``params``); else ``None``."""
    held = keyed_setattr(method, call)
    if held is None or held.id not in _parameters(method) or _rebinds(method, held.id):
        return None
    return held.id


def _row_parameter(func: ast.AST) -> Optional[str]:
    """The row a spec's row read is handed (:data:`callfacts.ROW_READ`): ``values`` of ``pack(self, values)``, its
    parameter after the object."""
    arguments = getattr(func, "args", None)
    positional = (
        [*arguments.posonlyargs, *arguments.args] if arguments is not None else []
    )
    return positional[1].arg if len(positional) > 1 else None


def _copied_values(func: ast.AST, value: ast.expr) -> list[ast.Call]:
    """The ``getattr(other, name)`` calls a copy by name writes (:data:`specwrites.COPY`): *value* itself, or each
    binding of the local it names in *func* (``pack_gs``' ``val = getattr(gshare, attr)``)."""
    if not isinstance(value, ast.Name):
        values = [value]
    elif isinstance(func, _FUNCTIONS):
        values = list(pathcond.assigned_expressions(func).get(value.id, []))
    else:
        values = []
    return [
        one
        for one in values
        if isinstance(one, ast.Call)
        and isinstance(one.func, ast.Name)
        and one.func.id == "getattr"
        and one.args
    ]


def _immutable(func: ast.AST, ways: list[_Way]) -> bool:
    """Whether every way of a field's binding ends at a value nothing can change in place: a literal or a column's
    value, through no call and stepped into nothing; or a parameter of *func* itself annotated with such types only
    (``job_status: str``).  A way that stops says nothing, so it is not."""
    return bool(ways) and all(
        _fixed(one)
        or (
            not one.steps
            and not one.through
            and one.kind == KEY_PARAMETER
            and not one.route
            and callfacts.immutable_annotation(_annotation(func, one.name))
        )
        for one in ways
    )


def _fixed(way: _Way) -> bool:
    """Whether *way* ends at a value nothing can change in place by itself: a literal or a column's value, through
    no call and stepped into nothing."""
    return (
        not way.steps
        and not way.through
        and way.kind in (KEY_CONSTANT, KEY_ROWS, KEY_SEQUENCE)
    )


def _annotation(func: ast.AST, name: str) -> Optional[ast.expr]:
    arguments: Optional[ast.arguments] = getattr(func, "args", None)
    if arguments is None:
        return None
    for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
        if one.arg == name:
            return one.annotation
    return None


def _change_said(change: _Change) -> HeldChange:
    """*change* as a record says it.  What a change inside a part of the value puts (``weightMap[w].append(x)``) is
    said where an element is taken -- the part's own put there (:func:`_on_element`), the way through it read on --,
    not on the container: there it says only which part changed and how.  Every logger object's ``msgBuffer`` append
    of each message, and a broker's map of candidate tuples on every way left at the map, would otherwise copy each
    put's value into every record holding the container."""
    value, stops = _said(list(_put_value_of(change))) if change.kind != CHANGE_INNER else ([], [])
    if change.uncarried:
        stops = [KeyStop(kind="uncarried", name=change.uncarried, what=change.at)]
    return HeldChange(
        at=change.at,
        kind=change.kind,
        key=change.key,
        what=change.what,
        via=list(change.via),
        value=value,
        value_stops=stops,
        value_text=change.value_text,
        key_text=change.key_text,
    )


def _value_text(value: Optional[ast.expr]) -> str:
    """*value* as the source spells it (:attr:`HeldChange.value_text`), cut at :data:`VALUE_TEXT_CUT` characters."""
    if value is None:
        return ""
    text = ast.unparse(value)
    return text if len(text) <= VALUE_TEXT_CUT else text[: VALUE_TEXT_CUT - 3] + "..."


def _statement_of(node: ast.AST) -> Optional[ast.stmt]:
    here: Optional[ast.AST] = node
    while here is not None and not isinstance(here, ast.stmt):
        here = getattr(here, "parent", None)
    return here


def _walrus_before(name: str, point: ast.AST, statement: Optional[ast.stmt]) -> Optional[ast.NamedExpr]:
    """The ``:=`` binding *name* in *statement*'s own expressions -- not its body's statements, not a lambda's --
    whose target *point* is, else the last one *point* comes after: the binding of a read in the statement that
    binds it.  :func:`pathcond.held_at` reads bindings by statements, so a ``:=`` reaches no read in its own
    statement: ``if pseudo_coll_list := ds_list_dict["pseudo_coll_list"]:`` and ``nStaging == 0`` in ``if (nStaging
    := ...) is not None and nStaging == 0:`` read it.  After is by place in the text, the order Python runs an
    expression in."""
    if statement is None:
        return None
    here = (getattr(point, "lineno", 0), getattr(point, "col_offset", 0))
    found: Optional[ast.NamedExpr] = None
    stack = [
        child
        for child in ast.iter_child_nodes(statement)
        if not isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
    ]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name) and node.target.id == name:
            if node.target is point:
                return node
            end = (node.end_lineno or 0, node.end_col_offset or 0)
            if end <= here and (found is None or end > (found.end_lineno or 0, found.end_col_offset or 0)):
                found = node
        stack.extend(ast.iter_child_nodes(node))
    return found


def _function_at(tree: ast.AST, name: str, line: int) -> Optional[ast.AST]:
    for node in walk(tree):
        if (
            isinstance(node, _FUNCTIONS)
            and spells(node, name)
            and node.lineno <= line <= (node.end_lineno or node.lineno)
        ):
            return node
    return None


def _statement_at(func: ast.AST, line: int) -> Optional[ast.stmt]:
    for node in walk(func):
        if isinstance(node, ast.stmt) and node is not func and node.lineno == line:
            return node
    return None


def _names(test: ast.expr, func: ast.AST) -> dict[str, ast.expr]:
    """The names *test* reads that are *func*'s parameters or locals, or an enclosing function's it reads as a
    closure (:func:`_enclosed`) -- not a module's name or a comprehension's own -- each at its first read; and each
    object rooted at ``self`` or ``cls`` that a field or method is read off,
    by its path: ``self`` for ``self.splitRule is None``, ``self.taskSpec`` for ``self.taskSpec.usePrePro()`` -- the
    object a :class:`WriteFrom` of an arm writing ``self.splitRule`` or ``self.taskSpec.splitRule`` writes."""
    inner = {
        target.id
        for node in walk(test)
        if isinstance(node, ast.comprehension)
        for target in walk(node.target)
        if isinstance(target, ast.Name)
    }
    own = _parameters(func)
    found: dict[str, ast.expr] = {}
    parts = {id(node.value) for node in walk(test) if isinstance(node, ast.Attribute)}
    for node in walk(test):
        if isinstance(node, ast.Attribute) and id(node) not in parts:
            path = _self_path(node.value)
            if path is not None:
                found.setdefault(path, node.value)
        elif (
            isinstance(node, ast.Name)
            and node.id not in ("self", "cls")
            and node.id not in inner
        ):
            if node.id in own or _binds(func, node.id) or _enclosed(func, node.id):
                found.setdefault(node.id, node)
    return found


def _enclosed(func: ast.AST, name: str) -> bool:
    """Whether *func* reads *name* as a closure: it neither binds nor declares it ``global``, and an enclosing
    function holds it (:func:`pathcond.closure_scope`)."""
    return name not in pathcond.declared_names(func)[0] and pathcond.closure_scope(func, name, _holds) is not None


def _self_values(test: ast.expr) -> list[str]:
    """The fields *test* reads as values off ``self`` itself -- ``attempt_nr`` in ``self.attempt_nr is not None`` --,
    not a method it calls (``self.isCancelled()``)."""
    called = {id(node.func) for node in walk(test) if isinstance(node, ast.Call)}
    return sorted(
        {
            node.attr
            for node in walk(test)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and id(node) not in called
        }
    )


def _self_path(node: ast.expr) -> Optional[str]:
    """``self.taskSpec`` for that expression: attributes on ``self`` or ``cls``, or ``None``."""
    here = node
    while isinstance(here, ast.Attribute):
        here = here.value
    if isinstance(here, ast.Name) and here.id in ("self", "cls"):
        return ast.unparse(node)
    return None


def _written(
    statement: ast.stmt,
    subject: str,
    calls: Calls,
    file: str,
    func: ast.AST,
    methods: dict[str, set[str]],
) -> list[tuple[ast.expr, Optional[ast.expr]]]:
    """The objects *statement*, an arm writing *subject*, writes the field of, each with the value it gives there:
    ``(jobSpec, taskSpec.jediTaskID)`` for ``jobSpec.jediTaskID = taskSpec.jediTaskID``, at any depth of a tuple
    target (:func:`pathcond.assigned_targets`); ``(o, v)`` for ``setattr(o, "f", v)``; the receiver and no value
    for ``o.f += v`` and for a call at the line of a method of the subject's class (``taskSpec.setOnHold()``) --
    placed there, or, a receiver the build tells no class of (``taskSpec, cloudName, inputChunk = tmpInputItem``),
    named as a method the class defines (*methods*, by class name).  An SQL arm's statement fills a bind or the
    statement's text (``varMap[":status"] = ...``), or hands the text on (``taskBuffer.querySQLS(...)``): none."""
    owner, _, field = subject.rpartition(".")
    found: list[tuple[ast.expr, Optional[ast.expr]]] = []
    if isinstance(statement, ast.AugAssign):
        reread = statement.target
        if isinstance(reread, ast.Attribute) and reread.attr == field:
            found.append((reread.value, None))
        return found
    for target, value in pathcond.assigned_targets(statement):
        if isinstance(target, ast.Attribute) and target.attr == field:
            found.append((target.value, value))
    if found or not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
        return found
    call = statement.value
    if isinstance(call.func, ast.Name) and call.func.id == "setattr":
        if len(call.args) == 3 and isinstance(call.args[1], ast.Constant) and call.args[1].value == field:
            found.append((call.args[0], call.args[2]))
        return found
    if isinstance(call.func, ast.Attribute):
        placed = calls.callees(file, func, call)
        if placed.targets:
            if any(target.cls is not None and target.cls.name == owner for target in placed.targets):
                found.append((call.func.value, None))
        elif call.func.attr in methods.get(owner, ()):
            found.append((call.func.value, None))
    return found


def _object_ways(
    said: tuple[list[HeldSource], list[KeyStop]], role: str = WRITE_OBJECT
) -> tuple[list[HeldSource], list[KeyStop]]:
    """A write's ways without what may change the object on them (*changes*) but a spec's row read (a change of kind
    :data:`CHANGE_ROW`, ``job.pack(res)``): which object a name holds and which statement's rows fill it, not what
    else it holds -- a reader binding it to a guard's compares where the ways end, or testing a row it saw against the
    rows the object was filled from; ways the same once cut so are one, and ways filled from other rows stay apart.
    A value's way (*role* :data:`WRITE_VALUE`) keeps too each store of the attribute it is read off, its first step:
    ``job.prodUserID`` read at ``insertNewJob`` 3082 is what ``job.prodUserID = user`` at 3079 stored, where that ran,
    not the field the caller handed."""
    sources: list[HeldSource] = []
    for one in said[0]:
        read_off = one.steps[0] if role == WRITE_VALUE and one.steps and one.steps[0].startswith(".") else None
        cut = one.model_copy(
            update={
                "changes": [
                    change
                    for change in one.changes
                    if change.kind == CHANGE_ROW or (change.kind == CHANGE_STORE and change.key == read_off)
                ]
            }
        )
        if cut not in sources:
            sources.append(cut)
    return sources, said[1]


#: A row-naming term an equality picks the rows by: ``PandaID=:PandaID``.
_KEY_TERM = re.compile(r"^\s*(\w+)\s*=\s*(:\w+)\s*$")
#: An element step: ``[*]``, ``[0]``.
_ELEMENT_STEP = re.compile(r"^\[(\*|0)\]$")
#: An item step of a mapping, by a constant key: ``['name']``.
_ITEM_STEP = re.compile(r"^\['(\w+)'\]$")


def _read_terms(key_froms: Iterable[KeyFrom]) -> dict[tuple[str, int], dict[str, tuple[str, str]]]:
    """Each read statement's columns it picks its rows by with a term filled by one parameter of its function, the
    same on every text: ``{(owner, line): {attribute: (parameter, item)}}`` -- ``peekJob``'s select at 511,
    ``{"JobSpec.PandaID": ("pandaID", "")}``.  A term read (:attr:`KeyFrom.reads`), an equality, whose sources in
    the function itself (no *via*) are the parameter alone (one source, however many texts say it), the bind's
    value itself (:attr:`KeySource.paths` ``()``); where the statement builds the term in a loop over that
    parameter's keys (:attr:`KeyFrom.keyed`), its item of the term's key: ``queryDatasetWithMap``'s ``name=:name``
    over ``map``, ``("map", "name")``."""
    seen: dict[tuple[str, int], dict[str, set[tuple[str, str]]]] = {}
    for one in key_froms:
        term = _KEY_TERM.match(one.term)
        if not one.reads or not one.attr or one.unread or term is None:
            continue
        local = list(
            {
                (source.kind, source.name, tuple(source.paths), source.attr, source.site_owner): source
                for source in one.sources
                if not source.via
            }.values()
        )
        filled = (
            local[0].name
            if len(local) == 1
            and local[0].kind == KEY_PARAMETER
            and local[0].paths == ["()"]
            and not local[0].attr
            and local[0].site_owner == one.owner
            else ""
        )
        item = term.group(1) if filled and one.keyed and one.keyed == filled else ""
        if one.keyed and not item:
            filled = ""
        seen.setdefault((one.owner, one.statement), {}).setdefault(one.attr, set()).add((filled, item))
    return {
        site: {attr: next(iter(names)) for attr, names in columns.items() if len(names) == 1 and ("", "") not in names}
        for site, columns in seen.items()
    }


def _parameters_by_owner(records: Iterable[ParameterFrom]) -> dict[tuple[str, str], Optional[ParameterFrom]]:
    """The ParameterFroms by their function's owner and parameter; ``None`` where two functions share an owner."""
    found: dict[tuple[str, str], Optional[ParameterFrom]] = {}
    for one in records:
        key = (one.owner, one.parameter)
        found[key] = None if key in found else one
    return found


def _row_keys(
    sources: list[HeldSource],
    stops: list[KeyStop],
    file: str,
    func: ast.AST,
    terms: dict[tuple[str, int], dict[str, tuple[str, str]]],
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
    nodes: Optional[dict[str, tuple[ast.expr, ast.Call]]] = None,
) -> list[RowKeyTie]:
    """:attr:`WriteFrom.row_keys` of an object written in *func* of *file*, off its ways uncut (*sources*, *stops*):
    the columns every way but a constant ``None`` -- no object, nothing written -- is tied by (:func:`_way_ties`) to
    one expression at one call, the same way (whole, or an element of it).  None where a way stops.  *nodes*, where
    given, gets each tie's value and call as the source spells them, by column."""
    if stops:
        return []
    found: Optional[dict[str, tuple[str, bool, str, set[str], _Handed]]] = None
    for way in sources:
        if way.kind == KEY_CONSTANT and way.name == "None":
            continue
        ties = _way_ties(way, file, func, terms, handing, calls)
        if found is None:
            found = {
                column: (handed.expression, handed.element, at, {site}, handed) for column, (handed, at, site) in ties.items()
            }
        else:
            found = {
                column: (handed.expression, handed.element, at, found[column][3] | {site}, found[column][4])
                for column, (handed, at, site) in ties.items()
                if column in found and found[column][:3] == (handed.expression, handed.element, at)
            }
        if not found:
            return []
    if nodes is not None:
        for column, (_expression, _element, _at, _sites, handed) in (found or {}).items():
            nodes[column] = (handed.value, handed.call)
    return [
        RowKeyTie(column=column, expression=expression, element=element, at=at, sites=sorted(sites))
        for column, (expression, element, at, sites, _handed) in sorted((found or {}).items())
    ]


def _way_ties(
    way: HeldSource,
    file: str,
    func: ast.AST,
    terms: dict[tuple[str, int], dict[str, tuple[str, str]]],
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
) -> dict[str, tuple["_Handed", str, str]]:
    """``{column: (handed, call, site)}`` for one way (:class:`RowKeyTie`): an object built in a callee, filled
    by one row change from the rows of a statement read there, nothing after the fill changing the column's
    attribute or the object unread, the term's parameter handed out along the way's route to the expression the
    call in *func* hands (:func:`_handed_out`)."""
    if way.kind != KEY_OBJECT or way.steps or way.through or not way.route:
        return {}
    rows = [index for index, change in enumerate(way.changes) if change.kind == CHANGE_ROW]
    if len(rows) != 1:
        return {}
    change = way.changes[rows[0]]
    if change.via or change.value_stops or len(change.value) != 1:
        return {}
    (filled,) = change.value
    if (
        filled.kind != KEY_ROWS
        or filled.route
        or filled.through
        or filled.site_line is None
        or len(filled.steps) > 1
        or not all(_ELEMENT_STEP.match(step) for step in filled.steps)
    ):
        return {}
    after = way.changes[rows[0] + 1 :]
    found: dict[str, tuple[_Handed, str, str]] = {}
    for column, (parameter, item) in terms.get((filled.site_owner, filled.site_line), {}).items():
        cls, _, attribute = column.rpartition(".")
        if cls != way.name or any(one.key in ("*", f".{attribute}") for one in after):
            continue
        handed = _handed_out(way.route, filled.site_owner, parameter, handing, calls, file, func, item)
        if handed is not None:
            found[column] = (handed, way.route[-1], filled.name)
    return found


def _tied_keys(
    key_froms: list[KeyFrom],
    writes: list[WriteFrom],
    tie_nodes: dict[int, tuple[str, ast.AST, dict[str, tuple[ast.expr, ast.Call]]]],
    reader: _Reader,
) -> None:
    """:attr:`KeyFrom.tied_at` and its *attr* and *sources*: for each record of an object no write here persists
    whose key the function gives no value (no *term*, *attr* nor *sources*), the one tie every write of the object
    in the function has (:attr:`WriteFrom.row_keys`) -- its value's ways read at its call, then on through the
    records (:func:`_tie_ends`).  Left as it is where the writes' ties differ or a way does not end at a source a
    reader takes."""
    by_object: dict[tuple[str, str], list[WriteFrom]] = {}
    for write in writes:
        if write.role == WRITE_OBJECT:
            by_object.setdefault((write.owner, write.expression), []).append(write)
    for record in key_froms:
        if record.reads or record.term or record.attr or record.sources or not record.object:
            continue
        mine = [
            write
            for write in by_object.get((record.owner, record.object), ())
            if write.line in record.writes.get(write.subject, ())
        ]
        if not mine or any(not write.row_keys or id(write) not in tie_nodes for write in mine):
            continue
        common = set.intersection(*({(one.column, one.element, one.at) for one in write.row_keys} for write in mine))
        if len(common) != 1:
            continue
        ((column, element, at),) = common
        file, func, nodes = tie_nodes[id(mine[0])]
        value, call = nodes[column]
        ways, stops = _said(reader._safely(value, call, file, func))
        if stops:
            continue
        reader.queue(ways, ("[*]",) if element else ())
        reader.settle()
        ends = _tie_ends(reader, ways, ("[*]",) if element else (), (), frozenset())
        if ends is None:
            continue
        record.attr = column
        record.tied_at = at
        record.sources = []
        for made, fields in ends:
            if made not in record.sources:
                record.sources.append(made)
            record.tied_through += [name for name in fields if name not in record.tied_through]


def _put_ties(
    records: list,
    trees: dict[str, ast.AST],
    terms: dict[tuple[str, int], dict[str, tuple[str, str]]],
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
    reader: "_Reader",
) -> None:
    """:attr:`HeldSource.row_keys` of each way a change on a record's way puts into a container, where it ends at an
    object a call fills from one statement's rows: the tie :func:`_row_keys` reads in the function the change is in,
    and the tie's value read on as :func:`_tied_keys` reads a KeyFrom's (:func:`_tie_ends`) -- its *sources* where
    every way ends where a reader takes it.  One put read once: the records' ways repeat it (2234 object puts on
    pin s, 158 apart), each copy given its own copy of the ties."""
    done: dict[tuple, list[RowKeyTie]] = {}
    # The function holding a change's line, looked up only for a change putting an object, once per line: the records'
    # ways hold tens of thousands of changes, most putting no object, and each lookup walks the module's tree.
    holding: dict[str, Optional[ast.AST]] = {}
    for record in records:
        for source in record.sources:
            for change in source.changes:
                if not any(put.kind == KEY_OBJECT and not put.row_keys for put in change.value):
                    continue
                file, _, line = change.at.rpartition(":")
                if change.at not in holding:
                    tree = trees.get(file)
                    holding[change.at] = (
                        _innermost_function(tree, int(line)) if tree is not None and line.isdigit() else None
                    )
                func = holding[change.at]
                if func is None:
                    continue
                for put in change.value:
                    if put.kind != KEY_OBJECT or put.row_keys:
                        continue
                    key = (
                        change.at,
                        put.name,
                        put.line,
                        tuple(put.steps),
                        tuple(put.route),
                        tuple(put.at),
                        len(put.through),
                        tuple((one.kind, one.at) for one in put.changes),
                    )
                    if key in done:
                        put.row_keys = [tie.model_copy(deep=True) for tie in done[key]]
                        continue
                    nodes: dict[str, tuple[ast.expr, ast.Call]] = {}
                    ties = _row_keys([put], [], file, func, terms, handing, calls, nodes)
                    for tie in ties:
                        value, call = nodes[tie.column]
                        ways, stops = _said(reader._safely(value, call, file, func))
                        if stops:
                            continue
                        rest: tuple[str, ...] = ("[*]",) if tie.element else ()
                        reader.queue(ways, rest)
                        reader.settle()
                        ends = _tie_ends(reader, ways, rest, (), frozenset())
                        if ends is None:
                            continue
                        for made, fields in ends:
                            if made not in tie.sources:
                                tie.sources.append(made)
                            tie.through += [name for name in fields if name not in tie.through]
                    done[key] = ties
                    put.row_keys = [tie.model_copy(deep=True) for tie in ties]


#: The kinds a :class:`KeyFrom`'s source may end at, a reader taking it from there.
_TIE_ENDS = (KEY_ROWS, KEY_PARAMETER, KEY_SELF_FIELD, KEY_CONSTANT, KEY_SEQUENCE)


def _tie_ends(
    reader: "_Reader", sources: list[HeldSource], rest: tuple[str, ...], fields: tuple[str, ...], seen: frozenset
) -> Optional[list[tuple[KeySource, tuple[str, ...]]]]:
    """The sources of a tie's value (:func:`_tied_keys`), its ways *sources* read on through the records: a field of
    ``self`` or of an object with one binding and no change from its methods (:class:`FieldFrom`) to that binding's
    ways, a parameter of a field's binding to its callers' (:class:`ParameterFrom`), and the element *rest* asks of
    a container made empty to what its changes put (:func:`held_elements`), one left empty holding none.  ``None``
    where a way ends where no reader takes it, or with an element still asked."""
    found: list[tuple[KeySource, tuple[str, ...]]] = []
    for source in sources:
        if source.kind == KEY_PARAMETER and fields and not source.through:
            key = (source.site_owner, source.site_line or 0, source.name)
            parameter = reader.parameters.get(key)
            if parameter is not None and parameter.sources and not parameter.stops and key not in seen:
                onward = _tie_ends(reader, parameter.sources, tuple(source.steps) + rest, fields, seen | {key})
                if onward is None:
                    return None
                found.extend(onward)
                continue
        path = end_path(source) if source.site_owner else None
        step = FIELD_STEP.match((path + rest)[0]) if path is not None and path + rest else None
        if step is not None and path is not None:
            field_key = ("field", source.site_owner, step.group(1))
            field = reader.fields.get((source.site_owner, step.group(1)))
            if (
                field is not None
                and not field.stops
                and not field.changes
                and len(field.bindings) == 1
                and not field.bindings[0].stops
                and field_key not in seen
            ):
                named = (*fields, f"{source.site_owner}.{step.group(1)}")
                onward = _tie_ends(reader, field.bindings[0].sources, (path + rest)[1:], named, seen | {field_key})
                if onward is None:
                    return None
                found.extend(onward)
                continue
        if rest:
            if source.made_empty and not source.changes:
                # A container left empty: none of its elements is the key (``return False, []`` on an error).
                continue
            values, stays = held_elements(source, rest[0])
            if not values or stays:
                return None
            onward = _tie_ends(reader, values, rest[1:], fields, seen)
            if onward is None:
                return None
            found.extend(onward)
            continue
        if source.kind not in _TIE_ENDS or source.through or source.steps:
            return None
        made = KeySource(**{name: getattr(source, name) for name in KeySource.model_fields})
        made.via = list(source.route)
        if made.kind == KEY_ROWS and not made.paths:
            made.paths = ["()"]
        found.append((made, fields))
    return found


class _Handed(NamedTuple):
    """What the call in the arm's function hands for a read's term (:func:`_handed_out`): *value* as written
    (*expression*), the call, and whether the term is filled by one element of it (:attr:`RowKeyTie.element`)."""

    expression: str
    element: bool
    value: ast.expr
    call: ast.Call


def _handed_out(
    route: list[str],
    owner: str,
    parameter: str,
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
    file: str,
    func: ast.AST,
    item: str = "",
) -> Optional[_Handed]:
    """:func:`_handed_or_why`'s value, ``None`` where it says why there is none."""
    handed = _handed_or_why(route, owner, parameter, handing, calls, file, func, item)
    return handed if isinstance(handed, _Handed) else None


class _Stuck(NamedTuple):
    """Where a route's call hands no parameter of its caller alone (:func:`_walk_hops`): the call (*hop*), the
    function and the parameter it fills, and the steps from that parameter's value to the term."""

    hop: str
    owner: str
    parameter: str
    steps: list[str]


def _walk_hops(
    route: list[str],
    owner: str,
    parameter: str,
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    item: str = "",
) -> tuple[str, str, list[str]] | _Stuck:
    """Out along *route* but its last call, from *owner*'s *parameter*: each call hands the parameter on as one
    source of its ParameterFrom with that call alone as route -- a parameter of the caller, or an element of one
    (``[*]``).  The parameter the last call fills, with the steps from its value to the term (*item*'s key first);
    or where a call does not, that call (:class:`_Stuck`)."""
    steps: list[str] = [f"['{item}']"] if item else []
    for hop in route[:-1]:
        record = handing.get((owner, parameter))
        if record is None or any(hop in stop.at for stop in record.stops):
            return _Stuck(hop, owner, parameter, steps)
        at = [source for source in record.sources if source.route == [hop]]
        if len(at) != 1:
            return _Stuck(hop, owner, parameter, steps)
        (source,) = at
        if (
            source.kind != KEY_PARAMETER
            or source.through
            or source.paths
            or not all(_ELEMENT_STEP.match(step) for step in source.steps)
        ):
            return _Stuck(hop, owner, parameter, steps)
        steps = list(source.steps) + steps
        owner, parameter = source.site_owner, source.name
    return owner, parameter, steps


def _argument_at(
    at: str, owner: str, parameter: str, calls: Calls, file: str, func: ast.AST
) -> tuple[ast.expr, ast.Call] | str:
    """What the call at *at* (in *func* of *file*) hands *owner*'s *parameter* (:func:`calls.bind`), with the call;
    or why there is none: the call is not in *func* (:data:`ROUTE_KEY_CALL_UNREAD`), or hands no one value for it
    (:data:`ROUTE_KEY_NOT_HANDED`)."""
    where, _, line = at.rpartition(":")
    if where != file or not line.isdigit():
        return ROUTE_KEY_CALL_UNREAD
    handed: list[tuple[ast.expr, ast.Call]] = []
    for node in own_nodes(func):
        if not isinstance(node, ast.Call) or node.lineno != int(line):
            continue
        placed = calls.callees(file, func, node)
        for target in placed.targets:
            if owner_of(target.file, target.func) == owner:
                given = bind(node, target, placed.on_class).get(parameter)
                if given is None:
                    return ROUTE_KEY_NOT_HANDED
                handed.append((given, node))
    if len(handed) != 1:
        return ROUTE_KEY_NOT_HANDED
    return handed[0]


def _handed_or_why(
    route: list[str],
    owner: str,
    parameter: str,
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
    file: str,
    func: ast.AST,
    item: str = "",
) -> _Handed | str:
    """What the last call of *route* (in *func* of *file*) hands for *owner*'s *parameter*, as written: each call
    before it hands the parameter on as one source of its ParameterFrom with that call alone as route -- a
    parameter of the caller, or an element of one (``[*]``) --, and the last call's argument (:func:`calls.bind`)
    gives it, through a one-element list or tuple display for each element step; or, where the last step is ``[*]``
    and the argument there is no such display, the argument whole with *element*: the term is filled by one of its
    elements (``FinisherThr.run`` hands ``peekJobs`` its ``ids`` at 658, ``peekJobs`` hands ``peekJob`` each one).
    A term filled by *item* of the parameter (:func:`_read_terms`) takes that key's value of a dict display there:
    ``Closer.run``'s ``queryDatasetWithMap({"name": destination_data_block})``.  Where any of it is not so, why
    (one of :data:`ROUTE_KEY_UNREAD`)."""
    walked = _walk_hops(route, owner, parameter, handing, item)
    if isinstance(walked, _Stuck):
        return ROUTE_KEY_NO_HOP
    owner, parameter, steps = walked
    argument = _argument_at(route[-1], owner, parameter, calls, file, func)
    if isinstance(argument, str):
        return argument
    value, call = argument
    for index, step in enumerate(steps):
        key = _ITEM_STEP.match(step)
        if key is not None:
            valued = (
                [
                    one
                    for name, one in zip(value.keys, value.values, strict=True)
                    if isinstance(name, ast.Constant) and name.value == key.group(1)
                ]
                if isinstance(value, ast.Dict) and None not in value.keys
                else []
            )
            if len(valued) != 1:
                return ROUTE_KEY_NO_ITEM
            value = valued[0]
        elif isinstance(value, (ast.List, ast.Tuple)) and len(value.elts) == 1 and not isinstance(value.elts[0], ast.Starred):
            value = value.elts[0]
        elif step == "[*]" and index == len(steps) - 1:
            return _Handed(ast.unparse(value), True, value, call)
        else:
            return ROUTE_KEY_NO_ELEMENT
    return _Handed(ast.unparse(value), False, value, call)


def _route_keys(
    read_sites: list[ReadSiteNode],
    terms: dict[tuple[str, int], dict[str, tuple[str, str]]],
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
    trees: dict[str, ast.AST],
    reader: _Reader,
) -> None:
    """:attr:`CallReading.keys`: on each route of calls running a read statement whose terms a parameter of its
    function fills (:func:`_read_terms`), what the route's last call hands for each (:func:`_handed_or_why`) --
    ``queryDatasetWithMap``'s ``name=:name`` on the route ending at closer.py:185 is ``destination_data_block``.
    And the ways of the value that fills it, as a ParameterFrom's sources are read, at the call holding it
    (:attr:`RouteKey.at`) with the steps from it to the term: the last call's expression read in its function --
    ``destination_data_block``, the target of a loop over ``self.destination_data_blocks`` --, or its argument whole
    where no display there gives the item or element (``criteria`` with ``['name']``); where a call of the route
    hands no parameter of its caller alone, what that call hands, read in its function
    (``_get_datasets_with_unprocessed_inputs``' route through TaskCommando 3434, which hands its own
    ``jediTaskID``).  The parameters and fields they end at are read on (:meth:`_Reader.queue`).  A route the statement
    never runs on (:attr:`CallReading.not_run`) has none: no run on it prints a value to match them against."""
    for site in read_sites:
        owner, _, line = site.name.rpartition("@")
        columns = terms.get((site.owner, int(line))) if line.isdigit() else None
        if not columns:
            continue
        for reading in site.call_readings:
            if not reading.chain or reading.not_run:
                continue
            where, _, at = reading.chain[-1].rpartition(":")
            tree = trees.get(where)
            func = _innermost_function(tree, int(at)) if tree is not None and at.isdigit() else None
            keys: list[RouteKey] = []
            for column, (parameter, item) in sorted(columns.items()):
                handed = (
                    _handed_or_why(reading.chain, site.owner, parameter, handing, calls, where, func, item)
                    if func is not None
                    else ROUTE_KEY_CALL_UNREAD
                )
                if isinstance(handed, _Handed) and func is not None:
                    sources, stops = reader.said(
                        reader._safely(handed.value, handed.value, where, func), column, f"{where}:{at}"
                    )
                    key = RouteKey(
                        column=column,
                        expression=handed.expression,
                        element=handed.element,
                        at=reading.chain[-1],
                        steps=["[*]"] if handed.element else [],
                        sources=sources,
                        stops=stops,
                    )
                else:
                    key = RouteKey(column=column, unread=str(handed))
                    walked = _walk_hops(reading.chain, site.owner, parameter, handing, item)
                    held: Optional[tuple[str, str, str, list[str]]] = None
                    if isinstance(walked, _Stuck):
                        held = (walked.hop, walked.owner, walked.parameter, walked.steps)
                    elif handed in (ROUTE_KEY_NO_ITEM, ROUTE_KEY_NO_ELEMENT):
                        held = (reading.chain[-1], *walked)
                    if held is not None:
                        at_call, callee, filled, steps = held
                        at_file, _, at_line = at_call.rpartition(":")
                        at_tree = trees.get(at_file)
                        at_func = (
                            _innermost_function(at_tree, int(at_line))
                            if at_tree is not None and at_line.isdigit()
                            else None
                        )
                        argument = (
                            _argument_at(at_call, callee, filled, calls, at_file, at_func)
                            if at_func is not None
                            else ROUTE_KEY_CALL_UNREAD
                        )
                        if not isinstance(argument, str) and at_func is not None:
                            key.at, key.steps = at_call, steps
                            key.sources, key.stops = reader.said(
                                reader._safely(argument[0], argument[0], at_file, at_func), column, at_call
                            )
                reader.queue(key.sources)
                keys.append(key)
            reading.keys = keys


def _innermost_function(tree: ast.AST, line: int) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The innermost function of *tree* whose lines hold *line*."""
    found: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    for node in walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.lineno <= line <= (node.end_lineno or node.lineno)
            and (found is None or node.lineno >= found.lineno)
        ):
            found = node
    return found


def _calls_the_corpus(value: ast.expr, file: str, func: ast.AST, calls: Calls) -> bool:
    """Whether a runtime arm's *value* holds a call the corpus places: what the arm writes is then read as a
    passthrough's value is, through the callee's returns -- ``RefinerUtils.get_initial_global_share(...)`` gives the
    task params' ``"gshare"`` at one return and ``get_share_for_task``'s share name at the other."""
    return any(isinstance(node, ast.Call) and calls.callees(file, func, node).targets for node in walk(value))


def _inputs(
    value: ast.expr, file: str, func: ast.AST, calls: Calls
) -> list[tuple[ast.expr, tuple["_Through", ...]]]:
    """What a runtime arm's *value* reads, each with the calls and operators between it and the value, innermost
    first: a name, or a chain of attributes and items on one, whole -- ``job.prodUserID``, not ``job`` again --, the
    names in an item's key too; not a call's callee, nor the receiver of a call the corpus places (``CoreUtils`` in
    ``CoreUtils.clean_user_id(...)``, ``self.taskBuffer`` in ``self.taskBuffer.getX(...)``: the callee reads its
    own), nor a name the expression binds itself (a comprehension's, a lambda's).  A receiver of a call outside the
    corpus is read (``dn`` in ``dn.strip()``), as is a name of the module."""
    place = f"{file}:{getattr(value, 'lineno', '')}"
    bound = {
        node.id
        for node in walk(value)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    } | {arg.arg for node in walk(value) if isinstance(node, ast.Lambda) for arg in node.args.args}
    found: list[tuple[ast.expr, tuple[_Through, ...]]] = []

    def root(node: ast.expr) -> Optional[ast.Name]:
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        return node if isinstance(node, ast.Name) else None

    def visit(node: ast.AST, enclosing: tuple[_Through, ...]) -> None:
        if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)) and isinstance(getattr(node, "ctx", None), ast.Load):
            name = root(node)  # type: ignore[arg-type]
            if name is not None:
                if name.id not in bound:
                    found.append((node, enclosing))  # type: ignore[arg-type]
                for part in walk(node):
                    if isinstance(part, ast.Subscript):
                        visit(part.slice, enclosing)
                return
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, ast.Call):
            made = _Through(ast.unparse(node.func), f"{file}:{node.lineno}", THROUGH_COMPUTED)
            inner = (made, *enclosing)
            if isinstance(node.func, ast.Attribute) and not calls.callees(file, func, node).targets:
                visit(node.func.value, inner)
            for argument in (*node.args, *(keyword.value for keyword in node.keywords)):
                visit(argument.value if isinstance(argument, ast.Starred) else argument, inner)
            return
        if isinstance(node, ast.BinOp):
            inner = (_operation(node.op, node.left, place), *enclosing)
            visit(node.left, inner)
            visit(node.right, inner)
            return
        if isinstance(node, ast.JoinedStr):
            inner = (_Through(_FORMATTED, place, THROUGH_TEXT), *enclosing)
            for child in ast.iter_child_nodes(node):
                visit(child, inner)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, enclosing)

    visit(value, ())
    return found


def _methods(trees: dict[str, ast.AST]) -> dict[str, set[str]]:
    """The names of the methods each class of the corpus defines, by the class's name."""
    found: dict[str, set[str]] = {}
    for tree in trees.values():
        for node in walk(tree):
            if isinstance(node, ast.ClassDef):
                found.setdefault(node.name, set()).update(
                    one.name for one in node.body if isinstance(one, _FUNCTIONS)
                )
    return found


def value_reader(
    junctions: Iterable[JunctionNode],
    read_sites: Iterable[ReadSiteNode],
    trees: dict[str, ast.AST],
    calls: Optional[Calls],
    record,
) -> Optional[_Reader]:
    """The reader :func:`guard_froms` reads the values with, made once so another reader of values asks the same
    one (:meth:`_Reader.binding_rows`); none without *calls* or *record*."""
    if calls is None or record is None:
        return None
    return _Reader(calls, record, read_sites, {junction.owner for junction in junctions}, trees)


def guard_froms(
    junctions: Iterable[JunctionNode],
    read_sites: Iterable[ReadSiteNode],
    trees: dict[str, ast.AST],
    calls: Optional[Calls],
    record,
    writes: Iterable[SetFrom] = (),
    entered: Iterable[EnteredFrom] = (),
    fields: Iterable[tuple[str, str]] = (),
    reader: Optional[_Reader] = None,
    parameters: Iterable[tuple[str, ast.AST, str]] = (),
    key_froms: Iterable[KeyFrom] = (),
) -> tuple[list[GuardFrom], list[ParameterFrom], list[SetFrom], list[WriteFrom], list[FieldFrom]]:
    """A :class:`GuardFrom` for each test on the way to each junction's arm, and to each site of *entered* (its
    :attr:`GuardFrom.calls`), and each name it reads (:func:`_names`); each of *writes*
    (:func:`sqlwrite.extract`'s) whose column a guard's way ends at -- through the ParameterFroms -- or a read site's
    statement returns (:func:`_selected_columns`), its ways read as the guards', and on a guard's way ending where one
    of its column's does, what may change the object between
    (:func:`_after_reads`); a :class:`WriteFrom` for the object each arm writes and the value each passthrough arm
    hands on (:func:`_written`), read as the guards' names are; a :class:`ParameterFrom` for each parameter a
    way of any ends at, and those reach; and a :class:`FieldFrom` for each field of a ``self`` or an object a way of
    any ends at -- its first step past the end, then the next ones past the FieldFroms' and ParameterFroms' ends --
    each field a test reads off ``self`` itself, and each of *fields*, ``(file::Class, field)``: the fields of
    ``self`` the definitions the arms' conditions call read (:func:`runnable.condition_fields`); and a
    ParameterFrom for each of *parameters*, ``(file, function, parameter)``: where a :class:`KeyFrom`'s source ends
    (:func:`sqlwrite.parameter_ends`), the per-call values of a statement's term.  Each WriteFrom of an object says
    the value its function handed to pick the rows filling it (:attr:`WriteFrom.row_keys`, :func:`_row_keys`), off
    its ways before they are cut, the read statements' terms (*key_froms*) and the ParameterFroms.  Nothing without
    *calls* or *record*: the reading places calls and reads fetches by them.  *reader*: :func:`value_reader`'s,
    made here where none."""
    if calls is None or record is None:
        return [], [], [], [], []
    junctions = list(junctions)
    read_sites = list(read_sites)
    if reader is None:
        reader = _Reader(
            calls, record, read_sites, {junction.owner for junction in junctions}, trees
        )
    found: dict[tuple[str, int, int, str], GuardFrom] = {}
    written: dict[tuple[str, int, str, str, str], WriteFrom] = {}
    read_once: dict[int, tuple[list[HeldSource], list[KeyStop]]] = {}
    #: The ways of each object written, before :func:`_object_ways` cuts their changes, with where it is written.
    uncut: dict[int, tuple[list[HeldSource], list[KeyStop]]] = {}
    objects_at: dict[tuple[str, int, str, str, str], tuple[int, str, ast.AST]] = {}
    methods = _methods(trees)
    uses: list[tuple[frozenset[str], frozenset[str]]] = []

    def constants_read(test: ast.expr, file: str, func: ast.AST) -> dict:
        """The class constants *test* reads (:func:`_class_constants`); the corpus's uses of attributes read once."""
        if not uses:
            uses.append(_attribute_uses(trees))
        return _class_constants(test, file, func, calls, uses[0])

    def guards_on(owner: str, file: str, func: ast.AST, stmt: ast.stmt) -> list[GuardFrom]:
        """The GuardFrom of each test on the way to *stmt* in *func* and name it reads, each read once: a parameter's,
        a local's, an object's on ``self``, and a class constant read off the class's name."""
        guards: list[GuardFrom] = []
        for test in pathcond.tests_on(stmt, func):
            guards += [guard_of(owner, file, func, test, test, read, node) for read, node in _names(test, func).items()]
            guards += [
                guard_of(owner, file, func, test, test, read, node, constant)
                for read, (node, constant) in constants_read(test, file, func).items()
            ]
        return guards

    def guard_of(
        owner: str,
        file: str,
        func: ast.AST,
        test: ast.expr,
        reads: ast.expr,
        read: str,
        node: ast.expr,
        constant: Optional[tuple[str, ast.ClassDef, ast.expr]] = None,
    ) -> GuardFrom:
        """The GuardFrom of *test* and the name *read* (*node*) the part *reads* of it reads, read once; of a class
        constant, *constant* (:func:`_class_constant`) its literal's ways (:func:`_constant_ways`)."""
        key = (owner, test.lineno, test.col_offset, read)
        guard = found.get(key)
        if guard is None:
            ways = (
                reader._safely(node, node, file, func)
                if constant is None
                else _constant_ways(reader, func, *constant)
            )
            sources, stops = reader.said(ways, read, f"{file}:{node.lineno}")
            reader.queue(sources)
            if read == "self":
                for field in _self_values(reads):
                    reader.ask_field(reader.class_owner(file, func), field)
            guard = found[key] = GuardFrom(
                owner=owner,
                test_line=test.lineno,
                test=ast.unparse(test),
                name=read,
                sources=sources,
                stops=stops,
                chains=_chains_read(reads, read),
                items=_items_read(reads, read),
            )
        return guard

    def guards_at_selection(select: tuple[str, str]) -> None:
        """A GuardFrom at a selection by a computed key for each name its key reads: the selection is a test of the
        key (:class:`HeldKeyed`), and its line among the GuardFrom's *calls*, the place it guards."""
        file, func, node, key = reader.selections[select]
        for read, name in _names(key, func).items():
            guard = guard_of(owner_of(file, func), file, func, node, key, read, name)
            if node.lineno not in guard.calls:
                guard.calls.append(node.lineno)

    for junction in junctions:
        file, _, name = junction.owner.partition("::")
        tree = trees.get(file)
        for branch in junction.branches:
            line = branch.line
            func = (
                _function_at(tree, name, line)
                if tree is not None and line is not None
                else None
            )
            stmt = (
                _statement_at(func, line)
                if func is not None and line is not None
                else None
            )
            if func is None or stmt is None or line is None:
                continue
            passes = branch.outcome.startswith("passthrough(")
            computed = branch.outcome.startswith("runtime(")
            for target_object, target_value in _written(stmt, junction.subject, calls, file, func, methods):
                if computed and target_value is not None:
                    for found_input, enclosing in _inputs(target_value, file, func, calls):
                        input_key = (junction.owner, line, junction.subject, WRITE_INPUT, ast.unparse(found_input))
                        if input_key in written:
                            continue
                        read_ways = reader._safely(found_input, found_input, file, func)
                        for made in enclosing:
                            read_ways = _through(read_ways, made)
                        input_ways = _object_ways(
                            reader.said(read_ways, input_key[4], f"{file}:{line}"), WRITE_VALUE
                        )
                        reader.queue(input_ways[0])
                        written[input_key] = WriteFrom(
                            owner=junction.owner,
                            line=line,
                            subject=junction.subject,
                            role=WRITE_INPUT,
                            expression=input_key[4],
                            sources=input_ways[0],
                            stops=input_ways[1],
                        )
                handed_on = passes or (
                    computed and target_value is not None and _calls_the_corpus(target_value, file, func, calls)
                )
                for role, part in ((WRITE_OBJECT, target_object), (WRITE_VALUE, target_value if handed_on else None)):
                    if part is None:
                        continue
                    expression = ast.unparse(part)
                    write_key = (junction.owner, line, junction.subject, role, expression)
                    if write_key in written:
                        continue
                    part_ways = read_once.get(id(part))
                    if part_ways is None:
                        said = reader.said(reader._safely(part, part, file, func), ast.unparse(part), f"{file}:{part.lineno}")
                        part_ways = read_once[id(part)] = _object_ways(said, role)
                        uncut[id(part)] = said
                        reader.queue(part_ways[0])
                    if role == WRITE_OBJECT:
                        objects_at[write_key] = (id(part), file, func)
                    written[write_key] = WriteFrom(
                        owner=junction.owner,
                        line=line,
                        subject=junction.subject,
                        role=role,
                        expression=expression,
                        sources=part_ways[0],
                        stops=part_ways[1],
                    )
            for guard in guards_on(junction.owner, file, func, stmt):
                if line not in guard.arms:
                    guard.arms.append(line)
    for way in entered:
        for site in way.sites:
            if site.unread:
                continue
            file, _, name = site.owner.partition("::")
            tree = trees.get(file)
            func = next(
                (
                    node
                    for node in (walk(tree) if tree is not None else ())
                    if isinstance(node, _FUNCTIONS) and spells(node, name) and node.lineno == site.owner_line
                ),
                None,
            )
            stmt = _statement_holding(func, site.line) if func is not None else None
            if func is None or stmt is None:
                continue
            for guard in guards_on(site.owner, file, func, stmt):
                if site.line not in guard.calls:
                    guard.calls.append(site.line)
    for owner, field in fields:
        reader.ask_field(owner, field)
    for file, func, name in parameters:
        reader.ask_parameter(file, func, name)
    # The tests on the way to each place a way's object may be changed, as to an entered site's call: which change
    # a run made is read off them (``if is_fatal: self.result.set_fatal()``); and to each place a way ends at, the
    # source's own statement: which binding a run made is (``if (timeNow - modTime) > ...: ignoreTmpError = False``);
    # so is it at each call the way went through, of the corpus or not, an operator, and each binding it came from
    # that was one of several (``itemList = ... + ...`` under ``else``), the end past them (_end_sites); and at each
    # selection by a computed key a way went through, the names its key reads (_selections).
    # Their ways' too, until no place is new.
    guarded: set[str] = set()
    selected: set[tuple[str, str]] = set()
    held: dict[str, list[ast.AST]] = {}
    while True:
        reader.settle()
        fresh = sorted((_change_sites(found.values(), reader) | _end_sites(found.values(), reader)) - guarded)
        picks = sorted(_selections(found.values(), reader) - selected)
        if not fresh and not picks:
            break
        guarded.update(fresh)
        selected.update(picks)
        for pick in picks:
            guards_at_selection(pick)
        for at in fresh:
            file, _, number = at.rpartition(":")
            tree = trees.get(file)
            if tree is None or not number.isdigit():
                continue
            if file not in held:
                held[file] = [node for node in walk(tree) if isinstance(node, _FUNCTIONS)]
            line = int(number)
            func = _function_holding(held[file], line)
            stmt = _statement_holding(func, line) if func is not None else None
            if func is None or stmt is None:
                continue
            for guard in guards_on(owner_of(file, func), file, func, stmt):
                if line not in guard.calls:
                    guard.calls.append(line)
    ended = _ended_columns(found.values(), reader.parameters)
    columns, tables = _selected_columns(read_sites, trees)
    sets = [
        one
        for one in writes
        if one.column in ended or one.column in columns or one.column.partition(".")[0] in tables
    ]
    for one in sets:
        ways: list[_Way] = []
        for file, func, read in one._reads:
            here = f"{file}:{one.statement}"
            try:
                binds = read()
            except Exception as error:  # noqa: BLE001 -- as _safely
                ways.append(
                    _stop(
                        "failed",
                        one.text,
                        what=f"{type(error).__name__}: {error}",
                        at=here,
                    )
                )
                continue
            if not binds and sqltext.bind_keys(one.text):
                ways.append(_stop("no_bind", one.text, at=here))
            for filled in binds:
                ways += reader._safely(filled.value, filled.site, file, func)
        one.sources, one.stops = reader.said(ways, one.column, f"{one.owner}:{one.statement}")
        reader.queue(one.sources)
    reader.settle()
    _after_reads(reader, found.values(), sets)
    reader.settle()
    key_froms = list(key_froms)
    terms = _read_terms(key_froms)
    handing = _parameters_by_owner(reader.parameters.values())
    tie_nodes: dict[int, tuple[str, ast.AST, dict[str, tuple[ast.expr, ast.Call]]]] = {}
    for write_key, (part_id, file, func) in objects_at.items():
        nodes: dict[str, tuple[ast.expr, ast.Call]] = {}
        written[write_key].row_keys = _row_keys(*uncut[part_id], file, func, terms, handing, calls, nodes)
        if nodes:
            tie_nodes[id(written[write_key])] = (file, func, nodes)
    _tied_keys(key_froms, list(written.values()), tie_nodes, reader)
    _route_keys(read_sites, terms, handing, calls, trees, reader)
    reader.settle()
    # And of each field's binding, off its ways (a binding's keep their changes): the object a method stores in it.
    _field_row_keys(reader.fields.values(), trees, terms, handing, calls)
    # And of each object a change puts into a container on a way: the row it was picked by, read in the change's
    # function -- the jobs ``ActivatorThr.run`` appends and hands ``activateJobs``.
    _put_ties([*found.values(), *list(reader.parameters.values())], trees, terms, handing, calls, reader)
    for guard in found.values():
        guard.arms.sort()
        guard.calls.sort()
    # And of each guard's name, the prints holding its value at the test under a container's key.
    _kept_printed(found.values(), trees, reader)
    # And of each constant a guard's way ends at, the tests its assignment runs under: which way of each it needs --
    # and so of a ParameterFrom's and a FieldFrom's, where a guard's way goes on past its end (E1, F1'); of each place
    # a way's value was chosen, too, and of a SetFrom's; with the exits a run from each can take before the value is
    # read on (P202 / P203).
    _at_conditions(
        [
            *(
                (guard, [(source, (_read_line(guard.owner, guard.test_line),)) for source in guard.sources])
                for guard in found.values()
            ),
            *(
                (one, [(source, tuple(source.route[-1:])) for source in one.sources])
                for one in reader.parameters.values()
            ),
            *(
                (one, [(source, (binding.at,)) for binding in one.bindings for source in binding.sources])
                for one in reader.fields.values()
            ),
            *((one, [(source, (_read_line(one.owner, one.statement),)) for source in one.sources]) for one in sets),
        ],
        trees,
        calls,
    )
    _set_under(sets, trees)
    return (
        sorted(found.values(), key=lambda one: (one.owner, one.test_line, one.name)),
        sorted(
            reader.parameters.values(),
            key=lambda one: (one.owner, one.line, one.parameter),
        ),
        sorted(sets, key=lambda one: (one.owner, one.statement, one.column, one.text)),
        sorted(written.values(), key=lambda one: (one.owner, one.line, one.subject, one.role, one.expression)),
        sorted(reader.fields.values(), key=lambda one: (one.owner, one.field)),
    )


def _read_line(owner: str, line: int) -> str:
    """``file:line`` of a record's own read in its function *owner* (``file::name``)."""
    return f"{owner.split('::', 1)[0]}:{line}"


def _at_conditions(
    records: Iterable[tuple[Any, Sequence[tuple[HeldSource, Sequence[str]]]]],
    trees: dict[str, ast.AST],
    calls: Optional[Calls] = None,
) -> None:
    """Fill the *at_conditions* and *at_exits* of each record of *records* -- a :class:`GuardFrom`,
    :class:`ParameterFrom`, :class:`FieldFrom` or :class:`SetFrom`, each source with where its value is read on
    (``file:line``: a guard's test, a field's store, a write's statement, the call handing a parameter's value in --
    not a call of the way whose return the value is, where it comes up) --: for each place a constant of them is
    set, each place a put is made on a container made empty one ends at, and each place a way's value was chosen
    (:attr:`HeldSource.chosen`), the tests the statement holding it runs under (:func:`pathcond.arm_condition`),
    read once per place; and the exits a run from it can take before the value is read on (:func:`_way_exits`)."""
    read: dict[str, Optional[list[str]]] = {}
    lines: dict[str, dict[int, ast.stmt]] = {}
    exits: dict[tuple[str, tuple[str, ...], Optional[str]], list[WayExit]] = {}
    for record, held in records:
        for source, reads in held:
            if source.kind == KEY_CONSTANT:
                places = list(source.at)
            elif source.made_empty:
                # A membership or an item of a container a loop filled: where each put was made (BK-2).
                places = [change.at for change in source.changes if change.at]
            else:
                places = []
            places += [one for one in source.chosen if one not in places]
            on_way = tuple(reads)
            for at in places:
                conditions = _conditions_at(at, trees, read, lines)
                if conditions is None:
                    continue
                record.at_conditions[at] = conditions
                key = (at, on_way, source.name if source.kind == KEY_CONSTANT and at in source.at else None)
                if key not in exits:
                    exits[key] = _way_exits(at, on_way, key[2], trees, lines, calls)
                if exits[key]:
                    kept = record.at_exits.setdefault(at, [])
                    kept += [one for one in exits[key] if one not in kept]
                    kept.sort(key=lambda one: _by_line(one.at))


def _set_under(sets: Iterable[SetFrom], trees: dict[str, ast.AST]) -> None:
    """Each SetFrom's *under*: the tests its write's statement runs under (:func:`pathcond.arm_condition`)."""
    for one in sets:
        call = one._call
        if call is None:
            continue
        tree = trees.get(one.owner.split("::", 1)[0])
        if tree is not None and getattr(call, "parent", None) is None:
            pathcond.attach_parents(tree)
        statement = next((node for node in pathcond.ancestors(call) if isinstance(node, ast.stmt)), None)
        if statement is not None:
            one.under = list(pathcond.arm_condition(statement))


def _by_line(at: str) -> tuple[str, int]:
    file, _sep, line = at.rpartition(":")
    return file, int(line) if line.isdigit() else 0


def _place_statement(at: str, trees: dict[str, ast.AST], lines: dict[str, dict[int, ast.stmt]]) -> Optional[ast.stmt]:
    """The simple statement holding *at* (``file:line``) -- the line may be inside it, a dict literal's or an
    f-string's spread over several --, or the header of a loop, a test or a ``with`` holding it; ``None`` where none
    holds it (a parameter's default, on its ``def``'s line)."""
    file, _sep, line = at.rpartition(":")
    tree = trees.get(file)
    if tree is None or not line.isdigit():
        return None
    if file not in lines:
        held: dict[int, ast.stmt] = {}
        for one in walk(tree):
            if isinstance(one, ast.stmt) and not isinstance(one, _HOLDING_STATEMENTS):
                for number in range(one.lineno, (one.end_lineno or one.lineno) + 1):
                    held.setdefault(number, one)
        # Then a holding statement's header -- a loop's iterable, a test, a ``with``'s items -- where no simple
        # statement is: ``for tmpJobStatus in ["defined", ...]:``.  Not a def's or a class's.
        for one in walk(tree):
            if isinstance(one, _HOLDING_STATEMENTS) and not isinstance(one, _DEFINITIONS):
                body = getattr(one, "body", None) or [one]
                for number in range(one.lineno, max(one.lineno, body[0].lineno - 1) + 1):
                    held.setdefault(number, one)
        lines[file] = held
    statement = lines[file].get(int(line))
    if statement is not None and getattr(statement, "parent", None) is None:
        pathcond.attach_parents(tree)
    return statement


def _conditions_at(
    at: str, trees: dict[str, ast.AST], read: dict[str, Optional[list[str]]], lines: dict[str, dict[int, ast.stmt]]
) -> Optional[list[str]]:
    """The tests the statement holding *at* runs under (:func:`_place_statement`); ``None`` where none holds it."""
    if at not in read:
        statement = _place_statement(at, trees, lines)
        read[at] = list(pathcond.arm_condition(statement)) if statement is not None else None
    return read[at]


def _way_exits(
    at: str,
    on_way: Sequence[str],
    constant: Optional[str],
    trees: dict[str, ast.AST],
    lines: dict[str, dict[int, ast.stmt]],
    calls: Optional[Calls] = None,
) -> list[WayExit]:
    """The exits a run from the statement at *at* can take while the names it binds hold its value, before the value
    is read on (:class:`WayExit`): *on_way* (``file:line``) in its function is where the value is read on -- none
    there, and it leaves by a ``return``.  An exit is a ``return`` or a
    ``raise`` of the function, a ``continue`` / ``break`` of a loop holding the place and a read, that a run reaches
    from the place without passing a read or another binding of a name it binds, each test the function's flags
    decide -- and, where the place binds a name to *constant* (a literal's text), that name -- walked by its arm
    alone (:func:`pathcond.flag_reached`): a test on the way, not only one holding the exit.  A way ends at its first
    exit -- a ``continue`` does not walk on into the next turn's -- and the place is no exit of its own.  None for a place not in a function, or on a read itself (a value handed at
    once); a ``return`` reaches no other exit.  A ``raise`` a ``try`` of the function takes for sure
    (:func:`~bamboo.codemap.panda.exitkeeps.raise_taken`) is no exit: the way goes on through the handlers; one
    the map cannot tell is an exit with its *open_handlers*, and the way goes on through them too."""
    statement = _place_statement(at, trees, lines)
    if statement is None:
        return []
    func = pathcond.enclosing_function(statement)
    if func is None:
        return []
    file = at.rpartition(":")[0]
    reads: list[ast.stmt] = []
    for line in on_way:
        if line.rpartition(":")[0] != file:
            continue
        one = _place_statement(line, trees, lines)
        if one is not None and pathcond.enclosing_function(one) is func and all(one is not other for other in reads):
            reads.append(one)
    if any(one is statement for one in reads):
        return []
    names = _bound_names(statement)
    rebound = [
        binding.site
        for name in names
        for binding in pathcond.bindings(func, name)
        if not binding.nested and binding.site is not statement
    ]
    ruled = _literal_bound(statement, constant)
    exits: list[tuple[ast.stmt, str]] = []
    opened: dict[int, list[str]] = {}
    for one, kind in _exit_statements(func, statement, reads):
        if one is statement:
            continue
        if kind == EXIT_RAISE:
            taken, may = exitkeeps.raise_taken(file, one, calls)  # type: ignore[arg-type]
            if taken:
                continue
            if may:
                opened[id(one)] = [f"{file}:{handler.lineno}" for handler in may]
        exits.append((one, kind))
    # A way ends at its first exit: a ``continue`` does not walk on into the next turn's.  A raise a handler may take
    # is no stop: the way goes on through the handlers too.
    stops = [*reads, *rebound, *(one for one, _kind in exits if id(one) not in opened)]
    reached = pathcond.flag_reached(func, statement, stops, dict([ruled]) if ruled is not None else None)
    held = pathcond.arm_condition(statement)
    found: list[WayExit] = []
    for exit_statement, kind in exits:
        if id(exit_statement) not in reached:
            continue
        if any(exit_statement is one for one in reads):
            continue
        hands, position = False, None
        if isinstance(exit_statement, ast.Return) and not reads:
            hands, position = _handed(exit_statement, names)
        found.append(
            WayExit(
                at=f"{file}:{exit_statement.lineno}",
                kind=kind,
                hands=hands,
                position=position,
                tests=[one for one in pathcond.arm_condition(exit_statement) if one not in held],
                open_handlers=opened.get(id(exit_statement), []),
            )
        )
    return found


def _bound_names(statement: ast.stmt) -> list[str]:
    """The plain names *statement* binds; for a put into a container (``C[k] = v``, ``C.append(v)``), the
    container's name, whose binding again drops what was put."""
    targets: list[ast.expr]
    if isinstance(statement, (ast.For, ast.AsyncFor)):
        targets = [statement.target]
    elif isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = pathcond.targets_of(statement)
    elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
        called = statement.value.func
        targets = [called.value] if isinstance(called, ast.Attribute) else []
    else:
        targets = []
    names: list[str] = []
    for target in targets:
        bound = [name for name, _slot, _unpacked in pathcond.names_bound_by(target)]
        if not bound:
            root = target
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            bound = [root.id] if isinstance(root, ast.Name) else []
        names += [one for one in bound if one not in names]
    return names


def _literal_bound(statement: ast.stmt, constant: Optional[str]) -> Optional[tuple[str, object]]:
    """``(name, value)`` where *statement* binds one plain name to the literal *constant* spells; else ``None``."""
    if constant is None or not isinstance(statement, (ast.Assign, ast.AnnAssign)) or statement.value is None:
        return None
    targets = pathcond.targets_of(statement)
    if len(targets) != 1 or not isinstance(targets[0], ast.Name):
        return None
    try:
        value = ast.literal_eval(statement.value)
    except (ValueError, SyntaxError, TypeError):
        return None
    return (targets[0].id, value) if repr(value) == constant else None


def _exit_statements(func: ast.AST, statement: ast.stmt, reads: Sequence[ast.stmt]) -> list[tuple[ast.stmt, str]]:
    """The ``return`` and ``raise`` statements of *func*, and its ``continue`` / ``break`` whose loop holds
    *statement* and one of *reads*, in line order, each with its kind (:data:`~bamboo.codemap.models.EXIT_KINDS`)."""
    found: list[tuple[ast.stmt, str]] = []
    for node in walk(func):
        if not isinstance(node, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            continue
        if pathcond.enclosing_function(node) is not func:
            continue
        if isinstance(node, (ast.Return, ast.Raise)):
            found.append((node, EXIT_RETURN if isinstance(node, ast.Return) else EXIT_RAISE))
            continue
        loop = next(
            (one for one in pathcond.ancestors(node) if isinstance(one, (ast.For, ast.AsyncFor, ast.While))), None
        )
        if loop is None or not _inside(statement, loop) or not any(_inside(one, loop) for one in reads):
            continue
        found.append((node, EXIT_CONTINUE if isinstance(node, ast.Continue) else EXIT_BREAK))
    return sorted(found, key=lambda one: (one[0].lineno, one[0].col_offset))


def _inside(node: ast.AST, holder: ast.AST) -> bool:
    return any(one is holder for one in pathcond.ancestors(node))


def _handed(exit_statement: ast.Return, names: Sequence[str]) -> tuple[bool, Optional[int]]:
    """``(True, position)`` where the ``return``'s value is one of *names* -- a name the place binds, or the container
    it puts into --, whole (*position* None) or as an element of a returned tuple; ``(False, None)`` otherwise.  The
    exit is one a run reaches from the place without another binding of the name, so the name holds its value."""
    value = exit_statement.value
    elements: list[tuple[Optional[int], ast.expr]]
    if isinstance(value, ast.Tuple):
        elements = list(enumerate(value.elts))
    else:
        elements = [(None, value)] if value is not None else []
    for position, element in elements:
        if isinstance(element, ast.Name) and element.id in names:
            return True, position
    return False, None


#: Definitions: a place on a ``def``'s line is a parameter's default, read by no statement.
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
#: The statements holding others: a place on one of their lines is in a simple statement of theirs, or their header.
_HOLDING_STATEMENTS = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Match,
)


# -- after the read (WB-2) ---------------------------------------------------------------------------------------

#: The ways read down to one end, each side of a guard and a write; past it, a stop (``cut``).
_CHAINS = 16


class _Hop(NamedTuple):
    """A call a way goes down through to the next function: the caller's file, function and owner, the call, and
    what it hands the parameter."""

    file: str
    func: ast.AST
    owner: str
    call: ast.Call
    handed: Optional[ast.expr]


def _field_row_keys(
    fields: Iterable[FieldFrom],
    trees: dict[str, ast.AST],
    terms: dict[tuple[str, int], dict[str, tuple[str, str]]],
    handing: dict[tuple[str, str], Optional[ParameterFrom]],
    calls: Calls,
) -> None:
    """:attr:`FieldBinding.row_keys` of each assignment binding of *fields*, off its ways: the object a method stores
    in the field, filled from one statement's rows (:func:`_row_keys`)."""
    for field_from in fields:
        for binding in field_from.bindings:
            where, _, number = binding.at.rpartition(":")
            tree = trees.get(where)
            method = binding.owner.partition("::")[2]
            bound_in = _function_at(tree, method, int(number)) if tree is not None and number.isdigit() else None
            if binding.how == FIELD_ASSIGN and binding.sources and bound_in is not None:
                binding.row_keys = _row_keys(binding.sources, binding.stops, where, bound_in, terms, handing, calls)


def run_key_ways(
    fragment: MapFragment,
    reader: Optional[_Reader],
    trees: dict[str, ast.AST],
    calls: Optional[Calls],
) -> tuple[int, int, int]:
    """Fill each run key's :attr:`~bamboo.codemap.models.RunKey.sources` and ``way_stops``: its expression read where
    the run's logger is bound, by the reader the guards were read with (:func:`value_reader`).  AtlasAnalWatchDog's
    ``jediTaskID={tmpFileSpec.jediTaskID}`` at 84 is the column of the rows getLibForWaitingRunJob_JEDI reads at 2666
    (:meth:`_Reader._row_field`); bulk_insert_new_jobs' ``jediTaskID={jedi_task_id}`` ends at its parameter, whose
    ParameterFrom is read as a guard's way's is.  The ParameterFroms and FieldFroms those reach that no record had
    read are added to *fragment*'s, read as the guards' are and their ties too (:func:`_field_row_keys`,
    :func:`_put_ties`): every field a record of theirs has.  The stages between the guards' reading and this one that
    read the records -- the births a handed object makes (:func:`sqlwrite.handed_births`), a message's
    ``received_as``, the runnables, the must prints -- read them without these added ones, so their own records are
    as they were.  Read after the runs are (:func:`bamboo.codemap.panda.runs.start`); returns how many keys have a
    source, and how many ParameterFroms and FieldFroms were added."""
    if reader is None or calls is None:
        return 0, 0, 0
    had_parameters, had_fields = set(reader.parameters), set(reader.fields)
    functions: dict[str, list[ast.AST]] = {}
    found = 0
    for node in fragment.function_prints:
        for run in node.runs:
            file = run.at.partition("::")[0]
            tree = trees.get(file)
            if tree is None:
                continue
            if file not in functions:
                functions[file] = [one for one in walk(tree) if isinstance(one, _FUNCTIONS)]
            func = _function_holding(functions[file], run.line)
            statement = _statement_holding(func, run.line) if func is not None else None
            if func is None or statement is None:
                continue
            for key in run.key:
                if not key.expression:
                    continue
                expr = _hole_node(statement, key.expression)
                key.sources, key.way_stops = reader.said(
                    reader._safely(expr, statement, file, func), key.expression, f"{file}:{statement.lineno}"
                )
                reader.queue(key.sources)
                found += bool(key.sources)
    reader.settle()
    parameters = [one for held, one in reader.parameters.items() if held not in had_parameters]
    fields = [one for held, one in reader.fields.items() if held not in had_fields]
    if parameters or fields:
        terms = _read_terms(fragment.key_froms)
        handing = _parameters_by_owner(reader.parameters.values())
        _field_row_keys(fields, trees, terms, handing, calls)
        _put_ties(parameters, trees, terms, handing, calls, reader)
        fragment.parameter_froms = sorted(
            [*fragment.parameter_froms, *parameters], key=lambda one: (one.owner, one.line, one.parameter)
        )
        fragment.field_froms = sorted([*fragment.field_froms, *fields], key=lambda one: (one.owner, one.field))
    return found, len(parameters), len(fields)


#: A key term of a statement's text: ``datasetID=:datasetID``, ``tab.datasetID = :datasetID``.
_KEY_TERM = re.compile(r"^\s*(?:[A-Za-z_]\w*\.)?([A-Za-z_]\w*)\s*=")


def hole_ways(fragment: MapFragment, reader: Optional[_Reader], trees: dict[str, ast.AST]) -> collections.Counter:
    """Fill each :attr:`~bamboo.codemap.models.SkeletonHole.sources` and ``way_stops`` of a hole with an expression --
    its expression read at the statement printing it, by the reader the run keys were read with (:func:`run_key_ways`;
    the records the ways reach are not read on: no ParameterFrom or FieldFrom is added) -- and its
    :attr:`~bamboo.codemap.models.SkeletonHole.rows` (:func:`_hole_rows`).  A hole naming no column too: JobGenerator
    627's ``cloud={cloudName}`` is a position of ``tmpInputItem`` to keycolumns, and to the reader the item ``[1]`` of
    the elements of ``self.inputList``'s ``dataList``, as doGenerate's ``cloudName`` handed at 772 is.  Returns the
    count of each row said."""
    from bamboo.codemap.objects import table_classes

    said: collections.Counter = collections.Counter()
    if reader is None:
        return said
    classes = table_classes(fragment.entities)
    # A read statement's key terms (:attr:`KeyFrom.reads`) by its file and line -- not the record of an object a
    # write persists that is placed at the same line (retryJob's ``job``, packed from its select at 3927 on pin d:
    # ``PandaID=job.PandaID``, no source); a KeyFrom's owner is spelled without the class (``file::name``).
    terms: dict[tuple[str, int], list[KeyFrom]] = collections.defaultdict(list)
    for one in fragment.key_froms:
        if one.reads:
            terms[(one.owner.partition("::")[0], one.statement)].append(one)
    functions: dict[str, list[ast.AST]] = {}
    for node in fragment.function_prints:
        file = node.owner.partition("::")[0]
        tree = trees.get(file)
        if tree is None:
            continue
        if file not in functions:
            functions[file] = [one for one in walk(tree) if isinstance(one, _FUNCTIONS)]
        runs = {run.line: run for run in node.runs}
        for statement in node.statements:
            for row in statement.rows:
                for hole in row.holes:
                    if not hole.expression:
                        continue
                    line = hole.line or statement.line
                    func = _function_holding(functions[file], line)
                    site = _statement_holding(func, line) if func is not None else None
                    if func is None or site is None:
                        continue
                    try:
                        expr = _hole_node(site, hole.expression)
                    except SyntaxError:
                        continue
                    hole.sources, hole.way_stops = reader.said(
                        reader._safely(expr, site, file, func), hole.expression, f"{file}:{line}"
                    )
                    printed = [runs[one] for one in statement.runs if one in runs]
                    hole.rows = _hole_rows(hole.sources, printed, bool(statement.handed_runs), file, func, terms, classes)
                    said.update(one.row or f"'' {one.why.split(' ')[0]}" for one in hole.rows)
    return said


def _hole_rows(
    sources: list[HeldSource],
    runs: list[RunStart],
    handed: bool,
    file: str,
    func: ast.AST,
    terms: dict[tuple[str, int], list[KeyFrom]],
    classes: dict[str, Optional[str]],
) -> list[HoleRow]:
    """:attr:`~bamboo.codemap.models.SkeletonHole.rows` of a hole whose value has *sources*, printed through *runs*
    (the function's own; *handed*: a run of a logger the function is handed too).  A rows source's statement is read
    by its key terms (*terms*: a read statement's KeyFroms, by its file and line), read where the statement is in
    *func* of *file*, against each run key's expression of the rows' class (*classes*: a table's spec class); an
    object's field by its root against the run key's."""
    found: list[HoleRow] = []
    for source in sources:
        if source.kind == "rows" and source.column:
            held = HoleRow(line=source.line or 0, site=source.site_line or 0, column=source.column, value=HOLE_VALUE_READ)
            verdicts = [_rows_row(source, run, file, func, terms, classes) for run in runs]
        elif source.kind in ("parameter", "object") and len(source.steps) == 1 and source.steps[0].startswith("."):
            held = HoleRow(line=source.line or 0, column=source.steps[0][1:], value=HOLE_VALUE_HELD)
            verdicts = [_field_row(source, run, func) for run in runs]
        else:
            continue
        if not runs:
            verdicts = [("", [], "a handed run" if handed else "no run")]
        elif handed:
            verdicts.append(("", [], "a handed run"))
        if len({(row, tuple(by), why) for row, by, why in verdicts}) > 1:
            held.why = "runs differ"
        else:
            held.row, held.by, held.why = verdicts[0][0], list(verdicts[0][1]), verdicts[0][2]
        if held.value == HOLE_VALUE_HELD and held.row == HOLE_ROW_OWN:
            held.column = f"{_key_class(runs, source.name)}.{held.column}"
        found.append(held)
    return found


def _key_class(runs: list[RunStart], root: str) -> str:
    """The class of the first run key column whose expression's root is *root*."""
    for run in runs:
        for key in run.key:
            if _root(key.expression) == root:
                for column in key.columns:
                    return column.partition(".")[0]
    return ""


def _root(expression: str) -> str:
    return re.split(r"[.\[(]", expression, maxsplit=1)[0]


def _bound_once(func: ast.AST, name: str) -> bool:
    """Whether *name* has at most one binding in *func* of its own (a parameter never bound again has none)."""
    return len([one for one in pathcond.bindings(func, name) if not one.nested]) <= 1


def _rows_row(
    source: HeldSource,
    run: RunStart,
    file: str,
    func: ast.AST,
    terms: dict[tuple[str, int], list[KeyFrom]],
    classes: dict[str, Optional[str]],
) -> tuple[str, list[str], str]:
    """``(row, by, why)`` of a rows *source* against *run*: the rows' statement must be in *func* of *file* (one
    read in a callee picks its rows by the callee's names)."""
    line = source.site_line or 0
    if source.site_owner.partition("::")[0] != file or not (
        func.lineno <= line <= (func.end_lineno or func.lineno)  # type: ignore[attr-defined]
    ):
        return "", [], f"rows read in {source.site_owner.rpartition('::')[2]}"
    statement = terms.get((file, line), [])
    if not statement:
        return "", [], f"no key term at {source.site_line}"
    table = statement[0].table
    held_class = classes.get(table.rpartition(".")[2].lower())
    # Each key expression's columns of the rows' class: of them, those naming the table's rows where there are any
    # (:func:`sqltext.table_identity`) -- retryTask_JEDI's jediTaskID is compared with JediTaskSpec.parent_tid too, a
    # column naming a task's children, not its row; all of them for a key selecting its rows by what they hold
    # (getTasksToBeFinished_JEDI's vo and prodSourceLabel).
    identity = sqltext.table_identity(table.rpartition(".")[2])
    mine: list[tuple[str, str]] = []
    for key in run.key:
        columns = [column for column in key.columns if held_class and column.partition(".")[0] == held_class]
        naming = [column for column in columns if column.partition(".")[2].lower() in identity]
        mine += [(key.expression, column) for column in naming or columns if key.expression]
    if not mine:
        return HOLE_ROW_ANOTHER, [f"table {table}"], ""
    by: list[str] = []
    for expression, column in mine:
        name = column.partition(".")[2]
        root = _root(expression)
        field = expression[len(root) :].removeprefix(".")
        if not re.fullmatch(r"\w*", field):
            return "", [], f"a chain key {expression}"
        if not _bound_once(func, root):
            return "", [], f"{root} bound again"
        filling = [
            one
            for one in statement
            if (matched := _KEY_TERM.match(one.term)) is not None and matched.group(1).lower() == name.lower()
        ]
        if not filling:
            return "", [], f"no term on {name}"
        for term in filling:
            # The bind's values in the function itself: a source through calls (*via*) is where a caller's value
            # came from -- retryJob's ``pandaID`` is the PandaID copyArchive's rows hand it -- not another value here.
            local = [fill for fill in term.sources if not fill.via]
            for fill in local:
                # The key's own expression: its root, and its field -- or none, a bare name (``dataset``).
                if fill.name != root or fill.attr.partition(".")[2] != field:
                    by.append(f"{name} <- {fill.attr or fill.name}")
            if not local:
                return "", [], f"{name} filled by no read value"
    if by:
        return HOLE_ROW_ANOTHER, sorted(set(by)), ""
    return HOLE_ROW_OWN, [], ""


def _field_row(source: HeldSource, run: RunStart, func: ast.AST) -> tuple[str, list[str], str]:
    """``(row, by, why)`` of an object's field *source* against *run*: the run key's own object, or not read."""
    roots = {_root(key.expression) for key in run.key if key.expression and key.columns}
    if source.name in roots and _bound_once(func, source.name):
        return HOLE_ROW_OWN, [], ""
    return "", [], f"held by {source.name}"


def route_runs(fragment: MapFragment, trees: dict[str, ast.AST], calls: Optional[Calls]) -> collections.Counter:
    """Fill each :attr:`RouteKey.runs`: the runs whose mark key holds the route key's value at the route's call
    (:class:`RouteRun`) -- Activator.run binds its run at 65 keyed ``self.dataset.name``, and its route at 70 into
    updateInFilesReturnPandaIDs hands the same expression, nothing between changing it.  One rule: the run bound in
    the function holding the call, its binding leading to the call (flow, not line order), a key of the same
    expression; a run bound anew each turn only for a call in that loop's body; nothing on a way between the binding
    and the call that may change the chain (:func:`_route_run_why`).  An object's run (bound in ``__init__``) is not
    read: its binding and the call are in two functions.  Returns the count of each outcome."""
    said: collections.Counter = collections.Counter()
    if calls is None:
        return said
    setters = Setters(calls)
    functions: dict[str, list[ast.AST]] = {}

    def holding(file: str, line: int) -> tuple[Optional[ast.AST], Optional[ast.stmt]]:
        tree = trees.get(file)
        if tree is None:
            return None, None
        if file not in functions:
            functions[file] = [one for one in walk(tree) if isinstance(one, _FUNCTIONS)]
        func = _function_holding(functions[file], line)
        return func, (_statement_holding(func, line) if func is not None else None)

    by_function: dict[tuple[str, int], list[tuple[str, RunStart, ast.stmt]]] = collections.defaultdict(list)
    for node in fragment.function_prints:
        for run in node.runs:
            file = run.at.partition("::")[0]
            func, binding = holding(file, run.line)
            if func is None or binding is None:
                continue
            by_function[(file, id(func))].append((node.owner, run, binding))
    for site in fragment.read_sites:
        for reading in site.call_readings:
            for key in reading.keys:
                if not key.expression or not key.at:
                    continue
                file, _sep, number = key.at.rpartition(":")
                func, call = holding(file, int(number)) if number.isdigit() else (None, None)
                if func is None or call is None:
                    continue
                spelled = _spelled_key(key.expression)
                for owner, run, binding in by_function.get((file, id(func)), []):
                    for index, run_key in enumerate(run.key):
                        if not run_key.expression or _spelled_key(run_key.expression) != spelled:
                            continue
                        why = _route_run_why(run, binding, call, func, file, key.expression, setters)
                        said[why or "linked"] += 1
                        if not why:
                            key.runs.append(RouteRun(owner=owner, run=run.line, key=index))
    return said


def _spelled_key(expression: str) -> Optional[str]:
    try:
        return ast.unparse(ast.parse(expression, mode="eval").body)
    except SyntaxError:
        return None


def _route_run_why(
    run: RunStart,
    binding: ast.stmt,
    call: ast.stmt,
    func: ast.AST,
    file: str,
    expression: str,
    setters: Setters,
) -> str:
    """Why *run*'s key, *expression*, is not known to hold the same value at the statement *call* as where *binding*
    binds the run; empty where it is.  Changed between: a statement on a way from the binding to the call that binds
    the chain's root again, writes the chain or a part of it (:func:`pathcond.chain_writes`), calls a setter of an
    attribute of it on the root or handed the root (:meth:`Setters.on`, one level), or hands a part of it to a call
    that may set the attribute next in the chain (:func:`_handed_part`) -- each counted apart."""
    if run.object:
        return "an object's run"
    if not pathcond.leads_to(binding, call):
        return "the binding does not lead to the call"
    if run.per_turn_of:
        loop = next(
            (
                one
                for one in walk(func)
                if isinstance(one, (ast.For, ast.AsyncFor, ast.While)) and one.lineno == run.per_turn_of
            ),
            None,
        )
        if loop is None or not any(one is call for one in walk(loop)):
            return "another turn's run"
    try:
        chain = ast.parse(expression, mode="eval").body
    except SyntaxError:
        return "not read"
    # The chain and each part of it the root is read through, the chain first.
    parts: list[ast.expr] = []
    root = chain
    while isinstance(root, (ast.Attribute, ast.Subscript)):
        parts.append(root)
        root = root.value

    def between(writers: Iterable[ast.AST]) -> bool:
        """Whether a way from the binding runs one of *writers*, then reaches the call with no run of the binding
        between -- a loop holding the binding is run again at its top, where it binds its target anew."""
        return any(
            one is not binding
            and one is not call
            and (
                any(inner is binding for inner in walk(one))
                if isinstance(one, (ast.For, ast.AsyncFor))
                else pathcond.leads_to(binding, one)
            )
            and pathcond.leads_to(one, call, through=[binding])
            for one in writers
        )

    writers: list[ast.AST] = []
    if isinstance(root, ast.Name):
        writers += [one.site for one in pathcond.bindings(func, root.id) if not one.nested]
    writers += [one for part in parts for one in pathcond.chain_writes(func, ast.unparse(part))]
    if isinstance(chain, ast.Attribute):
        writers += setters.on(file, func, chain)
    if between(writers):
        return "changed between"
    if between(one for part in parts[1:] if isinstance(part, ast.Attribute) for one in setters.on(file, func, part)):
        return "changed between: a setter of a part"
    if between(_handed_part(parts, file, func, setters)):
        return "changed between: a call handed a part"
    return ""


def _handed_part(parts: list[ast.expr], file: str, func: ast.AST, setters: Setters) -> list[ast.stmt]:
    """The statements of *func* with a call handed one of *parts* -- a chain, then the parts of it its root is read
    through -- that may set the attribute next in the chain on it: one not placed (but a builtin that sets nothing,
    :func:`setting_none`), one a target of which assigns that attribute (:meth:`Setters.sets`), one handed a part an
    element step follows.  Handed the chain itself, a placed call sets nothing of it; handed the root, it is
    :meth:`Setters.on`'s."""
    places = {ast.unparse(part): index for index, part in enumerate(parts)}
    found: list[ast.stmt] = []
    for node in walk(func):
        if not isinstance(node, ast.Call):
            continue
        handed = [places[text] for one in [*node.args, *(k.value for k in node.keywords)] if (text := ast.unparse(one)) in places]
        if not handed:
            continue
        try:
            placed = setters.calls.callees(file, func, node)
        except Exception:  # noqa: BLE001 -- a call not placed: read as one that may set it
            placed = None
        if placed is None or not placed.targets:
            may = not setting_none(func, node)
        else:
            may = False
            for index in handed:
                after = parts[index - 1] if index else None
                if after is None:
                    continue
                if not isinstance(after, ast.Attribute) or any(
                    after.attr in setters.sets(one.func) or "*" in setters.sets(one.func) for one in placed.targets
                ):
                    may = True
        statement = next((one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None)
        if may and statement is not None and statement not in found:
            found.append(statement)
    return found


def _hole_node(statement: ast.stmt, expression: str) -> ast.expr:
    """The node of *statement* a run key's *expression* is, as the mark spells it; else the expression parsed, placed
    at the statement (a hole spelled otherwise than the mark's text)."""
    found = next(
        (one for one in walk(statement) if isinstance(one, ast.expr) and ast.unparse(one) == expression), None
    )
    if found is not None:
        return found
    parsed = ast.parse(expression, mode="eval").body
    for one in ast.walk(parsed):
        for child in ast.iter_child_nodes(one):
            child.parent = one  # type: ignore[attr-defined]
        one.lineno, one.end_lineno = statement.lineno, statement.lineno  # type: ignore[attr-defined]
        one.col_offset, one.end_col_offset = 0, 0  # type: ignore[attr-defined]
    parsed.parent = statement  # type: ignore[attr-defined]
    return parsed


def _rows_end(source: HeldSource) -> Optional[tuple[str, int, str]]:
    """A ``rows`` end's statement and column."""
    if source.kind == KEY_ROWS and source.column:
        return (source.site_owner, source.site_line or 0, source.column)
    return None


def _parameter_ends(
    parameters: dict[tuple[str, int, str], ParameterFrom], values: bool
) -> dict[tuple[str, int, str], frozenset[tuple[str, int, str]]]:
    """The rows ends each ParameterFrom's ways reach, on through the ParameterFroms they end at -- and, *values*,
    through their changes' stored values: one pass over each, then the links to a fixpoint."""
    direct: dict[tuple[str, int, str], set] = {}
    links: dict[tuple[str, int, str], set] = {}

    def scan(sources: Iterable[HeldSource], key: tuple[str, int, str]) -> None:
        for source in sources:
            end = _rows_end(source)
            if end is not None:
                direct[key].add(end)
            elif source.kind == KEY_PARAMETER:
                links[key].add((source.site_owner, source.site_line or 0, source.name))
            if values:
                for change in source.changes:
                    scan(change.value, key)

    for key, made in parameters.items():
        direct[key], links[key] = set(), set()
        scan(made.sources, key)
    changed = True
    while changed:
        changed = False
        for key, ends in direct.items():
            for other in links[key]:
                more = direct.get(other, set()) - ends
                if more:
                    ends |= more
                    changed = True
    return {key: frozenset(ends) for key, ends in direct.items()}


def _source_ends(
    sources: Iterable[HeldSource],
    ends: dict[tuple[str, int, str], frozenset],
    values: bool,
) -> set[tuple[str, int, str]]:
    found: set[tuple[str, int, str]] = set()
    for source in sources:
        end = _rows_end(source)
        if end is not None:
            found.add(end)
        elif source.kind == KEY_PARAMETER:
            found |= ends.get(
                (source.site_owner, source.site_line or 0, source.name), frozenset()
            )
        if values:
            for change in source.changes:
                found |= _source_ends(change.value, ends, values)
    return found


def _chains(
    reader: _Reader,
    sources: Iterable[HeldSource],
    end: tuple[str, int, str],
    ends: dict[tuple[str, int, str], frozenset],
    values: bool,
) -> tuple[list[tuple[_Hop, ...]], bool, bool]:
    """The calls each way of *sources* ending at *end* goes down through to the record's function, outermost first,
    each once; a change's stored value's way (*values*) is the value's and adds none, so a store whose value reaches
    *end* ends one there.  At most :data:`_CHAINS`; whether more were left; whether a way, any, went through a
    decoder (the column's text made a container)."""
    found: list[tuple[_Hop, ...]] = []
    more = False
    decoded = False

    def ends_here(hops: tuple[_Hop, ...], decodes: bool) -> None:
        nonlocal more, decoded
        decoded = decoded or decodes
        if hops in found:
            return
        if len(found) >= _CHAINS:
            more = True
            return
        found.append(hops)

    def down(
        sources: Iterable[HeldSource],
        hops: tuple[_Hop, ...],
        active: frozenset,
        decodes: bool,
    ) -> None:
        for source in sources:
            decodes_here = decodes or any(
                one.gives == THROUGH_DECODED for one in source.through
            )
            if _rows_end(source) == end:
                ends_here(hops, decodes_here)
                continue
            if source.kind == KEY_PARAMETER:
                key = (source.site_owner, source.site_line or 0, source.name)
                made = reader.parameters.get(key)
                if made is not None and key not in active and end in ends.get(key, ()):
                    for one in made.sources:
                        hop = reader.hop(key, one.route[-1]) if one.route else None
                        if hop is not None:
                            down([one], (hop, *hops), active | {key}, decodes_here)
            if values and any(
                end in _source_ends(change.value, ends, values)
                for change in source.changes
            ):
                ends_here(hops, decodes_here)

    down(sources, (), frozenset(), False)
    return found, more, decoded


def _change_sites(guards: Iterable[GuardFrom], reader: _Reader) -> set[str]:
    """``file:line`` of each place a way's object may be changed: each change on a GuardFrom's, a ParameterFrom's or
    a FieldFrom binding's way, and each of a FieldFrom's -- the change's first call or statement in the way's function
    (*via*), else the change itself."""
    found: set[str] = set()

    def add(changes: Iterable[HeldChange]) -> None:
        for one in changes:
            found.add(one.via[0] if one.via else one.at)

    for guard in guards:
        for source in guard.sources:
            add(source.changes)
    for parameter in reader.parameters.values():
        for source in parameter.sources:
            add(source.changes)
    for field in reader.fields.values():
        add(field.changes)
        for binding in field.bindings:
            for source in binding.sources:
                add(source.changes)
    return found


def _function_holding(functions: list[ast.AST], line: int) -> Optional[ast.AST]:
    """The innermost of *functions* whose lines hold *line*."""
    found: Optional[ast.AST] = None
    for node in functions:
        if node.lineno <= line <= (node.end_lineno or node.lineno) and (  # type: ignore[attr-defined]
            found is None or node.lineno >= found.lineno  # type: ignore[attr-defined]
        ):
            found = node
    return found


def _statement_holding(func: ast.AST, line: int) -> Optional[ast.stmt]:
    """The innermost statement of *func* whose lines hold *line*."""
    found: Optional[ast.stmt] = None
    for node in walk(func):
        if (
            isinstance(node, ast.stmt)
            and node is not func
            and node.lineno <= line <= (node.end_lineno or node.lineno)
            and (found is None or node.lineno >= found.lineno)
        ):
            found = node
    return found


def _held_name(hop: _Hop) -> Optional[str]:
    return hop.handed.id if isinstance(hop.handed, ast.Name) else None


def _own_names(guard: GuardFrom, source: HeldSource) -> list[str]:
    """The names *guard*'s function holds the object of *source*'s way by: the guard's own where its value is the
    object or a part of it reached by items and attributes -- not an object built of its parts (*paths*), as
    ``AtlasAnalTaskRefiner.doRefine``'s ``datasetSpec`` of ``taskParamMap``, nor a path on ``self`` --, and the
    parameter the way ends at."""
    names = [] if source.paths or not guard.name.isidentifier() or guard.name in ("self", "cls") else [guard.name]
    if (
        source.kind == KEY_PARAMETER
        and source.site_owner == guard.owner
        and source.name
        and source.name not in names
    ):
        names.append(source.name)
    return names


def _after_reads(
    reader: _Reader, guards: Iterable[GuardFrom], sets: list[SetFrom]
) -> None:
    """:attr:`HeldSource.after` and *after_stops* of each guard's way ending at the rows a SetFrom of the same
    column's way ends at: what may change the object between the guard's read and the write."""
    if not sets:
        return
    plain = _parameter_ends(reader.parameters, False)
    stored = _parameter_ends(reader.parameters, True)
    by_end: dict[
        tuple[str, int, str], list[tuple[SetFrom, list[tuple[_Hop, ...]], bool]]
    ] = {}
    for write in sets:
        for end in _source_ends(write.sources, stored, True):
            if end[2] == write.column:
                chains, more, _ = _chains(reader, write.sources, end, stored, True)
                by_end.setdefault(end, []).append((write, chains, more))
    for guard in guards:
        file, _, name = guard.owner.partition("::")
        tree = reader.trees.get(file)
        func = _function_at(tree, name, guard.test_line) if tree is not None else None
        test = _statement_at(func, guard.test_line) if func is not None else None
        if func is None or test is None:
            continue
        for source in guard.sources:
            for end in sorted(_source_ends([source], plain, False)):
                if end not in by_end:
                    continue
                chains, more, decoded = _chains(reader, [source], end, plain, False)
                if not decoded:
                    # A column's value no way decodes is not changed in place.
                    continue
                for write, written, also in by_end[end]:
                    _after_pair(
                        reader,
                        guard,
                        (file, func, test),
                        source,
                        write,
                        chains,
                        written,
                        more or also,
                    )


def _after_pair(
    reader: _Reader,
    guard: GuardFrom,
    read: tuple[str, ast.AST, ast.stmt],
    source: HeldSource,
    write: SetFrom,
    chains: list[tuple[_Hop, ...]],
    written: list[tuple[_Hop, ...]],
    more: bool,
) -> None:
    """The changes after *guard*'s read on *source* and before *write*, for each way down to each, put on *source*."""
    file, func, test = read
    ref = f"{write.owner}:{write.statement}:{write.column}"
    here = f"{file}:{guard.test_line}"
    stops: dict[tuple[str, str], KeyStop] = {}

    def stop(kind: str, at: str, what: str = "") -> None:
        stops.setdefault((kind, at), KeyStop(kind=kind, name=ref, what=what, at=[at]))

    if more:
        stop("cut", here, f"{_CHAINS} ways a side")
    own = _own_names(guard, source)
    for down in chains:
        lstack: list[tuple[str, Optional[_Hop]]] = [
            *((hop.owner, hop) for hop in down),
            (guard.owner, None),
        ]
        for across in written:
            wstack: list[tuple[str, Optional[_Hop]]] = [
                *((hop.owner, hop) for hop in across),
                (write.owner, None),
            ]
            owners = [owner for owner, _ in wstack]
            meet = next(
                (
                    (i, owners.index(owner))
                    for i, (owner, _) in reversed(list(enumerate(lstack)))
                    if owner in owners
                ),
                None,
            )
            if meet is None:
                stop("no_meeting", here)
                continue
            i, j = meet
            lhop, whop = lstack[i][1], wstack[j][1]
            first: Optional[ast.stmt]
            held: list[str]
            if lhop is None:
                m_file, m_func, first, held = file, func, test, own
            else:
                handed = _held_name(lhop)
                m_file, m_func, first, held = (
                    lhop.file,
                    lhop.func,
                    _statement_of(lhop.call),
                    [handed] if handed is not None else [],
                )
            last = (
                _statement_of(whop.call)
                if whop is not None
                else _statement_holding(m_func, write.statement)
            )
            at = f"{m_file}:{getattr(first, 'lineno', '')}"
            if first is None or last is None:
                stop("unnamed", at, "no statement")
                continue
            try:
                forward = flow.runs_after(first, last)
            except Exception:  # noqa: BLE001 -- a flow that cannot say keeps the write
                forward = True
            if not forward:
                stop("write_first", at)
                continue
            # Down from the meeting function: the guard's own from its read, each caller between from its call, in
            # the order they return -- to their ends, before the meeting function runs on to the write.
            levels: list[tuple[str, ast.AST, str, ast.stmt]] = []
            if lhop is not None:
                levels += [(file, func, name, test) for name in own]
                if not own:
                    stop("unnamed", here, guard.name)
                for _, hop in reversed(lstack[i + 1 : -1]):
                    called = _statement_of(hop.call) if hop is not None else None
                    name = _held_name(hop) if hop is not None else None
                    if hop is not None and called is not None and name is not None:
                        levels.append((hop.file, hop.func, name, called))
                    elif hop is not None and called is not None:
                        stop(
                            "unnamed",
                            f"{hop.file}:{called.lineno}",
                            ast.unparse(hop.handed) if hop.handed is not None else "",
                        )
            for level_file, level_func, name, level_first in levels:
                for change in reader.after(
                    level_file, level_func, name, level_first, None
                ):
                    _put(reader, source, change, name, ref, False)
            if not held:
                stop(
                    "unnamed",
                    at,
                    ast.unparse(lhop.handed)
                    if lhop is not None and lhop.handed is not None
                    else guard.name,
                )
                continue
            # Run again after the write on a later pass, the name given no new value on the way round: a statement
            # binding it (a parameter's is the entry, no stop on the way round).
            for name in held:
                killers = [
                    one.site
                    for one in pathcond.bindings(m_func, name)
                    if not one.nested and isinstance(one.site, ast.stmt)
                ]
                for change in reader.after(m_file, m_func, name, first, last):
                    placed = change.via[0] if change.via else change.at
                    statement = _statement_holding(
                        m_func, int(placed.rpartition(":")[2] or 0)
                    )
                    try:
                        either = statement is not None and flow.runs_after(
                            last, statement, killers
                        )
                    except Exception:  # noqa: BLE001 -- as above
                        either = True
                    _put(reader, source, change, name, ref, either)
    source.after_stops += [
        one for one in stops.values() if one not in source.after_stops
    ]


def _put(
    reader: _Reader,
    source: HeldSource,
    change: _Change,
    name: str,
    ref: str,
    either: bool,
) -> None:
    """*change*, read on *name*, on *source*'s :attr:`HeldSource.after`, once, with the write *ref* it can run
    before."""
    for one in source.after:
        if (one.at, one.kind, one.key, one.what, tuple(one.via), one.name) == (
            change.at,
            change.kind,
            change.key,
            change.what,
            change.via,
            name,
        ):
            break
    else:
        said = _change_said(change)
        one = AfterChange(
            name=name,
            **{field: getattr(said, field) for field in HeldChange.model_fields},
        )
        source.after.append(one)
        reader.queue(one.value)
    if ref not in one.before:
        one.before.append(ref)
    if either and ref not in one.either:
        one.either.append(ref)


def _kept_printed(guards: Iterable[GuardFrom], trees: dict[str, ast.AST], reader: _Reader) -> None:
    """Each guard's :attr:`GuardFrom.kept_printed`: the stores ``C[K] = name`` of its function, ``K`` a literal, that
    are, of the name's bindings and the store, the last on every way to the test; for each, the prints whose
    f-string hole reads ``C`` (:meth:`_Reader._hole_of`, the item at ``K`` or the whole), on every way from the store
    to the function's end (a ``return`` or its last statement), with no binding of ``C`` (:func:`flow.changed_between`)
    and no change of ``C`` at ``K`` or at a key not read (:func:`changes.object_changes`) on a way between -- the
    store itself run again in a later turn of a loop is one: the print after the loop holds the last turn's."""
    functions: dict[str, list[ast.AST]] = {}
    stores: dict[int, dict[str, list[ast.Assign]]] = {}
    for guard in guards:
        file = guard.owner.partition("::")[0]
        tree = trees.get(file)
        if tree is None:
            continue
        if file not in functions:
            functions[file] = [node for node in walk(tree) if isinstance(node, _FUNCTIONS)]
        func = _function_holding(functions[file], guard.test_line)
        if func is None:
            continue
        if id(func) not in stores:
            stores[id(func)] = collections.defaultdict(list)
            for node in own_nodes(func):
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.value, ast.Name)
                    and isinstance(target := node.targets[0], ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, (str, int))
                    and not isinstance(target.slice.value, bool)
                ):
                    stores[id(func)][node.value.id].append(node)
        kept = stores[id(func)].get(guard.name)
        test = next(
            (
                node
                for node in own_nodes(func)
                if isinstance(node, (ast.If, ast.While)) and node.lineno == guard.test_line
            ),
            None,
        )
        if not kept or test is None:
            continue
        guard.kept_printed = [
            printed for store in kept for printed in _prints_kept(store, test, file, func, guard.name, reader)
        ]


def _prints_kept(
    store: ast.Assign, test: ast.stmt, file: str, func: ast.AST, name: str, reader: _Reader
) -> list[KeptPrinted]:
    """The prints holding, under *store*'s key, the value *name* holds at *test* (:func:`_kept_printed`)."""
    sites = [func.args, *(one.site for one in pathcond.bindings(func, name) if not one.nested)]  # type: ignore[attr-defined]
    if reaching(test, [*sites, store]) != [store]:
        return []
    target = store.targets[0]
    container = target.value.id  # type: ignore[attr-defined]
    key = target.slice.value  # type: ignore[attr-defined]
    spot = _key_spot(target.slice)  # type: ignore[attr-defined]
    bound = [one.site for one in pathcond.bindings(func, container) if not one.nested]
    returns = [node for node in own_nodes(func) if isinstance(node, ast.Return)]
    found: list[KeptPrinted] = []
    for statement in own_nodes(func):
        if not isinstance(statement, ast.Expr) or (message := _printed_message(statement)) is None:
            continue
        holes = [part.value for part in message.values if isinstance(part, ast.FormattedValue)]
        held = [
            (number, read)
            for number, hole in enumerate(holes)
            if (read := reader._hole_of(hole, container, file, func)) is not None and read[0][:1] in ((), (spot,))
        ]
        if not held:
            continue
        if reaching_end(func, [store], [statement]) or any(reaching(one, [store], [statement]) for one in returns):
            continue
        if flow.changed_between(store, statement, bound):
            continue
        if any(
            change.key in (repr(key), changes_mod.EVERY)
            for change in changes_mod.object_changes(reader.calls, file, func, container, store, statement)
        ):
            continue
        for number, (steps, made) in held:
            found.append(
                KeptPrinted(
                    store=f"{file}:{store.lineno}",
                    container=container,
                    key=spot,
                    statement=f"{file}:{statement.lineno}",
                    hole=number,
                    expression=ast.unparse(holes[number]),
                    steps=list(steps),
                    through=[
                        HeldThrough(
                            call=call.call, at=call.at, gives=call.gives, hooks=list(call.hooks), after_steps=call.steps
                        )
                        for call in made
                    ],
                )
            )
    return found


def _selected_columns(read_sites: Iterable[ReadSiteNode], trees: dict[str, ast.AST]) -> tuple[set[str], set[str]]:
    """The columns a read site's statement returns, ``table.column`` lowered as a :class:`SetFrom` names its column, and
    the tables one returns columns of this reading cannot name: a hole (``{JediTaskSpec.columnNames()}``), a ``*``,
    an expression but an aggregate, a select list not read (:func:`sqlwrite._select_lists`).  An aggregate returns its
    column's (``MAX(attemptNr)``, a ``COUNT`` of the rows holding a value), ``COUNT(*)`` none.  A column written
    there may be read back by a run, so its writes are read too, not only where a guard's way ends at it."""
    from bamboo.codemap.panda.recognizers import sqlwrite

    columns: set[str] = set()
    tables: set[str] = set()
    functions: dict[str, list[ast.AST]] = {}
    for site in read_sites:
        named = {one.rpartition(".")[2].lower() for one in site.tables}
        file = site.anchor.file
        if file not in functions:
            tree = trees.get(file)
            functions[file] = [node for node in walk(tree) if isinstance(node, _FUNCTIONS)] if tree is not None else []
        func = _function_holding(functions[file], site.anchor.line_start)
        lists = sqlwrite._select_lists(func, site) if func is not None else ()
        if not lists:
            tables |= named
        for items in lists:
            for item in items:
                if item.kind == sqltext.ITEM_COLUMN:
                    columns.add(f"{item.table}.{item.column}")
                elif item.aggregate is None:
                    tables |= {item.table} if item.table else named
                elif item.aggregate.column:
                    columns.add(f"{item.aggregate.table}.{item.aggregate.column}")
    return columns, tables


def _ended_columns(
    guards: Iterable[GuardFrom], parameters: dict[tuple[str, int, str], ParameterFrom]
) -> set[str]:
    """The columns the guards' ways end at (``rows``), on through the ParameterFroms of the parameters they end at."""
    found: set[str] = set()
    seen: set[tuple[str, int, str]] = set()
    todo = [source for guard in guards for source in guard.sources]
    while todo:
        source = todo.pop()
        if source.kind == KEY_ROWS and source.column:
            found.add(source.column)
        elif source.kind == KEY_PARAMETER:
            key = (source.site_owner, source.site_line or 0, source.name)
            if key in parameters and key not in seen:
                seen.add(key)
                todo += parameters[key].sources
    return found
