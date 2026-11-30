"""The prints every path to an arm passes, and the holes that name the written row -- ``codemap.panda.mustprints``."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Optional

import pytest

from bamboo.codemap import pathcond, trace
from bamboo.codemap.gates import must_prints_resolve
from bamboo.codemap.models import (
    LOG_FILES_FOLLOWED,
    LOG_FILES_OF_MODULE,
    MUST_PART_BIND,
    MUST_PART_ELEMENT,
    MUST_PART_MARK,
    MUST_PART_MESSAGE,
    MUST_ROW_WRITTEN,
    MUST_VALUE_WRITTEN,
    Anchor,
    Branch,
    FunctionPrintsNode,
    JunctionNode,
    KeyFrom,
    KeySource,
    MapFragment,
    MustName,
    SourceModule,
    TableRecord,
)
from bamboo.codemap.panda import mustprints
from bamboo.codemap.panda.plugin import _merge_junctions
from bamboo.codemap.panda.recognizers import sqlwrite

PACKAGE = "pkg"
FILE = f"{PACKAGE}/m"
DECLARED = {"JobSpec": {"PandaID", "jobStatus", "computingSite"}}
TABLES = (
    TableRecord(
        name="jobsactive4", rows_of="JobSpec", identity_attrs=["JobSpec.PandaID"]
    ),
    TableRecord(
        name="jedi_tasks",
        rows_of="JediTaskSpec",
        identity_attrs=["JediTaskSpec.jediTaskID"],
    ),
)


def _line(text: str, marker: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(text.splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found


def _build(
    tmp_path: Path,
    text: str,
    *arms: tuple[str, str],
    subject: str = "JobSpec.jobStatus",
    others: tuple[str, ...] = (),
    key_froms: tuple[KeyFrom, ...] = (),
    declared: dict[str, set[str]] = DECLARED,
    with_calls: bool = False,
    outcomes: Optional[dict[str, str]] = None,
) -> MapFragment:
    """Read *text* as the build does and attach must prints to one junction per (owner, marker) of *arms*.

    *others* are the markers of the writes the first arm's branch also stands for.  *with_calls*: with the corpus's
    calls, as the build reads them.  *outcomes*: a branch's outcome by its marker (the marker itself by default).
    """
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "m").write_text(text)
    nodes = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=[
                statement.model_copy(
                    update={
                        "log_files": ["a.log"],
                        "log_files_basis": LOG_FILES_FOLLOWED,
                    }
                )
                for statement in found.statements
            ],
            anchor=Anchor(
                package=PACKAGE,
                file=FILE,
                line_start=found.func.lineno,
                line_end=found.func.end_lineno,
            ),
        )
        for found in trace.function_prints({PACKAGE: root}, [FILE])
    ]
    junctions = [
        JunctionNode(
            name=f"m:{owner}:{marker}",
            map_id="m",
            derived_from="v",
            subject=subject,
            owner=f"{FILE}::{owner}",
            anchor=Anchor(package=PACKAGE, file=FILE, line_start=_line(text, marker)),
            branches=[
                Branch(
                    outcome=(outcomes or {}).get(marker, marker),
                    line=_line(text, marker),
                    other_lines=[_line(text, other) for other in others]
                    if index == 0
                    else [],
                )
            ],
        )
        for index, (owner, marker) in enumerate(arms)
    ]
    module = SourceModule(
        package=PACKAGE, rel_path=FILE, tree=ast.parse(text), source=text, blob_sha="0"
    )
    calls = None
    if with_calls:
        pathcond.attach_parents(module.tree)
        calls = sqlwrite.corpus_calls([module], {PACKAGE: root})
    mustprints.attach(junctions, nodes, [module], declared, key_froms, TABLES, calls)
    return MapFragment(
        map_id="m", derived_from="v", junctions=junctions, function_prints=nodes
    )


def _must(fragment: MapFragment, text: str, marker: str) -> list[str]:
    """The markers of the must prints of the arm at *marker*."""
    (branch,) = [
        b for j in fragment.junctions for b in j.branches if b.outcome == marker
    ]
    assert branch.must_prints is not None, branch.must_hole
    lines = {
        number: held.rsplit("# ", 1)[-1]
        for number, held in enumerate(text.splitlines(), 1)
        if "# " in held
    }
    return [lines[line] for line in branch.must_prints]


def _branch(fragment: MapFragment, marker: str) -> Branch:
    (branch,) = [
        b for j in fragment.junctions for b in j.branches if b.outcome == marker
    ]
    return branch


FLOW = """\
import logging
log = logging.getLogger("x")

def f(job, c, items):
    log.debug("start")  # P0
    if c:
        log.debug("one side")  # P1
    else:
        log.info("other side")  # P2
    job.jobStatus = "a"  # A1
    if c:
        log.debug("returning")  # P3
        return
    for item in items:
        log.debug(f"item {item}")  # P4
        job.jobStatus = "b"  # A2
    job.jobStatus = "c"  # A3
    try:
        log.debug("trying")  # P5
        risky()
    except Exception:
        log.error("failed")  # P6
    finally:
        log.debug("finally")  # P7
    job.jobStatus = "d"  # A4
"""


def test_one_side_of_an_if_is_not_a_must_print(tmp_path: Path) -> None:
    fragment = _build(tmp_path, FLOW, ("f", "A1"))
    assert _must(fragment, FLOW, "A1") == ["P0"]


def test_a_print_on_a_path_that_returns_is_not_a_must_print(tmp_path: Path) -> None:
    fragment = _build(tmp_path, FLOW, ("f", "A3"))
    assert "P3" not in _must(fragment, FLOW, "A3")


def test_a_loop_may_run_no_times(tmp_path: Path) -> None:
    fragment = _build(tmp_path, FLOW, ("f", "A2"), ("f", "A3"))
    assert _must(fragment, FLOW, "A2") == ["P0", "P4"]
    assert _must(fragment, FLOW, "A3") == ["P0"]


def test_a_try_whose_handler_goes_on_is_not_a_must_print_and_finally_is(
    tmp_path: Path,
) -> None:
    fragment = _build(tmp_path, FLOW, ("f", "A4"))
    # P5 can raise before it has printed, and the handler goes on to the arm.
    assert _must(fragment, FLOW, "A4") == ["P0", "P7"]


NAMES = """\
import logging
log = logging.getLogger("x")

def plain(job):
    log.debug(f"PandaID={job.PandaID} site={job.computingSite} n={job.nEvents}")  # P0
    job.jobStatus = "a"  # A1

def rebound(job, other):
    log.debug(f"PandaID={job.PandaID}")  # P0
    job = other
    job.jobStatus = "a"  # A2

def stored(job):
    log.debug(f"PandaID={job.PandaID}")  # P0
    job.PandaID = 7
    job.jobStatus = "a"  # A3

def each(jobs):
    for job in jobs:
        log.debug(f"PandaID={job.PandaID}")  # P0
        job.jobStatus = "a"  # A4

def later(job, nexts):
    while nexts:
        log.debug(f"PandaID={job.PandaID}")  # P0
        if nexts.pop():
            job = nexts.pop()
        job.jobStatus = "a"  # A5

def handed(job, other):
    log.debug(f"PandaID={job.PandaID}")  # P0
    other.retry(job)
    job.jobStatus = "a"  # A8

def called(job, other):
    log.debug(f"PandaID={job.PandaID}")  # P0
    job.reset()
    job.jobStatus = "a"  # A9

def apart(job, other):
    log.debug(f"PandaID={job.PandaID}")  # P0
    other.retry(other.PandaID)
    job.jobStatus = "a"  # A10

class Holder:
    def held(self, other):
        log.debug(f"PandaID={self.job.PandaID}")  # P0
        self.job.jobStatus = "a"  # A6

    def replaced(self, other):
        log.debug(f"PandaID={self.job.PandaID}")  # P0
        self.job = other
        self.job.jobStatus = "a"  # A7
"""


def _names(fragment: MapFragment, marker: str) -> list[tuple[str, str, str]]:
    return [
        (name.expression, name.column, name.row)
        for name in _branch(fragment, marker).must_names or []
    ]


def test_a_hole_on_the_written_object_names_the_row(tmp_path: Path) -> None:
    fragment = _build(tmp_path, NAMES, ("plain", "A1"))
    # nEvents is no column JobSpec declares here.
    assert _names(fragment, "A1") == [
        ("job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN),
        ("job.computingSite", "JobSpec.computingSite", MUST_ROW_WRITTEN),
    ]


def test_a_rebinding_between_print_and_arm_says_no_name(tmp_path: Path) -> None:
    fragment = _build(
        tmp_path,
        NAMES,
        ("rebound", "A2"),
        ("stored", "A3"),
        ("Holder.replaced", "A7"),
        ("handed", "A8"),
        ("called", "A9"),
    )
    for marker in ("A2", "A3", "A7", "A8", "A9"):
        (name,) = _branch(fragment, marker).must_names or []
        assert (name.row, name.why) == ("", mustprints.WHY_REBOUND), marker


def test_a_call_on_another_object_does_not_unsay_a_name(tmp_path: Path) -> None:
    fragment = _build(tmp_path, NAMES, ("apart", "A10"))
    assert _names(fragment, "A10") == [
        ("job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN)
    ]


def test_a_loop_item_is_named_within_its_pass(tmp_path: Path) -> None:
    fragment = _build(
        tmp_path, NAMES, ("each", "A4"), ("later", "A5"), ("Holder.held", "A6")
    )
    assert _names(fragment, "A4") == [
        ("job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN)
    ]
    # The print of one pass, then ``job`` rebound, then the arm: the same
    # bindings reach both, and the line names the job before.
    assert _names(fragment, "A5") == [("job.PandaID", "JobSpec.PandaID", "")]
    assert _names(fragment, "A6") == [
        ("self.job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN)
    ]


HOLES = """\
import logging
log = logging.getLogger("x")

def sql(cur, varMap):
    log.debug("start")  # P0
    varMap[":jobStatus"] = "a"  # A1
    cur.execute("UPDATE jobs SET jobStatus=:jobStatus", varMap)

def dead(job):
    log.debug("start")  # P1
    while True:
        pass
    job.jobStatus = "a"  # A2

