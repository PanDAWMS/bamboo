"""What a run reaching each exit, or falling off a body's end, passed on every way there -- ``ExitKeeps.before`` and
its turns, ``MapFragment.fall_offs``, ``loop_targets`` and ``change_points`` (``codemap.panda.exitkeeps``), and a
change's key as spelled (``HeldChange.key_text``)."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, reach, trace
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    Branch,
    EntityNode,
    ExitKeeps,
    FallOff,
    FunctionPrintsNode,
    GuardFrom,
    HeldChange,
    HeldSource,
    JunctionNode,
    MapFragment,
    SourceModule,
    TargetName,
)
from bamboo.codemap.panda import changes, exitkeeps
from bamboo.codemap.panda.recognizers import sqlwrite

PACKAGE = "pandajedi"
FILE = "pandajedi/jediorder/Feeder.py"

TEXT = textwrap.dedent(
    """\
    import logging

    log = logging.getLogger("x")


    class MsgWrapper:
        def __init__(self, logger, token=None):
            self.logger = logger
            self.token = token

        def debug(self, msg):
            self.logger.debug(f"{self.token} {msg}")


    def release(job):
        job.lockedBy = None  # A1


    def drop(job):
        job.lockedBy = "gone"  # A2


    def take(job):
        job.lockedBy = "me"  # A3
        return True


    class Adder:
        def run(self, job):
            try:
                log.debug("start")  # P1
                done = self.work(job)
                log.debug("took")  # P2
                if done:
                    drop(job)  # C1
                del done  # E1
            except Exception:
                log.error("failed")  # P3
                release(job)  # E2


    class Feeder:
        def feed(self, items):
            for item_id, rows in items:  # L1
                got = take(item_id)  # C2
                if not got:  # T2
                    log.debug("no task")  # P4
                    continue  # X1
                tmpLog = MsgWrapper(log, f"<item_id={item_id}>")
                varMap = {}
                varMap[":item_id"] = item_id
                tmpLog.debug("rows " + str(varMap))  # P5
                if rows:
                    release(item_id)  # C3
                else:
                    release(item_id)  # C4
                tmpLog.debug(f"done {item_id}")  # P6

        def throttle(self, users, limit):
            kept = {}
            for name, size in users.items():  # L2
                log.debug(f"user={name} total={size}")  # P7
                if size > limit:  # T3
                    log.debug(f"user={name} over {limit}")  # P8
                    kept.setdefault(name, set()).add("x")  # H1
            if "a" in kept:  # T1
                release(users)  # C5


    def check(job):
        try:
            if not job:  # T4
                raise ValueError("x")  # X2
        except Exception:  # H2
            log.error("bad")  # P9
        if job is None:  # T5
            raise ValueError("y")  # X3
        log.debug("ok")  # P10


    def walk(jobs, on):
        if on:  # T6
            for job in jobs:  # L3
                log.debug(f"job={job}")  # P11


    def forget(job):
        job.cursor.execute("DELETE FROM t WHERE id=:id", {":id": job.id})


    def finish(job, done):
        log.debug("finish")  # P12
        if done:
            forget(job)  # C6
        release(job)  # C7


    def scan(jobs):
        for job in jobs:  # L4
            for part in job.parts:  # L5
                if part.bad:
                    break  # X4
                if part.skip:
                    continue  # X5
            try:
                if job.broken:
                    raise KeyError("x")  # X6
            except KeyError:  # H3
                log.error("broken")  # P13
            if job.last:
                return job  # X7
            log.debug(f"job={job}")  # P14
        return None  # X8


    def command(task_list):
        for task_id, command in task_list:  # L6
            if command in ["kill", "finish"]:  # G1
                for i_loop in range(2):  # L7
                    stat, ids = lookup(task_id)
                    if stat:  # G2
                        if ids == []:  # G3
                            log.debug("no jobs")  # P15
                            break  # X9
                        else:
                            log.debug(f"retry {i_loop}")  # P16
                            if i_loop > 0:  # G4
                                break  # X10
    """
)

LINES = {held.rsplit("# ", 1)[1]: number for number, held in enumerate(TEXT.splitlines(), 1) if "  # " in held}
MARKERS = {number: marker for marker, number in LINES.items()}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    tmp_path: Path = tmp_path_factory.mktemp("exitbefore")
    path = tmp_path / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEXT)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package=PACKAGE, rel_path=FILE, tree=parsed[1], source=TEXT, blob_sha=blob_sha(TEXT))]
    calls = sqlwrite.corpus_calls(modules, {PACKAGE: tmp_path / PACKAGE})
    assert calls is not None
    record = reach.ReachGraph(reach.graph(calls, "m", "v"))
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
            anchor=Anchor(package=PACKAGE, file=FILE, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({PACKAGE: tmp_path / PACKAGE}, [FILE])
    ]
    junctions = [
        JunctionNode(
            name=f"m:{owner}:{marker}",
            map_id="m",
            derived_from="v",
            subject="Job.lockedBy",
            owner=f"{FILE}::{owner}",
            anchor=Anchor(package=PACKAGE, file=FILE, line_start=LINES[marker]),
            branches=[Branch(outcome=marker, line=LINES[marker])],
        )
        for owner, marker in (("release", "A1"), ("drop", "A2"), ("take", "A3"))
    ]
    # A guard whose ways list the change at H1, as heldfrom reads ``kept`` at T1.
    guards = [
        GuardFrom(
            owner=f"{FILE}::throttle",
            test_line=LINES["T1"],
            test="'a' in kept",
            name="kept",
            sources=[
                HeldSource(
                    kind="made",
                    name="kept",
                    changes=[HeldChange(at=f"{FILE}:{LINES['H1']}", kind="method", key="*", key_text="name")],
                )
            ],
        )
    ]
    # A table whose rows ``forget`` deletes: a write of no column, no arm.
    entities = [
        EntityNode(name="t", map_id="m", derived_from="v", spec_class="Job", tables=["t"], deleted_by=[f"{FILE}::forget"])
    ]
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        junctions=junctions,
        function_prints=prints,
        guard_froms=guards,
        entities=entities,
    )
    exitkeeps.attach(fragment, modules, record)
    return fragment


def _named(lines: list[int]) -> list[str]:
    return [MARKERS[line] for line in lines]


def _callees(said: dict[str, list[int]]) -> dict[str, list[str]]:
    return {callee.rpartition("::")[2]: _named(lines) for callee, lines in said.items()}


def _exit(fragment: MapFragment, marker: str) -> ExitKeeps:
    (one,) = [one for one in fragment.exit_keeps if one.exit.endswith(f"@{LINES[marker]}")]
    return one


def _fall_offs(fragment: MapFragment, owner: str) -> list[FallOff]:
    return [one for one in fragment.fall_offs if one.owner == f"{FILE}::{owner}"]


def _names(names: list[TargetName]) -> list[tuple[str, str, str, str, str, bool]]:
    return [(MARKERS[one.line], one.expression, one.target, one.map, one.key, one.mark) for one in names]


def test_an_exit_says_the_prints_and_the_callees_on_every_way_to_it_from_the_entry_and_over_each_turn(
    built: MapFragment,
) -> None:
    """The ``continue`` at X1 is reached past the take at C2 and the print at P4 on every way; from the entry a
    previous turn's release (C3 or C4) may have run too, over the turn not.  It sits under ``not got``."""
    one = _exit(built, "X1")
    assert _named(one.before) == ["P4"]
    assert (_callees(one.must_calls), _callees(one.may_calls)) == ({"take": ["C2"]}, {"release": ["C3", "C4"]})
    assert (one.under, one.under_test, one.under_else, one.caught) == (LINES["T2"], "not got", False, 0)
    (turn,) = one.turns
    assert (MARKERS[turn.loop], _named(turn.before)) == ("L1", ["P4"])
    assert (_callees(turn.must_calls), turn.may_calls, turn.names) == ({"take": ["C2"]}, {}, [])


