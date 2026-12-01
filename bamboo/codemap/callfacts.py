"""What a call does where no body of the corpus says it: one table of facts, and one order to read a call by.

The readers of the map ask different questions of a call -- where a statement's rows go (the crossing walk), whether
a value is read (its twin), where an object of the corpus is put (the reach record), where a key column goes (the
objects reading), what a name holds (the trace) -- and before this each kept its own list of the method names a
container is filled with, with its own contents and its own order: one asked the placing first, one the name alone.
Here the facts are said once, as what the callee does (:data:`BUILTIN_METHODS`), and :func:`meaning` reads a call in
one order:

1. a protocol answering ahead of a body -- ``x.__setstate__(y.__getstate__())`` is pickle's round trip, a copy of
   ``y`` into ``x``, whatever the two bodies are read as (:data:`PICKLE_ROUND_TRIP`);
2. a definition of the corpus the call lands at: its body says what it does (:data:`DEFINITION`);
3. a logger's method, by its name (:data:`LOG_METHODS`), where no definition answers: it writes a line and keeps
   nothing it is handed (:data:`LOGGER`, the assumption ``logger_keeps_nothing``) -- ``LogWrapper`` is a library
   class, and step 5 would read ``tmp_log.debug(msg)`` as keeping the message;
4. an object of another system's client -- its class, or the base outside the corpus a class of the corpus is built
   on, defined in a package :data:`OTHER_SYSTEMS` names: it hands what it is given to that system, another run's
   input, and keeps nothing of it (:data:`CLIENT`, the assumption ``other_systems_keep_nothing``) -- Rucio's
   ``Client``, ``smtplib.SMTP``, the message broker's agent;
5. an object of any other class outside the corpus (:meth:`calls.Types.library_classes`), or of a class of the
   corpus built on a base outside it that supplies the method (:meth:`calls.Types.built_outside`): the method this
   module states for its class (:data:`LIBRARY_METHODS`: ``WeightedLists.add`` and ``pop``), else nothing here says
   what the method does with what it is handed, so it keeps all of it (:data:`LIBRARY`, the assumption
   ``library_keeps_what_it_is_handed``);
6. a builtin value: a container's method by its type, a scalar's -- a text, a number (:data:`SCALARS`) -- keeping
   nothing it is handed, as each makes a new value (``", ".join(names)``) (:data:`BUILTIN`);
7. an object whose class cannot be said, or a value a call outside the corpus made -- ``json.loads``', a row the
   database returned: the builtin's method of the name (:data:`ASSUMED`, the assumption ``builtin_by_name``);
8. anything else: nothing is said (:data:`UNKNOWN`) -- a module's function, a method read off a class, a class of
   the corpus that has no such method.

Each reader keeps its question and answers it from the :class:`Method` it is given.  A reader that reads text alone,
with no placing -- the trace, what may change a name between two lines -- reads the facts by the name
(:func:`by_name`), which is step 7's assumption for every call.

The facts here are the putting ones, which ``append``, ``add``, ``update`` and the like are, the taking ones --
what ``get``, ``pop``, ``items``, ``copy`` and the like hand back of the receiver (:class:`Give`) --, whether a
method changes its receiver, what a container class holds (:data:`CONTAINERS`), what a ``str`` method's value is
(:data:`TEXT_METHODS`), a logger's methods and the calls making a logger (:data:`LOG_LEVELS`,
:data:`LOGGER_MAKERS`), the database's driver, the calls running a statement and those handing back its rows
(:data:`DRIVER_CLASSES`, :data:`CURSOR_RUNS`, :data:`FETCHES`), PanDA's conventions -- the other systems' interfaces,
the task buffer's facades, a spec's row and its declared columns (:data:`INTERFACE_CLASSES`, :data:`FACADES`,
:data:`ROW_READ`, :data:`SPEC_DECLARATION_NAMES`) --, and what a builtin function does with what it is
handed -- what its value holds of it (``list(xs)``, ``max(a, b)``, ``str(x)``, ``len(xs)``, ``isinstance(x, C)``),
the builtin type of its value, whether it calls a function it is handed (:class:`Function`) -- read where the name
is the builtin's (:func:`builtin_function`).
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, NamedTuple, Optional

if TYPE_CHECKING:
    from bamboo.codemap.calls import Calls, Placed, Types

#: Where a method puts one of what it is handed: as one element, its elements as elements, as a key, as the value
#: under a key it is also handed, a mapping's keys and values merged, or the whole of it.
ELEMENT, ELEMENTS, KEY, VALUE, MERGE, WHOLE = (
    "element",
    "elements",
    "key",
    "value",
    "merge",
    "whole",
)
#: Every positional argument, every keyword argument.
EVERY_POSITIONAL, EVERY_KEYWORD = "*", "**"


class Put(NamedTuple):
    """A method puts one of what it is handed into its receiver.

    *argument* is a position, a keyword's name, :data:`EVERY_POSITIONAL` or :data:`EVERY_KEYWORD`; *into* is
    :data:`ELEMENT`, :data:`ELEMENTS`, :data:`KEY`, :data:`VALUE`, :data:`MERGE` or :data:`WHOLE`; *at*, for a
    :data:`VALUE` under a key the call is handed, that key's position.  A keyword's value is a :data:`VALUE` under
    the keyword's name (``d.update(k=v)``)."""

    argument: int | str
    into: str
    at: Optional[int] = None


#: What a method hands back of its receiver: another of the same make-up, one of what it holds, a view of its keys,
#: values or (key, value) pairs, or one (key, value) pair.
SELF, AT, KEYS, VALUES, ITEMS, ITEM = ("self", "at", "keys", "values", "items", "item")


class Give(NamedTuple):
    """What a method hands back of its receiver.

    *part* is :data:`SELF` (a copy), :data:`AT` (one of what it holds: the one the argument at position *key* names,
    any one where the call hands none -- ``d.get(k)``, ``xs.pop()``), :data:`KEYS` / :data:`VALUES` / :data:`ITEMS`
    (a view whose elements are its keys, its values, its (key, value) pairs) or :data:`ITEM` (one such pair);
    *default* the position of an argument the value may be instead (``d.get(k, default)``); *none* whether, where
    no *default* is handed, the value may be ``None`` instead -- nothing at the key (``d.get(k)``), nothing held (a
    ``WeightedLists``' ``pop()``)."""

    part: str
    key: Optional[int] = None
    default: Optional[int] = None
    none: bool = False


class Method(NamedTuple):
    """What a method of a class the corpus does not hold does: what it puts into its receiver, whether it changes
    the receiver at all, what it hands back of it, and whether it moves what the receiver holds to other positions
    (``insert``, ``pop``, ``remove``, ``sort``, ``reverse``: what was at ``[0]`` may be anywhere after)."""

    puts: tuple[Put, ...] = ()
    changes: bool = False
    gives: Optional[Give] = None
    moves: bool = False


def _changing(gives: Optional[Give] = None) -> Method:
    return Method((), True, gives)


def _moving(gives: Optional[Give] = None) -> Method:
    return Method((), True, gives, True)


def _giving(gives: Give) -> Method:
    return Method((), False, gives)


#: The builtin containers' methods that put into them, change them or hand back a part of them, by ``(type, name)``.
#: ``collections.deque``'s are here too: :meth:`calls.Types.library_classes` reads ``collections`` as the builtins'
#: (its values are).
BUILTIN_METHODS: dict[tuple[str, str], Method] = {
    ("list", "append"): Method((Put(0, ELEMENT),), True),
    ("list", "insert"): Method((Put(1, ELEMENT),), True, None, True),
    ("list", "extend"): Method((Put(0, ELEMENTS),), True),
    ("list", "pop"): _moving(Give(AT, 0)),
    ("list", "remove"): _moving(),
    ("list", "clear"): _changing(),
    ("list", "sort"): _moving(),
    ("list", "reverse"): _moving(),
    ("list", "copy"): _giving(Give(SELF)),
    ("list", "__getitem__"): _giving(Give(AT, 0)),
    ("set", "add"): Method((Put(0, ELEMENT),), True),
    ("set", "update"): Method((Put(EVERY_POSITIONAL, ELEMENTS),), True),
    ("set", "symmetric_difference_update"): Method((Put(0, ELEMENTS),), True),
    ("set", "difference_update"): _changing(),
    ("set", "intersection_update"): _changing(),
    ("set", "discard"): _changing(),
    ("set", "remove"): _changing(),
    ("set", "pop"): _changing(Give(AT)),
    ("set", "clear"): _changing(),
    ("set", "copy"): _giving(Give(SELF)),
    ("dict", "update"): Method((Put(0, MERGE), Put(EVERY_KEYWORD, VALUE)), True),
    ("dict", "setdefault"): Method(
        (Put(0, KEY), Put(1, VALUE, at=0)), True, Give(AT, 0, 1)
    ),
    ("dict", "pop"): _changing(Give(AT, 0, 1)),
    ("dict", "popitem"): _changing(Give(ITEM)),
    ("dict", "clear"): _changing(),
    ("dict", "get"): _giving(Give(AT, 0, 1, True)),
    ("dict", "__getitem__"): _giving(Give(AT, 0)),
    ("dict", "keys"): _giving(Give(KEYS)),
    ("dict", "values"): _giving(Give(VALUES)),
    ("dict", "items"): _giving(Give(ITEMS)),
    ("dict", "copy"): _giving(Give(SELF)),
    ("deque", "append"): Method((Put(0, ELEMENT),), True),
    ("deque", "appendleft"): Method((Put(0, ELEMENT),), True, None, True),
    ("deque", "insert"): Method((Put(1, ELEMENT),), True, None, True),
    ("deque", "extend"): Method((Put(0, ELEMENTS),), True),
    ("deque", "extendleft"): Method((Put(0, ELEMENTS),), True, None, True),
    ("deque", "pop"): _moving(Give(AT)),
    ("deque", "popleft"): _moving(Give(AT)),
    ("deque", "remove"): _moving(),
    ("deque", "clear"): _changing(),
    ("deque", "rotate"): _moving(),
    ("deque", "reverse"): _moving(),
    ("deque", "copy"): _giving(Give(SELF)),
}