def main():
    class Thr:
        def run(self, job):
            log.debug(f"PandaID={job.PandaID}")  # P2
            job.jobStatus = "a"  # A3
    log.debug("main")  # P3
"""


def test_unread_names_and_arms_say_why(tmp_path: Path) -> None:
    fragment = _build(tmp_path, HOLES, ("sql", "A1"), ("dead", "A2"), ("run", "A3"))
    sql = _branch(fragment, "A1")
    assert sql.must_prints is not None and sql.must_names is None
    assert sql.must_hole == mustprints.NAMES_NOT_ATTRIBUTE
    dead = _branch(fragment, "A2")
    assert (dead.must_prints, dead.must_hole) == (None, mustprints.HOLE_NOT_REACHED)
    # The junction says ``run``; the prints' owner spells ``main.Thr.run``.
    assert _must(fragment, HOLES, "A3") == ["P2"]
    assert _names(fragment, "A3") == [
        ("job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN)
    ]


def test_a_reader_joins_the_lines_from_the_dump(tmp_path: Path) -> None:
    fragment = _build(tmp_path, HOLES, ("run", "A3"), ("sql", "A1"))
    junction = fragment.junctions[0]
    answer = mustprints.must_prints(
        fragment.function_prints, junction, junction.branches[0]
    )
    assert answer.prints is not None
    (printed,) = answer.prints
    # ``log`` is the module's ``logging.getLogger``: its lines carry no mark, so none is unread.
    assert (printed.line, printed.level, printed.log_files, printed.holes) == (
        _line(HOLES, "P2"),
        "debug",
        ["a.log"],
        [],
    )
    assert [name.expression for name in printed.names] == ["job.PandaID"]
    # Files read off the module are a hole of the line, and so are names not read.
    for node in fragment.function_prints:
        for statement in node.statements:
            statement.log_files_basis = LOG_FILES_OF_MODULE
    other = fragment.junctions[1]
    (held,) = (
        mustprints.must_prints(
            fragment.function_prints, other, other.branches[0]
        ).prints
        or []
    )
    assert held.holes[1:] == [mustprints.NAMES_NOT_ATTRIBUTE]
    assert held.holes[0].startswith("files read off the module")
    before = Branch(outcome="x", line=1)
    assert mustprints.must_prints(
        fragment.function_prints, junction, before
    ).why.startswith("not read")


def test_the_gate_passes_on_the_build_and_fails_on_a_line_no_reader_finds(
    tmp_path: Path,
) -> None:
    fragment = _build(tmp_path, FLOW, ("f", "A1"), ("f", "A4"))
    assert must_prints_resolve(fragment).passed
    _branch(fragment, "A1").must_prints = [_line(FLOW, "A4")]
    _branch(fragment, "A4").must_hole = ""
    _branch(fragment, "A4").must_prints = None
    result = must_prints_resolve(fragment)
    assert not result.passed and len(result.failures) == 2


SITES = """\
import logging
log = logging.getLogger("x")

def two(job, c):
    log.debug(f"start {job.PandaID}")  # P0
    if c:
        log.debug("c")  # P1
        job.jobStatus = "x"  # A1
    else:
        job = c
        job.jobStatus = "x"  # A2
"""


def test_a_branch_standing_for_two_writes_has_what_both_have(tmp_path: Path) -> None:
    alone = _build(tmp_path, SITES, ("two", "A1"))
    assert _must(alone, SITES, "A1") == ["P0", "P1"]
    assert _names(alone, "A1") == [("job.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN)]
    both = _build(tmp_path, SITES, ("two", "A1"), others=("A2",))
    assert _must(both, SITES, "A1") == ["P0"]
    # At A2 ``job`` is another object than the one P0 printed.
    assert _names(both, "A1") == [("job.PandaID", "JobSpec.PandaID", "")]


def test_merged_junctions_keep_the_line_of_the_write_they_drop() -> None:
    def junction(line: int, others: list[int]) -> JunctionNode:
        return JunctionNode(
            name="m:s",
            map_id="m",
            derived_from="v",
            subject="JobSpec.jobStatus",
            owner=f"{FILE}::f",
            branches=[Branch(outcome="failed", line=line, other_lines=others)],
        )

    (merged,) = _merge_junctions([junction(5, []), junction(9, [12]), junction(5, [])])
    assert [(b.line, b.other_lines) for b in merged.branches] == [(5, [9, 12])]


MARKED = """\
import logging

_logger = logging.getLogger("m")


def f(job):
    if job is None:
        tmp_id = None
    else:
        tmp_id = job.PandaID
    tmp_log = LogWrapper(_logger, f"PandaID={tmp_id}")
    if job is None:
        return
    tmp_log.debug("start")  # P
    job.jobStatus = "activated"  # A


def g(job, other):
    tmp_id = job.PandaID
    tmp_log = LogWrapper(_logger, f"PandaID={tmp_id}")
    tmp_log.debug("start")  # Q
    job = other
    job.jobStatus = "activated"  # B
"""


def test_a_mark_names_the_written_row_where_the_logger_is_made_after_its_key(
    tmp_path: Path,
) -> None:
    """``activateJob`` makes its logger with ``f"PandaID={tmp_id}"`` after ``tmp_id = job.PandaID``, and every
    line it prints carries that mark: the mark names the job the arm writes.  ``tmp_id = None`` is on no run
    that reaches the arm, which the same ``if job is None`` leaves.  Where ``job`` is bound again before the arm,
    the mark names another job: the hole is said, not held, with why, so that no name means no hole reads the key."""
    fragment = _build(tmp_path, MARKED, ("f", "A"), ("g", "B"))

    assert _branch(fragment, "A").must_names == [
        MustName(
            line=_line(MARKED, "P"),
            expression="tmp_id",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert _branch(fragment, "B").must_names == [
        MustName(
            line=_line(MARKED, "Q"),
            expression="tmp_id",
            column="JobSpec.PandaID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_MARK,
        )
    ]


SQL_ARM = """\
import logging

_logger = logging.getLogger("m")


def h(self, jediTaskID, status):
    tmp_log = LogWrapper(_logger, f"<jediTaskID={jediTaskID}>")
    tmp_log.debug(f"set {status} for {jediTaskID}")  # S
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # K
    varMap[":status"] = status  # W
    self.cur.execute(SQL, varMap)  # X


def k(self, jediTaskID, status):
    tmp_log = LogWrapper(_logger, f"<jediTaskID={jediTaskID}>")
    tmp_log.debug(f"set {status} for {jediTaskID}")  # T
    jediTaskID = int(jediTaskID)
    varMap = {":jediTaskID": jediTaskID}  # L
    varMap[":status"] = status  # V
    self.cur.execute(SQL, varMap)  # Y
"""


def _term(
    owner: str, ran: str, writes: str, filled: str, text: str = SQL_ARM
) -> KeyFrom:
    """``jediTaskID=:jediTaskID`` of the UPDATE *owner* runs at *ran*, writing the status at *writes*."""
    return KeyFrom(
        owner=f"{FILE}::{owner}",
        file=FILE,
        statement=_line(text, ran),
        table="JEDI_Tasks",
        term="jediTaskID=:jediTaskID",
        writes={"JediTaskSpec.status": [_line(text, writes)]},
        sources=[
            KeySource(
                kind="parameter",
                line=_line(text, filled),
                name="jediTaskID",
                paths=["()"],
            )
        ],
    )


def test_an_sql_arm_is_named_by_what_its_statement_s_key_bind_is_filled_with(
    tmp_path: Path,
) -> None:
    """An SQL arm fills a bind of a statement whose ``WHERE jediTaskID=:jediTaskID`` names the rows it writes: a
    must print holding what that bind is filled with -- the message's hole, the mark's -- names them, where the
    print and the fill hold one value.  Bound again between the print and the fill, it names another task: the
    holes are said, not held, with why."""
    fragment = _build(
        tmp_path,
        SQL_ARM,
        ("h", "W"),
        ("k", "V"),
        subject="JediTaskSpec.status",
        key_froms=(_term("h", "X", "W", "K"), _term("k", "Y", "V", "L")),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )

    named = _branch(fragment, "W").must_names
    assert named is not None
    assert sorted((one.expression, one.column, one.row, one.part) for one in named) == [
        ("jediTaskID", "JediTaskSpec.jediTaskID", MUST_ROW_WRITTEN, MUST_PART_MARK),
        ("jediTaskID", "JediTaskSpec.jediTaskID", MUST_ROW_WRITTEN, MUST_PART_MESSAGE),
    ]
    unshown = _branch(fragment, "V").must_names
    assert unshown is not None
    assert sorted((one.expression, one.row, one.why, one.part) for one in unshown) == [
        ("jediTaskID", "", mustprints.WHY_KEY_UNSHOWN, MUST_PART_MARK),
        ("jediTaskID", "", mustprints.WHY_KEY_UNSHOWN, MUST_PART_MESSAGE),
    ]


BIND_MAP = """\
import logging

_logger = logging.getLogger("m")


def p(self, jediTaskID, status):
    tmp_log = LogWrapper(_logger, "<p>")
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # K
    varMap[":status"] = status  # W
    tmp_log.debug(f"UPDATE T SET status=:status WHERE jediTaskID=:jediTaskID {str(varMap)}")  # P
    self.cur.execute(SQL, varMap)  # X


def q(self, jediTaskID, status):
    tmp_log = LogWrapper(_logger, "<q>")
    varMap = {}
    tmp_log.debug(f"UPDATE T SET status=:status WHERE jediTaskID=:jediTaskID {str(varMap)}")  # Q
    varMap[":jediTaskID"] = jediTaskID  # L
    varMap[":status"] = status  # V
    self.cur.execute(SQL, varMap)  # Y
