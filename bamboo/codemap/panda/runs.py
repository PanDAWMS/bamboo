"""Where a function's runs start, and the history rows written in the same pass as an arm.

bamboo-68's questions 1 and 2 (h2-value-time-design.md §3-§4): for each arm of
a job's or a task's junction, which calls write a history row in the same
pass, and which run -- a logger bound with a key -- that pass is in.  A value
the map sees set has no time of its own; a history row written in the same
pass gives it one, and the run's mark says which lines of the log are that
pass's.  Three records answer it, each read once, at build time:

- :attr:`FunctionPrintsNode.runs`: where a run starts -- a logger bound by one
  of PanDA's factories (:data:`BUILDERS`), its mark, and the columns each hole
  of the mark holds, as a declaration or the value's uses say
  (:class:`RunStart`, :mod:`bamboo.codemap.panda.keycolumns`).  Each print
  statement says which of them its logger can be (:attr:`PrintStatement.runs`),
  and which runs of other functions a logger it is handed can be
  (:attr:`PrintStatement.handed_runs`).
- :attr:`ReachNode.history`: each call of a history writer, and the values
  the row it writes can record (:class:`HistoryCall`).  A history writer is a
  function whose SQL inserts into a history table (:data:`HISTORY_TABLES`),
  found by the map's reading of its statements, not by its name.
- :attr:`Branch.history`: the pairs (:class:`HistoryPair`).

**One pass.**  A call H and a point S of one function are in one pass when
one reaches the other -- ``reaching(H, [S])`` or ``reaching(S, [H])`` -- with
every logger the function binds by a factory and the header of every loop
holding both as killers: a new run, or the next turn of a loop over jobs, is
another row's pass.  H is a call whose closure writes a history row, followed
through plain calls only, each callee as the classes it runs as -- a call's
``for_classes`` and ``runs_as``, as the reach reads them: a
``JobGeneratorThread``'s ``run()`` reaches its own ``runImpl``, not
``PostProcessor``'s.  A function handed on (``Thread(target=...)``,
``submit``), a lambda's body and a thread's ``run`` are not followed, since
what they write is not written in this pass; a function handed to one that
calls it at once is left out with them.

**The run of a pass.**  The runs a pair's point is in are the caller's own
loggers whose binding reaches it, else its object's; where it binds neither
and prints through a logger it is handed, the runs of that logger where it is
built -- ``doPostProcess`` prints through the ``tmpLog`` that
``post_process_tasks`` builds for the task (:attr:`HistoryPair.runs_in`).  A
function printing only through its module's logger has none
(:data:`RUN_MODULE`).

**Up from the arm.**  Level 0 is the arm's own function, the point its
statement; level n+1 is each caller of a level-n function, the point each line
it calls it from.  Callers are read off the reach record, plain calls only,
classes ignored.  A way up stops at the first level with a pair that may record
the arm's row (``same`` / ``can``) -- one whose pairs all record other rows is
passed, its pairs kept only on a way that has passed no such level, as before
(:data:`PASS_ON`) --, at a function nothing calls (the top of its pass: an entry, or a thread's ``run``), at depth
:data:`MAX_DEPTH`, or once :data:`MAX_FUNCTIONS` functions are seen for the
arm; the last two are said (:attr:`Branch.history_hole`).

**What the calls on a way hand.**  A way up is the arm's pass only where the
values its calls hand do not rule out a statement on it
(:func:`pathcond.ruled_out_by`: an ``if`` holding the statement, or an early
exit before it, that the values decide against it).  Each function on the
way reads the constants its route hands the parameters its tests read -- the
call into it, then outward through each forwarder (:meth:`Calls.route_constant`)
-- so ``setErrDiag(diag)`` leaves ``append`` False and ``setErrDiag``'s append
arm is not on that caller's pass, and the adder's ``peekJobs(...,
forAnal=True)`` keeps ``peekJob`` from its ``job.jobStatus = "unknown"``.  A
way ruled out neither pairs nor goes on up; a branch with no pair and such a
way says so.  The pair's caller's own parameters are read as any value: what
is above the pair is not walked.

**The arm's row.**  Whether a history row is the arm's own
(:attr:`HistoryPair.row`) is read in place where both are in one function and
the arm writes an attribute: the writer handed an attribute of the object the
arm writes, the object not bound again between the two.  Elsewhere the arm's
object is followed (:func:`bamboo.codemap.objects.follow`, on the records
:mod:`bamboo.codemap.panda.objects` keeps) from the pair's caller into the
pair's call, with its key (:data:`HISTORY_KEYS`), and ``can`` says it reaches
the key the writer is handed:

- the object is the path the arm assigns on, the receiver of a method of its
  class it runs (``taskSpec.setOnHold()``), or for an SQL arm the key of the
  row each call it gives the column's value to writes (:meth:`_Reader._gives`:
  not every call after it -- a loop's map bound again gives that loop's own);
- at a caller of the arm's function, the object is the path of the caller
  whose follow through the call on the way holds the arm's object there --
  a path the call is handed or a name bound to what it returns, a path below
  one (``self.job`` for ``self.execute_plugin()``), or an element of any of
  them (``runImpl``'s ``pandaJobs[]``: the jobs ``doGenerate`` makes come
  back in the list it returns);
- ``archiveJob``'s ``updatedJobList.append(job)`` and ``for tmpJob in
  updatedJobList`` make the row of ``tmpJob.PandaID`` one the arm's can be:
  an element among the others, read without the statements' order.

The record reads a container's elements and a field without the
statements' order or the branches they are in, so a way it gives is checked
before it says ``can`` (:meth:`_Reader._one_pass`): the object is held by a
path from each of the way's events to the next -- the point, or each call an
SQL arm gives its value to; each binding step; a call and the callee's
entry; a hand-back; the call that writes the row -- with none of the path's
killers on a way between, either way round, read as the function runs.
``Setupper.update_jobs`` puts a job into ``activate_jobs`` in an ``elif`` and
into ``update_jobs`` in the ``else``, and the record takes an element of one
for an element of the other; ``retryJob`` gives ``job.PandaID`` a new id
between ``job.parentID = job.PandaID`` and the call that writes
``job.PandaID``'s row.  Where an interval does not hold, the binding step
there is left out and the way read again; where none holds, the pair has no
row, and ``row_why`` names the interval (``ROW_NO_WAY``).

So ``can`` is a row the pass can write for the arm's object, not the one it
wrote; ``row_via`` says one way the object goes there that runs in one pass,
each step from where the one before ends -- a walk a reader can make from the
records alone.  An object no path the caller hands reaches, or that does not
reach the writer, says so.

**A key given again.**  Between the point and the call the walk holds the
object by a path in each function it passes; an assignment of the class's
key on it that runs between two steps of the walk, either way round, with
the path's variable not bound again on the way -- there, or in a call made
between that is handed the object --, gives the object its key again: ``retryJob``'s ``job.PandaID = int(val)`` after its ``INSERT ...
RETURNING``, ``ppEventServiceJob``'s clone given a new ``PandaID``,
``storeJobs``' ``job.PandaID = None`` for a jumbo job with no ready event.
The row then is the new key's, the arm's values in it, and ``same`` or
``can`` holds for that row, while the run's mark carries the old key;
``rekeyed`` says where, with the value where it is a literal, and what
names the old key with the new: an attribute given the old key on the way
there (``kept_in``: ``retryJob``'s ``job.parentID = job.PandaID``), and the
prints after it that print the new key (``printed_at``: ``Generate new
PandaID ...``, in a run the old key marks).  Only an assignment on a path
the record follows the object by is seen.

**What the row records.**  Each write whose key the object reaches by a way
that runs in one pass says what its row can record for the object
(:attr:`HistoryPair.carries`): the writer's value of its subject -- the
parameter its ``INSERT`` binds the column to, or the row an ``INSERT ...
SELECT`` copies -- read where the writer is called, as the map reads a
write's value.  The object's own value read after the arm is ``own``, beside
the subject's arms on the object that can replace it on the way; read
before, ``prior``.  ``archiveJob`` records ``tmpJobStatus`` for each job of
``updatedJobList``: for the job, its own status or the ``closed``,
``failed`` or ``merging`` it is set to after; for a downstream job it
cancelled, the job's status -- not ``cancelled``.  A call the caller makes
between the point and the call, handed the object, is not read for what it
writes there.

**Not read.**  What the calls on the way down to the writer hand: the
object is followed without the values calls hand
(:data:`bamboo.codemap.objects.PREMISES` ``handed_values_not_read``), so a
branch a constant rules out there is read as one that runs.  A key
the run holds by another name than the object's is tied to it only where a
binding says so, and one way -- what a function is handed is not handed back
through its parameters: the adder's ``self.job_id`` reaches
``self.job.PandaID`` through ``peekJob``'s ``job.PandaID = pandaID``, a
branch the adder's own ``forAnal=True`` rules out, read because follow does
not read what calls hand; a row a ``SELECT`` reads by its key is not read as
holding it.  The values of one container are one path (``taskParamMap[]``),
so a path into a dict can stand for the key it holds among the others.
"""

from __future__ import annotations

import ast
import re
import string
from collections import defaultdict, deque
from functools import partial
from itertools import product
from typing import (
    Any,
    Callable,
    Generic,
    Iterable,
    Iterator,
    NamedTuple,
    Optional,
    Sequence,
    TypeVar,
    Union,
    cast,
)

from bamboo.codemap import callfacts, objects, pathcond, reach, values
from bamboo.codemap import calls as C
from bamboo.codemap import trace as trace_mod
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import (
    BIND_ALIAS,
    BIND_ELEMENT,
    BIND_FILL,
    BIND_RESULT,
    HANDED_BOUND,
    HANDED_DEFAULT,
    HANDED_EXPRESSION,
    HANDED_LITERAL,
    HANDED_UNKNOWN,
    HISTORY_AFTER,
    HISTORY_BEFORE,
    HISTORY_CARRIES_OWN,
    HISTORY_CARRIES_PRIOR,
    HISTORY_EITHER,
    HISTORY_ROW_CAN,
    HISTORY_ROW_SAME,
    KEY_PARAMETER,
    PASSTHROUGH_OUTCOME,
    ROWS_ONE,
    ROWS_SOME,
    RUN_KEY_TIME,
    Branch,
    CallBinding,
    FunctionPrintsNode,
    HistoryCall,
    HistoryPair,
    HistoryRekey,
    HistoryRowTie,
    JunctionNode,
    KeyStop,
    KeyUse,
    MadeString,
    MapFragment,
    PrintStatement,
    ReachCall,
    RunCall,
    RunHanded,
    RunKey,
    RunRef,
    RunStart,
    SourceModule,
)
from bamboo.codemap.panda import (
    flow,
    keycolumns,
    mustprints,
    rowcounts,
    sql,
    sqltext,
    transactions,
)
from bamboo.codemap.panda import objects as panda_objects
from bamboo.codemap.panda.recognizers import logfile
from bamboo.codemap.reaching import reaching, reaching_each, reaching_end, reaching_from

#: The tables PanDA keeps a subject's past values in, lower-cased, each with
#: the subject it records: one row per change, stamped when it is written.
HISTORY_TABLES: dict[str, str] = {
    "jobs_statuslog": "JobSpec.jobStatus",
    "tasks_statuslog": "JediTaskSpec.status",
}
#: The attribute a history row is keyed by, per class: the row of the object's own key.
HISTORY_KEYS: dict[str, str] = {"JobSpec": "PandaID", "JediTaskSpec": "jediTaskID"}
#: The column a class's row is named by: a history table's, and a file's -- for :func:`objects.may_change`'s key, and
#: the key field of an object no write persists whose value its KeyFrom reads (:func:`sqlwrite._unpersisted`).
ROW_KEYS: dict[str, str] = {**HISTORY_KEYS, "FileSpec": "row_ID"}
#: How many bindings back a writer's argument is read for what its row records (:meth:`_Reader._carried`):
#: ``archiveJob``'s ``tmpJobStatus`` to ``varMap[":jobStatus"]`` to ``"closed"``.
CARRIED_DEPTH = 4


#: PanDA's logger factories, each with where it takes its mark from: a logger bound to one of these starts a run
#: (:data:`callfacts.LOGGER_MAKERS`, the makers that mark their lines).
BUILDERS: dict[str, callfacts.Mark] = {
    name: maker.mark
    for name, maker in callfacts.LOGGER_MAKERS.items()
    if maker.mark is not None
}

MAX_DEPTH = 6
MAX_FUNCTIONS = 400
#: What :meth:`_Reader.walk_up`'s visit returns for a function whose pairs all record other rows: go on up, the way
#: having passed a level with pairs (:attr:`_Step.passed`).
PASS_ON = "pass on"
#: The states each follow of a message hole's value reads (:func:`objects.follow`), below a mark's: a follow's
#: time grows faster than its states (``toBeThrottledBase``'s ``cloud_name``: 6.6 s at 1000, 190 s at 5000), and
#: on pin m 500 lost no column 5000 names that the printed value holds, where 250 lost two.
HOLE_STATES = 500

HISTORY_NOT_RECORDED = "not read: no history table records {cls}"
HISTORY_NO_FUNCTION = "the arm's function is not a row of the reach record"
HISTORY_DEPTH = f"a way up reached depth {MAX_DEPTH} with no pair"
HISTORY_WIDE = f"the walk up met {MAX_FUNCTIONS} functions and went no further"
HISTORY_RULED_OUT = "a way up from the arm is ruled out by what the calls on it hand"
#: No pair, and a call the walk met in one pass with the arm is one the reach record
#: could not place, so a history row may be written behind it.
HISTORY_UNPLACED = "no pair, but a call in one pass with the arm is not placed: {calls}"
#: How many of those calls the hole names.
UNPLACED_NAMED = 3

ROW_ANOTHER = "another: "
ROW_NO_START = (
    "the record holds no path of the object the arm writes,"
    " nor a key of the row its statement writes"
)
ROW_NOT_HANDED = (
    "no path the caller hands into the call on the way to the arm is followed"
    " to the object the arm writes"
)
ROW_NOT_TO_WRITER = (
    "the record follows the object to no key of a history write through this call"
)
ROW_HOLE = "the object reaches a call the record could not follow on the way: {why}"
ROW_NO_KEY = "the writer is handed no key this reading finds"
ROW_NOT_A_NAME = "the object or the key is not a name or attributes on one"
ROW_REBOUND = "the object can be bound again between the arm and the call"
ROW_NO_WAY = (
    "no way the record follows the object by runs in one pass: {where} cannot both run"
    " with the object held between"
)

RUN_NO_PRINTS = "the function prints nothing, so its runs are not recorded"
RUN_NONE = (
    "no logger a factory builds here holds the point, and the class binds none to self"
)
RUN_OBJECT_REBOUND = (
    "the logger {logger} its class binds in __init__ is bound again in {where}"
)
RUN_MODULE = (
    "the function prints only through its module's logger {logger}, which marks no run"
)
RUN_HANDED_NONE = "the function prints through the logger {logger} it is handed, and no call hands it a run: {stops}"
RUN_HANDED_SEVERAL = "the function prints through the logger {logger} it is handed, a run of each of {functions}"
HANDED_NO_CALL = "no call of {function} is placed"
HANDED_NOT = "{at} hands no {name}"
HANDED_UNPRINTED = "{at} hands {logger}, whose function prints nothing"
HANDED_OTHER = "{at} hands {logger}, a logger no factory builds there"

VALUES_NO_STATEMENT = "no statement of the function holds the call's line"

_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

_Piece = Union[str, ast.expr]


def _holder(held, path: str) -> Optional[str]:
    """The held path *path* is, or is below -- ``job`` for ``job.PandaID`` -- the nearest one; ``None`` where none."""
    found = [one for one in held if objects._under(one, path) is not None]
    return max(found, key=lambda one: (len(one), one)) if found else None


#: :attr:`_WayStep.kind` of a call the object is handed into, of one that hands it back, and of the history write's key.
_CALL = "->"
_HANDED_BACK = "<-"
_KEYED = ""


class _WayStep(NamedTuple):
    """One step of a can pair's way: where it is, what it is -- a binding's how, :data:`_CALL`, :data:`_HANDED_BACK`
    or :data:`_KEYED` --, the path it leaves the object held by, and the function a call goes into or hands it back from.
    :attr:`HistoryPair.row_via` is their text; :meth:`_Reader._rekeyed` reads the steps."""

    owner: str
    line: int
    kind: str
    path: str
    callee: str = ""

    def said(self) -> str:
        if self.kind in (_CALL, _HANDED_BACK):
            return f"{self.owner}:{self.line} {self.kind} {self.callee} {self.path}"
        if self.kind == _KEYED:
            return f"{self.owner}:{self.line} {self.path}"
        return f"{self.owner}:{self.line} {self.kind} {self.path}"


class _Position(NamedTuple):
    """Where a way through a collection holds the arm's object anew in the pair's caller (:meth:`_Reader._not_same`):
    the fill putting it in, or an alias of the collection -- that statement --, or the turn of a loop over the
    collection holding it -- its body's first statement, the *loop* read as going round once at least (the collection
    holds the object).  The pair's taken is read from one to the next (:func:`_runs_where`)."""

    at: ast.stmt
    loop: Optional[Union[ast.For, ast.AsyncFor]] = None


#: The tests a segment of a way runs under (:func:`_runs_where`): ``(the if, the side holding the segment's end)``.
_Tests = tuple[tuple[ast.If, bool], ...]


#: What builds a way, given the lines it is to run without (:meth:`_Reader._one_pass`).
_Build = Callable[[frozenset[tuple[str, int]]], Optional[list[_WayStep]]]


class _Arm(NamedTuple):
    """What an arm writes, as paths of its function: the object, and the key of its row; the lines of the calls where
    the row is written -- for an SQL arm, those it gives its value to; for an object arm, the statements after it that
    write the object's row with its values (:func:`_saves`)."""

    owner: str
    objects: frozenset[str]
    keys: frozenset[str]
    at: frozenset[int] = frozenset()
    #: The string literal the arm's statement assigns (``taskSpec.status = "exhausted"``); None for any other value.
    literal: Optional[str] = None
    #: For an SQL arm writing its column from another of its own row (``SET status=oldStatus``, the branch's
    #: ``passthrough(JediTaskSpec.oldStatus)``): that column; None for any other arm.
    passed: Optional[str] = None
    #: For an SQL arm: the tables of the writes it gives its value to, lowered.
    tables: frozenset[str] = frozenset()
    #: The literal the arm's branch names (:func:`_branch_literal`) where its statement writes no literal itself:
    #: getTasksToExecCommand_JEDI's ``newTaskStatus = taskOldStatus``, branches 'running' and 'scouting'.
    outcome: Optional[str] = None
    #: For an object arm: the lines of the flushes of its object after it (:meth:`_Reader._flushed_at`) -- where the
    #: value lands through a call, as runImpl's ``taskSpec.status = "exhausted"`` (810, pin s) lands at 949's
    #: ``updateTask_JEDI(taskSpec, ...)``.  Read beside *at* for :attr:`HistoryPair.lands` only: the arm's function's
    #: own value writes (:meth:`_Reader._value_writes`) read its calls by their own record.
    flushed: frozenset[int] = frozenset()


_K = TypeVar("_K")
_V = TypeVar("_V")
#: How many times the reading that entered a cycle reads the cycle again before its values are kept (:class:`_Cycles`).
CYCLE_ROUNDS = 20


class _Cycles(Generic[_K, _V]):
    """Values read over the calls and kept per key, where reading a key may read the key again through a cycle of
    calls -- ``archiveJob`` calls ``propagateResultToJEDI``, whose writes reach ``archiveJob`` again.  A key asked
    while it is being read gives *bottom*, or what the round before gave it.  The keys of a cycle are not kept while
    the cycle is open: when the reading that entered it first is done, it is read again, every key of the cycle read
    again with it from what the round before gave it, until no value changes (at most :data:`CYCLE_ROUNDS` times),
    and then all are kept.  So a value is
    the same whichever key a reader asks first; a cache that kept what a key read from another's *bottom* made the
    84 pairs of ``archiveJob``'s call 1414 depend on the order the walk met them."""

    def __init__(self, bottom: _V) -> None:
        self.bottom = bottom
        self.kept: dict[_K, _V] = {}
        self._trial: dict[_K, _V] = {}
        #: the keys being read, by their depth
        self._depth: dict[_K, int] = {}
        #: for each key being read: the lowest depth its reading met again
        self._low: list[int] = []
        #: for each key being read: the keys read under it that are in its cycle or one through it
        self._members: list[list[_K]] = []
        #: a key read in a cycle not yet closed: the depth of the key that opened it
        self._open: dict[_K, int] = {}

    def get(self, key: _K, compute: Callable[[], _V]) -> _V:
        """*key*'s value, read by *compute* where it is not kept."""
        if key in self.kept:
            return self.kept[key]
        if key in self._depth or key in self._open:
            depth = self._depth[key] if key in self._depth else self._open[key]
            if self._low:
                self._low[-1] = min(self._low[-1], depth)
            return self._trial[key]
        depth = len(self._low)
        self._depth[key] = depth
        self._low.append(depth)
        self._members.append([])
        # Read again in a later round of its cycle, a key starts from what the round before gave it, and a key that
        # reads it meanwhile gets that, not *bottom*.
        self._trial.setdefault(key, self.bottom)
        try:
            value = self._trial[key] = compute()
            for _round in range(CYCLE_ROUNDS):
                if self._low[-1] < depth or not self._members[-1]:
                    break
                before = {one: self._trial[one] for one in (key, *self._members[-1])}
                for one in self._members[-1]:
                    self._open.pop(one, None)
                self._members[-1] = []
                value = self._trial[key] = compute()
                if all(self._trial.get(one, before[one]) == before[one] for one in before):
                    break
        except BaseException:
            for one in (key, *self._members[-1]):
                self._trial.pop(one, None)
                self._open.pop(one, None)
            raise
        finally:
            low = self._low.pop()
            members = self._members.pop()
            del self._depth[key]
        if low < depth:
            self._open[key] = low
            self._members[-1].extend([key, *members])
            self._low[-1] = min(self._low[-1], low)
        else:
            for one in (key, *members):
                if one in self._trial:
                    self.kept[one] = self._trial.pop(one)
                self._open.pop(one, None)
        return value


class _Step(NamedTuple):
    """A function the walk up from an arm has reached, and the way it came by."""

    owner: str
    func: ast.AST
    #: the statement of the function on the way: the arm's, or the call into the function below
    point: ast.stmt
    level: int
    #: each function from the arm's out to this one, with its statement on the way
    way: tuple[tuple[str, ast.stmt], ...]
    #: the call into each function of *way* but this one, from the next one out; None where none is placed
    into: tuple[Optional[C.CallSite], ...]
    #: the way has passed a level with pairs (:data:`PASS_ON`)
    passed: bool = False


class _Bound(NamedTuple):
    """A statement binding a name or ``self.<attr>`` to a logger a factory builds."""

    statement: ast.stmt
    target: ast.expr
    call: ast.Call
    builder: str


class _Reached(NamedTuple):
    """A history write whose key the arm's object reaches by a way that runs in one pass (:meth:`_Reader._followed`)."""

    #: the function the writer is called in, and the call's line
    owner: str
    line: int
    writer: str
    #: the paths that function holds the object by
    held: frozenset[str]
    #: the paths the pair's caller holds it by
    caller: frozenset[str]
    #: the paths each function the pair's call takes the object into holds it by; empty for a call of the writer
    below: dict[str, frozenset[str]]


def start(
    fragment: MapFragment,
    modules: list[SourceModule],
    calls: C.Calls,
    row_items: Optional[keycolumns.RowItems] = None,
) -> "_Reader":
    """Read the runs into *fragment*'s print nodes (:meth:`_Reader.attach_runs`) and give the reader that read them,
    for :func:`attach` to go on with: the runs are read before the must prints, which read a print's mark where its
    run's logger is made (:mod:`bamboo.codemap.panda.mustprints`)."""
    reader = _Reader(fragment, modules, calls, row_items)
    reader.attach_runs()
    return reader


def attach(
    fragment: MapFragment,
    modules: list[SourceModule],
    calls: C.Calls,
    row_items: Optional[keycolumns.RowItems] = None,
    reader: Optional["_Reader"] = None,
) -> tuple[int, int, int, int, int]:
    """Read the runs, the history calls, the pairs, the columns of the messages' holes and the arms' later writes
    (:mod:`bamboo.codemap.panda.rewrites`, on the same walk up) into *fragment*'s nodes and branches.  *row_items*:
    how the guards' ways read a binding as a statement's rows, for the keys' columns
    (:attr:`keycolumns.Reader.row_items`).  *reader*: one :func:`start` read the runs with, which are not read again.

    Returns how many functions have a run, how many history calls there are,
    how many branches have a pair, how many holes name a column, and how many
    branches have a later write.
    """
    from bamboo.codemap.panda import rewrites

    if reader is None:
        reader = _Reader(fragment, modules, calls, row_items)
        started = reader.attach_runs()
    else:
        started = sum(1 for node in fragment.function_prints if node.runs)
    return (
        started,
        reader.attach_history_calls(),
        reader.attach_pairs(),
        reader.attach_hole_columns(),
        rewrites.attach(reader, modules),
    )


def print_handed(reader: "_Reader") -> int:
    """Give each print statement the routes handing a parameter its holes read a literal or a constant
    (:meth:`_Reader.attach_print_handed`), once :func:`heldfrom.hole_ways` has read the holes' sources."""
    return reader.attach_print_handed()


def history_writers(functions: list[tuple[str, ast.AST, str]]) -> dict[str, str]:
    """``owner -> subject`` for every function whose SQL inserts a row into a history table."""
    found: dict[str, str] = {}
    for _file, func, owner in functions:
        for run in sql.executions(func):  # type: ignore[arg-type]
            for table in sqltext.creates(run.reading):
                subject = HISTORY_TABLES.get(table.rpartition(".")[2].lower())
                if subject is not None:
                    found[owner] = subject
    return found


def _method_name(owner: str) -> str:
    """The name a function is called by: ``JobComplexModule.archiveJob`` of a row's owner."""
    return owner.rpartition("::")[2].rpartition(".")[2]


def _literal_class(key: RunKey, ended: list[object]) -> list[str]:
    """What a hole prints, where every way of its value ends at a literal (*ended*, :meth:`_Reader._key`) and it reads
    no column: each literal's text, sorted; none otherwise.  A way stopping anywhere else -- a name, a call, a
    parameter no caller is read for -- leaves it any text."""
    if key.columns or not ended:
        return []
    if not all(stop.kind == "no_use" or (stop.kind == "value" and stop.what == "a literal") for stop in key.stops):
        return []
    return sorted({str(one) for one in ended})