def test_a_raise_a_catch_all_handler_of_its_own_function_catches_says_the_handler(built: MapFragment) -> None:
    """X2 sits in a ``try`` whose handler catches every exception: the function goes on there.  X3 leaves it."""
    assert (_exit(built, "X2").caught, _exit(built, "X2").under_test) == (LINES["H2"], "not job")
    assert _exit(built, "X3").caught == 0


def test_a_function_with_no_exit_statement_ends_where_a_run_falls_off_each_way(built: MapFragment) -> None:
    """``Adder.run`` falls off the ``try`` body after ``del`` at E1 -- the prints P1 and P2 on every way, the drop at
    C1 on some -- and off the handler after the release at E2, which ran; an exception may come from before P1, so
    only P3 is on every way there."""
    ends = _fall_offs(built, "run")
    assert [(MARKERS[one.after], one.loop, _named(one.before)) for one in ends] == [
        ("E1", 0, ["P1", "P2"]),
        ("E2", 0, ["P3"]),
    ]
    assert [(_callees(one.must_calls), _callees(one.may_calls)) for one in ends] == [
        ({}, {"drop": ["C1"]}),
        ({"release": ["E2"]}, {"drop": ["C1"]}),
    ]


def test_a_turn_ends_at_its_body_s_end_with_a_callee_one_of_whose_calls_every_way_runs_and_the_target_s_names(
    built: MapFragment,
) -> None:
    """The turn of L1 with no early exit falls off after P6.  Neither release (C3, C4) is on every way, one of
    them is: the callee is.  The target ``item_id`` is named directly (P6), through the bind map's ``:item_id``
    entry filled from it (P5), and by the logger's mark made from it in the turn (P5, P6)."""
    (end,) = [one for one in _fall_offs(built, "feed") if one.loop == LINES["L1"]]
    assert (MARKERS[end.after], _named(end.before)) == ("P6", ["P5", "P6"])
    assert (_callees(end.must_calls), end.may_calls) == ({"release": ["C3", "C4"], "take": ["C2"]}, {})
    assert _names(end.names) == [
        ("P5", "str(varMap)", "item_id", "varMap", ":item_id", False),
        ("P5", "item_id", "item_id", "", "", True),
        ("P6", "item_id", "item_id", "", "", False),
        ("P6", "item_id", "item_id", "", "", True),
    ]


