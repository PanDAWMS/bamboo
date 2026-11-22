"""What the object an arm writes, and the value a passthrough arm hands on, hold -- :class:`WriteFrom` from
``codemap.panda.heldfrom`` -- and the GuardFroms of objects on ``self``, on the shapes of JEDI's job generator
(``jobSpec = JobSpec()`` then ``jobSpec.jediTaskID = taskSpec.jediTaskID`` under ``taskSpec.usePrePro()``), the task's
``setPrePro`` and the refiner's ``setSplitRule``: a reader binds a guard's name to the arm's row where the two ways end
alike."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import gates, reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    KEY_OBJECT,
    KEY_PARAMETER,
    KEY_SELF_FIELD,
    THROUGH_COMPUTED,
    WRITE_INPUT,
    WRITE_OBJECT,
    WRITE_VALUE,
    Anchor,
    Branch,
    GuardFrom,
    HeldSource,
    JunctionNode,
    MapFragment,
    SourceModule,
    WriteFrom,
)
from bamboo.codemap.panda import fieldsgiven, heldfrom, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import sqlwrite

SPEC = "pandaserver/taskbuffer/JediTaskSpec.py"
JOB = "pandaserver/taskbuffer/JobSpec.py"
GEN = "pandajedi/jediorder/JobGenerator.py"
REFINER = "pandajedi/jedirefine/TaskRefinerBase.py"
ROWS = "pandaserver/taskbuffer/db_proxy_mods/job_module.py"

SOURCES = {
    SPEC: """\
        class JediTaskSpec:
            def __init__(self) -> None:
                self.splitRule = None
                self.jediTaskID = 0
                self.status = ""

            def usePrePro(self) -> bool:
                return self.splitRule is not None and "PP=1" in self.splitRule

            def setPrePro(self) -> None:
                if self.splitRule is None:
                    # new
                    self.splitRule = "PP" + "=" + "1"  # S1
                else:
                    # append
                    self.splitRule += "," + "PP" + "=" + "1"  # S2

            def setOnHold(self) -> None:
                self.status = "pending"  # H1
        """,
    JOB: """\
        class JobSpec:
            def __init__(self) -> None:
                self.jediTaskID = None
                self.attemptNr = 0
        """,
    GEN: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec
        from pandaserver.taskbuffer.JobSpec import JobSpec


        class Recorder:
            def note(self, taskSpec: JediTaskSpec) -> None:
                taskSpec.status = "noted"


        class JobGeneratorThread:
            def __init__(self) -> None:
                self.recorder = Recorder()

            def doGenerate(self, taskSpec: JediTaskSpec, inSubChunks: list) -> list:
                jobs = []
                for inSubChunk in inSubChunks:
                    jobSpec = JobSpec()  # MADE
                    jobSpec.attemptNr = 0
                    if taskSpec.usePrePro():  # T-PP
                        jobSpec.jediTaskID = taskSpec.jediTaskID  # J1
                    else:
                        setattr(jobSpec, "jediTaskID", 0)  # J2
                    jobSpec.jediTaskID, jobSpec.attemptNr = taskSpec.jediTaskID, 1  # J3
                    jobs.append(jobSpec)
                return jobs

            def runImpl(self, taskSpec: JediTaskSpec, goForward: bool) -> None:
                varMap = {}
                if not goForward:
                    taskSpec.setOnHold()  # C1
                    self.recorder.note(taskSpec)  # C2
                    varMap[":status"] = "pending"  # Q1

            def copy(self, taskSpec: JediTaskSpec) -> JobSpec:
                jobSpec = JobSpec()  # COPY_MADE
                jobSpec.jediTaskID = taskSpec.jediTaskID  # K1
                jobSpec.attemptNr = taskSpec.status  # K2
                if taskSpec.status == "x":
                    jobSpec.attemptNr = taskSpec.jediTaskID  # K3
                return jobSpec

            def copy_stored(self, taskSpec: JediTaskSpec) -> JobSpec:
                jobSpec = JobSpec()  # STORED_MADE
                taskSpec.status = "y"  # STATUS_STORED
                jobSpec.jediTaskID = taskSpec.jediTaskID  # F1
                jobSpec.attemptNr = taskSpec.status  # F2
                return jobSpec

            def generate(self, inputList: list) -> None:
                for tmpInputItem in inputList:
                    taskSpec, cloudName, inputChunk = tmpInputItem
                    if not cloudName:
                        taskSpec.setOnHold()  # C3
                        inputChunk.close()  # C4
        """,
    REFINER: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


        class TaskRefinerBase:
            def __init__(self, taskSpec: JediTaskSpec) -> None:
                self.taskSpec = taskSpec

            def setSplitRule(self, key_or_value: str, rule_token: str) -> None:
                tmpStr = f"{rule_token}={key_or_value}"
                if not self.taskSpec.splitRule:  # T-SR
                    self.taskSpec.splitRule = tmpStr  # R1
                else:
                    self.taskSpec.splitRule = self.taskSpec.splitRule.replace(rule_token, tmpStr)  # R2
        """,
    ROWS: """\
        class RowSpec(object):
            _attributes = ("PandaID", "jobStatus")

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    object.__setattr__(self, self._attributes[i], values[i])


        class JobModule:
            def finalize(self, res, other, pending: bool):
                if pending:
                    job = RowSpec()  # ROW_MADE
                    job.pack(res[0])  # ROW_PACK
                else:
                    job = RowSpec()  # ROW_MADE2
                    job.pack(other)  # ROW_OTHER
                job.PandaID = 0
                job.jobStatus = "failed"  # ROW_ARM

            def insert(self, job, user):
                job.prodUserID = user  # P_ID
                job.computingSite = "x"
                job.prodUserName = clean_user_id(job.prodUserID)  # P_NAME

            def refine(self, task, params):
                task.gshare = initial_share(params, task)  # G_ARM


        def clean_user_id(user):
            return user.strip()


        def initial_share(params, task):
            if "gshare" in params:
                return params["gshare"]  # G_PARAMS
            return share_for(task)  # G_SHARE


        def share_for(task):
            return task.prodSourceLabel
        """,
}

#: The path condition of an arm the build would read one for, by marker; the others have none here.
CONDITIONS = {"K3": ['taskSpec.status == "x"']}

#: (file, function, marker, subject, outcome) of each arm.
ARMS = (
    (GEN, "doGenerate", "J1", "JobSpec.jediTaskID", "passthrough(JediTaskSpec.jediTaskID)"),
    (GEN, "doGenerate", "J2", "JobSpec.jediTaskID", "0"),
    (GEN, "doGenerate", "J3", "JobSpec.jediTaskID", "passthrough(JediTaskSpec.jediTaskID)"),
    (GEN, "runImpl", "C1", "JediTaskSpec.status", "pending"),
    (GEN, "runImpl", "C2", "JediTaskSpec.status", "noted"),
    (GEN, "runImpl", "Q1", "JEDI_Tasks.status", "pending"),
    (GEN, "copy", "K1", "JobSpec.jediTaskID", "passthrough(JediTaskSpec.jediTaskID)"),
    (GEN, "copy", "K2", "JobSpec.attemptNr", "passthrough(JediTaskSpec.status)"),
    (GEN, "copy", "K3", "JobSpec.attemptNr", "passthrough(JediTaskSpec.jediTaskID)"),
    (GEN, "copy_stored", "F1", "JobSpec.jediTaskID", "passthrough(JediTaskSpec.jediTaskID)"),
    (GEN, "copy_stored", "F2", "JobSpec.attemptNr", "passthrough(JediTaskSpec.status)"),
    (GEN, "generate", "C3", "JediTaskSpec.status", "pending"),
    (GEN, "generate", "C4", "JediTaskSpec.status", "pending"),
    (SPEC, "setPrePro", "S1", "JediTaskSpec.splitRule", "runtime(PP=1)"),
    (SPEC, "setPrePro", "S2", "JediTaskSpec.splitRule", "runtime(PP=1)"),
    (SPEC, "setOnHold", "H1", "JediTaskSpec.status", "pending"),
    (REFINER, "setSplitRule", "R1", "JediTaskSpec.splitRule", "runtime(tmpStr)"),
    (REFINER, "setSplitRule", "R2", "JediTaskSpec.splitRule", "runtime(replace())"),
    (ROWS, "finalize", "ROW_ARM", "RowSpec.jobStatus", "failed"),
    (ROWS, "insert", "P_ID", "RowSpec.prodUserID", "runtime(user)"),
    (ROWS, "insert", "P_NAME", "RowSpec.prodUserName", "runtime(clean_user_id(job.prodUserID))"),
    (ROWS, "refine", "G_ARM", "RowSpec.gshare", "runtime(initial_share(params, task))"),
)


def _line(rel: str, marker: str) -> int:
    (found,) = [
        number
        for number, text in enumerate(textwrap.dedent(SOURCES[rel]).splitlines(), 1)
        if text.rstrip().endswith(f"# {marker}")
    ]
    return found


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    """Read the sources as the build does, with a junction for each arm marked, then the guards and the writes."""
    tmp_path: Path = tmp_path_factory.mktemp("writefrom")
    modules = []
    for rel, text in SOURCES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        _source, tree = parsed
        modules.append(
            SourceModule(
                package=rel.split("/", 1)[0],
                rel_path=rel,
                tree=tree,
                source=textwrap.dedent(text),
                blob_sha=blob_sha(text),
            )
        )
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    junctions = [
        JunctionNode(
            name=f"m:{rel}:{owner}:{marker}",
            map_id="m",
            derived_from="v",
            subject=subject,
            owner=f"{rel}::{owner}",
            anchor=Anchor(package=rel.split("/", 1)[0], file=rel, line_start=_line(rel, marker)),
            branches=[Branch(outcome=outcome, line=_line(rel, marker), path_condition=CONDITIONS.get(marker, []))],
        )
        for rel, owner, marker, subject, outcome in ARMS
    ]
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        guards, parameters, _sets, written, _fields = heldfrom.guard_froms(junctions, [], trees, calls, record)
    return MapFragment(
        map_id="m",
        derived_from="v",
        junctions=junctions,
        guard_froms=guards,
        parameter_froms=parameters,
        write_froms=written,
    )


def _writes(fragment: MapFragment, rel: str, marker: str) -> list[WriteFrom]:
    return [one for one in fragment.write_froms if one.owner.startswith(f"{rel}::") and one.line == _line(rel, marker)]


def _guard(fragment: MapFragment, rel: str, marker: str, name: str) -> GuardFrom:
    (found,) = [
        one
        for one in fragment.guard_froms
        if one.owner.startswith(f"{rel}::") and one.test_line == _line(rel, marker) and one.name == name
    ]
    return found


def _end(source: HeldSource) -> tuple:
    """What a reader binding two ways compares: where each ends."""
    return (source.kind, source.name, source.site_owner, source.site_line)


def test_the_job_an_arm_writes_and_the_task_it_hands_the_id_of_are_read_as_a_guard_s_name_is(
    built: MapFragment,
) -> None:
    """``jobSpec.jediTaskID = taskSpec.jediTaskID``: the object is the job built at MADE, the value the task
    doGenerate is handed, with its step -- the parameter the guard ``taskSpec.usePrePro()`` ends at, so the guard
    reads the task whose ID the job is given."""
    (job, value) = sorted(_writes(built, GEN, "J1"), key=lambda one: one.role)
    assert (job.role, job.expression, job.subject) == (WRITE_OBJECT, "jobSpec", "JobSpec.jediTaskID")
    assert [(one.kind, one.name, one.line) for one in job.sources] == [(KEY_OBJECT, "JobSpec", _line(GEN, "MADE"))]
    # Which object, not what it holds: ``jobSpec.attemptNr = 0`` between the binding and the write is not said.
    assert [one.changes for one in job.sources] == [[]]
    assert (value.role, value.expression) == (WRITE_VALUE, "taskSpec.jediTaskID")
    (source,) = value.sources
    assert (source.kind, source.name, source.site_owner, source.steps) == (
        KEY_PARAMETER,
        "taskSpec",
        f"{GEN}::doGenerate",
        [".jediTaskID"],
    )
    guard = _guard(built, GEN, "T-PP", "taskSpec")
    assert [_end(one) for one in guard.sources] == [_end(source)]
    # The parameter the value ends at is read on, as a guard's is.
    assert (f"{GEN}::doGenerate", "taskSpec") in {(one.owner, one.parameter) for one in built.parameter_froms}


def test_a_tuple_target_and_setattr_write_their_object_and_only_a_passthrough_hands_a_value(built: MapFragment) -> None:
    """J3 writes two fields of ``jobSpec`` in one statement and hands the task's ID to one of them; ``setattr`` at J2
    writes ``jobSpec`` a literal, which is no passthrough."""
    assert sorted((one.role, one.expression) for one in _writes(built, GEN, "J3")) == [
        (WRITE_OBJECT, "jobSpec"),
        (WRITE_VALUE, "taskSpec.jediTaskID"),
    ]
    assert [(one.role, one.expression) for one in _writes(built, GEN, "J2")] == [(WRITE_OBJECT, "jobSpec")]


def test_a_setter_called_at_the_arm_writes_its_receiver_and_another_class_s_method_or_a_bind_writes_none(
    built: MapFragment,
) -> None:
    """``taskSpec.setOnHold()`` is a method of the subject's class: its receiver, runImpl's parameter, is the task
    written.  ``self.recorder.note(taskSpec)`` is a method of another class, its receiver not the task; and an SQL
    arm fills a bind map, writing its statement's rows."""
    (held,) = _writes(built, GEN, "C1")
    assert (held.role, held.expression) == (WRITE_OBJECT, "taskSpec")
    assert [(one.kind, one.name, one.site_owner) for one in held.sources] == [
        (KEY_PARAMETER, "taskSpec", f"{GEN}::runImpl")
    ]
    assert _writes(built, GEN, "C2") == []
    assert _writes(built, GEN, "Q1") == []