#: What a method of a class outside the corpus does where this table says nothing of it: it keeps every argument it is
#: handed in its object, whole (:data:`ASSUMPTIONS` ``library_keeps_what_it_is_handed``).
KEEPS_ALL = Method((Put(EVERY_POSITIONAL, WHOLE), Put(EVERY_KEYWORD, WHOLE)), True)

#: What a container holds, as its annotation's subscript says: keys, with the value under one its second argument
#: (``dict[K, V]``); elements, its first (``list[T]``, ``Generator[Y, S, R]``); each argument at its own position
#: (``tuple[A, B]``); a signature, holding none of them (``Callable[[A], R]``); or, a context manager, what ``with``
#: hands out, its first.
MAPPING, COLLECTION, RECORD, SIGNATURE, CONTEXT = (
    "mapping",
    "collection",
    "record",
    "signature",
    "context",
)


class Container(NamedTuple):
    """A container class, by what its value holds (:data:`MAPPING`, :data:`COLLECTION`, :data:`RECORD`,
    :data:`SIGNATURE`, :data:`CONTEXT`).

    *builtin* is the builtin or standard class a value of it is (``Dict`` a ``dict``), ``""`` for an abstract one
    (``Mapping``, ``Iterable``) -- a call of a name that is its own *builtin* makes one, empty when handed nothing;
    *module* the module the name comes from, ``""`` for a builtin; *ordered* whether its elements sit at positions and
    ``+`` joins two (``list``, ``tuple``, ``Sequence``); *generator* whether a generator function is declared to return
    it (``Iterator[Y]``, a ``contextmanager``'s too)."""

    holds: str
    builtin: str = ""
    module: str = ""
    ordered: bool = False
    generator: bool = False


#: The builtin, ``typing`` and ``collections`` containers, by their names.  ``collections.abc``'s abstract ones are
#: ``typing``'s names.
CONTAINERS: dict[str, Container] = {
    "dict": Container(MAPPING, "dict"),
    "Dict": Container(MAPPING, "dict", "typing"),
    "DefaultDict": Container(MAPPING, "defaultdict", "typing"),
    "Mapping": Container(MAPPING, "", "typing"),
    "MutableMapping": Container(MAPPING, "", "typing"),
    "defaultdict": Container(MAPPING, "defaultdict", "collections"),
    "OrderedDict": Container(MAPPING, "OrderedDict", "collections"),
    "Counter": Container(MAPPING, "Counter", "collections"),
    "list": Container(COLLECTION, "list", ordered=True),
    "List": Container(COLLECTION, "list", "typing", ordered=True),
    "Sequence": Container(COLLECTION, "", "typing", ordered=True),
    "deque": Container(COLLECTION, "deque", "collections", ordered=True),
    "set": Container(COLLECTION, "set"),
    "Set": Container(COLLECTION, "set", "typing"),
    "frozenset": Container(COLLECTION, "frozenset"),
    "FrozenSet": Container(COLLECTION, "frozenset", "typing"),
    "Collection": Container(COLLECTION, "", "typing"),
    "Iterable": Container(COLLECTION, "", "typing", generator=True),
    "Iterator": Container(COLLECTION, "", "typing", generator=True),
    "Generator": Container(COLLECTION, "", "typing", generator=True),
    "AsyncIterable": Container(COLLECTION, "", "typing", generator=True),
    "AsyncIterator": Container(COLLECTION, "", "typing", generator=True),
    "AsyncGenerator": Container(COLLECTION, "", "typing", generator=True),
    "tuple": Container(RECORD, "tuple", ordered=True),
    "Tuple": Container(RECORD, "tuple", "typing", ordered=True),
    "Callable": Container(SIGNATURE, "", "typing"),
    "ContextManager": Container(CONTEXT, "", "typing"),
    "AbstractContextManager": Container(CONTEXT, "", "contextlib"),
}


def containers(*holds: str) -> frozenset[str]:
    """The names of :data:`CONTAINERS` holding as one of *holds* says."""
    return frozenset(name for name, one in CONTAINERS.items() if one.holds in holds)


#: The names whose call makes one of them, empty when handed nothing: ``dict()``, ``defaultdict(list)``.
CONTAINER_MAKERS = frozenset(
    name for name, one in CONTAINERS.items() if one.builtin == name
)

#: The methods of containers outside the corpus, by ``(module, class)``, then by name, as :data:`BUILTIN_METHODS` says
#: a builtin's: what each holds (:data:`COLLECTION`, :data:`MAPPING`) and, a call of the class making one empty, what
#: its methods put and take.  pandacommon's ``WeightedLists`` holds lists under weights: ``add(weight, list_data)``
#: puts list_data's elements, ``pop()`` takes one of them, or ``None`` where it holds none (add_main's
#: ``one_jor = self.job_output_reports.pop()``, ``if not one_jor: break``).
LIBRARY_CONTAINERS: dict[tuple[str, str], str] = {
    ("pandacommon.pandautils.thread_utils", "WeightedLists"): COLLECTION,
}
LIBRARY_METHODS: dict[tuple[str, str], dict[str, Method]] = {
    ("pandacommon.pandautils.thread_utils", "WeightedLists"): {
        "add": Method((Put(1, ELEMENTS),), True),
        "pop": _changing(Give(AT, none=True)),
    },
}


def library_method(classes: Optional[frozenset[tuple[str, str]]], name: str) -> Optional[Method]:
    """What the method *name* of an object of one of *classes* (``(module, class)``, outside the corpus) does, where
    :data:`LIBRARY_METHODS` says it for each of them; ``None`` otherwise."""
    if not classes:
        return None
    found = [LIBRARY_METHODS.get(one, {}).get(name) for one in sorted(classes)]
    methods = [one for one in found if one is not None]
    return _together(methods) if len(methods) == len(found) else None

#: A logger's methods writing one line to its file at a level of their own, by their names -> that level, as the line
#: spells it lower-cased: ``exception`` writes at ``error`` (the traceback too), ``warn`` is ``warning``'s old name.
LOG_LEVELS: dict[str, str] = {
    "debug": "debug",
    "info": "info",
    "warning": "warning",
    "warn": "warning",
    "error": "error",
    "exception": "error",
    "critical": "critical",
}
#: A logger's methods, by their names: a call of one writes a line, or keeps one to write later, and keeps nothing it
#: is handed (:data:`ASSUMPTIONS` ``logger_keeps_nothing``).  Beside :data:`LOG_LEVELS`': ``log``, ``logging.Logger``'s,
#: whose level is its first argument and the line its second; ``sendMsg``, ``MsgWrapper``'s and ``LogWrapper``'s,
#: which sends the line to the HTTP logger, not the file; ``keepMsg``, theirs too, which keeps it and writes nothing.
LOG_METHODS = frozenset(LOG_LEVELS) | {"log", "sendMsg", "keepMsg"}


#: A logger maker's mark when it is given none, or ``None``: the time the logger is made, or no mark.
STAMP, NO_MARK = "stamp", ""


class Mark(NamedTuple):
    """Where a logger maker takes the mark it writes on each line: the argument at *position* or *keyword*; *absent*
    what it marks lines with when given neither, *none* when given ``None`` (:data:`STAMP` or :data:`NO_MARK`)."""

    position: int
    keyword: str
    absent: str
    none: str


class LoggerMaker(NamedTuple):
    """What a call making a logger does: *logger* the position of the logger it writes through, ``None`` where its
    body says (``create_tagged_logger``'s ``self._log_stream``) or it opens a file; *mark* where it takes each line's
    mark, ``None`` for none; *opens* whether it opens PandaLogger's file of the name it is handed first."""

    logger: Optional[int]
    mark: Optional[Mark]
    opens: bool = False


#: The calls making a logger, by their names: what they are handed is a log line's -- a mark, a name, a logger -- and
#: the logger holds none of it as a value.  ``LogWrapper`` and ``make_logger`` are pandacommon's, ``MsgWrapper`` JEDI's,
#: ``create_tagged_logger`` the database proxy's; ``getLogger`` is ``PandaLogger``'s and ``logging``'s alike.
LOGGER_MAKERS: dict[str, LoggerMaker] = {
    # LogWrapper(log, prefix="", ...): a prefix of None is the time.
    "LogWrapper": LoggerMaker(0, Mark(1, "prefix", NO_MARK, STAMP)),
    # MsgWrapper(logger, token=None, ...): "<time>" for none.
    "MsgWrapper": LoggerMaker(0, Mark(1, "token", STAMP, STAMP)),
    # make_logger(tmp_log, token=None, ...): "method <token>", "method :" for none.
    "make_logger": LoggerMaker(0, Mark(1, "token", NO_MARK, NO_MARK)),
    # DBProxy.create_tagged_logger(comment, tag=None): "method < tag >", the time for none.
    "create_tagged_logger": LoggerMaker(None, Mark(1, "tag", STAMP, STAMP)),
    # PandaLogger().getLogger(name) opens "<logdir>/panda-<name>.log"; setup_logger(name) too, its caller's module's
    # name for none.
    "getLogger": LoggerMaker(None, None, opens=True),
    "setup_logger": LoggerMaker(None, None, opens=True),
}

#: The classes PanDA's proxies talk to the database through (``pandaserver/taskbuffer``'s wrappers of the driver): a
#: call on one goes only to the database.
DRIVER_CLASSES = frozenset(
    {"WrappedCursor", "WrappedOracleConn", "WrappedPostgresConn"}
)
#: The names a cursor and a connection are held under, a field or a local, read where the class cannot be: a call on
#: either goes only to the database; a value a cursor hands back is a statement's rows, a connection's none.
CURSOR_NAMES, CONNECTION_NAMES = frozenset({"cur"}), frozenset({"conn"})
#: The names the task buffer is held under: what a call on it hands back comes from the database.
TASK_BUFFER_NAMES = frozenset({"taskBufferIF", "taskBuffer"})

#: What a call gives of a statement's rows: one row, or the rows.
ROW, ROWS = "row", "rows"


class Rows(NamedTuple):
    """What a call gives of the rows of the statement run: *gives* :data:`ROW` or :data:`ROWS`, at position *at* of
    what it hands back, ``None`` for the whole of it (``querySQLS``'s ``(status, rows)`` holds them at 1)."""

    gives: str
    at: Optional[int] = None