def test_a_run_falling_off_an_if_with_no_else_ends_after_the_if_in_its_else(built: MapFragment) -> None:
    """The turn of L2 ends after the change at H1, or past the ``if`` at T3 when its test is false."""
    ends = [one for one in _fall_offs(built, "throttle") if one.loop == LINES["L2"]]
    assert [(MARKERS[one.after], _named(one.before), MARKERS[one.under], one.under_else) for one in ends] == [
        ("T3", ["P7"], "T3", True),
        ("H1", ["P7", "P8"], "T3", False),
    ]


def test_a_change_a_guard_s_ways_list_is_read_as_a_point_with_the_operands_printed_on_every_way(
    built: MapFragment,
) -> None:
    """The change at H1 runs under ``size > limit``; P7 and P8 print its operands on every way there, and name the
    turn's target ``name``."""
    (point,) = built.change_points
    assert (point.at, point.owner) == (f"{FILE}:{LINES['H1']}", f"{FILE}::throttle")
    assert (_named(point.before), MARKERS[point.under], point.under_test, point.under_else) == (
        ["P7", "P8"],
        "T3",
        "size > limit",
        False,
    )
    (turn,) = point.turns
    assert (MARKERS[turn.loop], _named(turn.before)) == ("L2", ["P7", "P8"])
    assert [(MARKERS[one.line], one.expression) for one in turn.names] == [
        ("P7", "name"),
        ("P7", "size"),
        ("P8", "name"),
    ]