def test_a_setter_on_a_receiver_of_no_class_the_build_tells_writes_its_receiver_by_the_method_s_name(
    built: MapFragment,
) -> None:
    """JobGenerator's runImpl takes ``taskSpec`` out of an input item, ``taskSpec, cloudName, inputChunk =
    tmpInputItem``: no call of it is placed, and the arm at ``taskSpec.setOnHold()`` still writes ``taskSpec`` --
    setOnHold is a method of the subject's class.  ``inputChunk.close()`` names none of JediTaskSpec's."""
    assert [(one.role, one.expression) for one in _writes(built, GEN, "C3")] == [(WRITE_OBJECT, "taskSpec")]
    assert _writes(built, GEN, "C4") == []


def test_a_test_reading_a_field_of_self_has_a_guard_on_self_ending_where_the_arm_s_object_does(
    built: MapFragment,
) -> None:
    """``self.splitRule is None`` in setPrePro: a GuardFrom named ``self``, its way ending where the object of
    ``self.splitRule = ...`` does -- the task the setter is called on, for both arms (S2 is ``+=``)."""
    (guard,) = [one for one in built.guard_froms if one.owner == f"{SPEC}::setPrePro"]
    assert (guard.name, guard.test) == ("self", "self.splitRule is None")
    assert guard.arms == [_line(SPEC, "S1"), _line(SPEC, "S2")]
    for marker in ("S1", "S2"):
        (held,) = _writes(built, SPEC, marker)
        assert (held.role, held.expression) == (WRITE_OBJECT, "self")
        assert [_end(one) for one in held.sources] == [_end(one) for one in guard.sources]
    assert [one.kind for one in guard.sources] == [KEY_SELF_FIELD]