class _Reader:
    def __init__(
        self,
        fragment: MapFragment,
        modules: list[SourceModule],
        calls: C.Calls,
        row_items: Optional[keycolumns.RowItems] = None,
    ):
        self.fragment = fragment
        self.calls = calls
        self.types = calls.types
        self.trees = {module.rel_path: module.tree for module in modules}
        self.names = reach._Names(calls.types)
        self.funcs: dict[str, tuple[str, ast.AST]] = {
            owner: (file, func) for file, func, owner in self.names.functions
        }
        self.rows = {row.owner: row for row in fragment.reach_graph}
        self.prints = {node.owner: node for node in fragment.function_prints}
        self.writers = history_writers(self.names.functions)
        self._follows: dict[tuple[str, str, int], objects.ObjectReach] = {}
        # What each function's bindings hold from the paths a follow asks of it, kept across follows over self.rows.
        self._held_kept: objects.HeldKept = {}
        self.keys = keycolumns.Reader(
            fragment, modules, calls, self.names, self.funcs, self._follow, row_items
        )
        self._built: dict[int, list[_Bound]] = {}
        self._objects: dict[int, tuple[list[RunStart], str]] = {}
        self._runs: dict[str, list[RunStart]] = {}
        self._kills: dict[int, list[ast.stmt]] = {}
        self._afters: dict[tuple[int, int, int], bool] = {}
        #: (owner, class, the values its parameters hold, the history writes that count) -> whether every way
        #: through the function writes a history row, and the tests of configuration that rests on
        #: (:meth:`_always_writes`).
        self._always: _Cycles[
            tuple[str, str, tuple[tuple[str, str], ...], Optional[frozenset[str]]], tuple[bool, tuple[str, ...]]
        ] = _Cycles((False, ()))
        #: The pairs above level 0 whose *taken_if_landed* is read from the caller's own statements writing the arm's
        #: value (:meth:`_landed_above`), by (level, caller, point, call): a raise below leaves before those run.
        self._landed_up: set[tuple[int, str, int, int]] = set()
        self._if_changed: _Cycles[
            tuple[str, str, tuple[tuple[str, str], ...], frozenset[str], Optional[frozenset[str]]],
            tuple[bool, tuple[str, ...]],
        ] = _Cycles((False, ()))
        #: Whether a function, as a class, may change the value of attributes in its row (:meth:`_changes_rows`).
        self._rows_changed: _Cycles[tuple[str, str, frozenset[str]], bool] = _Cycles(False)
        #: Whether a function, as a class, records the history row of every row of the attributes it changes
        #: (:meth:`_self_recording`), and the readings still open: one met again is read as not recording.
        self._recording: dict[tuple[str, str, frozenset[str]], bool] = {}
        self._recording_open: set[tuple[str, str, frozenset[str]]] = set()
        #: Each function's arm statements with their subjects (:meth:`_subject_sites`), read once when asked.
        self._sites_by_owner: Optional[defaultdict[str, list[tuple[ast.stmt, str]]]] = None
        #: The flush records (:attr:`KeyFrom.flushed_in`) as ``{owner: [(line, object)]}``, by the records' owner
        #: (``file::name``; :meth:`_flushed_at`), read once when asked.
        self._flushes_by_owner: Optional[dict[str, list[tuple[int, str]]]] = None
        #: Every function the rows have as ``Class.method`` (:meth:`_method_names`), read once when asked.
        self._methods_by_name: Optional[frozenset[str]] = None
        self._handeds: dict[
            tuple[str, int, str, frozenset[str], frozenset[str]],
            tuple[dict[str, int], dict[str, int]],
        ] = {}
        self._tested: dict[tuple[str, int], list[str]] = {}
        self._held_killers: dict[tuple[str, str], list[ast.AST]] = {}
        self._handed_rekeys: dict[tuple[str, str, str], list[HistoryRekey]] = {}
        self._candidates: dict[
            tuple[str, str, str],
            tuple[dict[ast.AST, HistoryRekey], dict[ast.AST, tuple[str, str]]],
        ] = {}
        self._statements: dict[tuple[int, int], Optional[ast.stmt]] = {}
        self._loggers: Optional[logfile.LoggerFiles] = None
        self._executions: dict[int, list[sql.Execution]] = {}
        self._targets: dict[str, C.Target] = {}
        self._callers: dict[str, list[C.CallSite]] = {}
        # The calls one pass follows (:func:`_in_pass`): plain calls and the client's sends.
        self.callers: dict[str, dict[str, list[int]]] = defaultdict(dict)
        for row in fragment.reach_graph:
            for call in row.calls:
                if _in_pass(call):
                    lines = self.callers[call.to].setdefault(row.owner, [])
                    for line in call.lines or [call.line]:
                        if line not in lines:
                            lines.append(line)
        self.below: dict[tuple[str, str], set[str]] = {}
        self.subject_of: dict[str, str] = {}
        self._leading: Optional[set[str]] = None
        #: (owner, subject) -> the statement and outcome of each of the subject's arms there.
        self._arms: dict[tuple[str, str], list[tuple[ast.stmt, str]]] = {}
        #: Each history writer's source of its subject's value (:meth:`_recorded_from`).
        self._sources: dict[str, Optional[str]] = {}
        self._settle = values.resolver(sql._CALLS)

    # -- runs ----------------------------------------------------------------- #

    def attach_runs(self) -> int:
        """Every printing function's runs, and each print statement's: the owner's its logger can be, and those of a
        logger it is handed (:meth:`_handed_through`), read once every node's runs are."""
        found = 0
        sites: list[
            tuple[FunctionPrintsNode, str, ast.AST, PrintStatement, ast.stmt]
        ] = []
        for node in self.fragment.function_prints:
            node.runs = []
            for statement in node.statements:
                statement.runs = []
                statement.handed_runs = []
            held = self.funcs.get(node.owner)
            if held is None:
                continue
            file, func = held
            node.runs = self.runs_of(node.owner)
            found += bool(node.runs)
            for statement in node.statements:
                site = mustprints._statement_at(func, statement.line)
                if site is not None:
                    statement.runs = self._printed_through(
                        file, func, site, statement.level, node.runs
                    )
                    sites.append((node, file, func, statement, site))
        holders: dict[tuple[str, int], list[str]] = defaultdict(list)
        for node in self.fragment.function_prints:
            for run in node.runs:
                holders[(run.at, run.line)].append(node.owner)
        # A run is named by the node of the function binding it, else -- an
        # object's run whose __init__ prints nothing -- by the first node by
        # name holding it: one that exists, as a reader looks it up.
        named = {
            key: key[0] if key[0] in owners else min(owners)
            for key, owners in holders.items()
        }
        for node, file, func, statement, site in sites:
            statement.handed_runs = self._handed_through(
                file, func, site, statement.level, node.runs, named
            )
        # The runs each run's logger is built over, once a run, on every node holding it.
        over: dict[tuple[str, int], tuple[list[RunRef], bool]] = {}
        for node in self.fragment.function_prints:
            for run in node.runs:
                key = (run.at, run.line)
                if key not in over:
                    over[key] = self._over(run, named)
                run.over, run.over_open = [one.model_copy() for one in over[key][0]], over[key][1]
        return found

    def runs_of(self, owner: str) -> list[RunStart]:
        """The runs *owner*'s lines can be in: its own, then its object's."""
        if owner not in self._runs:
            file, func = self.funcs[owner]
            own = [
                self._run_start(bound, owner, file, func, False)
                for bound in self.built(func)
                if isinstance(bound.target, ast.Name)
            ]
            self._runs[owner] = own + self._object_runs(file, func)[0]
        return self._runs[owner]

    def built(self, func: ast.AST) -> list[_Bound]:
        """Every statement of *func* itself binding one target to a factory's logger, in source order."""
        key = id(func)
        if key not in self._built:
            found = []
            for node in _own_nodes(func):
                if isinstance(node, ast.Assign) and len(node.targets) == 1:
                    target, value = node.targets[0], node.value
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    target, value = node.target, node.value
                else:
                    continue
                if (
                    isinstance(value, ast.Call)
                    and _called(value) in BUILDERS
                    and (isinstance(target, ast.Name) or _on_self(target))
                ):
                    found.append(_Bound(node, target, value, _called(value)))
            self._built[key] = sorted(found, key=lambda one: one.statement.lineno)
        return self._built[key]

    def _object_runs(self, file: str, func: ast.AST) -> tuple[list[RunStart], str]:
        """The loggers *func*'s class binds to ``self`` in its ``__init__``, and why one is left out."""
        owned = self.types.method_class(file, func)
        if owned is None:
            return [], ""
        key = id(owned[1])
        if key not in self._objects:
            runs: list[RunStart] = []
            why = ""
            found = self.types.method(owned[0], owned[1], "__init__")
            if found is not None:
                where, init = found
                for bound in self.built(init):
                    if not _on_self(bound.target):
                        continue
                    attribute = bound.target.attr  # type: ignore[attr-defined]
                    again = self._bound_again(owned, attribute, bound.statement)
                    if again:
                        why = RUN_OBJECT_REBOUND.format(
                            logger=f"self.{attribute}", where=again
                        )
                        continue
                    runs.append(
                        self._run_start(
                            bound, self.names.of(init) or "", where, init, True
                        )
                    )
            self._objects[key] = (runs, why)
        return self._objects[key]

    def _bound_again(
        self, owned: tuple[str, ast.ClassDef], attribute: str, kept: ast.stmt
    ) -> str:
        """Where else ``self.<attribute>`` is stored, in any class ``self`` can be or a base of one; ``""`` for nowhere."""
        seen: set[int] = set()
        for one in self.calls.objects_of(owned):
            for where, holder in self.types.lineage(one[0], one[1]):
                if id(holder) in seen:
                    continue
                seen.add(id(holder))
                for node in walk(holder):
                    if (
                        isinstance(node, ast.Attribute)
                        and isinstance(node.ctx, ast.Store)
                        and node.attr == attribute
                        and isinstance(node.value, ast.Name)
                        and node.value.id == "self"
                        and mustprints._statement_of(node) is not kept
                    ):
                        method = _enclosing_function(node)
                        return f"{where}::{holder.name}.{getattr(method, 'name', '?')}"
        return ""

    def _run_start(
        self, bound: _Bound, at: str, file: str, func: ast.AST, is_object: bool
    ) -> RunStart:
        spec = BUILDERS[bound.builder]
        given, expression = _given(bound.call, spec)
        tests = pathcond.arm_condition(bound.statement)
        common: dict[str, Any] = {
            "line": bound.statement.lineno,
            "at": at,
            "logger": ast.unparse(bound.target),
            "builder": bound.builder,
            "object": is_object,
            "path_condition": tests,
            "calls": self._run_calls(file, func, bound.statement) if tests else [],
            # Bound anew each turn of the innermost loop around it: one run per turn.
            "per_turn_of": next((one.lineno for one in _loops(bound.statement, func)), 0),
        }
        if not given or (
            isinstance(expression, ast.Constant) and expression.value is None
        ):
            stamp = (spec.none if given else spec.absent) == callfacts.STAMP
            key = [RunKey(expression="", columns=[RUN_KEY_TIME])] if stamp else []
            return RunStart(**common, mark="", key=key)
        pieces = _pieces(expression, func)  # type: ignore[arg-type]
        mark = "".join(piece if isinstance(piece, str) else "{}" for piece in pieces)
        # And which of the holes hold a parameter as handed: what a reader fills an amount's needs with from the mark;
        # and which print a list of their columns' values, as a printed hole's (:attr:`RunKey.listed`).
        key = [self._mark_key(piece, file, func) for piece in pieces if not isinstance(piece, str)]
        return RunStart(**common, mark=mark, key=key)

    def _mark_key(self, piece: ast.expr, file: str, func: ast.AST) -> RunKey:
        """:meth:`_key` of a hole of a run's mark, with its elements read where the value names no column, as a
        printed hole's (:meth:`attach_hole_columns`): job_api.reassign's ``reassign job_ids={job_ids}`` prints the
        PandaIDs ``TaskBuffer.reassignJobs`` resets one by one."""
        listing: list[str] = []
        key = self._key(piece, file, func, listed=listing)
        listed = bool(key.columns) and (
            bool(listing) or keycolumns.listed(self.keys.types, file, func, piece, self.keys.calls)
        )
        return key.model_copy(update={"parameter": values.parameter_as_handed(piece, func), "listed": listed})

    def _run_calls(self, file: str, func: ast.AST, statement: ast.stmt) -> list[RunCall]:
        """Each route of calls into *func* and what it hands the parameters the tests *statement* runs under read.

        A route goes out through each forwarder handing one of its own parameters on (:meth:`Calls.routes`), so
        ``JediTaskBuffer``'s ``getTasksToBeProcessed_JEDI`` is no caller of its own: the ``JobGenerator`` and the
        message processors behind it are.  A parameter the function binds again holds what it was handed where the
        route's constants rule every such binding out (:meth:`Calls.bound_again`: ``target_tasks = simTasks`` under
        ``if simTasks is not None`` on a route leaving ``simTasks`` to ``None``), and what the one binding the
        constants say runs gives otherwise (:meth:`Calls.bound_on_route`).  The constants rule the binding of the
        run out where they decide a test against it (:func:`pathcond.ruled_out_by`).
        """
        parameters = C.parameter_names(func)
        names = sorted(
            {
                name.id
                for test in pathcond.tests_on(statement, func)
                for name in walk(test)
                if isinstance(name, ast.Name) and name.id in parameters
            }
        )
        return self._routes_handing(file, func, statement, names)

    def _routes_handing(self, file: str, func: ast.AST, statement: ast.stmt, names: list[str]) -> list[RunCall]:
        """Each route of calls into *func* and what it hands its parameters *names*, *statement*'s tests ruling the
        route out where the route's constants decide them (:meth:`_run_calls`)."""
        if not names:
            return []
        owned = self.types.method_class(file, func)
        target = C.Target(file, func, owned[1] if owned else None)
        routes, _missed = self.calls.routes(target)
        found: list[RunCall] = []
        for route in routes:
            given: list[RunHanded] = []
            constants: dict[str, object] = {}
            for name in names:
                if self.calls.bound_again(name, target, route.sites):
                    constant = self.calls.bound_on_route(name, target, route.sites, statement)
                    if constant is C.UNSET:
                        given.append(RunHanded(parameter=name, how=HANDED_UNKNOWN))
                        continue
                    constants[name] = constant
                    given.append(RunHanded(parameter=name, value=repr(constant), how=HANDED_BOUND))
                    continue
                given.append(self._written(name, target, route))
                if (constant := self.calls.route_constant(name, target, route.sites)) is not C.UNSET:
                    constants[name] = constant
            found.append(
                RunCall(
                    at=route.chain[0],
                    chain=list(route.chain),
                    handed=given,
                    ruled_out=bool(constants) and pathcond.ruled_out_by(statement, func, constants),
                )
            )
        return sorted(found, key=lambda one: [(at.rsplit(":", 1)[0], int(at.rsplit(":", 1)[1])) for at in one.chain])

    def attach_print_handed(self) -> int:
        """Each print statement's :attr:`PrintStatement.handed`: the routes into its function handing a parameter its
        holes read (a hole's ``parameter`` source, :func:`heldfrom.hole_ways`) a literal, its default or a constant
        bound again.  The number of statements given one."""
        kept = (HANDED_LITERAL, HANDED_DEFAULT, HANDED_BOUND)
        given = 0
        for node in self.fragment.function_prints:
            held = self.funcs.get(node.owner)
            if held is None:
                continue
            file, func = held
            parameters = set(C.parameter_names(func))
            for statement in node.statements or []:
                names = sorted(
                    {
                        source.name
                        for row in statement.rows
                        for hole in [*row.holes, *row.prefix_holes]
                        for source in hole.sources
                        if source.kind == KEY_PARAMETER and source.name in parameters
                    }
                )
                site = [one for one in walk(func) if isinstance(one, ast.stmt) and one.lineno == statement.line]
                if not names or not site:
                    continue
                statement.handed = [
                    route
                    for route in self._routes_handing(file, func, site[-1], names)
                    if any(one.how in kept for one in route.handed)
                ]
                given += bool(statement.handed)
        return given

    def _written(self, name: str, target: C.Target, route: C.Route) -> RunHanded:
        """What *route* hands *target*'s parameter *name*, read at the call it is written at: out through each call
        handing on its own function's parameter unchanged, as :meth:`Calls.routes` follows a route."""
        for index, site in enumerate(route.sites):
            if name not in self.calls.filled(site, target):
                default = _default_of(target.func, name)
                return RunHanded(
                    parameter=name,
                    value=ast.unparse(default) if default is not None else "",
                    how=HANDED_DEFAULT if default is not None else HANDED_UNKNOWN,
                    at=f"{site.file}:{site.call.lineno}",
                )
            value = self.calls.handed(site, target).get(name)
            at = f"{site.file}:{site.call.lineno}"
            if value is None:
                return RunHanded(parameter=name, how=HANDED_UNKNOWN, at=at)
            if (
                isinstance(value, ast.Name)
                and index + 1 < len(route.sites)
                and value.id in C.parameter_names(site.func)
            ):
                owned = self.types.method_class(site.file, site.func)
                name, target = value.id, C.Target(site.file, site.func, owned[1] if owned else None)
                continue
            how = HANDED_LITERAL if isinstance(value, ast.Constant) else HANDED_EXPRESSION
            return RunHanded(parameter=name, value=ast.unparse(value), how=how, at=at)
        return RunHanded(parameter=name, how=HANDED_UNKNOWN)

    def _key(
        self,
        expression: ast.expr,
        file: str,
        func: ast.AST,
        states: int = objects.MAX_STATES,
        literals: Optional[list[object]] = None,
        listed: Optional[list[str]] = None,
    ) -> RunKey:
        """The columns one hole of a mark holds: ``JediTaskSpec.jediTaskID`` for ``taskSpec.jediTaskID`` declared so,
        else what the value's uses and bindings say (:mod:`bamboo.codemap.panda.keycolumns`), its uses followed
        through at most *states* states; and where each reading stopped, whether a column is named or not.  With
        *literals*, the constants the ways end at are put in it (:meth:`keycolumns.Reader.read`).  The strings made
        from parts the ways end at are read part by part (:attr:`RunKey.made`).  With *listed*, the columns a use
        reads the value as a list of are put in it, its elements read where the value names no column (a printed
        list's, :attr:`SkeletonHole.listed`, and a mark's, :attr:`RunKey.listed`)."""
        made: list[MadeString] = []
        uses: list[KeyUse] = []
        transformed: list[RunKey] = []
        columns, stops = self.keys.read(file, func, expression, states, literals, made, listed, uses, transformed)
        return RunKey(
            expression=ast.unparse(expression),
            columns=columns,
            stops=stops,
            made=made,
            uses=uses,
            transformed_from=transformed,
        )

    # -- the columns of the messages' holes -------------------------------------- #

    def attach_hole_columns(self) -> int:
        """The columns each hole of a printed message is (:attr:`SkeletonHole.columns`), read as a mark's hole is
        (:meth:`_key`) at the statement writing it out: what a reader asks a log by when a line names a row by other
        values than its key.  Returns how many holes name a column of a class holding rows."""
        named = 0
        for node in self.fragment.function_prints:
            held = self.funcs.get(node.owner)
            if held is None:
                continue
            file, func = held
            read: dict[tuple[int, str], tuple[RunKey, list[str], bool]] = {}
            for statement in node.statements:
                for row in statement.rows:
                    for hole in row.holes:
                        at = (hole.line or statement.line, hole.expression)
                        if at not in read:
                            ended: list[object] = []
                            listing: list[str] = []
                            key = self._hole_key(node.owner, file, func, *at, literals=ended, listed=listing)
                            read[at] = (key, _literal_class(key, ended), bool(listing))
                        hole.columns = list(read[at][0].columns)
                        hole.stops = list(read[at][0].stops)
                        hole.literals = list(read[at][1])
                        hole.made = list(read[at][0].made)
                        # A list an IN list is filled with, or with its elements (reassignShare's ``jedi_task_ids``),
                        # or one the function makes and appends to.
                        hole.listed = bool(hole.columns) and (
                            read[at][2] or self._hole_listed(file, func, *at)
                        )
                        aggregates = {
                            stop.aggregate.model_dump_json(): stop.aggregate
                            for stop in hole.stops
                            if stop.aggregate is not None
                        }
                        hole.aggregate = (
                            next(iter(aggregates.values()))
                            if len(aggregates) == 1
                            else None
                        )
                        named += any(self.keys.holds_rows(one) for one in hole.columns)
                    row.capture = trace_mod.literal_capture(row.capture, row.holes)
        return named

    def _hole_listed(
        self, file: str, func: ast.AST, line: int, expression: str
    ) -> bool:
        """Whether the expression spelled *expression* in a statement of *func* starting at *line* prints a list's
        values (:func:`keycolumns.listed`)."""
        for site in walk(func):
            if isinstance(site, ast.stmt) and site.lineno == line:
                found = next(
                    (
                        one
                        for one in walk(site)
                        if isinstance(one, ast.expr) and ast.unparse(one) == expression
                    ),
                    None,
                )
                if found is not None:
                    return keycolumns.listed(self.keys.types, file, func, found, self.keys.calls)
        return False

    def _hole_key(
        self,
        owner: str,
        file: str,
        func: ast.AST,
        line: int,
        expression: str,
        literals: Optional[list[object]] = None,
        listed: Optional[list[str]] = None,
    ) -> RunKey:
        """:meth:`_key` of the expression spelled *expression* in a statement of *func* starting at *line*."""
        for site in walk(func):
            if isinstance(site, ast.stmt) and site.lineno == line:
                found = next(
                    (
                        one
                        for one in walk(site)
                        if isinstance(one, ast.expr) and ast.unparse(one) == expression
                    ),
                    None,
                )
                if found is not None:
                    return self._key(found, file, func, HOLE_STATES, literals, listed)
        stop = KeyStop(
            kind="not_found",
            name=expression,
            at=[f"{owner.rpartition('::')[2]}:{line}"],
        )
        return RunKey(expression=expression, stops=[stop])

    def _printed_through(
        self, file: str, func: ast.AST, site: ast.stmt, level: str, runs: list[RunStart]
    ) -> list[int]:
        """The lines of *runs* whose logger the logging call at *site* can be made on."""
        call = _logging_call(site, level)
        if call is None:
            return []
        receiver = call.func.value  # type: ignore[attr-defined]
        if _on_self(receiver):
            spelled = ast.unparse(receiver)
            return [run.line for run in runs if run.object and run.logger == spelled]
        if not isinstance(receiver, ast.Name):
            return []
        return self._holding(func, site, receiver.id)

    def _handed_through(
        self,
        file: str,
        func: ast.AST,
        site: ast.stmt,
        level: str,
        runs: list[RunStart],
        named: dict[tuple[str, int], str],
    ) -> list[RunRef]:
        """The runs of a logger the logging call at *site* is handed: those the paths back to the calls making it
        reach, *runs* -- the owner's and its object's -- left out (:attr:`PrintStatement.handed_runs`).

        The walk is the log files' and the prefix's (:meth:`logfile.LoggerFiles.makers_of`).  A maker is a run
        where it binds a logger a node holds (*named*): in the function it is in, or, reached through a call it
        returns from (``create_tagged_logger``'s ``LogWrapper``), where the caller binds what the call returns.
        """
        call = _logging_call(site, level)
        if call is None:
            return []
        makers, _stopped = self._logger_files().makers_of(file, func, call)
        return self._run_refs(makers, named, {(run.at, run.line) for run in runs})

    def _logger_files(self) -> logfile.LoggerFiles:
        if self._loggers is None:
            self._loggers = logfile.LoggerFiles(self.calls, {}, {})
        return self._loggers

    def _run_refs(
        self, makers: list[logfile.Maker], named: dict[tuple[str, int], str], own: set[tuple[str, int]]
    ) -> list[RunRef]:
        """The runs *makers* bind, *own* left out: a maker is a run where it binds a logger a node holds (*named*),
        in the function it is in, or, reached through a call it returns from (``create_tagged_logger``'s
        ``LogWrapper``), where the caller binds what the call returns."""
        found: set[tuple[str, int]] = set()
        for maker in makers:
            if maker.call is None or maker.func is None:
                continue
            key = (self.names.of(maker.func) or "", _binding_line(maker.call))
            if key not in named and maker.returning is not None:
                key = (
                    self.names.of(maker.returning.caller) or "",
                    # a call followed into its function has its site: at is None only where no function is (logfile)
                    _binding_line(cast(ast.AST, maker.returning.at)),
                )
            if key in named and key not in own:
                found.add((named[key], key[1]))
        return [RunRef(owner=owner, line=line) for owner, line in sorted(found)]

    def _over(self, run: RunStart, named: dict[tuple[str, int], str]) -> tuple[list[RunRef], bool]:
        """``(over, over_open)`` of *run* (:attr:`RunStart.over`): the runs the walk of
        :meth:`_handed_through` finds back from the logger its builder wraps, read where the builder is called."""
        position = callfacts.LOGGER_MAKERS[run.builder].logger
        if position is None:
            return [], False
        held = self.funcs.get(run.at)
        bound = next((one for one in self.built(held[1]) if one.statement.lineno == run.line), None) if held else None
        if held is None or bound is None or len(bound.call.args) <= position:
            return [], True
        file, func = held
        makers, stopped = self._logger_files().makers_of_value(
            file, func, bound.call.args[position], pathcond.site_of(bound.call)
        )
        return self._run_refs(makers, named, set()), stopped

    def _holding(
        self, func: ast.AST, site: ast.AST, name: Optional[str] = None
    ) -> list[int]:
        """The lines of *func*'s own runs (of the logger *name*, else of every one) whose binding reaches *site*."""
        by_name: dict[str, list[ast.stmt]] = defaultdict(list)
        for bound in self.built(func):
            if isinstance(bound.target, ast.Name) and (
                name is None or bound.target.id == name
            ):
                by_name[bound.target.id].append(bound.statement)
        lines: list[int] = []
        for held, sites in by_name.items():
            killers = [
                one
                for binding in pathcond.bindings(func, held)
                if not binding.nested
                and (one := _site_statement(binding.site)) is not None
                and not any(one is site_ for site_ in sites)
            ]
            lines.extend(found.lineno for found in reaching(site, sites, killers))  # type: ignore[attr-defined]
        return sorted(set(lines))

    # -- history calls -------------------------------------------------------- #

    def attach_history_calls(self) -> int:
        """Each call of a history writer, on the caller's reach row, with the values its row can record."""
        arms: dict[tuple[str, str], list[tuple[ast.stmt, str]]] = defaultdict(list)
        for junction in self.fragment.junctions:
            if junction.subject not in HISTORY_TABLES.values():
                continue
            for branch in junction.branches:
                sites = mustprints._sites(junction, branch, self.trees)
                if isinstance(sites, str):
                    continue
                for site in sites:
                    owner = self.names.of(site.func)
                    if owner is not None:
                        arms[(owner, junction.subject)].append(
                            (site.statement, branch.outcome)
                        )
        self._arms = dict(arms)
        count = 0
        for row in self.fragment.reach_graph:
            row.history = []
            lines: dict[int, str] = {}
            for call in row.calls:
                if _in_pass(call) and call.to in self.writers:
                    for line in call.lines or [call.line]:
                        lines.setdefault(line, self.writers[call.to])
            if not lines or row.owner not in self.funcs:
                continue
            _file, func = self.funcs[row.owner]
            for line, subject in sorted(lines.items()):
                row.history.append(
                    self._values(
                        func, line, subject, arms.get((row.owner, subject), [])
                    )
                )
                self.subject_of[f"{row.owner}:{line}"] = subject
            count += len(row.history)
        # What each function's closure can write, through plain calls: its own
        # history calls and every one below -- per class the function runs as,
        # a call taken for its for_classes and entering its runs_as, as
        # ReachGraph.reach walks them: WorkerThread.run's self.runImpl() is
        # JobGeneratorThread's runImpl when the thread is one, not every
        # thread class's.
        callers: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for row in self.fragment.reach_graph:
            for cls in row.classes or [""]:
                for call in row.calls:
                    if not _in_pass(call):
                        continue
                    if call.for_classes and cls not in call.for_classes:
                        continue
                    for one in self._runs_as(call):
                        callers[(call.to, one)].add((row.owner, cls))
        below: dict[tuple[str, str], set[str]] = defaultdict(set)
        pending: deque[tuple[str, str]] = deque()
        for row in self.fragment.reach_graph:
            if row.history:
                for cls in row.classes or [""]:
                    below[(row.owner, cls)] = {
                        f"{row.owner}:{held.line}" for held in row.history
                    }
                    pending.append((row.owner, cls))
        while pending:
            node = pending.popleft()
            for caller in callers.get(node, ()):
                if not below[node] <= below[caller]:
                    below[caller] |= below[node]
                    pending.append(caller)
        self.below = dict(below)
        return count

    def _runs_as(self, call: ReachCall) -> list[str]:
        """The classes *call*'s callee runs as: its ``runs_as``, else every class of the callee's row."""
        entered = self.rows.get(call.to)
        if entered is None:
            return []
        return call.runs_as or entered.classes or [""]

    def _call_writes(
        self,
        caller: ast.AST,
        call: ReachCall,
        line: int,
        counted: Optional[frozenset[str]] = None,
        at: str = "",
    ) -> tuple[bool, tuple[str, ...]]:
        """Whether *call*, as *caller* -- the function *at* -- makes it at *line*, writes a history row on every way
        through it -- each class its callee runs as always does with the values the call there hands
        (:meth:`_always_writes`, :func:`_handed_values`) -- and the tests of configuration that rests on.  *counted*:
        the history writes that count where not every one does (:meth:`_counts`)."""
        if not self._counts(call, at, line, counted):
            return False, ()
        classes = self._runs_as(call)
        if not classes:
            return False, ()
        found = self.funcs.get(call.to)
        values = _handed_values(caller, [line], call.callee, found[1]) if found else {}
        given: set[str] = set()
        for one in classes:
            writes, premises = self._always_writes(call.to, one, values, counted)
            if not writes:
                return False, ()
            given.update(premises)
        return True, tuple(sorted(given))

    def _counts(self, call: ReachCall, at: str, line: int, counted: Optional[frozenset[str]]) -> bool:
        """Whether *call* at *line* of the function *at* may make a history write that counts: any call where
        *counted* is ``None``; a call to a history writer only where *counted* holds its ``<at>:<line>`` -- the writes
        the arm's object reaches (:meth:`_pairs_at`): archiveJob's record of the job at 1850, not the one of its
        downstream jobs at 1392."""
        return counted is None or call.to not in self.writers or f"{at}:{line}" in counted

    def _always_writes(
        self,
        owner: str,
        cls: str,
        values: Optional[dict[str, object]] = None,
        counted: Optional[frozenset[str]] = None,
    ) -> tuple[bool, tuple[str, ...]]:
        """Whether every way through *owner*'s function, run as *cls* with its parameters holding *values*, writes a
        history row: passes its own ``INSERT`` into a history table, or a plain call that always writes one --
        ``record_task_status_change`` inserts on every way; ``updateTask_JEDI`` calls it only where the status
        changed -- and the tests of configuration that rests on (:func:`_always_passes`).  A function on a cycle of
        calls back to itself is not read as writing.  *counted*: the history writes that count (:meth:`_counts`)."""
        values = values or {}
        key = (owner, cls, tuple(sorted((name, repr(value)) for name, value in values.items())), counted)
        return self._always.get(key, partial(self._always_read, owner, cls, values, counted))

    def _always_read(
        self,
        owner: str,
        cls: str,
        values: dict[str, object],
        counted: Optional[frozenset[str]],
    ) -> tuple[bool, tuple[str, ...]]:
        """:meth:`_always_writes` read, not kept."""
        found = self.funcs.get(owner)
        if found is None:
            return False, ()
        file, func = found
        given: set[str] = set()
        sites: list[ast.stmt] = []
        if owner in self.writers:
            for run in sql.executions(func):  # type: ignore[arg-type]
                if any(HISTORY_TABLES.get(table.rpartition(".")[2].lower()) for table in sqltext.creates(run.reading)):
                    site = mustprints._statement_at(func, run.call.lineno)
                    if site is not None:
                        sites.append(site)
        row = self.rows.get(owner)
        for call in row.calls if row is not None else []:
            if not _in_pass(call) or (call.for_classes and cls not in call.for_classes):
                continue
            for line in call.lines or [call.line]:
                writes, premises = self._call_writes(func, call, line, counted, owner)
                site = mustprints._statement_at(func, line) if writes else None
                if site is not None:
                    given.update(premises)
                    sites.append(site)
        passes, own = _always_passes(func, sites, values, file)
        return (passes, tuple(sorted(given | set(own)))) if passes else (False, ())

    def _call_writes_if_changed(
        self,
        caller: ast.AST,
        call: ReachCall,
        line: int,
        attributes: frozenset[str],
        counted: Optional[frozenset[str]] = None,
        at: str = "",
    ) -> tuple[bool, tuple[str, ...]]:
        """Whether *call* writes a history row on every way through it where its callee's statement changed the value
        of *attributes* it writes (:meth:`_writes_if_changed`, each class it runs as), and the tests that rests on.
        *counted* and *at* as :meth:`_call_writes` reads them."""
        if not self._counts(call, at, line, counted):
            return False, ()
        classes = self._runs_as(call)
        if not classes:
            return False, ()
        found = self.funcs.get(call.to)
        values = _handed_values(caller, [line], call.callee, found[1]) if found else {}
        tests: set[str] = set()
        for one in classes:
            writes, held = self._writes_if_changed(call.to, one, values, attributes, counted)
            if not writes:
                return False, ()
            tests.update(held)
        return True, tuple(sorted(tests))

    def _writes_if_changed(
        self,
        owner: str,
        cls: str,
        values: Optional[dict[str, object]] = None,
        attributes: frozenset[str] = frozenset(),
        counted: Optional[frozenset[str]] = None,
    ) -> tuple[bool, tuple[str, ...]]:
        """:meth:`_always_writes` read from the statements that may change the value of *attributes* -- the
        function's executions writing a parameter's row with its values (:func:`_saves`), and its calls that write so
        in turn -- not from its entry: a way running none of them
        changed nothing (``updateTask_JEDI``'s ``return failedRet`` before its ``UPDATE``).  The tests that hold only
        where the statement changed the value are taken as going the way that writes (:func:`_change_test`):
        ``updateTask_JEDI`` records under ``if statusUpdated:`` after ``if nRows > 0:``; a call that writes so is a
        site, its tests carried (``JediTaskBuffer.updateTask_JEDI`` returning the proxy's).  A statement changing
        only objects the function makes itself is none of them (:meth:`_changes_made_only`): no object handed in is
        one.  A way from them ending in a raise the function rolls back changed nothing (:func:`_undone_from`).
        *counted*: the history writes that count (:meth:`_counts`).  The tests it took, beside the configuration
        ones."""
        values = values or {}
        key = (owner, cls, tuple(sorted((name, repr(value)) for name, value in values.items())), attributes, counted)
        return self._if_changed.get(key, partial(self._if_changed_read, owner, cls, values, attributes, counted))

    def _if_changed_read(
        self,
        owner: str,
        cls: str,
        values: dict[str, object],
        attributes: frozenset[str],
        counted: Optional[frozenset[str]],
    ) -> tuple[bool, tuple[str, ...]]:
        """:meth:`_writes_if_changed` read, not kept."""
        found = self.funcs.get(owner)
        if found is None:
            return False, ()
        file, func = found
        given: set[str] = set()
        sites: list[ast.stmt] = []
        if owner in self.writers:
            for run in sql.executions(func):  # type: ignore[arg-type]
                if any(HISTORY_TABLES.get(table.rpartition(".")[2].lower()) for table in sqltext.creates(run.reading)):
                    site = mustprints._statement_at(func, run.call.lineno)
                    if site is not None:
                        sites.append(site)
        changing = 0
        starts = [
            one
            for one in (mustprints._statement_at(func, at) for at in sorted(self._value_writes(owner, func, attributes)))
            if one is not None and not self._changes_made_only(owner, func, one)
        ]
        row = self.rows.get(owner)
        for call in row.calls if row is not None else []:
            if not _in_pass(call) or (call.for_classes and cls not in call.for_classes):
                continue
            for line in call.lines or [call.line]:
                writes, premises = self._call_writes(func, call, line, counted, owner)
                if not writes:
                    writes, premises = self._call_writes_if_changed(func, call, line, attributes, counted, owner)
                    changing += writes
                site = mustprints._statement_at(func, line)
                if site is None:
                    continue
                if writes:
                    given.update(premises)
                    sites.append(site)
                elif (
                    self._call_changes_rows(call, attributes)
                    and not self._changes_made_only(owner, func, site)
                    and not self._records_its_changes(call, attributes)
                ):
                    # A call writing the value's row and no history on some way: the value may change there too.
                    starts.append(site)
        if not starts:
            # Nothing of its own changes the value: what changes it is a call that writes so in turn.
            return (True, tuple(sorted(given))) if changing else (False, ())
        changed: list[str] = []
        passes, own = _always_passes(func, sites, values, file, changed, attributes, starts)
        return (passes, tuple(sorted(given | set(own) | set(changed)))) if passes else (False, ())

    def _records_its_changes(self, call: ReachCall, attributes: frozenset[str]) -> bool:
        """Whether *call*'s callee, as each class it runs as, records the history row of every row of *attributes*
        it changes (:meth:`_self_recording`): wherever its changes fall -- the arm's row among them or not -- none goes
        unrecorded, so the call starts no change :meth:`_if_changed_read` must see recorded."""
        classes = self._runs_as(call)
        return bool(classes) and all(self._self_recording(call.to, one, attributes) for one in classes)

    def _self_recording(self, owner: str, cls: str, attributes: frozenset[str]) -> bool:
        """Whether *owner*'s function, run as *cls*, follows each change of a row's *attributes* by the history record
        of that row's key on every way after it.  killChildTasks_JEDI updates each child it selects (1578, ``WHERE
        jediTaskID=:jediTaskID`` filled by ``cJediTaskID``), records ``cJediTaskID`` at 1581 on every way on, and
        calls itself at 1584 for the child's children: wherever its changes fall, each is recorded -- though the rows
        are its own selection, which may hold any task.

        Each value write (:meth:`_value_writes`) is an SQL arm's statement keyed by paths -- not an object arm's save
        nor a parameter's flush, whose row the record would have to read off the object --; a call of a history
        writer handed one of those paths as
        its key follows it on every way the write stands (:func:`_every_way`, *standing*).  The path is the
        record's binding of the name as the arm's (a version, ``x@12``, where the name is bound more than once), so a
        key bound again between is another path.  Every call that may change such rows (:meth:`_call_changes_rows`)
        records its own changes in turn.  A call back into the function being read is read as recording while it
        is -- the greatest reading of the recursion --; any other reading met again before it is done is read as
        not recording, as :class:`_Cycles` reads its others from False."""
        key = (owner, cls, attributes)
        if key in self._recording:
            return self._recording[key]
        if key in self._recording_open:
            return False
        self._recording_open.add(key)
        try:
            found = self._self_recording_read(owner, cls, attributes)
        finally:
            self._recording_open.discard(key)
        self._recording[key] = found
        return found

    def _self_recording_read(self, owner: str, cls: str, attributes: frozenset[str]) -> bool:
        """:meth:`_self_recording` read, not kept."""
        held = self.funcs.get(owner)
        row = self.rows.get(owner)
        if held is None or row is None or self._flushes(held[1]):
            return False
        func = held[1]
        records = [
            one
            for one in row.call_bindings
            if one.to in self.writers and one.parameter == self._key_parameter(one.to)
        ]
        for statement, subject in self._subject_sites().get(owner, []):
            if subject.rpartition(".")[2] not in attributes:
                continue
            arm = self._arm(owner, func, statement, subject)
            if arm.objects:
                # An object's row, which its record would read off the object: not read here.
                return False
            for at in sorted(arm.at):
                change = self._statement(func, at)
                if change is None or not any(
                    self._records_after(func, change, record) for record in records if record.path in arm.keys
                ):
                    return False
        for call in row.calls:
            if not _in_pass(call) or call.to in self.writers or (call.for_classes and cls not in call.for_classes):
                continue
            if call.to == owner:
                # A call back into this function: recording while the function is.
                continue
            if self._call_changes_rows(call, attributes) and not self._records_its_changes(call, attributes):
                return False
        return True

    def _records_after(self, func: ast.AST, change: ast.stmt, record: CallBinding) -> bool:
        """Whether *record*, a history writer's call handed a key path, follows *change* on every way the change
        stands."""
        site = self._statement(func, record.line)
        return site is not None and _every_way(func, change, site, standing=True)

    def _changes_made_only(self, owner: str, func: ast.AST, statement: ast.stmt) -> bool:
        """Whether *statement* changes only objects *func* makes itself: the arguments of its calls name one
        (:meth:`_made_names`) and no parameter of *func* but ``self``, nor a name a binding of which reads one --
        archiveJob's ``self.propagateResultToJEDI(dJob, self.cur)`` at 1414 and its save of ``dJob.valuesMap()`` at
        1390, after ``dJob = JobSpec()`` at 1370.  No object handed in is one the function makes, so such a statement
        changes no handed object's row.  A name read one binding deep: its value, or a loop's iterable (archiveJob's
        ``for (downID,) in res:``); an exception or a ``with`` target reads none here."""
        made = self._made_names(owner, func)
        if not made:
            return False
        names = {
            node.id
            for call in walk(statement)
            if isinstance(call, ast.Call)
            for argument in (*call.args, *(keyword.value for keyword in call.keywords))
            for node in ast.walk(argument)
            if isinstance(node, ast.Name)
        }
        if not names & made:
            return False
        parameters = _parameter_names(func) - {"self", "cls"}
        for name in names - made:
            if name in parameters:
                return False
            for binding in pathcond.bindings(func, name):
                if binding.nested:
                    continue
                read = (
                    binding.value
                    if binding.value is not None
                    else binding.site.iter
                    if isinstance(binding.site, (ast.For, ast.AsyncFor))
                    else None
                )
                if read is not None and any(
                    isinstance(node, ast.Name) and node.id in parameters for node in ast.walk(read)
                ):
                    return False
        return True

    def _made_names(self, owner: str, func: ast.AST) -> frozenset[str]:
        """The names *func* binds to a new object alone, every binding of each a constructor's (``dJob = JobSpec()``:
        the reach row's result binding there calls an ``__init__`` alone).  Read once per function."""
        held: Optional[frozenset[str]] = getattr(func, "_runs_made_names", None)
        if held is not None:
            return held
        row = self.rows.get(owner)
        made_at = {
            (_unversioned(one.name), one.line)
            for one in (row.bindings if row is not None else ())
            if one.how == BIND_RESULT and one.to and all(to.rpartition(".")[2] == "__init__" for to in one.to)
        }
        found: set[str] = set()
        for name in {name for name, _line in made_at if name.isidentifier()}:
            sites = [one for one in pathcond.bindings(func, name) if not one.nested]
            if sites and all((name, getattr(one.site, "lineno", 0)) in made_at for one in sites):
                found.add(name)
        made = frozenset(found)
        func._runs_made_names = made  # type: ignore[attr-defined]
        return made

    def _flushes(self, func: ast.AST) -> set[int]:
        """The lines of *func*'s executions writing a parameter's row with its values (:func:`_saves`)."""
        parameters = [
            one.arg
            for one in func.args.args + func.args.kwonlyargs  # type: ignore[attr-defined]
            if one.arg not in ("self", "cls")
        ]
        return _saves(func, None, parameters)

    def _flushed_at(self, owner: str, func: ast.AST, statement: ast.stmt, held: frozenset[str]) -> frozenset[int]:
        """The lines of *func*'s flushes of the object the arm at *statement* holds (*held*): the calls a record says
        hand the object to a method persisting it with its values (:attr:`KeyFrom.flushed_in`), reached from the arm
        with the path still naming that object -- no way there binds the path or a path it is a field of
        (:func:`pathcond.path_binds`), within one turn of each loop holding both (:func:`reaching_from`) -- so a path
        the arm holds by a version (storeJobs' ``job@356``, ``job`` bound at three lines) is the record's unversioned
        one there.  runImpl's ``updateTask_JEDI(taskSpec, ...)`` at 949 after ``taskSpec.status = "exhausted"`` at 810
        (pin s); not its
        ``doSetup(taskSpec, ...)`` at 802, reached only through the next task's turn and no flush; nor archiveJob's
        ``propagateResultToJEDI(job, ...)``, a call writing other rows (:attr:`_Arm.flushed`)."""
        found = self.funcs.get(owner)
        if found is None or not held:
            return frozenset()
        first = getattr(func, "lineno", 0)
        last = getattr(func, "end_lineno", None) or first
        plain = {_unversioned(one) for one in held}
        lines: set[int] = set()
        for line, path in self._flush_records().get(f"{found[0]}::{getattr(func, 'name', '')}", []):
            if path not in plain or line in lines or not first <= line <= last:
                continue
            site = mustprints._statement_at(func, line)
            if site is None or site is statement:
                continue
            reached = reaching_from(statement, site, pathcond.path_binds(func, path))
            if len(reached) == 1 and reached[0] is statement:
                lines.add(line)
        return frozenset(lines)

    def _method_names(self) -> frozenset[str]:
        """Every function the rows have, as ``Class.method`` (a module function as its name): read once."""
        if self._methods_by_name is None:
            self._methods_by_name = frozenset(owner.rpartition("::")[2] for owner in self.rows)
        return self._methods_by_name

    def _flush_records(self) -> dict[str, list[tuple[int, str]]]:
        """The fragment's flush records (:attr:`KeyFrom.flushed_in`) as ``{owner: [(statement, object)]}``: read
        once."""
        if self._flushes_by_owner is None:
            self._flushes_by_owner = {}
            for record in self.fragment.key_froms:
                if record.flushed_in and record.object:
                    self._flushes_by_owner.setdefault(record.owner, []).append((record.statement, record.object))
        return self._flushes_by_owner

    def _value_writes(self, owner: str, func: ast.AST, attributes: frozenset[str]) -> set[int]:
        """The lines of *func*'s statements that may change the value of *attributes* in its row: a parameter's flush
        (:meth:`_flushes`), and the statements writing the row of each arm of the function the map has for one of
        *attributes* (:attr:`_Arm.at`: an SQL arm's execute -- ``setCloudToTasks_JEDI``'s ``SET
        cloud=:cloud,status=:status`` --, an object arm's save).  The arms are the junctions', so only a column of the
        attribute's class's table counts, not one of another table spelled the same (DEFT's ``T_TASK.status``)."""
        found = set(self._flushes(func))
        for statement, subject in self._subject_sites().get(owner, []):
            if subject.rpartition(".")[2] in attributes:
                found |= self._arm(owner, func, statement, subject).at
        return found

    def _subject_sites(self) -> dict[str, list[tuple[ast.stmt, str]]]:
        """Each function's arm statements with their subjects, by the function's owner, from every junction: read
        once."""
        if self._sites_by_owner is None:
            self._sites_by_owner = defaultdict(list)
            for junction in self.fragment.junctions:
                for branch in junction.branches:
                    sites = mustprints._sites(junction, branch, self.trees)
                    if isinstance(sites, str):
                        continue
                    for site in sites:
                        owner = self.names.of(site.func)
                        if owner is not None:
                            self._sites_by_owner[owner].append((site.statement, junction.subject))
        return self._sites_by_owner

    def _call_changes_rows(self, call: ReachCall, attributes: frozenset[str]) -> bool:
        """Whether *call*'s callee, as a class it runs as, may change the value of *attributes* in its row, itself or
        through a call of its own (:meth:`_value_writes`): ``updateJob``'s ``UPDATE`` with
        ``job.bindUpdateChangesExpression()``, ``setCloudToTasks_JEDI``'s ``SET ... status=:status``.  A callee only
        reading the object (``push_task_status_message(taskSpec, ...)``) does not."""
        return any(self._changes_rows(call.to, one, attributes) for one in self._runs_as(call))

    def _changes_rows(self, owner: str, cls: str, attributes: frozenset[str]) -> bool:
        return self._rows_changed.get((owner, cls, attributes), partial(self._rows_changed_read, owner, cls, attributes))

    def _rows_changed_read(self, owner: str, cls: str, attributes: frozenset[str]) -> bool:
        """:meth:`_changes_rows` read, not kept."""
        found = self.funcs.get(owner)
        if found is None:
            return False
        if self._value_writes(owner, found[1], attributes):
            return True
        row = self.rows.get(owner)
        return any(
            self._call_changes_rows(call, attributes)
            for call in (row.calls if row is not None else [])
            if _in_pass(call) and not (call.for_classes and cls not in call.for_classes)
        )

    def _below(self, call: ReachCall) -> set[str]:
        """The history writes *call* can lead to, below its callee as the classes it runs as."""
        return set().union(
            *(self.below.get((call.to, one), set()) for one in self._runs_as(call))
        )

    def _values(
        self, func: ast.AST, line: int, subject: str, arms: list[tuple[ast.stmt, str]]
    ) -> HistoryCall:
        site = mustprints._statement_at(func, line)
        if site is None:
            return HistoryCall(line=line, subject=subject, hole=VALUES_NO_STATEMENT)
        statements: list[ast.stmt] = []
        for statement, _outcome in arms:
            if not any(statement is held for held in statements):
                statements.append(statement)
        entry = func.args  # type: ignore[attr-defined]
        reached = reaching(site, [*statements, entry])
        values = sorted(
            {
                outcome
                for statement, outcome in arms
                if any(statement is one for one in reached)
            }
        )
        return HistoryCall(
            line=line,
            subject=subject,
            values=values,
            passed=any(one is entry for one in reached),
        )

    # -- pairs ---------------------------------------------------------------- #

    def attach_pairs(self) -> int:
        """Every branch's history pairs, or why it has none."""
        recorded = sorted(
            {subject.rpartition(".")[0] for subject in HISTORY_TABLES.values()}
        )
        found = 0
        for junction in self.fragment.junctions:
            cls = junction.subject.rpartition(".")[0]
            for branch in junction.branches:
                branch.history = None
                branch.history_hole = ""
                if cls not in recorded:
                    branch.history_hole = HISTORY_NOT_RECORDED.format(cls=cls)
                    continue
                self._pair(junction, branch)
                found += bool(branch.history)
        return found

    def _pair(self, junction: JunctionNode, branch: Branch) -> None:
        sites = mustprints._sites(junction, branch, self.trees)
        if isinstance(sites, str):
            branch.history_hole = sites
            return
        pairs: dict[tuple[int, str, int, int], HistoryPair] = {}
        holes: list[str] = []
        # The calls the reach record could not place, in one pass with the point of a
        # function the walk met: a writer may be behind any of them.
        unplaced: list[str] = []
        ruled = False
        for site in sites:
            owner = self.names.of(site.func)
            if owner is None or owner not in self.rows:
                branch.history_hole = HISTORY_NO_FUNCTION
                return
            written = mustprints._written_object(site.statement, junction.subject)
            arm = self._arm(owner, site.func, site.statement, junction.subject)
            value = site.statement.value if isinstance(site.statement, (ast.Assign, ast.AnnAssign)) else None
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                arm = arm._replace(literal=value.value)
            elif (literal := _branch_literal(branch.outcome)) is not None:
                arm = arm._replace(outcome=literal)
            passed = _passed_column(branch.outcome, junction.subject)
            if passed is not None and not arm.objects:
                arm = arm._replace(passed=passed)
            visit = partial(
                self._pairs_found, junction.subject, written, arm, pairs, unplaced
            )
            met, out = self.walk_up(owner, site.func, site.statement, visit)
            for hole in met:
                if hole not in holes:
                    holes.append(hole)
            ruled = ruled or out
        branch.history = sorted(
            pairs.values(), key=lambda one: (one.level, one.caller, one.point, one.call)
        )
        if ruled and not pairs:
            holes.append(HISTORY_RULED_OUT)
        if unplaced and not pairs:
            named = ", ".join(unplaced[:UNPLACED_NAMED])
            if len(unplaced) > UNPLACED_NAMED:
                named += f" and {len(unplaced) - UNPLACED_NAMED} more"
            holes.append(HISTORY_UNPLACED.format(calls=named))
        branch.history_hole = "; ".join(holes)

    def walk_up(
        self,
        owner: str,
        func: ast.AST,
        statement: ast.stmt,
        visit: Callable[[_Step], Union[bool, str]],
    ) -> tuple[list[str], bool]:
        """Walk up from the arm at *statement* of *owner*'s *func*, a level at a time (the module docstring's
        **Up from the arm**): *visit* each function reached, and go on up from one only where it returns False, or
        :data:`PASS_ON`: the way has passed a level with pairs, and its steps above say so (:attr:`_Step.passed`).
        The functions the ways that have passed one reach are seen apart from the others', so that the ways that
        have passed none walk as if none went on: a caller one of them reaches first is still reached by the others.

        Returns the caps the walk met (:data:`HISTORY_DEPTH`, :data:`HISTORY_WIDE`), in the order met, and whether
        what the calls on a way hand ruled a way out.
        """
        holes: list[str] = []
        ruled = False
        seen = {owner}
        seen_passed: set[str] = set()
        # Each entry carries its way: the functions from the arm's out to this one, each with its statement on the
        # way, and the call into each but this one (None where the call record places none).
        frontier: deque[_Step] = deque(
            [_Step(owner, func, statement, 0, ((owner, statement),), ())]
        )
        while frontier:
            step = frontier.popleft()
            here, _func, _point, level, way, into, passed = step
            said = visit(step)
            if said is True:
                continue
            passed = passed or said == PASS_ON
            met = seen_passed if passed else seen
            if level >= MAX_DEPTH:
                if HISTORY_DEPTH not in holes:
                    holes.append(HISTORY_DEPTH)
                continue
            for caller, lines in self.callers.get(here, {}).items():
                if caller in seen or caller in met:
                    continue
                if len(met) >= MAX_FUNCTIONS:
                    if HISTORY_WIDE not in holes:
                        holes.append(HISTORY_WIDE)
                    continue
                held = self.funcs.get(caller)
                if held is None:
                    met.add(caller)
                    continue
                steps: list[tuple[ast.stmt, Optional[C.CallSite]]] = []
                out = False
                for line in lines:
                    up = self._statement(held[1], line)
                    if up is None:
                        continue
                    placed = self._sites_into(here, caller, line)
                    kept = next(
                        (
                            one
                            for one in placed
                            if not self._ruled_out(way, (*into, one))
                        ),
                        None,
                    )
                    if placed and kept is None:
                        out = True
                        continue
                    steps.append((up, kept))
                ruled = ruled or out
                if out and not steps:
                    # A way the calls rule out is not this arm's pass; another way may still reach the caller.
                    continue
                met.add(caller)
                for up, kept in steps:
                    frontier.append(
                        _Step(
                            caller,
                            held[1],
                            up,
                            level + 1,
                            (*way, (caller, up)),
                            (*into, kept),
                            passed,
                        )
                    )
        return holes, ruled

    def _pairs_found(
        self,
        subject: str,
        written: Optional[ast.expr],
        arm: "_Arm",
        pairs: dict[tuple[int, str, int, int], HistoryPair],
        unplaced: list[str],
        step: _Step,
    ) -> Union[bool, str]:
        """:meth:`walk_up`'s visit for the history pairs: the pairs at *step* into *pairs*, ``True`` where one of them
        may record the arm's row (:data:`HISTORY_ROW_SAME`, :data:`HISTORY_ROW_CAN`).  A level whose pairs all record
        other rows is passed (:data:`PASS_ON`) and the way goes on up, so that no such pair on a way to its top says
        the pass records none; its pairs are kept only on a way that has passed no level with pairs, as before, and a
        level above keeps only pairs at a level recording the arm's row.
        Where no pair records the arm's row, the calls there the record could not place go into *unplaced*."""
        found = self._pairs_at(
            step.owner, step.func, step.point, step.level, subject, written, arm, step
        )
        recording = any(pair.row in (HISTORY_ROW_SAME, HISTORY_ROW_CAN) for pair in found)
        # A way that has passed no level with pairs keeps them, whatever rows they record, as before; a way that has
        # keeps none -- they are other rows' -- and goes on only to find one recording the arm's.
        if found and (recording or not step.passed):
            # Above level 0 the pass reaches the call only where no function below leaves by a raise after its point.
            below = all(
                owner in self.funcs and not _raises_after(self.funcs[owner][1], statement)
                for owner, statement in step.way[:-1]
            )
            for pair in found:
                pair.taken = pair.taken and below
                # Read from the caller's own write of the arm's value: a raise below never reaches that write.
                pair.taken_if_landed = pair.taken_if_landed and (
                    below or (pair.level, pair.caller, pair.point, pair.call) in self._landed_up
                )
                pair.taken_if_changed = pair.taken_if_changed and below
                held = pairs.setdefault((pair.level, pair.caller, pair.point, pair.call), pair)
                held.taken = held.taken and pair.taken
                held.taken_if_landed = held.taken_if_landed and pair.taken_if_landed
                held.taken_if_changed = held.taken_if_changed and pair.taken_if_changed
                if held is not pair:
                    held.taken_tests = sorted(set(held.taken_tests) | set(pair.taken_tests))
                if held.taken or not (
                    held.taken_if_landed or held.taken_if_changed or held.taken_if_changed_with or held.taken_with
                ):
                    held.taken_tests = []
        if recording:
            return True
        for call in self._unplaced_at(step.owner, step.func, step.point):
            if call not in unplaced:
                unplaced.append(call)
        return PASS_ON if found else False

    def _pairs_at(
        self,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        level: int,
        subject: str,
        written: Optional[ast.expr],
        arm: "_Arm",
        step: Optional[_Step] = None,
    ) -> list[HistoryPair]:
        """The calls of *owner* that lead to a history row in one pass with *point*; *step*, the walk up's, says the
        way up from the arm (:meth:`_handed_up`)."""
        row = self.rows.get(owner)
        if row is None:
            return []
        candidates: dict[int, list[ReachCall]] = {}
        for call in row.calls:
            if not _in_pass(call):
                continue
            if call.to in self.writers or self._below(call):
                for line in call.lines or [call.line]:
                    candidates.setdefault(line, []).append(call)
        if not candidates:
            return []
        pairs: list[HistoryPair] = []
        # Per call line: the landed statements it covers where the value changed, with their tests
        # (taken_if_changed_with).
        covered: dict[int, tuple[dict[int, list[str]], Sequence[ast.stmt]]] = {}
        # Per call line: each segment of the object's way and the tests it runs under (taken_with).
        ways: dict[int, list[tuple[ast.stmt, _Tests]]] = {}
        for line, through in sorted(candidates.items()):
            site = mustprints._statement_at(func, line)
            if site is None or site is point:
                continue
            after, before = self._ordered(func, point, site)
            if not (after or before):
                continue
            if after and not before and _decided_against(func, point, site):
                # The literals the way from the point binds decide a test holding the call against it: the pass never
                # runs it (updateJobs' finished / cancelled / failed go to archiveJob at 663, never updateJob at 667).
                continue
            file = self.funcs[owner][0] if owner in self.funcs else ""
            taken = (after and _runs_on_every_way(func, point, site)) or (
                before and _passes(flow.passes_before, point, [site])
            )
            # The statements the arm hands its value to, where the arm's own function runs them: a test of one's row
            # count holds the call where the arm's write landed.  Read from each such statement on, not from the arm:
            # a way from the arm that never runs the statement lands nothing (kickExhaustedTasks_JEDI's SET text at
            # 1963, before the loop running its UPDATE at 1983).
            landed = (
                [
                    one
                    for one in (mustprints._statement_at(func, at) for at in sorted(arm.at | arm.flushed))
                    if one is not None
                ]
                if level == 0 and owner == arm.owner
                else self._landed_above(func, point, arm, step, subject)
                if level and step is not None
                else []
            )
            # A statement the literals the way from the point binds decide against runs on no way from it and lands
            # nothing: retryTask_JEDI's ``newTaskStatus = taskOldStatus`` hands the status to the UPDATE under ``if
            # newTaskStatus != taskOldStatus and ...:`` (5368) and to the one in its ``else`` (5385); only the second
            # runs.
            kept: list[ast.stmt] = []
            for one in landed:
                later, earlier = self._ordered(func, point, one)
                if not (later and not earlier and _decided_against(func, point, one)):
                    kept.append(one)
            landed = kept
            # The bindings making a new object (each callee a class's ``__init__``, as the reach row says):
            # resetDefinedJob's ``job = JobSpec()`` on the side of its count test saying the UPDATE changed a row.
            built = (
                frozenset(
                    id(statement)
                    for one in row.bindings
                    if one.how == BIND_RESULT
                    and one.to
                    and all(callee.rsplit(".", 1)[-1] == "__init__" for callee in one.to)
                    and (statement := mustprints._statement_at(func, one.line)) is not None
                )
                if landed and after
                else frozenset()
            )
            said: list[str] = []
            # A landed statement that is the call itself -- a flush the arm's value lands in, which leads to the
            # history row -- runs the call wherever it lands the value.
            taken_if_landed = taken or bool(
                landed
                and after
                and all(
                    one is site
                    or (
                        self._after(func, one, site)
                        and _runs_on_every_way(func, one, site, landed, built, said=said, file=file)
                    )
                    for one in landed
                )
            )
            if level and landed and taken_if_landed and not taken:
                self._landed_up.add((level, owner, point.lineno, line))
            # Where the arm's statement changed the value too: a test holding the call only where the value it
            # writes differs from the row's (updateJobStatus' ``oldJobStatus != jobStatus``) is passed as well.
            history_of = frozenset(
                self.subject_of[write].rpartition(".")[2]
                for call in through
                for write in ({f"{owner}:{line}"} if call.to in self.writers else self._below(call))
                if write in self.subject_of
            )
            # Each landed statement the call covers where the value changed, with the tests it takes from there: read
            # for every landed statement, so that another call of the arm may cover the rest (taken_if_changed_with).
            covering: dict[int, list[str]] = {}
            if landed and after and level == 0:
                changes = _Changing(
                    point,
                    history_of,
                    arm.passed,
                    arm.tables,
                    arm.keys,
                    HISTORY_KEYS.get(subject.rpartition(".")[0], ""),
                    arm.outcome,
                    arm.objects,
                )
                for one in landed:
                    taken_from: list[str] = []
                    if one is site or (
                        self._after(func, one, site)
                        and _runs_on_every_way(
                            func, one, site, landed, built, said=taken_from, file=file, changing=changes
                        )
                    ):
                        covering[id(one)] = taken_from
            said_changed = [test for one in landed for test in covering.get(id(one), [])]
            taken_if_changed = taken_if_landed or bool(landed and len(covering) == len(landed))
            if taken or not (taken_if_landed or taken_if_changed):
                said = []
            elif not taken_if_landed:
                said = said_changed
            began, ended = (
                transactions.around(func, site)
                if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef))
                else ([], [])
            )
            writes: set[str] = set()
            for call in through:
                writes |= (
                    {f"{owner}:{line}"}
                    if call.to in self.writers
                    else self._below(call)
                )
            # Where it does not write on every way: whether it does on every way its callee's statement changed the
            # value its history is of (updateTask_JEDI's record under ``statusUpdated``), and the tests that takes --
            # of the call, as writes_taken is, whatever attribute the arm writes.
            attributes = frozenset(self.subject_of[write].rpartition(".")[2] for write in writes if write in self.subject_of)
            row_said, row_why, held, start, steps, reached, same_why, row_ties, positions = self._row(
                level,
                owner,
                func,
                point,
                site,
                line,
                through,
                subject,
                written,
                arm,
                writes,
                step,
            )
            # The object's way, position by position -- a way through a collection holds it anew at each fill, alias
            # and turn --: the tests each segment runs under (:func:`_runs_where`), read for taken there and, at level
            # 0, for the calls covering the arm's row together (taken_with).  A same way through a collection runs the
            # call with other rows on other ways: its taken is read along the positions, never from the point to the
            # call, and a segment no tests reach leaves it can.
            if row_said == HISTORY_ROW_SAME and after and not before and (positions or (level == 0 and not taken)):
                starts = [point, *(one.at for one in positions)]
                ends = [*(one.at for one in positions), site]
                turned = [one.loop for one in positions] + [None]
                segments = [
                    _runs_where(func, first, then, () if loop is None else (loop,))
                    for first, then, loop in zip(starts, ends, turned, strict=True)
                ]
                if all(one is not None for one in segments):
                    ways[line] = [(first, cast(_Tests, one)) for first, one in zip(starts, segments, strict=True)]
                elif positions:
                    unreached = next(then for then, one in zip(ends, segments, strict=True) if one is None)
                    row_said, row_ties, same_why = (
                        HISTORY_ROW_CAN,
                        [],
                        f"no way runs {owner}:{_line_of(unreached)} on the object's way",
                    )
            elif row_said == HISTORY_ROW_SAME and positions:
                row_said, row_ties, same_why = HISTORY_ROW_CAN, [], "the call may run before the point"
            if positions and row_said == HISTORY_ROW_SAME:
                taken = not any(one for _first, one in ways[line])
                taken_if_landed = taken_if_changed = taken
                said = []
                covering = {}
            # Where the call writes other objects' records too, only the writes the arm's object reaches count for
            # writes_taken and writes_taken_if_changed: the row is read on those (:meth:`_not_same`).
            counted = (
                frozenset(reached)
                if row_said == HISTORY_ROW_SAME and reached and not writes <= set(reached)
                else None
            )
            writing = [self._call_writes(func, call, line, counted, owner) for call in through]
            writes_taken = all(writes for writes, _given in writing)
            changing = (
                []
                if writes_taken
                else [self._call_writes_if_changed(func, call, line, attributes, counted, owner) for call in through]
            )
            writes_taken_if_changed = bool(changing) and all(writes for writes, _tests in changing)
            runs, runs_in, run_hole = self._runs_at(owner, func, point)
            key = HISTORY_KEYS.get(subject.rpartition(".")[0], "")
            rekeyed = (
                self._rekeyed(owner, func, point, site, start, steps, key)
                if row_said in (HISTORY_ROW_SAME, HISTORY_ROW_CAN) and key
                else []
            )
            carries = (
                self._carries(
                    owner, func, point, level, subject, site, after, before, reached
                )
                if row_said in (HISTORY_ROW_SAME, HISTORY_ROW_CAN)
                else {}
            )
            pairs.append(
                HistoryPair(
                    level=level,
                    caller=owner,
                    point=point.lineno,
                    call=line,
                    callee=through[0].callee,
                    order=HISTORY_EITHER
                    if after and before
                    else HISTORY_AFTER
                    if after
                    else HISTORY_BEFORE,
                    history=sorted(
                        {
                            self.subject_of[write]
                            for write in writes
                            if write in self.subject_of
                        }
                    ),
                    writes=sorted(writes),
                    row=row_said,
                    row_why=row_why,
                    same_why=same_why,
                    object=held,
                    row_via=[step.said() for step in steps],
                    row_ties=row_ties,
                    rekeyed=rekeyed,
                    carries=carries,
                    runs=runs,
                    runs_in=runs_in,
                    run_hole=run_hole,
                    taken=taken,
                    taken_if_landed=taken_if_landed,
                    taken_if_changed=taken_if_changed,
                    taken_tests=sorted(set(said)),
                    lands=sorted({one.lineno for one in landed}),
                    writes_taken=writes_taken,
                    writes_given=sorted({one for _writes, given in writing for one in given}) if writes_taken else [],
                    writes_taken_if_changed=writes_taken_if_changed,
                    writes_if_changed=(
                        sorted({one for _writes, tests in changing for one in tests}) if writes_taken_if_changed else []
                    ),
                    begins=began,
                    ends=ended,
                )
            )
            covered[line] = (covering, landed)
        if level == 0:
            _cover_together(pairs, covered)
            _cover_ways(pairs, ways, self.funcs[owner][0] if owner in self.funcs else "")
        return pairs

    def _landed_above(
        self,
        func: ast.AST,
        point: ast.stmt,
        arm: "_Arm",
        step: _Step,
        subject: str,
    ) -> list[ast.stmt]:
        """Above level 0, the statements of the caller after *point* -- its call on the way to the arm -- running a
        text with a bind filled by the attribute the arm wrote, read off the object handed down (:meth:`_handed_up`),
        neither bound again nor written between: where the arm's value lands in its row.
        setScoutJobDataToTasks_JEDI's UPDATE at 3605 with ``varMap[":newStatus"] = taskSpec.status``, after
        setScoutJobData_JEDI's ``taskSpec.status = "exhausted"``.

        Or a bind filled by a name an ``if`` testing the attribute against the arm's literal (:attr:`_Arm.literal`)
        binds to that literal (:func:`_carried`), the attribute neither bound again nor written between *point* and the test, the
        name not bound again between its binding and the fill: prepareTasksToBeFinished_JEDI's UPDATE at 4075 with
        ``varMap[":status"] = newTaskStatus`` after ``if taskSpec.status == "exhausted": newTaskStatus = "exhausted"``.
        The value lands there on the ways through that binding."""
        top, why = self._handed_up(arm, step)
        if why or not top or not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return []
        chain = f"{top}.{subject.rpartition('.')[2]}"
        root = objects.root_name(chain)
        changes: list[ast.AST] = [
            *(one.site for one in pathcond.bindings(func, root) if not one.nested),
            *_chain_assigned(func, chain),
        ]
        carried = (
            {
                name: bound
                for name, (test, bound) in _carried(func, chain, arm.literal).items()
                if self._after(func, point, test)
                and not [one for one in reaching_from(point, test, changes) if one is not point]
            }
            if arm.literal is not None
            else {}
        )
        fills = [
            node
            for node in C.own_nodes(func)
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Subscript)
            and isinstance(node.targets[0].value, ast.Name)
            and isinstance(node.targets[0].slice, ast.Constant)
            and isinstance(node.targets[0].slice.value, str)
            and (ast.unparse(node.value) == chain or (isinstance(node.value, ast.Name) and node.value.id in carried))
        ]
        if not fills:
            return []
        attribute = subject.rpartition(".")[2].lower()
        found: list[ast.stmt] = []
        for run in sql.executions(func):
            statement = mustprints._statement_at(func, run.call.lineno)
            if statement is None or not run.varmap or not self._after(func, point, statement):
                continue
            # Only a bind the statement writes the attribute's column with (``SET status=:status``): one its WHERE
            # tests (prepareTasksToBeFinished_JEDI's unlock, ``... AND status=:status``) lands nothing.
            try:
                written = {
                    value.text
                    for write in sqltext.writes(run.reading)
                    for column, value in write.columns.items()
                    if value.kind == "bind" and column.lower() == attribute
                }
            except Exception:  # noqa: BLE001 -- a text not read writes nothing the reading can name
                written = set()
            for fill in fills:
                target = fill.targets[0]
                assert isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name)
                assert isinstance(target.slice, ast.Constant)
                if target.value.id != run.varmap or str(target.slice.value) not in written:
                    continue
                binds = sql.bound_values(func, run.varmap, str(target.slice.value), run.window, across=True, at=run)
                if not any(bind.value is fill.value for bind in binds):
                    continue
                if isinstance(fill.value, ast.Name) and fill.value.id in carried:
                    name, bound = fill.value.id, carried[fill.value.id]
                    others = [one.site for one in pathcond.bindings(func, name) if not one.nested and one.site is not bound]
                    lands = not [one for one in reaching_from(bound, fill, others) if one is not bound]
                else:
                    lands = not [one for one in reaching_from(point, fill, changes) if one is not point]
                if lands:
                    found.append(statement)
                    break
        return found

    def _ordered(
        self, func: ast.AST, point: ast.stmt, site: ast.stmt
    ) -> tuple[bool, bool]:
        """Whether *site* can run after *point* in one pass of *func*, and whether before it."""
        return self._after(func, point, site), self._after(func, site, point)

    def _after(self, func: ast.AST, point: ast.stmt, site: ast.stmt) -> bool:
        """Whether *site* can run after *point* in one pass of *func*, kept: the flow of each site as the write is a
        flow of its own, and a reader asking only after does not build it."""
        key = (id(func), id(point), id(site))
        if key not in self._afters:
            if id(func) not in self._kills:
                self._kills[id(func)] = [bound.statement for bound in self.built(func)]
            around = _loops(point, func)
            both = [
                loop
                for loop in _loops(site, func)
                if any(loop is one for one in around)
            ]
            self._afters[key] = bool(
                reaching(site, [point], [*self._kills[id(func)], *both])
            )
        return self._afters[key]

    def _unplaced_at(self, owner: str, func: ast.AST, point: ast.stmt) -> list[str]:
        """The calls of *owner* the reach record holds as holes, in one pass with *point*,
        named as a function that leads to a history write is.

        ``add_sub.main`` sets a co-jumbo job ``closed`` and archives it through
        ``taskBuffer.archiveJobs``, whose receiver is declared ``Any``: the record
        places no callee, so the walk finds no history call, and an empty list
        with no hole beside it says the pass writes none.  A hole named as no
        such function is -- a logger's ``debug``, a list's ``append`` -- is no
        way to one, by the only thing the record knows of it.
        """
        row = self.rows.get(owner)
        if row is None:
            return []
        if self._leading is None:
            # The functions every history write is below, and the writers themselves.
            self._leading = {
                _method_name(caller)
                for (caller, _cls), writes in self.below.items()
                if writes
            } | {_method_name(writer) for writer in self.writers}
        found: list[str] = []
        for hole in row.holes:
            if hole.callee.rpartition(".")[2] not in self._leading:
                continue
            site = mustprints._statement_at(func, hole.line)
            if site is None or site is point:
                continue
            if any(self._ordered(func, point, site)):
                found.append(f"{owner.rpartition('::')[2]}:{hole.line} {hole.callee}")
        return found

    def _row(
        self,
        level: int,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        line: int,
        through: list[ReachCall],
        subject: str,
        written: Optional[ast.expr],
        arm: "_Arm",
        writes: set[str],
        step: Optional[_Step] = None,
    ) -> tuple[str, str, str, str, list[_WayStep], dict[str, _Reached], str, list[HistoryRowTie], list[_Position]]:
        """Whether the history row is the arm's row: ``(row, why, object, the path the way starts by, its steps, the
        writes the object reaches, why a can way is not one the object must take, the row ties a same way used, where
        a same way through a collection holds the object anew in the caller)``."""
        direct = [call for call in through if call.to in self.writers]
        if level == 0 and direct and written is not None:
            row, why = self._in_place(func, point, site, line, direct, subject, written)
            if row == HISTORY_ROW_SAME:
                held = arm.objects | {ast.unparse(written)}
                reached = {
                    f"{owner}:{line}": _Reached(
                        owner, line, direct[0].to, held, held, {}
                    )
                }
                return row, why, ast.unparse(written), ast.unparse(written), [], reached, "", [], []
            if not row.startswith(ROW_ANOTHER):
                return row, why, "", "", [], {}, "", [], []
            found = self._followed(level, owner, point, line, subject, arm, writes)
            if found[0] != HISTORY_ROW_CAN:
                return row, why, "", "", [], {}, "", [], []
            return self._must(found, level, owner, func, point, site, subject, arm, writes, step)
        found = self._followed(level, owner, point, line, subject, arm, writes)
        if (
            level == 0
            and direct
            and written is None
            and owner == arm.owner
            and found[0] == HISTORY_ROW_CAN
            and self._keyed_in_place(func, site, line, direct, subject, arm)
        ):
            return (HISTORY_ROW_SAME, "", *found[2:], "", [], [])
        return self._must(found, level, owner, func, point, site, subject, arm, writes, step)

    def _must(
        self,
        found: tuple[str, str, str, str, list[_WayStep], dict[str, _Reached]],
        level: int,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        subject: str,
        arm: "_Arm",
        writes: set[str],
        step: Optional[_Step],
    ) -> tuple[str, str, str, str, list[_WayStep], dict[str, _Reached], str, list[HistoryRowTie], list[_Position]]:
        """*found*, :meth:`_followed`'s, read ``same`` where its way is one the object must take
        (:meth:`_not_same`), else with why not; and the row ties the same way used, and where a way through a
        collection holds the object anew."""
        if found[0] != HISTORY_ROW_CAN:
            return (*found, "", [], [])
        row, _why, said, start, steps, reached = found
        ties: list[HistoryRowTie] = []
        positions: list[_Position] = []
        why = self._not_same(
            level, owner, func, point, site, subject, arm, writes, start, steps, reached, step, ties, positions
        )
        if why:
            return (*found, why, [], [])
        return HISTORY_ROW_SAME, "", said, start, steps, reached, "", ties, positions

    def _not_same(
        self,
        level: int,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        subject: str,
        arm: "_Arm",
        writes: set[str],
        start: str,
        steps: list[_WayStep],
        reached: dict[str, _Reached],
        step: Optional[_Step],
        ties: list[HistoryRowTie],
        positions: list[_Position],
    ) -> str:
        """Why the can way :meth:`_followed` found is not one the arm's object must take; empty where it is, the
        history row then the arm's: a write of *writes* is reached -- one it does not reach is another object's
        record (archiveJob's of its downstream jobs at 1392, beside the job's own at 1850), and writes_taken /
        writes_taken_if_changed are read with the reached ones alone --; each call up from the arm hands the object
        whole, as the receiver or a parameter the function below binds again on no way before its statement on the
        way (:meth:`_handed_up`); the caller binds the path the way starts by again on no way between the point and
        the call, in either order (as :meth:`_in_place`), nor writes it where it is an attribute chain; each step
        down hands the parameter itself, bound again on no way from the callee's entry to its next step -- an alias
        only where it has one binding -- or a pack's tie (``job.pack(res)``, the object's key holding the name the
        select's bind holds, put in *ties*), neither bound again on a way from the pack to the call --, or the one
        element of a list display the callee's loop over the parameter binds (:meth:`_one_element_turn`); an alias
        stepped back, the held object's key set from a value (archiveJob's
        ``dJob.PandaID`` from ``downID`` at 1371), where neither is bound again before the call --; and the writer is
        keyed by the held name's key attribute, or by the held
        key.  ``JobGeneratorThread.runImpl`` sets ``taskSpec.status`` at 810 and hands ``taskSpec`` to
        ``updateTask_JEDI`` at 949, which hands it on to the one that records ``taskSpec.jediTaskID`` at
        task_complex_module.py:1570.

        A way through a collection the caller puts the object in (its *bag*) is one it must take where each step
        holds it: the fill puts the held name itself in (``update_jobs.append(job)``, the step's path ``L[]``; the
        name bound again on no way from the last position); an alias of the bag (``update_jobs = new_update_jobs``)
        names it anew; a ``for`` over the bag holds the object by its target in the turn holding it, from its body's
        first statement; the bag handed whole to a call is the callee's parameter, which its next step loops over or
        hands on whole.  Between two of them the bag is bound again on no way and cut on none (:func:`_bag_cuts`),
        and a loop over it -- the caller's or a callee's -- leaves no turn early (:func:`_leaves_early`).  Each fill,
        alias and turn in the caller goes into *positions*: the pair's taken is read along them
        (:meth:`_pairs_at`).  setupper.update_jobs' 174 puts the job in update_jobs at 175; 204's turn holding it hands
        ``[job]`` at 207 or puts it in new_update_jobs at 213, which 214 names update_jobs and 221 hands whole to
        updateJobs.  A collection a callee fills, one a display put in holds (storeJobs'
        ``params_for_bulk_insert.append([job, ...])``), a returned object, an alias bound otherwise (TaskRefiner's
        ``tmpTaskSpec``, a new ``JediTaskSpec()`` on one side of an ``if``) are ways it may take."""
        if not reached:
            return f"another write {sorted(writes)[0]}" if writes else "no write reached"
        if level:
            top, why = self._handed_up(arm, step)
            if why:
                return why
        held = _unversioned(start)
        key = HISTORY_KEYS.get(subject.rpartition(".")[0], "")
        if level and held not in (top, f"{top}.{key}"):
            return f"the way starts by {held}, not {top}"
        firsts = [
            one
            for one in (
                [self._statement(func, at) for at in sorted(arm.at)]
                if level == 0 and not arm.objects and arm.at
                else [point]
            )
            if one is not None
        ]
        here = owner
        past = -1
        # The collection holding the object, in *here*: empty while a name holds it.
        bag = ""
        # The caller's loop whose turn holds the object by its target.
        turn: Optional[Union[ast.For, ast.AsyncFor]] = None
        for index, one in enumerate(steps):
            if index <= past:
                continue
            if bag or (one.kind == BIND_FILL and one.owner == owner and here == owner):
                found = self._bag_step(
                    owner, func, point, held, bag, here, turn, firsts, one, steps[index + 1 : index + 2], positions
                )
                if isinstance(found, str):
                    return found
                held, bag, here, turn, firsts, skip = found
                past = index + skip
                continue
            if one.kind == _KEYED:
                if _unversioned(one.path) not in (held, f"{held}.{key}"):
                    return f"keyed by {one.path} at {one.owner}:{one.line}"
                if one.owner == owner and self._held_moved(func, held, firsts, site, turn):
                    return f"{held} bound again between"
                return ""
            if one.kind == _CALL:
                if one.owner == owner and self._held_moved(func, held, firsts, site, turn):
                    return f"{held} bound again between"
                taken = _unversioned(one.path)
                name, _dot, rest = taken.partition(".")
                after = steps[index + 1] if index + 1 < len(steps) else None
                turned = self._one_element_turn(one, after, held, taken)
                if turned:
                    # ``updateJobs([job], False)``: the one element of the display is what each turn of the
                    # callee's loop over it holds.
                    held, here, past = turned, one.callee, index + 1
                    continue
                if not name.isidentifier() or rest not in ("", key):
                    return f"handed as {taken} at {one.owner}:{one.line}"
                callee = self.funcs.get(one.callee)
                then = (
                    mustprints._statement_at(callee[1], after.line)
                    if callee is not None and after is not None and after.owner == one.callee
                    else None
                )
                if callee is None or then is None:
                    return f"the step after {one.owner}:{one.line} not read"
                if _bound_before(callee[1], name, then):
                    return f"{name} bound again in {one.callee}"
                held, here = taken, one.callee
                continue
            if one.kind == BIND_ALIAS:
                name = _unversioned(one.path)
                where = self.funcs.get(one.owner)
                selects = self._pack_selects(one) if one.owner == owner else ()
                if where is None or (not selects and len(_own_binding_sites(where[1], name)) != 1):
                    return f"alias {name} bound otherwise"
                if one.owner == owner and self._held_moved(func, held, firsts, site, turn):
                    return f"{held} bound again between"
                if selects:
                    # resetDefinedJob's ``job.pack(res)``: ``job.PandaID`` holds what ``:PandaID`` held, ``pandaID``,
                    # where neither is bound again on a way from the pack to the call -- the object's bindings before
                    # the pack (``job = None``) are on no such way.
                    pack = self._statement(func, one.line)
                    if pack is None or any(self._changed_between(func, path, [pack], site) for path in (name, held)):
                        return f"{name} or {held} bound again after {one.owner}:{one.line}"
                    file = one.owner.partition("::")[0]
                    ties.append(
                        HistoryRowTie(
                            pack=f"{file}:{one.line}",
                            field=name,
                            name=held,
                            selects=[f"{file}:{select}" for select in selects],
                        )
                    )
                    # The object's key is the arm's from the pack on: the steps after it read it from there.
                    firsts = [pack]
                held = name
                continue
            if one.kind == f"{BIND_ALIAS} back" and one.owner == owner:
                # The object's key set from a value -- archiveJob's ``dJob.pack(resJob[0])``, the row its SELECT
                # read by ``downID``: ``dJob.PandaID`` holds ``downID`` -- is that value where neither the object
                # nor the value is bound again, nor the key written, between the alias and the call.
                value = _unversioned(one.path)
                row = self.rows.get(owner)
                names = {
                    _unversioned(binding.name)
                    for binding in (row.bindings if row is not None else [])
                    if binding.line == one.line and binding.how == BIND_ALIAS and _unversioned(binding.path) == value
                }
                alias = mustprints._statement_at(func, one.line)
                # The way holds the object's key itself (``dJob.PandaID``) or the object (``dJob``).
                keyed = held if held.endswith(f".{key}") else f"{held}.{key}"
                if not key or names != {keyed} or alias is None:
                    return f"{one.kind} {value} at {one.owner}:{one.line}"
                if self._changed_between(func, keyed, [alias], site) or self._changed_between(
                    func, value, [alias], site
                ):
                    return f"{keyed} or {value} bound again after {one.owner}:{one.line}"
                held = value
                continue
            return f"{one.kind or 'a step'} at {one.owner}:{one.line}"
        return f"no key at {here}"

    def _bag_step(
        self,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        held: str,
        bag: str,
        here: str,
        turn: Optional[Union[ast.For, ast.AsyncFor]],
        firsts: list[ast.stmt],
        one: _WayStep,
        following: list[_WayStep],
        positions: list[_Position],
    ) -> Union[str, tuple[str, str, str, Optional[Union[ast.For, ast.AsyncFor]], list[ast.stmt], int]]:
        """:meth:`_not_same`'s step *one* of a way through a collection: ``(the name holding the object, the
        collection holding it, the function they are in, the caller's loop whose turn holds it, where the caller's
        next step is read from, how many steps after *one* were read with it)``; else why the step is not one the
        object must take.  *following* is the step after *one*, where there is one."""
        where = func if here == owner else (self.funcs[here][1] if here in self.funcs else None)
        at = self._statement(where, one.line) if where is not None else None
        if where is None or at is None:
            return f"{one.kind or 'a step'} at {one.owner}:{one.line} not read"
        if not bag:
            # ``update_jobs.append(job)``: the collection holds the object from here on.
            name = _bag_name(one.path)
            if not name or not _puts(at, name, held) or (not positions and firsts != [point]):
                return f"{one.kind} at {one.owner}:{one.line}"
            if self._held_moved(func, held, firsts, at, turn):
                return f"{held} bound again between"
            positions.append(_Position(at))
            return held, name, here, turn, [at], 0
        if here == owner:
            if _bag_cut(func, bag, firsts[0], at):
                return f"{bag} bound again or cut between {owner}:{_line_of(firsts[0])} and {one.line}"
        elif _bag_cut_before(where, bag, at):
            return f"{bag} bound again or cut in {here} before {one.line}"
        if one.kind == BIND_ALIAS and here == owner:
            # ``update_jobs = new_update_jobs``: the collection is named anew.
            name = _bag_name(one.path)
            if not name or not _aliases(at, name, bag):
                return f"alias {one.path} at {one.owner}:{one.line}"
            positions.append(_Position(at))
            return held, name, here, turn, [at], 0
        if one.kind == BIND_ELEMENT and here == owner:
            # ``for job in update_jobs:``: the turn holding the object holds it by the loop's target.
            loop = _loop_over(at, bag)
            if loop is None or not _loop_target(loop) or _loop_target(loop) != _unversioned(one.path):
                return f"element {one.path} at {one.owner}:{one.line}"
            if _leaves_early(loop) or _bag_cut_in(func, bag, loop):
                return f"the loop at {one.owner}:{one.line} may leave the object's turn unrun"
            positions.append(_Position(loop.body[0], loop))
            return _loop_target(loop), "", here, loop, [loop.body[0]], 0
        if one.kind == _CALL:
            # ``self.task_buffer.updateJobs(update_jobs, True)``: the callee's parameter is the collection.
            parameter = _bag_name(one.path)
            callee = self.funcs.get(one.callee)
            then = following[0] if following else None
            if (
                not parameter
                or callee is None
                or then is None
                or then.owner != one.callee
                or not _hands_name(at, one.line, callee[1], parameter, bag)
            ):
                return f"handed as {one.path} at {one.owner}:{one.line}"
            next_at = self._statement(callee[1], then.line)
            if next_at is None:
                return f"the step after {one.owner}:{one.line} not read"
            if then.kind == BIND_ELEMENT:
                loop = _loop_over(next_at, parameter)
                if loop is None or not _loop_target(loop) or _loop_target(loop) != _unversioned(then.path):
                    return f"element {then.path} at {then.owner}:{then.line}"
                if (
                    _bag_cut_before(callee[1], parameter, loop)
                    or _leaves_early(loop)
                    or _bag_cut_in(callee[1], parameter, loop)
                ):
                    return f"the loop at {then.owner}:{then.line} may leave the object's turn unrun"
                return _loop_target(loop), "", one.callee, turn, firsts, 1
            if then.kind == _CALL:
                return held, parameter, one.callee, turn, firsts, 0
            return f"{then.kind or 'a step'} at {then.owner}:{then.line}, the object in {parameter}"
        return f"{one.kind or 'a step'} at {one.owner}:{one.line}, the object in {bag}"

    def _held_moved(
        self,
        func: ast.AST,
        held: str,
        firsts: list[ast.stmt],
        site: ast.stmt,
        turn: Optional[Union[ast.For, ast.AsyncFor]],
    ) -> bool:
        """:meth:`_changed_between` of *held*; where *held* is the target of the loop whose turn holds the object
        (*turn*, on a way through a collection), whether *site* is out of that turn or *held* bound again in it
        between its first statement and *site* -- the loop's own binding of it is the turn's."""
        if turn is not None and held == _loop_target(turn):
            if not _under(site, turn):
                return True
            sites = [one for one in _own_binding_sites(func, held) if one is not turn]
            return bool(sites) and _bound_between(turn.body[0], site, sites)
        return self._changed_between(func, held, firsts, site)

    def _pack_selects(self, step: _WayStep) -> tuple[int, ...]:
        """The lines of the selects whose rows the pack at *step* reads, where *step* is an alias a pack ties
        (:attr:`PathBinding._selects`); empty for any other alias."""
        row = self.rows.get(step.owner)
        for binding in row.bindings if row is not None else []:
            if binding.line == step.line and binding.how == BIND_ALIAS and binding.name == step.path:
                if binding._selects:
                    return binding._selects
        return ()

    def _one_element_turn(self, call: _WayStep, after: Optional[_WayStep], held: str, taken: str) -> str:
        """The name the callee's loop binds the held object to, where *call* hands it as the one element of a list or
        tuple display (``self.taskBuffer.updateJobs([job], False)``, the way's ``jobs[0]``) and the next step is the
        callee's ``for`` over that parameter -- itself or ``enumerate`` of it -- binding the element: its one turn
        holds the object.  Empty where the parameter is bound again in the callee before the loop, or changed in place
        anywhere in it (a method called on it, a store into it, an augmented assignment, handed to a call): read
        without order, as a container's change."""
        match = re.fullmatch(r"(\w+)\[0\]", taken)
        caller = self.funcs.get(call.owner)
        callee = self.funcs.get(call.callee)
        if (
            match is None
            or after is None
            or after.kind != BIND_ELEMENT
            or after.owner != call.callee
            or caller is None
            or callee is None
        ):
            return ""
        parameter = match.group(1)
        node = next(
            (
                one
                for one in walk(caller[1])
                if isinstance(one, ast.Call)
                and one.lineno <= call.line <= (one.end_lineno or one.lineno)
                and _handed_display(one, callee[1], parameter, held)
            ),
            None,
        )
        loop = mustprints._statement_at(callee[1], after.line)
        if node is None or not isinstance(loop, (ast.For, ast.AsyncFor)):
            return ""
        iterated = loop.iter
        if isinstance(iterated, ast.Call) and _called(iterated) == "enumerate" and len(iterated.args) == 1:
            iterated = iterated.args[0]
        if not (isinstance(iterated, ast.Name) and iterated.id == parameter):
            return ""
        if _bound_before(callee[1], parameter, loop) or _changed_in_place(callee[1], parameter, loop):
            return ""
        return _unversioned(after.path)

    def _handed_up(self, arm: "_Arm", step: Optional[_Step]) -> tuple[str, str]:
        """The path the caller holds the arm's object by, where each call up from the arm hands it whole -- the
        receiver or a parameter, the path the function below holds it by -- and each function below binds that
        name again on no way from its entry to its statement on the way (``taskSpec.setOnHold()``: ``self``, set
        in ``setOnHold``); else ``("", why)``."""
        if step is None or len(step.way) < 2:
            return "", "the way up not kept"
        held = {_unversioned(one) for one in arm.objects | arm.keys}
        for index in range(len(step.way) - 1):
            below, statement = step.way[index]
            entry = self.funcs.get(below)
            if entry is None:
                return "", f"{below} not read"
            names = sorted(held & _parameter_names(entry[1]))
            if not names:
                return "", f"held in {below} by no parameter"
            for name in names:
                if _bound_before(entry[1], name, statement):
                    return "", f"{name} bound again in {below}"
            above, call = step.way[index + 1]
            lines = range(call.lineno, (call.end_lineno or call.lineno) + 1)
            row = self.rows.get(above)
            paths = {
                _unversioned(one.path)
                for one in (row.call_bindings if row is not None else [])
                if one.line in lines and one.to == below and one.parameter in names and not one.at
            }
            if len(paths) != 1:
                return "", f"held below what {above}:{call.lineno} hands"
            path = next(iter(paths))
            if not objects._plain(path) or "[" in path or path.startswith("<"):
                return "", f"held below what {above}:{call.lineno} hands"
            held = {path}
        return next(iter(held)), ""

    def _changed_between(self, func: ast.AST, path: str, firsts: list[ast.stmt], site: ast.stmt) -> bool:
        """Whether *path*'s root is bound again, or the path written where it is an attribute chain, on a way between
        one of *firsts* and *site*, in either order (:func:`_bound_between`)."""
        root = objects.root_name(path)
        sites: list[ast.AST] = [
            one
            for binding in pathcond.bindings(func, root)
            if not binding.nested and (one := _site_statement(binding.site)) is not None
        ]
        if "." in path:
            sites += _chain_assigned(func, path)
        return any(
            (self._after(func, first, site) and _bound_between(first, site, sites))
            or (self._after(func, site, first) and _bound_between(site, first, sites))
            for first in firsts
        )

    def _keyed_in_place(
        self,
        func: ast.AST,
        site: ast.stmt,
        line: int,
        direct: list[ReachCall],
        subject: str,
        arm: "_Arm",
    ) -> bool:
        """Whether an SQL arm's row is the history call's, the two in one function: the call names its row by the very
        name (or one object's attribute) the statements the arm hands its value to name theirs by, and the name is
        bound again on no way between each statement and the call, in the order they run (as :meth:`_in_place` reads
        an object arm's).  ``kickExhaustedTasks_JEDI``'s ``varMap[":jediTaskID"] = jediTaskID`` for 1983's ``UPDATE``
        and ``record_task_status_change(jediTaskID)`` at 1989, in one turn of ``for jediTaskID, splitRule in resTL``.
        An element of a list the statement keys its rows by is no such name: one row among others."""
        landed = [one for one in (mustprints._statement_at(func, at) for at in sorted(arm.at)) if one is not None]
        if not landed:
            return False
        named = self.rows[direct[0].to].function if direct[0].to in self.rows else ""
        call = next(
            (
                node
                for node in walk(site)
                if isinstance(node, ast.Call) and node.lineno == line and _called(node) == named
            ),
            None,
        )
        first = call.args[0] if call is not None and call.args else None
        if first is None or isinstance(first, ast.Starred):
            return False
        base = _root(first)
        recorded = self.writers[direct[0].to].rpartition(".")[0]
        # A key path names its root's binding where several are (``tmpPandaID@2438``, getJobs' loop); the call names
        # the variable, and no binding between the two is checked below.
        keys = {_unversioned(one) for one in arm.keys}
        if not isinstance(base, ast.Name) or ast.unparse(first) not in keys or recorded != subject.rpartition(".")[0]:
            return False
        sites: list[ast.AST] = [
            one
            for binding in pathcond.bindings(func, base.id)
            if not binding.nested and (one := _site_statement(binding.site)) is not None
        ]
        return not any(
            (self._after(func, one, site) and _bound_between(one, site, sites))
            or (self._after(func, site, one) and _bound_between(site, one, sites))
            for one in landed
        )

    def _in_place(
        self,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        line: int,
        direct: list[ReachCall],
        subject: str,
        written: ast.expr,
    ) -> tuple[str, str]:
        """The row read where the arm and the writer's call are in one function: ``(row, why)``."""
        named = self.rows[direct[0].to].function if direct[0].to in self.rows else ""
        call = next(
            (
                node
                for node in walk(site)
                if isinstance(node, ast.Call)
                and node.lineno == line
                and _called(node) == named
            ),
            None,
        )
        first = call.args[0] if call is not None and call.args else None
        if first is None or isinstance(first, ast.Starred):
            return "", ROW_NO_KEY
        root, base = _root(written), _root(first)
        if not (isinstance(root, ast.Name) and isinstance(base, ast.Name)):
            return "", ROW_NOT_A_NAME
        recorded = self.writers[direct[0].to].rpartition(".")[0]
        if root.id != base.id or recorded != subject.rpartition(".")[0]:
            return f"{ROW_ANOTHER}{ast.unparse(first)}", ""
        sites: list[ast.AST] = []
        for binding in pathcond.bindings(func, root.id):
            if (
                not binding.nested
                and (one := _site_statement(binding.site)) is not None
            ):
                sites.append(one)
        # Bound again on a way between the two, in the order they run: killJob's ``job = JobSpec()`` heads each turn
        # of its table loop, but the turn that wrote the arm leaves by ``break`` before ``record_job_status_change``.
        rebound = (self._after(func, point, site) and _bound_between(point, site, sites)) or (
            self._after(func, site, point) and _bound_between(site, point, sites)
        )
        if not rebound:
            return HISTORY_ROW_SAME, ""
        return "", ROW_REBOUND

    # -- what the row records ----------------------------------------------------------------------------------

    def _carries(
        self,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        level: int,
        subject: str,
        site: ast.stmt,
        after: bool,
        before: bool,
        reached: dict[str, _Reached],
    ) -> dict[str, list[str]]:
        """What the row each write of *reached* writes for the arm's object can record (:attr:`HistoryPair.carries`).

        The writer's value of its subject (:meth:`_recorded_from`) is read where the writer is called: its argument
        as the map reads a write's value (:meth:`_carried`), or the row it copies.  The object's own value is read
        as of where it is read -- in the caller, by its order from the point; below the call, by the call's.
        """
        carries: dict[str, list[str]] = {}
        for write, one in sorted(reached.items()):
            recorded = self.writers.get(one.writer, "")
            source = self._recorded_from(one.writer)
            there = self.funcs[one.owner][1]
            call = self._writer_call(there, one.line, one.writer)
            if source is None or call is None:
                carries[write] = []
                continue

            def read(
                at: ast.AST, memory: bool, one: _Reached = one, recorded: str = recorded
            ) -> list[str]:
                # The object's own value of the subject where *at* reads it: in memory, or the row's.
                statement = (
                    at if isinstance(at, ast.stmt) else mustprints._statement_of(at)
                )
                if statement is point:
                    later, earlier = True, False
                elif one.owner == owner and statement is not None:
                    later, earlier = self._ordered(func, point, statement)
                else:
                    later, earlier = after, before
                found = [HISTORY_CARRIES_OWN] if later else []
                if earlier:
                    found.append(HISTORY_CARRIES_PRIOR)
                if later and memory:
                    found += self._replacing(
                        owner, func, point, site, recorded, one, statement
                    )
                return found

            if source == "":
                carries[write] = sorted(set(read(call, False)))
                continue
            argument = self._argument(one.writer, call, source)
            if argument is None:
                carries[write] = []
                continue
            same = (
                self._same_binding(func, point)
                if level == 0 and one.owner == owner and subject == recorded
                else None
            )
            attr = recorded.rpartition(".")[2]
            arm = (func, point) if one.owner == owner else None
            carries[write] = sorted(
                set(self._carried(there, argument, attr, one.held, read, same, arm))
            )
        return carries

    def _recorded_from(self, writer: str) -> Optional[str]:
        """The parameter the history writer *writer* records its subject's value from -- the one its ``INSERT``
        binds the subject's column to, ``recordStatusChange``'s ``jobStatus`` --; ``""`` where the statement copies
        it from a row (``INSERT ... SELECT status FROM JEDI_Tasks``); None where neither is read."""
        if writer not in self._sources:
            self._sources[writer] = self._source_of(writer)
        return self._sources[writer]

    def _source_of(self, writer: str) -> Optional[str]:
        held = self.funcs.get(writer)
        subject = self.writers.get(writer, "")
        if held is None or not subject:
            return None
        func = held[1]
        attr = subject.rpartition(".")[2].lower()
        found: set[str] = set()
        for run in self._executed(func):
            try:
                read = sqltext.writes(run.reading)
            except Exception:  # noqa: BLE001 -- the record keeps no write of it
                return None
            for one in read:
                if (
                    one.kind != "insert"
                    or HISTORY_TABLES.get(one.table.rpartition(".")[2].lower())
                    != subject
                ):
                    continue
                given = next(
                    (
                        value
                        for column, value in one.columns.items()
                        if column.lower() == attr
                    ),
                    None,
                )
                if given is None or given.kind == "literal":
                    return None
                if given.kind != "bind":
                    found.add("")
                    continue
                for call in run.run_at:
                    for bind in _column_binds(func, run, call, attr):
                        name = bind.value
                        if not (
                            isinstance(name, ast.Name)
                            and keycolumns.is_parameter(func, name.id)
                            and not C._rebinds(func, name.id)
                        ):
                            return None
                        found.add(name.id)
        return found.pop() if len(found) == 1 else None

    def _writer_call(self, func: ast.AST, line: int, writer: str) -> Optional[ast.Call]:
        """The call of *writer* on *line* of *func*."""
        statement = self._statement(func, line)
        named = self.rows[writer].function if writer in self.rows else ""
        if statement is None or not named:
            return None
        return next(
            (
                node
                for node in walk(statement)
                if isinstance(node, ast.Call)
                and node.lineno == line
                and _called(node) == named
            ),
            None,
        )

    def _argument(
        self, writer: str, call: ast.Call, parameter: str
    ) -> Optional[ast.expr]:
        """What *call* hands *writer*'s *parameter*, by name or by its place after ``self``; None where it is not
        handed -- the default -- or a ``*`` stands at or before its place."""
        for keyword in call.keywords:
            if keyword.arg == parameter:
                return keyword.value
        arguments = self.funcs[writer][1].args  # type: ignore[attr-defined]
        names = [one.arg for one in [*arguments.posonlyargs, *arguments.args]]
        row = self.rows.get(writer)
        if row is not None and row.cls:
            names = names[1:]
        if parameter not in names:
            return None
        index = names.index(parameter)
        if index >= len(call.args) or any(
            isinstance(one, ast.Starred) for one in call.args[: index + 1]
        ):
            return None
        return call.args[index]

    def _carried(
        self,
        func: ast.AST,
        expr: ast.expr,
        attr: str,
        held: frozenset[str],
        read: Callable[[ast.AST, bool], list[str]],
        same: Optional[Callable[[ast.expr], bool]],
        arm: Optional[tuple[ast.AST, ast.stmt]] = None,
        depth: int = 0,
    ) -> list[str]:
        """What *expr*, a history writer's argument in *func* or what one is bound from, can hold, as the map reads
        a write's value: the object's own *attr*, on a path *held* names (*read*); a name holding what the arm's
        own write is given (*same*); a literal as it settles; each binding of a local that reaches it, and each
        bind of a statement map's key, read on; else ``runtime(<expression>)``.  Where the arm's own statement
        (*arm*: its function and statement) binds the local, only the bindings a way from it brings are read: it,
        and those that can run after it (:meth:`_from_arm`)."""
        if (
            isinstance(expr, ast.Attribute)
            and expr.attr == attr
            and self.keys.paths.of(func, expr.value) & held
        ):
            return read(expr, True)
        if same is not None and same(expr):
            return [HISTORY_CARRIES_OWN]
        sites = (
            self._from_arm(arm[1], func, _bindings_at(func, expr))
            if isinstance(expr, ast.Name) and arm is not None and arm[0] is func
            else None
        )
        if sites is None:
            settled = self._settle(expr, func)  # type: ignore[arg-type]
            if settled:
                return list(settled)
        found: list[str] = []
        if depth < CARRIED_DEPTH:
            if isinstance(expr, ast.Name):
                for site in sites if sites is not None else _bindings_at(func, expr):
                    value = _bound_whole(site, expr.id)
                    found += (
                        [f"runtime({expr.id})"]
                        if value is None
                        else self._carried(
                            func, value, attr, held, read, same, arm, depth + 1
                        )
                    )
            elif (keyed := _bind_key(expr)) is not None:
                for bind in sql.bound_values(func, *keyed, at=expr):  # type: ignore[arg-type]
                    found += self._carried(
                        func, bind.value, attr, held, read, same, arm, depth + 1
                    )
        return found or [f"runtime({ast.unparse(expr)})"]

    def _from_arm(
        self, point: ast.stmt, func: ast.AST, sites: tuple[ast.AST, ...]
    ) -> Optional[tuple[ast.AST, ...]]:
        """Of the bindings *sites* of a local that reach a read, the ones a way from the arm at *point* brings to
        it, where *point* is one of them: it, and those that can run after it in one pass -- ``newJobStatus`` bound
        ``activated`` in one branch and ``throttled`` in the other, each arm's row records its own.  None where
        *point* binds none of them, or one is no statement."""
        if not any(site is point for site in sites) or not all(
            isinstance(site, ast.stmt) for site in sites
        ):
            return None
        return tuple(
            site
            for site in sites
            if site is point or self._after(func, point, site)  # type: ignore[arg-type]
        )

    def _same_binding(
        self, func: ast.AST, point: ast.stmt
    ) -> Callable[[ast.expr], bool]:
        """Whether a name holds what the arm at *point* writes: the name the arm assigns from, with the same
        bindings of it reaching both -- ``updateJobStatus`` binds ``:jobStatus`` to its parameter ``jobStatus``,
        and records ``jobStatus``."""
        given = (
            pathcond.written_value(point)
            if isinstance(point, (ast.Assign, ast.AnnAssign))
            else None
        )
        if not isinstance(given, ast.Name):
            return lambda _expr: False
        name = given.id
        bound = {id(one) for one in _bindings_at(func, given)}

        def same(expr: ast.expr) -> bool:
            return (
                isinstance(expr, ast.Name)
                and expr.id == name
                and bool(bound)
                and {id(one) for one in _bindings_at(func, expr)} == bound
            )

        return same

    def _replacing(
        self,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        subject: str,
        one: _Reached,
        at: Optional[ast.stmt],
    ) -> list[str]:
        """The outcomes of *subject*'s arms on the object that can replace its value between the point and a read
        at *at*: in the caller, after the point and before the read -- or before the call, where the read is below
        it --; in a function the call takes the object into, any."""
        attr = subject.rpartition(".")[2]
        end = at if one.owner == owner and at is not None else site
        found: list[str] = []
        for statement, outcome in self._arms.get((owner, subject), []):
            if statement is point or statement is end:
                continue
            if (
                self._writes_on(owner, statement, attr, one.caller)
                and self._after(func, point, statement)
                and self._after(func, statement, end)
            ):
                found.append(outcome)
        for below, held in sorted(one.below.items()):
            for statement, outcome in self._arms.get((below, subject), []):
                if self._writes_on(below, statement, attr, held):
                    found.append(outcome)
        return found

    def _writes_on(
        self, owner: str, statement: ast.stmt, attr: str, held: frozenset[str]
    ) -> bool:
        """Whether *statement* of *owner* assigns *attr*, or any attribute, on a path *held* names."""
        row = self.rows.get(owner)
        if row is None:
            return False
        lines = range(statement.lineno, (statement.end_lineno or statement.lineno) + 1)
        return any(
            one.line in lines
            and (attr in one.attrs or "*" in one.attrs)
            and one.path in held
            for one in row.assigns
        )

    # -- the arm's object followed into the pair's call ----------------------------------------------------------

    def _arm(
        self, owner: str, func: ast.AST, statement: ast.stmt, subject: str
    ) -> "_Arm":
        """What the arm at *statement* writes, as paths of its function: the object, else the row's key."""
        row = self.rows.get(owner)
        cls, _sep, attr = subject.rpartition(".")
        key = HISTORY_KEYS.get(cls, "")
        if row is None or not key:
            return _Arm(owner, frozenset(), frozenset())
        lines = range(statement.lineno, (statement.end_lineno or statement.lineno) + 1)
        held = {
            one.path for one in row.assigns if one.line in lines and attr in one.attrs
        }
        if not held:
            # A method of the object's class run on it: ``taskSpec.setOnHold()`` -- the callee the record places, else
            # (the calls not knowing the receiver's class) a method of that name the subject's class declares, the
            # junction having placed the arm on that class: JobGenerator's ``taskSpec.setOnHold()`` (643, pin s), its
            # taskSpec an element of ``ListWithLock.get``'s ``list[Any]``.
            held = {
                call.path
                for call in row.call_bindings
                if call.line in lines
                and call.parameter == "self"
                and (
                    (callee := self.rows.get(call.to)) is not None
                    and any(one.rpartition("::")[2] == cls for one in callee.classes)
                    or not call.to
                    and any(
                        f"{cls}.{name}" in self._method_names()
                        for name in _methods_called(statement, _unversioned(call.path))
                    )
                )
            }
        if held:
            return _Arm(
                owner,
                frozenset(held),
                frozenset(f"{one}.{key}" for one in held),
                frozenset(_saves(func, statement, held)),
                flushed=self._flushed_at(owner, func, statement, frozenset(held)),
            )
        # An SQL arm: the key of the row each call it gives the column's value to writes.
        keys: set[str] = set()
        at: set[int] = set()
        tables: set[str] = set()
        for write in row.writes:
            if not any(value.column.lower() == attr.lower() for value in write.columns):
                continue
            given = [
                line for line in write.lines if self._gives(func, statement, line, attr)
            ]
            if not given:
                continue
            named = [*write.keys, *(write.columns if write.kind == "insert" else [])]
            found = {found_path for value in named if (found_path := objects.key_path(value, key))}
            keys |= found
            if found:
                at.update(given)
                tables.add(write.table.rpartition(".")[2].lower())
        return _Arm(owner, frozenset(), frozenset(keys), frozenset(at), tables=frozenset(tables))

    # -- what the calls on a way up hand ------------------------------------------------------------------------

    def _target(self, owner: str) -> C.Target:
        if owner not in self._targets:
            file, func = self.funcs[owner]
            owned = self.types.method_class(file, func)
            self._targets[owner] = C.Target(file, func, owned[1] if owned else None)
        return self._targets[owner]

    def _sites_into(self, owner: str, caller: str, line: int) -> list[C.CallSite]:
        """The calls of *caller* on *line* that the call record places at *owner*."""
        if owner not in self._callers:
            self._callers[owner] = self.calls.callers(self._target(owner))
        func = self.funcs[caller][1]
        return [
            site
            for site in self._callers[owner]
            if site.func is func
            and site.call.lineno <= line <= (site.call.end_lineno or site.call.lineno)
        ]

    def _ruled_out(
        self,
        way: tuple[tuple[str, ast.stmt], ...],
        into: tuple[Optional[C.CallSite], ...],
    ) -> bool:
        """Whether what the calls *into* hand rules out a function's statement on *way* (:func:`pathcond.ruled_out_by`).

        Each function's parameters its tests read take the constant its route
        hands -- the call into it, then outward through each forwarder, as far
        as the calls are placed (:meth:`Calls.route_constant`).  A parameter
        the function binds again is not ruled on: what it was handed may not
        be what the test reads.
        """
        for index, (owner, statement) in enumerate(way[: len(into)]):
            route: list[C.CallSite] = []
            for one in into[index:]:
                if one is None:
                    break
                route.append(one)
            if not route:
                continue
            func = self.funcs[owner][1]
            if (owner, id(statement)) not in self._tested:
                self._tested[(owner, id(statement))] = C.tested_parameters(statement, func)
            tested = self._tested[(owner, id(statement))]
            if not tested:
                continue
            target = self._target(owner)
            constants = {
                name: value
                for name in tested
                if (value := self.calls.route_constant(name, target, tuple(route)))
                is not C.UNSET
            }
            if constants and pathcond.ruled_out_by(statement, func, constants):
                return True
        return False

    def _follow(
        self, owner: str, path: str, states: int = objects.MAX_STATES
    ) -> objects.ObjectReach:
        if (owner, path, states) not in self._follows:
            self._follows[(owner, path, states)] = objects.follow(
                self.rows, owner, path, states, self._held_kept
            )
        return self._follows[(owner, path, states)]

    def _key_parameter(self, writer: str) -> str:
        """The parameter a history writer takes its row's key as: its first after ``self``."""
        held = self.funcs.get(writer)
        if held is None:
            return ""
        arguments = held[1].args  # type: ignore[attr-defined]
        names = [one.arg for one in [*arguments.posonlyargs, *arguments.args]]
        row = self.rows.get(writer)
        if row is not None and row.cls:
            names = names[1:]
        return names[0] if names else ""

    def _handed(
        self, owner: str, point: ast.stmt, arm: "_Arm"
    ) -> tuple[dict[str, int], dict[str, int]]:
        """The caller's paths whose follow through the call at *point* holds the arm's object, and its key.

        Each with 0 where it is a path the call is handed or a name bound to
        what it returns, 1 where it is below one or an element of one: what
        comes out of the call is read as what goes in -- ``doGenerate``'s
        jobs come back to ``runImpl`` as the elements of ``pandaJobs``.
        Kept: every arm walking up through the call asks it again.
        """
        key = (owner, id(point), arm.owner, arm.objects, arm.keys)
        if key not in self._handeds:
            self._handeds[key] = self._handed_at(owner, point, arm)
        return self._handeds[key]

    def _handed_at(
        self, owner: str, point: ast.stmt, arm: "_Arm"
    ) -> tuple[dict[str, int], dict[str, int]]:
        here = self.rows[owner]
        lines = range(point.lineno, (point.end_lineno or point.lineno) + 1)
        at = [
            call
            for call in here.call_bindings
            if call.line in lines
            and call.to
            and call.parameter
            and not call.parameter.startswith("*")
        ]
        handed = {call.path for call in at}
        results = {
            binding.name
            for binding in here.bindings
            if binding.how == BIND_RESULT and binding.line in lines
        }
        recorded = (
            {one.path for one in here.assigns}
            | {one.path for one in here.bindings}
            | {one.name for one in here.bindings}
            | {one.path for one in here.call_bindings}
        )

        def around(paths: set[str]) -> list[str]:
            # The paths, the recorded paths below them, and the element of each.
            below = {
                one
                for one in recorded
                if any(objects._under(path, one) is not None for path in paths)
            }
            return sorted(paths | below | {one + "[]" for one in paths | below})

        held_objects: dict[str, int] = {}
        held_keys: dict[str, int] = {}

        def found(reach: objects.ObjectReach, start: str, rank: int) -> None:
            for path in reach.held.get(arm.owner, ()):
                for target, into in (
                    (arm.objects, held_objects),
                    (arm.keys, held_keys),
                ):
                    for one in target:
                        rest = objects._under(path, one)
                        if rest is not None:
                            into[start + rest] = min(into.get(start + rest, rank), rank)

        for start in around(handed):
            held, _spent = objects._held(here, {start})
            for call in at:
                for one in held:
                    rest = objects._under(call.path, one)
                    if rest is not None:
                        found(
                            self._follow(call.to, call.parameter + call.at + rest),
                            start,
                            0 if start in handed else 1,
                        )
        for start in around(results):
            found(self._follow(owner, start), start, 0 if start in results else 1)
        return held_objects, held_keys

    def _followed(
        self,
        level: int,
        owner: str,
        point: ast.stmt,
        line: int,
        subject: str,
        arm: "_Arm",
        writes: set[str],
    ) -> tuple[str, str, str, str, list[_WayStep], dict[str, _Reached]]:
        """The arm's object followed from the caller into the call at *line*: ``(row, why, object, the path the way
        starts by, its steps, the writes it reaches)``.

        The way said is the first found; every write of *writes* whose key the object reaches by a way that runs in
        one pass is read on, for what its row records (:meth:`_carries`)."""
        cls = subject.rpartition(".")[0]
        key = HISTORY_KEYS.get(cls, "")
        here = self.rows.get(owner)
        if here is None or not (arm.objects or arm.keys):
            return "", ROW_NO_START, "", "", [], {}
        if level == 0:
            held_objects = dict.fromkeys(arm.objects, 0)
            held_keys = dict.fromkeys(arm.keys, 0)
        else:
            held_objects, held_keys = self._handed(owner, point, arm)
            if not (held_objects or held_keys):
                return "", ROW_NOT_HANDED, "", "", [], {}

        def order(held: dict[str, int]) -> list[str]:
            # The path the call is handed before one below it or an element of it, then the shorter, then the
            # wider: self.jobs[] -- any job -- before self.jobs[0].
            return sorted(
                held,
                key=lambda one: (
                    held[one],
                    objects._parts(one),
                    not objects._plain(one),
                    one,
                ),
            )

        starts: dict[str, str] = {}  # a path of the caller -> the object it says
        for one in order(held_objects):
            starts[one] = one
            starts.setdefault(f"{one}.{key}", one)
        for one in order(held_keys):
            starts.setdefault(one, one)
        another = ""
        hole = ""
        broke = ""
        first: Optional[tuple[str, str, list[_WayStep]]] = None
        reached: dict[str, _Reached] = {}
        func = self.funcs[owner][1]
        # Where the way starts: the point, or for an SQL arm the calls it gives its value to, where the row is written.
        firsts = [
            one
            for one in (
                [self._statement(func, at) for at in sorted(arm.at)]
                if level == 0 and not arm.objects and arm.at
                else [point]
            )
            if one is not None
        ]
        for start, said in starts.items():
            if len(reached) == len(writes):
                break
            # What the caller holds the object by: its own bindings, and what the calls it makes hand back.
            whole = self._follow(owner, start)
            held = set(whole.held.get(owner, ())) | {start}
            # A way that starts by an object's key reaches the object's row: the object holds it by its own paths too.
            own = (
                set(self._follow(owner, said).held.get(owner, ())) | {said}
                if said != start and said in held_objects
                else set()
            )
            for call in here.call_bindings:
                if call.line != line:
                    continue
                if call.to in self.writers and call.parameter == self._key_parameter(
                    call.to
                ):
                    holder = _holder(held, call.path)
                    if f"{owner}:{line}" in reached:
                        continue
                    if (
                        holder is not None
                        and self.writers[call.to].rpartition(".")[0] == cls
                    ):
                        steps, where = self._one_pass(
                            owner,
                            firsts,
                            start,
                            cast(
                                _Build,
                                lambda without, start=start, holder=holder, whole=whole, call=call: (
                                    None
                                    if (
                                        found := self._reached(
                                            owner, start, holder, whole, without
                                        )
                                    )
                                    is None
                                    else [*found, _WayStep(owner, line, _KEYED, call.path)]
                                ),
                            ),
                        )
                        if steps is not None:
                            first = first or (said, start, steps)
                            reached[f"{owner}:{line}"] = _Reached(
                                owner,
                                line,
                                call.to,
                                frozenset(held | own),
                                frozenset(held | own),
                                {},
                            )
                            continue
                        broke = broke or where
                        continue
                    another = another or call.path
                    continue
                for one in sorted(held):
                    rest = objects._under(call.path, one)
                    if rest is None:
                        continue
                    if not call.to:
                        hole = hole or call.why or "a hole"
                        continue
                    if not call.parameter or call.parameter.startswith("*"):
                        hole = hole or objects.NO_PARAMETER
                        continue
                    taken = call.parameter + call.at + rest
                    reach = self._follow(call.to, taken)
                    hole = hole or (reach.holes[0].how if reach.holes else reach.cut)
                    for write in sorted(writes):
                        if write in reached:
                            continue
                        target, _sep, at = write.rpartition(":")
                        paths = reach.held.get(target)
                        if not paths:
                            continue
                        for keyed in self.rows[target].call_bindings:
                            if (
                                str(keyed.line) != at
                                or keyed.to not in self.writers
                                or keyed.parameter != self._key_parameter(keyed.to)
                            ):
                                continue
                            holder = _holder(paths, keyed.path)
                            if (
                                holder is not None
                                and self.writers[keyed.to].rpartition(".")[0] == cls
                            ):
                                steps, where = self._one_pass(
                                    owner,
                                    firsts,
                                    start,
                                    cast(
                                        _Build,
                                        lambda without, start=start, one=one, call=call, taken=taken, whole=whole, reach=reach, target=target, holder=holder, keyed=keyed: (
                                            None
                                            if (
                                                found := self._way(
                                                    owner,
                                                    line,
                                                    start,
                                                    one,
                                                    call.to,
                                                    taken,
                                                    whole,
                                                    reach,
                                                    target,
                                                    holder,
                                                    without,
                                                )
                                            )
                                            is None
                                            else [
                                                *found,
                                                _WayStep(
                                                    target, keyed.line, _KEYED, keyed.path
                                                ),
                                            ]
                                        ),
                                    ),
                                )
                                if steps is not None:
                                    first = first or (said, start, steps)
                                    reached[write] = _Reached(
                                        target,
                                        keyed.line,
                                        keyed.to,
                                        frozenset(paths),
                                        frozenset(held),
                                        {
                                            one: frozenset(held_there)
                                            for one, held_there in reach.held.items()
                                        },
                                    )
                                    break
                                broke = broke or where
                                continue
                            another = another or keyed.path
        if first is not None:
            said, start, steps = first
            return HISTORY_ROW_CAN, "", said, start, steps, reached
        if broke:
            # The object reaches the call's key, by no way that runs in one pass: more than another key says.
            return "", ROW_NO_WAY.format(where=broke), "", "", [], {}
        if another:
            return f"{ROW_ANOTHER}{another}", "", "", "", [], {}
        if hole:
            return "", ROW_HOLE.format(why=hole), "", "", [], {}
        return "", ROW_NOT_TO_WRITER, "", "", [], {}

    def _steps(
        self, owner: str, start: str, path: str, reach: objects.ObjectReach
    ) -> list[_WayStep]:
        """How *owner*, holding the object by *start*, takes it to *path*: its bindings (``owner:line how path``),
        and where they alone do not, the bindings to the path that went into a call that handed the object back,
        the call (``owner:line <- callee path``), and the bindings from what it handed back."""
        return self._reached(owner, start, path, reach) or []

    def _reached(
        self,
        owner: str,
        start: str,
        path: str,
        reach: objects.ObjectReach,
        without: frozenset[tuple[str, int]] = frozenset(),
    ) -> Optional[list[_WayStep]]:
        """:meth:`_steps`, with the bindings on the lines *without* names left out, and ``None`` where *path* is not
        reached from *start*."""
        row = self.rows[owner]
        if any(one == owner for one, _line in without):
            row = row.model_copy(
                update={
                    "bindings": [
                        one for one in row.bindings if (owner, one.line) not in without
                    ]
                }
            )

        def said(steps: list[tuple[int, str, str]]) -> list[_WayStep]:
            return [_WayStep(owner, line, how, held) for line, how, held in steps]

        direct = objects.steps_to(row, start, path)
        if direct or path == start:
            return said(direct)
        for back, (at, callee, went) in sorted(
            reach.returned.get((owner, start), {}).items()
        ):
            into = objects.steps_to(row, start, went)
            tail = objects.steps_to(row, back, path)
            if (back == path or tail) and (went == start or into):
                return [
                    *said(into),
                    _WayStep(owner, at, _HANDED_BACK, back, callee),
                    *said(tail),
                ]
        return None

    def _way(
        self,
        owner: str,
        line: int,
        start: str,
        handed: str,
        callee: str,
        taken: str,
        whole: objects.ObjectReach,
        reach: objects.ObjectReach,
        target: str,
        holder: str,
        without: frozenset[tuple[str, int]] = frozenset(),
    ) -> Optional[list[_WayStep]]:
        """Each step the object takes from the caller's *start* to *holder* in *target*: bindings and calls, by the
        states it is in (:func:`bamboo.codemap.objects.way_to`), from the first of *target*'s that reaches *holder*;
        ``None`` where, with the bindings *without* names left out, a function on it does not take the object on."""
        into = self._reached(owner, start, handed, whole, without)
        if into is None:
            return None
        way = [*into, _WayStep(owner, line, _CALL, taken, callee)]
        states = [one for one in ((callee, taken), *reach.entered) if one[0] == target]
        state = next(
            (
                one
                for one in states
                if one[1] == holder
                or self._reached(target, one[1], holder, reach, without)
            ),
            states[0],
        )
        for (caller, entry), at, (into_state, path), given in objects.way_to(
            reach, state
        ):
            steps = self._reached(caller, entry, given, reach, without)
            if steps is None:
                return None
            way += steps
            way.append(_WayStep(caller, at, _CALL, path, into_state))
        last = self._reached(target, state[1], holder, reach, without)
        return None if last is None else way + last

    # -- a way that runs in one pass ------------------------------------------------------------------------------

    def _one_pass(
        self,
        owner: str,
        firsts: Sequence[ast.AST],
        start: str,
        build: _Build,
    ) -> tuple[Optional[list[_WayStep]], str]:
        """A way *build* makes that runs in one pass (:meth:`_breaks`), else ``(None, where it broke)``.

        Where an interval of the way does not hold, the binding step at its end -- else at its start -- is left out
        and the way made again: ``setup_jumbo_jobs`` puts a failed job into ``ng_jobs`` at 2051 or 2079, and the
        record's first way in is the append at 2001, which a job failed further down never runs.  A way with no
        binding step left to leave out does not run in one pass.
        """
        without: frozenset[tuple[str, int]] = frozenset()
        broke = ""
        while True:
            steps = build(without)
            if steps is None:
                return None, broke
            where, step = self._breaks(owner, firsts, start, steps)
            if not where:
                return steps, ""
            broke = broke or where
            if step is None or (step.owner, step.line) in without:
                return None, broke
            without = without | {(step.owner, step.line)}

    def _breaks(
        self, owner: str, firsts: Sequence[ast.AST], start: str, steps: list[_WayStep]
    ) -> tuple[str, Optional[_WayStep]]:
        """Where the way does not run in one pass from any of *firsts*: ``owner:line..line`` of the first interval no
        way holds -- two events the object is held between by a path, with none of the path's killers
        (:meth:`_killers`) either way round, read as the function runs -- and the binding step to leave out there;
        ``("", None)`` where it runs from one of them."""
        broke: tuple[str, Optional[_WayStep]] = ("", None)
        for first in firsts:
            found = self._broken(owner, first, start, steps)
            if not found[0]:
                return found
            broke = broke if broke[0] else found
        return broke

    def _broken(
        self, owner: str, first: ast.AST, start: str, steps: list[_WayStep]
    ) -> tuple[str, Optional[_WayStep]]:
        for here, at, events in self._segments(owner, first, start, steps):
            for (one, path, made), (other, _path, next_made) in zip(
                events, events[1:], strict=False
            ):
                if one is None or other is None or not path:
                    continue
                killers = self._killers(here, at, path)
                if _flows(one, other, killers) or _flows(other, one, killers):
                    continue
                where = f"{here}:{_line_of(one)}..{_line_of(other)}"
                stepped = [
                    held
                    for held in (next_made, made)
                    if held is not None
                    and held.kind not in (_CALL, _HANDED_BACK, _KEYED)
                ]
                return where, stepped[0] if stepped else None
        return "", None

    def _segments(
        self, owner: str, first: ast.AST, start: str, steps: list[_WayStep]
    ) -> list[
        tuple[str, ast.AST, list[tuple[Optional[ast.AST], str, Optional[_WayStep]]]]
    ]:
        """The way's events, function by function: ``(owner, function, [(statement, the path the object is held by
        after it, the step it is)])`` -- *first*, each binding step, a call it is handed into and the callee's entry,
        a call that hands it back, and the call or the history write."""
        segments: list[
            tuple[str, ast.AST, list[tuple[Optional[ast.AST], str, Optional[_WayStep]]]]
        ] = [(owner, self.funcs[owner][1], [(first, start, None)])]
        for step in steps:
            _here, at, events = segments[-1]
            node = self._statement(at, step.line)
            if step.kind == _CALL:
                events.append((node, "", step))
                if step.callee not in self.funcs:
                    break
                callee = self.funcs[step.callee][1]
                segments.append((step.callee, callee, [(callee.args, step.path, step)]))  # type: ignore[attr-defined]
            else:
                events.append((node, "" if step.kind == _KEYED else step.path, step))
        return segments

    # -- a key given again between the point and the call -----------------------------------------------------------

    def _rekeyed(
        self,
        owner: str,
        func: ast.AST,
        point: ast.stmt,
        site: ast.stmt,
        start: str,
        steps: list[_WayStep],
        key: str,
    ) -> list[HistoryRekey]:
        """Each assignment of the object's key between the point and the call (:attr:`HistoryPair.rekeyed`).

        The walk holds the object by a path between two of its events, in the function they are in: the point, a
        binding step, a call it is handed into and the callee's entry, a call that hands it back, and the call or the
        history write.  An assignment of the key on that path -- or on the object a key path is the key of -- is one
        where a way goes from one event to it and from it to the other, either way round, with none of the path's
        killers on it (:meth:`_killers`); so is one a call made between the two gives where it is handed the object,
        read the same way from the callee's entry (:meth:`_handed_in`).  A same pair's walk is the point and the call.
        """
        segments = self._segments(owner, point, start, steps)
        if not steps:
            segments[0][2].append((site, "", None))
        found: dict[tuple[str, str], HistoryRekey] = {}
        for here, at, events in segments:
            for (first, path, _made), (second, _next, _also) in zip(
                events, events[1:], strict=False
            ):
                if first is None or second is None or not path:
                    continue
                for one in self._key_assigns(here, at, path, key, first, second):
                    found.setdefault((one.at, one.path), one)
        return [found[one] for one in sorted(found)]

    def _key_assigns(
        self,
        owner: str,
        func: ast.AST,
        path: str,
        key: str,
        first: ast.AST,
        second: ast.AST,
    ) -> list[HistoryRekey]:
        """The assignments of *key* on the object *path* holds that run between *first* and *second*: its own, and
        those of the calls between that are handed the object (:meth:`_handed_in`)."""
        row = self.rows.get(owner)
        if row is None:
            return []
        held = path[: -len(key) - 1] if path.endswith(f".{key}") else path
        killers = self._killers(owner, func, held)
        assigns, calls = self._key_candidates(owner, func, held, key)
        middles = [*assigns, *calls]
        if not middles:
            return []
        between = {id(one) for one in _between(first, middles, second, killers)}
        found = [rekey for node, rekey in assigns.items() if id(node) in between]
        for node, (callee, taken) in calls.items():
            if id(node) in between:
                found += self._handed_in(callee, taken, key, set())
        return found

    def _key_candidates(
        self, owner: str, func: ast.AST, held: str, key: str
    ) -> tuple[dict[ast.AST, HistoryRekey], dict[ast.AST, tuple[str, str]]]:
        """The statements of *owner* that can give the object *held* holds its key: an assignment of it on *held* (by
        its bare spelling), and a call it is handed into -- *held*, or a path it is below (``self`` for
        ``self.job``) -- with the callee and the path the callee takes it as."""
        if (owner, held, key) in self._candidates:
            return self._candidates[(owner, held, key)]
        row = self.rows[owner]
        assigns: dict[ast.AST, HistoryRekey] = {}
        for one in row.assigns:
            if not (key in one.attrs or "*" in one.attrs) or not _same_path(
                _bare(one.path), _bare(held)
            ):
                continue
            node = self._statement(func, one.line)
            if node is not None and node not in assigns:
                kept_in, printed_at = self._old_and_new(
                    owner, func, one.path, key, node
                )
                assigns[node] = HistoryRekey(
                    at=f"{owner}:{one.line}",
                    path=f"{one.path}.{key}",
                    value=_literal(node),
                    kept_in=kept_in,
                    printed_at=printed_at,
                )
        calls: dict[ast.AST, tuple[str, str]] = {}
        for handed in row.call_bindings:
            if (
                not handed.to
                or not handed.parameter
                or handed.parameter.startswith("*")
            ):
                continue
            rest = objects._under(handed.path, held)
            if rest is None:
                continue
            node = self._statement(func, handed.line)
            if node is not None and node not in assigns:
                calls.setdefault(node, (handed.to, handed.parameter + handed.at + rest))
        self._candidates[(owner, held, key)] = (assigns, calls)
        return assigns, calls

    def _old_and_new(
        self, owner: str, func: ast.AST, obj: str, key: str, rekey: ast.stmt
    ) -> tuple[list[str], list[int]]:
        """What names the old key and the new together where *rekey* gives the object *obj* holds its *key* again
        (:attr:`HistoryRekey.kept_in`, :attr:`HistoryRekey.printed_at`).

        Kept: an attribute the record binds to the key before -- ``job.parentID = job.PandaID``, an alias -- on a way
        to *rekey* with none of the object's killers on it (:meth:`_killers`), nor the attribute's.  Printed: a print
        statement of the function on a way from *rekey* with none of the object's killers on it, a hole of which
        spells the key's path (as the source writes it: ``name@line`` read bare).
        """
        row = self.rows[owner]
        killers = self._killers(owner, func, obj)
        kept: set[str] = set()
        for binding in row.bindings:
            if binding.how != BIND_ALIAS or not _same_path(
                binding.path, f"{obj}.{key}"
            ):
                continue
            rest = objects._under(obj, binding.name) or ""
            attr = rest[1:] if rest.startswith(".") else ""
            if not attr.isidentifier() or attr == key:
                continue
            statement = self._statement(func, binding.line)
            if statement is None:
                continue
            given = [
                one
                for one in self._killers(owner, func, f"{obj}.{attr}")
                if one is not statement
            ]
            if _flows(statement, rekey, [*killers, *given]):
                kept.add(attr)
        spelled = _bare(f"{obj}.{key}")
        printed: set[int] = set()
        node = self.prints.get(owner)
        for printing in node.statements if node is not None else []:
            if not any(
                _bare(hole.expression) == spelled
                for one in printing.rows
                for hole in one.holes
            ):
                continue
            site = self._statement(func, printing.line)
            if site is not None and site is not rekey and _flows(rekey, site, killers):
                printed.add(printing.line)
        return sorted(kept), sorted(printed)

    def _statement(self, func: ast.AST, line: int) -> Optional[ast.stmt]:
        """:func:`mustprints._statement_at`, kept: it walks the whole function, and the walk asks one line many times."""
        if (id(func), line) not in self._statements:
            self._statements[(id(func), line)] = mustprints._statement_at(func, line)
        return self._statements[(id(func), line)]

    def _executed(self, func: ast.AST) -> list[sql.Execution]:
        """:func:`sql.executions` of *func*, kept; none where they cannot be read."""
        if id(func) not in self._executions:
            try:
                self._executions[id(func)] = sql.executions(func)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001 -- the record keeps no write of it
                self._executions[id(func)] = []
        return self._executions[id(func)]

    def _gives(self, func: ast.AST, arm: ast.stmt, line: int, attr: str) -> bool:
        """Whether the SQL arm *arm* gives the value of *attr* the call on *line* writes.

        It does where it is the call's statement; a step of a piece of the
        text the call runs (``sqlJ += ",jobExecutionID=0"``: every call of the
        text writes it); the site of a bind of the column the call runs with;
        or a statement binding a name the bind's value is read from, followed
        back through the names each value is read from (``newTaskStatus =
        "running"`` ... ``varMap[":status"] = newTaskStatus``).  A call that
        only comes after the arm is not given it:
        ``restartTasksForContentsUpdate_JEDI`` binds ``:newStatus`` in one
        loop's map, and the next loop runs the statement with a map of its own.
        In the arm is by node, not by line: a piece's way can go through a
        callee.
        """
        if self._statement(func, line) is arm:
            return True
        inside = {id(node) for node in walk(arm)}
        for run in self._executed(func):
            for call in run.run_at:
                if call.lineno != line:
                    continue
                if any(
                    id(at) in inside for _start, _end, way in run.pieces for at in way
                ):
                    return True
                if any(
                    _read_from(func, bind, inside)
                    for bind in _column_binds(func, run, call, attr)
                ):
                    return True
        return False

    def _handed_in(
        self, owner: str, taken: str, key: str, seen: set[tuple[str, str]]
    ) -> list[HistoryRekey]:
        """What a call handed the object as *taken* gives its key: the same reading, from the callee's entry -- its
        assignments of the key on *taken* that the entry reaches with none of the path's killers on the way, and the
        calls it hands it on to.  ``clear_key(job)`` setting ``job.PandaID = None``; not a callee binding the path
        again first (the adder's ``self.job = ...peekJobs(...)[0]`` reloads another object)."""
        if (owner, taken, key) in self._handed_rekeys:
            return self._handed_rekeys[(owner, taken, key)]
        if (owner, taken) in seen or owner not in self.funcs or owner not in self.rows:
            return []
        seen = seen | {(owner, taken)}
        func = self.funcs[owner][1]
        killers = self._killers(owner, func, taken)
        assigns, calls = self._key_candidates(owner, func, taken, key)
        entry = func.args  # type: ignore[attr-defined]
        found = [
            rekey for node, rekey in assigns.items() if _flows(entry, node, killers)
        ]
        for node, (callee, inner) in calls.items():
            if _flows(entry, node, killers):
                found += self._handed_in(callee, inner, key, seen)
        self._handed_rekeys[(owner, taken, key)] = found
        return found

    def _killers(self, owner: str, func: ast.AST, held: str) -> list[ast.AST]:
        """The statements after which *held* no longer holds what it held: a binding of its root variable -- the bare
        name, which ``name@line`` only splits --, and a binding or an assignment of it or of a field above it."""
        cache = (owner, held)
        if cache in self._held_killers:
            return self._held_killers[cache]
        parts = objects._tokens(held)
        root = parts[0].partition("@")[0]
        found: list[ast.AST] = []
        if root != "self":
            for binding in pathcond.bindings(func, root):
                if binding.nested or binding.kind == pathcond.BIND_AUGMENTED:
                    continue
                if (one := _site_statement(binding.site)) is not None:
                    found.append(one)
        fields = ["".join(parts[:cut]) for cut in range(2, len(parts) + 1)]
        row = self.rows[owner]
        lines = {
            binding.line
            for binding in row.bindings
            if binding.how != BIND_FILL
            and any(_same_path(binding.name, one) for one in fields)
        }
        for assign in row.assigns:
            for attr in assign.attrs:
                if attr == "*":
                    if any(
                        objects._under(assign.path, field) not in (None, "")
                        for field in fields
                    ):
                        lines.add(assign.line)
                elif any(_same_path(f"{assign.path}.{attr}", field) for field in fields):
                    lines.add(assign.line)
        found += [
            one
            for one in (self._statement(func, line) for line in sorted(lines))
            if one is not None
        ]
        self._held_killers[cache] = found
        return found

    def _runs_at(
        self, owner: str, func: ast.AST, point: ast.stmt
    ) -> tuple[list[int], str, str]:
        """The runs the point is in, the function they are in where it is not the caller, and why there is none.

        The caller's own loggers holding the point, else its object's, else
        the runs of the logger it is handed and prints through
        (:meth:`_handed_runs`).
        """
        if owner not in self.prints:
            return [], "", RUN_NO_PRINTS
        held = self._holding(func, point)
        if held:
            return held, "", ""
        file = self.funcs[owner][0]
        objects, why = self._object_runs(file, func)
        if objects:
            return sorted(run.line for run in objects), "", ""
        if why:
            return [], "", why
        return self._handed_runs(owner, func)

    def _handed_runs(self, owner: str, func: ast.AST) -> tuple[list[int], str, str]:
        """The runs of the loggers *owner* is handed and prints through, where it binds none of its own.

        ``doPostProcess(task_spec, tmp_logger)`` prints through the logger
        ``post_process_tasks`` builds for the task and hands it: the lines are
        that run's.  Each call placed at *owner* is read for what it hands the
        parameter -- a logger a factory builds there whose binding reaches the
        call, the caller's object's logger, or a parameter of the caller,
        read the same way at its callers.  The runs are one function's; a
        function printing only through its module's logger has none.
        """
        parameters, modules, other = self._printing_through(owner, func)
        if not parameters:
            if modules and not other:
                return [], "", RUN_MODULE.format(logger=", ".join(sorted(modules)))
            return [], "", RUN_NONE
        found: dict[str, set[int]] = defaultdict(set)
        stops: list[str] = []
        seen: set[tuple[str, str]] = set()
        for name in sorted(parameters):
            self._handed_logger(owner, name, found, stops, seen)
        logger = ", ".join(sorted(parameters))
        if len(found) == 1:
            ((runs_in, lines),) = found.items()
            return sorted(lines), runs_in, ""
        if found:
            return (
                [],
                "",
                RUN_HANDED_SEVERAL.format(
                    logger=logger, functions=", ".join(sorted(found))
                ),
            )
        return (
            [],
            "",
            RUN_HANDED_NONE.format(
                logger=logger, stops="; ".join(dict.fromkeys(stops))
            ),
        )

    def _printing_through(
        self, owner: str, func: ast.AST
    ) -> tuple[set[str], set[str], bool]:
        """The loggers *owner*'s prints are made on: its parameters, its module's names, and whether any is something else."""
        parameters: set[str] = set()
        modules: set[str] = set()
        other = False
        for statement in self.prints[owner].statements:
            site = self._statement(func, statement.line)
            call = (
                next(
                    (
                        node
                        for node in walk(site)
                        if isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr == statement.level
                    ),
                    None,
                )
                if site is not None
                else None
            )
            receiver = call.func.value if call is not None else None  # type: ignore[attr-defined]
            if isinstance(receiver, ast.Name) and keycolumns.is_parameter(
                func, receiver.id
            ):
                parameters.add(receiver.id)
            elif isinstance(receiver, ast.Name) and not pathcond.bindings(
                func, receiver.id
            ):
                modules.add(receiver.id)
            else:
                other = True
        return parameters, modules, other

    def _handed_logger(
        self,
        owner: str,
        name: str,
        found: dict[str, set[int]],
        stops: list[str],
        seen: set[tuple[str, str]],
    ) -> None:
        """The runs of the logger the calls placed at *owner* hand its parameter *name*, by the function they are in."""
        if (owner, name) in seen:
            return
        seen.add((owner, name))
        if owner not in self._callers:
            self._callers[owner] = self.calls.callers(self._target(owner))
        if not self._callers[owner]:
            stops.append(HANDED_NO_CALL.format(function=owner))
        target = self._target(owner)
        for site in self._callers[owner]:
            caller = self.names.of(site.func)
            at = f"{caller or site.owner}:{site.call.lineno}"
            handed = self.calls.handed(site, target).get(name)
            if handed is None or caller is None or caller not in self.funcs:
                stops.append(HANDED_NOT.format(at=at, name=name))
                continue
            if isinstance(handed, ast.Name):
                statement = mustprints._statement_of(site.call)
                lines = (
                    self._holding(site.func, statement, handed.id)
                    if statement is not None
                    else []
                )
                if lines and caller in self.prints:
                    found[caller].update(lines)
                elif lines:
                    stops.append(HANDED_UNPRINTED.format(at=at, logger=handed.id))
                elif keycolumns.is_parameter(site.func, handed.id):
                    self._handed_logger(caller, handed.id, found, stops, seen)
                else:
                    stops.append(HANDED_OTHER.format(at=at, logger=handed.id))
            elif _on_self(handed):
                spelled = ast.unparse(handed)
                objects, _why = self._object_runs(site.file, site.func)
                run_lines = {run.line for run in objects if run.logger == spelled}
                if run_lines and caller in self.prints:
                    found[caller].update(run_lines)
                else:
                    stops.append(HANDED_OTHER.format(at=at, logger=spelled))
            else:
                stops.append(
                    HANDED_OTHER.format(at=at, logger=ast.unparse(handed)[:60])
                )