def test_each_loop_says_what_it_walks_and_the_names_it_binds(built: MapFragment) -> None:
    assert [(MARKERS[one.line], one.iter, one.targets) for one in built.loop_targets] == [
        ("L1", "items", ["item_id", "rows"]),
        ("L2", "users.items()", ["name", "size"]),
        ("L3", "jobs", ["job"]),
        ("L4", "jobs", ["job"]),
        ("L5", "job.parts", ["part"]),
        ("L6", "task_list", ["task_id", "command"]),
        ("L7", "range(2)", ["i_loop"]),
    ]
    lasts = {MARKERS[one.line]: one.last for one in built.loop_targets}
    assert (lasts["L4"], lasts["L5"]) == (LINES["X8"] - 1, LINES["X5"])


def test_a_turn_s_end_is_under_an_if_of_its_body_only_and_the_function_s_under_any(built: MapFragment) -> None:
    """The turn of L3 ends after P11 with no test of its own: the ``if`` at T6 holds the loop, not a turn's way.
    The function ends past T6 itself when its test is false, or past the loop under T6."""
    ends = [(one.loop, MARKERS[one.after], one.under, one.under_else) for one in _fall_offs(built, "walk")]
    assert ends == [
        (0, "T6", LINES["T6"], True),
        (0, "L3", LINES["T6"], False),
        (LINES["L3"], "P11", 0, False),
    ]


CHANGED = textwrap.dedent(
    """\
    class Holder:
        def read(self, kept, name, key):
            kept.setdefault(name, set())
            kept[key] = 1
            kept.pop("old", None)
            if kept:
                pass
    """
)


def test_a_change_of_a_key_no_literal_spells_says_the_key_as_spelled(tmp_path: Path) -> None:
    root = tmp_path / "pkg"
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    (root / "held.py").write_text(CHANGED)
    tree = ast.parse(CHANGED)
    pathcond.attach_parents(tree)
    module = SourceModule(package="pkg", rel_path="pkg/held.py", tree=tree, source=CHANGED, blob_sha=blob_sha(CHANGED))
    calls = sqlwrite.corpus_calls([module], {"pkg": root})
    assert calls is not None
    read = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "read")
    (last,) = [node for node in ast.walk(read) if isinstance(node, ast.If)]
    found = changes.object_changes(calls, "pkg/held.py", read, "kept", read.args, last)
    assert [(one.kind, one.key, one.what, one.key_text) for one in found] == [
        ("method", "*", "setdefault", "name"),
        ("store", "*", "", "key"),
        ("method", "'old'", "pop", ""),
    ]


def test_a_callee_writing_a_table_by_no_arm_is_on_the_way_as_one_writing_an_arm_is(built: MapFragment) -> None:
    """``forget`` deletes the row a lock holds -- an entity's ``deleted_by`` names it -- and writes no column: the
    end of ``finish`` says it ran on some way (C6), beside the release every way runs (C7)."""
    (end,) = _fall_offs(built, "finish")
    assert (MARKERS[end.after], _named(end.before)) == ("C7", ["P12"])
    assert (_callees(end.must_calls), _callees(end.may_calls)) == ({"release": ["C7"]}, {"forget": ["C6"]})


def test_a_run_falling_off_after_a_loop_may_have_run_the_calls_of_its_body(built: MapFragment) -> None:
    """``feed`` ends after the ``for`` at L1: the loop may have run no turn, so no call is on every way, and any
    turn's take and release may have run -- read past the flow's ``for``, which stands for the loop's start."""
    (end,) = [one for one in _fall_offs(built, "feed") if one.loop == 0]
    assert (MARKERS[end.after], end.before, end.must_calls) == ("L1", [], {})
    assert _callees(end.may_calls) == {"release": ["C3", "C4"], "take": ["C2"]}


def test_each_turn_says_whether_the_exit_ends_the_turn_the_loop_or_neither(built: MapFragment) -> None:
    """The inner loop's break and continue end its own loop and turn, and neither of the outer turn; the raise is
    caught inside the outer loop by the handler naming its class, so that turn goes on; the return leaves the loop."""

    def ends(marker: str) -> list[tuple[str, str]]:
        return [(MARKERS[turn.loop], turn.ends) for turn in _exit(built, marker).turns]

    assert ends("X4") == [("L5", "loop"), ("L4", "")]
    assert ends("X5") == [("L5", "turn"), ("L4", "")]
    assert (ends("X6"), _exit(built, "X6").caught) == ([("L4", "")], LINES["H3"])
    assert ends("X7") == [("L4", "loop")]
    assert ends("X8") == []