"""


def test_a_printed_bind_map_names_the_rows_where_it_holds_the_key_bind_the_statement_runs_with(
    tmp_path: Path,
) -> None:
    """``tmp_log.debug(sql + str(varMap))`` prints the map the statement runs with, after the arm's line fills the
    status bind and before the statement writes the row: a must print.  Where its ``:jediTaskID`` entry
    is filled before the print and not again before the run, the printed map names the task (part ``bind``).
    Printed before the entry is filled, it does not hold it: said, not held, with why."""
    fragment = _build(
        tmp_path,
        BIND_MAP,
        ("p", "W"),
        ("q", "V"),
        subject="JediTaskSpec.status",
        key_froms=(
            _term("p", "X", "W", "K", BIND_MAP),
            _term("q", "Y", "V", "L", BIND_MAP),
        ),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )

    # The print comes after the line filling the status bind, and before the statement runs: on the way to the write.
    assert _branch(fragment, "W").must_prints == [_line(BIND_MAP, "P")]
    assert _branch(fragment, "W").must_names == [
        MustName(
            line=_line(BIND_MAP, "P"),
            expression="str(varMap)",
            column="JediTaskSpec.jediTaskID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_BIND,
            bind=":jediTaskID",
        )
    ]
    assert _branch(fragment, "V").must_names == [
        MustName(
            line=_line(BIND_MAP, "Q"),
            expression="str(varMap)",
            column="JediTaskSpec.jediTaskID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_BIND,
            bind=":jediTaskID",
        )
    ]


UNREAD_MARK = """\
import logging

_logger = logging.getLogger("m")


def u(self, job, varMap):
    tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")
    self.logger.debug(f"start {job.jobStatus}")  # U
    tmp_log.debug(f"map {str(varMap)}")  # M
    job.jobStatus = "activated"  # C


def w(self, job):
    tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")
    tmp_log.debug("start")  # R
    job.jobStatus = "activated"  # D
"""


def test_names_are_read_whole_where_every_must_print_s_message_mark_and_bind_map_is_read(
    tmp_path: Path,
) -> None:
    """With names read whole, ``[]`` says no must print reads the key; a must print through a logger whose mark this
    reading cannot follow -- ``self.logger``, made elsewhere -- or printing a map neither a statement of the arm runs
    with nor read entry by entry where it is printed leaves the names short of whole."""
    fragment = _build(tmp_path, UNREAD_MARK, ("u", "C"), ("w", "D"))
    marked = _build(tmp_path / "marked", MARKED, ("f", "A"), ("g", "B"))

    assert _branch(fragment, "C").must_names_whole is False
    assert _branch(fragment, "D").must_names_whole is True
    assert [one.part for one in _branch(fragment, "D").must_names or []] == [
        MUST_PART_MARK
    ]
    assert _branch(marked, "A").must_names_whole is True
    assert _branch(marked, "B").must_names_whole is True


OTHER_MAP = """\
import logging

_logger = logging.getLogger("m")


def a(self, jediTaskID, status, mode):
    tmp_log = LogWrapper(_logger, "<a>")
    actions = {"mode": mode, "status": status}
    tmp_log.debug(f"start {actions}")  # A
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # K
    varMap[":status"] = status  # W
    self.cur.execute(SQL, varMap)  # X


def b(self, jediTaskID, status):
    tmp_log = LogWrapper(_logger, "<b>")
    extra = {}
    extra["task"] = jediTaskID
    tmp_log.debug(f"start {extra}")  # B
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # L
    varMap[":status"] = status  # V
    self.cur.execute(SQL, varMap)  # Y


def c(self, jediTaskID, status, other):
    tmp_log = LogWrapper(_logger, "<c>")
    extra = {}
    extra.update(other)
    tmp_log.debug(f"start {extra}")  # C
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # M
    varMap[":status"] = status  # U
    self.cur.execute(SQL, varMap)  # Z
"""


def test_a_printed_map_other_than_the_statement_s_is_read_by_the_entries_its_print_records(
    tmp_path: Path,
) -> None:
    """A must print printing a map the statement does not run with is read by the entries the print's record holds
    (:attr:`SkeletonHole.entries`), as upsert_workflow_entities' ``f"start, actions={actions_dict}"``: every key
    spelled, it is read whole -- none holding the task, no name; ``extra["task"] = jediTaskID`` a name, said with
    why (the entry is not followed to the write).  Entries the source does not spell (``extra.update(other)``)
    leave the names short of whole."""
    fragment = _build(
        tmp_path,
        OTHER_MAP,
        ("a", "W"),
        ("b", "V"),
        ("c", "U"),
        subject="JediTaskSpec.status",
        key_froms=(
            _term("a", "X", "W", "K", OTHER_MAP),
            _term("b", "Y", "V", "L", OTHER_MAP),
            _term("c", "Z", "U", "M", OTHER_MAP),
        ),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )

    assert _branch(fragment, "W").must_prints == [_line(OTHER_MAP, "A")]
    assert _branch(fragment, "W").must_names == []
    assert _branch(fragment, "W").must_names_whole is True
    assert _branch(fragment, "V").must_names == [
        MustName(
            line=_line(OTHER_MAP, "B"),
            expression="extra",
            column="JediTaskSpec.jediTaskID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_BIND,
            bind="task",
        )
    ]
    assert _branch(fragment, "V").must_names_whole is True
    assert _branch(fragment, "U").must_prints == [_line(OTHER_MAP, "C")]
    assert _branch(fragment, "U").must_names_whole is False


REVERSED = """\
import logging

_logger = logging.getLogger("m")


def r(self, taskSpec, status):
    tmp_log = LogWrapper(_logger, f"<jediTaskID={taskSpec.jediTaskID}>")
    taskID = taskSpec.jediTaskID
    tmp_log.debug("start")  # S
    varMap = {}
    varMap[":jediTaskID"] = taskID  # K
    varMap[":status"] = status  # W
    self.cur.execute(SQL, varMap)  # X
"""


def test_a_hole_reading_what_the_key_s_name_is_bound_to_names_the_rows(
    tmp_path: Path,
) -> None:
    """``taskID = taskSpec.jediTaskID`` fills ``:jediTaskID``, and the mark reads ``taskSpec.jediTaskID``: one
    value through the one binding, as ``ppEventServiceJob``'s ``pandaID = job.PandaID`` under its
    ``PandaID={job.PandaID}`` mark."""
    fragment = _build(
        tmp_path,
        REVERSED,
        ("r", "W"),
        subject="JediTaskSpec.status",
        key_froms=(_term("r", "X", "W", "K", REVERSED),),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )

    assert _branch(fragment, "W").must_names == [
        MustName(
            line=_line(REVERSED, "S"),
            expression="taskSpec.jediTaskID",
            column="JediTaskSpec.jediTaskID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert _branch(fragment, "W").must_names_whole is True


STORED = """\
import logging

_logger = logging.getLogger("m")


def c(self, taskList):
    for jediTaskID, command in taskList:
        tmp_log = LogWrapper(_logger, f" < jediTaskID={jediTaskID} >")
        tmp_log.info("start")  # S
        spec = JediTaskSpec()
        spec.jediTaskID = jediTaskID
        spec.status = "finished"  # A
        self.update(spec)


def d(self, taskList, other):
    for jediTaskID, command in taskList:
        tmp_log = LogWrapper(_logger, f" < jediTaskID={jediTaskID} >")
        tmp_log.info("start")  # T
        jediTaskID = other
        spec = JediTaskSpec()
        spec.jediTaskID = jediTaskID
        spec.status = "finished"  # B
        self.update(spec)
"""


def test_a_mark_holding_what_the_written_key_is_stored_from_names_the_row(
    tmp_path: Path,
) -> None:
    """``TaskCommando.runImpl`` makes a spec, stores ``tmpTaskSpec.jediTaskID = jediTaskID`` and writes its status,
    under the mark ``< jediTaskID={jediTaskID} >``.  The one store of the key's chain takes the mark's value, so the
    mark names the row.  The loop binds ``jediTaskID`` before the mark, and the mark runs before the store: the value
    is the same from the one that runs first to the other, though not the other way round.  Bound again between the
    two, the mark is said with why."""
    fragment = _build(
        tmp_path,
        STORED,
        ("c", "A"),
        ("d", "B"),
        subject="JediTaskSpec.status",
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )

    assert _branch(fragment, "A").must_names == [
        MustName(
            line=_line(STORED, "S"),
            expression="jediTaskID",
            column="JediTaskSpec.jediTaskID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]
    assert _branch(fragment, "B").must_names == [
        MustName(
            line=_line(STORED, "T"),
            expression="jediTaskID",
            column="JediTaskSpec.jediTaskID",
            why=mustprints.WHY_KEY_UNSHOWN,
            part=MUST_PART_MARK,
        )
    ]


AFTER = """\
import logging

_logger = logging.getLogger("m")


def commando(self, tasks, update, oldStatus):
    tmpLog = LogWrapper(_logger, "commando")
    for jediTaskID, commandStr in tasks:
        tmpTaskSpec = JediTaskSpec()
        tmpTaskSpec.jediTaskID = jediTaskID
        if commandStr == "reassign":
            tmpTaskSpec.status = oldStatus  # R
            update = False
        if update:
            tmpTaskSpec.status = "done"  # D
        tmpMsg = f"set task_status={tmpTaskSpec.status}"
        tmpLog.info(tmpMsg)  # P
        tmpLog.info(f"jediTaskID={tmpTaskSpec.jediTaskID} done")  # Q
        tmpTaskSpec = JediTaskSpec()
        tmpLog.info(f"next status={tmpTaskSpec.status}")  # N


def reactivate(self, rows, timeoutDate):
    tmpLog = LogWrapper(_logger, "reactivate")
    for jediTaskID, frozenTime in rows:
        timeoutFlag = False
        if frozenTime < timeoutDate:
            timeoutFlag = True
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID  # TK
            varMap[":status"] = "exhausted"  # TO
            sql = SQLTO
        else:
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID  # UK
            varMap[":status"] = "ready"  # TU
            sql = SQLTU
        self.cur.execute(sql, varMap)  # X
        tmpRow = self.cur.rowcount
        if tmpRow > 0:
            if timeoutFlag:
                tmpLog.info(f"jediTaskID={jediTaskID} timeout")  # A
            else:
                tmpLog.info(f"jediTaskID={jediTaskID} action=reactivate")  # B
    tmpLog.debug("done")  # E