def test_a_field_of_self_s_object_is_guarded_by_its_path_and_not_again_by_self(built: MapFragment) -> None:
    """``not self.taskSpec.splitRule`` reads the refiner's task: one GuardFrom, ``self.taskSpec``, ending where the
    object of ``self.taskSpec.splitRule = tmpStr`` does; not one for ``self`` as well."""
    guards = [one for one in built.guard_froms if one.owner == f"{REFINER}::setSplitRule"]
    assert [(one.name, one.test_line) for one in guards] == [("self.taskSpec", _line(REFINER, "T-SR"))]
    for marker in ("R1", "R2"):
        objects = [one for one in _writes(built, REFINER, marker) if one.role == WRITE_OBJECT]
        assert [(one.expression, [_end(way) for way in one.sources]) for one in objects] == [
            ("self.taskSpec", [_end(way) for way in guards[0].sources])
        ]


def test_every_way_of_a_write_ending_at_a_parameter_has_that_parameter_s_record(built: MapFragment) -> None:
    """The gate the guards' ways answer, over the writes' too."""
    result = gates.guard_parameters_are_read(built)
    assert result.passed, result.failures
    assert result.checked >= 4


def test_an_arm_s_object_filled_from_a_row_says_which_rows_fill_it_and_nothing_else_it_holds(built: MapFragment) -> None:
    """``job.pack(res[0])`` fills the object ROW_ARM writes from the row it is handed (a spec's row read): its way keeps
    that change, which names the rows -- finalizePendingJobs' ``JobSpec()`` filled from its select's row.  The
    ``job.PandaID = 0`` between is not said, and the object filled from other rows is a way of its own."""
    (job,) = _writes(built, ROWS, "ROW_ARM")
    assert (job.role, job.expression) == (WRITE_OBJECT, "job")
    rows = {one.line: [(change.at, change.kind, change.what) for change in one.changes] for one in job.sources}
    assert rows == {
        _line(ROWS, "ROW_MADE"): [(f"{ROWS}:{_line(ROWS, 'ROW_PACK')}", "row", "job.pack")],
        _line(ROWS, "ROW_MADE2"): [(f"{ROWS}:{_line(ROWS, 'ROW_OTHER')}", "row", "job.pack")],
    }
    ((first,),) = [change.value for one in job.sources if one.line == _line(ROWS, "ROW_MADE") for change in one.changes]
    assert (first.kind, first.name) == (KEY_PARAMETER, "res")