class Run(NamedTuple):
    """A call running the statement it is handed: *many*, its binds a list of maps, one per row; *rows*, what it hands
    back of the rows, ``None`` where they are fetched (:data:`FETCHES`)."""

    many: bool = False
    rows: Optional[Rows] = None


#: The cursor's methods running a statement, by their names: the driver's, never a function of the corpus so named.
CURSOR_RUNS: dict[str, Run] = {"execute": Run(), "executemany": Run(many=True)}
#: The task buffer's, said where no corpus is read; a corpus says its own (:func:`bamboo.codemap.panda.sql.runners`).
TASK_BUFFER_RUNS: dict[str, Run] = {
    "querySQL": Run(rows=Rows(ROWS)),
    "querySQLS": Run(rows=Rows(ROWS, 1)),
}
#: The cursor's methods handing back the rows of the statement it ran: ``self.cur.execute(sql, varMap)`` binds
#: nothing at the call, ``res = self.cur.fetchall()`` the rows.
FETCHES: dict[str, Rows] = {
    "fetchone": Rows(ROW),
    "fetchall": Rows(ROWS),
    "fetchmany": Rows(ROWS),
}
#: The cursor's count of the rows its statement ran on.
ROW_COUNT = "rowcount"

#: The standard library's functions that make a value of JSON's out of text, whatever they are handed -- a dict, a
#: list, a str, an int, a float, a bool or None, and each value inside one of those --, by ``(module, name)``; and the
#: keywords that hand them a function making other values, ``object_hook`` and the like.
JSON_MAKERS = frozenset({("json", "loads"), ("json", "load")})
JSON_HOOKS = frozenset({"object_hook", "object_pairs_hook", "cls", "parse_float", "parse_int", "parse_constant"})

#: The standard library's classes whose ``put()`` hands a value to whoever ``get()``s it -- another thread, another
#: process, another task -- by ``(module, name)``, and their methods putting and getting it.
QUEUES = frozenset(
    {
        ("queue", "Queue"),
        ("queue", "LifoQueue"),
        ("queue", "PriorityQueue"),
        ("queue", "SimpleQueue"),
        ("multiprocessing", "Queue"),
        ("multiprocessing", "JoinableQueue"),
        ("multiprocessing", "SimpleQueue"),
        ("asyncio", "Queue"),
        ("asyncio", "LifoQueue"),
        ("asyncio", "PriorityQueue"),
    }
)
QUEUE_PUTS, QUEUE_GETS = (
    frozenset({"put", "put_nowait"}),
    frozenset({"get", "get_nowait"}),
)
#: The standard library's classes whose ``start()`` has the object's ``run`` called on a new thread, or in a new
#: process, and returns -- Python's rule, as ``C(...)`` runs ``C.__init__`` -- and whose ``join()`` waits for it, by
#: ``(module, name)``.  ``pandacommon``'s ``GenericThread`` is one too, a class of the corpus built on
#: ``threading.Thread``.
STARTERS = frozenset({("threading", "Thread"), ("multiprocessing", "Process")})
#: The standard library's classes whose object holds a function it is handed only to call it, on a thread or in a
#: process -- ``Thread(target=f)``, ``Timer(interval, f)``, ``Process(target=f)`` --: their methods hand back nothing
#: of it, and the call of the function is the construction's (a callable handed is taken as called).
RUNNERS = STARTERS | {("threading", "Timer")}
START, RUN, JOIN = "start", "run", "join"
#: The library's calls sending a process a signal (:class:`~bamboo.codemap.models.ProcessKill`): ``os.kill(pid, sig)``
#: and ``os.killpg(pgid, sig)`` -> the position of the signal; and the methods of a process object sending one, on the
#: classes the standard library and psutil hold a process in -> the signal each sends, ``None`` for the one it is
#: handed (``send_signal(sig)``): ``terminate()`` SIGTERM, ``kill()`` SIGKILL, as each documents them.
KILL_FUNCTIONS = {("os", "kill"): 1, ("os", "killpg"): 1}
PSUTIL_PROCESS = ("psutil", "Process")
PROCESS_CLASSES = frozenset({("multiprocessing", "Process"), ("subprocess", "Popen"), PSUTIL_PROCESS})
KILL_METHODS = {"send_signal": None, "terminate": "signal.SIGTERM", "kill": "signal.SIGKILL"}
#: The calls naming the process itself or its group (:attr:`~bamboo.codemap.models.ProcessKill.own`).
OWN_PROCESS = frozenset({("os", "getpid"), ("os", "getpgrp")})
#: ``signal.signal(sig, handler)``: sets *handler* to run when the process gets *sig*.
SIGNAL_SETTER = ("signal", "signal")

#: The ``copy`` module's functions -> the method a class defines to be copied some other way: ``copy.copy(x)`` is an
#: object of ``x``'s class -- typeshed states ``def copy(x: _T) -> _T`` -- unless that class defines the hook, and
#: then it is what the hook returns.
COPIES = {("copy", "copy"): "__copy__", ("copy", "deepcopy"): "__deepcopy__"}
#: Calls reading a value again out of a text -- a column's content parsed or decoded, a value of its own: ``json``'s
#: and ``pickle``'s ``loads`` / ``load``, ``ast.literal_eval``, ``yaml.safe_load``, ``base64.b64decode``,
#: ``bytes.decode``, ``urllib.parse.unquote``, ``datetime``'s ``fromisoformat`` / ``strptime``; by their names.
READ_AGAIN = frozenset(
    {
        "loads",
        "load",
        "literal_eval",
        "safe_load",
        "b64decode",
        "decode",
        "unquote",
        "fromisoformat",
        "strptime",
    }
)
#: A call writing a value out whole, every part of it read, as a builtin's text of it does (:data:`TEXT`):
#: ``json.dumps``.
SERIALIZING = "dumps"
#: Modules computing a number from what they are handed, as a builtin does (:data:`COMPUTED`).
COMPUTING_MODULES = frozenset({"math", "statistics", "numpy", "np"})
#: Iterator helpers outside the corpus (``itertools``'; ``pandacommon``'s ``batched``, read so: :data:`READ_OUTSIDE`)
#: whose value is made of the first argument's elements -- in chunks (``batched(items, chunk_size)``), or as they come
#: (``islice``) -- and, for ``chain``, of every argument's; a count handed beside them makes nothing.
CHUNKING, SLICING, CHAINING = (
    frozenset({"batched"}),
    frozenset({"islice"}),
    frozenset({"chain"}),
)
#: The exception classes a handler catching every exception names: ``except Exception``.
CATCH_ALL = frozenset({"Exception", "BaseException"})
#: Definitions the corpus holds that are read by the facts stated here, as they were read when the corpus did not hold
#: them, ``module.name`` or ``module.Class.method``: pandacommon's ``pandautils``, in the corpus for the classes the
#: corpus's specs are built on (``SpecBase``).  A call landing on one is a call outside the corpus -- ``naive_utcnow``
#: the clock (:data:`TIME`), ``batched`` (:data:`CHUNKING`), the IN-list helper the SQL reading spells binds by --; a
#: class is a class outside it, its methods with it (``WeightedLists``, :data:`LIBRARY_CONTAINERS`); a method keeps
#: what it is handed, as a library's does (``dc_req_spec.pack(row)`` fills ``dc_req_spec``).  Their bodies say less:
#: ``naive_utcnow`` returns ``aware_utcnow().replace(tzinfo=None)``, ``pack`` sets each attribute through a method of
#: its own.
READ_OUTSIDE = frozenset(
    {
        "pandacommon.pandautils.PandaUtils.naive_utcnow",
        "pandacommon.pandautils.PandaUtils.batched",
        "pandacommon.pandautils.PandaUtils.get_sql_IN_bind_variables",
        "pandacommon.pandautils.thread_utils.WeightedLists",
        "pandacommon.pandautils.base.SpecBase.pack",
    }
)
#: The files of a package the corpus reads only in part, by package.  The pin holds panda-common's whole package, so
#: the code run from the pin imports it; of it the corpus reads ``pandautils``' ``base``, ``PandaUtils``,
#: ``thread_utils`` and ``net_utils`` and the package files above them.  It walks past the other files, as though the
#: pin did not hold them (:func:`bamboo.codemap.calls.left_out`), and reads the logger, broker and configuration
#: modules they define as outside, as before the package was in the corpus (:func:`bamboo.codemap.calls.read_outside`).
PACKAGE_FILES: dict[str, frozenset[str]] = {
    "pandacommon": frozenset(
        {
            "pandacommon/__init__.py",
            "pandacommon/pandautils/__init__.py",
            "pandacommon/pandautils/base.py",
            "pandacommon/pandautils/PandaUtils.py",
            "pandacommon/pandautils/thread_utils.py",
            "pandacommon/pandautils/net_utils.py",
        }
    ),
}

#: The dunders each operator calls: what ``a * b`` is, where a class of the corpus defines one.
OPERATOR_DUNDERS: dict[type, tuple[str, ...]] = {
    op: (f"__{name}__", f"__r{name}__", f"__i{name}__")
    for op, name in (
        (ast.Add, "add"), (ast.Sub, "sub"), (ast.Mult, "mul"), (ast.MatMult, "matmul"), (ast.Div, "truediv"),
        (ast.FloorDiv, "floordiv"), (ast.Mod, "mod"), (ast.Pow, "pow"), (ast.LShift, "lshift"),
        (ast.RShift, "rshift"), (ast.BitAnd, "and"), (ast.BitXor, "xor"), (ast.BitOr, "or"),
    )
} | {ast.USub: ("__neg__",), ast.UAdd: ("__pos__",), ast.Invert: ("__invert__",)}  # fmt: skip