# -- syntax ------------------------------------------------------------------- #


def _called(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def _logging_call(site: ast.stmt, level: str) -> Optional[ast.Call]:
    """The call at *site* made on a logger's *level* method."""
    return next(
        (
            node
            for node in walk(site)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == level
        ),
        None,
    )


def _binding_line(node: ast.AST) -> int:
    """The line of the statement holding *node*: a run's line is its binding statement's (:attr:`RunStart.line`)."""
    statement = mustprints._statement_of(node)
    return statement.lineno if statement is not None else node.lineno  # type: ignore[attr-defined]


def _default_of(func: ast.AST, name: str) -> Optional[ast.expr]:
    """The default *func* states for its parameter *name*; ``None`` where it states none."""
    arguments = getattr(func, "args", None)
    if arguments is None:
        return None
    positional = [*arguments.posonlyargs, *arguments.args]
    for parameter, default in zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults, strict=True):
        if parameter.arg == name:
            return cast(ast.expr, default)
    for parameter, kw_default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True):
        if parameter.arg == name:
            return cast(Optional[ast.expr], kw_default)
    return None


def _on_self(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _own_nodes(func: ast.AST) -> Iterator[ast.AST]:
    """The nodes of *func* outside the functions, lambdas and classes it holds."""
    pending = list(ast.iter_child_nodes(func))
    while pending:
        node = pending.pop()
        if isinstance(node, _SCOPES):
            continue
        yield node
        pending.extend(ast.iter_child_nodes(node))


def _enclosing_function(node: ast.AST) -> Optional[ast.AST]:
    for held in pathcond.ancestors(node):
        if isinstance(held, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return held
    return None


def _bare(path: str) -> str:
    """*path* with each ``name@line`` as its name."""
    return re.sub(r"@\d+", "", path)


def _same_path(one: str, other: str) -> bool:
    """Whether two paths name the same, read part by part (``[]`` is ``[0]`` and ``['k']``)."""
    return objects._under(one, other) == "" and objects._under(other, one) == ""


def _flows(first: ast.AST, second: ast.AST, killers: list[ast.AST]) -> bool:
    """Whether a way goes from *first* -- a statement, or a function's parameters on entry -- to *second* with none of
    *killers* on it, and the branches it takes can be on one run, read as the function runs
    (:func:`pathcond.surviving_writes` *as_run*: a test of a name given a new value between parts nothing)."""
    if first is second:
        return True
    if isinstance(second, ast.arguments):
        return False
    if isinstance(first, ast.arguments):
        return bool(reaching(second, [first], killers))
    return bool(
        pathcond.surviving_writes([first], second, as_run=True, killers=killers)
    )


def _line_of(node: ast.AST) -> str:
    """A statement's line, or ``entry`` for a function's parameters."""
    return (
        "entry"
        if isinstance(node, ast.arguments)
        else str(getattr(node, "lineno", "?"))
    )


def _between(
    first: ast.AST, middles: list[ast.AST], second: ast.AST, killers: list[ast.AST]
) -> list[ast.AST]:
    """The *middles* that run between *first* and *second*, either way round, on ways with none of *killers*.

    Asked of all at once: a middle neither kills another nor *first* (they are read as adding to what is there), so
    the way from each to the other end is one flow, and the way to each from *first* one more."""
    middles = [one for one in middles if one is not first and one is not second]
    alone = [one for one in middles if any(one is killer for killer in killers)]
    together = [one for one in middles if not any(one is held for held in alone)]

    def into(start: ast.AST, end: ast.AST) -> list[ast.AST]:
        if isinstance(end, ast.arguments):
            return []
        reached = (
            pathcond.surviving_writes(
                together, end, rereads=together, as_run=True, killers=killers
            )
            if together
            else []
        )
        reached = [*reached, *(one for one in alone if _flows(one, end, killers))]
        return [one for one in reached if _flows(start, one, killers)]

    found = into(first, second) + into(second, first)
    return [one for one in middles if any(one is held for held in found)]


def _literal(statement: Optional[ast.AST]) -> str:
    """The value an assignment gives, where it is a literal: ``None``; empty otherwise."""
    value = getattr(statement, "value", None)
    if isinstance(statement, (ast.Assign, ast.AnnAssign)) and isinstance(
        value, ast.Constant
    ):
        return ast.unparse(value)
    return ""


def _column_binds(
    func: ast.AST, run: sql.Execution, call: ast.Call, attr: str
) -> list[sql.Bind]:
    """The binds of *attr*'s column that *call* runs *run*'s statement with."""
    try:
        read = [
            sql.with_keyed_columns(func, run, one)  # type: ignore[arg-type]
            for one in sqltext.writes(run.reading)
        ]
    except Exception:  # noqa: BLE001 -- the record keeps no write of it
        return []
    found: list[sql.Bind] = []
    for one in read:
        for column, given in one.columns.items():
            if column.lower() != attr.lower() or given.kind != "bind":
                continue
            if run.varmap:
                found += sql.bound_values(
                    func,  # type: ignore[arg-type]
                    run.varmap,
                    given.text,
                    at=run._replace(calls=(call,)),
                )
            else:
                found += sql.inline_binds(call, given.text)
    return found


def _read_from(func: ast.AST, bind: sql.Bind, inside: set[int]) -> bool:
    """Whether *bind*'s site, or a statement binding a name its value is read from, followed back, is in *inside*."""
    todo: list[tuple[ast.AST, ast.expr]] = [(bind.site, bind.value)]
    seen: set[int] = set()
    while todo:
        site, value = todo.pop()
        if id(site) in inside:
            return True
        for name in sorted(
            {node.id for node in walk(value) if isinstance(node, ast.Name)}
        ):
            for one in pathcond.reaching_definitions(func, name, site):  # type: ignore[arg-type]
                if id(one) not in seen:
                    seen.add(id(one))
                    todo.append((pathcond.site_of(one), one))
    return False


def _bindings_at(func: ast.AST, name: ast.Name) -> tuple[ast.AST, ...]:
    """The bindings of the local *name* reads that can reach it (:func:`pathcond.held_at`); none where not read."""
    try:
        return pathcond.held_at(func, name.id, name).sites  # type: ignore[arg-type]
    except ValueError:
        return ()


def _bound_whole(site: ast.AST, name: str) -> Optional[ast.expr]:
    """What *site* binds the local *name* to whole, ``name = <value>``; None for any other binding of it."""
    if isinstance(site, (ast.Assign, ast.AnnAssign)) and site.value is not None:
        targets = pathcond.targets_of(site)
        if (
            len(targets) == 1
            and isinstance(targets[0], ast.Name)
            and targets[0].id == name
        ):
            return site.value
    return None


def _bind_key(expr: ast.expr) -> Optional[tuple[str, str]]:
    """``(map, key)`` for a statement map's entry read by a literal key: ``varMap[":jobStatus"]``."""
    if (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.value, ast.Name)
        and isinstance(expr.slice, ast.Constant)
        and isinstance(expr.slice.value, str)
    ):
        return expr.value.id, expr.slice.value
    return None


def _site_statement(site: ast.AST) -> Optional[ast.AST]:
    """A binding's site as :func:`reaching` takes it: a statement, or an ``except ... as``."""
    if isinstance(site, (ast.stmt, ast.ExceptHandler)):
        return site
    return mustprints._statement_of(site)


def _passes(ask: Callable[..., bool], point: ast.stmt, site: object) -> bool:
    """*ask* (:func:`flow.passes_after` or :func:`flow.passes_before`) of *point* and *site*; ``False`` where the flow
    reads no function's pass of them."""
    try:
        return ask(point, site)
    except ValueError:
        return False


def _methods_called(statement: ast.stmt, path: str) -> set[str]:
    """The names of the methods *statement* calls on *path* itself: ``setOnHold`` of ``taskSpec.setOnHold()``."""
    return {
        node.func.attr
        for node in ast.walk(statement)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and ast.unparse(node.func.value) == path
    }


def _unversioned(path: str) -> str:
    """*path* with its root's version left out: ``tmpPandaID`` of ``tmpPandaID@2438``, ``impl.taskSpec`` of
    ``impl@166.taskSpec``; a call's result (``<result@12:4>``) as it is."""
    head = objects._root(path)
    return path if head.startswith("<") else objects.root_name(path) + path[len(head) :]


def _carried(func: ast.AST, chain: str, literal: str) -> dict[str, tuple[ast.If, ast.stmt]]:
    """``{name: (if, binding)}`` for each name a statement of the body of an ``if`` of *func* testing ``<chain> ==
    <literal>`` (either side) binds to that literal: the name holds the attribute's value where it is bound --
    prepareTasksToBeFinished_JEDI's ``if taskSpec.status == "exhausted": newTaskStatus = "exhausted"``.  A name bound
    so under two such tests is none: which one a fill reads is not one binding."""
    found: dict[str, tuple[ast.If, ast.stmt]] = {}
    twice: set[str] = set()
    for node in C.own_nodes(func):
        if not (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and len(node.test.ops) == 1
            and isinstance(node.test.ops[0], ast.Eq)
        ):
            continue
        sides = (node.test.left, node.test.comparators[0])
        if not any(
            ast.unparse(one) == chain and isinstance(other, ast.Constant) and other.value == literal
            for one, other in (sides, sides[::-1])
        ):
            continue
        for statement in node.body:
            if (
                isinstance(statement, ast.Assign)
                and len(statement.targets) == 1
                and isinstance(statement.targets[0], ast.Name)
                and isinstance(statement.value, ast.Constant)
                and statement.value.value == literal
            ):
                name = statement.targets[0].id
                if name in found:
                    twice.add(name)
                found[name] = (node, statement)
    return {name: held for name, held in found.items() if name not in twice}


def _chain_assigned(func: ast.AST, chain: str) -> list[ast.stmt]:
    """The statements of *func* assigning *chain* itself (``impl.taskSpec = ...``), not a field below it
    (``impl.taskSpec.status = ...`` keeps the object), nor its nested functions'."""
    found: list[ast.stmt] = []
    for node in walk(func):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and pathcond.enclosing_function(node) is func:
            targets: list[ast.expr] = (
                [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else list(node.targets)
            )
            flat: list[ast.expr] = []
            while targets:
                one = targets.pop()
                if isinstance(one, (ast.Tuple, ast.List)):
                    targets.extend(one.elts)
                elif isinstance(one, ast.Starred):
                    targets.append(one.value)
                else:
                    flat.append(one)
            if any(ast.unparse(one) == chain for one in flat):
                found.append(node)
    return found


def _own_binding_sites(func: ast.AST, name: str) -> list[ast.AST]:
    """The statements of *func* binding *name* (:func:`pathcond.bindings`), not its nested functions'."""
    return [
        one
        for binding in pathcond.bindings(func, name)
        if not binding.nested and (one := _site_statement(binding.site)) is not None
    ]


def _bound_before(func: ast.AST, name: str, statement: ast.AST) -> bool:
    """Whether a binding of *name* in *func* may hold where *statement* runs -- the parameter (or ``self``) then not
    what the call handed it."""
    sites = _own_binding_sites(func, name)
    return bool(sites) and bool(reaching(statement, sites))


def _parameter_names(func: ast.AST) -> set[str]:
    """*func*'s parameters' names, ``self`` among them."""
    args = getattr(func, "args", None)
    if not isinstance(args, ast.arguments):
        return set()
    return {one.arg for one in (*args.posonlyargs, *args.args, *args.kwonlyargs)}


def _bound_between(first: ast.stmt, then: ast.stmt, sites: Sequence[ast.AST]) -> bool:
    """Whether one of *sites*, a name's bindings, can run after *first* and still hold where *then* reads the name,
    in one turn of each loop holding both (:func:`flow.turn_loops`).  A way that passes *first* again after the
    binding still counts: ``for job in jobs: job.jobStatus = ...`` writes each job, and a call after the loop
    records the last one only."""
    once = flow.turn_loops(first, then)
    live = reaching(then, list(sites), once=once)

    def bound_at(site: ast.AST) -> ast.AST:
        # A loop's target is bound as each turn starts: at its body's first statement, not where its iterable is read.
        return site.body[0] if isinstance(site, (ast.For, ast.AsyncFor)) and site.body else site

    return any(
        any(site is one for one in live) and reaching(bound_at(site), [first], entered=[first], once=once)
        for site in sites
    )


def _under(node: ast.AST, holder: ast.AST) -> bool:
    return any(one is holder for one in pathcond.ancestors(node))


def _in_block(node: ast.AST, block: Sequence[ast.stmt]) -> bool:
    return any(node is one or _under(node, one) for one in block)


def _every_way(
    func: ast.AST, first: ast.stmt, then: ast.stmt, standing: bool = False, turned: Sequence[ast.AST] = ()
) -> bool:
    """Whether every way of the pass from *first* passes *then*: before the turn of a loop holding both ends
    (:func:`flow.passes_after` where the innermost loop around *first* is one; else one turn of each loop holding both,
    those around *first* alone going round as often as they may); else before the function ends, by a ``return``, a
    ``raise`` or its end -- killJob's
    arm in a turn of its table loop reaches the ``if updatedFlag:`` after the loop by its ``break``.  *standing*:
    the ways on which *first*'s write stands -- not one ending in a ``raise`` a handler of the function rolls back
    (:func:`transactions.rolled_back_raises`).  Read as :func:`flow.passes_after` reads: with the handlers a run at
    *first* entered and no other (:func:`flow.entered_at`), and ``False`` where no way from *first* comes to *then* so
    read.  The loops *turned* go round once at least -- a loop over a collection that holds the arm's object, *then*
    in its body -- read as :func:`reaching` reads a loop going round once: no way leaves it before its first turn."""
    loops = flow.loops_around(first)
    undone = transactions.rolled_back_raises(func) if standing else frozenset()
    ends = [
        node for node in C.own_nodes(func) if isinstance(node, (ast.Return, ast.Raise)) and id(node) not in undone
    ]
    if loops and (then is loops[0] or _under(then, loops[0])):
        return _passes(flow.passes_after, first, then)
    # *first* in a loop that does not hold *then* (keepJob's file loop, inside the retry loop holding its ``if
    # updatedFlag:``): one turn of each loop holding both, the inner ones round as often as they go.
    holding = flow.turn_loops(first, then)
    raised = flow.ways_on(first, then, ends, once=holding)
    if raised is None:
        return False
    if holding and flow.turn_ends_short(first, then, holding[0], raised=raised):
        return False
    return not reaching_end(func, [first], [then], entered=[first], once=[*holding, *turned], raised=raised)


def _decided_from(func: ast.AST, point: ast.stmt, test: ast.If) -> Optional[bool]:
    """Which way *test* goes on every way from *point*: its names hold one literal each there -- bound to it after
    *point* on every way, or held at *point* where a way binds nothing between (:func:`pathcond.held_at`), the
    arm's own literal where *point* binds the name -- and those decide it (:func:`pathcond.decided`), with what two
    names one assigned the other hold alike (:func:`_same_fixed`); ``None`` where they do not.  The ways are read
    within one turn of each loop holding both (:func:`reaching_from`).
    ``updatedFlag = True`` on every way from killJob's arms decides ``if updatedFlag:``.  An attribute chain the
    test reads holds a literal as a name does, assigned it by the chain itself (:func:`_chain_literal`): updateJobs'
    ``job.jobStatus = "finished"`` decides ``if job.jobStatus in ["finished", "failed", "cancelled"]:``."""
    return _literals_decide(func, point, test.test, test)


def _handed_argument(call: ast.Call, callee: ast.AST, parameter: str) -> Optional[ast.expr]:
    """What *call* hands *callee*'s *parameter*: by keyword, or by position (``self`` not counted for a method called
    on a receiver); ``None`` where it hands nothing so read (a ``*`` argument at or before it)."""
    args = getattr(callee, "args", None)
    if not isinstance(args, ast.arguments):
        return None
    names = [one.arg for one in [*args.posonlyargs, *args.args]]
    if names and names[0] in ("self", "cls") and isinstance(call.func, ast.Attribute):
        names = names[1:]
    given: Optional[ast.expr] = next((one.value for one in call.keywords if one.arg == parameter), None)
    if given is None and parameter in names and names.index(parameter) < len(call.args):
        if any(isinstance(one, ast.Starred) for one in call.args[: names.index(parameter) + 1]):
            return None
        given = call.args[names.index(parameter)]
    return given


def _handed_display(call: ast.Call, callee: ast.AST, parameter: str, held: str) -> bool:
    """Whether *call* hands *callee*'s *parameter* a list or tuple display whose one element is *held*
    (:func:`_handed_argument`)."""
    given = _handed_argument(call, callee, parameter)
    return (
        isinstance(given, (ast.List, ast.Tuple))
        and len(given.elts) == 1
        and not isinstance(given.elts[0], ast.Starred)
        and ast.unparse(given.elts[0]) == held
    )


def _hands_name(statement: ast.stmt, line: int, callee: ast.AST, parameter: str, name: str) -> bool:
    """Whether a call of *statement* made at *line* hands *callee*'s *parameter* the name *name* itself
    (:func:`_handed_argument`): ``updateJobs(update_jobs, True)``."""
    for node in walk(statement):
        if isinstance(node, ast.Call) and node.lineno <= line <= (node.end_lineno or node.lineno):
            given = _handed_argument(node, callee, parameter)
            if isinstance(given, ast.Name) and given.id == name:
                return True
    return False


#: Methods of a list, a set or a deque that keep every element it holds.
_KEEPING = frozenset(
    {"append", "add", "insert", "appendleft", "extend", "extendleft", "update", "sort", "reverse", "count", "index", "copy"}
)
#: Builtins that read a collection handed to them and change nothing in it.
_READING = frozenset(
    {
        "len",
        "list",
        "tuple",
        "set",
        "frozenset",
        "sorted",
        "reversed",
        "enumerate",
        "iter",
        "any",
        "all",
        "sum",
        "min",
        "max",
        "zip",
        "str",
        "repr",
        "bool",
        "isinstance",
        "id",
    }
)


def _bag_name(path: str) -> str:
    """The name a way's step puts the object in or holds its collection by: ``update_jobs`` of ``update_jobs@156[]``
    or ``jobs[]``; empty where the path is not a name's one element."""
    if not path.endswith("[]"):
        return ""
    name = _unversioned(path[:-2])
    return name if name.isidentifier() else ""


def _puts(statement: ast.AST, bag: str, held: str) -> bool:
    """Whether *statement* puts the name *held* itself into the collection *bag* holds: ``bag.append(held)``,
    ``add``, ``appendleft``, or ``insert``'s element."""
    if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
        return False
    call = statement.value
    called = call.func
    if not (isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name) and called.value.id == bag):
        return False
    if call.keywords:
        return False
    if called.attr in ("append", "add", "appendleft") and len(call.args) == 1:
        element = call.args[0]
    elif called.attr == "insert" and len(call.args) == 2:
        element = call.args[1]
    else:
        return False
    return isinstance(element, ast.Name) and element.id == held


def _aliases(statement: ast.AST, name: str, bag: str) -> bool:
    """Whether *statement* is ``name = bag``."""
    return (
        isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
        and statement.targets[0].id == name
        and isinstance(statement.value, ast.Name)
        and statement.value.id == bag
    )


def _loop_over(statement: ast.AST, bag: str) -> Optional[Union[ast.For, ast.AsyncFor]]:
    """*statement* where it is a ``for`` over the collection *bag* holds, itself or ``enumerate`` of it."""
    if not isinstance(statement, (ast.For, ast.AsyncFor)) or not statement.body:
        return None
    iterated = statement.iter
    if isinstance(iterated, ast.Call) and _called(iterated) == "enumerate" and len(iterated.args) == 1:
        iterated = iterated.args[0]
    return statement if isinstance(iterated, ast.Name) and iterated.id == bag else None


def _loop_target(loop: Union[ast.For, ast.AsyncFor]) -> str:
    """The name a loop binds each element to: ``job`` of ``for job in jobs`` and of ``for i, job in
    enumerate(jobs)``; empty for any other target."""
    target = loop.target
    if (
        isinstance(loop.iter, ast.Call)
        and _called(loop.iter) == "enumerate"
        and isinstance(target, ast.Tuple)
        and len(target.elts) == 2
    ):
        target = target.elts[1]
    return target.id if isinstance(target, ast.Name) else ""


def _leaves_early(loop: Union[ast.For, ast.AsyncFor]) -> bool:
    """Whether a turn of *loop* may end it, or the function, before the turns after it run: an own ``break``,
    ``return`` or ``raise`` in its body -- a ``break`` of a loop inside it ends that loop only."""

    def left(nodes: Sequence[ast.AST], inner: bool) -> bool:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(node, (ast.Return, ast.Raise)) or (isinstance(node, ast.Break) and not inner):
                return True
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                if left(node.body, True) or left(node.orelse, inner):
                    return True
                continue
            if left(list(ast.iter_child_nodes(node)), inner):
                return True
        return False

    return left(loop.body, False)


def _bag_cuts(func: ast.AST, name: str) -> list[ast.AST]:
    """The statements of *func* that may take an element out of the collection *name* holds, or hand it where one
    may: a method of it but those keeping every element (:data:`_KEEPING`), an item or a slice stored or deleted, an
    augmented assignment but ``+=`` and ``|=``, ``del`` of it, the name handed to a call but a builtin that only
    reads it (:data:`_READING`)."""
    found: list[ast.AST] = []
    for node in walk(func):
        if pathcond.enclosing_function(node) is not func:
            continue
        cut = False
        if isinstance(node, ast.Call):
            called = node.func
            if (
                isinstance(called, ast.Attribute)
                and isinstance(called.value, ast.Name)
                and called.value.id == name
                and called.attr not in _KEEPING
            ):
                cut = True
            handed = [
                one.value if isinstance(one, ast.Starred) else one
                for one in [*node.args, *(keyword.value for keyword in node.keywords)]
            ]
            if any(isinstance(one, ast.Name) and one.id == name for one in handed) and not (
                isinstance(called, ast.Name) and called.id in _READING
            ):
                cut = True
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            cut = isinstance(node.value, ast.Name) and node.value.id == name
        elif isinstance(node, ast.AugAssign):
            cut = (
                isinstance(node.target, ast.Name)
                and node.target.id == name
                and not isinstance(node.op, (ast.Add, ast.BitOr))
            )
        elif isinstance(node, ast.Delete):
            cut = any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
        if cut and (statement := _site_statement(node)) is not None:
            found.append(statement)
    return found


def _bag_cut(func: ast.AST, name: str, first: ast.AST, then: ast.AST) -> bool:
    """Whether the collection *name* holds may be bound again or cut (:func:`_bag_cuts`) on a way from *first* to
    *then* (:func:`_bound_between`), the two themselves aside."""
    sites = [
        one for one in [*_own_binding_sites(func, name), *_bag_cuts(func, name)] if one is not first and one is not then
    ]
    return bool(sites) and isinstance(first, ast.stmt) and isinstance(then, ast.stmt) and _bound_between(first, then, sites)


def _bag_cut_before(func: ast.AST, name: str, statement: ast.AST) -> bool:
    """Whether the collection the parameter *name* holds may be bound again or cut (:func:`_bag_cuts`) before
    *statement* runs, *statement* itself aside."""
    sites = [one for one in [*_own_binding_sites(func, name), *_bag_cuts(func, name)] if one is not statement]
    return bool(sites) and bool(reaching(statement, sites))


def _bag_cut_in(func: ast.AST, name: str, loop: ast.AST) -> bool:
    """Whether a statement in *loop*'s body may cut the collection *name* holds (:func:`_bag_cuts`), or bind it."""
    return any(_under(one, loop) for one in [*_own_binding_sites(func, name), *_bag_cuts(func, name)])


def _changed_in_place(func: ast.AST, name: str, loop: ast.stmt) -> bool:
    """Whether *func* may change the container *name* holds, other than by the *loop* reading it: a method called on
    it, a store into an item or a slice of it, an augmented assignment of it, the name handed to a call."""
    for node in walk(func):
        if pathcond.enclosing_function(node) is not func:
            continue
        if isinstance(node, ast.Call):
            receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
            if isinstance(receiver, ast.Name) and receiver.id == name:
                return True
            handed = [*node.args, *(one.value for one in node.keywords)]
            if any(isinstance(one, ast.Name) and one.id == name for one in handed) and not (
                node is getattr(loop, "iter", None) and _called(node) == "enumerate"
            ):
                return True
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if isinstance(node.value, ast.Name) and node.value.id == name:
                return True
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            return True
    return False


def _decided_against(func: ast.AST, point: ast.stmt, site: ast.stmt) -> bool:
    """Whether an ``if`` holding *site* and not *point* goes the other way on every way from *point*
    (:func:`_decided_from`): *site* then runs on none."""
    node: ast.AST = site
    for holder in pathcond.ancestors(site):
        if holder is func:
            break
        if isinstance(holder, ast.If) and not _under(point, holder) and holder is not point:
            side = _decided_from(func, point, holder)
            if side is not None and side is not _in_block(node, holder.body):
                return True
        node = holder
    return False


def _pure_chain(node: ast.AST) -> bool:
    """Whether *node* is an attribute chain of a name -- ``job.jobStatus``, ``self.job.jobStatus`` -- with no call or
    subscript in it."""
    if not isinstance(node, ast.Attribute):
        return False
    value = node.value
    while isinstance(value, ast.Attribute):
        value = value.value
    return isinstance(value, ast.Name)


def _chain_root(node: ast.Attribute) -> ast.Name:
    value = node.value
    while isinstance(value, ast.Attribute):
        value = value.value
    assert isinstance(value, ast.Name)
    return value


def _read_chains(test_expr: ast.expr) -> list[ast.Attribute]:
    """The attribute chains of a name *test_expr* reads (:func:`_pure_chain`), each the longest one: ``job.jobStatus``,
    not ``job``; one read as a method (``job.isCancelled()``) is a call, not a chain read."""
    found = []
    for node in ast.walk(test_expr):
        if not _pure_chain(node):
            continue
        parent = getattr(node, "parent", None)
        if isinstance(parent, ast.Attribute) and _pure_chain(parent):
            continue
        if isinstance(parent, ast.Call) and parent.func is node:
            continue
        found.append(node)
    return found  # type: ignore[return-value]


def _hands_root(call: ast.Call, roots: set[str]) -> bool:
    """Whether *call* is handed one of *roots*: as its receiver's root (``job.reset()``, ``job.Files.append(f)``)
    or anywhere in an argument."""
    receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
    while isinstance(receiver, (ast.Attribute, ast.Subscript)):
        receiver = receiver.value
    if isinstance(receiver, ast.Name) and receiver.id in roots:
        return True
    return any(
        isinstance(node, ast.Name) and node.id in roots
        for argument in [*call.args, *(one.value for one in call.keywords)]
        for node in ast.walk(argument)
    )


_NO_LITERAL = object()


def _chain_literal(func: ast.AST, point: ast.stmt, test: ast.AST, chain: ast.Attribute) -> object:
    """The literal *chain* holds where *test* reads it on every way from *point*, within one turn of each loop holding
    both (:func:`reaching_from`): the last binding on each way an assignment of the chain itself to a literal --
    *point*'s own, the arm's -- with the chain's root and every shorter chain bound on no way after it, and no call
    there handed the root (the receiver of a method, an argument): a call may set the attribute.  Else
    :data:`_NO_LITERAL`, and so where a way binds nothing between: what the chain held at *point* is not read."""
    text = ast.unparse(chain)
    root = _chain_root(chain).id
    literal: dict[int, object] = {}
    sites: list[ast.AST] = []
    for statement in _chain_assigned(func, text):
        sites.append(statement)
        if (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and isinstance(statement.value, ast.Constant)
        ):
            literal[id(statement)] = statement.value.value
    sites += _own_binding_sites(func, root)
    shorter = chain.value
    while isinstance(shorter, ast.Attribute):
        sites += _chain_assigned(func, ast.unparse(shorter))
        shorter = shorter.value
    for node in walk(func):
        if isinstance(node, ast.Call) and _hands_root(node, {root}) and pathcond.enclosing_function(node) is func:
            holding = next((one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None)
            if holding is test:
                # The test's own call runs before the chain is read there.
                return _NO_LITERAL
            if holding is not None and holding is not point:
                sites.append(holding)
    found: list[object] = []
    for one in reaching_from(point, test, sites):
        if id(one) not in literal:
            return _NO_LITERAL
        found.append(literal[id(one)])
    if not found or any(one != found[0] for one in found):
        return _NO_LITERAL
    return found[0]


def _name_literal(func: ast.AST, point: ast.stmt, test: ast.AST, name: str) -> object:
    """The literal the bare *name* holds where *test* reads it on every way from *point*, within one turn of each
    loop holding both (:func:`reaching_from`): bound to it after *point* on every way, or held at *point* where a way
    binds nothing between (:func:`pathcond.held_at`), the arm's own literal where *point* binds the name.  Else
    :data:`_NO_LITERAL`."""
    literal: dict[int, object] = {}
    sites: list[ast.AST] = []
    for binding in pathcond.bindings(func, name):
        site = _site_statement(binding.site) if not binding.nested else None
        if site is not None:
            sites.append(site)
            if isinstance(binding.value, ast.Constant) and binding.slot is None:
                literal[id(site)] = binding.value.value
    found: list[object] = []
    # One turn of the loops holding both, as the pass is read: a binding of the next turn is another pass's
    # (getTasksToExecCommand_JEDI's ``newTaskStatus = "scouting"`` for the next command).
    for one in reaching_from(point, test, sites):
        if one is point and id(point) in literal:
            # The arm binds the name itself: what it holds after the arm is the arm's literal
            # (getTasksToExecCommand_JEDI's ``newTaskStatus = "running"``), not what the arm reads.
            found.append(literal[id(point)])
        elif one is point:
            if any(site is point for site in sites):
                # The point binds the name itself to a value no literal says (``_, taskSpec =
                # self.tbIF.getTaskWithID_JEDI(task_id)``): what it held before the point is not what it holds.
                return _NO_LITERAL
            tested = _tested_literal(func, point, name, sites)
            if tested is not _NO_LITERAL:
                found.append(tested)
                continue
            held = pathcond.held_at(func, name, point)  # type: ignore[arg-type]
            if held.kind != pathcond.HELD_CONSTANT:
                return _NO_LITERAL
            found.append(held.value)
        else:
            if id(one) not in literal:
                return _NO_LITERAL
            found.append(literal[id(one)])
    if not found or any(one != found[0] for one in found):
        return _NO_LITERAL
    return found[0]


def _tested_literal(func: ast.AST, at: ast.AST, name: str, sites: Sequence[ast.AST]) -> object:
    """The literal the bare *name* holds at the statement *at* by an ``if`` holding it that compares the name with
    one -- *at* in the body of ``if name == C:``, or in the ``else`` of ``if name != C:`` -- with no binding of it among *sites* on a way from that test to *at*, within one
    turn of each loop holding both (:func:`reaching_from`): getTasksToExecCommand_JEDI's dummy way, 4469 under the
    ``else`` of ``if newTaskStatus != "dummy":``; archiveJob's arms under ``elif retEvS == 0:``.  Read at the point
    of a way that binds the name no more before the test it decides (:func:`_name_literal`).  The nearest such
    ``if``; else :data:`_NO_LITERAL`."""
    node: ast.AST = at
    for holder in pathcond.ancestors(at):
        if holder is func:
            break
        if isinstance(holder, ast.If):
            literal = _compared_literal(holder.test, name, _in_block(node, holder.body))
            if literal is not _NO_LITERAL and all(one is holder for one in reaching_from(holder, at, sites)):
                return literal
        node = holder
    return _NO_LITERAL


def _compared_literal(test: ast.expr, name: str, on_body: bool) -> object:
    """The literal *test* says the bare *name* holds on its body (*on_body*) or its ``else``: ``name == C`` on the
    body, ``name != C`` on the ``else``, either side of the operator."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return _NO_LITERAL
    left, right = test.left, test.comparators[0]
    if isinstance(right, ast.Name) and isinstance(left, ast.Constant):
        left, right = right, left
    if not (isinstance(left, ast.Name) and left.id == name and isinstance(right, ast.Constant)):
        return _NO_LITERAL
    op = test.ops[0]
    if isinstance(op, ast.Eq) and on_body or isinstance(op, ast.NotEq) and not on_body:
        return right.value
    return _NO_LITERAL


def _held_same(func: ast.AST, point: ast.stmt, test: ast.AST, one: str, other: str) -> bool:
    """Whether the bare names *one* and *other* hold one object where *test* reads them on every way from *point*,
    within one turn of each loop holding both (:func:`reaching_from`): every last binding of either reaching *test*
    -- *point*'s own where a way binds neither between -- assigns one the other (retryTask_JEDI's ``newTaskStatus =
    taskOldStatus``, neither bound again before ``if newTaskStatus != taskOldStatus and ...:``)."""
    sites: list[ast.AST] = []
    aliases: set[int] = set()
    for name in (one, other):
        for binding in pathcond.bindings(func, name):
            site = _site_statement(binding.site) if not binding.nested else None
            if site is None:
                continue
            sites.append(site)
            if (
                isinstance(site, ast.Assign)
                and len(site.targets) == 1
                and isinstance(site.targets[0], ast.Name)
                and isinstance(site.value, ast.Name)
                and {site.targets[0].id, site.value.id} == {one, other}
            ):
                aliases.add(id(site))
    reached = reaching_from(point, test, sites)
    return bool(reached) and all(id(site) in aliases for site in reached)


def _same_fixed(func: ast.AST, point: ast.stmt, test_expr: ast.expr, test: ast.AST) -> dict[str, bool]:
    """The comparisons of two bare names in *test_expr* that their holding one object decides (:func:`_held_same`),
    by their text: ``==`` and ``is`` True, ``!=`` and ``is not`` False.  ``==`` is read as Python's for a value equal
    to itself -- the strings and numbers the corpus compares; a float NaN is not."""
    fixed: dict[str, bool] = {}
    for node in ast.walk(test_expr):
        if not (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.Eq, ast.NotEq, ast.Is, ast.IsNot))
            and isinstance(node.left, ast.Name)
            and isinstance(node.comparators[0], ast.Name)
            and node.left.id != node.comparators[0].id
        ):
            continue
        if _held_same(func, point, test, node.left.id, node.comparators[0].id):
            fixed[ast.unparse(node)] = isinstance(node.ops[0], (ast.Eq, ast.Is))
    return fixed


def _literals_decide(func: ast.AST, point: ast.stmt, test_expr: ast.expr, test: ast.AST) -> Optional[bool]:
    """:func:`_decided_from` of the expression *test_expr* read at the statement *test*: an ``if``'s test, or an
    ``a if t else b``'s *t* in an assignment.  A name or chain holding no literal there is unknown, and the test is
    decided where what is known settles it (``newTaskStatus != taskOldStatus and newTaskStatus != "exhausted"``
    False where the first is)."""
    values: dict[str, object] = {}
    chains = _read_chains(test_expr)
    for chain in chains:
        chained = _chain_literal(func, point, test, chain)
        if chained is not _NO_LITERAL:
            values[ast.unparse(chain)] = chained
    # A name read only as a chain's root needs no literal of its own: the chain holds one.
    rooted = {id(_chain_root(chain)) for chain in chains}
    bare = {node.id for node in ast.walk(test_expr) if isinstance(node, ast.Name) and id(node) not in rooted}
    for name in sorted(bare):
        literal = _name_literal(func, point, test, name)
        if literal is not _NO_LITERAL:
            values[name] = literal
    side = pathcond.decided(test_expr, values, _same_fixed(func, point, test_expr, test))
    return side if isinstance(side, bool) else None


class _Changing(NamedTuple):
    """An arm whose value-change tests :func:`_runs_on_every_way` passes (:attr:`HistoryPair.taken_if_changed`): its
    statement, and the attributes the history is of."""

    point: ast.stmt
    attributes: frozenset[str]
    #: The arm's :attr:`_Arm.passed`, :attr:`_Arm.tables` and :attr:`_Arm.keys`, and the column its class's rows are
    #: named by (:data:`HISTORY_KEYS`): what :func:`_row_column_held` reads.
    passed: Optional[str] = None
    tables: frozenset[str] = frozenset()
    keys: frozenset[str] = frozenset()
    key: str = ""
    #: The arm's :attr:`_Arm.outcome`: the literal its branch names, where its statement writes none.
    outcome: Optional[str] = None
    #: The arm's :attr:`_Arm.objects`: where its statement binds no name and assigns no chain -- a flushed statement,
    #: a kept write's recorder's arm (:mod:`bamboo.codemap.panda.keptrecorders`) --, an object's attribute the history
    #: is of holds the arm's value (:func:`_holds_arm_value`).
    objects: frozenset[str] = frozenset()


def _runs_on_every_way(
    func: ast.AST,
    point: ast.stmt,
    call: ast.stmt,
    landed: Sequence[ast.stmt] = (),
    built: frozenset[int] = frozenset(),
    *,
    said: Optional[list[str]] = None,
    file: str = "",
    changing: Optional[_Changing] = None,
) -> bool:
    """Whether every way of the pass from *point* runs *call* (:func:`_every_way`), an ``if`` holding *call* that
    the literals every way from *point* binds decide toward it (:func:`_decided_from`) skipping nothing: the way is
    read to the outermost such ``if``, and from each one's arm to what it holds.  With *landed*, the statements the
    arm hands its value to, an ``if`` testing one's row count holds *call* on the side saying it changed a row
    (:func:`_changed_side`), and so does one whose test what the ways from that side bind decide toward *call*
    (:func:`_landed_decides`; *built*, the bindings making a new object): every way where the arm's write landed
    and stands (a ``raise`` a handler rolls back ends none) -- those ``if`` tests spelled into *said* as
    :attr:`HistoryPair.writes_given` spells its tests.  With *changing*, an ``if`` whose test holds where the arm's
    statement changed the value holds *call* too (:func:`_change_decides`)."""
    target: ast.stmt = call
    inner: list[tuple[list[ast.stmt], ast.stmt]] = []
    for node in pathcond.ancestors(call):
        if node is func or not isinstance(node, ast.If) or _under(point, node) or node is point:
            break
        arm = node.body if _in_block(target, node.body) else node.orelse
        on_body = arm is node.body
        spelled = f"{file}:{node.lineno} {ast.unparse(node.test)} is {on_body}"
        if _decided_from(func, point, node) is on_body:
            pass
        elif _changed_side(func, node, on_body, landed) or _landed_decides(func, node, on_body, landed, built):
            if said is not None:
                said.append(spelled)
        elif changing is not None and _change_decides(func, node, on_body, landed, built, changing):
            if said is not None:
                said.append(spelled)
        else:
            break
        inner.append((arm, target))
        target = node
    standing = bool(landed)
    if not _every_way(func, point, target, standing):
        return False
    return all(arm[0] is held or _every_way(func, arm[0], held, standing) for arm, held in inner)


def _cover_together(
    pairs: list[HistoryPair], covered: dict[int, tuple[dict[int, list[str]], Sequence[ast.stmt]]]
) -> None:
    """:attr:`HistoryPair.taken_if_changed_with` of the level-0 *pairs* of one arm: a pair recording the arm's row
    (*row* same), not taken_if_changed, whose landed statements each are covered -- by its own call or by another such
    pair's (*covered*, per call line: the landed statements each covers where the value changed, with the tests it
    takes) --, with at least one covered by its own call and at least one by others only, names those others; its
    taken_tests gain their tests there.  retryTask_JEDI's 5377 and 5391, each covering one of 5368 / 5385; a call
    recording another row (5403's child task, or another subject's) covers none.  A call covering none of them records
    no change of the arm's, whoever covers the rest: post_process_tasks' 156 (pin s), the next task's, after 165's
    ``task_spec.status = "broken"`` lands at 168."""
    for pair in pairs:
        if pair.taken_if_changed or pair.row != HISTORY_ROW_SAME or pair.call not in covered:
            continue
        own, landed = covered[pair.call]
        if not landed or not own:
            continue
        others: set[int] = set()
        tests: list[str] = [test for one in landed for test in own.get(id(one), [])]
        for one in landed:
            if id(one) in own:
                continue
            by = [
                other
                for other in pairs
                if other is not pair
                and other.row == HISTORY_ROW_SAME
                and other.call in covered
                and id(one) in covered[other.call][0]
            ]
            if not by:
                break
            others |= {other.call for other in by}
            tests += [test for other in by for test in covered[other.call][0][id(one)]]
        else:
            if others:
                pair.taken_if_changed_with = sorted(others)
                pair.taken_tests = sorted(set(tests))


def _runs_where(
    func: ast.AST, start: ast.stmt, target: ast.stmt, turned: Sequence[ast.AST] = ()
) -> Optional[_Tests]:
    """The tests under which every way of the pass from *start* runs *target*, walked as :func:`_runs_on_every_way`
    walks a call (no statement landed): each ``if`` holding *target* -- *start* itself among them where it is one,
    its test read there -- that the literals every way from *start* binds do not decide is one, ``(the if, the side
    holding target)``, outermost first; ``()`` where *target* runs on every way, ``None`` where it does on none so
    read: a way leaving short of it whatever the tests say (a ``continue`` before it, a turn ended), a test decided
    against it.  The loops *turned* go round once at least (:func:`_every_way`): *target* is then the first
    statement of a loop over a collection holding the object."""
    if target is start:
        return ()
    goal: ast.stmt = target
    inner: list[tuple[list[ast.stmt], ast.stmt]] = []
    tests: list[tuple[ast.If, bool]] = []
    for node in pathcond.ancestors(target):
        if node is func or not isinstance(node, ast.If) or _under(start, node):
            break
        arm = node.body if _in_block(goal, node.body) else node.orelse
        on_body = arm is node.body
        side = None if node is start else _decided_from(func, start, node)
        if side is None:
            tests.append((node, on_body))
        elif side is not on_body:
            return None
        inner.append((arm, goal))
        goal = node
    if goal is not start and not _every_way(func, start, goal, turned=turned):
        return None
    if not all(arm[0] is held or _every_way(func, arm[0], held) for arm, held in inner):
        return None
    return tuple(reversed(tests))


def _cover_ways(pairs: list[HistoryPair], ways: dict[int, list[tuple[ast.stmt, _Tests]]], file: str) -> None:
    """:attr:`HistoryPair.taken_with` of the level-0 *pairs* of one arm: same pairs after the point, not taken,
    writing the same history, whose ways -- *ways*, per call line: each segment's start and the tests it runs under
    (:func:`_runs_where`) -- part at one position, equal before it and with no test after it, and whose tests there
    make up every way: each outcome of those ``if`` s satisfies one pair's.  Each names the others whose tests
    differ, and its taken_tests gain theirs and its own.  setupper.update_jobs' 174 (pin s): 207 and 210 run under
    205's ``if``, the fill at 213 that 221 hands on under its ``else``."""
    groups: dict[tuple[tuple[int, ...], tuple[str, ...]], list[tuple[HistoryPair, _Tests]]] = defaultdict(list)
    for pair in pairs:
        walked = ways.get(pair.call)
        if walked is None or pair.level or pair.taken or pair.row != HISTORY_ROW_SAME or pair.order != HISTORY_AFTER:
            continue
        parted = next((index for index, (_start, tests) in enumerate(walked) if tests), None)
        if parted is None or any(tests for _start, tests in walked[parted + 1 :]):
            continue
        key = (tuple(id(start) for start, _tests in walked[: parted + 1]), tuple(pair.history))
        groups[key].append((pair, walked[parted][1]))
    for members in groups.values():
        ifs = sorted({id(node) for _pair, tests in members for node, _side in tests})
        if len(members) < 2 or len(ifs) > 8:
            continue
        sides = [{(id(node), side) for node, side in tests} for _pair, tests in members]
        if not all(
            any(all((one, choice[ifs.index(one)]) in held for one, _side in held) for held in sides)
            for choice in product((True, False), repeat=len(ifs))
        ):
            continue
        for (pair, tests), held in zip(members, sides, strict=True):
            others = [(other, said) for (other, said), theirs in zip(members, sides, strict=True) if theirs != held]
            pair.taken_with = sorted({other.call for other, _said in others})
            spelled = {
                f"{file}:{node.lineno} {ast.unparse(node.test)} is {side}"
                for node, side in [*tests, *(one for _other, said in others for one in said)]
            }
            pair.taken_tests = sorted(set(pair.taken_tests) | spelled)