"""

TASKS = {**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}}


def _after(fragment: MapFragment, marker: str) -> dict[str, tuple[list[tuple[str, str, str]], bool, bool]]:
    """The arm's after prints by marker: names as (expression, column, row), rebound, every way."""
    branch = _branch(fragment, marker)
    assert branch.after_prints is not None, branch.must_hole
    markers = {number: held.rsplit("# ", 1)[-1] for number, held in enumerate(AFTER.splitlines(), 1) if "  # " in held}
    return {
        markers[one.line]: ([(name.expression, name.column, name.row) for name in one.names], one.rebound, one.every_way)
        for one in branch.after_prints
    }


def test_a_print_after_an_arm_names_what_it_wrote_where_nothing_between_changes_it(tmp_path: Path) -> None:
    """``set task_status={tmpTaskSpec.status}`` follows the arm on every way and states the value it wrote; the
    store at R reaches the print only on the way that skips the arm, so it is not between them.  After
    ``tmpTaskSpec = JediTaskSpec()`` the spelling holds another object: said with why, and rebound."""
    fragment = _build(tmp_path, AFTER, ("commando", "D"), subject="JediTaskSpec.status", declared=TASKS)
    after = _after(fragment, "D")
    status, task = "JediTaskSpec.status", "JediTaskSpec.jediTaskID"
    assert after == {
        "P": ([("tmpTaskSpec.status", status, MUST_ROW_WRITTEN)], False, True),
        "Q": ([("tmpTaskSpec.jediTaskID", task, MUST_ROW_WRITTEN)], False, True),
        "N": ([("tmpTaskSpec.status", status, "")], True, True),
    }
    (unsaid,) = [one for one in _branch(fragment, "D").after_prints or [] if one.line == _line(AFTER, "N")]
    assert unsaid.names[0].why == mustprints.WHY_REBOUND


def test_an_sql_arm_s_after_prints_follow_its_run_and_not_what_its_own_way_rules_out(tmp_path: Path) -> None:
    """The ``ready`` arm's row is written at the run X; after it, ``if timeoutFlag:`` is decided by the ``False``
    the turn binds, so only ``action=reactivate`` follows, naming the row by the key the bind is filled with, and
    ``done`` past the loop.  Neither follows every way: the row count test, the loop's later turns."""
    key = KeyFrom(
        owner=f"{FILE}::reactivate",
        file=FILE,
        statement=_line(AFTER, "X"),
        table="JEDI_Tasks",
        term="jediTaskID=:jediTaskID",
        writes={"JediTaskSpec.status": [_line(AFTER, "TU")]},
        sources=[KeySource(kind="loop", line=_line(AFTER, "UK"), name="jediTaskID", paths=["()"])],
    )
    fragment = _build(
        tmp_path, AFTER, ("reactivate", "TU"), subject="JediTaskSpec.status", key_froms=(key,), declared=TASKS
    )
    assert _after(fragment, "TU") == {
        "B": ([("jediTaskID", "JediTaskSpec.jediTaskID", MUST_ROW_WRITTEN)], False, False),
        "E": ([], False, False),
    }


def test_two_keys_naming_one_column_give_a_hole_one_name(tmp_path: Path) -> None:
    """Two terms of the statements a line fills can name one column with one value: the hole is one name, in the
    must names and in the after prints' names alike."""
    fragment = _build(
        tmp_path,
        SQL_ARM,
        ("h", "W"),
        subject="JediTaskSpec.status",
        key_froms=(_term("h", "X", "W", "K"), _term("h", "X", "W", "K")),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "status"}},
    )
    branch = _branch(fragment, "W")
    named = [(one.line, one.expression, one.column, one.part) for one in branch.must_names or []]
    assert named and len(named) == len(set(named))


MADE = """\
import logging

_logger = logging.getLogger("m")


class JediTaskSpec(object):
    attributes = ("jediTaskID", "status", "attemptNr")
    _zeroAttrs = ("attemptNr",)

    def __init__(self):
        for attr in self.attributes:
            if attr in self._zeroAttrs:
                object.__setattr__(self, attr, 0)
            else:
                object.__setattr__(self, attr, None)


def made(self, tasks):
    for jediTaskID in tasks:
        tmpTaskSpec = JediTaskSpec()  # NEW
        tmpTaskSpec.status = "done"  # S
        tmpTaskSpec.attemptNr = 3  # Z


def either(self, task, spec):
    if task:
        tmpTaskSpec = JediTaskSpec()
    else:
        tmpTaskSpec = spec
    tmpTaskSpec.status = "done"  # E
"""


def test_an_arm_on_an_object_its_function_makes_says_what_the_constructor_left_in_the_field(tmp_path: Path) -> None:
    """``tmpTaskSpec = JediTaskSpec()`` is the only binding reaching the arm: made, ``status`` is ``None`` and
    ``attemptNr`` -- one of ``_zeroAttrs`` -- ``0``, as ``__init__`` stores them.  Where another binding (a spec
    handed in) reaches the arm too, nothing is said."""
    status = _build(tmp_path, MADE, ("made", "S"), ("either", "E"), subject="JediTaskSpec.status", declared=TASKS)
    made = _branch(status, "S").made_before
    assert made is not None and (made.line, made.cls, made.value) == (_line(MADE, "NEW"), "JediTaskSpec", "None")
    assert _branch(status, "E").made_before is None
    zero = _build(tmp_path, MADE, ("made", "Z"), subject="JediTaskSpec.attemptNr", declared=TASKS)
    made = _branch(zero, "Z").made_before
    assert made is not None and made.value == "0"


HELD = """\
import logging

_logger = logging.getLogger("m")


class JediTaskSpec(object):
    attributes = ("jediTaskID", "status")

    def __init__(self):
        for attr in self.attributes:
            object.__setattr__(self, attr, None)


def held(self, tasks, back):
    for jediTaskID in tasks:
        tmpTaskSpec = JediTaskSpec()  # NEW
        tmpTaskSpec.jediTaskID = jediTaskID
        if back:
            tmpTaskSpec.status = "old"  # BACK
        tmpTaskSpec.status = "done"  # S


def packed(self, row):
    job = JediTaskSpec()
    job.pack(row)
    job.status = "done"  # P
"""


def test_a_made_object_s_field_holds_what_its_constructor_left_up_to_the_arm_but_for_the_junction_s_own_arms(
    tmp_path: Path,
) -> None:
    """Between ``tmpTaskSpec = JediTaskSpec()`` and the arm S only the junction's own arm BACK writes ``status``, on
    a way through the ``if``: held, BACK between (the value before S is BACK's there).  ``job.pack(row)`` between
    the construction and P is a call on the object that may store the field: not held."""
    status = _build(tmp_path, HELD, ("held", "S"), others=("BACK",), subject="JediTaskSpec.status", declared=TASKS)
    made = _branch(status, "S").made_before
    assert made is not None and (made.line, made.held, made.arms_between) == (
        _line(HELD, "NEW"),
        True,
        [_line(HELD, "BACK")],
    )
    packed = _build(tmp_path, HELD, ("packed", "P"), subject="JediTaskSpec.status", declared=TASKS)
    made = _branch(packed, "P").made_before
    assert made is not None and (made.held, made.arms_between) == (False, [])


TAKEN = """\
import logging

_logger = logging.getLogger("m")


class JediTaskSpec(object):
    attributes = ("jediTaskID", "userName")

    def resetChangedAttr(self, name):
        self._changedAttrs.pop(name, None)


def checked(self, spec, res):
    skip = False
    if res is None:
        skip = True
    else:
        (spec.userName,) = res  # U
        if spec.userName in ["", None]:
            skip = True
            _logger.error("empty DN")  # ERR
        else:
            spec.resetChangedAttr("userName")  # RESET
    if skip:
        return skip  # RET
    self.update(spec)  # UPD
    return False  # DONE


def kept(self, spec, name):
    spec.userName = name  # K
    self.update(spec)
"""


def test_an_arm_whose_change_a_later_reset_takes_back_says_the_resets_and_where_a_way_leaves_without_one(
    tmp_path: Path,
) -> None:
    """``_check_task_with_unprocessed_inputs``' shape: the arm U (a tuple target) is taken back at RESET on the way
    with a name; the way with an empty one prints ERR and returns at RET with the change in.  The flow reads no
    values, so that way may go on past ``if skip:`` to UPD and DONE too: all three are open, and ERR is on every way
    to them -- a run printing no ERR took the change back.  An arm no reset follows has none."""
    user = _build(tmp_path, TAKEN, ("checked", "U"), ("kept", "K"), subject="JediTaskSpec.userName", declared=TASKS)
    back = _branch(user, "U").taken_back
    assert back is not None and (back.resets, back.open, back.open_prints) == (
        [_line(TAKEN, "RESET")],
        [_line(TAKEN, "RET"), _line(TAKEN, "UPD"), _line(TAKEN, "DONE")],
        [_line(TAKEN, "ERR")],
    )
    assert _branch(user, "K").taken_back is None


def test_what_attach_keeps_lives_only_while_it_runs(tmp_path: Path, monkeypatch) -> None:
    """``_changes_of``, ``_object_sites`` and ``_holds_key`` keep their answers while :func:`mustprints.attach` runs,
    and only then: what was kept outside it was read without the corpus's calls, so attach starts empty and ends
    empty."""
    started: list[bool] = []
    attach = mustprints._attach

    def watched(*args, **kwargs):
        started.append(all(not kept for kept in mustprints._KEPT))
        found = attach(*args, **kwargs)
        started.append(any(kept for kept in mustprints._KEPT))
        return found

    monkeypatch.setattr(mustprints, "_attach", watched)
    mustprints._CHANGES[(0, "job", "PandaID")] = (object(), None)  # type: ignore[assignment]
    _build(tmp_path, NAMES, ("plain", "A1"), ("rebound", "A2"), ("stored", "A3"))

    assert started == [True, True]
    assert all(not kept for kept in mustprints._KEPT)