def test_the_fields_a_function_gives_one_object_from_one_other_under_the_same_tests_are_one_record(
    built: MapFragment,
) -> None:
    """``copy`` gives the job it makes ``jediTaskID`` and ``attemptNr`` from the task it is handed, under no test: one
    record, the task's way without the field's step.  K3 gives ``attemptNr`` under another test, so it is not one
    of them; doGenerate gives one field only, twice."""
    (record,) = [one for one in fieldsgiven.given(built.junctions, built.write_froms) if one.owner == f"{GEN}::copy"]
    assert [(one.field, one.line, one.source_field) for one in record.given] == [
        ("JobSpec.jediTaskID", _line(GEN, "K1"), "JediTaskSpec.jediTaskID"),
        ("JobSpec.attemptNr", _line(GEN, "K2"), "JediTaskSpec.status"),
    ]
    assert [(one.kind, one.name, one.line) for one in record.target] == [(KEY_OBJECT, "JobSpec", _line(GEN, "COPY_MADE"))]
    assert (record.source.kind, record.source.name, record.source.steps) == (KEY_PARAMETER, "taskSpec", [])
    assert record.path_condition == []


def test_a_store_of_one_field_read_does_not_part_the_object_the_fields_are_given_from(built: MapFragment) -> None:
    """``copy_stored`` stores the task's ``status`` before it gives the job ``attemptNr`` from it: the value's way
    keeps that store, the field's own, and the record of the fields given from the task is still one, its source the
    task without it."""
    (attempt,) = [one for one in _writes(built, GEN, "F2") if one.role == WRITE_VALUE]
    assert [change.at for one in attempt.sources for change in one.changes] == [f"{GEN}:{_line(GEN, 'STATUS_STORED')}"]
    (record,) = [one for one in fieldsgiven.given(built.junctions, built.write_froms) if one.owner == f"{GEN}::copy_stored"]
    assert [one.line for one in record.given] == [_line(GEN, "F1"), _line(GEN, "F2")]
    assert (record.source.kind, record.source.name, record.source.changes) == (KEY_PARAMETER, "taskSpec", [])