def test_an_exit_says_every_if_holding_it_outermost_first_with_its_side_and_loop(built: MapFragment) -> None:
    """TaskCommandoThread.runImpl's shape (pin s 123-211): the break at X10 sits under G1 and G2, in G3's ``else``
    (``ids == []`` false) and under G4 -- each with the innermost loop holding it; the last is *under*.  A turn of
    the inner loop falling off G2, which has no ``else``, sits in G2's ``else`` alone: G1 is outside that loop."""

    def said(tests: list) -> list[tuple[str, str, bool, str]]:
        return [(MARKERS[one.line], one.test, one.orelse, MARKERS[one.loop]) for one in tests]

    deepest = _exit(built, "X10")
    assert said(deepest.tests) == [
        ("G1", "command in ['kill', 'finish']", False, "L6"),
        ("G2", "stat", False, "L7"),
        ("G3", "ids == []", True, "L7"),
        ("G4", "i_loop > 0", False, "L7"),
    ]
    last = deepest.tests[-1]
    assert (last.line, last.test, last.orelse) == (deepest.under, deepest.under_test, deepest.under_else)
    assert said(_exit(built, "X9").tests) == [
        ("G1", "command in ['kill', 'finish']", False, "L6"),
        ("G2", "stat", False, "L7"),
        ("G3", "ids == []", False, "L7"),
    ]
    (fell,) = [one for one in _fall_offs(built, "command") if (one.loop, one.after) == (LINES["L7"], LINES["G2"])]
    assert said(fell.tests) == [("G2", "stat", True, "L7")]


#: BJ-5 (b): pin s' getLibForWaitingRunJob_JEDI (task_standalone_module 2610-2691), whole.
GETLIB = r'''
import datetime
import re
from typing import Any

from pandacommon.pandautils.PandaUtils import naive_utcnow
from pandaserver.config import panda_config
from pandaserver.taskbuffer.JediFileSpec import JediFileSpec


class TaskStandaloneModule:
    def getLibForWaitingRunJob_JEDI(self, vo: str, prodSourceLabel: str, checkInterval: int) -> list[Any]:
        comment = " /* JediDBProxy.getLibForWaitingRunJob_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel}")
        tmpLog.debug("start")
        try:
            # sql to get the list of user/jobIDs
            sqlL = "SELECT prodUserName,jobsetID,jobDefinitionID,MAX(PandaID) "
            sqlL += f"FROM {panda_config.schemaPANDA}.jobsDefined4 "
            sqlL += "WHERE vo=:vo AND prodSourceLabel=:prodSourceLabel "
            sqlL += "AND lockedBy=:lockedBy AND modificationTime<:timeLimit "
            sqlL += "GROUP BY prodUserName,jobsetID,jobDefinitionID "
            # sql to get data of lib.tgz
            sqlD = "SELECT lfn,dataset,jediTaskID,datasetID,fileID "
            sqlD += f"FROM {panda_config.schemaPANDA}.filesTable4 "
            sqlD += "WHERE PandaID=:PandaID AND type=:type AND status=:status "
            # sql to read file spec
            sqlF = f"SELECT {JediFileSpec.columnNames()} "
            sqlF += f"FROM {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlF += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
            # sql to update modificationTime
            sqlU = f"UPDATE {panda_config.schemaPANDA}.jobsDefined4 "
            sqlU += "SET modificationTime=CURRENT_DATE "
            sqlU += "WHERE prodUserName=:prodUserName AND jobsetID=:jobsetID AND jobDefinitionID=:jobDefinitionID "
            # start transaction
            self.conn.begin()
            self.cur.arraysize = 100000
            retList = []
            # get the list of waiting user/jobIDs
            varMap: dict[str, Any] = {}
            varMap[":vo"] = vo
            varMap[":prodSourceLabel"] = prodSourceLabel
            varMap[":lockedBy"] = "jedi"
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=checkInterval)
            self.cur.execute(sqlL + comment, varMap)  # BJ5_S
            resL = self.cur.fetchall()
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            # loop over all user/jobIDs
            for prodUserName, jobsetID, jobDefinitionID, pandaID in resL:  # BJ5_L
                self.conn.begin()
                # get data of lib.tgz
                varMap = {}
                varMap[":PandaID"] = pandaID
                varMap[":type"] = "input"
                varMap[":status"] = "unknown"
                self.cur.execute(sqlD + comment, varMap)  # BJ5_D
                resD = self.cur.fetchall()
                # loop over all files
                for lfn, datasetName, jediTaskID, datasetID, fileID in resD:  # BJ5_I
                    if re.search("\.lib\.tgz(\.\d+)*$", lfn) is not None:
                        # read file spec
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":datasetID"] = datasetID
                        varMap[":fileID"] = fileID
                        self.cur.execute(sqlF + comment, varMap)
                        resF = self.cur.fetchone()  # BJ5_F
                        # make FileSpec
                        if resF is not None:
                            tmpFileSpec = JediFileSpec()
                            tmpFileSpec.pack(resF)
                            retList.append((prodUserName, datasetName, tmpFileSpec))
                            break
                # update modificationTime
                varMap = {}
                varMap[":prodUserName"] = prodUserName
                varMap[":jobsetID"] = jobsetID
                varMap[":jobDefinitionID"] = jobDefinitionID
                self.cur.execute(sqlU + comment, varMap)  # BJ5_U
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
            # return
            tmpLog.debug(f"done with {len(retList)}")
            return retList
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return []
'''