def _changed_side(func: ast.AST, test: ast.If, on_body: bool, landed: Sequence[ast.stmt]) -> bool:
    """Whether *test* reads the row count of one of *landed* (:func:`rowcounts.tests_of`) and its body (*on_body*)
    or its ``else`` is the side saying the statement changed a row: ``if nRow > 0:`` after ``nRow =
    self.cur.rowcount``."""
    for statement in landed:
        for node, body, other in rowcounts.tests_from(func, statement):
            if node is test:
                return (body if on_body else other) in (ROWS_SOME, ROWS_ONE)
    return False


def _landed_decides(
    func: ast.AST,
    test: ast.If,
    on_body: bool,
    landed: Sequence[ast.stmt],
    built: frozenset[int],
    expr: Optional[ast.expr] = None,
) -> bool:
    """Whether, on every way from each side of a row-count test of *landed* saying the statement changed a row
    (:func:`rowcounts.tests_of`) -- or from the statement itself where nothing tests its count --, the names *test*
    reads hold values deciding it toward its body (*on_body*) or its
    ``else`` -- each walked from the side's first statement to the head of a loop holding both, one turn
    (:func:`pathcond.flag_values`, a binding in *built* holding a new object).  activateJob's ``if updatedFlag:``, the flag set to ``True`` on the side of ``if n == 0:``
    that changed a row; resetDefinedJob's ``if job is not None:``, ``job = None`` before it and ``job = JobSpec()`` on
    that side (its other way raises).  *expr*, the test as read in its place (:func:`_change_decides`)."""
    checked = test.test if expr is None else expr
    names = sorted({one.id for one in walk(checked) if isinstance(one, ast.Name)})
    if not names or not landed:
        return False
    # Each count test's side saying the statement changed a row; a statement nothing tests the count of lands where it
    # runs (activateJob's INSERT, run only on the side of the DELETE's test that moved the row): walked from itself.
    starts: list[ast.stmt] = []
    for statement in landed:
        sides = [
            arm[0]
            for node, body, other in rowcounts.tests_from(func, statement)
            for arm, side in ((node.body, body), (node.orelse, other))
            if arm and side in (ROWS_SOME, ROWS_ONE)
        ]
        starts += sides or [statement]
    if not starts:
        return False
    for start in starts:
        # One turn of a loop holding both (activateJob's retry loop resets the flag at its top, and a later turn may
        # reach the test by the side that changed nothing): the walk stops at that loop's head, as _every_way reads
        # one turn.
        stops = [loop for loop in flow.loops_around(start) if _under(test, loop)]
        state = pathcond.flag_values(func, start, {}, stops=stops, tracked=names, built=built).get(id(test.test))
        if state is None:
            return False
        held = {name: value for name, value in state.items() if name in names and value is not pathcond.FLAG_UNKNOWN}
        if len(held) != len(names) or pathcond.decided(checked, held) is not on_body:
            return False
    return True