def test_a_runtime_arm_s_inputs_are_read_as_the_function_stored_them(built: MapFragment) -> None:
    """``job.prodUserName = clean_user_id(job.prodUserID)`` (runtime, ``insertNewJob`` 3082): its one input,
    ``job.prodUserID``, is read to the parameter ``job`` with the step ``.prodUserID``, through the call it is
    handed to, and its way keeps the store of that attribute before it, ``job.prodUserID = user`` (3079), whose value
    is the parameter ``user`` -- not the store of another attribute.  The store's own arm's input is ``user``.  The
    arm's value, a call the corpus places, is read too, through the callee's return (``user.strip()``, on the route
    of the call); the store's arm, calling nothing, has no value."""
    (name,) = [one for one in _writes(built, ROWS, "P_NAME") if one.role == WRITE_INPUT]
    assert name.expression == "job.prodUserID"
    (way,) = name.sources
    assert (way.kind, way.name, way.steps) == (KEY_PARAMETER, "job", [".prodUserID"])
    assert [(one.call, one.gives) for one in way.through] == [("clean_user_id", THROUGH_COMPUTED)]
    ((stored, value),) = [(change.at, change.value) for change in way.changes]
    assert stored == f"{ROWS}:{_line(ROWS, 'P_ID')}"
    assert [(one.kind, one.name) for one in value] == [(KEY_PARAMETER, "user")]
    (user,) = [one for one in _writes(built, ROWS, "P_ID") if one.role == WRITE_INPUT]
    assert (user.expression, [(one.kind, one.name) for one in user.sources]) == ("user", [(KEY_PARAMETER, "user")])
    (value,) = [one for one in _writes(built, ROWS, "P_NAME") if one.role == WRITE_VALUE]
    assert [(one.kind, one.name, one.route) for one in value.sources] == [
        ("call", "user.strip", [f"{ROWS}:{_line(ROWS, 'P_NAME')}"])
    ]
    assert not [one for one in _writes(built, ROWS, "P_ID") if one.role == WRITE_VALUE]


def test_a_runtime_arm_calling_the_corpus_has_its_value_read_through_each_return_of_the_callee(
    built: MapFragment,
) -> None:
    """``taskSpec.gshare = RefinerUtils.get_initial_global_share(...)`` (``extractCommon`` 501): the value is the task
    params' ``"gshare"`` at one return of the callee and ``get_share_for_task``'s share at the other.  Each return's
    way is the arm's value, ending at the caller's parameter it reads -- ``params`` with ``['gshare']``, ``task`` with
    ``.prodSourceLabel`` through the second call --, and keeps the return it left the callee by among its chosen."""
    (value,) = [one for one in _writes(built, ROWS, "G_ARM") if one.role == WRITE_VALUE]
    assert value.stops == []
    assert {(one.kind, one.name, tuple(one.steps), tuple(one.chosen)) for one in value.sources} == {
        (KEY_PARAMETER, "params", ("['gshare']",), (f"{ROWS}:{_line(ROWS, 'G_PARAMS')}",)),
        (KEY_PARAMETER, "task", (".prodSourceLabel",), (f"{ROWS}:{_line(ROWS, 'G_SHARE')}",)),
    }