#: The dunders Python runs with no call naming them -- ``with``, ``for``, ``in``, ``x[k]``, ``str(x)``, an operator,
#: comparing, hashing, pickling and copying (:data:`bamboo.codemap.reach.IMPLICIT_DUNDERS` says what the walk takes
#: of them).
IMPLICIT_DUNDERS = frozenset(
    {
        "__enter__", "__exit__", "__aenter__", "__aexit__", "__iter__", "__next__", "__aiter__", "__anext__",
        "__getitem__", "__setitem__", "__delitem__", "__contains__", "__len__", "__bool__", "__eq__", "__ne__",
        "__lt__", "__le__", "__gt__", "__ge__", "__hash__", "__str__", "__repr__", "__format__", "__del__",
        "__call__", "__getattr__", "__getattribute__", "__setattr__", "__delattr__", "__reduce__",
        "__reduce_ex__", "__getstate__", "__setstate__", "__copy__", "__deepcopy__", "__new__", "__post_init__",
        "__await__", "__index__", "__int__", "__float__", "__init_subclass__",
    }
    | {name for names in OPERATOR_DUNDERS.values() for name in names}
)  # fmt: skip

#: The systems PanDA reads through an object of its own as well as through a client's package: the names
#: :data:`OTHER_SYSTEMS` and the interfaces below give them.
DDM, CRIC = "DDM / Rucio", "CRIC site declaration"

#: The other systems PanDA is a client of -> the packages it reaches each through.  What a client's method is handed
#: goes to that system: another run's input, not this run's (reach's premise ``cross_run_not_reach``).  Not the
#: database's drivers (the driver rule says where those go), not a library that works on what it is handed here
#: (``numpy``, ``yaml``, ``snakemake``), not a server the corpus runs (``fastmcp``, ``uvicorn``).  A package is a
#: module's name or the start of one: ``pandacommon.pandamsgbkr`` is the broker's, ``pandacommon.pandalogger`` not.
#: :data:`bamboo.codemap.panda.provenance.OUTSIDE_PACKAGES` reads this table.
OTHER_SYSTEMS: dict[str, tuple[str, ...]] = {
    DDM: ("rucio",),
    "iDDS": ("idds",),
    "message broker": ("pandacommon.pandamsgbkr",),
    "Kafka": ("pandacommon.kafkapublisher",),
    "PanDA's API": ("pandaclient",),
    "HTTP": ("requests", "urllib3", "httpx"),
    "mail": ("smtplib",),
}


def other_system(module: str) -> Optional[str]:
    """The system of :data:`OTHER_SYSTEMS` whose package *module* is in, or ``None``."""
    for system, packages in OTHER_SYSTEMS.items():
        if any(
            module == package or module.startswith(f"{package}.")
            for package in packages
        ):
            return system
    return None


#: What a call changes beside PanDA's tables (:func:`change`): a file, a process, another system.
CHANGE_FILE, CHANGE_PROCESS, CHANGE_SYSTEM = "file", "process", "system"
#: The standard library's functions and classes making, changing or removing a file, by ``(module, name)``.
FILE_CHANGES = frozenset(
    {
        ("os", name)
        for name in (
            "remove",
            "unlink",
            "rename",
            "renames",
            "replace",
            "utime",
            "makedirs",
            "mkdir",
            "rmdir",
            "removedirs",
            "chmod",
            "chown",
            "symlink",
            "link",
            "truncate",
        )
    }
    | {
        ("shutil", name)
        for name in (
            "copy",
            "copy2",
            "copyfile",
            "copytree",
            "copyfileobj",
            "move",
            "rmtree",
        )
    }
    | {
        ("tempfile", name)
        for name in (
            "mkstemp",
            "mkdtemp",
            "NamedTemporaryFile",
            "TemporaryFile",
            "TemporaryDirectory",
        )
    }
)
#: ``pathlib``'s path classes, and their methods changing the file a path names.
PATH_CLASSES = frozenset({("pathlib", "Path"), ("pathlib", "PosixPath")})
PATH_CHANGES = frozenset(
    {
        "write_text",
        "write_bytes",
        "unlink",
        "touch",
        "mkdir",
        "rename",
        "replace",
        "rmdir",
        "symlink_to",
        "chmod",
    }
)
#: The standard library's functions and classes starting another process, or signalling one.
PROCESS_STARTS = frozenset(
    {
        ("subprocess", name)
        for name in (
            "run",
            "Popen",
            "call",
            "check_call",
            "check_output",
            "getoutput",
            "getstatusoutput",
        )
    }
    | {
        ("os", name)
        for name in (
            "system",
            "popen",
            "kill",
            "killpg",
            "fork",
            "execv",
            "execve",
            "execvp",
            "execvpe",
            "spawnv",
        )
    }
)
#: The letters of a mode that let ``open`` change the file: write, append, create, update.
CHANGING_MODES = frozenset("wax+")


def change(
    types: Types, file: str, func: ast.AST, call: ast.Call
) -> Optional[tuple[str, str, str]]:
    """``(kind, system, callee)`` where *call*, made in *func*, changes something beside PanDA's tables; ``None`` for
    any other call.

    Read off the imports (:meth:`calls.Types.library_class`, :meth:`calls.Types.library_classes`): a file
    (:data:`FILE_CHANGES`, a path's :data:`PATH_CHANGES`; the builtin ``open`` or a library's -- ``gzip``'s,
    ``tarfile``'s -- with a mode holding one of :data:`CHANGING_MODES`, or one not read), a process
    (:data:`PROCESS_STARTS`), or another system: a function, a class or an object's method of a package
    :data:`OTHER_SYSTEMS` names, the system its *system* -- Rucio's ``Client`` built, the broker's ``send``.  Not a
    call whose value is raised: an exception made reaches no system (``raise CannotAuthenticate(...)``).  A call on
    an object whose class is not said is not read here: it is the reach record's hole.
    """
    if isinstance(getattr(call, "parent", None), ast.Raise):
        return None
    called = call.func
    if (
        isinstance(called, ast.Name)
        and called.id == "open"
        and called.id not in types.imports(file)
    ):
        return _opened(call, "open")
    held = types.library_class(file, called)
    if held is not None and held[0].split(".")[0] not in types.roots:
        module, name = held
        if name == "open":
            return _opened(call, f"{module}.open")
        if (module, name) in FILE_CHANGES:
            return CHANGE_FILE, "", f"{module}.{name}"
        if (module, name) in PROCESS_STARTS:
            return CHANGE_PROCESS, "", f"{module}.{name}"
        system = other_system(module)
        return (
            (CHANGE_SYSTEM, system, f"{module}.{name}") if system is not None else None
        )
    if not isinstance(called, ast.Attribute):
        return None
    classes = types.library_classes(file, func, called.value) or frozenset()
    for module, name in sorted(classes):
        if (module, name) in PATH_CLASSES and called.attr in PATH_CHANGES:
            return CHANGE_FILE, "", f"{module}.{name}.{called.attr}"
        system = other_system(module)
        if system is not None:
            return CHANGE_SYSTEM, system, f"{module}.{name}.{called.attr}"
    return None


def _opened(call: ast.Call, callee: str) -> Optional[tuple[str, str, str]]:
    """:func:`change` for an ``open``: its mode, the second argument or ``mode=``, ``"r"`` where it is not given."""
    mode = (
        call.args[1]
        if len(call.args) > 1
        else next((one.value for one in call.keywords if one.arg == "mode"), None)
    )
    if mode is None:
        return None
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return CHANGE_FILE, "", f"{callee} (a mode not read)"
    return (
        (CHANGE_FILE, "", f"{callee} {mode.value!r}")
        if set(mode.value) & CHANGING_MODES
        else None
    )