#: A turn whose first statement is a run, a ``continue`` before its second, and a ``while`` of one run.
TURNS = """
class Proxy:
    def f(self, rows):
        for r in rows:  # T_L
            self.cur.execute("UPDATE ATLAS_PANDA.t SET a=1 WHERE b=:b", {":b": r})  # T_A
            if r:
                continue
            self.cur.execute("UPDATE ATLAS_PANDA.t SET a=2 WHERE b=:b", {":b": r})  # T_B
        while rows:  # T_W
            self.cur.execute("UPDATE ATLAS_PANDA.t SET a=3 WHERE b=:b", {":b": rows[0]})  # T_C
            rows = rows[1:]
"""


def _sure_runs(text: str, name: str) -> dict[str, list[str]]:
    from bamboo.codemap.panda import mustprints

    tree = ast.parse(text)
    mustprints._parented(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
    marked = {
        n: held.rsplit("  # ", 1)[1]
        for n, held in enumerate(text.splitlines(), 1)
        if "  # " in held and held.rsplit("  # ", 1)[1].startswith(("BJ5_", "T_"))
    }
    return {
        marked[one.line]: [marked.get(at, str(at)) for at in one.sure_runs]
        for one in exitkeeps._loop_targets(exitkeeps._Function(func, "pkg/proxy.py"))
    }


def test_a_loop_says_the_runs_every_way_of_its_turn_passes() -> None:
    """BJ-5 (b): each turn of getLibForWaitingRunJob_JEDI's 2649 runs the lib file's SELECT at 2656 and the job
    group's ``modificationTime`` UPDATE at 2679 -- the inner loop may break, and no handler is entered -- not the
    JEDI file's SELECT at 2667, under the inner loop's ``if``; the inner loop's turns run nothing on every way, the
    SELECT before the loop is no turn's.  A turn's first statement is run by every turn; a run after a ``continue``
    under a test is not; a ``while``'s turn reads alike."""
    assert _sure_runs(GETLIB, "getLibForWaitingRunJob_JEDI") == {"BJ5_L": ["BJ5_D", "BJ5_U"], "BJ5_I": []}
    assert _sure_runs(TURNS, "f") == {"T_L": ["T_A"], "T_W": ["T_C"]}