def test_a_chain_is_asked_by_its_spelling_and_handed_a_copy() -> None:
    """Two nodes spelling one chain in one function ask one question: the answer kept for the first is the second's,
    the same as reading it again, and a caller changing the list it is handed changes nothing kept."""
    module = ast.parse(NAMES)
    pathcond.attach_parents(module)
    func = next(node for node in ast.walk(module) if isinstance(node, ast.FunctionDef) and node.name == "stored")
    stored = NAMES.splitlines().index("    job.PandaID = 7") + 1
    first, second = (ast.parse("job", mode="eval").body for _ in range(2))
    try:
        found = mustprints._changes_of(func, first, "PandaID")
        assert found is not None and stored in [one.lineno for one in found]
        found.clear()
        again = mustprints._changes_of(func, second, "PandaID")
        assert again == mustprints._read_changes(func, second, "PandaID") and stored in [one.lineno for one in again]
        rebound = next(
            node for node in ast.walk(module) if isinstance(node, ast.FunctionDef) and node.name == "rebound"
        )
        again_bound = NAMES.splitlines().index("    job = other") + 1
        assert [one.lineno for one in mustprints._object_sites(rebound, first)] == [again_bound]
        assert mustprints._object_sites(rebound, second) == mustprints._read_object_sites(rebound, second)
    finally:
        for kept in mustprints._KEPT:
            kept.clear()


#: MI: pin s' CoreUtils.create_shards (CoreUtils.py 645-667) and EntityModule.reassignShare (entity_module.py
#: 431-541), whole; the markers are the lines pin s' records name.
REASSIGN = r'''
from typing import Any, Generator, TypeVar

_ShardElement = TypeVar("_ShardElement")


def create_shards(input_list: list[_ShardElement], size: int) -> Generator[list[_ShardElement], None, None]:
    """
    Partitions input into shards of a given size for bulk operations.
    @author: Miguel Branco in DQ2 Site Services code

    Args:
        input_list (list): list to be partitioned
        size (int): size of the shards

    Returns:
        list: list of shards

    """
    shard, i = [], 0
    for element in input_list:
        shard.append(element)
        i += 1
        if i == size:
            yield shard
            shard, i = [], 0

    if i > 0:
        yield shard


class EntityModule:
    def reassignShare(self, jedi_task_ids: list[int], gshare: str, reassign_running: bool) -> tuple[int, str | None]:
        """
        Will reassign all tasks and their jobs that have not yet completed to specified share
        @param jedi_task_ids: task ids
        @param gshare: dest share
        @param reassign_running: whether to reassign running jobs
        """

        comment = " /* DBProxy.reassignShare */"
        tmp_log = self.create_tagged_logger(comment)
        tmp_log.debug(f"Start reassigning {jedi_task_ids} to gshare={gshare} and reassign_running={reassign_running}")  # MI_P

        try:
            if not self.is_valid_share(gshare):
                error_msg = f"Share {gshare} is not a leave share "
                tmp_log.debug(error_msg)
                ret_val = 1, error_msg
                tmp_log.debug(error_msg)
                return ret_val

            # begin transaction
            self.conn.begin()

            # update in shards of 100 task ids
            for shard in create_shards(jedi_task_ids, 100):
                # Prepare the bindings
                var_map: dict[str, Any] = {}
                shard_taskid_set = set()
                i = 0
                for _task_id in shard:
                    jedi_task_id = int(_task_id)
                    var_map[f":jtid{i}"] = jedi_task_id  # MI_F1
                    i += 1
                    shard_taskid_set.add(jedi_task_id)
                jtid_bindings = ",".join(f":jtid{i}" for i in range(len(shard_taskid_set)))

                # select only tasks without lock
                sql_tasks_not_locked = f"""
                       SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks
                       WHERE jediTaskID IN ({jtid_bindings}) AND lockedBy IS NULL
                       """

                self.cur.execute(sql_tasks_not_locked + comment, var_map)  # MI_S
                res = self.cur.fetchall()

                # Update the bindings and prepare var map
                var_map = {":gshare": gshare}  # MI_A
                good_taskid_set = set()
                i = 0
                for (_task_id,) in res:
                    jedi_task_id = int(_task_id)
                    var_map[f":jtid{i}"] = jedi_task_id  # MI_F2
                    i += 1
                    good_taskid_set.add(jedi_task_id)
                jtid_bindings = ",".join(f":jtid{i}" for i in range(len(good_taskid_set)))
                locked_taskid_set = shard_taskid_set - good_taskid_set
                if locked_taskid_set:
                    tmp_log.debug(f"skip locked tasks: {','.join([str(i) for i in locked_taskid_set])}")

                # Skip if there are no tasks to update
                if not jtid_bindings:
                    continue

                # update the task
                sql_task = f"""
                       UPDATE ATLAS_PANDA.jedi_tasks set gshare=:gshare
                       WHERE jeditaskid IN ({jtid_bindings})
                       """

                self.cur.execute(sql_task + comment, var_map)  # MI_T
                tmp_log.debug(f"""set tasks {",".join([str(i) for i in good_taskid_set])} to gshare={gshare}""")  # MI_D

                var_map[":pending"] = "pending"
                var_map[":defined"] = "defined"
                var_map[":assigned"] = "assigned"
                var_map[":waiting"] = "waiting"
                var_map[":activated"] = "activated"
                jobstatus = ":pending, :defined, :assigned, :waiting, :activated"

                # add running status in case these jobs also need to be reassigned
                if reassign_running:
                    jobstatus = f"{jobstatus}, :running, :starting"
                    var_map[":running"] = "running"
                    var_map[":starting"] = "starting"

                # update the jobs
                sql_jobs = """
                       UPDATE ATLAS_PANDA.{0} set gshare=:gshare
                       WHERE jeditaskid IN ({1})
                       AND jobstatus IN ({2})
                       """

                for table in ["jobsactive4", "jobsdefined4"]:
                    self.cur.execute(  # MI_J
                        sql_jobs.format(table, jtid_bindings, jobstatus) + comment,
                        var_map,
                    )

            # commit
            if not self._commit():
                raise RuntimeError("Commit error")

            tmp_log.debug("done")
            return 0, None

        except Exception:
            # roll back
            self._rollback()
            # dump error
            self.dump_error_message(tmp_log)
            return -1, None
'''
#: As the build spells it: the module does not repeat the name, so the class is not spelled (calls.spells); the
#: prints' owner spells it.
MI_OWNER = "reassignShare"
MI_DECLARED = {
    **DECLARED,
    "JediTaskSpec": {"jediTaskID", "gshare"},
    "JobSpec": {"PandaID", "jediTaskID", "gshare"},
}


def _reassign_terms() -> tuple[KeyFrom, KeyFrom, KeyFrom]:
    """reassignShare's IN lists as pin s' build records them (x57s): its SELECT's over the parameter's shards, and
    the task and jobs UPDATEs' over the SELECT's rows."""
    owner = f"{FILE}::{MI_OWNER}"
    selected = _line(REASSIGN, "MI_S")
    read = KeyFrom(
        owner=owner,
        file=FILE,
        statement=selected,
        table="JEDI_Tasks",
        term="jediTaskID IN (:jtid__in)",
        each_element=True,
        reads=True,
        sources=[KeySource(kind="parameter", line=_line(REASSIGN, "MI_F1"), name="jedi_task_ids", paths=["[*]"])],
    )

    def update(attr: str, table: str, ran: str, same: bool) -> KeyFrom:
        return KeyFrom(
            owner=owner,
            file=FILE,
            statement=_line(REASSIGN, ran),
            table=table,
            term="jeditaskid IN (:jtid__in)",
            each_element=True,
            writes={attr: [_line(REASSIGN, "MI_A")]},
            sources=[
                KeySource(
                    kind="rows",
                    line=_line(REASSIGN, "MI_F2"),
                    name=f"panda:{owner}@{selected}",
                    paths=["()"],
                    column="jedi_tasks.jeditaskid",
                    same_rows=same,
                    site_line=selected,
                    site_owner=owner,
                )
            ],
        )

    return (
        read,
        update("JediTaskSpec.gshare", "jedi_tasks", "MI_T", True),
        update("JobSpec.gshare", "jobsactive4", "MI_J", False),
    )


def test_a_printed_list_whose_elements_fill_the_statement_s_in_list_names_its_rows(tmp_path: Path) -> None:
    """reassignShare prints ``jedi_task_ids`` first (walk w18: on every route before the jobs UPDATE, and a written
    job's task is always in it).  Its task and jobs UPDATEs' ``jeditaskid IN`` are filled from the rows of its
    SELECT, whose ``jediTaskID IN`` is filled from the parameter's shards: the list the print holds, nothing between
    changing it -- ``create_shards`` reads it -- names the rows, part ``element``.  Without the corpus's calls that
    is not shown.  The arm's line fills both UPDATEs: each subject reads its own statement's term and run, so the
    jobs' gshare has the print of the tasks set before the jobs UPDATE too."""
    for subject, column, printed in (
        ("JediTaskSpec.gshare", "JediTaskSpec.jediTaskID", ["MI_P"]),
        ("JobSpec.gshare", "JobSpec.jediTaskID", ["MI_P", "MI_D"]),
    ):
        for with_calls, row, why in ((True, MUST_ROW_WRITTEN, ""), (False, "", mustprints.WHY_KEY_UNSHOWN)):
            fragment = _build(
                tmp_path,
                REASSIGN,
                (MI_OWNER, "MI_A"),
                subject=subject,
                key_froms=_reassign_terms(),
                declared=MI_DECLARED,
                with_calls=with_calls,
            )
            branch = _branch(fragment, "MI_A")
            assert branch.must_prints == [_line(REASSIGN, marker) for marker in printed], branch.must_hole
            assert [(n.line, n.expression, n.column, n.row, n.why, n.part) for n in branch.must_names or []] == [
                (_line(REASSIGN, "MI_P"), "jedi_task_ids", column, row, why, MUST_PART_ELEMENT)
            ], (subject, with_calls)