#: A class of the corpus that is another system's interface, by the file declaring it -> that system: what a call on
#: one hands back is the system's (:data:`bamboo.codemap.panda.provenance.INTERFACE_CLASSES` says how the walk reads
#: it).  ``rucioAPI = RucioAPI()`` at the foot of ``ddm.py`` is imported by name everywhere the server registers,
#: attaches or erases a dataset; :data:`EXTERNAL_INTERFACES`' ``ddmIF`` is JEDI's, the server's never had a name.
INTERFACE_CLASSES = {
    "pandaserver/brokerage/SiteMapper.py::SiteMapper": CRIC,
    "pandaserver/dataservice/ddm.py::RucioAPI": DDM,
}
#: ``self.<attribute>`` -> the system on the other side of it: the spelling, kept where the class cannot be read yet.
#: JEDI builds its ``self.siteMapper`` from ``self.taskBufferIF.get_site_mapper()``, and that interface forwards every
#: call through ``__getattr__ -> Any``, so no declaration says what comes back; ``siteMapper`` stays here until PanDA
#: states it, and ``ddmIF`` until DDM's classes are read the same way.
EXTERNAL_INTERFACES = {"ddmIF": DDM, "siteMapper": CRIC}
#: The task buffer's facades -> the attribute each borrows a proxy from, and the proxy class whose methods run the
#: statements: each method of ``TaskBuffer`` and ``JediTaskBuffer`` borrows a connection from ``self.proxyPool`` and
#: calls methods on it.  The JEDI facade's pool hands out ``JediDBProxy``, a subclass that adds nothing a facade calls.
FACADES = {
    "pandaserver/taskbuffer/TaskBuffer.py::TaskBuffer": (
        "proxyPool",
        "pandaserver/taskbuffer/OraDBProxy.py::DBProxy",
    ),
    "pandajedi/jedicore/JediTaskBuffer.py::JediTaskBuffer": (
        "proxyPool",
        "pandajedi/jedicore/JediDBProxy.py::DBProxy",
    ),
}
#: The far ends of PanDA's one-to-one forwarders -> their near ends.  A near end stands in for an object in another
#: process or thread: a method looked up on it sends its name, and the far end calls the method of that name on the
#: object it stands for.  Only the near end sends a name, so each call at a far end is a call the near end made, which
#: the reach record holds there (an edge by the declared class, or a hole by the name): the far end is no way into a
#: function of its own (:class:`bamboo.codemap.models.EnteredFrom`).  ``ConBridge`` sends ``self.name`` only from
#: ``bridge_masterMethod.__call__``, its other sends being the child's answers; ``TaskBufferMethod`` sends its
#: ``methodName``; ``CommandObject`` is built only by ``MethodClass``.
FORWARDERS = {
    "pandaserver/taskbuffer/ConBridge.py::ConBridge.bridge_run": (
        "pandaserver/taskbuffer/ConBridge.py::ConBridge.__getattribute__"
    ),
    "pandaserver/taskbuffer/TaskBufferInterface.py::TaskBufferInterface.thread_run": (
        "pandaserver/taskbuffer/TaskBufferInterface.py::TaskBufferInterfaceChild.__getattr__"
    ),
    "pandajedi/jedicore/Interaction.py::CommandReceiveInterface.start": (
        "pandajedi/jedicore/Interaction.py::CommandSendInterface.__getattr__"
    ),
}
#: What a ``getattr`` with a name read at run time takes off a module, where the code says it: ``(the function
#: holding it, the module's name there)`` -> ``(kind, what)``.  A plugin loader imports a module the configuration
#: names and takes a class off it; what the class can be is in the code, not in the configuration:
#:
#: - :data:`TAKES_TYPE_PARAMETER`: a subclass of each class the corpus binds the generic's type parameter to --
#:   ``FactoryBase(Generic[T])``, and ``TaskRefiner(JediKnight, FactoryBase[TaskRefinerBase])`` and the like;
#: - :data:`TAKES_SUBCLASSES`: a subclass of the class named -- Interaction's launcher builds the receiving end of a
#:   forwarder (:data:`FORWARDERS`) with its channel and starts it;
#: - :data:`TAKES_CLASSES`: a class, any -- the server's ``g_pluginMap`` is declared
#:   ``dict[str, dict[str, type[Any]]]``;
#: - :data:`TAKES_NAMED_IN`: a class the table named writes -- ``PLUGIN_RAW_MAP``'s ``(module, class)`` pairs;
#: - :data:`TAKES_ENDPOINTS`: an endpoint's function -- the API modules ``module_mapping`` and the MCP server's
#:   ``endpoints_to_expose`` name.
#:
#: A name listed here holds a module whatever its bindings say (``module_mapping(...)["module"]``).
TAKES_TYPE_PARAMETER, TAKES_SUBCLASSES, TAKES_CLASSES = "type_parameter", "subclasses", "classes"
TAKES_NAMED_IN, TAKES_ENDPOINTS = "named_in", "endpoints"
MODULE_TAKES = {
    ("pandajedi/jedicore/FactoryBase.py::FactoryBase.initializeMods", "mod"): (TAKES_TYPE_PARAMETER, "FactoryBase"),
    ("pandajedi/jedicore/Interaction.py::CommandSendInterface.launcher", "mod"): (
        TAKES_SUBCLASSES,
        "pandajedi/jedicore/Interaction.py::CommandReceiveInterface",
    ),
    ("pandaserver/config/panda_config.py::parsePluginConf", "mod"): (TAKES_CLASSES, ""),
    ("pandaserver/workflow/workflow_core.py::_get_flavor_plugin_class_map", "module"): (
        TAKES_NAMED_IN,
        "pandaserver/workflow/workflow_core.py::PLUGIN_RAW_MAP",
    ),
    ("pandaserver/server/panda.py::application", "module"): (TAKES_ENDPOINTS, ""),
    ("pandaserver/pandamcp/mcp_main.py::<module>", "api_module"): (TAKES_ENDPOINTS, ""),
}
#: The spec methods that set every column from a row the database returned.  Declared rather than read: that ``pack``
#: is handed a row is PanDA's convention, and nothing in its body says where its values came from.
ROW_READ = ("pack",)
#: Class-level names a spec uses to say which database columns it holds.  Read together because PanDA uses all three,
#: and which one a class picks is a matter of when it was written rather than of what it means.
SPEC_DECLARATION_NAMES = frozenset(
    {"attributes", "_attributes", "attributes_with_types"}
)


#: The assumptions a reading by this module rests on, as reach's are said (:data:`bamboo.codemap.reach.ASSUMPTIONS`).
ASSUMPTIONS: dict[str, str] = {
    "builtin_by_name": (
        "A method whose receiver's class cannot be said -- or a value a call outside the corpus made -- is the "
        "builtin container's of its name."
    ),
    "other_systems_keep_nothing": (
        "A method of another system's client (OTHER_SYSTEMS: its class, or the base outside the corpus a class of the "
        "corpus is built on, is in one of its packages) hands what it is given to that system and keeps nothing of it."
    ),
    "library_keeps_what_it_is_handed": (
        "A method of an object whose class is outside the corpus, or is built on a base outside it that supplies the "
        "method, keeps all it is handed in that object."
    ),
    "library_sets_no_corpus_attribute": (
        "A function or method outside the corpus, and a builtin class built, stores no attribute of an object of the "
        "corpus it is handed: it may keep it, read it or call what it is handed (bamboo.codemap.panda.changes)."
    ),
    "library_changes_no_item": (
        "A function or method outside the corpus changes no item or attribute of a value it is handed or called on, "
        "but for the builtin containers' methods that do (BUILTIN_METHODS): json.dumps, copy.deepcopy and str read "
        "it (bamboo.codemap.panda.changes.object_changes)."
    ),
    "library_runs_alike": (
        "A function or class of RUNS_ALIKE, and a method of VALUE_METHODS on what one makes, gives the same value for "
        "the same arguments on any machine at any time and changes nothing it is handed: a reader may run it with a "
        "run's values and get the run's (bamboo.codemap.panda.runnable)."
    ),
    "logger_keeps_nothing": (
        "A method named as a logger's (debug, info, warning, error, ...) that no definition of the corpus answers for "
        "writes a line and keeps nothing it is handed."
    ),
    "pickle_round_trip": (
        "x.__setstate__(y.__getstate__()) makes x hold what y holds, attribute for attribute: __setstate__ restores "
        "what __getstate__ saved."
    ),
}

#: How :func:`meaning` reads a call (the module's order).
PROTOCOL, DEFINITION, LOGGER, CLIENT, LIBRARY, BUILTIN, ASSUMED, UNKNOWN = (
    "protocol",
    "definition",
    "logger",
    "client",
    "library",
    "builtin",
    "assumed",
    "unknown",
)
#: The protocol :func:`meaning` reads ahead of a body: its ASSUMPTIONS key.
PICKLE_ROUND_TRIP = "pickle_round_trip"


class Meaning(NamedTuple):
    """What a call does, as :func:`meaning` reads it: *kind* the step that answered, *method* the fact for
    :data:`LOGGER`, :data:`CLIENT`, :data:`LIBRARY`, :data:`BUILTIN` and :data:`ASSUMED`, *assumption* the
    :data:`ASSUMPTIONS` key the answer rests on, *copied_from* the ``y`` a :data:`PROTOCOL` copies into the call's
    receiver."""

    kind: str
    method: Optional[Method] = None
    assumption: Optional[str] = None
    copied_from: Optional[ast.expr] = None


_UNKNOWN = Meaning(UNKNOWN)


def by_name(name: str) -> Optional[Method]:
    """The facts of every builtin container's method called *name*, together: ``update`` is ``dict.update``'s and
    ``set.update``'s.  ``None`` where no builtin has one."""
    found = [
        method for (_type, called), method in BUILTIN_METHODS.items() if called == name
    ]
    return _together(found)


def _of_types(names: frozenset[str], name: str) -> Optional[Method]:
    found = [
        BUILTIN_METHODS[(one, name)]
        for one in sorted(names)
        if (one, name) in BUILTIN_METHODS
    ]
    return _together(found)


def _together(found: list[Method]) -> Optional[Method]:
    """Several types' facts of one name as one: every put, a change or a move where one changes or moves, and what
    they hand back where every one hands back the same part -- ``pop`` is one of what it holds for each, at the key a
    dict's is handed."""
    if not found:
        return None
    parts = {
        method.gives.part if method.gives is not None else None for method in found
    }
    gives = None
    only = next(iter(parts)) if len(parts) == 1 else None
    if only is not None:
        gives = Give(
            only,
            next(
                (m.gives.key for m in found if m.gives and m.gives.key is not None),
                None,
            ),
            next(
                (
                    m.gives.default
                    for m in found
                    if m.gives and m.gives.default is not None
                ),
                None,
            ),
            any(m.gives.none for m in found if m.gives),
        )
    return Method(
        tuple(dict.fromkeys(put for method in found for put in method.puts)),
        any(m.changes for m in found),
        gives,
        any(m.moves for m in found),
    )


#: The builtin container types the table says the methods of.
_TYPES = frozenset(one for one, _name in BUILTIN_METHODS)
#: The builtin types of a value that holds no other object and cannot change -- a text, a number, ``None``: its
#: methods make new values and keep nothing they are handed (``", ".join(names)``, ``"{}".format(job)``).
SCALARS = frozenset({"str", "int", "float", "bool", "bytes", "complex", "NoneType"})


#: The names an annotation spells a value no change in place can touch with: ``int``, ``str | None``,
#: ``Optional[datetime.datetime]`` (:func:`immutable_annotation`).
IMMUTABLE_ANNOTATIONS = frozenset(
    {"int", "str", "float", "bool", "bytes", "complex", "None", "Optional", "Union", "Literal", "typing", "datetime",
     "date", "time", "timedelta", "Decimal", "decimal"}
)


def immutable_annotation(annotation: Optional[ast.expr]) -> bool:
    """Whether *annotation* spells only values no change in place can touch (:data:`IMMUTABLE_ANNOTATIONS`); one
    written as a string is read as what the string holds."""
    if annotation is None:
        return False
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return False
    names: list[str] = []
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.Constant) and node.value is None:
            names.append("None")
        elif isinstance(node, ast.Constant) and not isinstance(node.value, (str, int, float, bool)):
            return False
    return bool(names) and all(one in IMMUTABLE_ANNOTATIONS for one in names)


def builtin_method(type_name: str, name: str) -> Optional[Method]:
    """*type_name*'s method *name*, where a reader knows the builtin type of its receiver; by the name alone
    (:func:`by_name`) where the type is none the table holds."""
    if type_name in _TYPES:
        return _of_types(frozenset({type_name}), name)
    return by_name(name)


def taken(name: str, type_name: Optional[str] = None) -> Optional[Give]:
    """What a builtin container's method *name* hands back of its receiver: *type_name*'s where a reader knows the
    builtin type and the type has the method, every type's of the name together otherwise -- a receiver read as a
    list and handed ``.get`` is not read right, and the name says more than the type there.  ``None`` where no
    builtin's method of the name hands back any."""
    if type_name in _TYPES and (type_name, name) in BUILTIN_METHODS:
        return BUILTIN_METHODS[(type_name, name)].gives
    method = by_name(name)
    return method.gives if method is not None else None