def _change_decides(
    func: ast.AST, test: ast.If, on_body: bool, landed: Sequence[ast.stmt], built: frozenset[int], changing: _Changing
) -> bool:
    """Whether *test* goes toward its body (*on_body*) or its ``else`` on every way the arm's statement changed the
    value -- its value-change tests (:func:`_change_atoms`) read as holding there, the rest decided by its literals or
    as :func:`_landed_decides` decides it.  updateJobStatus' ``updatedFlag and oldJobStatus is not None and
    oldJobStatus != jobStatus``; retryTask_JEDI's ``newTaskStatus == "exhausted" or newTaskStatus != taskStatus``.
    The test is read in its place (:func:`_test_read`): updateJob's ``if status_changed:`` (712, pin s) is
    ``updatedFlag and job.jobStatus != last_jobstatus`` (711)."""
    expr = _test_read(func, test)
    atoms = _change_atoms(func, test, changing, expr)
    if not atoms:
        return False
    read = _put_atoms(expr, atoms)
    side = pathcond.decided(read, {})
    if isinstance(side, bool):
        return side is on_body
    return _landed_decides(func, test, on_body, landed, built, read)


def _test_read(func: ast.AST, test: ast.If) -> ast.expr:
    """*test*'s test with each name in a place of its truth -- the test itself, an operand of an ``and`` / ``or`` or a
    ``not`` -- read as its value where the name holds that value there, to depth 3: its one binding (not nested) a
    plain assignment before the ``if`` that every way to it passes, and none of the names its value reads -- names, and
    the roots of attribute chains -- bound again, nor a chain it reads written, between the two (:func:`reaching_from`).
    A name in a comparison stays a name: what it holds is the comparison's reading (:func:`_holds_arm_value`,
    :func:`_fetched`).  Parsed again from text; the test itself where no name is so read."""

    def read(expr: ast.expr, depth: int) -> ast.expr:
        if isinstance(expr, ast.Name):
            value = _held_value(func, expr.id, test) if depth < 3 else None
            if value is None:
                return expr
            return read(ast.parse(ast.unparse(value), mode="eval").body, depth + 1)
        if isinstance(expr, ast.BoolOp):
            expr.values = [read(one, depth) for one in expr.values]
        elif isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            expr.operand = read(expr.operand, depth)
        return expr

    return read(ast.parse(ast.unparse(test.test), mode="eval").body, 0)