IN_LISTS = """\
import logging

_logger = logging.getLogger("m")


def ack(self, command_ids):
    tmp_log = LogWrapper(_logger, "<ack>")
    tmp_log.debug(f"ack {command_ids}")  # AP
    var_map = {":acknowledged": "acknowledged"}  # AA
    for i, command_id in enumerate(command_ids):
        var_map[f":command_id{i}"] = command_id  # AF
    self.cur.execute(SQL, var_map)  # AX
    tmp_log.debug(f"acked {command_ids}")  # AD


def get(self, harvester_id):
    tmp_log = LogWrapper(_logger, "<get>")
    self.cur.execute(SQL, {":harvester_id": harvester_id})  # GS
    entries = self.cur.fetchall()
    command_ids = []
    for entry in entries:
        command_ids.append(entry[0])  # GH
    tmp_log.debug(f"command_ids {command_ids}")  # GP
    var_map = {":retrieved": "retrieved"}  # GA
    for i, command_id in enumerate(command_ids):
        var_map[f":command_id{i}"] = command_id  # GF
    self.cur.execute(SQL, var_map)  # GX


def grown(self, command_ids, extra):
    tmp_log = LogWrapper(_logger, "<grown>")
    tmp_log.debug(f"ack {command_ids}")  # NP
    command_ids.append(extra)
    var_map = {":acknowledged": "acknowledged"}  # NA
    for i, command_id in enumerate(command_ids):
        var_map[f":command_id{i}"] = command_id  # NF
    self.cur.execute(SQL, var_map)  # NX


def rebound(self, command_ids, others):
    tmp_log = LogWrapper(_logger, "<rebound>")
    tmp_log.debug(f"ack {command_ids}")  # RP
    command_ids = others
    var_map = {":acknowledged": "acknowledged"}  # RA
    for i, command_id in enumerate(command_ids):
        var_map[f":command_id{i}"] = command_id  # RF
    self.cur.execute(SQL, var_map)  # RX


def other(self, names):
    tmp_log = LogWrapper(_logger, "<other>")
    tmp_log.debug(f"names {names}")  # OP
    var_map = {}
    for i, name in enumerate(names):
        var_map[f":n{i}"] = name  # OF1
    self.cur.execute(SQL, var_map)  # OS
    res = self.cur.fetchall()
    var_map = {":acknowledged": "acknowledged"}  # OA
    for i, (command_id,) in enumerate(res):
        var_map[f":command_id{i}"] = command_id  # OF2
    self.cur.execute(SQL, var_map)  # OX


def again(self, command_ids):
    tmp_log = LogWrapper(_logger, "<again>")
    tmp_log.debug(f"ids {command_ids}")  # QP
    self.cur.execute(SQL, {})  # QS
    res = self.cur.fetchall()
    var_map = {":acknowledged": "acknowledged"}  # QA
    for i, (command_id,) in enumerate(res):
        var_map[f":command_id{i}"] = command_id  # QF
    self.cur.execute(SQL, var_map)  # QX


def marked(self, command_ids):
    tmp_log = LogWrapper(_logger, f"<ids={command_ids}>")
    tmp_log.debug("ack")  # MP
    var_map = {":acknowledged": "acknowledged"}  # MA
    for i, command_id in enumerate(command_ids):
        var_map[f":command_id{i}"] = command_id  # MF
    self.cur.execute(SQL, var_map)  # MX
"""


def _in_term(owner: str, ran: str, arm: str, source: KeySource, term: str = "command_id IN (:command_id__in)") -> KeyFrom:
    """An IN list of HARVESTER_COMMANDS run by *owner* at *ran*: a write of the status at *arm*, or, with no arm, a
    read."""
    return KeyFrom(
        owner=f"{FILE}::{owner}",
        file=FILE,
        statement=_line(IN_LISTS, ran),
        table="HARVESTER_COMMANDS",
        term=term,
        each_element=True,
        reads=not arm,
        writes={"HARVESTER_COMMANDS.status": [_line(IN_LISTS, arm)]} if arm else {},
        sources=[source],
    )


def test_an_in_list_s_key_is_the_list_its_elements_are_taken_from_unchanged_since_the_print(tmp_path: Path) -> None:
    """ackCommands' and getCommands' shapes: a printed parameter whose elements fill the IN list, and a printed list
    the rows' ids are appended to, name the rows (part ``element``).  Appended to or bound again between the print
    and the fill, the list is said with why.  A read whose IN list is on another column, or is filled from its own
    rows, gives the rows no list: no key.  A mark holding the list, and a print after the run, are not read for
    it."""

    def parameter(owner: str, filled: str, name: str = "command_ids") -> KeySource:
        return KeySource(kind="parameter", line=_line(IN_LISTS, filled), name=name, paths=["()"])

    def rows(owner: str, filled: str, read: str, **more) -> KeySource:
        return KeySource(
            kind="rows",
            line=_line(IN_LISTS, filled),
            name=f"panda:{FILE}::{owner}@{_line(IN_LISTS, read)}",
            paths=["[*]"],
            site_line=_line(IN_LISTS, read),
            site_owner=f"{FILE}::{owner}",
            **more,
        )

    key_froms = (
        _in_term("ack", "AX", "AA", parameter("ack", "AF")),
        _in_term("get", "GX", "GA", rows("get", "GF", "GS", column_unread="no item", through_hand_ons=[_line(IN_LISTS, "GH")])),
        _in_term("grown", "NX", "NA", parameter("grown", "NF")),
        _in_term("rebound", "RX", "RA", parameter("rebound", "RF")),
        _in_term("other", "OS", "", parameter("other", "OF1", "names"), term="name IN (:n__in)"),
        _in_term("other", "OX", "OA", rows("other", "OF2", "OS", column="harvester_commands.command_id")),
        # A read whose own rows fill its IN list: met again on the way.
        _in_term("again", "QS", "", rows("again", "QF", "QS", column="harvester_commands.command_id")),
        _in_term("again", "QX", "QA", rows("again", "QF", "QS", column="harvester_commands.command_id")),
        _in_term("marked", "MX", "MA", parameter("marked", "MF")),
    )
    fragment = _build(
        tmp_path,
        IN_LISTS,
        ("ack", "AA"),
        ("get", "GA"),
        ("grown", "NA"),
        ("rebound", "RA"),
        ("other", "OA"),
        ("again", "QA"),
        ("marked", "MA"),
        subject="HARVESTER_COMMANDS.status",
        key_froms=key_froms,
        with_calls=True,
    )
    column = "HARVESTER_COMMANDS.command_id"
    said = {
        marker: [(n.line, n.expression, n.column, n.row, n.why, n.part) for n in branch.must_names]
        for marker in ("AA", "GA", "NA", "RA", "MA")
        for branch in [_branch(fragment, marker)]
        if branch.must_names is not None
    }
    unshown = ("", mustprints.WHY_KEY_UNSHOWN, MUST_PART_ELEMENT)
    assert said == {
        "AA": [(_line(IN_LISTS, "AP"), "command_ids", column, MUST_ROW_WRITTEN, "", MUST_PART_ELEMENT)],
        "GA": [(_line(IN_LISTS, "GP"), "command_ids", column, MUST_ROW_WRITTEN, "", MUST_PART_ELEMENT)],
        "NA": [(_line(IN_LISTS, "NP"), "command_ids", column, *unshown)],
        "RA": [(_line(IN_LISTS, "RP"), "command_ids", column, *unshown)],
        "MA": [],
    }
    assert _branch(fragment, "OA").must_hole == _branch(fragment, "QA").must_hole == mustprints.NAMES_NO_KEY
    after = _branch(fragment, "AA").after_prints
    assert after is not None and [one.line for one in after] == [_line(IN_LISTS, "AD")]
    assert after[0].names == []


#: MW: pin s' MiscStandaloneModule.changeTaskPriorityPanda (misc_standalone_module.py), whole, with the logger it
#: makes (base_module.py BaseModule.create_tagged_logger, whole): one bind map fills the JEDI task's UPDATE, the jobs'
#: and DEFT's T_TASK's.
PRIORITY = r'''
from typing import Any


class BaseModule:
    # create logger with tag
    def create_tagged_logger(self, comment: str, tag: str | None = None) -> LogWrapper:
        """
        Create logger from function comment and tag

        param comment: comment of the function
        param tag: tag to add to the method name
        return: logger
        """
        method_name = comment.split(" ")[-2].split(".")[-1]
        if tag is None:
            tag = naive_utcnow().strftime("%Y-%m-%d/%H:%M:%S.%f")
        method_name += f" < {tag} >"
        tmp_log = LogWrapper(self._log_stream, method_name)
        return tmp_log


class MiscStandaloneModule(BaseModule):
    def changeTaskPriorityPanda(self, jediTaskID: int, newPriority: int) -> int | None:
        comment = " /* DBProxy.changeTaskPriorityPanda */"
        tmp_log = self.create_tagged_logger(comment, f"<jediTaskID={jediTaskID}>")  # CP_L
        tmp_log.debug(f"newPrio={newPriority}")
        try:
            # sql to update JEDI task table
            sqlT = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET currentPriority=:newPriority WHERE jediTaskID=:jediTaskID "
            # sql to update DEFT task table
            schemaDEFT = panda_config.schemaDEFT
            sqlD = f"UPDATE {schemaDEFT}.T_TASK SET current_priority=:newPriority,timestamp=CURRENT_DATE WHERE taskid=:jediTaskID "
            # update job priorities
            sqlJ = "UPDATE ATLAS_PANDA.{0} SET currentPriority=:newPriority WHERE jediTaskID=:jediTaskID "
            # start transaction
            self.conn.begin()
            # select
            self.cur.arraysize = 10
            varMap: dict[str, Any] = {}
            varMap[":jediTaskID"] = jediTaskID  # CP_K
            varMap[":newPriority"] = newPriority  # CP_A
            # update JEDI
            self.cur.execute(sqlT + comment, varMap)  # CP_T
            nRow: int = self.cur.rowcount
            if nRow == 1:
                # update jobs
                for tableName in ["jobsActive4", "jobsDefined4"]:
                    self.cur.execute(sqlJ.format(tableName) + comment, varMap)  # CP_J
            # update DEFT
            self.cur.execute(sqlD + comment, varMap)  # CP_D
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            tmp_log.debug(f"done with {nRow}")
            return nRow
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmp_log)
            return None
'''


