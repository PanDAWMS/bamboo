"""A must print's mark read where its run's logger is made (:mod:`bamboo.codemap.panda.mustprints` on the runs of
:mod:`bamboo.codemap.panda.runs`): a local logger bound twice, an object's logger made in ``__init__``, and a time
stamp, which is no mark of the run."""

from __future__ import annotations

from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.models import (
    MUST_PART_MARK,
    MUST_ROW_WRITTEN,
    MapFragment,
    MustName,
)
from bamboo.codemap.panda import heldfrom, mustprints
from bamboo.codemap.panda.recognizers import sqlwrite
from tests.test_codemap_mustprints import DECLARED, TABLES
from tests.test_codemap_runs import PROXY, SPEC, _build, _line

MARKS = """\
from pkg.spec import JobSpec

_logger = None


class Watcher:
    def __init__(self, pandaID):
        self.pandaID = pandaID
        self.logger = LogWrapper(_logger, str(pandaID))  # W0

    def run(self):
        job = JobSpec()
        job.PandaID = self.pandaID
        self.logger.debug("watching")  # W1
        job.jobStatus = "failed"  # A1


class Looker:
    def __init__(self, pandaID):
        self.pandaID = pandaID
        self.logger = LogWrapper(_logger, str(pandaID))  # L0

    def run(self, job: JobSpec):
        self.logger.debug("looking")  # L1
        job.jobStatus = "failed"  # A4


def look(job: JobSpec):
    Looker(job.PandaID).run(job)


def generate(job: JobSpec):
    tmpLog = MsgWrapper(_logger)  # G0
    tmpLog.debug("start")  # G1
    tmpLog = MsgWrapper(_logger, f"<PandaID={job.PandaID}>")  # G2
    tmpLog.debug("go")  # G3
    job.jobStatus = "failed"  # A2


def stamped(job: JobSpec):
    tmpLog = LogWrapper(_logger, None)  # S0
    tmpLog.debug("done")  # S1
    job.jobStatus = "failed"  # A3


class Poster:
    def post(self, jobs: list[JobSpec]):
        for job in jobs:
            tmp_log = MsgWrapper(_logger, f"<PandaID={job.PandaID}>")  # H0
            tmp_log.info("start")
            self.process(job, tmp_log)

    def process(self, the_job: JobSpec, tmpLog: MsgWrapper):
        tmpLog.debug("processing")  # H1
        the_job.jobStatus = "processed"  # A5
        self.basic(the_job, tmpLog)

    def basic(self, job_spec: JobSpec, logger: MsgWrapper):
        logger.debug("basic")  # H4
        job_spec.jobStatus = "basic"  # A7

    def post_other(self, jobs: list[JobSpec], other: JobSpec):
        for job in jobs:
            tmp_log = MsgWrapper(_logger, f"<PandaID={job.PandaID}>")  # H2
            tmp_log.info("start")
            job = other
            self.process_other(job, tmp_log)

    def process_other(self, the_job: JobSpec, tmpLog: MsgWrapper):
        tmpLog.debug("processing")  # H3
        the_job.jobStatus = "processed"  # A6
"""

ARMS = [
    ("marks", "Watcher.run", "A1", "JobSpec.jobStatus"),
    ("marks", "generate", "A2", "JobSpec.jobStatus"),
    ("marks", "stamped", "A3", "JobSpec.jobStatus"),
    ("marks", "Looker.run", "A4", "JobSpec.jobStatus"),
    ("marks", "Poster.process", "A5", "JobSpec.jobStatus"),
    ("marks", "Poster.process_other", "A6", "JobSpec.jobStatus"),
    ("marks", "Poster.basic", "A7", "JobSpec.jobStatus"),
]