def _held_value(func: ast.AST, name: str, at: ast.stmt) -> Optional[ast.expr]:
    """The value *name* holds at *at* where its one binding is a plain assignment every way to *at* passes, with no
    name or chain its value reads bound or written again between them (:func:`_test_read`); ``None`` otherwise."""
    bound = [one for one in pathcond.bindings(func, name) if not one.nested]
    if len(bound) != 1:
        return None
    one = bound[0]
    if one.kind not in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED) or one.unpacked or one.value is None:
        return None
    site = one.site
    if not isinstance(site, ast.stmt) or not _passes(flow.passes_before, at, [site]):
        return None
    sites: list[ast.AST] = []
    for node in walk(one.value):
        if isinstance(node, ast.Name):
            sites += [other.site for other in pathcond.bindings(func, node.id) if not other.nested]
        elif isinstance(node, ast.Attribute) and pathcond.chain_root(node) is not None:
            sites += pathcond.chain_writes(func, ast.unparse(node))
    if [other for other in reaching_from(site, at, sites) if other is not site]:
        return None
    return one.value


def _put_atoms(expr: ast.expr, atoms: dict[str, bool]) -> ast.expr:
    """*expr* parsed again from its text -- as pathcond's chain copies are: the test's nodes carry ``parent`` up the
    module -- with each comparison of *atoms* (keyed by its text) put as its constant, and each name of *atoms* (keyed
    by the name) put as its constant where it stands in a place of its truth: the test itself, an operand of ``and``
    / ``or`` or of ``not``."""

    class _Put(ast.NodeTransformer):
        def visit_Compare(self, node: ast.Compare) -> ast.AST:
            said = ast.unparse(node)
            if said in atoms:
                return ast.copy_location(ast.Constant(value=atoms[said]), node)
            return self.generic_visit(node)

    def truth(node: ast.expr) -> ast.expr:
        if isinstance(node, ast.Name) and node.id in atoms:
            return ast.copy_location(ast.Constant(value=atoms[node.id]), node)
        if isinstance(node, ast.BoolOp):
            node.values = [truth(one) for one in node.values]
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            node.operand = truth(node.operand)
        return node

    return truth(_Put().visit(ast.parse(ast.unparse(expr), mode="eval").body))