def _priority_terms() -> tuple[KeyFrom, ...]:
    """The three UPDATEs' row terms as pin s' build keeps them: each filled at CP_K from the parameter, each writing
    its subject at the arm CP_A."""
    owner = f"{FILE}::changeTaskPriorityPanda"

    def term(ran: str, table: str, text: str, subject: str) -> KeyFrom:
        return KeyFrom(
            owner=owner,
            file=FILE,
            statement=_line(PRIORITY, ran),
            table=table,
            term=text,
            writes={subject: [_line(PRIORITY, "CP_A")]},
            sources=[KeySource(kind="parameter", line=_line(PRIORITY, "CP_K"), name="jediTaskID", paths=["()"])],
        )

    return (
        term("CP_T", "JEDI_Tasks", "jediTaskID=:jediTaskID", "JediTaskSpec.currentPriority"),
        term("CP_J", "jobsActive4", "jediTaskID=:jediTaskID", "JobSpec.currentPriority"),
        term("CP_D", "T_TASK", "taskid=:jediTaskID", "T_TASK.current_priority"),
    )


def test_an_sql_arm_reads_the_terms_of_the_statements_writing_its_subject(tmp_path: Path) -> None:
    """changeTaskPriorityPanda's arm fills one bind map for three UPDATEs.  The jobs' currentPriority is named by the
    jobs UPDATE's ``jediTaskID`` term alone: DEFT's ``taskid=:jediTaskID`` names a T_TASK row, and JobSpec's own
    ``taskID`` attribute is no column that statement keys."""
    fragment = _build(
        tmp_path,
        PRIORITY,
        ("changeTaskPriorityPanda", "CP_A"),
        subject="JobSpec.currentPriority",
        key_froms=_priority_terms(),
        declared={**DECLARED, "JobSpec": {"PandaID", "jediTaskID", "taskID", "currentPriority"}},
    )
    branch = _branch(fragment, "CP_A")
    assert sorted({(n.expression, n.column, n.row, n.part) for n in branch.must_names or []}) == [
        ("jediTaskID", "JobSpec.jediTaskID", MUST_ROW_WRITTEN, MUST_PART_MARK)
    ], branch.must_hole


#: MiscStandaloneModule.changeTaskPriorityPanda as pin s writes it (120-140), cut: the logger marked with the task, the
#: new priority printed, the key bind and the priority bind filled from the parameters, the JEDI_Tasks UPDATE run.
SV_PRIORITY = """\
import logging

_logger = logging.getLogger("m")


def changeTaskPriorityPanda(self, jediTaskID, newPriority):
    comment = " /* DBProxy.changeTaskPriorityPanda */"
    tmp_log = self.create_tagged_logger(comment, f"<jediTaskID={jediTaskID}>")
    tmp_log.debug(f"newPrio={newPriority}")  # P
    sqlT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET currentPriority=:newPriority WHERE jediTaskID=:jediTaskID "
    self.conn.begin()
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # K
    varMap[":newPriority"] = newPriority  # W
    self.cur.execute(sqlT + comment, varMap)  # X
"""

#: JobComplexModule.archiveJob as pin s writes it (1495-1509), cut: the HS06 seconds and the gCO2 values computed,
#: printed, and set on the job where not None.
SV_ARCHIVE = """\
import logging

_logger = logging.getLogger("m")


def archiveJob(self, job, fromJobsDefined):
    tmp_log = self.create_tagged_logger(" /* DBProxy.archiveJob */", f"PandaID={job.PandaID}")
    hs06sec = self.calculate_hs06sec(job)
    tmp_log.debug(f"calculated hs06sec {hs06sec}")  # P
    if hs06sec is not None:
        job.hs06sec = hs06sec  # A
    gco2_regional, gco2_global = get_entity_module(self).set_co2_emissions(job.PandaID, in_active=True)
    tmp_log.debug(f"calculated gCO2 regional {gco2_regional} and global {gco2_global}")  # Q
    if gco2_regional is not None:
        job.gco2_regional = gco2_regional  # B
"""


def _sv_priority_term(text: str) -> KeyFrom:
    """``jediTaskID=:jediTaskID`` of the UPDATE at X, writing the priority at W, its bind filled at K."""
    return KeyFrom(
        owner=f"{FILE}::changeTaskPriorityPanda",
        file=FILE,
        statement=_line(text, "X"),
        table="JEDI_Tasks",
        term="jediTaskID=:jediTaskID",
        writes={"JediTaskSpec.currentPriority": [_line(text, "W")]},
        sources=[KeySource(kind="parameter", line=_line(text, "K"), name="jediTaskID", paths=["()"])],
    )


def _sv_values(fragment: MapFragment) -> list[tuple[str, str, str, str, str]]:
    (branch,) = [b for j in fragment.junctions for b in j.branches]
    assert branch.must_names is not None, branch.must_hole
    return sorted(
        (one.expression, one.column, one.row, one.why, one.value) for one in branch.must_names if one.value
    )


def test_a_print_of_the_value_an_sql_arm_binds_names_the_value_written(tmp_path: Path) -> None:
    """``newPrio={newPriority}`` before ``varMap[":newPriority"] = newPriority``: the line says the priority the run
    set.  It names no row."""
    fragment = _build(
        tmp_path,
        SV_PRIORITY,
        ("changeTaskPriorityPanda", "W"),
        subject="JediTaskSpec.currentPriority",
        key_froms=(_sv_priority_term(SV_PRIORITY),),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "currentPriority"}},
        outcomes={"W": "runtime(newPriority)"},
    )
    assert _sv_values(fragment) == [("newPriority", "JediTaskSpec.currentPriority", "", "", MUST_VALUE_WRITTEN)]


@pytest.mark.parametrize(
    ("label", "old", "new"),
    [
        (
            "the value bound again between",
            '    self.conn.begin()\n',
            '    self.conn.begin()\n    newPriority = min(newPriority, 1000)\n',
        ),
        (
            "a bind map's literal",
            '    varMap = {}\n    varMap[":jediTaskID"] = jediTaskID  # K\n    varMap[":newPriority"] = newPriority  # W\n',
            '    varMap = {":jediTaskID": jediTaskID, ":newPriority": newPriority}  # W\n',
        ),
    ],
)
def test_a_value_bound_again_after_its_print_is_said_with_why(label: str, old: str, new: str, tmp_path: Path) -> None:
    """Bound again between the print and the bind, the printed priority may not be the one written: said with why.
    Filled in the bind map's literal (reassignShare's ``var_map = {":gshare": gshare}``), it is the same value."""
    text = SV_PRIORITY.replace(old, new)
    assert text != SV_PRIORITY
    key = "W" if label == "a bind map's literal" else "K"
    fragment = _build(
        tmp_path,
        text,
        ("changeTaskPriorityPanda", "W"),
        subject="JediTaskSpec.currentPriority",
        key_froms=(
            KeyFrom(
                owner=f"{FILE}::changeTaskPriorityPanda",
                file=FILE,
                statement=_line(text, "X"),
                table="JEDI_Tasks",
                term="jediTaskID=:jediTaskID",
                writes={"JediTaskSpec.currentPriority": [_line(text, "W")]},
                sources=[KeySource(kind="parameter", line=_line(text, key), name="jediTaskID", paths=["()"])],
            ),
        ),
        declared={**DECLARED, "JediTaskSpec": {"jediTaskID", "currentPriority"}},
        outcomes={"W": "runtime(newPriority)"},
    )
    why = mustprints.WHY_VALUE_UNSHOWN if label == "the value bound again between" else ""
    assert _sv_values(fragment) == [("newPriority", "JediTaskSpec.currentPriority", "", why, MUST_VALUE_WRITTEN)]


@pytest.mark.parametrize(("arm", "subject", "value", "print_"), [("A", "JobSpec.hs06sec", "hs06sec", "P"), ("B", "JobSpec.gco2_regional", "gco2_regional", "Q")])
def test_a_print_of_the_value_an_attribute_arm_sets_names_the_value_written(
    arm: str, subject: str, value: str, print_: str, tmp_path: Path
) -> None:
    """``calculated hs06sec {hs06sec}`` before ``job.hs06sec = hs06sec``; the gCO2 line before ``job.gco2_regional =
    gco2_regional``.  A literal outcome has no such name."""
    fragment = _build(
        tmp_path,
        SV_ARCHIVE,
        ("archiveJob", arm),
        subject=subject,
        declared={"JobSpec": {"PandaID", "hs06sec", "gco2_regional"}},
        outcomes={arm: f"runtime({value})"},
    )
    assert _sv_values(fragment) == [(value, subject, "", "", MUST_VALUE_WRITTEN)]
    (branch,) = [b for j in fragment.junctions for b in j.branches]
    assert _line(SV_ARCHIVE, print_) in (branch.must_prints or [])
    literal = _build(
        tmp_path,
        SV_ARCHIVE,
        ("archiveJob", arm),
        subject=subject,
        declared={"JobSpec": {"PandaID", "hs06sec", "gco2_regional"}},
    )
    assert _sv_values(literal) == []


#: JediDBProxy insertFilesForDataset_JEDI's dataset status as pin s writes it (1136-1145, 1209-1217), cut: the master
#: dataset's status read where the dataset is not the master, printed, and bound to the status bind where it is known.
SV_MASTER = """\
import logging

logger = logging.getLogger("m")


def insertFilesForDataset_JEDI(self, datasetSpec, jediTaskID):
    tmpLog = MsgWrapper(logger, f"<jediTaskID={jediTaskID}>")
    masterStatus = None
    if not datasetSpec.isMaster():
        self.cur.execute(sqlMS + comment, {":datasetID": datasetSpec.masterID})
        resMS = self.cur.fetchone()
        (masterStatus,) = resMS
    tmpLog.debug(f"masterStatus={masterStatus}")  # P
    varMap = {}
    varMap[":jediTaskID"] = jediTaskID  # K
    if datasetSpec.isMaster() or masterStatus is None:
        tmpLog.debug(f"using datasetSpec.status={datasetSpec.status}")
        varMap[":status"] = datasetSpec.status
    else:
        tmpLog.debug(f"using masterStatus={masterStatus}")  # Q
        varMap[":status"] = masterStatus  # W
    self.cur.execute(sqlU + comment, varMap)  # X
"""


