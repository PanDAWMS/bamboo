"""SQL write recognizer -- where the code settles a subject's value in the database.

The dominant write form in PanDA, and the one the attribute slice does not see.
A knight decides and a ``db_proxy_mods`` method writes, so most task and job
state changes reach the database as a bind rather than as an attribute
assignment::

    sqlU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
    sqlU += "SET status=:status,modificationTime=:updateTime "
    sqlU += " WHERE jediTaskID=:jediTaskID "
    varMap[":status"] = "tobroken"
    self.cur.execute(sqlU + comment, varMap)

Two things had to be settled before this could be read at all, and both are in
``sql`` and ``attribution`` rather than here:

* which statement a bind belongs to -- the ``execute`` call pairs them, and
  the ``SET`` clause is what distinguishes a write from a ``WHERE`` predicate
  using the identically named bind;
* which spec class a table holds -- nothing declares it, so it is inferred
  from the column names and pooled per table.

The junction is anchored where the value is *decided*, not at the ``execute``:
that is where the surrounding ``if`` says why, which is what a reader following
the map back needs to see.  Which statement that is depends on the form -- a
bind is decided at the Python assignment filling it, a value written inline at
the fragment that appended it to the statement.

Three forms reach a subject, and the third was the plan's named blind spot::

    SET status=:status      # decided in Python
    SET status='ready'      # decided in the statement
    SET status=oldStatus    # carried from another column

The last one is how a task comes back out of ``pending``.  Missing it did not
merely lose a write: it removed "the release path never fired" from the
candidate causes of a task stuck in ``pending``, which is one of the two
symptoms this map exists to explain.

``read_side`` reads the same statements the other way, at two resolutions.  A
``WHERE`` clause says which rows were asked for, and a status nothing selects
on is a status nothing moves a task out of; the table it names says *whose*
rows, which is the only thing a query predicated on nothing but a join key has
to say -- and the thing that makes "the finish is waiting on jobs" a fact the
map holds rather than one it has no room for.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import re
import time
from collections import deque
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Iterable,
    Iterator,
    NamedTuple,
    Optional,
    Sequence,
    TypeGuard,
    cast,
)

from pydantic import BaseModel

from bamboo.codemap import callfacts, objects, pathcond, values
from bamboo.codemap.astwalk import derived, walk
from bamboo.codemap.calls import (
    HANDS_PART,
    UNSET,
    Calls,
    CallSite,
    Placed,
    Recorded,
    Route,
    Target,
    Types,
    bare_name,
    def_name,
    def_named,
    keyed_setattr,
    own_nodes,
    receiver_parameter,
    spells,
    tested_parameters,
)
from bamboo.codemap.models import (
    CALL_READING_ROUTE,
    CHANGE_METHOD,
    CHANGE_STORE,
    FALL_BODY,
    FALL_ELSE,
    HOP_HANDED,
    HOP_KEPT,
    HOP_RETURNED,
    KEPT_DEPTH,
    KEPT_NO_CALL,
    KEPT_NOT_A_NAME,
    KEPT_TOO_DEEP,
    KEY_ATTRIBUTE,
    KEY_BOUND,
    KEY_COLUMN_EXPRESSION,
    KEY_COLUMN_HOLE,
    KEY_COLUMN_NONE,
    KEY_COLUMN_SEVERAL,
    KEY_COLUMN_STAR,
    KEY_COLUMN_TEXTS,
    KEY_COLUMN_UNREAD,
    KEY_CONSTANT,
    KEY_HANDED,
    KEY_JOINED,
    KEY_KEPT,
    KEY_NO_BIND,
    KEY_NO_MAP,
    KEY_NO_USE,
    KEY_PARAMETER,
    KEY_RETURNED,
    KEY_ROWS,
    KEY_SELF_FIELD,
    KEY_SEQUENCE,
    KEY_UNKNOWN,
    NEW_ROW_COMPUTED,
    NEW_ROW_HANDED,
    NEW_ROW_LITERAL,
    NEW_ROW_MOVED,
    NEW_ROW_NO_KEY,
    NEW_ROW_OTHER_CLASS,
    NEW_ROW_RETURNING,
    NEW_ROW_REWRITTEN,
    NEW_ROW_SEQUENCE,
    NEW_ROW_UNREAD,
    NEW_ROW_UPSERT,
    RESULT_AGGREGATE,
    RESULT_ROWS,
    RESULT_VARIES,
    SET_BIND,
    SET_EXPRESSION,
    SET_OBJECT,
    TAKES_ALL,
    TAKES_CHANGED,
    TAKES_EITHER,
    WRITE_OBJECT,
    AddedTerm,
    Anchor,
    Branch,
    CallReading,
    ConditionalGuard,
    ConditionNode,
    ConditionReading,
    ConditionValue,
    CoverageStat,
    DiagnosticTemplate,
    EntityNode,
    FunctionPrintsNode,
    GuardRead,
    HandedParameter,
    HandOn,
    HandOnPrint,
    HeldChange,
    HeldSource,
    JoinPair,
    JunctionNode,
    KeptHop,
    KeptWrite,
    KeyFrom,
    KeySource,
    ListPrint,
    OpenCrossing,
    OrderHole,
    ParameterFrom,
    PreconditionBind,
    PrintedBy,
    ReachNode,
    ReadingStop,
    ReadSiteNode,
    RouteRuledOut,
    RowFall,
    RowKeySource,
    RowLoop,
    RowsTerm,
    RowsWhere,
    SetFrom,
    SourceModule,
    SubjectNode,
    TermGuard,
    TermPlace,
    WriteBind,
    WriteFrom,
    WritePrint,
    pooled_cuts,
    pooled_frames,
)
from bamboo.codemap.panda import flow, mapentries, sql, sqleval, sqltext
from bamboo.codemap.panda.attribution import SpecAttributor, loop_only_names

# The block a decision records about itself reads the same way whichever slice
# found the write, so it is read in one place and imported rather than copied.
# Both halves of the map disagreeing about a fact is the failure this codebase
# has spent the most effort undoing.
from bamboo.codemap.panda.recognizers import progress
from bamboo.codemap.panda.recognizers import tables as table_records
from bamboo.codemap.panda.runs import HISTORY_KEYS, HISTORY_TABLES, ROW_KEYS
from bamboo.codemap.pathcond import (
    ancestors,
    arm_condition,
    attach_parents,
    binding_tests,
    bindings,
    compatible,
    enclosing_function,
    entries,
    exits_above,
    functions_with_owner,
    names_bound_by,
    path_condition,
    reaching_definitions,
    reaching_values,
    site_of,
    surviving_writes,
    targets_of,
)
from bamboo.codemap.reaching import reaching

if TYPE_CHECKING:
    from bamboo.codemap.reach import ReachGraph

SLICE_NAME = "sql-write"

#: Why a written column produced no outcome, named at the branch that decided
#: it rather than inferred afterwards.  Counting is not enough here: the slice
#: went five rounds with a ratio that said 89% and nothing that said which
#: tenth, and a shape that should be read reads exactly like a value this code
#: does not decide.
#:
#: ``ACCOUNTED_FOR`` holds the reasons that are **not** gaps in the extraction
#: -- the same distinction ``uncovered_tables`` already draws for a table that
#: holds no spec.  Kept as a set beside the strings so a reader adding a reason
#: has to decide which side it is on.
NO_VARMAP = "the execute call names no varmap"
VARMAP_FROM_OUTSIDE = "the varmap is not built in this function"
BOUND_OUTSIDE_WINDOW = "bound outside the window this execution owns"
PLACEHOLDER_COMPUTED = "the placeholder is spelled by an expression"
VARMAP_IS_A_LIST = "the varmap is one of a list handed to executemany"
NOTHING_BINDS_IT = "nothing in this function binds this placeholder"
NO_DECIDING_FRAGMENT = "the fragment that wrote this value could not be located"

#: The read side counts statements, not columns, so its reasons are about how
#: a query is run rather than where a value came from.  ``sql.executions``
#: accepts a call by a runner's name (``sql.runners``: the cursor's
#: ``execute`` / ``executemany`` and the functions handing their statement on
#: to one); each reason below is one of the ways a statement this slice
#: assembled fails to reach it.
RUN_BUT_TEXT_DIFFERS = "run through an accepted call, but the call is never handed this text"
RUN_THROUGH_OTHER_FORM = "run through a call form the reader does not accept"
NOT_RUN_HERE = "assembled here and not run here"

#: Reasons that are not gaps in the extraction.  ``NOT_RUN_HERE`` is a statement
#: handed to a caller to run, so the function that assembled it is not where it
#: could have been read.  ``BOUND_OUTSIDE_WINDOW`` is the window doing its job;
#: see :func:`sql.bound_values`.  ``VARMAP_FROM_OUTSIDE`` is here for the shape
#: where the map really does arrive as a parameter, and on this corpus it fires
#: **nowhere** -- which is a correction worth keeping: 51 columns were first read
#: that way, and the varmap turned out to be a list handed to ``executemany``
#: with every value filled in the same function.  A reason that sounds like "not
#: our business" is the one to check against the call form before believing.
#:
#: What is deliberately *not* here: ``hs_scrapers`` writes five of seven columns
#: from a row of a parsed HTML table, and those land on the gap side under
#: ``NOTHING_BINDS_IT``.  The walk has a terminal for exactly that ("a value
#: another system supplies"), but nothing here can yet tell such a row from a
#: helper filling the same map, and guessing would put a judgement where a
#: measurement belongs.
#:
#: **Being on this side does not take a candidate out of the denominator.**  The
#: ratio still counts it, because changing what counts as a candidate would
#: move ``slice coverage`` and hide the judgement inside a number that looks
#: like a measurement.
ACCOUNTED_FOR = frozenset(
    {VARMAP_FROM_OUTSIDE, BOUND_OUTSIDE_WINDOW, NOT_RUN_HERE}
)


#: A row precondition naming a bind nothing in the function fills.  Kept as
#: the raw term rather than dropped -- ``jobStatus=:oldJobStatus`` still says
#: truly which column is tested -- and counted, because the value is what makes
#: the guard comparable with what a reader selects on.
PRECONDITION_BIND_UNSETTLED = "the row precondition names a bind nothing here fills"


class Unexplained(NamedTuple):
    """One counted column the slice could not account for, and why.

    Carries the junction name it *would* have joined so that a reader can tell
    the two severities apart: a column whose junction exists is a way of
    setting a value missing from a junction that looks complete, and the map's
    enumeration is the thing being relied on.  A column whose junction does not
    exist is a value the map cannot offer at all.
    """

    reason: str
    file: str
    owner: str
    table: str
    column: str
    junction: str
    detail: str = ""
    """What the failing branch had in hand, for a reader who has to go look.

    The reason names a class; this names the instance.  Without it "nothing in
    this function binds this placeholder" sends a reader to a function that
    plainly does bind it, and the disagreement is in which varmap or which
    spelling -- neither of which the class can carry.
    """


def _declared_spelling(
    attributor: SpecAttributor, spec_class: str, column: str
) -> Optional[str]:
    """Return the attribute as the spec declares it, matching case-insensitively.

    SQL and Python disagree on case for the same field -- ``modificationTime``
    is written ``modificationtime`` in statements -- and a subject keyed on the
    SQL spelling would never join with one keyed on the attribute spelling,
    quietly splitting one subject in two.
    """
    declared = attributor.declared_attributes(spec_class)
    lowered = column.lower()
    for attribute in declared:
        if attribute.lower() == lowered:
            return attribute
    return None


def _subject_of(
    attributor: SpecAttributor,
    spec_class: Optional[str],
    table: str,
    column: str,
) -> tuple[str, str, str]:
    """Return ``(qualifier, attribute, qualifier kind)`` for a written column.

    A subject's key needs a qualifier that disambiguates -- ``status`` means
    eight different things unqualified -- and a *table* qualifies as well as a
    class does.  For a SQL write it is arguably the better name: the class is
    inferred from the columns, while the table is what the statement says.

    **The class stays canonical wherever one exists**, though, because
    ``jobsActive4``, ``jobsDefined4`` and ``jobsArchived4`` are one
    ``JobSpec.jobStatus`` split across a job's lifetime.  Keying on the table
    would make three subjects out of one, and would file an attribute write and
    a SQL write to the same field under different names.

    Where no class exists the table qualifies instead, which is how
    ``ddm_endpoint.blacklisted`` -- the writer behind a blacklisted RSE, and a
    root cause the map is supposed to reach -- becomes reachable at all.  What
    tells the bookkeeping apart is the criteria, not the absence of a spec class.
    """
    if spec_class is not None:
        attribute = _declared_spelling(attributor, spec_class, column)
        if attribute is not None:
            return spec_class, attribute, "spec"
        # The table holds this spec but the column is not a declared attribute
        # -- a join key or a housekeeping column.  It is still a column of a
        # real table, so it is qualified by the table like any other.
    return table, column, "table"


def _term_subject(attributor: SpecAttributor, term: "sqltext.Term") -> str:
    """The subject a statement's term is about, named as a write to that column would be."""
    return _column_subject(attributor, term.table, term.column)


def _column_subject(attributor: SpecAttributor, table: str, column: str) -> str:
    """The subject *table*'s *column* is, named as a write to that column would be."""
    qualifier, attribute, _kind = _subject_of(attributor, attributor.class_for_table(table), table, column)
    return SubjectNode.make_name(qualifier, attribute)


def _run_stops(run: sql.Execution, rel_path: str, owner: str) -> list[ReadingStop]:
    """Where reading one statement that *was* read stopped.

    With the tables the statement reads, so a stop can be told apart by
    whether it is in a query at all.  A gap in the ``VALUES`` of an ``INSERT``
    and a gap in a ``SELECT``'s ``WHERE`` are the same reason and different
    answers to "which rows did this function pick up".  The columns a write
    names that were not read (:attr:`sql.Execution.unread_columns`) are stops
    too, and a plain ``UPDATE`` reads no table, so they are not about rows.
    """
    read_tables = sorted({table for verb, table in _table_verbs(run.reading) if verb == "read"})
    # A table taken through an interpolation is not among them, whatever else the text names.
    known = not any(stop.reason == sql.FROM_IS_A_HOLE for stop in run.unresolved)
    return [
        ReadingStop(
            reason=stop.reason,
            detail=stop.source,
            file=rel_path,
            owner=owner,
            line=stop.line,
            statement=run.call.lineno,
            reads=read_tables,
            reads_known=known,
        )
        for stop in (*run.unresolved, *run.unread_columns)
    ]


def _skip_stops(skipped: list[sql.Skip], rel_path: str, owner: str) -> list[ReadingStop]:
    """An execution nothing was read out of, as a stop on the statement it runs.

    Its text is not known, so its tables are not either, and the stop says so
    rather than reading as a write.
    """
    return [
        ReadingStop(
            reason=skip.reason,
            detail=skip.detail,
            file=rel_path,
            owner=owner,
            line=skip.line,
            statement=skip.line,
            reads=[],
            reads_known=False,
        )
        for skip in skipped
    ]


def distinct_stops(stops: list[ReadingStop]) -> list[ReadingStop]:
    """One stop per place the reading stopped, the tables of every variant merged.

    A statement is read once per variant -- ``lockJobsForReassign`` builds
    one per table it may read -- and each variant carried the same stop, so
    a fragment the build could not render was counted as many times as the
    statement had shapes.  The count was of shapes, the list of places.
    """
    merged: dict[tuple, ReadingStop] = {}
    for stop in stops:
        key = (stop.reason, stop.detail, stop.file, stop.owner, stop.line, stop.statement)
        held = merged.get(key)
        if held is None:
            merged[key] = stop.model_copy(update={"reads": list(stop.reads)})
            continue
        held.reads = sorted(set(held.reads) | set(stop.reads))
        held.reads_known = held.reads_known and stop.reads_known
    return list(merged.values())


def statement_stops(
    func: ast.FunctionDef | ast.AsyncFunctionDef, rel_path: str
) -> list[ReadingStop]:
    """Every place reading *func*'s statements stopped, the build's way.

    The read half of what :func:`extract` records, for a caller holding one
    function rather than the corpus: ``derive-strategy`` says under each
    function that moves a value which of its statements the map could not
    read, and a second reading of the same source is how two counts of one
    thing come to disagree.  The precondition stops are the write's and are
    left to ``extract``.
    """
    owner = f"{rel_path}::{def_name(func)}"
    found: list[ReadingStop] = []
    seen: set[tuple[str, str, Optional[str], Optional[tuple[int, int]], str]] = set()
    skipped: list[sql.Skip] = []
    for run in sql.executions(func, skipped):
        key = (run.variable, run.sql, run.varmap, run.window, run.deferred)
        if key in seen:
            continue
        seen.add(key)
        found.extend(_run_stops(run, rel_path, owner))
    found.extend(_skip_stops(skipped, rel_path, owner))
    return distinct_stops(found)


def _row_key_source(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    rel_path: str,
) -> RowKeySource:
    """Where a guarded write's row keys were filled from -- see :class:`RowKeySource`.

    The values only: who handed them is read after the reach record, by the carry (:func:`attach_key_sources`).
    """
    values: list[tuple] = []
    if run.varmap is not None:
        for _column, bind in sorted(statement.keys.items()):
            values.extend(
                (filled.value, filled.site, frozenset())
                for filled in sql.bound_values(func, run.varmap, bind, run.window, at=run)
            )
    source = RowKeySource(
        owner=f"{rel_path}::{def_name(func)}",
        file=rel_path,
        statement=run.call.lineno,
        columns=sorted(statement.preconditions),
        keys=[f"{column}={bind}" for column, bind in sorted(statement.keys.items())],
    )
    source._filled = (func, rel_path, values)
    return source


def _key_froms(
    keyed: dict[tuple[str, int, str, str], KeyFrom],
    key_froms: list[KeyFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    rel_path: str,
    written: dict[str, set[int]],
) -> None:
    """Add *run*'s row-naming terms of *statement* to their :class:`KeyFrom` s, one per term however many texts run it.

    *run* is one call's (:func:`_each_call`).  The binds only -- where their values came from is read after the
    reach record (:func:`attach_key_sources`).  A term none of whose runs has a bind map is :data:`KEY_NO_MAP`; one
    whose runs fill none, :data:`KEY_NO_BIND`.
    """
    owner = f"{rel_path}::{def_name(func)}"
    for term, bind, mapping in _row_terms(func, run, statement):
        name = (owner, run.call.lineno, statement.table, term)
        record = keyed.get(name)
        if record is None:
            record = keyed[name] = KeyFrom(
                owner=owner,
                file=rel_path,
                statement=run.call.lineno,
                table=statement.table,
                term=term,
                keyed=mapping,
                unread=KEY_NO_MAP,
                each_element=bind.endswith(sqltext.IN_LIST_SUFFIX),
                deferred=run.deferred,
            )
            record._binds = (func, rel_path, [])
            key_froms.append(record)
        _ran_by(record, func, run)
        for subject, lines in written.items():
            record.writes[subject] = sorted({*record.writes.get(subject, ()), *lines})
        # A map written into the call -- ``execute(sql, {":vo": vo})`` -- is a bind map as a named one is.
        found = (
            sql.bound_values(func, run.varmap, bind, run.window, at=run)
            if run.varmap is not None
            else sql.inline_binds(run.call, bind)
        )
        if run.varmap is None and not found:
            continue
        binds = cast(tuple, record._binds)[2]
        binds.extend(found)
        record.unread = "" if binds else KEY_NO_BIND


def _row_terms(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, statement: sqltext.SqlWrite
) -> list[tuple[str, str, str]]:
    """``(term, bind, mapping)`` for each term of *statement* that names its rows: the ones its text spells
    (``jediTaskID=:jediTaskID``, an ``IN`` list a helper builds), *mapping* empty; and a term ``{}=:cr_{}`` it builds
    in a loop over a mapping's keys, one per key the mapping holds through the corpus's calls
    (:func:`sql.keyed_items`): ``updateTask_JEDI``'s ``jediTaskID=:cr_jediTaskID``, *mapping* ``criteria``."""
    terms = [(f"{column}={bind}", bind, "") for column, bind in sorted(statement.keys.items())]
    terms += [(f"{column} IN ({bind})", bind, "") for column, bind in sorted(statement.key_lists.items())]
    for item in sql.keyed_items(func, run, statement.key_holes, clause="WHERE"):
        terms += [(f"{key}={bind}", bind, ast.unparse(item.mapping)) for key, bind in sorted(item.binds.items())]
    return terms


def _ran_by(record: KeyFrom, func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> None:
    """Add the calls running *run*'s text with its map to where *record*'s write runs from (``KeyFrom._runs``)."""
    if record._runs is None:
        record._runs = (func, [])
    places = record._runs[1]
    places.extend(call for call in (run.calls or (run.call,)) if not any(call is one for one in places))
    if not any(run is one for one in record._executions):
        record._executions.append(run)


def _read_runs(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[sql.Execution]:
    """Each run of *func* at its own call: what the read statement at that call is read with.

    :func:`sql.executions` gives a text run from several calls with one map those calls together
    (:attr:`sql.Execution.calls`), its binds read at every one.  A read site is the statement at one call --
    ``insertnRunningInSiteData`` asks ``FLAG=snapshot`` at 1713 and ``FLAG=max`` at 1751, its map built anew between
    them -- so the read side, a route's reading of it and its key records read each call apart, as the write side's
    key records do (:func:`_each_call`).

    Kept on *func* per reading context, as :func:`sql.executions` keeps its runs: the readers hold what they read by
    the run (:func:`_text_run`, ``bound_sites``), and a new run at every ask read it all again -- the read side took
    twice its time on pin m.
    """
    key = sql.reading_context()
    held = getattr(func, "_sqlwrite_read_runs", None)
    if held is None:
        held = func._sqlwrite_read_runs = {}  # type: ignore[union-attr]
    if key not in held:
        held[key] = [run._replace(calls=(run.call,)) for run in sql.executions(func)]
    return list(held[key])


def _each_call(
    attributor: SpecAttributor,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    spec_class: Optional[str],
    settle,
    written: dict[str, set[int]],
) -> list[tuple[sql.Execution, dict[str, set[int]]]]:
    """*run* as each of its calls runs it, with the lines that call's binds write each subject's values on.

    The readers keep one run per text and map (:attr:`sql.Execution.calls`), which is what the statement does; but a
    key is one execution's.  restartTasksForContentsUpdate_JEDI runs its ``sqlTD`` at 1855 and 1862 for the rows its
    1830 selects and at 1914 for 1906's, its map built anew each time, and one record read at all three said each of
    its writes keyed by both statements' rows.  So a run of several calls is read again at each, its outcomes too
    (:func:`_outcomes` at that call alone); a run of one call is *written* as it is.
    """
    if len(run.run_at) < 2:
        return [(run, written)]
    found = []
    for call in run.run_at:
        one = run._replace(call=call, calls=(call,))
        lines: dict[str, set[int]] = {}
        for column, supplied in statement.columns.items():
            qualifier, attribute, _kind = _subject_of(attributor, spec_class, statement.table, column)
            outcomes = _outcomes(
                attributor, func=func, run=one, statement=statement, column=column, supplied=supplied,
                spec_class=spec_class, settle=settle, templates=[], why=[],
            )
            if outcomes:
                lines.setdefault(SubjectNode.make_name(qualifier, attribute), set()).update(
                    outcome.decided_at.lineno for outcome in outcomes
                )
        found.append((one, lines))
    return found


_INSERT_INTO = re.compile(r"^\s*INSERT\s+(?:/\*.*?\*/\s*)?INTO\s+([\w.{}$]+)", re.IGNORECASE | re.DOTALL)
#: A statement selecting a sequence's next values -- ``SELECT ...JEDI_DATASET_CONT_FILEID_SEQ.nextval FROM (SELECT
#: level FROM dual CONNECT BY level<=:nIDs)`` -- and the sequence.
_SELECTS_SEQUENCE = re.compile(r"^\s*SELECT\s+(?:/\*.*?\*/\s*)?([\w.{}$]+)\.nextval\b", re.IGNORECASE | re.DOTALL)
_RETURNING = re.compile(r"\bRETURNING\s+(.*?)\s+INTO\b", re.IGNORECASE | re.DOTALL)


@dataclasses.dataclass
class _Insert:
    """What decides an ``INSERT`` KeyFrom's :attr:`KeyFrom.new_row` beside its sources (:func:`_new_row`).

    *value* is how the statement fills the key column: settled in it (``literal``, ``expression``, ``sequence``
    -- a ``nextval`` -- or ``returning``, the column ``RETURNING ... INTO`` hands back), by a bind or an object's
    field read by the carry (``bind`` / ``object``), or not at all (``absent``, and ``none`` for a table with no
    key).  *binds* is each bind value as written: ``(literal | computed | returned | plain, line, the class of its
    root object)`` -- ``returned`` is a cursor variable read back (``varMap[":newPandaID"].getvalue()``).
    """

    table_class: str
    value: str
    text: str = ""
    binds: list = dataclasses.field(default_factory=list)
    #: The line of a ``DELETE`` in the function naming the same table's whole key: the row is written again.
    rewritten: Optional[int] = None
    #: The function's statements returning a key (a sequence's next values are a source of their own, KEY_SEQUENCE).
    returning_lines: frozenset = frozenset()


@dataclasses.dataclass
class _Writing:
    """A function's statements as an ``INSERT``'s mark reads them: which return a key, which delete rows by which
    columns (``{table: [(columns, call)]}``), and which calls update a table (``{(line, table)}``) -- one call
    running an ``UPDATE`` text or an ``INSERT`` one is an upsert.  A run's lines are all of its calls'
    (:attr:`sql.Execution.run_at`)."""

    returning_lines: frozenset
    deletes: dict
    updated: frozenset = frozenset()

    @classmethod
    def of(cls, runs: list[sql.Execution]) -> "_Writing":
        returning: set = set()
        deletes: dict = {}
        updated: set = set()
        for run in runs:
            lines = {call.lineno for call in run.run_at}
            text = run.sql or ""
            updated |= {
                (at, s.table.lower()) for s in sqltext.writes(run.reading) if s.kind == "update" for at in lines
            }
            if _RETURNING.search(text):
                returning |= lines
            if re.search(r"\bDELETE\s+FROM\b", text, re.IGNORECASE):
                columns: dict[str, set[str]] = {}
                for term in sqltext.terms(text).terms:
                    if term.verb == "deleted" and not term.excluding:
                        columns.setdefault(term.table.lower(), set()).add(term.column.lower())
                for table, named in columns.items():
                    deletes.setdefault(table, []).extend((frozenset(named), call) for call in run.run_at)
        return cls(frozenset(returning), deletes, frozenset(updated))

    def rewritten(self, table: str, identity: Iterable[str], run: sql.Execution) -> Optional[int]:
        """The line of a ``DELETE`` of *table* naming its whole key that runs first: above a call of *run* and
        reaching it -- ``lockProcess_JEDI`` deletes its lock and inserts it again.  One that runs after the
        ``INSERT`` deletes other rows (``updateWorkers``' relations the worker no longer has) or a broken one the
        failed ``INSERT`` found (``getTasksToRefine_JEDI``'s ``except``), and the row it makes is still new."""
        named = set(identity)
        if not named:
            return None
        for columns, call in self.deletes.get(table.lower(), ()):
            if named <= columns and any(
                call.lineno < at.lineno and surviving_writes([site_of(call)], site_of(at), as_run=True)
                for at in run.run_at
            ):
                line: int = call.lineno
                return line
        return None

    def upserts(self, run: sql.Execution, table: str) -> bool:
        """Whether a call of *run* also updates *table*: ``addStdOut``'s ``sqlU`` or ``sqlI``."""
        return any((call.lineno, table.lower()) in self.updated for call in run.run_at)


def _returned(text: str) -> set[str]:
    """The columns ``RETURNING ... INTO`` hands back, lower-cased."""
    return {column.strip().lower() for column in m.group(1).split(",")} if (m := _RETURNING.search(text)) else set()


def _converting(value: ast.AST) -> TypeGuard[ast.Call]:
    """Whether *value* makes one value of another without making it new -- ``int(row[0])`` is still the row's
    (:data:`callfacts.CONVERTING`)."""
    return (
        isinstance(value, ast.Call)
        and (function := callfacts.builtin_function_at(value)) is not None
        and function.gives in callfacts.CONVERTING
    )


def _plain(value: ast.AST) -> bool:
    """A copy of one value: a name, an attribute or a subscript of one, or a conversion of such."""
    while _converting(value):
        if len(value.args) != 1:
            return False
        value = value.args[0]
    while isinstance(value, (ast.Attribute, ast.Subscript)):
        value = value.value
    return isinstance(value, ast.Name)


def _root(value: ast.AST) -> Optional[ast.Name]:
    while _converting(value) and value.args:
        value = value.args[0]
    while isinstance(value, (ast.Attribute, ast.Subscript)):
        value = value.value
    return value if isinstance(value, ast.Name) else None


def _bind_value(
    value: ast.AST, line: int, func: ast.AST, owner: Optional[str], attributor: SpecAttributor
) -> tuple[str, int, Optional[str]]:
    if isinstance(value, ast.Constant):
        return ("literal", line, None)
    if any(isinstance(n, ast.Call) and _callee_name(n) == "getvalue" for n in walk(value)):
        return ("returned", line, None)
    if not _plain(value):
        return ("computed", line, None)
    root = _root(value)
    return (
        "plain",
        line,
        attributor.class_of(root, cast("ast.FunctionDef | ast.AsyncFunctionDef", func), owner) if root is not None else None,
    )


def _sequenced_attributes(modules: list[SourceModule]) -> dict[str, frozenset[str]]:
    """``{spec class: the attributes its _seqAttrMap fills from a sequence}`` -- ``JobSpec``'s ``PandaID``, put in
    its ``INSERT`` as the sequence's ``nextval`` where the class is written with ``useSeq=True``."""
    found: dict[str, frozenset[str]] = {}
    for module in modules:
        for node in walk(module.tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for statement in node.body:
                if (
                    isinstance(statement, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "_seqAttrMap" for t in statement.targets)
                    and isinstance(statement.value, ast.Dict)
                ):
                    found[node.name] = frozenset(
                        k.value
                        for k in statement.value.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    )
    return found


def _values_map(node: Optional[ast.AST]) -> Optional[tuple[ast.expr, ast.Call]]:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "valuesMap":
        return node.func.value, node
    return None


def _objects_in(func: ast.AST, name: str, at: ast.AST) -> list[tuple[ast.expr, ast.Call]]:
    """The objects the map *name* is made of where *at* runs: each ``name = obj.valuesMap(...)`` that reaches it, and
    each ``obj.valuesMap(...)`` it is filled from entry by entry where the entries reach it -- ``updateTask_JEDI``'s
    ``for tmpKey, tmpVal in taskSpec.valuesMap(useSeq=False, onlyChanged=True).items(): varMap[tmpKey] = tmpVal``
    beside its criteria's binds (:func:`mapentries.row_copies`, as the objects' records read the map)."""
    made = [
        node
        for node in own_nodes(func)
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
        and _values_map(node.value) is not None
    ]
    found: list[tuple[ast.expr, ast.Call]] = []
    if made:
        live = sql._live_at(func, name, made, at)  # type: ignore[arg-type]
        found += [_values_map(node.value) for node in made if id(node) in live]  # type: ignore[misc]
    for copied, node in mapentries.row_copies(func, name).items():
        one = _values_map(copied)
        if one is not None and id(node) in sql._live_at(func, name, [node], at):  # type: ignore[arg-type]
            found.append(one)
    return found


def _objects_of(run: sql.Execution, func: ast.AST) -> list[tuple[ast.expr, ast.Call]]:
    """The objects a run's bind maps are made of, each with its ``valuesMap`` call -- ``job`` of ``execute(sql,
    job.valuesMap())``, of a map named ``varMap = job.valuesMap(useSeq=True)`` that reaches a call of the run, or of
    the maps appended to the list ``executemany`` takes -- the first a call hands over directly, then those by name.
    Read at every call of the run (:attr:`sql.Execution.run_at`): ``retryJob``'s ``sql1`` holds its ``INSERT`` at the
    ``SELECT``'s call too, round the retry loop, and the object's map reaches only the second; and
    ``registerTaskInOneShot_JEDI`` runs one ``INSERT`` of a dataset from five places, each with its own map."""
    found: list[tuple[ast.expr, ast.Call]] = []
    for call in run.run_at:
        one = _values_map(call.args[1] if len(call.args) > 1 else None)
        if one is not None:
            found.append(one)
    if run.varmap:
        for call in run.run_at:
            found += _objects_in(func, run.varmap, call)
        appends = [
            node
            for node in own_nodes(func)
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "append"
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == run.varmap
            and len(node.value.args) == 1
        ]
        # Only the appends the list a call runs with still holds, as the bind reader takes them: getRandomSeed_JEDI's
        # ``var_maps = []`` before its new seeds' maps renews the list its UPDATE of the old seeds ran with.
        live: set[int] = set()
        for call in run.run_at if appends else ():
            live |= sql._live_at(cast("ast.FunctionDef | ast.AsyncFunctionDef", func), run.varmap, appends, call)
        for node in appends:
            if id(node) not in live:
                continue
            element = node.value.args[0]  # type: ignore[attr-defined]
            one = _values_map(element)
            if one is not None:
                found.append(one)
            elif isinstance(element, ast.Name):
                found += _objects_in(func, element.id, node)
    return list({id(made): (obj, made) for obj, made in found}.values())


def _maps_of(found: list[tuple[ast.expr, ast.Call]]) -> list[ast.Call]:
    """The ``valuesMap`` calls of *found*: every map a call of the run holds -- registerTaskInOneShot_JEDI runs one
    INSERT from five places, each with its own spec --, each read on its own object (:func:`_reaching`)."""
    return [made for _obj, made in found]


def _takes(mades: list[ast.Call]) -> str:
    """:attr:`KeyFrom.takes` of a write run with *mades*' maps, as :func:`_reaching` reads each
    (:func:`_changed_only`); both kinds among them, either.  Empty where there is none."""
    kinds = {TAKES_CHANGED if _changed_only(made) else TAKES_ALL for made in mades}
    if len(kinds) > 1:
        return TAKES_EITHER
    return next(iter(kinds), "")


def _insert_from(
    keyed: dict[tuple[str, int, str, str], KeyFrom],
    key_froms: list[KeyFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    table: str,
    term: str,
    rel_path: str,
    written: dict[str, set[int]],
    insert: _Insert,
    binds: list[sql.Bind],
    obj: str = "",
    obj_class: Optional[str] = None,
    mades: Optional[list[ast.Call]] = None,
) -> KeyFrom:
    owner = f"{rel_path}::{def_name(func)}"
    # Apart from a WHERE term of the same spelling: a run that updates or inserts the row (``addStdOut``'s
    # ``sqlU`` or ``sqlI``) has both, and they are not one record.
    name = (owner, run.call.lineno, table, "\0insert " + term)
    record = keyed.get(name)
    if record is None:
        record = keyed[name] = KeyFrom(
            owner=owner,
            file=rel_path,
            statement=run.call.lineno,
            table=table,
            term=term,
            object=obj,
            deferred=run.deferred,
        )
        record._binds = (func, rel_path, [])
        record._insert = insert
        if obj:
            record._object = (obj, obj_class, mades or [], frozenset())
            record.takes = _takes(mades or [])
        key_froms.append(record)
    else:
        cast(_Insert, record._insert).binds.extend(insert.binds)
    _ran_by(record, func, run)
    for subject, lines in written.items():
        record.writes[subject] = sorted({*record.writes.get(subject, ()), *lines})
    cast(tuple, record._binds)[2].extend(binds)
    if insert.value in ("bind", "object") and not cast(tuple, record._binds)[2]:
        record.unread = KEY_NO_BIND if run.varmap is not None or obj else KEY_NO_MAP
    else:
        record.unread = ""
    return record


def _insert_froms(
    keyed: dict[tuple[str, int, str, str], KeyFrom],
    key_froms: list[KeyFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_class: Optional[str],
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    rel_path: str,
    written: dict[str, set[int]],
    attributor: SpecAttributor,
    writing: _Writing,
    upsert: bool = False,
) -> None:
    """An ``INSERT`` whose text spells its columns: a :class:`KeyFrom` per column of its table's key, dated ones
    left out (:func:`sqltext.table_identity`) -- the value the statement gives it, and what decides whether it
    makes the row (:attr:`KeyFrom.new_row`).  A table with no key gets one, of no term, to say so."""
    table = statement.table
    table_class = attributor.class_for_table(table) or f"table:{table.lower()}"
    identity = sorted(sqltext.table_identity(table))
    returned = _returned(run.sql or "")
    spelled = {column.lower(): (column, supplied) for column, supplied in statement.columns.items()}
    common: dict[str, Any] = {
        "table_class": table_class,
        "rewritten": writing.rewritten(table, identity, run),
        "returning_lines": writing.returning_lines,
    }
    if not identity:
        _insert_from(keyed, key_froms, func, run, table, "", rel_path, written, _Insert(value="none", **common), [])
        return
    for column in identity:
        name, supplied = spelled.get(column, (column, None))
        binds: list[sql.Bind] = []
        if upsert:
            insert, term = _Insert(value="upsert", **common), f"{name}={supplied.text}" if supplied else name
        elif column in returned:
            insert, term = _Insert(value="returning", **common), f"{name} RETURNING"
        elif supplied is None:
            insert, term = _Insert(value="absent", **common), name
        elif supplied.kind == "literal":
            insert, term = _Insert(value="literal", text=supplied.text, **common), f"{name}={supplied.text}"
        elif supplied.kind in ("expression", "column"):
            value = "sequence" if "nextval" in supplied.text.lower() else "expression"
            insert, term = _Insert(value=value, text=supplied.text, **common), f"{name}={supplied.text}"
        else:
            binds = (
                sql.bound_values(func, run.varmap, supplied.text, run.window, at=run)
                if run.varmap
                else sql.inline_binds(run.call, supplied.text)
            )
            insert = _Insert(
                value="bind",
                binds=[_bind_value(b.value, b.site.lineno, func, owner_class, attributor) for b in binds],
                **common,
            )
            term = f"{name}={supplied.text}"
        _insert_from(keyed, key_froms, func, run, table, term, rel_path, written, insert, binds)


#: A path's version, ``@166`` of ``impl@166.taskSpec``.
_VERSION = re.compile(r"@\d+")


class _Reached(NamedTuple):
    """What :func:`_reaching` answers: the lines the records answer, however they assign (``+=``, a tuple's part); of
    them the statements a bind takes its value from (an ``=`` of the attribute); and the holes those on the object
    only perhaps are on it through, by line (:attr:`objects.Reaching.perhaps`)."""

    lines: list[int]
    nodes: list[ast.stmt]
    perhaps: dict[int, list[str]]


def _made_paths(row: ReachNode, made: ast.Call, obj: ast.expr) -> list[str]:
    """The paths *made*'s line takes its object by in *row*: a ``valuesMap()``'s own, else *obj*, the object handed
    to the call, spelled as it is there, versions aside -- one line takes one object by one spelling."""
    if isinstance(made.func, ast.Attribute) and made.func.attr == "valuesMap":
        obj = made.func.value
    spelled = ast.unparse(obj)
    return sorted(
        path
        for path in objects.line_paths(row).get(made.lineno, ())
        if _VERSION.sub("", path) == spelled
    )


def _changed_only(made: ast.Call) -> bool:
    """Whether *made* writes only the attributes changed: ``valuesMap(onlyChanged=True)``, or a call handing the
    object to a write that writes them; a plain ``valuesMap()`` holds every one."""
    if _callee_name(made) != "valuesMap":
        return True
    return any(
        one.arg == "onlyChanged"
        and isinstance(one.value, ast.Constant)
        and one.value.value is True
        for one in made.keywords
    )


def _reaching(
    func: ast.AST, obj: ast.expr, attribute: str, mades: list[ast.Call]
) -> _Reached:
    """The assignments of *attribute* in *func* whose value one of *mades* -- *obj*'s ``valuesMap()`` calls, or a call
    handing it to a write -- takes, read on the build's records (:func:`objects.assigns_reaching`); none outside
    them."""
    held = objects.records()
    owner = held.owner_of(func) if held is not None else None
    row = held.rows.get(owner) if held is not None and owner is not None else None
    if held is None or owner is None or row is None:
        return _Reached([], [], {})
    lines: set[int] = set()
    known: set[int] = set()
    perhaps: dict[int, set[str]] = {}
    for made in mades:
        answer = objects.assigns_reaching(
            held.rows,
            owner,
            made.lineno,
            _made_paths(row, made, obj),
            attribute,
            _changed_only(made),
            held.follows,
        )
        lines.update(answer.lines)
        known.update(line for line in answer.lines if line not in answer.perhaps)
        for line, holes in answer.perhaps.items():
            perhaps.setdefault(line, set()).update(holes)
    nodes = [
        node
        for node in own_nodes(func)
        if isinstance(node, ast.stmt)
        and node.lineno in lines
        and getattr(node, "value", None) is not None
        and any(
            isinstance(target, ast.Attribute) and target.attr == attribute
            for target in targets_of(node)
        )
    ]
    # A line on the object for one made is on it, whatever another made says.
    return _Reached(
        sorted(lines),
        nodes,
        {line: sorted(holes) for line, holes in perhaps.items() if line not in known},
    )


def _fields_at(
    func: ast.AST, obj: ast.expr, attribute: str, mades: list[ast.Call], obj_class: Optional[str]
) -> list[ast.stmt]:
    """The assignments of ``obj.<attribute>`` whose value one of *mades*, the object's ``valuesMap()`` calls or a call
    handing it to a write, takes (:func:`_reaching`), however the object is spelled where it is assigned: one after
    the map is made is not in it (getRandomSeed_JEDI's ``tmpFileSpec.status = "ready"``), nor one from a pass before
    where the name is given a new object on the way (``tmpFileSpec = JediFileSpec()``).  The name taken again from a
    list or a loop may be the same object -- insertFilesForDataset_JEDI fills its specs, keeps them, and inserts them
    from ``for fileID, fileSpec in zip(newFileIDs, fileSpecsForInsert)`` -- and cancels nothing.  *obj_class* is not
    read: the records know the object."""
    return _reaching(func, obj, attribute, mades).nodes


def _unspelled_froms(
    keyed: dict[tuple[str, int, str, str], KeyFrom],
    key_froms: list[KeyFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_class: Optional[str],
    run: sql.Execution,
    found: list[tuple[ast.expr, ast.Call]],
    rel_path: str,
    attributor: SpecAttributor,
    writing: _Writing,
    sequenced: dict[str, frozenset[str]],
) -> None:
    """An ``INSERT`` whose text does not spell its columns: a :class:`KeyFrom` per key column of its table (of the
    object's class's tables where the text names it by a variable).  Run with an object's map --
    ``INSERT INTO jobsArchived4 ({JobSpec.columnNames()}) ...`` with ``job.valuesMap()`` -- a column's value is the
    object's field: a sequence's where ``useSeq=True`` fills it, else what the function assigns to it where the map
    is made, else the field as the object holds it.  A column ``RETURNING`` hands back is new; one no field of the
    object holds, or any of a map built otherwise (``copy_file_records``' ``VALUES (:col, ...)`` from a cursor's
    description), is not read."""
    obj, made = found[0] if found else (None, None)
    mades = _maps_of(found)
    matched = _INSERT_INTO.match(run.sql or "")
    if matched is None:
        return
    named = matched.group(1).split(".")[-1]
    table = "" if "{" in named or "$" in named else named
    obj_class = attributor.class_of(obj, func, owner_class) if obj is not None else None
    if not table and obj_class is None:
        return
    # The table's class as the subjects map it, else the object's: a table a JobSpec's valuesMap is written into
    # holds JobSpec rows.
    table_class = (attributor.class_for_table(table) if table else None) or obj_class or f"table:{table.lower()}"
    identity = sorted(
        sqltext.table_identity(table)
        if table
        else set().union(
            *(sqltext.table_identity(t) for t in attributor.tables_of(obj_class))  # type: ignore[arg-type]
        )
    )
    use_seq = made is not None and any(
        k.arg == "useSeq" and isinstance(k.value, ast.Constant) and k.value.value for k in made.keywords
    )
    attributes = {a.lower(): a for a in attributor.declared_attributes(obj_class)} if obj_class else {}
    spelled_obj = ast.unparse(obj) if obj is not None else ""
    returned = _returned(run.sql or "")
    upsert = bool(table) and writing.upserts(run, table)
    common: dict[str, Any] = {
        "table_class": table_class,
        "rewritten": writing.rewritten(table, identity, run) if table else None,
        "returning_lines": writing.returning_lines,
    }
    shown = table or named

    def put(term: str, insert: _Insert, binds: list[sql.Bind]) -> KeyFrom:
        return _insert_from(
            keyed, key_froms, func, run, shown, term, rel_path, {}, insert, binds, spelled_obj, obj_class, mades
        )

    if not identity:
        put("", _Insert(value="none", **common), [])
        return
    for column in identity:
        attribute = attributes.get(column)
        term = f"{attribute}={spelled_obj}.{attribute}" if attribute else column
        if upsert:
            put(term, _Insert(value="upsert", **common), [])
        elif attribute and use_seq and attribute in sequenced.get(obj_class, ()):  # type: ignore[arg-type]
            put(term, _Insert(value="sequence", **common), [])
        elif column in returned:
            put(f"{attribute or column} RETURNING", _Insert(value="returning", **common), [])
        elif attribute is None or obj is None or made is None:
            put(term, _Insert(value="absent", **common), [])
        else:
            # What the function puts in the field where the map is made: insertNewJob's ``file.row_ID = None`` is
            # replaced by ``fileIDPool[...]`` before its valuesMap(), and insertFilesForDataset_JEDI's fileID is a
            # sequence's, read through the name it was assigned from, not the field.
            reached = _reaching(func, obj, attribute, mades)
            assigned = cast("list[ast.Assign | ast.AugAssign]", reached.nodes)  # each an assignment with its value
            values = [_bind_value(node.value, node.lineno, func, owner_class, attributor) for node in assigned]
            binds = [sql.Bind(node.value, cast(ast.stmt, site_of(node.value))) for node in assigned]
            if not assigned:
                field = ast.copy_location(ast.Attribute(value=obj, attr=attribute, ctx=ast.Load()), obj)
                field.parent = getattr(obj, "parent", None)  # type: ignore[attr-defined]
                values, binds = [("plain", run.call.lineno, obj_class)], [sql.Bind(field, cast(ast.stmt, site_of(run.call)))]
            record = put(term, _Insert(value="object", binds=values, **common), binds)
            through = {hole for holes in reached.perhaps.values() for hole in holes}
            record.through_holes = sorted({*record.through_holes, *through})


def _set_from(
    wrote: dict[tuple[str, int, str, str, str], SetFrom],
    set_froms: list[SetFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    run: sql.Execution,
    table: str,
    column: str,
    value: str,
    text: str,
    new_row: Optional[bool],
    read: Callable[[], list[sql.Bind]],
    only_changed: bool = False,
) -> None:
    owner = f"{rel_path}::{def_name(func)}"
    name = (owner, run.call.lineno, table, column.lower(), text)
    record = wrote.get(name)
    if record is None:
        record = wrote[name] = SetFrom(
            owner=owner,
            statement=run.call.lineno,
            table=table,
            column=f"{table}.{column}".lower(),
            value=value,
            text=text,
            new_row=new_row,
            only_changed=only_changed,
        )
        record._call = run.call
        set_froms.append(record)
    record._reads.append((rel_path, func, read))


def _set_froms(
    wrote: dict[tuple[str, int, str, str, str], SetFrom],
    set_froms: list[SetFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    rel_path: str,
    new_row: Optional[bool],
) -> None:
    """What *run* gives each column *statement*'s text writes (:class:`SetFrom`): a bind's values, and the values of
    each bind an expression holds, read only where a guard's way ends at the column or a read site returns it
    (:func:`heldfrom.guard_froms`)."""
    for column, supplied in statement.columns.items():
        if supplied.kind == SET_BIND:
            keys: tuple[str, ...] = (supplied.text,)
        elif supplied.kind == SET_EXPRESSION:
            keys = sqltext.bind_keys(supplied.text)
        else:
            keys = ()

        def read(keys: tuple[str, ...] = keys) -> list[sql.Bind]:
            return [
                bind
                for key in keys
                for bind in (
                    sql.bound_values(func, run.varmap, key, run.window, at=run)
                    if run.varmap is not None
                    else sql.inline_binds(run.call, key)
                )
            ]

        _set_from(
            wrote, set_froms, func, rel_path, run, statement.table, column, supplied.kind, supplied.text, new_row, read
        )


def _object_set_froms(
    wrote: dict[tuple[str, int, str, str, str], SetFrom],
    set_froms: list[SetFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_class: Optional[str],
    run: sql.Execution,
    found: list[tuple[ast.expr, ast.Call]],
    table: str,
    spelled: Iterable[str],
    rel_path: str,
    attributor: SpecAttributor,
    new_row: bool,
) -> None:
    """What *run* gives each column of an object's class where it writes the object's map (:class:`SetFrom`, value
    ``object``): the field as the function assigns it before the map is made (:func:`_fields_at`), else as the
    object holds it at the write, read only where a guard's way ends at the column or a read site returns it.  A
    column the text spells (*spelled*) is the text's; a table the text names by a variable (*table* empty) is each of
    the class's."""
    obj, _made = found[0]
    obj_class = attributor.class_of(obj, func, owner_class)
    if obj_class is None:
        return
    mades = _maps_of(found)
    # Every map the run is handed holds only the attributes changed on the object: a column is written only where
    # its attribute is one of them.
    changed = all(_changed_only(made) for _obj, made in found)
    shown = ast.unparse(obj)
    texts = {column.lower() for column in spelled}
    tables = [table] if table else sorted(attributor.tables_of(obj_class))
    for attribute in sorted(attributor.declared_attributes(obj_class)):
        if attribute.lower() in texts:
            continue

        def read(attribute: str = attribute) -> list[sql.Bind]:
            assigned = _fields_at(func, obj, attribute, mades, obj_class)
            if assigned:
                return [
                    sql.Bind(node.value, site_of(node.value))  # type: ignore[attr-defined,arg-type]
                    for node in assigned
                ]
            field = ast.copy_location(ast.Attribute(value=obj, attr=attribute, ctx=ast.Load()), obj)
            field.parent = getattr(obj, "parent", None)  # type: ignore[attr-defined]
            return [sql.Bind(field, site_of(run.call))]  # type: ignore[arg-type]

        for one in tables:
            _set_from(
                wrote,
                set_froms,
                func,
                rel_path,
                run,
                one,
                attribute,
                SET_OBJECT,
                f"{shown}.{attribute}",
                new_row,
                read,
                only_changed=changed,
            )


def _write_print(
    printed: dict[tuple[str, int, str], WritePrint],
    write_prints: list[WritePrint],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_class: Optional[str],
    run: sql.Execution,
    statement: Optional[sqltext.SqlWrite],
    table: str,
    rel_path: str,
    attributor: SpecAttributor,
    map_keys: dict[str, str],
    sequenced: dict[str, frozenset[str]],
) -> None:
    """Say where *run*'s values print (:class:`WritePrint`): the prints of its text and map (:func:`_printed_by`), each
    column its text sets to a bind itself, and, where the map is one object's ``valuesMap``, each attribute of its
    class the text does not spell under the key its class's map stores it by (*map_keys*) -- less those a sequence
    fills where the map is ``useSeq=True``.  *run* is one call's (:func:`_each_call`); *statement* is ``None`` for an
    ``INSERT`` whose columns are the object's (``{JobSpec.columnNames()}``)."""
    owner = f"{rel_path}::{def_name(func)}"
    name = (owner, run.call.lineno, table)
    if name in printed:
        return
    found = _printed_by(func, run)
    if not found:
        return
    binds: list[WriteBind] = []
    spelled: set[str] = set()
    for column, supplied in statement.columns.items() if statement is not None else ():
        spelled.add(column.lower())
        if supplied.kind == SET_BIND:
            binds.append(WriteBind(column=_column_subject(attributor, table, column), bind=supplied.text))
    objects = _objects_of(run, func)
    object_map, only_changed = "", False
    if len(objects) == 1:
        obj, made = objects[0]
        object_map, only_changed = ast.unparse(obj), _changed_only(made)
        obj_class = attributor.class_of(obj, func, owner_class)
        prefix = map_keys.get(obj_class) if obj_class is not None else None
        if obj_class is not None and prefix is not None:
            use_seq = any(
                one.arg == "useSeq" and isinstance(one.value, ast.Constant) and one.value.value for one in made.keywords
            )
            for attribute in sorted(attributor.declared_attributes(obj_class)):
                if attribute.lower() in spelled or (use_seq and attribute in sequenced.get(obj_class, ())):
                    continue
                binds.append(WriteBind(column=SubjectNode.make_name(obj_class, attribute), bind=f"{prefix}{attribute}"))
    record = printed[name] = WritePrint(
        owner=owner,
        statement=run.call.lineno,
        table=table,
        printed_by=found,
        binds=binds,
        object_map=object_map,
        only_changed=only_changed,
    )
    write_prints.append(record)


def attach_write_arms(write_prints: list[WritePrint], key_froms: list[KeyFrom]) -> int:
    """Give each :class:`WritePrint` the arms whose writes land at its statement -- :attr:`KeyFrom.writes` of the
    statement's records, all its terms together -- and keep those some arm lands at: a statement no arm of the map
    writes through is no write a reader asks the value of.  Sorted by file and line; returns how many are kept."""
    writes: dict[tuple[str, int, str], dict[str, set[int]]] = {}
    for one in key_froms:
        held = writes.setdefault((one.owner, one.statement, one.table), {})
        for subject, lines in one.writes.items():
            held.setdefault(subject, set()).update(lines)
    kept = []
    for record in write_prints:
        arms = writes.get((record.owner, record.statement, record.table), {})
        record.arms = {subject: sorted(lines) for subject, lines in sorted(arms.items()) if lines}
        if record.arms:
            kept.append(record)
    write_prints[:] = sorted(kept, key=lambda one: (one.owner.partition("::")[0], one.statement, one.table))
    return len(kept)


def _inserted_table(run: sql.Execution) -> str:
    """The table an ``INSERT``'s text names, schema stripped; empty where the text names it by a variable."""
    matched = _INSERT_INTO.match(run.sql or "")
    named = matched.group(1).split(".")[-1] if matched else ""
    return "" if "{" in named or "$" in named else named


def _mark_object(
    keyed: dict[tuple[str, int, str, str], KeyFrom],
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner_class: Optional[str],
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    rel_path: str,
    found: list[tuple[ast.expr, ast.Call]],
    attributor: SpecAttributor,
) -> None:
    """A statement whose bind map is an object's ``valuesMap`` -- an ``UPDATE`` setting what the function changed on
    it (``SET {job.bindUpdateChangesExpression()}``): its terms' KeyFroms persist that object, and a term no bind of
    the map fills is the object's field of the bind's name (``:PandaID``, ``job.PandaID``)."""
    obj, _made = found[0]
    obj_class = attributor.class_of(obj, func, owner_class)
    if obj_class is None:
        return
    spelled_obj = ast.unparse(obj)
    attributes = {a.lower(): a for a in attributor.declared_attributes(obj_class)}
    owner = f"{rel_path}::{def_name(func)}"
    for term, bind, _mapping in _row_terms(func, run, statement):
        record = keyed.get((owner, run.call.lineno, statement.table, term))
        if record is None:
            continue
        record.object = spelled_obj
        record._object = (spelled_obj, obj_class, _maps_of(found), frozenset())
        record.takes = _takes(_maps_of(found))
        attribute = attributes.get(bind.lstrip(":").lower())
        if not cast(tuple, record._binds)[2] and attribute is not None:
            field = ast.copy_location(ast.Attribute(value=obj, attr=attribute, ctx=ast.Load()), obj)
            cast(tuple, record._binds)[2].append(sql.Bind(field, cast(ast.stmt, site_of(run.call))))
            record.unread = ""


def extract(
    modules: list[SourceModule],
    map_id: str,
    derived_from: str,
    attributor: SpecAttributor,
    row_keys: Optional[list[RowKeySource]] = None,
    key_froms: Optional[list[KeyFrom]] = None,
    set_froms: Optional[list[SetFrom]] = None,
    write_prints: Optional[list[WritePrint]] = None,
) -> tuple[
    list[SubjectNode],
    list[JunctionNode],
    list[CoverageStat],
    set[str],
    list[DiagnosticTemplate],
    list[Unexplained],
    list[ReadingStop],
]:
    """Extract junctions for SQL bind writes.

    Returns the tables holding no spec alongside the usual three, so the
    build can say what the map does not cover instead of burying it in a
    coverage ratio, and the diagnostic templates bound into statements -- which
    belong here rather than in a scan of their own because the column a bind
    lands in is the join this slice has already made.

    And the columns it counted and could not account for, each with the reason
    the branch that gave up recorded.  For the same argument as ``uncovered``,
    one step finer: a ratio at 89% says a tenth is missing and not which tenth,
    and this slice held 140 of those for five rounds while every number beside
    it stayed still.  Scanning for them afterwards was tried and is what this
    replaces -- a second reader of the same source disagreed with this one by 77
    columns.

    And, last, where the reading of a statement stopped -- a fragment with no
    text of its own, a ``WHERE`` whose placeholders are an interpolation, a row
    precondition whose bind nothing here fills.  Collected on this walk because
    this walk already visits every execution in the corpus, and a second one
    asking the same question is how the two counts would come to disagree.

    *attributor* is passed in already taught: the table map is learned from the
    whole corpus, so it cannot be built from the module in hand.

    *row_keys*, where given, is filled with where each guarded write's row keys
    came from.  A list to fill rather than an eighth return value: one caller
    asks for it, and the seven above are unpacked in many places.  *key_froms*
    likewise, with each write's row-naming terms (:class:`KeyFrom`), one per
    term of a statement however many texts it runs with; who filled them is
    read after the reach record (:func:`attach_key_sources`).  *set_froms*
    likewise, with what each write gives each column it writes
    (:class:`SetFrom`), with *key_froms* only; the values are read for the
    columns guards' ways end at (:func:`heldfrom.guard_froms`).
    """
    junctions: dict[str, JunctionNode] = {}
    carriers: dict[int, tuple[Branch, list[_Carrier]]] = {}
    keyed: dict[tuple[str, int, str, str], KeyFrom] = {}
    wrote: dict[tuple[str, int, str, str, str], SetFrom] = {}
    sequenced = _sequenced_attributes(modules) if key_froms is not None else {}
    # Where each write's values print: read beside its KeyFroms, so only where those are.
    printed_writes: dict[tuple[str, int, str], WritePrint] = {}
    if key_froms is None:
        write_prints = None
    map_keys = progress.spec_map_keys(modules) if write_prints is not None else {}
    stopped: list[ReadingStop] = []
    coverage: list[CoverageStat] = []
    attributed: set[tuple[str, str, str]] = set()
    uncovered: set[str] = set()
    diagnostics: list[DiagnosticTemplate] = []
    unexplained: list[Unexplained] = []
    settle = values.resolver(sql._CALLS)
    # A guard's binds as the read side settles its own (values.bind_settler): a list's members, what a parameter's
    # callers hand it, all of them or none.
    guard_settle = values.bind_settler(sql._CALLS)
    # The same census the attribute slice makes, for the same reading: which
    # call persists a message into a declared column.  Asked of the attributor
    # rather than recomputed from the source, so the two halves of the map
    # cannot disagree about what a setter is.
    setters = progress.spec_setters(
        modules,
        {cls: attributor.declared_attributes(cls) for cls in attributor.declared_classes()},
    )

    for module in modules:
        attach_parents(module.tree)
        candidates = 0
        explained = 0
        for func, _owner in functions_with_owner(module.tree):
            # A method that runs one statement from two places yields the same
            # run twice.  Counting both would inflate the coverage denominator
            # with duplicates and make the slice look worse than it reads.
            seen: set[tuple[str, str, Optional[str], Optional[tuple[int, int]], str]] = set()
            owner = f"{module.rel_path}::{def_name(func)}"
            skipped: list[sql.Skip] = []
            writing: Optional[_Writing] = None
            for run in sql.executions(func, skipped):
                key = (run.variable, run.sql, run.varmap, run.window, run.deferred)
                if key in seen:
                    continue
                seen.add(key)
                stopped.extend(_run_stops(run, module.rel_path, owner))
                statements = sqltext.writes(run.reading)
                made_of = _objects_of(run, func) if key_froms is not None else []
                inserting = _INSERT_INTO.match(run.sql or "") is not None
                if key_froms is not None and (made_of or inserting):
                    writing = writing or _Writing.of(list(sql.executions(func)))
                if key_froms is not None and writing is not None and inserting and not any(s.kind == "insert" for s in statements):
                    _unspelled_froms(
                        keyed, key_froms, func, _owner, run, made_of, module.rel_path, attributor, writing, sequenced
                    )
                    if set_froms is not None and made_of:
                        _object_set_froms(
                            wrote, set_froms, func, _owner, run, made_of, _inserted_table(run), (),
                            module.rel_path, attributor, True,
                        )
                    if write_prints is not None:
                        _write_print(
                            printed_writes, write_prints, func, _owner, run, None, _inserted_table(run),
                            module.rel_path, attributor, map_keys, sequenced,
                        )
                # A SET item ``{}=:{}`` read for each key of the mapping its loop walks is a column.  Its stop stays:
                # the text names the column through an interpolation, and derive-strategy, reading one file, says so
                # too (statement_stops; plugin._stops_read_again compares the two).
                for statement in [sql.with_keyed_columns(func, run, one) for one in statements]:
                    spec_class = attributor.class_for_table(statement.table)
                    # Settled once per statement, not once per column: every
                    # column of one ``SET`` is bounded by the same ``WHERE``,
                    # and settling inside the column loop would count each
                    # unsettled bind as many times as the statement has
                    # columns.  Each test once: one testing two written columns
                    # (a lock's ``(locked_by IS NULL OR lock_time < :t)``) is
                    # filed under both.
                    terms = sorted(set(statement.preconditions.values()))
                    # The tests naming no row on columns it does not write, settled as the preconditions are; one
                    # whose bind stays keeps it, as a precondition does, with no stop: it is no race to settle.  A key
                    # term whose bind the function fills with values of its own names no row either -- updateJobStatus
                    # 283's sqlIF, ``jobStatus=:jobStatus`` <- 'waiting' --: a filter too, settled; one filled from a
                    # row, a parameter or a call stays a key alone, and so does one on a column of the table's
                    # identity (:func:`sqltext.table_identity`: siteData's ``hours=:hours`` <- 3 picks a row).
                    filters = sorted(
                        {
                            sql.settled_precondition(term, func, run.varmap, run.window, guard_settle, at=run)[0]
                            for term in statement.filters.values()
                        }
                        | {
                            settled
                            for column, bind in statement.keys.items()
                            if bind.startswith(":")
                            and column not in statement.columns
                            and column.lower() not in sqltext.table_identity(statement.table.rpartition(".")[2])
                            for settled, done in [
                                sql.settled_precondition(
                                    f"{column}={bind}", func, run.varmap, run.window, guard_settle, at=run
                                )
                            ]
                            if done
                        }
                    )
                    preconditions = []
                    precondition_binds: list[PreconditionBind] = []
                    for term in terms:
                        settled, done = sql.settled_precondition(
                            term, func, run.varmap, run.window, guard_settle, at=run
                        )
                        preconditions.append(settled)
                        if not done and ":" in term:
                            precondition_binds.extend(_parameter_binds(func, run, settled, module.rel_path))
                            # ``reads`` left empty whatever else the text
                            # holds: this is the write's own guard, and a
                            # subquery beside it is not what failed to settle.
                            stopped.append(
                                ReadingStop(
                                    reason=PRECONDITION_BIND_UNSETTLED,
                                    detail=term,
                                    file=module.rel_path,
                                    owner=f"{module.rel_path}::{def_name(func)}",
                                    line=run.call.lineno,
                                    statement=run.call.lineno,
                                )
                            )
                    # When this run carries each guard, beside every term in
                    # the order ``preconditions`` has them -- see
                    # :func:`_guard_conditions`.
                    carried_when = _guard_conditions(func, run, statement)
                    term_when: dict[str, list[str]] = {}
                    for column, term in sorted(statement.preconditions.items()):
                        if column in carried_when:
                            term_when.setdefault(term, carried_when[column])
                    whens = [term_when.get(term) for term in terms]
                    if row_keys is not None and statement.preconditions:
                        row_keys.append(_row_key_source(func, run, statement, module.rel_path))
                    # A name nobody could read is not a table that holds no
                    # spec.  Listed together they read as one finding, and only
                    # one of the two is a gap in the extraction -- see
                    # ``ReadSide.unreadable``, which counts these instead.
                    if spec_class is None and not _UNREAD_TABLE.fullmatch(statement.table):
                        uncovered.add(statement.table)
                    # Each subject this statement writes, and the lines its values are written on: its branches.
                    written: dict[str, set[int]] = {}
                    for column, supplied in statement.columns.items():
                        candidates += 1
                        qualifier, attribute, kind = _subject_of(
                            attributor, spec_class, statement.table, column
                        )
                        templates: list[tuple[str, ast.stmt]] = []
                        why: list[str] = []
                        outcomes = _outcomes(
                            attributor,
                            func=func,
                            run=run,
                            statement=statement,
                            column=column,
                            supplied=supplied,
                            spec_class=spec_class,
                            settle=settle,
                            templates=templates,
                            why=why,
                        )
                        diagnostics.extend(
                            DiagnosticTemplate(
                                map_id=map_id,
                                derived_from=derived_from,
                                template=template,
                                field=SubjectNode.make_name(qualifier, attribute),
                                form="bind",
                                anchor=Anchor(
                                    package=module.package,
                                    file=module.rel_path,
                                    line_start=node.lineno,
                                    line_end=node.end_lineno,
                                    blob_sha=module.blob_sha,
                                ),
                            )
                            for template, node in templates
                        )
                        if not outcomes:
                            unexplained.append(
                                Unexplained(
                                    reason=why[0] if why else "no reason given",
                                    detail=why[1] if len(why) > 1 else "",
                                    file=module.rel_path,
                                    owner=f"{module.rel_path}::{def_name(func)}",
                                    table=statement.table,
                                    column=column,
                                    # The name ``_record`` would have used, so
                                    # that resolving it against the built
                                    # junctions asks the recogniser's own
                                    # question rather than a second one.
                                    junction=JunctionNode.make_name(
                                        map_id,
                                        SubjectNode.make_name(qualifier, attribute),
                                        f"{module.rel_path}::{def_name(func)}",
                                    ),
                                )
                            )
                            continue
                        explained += 1
                        attributed.add((qualifier, attribute, kind))
                        _record(
                            junctions,
                            map_id=map_id,
                            derived_from=derived_from,
                            module=module,
                            func=func,
                            spec_class=qualifier,
                            attribute=attribute,
                            outcomes=outcomes,
                            # Every predicate the statement makes about a column
                            # it also writes, not only the one for this column:
                            # any of them failing leaves the row untouched, so
                            # they bound this write as much as its own does.
                            row_precondition=preconditions,
                            precondition_binds=precondition_binds,
                            whens=whens,
                            row_precondition_spelled=terms,
                            row_filter=filters,
                            call=run.call,
                            column=column,
                            carriers=carriers,
                            setters=setters,
                            # Called by _record before the loop moves on; the defaults keep this pass's run if it ever is not.
                            beside=lambda node, terms=terms, func=func, run=run: [
                                sql.settled_precondition(
                                    term, func, run.varmap, run.window, guard_settle, beside=node, at=run
                                )[0]
                                for term in terms
                            ],
                        )
                        written.setdefault(SubjectNode.make_name(qualifier, attribute), set()).update(
                            found.decided_at.lineno for found in outcomes
                        )
                    if key_froms is not None:
                        inserts = statement.kind == "insert" and writing is not None
                        # A record per call: each place runs the text with the binds that reach it.
                        for one, lines in _each_call(attributor, func, run, statement, spec_class, settle, written):
                            _key_froms(keyed, key_froms, func, one, statement, module.rel_path, lines)
                            if write_prints is not None:
                                _write_print(
                                    printed_writes, write_prints, func, _owner, one, statement, statement.table,
                                    module.rel_path, attributor, map_keys, sequenced,
                                )
                            if set_froms is not None:
                                # An insert's row is new but where the statement may update it instead.
                                new_row = (
                                    (None if writing is None or writing.upserts(one, statement.table) else True)
                                    if statement.kind == "insert"
                                    else False
                                )
                                _set_froms(wrote, set_froms, func, one, statement, module.rel_path, new_row)
                            if inserts and writing is not None:
                                _insert_froms(
                                    keyed, key_froms, func, _owner, one, statement, module.rel_path, lines,
                                    attributor, writing,
                                    upsert=writing.upserts(one, statement.table),
                                )
                        if not inserts and made_of:
                            _mark_object(keyed, func, _owner, run, statement, module.rel_path, made_of, attributor)
                            if set_froms is not None:
                                _object_set_froms(
                                    wrote, set_froms, func, _owner, run, made_of, statement.table, statement.columns,
                                    module.rel_path, attributor, False,
                                )
                # A DELETE names the rows it removes as a write names its row (sqltext.deleted): its key records,
                # though it writes no column -- no junction, no print of a write.
                if key_froms is not None:
                    for statement in sqltext.deleted(run.reading):
                        spec_class = attributor.class_for_table(statement.table)
                        for one, lines in _each_call(attributor, func, run, statement, spec_class, settle, {}):
                            _key_froms(keyed, key_froms, func, one, statement, module.rel_path, lines)
            # The executions nothing was read out of, last: they have no run
            # to hang on, and saying them is what tells "read in full" from
            # "never read".
            stopped.extend(_skip_stops(skipped, module.rel_path, owner))
        if candidates:
            coverage.append(
                CoverageStat(
                    slice_name=SLICE_NAME,
                    file=module.rel_path,
                    candidates=candidates,
                    explained=explained,
                )
            )

    subjects = [
        SubjectNode(
            map_id=map_id,
            derived_from=derived_from,
            name=SubjectNode.make_name(qualifier, attribute),
            spec_class=qualifier,
            qualifier_kind=kind,
            attribute=attribute,
            criteria=["sql-write"],
        )
        for qualifier, attribute, kind in sorted(attributed)
    ]
    _settle_conditional_guards(carriers.values())
    # ``unexplained`` and ``stopped`` last: they are the two that are about
    # what this pass could *not* do, and a caller ignoring them still builds a
    # map.  Two lists rather than one because they answer different questions
    # -- a column with no outcome, and a statement read only in part.
    return (
        subjects,
        list(junctions.values()),
        coverage,
        uncovered,
        diagnostics,
        unexplained,
        stopped,
    )


def _runs_many(run: sql.Execution) -> bool:
    """Is this execution ``executemany``, or a runner handing its map on to it, whose varmap argument is a sequence?

    Asked of the call the reader already paired with the statement, so the
    answer cannot disagree with the pairing.
    """
    call = getattr(run, "call", None)
    if call is None or not isinstance(getattr(call, "func", None), ast.Attribute):
        return False
    runner = sql.runners().get(call.func.attr)
    return bool(runner is not None and runner.many)


def _deciding_fragment(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    column: str,
    supplied: sqltext.ColumnValue,
    kind: str,
) -> Optional[ast.stmt | ast.Call]:
    """Return the statement fragment that put ``<column>=<value>`` into the SQL.

    For a value written inline there is no bind assignment to anchor at, and
    anchoring at the ``execute`` instead would throw away the reason: the two
    forms of ``getTasksToExecCommand_JEDI``'s update are appended in the two
    arms of one ``if``, so the fragment carries the condition and the statement
    does not.

    **The match is made on the assembled variant and mapped back.**  Reading a
    fragment at a time is what ``assigns_in`` did, and it answers only for
    ``SET col=value``, where the pair is adjacent.  An ``INSERT`` names its
    columns in one parenthesised run and its values in another, so the pair
    straddles whatever line breaks the author chose -- sixty-eight columns went
    unanchored for nothing but that, and the same reading lost three ``UPDATE``
    values written as multi-line ``CASE`` expressions.  Two statements spelling
    one thing two ways must not get two answers.

    Grouping fragments by the guard they share does not work either.  Given a
    head, a second fragment, and a third appended under an ``if``, a reader can
    meet the statement with the third or without it; the group holding the
    third alone is neither, and nothing ever runs it.  :func:`sql.variant_spans`
    enumerates the statements that exist and says which fragment contributed
    which stretch, so the guard falls out of the mapping rather than being the
    thing split on.

    **A statement with no local name is anchored at its call.**  The daemons
    write the text into ``querySQLS`` directly, so there are no fragments and
    the call is where the text is -- the opposite of the case above rather than
    an exception to it.
    """
    if not run.variable:
        return run.call
    for statement, spans in sql.variant_spans(func, run.variable, at=run.call, text=run.head or None, read=True):
        at = sqltext.supplied_at(statement, kind, column, supplied)
        if at is not None:
            return sql.fragment_holding(spans, at)
    return None


class _Outcome(NamedTuple):
    """One value a column's write settles to -- see :func:`_outcomes`."""

    outcome: str
    tier: int
    node: ast.stmt | ast.Call
    extra: list[str]
    decided_at: ast.stmt | ast.Call
    #: Every text a run-time value can be -- see ``Branch.value_frames``.
    frames: tuple[str, ...] = ()
    #: The lengths the code cuts the value to -- see ``Branch.value_cuts``.
    cuts: tuple[int, ...] = ()
    #: A run-time value as a base plus an offset -- see ``Branch.amount``.
    amount: Optional[ConditionValue] = None
    #: A parameter as the call hands it -- see ``Branch.handed``.
    handed: Optional[HandedParameter] = None


def _outcomes(
    attributor: SpecAttributor,
    *,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    statement: sqltext.SqlWrite,
    column: str,
    supplied: sqltext.ColumnValue,
    spec_class: Optional[str],
    settle,
    templates: list[tuple[str, ast.stmt]],
    why: list[str],
) -> list[_Outcome]:
    """Return ``(outcome, tier, node, extra conditions, decided at, frames)`` for a column.

    The node is where the value was decided, which differs by form: a bind is
    decided at the Python assignment filling it, and a literal or a copied
    column at the fragment that put it in the statement.

    The extra conditions are for the one form where the deciding node is not the
    whole story.  A bind filled from a local is decided twice over -- the guards
    that reached ``varMap[":status"] = newTaskStatus`` say the write happened,
    and the guards on the assignment that gave the local its value say which
    value.  Both are needed, and neither is derivable from the other's node.
    And a bind of the key the run holds can be filled again before the run:
    each later one that can replace it adds its entry
    (:func:`sql.bind_replacements`).

    *why* is appended to, and only when the return is empty: the reason a
    column produced no outcome is decided at the branch that gave up, and
    nowhere else can tell the four bind cases apart.  An out-parameter for the
    same reason *templates* is one -- it is not an outcome.

    Diagnostic templates are appended to *templates* rather than returned: they
    are not outcomes, and the caller files them against the column rather than
    the subject.  Collected here because *which column the text lands in* is the
    join this slice has already made -- on its own the bind is called
    ``:errDiag`` and could belong to any statement in the method.
    """
    if supplied.kind == "bind":
        # A map written into the call names no varmap: its entries are the binds (``sendCommandTaskPanda``'s
        # ``execute(sql, {":comm_cmd": comStr, ...})``), as every other reader of a run's binds reads them.
        inline = sql.inline_binds(run.call, supplied.text) if run.varmap is None else []
        if run.varmap is None and not inline:
            why.append(NO_VARMAP)
            return []
        scan = sql.scan_binds(func, run.varmap, supplied.text, run.window, at=run) if run.varmap is not None else None
        # A later bind of the key the run still holds replaces this one where it runs; a map written into the call
        # is made where it runs.
        replaced = sql.bind_replacements(func, run, supplied.text, scan.binds) if scan is not None else {}
        found: list[_Outcome] = []
        for bind in scan.binds if scan is not None else inline:
            value, site = bind.value, bind.site
            later = entries(replaced.get(id(site), ()), arm_condition(site))
            settled = settle(value, func)
            if settled:
                found.extend(_Outcome(outcome, 1, site, list(later), site) for outcome in settled)
                continue
            template = values.diagnostic_template(value)
            if template:
                templates.append((template, site))
            if isinstance(value, ast.Name):
                # Reaching definitions, the same reading the attribute slice
                # makes of a local: 19% of the corpus's writes fill the bind
                # from a variable a guarded chain assigned above it.  Each one
                # that reaches is a value, whether it settles or not.
                reached = reaching_values(func, value.id, settle, at=site)
                if reached:
                    dominating = arm_condition(site)
                    for one in reached:
                        extra = binding_tests(one.conditions, dominating, one.site, site) + [
                            entry for entry in later if entry not in one.conditions
                        ]
                        # Where the value was chosen, which is not where it
                        # was bound: ``newTaskStatus = "exhausted"`` sits in
                        # the block that also records why, and the bind is
                        # further down, after the chain has closed.  A
                        # parameter's was chosen by the call.  The one binding
                        # reaching, choosing no value, chose nothing: every way
                        # to the bind passes it, and the value is decided where
                        # it is put -- ``throttleTasks_JEDI`` builds the reason
                        # it logs after ``releaseTime = throttledTime + ...``.
                        alone = len(reached) == 1 and not one.values
                        chosen = (
                            (_statement_at(func, one.line) if one.line is not None and not alone else None) or site
                        )
                        if one.values:
                            found.extend(_Outcome(outcome, 1, site, list(extra), chosen) for outcome in one.values)
                        else:
                            # Decided at run time from what the binding holds:
                            # ``newTaskStatus = taskOldStatus`` is
                            # ``runtime(taskOldStatus)``; a parameter, a slot
                            # or a ``+=`` holds the name.
                            held = one.expression if one.expression is not None else value
                            reading = values.value_reading(held, func)
                            found.append(
                                _Outcome(
                                    f"runtime({ast.unparse(held)})",
                                    2,
                                    site,
                                    extra,
                                    chosen,
                                    tuple(reading.frames),
                                    tuple(reading.cuts),
                                    *values.written(held, func),
                                )
                            )
                    continue
            # The writer is known, the value is not until run time.
            # Recorded rather than dropped: localize and prune read
            # observed values, so they work from the writer alone.
            reading = values.value_reading(value, func)
            found.append(
                _Outcome(
                    f"runtime({ast.unparse(value)})",
                    2,
                    site,
                    list(later),
                    site,
                    tuple(reading.frames),
                    tuple(reading.cuts),
                    *values.written(value, func),
                )
            )
        if not found and scan is None:
            why.append(NOTHING_BINDS_IT)
        elif not found and scan is not None:
            # Which of the several reasons, from the walk that failed rather
            # than from a second walk asking why -- see ``sql.BindScan``.
            if _runs_many(run):
                # ``executemany(sql, varMaps)`` is handed a *sequence* of maps,
                # and none the scan reads its maps from was appended to it --
                # one a helper cuts (``for shard in create_shards(maps, 100)``),
                # one ``list(map(lambda ...))`` builds.  Read off the call form
                # rather than off the list, which is what makes it exact.
                why.append(VARMAP_IS_A_LIST)
            elif not scan.varmap_assigned:
                why.append(VARMAP_FROM_OUTSIDE)
            elif scan.outside_window:
                why.append(BOUND_OUTSIDE_WINDOW)
            elif scan.computed_keys and supplied.text not in scan.constant_keys:
                why.append(PLACEHOLDER_COMPUTED)
            else:
                why.append(NOTHING_BINDS_IT)
            why.append(
                f"varmap={run.varmap} window={run.window} "
                f"keys={len(scan.constant_keys)} computed={scan.computed_keys}"
            )
        return found

    if supplied.kind == "expression" and (keyed := sql.keyed_fragments(func, run, statement).get(column)):
        # A column named by a mapping's key and changed by an amount: decided
        # at each fragment putting its item in, under that fragment's tests.
        return [_Outcome(f"runtime({said})", 2, node, [], node) for node, said in keyed]
    node = _deciding_fragment(func, run, column, supplied, statement.kind)
    if node is None:
        why.append(NO_DECIDING_FRAGMENT)
        return []
    if supplied.kind == "literal":
        return [_Outcome(supplied.text, 1, node, [], node)]
    if supplied.kind == "expression":
        # ``stateChangeTime=CURRENT_DATE``, ``nFiles=nFiles+:iFiles``: the
        # database decides, from the clock or from the row's own prior
        # contents.  Tier 2 for the reason a bind filled at run time is --
        # the writer is known and that is what localize and prune read -- and
        # dropping it instead was not neutral.  Promotion weighs a subject's
        # literal writes against all of them, so a column the source only ever
        # increments looked, from its one ``= 0``, like a field with a closed
        # vocabulary of one.
        return [_Outcome(f"runtime({supplied.text})", 2, node, [], node, amount=_written_clock(supplied.text))]

    # A copied column.  The source is named as a subject rather than as a bare
    # column so the edge joins: ``passthrough(JediTaskSpec.oldStatus)`` points
    # at a node the backward walk can continue from, ``passthrough(oldStatus)``
    # at a string.
    source, attribute, _kind = _subject_of(
        attributor, spec_class, statement.table, supplied.text
    )
    outcome = f"passthrough({SubjectNode.make_name(source, attribute)})"
    return [_Outcome(outcome, 2, node, [], node)]


def _written_clock(text: str) -> Optional[ConditionValue]:
    """A statement's own value of a column -- ``modificationTime=CURRENT_DATE-1`` -- as the database's clock plus an
    amount (:attr:`Branch.amount`, kind ``clock``); a bind amount, ``SYSDATE-:days``, is said, its value being the
    run's.  ``None`` where the value is no clock."""
    side = sqltext.clock_of(text)
    if side is None:
        return None
    held = ConditionValue(
        kind="clock",
        text=text,
        base=side.clock,
        offset_seconds=side.offset_seconds,
        scale_seconds=side.scale_seconds,
    )
    if side.binds:
        return held.model_copy(update={"said": f"{side.binds[0]} is filled where the statement runs"})
    return held


def _statement_at(
    func: ast.FunctionDef | ast.AsyncFunctionDef, line: int
) -> Optional[ast.stmt]:
    """The statement of *func* that starts on *line*.

    ``reaching_values`` answers with a line rather than a node, and the block
    around that line is what says why the value was chosen.  Looked up rather
    than threaded through because the resolver is shared with the attribute
    slice, which has the node in hand and needs no line at all.
    """
    for node in walk(func):
        if isinstance(node, ast.stmt) and node.lineno == line:
            return node
    return None


def _parameter_binds(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, term: str, rel_path: str
) -> list[PreconditionBind]:
    """For each bind *term* keeps, the parameter of *func* filling it (:class:`PreconditionBind`): every value *run*
    binds the key with is that one parameter, never bound again in *func* on the way to the statement --
    ``varMap[":currentStatus"] = current_status`` in ``throttleTask_JEDI``.  A key filled otherwise has none."""
    parameters = {one.arg for one in [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]}
    statement = next((one for one in pathcond.ancestors(run.call) if isinstance(one, ast.stmt)), None)
    found: list[PreconditionBind] = []
    for key in sqltext.bind_keys(term):
        values = (
            sql.bound_values(func, run.varmap, key, run.window, at=run)
            if run.varmap is not None
            else sql.inline_binds(run.call, key)
        )
        names = {bind.value.id for bind in values if isinstance(bind.value, ast.Name)}
        if not values or len(names) != 1 or not all(isinstance(bind.value, ast.Name) for bind in values):
            continue
        (name,) = names
        if name not in parameters or statement is None:
            continue
        if any(not one.nested and pathcond.leads_to(one.site, statement) for one in pathcond.bindings(func, name)):
            continue
        found.append(PreconditionBind(term=term, bind=key, owner=f"{rel_path}::{def_name(func)}", parameter=name))
    return found


def _binds_kept(binds: list[PreconditionBind], terms: list[str]) -> list[PreconditionBind]:
    """*binds* of the terms in *terms*, each once, in order."""
    kept: dict[tuple[str, str, str, str], PreconditionBind] = {}
    for one in binds:
        if one.term in terms:
            kept.setdefault((one.term, one.bind, one.owner, one.parameter), one)
    return sorted(kept.values(), key=lambda one: (one.term, one.bind, one.owner, one.parameter))


def _record(
    junctions: dict[str, JunctionNode],
    *,
    map_id: str,
    derived_from: str,
    module: SourceModule,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    spec_class: str,
    attribute: str,
    outcomes: list[_Outcome],
    row_precondition: list[str],
    setters: dict[str, progress._Setter],
    beside=None,
    precondition_binds: Optional[list[PreconditionBind]] = None,
    whens: Optional[list[Optional[list[str]]]] = None,
    row_precondition_spelled: Optional[list[str]] = None,
    row_filter: Optional[list[str]] = None,
    call: Optional[ast.AST] = None,
    column: str = "",
    carriers: Optional[dict[int, tuple[Branch, list[_Carrier]]]] = None,
) -> None:
    """Add one branch per decided value to this write site's junction.

    *beside*, where given, settles the row precondition for one branch from
    the binds that can run with the statement deciding its value -- see
    :func:`sql.settled_precondition`.  *row_filter* is the statement's tests
    naming no row on columns it does not write (:attr:`Branch.row_filter`),
    settled once for the statement.

    A branch another statement already made keeps only the terms this one
    gives it too: the write lands under every statement that writes the value,
    so a guard one of them leaves out is not one the value needs.  Kept from
    the first statement, the answer followed the order statements were read
    in -- ``ppEventServiceJob`` writes ``ready`` by an ``UPDATE`` guarded on
    the event's status and by two ``INSERT ... SELECT`` that guard nothing,
    and said the guard for all three.

    *whens*, beside the terms in the order *beside* gives them, says when this
    statement carries each (``None`` where that cannot be said).  What each
    statement writing a branch's value into *column* carries, run by *call*,
    goes into *carriers*, for :func:`_settle_conditional_guards` to say which
    guards some of the statements the call runs carry and when.
    """
    subject = SubjectNode.make_name(spec_class, attribute)
    owner = f"{module.rel_path}::{def_name(func)}"
    name = JunctionNode.make_name(map_id, subject, owner)

    junction = junctions.get(name)
    if junction is None:
        junction = JunctionNode(
            map_id=map_id,
            derived_from=derived_from,
            name=name,
            subject=subject,
            owner=owner,
            # The table settled the class, and a table holds one kind of row.
            attribution="certain",
            anchor=Anchor(
                package=module.package,
                file=module.rel_path,
                # Over all the outcomes, not the first and last the scan
                # happened to visit: ``outcomes`` is in discovery order, so an
                # arm above the first one gave seventeen junctions a span that
                # ends before it starts.  Nothing complained, because no
                # production reader looks at ``line_end`` (see ``Anchor``).
                line_start=min(found.node.lineno for found in outcomes),
                line_end=max(
                    found.node.end_lineno or found.node.lineno for found in outcomes
                ),
                blob_sha=module.blob_sha,
            ),
        )
        junctions[name] = junction
    else:
        # And over every statement's: one text of a statement writes only the
        # outcomes its own branch binds (``sql.bound_values``), so the first
        # statement read is not every arm.
        anchor = cast(Anchor, junction.anchor)  # a junction is made with its anchor
        anchor.line_start = min(anchor.line_start, *(found.node.lineno for found in outcomes))
        anchor.line_end = max(
            anchor.line_end or anchor.line_start,
            *(found.node.end_lineno or found.node.lineno for found in outcomes),
        )

    known = {(branch.outcome, tuple(branch.path_condition)): branch for branch in junction.branches}
    for outcome, tier, node, extra, decided_at, frames, cuts, amount, handed in outcomes:
        tests = path_condition(node)
        # The early exits above the write, as arm_condition adds them, less what the value's own tests say.
        condition = tests + [one for one in exits_above(node) if one not in tests and one not in extra] + extra
        guards = beside(decided_at) if beside is not None else row_precondition
        # The tests the branch's own condition already makes are not what tells
        # one statement from another.
        spelled = sorted(row_precondition_spelled or [])
        conditional = [
            (ConditionalGuard(term=term, when=[test for test in when if test not in condition]), raw)
            for term, when, raw in zip(guards, whens or [], spelled, strict=False)
            if when is not None
        ]
        carrier = _Carrier(func=func, call=call, column=column, conditional=conditional)
        held = known.get((outcome, tuple(condition)))
        if held is not None:
            held.value_frames = pooled_frames(held.value_frames, list(frames))
            held.value_cuts = pooled_cuts(held.value_cuts, list(cuts))
            if held.amount != amount:
                # Two writes of one text that read as different amounts -- or one as none -- are one amount to neither.
                held.amount = None
            if held.handed != handed:
                held.handed = None  # and two parameters, or one and another value, are neither's
            held.row_precondition = [term for term in held.row_precondition if term in guards]
            held.row_precondition_binds = _binds_kept(
                [*held.row_precondition_binds, *(precondition_binds or [])], held.row_precondition
            )
            held.row_filter = [term for term in held.row_filter if term in (row_filter or [])]
            if decided_at.lineno != held.line and decided_at.lineno not in held.other_lines:
                held.other_lines = sorted([*held.other_lines, decided_at.lineno])
            if carriers is not None:
                carriers[id(held)][1].append(carrier)
            continue
        # Read at the deciding statement rather than at the bind.  The two are
        # the same for a literal and far apart for a local: ``retryTask_JEDI``
        # picks the status and writes the reason in one block and binds it
        # after the whole chain has closed, so the bind's block says nothing
        # about which of five refusals this is.
        tags, messages = progress.recorded_signature(decided_at, func, setters)
        branch = Branch(
            outcome=outcome,
            path_condition=condition,
            row_precondition=guards,
            row_precondition_binds=_binds_kept(precondition_binds or [], guards),
            row_filter=list(row_filter or []),
            order=len(junction.branches),
            tier=tier,
            tags=tags,
            messages=messages,
            line=decided_at.lineno,
            value_frames=list(frames),
            value_cuts=list(cuts),
            amount=amount,
            handed=handed,
        )
        known[(outcome, tuple(condition))] = branch
        junction.branches.append(branch)
        if carriers is not None:
            carriers[id(branch)] = (branch, [carrier])


class _Carrier(NamedTuple):
    """One statement writing a branch's value into *column*, run by *call* in *func*, and when it carries each
    guard: the guard as the branch says it, beside the term as the statement spells it."""

    func: ast.FunctionDef | ast.AsyncFunctionDef
    call: Optional[ast.AST]
    column: str
    conditional: list[tuple[ConditionalGuard, str]]


class _Written(NamedTuple):
    """One statement a call runs, as :func:`_settle_conditional_guards` asks of it: the columns it writes, its
    row preconditions as spelled, and the tests it is known to have passed."""

    columns: frozenset[str]
    guards: frozenset[str]
    passed: frozenset[str]


def _every_written(
    func: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call, held: dict[int, Optional[list[_Written]]]
) -> Optional[list[_Written]]:
    """Every statement *call* runs (:func:`sql.every_rendering`), ``None`` past the cap, held in *held* by call.

    The tests passed are the execute's and those on every piece's way here: only what the pieces show -- a piece
    left out passed no test this can see.
    """
    if id(call) not in held:
        drawn = sql.every_rendering(func, call.lineno)
        found: Optional[list[_Written]] = None
        if drawn is not None:
            found = []
            for one in drawn:
                tests = set(path_condition(call))
                for _start, _end, way in one.pieces:
                    tests.update(_tests_on_way(func, way) or ())
                found.extend(
                    _Written(
                        columns=frozenset(name.lower() for name in statement.columns),
                        guards=frozenset(statement.preconditions.values()),
                        passed=frozenset(tests),
                    )
                    for statement in sqltext.writes(sql.reading_text(one.text, one.holes))
                )
        held[id(call)] = found
    return held[id(call)]


def _guard_conditions(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, statement: sqltext.SqlWrite
) -> dict[str, list[str]]:
    """When *run* carries each of *statement*'s row preconditions, by column.

    A term is a guard where the statement holds it and writes its column, so
    the tests are those over the pieces holding the term's text and the value
    the column is set to, and over the execute: ``updateJobStatus`` appends
    ``AND NOT jobStatus=:ngStatus`` under ``if jobStatus == "transferring"``;
    ``killJob``'s guard is in a text written once, run by the one execute that
    is not a force kill.  The pieces say where each stretch was written
    (:attr:`sql.Execution.pieces`).  A column is left out where a stretch has no
    piece, or a piece was written under a test of another function, whose
    names say nothing here.
    """
    if not run.pieces:
        return {}
    found: dict[str, list[str]] = {}
    for column, spans in statement.precondition_spans.items():
        supplied = statement.columns.get(column)
        end = sqltext.supplied_at(run.reading, statement.kind, column, supplied) if supplied is not None else None
        if end is None:
            continue
        tests = list(path_condition(run.call))
        for start, stop in [*spans, (end - 1, end)]:
            ways = [way for begin, finish, way in run.pieces if begin < stop and start < finish]
            said = [_tests_on_way(func, way) for way in ways]
            if not ways or any(one is None for one in said):
                break
            for one in said:
                tests.extend(cast("list[str]", one))
        else:
            found[column] = list(dict.fromkeys(tests))
    return found


def _tests_on_way(func: ast.FunctionDef | ast.AsyncFunctionDef, way: tuple) -> Optional[list[str]]:
    """The tests *way* passes in *func* -- where the stretch was written and each name it was put into on its way.

    ``None`` where a statement of another function on the way sits under a test.
    """
    tests: list[str] = []
    for node in way:
        if not isinstance(node, ast.stmt):
            continue
        if enclosing_function(node) is not func:
            if path_condition(node):
                return None
            continue
        tests.extend(path_condition(node))
    return tests


def _settle_conditional_guards(carried: Iterable[tuple[Branch, list[_Carrier]]]) -> None:
    """Say on each branch the guards only some statements writing its value carry, where it can be said when.

    A guard holds "when C" only if no statement writing the value without it
    passes C, asked of every statement each call runs, not of the covering
    set: ``getEventRanges`` narrows its jumbo subquery for one limit and not
    for the other, and the covering set held only one of the two.  A statement
    known to have passed a test contradicting C does not pass C.  One run by
    the same execute does not either, unless the tests its pieces show passed
    include all of C: C is where the guard's text was written and passed on
    its way, so without the guard C did not hold -- except where the guard's
    text is there and something appended inside it made another term of it.
    One run by another execute, with nothing contradicting C, can run under
    C: ``ppEventServiceJob`` writes ``ready`` by a guarded ``UPDATE`` and by
    two ``INSERT ... SELECT`` that guard nothing, one after the other.  Past
    the cap the same execute cannot be asked, and nothing is said.  A guard
    every statement gives is in ``row_precondition`` already, and one with no
    test would read as always.
    """
    held: dict[int, Optional[list[_Written]]] = {}
    for branch, carriers in carried:
        said: list[ConditionalGuard] = []
        calls = {(id(carrier.call), carrier.column.lower()): carrier for carrier in carriers if carrier.call is not None}
        for carrier in carriers:
            for guard, spelled in carrier.conditional:
                if not guard.when or guard.term in branch.row_precondition or guard in said:
                    continue
                if all(
                    _none_without(guard, spelled, other, other.call is carrier.call, held)
                    for other in calls.values()
                ):
                    said.append(guard)
        branch.row_precondition_when = sorted(said, key=lambda guard: (guard.term, guard.when))


def _none_without(
    guard: ConditionalGuard, spelled: str, other: _Carrier, same: bool, held: dict[int, Optional[list[_Written]]]
) -> bool:
    """Whether no statement *other*'s call runs writes the value without *guard* (spelled *spelled*) and can pass
    its tests -- see :func:`_settle_conditional_guards`."""
    call = cast(ast.Call, other.call)  # a carrier whose guards are settled has its call
    written = _every_written(other.func, call, held)
    if written is None:
        return not same and pathcond.exclusive(guard.when, path_condition(call))
    for one in written:
        if other.column.lower() not in one.columns or spelled in one.guards:
            continue
        if pathcond.exclusive(guard.when, sorted(one.passed)):
            continue
        if same and not set(guard.when) <= one.passed:
            continue
        return False
    return True


class EntityUse(NamedTuple):
    """Where one kind of row is read, made, moved and removed."""

    tables: set[str]
    read_by: set[str]
    created_by: set[str]
    updated_by: set[str]
    deleted_by: set[str]


class ValueUse(NamedTuple):
    """Who asks for a value, and who acts on rows that already hold it.

    One ``WHERE`` clause, two questions, and they part company here.  *Does
    anything move a row out of this state?* is answered by ``UPDATE ... SET
    status=:new WHERE status=:old`` as squarely as by a query, so both verbs
    count towards it.  *Who has to pick this row up, so who to ask why they did
    not?* is not: an update is the picking up, not a chance to have missed it.

    Pooling them said an update was a query for a fifth of the corpus -- 99 of
    524 ``(function, subject, value)`` claims came from nothing but a write's
    predicate.  The cost was not only wording: one hop out of a junction opens
    a descent on whatever the called helper selects, so a writer counted as a
    reader sent the walk forward while it said it was stepping down.
    """

    selected_by: set[str]
    updated_by: set[str]


class ReadSide(NamedTuple):
    """What the predicates and the row sources of the corpus's statements say.

    Two questions about the same statements, answered in one walk because the
    walk is the cost: which *column values* something asks for, and whose
    *rows* it asks for at all.  Keeping them apart as two passes would also
    have written the table-to-class join twice.
    """

    #: ``{subject: {value: ValueUse}}`` -- the values a predicate names, with
    #: the verb that brought the table in kept beside each function.
    values: dict[str, dict[str, ValueUse]]
    #: ``{spec class: EntityUse}``
    entities: dict[str, EntityUse]
    #: ``{owner: sets of kinds of row one of its queries reads together}``.
    #: The sound form of a join between two entities: co-residence in a
    #: function is not a relation -- 112 functions read more than one kind
    #: of row somewhere, and 51 read two in one statement -- but a single
    #: ``FROM`` list is the corpus stating the relation itself.
    joins: dict[str, set[frozenset[str]]]
    #: ``{owner: statements whose table reference is still a placeholder}``.
    #: Counted rather than left out: a statement whose table nobody could read
    #: is one whose rows belong to nothing, and an unreadable name looks
    #: exactly like a table that holds no spec once both end up in one list.
    unreadable: dict[str, int]
    #: ``{(owner, line): ReadStatement}`` -- the same records as ``values``,
    #: kept per statement instead of per function.  The walk already tells the
    #: statements apart, because ``(sql, window)`` is what it deduplicates on;
    #: until now ``record`` was handed the owner and the position was dropped,
    #: which made three queries in ``copyArchive.main`` one answer.
    statements: dict[tuple[str, int], "ReadStatement"]
    #: What the build watches now that every caller is read: the function with
    #: the most routes into it, ``(owner, routes)``, and the seconds spent
    #: settling bind values from their callers.  For the build's report.
    watch: dict[str, object] = {}


class ReadStatement(NamedTuple):
    """One run of one statement, and every value its predicates ask rows by.

    Per run, not per text: the forwarded form pairs one statement with several
    varmaps, and ``window`` is what tells those runs apart -- so two runs of the
    same text in one function are two of these, which is the distinction the
    whole record exists to keep.
    """

    owner: str
    package: str
    file: str
    blob_sha: str
    line: int
    #: The lines this run's binds are filled within.  Read from the code for
    #: both call forms -- see :func:`~bamboo.codemap.panda.sql.binding_window`
    #: -- and ``None`` only where the call names no varmap to read.
    window: Optional[tuple[int, int]]
    #: ``{(subject, value)}`` the predicates name, for the read verb only.
    selects: set[tuple[str, str]]
    #: ``{(subject, value)}`` the statement asks rows *not* to hold --
    #: ``<>``, ``!=``, ``NOT IN``.
    excludes: set[tuple[str, str]]
    #: ``{(subject, value)}`` a subquery of the statement checks rows by --
    #: ``EXISTS (SELECT 1 ... WHERE jobStatus=:st_merging)``.
    consults: set[tuple[str, str]]
    #: Subjects the statement asks rows by with a value chosen at run time --
    #: ``jediTaskID=:jediTaskID``, or a bind nothing here settles.
    keys: set[str]
    #: ``ORDER BY`` clauses, one per way the statement is built.
    order_by: set[str]
    #: How many rows come back at most: ``<= 10``, ``<= :njobs``.
    limits: set[str]
    tables: set[str]
    #: What the ``WHERE`` asks of a row beside those values, rendered, with
    #: ``@<line>`` on the binds a walk can be seeded at.
    conditions: list[str]
    #: ``[first, last]`` -- the stretch of the function this statement owns.
    #: Filled once the function's other runs are known, so it arrives by
    #: ``_replace`` rather than at construction.
    region: Optional[tuple[int, int]] = None
    #: ``(first, last)`` -- the stretch after an ``if`` where this run's rows land too (:func:`sql.tails`); with
    #: ``region``.
    tail: Optional[tuple[int, int]] = None
    #: ``"continue@390"`` / ``"no-rows:return@263"`` -- where a row this
    #: statement asked for stops being followed.  Read inside ``region``, so
    #: it arrives by ``_replace`` too.  A tuple, because a NamedTuple's
    #: default is shared by every instance that does not override it.
    exits: tuple[str, ...] = ()
    #: ``(first, last)`` -- the stretch where this run's rows are worked
    #: through, which is the loop over them and can outlive ``region``.
    #: ``None`` where nothing loops over them.
    rows_handled: Optional[tuple[int, int]] = None
    #: ``"jobStatus IN ({}) -- the WHERE names its bind variables through an
    #: interpolation"``.  What this run was read only in part on, from
    #: :attr:`sql.Execution.unresolved`, so that a consumer offered the
    #: statement is offered the expression to open next rather than a
    #: ``conditions`` list that is silently short.
    unresolved: tuple[str, ...] = ()
    #: What the statement reads on each route of calls -- see ``place_routes``.
    call_readings: tuple[CallReading, ...] = ()
    #: Whether the routes are every way the statement is run from the corpus,
    #: and where the list may stop short -- :attr:`ReadSiteNode.callers_complete`.
    callers_complete: bool = False
    callers_stop: tuple[str, ...] = ()
    #: ``{(subject, value)}`` no row this statement returns holds, however it
    #: is built -- the part of ``excludes`` that holds of every row.  Known
    #: once every run of the statement is, so it arrives by ``_replace``.
    refuses: frozenset[tuple[str, str]] = frozenset()
    #: ``{(subject, value)}`` such that every row this statement returns holds
    #: one of the subject's values here, however it is built -- the part of
    #: ``selects`` that holds of every row.  Arrives by ``_replace`` as
    #: ``refuses`` does.
    restricts: frozenset[tuple[str, str]] = frozenset()
    #: Every term the fields hold on some builds only -- see
    #: :attr:`ReadSiteNode.added_under`.  Known once every run is, so it
    #: arrives by ``_replace`` too.
    added_under: tuple[AddedTerm, ...] = ()
    #: Each ``conditions`` entry and ``added_under`` conditions term as a
    #: tree -- :attr:`ReadSiteNode.condition_trees`.  Arrives by ``_replace``.
    condition_trees: tuple[ConditionReading, ...] = ()
    #: The prints of this statement's text and map -- :attr:`ReadSiteNode.printed_by`.
    printed_by: tuple[PrintedBy, ...] = ()
    #: Each blanked order item and what builds it -- :attr:`ReadSiteNode.order_holes`.
    order_holes: tuple[OrderHole, ...] = ()
    #: Each equality joining two of its sources, every run's (:func:`sqltext.equalities`), as
    #: ``(a, b, a_source, b_source, a_attr, b_attr)`` -- :attr:`ReadSiteNode.joins`.  A set made with the record.
    joins: Optional[set[tuple[str, str, str, str, str, str]]] = None
    #: What the statement returns -- :attr:`ReadSiteNode.result`.  Read off
    #: every run, so it arrives by ``_replace``.
    result: str = ""
    #: Those of ``keys`` a term built in a loop over a mapping's keys asks by -- :attr:`ReadSiteNode.keyed`.  A set
    #: made with the record, where its runs are read.
    keyed: Optional[set[str]] = None


class _Hop(NamedTuple):
    """A function a statement's text passes through: used there at *at*, handed in by *call* from the next."""

    func: ast.FunctionDef | ast.AsyncFunctionDef
    at: ast.AST
    call: Optional[ast.Call] = None


class _Leaf(NamedTuple):
    """A fragment of an assembled statement: where it lies in the text, what appends it, and the hops above it."""

    start: int
    end: int
    node: ast.stmt
    hops: tuple[_Hop, ...]
    #: Whether every run of its variant appends it: not cut out, here or in
    #: any name it was appended through.
    kept: bool = True


class _Build(NamedTuple):
    """A run's statement, and what every run of it holds."""

    #: The run's text: what :attr:`leaves` index.
    variant: str
    #: The run's own text with what some paths append cut out.
    text: str
    #: Its fragments; empty where the variant was not read fragment by fragment.
    leaves: list[_Leaf]


def _run_builds(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> Optional[list[_Build]]:
    """The build of *run*, read fragment by fragment: one, the statement as it stands, each stretch from the way
    it came (:attr:`sql.Execution.pieces`).

    Kept on *func* per reading context (:func:`sql.reading_context`): every
    field read off the builds asks for them -- ``refuses`` and ``restricts``,
    ``conditions``, ``added_under`` -- at every call site handing constants
    as well, and reading them again was most of the read side's time.
    """
    key = (sql.reading_context(), run.variable, run.head, run.sql, id(run.call), run.pieces, run.holes)
    held: Optional[tuple[object, dict[tuple, Optional[list[_Build]]]]] = getattr(func, "_run_builds_held", None)
    if held is None or held[0] != key[0][0]:
        held = (key[0][0], {})
        func._run_builds_held = held  # type: ignore[union-attr]
    if key not in held[1]:
        held[1][key] = _read_builds(func, run)
    return held[1][key]


def _read_builds(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> Optional[list[_Build]]:
    """:func:`_run_builds`, read: the statement is one the paths build as it stands -- every stretch of it is
    appended on every path that builds it, so nothing is cut -- and each stretch says the way it came."""
    return [_Build(run.sql, run.reading, _evaluated_leaves(func, run))]


def _evaluated_leaves(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> list[_Leaf]:
    """*run*'s stretches as fragments, from the way the evaluator says each came (:attr:`sql.Execution.pieces`).

    The fragment is the statement that wrote the stretch -- a value handed to a
    parameter, written by no statement here, is placed at the first statement
    that put it into a name -- and the hops are the rest of the way, out to
    the ``execute``: each statement that put it into a name, and a callee's
    ``return`` with the call it came back from.  ``getJobs``'s ``WHERE`` terms
    are appended in ``construct_where_clause``, a function the call runs: read
    by name instead, the way stopped at ``sqlP += sql_where_clause`` and every
    test above a term was said to be in ``getJobs``.
    """
    leaves: list[_Leaf] = []
    for start, end, way in run.pieces:
        nodes = [node for node in way if isinstance(node, ast.AST)]
        if not nodes:
            continue
        hops = [_Hop(func, run.call)]
        for node in reversed(nodes[1:]):
            if isinstance(node, ast.Call):
                hops[-1] = hops[-1]._replace(call=node)
            elif node is not hops[-1].at:
                hops.append(_Hop(enclosing_function(node) or func, node))
        leaves.append(_Leaf(start, end, cast(ast.stmt, _statement_of(nodes[0])), tuple(hops)))
    return leaves


def _parameters(func: ast.AST) -> list[str]:
    """*func*'s parameter names; none for a module's own body (a call there, :class:`CallSite`)."""
    args = getattr(func, "args", None)
    if args is None:
        return []
    return [one.arg for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]]


def _nested_in(func: ast.AST) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
    node = getattr(func, "parent", None)
    while node is not None and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        node = getattr(node, "parent", None)
    return node


def _statement_of(node: ast.AST) -> ast.AST:
    """*node*, or the statement holding it -- a ``return``'s value is its ``return``."""
    if isinstance(node, ast.stmt):
        return node
    return next((one for one in ancestors(node) if isinstance(one, ast.stmt)), node)


#: What a result holds where nothing came back: ``fetchone()``'s ``None``, ``fetchall()``'s ``[]``, ``rowcount``'s 0.
_NOTHING_BACK: tuple[object, ...] = (None, [], 0)


def _no_rows_branch(test: ast.If, names: set[str]) -> list[ast.stmt]:
    """The statements of *test*'s branch that runs where the result its *names* hold came back empty: the body where
    the test holds with nothing back (``if res is None``), the ``else`` where it fails (``if res is not None and
    ...``), the body where the result's emptiness decides nothing -- as read before.  Empty is ``fetchone()``'s
    ``None``, ``fetchall()``'s ``[]`` or ``rowcount``'s 0, the one the test decides on (``res[0]`` of ``[]`` decides
    nothing)."""
    held = [pathcond.decided(test.test, dict.fromkeys(names, value)) for value in _NOTHING_BACK]
    if any(one is True for one in held):
        return list(test.body)
    if any(one is False for one in held):
        return list(test.orelse)
    return list(test.body)


def _guards_between(node: ast.AST, below: ast.AST) -> list[tuple[str, str, int, Optional[ast.expr]]]:
    """``(kind, test, line, expression)`` for each ``if``, loop and handler above *node* and not above *below*, outermost first.

    *below* a function: every one above *node* in it.  An ``else`` -- and a
    later branch of an ``elif`` chain, through the ``else`` it hangs from --
    is the test not holding.
    """
    around = {id(one) for one in ancestors(below)} | {id(below)}
    found: list[tuple[str, str, int, Optional[ast.expr]]] = []
    previous: ast.AST = node
    for ancestor in ancestors(node):
        if id(ancestor) in around:
            break
        if isinstance(ancestor, ast.If):
            if any(previous is one for one in ancestor.body):
                found.append(("if", ast.unparse(ancestor.test), ancestor.lineno, ancestor.test))
            elif any(previous is one for one in ancestor.orelse):
                found.append(("else", f"not ({ast.unparse(ancestor.test)})", ancestor.lineno, ancestor.test))
        elif isinstance(ancestor, (ast.For, ast.AsyncFor, ast.While)):
            found.append(("loop", f"a loop at {ancestor.lineno} runs", ancestor.lineno, None))
        elif isinstance(ancestor, ast.ExceptHandler):
            found.append(("except", f"an except at {ancestor.lineno} runs", ancestor.lineno, None))
        previous = ancestor
    found.reverse()
    return found


def _stretches(leaf: _Leaf) -> list[tuple[int, ast.AST, ast.AST]]:
    """``(hop, from, to)`` -- where along the text's way from *leaf* to the ``execute`` a test can choose it.

    In the fragment's own function, between it and where the text is used;
    in a function the text was returned from, above that ``return``; in the
    function a call handed it to, between the call and where the text is used.
    """
    hops = leaf.hops
    last = len(hops) - 1
    found: list[tuple[int, ast.AST, ast.AST]] = [(last, leaf.node, hops[last].at)]
    for index in range(last - 1, -1, -1):
        hop, inner = hops[index], hops[index + 1]
        if hop.call is not None:
            found.append((index + 1, _statement_of(inner.at), inner.func))
            found.append((index, hop.call, hop.at))
        else:
            found.append((index, inner.at, hop.at))
    return found


def _locals_bound(func: ast.AST, name: str) -> list[str]:
    """``<expression>@<line>`` for each plain assignment of *name* in *func*."""
    found: list[str] = []
    for node in walk(func):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and enclosing_function(node) is func:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(one, ast.Name) and one.id == name
                for target in targets
                for one in ([target] if isinstance(target, ast.Name) else getattr(target, "elts", []))
            ):
                found.append(f"{_clip(ast.unparse(node.value))}@{node.lineno}")
    return found[:4]


def _clip(text: str, width: int = 120) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def _rebound_at(func: ast.AST, name: str) -> list[int]:
    """Lines where *func* itself -- not a function nested in it -- binds *name* again."""
    lines: list[int] = []
    for node in walk(func):
        if node is func or enclosing_function(node) is not func:
            continue
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.NamedExpr)):
            targets = [node.target]
        elif isinstance(node, ast.withitem):
            targets = [node.optional_vars] if node.optional_vars is not None else []
        elif isinstance(node, ast.ExceptHandler):
            if node.name == name:
                lines.append(node.lineno)
            continue
        else:
            continue
        if any(isinstance(one, ast.Name) and one.id == name for target in targets for one in walk(target)):
            lines.append(getattr(node, "lineno", 0) or getattr(getattr(node, "context_expr", None), "lineno", 0))
    return sorted(set(lines))


def _guard_read(name: str, hop: int, hops: tuple[_Hop, ...], file_of) -> GuardRead:
    """Where *name*, read by a test in ``hops[hop]``'s function, gets its value: out to the read site's parameter.

    Only unchanged: where a function on the way binds the name again, the
    value at the test is not the argument, and ``at_site`` stays empty with
    ``via`` saying where.
    """
    func = hops[hop].func
    site = hops[0].func
    read = GuardRead(name=name)
    current, at, changed = name, hop, False

    def rebound(where: ast.AST, one: str) -> bool:
        lines = _rebound_at(where, one)
        if lines:
            read.via.append(
                f"{getattr(where, 'name', '?')}.{one} is reassigned at "
                + ", ".join(f"{file_of(where)}:{line}" for line in lines)
            )
        return bool(lines)

    while True:
        if current not in _parameters(func):
            outer = _nested_in(func)
            if outer is not None and not _rebound_at(func, current) and current in _parameters(outer):
                read.via.append(f"{func.name}: {current} is {outer.name}'s")
                func = outer
                continue
            read.bound = _locals_bound(func, current)
            return read
        if not read.parameter:
            read.parameter = f"{func.name}.{current}"
        changed = rebound(func, current) or changed
        if func is site:
            if not changed:
                read.at_site = f"{site.name}.{current}"
            return read
        # The call into *func*: the nearest hop above whose function is another.
        while at > 0 and hops[at - 1].func is func:
            at -= 1
        call = hops[at - 1].call if at else None
        if call is None:
            read.via.append(f"{func.name}.{current}: no call into it on the way")
            return read
        handed = next((one.value for one in call.keywords if one.arg == current), None)
        if handed is None:
            names = _parameters(func)
            position = names.index(current) - (1 if names and names[0] in ("self", "cls") else 0)
            if 0 <= position < len(call.args):
                handed = call.args[position]
        if handed is None:
            read.via.append(f"{func.name}.{current}: not passed at {call.lineno}, so its default")
            return read
        read.via.append(f"{func.name}.{current} <- {_clip(ast.unparse(handed))}@{call.lineno}")
        if not isinstance(handed, ast.Name):
            return read
        at -= 1
        func, current = hops[at].func, handed.id


def _place(leaf: _Leaf, term: str, file_of, decides: Optional[bool] = None) -> TermPlace:
    """Where *leaf* is appended, in which *term*, and every test along its way to the ``execute``."""
    tests: list[TermGuard] = []
    for hop, node, below in reversed(_stretches(leaf)):
        func = leaf.hops[hop].func
        for kind, test, line, expression in _guards_between(node, below):
            names = sorted({one.id for one in walk(expression) if isinstance(one, ast.Name)}) if expression is not None else []
            tests.append(
                TermGuard(
                    kind=kind,
                    test=test,
                    at=f"{file_of(func)}:{line}",
                    function=func.name,
                    reads=[_guard_read(name, hop, leaf.hops, file_of) for name in names],
                )
            )
    return TermPlace(
        fragment=f"{file_of(leaf.hops[-1].func)}:{getattr(leaf.node, 'lineno', 0)}",
        term=term,
        decides=decides,
        tests=tests,
    )


def _placed(leaves: list[_Leaf], term: str, file_of, decides: Optional[bool] = None) -> TermPlace:
    """Where a term whose text is made of *leaves* is appended: under every test above any of them.

    The statement holds the term where it holds every one, so the tests add
    up.  The place is named by the fragment with the most tests -- the one a
    branch chooses: ``jobStatus IN ('activated', 'sent', 'starting')`` is
    the template's ``jobStatus IN `` and the list written under ``if
    site_workflow ...``.
    """
    each = [_place(leaf, term, file_of, decides) for leaf in leaves]
    tests: list[TermGuard] = []
    for place in each:
        tests.extend(one for one in place.tests if one not in tests)
    lead = max(each, key=lambda place: len(place.tests))
    return TermPlace(fragment=lead.fragment, term=term, decides=decides, tests=tests)


def _in_loop(node: ast.AST, loops: set[int]) -> bool:
    """Whether *node* is one of *loops* (by ``id``) or in one's body."""
    return id(node) in loops or any(id(one) in loops for one in ancestors(node))


def _tests_of(place: TermPlace) -> tuple[tuple[str, str, str], ...]:
    """*place*'s tests, as what tells two places of one fragment apart."""
    return tuple((one.kind, one.test, one.at) for one in place.tests)


def _condition_seeds(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, line: int, found
) -> dict[str, list[int]]:
    """Where each bind *found* conditions name is filled for *run* -- the ``@<line>`` :func:`_render_condition` writes."""
    window = run.window
    if window is None and run.varmap:
        window = sql.binding_window(func, run.varmap, line)
    seeds: dict[str, list[int]] = {}
    for condition in found:
        for key in condition.binds:
            if key in seeds:
                continue
            at_lines = sorted(
                {bind.site.lineno for bind in sql.bound_values(func, run.varmap or "", key, window, at=run)}
            )
            if at_lines:
                seeds[key] = at_lines
    return seeds


def _trail(leaf: _Leaf) -> list[ast.AST]:
    """Where a fragment's text is on its way to the ``execute``: appended, then each use and call above that."""
    found: list[ast.AST] = [leaf.node]
    for hop in leaf.hops:
        found.append(hop.at)
        if hop.call is not None:
            found.append(hop.call)
    return found


def _along(nodes: Iterable[ast.AST]) -> dict[int, list[ast.AST]]:
    """*nodes* by the function each is in -- what :func:`_meets` compares a node with."""
    found: dict[int, list[ast.AST]] = {}
    for node in nodes:
        found.setdefault(id(enclosing_function(node)), []).append(node)
    return found


def _meets(node: ast.AST, along: dict[int, list[ast.AST]]) -> bool:
    """Whether one run can pass *node* and every node of *along* in its function.

    :func:`pathcond.compatible` read as the function runs, the question asked
    of a fragment and the call it might reach: the two arms
    of one ``if`` never meet, and neither do two ``if``\\ s testing the same
    thing with no name of the test given a new value between them --
    ``getJobStatisticsForExtIF`` picks its statement under one ``if
    source_type == "analysis"`` and fills its binds under another.  Only in
    one function: a test in ``getJobs`` says nothing about one in
    ``construct_where_clause``.
    """
    return all(compatible(node, one, current=True) for one in along.get(id(enclosing_function(node)), ()))


def _squeezed(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _names(piece: str, binds: Iterable[str], words: Iterable[str]) -> bool:
    """Whether a fragment's text names a term: every one of its binds, else every one of its words."""
    binds = [bind for bind in binds if bind]
    if binds:
        return all(re.search(re.escape(bind) + r"(?!\w)", piece) for bind in binds)
    words = [word for word in words if word]
    return bool(words) and all(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", piece, re.I) for word in words)


def _outright_terms(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution
) -> tuple[tuple["sqltext.Term", ...], ...]:
    """The terms every row of *run* meets, one tuple per way a row comes back in each statement the call runs.

    Read on every statement the call runs and not on the run's text alone: a
    fragment appending ``OR ...`` takes rows back that the shorter text leaves
    out, and a term a fragment appends is met only where the fragment is.  The
    caller combines the ways -- a value refused is refused in every one, a
    subject restricted is restricted in every one, to any of their values.
    """
    whole = sqltext.outright(run.reading)
    # Before the statements are asked for: they are the expensive half, and a
    # text nothing decides has no statement that does.
    if not any(whole):
        return whole
    # What every run asks is what every statement of the call asks, not every
    # statement of the covering set (:func:`sql.every_statement`).
    every = sql.every_statement(func, run.call.lineno)
    floors = every if every is not None else [run.reading]
    return tuple(way for floor in floors for way in sqltext.outright(floor))


def _render_condition(condition: "sqltext.Condition", seeds: dict[str, list[int]]) -> str:
    """One condition as the map stores it, with its walkable binds placed.

    ``@<line>`` marks a bind an assignment in this run's window fills, so a
    consumer can seed a walk there without re-reading the source; a bind with
    no assignment to point at, and every term that names no bind at all, is
    written plain -- which is the map saying the term is real and not
    walkable, rather than saying nothing.

    Branches are joined by ``OR`` because the list of conditions is the
    conjunction.  A branch holding more than one term is parenthesised: SQL
    binds ``AND`` tighter than ``OR`` and so does this, but a reader should
    not have to know that to see which terms go together.
    """
    parts: list[str] = []
    for branch in condition.branches:
        text = " AND ".join(branch.terms)
        for key in sorted(set(branch.binds), key=len, reverse=True):
            lines = seeds.get(key)
            if lines:
                placed = ",".join(str(line) for line in lines)
                text = re.sub(re.escape(key) + r"\b", f"{key}@{placed}", text)
        parts.append(f"({text})" if len(branch.terms) > 1 and len(condition.branches) > 1 else text)
    return " OR ".join(parts)


def _text_run(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, drawn: "sqleval.Rendered"
) -> sql.Execution:
    """*run* holding *drawn*'s text, holes and pieces: one object per text, so what a reader holds by the run is read
    once -- a site's conditions are folded more than once, and ``bound_sites`` keeps what it read by the run."""
    store = getattr(func, "_sqlwrite_text_runs", None)
    if store is None:
        store = func._sqlwrite_text_runs = {}  # type: ignore[union-attr]
    held = store.get((id(run), id(drawn)))
    if held is None or held[0] is not run or held[1] is not drawn:
        held = store[(id(run), id(drawn))] = (run, drawn, run._replace(sql=drawn.text, holes=drawn.holes, pieces=drawn.pieces))
    return held[2]


def _folded(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    line: int,
    variants: list,
    tree_of: Optional[Callable[[sql.Execution, "sqltext.Twin"], ConditionNode]] = None,
) -> list[tuple[str, Optional[ConditionNode]]]:
    """What every one of a statement's *variants* requires, and what they require between them.

    The variants are folded as what they are, a disjunction: ``(A and B) or
    (A and C)`` is ``A``, required outright, and ``B or C`` as one condition.
    A variant that requires nothing beyond the common part makes that
    disjunction free, and then it is not recorded at all.

    **The variants are every statement the call runs** (:func:`sql.every_statement`),
    each holding what is appended on some paths only where that path does:
    ``getDatasetsToFeedContents_JEDI`` appends ``tabT.lockedTime IS NULL OR
    tabT.lockedTime<:lockTimeLimit`` under ``if not force_read:``, and the
    statement a run with ``force_read`` runs never asks it, so it is one side
    of a disjunction, not required.  Past the statements that can be counted,
    only a covering set: its statements are not every way a run can go, so
    each is read as it is and no disjunction of theirs is said.

    Each entry comes with its tree where *tree_of* reads one off a run's
    :func:`sqltext.condition_twins` -- the values of the same entry in two
    runs merged, and the disjunction folded here an ``any`` of the ``all``
    of each variant's remainder.
    """
    rendered: list[list[tuple[str, Optional[ConditionNode]]]] = []
    # Run, the statements are the call's every statement where there are few
    # enough (:func:`sql.every_statement`); past that only a covering set,
    # whose statements are not every way a run can go, so no disjunction of
    # theirs is said.
    open_ended = False
    # ``(run, its texts)``: each statement of the call read as a run of its
    # own text and pieces, since a bind is the text's (:func:`sql.bound_values`):
    # ``getJobStatisticsForExtIF`` fills ``:prodSourceLabel1`` with ``user`` for
    # the analysis text and ``managed`` for the production one.
    texts_of: list[tuple[sql.Execution, list[str]]] = []
    if variants:
        drawn = sql.every_rendering(func, line)
        if drawn is None:
            open_ended = True
            texts_of = [(run, [run.reading]) for run in variants]
        else:
            texts_of = [(_text_run(func, variants[0], one), [sql.reading_text(one.text, one.holes)]) for one in drawn]
    for run, texts in texts_of:
        window = run.window
        if window is None and run.varmap:
            window = sql.binding_window(func, run.varmap, line)
        for text in texts:
            found = list(zip(sqltext.conditions(text), sqltext.condition_twins(text), strict=True))
            seeds: dict[str, list[int]] = {}
            for condition, _twin in found:
                for key in condition.binds:
                    if key in seeds:
                        continue
                    at_lines = sorted(
                        {
                            bind.site.lineno
                            for bind in sql.bound_values(func, run.varmap or "", key, window, at=run)
                        }
                    )
                    if at_lines:
                        seeds[key] = at_lines
            rendered.append(
                [(_render_condition(c, seeds), tree_of(run, twin) if tree_of is not None else None) for c, twin in found]
            )
    trees: dict[str, Optional[ConditionNode]] = {}
    for one in rendered:
        for entry, tree in one:
            trees[entry] = _merged_tree(trees.get(entry), tree)
    entries = [[entry for entry, _tree in one] for one in rendered]
    common = set.intersection(*(set(one) for one in entries))
    folded = [(entry, trees[entry]) for entry in sorted(common)]
    remainders: list[tuple[str, ...]] = []
    for listed in entries:
        shape = tuple(entry for entry in listed if entry not in common)
        if shape not in remainders:
            remainders.append(shape)
    # ``A or (A and B)`` is ``A``: a way that asks all another asks and more
    # adds nothing to the disjunction.  ``lockJobsForReassign``'s 384
    # statements each add their own optional terms to one of two time tests.
    remainders = [one for one in remainders if not any(set(other) < set(one) for other in remainders)]
    if len(remainders) == 1:
        folded.extend((entry, trees[entry]) for entry in remainders[0])
    elif all(remainders) and not open_ended:
        tree = None
        if tree_of is not None:
            tree = ConditionNode(
                node="any",
                items=[
                    ConditionNode(node="all", items=[cast(ConditionNode, trees[entry]) for entry in shape])
                    for shape in remainders
                ],
            )
        folded.append(
            (" OR ".join(f"({' AND '.join(shape)})" if len(shape) > 1 else shape[0] for shape in remainders), tree)
        )
    return folded


def _merged_tree(one: Optional[ConditionNode], other: Optional[ConditionNode]) -> Optional[ConditionNode]:
    """One entry's tree as two runs read it: the values either reads, settled where both are."""
    if one is None or other is None:
        return one if other is None else other
    if (one.node, one.text, len(one.items)) != (other.node, other.text, len(other.items)):
        return one
    return one.model_copy(
        update={
            "items": [_merged_tree(a, b) for a, b in zip(one.items, other.items, strict=True)],
            "values": one.values + [value for value in other.values if value not in one.values],
            "settled": one.settled and other.settled,
        }
    )


#: ``:key@412,415`` -- where a condition's bind is filled, which two readings
#: of one statement may place differently without reading it differently.
_SEEDED = re.compile(r"(:\w+)@[\d,]+")


def _message_parts(node: ast.expr) -> list[tuple[str, object]]:
    """A message as it is assembled: ``("text", str)`` and ``("expr", node)`` in order.

    ``sqlP + comment + str(getValMap)`` is three expressions, ``f"running
    sql: {sqlGD} {varMap}"`` text, an expression, text and an expression.
    ``str(x)`` and an f-string's ``{x}`` both print *x*, so both are *x*.
    """
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _message_parts(node.left) + _message_parts(node.right)
    if isinstance(node, ast.JoinedStr):
        parts: list[tuple[str, object]] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(("text", value.value))
            elif isinstance(value, ast.FormattedValue) and value.format_spec is None:
                parts.extend(_message_parts(value.value))
            else:
                parts.append(("expr", value))
        return parts
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [("text", node.value)]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
        and not node.keywords
    ):
        return [("expr", node.args[0])]
    return [("expr", node)]


def _comment_name(func: ast.AST, part: tuple[str, object], at: ast.AST) -> bool:
    """Whether *part* is a name holding only a ``/* ... */`` comment where *at* reads it."""
    if part[0] != "expr" or not isinstance(part[1], ast.Name):
        return False
    written = reaching_definitions(func, part[1].id, at)
    return bool(written) and all(
        isinstance(one, ast.Constant) and isinstance(one.value, str) and one.value.strip().startswith("/*")
        for one in written
    )


def _changed_between(func: ast.AST, names: set[str], low: int, high: int) -> bool:
    """Whether a statement strictly between lines *low* and *high* rebinds or changes one of *names*."""
    for node in walk(func):
        line = getattr(node, "lineno", 0)
        if not low < line < high or enclosing_function(node) is not func:
            continue
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor)):
            targets = [node.target]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in callfacts.CHANGING  # read by the name: no placing here
        ):
            targets = [node.func.value]
        for target in targets:
            for one in walk(target):
                base = one
                while isinstance(base, (ast.Subscript, ast.Attribute)):
                    base = base.value
                if isinstance(base, ast.Name) and base.id in names:
                    return True
    return False


def _printed_by(func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution) -> list[PrintedBy]:
    """The logging calls in *func* that print *run*'s statement text and then the map it is executed with.

    Only where the record can be cut without guessing: the print writes the
    executed text -- the execute's own pieces, or those less a trailing name
    holding a ``/* ... */`` comment -- then text, then the executed map as
    its last piece, and nothing between the print and the ``execute``
    rebinds or changes either.  A print of another statement or another
    map is not this statement's, however alike it reads; nor is one no way
    runs with the ``execute`` on one turn of each loop holding both
    (:func:`flow.together`): ``insertNewJob``'s 3560, under ``if
    no_late_bulk_exec:``, prints the run at 3561 and not the same statement
    stored at 3563 under the ``elif``.
    """
    if not run.call.args or not run.varmap:
        return []
    executed = _message_parts(run.call.args[0])
    if any(kind != "expr" for kind, _value in executed):
        return []
    spelled = [ast.unparse(cast(ast.AST, value)) for _kind, value in executed]
    execute = cast(ast.stmt, _statement_of(run.call))
    whole = len(spelled)
    shorter = whole - 1 if whole > 1 and _comment_name(func, executed[-1], execute) else None
    found: list[PrintedBy] = []
    for node in walk(func):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in callfacts.LOG_LEVELS  # a print of a statement
            and len(node.args) == 1
            and enclosing_function(node) is func
        ):
            continue
        parts = _message_parts(node.args[0])
        if not parts or parts[-1][0] != "expr" or not (
            isinstance(parts[-1][1], ast.Name) and parts[-1][1].id == run.varmap
        ):
            continue
        said = [ast.unparse(cast(ast.AST, value)) if kind == "expr" else None for kind, value in parts[:-1]]
        for length, text in ((whole, "whole"), (shorter, "without comment")):
            if not length:
                continue
            starts = [
                at
                for at in range(len(said) - length + 1)
                if said[at : at + length] == spelled[:length]
                and all(kind == "text" for kind, _value in parts[at + length : -1])
            ]
            if not starts:
                continue
            at = starts[-1]
            lead = ""
            for kind, value in reversed(parts[:at]):
                if kind != "text":
                    break
                lead = str(value) + lead
            printed = cast(ast.stmt, _statement_of(node))
            if not flow.together(printed, execute, once=flow.turn_loops(printed, execute)):
                break
            low, high = sorted((printed.lineno, execute.lineno))
            names = {one.id for _kind, value in executed for one in walk(cast(ast.AST, value)) if isinstance(one, ast.Name)}
            if _changed_between(func, names | {run.varmap}, low, high):
                break
            found.append(
                PrintedBy(
                    line=printed.lineno,
                    where="before" if printed.lineno < execute.lineno else "after",
                    text=text,
                    lead=lead,
                    gap="".join(str(value) for _kind, value in parts[at + length : -1]),
                )
            )
            break
    return sorted(found, key=lambda one: one.line)


def _loop_said(loop: ast.For | ast.AsyncFor, func: ast.AST, file: str) -> str:
    """``file:line for x in xs (xs = f()@line)``: a loop, and what it walks where that is a name."""
    said = f"{file}:{loop.lineno} for {ast.unparse(loop.target)} in {ast.unparse(loop.iter)}"
    if isinstance(loop.iter, ast.Name):
        written = [
            f"{ast.unparse(one)}@{cast(ast.stmt, site_of(one)).lineno}" for one in reaching_definitions(func, loop.iter.id, loop)
        ]
        if written:
            said += f" ({loop.iter.id} = {', '.join(written)})"
    return said


def _number(amount: float) -> str:
    """``800`` for 800.0, ``0.5`` for 0.5: a number as Python spells the value the source wrote."""
    return str(int(amount)) if float(amount).is_integer() else repr(amount)


def _bind_amount(side: "sqltext.Side", value: "values.Stated") -> ConditionValue:
    """A bind the statement compares a column with, filled with *value*."""
    if value.said and value.base:
        # The clock less a duration of one value the source does not settle (values.Stated.scale).
        return ConditionValue(kind="bind", text=side.text, base=value.base, scale_seconds=value.scale, said=value.said)
    if value.said:
        return ConditionValue(kind="bind", text=side.text, said=value.said)
    if value.constant:
        return ConditionValue(kind="bind", text=side.text, constant=value.constant)
    if value.base:
        return ConditionValue(
            kind="bind",
            text=side.text,
            base=value.base,
            offset_seconds=value.offset,
            needs=list(value.needs),
            scale_seconds=value.scale,
        )
    if value.offset is None:
        return ConditionValue(kind="bind", text=side.text, needs=list(value.needs), scale_seconds=value.scale)
    return ConditionValue(kind="bind", text=side.text, constant=_number(value.offset))


def _clock_amount(side: "sqltext.Side", value: "values.Stated") -> ConditionValue:
    """A database clock plus a bind amount -- ``CURRENT_DATE-:days`` -- with the bind filled with *value*."""
    held = ConditionValue(kind="clock", text=side.text, base=side.clock, scale_seconds=side.scale_seconds)
    if value.said or value.constant or value.duration:
        return held.model_copy(update={"said": value.said or f"{side.binds[0]} holds {value.constant or 'a duration'}"})
    if value.base or value.offset is None:
        needs = list(value.needs) + ([value.base] if value.base and not values.is_clock(value.base) else [])
        return held.model_copy(update={"needs": needs} if needs else {"said": f"{side.binds[0]} holds a clock"})
    return held.model_copy(update={"offset_seconds": (side.scale_seconds or 0.0) * value.offset})


@dataclasses.dataclass
class _CallReading:
    """What the runs one call site makes of a statement read and ask by."""

    tables: set[str]
    selects: set[tuple[str, str]] = dataclasses.field(default_factory=set)
    excludes: set[tuple[str, str]] = dataclasses.field(default_factory=set)
    consults: set[tuple[str, str]] = dataclasses.field(default_factory=set)

    def add(self, other: "_CallReading") -> None:
        self.tables |= other.tables
        self.selects |= other.selects
        self.excludes |= other.excludes
        self.consults |= other.consults


#: A bind's write the reading settles to no value (``'trn_' + varMap[':type1']``): a value not known, handed through
#: no call, so on every route.
_UNSETTLED = values.Handed("", unknown=True)


def _on_route(via: tuple[str, ...], chain: tuple[str, ...], into: frozenset[str], missed: bool = False) -> bool:
    """Whether a value handed through the calls *via* reaches the statement along the route *chain*.

    *into* is every call into the statement's function.  A value handed
    through none of them -- written in the function, or in a callee whose
    calls never leave it -- is on every route; one handed through one of them
    is on the routes starting there, as far as both go: ``copyArchive``'s
    status list at line 774 is that call's, not the one at 727.

    A *missed* mark (:attr:`values.Handed.missed`) stands for calls into the
    function *via* ends in that are placed nowhere: a route naming a placed
    call past *via* is not one of them.  ``TaskBuffer.getConfigValue`` has
    such calls, and its caller at ``AtlasAnalJobBroker`` hands
    ``'analy_eval'`` on a route that does not go through them.
    """
    at = next((index for index, call in enumerate(via) if call in into), None)
    if at is None:
        return not (missed and not via)
    rest = via[at:]
    shared = min(len(rest), len(chain))
    return rest[:shared] == chain[:shared] and not (missed and len(chain) > len(rest))


def _route_handed(target: Target, sites: tuple, calls: Calls) -> dict[str, "values.Stated"]:
    """What the route *sites* hands each of *target*'s parameters, read as an amount in the caller (:func:`values.stated`).

    A parameter the call does not pass holds the default the function
    states; one passed is read where the caller writes it, through the
    caller's own parameters as the rest of the route hands them.  A
    parameter the call hands with ``*args`` is left out: its value is the
    function's own parameter, ``needs``.
    """
    site = sites[0]
    passed = calls.filled(site, target)
    outer: Optional[dict[str, values.Stated]] = None
    found: dict[str, values.Stated] = {}
    for name, expression in calls.handed(site, target).items():
        if expression is None:
            continue
        if name not in passed:
            found[name] = values.stated(expression, target.func, expression)
            continue
        if outer is None:
            outer = {}
            if len(sites) > 1:
                owned = calls.types.method_class(site.file, site.func)
                outer = _route_handed(Target(site.file, site.func, owned[1] if owned else None), sites[1:], calls)
        found[name] = values.stated(expression, site.func, _statement_of(site.call), handed=outer)
    return found


def _check_as_statement(
    recorded: list[tuple[tuple[str, int], tuple[str, ...], CallReading]],
    statements: dict[tuple[str, int], "ReadStatement"],
) -> None:
    """Stop the build where a route recorded as reading as the statement does not read what the statement's fields say.

    A route marked ``as_statement`` carries no fields: a reader takes the
    statement's.  The mark is decided against the statement read the route's
    way (``route_reading``); the fields stored are filed another way, run by
    run (``record``, ``refused``, ``restricted``, ``place_conditions``).  A
    statement whose own fields name no value -- a call's value not known --
    beside a route that reads one would lose the route's value without a
    word.  So the two are compared on every field the mark stands for; the
    statement's condition trees are its conditions' (``added_under``'s are
    not a route's to say).
    """
    def pairs(found) -> list[str]:
        return sorted(f"{subject}={value}" for subject, value in found)

    def trees(readings, entries=None) -> dict[str, object]:
        return {
            one.entry: one.tree.model_dump() if one.tree is not None else None
            for one in readings
            if entries is None or one.entry in entries
        }

    wrong: list[str] = []
    for site, chain, read in recorded:
        at = statements.get(site)
        if at is None:
            continue
        stored = {
            "tables": sorted(at.tables), "selects": pairs(at.selects), "excludes": pairs(at.excludes),
            "consults": pairs(at.consults), "refuses": pairs(at.refuses), "restricts": pairs(at.restricts),
        }
        moved = [name for name, value in stored.items() if sorted(getattr(read, name)) != value]
        if trees(read.condition_trees) != trees(at.condition_trees, set(at.conditions)):
            moved.append("condition_trees")
        if moved:
            wrong.append(f"{site[0]}@{site[1]} via {list(chain)}: {', '.join(moved)}")
    if wrong:
        raise RuntimeError(
            f"{len(wrong)} route(s) recorded as reading as the statement read otherwise -- "
            + "; ".join(wrong[:5])
            + (f"; … {len(wrong) - 5} more" if len(wrong) > 5 else "")
        )


def _reads_alike(route: CallReading, statement: Optional[CallReading]) -> bool:
    """Whether a route reads what the statement does: every field :class:`CallReading` has, the route's own aside."""
    if statement is None:
        return False
    return all(
        getattr(route, name) == getattr(statement, name)
        for name in CallReading.model_fields
        if name not in CALL_READING_ROUTE
    )


def _restricted_both(one: dict[str, set[str]], other: dict[str, set[str]]) -> dict[str, set[str]]:
    """What two ways a row comes back both restrict: the subjects both do, to any value either asks."""
    return {subject: one[subject] | other[subject] for subject in one.keys() & other.keys()}


def _restricted_pairs(restricted: dict[str, set[str]]) -> set[tuple[str, str]]:
    return {(subject, value) for subject, values_of in restricted.items() for value in values_of}


READ_SLICE_NAME = "sql-read"


def read_coverage(modules: list[SourceModule]) -> tuple[list[CoverageStat], list[Unexplained]]:
    """How many of the corpus's queries the read side actually reads.

    The denominator that did not exist.  ``sql-write`` has one, so a write the
    slice cannot read shows up as a ratio falling; the read side had none, and
    508 statements could stop being read without a single number moving.  That
    is P1-25's rule 6 -- a slice with no denominator passes silently even when
    it is missing entirely.

    **Counted by a different reading from the one it measures.**  The
    numerator comes from :func:`sql.executions`, which recognises the call
    forms; the denominator must not, or the measure would define its
    population as whatever the extractor already sees and could never report
    a form it does not know.  So candidates are found from the *statements* --
    every local a function assembles SQL into, whatever executes it -- and a
    query reachable only through a call form ``executions`` does not accept
    lands in the denominator and not the numerator, which is the whole point.

    Per file, like every other slice, so the build's lowest-coverage listing
    can name where the gap is.
    """
    found: list[CoverageStat] = []
    unexplained: list[Unexplained] = []
    for module in modules:
        candidates = explained = 0
        for func, _owner in functions_with_owner(module.tree):
            assembled = _assembled_queries(func)
            candidates += len(assembled)
            executions = sql.executions(func)
            run = {execution.sql for execution in executions}
            # In the spelling the runs use.  A ``.format`` field the call could
            # not fill is ``{}`` in the run and still ``{0}`` in the statement
            # assembled, and comparing them as written counted
            # ``getUserJobMetadata``'s query as one nothing runs.
            seen = {text for text in assembled if values.blank_fields(text) in run}
            # A field the call did fill is the table or the ordering in the
            # run, and the template still has the hole: ``sqlR.format(table)``
            # runs over jobsDefined4 and jobsActive4 and matched neither, which
            # listed thirteen queries the reader does read as ones it cannot
            # follow.  Matched as a template, against the runs of its own name
            # only: the holes fit anything, and ``getOriginalConsumers``' sqlJ
            # fits sqlC2's statement as well as its own.
            seen |= {
                text
                for text, name in assembled.items()
                if text not in seen
                and any(
                    execution.variable == name
                    and values.template_matches(values.blank_fields(text), execution.sql)
                    for execution in executions
                )
            }
            # Run under another name: the name's text reached a run through a
            # statement putting it into another (``sql_exe = (sql_jt + comment)
            # % table``, a loop over ``(sql, varmap)`` pairs) or as a part of one
            # (a subquery), which the way of each stretch says.
            carried = sql.names_carried(executions)
            seen |= {text for text, name in assembled.items() if name in carried}
            explained += len(seen)
            for text, name in sorted(assembled.items()):
                if text in seen:
                    continue
                unexplained.append(
                    Unexplained(
                        reason=_why_not_run(func, name),
                        file=module.rel_path,
                        owner=f"{module.rel_path}::{def_name(func)}",
                        # The variable, not a table: this slice counts
                        # statements, and which tables one names is what it
                        # could not get to.
                        table=name,
                        column="",
                        junction="",
                    )
                )
        if candidates:
            found.append(
                CoverageStat(
                    slice_name=READ_SLICE_NAME,
                    file=module.rel_path,
                    candidates=candidates,
                    explained=explained,
                )
            )
    return found, unexplained


def _why_not_run(func: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> str:
    """Why a statement this function assembled is not one the reader saw run.

    Asked of the calls that take *name* as their first argument, which is the
    same place :func:`sql.executions` looks and declines.  Naming the form it
    declined is the point: the denominator exists so that a query form the
    slice does not recognise cannot go missing silently, and a count alone says
    a form is missing without saying which one to add.
    """
    others: set[str] = set()
    for node in walk(func):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        first = node.args[0]
        mentions = isinstance(first, ast.Name) and first.id == name
        if not mentions:
            # ``execute(sql + comment, varMap)`` -- the reader fills and
            # concatenates before matching, so a statement reaching a call
            # inside an expression still counts as reaching it.
            mentions = any(
                isinstance(inner, ast.Name) and inner.id == name
                for inner in walk(first)
            )
        if not mentions:
            continue
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else (
            node.func.id if isinstance(node.func, ast.Name) else "?"
        )
        if attr in sql.runners():
            # Accepted form, yet no run there holds the text: what the name
            # holds where it is used is not what reaches the call, which is a
            # different finding from an unrecognised call.
            return RUN_BUT_TEXT_DIFFERS
        others.add(attr)
    if others:
        return f"{RUN_THROUGH_OTHER_FORM}: {', '.join(sorted(others))}"
    return NOT_RUN_HERE


def _assembled_queries(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, str]:
    """Every statement *func* builds that asks for rows, however it is run.

    What each name the function writes statement text into holds where the
    code uses it or where the function ends (:func:`sql.assembled_texts`),
    rather than what the executions run.  A name is a candidate when what it
    holds names a table under a read verb; the call that runs it is not
    consulted, which is what keeps this independent of the reading it is the
    denominator for.

    Maps each statement to a local that holds it, so that one left out of the
    numerator can be traced back to the variable -- which is what a reader needs
    in order to see how it is run.  **Keyed by the text**: two locals assembling
    the same statement are one candidate, because the denominator counts
    statements.
    """
    held = sql.assembled_texts(func)
    return {
        text: name
        for name in sorted(held, reverse=True)
        for text in held[name]
        if any(verb == "read" for verb, _table in _table_verbs(text))
    }


#: ``ExceptHandler`` is not an ``ast.stmt``, which is why it is named rather
#: than reached through one.
_EXITS = (ast.Continue, ast.Break, ast.Return, ast.Raise, ast.ExceptHandler)
#: Spelled as the code spells them, so a reader can grep the line.
_EXIT_NAMES = {
    ast.Continue: "continue",
    ast.Break: "break",
    ast.Return: "return",
    ast.Raise: "raise",
    ast.ExceptHandler: "except",
}
#: The four ways a row stops being followed on its own.  ``ExceptHandler`` is
#: not one of them: it is a place where one of these may be written.
_LEAVES = (ast.Return, ast.Continue, ast.Break, ast.Raise)


#: ``while`` carries no ``iter``; its test is where the rows would be named,
#: and either way it is the names that decide.
_LOOPS = (ast.For, ast.AsyncFor, ast.While)


def _enclosing_loops(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[int, ast.AST]:
    """``{id(node): the loop that most closely encloses it}``, function-wide.

    An exit belongs to this statement only when the loop it is taken in is the
    loop over this statement's rows.  Judged by line range instead, a
    ``continue`` four levels down reads as the row being skipped:
    ``copyArchive@206`` picks up ``continue@245``, which is about one of a
    job's files.  Over the corpus that is 19 exits filed against the wrong
    question.
    """
    found: dict[int, ast.AST] = {}

    def descend(node: ast.AST, loop: Optional[ast.AST]) -> None:
        for child in ast.iter_child_nodes(node):
            if loop is not None:
                found[id(child)] = loop
            descend(child, child if isinstance(child, _LOOPS) else loop)

    descend(func, None)
    return found


def _leaves(handler: ast.ExceptHandler) -> bool:
    """Whether catching here actually stops the row.

    ``except Exception: pass`` is written so the row is *not* stopped, and a
    handler assigning a fallback is the same answer at more length.  Counting
    every handler made 2 of the 3 statements the map credited with an
    ``except`` say the opposite of what their code does.
    """
    return any(isinstance(inner, _LEAVES) for inner in walk(handler))


def _assigned_names(node: ast.AST) -> set[str]:
    return {name for target in targets_of(node) for name, _slot, _unpacked in names_bound_by(target)}


def _row_loops(
    func: ast.FunctionDef | ast.AsyncFunctionDef, line: int, last: int
) -> tuple[list[ast.For | ast.AsyncFor | ast.While], set[str]]:
    """The loops over the rows of the statement run at *line*, whose stretch ends at *last*, and the names they land in.

    A loop is over the rows when its header reads a name they land in (:func:`_rows_written`), or a list a loop over
    them puts a row into -- the loop's target, or a tuple of its names (:func:`_copies`): ``getTasksToBeFinished_JEDI``
    copies its rows into ``taskStatList`` in ``for ... in resList``, commits, and works them through in
    ``for ... in taskStatList``, which is where a row is passed over.  A loop over the cursor is over the rows itself;
    its target is a row, and a loop over that is one nested in it.

    The names are only where the rows land, not the copies: a test of a copy inside the loop filling it asks whether
    this row was seen, not whether rows came (``checkAllEventsDone``'s ``if pandaID in checkedPandaIDs: continue``),
    so it is not a ``no-rows`` exit (:func:`place_exits`).

    The loop must **open** inside the stretch; only its end is followed.  Searching the function for every loop
    over the same names gives 174 exits over 71 statements against 90 over 45, because ``res`` is reused:
    ``copyArchive::main``'s first query picks up the ``continue`` that belongs to its query on line 381, and one
    handler on line 1364 lands on 19 statements.  The stretch is what makes ``res`` mean *this* ``res``, and
    keeping the opening inside it keeps that.
    """
    seeds = _rows_written(func, line, last)
    names = {name for node in seeds for name in _assigned_names(node)}
    cursor_loops = {id(node) for node in seeds if isinstance(node, (ast.For, ast.AsyncFor))}

    def over(held: set[str]) -> list[ast.For | ast.AsyncFor | ast.While]:
        found: list[ast.For | ast.AsyncFor | ast.While] = []
        for node in walk(func):
            if not isinstance(node, _LOOPS) or not line < node.lineno <= last:
                continue
            header = node.iter if isinstance(node, (ast.For, ast.AsyncFor)) else node.test
            if {one.id for one in walk(header) if isinstance(one, ast.Name)} & held or id(node) in cursor_loops:
                found.append(node)
        return found

    loops = over(names)
    copies = {name for loop in loops for name in _copies(loop)} - names
    if copies:
        loops = over(names | copies)
    return loops, names


def _copies(loop: ast.AST) -> set[str]:
    """The lists *loop* puts its row into: ``L.append(row)`` or ``L.add((a, b))`` whose value names nothing but the
    loop's target -- a row copied, whole or by its parts."""
    if not isinstance(loop, (ast.For, ast.AsyncFor)):
        return set()
    target = {one.id for one in walk(loop.target) if isinstance(one, ast.Name)}
    found: set[str] = set()
    for node in walk(loop):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("append", "add")
            and isinstance(node.func.value, ast.Name)
            and len(node.args) == 1
            and not node.keywords
        ):
            continue
        named = {one.id for one in walk(node.args[0]) if isinstance(one, ast.Name)}
        held = [one for one in walk(node.args[0]) if not isinstance(one, (ast.Name, ast.Tuple, ast.expr_context))]
        if named and named <= target and not held:
            found.add(node.func.value.id)
    return found


def _in_stretch(at: int, first: int, last: int, tail: Optional[tuple[int, int]]) -> bool:
    """Whether line *at* is in a run's stretch (*first* to *last*) or its tail (:func:`sql.tails`)."""
    return first <= at <= last or (tail is not None and tail[0] <= at <= tail[1])


def _rows_written(
    func: ast.FunctionDef | ast.AsyncFunctionDef, line: int, last: int
) -> list[ast.Assign | ast.AnnAssign | ast.For | ast.AsyncFor]:
    """Where this statement's rows land, within the stretch it owns.

    An assignment on the call line, for the forwarded form that returns them;
    one in the stretch that fetches them or reads ``rowcount``, however its
    value computes from them -- ``res = self.cur.fetchall()``, ``has_merging =
    self.cur.fetchone() is not None``, ``nRow = self.cur.rowcount``; and a loop
    over the cursor that ran the statement (``for (pandaID,) in self.cur:``,
    the receiver of the call line's ``execute``), whose target takes each row.
    Reading only the call would leave most of the corpus with no rows to test
    an exit against -- see :func:`sql.regions`.  Past the stretch, the run's
    tail too (:func:`sql.tails`): the fetch after an ``if`` whose other arm
    runs another statement takes this run's rows as well.

    A fetch was read only as the whole value, and only where the call line
    bound nothing: ``has_merging`` and ``nRow`` held no rows, so ``if not
    has_merging: return`` was no exit and nothing they decide or are handed
    to a crossing, and a loop over the cursor was no loop over the rows.
    """
    cursors = {
        ast.dump(node.func.value)
        for node in walk(func)
        if isinstance(node, ast.Call)
        and node.lineno == line
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in callfacts.CURSOR_RUNS
    }
    found: list[ast.Assign | ast.AnnAssign | ast.For | ast.AsyncFor] = []
    tail = sql.tail_of(func, line)
    for node in walk(func):
        at = getattr(node, "lineno", 0)
        if not (line <= at <= last or (tail is not None and tail[0] <= at <= tail[1])):
            continue
        if isinstance(node, (ast.For, ast.AsyncFor)):
            if ast.dump(node.iter) in cursors:
                found.append(node)
        # ``res: list = self.cur.fetchall()`` lands the rows as ``res = ...`` does.
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and _assigned_names(node):
            if node.lineno == line or any(_fetches(inner) for inner in walk(node.value)):
                found.append(node)
    return found


def _fetches(node: ast.AST) -> bool:
    """Whether *node* fetches a statement's rows or reads how many there were: ``x.fetchall()``, ``x.rowcount``."""
    if isinstance(node, ast.Call):
        return isinstance(node.func, ast.Attribute) and node.func.attr in callfacts.FETCHES
    return isinstance(node, ast.Attribute) and node.attr == callfacts.ROW_COUNT


def _route_constants(calls: Calls, target: Target, sites: tuple[CallSite, ...], tested: set[str]) -> dict[str, object]:
    """The constants the route *sites* (the call into *target* first) hands *target*'s parameters *tested*."""
    return {name: value for name in sorted(tested) if (value := calls.route_constant(name, target, sites)) is not UNSET}


#: The most readings a route is read in, one per combination of the values stamped on the parameters it tests
#: (:func:`_combinations`); a route with more is read without them.
STAMPED_READINGS = 16


def _route_stamped(
    calls: Calls,
    target: Target,
    sites: tuple[CallSite, ...],
    tested: set[str],
    attributes: Optional[Callable[[str, ast.AST, ast.Attribute], Optional[list[str]]]],
) -> dict[str, list[str]]:
    """For each of *target*'s parameters *tested* that the route *sites* hands an attribute *attributes* reads the
    values of, those values (:attr:`CallReading.stamped`): followed out through each forwarder handing the parameter
    on unchanged, as :meth:`Calls.route_constant` follows a constant.  ``releaseThrottledTasks_JEDI``'s
    ``prodSourceLabel``, handed on by ``JediTaskBuffer`` from ``AtlasProdWatchDog``'s ``self.prodSourceLabel``:
    ``["managed", "test"]``.  Empty where nothing is, or the combinations would exceed :data:`STAMPED_READINGS`."""
    if attributes is None:
        return {}
    found: dict[str, list[str]] = {}
    for name in sorted(tested):
        held = _stamped_on_route(calls, name, target, sites, attributes)
        if held:
            found[name] = held
    count = 1
    for held in found.values():
        count *= len(held)
    return found if count <= STAMPED_READINGS else {}


def _stamped_on_route(
    calls: Calls,
    name: str,
    target: Target,
    sites: tuple[CallSite, ...],
    attributes: Callable[[str, ast.AST, ast.Attribute], Optional[list[str]]],
) -> Optional[list[str]]:
    site = sites[0]
    if name not in calls.filled(site, target):
        return None
    handed = calls.handed(site, target).get(name)
    if isinstance(handed, ast.Attribute):
        return attributes(site.file, site.func, handed)
    arguments = getattr(site.func, "args", None)
    own = {one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)} if arguments else set()
    if not (isinstance(handed, ast.Name) and handed.id in own and len(sites) > 1):
        return None
    owned = calls.types.method_class(site.file, site.func)
    outer = Target(site.file, site.func, owned[1] if owned else None)
    if calls.bound_again(handed.id, outer, sites[1:]):
        return None
    return _stamped_on_route(calls, handed.id, outer, sites[1:], attributes)


def _combinations(stamped: dict[str, list[str]]) -> list[dict[str, str]]:
    """Every choice of one value per parameter of *stamped*, in order."""
    found: list[dict[str, str]] = [{}]
    for name, held in sorted(stamped.items()):
        found = [{**one, name: value} for one in found for value in held]
    return found


def _joined_readings(readings: list[dict[int, CallReading]]) -> dict[int, CallReading]:
    """One reading per line of the statements *readings* read, each read once per stamped value: a line no reading
    runs is not run; otherwise what the readings that run it say, joined -- the tables, selects, excludes and
    consults of any of them, what each of them refuses, the subjects each restricts to the values any of them
    asks, and the condition trees all of them require."""
    joined: dict[int, CallReading] = {}
    for line in sorted({line for reading in readings for line in reading}):
        running = [reading[line] for reading in readings if line in reading]
        first = running[0]
        restricted: Optional[dict[str, set[str]]] = None
        for one in running:
            asked: dict[str, set[str]] = {}
            for pair in one.restricts:
                subject, _sep, value = pair.partition("=")
                asked.setdefault(subject, set()).add(value)
            restricted = asked if restricted is None else _restricted_both(restricted, asked)
        joined[line] = first.model_copy(
            update={
                "tables": sorted({table for one in running for table in one.tables}),
                "selects": sorted({pair for one in running for pair in one.selects}),
                "excludes": sorted({pair for one in running for pair in one.excludes}),
                "consults": sorted({pair for one in running for pair in one.consults}),
                "refuses": sorted(set.intersection(*(set(one.refuses) for one in running))),
                "restricts": sorted(f"{subject}={value}" for subject, value in _restricted_pairs(restricted or {})),
                "condition_trees": [tree for tree in first.condition_trees if all(tree in one.condition_trees for one in running)],
            }
        )
    return joined


def _flag_parameters(func: ast.AST) -> set[str]:
    """The parameters *func* tests in an ``if`` and never rebinds: the ones a call's constant can decide."""
    args = func.args  # type: ignore[attr-defined]
    parameters = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)} - {"self", "cls"}
    tested = {
        name.id
        for node in walk(func)
        if isinstance(node, ast.If) and enclosing_function(node) is func
        for name in walk(node.test)
        if isinstance(name, ast.Name) and name.id in parameters
    }
    rebound = {
        node.id
        for node in walk(func)
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    }
    return tested - rebound


def routes_ruling_out(
    calls: Calls, file: str, func: ast.FunctionDef | ast.AsyncFunctionDef, arms: list[tuple[int, ...]]
) -> list[list[list[str]]]:
    """For each arm of *func*, given as the lines it writes on, the routes into *func* whose constants rule out every
    one of those lines (:func:`pathcond.ruled_out_by`), each spelled as :attr:`CallReading.chain` spells a route --
    read as a read site's routes are (:attr:`CallReading.not_run`), on through a part of a caller's parameter
    (:meth:`Calls.routes`' *parts*), and with them each route ruled out at one of its calls, which never enters *func*
    (:func:`_route_ruled_out`).  ``getTaskWithID_JEDI``'s ``lockedBy=:newLockedBy`` under ``if lockTask:`` runs on no
    route handing ``lockTask`` the default ``False``.  A route not listed may run the arm: one whose constants decide
    nothing, and one the routes do not reach (:meth:`Calls.routes`' stops)."""
    found: list[list[list[str]]] = [[] for _ in arms]
    if not arms:
        return found
    tested = _flag_parameters(func)
    statements: dict[int, list[ast.stmt]] = {}
    for node in walk(func):
        if isinstance(node, ast.stmt) and enclosing_function(node) is func:
            statements.setdefault(node.lineno, []).append(node)
    owned = calls.types.method_class(file, func)
    target = Target(file, func, owned[1] if owned else None)
    routes, _stops = calls.routes(target, parts=True)
    for route in routes:
        shut = _route_ruled_out(calls, route) >= 0
        constants = _route_constants(calls, target, route.sites, tested) if tested and not shut else {}
        if not constants and not shut:
            continue
        for at, lines in enumerate(arms):
            written = [statement for line in lines for statement in statements.get(line, ())]
            if written and (shut or all(pathcond.ruled_out_by(statement, func, constants) for statement in written)):
                found[at].append(list(route.chain))
    return found


def _module_of(node: ast.AST) -> Optional[ast.Module]:
    while getattr(node, "parent", None) is not None:
        node = node.parent  # type: ignore[attr-defined]
    return node if isinstance(node, ast.Module) else None


def corpus_calls(
    modules: list[SourceModule], roots: Optional[dict[str, Path]], recorded: Optional[Recorded] = None
) -> Optional[Calls]:
    """The corpus's calls, read over the build's own trees; ``None`` without *roots*.

    The trees are the modules' so that a caller :meth:`Calls.callers` finds is
    a function the build has already parsed and attached parents to.
    *recorded* is the instance's record, where the build has one (:func:`~bamboo.codemap.calls.read_recorded`).
    """
    if not roots:
        return None
    walked = {}
    for module in modules:
        attach_parents(module.tree)
        walked[module.rel_path] = (module.blob_sha, module.tree)
    return Calls(Types(roots, walked, recorded))


def read_side(
    modules: list[SourceModule],
    attributor: SpecAttributor,
    calls: Optional[Calls] = None,
    attributes: Optional[Callable[[str, ast.AST, ast.Attribute], Optional[list[str]]]] = None,
) -> ReadSide:
    """Return what the corpus's statements ask for: which values, and whose rows.

    **The rows are half of it, and the half the map had nowhere to put.**  A
    vocabulary of ``(spec class, attribute)`` pairs can only say something
    about a column, so a query selecting a task's jobs on the join key alone
    -- ``SELECT PandaID FROM jobsActive4 WHERE jediTaskID=:jediTaskID`` --
    named no promoted subject and read as observing nothing.  It observes jobs.
    The class was already being computed here and dropped whenever no predicate
    landed on a promoted attribute.

    Verbs are kept apart.  A function that selects a task's jobs and one that
    updates them make different claims, and pooling them is the same
    conflation that let an ``UPDATE ... WHERE`` be reported as a query that
    selects on a value.

    The same statements read the other way.  A write says what a value becomes;
    a predicate says which rows were asked for, and only both together make a
    state machine out of a pile of writes -- a status nothing ever selects on
    is a status nothing ever moves a task out of, which is the shape of "stuck"
    that no branch table can show.

    **The asking function is kept, not only the value.**  It is in hand here --
    the walk is over functions -- and dropping it left "something selects
    ``finishing``" as the whole answer when exactly one query does, which is
    the difference between a fact and a direction to look in.  Measured over
    the corpus: 134 ``(subject, value)`` pairs have a named reader and 69 of
    them have exactly one.  Downstream, ``FollowUp`` had been pooling triggers
    over the subject's *writers* as a stand-in for the reader's -- an
    approximation its own docstring had to name.

    Attributed exactly like a write, so ``JediTaskSpec.status`` means the same
    thing on both sides and the two can be compared at all.

    **Bound values are settled the same way the write side settles them.**  Both
    sides read the same declared mappings, and taking only a literal here left
    the read side blind to every status a command passes through:
    ``varMap[":status"] = taskStatusMap["doing"]`` is the orphan-rescue query in
    ``getTasksToExecCommand_JEDI``, and without it ``aborting``, ``finishing``,
    ``toretry``, ``toincexec`` and ``toreassign`` all looked like values no
    query ever asks for -- that is, like states a task can enter and never
    leave.  The write side already resolved the same mapping through the other
    spelling, so the two slices were disagreeing about one fact.

    That mapping's ``dummy`` sentinel comes along with them, and the loop
    skips it (``if varMap[":status"] in ["dummy", "paused"]: continue``) before
    the statement runs.  Left in rather than modelled: the guard is a
    ``continue`` above the execution, which is not the dominating-``if`` shape
    the path conditions read, and building that for one site would be a
    mechanism for one site.  It costs nothing measurable here: ``dummy`` was
    not among the values reported as written-but-unselected for this subject,
    so nothing is hidden by it.
    """
    # *attributes*: what an object's attribute holds by the way the object is made -- a factory's plugin's stamped
    # vo and label (:func:`~bamboo.codemap.panda.recognizers.factories.stamped_reader`).
    handed = values.handed(values.resolver(sql._CALLS), calls, attributes)
    # Every caller of a parameter is read now, however many: how long that
    # takes, and the function with the most routes, go to the build's report.
    watch: dict[str, object] = {"settle_seconds": 0.0, "most_routes": ("", 0)}

    def settle(expression, func, file):
        started = time.perf_counter()
        try:
            return handed(expression, func, file)
        finally:
            watch["settle_seconds"] += time.perf_counter() - started  # type: ignore[operator]

    found: dict[str, dict[str, ValueUse]] = {}
    rows: dict[str, EntityUse] = {}
    unreadable: dict[str, int] = {}
    joins: dict[str, set[frozenset[str]]] = {}

    statements: dict[tuple[str, int], ReadStatement] = {}
    # The route of calls the read side is reading a function as, while it
    # reads one (``place_routes``): its chain, and what it hands the
    # function's parameters.
    routing: dict[str, Any] = {"chain": None, "into": frozenset(), "func": None, "handed": None}
    # What every run of a statement so far passes over, by (owner, line) --
    # kept for runs that file nothing too, since a run that refuses nothing
    # is the run that returns the row.
    refused: dict[tuple[str, int], set[tuple[str, str]]] = {}
    # And what every run so far restricts, the same way.
    restricted: dict[tuple[str, int], dict[str, set[str]]] = {}
    # Each route recorded as reading as the statement, with what it read:
    # checked against the statement's own fields once they are final.
    as_statement: list[tuple[tuple[str, int], tuple[str, ...], CallReading]] = []

    def record(
        subject: str,
        value: str,
        owner: str,
        verb: str,
        at: Optional[ReadStatement] = None,
    ) -> None:
        use = found.setdefault(subject, {}).setdefault(value, ValueUse(set(), set()))
        (use.selected_by if verb == "read" else use.updated_by).add(owner)
        if verb != "read" or at is None:
            return
        # Filed against the statement as well as the function, and only kept
        # when a pair actually lands: a run whose predicates name no subject
        # is not somewhere to send a reader, so it gets no row.
        kept = statements.setdefault((at.owner, at.line), at)
        kept.selects.add((subject, value))
        # Unioned across the variants, not taken from whichever recorded
        # first.  ``conditions`` is deliberately *not* unioned -- see
        # ``place_conditions``, where a union reads as a conjunction and
        # over-states what the row must be -- but a stop is not a requirement:
        # it says the reader could not follow a fragment, and a fragment one
        # variant could not follow is one the statement has.  Keeping the
        # first variant's left ``lockJobsForReassign`` unmarked, because the
        # two-column variant with no ``WHERE`` at all recorded before the one
        # carrying ``jobStatus IN ({})``.
        if at is not kept and at.unresolved:
            statements[(at.owner, at.line)] = kept._replace(
                unresolved=tuple(sorted(set(kept.unresolved) | set(at.unresolved)))
            )

    def exclude(subject: str, value: str, at: ReadStatement) -> None:
        """File a value the statement passes over.  Not a use of the value:
        ``status<>'done'`` is no reader of ``done`` rows."""
        kept = statements.setdefault((at.owner, at.line), at)
        kept.excludes.add((subject, value))

    def consult(subject: str, value: str, at: ReadStatement) -> None:
        """File a value a subquery of the statement checks rows by.  Not a use
        of the value either: ``EXISTS (... jobStatus=:st_merging)`` asks whether
        a merging job exists and hands none of them on."""
        statements.setdefault((at.owner, at.line), at).consults.add((subject, value))

    def bound(func, run, key: str, file: str) -> list[str]:
        return [value for value, _site in bound_sites(func, run, key, file)]

    def file_run(func, run, at: ReadStatement, read_tables: set[str], file: str) -> None:
        """Onto the record kept for *run*'s line: *at*'s stops, and the tables, orders and limits *run* reads.

        Every run of the line, the ones whose predicates file no pair too: the
        run of ``get_job_statistics_per_site_label_resource``'s loop over four
        statements that has no ``WHERE`` still reads ``jobsDefined4``.
        """
        site = (at.owner, at.line)
        kept = statements[site]
        if kept is not at and at.unresolved:
            kept = kept._replace(unresolved=tuple(sorted(set(kept.unresolved) | set(at.unresolved))))
            statements[site] = kept
        kept.tables.update(read_tables)
        if kept.joins is not None:
            kept.joins.update(
                (
                    f"{one.table}.{one.column}",
                    f"{one.other_table}.{one.other_column}",
                    one.source,
                    one.other_source,
                    _spec_attr(attributor, one.table, one.column),
                    _spec_attr(attributor, one.other_table, one.other_column),
                )
                for one in sqltext.equalities(run.reading)
            )
        orders, limits = sqltext.ordering(run.reading)
        kept.order_by.update(orders)
        for bound_to, strict in limits:
            values_of = bound(func, run, bound_to, file) if bound_to.startswith(":") else [bound_to]
            kept.limits.update(f"{'<' if strict else '<='} {value}" for value in values_of or [bound_to])

    # What each run's bind is filled with, every route's values with the
    # calls they came through: a route only keeps some of them, and reading
    # them again for each of a function's routes is the cost of reading
    # routes at all.  The run is kept beside its values so that its ``id``
    # is not another run's while this read lasts.
    settled: dict[tuple[int, str, str], tuple[object, list[tuple[ast.stmt, values.Handed]]]] = {}

    def bound_sites(func, run, key: str, file: str) -> list[tuple[str, ast.stmt]]:
        """The values *key* is filled with for *run*, each with the statement putting it there -- on the route being read, if one is.

        Read as every run any call makes, none where a call's value is not
        known (:attr:`values.Handed.unknown`): the rest are not every value
        the bind is filled with.  On a route, what the route's calls handed,
        and none the same way where one of them is not known:
        ``prepareTasksToBeFinished_JEDI`` fills ``:prodSourceLabel`` with the
        label handed or else ``'managed'``, and a route handing a label read
        at run time is no route restricting the rows to ``'managed'``.  A write
        the reading settles to no value is one not known the same way, on
        every route: ``getOutputFiles_JEDI`` binds ``:type1`` to ``'output'``
        and then, under its flags, to ``'trn_' + varMap[':type1']`` and the
        like, and its rows are not ``output`` ones alone.
        """
        held = settled.get((id(run), key, file))
        if held is None or held[0] is not run:
            found: list[tuple[ast.stmt, values.Handed]] = []
            binds = sql.bound_values(func, run.varmap or "", key, run.window, across=True, at=run)
            if not run.varmap:
                binds = binds + sql.inline_binds(run.call, key)
            for bind in binds:
                # Read where the value is written: one a call handed the varmap
                # sits in the callee, an imported ``IN`` list at the top of
                # another module, and their names are theirs.
                where = enclosing_function(bind.value) or _module_of(bind.value) or func
                at_file = file
                if where is not func and calls is not None:
                    at_file = calls.types.file_of(where) or file
                found.extend((bind.site, one) for one in settle(bind.value, where, at_file) or [_UNSETTLED])
            held = settled[(id(run), key, file)] = (run, found)
        chain = routing["chain"]
        if chain is None:
            if any(one.unknown for _site, one in held[1]):
                return []
            return [(one.value, site) for site, one in held[1]]
        on_route = [(site, one) for site, one in held[1] if _on_route(one.via, chain, routing["into"], one.missed)]
        if any(one.unknown for _site, one in on_route):
            return []
        return [(one.value, site) for site, one in on_route]

    def tree_of(func, run, file: str, twin: "sqltext.Twin") -> ConditionNode:
        """*twin* with each value its terms compare with read off *run*: :attr:`ReadSiteNode.condition_trees`."""
        if twin.node != "test":
            return ConditionNode(node=twin.node, items=[tree_of(func, run, file, one) for one in twin.items])
        test = twin.test
        if test is None or test.kind == "other":
            if test is None:
                return ConditionNode(node="other")
            return ConditionNode(node="other", text=test.text, rows=rows_of(func, run, file, test.rows))
        found: list[ConditionValue] = []
        settled = True
        for side in test.sides:
            for value in side_values(func, run, file, side, test.kind == "compare"):
                settled = settled and not (value.needs or value.said or value.kind == "other")
                if value not in found:
                    found.append(value)
        return ConditionNode(
            node=test.kind,
            text=test.text,
            subject=_column_subject(attributor, test.table, test.column),
            op=test.op,
            values=found,
            settled=settled,
        )

    def subject_of(column: tuple[str, str]) -> str:
        return _column_subject(attributor, *column) if column[0] else ""

    def rows_of(func, run, file: str, rows: Optional["sqltext.Rows"]) -> Optional[RowsTerm]:
        """*rows* with its subjects named and its tree's values read off *run*: :attr:`ConditionNode.rows`."""
        if rows is None:
            return None
        return RowsTerm(
            op=rows.op,
            tables=list(rows.tables),
            correlated=[f"{subject_of(inner)}={subject_of(outer)}" for inner, outer in rows.correlated],
            subject=subject_of(rows.column),
            selected=subject_of(rows.selected),
            tree=tree_of(func, run, file, rows.tree) if rows.tree is not None else None,
        )

    def side_values(func, run, file: str, side: "sqltext.Side", amount: bool) -> list[ConditionValue]:
        """What one side of a term holds on *run*: one value per way a run fills it.

        *amount*: a ``<``/``>`` comparison, whose bind is read as an amount
        (:func:`values.stated`, through the writes reaching it); an ``=`` or
        ``IN`` reads its bind's values as ``selects`` does.
        """
        if side.kind == "constant":
            return [ConditionValue(kind="constant", text=side.text, constant=side.constant)]
        if side.kind == "column":
            return [ConditionValue(kind="column", text=side.text, subject=_column_subject(attributor, side.table, side.column))]
        if side.kind == "other":
            return [
                ConditionValue(
                    kind="other",
                    text=side.text,
                    said=side.text,
                    rows=rows_of(func, run, file, side.rows),
                    columns=[subject_of(column) for column in side.columns],
                )
            ]
        if side.kind == "clock" and not side.binds:
            return [ConditionValue(kind="clock", text=side.text, base=side.clock, offset_seconds=side.offset_seconds)]
        key = side.binds[0]
        if side.kind == "bind" and not amount:
            settled_values = bound(func, run, key, file)
            if not settled_values:
                return [ConditionValue(kind="bind", text=side.text, said=f"nothing in the map settles {key}")]
            return [ConditionValue(kind="bind", text=side.text, constant=value) for value in settled_values]
        binds = sql.bound_values(func, run.varmap or "", key, run.window, across=True, at=run)
        if not run.varmap:
            binds = binds + sql.inline_binds(run.call, key)
        if not binds:
            return [ConditionValue(kind=side.kind, text=side.text, base=side.clock, scale_seconds=side.scale_seconds,
                                   said=f"nothing in the map fills {key}")]
        found: list[ConditionValue] = []
        for bind in binds:
            where = enclosing_function(bind.value) or func
            handed = routing["handed"] if where is routing["func"] else None
            value = values.stated(bind.value, where, bind.site, handed=handed)
            if side.kind == "clock":
                found.append(_clock_amount(side, value))
            else:
                found.append(_bind_amount(side, value))
        return found

    def reading_of(func, run, file: str) -> _CallReading:
        """What one run reads and asks by -- what a call site can narrow."""
        reading = _CallReading({table for verb, table in _table_verbs(run.reading) if verb == "read"})
        # The same terms the statement's own fields are filled from, read the
        # same way, or a call site would differ from the statement by the
        # reading alone.
        for term in sqltext.terms(run.reading).terms:
            if term.verb != "read" or term.scope not in (sqltext.ROW, sqltext.CONSULT):
                continue
            subject = _term_subject(attributor, term)
            if term.scope == sqltext.CONSULT:
                if not term.excluding:
                    for key in term.binds:
                        reading.consults.update((subject, value) for value in bound(func, run, key, file))
                    reading.consults.update((subject, value) for value in term.literals)
                continue
            into = reading.excludes if term.excluding else reading.selects
            unsaid = term.undecided
            for key in term.binds:
                values_of = bound(func, run, key, file)
                unsaid = unsaid or not values_of
                into.update((subject, value) for value in values_of)
            into.update((subject, value) for value in term.literals)
            if term.excluding and unsaid:
                into.add((subject, "{}"))
        return reading

    def run_refuses(func, run, file: str, ways) -> Optional[set[tuple[str, str]]]:
        """What no row of *run* holds, however it was built; ``None`` where nothing is read.

        *ways* is :func:`_outright_terms` of *run*, read once for this and
        :func:`run_restricts`: reading the builds is the expensive half.

        Narrower than ``excludes``, which files every value a term names: here
        only what every row of every branch is without, and only a value the
        run settles -- ``jobStatus<>:jobStatus`` bound to ``dummy`` on one path
        and ``running`` on another passes over neither on every run.  An
        ``IN`` list the function states is the exception (:func:`stated_list`):
        all its members are passed over at once.
        """
        refuses_here: Optional[set[tuple[str, str]]] = None
        lists = {one.bind for one in sql.in_lists(func).values()}
        for alternative in ways:
            passed_over: set[tuple[str, str]] = set()
            for term in alternative:
                if not term.excluding or term.verb != "read" or term.scope != sqltext.ROW:
                    continue
                subject = _term_subject(attributor, term)
                for key in term.binds:
                    members = stated_list(func, run, key, file) if key in lists else None
                    if members:
                        passed_over.update((subject, value) for value in members)
                        continue
                    values_of = bound(func, run, key, file)
                    if len(set(values_of)) == 1:
                        passed_over.add((subject, values_of[0]))
                passed_over.update((subject, value) for value in term.literals)
            refuses_here = passed_over if refuses_here is None else refuses_here & passed_over
        return refuses_here

    def run_restricts(func, run, file: str, ways) -> Optional[dict[str, set[str]]]:
        """``{subject: values}`` every row of *run* holds one of, however it was built; ``None`` where nothing is read.

        The ``selects`` counterpart of :func:`run_refuses`: a subject counts
        where every way a row comes back, in every build, asks it for values
        outright (:attr:`sqltext.Term.decided`), and its values are all of
        theirs -- a row holding none of them comes back from no way.  Read as
        ``selects`` reads them, so they are some of its pairs.  A subject one
        of whose deciding terms has a bind nothing here fills is dropped from
        that way: the row may hold the value no one could name.
        """
        restricts_here: Optional[dict[str, set[str]]] = None
        for alternative in ways:
            asked: dict[str, set[str]] = {}
            unnamed: set[str] = set()
            for term in alternative:
                if term.excluding or term.verb != "read" or term.scope != sqltext.ROW:
                    continue
                subject = _term_subject(attributor, term)
                values_of = set(term.literals)
                for key in term.binds:
                    filled = bound(func, run, key, file)
                    if not filled:
                        unnamed.add(subject)
                    values_of.update(filled)
                asked.setdefault(subject, set()).update(values_of)
            for subject in unnamed:
                asked.pop(subject, None)
            restricts_here = asked if restricts_here is None else _restricted_both(restricts_here, asked)
        return restricts_here

    def stated_list(func, run, key: str, file: str) -> Optional[list[str]]:
        """The members of the ``IN`` list bound to *key*, where every run holds all of them.

        ``get_task_ids_with_dataset_attributes`` asks ``tabT.status NOT IN
        ({task_var_names_str})`` of ``JediTaskSpec.statusToRejectExtChange()``:
        one placeholder for ten values, every one passed over on each run.
        That holds only for a list the function states -- one assignment, of
        a literal, a declaration or a name written once -- and not for one a
        caller hands, where different calls hand different lists and the
        union is no run's.
        """
        binds = sql.bound_values(func, run.varmap or "", key, run.window, across=True, at=run)
        if len(binds) != 1:
            return None
        value = binds[0].value
        where = enclosing_function(value) or _module_of(value) or func
        if isinstance(value, ast.Name):
            written = [
                node
                for node in walk(where)
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                and any(
                    isinstance(target, ast.Name) and target.id == value.id
                    for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                )
            ]
            if len(written) != 1 or isinstance(written[0], ast.AugAssign):
                return None
        at_file = file
        if where is not func and calls is not None:
            at_file = calls.types.file_of(where) or file
        handed = settle(value, where, at_file)
        if not handed or any(one.via or one.unknown for one in handed):
            return None
        return [one.value for one in handed]

    def place_routes(func, owner: str, file: str, executions: list) -> None:
        """Say, per statement, what it reads on each route of calls into *func* -- :class:`CallReading`.

        The statement's own reading is every run any call can make.  A route
        runs fewer: ``TaskCommando.py:143`` calls ``getPandaIDsWithTask_JEDI
        (jediTaskID, True)``, and under ``onlyActive`` the loop reads two
        tables, not four; ``copyArchive`` hands ``lockJobsForReassign`` a
        status list of its own at each of four calls.  Each route is read as
        the statement is -- the same functions, with the route's constants
        deciding what runs (:func:`sql.at_call`) and its values in the binds
        -- and compared with the statement's reading read the same way,
        field by field off :class:`CallReading`: equal, it says so and
        carries nothing; otherwise it carries every field.
        """
        lines = sorted({run.call.lineno for run in executions if (owner, run.call.lineno) in statements})
        if calls is None or not lines:
            return
        owned = calls.types.method_class(file, func)
        target = Target(file, func, owned[1] if owned else None)
        found, stops = calls.routes(target, parts=True)
        if len(found) > watch["most_routes"][1]:  # type: ignore[index]
            watch["most_routes"] = (owner, len(found))
        into = frozenset(f"{site.file}:{site.call.lineno}" for site in calls.callers(target))
        tested = _flag_parameters(func)
        own = route_reading(func, file)
        records: dict[int, list[CallReading]] = {line: [] for line in lines}
        hops = _part_hops(calls, target, found)
        # Per line, whether each route is out by what lies on the function's side of its first part hop.
        near: dict[int, list[bool]] = {line: [] for line in lines}
        for route, hop in zip(found, hops, strict=True):
            constants = _route_constants(calls, target, route.sites, tested)
            stamped = _route_stamped(calls, target, route.sites, tested - constants.keys(), attributes)
            named = {name: repr(value) for name, value in constants.items()}
            opened = [f"{site.file}:{site.call.lineno} -- {why}" for site in route.sites if (why := calls.opened(site))]
            shut = _route_ruled_out(calls, route)
            if shut >= 0:
                # The route never enters the function: no statement of it runs there, nothing to read.
                for line in lines:
                    records[line].append(
                        CallReading(
                            chain=list(route.chain),
                            constants=named,
                            stamped=stamped,
                            not_run=True,
                            open=opened,
                            ruled_out_at=_call_at(route.sites[shut]),
                        )
                    )
                    near[line].append(shut < hop)
                continue
            routing.update(chain=route.chain, into=into, func=func, handed=_route_handed(target, route.sites, calls))
            try:
                if stamped:
                    # One reading per stamped value, each a constant the way a call's is, joined: the value is
                    # one of them on each run.
                    readings = []
                    for combination in _combinations(stamped):
                        with sql.at_call(func, {**constants, **combination}):
                            readings.append(route_reading(func, file))
                    here = _joined_readings(readings)
                elif constants:
                    with sql.at_call(func, constants):
                        here = route_reading(func, file)
                else:
                    here = route_reading(func, file)
            finally:
                routing.update(chain=None, into=frozenset(), func=None, handed=None)
            for line in lines:
                near[line].append(line not in here)
                if line not in here:
                    records[line].append(
                        CallReading(chain=list(route.chain), constants=named, stamped=stamped, not_run=True, open=opened)
                    )
                    continue
                read = here[line].model_copy(
                    update={"chain": list(route.chain), "constants": named, "stamped": stamped, "open": opened}
                )
                if _reads_alike(read, own.get(line)):
                    as_statement.append(((owner, line), tuple(route.chain), read))
                    read = CallReading(
                        chain=list(route.chain), constants=named, stamped=stamped, as_statement=True, open=opened
                    )
                records[line].append(read)
        whole = calls.routes(target)[1]
        beyond: dict[tuple[str, ...], list[str]] = {}
        for line in lines:
            kept = statements[(owner, line)]
            counted = _stops_counted(calls, found, hops, near[line], whole, beyond)
            statements[(owner, line)] = kept._replace(
                call_readings=tuple(records[line]), callers_complete=not counted, callers_stop=tuple(stops)
            )

    def route_reading(func, file: str) -> dict[int, CallReading]:
        """What each statement of *func* reads, per line, as the read side is reading it now -- a route's or every run's."""
        per_line: dict[int, _CallReading] = {}
        variants: dict[int, list] = {}
        refuses_at: dict[int, set[tuple[str, str]]] = {}
        restricts_at: dict[int, dict[str, set[str]]] = {}
        for run in _read_runs(func):
            line = run.call.lineno
            per_line.setdefault(line, _CallReading(set())).add(reading_of(func, run, file))
            if all(run.sql != other.sql for other in variants.setdefault(line, [])):
                variants[line].append(run)
            ways = _outright_terms(func, run)
            here = run_refuses(func, run, file, ways) or set()
            refuses_at[line] = refuses_at[line] & here if line in refuses_at else here
            asked = run_restricts(func, run, file, ways) or {}
            restricts_at[line] = _restricted_both(restricts_at[line], asked) if line in restricts_at else asked
        readings: dict[int, CallReading] = {}
        for line, one in per_line.items():
            folded = _folded(func, line, variants[line], lambda run, twin: tree_of(func, run, file, twin))
            readings[line] = CallReading(
                chain=[],
                tables=sorted(one.tables),
                selects=sorted(f"{subject}={value}" for subject, value in one.selects),
                excludes=sorted(f"{subject}={value}" for subject, value in one.excludes),
                consults=sorted(f"{subject}={value}" for subject, value in one.consults),
                refuses=sorted(f"{subject}={value}" for subject, value in refuses_at[line]),
                restricts=sorted(f"{subject}={value}" for subject, value in _restricted_pairs(restricts_at[line])),
                condition_trees=sorted(
                    (ConditionReading(entry=entry, tree=tree) for entry, tree in folded if tree is not None),
                    key=lambda reading: reading.entry,
                ),
            )
        return readings

    def touch(table: str, owner: str, verb: str) -> None:
        use = rows.setdefault(table.lower(), EntityUse(set(), set(), set(), set(), set()))
        use.tables.add(table)
        getattr(use, f"{verb}_by").add(owner)

    def place_orders(func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str, file: str, executions: list) -> None:
        """Say, per statement, what builds each blanked item of its ``ORDER BY`` -- :class:`OrderHole`.

        The item's hole is the evaluator's (:attr:`sql.Execution.holes`): a
        part a loop of unknown length appends keeps the loop and what one
        pass appends.  The template, written in once, says which columns the
        item ranks by; the members' order is the loop's, computed at run time.
        """

        def file_of(one: ast.AST) -> str:
            return (calls.types.file_of(one) if calls is not None else None) or file

        def said(
            run: sql.Execution, order: str, index: int, item, templates: list[str], loops: list, where, reading: str
        ) -> OrderHole:
            # The columns the template adds to the order: read with the loop's passes in the hole
            # (:func:`sql.reading_text`).
            before = set(sqltext.order_owners(run.sql))
            owners = sqltext.order_owners(reading)
            subjects = sorted({_column_subject(attributor, table, column) for table, column in owners if (table, column) not in before})
            return OrderHole(
                order=order,
                item=index,
                subjects=subjects,
                templates=templates,
                computed_at="; ".join(_loop_said(loop, where, file_of(where)) for loop in loops),
            )

        for run in executions:
            kept = statements.get((owner, run.call.lineno))
            if kept is None or not any("{}" in order for order in kept.order_by):
                continue
            found = list(kept.order_holes)
            # The hole is the evaluator's: a loop of unknown length's part keeps the loop and what one
            # pass appends (``sqleval.HoleAt.repeats``).  Its holes are the text's ``{}`` in order.
            if len(run.holes) != run.sql.count("{}"):
                continue
            squeezed = _squeezed(run.sql)
            for order in kept.order_by:
                start = squeezed.find(_squeezed(f"ORDER BY {order}"))
                if "{}" not in order or start < 0:
                    continue
                at = squeezed.count("{}", 0, start)
                for index, item in enumerate(sqltext.order_items(order)):
                    held = run.holes[at] if item.blanked and at < len(run.holes) else None
                    at += item.expression.count("{}")
                    hole = held[1] if held is not None else None
                    if hole is None or not hole.repeats:
                        continue
                    where = enclosing_function(hole.stmt) or func
                    hole_read = said(
                        run, order, index, item, list(hole.repeats), [hole.stmt], where, sql.reading_text(run.sql, (held,))
                    )
                    if hole_read not in found:
                        found.append(hole_read)
            statements[(owner, run.call.lineno)] = kept._replace(order_holes=tuple(found))

    def place_prints(func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str, executions: list) -> None:
        """Say, per statement, which logging calls print its text and the map it runs with: :func:`_printed_by`."""
        for run in executions:
            kept = statements.get((owner, run.call.lineno))
            if kept is None:
                continue
            found = [one for one in _printed_by(func, run) if one not in kept.printed_by]
            if found:
                statements[(owner, run.call.lineno)] = kept._replace(printed_by=(*kept.printed_by, *found))

    def place_conditions(
        func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str, file: str, executions: list
    ) -> None:
        """Say what each of *func*'s statements requires of a row besides the value.

        A branchy statement is emitted as several variants at one ``execute``,
        and exactly one of them ran.  Unioning their terms -- which is what
        ``selects`` does, and what this did first -- reads as a conjunction and
        so **over-states** the requirement: 24 of the corpus's statements have
        variants that disagree, over 66 terms, and a reader ruling a row out
        against a term the text that ran never carried is the failure this
        field exists to prevent.  So the variants are folded as what they are,
        a disjunction -- :func:`_folded`, which a call site's reading folds by
        too.
        """
        runs: dict[int, list] = {}
        for run in executions:
            seen_text = runs.setdefault(run.call.lineno, [])
            if all(run.sql != other.sql for other in seen_text):
                seen_text.append(run)
        for line, variants in runs.items():
            kept = statements.get((owner, line))
            if kept is None:
                continue
            folded = _folded(func, line, variants, lambda run, twin: tree_of(func, run, file, twin))
            kept.conditions.extend(entry for entry, _tree in folded)
            statements[(owner, line)] = kept._replace(
                condition_trees=(
                    *kept.condition_trees,
                    *(ConditionReading(entry=entry, tree=tree) for entry, tree in folded if tree is not None),
                )
            )

    def place_added_under(
        func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str, file: str, executions: list
    ) -> None:
        """Say, per statement, which terms of its fields some builds of it do not hold, and what adds each.

        A build is one variant of the statement with what some paths append
        cut out (:func:`_run_builds`), through every name its text passed
        through.  A term every build holds is not said; one some build lacks
        is, with each fragment that carries it and the tests above that
        fragment (:func:`_place`).  ``selects`` and ``excludes`` are compared
        pair by pair, so that a pair one build asks in an ``IN`` list and
        another in a plain ``=`` is in both.

        **Each variant is read on its own, the values in its binds too.**
        ``construct_where_clause``'s branches reuse their bind names --
        ``:prodSourceLabel2`` is ``panda`` under ``prod_source_label ==
        "user"`` and ``test`` under ``"managed"`` -- and a varmap is read by
        key, not by path.  Read across variants, every branch asked for every
        label, so ``panda`` was in every build and read as required, and a
        term was placed at every fragment naming its binds.  So a value counts
        in a variant only where the statement putting it into the bind can run
        with what the variant appends (:func:`_meets`), and a term is looked
        for among that variant's own fragments, where a bind is in one place.
        """
        runs: dict[int, list] = {}
        for run in executions:
            held = runs.setdefault(run.call.lineno, [])
            if all(run.sql != other.sql for other in held):
                held.append(run)
        for line, variants in runs.items():
            kept = statements.get((owner, line))
            if kept is not None:
                added, read_trees = terms_added(func, file, line, variants, kept)
                entries_held = {one.entry for one in kept.condition_trees}
                statements[(owner, line)] = kept._replace(
                    added_under=added,
                    condition_trees=(*kept.condition_trees, *(one for one in read_trees if one.entry not in entries_held)),
                )

    def terms_added(
        func: ast.FunctionDef | ast.AsyncFunctionDef, file: str, line: int, variants: list, kept: ReadStatement
    ) -> tuple[tuple[AddedTerm, ...], tuple[ConditionReading, ...]]:
        """:func:`place_added_under` for the statement *variants* run at *line*, and each added conditions term's tree."""

        def file_of(one: ast.AST) -> str:
            return (calls.types.file_of(one) if calls is not None else None) or file

        def identity(term) -> tuple:
            return (term.table.lower(), term.column.lower(), term.excluding, term.binds, term.literals)

        def plain(condition) -> str:
            return _SEEDED.sub(r"\1", _render_condition(condition, {}))

        filled: dict[tuple[int, str], list[tuple[str, ast.stmt]]] = {}
        row_terms: dict[int, list] = {}
        orders: dict[int, list[str]] = {}
        # ``(plain, binds)`` per run, and each plain spelling as ``conditions`` seeds it.
        own_conditions: dict[int, list[tuple[str, tuple[str, ...]]]] = {}
        spelled: dict[tuple[str, str], str] = {}
        # Each conditions term's tree, the runs holding it merged.
        trees: dict[tuple[str, str], Optional[ConditionNode]] = {}
        # ``(spelling, plain, binds)`` of each term the run's ``WHERE`` ``AND``\ s
        # together -- what a pair enters the statement in (:func:`sqltext.conjoined`).
        conjuncts: dict[int, list[tuple[str, str, tuple[str, ...]]]] = {}
        # Where each conditions term, order and row term is in a run's statement
        # (``run.pieces``): each place it is read off, as stretches.
        located: dict[int, list[tuple[str, Any, tuple[tuple[tuple[int, int], ...], ...]]]] = {}
        for run in variants:
            try:
                whole = sqltext.terms(run.reading).terms
                whole_at = sqltext.term_spans(run.reading)
            except Exception:  # noqa: BLE001 -- a text sqlglot will not scope is read as nothing
                whole, whole_at = (), ()
            row_terms[id(run)] = [term for term in whole if term.verb == "read" and term.scope == sqltext.ROW]
            orders[id(run)] = sqltext.ordering(run.reading)[0]
            found = sqltext.conditions(run.reading)
            seeds = _condition_seeds(func, run, line, found)
            own_conditions[id(run)] = [(plain(one), tuple(dict.fromkeys(one.binds))) for one in found]
            for one, twin in zip(found, sqltext.condition_twins(run.reading), strict=True):
                spelled.setdefault(("conditions", plain(one)), _render_condition(one, seeds))
                key = ("conditions", plain(one))
                trees[key] = _merged_tree(trees.get(key), tree_of(func, run, file, twin))
            joined = sqltext.conjoined(run.reading)
            seeds = _condition_seeds(func, run, line, joined)
            conjuncts[id(run)] = [
                (_render_condition(one, seeds), plain(one), tuple(dict.fromkeys(one.binds))) for one in joined
            ]
            found_at = sqltext.condition_spans(run.reading)
            orders_at = sqltext.ordering_spans(run.reading)
            located[id(run)] = (
                [("conditions", plain(one), at) for one, at in zip(found, found_at, strict=True)]
                + [("order_by", order, at) for order, at in zip(orders[id(run)], orders_at, strict=True)]
                + [
                    ("term", term, ((at,),))
                    for term, at in zip(whole, whole_at, strict=True)
                    if term.verb == "read" and term.scope == sqltext.ROW
                ]
            )

        def values(run, key: str, along: Optional[dict[int, list[ast.AST]]]) -> list[str]:
            """What *key* is filled with in a run passing *along*; every value where *along* is ``None``."""
            if (id(run), key) not in filled:
                filled[(id(run), key)] = bound_sites(func, run, key, file)
            return [value for value, site in filled[(id(run), key)] if along is None or _meets(site, along)]

        def pairs(run, term, along) -> list[tuple[tuple[str, str], tuple[str, ...], tuple[str, ...]]]:
            """``(pair, binds, words)``: what *term* asks for in a run passing *along*, and what in the text carries it."""
            subject = _term_subject(attributor, term)
            field = "excludes" if term.excluding else "selects"
            found: list[tuple[tuple[str, str], tuple[str, ...], tuple[str, ...]]] = [
                ((field, f"{subject}={value}"), (), (term.column, f"'{value}'")) for value in term.literals
            ]
            unsaid = term.undecided
            for key in term.binds:
                values_of = values(run, key, along)
                unsaid = unsaid or not values_of
                found.extend(((field, f"{subject}={value}"), (key,), ()) for value in values_of)
                if not term.excluding and not values_of:
                    # A key the read picks its rows by where no constant fills the bind; a field only where none does
                    # on any way (ReadSiteNode.keys, *fields* below).
                    found.append((("keys", subject), (key,), ()))
            if term.excluding and unsaid:
                found.append(((field, f"{subject}={{}}"), term.binds, (term.column,)))
            return found

        def holds(run, build: _Build) -> Optional[set[tuple[str, str]]]:
            """Every ``(field, term)`` each run of *build* has; ``None`` where its text will not read."""
            along = _along(node for leaf in build.leaves if leaf.kept for node in _trail(leaf))
            try:
                present = {identity(term) for term in sqltext.terms(build.text).terms}
                here = {("conditions", plain(one)) for one in sqltext.conditions(build.text)}
                here |= {("order_by", order) for order in sqltext.ordering(build.text)[0]}
            except Exception:  # noqa: BLE001 -- a build whose text cannot be read decides nothing
                return None
            for term in row_terms[id(run)]:
                if identity(term) in present:
                    here.update(pair for pair, _binds, _words in pairs(run, term, along))
            return here

        def within(run, binds: tuple[str, ...], words: tuple[str, ...]) -> str:
            """The term of *run*'s ``WHERE`` that holds a pair -- an ``OR`` with another column whole -- and nothing
            where none does: the fragment's own text can hold other terms' ``OR``\\ s."""
            return next(
                (
                    spelling
                    for spelling, text, holding in conjuncts[id(run)]
                    if (set(binds) <= set(holding) if binds else _names(text, (), words))
                ),
                "",
            )

        def at(
            run, build: _Build, along: Optional[dict[int, list[ast.AST]]]
        ) -> dict[tuple[str, str], list[tuple[list[_Leaf], str, Optional[bool]]]]:
            """``{(field, term): [(the fragments its text is made of, the term it enters in, whether that decides it)]}``.

            For a run the evaluator read (:attr:`sql.Execution.pieces`), off
            where each term is in the statement: every fragment its text
            overlaps is one the statement needs to hold it.  ``jobStatus IN
            ('activated', 'sent', 'starting')`` is a template's words around a
            list one branch writes, and asking which fragment's text names the
            term found neither.  What a loop's passes write, where the
            statement holds them as one repeated part (``getJobs``' ``(CASE {}
            ELSE {} END)``), is not: any number of passes holds the term, and
            it is placed by them only where they are all of it.
            """
            looped = {id(hole.stmt) for _at, hole in run.holes or () if hole.reason == sqleval.REPEATED}
            found: dict[tuple[str, str], list[tuple[list[_Leaf], str, Optional[bool]]]] = {}
            for kind, what, places_of in located[id(run)]:
                for spans in places_of:
                    leaves = [leaf for leaf in build.leaves if any(leaf.start < b and a < leaf.end for a, b in spans)]
                    leaves = [leaf for leaf in leaves if not _in_loop(leaf.node, looped)] or leaves
                    if not leaves:
                        continue
                    if kind == "conditions":
                        found.setdefault(("conditions", what), []).append((leaves, spelled[("conditions", what)], None))
                    elif kind == "order_by":
                        found.setdefault(("order_by", what), []).append((leaves, what, None))
                    else:
                        for pair, binds, words in pairs(run, what, along):
                            found.setdefault(pair, []).append((leaves, within(run, binds, words), what.decided))
            return found

        read = [
            (run, build, holds(run, build))
            for run in variants
            for build in _run_builds(func, run) or [_Build(run.sql, run.reading, [])]
        ]
        readable = [held for _run, _build, held in read if held is not None]
        if not readable:
            return (), ()
        every = set.intersection(*readable)
        some = set().union(*readable)
        fields = (
            [("selects", f"{subject}={value}") for subject, value in kept.selects]
            + [("excludes", f"{subject}={value}") for subject, value in kept.excludes]
            + list(spelled)
            + [("order_by", order) for order in kept.order_by]
            # The keys a build's terms hold; a bind map's (_read_keyed) no build's terms say, so they are not here.
            + [("keys", subject) for subject in sorted(kept.keys) if ("keys", subject) in some]
        )
        missing = sorted(set(fields) - every)
        places: dict[tuple[str, str], dict[tuple, TermPlace]] = {key: {} for key in missing}

        def hold(key: tuple[str, str], place: TermPlace, by_position: bool) -> None:
            # Placed by where the term is, one fragment names places with other tests too: what else of the term's
            # text a statement holds.  Placed by text, a fragment has its tests, and the first is kept.
            held = places[key].setdefault(
                (place.fragment, place.term, _tests_of(place) if by_position else ()), place
            )
            # Two terms of one place naming the pair: either one ruling it out is enough.
            if place.decides and not held.decides:
                held.decides = True

        for run, build, _held in read:
            kept_nodes = [node for leaf in build.leaves if leaf.kept for node in _trail(leaf)]
            for key, ways in at(run, build, _along(kept_nodes)).items():
                for leaves, term, decides in ways if key in places else ():
                    hold(key, _placed(leaves, term, file_of, decides), True)

        def argued(text: str, term: str) -> list[TermPlace]:
            """Where a value the ``execute`` formats into the statement is written as *text*, with the tests that choose it.

            ``sql_read_files.format(order_by_policy, ...)``: the order is no
            fragment of the statement, it is ``order_by_policy``, and each
            of its writes under an ``if`` -- ``"lumiBlockNr,lfn"``,
            ``"boundaryID"`` -- is a build of its own.  Run, the value is a
            fragment, but the statements read are one per text: three
            branches writing ``"fileID"`` are one statement, and the other
            two ways it gets in are found here.
            """
            found: dict[tuple[str, str], TermPlace] = {}
            for run in variants:
                if not run.call.args:
                    continue
                execute = _statement_of(run.call)
                for node in walk(run.call.args[0]):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
                        handed = [*node.args, *(one.value for one in node.keywords)]
                    elif isinstance(node, ast.JoinedStr):
                        handed = [one.value for one in node.values if isinstance(one, ast.FormattedValue)]
                    else:
                        continue
                    for name in handed:
                        if not isinstance(name, ast.Name):
                            continue
                        for value in reaching_definitions(func, name.id, execute):
                            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                                continue
                            if _squeezed(value.value) != _squeezed(text):
                                continue
                            leaf = _Leaf(0, 0, cast(ast.stmt, site_of(value)), (_Hop(func, run.call),))
                            place = _place(leaf, term, file_of)
                            if place.tests:
                                found.setdefault((place.fragment, place.term), place)
            return list(found.values())

        def named(key: tuple[str, str]) -> bool:
            """Whether a fragment appends *key*'s term with its values read across every branch."""
            return any(key in at(run, build, None) for run, build, _held in read)

        added: list[AddedTerm] = []
        for key in missing:
            field, said = key
            term = spelled.get(key, said)
            if field in ("order_by", "conditions"):
                for place in argued(said, term):
                    hold(key, place, True)
            chosen = [place for place in places[key].values() if place.tests]
            if chosen:
                added.append(AddedTerm(field=field, term=term, places=chosen))
            elif places[key]:
                added.append(
                    AddedTerm(
                        field=field,
                        term=term,
                        unplaced=(
                            "no test chooses it: the map reads several statements at this call, at "
                            + ", ".join(sorted({held[0] for held in places[key]}))
                        ),
                    )
                )
            elif named(key):
                added.append(
                    AddedTerm(
                        field=field,
                        term=term,
                        unplaced=(
                            "no build holds it: every statement putting the value into its bind "
                            "is on a branch the fragment naming the bind is not"
                        ),
                    )
                )
            elif field in ("order_by", "conditions") and (handed := argued(said, term)):
                added.append(AddedTerm(field=field, term=term, places=handed))
            else:
                added.append(AddedTerm(field=field, term=term, unplaced="the fragment appending it was not found"))
        read_trees = tuple(
            ConditionReading(entry=spelled[key], tree=cast(ConditionNode, trees[key]))
            for key in missing
            if key[0] == "conditions" and trees.get(key) is not None
        )
        return tuple(added), read_trees

    def place_regions(
        func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str, executions: list
    ) -> None:
        """Give each of *func*'s statements the stretch of it that it owns (:func:`sql.regions`).

        Every run of the function is laid out, not only the stored ones: the
        statement that ends a region may be one no read site was built from,
        and stopping at the next *stored* one would hand a reader the
        following query's logging as well.
        """
        for line, region in sql.regions(func, executions).items():
            kept = statements.get((owner, line))
            if kept is not None:
                statements[(owner, line)] = kept._replace(region=region, tail=sql.tail_of(func, line))

    def place_exits(func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str) -> None:
        """Give each statement the ways a row it asked for stops being followed.

        Two kinds, told apart by a prefix because they are different answers.
        A ``continue`` in the loop over the rows says *this row* was dropped
        here -- the request's own example, ``if int(id) in xmlIDs: continue``.
        A ``return`` under a test on the result says **nothing came back**,
        which is the answer when the query is not the thing that is wrong.

        Only the loop over *this statement's* rows, and only the exits taken
        in it.  Counting every loop inside the region instead files
        ``insertFilesForDataset_JEDI``'s 14 exits as "this row was skipped"
        when its query owns 363 lines and loops over its rows in 7 of them;
        counting by line range inside the right loop adds 19 more that belong
        to a loop nested in it, such as ``copyArchive@206``'s ``continue@245``
        about one of a job's files.

        The function's own exits are left out for the same reason the JOIN
        terms are left out of ``conditions``: an answer that names every error
        path in the function does not say where the row went.
        """
        for (own, line), kept in list(statements.items()):
            if own != owner or kept.region is None:
                continue
            _first, last = kept.region
            enclosing = _enclosing_loops(func)
            loops, names = _row_loops(func, line, last)
            spans = [(node.lineno, node.end_lineno or node.lineno) for node in loops]
            over_rows = {id(node) for node in loops}
            # Where the rows are worked through.  Kept as a field of its own
            # because it is not ``region``: a loop opened inside the region
            # runs to its own end, and for 64 of the corpus's 151 looping
            # statements that end is past where the next statement opens.
            handled = (
                (min(low for low, _ in spans), max(high for _, high in spans))
                if spans
                else None
            )
            found: set[str] = set()
            for node in walk(func):
                if not isinstance(node, _EXITS):
                    continue
                # The loop it is *taken in*, not the lines it falls between:
                # see :func:`_enclosing_loops`.  A row loop opens after this
                # statement ran, so membership already places the exit after
                # ``line`` -- and past ``last`` is exactly the case the
                # region alone was losing.
                taken_in = enclosing.get(id(node))
                if taken_in is None or id(taken_in) not in over_rows:
                    continue
                if isinstance(node, ast.ExceptHandler) and not _leaves(node):
                    continue
                found.add(f"{_EXIT_NAMES[type(node)]}@{node.lineno}")
            # Past the region, the run's tail too (:func:`sql.tails`): the rows of a select in one arm of an ``if``
            # are fetched and tested after it as the other arm's are.
            tail = sql.tail_of(func, line)
            for node in walk(func):
                if not isinstance(node, ast.If) or not _in_stretch(node.lineno, line + 1, last, tail):
                    continue
                tested = {n.id for n in walk(node.test) if isinstance(n, ast.Name)}
                if not tested & names:
                    continue
                # The branch the test takes when nothing came back.  A test on
                # the result splits the code in two -- ``if resF is None or
                # len(resF) == 0:`` logs "no files" and its ``else`` works
                # through them, ending in a ``break`` that means the opposite
                # of this field -- and which half is the empty one is the
                # test's to say: ``if resUMS is not None and resUMS[0] ==
                # "merging": ... break`` breaks on a row (updateUnmergedJobs).
                for inner in _no_rows_branch(node, tested & names):
                    if not isinstance(inner, (ast.Return, ast.Continue, ast.Break, ast.Raise)):
                        continue
                    # And inside the region, like every other exit: the guard
                    # can be in this statement's stretch while what it guards
                    # runs on into the next one's.
                    if not _in_stretch(inner.lineno, line, last, tail):
                        continue
                    found.add(f"no-rows:{_EXIT_NAMES[type(inner)]}@{inner.lineno}")
            statements[(owner, line)] = kept._replace(
                exits=tuple(sorted(found)), rows_handled=handled
            )

    def place_result(func: ast.FunctionDef | ast.AsyncFunctionDef, owner: str) -> None:
        """Say what each of *func*'s statements returns, read off every way it is built (:func:`sql.every_rendering`).

        One answer of every way and arm (:func:`sqltext.aggregated`), else
        ``varies``; none where a way is not read -- past the cap, or a text
        that does not parse as a ``SELECT``: a way not read could be either.
        """
        for (own, line), kept in list(statements.items()):
            if own != owner:
                continue
            drawn = sql.every_rendering(func, line)
            arms = [sqltext.aggregated(one.text) for one in drawn] if drawn else [None]
            if any(one is None for one in arms):
                continue
            got = frozenset().union(*arms)  # type: ignore[arg-type]
            result = RESULT_VARIES if len(got) > 1 else RESULT_AGGREGATE if True in got else RESULT_ROWS
            statements[(own, line)] = kept._replace(result=result)

    for module in modules:
        for func, _owner in functions_with_owner(module.tree):
            owner = f"{module.rel_path}::{def_name(func)}"
            # Keyed by the window as well as the text.  A statement is emitted
            # once per call site, so deduplicating on the text alone keeps the
            # first pairing and throws the rest away -- which is exactly the
            # pairing the forwarded form exists to make.  ``copyArchive.main``
            # runs one ``jobsActive4`` query from three places with
            # ``:jobStatus`` bound to ``holding`` at each, and the text-only
            # key reported none of them.  And by the call: a cursor's run has
            # no window, and a text run from two places is two statements,
            # each read at its own call (:func:`_read_runs`).
            seen: set[tuple[str, Optional[tuple[int, int]], int]] = set()
            # Read once and handed on.  ``executions`` is the most expensive
            # call in this walk, and the two passes below want the same list:
            # calling it again for each of them tripled the build.
            executions = _read_runs(func)
            # Runs that came before their line had a record, filed once every
            # run is read: whether a run's tables count must not hang on the
            # order the runs come in.
            unfiled: list[tuple[sql.Execution, ReadStatement, set[str]]] = []
            for run in executions:
                if (run.sql, run.window, run.call.lineno) in seen:
                    continue
                seen.add((run.sql, run.window, run.call.lineno))
                together: set[str] = set()
                for verb, table in _rows_touched(run.reading):
                    if _UNREAD_TABLE.fullmatch(table):
                        unreadable[owner] = unreadable.get(owner, 0) + 1
                        continue
                    touch(table, owner, verb)
                    if verb == "read":
                        # Joined entities stay keyed by the spec class: that
                        # reading asks which *other kind of thing* a decision
                        # looked at in the same statement, and there the three
                        # job tables really are one kind of thing.
                        spec_class = attributor.class_for_table(table)
                        if spec_class is not None:
                            together.add(spec_class)
                if len(together) > 1:
                    joins.setdefault(owner, set()).add(frozenset(together))
                # Built before the verbs so ``record`` has somewhere to file a
                # pair, and thrown away again if none lands.  The line is the
                # one the statement *runs* on: the text is assembled further up
                # and the binds are not in scope there.
                # Read for both call forms: where a walk should start.  The
                # binds are paired with the run by the call, not by this
                # window -- see ``sql.bound_values``.
                window = run.window
                if window is None and run.varmap:
                    window = sql.binding_window(func, run.varmap, run.call.lineno)
                if window is None and sql.inline_binds(run.call):
                    # ``querySQLS(sql, {":name": name})``: the binds are
                    # filled in the call itself.
                    window = (run.call.lineno, run.call.end_lineno or run.call.lineno)
                reading = sqltext.terms(run.reading)
                at = ReadStatement(
                    owner=owner,
                    package=module.package,
                    file=module.rel_path,
                    blob_sha=module.blob_sha,
                    line=run.call.lineno,
                    window=window,
                    selects=set(),
                    excludes=set(),
                    consults=set(),
                    keys=set(),
                    order_by=set(),
                    limits=set(),
                    tables=set(),
                    conditions=[],
                    joins=set(),
                    keyed=set(),
                    unresolved=tuple(
                        sorted(
                            {f"{stop.source} -- {stop.reason}" for stop in run.unresolved}
                            | set(reading.unresolved)
                        )
                    ),
                )
                read_tables = {table for verb, table in _table_verbs(run.reading) if verb == "read"}
                # Each term once, on the table it belongs to and under the verb
                # whose rows it picks.  Read off the text, one term was filed
                # against every table the statement named and under every verb:
                # ``tabD.status`` came out as a reader of task statuses, and a
                # ``NOT EXISTS`` subquery's value as one the statement asks for.
                for term in reading.terms:
                    subject = _term_subject(attributor, term)
                    if term.scope in (sqltext.NEGATED, sqltext.PICKS):
                        continue
                    if term.scope == sqltext.CONSULT:
                        if not term.excluding:
                            for key in term.binds:
                                for value in bound(func, run, key, module.rel_path):
                                    consult(subject, value, at)
                            for value in term.literals:
                                consult(subject, value, at)
                        continue
                    if term.excluding:
                        if term.verb == "read":
                            unsaid = term.undecided
                            for key in term.binds:
                                values_of = bound(func, run, key, module.rel_path)
                                unsaid = unsaid or not values_of
                                for value in values_of:
                                    exclude(subject, value, at)
                            for value in term.literals:
                                exclude(subject, value, at)
                            # ``NOT IN (SELECT ...)``, a hole, a bind nothing
                            # here fills: the statement passes over values the
                            # map cannot name, and a reader asking whether its
                            # value is one of them has to be told it might be.
                            if unsaid:
                                exclude(subject, "{}", at)
                        continue
                    for key in term.binds:
                        values_of = bound(func, run, key, module.rel_path)
                        for value in values_of:
                            record(subject, value, owner, term.verb, at)
                        if not values_of and term.verb == "read":
                            statements.setdefault((at.owner, at.line), at).keys.add(subject)
                    for value in term.literals:
                        record(subject, value, owner, term.verb, at)
                for table, column, _bind, _mapping in _read_keyed(func, run):
                    held = statements.setdefault((at.owner, at.line), at)
                    subject = _column_subject(attributor, table, column)
                    held.keys.add(subject)
                    if held.keyed is not None:
                        held.keyed.add(subject)
                ways = _outright_terms(func, run)
                refuses_here = run_refuses(func, run, module.rel_path, ways)
                site = (owner, run.call.lineno)
                refused[site] = (
                    (refuses_here or set()) & refused[site]
                    if site in refused
                    else (refuses_here or set())
                )
                asked = run_restricts(func, run, module.rel_path, ways) or {}
                restricted[site] = _restricted_both(restricted[site], asked) if site in restricted else asked
                if not reading.parsed and read_tables:
                    # Not read some other way, and not dropped either: a
                    # statement whose text does not parse still reads these
                    # tables, and ``unresolved`` says why nothing else is known.
                    statements.setdefault((at.owner, at.line), at)
                # After the terms, and onto whichever record was kept: a join
                # reads two tables in one statement, and the second one would
                # otherwise land on the copy ``setdefault`` discarded.
                if site in statements:
                    file_run(func, run, at, read_tables, module.rel_path)
                else:
                    unfiled.append((run, at, read_tables))
            for run, at, read_tables in unfiled:
                if (at.owner, at.line) in statements:
                    file_run(func, run, at, read_tables, module.rel_path)
            place_conditions(func, owner, module.rel_path, executions)
            place_prints(func, owner, executions)
            place_orders(func, owner, module.rel_path, executions)
            place_added_under(func, owner, module.rel_path, executions)
            # Regions first: the exits are read inside the stretch it settles.
            place_regions(func, owner, executions)
            place_exits(func, owner)
            place_result(func, owner)
            place_routes(func, owner, module.rel_path, executions)
    for site, at in statements.items():
        statements[site] = at._replace(
            refuses=frozenset(refused.get(site, ())),
            restricts=frozenset(_restricted_pairs(restricted.get(site, {}))),
        )
    _check_as_statement(as_statement, statements)
    return ReadSide(
        values=found,
        entities=rows,
        unreadable=unreadable,
        joins=joins,
        statements=statements,
        watch=watch,
    )


def read_site_nodes(
    statements: dict[tuple[str, int], "ReadStatement"],
    map_id: str,
    derived_from: str,
) -> list[ReadSiteNode]:
    """Turn the statements :func:`read_side` saw into one node each.

    No promotion and no criterion.  A statement that asks for rows by a value
    the map already holds a subject for is somewhere an investigation can be
    sent, and there is nothing further to judge -- which is the difference
    between this and :func:`entity_nodes`, where "is this worth asking about"
    is a question about a column.

    ``selects`` is rendered rather than kept as pairs because it is read, not
    matched: the pair is already in ``SubjectNode.selected_by``, and what this
    row adds is which statement, in what company.
    """
    nodes: list[ReadSiteNode] = []
    for (owner, line), at in sorted(statements.items()):
        nodes.append(
            ReadSiteNode(
                map_id=map_id,
                derived_from=derived_from,
                name=ReadSiteNode.make_name(map_id, owner, line),
                owner=owner,
                selects=sorted(f"{subject}={value}" for subject, value in at.selects),
                excludes=sorted(f"{subject}={value}" for subject, value in at.excludes),
                refuses=sorted(f"{subject}={value}" for subject, value in at.refuses),
                restricts=sorted(f"{subject}={value}" for subject, value in at.restricts),
                consults=sorted(f"{subject}={value}" for subject, value in at.consults),
                keys=sorted(at.keys),
                keyed=sorted(at.keyed or ()),
                order_by=sorted(at.order_by),
                limits=sorted(at.limits),
                call_readings=list(at.call_readings),
                callers_complete=at.callers_complete,
                callers_stop=list(at.callers_stop),
                tables=sorted(at.tables),
                joins=[
                    JoinPair(a=a, b=b, a_source=a_source, b_source=b_source, a_attr=a_attr, b_attr=b_attr)
                    for a, b, a_source, b_source, a_attr, b_attr in sorted(at.joins or ())
                ],
                # Empty only where the call names no varmap to read -- one
                # statement in the corpus, ``querySQLS(sql.format(t), {})``,
                # whose values are all literals in the text.  There is no
                # assignment anywhere to place, so an empty window is the
                # true answer rather than a gap.
                bind_window=list(at.window) if at.window else [],
                conditions=sorted(at.conditions),
                added_under=list(at.added_under),
                condition_trees=sorted(at.condition_trees, key=lambda one: one.entry),
                printed_by=list(at.printed_by),
                order_holes=list(at.order_holes),
                unresolved=list(at.unresolved),
                region=list(at.region) if at.region else [],
                tail=list(at.tail) if at.tail else [],
                exits=list(at.exits),
                rows_handled=list(at.rows_handled) if at.rows_handled else [],
                result=at.result,
                anchor=Anchor(
                    package=at.package,
                    file=at.file,
                    line_start=line,
                    line_end=line,
                    blob_sha=at.blob_sha,
                ),
            )
        )
    return nodes


class CrossingCensus(NamedTuple):
    """What :func:`attach_crossings` resolved, and what it could not.

    ``handing_back`` counts the statements whose rows reach a ``return``, and
    ``resolved`` the ones where the caller then does something the map holds a
    junction for.  The difference is the shape the map can see and cannot
    answer -- a number worth printing, because an empty ``crosses_to`` on a
    statement that plainly hands its rows on reads as "nowhere" otherwise.
    ``opened`` counts the statements with a call on the way, or a caller
    back, this reading cannot place (``crosses_open``).
    """

    stored: int
    handing_back: int
    resolved: int
    opened: int




#: How many steps of an access path a holding tells apart -- ``res[0].Files[*].lfn`` is four.  A longer path is cut
#: to its first steps and :data:`_MORE`, any part below them.
_DEPTH = 5
#: The steps of an access path: ``.f`` a field, ``[0]`` / ``['k']`` an index or key a literal names, and
#: ``[*]`` any element of a list, a set or a dict's values, ``[key]`` a dict's keys, ``.*`` any field (a field
#: named by a value: ``setattr(x, n, v)``, but over ``P.items()`` the field each key names, :func:`_keyed_fields`),
#: ``...`` anything below the cut.
_ALL, _KEY, _MORE, _ANY_FIELD = "[*]", "[key]", "...", ".*"
#: The step for any field of an object: what a call filling it by name (``spec.pack(row)``) puts its value at.
ANY_FIELD = _ANY_FIELD
#: The step for a dict's keys: where a dict literal puts its keys.
KEY_STEP = _KEY
_Paths = frozenset[tuple[str, ...]]
#: A part's paths from its whole's.
_Take = Callable[[_Paths], _Paths]
#: The value itself holds the rows.
_WHOLE: _Paths = frozenset({()})
_NOTHING: _Paths = frozenset()

#: What a ``+`` is of, as its operand is written (U1): a list, a number, a text -- or not written (``None``).
_SEQUENCE, _NUMBER, _TEXT = "sequence", "number", "text"
#: Calls reading a value again out of a text -- a column's content parsed, decoded: a value of its own (U1).
_READ_AGAIN = callfacts.READ_AGAIN
#: Modules computing a number from what they are handed (U1), as a builtin does (:data:`callfacts.COMPUTING_MODULES`).
_COMPUTING_MODULES = callfacts.COMPUTING_MODULES


def _unread_call(call: ast.Call, name: Optional[str], function: Optional[callfacts.Function]) -> bool:
    """Whether *call*, which no reading places, makes a value the map cannot read (U1's 4): another system's answer, a
    function of the corpus or a library -- not a builtin (*function*) or a module computing a number, a value read
    again out of a text, a text made by a str method."""
    if name in _READ_AGAIN or name in callfacts.text_methods(callfacts.JOINED):
        return False
    if function is not None and function.gives == callfacts.COMPUTED:
        return False
    if isinstance(call.func, ast.Attribute):
        receiver = call.func.value
        if isinstance(receiver, ast.Constant):
            return False
        if isinstance(receiver, ast.Name) and receiver.id in _COMPUTING_MODULES:
            return False
    return True


def _operand(expression: ast.AST, names: Optional[dict[str, str]] = None) -> Optional[str]:
    """What an operand of ``+`` is, as written: a list or tuple made here, a number, a text, a name the function says
    one of them of (*names*: :func:`_name_kinds`) -- ``None`` where the code does not say (a field, a call's value)."""
    if isinstance(expression, ast.Name):
        return (names or {}).get(expression.id)
    if isinstance(expression, ast.Subscript) and isinstance(expression.value, ast.Name):
        return (names or {}).get(expression.value.id + _ELEMENT)
    if isinstance(expression, (ast.List, ast.Tuple, ast.ListComp, ast.GeneratorExp)):
        return _SEQUENCE
    if isinstance(expression, ast.Constant):
        if isinstance(expression.value, str):
            return _TEXT
        if isinstance(expression.value, (int, float)) and not isinstance(expression.value, bool):
            return _NUMBER
        return None
    if isinstance(expression, ast.JoinedStr):
        return _TEXT
    if isinstance(expression, ast.Call):
        name = _callee_name(expression)
        if name in ("str", "repr", "format", "join"):
            return _TEXT
        if name in ("int", "float", "len", "sum", "round", "abs"):
            return _NUMBER
        if name in ("list", "tuple", "sorted"):
            return _SEQUENCE
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
        kinds = {_operand(expression.left, names), _operand(expression.right, names)}
        return next((kind for kind in (_SEQUENCE, _TEXT, _NUMBER) if kind in kinds), None)
    return None


def _summands(expression: ast.BinOp) -> list[ast.expr]:
    """The operands of a chain of ``+`` (``a + b + c``: ``[a, b, c]``)."""
    found: list[ast.expr] = []
    for side in (expression.left, expression.right):
        if isinstance(side, ast.BinOp) and isinstance(side.op, ast.Add):
            found.extend(_summands(side))
        else:
            found.append(side)
    return found


def _annotation_kind(annotation: Optional[ast.AST]) -> Optional[str]:
    """What an annotation says a value is, as :func:`_operand` names it: ``list[...]``, ``int``, ``Optional[str]``."""
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        sides = [
            side
            for side in (annotation.left, annotation.right)
            if not (isinstance(side, ast.Constant) and side.value is None)
        ]
        return _annotation_kind(sides[0]) if len(sides) == 1 else None
    head = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    name = head.attr if isinstance(head, ast.Attribute) else getattr(head, "id", None)
    if name == "Optional" and isinstance(annotation, ast.Subscript):
        return _annotation_kind(annotation.slice)
    held = callfacts.CONTAINERS.get(name) if name is not None else None
    if held is not None and held.ordered:  # its elements at positions, joined by ``+``
        return _SEQUENCE
    if name in ("int", "float"):
        return _NUMBER
    return _TEXT if name == "str" else None


#: The key :func:`_name_kinds` says what a name's elements are under: ``d[k] = []`` makes ``d[k]`` a list.
_ELEMENT = "[]"


def _name_kinds(func: ast.AST) -> dict[str, str]:
    """What each name of *func* is, for a ``+`` of it (U1): what its annotation, or the values it is bound to where
    the code says, are -- one of them, every one that says agreeing (``files = []`` then ``files = self.get()`` is a
    list); a loop over ``range(...)`` binds numbers; ``d[k] = []`` says what ``d``'s elements are.  A name bound to
    two kinds is none."""
    said: dict[str, set[Optional[str]]] = {}
    made: dict[str, list[ast.AST]] = {}
    arguments = getattr(func, "args", None)
    if arguments is not None:
        for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
            said.setdefault(one.arg, set()).add(_annotation_kind(one.annotation))
    for node in own_nodes(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    made.setdefault(target.id, []).append(node.value)
                elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                    made.setdefault(target.value.id + _ELEMENT, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            said.setdefault(node.target.id, set()).add(_annotation_kind(node.annotation))
            if node.value is not None:
                made.setdefault(node.target.id, []).append(node.value)
        elif (
            isinstance(node, (ast.For, ast.AsyncFor))
            and isinstance(node.target, ast.Name)
            and isinstance(node.iter, ast.Call)
            and _callee_name(node.iter) == "range"
        ):
            said.setdefault(node.target.id, set()).add(_NUMBER)
    kinds: dict[str, str] = {}
    for _ in range(len(made) + 1):  # each round settles at least one name more, or the kinds stand
        found = {
            name: (said.get(name, set()) | {_operand(value, kinds) for value in made.get(name, [])}) - {None}
            for name in set(said) | set(made)
        }
        settled = {name: cast(str, next(iter(kind))) for name, kind in found.items() if len(kind) == 1}
        if settled == kinds:
            break
        kinds = settled
    return kinds


#: ``copy.copy`` / ``copy.deepcopy``: the value again, not a use of it.
_COPIES = frozenset(name for _module, name in callfacts.COPIES)
#: ``json.dumps``: writes a value out whole -- every part of it read -- as a builtin's text of it does
#: (:data:`callfacts.TEXT`).
_SERIALIZING = callfacts.SERIALIZING
#: Iterator helpers outside the corpus (itertools'; pandacommon's ``batched``, read so: callfacts.READ_OUTSIDE)
#: whose value is made of the first argument's elements -- in chunks (``batched(items, chunk_size)``), or as they
#: come (``islice``) -- and, for ``chain``, of every argument's; a count handed beside them makes nothing.
_CHUNKING, _SLICING, _CHAINING = callfacts.CHUNKING, callfacts.SLICING, callfacts.CHAINING


def _cut(path: tuple[str, ...]) -> tuple[str, ...]:
    return path if len(path) <= _DEPTH else path[:_DEPTH] + (_MORE,)


def _bare(path: tuple[str, ...]) -> tuple[str, ...]:
    """A path cut at its first step: the whole value, any part of which may hold them."""
    return () if path and path[0] == _MORE else path


def _below(steps: Iterable[str], paths: Iterable[tuple[str, ...]]) -> _Paths:
    """What a value holds where it is put at *steps* of another, it holding *paths*."""
    return frozenset(_cut(tuple(steps) + _bare(path)) for path in paths)


def _same_step(head: str, step: str) -> bool:
    if head == step:
        return True
    if _ANY_FIELD in (head, step):
        return head.startswith(".") and step.startswith(".")
    if _KEY in (head, step):
        return False
    return (head == _ALL and step.startswith("[")) or (step == _ALL and head.startswith("["))


def _under(step: str, paths: Iterable[tuple[str, ...]]) -> _Paths:
    """What the part *step* of a value holds, the value holding *paths*: the whole value holds every part."""
    found: set[tuple[str, ...]] = set()
    for path in paths:
        path = _bare(path)
        if not path:
            found.add(())
        elif _same_step(path[0], step):
            found.add(_bare(path[1:]))
    return frozenset(found)


def _elements(paths: _Paths) -> _Paths:
    """What an element a loop or a comprehension takes holds, of a value not known as a dict (:func:`_keys`): of a list
    or a set, or a dict's key."""
    return _under(_ALL, paths) | _under(_KEY, paths)


def _keys(paths: _Paths) -> _Paths:
    """What an element of a value known as a dict holds: its key, not what its values hold (``[*]`` is both a
    list's element and the value under a key not known before it runs)."""
    return _under(_KEY, paths)


#: Annotations naming a dict (:data:`callfacts.CONTAINERS`).
_DICT_TYPES = callfacts.containers(callfacts.MAPPING)
#: Calls making a dict.
_DICT_MAKERS = _DICT_TYPES & callfacts.CONTAINER_MAKERS


def _dict_type(annotation: Optional[ast.AST]) -> bool:
    """Whether *annotation* names a dict -- or a dict or ``None``."""
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        sides = [
            side
            for side in (annotation.left, annotation.right)
            if not (isinstance(side, ast.Constant) and side.value is None)
        ]
        return len(sides) == 1 and _dict_type(sides[0])
    head = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    name = head.attr if isinstance(head, ast.Attribute) else getattr(head, "id", None)
    if name == "Optional" and isinstance(annotation, ast.Subscript):
        return _dict_type(annotation.slice)
    return name in _DICT_TYPES


def _is_dict(expression: Optional[ast.AST], dicts: frozenset[str]) -> bool:
    """Whether *expression*'s value is a dict: made here, or a name of *dicts* (:func:`_dict_names`)."""
    if isinstance(expression, (ast.Dict, ast.DictComp)):
        return True
    if isinstance(expression, ast.Name):
        return expression.id in dicts
    if isinstance(expression, ast.Call):
        name = _callee_name(expression)
        if name in _DICT_MAKERS:
            return True
        return name == "copy" and isinstance(expression.func, ast.Attribute) and _is_dict(expression.func.value, dicts)
    if isinstance(expression, ast.IfExp):
        return _is_dict(expression.body, dicts) and _is_dict(expression.orelse, dicts)
    if isinstance(expression, ast.BoolOp):
        return all(_is_dict(value, dicts) for value in expression.values)
    return False


def _loop_iterables(func: ast.AST, dicts: frozenset[str]) -> dict[tuple[int, str], ast.expr]:
    """``{(id(statement), name): iterable}``: for each assignment inside a loop whose target *name* only loops bind
    in *func* (:func:`attribution.loop_only_names`), the innermost such loop's iterable -- not one known as a dict,
    whose element is a key."""
    names = loop_only_names(func)
    found: dict[tuple[int, str], ast.expr] = {}
    for loop in walk(func):
        if (
            not isinstance(loop, (ast.For, ast.AsyncFor))
            or not isinstance(loop.target, ast.Name)
            or loop.target.id not in names
            or _is_dict(loop.iter, dicts)
        ):
            continue
        for statement in loop.body:
            for node in walk(statement):
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    found[(id(node), loop.target.id)] = loop.iter
    return found


def _element_places(expression: Optional[ast.AST], dicts: frozenset[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Where each element of *expression*'s value sits, as ``(name, steps)``: the elements of the containers it is
    made of -- an access path's own (``self.jobs`` gives ``self`` at ``.jobs[*]``), a slice's or a builtin copy's of
    its value (``self.jobs[i:j]``, ``list(xs)``, ``sorted(xs)``; ``filter(f, xs)``'s kept ones), each operand's of a
    ``+`` (setupper's ``self.jobs + [None]``), either side's of an ``a if t else b`` or an ``or`` -- and a display's
    entries themselves (``[job]`` gives ``job``).  A dict's elements are its keys, so none is said; nor where the
    value is made anew (``copy.deepcopy(xs)``, a comprehension, any other call)."""
    if expression is None or _is_dict(expression, dicts):
        return []
    found = _access_path(expression)
    if found is not None:
        return [(found[0], found[1] + (_ALL,))]
    if isinstance(expression, ast.Subscript) and isinstance(expression.slice, ast.Slice):
        return _element_places(expression.value, dicts)
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
        return _element_places(expression.left, dicts) + _element_places(expression.right, dicts)
    if isinstance(expression, ast.IfExp):
        return _element_places(expression.body, dicts) + _element_places(expression.orelse, dicts)
    if isinstance(expression, ast.BoolOp):
        return [place for value in expression.values for place in _element_places(value, dicts)]
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        places: list[tuple[str, tuple[str, ...]]] = []
        for entry in expression.elts:
            if isinstance(entry, ast.Starred):
                places += _element_places(entry.value, dicts)
            elif (path := _access_path(entry)) is not None:
                places.append(path)
        return places
    if isinstance(expression, ast.Call):
        function = callfacts.builtin_function_at(expression)
        gives = function.gives if function is not None else None
        args = expression.args
        if gives == callfacts.COPY and args and not isinstance(args[0], ast.Starred):
            return _element_places(args[0], dicts)
        if gives == callfacts.KEPT and len(args) >= 2 and not isinstance(args[1], ast.Starred):
            return _element_places(args[1], dicts)
    return []


def _element_shaped(expression: Optional[ast.AST], dicts: frozenset[str]) -> bool:
    """Whether every element of *expression*'s value is one :func:`_element_places` says where it sits, or the value
    has none (``[]``)."""
    if expression is None or _is_dict(expression, dicts):
        return False
    if _access_path(expression) is not None:
        return True
    if isinstance(expression, ast.Subscript) and isinstance(expression.slice, ast.Slice):
        return _element_shaped(expression.value, dicts)
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
        return _element_shaped(expression.left, dicts) and _element_shaped(expression.right, dicts)
    if isinstance(expression, ast.IfExp):
        return _element_shaped(expression.body, dicts) and _element_shaped(expression.orelse, dicts)
    if isinstance(expression, ast.BoolOp):
        return all(_element_shaped(value, dicts) for value in expression.values)
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        return all(
            _element_shaped(entry.value, dicts) if isinstance(entry, ast.Starred) else _access_path(entry) is not None
            or (isinstance(entry, ast.Constant) and entry.value is None)
            for entry in expression.elts
        )
    if isinstance(expression, ast.Call):
        function = callfacts.builtin_function_at(expression)
        gives = function.gives if function is not None else None
        args = expression.args
        if gives == callfacts.COPY and args and not isinstance(args[0], ast.Starred):
            return _element_shaped(args[0], dicts)
        if gives == callfacts.KEPT and len(args) >= 2 and not isinstance(args[1], ast.Starred):
            return _element_shaped(args[1], dicts)
    return False


def _element_aliases(func: ast.AST, dicts: frozenset[str]) -> dict[str, list[ast.expr]]:
    """``{name: values}``: the names *func* binds only by plain assignments (``x = v``, ``x: T = v``) of values whose
    elements :func:`_element_places` places, each binding's value -- setup_destination's ``jobs_list = self.jobs``
    and ``jobs_list = self.jobs[start_idx : start_idx + n_jobs_in_loop]``.  A parameter, a loop's target, an unpack,
    a ``with`` / ``except`` / walrus name, an augmented or deleted name is none: its elements may be others."""
    values: dict[str, list[ast.expr]] = {}
    other: set[str] = set()
    arguments = getattr(func, "args", None)
    if arguments is not None:
        for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg):
            if one is not None:
                other.add(one.arg)
    for node in own_nodes(func):
        if isinstance(node, ast.Assign) and all(isinstance(target, ast.Name) for target in node.targets):
            for target in node.targets:
                values.setdefault(cast(ast.Name, target).id, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            values.setdefault(node.target.id, []).append(node.value)
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            other |= {
                name.id
                for target in targets
                for name in walk(target)
                if isinstance(name, ast.Name) and isinstance(name.ctx, (ast.Store, ast.Del))
            }
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            other |= {name.id for name in walk(node.optional_vars) if isinstance(name, ast.Name)}
        elif isinstance(node, ast.ExceptHandler) and node.name:
            other.add(node.name)
        elif isinstance(node, ast.NamedExpr):
            other.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            other |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not func:
            other.add(node.name)
    return {
        name: made
        for name, made in values.items()
        if name not in other and all(_element_shaped(value, dicts) for value in made)
    }


def _dict_names(func: ast.AST) -> frozenset[str]:
    """The names *func* holds dicts in: annotated as one (``**kwargs`` among them), or bound only to values making
    one."""
    known: set[str] = set()
    bound: dict[str, list[Optional[ast.AST]]] = {}

    def binds(target: ast.AST, value: Optional[ast.AST]) -> None:
        if isinstance(target, ast.Name):
            bound.setdefault(target.id, []).append(value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                binds(element, None)
        elif isinstance(target, ast.Starred):
            binds(target.value, None)

    arguments = getattr(func, "args", None)
    if arguments is not None:
        for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg):
            if one is not None:
                bound.setdefault(one.arg, []).append(None)
                if one is not arguments.vararg and _dict_type(one.annotation):
                    known.add(one.arg)
        if arguments.kwarg is not None:
            known.add(arguments.kwarg.arg)
    for node in own_nodes(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                binds(target, node.value)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and _dict_type(node.annotation):
                known.add(node.target.id)
            if node.value is not None:
                binds(node.target, node.value)
        elif isinstance(node, ast.NamedExpr):
            binds(node.target, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            binds(node.target, None)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            binds(node.optional_vars, None)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.setdefault(node.name, []).append(None)
    growing = True
    while growing:
        growing = False
        for name, made in bound.items():
            if name not in known and all(_is_dict(value, frozenset(known)) for value in made):
                known.add(name)
                growing = True
    return frozenset(known)


def _index_step(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return f"[{node.value}]"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return f"[{node.value!r}]"
    return _ALL


def _in_elements(paths: _Paths) -> bool:
    """Whether a value holds the rows only in its elements -- a list or tuple of them, never a number or a text."""
    return bool(paths) and all(path and path[0] == _ALL for path in paths)


def _whole(paths: Iterable[tuple[str, ...]]) -> bool:
    """Whether the value itself holds the rows -- not only a part of it."""
    return any(not _bare(path) for path in paths)


def _any_field(paths: _Paths) -> _Paths:
    """What some one field of a value holds: ``getattr(x, name)``, the name not a literal.

    Any field the value holds, whatever the name can be: a limit, said and not built.  A spec's loop over its
    attributes, ``for attr in self._attributes: val = getattr(self, attr)``, reads here every field the object
    holds, not only the names the loop takes, and not as the loop leaves one -- ``JobSpec.valuesMap`` skips an
    unchanged attribute under ``onlyChanged`` and sets ``jobParameters`` and ``metadata`` (``_suppAttrs``) to None;
    a name made of literals, ``getattr(job_spec, source + "Code")`` over a literal list, is any name too.  On pin m
    eight crossings of six read sites rest on this reading, and two are wrong: ``peekJob``'s ``metaData`` crossing to
    ``updateJob`` through ``valuesMap(onlyChanged=True)``, and its ``jobParameters`` to ``copy_file_records``, where
    the file reaches the job only through ``_owner``, a name ``FileSpec``'s loop never takes.  Of their six
    statements five select no value, and the sixth only ``JediDatasetSpec.type``'s.
    """
    fields = {_bare(path[1:]) for path in map(_bare, paths) if path and path[0].startswith(".")}
    return frozenset(fields | ({()} if _whole(paths) else set()))


def _access_path(expression: Optional[ast.AST]) -> Optional[tuple[str, tuple[str, ...]]]:
    """``(name, steps)`` of ``x.a[k].b``, or ``None`` where it is rooted at no name."""
    steps = []
    while True:
        if isinstance(expression, ast.Attribute):
            steps.append("." + expression.attr)
            expression = expression.value
        elif isinstance(expression, ast.Subscript) and not isinstance(expression.slice, ast.Slice):
            steps.append(_index_step(expression.slice))
            expression = expression.value
        else:
            break
    return (expression.id, tuple(reversed(steps))) if isinstance(expression, ast.Name) else None


def _receiver_path(call: ast.Call) -> Optional[tuple[str, tuple[str, ...]]]:
    """The access path of the object the method *call* is made on: ``d[*]`` for ``d.setdefault(k, []).append(v)``,
    the element setdefault hands back being one ``d`` holds."""
    made = call.func.value  # type: ignore[attr-defined]
    found = _access_path(made)
    if (
        found is None
        and isinstance(made, ast.Call)
        and isinstance(made.func, ast.Attribute)
        and made.func.attr == "setdefault"
        and (inner := _access_path(made.func.value)) is not None
    ):
        found = (inner[0], inner[1] + (_ALL,))
    return found


def _state_handed_across(call: ast.Call) -> bool:
    """Whether *call* is the ``y.__getstate__()`` of ``x.__setstate__(y.__getstate__())``."""
    parent = getattr(call, "parent", None)
    return isinstance(parent, ast.Call) and callfacts.round_trip(parent) is not None and parent.args[0] is call


def _put_paths(put: callfacts.Put, paths: _Paths) -> _Paths:
    """Where in its receiver what a method puts sits (:class:`callfacts.Put`), *paths* where the rows sit in what
    it is handed: an element's, a key's, the value under a key the run chooses -- or where they were, the elements
    put as elements, a mapping merged, an argument a library's method keeps whole."""
    if put.into in (callfacts.ELEMENT, callfacts.VALUE):
        return _below((_ALL,), paths)
    if put.into == callfacts.KEY:
        return _below((_KEY,), paths)
    return frozenset(paths)


def _callee_name(call: ast.Call) -> Optional[str]:
    callee = call.func
    return callee.id if isinstance(callee, ast.Name) else callee.attr if isinstance(callee, ast.Attribute) else None


def _setattr_parts(call: ast.Call) -> Optional[tuple[ast.expr, ast.expr]]:
    """The object and the value of ``setattr(x, n, v)`` / ``object.__setattr__(x, n, v)``."""
    name = _callee_name(call)
    if name not in ("setattr", "__setattr__") or len(call.args) != 3:
        return None
    return call.args[0], call.args[2]


def _own_calls(func: ast.AST) -> list[ast.Call]:
    """The calls *func* makes itself; a function, lambda or class nested in it runs elsewhere."""
    return [node for node in own_nodes(func) if isinstance(node, ast.Call)]


def _same(paths: _Paths) -> _Paths:
    return paths


def _key_named(step: str) -> Optional[str]:
    """The text a ``['k']`` step names (:func:`_index_step`); ``None`` for any other step."""
    if len(step) > 3 and step[0] == "[" and step[-1] == "]" and step[1] in ("'", '"'):
        named = ast.literal_eval(step[1:-1])
        return named if isinstance(named, str) else None
    return None


def _keyed_fields(paths: _Paths) -> _Paths:
    """What ``setattr(x, key, value)`` in a ``for key, value in P.items()`` puts in ``x`` of what ``P`` holds
    (:func:`calls.keyed_setattr`): what is under a key a literal names goes to the field of that name, what is under
    any other key to any field (``.*``); a key itself goes to none -- it is the name.  The whole of P holds every
    value."""
    found: set[tuple[str, ...]] = set()
    for path in paths:
        path = _bare(path)
        if not path:
            found.add((_ANY_FIELD,))
        elif path[0] != _KEY:
            named = _key_named(path[0])
            found.add(_cut(((f".{named}",) if named is not None else (_ANY_FIELD,)) + _bare(path[1:])))
    return frozenset(found)


class _Write:
    """One write of a name in a function: the steps it writes at, where the value comes from and how it is taken
    apart (*take*: a target unpacked, a loop's element), or the call keeping something in what the name holds."""

    __slots__ = ("name", "node", "steps", "source", "take", "adds", "call", "forced", "paths", "mentions", "inner_calls")

    def __init__(
        self,
        name: str,
        node: ast.AST,
        steps: tuple[str, ...] = (),
        source: Optional[ast.AST] = None,
        take: Optional[Callable[[_Paths], _Paths]] = None,
        adds: bool = False,
        call: Optional[ast.Call] = None,
    ):
        self.name, self.node, self.steps, self.source, self.take = name, node, tuple(steps), source, take
        self.adds, self.call = adds, call
        #: What the write holds whatever it is handed: a parameter given the rows, a statement's own seed.
        self.forced: _Paths = _NOTHING
        self.paths: _Paths = _NOTHING
        looked = call if call is not None else source
        self.mentions = (
            frozenset(n.id for n in walk(looked) if isinstance(n, ast.Name)) if looked is not None else frozenset()
        )
        self.inner_calls = (
            frozenset(id(n) for n in walk(looked) if isinstance(n, ast.Call)) if looked is not None else frozenset()
        )

    def fresh(self) -> "_Write":
        """The write again, holding nothing: one function read for another way in."""
        other = _Write.__new__(_Write)
        for slot in _Write.__slots__:
            setattr(other, slot, getattr(self, slot))
        other.forced, other.paths = _NOTHING, _NOTHING
        return other


class _Summary(NamedTuple):
    """What a definition does with what a call hands it: the parts of its value that hold the rows, the parts of
    what each parameter names it puts them into, and the carry it was read with (``None`` while it is read)."""

    returns: _Paths
    kept: dict[str, _Paths]
    carry: Optional["_PathCarry"]


def _item_steps(rows: callfacts.Rows) -> tuple[str, ...]:
    """The steps to a select item, ``{}`` its position, in what a call giving *rows* hands back."""
    steps = ("[{}]",) if rows.gives == callfacts.ROW else (_ALL, "[{}]")
    return steps if rows.at is None else (f"[{rows.at}]", *steps)


#: Where a select item sits, ``{}`` its position, in what a call giving a statement's rows gives: one row's of a
#: ``fetchone``, each row's of a ``fetchall`` / ``fetchmany`` and of the task buffer's ``querySQL``, the rows' of
#: ``querySQLS``'s ``(status, rows)`` (:data:`callfacts.FETCHES`, :data:`callfacts.TASK_BUFFER_RUNS`).
_ITEM_AT: dict[str, tuple[str, ...]] = {
    name: _item_steps(rows)
    for name, rows in [
        *callfacts.FETCHES.items(),
        *((name, run.rows) for name, run in callfacts.TASK_BUFFER_RUNS.items() if run.rows is not None),
    ]
}


def _item_seed(write: _Write, item: int) -> _Paths:
    """Where select item *item* of a statement's rows sits in what its seed *write* holds: a loop over the cursor
    takes a row each pass, an assignment what its value gives (:func:`_item_in`), each taken apart as its target
    is."""
    if isinstance(write.node, (ast.For, ast.AsyncFor)):
        placed: _Paths = frozenset({(_ALL, f"[{item}]")})
    else:
        placed = _item_in(write.source, item)
    if not placed:
        return _NOTHING
    return write.take(placed) if write.take is not None else placed


def _item_in(value: Optional[ast.AST], item: int) -> _Paths:
    """Where select item *item* sits in *value*'s value: a fetch's (:data:`_ITEM_AT`), a part of one, a number or a
    text made of one (``int(self.cur.fetchone()[0])``); nowhere in any other value."""
    while (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in ("int", "str", "float")
        and len(value.args) == 1
        and not value.keywords
    ):
        value = value.args[0]
    if isinstance(value, ast.Subscript) and not isinstance(value.slice, ast.Slice):
        return _under(_index_step(value.slice), _item_in(value.value, item))
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in _ITEM_AT:
        return frozenset({tuple(step.format(item) for step in _ITEM_AT[value.func.attr])})
    return _NOTHING


def _outside_comprehensions(func: ast.AST) -> frozenset[int]:
    """The ids of the names under *func* that no comprehension holds on their way up to it -- the way
    :meth:`_PathCarry._comprehension` walks, by the parents -- so no comprehension binds them whatever they spell.  Read
    once for each function, where the reader walked the parents of each name it read: 24 million times a build."""

    def outside() -> frozenset[int]:
        found = set()
        for node in walk(func):
            if not isinstance(node, ast.Name):
                continue
            scope = getattr(node, "parent", None)
            while scope is not None and scope is not func:
                if isinstance(scope, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                    break
                scope = getattr(scope, "parent", None)
            else:
                found.add(id(node))
        return frozenset(found)

    return derived(func, "_outside_comprehensions", outside)


class _PathCarry:
    """Which parts of which names hold the rows in one function, as it runs: a holding is a name and an access path.

    The rows come in through the statement's own seeds (*start*: a write holds them whole), the parameters a call
    hands parts of them to (*seeds*), the value of a call the function made (*call_values*: the way back), or what
    a call's definition kept in an object the function handed it (*kept_values*: the way back through it).  A
    write holds what its value holds, put at its steps -- ``x.a[k] = v`` puts what ``v`` holds at ``.a[*]`` of ``x``
    -- ``setattr(x, n, v)`` at any field of ``x`` where ``n`` is computed, but in a ``for n, v in P.items()`` what
    each key of ``P`` holds at the field it names (:func:`_keyed_fields`: ``AdderPluginBase.__init__``'s ``params``)
    -- and taken apart as its target is: ``a, b = v`` gives ``a`` what ``v[0]`` holds, a loop's target what an
    element does, and an element of a value known as a dict is its key (:func:`_dict_names`), wherever one is taken:
    ``for k in sorted(d)`` takes what ``d``'s keys hold, not what its values do.  A read takes the part it names:
    ``x.a`` holds what ``.a`` of ``x`` holds, and the whole value holds every part.  Which writes of a name reach a
    read is ``pathcond.surviving_writes`` as the function runs; a write that puts something into a name (``x.a = v``,
    ``d[k] = v``, ``x.append(v)``, ``x += v``) adds to it, and a key it puts in is one of the keys there -- each
    subscript written through (``d[a][b] = v`` puts ``a`` and ``b``), ``d[k].append(v)``, ``d.setdefault(k, v)``.

    A call's value is read from where it lands (:class:`_Reading`): what the definition returns of what it is
    handed, what a constructor keeps in its object.  A call no reading places is a builtin's or a hole: a container
    method takes the part it names, a builtin function the part of its arguments its value holds
    (:class:`callfacts.Function`: ``list(xs)`` their elements, ``max(a, b)`` one of them), an iterator helper outside
    the corpus (``batched``, ``islice``, ``chain``) is made of its iterables' elements -- not of the count beside them
    -- and any other call's value holds the rows where something it is handed holds them whole -- a part of them
    handed to a hole makes nothing of them.  What the reach record reads as the database gives nothing back of this
    statement's rows: its answer is another run's (a call inside it, a bind's ``int(row[0])``, is read as any
    other).  A call placed in the corpus can put what it is handed into an object named here (its summary's
    *kept*): ``fileSpec.pack(row)`` fills ``fileSpec``, ``job.addFile(fileSpec)`` appends it to ``job.Files``.  So
    does a method the object's class gets from a base outside the corpus, or one read as outside it
    (:data:`callfacts.READ_OUTSIDE`), with all it is handed: ``dc_req_spec.pack(row)`` on pandacommon's
    ``SpecBase`` fills ``dc_req_spec``.

    With *item*, the statement's seeds hold its select item of that position where it sits in what they are given,
    not the rows whole (:func:`_item_seed`): a value held whole is that column of a row.
    """

    def __init__(
        self,
        reading: "_Reading",
        file: str,
        func: ast.AST,
        bound: tuple[tuple[str, ast.ClassDef], ...] = (),
        seeds: Optional[dict[str, _Paths]] = None,
        start: Iterable[ast.AST] = (),
        call_values: Optional[dict[int, _Paths]] = None,
        deciding: bool = False,
        item: Optional[int] = None,
        kept_values: Optional[dict[int, dict[tuple[str, tuple[str, ...]], _Paths]]] = None,
    ):
        self.reading, self.file, self.func, self.bound = reading, file, func, bound
        self.call_values = call_values or {}
        #: Read for what the rows decide rather than what carries them (U1): a value computed from them -- a
        #: comparison, a count, a flag -- is made from them, so a test on it reads them (:meth:`_Reading.reads_in`).
        self.deciding = deciding
        #: A value the map cannot read (U1's 4 and 5: a call no reading places, a + of operands whose type is not
        #: written) held as before U1 -- what the rows reach through one is said apart (:attr:`_Reading.unread_kept`).
        self.unread_kept = reading.unread_kept
        self.names = reading.names_of(func)
        self._made = (seeds, tuple(start))
        self.dicts = reading.dicts_of(func)
        self.writes: list[_Write] = []
        self.by_name: dict[str, list[_Write]] = {}
        #: The names a write of which holds a part of the rows (:meth:`_grow` is where a write's paths grow): any other
        #: name holds none of them wherever it is read (:meth:`_of_name`).
        self.holding: set[str] = set()
        for write in reading.writes_of(func, deciding):
            self._add(write.fresh())
        arguments = getattr(func, "args", None)
        seeds = seeds or {}
        kept_values = kept_values or {}
        start_ids = {id(node) for node in start}
        for write in self.writes:
            if write.node is arguments and write.source is None and write.call is None and write.name in seeds:
                write.forced = frozenset(seeds[write.name])
            elif write.call is not None and id(write.call) in kept_values:
                # What the call's definition keeps in what this function hands it (:func:`_kept_hops`): the way back
                # through a kept object, as *call_values* is through a return.
                kept = kept_values[id(write.call)].get((write.name, write.steps))
                if kept:
                    write.forced = _below(write.steps, kept)
            elif (
                id(write.node) in start_ids
                and write.call is None
                # A ``+=`` started from writes its field with what the reader follows, though it holds no rows.
                and (write.source is not None or isinstance(write.node, ast.AugAssign))
            ):
                write.forced = _below(write.steps, _WHOLE if item is None else _item_seed(write, item))
        self._grow()

    def _add(self, write: _Write) -> None:
        self.writes.append(write)
        self.by_name.setdefault(write.name, []).append(write)

    # -- the writes ----------------------------------------------------------

    @staticmethod
    def read_writes(
        func: ast.AST,
        dicts: frozenset[str] = frozenset(),
        deciding: bool = False,
        unread_kept: bool = False,
        names: Optional[dict[str, str]] = None,
    ) -> list[_Write]:
        """Every write of a name in *func*, its parameters last, holding nothing yet; *dicts* the names it holds
        dicts in."""
        carry = _PathCarry.__new__(_PathCarry)
        carry.writes, carry.by_name, carry.dicts, carry.deciding = [], {}, dicts, deciding
        carry.holding = set()
        carry.unread_kept, carry.names = unread_kept, names if names is not None else _name_kinds(func)
        carry._read(func)
        arguments = getattr(func, "args", None)
        if arguments is not None:
            for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg):
                if one is not None:
                    carry._add(_Write(one.arg, arguments))
        return carry.writes

    def _target(
        self, target: ast.AST, node: ast.AST, source: ast.AST, take: Callable[[_Paths], _Paths], adds: bool
    ) -> None:
        if isinstance(target, ast.Name):
            self._add(_Write(target.id, node, (), source, take, adds))
        elif isinstance(target, (ast.Tuple, ast.List)):
            for index, element in enumerate(target.elts):
                if isinstance(element, ast.Starred):
                    self._target(
                        element.value, node, source, cast(_Take, lambda p, t=take: _below((_ALL,), _under(_ALL, t(p)))), adds
                    )
                else:
                    self._target(element, node, source, cast(_Take, lambda p, t=take, s=f"[{index}]": _under(s, t(p))), adds)
        elif isinstance(target, (ast.Attribute, ast.Subscript)):
            found = _access_path(target)
            if found is not None:
                base, steps = found
                self._add(_Write(base, node, steps, source, take, True))
                self._into_container(base, steps, node, source, take, {base})
            self._keys_put(target, node)

    def _into_container(
        self,
        name: str,
        steps: tuple[str, ...],
        node: ast.AST,
        source: Optional[ast.AST],
        take: Optional[Callable[[_Paths], _Paths]],
        seen: set[str],
        element: bool = False,
    ) -> None:
        """A field written on an element a loop took is written in the loop's iterable too -- the element is the
        container's: ``for f in job.Files: f.status = v`` puts what ``v`` holds at ``.Files[*].status`` of ``job``,
        and on up where ``job`` is a loop's element as well.  Only for a name loops alone bind
        (:func:`attribution.loop_only_names`), of an iterable not known as a dict, where :func:`_element_places`
        says where its elements sit: setupper's ``for job in self.jobs + [None]:`` puts at ``.jobs[*]`` of ``self``.
        So too, on the way up from a loop's element (*element*), for an element of a name bound only to such values
        (:func:`_element_aliases`): ``jobs_list[*]``, ``jobs_list = self.jobs[i:j]``, is ``self.jobs[*]``.  A write
        made on such a name itself (``taskData["nEvents"] = n`` after ``taskData = tasksWithJumbo[jediTaskID]``) is
        not carried: the name is read as a container of others' elements, not as the object it may be."""
        iterable = self._iterables.get((id(node), name))
        if iterable is not None:
            places, rest = _element_places(iterable, self.dicts), steps
        elif element and steps[:1] == (_ALL,) and name in self._aliases:
            places = [place for value in self._aliases[name] for place in _element_places(value, self.dicts)]
            rest = steps[1:]
        else:
            return
        for base, place in dict.fromkeys(places):
            if base in seen:
                continue
            held = place + rest
            self._add(_Write(base, node, held, source, take, True))
            self._into_container(base, held, node, source, take, seen | {base}, True)

    def _augmented_kinds(self, node: ast.AugAssign) -> set[Optional[str]]:
        """What the two sides of ``x += v`` are (:func:`_operand`)."""
        return {_operand(node.target, self.names), _operand(node.value, self.names)}

    @staticmethod
    def _target_writes(target: ast.AST, node: ast.AST) -> list[_Write]:
        """The writes of an augmented assignment computing a new value: holding nothing, a name's replacing it."""
        if isinstance(target, ast.Name):
            return [_Write(target.id, node)]
        found = _access_path(target)
        return [_Write(found[0], node, found[1], None, None, True)] if found is not None else []

    def _keys_put(self, expression: ast.AST, node: ast.AST) -> None:
        """What each key of the access *expression* written through holds is one of its container's keys:
        ``d[k] = v``, ``d[a][b] = v``, ``d[k].append(v)``."""
        while isinstance(expression, (ast.Attribute, ast.Subscript)):
            if isinstance(expression, ast.Subscript) and not isinstance(expression.slice, ast.Slice):
                inner = _access_path(expression.value)
                if inner is not None:
                    base, steps = inner
                    self._add(_Write(base, node, steps + (_KEY,), expression.slice, _same, True))
            expression = expression.value

    def _read(self, func: ast.AST) -> None:
        # A comprehension's target is its own scope's, not the function's.
        inner = {
            id(name)
            for node in walk(func)
            if isinstance(node, ast.comprehension)
            for name in walk(node.target)
        }
        self._iterables = _loop_iterables(func, self.dicts)
        self._aliases = _element_aliases(func, self.dicts)
        self._keyed = {
            id(node): held
            for node in own_nodes(func)
            if isinstance(node, ast.Call)
            and _setattr_parts(node) is not None
            and (held := keyed_setattr(func, node)) is not None
        }
        for node in own_nodes(func):
            if (
                isinstance(node, ast.AugAssign)
                and not self.deciding
                and not (isinstance(node.op, ast.Add) and _SEQUENCE in self._augmented_kinds(node))
                and not (self.unread_kept and isinstance(node.op, ast.Add) and self._augmented_kinds(node) == {None})
            ):
                # ``total += row[2]``, ``x /= 2``, ``msg += f"..."``: a value computed from the old holds none of the
                # rows (U1) -- a name's replaces it, a field of an object is written with nothing.  A field of a
                # loop's element is its container's as an assignment's is (``correct_lfn``'s ``tmp_job.nInputDataFiles
                # += 1`` for each ``tmp_job in self.jobs``): without it, a ``+=`` the reading starts from reaches no
                # parameter, and nothing later reads the field to carry it there.
                for write in self._target_writes(node.target, node):
                    self._add(write)
                    if write.steps:
                        self._into_container(write.name, write.steps, node, None, None, {write.name})
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    self._target(target, node, node.value, _same, isinstance(node, ast.AugAssign))
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                take = _keys if _is_dict(node.iter, self.dicts) else _elements
                self._target(node.target, node, node.iter, take, False)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                for name in walk(node.optional_vars):
                    if isinstance(name, ast.Name):
                        self._add(_Write(name.id, site_of(node.optional_vars)))
            elif isinstance(node, ast.ExceptHandler) and node.name:
                self._add(_Write(node.name, node))
            elif isinstance(node, ast.Delete):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self._add(_Write(target.id, node))
            elif isinstance(node, ast.NamedExpr) and id(node.target) not in inner:
                self._add(_Write(node.target.id, site_of(node), (), node.value, _same, False))
            elif isinstance(node, ast.Call):
                self._call_writes(node)

    def _call_writes(self, call: ast.Call) -> None:
        statement = site_of(call)
        if isinstance(call.func, ast.Attribute) and _callee_name(call) in callfacts.PUTTING:
            # What it puts into its receiver is asked where the write's value is (:meth:`_Reading.kept_by`): the
            # definition it lands at, a library object's method, a builtin container's of its name.
            found = _receiver_path(call)
            if found is not None:
                self._keys_put(call.func.value, statement)
                if found != _access_path(call.func.value):
                    self._add(_Write(found[0], statement, found[1], None, None, True, call))
        parts = _setattr_parts(call)
        if parts is not None:
            holder, value = parts
            found = _access_path(holder)
            if found is not None:
                base, steps = found
                attr = call.args[1]
                keyed = self._keyed.get(id(call))
                if keyed is not None:
                    # ``for key, value in params.items(): setattr(self, key, value)``: each key's value goes to the
                    # field the key names, not to any field.
                    self._add(_Write(base, statement, steps, keyed, _keyed_fields, True))
                    return
                field = (
                    ("." + attr.value,)
                    if isinstance(attr, ast.Constant) and isinstance(attr.value, str)
                    else (_ANY_FIELD,)
                )
                self._add(_Write(base, statement, steps + field, value, _same, True))
            return
        # A call that may keep what it is handed in an object named here: its definition's summary's *kept*, a
        # library object's method, a builtin container's (:meth:`_Reading.kept_by`).
        for expression in [*call.args, *(keyword.value for keyword in call.keywords)] + (
            [call.func.value] if isinstance(call.func, ast.Attribute) else []
        ):
            found = _access_path(expression)
            if found is not None:
                base, steps = found
                self._add(_Write(base, statement, steps, None, None, True, call))

    def _grow(self) -> None:
        # Which names can hold at all, read by name: only their writes are worked out.
        names = {write.name for write in self.writes if write.forced}
        values = set(self.call_values)
        changed = True
        while changed:
            changed = False
            for write in self.writes:
                if write.name not in names and (write.mentions & names or write.inner_calls & values):
                    names.add(write.name)
                    changed = True
        live = [
            write
            for write in self.writes
            if write.forced or (write.name in names and (write.mentions & names or write.inner_calls & values))
        ]
        # A write is worked out again only where a name its value is read from grew since it was last worked out:
        # with the same names it gives what it gave (what a callee keeps is summarised once for what it is handed),
        # so the writes grow as they do when every one is worked out each round.
        grown: dict[str, int] = {}
        reads = [self._reads(write) for write in live]
        last: list[Optional[tuple[int, ...]]] = [None] * len(live)
        growing = True
        while growing:
            growing = False
            for index, write in enumerate(live):
                mark = tuple(grown.get(name, 0) for name in reads[index])
                if mark == last[index]:
                    continue
                last[index] = mark
                new = write.forced | self._value(write)
                if not new <= write.paths:
                    write.paths = write.paths | new
                    self.holding.add(write.name)
                    grown[write.name] = grown.get(write.name, 0) + 1
                    growing = True

    def _reads(self, write: _Write) -> tuple[str, ...]:
        """The names *write*'s value is read from: those it mentions, and those the comprehensions around it bind
        their targets from (:meth:`_comprehension` reads a name there)."""
        names = set(write.mentions)
        looked = write.call if write.call is not None else write.source
        scope = getattr(looked, "parent", None)
        while scope is not None and scope is not self.func:
            if isinstance(scope, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                for generator in scope.generators:
                    names.update(n.id for n in walk(generator) if isinstance(n, ast.Name))
            scope = getattr(scope, "parent", None)
        return tuple(sorted(names))

    def _value(self, write: _Write) -> _Paths:
        if write.call is not None:
            kept = self.reading.kept_by(self, write.call)
            return frozenset(
                path
                for (base, steps), paths in kept.items()
                if base == write.name and steps == write.steps
                for path in _below(steps, paths)
            )
        if write.source is None or write.take is None:
            return _NOTHING
        return _below(write.steps, write.take(self.held(write.source, write.node)))

    # -- the reads -----------------------------------------------------------

    def _of_name(self, name: str, at: ast.AST) -> _Paths:
        if name not in self.holding:
            return _NOTHING
        writes = self.by_name[name]
        statement = at if isinstance(at, (ast.stmt, ast.ExceptHandler)) else site_of(at)
        reached = self.reading.surviving(self.func, name, statement, writes)
        return frozenset(path for write in writes if id(write.node) in reached for path in write.paths)

    def _comprehension(self, name: str, node: ast.AST) -> Optional[_Paths]:
        if id(node) in _outside_comprehensions(self.func):
            return None
        scope = getattr(node, "parent", None)
        while scope is not None and scope is not self.func:
            if isinstance(scope, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                for generator in scope.generators:
                    bound = {n.id for n in walk(generator.target) if isinstance(n, ast.Name)}
                    if name in bound:
                        return self._unpack_into(
                            generator.target, name, _elements(self._as_list(generator.iter, generator.iter))
                        )
            scope = getattr(scope, "parent", None)
        return None

    def _as_list(self, expression: ast.AST, at: ast.AST) -> _Paths:
        """What *expression* holds as what it is iterated for, its elements at ``[*]``: a dict's are its keys."""
        held = self.held(expression, at)
        return _below((_ALL,), _keys(held)) if _is_dict(expression, self.dicts) else held

    def _unpack_into(self, target: ast.AST, name: str, paths: _Paths) -> Optional[_Paths]:
        if isinstance(target, ast.Name):
            return paths if target.id == name else None
        if isinstance(target, (ast.Tuple, ast.List)):
            for index, element in enumerate(target.elts):
                one = element.value if isinstance(element, ast.Starred) else element
                got = self._unpack_into(one, name, _under(f"[{index}]", paths))
                if got is not None:
                    return got
        return None

    def held(self, expression: Optional[ast.AST], at: Optional[ast.AST] = None) -> _Paths:
        """The parts of *expression*'s value that hold the rows where *at* runs."""
        if expression is None:
            return _NOTHING
        at = at if at is not None else expression
        held = self.held
        if isinstance(expression, ast.Name):
            got = self._comprehension(expression.id, expression)
            return got if got is not None else self._of_name(expression.id, at)
        if isinstance(expression, ast.Attribute):
            return _under("." + expression.attr, held(expression.value, at))
        if isinstance(expression, ast.Subscript):
            if isinstance(expression.slice, ast.Slice):
                return held(expression.value, at)
            return _under(_index_step(expression.slice), held(expression.value, at))
        if isinstance(expression, ast.Tuple):
            return frozenset(
                path for index, one in enumerate(expression.elts) for path in _below((f"[{index}]",), held(one, at))
            )
        if isinstance(expression, (ast.List, ast.Set)):
            return frozenset(
                path
                for one in expression.elts
                for path in _below((_ALL,), held(one.value if isinstance(one, ast.Starred) else one, at))
            )
        if isinstance(expression, ast.Dict):
            found: set[tuple[str, ...]] = set()
            for key, value in zip(expression.keys, expression.values, strict=True):
                if key is None:
                    found |= held(value, at)
                else:
                    found |= _below((_index_step(key),), held(value, at)) | _below((_KEY,), held(key, at))
            return frozenset(found)
        if isinstance(expression, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return _below((_ALL,), held(expression.elt, at))
        if isinstance(expression, ast.DictComp):
            return _below((_ALL,), held(expression.value, at)) | _below((_KEY,), held(expression.key, at))
        if isinstance(expression, ast.BoolOp):
            return frozenset(path for value in expression.values for path in held(value, at))
        if isinstance(expression, ast.IfExp):
            return held(expression.body, at) | held(expression.orelse, at)
        if self.deciding and isinstance(expression, (ast.BinOp, ast.UnaryOp, ast.Compare, ast.JoinedStr)):
            # Made from the rows, for what they decide: any operand holding them whole.
            parts = [held(one, at) for one in ast.iter_child_nodes(expression) if isinstance(one, ast.expr)]
            if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
                return parts[0] | parts[1]
            if isinstance(expression, ast.JoinedStr):
                return _WHOLE if any(parts) else _NOTHING
            return _WHOLE if any(_whole(part) for part in parts) else _NOTHING
        # A value computed from the rows holds none of them (U1): arithmetic, a sign, a comparison, a message of
        # several values -- what reaches a call or a key from it is a number or a text, not a row nor what names one.
        if isinstance(expression, ast.BinOp):
            if not isinstance(expression.op, ast.Add):
                return _NOTHING
            # The chain ``a + b + c`` as one: a list anywhere in it makes every + of it a list's.
            operands = _summands(expression)
            parts = [held(one, at) for one in operands]
            joined = frozenset(path for part in parts for path in part)
            kinds = {_operand(one, self.names) for one in operands}
            if _SEQUENCE in kinds or any(_in_elements(part) for part in parts):
                return joined  # lists concatenated: still the rows
            if _TEXT in kinds and _NUMBER not in kinds:
                # One value made into a text carries it (``"x" + str(pandaID)``); two make a message.
                return _WHOLE if sum(1 for part in parts if part) == 1 else _NOTHING
            if self.unread_kept and kinds == {None}:
                return joined  # operands whose type is not written: held as before U1 (the crossing pass)
            return _NOTHING  # a sum of numbers, or of operands whose type is not written: not read
        if isinstance(expression, (ast.UnaryOp, ast.Compare)):
            return _NOTHING
        if isinstance(expression, ast.JoinedStr):
            formatted = [value for value in expression.values if isinstance(value, ast.FormattedValue)]
            return _WHOLE if len(formatted) == 1 and held(formatted[0], at) else _NOTHING
        if isinstance(expression, ast.FormattedValue):
            return _WHOLE if held(expression.value, at) else _NOTHING
        if isinstance(expression, (ast.Await, ast.NamedExpr, ast.Starred)):
            return held(expression.value, at)
        if isinstance(expression, ast.Call):
            return self._call_value(expression, at)
        return _NOTHING

    def _call_value(self, call: ast.Call, at: ast.AST) -> _Paths:
        if id(call) in self.call_values:
            # What the definition returned, unless the call's value is None whatever it returns -- a thread started,
            # a call forwarded, whose function's value goes where the method keeps it (:meth:`_Reading.kept_by`).
            placed = self.reading.place(self, call)
            return _NOTHING if placed is not None and placed.returns_none else self.call_values[id(call)]
        name = _callee_name(call)
        if name in callfacts.LOGGER_MAKERS:  # its tag is a log line's: the makers' `if tag is None` is no use of it
            return _NOTHING
        held = self.held
        args = [one.value if isinstance(one, ast.Starred) else one for one in call.args]
        function = callfacts.builtin_function(self.reading.calls.types, self.file, self.func, call)
        gives = function.gives if function is not None else None
        if args and (gives == callfacts.TEXT or name == _SERIALIZING):
            return _WHOLE if held(args[0], at) else _NOTHING
        if isinstance(call.func, ast.Name):
            if gives == callfacts.TELLS:
                return _NOTHING
            as_list = self._as_list
            if gives == callfacts.COPY:
                return as_list(args[0], at) if args else _NOTHING
            if gives == callfacts.DICT:
                return held(args[0], at) if args else _NOTHING
            if function is not None and gives == callfacts.ONE:
                elements, whole = callfacts.picked(function, call)
                return frozenset(
                    path
                    for part in [_elements(as_list(one, at)) for one in elements] + [held(one, at) for one in whole]
                    for path in part
                )
            if gives in (callfacts.KEPT, callfacts.MADE) and len(args) >= 2:
                return as_list(args[1], at)  # the elements kept, or what is made of each (read as the element)
            if gives == callfacts.NUMBERED and args:
                return _below((_ALL, "[1]"), _under(_ALL, as_list(args[0], at)))
            if gives == callfacts.ZIPPED:
                return frozenset(
                    path
                    for index, one in enumerate(args)
                    for path in _below((_ALL, f"[{index}]"), _under(_ALL, as_list(one, at)))
                )
            if function is not None and gives == callfacts.ATTRIBUTE and len(args) >= 2:
                attr = args[1]
                default = function.default
                beside = held(args[default], at) if default is not None and len(args) > default else _NOTHING
                if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
                    return _under("." + attr.value, held(args[0], at)) | beside
                return _any_field(held(args[0], at)) | beside
        if isinstance(call.func, ast.Attribute):
            if name in _COPIES and isinstance(call.func.value, ast.Name) and call.func.value.id == "copy":
                return held(args[0], at) if args else _NOTHING
            receiver = held(call.func.value, at)
            placed = self.reading.place(self, call) if receiver else None
            give = callfacts.taken(cast(str, name))  # an attribute's call: a name
            if not receiver and give is not None and give.key is not None and self.handed_any(call, at):
                # ``d.get(k)``, ``k`` holding them: the key chooses the value; a default handed beside it may be it.
                placed = self.reading.place(self, call)
                if not (placed is not None and placed.targets):
                    defaults = args[give.default : give.default + 1] if give.default is not None else []
                    return frozenset(path for one in defaults for path in held(one, at))
            if receiver and give is not None and not (placed is not None and placed.targets):
                # A builtin container's method no reading places, by what it hands back (callfacts.Give).
                if give.part == callfacts.VALUES:
                    return _below((_ALL,), _under(_ALL, receiver))
                if give.part == callfacts.KEYS:
                    return _below((_ALL,), _under(_KEY, receiver))
                if give.part == callfacts.ITEMS:
                    return _below((_ALL, "[0]"), _under(_KEY, receiver)) | _below((_ALL, "[1]"), _under(_ALL, receiver))
                if give.part == callfacts.ITEM:
                    return _below(("[0]",), _under(_KEY, receiver)) | _below(("[1]",), _under(_ALL, receiver))
                if give.part == callfacts.AT:
                    return _under(_ALL, receiver)
                return receiver  # a copy
        if not self.handed_any(call, at):
            return _NOTHING
        if self.reading.record.is_database(self.file, call) and self.reading.outermost(call):
            return _NOTHING
        placed = self.reading.place(self, call)
        if placed is not None and placed.targets:
            found: set[tuple[str, ...]] = set()
            for target in placed.targets:
                given = self.reading.given(self, call, placed, target)
                if not given:
                    continue
                summary = self.reading.summary(target, given)
                if target.func.name == "__init__":  # type: ignore[attr-defined]
                    found |= summary.kept.get(receiver_parameter(target) or "", _NOTHING)
                elif not placed.returns_none:
                    found |= summary.returns
            return frozenset(found)
        if args and name in _CHUNKING | _SLICING | _CHAINING:
            # An iterator helper no reading places: the first argument's elements, or every one's -- not the
            # count beside them, which the rule below would read as the whole value.
            chained = args if name in _CHAINING else args[:1]
            chained_paths = frozenset(path for one in chained for path in _elements(self._as_list(one, at)))
            return _below((_ALL, _ALL) if name in _CHUNKING else (_ALL,), chained_paths)
        # A call no reading places -- a builtin, a str method, a hole -- computes a value from what it is handed, and
        # it holds none of the rows (U1): a count, a sum, a value read again (``json.loads`` of a column), another
        # system's answer (a hole handed them is said where it is handed them: ``crosses_open``).  What carries them
        # is a conversion of one value (``int(row[0])``), a held value reshaped by its own method
        # (``tmpLFN.strip()``), one column's values joined (``",".join(ids)``) or one value formatted
        # (``"{}".format(pandaID)``).
        def holding(part: _Paths) -> bool:
            return _whole(part) or _whole(_under(_ALL, part))

        if self.deciding:
            # Made from what it is handed, for what the rows decide.
            parts = [held(one, at) for one in args] + [held(keyword.value, at) for keyword in call.keywords]
            if isinstance(call.func, ast.Attribute):
                parts.append(held(call.func.value, at))
            return _WHOLE if any(holding(part) for part in parts) else _NOTHING
        if function is not None and function.gives in callfacts.CONVERTING:
            return _WHOLE if args and holding(held(args[0], at)) else _NOTHING
        if isinstance(call.func, ast.Attribute) and name not in _READ_AGAIN:
            if holding(held(call.func.value, at)):
                return _WHOLE
            if name in ("sub", "subn") and args and len(args) <= 3:
                # ``re.sub(pattern, repl, value)`` / ``pattern.sub(repl, value)``: one value reshaped, as
                # ``value.replace(...)`` is, where it alone holds them.
                handed = [held(one, at) for one in args]
                if holding(handed[-1]) and not any(handed[:-1]):
                    return _WHOLE
            if name in callfacts.text_methods(callfacts.JOINED):
                # A text made by a separator or a template, written here or held in a name.
                handed = [held(one, at) for one in args] + [held(keyword.value, at) for keyword in call.keywords]
                holders = [part for part in handed if holding(part)]
                if len(handed) == 1 or (name == "join" and len(holders) == 1):
                    return _WHOLE if holders else _NOTHING  # one value, or one column's values ("," .join(ids))
                return _NOTHING  # a text of several values: os.path.join(a, b), "{} {}".format(a, b)
        if (
            self.unread_kept
            and _unread_call(call, name, function)
            and not self.reading.record.is_database(self.file, call)
        ):
            parts = [held(one, at) for one in args] + [held(keyword.value, at) for keyword in call.keywords]
            if isinstance(call.func, ast.Attribute):
                parts.append(held(call.func.value, at))
            return _WHOLE if any(holding(part) for part in parts) else _NOTHING
        return _NOTHING

    def handed_any(self, call: ast.Call, at: Optional[ast.AST] = None) -> bool:
        """Whether an argument of *call*, or the object it is made on, holds a part of the rows."""
        at = at if at is not None else call
        if any(self.held(one.value if isinstance(one, ast.Starred) else one, at) for one in call.args):
            return True
        if any(self.held(keyword.value, at) for keyword in call.keywords):
            return True
        return isinstance(call.func, ast.Attribute) and bool(self.held(call.func.value, at))

    def handed_bound(self, call: ast.Call) -> list[ast.Attribute]:
        """The methods *call* is handed bound to an object that holds a part of the rows, not called:
        ``multiprocessing.Process(target=self.run)`` hands ``run`` the object ``self`` is -- AdderThread holding the
        job output reports it was built with (:meth:`_Crossings.into` enters them with it)."""
        found = []
        for argument in [*call.args, *(keyword.value for keyword in call.keywords)]:
            value = argument.value if isinstance(argument, ast.Starred) else argument
            if isinstance(value, ast.Attribute) and self.held(value.value, call) and not self.held(value, call):
                found.append(value)
        return found

    def follows(self, call: ast.Call) -> bool:
        """Whether a walk carrying the rows follows *call*: it is handed a part of them (:meth:`handed_any`), or a
        method bound to an object holding them (:meth:`handed_bound`)."""
        return self.handed_any(call) or bool(self.handed_bound(call))

    def returns(self) -> _Paths:
        """What a call of the function gives back of the rows: its returns, and a generator's yields as elements."""
        found: set[tuple[str, ...]] = set()
        ruled = self.reading.ruled.get(id(self.func), frozenset())
        for node in own_nodes(self.func):
            if isinstance(node, ast.Return) and node.value is not None and id(node) not in ruled:
                found |= self.held(node.value, node)
            elif isinstance(node, ast.Yield) and node.value is not None:
                found |= _below((_ALL,), self.held(node.value, node))
            elif isinstance(node, ast.YieldFrom):
                found |= self.held(node.value, node)
        return frozenset(found)

    def kept(self) -> dict[str, _Paths]:
        """``{parameter: paths}`` its writes put into what a parameter (the receiver among them) names: a write at
        steps of it, or a call keeping something in it."""
        arguments = getattr(self.func, "args", None)
        names = set()
        if arguments is not None:
            names = {one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}
        found: dict[str, _Paths] = {}
        for write in self.writes:
            if write.name in names and (write.steps or write.call is not None) and write.adds and write.paths:
                found[write.name] = found.get(write.name, _NOTHING) | write.paths
        return found


class _Reading:
    """What each definition does with what a call hands it, read once a build: a summary per (definition, the class
    it is bound to, the parts each parameter is given), and whether it reads them.

    A function **reads** what it is handed where its value decides something there: a test on it whole (``if
    rows:``), an index it chooses, a call that uses it -- the database's (a bind), a method of the value
    (``job.valuesMap()``), a function owning no junction that reads it in its body; else what a call makes of it is
    read where that goes.  Not a read: a log line (:data:`callfacts.LOG_METHODS`, :data:`callfacts.LOGGER_MAKERS`), a
    builtin telling nothing of it, a copy, a value put into a container or handed on -- to a name, a loop, a
    ``return``, the caller.
    A definition is read while it is read: a call of itself gets nothing back and reads nothing.
    """

    def __init__(self, calls: Calls, owners: set[str], record: "ReachGraph", unread_kept: bool = False):
        self.calls, self.owners, self.record = calls, owners, record
        self.unread_kept = unread_kept
        #: ``{owner: "<version> <route>"}`` of the API endpoints: what one returns goes into the request's answer.
        self.replying: dict[str, str] = {}
        #: ``{id(function): ids of its returns}`` no run on the way asked takes (:func:`returned_under`): left out of
        #: what a call of it gives back.
        self.ruled: dict[int, frozenset[int]] = {}
        #: The names junction owners' functions have: where a hole spelled ``x.f(...)`` could land at one.
        self.owner_names = {bare_name(owner) for owner in owners}
        self._summaries: dict[tuple, _Summary] = {}
        self._reads: dict[tuple, bool] = {}
        self._placed: dict[tuple, Optional[Placed]] = {}
        self._meanings: dict[tuple, callfacts.Meaning] = {}
        #: Keyed by node ids, each holding the node, so that no id is reused while the build runs.
        self._writes: dict[tuple[int, bool], tuple[ast.AST, list[_Write]]] = {}
        self._dicts: dict[int, tuple[ast.AST, frozenset[str]]] = {}
        self._names: dict[int, tuple[ast.AST, dict[str, str]]] = {}
        self._surviving: dict[tuple, set[int]] = {}
        self._nested: dict[int, tuple[ast.AST, set[int]]] = {}

    def writes_of(self, func: ast.AST, deciding: bool = False) -> list[_Write]:
        held = self._writes.get((id(func), deciding))
        if held is None:
            held = self._writes[(id(func), deciding)] = (
                func, _PathCarry.read_writes(func, self.dicts_of(func), deciding, self.unread_kept, self.names_of(func))
            )
        return held[1]

    def names_of(self, func: ast.AST) -> dict[str, str]:
        """What *func*'s names are, for a ``+`` of them (:func:`_name_kinds`)."""
        held = self._names.get(id(func))
        if held is None:
            held = self._names[id(func)] = (func, _name_kinds(func))
        return held[1]

    def dicts_of(self, func: ast.AST) -> frozenset[str]:
        """The names *func* holds dicts in (:func:`_dict_names`)."""
        held = self._dicts.get(id(func))
        if held is None:
            held = self._dicts[id(func)] = (func, _dict_names(func))
        return held[1]

    def surviving(self, func: ast.AST, name: str, statement: ast.AST, writes: list[_Write]) -> set[int]:
        """The ids of *name*'s writes that reach *statement* as *func* runs."""
        key = (id(func), name, id(statement))
        reached = self._surviving.get(key)
        if reached is None:
            nodes = {id(write.node): write.node for write in writes if write.node is not None}
            adds = {id(write.node): write.node for write in writes if write.adds and write.node is not None}
            reached = {
                id(node) for node in surviving_writes(list(nodes.values()), statement, list(adds.values()), as_run=True)
            }
            self._surviving[key] = reached
        return reached

    def outermost(self, call: ast.Call) -> bool:
        """Whether *call* is not inside another call of its statement (its arguments, keywords or callee)."""
        statement = site_of(call)
        nested = self._nested.get(id(statement))
        if nested is None:
            nested = self._nested[id(statement)] = (
                statement,
                {
                    id(inner)
                    for outer in walk(statement)
                    if isinstance(outer, ast.Call)
                    for inner in walk(outer)
                    if inner is not outer and isinstance(inner, ast.Call)
                },
            )
        return id(call) not in nested[1]

    def place(self, carry: _PathCarry, call: ast.Call) -> Optional[Placed]:
        """Where *call* lands (:meth:`Calls.callees`); ``None`` for the database's call or one no reading places."""
        key = (id(call), carry.bound)
        if key not in self._placed:
            if self.record.is_database(carry.file, call):
                self._placed[key] = None
            else:
                try:
                    self._placed[key] = self.calls.callees(carry.file, carry.func, call, carry.bound)
                except Exception:  # noqa: BLE001 -- the record has the call as a hole
                    self._placed[key] = None
        return self._placed[key]

    def given(
        self, carry: _PathCarry, call: ast.Call, placed: Placed, target: Target, everything: bool = False
    ) -> dict[str, _Paths]:
        """``{parameter: paths}`` *call* hands *target* of what *carry* holds -- all of it, *everything*: the call
        running the statement, its rows what the call makes."""
        try:
            handed = self.calls.handed(CallSite(carry.file, carry.func, call), target)
        except Exception:  # noqa: BLE001 -- the record has the call as a hole
            return {}
        got: dict[str, _Paths] = {}
        for name, value in handed.items():
            if value is None:
                continue
            paths = _WHOLE if everything else carry.held(value, call)
            if paths:
                got[name] = paths
        spread = any(isinstance(one, ast.Starred) for one in call.args) or any(
            keyword.arg is None for keyword in call.keywords
        )
        if spread and (
            everything
            or any(carry.held(one, call) for one in call.args)
            or any(carry.held(keyword.value, call) for keyword in call.keywords)
        ):
            for name, value in handed.items():
                if value is None:
                    got[name] = _WHOLE
        made_on = self._made_on(carry, call, placed)
        if made_on is not None:
            receiver = receiver_parameter(target)
            paths = _WHOLE if everything else carry.held(made_on, call)
            if receiver is not None and paths:
                got[receiver] = paths
        return got

    def _made_on(self, carry: _PathCarry, call: ast.Call, placed: Placed) -> Optional[ast.expr]:
        """The object *call*'s targets run on, as *carry*'s function names it: its receiver, or for a call forwarded
        the object the function was read off (:meth:`Calls.made_on`: ``global_task_buffer``, not ``timed_method``);
        ``None`` for a method read off a class, handed its object as an argument."""
        if placed.on_class or not isinstance(call.func, ast.Attribute):
            return None
        if placed.forwarded:
            return self.calls.made_on(carry.file, carry.func, call)
        return call.func.value

    def _key(self, target: Target, given: dict[str, _Paths]) -> tuple:
        return (target.file, target.func.lineno, target.bound, frozenset(given.items()))  # type: ignore[attr-defined]

    def carry(self, target: Target, given: dict[str, _Paths]) -> _PathCarry:
        return _PathCarry(self, target.file, target.func, target.bound, seeds=given)

    def summary(self, target: Target, given: dict[str, _Paths]) -> _Summary:
        key = self._key(target, given)
        got = self._summaries.get(key)
        if got is not None:
            return got
        self._summaries[key] = _Summary(_NOTHING, {}, None)
        carry = self.carry(target, given)
        got = _Summary(carry.returns(), carry.kept(), carry)
        self._summaries[key] = got
        return got

    def meaning(self, carry: _PathCarry, call: ast.Call) -> callfacts.Meaning:
        """What *call* does (:func:`callfacts.meaning`); nothing said of the database's call or one no reading
        places."""
        key = (id(call), carry.bound)
        if key not in self._meanings:
            placed = self.place(carry, call)
            if callfacts.round_trip(call) is None and placed is None:
                self._meanings[key] = callfacts.Meaning(callfacts.UNKNOWN)
            else:
                self._meanings[key] = callfacts.meaning(
                    self.calls, carry.file, carry.func, call, placed, carry.bound
                )
        return self._meanings[key]

    def kept_by(self, carry: _PathCarry, call: ast.Call) -> dict[tuple[str, tuple[str, ...]], _Paths]:
        """``{(name, steps): paths}`` what *call* puts into the objects *carry*'s function names, as
        :func:`callfacts.meaning` reads it: what the definitions it lands at keep (their summaries), the object a
        protocol copies into, what a library object's or a builtin container's method puts into its object -- and
        what a call forwarded keeps of its function's value in the object it is made on (:attr:`Placed.kept_at`):
        ``timed_method.result`` holds what ``peekJobs`` returned once ``timed_method.run(...)`` has."""
        found = self._kept_by(carry, call)
        for where, paths in self._forwarded_kept(carry, call).items():
            found[where] = found.get(where, _NOTHING) | paths
        return found

    def _forwarded_kept(self, carry: _PathCarry, call: ast.Call) -> dict[tuple[str, tuple[str, ...]], _Paths]:
        if not isinstance(call.func, ast.Attribute):
            return {}
        placed = self.place(carry, call)
        where = _access_path(call.func.value)
        if placed is None or not placed.kept_at or where is None:
            return {}
        if id(call) in carry.call_values:
            value = carry.call_values[id(call)]
        else:
            value = frozenset(
                path
                for target in placed.targets
                if (given := self.given(carry, call, placed, target))
                for path in self.summary(target, given).returns
            )
        return {where: _below(("." + placed.kept_at,), value)} if value else {}

    def _kept_by(self, carry: _PathCarry, call: ast.Call) -> dict[tuple[str, tuple[str, ...]], _Paths]:
        name = _callee_name(call)
        if name in callfacts.LOG_METHODS or name in callfacts.LOGGER_MAKERS:
            return {}
        # The pickle round trip copies what ``y`` holds, whatever ``y.__getstate__()`` is read as.
        copied = callfacts.round_trip(call)
        if copied is None and not carry.handed_any(call):
            return {}
        meant = self.meaning(carry, call)
        if meant.kind != callfacts.DEFINITION:
            where = _receiver_path(call) if isinstance(call.func, ast.Attribute) else None
            if where is None:
                return {}
            if meant.kind == callfacts.PROTOCOL and meant.copied_from is not None:
                held = carry.held(meant.copied_from, call)
            elif meant.method is not None:
                held = _NOTHING
                for value, put, _key, _keyword in callfacts.put_arguments(meant.method, call):
                    held |= _put_paths(put, carry.held(value, call))
            else:
                return {}
            return {where: held} if held else {}
        placed = self.place(carry, call)
        if placed is None:
            return {}
        found: dict[tuple[str, tuple[str, ...]], _Paths] = {}
        for target in placed.targets:
            given = self.given(carry, call, placed, target)
            if not given:
                continue
            summary = self.summary(target, given)
            if not summary.kept:
                continue
            try:
                handed = dict(self.calls.handed(CallSite(carry.file, carry.func, call), target))
            except Exception:  # noqa: BLE001 -- the record has the call as a hole
                continue
            receiver = receiver_parameter(target)
            made_on = self._made_on(carry, call, placed)
            if receiver is not None and made_on is not None:
                handed[receiver] = made_on
            for parameter, paths in summary.kept.items():
                handed_value = handed.get(parameter)
                where = _access_path(handed_value) if handed_value is not None else None
                if where is not None:
                    found[where] = found.get(where, _NOTHING) | paths
        return found

    # -- whether a definition reads what it is handed ----------------------------

    def reads(self, target: Target, given: dict[str, _Paths]) -> bool:
        key = self._key(target, given)
        if key in self._reads:
            return self._reads[key]
        self._reads[key] = False
        got = self.reads_in(_PathCarry(self, target.file, target.func, target.bound, seeds=given, deciding=True))
        self._reads[key] = got
        return got

    def reads_in(self, carry: _PathCarry) -> bool:
        """Whether *carry*'s function reads a part of the rows it holds -- read for what they decide
        (:attr:`_PathCarry.deciding`): a test on a value computed from them reads them."""
        if not carry.deciding:
            seeds, start = carry._made
            carry = _PathCarry(
                self, carry.file, carry.func, carry.bound, seeds=seeds, start=start, call_values=carry.call_values,
                deciding=True,
            )
        for node in own_nodes(carry.func):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                # ``x.m(...)`` on what holds them: ``x.m`` itself is no part they are held in (job.valuesMap()).
                if carry.held(node.func.value, node) and self._method_reads(carry, node):
                    return True
                continue
            if not isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)) or not isinstance(
                getattr(node, "ctx", None), ast.Load
            ):
                continue
            parent = getattr(node, "parent", None)
            if (
                isinstance(parent, ast.Attribute)
                and isinstance(called := getattr(parent, "parent", None), ast.Call)
                and called.func is parent
            ):
                continue  # a method's receiver: read above, at its call
            if isinstance(parent, (ast.Attribute, ast.Subscript)) and parent.value is node:
                continue  # judged at the longer path
            if carry.held(node, node) and self._use_reads(carry, node):
                return True
        return False

    def _use_reads(self, carry: _PathCarry, node: ast.AST) -> bool:
        """Whether the use *node* is put to reads it: up through what forms a value, to where it goes."""
        child, parent = node, getattr(node, "parent", None)
        while parent is not None:
            if isinstance(parent, ast.Call):
                if child is parent.func:
                    return self._method_reads(carry, parent)
                return self._argument_reads(carry, parent, child)
            if isinstance(parent, ast.Attribute) and parent.value is child:
                if isinstance(called := getattr(parent, "parent", None), ast.Call) and called.func is parent:
                    return self._method_reads(carry, called)
                return False  # a field the path does not hold (held() read it as such)
            if isinstance(parent, ast.Subscript):
                if parent.slice is child:
                    return _whole(carry.held(child, child))  # an index: the rows choose
                child, parent = parent, getattr(parent, "parent", None)
                continue
            if isinstance(parent, (ast.If, ast.While, ast.Assert, ast.IfExp)) and child is parent.test:
                return _whole(carry.held(child, child))
            if isinstance(parent, ast.comprehension) and child in parent.ifs:
                return _whole(carry.held(child, child))
            if isinstance(parent, ast.comprehension) and child is parent.iter:
                child, parent = parent, getattr(parent, "parent", None)
                continue
            if isinstance(
                parent,
                (
                    ast.Compare,
                    ast.UnaryOp,
                    ast.BinOp,
                    ast.BoolOp,
                    ast.IfExp,
                    ast.Tuple,
                    ast.List,
                    ast.Set,
                    ast.Dict,
                    ast.Starred,
                    ast.JoinedStr,
                    ast.FormattedValue,
                    ast.Await,
                    ast.NamedExpr,
                    ast.keyword,
                    ast.ListComp,
                    ast.SetComp,
                    ast.GeneratorExp,
                    ast.DictComp,
                ),
            ):
                child, parent = parent, getattr(parent, "parent", None)
                continue
            # Handed on -- to a name, the loop, the caller -- or dropped: read where that is used.
            return False
        return False

    def _argument_reads(self, carry: _PathCarry, call: ast.Call, child: ast.AST) -> bool:
        name = _callee_name(call)
        if name in callfacts.LOG_METHODS or name in callfacts.LOGGER_MAKERS:
            return False
        function = callfacts.builtin_function(self.calls.types, carry.file, carry.func, call)
        if function is not None and function.gives == callfacts.TELLS:
            return False
        if isinstance(call.func, ast.Attribute) and self._puts_or_copies(carry, call):
            return False  # put into a container, or copied: read where that is used
        if (
            name in _COPIES
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "copy"
        ):
            return False
        if function is not None and function.gives in callfacts.HANDING_ON:
            return self._use_reads(carry, call)  # a builtin handing on what it is handed, or a part of it
        return self._call_reads(carry, call)

    def _method_reads(self, carry: _PathCarry, call: ast.Call) -> bool:
        name = _callee_name(call)
        if name in callfacts.LOG_METHODS or name in callfacts.LOGGER_MAKERS:
            return False
        if callfacts.round_trip(call) is not None or _state_handed_across(call):
            return False  # pickle's round trip, either half: a copy, read where the copy is used
        placed = self.place(carry, call)
        if placed is not None and placed.targets:
            return self._call_reads(carry, call)
        if name in callfacts.TAKING:
            return self._use_reads(carry, call)
        if self._puts_or_copies(carry, call):
            return False
        return self._call_reads(carry, call)

    def _puts_or_copies(self, carry: _PathCarry, call: ast.Call) -> bool:
        """Whether *call* is a builtin container's method putting into it, by its type or, where that cannot be
        said, by its name, or a copy by a protocol (:func:`callfacts.meaning`): what it is handed is read where its
        receiver is."""
        meant = self.meaning(carry, call)
        if meant.kind == callfacts.PROTOCOL:
            return True
        return meant.kind in (callfacts.BUILTIN, callfacts.ASSUMED) and bool(meant.method and meant.method.puts)

    def _call_reads(self, carry: _PathCarry, call: ast.Call) -> bool:
        """A call handed what holds them: the database reads it (a bind is a use); a function owning no junction
        reads it where its body does; otherwise what the call makes of it is read where that goes."""
        if self.record.is_database(carry.file, call):
            return True
        placed = self.place(carry, call)
        if placed is not None and placed.targets:
            for target in placed.targets:
                given = self.given(carry, call, placed, target)
                if given and target.owner not in self.owners and self.reads(target, given):
                    return True
        return bool(carry.held(call, call)) and self._use_reads(carry, call)


@dataclasses.dataclass
class _Landing:
    """Where the walk carrying a statement's rows (:class:`_Crossings`) reached a call the reach record reads as the
    database through calls: the call and its function, the way there, and where the rows sit in what it binds."""

    file: str
    func: ast.AST
    call: ast.Call
    #: ``(kind, file, func, call)`` per step, the first in the statement's own function: ``"into"`` a call followed
    #: down, ``"back"`` a caller's call the rows are returned to.
    way: tuple
    #: ``{bind key without its colon: the paths of the rows under it}`` (:func:`_bind_holdings`).
    held: dict[str, _Paths]
    #: The same, per select item by its position, from the walks seeded with each (:func:`_item_landings`).
    items: dict[int, dict[str, _Paths]] = dataclasses.field(default_factory=dict)
    #: The function of the statement whose rows these are: the way's first step is a caller's where the rows were
    #: returned before they went down.
    origin: Optional[ast.AST] = None

    def key(self) -> tuple:
        """The same landing in another walk of the statement: its call by the same way."""
        return id(self.call), tuple((kind, id(func), id(call)) for kind, _file, func, call in self.way)


def _bind_holdings(carry: _PathCarry, call: ast.Call) -> dict[str, _Paths]:
    """Where *carry*'s rows sit in each bind *call* hands the database, the text (its first argument) aside: ``{key
    without its colon: the paths under it}`` of a map, ``""`` for one held whole; each map of a list alike."""
    found: dict[str, set[tuple[str, ...]]] = {}
    handed = [one.value if isinstance(one, ast.Starred) else one for one in call.args[1:]]
    for value in [*handed, *(keyword.value for keyword in call.keywords)]:
        for path in carry.held(value, call):
            steps = [step for step in path if step != _ALL] if path[:1] == (_ALL,) else list(path)
            if not steps:
                found.setdefault("", set()).add(())
            elif steps[0].startswith("['") and steps[0].endswith("']"):
                found.setdefault(steps[0][2:-2].lstrip(":"), set()).add(tuple(steps[1:]))
    return {key: frozenset(paths) for key, paths in found.items()}


class _Crossings:
    """Where the rows one statement keeps reach a junction that reads them, read through the corpus's calls.

    A call lands where :meth:`Calls.callees` places it and a function is called from where :meth:`Calls.callers`
    finds it -- the reading the reach record and the walk have, not a name.  A call is followed where it is handed a
    part of the rows (:meth:`_PathCarry.handed_any`), the call running the statement with all of it.  **A junction's
    owner it lands at is a crossing where it reads the part it is handed** (:meth:`_Reading.reads`); one that does
    not -- it logs it, stores it, hands it on -- is gone through as any other function is: the parameters given
    parts hold them there, the object it is made on among them, and each call it makes with them is read the same
    way.  Each definition is entered once a statement for what it is handed (the class it is bound to and the parts
    each parameter is given), and a call the record reads as the database is not followed: what a statement hands
    the database is another run's input.

    Back to a caller: the rows a function returns are what the call there gives, and the caller is read with that
    value -- a junction's owner reading it is a crossing (it is still followed on), the calls handed a part of it
    are followed, and where it returns them its callers are read in turn.  ``TaskBuffer.getConfigValue`` returns
    what ``proxy.getConfigValue`` returned, and ``AtlasAnalJobBroker`` is where the value goes.

    A call on the way that this reading cannot place -- a hole of the reach record -- is kept in :attr:`open`, as
    the record names it, where it could land at a junction: ``x.f(...)`` lands at a definition named ``f``, if in
    the corpus at all, so one whose name no junction owner's function has is no way to one -- ``tmpLogger.error``,
    ``self.logger.debug``.  A plain name called is a hole whatever it spells -- the value of a local or a parameter
    -- and is kept.  So is a caller this reading cannot place, on the way back: a hole spelled ``x.f(...)``, ``f``
    the returning function's name, may be one more -- ``insert_step_task``'s task id goes back through
    ``TaskBuffer`` to ``self.tbif.insert_step_task(...)`` in ``PandaTaskStepHandler.submit_target``, a receiver
    declared ``Any``.
    """

    def __init__(
        self, reading: _Reading, landing: bool = False, routed: bool = False, returning: frozenset[str] = frozenset()
    ):
        self.reading = reading
        #: Whether to keep where the rows reach the database through calls (:attr:`landings`).
        self.landing = landing
        #: The owners of the module's functions whose answers are asked -- an API's endpoints: the paths of the rows
        #: each returns (:attr:`returned`), and the holes met on the way (:attr:`met`).
        self.returning = returning
        self.returned: dict[str, set[tuple[str, ...]]] = {}
        #: ``(owner, line, callee)`` of each hole on the way as :attr:`open` has them, but every hole handed a part
        #: of the rows: what of them comes back is asked, not what reads them.  Kept only with *returning*.
        self.met: dict[tuple[str, int, str], None] = {}
        #: Whether to keep each found owner's ways back up (:attr:`ways`): only :func:`attach_crossings`' walk reads
        #: them, and the key sources' walks, many more, keep them for nothing.
        self.routed = routed
        #: The junction owners the rows reach and read them; those found on the way back too.
        self.found: set[str] = set()
        self.found_back: set[str] = set()
        #: ``(owner, line, callee)`` of each hole on the way, as the reach record spells it.
        self.open: dict[tuple[str, int, str], None] = {}
        self._entered: set[tuple] = set()
        self._returned: set[tuple] = set()
        self._backing = 0
        #: Where the rows reached the database through calls (:class:`_Landing`), and the way the walk is on now.
        self.landings: list[_Landing] = []
        self._way: list[tuple[str, str, ast.AST, ast.Call]] = []
        #: Each found owner's ways back up: the ``file:line`` of each caller's call the rows went back through, in
        #: order, as a route's chain spells it (``()`` for one reached from the statement's function).
        self.ways: dict[str, set[tuple[str, ...]]] = {}
        #: Each function gone through or back to (its ``_entered`` / ``_returned`` key): the owners found beneath it,
        #: each with the way back up from it there -- what a way that reaches it again, and is not walked again,
        #: reaches too.  And the ones being walked now, with how far back up the walk was when it went in.
        self._beneath: dict[tuple, set[tuple[str, tuple[str, ...]]]] = {}
        self._walking: list[tuple[tuple, int]] = []

    def _cross(self, owner: str) -> None:
        self.found.add(owner)
        if self._backing:
            self.found_back.add(owner)
        if self.routed:
            self._reached(owner, self._back_up())

    def _back_up(self) -> tuple[str, ...]:
        """The way back up the walk is on now (:attr:`ways`)."""
        return tuple(f"{file}:{call.lineno}" for kind, file, _func, call in self._way if kind == "back")

    def _reached(self, owner: str, way: tuple[str, ...]) -> None:
        self.ways.setdefault(owner, set()).add(way)
        for key, depth in self._walking:
            self._beneath[key].add((owner, way[depth:]))

    def _again(self, key: tuple) -> None:
        """A function the walk does not go through again, reached by another way: what it reached is reached by this
        one too.  Not where the walk is in it now: what it reaches is found under the way that went in, whose start
        this one has."""
        if not self.routed or any(walking == key for walking, _depth in self._walking):
            return
        way = self._back_up()
        for owner, rest in self._beneath.get(key, ()):
            self._reached(owner, way + rest)

    @contextlib.contextmanager
    def _going(self, key: tuple) -> Iterator[None]:
        if not self.routed:
            yield
            return
        self._beneath[key] = set()
        self._walking.append((key, len(self._back_up())))
        try:
            yield
        finally:
            self._walking.pop()

    def into(self, carry: _PathCarry, call: ast.Call, everything: bool = False) -> None:
        """Follow *call*, made in *carry*'s function, handed what *carry* holds there -- all of it, *everything* --
        and each method it is handed bound to an object holding a part of them (:meth:`_PathCarry.handed_bound`),
        entered as a call of the method would be, its object what the receiver holds: the reach record's
        ``handed`` edge, ``Process(target=self.run)`` to ``run``."""
        reading = self.reading
        if reading.record.is_database(carry.file, call):
            if self.landing and self._way:
                self.landings.append(
                    _Landing(carry.file, carry.func, call, tuple(self._way), _bind_holdings(carry, call))
                )
            return
        hole = reading.record.hole_at(carry.file, call)
        if hole is not None and (not isinstance(call.func, ast.Attribute) or call.func.attr in reading.owner_names):
            self.open[hole] = None
        if hole is not None and self.returning:
            self.met[hole] = None
        for value in carry.handed_bound(call) if not everything else ():
            try:
                bound = reading.calls.named_callables(carry.file, carry.func, value, carry.bound)
            except Exception:  # noqa: BLE001 -- the record has the call as a hole
                bound = ()
            paths = carry.held(value.value, call)
            for target in bound:
                receiver = receiver_parameter(target)
                if receiver is not None:
                    self._enter(carry, call, target, {receiver: paths})
        placed = reading.place(carry, call)
        if placed is None:
            return
        for target in placed.targets:
            given = reading.given(carry, call, placed, target, everything)
            if given:
                self._enter(carry, call, target, given)

    def _enter(self, carry: _PathCarry, call: ast.Call, target: Target, given: dict[str, _Paths]) -> None:
        """*target*, which *call* in *carry*'s function runs, given *given*: a crossing where it is a junction's
        owner reading them, else gone through."""
        reading = self.reading
        self._way.append(("into", carry.file, carry.func, call))
        try:
            if target.owner in reading.owners and reading.reads(target, given):
                self._cross(target.owner)
                if self.landing:
                    self._land_in(target, given)
                return
            self._through(target, given)
        finally:
            self._way.pop()

    def _land_in(self, target: Target, given: dict[str, _Paths]) -> None:
        """Where what a junction's owner crossed to is given reaches the database in its own statements: not gone
        through, the owner's other calls are not followed, but a statement it runs with them in a bind is a
        :class:`_Landing` as one in a function gone through is."""
        key = ("landed", self.reading._key(target, given))
        if key in self._entered:
            return
        self._entered.add(key)
        carry = self.reading.summary(target, given).carry or self.reading.carry(target, given)
        for call in _own_calls(target.func):
            if self.reading.record.is_database(target.file, call) and carry.handed_any(call):
                self.landings.append(
                    _Landing(target.file, target.func, call, tuple(self._way), _bind_holdings(carry, call))
                )

    def _through(self, target: Target, given: dict[str, _Paths]) -> None:
        key = self.reading._key(target, given)
        if key in self._entered:
            self._again(("through", key))
            return
        self._entered.add(key)
        carry = self.reading.summary(target, given).carry or self.reading.carry(target, given)
        with self._going(("through", key)):
            for call in _own_calls(target.func):
                if carry.follows(call):
                    self.into(carry, call)

    def back(self, file: str, func: ast.AST, paths: _Paths) -> None:
        """Follow the parts *paths* of the rows *func* returns into each of its callers."""
        key = (file, func.lineno, paths)  # type: ignore[attr-defined]
        if key in self._returned:
            self._again(("back", key))
            return
        self._returned.add(key)
        owner = f"{file}::{def_name(func)}"
        if owner in self.returning and isinstance(getattr(func, "parent", None), ast.Module):
            self.returned.setdefault(owner, set()).update(paths)
        reading = self.reading
        for hole in reading.record.holes_spelled(func.name):  # type: ignore[attr-defined]
            self.open[hole] = None
            if self.returning:
                self.met[hole] = None
        held = reading.calls.types.method_class(file, func)
        self._backing += 1
        with self._going(("back", key)):
            for site in reading.calls.callers(Target(file, func, held[1] if held is not None else None)):
                # A call in a module's own body has no caller to hand the rows on to, and a function calling itself
                # is not where they go next.
                if site.in_module or (site.file == file and site.func is func):
                    continue
                self._way.append(("back", site.file, site.func, site.call))
                try:
                    carry = _PathCarry(reading, site.file, site.func, (), call_values={id(site.call): paths})
                    owner = f"{site.file}::{def_name(site.func)}"
                    if owner in reading.owners and reading.reads_in(carry):
                        self._cross(owner)
                    for call in _own_calls(site.func):
                        if call is not site.call and carry.follows(call):
                            self.into(carry, call)
                    returned = carry.returns()
                    if returned:
                        self.back(site.file, site.func, returned)
                finally:
                    self._way.pop()
        self._backing -= 1


def _walk(
    reading: _Reading,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    site: ReadSiteNode,
    item: Optional[int] = None,
    landing: bool = False,
    routed: bool = False,
    returning: frozenset[str] = frozenset(),
) -> tuple[_Crossings, _Paths]:
    """Carry *site*'s rows on from its statement in *func* (:func:`attach_crossings`) -- with *item*, that select item
    of them alone (:class:`_PathCarry`), with *landing* keeping where they reach the database through calls, with
    *routed* each found owner's ways back up (:attr:`_Crossings.ways`), with *returning* what the functions it names
    return of them (:attr:`_Crossings.returned`): the walk, and what *func* returns of them."""
    file, line = site.anchor.file, site.anchor.line_start
    rows = _rows_written(func, line, site.region[1])
    carry = _PathCarry(reading, file, func, (), start=rows, item=item)
    crossings = _Crossings(reading, landing, routed, returning)
    for call in _own_calls(func):
        if call.lineno == line:
            # The call running the statement, followed with all it hands:
            # ``do_preassign`` hands its statement to ``JediTaskBuffer.
            # queryTasksToPreassign_JEDI``, which hands it to the proxy that
            # updates the tasks it picks.
            crossings.into(carry, call, everything=True)
        elif rows and carry.follows(call):
            crossings.into(carry, call)
    returned = carry.returns() if rows else _NOTHING
    if returned:
        crossings.back(file, func, returned)
    return crossings, returned


def _own_run(landing: _Landing, func: ast.AST, site: ReadSiteNode) -> bool:
    """Whether *landing* is *site*'s statement's own run, handed on by the call running it."""
    kind, _file, first, call = landing.way[0]
    return kind == "into" and first is func and call.lineno == site.anchor.line_start


def _item_landings(
    reading: _Reading, func: ast.FunctionDef | ast.AsyncFunctionDef, site: ReadSiteNode, found: list[_Landing]
) -> None:
    """Fill each of *found*'s :attr:`_Landing.items`: *site*'s rows walked again once per select item, each seeded
    alone, where one holds a bind by key."""
    if not any(key for landing in found for key in landing.held):
        return
    for number in _positions(_select_lists(func, site)):
        crossings, _returned = _walk(reading, func, site, number, landing=True)
        by = {landing.key(): landing.held for landing in crossings.landings}
        for landing in found:
            held = by.get(landing.key())
            if held is not None:
                landing.items[number] = held


def _select_lists(func: ast.AST, site: ReadSiteNode) -> tuple[tuple[sqltext.SelectItem, ...], ...]:
    """*site*'s select lists (:func:`sqltext.select_items`): each distinct one the texts its run has give where read
    as a tree, in the runs' order.  One line's texts can differ -- a hole spelled ``{}`` on some passes and ``{},{}``
    on others, a table chosen by an ``if`` -- and a value's column is read on each."""
    line = site.anchor.line_start
    runs = [run for run in sql.executions(func) if run.call.lineno == line]  # type: ignore[arg-type]
    return tuple(dict.fromkeys(items for run in runs if (items := sqltext.select_items(run.reading)) is not None))


def _positions(lists: tuple[tuple[sqltext.SelectItem, ...], ...]) -> list[int]:
    """The places in a row at which one of *lists* has an item not after a hole: each is carried on its own."""
    return [
        number
        for number in range(max(map(len, lists), default=0))
        if any(number < len(items) and items[number].kind != sqltext.ITEM_AFTER_HOLE for items in lists)
    ]


def _column_choice(
    lists: tuple[tuple[sqltext.SelectItem, ...], ...],
    held: list[int],
    value: Optional[ast.AST],
    site: ReadSiteNode,
    subject_of: Callable[[str], str],
) -> tuple[str, str, str]:
    """``(table.column, its subject, "")`` of the select item of *site*'s rows a bind's *value* is, the places whose
    carry holds it whole being *held* -- chosen on each of its select *lists* and said where all agree, the subject by
    *subject_of*; where they give columns of one subject, ``("", it, KEY_COLUMN_TEXTS)`` (a hole read per table:
    ``jobsActive4``'s or ``jobsDefined4``'s ``PandaID``, ``JobSpec.PandaID``); or ``("", "", why not)``
    (:data:`KEY_COLUMN_STAR` ...)."""
    if not lists:
        return "", "", KEY_COLUMN_UNREAD
    chosen = {
        _item_choice(items, [number for number in held if number < len(items)], value, site) for items in lists
    }
    if len(chosen) == 1:
        column, why = chosen.pop()
        return column, subject_of(column), why
    subjects = {subject_of(column) for column, _why in chosen}
    return "", subjects.pop() if len(subjects) == 1 else "", KEY_COLUMN_TEXTS


def _column_aggregate(lists: tuple[tuple[sqltext.SelectItem, ...], ...], held: list[int]) -> Optional[sqltext.Aggregate]:
    """The aggregate (:attr:`sqltext.SelectItem.aggregate`) the one select item at *held* is on every select list of
    the statement -- copyArchive's ``MAX(creationTime)`` -- where :func:`_column_choice` says an expression; else
    ``None``."""
    found = set()
    for items in lists:
        placed = [number for number in held if number < len(items) and items[number].kind != sqltext.ITEM_AFTER_HOLE]
        if len(placed) != 1 or items[placed[0]].aggregate is None:
            return None
        found.add(items[placed[0]].aggregate)
    return found.pop() if len(found) == 1 else None


def _item_choice(
    items: tuple[sqltext.SelectItem, ...], held: list[int], value: Optional[ast.AST], site: ReadSiteNode
) -> tuple[str, str]:
    """:func:`_column_choice` on one select list.  A field of an object several items fill (``taskSpec.pack(row)``)
    is the item of its name, or the hole's or ``*``'s: the column of its name where the table has one."""
    held = [number for number in held if items[number].kind != sqltext.ITEM_AFTER_HOLE]
    field = value.attr.lower() if isinstance(value, ast.Attribute) else None
    if len(held) > 1 and field is not None:
        named = [number for number in held if items[number].column == field]
        spread = [number for number in held if items[number].kind in (sqltext.ITEM_HOLE, sqltext.ITEM_STAR)]
        held = named or spread or held
    if not held:
        unread = any(item.kind in (sqltext.ITEM_HOLE, sqltext.ITEM_AFTER_HOLE) for item in items)
        return "", KEY_COLUMN_HOLE if unread else KEY_COLUMN_NONE
    if len(held) > 1:
        return "", KEY_COLUMN_SEVERAL
    item = items[held[0]]
    if item.kind == sqltext.ITEM_COLUMN:
        return f"{item.table}.{item.column}", ""
    if item.kind in (sqltext.ITEM_HOLE, sqltext.ITEM_STAR):
        tables = {table.lower() for table in site.tables}
        table = item.table or (next(iter(tables)) if len(tables) == 1 else "")
        if field is not None and table and field in sqltext.table_columns(table):
            return f"{table}.{field}", ""
        if field is not None and table and sqltext.table_columns(table):
            # ``fileSpec.fileID`` of ``job.Files``, ``job`` packed from ``SELECT {} FROM jobsDefined4``: a part of
            # the rows, and no column of theirs.
            return "", KEY_COLUMN_NONE
        return "", KEY_COLUMN_HOLE if item.kind == sqltext.ITEM_HOLE else KEY_COLUMN_STAR
    return "", KEY_COLUMN_EXPRESSION


class Returned(NamedTuple):
    """What one statement's rows come to in the answers :func:`attach_crossings` is asked for (*returning*)."""

    #: ``{owner: paths}``: the parts of the rows each function returns, spelled as :attr:`KeySource.paths`.
    paths: dict[str, list[str]]
    #: ``(owner, line, callee)`` of each hole the walk met (:attr:`_Crossings.met`), sorted.
    holes: list[tuple[str, int, str]]


def attach_crossings(
    read_sites: list[ReadSiteNode],
    modules: list[SourceModule],
    junctions: list[JunctionNode],
    calls: Optional[Calls],
    record: Optional["ReachGraph"],
    unread_kept: bool = True,
    landings: Optional[dict[str, list[_Landing]]] = None,
    returned: Optional[dict[str, Returned]] = None,
    returning: frozenset[str] = frozenset(),
) -> CrossingCensus:
    """Say which junction a row handled here is carried on to.

    The request's sixth point: a reader wants to be able to pick a *statement*
    as the lead and be told where the investigation goes next.  A statement
    already says which rows it asked for and which of them it drops; what it
    could not say is that the ones it keeps are handed to something the map
    already holds an answer for.

    Two shapes, both stored, every call placed as :class:`_Crossings` reads
    it (*calls*, and *record* for the holes and the database's calls):

    * the call running the statement, and each call the function hands a part
      of the rows to (:class:`_PathCarry`, an object they were put into among
      them), lands in a function the map owns a junction in and that reads
      them, or goes through functions to one -- ``copyArchive.py::main``'s
      ``holding`` query hands each job to ``Watcher(...)`` and calls
      ``.start()``, so the next thing that happens to a held job is
      ``Watcher.run``;
    * the rows are handed back to a caller, and what it does with them is
      read the same way -- the flagship, ``getTasksToExecCommand_JEDI@4591``,
      returns its tasks to the ``JediTaskBuffer`` layer and ``TaskCommando``
      starts a ``TaskCommandoThread`` with them, whose ``runImpl`` owns one.

    The seeds are the writes the statement's rows go into on its line and to
    the end of its region (:func:`_rows_written`), as the exits are read: a
    fetch after the next ``execute`` in the loop over the rows takes another
    statement's rows.

    **The second was sized against the wrong shape once.**  It used to be
    read off "a ``return`` inside the region", which is 139 returns over 73
    statements and does not include ``getTasksToExecCommand_JEDI@4591`` at
    all: that statement owns 4573-4603, works its rows through 4600-4621, and
    the function returns on 4647, the rows having travelled ``resList`` ->
    ``retTaskIDs`` -> ``retTaskList`` on the way.

    A crossing names a junction, never the caller's own function: naming the
    caller would satisfy the question and not the purpose.  Where a call on
    the way could not be placed, or a hole may be a caller the rows go back
    to, the statement says so (``crosses_open``): what ``crosses_to`` names is
    then what this reading knows, not all of it.

    **A call the rows only decide is not followed**: one under a test on
    them, in a loop over them, in a later operand of an ``and`` / ``or`` or
    after an exit they choose, but handed nothing they hold.  Read so, a
    write a test on the rows chose would hold them too, and the reading
    grows with every caller: 2136 crossings, 1181 at the statement's own
    function alone, against 824 -- the decision is in the junction's own
    guards, and no reader asks a statement for it.

    **A value computed from the rows carries none of them** (U1, the
    querier's five kinds): a number, a comparison, a count, a text of several
    values, a column's content read again (``json.loads``) reach the callee,
    not a row nor what names one -- getTaskParamsWithID_JEDI 1402's parsed
    taskParams, getScoutJobData_JEDI's medians.  A value the map cannot read
    -- another system's answer, a call no reading places, a ``+`` whose
    operands' types the code does not say -- is held as before (*unread_kept*,
    the build's way): the callee is kept, and the reader's words "hands the
    rows" say more than the map knows there.  What the rows decide is read
    with the rule before U1 throughout (:attr:`_PathCarry.deciding`).

    A lead has to name somewhere the map will answer for, and read by name it
    did not: before promotion filtered the junctions, every
    ``self.cur.execute(...)`` in a region resolved to the ``execute`` of an
    adder plugin promotion then dropped -- 520 crossings over 239 statements
    where 71 over 38 are real -- and over every candidate, 98 statements went
    to ``WorkQueue.pack`` from ``datasetSpec.pack(...)``.  A placed call goes
    where it lands, and promotion now drops nothing.

    Returns the census: how many crossings were stored, how many statements
    hand their rows back at all, how many of those named a junction on the way
    back, and how many statements have a call on the way, or a caller back,
    this reading cannot place.  The gap between the second and third is the
    honest size of what is still unresolved, and it is reported rather than
    silently left as an empty field.  Without *calls* or *record* nothing is
    placed and nothing stored.

    With *landings*, where the walk reached the database through calls with
    the rows in a statement's binds goes into it by the statement's read site
    (:class:`_Landing`, each select item's too): the key a statement of another
    function names its rows by, which the KeyFroms read
    (:func:`attach_key_sources`).  Not the statement's own run handed on.

    With *returned*, what the walk carried back to each of the functions
    *returning* names -- an API's endpoints, whose answers are what they
    return -- goes into it by the statement's read site, with every hole the
    walk met on the way (:class:`Returned`): a part of the rows a function
    returns is where the rows are in its answer, and a hole where more may
    be.  ``pilot/get_job_status`` returns ``peekJobs``'s jobs at
    ``['data'][*]['status']`` ...; ``job/kill`` returns none of them.
    """
    if calls is None or record is None:
        return CrossingCensus(0, 0, 0, 0)
    owners = {junction.owner for junction in junctions}
    trees = {module.rel_path: module.tree for module in modules}
    reading = _Reading(calls, owners, record, unread_kept)
    asked = returning if returned is not None else frozenset()
    stored = handing_back = resolved = opened = 0
    for site in read_sites:
        if not site.region:
            continue
        func = _site_function(trees, site)
        if func is None:
            continue
        crossings, handed = _walk(reading, func, site, landing=landings is not None, routed=True, returning=asked)
        if returned is not None:
            returned[site.name] = Returned(
                {owner: _spelled_paths(frozenset(paths)) for owner, paths in sorted(crossings.returned.items())},
                sorted(crossings.met),
            )
        if landings is not None:
            found = [one for one in crossings.landings if not _own_run(one, func, site)]
            for landing in found:
                landing.origin = func
            if found:
                _item_landings(reading, func, site, found)
                landings[site.name] = found
        # Not itself: a statement is not somewhere its own rows go next.  Done
        # to the handed-back answer before it is counted as well as to the
        # whole, or the census reports two statements as resolved whose only
        # lead was back to themselves.
        crossings.found.discard(site.owner)
        crossings.found_back.discard(site.owner)
        handing_back += 1 if handed else 0
        resolved += 1 if crossings.found_back else 0
        site.crosses_to = sorted(crossings.found)
        site.crosses_open = [
            OpenCrossing(owner=owner, line=line, callee=callee) for owner, line, callee in sorted(crossings.open)
        ]
        site.crossing_selects = _crossing_selects(site, crossings.ways)
        stored += len(site.crosses_to)
        opened += 1 if site.crosses_open else 0
    return CrossingCensus(stored, handing_back, resolved, opened)


def returned_under(
    calls: Calls,
    owners: set[str],
    record: "ReachGraph",
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    site: ReadSiteNode,
    owner: str,
    ruled: dict[int, frozenset[int]],
) -> list[str]:
    """What *site*'s rows come to in *owner*'s answer, the walk taking no return of *ruled* -- the returns the
    constants on the endpoint's way rule out (:func:`bamboo.codemap.panda.endpoints._ruled_returns`):
    ``get_task_details_json`` returns its 3-tuple only ``if include_resolve_status:``, which
    ``task/get_detailed_info``'s way leaves ``False``.  Spelled as :attr:`Returned.paths`."""
    reading = _Reading(calls, owners, record, True)
    reading.ruled = ruled
    crossings, _handed = _walk(reading, func, site, returning=frozenset({owner}))
    return _spelled_paths(frozenset(crossings.returned.get(owner, set())))


#: Why a statement's select list is not walked item by item to an answer (:func:`returned_columns`).
COLUMNS_UNREAD = "no select list is read"
COLUMNS_HOLE = "the select list takes columns through an interpolation"
COLUMNS_STAR = "the select list is *"
#: Asked of a read whose rows reach the answer, no item does alone: none is placed where the rows arrive --
#: ``getClobObj`` hands the rows back as the second of a pair, and :func:`_item_in` reads a fetch's alone.
COLUMNS_UNPLACED = "no select item is placed where the rows arrive"


def returned_columns(
    calls: Calls,
    owners: set[str],
    record: "ReachGraph",
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    site: ReadSiteNode,
    owner: str,
    ruled: dict[int, frozenset[int]],
    attributor: SpecAttributor,
) -> tuple[list[str], bool, str]:
    """Which of *site*'s select items reach *owner*'s answer, each walked alone from the statement -- the walk
    :func:`_item_landings` makes to the keys, here to the answer, taking no return of *ruled* (:func:`returned_under`):
    the subjects of the columns among them, whether every item does, and why the list could not be walked item by item
    (:data:`COLUMNS_UNREAD`, :data:`COLUMNS_HOLE`, :data:`COLUMNS_STAR`, :data:`COLUMNS_UNPLACED`; ``""`` where it
    could).  Asked of a read whose rows reach the answer.  A column of no one
    table read is said by its name.  ``task/get_status``'s ``getTaskStatus`` returns its one column; a spec's
    ``columnNames()`` is a hole, and which of them reach is not read here."""
    lists = _select_lists(func, site)
    if not lists:
        return [], False, COLUMNS_UNREAD
    reading = _Reading(calls, owners, record, True)
    reading.ruled = ruled
    walked = {sqltext.ITEM_COLUMN, sqltext.ITEM_EXPRESSION}
    reached: set[int] = set()
    for number in _positions(lists):
        if not any(number < len(items) and items[number].kind in walked for items in lists):
            continue
        crossings, _handed = _walk(reading, func, site, number, returning=frozenset({owner}))
        if crossings.returned.get(owner):
            reached.add(number)
    tables = {table.lower() for table in site.tables}
    only = next(iter(tables)) if len(tables) == 1 else ""
    subjects = sorted(
        {
            _column_subject(attributor, item.table or only, item.column) if item.table or only else item.column
            for items in lists
            for number, item in enumerate(items)
            if number in reached and item.kind == sqltext.ITEM_COLUMN
        }
    )
    kinds = {item.kind for items in lists for item in items}
    why = (
        COLUMNS_HOLE
        if kinds & {sqltext.ITEM_HOLE, sqltext.ITEM_AFTER_HOLE}
        else COLUMNS_STAR
        if sqltext.ITEM_STAR in kinds
        else ""
    )
    if not why and not reached:
        why = COLUMNS_UNPLACED
    whole = not why and all(number in reached for items in lists for number in range(len(items)))
    return subjects, whole, why


def _crossing_selects(site: ReadSiteNode, ways: dict[str, set[tuple[str, ...]]]) -> dict[str, list[str]]:
    """:attr:`ReadSiteNode.crossing_selects`: each of *site*'s ``crosses_to`` owners whose *ways* back up all go by
    routes selecting fewer values than the statement, with those values.

    A way's routes are the :attr:`~ReadSiteNode.call_readings` whose chain it starts with, or which start it -- a
    route is read four calls out (:attr:`Calls.ROUTE_HOPS`), a way may stop sooner.  A route read as the statement
    selects what it does, one it never runs on nothing.  A way from the statement's own function, or one no route
    matches, takes the statement's values, and so the owner does: a caller the routes did not place is not a reason
    to select less."""
    own = set(site.selects)
    if not site.call_readings or not own:
        return {}
    found: dict[str, list[str]] = {}
    for owner in site.crosses_to:
        values: set[str] = set()
        for way in ways.get(owner, {()}):
            routes = [route for route in site.call_readings if route.chain and _starts_alike(route.chain, way)]
            if not way or not routes:
                values = own
                break
            for route in routes:
                if not route.not_run:
                    values |= own if route.as_statement else set(route.selects)
        if values & own != own:
            found[owner] = sorted(values & own)
    return found


def _starts_alike(chain: list[str], way: tuple[str, ...]) -> bool:
    """Whether one of *chain* and *way* starts the other."""
    length = min(len(chain), len(way))
    return tuple(chain[:length]) == way[:length]


def _call_within(at: str, file: str, start: int, end: int) -> bool:
    """Whether *at* (``file:line``) is a call in *file* between lines *start* and *end*."""
    where, _sep, line = at.rpartition(":")
    return where == file and line.isdigit() and start <= int(line) <= end


class _Filled:
    """Which of a function's statements' rows, parameters and fields of ``self`` a value it binds was filled from, as the
    carry reads it (:class:`KeySource`).

    Each way in is seeded on its own -- a parameter whole, ``self`` at one field's step -- and the value is filled
    from each whose carry reaches it, by the rule every value is carried by: the writes of a name that survive to
    where it is read (:func:`pathcond.surviving_writes`).  A name was once followed by its spelling over every loop
    of the function, the nested scopes' among them: ``datasetManager.main`` bound ``:name`` from its own rows (``for
    (name,) in resReset:``) and was said to be handed it by ``self.datasets``, a loop of a class it defines; and
    ``lockJobOutputReport``'s ``for panda_id, attempt_nr in resGL:`` rebinds the parameters' names with its own rows,
    which read as the caller's ``panda_id``.

    A field of ``self`` is an attribute of it the function reads and does not call: ``self.cur.rowcount`` is the
    cursor's, ``self.getNext(jediTaskID)`` hands on what it is given.  A call the reach record reads as the database
    gives nothing back of what it is handed (:meth:`_PathCarry._call_value`), so a fetch from ``self.cur`` is not
    the field's.  A statement's rows are seeded as :func:`attach_crossings` seeds them, to its region's end; so are
    a statement's that selects a sequence's next values, which reads no table and is no read site
    (:data:`KEY_SEQUENCE`).

    Which column of a statement's rows a value is: each select item (:func:`sqltext.select_items`) carried on its
    own (:class:`_PathCarry`'s *item*), the value that item's where its carry holds it whole; a field of an object
    several items fill (``taskSpec.pack(row)``) is the item of its name, and where the item is a hole or ``*`` the
    column of its name where the table has one.  And for which of the values a statement selects a statement here
    never runs with the value: a test on the way to each call handed it on a name holding that column
    (:meth:`never_at`).
    """

    def __init__(
        self,
        reading: _Reading,
        file: str,
        func: ast.FunctionDef | ast.AsyncFunctionDef,
        sites: Iterable[ReadSiteNode] = (),
        attributor: Optional[SpecAttributor] = None,
        class_of: Optional[Callable[[str], Optional[str]]] = None,
        owner_class: Optional[str] = None,
    ):
        self.reading, self.file, self.func, self.attributor = reading, file, func, attributor
        self.class_of, self.owner_class = class_of, owner_class
        self.sites = sorted((site for site in sites if site.region), key=lambda site: site.anchor.line_start)
        runs = [run for run in sql.executions(func) if _SELECTS_SEQUENCE.match(run.sql or "")]
        laid = sql.regions(func, list(sql.executions(func))) if runs else {}
        #: ``(the sequence, the line its statement runs on, its region's last line)``.
        self.sequences = sorted(
            {
                (m.group(1).split(".")[-1], call.lineno, laid[call.lineno][1])
                for run in runs
                if (m := _SELECTS_SEQUENCE.match(run.sql or ""))
                for call in run.run_at
                if call.lineno in laid
            },
            key=lambda one: one[1],
        )
        arguments = func.args
        given = [one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)]
        self.parameters = [name for name in given if name not in ("self", "cls")]
        called = {id(node.func) for node in own_nodes(func) if isinstance(node, ast.Call)}
        self.fields = (
            sorted(
                {
                    node.attr
                    for node in own_nodes(func)
                    if isinstance(node, ast.Attribute)
                    and isinstance(node.ctx, ast.Load)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "self"
                    and id(node) not in called
                }
            )
            if given[:1] == ["self"]
            else []
        )
        self._carries: dict[str, Optional[_PathCarry]] = {}
        self._items: dict[str, tuple[tuple[sqltext.SelectItem, ...], ...]] = {}
        self._route_lists: Optional[list[tuple[tuple[str, ...], dict[str, tuple]]]] = None

    def _carry(self, name: str, seeds: dict[str, _Paths]) -> _PathCarry:
        carry = self._carries.get(name)
        if carry is None:
            carry = self._carries[name] = _PathCarry(self.reading, self.file, self.func, (), seeds=seeds)
        return carry

    def handed(self, value: ast.AST, at: ast.AST, steps: frozenset[str] = frozenset()) -> list[str]:
        """The parameters, then the ``self.<field>`` s, that fill *value* itself where *at* runs -- or, for an
        object, one of *steps* of it: the fields naming its row.

        Not one that fills only a part: ``tmpTaskSpec`` in ``TaskRefinerThread.runImpl`` holds
        ``self.data_carousel_interface``'s message at ``.errorDialog`` and ``self.taskList``'s task at
        ``.jediTaskID``, and only the second names the row its flush writes.
        """
        return [
            name
            for _kind, name, paths in self._handed(value, at)
            if _whole(paths) or any(_bare(path)[:1] and _bare(path)[0] in steps for path in paths)
        ]

    def _handed(self, value: ast.AST, at: ast.AST) -> list[tuple[str, str, _Paths]]:
        found = [
            (KEY_PARAMETER, name, paths)
            for name in self.parameters
            if (paths := self._carry(name, {name: _WHOLE}).held(value, at))
        ]
        found += [
            (KEY_SELF_FIELD, f"self.{field}", paths)
            for field in self.fields
            if (paths := self._carry(f"self.{field}", {"self": frozenset({(f".{field}",)})}).held(value, at))
        ]
        return found

    def _rows(self, site: ReadSiteNode) -> Optional[_PathCarry]:
        key = f"rows {site.name}"
        if key not in self._carries:
            seeds = _rows_written(self.func, site.anchor.line_start, site.region[1])
            self._carries[key] = _PathCarry(self.reading, self.file, self.func, (), start=seeds) if seeds else None
        return self._carries[key]

    def _sequence(self, line: int, last: int) -> Optional[_PathCarry]:
        key = f"sequence {line}"
        if key not in self._carries:
            seeds = _rows_written(self.func, line, last)
            self._carries[key] = _PathCarry(self.reading, self.file, self.func, (), start=seeds) if seeds else None
        return self._carries[key]

    def holds_rows(self, value: ast.AST, at: ast.AST, names: set[str]) -> bool:
        """Whether *value*, where *at* runs, holds the rows of one of the read sites *names*, whole or a part -- as
        :meth:`sources` reads a ``rows`` source -- or is an object such a row is read into: ``taskSpec`` after
        ``taskSpec.pack(resTS)`` (:data:`callfacts.ROW_READ`), between each binding of the name reaching *at* and
        *at*, holds every column of ``resTS``."""
        if self._held_rows(value, at, names):
            return True
        if not isinstance(value, ast.Name):
            return False
        bound = [getattr(site_of(one), "lineno", 0) for one in reaching_definitions(self.func, value.id, at)]
        line = getattr(at, "lineno", 0)
        return bool(bound) and any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in callfacts.ROW_READ
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == value.id
            and len(node.args) == 1
            and max(bound) < node.lineno <= line
            and self._held_rows(node.args[0], site_of(node), names)
            for node in own_nodes(self.func)
        )

    def _held_rows(self, value: ast.AST, at: ast.AST, names: set[str]) -> bool:
        for site in self.sites:
            if site.name in names:
                carry = self._rows(site)
                if carry is not None and carry.held(value, at):
                    return True
        return False

    def sources(self, value: ast.AST, at: ast.AST) -> list[KeySource]:
        """Where *value*, filled at *at*, came from: each statement's rows, sequence's next values, parameter and
        field of ``self`` that reaches it, else what it is -- a literal, an attribute of something else, or a value
        not followed."""
        line = getattr(at, "lineno", None)
        found = []
        for site in self.sites:
            carry = self._rows(site)
            paths = carry.held(value, at) if carry is not None else _NOTHING
            if paths:
                column, attr, unread = self.column(site, value, at)
                found.append(
                    KeySource(
                        kind=KEY_ROWS,
                        line=line,
                        name=site.name,
                        site_owner=site.owner,
                        site_line=site.anchor.line_start,
                        paths=_spelled_paths(paths),
                        column=column,
                        attr=attr,
                        column_unread=unread,
                    )
                )
        for sequence, run_line, last in self.sequences:
            carry = self._sequence(run_line, last)
            paths = carry.held(value, at) if carry is not None else _NOTHING
            if paths:
                found.append(
                    KeySource(
                        kind=KEY_SEQUENCE,
                        line=line,
                        name=sequence,
                        site_owner=f"{self.file}::{def_name(self.func)}",
                        site_line=run_line,
                        paths=_spelled_paths(paths),
                    )
                )
        found += [
            KeySource(kind=kind, line=line, name=name, paths=_spelled_paths(paths), attr=self.subject(value))
            for kind, name, paths in self._handed(value, at)
        ]
        if found:
            return found
        if isinstance(value, ast.Constant):
            return [KeySource(kind=KEY_CONSTANT, line=line, name=repr(value.value))]
        kind = KEY_ATTRIBUTE if isinstance(value, ast.Attribute) else KEY_UNKNOWN
        return [KeySource(kind=kind, line=line, name=ast.unparse(value), attr=self.subject(value))]

    def subject(self, value: ast.AST) -> str:
        """The subject *value* is where it is a field of an object whose spec class the build tells -- ``x.f`` as
        ``Class.f``, the attribute as the class declares it (``archiveJob``'s ``tmpFile.dispatchDBlock``,
        ``FileSpec.dispatchDBlock``) -- else ``""``: the key's value, whichever parameter or field it came by."""
        if not isinstance(value, ast.Attribute) or self.attributor is None:
            return ""
        spec_class = self.attributor.class_of(value.value, self.func, self.owner_class)
        spelled = _declared_spelling(self.attributor, spec_class, value.attr) if spec_class else None
        return f"{spec_class}.{spelled}" if spelled else ""

    def items(self, site: ReadSiteNode) -> tuple[tuple[sqltext.SelectItem, ...], ...]:
        """*site*'s select lists, one per distinct list its run's texts give (:func:`_select_lists`)."""
        if site.name not in self._items:
            self._items[site.name] = _select_lists(self.func, site)
        return self._items[site.name]

    def route_items(self, site: ReadSiteNode, went: Iterable[str]) -> tuple[tuple[sqltext.SelectItem, ...], ...]:
        """*site*'s select lists over the runs of the routes into its function a way of its rows came back by: *went*,
        the calls the way went through in order (:attr:`HeldSource.route`), the first ones inside the function, the
        next its route (:attr:`CallReading.chain`).  The union of the lists of every route whose chain and *went*
        agree as far as both go, each read under its constants as :class:`CallReading` reads the route --
        lockJobsForReassign's rows back at copyArchive 785, ``useJEDI`` and ``getEventService`` true, have the lists
        holding ``computingSite``, of jobsActive4 and of jobsDefined4.  A route's reading forks less than every run's
        and may spell a list every run's joins away.  Every run's lists (:meth:`items`) where no route agrees, or one
        that does leaves no run."""
        every = self.items(site)
        start, end = self.func.lineno, self.func.end_lineno or self.func.lineno
        rest = list(went)
        while rest and _call_within(rest[0], self.file, start, end):
            rest.pop(0)
        if not rest:
            return every
        found: list[tuple[sqltext.SelectItem, ...]] = []
        for chain, lists in self._routes():
            if list(chain[: len(rest)]) != rest[: len(chain)]:
                continue
            held = lists.get(site.name, ())
            if not held:
                return every
            found += [one for one in held if one not in found]
        return tuple(found) or every

    def _routes(self) -> list[tuple[tuple[str, ...], dict[str, tuple]]]:
        """Each route into the function (:meth:`Calls.routes`) -- its chain -- with its statements' select lists, by
        site, read under the constants it hands (:func:`_route_constants`, as :func:`place_routes` reads them)."""
        if self._route_lists is None:
            self._route_lists = []
            calls = self.reading.calls
            if calls is not None:
                owned = calls.types.method_class(self.file, self.func)
                target = Target(self.file, self.func, owned[1] if owned else None)
                found, _stops = calls.routes(target)
                tested = _flag_parameters(self.func)
                for route in found:
                    constants = _route_constants(calls, target, route.sites, tested)
                    with sql.at_call(self.func, constants):
                        lists = {site.name: _select_lists(self.func, site) for site in self.sites}
                    self._route_lists.append((tuple(route.chain), lists))
        return self._route_lists

    def _item(self, site: ReadSiteNode, item: int) -> _PathCarry:
        key = f"item {item} {site.name}"
        if key not in self._carries:
            seeds = _rows_written(self.func, site.anchor.line_start, site.region[1])
            self._carries[key] = _PathCarry(self.reading, self.file, self.func, (), start=seeds, item=item)
        return cast(_PathCarry, self._carries[key])  # an item's carry is always made

    def column(self, site: ReadSiteNode, value: ast.AST, at: ast.AST) -> tuple[str, str, str]:
        """``(table.column, its subject, "")`` of the select item of *site*'s rows *value* is where *at* runs, or
        ``("", the subject or "", why not)`` (:func:`_column_choice`)."""
        lists = self.items(site)
        held = [number for number in _positions(lists) if _whole(self._item(site, number).held(value, at))]
        return _column_choice(lists, held, value, site, self.attr)

    def attr(self, column: str) -> str:
        """*column* (``table.column``) as a subject where its table's spec class has it, else ``""``."""
        if not column or self.attributor is None:
            return ""
        return _spec_attr(self.attributor, *cast("tuple[str, str]", column.split(".", 1)), self.class_of)

    def rows_where(self, put: ast.stmt, rows: str) -> list[RowsWhere]:
        """Each test deciding whether *put* runs that compares a column of a read site's rows with constants: where
        *put* runs on the test holding, each conjunct of an ``and`` it is; where on its failing, the test alone
        (:class:`RowsWhere`).  The column as :meth:`column` reads the compared value at the ``if``."""
        found: list[RowsWhere] = []
        for guard in pathcond.guards(put, self.func):
            parts = _conjuncts(guard.test) if guard.runs_on else [guard.test]
            for part in parts:
                compared = _compared_constants(part)
                if compared is None:
                    continue
                value, values, negated = compared
                for site in self.sites:
                    if site.anchor.line_start >= put.lineno:
                        continue
                    column, attr, _why = self.column(site, value, guard.at)
                    if column:
                        found.append(
                            RowsWhere(
                                rows=rows,
                                site=site.name,
                                column=column,
                                attr=attr,
                                values=values,
                                negated=negated != (not guard.runs_on),
                                line=guard.at.lineno,
                            )
                        )
        return found

    def never_at(self, site: ReadSiteNode, places: list[ast.AST]) -> list[str]:
        """The values *site* selects (its *selects*) for which no node of *places* runs: a test on the way to each
        (``pathcond.ruled_out_at``) on a name holding the column of that subject in *site*'s rows."""
        lists = self.items(site)
        if not places or not site.selects or self.attributor is None:
            return []
        subjects = {}
        for number in _positions(lists):
            named = {
                self.attr(f"{items[number].table}.{items[number].column}")
                if number < len(items) and items[number].kind == sqltext.ITEM_COLUMN
                else ""
                for items in lists
            }
            if len(named) == 1 and (subject := named.pop()):
                subjects[number] = subject
        chosen: dict[str, list[str]] = {}
        for selected in site.selects:
            chosen.setdefault(selected.partition("=")[0], []).append(selected)
        wanted = {number: subject for number, subject in subjects.items() if subject in chosen}
        if not wanted:
            return []
        tested: list[dict[str, set[str]]] = []
        for place in places:
            names: dict[str, set[str]] = {}
            for test in pathcond.tests_on(place, self.func):
                for node in walk(test):
                    if isinstance(node, ast.Name):
                        for number, subject in wanted.items():
                            if _whole(self._item(site, number).held(node, node)):
                                names.setdefault(subject, set()).add(node.id)
            tested.append(names)
        return sorted(
            selected
            for subject, listed in chosen.items()
            for selected in listed
            if all(
                any(
                    pathcond.ruled_out_at(place, self.func, name, _selected_value(selected))
                    for name in sorted(names.get(subject, ()))
                )
                for place, names in zip(places, tested, strict=True)
            )
        )


def _spec_attr(
    attributor: SpecAttributor, table: str, column: str, class_of: Optional[Callable[[str], Optional[str]]] = None
) -> str:
    """*table*'s *column* as a subject where the table's spec class has it (``JediTaskSpec.jediTaskID``), else ``""``:
    the class by *class_of* where given (the attributor that learned the tables), else *attributor*'s; where neither
    learned one, the class whose rows the schema says the table holds (:func:`table_records.rows_of`: ``filesTable_ARCH``'s
    ``PandaID`` is ``FileSpec.PandaID``).  A history table's column its rows are keyed by is its object's key
    (:data:`runs.HISTORY_KEYS`: ``jobs_StatusLog``'s ``PandaID`` is ``JobSpec.PandaID``); its other columns are none
    of the object's."""
    bare = table.rpartition(".")[2].lower()
    history = HISTORY_TABLES.get(bare)
    if history is not None:
        cls = history.partition(".")[0]
        key = HISTORY_KEYS.get(cls, "")
        return SubjectNode.make_name(cls, key) if key and key.lower() == column.lower() else ""
    spec_class = class_of(table) if class_of is not None else attributor.class_for_table(table)
    if not spec_class:
        spec_class = table_records.rows_of(sqltext.table_columns(bare), table_records.lowered_classes(attributor)) or None
    qualifier, attribute, kind = _subject_of(attributor, spec_class, table, column)
    return SubjectNode.make_name(qualifier, attribute) if kind == "spec" else ""


def _selected_value(selected: str) -> object:
    """The value of a read site's *selects* entry (``JobSpec.jobStatus=activated``) as the code compares it: a number
    where it is one."""
    text = selected.partition("=")[2]
    try:
        return int(text)
    except ValueError:
        return text


def _term_column(term: str) -> str:
    """The column a KeyFrom's *term* compares: ``jediTaskID`` of ``jediTaskID=:jediTaskID``, of ``jediTaskID IN (:a,
    :b)`` or of ``jediTaskID>=JEDI_AUX_Status_MinTaskID.min_jediTaskID``."""
    return re.split(r" IN |[<>!=]", term, maxsplit=1)[0].strip()


def _site_function(
    trees: dict[str, ast.AST], site: ReadSiteNode
) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The function *site*'s statement runs in: the first of its owner's name holding its line."""
    tree = trees.get(site.anchor.file)
    if tree is None:
        return None
    wanted = site.owner.rsplit("::", 1)[-1]
    return next(
        (
            node
            for node in walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and spells(node, wanted)
            and node.lineno <= site.anchor.line_start <= (node.end_lineno or node.lineno)
        ),
        None,
    )


def _read_keyed(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution
) -> list[tuple[str, str, str, str]]:
    """``(table, column, bind, mapping)`` for each term ``{}=:{}`` of a read *run*'s ``WHERE`` it builds in a loop over
    a mapping's keys, one per key the mapping holds through the corpus's calls (:func:`sql.keyed_items`):
    ``queryDatasetWithMap``'s ``WHERE {key}=:{key}`` over its *map*, ``name`` and ``vuid``.  The table is the one the
    statement reads; none where it reads several."""
    tables = sorted({table for verb, table in _table_verbs(run.reading) if verb == "read"})
    if len(tables) != 1:
        return []
    return [
        (tables[0], key, bind, ast.unparse(item.mapping))
        for item in sql.keyed_items(func, run, sqltext.read_key_holes(run.reading), clause="WHERE")
        for key, bind in sorted(item.binds.items())
    ]


def _read_key_froms(sites: Iterable[ReadSiteNode], trees: dict[str, ast.AST]) -> list[KeyFrom]:
    """A KeyFrom (:attr:`KeyFrom.reads`) for each row-naming term of each read site's run: a term on the statement's
    own rows (:data:`sqltext.ROW`) comparing a column with binds, not excluding -- as :func:`_key_froms` makes a
    write's, its binds read the same way.  Its statement is the read site's line, its binds those reaching that call
    (:func:`_read_runs`); an ``IN`` list of several binds is one term.  A term a returned row need not meet -- a way
    of an ``OR`` -- says so (:attr:`KeyFrom.some_rows`).

    And one for each term comparing a column with another table's (:func:`sqltext.joined_terms`), from each side, its
    source that column (:data:`KEY_JOINED`): ``getTasksToBeFinished_JEDI``'s ``tabT.jediTaskID>=
    tabA.min_jediTaskID``, which no bind brings nor a print of the binds shows.
    """
    found: dict[tuple[str, int, str, str], KeyFrom] = {}
    for site in sorted(sites, key=lambda one: (one.owner, one.anchor.line_start)):
        func = _site_function(trees, site)
        if func is None:
            continue
        line, file = site.anchor.line_start, site.anchor.file
        for run in _read_runs(func):
            if run.call.lineno != line:
                continue
            for joined in sqltext.joined_terms(run.reading):
                other = f"{joined.other_table}.{joined.other_column}"
                spelled = f"{joined.column}{joined.op}{other}"
                record = found.get((site.owner, line, joined.table, spelled))
                if record is None:
                    record = found[(site.owner, line, joined.table, spelled)] = KeyFrom(
                        owner=site.owner,
                        file=file,
                        statement=line,
                        table=joined.table,
                        term=spelled,
                        reads=True,
                        sources=[KeySource(kind=KEY_JOINED, line=line, name=other)],
                    )
                record.some_rows = record.some_rows or not joined.every_row
                _ran_by(record, func, run)
            for term in sqltext.terms(run.reading).terms:
                if term.verb != "read" or term.scope != sqltext.ROW or term.excluding:
                    continue
                # A bind spelt with a hole is no term here: sqltext.terms reads none.
                binds = list(term.binds)
                if not binds:
                    continue
                if len(binds) == 1 and not binds[0].endswith(sqltext.IN_LIST_SUFFIX):
                    spelled = f"{term.column}={binds[0]}"
                else:
                    spelled = f"{term.column} IN ({', '.join(binds)})"
                record = found.get((site.owner, line, term.table, spelled))
                if record is None:
                    record = found[(site.owner, line, term.table, spelled)] = KeyFrom(
                        owner=site.owner,
                        file=file,
                        statement=line,
                        table=term.table,
                        term=spelled,
                        unread=KEY_NO_MAP,
                        reads=True,
                        each_element=all(bind.endswith(sqltext.IN_LIST_SUFFIX) for bind in binds),
                    )
                    record._binds = (func, file, [])
                # A way of an OR, or a term only some runs append, in any of the texts the statement runs with.
                record.some_rows = record.some_rows or not term.decided
                _ran_by(record, func, run)
                bound = [
                    filled
                    for bind in binds
                    for filled in (
                        sql.bound_values(func, run.varmap, bind, run.window, at=run)
                        if run.varmap is not None
                        else sql.inline_binds(run.call, bind)
                    )
                ]
                if run.varmap is None and not bound:
                    continue
                cast(tuple, record._binds)[2].extend(bound)
                record.unread = "" if cast(tuple, record._binds)[2] else KEY_NO_BIND
            for table, column, bind, mapping in _read_keyed(func, run):
                spelled = f"{column}={bind}"
                record = found.get((site.owner, line, table, spelled))
                if record is None:
                    record = found[(site.owner, line, table, spelled)] = KeyFrom(
                        owner=site.owner,
                        file=file,
                        statement=line,
                        table=table,
                        term=spelled,
                        keyed=mapping,
                        unread=KEY_NO_MAP,
                        reads=True,
                    )
                    record._binds = (func, file, [])
                _ran_by(record, func, run)
                bound = (
                    sql.bound_values(func, run.varmap, bind, run.window, at=run)
                    if run.varmap is not None
                    else sql.inline_binds(run.call, bind)
                )
                held = record._binds
                if held is None or (run.varmap is None and not bound):
                    continue
                held[2].extend(bound)
                record.unread = "" if held[2] else KEY_NO_BIND
    return list(found.values())


#: The methods of a builtin container that put a value into it, and the argument the value is.
_PUTS_VALUE = {"append": 0, "add": 0, "appendleft": 0, "extend": 0, "insert": 1}


def _attach_falls(
    sites: dict[str, ReadSiteNode],
    froms: list[KeyFrom],
    junctions: list[JunctionNode],
    trees: dict[str, ast.AST],
    of: Callable[[ast.FunctionDef | ast.AsyncFunctionDef, str], "_Filled"],
) -> None:
    """Add to each read site the ``if`` s of its row loops a row falls through without being handed on
    (:attr:`ReadSiteNode.falls`, ``fall@<line>`` among its ``exits``).

    A hand-on is a put, in a row loop (:func:`_row_loops`), into a name the function returns, of a value holding the
    rows of the statement or of a later statement of the function its rows name (a read KeyFrom with a ``rows``
    source of it) -- ``retTasks.append(taskSpec)``, ``taskSpec`` packed from the rows of the statement 1644's row
    names at 1699.  Each ``if`` between the loop and a hand-on whose other way holds none is one: the row's turn
    ends there without it.  A function that returns no name its loop puts into has none.
    """
    by_line = {(site.owner, site.anchor.line_start): site.name for site in sites.values() if site.anchor is not None}
    named_by: dict[str, set[str]] = {}
    for key_from in froms:
        reader_name = by_line.get((key_from.owner, key_from.statement)) if key_from.reads else None
        if reader_name is None:
            continue
        for source in key_from.sources:
            if source.kind == KEY_ROWS and source.site_owner == key_from.owner and source.name in sites:
                named_by.setdefault(source.name, set()).add(reader_name)
    written: dict[str, list[tuple[str, int]]] = {}
    for junction in junctions:
        for branch in junction.branches:
            for line in (branch.line, *branch.other_lines):
                if line is not None:
                    written.setdefault(junction.owner, []).append((junction.subject, line))
    for site in sites.values():
        if not site.region or site.anchor is None:
            continue
        func = _site_function(trees, site)
        if func is None:
            continue
        loops, _names = _row_loops(func, site.anchor.line_start, site.region[1])
        site.row_loops = _row_loop_records(func, site.anchor.line_start, site.region[1], loops)
        if not loops:
            continue
        returned = _returned_names(func)
        rows = {site.name} | named_by.get(site.name, set())
        reader = of(func, site.anchor.file)
        site._list_puts = _list_puts(func, loops, site.row_loops, reader, rows)
        falls: dict[int, RowFall] = {}
        hand_ons: dict[int, HandOn] = {}
        # A list the row loops work the rows through again is a copy of them, not where they are handed on.
        copies = {
            one.id
            for loop in loops
            for one in walk(loop.iter if isinstance(loop, (ast.For, ast.AsyncFor)) else loop.test)
            if isinstance(one, ast.Name)
        }
        for loop in loops:
            handing = []
            for statement, value, key, into in _puts_into(loop):
                if into in copies:
                    continue
                if not (
                    reader.holds_rows(value, statement, rows)
                    or (key is not None and reader.holds_rows(key, statement, rows))
                ):
                    continue
                if into not in returned and not _read_after(func, loop, into, statement):
                    continue
                handing.append(statement)
                hand_ons.setdefault(statement.lineno, HandOn(line=statement.lineno, into=into))
            held = {id(statement) for statement in handing}
            for statement in handing:
                node: ast.AST = statement
                while node is not loop and isinstance(getattr(node, "parent", None), ast.AST):
                    parent = node.parent  # type: ignore[attr-defined]
                    if isinstance(parent, ast.If) and parent.lineno not in falls:
                        kept = FALL_BODY if node in parent.body else FALL_ELSE
                        other = parent.orelse if kept == FALL_BODY else parent.body
                        if not any(id(one) in held for way in other for one in walk(way)) and not _leads_on(
                            parent, other, handing
                        ):
                            first = other[0].lineno if other else 0
                            last = max((one.end_lineno or one.lineno for one in other), default=0)
                            falls[parent.lineno] = RowFall(
                                line=parent.lineno,
                                kept=kept,
                                lines=[first, last] if other else [],
                                writes=sorted(
                                    {
                                        f"{subject}@{line}"
                                        for subject, line in written.get(site.owner, ())
                                        if other and first <= line <= last
                                    }
                                ),
                            )
                    node = parent
        if falls:
            site.falls = [falls[line] for line in sorted(falls)]
            site.exits = sorted(set(site.exits) | {f"fall@{line}" for line in falls})
        site.hand_ons = [hand_ons[line] for line in sorted(hand_ons)]


def _leads_on(test: ast.If, other: list[ast.stmt], handing: list[ast.stmt]) -> bool:
    """Whether a way taking *test*'s other way -- *other*, or on past the ``if`` where it has none -- can still reach
    a hand-on after the ``if`` in the same turn: then the row is not dropped there.  ``prepareTasksToBeFinished_JEDI``'s
    ``if taskstatus == "scouting" ...`` at 3759 sets ``to_trigger = True`` and the row is handed on at 3767.  The ways
    are the flow's, every branch both ways: an ``if`` whose other way leads on only by a way no run takes is no fall
    either -- a fall unsaid, never one said wrongly."""
    later = [one for one in handing if not any(up is test for up in ancestors(one))]
    if not later:
        return False
    if other:
        start: ast.stmt = other[0]
        killers: list[ast.stmt] = []
    else:
        start, killers = test, test.body[:1]
    return any(
        reaching(one, [start], killers, entered=[start, *killers], once=flow.turn_loops(test, one)) for one in later
    )


#: Methods that change a list or a set in place, so a later read of it may not hold what a loop put into it: what a
#: print of it prints is not every row.  Reordering (``sort``, ``reverse``) keeps every element.
_CHANGING = frozenset(
    {"append", "add", "extend", "insert", "remove", "pop", "popitem", "clear", "discard", "update", "setdefault"}
)


def _kept_between(func: ast.FunctionDef | ast.AsyncFunctionDef, name: str, first: int, last: int) -> bool:
    """Whether nothing on a line after *first* and before *last* binds *name* again or changes it in place -- a
    changing method (:data:`_CHANGING`), an item stored or deleted, an augmented assignment."""
    if any(not one.nested and first < getattr(one.site, "lineno", 0) < last for one in bindings(func, name)):
        return False
    for node in own_nodes(func):
        if not first < getattr(node, "lineno", 0) < last:
            continue
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _CHANGING
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
        ):
            return False
        targets = (
            node.targets
            if isinstance(node, (ast.Assign, ast.Delete))
            else [node.target]
            if isinstance(node, ast.AugAssign)
            else []
        )
        if any(isinstance(one, ast.Subscript) and isinstance(one.value, ast.Name) and one.value.id == name for one in targets):
            return False
    return True


def _every_turn(loop: ast.For | ast.AsyncFor | ast.While, statement: ast.stmt) -> bool:
    """Whether every way through a turn of *loop* passes *statement*, a statement of its body (:func:`flow.passes_after`
    from the body's first)."""
    first = loop.body[0]
    if statement is first:
        return True
    if enclosing_function(statement) is not enclosing_function(loop):
        return False
    try:
        return flow.passes_after(first, statement)
    except ValueError:
        return False


def _rebound_before(
    func: ast.FunctionDef | ast.AsyncFunctionDef, name: str, line: int, loop: ast.AST, seeds: Iterable[ast.AST]
) -> bool:
    """Whether a binding of *name* other than where the statement run at *line* lands its rows (*seeds*) lies between
    it and *loop*, giving the name a value that can hold rows -- not ``None`` nor an empty literal, which no turn
    walks: ``copyArchive.py::main`` binds ``res`` to ``lockJobsForReassign``'s value at 765, and its loop at 768
    walks that, not 749's rows; ``lockJobOutputReport``'s ``resGL = None`` in a handler leaves its loop the rows'."""
    held = {id(one) for one in seeds}
    for one in bindings(func, name):
        if one.nested:
            continue
        statement = site_of(one.site)
        if id(statement) in held or not line < getattr(statement, "lineno", 0) < getattr(loop, "lineno", 0):
            continue
        value = getattr(statement, "value", None)
        if isinstance(value, ast.Constant) and value.value is None:
            continue
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)) and not value.elts:
            continue
        if isinstance(value, ast.Dict) and not value.keys:
            continue
        return True
    return False


def _row_loop_records(
    func: ast.FunctionDef | ast.AsyncFunctionDef, line: int, last: int, loops: list[ast.For | ast.AsyncFor | ast.While]
) -> list[RowLoop]:
    """:attr:`ReadSiteNode.row_loops`: each of *loops* (:func:`_row_loops`, the statement run at *line*, its stretch
    ending at *last*), sorted by line -- the name its header reads that holds the rows or a copy of them, the put
    filling a copy, and whether it takes each row in a turn of its own (:attr:`RowLoop.each_row`): a ``for`` over the
    cursor or over a name the rows land in, nothing else bound to it between (:func:`_rebound_before`), or over a copy
    a loop taking each row puts every row into on every way through its turn (:func:`_copies`), nothing binding or
    changing the copy between (:func:`_kept_between`).
    ``getTasksToBeFinished_JEDI``'s ``for ... in taskStatList`` at 1654 is one; ``copyArchive.py::main``'s ``while
    iJob < len(jobs)`` at 884, walking its copy by slices, is not."""
    seeds = _rows_written(func, line, last)
    names = {name for node in seeds for name in _assigned_names(node)}
    lists = {name for node in seeds if not isinstance(node, (ast.For, ast.AsyncFor)) for name in _assigned_names(node)}
    cursor_loops = {id(node) for node in seeds if isinstance(node, (ast.For, ast.AsyncFor))}
    filled: dict[str, tuple[ast.For | ast.AsyncFor | ast.While, ast.stmt]] = {}
    each: dict[int, bool] = {}
    records: list[RowLoop] = []
    for loop in sorted(loops, key=lambda one: (one.lineno, one.col_offset)):
        header = loop.iter if isinstance(loop, (ast.For, ast.AsyncFor)) else loop.test
        read = [one.id for one in walk(header) if isinstance(one, ast.Name)]
        over = next((name for name in read if name in names), "")
        copy = "" if over else next((name for name in read if name in filled), "")
        walked = loop.iter.id if isinstance(loop, (ast.For, ast.AsyncFor)) and isinstance(loop.iter, ast.Name) else ""
        if id(loop) in cursor_loops:
            each_row = isinstance(loop, (ast.For, ast.AsyncFor))
        elif copy:
            source, put = filled[copy]
            each_row = (
                walked == copy
                and each.get(id(source), False)
                and _every_turn(source, put)
                and _kept_between(func, copy, source.end_lineno or source.lineno, loop.lineno)
            )
        else:
            each_row = walked in lists and not _rebound_before(func, walked, line, loop, seeds)
        each[id(loop)] = each_row
        records.append(
            RowLoop(
                lines=[loop.lineno, loop.end_lineno or loop.lineno],
                over=over or copy,
                copy_of=filled[copy][1].lineno if copy else 0,
                each_row=each_row,
            )
        )
        for name in sorted(_copies(loop)):
            if name in filled:
                continue
            filling = next(
                (
                    node
                    for node in walk(loop)
                    if isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr in ("append", "add")
                    and isinstance(node.value.func.value, ast.Name)
                    and node.value.func.value.id == name
                ),
                None,
            )
            if filling is not None:
                filled[name] = (loop, filling)
    return records


def _list_puts(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    loops: list[ast.For | ast.AsyncFor | ast.While],
    records: list[RowLoop],
    reader: "_Filled",
    rows: set[str],
) -> list[tuple[str, ast.stmt]]:
    """``(name, put)`` for each name the first of *loops* puts a value holding its rows into (as a hand-on's,
    :func:`_puts_into`) on every way through its turn, the first loop taking each row (*records*' first): the lists a
    print after the loop can print every row of (:func:`attach_list_prints`)."""
    if not records or not records[0].each_row:
        return []
    first = min(loops, key=lambda one: (one.lineno, one.col_offset))
    found: dict[str, ast.stmt] = {}
    for statement, value, key, into in _puts_into(first):
        if into in found or not _every_turn(first, statement):
            continue
        if reader.holds_rows(value, statement, rows) or (key is not None and reader.holds_rows(key, statement, rows)):
            found[into] = statement
    return sorted(found.items(), key=lambda one: one[1].lineno)


def _returned_names(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names *func*'s own ``return`` s hand back, alone or in a tuple."""
    found: set[str] = set()
    for node in walk(func):
        if not isinstance(node, ast.Return) or enclosing_function(node) is not func or node.value is None:
            continue
        for one in node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]:
            if isinstance(one, ast.Name):
                found.add(one.id)
    return found


def _puts_into(loop: ast.AST) -> list[tuple[ast.stmt, ast.expr, Optional[ast.expr], str]]:
    """``(statement, value, key, name)`` for each put of *loop* into a name: ``L.append(v)`` and the other builtin
    puts (:data:`_PUTS_VALUE`), with no key; ``L[k] = v``, with its key."""
    found: list[tuple[ast.stmt, ast.expr, Optional[ast.expr], str]] = []
    for node in walk(loop):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            method = call.func
            if isinstance(method, ast.Attribute) and isinstance(method.value, ast.Name):
                at = _PUTS_VALUE.get(method.attr)
                if at is not None and len(call.args) > at:
                    found.append((node, call.args[at], None, method.value.id))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                    found.append((node, node.value, target.slice, target.value.id))
                    break
    return found


def _read_after(func: ast.FunctionDef | ast.AsyncFunctionDef, loop: ast.AST, name: str, put: ast.stmt) -> bool:
    """Whether a statement after *loop* reads what *put* puts into *name*: a read of the name outside the loop that a
    way on from the loop reaches, where a binding of the name live at the put still is -- not a bind map filled again
    for each statement, ``varMap = {}`` before the next one's run.  A loop of a function nested in *func* is read by
    no way of *func*'s: none."""
    if enclosing_function(loop) is not func:
        return False
    sites = _name_sites(func, name)
    live = {id(one) for one in reaching(put, sites)}
    if not live:
        return False
    # The function's own reads: a nested function runs elsewhere, when it is called.
    for node in own_nodes(func):
        if not (isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)):
            continue
        statement = site_of(node)
        if not isinstance(statement, ast.stmt) or statement is loop or any(one is loop for one in ancestors(statement)):
            continue
        if flow.runs_after(loop, statement) and any(id(one) in live for one in reaching(statement, sites)):  # type: ignore[arg-type]
            return True
    return False


def _name_sites(func: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> list[ast.AST]:
    """The places *name* is bound in *func* itself, as :func:`reaching` takes them: the parameters, then each
    statement binding it."""
    sites: list[ast.AST] = [func.args]
    for binding in bindings(func, name):
        if binding.nested or isinstance(binding.site, ast.arg):
            continue
        sites.append(binding.site if isinstance(binding.site, (ast.stmt, ast.ExceptHandler)) else site_of(binding.site))
    return sites


def _drawn_reads(func: ast.FunctionDef | ast.AsyncFunctionDef, value: ast.expr, at: ast.AST) -> list[tuple[str, ast.AST]]:
    """The names *value*, read at *at*, is drawn from in *func*, each with the statement reading it: the value's own,
    then back through each binding reaching a read -- an assignment's value, an augmented one's name too, a ``for``'s
    iterable.  Data only: a name a test reads on the way is none."""
    found: list[tuple[str, ast.AST]] = []
    todo = [(one.id, at) for one in walk(value) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load)]
    seen: set[tuple[str, int]] = set()
    while todo:
        name, here = todo.pop()
        if (name, id(here)) in seen:
            continue
        seen.add((name, id(here)))
        found.append((name, here))
        for site in reaching(here, _name_sites(func, name)):  # type: ignore[arg-type]
            if isinstance(site, (ast.For, ast.AsyncFor)):
                source: Optional[ast.expr] = site.iter
            elif isinstance(site, (ast.Assign, ast.AnnAssign)):
                source = site.value
            elif isinstance(site, ast.AugAssign):
                source = site.value
                todo.append((name, site))
            else:
                continue
            if source is not None:
                todo.extend(
                    (one.id, site) for one in walk(source) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load)
                )
    return found


def _conjuncts(test: ast.expr) -> list[ast.expr]:
    """*test*'s parts that each hold wherever it holds: the operands of a top-level ``and``, nested; else itself."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return [part for one in test.values for part in _conjuncts(one)]
    return [test]


def _compared_constants(test: ast.expr) -> Optional[tuple[ast.expr, list[str], bool]]:
    """``(value, constants, negated)`` where *test* compares *value* with constants: ``x == 'merging'``, ``'a' == x``,
    ``x in ('a', 'b')``; *negated* for ``!=`` and ``not in``.  ``None`` for any other test."""
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    operation, left, right = test.ops[0], test.left, test.comparators[0]
    if isinstance(operation, (ast.Eq, ast.NotEq)):
        if isinstance(right, ast.Constant) and not isinstance(left, ast.Constant):
            return left, [str(right.value)], isinstance(operation, ast.NotEq)
        if isinstance(left, ast.Constant) and not isinstance(right, ast.Constant):
            return right, [str(left.value)], isinstance(operation, ast.NotEq)
        return None
    if isinstance(operation, (ast.In, ast.NotIn)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)):
        if right.elts and all(isinstance(one, ast.Constant) for one in right.elts):
            return left, [str(one.value) for one in right.elts], isinstance(operation, ast.NotIn)  # type: ignore[attr-defined]
    return None


def _attach_where(
    froms: list[KeyFrom], sites: dict[str, ReadSiteNode], of: Callable[[ast.FunctionDef | ast.AsyncFunctionDef, str], "_Filled"]
) -> None:
    """Give each KeyFrom whose ``rows`` sources come through hand-ons (:attr:`KeySource.through_hand_ons`) the tests on
    the way to those hand-ons comparing a row's column with constants (:attr:`KeyFrom.only_where`)."""
    puts: dict[int, dict[int, ast.stmt]] = {}
    for key_from in froms:
        where: dict[tuple, RowsWhere] = {}
        for source in key_from.sources:
            if not source.through_hand_ons or source._drawn_from is None or source.name not in sites:
                continue
            func, _value, _at = source._drawn_from
            by_line = puts.get(id(func))
            if by_line is None:
                by_line = puts[id(func)] = {
                    statement.lineno: statement
                    for statement, _value, _key, _into in _puts_into(func)
                    if enclosing_function(statement) is func
                }
            reader = of(func, key_from.file)
            for line in source.through_hand_ons:
                put = by_line.get(line)
                if put is None:
                    continue
                for one in reader.rows_where(put, source.name):
                    where[(one.rows, one.site, one.column, tuple(one.values), one.negated, one.line)] = one
        key_from.only_where = [where[key] for key in sorted(where)]


def _attach_through(froms: list[KeyFrom], sites: dict[str, ReadSiteNode]) -> None:
    """Give each ``rows`` source of a key filled in its statement's own function the hand-ons of that statement the
    key's value is drawn through (:attr:`KeySource.through_hand_ons`): a put into a name the value is drawn from
    (:func:`_drawn_reads`) where a binding of the name live at the put reaches that read, as :func:`_read_after`
    reads the put's way on."""
    puts: dict[int, dict[int, ast.stmt]] = {}
    for key_from in froms:
        for source in key_from.sources:
            site = sites.get(source.name)
            if (
                source.kind != KEY_ROWS
                or source.via
                or source._drawn_from is None
                or site is None
                or not site.hand_ons
                or source.site_owner != key_from.owner
            ):
                continue
            func, value, at = source._drawn_from
            by_line = puts.get(id(func))
            if by_line is None:
                by_line = puts[id(func)] = {
                    statement.lineno: statement
                    for statement, _value, _key, _into in _puts_into(func)
                    if enclosing_function(statement) is func
                }
            reads = _drawn_reads(func, value, at)
            through = []
            for hand_on in site.hand_ons:
                put = by_line.get(hand_on.line)
                if put is None:
                    continue
                named = _name_sites(func, hand_on.into)
                live = {id(one) for one in reaching(put, named)}
                if any(
                    name == hand_on.into and any(id(one) in live for one in reaching(here, named))  # type: ignore[arg-type]
                    for name, here in reads
                ):
                    through.append(hand_on.line)
            source.through_hand_ons = through


def attach_hand_on_prints(
    read_sites: Iterable[ReadSiteNode], function_prints: Iterable[FunctionPrintsNode], modules: Iterable[SourceModule]
) -> int:
    """Give each hand-on of a read site (:attr:`ReadSiteNode.hand_ons`, read by :func:`_attach_falls`) the owner's
    prints every way through it passes in the same turn of the innermost loop around it (:attr:`HandOn.sure_prints`)
    -- after it (:func:`flow.passes_after`) or before it (:func:`flow.passes_before`), read for a run that entered no
    handler -- each with its message's holes spelling what the hand-on keys the row by, nothing binding it between
    the two in the turn (:func:`flow.changed_between`).  ``prepareTasksToBeFinished_JEDI`` hands a task on at 3767
    and prints ``got jediTaskID={jediTaskID} ...`` at 3768 on every way past it.  Returns how many hand-ons have
    one."""
    trees = {module.rel_path: module.tree for module in modules}
    printing = {(node.anchor.file, node.anchor.line_start): node for node in function_prints if node.anchor is not None}
    found = 0
    for site in read_sites:
        if not site.hand_ons or site.anchor is None:
            continue
        func = _site_function(trees, site)
        node = printing.get((site.anchor.file, func.lineno)) if func is not None else None
        if func is None or node is None:
            continue
        statements = _own_statements(func)
        for hand_on in site.hand_ons:
            put = statements.get(hand_on.line)
            loops = flow.loops_around(put) if put is not None else []
            if put is None or not loops:
                continue
            keyed = _put_key(put)
            spelled = ast.unparse(keyed) if keyed is not None else ""
            root = _root_name(keyed)
            changing = (
                [one.site for one in bindings(func, root) if not one.nested and isinstance(one.site, ast.stmt)]
                if root
                else []
            )
            sure: list[HandOnPrint] = []
            for printed in node.statements:
                at = statements.get(printed.line)
                if at is None or at is put or flow.turn_loops(put, at)[:1] != loops[:1]:
                    continue
                after = flow.passes_after(put, at)
                if not (after or flow.passes_before(put, [at], once=flow.turn_loops(put, at), raised=())):
                    continue
                first, then = (put, at) if after else (at, put)
                holes = sorted(
                    {
                        hole.expression
                        for row in printed.rows
                        for hole in row.holes
                        if spelled and hole.expression == spelled and not flow.changed_between(first, then, changing)
                    }
                )
                sure.append(HandOnPrint(line=printed.line, holes=holes))
            hand_on.sure_prints = sure
            found += bool(sure)
    return found


def _list_hole(expression: str, name: str) -> str:
    """How the hole *expression* holds the list *name*: ``whole`` -- the name, ``str()`` or ``repr()`` of it, a
    ``join`` over it -- or ``slice`` -- ``name[a:b]``, or ``str()`` of it -- else ``""``."""
    try:
        node = ast.parse(expression, mode="eval").body
    except SyntaxError:
        return ""

    def is_name(one: ast.AST) -> bool:
        return isinstance(one, ast.Name) and one.id == name

    def is_slice(one: ast.AST) -> bool:
        return isinstance(one, ast.Subscript) and is_name(one.value) and isinstance(one.slice, ast.Slice)

    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("str", "repr"):
        if len(node.args) == 1 and not node.keywords:
            node = node.args[0]
    if is_name(node):
        return "whole"
    if is_slice(node):
        return "slice"
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and len(node.args) == 1
    ):
        joined = node.args[0]
        if is_name(joined) or (
            isinstance(joined, (ast.GeneratorExp, ast.ListComp))
            and len(joined.generators) == 1
            and is_name(joined.generators[0].iter)
            and not joined.generators[0].ifs
        ):
            return "whole"
    return ""


def _is_len(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "len"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
    )


def _not_empty(test: ast.expr, name: str) -> bool:
    """Whether *test* holds exactly where the list *name* is not empty: ``name``, ``len(name)``, ``len(name) > 0``,
    ``len(name) != 0``, ``len(name) >= 1``, ``name != []``."""
    if (isinstance(test, ast.Name) and test.id == name) or _is_len(test, name):
        return True
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return False
    left, op, right = test.left, test.ops[0], test.comparators[0]
    if _is_len(left, name) and isinstance(right, ast.Constant) and type(right.value) is int:
        return (isinstance(op, (ast.Gt, ast.NotEq)) and right.value == 0) or (isinstance(op, ast.GtE) and right.value == 1)
    return (
        isinstance(left, ast.Name)
        and left.id == name
        and isinstance(op, ast.NotEq)
        and isinstance(right, ast.List)
        and not right.elts
    )


def _passes_on(loop: ast.stmt, target: ast.stmt, name: str) -> bool:
    """Whether every way on from *loop* passes *target*, an ``if`` around it that tests the list *name* for not being
    empty taken as true (:func:`_not_empty`): an empty list has no row to print."""
    try:
        if flow.passes_after(loop, target):
            return True
        tests = [
            one
            for one in ancestors(target)
            if isinstance(one, ast.If)
            and one.lineno > (getattr(loop, "end_lineno", None) or loop.lineno)
            and _not_empty(one.test, name)
            and any(target is step or any(target is inner for inner in walk(step)) for step in one.body)
        ]
        if not tests:
            return False
        tests.sort(key=lambda one: one.lineno)
        previous: ast.stmt = loop
        for test in tests:
            if previous is not test and not flow.passes_after(previous, test):
                return False
            previous = test.body[0]
        return target is previous or flow.passes_after(previous, target)
    except ValueError:
        return False


def _walks_by(walk_loop: ast.AST, part: ast.Subscript, name: str) -> bool:
    """Whether *walk_loop* walks the whole list *name* by the slice *part* (``name[i : i + n]``): ``i = 0`` last bound
    before a ``while i < len(name)`` whose body adds ``n`` to ``i`` once, or ``for i in range(0, len(name), n)``."""
    cut = part.slice
    if not (
        isinstance(cut, ast.Slice)
        and isinstance(cut.lower, ast.Name)
        and isinstance(cut.upper, ast.BinOp)
        and isinstance(cut.upper.op, ast.Add)
        and isinstance(cut.upper.left, ast.Name)
        and cut.upper.left.id == cut.lower.id
        and cut.step is None
    ):
        return False
    index, width = cut.lower.id, ast.dump(cut.upper.right)
    if isinstance(walk_loop, ast.While):
        test = walk_loop.test
        if not (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.left, ast.Name)
            and test.left.id == index
            and isinstance(test.ops[0], ast.Lt)
            and _is_len(test.comparators[0], name)
        ):
            return False
        steps = [
            one
            for one in walk(walk_loop)
            if isinstance(one, ast.AugAssign) and isinstance(one.target, ast.Name) and one.target.id == index
        ]
        if len(steps) != 1 or not isinstance(steps[0].op, ast.Add) or ast.dump(steps[0].value) != width:
            return False
        func = enclosing_function(walk_loop)
        starts = [
            one
            for one in bindings(func, index)
            if not one.nested and getattr(site_of(one.site), "lineno", walk_loop.lineno) < walk_loop.lineno
        ] if func is not None else []
        if not starts:
            return False
        start = site_of(max(starts, key=lambda one: getattr(site_of(one.site), "lineno", 0)).site)
        return isinstance(start, ast.Assign) and isinstance(start.value, ast.Constant) and start.value.value == 0
    if isinstance(walk_loop, (ast.For, ast.AsyncFor)) and isinstance(walk_loop.target, ast.Name):
        over = walk_loop.iter
        return (
            walk_loop.target.id == index
            and isinstance(over, ast.Call)
            and isinstance(over.func, ast.Name)
            and over.func.id == "range"
            and len(over.args) == 3
            and isinstance(over.args[0], ast.Constant)
            and over.args[0].value == 0
            and _is_len(over.args[1], name)
            and ast.dump(over.args[2]) == width
        )
    return False


def attach_list_prints(
    read_sites: Iterable[ReadSiteNode], function_prints: Iterable[FunctionPrintsNode], modules: Iterable[SourceModule]
) -> int:
    """Give each read site the owner's prints after its first row loop that print every element of a list the loop
    puts each row into (:attr:`ReadSiteNode.list_prints`, :class:`ListPrint`; the lists :func:`_list_puts` kept):
    the list whole on every way on from the loop, or by slices in a walk over the whole of it every way on enters --
    a test of the list being empty taken as true -- nothing binding it again or changing it in place between
    (:func:`_kept_between`).  ``copyArchive.py::main`` puts each ``PandaID`` of 871's rows into ``jobs`` at 878 and
    prints ``str(jobs[iJob : iJob + nJob])`` at 885 walking ``jobs`` by 100.  Returns how many sites have one."""
    trees = {module.rel_path: module.tree for module in modules}
    printing = {(node.anchor.file, node.anchor.line_start): node for node in function_prints if node.anchor is not None}
    found = 0
    for site in read_sites:
        if not site._list_puts or not site.row_loops or site.anchor is None:
            continue
        func = _site_function(trees, site)
        node = printing.get((site.anchor.file, func.lineno)) if func is not None else None
        if func is None or node is None:
            continue
        statements = _own_statements(func)
        first = next(
            (one for one in own_nodes(func) if isinstance(one, _LOOPS) and one.lineno == site.row_loops[0].lines[0]),
            None,
        )
        if first is None:
            continue
        end = first.end_lineno or first.lineno
        made: dict[int, ListPrint] = {}
        for into, put in site._list_puts:
            for printed in node.statements:
                at = statements.get(printed.line)
                if at is None or printed.line <= end or printed.line in made:
                    continue
                kinds = {hole.expression: _list_hole(hole.expression, into) for row in printed.rows for hole in row.holes}
                whole = sorted(expression for expression, kind in kinds.items() if kind == "whole")
                cut = sorted(expression for expression, kind in kinds.items() if kind == "slice")
                if not (whole or cut) or not _kept_between(func, into, end, printed.line):
                    continue
                if whole and _passes_on(first, at, into):
                    made[printed.line] = ListPrint(line=printed.line, holes=whole, into=into, put=put.lineno)
                    continue
                walks = [one for one in flow.loops_around(at) if isinstance(one, _LOOPS) and one.lineno > end]
                if not cut or not walks:
                    continue
                walk_loop = walks[0]
                part = ast.parse(cut[0], mode="eval").body
                if isinstance(part, ast.Call):
                    part = part.args[0]
                if (
                    isinstance(part, ast.Subscript)
                    and _walks_by(walk_loop, part, into)
                    and _every_turn(walk_loop, at)
                    and _passes_on(first, walk_loop, into)
                ):
                    made[printed.line] = ListPrint(
                        line=printed.line,
                        holes=cut,
                        into=into,
                        put=put.lineno,
                        loop=[walk_loop.lineno, walk_loop.end_lineno or walk_loop.lineno],
                    )
        site.list_prints = [made[line] for line in sorted(made)]
        found += bool(made)
    return found


def _put_key(put: ast.stmt) -> Optional[ast.expr]:
    """What a hand-on keys the row by: the subscript's key of ``map[key] = value``, else the value put."""
    if isinstance(put, ast.Assign):
        for target in put.targets:
            if isinstance(target, ast.Subscript):
                return target.slice
        return None
    if isinstance(put, ast.Expr) and isinstance(put.value, ast.Call) and isinstance(put.value.func, ast.Attribute):
        at = _PUTS_VALUE.get(put.value.func.attr)
        return put.value.args[at] if at is not None and len(put.value.args) > at else None
    return None


def _root_name(expression: Optional[ast.expr]) -> str:
    """The name an attribute chain or a name starts from: ``taskSpec`` of ``taskSpec.jediTaskID``; ``""`` else."""
    while isinstance(expression, ast.Attribute):
        expression = expression.value
    return expression.id if isinstance(expression, ast.Name) else ""


def _handed_at(
    func: ast.FunctionDef | ast.AsyncFunctionDef, key_from: KeyFrom, value: Optional[ast.AST]
) -> list[ast.AST]:
    """The calls of *key_from*'s runs that run its statement with *value* under one of its term's binds: those at
    which the map the run is given can still hold it (:func:`sql.bound_values` at the call) --
    ``restartTasksForContentsUpdate_JEDI`` runs ``sqlTD`` in both arms of ``if taskStatus == "defined":`` and in a
    loop over another statement's rows, each with its own bind.  Every place it runs from where *value* is bound at
    none (an object's field)."""
    places = list(key_from._runs[1]) if key_from._runs is not None else []
    keys = re.findall(r":\w+", key_from.term)
    found: list[ast.AST] = []
    for run in key_from._executions:
        for call in run.calls or (run.call,):
            live = (
                bind
                for key in keys
                for bind in (
                    sql.bound_values(func, run.varmap, key, at=call)
                    if run.varmap is not None
                    else sql.inline_binds(call, key)
                )
            )
            if any(bind.value is value for bind in live) and not any(call is one for one in found):
                found.append(call)
    return found or places


def _landed_sources(
    froms: list[KeyFrom],
    landings: dict[str, list[_Landing]],
    sites: dict[str, ReadSiteNode],
    attributor: Optional[SpecAttributor],
    class_of: Optional[Callable[[str], Optional[str]]] = None,
) -> None:
    """Add to each KeyFrom a ``rows`` source of each statement whose rows the walk carried through calls to a run of
    its statement with them under one of its term's binds (:class:`_Landing`): the calls on the way
    (:attr:`KeySource.via`) and the column, by the walks of each select item (:func:`_column_choice`).  One per way."""
    by_call: dict[int, list[KeyFrom]] = {}
    for key_from in froms:
        if key_from.term and key_from._runs is not None:
            for node in key_from._runs[1]:
                by_call.setdefault(id(node), []).append(key_from)
    for name, found in landings.items():
        site = sites.get(name)
        if site is None:
            continue
        lists = _select_lists(cast(ast.AST, found[0].origin), site)
        for landing in found:
            for key_from in by_call.get(id(landing.call), ()):
                hit = [key.lstrip(":") for key in re.findall(r":\w+", key_from.term) if key.lstrip(":") in landing.held]
                if not hit:
                    continue
                via = [f"{file}:{call.lineno}" for _kind, file, _func, call in landing.way]
                if any(one.kind == KEY_ROWS and one.name == site.name and one.via == via for one in key_from.sources):
                    continue
                held = sorted(
                    number
                    for number, holdings in landing.items.items()
                    if any(_whole(holdings.get(key, _NOTHING)) for key in hit)
                )
                bound = key_from._binds[2] if key_from._binds is not None else []
                column, attr, unread = _column_choice(
                    lists,
                    held,
                    bound[0].value if bound else None,
                    site,
                    lambda column: (
                        _spec_attr(attributor, *cast("tuple[str, str]", column.split(".", 1)), class_of)
                        if column and attributor is not None
                        else ""
                    ),
                )
                source = KeySource(
                    kind=KEY_ROWS,
                    line=getattr(bound[0].site, "lineno", None) if bound else landing.call.lineno,
                    name=site.name,
                    site_owner=site.owner,
                    site_line=site.anchor.line_start,
                    paths=_spelled_paths(frozenset(path for key in hit for path in landing.held[key])),
                    column=column,
                    attr=attr,
                    column_unread=unread,
                    via=via,
                )
                source._way = landing.way
                key_from.sources.append(source)


def _attach_reaches(froms: list[KeyFrom], sites: dict[str, ReadSiteNode], reading: _Reading) -> None:
    """Fill :attr:`KeySource.reaches` / :attr:`KeySource.reaches_open` of each *same_rows* source of a read through
    calls (:func:`_reaches`), *reading* the crossings' own (:func:`attach_crossings`)."""
    at = {(site.owner, site.anchor.line_start): site for site in sites.values()}
    held: dict[tuple, tuple[list[str], list[OpenCrossing]]] = {}
    for key_from in froms:
        site = at.get((key_from.owner, key_from.statement))
        if not key_from.reads or site is None or key_from._binds is None:
            continue
        for source in key_from.sources:
            if not (source.same_rows and source.via and source._way):
                continue
            key = (site.name, tuple((kind, id(func), id(call)) for kind, _file, func, call in source._way))
            if key not in held:
                held[key] = _reaches(reading, site, key_from._binds[0], source._way)
            source.reaches, source.reaches_open = held[key]


def _reaches(
    reading: _Reading, site: ReadSiteNode, func: ast.AST, way: tuple
) -> tuple[list[str], list[OpenCrossing]]:
    """Where the rows of *site*, a read in *func* the walk reached by *way*, go next, going back up *way* alone: the
    calls *func* hands them to, then in each function up the way what its call there gives back and what it hands
    on -- to a caller the rows were returned to, and from the source's own function, every caller, as
    :meth:`_Crossings.back` reads one.  *site*'s owner aside."""
    crossings = _Crossings(reading)
    line = site.anchor.line_start
    rows = _rows_written(func, line, site.region[1]) if site.region else []  # type: ignore[arg-type]
    carry = _PathCarry(reading, site.anchor.file, func, (), start=rows)
    for call in _own_calls(func):
        if call.lineno != line and rows and carry.follows(call):
            crossings.into(carry, call)
    returned = carry.returns() if rows else _NOTHING
    for kind, file, step, call in reversed(way):
        if not returned:
            break
        if kind == "back":
            crossings.back(file, step, returned)
            returned = _NOTHING
            break
        carry = _PathCarry(reading, file, step, (), call_values={id(call): returned})
        owner = f"{file}::{def_name(step)}"
        if owner in reading.owners and reading.reads_in(carry):
            crossings._cross(owner)
        for other in _own_calls(step):
            if other is not call and carry.follows(other):
                crossings.into(carry, other)
        returned = carry.returns()
    if returned:
        _kind, file, step, _call = way[0]
        crossings.back(file, step, returned)
    crossings.found.discard(site.owner)
    return sorted(crossings.found), [
        OpenCrossing(owner=owner, line=at, callee=callee) for owner, at, callee in sorted(crossings.open)
    ]


def _same_rows(froms: list[KeyFrom], sites: dict[str, ReadSiteNode]) -> None:
    """Mark each ``rows`` source of a statement that names its source statement's own rows
    (:attr:`KeySource.same_rows`): the statement's KeyFroms on one of the source's tables fill every column naming a
    row of it (:func:`sqltext.table_identity`: its key, dated columns aside) from that column of the source's rows."""
    together: dict[tuple[str, int], list[KeyFrom]] = {}
    for key_from in froms:
        if key_from.term and key_from.table:
            together.setdefault((key_from.owner, key_from.statement), []).append(key_from)
    for listed in together.values():
        for table in sorted({key_from.table.lower() for key_from in listed}):
            identity = sqltext.table_identity(table)
            if not identity:
                continue
            by_source: dict[str, dict[str, list[KeySource]]] = {}
            for key_from in listed:
                column = _term_column(key_from.term).lower()
                if key_from.table.lower() != table or column not in identity:
                    continue
                for source in key_from.sources:
                    site = sites.get(source.name) if source.kind == KEY_ROWS else None
                    if (
                        site is not None
                        and source.column == f"{table}.{column}"
                        and table in {one.lower() for one in site.tables}
                    ):
                        by_source.setdefault(source.name, {}).setdefault(column, []).append(source)
            for columns in by_source.values():
                if set(columns) == identity:
                    for marked in columns.values():
                        for source in marked:
                            source.same_rows = True


def _spelled_paths(paths: _Paths) -> list[str]:
    """*paths* as :attr:`KeySource.paths` spells them: ``()`` for the value itself."""
    return sorted("".join(path) or "()" for path in paths)


#: One step of a path as :func:`_spelled_paths` spells it: ``...``, ``.*``, ``.name``, ``[*]``, ``[key]``, ``[0]``,
#: ``['K']`` (a text key may hold ``]``).
_SPELLED_STEP = re.compile(r"\.\.\.|\.\*|\.[A-Za-z_]\w*|\[(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|[^\]'\"]*)\]")


def unspelled_path(spelled: str) -> tuple[str, ...]:
    """A path :func:`_spelled_paths` spelled, back as its steps: ``.a[*]`` is ``(".a", "[*]")``, ``()`` the value
    itself."""
    if spelled == "()":
        return ()
    steps = tuple(_SPELLED_STEP.findall(spelled))
    if "".join(steps) != spelled:
        raise ValueError(f"not a spelled path: {spelled!r}")
    return steps


def paths_under(step: str, spelled: Iterable[str], element: bool = False, keys: bool = False) -> list[str]:
    """Where what a value holds at *spelled* (:attr:`KeySource.paths`) sits in its part *step*, spelled so: ``()``
    where the part is it or a part of it, none where the part holds none of it (:func:`_under`).  *element*: the
    part is the element a loop over the value takes -- a dict's key too (:func:`_elements`).  *keys*: the value is
    known as a dict, so that element is its key alone, not what its values hold (:func:`_keys`)."""
    paths = frozenset(unspelled_path(one) for one in spelled)
    if keys:
        return _spelled_paths(_keys(paths))
    return _spelled_paths(_elements(paths) if element else _under(step, paths))


def attach_key_sources(
    row_keys: list[RowKeySource],
    junctions: list[JunctionNode],
    calls: Optional[Calls],
    record: Optional["ReachGraph"],
    key_froms: Optional[list[KeyFrom]] = None,
    read_sites: Iterable[ReadSiteNode] = (),
    table_class: Optional[Callable[[str], Optional[str]]] = None,
    modules: Iterable[SourceModule] = (),
    attributor: Optional[SpecAttributor] = None,
    landings: Optional[dict[str, list[_Landing]]] = None,
    replying: Optional[dict[str, str]] = None,
) -> int:
    """Say where each write's row keys were filled from: :attr:`KeyFrom.sources`, and which parameter or field of
    ``self`` handed each guarded write its keys (:attr:`RowKeySource.handed_by`) -- with *modules*, a read
    statement's too, a KeyFrom for each row-naming term of each read site's run added to *key_froms*
    (:func:`_read_key_froms`); of a ``rows`` source, the column of the rows it is (:attr:`KeySource.column`), the
    values the rows' statement selects at which the term's statement never runs (:attr:`KeySource.never_at`) and
    whether the statement names those very rows (:attr:`KeySource.same_rows`) -- with *landings*
    (:func:`attach_crossings`'), a source too of each statement whose rows the walk carried through calls into the
    term's binds, by the calls on the way (:attr:`KeySource.via`), and where a read of the same rows so reached
    hands them on back up that way alone (:attr:`KeySource.reaches`); then, by those sources, whether each
    ``INSERT`` makes its row (:attr:`KeyFrom.new_row`, *table_class* saying whose rows a read site's tables hold),
    and which subjects a write persisting an object writes (:attr:`KeyFrom.writes`, the function's assignments on it);
    last, with *modules* and *attributor* (the one the attribute slice reads assignments with), a KeyFrom for each
    object of *modules* whose assigned fields no write persists, added to *key_froms* (:func:`_unpersisted`).
    *replying* (``{owner: "<version> <route>"}`` of the API endpoints) ends a hop of an object an endpoint returns at
    the request's answer (:attr:`KeptHop.replied`), where no function of the corpus calls it.

    After the reach record, because the carry reads a call by where it lands and by what the record reads as the
    database, and over the values the write's reader kept (``KeyFrom._binds``, ``RowKeySource._filled``), by one
    :class:`_Filled` per function, so the two records read one value alike.  *handed_by* is the first, in the keys'
    order, that a parameter or a field fills -- the key's value itself, or the field of a flushed spec naming its
    row (:meth:`_Filled.handed`); a KeyFrom lists every source and the part of the value each fills.  Returns how
    many records were read; without *calls* or *record* none is, every ``handed_by`` stays empty and no KeyFrom has
    a source.
    """
    if calls is None or record is None:
        return 0
    reading = _Reading(calls, {junction.owner for junction in junctions}, record)
    reading.replying = dict(replying or {})
    modules = list(modules)
    sites_of: dict[str, list[ReadSiteNode]] = {}
    for site in read_sites:
        sites_of.setdefault(site.owner, []).append(site)
    sites = {site.name: site for listed in sites_of.values() for site in listed}
    owners = {id(func): owner for module in modules for func, owner in functions_with_owner(module.tree)}
    filled: dict[int, tuple[ast.AST, _Filled]] = {}

    def of(func: ast.FunctionDef | ast.AsyncFunctionDef, file: str) -> _Filled:
        held = filled.get(id(func))
        if held is None:
            first, last = func.lineno, func.end_lineno or func.lineno
            sites = [
                site
                for site in sites_of.get(f"{file}::{def_name(func)}", ())
                if first <= site.anchor.line_start <= last
            ]
            held = filled[id(func)] = (
                func,
                _Filled(reading, file, func, sites, attributor, table_class, owners.get(id(func))),
            )
        return held[1]

    read = 0
    froms = list(key_froms or ())
    if key_froms is not None and modules:
        reads = _read_key_froms(sites.values(), {module.rel_path: module.tree for module in modules})
        key_froms.extend(reads)
        froms.extend(reads)
    handed: dict[int, ast.AST] = {}
    for key_from in froms:
        if key_from._binds is None:
            continue
        func, file, binds = key_from._binds
        reader = of(func, file)
        # A statement run with two texts can be given one bind by both.
        unique = {id(bind.value): bind for bind in binds}.values()
        key_from.sources = []
        for bind in unique:
            for source in reader.sources(bind.value, bind.site):
                handed[id(source)] = bind.value
                source._drawn_from = (func, bind.value, bind.site)
                key_from.sources.append(source)
        read += 1
    for key_from in froms:
        if attributor is not None and key_from.table and key_from.term:
            key_from.attr = _spec_attr(attributor, key_from.table, _term_column(key_from.term), table_class)
        if key_from._binds is None or key_from._runs is None:
            continue
        func, file, _values = key_from._binds
        reader = of(func, file)
        for source in key_from.sources:
            if source.kind == KEY_ROWS and source.name in sites and not source.via and sites[source.name].selects:
                places = _handed_at(func, key_from, handed.get(id(source)))
                source.never_at = reader.never_at(sites[source.name], places)
    if landings:
        _landed_sources(froms, landings, sites, attributor, table_class)
    if key_froms is not None and modules:
        # Where a row loop's row is not handed on: read once the KeyFroms say which later statements its rows name.
        _attach_falls(sites, froms, junctions, {module.rel_path: module.tree for module in modules}, of)
        # Which of those hand-ons a key drawn from the rows comes through.
        _attach_through(froms, sites)
        # And the tests on the way to those hand-ons that read a row's column: the rows handed on only where they hold.
        _attach_where(froms, sites, of)
    _same_rows(froms, sites)
    if landings:
        _attach_reaches(froms, sites, _Reading(calls, {junction.owner for junction in junctions}, record, True))
    _object_writes(froms, junctions)
    statements: dict[tuple[str, int, str], list[KeyFrom]] = {}
    for key_from in froms:
        if key_from._insert is not None:
            statements.setdefault((key_from.owner, key_from.statement, key_from.table), []).append(key_from)
    for together in statements.values():
        new_row, why, line = _new_row(together, sites, table_class or (lambda _table: None))
        for key_from in together:
            key_from.new_row, key_from.new_row_by, key_from.new_row_line = new_row, why, line
    for row_key in row_keys:
        if row_key._filled is None:
            continue
        func, file, values = row_key._filled
        reader = of(func, file)
        row_key.handed_by = next(
            (names[0] for value, at, steps in values if (names := reader.handed(value, at, steps))), ""
        )
        read += 1
    if attributor is not None and key_froms is not None:
        made = _unpersisted(froms, junctions, modules, attributor, reading, of)
        key_froms.extend(made)
        _attach_kept_hops(made, froms, reading)
    return read


def handed_births(
    key_froms: Iterable[KeyFrom],
    junctions: Iterable[JunctionNode],
    write_froms: Iterable[WriteFrom],
    parameter_froms: Iterable[ParameterFrom],
    modules: Iterable[SourceModule] = (),
) -> None:
    """Mark new each ``INSERT`` whose mark is :data:`NEW_ROW_HANDED` -- its key carried from a field of an object of
    the table's class handed in -- where the field was given a value on that object before the statement on every
    way, and none carried from another object's field (a passthrough arm).  In the function: the assignments of the
    field on the parameter that reach the statement, where the value it was handed does not
    (:func:`bamboo.codemap.reaching.reaching`, the parameter list written on entry) -- ``ppEventServiceJob``'s
    ``jobSpec.PandaID = int(val)`` from its job's ``RETURNING`` or ``None``, then the ``jobParamsTable`` row keyed by
    it.  Where the handed value may reach, in each caller its :class:`ParameterFrom` reaches: the assignments there
    on the object it hands, before the call (``storeJobs``' ``job.PandaID = new_panda_ids[idxJob]`` for
    ``insertNewJob``'s ``INSERT``, through ``bulk_insert_new_jobs`` too), by the arms' :class:`WriteFrom` s.  The
    value's kind is the arm's outcome.  Not of its class, then (:data:`NEW_ROW_OTHER_CLASS`), where
    (:attr:`KeyFrom.new_row_at`).  A way no assignment is read on -- an object read off a row of the class, a call
    handing what it was handed --, or a function binding the object's name again, leaves the statement not said."""
    outcomes: dict[tuple[str, str, int], str] = {}
    for junction in junctions:
        for branch in junction.branches:
            for line in (branch.line, *branch.other_lines):
                if line is not None:
                    outcomes[(junction.owner, junction.subject, line)] = branch.outcome
    stores: dict[tuple[str, str], list[WriteFrom]] = {}
    for one in write_froms:
        if one.role == WRITE_OBJECT:
            stores.setdefault((one.owner, one.subject), []).append(one)
    parameters = {(one.owner, one.line, one.parameter): one for one in parameter_froms}
    trees = {module.rel_path: module.tree for module in modules if module.tree is not None}
    statements: dict[tuple[str, int, str], list[KeyFrom]] = {}
    for key_from in key_froms:
        if key_from.new_row is None and key_from.new_row_by == NEW_ROW_HANDED:
            statements.setdefault((key_from.owner, key_from.statement, key_from.table), []).append(key_from)
    for together in statements.values():
        found: list[tuple[str, str]] = []
        for key_from in together:
            given = _field_given(key_from, stores, parameters, outcomes, trees)
            if given is None:
                break
            found += given
        else:
            if found and not any(outcome.startswith("passthrough(") for _at, outcome in found):
                for key_from in together:
                    key_from.new_row, key_from.new_row_by, key_from.new_row_at = True, NEW_ROW_OTHER_CLASS, found[0][0]


def _field_given(
    key_from: KeyFrom,
    stores: dict[tuple[str, str], list[WriteFrom]],
    parameters: dict[tuple[str, int, str], ParameterFrom],
    outcomes: dict[tuple[str, str, int], str],
    trees: Optional[dict[str, ast.AST]] = None,
) -> Optional[list[tuple[str, str]]]:
    """``(file:line, outcome)`` of each assignment giving the key's field on the object handed in its value, for each
    of *key_from*'s binds (see :func:`handed_births`); ``None`` where a bind is no field of a parameter, or a way
    gives it none."""
    if key_from._binds is None or not key_from._binds[2]:
        return None
    func, file, binds = key_from._binds
    found: list[tuple[str, str]] = []
    for bind in binds:
        value = bind.value
        if not (isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name)):
            return None
        root, attribute = value.value.id, value.attr
        source = next(
            (one for one in key_from.sources if one.kind == KEY_PARAMETER and one.name == root and one.attr), None
        )
        if source is None:
            return None
        statements = [node for node in own_nodes(func) if isinstance(node, ast.stmt)]
        if any(isinstance(target, ast.Name) and target.id == root for node in statements for target in targets_of(node)):
            return None
        assigned = [
            node
            for node in statements
            if any(
                isinstance(target, ast.Attribute)
                and target.attr == attribute
                and isinstance(target.value, ast.Name)
                and target.value.id == root
                for target in targets_of(node)
            )
        ]
        entry = True
        if assigned:
            reached = reaching(bind.site, [func.args, *assigned])
            entry = any(one is func.args for one in reached)
            found += [
                (f"{file}:{one.lineno}", outcomes.get((key_from.owner, source.attr, one.lineno), ""))
                for one in reached
                if isinstance(one, ast.stmt)
            ]
        if entry:
            handed = _callers_given(source, stores, parameters, outcomes, trees)
            if handed is None:
                return None
            found += handed
    return found


def _same_way(one: HeldSource, other: HeldSource) -> bool:
    """Whether two ways end at the same value: kind, name, owner and line of its site, and the steps past it."""
    return (one.kind, one.name, one.site_owner, one.site_line, list(one.steps)) == (
        other.kind,
        other.name,
        other.site_owner,
        other.site_line,
        list(other.steps),
    )


#: How many hand-ons :func:`_callers_given` follows -- a caller handing on, by its own parameter, the object it was
#: handed -- before a way is left unsaid.
_HAND_ON_HOPS = 3


def _callers_given(
    source: KeySource,
    stores: dict[tuple[str, str], list[WriteFrom]],
    parameters: dict[tuple[str, int, str], ParameterFrom],
    outcomes: dict[tuple[str, str, int], str],
    trees: Optional[dict[str, ast.AST]] = None,
) -> Optional[list[tuple[str, str]]]:
    """``(file:line, outcome)`` of each assignment of *source*'s field, in each caller its parameter's
    :class:`ParameterFrom` reaches, on the object that caller hands, before its call; ``None`` where a way has
    none.  A caller assigning none that hands on what it was handed -- a way ending at its own parameter, a part of
    it (``bulk_insert_new_jobs``' ``arg_list [*][0][0]``) -- is read on where that part was put (:func:`_put_given`),
    up to :data:`_HAND_ON_HOPS` hand-ons."""
    assert source.attr is not None
    parameter = parameters.get((source.site_owner, source.site_line or 0, source.name))
    return _given_by(parameter, source.attr, stores, parameters, outcomes, trees or {}, 0) or None


def _given_by(
    parameter: Optional[ParameterFrom],
    attr: str,
    stores: dict[tuple[str, str], list[WriteFrom]],
    parameters: dict[tuple[str, int, str], ParameterFrom],
    outcomes: dict[tuple[str, str, int], str],
    trees: dict[str, ast.AST],
    hops: int,
) -> Optional[list[tuple[str, str]]]:
    """The assignments of *attr* each way of *parameter* gives; ``None`` where one gives none.  Of a spread's two
    ways of one parameter through one call (``calls.spread_items``: ``args[0] if len(args) > 0 else kwargs["job"]``)
    the mapping's is read at each put where the sequence's holds nothing (:func:`_put_given`)."""
    if parameter is None or not parameter.sources:
        return None
    ways = [way for way in parameter.sources if way.kind != KEY_CONSTANT]
    found: list[tuple[str, str]] = []
    for way in ways:
        if any(_spread_pair(other, way) for other in ways):
            continue  # a mapping's item read beside the sequence's (below)
        other = next((one for one in ways if _spread_pair(way, one)), None)
        given = _given_on(way, attr, stores, parameters, outcomes, trees, hops, other)
        if given is None:
            return None
        found += given
    return found


def _spread_pair(way: HeldSource, other: HeldSource) -> bool:
    """Whether *other* is the ``**K`` item beside *way*, the ``*X`` item, of one parameter through one call: both
    parts of the same parameter handed on, through the same call, *way*'s last step an index and *other*'s a name."""
    return (
        other is not way
        and way.kind == other.kind == KEY_PARAMETER
        and (way.site_owner, way.site_line, way.name) == (other.site_owner, other.site_line, other.name)
        and way.route[:1] == other.route[:1]
        and bool(way.steps)
        and bool(other.steps)
        and way.steps[-1][1:-1].isdigit()
        and other.steps[-1].startswith("['")
    )


def _given_on(
    way: HeldSource,
    attr: str,
    stores: dict[tuple[str, str], list[WriteFrom]],
    parameters: dict[tuple[str, int, str], ParameterFrom],
    outcomes: dict[tuple[str, str, int], str],
    trees: dict[str, ast.AST],
    hops: int,
    other: Optional[HeldSource] = None,
) -> Optional[list[tuple[str, str]]]:
    """The assignments of *attr* on the object *way* ends at, in its function before the call the way leaves it by --
    or, where none and the way ends at a part of that function's own parameter, where that part was put in the
    callers it is handed on from (:func:`_put_given`, *other* the spread's other item); ``None`` where none."""
    file = way.site_owner.partition("::")[0]
    call = next((int(at.rpartition(":")[2]) for at in way.route if at.rpartition(":")[0] == file), None)
    if not way.site_owner or call is None:
        return None
    there = [
        one
        for one in stores.get((way.site_owner, attr), ())
        if one.line < call and any(_same_way(held, way) for held in one.sources)
    ]
    if there:
        return [(f"{file}:{one.line}", outcomes.get((one.owner, one.subject, one.line), "")) for one in there]
    if way.kind != KEY_PARAMETER or not way.steps or hops >= _HAND_ON_HOPS:
        return None
    return _put_given(way, attr, stores, parameters, outcomes, trees, hops + 1, other)


def _put_given(
    way: HeldSource,
    attr: str,
    stores: dict[tuple[str, str], list[WriteFrom]],
    parameters: dict[tuple[str, int, str], ParameterFrom],
    outcomes: dict[tuple[str, str, int], str],
    trees: dict[str, ast.AST],
    hops: int,
    other: Optional[HeldSource] = None,
) -> Optional[list[tuple[str, str]]]:
    """*way*, a part (its *steps*) of what a function was handed and hands on, read in each way of the parameter's
    :class:`ParameterFrom`: each put placing a value there (:func:`_put_objects`), the name it puts there given the
    field on every way to the put (:func:`_assigned_at_put`) -- or, where it puts a part of what its own function
    was handed and every way of its value was read (no stop), read on so.  *other*, a ``**K``'s item of the same
    parameter, is read at each put whose display holds nothing at *way*'s steps: the parameter is the mapping's
    there.  A way changed on its way to the call by a change not of an attribute -- a put, an item's store, a merge
    (``kwargs.update(new_kwargs)``) -- may hold another object there, and a put holding nothing at either is no way
    of the object; a way not read, or so changed where it is read, leaves *way* unsaid: ``None``."""
    parameter = parameters.get((way.site_owner, way.site_line or 0, way.name))
    if parameter is None or not parameter.sources or _parts_changed(way):
        return None
    found: list[tuple[str, str]] = []
    for held in parameter.sources:
        if held.kind == KEY_CONSTANT:
            continue
        objects = _put_objects(held, way.steps, other.steps if other is not None else None, trees)
        if objects is None:
            return None
        for put, steps, placed, ways in objects:
            if other is not None and steps == other.steps and _parts_changed(other):
                return None
            given = None
            if isinstance(placed, ast.Name):
                given = _assigned_at_put(put, placed.id, attr, stores, outcomes, trees)
            if given is None and not put.value_stops and hops < _HAND_ON_HOPS:
                handed = [
                    _put_given(value, attr, stores, parameters, outcomes, trees, hops + 1)
                    if value.kind == KEY_PARAMETER and value.steps
                    else None
                    for value in ways
                ]
                if handed and all(one is not None for one in handed):
                    given = [found_one for one in handed for found_one in cast(list, one)]
            if given is None:
                return None
            found += given
    return found or None


def _parts_changed(way: HeldSource) -> bool:
    """Whether *way* carries a change not of an attribute: one that may put another value at a part it steps through."""
    return any(not change.key.startswith(".") for change in way.changes)


def _put_objects(
    held: HeldSource, steps: list[str], other: Optional[list[str]], trees: dict[str, ast.AST]
) -> Optional[list[tuple[HeldChange, list[str], ast.expr, list[HeldSource]]]]:
    """``[(put, steps, expression, ways)]``: each put of *held* -- a container made empty, whole -- at the first of
    *steps* placing a value at the rest of them (:func:`_put_place`: ``[0][0]``, the ``job`` of the display
    ``storeJobs`` appends), or where its display holds nothing there at the rest of *other*'s, with the steps it is
    placed by, the expression placed and the ways of the value read there.  A put whose display holds nothing at
    either is no way of the object and left out; ``None`` where that is not read -- no such container, one kept
    beside its puts, a put whose place is not known.  A container whose way goes through calls keeping its elements
    is read as :func:`heldfrom.held_elements` reads it (:func:`heldfrom.elements_read`)."""
    from bamboo.codemap.panda.heldfrom import _puts_at, elements_read

    if not steps or not elements_read(held) or (other is not None and other[:1] != steps[:1]):
        return None
    puts = [one for one in held.changes if _puts_at(one, steps[0])]
    if not puts:
        return None
    found: list[tuple[HeldChange, list[str], ast.expr, list[HeldSource]]] = []
    for put in puts:
        for placing in (steps, other):
            if placing is None:
                continue
            placed = _put_place(put, placing[1:], trees)
            if placed is None:
                return None
            if placed is _NOT_HELD:
                continue
            rest = "".join(placing[1:])
            landed = [value for value in put.value if (rest in value.paths if rest else not value.paths)]
            ways = [one.model_copy(update={"paths": []}) for one in landed]
            found.append((put, placing, cast(ast.expr, placed), ways))
            break
    return found


#: What :func:`_put_place` answers where the put's display holds nothing at the steps.
_NOT_HELD = "not held"


def _put_place(put: HeldChange, steps: list[str], trees: dict[str, ast.AST]) -> object:
    """The expression *put* puts at *steps* of its value (:func:`_put_value`), read through list, tuple and dict
    displays: ``job`` at ``[0][0]`` of ``[[job, user], {...}]``.  :data:`_NOT_HELD` where a display holds nothing
    there -- ``[]``'s ``[0]``, a dict display without the key --; ``None`` where that is not known: the value not
    read, a part no display, a display with a ``*`` or ``**`` in it."""
    node = _put_value(put, trees)
    if node is None:
        return None
    for step in steps:
        index = re.fullmatch(r"\[(\d+)\]", step)
        key = re.fullmatch(r"\['([^'\\]*)'\]", step)
        if index and isinstance(node, (ast.List, ast.Tuple)):
            if any(isinstance(one, ast.Starred) for one in node.elts):
                return None
            if len(node.elts) <= int(index.group(1)):
                return _NOT_HELD
            node = node.elts[int(index.group(1))]
        elif key and isinstance(node, ast.Dict):
            if not all(isinstance(name, ast.Constant) for name in node.keys):
                return None
            values = [
                value
                for name, value in zip(node.keys, node.values, strict=True)
                if cast(ast.Constant, name).value == key.group(1)
            ]
            if not values:
                return _NOT_HELD
            node = values[-1]
        else:
            return None
    return node


def _put_value(put: HeldChange, trees: dict[str, ast.AST]) -> Optional[ast.expr]:
    """The value *put* -- an ``append`` or an item's store, made in the function of the container's way -- puts, as
    its file spells it at its line (:attr:`HeldChange.value_text` is cut: TB 476's display is longer); ``None`` where
    it is no such put, or its line holds none or several."""
    file, _sep, line = put.at.rpartition(":")
    tree = trees.get(file)
    if put.via or tree is None or not line.isdigit():
        return None
    found: list[ast.expr] = []
    if put.kind == CHANGE_METHOD and put.what == "append":
        found = [
            node.args[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and node.lineno == int(line)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "append"
            and len(node.args) == 1
            and not node.keywords
        ]
    elif put.kind == CHANGE_STORE:
        found = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and node.lineno == int(line)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Subscript)
        ]
    return found[0] if len(found) == 1 else None


def _assigned_at_put(
    put: HeldChange,
    name: str,
    attr: str,
    stores: dict[tuple[str, str], list[WriteFrom]],
    outcomes: dict[tuple[str, str, int], str],
    trees: dict[str, ast.AST],
) -> Optional[list[tuple[str, str]]]:
    """``(file:line, outcome)`` of the assignments of *attr* on *name*, the name *put* puts (:func:`_put_place`), in
    the put's function, that reach the put, where every way from a binding of the name to the put passes one: the
    object put is the one given the field in that turn (``storeJobs``' ``job.PandaID = new_panda_ids[idxJob]`` at 358
    before the append at 476-478; 525's, after it, not), whatever else of the put's value is not read.  A turn
    reaching the put round an assignment -- a ``continue``, a branch -- puts a job with none: ``None``."""
    file, _sep, line = put.at.rpartition(":")
    tree = trees.get(file)
    if tree is None or not line.isdigit():
        return None
    funcs = [
        node for node, _cls in functions_with_owner(tree) if node.lineno <= int(line) <= (node.end_lineno or node.lineno)
    ]
    if not funcs:
        return None
    func = min(funcs, key=lambda node: (node.end_lineno or node.lineno) - node.lineno)
    statements = [node for node in own_nodes(func) if isinstance(node, ast.stmt) and not isinstance(node, _COMPOUND)]
    put_statement = next((node for node in statements if node.lineno <= int(line) <= (node.end_lineno or node.lineno)), None)
    lines = {node.lineno for node in statements}
    there = [
        one
        for (owner, subject), ones in stores.items()
        if subject == attr and owner.partition("::")[0] == file
        for one in ones
        if one.expression == name and one.line in lines
    ]
    assignments = [node for node in statements if node.lineno in {one.line for one in there}]
    if put_statement is None or not assignments:
        return None
    binders = [
        node
        for node in own_nodes(func)
        if isinstance(node, ast.stmt)
        and (
            any(isinstance(target, ast.Name) and target.id == name for target in targets_of(node))
            or (
                isinstance(node, (ast.For, ast.AsyncFor))
                and name in {bound for bound, _slot, _unpacked in names_bound_by(node.target)}
            )
        )
    ]
    starts = [func.args, *binders]  # type: ignore[attr-defined]
    reached = reaching(put_statement, [*starts, *assignments])
    if any(one is start for one in reached for start in starts):
        return None
    given = {one.lineno for one in reached if isinstance(one, ast.stmt)}
    return [(f"{file}:{one.line}", outcomes.get((one.owner, one.subject, one.line), "")) for one in there if one.line in given]


def unset_births(
    junctions: list[JunctionNode],
    key_froms: Iterable[KeyFrom],
    unset: dict[tuple[str, str], str],
    modules: Iterable[SourceModule],
    map_id: str,
    derived_from: str,
) -> None:
    """An arm at each ``INSERT`` making a row (:attr:`KeyFrom.new_row`) of an object written whole -- its
    ``valuesMap()``, not its changed fields only -- for each field its class's map gives a value when unset
    (*unset*, :func:`progress.spec_unset_values`): ``insertNewJob``'s ``INSERT`` writes ``0`` for a job's
    ``taskBufferErrorCode`` no code set.  The arm is the field's value, tier 1, under the statement's own path
    condition, and :attr:`Branch.unset_default` says it holds only where the field is unset there; each KeyFrom of
    the statement writes the field at the statement's line, as a reader asking whether a write makes its row reads
    a write's lines (:attr:`KeyFrom.writes`).  A junction of the field and the function is made where none is."""
    by_name = {junction.name: junction for junction in junctions}
    module_of = {module.rel_path: module for module in modules}
    statements: dict[tuple[str, int, str], list[KeyFrom]] = {}
    for key_from in key_froms:
        if key_from.new_row is True and key_from._object is not None and key_from._binds is not None:
            statements.setdefault((key_from.owner, key_from.statement, key_from.table), []).append(key_from)
    for (owner, line, _table), together in sorted(statements.items()):
        _spelled, obj_class, mades, _excluded = together[0]._object  # type: ignore[misc]
        if not mades or any(_changed_only(made) for made in mades):
            continue
        func, file, _binds = together[0]._binds  # type: ignore[misc]
        module = module_of.get(file)
        node = next(
            (one for one in own_nodes(func) if isinstance(one, ast.stmt) and one.lineno == line and not isinstance(one, _COMPOUND)),
            None,
        )
        if module is None or node is None:
            continue
        condition = path_condition(node)
        for (spec_class, attribute), value in sorted(unset.items()):
            if spec_class != obj_class:
                continue
            subject = f"{spec_class}.{attribute}"
            name = JunctionNode.make_name(map_id, subject, owner)
            junction = by_name.get(name)
            if junction is None:
                junction = by_name[name] = JunctionNode(
                    map_id=map_id,
                    derived_from=derived_from,
                    name=name,
                    subject=subject,
                    owner=owner,
                    attribution="certain",
                    anchor=Anchor(
                        package=module.package, file=file, line_start=line, line_end=line, blob_sha=module.blob_sha
                    ),
                )
                junctions.append(junction)
            if any(branch.line == line and branch.unset_default for branch in junction.branches):
                continue
            junction.branches.append(
                Branch(outcome=value, tier=1, line=line, path_condition=list(condition), unset_default=subject)
            )
            for key_from in together:
                key_from.writes[subject] = sorted({*key_from.writes.get(subject, ()), line})


#: Statements holding others: never the one a run's call is on.
_COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.FunctionDef, ast.ClassDef)


def attach_count_prints(
    key_froms: Iterable[KeyFrom], junctions: Iterable[JunctionNode], setters: dict[str, Any]
) -> None:
    """Give each branch whose write lands at a statement (:attr:`KeyFrom.writes`) what its function prints under a
    test of the row count of the statement's runs (:attr:`Branch.count_prints`, :func:`progress.count_prints`): the
    lock ``UPDATE``'s ``lockedBy``, ``lockedTime`` and ``modificationTime`` arms get ``failed to lock
    jediTaskID={}``, said where the run changed not exactly one row.  The SQL arms and the attribute arms an object's
    write carries alike, by the lines the statement writes each subject on.

    A branch gets only the prints one of its lines can be followed by in the same turn, by what its own way binds
    (:func:`flow.ruled_out_after`): ``reactivatePendingTasks_JEDI``'s two statements share one run, and the
    ``timeoutFlag`` each arm's way binds gives ``sqlTU``'s arms only ``action=reactivate`` and ``sqlTO``'s only
    ``timeout``.  The prints holding the count itself in a hole go to :attr:`Branch.printed_counts` the same way
    (:func:`progress.printed_counts`): ``updateJobStatus``'s ``nUp={nUp}``.

    Each print with the run it is of (:attr:`CountPrint.run`, :attr:`PrintedCount.run`): a branch whose write lands
    at several statements gets the prints of each one's runs, and the line alone does not say which run counted --
    ``prepareTasksToBeFinished_JEDI``'s ``lockedBy`` arm writes in ``sqlTU`` and ``sqlTUU``, and its ``nRow`` at 4092
    is ``sqlTUU``'s run's."""
    by_subject = {(junction.subject, junction.owner): junction for junction in junctions}
    done: set[tuple[str, int]] = set()
    for key_from in key_froms:
        if key_from._runs is None or (key_from.owner, key_from.statement) in done:
            continue
        done.add((key_from.owner, key_from.statement))
        func, calls = key_from._runs
        run = key_from.statement
        printed = sorted(
            {
                (one.line, one.frame, one.rows, run): one.model_copy(update={"run": run})
                for call in calls
                for one in progress.count_prints(func, call, setters)
            }.items()
        )
        counted = sorted(
            {
                (one.line, one.frame, run): one.model_copy(update={"run": run})
                for call in calls
                for one in progress.printed_counts(func, call, setters)
            }.items()
        )
        if not printed and not counted:
            continue
        statements = _own_statements(func)
        together = [one for one in key_froms if one.owner == key_from.owner and one.statement == key_from.statement]
        written: dict[str, set[int]] = {}
        for one in together:
            for subject, at in one.writes.items():
                written.setdefault(subject, set()).update(at)
        for subject, lines in written.items():
            junction = by_subject.get((subject, key_from.owner))
            if junction is None:
                continue
            for branch in junction.branches:
                arm_lines = {line for line in (branch.line, *branch.other_lines) if line is not None} & lines
                if not arm_lines:
                    continue
                arms = [statements[line] for line in sorted(arm_lines) if line in statements]
                held = {(one.line, one.frame, one.rows, one.run): one for one in branch.count_prints}
                held.update((key, one) for key, one in printed if _can_follow(arms, one.line, statements))
                branch.count_prints = [held[key] for key in sorted(held)]
                kept = {(one.line, one.frame, one.run): one for one in branch.printed_counts}
                kept.update((key, one) for key, one in counted if _can_follow(arms, one.line, statements))
                branch.printed_counts = [kept[key] for key in sorted(kept)]


def _can_follow(arms: list[ast.stmt], line: int, statements: dict[int, ast.stmt]) -> bool:
    """Whether the print at *line* can follow one of *arms* in the same turn (:func:`flow.ruled_out_after`); so it
    can where either is not placed."""
    return line not in statements or not arms or any(not flow.ruled_out_after(arm, statements[line]) for arm in arms)


def _own_statements(func: ast.AST) -> dict[int, ast.stmt]:
    """The statement holding no block (:data:`_COMPOUND`) that starts each line of *func*'s own body -- not a nested
    function's or class's --, the first on its line where a line holds two."""
    found: dict[int, ast.stmt] = {}
    stack: list[ast.AST] = list(getattr(func, "body", []))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.stmt) and not isinstance(node, _COMPOUND):
            held = found.get(node.lineno)
            if held is None or node.col_offset < held.col_offset:
                found[node.lineno] = node
        stack.extend(ast.iter_child_nodes(node))
    return found


def parameter_ends(key_froms: Iterable[KeyFrom]) -> list[tuple[str, ast.AST, str]]:
    """``(file, function, parameter)`` for each parameter a KeyFrom's source ends at -- the function reading the
    term's binds was handed the value there -- each once; and each such source pointed at the parameter's
    :class:`ParameterFrom` (*site_owner*, *site_line*), as a GuardFrom's way is (:func:`heldfrom.owner_of`).  What
    each call hands the parameter is then read once for every reader: ``updateTask_JEDI``'s ``status IN
    (:old___in)`` from *oldStatus*, ``JobGenerator``'s ``statusForJobGenerator() + ['pending']``;
    ``updateInFilesReturnPandaIDs``' ``dispatchDBlock=:dispatchDBlock`` from *dataset*, the Activator's."""
    found: dict[tuple[str, int, str], tuple[str, ast.AST, str]] = {}
    for key_from in key_froms:
        if key_from._binds is None:
            continue
        func, file, _binds = key_from._binds
        arguments = func.args
        named = {
            one.arg
            for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg)
            if one is not None
        }
        for source in key_from.sources:
            if source.kind != KEY_PARAMETER or source.name not in named:
                continue
            source.site_owner = f"{file}::{def_name(func)}"
            source.site_line = func.lineno
            found.setdefault((source.site_owner, func.lineno, source.name), (file, func, source.name))
    return list(found.values())


def needed_parameters(
    read_sites: Iterable[ReadSiteNode], junctions: Iterable[JunctionNode], trees: dict[str, ast.AST]
) -> list[tuple[str, ast.AST, str]]:
    """``(file, function, parameter)`` for each parameter a read site's or a junction's value waits for
    (:attr:`ConditionValue.needs`) and each a branch's kept bind is filled with (:class:`PreconditionBind`), each
    once, and each value's :attr:`~ConditionValue.need_owners` filled: the owner of the function its need names.  A
    need names the function bare -- ``lockJobOutputReport.time_limit`` -- and TaskBuffer's wrapper of that name is
    another function; the one meant is the function the value was read in, or one enclosing it: a read site's or a
    junction's own, and for a call reading the functions of its route, the outermost first, whose parameter the route
    leaves unfixed (:class:`CallReading`).  So is each parameter a test a term is added under reads at the read
    site (:attr:`GuardRead.at_site`): ``_get_tasks_datasets_with_unprocessed_inputs``' ``merge_un_throttled``, which
    decides its ``type IN`` terms (1812, 1820, 1836) -- but a method's receiver, read through its fields.  Read with
    the guards' ways (:func:`heldfrom.guard_froms`' *parameters*), so each ParameterFrom says what the callers hand:
    ``unlockJobOutputReport``'s ``lock_offset``, adder_gen's ``self.lock_offset``.  A need whose function or parameter
    is not found is left without an owner."""
    found: dict[tuple[str, int, str], tuple[str, ast.AST, str]] = {}

    def own(record_owner: str) -> list[tuple[str, ast.AST]]:
        file, _, name = record_owner.partition("::")
        tree = trees.get(file)
        func = def_named(tree, name) if tree is not None and name else None
        return [(file, func)] if func is not None else []

    def read(holders: list[tuple[str, ast.AST]], held: object) -> None:
        for one in _needing(held):
            if isinstance(one, GuardRead):
                name, _, parameter = one.at_site.rpartition(".")
                placed = _needed_function(holders, name, parameter)
                if placed is not None and not _receiver(placed[1], parameter):
                    file, func = placed
                    found.setdefault((f"{file}::{def_name(func)}", func.lineno, parameter), (file, func, parameter))
                continue
            if isinstance(one, PreconditionBind):
                placed = _needed_function(own(one.owner), one.owner.partition("::")[2], one.parameter, named=False)
                if placed is not None:
                    file, func = placed
                    found.setdefault((f"{file}::{def_name(func)}", func.lineno, one.parameter), (file, func, one.parameter))
                continue
            for need in one.needs:
                name, _, parameter = need.rpartition(".")
                placed = _needed_function(holders, name, parameter)
                if placed is None:
                    continue
                file, func = placed
                spelled = f"{file}::{def_name(func)}"
                one.need_owners[need] = spelled
                found.setdefault((spelled, func.lineno, parameter), (file, func, parameter))

    for site in read_sites:
        holders = own(site.owner)
        read(holders, [getattr(site, name) for name in type(site).model_fields if name != "call_readings"])
        for route in site.call_readings:
            outward: list[tuple[str, ast.AST]] = []
            for call in reversed(route.chain):
                file, _, line = call.rpartition(":")
                tree = trees.get(file)
                func = _holding(tree, int(line)) if tree is not None and line.isdigit() else None
                if func is not None:
                    outward.append((file, func))
            read([*outward, *holders], route)
    for junction in junctions:
        read(own(junction.owner), junction.branches)
    return list(found.values())


def _needing(held: object) -> Iterator["ConditionValue | PreconditionBind | GuardRead"]:
    """Every :class:`ConditionValue` with needs, every :class:`PreconditionBind` and every :class:`GuardRead` with an
    *at_site* in *held*, a record's fields."""
    if isinstance(held, ConditionValue) and held.needs:
        yield held
    if isinstance(held, PreconditionBind):
        yield held
        return
    if isinstance(held, GuardRead):
        if held.at_site:
            yield held
        return
    if isinstance(held, BaseModel):
        for name in type(held).model_fields:
            yield from _needing(getattr(held, name))
    elif isinstance(held, (list, tuple)):
        for one in held:
            yield from _needing(one)
    elif isinstance(held, dict):
        for one in held.values():
            yield from _needing(one)


def _needed_function(
    holders: list[tuple[str, ast.AST]], name: str, parameter: str, named: bool = True
) -> Optional[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """The first of *holders*, or a function enclosing it, named *name* (with *named*; else the holder itself) that
    has a parameter *parameter*."""
    for file, func in holders:
        for one in (func, *pathcond.ancestors(func)):
            if not isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if named and one.name != name:
                continue
            arguments = one.args
            if parameter in {
                held.arg
                for held in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg)
                if held is not None
            }:
                return file, one
            if not named:
                break
    return None


def _receiver(func: ast.FunctionDef | ast.AsyncFunctionDef, parameter: str) -> bool:
    """Whether *parameter* is *func*'s receiver: its first positional parameter, ``self`` or ``cls``, as
    :func:`_guard_read` counts a call's positions."""
    positional = [*func.args.posonlyargs, *func.args.args]
    return bool(positional) and positional[0].arg == parameter and parameter in ("self", "cls")


def _holding(tree: ast.AST, line: int) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The innermost function of *tree* whose lines hold *line*."""
    found: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    for node in walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if found is None or node.lineno >= found.lineno:
                found = node
    return found


def attach_routes(key_froms: Iterable[KeyFrom], calls: Optional[Calls]) -> None:
    """Fill each KeyFrom's :attr:`~KeyFrom.routes`, :attr:`~KeyFrom.routes_open`, :attr:`~KeyFrom.out_on` and
    :attr:`~KeyFrom.ruled_out_on`: the routes of calls into its function (on through a part of a caller's parameter,
    :meth:`Calls.routes`' *parts*), whether a call by the function's name is placed nowhere, the routes on which no
    place its write runs from runs -- each ruled out by the constants the route hands the function's flag parameters,
    as a read site's route says its statement is not run (``CallReading.not_run``, :func:`sql.at_call`), or a route
    never entering the function --, and those that never do (:func:`_route_ruled_out`).  Without *calls*, nothing is
    filled."""
    if calls is None:
        return
    held: dict[int, _Routed] = {}
    for record in key_froms:
        if record._runs is None:
            continue
        func, places = record._runs
        found = held.get(id(func))
        if found is None or found.func is not func:
            owned = calls.types.method_class(record.file, func)
            target = Target(record.file, func, owned[1] if owned else None)
            routes, _stops = calls.routes(target, parts=True)
            tested = _flag_parameters(func)
            found = held[id(func)] = _Routed(
                func,
                routes,
                [_route_constants(calls, target, route.sites, tested) for route in routes],
                [_route_ruled_out(calls, route) for route in routes],
                _part_hops(calls, target, routes),
                calls.routes(target)[1],
                {},
            )
        by_constants = [
            bool(constants and places and all(pathcond.ruled_out_by(place, func, constants) for place in places))
            for constants in found.constants
        ]
        record.routes = len(found.routes)
        record.routes_open = bool(
            _stops_counted(
                calls,
                found.routes,
                found.hops,
                [ruled or 0 <= shut < hop for ruled, shut, hop in zip(by_constants, found.shut, found.hops, strict=True)],
                found.whole,
                found.beyond,
            )
        )
        record.out_on = [
            list(route.chain) for route, ruled, shut in zip(found.routes, by_constants, found.shut, strict=True)
            if ruled or shut >= 0
        ]
        record.ruled_out_on = [
            RouteRuledOut(chain=list(route.chain), at=_call_at(route.sites[shut]))
            for route, shut in zip(found.routes, found.shut, strict=True)
            if shut >= 0
        ]


class _Routed(NamedTuple):
    """:func:`attach_routes`' reading of one function's routes, for every KeyFrom of it: the routes (with *parts*),
    each one's constants, the index of the call it is ruled out at (-1 where none) and of its first part hop (-1 where
    none) (:func:`_route_ruled_out`, :func:`_part_hops`), the stops of the routes without parts, and the stops beyond
    each part hop as :func:`_stops_counted` reads them."""

    func: ast.AST
    routes: list[Route]
    constants: list[dict[str, object]]
    shut: list[int]
    hops: list[int]
    whole: list[str]
    beyond: dict[tuple[str, ...], list[str]]


def _part_hops(calls: Calls, target: Target, routes: Sequence[Route]) -> list[int]:
    """For each of *routes* into *target*, the index of its first call handing its callee only a part of one of its own
    function's parameters (:data:`~bamboo.codemap.calls.HANDS_PART`), the route going on past it; -1 where every call
    it goes on past hands one whole."""
    found = []
    for route in routes:
        into, hop = target, -1
        for index, site in enumerate(route.sites[:-1]):
            if calls.hands_on(site, into, parts=True) == HANDS_PART:
                hop = index
                break
            owned = calls.types.method_class(site.file, site.func)
            into = Target(site.file, site.func, owned[1] if owned else None)
        found.append(hop)
    return found


def _stops_counted(
    calls: Calls,
    routes: Sequence[Route],
    hops: Sequence[int],
    near: Sequence[bool],
    whole: Sequence[str],
    beyond: dict[tuple[str, ...], list[str]],
) -> list[str]:
    """The stops of *routes* (:meth:`Calls.routes` with *parts*) that may hide a way the function runs on: those of its
    routes without parts, *whole*, the target's own and its whole forwarders'; and those beyond a part hop (*hops*)
    where a route through that call may run -- one not out by what lies on the function's side of the hop (*near*: its
    constants, a call before the hop ruled out).  Constants never cross a part (:meth:`Calls.route_constant`), so where
    every route through the hop is out on this side, so is every route a caller not placed beyond it would make.
    *beyond* holds each hop's stops, read once (keyed by the chain up to the hop)."""
    stops = list(whole)
    every: dict[tuple[str, ...], tuple[CallSite, int, bool]] = {}
    for route, hop, out in zip(routes, hops, near, strict=True):
        if hop < 0:
            continue
        key = tuple(route.chain[: hop + 1])
        site, _hop, all_out = every.get(key, (route.sites[hop], hop, True))
        every[key] = (site, hop, all_out and out)
    for key, (site, hop, all_out) in every.items():
        if all_out:
            continue
        if key not in beyond:
            owned = calls.types.method_class(site.file, site.func)
            beyond[key] = calls.routes(Target(site.file, site.func, owned[1] if owned else None), hop + 1, parts=True)[1]
        stops.extend(one for one in beyond[key] if one not in stops)
    return stops


def _object_writes(key_froms: list[KeyFrom], junctions: list[JunctionNode]) -> None:
    """Add to a KeyFrom persisting an object the subjects the function assigns on that object, at the
    assignments' lines -- ``killJob``'s ``job.jobStatus = ...`` written by its ``INSERT`` of ``job.valuesMap()``.
    The assignments are the attribute slice's junctions, so their lines are the branches a reader joins on; only
    those whose value the object's ``valuesMap()``, or the flush call handed it, takes are in what it writes
    (:func:`_reaching`), however they assign (insertNewJob's ``job.currentPriority += 1`` and
    ``(job.jobsetID,) = self.cur.fetchone()``), and not one the write takes back out (``updateTask_JEDI``'s
    ``resetChangedAttr("jediTaskID")``); one on the object only perhaps brings its holes (*through_holes*)."""
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)
    for key_from in key_froms:
        if key_from._object is None or key_from._binds is None:
            continue
        spelled, obj_class, mades, excluded = key_from._object
        func = key_from._binds[0]
        obj = ast.parse(spelled, mode="eval").body
        for junction in by_owner.get(key_from.owner, ()):
            spec, _dot, attribute = junction.subject.rpartition(".")
            if spec != obj_class or attribute in excluded:
                continue
            reached = _reaching(func, obj, attribute, mades)
            answered = set(reached.lines)
            lines = sorted(
                {
                    line
                    for branch in junction.branches
                    for line in [branch.line, *branch.other_lines]
                    if line in answered
                }
            )
            if lines:
                key_from.writes[junction.subject] = sorted({*key_from.writes.get(junction.subject, ()), *lines})
                key_from.through_holes = sorted(
                    {
                        *key_from.through_holes,
                        *(
                            hole
                            for line in lines
                            for hole in reached.perhaps.get(line, ())
                        ),
                    }
                )


def _unpersisted(
    key_froms: list[KeyFrom],
    junctions: list[JunctionNode],
    modules: Iterable[SourceModule],
    attributor: SpecAttributor,
    reading: _Reading,
    of: Callable[[ast.FunctionDef | ast.AsyncFunctionDef, str], "_Filled"],
) -> list[KeyFrom]:
    """A KeyFrom for each object of a junction owner whose fields it assigns at an arm no write writes -- no
    statement's record, nor a flush call's, has the arm's line for its subject -- one per what those fields reach
    next (:func:`_uses`), with the arms it reaches as *writes*: a reader taking the arms whose write names its row by
    a statement's rows would otherwise read these as known not to be.  getRandomSeed_JEDI's
    ``tmpFileSpec.status = "ready"``, set after the spec's ``valuesMap()`` is taken, is returned; datasetManager's
    ``job.jobStatus = "failed"`` is handed to ``TaskBuffer.updateJobs``, which persists it a call away.  An arm is a
    junction's line assigning its subject's attribute on an object of its class, by *attributor*.  Each record's
    *sources* are those of the value the function gives the object's key field, by *of*'s reader (:func:`_object_key`)."""
    written = {
        (key_from.owner, subject, line)
        for key_from in key_froms
        for subject, lines in key_from.writes.items()
        for line in lines
    }
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)
    made: list[KeyFrom] = []
    for module in modules:
        for func, owner_class in functions_with_owner(module.tree):
            owner = f"{module.rel_path}::{def_name(func)}"
            here = by_owner.get(owner)
            if not here:
                continue
            first, last = func.lineno, func.end_lineno or func.lineno
            statements: dict[int, list[ast.stmt]] = {}
            for node in own_nodes(func):
                if isinstance(node, ast.stmt):
                    statements.setdefault(node.lineno, []).append(node)
            used: dict[int, list[tuple[str, int, frozenset[str], dict[str, _Paths]]]] = {}
            found: dict[
                tuple[str, str], tuple[list[int], set[str], dict[str, set[int]], dict[str, _Paths]]
            ] = {}
            for junction in here:
                spec, _dot, attribute = junction.subject.rpartition(".")
                lines = {
                    line
                    for branch in junction.branches
                    for line in (branch.line, *branch.other_lines)
                    if line is not None and first <= line <= last and (owner, junction.subject, line) not in written
                }
                for line in sorted(lines):
                    # A ``+=`` that adds to a value is an arm of its own (the attribute slice's), as an assignment is.
                    assigned = [
                        (statement, target.value)
                        for statement in statements.get(line, ())
                        for target in (
                            [statement.target] if isinstance(statement, ast.AugAssign) else targets_of(statement)
                        )
                        if isinstance(target, ast.Attribute)
                        and target.attr == attribute
                        and attributor.class_of(target.value, func, owner_class) == spec
                    ]
                    if not assigned:
                        continue
                    statement, obj = assigned[0]
                    if id(statement) not in used:
                        used[id(statement)] = _uses(reading, module.rel_path, func, statement)
                    for kind, at, callees, kept_in in used[id(statement)]:
                        ats, handed_to, writes, kept = found.setdefault((ast.unparse(obj), kind), ([], set(), {}, {}))
                        ats.append(at)
                        handed_to |= callees
                        writes.setdefault(junction.subject, set()).add(line)
                        for name, paths in kept_in.items():
                            kept[name] = kept.get(name, _NOTHING) | paths
            for (spelled, kind), (ats, handed_to, writes, kept) in sorted(found.items()):
                record = KeyFrom(
                    owner=owner,
                    file=module.rel_path,
                    statement=min(ats),
                    term="",
                    object=spelled,
                    unread=kind,
                    handed_to=sorted(handed_to),
                    writes={subject: sorted(lines) for subject, lines in sorted(writes.items())},
                )
                record._runs = (func, [statement for at in sorted(set(ats)) for statement in statements.get(at, ())])
                record.attr, record.sources = _object_key(func, spelled, record.writes, of(func, module.rel_path))
                if kind == KEY_KEPT:
                    record._kept = kept
                made.append(record)
    return made


def _object_key(
    func: ast.FunctionDef | ast.AsyncFunctionDef, spelled: str, writes: dict[str, list[int]], reader: "_Filled"
) -> tuple[str, list[KeySource]]:
    """The key field (:data:`ROW_KEYS`) of the object *spelled* -- of the class whose fields *writes* names -- the
    function gives a value, as ``<Class>.<field>``, and that value's sources as a bind's are read
    (:meth:`_Filled.sources`): ``extractCommon``'s ``taskSpec.jediTaskID = jediTaskID`` at 124, its parameter.
    ``("", [])`` where the function gives none."""
    for spec in sorted({subject.rpartition(".")[0] for subject in writes}):
        key = ROW_KEYS.get(spec)
        if key is None:
            continue
        sources: list[KeySource] = []
        for node in own_nodes(func):
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Attribute) and target.attr == key and ast.unparse(target.value) == spelled
                for target in node.targets
            ):
                sources.extend(reader.sources(node.value, node))
        if sources:
            return f"{spec}.{key}", sources
    return "", []


def _uses(
    reading: _Reading, file: str, func: ast.FunctionDef | ast.AsyncFunctionDef, statement: ast.stmt
) -> list[tuple[str, int, frozenset[str], dict[str, _Paths]]]:
    """What the field *statement* assigns reaches next, as the carry reads it from there: each kind of use --
    :data:`KEY_HANDED` (calls of the corpus handed a part of it, or made on what holds it, and the functions they land
    in), :data:`KEY_BOUND` (the database's calls), :data:`KEY_RETURNED`, :data:`KEY_KEPT` (put in what a parameter,
    ``self`` among them, names: the caller holds it after -- adder's ``self.job.ddmErrorCode = ...`` before it
    returns) -- with the first line it is used on (the assignment's, kept), else :data:`KEY_NO_USE` at the
    assignment.  A call no reading places (a log line, a builtin, a hole) is no use.  :data:`KEY_KEPT`'s, last, are
    where the field sits in what each parameter holds (``{parameter: paths}``, :meth:`_PathCarry.kept`)."""
    carry = _PathCarry(reading, file, func, (), start=[statement])
    handed: list[int] = []
    callees: set[str] = set()
    bound: list[int] = []
    for call in _own_calls(func):
        if not carry.handed_any(call):
            continue
        if reading.record.is_database(file, call):
            bound.append(call.lineno)
            continue
        placed = reading.place(carry, call)
        if placed is not None and placed.targets:
            handed.append(call.lineno)
            callees |= {target.owner for target in placed.targets}
    returned = [
        node.lineno
        for node in own_nodes(func)
        if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom))
        and node.value is not None
        and carry.held(node.value, site_of(node))
    ]
    arguments = func.args
    handed_in = {one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}
    kept_in = {name: paths for name, paths in carry.kept().items() if name in handed_in}
    kept = [statement.lineno] if kept_in else []
    found = [
        (kind, min(lines), frozenset(names), kept_in if kind == KEY_KEPT else {})
        for kind, lines, names in (
            (KEY_HANDED, handed, callees),
            (KEY_BOUND, bound, set()),
            (KEY_RETURNED, returned, set()),
            (KEY_KEPT, kept, set()),
        )
        if lines
    ]
    return found or [(KEY_NO_USE, statement.lineno, frozenset(), {})]


def _attach_kept_hops(made: list[KeyFrom], froms: list[KeyFrom], reading: _Reading) -> None:
    """:attr:`KeyFrom.kept_hops` of each :data:`KEY_KEPT` and :data:`KEY_RETURNED` record of *made*: from each call
    into its function, where the object goes in the caller (:func:`_kept_hops`); and of each :data:`KEY_HANDED` one:
    into each function its calls hand the object to (:func:`_handed_hops`) -- the writes persisting it being *froms*'
    records of an object (a flush's call, a statement run with an object's ``valuesMap()``)."""
    writers: dict[int, list[KeyFrom]] = {}
    for key_from in froms:
        if key_from._object is not None and key_from._runs is not None:
            writers.setdefault(id(key_from._runs[0]), []).append(key_from)
    done: dict[tuple, list[KeptHop]] = {}
    into: dict[tuple, tuple] = {}
    for record in made:
        if record._runs is None or record.unread not in (KEY_KEPT, KEY_RETURNED, KEY_HANDED):
            continue
        func = record._runs[0]
        fields = frozenset(("." + subject.rpartition(".")[2],) for subject in record.writes)
        classes = frozenset(subject.rpartition(".")[0] for subject in record.writes)
        up: list[KeptHop] = []
        starts: list[tuple[list[str], str, _PathCarry, list[tuple[ast.Call, Placed]]]] = []
        if record.unread == KEY_KEPT:
            if not record._kept:
                continue
            up = _kept_hops(
                reading, record.file, func, record._kept, _NOTHING, fields, classes, writers, KEPT_DEPTH, done
            )
        else:
            lines = {line for written in record.writes.values() for line in written}
            assignments = [
                node
                for node in own_nodes(func)
                if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and node.lineno in lines
            ]
            carry = _PathCarry(reading, record.file, func, (), start=assignments)
            if record.unread == KEY_RETURNED:
                back = carry.returns()
                if back:
                    up = _kept_hops(reading, record.file, func, {}, back, fields, classes, writers, KEPT_DEPTH, done)
            else:
                starts.append(([], record.file, carry, _handed_on(reading, record.file, func, carry, set())))
        for hop in up:
            if hop._down is not None:
                starts.append((hop.via, *hop._down))
        record.kept_hops = up + _down_hops(reading, starts, fields, classes, writers, into)


def _kept_hops(
    reading: _Reading,
    file: str,
    func: ast.AST,
    kept: dict[str, _Paths],
    returned: _Paths,
    fields: frozenset[tuple[str, ...]],
    classes: frozenset[str],
    writers: dict[int, list[KeyFrom]],
    depth: int,
    done: dict[tuple, list[KeptHop]],
) -> list[KeptHop]:
    """Where what *func* keeps in its parameters (*kept*, ``{parameter: paths}``) or returns (*returned*) of an
    object's assigned *fields* goes in each caller: one :class:`KeptHop` per call into it -- the caller's writes
    whose object holds one of *fields* as its own field (*writers*), the functions its other calls handed a part of
    it land in -- and, where the caller keeps or returns it again, its callers' hops, the call put first in their
    *via*, up to *depth* calls.  Read by the carry from the call (:class:`_PathCarry`'s *kept_values* and
    *call_values*), not by how the caller spells the object."""
    key = (file, getattr(func, "lineno", 0), frozenset(kept.items()), returned, fields, classes, depth)
    if key in done:
        return done[key]
    done[key] = []
    owned = reading.calls.types.method_class(file, func)
    target = Target(file, func, owned[1] if owned else None)
    sites = [
        site
        for site in reading.calls.callers(target)
        if not site.in_module and not (site.file == file and site.func is func)
    ]
    if not sites:
        # An endpoint returning the object hands it to the request's answer: the hop ends there.
        route = reading.replying.get(f"{file}::{def_name(func)}", "") if returned else ""
        done[key] = [KeptHop(replied=route) if route else KeptHop(open=KEPT_NO_CALL)]
        return done[key]
    if depth <= 0:
        done[key] = [KeptHop(open=KEPT_TOO_DEEP)]
        return done[key]
    receiver = receiver_parameter(target)
    hops: list[KeptHop] = []
    for site in sites:
        at = f"{site.file}:{site.call.lineno}"
        owner = f"{site.file}::{def_name(site.func)}"
        try:
            handed: dict[str, Optional[ast.expr]] = dict(reading.calls.handed(site, target))
            placed = reading.calls.callees(site.file, site.func, site.call)
        except Exception:  # noqa: BLE001 -- the record has the call as a hole
            hops.append(KeptHop(via=[at], owner=owner, open=KEPT_NOT_A_NAME))
            continue
        if receiver is not None and not placed.on_class and isinstance(site.call.func, ast.Attribute):
            handed[receiver] = (
                reading.calls.made_on(site.file, site.func, site.call) if placed.forwarded else site.call.func.value
            )
        values: dict[tuple[str, tuple[str, ...]], _Paths] = {}
        for parameter, paths in kept.items():
            where = _access_path(handed.get(parameter))
            if where is not None:
                values[where] = values.get(where, _NOTHING) | paths
        if not values and not returned:
            hops.append(KeptHop(via=[at], owner=owner, open=KEPT_NOT_A_NAME))
            continue
        carry = _PathCarry(
            reading,
            site.file,
            site.func,
            (),
            call_values={id(site.call): returned} if returned else None,
            kept_values={id(site.call): values} if values else None,
        )
        held = sorted(
            {
                base + "".join((*steps, *path[:-1]))
                for (base, steps), paths in values.items()
                for path in paths
                if path and (path[-1],) in fields
            }
        )
        persisted, taken = _persisting(writers, site.func, carry, fields, classes)
        calls = _handed_on(reading, site.file, site.func, carry, taken | {id(site.call)})
        hop = KeptHop(
            way=HOP_KEPT if values else HOP_RETURNED,
            via=[at],
            owner=owner,
            held=held,
            persisted=persisted,
            handed_to=sorted({one.owner for _call, placed_here in calls for one in placed_here.targets}),
        )
        if calls:
            hop._down = (site.file, carry, calls)
        hops.append(hop)
        arguments = getattr(site.func, "args", None)
        parameters = (
            {one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}
            if arguments is not None
            else set()
        )
        again = {name: paths for name, paths in carry.kept().items() if name in parameters}
        # What the call kept in an object the caller made handed one of its own paths, which the object keeps as a
        # field: that path holds it too (:func:`_construction_aliases`).
        for name, paths in _construction_aliases(reading, site.file, site.func, site.call, values).items():
            if name in parameters:
                again[name] = again.get(name, _NOTHING) | paths
                hop.held = sorted(
                    set(hop.held) | {name + "".join(path[:-1]) for path in paths if path and (path[-1],) in fields}
                )
        back = carry.returns()
        if again or back:
            for further in _kept_hops(
                reading, site.file, site.func, again, back, fields, classes, writers, depth - 1, done
            ):
                copied = further.model_copy(update={"via": [at, *further.via]})
                copied._down = further._down
                hops.append(copied)
    done[key] = hops
    return hops


def _construction_aliases(
    reading: _Reading,
    file: str,
    func: ast.AST,
    call: ast.Call,
    values: dict[tuple[str, tuple[str, ...]], _Paths],
) -> dict[str, _Paths]:
    """Where what *call* keeps (*values*, ``{(name, steps): paths}``) sits in an object *func* made by a construction
    handed a path of *func* that the object keeps whole as a field: that path holds the field's part too, as
    ``{name: paths}`` (:meth:`_PathCarry.kept`'s form).  adder_gen's ``execute_plugin`` (pin s) makes its plugin at 256
    with ``self.job``; ``AdderPluginBase.__init__`` keeps it as ``self.job`` (43), and no other method of the class
    binds it; so what ``self.adder_plugin.execute()`` (264) keeps at the plugin's ``.job`` is at the caller's
    ``self.job``, which ``process_job_report`` then hands to ``updateJobs`` (472).

    One object, not a copy: the field is a plain assignment of the parameter (:func:`_init_keeps`), the only
    assignment of that field in the class and its bases (:meth:`Types.mro`).  The construction is the one binding of
    the object's path reaching *call*, and no way from it binds the field's path or the handed one again
    (:func:`pathcond.path_binds`), so both name the object from there on, at *call* and where *func* ends -- a write of
    a field of either binds neither (execute_plugin's ``self.job.ddmErrorCode = ...`` at 272, in the handler of 264's
    ``try``).  Every class the construction may make must keep the same parameter as the same field."""
    statement = _statement_of(call)
    found: dict[str, _Paths] = {}
    for (name, steps), paths in values.items():
        made = name + "".join(steps)
        if any(not step.startswith(".") for step in steps):
            continue
        made_sites = pathcond.path_binds(func, made)
        arguments = getattr(func, "args", None)
        if arguments is None:
            continue
        reached = reaching(statement, [*made_sites, arguments])
        if len(reached) != 1 or not isinstance(reached[0], ast.Assign):
            continue
        construction = reached[0]
        if (
            len(construction.targets) != 1
            or ast.unparse(construction.targets[0]) != made
            or not isinstance(construction.value, ast.Call)
        ):
            continue
        made_call = construction.value
        try:
            placed = reading.calls.callees(file, func, made_call)
        except Exception:  # noqa: BLE001 -- the record has the call as a hole
            continue
        aliases: set[tuple[str, tuple[str, ...], str]] = set()
        for target in placed.targets:
            if getattr(target.func, "name", "") != "__init__":
                aliases = set()
                break
            keeps = _init_keeps(reading, target)
            try:
                handed = reading.calls.handed(CallSite(file, func, made_call), target)
            except Exception:  # noqa: BLE001
                aliases = set()
                break
            here = set()
            for parameter, field in keeps.items():
                where = _access_path(handed.get(parameter))
                if where is not None and _only_kept(reading, target, field):
                    here.add((where[0], where[1], field))
            if not aliases:
                aliases = here
            else:
                aliases &= here
            if not aliases:
                break
        for root, root_steps, field in sorted(aliases):
            if any(
                site is not construction and pathcond.leads_to(construction, site)
                for site in [
                    *pathcond.path_binds(func, f"{made}.{field}"),
                    *pathcond.path_binds(func, root + "".join(root_steps)),
                ]
            ):
                continue
            moved = frozenset(
                (*root_steps, *path[1:]) for path in paths if path[:1] == ("." + field,)
            )
            if moved:
                found[root] = found.get(root, _NOTHING) | moved
    return found


def _init_keeps(reading: _Reading, target: Target, depth: int = 0) -> dict[str, str]:
    """``{parameter: field}``: the parameters the constructor *target* keeps whole in its object, each as a field, by
    a statement every way through it runs -- ``self.<field> = <parameter>`` in its body, the parameter bound nowhere
    else in it, or the same of a base's ``__init__`` it calls with the parameter (``AdderPluginBase.__init__(self,
    job, params)``)."""
    func = target.func
    receiver = receiver_parameter(target)
    if receiver is None or depth > 3:
        return {}
    parameters = set(_parameters(func))
    found: dict[str, str] = {}
    for statement in getattr(func, "body", []):
        if (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Attribute)
            and isinstance(statement.targets[0].value, ast.Name)
            and statement.targets[0].value.id == receiver
            and isinstance(statement.value, ast.Name)
            and statement.value.id in parameters
            and statement.value.id != receiver
            and not [one for one in pathcond.bindings(func, statement.value.id) if not one.nested]
        ):
            found[statement.value.id] = statement.targets[0].attr
        elif (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and statement.value.func.attr == "__init__"
        ):
            base_call = statement.value
            try:
                placed = reading.calls.callees(target.file, func, base_call)
            except Exception:  # noqa: BLE001
                continue
            if len(placed.targets) != 1:
                continue
            (base,) = placed.targets
            try:
                handed = reading.calls.handed(CallSite(target.file, func, base_call), base)
            except Exception:  # noqa: BLE001
                continue
            for parameter, field in _init_keeps(reading, base, depth + 1).items():
                given = handed.get(parameter)
                if (
                    isinstance(given, ast.Name)
                    and given.id in parameters
                    and given.id != receiver
                    and not [one for one in pathcond.bindings(func, given.id) if not one.nested]
                ):
                    found[given.id] = field
    return found


def _only_kept(reading: _Reading, target: Target, field: str) -> bool:
    """Whether *field* of an object *target* makes is assigned once in each class the object can be and its corpus
    bases (:attr:`Target.bound`, else the constructor's own class; :meth:`Types.mro`): by the constructor keeping it,
    no other method binding it again."""
    owned = reading.calls.types.method_class(target.file, target.func)
    classes = list(target.bound) or ([owned] if owned is not None else [])
    return bool(classes) and all(_assigned_once(reading, file, cls, field) for file, cls in classes)


def _assigned_once(reading: _Reading, file: str, made: ast.ClassDef, field: str) -> bool:
    count = 0
    for _file, cls in reading.calls.types.mro(file, made):
        for method in cls.body:
            if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            receiver = _parameters(method)[:1]
            for node in walk(method):
                targets: list[ast.expr] = []
                if isinstance(node, ast.Assign):
                    targets = list(node.targets)
                elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                    targets = [node.target]
                for one in targets:
                    for leaf in walk(one):
                        if (
                            isinstance(leaf, ast.Attribute)
                            and leaf.attr == field
                            and isinstance(leaf.value, ast.Name)
                            and leaf.value.id in receiver
                            and isinstance(leaf.ctx, ast.Store)
                        ):
                            count += 1
    return count == 1


def _persisting(
    writers: dict[int, list[KeyFrom]],
    func: ast.AST,
    carry: _PathCarry,
    fields: frozenset[tuple[str, ...]],
    classes: frozenset[str],
) -> tuple[list[KeptWrite], set[int]]:
    """*func*'s writes persisting the object (:attr:`KeptHop.persisted`): those of *writers* whose object, where its
    call takes it, holds one of *fields* as its own field by *carry*, and is of one of the object's *classes* where
    the write says its object's class -- a dataset given the value of a task's field is no write of the task -- and
    the ids of those calls."""
    persisted: dict[tuple[int, str], KeptWrite] = {}
    taken: set[int] = set()
    for writer in writers.get(id(func), ()):
        spelled, written, takers, _excluded = writer._object  # type: ignore[misc]
        if written and classes and written not in classes:
            continue
        for taker in takers:
            objects = [
                one
                for one in (
                    *(argument for argument in taker.args if not isinstance(argument, ast.Starred)),
                    *(keyword.value for keyword in taker.keywords),
                    *([taker.func.value] if isinstance(taker.func, ast.Attribute) else []),
                )
                if ast.unparse(one) == spelled
            ]
            if any(path[:1] in fields for one in objects for path in carry.held(one, taker)):
                if (writer.statement, writer.object) not in persisted:
                    statement = _statement_of(taker)
                    kept = KeptWrite(
                        statement=writer.statement, object=writer.object, under=pathcond.arm_condition(statement)
                    )
                    kept._taker = (statement, func)
                    persisted[(writer.statement, writer.object)] = kept
                taken.add(id(taker))
    return [persisted[one] for one in sorted(persisted)], taken


def _handed_on(
    reading: _Reading, file: str, func: ast.AST, carry: _PathCarry, skip: set[int]
) -> list[tuple[ast.Call, Placed]]:
    """*func*'s calls of the corpus, not the database's nor those of *skip*, that *carry* says are handed a part of
    what it holds, each with where it lands."""
    found = []
    for call in _own_calls(func):
        if id(call) in skip or not carry.handed_any(call) or reading.record.is_database(file, call):
            continue
        placed = reading.place(carry, call)
        if placed is not None and placed.targets:
            found.append((call, placed))
    return found


def _down_hops(
    reading: _Reading,
    starts: list[tuple[list[str], str, _PathCarry, list[tuple[ast.Call, Placed]]]],
    fields: frozenset[tuple[str, ...]],
    classes: frozenset[str],
    writers: dict[int, list[KeyFrom]],
    into: dict[tuple, tuple],
) -> list[KeptHop]:
    """The :data:`HOP_HANDED` hops of one record's object, down from each of *starts* -- ``(via, file, carry, calls)``:
    the function the object is in, what *carry* says it holds there, the calls handing it on (:func:`_handed_on`)
    reached by the calls *via* --, breadth first: each function a call lands in, given what the call hands it
    (:meth:`_Reading.given`), read once for the record, by the fewest calls; then the calls it hands it on to, up to
    :data:`KEPT_DEPTH` calls down.  Each call handing it is a hop of its own, though another call landing in the same
    function with the same given was read first: ``storeJobs`` starts its ``Setupper`` by ``thr.start()`` at 540 or
    by ``Setupper(...).start()`` at 544, each a hop into ``run``, read once.  A function that neither persists the
    object nor hands it on is no hop (the calling hop's *handed_to* names it).  *into* keeps each function's reading
    for a given across records."""
    hops: list[KeptHop] = []
    seen: set[tuple] = set()
    calls_seen: set[tuple] = set()
    Queued = tuple[list[str], str, _PathCarry, list[tuple[ast.Call, Placed]], int, tuple[CallSite, ...], Optional[Target], str]
    queue: deque[Queued] = deque(
        (via, file, carry, calls, KEPT_DEPTH, (), None, "") for via, file, carry, calls in starts
    )
    while queue:
        via, file, carry, calls, depth, route, entered, closed = queue.popleft()
        for call, placed in calls:
            at = [*via, f"{file}:{call.lineno}"]
            site = CallSite(file, carry.func, call)
            shut = closed or (
                f"{file}:{call.lineno}" if entered is not None and _ruled_out_on(reading, call, entered, route) else ""
            )
            down = (*route, site)
            for target in placed.targets:
                given = reading.given(carry, call, placed, target, False)
                constants = _hop_constants(reading, target, down)
                # Read again where the constants the route hands its tests differ, or where the route is shut: a
                # hop's ruled_out_at and its writes' ruled_out are the route's, not the function's.
                key = (
                    target.file,
                    getattr(target.func, "lineno", 0),
                    frozenset(given.items()),
                    frozenset((name, repr(value)) for name, value in constants.items()),
                    bool(shut),
                )
                if (id(call), key) in calls_seen:
                    continue
                calls_seen.add((id(call), key))
                first = key not in seen
                seen.add(key)
                if not given or depth <= 0:
                    hops.append(
                        KeptHop(
                            way=HOP_HANDED,
                            via=at,
                            owner=target.owner,
                            open=KEPT_TOO_DEEP if given else KEPT_NOT_A_NAME,
                            ruled_out_at=shut,
                        )
                    )
                    continue
                read = into.get((key, fields, classes))
                if read is None:
                    inner = _PathCarry(reading, target.file, target.func, (), seeds=given)
                    persisted, taken = _persisting(writers, target.func, inner, fields, classes)
                    held = sorted(
                        {
                            name + "".join(path[:-1])
                            for name, paths in given.items()
                            for path in paths
                            if path and (path[-1],) in fields
                        }
                    )
                    read = into[(key, fields, classes)] = (
                        inner,
                        persisted,
                        held,
                        _handed_on(reading, target.file, target.func, inner, taken),
                    )
                inner, persisted, held, onward = read
                if persisted or onward:
                    hops.append(
                        KeptHop(
                            way=HOP_HANDED,
                            via=at,
                            owner=target.owner,
                            held=held,
                            persisted=[_ruled_write(one, constants) for one in persisted],
                            handed_to=sorted({one.owner for _call, landed in onward for one in landed.targets}),
                            ruled_out_at=shut,
                        )
                    )
                if onward and first:
                    queue.append((at, target.file, inner, onward, depth - 1, down, target, shut))
    return hops


def _hop_constants(reading: _Reading, target: Target, down: tuple[CallSite, ...]) -> dict[str, object]:
    """The constants the calls *down* (the call into *target* last) hand *target*'s parameters its tests read and it
    never binds again (:func:`_route_constants`, outward through forwarders)."""
    return _route_constants(reading.calls, target, tuple(reversed(down)), set(_function_tested(target.func)))


def _function_tested(func: ast.AST) -> list[str]:
    """The parameters any ``if`` or ``while`` test of *func*'s own reads that *func* never binds again."""
    held = getattr(func, "_kept_tested", None)
    if held is None:
        held = sorted(
            {
                name
                for node in own_nodes(func)
                if isinstance(node, (ast.If, ast.While))
                for name in tested_parameters(node.body[0], func)
            }
        )
        try:
            func._kept_tested = held  # type: ignore[attr-defined]
        except AttributeError:
            pass
    return held


def _route_ruled_out(calls: Calls, route: Route) -> int:
    """The index in *route* (the call into its function first) of its first call its own function never makes on the
    constants the calls after it hand -- an ``if`` holding it, an ``if`` before it that leaves
    (:func:`pathcond.ruled_out_by`), each function's parameters read as a route's are (:func:`_route_constants`):
    TaskBuffer.storeJobs' 455 under ``if not bulk_job_insert:`` on JobGenerator 845's route, which hands ``True``.  The
    route never runs.  -1 where none is."""
    for index, site in enumerate(route.sites[:-1]):
        func = site.func
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        tested = set(_function_tested(func))
        if not tested:
            continue
        owned = calls.types.method_class(site.file, func)
        constants = _route_constants(calls, Target(site.file, func, owned[1] if owned else None), route.sites[index + 1 :], tested)
        if constants and pathcond.ruled_out_by(_statement_of(site.call), func, constants):
            return index
    return -1


def _call_at(site: CallSite) -> str:
    """``file:line`` of the call *site*, as a route's chain spells it."""
    return f"{site.file}:{site.call.lineno}"


def _ruled_out_on(reading: _Reading, call: ast.Call, entered: Target, route: tuple[CallSite, ...]) -> bool:
    """Whether the constants the calls *route* (the call into *entered* last) hand rule *call* out in *entered*."""
    constants = _hop_constants(reading, entered, route)
    return bool(constants) and pathcond.ruled_out_by(_statement_of(call), entered.func, constants)


def _ruled_write(kept: KeptWrite, constants: dict[str, object]) -> KeptWrite:
    """*kept* as a hop reached with *constants* reads it: ruled out where they decide a test against its call."""
    taker = kept._taker
    if not constants or taker is None:
        return kept
    statement, func = taker
    if not pathcond.ruled_out_by(statement, func, constants):
        return kept
    copied = kept.model_copy(update={"ruled_out": True})
    copied._taker = taker
    return copied


#: The order a statement's why is told in where several of its key columns are new.
_NEW_ROW_ORDER = (NEW_ROW_SEQUENCE, NEW_ROW_RETURNING, NEW_ROW_LITERAL, NEW_ROW_COMPUTED)


def _key_values(
    key_from: KeyFrom, sites: dict[str, ReadSiteNode], table_class: Callable[[str], Optional[str]]
) -> list[tuple[str, str, Optional[int]]]:
    """What one key column of an ``INSERT`` is given: ``(new | carried | handed | other | unread, why, line)`` each."""
    insert = cast(_Insert, key_from._insert)
    statement = key_from.statement
    settled = {
        "returning": NEW_ROW_RETURNING,
        "sequence": NEW_ROW_SEQUENCE,
        "literal": NEW_ROW_LITERAL,
        "expression": NEW_ROW_COMPUTED,
    }
    if insert.value in settled:
        return [("new", settled[insert.value], statement)]
    if insert.value in ("absent", "none"):
        return [("unread", NEW_ROW_UNREAD, statement)]
    if insert.value == "upsert":
        return [("upsert", NEW_ROW_UPSERT, statement)]
    found: list[tuple[str, str, Optional[int]]] = []
    for kind, line, _class in insert.binds:
        if kind == "literal":
            found.append(("new", NEW_ROW_LITERAL, line))
        elif kind == "computed":
            found.append(("new", NEW_ROW_COMPUTED, line))
        elif kind == "returned":
            found.append(("new", NEW_ROW_RETURNING, line))
    held = {one_class for kind, _line, one_class in insert.binds if kind == "plain"}
    if not any(kind == "plain" for kind, _line, _class in insert.binds):
        return found or [("unread", NEW_ROW_UNREAD, statement)]
    if key_from.unread or not key_from.sources:
        found.append(("unread", NEW_ROW_UNREAD, statement))
    for source in key_from.sources:
        if source.kind == KEY_ROWS:
            if source.site_line in insert.returning_lines:
                found.append(("new", NEW_ROW_RETURNING, source.site_line))
            else:
                site = sites.get(source.name)
                classes = {table_class(t) or f"table:{t.lower()}" for t in (site.tables if site is not None else ())}
                found.append(("carried" if insert.table_class in classes else "other", NEW_ROW_MOVED, source.site_line))
        elif source.kind == KEY_SEQUENCE:
            found.append(("new", NEW_ROW_SEQUENCE, source.site_line))
        elif source.kind in (KEY_PARAMETER, KEY_SELF_FIELD):
            found.append(("handed" if insert.table_class in held else "other", NEW_ROW_HANDED, source.line))
        elif source.kind == KEY_CONSTANT:
            found.append(("new", NEW_ROW_LITERAL, source.line))
        else:
            found.append(("unread", NEW_ROW_UNREAD, source.line))
    return found


def _new_row(
    key_froms: list[KeyFrom], sites: dict[str, ReadSiteNode], table_class: Callable[[str], Optional[str]]
) -> tuple[Optional[bool], str, Optional[int]]:
    """An ``INSERT``'s mark, over its key columns (:class:`_Insert`): written again where a ``DELETE`` of the same
    table names its whole key; new where a column gets a new value -- a sequence's, one ``RETURNING`` hands back, a
    literal, one computed here (a conversion of one carried value is not); not said where a value is not read or
    is carried from an object of the table's class handed in (who made its key is the caller's); moved where every
    one is carried from a row of the table's class read here; else new, its key carried from something not of the
    table's class -- a scalar handed in, a parent's row.  A table no class maps is a class of its own."""
    first = key_froms[0]
    insert = cast(_Insert, first._insert)
    if insert.value == "none":
        return None, NEW_ROW_NO_KEY, first.statement
    if insert.rewritten is not None:
        return False, NEW_ROW_REWRITTEN, insert.rewritten
    values = [value for key_from in key_froms for value in _key_values(key_from, sites, table_class)]
    new = [value for value in values if value[0] == "new"]
    if new:
        why = min(new, key=lambda value: (_NEW_ROW_ORDER.index(value[1]), value[2] or 0))
        return True, why[1], why[2]
    for kind, reason in (("upsert", NEW_ROW_UPSERT), ("unread", NEW_ROW_UNREAD), ("handed", NEW_ROW_HANDED)):
        found = [value for value in values if value[0] == kind]
        if found:
            return None, reason, found[0][2]
    other = [value for value in values if value[0] == "other"]
    if not other:
        return False, NEW_ROW_MOVED, values[0][2] if values else first.statement
    return True, NEW_ROW_OTHER_CLASS, other[0][2]


def entity_nodes(
    uses: dict[str, EntityUse],
    map_id: str,
    derived_from: str,
    attributor: Optional[SpecAttributor] = None,
) -> list[EntityNode]:
    """Turn what :func:`read_side` saw into nodes, one per kind of row.

    No promotion.  The criteria decide whether asking "why is this attribute
    this value?" is a question worth having, which is a question about a
    column; an entity is not a candidate for it and would be judged by rules
    that read an attribute it does not have.

    **A table this corpus only reads is left out.**  It already has a node, and
    a better-fitting one: ``tables_never_written`` finds it and
    ``extract_read_only_tables`` makes it an unbound boundary -- a dependency on
    something outside, which is what a table nothing here maintains is.
    Recording it here as well would put one fact in two node types, the shape
    that ``log_files`` and ``opened_by`` have already cost this map twice.  The
    two readings agree on the installed corpus: the tables with no writing verb
    are exactly ``tables_never_written``'s thirty-nine.

    What is left is sixty-seven kinds of row where keying on the spec class
    gave thirteen, and the fifty-four that appear are the ones a stalled
    command is about.
    """
    return [
        EntityNode(
            name=table,
            map_id=map_id,
            derived_from=derived_from,
            spec_class=attributor.class_for_table(table) if attributor else None,
            tables=sorted(use.tables),
            read_by=sorted(use.read_by),
            created_by=sorted(use.created_by),
            updated_by=sorted(use.updated_by),
            deleted_by=sorted(use.deleted_by),
        )
        for table, use in sorted(uses.items())
        if use.created_by or use.updated_by or use.deleted_by
    ]


def selection_gates(
    modules: list[SourceModule], attributor: SpecAttributor, never_written: dict[str, str]
) -> dict[str, set[str]]:
    """Return ``{subject: tables bounding the queries that select on it}``.

    Read from the same statements as :func:`read_side` and kept beside it
    because the two are halves of one answer.  That one says a query asks for
    this value; this one says what limits which rows the query can see, and a
    task can be invisible for the second reason while the first is satisfied.
    That is not hypothetical: a task sat in ``finishing`` while the query that
    rescues it ran every cycle, because ``JEDI_AUX_Status_MinTaskID`` had
    stopped being updated and its watermark was above the task's id.

    Only tables *nothing in this map writes* count.  A join to a table the
    corpus maintains is a step in a query; a join to one it only ever reads is
    a dependency on something outside, and only the second can go stale in a
    way the map cannot account for.

    The membership test folds case, because :func:`tables_never_written` keys
    on the folded name: the corpus reads ``jobs_statuslog`` and writes
    ``jobs_StatusLog``, and comparing spellings made twenty subjects -- among
    them ``JobSpec.jobStatus`` -- carry a gate on a table PanDA maintains.
    """
    found: dict[str, set[str]] = {}
    for module in modules:
        for func, _owner in functions_with_owner(module.tree):
            seen: set[str] = set()
            for run in sql.executions(func):
                if run.sql in seen:
                    continue
                seen.add(run.sql)
                # Folded for the lookup and shown as ``never_written`` spells
                # it, so one table does not reach a reader under two names.
                gates = {
                    never_written[t.lower()]
                    for t in sqltext.joins(run.reading)
                    if t.lower() in never_written
                }
                if not gates:
                    continue
                for term in sqltext.terms(run.reading).terms:
                    if term.scope != sqltext.ROW or not term.binds:
                        continue
                    # A table does not bound itself.  The statement's gates are
                    # read once and offered to every term in it, so a subject
                    # sitting on the gating table got its own table back as the
                    # thing limiting which of its rows can be seen --
                    # ``JEDI_AUX_Status_MinTaskID.status`` bounded by
                    # ``JEDI_AUX_Status_MinTaskID``.  Seventeen of the
                    # fifty-eight gated subjects were that, and the verdict
                    # they produce tells a reader to go and find out who
                    # maintains a table they are already looking at.
                    bounds = {gate for gate in gates if gate.lower() != term.table.lower()}
                    if bounds:
                        found.setdefault(_term_subject(attributor, term), set()).update(bounds)
    return found


#: A table reference that is nothing but holes -- ``{}`` or ``{0}``.  What is
#: left when a name the source supplies at run time could not be resolved
#: (:data:`sqltext.UNREAD_TABLE`, which the tables' fold reads too).
_UNREAD_TABLE = sqltext.UNREAD_TABLE


def _rows_touched(statement: str) -> list[tuple[str, str]]:
    """``[("read" | "created" | "updated" | "deleted", table)]`` for *statement*.

    "Who reads a task's jobs" cares about the verb and nothing else, and
    folding the verbs is how an ``UPDATE ... WHERE`` came to be reported as a
    query that selects on a value.
    """
    touched: list[tuple[str, str]] = [
        ("read", table) for table, _columns in sqltext.reads(statement)
    ]
    # The rest of the ``FROM`` list too.  :func:`sqltext.reads` keeps naming the
    # leading table because it answers *where the row came from*; the question
    # here is which kinds of row the statement touches at all, and a join
    # partner's rows are read as surely as the first table's.  Sixty-one
    # (function, entity) readings were missing for the difference, sixteen of
    # them on datasets and sixteen on files -- the two a task waits for.
    touched.extend(("read", table) for table in sqltext.joins(statement))
    # The three writing verbs stay apart.  Making a row, changing one and
    # removing one are three different claims about a kind of row, and pooling
    # them is why nothing downstream could ask where an object enters the
    # system.  ``sqltext.deletes``'s own docstring already said what that costs: a
    # DELETE followed by an INSERT on a command table means a second command
    # silently replaced one that was never picked up, and the map had nowhere
    # to put it.
    touched.extend(("created", table) for table in sqltext.creates(statement))
    touched.extend(("updated", table) for table in sqltext.updates(statement))
    touched.extend(("deleted", table) for table in sqltext.deletes(statement))
    return touched


def _table_verbs(statement: str) -> list[tuple[str, str]]:
    """``(verb, table)`` for each way *statement* touches a table, deduplicated.

    A statement naming one table under both verbs -- ``INSERT INTO a SELECT
    FROM a`` -- yields both, which is what it does.
    """
    return sorted(set(_rows_touched(statement)))