def _truth_names(expr: ast.expr) -> list[str]:
    """The names standing in a place of *expr*'s truth (:func:`_put_atoms`)."""
    if isinstance(expr, ast.Name):
        return [expr.id]
    if isinstance(expr, ast.BoolOp):
        return [name for one in expr.values for name in _truth_names(one)]
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return _truth_names(expr.operand)
    return []


def _change_atoms(
    func: ast.AST, test: ast.stmt, changing: _Changing, expr: Optional[ast.expr] = None, depth: int = 0
) -> dict[str, bool]:
    """The comparisons in *test* holding one way wherever the arm's statement changed the value, each with that way:
    ``<arm's value> != <row value>`` True, ``==`` False -- the arm's value as :func:`_holds_at` reads it at *test*,
    the row value a name every binding of which is a fetched row's (:func:`_fetched`) -- and, beside such a
    comparison, ``<that row value> is not None`` True (the row held a value), ``is None`` False.  And each name in a
    place of the test's truth that is a flag true only where the value changed (:func:`_flag_of_change`), True: a
    kept write's recorder under updateTask_JEDI's ``if statusUpdated:`` (1569, pin s).  *expr*, the test as read in
    its place (:func:`_test_read`); for a statement other than an ``if`` (a flag's binding), the expression read
    there."""
    found: dict[str, bool] = {}
    rows: set[str] = set()
    checked = cast(ast.If, test).test if expr is None else expr
    compares = [node for node in walk(checked) if isinstance(node, ast.Compare) and len(node.ops) == 1]
    for node in compares:
        if not isinstance(node.ops[0], (ast.NotEq, ast.Eq)):
            continue
        sides = (node.left, node.comparators[0])
        for value, read in (sides, sides[::-1]):
            if (
                isinstance(read, ast.Name)
                and _fetched(func, read.id)
                and _holds_at(func, changing, test, value)
            ):
                found[ast.unparse(node)] = isinstance(node.ops[0], ast.NotEq)
                rows.add(read.id)
                break
    for node in compares:
        if (
            isinstance(node.ops[0], (ast.IsNot, ast.Is))
            and isinstance(node.left, ast.Name)
            and node.left.id in rows
            and isinstance(node.comparators[0], ast.Constant)
            and node.comparators[0].value is None
        ):
            found[ast.unparse(node)] = isinstance(node.ops[0], ast.IsNot)
    if depth < 3:
        for name in _truth_names(checked):
            if name not in found and _flag_of_change(
                func,
                name,
                lambda holder, side: _holds_where_changed(func, holder, holder.test, side, changing, depth + 1),
                lambda value, site: isinstance(site, ast.stmt)
                and _holds_where_changed(func, site, value, True, changing, depth + 1),
            ):
                found[name] = True
    return found


def _holds_where_changed(
    func: ast.AST, at: ast.stmt, expr: ast.expr, side: bool, changing: _Changing, depth: int
) -> bool:
    """Whether *expr*, read at *at*, goes the way *side* says on every way the arm's statement changed the value: its
    change atoms (:func:`_change_atoms`) put as their constants decide it, with nothing else."""
    atoms = _change_atoms(func, at, changing, expr, depth)
    if not atoms:
        return False
    decided = pathcond.decided(_put_atoms(expr, atoms), {})
    return isinstance(decided, bool) and decided is side


def _arm_names(point: ast.stmt) -> tuple[Optional[str], Optional[str]]:
    """The name an arm binds (``jobStatus = oldJobStatus``) or hands (``varMap[":jobStatus"] = jobStatus``), and the
    attribute chain it assigns (``job.jobStatus = "failed"``), as source."""
    if isinstance(point, ast.Assign) and len(point.targets) == 1:
        target = point.targets[0]
        if isinstance(target, ast.Name):
            return target.id, None
        if isinstance(target, ast.Subscript) and isinstance(point.value, ast.Name):
            return point.value.id, None
        if isinstance(target, ast.Attribute) and pathcond.chain_root(target) is not None:
            return None, ast.unparse(target)
    if isinstance(point, ast.AnnAssign) and point.value is not None and isinstance(point.target, ast.Name):
        return point.target.id, None
    return None, None


def _holds_at(func: ast.AST, changing: _Changing, at: ast.stmt, value: ast.expr) -> bool:
    """Whether *value*, read at *at*, holds what the arm at *changing.point* writes: after the arm as
    :func:`_holds_arm_value` reads it; before it -- *at* leads to the arm and the arm not to *at*, a flag's ``if``
    (updateTask_JEDI's 1466 before its flushed ``UPDATE`` at 1484, pin s) -- only for an arm binding no name and
    assigning no chain, its object's attribute the history is of, the object bound again on no way from *at* to the
    arm nor the chain written.  An arm binding a name or assigning a chain gives its value at the arm itself, which a
    test before it cannot read."""
    point = changing.point
    if not pathcond.leads_to(at, point) or pathcond.leads_to(point, at):
        return _holds_arm_value(func, changing, at, value)
    name, chain = _arm_names(point)
    if not (
        isinstance(value, ast.Attribute) and name is None and chain is None and value.attr in changing.attributes
    ):
        return False
    root = pathcond.chain_root(value)
    if root is None or ast.unparse(value.value) not in changing.objects:
        return False
    sites = [
        *(one.site for one in pathcond.bindings(func, root) if not one.nested),
        *pathcond.chain_writes(func, ast.unparse(value)),
    ]
    return not [one for one in reaching_from(at, point, sites) if one is not at]


def _holds_arm_value(func: ast.AST, changing: _Changing, at: ast.stmt, value: ast.expr, depth: int = 0) -> bool:
    """Whether *value*, read at *at*, holds what the arm at *changing.point* writes, on every way from the arm within
    one turn of the loops holding both: the name it binds or hands, or the attribute chain it assigns -- one of the
    attributes the history is of --, none bound again between (:func:`reaching_from`); or a name every way
    binds after the arm, each binding an ``a if t else b`` whose test the literals held from the arm decide toward
    such a value, or such a value itself (getTasksToExecCommand_JEDI's ``actualNewStatus = taskOldStatus if
    newTaskStatus == "dummy" else newTaskStatus`` after ``newTaskStatus = "running"``); or, for an SQL arm writing its
    column from another of its row, a name bound before the arm to that other column of the row
    (:func:`_row_column_held`: the dummy way's ``SET status=oldStatus`` and ``taskOldStatus``).  Where the arm binds
    its name to no literal and its branch names one (*changing.outcome*), the ``a if t else b`` whose test compares
    only that name with strings is decided by that literal (:func:`_outcome_decides`): 4436's ``newTaskStatus =
    taskOldStatus`` on its branches 'running' and 'scouting', 4446's ``commandStatusMap[commandStr]["doing"]`` on each
    of its seven, none of them "dummy" -- the dummy way is the SQL arm at 4469."""
    if depth > 3:
        return False
    point = changing.point
    name, chain = _arm_names(point)
    if isinstance(value, ast.Attribute) and name is None and chain is None and value.attr in changing.attributes:
        # A statement binding no name and assigning no chain -- a flushed statement persisting the object --: the
        # object's attribute holds what it writes where the object is bound again on no way between, nor the chain
        # written (a kept write's recorder, updateJob's ``job.jobStatus`` after its UPDATE at 539, pin s).
        root = pathcond.chain_root(value)
        if root is None or ast.unparse(value.value) not in changing.objects:
            return False
        sites = [
            *(one.site for one in pathcond.bindings(func, root) if not one.nested),
            *pathcond.chain_writes(func, ast.unparse(value)),
        ]
        return not [one for one in reaching_from(point, at, sites) if one is not point]
    if isinstance(value, ast.Attribute) and chain is not None and value.attr in changing.attributes:
        root = pathcond.chain_root(value)
        if ast.unparse(value) != chain or root is None:
            return False
        sites = [
            *(one.site for one in pathcond.bindings(func, root) if not one.nested),
            *pathcond.chain_writes(func, chain),
        ]
        return not [one for one in reaching_from(point, at, sites) if one is not point]
    if not isinstance(value, ast.Name):
        return False
    sites = [one.site for one in pathcond.bindings(func, value.id) if not one.nested]
    reached = reaching_from(point, at, sites)
    after = [one for one in reached if one is not point]
    if value.id == name:
        return not after
    if not after and _row_column_held(func, changing, value.id):
        # The column an SQL arm writes its own from, as a name read from the arm's row before it holds it.
        return True
    # Bound after the arm on every way: no way from the arm reaches *at* with the name bound before it.
    if not after or any(one is point for one in reached):
        return False
    for site in after:
        bound = [one for one in pathcond.bindings(func, value.id) if one.site is site and not one.nested]
        if len(bound) != 1 or bound[0].value is None or bound[0].unpacked:
            return False
        held = bound[0].value
        if isinstance(held, ast.IfExp):
            side = _literals_decide(func, point, held.test, site)
            if not isinstance(side, bool) and changing.outcome is not None and name is not None:
                named = [one.site for one in pathcond.bindings(func, name) if not one.nested]
                if not [one for one in reaching_from(point, site, named) if one is not point]:
                    side = _outcome_decides(held.test, name, changing.outcome)
            if not isinstance(side, bool):
                return False
            held = held.body if side else held.orelse
        if not isinstance(site, ast.stmt) or not _holds_arm_value(func, changing, site, held, depth + 1):
            return False
    return True


def _branch_literal(outcome: str) -> Optional[str]:
    """The literal a branch's *outcome* names; None for a value computed at run time (``runtime(...)``), one carried
    from another column (``passthrough(...)``), and no value (``None``, an SQL ``NULL``)."""
    if outcome.startswith("runtime(") or PASSTHROUGH_OUTCOME.match(outcome) or outcome in ("None", "NULL", "NO_TRANSITION"):
        return None
    return outcome