def test_a_print_row_read_with_a_literal_names_no_value(tmp_path: Path) -> None:
    """``masterStatus={masterStatus}`` is also read as the row ``masterStatus={None}``, for the binding to ``None``:
    that hole holds the literal, not the status the arm binds.  The two prints name the value written."""
    fragment = _build(
        tmp_path,
        SV_MASTER,
        ("insertFilesForDataset_JEDI", "W"),
        subject="JediDatasetSpec.status",
        key_froms=(
            KeyFrom(
                owner=f"{FILE}::insertFilesForDataset_JEDI",
                file=FILE,
                statement=_line(SV_MASTER, "X"),
                table="JEDI_Datasets",
                term="jediTaskID=:jediTaskID",
                writes={"JediDatasetSpec.status": [_line(SV_MASTER, "W")]},
                sources=[KeySource(kind="parameter", line=_line(SV_MASTER, "K"), name="jediTaskID", paths=["()"])],
            ),
        ),
        declared={**DECLARED, "JediDatasetSpec": {"jediTaskID", "status"}},
        outcomes={"W": "runtime(masterStatus)"},
    )
    (branch,) = [b for j in fragment.junctions for b in j.branches]
    assert sorted(set(branch.must_prints or []) & {_line(SV_MASTER, "P"), _line(SV_MASTER, "Q")}) == [
        _line(SV_MASTER, "P"),
        _line(SV_MASTER, "Q"),
    ]
    assert _sv_values(fragment) == [
        ("masterStatus", "JediDatasetSpec.status", "", "", MUST_VALUE_WRITTEN),
        ("masterStatus", "JediDatasetSpec.status", "", "", MUST_VALUE_WRITTEN),
    ]


RETURNED = """\
import logging

_logger = logging.getLogger("m")


class Proxy:
    def getvalue_corrector(self, value):
        if isinstance(value, list):
            return value[0]
        return value

    def insert(self, status):
        tmpLog = LogWrapper(_logger, "insert")
        sql = "INSERT INTO ATLAS_DEFT.T_TASK (TASKID,STATUS) VALUES (ATLAS_DEFT.PRODSYS2_TASK_ID_SEQ.nextval,:status) "  # T
        sql += "RETURNING TASKID INTO :jediTaskID"
        varMap = {}
        varMap[":status"] = status  # S
        varMap[":jediTaskID"] = self.cur.var(varNUMBER)
        self.cur.execute(sql, varMap)  # X
        tmpLog.debug("ran")  # M
        val = self.getvalue_corrector(self.cur.getvalue(varMap[":jediTaskID"]))
        jediTaskID = int(val)
        tmpLog.debug(f"inserted new jediTaskID={jediTaskID}")  # A
        other = self.getvalue_corrector(self.cur.getvalue(varMap[":other"]))
        jediTaskID = int(other)
        tmpLog.debug(f"later jediTaskID={jediTaskID}")  # L

    def step(self):
        tmpLog = LogWrapper(_logger, "step")
        sql = "INSERT INTO ATLAS_DEFT.T_TASK (TASKID) VALUES (ATLAS_DEFT.PRODSYS2_TASK_ID_SEQ.nextval) "  # U
        sql += "RETURNING TASKID INTO :jediTaskID"
        varMap = {}
        varMap[":jediTaskID"] = self.cur.var(varNUMBER)
        self.cur.execute(sql, varMap)  # Z
        jedi_task_id = int(self.getvalue_corrector(self.cur.getvalue(varMap[":jediTaskID"])))
        tmpLog.debug(f"queued jediTaskID={jedi_task_id}")  # Q

    def fake(self, jobSpec, fileSpec):
        tmpLog = LogWrapper(_logger, "fake")
        jobSpec.jobStatus = "activated"  # J
        sql = "INSERT INTO ATLAS_PANDA.jobsDefined4 (PandaID,jobStatus) VALUES (ATLAS_PANDA.SEQ.nextval,:jobStatus) "
        sql += "RETURNING PandaID INTO :newPandaID"
        varMap = {}
        varMap[":jobStatus"] = jobSpec.jobStatus
        varMap[":newPandaID"] = self.cur.var(varNUMBER)
        self.cur.execute(sql, varMap)  # Y
        val = self.getvalue_corrector(self.cur.getvalue(varMap[":newPandaID"]))
        jobSpec.PandaID = int(val)
        tmpLog.debug(f"new PandaID={jobSpec.PandaID}")  # C
        val = self.getvalue_corrector(self.cur.getvalue(varMap[":newRowID"]))
        fileSpec.row_ID = int(val)
        tmpLog.debug(f"row={fileSpec.row_ID}")  # D
"""


def _names_after(fragment: MapFragment, marker: str, text: str) -> dict[str, list[tuple[str, str, str, str]]]:
    """The arm's after prints by marker: names as (expression, column, row, why)."""
    branch = _branch(fragment, marker)
    assert branch.after_prints is not None, branch.must_hole
    markers = {number: held.rsplit("# ", 1)[-1] for number, held in enumerate(text.splitlines(), 1) if "  # " in held}
    return {
        markers.get(one.line, str(one.line)): [(name.expression, name.column, name.row, name.why) for name in one.names]
        for one in branch.after_prints
    }


def test_a_print_after_an_insert_names_the_key_its_returning_bind_hands_back(tmp_path: Path) -> None:
    """RI (the querier's u44 ask 2): insertTaskParamsPanda's ``RETURNING TASKID INTO :jediTaskID`` hands the new
    row's key back; ``val = self.getvalue_corrector(self.cur.getvalue(varMap[":jediTaskID"]))`` and ``jediTaskID =
    int(val)`` hold it, so ``inserted new jediTaskID={jediTaskID}`` after the run names T_TASK.taskid of the written
    row -- not the print before the read-back, nor one after the name holds another bind's value.  The branch keeps
    no must names (no term names its row by a bind).  makeFakeCoJumbo's ``jobSpec.PandaID = int(val)`` after
    ``RETURNING PandaID INTO :newPandaID`` makes ``new PandaID={jobSpec.PandaID}`` the written row's key, not the
    key the arm's own reading cannot show, its statement an object's insert.  Another column's arm of a "taskid
    RETURNING" statement names the key as the term spells it, and a hole spelling the read-back itself holds it."""
    insert = KeyFrom(
        owner=f"{FILE}::insert",
        file=FILE,
        statement=_line(RETURNED, "X"),
        table="T_TASK",
        term="taskid RETURNING",
        writes={"T_TASK.taskid": [_line(RETURNED, "T")], "T_TASK.status": [_line(RETURNED, "S")]},
    )
    step = KeyFrom(
        owner=f"{FILE}::step",
        file=FILE,
        statement=_line(RETURNED, "Z"),
        table="T_TASK",
        term="taskid RETURNING",
        writes={"T_TASK.taskid": [_line(RETURNED, "U")]},
    )
    fake = KeyFrom(
        owner=f"{FILE}::fake",
        file=FILE,
        statement=_line(RETURNED, "Y"),
        table="jobsDefined4",
        term="PandaID=jobSpec.PandaID",
        object="jobSpec",
        writes={"JobSpec.jobStatus": [_line(RETURNED, "J")]},
    )
    fragment = _build(
        tmp_path, RETURNED, ("insert", "T"), subject="T_TASK.taskid", key_froms=(insert,), with_calls=True
    )
    assert _branch(fragment, "T").must_names is None
    assert _branch(fragment, "T").must_hole == mustprints.NAMES_NO_KEY
    assert _names_after(fragment, "T", RETURNED) == {
        "M": [],
        "A": [("int(val)", "T_TASK.taskid", MUST_ROW_WRITTEN, "")],
        "L": [],
    }
    fragment = _build(
        tmp_path, RETURNED, ("insert", "S"), subject="T_TASK.status", key_froms=(insert,), with_calls=True
    )
    # Another column's arm of the same statement: the key named as the statement's term spells it.
    assert _names_after(fragment, "S", RETURNED) == {
        "M": [],
        "A": [("int(val)", "T_TASK.taskid", MUST_ROW_WRITTEN, "")],
        "L": [],
    }
    fragment = _build(tmp_path, RETURNED, ("step", "U"), subject="T_TASK.taskid", key_froms=(step,), with_calls=True)
    # The hole spells what the key is bound to, the read-back itself (insert_step_task's jedi_task_id).
    assert _names_after(fragment, "U", RETURNED) == {
        "Q": [
            (
                "int(self.getvalue_corrector(self.cur.getvalue(varMap[':jediTaskID'])))",
                "T_TASK.taskid",
                MUST_ROW_WRITTEN,
                "",
            )
        ]
    }
    fragment = _build(tmp_path, RETURNED, ("fake", "J"), key_froms=(fake,), with_calls=True)
    assert _names_after(fragment, "J", RETURNED) == {
        "C": [("jobSpec.PandaID", "JobSpec.PandaID", MUST_ROW_WRITTEN, "")],
        "D": [],
    }


def test_the_handed_back_reading_asks_the_calls_of_no_node_parsed_from_a_hole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hole's expression is parsed from its text: a node with no parents that lives only while it is read.  The
    corpus's calls keep their answers by the call node's id (:meth:`Calls.callees`), so such a node asked there can
    be answered for another that once had its id -- the same print, hole and key read differently by branch and by
    build (RI's first commit: insert_step_task's 858).  Every node the handed-back reading asks about is one of the
    function's tree."""
    from bamboo.codemap.calls import Calls

    asked: list[str] = []
    callees = Calls.callees

    def guarded(self, file, func, call, *args, **kwargs):
        if getattr(call, "parent", None) is None:
            asked.append(ast.unparse(call))
        return callees(self, file, func, call, *args, **kwargs)

    monkeypatch.setattr(Calls, "callees", guarded)
    insert = KeyFrom(
        owner=f"{FILE}::insert",
        file=FILE,
        statement=_line(RETURNED, "X"),
        table="T_TASK",
        term="taskid RETURNING",
        writes={"T_TASK.taskid": [_line(RETURNED, "T")]},
    )
    step = KeyFrom(
        owner=f"{FILE}::step",
        file=FILE,
        statement=_line(RETURNED, "Z"),
        table="T_TASK",
        term="taskid RETURNING",
        writes={"T_TASK.taskid": [_line(RETURNED, "U")]},
    )
    fragment = _build(
        tmp_path, RETURNED, ("insert", "T"), ("step", "U"), subject="T_TASK.taskid", key_froms=(insert, step),
        with_calls=True,
    )
    assert _names_after(fragment, "U", RETURNED)["Q"][0][2] == MUST_ROW_WRITTEN
    assert asked == []