#: The names some builtin container's method puts with, the names some changes its receiver with, and the names
#: some hands back a part of its receiver with.
PUTTING = frozenset(
    called for (_type, called), method in BUILTIN_METHODS.items() if method.puts
)
CHANGING = frozenset(
    called for (_type, called), method in BUILTIN_METHODS.items() if method.changes
)
TAKING = frozenset(
    called
    for (_type, called), method in BUILTIN_METHODS.items()
    if method.gives is not None
)


#: What a builtin function's value holds of what it is handed (:class:`Function`): a new container or iterator of
#: the first argument's elements, one of them, (position, element) pairs of them, tuples of each argument's elements
#: in step, a dict of the first argument's pairs and of the keywords, the second argument's elements the first keeps,
#: what the first makes of each of the second's, the first's attribute the second names; a text of all of the first,
#: the first's number as another type, a value computed from them that holds none of them, what tells only their
#: class, identity or whether they have an attribute, nothing (``None``), the second argument as its class's base.
COPY, ONE, NUMBERED, ZIPPED, DICT, KEPT, MADE, ATTRIBUTE = (
    "copy",
    "one",
    "numbered",
    "zipped",
    "dict",
    "kept",
    "made",
    "attribute",
)
TEXT, NUMBER, COMPUTED, TELLS, NOTHING, BOUND = (
    "text",
    "number",
    "computed",
    "tells",
    "nothing",
    "bound",
)
#: The values holding none of what they are handed: a text, a number, a count or a test of it, nothing.
HOLDING_NONE = frozenset({TEXT, NUMBER, COMPUTED, TELLS, NOTHING})
#: The values holding what they are handed or a part of it, a part a reader follows into the value.
HANDING_ON = frozenset({COPY, ONE, NUMBERED, ZIPPED, DICT, KEPT, MADE, ATTRIBUTE})
#: The values that are one value as another type -- ``str(pandaID)``, ``int(row[0])``: the same value to a reader
#: of what a key or a column holds.
CONVERTING = frozenset({TEXT, NUMBER})

#: What a ``str`` method's value is beside :data:`TEXT` (the receiver changed -- its case, its ends, its parts
#: replaced, padded) and :data:`NUMBER` (where or how often a text is in it), :data:`TELLS` (a test of it): a text
#: joining several values -- the argument's elements by the receiver, the receiver's holes filled --, or the texts
#: cut out of the receiver.
JOINED, PARTS = "joined", "parts"


class TextMethod(NamedTuple):
    """What a ``str`` method's value is (:data:`TEXT`, :data:`JOINED`, :data:`PARTS`, :data:`NUMBER`,
    :data:`TELLS`), and whether it may be handed nothing (*alone*: ``strip()``, ``lower()``)."""

    gives: str
    alone: bool = False


#: The ``str`` methods, by their names; they change nothing (a text is never changed).
TEXT_METHODS: dict[str, TextMethod] = {
    **{name: TextMethod(TEXT, alone=True) for name in (
        "strip", "lstrip", "rstrip", "lower", "upper", "casefold", "capitalize", "swapcase", "title", "expandtabs",
    )},
    **{name: TextMethod(TEXT) for name in (
        "replace", "removeprefix", "removesuffix", "zfill", "center", "ljust", "rjust", "translate",
    )},
    **{name: TextMethod(JOINED) for name in ("join", "format", "format_map")},
    **{name: TextMethod(PARTS, alone=True) for name in ("split", "rsplit", "splitlines")},
    **{name: TextMethod(PARTS) for name in ("partition", "rpartition")},
    **{name: TextMethod(NUMBER) for name in ("count", "find", "rfind", "index", "rindex")},
    **{name: TextMethod(TELLS) for name in ("startswith", "endswith")},
    **{name: TextMethod(TELLS, alone=True) for name in (
        "isalnum", "isalpha", "isascii", "isdecimal", "isdigit", "isidentifier", "islower", "isnumeric",
        "isprintable", "isspace", "istitle", "isupper",
    )},
}  # fmt: skip


def text_methods(*gives: str) -> frozenset[str]:
    """The names of :data:`TEXT_METHODS` whose value is one of *gives*."""
    return frozenset(name for name, one in TEXT_METHODS.items() if one.gives in gives)


#: The library functions whose value is a text, by their names: ``traceback.format_exc()``, the exception being
#: handled, its traceback and message.
LIBRARY_TEXTS = frozenset({"format_exc"})

#: The functions and classes outside the corpus whose value is what they are handed alone -- the same arguments, the
#: same value, on any machine at any time -- and that change nothing they are handed, spelled as the imports spell
#: them (``re.search``, ``datetime.timedelta``); a name ending in ``.`` is each of that module's
#: (:mod:`bamboo.codemap.panda.runnable`; ASSUMPTIONS ``library_runs_alike``).
RUNS_ALIKE = frozenset(
    {
        *("re.", "math.", "itertools.", "operator.", "string.", "collections."),
        *("json.loads", "json.dumps", "copy.copy", "copy.deepcopy", "functools.reduce", "functools.partial"),
        *("datetime.timedelta", "datetime.datetime", "datetime.date", "datetime.time"),
        *("datetime.datetime.strptime", "datetime.datetime.fromisoformat", "datetime.datetime.combine"),
        "datetime.date.fromisoformat",
        *("time.strptime", "time.mktime", "uuid.UUID", "uuid.uuid3", "uuid.uuid5"),
    }
)
#: Those whose value is the time the run read the clock at.  PanDA's own ``naive_utcnow`` is ``pandacommon``'s,
#: read as outside the corpus (:data:`READ_OUTSIDE`).
TIME = frozenset(
    {
        *("datetime.datetime.now", "datetime.datetime.utcnow", "datetime.datetime.today", "datetime.date.today"),
        *("time.time", "time.time_ns", "time.monotonic", "time.monotonic_ns", "time.perf_counter"),
        *("time.gmtime", "time.localtime", "time.ctime", "time.asctime", "time.strftime"),
        "pandacommon.pandautils.PandaUtils.naive_utcnow",
    }
)
#: Of :data:`TIME`, those that read the clock only where they are not handed a time, by the time's position:
#: ``time.gmtime(seconds)`` and ``time.strftime(format, struct)`` make their value of what they are handed.
TIME_UNLESS_HANDED: dict[str, int] = {
    "time.gmtime": 0,
    "time.localtime": 0,
    "time.ctime": 0,
    "time.asctime": 0,
    "time.strftime": 1,
}
#: Those whose value is a draw: another run draws another.
DRAW = frozenset({"random.", "uuid.uuid1", "uuid.uuid4"})
#: Those whose value is the machine's: its name, a process's, the environment's.
MACHINE = frozenset({"socket.", "getpass.", "os.environ", "os.getenv", "os.getpid"})
#: Those whose value is the clock's, a draw, or the machine's: what a reader running it gets is not what the run got.
CLOCK = TIME | DRAW | MACHINE


def run_dependent(name: str, call: Optional[ast.Call] = None) -> str:
    """Which of :data:`TIME`, :data:`DRAW` and :data:`MACHINE` holds *name* -- ``"time"``, ``"draw"``,
    ``"machine"`` -- or ``""``: none does, or *call* hands a :data:`TIME_UNLESS_HANDED` function its time."""
    if listed(name, TIME):
        position = TIME_UNLESS_HANDED.get(name)
        handed = call is not None and position is not None and (len(call.args) > position or bool(call.keywords))
        return "" if handed else "time"
    if listed(name, DRAW):
        return "draw"
    if listed(name, MACHINE):
        return "machine"
    return ""
#: The deployment's configuration objects, as the imports spell them: a value read off one is the deployment's.
CONFIGURATION = frozenset({"pandaserver.config.panda_config", "pandajedi.jediconfig.jedi_config"})
#: The methods, by name, of the values a call of :data:`RUNS_ALIKE` makes -- a match, a pattern, a date, a time span
#: -- and a text's ``encode`` and a bytes' ``decode`` (:data:`TEXT_METHODS` holds a text's that make texts): they
#: change nothing, and their value is what the value and what they are handed say.
VALUE_METHODS = frozenset(
    {
        "encode",
        "decode",
        *("group", "groups", "groupdict", "start", "end", "span"),
        *("search", "match", "fullmatch", "findall", "finditer", "sub", "subn"),
        *("strftime", "isoformat", "date", "time", "timestamp", "total_seconds", "weekday", "isoweekday"),
    }
)


def spelled(types: "Types", file: str, called: ast.expr) -> Optional[str]:
    """*called* spelled through *file*'s imports -- ``datetime.datetime.now`` under ``import datetime``, ``re.search``
    under ``from re import search`` -- or ``None`` where its root is no import."""
    parts: list[str] = []
    while isinstance(called, ast.Attribute):
        parts.append(called.attr)
        called = called.value
    if not isinstance(called, ast.Name):
        return None
    held = types.imports(file).get(called.id)
    if held is None:
        return None
    module, name = held
    return ".".join([module, *([name] if name else []), *reversed(parts)])


def listed(name: str, table: frozenset[str]) -> bool:
    """Whether *table* holds *name*, or a module ``x.`` it is a function of (``re.search`` in ``re.``)."""
    return name in table or any(one.endswith(".") and name.startswith(one) for one in table)


class Function(NamedTuple):
    """What a builtin function does with what it is handed.

    *gives* is what its value holds of it: :data:`COPY` (``list(xs)``, ``sorted(xs)``, ``iter(xs)``), :data:`ONE`
    (one of the first argument's elements; one of the arguments where it is handed several and *default* is none --
    ``max(a, b)``), :data:`NUMBERED` (``enumerate(xs)``), :data:`ZIPPED` (``zip(xs, ys)``), :data:`DICT`
    (``dict(pairs, k=v)``: a mapping's or the (key, value) pairs' and the keywords'), :data:`KEPT` (``filter(f,
    xs)``), :data:`MADE` (``map(f, xs)``), :data:`ATTRIBUTE` (``getattr(x, name)``; ``vars(x)``, every one),
    :data:`TEXT` (``str(x)``), :data:`NUMBER` (``int(x)``), :data:`COMPUTED` (``len(xs)``), :data:`TELLS`
    (``isinstance(x, C)``), :data:`NOTHING` (``print(x)``) or :data:`BOUND` (``super(C, self)``) -- ``None`` where
    it is not said (``open(path)``); *default* the position of an argument the value may be instead (``next(it,
    default)``, ``getattr(x, name, default)``).  *result* is the builtin type of the value, ``""`` for a builtin of
    a type not said (``sum(xs)``), ``None`` where it is not said (``max(xs)``, ``type(x)``: a class, which
    ``type(self)()`` builds).  *calls*: it may call a function it is handed (``map(f, xs)``, ``sorted(xs,
    key=f)``)."""

    gives: Optional[str]
    default: Optional[int] = None
    result: Optional[str] = None
    calls: bool = False