def _attached(tmp_path: Path) -> MapFragment:
    """The runs as the build reads them, then the must prints, with the field records of Watcher's ``pandaID``."""
    fragment = _build(tmp_path, ARMS, spec=SPEC, proxy=PROXY, marks=MARKS)
    root = tmp_path / "pkg"
    modules = []
    for name in ("spec", "proxy", "marks"):
        _source, tree = calls_mod.parsed(root / f"{name}.py")
        modules.append(
            mustprints.SourceModule(
                package="pkg", rel_path=f"pkg/{name}.py", tree=tree, source=_source, blob_sha="0"
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pkg": root})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    reader = heldfrom._Reader(calls, reach.ReachGraph(fragment.reach_graph), [], set(), trees)
    fields = [reader._field_from(f"pkg/marks.py::{name}", "pandaID") for name in ("Watcher", "Looker")]
    mustprints.attach(fragment.junctions, fragment.function_prints, modules, DECLARED, (), TABLES, calls, fields)
    return fragment


def _branch(fragment: MapFragment, marker: str):
    (branch,) = [one for junction in fragment.junctions for one in junction.branches if one.outcome == marker]
    return branch


def test_a_mark_is_read_where_the_run_of_each_print_makes_its_logger(tmp_path: Path) -> None:
    """``generate`` binds ``tmpLog`` twice: G1 is in the run made at G0, a time stamp, which holds nothing of the job;
    G3 in the run made at G2, whose mark holds the job's key.  Read by the runs, not by a single binding: the mark
    names the row, and every must print is read whole."""
    fragment = _attached(tmp_path)
    branch = _branch(fragment, "A2")
    assert branch.must_names == [
        MustName(
            line=_line(MARKS, "G3"),
            expression="job.PandaID",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert branch.must_names_whole is True


def test_an_object_s_mark_made_in_init_holds_the_field_its_parameter_is_kept_in(tmp_path: Path) -> None:
    """Watcher's logger is made in ``__init__`` with ``str(pandaID)``, which ``self.pandaID`` keeps: the job ``run``
    writes is keyed by ``self.pandaID``, so the mark names its row."""
    fragment = _attached(tmp_path)
    branch = _branch(fragment, "A1")
    assert branch.must_names == [
        MustName(
            line=_line(MARKS, "W1"),
            expression="str(pandaID)",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert branch.must_names_whole is True


def test_a_print_through_a_stamped_logger_is_read_whole(tmp_path: Path) -> None:
    """``LogWrapper(_logger, None)`` marks its lines with a time: no value of the run, so the print's names are read
    whole -- none holds the key."""
    fragment = _attached(tmp_path)
    (statement,) = [
        one
        for node in fragment.function_prints
        if node.owner == "pkg/marks.py::stamped"
        for one in node.statements
    ]
    assert [row.prefix_stamp for row in statement.rows] == [True]
    branch = _branch(fragment, "A3")
    assert (branch.must_names, branch.must_names_whole) == ([], True)


def test_an_object_s_mark_holding_the_key_s_column_not_shown_to_be_the_row_s_says_so(tmp_path: Path) -> None:
    """Looker's mark is the ``JobSpec.PandaID`` its caller hands, kept in ``self.pandaID``, but the job ``run``
    writes is handed apart: the hole may hold the row's key and is not shown to -- said, with why, so that the
    names read whole do not say no print names the row."""
    fragment = _attached(tmp_path)
    branch = _branch(fragment, "A4")
    assert branch.must_names == [
        MustName(
            line=_line(MARKS, "L1"),
            expression="str(pandaID)",
            column="JobSpec.PandaID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_MARK,
        )
    ]
    assert branch.must_names_whole is True


def test_a_handed_logger_s_mark_names_the_row_the_call_handed_with_it(tmp_path: Path) -> None:
    """``Poster.post`` makes ``tmp_log`` with ``job.PandaID`` and hands both to ``process``: the hole is the
    parameter ``the_job``'s ``PandaID`` there, which ``process`` writes the row of -- the mark names the written row.
    ``post_other`` binds ``job`` again between the two: the hole is not shown to hold the row's key, and says so."""
    fragment = _attached(tmp_path)
    assert _branch(fragment, "A5").must_names == [
        MustName(
            line=_line(MARKS, "H1"),
            expression="job.PandaID",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert _branch(fragment, "A6").must_names == [
        MustName(
            line=_line(MARKS, "H3"),
            expression="job.PandaID",
            column="JobSpec.PandaID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_MARK,
        )
    ]


def test_a_logger_handed_on_carries_its_mark_through_each_call(tmp_path: Path) -> None:
    """``process`` hands its ``tmpLog`` and ``the_job`` on to ``basic``: the mark ``post`` made is ``job_spec``'s
    ``PandaID`` there, held from each function's entry to its call -- it names the row ``basic`` writes."""
    fragment = _attached(tmp_path)
    assert _branch(fragment, "A7").must_names == [
        MustName(
            line=_line(MARKS, "H4"),
            expression="job.PandaID",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
