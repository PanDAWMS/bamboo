"""Code Map node models.

The Code Map is a machine-derived view of a target system's source: where the
code *determines* the value of a subject, under what conditions, and where it
hands off to another system.  It is stored in the same Neo4j database as the
incident graph but under its own labels, because the two have opposite
lifecycles -- the Code Map is regenerated from source at will, the incident
graph is human-validated and irreplaceable.

The node kinds:

``SubjectNode``
    An attribute the code writes -- a declared spec attribute or a table's
    column -- with the census criteria that say its value is worth asking
    "why is it this?" about (``criteria``; none where none fires).
``JunctionNode``
    A place where the code settles a subject's value.  Its branches are the
    possible outcomes, each with the path condition that selects it.  A
    junction does not *judge*; the branch taken follows deterministically from
    the conditions, which is why it is not called a decision point (that term
    is reserved for the constrained points where an LLM or a human chooses).
``FilterStageNode``
    One reason a candidate was dropped on the way to a selection.  Separate
    from a junction because every stage of a chain runs and each removes some
    candidates, where a junction's branches are alternatives and one wins.
``BoundaryNode``
    Where causation crosses into a system this map does not cover.  Modelled
    explicitly rather than left as an absence so that adding the other
    system's map later is a *binding* operation instead of a re-derivation.
``ValueEnumNode``
    One ``NAME = value`` constant, so an observed code can be decoded.

Identity is a semantic signature, never a file position.  Positions move --
between ``panda-server-source`` 0.8.1 and 1.0.2 the pilot boundary moved file
entirely (``jobdispatcher/JobDispatcher.py`` disappeared; the entry is now
``api/v1/pilot_api.py::update_job``) while remaining the same boundary.  The
anchor records where the evidence was found; the signature says what it *is*.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import re
from typing import Any, Optional

from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    TypeAdapter,
    computed_field,
    model_serializer,
    model_validator,
)

from bamboo.models.graph_element import BaseNode, NodeType


class SourceModule(BaseModel):
    """One parsed source file, shared by every recognizer in a build.

    Parsing and hashing happen once per module rather than once per
    recognizer: with several slices reading the same tree, re-reading it per
    slice would multiply the build's cost for nothing.
    """

    model_config = {"arbitrary_types_allowed": True}

    package: str
    rel_path: str  # package-prefixed, e.g. "pandajedi/jediorder/JobGenerator.py"
    tree: Any  # ast.Module
    source: str
    blob_sha: str


class Anchor(BaseModel):
    """Where in the source a Code Map fact was found.

    Provenance for a human following the map back to the code -- deliberately
    *not* an identity.  ``blob_sha`` lets a rebuild tell whether the enclosing
    file changed at all; ``line_span`` is only ever as good as the version the
    map was derived from.
    """

    package: str
    file: str
    line_start: int
    line_end: Optional[int] = Field(
        default=None,
        description=(
            "End of the span, and today nothing in production reads it -- "
            "``reading.region_in`` derives the region from the containing "
            "function instead, and ``diff.py`` leaves the whole anchor out of "
            "its comparison on purpose.  So a wrong one is silent, which is "
            "how seventeen junctions came to carry a span that ends above its "
            "own start.  An analyser reading the span is the natural first use "
            "of it, and that is when a wrong one would be believed."
        ),
    )
    blob_sha: Optional[str] = None

    def as_ref(self) -> str:
        """Return a ``file:line`` reference for display."""
        return f"{self.file}:{self.line_start}"


class SubjectNode(BaseNode):
    """An attribute the reasoning may start from, with the promotion criteria that fire on it -- none where none does.

    ``name`` is qualified as ``"<spec_class>.<attribute>"`` because the same
    attribute name means different things in different classes -- ``FileSpec``
    and ``JediFileSpec`` both declare ``status``.  The same shape recurs for
    error codes (``(namespace, code)``) and for maps (``map_id``), so every
    Code Map identifier is qualified as a rule.
    """

    node_type: NodeType = NodeType.SUBJECT
    map_id: str
    derived_from: str
    spec_class: str = Field(
        ...,
        description=(
            "What qualifies the attribute: a spec class, or a table where no "
            "spec holds that row.  Named for the common case; ``qualifier_kind`` "
            "says which it is."
        ),
    )
    qualifier_kind: str = Field(
        default="spec",
        description=(
            "spec | table.  Recorded so a reader can tell ``JEDI_Events.status`` "
            "from ``JediTaskSpec.status`` -- one names a table, the other a "
            "class, and they are different kinds of claim."
        ),
    )
    attribute: str
    criteria: list[str] = Field(
        default_factory=list,
        description=(
            "Promotion criteria satisfied, e.g. ['1:state-gate-in-where']; empty "
            "where none is -- the subject is kept, and nothing says it decides anything."
        ),
    )
    vocabulary: list[str] = Field(
        default_factory=list,
        description="Declared or observed value set, when the code states one.",
    )
    selected_values: list[str] = Field(
        default_factory=list,
        description=(
            "Values something acts on rows by -- a query's ``WHERE`` or an "
            "update's.  The counterpart of the outcomes the junctions write: "
            "together they make a state machine out of a pile of writes, since "
            "a value nothing acts on is one nothing ever moves away from.  Both "
            "verbs count here, because an ``UPDATE ... WHERE status=:old`` "
            "moves a task out of that status as squarely as a query does."
        ),
    )
    selected_by: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "``{value: the functions whose *query* selects rows on it}``.  Kept "
            "per value rather than per subject because the two answer different "
            "questions: ``JediTaskSpec.status`` is selected on thirty-one values "
            "by dozens of functions, and pooling them says only that the subject "
            "is read.  Per value it says who to ask -- ``finishing`` is selected "
            "by exactly one query in the whole corpus.  Queries only; see "
            "``updated_by`` for the other verb and why the two are apart."
        ),
    )
    updated_by: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "``{value: the functions whose UPDATE or DELETE acts on rows "
            "already holding it}``.  A different claim from ``selected_by``, "
            "and folding them said an update was a query for a fifth of the "
            "corpus.  The distinction is what the reading is for: asked why a "
            "row was not picked up, a query is somewhere that could have "
            "missed it, while an update is the picking up itself -- so the "
            "first names a place to look and the second names what already "
            "happened."
        ),
    )
    selection_gates: list[str] = Field(
        default_factory=list,
        description=(
            "Tables that bound which rows the queries selecting this subject "
            "can see at all, and that nothing in this map writes.  A different "
            "reason for a row not to be picked up than any value in "
            "``selected_values``: ``JEDI_AUX_Status_MinTaskID`` is joined by "
            "thirty-one functions on ``jediTaskID >= min_jediTaskID``, so when "
            "it goes stale a task is invisible to all of them whatever its "
            "status is.  Named here because a status the map says is selected "
            "is only half an answer without what bounds the selecting."
        ),
    )
    truncated_to: Optional[int] = Field(
        default=None,
        description=(
            "How many characters the spec cuts this field to before it is "
            "stored, where the class declares it in ``_limitLength`` and "
            "cuts by it.  ``JobSpec`` keeps 500 of a ``ddmErrorDiag``, and "
            "``JediTaskSpec`` 510 of an ``errorDialog`` the moment it is set. "
            "A value read back at exactly that length may have lost its "
            "tail, so an arm is ruled out by its frame's head alone -- see "
            ":func:`branch_excludes`."
        ),
    )

    @staticmethod
    def make_name(spec_class: str, attribute: str) -> str:
        return f"{spec_class}.{attribute}"


class EntityNode(BaseNode):
    """A kind of row, and which functions read it and which write it.

    The map's vocabulary was pairs -- ``(spec class, attribute)`` -- and a pair
    can only say something about a *column*.  ``getPandaIDsWithTask_JEDI``
    selects a task's jobs on nothing but the join key, so it named no promoted
    subject and the map read that as observing nothing.  It observes jobs.  The
    fact had nowhere to go: ``class_for_table`` was already computed beside the
    predicate loop and thrown away when no predicate landed on a promoted
    attribute.

    **Not folded into** :class:`SubjectNode`.  That model is load-bearing for
    promotion and for three gates -- ``declared-status-is-written``, the
    written-but-never-selected report and ``structural-attribution-agrees`` --
    all of which read ``attribute``.  Rows with no attribute would flow into
    every one of them, which is the "one field answering two questions" shape
    this map has already paid for twice (``log_files`` and ``opened_by``).

    **Stored, not merely reported.**  ``DiagnosticTemplate`` and
    ``EnumerationWrite`` are indexes kept on the fragment with no label, and
    nothing in an investigation can reach them -- the database holds none of
    their rows.  An entity is read by ``derive-strategy``, so it is a node.

    **All four verbs stay apart.**  Selecting a task's jobs and updating them
    are different claims, and pooling them is exactly the conflation that let a
    function's ``UPDATE ... WHERE`` be reported as a query that selects on a
    value.  The same is true one level down: an ``INSERT`` is an object
    entering the system, an ``UPDATE`` is one already here moving, and a
    ``DELETE`` is one leaving.  Reported as one "written" they could not be
    asked apart, so the map had no way to answer where a kind of row comes into
    existence -- while telling a reader to go and ask whether a command
    arrived, which is exactly a row appearing in a table.

    **Keyed by the table, not by the spec class.**  Most of this corpus's
    tables have no spec: forty-one of the forty-eight it inserts into, and they
    are the ones where arrival means something -- ``HARVESTER_COMMANDS``,
    ``PRODSYS_COMM``, ``SQL_QUEUE``, ``async_requests``, ``Job_Output_Report``,
    ``users``, ``SiteData``, ``T_TASK``, ``jobs_StatusLog``.  Keying on the
    class answered for seven.

    The class would be the wrong key even where there is one.  ``SubjectNode``
    keys on it because ``jobsActive4``, ``jobsDefined4`` and ``jobsArchived4``
    are one ``JobSpec.jobStatus``, and splitting that would make three subjects
    out of one fact.  A row's *creation* is the opposite: which of those tables
    it was created in is the fact, and folding them loses it.  So the class
    rides along as an attribute instead of being the signature.

    The name is the table folded to lower case, because SQL identifiers are
    case-insensitive and this corpus spells one table several ways.
    """

    node_type: NodeType = NodeType.ENTITY
    map_id: str
    derived_from: str
    spec_class: Optional[str] = Field(
        default=None,
        description=(
            "The spec class this table holds, where one was learned.  An "
            "attribute rather than the key -- see the class docstring -- and "
            "``None`` for the majority of tables, which declare none."
        ),
    )
    tables: list[str] = Field(
        default_factory=list,
        description=(
            "The spellings the corpus uses for this table.  More than one is "
            "ordinary: ``reassignShare`` loops over ``jobsactive4`` where "
            "everything else writes ``jobsActive4``."
        ),
    )
    read_by: list[str] = Field(
        default_factory=list,
        description="``module::method`` of every function whose SELECT names this table.",
    )
    created_by: list[str] = Field(
        default_factory=list,
        description=(
            "The same for INSERT: where a row of this kind comes into "
            "existence.  The question a value's branch table cannot answer, "
            "and the one a stalled command needs -- a command arriving is a "
            "row appearing here."
        ),
    )
    updated_by: list[str] = Field(
        default_factory=list,
        description="The same for UPDATE: where a row already here is moved.",
    )
    deleted_by: list[str] = Field(
        default_factory=list,
        description=(
            "The same for DELETE.  Worth its own list because of what it means "
            "on a command table: a DELETE followed by an INSERT is a second "
            "command silently replacing one that was never picked up."
        ),
    )


#: What a line is about.  A junction leaves two kinds and they are not
#: interchangeable: one carries the value, so a probe can be built from it by
#: substituting the value observed; the other carries the row count the write
#: returned, which is the only trace a compare-and-set leaves when it loses.
#: Reading the second as the first would build a pattern for a value that
#: never appears in it.
REPORTS_DECISION = "decision"
REPORTS_ROWS_CHANGED = "rows_changed"


class Emit(BaseModel):
    """A log line the code leaves when it settles a value, and where it lands.

    The file belongs to the emit rather than to the node, because one junction
    leaves two kinds of line in two different places.  ``updateTask_JEDI``
    writes ``updated N rows`` through the proxy's own inherited logger, while
    the ``set task_status=`` line about that same junction is written by the
    knight that called it.  ``JunctionNode.owns_logger`` answers that with one
    bit for the whole node, which was right for the question it was added for
    and is the wrong shape for this one.

    ``log_files`` empty means the module writes through a wrapper its caller
    supplied and the map cannot say where that goes.  Left empty rather than
    filled in: a probe against a guessed file comes back silent, and silence is
    what the eliminator reads.
    """

    template: str = Field(
        ...,
        description=(
            "The line as the source frames it, with run-time parts left as "
            "``{}`` -- the literal frame is what a production log is matched on."
        ),
    )
    log_level: Optional[str] = Field(
        default=None,
        description=(
            "Level it is written at, or None where one hop could not settle it. "
            "A DEBUG line the map offers as an observable does not exist if the "
            "deployment runs at INFO, which only production can say."
        ),
    )
    log_files: list[str] = Field(
        default_factory=list, description="Files this particular line lands in."
    )
    reports: str = Field(
        default=REPORTS_DECISION,
        description=(
            f"{REPORTS_DECISION} | {REPORTS_ROWS_CHANGED} -- whether the line "
            "carries the value the code settled, or the number of rows the "
            "write actually changed.  Both are evidence and they answer "
            "different questions: the first says the code decided, the second "
            "says the row took it."
        ),
    )


#: ``passthrough(JediTaskSpec.oldStatus)`` -> ``JediTaskSpec.oldStatus``.  Kept
#: beside the field whose spelling it reads, so the grammar of an outcome has
#: one definition: the readers of it are in two modules and a second copy of the
#: pattern is a second thing free to drift from what the extractor writes.
PASSTHROUGH_OUTCOME = re.compile(r"^passthrough\((?P<field>[^)]+)\)$")


class ConditionalGuard(BaseModel):
    """A row precondition some writes of a branch's value carry, and when they do.

    ``updateJobStatus`` adds ``AND NOT jobStatus=:ngStatus`` only when the new
    status is ``transferring``: a ``holding`` job may not move there, and may
    move anywhere else.  ``row_precondition`` holds what every write of the
    value requires, so it cannot say this, and saying it there would claim the
    guard for every other status the same branch writes.
    """

    term: str
    when: list[str] = Field(
        ...,
        description=(
            "The tests, beside the branch's own path condition, under which a "
            "write carries the term: where its text, the value its column is "
            "set to (the term guards only a column the statement writes), and "
            "the execute were written.  Each test is necessary, as a path "
            "condition is; together they are taken as enough, which a "
            "``return`` between them would break.  Two guards with one term "
            "are alternatives."
        ),
    )


class PreconditionBind(BaseModel):
    """A bind a row precondition keeps, and the parameter of the writing function filling it.

    ``throttleTask_JEDI``'s write at 2969 needs ``status=:currentStatus``: no value settles there, since one caller
    hands its parameter a constant and another a row's value.  The term says a column is tested; this says the test
    takes what the function was handed as ``current_status``, so a reader takes that parameter's ways
    (:class:`ParameterFrom`) on the route of the call it holds -- ``'running'`` from JediTaskBuffer 751.
    """

    term: str = Field(..., description="The precondition as the branch keeps it, the bind in it.")
    bind: str = Field(..., description="The bind key, ``:currentStatus``.")
    owner: str = Field(..., description="The writing function, ``file::Class.function``.")
    parameter: str = Field(
        ...,
        description=(
            "The parameter of *owner* every value the statement's run binds the key with is, the parameter never "
            "bound again on the way to the statement."
        ),
    )


#: :attr:`MustName.row` for a hole holding a column of the row the arm writes.
MUST_ROW_WRITTEN = "written"
#: :attr:`MustName.part`: a hole of the message, of the logger's mark, an entry of a printed bind map, or a list
#: the message prints whose elements fill an ``IN`` list.
MUST_PART_MESSAGE = "message"
MUST_PART_MARK = "mark"
MUST_PART_BIND = "bind"
MUST_PART_ELEMENT = "element"
#: :attr:`MustName.value`: the hole holds the value the arm writes to its column, not the column as it was.
MUST_VALUE_WRITTEN = "written"


class MustName(BaseModel):
    """A hole of a must print that holds a column of the row the arm writes.

    ``tmp_log.debug(f"PandaID={job.PandaID} ...")`` on every path to
    ``job.jobStatus = "failed"``: the line that says ``PandaID=123`` names the
    row the arm wrote, so finding it among a run's lines says that run is the
    one that wrote it.  The hole has to be read off the object the arm writes
    to, and the same spelling is not the same object: ``job`` rebound between
    the print and the arm -- a loop's next item, ``job = self.job`` on one
    path -- prints one job and writes another.  So a name is said only where,
    on every path into the arm, the print ran after the object and the
    attribute were last bound, and no call between was made on it or handed
    it.  The value is the column as it was when printed: for the column the
    arm writes, the value before the write.  A hole that spells the written
    object's attribute and is not known to hold it is kept, with why, so that
    its absence from the names is not read as a print that names nothing.
    """

    line: int = Field(description="The print's line: a statement of the owner's :class:`FunctionPrintsNode`.")
    expression: str = Field(description="What fills the hole, as :attr:`SkeletonHole.expression` spells it.")
    column: str = Field(description="The column it holds, as the entity's class spells it: ``JobSpec.PandaID``.")
    row: str = Field(
        default="",
        description=(
            f"{MUST_ROW_WRITTEN!r}: the row the arm writes.  Empty when the "
            "hole is not known to hold it, with ``why``; empty for a name of the value written (*value*), which "
            "names no row."
        ),
    )
    why: str = Field(
        default="",
        description=(
            "Why the hole is not known to hold the written row's column -- or, for a name of the value written "
            "(*value*), that value; empty where it is known to."
        ),
    )
    part: str = Field(
        default=MUST_PART_MESSAGE,
        description=(
            f"Where the print holds the value: {MUST_PART_MESSAGE!r}, a hole of the message (read with "
            f":attr:`PrintRow.capture`); {MUST_PART_MARK!r}, a hole of the logger's mark, taken where the logger is "
            f"made (:attr:`PrintRow.prefix_capture`) -- ``create_tagged_logger(comment, f\"PandaID={{tmp_id}}\")``; "
            f"{MUST_PART_BIND!r}, the entry *bind* of a printed map: the bind map the statement runs with, or "
            f"another map the print's record reads (:attr:`SkeletonHole.entries`); {MUST_PART_ELEMENT!r}, a hole of "
            "the message printing a list whose elements fill the statement's ``IN`` list -- the written row's column "
            "is one of them, among others it may not write: ``Start reassigning {jedi_task_ids}`` before "
            "``UPDATE ... WHERE jeditaskid IN (...)``."
        ),
    )
    bind: str = Field(
        default="",
        description=(
            f"The printed map's key, ``:jediTaskID`` of a bind map, where *part* is {MUST_PART_BIND!r}."
        ),
    )
    value: str = Field(
        default="",
        description=(
            f"{MUST_VALUE_WRITTEN!r}: the hole holds the value the arm writes to *column*, the branch's run-time "
            "outcome, as the arm's statement reads it -- reassignShare prints ``to gshare={gshare}`` at 441 before "
            "``var_map = {\":gshare\": gshare}`` sets ``jedi_tasks.gshare``: the line says which share the run "
            "wrote.  Empty: the column as the print read it, for the column the arm writes the value before the "
            "write."
        ),
    )


class MadeBefore(BaseModel):
    """The object an arm writes, made in the arm's function by a spec's constructor that is the only binding of it
    reaching the arm (:attr:`Branch.made_before`), with the value the written field holds as the constructor left it.

    ``TaskCommando.runImpl`` makes ``tmpTaskSpec = JediTaskSpec()`` at 154, and its arm at 197 sets ``status``: made,
    ``status`` is ``None`` (:func:`bamboo.codemap.panda.recognizers.progress.spec_initial_values`).  A reader of
    ``set task_status=None`` at 200 knows the arm did not set it on that way.  The value in memory, not the row's:
    ``JobSpec()`` leaves a field of ``_zeroAttrs`` ``None`` where its ``valuesMap`` gives the row ``0``.  *value* is
    the construction's; whether the field still holds it at the arm is *held* -- ``peekJobLog`` makes ``job =
    JobSpec()`` at 1599 and fills it from its row with ``job.pack(rows[0])`` at 1600, before its arm at 1618.
    """

    line: int = Field(description="The construction's line: ``tmpTaskSpec = JediTaskSpec()``.")
    cls: str = Field(description="The class constructed: ``JediTaskSpec``.")
    value: str = Field(description="The written field's value as the constructor left it, a literal's ``repr``: ``None``.")
    held: bool = Field(
        default=False,
        description=(
            "Whether the field holds *value* up to the arm but for the junction's own arms: on no way from the "
            "construction to the arm, in one turn of each loop holding both, does anything else that may change it "
            "run -- a binding of the name, a store to the field, a call made on the object or handed it that may store "
            "the field (``mustprints._changes_of``, as the prints after an arm are read).  ``peekJobLog``'s "
            "``job.pack(rows[0])`` at 1600 is such a call, between 1599 and 1618."
        ),
    )
    arms_between: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the junction's own arms writing the field on the same object that can run between the "
            "construction and the arm: on a way through one, the value before the arm is that arm's "
            "(``TaskCommando.runImpl``'s 181 before 197)."
        ),
    )


class TakenBack(BaseModel):
    """The resets that take an arm's change back out of what its object will write as changed
    (:attr:`Branch.taken_back`), and the places a way from the arm reaches with the change still in.

    ``_check_task_with_unprocessed_inputs`` sets ``original_task_spec.userName`` at 2272 and, in the ``else`` of
    2273, takes it back with ``original_task_spec.resetChangedAttr("userName")`` at 2286: a write of the changed
    attributes (``updateTask_JEDI``'s ``valuesMap(onlyChanged=True)``) after it does not take ``userName``.  The way
    with an empty DN returns at 2290 without it.  A reset changes what is written as changed only: the field keeps the
    arm's value, and a write of the whole row takes it.  A reset after the object is written is listed as well --
    ``insertNewJob``'s ``job.resetChangedList()`` at 3217 after the INSERT's ``job.valuesMap()`` at 3199 or 3202 --
    and *open* names the write a way passes before it.
    """

    resets: list[int] = Field(
        description=(
            "The lines of the calls a way from the arm reaches, in one run, that take the change back on the same "
            "object: ``resetChangedAttr`` of the field, ``resetChangedList()`` (:func:`bamboo.codemap.panda.order."
            "reset_columns`).  Sorted."
        )
    )
    open: list[int] = Field(
        description=(
            "The lines a way from the arm reaches without passing one of *resets*, where the object may be written "
            "or leave the function with the change in: each ``return``, ``-1`` (``EXIT_LINE``) for falling off the "
            "end, and each call made on the object or handed it.  Empty: every way from the arm takes the change back "
            "first.  "
            "Sorted."
        )
    )
    open_prints: list[int] = Field(
        default_factory=list,
        description=(
            "Where *open* is not empty: the owner's prints every way from the arm to a line of *open* passes -- the "
            "way that misses the resets prints them first.  ``_check_task_with_unprocessed_inputs``' ``has an empty "
            "DN`` error at 2277: a run whose records hold none of them after the arm took the change back.  The ways "
            "are the flow's, with no values read: a way through ``to_skip = True`` may go on past ``if to_skip:``.  "
            "Sorted."
        ),
    )


class AfterPrint(BaseModel):
    """A print the owner can run after an arm's write in the same call (:attr:`Branch.after_prints`), with the holes
    holding the written row's columns.

    ``TaskCommando.runImpl`` prints ``set task_status={tmpTaskSpec.status}`` at 200 after its arm at 197, on every
    way: the line states the value the arm wrote.  ``reactivatePendingTasks_JEDI`` prints ``jediTaskID={}
    action=reactivate`` at 4735 after the run its ``sqlTU`` arm fills, under ``if tmpRow > 0:``: the line names the
    row the run changed.  A print reached after the arm only on a way through the next turn of a loop holding both
    is not one (it follows the next item's arm), nor one the arm's own way rules out -- a test after it that a
    literal the way binds decides against the print (:func:`bamboo.codemap.panda.flow.ruled_out_after`).
    """

    line: int = Field(description="The print's line: a statement of the owner's :class:`FunctionPrintsNode`.")
    names: list[MustName] = Field(
        default_factory=list,
        description=(
            "Its holes holding a column of the written row, as :attr:`Branch.must_names` reads a must print's, but "
            "from the write to the print: the object's columns -- the written one with the value written -- and "
            "the row's key, in the message or the logger's mark (taken where the logger is made).  A hole is said "
            "to hold the written row (:attr:`MustName.row`) only where nothing between the write and the print "
            "binds it again, stores to it or hands it to a call that may change it; else with why."
        ),
    )
    rebound: bool = Field(
        default=False,
        description=(
            "Whether the arm's object -- for an SQL arm, a name holding its row's key -- can be bound again between "
            "the write and the print: then a hole spelling it may print another row."
        ),
    )
    every_way: bool = Field(
        default=False,
        description=(
            "Whether every way on from the write passes the print before the turn of the innermost loop around the "
            "arm ends (before the call ends where none holds it), read for a run that entered no handler "
            "(:func:`bamboo.codemap.panda.flow.passes_after`): a run with no handler's mark that wrote and lacks "
            "the line did not go on past the write as the map reads it.  A print past the loop is never so."
        ),
    )
    rows: str = Field(
        default="",
        description=(
            "For one of the branch's count prints (:attr:`Branch.count_prints`), what its printing says of the rows "
            "the run changed, as :attr:`CountPrint.rows`; empty for any other print.  Taken from the branch's count "
            "print at the same line, whose :attr:`CountPrint.run` says which run counted: on a branch written at "
            "several statements the print follows every write and may count only one statement's run -- "
            "``retryTask_JEDI``'s ``proc_status`` arm writes at 5180 and 5198, and its 5231 says ``none`` of the "
            "5198 statement's run at 5201."
        ),
    )


#: :attr:`HistoryPair.row` where the history row is the arm's row: the writer
#: is handed an attribute of the object the arm writes, bound alike at both; for
#: an SQL arm, the very name its statement keys the row by, bound again on no way
#: between the statement and the call.  On a way through a collection the
#: caller puts the object in, the row the call writes on that way; the call runs
#: with other rows on others, and *taken* is read along the way.
HISTORY_ROW_SAME = "same"
#: :attr:`HistoryPair.row` where the history row can be the arm's row: the
#: arm's object, or its key, followed into the call reaches the writer's key.
HISTORY_ROW_CAN = "can"
#: :attr:`HistoryPair.order`: where the history call runs from the point.
HISTORY_AFTER = "after"
HISTORY_BEFORE = "before"
HISTORY_EITHER = "either"
#: A value of :attr:`HistoryPair.carries`: the writer records the object's own
#: value of the history's subject as it stands after the arm -- for an arm of
#: the subject, the arm's value, unless a write of it named beside replaces it.
HISTORY_CARRIES_OWN = "own"
#: ... as it stood before the arm: the writer reads it before the arm runs.
HISTORY_CARRIES_PRIOR = "prior"


class HistoryRekey(BaseModel):
    """Where a pair's object is given its key again between the point and the call (:attr:`HistoryPair.rekeyed`)."""

    at: str = Field(description="``owner:line`` of the assignment: the caller, or a function on the pair's way.")
    path: str = Field(description="The key assigned, in that function's names: ``job@3917.PandaID``.")
    value: str = Field(
        default="",
        description="What it is given, where that is a literal -- ``None`` --; empty where the value is not read.",
    )
    kept_in: list[str] = Field(
        default_factory=list,
        description=(
            "The object's attributes given the old key before the new one, in that function: ``parentID`` from "
            "``job.parentID = job.PandaID`` on a way to the assignment, the object not bound again and the attribute "
            "not given another value between.  The row written whole holds the old key there."
        ),
    )
    printed_at: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of that function's prints that print the new key: on a way from the assignment, the object "
            "not bound again between, a hole spelling the key's path.  The line prints in its statement's runs, "
            "whose mark was made with the old key where the run started before.  With ``kept_in``, empty where "
            "nothing names the old key and the new together."
        ),
    )


class HistoryRowTie(BaseModel):
    """A row tie a pair's row reading used (:attr:`HistoryPair.row_ties`): an object packed from the rows of a select
    whose ``WHERE`` sets its key's column equal to a bind holding the arm's key, so the object's key holds the arm's
    key (:meth:`bamboo.codemap.panda.objects._Values.row_keys`).  resetDefinedJob's ``job.pack(res)`` at 428 (pin s),
    ``res`` fetched from 421's ``SELECT ... WHERE PandaID=:PandaID`` with ``:PandaID`` set to ``pandaID``."""

    pack: str = Field(description="``file:line`` of the pack (``job.pack(res)``).")
    field: str = Field(description="The object's key the pack sets, as the function spells it: ``job.PandaID``.")
    name: str = Field(description="The name the select's bind holds, the arm's key: ``pandaID``.")
    selects: list[str] = Field(
        default_factory=list, description="``file:line`` of each select run whose rows the pack reads."
    )


class HistoryPair(BaseModel):
    """A call that writes a history row in the same pass of a function as an arm.

    The question is bamboo-68's (h2-value-time-design.md §3): a value the map
    sees set has no time of its own, and PanDA keeps a job's and a task's
    past statuses in tables of their own -- ``jobs_StatusLog``,
    ``TASKS_STATUSLOG``, one row per change, stamped when it was written.  A
    history row written in the same pass as the arm gives the arm a time,
    and the run that pass is in -- a logger bound with a key -- says which
    lines of the log are that pass's.

    ``level`` 0 is the arm's own function and ``point`` the arm's line; level
    n+1 is a caller of a level-n function and ``point`` the line of its call
    on the way to the arm.  The call at ``call`` is in one pass with the
    point: one runs after the other with no run started between them and no
    turn of a loop holding both, read by
    :func:`~bamboo.codemap.reaching.reaching`; a call after the point under an ``if`` those
    literals decide against it (as for *taken*) is in none, and pairs with nothing: updateJobs'
    ``job.jobStatus = "finished"`` never reaches ``updateJob`` at 667.  The walk up stops on
    each way at the first level with a pair, and does not take a way the
    values its calls hand rule out (``setErrDiag(diag)`` leaves ``append``
    False, so its append arm pairs only with callers handing it True); the
    caller's own parameters are read as any value.

    **Reachable, not taken.**  A call made on some paths only --
    ``updateTask_JEDI`` records a task's status only when it changed -- pairs
    as if made on every path, and a function running one of several actions
    per pass pairs each action's arms with the others' history calls.
    ``taken`` and ``writes_taken`` say where the pair is taken: the call runs
    on every way of the pass, and writes on every way through it.
    ``writes`` names every history write the call can lead to, not the one it
    made.  Whether the row is the arm's own (``row``) is read in place where
    both are in one function and the arm writes an attribute; otherwise the
    arm's object -- or its key, for an SQL arm -- is followed from the caller
    into the call (:func:`bamboo.codemap.objects.follow`), and ``can`` says it
    reaches the writer's key: on some way, an element of a list among the
    others, the bindings read without order and without what the calls on the
    way down hand -- a row the pass can write, not one it wrote.  Where the
    object is given a new key between the point and the call (``retryJob``'s
    new ``PandaID``), the row is the new key's while the run's mark holds the
    old one: ``rekeyed`` says where.

    **Through a collection.**  Where the caller puts the object in a list and
    the call is handed the list, or one element of it a loop's turn holds
    (setupper.update_jobs' 174, ``update_jobs.append(job)`` at 175, ``for job
    in update_jobs:`` at 204, ``updateJobs([job], True)`` at 207), the row is
    ``same`` where every step holds the object -- the list bound again and cut
    on no way between, each loop leaving no turn early --, the row the call
    writes on that way; ``taken`` is read along the way's positions (the
    point, each fill, alias and turn), an ``if`` the ways part at kept as a
    test, and the arm's calls whose ways together make up every way say so in
    ``taken_with`` (207 and 210 under 205's ``if``, 221 through 213's fill in
    its ``else``).
    """

    level: int = Field(description="0 for the arm's own function; n+1 for a caller of a level-n one.")
    caller: str = Field(description="The function the point and the call are in: a :attr:`ReachNode.owner`.")
    point: int = Field(description="The arm's line at level 0; else the line of the call on the way to the arm.")
    call: int = Field(description="The line of the call that leads to a history row.")
    callee: str = Field(description="The called expression, as source, cut at 80 characters.")
    order: str = Field(
        description=(
            f"{HISTORY_AFTER!r}, {HISTORY_BEFORE!r} or {HISTORY_EITHER!r}: "
            "whether the call runs after the point, before it, or either, in the pass."
        )
    )
    history: list[str] = Field(
        default_factory=list,
        description="The subjects whose history the call can write: ``JobSpec.jobStatus``, ``JediTaskSpec.status``.",
    )
    writes: list[str] = Field(
        default_factory=list,
        description=(
            "``owner:line`` of each history write the call can lead to: a "
            ":class:`HistoryCall` on that owner's :class:`ReachNode`, which "
            "holds the values its row can record.  The call itself where it "
            "is the writer's."
        ),
    )
    row: str = Field(
        default="",
        description=(
            f"{HISTORY_ROW_SAME!r} read in place -- an SQL arm's where the call is handed "
            "the name its statement keys the row by, ``record_task_status_change(jediTaskID)`` "
            f"after ``varMap[\":jediTaskID\"] = jediTaskID`` -- or where the {HISTORY_ROW_CAN!r} "
            "way below is one the object must take (``same_why`` empty): "
            "``JobGeneratorThread.runImpl`` sets ``taskSpec.status`` and hands ``taskSpec`` to "
            f"``updateTask_JEDI``, which records ``taskSpec.jediTaskID``; {HISTORY_ROW_CAN!r} where the "
            "arm's object followed into the call reaches the writer's key by a "
            "way that runs in one pass (``object``, ``row_via``) -- each "
            "interval of it, between two events of the walk, held by a run "
            "with the path the object is held by not bound again; where the "
            "object reaches the key by no such way, empty with ``row_why`` "
            "naming an interval; ``another: <expression>`` where the "
            "writer is handed its key as another expression the object is not "
            "followed to -- ``other.PandaID``, or a job's ``job.jediTaskID`` "
            "for the task's history -- whose row is not read.  Empty with "
            "``row_why``."
        ),
    )
    row_why: str = Field(default="", description="Why ``row`` is empty.")
    same_why: str = Field(
        default="",
        description=(
            f"With {HISTORY_ROW_CAN!r}, why the way is not one the object must take, so the row is not "
            f"{HISTORY_ROW_SAME!r}: the first of these that fails -- a write of ``writes`` is reached (one it does not "
            "reach is another object's record: archiveJob's of its downstream jobs at 1392 beside the job's own at "
            "1850; the row is read on the reached ones, *carries*' keys); each "
            "call up from the arm hands the object whole, as the receiver or a parameter the function below binds "
            "again on no way before its statement on the way, or the one element of a list or tuple display the "
            "callee's loop over the parameter binds (``updateJobs([job], False)``), the parameter changed in place "
            "nowhere in it; the caller binds the path the way starts by again on "
            "no way between the point and the call; each step down hands the parameter itself, bound again on no way "
            "before the next step, an alias only where it has one binding; the writer is keyed by the parameter's "
            "key attribute or the key itself.  ``alias tmpTaskSpec bound otherwise`` (TaskRefiner: ``tmpTaskSpec = "
            "JediTaskSpec()`` on one side of an ``if``), ``another write <owner:line>`` where it reaches none."
        ),
    )
    object: str = Field(
        default="",
        description=(
            "The path of the caller holding the arm's object -- ``self.job`` "
            "in the adder's ``process_job_report`` -- or, for an SQL arm, the "
            "row's key: what a reader asks of the pass's run (may_change's "
            "path).  Set with ``same`` and ``can``."
        ),
    )
    row_via: list[str] = Field(
        default_factory=list,
        description=(
            "With ``can``, one way that runs in one pass, by which the object "
            "goes from the caller's "
            "``object`` to the writer's key, a step each: ``owner:line how "
            "path`` for a binding of a function it passes (``element job`` "
            "for ``for job in jobs``, ``fill updatedJobList[]`` for an "
            "append, ``... back`` from a name to what is bound to it), "
            "``caller:line -> callee path`` for a call it is handed into, "
            "``owner:line <- callee path`` for a call that hands it back "
            "(kept on the callee's ``self``, or returned), and last "
            "``owner:line key`` -- the history write and the path it is "
            "handed as its key."
        ),
    )
    row_ties: list[HistoryRowTie] = Field(
        default_factory=list,
        description=(
            f"With {HISTORY_ROW_SAME!r} read through an object packed from a select's rows (an alias the object "
            "has more bindings than: ``job = None`` before ``job = JobSpec()``): each such tie the reading used, "
            "neither the object nor the name its key holds bound again on any way from the pack to the call.  "
            "Empty for any other pair."
        ),
    )
    rekeyed: list[HistoryRekey] = Field(
        default_factory=list,
        description=(
            "With ``same`` and ``can``, each assignment of the object's key "
            "that runs between the point and the call, either way round, with "
            "the path the object is held by not bound again on the way: in "
            "the caller, in each function on ``row_via``, or in a call made "
            "between that is handed the object.  Only an assignment on a path "
            "the record follows the object by is seen, as with ``can`` itself."
            "  The entries are in the order of their ``at`` texts, compared as "
            "strings, not the order they run in."
        ),
    )
    carries: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "With ``same`` and ``can``, each of ``writes`` whose key the "
            "object reaches by a way that runs in one pass, with the values "
            "the row it writes for the object can record, sorted: what the "
            "writer records its subject's value from -- the parameter its "
            "``INSERT`` binds the column to, or the row an ``INSERT ... "
            "SELECT`` copies -- read where the writer is called, the way the "
            "map reads a write's value.  "
            f"{HISTORY_CARRIES_OWN!r} where that is the object's own value "
            "of the subject read after the arm -- the field on a path the "
            "object is held by (``job.jobStatus`` beside ``job.PandaID``), the "
            "row copied, or a name holding what the arm's own write is given "
            f"--, {HISTORY_CARRIES_PRIOR!r} where it is read before the arm; "
            "beside it, the outcomes of the subject's arms on the object that "
            "can replace it on the way -- after the arm in the caller, or in "
            "a function the call takes the object into.  A literal as it "
            "settles: ``var_map[':newJobStatus']`` bound to ``throttled``; "
            "else ``runtime(<expression>)``: ``archiveJob`` records "
            "``tmpJobStatus``, the job's status, for a downstream job it "
            "cancelled -- ``runtime(job.jobStatus)``.  A write whose key the "
            "object reaches no way is not here: its row is another's.  An "
            "empty list where the writer's value is not read."
        ),
    )
    runs: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the runs (:attr:`FunctionPrintsNode.runs`) the point "
            "is in: the caller's, or ``runs_in``'s.  Empty with ``run_hole``."
        ),
    )
    runs_in: str = Field(
        default="",
        description=(
            "The function whose runs ``runs`` are, where the caller prints "
            "through a logger it is handed: the one that builds it -- "
            "``PostProcessorThread.post_process_tasks`` for the ``tmpLog`` "
            "``doPostProcess`` is handed.  Empty for the caller's own."
        ),
    )
    run_hole: str = Field(default="", description="Why ``runs`` is empty.")
    taken: bool = Field(
        default=False,
        description=(
            "The call runs on every way of the pass from the point -- after it, before the turn of a loop holding "
            "both ends (:func:`~bamboo.codemap.panda.flow.passes_after`) or else before the function ends; or "
            "before it on every way from the function's entry (:func:`~bamboo.codemap.panda.flow.passes_before`), "
            "as *order* says -- with no test, ``return`` or ``raise`` that can skip it; a statement raises only "
            "where a ``raise`` says so, and an ``if`` holding the call whose test the literals every way from the "
            "point binds decide toward it skips nothing (killJob's ``updatedFlag = True`` before ``if "
            "updatedFlag:``; an attribute chain the way assigns a literal, with no call handed its root between, "
            "as well: updateJobs' ``job.jobStatus = \"finished\"`` before ``if job.jobStatus in [...]:``).  Above level 0, "
            "only where no function below can leave by a ``raise`` of its own after its statement on the way (the "
            "arm, the call into the next one down); a pair reached by several ways is taken only where each is.  A "
            "same pair whose way goes through a collection is taken where each segment of the way -- from the point "
            "to the fill, from a fill or an alias to the next, from a loop's turn holding the object to what it does "
            "next, the last to the call -- runs on every way so read; *taken_if_landed* and *taken_if_changed* are "
            "then the same as *taken*."
        ),
    )
    taken_if_landed: bool = Field(
        default=False,
        description=(
            "*taken* where the arm's own statement changed its row: every way from each statement of its function the "
            "arm hands its value to runs the call, an ``if`` testing the statement's row count "
            "(:mod:`~bamboo.codemap.panda.rowcounts`) skipping nothing on the side saying it changed a row.  "
            "``kickExhaustedTasks_JEDI``'s arms and their ``record_task_status_change`` at 1989, under ``if nRow > "
            "0:`` after 1983's ``UPDATE``: not taken, taken where the ``UPDATE`` landed -- the status binds in the "
            "loop and the ``SET`` text at 1963 before it alike, though a way from 1963 may run no turn.  The count is "
            "read on the ways from the statement, one turn (:func:`~bamboo.codemap.panda.rowcounts.tests_from`): "
            "setCloudToTasks_JEDI's ``nRow`` is another ``UPDATE``'s on the other arm, getTasksToExecCommand_JEDI's "
            "``nRow = 0`` where nothing ran.  An ``if`` "
            "whose test what the ways from that side bind decide toward the call holds it there too: activateJob's "
            "``if updatedFlag:``, the flag set on the side saying the row changed; resetDefinedJob's ``if job is not "
            "None:``, ``job = JobSpec()`` on that side -- a ``raise`` there that a handler of the function rolls "
            "back ends no way the write stands on.  Above level 0, read from the caller's statements running a text "
            "with a bind filled by the attribute the arm wrote, off the object handed down: "
            "setScoutJobDataToTasks_JEDI's ``UPDATE`` at 3605 with ``varMap[\":newStatus\"] = taskSpec.status`` "
            "after setScoutJobData_JEDI's arms, its record under ``if nRow > 0:``.  The same as *taken* where there "
            "is none, and for an arm handing its value to no statement of its own function."
        ),
    )
    taken_if_changed: bool = Field(
        default=False,
        description=(
            "*taken_if_landed* where the arm's statement also changed the value: an ``if`` holding the call is passed "
            "too where its test holds on every way the value changed -- a comparison of the arm's value with a "
            "value of a row the function fetched (``oldJobStatus != jobStatus``; which column the row's value is of "
            "is not read, as :attr:`writes_taken_if_changed` reads its callee), or that row value ``is not None`` "
            "(the row held a value), the rest of the test decided as *taken_if_landed* decides it: updateJobStatus' "
            "``if updatedFlag and oldJobStatus is not None and oldJobStatus != jobStatus:``.  The arm's value is the "
            "name it binds, the name an ``x[...] = name`` arm hands, a name bound after it to an ``a if t else b`` "
            "whose test the arm's literals decide toward such a value (getTasksToExecCommand_JEDI's "
            "``actualNewStatus``), or an attribute chain ending in the attribute the history is of, none bound again "
            "on the way; for an arm binding no name and assigning no chain -- a flushed statement, a kept write's "
            "recorder (:attr:`KeptWrite.recorders`) --, its object's attribute the history is of, the object not bound "
            "again nor the chain written on the way (updateJob's ``job.jobStatus`` after its UPDATE at 539, pin s).  "
            "A name the test reads where its truth is read -- the test itself, an operand of ``and`` / ``or`` / "
            "``not`` -- is read as its value where it has one plain assignment every way to the test passes, nothing "
            "its value reads bound or written between: updateJob's ``if status_changed:`` (712) as ``updatedFlag and "
            "job.jobStatus != last_jobstatus`` (711); else, as :attr:`writes_taken_if_changed` reads it, as holding "
            "where every binding of it is ``False`` / ``None`` or ``True`` under such a test -- updateTask_JEDI's "
            "``statusUpdated`` (1461, 1468 under 1466's ``statusInDB != taskSpec.status``), read before a flushed "
            "statement as the object's attribute it persists, the object bound again on no way between.  The same as "
            "*taken_if_landed* above level 0."
        ),
    )
    taken_if_changed_with: list[int] = Field(
        default_factory=list,
        description=(
            "Where *taken_if_changed* is False at level 0: the lines of the arm's other history calls (the same "
            "caller, the same subject, after it) with which this call covers every statement the arm's value lands "
            "in (*lands*) -- from each, this call or one of those runs on every way the value changed, read as "
            "*taken_if_changed* reads a call -- each covering a landed statement this call does not, this call "
            "covering one at least.  retryTask_JEDI (pin s) lands 5349's value in 5368 (``if newTaskStatus != "
            "taskOldStatus and ...:``) or 5385 (its ``else``): 5377 covers 5368, 5391 (under ``newTaskStatus == "
            "'exhausted' or newTaskStatus != taskStatus``) covers 5385; so 5377 with [5391], 5391 with [5377].  Empty "
            "otherwise: post_process_tasks' 156, the next task's, covers nothing 165's value lands in (168)."
        ),
    )
    taken_with: list[int] = Field(
        default_factory=list,
        description=(
            "Where *taken* is False, a same pair at level 0 after the point: the lines of the arm's other same calls "
            "(the same caller, writing the same history) with which this call runs on every way of the pass holding "
            "the arm's object.  Their ways -- the point, then each position a way through a collection holds the "
            "object anew at (*taken*) -- are alike up to one position and run on every way after it; from there each "
            "runs under ``if`` tests, and every outcome of those tests satisfies one call's.  Each names the calls "
            "whose tests differ from its own.  setupper.update_jobs' 174 (pin s): 207 and 210 run in 204's turn "
            "holding the job under 205's ``if``, 221 through the fill at 213 in its ``else`` -- 207 and 210 with "
            "[221], 221 with [207, 210].  Read for every same pair alike: a call under an ``if`` and one under its "
            "``else``, each handed the object, cover too.  Empty otherwise."
        ),
    )
    taken_tests: list[str] = Field(
        default_factory=list,
        description=(
            "The tests *taken_if_landed* and *taken_if_changed* take as going the way to the call -- a row-count "
            "test's side saying the statement changed a row, a test the ways from that side decide, a value-change "
            "test -- as :attr:`writes_given` spells them: ``<file>:<line> <test> is <True|False>``; with "
            "*taken_if_changed_with*, also the tests the others' coverings take (5390's on 5377's pair); with "
            "*taken_with*, the tests where the ways part, its own and the others'.  Empty where all are False or "
            "*taken* is, and *taken_if_changed_with* and *taken_with* empty."
        ),
    )
    lands: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of *caller*'s statements where the arm's value lands in its row, the ones *taken_if_landed* "
            "reads from: at level 0 the statements of the arm's function writing its row with its value after it (an SQL "
            "arm's execute where the arm is its text or a bind, an object arm's saves, and the flushes of an object arm's "
            "object after it (a call whose record says :attr:`KeyFrom.flushed_in`), the path naming that object on the way "
            "there -- runImpl's ``updateTask_JEDI(taskSpec, ...)`` at 949 after 810, pin s; a landing that is the pair's "
            "call covers itself) -- none where the arm's own "
            "statement runs the write (insertNewJob's execute at 3200) or none writes the object (an attribute set "
            "in memory); above it the runs after *point* whose bind the "
            "attribute fills, off the object handed down (``varMap[':newStatus'] = taskSpec.status``), or a name an "
            "``if`` testing the attribute against the arm's literal binds to it (prepareTasksToBeFinished_JEDI 4075 "
            "after ``if taskSpec.status == 'exhausted': newTaskStatus = 'exhausted'``) -- the statements persisting an "
            "arm set in memory (setScoutJobData_JEDI 1426).  The columns they write beside are their KeyFroms'."
        ),
    )
    writes_taken: bool = Field(
        default=False,
        description=(
            "The call writes a history row on every way through it: each class its callee runs as passes, on "
            "every way from its entry to its end, its own ``INSERT`` into a history table or a call that always "
            "writes one.  ``record_task_status_change`` does; ``updateTask_JEDI``, which records only where the "
            "status changed, does not.  The constants the call hands and the callee's literal defaults decide "
            "the callee's tests of its parameters (:func:`~bamboo.codemap.pathcond.decided`): "
            "``record_job_status_change``'s ``if no_late_bulk_exec:`` runs its ``INSERT`` where the call hands "
            "nothing for it.  A parameter the call hands any other value is not read: its test can skip the "
            "write.  A test of configuration alone is a premise (*writes_given*).  Where the object reaches some of "
            "the call's writes and not all, only those count (the record of the job at archiveJob 1850, not of its "
            "downstream jobs at 1392)."
        ),
    )
    writes_given: list[str] = Field(
        default_factory=list,
        description=(
            "The tests of configuration alone (``panda_config`` / ``jedi_config``) *writes_taken* takes as going "
            "the way that writes, each as ``<file>:<line> <test> is <True|False>``: "
            "``record_job_status_change`` returns at once unless ``panda_config.record_statuschange`` is True.  "
            "Empty where *writes_taken* is False or rests on no such test."
        ),
    )
    writes_taken_if_changed: bool = Field(
        default=False,
        description=(
            "Where *writes_taken* is False: the call writes a history row on every way through it where the callee's "
            "own statement changed the value -- the tests that skip it are only ones comparing the value it writes with "
            "the one it read from the row before (``updateTask_JEDI``'s ``statusInDB != taskSpec.status`` at 1466, "
            "through ``statusUpdated``), or its statement's row count (``nRows > 0``), or a flag set only under them "
            "(``updateJob``'s ``status_changed = updatedFlag and job.jobStatus != last_jobstatus``).  A pass that "
            "changes the value writes the row.  A statement changing only an object the callee makes itself "
            "(archiveJob's downstream ``dJob = JobSpec()``) changes no handed object's value, and a way ending in a "
            "raise the callee's handler rolls back, no commit between, changed nothing (archiveJob's 1690 after 1648).  "
            "The writes that count as for *writes_taken*."
        ),
    )
    writes_if_changed: list[str] = Field(
        default_factory=list,
        description=(
            "The tests *writes_taken_if_changed* takes as going the way that writes, as *writes_given* spells them: "
            "``<file>:<line> <test> is <True|False>``.  Empty where it is False."
        ),
    )
    begins: list[int] = Field(
        default_factory=list,
        description=(
            "The transaction the call runs in, as :attr:`LockedRun.begins` says a statement's "
            "(:func:`~bamboo.codemap.panda.transactions.around`): the ``begin()`` calls of the caller it can run "
            "after with no commit, rollback or other begin between.  Beside the caller's "
            ":attr:`FunctionTransactions.runs`, the same begins and *ends* as the arm's save say the arm's row and "
            "the history row commit together -- killJob's arms, its save and ``record_job_status_change`` at 1139 "
            "between ``begin()`` 898 and the commit at 1141.  Commits inside the callee are not read."
        ),
    )
    ends: list[int] = Field(
        default_factory=list,
        description="The commits and rollbacks of the caller the call can run before with none between (*begins*).",
    )


#: Why no row is written from an arm's object (:attr:`OffRow.why`): no function it is held in writes a table of its
#: class; or each write of one there takes neither the object whole nor the attribute.
OFF_ROW_NO_WRITE = "no_write"
OFF_ROW_NOT_TAKEN = "not_taken"


class OffRow(BaseModel):
    """What proves no row is written from the object an arm assigns on -- see :mod:`bamboo.codemap.panda.offrow`."""

    why: str = Field(description=":data:`OFF_ROW_NO_WRITE` or :data:`OFF_ROW_NOT_TAKEN`.")
    functions: list[str] = Field(
        description=(
            "The :attr:`ReachNode.owner` of each function the object is held in, the arm's own among them, sorted."
        )
    )
    writes: list[str] = Field(
        default_factory=list,
        description=(
            "With :data:`OFF_ROW_NOT_TAKEN`, each write of a table of the class there, as ``owner:line kind table``, "
            "sorted: each names its columns, and none takes the object or the attribute."
        ),
    )


class Unchanged(BaseModel):
    """What shows an arm leaves its column as the row held it -- see :attr:`Branch.unchanged`."""

    name: str = Field(
        description=(
            "The name the arm's value is (``runtime(taskStatus)``), bound at one place in its function: within one run "
            "of that place it holds one value."
        )
    )
    calls: list[int] = Field(
        description=(
            "The line of each flush call the arm's assignment reaches, sorted: each hands ``name`` to a precondition "
            "on the column it has on every way, so it writes the row only where the column holds that value already."
        )
    )
    terms: list[str] = Field(
        description="Those preconditions, as their methods spell them (``status IN (:old___in)``), sorted.",
    )


#: Why an arm cannot leave its value on a row made before it (:attr:`AfterMade.by`): its object has no row yet; the
#: statement makes the row it writes; the statement's own test asks the row for the value it sets.
AFTER_MADE_NO_ROW_YET = "no_row_yet"
AFTER_MADE_NEW_ROW = "new_row"
AFTER_MADE_SAME_VALUE_WHERE = "same_value_where"
#: Why it may (:attr:`AfterMade.why`): its function writes the column by an ``UPDATE``, or by an ``INSERT`` of a row
#: moved within its class; its object came from a row, a parameter or a copy, not a new object of its function; a
#: key of the object is set; the object's row may be made before it; a part is not read; a key arm or a write of the
#: class elsewhere breaks what "no row yet" rests on (:mod:`bamboo.codemap.panda.aftermade`).
AFTER_MADE_UPDATE = "update"
AFTER_MADE_MOVED = "moved"
AFTER_MADE_ROW_OBJECT = "row_object"
AFTER_MADE_KEY_SET = "key_set"
AFTER_MADE_MADE_BEFORE = "made_before"
AFTER_MADE_OPEN = "open"
AFTER_MADE_KEY_ELSEWHERE = "key_elsewhere"


class AfterMade(BaseModel):
    """Whether an arm can leave a value other than the row's on a row made before it -- see
    :mod:`bamboo.codemap.panda.aftermade`."""

    counted: bool = Field(description="``True`` where it may: a reader comparing the row's value with the arm's counts it.")
    by: str = Field(
        default="",
        description=(
            f"Where not counted, why: ``{AFTER_MADE_NO_ROW_YET}`` / ``{AFTER_MADE_NEW_ROW}`` / "
            f"``{AFTER_MADE_SAME_VALUE_WHERE}``."
        ),
    )
    why: list[str] = Field(
        default_factory=list,
        description=(
            f"Where counted, each reason, sorted: ``{AFTER_MADE_UPDATE}`` / ``{AFTER_MADE_MOVED}`` / "
            f"``{AFTER_MADE_ROW_OBJECT}`` / ``{AFTER_MADE_KEY_SET}`` / ``{AFTER_MADE_MADE_BEFORE}`` / "
            f"``{AFTER_MADE_OPEN}`` / ``{AFTER_MADE_KEY_ELSEWHERE}``."
        ),
    )
    lines: list[int] = Field(
        default_factory=list,
        description=(
            "Where the reason is, sorted: the key assignments, the places that may make the row before the arm, the "
            "writes; for ``key_elsewhere`` the lines are of the arms or writes elsewhere and *elsewhere* names them."
        ),
    )
    elsewhere: list[str] = Field(
        default_factory=list,
        description="With ``key_elsewhere``: each arm or write breaking it, as ``owner:line``, sorted.",
    )



#: How a later write of a column is made at its level (:attr:`Rewrite.how`, :attr:`RewriteSite.how`): an assignment
#: on the object; a call whose run assigns it on the object or writes it on the object's row; a statement writing it
#: on that row.
REWRITE_STORE = "store"
REWRITE_CALL = "call"
REWRITE_ROW = "row"

#: Why a part of an arm's pass is not read for its later writes (:attr:`RewriteOpen.why`).  The arm assigns no
#: attribute on an object -- an SQL arm's bind or text, a method run on the object, a value carried -- and its later
#: writes are not read.
REWRITE_NOT_ATTRIBUTE = "not_an_attribute_arm"
#: The column is not one the reach record keeps assignments of (:func:`bamboo.codemap.panda.objects.column_classes`).
REWRITE_COLUMNS_UNRECORDED = "columns_unrecorded"
#: A way up reached :data:`bamboo.codemap.panda.runs.MAX_DEPTH`, or met :data:`~bamboo.codemap.panda.runs.MAX_FUNCTIONS`
#: functions.
REWRITE_DEPTH = "depth"
REWRITE_WIDE = "wide"
#: A call the record could not place, named as a function writing the column is (or named by nothing).
REWRITE_UNPLACED = "call_unplaced"
#: A write of the column on a row whose key is not followed to the object, or not read.
REWRITE_ROW_KEY = "row_key"
#: A write naming its columns at run time on the object's row.
REWRITE_RUN_TIME_COLUMNS = "columns_at_run_time"
#: A statement the record does not read.
REWRITE_STATEMENT_UNREAD = "statement_unread"
#: The object's follow into a call was cut short (:attr:`bamboo.codemap.objects.ObjectReach.cut`, ``capped``).
REWRITE_CUT = "follow_cut"


#: Why a passthrough arm's :attr:`Branch.copied_from` may not be every value it copies (:attr:`Branch.copied_open`):
#: a way to the copy passes none of them -- it may copy what the object held before the function --, one is on the
#: object only through a hole, the arm is a statement's ``SET a=b`` -- the row's column as it was before the statement
#: --, or the copy's value is not read.
COPY_BEFORE = "before"
COPY_PERHAPS = "perhaps"
COPY_ROW = "row"
COPY_UNREAD = "not read"


class SamePassWrite(BaseModel):
    """Another column the block of an arm's write writes on the arm's row (:mod:`bamboo.codemap.panda.rewrites`)."""

    column: str = Field(
        description=(
            "Another attribute of the object an attribute arm assigns on, or the column another key of the map an SQL "
            "arm binds sets in the statement: ``ddmErrorDiag``, ``jobSubStatus``."
        )
    )
    line: int
    values: list[str] = Field(
        description=(
            "What it writes, spelled as a branch's outcome is: each literal it settles to, else "
            "``runtime(<expression>)``."
        )
    )
    frames: list[str] = Field(
        default_factory=list,
        description="The texts a run-time value can be, as :attr:`Branch.value_frames`; ``[]`` unbounded.",
    )


class RewriteSite(BaseModel):
    """One write of a column a :class:`Rewrite` makes: where, and what it writes."""

    owner: str = Field(description="A :attr:`ReachNode.owner`.")
    line: int
    how: str = Field(description=":data:`REWRITE_STORE` or :data:`REWRITE_ROW`.")
    values: list[str] = Field(
        description="As :attr:`SamePassWrite.values`; for a row, the statement's value of the column."
    )
    frames: list[str] = Field(default_factory=list, description="As :attr:`SamePassWrite.frames`.")
    written: bool = Field(
        default=True,
        description=(
            "For a store in a call: whether a write of the call's run takes it "
            "(:attr:`bamboo.codemap.objects.Change.because`).  ``False``: assigned only, which a write later in the "
            "pass may still take."
        ),
    )
    of_prior: str = Field(
        default="",
        description=(
            "For a store whose value reads the value it replaces -- the same holder's column, in the value or in the "
            "value of the one binding reaching the local it is --: that value as an expression of the replaced one, "
            "spelled ``PRIOR`` (:data:`bamboo.codemap.panda.rewrites.PRIOR`): ``re.sub('\\\\$ORIGINPANDAID', "
            "str(originPandaID), PRIOR)``.  ``\"\"`` else, and for a row."
        ),
    )


class Rewrite(BaseModel):
    """A write of a column of an arm's object or row that can run after the arm in its pass.

    ``level``, ``caller`` and ``point`` are a :class:`HistoryPair`'s: level 0
    is the arm's function and the point its write; level n+1 a caller of a
    level-n function and the point its call on the way to the arm.  ``line``
    is the statement at *caller* that can run after the point in one pass:
    the assignment, the call, or the statement writing the row.  See
    :mod:`bamboo.codemap.panda.rewrites`.
    """

    column: str
    level: int
    caller: str = Field(description="A :attr:`ReachNode.owner`.")
    point: int
    line: int
    how: str = Field(description=":data:`REWRITE_STORE`, :data:`REWRITE_CALL` or :data:`REWRITE_ROW`.")
    sites: list[RewriteSite] = Field(
        description="The writes: the statement itself for a store or a row; for a call, those of its run, sorted."
    )


class RewriteOpen(BaseModel):
    """Where the later writes of a column were not read -- see :mod:`bamboo.codemap.panda.rewrites`."""

    column: str = Field(default="", description="Empty where it holds for every column: the arm's kind, a cap.")
    level: int
    caller: str = Field(description="A :attr:`ReachNode.owner`.")
    line: int = Field(
        description=(
            "The line at *caller* the reading stopped at: the call whose run leaves it open, one entry for every reason "
            "there, or the point."
        )
    )
    why: str = Field(description="One of the ``REWRITE_*`` reasons above :class:`SamePassWrite`.")


#: :attr:`CountPrint.rows`: the statement changed no row.
ROWS_NONE = "none"
#: One row or more.
ROWS_SOME = "some"
#: Exactly one row.
ROWS_ONE = "one"
#: Not exactly one: none, or more than one.
ROWS_NOT_ONE = "not_one"


class CountPrint(BaseModel):
    """A line the function prints in an arm of an ``if`` testing the row count of the run of the statement a branch's
    write lands at (:attr:`Branch.count_prints`, :mod:`bamboo.codemap.panda.rowcounts`).

    ``_read_task_with_unprocessed_inputs`` runs ``UPDATE ... SET lockedBy=:newLockedBy ... WHERE ... lockedBy IS
    NULL``, reads ``n_row = self.cur.rowcount`` and prints ``failed to lock jediTaskID={}`` under ``if n_row != 1:``.
    That line says the statement changed no row (or more than one), so the write did not land: it is the run's
    outcome, not a frame of the decision, and it is not among :attr:`Branch.messages`.
    """

    line: int = Field(description="The print's line in the owner.")
    run: int = Field(
        default=0,
        description=(
            "The line the run it is of runs on (:attr:`KeyFrom.statement`).  A branch whose write lands at several "
            "statements (*other_lines*) has the prints of each statement's runs, each with its own: "
            "``prepareTasksToBeFinished_JEDI``'s ``lockedBy`` arm prints ``nRow`` at 4092, the count of ``sqlTUU``'s "
            "run at 4090, not of ``sqlTU``'s at 4075.  0 on a record made before it was kept."
        ),
    )
    frame: str = Field(description="What it prints, holes open, as :attr:`Branch.messages` spells frames.")
    rows: str = Field(
        description=(
            f"What its printing says of the rows the run changed: {ROWS_NONE!r}, {ROWS_SOME!r}, {ROWS_ONE!r} or "
            f"{ROWS_NOT_ONE!r}.  The body of an ``and`` holds its count comparison's reading; an ``else`` holds the "
            "opposite only where the test is the comparison alone."
        )
    )


class PrintedCount(BaseModel):
    """A line the function prints with the row count of the run of the statement a branch's write lands at in a hole
    (:attr:`Branch.printed_counts`, :func:`bamboo.codemap.panda.rowcounts.count_of_run`).

    ``updateJobStatus`` runs its ``UPDATE`` at 241, reads ``nUp = self.cur.rowcount`` and prints ``attemptNr={}
    nUp={} old={} new={}`` at 243: the record's second hole is how many rows the run changed, 0 where the write did
    not land.
    """

    line: int = Field(description="The print's line in the owner.")
    run: int = Field(
        default=0,
        description=(
            "The line the run it is of runs on (:attr:`KeyFrom.statement`).  A branch whose write lands at several "
            "statements (*other_lines*) has the prints of each statement's runs, each with its own: "
            "``prepareTasksToBeFinished_JEDI``'s ``lockedBy`` arm prints ``nRow`` at 4092, the count of ``sqlTUU``'s "
            "run at 4090, not of ``sqlTU``'s at 4075.  0 on a record made before it was kept."
        ),
    )
    frame: str = Field(description="What it prints, holes open, as :attr:`Branch.messages` spells frames.")
    holes: list[int] = Field(
        description=(
            "The holes holding the count, counted from 0 as :attr:`SkeletonHole` lists a rendered message's "
            "(each ``{...}`` of its f-string)."
        )
    )


#: :attr:`HandedParameter.none`: the signature admits ``None``.
NONE_ADMITS = "admits"
#: The annotation names no ``None``.
NONE_EXCLUDES = "excludes"
#: No annotation.
NONE_UNANNOTATED = "unannotated"


class HandedParameter(BaseModel):
    """A value a branch writes that is the writing function's parameter as the call hands it, and what the signature
    says of ``None`` (:attr:`Branch.handed`).

    ``getTasksToBeFinished_JEDI`` writes ``lockedBy`` with its parameter ``pid: str``: the arm writes the caller's
    ``pid``, a ``str`` as the annotation says.  ``getTaskWithID_JEDI``'s ``pid: str | None = None`` admits ``None``,
    so its arm may write ``NULL``.  An annotation is not checked when the code runs: ``excludes`` is what the
    signature says, not what every caller passes.
    """

    name: str = Field(description="``<function>.<parameter>``, as :attr:`ConditionValue.base` spells a parameter.")
    annotation: str = Field(default="", description="The annotation as written; ``\"\"`` where there is none.")
    none: str = Field(
        description=(
            f"{NONE_ADMITS!r} where the annotation names ``None`` (``None``, ``Optional[...]``, ``X | None``, "
            f"``Union[..., None]``), is ``Any`` or ``object``, or the default is ``None``; {NONE_UNANNOTATED!r} "
            f"where there is no annotation, or a text one does not parse; {NONE_EXCLUDES!r} otherwise.  Read at the "
            "annotation's top, a text one parsed, and a name not followed to what it names: an alias reads as "
            "excluding."
        )
    )


class AtomRead(BaseModel):
    """One read site whose rows a :class:`ConditionAtom`'s local is read from, where there are several
    (:attr:`ConditionAtom.reads`)."""

    site: str = Field(description="The read site, as :attr:`ConditionAtom.read` names one.")
    column: str = Field(
        default="",
        description="The column of its rows the local holds, as :attr:`ConditionAtom.read_column` names it; empty "
        "for the row itself.",
    )


class ConditionAtom(BaseModel):
    """One comparison of an object's attribute with constants in a branch's path condition, the object placed in its
    class: propagateResultToJEDI's ``jobSpec.jobStatus == 'finished'`` is ``JobSpec.jobStatus`` ``==``
    ``'finished'``, ``jobSpec`` its parameter -- so a reader evaluates the condition way by way on the row's own
    columns, not by the attribute's spelling."""

    entry: int = Field(description="The index of the :attr:`Branch.path_condition` entry the comparison is in.")
    text: str = Field(description="The comparison as the entry spells it: ``jobSpec.jobStatus == 'finished'``.")
    subject: str = Field(
        default="",
        description="``Class.attr`` of the attribute compared; empty where the object's class, or its attribute, is "
        "not one the map knows.",
    )
    op: str = Field(description="``==``, ``!=``, ``in``, ``not in``, ``is``, ``is not``, ``<``, ``<=``, ``>``, ``>=``.")
    values: list[str] = Field(
        default_factory=list, description="The constants compared with, as written: ``'finished'``, ``None``."
    )
    object: str = Field(
        description=(
            "The object whose attribute is compared, as spelled: ``jobSpec``, ``self.job``; for a ``written`` atom, "
            "the local compared: ``fileStatus``."
        )
    )
    parameter: str = Field(
        default="",
        description="Where the object is a parameter of the branch's function: its name (a caller hands it).",
    )
    written: bool = Field(
        default=False,
        description=(
            "The comparison is of a bare local defined once from an SQL bind -- propagateResultToJEDI's ``fileStatus "
            "= varMap[':status']`` --, and ``subject`` is the column of the one junction of the function whose "
            "branches fill that bind: the value this run writes there, not the row's current one."
        ),
    )
    filled_at: list[int] = Field(
        default_factory=list,
        description=(
            "For a ``written`` atom, the lines of the branches of ``subject``'s junction whose statements fill the "
            "bind -- propagateResultToJEDI's ``varMap[':status'] = ...`` at 3993 to 4017, not the junction's other "
            "statements: each branch's outcome is a value this run may write there, under that branch's path "
            "condition and atoms, the later stores of the bind it does not survive said there."
        ),
    )
    read: str = Field(
        default="",
        description=(
            "Where the local compared is read from the database in this run, not written by it: the read site whose "
            "fetched row every way of the local at an enclosing test ends at (its :class:`GuardFrom`'s sources) -- "
            "propagateResultToJEDI's ``maxAttempt`` from the row fetched after the select at 4135.  A reader holds "
            "the comparison as a premise on the row read, not as the run's write.  Empty where the fetch takes the "
            "rows of more than one read site (*reads*)."
        ),
    )
    reads: list["AtomRead"] = Field(
        default_factory=list,
        description=(
            "Where the local is read from the rows of more than one read site: each site with the column of its rows "
            "the local holds, sorted -- the fetch after an ``if`` whose arms run two statements takes the rows of "
            "whichever ran (``_read_task_with_unprocessed_inputs``'s ``tmp_res`` at 2120, of 2115's or 2119's "
            "select; ``getOriginalConsumers``' ``clobJobP`` of ``jobParamsTable_ARCH``'s or ``jobParamsTable``'s).  "
            "*read* and *read_column* are then empty.  Empty where one site is (*read*) or none."
        ),
    )
    read_column: str = Field(
        default="",
        description=(
            "For a ``read`` atom, the column of the read site's rows the local holds, as the rows source names it "
            "(``jedi_dataset_contents.maxattempt``); empty where the local holds the fetched row itself "
            "(``resAttNr is not None``)."
        ),
    )
    against: str = Field(
        default="",
        description=(
            "For a ``read`` atom comparing two locals read from one site's row (``maxAttempt > newAttemptNr``), the "
            "other's column, as ``read_column`` names it; ``values`` is then empty."
        ),
    )


class Accumulation(BaseModel):
    """One statement adding to the entry of a container a counter write takes its increment from
    (:attr:`Branch.accumulated`): propagateResultToJEDI's ``datasetContentsStat[datasetID]['nFilesFinished'] += 1``
    for ``nFilesFinished=nFilesFinished+{}``; or to the attribute a branch sets: setupper's
    ``tmp_job.nInputDataFiles += 1`` after ``tmp_job.nInputDataFiles = 0``."""

    line: int = Field(description="The statement's line.")
    op: str = Field(description="``+`` or ``-``: the statement adds to the entry or takes from it.")
    amount: str = Field(description="What it adds or takes, as written: ``1``, ``tmpNumEvents``.")
    path_condition: list[str] = Field(
        default_factory=list,
        description="When the statement runs, read as a write's branch's path condition is: its tests and the exits above it.",
    )
    condition_atoms: list[ConditionAtom] = Field(
        default_factory=list, description="The comparisons of *path_condition* with constants (:class:`ConditionAtom`)."
    )
    per: list[str] = Field(
        default_factory=list,
        description=(
            "The loops around the statement that are not around the branch's own, outermost first, as ``target in "
            "iterable``: ``tmp_file in tmp_job.Files``.  It runs once for each of their elements *path_condition* "
            "admits, for each run of the branch."
        ),
    )


class ReadBack(BaseModel):
    """What shows an SQL arm writes back the value its row's column held when the pass read it -- see
    :attr:`Branch.read_back` (:mod:`bamboo.codemap.panda.readback`).

    ``_check_task_with_unprocessed_inputs`` binds ``original_task_spec.status`` at 2306 for its ``UPDATE JEDI_Tasks
    SET ...,status=:status,... WHERE jediTaskID=:jediTaskID``; the task is the one ``_read_task_with_unprocessed_inputs``
    packed from its select of that row at 2115 or 2119, handed on by ``getTasksToBeProcessed_JEDI`` (3340, 3360).
    """

    reads: list[str] = Field(
        description="Each read statement whose rows every way of the arm's value ends at, as ``file::function@line``, sorted."
    )
    column: str = Field(description="The column those ways end at, which the arm writes: ``jedi_tasks.status``.")
    keys: list[str] = Field(
        description=(
            "How each read's row is the arm's: what fills both keys, and where -- ``jediTaskID at <file>:3340 and "
            "<file>:3360``, the caller's name handed to both functions at those calls (or one function's expression at "
            "the read and the arm), bound again on no way between.  Sorted."
        )
    )
    locked: bool = Field(
        description=(
            "Whether every text of each read that may run on the arm's pass locks the row (``FOR UPDATE``): a text "
            "lacking it runs only where a ``bool`` parameter tied as the key is rules the arm out (``is_dry_run``)."
        )
    )
    between: list[str] = Field(
        default_factory=list,
        description=(
            "What may run on the pass between the read and the arm and change the row or end the lock, as ``file:line "
            "what`` (``commit``, ``rollback``, ``write`` of the column, ``call`` reaching the database), sorted: in "
            "the read's function after it, in the caller between the two calls, in the arm's function before it.  "
            "Empty: nothing does."
        ),
    )


class Branch(BaseModel):
    """One possible outcome of a junction and the condition that selects it.

    ``outcome`` is per-branch, not a property of the junction: a single writer
    reaches several values, and "no transition at all" is itself an outcome
    that matters (a task sitting in ``pending`` because a lock was held is not
    the same as one that took a different branch).

    ``path_condition`` is the conjunction of the ``if``/``elif``/``else`` tests
    dominating the write, of what each early exit above it says (``not (X)``
    under an ``if X: return``, ``continue``, ``break`` or ``raise``; ending in
    ``  [at <its line>]`` where a name it reads is given a new value before the
    write -- :func:`~bamboo.codemap.pathcond.arm_condition`), the same of
    the binding the value comes from, and of one entry for every other write of the same
    place that can replace the value before it is read
    (:func:`~bamboo.codemap.pathcond.replacements`): ``not (<the tests
    that write is under and this one is not>)``, ``not any(<them> for <target>
    in <iter>)`` where it sits in a loop this one is not in, ending in ``  [in
    <method>()]`` where a setter's own tests decide it, or in ``  [at <line>]``
    where a test reads what may have changed since this write -- its names as
    they are when that line's test runs.  A write whose value is
    never read -- replaced on every way to its write -- is no branch.  It is
    not solved symbolically -- the values come from observation and are
    substituted in, which answers "which branch actually fired" rather than
    "which branch could fire".

    ``row_precondition`` is the other kind of condition, and the two are not
    interchangeable: the path condition is evaluated by the code, before the
    write, and decides whether it is attempted; the row precondition is
    evaluated by the database, during the write, against the row as it stands,
    and decides whether it lands.  Only the first is visible in a log.
    """

    outcome: str = Field(
        ...,
        description=(
            "Resulting value, ``passthrough(<attr>)`` when carried from "
            "elsewhere, or ``NO_TRANSITION``."
        ),
    )
    path_condition: list[str] = Field(default_factory=list)
    condition_atoms: list[ConditionAtom] = Field(
        default_factory=list,
        description=(
            "Each comparison of an object's attribute with constants in *path_condition*, the object placed in its "
            "class where the map can (:class:`ConditionAtom`); the arms the attribute slice reads."
        ),
    )
    accumulated: list[Accumulation] = Field(
        default_factory=list,
        description=(
            "Where the outcome is a column plus or less a value the statement takes from a container -- "
            "``runtime(nFilesFinished + {})``, the SQL built from datasetContentsStat's keys --: each statement of the "
            "function adding to or taking from the container's entry keyed by the column's name, with when it runs "
            "(:class:`Accumulation`).  The count moves only where one of them ran.  Where the branch sets an "
            "attribute -- ``tmp_job.nInputDataFiles = 0`` --: each statement after it, in the block holding it, "
            "adding to or taking from that attribute: the value the object carries on is the branch's plus theirs."
        ),
    )
    row_precondition: list[str] = Field(
        default_factory=list,
        description=(
            "What the row already had to say for this write to change it, when "
            "the statement tests a column it also writes.  Losing that race is "
            "silent -- zero rows changed, no exception, a count the caller "
            "usually discards -- so a branch carrying one is a branch whose "
            "outcome the code can announce without the row ever taking it."
        ),
    )
    row_precondition_when: list[ConditionalGuard] = Field(
        default_factory=list,
        description=(
            "The guards only some writes of this value carry, each with when.  "
            "Apart from ``row_precondition`` so that a reader taking every "
            "guard there as unconditional stays right; read where the "
            "statement was read by running the function, whose pieces say "
            "where each part of the text was written."
        ),
    )
    row_precondition_binds: list[PreconditionBind] = Field(
        default_factory=list,
        description=(
            "For each bind a term of ``row_precondition`` keeps, the parameter of the writing function filling it, "
            "where the statement binds the key with that parameter alone: what the term's value is on a route is "
            "that parameter's ways (:class:`ParameterFrom`), read from the call the reader holds.  A bind filled "
            "otherwise -- a local, an expression, a row -- has none here."
        ),
    )
    row_filter: list[str] = Field(
        default_factory=list,
        description=(
            "What else the row had to hold for this write to change it: the statement's tests of columns it does "
            "not write that name no row (:attr:`bamboo.codemap.panda.sqltext.SqlWrite.filters`), settled as "
            "``row_precondition`` is -- ``queryTasksToPreassign_JEDI``'s ``status IN ('ready','running','scouting')`` "
            "beside ``SET site=:site``; ``updateInputFilesStaged_JEDI``'s ``lockedBy IS NULL`` beside ``SET "
            "modificationTime=CURRENT_DATE-1``.  A row failing one is left as it was, silently, as one failing a "
            "precondition is; apart from ``row_precondition``, whose readers take a guard on a column the write "
            "moves.  A term whose bind nothing settles keeps its bind.  Kept where every statement writing the "
            "value gives it."
        ),
    )
    tags: list[str] = Field(
        default_factory=list,
        description=(
            "Machine-readable tags the code names when this branch fires, e.g. "
            "``action=set_exhausted`` and ``reason=low_efficiency``.  A list "
            "because the signature is a *set*: PanDA writes an action and a "
            "reason as separate tokens and puts words between them (``action="
            "set_exhausted since reason=many_shorter_jobs``), so a single "
            "joined string would match no message production ever writes.  "
            "Read where the write is read, from the block that records the "
            "line, and the same tokens land in the record itself when the "
            "block also calls a message setter -- which is what lets an "
            "observed ``errorDialog`` name one branch out of six."
        ),
    )
    messages: list[str] = Field(
        default_factory=list,
        description=(
            "The frames the block records when this branch fires, holes left "
            "open.  The untagged half of the same signature, and the one "
            "production mostly writes: of thirty tasks found in ``exhausted`` "
            "with a message on the record, none carried a tag -- they were "
            "retry refusals and the goal check, which write prose.  Weaker "
            "evidence than a tag, since wording drifts between releases and "
            "two arms can share a frame, so a match names an arm only where it "
            "is the only one.  A frame printed under a test of a statement's "
            "row count is not one: it says how the statement's run ended "
            "(``count_prints``)."
        ),
    )
    line: Optional[int] = Field(
        default=None,
        description=(
            "Where this branch's write is.  The junction's anchor is the first "
            "of them, and six branches of one function sharing it answers "
            "*which branch* with a line that belongs to another; an index that "
            "names a branch has to be able to say where to read.  Not part of "
            "the content hash: a branch's identity is its outcome, and a line "
            "moves whenever anything above it is edited."
        ),
    )
    other_lines: list[int] = Field(
        default_factory=list,
        description=(
            "Where else this branch's value is written.  Two writes of one "
            "outcome under one path condition are one branch, and ``line`` is "
            "the first of them: ``increaseAttemptNrPanda`` binds "
            "``maxAttempt`` on lines 846, 851 and 856 under the same tests, and "
            "the two ``run`` s of ``datasetManager.py`` that delete a dataset "
            "are one junction's.  A fact read at ``line`` alone -- which "
            "prints come before it -- holds for this branch only if it holds "
            "at these too."
        ),
    )
    emits: list[Emit] = Field(
        default_factory=list,
        description=(
            "Lines the code writes when this branch settles the value, each "
            "with the file it lands in.  Withdrawn once, when the only "
            "templates that survived promotion were identifier frames rather "
            "than diagnostics; raised again now that a consumer needs them -- "
            "the walk renders them into the skeleton, one row per line the "
            "code prints, and while they were empty the report fell back to "
            "one hard-coded shape covering one subject."
        ),
    )
    log_level: Optional[str] = Field(
        default=None,
        description=(
            "Level of the diagnostic emit.  Recorded because a DEBUG line the "
            "map promises as an observable does not exist if production runs "
            "at INFO -- only comparing against real logs settles that."
        ),
    )
    order: int = 0
    tier: int = Field(
        default=1,
        description=(
            "1 when the outcome is statically resolved; 2 when the writer is "
            "known but the value is only determined at run time.  Tier 2 still "
            "supports localize/prune, which read observed output rather than "
            "the static outcome."
        ),
    )
    value_frames: list[str] = Field(
        default_factory=list,
        description=(
            "Every text a tier-2 arm's value can be, holes as ``{}``, read "
            "back through the locals it is built from -- "
            "``err_msg + extracted_err_str`` is ``Could not add files to DDM: "
            "{}``.  **All of them or none**: empty whenever one part of one "
            "of them cannot be bounded, because an observed value that fits "
            "none of them rules the arm out.  Not ``messages``, which is what "
            "the block records about the decision rather than what it writes."
        ),
    )
    value_cuts: list[int] = Field(
        default_factory=list,
        description=(
            "The lengths the code itself cuts the whole value to on its way "
            "to the write (``newSH = newSH[:500]``), beside the cut a spec "
            "makes (``SubjectNode.truncated_to``): a value of one of them may "
            "be the head of a frame, not all of it.  Read with "
            "``value_frames``; ``[]`` where nothing cuts it."
        ),
    )
    amount: Optional[ConditionValue] = Field(
        default=None,
        description=(
            "A run-time value as an amount, the way a read site's condition value is one: a base -- a clock, or "
            "``<function>.<parameter>`` -- plus an offset.  ``updateTask_JEDI``'s ``taskSpec.modificationTime = "
            "timeNow - datetime.timedelta(hours=1)`` after ``timeNow = naive_utcnow()`` is kind ``bind``, base "
            "``naive_utcnow``, offset -3600 (:func:`bamboo.codemap.values.written`); a statement's own "
            "``modificationTime=CURRENT_DATE-1`` is kind ``clock``, base ``CURRENT_DATE``, offset -86400.  So a "
            "reader holding the time the value was made reads the value.  ``None`` where the value reads as no "
            "base and offset (a constant the outcome states, a value only said), or as a parameter as it stands."
        ),
    )
    handed: Optional[HandedParameter] = Field(
        default=None,
        description=(
            "Where the value written is the writing function's parameter as the call hands it -- "
            "``getTasksToBeFinished_JEDI``'s ``runtime(pid)`` -- that parameter and what its signature says of "
            "``None`` (:func:`bamboo.codemap.values.written`), so a reader can tell an arm that writes a value from "
            "one that may write ``NULL``.  Apart from ``amount``, which is ``None`` there.  ``None`` for any other "
            "value, a local rebound before the write among them."
        ),
    )
    not_run_on: list[list[str]] = Field(
        default_factory=list,
        description=(
            "The routes of calls into the owner whose constants rule out every line this arm writes on, each as "
            ":attr:`CallReading.chain` spells one (the call into the owner first): the arm never runs on them "
            "(:func:`bamboo.codemap.panda.recognizers.sqlwrite.routes_ruling_out`, as :attr:`CallReading.not_run` "
            "says it of a read site).  ``getTaskWithID_JEDI``'s ``lockedBy`` arm under ``if lockTask:`` is not run "
            "on the routes handing ``lockTask`` the default ``False``.  A route ruled out at one of its calls "
            "(:attr:`CallReading.ruled_out_at`), which never enters the owner, is here too.  A route not listed may "
            "run it: one whose constants decide nothing, one the routes do not reach.  Sorted."
        ),
    )
    count_prints: list[CountPrint] = Field(
        default_factory=list,
        description=(
            "The lines the owner prints under a test of the row count of a run of the statement this branch's write "
            "lands at (:attr:`KeyFrom.writes`), each with what it says of the rows changed: a run's ``failed to lock "
            "jediTaskID=...`` after the lock ``UPDATE`` says the write did not land.  Its absence says the row "
            "changed only where the line's level is in the log and the run is read past it.  Only the lines this "
            "branch's own way can be followed by: a test after it that a literal its way binds decides against a line "
            "keeps the line from it (:func:`bamboo.codemap.panda.flow.ruled_out_after`) -- "
            "``reactivatePendingTasks_JEDI``'s ``sqlTU`` arms have ``action=reactivate`` and not ``timeout``, which "
            "the same run prints after its ``sqlTO`` arms.  Sorted by line."
        ),
    )
    printed_counts: list["PrintedCount"] = Field(
        default_factory=list,
        description=(
            "The lines the owner prints with the row count of a run of the statement this branch's write lands at "
            "in a hole, under a test of it or not: ``updateJobStatus`` prints ``nUp={nUp}`` after ``nUp = "
            "self.cur.rowcount``, so the record says how many rows the run changed.  Only the lines this branch's "
            "own way can be followed by, as *count_prints*.  Apart from *count_prints*, whose readers take its "
            "*rows* as said there.  Sorted by line."
        ),
    )
    must_prints: Optional[list[int]] = Field(
        default=None,
        description=(
            "The lines of the owner's print statements that run before the "
            "statement at ``line`` on every path from the function's entry, "
            "exceptions included -- see :mod:`bamboo.codemap.panda.mustprints`.  "
            "For an SQL arm, whose row is written where its statement runs, "
            "also those on every path from the arm to the run: "
            "``tmp_log.debug(sql + comment + str(varMap))`` before "
            "``self.cur.execute(sql + comment, varMap)``.  "
            "A run without one of these lines did not write through the arm.  The "
            "level, files and rows are the owner's :class:`FunctionPrintsNode` "
            "statement at the line.  ``None`` when not read, with "
            "``must_hole``; ``[]`` when read and none is."
        ),
    )
    must_names: Optional[list[MustName]] = Field(
        default=None,
        description=(
            "The holes of the must prints that read an attribute of the object "
            "the arm writes, each saying whether it holds the written row's "
            "column, and those holding a key of the written row, in the message "
            "or the logger's mark (:attr:`MustName.part`) -- for an SQL arm, the "
            "values its statement's row-naming binds are filled with.  ``None`` "
            "when not read, with ``must_hole``: an arm writing the subject "
            "neither as an object's attribute nor by a statement's bind."
        ),
    )
    must_names_whole: bool = Field(
        default=False,
        description=(
            "Whether ``must_names`` was read over every must print whole: its message (no row refused), its logger's "
            "mark (made in the function, a mark with no hole, or a logger marking nothing), for an SQL arm the "
            "bind map its statement runs with, and any other map printed whole by the entries its print's record "
            "reads -- every key spelled, none a spec's ``valuesMap()``, none the source does not spell "
            "(:attr:`SkeletonHole.entries`, ``entries_open``).  Then ``[]`` says no must print's hole reads the "
            "written row's key; ``False`` leaves ``[]`` unknown.  A hole printing a whole object (``str(job)``) is "
            "not read for the key inside it."
        ),
    )
    must_hole: str = Field(
        default="",
        description="Why ``must_prints``, ``must_names`` or ``after_prints`` is ``None``.",
    )
    made_before: Optional[MadeBefore] = Field(
        default=None,
        description=(
            "Where the object the arm writes is made in its function by a spec's constructor called with nothing, "
            "the only binding of the name reaching the arm -- on every write of a branch, the same one --: that "
            "construction and the written field's value as the constructor left it (:class:`MadeBefore`).  None "
            "where it is not so made, or the constructor's value for the field is not read; read by "
            ":mod:`bamboo.codemap.panda.mustprints`."
        ),
    )
    taken_back: Optional[TakenBack] = Field(
        default=None,
        description=(
            "Where a call a way from the arm reaches takes the change back out of what its object writes as changed "
            "(:class:`TakenBack`); None where none does.  Read by :mod:`bamboo.codemap.panda.mustprints`."
        ),
    )
    after_prints: Optional[list[AfterPrint]] = Field(
        default=None,
        description=(
            "The owner's prints that can run after this branch's write in the same call, by line -- for an SQL arm, "
            "after a run of its statement the arm reaches -- each with the holes holding the written row's columns "
            "(:class:`AfterPrint`).  A branch of several writes (``other_lines``) has the prints after every one, "
            "a print being every way's only where it is so after each.  Read by "
            ":mod:`bamboo.codemap.panda.mustprints` with the must prints.  ``None`` when not read, with "
            "``must_hole``; ``[]`` when read and none is."
        ),
    )
    history: Optional[list[HistoryPair]] = Field(
        default=None,
        description=(
            "The calls that write a history row in the same pass as this "
            "branch's write, at its function or at the first caller on each "
            "way up that has one -- see :mod:`bamboo.codemap.panda.runs`.  "
            "``[]`` when read and none is; ``None`` when not read, with "
            "``history_hole``: a subject no history table records."
        ),
    )
    history_hole: str = Field(
        default="",
        description=(
            "Why ``history`` is ``None``; beside a list, where the walk up "
            "stopped short of an end, so the list may hold less than every pair; "
            "beside an empty list, also a way up it did not take because what "
            "the calls on it hand rule it out."
        ),
    )
    same_pass: Optional[list[SamePassWrite]] = Field(
        default=None,
        description=(
            "The other columns the block of the arm's write writes on its row, by line -- "
            ":mod:`bamboo.codemap.panda.rewrites`.  ``None`` where the arm's statement is not read."
        ),
    )
    rewrites: Optional[list[Rewrite]] = Field(
        default=None,
        description=(
            "The writes of the arm's column, and of each ``same_pass`` column, that can run after the arm in its pass "
            "on its object or its row: what the row can hold though the arm ran.  ``[]`` beside an empty "
            "``rewrites_open``: none the reading finds; beside one, the parts it did not read.  ``None`` where not "
            "read, with ``rewrites_open`` saying why where it says."
        ),
    )
    rewrites_open: list[RewriteOpen] = Field(
        default_factory=list,
        description="Where the later writes were not read, so ``rewrites`` may hold less than every one.",
    )
    copied_from: Optional[list[int]] = Field(
        default=None,
        description=(
            "On a passthrough arm copying an attribute of an object the function names -- ``updateJob``'s "
            "``job.stateChangeTime = job.modificationTime`` at 509 --: the lines of the function's assignments of "
            "that attribute on that object the copy can read (:func:`bamboo.codemap.objects.assigns_reaching`, by "
            "the object's records, not its spelling), the copied subject's arms where they are one -- 506's "
            "``job.modificationTime = naive_utcnow()``; a copy through a name, the attribute its binding reads, at "
            "the binding.  ``[]`` where none can be; ``None`` on any other arm, or where not read (*copied_open*)."
        ),
    )
    copied_open: str = Field(
        default="",
        description=(
            f"Empty where every way to the copy passes one of *copied_from* (:func:`bamboo.codemap.panda.flow."
            f"passes_before`): the copy is a value its pass wrote.  ``{COPY_BEFORE}``: a way passes none, so the copy "
            f"may be what the object held before the function (its caller's, a row read); ``{COPY_PERHAPS}``: one is "
            f"on the object only through a hole; ``{COPY_ROW}``: a statement's ``SET a=b``, the row's column as it "
            f"was before the statement; ``{COPY_UNREAD}``: the copy's value is not an attribute the records place."
        ),
    )
    off_row: Optional[OffRow] = Field(
        default=None,
        description=(
            "Where the records prove no row is written from the object the arm "
            "assigns on: a spec its function makes to ask or to carry values, "
            "that leaves it by no way and is written by no statement there -- "
            ":mod:`bamboo.codemap.panda.offrow`, which says what that rests on.  "
            "A reader of a value the row holds skips the arm "
            "(:meth:`~bamboo.codemap.lookup.CodeMap.producers_of`).  ``None`` "
            "where not proven: the arm may write its row, as every arm is read."
        ),
    )
    unchanged: Optional[Unchanged] = Field(
        default=None,
        description=(
            "Where every flush call the arm's assignment reaches writes the row only where the column already holds "
            "the arm's value: the arm writes its row and leaves the column as it was "
            "(:mod:`bamboo.codemap.panda.recognizers.flush`).  Only flush calls are read: a write the arm's object "
            "reaches by another way is not.  A reader of a value the row holds skips the arm "
            "(:func:`writes_its_value`).  ``None`` where not shown: the arm may change the column, as every arm is "
            "read."
        ),
    )
    read_back: Optional[ReadBack] = Field(
        default=None,
        description=(
            "Where the arm is an SQL bind whose value is the column it writes, of the row the same pass read and the "
            "write names (:class:`ReadBack`) -- or binds a name one bind store hands on to that write, the name bound "
            "again on no way between (updateJobStatus' ``jobStatus = oldJobStatus`` at 227 and ``varMap[\":jobStatus\"] "
            "= jobStatus`` at 240, pin s).  Locked, with nothing between, the arm leaves the column as the row held "
            "it, and a reader of a value the row holds skips it (:func:`writes_its_value`); else it may write a value "
            "another session wrote between, back over it.  ``None`` where not shown."
        ),
    )
    after_made: Optional[AfterMade] = Field(
        default=None,
        description=(
            "Whether the arm can leave a value other than the row's on a row made before it: "
            ":mod:`bamboo.codemap.panda.aftermade`, which says what that rests on.  ``None`` where not read: an arm "
            "``off_row`` holds, or of a class whose assignments the reach record does not keep."
        ),
    )
    unset_default: str = Field(
        default="",
        description=(
            "Where the arm is the value an ``INSERT`` making a row gives a field the object it writes whole does not "
            "hold -- no code set it, and the spec's map writes the value its class declares for an unset field "
            "(``JobSpec.valuesMap`` writes ``0`` for each of ``_zeroAttrs``, :func:`progress.spec_unset_values`) --: "
            "the field, ``JobSpec.taskBufferErrorCode``.  The arm is at the ``INSERT``, written only where the field "
            "is not set on the object there, which no print shows: a reader names that as a premise.  Empty for any "
            "other arm."
        ),
    )


def writes_its_value(branch: Branch) -> bool:
    """Whether the arm may leave its value in its column where the row held another: neither is its object written to
    no row (:attr:`Branch.off_row`), nor does every write it reaches take the row only where the column holds its
    value already (:attr:`Branch.unchanged`), nor does it write back what its row held, locked from the read with
    nothing between (:attr:`Branch.read_back`).  What a reader of a value the row holds reads an arm by."""
    back = branch.read_back
    return branch.off_row is None and branch.unchanged is None and not (back is not None and back.locked and not back.between)


#: A hole in a frame -- see :attr:`Branch.value_frames`.
_HOLE = "{}"


def pooled_frames(one: list[str], other: list[str]) -> list[str]:
    """The frames of two branches kept as one: both sets, or none if either has none.

    Two writes with the same outcome text and conditions are one branch, but
    the same text read at two sites need not hold the same locals, and an
    empty list means the value is unbounded, not that it has no text.  Keeping
    the first branch's frames would rule the arm out by the other's value.
    """
    if not one or not other:
        return []
    return sorted(set(one) | set(other))


def pooled_cuts(one: list[int], other: list[int]) -> list[int]:
    """The cuts of two branches kept as one: a value either write cuts may be a head (:attr:`Branch.value_cuts`)."""
    return sorted(set(one) | set(other))


def branch_excludes(branch: Branch, value: str, truncated_to: Optional[int] = None) -> bool:
    """Whether a tier-2 branch's own frames prove it cannot have produced *value*.

    Tier 2 says the writer is known and the value is settled at run time, and
    everywhere else that is read as "this one could have" -- the honest answer
    for ``runtime(newStatus)``, where nothing bounds what the name holds.  It
    is not the honest answer for ``runtime(f'merge_{s}')``: whatever ``s``
    turns out to be, the result begins with ``merge_``, so a row reading
    ``es_inaction`` was written somewhere else.  Nor for ``runtime(err_msg +
    extracted_err_str)`` where ``err_msg`` was set to ``"Could not add files to
    DDM: "`` two lines up: of nine writers offered for a ``ddmErrorDiag``, five
    fall to their own text once the locals are read.

    **Syntactic proof only.**  The frames are the branch's own value, read back
    through the locals that build it, and nothing here consults another node:
    an elimination resting on some *other* fact being complete is the shape
    that turns an incomplete candidate set into a confident wrong one.
    Copying a value from elsewhere -- ``passthrough(JobSpec.jobStatus)`` --
    looks like it bounds the value too, and does not: it would need that
    subject's value set to be closed, and two of this corpus's hundred and
    eight subjects have one.  An arm with no frames is kept.

    **Whole, unless the value may have lost its tail.**  A spec that cuts a
    field cuts it to exactly *truncated_to* characters, so a value of any
    other length is whole and has to fit a frame end to end, and one of
    exactly that length may be the head of a longer text, which only a
    frame's head can rule out.  Reading every value as whole rules out the arm
    that wrote a long ``ddmErrorDiag`` -- ``JobSpec`` keeps 500 characters and
    the frame's tail is in what it dropped.  Reading every value as a head
    gives up 26 eliminations the map makes, ``es_merge`` against
    ``es_merge_{}`` among them.  The code can cut a value itself, where the
    spec does not (``updateJobMetrics_JEDI``'s ``newSH[:500]``): a value of
    one of :attr:`Branch.value_cuts`' lengths is read as a head too.
    """
    if branch.tier != 2 or not branch.value_frames:
        return False
    return not fitting_frames(branch, value, truncated_to)


def fitting_frames(branch: Branch, value: str, truncated_to: Optional[int] = None) -> list[str]:
    """The frames of a tier-2 *branch* that *value* fits, read as :func:`branch_excludes` reads them."""
    if branch.tier != 2:
        return []
    cut = (truncated_to is not None and len(value) == truncated_to) or len(value) in branch.value_cuts
    return [frame for frame in branch.value_frames if _fits(frame.split(_HOLE), value, cut)]


def _fits(literals: list[str], value: str, cut: bool) -> bool:
    """Whether *value* is what a frame of these literal chunks renders, or its head when *cut*."""
    if len(literals) == 1:
        return literals[0][: len(value)] == value if cut else literals[0] == value
    head, *middle, tail = literals
    if cut and len(head) >= len(value):
        return head[: len(value)] == value
    if not value.startswith(head):
        return False
    if cut:
        return True
    # A hole is any text, the empty one and line breaks included, so the
    # leftmost place each chunk fits is as good as any.
    cursor, end = len(head), len(value) - len(tail)
    if end < cursor or not value.endswith(tail):
        return False
    for chunk in middle:
        found = value.find(chunk, cursor, end)
        if found < 0:
            return False
        cursor = found + len(chunk)
    return True


#: ``jobStatus=activated``, ``status='ready'`` -- a settled equality.
_REQUIRES_ONE = re.compile(r"^([\w.]+)\s*=\s*('?)([^:\s'(){},]+)\2$")
#: ``jobStatus IN (activated,throttled)`` -- a settled list, quoted or not.
_REQUIRES_ANY = re.compile(r"^([\w.]+)\s+IN\s*\(([^():{}]+)\)$", re.IGNORECASE)


def required_values(term: str) -> Optional[tuple[str, list[str]]]:
    """``(column, values)`` a row precondition requires the row to hold, or ``None``.

    One reading of a guard for everything that compares guards with anything,
    because two readings drift: the gate matched ``col=value`` alone, so
    ``getTasksToExecCommand_JEDI``'s ``jobStatus IN (activated,throttled)`` --
    a write that moves activated jobs on a command -- was not among the movers
    of ``activated`` anywhere, and nothing said so.

    The column comes back bare and lowered (``tab.jobStatus`` -> ``jobstatus``),
    which is how a subject's attribute is matched.  Values lose their quotes.

    **``None`` for everything that does not require a value**, and that
    includes a negation: ``status<>missing`` lands on a row holding almost
    anything, so it says which value the write refuses rather than which one it
    moves the row off.  A bind nobody settled, a null test, a comparison and a
    term spelled through an interpolation are ``None`` for the plainer reason
    that no value can be read off them.
    """
    text = term.strip()
    match = _REQUIRES_ONE.match(text)
    if match:
        return match.group(1).rsplit(".", 1)[-1].lower(), [match.group(3)]
    match = _REQUIRES_ANY.match(text)
    if match:
        values = [part.strip().strip("'") for part in match.group(2).split(",")]
        if values and all(value and ":" not in value for value in values):
            return match.group(1).rsplit(".", 1)[-1].lower(), values
    return None


#: What a read site files for an exclusion whose values the map cannot name --
#: ``NOT IN (SELECT ...)``, a hole, a bind nothing settles.
UNNAMED_EXCLUSION = "{}"


def admits_by_exclusion(site: "ReadSiteNode", subject: str, value: str) -> bool:
    """Whether *site* returns rows holding *value* by passing over other values.

    ``getQueuedPandaIDsWithTask_JEDI`` asks for ``jobStatus NOT IN (holding,
    running, transferring)``: it never names ``defined`` and picks up every
    defined job of the task.  It is not a reader of ``defined`` -- the map's
    readers name the value, and counting this one would make every value but
    three selected by it -- so it is answered beside the readers, not among them.

    True only when the statement says nothing else about the subject:

    * it excludes some value of the subject, and none of those is *value*;
    * none of them is :data:`UNNAMED_EXCLUSION` -- a ``NOT IN (SELECT ...)``
      may pass over *value* too, and "it is not excluded" would then be a
      confident wrong answer;
    * it does not select on the subject, by a value or by a key settled at run
      time (``keys``): ``jobStatus<>:a AND jobStatus=:b`` returns the rows
      ``:b`` names, which nothing here says is *value*.

    Not a claim that a row holding *value* comes back.  The rest of the
    ``WHERE`` still applies, and so does the table: ``jobsArchived4`` holds no
    ``defined`` job whatever its ``NOT IN`` passes over.
    """
    prefix = f"{subject}="
    passed_over = [pair[len(prefix):] for pair in site.excludes if pair.startswith(prefix)]
    if not passed_over or value in passed_over or UNNAMED_EXCLUSION in passed_over:
        return False
    if any(pair.startswith(prefix) for pair in site.selects):
        return False
    return subject not in site.keys


# How work arrives at a junction.  Declared with the field that carries it
# rather than in the recognizer that assigns it, because both halves of the map
# read them: the extraction to label an entry, and an investigation to decide
# whether a stalled value will come back on its own.
POLLED = "polled"
COMMAND = "command"
MESSAGE = "message"
REQUEST = "request"

#: Triggers that re-evaluate.  A subject only these can reach recovers by
#: itself, so waiting is a plan; a subject only the others can reach is
#: consumed once, and a missed one stays missed.
SELF_REPAIRING_TRIGGERS = frozenset({POLLED})


#: How control got in.  Three shapes, found three ways: a call is resolved by
#: method name, a dispatch is a constructed worker being started, and a door is
#: a facade method forwarding to a borrowed proxy.  Their ``arg_binding`` keys
#: come from different namespaces -- and a door's are not read at all -- so the
#: set is what makes each comparable only with its own kind.
ARRIVES_BY_CALL = "call"
ARRIVES_BY_DISPATCH = "dispatch"

#: Through a facade.  ``api/v1/job_api`` calls ``TaskBuffer.storeJobs``, which
#: calls ``proxy.insertNewJob`` -- the edge is real and the arguments are not
#: this entry's, since the door rewrites them.  Kept apart from ``call`` so
#: that "nothing was read here" is never compared against "nothing was passed".
ARRIVES_THROUGH_DOOR = "door"


class EntryPoint(BaseModel):
    """One way control reaches a junction, and what it hands over on the way.

    Plural on purpose.  ``getTasksToBeProcessed_JEDI`` is called by
    ``JobGenerator`` with ``minPriority`` and ``maxNumJobs`` and by the message
    processor without them, so the throttle guard cannot fire on the message
    path at all -- the set of reasons a task was not picked up differs by entry,
    which makes the entry part of the structure rather than context.
    """

    trigger: str = Field(
        ...,
        description=(
            "polled | command | message.  How work arrives, which decides "
            "whether missing it repairs itself: a loop re-evaluates, a command "
            "row and a broker message are each consumed once."
        ),
    )
    entry: str = Field(..., description="Module that carries the trigger.")
    via: Optional[str] = Field(
        default=None,
        description="Method through which the entry reaches this junction, if not its own.",
    )
    arg_binding: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "What this entry hands over, keyed by the name the callee's body "
            "reads it under -- the keyword for a call, the field for a "
            "constructed worker.  Comparable only within one ``reached_by``: "
            "the two are different namespaces and an empty set means "
            "'positional, not bound' on one side and 'handed nothing' on the "
            "other.  **One site's bindings, and ``sites`` says how many there "
            "were**: an entry is keyed on the door, so several constructions in "
            "one function fold into this row and the values here are the last "
            "one read."
        ),
    )
    sites: int = Field(
        default=1,
        description=(
            "How many places hand over this way.  The key is ``(trigger, entry, "
            "via, reached_by)`` because that is a property of the door, so "
            "``copyArchive.py::main`` building a ``Watcher`` eight times with "
            "four different ``sleepTime`` values is one entry -- and until this "
            "field the row presented the last one read as though it were the "
            "handover.  Above one means ``arg_binding`` is a sample: which site "
            "goes with which statement is a question about the statement, and "
            "the read side is where that is answered."
        ),
    )
    reached_by: str = Field(
        default=ARRIVES_BY_CALL,
        description=(
            "``call``, ``dispatch`` or ``door``.  A call is resolved by "
            "method name; a dispatch is a knight constructing a worker and "
            "starting it, which no name match reaches; a door is a facade "
            "method forwarding to a borrowed proxy, whose arguments are the "
            "door's rather than this entry's and are left unread.  Recorded "
            "because the three bind their arguments differently, and comparing "
            "one against another reports a difference in spelling -- or an "
            "unread list -- as a difference in what the path can do."
        ),
    )


class DispatchFanout(BaseModel):
    """The classes a run-time dispatch could have chosen, and how to tell.

    Not an attribution and never one.  P1-11 refused to say *which* spec class
    a run-time receiver is, because a single wrong answer invents a junction;
    this is the other shape -- "one of these three" -- which the map already
    trades in everywhere else.  The set is a candidate set and the run is
    settled by the log line beside it.

    Read from what the code declares rather than from a naming convention.
    The dispatch asks a config for a class and falls back to a concrete one it
    imports; that concrete class names the interface through its base, and the
    base's subclasses in the corpus are the alternatives.  Measured: the
    structural shape alone -- assign a call, then ``if x is None: x = y`` --
    matches 29 sites and most of them are ordinary defaults
    (``maxHS06sec``, ``coreCount``, ``newScanList``).  Requiring the fallback
    to be a *class the corpus declares* leaves 3, which are the three
    ``getPlugin`` sites.
    """

    at: Optional[int] = Field(default=None, description="Line of the dispatch.")
    selector: str = Field(
        default="", description="The call that asks for a class, as written."
    )
    default: str = Field(
        default="", description="The concrete class the source falls back to."
    )
    base: str = Field(
        default="",
        description=(
            "Its base, which is what names the interface.  Empty when the "
            "default declares none -- the fan-out is then that one class, "
            "which is a true answer and a narrow one."
        ),
    )
    candidates: list[str] = Field(
        default_factory=list,
        description="The base's subclasses in this corpus, the default included.",
    )
    announced_by: str = Field(
        default="",
        description=(
            "The literal text of the line that prints the chosen class, when "
            "the code prints one.  This is what turns a candidate set into an "
            "answer at use time, and it is the third leg the plan asked for: "
            "candidates at build, run-time attribute at use, log for proof."
        ),
    )


class JunctionNode(BaseNode):
    """A place where the code settles a subject's value.

    ``name`` is the semantic signature, which must survive refactoring: the
    same junction keeps its identity when its file, line, or enclosing module
    changes.  Positions live in ``anchor``.
    """

    node_type: NodeType = NodeType.JUNCTION_POINT
    map_id: str
    derived_from: str
    subject: str = Field(..., description="Qualified subject name this junction writes.")
    owner: str = Field(..., description="module::qualname that contains the write.")
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Log files the module holding this junction writes to, e.g. "
            "'panda-ContentsFeeder.log'.  More than one when the code runs in "
            "more than one process: the proxy mixins land in "
            "'panda-DBProxy.log' under the server and 'panda-JediDBProxy.log' "
            "under a knight, and which one is a runtime fact, so both are named."
            "  This is where the code *lives*, which is not always where a line "
            "about it firing appears -- see ``caller_log_files``."
        ),
    )
    caller_log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Log files belonging to the code that reaches this junction.  A "
            "separate field rather than more entries in ``log_files`` because "
            "it answers a different question, and merging them would repeat "
            "the mistake it exists to correct: a ``db_proxy_mods`` method "
            "declares no logger of its own, so ``log_files`` names the mixin's "
            "two proxy files while the diagnostic -- 'set task_status=' -- is "
            "written by the knight that called it.  Production confirms the "
            "split: of 33 files asked, that line is in exactly five -- "
            "ContentsFeeder, JobGenerator, PostProcessor, TaskCommando and "
            "TaskRefiner -- and in neither proxy file."
        ),
    )
    owns_logger: bool = Field(
        default=True,
        description=(
            "Whether the module holding this junction declares its own logger. "
            "False means ``log_files`` are the files of the classes that mix it "
            "in -- true for where its own output lands, since the SQL comment "
            "trace does appear there, but *not* a place a line about this "
            "junction firing can appear, because the code that writes such a "
            "line is the caller.  The difference decides whether an empty grep "
            "may be read as 'it did not fire': asking ``panda-DBProxy.log`` for "
            "``set task_status=`` returns nothing however often the junction "
            "runs, so an eliminator that did not know this would rule out every "
            "proxy candidate at once and confidently keep the wrong one."
        ),
    )
    attribution: str = Field(
        default="certain",
        description=(
            "How the subject's class was settled: ``certain`` (the code states "
            "the type), ``structural`` (only one class declares every "
            "attribute the code touches on the object), ``heuristic`` (the "
            "variable's name, narrowed by the module's imports), or "
            "``unresolved``.  A separate axis from ``Branch.tier`` on purpose "
            "-- tier is about whether the *outcome* is statically known, and a "
            "write can state its outcome as a literal while leaving the class "
            "it wrote to open.  Recorded so a guessed attribution is visible "
            "rather than indistinguishable from a stated one."
        ),
    )
    structural_subject: Optional[str] = Field(
        default=None,
        description=(
            "What the attributes touched on the object imply, derived "
            "independently of how ``subject`` was settled.  Kept even when it "
            "merely agrees, because agreement is the point: the declaration "
            "and the usage are two expressions of one fact, and comparing them "
            "is a gate that needs no production data."
        ),
    )
    branches: list[Branch] = Field(default_factory=list)
    entry_points: list[EntryPoint] = Field(
        default_factory=list,
        description=(
            "How this junction is reached.  Empty means nothing the map "
            "recognises starts it -- reported rather than defaulted, since "
            "assuming a loop would make the self-repair property unusable."
        ),
    )
    anchor: Optional[Anchor] = None
    calls: list[str] = Field(
        default_factory=list,
        description=(
            "What the owner consults, as ``module::method`` targets.  The one "
            "edge out of a junction that reaches the rows an arm decided on: "
            "``setScoutJobData_JEDI`` writes ``exhausted`` and "
            "``getScoutJobData_JEDI`` selects on finished jobs, with nothing "
            "but the call between them.  Qualified because a bare name is not "
            "an identity here and the reader joins on this -- which module a "
            "call lands in is settled at build time, where a name is followed "
            "only if it means one thing or the caller imports the module it "
            "names.  Recorded rather than joined at read time through the "
            "shared owner, because ``selected_by`` is per function and a "
            "method handling several commands reads one thing in one arm and "
            "writes another in another; treating that as a relation is the "
            "mistake this corpus has already charged for twice."
        ),
    )
    called_from: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line`` of each call placed at the owner, sorted -- and, "
            "where that call is made by a function that is itself called, "
            "``outer file:line -> inner file:line``, one hop further.  "
            "``activateJob`` is called only by ``TaskBuffer.activateJobs``, and "
            "what moves a job to ``activated`` is who calls that: the setupper, "
            "the activator, the dataset manager.  Placed by what the receiver "
            "is declared to be (``calls.Calls.callers``), not by name.  Every "
            "chain is listed, so a function found in none does not call the "
            "owner within these two hops; one further out is not listed."
        ),
    )
    joined_entities: list[str] = Field(
        default_factory=list,
        description=(
            "Kinds of row one of this owner's queries reads *in the same "
            "statement* as the rows it decides about.  The sound form of the "
            "join that is unsound at owner granularity: sharing a function "
            "proves nothing, but a single ``FROM`` list is the corpus stating "
            "the relation itself, so ``prepareTasksToBeFinished_JEDI`` "
            "selecting tasks against their datasets really does say which "
            "datasets that task waits on.  The difference is the whole point "
            "-- 113 junctions would gain an entity from co-residence in the "
            "function and 31 do from a shared statement."
        ),
    )
    dispatch: list[DispatchFanout] = Field(
        default_factory=list,
        description=(
            "Run-time class choices made inside this junction's class.  A "
            "property of the class rather than of the arm, the same scope "
            "``self.<field>`` has: ``AdderGen`` picks its plugin in "
            "``get_plugin_class`` and runs it from ``process_job_report``, "
            "which is where the arm is."
        ),
    )
    gloss_key: str = Field(
        default="",
        description=(
            "Hash of the enclosing function's text -- the key of the reading "
            "that explains it.  Computed at build time so the input a reader "
            "would be given is chosen by the map and not by whoever asks; the "
            "reading itself is filled in lazily.  Empty when the function "
            "could not be located in the snapshot."
        ),
    )

    def observable_log_files(self) -> list[str]:
        """Files where a line *about this junction firing* can appear.

        The caller's, plus its own only where its module declares a logger.  An
        inherited file is deliberately left out: it is a true statement about
        where the code's own output lands -- the SQL comment trace really is in
        ``panda-DBProxy.log`` -- and a false one about where a line saying the
        junction fired appears, because the code writing that line is the
        caller.  Production settles it: of thirty-three files asked,
        ``set task_status=`` is in exactly five, all of them callers, and in
        neither proxy file.

        A method on the node rather than a rule in one reader, because two
        readers need it and they would drift.  Deriving an investigation asks
        it to know where to grep; the gate that reports dead code paths asks it
        to know whether a junction has any surviving log at all, and answering
        that from ``log_files`` alone credits a proxy method with the liveness
        of the mixin that inherits it.
        """
        files = set(self.caller_log_files)
        if self.owns_logger:
            files.update(self.log_files)
        return sorted(files)

    @staticmethod
    def make_name(map_id: str, subject: str, signature: str) -> str:
        """Build the semantic signature used as the merge key."""
        return f"{map_id}:{subject}:{signature}"

    def content_hash(self) -> str:
        """Hash of the junction's *meaning*, used to key derived artefacts.

        Deliberately excludes the anchor.  A gloss cached against a file
        position would be regenerated every time an unrelated edit shifts the
        line numbers; keyed on content it survives until the logic itself
        changes.
        """
        payload = {
            "subject": self.subject,
            "branches": [
                {
                    "outcome": b.outcome,
                    "path_condition": b.path_condition,
                    "tags": b.tags,
                    "emits": [e.model_dump() for e in b.emits],
                }
                for b in self.branches
            ],
        }
        blob = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


#: The services whose processes write logs, by the package their code is under: the server's (its API and daemons)
#: and JEDI's (its master and knights).
SERVICE_SERVER = "server"
SERVICE_JEDI = "jedi"


class LogFileServices(BaseModel):
    """Which services' processes write one log file (:attr:`MapFragment.log_file_services`).

    A ``db_proxy_mods`` method's lines land in ``panda-DBProxy.log`` or ``panda-JediDBProxy.log``
    (:attr:`JunctionNode.log_files` names both): ``OraDBProxy`` opens ``DBProxy`` as ``_logger``, and
    ``JediDBProxy`` binds ``OraDBProxy._logger`` to its own logger when it is imported -- only JEDI's processes
    import it.  So the server's processes write ``panda-DBProxy.log`` and JEDI's ``panda-JediDBProxy.log``.  A file
    is written by a service's processes where the module declaring its logger is among the modules they import
    (:func:`~bamboo.codemap.panda.recognizers.logfile.import_reach`) and no module they import binds that logger
    again.
    """

    file: str = Field(description="The log file: ``panda-DBProxy.log``.")
    services: list[str] = Field(
        description=f"{SERVICE_SERVER!r} and / or {SERVICE_JEDI!r}, sorted; empty where neither imports the module."
    )
    declared_in: str = Field(description="The module declaring the logger, as the map spells a file.")
    rebound_by: list[str] = Field(
        default_factory=list,
        description=(
            "The modules binding that logger's name again from outside (``OraDBProxy._logger = logger``), sorted: "
            "a service importing one writes there instead."
        ),
    )


class PluginFactory(BaseModel):
    """One class whose objects load their plugins from a recorded configuration (:attr:`MapFragment.plugin_factories`).

    ``WatchDog.__init__`` hands ``FactoryBase.__init__`` ``jedi_config.watchdog.modConfig``, and the object's
    ``getImpl(vo, label, subType)`` returns the plugin that string names for them
    (:attr:`MapFragment.plugin_choices`).  The string is the deployment's, so a row is read only where the
    instance record holds it (:func:`~bamboo.codemap.calls.read_recorded`).
    """

    factory: str = Field(
        description=(
            "``<file>::<class>`` the factory object is: the class whose method hands the string to the factory "
            "base's ``__init__``, or the base itself where an object of it is built with the string."
        )
    )
    config: str = Field(description="``<file>::<name>`` of the recorded module name the string is read off.")
    sites: list[str] = Field(description="``file:line`` of each call handing the string to the factory base, sorted.")


class PluginChoice(BaseModel):
    """One plugin a recorded configuration names for a vo, a label and a sub type (:attr:`MapFragment.plugin_choices`).

    ``atlas:managed|test:pandajedi.jedidog.AtlasProdWatchDog:AtlasProdWatchDog`` is two rows, ``managed`` and
    ``test``, sub type ``any``.  A factory's lookup takes the vo's entry, else ``any``'s; in it the label's, else
    ``any``'s; in that the sub type's, else ``any``'s.  The factory sets the plugin's ``vo`` and
    ``prodSourceLabel`` to the row's when it makes it.  A factory loads only the rows whose vo and label are among
    those it was built for, or ``any`` / empty (:class:`ProcessItem` holds the processes' lists).
    """

    config: str = Field(description="``<file>::<name>`` of the recorded module name whose string names it.")
    vo: str
    label: str
    sub_type: str = Field(description="The sub type; ``any`` where the item names none.")
    plugin: str = Field(
        description="``<file>::<class>`` of the corpus, or the dotted path the string names where the corpus has none."
    )


class ProcessField(BaseModel):
    """One ``:``-separated field of a recorded process item (:class:`ProcessItem`)."""

    index: int
    name: str = Field(
        description=(
            "The name the loop binds ``items[index]`` to (``cloud``), or one call of it (``vos = "
            "parse_init_params(items[0])``); empty where it binds none."
        )
    )
    text: str = Field(
        description=(
            "The field as the record holds it.  ``JediMaster.convParams`` makes an empty field ``None``, one "
            "holding ``,`` a list, and one ``int()`` reads an ``int``."
        )
    )


class ProcessItem(BaseModel):
    """One item of a recorded ``procConfig`` list, as one loop of the code reads it (:attr:`MapFragment.process_items`).

    ``for itemStr in jedi_config.jobgen.procConfig.split(";")`` in ``JediMaster.start`` starts ``nProc`` processes of
    ``JobGenerator`` for each item ``atlas:managed|test:2:WORLD:180``, handing them the fields the loop names
    ``vo``, ``plabel``, ``nProc``, ``cloud`` and ``loop_cycle``.  Another loop may read the same list and start
    nothing: ``jedi_post_processor_msg_processor`` builds a factory per item of ``postprocessor``'s, so an item is
    one row per loop reading it, and :attr:`launches` says which loop starts processes.
    """

    config: str = Field(description="``<file>::<name>`` of the recorded module name whose list holds it.")
    item: int = Field(description="Its position in the list.")
    loop: str = Field(description="``file:line`` of the loop.")
    launches: str = Field(
        description="The dotted module the loop hands the launcher; empty where it names none -- it starts no process."
    )
    fields: list[ProcessField]


class LogSiteNode(BaseNode):
    """Where one function's diagnostics land, for a function that owns no junction.

    The map already answers this for a junction, and a junction is not who is
    asked.  Two thirds of the owners the map names as reading a value own no
    junction at all -- ``getPandaIDsWithTask_JEDI`` selects a task's jobs and
    settles nothing -- so ``_follow_up`` looks the reader up among the writers,
    misses, and says nothing about which log will show the query running.
    Measured on the installed corpus: 279 reader and writer owners, 94 of them
    junctions, and all 185 of the rest resolve to a file.

    **Only for owners that are not junctions.**  One fact in two places is how
    ``log_files`` came to answer both "where does this code live" and "whose
    log mentions it"; a reader checks junctions first and these second, so
    nothing is stored twice.  Since promotion marks subjects and drops none,
    every function writing a subject owns a junction: on pin k 328 rows became
    228, each owner of the 100 now a junction's, with the same ``log_files``.

    **Stored, not merely reported.**  ``DiagnosticTemplate`` and
    ``EnumerationWrite`` are built on every run, carry no label and reach
    nobody -- the database holds none of their rows.  An investigation reads
    this to decide where to grep, so it is a node.

    Scoped to the owners the map names.  Every function in a module with a
    resolvable logger could have a row, but a row for a function nothing in
    the map points at is vocabulary added before a reader asked for it.
    """

    node_type: NodeType = NodeType.LOG_SITE
    map_id: str
    derived_from: str
    owner: str = Field(
        ...,
        description=(
            "``module::function``, the same spelling a junction's ``owner`` "
            "and a subject's ``selected_by`` use, because that is what the "
            "reader joins on.  Also the node's ``name``: here the owner is the "
            "identity, there being nothing else to be."
        ),
    )
    triggers: list[str] = Field(
        default_factory=list,
        description=(
            "How this reader's module is started, from the same classification "
            "a junction's entry points carry.  Without it ``_follow_up`` falls "
            "back to the *writers'* triggers to answer whether anything will "
            "re-evaluate the row -- and for a value whose only re-evaluating "
            "reader is a daemon script that settles nothing, that turns "
            "``polled`` into ``command, request`` and sends the reader to ask "
            "whether a command arrived.  A cadence, not an entry point: a log "
            "site has no arm for an argument to be bound at."
        ),
    )
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Files this module's own output can reach, declared first and "
            "otherwise inherited through the classes that mix it in.  A list "
            "because the answer is genuinely two for a proxy method: the "
            "server's log when the server calls it and JEDI's when a knight "
            "does."
        ),
    )
    caller_log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Files belonging to the modules that reach this function.  For a "
            "proxy method this is where a line about the call actually appears "
            "-- the mixin declares no logger, and the knight that called it "
            "does."
        ),
    )
    owns_logger: bool = Field(
        default=False,
        description=(
            "Whether ``log_files`` is declared by this module or inherited.  A "
            "reader that cannot tell the two apart has no way to know that "
            "asking the proxy files for a caller's line always returns "
            "nothing, and would read that nothing as 'it never ran'."
        ),
    )

    def observable_log_files(self) -> list[str]:
        """Files where a line about this function running can appear.

        **Its own file counts here, and on a junction it does not.**  The two
        rules differ because the two nodes are asked about different lines.  A
        junction is asked where the line saying it *settled a value* appears,
        and for a proxy method that line is the knight's -- production settles
        it, ``set task_status=`` is in five files and neither proxy file is one
        of them.  A reader is asked where the line saying its *query ran*
        appears, and that one it writes itself: of the 53 owners here whose
        only file is inherited, 51 emit into it, up to ten calls apiece
        (``getScoutJobData_JEDI`` six, ``toEnableJumbo_JEDI`` eight).  Applying
        the junction's rule said "nothing about this can be seen anywhere"
        about code that logs on every line of its body.

        Both inherited candidates are named.  Which of the two a line landed in
        depends on which process ran the code, which is a run-time fact, and
        naming both is the true answer rather than an ambiguity to resolve.
        """
        return sorted(set(self.log_files) | set(self.caller_log_files))


class GuardRead(BaseModel):
    """A name a guard reads, and where a caller's value for it comes from."""

    name: str
    parameter: str = Field(
        default="",
        description=(
            "``<function>.<parameter>`` where *name* is a parameter of the function "
            "the guard is in, or of the function it is nested in; empty for a local."
        ),
    )
    at_site: str = Field(
        default="",
        description=(
            "``<function>.<parameter>`` of the read site's own function the value "
            "arrives through unchanged -- what a call site's constants or a printed "
            "run settle -- or empty where it does not: another expression is "
            "handed on the way, or a function on the way reassigns the name "
            "(``via`` says which).  Its :class:`ParameterFrom` says what each "
            "caller hands it, but a method's receiver's (``self``, read through "
            "its fields)."
        ),
    )
    via: list[str] = Field(
        default_factory=list,
        description=(
            "The hops from the guard's function out: ``construct_where_clause."
            "prod_source_label <- prodSourceLabel@2329``, ``build_where_clause: "
            "prodSourceLabel is getJobs's``; the last says why it stops where it "
            "stops short of the read site."
        ),
    )
    bound: list[str] = Field(
        default_factory=list,
        description=(
            "For a local, what assigns it: ``random.randrange(100)@839`` -- a value "
            "computed at run time, said rather than settled."
        ),
    )


class TermGuard(BaseModel):
    """One test a term's fragment is appended under."""

    kind: str = Field(
        ...,
        description=(
            "``if`` -- the test holds; ``else`` -- it does not (an ``else``, or an "
            "earlier branch of the ``elif`` chain a branch hangs from); ``loop`` / "
            "``except`` -- the loop body or the handler runs."
        ),
    )
    test: str = Field(
        ...,
        description=(
            "As the source writes it; ``not (<test>)`` for an ``else`` or a later "
            "``elif`` -- each earlier branch of a chain is its own entry; ``a loop "
            "at <line> runs`` / ``an except at <line> runs`` for those."
        ),
    )
    at: str = Field(..., description="``<file>:<line>`` of the ``if``, loop or handler.")
    function: str
    reads: list[GuardRead] = Field(default_factory=list)


class TermPlace(BaseModel):
    """One way a term gets into a statement: the fragment appending it and every test above it.

    A term whose text several fragments make -- ``jobStatus IN ('activated',
    'sent', 'starting')``, a template's words and a list one branch writes --
    is there where every one of them is, so it is under every test above any
    of them.  What a loop's passes write where the statement holds them as
    one repeated part is not among them: any number of passes holds the term.
    """

    fragment: str = Field(
        ...,
        description=(
            "``<file>:<line>`` of the statement that appends the text; of several, "
            "the one the most tests are above -- the one a branch chooses."
        ),
    )
    term: str = Field(
        default="",
        description=(
            "The term the entry enters the statement in -- one of the terms the "
            "``WHERE`` ``AND``\\ s together -- spelled as ``conditions`` spells it: "
            "``processingType=:processingType1 OR prodSourceLabel IN (...)`` for a "
            "pair one branch of an ``OR`` with another column holds; "
            "``status=:status`` for a pair ``conditions`` leaves to ``selects``.  "
            "Empty where the ``WHERE`` does not read term by term: not known, which "
            "is not the same as outside an ``OR``."
        ),
    )
    decides: Optional[bool] = Field(
        default=None,
        description=(
            "For a ``selects`` or ``excludes`` pair, whether ``term`` rules out every "
            "row the pair's field does -- for ``selects`` a row holding none of the "
            "subject's values, for ``excludes`` a row holding the value.  ``AND`` "
            "decides where one side does, ``OR`` where every branch does: "
            "``(modificationTime<:t AND jobStatus=:a) OR (stateChangeTime<:t AND "
            "jobStatus=:b)`` decides ``jobStatus``, ``processingType=:pt OR "
            "prodSourceLabel IN (...)`` decides neither column, and ``relocationFlag "
            "IS NULL OR relocationFlag<>:r`` decides ``relocationFlag``.  ``False`` "
            "is a pair the builds through this place only *allow*.  Read off the "
            "statement whatever ``term`` could be spelled as.  ``None`` for "
            "``conditions`` and ``order_by``, which are not pairs."
        ),
    )
    tests: list[TermGuard] = Field(
        default_factory=list,
        description=(
            "Outermost first, all of them holding: the ones between where the "
            "statement's text is used and the ``execute`` first, then each function "
            "the text passed through, out to in, ending in the fragment's own.  A "
            "guard above the ``execute`` holds for every build and is not here.  "
            "Of a term several fragments make, each one's, in the order they are "
            "in the statement, each test once."
        ),
    )


class AddedTerm(BaseModel):
    """A term a statement's fields hold on some builds of it only."""

    field: str = Field(..., description="``selects``, ``excludes``, ``conditions``, ``order_by`` or ``keys``.")
    term: str = Field(..., description="As that field spells it.")
    places: list[TermPlace] = Field(default_factory=list)
    unplaced: str = Field(
        default="",
        description=(
            "Why no place is given, when none is: the term is said rather than "
            "dropped.  ``no test chooses it`` -- the call runs statements whose "
            "difference no test above a fragment makes, such as a text passed "
            "through ``re.sub``; ``no build holds it`` -- every statement putting "
            "the value into its bind is on a branch the fragment naming the bind "
            "is not, so the pair is in the field and in no build the map can see; "
            "``the fragment appending it was not found``."
        ),
    )


class ConditionValue(BaseModel):
    """One value a term compares its column with, as far as the map settles it.

    A time is a *base* -- the clock -- plus an offset: ``modificationTime
    <:timeLimit`` with ``timeLimit = naive_utcnow() - timedelta(days=7)`` at
    the line that reaches the bind is the base ``naive_utcnow`` and
    ``-604800``.  Where the source does not settle the value here, ``needs``
    names the parameters the offset waits for -- a call's record fills them --
    or ``said`` gives the expression, as :attr:`GuardRead.bound` does.
    """

    kind: str = Field(
        ...,
        description=(
            "``bind`` -- the value a bind is filled with; ``constant`` -- one the "
            "statement writes; ``column`` -- another column of the row; ``clock`` "
            "-- the database's own clock, ``CURRENT_DATE-3``; ``other``."
        ),
    )
    text: str = Field(..., description="This side as the statement spells it: ``:timeLimit``, ``CURRENT_DATE-3``.")
    base: str = Field(
        default="",
        description=(
            "What the offset is added to: a clock -- the database's "
            "(``CURRENT_DATE``, ``SYSDATE``, ``CURRENT_TIMESTAMP``, "
            "``SYSTIMESTAMP``) or Python's, named by what the call resolves to "
            "through the module's imports (``naive_utcnow``, ``datetime.utcnow``, "
            "``datetime.now``, ``datetime.now(utc)``) -- or "
            "``<function>.<parameter>``, a value the call hands in.  Empty for a "
            "plain constant.  A call reading any other clock is ``said``.  Clocks "
            "are named, not equated: PanDA's Oracle session runs in UTC "
            "(``WrappedCursor.initialize``), ``SYSDATE`` in the database host's "
            "zone, ``datetime.now`` in the server's."
        ),
    )
    offset_seconds: Optional[float] = Field(
        default=None,
        description=(
            "Added to ``base``: seconds for a time, the amount itself for a "
            "number handed in as a parameter.  ``None`` where it is not settled."
        ),
    )
    constant: str = Field(
        default="",
        description="A settled value with no base, spelled as ``selects`` spells values: ``800``, ``activated``, ``None``.",
    )
    scale_seconds: Optional[float] = Field(
        default=None,
        description=(
            "Seconds per unit of the one value an amount waits for, where the amount is that value times this "
            "and nothing settled beside it: a bind amount the statement adds to a database clock -- "
            "``CURRENT_DATE-:days`` is ``-86400`` times the bind's value -- or Python's clock less a ``timedelta`` "
            "of a parameter -- ``naive_utcnow() - datetime.timedelta(minutes=timeLimit)`` is ``-60`` times "
            "``timeLimit`` (``needs``) -- or of one expression the map does not settle, the amount itself: "
            "``naive_utcnow() - datetime.timedelta(hours=workflow_timeout_map['analysis'])`` is ``-3600`` times "
            "it, with *base* ``naive_utcnow`` and the whole in ``said``.  ``None`` for any other amount: "
            "``2 * timeLimit`` minutes of a parameter, an hour beside it, or two amounts."
        ),
    )
    subject: str = Field(default="", description="A ``column`` side's subject, spelled as ``ConditionNode.subject``.")
    needs: list[str] = Field(
        default_factory=list,
        description="``<function>.<parameter>`` for each value the offset waits for: ``lockJobOutputReport.time_limit``.",
    )
    need_owners: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "For each of *needs*, the owner (``file::function``) of the :class:`ParameterFrom` its parameter is read "
            "in: the function the value was read in, or one enclosing it -- a call reading's, the outermost function "
            "of its route (:class:`CallReading`).  The bare name is not enough: TaskBuffer's ``lockJobOutputReport`` "
            "wraps the proxy's.  A need whose function is not found has no entry."
        ),
    )
    said: str = Field(
        default="",
        description=(
            "``<expression>@<line>`` where the source does not settle the value: "
            "a configuration lookup, several writes reaching the bind, a bind "
            "nothing in the map fills.  With a *base* and *scale_seconds*, the "
            "clock less a duration of one value it does not settle."
        ),
    )
    rows: Optional[RowsTerm] = Field(
        default=None,
        description="An ``other`` value one subquery gives: ``(SELECT MAX(fileID) FROM ...)``, its ``op`` ``value``.",
    )
    columns: list[str] = Field(
        default_factory=list,
        description=(
            "An ``other`` value made only of the row's columns, numbers and "
            "``+ - * /``: each column's subject, spelled as ``subject`` is -- "
            "``nFilesFinished+nFilesFailed``.  The expression is not evaluated."
        ),
    )


class ConditionNode(BaseModel):
    """One node of a condition read as a tree: :attr:`ReadSiteNode.condition_trees`."""

    node: str = Field(
        ...,
        description=(
            "``any`` -- holds where one of ``items`` does; ``all`` -- where every "
            "one does; or a term: ``compare`` (``< <= > >=``), ``equal`` (``=``, "
            "``IN``), ``unequal`` (``<>``, ``NOT IN``), ``null``, ``not_null``, "
            "``other`` -- what does not read as one column tested against values "
            "(an expression on the left, a ``NOT EXISTS``), kept so that the "
            "entry is never read as decided without it."
        ),
    )
    items: list["ConditionNode"] = Field(default_factory=list)
    text: str = Field(default="", description="A term as the statement writes it.")
    subject: str = Field(
        default="",
        description=(
            "The column the term tests, as ``selects`` spells subjects: "
            "``JobSpec.modificationTime``, or ``jobs_StatusLog.modificationTime`` "
            "for a table no spec holds -- the alias never: a joined row is not "
            "the job's."
        ),
    )
    op: str = Field(
        default="",
        description=(
            "``<``, ``<=``, ``>``, ``>=`` with the column on the left (turned "
            "round where the statement writes ``:t > col``), ``=``/``IN``, "
            "``<>``/``NOT IN``."
        ),
    )
    values: list[ConditionValue] = Field(
        default_factory=list,
        description=(
            "What the column is compared with: each value a run can use, so a "
            "bind filled differently on two paths is two, and an ``IN`` list "
            "one per member and value."
        ),
    )
    settled: bool = Field(
        default=False,
        description="Every bind of the term is filled with a value the map settles, and nothing in it is ``other``.",
    )
    rows: Optional[RowsTerm] = Field(
        default=None,
        description=(
            "An ``other`` term that asks about rows other than the statement's "
            "own -- ``EXISTS``, ``NOT EXISTS``, ``IN (SELECT ...)``, ``NOT IN "
            "(SELECT ...)`` -- as its subquery says it.  The term stays "
            "``other``: this says what it asks, not whether it holds."
        ),
    )


class RowsTerm(BaseModel):
    """What a term asks of rows other than the statement's own, as its subquery says it: :attr:`ConditionNode.rows`.

    ``NOT EXISTS (SELECT 1 FROM JEDI_Datasets tabD WHERE tabD.jediTaskID=tabT.jediTaskID AND masterID IS NULL AND
    ...)`` is the datasets of the row's task (``correlated``) and what one of them must meet to stop the row
    (``tree``).
    """

    op: str = Field(
        ...,
        description="``EXISTS``, ``NOT EXISTS``, ``IN``, ``NOT IN``, or ``value`` for the one value a comparison reads.",
    )
    tables: list[str] = Field(default_factory=list, description="The subquery's own tables, as ``ReadSiteNode.tables`` spells them.")
    correlated: list[str] = Field(
        default_factory=list,
        description=(
            "``<inner subject>=<outer subject>`` for each column of the subquery "
            "its ``WHERE`` equates with one of a statement outside it: "
            "``JediDatasetSpec.jediTaskID=JediTaskSpec.jediTaskID``."
        ),
    )
    subject: str = Field(default="", description="``IN``/``NOT IN``: the subject of the column outside that is looked for.")
    selected: str = Field(
        default="",
        description="The subject of the column the subquery selects, or that its selected aggregate is of.",
    )
    tree: Optional[ConditionNode] = Field(
        default=None,
        description=(
            "The subquery's ``WHERE`` without the correlation, read as a "
            "statement's own clause is, its binds settled by the same run: "
            "what a row of ``tables`` must meet to count.  ``None`` where the "
            "clause does not read; an ``all`` of nothing where it asks nothing more."
        ),
    )


class ConditionReading(BaseModel):
    """One ``conditions`` entry, or ``added_under`` conditions term, and its tree."""

    entry: str = Field(..., description="The entry exactly as ``conditions`` or ``added_under`` spells it.")
    tree: ConditionNode


class TimedBy(BaseModel):
    """A print a reader takes a statement's run time from (:mod:`bamboo.codemap.panda.timing`).

    ``reactivatePendingTasks_JEDI`` prints ``start`` at 4663 and selects at 4695: every way to the ``execute`` passes
    the print, and between them the statement's text and map are built, the clock is read, the transaction begins.
    The line's time is the select's start, give or take what *between* names (a driver's ``begin`` may wait on the
    database); the select's own run prints nothing.
    """

    line: int = Field(..., description="The print statement's line: :attr:`PrintStatement.line` of the function's prints.")
    where: str = Field(
        ...,
        description="``before`` the ``execute`` (every way to it passes the print) or ``after`` the fetch (every way on from it).",
    )
    between: list[str] = Field(
        default_factory=list,
        description=(
            "The calls on a way between them a reader may weigh, as spelled: ``self.conn.begin`` (the driver starts a "
            "transaction; no statement runs), ``naive_utcnow``, ``datetime.timedelta``, another print.  Builtins and "
            "text or container methods are not named."
        ),
    )


class PrintedBy(BaseModel):
    """A logging call that prints this statement's text and the bind map it runs with.

    ``getJobs`` logs ``sqlP + comment + str(getValMap)`` the line before it
    executes ``sqlP + comment`` with ``getValMap``: the record is the
    statement that ran, then its binds.  Said only where that holds -- the
    print's text is the executed text (or it less the trailing comment), its
    map is the executed map, and neither is rebound between the two -- so a
    reader never takes another statement's print for this one's.
    """

    line: int = Field(..., description="The logging statement's line: :attr:`PrintStatement.line` of the function's prints.")
    where: str = Field(..., description="``before`` or ``after`` the ``execute``.")
    text: str = Field(
        ...,
        description="``whole`` -- the executed text; ``without comment`` -- it less the trailing ``/* ... */`` comment.",
    )
    lead: str = Field(
        default="",
        description=(
            "What the message writes just before the statement: ``running sql: ``.  "
            "The statement starts at its first occurrence -- :func:`sqltext.cut`."
        ),
    )
    gap: str = Field(default="", description="What the message writes between the statement and the map: ``\" \"``, ``\" var:\"``.")


class OrderHole(BaseModel):
    """A blanked item of an ``ORDER BY`` -- one the source builds at run time -- and what builds it.

    ``getJobs`` sorts by ``(CASE {} ELSE {} END)``: ``getCriteriaForGlobalShares``
    joins one ``WHEN gshare=:leave{i} THEN {i}`` per share, in the order
    ``get_sorted_leaves()`` returns them.  Which column the ranking is over
    is in the source; the ranking itself is not.
    """

    order: str = Field(..., description="The ``order_by`` entry, as that field spells it.")
    item: int = Field(..., description="The blanked item's place in the list, from 0 -- :func:`sqltext.order_items`.")
    subjects: list[str] = Field(
        default_factory=list,
        description="The columns the item ranks by, as ``selects`` spells subjects: ``JobSpec.gshare``.",
    )
    templates: list[str] = Field(
        default_factory=list,
        description=(
            "What fills the hole, once per member, with its own holes blanked: "
            "``WHEN gshare=:leave{} THEN {}``, and ``... THEN 0`` for the share "
            "the source puts first."
        ),
    )
    computed_at: str = Field(
        default="",
        description=(
            "Where the members, and so the ranking, come from at run time: the "
            "loop building them and what it walks -- ``entity_module.py:874 "
            "for leave in sorted_leaves (sorted_leaves = self.get_sorted_leaves()@867)``."
        ),
    )


class OpenCrossing(BaseModel):
    """A call on the way a statement's rows are carried, or back, that the corpus's calls cannot place: a hole of the reach record.

    Named as the record names the hole -- the function's ``owner`` in
    ``reach_graph``, the ``line`` and the ``callee`` -- so the why is read
    there: ``taskSpec.setErrDiag(...)`` in ``ContentsFeeder.feed_contents_to_tasks``,
    whose ``taskSpec`` is unpacked from a call's result and declared nowhere;
    ``self.tbif.insert_step_task(...)`` in ``PandaTaskStepHandler.submit_target``,
    which may be a caller ``insert_step_task``'s rows go back to, its receiver
    declared ``Any``.
    """

    owner: str = Field(..., description="The ``reach_graph`` row holding the call: ``file::Class.method``.")
    line: int
    callee: str = Field(..., description="As :attr:`ReachHole.callee` spells it.")


class JoinPair(BaseModel):
    """A column of one source of a statement compared equal with a column of another (:func:`sqltext.equalities`):
    how two tables meet in it -- ``tabD.jediTaskID=tabT.jediTaskID``.  Sides sorted by *a* / *b*.  A composite key is
    the pairs of one statement sharing one (*a_source*, *b_source*) and one pair of tables (*a*'s and *b*'s): two
    aliases of one table joined to another twice are two keys, and so are one pair of aliases over other tables in
    another text or arm (``getUserJobMetadata``'s ``j`` / ``m``, ``jobsArchived4`` with ``metatable`` and
    ``jobsArchived`` with ``metatable_arch``; a ``UNION``'s arms).  The pairs of a line's texts and arms are one list,
    so two arms joining the same two tables under the same aliases by other columns would read as one key: none on
    pin k."""

    a: str = Field(..., description="``table.column``, lowered: ``jedi_datasets.jeditaskid``.")
    b: str
    a_source: str = Field(
        ..., description="The source *a* is read from as the statement names it -- its alias, or the table -- lowered."
    )
    b_source: str
    a_attr: str = Field(default="", description="*a* as a subject where its table's spec class has it, else empty.")
    b_attr: str = ""


class RouteRun(BaseModel):
    """A run whose mark key holds a route key's value at the route's call (:attr:`RouteKey.runs`)."""

    owner: str = Field(description="The function holding the run, as :attr:`FunctionPrintsNode.owner`.")
    run: int = Field(description="The run's :attr:`RunStart.line`.")
    key: int = Field(description="The key's place in :attr:`RunStart.key`.")


class RouteKey(BaseModel):
    """What one route of calls hands for a term picking the statement's rows by one of its function's parameters
    (:attr:`CallReading.keys`): the value at the route's last call, where the values are written down."""

    column: str = Field(description="The column the term picks the rows by, as the class's attribute: ``DatasetSpec.name``.")
    expression: str = Field(
        default="",
        description=(
            "What the route's last call hands for it, as written: ``destination_data_block`` for ``Closer.run``'s "
            "``queryDatasetWithMap({\"name\": destination_data_block})`` at closer.py:185.  Empty where *unread*."
        ),
    )
    element: bool = Field(
        default=False,
        description="The term is filled by one element of *expression*, not by it (:attr:`RowKeyTie.element`).",
    )
    unread: str = Field(default="", description="Why *expression* is not said: one of :data:`ROUTE_KEY_UNREAD`.")
    at: str = Field(
        default="",
        description=(
            "``file:line`` of the call holding the value the term is filled from, whose ways *sources* are: the "
            "route's last call where *expression* is said; where a call of the route hands no parameter of its "
            "caller alone (:data:`ROUTE_KEY_NO_HOP`), that call -- the value is written there, not at the route's "
            "end.  Empty where neither is read."
        ),
    )
    steps: list[str] = Field(
        default_factory=list,
        description=(
            "What of the value at *at* fills the term: ``['[*]']`` where one element does, an item's key "
            "(``[\"['name']\"]``) where a mapping's value at the key does; empty where the value whole does."
        ),
    )
    sources: list[HeldSource] = Field(
        default_factory=list,
        description=(
            "The ways of the value at *at*, as a ParameterFrom's sources are read: ``destination_data_block`` at "
            "closer.py:185, a loop's target over ``self.destination_data_blocks``, ends at that field with the step "
            "``[*]`` -- its FieldFrom's bindings read on.  Where a call hands no parameter of its caller alone, what "
            "that call hands, read in its function."
        ),
    )
    stops: list[KeyStop] = Field(default_factory=list, description="Each way of the value at *at* not read to its end.")
    runs: list[RouteRun] = Field(
        default_factory=list,
        description=(
            "Each run bound in the function holding *at* whose binding leads to the call there, a key of which is "
            "*expression* as the mark spells it, nothing on a way between changing it -- the root bound again, the "
            "chain or a part of it written, a setter of an attribute of it called on the root or handed it "
            "(:class:`bamboo.codemap.setters.Setters`), a part of it handed to a call that may set the attribute "
            "next in the chain: Activator.run's run at 65, key 1 ``self.dataset.name``, for activator.py:70's route "
            "into updateInFilesReturnPandaIDs.  A setter is read one level down: one reached through a second call "
            "is not read.  A run bound anew each turn counts only for a call in that loop's body; an object's run "
            "(bound in ``__init__``) is not read here (:func:`bamboo.codemap.panda.heldfrom.route_runs`)."
        ),
    )


#: Why a :class:`RouteKey` says no value.
ROUTE_KEY_NO_HOP = "a call of the route hands no parameter of its caller alone"
ROUTE_KEY_CALL_UNREAD = "the route's last call is not read"
ROUTE_KEY_NOT_HANDED = "the route's last call hands no value for it"
ROUTE_KEY_NO_ELEMENT = "the value handed is no list of one, and its element is not the last step"
ROUTE_KEY_NO_ITEM = "the mapping handed is no dict display holding the key"
ROUTE_KEY_UNREAD = (
    ROUTE_KEY_NO_HOP,
    ROUTE_KEY_CALL_UNREAD,
    ROUTE_KEY_NOT_HANDED,
    ROUTE_KEY_NO_ELEMENT,
    ROUTE_KEY_NO_ITEM,
)


class CallReading(BaseModel):
    """What one statement reads when one route of calls runs it: :attr:`ReadSiteNode.call_readings`.

    A route is the call into the statement's function and, outward, each
    call that hands it its caller's own parameter unchanged, ending where the
    values are written down.  Read the way the statement's own fields are
    read, with what the route fixes: the constants that decide which
    fragments and binds run, the values it hands the parameters -- a list,
    a time limit -- and a callee's default where the route's call does not
    pass the argument.  A parameter of the route's outermost function is not
    fixed: its callers are not asked, and the value stays ``needs``.
    """

    chain: list[str] = Field(..., description="``file:line`` of each call of the route, the call into the statement's function first.")
    constants: dict[str, str] = Field(
        default_factory=dict,
        description="The constants the route hands the parameters the function tests, as Python spells them -- what names the call.",
    )
    stamped: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "For a parameter the function tests that the route hands an attribute a factory stamped on the object "
            "it starts in (``self.prodSourceLabel`` in ``AtlasProdWatchDog``), the values it may hold, sorted -- "
            "one of them on each run.  The route is read once per value, as a constant, and the readings joined: "
            "what any of them selects, what each of them restricts or refuses, the conditions all of them require.  "
            "Empty where no tested parameter is handed one."
        ),
    )
    not_run: bool = Field(default=False, description="The route's constants rule the statement out: it never runs on this route.")
    ruled_out_at: str = Field(
        default="",
        description=(
            "``file:line`` of the first call of *chain* its own function never makes on this route: the constants the "
            "calls after it hand rule it out there (an ``if`` holding it, an ``if`` before it that leaves) -- "
            "``TaskBuffer.storeJobs``' 455 under ``if not bulk_job_insert:``, ``JobGenerator`` 845 handing ``True``.  "
            "The route never runs at all; *not_run* is set and the reading carries no fields.  Empty where every call "
            "of the route may run."
        ),
    )
    open: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line -- reason`` for each call of the route placed open, in "
            "``chain``'s order: it lands where the route goes, or somewhere this "
            "reading cannot name -- ``self.taskBufferIF.X(...)`` where the "
            "interface forwards -- so the route may not run the statement.  "
            "Empty where every call of the route is placed closed."
        ),
    )
    as_statement: bool = Field(
        default=False,
        description=(
            "The route's fields, read in full, are the statement's own -- each "
            "field below compared, none copied.  Every route reading as the "
            "statement does carries no fields of its own."
        ),
    )
    tables: list[str] = Field(default_factory=list)
    selects: list[str] = Field(default_factory=list)
    excludes: list[str] = Field(default_factory=list)
    consults: list[str] = Field(default_factory=list)
    refuses: list[str] = Field(default_factory=list)
    restricts: list[str] = Field(default_factory=list)
    condition_trees: list[ConditionReading] = Field(
        default_factory=list,
        description="The conditions every build of the route requires, as trees with the route's values in them.",
    )
    keys: list[RouteKey] = Field(
        default_factory=list,
        description=(
            "For each term picking the statement's rows by a parameter of its function (or its item, or an element "
            "of it), what the route's last call hands for it -- a reader holding an object filled from these rows "
            "by a way through that call takes the key from here.  Empty for a statement with no such term, and on a "
            "route the statement never runs on (*not_run*)."
        ),
    )


#: :class:`CallReading`'s fields that say which route, not what it reads.
CALL_READING_ROUTE = frozenset({"chain", "constants", "stamped", "not_run", "ruled_out_at", "as_statement", "open", "keys"})

#: :attr:`ReadSiteNode.result`: rows of the statement's tables, values computed from them, or the one and the other.
RESULT_ROWS = "rows"
RESULT_AGGREGATE = "aggregate"
RESULT_VARIES = "varies"


#: :attr:`BornTerm.holds`: how a term holds on the row an ``INSERT`` makes.
BORN_WRITTEN = "written"
BORN_DEFAULT = "default"
BORN_AFTER = "after"
BORN_UNTIL = "until"
BORN_OPEN = "open"
BORN_NOT = "not"
BORN_UNDECIDED = "undecided"


class BornTerm(BaseModel):
    """One term of a statement read on the new row an ``INSERT`` makes (:attr:`Waker.born`)."""

    term: str = Field(description="The term as the statement writes it: ``lockedBy IS NULL``.")
    subject: str = Field(description="The column it tests, as :attr:`ConditionNode.subject` spells it.")
    holds: str = Field(
        description=(
            "``written`` -- by the value the ``INSERT`` writes there, a literal; ``default`` -- by the column's DDL "
            "default, the ``INSERT`` not naming it (``NULL`` where the DDL gives none); ``after`` / ``until`` -- the "
            "column stamped with the clock the term's value counts from, compared with that clock less an offset: "
            "it holds once the offset has passed since the stamp, or until it has; ``open`` -- the column takes a "
            "parameter or an expression, and the row's own value decides.  In an entry ``added`` on some routes "
            "only, also ``not`` -- the new row fails it -- and ``undecided``."
        )
    )
    value: str = Field(
        default="",
        description=(
            "The new row's value as spelled: the literal, the default (``NULL``), the clock (``naive_utcnow``); the "
            "parameter or expression where ``open``."
        ),
    )
    offset_seconds: Optional[float] = Field(
        default=None, description="``after`` / ``until``: the term's value's offset from the clock, where settled."
    )
    scale_seconds: Optional[float] = Field(
        default=None,
        description="``after`` / ``until``: seconds per unit of the one value the offset waits for (``needs``).",
    )
    needs: list[str] = Field(
        default_factory=list,
        description="``after`` / ``until``: ``<function>.<parameter>`` the offset waits for: ``listJobOutputReport.grace_period``.",
    )
    need_owners: dict[str, str] = Field(
        default_factory=dict,
        description="Each need's ParameterFrom owner, as the term's value says it (:attr:`ConditionValue.need_owners`).",
    )
    added: bool = Field(
        default=False, description="In an entry the statement adds under a test, on the routes that add it only."
    )


class Waker(BaseModel):
    """A branch whose write can make a row a statement selects meet one of its terms on another column.

    :attr:`ReadSiteNode.wakers`; :mod:`bamboo.codemap.panda.wakers` says how they are found and what is not read.
    """

    pairs: list[str] = Field(
        description=(
            "The statement's ``selects`` pairs a row at which is asked the term: those whose subject every term of "
            "some conjunction holding it can hold the value in -- ``JediTaskSpec.status=defined`` for "
            "``tabD.status IN (...)`` in ``tabT.status=:ts_defined AND tabD.status IN (...)``, not ``=ready``.  "
            "Sorted."
        )
    )
    term: str = Field(
        description=(
            "The term as the statement writes it: ``tabD.status IN (:dsStatus___in)``; a plain conjunct, which only "
            ":attr:`ReadSiteNode.restricts` holds, as its pair: ``JediDatasetSpec.state=mutable``."
        )
    )
    subject: str = Field(description="The subject the term tests, and the branch writes.")
    value: str = Field(description="The value the term asks and the branch can write.")
    owner: str = Field(description="The junction's owner, ``module::function``; an insert's function, spelled so.")
    line: int = Field(description="The branch's line; an insert's, each line it runs from.")
    stated: bool = Field(
        description=(
            "The branch's outcome is the value, else a run-time value its own frames do not rule out; an insert "
            "writes the value, as a literal or on ``routes``, else on routes whose constant is not known."
        )
    )
    kind: str = Field(
        default="branch",
        description=(
            "``branch`` -- a junction's branch writes the value; ``insert`` -- a reach record's ``INSERT`` gives a new "
            "row the value (:attr:`ReachNode.writes`): sendCommandTaskPanda's 4038, the commands 4339 selects; "
            "``born`` -- an ``INSERT`` makes a row the statement's terms take, every one of a conjunction holding on "
            "the new row or left to its own values (:attr:`born`): updateWorkers' 1016 a job output report "
            "listJobOutputReport's 2401 takes once its grace has passed."
        ),
    )
    routes: list[list[str]] = Field(
        default_factory=list,
        description=(
            "An insert's routes into its function (``file:line`` of each call, the call into it first): where its "
            "column takes a parameter, those handing the value -- or, not stated, handing a constant not known --; "
            "where it writes a literal, every one, the literal written on each (insertTaskParamsPanda's ``incexec``, "
            "from the API's resubmission); empty for a branch, and where none is placed (*routes_none*)."
        ),
    )
    routes_none: str = Field(
        default="",
        description=(
            "An insert's with no route: why -- the reasons the corpus's calls into its function may be missing "
            "(:meth:`~bamboo.codemap.calls.Calls.routes`' stops), ``no call placed at it``, or ``its function not "
            "read`` -- so a reader tells a function no caller is placed at from one not read.  Empty otherwise."
        ),
    )
    keyed_by: list[str] = Field(
        default_factory=list,
        description=(
            "The :class:`ReadSiteNode` names whose rows fill a key of the write holding the branch "
            "(:attr:`KeyFrom.sources` of kind ``rows``), sorted: restartTasksForContentsUpdate_JEDI's 1844 is "
            "keyed by its 1830's rows.  For an insert, those its other parameter columns are carried from on its "
            "routes: 4038's ``COMM_TASK`` from getAchievedTasks_JEDI's 3297 on the route through TypicalWatchDogBase -- "
            "and, where no walk of rows names one on a route, those its parameter's ParameterFroms read back through "
            "the callers: a field of an object a row read filled names that row's statement (*keyed_stops* says why "
            "none)."
        ),
    )
    keyed_stops: list[str] = Field(
        default_factory=list,
        description=(
            "An insert's: on a route whose key column's parameter no walk of rows names a statement for, each way "
            "its ParameterFroms read back through the callers that ends before rows, and why -- the function and "
            "parameter, and the stop (``cancel_target's step_spec: no_caller``, its call through a plugin not "
            "placed) -- so a reader tells a way not keyed from one not read, beside the rows the route's other ways "
            "name.  Sorted; empty where every way is read to rows."
        ),
    )
    keyed_fields: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "Of *keyed_by*, each statement a way reached through a field of an object its row filled, with that "
            "field: the object's class and the steps taken of it on the way to the key -- sendCommandTaskPanda's "
            "``jediTaskID`` from cancel_target's ``int(step_spec.target_id)`` is ``WFStepSpec.target_id`` of "
            "get_workflow_step@93's row.  Not a statement whose rows are the key directly."
        ),
    )
    keyed_at: list[str] = Field(
        default_factory=list,
        description=(
            "The ``pairs`` one of ``keyed_by`` other than this statement selects as well, sorted: the write is "
            "handed rows at the value a reader asks about -- 1830 selects ``JediTaskSpec.status=defined``, so 1844 "
            "wakes the tasks 130 would take at ``defined``.  Not this statement: a write its own rows key is its "
            "mover's, on rows it took."
        ),
    )
    born: list[BornTerm] = Field(
        default_factory=list,
        description=(
            "A ``born`` waker's terms on the new row: the conjunction it meets, then the entries added on some routes "
            "(``added``).  Its ``term`` is the conjunction, ``subject`` the table, ``value`` empty, ``stated`` that no "
            "term is ``open``, ``routes`` every route into the ``INSERT``'s function."
        ),
    )


#: :attr:`RowFall.kept`: the way of the ``if`` the hand-on is in.
FALL_BODY = "body"
FALL_ELSE = "orelse"


class RowFall(BaseModel):
    """An ``if`` of a statement's row loop on the way to a hand-on -- the row, or a row a later statement of the
    function names by it (:attr:`KeySource.name` of a ``rows`` source), put into what the function returns -- whose
    other way puts nothing there: a row taking it ends its turn without being handed on (:attr:`ReadSiteNode.falls`).

    ``getTasksToBeFinished_JEDI`` puts ``taskSpec``, packed from the rows of the statement at 1699 its loop names by
    the row of 1644, into ``retTasks`` at 1704 and returns ``retTasks``.  ``if nRows == 1:`` at 1695 has no
    ``else``: a task the lock statement changed no row of goes on to the next row, printing nothing.
    """

    line: int = Field(description="The ``if``'s line: the exit's ``fall@<line>``.")
    kept: str = Field(description=f"{FALL_BODY!r} or {FALL_ELSE!r}: the way the hand-on is in.")
    lines: list[int] = Field(
        default_factory=list,
        description="``[first, last]`` of the other way; empty where there is none (no ``else``): nothing runs.",
    )
    writes: list[str] = Field(
        default_factory=list,
        description=(
            "``<subject>@<line>`` for each junction branch of the owner written on the other way, sorted: the "
            "scouted task's ``JediTaskSpec.status@1673``.  What the row's turn did instead of handing it on."
        ),
    )


class HandOnPrint(BaseModel):
    """A print every way through a hand-on passes in the same turn of the row loop (:attr:`HandOn.sure_prints`)."""

    line: int = Field(description="The print's line: a statement of the owner's :class:`FunctionPrintsNode`.")
    holes: list[str] = Field(
        default_factory=list,
        description=(
            "Its holes holding what the hand-on keys the row by -- the subscript's key of a ``map[key] = value`` put, "
            "else the value put -- spelled so, with nothing binding it between the two in the turn, as "
            ":attr:`SkeletonHole.expression` spells them: ``jediTaskID`` of ``got jediTaskID={jediTaskID} ...``."
        ),
    )


class RowLoop(BaseModel):
    """One loop over a read site's rows (:attr:`ReadSiteNode.row_loops`): over a name they land in, the cursor, or a
    list a loop over them copies each row into.

    ``getTasksToBeFinished_JEDI``'s statement at 1644 copies its rows into ``taskStatList`` at 1649 and works them
    through in ``for ... in taskStatList`` at 1654, printing per row there; ``copyArchive.py::main``'s at 871 copies
    each ``PandaID`` into ``jobs`` at 878 and walks ``jobs`` by slices of 100 in a ``while`` at 884.
    """

    lines: list[int] = Field(description="``[first, last]`` of the loop.")
    over: str = Field(
        default="",
        description="The name its header reads that holds the rows or a copy of them; empty for a loop over the cursor.",
    )
    copy_of: int = Field(
        default=0,
        description="Where it walks a copy: the line of the put filling the copy in an earlier row loop.  0 for the rows.",
    )
    each_row: bool = Field(
        default=False,
        description=(
            "Whether each turn takes one row and every row has a turn: a ``for`` whose iterable is the cursor, a name "
            "the rows land in, or a copy every row is put into -- by a row loop taking each row, on every way through "
            "its turn, the copy bound again nowhere and changed in place nowhere between.  False for a walk by index "
            "or slices (``while i < len(jobs)``), a ``for`` over anything else, and a copy some rows skip: a reader "
            "may take a print in the body of a loop with it as printed once per row."
        ),
    )


class ListPrint(BaseModel):
    """A print after a statement's first row loop that prints every element of a list the loop puts each row into
    (:attr:`ReadSiteNode.list_prints`), read for a run that entered no handler.

    The first row loop takes each row (:attr:`RowLoop.each_row`) and puts it, on every way through its turn, into the
    list; nothing binds the list again or changes it in place between the loop and the print.  And either the print
    holds the list whole -- ``C``, ``str(C)``, ``repr(C)``, a ``join`` over ``C`` -- and every way on from the loop
    passes it, a test of the list being empty taken as false (``if len(jobs):``: an empty list has no row to name);
    or it holds a slice ``C[i : i + n]`` in a loop walking the whole list by that slice (``i = 0`` before it, ``while
    i < len(C)`` or ``for i in range(0, len(C), n)``, ``i += n``), every way through the loop's body passes it, and
    every way on from the row loop enters the walk, the same tests taken as false.  ``copyArchive.py::main`` prints
    ``str(jobs)`` at 864 under ``if len(jobs):`` and ``str(jobs[iJob : iJob + nJob])`` at 885.
    """

    line: int = Field(description="The print's line: a statement of the owner's :class:`FunctionPrintsNode`.")
    holes: list[str] = Field(
        default_factory=list,
        description="Its holes holding the list or the slice, as :attr:`SkeletonHole.expression` spells them.",
    )
    into: str = Field(description="The list's name.")
    put: int = Field(description="The line of the put into it in the first row loop.")
    loop: list[int] = Field(
        default_factory=list, description="``[first, last]`` of the walk by slices; empty where it prints the list whole."
    )


class HandOn(BaseModel):
    """A put, in a statement's row loop, of a value holding its rows into a name read after the loop or returned
    (:attr:`ReadSiteNode.hand_ons`): where the loop hands a row on.

    ``prepareTasksToBeFinished_JEDI``'s loop over the rows of the statement at 3741 puts
    ``jediTaskIDstatusMap[jediTaskID] = taskstatus`` at 3767, the map read after the loop, and prints ``got
    jediTaskID={jediTaskID} ...`` at 3768 on every way past it: a run's line names each task the statement handed
    on.  Its loop over the rows of 3696 hands each on at 3702 and prints nothing in the turn.
    """

    line: int = Field(description="The put's line.")
    into: str = Field(description="The name put into: ``jediTaskIDstatusMap``, ``retTasks``.")
    sure_prints: list[HandOnPrint] = Field(
        default_factory=list,
        description=(
            "The owner's prints every way through the put passes in the same turn of the innermost loop around it, "
            "before or after it, read for a run that entered no handler (:func:`bamboo.codemap.panda.flow."
            "passes_after`, :func:`~bamboo.codemap.panda.flow.passes_before`).  Empty: a row handed on there may "
            "leave no line in the turn.  Sorted by line."
        ),
    )


class ReadSiteNode(BaseNode):
    """One statement that asks the database for rows by a value.

    The other half of a state machine, and the half that answers a row which is
    not moving.  A junction says what a value becomes; this says which statement
    would pick the row up and carry it on, and *where that statement is*.
    Until now the map held the reader as a function name only --
    ``SubjectNode.selected_by[value]`` -- which is not enough to send a reader
    anywhere: ``copyArchive.py::main`` selects ``jobStatus='holding'`` from
    three statements with three different time limits, and
    ``getTasksToExecCommand_JEDI`` runs the orphan rescue beside the query it
    exists for.  Named by the function, those are one answer; they are three and
    two.

    **One row per statement, not per subject.**  A statement selects on
    everything its ``WHERE`` names -- measured on the corpus, 189 of the 264
    read sites select on more than one ``(subject, value)`` pair and one names
    twelve subjects -- so keying per subject would put several nodes at one
    ``(owner, line)`` and ``map-identities-are-distinct`` would be right to
    fail.  What the statement asks for is a list on the row.

    **No log files here.**  The owner already has them, on its junction or on
    its :class:`LogSiteNode`, and a reader joins on ``owner``; one fact in two
    places is the mistake ``LogSiteNode`` records having made.

    Not the whole of what a reader needs.  The exits -- which rows the
    predicate refuses, what the code does with the ones it gets, and which of
    those paths print nothing -- are a separate question, and two of the three
    need the walk scoped to this statement rather than to its function.  This
    is the unit that makes asking them possible.
    """

    node_type: NodeType = NodeType.READ_SITE
    map_id: str
    derived_from: str
    owner: str = Field(
        ...,
        description=(
            "``module::function``, the same spelling a junction's ``owner``, a "
            "subject's ``selected_by`` and a log site's ``owner`` use, because "
            "that is what the reader joins on to find the log."
        ),
    )
    selects: list[str] = Field(
        default_factory=list,
        description=(
            "``subject=value`` for every pair this statement asks rows by, "
            "sorted.  Several because one ``WHERE`` names several columns, and "
            "the same subject twice because ``jobStatus IN ('running', "
            "'starting')`` asks for both."
        ),
    )
    excludes: list[str] = Field(
        default_factory=list,
        description=(
            "``subject=value`` for every pair this statement asks rows *not* "
            "to hold -- ``<>``, ``!=``, ``NOT IN`` -- sorted.  Kept apart from "
            "``selects``: ``status<>'done'`` picks up every row but the done ones.  "
            "``subject={}`` where some of the values it passes over cannot be "
            "named -- ``NOT IN (SELECT ...)``, a hole, a bind nothing here fills "
            "-- so that the statement does not read as passing over nothing."
        ),
    )
    refuses: list[str] = Field(
        default_factory=list,
        description=(
            "The part of ``excludes`` no row this statement returns holds, "
            "however it is built, sorted: a conjunct outside any ``OR``, in "
            "every branch of a ``UNION`` and every way the text is assembled, "
            "with a value every run settles.  ``excludes`` says what a term "
            "names; ``relocationFlag<>:relThrottled`` in one branch of an "
            "``OR`` is there and not here, since the other branches return "
            "those rows.  An ``OR`` every branch of which rules the value out "
            "counts: ``relocationFlag IS NULL OR relocationFlag<>:r``."
        ),
    )
    restricts: list[str] = Field(
        default_factory=list,
        description=(
            "The ``selects`` counterpart of ``refuses``, sorted: per subject, "
            "every row this statement returns holds one of the values listed "
            "for it here -- in every branch of a ``UNION``, every way the text "
            "is assembled and every run at the call, the subject is asked for "
            "outright, by a conjunct or by an ``OR`` every branch of which asks "
            "it (:attr:`TermPlace.decides`), and its values are all of theirs.  "
            "A row holding none of them is not returned.  ``selects`` says "
            "what a term names: ``processingType=:pt OR prodSourceLabel IN "
            "(...)`` is there and not here, since a row passes on either "
            "column.  A subject one of whose asking terms has a bind nothing "
            "fills is left out -- the row may hold the value no one named -- "
            "and is in ``keys``."
        ),
    )
    consults: list[str] = Field(
        default_factory=list,
        description=(
            "``subject=value`` for every pair a subquery of this statement checks "
            "rows by -- ``EXISTS (SELECT 1 ... WHERE jobStatus=:st_merging)`` -- "
            "sorted.  Kept out of ``selects``: the rows it looks at are not the "
            "rows it returns, and nothing here picks them up."
        ),
    )
    keys: list[str] = Field(
        default_factory=list,
        description=(
            "Subjects this statement asks rows by with a value chosen at run "
            "time, sorted: ``JobSpec.jediTaskID`` for ``WHERE "
            "jediTaskID=:jediTaskID``, or a bind nothing in the map settles.  "
            "A statement asking by these alone is still a reader of the rows."
        ),
    )
    keyed: list[str] = Field(
        default_factory=list,
        description=(
            "Those of *keys* a term built in a loop over a mapping's keys asks by (``WHERE {key}=:{key}`` over "
            "``queryDatasetWithMap``'s *map*, :attr:`KeyFrom.keyed`), sorted: a run asks by one only where its "
            "caller's mapping holds that key, so two of them need not be asked together."
        ),
    )
    order_by: list[str] = Field(
        default_factory=list,
        description=(
            "The ``ORDER BY`` clauses the statement can be built with, sorted.  "
            "A row that passes the ``WHERE`` can still lose on order and not "
            "come back when a limit is set."
        ),
    )
    limits: list[str] = Field(
        default_factory=list,
        description=(
            "``<= 10`` / ``<= :njobs`` -- how many rows come back at most, with "
            "a bind's value where the map settles it."
        ),
    )
    result: str = Field(
        default="",
        description=(
            f"``{RESULT_ROWS}`` | ``{RESULT_AGGREGATE}`` | ``{RESULT_VARIES}`` | "
            "empty -- what the statement returns, read off every way it is "
            "built and each arm of a ``UNION``: rows of its tables, or values "
            "computed from them -- an expression it projects calls an "
            "aggregate (``COUNT``, ``MAX`` ..., not under ``OVER``, not in a "
            "subquery), one row per group or one in all.  ``varies``: some "
            "ways aggregate and some do not.  Empty where a way is not read: "
            "past the count of ways every one is drawn for, or a text that "
            "does not parse as a ``SELECT``.\n\n"
            "Said beside ``crosses_to``, not instead of it: an aggregate's "
            "value goes on -- ``increaseRamLimitJobJEDI``'s ``SELECT ramCount, "
            "count(*) ... GROUP BY`` hands the largest ``ramCount`` to "
            "``increaseRamLimitJEDI``, which writes it -- and where it goes is "
            "still the next place to look.  What an aggregate cannot hand on "
            "is a row of a table."
        ),
    )
    call_readings: list[CallReading] = Field(
        default_factory=list,
        description=(
            "What the statement reads on each route of calls into its function "
            "(:class:`CallReading`), every route the map places, each complete "
            "in the statement's own forms or marked as reading as the statement "
            "does.  The statement's own fields are every run any call can make; "
            "``copyArchive`` hands ``lockJobsForReassign`` four status lists at "
            "four calls, and only a route's record says which call asks for "
            "which, and which of them refuse ``relocationFlag=2``.  Whether the "
            "routes are every way in is ``callers_complete``."
        ),
    )
    callers_complete: bool = Field(
        default=False,
        description=(
            "Every way the statement may run is in ``call_readings``: every "
            "call spelled with the name of the statement's function, and of "
            "each forwarder a route passes through, is placed -- but beyond a "
            "call handing only a part of a parameter (``Calls.routes``' "
            "*parts*) where every route through that call is not run by what "
            "lies on the function's side of it (its constants, a call before "
            "it ruled out): no constant crosses a part, so a route a call not "
            "placed beyond it would make is not run either.  *callers_stop* "
            "lists those calls too.  A call placed open is in the list, its "
            "route marked (:attr:`CallReading.open`).  ``False`` can be "
            "said of a complete list, a call by the same name to another "
            "function counting against it; ``True`` is never said of a list "
            "missing a way the statement may run.  The corpus is the one the "
            "map reads: a test module is not read, so a call from one neither "
            "makes a route nor counts against the list."
        ),
    )
    callers_stop: list[str] = Field(
        default_factory=list,
        description=(
            "Where the list of routes may stop short, when it may: the function, "
            "how many calls by its name are not placed and why, by receiver "
            "(``self.taskBufferIF 3``, the first five receivers and the rest "
            "counted), how many are placed elsewhere and open beside it, or "
            "that no call in the corpus names it -- an endpoint, reached from "
            "outside."
        ),
    )
    tables: list[str] = Field(
        default_factory=list,
        description="The tables the statement reads, as the source spells them.",
    )
    bind_window: list[int] = Field(
        default_factory=list,
        description=(
            "``[first, last]`` -- the lines the forwarded form fills this run's "
            "binds within, and empty for ``execute``, where the binds are the "
            "whole function's.  47 of the corpus's 264 read sites have one, "
            "and ``copyArchive.py::main``'s three ``holding`` queries have "
            "``[374, 381]``, ``[400, 405]`` and ``[429, 433]``.\n\n"
            "Its own field rather than the anchor's span, because the two say "
            "different things: the anchor is where to send a reader, and this "
            "is the region a walk would have to be scoped to -- seeded at the "
            "bind assignments inside it rather than at the statement, whose "
            "value is the SQL text and reads no names at all."
        ),
    )
    conditions: list[str] = Field(
        default_factory=list,
        description=(
            "Every other term the ``WHERE`` requires of a row, sorted -- what "
            "``selects`` does not say.  A row can hold the value the map names "
            "and still not come back, and until now the map had no way to say "
            "why: ``copyArchive.py``'s ``holding`` query also requires "
            "``modificationTime<:modificationTime``, and that is the answer a "
            "reader came for.\n\n"
            "Written as the source writes the term, with ``@<line>`` appended "
            "when a bind fills it -- ``modificationTime<:modificationTime@375`` "
            "-- and nothing appended when none can, which is the map saying the "
            "term is real but not walkable (a ``NULL`` check, a column compared "
            "against another column).\n\n"
            "**The list reads as a conjunction, so an ``OR`` group is one "
            "entry** with its branches joined by `` OR ``.  Split into separate "
            "entries, ``(tabT.status=:running OR tabT.status=:scouting)`` asks "
            "for a row whose status is both, which no row can be; 124 of the "
            "corpus's 473 terms are branches of such a group.\n\n"
            "Join terms are left out.  ``c1.jediTaskID=d.jediTaskID`` says how "
            "two tables meet, not why a row was passed over, and the 182 of "
            "them would bury the terms that do."
        ),
    )
    order_holes: list[OrderHole] = Field(
        default_factory=list,
        description=(
            "Each blanked ``order_by`` item the source builds at run time, with "
            "the column it ranks by and where the ranking is computed.  A reader "
            "comparing a row with the rows sorted ahead of it groups by these "
            "subjects; without them ``getJobs``' share ranking read as an order "
            "by priority alone."
        ),
    )
    printed_by: list[PrintedBy] = Field(
        default_factory=list,
        description=(
            "The logging calls in the statement's own function that print its "
            "text and then the map it is executed with -- where to find the "
            "statement that ran, and its binds, in a log.  50 read statements "
            "of the corpus print ``<sql> + comment + str(<map>)``; most print "
            "nothing of their SQL, and this is empty for them."
        ),
    )
    timed_by: list[TimedBy] = Field(
        default_factory=list,
        description=(
            "The prints of the statement's own function a reader takes its run's time from "
            "(:class:`TimedBy`): the last before the ``execute`` on every way to it, and the first after the "
            "fetch, each with nothing between that can wait.  Empty where none is."
        ),
    )
    condition_trees: list[ConditionReading] = Field(
        default_factory=list,
        description=(
            "Each ``conditions`` entry, and each ``conditions`` term of "
            "``added_under``, as a tree a row can be evaluated against: an "
            "``any`` of its branches, each an ``all`` of its terms, each term "
            "saying which subject it tests and against what.  The entries are "
            "text a reader would otherwise parse; ``tabT.modificationTime<"
            ":timeLimit@4143`` and ``lockedTime IS NULL OR lockedTime<"
            ":timeLimit@1822`` were out of reach of a pattern that took "
            "``col<:bind@line``, and so was the time the bind holds.\n\n"
            "A bind's value is read through the writes that reach it: "
            "``copyArchive.py::main`` writes ``timeLimit`` twenty-six times, and "
            "the statement at 381 reads the one at 375.  A parameter's value is "
            "the call's, named in ``needs`` and filled in that call's record; "
            "its default is never taken as fixed, since a caller may pass "
            "another."
        ),
    )
    added_under: Optional[list[AddedTerm]] = Field(
        default=None,
        description=(
            "Every term ``selects``, ``excludes``, ``conditions``, ``order_by`` and ``keys`` "
            "hold on some builds of the statement only, with the tests that add it; "
            "a term not here is in every build.  A key is its subject: ``getTasksToBeFinished_JEDI`` "
            "appends ``tabT.vo=:vo`` only where ``vo not in [None, 'any']``, so ``JediTaskSpec.vo`` is "
            "here with that test, and a run handing None picks no rows by it.  A key a bind map fills "
            "is not read build by build and is never here.\n\n"
            "``getJobs``' ``WHERE`` is ``construct_where_clause``'s return, and six of "
            "its terms are each appended under an ``if`` there -- ``mem not in [0, "
            "'0']`` for ``minRamCount``.  Read as one piece, every run required them, "
            "and a reader ruled a job out for failing a term its build never "
            "asked.  Those leave ``conditions`` and are here, each with its test, "
            "and each name the test reads that arrives as a parameter followed out "
            "to ``getJobs``' own, so that a call's constants or a printed run can "
            "settle it.  ``selects`` and ``excludes`` keep every pair any build asks "
            "by; this says which of them some builds do not.\n\n"
            "Each build is read on its own, the values in its binds too: a value "
            "counts only where the statement filling the bind can be on one run "
            "with the build's fragments.  ``construct_where_clause``'s branches "
            "reuse ``:prodSourceLabel1..N`` with other labels, and read by key every "
            "branch asked for every label.\n\n"
            "``None`` -- an older build -- is not computed, and not \"every term in "
            "every build\": a consumer that read the two alike would rule rows out "
            "against terms nobody checked."
        ),
    )
    unresolved: list[str] = Field(
        default_factory=list,
        description=(
            "``<expression> -- <reason>`` for every part of this statement the "
            "extraction could not follow, sorted.  Empty is the usual answer "
            "and it is an answer: it says ``conditions`` is the whole "
            "``WHERE``.\n\n"
            "What it is for is that the opposite case looked identical. "
            "``lockJobsForReassign`` selects the jobs a two-day reassign picks "
            "up; its ``WHERE`` reads ``jobStatus IN ({})`` because the states "
            "arrive as an argument, so the map stored the statement with an "
            "empty ``conditions`` and nothing anywhere said the statement was "
            "read only in part. A consumer cannot tell a query that filters on "
            "nothing from one whose filter nobody could read, and the second is "
            "where it should go and read the caller.\n\n"
            "The expression, not a class of expression: ``build_where_clause()``"
            " and ``jobStatus IN ({})`` name what to open next, which is the "
            "whole point of saying it out loud."
        ),
    )
    region: list[int] = Field(
        default_factory=list,
        description=(
            "``[first, last]`` -- the stretch of the function this statement "
            "owns, from where its binds start being filled to just before the "
            "next statement starts filling its own.\n\n"
            "Not the same claim as ``bind_window``, which ends at the call: "
            "what a reader came for is usually what the code *prints after* "
            "the rows come back, and in ``copyArchive.py::main`` every logging "
            "call for the ``holding`` query sits outside the window. The "
            "region is what a skeleton is scoped to, and it is why the three "
            "``holding`` statements stop returning the same 251 rows: they are "
            "``[374, 399]``, ``[400, 428]`` and ``[429, 453]``. Median 21 "
            "lines against the enclosing function's 86, and 363 at worst "
            "against 1353."
        ),
    )
    tail: list[int] = Field(
        default_factory=list,
        description=(
            "``[first, last]`` -- the stretch after an ``if`` where this statement's rows land though its "
            "``region`` ends before it: the statement runs in one arm, another arm runs another, and the fetch after "
            "the ``if`` takes the rows of whichever ran (:func:`bamboo.codemap.panda.sql.tails`).  "
            "``_read_task_with_unprocessed_inputs``'s select at 2115 (the body of 2113's ``if``) owns 2110-2116, "
            "and its tail is 2120-2136, the stretch 2119's select (the ``else``) owns past the ``if``: its "
            "``exits`` and crossings are read there too.  Empty where the statement has none.  Its logging and "
            "binds are its region's alone."
        ),
    )
    exits: list[str] = Field(
        default_factory=list,
        description=(
            "Where a row this statement asked for stops being followed, "
            "sorted -- ``\"continue@390\"``, ``\"except@1301\"``, "
            "``\"no-rows:return@263\"``.\n\n"
            "**The prefix separates two different answers.** Without it, a "
            "``continue`` inside the loop over the rows says *this row* was "
            "dropped here -- ``copyArchive.py``'s ``holding`` query hands its "
            "rows to a loop that skips every job whose ID is already in the "
            "XML, which is why a job the map says was selected never reaches "
            "the ``Watcher``. With ``no-rows:``, the exit is under a test on "
            "the result itself and the answer is that nothing came back at "
            "all, which points at the ``conditions`` rather than at the "
            "handling.\n\n"
            "The rows are where the statement's run lands them: an assignment "
            "on its line, one that fetches them or reads ``rowcount`` however "
            "it computes from them (``has_merging = self.cur.fetchone() is not "
            "None``), and a loop over the cursor that ran it (``for (pandaID,) "
            "in self.cur:``), which is a loop over its rows.\n\n"
            "**An ``except`` counts only when the handler leaves.** "
            "``except Exception: pass`` is written so the row is *not* "
            "stopped, and a handler assigning a fallback says the same at "
            "more length; a handler is an exit when it contains a "
            "``continue``, ``break``, ``return`` or ``raise``.\n\n"
            "Read in the loop over *this* statement's rows, which opens "
            "inside ``region`` and runs to its own end -- see "
            "``rows_handled``. Only the exits taken **in that loop**: judged "
            "by line range instead, 19 more come in from loops nested in it, "
            "such as ``copyArchive@206``'s ``continue@245``, which is about "
            "one of a job's files. The function's own control flow is left "
            "out, because an answer naming every error path in the function "
            "does not say where the row went.\n\n"
            "The corpus holds 103 over 57 statements: 90 per row (43 "
            "``continue``, 27 ``raise``, 11 ``break``, 7 ``except``, 2 "
            "``return``) and 13 because nothing came back, 6 of which print "
            "nothing at all. Empty is an answer -- most statements have no "
            "exit of their own -- so there is no coverage gate on this field, "
            "only the invariant that every line named falls inside ``region`` "
            "or ``rows_handled``.\n\n"
            "The rows are also in a list a loop over them copies each into, "
            "and a loop over that list is a row loop too "
            "(``getTasksToBeFinished_JEDI``'s ``taskStatList``).  And "
            "``\"fall@<line>\"`` is an ``if`` of a row loop on the way to where "
            "the row, or a row named by it, is put into what the function "
            "returns, whose other way puts nothing: the row's turn ends "
            "without it being handed on -- see ``falls``."
        ),
    )
    falls: list[RowFall] = Field(
        default_factory=list,
        description=(
            "Each ``fall@`` exit read whole: the ``if``, which of its ways "
            "the hand-on is in, the lines of the other way and the arms "
            "written there.  ``getTasksToBeFinished_JEDI@1644`` hands a task "
            "on at ``retTasks.append(taskSpec)`` (1704), past ``if taskStatus "
            "== \"scouted\"`` (its body sets the task running), ``if nRows "
            "== 1`` and ``if resTS is not None`` (no ``else``: silent).  "
            "Sorted by line."
        ),
    )
    hand_ons: list[HandOn] = Field(
        default_factory=list,
        description=(
            "Each put of its row loops that hands a row on (:class:`HandOn`) -- into a name the function returns, or "
            "a container a statement after the loop reads, of a value holding its rows or under a key holding them "
            "-- with the prints every way through it passes in the turn.  The same hand-ons are what ``falls`` are "
            "read against.  A statement handing rows on with no sure print anywhere: ``hand_ons`` not empty and "
            "every ``sure_prints`` empty.  Sorted by line."
        ),
    )
    row_loops: list[RowLoop] = Field(
        default_factory=list,
        description=(
            "Each loop over this statement's rows (:class:`RowLoop`), sorted by line: the loop over them, and a later "
            "one over a list the rows were copied into -- ``getTasksToBeFinished_JEDI`` copies its rows into "
            "``taskStatList``, commits, and works them through in a second loop.  *rows_handled* spans them all."
        ),
    )
    list_prints: list[ListPrint] = Field(
        default_factory=list,
        description=(
            "The owner's prints after its first row loop that print every element of a list the loop puts each row "
            "into (:class:`ListPrint`), sorted by line: ``copyArchive.py::main`` puts each ``PandaID`` of 871's rows "
            "into ``jobs`` and prints it in slices of 100 at 885."
        ),
    )
    #: ``(list name, the put statement)`` of each list the first row loop puts every row into, kept by
    #: :func:`~bamboo.codemap.panda.recognizers.sqlwrite.attach_key_sources` for ``attach_list_prints``.
    _list_puts: list = PrivateAttr(default_factory=list)
    rows_handled: list[int] = Field(
        default_factory=list,
        description=(
            "``[first, last]`` -- the stretch where this statement's rows are "
            "worked through: from the first loop over them to the end of the "
            "last (:attr:`row_loops`), a loop over a list the rows were copied "
            "into among them, and the lines between the loops. Empty where "
            "nothing loops over them; 151 of the corpus's 264 statements "
            "have one, a median of 11 lines and 238 at worst.\n\n"
            "**Not a second ``region``, and it can outlive one.** ``region`` "
            "ends where the next statement's binds start being filled, and "
            "for 64 of those 151 the row loop opened inside the region runs "
            "on past that point: ``getTasksToExecCommand_JEDI``'s query on "
            "line 4591 owns 4585-4603 and works its rows through 4600-4621, "
            "because another query opens on 4606 *inside the loop*. Reading "
            "exits in ``region`` alone loses the ``except`` that gives up the "
            "lock and the ``continue`` that skips the task -- which was the "
            "one thing the analyser asked for that P1-53 did not deliver.\n\n"
            "The loop must **open** inside ``region``; only its end is "
            "followed. Searching the function for every loop over the same "
            "names instead gives 174 exits over 71 statements against 90 over "
            "45, because ``res`` is reused: ``copyArchive.py::main``'s first "
            "query picks up the ``continue`` belonging to its query on line "
            "381, and one handler on line 1364 lands on 19 statements. The "
            "region is what makes ``res`` mean *this* ``res``."
        ),
    )
    crosses_to: list[str] = Field(
        default_factory=list,
        description=(
            "Junction owners a row kept by this statement is carried on to, "
            "sorted -- where the investigation goes next when the statement "
            "itself is the lead.\n\n"
            "Every call is placed by the corpus's calls, as the reach record "
            "places it, not by its name: a call of the region landing in a "
            "function the map owns a junction in, and the rows handed back to "
            "a caller and what it does with them.  Rows reaching a function "
            "that owns none are followed through it -- into the calls it hands "
            "them to (``JediTaskBuffer.updateTask_JEDI`` handing ``taskSpec`` "
            "to ``proxy.updateTask_JEDI``; a started thread's inherited "
            "``run`` calling ``self.runImpl()`` for the class it was built "
            "as), and back to its callers where it returns them "
            "(``TaskBuffer.getConfigValue``).  ``copyArchive.py::main``'s "
            "``holding`` query hands each job to ``Watcher(...)`` and calls "
            "``.start()``, so the next thing that happens to a held job is "
            "``Watcher.run``.  A call the record reads as the database is not "
            "followed.\n\n"
            "Never the caller's own function: naming it would satisfy the "
            "question and not the purpose.  Where a call on the way could not "
            "be placed, :attr:`crosses_open` names it, and this is what is "
            "known rather than all."
        ),
    )
    crosses_open: list[OpenCrossing] = Field(
        default_factory=list,
        description=(
            "The calls on the way the rows are carried that the corpus's calls "
            "cannot place, and the ones that may be a caller they go back to "
            "(spelled with the returning function's name) -- each a hole of the "
            "reach record, its why there.  Empty: every call on the way was "
            "placed, and no hole may be a caller back."
        ),
    )
    crossing_selects: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "For a :attr:`crosses_to` owner the rows reach only by going back "
            "up routes that select fewer values than the statement does: the "
            "values those routes select (:attr:`call_readings` whose chain the "
            "way back up starts with, or starts), sorted.  1898 in "
            "``_get_tasks_datasets_with_unprocessed_inputs`` selects "
            "``JediTaskSpec.status`` by ``statusForJobGenerator()`` only where "
            "``target_tasks`` is not given; its rows reach "
            "``setCloudToTasks_JEDI`` only back up TaskBroker 259, which gives "
            "it, so none of those values go there.\n\n"
            "An owner not here takes the statement's own :attr:`selects`: one "
            "the rows reach in the statement's function or below it, by a way "
            "no route reading matches, or from a statement with no route "
            "read."
        ),
    )
    joins: list[JoinPair] = Field(
        default_factory=list,
        description=(
            "Each column = column equality between two of the statement's "
            "sources, in a ``WHERE`` or an ``ON``, a subquery's among them -- "
            "read off the statement's tree, so a statement not read as one "
            "gives none; sorted.  Not ``x IN (SELECT y ...)``."
        ),
    )
    wakers: list[Waker] = Field(
        default_factory=list,
        description=(
            "The branches whose write can make a row this statement selects meet one of its terms on another "
            "column (:class:`Waker`), sorted: what a row waits on besides the mover.  ContentsFeeder's 130 takes "
            "a task at ``defined`` only with a dataset ``defined`` or ``toupdate``; restartTasksForContentsUpdate_"
            "JEDI's 1844 writes ``toupdate``.  Empty where no such term is read -- see "
            ":mod:`bamboo.codemap.panda.wakers` for what is not."
        ),
    )
    anchor: Anchor = Field(
        ...,
        description=(
            "``line_start`` is the line the statement *runs* on -- the "
            "``execute`` / ``querySQLS`` call -- not the line the text was "
            "assembled on, which is where a reader looking for the query would "
            "start but not where the binds are in scope.  ``line_end`` is the "
            "same line: a statement is one line of execution, and the region "
            "around it is ``bind_window``, which is a different claim."
        ),
    )

    @staticmethod
    def make_name(map_id: str, owner: str, line: int) -> str:
        """Identity is the statement: one owner runs many.

        The line rather than the text, because two runs of the *same* text in
        one function are two sites -- that is the whole reason this node
        exists -- and because the text is not a name anybody can look up.
        """
        return f"{map_id}:{owner}@{line}"


class BoundaryNode(BaseNode):
    """Where causation crosses into a system this map does not cover.

    An unbound boundary is a complete answer in itself ("the pilot reported
    1099") *and* a concrete work item ("bind this boundary"), the same shape as
    a recorded capability gap.

    ``kind`` splits the two diagnostic modes.  A system that *reports state*
    (the pilot posting an error code) leaves its value in the record, so
    non-arrival is visible.  A system that *transports causation* (a message
    broker) leaves nothing on the consumer side when a message is lost, so the
    question flips from "which condition blocked it" to "was it published at
    all", which the consumer alone cannot answer.
    """

    node_type: NodeType = NodeType.BOUNDARY
    map_id: str
    derived_from: str
    system: str
    kind: str = Field(default="reports_state", description="reports_state | transports_causation")
    transport: str = Field(
        default="http",
        description=(
            "http | shared_table | message.  A separate axis from ``kind``: that one says "
            "whether evidence survives a failure to cross, this one says where "
            "to go looking.  An endpoint is investigated through the arrival "
            "log; a shared table is investigated by querying it, and the row "
            "either exists or it does not; a message through the receiver's "
            "log and the broker's (:class:`MessageReceiver`)."
        ),
    )
    interface: str = Field(
        ...,
        description=(
            "Receiving-side function, or ``schema.table`` for a shared table; for "
            "an outbound boundary, the PanDA method that makes the call out."
        ),
    )
    direction: str = Field(
        default="inbound",
        description=(
            "``inbound`` -- another system reaches PanDA here -- or ``outbound``: "
            "PanDA calls another system here (``RucioAPI.register_dataset``).  "
            "The inbound fields below say nothing about an outbound one, which "
            "carries ``verbs``, ``calls_out`` and ``call_sites`` instead."
        ),
    )
    verbs: list[str] = Field(
        default_factory=list,
        description=(
            "Outbound: what the call out does -- creates, attaches, changes, "
            "removes, asks -- read from the outside methods' names, which are the "
            "far side's API and still names."
        ),
    )
    calls_out: list[str] = Field(
        default_factory=list,
        description="Outbound: the outside methods called, ``rucio.client.Client.add_dataset``.",
    )
    call_sites: list[str] = Field(
        default_factory=list,
        description="Outbound: ``file:line`` of each call in PanDA placed at this method.",
    )
    carried_values: list[str] = Field(
        default_factory=list,
        description="Names the far side supplies, in the receiving side's spelling.",
    )
    handed_over: list[str] = Field(
        default_factory=list,
        description=(
            "Names this map's code writes for the far side to read.  Empty for "
            "an endpoint, which is inbound only; a shared table is a channel in "
            "both directions, and which direction is broken is the first "
            "question to ask about one."
        ),
    )
    operations: list[str] = Field(
        default_factory=list,
        description=(
            "SQL verbs used against a shared table.  Recorded because the set "
            "itself is a finding: a ``DELETE`` alongside an ``INSERT`` on a "
            "command table means a second command silently replaces one that "
            "was never picked up."
        ),
    )
    access_conditions: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Preconditions the boundary itself enforces before any junction "
            "sees the request -- transport security, caller role, HTTP method, "
            "ownership.  These are the *first* place a request can be rejected, "
            "so a command that appears to have vanished may never have been "
            "accepted here."
        ),
    )
    observable_values: list[str] = Field(
        default_factory=list,
        description=(
            "Carried values the receiving code logs on arrival.  What is not "
            "logged cannot be recovered afterwards, so this is the difference "
            "between a boundary that can be investigated and one that can only "
            "be guessed at."
        ),
    )
    accepts_arbitrary: bool = Field(
        default=False,
        description=(
            "The endpoint takes ``**kwargs``, so what crosses cannot be "
            "enumerated from the signature.  Recorded rather than ignored: "
            "listing no carried values for such a boundary would claim nothing "
            "crosses it, which is the opposite of the truth."
        ),
    )
    version_binding: list[str] = Field(
        default_factory=list,
        description=(
            "Fields that pin the far side's version at run time.  Needed "
            "because a system whose version moves independently cannot share "
            "this map's version stamp."
        ),
    )
    resolution: str = Field(default="unresolved", description="unresolved | bound")
    anchor: Optional[Anchor] = None

    @staticmethod
    def make_name(map_id: str, system: str, interface: str) -> str:
        """Identity is the interface, not one value crossing it.

        An endpoint carries many values at once, so keying per value would
        split one boundary into dozens that all move together.
        """
        return f"{map_id}:{system}:{interface}"


class ValueEnumNode(BaseNode):
    """One ``NAME = value`` constant from a declared enumeration.

    Kept separate from a *declared value set* (``FINAL_TASK_STATUSES = [...]``)
    even though both are module-level constants: an enumeration entry is an
    index entry -- code ``100`` in namespace ``taskbuffer`` means ``EC_Kill`` --
    whereas a value set is a vocabulary oracle used to check extraction.
    Counting them together made an ErrorCode module and a config module look
    like the same kind of file.

    ``name`` is ``"<namespace>.<constant>"`` and the reverse index is keyed on
    ``(namespace, value)``.  Numbers are reused across namespaces --
    ``taskbuffer.EC_Kill``, ``dataservice.EC_Setupper`` and
    ``jobdispatcher.EC_Watcher`` are all ``100`` -- so decoding an observed
    code requires knowing which field it came from.
    """

    node_type: NodeType = NodeType.VALUE_ENUM
    map_id: str
    derived_from: str
    namespace: str
    constant: str
    value: Any
    comment: Optional[str] = None
    anchor: Optional[Anchor] = None
    references: int = Field(
        default=0,
        description=(
            "Number of sites referencing this constant.  Zero means it is dead "
            "or was mis-classified, so it does not belong in a decoding index."
        ),
    )

    @staticmethod
    def make_name(namespace: str, constant: str) -> str:
        return f"{namespace}.{constant}"


#: What a count of :class:`ReadingStop` covers, said wherever one is printed:
#: a count read as "where the map stops" is taken for all of it, and it is the
#: SQL reader's alone.
SCOPE_OF_STOPS = (
    "(the SQL reader's stops only: the calls the map cannot place are a list of "
    "their own, and a method's writes and SiteMapper are in neither)"
)


class CallStop(BaseModel):
    """One call the map cannot place, and why: the other list of where it stops.

    :class:`ReadingStop` is the SQL reader's, and its count was read as where
    the map stops at all.  A call ``calls`` cannot place is a stop of its own
    kind -- the walk does not enter it and no reader follows a value through
    it -- and a third of the corpus's calls to its own functions are one.
    Every one, with its reason, because a ratio says how much and the reason
    says what would place it.  Not a node, for :class:`ReadingStop`'s reason.
    """

    reason: str
    file: str
    line: int
    owner: str
    callee: str = Field(default="", description="The called expression as written, cut to 80 characters.")


class SwallowingManager(BaseModel):
    """A context manager of the corpus that may swallow what its ``with`` body raised.

    The map's flow (:mod:`bamboo.codemap.reaching`, :mod:`~bamboo.codemap.panda.flow`) does not read that
    way on: a raise in a ``with`` body goes to the handlers around the ``with``, never past it.  So one such
    manager makes the flow's "no way" answers unsafe -- a reader would rule out a statement that ran -- and the
    ``with-exits-are-read`` gate fails on each.  Not a node: a check of the flow's premise over the corpus.
    """

    file: str
    line: int
    name: str = Field(description="The manager: its function or class, or the ``suppress`` call as written.")
    kind: str = Field(
        description=(
            "``contextmanager``: a handler around its ``yield`` that may end without raising, or a ``return`` in a "
            "``finally`` around it; ``exit``: an ``__exit__`` / ``__aexit__`` that may return what is not None or "
            "False; ``suppress``: ``contextlib.suppress`` named in a ``with``."
        )
    )


#: :attr:`ProcessStart.kind`: the target runs in a process of its own (``multiprocessing.Process``).
START_PROCESS = "process"
#: :attr:`ProcessStart.kind`: the target runs on a thread of its own, in its starter's process (``threading.Thread``).
START_THREAD = "thread"

#: :attr:`ServiceRun.rule`: an :class:`Endpoint` runs where the server whose routing names it runs
#: (``pandaserver/server/panda.py``, httpd's WSGI daemons); a :class:`ProcessStart`'s targets run in the unit of the
#: process whose function starts them -- a child process or a thread stays in its starter's unit.
SERVICE_ROUTED = "routed"
SERVICE_STARTED_IN = "started in"


class ServiceRun(BaseModel):
    """A service whose processes run an endpoint or a started target: the :class:`ServiceProcess` and why.

    ``send_command_task_panda_db`` (pin j) is reached from the API's ``task/resume`` -- an Endpoint, run by
    panda_httpd.service's WSGI daemons -- and from JEDI's knights -- ProcessStarts in ``JediMaster.start``, run by
    panda_jedi.service: which machine's log holds its line is the service's."""

    process: str = Field(description="``<unit>:<line>`` of the :class:`ServiceProcess`.")
    entry: str = Field(description="The corpus file the service's process runs (:attr:`ServiceProcess.entry`).")
    rule: str = Field(description=f"{SERVICE_ROUTED!r} or {SERVICE_STARTED_IN!r}.")
    premises: list[str] = Field(
        default_factory=list,
        description=(
            "What the reading rests on: the unit as taken or as its template writes it, whether the record's host "
            "enables it, the service process's own (:attr:`ServiceProcess.premises`), and the rule's."
        ),
    )


class ProcessStart(BaseModel):
    """Where a function of the corpus is started in a process, or on a thread, of its own.

    A starter built with ``target=`` runs the target there once it is started --
    ``multiprocessing.Process(target=self.run)`` in add_main's ``AdderThread.proc_launch`` --, and ``start()`` on an
    object of a class built on one runs that class's ``run`` there.  The reach graph holds the first as an edge handing
    the target (``handed``) and the second as a call on another thread (``thread``), and neither says which it is: a
    process has a pid of its own, so a mark printing one (daemon_loop's ``worker_pid=``, AdderThread's ``pid=``) is the
    process's, not its starter's.  A reader follows a function up the reach graph to the nearest start above it:
    ``AdderThread.run`` is a process add_main's ``main`` starts.  Records only: no edge is moved.
    """

    owner: str = Field(
        description="``<file>::<id>`` of the function building the starter or calling ``start()``, as the reach graph names it."
    )
    file: str
    line: int = Field(description="The construction's line, or the ``start()`` call's.")
    targets: list[str] = Field(description="The definitions run there, as the reach graph names them.")
    kind: str = Field(description=f"{START_PROCESS!r} or {START_THREAD!r}: what the starter is built on.")
    by: str = Field(
        description="The starter: ``multiprocessing.Process`` or ``threading.Thread``, or ``<file>::<class>`` of a class built on one."
    )
    services: list[ServiceRun] = Field(
        default_factory=list,
        description=(
            f"The services whose processes run the targets ({SERVICE_STARTED_IN!r}): each whose entry's process runs "
            "*owner* -- ``JediMaster.start``'s knights in panda_jedi.service.  Empty where no unit's process reaches "
            "it."
        ),
    )


class ModuleCall(BaseModel):
    """One call of a function importing the module its parameter names, naming a module of the corpus
    (:attr:`ModuleDispatch.named`): ``self.launcher("pandajedi.jediorder.PostProcessor", child_conn, ...)`` handed
    to the start at ``JediMaster.py:130`` runs ``PostProcessor.py``'s ``launcher(child_conn, ...)``."""

    at: str = Field(
        description="``file:line`` of the call; for a start's (*started*), the construction's, as "
        ":attr:`ProcessStart.line` names it."
    )
    caller: str = Field(description="``<file>::<id>`` of the function making the call, as the reach graph names it.")
    module: str = Field(
        description="The module's dotted name, as its file names it: ``pandajedi.jediorder.PostProcessor``."
    )
    target: str = Field(description="``<file>::<id>`` of the function it runs there.")
    started: bool = Field(
        default=False, description="The call is a start's: the function runs in the process or on the thread it starts."
    )


class ModuleDispatch(BaseModel):
    """Calls of a function of a module the code imports by a name it does not spell.

    daemon_loop imports each daemon's script with ``importlib.import_module(f".{mod_name}", mod_package)``, the two
    names from the deploy config, keeps it in ``module_map`` and calls ``the_module.main(argv=mod_argv, tbuf=tbuf,
    lock_pool=lock_pool)``: which script runs is the config's, outside the corpus.  The calls stay unplaced -- placing
    them would make daemon_loop a caller of every candidate --, and this record names the candidates by Python's own
    rule: each module-level function of the corpus with the called name whose parameters take the calls' arguments.
    There, each daemon script's ``main``: add_main's ``main`` runs in daemon_loop's run of the daemon whose
    module it is.

    A function importing the module its parameter names and calling a function of it with its own arguments --
    ``JediMaster.launcher``'s ``mod = __import__(moduleName)``, ``mod = getattr(mod, sub)`` for each dotted part after
    the first, ``mod.launcher(*args, **kwargs)`` (:meth:`~bamboo.codemap.calls.Calls.by_module`) -- has its record too,
    and each of its calls naming a module of the corpus says the one function it runs (*named*): the knight
    ``JediMaster.start`` starts at 130 runs ``PostProcessor``'s ``launcher``.
    """

    owner: str = Field(description="``<file>::<id>`` of the function making the calls, as the reach graph names it.")
    file: str
    lines: list[int] = Field(description="The calls on the module.")
    function: str = Field(description="The name called on the module.")
    imported_at: list[int] = Field(description="The lines of the imports the module comes from, in the same function.")
    name: str = Field(description="The module's name handed to the import, as written: ``f'.{mod_name}'``.")
    package: str = Field(default="", description="The package handed to it, as written: ``mod_package``; empty where none.")
    candidates: list[str] = Field(
        description="``<file>::<id>`` of each module-level function of the corpus with that name taking the calls' arguments."
    )
    named: list[ModuleCall] = Field(
        default_factory=list,
        description=(
            "For a function importing the module its parameter names: each call of it handing that parameter a string "
            "constant naming a module of the corpus that defines the function at its top level, and the function it "
            "runs there.  Empty for daemon_loop's, whose names come from the config."
        ),
    )
    whole: bool = Field(
        default=False,
        description="Every call of the function is one of *named*: no other module runs.  False where a call hands a "
        "name the map cannot read, or where the names come from outside the calls.",
    )


#: :attr:`HandlerMark.kind`: every way from the handler's entry to its exits passes one of its marks.
HANDLER_MARKED = "marked"
#: :attr:`HandlerMark.kind`: it has marks, and a way passes none of them.
HANDLER_CONDITIONAL = "conditional"
#: :attr:`HandlerMark.kind`: it has no mark, and a call in it may print all the same: one the map cannot place, or
#: a builtin that writes (``print``).
HANDLER_UNPLACED = "unplaced"
#: :attr:`HandlerMark.kind`: it has no mark, and every call in it is placed or lands outside the corpus (a library,
#: a class whose ``__init__`` is a library's, a builtin that writes nothing).
HANDLER_SILENT = "silent"


class MarkCallee(BaseModel):
    """A definition a marking call lands in (:class:`MarkCall`), with the lines of its prints."""

    owner: str = Field(description="``file::qualified.name``, as :attr:`FunctionPrintsNode.owner` spells it.")
    prints: list[int] = Field(
        description="Its print statements' lines (:attr:`PrintStatement.line`): every way through it passes one."
    )


class MarkCall(BaseModel):
    """A call in a handler that prints on every way: each definition it is placed at passes one of its own prints
    on every way from its entry to a ``return``, a ``raise`` or its end -- ``self.dump_error_message(tmp_log)``."""

    line: int = Field(description="The call statement's first line.")
    callees: list[MarkCallee]


class HandlerMark(BaseModel):
    """What one ``except`` handler prints when it is entered: the marks a run's log shows it was entered by.

    A reader of a run hands the map's flow and walker the handlers the run entered
    (:func:`bamboo.codemap.reaching.catching_try`), and it knows them by these marks: a statement of
    the handler that prints (:attr:`prints`, rows of the owner's :class:`FunctionPrintsNode`) or a call that
    prints on every way (:attr:`calls`).  Any of them in the run says the handler was entered, since they
    are in its body.  Where every way from the handler's entry to its exits -- a ``return`` or ``raise`` of
    its own, a ``break`` or ``continue`` of no loop inside it, the end of its body -- passes one of them, no
    mark says it was not (:data:`HANDLER_MARKED`), and the ``try`` around ran its body to the end.  A raise
    the map's rule reads inside the handler leads to no exit counted here.

    :attr:`reraises`: a way from the entry reaches a ``raise`` of the handler's own without passing a mark,
    so a run can pass through it silently to a handler further out (:func:`~bamboo.codemap.panda.handlermarks.
    entered`): ``except Exception as e: if self.is_no_wait_exception(e): tmpLog.debug(...) else: raise``.

    :attr:`prints_on_every_way`: the same question of its own prints alone, the calls aside.  A reader of one
    key's run can read only the owner's own prints absent: a call's callee prints through a logger of its own
    or a line no reader reads, as ``dump_error_message``'s traceback.  ``killJob`` prints its ``time=`` line
    after calling ``dump_error_message`` on one way, so its own prints cover every way; a retry prints its own
    ``retry :`` line only on the way that goes round again, and leaves its last try by the call alone.
    Not a node: records beside the nodes, for a reader of a run.
    """

    owner: str = Field(description="``file::qualified.name`` of the function the handler is in.")
    line: int = Field(description="The ``except`` line.")
    catches: str = Field(description="The handler's type as source; empty for a bare ``except``.")
    catch_all: bool = Field(description="Whether it catches every exception (bare, ``Exception``, ``BaseException``).")
    try_first: int = Field(description="The first line of the ``try`` body it guards.")
    try_last: int = Field(description="The last line of the ``try`` body it guards.")
    kind: str = Field(
        description=(
            f"{HANDLER_MARKED!r}, {HANDLER_CONDITIONAL!r}, {HANDLER_UNPLACED!r} or {HANDLER_SILENT!r} "
            "(the module's ``HANDLER_*``)."
        )
    )
    prints: list[int] = Field(default_factory=list, description="The handler's own print statements' lines.")
    calls: list[MarkCall] = Field(default_factory=list)
    reraises: bool = Field(
        default=False,
        description="A way from the entry reaches a ``raise`` of its own without passing a mark.",
    )
    prints_on_every_way: bool = Field(
        default=False,
        description=(
            "Every way from the entry to its exits passes one of :attr:`prints`, :attr:`calls` aside -- so where "
            "the owner's own prints are read in a run, none of them says the handler was not entered.  Only with "
            f"{HANDLER_MARKED!r}; a raise inside the handler that leaves it is no exit counted, as for :attr:`kind`."
        ),
    )
    raised_by: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the guarded ``try`` body's statements that may raise into it -- a call that is not a print, "
            "a builtin or a text's method (:func:`bamboo.codemap.panda.exitkeeps.may_raise`), outside an inner ``try`` "
            "that catches every exception first: AdderGen.run's ``self.process_job_report()`` at 114, caught at 126."
        ),
    )


class ReadingStop(BaseModel):
    """One place the reading of one statement stopped, and what it stopped on.

    Beside :class:`CoverageStat` rather than inside it, because it answers a
    different question.  Coverage asks whether a statement was read at all; a
    statement can be counted as read, carry its table, its subject and its
    binds, and still be missing the half of its ``WHERE`` that decides which
    rows come back.  Until this record existed those two cases were the same
    row in the same ratio, which is why ``getJobs`` -- the query the pilot's
    whole job request is answered by -- sat in the map as a ``SELECT`` that
    filters on nothing, with no number anywhere moving.

    Not a node.  It is what the build could not say, and a map that stored its
    own gaps as nodes would count them among what it covers.  For the same
    reason ``diff`` does not compare these: it compares what the map claims,
    and a build that stops somewhere new says so in its own report.
    """

    reason: str
    detail: str = Field(
        default="",
        description=(
            "The expression, unparsed -- ``build_where_clause()``, "
            "``jobStatus IN ({})``. What to open next, not what class of thing "
            "stopped the reading."
        ),
    )
    file: str = ""
    owner: str = ""
    line: int = Field(
        default=0,
        description=(
            "Where the thing that stopped the reading is written -- the "
            "fragment's line, which for ``getJobs`` is 2380, not the line the "
            "statement runs on.  See ``statement``."
        ),
    )
    statement: int = Field(
        default=0,
        description=(
            "The line the statement runs on, which is the line a read site is "
            "anchored at.  Without it a stop names a function and not a "
            "statement, and a function-level answer is how "
            "``movers-of-a-value-agree`` came to excuse ``getJobs`` as 'read "
            "only in part' on the strength of a stop in a different statement "
            "from the one it was asked about -- seven of the eight functions it "
            "excused that way stopped only in a write."
        ),
    )
    reads: list[str] = Field(
        default_factory=list,
        description=(
            "The tables the statement reads rows of, as the source spells them. "
            "Empty for a statement that only writes: a precondition whose bind "
            "nothing fills, or an ``INSERT``'s ``bindValuesExpression()``, is a "
            "gap in reading a write, and says nothing about which rows a "
            "function picked up."
        ),
    )
    reads_known: bool = Field(
        default=True,
        description=(
            "Whether ``reads`` is known at all.  False for a statement the "
            "build has no text of -- one handed in by the caller, or a name "
            "this function does not bind -- where an empty ``reads`` would "
            "read as \"only writes\" and is really \"any rows\"."
        ),
    )


class RowsWhere(BaseModel):
    """A test on the way to a hand-on that a key's rows come through, reading a row's column: the rows are handed on
    only where it holds.

    ``updateUnmergedJobs`` puts each PandaID of 1205's rows into ``umPandaIDs`` only under ``if resUMS is not None and
    resUMS[0] == "merging"``, ``resUMS`` 1216's row of that job: the jobs 1232 and 1243 key by are those 1216 finds
    ``merging`` (``site`` 1216's read site, ``column`` ``jobsactive4.jobstatus``, ``values`` ``[merging]``).
    """

    rows: str = Field(
        description=(
            "The ``rows`` source whose hand-on the test is on the way to (:attr:`KeySource.name`, its "
            ":attr:`KeySource.through_hand_ons`)."
        )
    )
    site: str = Field(description="The read site whose row's column the test reads (:attr:`ReadSiteNode.name`).")
    column: str = Field(description="That column, ``table.column`` lowered, as :attr:`RowKeySource.column` spells one.")
    attr: str = Field(default="", description="The column as a subject, where its table's spec class has it.")
    values: list[str] = Field(default_factory=list, description="The constants the test compares it with, as written.")
    negated: bool = Field(
        default=False, description="The hand-on runs where the column is none of *values*, not one of them."
    )
    line: int = Field(description="The line of the ``if`` holding the test.")


class RowKeySource(BaseModel):
    """How one guarded write names the rows it lands on.

    Not a node, beside :class:`ReadingStop` and for the same reason.  A write
    whose ``WHERE`` requires a value -- ``status=:oldStatus`` -- lands on rows
    its other terms name: ``jediTaskID=:jediTaskID``.  Where that key was
    filled from a parameter or a field, the caller chose the rows and is where
    a reader goes next; where it was filled here, from this function's own
    query, it is not.  ``movers-of-a-value-agree`` needs that to split the
    functions none of whose queries read the rows.
    """

    owner: str
    file: str = ""
    statement: int = Field(default=0, description="The line the write runs on.")
    columns: list[str] = Field(
        default_factory=list, description="The columns its guard tests, as SQL spells them."
    )
    keys: list[str] = Field(
        default_factory=list,
        description="The row-naming terms it was judged from, ``jediTaskID=:jediTaskID``.",
    )
    handed_by: str = Field(
        default="",
        description=(
            "The parameter or ``self`` field a key was filled from, or empty "
            "when every key was filled here.  Read as the carry reads any "
            "value, each parameter and each field of ``self`` seeded on its "
            "own, after the reach record: ``for panda_id, attempt_nr in "
            "resGL:`` rebinds the parameters' names with the function's own "
            "rows, and a key bound from ``panda_id`` below is not the "
            "caller's.  Empty, too, where the build had no corpus calls to "
            "read it with."
        ),
    )
    #: The key values to read *handed_by* from, ``(func, file, [(value, statement, steps)])`` in the keys' order --
    #: *steps* the fields of an object that name its row; the step
    #: after the reach record reads them (:func:`~bamboo.codemap.panda.recognizers.sqlwrite.attach_key_sources`).
    _filled: Optional[tuple] = PrivateAttr(default=None)


#: Where a value filling a write's row-naming bind came from (:attr:`KeySource.kind`): the rows of a statement of
#: the same function, a sequence's next values a statement of it selects (``SELECT ...FILEID_SEQ.nextval FROM
#: dual``, which reads no table and so is no read site), a parameter, a field of ``self`` -- each read by the carry
#: -- or, where none of those reaches it, a literal, an attribute of something else, or a value the map does not
#: follow.
KEY_ROWS = "rows"
KEY_SEQUENCE = "sequence"
KEY_PARAMETER = "parameter"
KEY_SELF_FIELD = "self_field"
KEY_CONSTANT = "constant"
KEY_ATTRIBUTE = "attribute"
KEY_UNKNOWN = "unknown"
#: And a read term's other side where it is a column of another table of the statement, compared by an order or
#: ``<>`` (``tabT.jediTaskID>=tabA.min_jediTaskID``): *name* ``<table>.<column>``, a value no bind brings and no print
#: of the statement's binds shows.
KEY_JOINED = "joined"
KEY_KINDS = (
    KEY_ROWS,
    KEY_SEQUENCE,
    KEY_PARAMETER,
    KEY_SELF_FIELD,
    KEY_CONSTANT,
    KEY_ATTRIBUTE,
    KEY_UNKNOWN,
    KEY_JOINED,
)
#: And where a way of a :class:`GuardFrom` or :class:`ParameterFrom`, read across calls, can end besides: an object
#: a call builds of a corpus class (``JobSpec()``) or a handler catches (``except FileRegistrationError as e``), a
#: module's name, a call neither placed nor gone through, a fetch whose rows no statement of the function reads.
KEY_OBJECT = "object"
KEY_GLOBAL = "global"
KEY_CALL = "call"
KEY_DATABASE = "database"
#: And a container the code spells with its elements -- a list, tuple, set or dict literal holding values: the value
#: itself, *name* the literal as written; its elements' ways sit beside it at their places (:attr:`KeySource.paths`),
#: so a part is always a part of a value some source on its way is.
KEY_CONTAINER = "container"
#: And a field of the items of a recorded ``procConfig`` list a loop walks (:class:`ProcessItem`): *name* the list's
#: :attr:`ProcessItem.config`, *site_owner* and *site_line* the loop's file and line, *steps* ``[i]``, the field --
#: ``JediMaster.start``'s ``cloud = items[3]``.  The values are :attr:`MapFragment.process_items`' and nowhere else.
KEY_PROCESS_FIELD = "process_field"
HELD_KINDS = (*KEY_KINDS, KEY_OBJECT, KEY_GLOBAL, KEY_CALL, KEY_DATABASE, KEY_CONTAINER, KEY_PROCESS_FIELD)
#: How a :class:`HeldChange` changes the object a way holds in place: an item or attribute stored or deleted, one
#: changed inside (``m["a"]["b"] = v`` changes the item ``"a"``), a method of a builtin container changing it, the
#: object put where the reading does not follow it, a call the reading cannot follow -- and ``row``: a spec's row
#: read on it (:data:`bamboo.codemap.callfacts.ROW_READ`, ``datasetSpec.pack(resDs)``) sets every column from the
#: row it is handed, the *value*: a field ``f`` holds the value with the step ``.f``.
CHANGE_STORE = "store"
CHANGE_DELETE = "delete"
CHANGE_INNER = "inner"
CHANGE_METHOD = "method"
CHANGE_ESCAPED = "escaped"
CHANGE_UNREAD = "unread"
CHANGE_ROW = "row"
#: :attr:`HeldSource.untouched`: no change on the way touched the field since the object was made, or since its row
#: fill.
UNTOUCHED_MADE = "made"
UNTOUCHED_FILLED = "filled"
HELD_CHANGES = (
    CHANGE_STORE,
    CHANGE_DELETE,
    CHANGE_INNER,
    CHANGE_METHOD,
    CHANGE_ESCAPED,
    CHANGE_UNREAD,
    CHANGE_ROW,
)
#: What a call outside the corpus a way goes through makes of the value it is handed (:attr:`HeldThrough.gives`),
#: as :mod:`bamboo.codemap.callfacts` says it: the value read again out of a text (``json.loads``), a copy of it
#: (``copy.copy``, ``list``), the same value as another type (``int``, ``str``), a text of all of it
#: (``json.dumps``), a value computed from it that holds none of it (``len``, ``math.ceil``), one of its elements
#: (``max``), what tells only its class or identity (``type``), not said (``random.choice``).  A builtin
#: :class:`~bamboo.codemap.callfacts.Function` says another word of is said with that word (``enumerate``'s
#: ``numbered``).  A ``+`` (or ``+=``) of the value and others is said ``added``: a number or a text computed from
#: them, or a sequence joined of them -- an element of its value is one of a side's, read without the ``+``.
THROUGH_DECODED = "decoded"
THROUGH_COPY = "copy"
THROUGH_CONVERTED = "converted"
THROUGH_TEXT = "text"
THROUGH_COMPUTED = "computed"
THROUGH_ONE = "one"
THROUGH_TELLS = "tells"
THROUGH_UNKNOWN = "unknown"
THROUGH_ADDED = "added"
#: And a part of a text a regex match takes -- ``re.search("^/([^/]+)/", tmpFQAN).group(1)`` --, the match spelled
#: with its pattern, flags and group, the text ``_`` (:attr:`HeldThrough.call`); the pattern is not run.
THROUGH_PART = "part"
#: Why a row-naming term's values were not read (:attr:`KeyFrom.unread`); the last, a flush call's term the method
#: fills with values no argument of the call brings -- its own rows, a field of its own ``self``.
KEY_NO_MAP = "no bind map"
KEY_NO_BIND = "no bind found"
KEY_IN_CALLEE = "filled in the callee"
#: An object the function assigns fields on that no write here persists (:attr:`KeyFrom.unread`, of no term): what
#: an assigned field reaches next -- a call of the corpus it is handed to or made on, a statement here it is bound
#: in whose own record does not write it, a return, what the function was handed (a parameter's object, ``self``'s:
#: the caller holds it after) -- or nothing the map reads.
KEY_HANDED = "handed to a call"
KEY_BOUND = "bound in a statement"
KEY_RETURNED = "returned"
KEY_KEPT = "kept in what it was handed"
KEY_NO_USE = "no use found"
#: Why a :class:`KeptHop` is not read on (:attr:`KeptHop.open`): no call the corpus places runs the function, the
#: call hands the object's holder as no name or field of one, or the way up is longer than six calls.
KEPT_NO_CALL = "no call placed"
KEPT_NOT_A_NAME = "not a name"
KEPT_TOO_DEEP = "too deep"
#: How many calls up or down a :class:`KeptHop` is read: as a parameter is (:class:`RunKey`).
KEPT_DEPTH = 6
#: How the object reached a :class:`KeptHop`'s owner (:attr:`KeptHop.way`): kept in what the call handed (the caller
#: holds it after), returned by the call (the caller holds the call's value), or handed by the call (the callee holds
#: it in a parameter).
HOP_KEPT = "kept"
HOP_RETURNED = "returned"
HOP_HANDED = "handed"
#: Which of its object's fields a write persisting an object takes (:attr:`KeyFrom.takes`): every field (its
#: ``valuesMap()``), only the fields changed on it (``valuesMap(onlyChanged=True)``, or a flush's
#: ``bindUpdateChangesExpression()``), one or the other by the run (the statement runs with maps of both kinds).
TAKES_ALL = "all"
TAKES_CHANGED = "changed"
TAKES_EITHER = "either"
#: Why an ``INSERT`` makes a row or writes one that was a row of its class before (:attr:`KeyFrom.new_row_by`).
#: New: a key column filled from a sequence, by ``RETURNING``, with a literal, with a value computed here, or with
#: one carried from something not of the table's class (a scalar handed in, a parent's row).
NEW_ROW_SEQUENCE = "sequence"
NEW_ROW_RETURNING = "returning"
NEW_ROW_LITERAL = "literal"
NEW_ROW_COMPUTED = "computed"
NEW_ROW_OTHER_CLASS = "not of its class"
#: Not new: every key column carried from a row of the table's class read here, or the function deletes the row
#: its whole key names from the same table first.
NEW_ROW_MOVED = "moved within its class"
NEW_ROW_REWRITTEN = "rewritten"
#: Not said: a key column carried from an object of the table's class handed in (who made its key is the
#: caller's), the table has no key in the schema (or only dated columns), or a key column's value is not read.
NEW_ROW_HANDED = "handed in as its class"
NEW_ROW_NO_KEY = "no key"
NEW_ROW_UNREAD = "not read"
#: Not said either: the run updates the row or inserts it -- one text or the other of one statement
#: (``addStdOut``'s ``sqlU`` / ``sqlI``) -- so the row it writes may have been there.
NEW_ROW_UPSERT = "updates or inserts"
#: Why a ``rows`` source names no column of its statement's rows (:attr:`KeySource.column_unread`): the select list
#: is ``*``, the value is at a place a hole's columns fill (``SELECT {JobSpec.columnNames()}`` read by position),
#: the item is an expression, no item or several hold the value (no item: also a field of an object packed from a
#: hole or ``*`` that the table has no column of), the statement's texts give it different columns
#: (``getCoJumboJobsToBeFinished``'s ``jobsActive4`` or ``jobsDefined4``), or no select list was read.
KEY_COLUMN_STAR = "select *"
KEY_COLUMN_HOLE = "in a hole"
KEY_COLUMN_EXPRESSION = "an expression"
KEY_COLUMN_NONE = "no item"
KEY_COLUMN_SEVERAL = "several items"
KEY_COLUMN_TEXTS = "texts differ"
KEY_COLUMN_UNREAD = "select list not read"


class KeySource(BaseModel):
    """One place a value filling a write's row-naming bind came from -- see :class:`KeyFrom`."""

    kind: str = Field(description="One of :data:`KEY_KINDS`.")
    line: Optional[int] = Field(default=None, description="Where the bind is filled.")
    name: str = Field(
        default="",
        description=(
            "``rows``: the :class:`ReadSiteNode`'s name (``panda:<owner>@<line>``, also as *site_owner* and "
            "*site_line*); ``sequence``: the sequence's (``JEDI_DATASET_CONT_FILEID_SEQ``); ``parameter``: its "
            "name; ``self_field``: ``self.<field>``; ``constant``: its repr; ``attribute`` / ``unknown``: the value "
            "as written."
        ),
    )
    site_owner: str = Field(
        default="",
        description=(
            "``rows`` / ``sequence``: the statement's owner.  ``parameter``: the function handed it, as "
            ":class:`ParameterFrom` names it (``file::name``) -- where what each call hands it is found, on a "
            ":class:`KeyFrom`'s source as on a :class:`HeldSource`.  On a :class:`HeldSource`, ``self_field``: the "
            "class whose method the ``self`` is of, ``object``: the class built, as ``file::Class`` -- where the "
            ":class:`FieldFrom` of a field of it is found; empty where the ``self`` is no method's."
        ),
    )
    site_line: Optional[int] = Field(
        default=None,
        description=(
            "``rows`` / ``sequence``: the line the statement runs on.  ``parameter``: the line of the function's "
            "``def``, its :attr:`ParameterFrom.line`."
        ),
    )
    paths: list[str] = Field(
        default_factory=list,
        description=(
            "``rows`` / ``sequence`` / ``parameter`` / ``self_field``: where in the bind's value they sit -- ``()`` "
            "the value itself, else its steps (``[0]``, ``.f``, ``[*]``).  A part of them reads as them here; which "
            "column of a row fills the key is *column*, and which field of a parameter or of ``self`` is *attr* "
            "(``archiveJob``'s ``:name`` at 1718, ``tmpFile.dispatchDBlock`` of a file of its ``job``, is ``job`` "
            "here and ``FileSpec.dispatchDBlock`` there)."
        ),
    )
    column: str = Field(
        default="",
        description=(
            "``rows``: the statement's select item the value is, as ``table.column`` lowered "
            "(``jedi_tasks.jeditaskid``) -- each item carried on its own from where it sits in what the statement's "
            "fetch gives; a field of an object filled by name (``taskSpec.pack(row)``) is the item of its name.  "
            "Read on each select list the statement's texts give, and said where all agree.  Empty where "
            "*column_unread* says why."
        ),
    )
    attr: str = Field(
        default="",
        description=(
            "``rows``: *column* as a subject, ``JediTaskSpec.jediTaskID``, where its table's spec class has it; where "
            f"the statement's texts give columns of several tables that are one subject (*column_unread* "
            f"``{KEY_COLUMN_TEXTS}``: a hole read per table, ``jobsActive4``'s or ``jobsDefined4``'s ``PandaID``), "
            "that subject.  ``parameter`` / ``self_field`` / ``attribute``: the subject of the value the key is "
            "filled with, where that value is a field of an object whose spec class the build tells "
            "(``archiveJob`` 1718's ``tmpFile.dispatchDBlock`` of a file of its parameter ``job``, "
            "``FileSpec.dispatchDBlock``); empty for the parameter or field itself (what the callers hand)."
        ),
    )
    column_unread: str = Field(
        default="",
        description=(
            f"``rows`` with no *column*: ``{KEY_COLUMN_STAR}``, ``{KEY_COLUMN_HOLE}``, ``{KEY_COLUMN_EXPRESSION}``, "
            f"``{KEY_COLUMN_NONE}``, ``{KEY_COLUMN_SEVERAL}``, ``{KEY_COLUMN_TEXTS}``, ``{KEY_COLUMN_UNREAD}``."
        ),
    )
    same_rows: bool = Field(
        default=False,
        description=(
            "``rows``: the term's statement names the source statement's own rows -- one of its tables, by every "
            "column of the table's primary key, each filled from that *column* of the source's rows: a read reads "
            "them again (``getTasksToBeFinished_JEDI`` reads 1676's tasks again at 1731 by ``jediTaskID``), a write "
            "writes them.  Not where it names other rows by them: another table's (``JEDI_Datasets`` by the task's "
            "``jediTaskID``), a part of a key, another column (``checkParentTask_JEDI``'s parent by ``parent_tid``)."
        ),
    )
    never_at: list[str] = Field(
        default_factory=list,
        description=(
            "``rows``: the values the source statement selects (``JediTaskSpec.status=scouted``, as its read site's "
            "*selects*) for which the term's statement never runs with this value -- a test on the way to each call "
            "handed it (``pathcond.ruled_out_at``) on a name holding that column of the source's rows: 1731 is in the "
            "``else`` of ``if taskStatus == \"scouted\":``, ``taskStatus`` 1676's ``status``.  Read in the source's "
            "own function only: empty where the rows come through calls (*via*)."
        ),
    )
    through_hand_ons: list[int] = Field(
        default_factory=list,
        description=(
            "``rows`` filled in the source's own function: the lines of the source statement's hand-ons "
            "(:attr:`ReadSiteNode.hand_ons`) the key's value is drawn through -- a put into a name the value at the "
            "fill is read from, back through the bindings reaching each read (an assignment's value, a ``for``'s "
            "iterable), where a binding of the name live at the put reaches that read.  "
            "``prepareTasksToBeFinished_JEDI``'s lock at 3888 is run by the ``jediTaskID`` of 3741's rows through "
            "3767, not 3763: the set put into there is only tested.  Empty where the key is filled in the row loop "
            "itself, or is drawn through no hand-on the map reads.  Read by data in the function only: a name only "
            "tested is no way, every argument of a call the value goes through is, and a container's contents put "
            "into another (``A.extend(B)``) are not followed."
        ),
    )
    via: list[str] = Field(
        default_factory=list,
        description=(
            "``rows`` reaching the bind through calls, as the walk carrying the statement's rows "
            "(``attach_crossings``) took them: each call on the way, ``file:line`` -- one handing them down, or one "
            "in a caller they are returned to -- from the source's function to the term's; empty in the source's own "
            "function.  The term's statement may be in a junction's owner the walk crosses to and does not go "
            "through: its statements are read with what it is handed."
        ),
    )
    reaches: list[str] = Field(
        default_factory=list,
        description=(
            "On a *same_rows* source of a read through calls (*via*): the junction owners the read's rows reach and "
            "read (as ``ReadSiteNode.crosses_to`` names them), going back up only by the calls of *via* -- not every "
            "caller of the read's function, as the read site's own ``crosses_to`` is walked; the read's own owner "
            "aside, the source's own may be one."
        ),
    )
    reaches_open: list[OpenCrossing] = Field(
        default_factory=list,
        description="On that way, the calls the walk could not place, as ``ReadSiteNode.crosses_open``.",
    )
    #: The walk's way to the bind, ``(kind, file, func, call)`` per step, for *reaches* (``sqlwrite._Landing``).
    _way: Optional[tuple] = PrivateAttr(default=None)
    #: ``(func, value, statement)`` of the bind this source was read from in its own function, for *through_hand_ons*.
    _drawn_from: Optional[tuple] = PrivateAttr(default=None)


class HeldThrough(BaseModel):
    """One call outside the corpus a :class:`HeldSource`'s way goes through, handed the value as its one positional
    argument: ``json.loads`` in ``RefinerUtils.decodeJSON``, the value read again out of the column's text, with the
    corpus's ``unicodeConvert`` as its ``object_hook``."""

    call: str = Field(
        description=(
            "The function, as its module and name spell it where it is imported (``json.loads``, under ``import json "
            "as js`` too), else as the call names it (``int``); ``+`` for a ``+`` or ``+=`` "
            f"({THROUGH_ADDED}): ``job.attemptNr + 1``; another arithmetic operator's symbol (``*``, ``-``, ``//``, "
            f"``%``, ...) for it or its augmented assignment ({THROUGH_COMPUTED}; {THROUGH_TEXT} for a ``%`` on a text "
            f"literal): ``max_walltime *= 2``.  An element of a set or a sequence a ``+``, ``-``, ``|``, ``&``, ``^`` "
            "or ``*`` makes is an operand's element, through none of them, and never the right operand's of a ``-``: "
            "``list(rse_set - excluded)[0]`` is ``rse_set``'s ``[0]``; a part a container holds such a value at is "
            "the value, through the operator: ``{'k': a + b}['k']`` is ``a + b``.  ``f''`` for an f-string, its "
            f"values and literal parts ({THROUGH_TEXT}); a comprehension's code name (``<listcomp>``, ...).  "
            "``HttpClient.post``, ``HttpClient.get``, ``HttpClient.post_files`` for what the corpus's client sends an "
            f"endpoint's parameter ({THROUGH_DECODED}, {THROUGH_CONVERTED}, {THROUGH_UNKNOWN}: a file's contents)."
        )
    )
    at: str = Field(
        description=(
            "``file:line`` of the call.  The tests on the way to it have GuardFroms (:attr:`GuardFrom.calls`): which "
            "statement a run went through is read off them (``itemList = taskParamMap['jobParameters'] + "
            "taskParamMap['log']`` under the ``else`` of ``if 'log' not in taskParamMap:``) where the way ends past it."
        )
    )
    gives: str = Field(
        description=(
            f"What its value is of the value: {THROUGH_DECODED}, {THROUGH_COPY}, {THROUGH_CONVERTED}, {THROUGH_TEXT}, "
            f"{THROUGH_COMPUTED}, {THROUGH_ONE}, {THROUGH_TELLS}, {THROUGH_ADDED}, a builtin's other word, "
            f"{THROUGH_UNKNOWN}."
        )
    )
    hooks: list[str] = Field(
        default_factory=list,
        description=(
            "The functions a JSON maker is handed to make the values with (``object_hook=`` and the others of "
            ":data:`bamboo.codemap.callfacts.JSON_HOOKS`): each definition of the corpus a keyword names, "
            "``file::name``; the keyword's value as written where it names none.  The value is what they make."
        ),
    )
    after_steps: int = Field(
        default=0,
        description=(
            "How many of the way's *steps* are taken before the call: it is handed the end with "
            "``steps[:after_steps]`` -- ``json.loads(text['a'])`` 1, ``json.loads(text)['a']`` 0."
        ),
    )


class HeldPrinted(BaseModel):
    """A print of a function a :class:`HeldSource`'s way comes back from through a call of the corpus (one of
    *route*), whose hole holds the value the call gives: what a reader of the run's records reads that value off.  On
    a :class:`ParameterFrom` (:attr:`ParameterFrom.printed`), a print of the caller whose hole holds the value the call
    hands, read the same way with the call in the ``return``'s place.

    The function's ``return`` gives the value as a name, and the print is on every way from the function's entry to
    the ``return`` -- passed once it has printed --, with no binding of the name and no change in place of what it
    holds between the two (:func:`bamboo.codemap.panda.changes.object_changes`).  ``getScoutJobData_JEDI`` prints
    ``succeeded={scoutSucceeded} ... extra={str(extraInfo)}`` at 1140 and returns ``scoutSucceeded, returnMap,
    extraInfo`` at 1141: the ways of ``setScoutJobData_JEDI``'s ``scoutSucceeded`` and ``extraInfo`` through the call
    at 1169 have the holes 0 and 2.  A print on one side of an ``if`` only, after the ``return`` or in a loop, is not
    one; nor is a hole of a message the print does not spell as an f-string of its own.
    """

    at: str = Field(description="``file:line`` of the call, as *route* spells it.")
    statement: str = Field(description="``file:line`` of the print statement (:attr:`PrintStatement.line`).")
    hole: int = Field(
        description=(
            "Which hole of the print's message holds it, counted from 0 as each row of the statement lists its "
            "holes (:attr:`PrintRow.holes`).  A row a binding wrote may spell the hole otherwise -- ``True`` for "
            "``scoutSucceeded``, the hole's line the binding's -- in the same place."
        )
    )
    expression: str = Field(description="The hole's expression as the print's source spells it: ``str(extraInfo)``.")
    steps: list[str] = Field(
        default_factory=list,
        description="The part of the call's value the hole holds, each step as applied (:attr:`HeldSource.steps`); "
        "empty for the whole.",
    )
    through: list[HeldThrough] = Field(
        default_factory=list,
        description=(
            "Each call outside the corpus the hole hands that part to, in the order run, as *through* says one: "
            "``str`` for ``str(extraInfo)``, ``len`` (computed) for ``len(retPandaIDs)``."
        ),
    )
    after_steps: int = Field(
        default=0,
        description=(
            "How many of the way's *steps* are taken before the call's value, as :attr:`HeldThrough.after_steps` "
            "counts: the steps after them are the caller's, from the call's value to the value read."
        ),
    )


class HeldKeyed(BaseModel):
    """One selection by a key computed at run time a :class:`HeldSource`'s way went through, where the map knows the
    key the source sat under: ``JediTaskSpec.commandStatusMap()[commandStr]["doing"]`` at
    ``task_complex_module.py:4446`` holds ``'dummy'`` under ``'resume'``, ``'avalanche'`` and ``'release'`` -- three
    sources, each with its key -- and ``'aborting'`` under ``'kill'``.  The selection is a test in all but name: the
    way is taken where *by* equals *key*.  Where *by* reads names of the function, a :class:`GuardFrom` at the
    selection's line reads each (``test`` the selection as written), so a reader decides it with the names' values as
    it decides a test."""

    at: str = Field(description="``file:line`` of the selection.")
    by: str = Field(
        description=(
            "What selects, as written: the key of ``d[k]``, ``d.get(k)``, ``d.pop(k)`` (``commandStr``); for a pair "
            "of ``d.items()`` a loop takes, the name the loop binds the pair's key to (``for k, v in d.items()``: "
            "``k``), empty where it binds none."
        )
    )
    key: str = Field(
        description=(
            "The key the source sat under, as the reader placed it or a put stored it: a constant's repr "
            "(``'resume'``, ``0``).  A sequence's position counts from its start: a *by* that is negative at run "
            "time counts from its end, which the reader reads with the sequence's length.  A key that is a "
            "constant's expression (``x[-1]``) is no selection by a value and keys nothing."
        )
    )


class HeldSource(KeySource):
    """Where one way a :class:`GuardFrom` or :class:`ParameterFrom` reads ends: a :class:`KeySource`, its *kind* one
    of :data:`HELD_KINDS` and its *line* where the way ends, with what the way went through on the way to the read."""

    #: ``(the class's owner, field, the steps after it)`` of each object field the way was read through to this end
    #: (a store's value, a row's column: :meth:`bamboo.codemap.panda.heldfrom._Reader._field_end`): its FieldFrom is
    #: read as it was where the way ended at the object.  Not said in the record.
    _read_through: list = PrivateAttr(default_factory=list)

    row_keys: list["RowKeyTie"] = Field(
        default_factory=list,
        description=(
            "For a way that a change puts into a container, ending at an object a call of the corpus fills from one "
            "statement's rows: the value the change's function handed to pick those rows, as :attr:`WriteFrom.row_keys` "
            "says it of an arm's object, with that value's own *sources*.  ``ActivatorThr.run`` appends each job "
            "``peekJobs(ids)`` gives to the ``actJobs`` it hands ``activateJobs``: the job's row is picked by an "
            "element of ``ids``, which is ``self.ids``, the rows of ``lockJobsForActivator``'s select."
        ),
    )

    aggregate: Optional[RowAggregate] = Field(
        default=None,
        description=(
            f"``rows`` whose item is ``{KEY_COLUMN_EXPRESSION}`` that is one value over a group's rows "
            "(:class:`RowAggregate`), the same on every text of the statement: prepareTasksToBeFinished_JEDI's "
            "``totFinished``.  Its columns are spelled as *column* is: ``table.column`` lowered."
        ),
    )

    steps: list[str] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's or ParameterFrom's way: the part of what the way ends at that the value is, each step "
            "as applied -- ``['tgtNumEventsPerJob']`` of the decoded task parameters, ``.taskSpec``, ``[*]`` an "
            "item not named; empty for the whole.  *paths* says the other thing, where the source sits in the value "
            "the steps took, never ``()``: a source that is the value and sits at parts of it too is two sources, the "
            "whole with no *paths* and the parts (``x = obj; x.child = obj``: ``x`` is ``obj``, and holds it at "
            "``.child``).  Where the reader placed it -- a literal's element, a sequence joined -- the source itself "
            "sits there (``[taskSpec.site]`` holds ``taskSpec`` ``['.site']`` at ``[0]``); where the path carry says "
            "so (:attr:`KeySource.paths`), the source or a part of it.  Where each call of *through* comes among them "
            "is its *after_steps*."
        ),
    )
    through: list[HeldThrough] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's or ParameterFrom's way: each call outside the corpus the value went through as its one "
            "positional argument, in the order run (``json.loads`` at ``pandajedi/jedirefine/RefinerUtils.py:34``), "
            "with what its value is of the value.  A literal that one of the standard functions the map runs raises "
            "on (:data:`bamboo.codemap.evaluate.RUNS`: ``json.loads('')``, ``int(None)``) goes no further: "
            "not a way, a stop (``raises``)."
        ),
    )
    route: list[str] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's or ParameterFrom's way: each call of the corpus on it, ``file:line``, in the order the "
            "value went -- one whose return the value is, and on a ParameterFrom's way last the caller's call that "
            "hands it in.  The tests on the way to each have GuardFroms (:attr:`GuardFrom.calls`): whether the call "
            "that gave or handed the value ran is read off them."
        ),
    )
    changes: list["HeldChange"] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's or ParameterFrom's way: each place the object the value is may be changed in place on "
            "the way -- in each function the way passes, after the value is bound there and before it is read or "
            "handed on -- in the order run.  The end says what the value was; these, what may have been done to it.  "
            "On a way a change's *value* holds -- what a store stored or a method put --, an object a corpus class "
            "builds and a container made empty carry theirs with what they store, those values one level down; past "
            "that level, and on any other value stored, they say where and how only: their *value* is not read, and "
            "each holds a stop ``uncarried`` in *value_stops* (``getTasksToBeProcessed_JEDI`` 3491 appends "
            "``(task_spec, cloudName, input_chunk)`` to an item of ``return_map`` that ``return_list`` holds: the "
            "object made at 2130 carries the store of ``.userName`` at 2272, *via* 3360, not the row it stored).  A "
            "value nothing changes in place by itself -- a literal, a column's value, through nothing -- carries none, "
            "and no change reaches it: where a reader takes a way's end on through the records to such values -- a "
            "field through its FieldFrom and the ParameterFroms behind it, an object's *elements*, a container's puts "
            "(:attr:`made_empty`) --, the way's changes do not apply to them.  TaskRefinerThread.runImpl's "
            "``taskStatus``, ``self.taskList`` [.dataList, [*], [2]], is getTasksToRefine_JEDI's literal "
            "``'registered'`` or a row's status: its escape into ``impl.taskSpec.status`` at 220 changes neither."
        ),
    )
    after: list["AfterChange"] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's way ending at a statement's rows that a :class:`SetFrom` of the same column writes "
            "back: each place the object may be changed in place after the guard's read and before the write -- in "
            "the guard's function and each caller down from the one the read and the write meet in, from the read or "
            "the call on to the function's end; in that one, between its two calls -- each with the writes it can "
            "run before.  The object is the way's: in the guard's function the parameter the way ends at, and the "
            "guard's name where its value is the object or a part of it reached by items and attributes; none where "
            "no way decodes the column, a value not changed in place.  What the write gives back is the end's value "
            "with *changes* and these."
        ),
    )
    after_stops: list["KeyStop"] = Field(
        default_factory=list,
        description="Each such write the changes after the read were not read for, and why: :data:`KEY_STOPS`.",
    )
    untouched: str = Field(
        default="",
        description=(
            "Where the way ends at an object and its first step is a field no change on the way touches after its "
            "making: ``made`` -- the field holds what the class's construction leaves in it (its ``__init__`` may set "
            "it from an argument, with or without recording a change: a reader reads the class for that) -- or "
            "``filled`` -- since the row fill among *changes*, running whenever the making does, whose column the map "
            "could not name (several tables, an explicit select): what the class's fill (``pack``) gives it.  Empty "
            "for any other end (:meth:`bamboo.codemap.panda.heldfrom._Reader._field_end`)."
        ),
    )
    made_empty: str = Field(
        default="",
        description=(
            "Where the way ends at a container made empty -- ``[]``, ``{}``, ``dict()``, ``WeightedLists(lock)`` "
            "(:data:`bamboo.codemap.callfacts.LIBRARY_CONTAINERS`) --, what it holds: ``collection`` or ``mapping``.  "
            "What it holds is what *changes* put: a step taken past the end reads on into their *value* "
            "(:func:`bamboo.codemap.panda.heldfrom.held_elements`), as the map does where the way takes it.  Empty for "
            "any other end."
        ),
    )
    iterated: bool = Field(
        default=False,
        description=(
            "How the read took the way's first step, an element step at its end: by iterating the value there -- a "
            "``for`` over it, or its ``.items()`` / ``.values()`` view --, on every way the record keeps here, so the "
            "step reads only what was put into the value.  It says how the step was taken, whatever the end is.  A "
            "mapping made empty so read, whose changes reach no further than its puts, adds nothing to its puts' "
            "values beside it, though the record keeps it with the places of its puts: where the build took the step "
            "(the way's *steps* begin with it), *values_beside* says so; where a reader takes it past an end (a "
            "parameter, an object's field) into its ParameterFrom's or FieldFrom's container whole, "
            ":func:`bamboo.codemap.panda.heldfrom.held_elements` with *iterated* does.  False for a subscript "
            "(``m[k]``, a key maybe never put) and where no step is taken."
        ),
    )
    values_beside: bool = Field(
        default=False,
        description=(
            "The way ends at a mapping made empty whose ``[*]`` the build took (its *steps* begin with it), kept "
            "beside the ways its puts' values give only for a key never put -- but the step iterates the mapping "
            "(*iterated*) and no change of it reaches past its puts (no method but the builtin containers' own, no "
            "escape, no call or put not read): its values are the ways beside it, and it adds none of its own, only "
            "where and how its puts were made (its *changes*, said without their values).  "
            "getTasksToBeProcessed_JEDI's ``return_map = {}`` (3296, pin s), filled by ``return_map[jediTaskID] = "
            "[]`` (3487) and ``.append((task_spec, cloudName, input_chunk))`` on that list (3491), read through "
            "``return_map.items()`` at 3535 into ``return_list``: beside it the list made at 3487 carries 3491's "
            "tuple.  Ways merged into one source are so only where each is.  False wherever a way may stand for a "
            "value no way beside it gives."
        ),
    )
    elements: list["HeldSource"] = Field(
        default_factory=list,
        description=(
            "Where the way ends at an object a class of the corpus builds (``object``, no *steps* taken of it there) "
            "whose class hands out what one of its fields holds -- the field or a part of it is what its ``get`` "
            "returns, or its ``__next__`` where its ``__iter__`` returns the object -- and whose ``__init__`` binds "
            "that field to a parameter: the ways of what the construction hands the parameter, read at the "
            "construction (``ListWithLock(tmpList)``: ``tmpList``'s).  The object's elements are that value's "
            "elements.  What the class's methods put into the field afterwards (its ``append``) is not read.  Empty "
            "for any other end."
        ),
    )
    elements_stops: list["KeyStop"] = Field(
        default_factory=list, description="Where reading *elements* stopped."
    )
    at: list[str] = Field(
        default_factory=list,
        description=(
            "Where the way ends, ``file:line`` of its end, each once -- the source's own statement, where its value "
            "is bound or made (``pandaserver/daemons/scripts/add_main.py:130`` for ``ignoreTmpError = False``); "
            "several where ways ending at one source at several lines are this one.  The tests on the way to each "
            "have GuardFroms (:attr:`GuardFrom.calls`).  A parameter's default a call leaves it to is where it is "
            "written, in the callee (``pandaserver/taskbuffer/TaskBuffer.py:1015`` for ``use_json: bool = False``).  "
            "Empty where the way ends at a parameter."
        ),
    )
    chosen: list[str] = Field(
        default_factory=list,
        description=(
            "The bindings the way came from that were one of several reaching their read, ``file:line`` of each "
            "binding's statement, each once: ``itemList = taskParamMap['jobParameters']`` under ``if 'log' not in "
            "taskParamMap:``, where the bindings under its ``elif`` and ``else`` reach the loop too; and the "
            "returns the way left a callee by that were one of several of the callee's: ``return retWaiting`` under "
            "a throttle test of ``doBrokerage``, where its other returns give the other statuses.  Which of them a "
            "run made is the tests on the way to each, which have GuardFroms (:attr:`GuardFrom.calls`).  Not the "
            "function's entry, which no statement is; empty where each read on the way had one binding reaching it "
            "and each callee it left one return."
        ),
    )
    keyed: list[HeldKeyed] = Field(
        default_factory=list,
        description=(
            "Each selection by a key computed at run time the way went through where the map knows the key the "
            "source sat under, in the order run (:class:`HeldKeyed`): sources that are one but for the key they sat "
            "under are as many sources.  The selections' lines have GuardFroms of the tests on the way to them "
            "(:attr:`GuardFrom.calls`).  Empty where the key is not known: the value was put under a computed key, or "
            "the path carry says where it sits (``loose``), or the container is read on past the way's end (a "
            "parameter's, a field's: the ``[*]`` among *steps*)."
        ),
    )
    sent: bool = Field(
        default=False,
        description=(
            "On a ParameterFrom's way of an endpoint's parameter: the way is what the corpus's client sends the "
            "endpoint -- the request's element at a send through ``HttpClient``'s method (*through*), or the "
            "parameter's default where the request may lack the key -- and the send, the client's call, is the last "
            "of *route*.  ``job_api.kill``'s ``code`` is ``Client.kill_jobs``' ``code`` through ``HttpClient.post``, "
            "and ``None``: both sent.  False on a way a call of the corpus hands in."
        ),
    )
    printed: list[HeldPrinted] = Field(
        default_factory=list,
        description=(
            "On a GuardFrom's or ParameterFrom's way through a call of the corpus's return: each print of the callee "
            "holding the value the call gives (:class:`HeldPrinted`), in the order the value went, as *route*."
        ),
    )


#: :attr:`HeldChange.value_text` is cut at this many characters.
VALUE_TEXT_CUT = 120


#: While a dump is written: each put value by its id (:meth:`HeldChange._factored`).  None otherwise.
_PUTS_OUT: contextvars.ContextVar[Optional[dict[str, Any]]] = contextvars.ContextVar("_PUTS_OUT", default=None)
#: While a dump is read: its puts as written, and those read so far, by id (:meth:`HeldChange._put_back`).
_PUTS_IN: contextvars.ContextVar[Optional[tuple[dict[str, Any], dict[str, Any]]]] = contextvars.ContextVar(
    "_PUTS_IN", default=None
)

#: The form of a dump whose records name their put values (:func:`bamboo.codemap.store.factored_json`):
#: ``{"dump_format": 2, "fragment": {records}, "puts": {id: value}}``.  Not a fragment's top level, so a reader
#: without the puts' reading fails on it (no ``map_id``, no ``junctions``) rather than reading every value empty.
DUMP_FORMAT_PUTS = 2


def dump_parts(raw: dict[str, Any]) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
    """``(records, puts)`` of a dump as JSON reads it: a :data:`DUMP_FORMAT_PUTS` dump's two parts, or a dump of
    the records alone and None."""
    if "dump_format" not in raw:
        return raw, None
    if raw["dump_format"] != DUMP_FORMAT_PUTS:
        raise ValueError(f"a map dump of form {raw['dump_format']!r}: this code reads {DUMP_FORMAT_PUTS} and the records alone")
    return raw["fragment"], raw["puts"]


def put_id(at: str, kind: str, key: str, what: str, value: Any) -> str:
    """The id of a put's value in a dump's puts: its site, and a hash of the value as written (sha256 of its
    canonical JSON, 12 hex digits) -- the same in two builds wherever the value is."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"{at} {kind} {key} {what} {hashlib.sha256(text.encode()).hexdigest()[:12]}"


def _held_sources() -> TypeAdapter:
    """The adapter reading a put's value: a list of :class:`HeldSource`, made once the classes are complete."""
    global _HELD_SOURCES
    if _HELD_SOURCES is None:
        _HELD_SOURCES = TypeAdapter(list[HeldSource])
    return _HELD_SOURCES


_HELD_SOURCES: Optional[TypeAdapter] = None


class HeldChange(BaseModel):
    """One place the object a :class:`HeldSource`'s way holds may be changed in place before the read
    (:func:`bamboo.codemap.panda.changes.object_changes`): ``taskParamMap["transPath"] = ...`` at
    ``AtlasAnalTaskRefiner.extractCommon`` 60, before its call of the base's ``extractCommon``, whose guard reads
    ``'transPath' in taskParamMap``.  Whether it ran is the reader's to decide, by the tests it sits under.  It
    changes nothing of a literal or a column's value taken through nothing, which no change in place reaches
    (:attr:`HeldSource.changes`): an escape of such a value hands it where it is not followed, and leaves it as it
    is."""

    at: str = Field(description="``file:line`` of the change.")
    kind: str = Field(description=f"How: one of {', '.join(HELD_CHANGES)}.")
    key: str = Field(
        description="The item (``'transPath'``) or attribute (``.status``) it changes; ``*`` where it is not said."
    )
    key_text: str = Field(
        default="",
        description=(
            "Where *key* is ``*`` for a key the source spells and is no literal, that spelling: ``userName`` for "
            "``user_motion_to_keep_throttled.setdefault(userName, set())``, ``k`` for ``d[k] = v``; empty otherwise.  "
            "What it held where the change ran is the reader's, by the prints on the way there (:class:`ChangePoint`)."
        ),
    )
    what: str = Field(default="", description="The method, where the object went, or the call not followed.")
    via: list[str] = Field(
        default_factory=list,
        description=(
            "The calls from the way's function to the change, ``file:line``, in the order run: empty where the way's "
            "function makes it; first the call handing the object on, or the statement putting it in an attribute "
            "another function changes it through."
        ),
    )
    value: list[HeldSource] = Field(
        default_factory=list,
        description=(
            "What a store stores or a method puts, read as a way is -- ``xs.append(v)``'s ``v``, ``xs.extend(vs)``'s "
            "elements (``vs`` with ``[*]``) --; empty for the other kinds, a computed store (``+=``) and a put whose "
            "value is not read (a ``*`` argument, a merge, several).  On a container kept beside its read elements (a "
            "mapping's ``[*]``, a put not read) a change carries its value only where the value is constants: a "
            "constant has no source to follow, so the literal is the store's own fact; a value with ways is its "
            "sources' fact, read on the element ways beside the container, and said there only."
        ),
    )
    value_stops: list["KeyStop"] = Field(
        default_factory=list,
        description=(
            "Where reading *value* stopped; ``uncarried``, naming the change's own site, where the change is one a "
            "stored value carries and *value* is not read (:attr:`HeldSource.changes`)."
        ),
    )
    prints: list[int] = Field(
        default_factory=list,
        description=(
            "For a change putting a value (one with *value_text*): the lines of the prints of its turn -- of the "
            "innermost loop holding it, else of the call -- every way to it passes (:class:`TurnPrints`' *before*) "
            "whose holes read a name of *key_text* or *value_text* holding there what it holds at the change: "
            "_make_dicts_tasks_datasets_with_unprocessed_inputs' put at 1959 (pin s) is after 1945's print of "
            "``jediTaskID={0} ... useJumbo={5}``, its key and its value.  A print after the change, one on some ways "
            "only, or one before the name was bound again is none."
        ),
    )
    value_text: str = Field(
        default="",
        description=(
            "The value a store stores or a method puts as the source spells it, whether or not *value* reads it -- "
            "``tmpJob`` for ``actJobs.append(tmpJob)``, ``vs`` for ``xs.extend(vs)`` (its elements put) --; empty "
            f"where the change puts no value.  Cut at {VALUE_TEXT_CUT} characters, ``...`` ending it."
        ),
    )
    value_ref: str = Field(
        default="",
        exclude=True,
        description=(
            "In a dump only: the id of *value* in the dump's puts (:func:`bamboo.codemap.store.factored_json`), "
            "*value* written empty.  Reading the dump puts the value back and clears this; never dumped from a model."
        ),
    )

    @model_serializer(mode="wrap")
    def _factored(self, handler: Any) -> Any:
        """While a dump is written (:data:`_PUTS_OUT` set), *value* goes to the dump's puts once, under an id of its
        put site and its content (:func:`put_id`), and the change names it: the copies of one put's value on every
        way holding its container are one entry."""
        dumped = handler(self)
        out = _PUTS_OUT.get()
        if out is None or not dumped.get("value"):
            return dumped
        ref = put_id(self.at, self.kind, self.key, self.what, dumped["value"])
        out.setdefault(ref, dumped["value"])
        return {**dumped, "value": [], "value_ref": ref}

    @model_validator(mode="after")
    def _put_back(self) -> "HeldChange":
        """A change read from a dump that names its value (*value_ref*) takes the entry's value, read once and
        shared by every change naming it (:data:`_PUTS_IN`, set while a :class:`MapFragment` is read)."""
        if not self.value_ref:
            return self
        held = _PUTS_IN.get()
        if held is None:
            raise ValueError(
                f"{self.at}: a dump's change names its value ({self.value_ref}) and no puts are read with it -- read "
                "the dump through MapFragment, or bamboo.codemap.store.resolve_puts first"
            )
        raw, read = held
        value = read.get(self.value_ref)
        if value is None:
            if self.value_ref not in raw:
                raise ValueError(f"{self.at}: the dump's puts hold no value {self.value_ref}")
            value = read[self.value_ref] = _held_sources().validate_python(raw[self.value_ref])
        self.value = value
        self.value_ref = ""
        return self


class AfterChange(HeldChange):
    """A :class:`HeldChange` after a guard's read (:attr:`HeldSource.after`): ``taskParamMap["transPath"] = ...``
    in ``TaskRefinerBase.extractCommon`` after its guard ``'transPath' in taskParamMap``, before
    ``registerTaskInOneShot_JEDI`` writes the task's parameters back.  Whether it ran is the reader's."""

    name: str = Field(
        default="",
        description=(
            "The name holding the object where the change is read -- in the function of its first *via*, or of "
            "*at* where *via* is empty: the guard's own, and *key* is of the guard's value; another, of the object "
            "the write gives back there, the way's *steps* leading from it to the guard's value."
        ),
    )
    before: list[str] = Field(
        default_factory=list,
        description=(
            "The writes (:class:`SetFrom`, ``owner:statement:column``) it can run after the read and before, on one "
            "pass of the function the two meet in."
        ),
    )
    either: list[str] = Field(
        default_factory=list,
        description="Those of *before* it can also run after: a loop's later pass, with no new value of the name.",
    )


class KeptWrite(BaseModel):
    """One write of a :class:`KeptHop`'s caller that persists the kept object: the caller's :class:`KeyFrom` s of
    *statement* whose *object* is *object* (a flush's call, a statement run with the object's ``valuesMap()``)."""

    statement: int = Field(description="The write's :attr:`KeyFrom.statement` in the caller.")
    object: str = Field(description="Its :attr:`KeyFrom.object`, as the caller's record spells it.")
    under: list[str] = Field(
        default_factory=list,
        description=(
            "The tests the call making the write runs under in the caller, outermost first "
            "(:func:`bamboo.codemap.pathcond.arm_condition`)."
        ),
    )
    ruled_out: bool = Field(
        default=False,
        description=(
            f"For a ``{HOP_HANDED}`` hop: whether the constants the calls of *via* hand "
            "(:meth:`bamboo.codemap.calls.Calls.route_constant`) rule the write out "
            "(:func:`bamboo.codemap.pathcond.ruled_out_by`): ``insertNewJob``'s write under ``if no_late_bulk_exec:`` "
            "on the way through ``bulk_insert_new_jobs``, which hands ``no_late_bulk_exec=False``."
        ),
    )
    recorders: list[HistoryPair] = Field(
        default_factory=list,
        description=(
            "Where the write is a flush (a call whose record says :attr:`KeyFrom.flushed_in`) of an object whose "
            "record writes a history column: the calls the flushed function makes after its persisting statement "
            "that lead to a history row, each read as a branch's pair at level 0 there "
            "(:mod:`bamboo.codemap.panda.keptrecorders`) -- the statement the point, the object the flushed "
            "function's own record names the arm's -- with its row and where it is taken.  TaskBuffer.updateJobs' "
            "``proxy.archiveJob(job, ...)`` (663, pin s): archiveJob's ``record_job_status_change(job.PandaID, ...)`` "
            "at 1850 records the job's row, 1392 a downstream job's.  Not walked up; empty for any other write."
        ),
    )
    #: While the build reads it: the call making the write and the function it is in.  Not dumped.
    _taker: Optional[tuple] = PrivateAttr(default=None)


class SortTest(BaseModel):
    """One ``if`` on a :class:`KeptSort`'s way: the fill (or the call handing the container on) runs only where it
    holds -- in its body -- or where it does not -- in its ``else``.  ``Setupper.update_jobs`` (pin s) fills
    ``failed_jobs`` at 164 under ``if job.jobStatus in ["failed", "cancelled"]:`` (163, *holds*), ``waiting_jobs`` at
    167 under 163 not holding and ``elif job.jobStatus == "waiting":`` (166) holding."""

    at: str = Field(..., description="The ``if``'s ``file:line``.")
    text: str = Field(default="", description="Its test as written.")
    column: str = Field(
        default="",
        description=(
            "Where the test compares an attribute of the element the way carries -- the target of the loop the fill or "
            "the handed display takes it from -- with literals: the attribute (``jobStatus``); empty for any other "
            "test (``job.notDiscardEvents() and ...``), which *text* alone says."
        ),
    )
    op: str = Field(default="", description="With *column*: ``in``, ``not in``, ``==`` or ``!=``; else empty.")
    values: list[str] = Field(
        default_factory=list, description="With *column*: the literals compared with, as written (``'failed'``)."
    )
    holds: bool = Field(..., description="True where the way runs in the ``if``'s body, False in its ``else``.")


class KeptSort(BaseModel):
    """How the container a :class:`KeptHop`'s call hands on is filled from what its function was handed: one way of
    fills, from the loop over the parameter the hop came in by, through each list filled from the one before, to the
    container the call hands -- with each ``if`` on the way (:class:`SortTest`).  ``Setupper.update_jobs`` (pin s)
    loops over ``job_list`` and fills four lists by ``job.jobStatus`` and ``job.dispatchDBlock`` (161-175): the call
    at 224 hands ``failed_jobs``, filled at 164 under 163; the call at 218 hands ``activate_jobs`` -- rebound at 199
    to ``new_activate_jobs``, filled at 197 from a loop over the ``activate_jobs`` filled at 170 under 163 and 166 not
    holding and 169 holding, in the ``else`` of 185.  A job whose status is ``'failed'`` at the loop is handed at 224
    only; the reader applies the value it knows."""

    fills: list[str] = Field(
        default_factory=list,
        description="``file:line`` of each fill (``x.append(element)``), the one in the loop over the parameter first.",
    )
    into: str = Field(default="", description="The list the first fill fills, as spelled there (``failed_jobs``).")
    tests: list[SortTest] = Field(
        default_factory=list,
        description="The ``if`` s around each fill and around the handing call, in that order, each once.",
    )


class KeptHop(BaseModel):
    """Where an object a function keeps in what it was handed (:data:`KEY_KEPT`) goes next: one caller, reached by the
    calls *via*, holding it after them -- read by the carry from the call, not by how the caller spells it.

    ``TaskRefinerBase.extractCommon`` makes ``taskSpec`` and keeps it as ``self.taskSpec``: after
    ``TaskRefiner.runImpl``'s ``impl.extractCommon(...)`` at 211, ``impl.taskSpec`` holds it, and runImpl's flushes of
    it (``updateTask_JEDI`` at 226, ..., ``registerTaskInOneShot_JEDI`` at 602) persist it -- *persisted*; a subclass's
    ``extractCommon`` calling the base keeps it in its own ``self`` again, so its hop goes one call further up.  A
    caller that keeps or returns it again has a hop of its own for each of its callers, *via* one call longer.

    So for an object a function returns (:data:`KEY_RETURNED`): each caller holds the call's value.  And for one it,
    or a caller a hop reaches, hands to a call (:data:`KEY_HANDED`): each function the call lands in holds it in a
    parameter, its writes persisting it read as a caller's are, and a call it hands it to again one hop further
    down.  ``JobGenerator.doGenerate`` makes the jobs it sets ``prodSourceLabel`` on and returns them; its caller hands
    them to ``TaskBuffer.storeJobs``, which hands each to ``insertNewJob``, whose ``INSERT`` persists it.  Each call
    handing it is a hop: ``storeJobs`` starts its ``Setupper`` holding the jobs by ``thr.start()`` at 540 or by
    ``Setupper(...).start()`` at 544, two hops into ``Setupper.run``."""

    way: str = Field(
        default="",
        description=(
            f"How the object reached *owner*: ``{HOP_KEPT}`` in what the last call of *via* handed, "
            f"``{HOP_RETURNED}`` as its value, ``{HOP_HANDED}`` in a parameter of *owner* (the call into it); empty "
            "where *open*."
        ),
    )
    via: list[str] = Field(
        default_factory=list,
        description="The calls, ``file:line``, from the call into the record's function up to *owner*'s.",
    )
    owner: str = Field(default="", description="The caller the hop ends in (``file::name``); empty where *open*.")
    held: list[str] = Field(
        default_factory=list,
        description=(
            "Where the caller's names hold the object after the call, as spelled from the carry's paths "
            "(``impl.taskSpec``); for display, not a key.  With the path a construction of the caller was handed where "
            "the object it made keeps that path whole as the field holding it -- one object: adder_gen's "
            "``self.adder_plugin.job`` and ``self.job`` (256, AdderPluginBase 43, pin s) -- which the hop up carries too."
        ),
    )
    persisted: list[KeptWrite] = Field(
        default_factory=list,
        description=(
            "The caller's writes persisting the object: a :class:`KeyFrom` with an *object* whose object, where the "
            "write takes it, holds one of the fields the record assigns as its own field."
        ),
    )
    handed_to: list[str] = Field(
        default_factory=list,
        description=(
            "The functions of the corpus (``file::name``) the caller's other calls handed the object, or a part of "
            "it, land in -- where it may be persisted a call away, as :attr:`KeyFrom.handed_to`."
        ),
    )
    open: str = Field(
        default="",
        description=f"Why the hop is not read: ``{KEPT_NO_CALL}``, ``{KEPT_NOT_A_NAME}``, ``{KEPT_TOO_DEEP}``.",
    )
    replied: str = Field(
        default="",
        description=(
            "Where the function returning the object is an API endpoint no function of the corpus calls: the route "
            "whose answer it goes into (``v1 pilot/acquire_jobs``), the hop's end -- not open, no caller to persist "
            "it.  ``getJobs`` returns an event service merge job's input copy up to ``pilot_api.acquire_jobs``, which "
            "returns it to the pilot.  Not for an object an endpoint keeps in what it was handed."
        ),
    )
    ruled_out_at: str = Field(
        default="",
        description=(
            f"For a ``{HOP_HANDED}`` hop: the first call of *via* (``file:line``) that the constants the calls before "
            "it hand rule out in its function -- ``TaskBuffer.storeJobs``' per-job insert under ``if not "
            "bulk_job_insert:`` where ``JobGenerator`` hands ``bulk_job_insert=True``; empty where none is."
        ),
    )
    sorts: list[KeptSort] = Field(
        default_factory=list,
        description=(
            "Where a call of *via* hands the object into a function that hands it on in a container it filled from "
            "what it was handed, how (:class:`KeptSort`, :mod:`bamboo.codemap.panda.keptsorts`): one entry for each "
            "way of fills the container is traced back by; empty where no call of *via* does, or the container is not "
            "traced (a fill other than an append of a loop's element, a value not made empty in the function)."
        ),
    )
    #: While the build reads it: ``(file, carry, calls)`` of a caller that hands the object on, where the hops down
    #: start (:func:`bamboo.codemap.panda.recognizers.sqlwrite._down_hops`).  Not dumped.
    _down: Optional[tuple] = PrivateAttr(default=None)


class RouteRuledOut(BaseModel):
    """A route of calls into a function that never runs (:attr:`KeyFrom.ruled_out_on`, as
    :attr:`CallReading.ruled_out_at` says it of a read)."""

    chain: list[str] = Field(..., description="``file:line`` of each call of the route, the call into the function first.")
    at: str = Field(
        ...,
        description=(
            "``file:line`` of the first call of *chain* its own function never makes on the constants the calls after "
            "it hand (an ``if`` holding it, an ``if`` before it that leaves)."
        ),
    )


class KeyFrom(BaseModel):
    """Where one row-naming term of a statement was filled from: the rows it lands on, and who named them.

    Not a node, beside :class:`RowKeySource`.  One per term of a write's ``WHERE`` that names its rows --
    ``jediTaskID=:jediTaskID``, or an ``IN`` list a helper builds, ``datasetID IN (:dataset__in)`` -- on a column
    the statement does not write, for every write statement, guarded or not; and one per term a read statement (a
    :class:`ReadSiteNode`'s) compares its own rows' column with a bind in, every row meeting it (*reads*).  Its *sources* are where the bind's
    values came from, each read by the carry: the rows of a statement of the same function
    (``prepareTasksToBeFinished_JEDI`` keys the runs of its later loop by the ``jediTaskID`` its statements at 3723
    and 3768 select), a parameter, a field of ``self``.  A reader asking which of a function's arms the rows of one of its statements
    reach takes the KeyFroms with a ``rows`` source of that statement, and the branches at *writes*' lines; one asking
    where they go after a statement reads them again takes the read KeyFroms with a ``rows`` source of it that is
    :attr:`KeySource.same_rows`, less those whose :attr:`KeySource.never_at` holds the value, and that read site's
    own way on (its ``crosses_to``, its KeyFroms' sources): joined by the reader, which can test the value there.

    Read in the same step as :attr:`RowKeySource.handed_by`, after the reach record and by the same carries, so the
    two never disagree: a RowKeySource is one per text and map, and holds what its calls' KeyFroms hold together.  A
    statement run with several texts is one KeyFrom per term, its sources every text's; a text run from several
    places is one per place, its sources the binds that reach that place.
    Not followed here: rows reaching the bind through a call (a parameter is where this function was handed them),
    and the values of the columns the statement writes.

    Two more kinds of record, of an object whose fields the function assigns (*object*).  A call of a method that
    persists what its caller changed on a spec (a flush: ``self.taskBufferIF.updateJob(job, ...)``) is a write at
    the call, one KeyFrom per term of the statement the method flushes the object's class into, as the method fills
    it: each bind of the method's own record of the term whose value is a parameter, or a part of one, read as the
    call's argument for it -- ``updateJob``'s ``PandaID=:PandaID`` is its ``job``'s field, and
    ``registerTaskInOneShot_JEDI``'s ``jediTaskID=:jediTaskID`` is its parameter ``jediTaskID``, not the spec's --
    on a column the caller does not write, where the call appends the term; and, where the method makes its
    ``WHERE`` in a loop over a dict parameter's items (``updateTask_JEDI``'s *criteria*), one per key of the dict the
    call hands it, ``jediTaskID=criteria["jediTaskID"]``.  And an object no write here persists gets one record per
    what its assigned fields reach next (*unread*: :data:`KEY_HANDED`, :data:`KEY_BOUND`, :data:`KEY_RETURNED`,
    :data:`KEY_KEPT`, :data:`KEY_NO_USE`), of no term: with none, its arms would read as known not to be on a
    statement's rows.  Its *sources* are those of the value the function gives the object's key field
    (:data:`bamboo.codemap.panda.runs.ROW_KEYS`, *attr*), read as a bind's value is: ``extractCommon``'s
    ``taskSpec.jediTaskID = jediTaskID`` at 124 is its parameter; ``storeJobs``' ``job.PandaID = new_panda_ids[...]``
    a call's value.  None where the function gives it none.
    """

    owner: str
    file: str = ""
    statement: int = Field(
        default=0,
        description=(
            "The line the write runs on -- one record per place where the function runs one text from several "
            "(``sql.Execution.calls``; ``restartTasksForContentsUpdate_JEDI``'s ``sqlTD`` at 1855, 1862 and 1914), "
            "its binds what reaches that place; a flush's, the call.  For an object no write persists, the first "
            "line its fields reach the use on (the call, the statement, the return), else the first assignment's."
        ),
    )
    deferred: str = Field(
        default="",
        description=(
            "Where the statement is stored with its binds to be run later, the mapping and key as spelled "
            "(``extracted_sqls['job']``; :attr:`bamboo.codemap.panda.sql.Execution.deferred`): it runs where the "
            "caller handed the mapping runs what it holds, not at *statement*; empty for a statement run there."
        ),
    )
    table: str = Field(
        default="", description="The table written, or read (*reads*); empty for an object no write persists."
    )
    term: str = Field(
        description=(
            "As the map reads it: ``jediTaskID=:jediTaskID``, ``datasetID IN (:dataset__in)``; empty for an object no "
            "write persists, and for an ``INSERT`` into a table with no key."
        )
    )
    keyed: str = Field(
        default="",
        description=(
            "Where the term is one the statement builds in a loop over a mapping's keys, ``{tmpKey}=:cr_{tmpKey}`` "
            "over ``updateTask_JEDI``'s *criteria*, the mapping as the function spells it: the term is one of the "
            "keys the mapping holds through the corpus's calls (:func:`bamboo.codemap.panda.sql.keyed_items`), and "
            "a run has it only where its caller's mapping holds that key.  Empty for a term the text spells."
        ),
    )
    writes: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "Each subject the statement writes (``JobSpec.jobStatus``, as a junction's subject), with the lines it "
            "writes that subject's values on -- a junction's :attr:`Branch.line` or one of its "
            ":attr:`Branch.other_lines`: a junction is one per subject and owner, its branches gathered from every "
            "statement writing it, and these say which are this statement's."
        ),
    )
    through_holes: list[str] = Field(
        default_factory=list,
        description=(
            "Where an assignment *writes* or the binds hold is on *object* only perhaps: the holes its object met "
            "(``owner:line why``) and where it stopped, *object* having come out of a call "
            "(:func:`bamboo.codemap.objects.assigns_reaching`).  Empty where each is known to be on it."
        ),
    )
    unread: str = Field(
        default="",
        description=(
            f"Empty, or why the term's values were not read: ``{KEY_NO_MAP}`` / ``{KEY_NO_BIND}`` / "
            f"``{KEY_IN_CALLEE}``; for an object no write persists, what its fields reach: ``{KEY_HANDED}`` (see "
            f"*handed_to*) / ``{KEY_BOUND}`` / ``{KEY_RETURNED}`` / ``{KEY_KEPT}`` / ``{KEY_NO_USE}``."
        ),
    )
    sources: list[KeySource] = Field(default_factory=list)
    only_where: list[RowsWhere] = Field(
        default_factory=list,
        description=(
            "For each ``rows`` source handed on through hand-ons (:attr:`KeySource.through_hand_ons`), each test on "
            "the way to such a hand-on that compares a row's column with constants -- the source's rows' or another "
            "read site's -- under which alone those rows are handed on (:class:`RowsWhere`).  A test that is one way "
            "of an ``or``, or under a ``not``, is not read.  On the record, not on each source: a source is a way's "
            "end the held records repeat."
        ),
    )
    each_element: bool = Field(
        default=False,
        description=(
            "The term compares its column with each element of its bind's value, not the value: an ``IN`` list the "
            "corpus's helper spells as one placeholder from a sequence (``status IN (:old___in)`` from "
            "``oldStatus``).  *sources* say where each sits in that sequence (:attr:`KeySource.paths`), so the "
            "element is the sequence's ``[*]``.  False where each bind is one value -- a flush's, a list literal "
            "the call hands split into its elements."
        ),
    )
    flushed_in: str = Field(
        default="",
        description=(
            "A flush's (a write at a call): the method whose statement persists the object (``file::name``), its "
            "own KeyFroms the terms were read from -- the call may reach it through forwarders.  Empty for any "
            "other record."
        ),
    )
    flushed_lines: list[int] = Field(
        default_factory=list,
        description="A flush's: the lines of the statements of *flushed_in* whose records the term was read from.",
    )
    kept_hops: list[KeptHop] = Field(
        default_factory=list,
        description=(
            f"Where *unread* is ``{KEY_KEPT}`` or ``{KEY_RETURNED}``: where the object goes in the callers, and where "
            f"it is ``{KEY_HANDED}`` or a caller hands it on, in the functions the calls land in (:class:`KeptHop`), "
            "one per function reached; empty for any other record."
        ),
    )
    reads: bool = Field(
        default=False,
        description=(
            "A term of a statement that reads rows (its read site's run): *writes* empty, no *object* nor *new_row*; "
            "*routes* as a write's.  Its sources say which rows the statement is asked for by."
        ),
    )
    some_rows: bool = Field(
        default=False,
        description=(
            "A read term (*reads*) a row the statement returns need not meet: one way of an ``OR`` -- "
            "``getTasksToBeFinished_JEDI``'s ``tabT.jediTaskID>=tabA.min_jediTaskID OR tabT.jediTaskID IN (...)`` "
            "-- under a ``NOT``, or one only some runs append.  False where every row it returns meets the term."
        ),
    )
    attr: str = Field(
        default="",
        description=(
            "The term's column as a subject, ``JediTaskSpec.jediTaskID``, where *table*'s spec class has it; for an "
            "object no write here persists, its key field the function gives a value (the *sources*), or, where it "
            "gives none, the column its row is picked by (*tied_at*)."
        ),
    )
    tied_at: str = Field(
        default="",
        description=(
            "For an object no write here persists whose key the function gives no value: ``file:line`` of the call "
            "handing the value its row is picked by, where every write of it here is tied there "
            "(:attr:`WriteFrom.row_keys`, the same tie).  *attr* is that column and *sources* the ways of that "
            "value, read on through a field of the object it is kept in (bound once, from a parameter of the "
            "method binding it: :class:`FieldFrom`), that parameter's callers (:class:`ParameterFrom`) and, for "
            "an element, what a container made empty is filled with -- ``FinisherThr.run`` 761's ``job`` is picked "
            "by an element of ``ids`` at 658, the rows of ``lockJobsForFinisher``'s select at 900 through "
            "``FinisherThr.ids``.  Empty, with no *sources*, where a way does not end at a source a reader takes "
            "(a parameter or field of the function, a constant, a statement's rows), or an element's way does not "
            "end at a statement's rows."
        ),
    )
    tied_through: list[str] = Field(
        default_factory=list,
        description=(
            "With *tied_at*: the fields of an object the *sources* are carried in on their ways, each as "
            "``file::Class.field`` (its :class:`FieldFrom`), from the key back to the sources -- "
            "``datasetManager.py::main.FinisherThr.ids`` for ``FinisherThr.run`` 761.  Empty where none."
        ),
    )
    object: str = Field(
        default="",
        description=(
            "The object whose fields the write persists -- ``job`` of ``execute(sql, job.valuesMap())``, of "
            "``updateJob(job, ...)`` -- or none does; empty for a term of a bind map.  *writes* has the subjects the "
            "function assigns on it that reach the write (the map, the call), or the use *unread* names."
        ),
    )
    takes: str = Field(
        default="",
        description=(
            f"Where a write persists *object*: which of its fields it takes -- ``{TAKES_ALL}`` (``valuesMap()``), "
            f"``{TAKES_CHANGED}`` (``valuesMap(onlyChanged=True)``, a flush's ``bindUpdateChangesExpression()``: a "
            f"field is written only where it changed on the object), ``{TAKES_EITHER}`` (the statement runs with maps "
            "of both kinds).  Empty for any other record, and where the map is not read."
        ),
    )
    drops: list[str] = Field(
        default_factory=list,
        description=(
            "Where a write persists *object*: the fields it takes back out before writing, whatever changed -- a "
            "flushed method's ``resetChangedAttr(\"jediTaskID\")`` (``updateTask_JEDI``)."
        ),
    )
    handed_to: list[str] = Field(
        default_factory=list,
        description=(
            f"Where *unread* is ``{KEY_HANDED}``: the functions of the corpus the calls land in (``file::name``, as a "
            "junction's owner) -- where the object may be persisted."
        ),
    )
    new_row: Optional[bool] = Field(
        default=None,
        description=(
            "On every KeyFrom of an ``INSERT`` (one per key column of its table, dated ones left out): ``True`` where "
            "the statement makes the row, ``False`` where it writes one that was a row of the table's class before "
            "(moved within its class, or rewritten), ``None`` where that is not read; always ``None`` for any "
            "other statement.  Its why is *new_row_by*."
        ),
    )
    new_row_by: str = Field(
        default="",
        description=(
            f"``{NEW_ROW_SEQUENCE}`` / ``{NEW_ROW_RETURNING}`` / ``{NEW_ROW_LITERAL}`` / ``{NEW_ROW_COMPUTED}`` / "
            f"``{NEW_ROW_OTHER_CLASS}`` (new); ``{NEW_ROW_MOVED}`` / ``{NEW_ROW_REWRITTEN}`` (not new); "
            f"``{NEW_ROW_HANDED}`` / ``{NEW_ROW_UPSERT}`` / ``{NEW_ROW_NO_KEY}`` / ``{NEW_ROW_UNREAD}`` (not said)."
        ),
    )
    new_row_line: Optional[int] = Field(
        default=None,
        description=(
            "Where *new_row_by* is read: the statement selecting the sequence, the one returning the key, the value "
            "computed or carried, the delete -- or the ``INSERT`` itself."
        ),
    )
    new_row_at: str = Field(
        default="",
        description=(
            "Where the key of an object of the table's class handed in or held was given its value, as "
            "``file:line``, read by :func:`bamboo.codemap.panda.recognizers.sqlwrite.handed_births`: an assignment of "
            "the key's field on that object before the statement -- in the function, else in each caller before its "
            "call (``storeJobs``' ``job.PandaID = new_panda_ids[idxJob]`` at ``TaskBuffer.py:358`` for "
            "``insertNewJob``'s ``INSERT``).  Empty where the mark is read in the function itself (*new_row_line*)."
        ),
    )
    routes: int = Field(
        default=0,
        description=(
            "How many routes of calls the corpus's calls place into the function (``Calls.routes``).  0 where no call "
            "is placed at it -- an entry point, a thread's ``run``, a daemon's ``main`` started by configuration, a "
            "class read as a value -- and *routes_open* is then true: it says nothing of whether the write runs."
        ),
    )
    routes_open: bool = Field(
        default=False,
        description=(
            "Whether a route the write may run on may be missing from *routes*: a call by the function's name, or "
            "by a forwarder's, placed nowhere, or the function reached from outside the corpus (``Calls.missed``) -- "
            "beyond a call handing only a part of a parameter (``Calls.routes``' *parts*), only where a route "
            "through that call is not in *out_on* by what lies on the function's side of it (the constants it "
            "hands, a call before it ruled out): no constant crosses a part, so every route a call not placed "
            "beyond it would make is out too."
        ),
    )
    out_on: list[list[str]] = Field(
        default_factory=list,
        description=(
            "The routes on which the write never runs: each the calls of one route as ``file:line``, the call into "
            "the function first, where every place the write runs from (each call running the text with its map, a "
            "flush's call, an object's uses) is ruled out by the constants the route hands the function's flag "
            "parameters -- an ``if`` holding it, an ``if`` before it that leaves.  A flag the function binds again "
            "rules nothing out.  All of *routes* with *routes_open* false: no placed caller runs it (``retryJob``'s "
            "old-row ``UPDATE`` under ``if not getNewPandaID``, every caller handing ``True``).  A route ruled out at "
            "one of its calls (*ruled_out_on*) is here too: the function is never entered on it."
        ),
    )
    ruled_out_on: list["RouteRuledOut"] = Field(
        default_factory=list,
        description=(
            "Of *routes*, those ruled out at one of their own calls (:class:`RouteRuledOut`): a call of the route its "
            "function never makes on the constants the calls after it hand, so the route never runs -- "
            "``insertNewJob``'s write by ``TaskBuffer.storeJobs`` 455 from ``JobGenerator`` 845, which hands "
            "``bulk_job_insert=True`` to 455's ``if not bulk_job_insert:``.  Each is in *out_on* as well."
        ),
    )
    #: The binds to read *sources* from, ``(func, file, [sql.Bind])``; the step after the reach record reads them.
    _binds: Optional[tuple] = PrivateAttr(default=None)
    #: ``(func, [node, ...])``: where the write runs from -- the calls running its text with its map, a flush's call,
    #: an object's uses -- for *routes* / *out_on* (``sqlwrite.attach_routes``).
    _runs: Optional[tuple] = PrivateAttr(default=None)
    #: The runs of its statement (``sql.Execution``) a term's record was read from: which of *_runs*' calls a source's
    #: value is handed to (``never_at``).
    _executions: list = PrivateAttr(default_factory=list)
    #: An ``INSERT``'s, what decides *new_row* beside the sources: see :class:`~bamboo.codemap.panda.recognizers.
    #: sqlwrite._Insert`.
    _insert: Optional[Any] = PrivateAttr(default=None)
    #: ``(object as spelled, its class, the calls taking it -- its valuesMap() calls, or the flush call --, the
    #: attributes the write takes back out)`` where a write persists *object*: the step after the reach record adds to
    #: *writes* the subjects the function assigns on it that reach one of those calls.
    _object: Optional[tuple] = PrivateAttr(default=None)
    #: Where *unread* is :data:`KEY_KEPT`: ``{parameter: paths}`` where its assigned fields sit in what the function
    #: was handed, as the carry's ``kept()`` reads them -- the start of *kept_hops*.
    _kept: Optional[dict] = PrivateAttr(default=None)


class TableRecord(BaseModel):
    """What the schema and the corpus say of one table the corpus names -- the kind of row it holds, how a row is
    named, where it goes when it is old, and when it was made -- for a reader asking rows of it (the live-case
    harness's fetch).  One per table an entity, a read site or a family names, folded to lower case; a table only
    the DDL names (``jobsWaiting4``) has none.  A report beside the nodes, not a node.

    Which of a class's tables is live and which is its archive is the reader's: a family's tables the corpus
    inserts into, and those holding the class's rows it does not (``jobsArchived``, which the schema's own
    procedure fills from ``jobsArchived4``; ``filesTable_ARCH``) -- the procedure is not read.
    """

    name: str = Field(..., description="The table, lowered: ``jobsarchived4``.")
    spellings: list[str] = Field(default_factory=list, description="How the corpus spells it.")
    schema_names: list[str] = Field(
        default_factory=list,
        description="The schemas whose DDL creates it (``ATLAS_PANDA``, ``ATLAS_PANDAARCH``); empty where none does.",
    )
    key: list[str] = Field(default_factory=list, description="Its primary key's columns, lowered; empty where none.")
    identity: list[str] = Field(
        default_factory=list,
        description="The columns naming its row: *key* less dated ones (``jobsArchived4``: ``pandaid``).",
    )
    identity_attrs: list[str] = Field(
        default_factory=list,
        description="*identity* as *rows_of*'s attributes, where it has one: ``JobSpec.PandaID``.",
    )
    partition_kind: str = Field(default="", description="``range``, ``list`` or ``hash``; empty where not partitioned.")
    partitioned_by: list[str] = Field(
        default_factory=list, description="The DDL's ``PARTITION BY`` columns, lowered: ``modificationtime``."
    )
    partitioned_by_attrs: list[str] = Field(
        default_factory=list,
        description="*partitioned_by* as *rows_of*'s attributes, where it has one: ``JobSpec.modificationTime``.",
    )
    rows_of: str = Field(
        default="",
        description=(
            "The spec class every attribute of which is one of its columns -- it holds that class's rows "
            "(``jobsArchived``, ``filesTable_ARCH``); not ``jobParamsTable``, three columns keyed by a job's.  "
            "Empty where none, or more than one, is."
        ),
    )
    spec_class: str = Field(default="", description="The class the build learned the table holds, as entities say.")
    inserted: bool = Field(default=False, description="A corpus ``INSERT`` writes it (its entity's *created_by*).")
    family: list[str] = Field(
        default_factory=list,
        description=(
            "The other tables a ``SELECT``'s ``UNION`` arms read in its place -- the same alias, or the arm's one "
            "source -- joined across statements, lowered: ``jobsarchived4``'s are ``jobsactive4``, "
            "``jobsarchived``, ``jobsdefined4``.  Not a line's texts choosing a table by an ``if`` (they choose "
            "other kinds of rows as well), nor a ``WITH`` name."
        ),
    )
    creation: list[str] = Field(
        default_factory=list,
        description=(
            "*rows_of*'s attributes set when a row is made and never after: every write of it is in an ``INSERT`` "
            "and puts the time now (``JobSpec.creationTime``, ``JediTaskSpec.creationDate``)."
        ),
    )
    history_of: str = Field(
        default="",
        description=(
            "The subject whose past values its rows are, one row per change (``jobs_StatusLog``: "
            "``JobSpec.jobStatus``), as :data:`bamboo.codemap.panda.runs.HISTORY_TABLES` names them; empty for "
            "another table."
        ),
    )
    references: list["TableReference"] = Field(
        default_factory=list,
        description=(
            "The foreign keys the schema declares on it (:func:`bamboo.codemap.panda.sqltext.read_references`), "
            "sorted: ``jedi_datasets``' ``jeditaskid`` holds a ``jedi_tasks`` row's ``jeditaskid``.  Not the joins "
            "the corpus writes."
        ),
    )
    column_values: list["ColumnValues"] = Field(
        default_factory=list,
        description=(
            "For each column of *rows_of* the map reads writes of (:attr:`MapFragment.set_froms`), the values those "
            "writes put and whether they are all (:class:`ColumnValues`): which statuses a row of this table can be "
            "in, by column.  Empty where the table holds no spec class's rows."
        ),
    )


class ColumnWrite(BaseModel):
    """One statement writing a table's column, as :class:`ColumnValues` folds it: the values it puts, and why the rest
    are not read."""

    owner: str = Field(description="The function running the write (``file::name``), as :attr:`SetFrom.owner`.")
    statement: int = Field(description="The line the write runs on, as :attr:`SetFrom.statement`.")
    new_row: Optional[bool] = Field(
        default=None, description="As :attr:`SetFrom.new_row`: True an insert's, False an update's, None either."
    )
    values: list[str] = Field(
        default_factory=list,
        description="The values its literal, or its ways' constant ends, put -- as a print shows them: ``holding``.",
    )
    open: list[str] = Field(
        default_factory=list,
        description=(
            "Why some of its values are not read: each way's end that is no constant (``parameter jobStatus``, "
            "``rows ...@227``), each stop, or the write's own kind where it is neither a literal nor a way "
            "(``expression attemptNr+1``, ``column status``).  Empty where every value it puts is in *values*."
        ),
    )
    excludes: list[str] = Field(
        default_factory=list,
        description=(
            "Of its column's candidates (:attr:`ColumnValues.never`) not in *values*, those it cannot put although it "
            "is open (:mod:`bamboo.codemap.excluded`): a test on the way rules the value out -- the table its text "
            "names picked by one (``ppEventServiceJob`` 5327's jobsActive4 text never runs with ``defined``) --, or "
            "every way ends where it cannot hold it, up through the callers (``updateJobStatus`` 241's "
            "``jobStatus``, past ``pilot_api.update_job``'s ``VALID_JOB_STATES``).  Empty where it is not open."
        ),
    )


class ColumnValues(BaseModel):
    """What one column of a table holds by the writes the map reads of it (:class:`SetFrom`): the values they put,
    and whether those are all.

    ``jobsActive4``'s ``jobStatus`` is written ``holding`` (``finalizePendingJobs``), ``sent`` (``getJobs``),
    ``activated`` and ``throttled`` (the throttling updates) ..., and open by ``updateJobStatus`` 241 (its parameter
    ``jobStatus``, the pilot's report) and ``updateJob`` 539 (the object its caller hands).  The writes are those
    :attr:`MapFragment.set_froms` holds -- of the columns some guard reads -- so a column no guard reads has none.  A
    write by text the map does not read as a statement is not among them.
    """

    attribute: str = Field(description="The column as its table's spec class names it: ``JobSpec.jobStatus``.")
    column: str = Field(description="The column, lowered: ``jobstatus``.")
    values: list[str] = Field(default_factory=list, description="Every value *writes* put, sorted.")
    closed: bool = Field(
        default=False,
        description=(
            "Whether *values* are every value the column holds: the corpus inserts the table's rows "
            "(:attr:`TableRecord.inserted`; rows the schema's procedure copies in carry values no write here puts) "
            "and no write has an *open*."
        ),
    )
    writes: list[ColumnWrite] = Field(default_factory=list, description="Each statement writing it, by owner and line.")
    never: list[str] = Field(
        default_factory=list,
        description=(
            "The candidates no write of this table puts: the values any write of the same attribute puts, on any "
            "table, that are in no write's *values* here and that every open write here excludes "
            "(:attr:`ColumnWrite.excludes`); empty where the corpus does not insert the table's rows.  "
            "``jobsActive4``'s ``jobStatus`` holds ``defined`` only if some write puts it there.  A write whose "
            "table is named at run time counts as an open write of each such table holding the column.  Read off "
            "the writes whose statement text the map reads: a statement it cannot read at all is not among them."
        ),
    )


class TableReference(BaseModel):
    """One foreign key of a table (:attr:`TableRecord.references`): its *columns* hold the values of *table*'s
    *table_columns*, ``columns[i]`` that of ``table_columns[i]`` and ``attrs[i]`` that of ``table_attrs[i]`` -- so a
    composite one is followed a column at a time: ``jedi_dataset_contents``' ``(jeditaskid, datasetid)`` reference
    ``jedi_datasets``', whose ``jeditaskid`` references ``jedi_tasks``'.  The referenced columns are as declared;
    whether they are the referenced table's identity is the reader's to compare (:attr:`TableRecord.identity`)."""

    columns: list[str] = Field(..., description="This table's columns, lowered, in the order declared.")
    attrs: list[str] = Field(
        default_factory=list,
        description=(
            "Each of *columns* as :attr:`TableRecord.rows_of`'s attribute (``JediDatasetSpec.jediTaskID``), ``\"\"`` "
            "where it has none; empty where the table holds no class's rows."
        ),
    )
    table: str = Field(..., description="The table referenced, lowered: ``jedi_tasks``.")
    table_columns: list[str] = Field(..., description="Its columns, lowered, in the order declared.")
    table_attrs: list[str] = Field(
        default_factory=list,
        description="Each of *table_columns* as the referenced table's rows' class's attribute, as *attrs*.",
    )


#: Why a value filling an endpoint's term is no parameter of the endpoint (:attr:`EndpointFill.why`): a literal; a
#: field of ``self``; what a call of the corpus returns; a value that is no path -- an expression, or a builtin's
#: value that holds none of what it is handed as it is (``len(x)``); a call that does not say what it hands the
#: parameter (``*args``, a function handed to be called); a name no record or statement says the value of; the
#: term's own values not read (:attr:`KeyFrom.unread`); a source of another kind (a module's or an object's
#: attribute, a value not known); past :data:`bamboo.codemap.panda.endpoints.MAX_STEPS` steps.
FILL_CONSTANT = "constant"
FILL_SELF = "self"
FILL_RESULT = "result"
FILL_VALUE = "value"
FILL_NOT_SAID = "not_said"
FILL_UNREAD = "unread"
FILL_TERM = "term"
FILL_OTHER = "other"
FILL_CUT = "cut"


class EndpointFill(BaseModel):
    """What fills one term of a statement an endpoint runs, followed up the calls from the endpoint: one of its own
    parameters, the rows of another statement it runs, or why neither.

    Each way from the endpoint to the statement's function (every call between functions of the closure, not only
    :attr:`EndpointRead.way`), each call read where it is made -- the argument it hands the parameter, as the
    arguments bind (:func:`bamboo.codemap.calls.bind`) -- and each name through the bindings that reach it
    (:class:`PathBinding`), or the statement binding it where none is recorded.  A builtin conversion is the value
    it converts (``task_id = int(task_id)``), a builtin keeping the elements of what it is handed is those elements
    (``list(...)``, the keys of ``dict.fromkeys(...)``), an element of ``a + b`` is one of either's, and an empty
    literal holds nothing to fill a term with.  A term's source of rows (:attr:`KeySource.via`) is the endpoint's
    where the endpoint reads that statement and every call the rows come by is one of its closure's: not rows
    another caller hands down (``peekJob``'s own, re-read by the watcher's retry).
    """

    parameter: str = Field(
        default="",
        description=(
            "The endpoint's parameter, and the steps into it to the value: ``job_ids[*]``, an element of "
            "``job_ids``; ``task_id``."
        ),
    )
    rows: str = Field(
        default="",
        description="The :class:`ReadSiteNode` of another statement of :attr:`Endpoint.reads` whose rows fill it.",
    )
    attr: str = Field(
        default="",
        description="The field of what is there the value is, where the term's source says (:attr:`KeySource.attr`).",
    )
    why: str = Field(default="", description="Where neither *parameter* nor *rows*: one of the ``FILL_*`` codes.")
    at: str = Field(default="", description="``file:line`` where *why* was met; empty for the term's own.")


class EndpointTerm(BaseModel):
    """One row-naming term of a statement an endpoint runs: a read :class:`KeyFrom` of the statement."""

    term: str = Field(description="As the KeyFrom reads it: ``PandaID=:PandaID``.")
    table: str = Field(description="The KeyFrom's table, as the source spells it.")
    attr: str = Field(default="", description="The term's column as a subject, where the table's spec class has it.")
    fills: list[EndpointFill] = Field(
        default_factory=list, description="What fills it from the endpoint, one per value read, sorted."
    )


class EndpointRead(BaseModel):
    """A statement reading rows that an endpoint's calls reach: one per statement of :attr:`Endpoint.reads`."""

    site: str = Field(description="The :class:`ReadSiteNode`'s name: ``panda:<owner>@<line>``.")
    function: str = Field(
        description="The :attr:`ReachNode.owner` of the function holding the statement, ``file::Class.method``."
    )
    tables: list[str] = Field(
        default_factory=list,
        description=(
            "The tables the statement reads, as :attr:`TableRecord.name` (lowered): what kind of rows each holds, "
            "live, archive (:class:`TableRecord`'s rule) or a subject's history (:attr:`TableRecord.history_of`), "
            "is the table's record."
        ),
    )
    terms: list[EndpointTerm] = Field(default_factory=list, description="The statement's row-naming terms.")
    way: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line`` of each call from the endpoint to the statement's function, the first call first, as "
            ":attr:`ReachWrite.chain`: one way, the fewest calls; empty in the endpoint itself."
        ),
    )
    returned: list[str] = Field(
        default_factory=list,
        description=(
            "Where the statement's rows are in what the endpoint's function returns -- its answer -- as the walk "
            "carrying them back up the calls reads it (:func:`bamboo.codemap.panda.recognizers.sqlwrite."
            "attach_crossings`), spelled as :attr:`KeySource.paths`: ``()`` the value itself, else its steps "
            "(``['data']``, ``[*]``, ``.Files``; ``[key]`` a dict's keys, ``.*`` any field).  ``generate_response`` "
            "puts its data under ``['data']``.  A part of the rows here reads as them, and a path may be one a run "
            "never takes: a branch on the value's type is read both ways.  A return the constants on the endpoint's "
            "way rule out is not taken -- ``task/get_detailed_info`` leaves ``include_resolve_status`` ``False``, and "
            "``get_task_details_json`` returns its 3-tuple only if it is true.  Empty where it returns none of them -- "
            "``job/kill``'s ``peekJob`` -- as far as *returned_open* says."
        ),
    )
    returned_open: list[str] = Field(
        default_factory=list,
        description=(
            "``owner:line`` of each hole that walk met in a function of the endpoint's closure, as "
            ":attr:`Endpoint.holes` spells them: a call handed a part of the rows that no reading places, or a "
            "caller the rows may be returned to that it cannot place -- where more of them may come back than "
            "*returned* says."
        ),
    )
    returned_columns: list[str] = Field(
        default_factory=list,
        description=(
            "Where *returned* is not empty: the columns of the rows that reach the answer, as subjects "
            "(``JediTaskSpec.status``; ``table.column`` where the table has no spec class), each select item walked "
            "alone from the statement to the answer as *returned*'s walk goes (:func:`bamboo.codemap.panda."
            "recognizers.sqlwrite.returned_columns`).  ``task/get_status`` returns ``JediTaskSpec.status``."
        ),
    )
    returned_all: bool = Field(
        default=False,
        description="Whether every item of the statement's select list reaches the answer: the rows go whole.",
    )
    returned_columns_open: str = Field(
        default="",
        description=(
            "Why the select list was not walked item by item, so *returned_columns* is not all there is: none is "
            "read, it takes columns through an interpolation (a spec's ``columnNames()``), it is ``*``, or no item is "
            "placed where the rows arrive (``getClobObj``'s pair).  Empty where every item was walked."
        ),
    )


class EndpointWrite(BaseModel):
    """A statement writing rows that an endpoint's calls reach: one per statement and kind of :attr:`Endpoint.writes`."""

    function: str = Field(description="The :attr:`ReachNode.owner` of the function running it.")
    line: int = Field(description="The line of the call that runs it.")
    kind: str = Field(description="``insert``, ``update``, ``delete`` or ``merge``, as the statement's text reads.")
    tables: list[str] = Field(default_factory=list, description="The tables it writes, lowered.")
    values: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "Column -> the constants the endpoint's way puts in it, as ``repr`` spells them: a literal in the "
            "statement, or a bind each of whose values is a constant on the way -- a literal, a parameter every "
            "call on the way hands the same one, a module's constant, an f-string of those.  "
            "``async_requests``' ``request_type``: ``'grep'`` on ``submit_grep_request``.  A column not here is not "
            "said."
        ),
    )


class EndpointChange(BaseModel):
    """A call of an endpoint's closure that changes something beside PanDA's tables, as
    :func:`bamboo.codemap.callfacts.change` reads it: a file made, changed or removed, a process started, a call into
    another system's package."""

    kind: str = Field(
        description="``file``, ``process`` or ``system`` (:data:`bamboo.codemap.callfacts.CHANGE_FILE` ...)."
    )
    system: str = Field(
        default="",
        description=(
            "``system``: which, as :data:`bamboo.codemap.callfacts.OTHER_SYSTEMS` names it -- ``DDM / Rucio``, "
            "``message broker``, ``iDDS``, ``HTTP``."
        ),
    )
    callee: str = Field(
        description="What is called, by its module: ``os.remove``, ``open 'w'``, ``rucio.client.Client``."
    )
    function: str = Field(description="The :attr:`ReachNode.owner` of the function making the call.")
    line: int = Field(description="The call's line.")


#: How a hole of an endpoint's closure is bounded by its callee's name (:attr:`EndpointHole.bound`).
HOLE_CLOSED, HOLE_MAY_CHANGE, HOLE_OPEN = "closed", "may_change", "open"


class EndpointHole(BaseModel):
    """One of :attr:`Endpoint.holes`, bounded by its callee's name as the reach record bounds a mover's
    (:meth:`bamboo.codemap.reach.ReachGraph.reach`, ``closed_by_name``): ``x.f(...)`` lands at a function of the
    corpus named ``f``, if in the corpus at all -- here asked whether one may write a table or change something
    (:class:`EndpointChange`), not a mover's arm."""

    at: str = Field(description="``owner:line``, as :attr:`Endpoint.holes` spells it.")
    callee: str = Field(description="The called expression, as :attr:`ReachHole.callee`.")
    why: str = Field(
        default="",
        description=(
            "As :attr:`ReachHole.why`: why no reading places it -- for an ``open`` one, whether a value is handed to "
            "whoever takes it from a queue (``DBProxyPool.putProxy``'s pool) or a callee is chosen at run time."
        ),
    )
    bound: str = Field(
        description=(
            "``closed``: no function of the corpus of the name, nor any call they make, writes a table or changes "
            "anything, nor leaves a hole no name bounds (a name no function has is no hole: the reach record "
            "settles it, ``no_runtime_methods``); ``may_change``: one of them may (*through*); "
            "``open``: no name bounds it -- a local or a parameter called, a callee chosen at run time, whoever "
            "takes a queue's value, a statement not read."
        )
    )
    through: list[str] = Field(
        default_factory=list,
        description="``may_change``: the functions of the name that may, by :attr:`ReachNode.owner`.",
    )
    held_by: list[str] = Field(
        default_factory=list,
        description=(
            "``closed`` on this endpoint's objects where the name may: the call is on a field of the object its "
            "method runs on, and every object the endpoint's calls run it on was built -- ``file:line`` of each "
            "construction -- with a function whose declared value fills the field with a builtin.  "
            "``CachedObject.get``'s ``self.cachedObj.get(...)`` on the cache ``async_process_api`` builds with "
            "``get_special_dispatch_params``, a ``tuple[bool, dict[str, Any]]`` whose dict the field keeps."
        ),
    )


class Endpoint(BaseModel):
    """A function the server runs for a request, and the statements reading rows its calls reach.

    Read off the server's routing (:mod:`bamboo.codemap.panda.endpoints`): ``/api/v1/job/get_status_history``
    runs ``job_api.py``'s ``get_status_history``.  *reads* is what the reach record's closure from it holds, walked as
    :meth:`~bamboo.codemap.reach.ReachGraph.reach` walks; a statement past one of *holes* is not in it.
    """

    route: str = Field(description="``<module>/<method>`` as the URL names it: ``job/get_description_incl_archive``.")
    version: str = Field(description="The API version the URL names: ``v1``.")
    function: str = Field(description="The :attr:`ReachNode.owner` the server calls.")
    closure: int = Field(default=0, description="How many functions its calls reach, itself included.")
    holes: list[str] = Field(
        default_factory=list,
        description="``owner:line`` of each :class:`ReachHole` in the closure: a call that may go where no edge says.",
    )
    shut: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line`` of each call left out of the closure because a constant every way hands a parameter "
            "rules it out (:func:`bamboo.codemap.panda.endpoints._shut`): ``get_task_details_json``'s "
            "``_resolve_parent_task_id`` under ``if resolve_parent:``, for ``task/get_detailed_info``."
        ),
    )
    reads: list[EndpointRead] = Field(default_factory=list)
    writes: list[EndpointWrite] = Field(
        default_factory=list,
        description=(
            "Every statement writing rows a function of the closure runs -- an ``INSERT``, ``UPDATE`` or ``DELETE`` "
            "(:func:`bamboo.codemap.panda.sqltext.creates` / ``updates`` / ``deletes``) -- however it is guarded: "
            "the closure is where the calls can go, not where a request makes them go.  A write past one of "
            "*holes* is not here; ``job/kill`` writes, ``job/get_description_incl_archive`` does not.  A ``MERGE`` "
            "too (:func:`bamboo.codemap.panda.sqltext.merges`), none in the corpus today."
        ),
    )
    changes: list[EndpointChange] = Field(
        default_factory=list,
        description=(
            "Every call of the closure changing something beside PanDA's tables -- a file, a process, another "
            "system -- however it is guarded, as *writes* are; one past one of *holes* is not here.  "
            "``file_server/upload_cache_file`` writes the cache file and posts to HTTP; ``job/kill`` reaches Rucio, "
            "iDDS and the message broker."
        ),
    )
    hole_bounds: list[EndpointHole] = Field(
        default_factory=list,
        description=(
            "Each of *holes*, bounded by its callee's name: which may hide a write or a change.  What a reader may "
            "call without changing anything is its own definition, read off *writes*, *changes* and these."
        ),
    )
    services: list[ServiceRun] = Field(
        default_factory=list,
        description=(
            f"The services whose processes run it ({SERVICE_ROUTED!r}): each whose entry is the server whose routing "
            "names it -- panda_httpd.service's WSGI daemons running ``pandaserver/server/panda.py``."
        ),
    )


class CoverageStat(BaseModel):
    """Per-file extraction coverage for one slice.

    Reported per file rather than as a slice average: the filter-chain idiom
    ranges from 26 occurrences to none across sibling broker files, and a mean
    would bury that variance under the slices whose recognizers depend only on
    Python syntax and so match near-perfectly everywhere.
    """

    slice_name: str
    file: str
    candidates: int = 0
    explained: int = 0

    @property
    def ratio(self) -> float:
        return self.explained / self.candidates if self.candidates else 1.0


class MessageRead(BaseModel):
    """Where a message's receiver binds a key of it: ``task_id = int(msg_dict["taskid"])`` at 109."""

    key: str = Field(description="The message's key: ``taskid``.")
    line: int = Field(description="The binding's line in the receiver.")
    name: str = Field(description="The name it binds: ``task_id``.")


class WriteBind(BaseModel):
    """A column a write statement sets to a bind itself, and the bind: the printed map's entry of that key is the value
    the column was written with."""

    column: str = Field(
        description="The column, as a junction's subject names it: ``JediTaskSpec.modificationTime``, ``T_TASK.status``."
    )
    bind: str = Field(description="The bind, the printed map's key: ``:updateTime``, ``:modificationTime``.")


class WritePrint(BaseModel):
    """Where a write statement's values print: a logging call of its function prints its text and the bind map it runs
    with (:class:`PrintedBy`, the reading a read statement's prints have), so a run's line of that print holds the
    values the statement ran with.

    ``updateTask_JEDI`` logs ``sqlU + sql + comment + str(varMap)`` the line before it executes ``sqlU + sql +
    comment`` with ``varMap``, the map holding the task's changed fields (``taskSpec.valuesMap(useSeq=False,
    onlyChanged=True)``): a run's line says ``':modificationTime': datetime.datetime(...)``, the value the row's
    ``modificationTime`` was written with -- the arm at 1441 or the one at 1443, whichever ran.
    ``updateTaskStatusByContFeeder_JEDI`` sets ``modificationTime=:updateTime``, filled at 1352, 1373 or 1379 by the
    branch: the printed ``:updateTime`` is the one the run wrote.  Said of the statement, not of an arm: which arm
    filled an entry is the run's, and a reader needing the value needs only the statement's.

    The map printed is the map executed (:class:`PrintedBy` holds only where nothing rebinds or changes it between),
    and a bind's name in the text and its key in the map are one bind of that call, so the entry of *bind* is the
    column's value.  A print ``before`` the execute says the statement was run with these values, not that it changed
    a row: the row count (:attr:`Branch.count_prints`) and the lines after say that.  Where the map is an object's
    ``valuesMap(onlyChanged=True)``, an attribute is in it only where it changed on the object, and so is its column in
    the ``SET`` (``bindUpdateChangesExpression()``): an attribute's key missing from a run's line says the statement
    did not write that column.
    """

    owner: str = Field(description="``file::name`` of the function running the write, as :attr:`KeyFrom.owner`.")
    statement: int = Field(description="The line of the call running it, as :attr:`KeyFrom.statement`.")
    table: str = Field(description="The table written, as the statement names it.")
    printed_by: list[PrintedBy] = Field(description="The prints of its text and the map it runs with.")
    binds: list[WriteBind] = Field(
        default_factory=list,
        description=(
            "Each column the text sets to a bind itself (``status=:status``; not ``attemptNr=attemptNr+:inc``), and, "
            "where the map is an object's (*object_map*), each attribute of its class the text does not spell, bound "
            "by the key form its class's ``valuesMap`` stores (:func:`progress.spec_map_keys`).  Empty where neither "
            "is read: the print is said, no value is."
        ),
    )
    object_map: str = Field(
        default="",
        description="Where the map is an object's ``valuesMap(...)`` -- copied or bound -- the object as spelled: ``taskSpec``.",
    )
    only_changed: bool = Field(
        default=False,
        description="Whether that ``valuesMap`` is ``onlyChanged=True``: only the attributes changed are in the map.",
    )
    arms: dict[str, list[int]] = Field(
        default_factory=dict,
        description="The arms whose writes land at the statement, as :attr:`KeyFrom.writes` lists them.",
    )


#: :attr:`TurnKeeps.ends`: the exit ends the loop's turn only, or the loop.
TURN_ENDS_TURN = "turn"
TURN_ENDS_LOOP = "loop"


class TargetName(BaseModel):
    """A hole of a print on every way to a point in a loop's turn that holds the turn's target: the row key a turn's
    lines carry (:attr:`TurnKeeps.names`).  ``getTasksToBeProcessed_JEDI``'s ``tmpLog.debug(f"skipping
    jediTaskID={jediTaskID}")`` at 3325 before the ``continue`` at 3329 of the ``for`` at 3297; through a bind map:
    ``getTasksToRefine_JEDI``'s ``tmpLog.debug(sqlOrpU + comment + str(varMap))`` at 1378, ``varMap[":jediTaskID"]``
    filled from the target on every way there.  Said only where the target the hole reads is this turn's: no other
    binding of the name reaches the print (or the logger's making, for a hole of its mark), and a map's entry is
    filled from it after the map was last bound and after any other fill of the key."""

    line: int = Field(description="The print statement's line.")
    expression: str = Field(description="What fills the hole, as :attr:`SkeletonHole.expression` spells it.")
    target: str = Field(description="The loop's target name it holds.")
    map: str = Field(default="", description="The bind map the hole prints whole, where it holds the target as an entry.")
    key: str = Field(default="", description="That entry's key: ``:jediTaskID``.")
    mark: bool = Field(
        default=False,
        description="A hole of the logger's mark (:attr:`PrintRow.prefix_holes`), made in the turn on every way there.",
    )


class TurnKeeps(BaseModel):
    """What an exit keeps a run from over one turn of a loop whose body holds it (:attr:`ExitKeeps.turns`): that loop
    and every loop around it gone round once, every loop inside it as often as it may, and only the statements of its
    body or ``else`` counted -- what a reader of a pass that is one turn of the loop needs.  ``TaskCommandoThread.runImpl``'s
    ``break`` at 211 leaves the inner ``for iLoop``: over its own turn it keeps a run from no arm, over a turn of the
    ``for`` at 123 around it from the arms another turn of the inner loop reaches (181, 197)."""

    loop: int = Field(description="The line of the loop's header.")
    arms: list[int] = Field(default_factory=list, description="As :attr:`ExitKeeps.arms`, over the turn.")
    prints: list[int] = Field(default_factory=list, description="As :attr:`ExitKeeps.prints`, over the turn.")
    calls: list[int] = Field(default_factory=list, description="As :attr:`ExitKeeps.calls`, over the turn.")
    ends: str = Field(
        default="",
        description=(
            f"What the exit ends of this loop: ``{TURN_ENDS_TURN}`` for the loop's own ``continue``, ``{TURN_ENDS_LOOP}`` "
            "for its own ``break``, a ``return``, and a raise no handler inside the loop catches; empty where the turn "
            "goes on -- an inner loop's ``continue`` or ``break``, a raise caught inside the loop (:attr:`ExitKeeps.caught`)."
        ),
    )
    before: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the function's print statements on every way from the turn's start (the loop's header taking its next item; a way ends there) to it (mustprints' rule: no way "
            "there passes none of them, :func:`bamboo.codemap.reaching.reaching` with the print as the killer): a "
            "run that reached it printed each."
        ),
    )
    must_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "Of the calls into arms (as *calls* reads them) or into a table's write (a function :attr:`EntityNode.created_by`, ``updated_by`` or ``deleted_by`` names, or one reaching it: ``deleteJobOutputReport``), each callee every way from the turn's start (the loop's header taking its next item; a way ends there) to it runs a call "
            "of -- the reach record's ``to`` -- with the lines of its calls on a way there: "
            "``unlockSingleTask_JEDI`` at 777 or 781, neither on every way, one of them on each."
        ),
    )
    may_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description="As *must_calls*, each callee some way there runs a call of and not every way.",
    )
    names: list[TargetName] = Field(
        default_factory=list,
        description="Of *before*, the holes holding the loop's target (:class:`TargetName`).",
    )


class EnclosingTest(BaseModel):
    """One ``if`` whose branch holds a statement (:attr:`ExitKeeps.tests`, :attr:`FallOff.tests`,
    :attr:`ChangePoint.tests`): a run that reached the statement took that branch.  TaskCommandoThread.runImpl's break
    at 211 (pin s) sits under 131 and 148, in 149's ``else`` (``pandaIDs == []`` false) and under 210 -- a pass that
    left by it did not run 149's body."""

    line: int = Field(..., description="The ``if``'s line.")
    test: str = Field(..., description="Its test as the source spells it: ``pandaIDs == []``.")
    orelse: bool = Field(default=False, description="Whether the statement sits in its ``else`` (an ``elif``'s too).")
    loop: int = Field(
        default=0, description="The line of the innermost loop whose body holds the ``if``; 0 where none does."
    )


class ExitKeeps(BaseModel):
    """What one exit of a function keeps a run from (:mod:`bamboo.codemap.panda.exitkeeps`): the junction arms, the
    prints and the calls into arms a run leaving there can no longer reach and could have reached had it gone on past
    it (:func:`bamboo.codemap.panda.flow.kept_from`) -- a ``return`` or a raise over the call's pass, a ``continue`` or
    a ``break`` over one turn of its loop; and the same over one turn of each loop holding it (*turns*).

    A reader of a pass that ran none of a junction's arms asks why: an exit it may have left by keeps it from them,
    or none does and a test on the way made the pass go another way.  ``setScoutJobData_JEDI``'s ``continue`` at 1185
    keeps a run from the arm at 1187 (the turn's bind of a column), and no exit keeps it from the task's status
    arms under the test at 1226; ``getTasksToBeFinished_JEDI``'s raise at 1666, caught by the ``except`` around the
    loop that returns, keeps it from the count print at 1717.  A pass that is one turn of a loop -- its entry row's
    print in the loop's body (:class:`PrintLoops`) -- reads the turn of that loop: an exit with no turn of it is not
    in the loop's body, no way the pass can leave by (``TaskCommandoThread.runImpl``'s ``return`` at 121, before the
    ``for`` at 123).

    One per ``return``, ``raise``, ``continue`` and ``break`` of the function's own body, for every function holding a
    junction's arm or a print -- an exit keeping a run from nothing too, every list empty: an exit not listed is one
    not read.  The flow is path-insensitive on both sides: a list may leave out what the exit does keep a run from (a
    way after the exit only an impossible run takes reaches it), and may hold what no run going on past the exit
    could reach (only an impossible way does: the break at 211 over the ``for`` at 123 reaches 197 by a third turn of
    ``for iLoop in range(2)``).  A listed line is a way the flow allows, not one the run's values allow.
    """

    owner: str = Field(description="``module::function``, the spelling a junction's owner and a read site's use.")
    exit: str = Field(
        description="``kind@line``, as :attr:`ReadSiteNode.exits` spells an exit: ``continue@1185``, ``raise@1666``."
    )
    arms: list[int] = Field(
        default_factory=list,
        description="The lines of the junction branches (:attr:`Branch.line`, :attr:`Branch.other_lines`) it keeps a "
        "run from.",
    )
    prints: list[int] = Field(
        default_factory=list,
        description="The lines of the function's print statements (:class:`PrintStatement`) it keeps a run from.",
    )
    calls: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the function's calls it keeps a run from whose callee holds a junction's arm or reaches one "
            "through the reach record: each line of a :class:`ReachCall` of the function's row whose *to* does -- "
            "``AtlasProdTaskBrokerThread.runImpl``'s 633, ``setCloudToTasks_JEDI`` through ``JediTaskBuffer``.  "
            "Empty where the build has no reach record."
        ),
    )
    turns: list[TurnKeeps] = Field(
        default_factory=list,
        description=(
            "One per loop whose body holds the exit, innermost first: what it keeps a run from over one turn of "
            "that loop.  A ``continue``'s or ``break``'s first is its own loop's, the same as *arms*, *prints* and "
            "*calls*; a ``return`` or raise in no loop has none."
        ),
    )
    before: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the function's print statements on every way from the function's entry to it (mustprints' rule: no way "
            "there passes none of them, :func:`bamboo.codemap.reaching.reaching` with the print as the killer): a "
            "run that reached it printed each."
        ),
    )
    must_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "Of the calls into arms (as *calls* reads them) or into a table's write (a function :attr:`EntityNode.created_by`, ``updated_by`` or ``deleted_by`` names, or one reaching it: ``deleteJobOutputReport``), each callee every way from the function's entry to it runs a call "
            "of -- the reach record's ``to`` -- with the lines of its calls on a way there: "
            "``unlockSingleTask_JEDI`` at 777 or 781, neither on every way, one of them on each."
        ),
    )
    may_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description="As *must_calls*, each callee some way there runs a call of and not every way.",
    )
    under: int = Field(
        default=0,
        description="The line of the innermost ``if`` whose branch holds it; 0 where none does.",
    )
    under_test: str = Field(default="", description="That ``if``'s test as the source spells it: ``not got_lock``.")
    under_else: bool = Field(default=False, description="Whether it sits in that ``if``'s ``else`` (an ``elif``'s too).")
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description=(
            "Every ``if`` whose branch holds it, outermost first (:class:`EnclosingTest`); the last is *under*, "
            "*under_test* and *under_else*."
        ),
    )
    caught: int = Field(
        default=0,
        description=(
            "A raise's: the line of the handler catching it, of the innermost ``try`` of its function holding it in its "
            "body with one that catches every exception (:func:`bamboo.codemap.reaching.catches_all`) or names the "
            "raised class as the raise spells it (``raise KeyError(...)``, ``except KeyError``) -- a way the function "
            "goes on, not one out of it; 0 where none does, and for the other kinds."
        ),
    )
    handled: list[int] = Field(
        default_factory=list,
        description=(
            "A caught raise's: the handler's print statements on every way through its body -- those before any "
            "statement of it that may leave it (copyArchive's raise at 1142, caught at 1180, prints 1181).  Its calls "
            "into a function printing on every way through it are in *handled_by*."
        ),
    )
    handled_by: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "A caught raise's: each function the handler calls on every way through its body that prints on every way "
            "through itself, ``module::function`` -> those print lines: the one every way prints, or, where none "
            "does, the ones each way prints one of (``dump_error_message``'s two)."
        ),
    )
    after_handler: list[int] = Field(
        default_factory=list,
        description=(
            "A caught raise's whose handler falls on: the print statements on every way from the handler's end to the "
            "end of the turn of the innermost loop around it (or of the function, outside one).  The flow's alone: a "
            "print under a test the raised class or the handler's flags decide is not read as certain."
        ),
    )
    handler_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "A caught raise's whose handler falls on: the calls into arms or a table's write on some way from the "
            "handler's end to that end, callee -> lines (ContentsFeeder's raise at 415, caught at 457: "
            "``updateTaskStatusByContFeeder_JEDI`` at 748)."
        ),
    )
    may_skip_arms: list[int] = Field(
        default_factory=list,
        description=(
            "An ``uncaught`` exit's (an exception no handler of the function catches, raised in a turn of the loop "
            "at its line or in the body, at the function's line): the arms after its first call that may raise, which "
            "such an exception may skip -- not that it does.  ContentsFeeder's turn at 146 raising out to runImpl's "
            "except at 138 may skip the unlocks at 777 / 781 and the turn's end print at 790."
        ),
    )
    may_skip_prints: list[int] = Field(default_factory=list, description="As *may_skip_arms*, the print statements.")
    may_skip_calls: list[int] = Field(
        default_factory=list, description="As *may_skip_arms*, the calls into arms or a table's write."
    )


class PrintLoops(BaseModel):
    """The loops whose body holds one print statement, innermost first (:mod:`bamboo.codemap.panda.exitkeeps`): a
    pass whose entry row is the print's line is one turn of the first, and reads each exit's turn of it
    (:attr:`ExitKeeps.turns`).  One per print statement of a function :attr:`MapFragment.exit_keeps` reads that sits
    in a loop's body; a print of such a function not listed sits in none."""

    owner: str = Field(description="``module::function``, as :attr:`ExitKeeps.owner`.")
    line: int = Field(description="The print statement's line (:attr:`PrintStatement.line`).")
    loops: list[int] = Field(default_factory=list, description="The loops' header lines, innermost first.")


class FallOff(BaseModel):
    """One way a run falls off the end of a function's body or of a loop's body -- the function's or the turn's end
    with no ``return``, raise, ``continue`` or ``break`` (:mod:`bamboo.codemap.panda.exitkeeps`): the exits
    :class:`ExitKeeps` does not list.  Read beside them so that every way a pass or a turn ends is a record:
    ``AdderGen.run`` has no exit statement, and its ends are two -- off the ``try`` body after ``del`` at 125, with
    the prints at 105, 115 and 118 on every way there, and off the handler after ``unlockJobOutputReport`` at 132,
    with 128 and 130.

    One per statement a run may fall off the body after: the last of a block whose fall-through is the body's end --
    an ``if``'s both sides (the ``if`` itself where a side is missing), a ``try``'s ``else`` or body and each handler,
    or its ``finally``, a ``with``'s body, a loop's own ``break`` statements, its ``else``, and its header unless it is
    ``while True``.  For every function :attr:`MapFragment.exit_keeps` reads, and every loop of it."""

    owner: str = Field(description="``module::function``, as :attr:`ExitKeeps.owner`.")
    loop: int = Field(default=0, description="The loop's header line whose body it ends; 0 for the function's body.")
    after: int = Field(description="The line of the statement the run falls off after.")
    before: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the function's print statements on every way from the function's entry -- for a loop's, the turn's start -- to it (mustprints' rule: no way "
            "there passes none of them, :func:`bamboo.codemap.reaching.reaching` with the print as the killer): a "
            "run that reached it printed each."
        ),
    )
    must_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "Of the calls into arms (as *calls* reads them) or into a table's write (a function :attr:`EntityNode.created_by`, ``updated_by`` or ``deleted_by`` names, or one reaching it: ``deleteJobOutputReport``), each callee every way from the function's entry -- for a loop's, the turn's start -- to it runs a call "
            "of -- the reach record's ``to`` -- with the lines of its calls on a way there: "
            "``unlockSingleTask_JEDI`` at 777 or 781, neither on every way, one of them on each."
        ),
    )
    may_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description="As *must_calls*, each callee some way there runs a call of and not every way.",
    )
    names: list[TargetName] = Field(
        default_factory=list,
        description="A loop's: of *before*, the holes holding the loop's target (:class:`TargetName`).",
    )
    under: int = Field(
        default=0,
        description="The line of the innermost ``if`` whose branch holds it; 0 where none does.",
    )
    under_test: str = Field(default="", description="That ``if``'s test as the source spells it: ``not got_lock``.")
    under_else: bool = Field(default=False, description="Whether it sits in that ``if``'s ``else`` (an ``elif``'s too).")
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description=(
            "Every ``if`` whose branch holds it, outermost first (:class:`EnclosingTest`); the last is *under*, "
            "*under_test* and *under_else*."
        ),
    )


class PointTurn(BaseModel):
    """What a run reaching a point passed over one turn of a loop holding it (:attr:`ChangePoint.turns`)."""

    loop: int = Field(description="The loop's header line.")
    before: list[int] = Field(
        default_factory=list,
        description="The function's print statements on every way from the turn's start to the point.",
    )
    names: list[TargetName] = Field(
        default_factory=list,
        description="Of *before*, the holes holding the loop's target (:class:`TargetName`).",
    )


#: :attr:`SpreadSet.names` where the name ranges over the class's column list (``_attributes``, JEDI's
#: ``attributes``): every attribute.
SPREAD_EVERY = "every"


class SpreadSet(BaseModel):
    """A call in a method of a class setting an attribute of ``self`` by a name computed at run time
    (:mod:`bamboo.codemap.panda.spreads`): a spec's ``__init__`` setting every attribute ``None``, its ``pack``
    setting each from a row's values, its ``__setstate__`` from a state's elements.

    Not a junction arm -- an arm is a named write with its own value; this is every attribute of the class at once.
    A reader asking who writes ``C.attr`` takes the arms of ``C.attr`` and the spread sets of ``C`` (or of a class
    ``C`` inherits from) whose *names* is :data:`SPREAD_EVERY`.  ``JobSpec.__setstate__`` 482 sets
    ``destinationDBlock`` with an element of ``state``; the :class:`ParameterFrom` of ``state`` (its *owner* the
    method's file and name, without the class; its *line* :attr:`function_line`) follows it up to ``job/submit``'s
    ``jobs``, the JSON a client hands the server.  ``__setattr__`` and ``__delattr__`` themselves are not spread sets:
    they write the name their caller assigned.
    """

    cls: str = Field(description="The class whose method it is: ``file::Class``.")
    owner: str = Field(description="The method: ``file::Class.method``.")
    function_line: int = Field(description="The line of the method's ``def``.")
    line: int = Field(description="The line of the call.")
    names: str = Field(
        description=(
            f"{SPREAD_EVERY!r} where the name ranges over the class's column list, ``_attributes`` (JEDI's specs: "
            "``attributes``) -- ``self._attributes[i]`` in ``for i in range(len(self._attributes))``, a ``for`` over "
            "it, its ``enumerate`` or its ``zip``, or a local bound to one of those in the loop; else the name as "
            "written (``key`` of a ``for key, value in kwargs.items()``)."
        )
    )
    value: str = Field(description="What it sets, as written: ``state[i]``, ``None``, ``'NULL'``.")
    parameter: str = Field(
        default="",
        description=(
            "The method's parameter *value* is an element of -- ``state`` of ``state[i]``, ``values`` of ``val`` in "
            "``zip(self._attributes, values)``; empty where it is none."
        ),
    )
    steps: str = Field(default="", description="The steps into *parameter* to the value: ``[*]``.")
    under: str = Field(
        default="",
        description="The test of the innermost ``if`` holding the call, as written: ``i + 1 < len(state)``.",
    )
    under_else: bool = Field(default=False, description="Whether the call is in that ``if``'s ``else``.")


class ChangePoint(BaseModel):
    """Where a :class:`HeldChange` runs, read as a point a run reaches (:mod:`bamboo.codemap.panda.exitkeeps`): the
    ``if`` it sits under and the prints on every way to it -- the operands a reader of a run's lines tells whether
    it ran by.  ``AtlasAnalWatchDog.doForPreStaging``'s ``setdefault`` at 184 runs under 175 (``userTotal >
    maxSize``), with 173 and 176 printing the operands on every way there from each turn's start.  One per
    :attr:`HeldChange.at` of the fragment's :attr:`MapFragment.guard_froms`, joined to the change by it."""

    at: str = Field(description="``file:line``, as :attr:`HeldChange.at`.")
    owner: str = Field(description="``module::function`` holding the line, as :attr:`ExitKeeps.owner`.")
    before: list[int] = Field(
        default_factory=list,
        description="The function's print statements on every way from its entry to the change.",
    )
    turns: list[PointTurn] = Field(
        default_factory=list, description="One per loop whose body holds the change, innermost first."
    )
    under: int = Field(
        default=0,
        description="The line of the innermost ``if`` whose branch holds it; 0 where none does.",
    )
    under_test: str = Field(default="", description="That ``if``'s test as the source spells it: ``not got_lock``.")
    under_else: bool = Field(default=False, description="Whether it sits in that ``if``'s ``else`` (an ``elif``'s too).")
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description=(
            "Every ``if`` whose branch holds it, outermost first (:class:`EnclosingTest`); the last is *under*, "
            "*under_test* and *under_else*."
        ),
    )


class TurnRun(BaseModel):
    """A call in a loop's turn into a function whose run is keyed by what the call hands it of the turn's target
    (:func:`bamboo.codemap.panda.exitkeeps.attach_turn_runs`).  ``reactivatePendingTasks_JEDI``'s loop at 4700 calls
    ``checkParentTask_JEDI(parent_tid, jediTaskID, use_commit=False)`` at 4705, whose run's mark
    ``<jediTaskID={jedi_task_id} parent={parent_task_id}>`` carries the turn's task: the turn's lines in the callee's
    log are that run's with the turn's key, though the loop's own function prints none of them."""

    callee: str = Field(description="``module::function`` called.")
    lines: list[int] = Field(default_factory=list, description="The lines of the calls in the turn.")
    run: int = Field(description="The line of the callee's run start (:attr:`RunStart.line`).")
    mark: str = Field(default="", description="Its mark, holes as ``{}`` (:attr:`RunStart.mark`).")
    keys: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Each key of the run the turn's value fills, keyed by the run key's expression as the mark spells it (for a "
            "parameter key, its name), and the turn's expression it holds: ``{\"jedi_task_id\": \"jediTaskID\", "
            "\"parent_task_id\": \"parent_tid\"}``; a chain read off a parameter the turn's value fills is the turn's "
            "expression with the chain's steps (``updateTask_JEDI``'s ``{\"taskSpec.jediTaskID\": "
            "\"taskSpec.jediTaskID\"}``, ``insertNewJob``'s ``job.jediTaskID`` of a list's element ``[*]``)."
        ),
    )
    same_as: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Each key of *keys* whose turn's value equals a loop target's value, keyed alike: the target's expression "
            "-- the key's own turn expression where it is a chain of a target or a name the body binds from one "
            "(``taskSpec.jediTaskID``), else read off the ways of a name the body binds by a call handed a turn's "
            "name, every way ending at a way of that name with one same rest after it (``first = pick(group)``, "
            "``pick`` returning ``items[0]``: ``group[0]``).  A key with another way has none: its value is not known "
            "to be the turn's (``original_output_files[original_lfn].lfn``, ``int(scatter_step.target_id)``)."
        ),
    )
    every: bool = Field(
        default=False,
        description=(
            "Whether every turn calls it: a call in a simple statement of the loop's body itself, with no "
            "``continue``, ``break``, ``return`` or ``raise`` before it there."
        ),
    )
    route: list[str] = Field(
        default_factory=list,
        description=(
            "Where the call enters a function of the corpus that hands the turn's value on unchanged to *callee*: each "
            "call it went through after the turn's, ``file:line`` in the order the value went "
            "(``TaskBuffer.py:1957`` for copyArchive's ``taskBuffer.isValidMergeJob(pandaID, jediTaskID)`` at 1248); "
            "empty where the turn calls *callee* itself.  A run the turn reaches by two routes -- itself and through a "
            "wrapper -- is two of these, each with the lines of its own route's calls."
        ),
    )


class PutTie(BaseModel):
    """A test of an earlier write's row count every way of the turn to the put takes one side of
    (:mod:`bamboo.codemap.panda.putwrites`): getTasksToExecCommand_JEDI's put at 4529 is on the ``one`` side of 4491's
    ``if nRow != 1:``, whose other side sets ``toSkip = True`` (4493), which 4517's ``if not toSkip:`` holding the put
    is shut by."""

    test: int = Field(description="The line of the ``if`` testing the count (:func:`bamboo.codemap.panda.rowcounts.tests_from`).")
    side: str = Field(
        description=(
            "What the rows are on the put's side (``one``, ``not_one``, ``some``, ``none``, as "
            ":class:`CountPrint` says them)."
        )
    )
    flag: str = Field(
        default="",
        description=(
            "``name=value@line``: the flag the other side sets, a statement of its own block, which shuts the "
            "tests holding the put; empty where the test itself holds the put or its other side's ways leave the "
            "turn (``continue``)."
        ),
    )
    holding: list[int] = Field(
        default_factory=list,
        description="The lines of the tests holding the put that read it: the count's test itself, or the flag's.",
    )


class WriteArm(BaseModel):
    """One arm an earlier write's statement writes (:attr:`KeyFrom.writes`), and whether it lies on a way to the put
    (:attr:`EarlierWrite.arms`): getTasksToExecCommand_JEDI's 4434 (``newTaskStatus = "running"``) sets
    ``sync_action_only = True`` after it, which 4528's ``not sync_action_only`` holding the put at 4529 reads -- a
    task whose status 4487 wrote from that arm is handed on by no way.

    *reaches* is read by the function's flags alone (:func:`bamboo.codemap.pathcond.flag_shut`): a test of another
    value is open.  4469's ``SET status=oldStatus`` runs where ``newTaskStatus == 'dummy'``, which commandStatusMap
    gives resume, avalanche and release: *reaches* says true.  Where the turn reads a constant mapping's item by a key
    name (``newTaskStatus = commandStatusMap[commandStr]["doing"]`` at 4446), *keys* reads it once per key: avalanche
    takes 4440's branch first, release's ``update_task = False`` keeps it from the ``UPDATE``, 4528 shuts resume, and
    every other command's item is no 'dummy' -- 4469 is reached by none."""

    line: int = Field(description="The arm's line.")
    reaches: bool = Field(
        description=(
            "Whether a way from the arm comes to the put, the tests the flags decide walking one arm and, for an arm in "
            "the put's turn, the next turn's start ending the way: an arm before the loop runs before every turn."
        )
    )
    shut_at: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the tests holding the put that a way from the arm reaches and the flags decide against it "
            "(4528 for 4434); empty where every way reaches the put, or ends before such a test."
        ),
    )
    keyed_by: str = Field(
        default="",
        description=(
            "For an arm of the put's turn that *reaches* it, where the turn reads a constant mapping's item by a key "
            "name (:attr:`keys`): that name, ``commandStr``; empty where the arm is not read per key."
        ),
    )
    keys: list[str] = Field(
        default_factory=list,
        description=(
            "The mapping's keys, in its order, for which a way from the turn's start comes to the arm and from it to "
            "the put, *keyed_by* holding the key and the names bound from the mapping's item followed "
            "(:func:`bamboo.codemap.pathcond.flag_reaches` with values): 4446 by kill, finish, retry, incexec, "
            "reassign and break; 4469 by none.  A key the rows never hold is a key all the same: the mapping's keys "
            "are the commands any row may name."
        ),
    )


class EarlierWrite(BaseModel):
    """A write of a row keyed by a turn's key, before a put of that key (or a call handed it) on every way of the turn
    (:class:`PutWrites`)."""

    line: int = Field(description="The line of the statement's run (:attr:`DbWrite.lines`).")
    table: str
    keys: list[str] = Field(
        description=(
            "Each ``WHERE`` term naming its row, ``column=path`` (:attr:`DbWrite.keys`), the turn's key among them.  "
            "Which name the turn's row and which others under it (``JEDI_Datasets`` by ``jediTaskID`` and "
            "``datasetID``) is not said: that needs the schema."
        )
    )
    columns: list[str] = Field(default_factory=list, description="The columns its texts write, sorted.")
    recorded_at: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the calls writing the history row of the change: the history pairs (row ``same``, "
            "``after``, the arm's own function) of the arms the statement writes (:attr:`KeyFrom.writes`)."
        ),
    )
    ties: list[PutTie] = Field(default_factory=list)
    arms: list[WriteArm] = Field(
        default_factory=list,
        description=(
            "Each arm the statement writes (:attr:`KeyFrom.writes`, every subject), sorted by line (:class:`WriteArm`); "
            "an arm line holding no statement of the function is left out (none on pins s and d)."
        ),
    )
    values: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "For a put of a dict, each key whose value names the binding a column the statement writes is read from: "
            "``comment`` -> ``errorDialog <- comComment@4349``.  By the name only: a column copied in the statement "
            "(``oldStatus=status``) is not read back to the value the row held."
        ),
    )
    read: str = Field(
        description=(
            "How every way was read to pass it: ``flow`` (:func:`bamboo.codemap.panda.flow.passes_before`, which "
            "runs a ``for`` over a non-empty display), else ``flags`` (:func:`bamboo.codemap.pathcond.flag_reaches`, "
            "which walks one arm of a test the function's flags decide)."
        )
    )


class PutWrites(BaseModel):
    """A put of a turn's key into a container the function returns, or a call handed the key, and the writes of the
    key's rows before it on every way of the turn (:mod:`bamboo.codemap.panda.putwrites`).

    getTasksToExecCommand_JEDI hands back ``retTaskIDs``, its tasks put at 4529 by ``jediTaskID``, each only after
    4487's ``UPDATE`` of that task's row: a caller reading the task it is handed reads the row already moved, and the
    history row 4514 wrote of the move.

    Each write is read alone: writes on alternative arms, each on some ways only, give none -- undoPreassignedTasks_JEDI
    puts a task at 5028 after one of two ``UPDATE`` texts of its row (5019 / 5023, ``if force:``), and has no record.
    No record is not that no write came before."""

    owner: str = Field(description="``file::function``, as :func:`bamboo.codemap.panda.heldfrom.owner_of` spells it.")
    line: int
    kind: str = Field(description="``put`` or ``call``.")
    into: str = Field(
        description=(
            "A put's container, the name the function returns (or walks into one it returns); a call's callees, "
            "their reach rows' owners joined by ``,``."
        )
    )
    key: str = Field(description="The turn's key as the writes' paths spell it: ``jediTaskID@4349``.")
    loop: int = Field(description="The line of the innermost ``for`` whose target binds the key.")
    value_keys: list[str] = Field(default_factory=list, description="A put of a dict display: its string keys.")
    earlier: list[EarlierWrite]


class ReturnRead(BaseModel):
    """One way a call of a function hands back its value (:class:`CallReturns`): a ``return`` of the function's own
    body, or its end where a run falls off it.  compare_share_task's ``return False`` at 755 (pin s) sits under 750's
    rtype test and 754's, in a ``try`` whose ``except`` returns False at 757; ``return True`` at 759 under none."""

    line: int = Field(description="The ``return``'s line; for *fall*, the line of the statement the body falls off after.")
    fall: bool = Field(
        default=False, description="The body's end, which a run comes to with no ``return``: the value is ``None``."
    )
    value: str = Field(
        default="",
        description=(
            "The value's text where it is a constant (``False``, ``'input'``), ``None`` for a bare ``return`` and a "
            "fall; empty where it is not, and *sources* says its ways."
        ),
    )
    sources: list[HeldSource] = Field(
        default_factory=list,
        description="The ways of a value that is no constant, read at the ``return`` as a ParameterFrom's sources are.",
    )
    stops: list[KeyStop] = Field(default_factory=list)
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description="Every ``if`` whose branch holds it, outermost first: a run that came to it took each such branch.",
    )
    handler: int = Field(
        default=0,
        description=(
            "The line of the innermost ``except`` whose body holds it: a run came to it only by a raise in that "
            "``try``'s body; 0 where none does."
        ),
    )


class JobFile(BaseModel):
    """A file a function adds to a job it makes, with what the value reader says of the file's type and name at the
    call (:mod:`bamboo.codemap.panda.jobfiles`): doGenerateBuild's ``buildJobSpec.addFile(lib_file_spec)`` (pin s) adds
    the lib.tgz typed ``'output'`` (2071); doGenerate's ``jobSpec.addFile(tmpBuildFileSpec)`` at 1801 a copy of the
    build's run spec typed ``'input'`` (2134).  A way the reader leaves at the file's object (a field end) is one no
    store can be read through: doGenerate 1801's reuse way is left at the file, which a dummy job at 1962 keeps."""

    owner: str = Field(description="The function's :attr:`ReachNode.owner`.")
    line: int = Field(description="The line of the ``addFile`` call.")
    job: str = Field(description="The job the file is added to, as spelled: ``jobSpec``.")
    made: list[int] = Field(
        default_factory=list, description="The lines of the function making that job (its object ways made there)."
    )
    file: str = Field(description="The file added, as spelled: ``tmpBuildFileSpec``.")
    type: list[HeldSource] = Field(default_factory=list, description="The ways of the file's ``type`` at the call.")
    type_stops: list[KeyStop] = Field(default_factory=list)
    lfn: list[HeldSource] = Field(
        default_factory=list,
        description="The ways of the file's ``lfn`` at the call; a name made of parts keeps its constants among them.",
    )
    lfn_stops: list[KeyStop] = Field(default_factory=list)


class CallReturns(BaseModel):
    """The values a function's call hands back, for a function a call in an ``if`` or ``while`` test reads
    (:mod:`bamboo.codemap.panda.callreturns`).

    EntityModule.get_share_for_task (pin s, entity_module 795) takes the first leaf share for which ``if
    self.compare_share_task(share, task):`` holds: which leaf a task gets is which of compare_share_task's returns its
    run comes to -- False at 732 / 739 / 742 / 745 / 748 under the prodsourcelabel, workinggroup, campaign,
    processingtype and transpath tests, at 755 under the rtype tests, at 757 in the ``except``; True at 759.

    A generator's or a coroutine's call hands back no return: such a function has no record.  The calls are the reach
    rows' (:attr:`ReachNode.calls`), matched to the test's calls by their callee's text and line."""

    owner: str = Field(description="The function's :attr:`ReachNode.owner`.")
    line: int = Field(description="The line of its ``def``.")
    tests: list[str] = Field(
        default_factory=list, description="``file:line`` of each ``if`` / ``while`` whose test calls it, sorted."
    )
    returns: list[ReturnRead] = Field(default_factory=list, description="Sorted by line, a fall after a return there.")


class OrderDraw(BaseModel):
    """The random draws that decide the order of a container a function binds (:mod:`bamboo.codemap.panda.orderdraw`).

    ``_make_dicts_tasks_datasets_with_unprocessed_inputs`` builds ``jedi_task_id_list`` (1925) one task per group in
    turn: the groups in the order ``random.shuffle`` drew at 2010, the express group's task first where
    ``random.randint`` says so at 2024, a group's tasks in the order the shuffle at 2001 drew.  An item's place in it is
    drawn anew on each run: a reader of a way ending at the container (made at *line* in *owner*) says the place is in
    no record, and where it is drawn.
    """

    owner: str = Field(description="``file::function``, as :func:`bamboo.codemap.panda.heldfrom.owner_of` spells it.")
    name: str = Field(description="The name the function binds the container to.")
    line: int = Field(
        description=(
            "The binding's line: a name bound more than once has a record for each binding with a draw, the shuffles "
            "and puts that binding reaches."
        )
    )
    draws: list[str] = Field(
        description=(
            "Each draw deciding the order of its items, as ``line random.<call>``, sorted by line: a shuffle of it; "
            "for a put into it, a draw of a container a loop holding the put walks in order, of a container its "
            "value is taken from by position, or in a test holding the put; for a container the binding makes, a "
            "draw in a test holding the binding or of what it takes its order from (``list(d.keys())``, "
            "``x[:1000]``, a concatenation).  What a value takes its order from: the container itself, the first "
            "argument of ``enumerate`` / ``list`` / ``tuple`` / ``reversed`` / ``iter``, each of ``zip``'s, the "
            "receiver of ``.items()`` / ``.keys()`` / ``.values()`` / ``.copy()``, a slice's container, a "
            "concatenation's operands, a comprehension's iterables; ``sorted(...)`` and ``range(...)`` none."
        )
    )


class LoopTarget(BaseModel):
    """A loop of a function :attr:`MapFragment.exit_keeps` reads, and the names each turn binds
    (:mod:`bamboo.codemap.panda.exitkeeps`): ``for jediTaskID, dsList in task_ds_list`` binds ``jediTaskID`` and
    ``dsList``; a ``while`` binds none."""

    owner: str = Field(description="``module::function``, as :attr:`ExitKeeps.owner`.")
    line: int = Field(description="The loop's header line.")
    iter: str = Field(default="", description="What a ``for`` walks, as the source spells it; empty for a ``while``.")
    targets: list[str] = Field(default_factory=list, description="The names its target binds, as spelled, in order.")
    last: int = Field(default=0, description="The loop's last line, its ``else`` included.")
    keyed_runs: list[TurnRun] = Field(
        default_factory=list,
        description=(
            "The calls in a turn into functions whose run is keyed by the turn's target (:class:`TurnRun`), one per "
            "callee's run and route."
        ),
    )
    sure_runs: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the function's own runs every way of one turn passes, from its first statement to the "
            "turn's end, for a call that raised nowhere (as :func:`bamboo.codemap.panda.flow.passes_after` reads "
            "one): getLibForWaitingRunJob_JEDI's 2649 runs 2656 and 2679 each turn.  What the function makes inside "
            "the turn (its line within the loop) went with those runs: the ``JediFileSpec`` made at 2670 and returned "
            "goes with the ``modificationTime`` UPDATE of its job group at 2679.  A run under an ``if``, or in a "
            "nested loop, is in none."
        ),
    )
    order_draws: list[str] = Field(
        default_factory=list,
        description=(
            "Where what a ``for`` walks in order (as :attr:`OrderDraw.draws` says) is a container whose order random "
            "draws decide: each draw, ``file:line random.<call>``, sorted -- of the bindings of it reaching the loop "
            "in its own function, and of the containers its value reader reads it to through the calls its way came "
            "back by (:class:`OrderDraw`).  getTasksToBeProcessed_JEDI's 3297 walks ``jedi_task_id_list``, made at "
            "1925 by _make_dicts_tasks_datasets_with_unprocessed_inputs, so an item's turn is drawn at 2001, 2010 and "
            "2024 and is in no record.  Empty where none is read."
        ),
    )
    carried: list[TurnCarry] = Field(
        default_factory=list,
        description=(
            "The names the loop's own turns carry that a loop cut's conditions read (:class:`TurnCarry`, "
            ":mod:`bamboo.codemap.panda.turncarry`): getTasksToBeProcessed_JEDI's 3297 (pin s) carries ``maxNumJobs``, "
            "taken down at 3495 by each chunk a turn took, which 3301's cut reads.  Sorted by name."
        ),
    )


class CarryStep(BaseModel):
    """One rebinding of a carried name in its loop's body (:class:`TurnCarry`): getTasksToBeProcessed_JEDI's 3495
    ``maxNumJobs -= int(math.ceil(float(len(input_chunk.masterDataset.Files)) / float(typical_num_files_per_job)))``,
    once per chunk a turn takes.

    What a turn's step took off is not printed: the reader reads it from its *sources*' prints, where one says it --
    the divisor's ``typicalNumFilesPerJob`` at 2828, in the call at 3463 --, and not where a print says the same number
    by another expression: 3145's ``has {M} files`` counts the files the master dataset was given, not
    ``len(masterDataset.Files)`` as read here."""

    line: int = Field(description="The rebinding's line.")
    op: str = Field(description="Its operator, ``-=``, ``+=`` ...; ``=`` for a value read off the name itself (``x = f(x)``).")
    loops: list[int] = Field(
        default_factory=list,
        description="The loops of the turn holding it, innermost first: it runs once per turn of each (3489, 3370).",
    )
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description="The ``if``s of the turn holding it, outermost first: a turn that ran it took each such branch.",
    )
    prints: TurnPrints = Field(description="The turn's prints around it, the turn the carrying loop's (:class:`TurnPrints`).")
    calls: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the turn's calls whose callee the reach rows place and every way of the turn to it passes: "
            "their prints are their callees' (3463's _read_unprocessed_inputs prints 2828 and 3145)."
        ),
    )
    sources: list[HeldSource] = Field(
        default_factory=list,
        description=(
            "The ways of what it takes off or adds, the carried name's own read left out (as :class:`WriteFrom` "
            "reads an arm's value).  A callee reading the carried name itself (3463 sizes what it reads by "
            "``max_num_jobs``) makes the step depend on what is left; the ways do not say so."
        ),
    )
    stops: list[KeyStop] = Field(default_factory=list)


class TurnCarry(BaseModel):
    """A name a loop's own turns carry: bound before the loop and again in its body off its own value or by an
    augmented assignment, read where both reach -- so a turn reads what the turns before it left
    (:mod:`bamboo.codemap.panda.turncarry`).  getTasksToBeProcessed_JEDI (pin s) cuts a task's turn at 3329, its
    ``skipping no pmerge or jumbo`` at 3325, under 3301's ``maxNumJobs is not None and maxNumJobs <= 0 or ...``:
    ``maxNumJobs`` came in as the parameter (printed at 3225) and the turns before took it down at 3495.  The cut's
    print does not say which of its conditions held; ``mergeUnThrottled`` and the task's jumbo state are the others."""

    name: str
    before: list[int] = Field(
        default_factory=list,
        description="The lines of the bindings outside the loop reaching its reads; 0 for the function's entry, a parameter's ParameterFrom.",
    )
    before_prints: list[int] = Field(
        default_factory=list,
        description="The lines of the function's prints outside the loop whose holes read it with only *before* reaching: 3225 ``max_num_jobs=``.",
    )
    rebinds: list[CarryStep] = Field(default_factory=list)
    reads: list[int] = Field(
        default_factory=list,
        description="The lines of the ``if`` / ``while`` tests in the loop, at any depth, that read it where a rebinding reaches.",
    )
    cuts: list[int] = Field(
        default_factory=list,
        description=(
            "The anchor lines of the loop cuts (:class:`LoopCutNode`) whose conditions read it where a rebinding "
            "reaches -- in this loop's turn or a loop's inside it: 3297 carries ``numNewTaskWithJumbo`` for the cuts "
            "3415 and 3430 in the turns of 3370.  A cut inside nested carrying loops is listed on each: 3430's "
            "``maxNumJobs`` comes from an earlier turn of 3370 in the same turn of 3297, or from an earlier turn of "
            "3297, so both 3370's record and 3297's list it."
        ),
    )


class MessageEdge(BaseModel):
    """A message one run sends and the function another run processes it with (:mod:`bamboo.codemap.panda.messages`).

    ``ContentsFeeder`` 785 sends ``jedi_job_generator`` for ``jediTaskID``, and
    ``JediJobGeneratorMsgProcPlugin.process`` takes only that type, binding ``task_id`` from ``taskid``.  Not an edge
    of reach: the receiver runs in another process, on its own run's input (``cross_run_not_reach``); a reader goes
    from the send to the receiver's run as from a row's writer to its read site.  Which receiver listens to which
    queue is the deployment's: the edge says the receiver takes no other type.
    """

    sender: str = Field(description="The sending function, ``file::name``.")
    line: int = Field(description="The send's line in it.")
    msg_type: str = Field(description="The type it sends, as the call's literal: ``jedi_job_generator``.")
    sent: dict[str, str] = Field(
        default_factory=dict,
        description="Each payload key, the expression the send hands it: ``{\"taskid\": \"jediTaskID\"}``.",
    )
    columns: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "Each payload key whose value's ways end at a statement's rows, the columns there as the tables' classes "
            "declare them: ``{\"taskid\": [\"JediTaskSpec.jediTaskID\"]}``; a key left out where no way does."
        ),
    )
    receiver: str = Field(description="The function processing only this type, ``file::name``.")
    reads: list[MessageRead] = Field(default_factory=list, description="Where the receiver binds each key it reads.")
    received_as: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "Each payload key whose value the receiver names rows by, the columns of the terms it fills as the "
            "tables' classes declare them, read from the records (:func:`bamboo.codemap.panda.messages."
            "attach_received_as`): ``{\"taskid\": [\"JediTaskSpec.jediTaskID\"]}``, ``getTaskWithID_JEDI``'s "
            "``jediTaskID=:jediTaskID`` filled with ``int(msg_dict[\"taskid\"])``.  A message carries its values "
            "unchanged, so the column is the one the sent value names a row of too; *columns* is read on the "
            "sender's side, on its own.  A key left out where no term is filled with the value itself."
        ),
    )


class MessageReceiver(BaseModel):
    """A type of message a receiver takes, and the sends of it (:func:`bamboo.codemap.panda.messages.receivers`).

    ``StatusReportMsgProcPlugin.process`` tells ``msg_type`` ``task_status`` from ``job_status``; the proxy's
    ``base_module`` builds both (806, 1071).  ``AtlasIddsMsgProcPlugin.process`` takes ``file_stagein`` and eight
    more, handing each to another plugin's ``process``; no send writes any of them, but the DDM callback's
    ``trigger_component_action`` sends the type its configuration names (``component_name``), an open send, so the
    code does not settle where they come from.  ``PandaCallbackMsgProcPlugin.process`` tells ``event_type``
    ``datasetlock_ok`` from ``transfer-done``, and nothing in PanDA builds a message under that key: they come from
    outside, through :attr:`boundary`.  Which receiver listens to which queue is the deployment's.
    """

    receiver: str = Field(description="The function a message thread hands a message to, ``file::Class.process``.")
    key: str = Field(
        default="",
        description=(
            "The key the receiver tells types by: ``msg_type``, under which PanDA's senders put a type; another "
            "(``event_type``) where it reads none.  Empty where it tests none and takes whatever its queue holds."
        ),
    )
    msg_type: str = Field(default="", description="A type its tests take, as written: ``task_status``.")
    handled_by: list[str] = Field(
        default_factory=list,
        description=(
            "The functions, ``file::name``, a branch taking the type hands the message to "
            "(``process_dataset_callback``); empty where the receiver handles it itself."
        ),
    )
    senders: list[str] = Field(
        default_factory=list,
        description=(
            "``file::name:line`` of each send in the corpus of this key and type "
            "(:func:`bamboo.codemap.panda.messages.sends`): written out so, or an f-string it matches."
        ),
    )
    senders_open: list[str] = Field(
        default_factory=list,
        description=(
            "``file::name:line`` of each send under this key whose type is not read here: any of them may carry it.  "
            "No send of the type in the corpus is a fact only where this is empty."
        ),
    )
    boundary: str = Field(
        default="",
        description=(
            "Where *senders* and *senders_open* are both empty, the inbound boundary the type crosses by "
            "(``transport`` ``message``, ``kind`` ``transports_causation``, no system: the code names none)."
        ),
    )


class MapFragment(BaseModel):
    """What one recognizer contributes to a build.

    The plugin contract is shaped around this rather than around how the
    extraction is done, so a recognizer implemented with a different tool
    still composes -- fragments merge on the semantic signature.

    A dump holds each put's value once, in its ``puts`` (:func:`bamboo.codemap.store.factored_json`); read, every
    change has its value again, one object shared by the changes naming it, and the fragment is as built.
    """

    @model_validator(mode="wrap")
    @classmethod
    def _puts_read(cls, data: Any, handler: Any) -> Any:
        """Read a :data:`DUMP_FORMAT_PUTS` dump's records with its puts, for each :class:`HeldChange` naming one
        (:data:`_PUTS_IN`); a fragment's own top level as it is."""
        if not isinstance(data, dict):
            return handler(data)
        records, puts = dump_parts(data)
        if puts is None:
            return handler(records)
        token = _PUTS_IN.set((puts, {}))
        try:
            return handler(records)
        finally:
            _PUTS_IN.reset(token)

    map_id: str
    derived_from: str
    #: The instance record the calls were read with -- ``<path>: <instance>, <n> value(s), <digest>``
    #: (:func:`~bamboo.codemap.calls.read_recorded`) -- or ``""``, the code alone.  A reader computing at query
    #: time reads module names the same way only with the same record.
    instance_record: str = ""
    subjects: list[SubjectNode] = Field(default_factory=list)
    entities: list[EntityNode] = Field(default_factory=list)
    junctions: list[JunctionNode] = Field(default_factory=list)
    boundaries: list[BoundaryNode] = Field(default_factory=list)
    value_enums: list[ValueEnumNode] = Field(default_factory=list)
    filter_stages: list["FilterStageNode"] = Field(default_factory=list)
    loop_cuts: list["LoopCutNode"] = Field(default_factory=list)
    log_sites: list[LogSiteNode] = Field(default_factory=list)
    #: Which services' processes write each log file the map names (:class:`LogFileServices`), by file.
    log_file_services: list[LogFileServices] = Field(default_factory=list)
    #: The factories reading an instance's recorded plugin configuration (:class:`PluginFactory`), the plugins it
    #: names for each vo, label and sub type (:class:`PluginChoice`), and the items of a recorded process list as each
    #: loop reading it does (:class:`ProcessItem`); empty without an instance record.
    plugin_factories: list["PluginFactory"] = Field(default_factory=list)
    plugin_choices: list["PluginChoice"] = Field(default_factory=list)
    process_items: list["ProcessItem"] = Field(default_factory=list)
    read_sites: list["ReadSiteNode"] = Field(default_factory=list)
    function_prints: list["FunctionPrintsNode"] = Field(default_factory=list)
    reach_graph: list["ReachNode"] = Field(default_factory=list)
    print_calls: dict[str, list[int]] = Field(
        default_factory=dict,
        description=(
            "``owner`` -> the line of every logging call the function makes "
            "itself, read off the syntax tree alone.  The other reading of what "
            "``FunctionPrintsNode.statements`` holds, carried so that "
            "``prints-are-counted`` can fail on a call the skeleton left out."
        ),
    )
    diagnostics: list["DiagnosticTemplate"] = Field(default_factory=list)
    enumeration_writes: list["EnumerationWrite"] = Field(default_factory=list)
    coverage: list[CoverageStat] = Field(default_factory=list)
    reading_stops: list[ReadingStop] = Field(default_factory=list)
    call_stops: list[CallStop] = Field(default_factory=list)
    open_calls: list[CallStop] = Field(
        default_factory=list,
        description=(
            "The build's calls to its own functions placed open: at the "
            "definitions they name, and possibly somewhere this reading cannot "
            "name, the reason saying why.  Not stops -- the walk enters what "
            "they name -- and counted from the same calls as :attr:`call_stops`."
        ),
    )
    calls_considered: int = Field(
        default=0,
        description=(
            "How many calls :attr:`call_stops` was drawn from: those naming a "
            "function or class this corpus defines, a logger's methods left out."
        ),
    )
    swallowing_managers: list[SwallowingManager] = Field(
        default_factory=list,
        description=(
            "The corpus's context managers that may swallow what a ``with`` body raised, which the map's flow does "
            "not read (:class:`SwallowingManager`); none is the flow's premise."
        ),
    )
    managers_read: int = Field(
        default=0,
        description=(
            "How many context managers :attr:`swallowing_managers` was drawn from: the corpus's ``contextmanager`` "
            "functions and ``__exit__`` / ``__aexit__`` methods, and each ``suppress`` a ``with`` names."
        ),
    )
    process_starts: list[ProcessStart] = Field(
        default_factory=list,
        description=(
            "Where the corpus starts a function in a process or on a thread of its own (:class:`ProcessStart`); the "
            "reach graph's edges into them stay as they are."
        ),
    )
    module_dispatches: list[ModuleDispatch] = Field(
        default_factory=list,
        description=(
            "Calls of a function of a module imported by a name the code does not spell, with the functions they can "
            "run (:class:`ModuleDispatch`); the calls stay unplaced."
        ),
    )
    process_kills: list["ProcessKill"] = Field(
        default_factory=list,
        description=(
            "Calls sending a process a signal, the process they reach and the ways into them (:class:`ProcessKill`); "
            "the tests on those ways are read as an entered function's are (:class:`GuardFrom`)."
        ),
    )
    signal_handlers: list["SignalHandler"] = Field(
        default_factory=list,
        description="Functions set to run when the process gets a signal (:class:`SignalHandler`).",
    )
    field_states: list["FieldState"] = Field(
        default_factory=list,
        description=(
            "The fields of self, or keys of their entries, the tests of a class on a kill's ways read, with every "
            "change of them (:class:`FieldState`)."
        ),
    )
    process_ends: list["ProcessEnd"] = Field(
        default_factory=list,
        description="How each process a start runs ends, as its target says (:class:`ProcessEnd`).",
    )
    run_ends: list["RunEnd"] = Field(
        default_factory=list,
        description="How each run a dispatch makes ends, as the function making it reads it (:class:`RunEnd`).",
    )
    stream_redirects: list["StreamRedirect"] = Field(
        default_factory=list,
        description=(
            "The service templates' lines starting a corpus script with a stream sent to a file "
            "(:class:`StreamRedirect`); the stream prints of its process name the file (:attr:`PrintStatement"
            ".log_files_from`)."
        ),
    )
    service_processes: list["ServiceProcess"] = Field(
        default_factory=list,
        description="The processes the systemd units start running corpus files (:class:`ServiceProcess`).",
    )
    log_rotations: list["LogRotation"] = Field(
        default_factory=list,
        description=(
            "The logrotate stanzas the instance record's host runs, and the processes their ``postrotate`` stops "
            "(:class:`LogRotation`)."
        ),
    )
    whole_writes: list["WholeWrite"] = Field(
        default_factory=list,
        description=(
            "Each statement writing the attributes changed on an object, and where those are set before it, way by "
            "way (:class:`WholeWrite`)."
        ),
    )
    handler_marks: list[HandlerMark] = Field(
        default_factory=list,
        description=(
            "Every ``except`` handler of the corpus, with the marks a run's log shows it was entered by "
            "(:class:`HandlerMark`)."
        ),
    )
    row_key_sources: list[RowKeySource] = Field(default_factory=list)
    key_froms: list[KeyFrom] = Field(default_factory=list)
    guard_froms: list["GuardFrom"] = Field(default_factory=list)
    parameter_froms: list["ParameterFrom"] = Field(default_factory=list)
    set_froms: list["SetFrom"] = Field(default_factory=list)
    runnables: list["Runnable"] = Field(default_factory=list)
    entered_froms: list["EnteredFrom"] = Field(default_factory=list)
    transactions: list["FunctionTransactions"] = Field(default_factory=list)
    write_froms: list["WriteFrom"] = Field(default_factory=list)
    field_froms: list["FieldFrom"] = Field(default_factory=list)
    tables: list[TableRecord] = Field(default_factory=list)
    endpoints: list[Endpoint] = Field(default_factory=list)
    handlers: list[Endpoint] = Field(
        default_factory=list,
        description=(
            "The functions PanDA's async requests' daemon runs for a request it picks, read as *endpoints* are "
            "(:func:`bamboo.codemap.panda.endpoints.handlers`): one per request type its table names "
            "(``processor.HANDLERS``), *route* ``async/<type>``, *version* ``async``.  A request is a row an "
            "endpoint inserts; which endpoint inserts which type is not read here."
        ),
    )
    message_edges: list[MessageEdge] = Field(
        default_factory=list,
        description=(
            "Each send of a message of a literal type and the function taking only that type "
            "(:func:`bamboo.codemap.panda.messages.edges`): a run's hand-on to another run, beside reach."
        ),
    )
    message_receivers: list[MessageReceiver] = Field(
        default_factory=list,
        description=(
            "Each receiver of the message processors' plugins and each type it takes, with the sends of it and, "
            "where none could be, the boundary (:func:`bamboo.codemap.panda.messages.receivers`)."
        ),
    )
    exit_keeps: list[ExitKeeps] = Field(
        default_factory=list,
        description=(
            "What each exit of a function holding arms or prints keeps a run from (:class:`ExitKeeps`), in the order "
            "of the files and lines."
        ),
    )
    write_prints: list[WritePrint] = Field(
        default_factory=list,
        description=(
            "Each write statement whose function prints its text and the bind map it runs with, and the column each "
            "bind writes (:class:`WritePrint`), in the order of the files and lines."
        ),
    )
    print_loops: list[PrintLoops] = Field(
        default_factory=list,
        description=(
            "The loops holding each print statement of a function :attr:`exit_keeps` reads (:class:`PrintLoops`), in "
            "the order of the files and lines."
        ),
    )
    fall_offs: list[FallOff] = Field(
        default_factory=list,
        description=(
            "Each way a run falls off a function's or a loop's body, of a function :attr:`exit_keeps` reads "
            "(:class:`FallOff`), in the order of the files, loops and lines."
        ),
    )
    loop_targets: list[LoopTarget] = Field(
        default_factory=list,
        description=(
            "Each loop of a function :attr:`exit_keeps` reads and the names it binds (:class:`LoopTarget`), in the "
            "order of the files and lines."
        ),
    )
    order_draws: list[OrderDraw] = Field(
        default_factory=list,
        description=(
            "Each binding of a container in a function whose items' order a random draw decides (:class:`OrderDraw`), "
            "in the order of the files, functions, names and bindings."
        ),
    )
    put_writes: list[PutWrites] = Field(
        default_factory=list,
        description=(
            "Each put of a turn's key into a container a function returns, and each call handed the key, with the "
            "writes of the key's rows before it on every way of the turn (:class:`PutWrites`), sorted by owner and "
            "line."
        ),
    )
    job_files: list[JobFile] = Field(
        default_factory=list,
        description="Each file a function adds to a job it makes (:class:`JobFile`), sorted by owner and line.",
    )
    call_returns: list[CallReturns] = Field(
        default_factory=list,
        description=(
            "For each function a call in an ``if`` / ``while`` test reads, the values its call hands back "
            "(:class:`CallReturns`), sorted by owner."
        ),
    )
    change_points: list[ChangePoint] = Field(
        default_factory=list,
        description=(
            "Where each change a guard's ways list runs, read as a point (:class:`ChangePoint`), in the order of "
            "the files and lines."
        ),
    )
    spread_sets: list[SpreadSet] = Field(
        default_factory=list,
        description=(
            "Each call in a method setting an attribute of ``self`` by a computed name (:class:`SpreadSet`): a spec's "
            "``__init__``, ``pack`` and ``__setstate__``, sorted by owner and line."
        ),
    )
    fields_given: list["FieldsGiven"] = Field(
        default_factory=list,
        description=(
            "The fields a function gives one object from one other object under the same tests "
            "(:class:`FieldsGiven`), by owner and line."
        ),
    )
    file_channels: list["FileChannel"] = Field(
        default_factory=list,
        description=(
            "Each file one function writes and another lists by a pattern holding its name (:class:`FileChannel`), "
            "by reader, then writer."
        ),
    )
    declaration_yields: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "``Class (file)`` -> how many names the extraction read from the "
            "column declaration there.  Every declaration is listed, including "
            "the ones that yielded nothing, which is the point: a form nobody "
            "reads looks exactly like a class with nothing to declare once the "
            "names have been merged away.  Carried on the fragment rather than "
            "logged so that ``spec-declarations-are-read`` can fail on it."
        ),
    )
    annotation_readings: list["AnnotationAudit"] = Field(
        default_factory=list,
        description=(
            "One row per container element annotation the map depends on -- what "
            "it states, what the code actually stores there, and whether "
            "removing it would change any write.  A bare ``Dict`` says nothing, "
            "so these element types are facts the map takes on trust; these rows "
            "are what let two gates check them instead."
        ),
    )
    spec_annotation_forms: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "``file:line`` -> the spec class the extraction read from the "
            "annotation there, empty when it read none.  Listed only where the "
            "annotation's text names a class the corpus declares, so an empty "
            "value means the two readings disagree and the form is one the "
            "extraction does not understand.  Same shape as "
            "``declaration_yields`` and for the same reason: counting what came "
            "back is the only way an unreadable form differs from an absent one."
        ),
    )

    def extend(self, other: "MapFragment") -> None:
        """Merge *other* into this fragment in place.

        Every part but the three that name the build and its inputs, read off
        the model rather than listed here: a list of fields written out by hand
        is a second copy of the model, and the part added next is the one it
        drops.
        """
        for part in type(self).model_fields:
            if part in ("map_id", "derived_from", "instance_record"):
                continue
            held = getattr(self, part)
            if isinstance(held, dict):
                held.update(getattr(other, part))
            elif isinstance(held, int):
                setattr(self, part, held + getattr(other, part))  # a count of what was looked at
            else:
                held.extend(getattr(other, part))


#: The parts of a :class:`MapFragment` that hold the map's nodes, in the order
#: the reader takes them (``lookup._fragment_nodes``).  One tuple for the reader
#: and for ``diff``, because the store and ``diff`` once kept two lists and
#: ``diff`` held seven of the eight kinds the database stored: every log site
#: compared as absent from both builds.  Every other part is the build's own
#: report -- see ``diff.NOT_COMPARED_PARTS``.
MAP_NODE_GROUPS: tuple[str, ...] = (
    "value_enums",
    "subjects",
    "entities",
    "junctions",
    "boundaries",
    "filter_stages",
    "loop_cuts",
    "log_sites",
    "read_sites",
    "function_prints",
    "reach_graph",
)


class AnnotationAudit(BaseModel):
    """Two readings of one annotation the map has to take on trust, side by side.

    Not a node.  This records how much the map trusts a statement PanDA makes
    about a class it cannot otherwise read, which is a fact about the extraction
    rather than about the system, so it belongs in the report and the gates and
    not in the graph.

    Two shapes qualify, and both are trusted for the same reason -- the class
    they name is stated nowhere else in the expression that reaches the write.
    A container's element type (``Dict[str, DatasetSpec]``) has a second
    reading in what the code stores; a context manager's yield type
    (``Iterator[WorkflowSpec | None]``) has one only when the object's usage
    happens to be distinctive, which for two of PanDA's three workflow locks it
    is not.
    """

    where: str = Field(description="``file:line`` of the annotation")
    kind: str = Field(
        default="container",
        description=(
            "``container`` for an element type, ``yield`` for a context "
            "manager's.  Only the first has a stored second reading, so the "
            "agreement gate is about that one and the ablation gate is about "
            "both."
        ),
    )
    container: str = Field(description="the annotated name, for the report")
    stated: str = Field(description="the spec class the annotation names")
    put_in: list[str] = Field(
        default_factory=list,
        description=(
            "Spec classes the code stores in that container, where they resolve "
            "on their own.  Empty means no independent reading was available, "
            "which is not evidence against the annotation -- it is the case the "
            "annotation was asked for."
        ),
    )
    read: bool = Field(
        description=(
            "Whether removing the annotation would change any write in its "
            "scope, in class or in basis.  False means the map does not depend "
            "on it: either it is redundant or a read form is missing."
        )
    )
    audited: bool = Field(
        default=True,
        description=(
            "Whether the ablation had anything to compare.  False where no "
            "spec attribute is written in the annotation's scope, which makes "
            "``read`` vacuous -- the row is kept because its other reading, "
            "what the code puts in the container, is unaffected by that."
        ),
    )
    unsettled: list[str] = Field(
        default_factory=list,
        description=(
            "``line:attribute`` for each write in scope of an attribute the "
            "stated class declares that still resolves by inference or not at "
            "all.  This is what separates the two readings of ``read=False``: "
            "with nothing unsettled the map simply reaches the class another "
            "way, which an annotated tree makes the normal case."
        ),
    )


class DiagnosticTemplate(BaseModel):
    """One place the code assembles text, and the frame it assembles.

    **Deliberately not a node, and deliberately outside promotion.**  Promotion
    answers "is this field worth asking why about?", which for a free-text field
    is the wrong question -- ``ddmErrorDiag`` has no value set to enumerate, and
    a subject node for it would invite a reader to expect a branch table.  The
    question an investigation actually asks of it is the other way round: *this
    message was seen, who wrote it?*  That is an index from a template to an
    anchor, and an index makes no claim about the field, so it needs none of the
    machinery -- no promotion criterion, no threshold, and no rule for telling a
    message from an identifier.

    That last point is what settled the design.  Both structural readings that
    look like they could separate the two were measured and both misclassify:
    the template reading as prose calls ``panda.pp.in.{}.{}`` a message and
    misses ``errorDialog`` (whose other writes go through ``setErrDiag``), and
    "nothing ever compares this field" also matches ``lfn`` and ``jobName``.
    Indexing all of them costs nothing and misleads nobody.

    Only *assembled* text is indexed.  A bare literal is not a template, and an
    exact message can be found by searching the source for itself.
    """

    map_id: str
    derived_from: str
    template: str = Field(
        ...,
        description=(
            "The literal frame, run-time parts as ``{}`` -- what a message "
            "observed in production is matched against."
        ),
    )
    field: str = Field(
        ...,
        description=(
            "Qualified name of the field the text lands in.  Often not a "
            "subject: that is the point."
        ),
    )
    form: str = Field(..., description="attribute | bind")
    anchor: Anchor


class EnumerationWrite(BaseModel):
    """One place the code puts a named enumeration constant into a field.

    The binding between a field and the enumeration that decodes it, which is
    what a reverse index needs and cannot get from the constants alone.  Numbers
    are reused across enumerations by design -- ``taskbuffer.ErrorCode.EC_Kill``
    and ``jobdispatcher.ErrorCode.EC_Watcher`` are both ``100`` -- so the index
    is keyed on ``(namespace, value)``, and decoding a code seen in a record is
    impossible without knowing which field it came from.

    ``errorcode`` calls that binding "separate and explicit, not recoverable
    from the constant's location", and it is right about the location.  It is
    recoverable from the *write*: ``jobSpec.taskBufferErrorCode =
    ErrorCode.EC_Kill`` states the field and the constant in one statement, and
    the corpus does that 79 times over five fields -- three of which are the
    three ``ErrorCode`` modules, one field each.

    Not restricted to error codes, and deliberately: the rule is "a declared
    field assigned a constant the value-enum slice extracted", which also
    catches ``JediTaskSpec.eventService`` and ``JobSpec.job_label``.  Telling
    an error code from any other enumeration would need a classifier, and an
    index makes no claim that would justify one -- the same reason
    :class:`DiagnosticTemplate` indexes every assembled string.

    **Outside promotion**, also for that class's reason: no criterion fires on
    these fields -- every write is tier 2, the right-hand side being a module
    constant rather than a literal -- so their subjects carry none, and rightly.
    "Why is this field 100?" is not the question anyone asks of it; "what does
    100 mean here?" is, and that is an index.
    """

    map_id: str
    derived_from: str
    field: str = Field(
        ..., description="Qualified name of the field written, e.g. JobSpec.taskBufferErrorCode."
    )
    constant: str = Field(..., description="The constant's bare name, e.g. EC_Kill.")
    namespace: str = Field(
        ...,
        description=(
            "The enumeration the constant belongs to, as the value-enum index "
            "keys it.  This is the half that makes an observed value decodable."
        ),
    )
    anchor: Anchor


class FilterStageNode(BaseNode):
    """One reason a candidate was dropped on the way to a selection.

    Brokerage does not pick a site; it narrows a list, twenty-odd times in a
    row, and "the distribution is wrong" means asking *which step* threw the
    candidates away.  That is not a branch table -- every step runs, and each
    removes some -- so it is its own node rather than a junction whose
    branches happen to be cumulative.

    ``criteria_tag`` is the identity, because it is the semantic signature and
    the log line at once: the code emits ``criteria=-diskIO`` per rejected site,
    so a stage keyed on it can be counted directly from production logs and
    survives any refactoring that keeps the tag.  ``funnel_label`` is the
    coarser step the summary counter reports (``diskIO check``), which several
    tags can share -- ``-lowmemory`` and ``-highmemory`` are both
    ``memory check``.  Both appear in logs and they are read differently, so
    both are kept.
    """

    node_type: NodeType = NodeType.FILTER_STAGE
    map_id: str
    derived_from: str
    owner: str = Field(..., description="module::function holding the chain.")
    criteria_tag: str = Field(
        default="",
        description="The tag the code emits, e.g. '-diskIO'.  Empty when the step is unnamed.",
    )
    funnel_label: str = Field(
        default="",
        description="Step name the candidate counter reports, e.g. 'diskIO check'.",
    )
    order: int = Field(default=0, description="Position in the chain, by source order.")
    conditions: list[str] = Field(
        default_factory=list,
        description=(
            "Guards under which a candidate is dropped.  Not solved: the values "
            "come from observation and are substituted in, which is what turns "
            "'120 sites became 3' into a reason."
        ),
    )
    inputs: list[str] = Field(
        default_factory=list,
        description="Identifiers the conditions read -- where the backward walk continues.",
    )
    emits: list[str] = Field(
        default_factory=list, description="Message templates the stage logs when it drops one."
    )
    log_level: Optional[str] = Field(default=None, description="Level of those messages.")
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Log files this stage's messages can land in, e.g. "
            "'panda-AtlasProdJobBroker.log'.  Part of the answer rather than a "
            "fetching detail: the map exists to say which component's log to "
            "read.  Empty when the module declares no logger and is mixed into "
            "nothing, so its output goes to a caller's file that the source "
            "does not name."
        ),
    )
    anchor: Optional[Anchor] = None
    gloss_key: str = Field(
        default="",
        description=(
            "Hash of the enclosing function's text -- the key of the reading "
            "that explains it.  Computed at build time so the input a reader "
            "would be given is chosen by the map and not by whoever asks; the "
            "reading itself is filled in lazily.  Empty when the function "
            "could not be located in the snapshot."
        ),
    )

    @staticmethod
    def make_name(map_id: str, owner: str, signature: str) -> str:
        return f"{map_id}:{owner}:{signature}"


class LoopCutNode(BaseNode):
    """A guard inside a loop that drops the candidate and says why in prose.

    The same cut as :class:`FilterStageNode` and a different kind of node,
    because the two are evidenced differently and every consumer of a stage
    reads the difference.  Brokerage announces its cuts twice in machine-
    readable form -- ``criteria=-diskIO`` per rejected site and
    ``N candidates passed disk check`` per step -- and the whole of ``localize``
    is built on those two.  Everywhere else in the corpus a loop drops its
    candidate with ``continue`` under a guard and a sentence::

        for workQueue in workQueueList:
            for resource_type in resource_types:
                ...
                if not flagLocked:
                    tmpLog_inner.debug("skip since locked by another process")
                    continue

    No tag, no counter, and the sentence is the only name the step has.  Poured
    into ``FilterStageNode`` these arrive with ``criteria_tag`` and
    ``funnel_label`` both empty, which is two fields answering a question they
    were not asked: ``vocabulary`` would offer 75 new chains described in
    brokerage words, ``_leading``'s fallback would open one of them, and
    ``check-map`` would silently add 36 files to what it asks production --
    a footprint decision that was deliberately made once and by hand.

    ``message`` is the identity, for the reason ``criteria_tag`` is one over
    there: it is the semantic signature and the log line at once, so a cut keyed
    on it can be counted from production and survives any edit that keeps the
    wording.  Position is not identity -- the loop moves when anything above it
    does.

    Measured over ``panda-server-source 1.0.2``: 797 of 834 ``continue``
    statements sit inside a loop under a guard, 200 have a logged line in the
    same block, five of those already carry a ``criteria=`` tag and 37 more are
    inside the five brokerage functions the stage recognizer already reads.
    The remaining 153 are this node, over 75 functions in 36 files.
    """

    node_type: NodeType = NodeType.LOOP_CUT
    map_id: str
    derived_from: str
    owner: str = Field(..., description="module::function holding the loop.")
    message: str = Field(
        ...,
        description=(
            "The line logged before the candidate is dropped, with "
            "interpolations rendered as '{}'.  The step's only name."
        ),
    )
    search_key: str = Field(
        default="",
        description=(
            "The longest fixed run of the message -- what to grep production "
            "for.  Not guaranteed to select only this cut: 'skip {}' leaves "
            "'skip'.  ``build-map`` reports the keys that also match another "
            "cut in the same file, which is the threshold-free form of that "
            "worry, and a capped answer says the rest."
        ),
    )
    scope_prefix: str = Field(
        default="",
        description=(
            "The prefix the logger this cut writes through puts on every line, "
            "when the enclosing function builds one -- 'vo={} queue={} cloud={} "
            "pid={} {}'.  Which candidate a line is about is in the prefix, not "
            "the sentence, so this is the key that narrows the question to one "
            "queue or one task.  Empty when the module logs through a bare "
            "logger."
        ),
    )
    order: int = Field(default=0, description="Position within the owner, by source order.")
    loop_line: int = Field(
        default=0, description="Line of the loop header whose iteration this drops."
    )
    conditions: list[str] = Field(
        default_factory=list,
        description="Guards under which the candidate is dropped.",
    )
    inputs: list[str] = Field(
        default_factory=list,
        description="Identifiers the conditions read -- where the backward walk continues.",
    )
    log_level: Optional[str] = Field(default=None, description="Level the message is logged at.")
    log_files: list[str] = Field(
        default_factory=list,
        description="Files the message can land in.  Empty when the module declares no logger.",
    )
    anchor: Optional[Anchor] = None

    @staticmethod
    def make_name(map_id: str, owner: str, signature: str) -> str:
        return f"{map_id}:{owner}:{signature}"


class GlossNode(BaseNode):
    """A reading of one function, and the exact text that reading was given.

    The unit is a function because that is what a reader needs, measured
    rather than assumed.  An arm's own guard is a median of eight lines, but
    only 35 of 927 arms refer to nothing outside it: 96% load names they do not
    bind, a median of four each, and 52% sit in a loop whose header is outside
    their guard.  Following those references -- the backward slice the map
    already names as its method -- reaches a median of 37% of the enclosing
    function and, at the ninetieth percentile, 96% of it.  Slicing would build
    a mechanism to arrive at very nearly the function.

    Sharing is why it is a node at all rather than a field on each junction:
    497 junctions sit in 213 functions, 376 of them share one with another
    junction, and the 109 filter stages sit in five.  Read once per function
    and every arm in it is explained together -- 213 readings rather than 1046.

    ``shown`` is the text that was actually handed over, kept for the same
    reason grep output is written to an evidence file: when a reading is wrong,
    it separates *the input was insufficient* from *the reader misread it*, and
    those want opposite fixes.  It is evidence, never the record -- the source
    tree stays canonical.  Storing the mapped functions instead would not even
    save space: the whole corpus is 5.6 MB of Python, the owner functions alone
    are 1.65 MB of it, and adding the callers a reader might ask for next takes
    that to 63% and then 90%.  The closure does not converge on a subset.  It
    would also cost the oracle, since ``check-map`` rebuilds the fragment from
    source on every run and the offline gates work by comparing two statements
    the *code* makes.

    Identity is ``gloss_key``, the hash of the text.  A reading is only about
    the text it was given, so a changed function is a different node rather
    than a stale field -- which is also why this does not share
    :meth:`JunctionNode.content_hash`: that one hashes a junction's *meaning*
    and deliberately ignores the surrounding source, which is the right key for
    an artefact derived from the branch table and the wrong one for an artefact
    derived from the file.
    """

    node_type: NodeType = NodeType.GLOSS
    map_id: str
    derived_from: str
    gloss_key: str = Field(..., description="Hash of `shown`; the node's identity.")
    owner: str = Field(..., description="module::qualname of the function read.")
    anchor: Optional[Anchor] = None
    shown: str = Field(
        default="",
        description="The exact text the reader was given.  Evidence, not the record.",
    )
    explanation: str = Field(
        default="",
        description=(
            "What the reader made of it.  Empty until something reads it: the "
            "map is built eagerly and this is filled in lazily, when an "
            "investigation actually touches this function."
        ),
    )

    @staticmethod
    def make_name(map_id: str, gloss_key: str) -> str:
        return f"{map_id}:gloss:{gloss_key}"


# ---------------------------------------------------------------------------
# What one investigation makes of the map
# ---------------------------------------------------------------------------
#
# None of these are nodes.  A strategy is the product of asking the map one
# question about one incident; storing it would put an answer into the
# vocabulary the answers are drawn from, and the next build would either
# overwrite it or leave it behind pointing at junctions that have moved.  They
# carry ``derived_from`` for the same reason every node does -- a strategy is a
# statement about one version of the source, and reading one against another
# deployment is exactly the skew the version stamp exists to make visible.


#: What an observation settled about a candidate.
SEEN = "seen"
ELIMINATED = "eliminated"
UNSETTLED = "unsettled"
UNASKABLE = "unaskable"

#: What production answered for one log file.
ANSWER_SEEN = "seen"
ANSWER_ABSENT = "absent"
ANSWER_NO_FILE = "no_file"
ANSWER_INCONCLUSIVE = "inconclusive"
ANSWER_NOT_ASKED = "not_asked"


#: What kind of question a symptom is, which decides which derivation answers it.
#: Not a flag anyone types -- a symptom is resolved out of the map's own
#: vocabulary, and the vocabulary entry carries the kind.  See :class:`MapTerm`.
SYMPTOM_VALUE = "value"
SYMPTOM_DISTRIBUTION = "distribution"


class Symptom(BaseModel):
    """What was observed, in the map's own vocabulary.

    Deliberately not free text.  Turning "the task is stuck in pending" into
    grep terms and ranking thirty files is the retrieval problem the map exists
    to remove; naming a subject and a value instead makes the lookup exact, and
    the quality of the answer stops depending on how well the question was
    phrased.

    **Two kinds, because the system settles values two different ways.**  A
    value is settled by one branch of one junction, so the question is *which
    arm*.  A site list is not settled at all -- brokerage starts with every
    candidate and narrows about twenty-five times, every step runs, and the
    question is *which step threw them away*.  One shape cannot carry both
    without one of them lying, and the kind is what the derivation dispatches
    on.  It is deliberately not a command-line flag: adding an option per
    symptom would put the retrieval problem back in the caller's hands, one
    layer up.
    """

    kind: str = Field(
        default=SYMPTOM_VALUE,
        description=f"{SYMPTOM_VALUE} | {SYMPTOM_DISTRIBUTION}.",
    )
    subject: str = Field(default="", description="Qualified subject, e.g. JediTaskSpec.status.")
    observed: str = Field(default="", description="The value the record actually holds.")
    focus: str = Field(
        default="",
        description=(
            "For a distribution, what the description landed on -- a chain, a "
            "``criteria=-`` tag or a funnel step.  It decides what the answer "
            "*leads* with, never what it contains: the whole chain is read "
            "either way, because a description naming one cut is a guess about "
            "which cut mattered and the evidence is what settles that."
        ),
    )
    task_id: Optional[str] = Field(
        default=None,
        description=(
            "The entity this is about, when there is one.  Without it the "
            "evidence can still say which writers are live, but not which one "
            "wrote *this* row -- a different and much weaker claim, so it is "
            "recorded rather than defaulted."
        ),
    )
    observed_diag: Optional[str] = Field(
        default=None,
        description=(
            "The message the record carries, when it carries one.  The cheapest "
            "evidence in the system and the only kind with no window: it is a "
            "column, so one API call returns it whole, where a log line has to "
            "be found in a rotation under a byte cap.  What it buys is the arm "
            "rather than the junction, because PanDA writes the reason into the "
            "same message it logs."
        ),
    )

    @model_validator(mode="after")
    def _the_kind_has_what_it_needs(self) -> "Symptom":
        """Refuse a symptom its own kind cannot be asked.

        The fields are optional per-field because the two kinds use different
        ones, and leaving it there would let a distribution with no focus reach
        the derivation and come back empty -- an answer shaped like "nothing is
        wrong".  Checked here so the failure is at the point the question is
        formed, where the caller still knows what it meant.
        """
        if self.kind == SYMPTOM_VALUE and not (self.subject and self.observed):
            raise ValueError("a value symptom needs both a subject and an observed value")
        if self.kind == SYMPTOM_DISTRIBUTION and not self.focus:
            raise ValueError("a distribution symptom needs a focus -- a chain, a tag or a step")
        if self.kind not in (SYMPTOM_VALUE, SYMPTOM_DISTRIBUTION):
            raise ValueError(f"{self.kind!r} is not a symptom kind")
        return self


#: What part of the map a vocabulary entry names.  Distinct from
#: ``Symptom.kind``, which says which derivation answers it: several term kinds
#: resolve to one derivation, because a chain, one of its cuts and one of its
#: steps are three ways of pointing at the same brokerage question.
TERM_VALUE = "value"
TERM_CUT = "cut"
TERM_STEP = "step"
TERM_CHAIN = "chain"


class MapTerm(BaseModel):
    """One thing the map can be asked about, and the symptom it resolves to.

    The entry that makes free text tractable.  Asking a source navigator means
    turning a description into grep terms and ranking thirty files; asking the
    map means picking from a set that is *closed and enumerable* -- measured at
    420 entries for PanDA: 296 ``(subject, value)`` pairs, 70 cut tags, 49
    funnel steps and 5 chains.  That number is what "the retrieval problem is
    removed" means quantitatively, and it is small enough to match against
    deterministically and small enough to hand an LLM whole.

    Each entry carries the :class:`Symptom` it resolves to, so resolution has
    nothing to decide beyond which entry the words meant.  Building the symptom
    at the far end instead would put the map's vocabulary into the resolver,
    where it would be a second copy free to drift.
    """

    kind: str = Field(..., description=f"{TERM_VALUE} | {TERM_CUT} | {TERM_STEP} | {TERM_CHAIN}")
    key: str = Field(..., description="How the map spells it, e.g. 'JediTaskSpec.status=exhausted'.")
    words: list[str] = Field(
        default_factory=list,
        description=(
            "The text a description is matched against -- the key split into "
            "words, plus whatever else names the same thing.  A cut carries its "
            "step's words too, because production spells it ``-lowmemory`` and "
            "people say 'memory'."
        ),
    )
    symptom: Symptom


class Match(BaseModel):
    """One vocabulary entry a description could have meant, and how well.

    Ranked rather than chosen.  A description that names two things is a fact
    about the description, and picking one of them silently is the failure mode
    the map was built to remove -- ``too_many_candidates`` answered as though it
    were one candidate.
    """

    term: MapTerm
    score: float = Field(
        default=0.0,
        description=(
            "Share of the entry's own weight the description accounted for. "
            "Words are weighted by how rare they are across the vocabulary, "
            "computed from the vocabulary itself rather than tuned: 'check' "
            "appears in most steps and settles nothing, 'lowmemory' appears in "
            "one and settles it."
        ),
    )
    words: list[str] = Field(
        default_factory=list, description="Which of the entry's words the description said."
    )
    exact: bool = Field(
        default=False,
        description=(
            "The description was this entry's key, spelled the same way.  Kept "
            "as a fact rather than folded into the score: the word weighting "
            "cannot express it -- an entry that carries its step's words too "
            "has a larger denominator and loses to a near-homograph that "
            "carries fewer, which is how ``-t1_weight`` came third to "
            "``-t1weight`` when ``-t1_weight`` was what was typed."
        ),
    )
    tied_with: list[str] = Field(
        default_factory=list,
        description=(
            "Entries scoring exactly the same.  A tie broken by sorting is a "
            "tie decided by how the two keys happen to be spelled -- '-' sorts "
            "below 'T', and nothing about the question said so.  Reported so "
            "the reader breaks it, since the resolver has nothing to break it "
            "with."
        ),
    )


class CandidateBranch(BaseModel):
    """One way a candidate reaches the observed value.

    Junctions were the unit until a symptom came along whose whole question is
    *which arm*: ``setScoutJobData_JEDI`` sends a task to ``exhausted`` from six
    arms, one per reason, and pooling their conditions into one list per
    candidate answers "why" with the union of six answers.  Flattening was
    right for ``pending``, where fourteen of eighteen candidates have no
    condition at all -- and it hid the question here entirely.
    """

    outcome: str
    tier: int = 1
    line: Optional[int] = Field(
        default=None, description="Where the write is, so a reader can go and look."
    )
    tags: list[str] = Field(
        default_factory=list,
        description=(
            "What the code calls this decision -- ``action=set_exhausted`` and "
            "``reason=low_efficiency``.  Both a search key in production's logs "
            "and, where the same message is persisted, the part of the record "
            "that names this arm."
        ),
    )
    messages: list[str] = Field(
        default_factory=list,
        description=(
            "The frames the block records, holes left open.  What names the arm "
            "where no tag does, which in production is most of the time."
        ),
    )
    conditions: list[str] = Field(default_factory=list)
    row_precondition: list[str] = Field(default_factory=list)
    row_precondition_when: list[ConditionalGuard] = Field(default_factory=list)
    matched: bool = Field(
        default=False,
        description=(
            "Whether the message the record carries names this arm.  One "
            "direction only: a match proves this arm decided, and a record that "
            "names none proves nothing, because the field holds the last message "
            "written to it and a later junction may have overwritten it."
        ),
    )


class Handover(BaseModel):
    """What one entry passed in on its way to this candidate.

    Carried on the candidate because the arm's own body is where a trace
    starts and the body reads ``self.taskList``, not ``taskList``.  Naming the
    function that filled it, and with what, is the one step forward from the
    anchor that cannot be taken by reading the arm's own module: the knight
    hands its rows to a worker through a constructor and a thread, so there is
    no call to follow.
    """

    entry: str = Field(..., description="Module the control came from.")
    via: str = Field(..., description="Function there that made the handover.")
    reached_by: str = Field(
        ...,
        description=(
            "``call`` or ``dispatch`` -- which tells a reader what the keys "
            "of ``fields`` are, a parameter or a worker's own attribute."
        ),
    )
    fields: dict[str, str] = Field(
        default_factory=dict,
        description="Name the arm's body reads it under -> the expression supplied.",
    )


class Candidate(BaseModel):
    """One junction that could have produced the observed value.

    The set is the system's real fan-out, not an artefact of how the map was
    built: an expert asked why a task is ``pending`` faces the same eighteen.
    What the map adds is that the enumeration is complete, precomputed, and
    carries the log file to read for each one.
    """

    owner: str
    file: str = Field(default="", description="Where the junction is, for a reader.")
    blob_sha: str = Field(
        default="",
        description=(
            "Hash of the file the map read.  Carried so that reading the code "
            "against a different snapshot is noticed: line drift is one of the "
            "two skew symptoms no gate catches."
        ),
    )
    gloss_key: str = Field(
        default="",
        description=(
            "Key of the reading of its enclosing function.  Carried on the "
            "candidate because eliminating a candidate has to take its reading "
            "with it: the point of the enumeration is that what the evidence "
            "rules out stops being offered."
        ),
    )
    tier: int = Field(
        default=1,
        description=(
            "1 when a branch states this value outright, 2 when the writer is "
            "known and the value is only settled at run time.  A tier-2 "
            "candidate is not eliminated by the value, because 'this one could "
            "have' is the honest answer for it -- unless the branch's own "
            "frames are ones the value does not fit, which is the one case "
            "where the arm rules itself out.  See ``branch_excludes``."
        ),
    )
    dispatch: list[DispatchFanout] = Field(
        default_factory=list,
        description=(
            "Classes a run-time choice inside this junction's class could "
            "have picked.  Carried to the report because a candidate set "
            "nobody can check is three guesses wearing a bracket -- the line "
            "that prints the chosen class travels with it."
        ),
    )
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Where a line about this junction firing can appear -- the caller's "
            "files where it has callers, its own only where it declares a "
            "logger.  Empty means no file can be asked about it at all, which "
            "is a finding rather than a reason to guess one."
        ),
    )
    branches: list[CandidateBranch] = Field(
        default_factory=list,
        description="The arms that reach this outcome, each with its own reason.",
    )
    triggers: list[str] = Field(default_factory=list)
    entries: list[str] = Field(default_factory=list)
    called_from: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line`` of each call placed at the owner -- "
            ":attr:`JunctionNode.called_from`.  What moves a job to "
            "``activated`` is whoever calls ``activateJob``, and the map held "
            "that on the junction without the answer ever saying it."
        ),
    )
    handovers: list[Handover] = Field(
        default_factory=list,
        description=(
            "Entries that passed something in, with what.  Only the ones that "
            "did: an entry handing over nothing says nothing, and listing it "
            "would make 'this path omits the argument' and 'this reader does "
            "not bind positionals' look the same."
        ),
    )
    verdict: str = Field(
        default=UNSETTLED,
        description=f"{SEEN} | {ELIMINATED} | {UNSETTLED} | {UNASKABLE}",
    )
    because: str = Field(default="", description="Why the verdict, in one clause.")

    @property
    def conditions(self) -> list[str]:
        """Every condition any of the arms is under, in order, deduplicated.

        The summary the arms compose to.  Derived rather than stored so that the
        two cannot say different things -- which is the failure the arms were
        introduced to fix, one level up.
        """
        seen: list[str] = []
        for branch in self.branches:
            for condition in branch.conditions:
                if condition not in seen:
                    seen.append(condition)
        return seen

    @property
    def row_precondition(self) -> list[str]:
        """What the row had to already say for any of these arms to land.

        Kept apart from the conditions because the two fail differently: an
        unmet path condition means the code never got here and the log is
        silent; an unmet row precondition means the code got here, said so, and
        changed nothing.
        """
        seen: list[str] = []
        for branch in self.branches:
            for guard in branch.row_precondition:
                if guard not in seen:
                    seen.append(guard)
        return seen

    @property
    def row_precondition_when(self) -> list[ConditionalGuard]:
        """The guards only some of these arms' writes carry, each with when (:class:`ConditionalGuard`)."""
        seen: list[ConditionalGuard] = []
        for branch in self.branches:
            for guard in branch.row_precondition_when:
                if guard not in seen:
                    seen.append(guard)
        return seen

    @property
    def named(self) -> list[CandidateBranch]:
        """The arms the record's message names, if it names any."""
        return [branch for branch in self.branches if branch.matched]


class Observation(BaseModel):
    """One question put to production, and what its answer would settle.

    Asked of both machine groups, not of the one the package suggests.  JEDI
    opens its own TaskBuffer, so ``pandaserver`` code called by a knight runs in
    the JEDI process and logs there; the package is wrong precisely where most
    junctions are.  A service that does not have the file answers "No such file
    or directory", which is cheap and is itself distinguishable from an empty
    match -- so the union costs one extra query and removes a guess.
    """

    log_file: str
    pattern: str
    role: str = Field(
        default="probe",
        description=(
            "``probe`` asks whether this row was moved here; ``control`` asks "
            "whether the file carries that kind of line at all.  Without the "
            "second, a file that never speaks the sentence is indistinguishable "
            "from one whose writer did not fire, and the map's largest group of "
            "junctions is reached through files of exactly that kind."
        ),
    )
    services: list[str] = Field(default_factory=list)
    settles: list[str] = Field(
        default_factory=list, description="Owners of the candidates this can settle."
    )
    control_for: Optional[str] = Field(
        default=None,
        description=(
            "For a control, the probe pattern it controls.  Paired by pattern "
            "rather than by file because one file can carry two probes that are "
            "different sentences -- the value line every writer shares, and the "
            "tagged line one branch names itself with -- and a control answers "
            "for exactly one of them."
        ),
    )
    verdict: str = Field(
        default=ANSWER_NOT_ASKED,
        description=(
            f"{ANSWER_SEEN} | {ANSWER_ABSENT} | {ANSWER_NO_FILE} | "
            f"{ANSWER_INCONCLUSIVE} | {ANSWER_NOT_ASKED}.  Four ways of not "
            "matching and only two of them are answers, which is the whole "
            "reason this is not a count."
        ),
    )
    keep_lines: Optional[int] = Field(
        default=None,
        description=(
            "How many matched lines this question needs kept, where the role's "
            "default is wrong for it.  A probe asking *whether* a writer fired "
            "wants a handful for the report; a probe whose answer **is** the "
            "lines -- every candidate a chain dropped -- wants all of them, and "
            "a trimmed answer there is not a smaller sample but a different one."
        ),
    )
    matched: int = 0
    sample: list[str] = Field(
        default_factory=list, description="A few matched lines, for the report."
    )


#: What the reader a value's follow-up names can do to the row.  Three states,
#: because "a query selects this value" and "something will move this row on"
#: are not the same claim and the map was answering the second with the first:
#: ``analy_pmerge_jobs_wait_time`` selects ``cancelled`` jobs to average a wait
#: time and changes nothing, and the verdict told a reader to go and ask a
#: metrics daemon why it had not picked their row up.
#:
#: The split is by whether the reader is started by something of its own, not
#: by where it lives.  A getter settles nothing and writes nothing either, and
#: saying the row will not move would be just as wrong in the other direction
#: -- what acts is its caller, which the line does not name.
ACTS = "acts"
READS_ONLY_AT_TOP = "reads only, and nothing starts it but its own trigger"
READS_ONLY_FOR_A_CALLER = "reads only, on behalf of whoever called it"


class FollowUp(BaseModel):
    """Whether anything will move the value on, and what to ask if not.

    The other half of the question.  Which junction wrote ``pending`` says how
    the row got where it is; this says whether it is going to leave, and a task
    can be stuck for a reason that has nothing to do with the writer.
    """

    selected: bool = Field(
        ...,
        description=(
            "Whether anything in the map acts on rows by this value -- a "
            "query's predicate or an update's.  Both answer 'will the row be "
            "moved on at all'; ``selected_by`` and ``updated_by`` say which."
        ),
    )
    selection_gates: list[str] = Field(
        default_factory=list,
        description=(
            "Tables bounding what those queries can see, none of which anything "
            "in the map writes.  The reason a row can fail to be picked up while "
            "passing every condition on its own status."
        ),
    )
    selected_by: list[str] = Field(
        default_factory=list,
        description=(
            "The functions whose query selects rows on the observed value.  "
            "Where the row has to be picked up, so where to ask why it was not."
        ),
    )
    reader_acts: str = Field(
        default=ACTS,
        description=(
            "What those readers can do to the row: ``ACTS`` where one settles a "
            "value or writes a row, and one of the two reads-only states where "
            "none does.  Separate from ``selected``, which stays true either "
            "way -- a query really does select on the value; the question this "
            "answers is whether being selected leads anywhere."
        ),
    )
    updated_by: list[str] = Field(
        default_factory=list,
        description=(
            "The functions whose update or delete acts on rows already holding "
            "the observed value.  Not a place the row could have been missed --"
            " an update is the picking up -- so it is named separately and only "
            "answers 'what will move this row' where no query does."
        ),
    )
    creates_rows: bool = Field(
        default=False,
        description=(
            "Whether anything in this map creates rows of the subject's kind.  "
            "Separate from ``created_by`` being empty, which would otherwise "
            "read as 'the map did not look': three kinds of row here are "
            "changed by this corpus and created outside it."
        ),
    )
    created_by: list[str] = Field(
        default_factory=list,
        description=(
            "The functions whose INSERT brings a row of this kind into "
            "existence.  The question a branch table cannot answer, because a "
            "branch is about a value a row already has.  Where the verdict is "
            "'ask whether the command arrived', this is where arriving happens."
        ),
    )
    reader_log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Where those readers' diagnostics land.  Read from the reader's "
            "junction where it settles something and from its "
            ":class:`LogSiteNode` where it does not -- an earlier wording here "
            "said a function that only selects \"has no node to hang a file "
            "on\", which was the state of things the log site node was added to "
            "fix.  Empty is a finding, not a licence to guess a file."
        ),
    )
    reader_statements: list[StatementReading] = Field(
        default_factory=list,
        description=(
            "One entry per statement that asks for the observed value: where "
            "it is, what it asks rows by, what else it requires of them, and "
            "the stretch of its function it owns.  The log file says which log "
            "to read and this says where in the code: ``copyArchive.py::main`` "
            "asks for ``jobStatus='holding'`` from three statements with three "
            "different time limits, and named by the function alone those are "
            "one answer.\n\n"
            "Rendered text was what this held until P1-52, which is why the "
            "conditions and the walk had nowhere to go: a string cannot carry "
            "a skeleton."
        ),
    )
    reader_statements_elsewhere: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "``{reader: how many of its other statements ask on other "
            "values}``.  Counted rather than dropped -- a reader asking what "
            "else this daemon does is asking something real, and a silent "
            "filter would make the listed ones look like the whole of it."
        ),
    )
    guarded_by: list[GuardReading] = Field(
        default_factory=list,
        description=(
            "The functions whose write requires the observed value of the row "
            "-- the movers the queries above cannot show.  With "
            "``reader_statements`` this is the whole of 'what moves the row "
            "on' as the map holds it, and each entry says which half it came "
            "from.  Not ``updated_by``: that also holds writes that act on "
            "rows holding the value and change something else -- a priority, "
            "a share -- and leave the value where it is."
        ),
    )
    returned_by_exclusion: list[StatementReading] = Field(
        default_factory=list,
        description=(
            "Statements that never ask for the observed value and return rows "
            "holding it anyway, because what they pass over is other values -- "
            "see :func:`admits_by_exclusion`.  Not readers: counted among them, "
            "``status NOT IN ('done')`` would select every value but one.  "
            "Without them, ``no query selects on 'defined'`` was the whole "
            "answer for a value a ``NOT IN`` picks up every cycle."
        ),
    )
    refused_by: list[StatementReading] = Field(
        default_factory=list,
        description=(
            "Statements no row of which holds the observed value: they pass "
            "over it outright, in every branch and every way they are built "
            "-- :attr:`ReadSiteNode.refuses`.  The answer to a row that sits "
            "on a value: ``copyArchive``'s reassign and ``lockJobsForReassign`` "
            "both say ``relocationFlag<>2``, so a job holding 2 is one they "
            "leave alone."
        ),
    )
    consulted_by: list[StatementReading] = Field(
        default_factory=list,
        description=(
            "Statements whose subquery checks whether rows holding the observed "
            "value exist -- ``EXISTS (SELECT 1 ... WHERE jobStatus=:st)`` -- and "
            "pick none of them up.  Not readers either: the rows they return "
            "are other rows, and whether those move depends on these."
        ),
    )
    triggers: list[str] = Field(
        default_factory=list,
        description=(
            "Triggers of the query that selects the observed value, where the "
            "map names a reader that is also a junction; otherwise pooled over "
            "the subject's writers, which is the older approximation and stays "
            "as the fallback rather than leaving the field empty."
        ),
    )
    self_repairing: bool = False
    carried_from: list[str] = Field(
        default_factory=list,
        description=(
            "Fields this subject's value is copied from.  Where to take the "
            "question when nothing selects the observed value: the row is not "
            "going anywhere, so the useful question is who wrote the step before."
        ),
    )
    question: str = Field(default="", description="What to ask next, in one sentence.")
    assembled_as: list[str] = Field(
        default_factory=list,
        description=(
            "The frames the observed value fits, of the arms that assemble it "
            "at run time -- set only where nothing in the map selects, guards, "
            "updates or checks rows by it.  Then the rest of this block has "
            "nothing to say: no reader to name, and the triggers and the places "
            "rows are made answer how a row is picked up by a value nothing "
            "picks it up by.  Decided by the observation, not the subject: "
            "``Could not add files to DDM: {}`` is a text an arm assembles, "
            "and the map does not say whether a field holds messages."
        ),
    )
    reader_gaps: dict[str, list[ReaderGap]] = Field(
        default_factory=dict,
        description=(
            "``{reader: where the map could not read its statements on these "
            "rows}``, a :class:`ReaderGap` per statement -- the same judgement "
            ":attr:`GuardReading.gaps` carries for the other half.  Only readers "
            "with one are listed; :func:`bamboo.codemap.strategy.gap_texts` says "
            "them."
        ),
    )
    gaps_note: str = Field(
        default="",
        description="Why no function above carries its gaps, when none could be read.",
    )
    # What ``attach_mover_gaps`` judges with, gathered while the map is open and
    # left out of what is printed or saved: it is the map's, not the answer's.
    mover_sites: dict[str, list["ReadSiteNode"]] = Field(default_factory=dict, exclude=True)
    mover_files: dict[str, tuple[str, Optional[str]]] = Field(default_factory=dict, exclude=True)
    table_kinds: dict[str, Optional[str]] = Field(default_factory=dict, exclude=True)
    spec_class: str = Field(default="", exclude=True)


class StageCut(BaseModel):
    """One filter stage, and what it actually removed for this entity.

    The unit of the brokerage answer.  A stage is not a candidate explanation
    the way a junction is -- every stage runs, on every pass -- so what has to
    be measured is not *whether* it fired but *how much of the list it took*.

    Counted in distinct sites rather than in log lines.  Brokerage re-runs for
    a task many times over the window, so a line count is a count of passes
    multiplied by an effect, and the ranking it produces is about how often the
    task was brokered.  The same weight-not-count reading that made one branch
    the answer for ``'cleanup'``.
    """

    tag: str = Field(default="", description="The ``criteria=-`` token, e.g. '-lowmemory'.")
    funnel_label: str = Field(default="", description="The coarser step, e.g. 'memory check'.")
    owner: str = Field(default="", description="The chain this stage belongs to.")
    order: int = Field(default=0, description="Its position in that chain.")
    line: Optional[int] = Field(default=None, description="Where to go and read.")
    conditions: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(
        default_factory=list, description="What those conditions read -- where a backward walk goes."
    )
    reads: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Attribute name -> the subject the map says that read names.  "
            "Resolved while the map is open, because the rejection line that "
            "supplies the *value* arrives later and by then there is nothing to "
            "resolve it against.  Names several subjects declare and the map "
            "cannot separate are absent here and reported as leads instead."
        ),
    )
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Where this stage's own module writes.  What attributes an observed "
            "tag to a chain: two chains emit ``-status`` and the file the line "
            "landed in is the only thing that separates them.  Empty for a "
            "helper that declares no logger, whose lines surface in whichever "
            "broker called it."
        ),
    )
    sites: list[str] = Field(
        default_factory=list, description="The distinct candidates this cut removed."
    )
    reasons: list[str] = Field(
        default_factory=list,
        description=(
            "What the log line said as it dropped each one, most frequent first "
            "-- ``status=offline (31)``.  These carry the measured values that "
            "made the condition true, which is what turns a condition into a "
            "reason and is why the line is better evidence than re-reading the "
            "value now."
        ),
    )
    verdict: str = Field(default=UNSETTLED, description=f"{SEEN} | {ELIMINATED} | {UNSETTLED}")
    because: str = Field(default="")


class FunnelStep(BaseModel):
    """How many candidates were left after one step, as production counted them.

    Reported in the *map's* order, and aggregated rather than split into
    passes.  Splitting was measured and refused: over 51,128 adjacent pairs
    within one ``(file, machine, run key)``, 11.0% of them show the count going
    *up*, and the largest single offender is inside a pass rather than at its
    boundary.  So "the count only falls, therefore a rise is a new pass" is a
    property the code looks like it has and does not, and every way of guessing
    a boundary this check has tried cost it a false finding.
    """

    label: str
    order: Optional[int] = Field(
        default=None, description="Position in the chain, or None where the map has no step for it."
    )
    most: int = Field(default=0, description="The largest count seen after this step.")
    fewest: int = Field(default=0, description="The smallest.")
    seen: int = Field(default=0, description="How many times the step reported at all.")


class Localization(BaseModel):
    """Which step of a chain threw the candidates away.

    The answer to the second symptom class.  ``follow_up`` has no counterpart
    here: a filter stage carries no entry points, and pooling the chain's
    triggers over the module's junctions is the same over-approximation that
    was reverted once already, so what would have gone in it is reported as a
    gap instead.
    """

    chain: str = Field(default="", description="module::function holding the chain.")
    chains_sharing_the_file: list[str] = Field(
        default_factory=list,
        description=(
            "Other chains whose lines land in the same file.  A task broker calls "
            "a job broker and passes its own log slot, so one file holds two "
            "chains and a tag can belong to either.  Named rather than chosen "
            "between: the map records where a stage's own module writes, not who "
            "delegated to it."
        ),
    )
    log_files: list[str] = Field(default_factory=list)
    cuts: list[StageCut] = Field(
        default_factory=list, description="Ranked by how much of the list each took."
    )
    describes: str = Field(
        default="",
        description=(
            "What the description resolved to, when the map holds a stage for "
            "it: the ``criteria=-`` tag production writes per rejected "
            "candidate, or the funnel label it prints per count.  Empty for a "
            "chain, whose key is an owner and names no single stage."
        ),
    )
    emitted_by: list[StageCut] = Field(
        default_factory=list,
        description=(
            "The stages the map says write that tag.  Beside ``cuts`` rather "
            "than inside it because the two are known at different times and a "
            "reader must not confuse them: this is what the map can say before "
            "anything is asked, while a cut's rank is what production measured. "
            "Without it a described cut was never named at all -- the chain was "
            "printed and the stage inside it was left to be found among a "
            "hundred and nine, as deep as forty-seventh."
        ),
    )
    funnel: list[FunnelStep] = Field(default_factory=list)
    entered: Optional[int] = Field(
        default=None, description="Candidates the first step of the chain counted."
    )
    left: Optional[int] = Field(default=None, description="Candidates the last step counted.")
    passes: int = Field(
        default=0, description="How often the chain reported -- not used to split, only stated."
    )
    sample: str = Field(
        default="partial",
        description=(
            "complete | partial.  Only a complete sample licenses saying a stage "
            "removed nothing: an answer cut off at a byte or match bound is "
            "indistinguishable from a stage that never fired."
        ),
    )


#: Why a backward walk stops instead of continuing.  Each is a terminal
#: category -- a place the value came from that this map does not explain --
#: and naming which one is the answer, not the absence of one.
#:
#: The first six are reached by a :class:`Lead`, hop by hop through the map.
#: The last five are reached by the use-time trace, which walks the source of
#: one arm and gets further down into an expression than the map's own edges
#: do.  One vocabulary for both, because it is one question and two spellings
#: of it drift.  Measured on a prototype walk over the map's 983 locatable
#: arms: the configuration terminal fires 545 times and the external ones 34,
#: neither of which had anywhere to be recorded before this.
STOP_NO_WRITER = "nothing in the map writes that field"
STOP_SHARED_TABLE = "a table the map only ever reads"
STOP_NEEDS_VALUE = "read by the condition, but its value was not observed"
STOP_AMBIGUOUS = "several subjects declare that name and the map cannot say which"
STOP_DESCENT = "another entity's rows, which this derivation does not census"
#: The read side's terminal, and the one the analyser asked for.  A statement
#: that keeps a row hands it to something the map holds a junction for -- the
#: ``holding`` query builds a ``Watcher`` and starts it -- so the map can name
#: exactly where to look next and cannot say what the value became there,
#: which is an observation rather than a derivation.
STOP_HANDED_ON = "handed to a junction the map holds, whose outcome was not observed"
STOP_CONFIG = "a configuration value, set outside the code"
STOP_EXTERNAL = "a value another system supplies"
STOP_UPSTREAM = "a value the database supplies, whose writers the map names"
STOP_PARAMETER = "chosen by whoever called or built this"
#: A call :data:`callfacts.TIME` holds: the value is the time the run read, which its records are stamped with.  The
#: walk goes on through it, to the names a span taken off the time is made of.
STOP_CLOCK = "the time the run read off the clock"


#: Where a lead came from, kept because the three are not equally trustworthy
#: and a trace that cannot tell them apart makes the map's coverage read better
#: than it is.  ``map`` is an edge the extraction recorded; ``callee`` is one
#: hop along a ``self.<method>()`` call, deterministic but assembled here;
#: ``gloss`` is a reading's proposal, a hypothesis the next hop's evidence
#: checks; ``reader`` is a statement that selects a row and hands it on, which
#: is an edge the extraction recorded like ``map`` but from the read side --
#: kept apart because the three map-side suppliers all answer "who wrote this"
#: and this one answers "who picked it up".  ``gloss`` alone does not exist yet.
LEAD_MAP = "map"
LEAD_CALLEE = "callee"
LEAD_GLOSS = "gloss"
LEAD_READER = "reader"


class Lead(BaseModel):
    """Where the answer continues after this one, or the reason it stops.

    **The map is asked once per hop, not once per investigation.**  A symptom is
    not one question but a path: "the task sits in ``finishing``" opens the
    read, the modify and the write, and learning that the modify stalled opens a
    different question -- which job it waits on -- that nobody typed and that
    the evidence, not the description, chose.  The vocabulary being closed is
    what makes each hop a selection out of a known set; the set of *paths* is
    not closed and does not need to be.

    So this deliberately does not recurse.  A hop needs evidence before the next
    one is worth taking, and evidence collection is a separate cadence -- a
    ``derive`` that walked would have to reach production from inside the
    derivation, which is the split the two phases exist to keep.  The loop
    belongs to whoever holds the history: enumeration is the map's job and
    selection is the reasoning's, and that seam is where an LLM can sit while
    still being checkable.

    A lead that continues carries a whole :class:`Symptom`, so the caller can
    put it straight back in.  That is the contract, and it is why a field read
    without a value *stops*: naming something to go and observe is a true and
    useful answer, but it is not yet a question the map can be asked.
    """

    field: str = Field(..., description="What was carried or read, qualified where known.")
    symptom: Optional[Symptom] = Field(
        default=None,
        description="The next question, ready to ask.  None when the walk stops here.",
    )
    stop: str = Field(
        default="",
        description="Why it stops, when it does -- one of the STOP_* categories.",
    )
    why: str = Field(default="", description="What opened this, in one clause.")
    opened_by: str = Field(
        default="",
        description=(
            "The candidate or cut that opened it.  Kept so that eliminating a "
            "candidate takes its leads with it: a walk that keeps descending "
            "from a branch the evidence ruled out is following a path the "
            "system did not take."
        ),
    )
    source: str = Field(
        default=LEAD_MAP,
        description=(
            "Which of the LEAD_* suppliers proposed it.  Separate from "
            "``opened_by``, which names *whose* survival it depends on and is "
            "what the eliminator filters by; this names *how sure* it is."
        ),
    )


#: What a :class:`TraceStep` is a step of.  ``write`` is the arm itself;
#: ``binding`` and ``loop-target`` are reaching definitions inside one
#: function; ``handover`` is the one crossing the map supplies, from a
#: worker's own attribute to the expression the knight built it with; and
#: ``unbound`` is a name this function does not bind, which is where the walk
#: either crosses or stops.  ``print`` is a logging call a reader started
#: from, with the names its message reads; ``return`` is below.
TRACE_WRITE = "write"
TRACE_PRINT = "print"
#: What a called function hands back, where the walk went into the call to
#: explain a value bound from it.  Named after the call, not after the name it
#: was bound to: its expression is in the callee's terms.
TRACE_RETURN = "return"
TRACE_BINDING = "binding"
TRACE_LOOP = "loop-target"
TRACE_HANDOVER = "handover"
TRACE_UNBOUND = "unbound"

#: :attr:`TraceStep.role` of a step that says which row a loop was on.
ROLE_ITERATION = "iteration"


#: What a skeleton row is.  ``branch`` is a compound statement's header and
#: carries no pattern; ``print`` is a line production writes; ``arm`` is one of
#: the writes the map sent the reader here for.
SKELETON_BRANCH = "branch"
SKELETON_PRINT = "print"
SKELETON_ARM = "arm"


class MapEntry(BaseModel):
    """An entry a printed map may hold where it is printed, and what fills it.

    ``varMap[":status"] = taskSpec.status`` before ``tmpLog.debug(sql + comment + str(varMap))``: the record prints
    ``':status': 'running'``, and this says the value is ``taskSpec.status``.
    """

    key: str = Field(
        description=(
            "The key: its value where the source spells it (``:status``); where it is computed, the source's "
            "spelling of it (``crKey``, ``f':old_{i}'``); empty for a map bound to a spec's ``valuesMap()``."
        )
    )
    expression: str = Field(description="What fills the entry, as the source spells it.")
    line: int = Field(description="The line filling it: the store, or the binding whose literal holds it.")
    computed: bool = Field(default=False, description="Whether the key is computed at run time.")
    row: str = Field(
        default="",
        description=(
            "Where the entries are a spec's ``valuesMap()`` copied -- ``for k, v in taskSpec.valuesMap().items(): "
            "varMap[k] = v``, or the map bound to it -- the spec, ``taskSpec``: each key is ``:`` and an attribute "
            "of it, holding that attribute."
        ),
    )


#: :attr:`HoleRow.row`: the run's own row, another row.
HOLE_ROW_OWN = "own"
HOLE_ROW_ANOTHER = "another"
#: :attr:`HoleRow.value`: as the rows' statement fetched it; as the object holds it at the print.
HOLE_VALUE_READ = "read"
HOLE_VALUE_HELD = "held"


class HoleRow(BaseModel):
    """Whose row a print hole's value is, for one of its sources (:attr:`SkeletonHole.rows`): the run's own -- the row
    the run's key names -- or another's, and whether the value is as a statement read it or as an object holds it.

    insertFilesForDataset_JEDI prints ``masterStatus`` under the run keyed ``datasetSpec.jediTaskID`` /
    ``datasetSpec.datasetID``: the statement at 1142 picks its rows by ``datasetID=:datasetID`` filled with
    ``datasetSpec.masterID``, so the value is another row's (``by`` "datasetID <- JediDatasetSpec.masterID"), as
    read; ``datasetSpec.status`` at 1212 is the run's own row's field, as held -- what the next write puts.
    """

    line: int = Field(description="The source's line (:attr:`KeySource.line`): the fetch, or the object's binding.")
    site: int = Field(default=0, description="For a row's column, the line of the statement that read the rows.")
    column: str = Field(
        description="The source's column (``jedi_datasets.status``), or the object's field (``JediDatasetSpec.status``)."
    )
    row: str = Field(
        default="",
        description=(
            f"``{HOLE_ROW_OWN}`` -- every column of the run's key of the rows' class is picked by the run key's own "
            "expression, as the function fills the bind, nothing binding its root again: of a key expression's "
            "columns, those naming the table's rows (its key less its dated columns) where there are any; "
            f"``{HOLE_ROW_ANOTHER}`` -- a column of it is picked by another value, or the rows are another table's "
            "(*by*); empty where not read (*why*)."
        ),
    )
    by: list[str] = Field(
        default_factory=list,
        description=(
            "For another row, how: each key column picked otherwise (``datasetID <- JediDatasetSpec.masterID``), or "
            "``table JEDI_Tasks``."
        ),
    )
    value: str = Field(
        default="",
        description=f"``{HOLE_VALUE_READ}`` for a row's column, ``{HOLE_VALUE_HELD}`` for an object's field.",
    )
    why: str = Field(default="", description="Why *row* is empty: the first rule that did not hold.")


class SkeletonHole(BaseModel):
    """One hole of a printed line, and the expression the source fills it with.

    The pattern says where a value goes and how far it can run; this says
    *which* value.  A reader who has the line in hand reads each hole back
    against its expression -- ``prodSourceLabel`` out of ``{str(e)} :
    {self.job.prodSourceLabel} in {self.job.jobStatus}`` -- which the pattern
    alone cannot tell it.

    *columns*, *stops*, *listed* and *aggregate* are read on the map's own rows
    only, the holes of :attr:`FunctionPrintsNode.statements`
    (:func:`bamboo.codemap.panda.runs.attach`): a skeleton ``trace.walk`` makes
    leaves them empty, and an empty *columns* there says nothing of the value.
    """

    expression: str = Field(description="What fills the hole, as the source spells it.")
    prints: str = Field(
        default="token",
        description="token | text | number -- how the value prints, read off the syntax.",
    )
    appended: bool = Field(
        default=False,
        description=(
            "Whether this hole is what ``+=`` adds after the message was first "
            "written, where the ways it is added are not told -- a loop adds on "
            "every turn; where they are, each way's parts are joined in order "
            "and are holes or text like any other.  Always the last hole, and "
            "left out of the pattern."
        ),
    )
    group: int = Field(
        default=0,
        description=(
            "The group of the row's ``capture`` -- of ``prefix_capture`` for a hole of the mark -- that holds what "
            "this hole printed, counted from 1.  Holes side by side share one, whose text is theirs joined: "
            "``f\"{a}{b}\"`` cannot say where ``a`` ends.  0 where the row has no capture."
        ),
    )
    entries: Optional[list[MapEntry]] = Field(
        default=None,
        description=(
            "Where the hole prints a map whole (``str(varMap)``), the entries it may hold there, on the binding "
            "that reaches the print: each filled after it on a path to the print and not filled again before it "
            "(:func:`mapentries.entries`).  ``None`` where the hole is not read as a map; ``[]``, a map with no "
            "entry known."
        ),
    )
    entries_open: list[int] = Field(
        default_factory=list,
        description=(
            "Where *entries* is read, the lines on a path to the print where the map may get entries the source "
            "does not spell: ``varMap.update(other)``, a call it is handed to, ``varMap = f()``; 0 for a "
            "parameter.  Empty: *entries* are every entry it may hold."
        ),
    )
    line: int = Field(
        default=0,
        description=(
            "The line of the statement writing the hole out: the print's, or the binding's of a message built before "
            "it (``tmpMsg = f\"...{prodUserName}...\"``).  0 where the source does not say."
        ),
    )
    lines: list[int] = Field(
        default_factory=list,
        description=(
            "Where bindings at more than one line write the hole out alike, so one row says them all: each line, "
            "*line* among them, sorted -- ``isValidMergeJob``'s ``retVal = False`` at 1979 and at 1985 for "
            "``ret={retVal}``.  Empty where *line* is the only one."
        ),
    )
    columns: list[str] = Field(
        default_factory=list,
        description=(
            "For a hole of the message, ``Class.attribute`` for each column the value is read to be, as "
            ":attr:`RunKey.columns` reads a mark's, at :attr:`line`: what a reader asks a log by when the line names "
            "a row by other values than its key (``doForPriorityMassage``'s ``prodUserName``)."
        ),
    )
    literals: list[str] = Field(
        default_factory=list,
        description=(
            "For a hole of the message every way of whose value ends at a literal -- a caller's, a default, a "
            "constant a name is bound to -- and that reads no column: the text each prints, sorted.  Its group of "
            "the row's ``capture`` is then these alone, where it holds no other hole: ``JobBrokerBase."
            "add_summary_message``'s ``{message}``, one of the 49 its callers hand, not any text."
        ),
    )
    stops: list[KeyStop] = Field(
        default_factory=list,
        description=(
            "Where each reading of the value stopped, as :attr:`RunKey.stops` says it, whether *columns* names a "
            "column of a class holding rows or not."
        ),
    )
    listed: bool = Field(
        default=False,
        description=(
            "Whether the hole prints several values of *columns* at once: a list the function makes and only appends "
            "to, or a slice of it (:func:`bamboo.codemap.panda.keycolumns.listed`) -- copyArchive's ``killJobs for "
            "Pending ({str(jobs[iJob:iJob + nJob])})``, a hundred PandaIDs of the rows its SELECT returned.  Or a "
            "list a statement's ``IN`` list is filled with, or with its elements through a new list "
            "(:meth:`bamboo.codemap.panda.keycolumns.Reader.read`'s *listed*): reassignShare's ``Start reassigning "
            "{jedi_task_ids}``, cut by ``create_shards`` into the shards its SELECT's ``jediTaskID IN (...)`` is "
            "filled with.  A reader finds a row's value inside the printed list."
        ),
    )
    made: list["MadeString"] = Field(
        default_factory=list,
        description=(
            "For a hole of the message, each string a reading of its value ended at that the source makes from "
            "parts, part by part (:attr:`RunKey.made`)."
        ),
    )
    aggregate: Optional[RowAggregate] = Field(
        default=None,
        description=(
            "Where the hole prints a select item that is a column's ``MAX`` or ``MIN`` over a ``GROUP BY`` (the one "
            "aggregate its stops carry, :attr:`KeyStop.aggregate`): copyArchive's ``maxModTime={maxModificationTime}``, "
            "``MAX(JobSpec.creationTime)`` by ``JobSpec.jobDefinitionID``, ...  Not among *columns*: no row holds it."
        ),
    )
    sources: list["HeldSource"] = Field(
        default_factory=list,
        description=(
            "For a hole naming a column (*columns*), the ways of its value read at the statement printing it, as a "
            "run key's are where the run binds its logger (:attr:`RunKey.sources`, "
            ":func:`bamboo.codemap.panda.heldfrom.hole_ways`): insertFilesForDataset_JEDI's ``masterStatus`` at 1145 "
            "is ``None`` from 1137 or the ``jedi_datasets.status`` of the rows the statement at 1142 reads."
        ),
    )
    way_stops: list[KeyStop] = Field(
        default_factory=list, description="Each way of the value at the print not read to its end (as *sources*)."
    )
    rows: list[HoleRow] = Field(
        default_factory=list,
        description=(
            "Whose row each of *sources* that is a row's column or an object's field holds, against the runs the "
            "statement prints through (:class:`HoleRow`)."
        ),
    )


class SkeletonLine(BaseModel):
    """One row of what a function prints, in source order, with the arms in place.

    The artefact a reader aligns a grepped log region against.  The map's
    ``log_pattern`` is one sentence for a whole function, settled at build time
    by majority over every writer of the subject; matched against a region it
    says the function ran and nothing more.  A skeleton says *which branch*,
    because the lines either side of an arm are in the region too and the
    nesting says which of them can have been printed together.

    Deliberately not one row per arm.  A line that reports nothing about the
    value -- ``log.debug(blah1)`` before a write and ``log.debug(blah2)`` after
    it -- still proves the write ran when both turn up, and a shape that
    insists every row name the value cannot express that at all.  ``value`` is
    the stronger reading kept beside the weaker one: where the observed value
    does land in a hole, the pattern with it filled in is narrower than the
    pattern without, so both are rendered and the row carries each.

    Not written into the map as it stands.  Like the rest of the walk it is a
    reading of the tree the map was built from, and is refused outright when
    that is not the tree at hand.  The print rows' fields that no question
    changes are stored, once per function -- see :class:`FunctionPrintsNode`.
    """

    kind: str = Field(description=f"{SKELETON_BRANCH} | {SKELETON_PRINT} | {SKELETON_ARM}")
    line: int = Field(description="Where in the file this row is.")
    depth: int = Field(default=0, description="How deep the nesting is at this row.")
    text: str = Field(
        default="",
        description="The branch's header or the arm's statement, as the source spells it.",
    )
    pattern: str = Field(
        default="",
        description="The line as a pattern, with every hole left open.  Empty when refused.",
    )
    refused: str = Field(
        default="",
        description="Why no pattern was rendered, when none was -- shown in its place.",
    )
    keyed: bool = Field(
        default=False,
        description=(
            "Whether the pattern is a question only together with the entity's "
            "key: too little literal to ask on its own -- ``Try:`` -- and "
            "exactly the question among one job's lines."
        ),
    )
    holes: list[SkeletonHole] = Field(
        default_factory=list,
        description="Every hole of the pattern, in order, with what fills it.",
    )
    capture: str = Field(
        default="",
        description=(
            "The line as a pattern that reads its holes' values back: every hole a group (:attr:`SkeletonHole.group`), "
            "closed as ``pattern`` closes it, the leading ones kept and the last running to the end of the text.  "
            "Searched in a record's message with ``re.S``, so a last hole takes the record's continuation lines too "
            "-- ``str(varMap)`` after an SQL text, a traceback after ``f\"execute() : {e}\"``; or, after "
            "``prefix_capture``, matched against the record whole (:func:`bamboo.codemap.trace.reads_whole`), which "
            "tells the row's own line from another row's holding its text as far as the holes' classes can: each a "
            "guess from the literal after it, so a record only its literals read is neither "
            "(:func:`bamboo.codemap.trace.reads_literally`).  Apart from "
            "``pattern``, the text a search sends, which leaves out the holes at either end because an unanchored "
            "search asks nothing more with them.  Empty when refused."
        ),
    )
    prefix: str = Field(
        default="",
        description=(
            "What the logger writes before the message, as a pattern: the "
            "mark of the call that made it, followed back on every path -- a "
            "``LogWrapper``'s prefix, a ``MsgWrapper``'s token, "
            "``make_logger``'s ``method <token>`` -- ``archiveJob\\ <\\ "
            "PandaID=.*?\\ jediTaskID=.*?\\ >\\ `` for a proxy method's "
            "``create_tagged_logger(comment, f\"PandaID={job.PandaID} "
            "jediTaskID={job.jediTaskID}\")``.  A wrapper's mark comes after "
            "the mark of the logger it wraps, which is one hole where it is "
            "not read (the setupper's ``.*?<run>\\ ``, over a time stamp); a "
            "logger declared a plain ``logging.Logger`` marks nothing.  As the "
            "logger writes it, leading blanks and all: a ``MsgWrapper``'s token "
            "``\" < jediTaskID=... >\"`` starts with one, which a log line's "
            "padded level hides, so a reader that cuts the line after the level "
            "does not see it.  Apart from ``pattern`` because "
            "the line holds it before the message, and it names the writer "
            "where the message alone -- ``start``, ``done`` -- is shared by "
            "many.  Where the paths make the logger with different marks, a "
            "row per mark, alike but for this and ``prefix_holes``: the line "
            "carries one of them -- ``activateJob``'s ``PandaID=None`` where it "
            "is handed no job and ``PandaID=.*?`` where it is.  Empty where none "
            "is read, and then ``prefix_hole`` says why when the logger may "
            "write one."
        ),
    )
    prefix_hole: str = Field(
        default="",
        description=(
            "Why ``prefix`` is empty where the logger may write one: the "
            "row has no pattern, a path back from the call stops short of "
            "where its logger is made, or a mark does not fold -- a prefix of ``None`` (a time "
            "stamp).  Empty where ``prefix`` is the whole reading: said, or a "
            "logger that marks nothing (``getLogger``, ``setup_logger``, a "
            "``LogWrapper`` built with none), whose lines start with the "
            "message.  Apart from ``prefix``, which a reader narrows records "
            "by and reads empty as not narrowing: an empty ``prefix`` alone "
            "does not say the line starts with the message."
        ),
    )
    prefix_stamp: bool = Field(
        default=False,
        description=(
            "Every mark the logger is made with on the row's paths is a time stamp or none -- ``LogWrapper(_logger, "
            "None)``: ``prefix_hole`` says the stamp, and the mark holds no value of the run.  False where another "
            "mark is made on a path too: that mark is not read."
        ),
    )
    prefix_holes: list[SkeletonHole] = Field(
        default_factory=list,
        description=(
            "Every hole of ``prefix``, in order, with what fills it, as "
            "``holes`` has the message's: ``job.PandaID`` and "
            "``job.jediTaskID`` for ``archiveJob``'s mark, as the function "
            "filling it spells them."
        ),
    )
    prefix_capture: str = Field(
        default="",
        description=(
            "The mark as a pattern that reads ``prefix_holes``' values back: each a group, in order, the literal at "
            "its ends without blanks.  Matched whole against the mark a record carries between its level and its "
            "message, its blanks stripped -- ``get_result < async_id=(.*?) >``.  Empty where ``prefix`` is."
        ),
    )
    arms: list[int] = Field(
        default_factory=list,
        description=(
            "The arms this row can have been printed alongside.  One of them "
            "means the row names which arm ran; several mean it does not."
        ),
    )
    value: str = Field(
        default="",
        description="The same line with the observed value in its hole, where one lands.",
    )
    hole: str = Field(
        default="", description="The expression whose place the observed value takes."
    )
    because: str = Field(
        default="", description="Why that hole is the one the value fills."
    )


class PrintRow(BaseModel):
    """One way a logging call can print: a :class:`SkeletonLine` print row less the question.

    The fields are the skeleton's, read the same way and meaning the same
    thing.  What is left out is what an asking changes -- the arms a row was
    printed alongside, and the observed value in its hole.
    """

    text: str = Field(description="The message as the source spells it, or as a binding wrote it.")
    pattern: str = Field(default="", description="As :attr:`SkeletonLine.pattern`.")
    refused: str = Field(default="", description="As :attr:`SkeletonLine.refused`.")
    keyed: bool = Field(default=False, description="As :attr:`SkeletonLine.keyed`.")
    holes: list[SkeletonHole] = Field(
        default_factory=list, description="As :attr:`SkeletonLine.holes`."
    )
    capture: str = Field(default="", description="As :attr:`SkeletonLine.capture`.")
    prefix: str = Field(default="", description="As :attr:`SkeletonLine.prefix`.")
    prefix_hole: str = Field(default="", description="As :attr:`SkeletonLine.prefix_hole`.")
    prefix_stamp: bool = Field(default=False, description="As :attr:`SkeletonLine.prefix_stamp`.")
    prefix_holes: list[SkeletonHole] = Field(
        default_factory=list, description="As :attr:`SkeletonLine.prefix_holes`."
    )
    prefix_capture: str = Field(default="", description="As :attr:`SkeletonLine.prefix_capture`.")


#: How a print statement's ``log_files`` was found -- see
#: :func:`~bamboo.codemap.panda.recognizers.logfile.statement_files`.
#: ``logger``: the logger the call is made on was followed, on every path, to
#: the files it opens, so a line absent from all of them was not printed.
#: ``partly``: some paths were followed and some were not, and the module's own
#: files stand in for the rest -- the list can name a file the line never
#: reaches.  ``module``: nothing was followed, and the list is the module's.
#: ``stream``: a built-in ``print()``, no logger: the list is the files a
#: service template sends its stream to (:attr:`PrintStatement.log_files_from`),
#: empty where no template's process running it sends it to one.
LOG_FILES_FOLLOWED = "logger"
LOG_FILES_PARTLY = "partly"
LOG_FILES_OF_MODULE = "module"
LOG_FILES_STREAM = "stream"
#: :attr:`FunctionPrintsNode.function` of a module's own body, whose owner is ``file::<module>``.
MODULE_BODY = "<module>"


class RunRef(BaseModel):
    """A run another function starts, by where a reader finds it: the :class:`RunStart` at ``line`` among the runs of
    ``owner``'s :class:`FunctionPrintsNode` (:attr:`PrintStatement.handed_runs`)."""

    owner: str = Field(
        description=(
            "The node holding the run: the function binding its logger, or, for "
            "an object's run whose ``__init__`` prints nothing, the first by "
            "name of the nodes holding it (the class's methods that print)."
        )
    )
    line: int = Field(description="The run's :attr:`RunStart.line`.")


class PrintStatement(BaseModel):
    """One logging call or built-in ``print()`` and every way it can print, in the order the skeleton gives them."""

    line: int = Field(description="The statement's first line, where the skeleton puts its rows.")
    level: str = Field(
        description=(
            "The logger method called: debug, info, warning, error, critical; ``print`` for a built-in ``print()``, "
            "whose line is its arguments joined by its separator, with no prefix."
        )
    )
    rows: list[PrintRow] = Field(
        default_factory=list,
        description=(
            "One per way the call can print, at least one: a message that "
            "cannot be written out still has a row, with the reason."
        ),
    )
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "The files this call's lines land in: those of the logger it is "
            "made on, followed to where that logger was opened.  A logger the "
            "caller handed in lands in the caller's file."
        ),
    )
    log_files_basis: str = Field(
        default="",
        description=(
            f"How ``log_files`` was found: {LOG_FILES_FOLLOWED!r}, "
            f"{LOG_FILES_PARTLY!r}, {LOG_FILES_OF_MODULE!r} or {LOG_FILES_STREAM!r}."
        ),
    )
    log_streams: list[str] = Field(
        default_factory=list,
        description=(
            "The streams this call's lines are written to where its logger is the standard library's with a "
            "``StreamHandler`` on one -- ``stdout`` or ``stderr`` of the process running it --, followed as "
            "``log_files`` is: the daemon master's lines, written to its stdout.  A ``print()``'s: its ``file=``'s "
            "where that is ``sys.stdout`` or ``sys.stderr``, else ``stdout``; none where it names another file.  The "
            "file a stream goes to is the service template's (:attr:`log_files_from`)."
        ),
    )
    log_files_from: list[str] = Field(
        default_factory=list,
        description=(
            "``<template>:<line>`` of each service template line starting a process this call runs in with one of "
            ":attr:`log_streams` sent to a file (:class:`StreamRedirect`), whose name is then in ``log_files``: "
            "``panda_daemon_stdout.log`` for the daemon master's lines."
        ),
    )
    runs: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the owner's runs (:attr:`FunctionPrintsNode.runs`) "
            "whose logger this call can print through.  Empty where its "
            "logger is none of them -- a parameter, the module's logger -- "
            "and then the rows' ``prefix_hole`` says how it is bound."
        ),
    )
    handed_runs: list[RunRef] = Field(
        default_factory=list,
        description=(
            "The runs of a logger this call prints through that the owner and "
            "its object do not start, found as ``log_files`` and the prefix "
            "are, back on every path to the calls making the logger "
            "(:meth:`~bamboo.codemap.panda.recognizers.logfile.LoggerFiles."
            "makers_of`): ``doGenerate`` prints through the ``tmpLog`` "
            "``JobGeneratorThread.runImpl`` binds and hands it, that run.  Every run the "
            "paths reach -- ``BaseModule.dump_error_message`` is handed every "
            "DB proxy method's logger, 418 runs -- and a run made by a call "
            "the binding's function returns from (``create_tagged_logger``) "
            "at the caller's binding.  A run a function starts without "
            "printing has no node and is not said; a path the walk does not "
            "close, the rows' ``prefix_hole`` says."
        ),
    )
    tests: list[EnclosingTest] = Field(
        default_factory=list,
        description=(
            "Every ``if`` of the function whose branch holds the call, outermost first, with the side it sits on and "
            "the loop around it (:class:`EnclosingTest`, as :attr:`ExitKeeps.tests` says an exit's): "
            "``insertNewJob``'s print at 3560 (pin s) sits under 3555 ``useJEDI and ...`` and 3559 "
            "``no_late_bulk_exec``, its print at 3564 under 3555 alone -- a pass printing 3564 and not 3560 went "
            "past 3559 on its false side.  Empty where no ``if`` holds it."
        ),
    )
    handed: list["RunCall"] = Field(
        default_factory=list,
        description=(
            "Each route of calls into the owner, out through each forwarder handing one of its own parameters on, "
            "that hands a parameter the rows' holes read a literal, its default or a constant bound again, with what "
            "it hands each such parameter (:class:`RunCall`, as :attr:`RunStart.calls` says a run's tests'): "
            "``send_command_task_panda_db``'s ``start com=...`` (pin j) hears ``comStr`` ``'pause'`` from "
            "AtlasProdWatchDog 229 through ``TaskBuffer.sendCommandTaskPanda``.  A route handing each only an "
            "expression is not here: the holes' sources say those."
        ),
    )


#: :attr:`RunKey.columns` for a mark the logger stamps with the time it was made.
RUN_KEY_TIME = "time"

#: Each :attr:`KeyStop.kind`, and how :meth:`KeyStop.said` says it.  The
#: wording is here rather than in the dump: a reader gets this module's, and
#: rewording it rebuilds no map.
KEY_STOPS: dict[str, str] = {
    "no_caller": "{name} is a parameter of {at}, and no call of it is placed",
    "callers_up": "{name} is a parameter of {at}, {what} calls up: the calls further up are not read",
    "handed_spread": "{name} is a parameter a call's *args or **kwargs may fill at {at}",
    "callers_failed": "reading the calls of {at} failed: {what}",
    "outside": "{name} is bound outside {at}",
    "bound": "{name} is {what} at {at}",
    "element": "{name} is an element of {what} at {at}",
    "row_item": "it is a part of {name}'s rows that is no one select item whole ({what}), at {at}",
    "value": "it is {what} at {at}",
    "undeclared": "the class of {name} is not declared at {at}",
    "several": "{name} is declared as several classes at {at}: {what}",
    "declaration_failed": "reading the declaration of {name} failed: {what}",
    "no_row": "{name} holds no row",
    "spread": "handed to *args or **kwargs at {at}",
    "hole": "handed to a call not placed at {at}",
    "cut": "following it from {at} stopped at its cap on {what}, so it can be used further than read",
    "capped": "a path holding it, {name}, has too many parts to be followed, at {at}",
    "sources_capped": "{name} ends at {what}, more than one record keeps, at {at}",
    "sources_merged": "{name}'s ways ending alike through the same f-strings are kept once: {what}, at {at}",
    "no_class": "keys {name}, a table no class holds, at {at}",
    "not_declared": "keys {name}, which {what} does not declare, at {at}",
    "no_use": "no use of it in {at} or the calls it is handed to names a column",
    "failed": "reading its uses failed: {what}",
    "not_found": "{name} is not spelled in the statement at {at}",
    "missed": "a call of {name} may not be placed: {what}",
    "unbound": "{name} is read at {at} before a binding of it",
    "unread_binding": "{name} is read at {at} where {what} may bind it, which is not read",
    "cycle": "{name} is reached again on its own way at {at}",
    "open": "the call at {at} may also land somewhere not read: {what}",
    "generator": "the call at {at} makes a generator of {name}, not what {name} returns",
    "raises": "{name} goes no further than {at}: {what} on it",
    "no_meeting": "{name} and the read run in no one function's call: no function is on both ways",
    "unnamed": "between the read and {name}, {at} holds the object by no name: {what}",
    "write_first": "{name} runs only before the read in {at}",
    "no_bind": "{name} is filled by no assignment of the bind map the write at {at} runs with",
    "receiver": "the call at {at} runs {name} on an object it does not name",
    "computed": "{name} may be set at {at} by a name computed there: {what}",
    "method": "{name} is a method or property the class defines at {at}",
    "uncarried": "{name} was stored carrying its change at {what} by where and how only: what that change stores is "
    "not read",
    "ruled_out": "{name}'s own tests at {what} rule out every value it is given where it is read at {at}",
}


class RowAggregate(BaseModel):
    """A select item that is one value over the rows a ``GROUP BY`` makes one, not any row's: one column's ``MAX``,
    ``MIN``, ``SUM`` or ``AVG`` -- copyArchive's ``MAX(creationTime)`` of ``jobsDefined4`` grouped by
    ``jobDefinitionID, prodUserName, ...`` printed as ``maxModTime={maxModificationTime}`` --, how many rows there are
    (``COUNT(*)``), or how many hold a value in a column: prepareTasksToBeFinished_JEDI's ``SUM(CASE WHEN
    f_status='finished' THEN 1 ELSE 0 END)``, ``COUNT`` of ``JediFileSpec.status`` with *value* ``'finished'``, over
    the distinct ``(jediTaskID, status, walltimeUnit, PandaID, status)`` its derived table hands out (*counted*).

    Where the record spells columns as classes declare them (a hole, a stop), so are these; where it spells
    ``table.column`` (a guard's or a key's source), so are these."""

    fn: str = Field(description="``MAX``, ``MIN``, ``SUM``, ``AVG`` or ``COUNT``.")
    column: str = Field(
        default="",
        description=(
            "The column it is of: ``JobSpec.creationTime``; for a ``COUNT`` with *value*, the column tested; empty "
            "for ``COUNT(*)``."
        ),
    )
    value: str = Field(
        default="",
        description="For a ``COUNT`` of the rows holding a value in *column*: the value, as written (``'finished'``).",
    )
    group_by: list[str] = Field(
        default_factory=list,
        description=(
            "The ``GROUP BY`` columns, as the table's class declares each, else ``table.column`` as written; empty "
            "where the statement groups nothing (one value over every row it selects)."
        ),
    )
    counted: list[str] = Field(
        default_factory=list,
        description=(
            "Where the statement reads one ``DISTINCT`` derived table: its items, spelled as *group_by* -- the rows "
            "the value is over are one per distinct combination of them; empty where it reads tables."
        ),
    )


class KeyStop(BaseModel):
    """Where one reading of a run key's value ended without a column of a class holding rows (:attr:`RunKey.stops`).

    ``pandaID`` handed to ``Watcher.__init__`` is a parameter there, and no
    call of it is placed: ``KeyStop(kind="no_caller", name="pandaID",
    at=["Watcher.__init__"])``.  One stop said at several sites is one, with
    each site.
    """

    kind: str = Field(description=f"What ended it: one of {', '.join(KEY_STOPS)}.")
    name: str = Field(
        default="",
        description=(
            "What it is said of: the value read there (``pandaID``, "
            "``self.masterIndexName``), the class (``AdderGen``), or the "
            "table's column (``T_TASK.taskID``)."
        ),
    )
    what: str = Field(
        default="",
        description=(
            "What that is there: ``what destination_blocks.items() returns``, "
            "``a literal``; the classes or the class a column is not declared "
            "by; an error's name."
        ),
    )
    at: list[str] = Field(
        default_factory=list,
        description=(
            "``owner:line`` of each site, or the function, in the order met.  On a held way "
            "(:class:`HeldSource`) that came back through calls of the corpus, those calls first, as the way's "
            "*route* lists them, then the stop's own site.  An ``uncarried`` stop is a change's (*value_stops*), "
            "named by its *what*, the change's site: it has none."
        ),
    )
    aggregate: Optional[RowAggregate] = Field(
        default=None,
        description=(
            "On a ``row_item`` stop whose item is a column's ``MAX`` or ``MIN``: that column and the grouping.  The "
            "value is no row's, so no column is said; a reader comparing it with rows' values reads it here."
        ),
    )
    paths: list[str] = Field(
        default_factory=list,
        description=(
            "Where in the value read the stop sits, spelled as :attr:`KeySource.paths`, where the value is a display "
            "read by its parts: TaskBuffer 476's ``params_for_bulk_insert.append([[job, user, ...], {...}])`` (pin "
            "s) stops at ``[1]['fileIDPool']`` and ``[1]['unprocessedMap']``, so a read of ``[*][0][1]`` (the user) "
            "reaches neither (:func:`bamboo.codemap.panda.heldfrom.held_elements` with the read's steps).  Empty for "
            "a stop on the value whole."
        ),
    )

    def said(self) -> str:
        return KEY_STOPS[self.kind].format(name=self.name, what=self.what, at=", ".join(self.at))


class StringPart(BaseModel):
    """One part of a string made from parts (:class:`MadeString`): text the source writes, or a value it puts in."""

    text: str = Field(default="", description="The text, where the part is text; empty for a value.")
    expression: str = Field(default="", description="The value, as the source spells it, where the part is one.")
    columns: list[str] = Field(
        default_factory=list,
        description="For a value, ``Class.attribute`` for each column it is read to be, as :attr:`RunKey.columns`.",
    )
    stops: list[KeyStop] = Field(
        default_factory=list,
        description=(
            "For a value, where each reading of it stopped, as :attr:`RunKey.stops`.  A value that is itself made "
            "from parts stops so here: one level of parts is read."
        ),
    )


class MadeString(BaseModel):
    """A string the source makes from parts where a reading of a value ended (:attr:`RunKey.made`).

    ``f"<jediTaskID={taskSpec.jediTaskID} datasetID={inputChunk.masterDataset.datasetID}>"`` is the text
    ``<jediTaskID=``, the value ``taskSpec.jediTaskID`` (``JediTaskSpec.jediTaskID``), the text `` datasetID=``, ... --
    what a reader asks a log by when only some parts are known: from the text before a key's value to the next value.
    An f-string's ``{x!r}`` or ``{x:>5}`` is a value all the same; ``"a" + x + "b"`` and ``"a %s b" % (x,)`` are
    read the same way, a ``%`` only where its conversions can be counted against the values.
    """

    at: str = Field(description="``owner:line`` of the string, as the stop at it says the site.")
    parts: list[StringPart] = Field(default_factory=list, description="The parts, in the order the string has them.")


#: :attr:`PathPiece.kind`: a text the code spells; a configuration value (``pandaserver.config.panda_config.cache_dir``);
#: anything else, which a run fills.
PIECE_TEXT, PIECE_CONFIG, PIECE_HOLE = "text", "config", "hole"


class PathPiece(BaseModel):
    """One piece of a path a :class:`FileChannel` side spells, in order."""

    kind: str = Field(description="``text``, ``config`` or ``hole`` (:data:`PIECE_TEXT` ...).")
    text: str = Field(
        description=(
            "The text (``/recov.``, a pattern's ``*`` in it), the configuration value spelled through the module's "
            "imports, or the hole's expression as the source spells it (``str(uuid.uuid4())``)."
        )
    )


class FileChannel(BaseModel):
    """A file one function writes into a directory and another lists by a pattern holding its name: a channel between
    two processes the calls do not show (:mod:`bamboo.codemap.panda.filechannels`).  ``file_server_api`` 743 (pin s)
    writes ``f"{panda_config.cache_dir}/recov.{str(uuid.uuid4())}"`` in ``put_file_recovery_request``, an HTTP
    handler, and ``recover_lost_files_daemon`` 121 lists ``panda_config.cache_dir + "/" + prefixEVP + "*"`` and
    hands each file to ``RecoverLostFilesCore.main``: a reader of the daemon's run takes its start at the writer's.

    One per (writer, reader) pair: both paths start from one configuration value, the pattern's text after it spells
    a name's start, and it matches the written name with each hole any text.  Whether the two processes see one
    directory is the deployment's; a written name that is a hole there (an uploaded file's own) is not read as one.
    """

    writer: str = Field(description="``file:line`` of the call writing the file (``open`` under ``w``, a copy, a move).")
    writer_owner: str = Field(description="The writing function (``file::name``).")
    written: list[PathPiece] = Field(description="The written path, piece by piece, adjacent texts joined.")
    reader: str = Field(description="``file:line`` of the call listing files by the pattern (``glob.glob``).")
    reader_owner: str = Field(description="The listing function (``file::name``).")
    pattern: list[PathPiece] = Field(description="The pattern, piece by piece, adjacent texts joined.")
    directory: str = Field(description="The configuration value both paths start from.")
    prefix: str = Field(description="The pattern's text after it, to its first wildcard: ``/recov.``.")


#: How a way leaves the function a place of it is in (:attr:`WayExit.kind`): a ``return`` or a ``raise`` of the
#: function, or a ``continue`` / ``break`` of a loop holding the place and the read the value goes on to.
EXIT_RETURN = "return"
EXIT_RAISE = "raise"
EXIT_CONTINUE = "continue"
EXIT_BREAK = "break"
EXIT_KINDS = (EXIT_RETURN, EXIT_RAISE, EXIT_CONTINUE, EXIT_BREAK)


class WayExit(BaseModel):
    """An exit a run passing a place of a way can take while the name the place binds still holds its value, before
    the value is read on -- an entry of :attr:`GuardFrom.at_exits` (and a ParameterFrom's, a FieldFrom's, a SetFrom's).

    The value is read on at the record's own read in the place's function (a guard's test, a write's statement, a
    field's store), or, on a ParameterFrom's way, at the caller's call handing it in (the last of *route*); where the
    function holds neither, the way leaves by a ``return`` (a callee's value handed back).  An exit is a ``return`` or a ``raise`` of the
    function, or a ``continue`` / ``break`` of a loop holding the place and that read, a run can reach from the
    place without passing the read or another binding of the name -- and, where the place binds a literal, not
    ruled out by a test reading it (:func:`bamboo.codemap.pathcond.ruled_out_at`).  A ``raise`` a ``try`` of the
    function takes is none (the run goes on in the handler): getUserParameter's ``raise RuntimeError(...)`` at 3003
    under 3006's ``except Exception:``, which returns the values at 3010.
    ``_check_task_with_unprocessed_inputs`` (pin s) sets ``to_skip = True`` at 2275; a run from there leaves by the
    ``raise`` at 2289 under ``not self._commit()`` or by the ``return to_skip, ...`` at 2290, which hands the value
    back: a reader that sees the caller read the value on takes 2289's tests false on that way."""

    at: str = Field(description="``file:line`` of the exit statement.")
    kind: str = Field(description=f"One of {', '.join(EXIT_KINDS)}.")
    hands: bool = Field(
        default=False,
        description=(
            "A ``return`` of a function the way leaves by a return (no read of it there) whose value holds the "
            "place's: the name returned whole, or an element of a returned tuple (*position*)."
        ),
    )
    position: Optional[int] = Field(
        default=None, description="Where *hands*, the element of the returned tuple holding it; None for the whole."
    )
    tests: list[str] = Field(
        default_factory=list,
        description=(
            "The tests the exit runs under (:func:`bamboo.codemap.pathcond.arm_condition`) that the place's do not "
            "say: what a run from the place takes true to leave there."
        ),
    )
    open_handlers: list[str] = Field(
        default_factory=list,
        description=(
            "A ``raise``'s handlers of the function that may take it -- ``file:line`` of each -- where the map cannot "
            "tell whether one does (a class not resolved): the run may leave there or go on in one of them.  Empty: "
            "what it raises leaves the function."
        ),
    )


class GuardFrom(BaseModel):
    """What a name one test of a function reads holds, way by way, read back across calls -- for a reader deciding
    the test with a run's values: the querier's H3 reading an arm's guards in the rows' values.

    One per test on the way to a junction's arm (:func:`pathcond.tests_on`) and name it reads that is a parameter
    or a local of the function, or an object rooted at ``self`` it reads a field or method of (``self`` for
    ``self.splitRule is None``, ``self.taskSpec`` for ``not self.taskSpec.splitRule``: what a :class:`WriteFrom`
    of an arm there writes); *arms* are the branches it is on the way to.  ``'reqID' in taskParamMap`` at
    ``TaskRefinerBase.extractCommon`` 156 reads ``taskParamMap``, a parameter: its one source is kind ``parameter``,
    and its :class:`ParameterFrom` says what the callers hand it.  Read by :mod:`bamboo.codemap.panda.heldfrom`:

    - a local, each binding of it that can reach the read (:func:`pathcond.held_at`) a way of its own;
    - a call's value, each return of each function the call is placed at, the callee's parameters read back at
      the call (*route*); a call outside the corpus handed one positional argument, gone through (*through*);
    - an item or attribute, its root's ways with the step (*steps*);
    - ends where the function's own statement's rows hold it (``rows``, with the column), at a literal, a field of
      ``self``, an object a corpus class builds, a module's name, a call not read, or a value not followed;
      where a way could not be read, a stop.

    So ``taskParamMap`` reaches three ways through ``runImpl`` 211: ``JEDI_TaskParams.taskParams`` read at
    ``getTaskParamsWithID_JEDI`` 1407, ``''`` where no row came, ``None`` where it raised, each through
    ``json.loads``.  Which way a run took, and whether the decoder kept the value, are the reader's.

    A selection by a key computed at run time a way goes through (:class:`HeldKeyed`) is a test of its key: each name
    the key reads has a GuardFrom at the selection, *test* the selection as written
    (``JediTaskSpec.commandStatusMap()[commandStr]``), *test_line* its line, which is among its *calls*.

    A class's attribute a test reads off the class's name is a name too, where the class holds it as a constant
    (:func:`bamboo.codemap.panda.heldfrom._class_constant`): its body binds it once, to a literal, and nothing in
    the corpus binds or changes an attribute of that name on any object.  ``getTasksToBeProcessed_JEDI`` 3301 (pin
    s) reads ``JediTaskSpec.enum_useJumbo["pending"]``: its GuardFrom, *name* ``JediTaskSpec.enum_useJumbo`` and
    *items* ``[["['pending']"]]``, has the literal's ways -- the dict as written (``container``), at
    ``JediTaskSpec.py`` 247 with the class as *site_owner*, and each value at its key, ``'P'`` at ``['pending']``.
    A method, a value no literal (a tuple of the class's other names), one bound twice, one any object's attribute
    of the name is stored, deleted or changed through, and a list, dict or set that holds one or that a read of the
    name anywhere hands on as a value (not a subscript's value, a comparison's operand, a loop's iterable or a
    receiver) has none.
    """

    owner: str = Field(description="The function's owner, as the junction's (``file::name``).")
    test_line: int = Field(description="The line of the test.")
    test: str = Field(description="The test, as written (``'reqID' in taskParamMap``).")
    name: str = Field(
        description=(
            "The name the test reads, the path of the object on ``self`` it reads off (``self.taskSpec``), or a "
            "class constant as spelled (``JediTaskSpec.enum_useJumbo``)."
        )
    )
    arms: list[int] = Field(
        default_factory=list, description="The lines of the junction branches the test is on the way to."
    )
    calls: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the calls the test is on the way to that enter a function holding arms: the sites of an "
            ":class:`EnteredFrom` whose caller is this one's *owner*; and of the places it is on the way to where a "
            "way's object may be changed (a :class:`HeldChange`'s first *via*, else its *at*, on a GuardFrom's, a "
            "ParameterFrom's or a FieldFrom's way, or a FieldFrom's change): ``if is_fatal:`` guards "
            "``self.result.set_fatal()``; and of the places such a way ends at (:attr:`HeldSource.at`), the source's "
            "own statement: ``if (timeNow - modTime) > datetime.timedelta(hours=24):`` guards "
            "``ignoreTmpError = False``; and of the places such a way goes through on to its end: each call outside "
            "the corpus or operator (:attr:`HeldThrough.at`), each binding that was one of several reaching its read "
            "(:attr:`HeldSource.chosen`) -- ``if 'log' not in taskParamMap:`` guards ``itemList = "
            "taskParamMap['jobParameters']`` and the ``+`` under its ``else`` -- and each one a value a change on "
            "the way stores came from (``maxWallTime = 0`` under ``if maxWallTime < 60 * 60:``, stored by way of "
            "``median``), and each call of the corpus "
            "(:attr:`HeldSource.route`), and each selection by a computed key (:attr:`HeldSource.keyed`); a "
            "selection's own GuardFrom has the selection's line.  Not lines of calls only, then: the lines of the "
            "places it guards."
        ),
    )
    sources: list[HeldSource] = Field(default_factory=list, description="Each way's end (:attr:`KeySource.kind`).")
    stops: list[KeyStop] = Field(default_factory=list, description="Each way not read to its end.")
    chains: list[list[str]] = Field(
        default_factory=list,
        description=(
            "The attribute steps the test reads *name* by, each chain once and the longest only, in the order the "
            "test spells them: ``share.prodsourcelabel is not None and ... re.match(share.prodsourcelabel, "
            "task.prodSourceLabel)`` at ``compare_share_task`` 731 reads ``share`` by ``[\".prodsourcelabel\"]`` -- "
            "a reader takes them on from each way's end (a :class:`FieldFrom` of the class it ends at), and decides "
            "the test by its text with those values (:mod:`bamboo.codemap.evaluate`).  A chain ends at the "
            "receiver of a method called on it and before a subscript: ``task.site.split(\",\")`` reads "
            "``[\".site\"]`` and ``task.Files[0].status`` ``[\".Files\"]``, so a method called on the name, "
            "or a name subscripted first, reads none; empty where the test reads the name whole only."
        ),
    )
    items: list[list[str]] = Field(
        default_factory=list,
        description=(
            "The subscript steps the test reads *name* by, as the source spells each key, each chain once and the "
            "longest only, in the order the test spells them: getTasksToBeProcessed_JEDI's 3301 (pin s) reads "
            "``task_with_jumbo_map`` by ``[\"[jediTaskID]\"]``.  Where a way ends at a container made empty and "
            "filled by puts (:attr:`HeldSource.made_empty`), :func:`bamboo.codemap.panda.heldfrom.held_elements` "
            "with the step gives the ways of the values the puts put: 1959's ``use_jumbo``, a row of the select at "
            "1877 by its ``[10]``.  A key put more than once is each put's value -- a task with several datasets is "
            "put once per row, and the last row's value stands, which the ways do not order; each row's print says "
            "its own (:attr:`HeldChange.prints`).  Empty where the test reads the name by no subscript."
        ),
    )
    at_conditions: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "Each place a constant of *sources* is set (:attr:`HeldSource.at`), each place a put is made on a "
            "container made empty that a way ends at (:attr:`HeldSource.changes`' *at*), and each place a way's value "
            "was chosen (:attr:`HeldSource.chosen`: a binding one of several, a return) -> the tests the statement "
            "there runs under, as a junction's path condition spells them "
            "(:func:`bamboo.codemap.pathcond.arm_condition`, ``not (...)`` for an ``else``): which way of each test sets "
            "the flag -- archiveJob's flag set at 1759 under ``isEventServiceJob(job)`` -- or adds to the container -- "
            "doForPreStaging's ``user_motion_to_keep_throttled.setdefault(userName, set()).add(transferType)`` under "
            "``userTotal > maxSize``.  A place whose statement is not read (a parameter's default) is not listed."
        ),
    )
    at_exits: dict[str, list[WayExit]] = Field(
        default_factory=dict,
        description=(
            "Each place of *at_conditions* in a function -> the exits a run from it can take while its value is held, "
            "before the value is read on (:class:`WayExit`), by line; a place with none, and a return, not listed."
        ),
    )
    at_prints: dict[str, list["TurnPrints"]] = Field(
        default_factory=dict,
        description=(
            "Each place of *at_conditions* -> the prints that tell whether it ran, per turn: the innermost loop around "
            "it, and the loop whose body binds the name anew (else the call) -- ContentsFeeder's ``taskBroken = True`` "
            "at 657 in a dataset's turn of 251 (before: 'start loop for ...' 252; exits: the break at 658; skips: 'end "
            "loop' 707) and in the task's turn of 146, which sets it False at 148.  A reader of a turn's prints: the "
            "place did not run in a turn where a print of *before* is absent or a print of *skips* is there, and ran "
            "where a print of *leads* is there."
        ),
    )
    kept_printed: list["KeptPrinted"] = Field(
        default_factory=list,
        description=(
            "Each print of the function holding, under a literal key of a container, the value *name* holds at the "
            "test (:class:`KeptPrinted`): a reader reads the value off the print's item where no print holds the "
            "name itself."
        ),
    )


class KeptPrinted(BaseModel):
    """A print of a :class:`GuardFrom`'s function holding, under a literal key of a container, the value the guard's
    name holds at its test (:attr:`GuardFrom.kept_printed`).  The store ``C[K] = name`` is, of the name's bindings and
    it, the last on every way to the test; the print's f-string hole reads ``C``, and the print is on every way from
    the store to the function's end (a ``return`` or its last statement) with no binding of ``C`` and no change of
    ``C`` at ``K`` (or at a key not read) on a way between (:func:`bamboo.codemap.panda.changes.object_changes`) --
    the store run again in a later turn of a loop is one.  ``getScoutJobData_JEDI`` (pin s) stores ``maxWallTime``
    into ``extraInfo["maxCpuConsumptionTime"]`` at 943, tests ``maxWallTime < 60 * 60`` at 948, and prints
    ``extra={str(extraInfo)}`` at 1140 before its ``return``: a reader reads the value at 948 off that print's
    ``extraInfo['maxCpuConsumptionTime']``."""

    store: str = Field(description="``file:line`` of the store ``C[K] = name``.")
    container: str = Field(description="``C``, as the source spells it: ``extraInfo``.")
    key: str = Field(
        description="``K``, as a step reads it (:attr:`HeldSource.steps`): ``['maxCpuConsumptionTime']``."
    )
    statement: str = Field(description="``file:line`` of the print statement (:attr:`PrintStatement.line`).")
    hole: int = Field(
        description="Which hole of the print's message reads ``C``, counted from 0 as :attr:`HeldPrinted.hole`."
    )
    expression: str = Field(description="The hole's expression as the print's source spells it: ``str(extraInfo)``.")
    steps: list[str] = Field(
        default_factory=list,
        description=(
            "The part of ``C`` the hole holds, each step as applied: empty for the whole, ``*key*`` first where it "
            "holds the item (``extraInfo['maxCpuConsumptionTime']``)."
        ),
    )
    through: list[HeldThrough] = Field(
        default_factory=list,
        description=(
            "Each call outside the corpus the hole hands that part to, in the order run, as "
            ":attr:`HeldPrinted.through`: ``str`` for ``str(extraInfo)``."
        ),
    )


class TurnPrints(BaseModel):
    """The prints of one turn that tell whether a place ran in it: :attr:`GuardFrom.at_prints`."""

    turn: int = Field(
        ..., description="The line of the loop whose one turn this reads; 0 for the call, where no loop is read."
    )
    before: list[int] = Field(
        default_factory=list,
        description="The print lines every way from the turn's start to the place passes, in the turn.",
    )
    after: list[int] = Field(
        default_factory=list,
        description=(
            "The print lines in the turn every way on from the place passes before the turn ends; a return or a raise "
            "ends it, and a statement raises only into the handlers the place is in "
            "(:func:`bamboo.codemap.panda.flow.passes_after`'s reading)."
        ),
    )
    leads: list[int] = Field(
        default_factory=list,
        description=(
            "The print lines in the turn that its start reaches and from which every way on passes the place before "
            "the turn ends, read for a run that entered no handler but those a run at the print entered "
            "(:func:`bamboo.codemap.panda.flow.passes_after`): a print of these in a turn says the place ran in it.  "
            "JobGenerator runImpl's 'brokerage failed for ...' (700) leads to ``goForward = False`` (705), which the "
            "jumbo branch (696) reaches without it, so 700 is in no *before*."
        ),
    )
    exits: list[int] = Field(
        default_factory=list,
        description="The ``break`` / ``continue`` / ``return`` / ``raise`` lines ending the turn early that a way on from the place reaches.",
    )
    skips: list[int] = Field(
        default_factory=list,
        description=(
            "The print lines in the turn that its start reaches and that cannot print in a turn the place ran in: no way "
            "on from the place reaches them in the turn, and no way from them reaches the place in it."
        ),
    )


class ParameterFrom(BaseModel):
    """What each call placed at a function hands one of its parameters, read in the caller as :class:`GuardFrom`
    reads a name -- once per function and parameter, so a way of a GuardFrom or another ParameterFrom ending at the
    parameter (kind ``parameter``, *site_owner* and *site_line* the function's) points here, as does a test a read
    site's term is added under reading it (:attr:`GuardRead.at_site`).

    Each source's *route* ends with the caller's call (``setSplitRule`` is handed ``None`` at
    ``AtlasAnalTaskRefiner.py:249`` and the task's parameters at ``TaskRefinerBase.py:302``); a caller's parameter
    is its own ParameterFrom, read on by the reader -- a chain of them, which the map does not cut.  A parameter no
    call is placed at, a call that may not be placed, one a ``*`` or ``**`` fills: stops.
    """

    owner: str = Field(description="The function's owner (``file::name``).")
    line: int = Field(description="The line of its ``def``.")
    parameter: str
    sources: list[HeldSource] = Field(default_factory=list)
    stops: list[KeyStop] = Field(default_factory=list)
    declared: Optional[HandedParameter] = Field(
        default=None,
        description=(
            "What the function's own signature says of the parameter -- the annotation as written, and whether it "
            "admits ``None`` -- read as :attr:`Branch.handed` reads a written parameter's "
            "(:func:`bamboo.codemap.values.declared`): ``ContentsFeederThread.__init__``'s ``pid: str`` excludes it, "
            "so a way through it holds no ``None`` as far as the annotation goes.  ``None`` for a ``*`` or ``**`` "
            "parameter."
        ),
    )
    printed: list[HeldPrinted] = Field(
        default_factory=list,
        description=(
            "Each print of a caller holding the value its call hands the parameter (:class:`HeldPrinted`, *at* the "
            "call): a run's record of the print says what that call handed.  ``JobGeneratorThread.runImpl`` prints "
            "``cloud={cloudName}`` at 627, after its one binding of ``cloudName`` at 614 on every way to the call of "
            "``doGenerate`` at 771."
        ),
    )
    at_conditions: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "As :attr:`GuardFrom.at_conditions`, of *sources*: each place a constant of them is set, each place a "
            "put is made on a container made empty one ends at, and each place a way's value was chosen -> the tests "
            "the statement there runs under.  ``updateTask_JEDI``'s ``setOldModTime``: ``JobGenerator.py:944`` "
            "(``setOldModTime = True``) -> the tests at 940 and 943 it runs under -- a guard reading the parameter "
            "learns which way of the caller handed it."
        ),
    )
    at_exits: dict[str, list[WayExit]] = Field(
        default_factory=dict,
        description="As :attr:`GuardFrom.at_exits`, of *at_conditions*: the value is read on at the handing call.",
    )


#: What a :class:`WriteFrom` reads of its arm: the object the arm writes a field of, or the value a passthrough arm
#: hands on -- or a runtime arm whose value calls the corpus, read through the callee's returns.
WRITE_OBJECT = "object"
WRITE_VALUE = "value"
#: A value a runtime arm's expression reads, with the calls and operators it goes through to the value written.
WRITE_INPUT = "input"
WRITE_ROLES = (WRITE_OBJECT, WRITE_VALUE, WRITE_INPUT)


#: How a :class:`FieldBinding` binds the field: ``self.f = v`` (with a tuple target at any depth), ``self.f: T = v``,
#: ``self.f += v``, ``setattr(self, "f", v)`` in any spelling (``object.__setattr__(self, "f", v)``,
#: :func:`bamboo.codemap.callfacts.named_write`) -- or by a computed name: ``setattr(self, key, value)`` in a ``for
#: key, value in P.items()`` where a caller hands ``f`` among P's keywords, a spec's write the names of which hold
#: ``f`` (:mod:`bamboo.codemap.panda.specwrites`: ``__init__``'s first value, a copy of another object's ``f``) --
#: ``f = v`` in the class's body, and ``row``: a column ``f`` the spec's row read sets from the row it is handed
#: (:data:`bamboo.codemap.callfacts.ROW_READ`, ``pack(self, values)``), the row's item of the field's name -- the
#: way the row parameter's, with the step ``.f``.
FIELD_ASSIGN = "assign"
FIELD_ANNOTATED = "annotated"
FIELD_AUGMENTED = "augmented"
FIELD_SETATTR = "setattr"
FIELD_CLASS = "class"
FIELD_ROW = "row"
FIELD_BINDS = (
    FIELD_ASSIGN,
    FIELD_ANNOTATED,
    FIELD_AUGMENTED,
    FIELD_SETATTR,
    FIELD_CLASS,
    FIELD_ROW,
)


class FieldBinding(BaseModel):
    """One statement of a :class:`FieldFrom`'s classes binding the field, with its value read as a
    :class:`GuardFrom` reads a name there.

    ``setattr(self, key, value)`` in ``AdderPluginBase.__init__``'s ``for key, value in params.items()``, ``params``
    its parameter, binds a field each call hands under the field's name: the value is read at those calls -- the
    keywords ``AdderGen.execute_plugin`` 256 hands ``AdderAtlasPlugin``'s ``**params``, which its ``__init__`` hands
    on -- each way with the calls on its *route*.  A field no caller names is not bound there."""

    at: str = Field(description="``file:line`` of the statement.")
    owner: str = Field(description="The method it is in (``file::name``), or the class for its body.")
    how: str = Field(description=f"How: one of {', '.join(FIELD_BINDS)}; ``augmented``'s ways are the operand's.")
    sources: list[HeldSource] = Field(default_factory=list)
    stops: list[KeyStop] = Field(default_factory=list)
    row_keys: list["RowKeyTie"] = Field(
        default_factory=list,
        description=(
            "For an object filled from the rows of one statement on every way, the value the binding's method handed "
            "to pick those rows, as :attr:`WriteFrom.row_keys` says it of an arm's object: ``AdderGen.run``'s "
            "``self.job = self.taskBuffer.peekJobs([self.job_id], ...)[0]`` at 111, ``JobSpec.PandaID`` and "
            "``self.job_id``."
        ),
    )


class FieldFrom(BaseModel):
    """What a field of an object of a class may hold, read in the class: the next link of a way that ends at
    ``self.<field>`` or at an object a corpus class builds -- or a handler catches -- with the field as its first step
    (``site_owner`` and the field), as a way ending at a parameter reads on in its :class:`ParameterFrom`.

    ``self.add_result.is_succeeded()`` at ``AdderGen.process_job_report`` 440 reads ``self.add_result``, bound in
    the class at ``execute_plugin`` 265 to ``self.adder_plugin.result``: a way ending at ``self.adder_plugin``, built
    at 256 by ``AdderAtlasPlugin``, whose ``result`` is bound at ``AdderPluginBase.__init__`` 45 to an
    ``AdderResult``; ``AdderAtlasPlugin.register_files`` 789 calls ``self.result.set_fatal(...)``, which stores
    ``status_code`` -- a change of the ``result``'s FieldFrom.

    The classes are the class's corpus bases in its order and its corpus subclasses (``self`` may be any of them):
    each binding says its method.  Not said: which binding or change a run took, nor whether before or after the
    read -- they are read in every method, in no order; a store of the field from outside the classes' methods
    (``x.f = v`` on another holder) is not read, only named (a stop ``outside``, by the attribute's name: an upper
    bound).  :class:`SetFrom` and the changes after a read (:attr:`HeldSource.after`) read on through
    ParameterFroms, not these.
    """

    owner: str = Field(description="The class, ``file::Class``.")
    field: str
    bindings: list[FieldBinding] = Field(default_factory=list)
    changes: list[HeldChange] = Field(
        default_factory=list,
        description=(
            "Each place the object the field holds may be changed in place in a method of the classes -- through "
            "``self.<field>`` or a name bound to it there -- as :class:`HeldSource` *changes* says them (*via* from "
            "that method); in no order."
        ),
    )
    stops: list[KeyStop] = Field(
        default_factory=list,
        description=(
            "``computed``: a method may set it by a name it computes (``setattr(self, name, v)`` -- but over a "
            "parameter's keywords every caller names, :class:`FieldBinding` -- or ``self.__dict__`` changed in "
            "place -- an item stored, a dict method, handed on; a read sets nothing); "
            "``method``: the classes define it as a method or property; ``outside``: the places a field of its name "
            "is stored on another object than a method's ``self``."
        ),
    )
    at_conditions: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            "As :attr:`GuardFrom.at_conditions`, of the sources of *bindings*: each place a constant of them is set, "
            "each place a put is made on a container made empty one ends at, and each place a way's value was chosen "
            "-> the tests the statement there runs under.  ``EntityModule.leave_shares``, bound at entity_module 262 to ``tree.get_leaves()``: "
            "``GlobalShares.py:31`` (``leaves.append(self)``) -> ``not self.children`` -- a share is a leaf of the "
            "list only where it has no children.  Not of *changes*: a put on the field itself is no source's."
        ),
    )
    at_exits: dict[str, list[WayExit]] = Field(
        default_factory=dict,
        description="As :attr:`GuardFrom.at_exits`, of *at_conditions*: the value is read on at the binding's store.",
    )


class WriteFrom(BaseModel):
    """What the object a junction's arm writes holds, the value a passthrough arm hands on, or a value a runtime arm's
    expression reads, way by way -- read as :class:`GuardFrom` reads a name, for a reader binding a guard's name to
    the row the arm writes by these records rather than by how the name is spelled, or walking what a written value
    was made of.

    ``jobSpec.jediTaskID = taskSpec.jediTaskID`` at ``JobGenerator.doGenerate`` writes ``jobSpec`` (role ``object``),
    a local whose one way ends at the ``JobSpec`` built at 1197, and hands on ``taskSpec.jediTaskID`` (role
    ``value``), whose way ends at doGenerate's parameter ``taskSpec`` with the step ``.jediTaskID``: the parameter the
    guard ``taskSpec.usePrePro()`` reads, so a reader holding both knows the guard reads the task whose ID the job is
    given.  ``setattr(o, "f", v)`` writes ``o``; a call of a method of the subject's class at the arm's line
    (``taskSpec.setOnHold()``) writes its receiver.  An SQL arm writes its statement's rows, and has none.  A way
    says where it ends and, of what may change the object on it (*changes*), only a spec's row read (kind ``row``):
    which object, and which statement's rows fill it, not what else it holds.  ``finalizePendingJobs`` writes the
    ``JobSpec()`` built at 4508, filled at 4509 by ``job.pack(res[0])`` from the rows its select read.

    A runtime arm's value is made at run time of what its expression reads: each such input -- a name or a chain of
    attributes and items on one, not a call's callee nor the receiver of a call the corpus places -- has a record of
    role ``input``, its ways through each call and operator between it and the value (*through*, ``computed`` for a
    call).  ``insertNewJob`` writes ``job.prodUserName = CoreUtils.clean_user_id(job.prodUserID)`` at 3082: one
    input, ``job.prodUserID``, whose way ends at the parameter ``job`` with the step ``.prodUserID`` through
    ``CoreUtils.clean_user_id``.  A value's or an input's way keeps too each store of the attribute it is read off
    (kind ``store``, its first step), with what it stored: there ``job.prodUserID = user`` at 3079, the parameter
    ``user``.  Whether that store ran before is the reader's, by the tests on the way to it.
    """

    owner: str = Field(description="The function's owner, as the junction's (``file::name``).")
    line: int = Field(description="The branch's line.")
    subject: str = Field(description="The junction's subject.")
    role: str = Field(description=f"What is read: one of {', '.join(WRITE_ROLES)}.")
    expression: str = Field(description="The expression read, as written (``jobSpec``, ``self.taskSpec``).")
    sources: list[HeldSource] = Field(default_factory=list, description="Each way's end (:attr:`KeySource.kind`).")
    stops: list[KeyStop] = Field(default_factory=list, description="Each way not read to its end.")
    row_keys: list["RowKeyTie"] = Field(
        default_factory=list,
        description=(
            "For an object filled from the rows of one statement on every way, the value the arm's function handed "
            "to pick those rows, by the column the statement picks them by: ``Watcher.run``'s ``job`` is the row "
            "``peekJob`` selects by ``PandaID=:PandaID``, and ``run`` handed ``self.pandaID`` at 51 (:class:`RowKeyTie`)."
        ),
    )


class RowKeyTie(BaseModel):
    """The value a function hands a call to pick the rows the object an arm writes is filled from: the key of the
    row the arm writes, as the arm's function holds it where the call runs (:attr:`WriteFrom.row_keys`).

    ``Watcher.run`` binds ``job = self.taskBuffer.peekJobs([self.pandaID], ...)[0]`` at 51.  Every way of ``job``
    but ``None`` ends at the ``JobSpec`` ``peekJob`` builds at 518 and fills by ``job.pack(res[0])`` from the rows of
    its select at 511, whose term ``PandaID=:PandaID`` is filled by its parameter ``pandaID`` alone; ``peekJobs``
    hands ``peekJob`` an element of its ``jobIDs`` at 982 (:class:`ParameterFrom`); ``run`` hands ``jobIDs`` the
    list ``[self.pandaID]`` at 51.  So the job's ``PandaID`` is what ``self.pandaID`` held at 51: a print reading
    ``self.pandaID`` names the row the arm writes where nothing binds either between.

    Said where every way is an object filled by one row change (:data:`CHANGE_ROW`) from one statement's rows read
    in the function building it, nothing after the fill changing the column's attribute or the object unread (a
    store of it, a call or a hand-on that may), the term an equality filled by one parameter on every text of the
    statement, each call of the way's route handing that parameter on as a parameter or an element of one
    (:attr:`HeldSource.steps` ``[*]``) by one source, and the last call -- in the arm's function -- handing it as an
    expression or the one element of a list or tuple display.  The fill is read as the map reads ``x.f`` after
    ``x.pack(row)`` everywhere: the row's column of the attribute's name.
    """

    column: str = Field(description="The column the statement picks its rows by, as the class's attribute: ``JobSpec.PandaID``.")
    expression: str = Field(description="What the arm's function handed for it, as written: ``self.pandaID``.")
    element: bool = Field(
        default=False,
        description=(
            "The column holds one element of *expression*, not *expression*: the last call hands a list whose "
            "elements the route hands on one by one (``FinisherThr.run`` hands ``peekJobs`` its ``ids`` at 658, "
            "``peekJobs`` each to ``peekJob``).  A print of *expression* then names a set the row is one of, not the "
            "row."
        ),
    )
    at: str = Field(description="``file:line`` of the call in the arm's function, where *expression* holds the value.")
    sites: list[str] = Field(default_factory=list, description="The read sites whose rows fill the object, by name.")
    sources: list[KeySource] = Field(
        default_factory=list,
        description=(
            "On a :attr:`HeldSource.row_keys` tie: where *expression*'s value comes from, its ways read at *at* and on "
            "through the records as :attr:`KeyFrom.sources` are for a tie (a field bound once to its binding, a "
            "parameter of it to its callers, an element of a container made empty to what its changes put): "
            "``ActivatorThr.run``'s ``ids`` ends at the rows of ``lockJobsForActivator``'s select.  Empty where a "
            "way ends where no reader takes it, and on a :class:`WriteFrom`'s ties, whose :class:`KeyFrom` says it."
        ),
    )
    through: list[str] = Field(
        default_factory=list,
        description="The fields those ways went through (``datasetManager.py::main.ActivatorThr.ids``), as :attr:`KeyFrom.tied_through`.",
    )


class GivenField(BaseModel):
    """One field of :class:`FieldsGiven`: the field an arm gives the object, at its line, from the other object's."""

    field: str = Field(description="The field given, as the junction's subject (``JediFileSpec.type``).")
    line: int = Field(description="The arm's line.")
    source_field: str = Field(description="The other object's field it is given, as the passthrough names it.")


class FieldsGiven(BaseModel):
    """The fields one function gives one object from one other object, under the same tests -- its passthrough arms
    whose objects' ways (:class:`WriteFrom`, role ``object``) end alike and whose values' ways end alike but for the
    field read.  ``insertFilesForDataset_JEDI`` gives the file it makes ``jediTaskID``, ``datasetID`` and ``type``
    from the dataset it is handed, so the file's row's ``type`` is the type of the dataset row its ``jediTaskID`` and
    ``datasetID`` name; ``getPreproLog_JEDI`` gives its file ``type = "log"`` in a dataset of type ``pp_log``, no
    passthrough, and has none.  Which given fields are a row's key is the reader's (the schema's).  A way not read
    to its end, or a value read through more than its field, gives none."""

    owner: str = Field(description="The function's owner, as the junctions' (``file::name``).")
    target: list[HeldSource] = Field(default_factory=list, description="Where the ways of the object given end.")
    source: HeldSource = Field(description="Where the way of the object the fields are read off ends.")
    path_condition: list[str] = Field(
        default_factory=list, description="The arms' path condition, the same for each (:attr:`Branch.path_condition`)."
    )
    given: list[GivenField] = Field(default_factory=list, description="The fields given, two or more, by line.")


#: How a write gives a column its value (:attr:`SetFrom.value`): as the statement's text says it -- the kinds
#: ``sqltext.ColumnValue`` reads -- or an object's field, where the statement writes the object's map.
SET_BIND = "bind"
SET_LITERAL = "literal"
SET_COLUMN = "column"
SET_EXPRESSION = "expression"
SET_OBJECT = "object"
SET_VALUES = (SET_BIND, SET_LITERAL, SET_COLUMN, SET_EXPRESSION, SET_OBJECT)


class SetFrom(BaseModel):
    """What one write gives a column a guard's way ends at, or a read site's statement returns, way by way, read back
    as :class:`GuardFrom` reads a name -- for a reader asking whether the rows it fetches after a run hold what the
    guard read, or what a column it reads off a record was given (``setScoutJobData_JEDI`` 1222's
    ``jedi_tasks.mergewalltime``, from ``getScoutJobData_JEDI``'s map at ``'walltime'``).

    ``TaskRefinerBase.extractCommon``'s guards read the task's parameters, a way ending at
    ``jedi_taskparams.taskparams``; ``registerTaskInOneShot_JEDI`` 5979 sets that column to ``:taskParams``, a way
    back to the refiner's ``updatedTaskParams``, stored from the map the guards read.  A SetFrom whose way ends at
    the statement and column a guard's way ends at, and whose statement's :class:`KeyFrom` term is filled from that
    statement's key column, writes back what the guard read; whether the write ran, and in the same pass, is the
    run's.

    One per write of such a column and value as written:

    - a column a statement's text sets or inserts (``SET taskParams=:taskParams``, a ``SET`` item a loop makes for
      each key of a mapping): *value* the text's kind; a bind, and each bind an expression holds
      (``maxAttempt+:increasedNr``), read as ways; a literal, a column, an expression of none (``attemptNr+1``,
      ``CURRENT_DATE``), said as written;
    - an object's field, where the statement writes the object's map (``SET {job.bindUpdateChangesExpression()}``
      with ``job.valuesMap(onlyChanged=True)``, ``INSERT INTO jobsArchived4 ({JobSpec.columnNames()})``): *value*
      ``object``, the field as the function assigns it before the map is made, else as the object holds it at the
      write, read as a way.  Which fields an update writes -- the ones changed on the object -- is the run's.
    """

    owner: str = Field(description="The function running the write (``file::name``).")
    statement: int = Field(description="The line the write runs on.")
    table: str = Field(description="The table written, as the statement names it.")
    column: str = Field(description="``table.column`` lowered, as :attr:`KeySource.column` names a read's.")
    value: str = Field(description=f"How the write gives it: one of {', '.join(SET_VALUES)}.")
    text: str = Field(
        description=(
            "As ``sqltext.ColumnValue`` reads it: the bind ``:taskParams``, the expression ``attemptNr+1``, the "
            "column ``status``, a literal's value ``ready``; an object's field, ``job.computingSite``."
        )
    )
    new_row: Optional[bool] = Field(
        default=None, description="True an insert's, False an update's; None where the statement may do either."
    )
    only_changed: bool = Field(
        default=False,
        description=(
            "For *value* ``object``: whether every map the write is handed holds only the attributes changed on the "
            "object (``valuesMap(onlyChanged=True)`` beside ``SET {file.bindUpdateChangesExpression()}``), so the "
            "column is written only where its attribute changed since the object was read or inserted -- a spec's "
            "``__setattr__`` records a change of value, ``pack`` none, ``insertNewJob`` clears the record after its "
            "``INSERT``.  ``activateJob``'s ``UPDATE`` of ``filesTable4`` writes ``type`` only for a file whose "
            "``type`` was assigned a new value after its row was read.  Which ones changed is the run's."
        ),
    )
    sources: list[HeldSource] = Field(default_factory=list, description="Each way's end, as a GuardFrom's.")
    stops: list[KeyStop] = Field(default_factory=list, description="Each way not read to its end.")
    under: list[str] = Field(
        default_factory=list,
        description=(
            "The tests the write's statement runs under (:func:`bamboo.codemap.pathcond.arm_condition`): "
            "``reassignShare`` (pin s) runs its ``UPDATE`` at 500 only past ``if not self.is_valid_share(gshare): "
            "... return``, so ``not (not self.is_valid_share(gshare))``.  Which way of each a run took is the run's."
        ),
    )
    at_conditions: dict[str, list[str]] = Field(
        default_factory=dict, description="As :attr:`GuardFrom.at_conditions`, of *sources*."
    )
    at_exits: dict[str, list[WayExit]] = Field(
        default_factory=dict,
        description="As :attr:`GuardFrom.at_exits`, of *at_conditions*: the value is read on at the write's statement.",
    )
    #: ``(file, function, read)``: *read* gives the binds whose values are the ways, asked only of a guarded column.
    _reads: list = PrivateAttr(default_factory=list)
    #: The statement's run (an ``execute`` call), for the table its text names (:attr:`ColumnWrite.excludes`).
    _call: Any = PrivateAttr(default=None)


#: :attr:`SpecSet.how`: an attribute stored on the object (``obj.status = ...``, ``setattr(obj, "status", ...)``), or a
#: method of it called that stores the attribute on its ``self`` (``obj.update_parameters(...)``).
SPEC_SET_STORE = "store"
SPEC_SET_CALL = "call"


class SpecSet(BaseModel):
    """An attribute set on the object a whole-spec write writes, before the write: the value it holds there."""

    attribute: str = Field(description="The attribute, as the code spells it: ``status``.")
    at: str = Field(description="``<file>:<line>`` of the store or the call.")
    value: str = Field(
        description="As written: the store's value, or the call (``dc_req_spec.update_parameters(...)``)."
    )
    how: str = Field(description=f"{SPEC_SET_STORE!r} or {SPEC_SET_CALL!r}.")


class SpecWay(BaseModel):
    """One way into a whole-spec write's function, caller by caller while the object is the parameter the caller was
    handed: the attributes each sets on it before its call, and where the walk ends."""

    chain: list[str] = Field(
        default_factory=list,
        description="``<file>:<line>`` of each call walked, the call into the write's function first.",
    )
    names: list[str] = Field(
        default_factory=list, description="The object's name in each caller read, as *chain*'s calls hand it."
    )
    sets: list[SpecSet] = Field(default_factory=list, description="What each caller sets on it before its call.")
    open: list[str] = Field(
        default_factory=list,
        description="``<file>:<line> <statement>`` of each call handed the object before: it may set more, not read.",
    )
    origin: str = Field(
        default="",
        description=(
            "Where the walk ends: the binding of the object reaching the call (``<file>:<line> dc_req_spec = "
            "locked_spec``), an expression handed (not a name), or a parameter no call placed hands on."
        ),
    )
    missed: list[str] = Field(
        default_factory=list,
        description=(
            "Where the walk ends at a parameter, why calls into its function may be missing (:meth:`Calls.missed`): "
            "TaskBuffer's ``update_data_carousel_request_JEDI`` (pin s), ``8 call(s) by its name not placed -- the "
            "receiver's class is not declared (self.taskBufferIF 8)``."
        ),
    )


class WholeWrite(BaseModel):
    """A statement writing the attributes changed on an object (:attr:`SetFrom.only_changed`), and where those are set
    before it: in its function and on each way in (:mod:`bamboo.codemap.panda.wholewrites`).

    ``update_data_carousel_request_JEDI`` (pin j) writes ``data_carousel_requests`` at 144 from ``dc_req_spec``: it
    sets ``modification_time`` at 138; ``stage_request``, reached through ``TaskBuffer``, sets ``status`` and
    ``start_time`` (2683-2684) on the spec it read under its lock (2634).  Which of them changed in a run, and so which
    columns the run wrote, is the run's."""

    owner: str = Field(description="The function running the write (``file::name``), as :attr:`SetFrom.owner`.")
    statement: int = Field(description="The line the write runs on.")
    table: str = Field(description="The table written, as the statement names it.")
    object: str = Field(description="The name of the object whose map the statement writes: ``dc_req_spec``.")
    sets: list[SpecSet] = Field(default_factory=list, description="What the function sets on it before the write.")
    open: list[str] = Field(
        default_factory=list, description="As :attr:`SpecWay.open`, in the write's function."
    )
    origin: str = Field(
        default="",
        description=(
            "Where the object comes from in the function, where it is not its parameter: as :attr:`SpecWay.origin`."
        ),
    )
    ways: list[SpecWay] = Field(
        default_factory=list, description="Where the object is the function's parameter: each way in."
    )
    missed: list[str] = Field(
        default_factory=list,
        description="Where no way is placed: why calls into the function may be missing, as :attr:`SpecWay.missed`.",
    )


#: Why a definition of the corpus may not be run by a reader with a run's values (:attr:`Runnable.stops`): it changes
#: what it is handed, ``self``, a module's or a class's names; it reaches the database, or a file, a process, another
#: system; it reads the clock, a draw or the machine, the configuration, a module's or a class's name that is not a
#: constant; it calls a library's function the map does not say runs alike everywhere, a call not placed, a
#: definition that is not runnable.
RUN_CHANGES = "changes"
RUN_DATABASE = "database"
RUN_OUTSIDE = "outside"
RUN_CLOCK = "clock"
RUN_CONFIG = "config"
RUN_GLOBAL = "global"
RUN_LIBRARY = "library"
RUN_UNPLACED = "unplaced"
RUN_CALLEE = "callee"
RUN_STOPS = (
    RUN_CHANGES,
    RUN_DATABASE,
    RUN_OUTSIDE,
    RUN_CLOCK,
    RUN_CONFIG,
    RUN_GLOBAL,
    RUN_LIBRARY,
    RUN_UNPLACED,
    RUN_CALLEE,
)
#: Why a definition is asked of (:attr:`Runnable.asked`): a call in an arm's path condition can land at it, a JSON
#: maker on a guard's way is handed it as a hook, a guard's way is the value it returns from a JSON maker, a write's
#: value way goes through the value it returns.
RUN_CONDITION = "condition"
RUN_HOOK = "hook"
RUN_DECODER = "decoder"
RUN_RETURNED = "returned"
#: How one call makes its value, as :func:`bamboo.codemap.panda.runnable.read_call` reads it: the one reading a
#: :class:`Runnable`'s stops and a :class:`TraceStep`'s :attr:`TraceStep.calls` share.  Of what it is handed alone --
#: a builtin, a library function :data:`callfacts.RUNS_ALIKE` holds, a str's, a builtin container's or a library
#: value's method; the time the run read, a draw, the machine's (:data:`callfacts.TIME`, ``DRAW``, ``MACHINE``); a
#: logger made or a line written; a builtin changing what it is handed; a file, a process, another system or a thread;
#: a library function or a builtin no table says; a definition of the corpus, whose body makes it; a call not placed.
CALL_HANDED = "handed"
CALL_TIME = "time"
CALL_DRAW = "draw"
CALL_MACHINE = "machine"
CALL_LOGGER = "logger"
CALL_CHANGES = "changes"
CALL_OUTSIDE = "outside"
CALL_LIBRARY = "library"
CALL_CORPUS = "corpus"
CALL_UNPLACED = "unplaced"


class RunStop(BaseModel):
    """One reason a :class:`Runnable` is not: *kind* one of :data:`RUN_STOPS`, where, and what."""

    kind: str = Field(description=f"One of {', '.join(RUN_STOPS)}.")
    at: str = Field(description="``file:line`` of the statement, the call or the read.")
    what: str = Field(
        default="",
        description=(
            "What it is: the name stored and how (``taskSpec store .errorDialog``), the library function "
            "(``datetime.datetime.fromtimestamp``), the definition not runnable (``file::name``), the call not placed "
            "and why."
        ),
    )


#: Why an :class:`EnteredFrom`'s sites may not be every way into its function, each with its place
#: (:attr:`EnteredOpen.kind`).
ENTERED_HOLE = "hole"
ENTERED_OPEN_CALL = "open_call"
ENTERED_TAKEN = "taken"
ENTERED_NAMED_AT_RUN_TIME = "named_at_run_time"
ENTERED_ENDPOINT = "endpoint"
ENTERED_HANDLER = "handler"


class EnteredOpen(BaseModel):
    """One reason an :class:`EnteredFrom`'s sites may not be every way in, as a record: a reader words it."""

    kind: str = Field(
        description=(
            f"``{ENTERED_HOLE}``: a call no reading placed, made with the function's name; ``{ENTERED_OPEN_CALL}``: a "
            f"call placed elsewhere that may also land at a function of its name; ``{ENTERED_TAKEN}``: the function's "
            f"value read where nothing calls it, outside a hand-off the reach record holds; "
            f"``{ENTERED_NAMED_AT_RUN_TIME}``: a call of what a ``getattr`` with a name read at run time took, off an "
            f"object of the function's class or off a module (or off one no reading places); ``{ENTERED_ENDPOINT}`` "
            f"and ``{ENTERED_HANDLER}``: the server runs it for a request."
        )
    )
    at: str = Field(description="``file:line`` of the call, the value read, the ``getattr``, or the ``def``.")
    text: str = Field(default="", description="The callee, the expression or the route, as written.")


class EnteredSite(BaseModel):
    """One way into a function: a line of a reach edge (:class:`ReachCall`) into it, and the tests the caller's
    statement there sits under.  An edge stands for every call going one way and holds each one's line; each line is a
    site, under its own tests (``doGenerate`` may call one function under ``usePrePro()`` and again under
    ``useBuild()``)."""

    owner: str = Field(description="The caller's owner, as a junction's (``file::name``).")
    owner_line: int = Field(description="The line of the caller's ``def``.")
    line: int = Field(
        description="The line of the statement that calls, hands, stores or operates: one of the edge's lines."
    )
    how: str = Field(
        description="The edge's :attr:`ReachCall.how`: ``call``, ``handed``, ``lambda``, ``setattr``, ``operator``."
    )
    conditions: list[str] = Field(
        default_factory=list,
        description=(
            ":func:`~bamboo.codemap.pathcond.arm_condition` of that statement's node in the caller: the caller's "
            "tests, its marks the caller's lines.  They hold when that statement runs -- a hand-off's when it hands, "
            "not when what it handed runs."
        ),
    )
    unread: str = Field(default="", description="Why *conditions* were not read; empty where they were.")


class EnteredFrom(BaseModel):
    """Where a function holding a junction's arms is entered from -- for a reader ruling an arm out by the tests its
    function was called under (the querier's R3).

    One per function: *sites* is every edge of the reach record into it, each with the caller's tests at the
    statement (:class:`EnteredSite`), and *open* each reason those may not be every way in (:class:`EnteredOpen`).
    Where *open* is empty, the function ran only from one of *sites*: with one site its conditions held whenever an
    arm of it ran; with several, one site's did.  ``doGeneratePrePro`` is entered from ``doGenerate`` 1151 alone, under
    ``taskSpec.usePrePro()``.  The far end of a forwarder (:data:`bamboo.codemap.callfacts.FORWARDERS`) runs a call
    its near end made, which the record holds already, so it is no way in.  One level: a caller's own ways in are its
    record, where it holds arms.
    """

    owner: str = Field(description="The function's owner, as the junction's (``file::name``).")
    line: int = Field(description="The line of its ``def``.")
    arms: list[int] = Field(default_factory=list, description="The lines of the junction branches it holds.")
    sites: list[EnteredSite] = Field(default_factory=list)
    open: list[EnteredOpen] = Field(default_factory=list)


class KillWay(EnteredSite):
    """One way into a function a kill is reached from, up the reach record (:attr:`ProcessKill.ways`): the call's
    :class:`EnteredSite`, the function it goes into, and what it hands for the victim where that function reads the
    victim from a parameter -- ``DaemonWorker.kill`` 409 hands ``kill_proc_tree`` ``self.process.pid`` for ``pid``."""

    caller: str = Field(description="The caller as the reach graph names it (*owner* is as a junction's).")
    to: str = Field(description="The function the call goes into, as the reach graph names it.")
    handed: list[str] = Field(
        default_factory=list,
        description="``parameter=argument``, as written, for each parameter of *to* the victim is read from.",
    )
    prints: list[int] = Field(
        default_factory=list, description="The caller's prints before the call in its block (``killing worker`` 667)."
    )


class ProcessKill(BaseModel):
    """A call that sends a process a signal, and the process it is sent to, as far as the code says.

    The calls: ``os.kill`` and ``os.killpg``, and ``send_signal`` / ``terminate`` / ``kill`` of a process object
    (:data:`bamboo.codemap.callfacts.PROCESS_CLASSES`).  The victim is read back from the call's argument -- through
    the function's bindings and the parameters its callers hand -- to the calling process itself (``os.getpid()``,
    ``os.getpgrp()``), or to fields of an object holding a process (:attr:`fields`), and from those to the starts
    that built it (:attr:`started`): daemons' ``kill_proc_tree`` 72 sends SIGKILL to ``DaemonWorker.process``, the
    process ``DaemonWorker._make_process`` starts on ``daemon_loop``.  :attr:`ways` are every way the reach record
    holds into the kill's function and up from there, each with the tests its call sits under: the master kills a
    worker whose run passed its timeout (``_scheduler_cycle`` 675, under ``run_till_now > run_timeout``).
    """

    owner: str = Field(description="``<file>::<id>`` of the function making the call, as the reach graph names it.")
    file: str
    line: int
    by: str = Field(
        description=(
            "``os.kill``, ``os.killpg``, or ``<module>.<class>.<method>`` of the process class the receiver is read "
            "as; ``send_signal`` alone where the receiver is read as none and the corpus defines no method of it."
        )
    )
    signal: str = Field(description="The signal as written; ``terminate`` / ``kill``: the one they send.")
    signal_default: str = Field(
        default="", description="Where *signal* is a parameter of the function, its default as written; else empty."
    )
    whom: str = Field(description="The victim as written: the pid or group handed, or the receiver.")
    own: bool = Field(
        default=False, description="The victim is the calling process or its group: ``os.getpid()``, ``os.getpgrp()``."
    )
    fields: list[str] = Field(
        default_factory=list,
        description="``<file>::<class>.<field>`` of each field of ``self`` the victim is read from, up the ways.",
    )
    made: list[str] = Field(
        default_factory=list,
        description=(
            "``<file>:<line>`` of each construction of a process class the victim is read to: the process the code "
            "built there (``matcher = subprocess.Popen(cmd)``); psutil's ``Process(pid)`` is read by its pid."
        ),
    )
    started: list[str] = Field(
        default_factory=list,
        description=(
            "``<owner>:<line>`` of each :class:`ProcessStart` the victim is: one built at a line of *made*, or one "
            "whose starter a field of *fields* is bound to -- every binding of the field in its class's methods a "
            "starter's construction."
        ),
    )
    open: list[str] = Field(
        default_factory=list,
        description=(
            "``<file>:<line> <expression>`` of each value the victim is read from and not read further: a "
            "parameter no way hands, a call's value, an element taken out of a container."
        ),
    )
    conditions: list[str] = Field(
        default_factory=list,
        description=(
            ":func:`~bamboo.codemap.pathcond.arm_condition` of the call: the owner's tests it sits under, its marks "
            "the owner's lines -- as a way's (:attr:`EnteredSite.conditions`)."
        ),
    )
    prints: list[int] = Field(
        default_factory=list,
        description=(
            "The owner's prints before the call in its block, as a way's (:attr:`KillWay.prints`): "
            "``JediMaster.start``'s ``print()`` 172 before its ``os.killpg`` 173."
        ),
    )
    ways: list[KillWay] = Field(default_factory=list)


#: :attr:`ProcessExit.kind`: a ``break`` out of the loop holding a run, or out of the body's last loop -- the body goes
#: on past the loop to its end.
EXIT_BREAK = "break"
#: :attr:`ProcessExit.kind`: a ``return``.
EXIT_RETURN = "return"
#: :attr:`ProcessExit.kind`: a ``raise`` no ``try`` of the function catches.
EXIT_RAISE = "raise"
#: :attr:`ProcessExit.kind`: the end of the body, reached.
EXIT_END = "end"


class ProcessExit(BaseModel):
    """One way out: the statement taking it, the tests it is taken under, and the prints before it in its block --
    the last lines a run going that way shows (:attr:`PrintStatement.line` of its function's)."""

    kind: str = Field(description=f"{EXIT_BREAK!r}, {EXIT_RETURN!r}, {EXIT_RAISE!r} or {EXIT_END!r}.")
    line: int
    conditions: list[str] = Field(
        default_factory=list, description=":func:`~bamboo.codemap.pathcond.arm_condition` of the statement."
    )
    prints: list[int] = Field(default_factory=list, description="The prints before it in its own block.")


class UncaughtRow(BaseModel):
    """What Python's runtime writes to a started process's stderr when its target raises past every handler of its
    own (:attr:`ProcessEnd.uncaught`, a ``raise`` exit): multiprocessing's ``BaseProcess._bootstrap`` writes
    ``Process <name>:``, then the traceback, and the process exits with code 1.  A JEDI knight's lands in
    ``panda_jedi_stderr.log``: ``JediMaster.start`` runs in the process ``panda_jedi.service`` starts with its stderr
    sent there, and a started process writes to the stderr it inherits."""

    text: str = Field(description="The first line as written: ``Process Process-<n>:``, ``Process {name}:``.")
    pattern: str = Field(
        description="The first line as a pattern: the name the start gives as written, its default as ``<class>-n``."
    )
    then: str = Field(
        default="Traceback (most recent call last):",
        description="The line after it, the traceback's first; its last names the exception.",
    )
    files: list[str] = Field(
        default_factory=list,
        description=(
            "The files the process's stderr is sent to: each template redirect's (:class:`StreamRedirect`) whose "
            "entry's process runs the start's owner, as a print's :attr:`PrintStatement.log_files`."
        ),
    )
    files_from: list[str] = Field(
        default_factory=list, description="``<template>:<line>`` of each of those redirects."
    )
    premises: list[str] = Field(
        default_factory=list,
        description="What the row rests on, each a short sentence a reader prints as it is: the runtime's writing, "
        "the name, the stream inherited.",
    )


class ProcessEnd(BaseModel):
    """How a process a :class:`ProcessStart` starts ends, as its target's code says -- besides a signal
    (:class:`ProcessKill`, :class:`SignalHandler`).

    ``daemon_loop`` leaves its loop, the last statement of its body, by a ``break``: at its lifetime (print 162), on
    the stop command (169), or from the handler around the daemon's run (278); and its body ends there.  Before the
    loop it returns where it has no task buffer (129, 145).  Its other statements may raise, and the process ends there
    with the traceback on stderr and no line of its own."""

    start: str = Field(description="``<owner>:<line>`` of the :class:`ProcessStart`.")
    target: str = Field(description="``<file>::<id>`` of the target, as the reach graph names it.")
    exits: list[ProcessExit] = Field(
        default_factory=list,
        description=(
            "Each ``return``, each ``raise`` no ``try`` of it catches, and the body's end -- its prints those after "
            "the body's last loop."
        ),
    )
    leaves: list[ProcessExit] = Field(
        default_factory=list, description="The breaks out of the body's last loop: the body goes on to its end."
    )
    uncaught: list[int] = Field(
        default_factory=list,
        description=(
            "The lines of the target's own statements that may raise (:func:`~bamboo.codemap.reaching.may_raise`) "
            "outside a ``try`` of it catching every exception."
        ),
    )
    uncaught_rows: list[UncaughtRow] = Field(
        default_factory=list,
        description=(
            "What the runtime writes where the target raises past its handlers (*uncaught*, a ``raise`` exit): "
            "one row; none where it cannot."
        ),
    )


class RunEnd(BaseModel):
    """How a run a process's target makes in its loop ends, as the target reads it -- daemon_loop's
    ``the_module.main(...)`` (:class:`ModuleDispatch`): it returns (``finish looping`` 269 after the loop's tests,
    ``finish`` 274), or it raises into the handler around it (``failed to run daemon`` 278, then the worker's
    ``break``)."""

    owner: str = Field(description="``<file>::<id>`` of the function making the call, as the reach graph names it.")
    file: str
    line: int = Field(description="The call.")
    returned: list[int] = Field(
        default_factory=list,
        description="The prints after the call in its block and in each block around it, up to the handler's ``try``.",
    )
    leaves: list[ProcessExit] = Field(
        default_factory=list, description="The breaks out of the loop holding the call inside that ``try``."
    )
    handler: int = Field(default=0, description="The line of the ``except`` catching every exception; 0 where none.")
    raised: list[ProcessExit] = Field(
        default_factory=list, description="The ways the handler leaves, each with the prints before it in the handler."
    )


#: :attr:`FieldChange.how`: ``=`` to the field, to an entry of it, or to a key of an entry.
CHANGE_STORE = "store"
#: :attr:`FieldChange.how`: a method of the field's object changing it (``append``, ``remove``, ...).
CHANGE_CALL = "call"
#: :attr:`FieldChange.how`: a key of an entry built whole before it is put in the field.
CHANGE_ENTRY = "entry"
#: :attr:`FieldChange.how`: ``del`` of an entry.
CHANGE_DELETE = "delete"


class FieldChange(BaseModel):
    """One statement of a method changing a field of ``self``, or a key of its entries (:class:`FieldState`)."""

    owner: str = Field(description="``<file>::<id>`` of the method, as the reach graph names it.")
    line: int
    how: str = Field(description=f"{CHANGE_STORE!r}, {CHANGE_CALL!r}, {CHANGE_ENTRY!r} or {CHANGE_DELETE!r}.")
    value: str = Field(description="The value stored, or the call, as written.")
    conditions: list[str] = Field(
        default_factory=list, description=":func:`~bamboo.codemap.pathcond.arm_condition` of the statement."
    )


class FieldState(BaseModel):
    """A field of ``self`` -- or a key of its entries -- that a test of a class on a kill's ways reads
    (:class:`ProcessKill`), and every change of it the class's methods make: what a kill changes and what reads it
    after.

    DaemonMaster's re-queue test ``msg_ongoing or dem_running`` (691) reads two keys of ``self.dem_run_map``'s
    entries, through locals bound to ``dem_run_attrs[...]``, itself bound to entries of the field; ``msg_ongoing`` is
    stored True at the put (706) and False at each status (660), at a kill (614), in ``_stop_all_workers`` (738), and
    in the entries ``_make_dem_run_map`` builds (599).  The spawn's test (722) reads ``len(self.worker_pool)``, which
    ``_remove_worker`` changes."""

    cls: str = Field(description="``<file>::<id>`` of the class.")
    field: str
    key: str = Field(default="", description="The key of its entries the tests read; empty for the field itself.")
    tests: list[str] = Field(description="``<owner>:<line>`` of each test reading it.")
    changes: list[FieldChange] = Field(default_factory=list)


class SignalHandler(BaseModel):
    """A function set to run when the process gets a signal: ``signal.signal(sig, handler)``.  ``daemon_loop`` sets
    ``got_end_sig`` for ``END_SIGNALS`` (SIGINT, SIGHUP, SIGTERM): a worker the master sends SIGKILL -- which no
    handler can catch -- ends with no line of its own.

    A set in a module's own body is one too: ``JediMaster.py``'s ``__main__`` block sets ``catch_sig`` for SIGINT,
    SIGHUP and SIGTERM before ``master.start()``.  And a process started by fork keeps its parent's handlers
    (multiprocessing's fork start sets none), so the knights ``JediMaster.start`` starts after the set keep
    ``catch_sig``: a SIGTERM sent to one runs it there, and its ``kill_whole`` sends SIGKILL to the whole group
    (*kept_by*, under *kept_premise*)."""

    owner: str = Field(
        description="``<file>::<id>`` of the function setting it, as the reach graph names it; ``<file>::<module>`` "
        "for a set in the module's own body."
    )
    file: str
    line: int
    signals: list[str] = Field(
        description=(
            "The signals as written; for a loop name, each element of the list it runs over where that is a literal "
            "list or a module's name bound once to one."
        )
    )
    handler: list[str] = Field(
        default_factory=list, description="``<file>::<id>`` of each definition the handler expression names."
    )
    handler_text: str = Field(description="The handler expression as written: ``got_end_sig``, ``signal.SIG_IGN``.")
    script: bool = Field(
        default=False,
        description="Set in the module's ``if __name__ == \"__main__\":`` block: only where the file runs as a "
        "script.  A set elsewhere in a module's body runs at import, in each process importing it.",
    )
    kept_by: list[str] = Field(
        default_factory=list,
        description=(
            "``<owner>:<line>`` of each start of a process (:class:`ProcessStart`, kind process) a run reaches after "
            "the set -- through the statements after it in its body and the blocks around it, their calls, the "
            "targets started and the functions a module dispatch runs (:attr:`ModuleDispatch.named`, else its "
            "candidates), the setting function's own dispatch included -- whose process sets no handler of its own "
            "for these signals: it keeps this one.  The starts such a process reaches are read the same way, and so "
            "on down.  A start reached only after the setting function returns is not followed."
        ),
    )
    replaced_in: list[str] = Field(
        default_factory=list,
        description="``<owner>:<line>`` of each start reached as for *kept_by* whose process sets a handler for one "
        "of these signals itself (a signal not read as written counts as one of them).  The starts its process "
        "reaches are not followed: they take its handler, or the one before its set, and the order is not read.",
    )
    kept_premise: str = Field(
        default="",
        description="What *kept_by* rests on -- the start method -- or why it is empty where starts are reached: the "
        "corpus sets a start method, or the setting process sets these signals again after this.",
    )


class StreamRedirect(BaseModel):
    """A service template of the corpus starting a corpus script with one of its streams sent to a file: the daemon
    master's systemd unit, ``python -u .../pandaserver/daemons/master_systemd.py >>
    /var/log/panda/panda_daemon_stdout.log 2>> /var/log/panda/panda_daemon_stderr.log``, is two.  Read as shell, a
    line at a time, through the variables the template sets once (``$PROGNAME ... >> $LOGSTDOUT``); a stream sent to
    another (``2>&1``) or into a pipe is none."""

    template: str = Field(description="The template, from the source root: ``templates/systemd/....template``.")
    line: int = Field(description="The line running the script with the redirect.")
    entry: str = Field(description="The corpus file the script is.")
    stream: str = Field(description="``stdout`` or ``stderr``.")
    file: str = Field(description="The file's name, as a print's :attr:`PrintStatement.log_files` names files.")
    path: str = Field(description="The file as the template writes it.")
    at: list[int] = Field(
        default_factory=list, description="The lines setting the variables the script or the file is given through."
    )


#: :attr:`ServiceProcess.source` and :attr:`LogRotation.source`: the text read is a host's, as the instance record
#: holds it (its ``deployment``'s ``files``), or the corpus template installed under the same name.
SOURCE_TAKEN = "taken"
SOURCE_TEMPLATE = "template"


class ServiceProcess(BaseModel):
    """A process a systemd unit starts running a corpus file: the line starting it and the file it runs.

    ``panda_httpd.service``'s ``httpd $OPTIONS -k start -D FOREGROUND`` runs, in the WSGI daemon processes of the
    conf its ``OPTIONS`` name, ``pandaserver/server/panda.py`` (``WSGIDaemonProcess pandasrv_daemon``, the conf's
    ``WSGIScriptAliasMatch``); ``panda_daemon.service``'s ``python -u .../master_systemd.py`` runs that script.  The
    unit is the host's where the instance record holds it, else the corpus template installed under its name."""

    unit: str = Field(description="The unit's name: ``panda_httpd.service``.")
    line: int = Field(description="The unit's ``ExecStart`` line, in the text read (*source*).")
    source: str = Field(description=f"{SOURCE_TAKEN!r} or {SOURCE_TEMPLATE!r}: whose text the unit is read from.")
    template: str = Field(default="", description="The corpus template the unit is read from, where it is one.")
    entry: str = Field(description="The corpus file the process runs.")
    name: str = Field(description="The process's name, its program's: ``python``, ``httpd``.")
    kill_mode: str = Field(
        default="control-group", description="The unit's ``KillMode``, as written; systemd's default where none."
    )
    kill_signal: str = Field(default="SIGTERM", description="The unit's ``KillSignal``; systemd's default where none.")
    through: list[str] = Field(
        default_factory=list,
        description=(
            "``<file>:<line>`` of each line the entry is read through, past the unit's: the environment file setting "
            "``OPTIONS``, the conf's ``WSGIDaemonProcess`` and ``WSGIScriptAlias*`` lines."
        ),
    )
    premises: list[str] = Field(
        default_factory=list,
        description=(
            "What reading the entry rests on, each a short sentence a reader prints as it is: a host file read as the "
            "corpus template whose name begins with its name, httpd's stop ending its WSGI daemon processes."
        ),
    )
    service: str = Field(
        default="",
        description=(
            f"{SERVICE_SERVER!r} or {SERVICE_JEDI!r}: the service whose package holds *entry* "
            "(:data:`~bamboo.codemap.panda.recognizers.logfile.SERVICE_PACKAGES`), as :attr:`LogFileServices.services` "
            "names the processes writing a log file; empty where neither does.  The package's, not what the entry "
            "imports -- JediMaster imports its knights by a name it is handed --: a process importing less than its "
            "package's modules (panda_mcp.service's ``mcp_main.py``, a client of the API) is read as writing every "
            "file its service writes."
        ),
    )
    service_premises: list[str] = Field(
        default_factory=list,
        description="What *service* rests on, each a short sentence a reader prints as it is.",
    )


class StopReach(BaseModel):
    """A :class:`ServiceProcess` one stop of a rotation reaches, and how."""

    process: str = Field(description="``<unit>:<line>`` of the :class:`ServiceProcess`.")
    signal: str = Field(description="What its unit's stop sends it first: its *kill_signal*.")
    via: list[str] = Field(
        default_factory=list,
        description=(
            "``<file>:<line>`` of each line the stop reaches the unit by: ``PartOf=panda.service`` where it stops "
            "with the unit stopped."
        ),
    )
    premises: list[str] = Field(
        default_factory=list,
        description=(
            "What the tie rests on, each a short sentence a reader prints as it is: the host's files as taken, the "
            "units and files read as the corpus templates write them, how systemd stops the unit."
        ),
    )


class RotationStop(BaseModel):
    """One line of a rotation's ``postrotate`` that stops processes: ``systemctl stop panda.service``."""

    line: int = Field(description="The line, in the stanza's text.")
    command: str = Field(description="The line as written.")
    units: list[str] = Field(
        default_factory=list, description="The units it stops: the one named, and those ``PartOf`` it."
    )
    reaches: list[StopReach] = Field(default_factory=list)


class LogRotation(BaseModel):
    """A logrotate stanza a host runs, and the processes its ``postrotate`` stops (:attr:`MapFragment.log_rotations`).

    Production's server machines rotate ``/var/log/panda/*log`` daily by a stanza Puppet writes, not the corpus's
    template: its ``postrotate`` runs ``systemctl stop panda.service``, which stops ``panda_httpd.service`` (``PartOf``
    it) and so httpd's WSGI daemon processes running ``panda.py``.  Read from the instance record's ``deployment``:
    the corpus does not say which stanza a host runs."""

    file: str = Field(description="The stanza's file on the host, as the instance record names it.")
    line: int = Field(description="The stanza's first line.")
    source: str = Field(description=f"{SOURCE_TAKEN!r}: the record's ``taken`` says by whom and when.")
    taken: str = Field(default="", description="The instance record's ``taken`` for the host's files.")
    logs: list[str] = Field(default_factory=list, description="The globs it rotates, as written.")
    period: str = Field(default="", description="``daily``, ``weekly``, ``monthly`` or ``hourly``; empty where none.")
    options: list[str] = Field(
        default_factory=list,
        description="Every other directive, as written: ``compress``, ``rotate 120``, ``sharedscripts``.",
    )
    stops: list[RotationStop] = Field(default_factory=list)
    open: list[str] = Field(
        default_factory=list,
        description="``<line> <command>`` of each ``postrotate`` line not read as a stop or as none.",
    )


class AskedCall(BaseModel):
    """One call in a path condition a :class:`Runnable` is asked of at, with the class the build places each of its
    arguments in: ``ppEventServiceJob``'s ``not EventServiceUtils.isEventServiceJob(jobSpec)`` hands a ``JobSpec``
    (``jobSpec = copy.copy(job)``), so a reader runs it with the job row's columns."""

    at: str = Field(description="``file:line`` of the call, one of :attr:`Runnable.asked_at`.")
    arguments: list[str] = Field(
        default_factory=list,
        description="Each positional argument's class, in order (``JobSpec``); ``\"\"`` where the build places it in none.",
    )
    keywords: dict[str, str] = Field(
        default_factory=dict, description="Each keyword argument's class by its name; ``\"\"`` where none."
    )


class LaidSelect(BaseModel):
    """A select a run of a :class:`Runnable`'s definition reaches, whose rows a reader may lay: a run on laid rows
    asks the reader for them at its ``execute`` and hands them to its fetches (:attr:`Runnable.laid`).
    ``EntityModule.get_shares``' ``SELECT ... FROM ATLAS_PANDA.GLOBAL_SHARES`` at 182, fetched at 183."""

    statement: str = Field(description="The statement's read site (:meth:`ReadSiteNode.make_name`).")
    at: str = Field(description="``file:line`` of the ``execute``.")
    fetches: list[str] = Field(
        default_factory=list,
        description="``file:line`` of each ``fetch*`` reading its rows: those in its stretch (:func:`sql.regions`).",
    )


class BuiltField(BaseModel):
    """A field of ``self`` a :class:`Runnable`'s definition reads that a definition it calls on ``self`` builds and
    stores at its body's top level, where no statement after the store changes the field, another field's object in
    place, or anything bound before the store (the changes reading, ``self`` and those names handed): a run on laid
    rows runs the callee to the store and goes on from the call (:attr:`Runnable.built`).  ``is_valid_share`` reads
    ``self.leave_shares``, which ``reload_shares`` (called at 422) stores at 262 from the rows of the selects before
    it; what runs after (the HS06 distribution's select, the clock's stores) changes neither the list nor a share."""

    field: str = Field(description="The field, as the definition reads it: ``self.leave_shares``.")
    call: str = Field(description="``file:line`` of the call on ``self`` in the definition.")
    by: str = Field(description="The definition called (``file::name``).")
    store: str = Field(description="``file:line`` of its store of the field.")
    after: list[RunStop] = Field(
        default_factory=list,
        description="Its stops after the store, which a run on laid rows does not reach: none changes the field.",
    )


class Runnable(BaseModel):
    """Whether a reader may run one definition of the corpus with a run's values and get what the run got
    (:mod:`bamboo.codemap.panda.runnable`): ``DataServiceUtils.is_sub_dataset`` in a test on the way to an arm,
    ``RefinerUtils.unicodeConvert`` a JSON maker on a guard's way is handed as its hook.  Runnable where nothing it
    runs changes anything, reaches the database or outside, or reads the clock, the configuration or a name that is
    not a constant: its value is what it is handed alone.  Running it is the reader's."""

    owner: str = Field(description="The definition's owner (``file::name``).")
    line: int = Field(description="The line of its ``def``.")
    bound: list[str] = Field(
        default_factory=list,
        description=(
            "For a method: each class ``self`` can be where it is asked of (``file::Class``), as the call places it; "
            "the record is one per definition and these."
        ),
    )
    asked: list[str] = Field(
        default_factory=list,
        description=f"Why it is asked of: {RUN_CONDITION}, {RUN_HOOK}, {RUN_DECODER}, {RUN_RETURNED}.",
    )
    asked_at: list[str] = Field(
        default_factory=list,
        description="``file:line`` of each call in a path condition, or of the JSON maker, it is asked of at.",
    )
    asked_with: list[AskedCall] = Field(
        default_factory=list,
        description="Of *asked_at*, each call in a path condition with its arguments' classes (:class:`AskedCall`).",
    )
    runnable: bool = Field(description="No stop: a reader may run it.")
    reads: list[str] = Field(
        default_factory=list,
        description=(
            "What it reads of what it is handed -- ``job.specialHandling``, ``self.splitRule`` --: its own "
            "statements' reads, and those of each definition it calls that is runnable (no stop through its own "
            "calls), carried into its terms through the call (``JediTaskSpec.useBuild`` reads ``self.splitRule`` "
            "through ``self.check_split_rule``): the fields an object a reader builds from a run's row must hold; a "
            "class's constant is not one.  A run on laid rows may read more: it runs on past a :attr:`laid` select "
            "into definitions that are not runnable (``get_share_for_task``'s ``task.processingType``, read in "
            "``compare_share_task``, which reaches a select).  What a run read is its "
            ":class:`~bamboo.codemap.panda.rundef.Ran`'s *reads*; each field of a handed object it reached that the "
            "reader did not give is said in its *why*, and leaves the value unknown."
        ),
    )
    stops: list[RunStop] = Field(default_factory=list, description="Why it is not runnable, each place.")
    laid: list[LaidSelect] = Field(
        default_factory=list,
        description=(
            "Each select a run of it reaches -- before the store a :attr:`built` field's call ends at --, whose rows a "
            "reader may lay: a run on laid rows (:func:`bamboo.codemap.panda.rundef.run_definition`'s *laid*) answers "
            "it with them.  ``is_valid_share``'s ``get_shares`` 182."
        ),
    )
    built: list[BuiltField] = Field(
        default_factory=list,
        description=(
            "Each field of ``self`` it reads that a definition it calls on ``self`` stores, nothing after the store "
            "changing it: a run on laid rows runs that definition to the store and on from the call."
        ),
    )


#: How a use names a value a row's column (:attr:`KeyUse.kind`): a term its statement picks rows by, a key of the
#: rows a write writes, a column of a row it inserts.
KEY_USE_TERM = "term"
KEY_USE_KEY = "key"
KEY_USE_INSERT = "insert"


class KeyUse(BaseModel):
    """One use the reading of a run key's value found it a row's column at (:attr:`RunKey.uses`).

    JobGenerator.start's ``workQueue.queue_id`` is ``JediTaskSpec.workQueue_ID`` where
    ``_get_tasks_datasets_with_unprocessed_inputs``, handed the queue whole, picks its tasks by ``workQueue_ID=:wq_id``
    filled with ``work_queue.queue_id``.  Which builds of the statement hold the term is the statement's own record:
    its read site's :attr:`ReadSiteNode.added_under` entry of field ``keys`` for the column, with the tests adding it
    (the else of ``if work_queue.is_global_share:``); a column absent there is in every build.  A statement that
    only writes -- an ``UPDATE``'s ``WHERE`` -- has no read site, so nothing here says which of its builds hold a
    term: not every build, unknown.  Such a term's write says the same column as a ``key`` use at the write's line.
    """

    column: str = Field(description="``Class.attribute``, as :attr:`RunKey.columns` spells it.")
    kind: str = Field(
        description=(
            f"``{KEY_USE_TERM}`` -- a term the statement picks its rows by, filled from the value; ``{KEY_USE_KEY}`` -- "
            f"a key of the rows a write writes; ``{KEY_USE_INSERT}`` -- a column of a row it inserts."
        )
    )
    statement: str = Field(
        description=(
            "``<file>::<function>@<line>``: for a term the ``execute``'s line, which is the statement's read site's "
            "name past its map id (:meth:`ReadSiteNode.make_name`) where the statement reads; for a key or an "
            "insert the write's first line."
        )
    )
    held: str = Field(description="The path holding the value in that function: ``work_queue.queue_id``.")


class RunKey(BaseModel):
    """One hole of a run's mark, and the columns the value it holds is.

    A reader matching a history row to a run (the querier's F1) asks which
    column of the row's class the run's key is.  A declaration says it where
    the hole is an attribute of a name declared as one class.  Elsewhere the
    value is read where it is used -- the key of a row a statement writes, a
    term a statement picks its rows by, in the function and wherever it is
    followed from there (:func:`bamboo.codemap.objects.follow`: the calls it
    is handed to, whole or inside a list) -- and where a binding in the
    function gives it an attribute of a declared name
    (:mod:`bamboo.codemap.panda.keycolumns`).  ``TaskRefinerThread.runImpl``'s
    ``jediTaskID`` is the key of the rows ``getTaskParamsWithID_JEDI`` reads;
    ``killJob``'s ``pandaID`` the key of the job rows it updates.

    **Each column is one use, not every one.**  A column is what the value
    is at the use it was read at, so the columns can name two attributes of
    one class -- ``retryTask_JEDI``'s ``jediTaskID`` keys the task and picks
    its children by ``parent_tid`` -- and a value used nowhere the reading
    goes may be a column it does not name.  A parameter is what the calls
    placed at its function hand it, read up to six calls up.  Where a reading
    stops short -- of a use, or at a caller -- ``stops`` says so whether a
    column is named or not, so a key named by one caller and unread at
    another says both: ``isSuperUser``'s ``userName`` is
    ``JobSpec.workingGroup`` from ``storeJobs``, and an item of
    ``taskParamMap`` from ``AtlasAnalTaskRefiner``.
    """

    expression: str = Field(description="What fills the hole, as source; empty for a time stamp.")
    parameter: str = Field(
        default="",
        description=(
            "``<function>.<parameter>`` where the hole is the function's parameter as the call hands it, bound again "
            "on no way to the mark (:func:`bamboo.codemap.values.parameter_as_handed`): "
            "``reactivatePendingTasks_JEDI``'s ``limit={timeLimit}`` is ``reactivatePendingTasks_JEDI.timeLimit``, "
            "as :attr:`ConditionValue.needs` and :attr:`HandedParameter.name` spell it, so a value a run's mark "
            "prints fills what an amount waits for.  Empty for any other value."
        ),
    )
    columns: list[str] = Field(
        default_factory=list,
        description=(
            "``Class.attribute`` for each column the value is read to be, sorted: "
            "the declared attribute, then those its uses say, spelled as the "
            "class declares the attribute; a table no class holds gives none.  "
            f"[{RUN_KEY_TIME!r}] for a time stamp."
        ),
    )
    listed: bool = Field(
        default=False,
        description=(
            "Whether the hole prints several values of *columns* at once, as :attr:`SkeletonHole.listed` says of a "
            "printed hole: a list the function makes and only appends to, a list a statement's ``IN`` list is filled "
            "with, or one whose elements its uses read where the value names no column -- each element of it a row's "
            "column, read where a loop over the list hands it on (:meth:`bamboo.codemap.panda.keycolumns.Reader."
            "_turned`).  job_api.reassign's ``reassign job_ids={job_ids}`` is ``JobSpec.PandaID``, listed: "
            "``TaskBuffer.reassignJobs`` resets each element's job.  A reader finds a row's value inside the printed "
            "list."
        ),
    )
    stops: list[KeyStop] = Field(
        default_factory=list,
        description=(
            "Where each reading of the value stopped short of a column of a "
            "class holding rows: what the value is bound to first, then its "
            "uses.  Said whether ``columns`` names one or not.  Empty for a time "
            "stamp, and for an attribute of a name declared as a class holding "
            "rows: the declaration says it."
        ),
    )

    sources: list["HeldSource"] = Field(
        default_factory=list,
        description=(
            "The ways of the value, read where the run's logger is bound as a guard's name is "
            "(:func:`bamboo.codemap.panda.heldfrom.run_key_ways`): AtlasAnalWatchDog's ``tmpFileSpec.jediTaskID`` at 84 "
            "is ``jedi_dataset_contents.jeditaskid`` of the rows getLibForWaitingRunJob_JEDI reads at 2666; a "
            "parameter's way ends at it (kind ``parameter``), its :class:`ParameterFrom` read on -- "
            "bulk_insert_new_jobs' ``jedi_task_id``, handed ``jobs[0].jediTaskID`` by TaskBuffer.storeJobs.  Empty for "
            "a time stamp."
        ),
    )
    way_stops: list[KeyStop] = Field(
        default_factory=list,
        description=(
            "Where those ways stopped short, as a guard's do; *stops* says where the reading of the columns did."
        ),
    )
    made: list["MadeString"] = Field(
        default_factory=list,
        description=(
            "Where a reading of the value ended at a string the source makes from parts -- an f-string, a ``+`` "
            "with text, a ``%`` of text -- each such string, part by part, in the order the readings met them "
            "(:class:`MadeString`).  The stop saying ``a value made from parts`` stays in *stops*: the value as a "
            "whole is no column.  ``AtlasAnalJobBroker.doBrokerage``'s ``msg_tag`` is ``<jediTaskID=`` "
            "``taskSpec.jediTaskID`` ``>`` on one way and has a ``datasetID=`` part on the other."
        ),
    )
    uses: list[KeyUse] = Field(
        default_factory=list,
        description=(
            "Each use the reading of the value found it a row's column at, by the statement, sorted: where each column "
            "of *columns* a use gives was read (:class:`KeyUse`).  A column a declaration or a binding gives has none."
        ),
    )
    through: str = Field(
        default="",
        description=(
            "On a key of *transformed_from*: what the hole prints of this value, the value written ``value`` -- "
            "``'_'.join(value.split(' '))``; :func:`bamboo.codemap.panda.keycolumns.apply_through` runs it on a "
            "column's value.  Empty on a hole's own key."
        ),
    )
    transformed_from: list["RunKey"] = Field(
        default_factory=list,
        description=(
            "Where a way of the value ends at a text Python's own string methods make of one other value with "
            "constant arguments -- JobGenerator.start's ``workqueue_name_nice = \"_\".join(workQueue.queue_name"
            ".split(\" \"))`` --, that value, read as a key is, with *through* saying the transform.  Its columns are "
            "not this key's: the hole prints the transform.  The stop saying what the call returns stays in *stops*."
        ),
    )

    @property
    def why(self) -> str:
        """Where each reading of the value stopped: ``stops``, said (:data:`KEY_STOPS`); empty where none did."""
        return "; ".join(stop.said() for stop in self.stops)


#: How a call hands a parameter a run's tests read (:attr:`RunHanded.how`): a literal written at the call, the
#: default the call leaves it to, another expression, or not said (a ``*args`` or ``**kwargs`` spread at the call).
HANDED_LITERAL = "literal"
HANDED_DEFAULT = "default"
HANDED_EXPRESSION = "expression"
HANDED_UNKNOWN = "unknown"
#: The function binds the parameter again before the test on the call's route, and *value* is what that binding gives.
HANDED_BOUND = "bound again"


class RunHanded(BaseModel):
    """What one call hands a parameter the tests a run starts under read."""

    parameter: str
    value: str = Field(
        default="",
        description=(
            "The expression as source where it is written -- the call's, or the default's -- or the constant a "
            "binding again gives (``repr``); empty where unknown."
        ),
    )
    how: str = Field(
        description=(
            f"``{HANDED_LITERAL}``, ``{HANDED_DEFAULT}``, ``{HANDED_EXPRESSION}``, ``{HANDED_BOUND}`` or "
            f"``{HANDED_UNKNOWN}``."
        )
    )
    at: str = Field(
        default="",
        description=(
            "The call of the route the value is written at, ``file:line``: past each forwarder handing its own "
            "parameter on unchanged; the call into the function where it is left to the default."
        ),
    )


class RunCall(BaseModel):
    """One placed call of the function a run starts in, and what it hands the parameters of the run's tests.

    ``getTasksToBeProcessed_JEDI`` binds the run marked ``jediTasks={}`` under ``if target_tasks:``; the periodic
    ``JobGenerator`` call leaves ``target_tasks`` to its default ``None``, so that run never starts from it
    (*ruled_out*), while the message processors' calls hand a list.
    """

    at: str = Field(description="The call placed at the function, ``file:line``: the route's first.")
    chain: list[str] = Field(
        default_factory=list,
        description=(
            "The route's calls, ``file:line``, the call into the function first, out through each forwarder handing "
            "one of its own parameters on (:meth:`bamboo.codemap.calls.Calls.routes`)."
        ),
    )
    handed: list[RunHanded] = Field(default_factory=list, description="One per parameter the run's tests read.")
    ruled_out: bool = Field(
        default=False,
        description=(
            "Whether the constants the call's route hands (:meth:`bamboo.codemap.calls.Calls.route_constant`) rule "
            "the run's binding out (:func:`bamboo.codemap.pathcond.ruled_out_by`)."
        ),
    )


class RunStart(BaseModel):
    """Where a run starts: a logger bound with the mark every line printed through it carries.

    ``tmpLog = MsgWrapper(logger, f"<jediTaskID={taskSpec.jediTaskID}>")``
    starts one.  The lines printed through ``tmpLog`` until it is bound again
    are that run's, and the mark says which task they are about -- the key a
    reader picks one run's lines out of a log by.  The builders, and which
    argument each takes its mark from, are PanDA's logger factories
    (:data:`bamboo.codemap.panda.runs.BUILDERS`).  An object's run is a
    logger the class's ``__init__`` binds to ``self`` -- ``Watcher`` and
    ``AdderGen`` keep one per job -- and holds the lines of every method.
    """

    line: int = Field(description="The line of the statement that binds the logger.")
    at: str = Field(
        description=(
            "The function that statement is in: the owner itself, or the "
            "class's ``__init__`` for an object's run."
        )
    )
    logger: str = Field(description="The name bound: ``tmpLog``, ``self.logger``.")
    builder: str = Field(description="The factory called: ``LogWrapper``, ``MsgWrapper``, ``create_tagged_logger``, ``make_logger``.")
    mark: str = Field(
        default="",
        description=(
            "The argument the mark is made from, holes as ``{}``: "
            "``<jediTaskID={}>``, ``PandaID={}``.  Empty for none and for a "
            "time stamp."
        ),
    )
    key: list[RunKey] = Field(default_factory=list, description="One per hole of the mark, in order; a time stamp's one.")
    object: bool = Field(default=False, description="Whether it is an object's run, bound to ``self`` in ``__init__``.")
    path_condition: list[str] = Field(
        default_factory=list,
        description=(
            "The tests the binding statement runs under, outermost first (:func:`bamboo.codemap.pathcond.arm_condition`, "
            "a branch's own): the run starts only on ways passing them."
        ),
    )
    per_turn_of: int = Field(
        default=0,
        description=(
            "The header line of the innermost loop of the function holding the binding statement: the logger is "
            "bound anew each turn, so a mark's lines over many turns are as many runs, one turn's lines each.  "
            "``ContentsFeeder``'s ``<jediTaskID={} gshare={}>`` at 173 in the loop at 146: the same task's turns, "
            "hours apart, print under one mark.  A turn's ends are the loop's: :class:`FallOff` and "
            ":class:`TurnKeeps` with *loop* this line, :class:`LoopTarget` with *line* it.  0 outside a loop."
        ),
    )
    calls: list[RunCall] = Field(
        default_factory=list,
        description=(
            "Each route of calls into :attr:`at`, where *path_condition* reads one of its parameters; empty "
            "otherwise."
        ),
    )
    over: list[RunRef] = Field(
        default_factory=list,
        description=(
            "The runs of the logger the builder wraps (its logger argument), found back on every path as "
            ":attr:`PrintStatement.handed_runs` are: a line of this run carries that run's mark first, then this "
            "one's.  ``SetupperAtlasPlugin.run``'s ``LogWrapper(self.logger, \"<run>\")`` at 99 (pin s) wraps the "
            "``tmp_log`` ``Setupper.run`` binds at 79 and hands the plugin, so its lines carry 79's time stamp.  One "
            "level: a run of *over* says its own.  Empty for a wrapped module logger, and for a builder wrapping "
            "none (``create_tagged_logger``)."
        ),
    )
    over_open: bool = Field(
        default=False,
        description="A path back from the wrapped logger stops short of where it is made: a run it wraps may be "
        "missing from *over*.",
    )


class PrintSkip(BaseModel):
    """A print of a loop's turn not every way out of the turn passes, and the turn's jumps that skip it
    (:attr:`LoopPrints.skipped_by`)."""

    line: int = Field(..., description="The print's line.")
    jumps: list[int] = Field(
        default_factory=list,
        description=(
            "The turn's ``break`` / ``continue`` of this loop and ``return`` / ``raise`` in its body that a way from "
            "the turn's start reaches without passing the print.  A raise out of a statement (an exception) skips any "
            "print after it and is not listed."
        ),
    )


class LoopPrints(BaseModel):
    """One loop of a function whose turn holds prints of the function's own at the turn's level: which a turn prints
    at most once, which every turn, which unless it leaves early (:func:`bamboo.codemap.panda.mustprints.
    attach_loop_prints`).  ContentsFeeder.feed_contents_to_tasks' dataset loop at 241 (pin d): 'start loop for' at
    242 every turn, 'end loop' at 690 unless the turn leaves by a continue (248, 251, 321), the raise at 405 or a break
    (641, 646) -- so a pass printing each n times took none of those before 690 in any turn.  Prints in a callee are
    not read, nor a call made twice in a turn whose callee prints once."""

    line: int = Field(..., description="The loop's line.")
    once: list[int] = Field(
        default_factory=list,
        description=(
            "The print lines whose innermost loop is this one -- none in a loop inside it (a retry ``while`` is one), "
            "in its ``else`` or in a nested function: a turn prints each at most once."
        ),
    )
    every: list[int] = Field(
        default_factory=list,
        description=(
            "Of *once*, those every way from the turn's start out of the turn passes, any expression read as able to "
            "raise into a handler of the function.  A raise out of the function is not such a way: a pass that raised "
            "out in a turn may lack that turn's, so their count is the pass's turns, or one less where it raised."
        ),
    )
    unless_early: list[int] = Field(
        default_factory=list,
        description=(
            "Of *once*, not *every*, those every way off the end of the turn's body runs: each block from the print "
            "up to the body runs whole where it ends normally (the body, a ``with``'s, a ``finally``, a ``try``'s "
            "without handlers).  A turn leaving early -- by a jump in *skipped_by*, or an exception -- may skip one."
        ),
    )
    skipped_by: list[PrintSkip] = Field(
        default_factory=list, description="Each print of *once* not in *every*, with the jumps that skip it."
    )


class FunctionPrintsNode(BaseNode):
    """Every line one function can print, for every function in the corpus that prints.

    The querier lays these rows over a log region to say which code ran, and
    until this existed it got them by walking: ``trace.walk`` for each
    candidate function, keeping the skeleton's print rows and throwing the
    rest away.  In the querier's case A that was 210 of 293 seconds.  The rows
    themselves cost the build 8.7 seconds for all 1093 functions, and 27 of
    them sampled came out the same as the walk's field for field: nothing in
    a print row but the arms and the observed value depends on what was asked.

    **One node per function, every function that prints.**  ``LogSiteNode``
    stops at the owners the map names because no reader had asked for more;
    this one has a reader, and the functions it reads come from tracebacks,
    callers and movers as much as from the map.  Per function rather than per
    call because a function is what the reader asks for, all of it at once.

    ``count`` is what lets a reader trust an absence: a line that should be
    there and is not means the code did not pass it, which is only true when
    no call is missing.  The build checks it against the calls themselves
    (``prints-are-counted``).

    ``owner`` spells the nesting: ``file::Class.method``,
    ``file::function``, ``file::outer.inner``.  The bare name collides for
    seventeen of these functions -- ``datasetManager.py`` has seven named ``run``.

    ``log_files`` is where the rows land, so a reader knows which log to lay
    them over.  ``JobComplexModule.archiveJob`` writes ``start status=...``
    into ``panda-DBProxy.log`` or ``panda-JediDBProxy.log``, and the only
    files a reader had been given for it were its junction's
    ``observable_log_files`` -- its callers', the right answer to where a line
    saying the value was settled appears and the wrong one here.

    **Per statement, because the logger is.**  Each statement carries the files
    of the logger it is called on, and the function's list is their union.
    The module's own file was the first answer, and for 4,735 of the 5,159
    calls in modules that have one it is still the answer.  It is not for the
    rest.  ``TypicalWatchDogBase.pre_action`` prints all 30 of its lines
    through the ``tmpLog`` that ``WatchDog`` hands it, so they land in
    ``panda-WatchDog.log`` and in none of the three files its module's
    subclasses declare.  ``AtlasProdJobBroker.doBrokerage`` also writes into
    ``panda-AtlasProdTaskBroker.log`` whenever the task broker passes its own
    logger as ``glLog``.  One function can do both: ``pilot_api.acquire_jobs``
    prints 12 lines through ``_logger`` and 2 through ``pilot_logger``, and
    those two loggers are different files.  A wrong file is worse than none,
    because nothing found reads as "not printed".  So each statement also says
    how its files were found (``log_files_basis``).
    """

    node_type: NodeType = NodeType.FUNCTION_PRINTS
    map_id: str
    derived_from: str
    owner: str = Field(
        ...,
        description=(
            "``file::qualified.name``, the nesting spelled out; ``file::<module>`` for a module's own body, which "
            "prints with ``print()`` (``JediMaster.py``'s ``__main__`` block)."
        ),
    )
    cls: str = Field(
        default="",
        description=(
            "``file::Class`` for a method, as :attr:`TraceStep.cls` spells it; "
            "empty for a function no class holds directly."
        ),
    )
    function: str = Field(
        ..., description=f"The function's own name; {MODULE_BODY!r} for a module's body, anchored on the whole file."
    )
    count: int = Field(
        ..., description="How many logging calls and ``print()`` calls the function makes; one statement each."
    )
    statements: list[PrintStatement] = Field(default_factory=list)
    log_files: list[str] = Field(
        default_factory=list,
        description=(
            "Every file one of the function's statements lands in: the union "
            "of the statements' ``log_files``."
        ),
    )
    runs: list[RunStart] = Field(
        default_factory=list,
        description=(
            "The runs the function's lines can be in: each logger it binds by "
            "a factory, and its object's run -- see :class:`RunStart`."
        ),
    )
    loops: list[LoopPrints] = Field(
        default_factory=list,
        description="Each loop whose turn holds prints of the function's own at its level: :class:`LoopPrints`.",
    )
    anchor: Optional[Anchor] = None

    @staticmethod
    def make_name(map_id: str, owner: str) -> str:
        return f"{map_id}:{owner}"


#: How a statement takes the rows it locks (:attr:`LockedRun.lock`).  ``UPDATE``, ``DELETE`` and ``MERGE`` lock the
#: rows they change and ``SELECT ... FOR UPDATE`` the rows it picks; each waits while another transaction holds one
#: (``LOCK_WAIT``, ``WAIT n`` for at most n seconds), unless ``NOWAIT`` makes it fail at once (ORA-00054) or ``SKIP
#: LOCKED`` passes the rows another holds.  An ``INSERT`` or a plain ``SELECT`` takes none it waits for: ``""``.
LOCK_WAIT = "wait"
LOCK_NOWAIT = "nowait"
LOCK_SKIP_LOCKED = "skip locked"


class LockedRun(BaseModel):
    """One statement a function runs, the row locks it takes, and the transaction it holds them in.

    ``reactivatePendingTasks_JEDI`` begins a transaction at 4694, runs its select's rows one by one, each ``UPDATE``
    at 4729 locking the task's row, and commits at 4749 after the last row: a second pass over the same rows waits
    at its ``UPDATE`` until the first pass commits.
    """

    line: int = Field(description="The call running it (:attr:`bamboo.codemap.panda.sql.Execution.call`).")
    verb: str = Field(description="``select``, ``insert``, ``update``, ``delete`` or ``merge``.")
    tables: list[str] = Field(default_factory=list, description="The tables it locks rows of; empty where it locks none.")
    lock: str = Field(
        default="",
        description=f"``{LOCK_WAIT}``, ``{LOCK_NOWAIT}``, ``{LOCK_SKIP_LOCKED}``, or empty for none.",
    )
    seconds: Optional[int] = Field(default=None, description="``FOR UPDATE WAIT n``'s n: how long it waits at most.")
    begins: list[int] = Field(
        default_factory=list,
        description=(
            "The ``begin()`` calls of the function it can run after with no commit, rollback or other begin "
            "between; empty where the transaction is the caller's."
        ),
    )
    ends: list[int] = Field(
        default_factory=list,
        description=(
            "The commit and rollback calls of the function it can run before with no other between: its locks are "
            "held until one of them; empty where the caller ends the transaction."
        ),
    )


class FunctionTransactions(BaseModel):
    """A function's transactions: where it begins and ends them, and the statements it runs with their locks.

    For every function that begins, commits or rolls back a transaction, or runs a statement taking locks.
    """

    owner: str = Field(description="``file::Class.method``, as :attr:`ReachNode.owner` spells it.")
    begins: list[int] = Field(default_factory=list, description="The lines of its ``conn.begin()`` calls.")
    commits: list[int] = Field(default_factory=list, description="The lines of its commit calls (``_commit()``).")
    rollbacks: list[int] = Field(default_factory=list, description="The lines of its rollback calls (``_rollback()``).")
    runs: list[LockedRun] = Field(default_factory=list, description="Each statement it runs, in line order.")


class CallWay(BaseModel):
    """One line of a :class:`ReachCall` that runs under a test, and the tests.

    ``JobComplexModule.archiveJob`` calls ``propagateResultToJEDI`` at 1764 under ``if to_propagate:`` (1763): the
    line's *path_condition* is ``["to_propagate"]``, and which ways give the flag which value is the flag's test's
    record (:class:`GuardFrom` at ``test_line`` 1763), read beside it.
    """

    line: int = Field(description="One of :attr:`ReachCall.lines`.")
    path_condition: list[str] = Field(
        description=(
            "The tests the call's statement runs under, outermost first: the ``if`` statements holding it and what "
            "each early exit above it says (:func:`bamboo.codemap.pathcond.arm_condition`, a branch's own)."
        ),
    )


class ReachCall(BaseModel):
    """One way a function goes on into another: a call, or a function handed to one.

    ``for_classes`` and ``runs_as`` are what a method found by inheritance
    needs (:attr:`calls.Target.bound`).  ``self.runImpl()`` in
    ``WorkerThread.run`` is placed once for each class ``self`` can be there,
    and lands at ``JobGeneratorThread.runImpl`` only for a
    ``JobGeneratorThread``: that edge is ``for_classes`` = ``runs_as`` =
    ``[JobGeneratorThread]``.  A call that does not read ``self`` holds for
    every class (``for_classes`` empty), and a function entered with no class
    said (``runs_as`` empty) runs as each class its ``self`` can be.

    One row stands for every call of the function that goes the same way
    -- same :attr:`to`, :attr:`how`, classes and :attr:`thread` -- and
    :attr:`lines` holds each of their lines.  Where the closure can go
    does not depend on which of them ran, but a reader placing a call in
    the function's flow does: ``insertNewJob`` calls ``recordStatusChange``
    at 3615, inside a ``try``, and at 3620, on the other branch.
    """

    line: int = Field(
        ...,
        description=(
            "One of :attr:`lines`: the first call met reading the function "
            "depth first from its last statement back, so mostly the last in "
            "the source, not the first."
        ),
    )
    lines: list[int] = Field(
        default_factory=list,
        description=(
            "The line of every call going this way, in source order; :attr:`line` among them.  "
            "Empty in a dump built before they were recorded, where :attr:`line` is one of the calls only."
        ),
    )
    callee: str = Field(
        ...,
        description=(
            "The called or handed expression, as source, cut at 80 characters; for ``sent``, the route "
            "(``v1 job/kill``)."
        ),
    )
    to: str = Field(..., description="The :attr:`ReachNode.owner` it goes into.")
    how: str = Field(
        default="call",
        description=(
            "``call``; ``handed``, a function or method passed as an argument "
            "-- ``Thread(target=self.run)``, ``executor.submit(fn)`` -- taken "
            "as called; ``lambda``, a call in a lambda's body, taken as made "
            "by the function holding the lambda; ``setattr``, an attribute "
            "store running its object's ``__setattr__`` -- ``job.jobStatus = "
            "'closed'`` -- or ``setattr(x, name, v)``; ``sent``, a request the "
            "corpus's HTTP client sends, running the server's handler of its "
            "route (``Client.kill_jobs`` posting to ``job/kill`` runs "
            "``job_api.kill``) -- the client waits for the reply, so the "
            "handler runs within the sender's pass."
        ),
    )
    for_classes: list[str] = Field(
        default_factory=list,
        description="The classes ``self`` is, in this function, for which the call goes here; empty for every class.",
    )
    runs_as: list[str] = Field(
        default_factory=list,
        description="The classes ``self`` is in :attr:`to` when it is entered this way; empty for every class it can be.",
    )
    thread: bool = Field(
        default=False,
        description="``thr.start()`` running ``run`` on another thread or process (:attr:`calls.Placed.thread`).",
    )
    conditions: list[CallWay] = Field(
        default_factory=list,
        description=(
            "Each of :attr:`lines` that runs under a test, in line order, with the tests; a line not here runs under "
            "none.  Empty in a dump built before they were recorded."
        ),
    )


class ReachHole(BaseModel):
    """A call whose way on this reading cannot close: it may go somewhere no edge says.

    A reach answer with a hole in its closure and no write reached is no
    answer (``None``), not "reaches none" -- the hole may be the way to it.
    """

    line: int
    callee: str = Field(..., description="The called expression, as source, cut at 80 characters.")
    why: str
    for_classes: list[str] = Field(
        default_factory=list,
        description="As :attr:`ReachCall.for_classes`: the classes of ``self`` it is a hole for; empty for every class.",
    )


class HistoryCall(BaseModel):
    """A call of a history writer, and the values the row it writes can record.

    Read once per call: every :class:`HistoryPair` whose call can lead here
    names it in ``writes``.  ``values`` are the outcomes of the function's
    arms of ``subject`` whose write can reach the call; ``passed`` is a way
    to the call on which no such arm writes, so the row can record the value
    the object came in with or was given elsewhere.  ``TASKS_STATUSLOG``
    copies the task row's status as it stands (``INSERT ... SELECT``), and a
    task arm written by SQL has the line of the statement that decides it,
    not of the execute: there the values are as near as the arms' lines are.
    """

    line: int = Field(description="The call's line.")
    subject: str = Field(description="The subject whose history the writer records: ``JobSpec.jobStatus``.")
    values: list[str] = Field(default_factory=list, description="The outcomes of the arms that reach the call, sorted.")
    passed: bool = Field(default=False, description="Whether a way to the call passes no arm of the subject.")
    hole: str = Field(default="", description="Why ``values`` is not read; empty where it is.")


#: How :class:`PathBinding` ties a name to a path: ``x = p`` (or ``self.f = p``), ``for x in p``,
#: ``x.append(p)``, ``x = f(...)`` and ``return p``.  A label of the statement: what the binding means is
#: in its name and path, which say where each holds the object.
BIND_ALIAS = "alias"
BIND_ELEMENT = "element"
BIND_FILL = "fill"
BIND_RESULT = "result"
BIND_RETURN = "return"


class PathAssign(BaseModel):
    """An attribute assigned on an object a function names by a path -- read by :mod:`bamboo.codemap.objects`.

    A path is a name of the function -- a parameter, ``self`` or a local --
    then attributes and subscripts: ``[]`` for an element at a position not
    known, ``[i]`` for a tuple's i-th, ``['k']`` for the value under a
    literal key: ``self.job``, ``jobs[]``, ``varMap[':PandaID']``.  What a
    call returns where no name takes it is named by the call,
    ``<result@line:col>``.
    Only an attribute some spec declares a column of is kept (``attrs``),
    and a write whose name is computed -- ``setattr(job, name, v)``, a
    spec's own ``pack`` -- carries the role :mod:`bamboo.codemap.panda.specwrites`
    gives it.
    """

    line: int
    path: str = Field(description="The object assigned on, in this function's names.")
    attrs: list[str] = Field(description="The attributes it can set; ``*`` for any the class declares.")
    how: str = Field(
        description=(
            "``=`` or ``+=``; for a computed name the specwrites role -- ``row_read`` sets the row's own "
            "values, ``construct`` a new object's first ones."
        )
    )


class PathBinding(BaseModel):
    """A name of a function that holds what a path holds: ``name`` holds, where it says, what ``path`` holds where it says.

    ``updated = [job]`` is ``updated[]`` holding ``job``; ``for job in jobs``
    is ``job`` holding ``jobs[]``; ``status, job = f()`` is ``job`` holding
    what is at ``[1]`` of what ``f`` returns.
    """

    line: int
    name: str = Field(
        description=(
            "The name bound, and where in it: a local, or a path written to (``self.job`` in ``self.job = job``); "
            "``<return>`` for what the function returns."
        )
    )
    path: str = Field(
        description=(
            "The path it holds; for :data:`BIND_RESULT` where in what the call returns: empty for all of it, "
            "``[1]``, ``[]``, ``.job``."
        )
    )
    how: str = Field(
        description=(
            ":data:`BIND_ALIAS` -- an assignment; :data:`BIND_ELEMENT` -- a loop over path; :data:`BIND_FILL` -- "
            "the statement puts path into name (a literal, ``append``); :data:`BIND_RESULT` -- name is what the "
            "call at the line returns; :data:`BIND_RETURN` -- the function returns path."
        )
    )
    to: list[str] = Field(
        default_factory=list,
        description=(
            "For :data:`BIND_RESULT`: the :attr:`ReachNode.owner` of each function the call lands in; empty for "
            "one outside the corpus."
        ),
    )
    #: While the build reads it: for an alias a pack ties (``O.K`` from a select's rows,
    #: :meth:`bamboo.codemap.panda.objects._Values.row_keys`), the lines of the select runs whose rows it reads.
    #: Not dumped.
    _selects: tuple[int, ...] = PrivateAttr(default=())


class CallBinding(BaseModel):
    """A path a call hands on, and the parameter of the function it lands in that takes it."""

    line: int
    to: str = Field(description="The :attr:`ReachNode.owner` the call lands in; empty where it is a hole.")
    parameter: str = Field(
        description="``self`` for the receiver; empty where the call does not say which parameter takes it (``*args``)."
    )
    path: str
    at: str = Field(
        default="",
        description=(
            "Where in what the parameter takes the path is: empty for all of it; ``[]`` for an element of a list "
            "handed, ``['jediTaskID']`` for a dict's value."
        ),
    )
    why: str = Field(default="", description="Why a hole is one, where :attr:`ReachNode.holes` does not say.")


#: The column of a key a loop over a mapping names by the mapping's key: ``WHERE {k}=:cr_{k}`` for each ``k`` of
#: ``criteria``, its value ``criteria[k]``.  Its :attr:`WrittenValue.path` is the mapping's element, ``criteria[]``:
#: the row is named, for each key the mapping holds, by the column of that name.
MAP_KEY = "[]"


class WrittenValue(BaseModel):
    """Where one column a statement writes takes its value from, or one key it picks its row by."""

    column: str = Field(description="The column; for a key, :data:`MAP_KEY` where the column is a mapping's key.")
    path: str = Field(
        default="",
        description="The value as a path of the function -- ``job.jobStatus``, ``pandaID`` -- where it is one.",
    )
    value: str = Field(
        default="",
        description="Otherwise the value as the code or the statement spells it: ``literal:'failed'``, ``expression:CURRENT_DATE``.",
    )
    why: str = Field(default="", description="Why neither is read; empty where one is.")
    keyed: str = Field(
        default="",
        description=(
            "For a key a term built in a loop over a mapping's keys names the row by, read for one key the mapping "
            "holds through the corpus's calls (:attr:`KeyFrom.keyed`): the mapping as the function spells it -- "
            "*column* ``jediTaskID`` at *path* ``criteria['jediTaskID']`` of ``updateTask_JEDI``'s *criteria*.  A run "
            "has the key only where its caller's mapping holds it.  Empty otherwise; a mapping whose keys are not "
            "read keeps :data:`MAP_KEY`."
        ),
    )


class DbWrite(BaseModel):
    """A statement a function runs that writes rows: the columns it writes from what, and the row it picks.

    The record :func:`bamboo.codemap.objects.may_change` reads beside the
    objects': a write takes its values from an object the function holds --
    the whole row of one (``job.valuesMap()``), its changed attributes
    (``onlyChanged=True``), one attribute bound by name -- or from another
    value, and lands on the row its keys name.
    """

    lines: list[int] = Field(
        description=(
            "The lines of the calls that run it with these values and keys: a statement run from two places"
            " with other ones is two writes."
        )
    )
    table: str
    kind: str = Field(description="``insert`` or ``update``.")
    columns: list[WrittenValue] = Field(default_factory=list, description="Each column it writes by name, a bind read once per value.")
    whole: str = Field(
        default="",
        description="The path whose ``valuesMap()`` is the bind map: every column of the row comes from that object.",
    )
    changed: bool = Field(default=False, description="The map holds only the attributes changed since the object was read.")
    unread: bool = Field(
        default=False, description="It names columns at run time that are not read: which of the row's columns it writes is not known."
    )
    keys: list[WrittenValue] = Field(
        default_factory=list, description="The ``WHERE`` terms that name its row: ``PandaID=:PandaID``."
    )
    new_row: bool = Field(
        default=False, description="An ``INSERT`` whose row is new: its key comes from a sequence (``useSeq=True``)."
    )


#: The lines :class:`ClearedLines` reads a function's entry and its normal exit as.
ENTRY_LINE = 0
EXIT_LINE = -1


class LoopLines(BaseModel):
    """A loop of a function whose body holds lines of its record: the line of its header and its body's first and last."""

    line: int
    start: int
    end: int
    again: bool = Field(default=False, description="A ``while``: its test runs again after each pass of its body.")


class LineStart(BaseModel):
    """A line of the record whose statement starts on another: a call on the second line of a statement."""

    line: int
    start: int


class LinesApart(BaseModel):
    """A line of a function and lines of others the order of its lines says it can run before, and it cannot."""

    line: int
    lines: list[int]


class Renewed(BaseModel):
    """A name a loop binds to another object between a line and a later pass's line, on every way.

    Another object: an element of what the loop or a ``with`` holds, a
    call's result, a literal, or a path rooted at a name the loop binds so
    -- ``TaskRefinerThread.runImpl`` binds ``impl`` to a new refiner for each
    task, and ``tmpTaskSpec`` to its ``impl.taskSpec``; ``job = self.job``
    gives ``job`` the object every pass holds.  A way from a line to a line
    of a later pass goes round the loop's top, so every way passes such a
    binding where every way from the first line to the top does
    (:attr:`after`) or every way from the top to the second does
    (:attr:`before`).
    """

    loop: int = Field(description="The :attr:`LoopLines.line` of the loop.")
    name: str = Field(description="The name, without its version: ``impl`` of ``impl@166``.")
    after: list[int] = Field(default_factory=list)
    before: list[int] = Field(default_factory=list)


class LineOrder(BaseModel):
    """Which lines of a function's assignments, writes and calls can run before which: :attr:`ReachNode.order`.

    Before on one run: on one pass, by a way through the function with no
    jump away from the second line (``continue``, ``return``, ``break``) and
    no test parting the two (:func:`bamboo.codemap.pathcond.parted`);
    or on a later pass of a loop holding both, by a way round it whose
    passes no test parts.  Most of it the lines' order says, and only the
    rest is here.  A line can run before another on one pass where its
    statement starts no later; one starting later can run before it only on
    a later pass of a loop holding both, or before a ``while``'s test on its
    next pass.  :attr:`apart`, :attr:`rounds` and :attr:`before` are the
    pairs where that is not so: ``retryJob`` writes the job back at 4146 under ``if not
    getNewPandaID`` and sets its ``parentID`` at 4171 in the ``else`` (4171
    apart from 4146); ``TaskRefinerThread.runImpl`` updates the task at 226
    and goes on to the next task, so its register at 597 follows only on a
    later pass (226 round to 597).
    """

    loops: list[LoopLines] = Field(default_factory=list)
    starts: list[LineStart] = Field(default_factory=list)
    apart: list[LinesApart] = Field(
        default_factory=list, description="The lines it cannot run before on one run, although their order says it can."
    )
    rounds: list[LinesApart] = Field(
        default_factory=list,
        description="The lines it runs before only on a later pass of a loop holding both, although it starts no later.",
    )
    before: list[LinesApart] = Field(
        default_factory=list,
        description="The lines it can run before on one pass, although their order says it cannot (none expected).",
    )
    renewed: list[Renewed] = Field(default_factory=list)


class ClearedLines(BaseModel):
    """Lines of a function every way between which passes a reset of what changed on an object.

    A spec's changed attributes are what ``bindUpdateChangesExpression`` and
    ``valuesMap(onlyChanged=True)`` write, and ``resetChangedAttr`` /
    ``resetChangedList`` take them back out.  ``registerTaskInOneShot_JEDI``
    resets ``jediTaskID`` on ``taskSpec`` at 5800, before its ``UPDATE`` at
    5832: every way from its entry to 5832 passes it.  A call of a function
    that resets what it is handed on every way to its normal exit is a reset
    where it is called (``resetRefinedAttrs``).
    """

    path: str = Field(description="The object reset, as a path of the function.")
    columns: list[str] = Field(
        description="The attributes reset, each by these resets; ``*`` for all of them (``resetChangedList``)."
    )
    line: int = Field(description=f"Where the change was made: a line, or {ENTRY_LINE} for before the function was entered.")
    lines: list[int] = Field(description=f"Each line, or {EXIT_LINE} for its normal exit, every way to which from :attr:`line` passes the reset.")


class OverwrittenLines(BaseModel):
    """Lines of a function every way between which passes another assignment of a column on an object.

    ``updateWorkers`` sets the worker's attributes from what the harvester sent
    at 860 (``setattr(worker_spec, key, val)``) and ``worker_spec.lastUpdate``
    at 861, before its ``INSERT`` or ``UPDATE``: what 860 gave ``lastUpdate``
    is not what either writes.  An overwrite is ``path.column = value``: one
    column, assigned, on a path naming one object (no ``[]``).
    """

    path: str = Field(description="The object assigned on, as a path of the function.")
    columns: list[str] = Field(
        description="The attributes assigned, each by these overwrites."
    )
    line: int = Field(
        description=(
            f"Where the change was made: a line, or {ENTRY_LINE} for before the "
            "function was entered."
        )
    )
    lines: list[int] = Field(
        description=(
            f"Each line, or {EXIT_LINE} for its normal exit, every way to which from "
            ":attr:`line` passes an overwrite."
        )
    )


class ReachNode(BaseNode):
    """Where one function can go on to, for every function in the corpus: the record ``reach`` is answered from.

    The question is bamboo-8f's (10-14): does a function that moves a
    subject off a value reach, through calls and hand-offs, a write that
    moves it off again.  Its answer is a closure over every function below
    the one asked, and the facts per function do not depend on the subject
    or the value -- only where the closure ends does, and the junctions say
    that.  So the facts are recorded once per build and the question is
    answered from the record (:func:`bamboo.codemap.reach.reach`), not by
    placing every call again for each of the hundreds of movers one run asks
    about.

    Every call the function makes is one of four things.  It goes on into a
    function of the corpus (:attr:`calls`); it is the database
    (:attr:`database` -- a statement the map reads, or the driver -- whose
    writes are read where it runs, so the closure goes no further); it is
    closed by a rule (outside the corpus, a builtin's method) and counted in
    :attr:`settled` where the rule is an assumption a reader must be able
    to name; or it is a :attr:`holes` entry.  A call recorded nowhere was
    closed by one of the premises every answer shares
    (:data:`bamboo.codemap.reach.PREMISES`).

    ``owner`` spells the nesting as :attr:`FunctionPrintsNode.owner` does,
    and a second definition of one name in a file -- a property's setter
    beside its getter -- is told apart by ``#2``.
    """

    node_type: NodeType = NodeType.REACH
    map_id: str
    derived_from: str
    owner: str = Field(..., description="``file::qualified.name``, ``#n`` after a repeated one.")
    named_as: str = Field(
        default="",
        description=(
            "The owner the other records name the function by (:func:`bamboo.codemap.calls.def_name`): "
            "``file::name`` where its module defines one function of that name, an ``@overload`` stub not counted, "
            "else *owner* (``datasetManager.py::main.FinisherThr.run``).  A reader keyed on the definition finds it "
            "by its file and its ``def`` line, *anchor*'s ``line_start``."
        ),
    )
    cls: str = Field(default="", description="``file::Class`` holding the method; empty for a function.")
    function: str = Field(..., description="The function's own name.")
    classes: list[str] = Field(
        default_factory=list,
        description=(
            "Every class ``self`` can be here: the class and each of its "
            "subclasses in the corpus (:meth:`calls.Calls.objects_of`).  "
            "Empty for a function."
        ),
    )
    calls: list[ReachCall] = Field(default_factory=list)
    database: list[int] = Field(
        default_factory=list,
        description="The lines of the calls that are the database: a statement the map reads at that call, or the driver.",
    )
    runs_stored: list[int] = Field(
        default_factory=list,
        description=(
            "Of *database*, the lines of the runner calls that run what the function's callees stored to run later "
            "(:data:`bamboo.codemap.panda.objects.RUNS_DEFERRED`): bulk_insert_new_jobs' 3732, which runs each "
            "``insertNewJob``'s ``extracted_sqls`` -- not 3679, which runs a statement of its own.  Empty elsewhere."
        ),
    )
    stored_run_by: list[str] = Field(
        default_factory=list,
        description=(
            "The runner calls that run what this function stores to run later, as ``<owner>:<line>`` of their rows' "
            "*runs_stored*: where the statement such a call runs reaches this function's put "
            "(:data:`bamboo.codemap.panda.objects.RUNS_DEFERRED`).  ``insertNewJob``'s and "
            "``record_job_status_change``'s (handed ``extracted_sqls`` by ``insertNewJob``) name "
            "``.../job_complex_module.py::JobComplexModule.bulk_insert_new_jobs:3732``.  Empty elsewhere."
        ),
    )
    holes: list[ReachHole] = Field(default_factory=list)
    settled: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "How many calls each assumption closed here, by its name in "
            ":data:`bamboo.codemap.reach.ASSUMPTIONS`.  An answer lists the "
            "ones its closure relied on, so a reader dropping a mover can "
            "say what that rests on."
        ),
    )
    history: list[HistoryCall] = Field(
        default_factory=list,
        description=(
            "The calls it makes of a function that writes a history row, each "
            "with the values the row can record -- see "
            ":mod:`bamboo.codemap.panda.runs`.  Not where the closure goes: "
            "the calls are in :attr:`calls` too."
        ),
    )
    assigns: list[PathAssign] = Field(
        default_factory=list,
        description="The columns it assigns on an object it names by a path (:mod:`bamboo.codemap.objects`).",
    )
    bindings: list[PathBinding] = Field(
        default_factory=list, description="Its names that hold what a path holds."
    )
    call_bindings: list[CallBinding] = Field(
        default_factory=list,
        description=(
            "The paths its calls hand on, receivers included, and the parameter each lands in.  "
            "A call into code outside the corpus is not here: that code assigns no attribute of what it is handed "
            "(:data:`bamboo.codemap.objects.PREMISES`)."
        ),
    )
    writes: list[DbWrite] = Field(
        default_factory=list,
        description="The statements it runs that write rows, with where each value and key comes from.",
    )
    order: Optional[LineOrder] = Field(
        default=None,
        description=(
            "Which lines of its assignments, writes and calls can run before which: read by "
            ":func:`bamboo.codemap.objects.may_change`, an assignment changes a row at a write only before it.  "
            "None for a function with fewer than two."
        ),
    )
    cleared: list[ClearedLines] = Field(
        default_factory=list,
        description="The lines every way between which passes a reset of an object's changed attributes.",
    )
    overwritten: list[OverwrittenLines] = Field(
        default_factory=list,
        description="The lines every way between which passes another assignment of a column on an object.",
    )
    anchor: Optional[Anchor] = None

    @staticmethod
    def make_name(map_id: str, owner: str) -> str:
        return f"{map_id}:{owner}"


class ReachWrite(BaseModel):
    """A function in the closure holding arms the question is about, and how it is reached."""

    function: str = Field(..., description="The :attr:`ReachNode.owner`.")
    arms: list[str] = Field(default_factory=list, description="``outcome@line`` of each arm.")
    chain: list[str] = Field(
        default_factory=list,
        description=(
            "``file:line`` of each call from the start to it, the first call first; empty for the start itself.  "
            "A hop's line is its :attr:`ReachCall.line`; the other calls going that way are in :attr:`ReachCall.lines`."
        ),
    )


class Reach(BaseModel):
    """What :func:`bamboo.codemap.reach.reach` answers for one start.

    Computed at use time from :class:`ReachNode` rows; not stored.

    ``writes`` is ``None`` where no write was reached and the closure has a
    hole -- the answer is not known -- and ``[]`` where no write was reached
    and there is no hole.  Those two must not be read alike: only ``[]``
    says the start cannot move the subject, and it says so under the
    premises every answer shares and the :attr:`assumptions` listed.
    """

    writes: Optional[list[ReachWrite]] = None
    holes: list[str] = Field(
        default_factory=list,
        description="``owner:line callee -- why`` for each hole in the closure, but those :attr:`closed` lists.",
    )
    closed: list[str] = Field(
        default_factory=list,
        description=(
            "``owner:line callee -- why`` of each hole closed by its call's name (``closed_by_name``): no function "
            "of the corpus of that name, nor anything it reaches, writes the destination.  Only where no write is "
            "reached."
        ),
    )
    assumptions: dict[str, int] = Field(
        default_factory=dict,
        description="Each assumption the closure relied on, with how many calls it closed there.",
    )
    closure: int = Field(default=0, description="How many functions the closure holds, the start included.")


class StepCall(BaseModel):
    """How one call in a :class:`TraceStep`'s value makes its value, read as a :class:`Runnable` reads a call.

    *what* is the builtin's name, the library function's spelling, the definitions of the corpus the call lands at,
    or why it is not placed.  *terminal* is the ``STOP_*`` category the call is by itself -- the database's, the
    configuration's, another system's, the clock's -- which the step's own ``terminal`` names only for the outermost.
    """

    call: str = Field(..., description="The call, as source.")
    made: str = Field(..., description="One of the CALL_* kinds.")
    what: str = Field(default="")
    terminal: str = Field(default="", description="The STOP_* category the call is by itself, else empty.")


class TraceStep(BaseModel):
    """One thing the source says about why an arm ran with the value it did.

    Computed at use time from the tree, not stored in the map.  The analysis
    is the same one the build already does -- reaching definitions and
    dominating guards -- and the cadence is the whole difference: storing it
    forces one condition string per branch, and that is what made the eager
    version need a loop rule, a length cap and a recursion rule before it
    could be written down at all.  A use-time answer may be a *set*, so none
    of those constraints arise; four sites setting one flag are four steps
    because four of them are the answer.

    ``guards`` is what the path condition says and ``unseen`` is what it
    cannot: only ``ast.If`` contributes to a path condition, so a step inside
    a handler, a loop or a ``try`` body carries an empty ``guards`` and is not
    unconditional.  86% of the map's arms have at least one of those on the
    way to them, which is why the two are separate fields rather than one
    list -- a reader that cannot tell them apart reads silence as certainty.

    ``value`` is the right-hand side alone, so ``operator`` carries the rest
    of the assignment: printing ``timeOutVal = 60`` for ``timeOutVal *= 60``
    states a value the line never produced.  A reader that joins the two gets
    the statement back.
    """

    kind: str = Field(..., description="One of the TRACE_* kinds.")
    name: str = Field(default="", description="The name this step explains.")
    owner: str = Field(default="", description="module::function the site is in.")
    cls: str = Field(
        default="",
        description=(
            "``file::Class`` whose method holds the step's statement; empty at "
            "module level or where the walk cannot tell.  ``owner`` names the "
            "function alone, and one file can define a method of that name in "
            "several classes -- ``TaskBroker.py``'s three ``__init__`` -- so a "
            "reader keeping the bindings of ``self.<field>`` that belong to one "
            "object asks this, with the class's bases, and not ``owner``."
        ),
    )
    file: str = Field(default="")
    line: int = Field(default=0)
    value: str = Field(default="", description="The expression, as source.")
    operator: str = Field(
        default="=",
        description="How the value reaches the name: '=', or '+=' and friends.",
    )
    guards: list[str] = Field(
        default_factory=list, description="The path condition of this site."
    )
    unseen: list[str] = Field(
        default_factory=list,
        description="What constrains reaching it that the path condition omits.",
    )
    reads: list[str] = Field(
        default_factory=list, description="Names this step's value depends on."
    )
    terminal: str = Field(
        default="",
        description="Empty while the walk continues, else one of the STOP_* categories.",
    )
    detail: str = Field(default="", description="Which interface, key or caller.")
    depth: int = Field(default=0, description="Hops from the arm.")
    role: str = Field(
        default="",
        description=(
            "``iteration`` for a step that says which row or file a loop was "
            "on -- the element and what it was drawn from -- rather than how a "
            "value the guard reads was derived.  A reader comparing two "
            "guards' derivations leaves these out, or the loop's own rows read "
            "as a difference between them."
        ),
    )
    printed: list[str] = Field(
        default_factory=list,
        description=(
            "Patterns of the lines the same block prints, where the step is a "
            "place something was set: which of thirteen ``set_fatal()`` calls "
            "ran is told by what printed beside it."
        ),
    )
    open: str = Field(
        default="",
        description=(
            "On a ``return`` step: why some call that entered this function was "
            "placed open -- here, and possibly somewhere this reading cannot "
            "name, such as wherever ``JediTaskBufferInterface`` forwards a "
            "call -- so the value may instead come from a function the walk "
            "did not enter.  Said of the function, not of one call: every "
            "return step of it carries it, whichever call the walk came in by.  "
            "On a ``handover`` step from a call into the function -- a "
            "parameter's caller, or a call of the setter that sets the field -- "
            "why that call was placed open: it may land elsewhere, and then it "
            "is not the call that handed the value.  "
            "Empty where every call that entered it was placed closed."
        ),
    )
    calls: list[StepCall] = Field(
        default_factory=list,
        description=(
            "Each call in ``value``, outermost first, and how it makes its "
            "value.  A step whose calls are each made of what they are "
            "handed, or are a terminal, holds a value made of its ``reads`` "
            "and those terminals alone: ``naive_utcnow() - "
            "datetime.timedelta(minutes=self.sleepTime)`` is the clock less a "
            "span of ``self.sleepTime``.  A call of the corpus is made in its "
            "body, where the walk's ``return`` steps of it say what it gives.  "
            "``reads`` names a callable the value calls (``naive_utcnow``, "
            "``datetime``) as it names any other: these say which are called."
        ),
    )


class StatementExit(BaseModel):
    """One way a row this statement asked for stops being followed, and what it says.

    The map stores the coordinate; this is the reading of it.  Two of them
    answer different questions and the reader has to be told which they are
    looking at: a ``continue`` in the loop over the rows means the row *came
    back* and was passed over, so the query is fine and the handling is the
    thing to read; ``no_rows`` means nothing came back at all, which sends
    them to the statement's ``conditions`` instead.

    ``skeleton`` is what the block prints on the way out -- the line to grep
    the log for.  **Empty is the finding**, not a gap: six of the corpus's
    fourteen no-rows exits print nothing at all, and a row that vanishes in
    silence is precisely the case a reader cannot resolve from a log and has
    been asking the map about.
    """

    kind: str = Field(
        description=(
            "``continue`` | ``break`` | ``return`` | ``raise`` | ``except`` | ``fall`` -- the last an ``if`` whose "
            "other way does not hand the row on (:class:`RowFall`); its *line* is the ``if``'s."
        )
    )
    line: int = Field(default=0, description="Where the exit is taken.")
    writes: list[str] = Field(
        default_factory=list,
        description="A ``fall``'s :attr:`RowFall.writes`: the arms written on the way that does not hand the row on.",
    )
    no_rows: bool = Field(
        default=False,
        description=(
            "True when the exit is guarded by a test on the result rather "
            "than taken inside the loop over the rows -- nothing came back."
        ),
    )
    decided_at: int = Field(
        default=0, description="The line of the ``if`` or ``except`` that decides it."
    )
    skeleton: list[SkeletonLine] = Field(
        default_factory=list,
        description="What the block holding this exit prints; empty means it is silent.",
    )
    trace: list[TraceStep] = Field(
        default_factory=list,
        description=(
            "Why the exit fired, walked from the line that decides it -- the "
            "answer to 'the row came back and was dropped, by what?'"
        ),
    )
    trace_note: str = Field(default="", description="Why the walk is short, where it is.")


#: The kinds of :class:`ReaderGap`.  A statement of the function: read in no
#: node, handed in by the caller, or read only in part.  The whole function, not
#: read from the answer's tree: outside it, unreadable there, or another blob
#: than the map read.  In this order a reader is told them.
GAP_UNNODED = "unnoded"
GAP_HANDED_IN = "handed_in"
GAP_PARTIAL = "partial"
GAP_OUTSIDE = "outside"
GAP_UNREADABLE = "unreadable"
GAP_OTHER_TREE = "other_tree"
GAP_KINDS = (GAP_UNNODED, GAP_HANDED_IN, GAP_PARTIAL, GAP_OUTSIDE, GAP_UNREADABLE, GAP_OTHER_TREE)


class ReaderGap(BaseModel):
    """One statement of a mover the map could not read on these rows -- or, with no line, the whole function.

    A record, not a sentence: the kind of gap, where it is, and what the
    build's reading said there; the text a reader prints is made from it when
    read (:func:`bamboo.codemap.strategy.gap_texts`).  One per statement, so a
    function with a statement read in no node and another read in part says
    both: a sentence per function named the first and hid the second.
    """

    kind: str = Field(description="One of :data:`GAP_KINDS`.")
    file: str = ""
    line: Optional[int] = Field(
        default=None,
        description="The line the statement runs on; none where the whole function was not read.",
    )
    verbs: list[tuple[str, str]] = Field(
        default_factory=list,
        description="``(verb, table)`` of what runs on the line; empty where no text of it was read.",
    )
    stops: list[tuple[str, str]] = Field(
        default_factory=list,
        description="``(reason, detail)`` of each place the build's reading stopped on the line.",
    )
    unresolved: list[str] = Field(
        default_factory=list,
        description="What the read site on the line could not read (:attr:`ReadSiteNode.unresolved`).",
    )

    @computed_field  # type: ignore[prop-decorator]  # pydantic's spelling; mypy reads no decorator above a property
    @property
    def hides_where(self) -> bool:
        """Whether the gap can hide where the rows go.

        Nothing of the statement, or of the function, was read, so its rows'
        way on is not either.  A statement read in part keeps its way read and
        hides only which rows it takes: a term of its ``WHERE`` (an ``IN`` list
        of binds named by an interpolation, a path into a JSON column).
        """
        return self.kind != GAP_PARTIAL


class GuardReading(BaseModel):
    """One function whose write requires the observed value of the row it lands on.

    The other half of "what moves this row on".  :class:`StatementReading` is
    the half the map always answered with -- a query whose ``WHERE`` selects
    the value -- and it cannot see a write that picks its rows some other way
    and only *requires* the value: ``getJobs`` moves every ``activated`` job
    the pilot is sent, and its ``SELECT`` is one the map could not read, so the
    answer for ``activated`` never named it although its ``UPDATE`` said
    ``jobStatus=activated`` in plain text.

    Per function rather than per junction: one ``UPDATE`` is several junctions
    -- a status, a time, a counter -- and each carries the same guard.
    """

    owner: str
    file: str = Field(default="", description="Where the write is.")
    writes: list[str] = Field(
        default_factory=list,
        description=(
            "The subjects the guarded write settles, the asked subject first "
            "when it is one of them."
        ),
    )
    lines: list[int] = Field(
        default_factory=list,
        description="Where the guarded branches are decided, in source order.",
    )
    outcomes: list[str] = Field(
        default_factory=list,
        description=(
            "What those branches move the asked subject to -- where the row "
            "goes next.  Empty when the guard rides on a write of another "
            "subject only."
        ),
    )
    guards: list[str] = Field(
        default_factory=list,
        description="The row preconditions, as the map stores them, that require the value.",
    )
    log_files: list[str] = Field(default_factory=list)
    also_selects: bool = Field(
        default=False,
        description=(
            "Whether a query of this function selects the value too, so it is "
            "listed on both halves of the answer."
        ),
    )
    gaps: list[ReaderGap] = Field(
        default_factory=list,
        description=(
            "Where the map could not read this function's statements on these "
            "rows, as ``movers-of-a-value-agree`` judges it, a :class:`ReaderGap` "
            "per statement (said as ``@2391 sql_where_clause, sorting_sql -- "
            "<why>`` by :func:`bamboo.codemap.strategy.gap_texts`).  ``getJobs`` "
            "is on this half because its ``SELECT`` is one the map could not "
            "read, and without this the answer named it and did not say so.  "
            "Filled at use time from the source, like the traces -- see "
            ":func:`bamboo.codemap.strategy.attach_mover_gaps`."
        ),
    )


class StatementReading(BaseModel):
    """One statement a reader runs, what else it asks of a row, and its stretch.

    The read side's counterpart to :class:`Reading`, and per statement rather
    than per function for the reason the read site node exists: ``copyArchive.py
    ::main`` asks for ``jobStatus='holding'`` three times with three different
    time limits, and one answer for the function is the wrong number of
    answers.

    Carries its own trace and skeleton rather than borrowing the function's.
    A reading walks the arms of a junction and is scoped to the whole
    function, which is right there -- the junction owns it.  A statement owns
    only ``region``, and handed the function it answers three questions with
    the same 251 rows.
    """

    owner: str
    file: str = Field(default="", description="Where the statement is.")
    blob_sha: str = Field(
        default="", description="Hash of the file the map read it from."
    )
    line: int = Field(default=0, description="The line the statement runs on.")
    selects: list[str] = Field(
        default_factory=list, description="``subject=value`` this statement asks rows by."
    )
    keys: list[str] = Field(
        default_factory=list,
        description=(
            "Subjects the statement asks rows by with a value chosen at run "
            "time -- :attr:`ReadSiteNode.keys`.  Carried because a statement "
            "asking by these alone printed an empty ``asks on``, which reads "
            "as a query that filters on nothing."
        ),
    )
    excludes: list[str] = Field(
        default_factory=list,
        description="``subject=value`` the statement asks rows *not* to hold -- :attr:`ReadSiteNode.excludes`.",
    )
    refuses: list[str] = Field(
        default_factory=list,
        description="``subject=value`` no row the statement returns holds -- :attr:`ReadSiteNode.refuses`.",
    )
    restricts: list[str] = Field(
        default_factory=list,
        description=(
            "``subject=value``, per subject the values every row the statement "
            "returns holds one of -- :attr:`ReadSiteNode.restricts`."
        ),
    )
    consults: list[str] = Field(
        default_factory=list,
        description=(
            "``subject=value`` a subquery of the statement checks rows by -- "
            ":attr:`ReadSiteNode.consults`."
        ),
    )
    tables: list[str] = Field(
        default_factory=list,
        description="The tables the statement reads -- :attr:`ReadSiteNode.tables`.",
    )
    order_by: list[str] = Field(
        default_factory=list,
        description=(
            "The ``ORDER BY`` clauses it can be built with -- "
            ":attr:`ReadSiteNode.order_by`.  With ``limits``, why a row that "
            "passes the ``WHERE`` can still not come back."
        ),
    )
    condition_trees: list[ConditionReading] = Field(
        default_factory=list,
        description="Each conditions entry as a tree -- :attr:`ReadSiteNode.condition_trees`.",
    )
    printed_by: list[PrintedBy] = Field(
        default_factory=list,
        description="The prints of the statement's text and map -- :attr:`ReadSiteNode.printed_by`.",
    )
    order_holes: list[OrderHole] = Field(
        default_factory=list,
        description="Each blanked order item and what builds it -- :attr:`ReadSiteNode.order_holes`.",
    )
    added_under: Optional[list[AddedTerm]] = Field(
        default=None,
        description=(
            "The terms some builds of the statement do not hold, with the tests "
            "that add them -- :attr:`ReadSiteNode.added_under`.  ``None`` where the "
            "map did not compute it, which is not the same answer as ``[]``."
        ),
    )
    limits: list[str] = Field(
        default_factory=list,
        description="How many rows come back at most -- :attr:`ReadSiteNode.limits`.",
    )
    call_readings: list[CallReading] = Field(
        default_factory=list,
        description="What the statement reads on each route of calls -- :attr:`ReadSiteNode.call_readings`.",
    )
    callers_complete: bool = Field(default=False, description=":attr:`ReadSiteNode.callers_complete`.")
    callers_stop: list[str] = Field(default_factory=list, description=":attr:`ReadSiteNode.callers_stop`.")
    conditions: list[str] = Field(
        default_factory=list,
        description=(
            "What else the ``WHERE`` requires, read as a conjunction -- the "
            "answer to a row that holds the value and never came back."
        ),
    )
    unresolved: list[str] = Field(
        default_factory=list,
        description=(
            "``<expression> -- <reason>`` for the parts of this statement the "
            "extraction could not follow. Carried from the node so a reader "
            "shown the statement is told where ``conditions`` stops being the "
            "whole ``WHERE``."
        ),
    )
    bind_window: list[int] = Field(
        default_factory=list, description="``[first, last]`` the binds are filled within."
    )
    region: list[int] = Field(
        default_factory=list,
        description="``[first, last]`` of the function this statement owns.",
    )
    rows_handled: list[int] = Field(
        default_factory=list,
        description=(
            "``[first, last]`` where the rows are worked through -- from the "
            "first loop over them to the end of the last, a loop over a list "
            "they were copied into among them (:attr:`ReadSiteNode.row_loops`), "
            "which can run past ``region``. Empty where nothing loops over them."
        ),
    )
    trace: list[TraceStep] = Field(
        default_factory=list,
        description=(
            "Why the conditions hold the values they do, walked from the "
            "assignments that fill their binds.  Empty without a source tree, "
            "and empty on purpose when the tree is not the one mapped."
        ),
    )
    trace_note: str = Field(
        default="", description="Why the walk is short, where it is."
    )
    skeleton: list[SkeletonLine] = Field(
        default_factory=list,
        description="What this statement's region prints, in source order.",
    )
    exits: list[StatementExit] = Field(
        default_factory=list,
        description=(
            "Where a row this statement asked for stops being followed, and "
            "what the code says on the way out.  Empty for most statements, "
            "which is an answer."
        ),
    )
    falls: list[RowFall] = Field(
        default_factory=list,
        description=":attr:`ReadSiteNode.falls`: the ``fall`` exits read whole, which the walk reads the blocks of.",
    )
    crosses_to: list[str] = Field(
        default_factory=list,
        description=(
            "Junction owners a row this statement keeps is carried on to -- "
            "where the investigation goes next when the statement is the lead: "
            ":attr:`ReadSiteNode.crosses_to`, every call placed by the corpus's "
            "calls, through functions that own no junction.  Empty is not "
            "'nowhere': a statement whose rows are handed back may lead to a "
            "caller that does nothing the map answers for, which the build "
            "reports rather than hides, and a call on the way may not be "
            "placed (``crosses_open``)."
        ),
    )
    crosses_open: list[OpenCrossing] = Field(
        default_factory=list,
        description=":attr:`ReadSiteNode.crosses_open`: the calls on the way, and the callers back, this reading cannot place.",
    )
    crossing_selects: dict[str, list[str]] = Field(
        default_factory=dict,
        description=(
            ":attr:`ReadSiteNode.crossing_selects`: for a ``crosses_to`` owner the rows reach only back up routes "
            "that select fewer values, those values; an owner not here takes ``selects``."
        ),
    )
    result: str = Field(
        default="",
        description=(
            ":attr:`ReadSiteNode.result`: rows of its tables, values computed "
            "from them, or the one and the other; empty where a way it is "
            "built is not read."
        ),
    )


class Reading(BaseModel):
    """One function to read, the arms it covers, and the line to read it against.

    Per function rather than per arm because that is where the sharing is: the
    arms that survive a question routinely sit together -- one function holds
    up to eleven junctions -- and asking about each separately reads the same
    text over again and invites two answers about one piece of code.

    ``log_pattern`` is empty for an arm the map records no line for.  That is
    not a defect to be papered over: of 1046 branches, 988 can be pointed at in
    the source and 484 carry a line that production would print, so 43% can be
    put side by side and the rest are honestly *read this, there is nothing to
    match it against*.  Filling the gap with a guessed pattern would turn a
    known silence into an empty query, and an empty query is what this design
    reads as evidence.
    """

    owner: str
    file: str = Field(default="", description="Where the function is.")
    blob_sha: str = Field(
        default="", description="Hash of the file the map read it from."
    )
    gloss_key: str = Field(
        default="",
        description="Key of the reading of this function, from the map.",
    )
    lines: list[int] = Field(
        default_factory=list,
        description="The arms' own lines -- what to mark in the text handed over.",
    )
    outcomes: list[str] = Field(
        default_factory=list, description="The values those arms write."
    )
    dispatch: list[DispatchFanout] = Field(default_factory=list)
    log_files: list[str] = Field(default_factory=list)
    log_pattern: str = Field(
        default="",
        description="What production would print for these arms.  Empty means silent.",
    )

    trace: list[TraceStep] = Field(
        default_factory=list,
        description=(
            "Why these arms ran with the value they did, walked from the "
            "source at use time.  Empty without a source tree, and empty on "
            "purpose when the tree is not the one the map was built from."
        ),
    )
    trace_note: str = Field(
        default="",
        description="Why the trace is empty or short, when it is.",
    )
    skeleton: list[SkeletonLine] = Field(
        default_factory=list,
        description=(
            "What this function prints, in source order, with the arms in "
            "place -- computed from the tree at use time.  Beside "
            "``log_pattern`` rather than instead of it: that one is the map's "
            "shared sentence and is what the questions already asked are "
            "built from, and swapping them would make every answer already "
            "collected read as unasked."
        ),
    )

    @property
    def silent(self) -> bool:
        """True when the map records no production line for any of these arms."""
        return not self.log_pattern


class Strategy(BaseModel):
    """What the map has to say about one symptom.

    Two phases in one object: everything above ``observations`` comes from the
    map alone and needs no network, and the verdicts are filled in afterwards
    from an evidence file.  Separating them is what lets the derivation be
    tested against a fixture, re-evaluated offline, and inspected before a
    single query is put to production -- the same split ``check-map`` makes, and
    for the same reason: first contact turns up the errors in the model.
    """

    symptom: Symptom
    map_id: str
    derived_from: str
    candidates: list[Candidate] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)
    follow_up: Optional[FollowUp] = None
    localization: Optional[Localization] = Field(
        default=None,
        description=(
            "Filled in for a distribution symptom instead of ``candidates``.  "
            "Both live on one model because everything around them is shared -- "
            "the observations, the evidence file, the two-phase split -- and "
            "only what the map says in the middle differs."
        ),
    )
    leads: list[Lead] = Field(
        default_factory=list,
        description=(
            "Where the answer goes next, and where it stops.  An investigation "
            "is a path through the map rather than one lookup, and this is the "
            "one hop this derivation can license -- filtered to the surviving "
            "candidates once the evidence is in."
        ),
    )
    readings: list[Reading] = Field(
        default_factory=list,
        description=(
            "The code to read, one entry per function, filtered to the "
            "surviving candidates once the evidence is in.  The map chooses "
            "the input; what reads it is not this module's business."
        ),
    )
    findings: list[str] = Field(
        default_factory=list,
        description="Facts about the map itself that this question turned up.",
    )
    gaps: list[str] = Field(
        default_factory=list,
        description=(
            "What the map would have to record for this to go further.  A "
            "capability gap is an answer of its own -- it names the next thing "
            "to build instead of being absorbed as a weaker conclusion."
        ),
    )
#: Why a walk stopped.  Each is a fact about the investigation rather than an
#: error: a walk that ran out of map, one that came back to a question it had
#: already asked, and one that spent its budget are three different answers and
#: the reader has to be able to tell them apart.
WALK_TERMINAL = "every lead is a terminal -- the map has nothing further to open"
WALK_ASKED = "every question left had already been asked"
WALK_BUDGET = "the hop budget was spent"


class Hop(BaseModel):
    """One question asked of the map, and what opened it.

    The unit of a path.  Keeping the whole strategy rather than a summary is
    deliberate: a trace exists so the reasoning can be checked afterwards, and
    checking it means seeing which candidates were live at each step, not only
    which field the walk moved to.
    """

    number: int = Field(..., description="0 for the question that was asked, then 1, 2 …")
    symptom: Symptom
    opened: str = Field(
        default="",
        description="The lead's field.  Empty at hop 0, which nothing opened.",
    )
    source: str = Field(
        default=LEAD_MAP,
        description=(
            "Which supplier proposed the lead that opened this hop.  What makes "
            "the trace auditable: a path that went three hops on hypotheses is "
            "not the same claim as one that went three hops on recorded edges."
        ),
    )
    strategy: Strategy


class Investigation(BaseModel):
    """A path through the map, and why it ended.

    The product of an investigation is not the last hop but the path, the
    terminal it reached and which category that terminal is in.  A single
    :class:`Strategy` cannot hold that: it is one hop's worth by construction,
    because evidence has to be collected between hops and collecting it is a
    separate cadence.  So the history lives here and the loop lives in whoever
    owns this object -- the map enumerates, the evidence selects, and neither of
    those is a thing to be done from inside a derivation.

    Not a node.  It is the product of one investigation, not part of the
    vocabulary the map is written in, and storing it would make a question
    somebody asked once look like a fact about the code.
    """

    hops: list[Hop] = Field(default_factory=list)
    visited: list[str] = Field(
        default_factory=list,
        description=(
            "Questions already asked, as ``subject=value``.  ``status`` and "
            "``oldStatus`` copy from each other and ``jobStatus`` copies from "
            "itself, so a walk without this goes round for ever -- and one that "
            "dropped the repeat silently would report a loop as a dead end."
        ),
    )
    cycles: list[str] = Field(
        default_factory=list,
        description="Questions that came round again.  A property of the system, so it is reported.",
    )
    budget: int = Field(default=0, description="Hops allowed.")
    stopped: str = Field(default="", description="One of the WALK_* reasons.")