#: The builtin functions this says something of, by name; a builtin not here is said nothing of (``setattr``).
BUILTIN_FUNCTIONS: dict[str, Function] = {
    "list": Function(COPY, result="list"),
    "tuple": Function(COPY, result="tuple"),
    "set": Function(COPY, result="set"),
    "frozenset": Function(COPY, result="frozenset"),
    "sorted": Function(COPY, result="list", calls=True),
    "reversed": Function(COPY, result="iterator"),
    "iter": Function(COPY, result="iterator", calls=True),
    "max": Function(ONE, calls=True),
    "min": Function(ONE, calls=True),
    "next": Function(ONE, 1),
    "enumerate": Function(NUMBERED, result="iterator"),
    "zip": Function(ZIPPED, result="iterator"),
    "dict": Function(DICT, result="dict"),
    "filter": Function(KEPT, result="iterator", calls=True),
    "map": Function(MADE, result="iterator", calls=True),
    "getattr": Function(ATTRIBUTE, 2),
    "vars": Function(ATTRIBUTE, result="dict"),
    "str": Function(TEXT, result="str"),
    "repr": Function(TEXT, result="str"),
    "ascii": Function(TEXT, result="str"),
    "format": Function(TEXT, result="str"),
    "int": Function(NUMBER, result="int"),
    "float": Function(NUMBER, result="float"),
    "len": Function(COMPUTED, result="int"),
    "sum": Function(COMPUTED, result=""),
    "abs": Function(COMPUTED, result=""),
    "round": Function(COMPUTED, result=""),
    "divmod": Function(COMPUTED, result="tuple"),
    "pow": Function(COMPUTED, result=""),
    "any": Function(COMPUTED, result="bool"),
    "all": Function(COMPUTED, result="bool"),
    "bool": Function(COMPUTED, result="bool"),
    "hash": Function(COMPUTED, result="int"),
    "ord": Function(COMPUTED, result="int"),
    "chr": Function(COMPUTED, result="str"),
    "hex": Function(COMPUTED, result="str"),
    "oct": Function(COMPUTED, result="str"),
    "bin": Function(COMPUTED, result="str"),
    "range": Function(COMPUTED, result="range"),
    "dir": Function(COMPUTED, result="list"),
    "bytes": Function(COMPUTED, result="bytes"),
    "isinstance": Function(TELLS, result="bool"),
    "issubclass": Function(TELLS, result="bool"),
    "hasattr": Function(TELLS, result="bool"),
    "callable": Function(TELLS, result="bool"),
    "id": Function(TELLS, result="int"),
    "type": Function(TELLS),
    "print": Function(NOTHING, result="NoneType"),
    "delattr": Function(NOTHING, result="NoneType"),
    "super": Function(BOUND),
    "open": Function(None, result="file"),
    "input": Function(None, result="str"),
}

#: The builtin classes' methods called on the class that do what a builtin function does, by (class, method):
#: ``object.__getattribute__(x, name)`` is ``getattr(x, name)`` past a class's own ``__getattribute__`` (a spec's
#: ``addFile`` reads the job's raw ``PandaID`` so).
BUILTIN_CLASS_FUNCTIONS: dict[tuple[str, str], Function] = {
    ("object", "__getattribute__"): Function(ATTRIBUTE),
}

#: The builtin classes' methods called on the class whose value is keyed by the first argument's elements:
#: ``dict.fromkeys(xs)``, what iterating it -- or ``list()`` of it -- gives one by one.  Its values are not them.
KEYED_BY_ELEMENTS = frozenset({("dict", "fromkeys")})


class Slot(NamedTuple):
    """A builtin class's method read off the class (:func:`builtin_slot`): the builtin's own runs, never a method of
    the corpus of the name.  *instance*: it takes the object it runs on first, as a method of the type does
    (``dict.__setitem__(self, k, v)``, ``object.__getattribute__(self, name)``), not as a class's or a static method
    (``dict.fromkeys(xs)``, ``object.__new__(cls)``); *changes*: it may change that object -- not where it reads
    (:data:`BUILTIN_CLASS_FUNCTIONS`, a method of :data:`BUILTIN_METHODS` that changes nothing)."""

    cls: str
    name: str
    instance: bool
    changes: bool


def builtin_slot(types: "Types", file: str, func: Optional[ast.AST], call: ast.Call) -> Optional[Slot]:
    """The :class:`Slot` *call* runs where it calls a method read off a builtin class no scope binds there
    (:data:`calls.BUILTIN_CLASSES`); ``None`` for any other call.  Which methods take the object is Python's own say:
    a method or a slot of the type (``method_descriptor``, ``wrapper_descriptor``)."""
    import builtins
    import inspect
    import types as python_types

    from bamboo.codemap.calls import BUILTIN_CLASSES

    called = call.func
    if not isinstance(called, ast.Attribute) or not isinstance(called.value, ast.Name):
        return None
    cls, name = called.value.id, called.attr
    if cls not in BUILTIN_CLASSES or (func is not None and not types.is_builtin(file, func, cls)):
        return None
    found = inspect.getattr_static(getattr(builtins, cls), name, None)
    instance = isinstance(found, (python_types.MethodDescriptorType, python_types.WrapperDescriptorType))
    known = BUILTIN_METHODS.get((cls, name))
    reads = (cls, name) in BUILTIN_CLASS_FUNCTIONS or (known is not None and not known.changes)
    return Slot(cls, name, instance, instance and not reads)


def builtin_function(
    types: "Types", file: str, func: ast.AST, call: ast.Call
) -> Optional[Function]:
    """What *call* does where it calls a builtin function by its name -- one no scope binds there
    (:meth:`calls.Types.is_builtin`) -- or a method of a builtin class on the class that does what one does
    (:data:`BUILTIN_CLASS_FUNCTIONS`); ``None`` for any other call, and for a builtin :data:`BUILTIN_FUNCTIONS` does
    not say."""
    called = call.func
    if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
        found = BUILTIN_CLASS_FUNCTIONS.get((called.value.id, called.attr))
        return found if found is not None and types.is_builtin(file, func, called.value.id) else None
    if not isinstance(called, ast.Name) or called.id not in BUILTIN_FUNCTIONS:
        return None
    return (
        BUILTIN_FUNCTIONS[called.id]
        if types.is_builtin(file, func, called.id)
        else None
    )


def builtin_function_at(call: ast.Call) -> Optional[Function]:
    """:func:`builtin_function` where a reader has no :class:`calls.Types` at hand: the scopes read off the call's
    parents (:func:`calls.is_builtin_at`)."""
    from bamboo.codemap.calls import is_builtin_at

    called = call.func
    if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
        found = BUILTIN_CLASS_FUNCTIONS.get((called.value.id, called.attr))
        return found if found is not None and is_builtin_at(call, called.value.id) else None
    if not isinstance(called, ast.Name) or called.id not in BUILTIN_FUNCTIONS:
        return None
    return BUILTIN_FUNCTIONS[called.id] if is_builtin_at(call, called.id) else None


#: How a call writes an attribute by a name it is handed (:class:`NamedWrite`): the builtin function
#: (``setattr(x, n, v)``, ``delattr(x, n)``), the method on the object (``x.__setattr__(n, v)``), read off a class
#: (``object.__setattr__(x, n, v)``, ``C.__setattr__(x, n, v)``), or the next class's past the method's own
#: (``super().__setattr__(n, v)``).
NAMED_BUILTIN, NAMED_BOUND, NAMED_OFF_CLASS, NAMED_SUPER = (
    "builtin",
    "bound",
    "off_class",
    "super",
)


class NamedWrite(NamedTuple):
    """A call setting or deleting an attribute of an object by a name it is handed -- the one reading of every reader
    that asks which attribute a call writes: the field records, the stores of a field, the reach record's stores,
    what may change an object, and a spec's writes by a computed name.

    Which ``__setattr__`` runs is the reader's to say from *form*: the object's class's for :data:`NAMED_BUILTIN` and
    :data:`NAMED_BOUND`, ``object``'s where :data:`NAMED_OFF_CLASS` reads it off ``object`` -- around a spec's own
    ``__setattr__``, which records what changed -- the named class's for another class, and the next class's past
    the method's own for :data:`NAMED_SUPER`.  Whether ``setattr`` is the builtin there is the reader's too
    (:meth:`calls.Types.is_builtin`)."""

    call: ast.Call
    form: str
    #: The object written: the method's first parameter for ``super()`` where the reader names it, else ``None``.
    holder: Optional[ast.expr]
    name: ast.expr
    #: The value set; ``None`` for a delete.
    value: Optional[ast.expr]
    #: Where *name* is among the call's arguments.
    position: int
    #: The class it is read off, for :data:`NAMED_OFF_CLASS` (``object``, ``JobSpec``, ``type(x)``).
    off: Optional[ast.expr] = None

    @property
    def deletes(self) -> bool:
        return self.value is None

    @property
    def around_own(self) -> bool:
        """Whether it runs ``object.__setattr__``, not the one the object's class may define."""
        return isinstance(self.off, ast.Name) and self.off.id == "object"