def _outcome_decides(test: ast.expr, name: str, outcome: str) -> Optional[bool]:
    """*test* decided with *name* holding the branch's literal *outcome* (:attr:`_Changing.outcome`), where each name
    it reads is compared with str constants: ``==`` / ``!=`` one, ``in`` / ``not in`` a display of them -- another
    name is unknown, and decides the test only where *name*'s comparison settles it.  The outcome is the junction's
    text of the value, so it is read only against strings -- against ``newTaskStatus == 1`` the text "1" would not
    say what the value 1 does --, and never for its truth."""
    reads = [node for node in ast.walk(test) if isinstance(node, ast.Name)]
    compares = [node for node in ast.walk(test) if isinstance(node, ast.Compare)]
    if len(reads) != len(compares):
        return None
    for node in compares:
        if len(node.ops) != 1 or not isinstance(node.left, ast.Name):
            return None
        right = node.comparators[0]
        if isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            constants = [right]
        elif isinstance(node.ops[0], (ast.In, ast.NotIn)) and isinstance(right, (ast.List, ast.Tuple, ast.Set)):
            constants = list(right.elts)
        else:
            return None
        if not all(isinstance(one, ast.Constant) and isinstance(one.value, str) for one in constants):
            return None
    side = pathcond.decided(test, {name: outcome})
    return side if isinstance(side, bool) else None


def _passed_column(outcome: str, subject: str) -> Optional[str]:
    """The column of its own row an arm's outcome says it writes the subject from: ``passthrough(JediTaskSpec
    .oldStatus)`` for ``JediTaskSpec.status`` gives ``oldStatus``; None for another class's attribute or any other
    outcome."""
    match = re.fullmatch(r"passthrough\((\w+)\.(\w+)\)", outcome)
    if match is None or match.group(1) != subject.rpartition(".")[0].rpartition(".")[2]:
        return None
    return match.group(2)


def _row_column_held(func: ast.AST, changing: _Changing, name: str) -> bool:
    """Whether the bare *name* holds, at the arm (*changing.point*), the column *changing.passed* of the row the arm's
    statement writes.  Its one binding unpacks a fetch of one statement's rows (``taskStatus, taskOldStatus, ... =
    resTC`` after ``resTC = self.cur.fetchone()``) at the position that statement's select list gives that column of
    one of the arm's tables (:func:`sqltext.select_items`); the statement names its row by the table's key column,
    filled with what the arm's write is keyed by (:attr:`_Arm.keys`), none of whose names is bound again on a way
    from the read to the arm; and no write of the column of that table runs on a way between.
    getTasksToExecCommand_JEDI's dummy way: ``SET status=oldStatus`` at 4469; ``taskOldStatus`` is the ``oldStatus``
    of 4377's ``SELECT status,oldStatus,wallTimeUnit,splitRule ... WHERE jediTaskID=:jediTaskID FOR UPDATE``, read
    in the same turn for the same ``jediTaskID``."""
    column, tables, keys, point = changing.passed, changing.tables, changing.keys, changing.point
    if not column or not tables or not keys or not changing.key or not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    bound = [one for one in pathcond.bindings(func, name) if not one.nested]
    if len(bound) != 1:
        return False
    site = bound[0].site
    if not (
        isinstance(site, ast.Assign)
        and len(site.targets) == 1
        and isinstance(site.targets[0], (ast.Tuple, ast.List))
        and isinstance(site.value, ast.Name)
        and not any(isinstance(one, ast.Starred) for one in site.targets[0].elts)
    ):
        return False
    positions = [index for index, one in enumerate(site.targets[0].elts) if isinstance(one, ast.Name) and one.id == name]
    fetched = [one for one in pathcond.bindings(func, site.value.id) if not one.nested]
    if len(positions) != 1 or len(fetched) != 1 or not isinstance(fetched[0].site, ast.stmt):
        return False
    fetch_call = fetched[0].value
    if not (isinstance(fetch_call, ast.Call) and isinstance(fetch_call.func, ast.Attribute) and fetch_call.func.attr == "fetchone"):
        return False
    runs = sql.executions(func)
    statements: dict[int, ast.stmt] = {}
    for run in runs:
        statement = mustprints._statement_of(run.call)
        if isinstance(statement, ast.stmt):
            statements[id(run)] = statement
    read = reaching(fetched[0].site, list({id(one): one for one in statements.values()}.values()))
    if len(read) != 1:
        return False
    (read_at,) = read
    if not isinstance(read_at, ast.stmt):
        return False
    for run in runs:
        if statements.get(id(run)) is not read_at:
            continue
        items = sqltext.select_items(run.sql) or ()
        position = positions[0]
        if position >= len(items):
            return False
        item = items[position]
        if item.kind != sqltext.ITEM_COLUMN or item.column != column.lower() or item.table not in tables:
            return False
        if not _keyed_alike(func, run, read_at, point, keys, changing.key):
            return False
    if not any(statements.get(id(run)) is read_at for run in runs):
        return False
    return not _column_written_between(func, read_at, point, column, tables)


def _keyed_alike(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    read_at: ast.stmt,
    point: ast.stmt,
    keys: frozenset[str],
    key: str,
) -> bool:
    """Whether *run*, read at *read_at*, names its row by ``<key> = :bind``, every value filling the bind there one of
    *keys* -- what the arm's write is keyed by, as its paths are spelled (a name bound at two places by the binding
    that reaches it, :class:`bamboo.codemap.panda.objects._Versions`) -- and no name in it bound again on a way from
    the read to the arm at *point*."""
    clauses = sqltext.where_clauses(run.sql)
    if not clauses or run.varmap is None:
        return False
    terms = sqltext._keys("WHERE " + clauses[0], set())
    bind = next((one for column, one in terms.items() if column.lower() == key.lower()), None)
    if bind is None:
        return False
    filled = sql.bound_values(func, run.varmap, bind, at=run)
    if not filled:
        return False
    # The paths as the write's keys spell them: a name bound at two places by the binding reaching it (``jediTaskID@587``).
    versions = panda_objects._Versions(func, panda_objects._local_names(func))
    for one in filled:
        paths = versions.paths(one.value)
        if not paths or any(path not in keys for path in paths):
            return False
        for root in {node.id for node in ast.walk(one.value) if isinstance(node, ast.Name)}:
            sites = [found.site for found in pathcond.bindings(func, root) if not found.nested]
            if [site for site in reaching_from(read_at, point, sites) if site is not read_at]:
                return False
    return True


def _column_written_between(
    func: ast.FunctionDef | ast.AsyncFunctionDef, read_at: ast.stmt, point: ast.stmt, column: str, tables: frozenset[str]
) -> bool:
    """Whether a statement *func* runs that writes *column* of one of *tables* (:func:`sqltext.writes`) may run on a
    way from the read at *read_at* to the arm at *point*."""
    for run in sql.executions(func):
        statement = mustprints._statement_of(run.call)
        if not isinstance(statement, ast.stmt) or statement is read_at:
            continue
        if not any(
            write.table.lower() in tables and any(one.lower() == column.lower() for one in write.columns)
            for write in sqltext.writes(run.sql)
        ):
            continue
        if reaching_from(read_at, statement, []) and reaching_from(statement, point, []):
            return True
    return False


#: The configuration objects PanDA reads its settings off; a test reading nothing else is a premise of a reading,
#: not a value a call can hand.
_CONFIG_NAMES = frozenset({"panda_config", "jedi_config"})
_CONFIG_HELPERS = frozenset({"hasattr", "getattr", "True", "False", "None"})


def _config_only(test: ast.expr) -> bool:
    """Whether *test* reads configuration and nothing else: ``not hasattr(panda_config, "record_statuschange") or
    panda_config.record_statuschange is not True``."""
    names = {node.id for node in ast.walk(test) if isinstance(node, ast.Name)}
    return bool(names & _CONFIG_NAMES) and names <= _CONFIG_NAMES | _CONFIG_HELPERS


class _Shaped:
    """A display a call hands whose items are not all literals (:func:`_handed_values`): no ``None`` and none of the
    other constants, true where it holds an item; any other comparison of it raises ``TypeError``, which the evaluator
    reads as undecided -- ``infoMap={"computingSite": site, ...}`` decides ``infoMap is not None``, not
    ``infoMap == {}``."""

    def __init__(self, kind: str, filled: Optional[bool]) -> None:
        self.kind = kind
        self.filled = filled

    def __repr__(self) -> str:
        return f"<a {self.kind} display, filled {self.filled}>"

    def __bool__(self) -> bool:
        if self.filled is None:
            raise TypeError("a display spreading only: its truth is not known")
        return self.filled

    def __eq__(self, other: object) -> bool:
        raise TypeError("a display's items are not known")

    __ne__ = __eq__

    def __lt__(self, other: object) -> bool:
        raise TypeError("a display's items are not known")

    __le__ = __gt__ = __ge__ = __lt__

    def __contains__(self, item: object) -> bool:
        raise TypeError("a display's items are not known")

    def __hash__(self) -> int:
        return hash((self.kind, self.filled))


def _shaped(expression: ast.expr) -> Optional[_Shaped]:
    """*expression* as a :class:`_Shaped` where it is a dict, list, tuple or set display; ``None`` for anything else.
    A dict display holds an item where it has a key of its own (``**`` spreads none for sure), a sequence where it
    has an element that is not ``*`` spread."""
    if isinstance(expression, ast.Dict):
        return _Shaped("dict", True if any(key is not None for key in expression.keys) else None)
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        kind = type(expression).__name__.lower()
        return _Shaped(kind, True if any(not isinstance(one, ast.Starred) for one in expression.elts) else None)
    return None


def _comprehended(expression: ast.expr) -> Optional[_Shaped]:
    """A comprehension as a :class:`_Shaped` of its kind -- its items not known, so whether it holds one is not."""
    if isinstance(expression, ast.DictComp):
        return _Shaped("dict", None)
    if isinstance(expression, (ast.ListComp, ast.SetComp)):
        return _Shaped("list" if isinstance(expression, ast.ListComp) else "set", None)
    return None


def _built_shape(expression: ast.expr) -> Optional[_Shaped]:
    """*expression* as a display (:func:`_shaped`) or a comprehension (:func:`_comprehended`)."""
    shaped = _shaped(expression)
    return shaped if shaped is not None else _comprehended(expression)


def _items_shaped(caller: ast.AST, container: ast.expr, part: str, seen: frozenset[str]) -> Optional[_Shaped]:
    """The shape of every *part* (``value`` of a dict, ``element`` of a sequence) of *container*, where every one
    is a display or a comprehension: a display's own items, a comprehension's value or element expression, or a
    local every binding of which is such a container (:func:`_named_shape`'s bindings)."""
    if isinstance(container, ast.Name):
        if container.id in seen:
            return None
        values = _bindings_of(caller, container.id)
        if not values:
            return None
        shapes = [_items_shaped(caller, one, part, seen | {container.id}) for one in values]
        return shapes[0] if all(one is not None for one in shapes) else None
    items: list[ast.expr]
    if part == "value" and isinstance(container, ast.Dict):
        items = [one for key, one in zip(container.keys, container.values, strict=True) if key is not None]
    elif part == "value" and isinstance(container, ast.DictComp):
        items = [container.value]
    elif part == "element" and isinstance(container, (ast.List, ast.Set, ast.Tuple)):
        items = [one for one in container.elts if not isinstance(one, ast.Starred)]
    elif part == "element" and isinstance(container, (ast.ListComp, ast.SetComp)):
        items = [container.elt]
    else:
        return None
    shapes = [_built_shape(one) for one in items]
    return shapes[0] if shapes and all(one is not None for one in shapes) else None


def _bindings_of(caller: ast.AST, name: str) -> list[ast.expr]:
    """What *caller*'s own statements bind the local *name* to by ``=``; ``[]`` where it is a parameter or bound any
    other way (an augmented assignment, a ``with``, an import, ``:=``, a ``del``) but by a loop."""
    args = getattr(caller, "args", None)
    if args is not None and name in {one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]}:
        return []
    found: list[ast.expr] = []
    for node in C.own_nodes(caller):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    found.append(node.value)
                elif any(isinstance(one, ast.Name) and one.id == name for one in ast.walk(target)):
                    return []
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            if node.value is None:
                return []
            found.append(node.value)
        elif isinstance(node, (ast.AugAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
            if node.target.id == name:
                return []
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            if any(isinstance(one, ast.Name) and one.id == name for one in ast.walk(node.optional_vars)):
                return []
        elif isinstance(node, ast.Delete):
            if any(isinstance(one, ast.Name) and one.id == name for one in node.targets):
                return []
    return found


def _named_shape(caller: ast.AST, name: str) -> Optional[_Shaped]:
    """What the local *name* of *caller* holds, as :func:`_shaped` reads a display, where every way its own statements
    bind it says: ``=`` a display or a comprehension, or a loop taking a container's values or elements every one of
    which is (:func:`_items_shaped`) -- throttleUserJobs' ``for panda_id, job_info in job_info_map.items()`` over
    ``{panda_id: {"computingSite": ...} for ...}``.  ``None`` where a way binds it otherwise, or none does."""
    shapes: list[Optional[_Shaped]] = [_built_shape(one) for one in _bindings_of(caller, name)]
    for node in C.own_nodes(caller):
        if not isinstance(node, (ast.For, ast.AsyncFor)):
            continue
        target, over = node.target, node.iter
        if isinstance(target, ast.Name) and target.id == name:
            if isinstance(over, ast.Call) and isinstance(over.func, ast.Attribute) and not over.args:
                part = {"values": "value"}.get(over.func.attr)
                shapes.append(_items_shaped(caller, over.func.value, part, frozenset()) if part else None)
            else:
                shapes.append(_items_shaped(caller, over, "element", frozenset()))
        elif isinstance(target, ast.Tuple) and any(
            isinstance(one, ast.Name) and one.id == name for one in ast.walk(target)
        ):
            # ``for k, v in m.items()``: the second name takes the values.
            if (
                isinstance(over, ast.Call)
                and isinstance(over.func, ast.Attribute)
                and over.func.attr == "items"
                and not over.args
                and len(target.elts) == 2
                and isinstance(target.elts[1], ast.Name)
                and target.elts[1].id == name
            ):
                shapes.append(_items_shaped(caller, over.func.value, "value", frozenset()))
            else:
                shapes.append(None)
    if not shapes or any(one is None for one in shapes):
        return None
    return shapes[0]


def _handed_values(caller: ast.AST, lines: Sequence[int], callee_name: str, callee: ast.AST) -> dict[str, object]:
    """The literals the call of *callee* at *lines* of *caller* hands its parameters, and the callee's literal
    defaults for those it hands nothing: ``record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)``
    leaves ``infoMap`` at ``{}`` and ``no_late_bulk_exec`` at ``True``; ``jobInfo``, handed a name bound to no
    display, is not read.  A display whose items are not all literals is read only as what it is (:class:`_Shaped`):
    updateJobStatus' call handing ``infoMap={"computingSite": computingSite, ...}`` decides ``infoMap is not None``;
    so does a name every binding of which holds one (:func:`_named_shape`: throttleUserJobs' ``infoMap=job_info``).
    Empty where no one call is found there or the call spreads ``*`` or ``**``."""
    if not isinstance(callee, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return {}
    found = [
        node
        for node in C.own_nodes(caller)
        if isinstance(node, ast.Call) and node.lineno in lines and ast.unparse(node.func)[:80] == callee_name
    ]
    if len(found) != 1:
        return {}
    call = found[0]
    if any(isinstance(one, ast.Starred) for one in call.args) or any(one.arg is None for one in call.keywords):
        return {}
    args = callee.args
    positional = [*args.posonlyargs, *args.args]
    defaults: dict[str, ast.expr] = dict(
        zip([one.arg for one in positional[len(positional) - len(args.defaults) :]], args.defaults, strict=True)
    )
    defaults.update(
        (one.arg, default) for one, default in zip(args.kwonlyargs, args.kw_defaults, strict=True) if default is not None
    )
    names = [one.arg for one in positional]
    if isinstance(call.func, ast.Attribute) and names and names[0] in ("self", "cls"):
        names = names[1:]
    handed: dict[str, ast.expr] = dict(zip(names, call.args, strict=False))
    handed.update((one.arg, one.value) for one in call.keywords if one.arg is not None)
    values: dict[str, object] = {}
    for name in [*names, *(one.arg for one in args.kwonlyargs)]:
        expression = handed.get(name, defaults.get(name))
        if expression is None:
            continue
        try:
            values[name] = ast.literal_eval(expression)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            shaped = _shaped(expression)
            if shaped is None and isinstance(expression, ast.Name):
                shaped = _named_shape(caller, expression.id)
            if shaped is not None:
                values[name] = shaped
    return values


def _lifted(
    func: ast.AST,
    site: ast.stmt,
    values: dict[str, object],
    given: list[str],
    file: str,
    changed: Optional[list[str]] = None,
    attributes: frozenset[str] = frozenset(),
) -> ast.stmt:
    """*site*, or the outermost ``if`` holding it that *values* decide toward it (:func:`pathcond.decided`) or that
    tests configuration alone (:func:`_config_only`, named into *given* as going toward it) -- or, with *changed*, one
    whose way toward it holds only where the function's statement changed the value it writes (:func:`_change_test`,
    named into *changed*): reached, it runs *site*: every way from the first statement of its arm passes what it
    holds (:func:`_every_way`)."""
    target = site
    for node in pathcond.ancestors(site):
        if node is func or not isinstance(node, ast.If):
            break
        on_body = _in_block(target, node.body)
        arm = node.body if on_body else node.orelse
        if not (arm[0] is target or _every_way(func, arm[0], target)):
            break
        if pathcond.decided(node.test, values) is on_body:
            target = node
        elif _config_only(node.test):
            given.append(f"{file}:{node.lineno} {ast.unparse(node.test)} is {on_body}")
            target = node
        elif changed is not None and _change_test(node.test, func, on_body, attributes=attributes):
            changed.append(f"{file}:{node.lineno} {ast.unparse(node.test)} is {on_body}")
            target = node
        else:
            break
    return target


def _excused(
    func: ast.AST, end: ast.stmt, values: dict[str, object], given: list[str], file: str, sites: Sequence[ast.stmt]
) -> bool:
    """Whether the ``return`` or ``raise`` *end* is no way out for *values*: a test *values* decide rules it out
    (:func:`pathcond.ruled_out_by`), or it is on a side holding none of *sites* of a test of configuration alone,
    which the reading takes as not going (named into *given*): ``if not hasattr(panda_config,
    "record_statuschange") or ...: return``."""
    if values and pathcond.ruled_out_by(end, func, values):
        return True
    for node in pathcond.ancestors(end):
        if node is func:
            break
        if isinstance(node, ast.If) and _config_only(node.test):
            on_body = _in_block(end, node.body)
            arm = node.body if on_body else node.orelse
            if any(_in_block(site, arm) for site in sites):
                return False
            given.append(f"{file}:{node.lineno} {ast.unparse(node.test)} is {not on_body}")
            return True
    return False


def _in_pass(call: ReachCall) -> bool:
    """Whether *call* runs within the pass making it: a plain call, or a request the corpus's client sends, whose
    handler runs before the reply comes (:data:`reach.HOW_SENT`: ``Client.kill_jobs`` posting to ``job/kill``); not a
    thread started, a function handed, nor a dunder Python runs unasked."""
    return call.how in ("call", reach.HOW_SENT) and not call.thread


def _raises_after(func: ast.AST, statement: ast.stmt) -> bool:
    """Whether a way of *func*'s pass from *statement* reaches a ``raise`` of its own: the call into it can end by
    the raise instead of going back to its caller."""
    raises = [node for node in C.own_nodes(func) if isinstance(node, ast.Raise)]
    return any(reaching_each(raises, [statement], entered=[statement], raised=()))


#: A cursor's methods handing back what a statement read.
_FETCHES = frozenset({"fetchone", "fetchall", "fetchmany"})


def _change_test(
    test: ast.expr, func: ast.AST, on_body: bool, depth: int = 0, attributes: frozenset[str] = frozenset()
) -> bool:
    """Whether the way of an ``if`` on *test* toward its body (*on_body*) or its ``else`` holds only where *func*'s
    statement changed the value it writes: a comparison of an attribute chain ending in one of *attributes* -- the
    value written, the attribute the history is of -- with a name every binding of which is a value of a row the
    function fetched, or ``None`` for no row (``statusInDB != taskSpec.status``; which column the row's value is of is
    not read); the side of a row-count test saying rows changed (:func:`rowcounts.arms`); a name every binding of which
    is ``False`` / ``None``, or ``True`` under such a test, or such a test itself (``statusUpdated``, ``status_changed =
    updatedFlag and job.jobStatus != last_jobstatus``); an ``and`` of such tests, toward its body.  A change of another
    attribute is not the value's."""
    if depth > 3:
        return False
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return _change_test(test.operand, func, not on_body, depth + 1, attributes)
    counted = rowcounts.arms(test, func)
    if counted is not None:
        return (counted[0] if on_body else counted[1]) in (ROWS_SOME, ROWS_ONE)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.NotEq, ast.Eq)):
        if isinstance(test.ops[0], ast.NotEq) is not on_body:
            return False
        sides = (test.left, test.comparators[0])
        return any(
            isinstance(written, ast.Attribute)
            and written.attr in attributes
            and pathcond.chain_root(written) is not None
            and isinstance(read, ast.Name)
            and _fetched(func, read.id)
            for written, read in (sides, sides[::-1])
        )
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) and on_body:
        return all(_change_test(one, func, True, depth + 1, attributes) for one in test.values)
    if isinstance(test, ast.Name) and on_body:
        return _flag_of_change(
            func,
            test.id,
            lambda holder, side: _change_test(holder.test, func, side, depth + 1, attributes),
            lambda value, _site: _change_test(value, func, True, depth + 1, attributes),
        )
    return False


def _flag_of_change(
    func: ast.AST,
    name: str,
    holds: Callable[[ast.If, bool], bool],
    is_change: Callable[[ast.expr, ast.AST], bool],
) -> bool:
    """Whether *name* is a flag true only where the statement changed the value: every binding of it in *func* (not
    nested) a plain assignment of ``False`` / ``None``, of ``True`` in an ``if`` whose way to it *holds* only where the
    value changed, or of such a test itself (*is_change*).  updateTask_JEDI's ``statusUpdated`` (pin s): ``False`` at
    1461, ``True`` at 1468 under 1466's ``statusInDB != taskSpec.status``; updateJob's ``status_changed =
    updatedFlag and job.jobStatus != last_jobstatus``.  One reading for the callee's record (:func:`_change_test`,
    :attr:`HistoryPair.writes_taken_if_changed`) and the arm's (:func:`_change_atoms`,
    :attr:`HistoryPair.taken_if_changed`), each saying what a change test is where it reads one."""
    bindings = [one for one in pathcond.bindings(func, name) if not one.nested]
    if not bindings:
        return False
    for one in bindings:
        value = one.value
        if one.kind not in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED) or one.unpacked or value is None:
            return False
        if isinstance(value, ast.Constant) and value.value in (False, None):
            continue
        if isinstance(value, ast.Constant) and value.value is True:
            holder = _holding_if(one.site, func)
            if holder is None or not holds(*holder):
                return False
            continue
        if not is_change(value, one.site):
            return False
    return True


def _holding_if(statement: ast.AST, func: ast.AST) -> Optional[tuple[ast.If, bool]]:
    """The innermost ``if`` of *func* holding *statement*, and whether it is in its body."""
    child = statement
    for node in pathcond.ancestors(statement):
        if node is func:
            return None
        if isinstance(node, ast.If):
            return node, _in_block(child, node.body)
        child = node
    return None


def _fetched(func: ast.AST, name: str, depth: int = 0) -> bool:
    """Whether every binding of *name* in *func* is a value of a row a cursor handed back -- an element unpacked from a
    fetch's result (``statusInDB, frozenTime = res``, ``res = self.cur.fetchone()``), a loop's target over one (``for
    (js,) in res_last_jobstatus``) or a name bound to such a value -- or ``None`` for no row."""
    if depth > 3:
        return False
    bindings = [one for one in pathcond.bindings(func, name) if not one.nested]
    if not bindings:
        return False
    for one in bindings:
        # A loop's target holds an element of what the loop goes over.
        value = one.site.iter if one.kind == pathcond.BIND_FOR and isinstance(one.site, (ast.For, ast.AsyncFor)) else one.value
        if value is None:
            return False
        if isinstance(value, ast.Constant) and value.value is None:
            continue
        if one.kind == pathcond.BIND_FOR or one.unpacked:
            if not _fetches(func, value, depth + 1):
                return False
            continue
        if isinstance(value, ast.Name) and _fetched(func, value.id, depth + 1):
            continue
        return False
    return True


def _fetches(func: ast.AST, value: ast.expr, depth: int) -> bool:
    """Whether *value* is a cursor's fetch, a subscript of one, or a name every binding of which is."""
    while isinstance(value, ast.Subscript):
        value = value.value
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in _FETCHES:
        return True
    if isinstance(value, ast.Name) and depth <= 3:
        bindings = [one for one in pathcond.bindings(func, value.id) if not one.nested]
        return bool(bindings) and all(
            one.value is not None
            and not one.unpacked
            and (
                (isinstance(one.value, ast.Constant) and one.value.value is None)
                or _fetches(func, one.value, depth + 1)
            )
            for one in bindings
        )
    return False


def _saves(func: ast.AST, arm: Optional[ast.stmt], paths: Iterable[str]) -> set[int]:
    """The lines of the statements of *func* an object arm at *arm* leads to (any, without *arm*) that write its
    object's row with its values: an execute handed ``<path>.valuesMap(...)`` -- itself, or a name a binding of which
    is -- or running a text holding ``<path>.bindUpdateChangesExpression()``, *path* one of *paths* (the object flush
    :mod:`flush` reads).  archiveJob's ``INSERT`` at 1697 with ``job.valuesMap()`` for ``job.jobStatus = "finished"``
    at 1671: the statement that changed the row, read on from as an SQL arm's are
    (:attr:`HistoryPair.taken_if_landed`).  A text setting the column by name (``SET status=:status``) is not one: its
    table is not known to be the object's (DEFT's ``T_TASK`` beside ``JEDI_Tasks``)."""
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return set()
    writing = {f"{path}.{method}" for path in paths for method in ("valuesMap", "bindUpdateChangesExpression")}
    found: set[int] = set()
    for run in sql.executions(func):
        for call in run.calls or (run.call,):
            statement = mustprints._statement_at(func, call.lineno)
            if statement is None or (
                arm is not None and (statement is arm or not pathcond.leads_to(arm, statement))
            ):
                continue
            # The call's text and binds, and the values of the bindings of the names they read that reach the call:
            # held there (:func:`pathcond.held_at`), not any one that may run before it -- activateJob's retry loop
            # binds ``varMap = job.valuesMap(onlyChanged=True)`` in one turn and ``varMap = {}`` before the next
            # turn's SELECT of the job's files, which writes nothing.
            parts: list[ast.expr] = list(call.args[:2])
            for part in list(parts):
                for name in (node for node in ast.walk(part) if isinstance(node, ast.Name)):
                    held = {id(site) for site in pathcond.held_at(func, name.id, statement).sites}
                    parts.extend(
                        one.value
                        for one in pathcond.bindings(func, name.id)
                        if one.value is not None and not one.nested and id(one.site) in held
                    )
            if any(
                isinstance(node, ast.Call) and ast.unparse(node.func) in writing for part in parts for node in ast.walk(part)
            ):
                found.add(call.lineno)
    return found


def _always_passes(
    func: ast.AST,
    sites: Sequence[ast.stmt],
    values: Optional[dict[str, object]] = None,
    file: str = "",
    changed: Optional[list[str]] = None,
    attributes: frozenset[str] = frozenset(),
    starts: Optional[Sequence[ast.stmt]] = None,
) -> tuple[bool, list[str]]:
    """Whether every way through *func* -- from its entry, or from each of *starts* where given, to a ``return``, a
    ``raise`` or its end -- passes one of *sites*, each passed once entered, its parameters holding *values*; a
    statement raises only where a ``raise`` says so, as :func:`flow.passes_after` reads a way.  A site under an ``if``
    the values decide toward it is passed where the ``if`` is (:func:`_lifted`); a way out they rule out is none
    (:func:`_excused`), nor, from *starts*, a raise that leaves their change undone (:func:`_undone_from`).  Beside it, the tests of configuration alone the answer takes as going the way that writes."""
    if not sites:
        return False, []
    values = values or {}
    given: list[str] = []
    lifted = [_lifted(func, site, values, given, file, changed, attributes) for site in sites]
    entry: list[ast.AST] = list(starts) if starts is not None else [func.args]  # type: ignore[attr-defined]
    undone = _undone_from(func, entry, lifted) if starts is not None else frozenset()
    ends = [
        node
        for node in C.own_nodes(func)
        if isinstance(node, (ast.Return, ast.Raise))
        and id(node) not in undone
        and not _excused(func, node, values, given, file, sites)
    ]
    if any(reaching_each(ends, entry, lifted, entered=lifted, raised=())):
        return False, []
    if reaching_end(func, entry, lifted, entered=lifted, raised=()):
        return False, []
    return True, sorted(set(given))


def _undone_from(func: ast.AST, starts: Sequence[ast.AST], lifted: Sequence[ast.AST]) -> frozenset[int]:
    """The ``id`` of each raise a handler of *func* rolls back (:func:`transactions.rolled_back_raises`) that no way
    from *starts* reaches through a commit, none of *lifted* passed: a way from a start ending there leaves the
    start's change undone -- archiveJob's ``raise RuntimeError(f"PandaID={job.PandaID} already deleted")`` at 1690
    after ``self.checkClonedJob(job, False)`` at 1645, caught by ``except Exception:`` running
    ``self._rollback(True)``.  A commit between keeps the change (the downstream loop's commits every nDownChunk
    jobs)."""
    undone = transactions.rolled_back_raises(func)
    if not undone or not starts:
        return frozenset()
    committed = [
        one
        for one in transactions.commit_statements(func)
        if reaching(one, list(starts), lifted, entered=lifted, raised=())
    ]
    return frozenset(
        id(node)
        for node in C.own_nodes(func)
        if isinstance(node, ast.Raise)
        and id(node) in undone
        and not (committed and reaching(node, committed, lifted, entered=lifted, raised=()))
    )


def _loops(node: ast.AST, func: ast.AST) -> list[ast.stmt]:
    """The loops of *func* holding *node*, innermost first."""
    held: list[ast.stmt] = []
    for one in pathcond.ancestors(node):
        if one is func:
            break
        if isinstance(one, _LOOPS):
            held.append(one)
    return held


def _root(node: ast.expr) -> ast.expr:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node


def _given(call: ast.Call, spec: callfacts.Mark) -> tuple[bool, Optional[ast.expr]]:
    """Whether the factory call is given its mark, and the expression it is given."""
    for keyword in call.keywords:
        if keyword.arg == spec.keyword:
            return True, keyword.value
    leading = call.args[: spec.position + 1]
    if len(call.args) > spec.position and not any(
        isinstance(one, ast.Starred) for one in leading
    ):
        return True, call.args[spec.position]
    return False, None


def _pieces(expression: ast.expr, func: ast.AST, depth: int = 0) -> list[_Piece]:
    """*expression* as text and holes: literal parts as strings, every other part as its expression.

    Read through an f-string, ``+``, ``"...".format(...)`` and a local bound
    once; any other expression is one hole.
    """
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return [expression.value]
    if isinstance(expression, ast.JoinedStr):
        out: list[_Piece] = []
        for part in expression.values:
            if isinstance(part, ast.Constant):
                out.append(str(part.value))
            elif isinstance(part, ast.FormattedValue):
                out.append(part.value)
        return out
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
        return _pieces(expression.left, func, depth) + _pieces(
            expression.right, func, depth
        )
    if (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Attribute)
        and expression.func.attr == "format"
        and isinstance(expression.func.value, ast.Constant)
        and isinstance(expression.func.value.value, str)
        and not expression.keywords
        and not any(isinstance(one, ast.Starred) for one in expression.args)
    ):
        formatted = _formatted(expression.func.value.value, expression.args)
        if formatted is not None:
            return formatted
    if (
        isinstance(expression, ast.Name)
        and depth < 2
        and isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef))
    ):
        bound = pathcond.single_definition(func, expression.id)
        if bound is not None and not keycolumns.is_parameter(func, expression.id):
            return _pieces(bound, func, depth + 1)
    return [expression]


def _formatted(template: str, args: list[ast.expr]) -> Optional[list[_Piece]]:
    """``"<jediTaskID={0}>".format(x)`` as pieces; ``None`` for a field this reading does not place."""
    out: list[_Piece] = []
    automatic = 0
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError:
        return None
    for literal, field, _spec, _conversion in parsed:
        if literal:
            out.append(literal)
        if field is None:
            continue
        if field == "":
            index = automatic
            automatic += 1
        elif field.isdigit():
            index = int(field)
        else:
            return None
        if index >= len(args):
            return None
        out.append(args[index])
    return out