def named_write(call: ast.AST, me: Optional[str] = None) -> Optional[NamedWrite]:
    """The attribute *call* sets or deletes by a name it is handed (:class:`NamedWrite`), if it is such a call, with
    exactly the arguments the write takes, none spread and no keywords.  *me*, the first parameter of the method the
    call is in, is the object ``super().__setattr__`` writes."""
    if (
        not isinstance(call, ast.Call)
        or call.keywords
        or any(isinstance(one, ast.Starred) for one in call.args)
    ):
        return None
    called, args = call.func, call.args
    if isinstance(called, ast.Name) and called.id in ("setattr", "delattr"):
        sets = called.id == "setattr"
        if len(args) != (3 if sets else 2):
            return None
        return NamedWrite(
            call, NAMED_BUILTIN, args[0], args[1], args[2] if sets else None, 1
        )
    if not isinstance(called, ast.Attribute) or called.attr not in (
        "__setattr__",
        "__delattr__",
    ):
        return None
    sets = called.attr == "__setattr__"
    taken = 2 if sets else 1
    receiver = called.value
    if (
        isinstance(receiver, ast.Call)
        and isinstance(receiver.func, ast.Name)
        and receiver.func.id == "super"
        and not receiver.args
    ):
        if len(args) != taken:
            return None
        holder = ast.Name(id=me, ctx=ast.Load()) if me else None
        return NamedWrite(
            call, NAMED_SUPER, holder, args[0], args[1] if sets else None, 0
        )
    if len(args) == taken + 1:
        # One argument more than the method on an object takes: read off a class, the object handed first.
        return NamedWrite(
            call,
            NAMED_OFF_CLASS,
            args[0],
            args[1],
            args[2] if sets else None,
            1,
            receiver,
        )
    if len(args) == taken:
        return NamedWrite(
            call, NAMED_BOUND, receiver, args[0], args[1] if sets else None, 0
        )
    return None


def picked(function: Function, call: ast.Call) -> tuple[list[ast.expr], list[ast.expr]]:
    """For a :data:`ONE` call: the arguments whose element the value may be, and the arguments it may be itself --
    ``([it], [default])`` for ``next(it, default)``, ``([xs], [])`` for ``max(xs)``, ``([], [a, b])`` for ``max(a,
    b)``, ``([xs], [a])`` for ``max(*xs, a)``."""
    args = [one for one in call.args if not isinstance(one, ast.Starred)]
    starred = [one.value for one in call.args if isinstance(one, ast.Starred)]
    if starred:
        return starred, args
    if function.default is None and len(args) > 1:
        return [], args
    beside = (
        args[function.default : function.default + 1]
        if function.default is not None
        else []
    )
    return args[:1], beside


def builds_nothing(function: Function, call: ast.Call, argument: ast.expr) -> bool:
    """Whether *argument*, handed to the builtin *call*, is neither called by it nor held as it is by its value: a
    class handed so is no constructor run, now or later -- ``isinstance(x, C)``, ``hasattr(C, name)``, ``str(C)``,
    ``getattr(C, name)`` (an attribute of it), ``super(C, self)`` (the object, not the class)."""
    if function.calls or function.gives is None:
        return False
    if function.gives in HOLDING_NONE:
        return True
    positional = [one for one in call.args if not isinstance(one, ast.Starred)]
    if len(positional) != len(call.args) or not any(
        argument is one for one in positional
    ):
        return False
    if function.gives == ATTRIBUTE:
        default = function.default
        return (
            default is None
            or len(positional) <= default
            or argument is not positional[default]
        )
    if function.gives == BOUND:
        return argument is positional[0]
    return False


def unconverted(types: "Types", file: str, func: ast.AST, node: ast.expr) -> ast.expr:
    """*node* without the builtin conversions that hand one value on as another type (:data:`CONVERTING`):
    ``str(pandaID)``, ``int(row[0])``."""
    while (
        isinstance(node, ast.Call)
        and len(node.args) == 1
        and not isinstance(node.args[0], ast.Starred)
        and not node.keywords
        and (function := builtin_function(types, file, func, node)) is not None
        and function.gives in CONVERTING
    ):
        node = node.args[0]
    return node


def round_trip(call: ast.Call) -> Optional[ast.expr]:
    """The ``y`` of ``x.__setstate__(y.__getstate__())``; ``None`` for any other call."""
    func = call.func
    if (
        not isinstance(func, ast.Attribute)
        or func.attr != "__setstate__"
        or len(call.args) != 1
        or call.keywords
    ):
        return None
    state = call.args[0]
    if (
        isinstance(state, ast.Call)
        and isinstance(state.func, ast.Attribute)
        and state.func.attr == "__getstate__"
        and not state.args
        and not state.keywords
    ):
        return state.func.value
    return None


def put_arguments(
    method: Method, call: ast.Call
) -> list[tuple[ast.expr, Put, Optional[ast.expr], Optional[str]]]:
    """``(value, put, key, keyword)`` for each expression *call* hands that *method* puts: *key* the expression a
    :data:`VALUE` is put under, *keyword* the name a keyword's value is put under.

    An expression put whole or merged is not put as its elements too: what holds it whole holds what each of its
    elements holds -- ``update`` by its name is ``dict.update``'s merge and ``set.update``'s elements, and the merge
    says both."""
    positional = [
        one.value if isinstance(one, ast.Starred) else one for one in call.args
    ]
    found: list[tuple[ast.expr, Put, Optional[ast.expr], Optional[str]]] = []
    for put in method.puts:
        if put.argument == EVERY_POSITIONAL:
            found.extend((one, put, None, None) for one in positional)
        elif put.argument == EVERY_KEYWORD:
            found.extend(
                (keyword.value, put, None, keyword.arg)
                for keyword in call.keywords
                if keyword.arg
            )
        elif isinstance(put.argument, int):
            if put.argument < len(positional):
                key = (
                    positional[put.at]
                    if put.at is not None and put.at < len(positional)
                    else None
                )
                found.append((positional[put.argument], put, key, None))
        else:
            found.extend(
                (keyword.value, put, None, keyword.arg)
                for keyword in call.keywords
                if keyword.arg == put.argument
            )
    whole = {
        id(one) for one, put, _key, _keyword in found if put.into in (MERGE, WHOLE)
    }
    return [
        one for one in found if not (one[1].into == ELEMENTS and id(one[0]) in whole)
    ]


def meaning(
    calls: "Calls",
    file: str,
    func: ast.AST,
    call: ast.Call,
    placed: Optional["Placed"] = None,
    bound: tuple = (),
) -> Meaning:
    """What *call*, made in *func* of *file*, does: read in the module's order.  *placed* is where
    :meth:`calls.Calls.callees` places it, where the caller has it already."""
    copied = round_trip(call)
    if copied is not None:
        return Meaning(PROTOCOL, assumption=PICKLE_ROUND_TRIP, copied_from=copied)
    slot = builtin_slot(calls.types, file, func, call)
    if slot is not None:
        # A builtin class's method read off the class (``object.__getattribute__(self, name)``): the builtin's own
        # runs.  One that changes nothing puts nothing anywhere; one that changes the object it is handed first has no
        # receiver a Method could say it of (bamboo.codemap.panda.changes reads it).
        return Meaning(BUILTIN, Method()) if not slot.changes else _UNKNOWN
    from bamboo.codemap.calls import BUILTIN as BUILTIN_CLASS
    from bamboo.codemap.calls import UNPLACED_NO_METHOD

    if placed is None:
        try:
            placed = calls.callees(file, func, call, bound)
        except Exception:  # noqa: BLE001 -- a reading that fails says nothing
            return _UNKNOWN
    if placed.targets:
        return Meaning(DEFINITION)  # a method or a function of the corpus alike
    if not isinstance(call.func, ast.Attribute):
        return _UNKNOWN
    name, receiver, types = call.func.attr, call.func.value, calls.types
    if (
        types.module_named(file, receiver) is not None
        or types.class_named(file, receiver) is not None
        or (isinstance(receiver, ast.Name) and receiver.id in types.imports(file))
    ):
        return _UNKNOWN
    if name in LOG_METHODS:
        return Meaning(LOGGER, Method(), "logger_keeps_nothing")
    try:
        library = types.library_classes(file, func, receiver)
    except Exception:  # noqa: BLE001
        library = None
    if library:
        if all(other_system(module) for module, _name in library):
            return Meaning(CLIENT, Method(), "other_systems_keep_nothing")
        said = library_method(library, name)
        if said is not None:
            return Meaning(LIBRARY, said)
        return Meaning(LIBRARY, KEEPS_ALL, "library_keeps_what_it_is_handed")
    if placed.unplaced == UNPLACED_NO_METHOD:
        try:
            declared = types.declared(file, func, receiver)
        except Exception:  # noqa: BLE001
            declared = None
        classes = [one for each in declared or () for one in calls.objects_of(each)]
        if classes and all(types.outside_method(*one, name) for one in classes):
            # ``dc_req_spec.pack(row)``: SpecBase's, a method read as outside the corpus (:data:`READ_OUTSIDE`).
            return Meaning(LIBRARY, KEEPS_ALL, "library_keeps_what_it_is_handed")
        if classes and all(types.built_outside(*one) for one in classes):
            bases = [types.outside_bases(*one) for one in classes]
            if all(
                based and all(other_system(module) for module, _name in based)
                for based in bases
            ):
                return Meaning(CLIENT, Method(), "other_systems_keep_nothing")
            return Meaning(LIBRARY, KEEPS_ALL, "library_keeps_what_it_is_handed")
        return _UNKNOWN
    literal = _literal_type(receiver)
    if literal is not None:
        method = _of_types(frozenset({literal}), name)
        return Meaning(BUILTIN, method) if method is not None else _UNKNOWN
    try:
        candidates, opened = types.candidates(file, func, receiver)
    except Exception:  # noqa: BLE001
        candidates, opened = frozenset(), True
    if (
        candidates
        and not opened
        and all(where == BUILTIN_CLASS for where, _name in candidates)
    ):
        kinds = frozenset(one for _where, one in candidates)
        if kinds <= SCALARS:
            return Meaning(BUILTIN, Method())
        method = _of_types(kinds, name)
        return Meaning(BUILTIN, method) if method is not None else _UNKNOWN
    method = by_name(name)
    return (
        Meaning(ASSUMED, method, "builtin_by_name") if method is not None else _UNKNOWN
    )


def _literal_type(expression: ast.expr) -> Optional[str]:
    if isinstance(expression, (ast.List, ast.ListComp)):
        return "list"
    if isinstance(expression, (ast.Set, ast.SetComp)):
        return "set"
    if isinstance(expression, (ast.Dict, ast.DictComp)):
        return "dict"
    return None
