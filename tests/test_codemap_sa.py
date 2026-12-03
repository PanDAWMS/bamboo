"""What a write gives a column a run may read back -- ``SetFrom``, made by ``sqlwrite.extract`` and kept by
``heldfrom.guard_froms`` -- on the shape of setScoutJobData_JEDI's merge ``SET``: a loop over the scouts' map puts
each value into the bind its key spells, ``merge{key}=:{key}``, and a later select reads ``mergewalltime`` back."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    MapFragment,
    ReadSiteNode,
    SetFrom,
    SourceModule,
)
from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite

PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"

SOURCE = """\
    class TaskModule:
        def getScout(self, jediTaskID):
            returnMap = {}
            sql = "SELECT cpuTime, walltime FROM ATLAS_PANDA.jobsArchived4 WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})  # R1
            cpuTime, walltime = self.cur.fetchone()
            returnMap["walltime"] = walltime
            returnMap["cpuTime"] = cpuTime
            returnMap["newNG"] = 3
            return returnMap

        def setScout(self, jediTaskID):
            scoutData = self.getScout(jediTaskID)
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID
            sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET "
            for scoutKey, scoutVal in scoutData.items():
                if scoutKey in ["newNG"]:
                    continue
                tmpScoutKey = f":{scoutKey}"
                varMap[tmpScoutKey] = scoutVal
                sql += f"merge{scoutKey}={tmpScoutKey},"
            sql = sql[:-1]
            sql += " WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, varMap)  # W1

        def setScaled(self, jediTaskID):
            scoutData = self.getScout(jediTaskID)
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID
            sql = "UPDATE ATLAS_PANDA.JEDI_Datasets SET "
            for scoutKey, scoutVal in scoutData.items():
                if scoutKey in ["newNG"]:
                    continue
                scoutVal = scoutVal * 2
                tmpScoutKey = f":{scoutKey}"
                varMap[tmpScoutKey] = scoutVal
                sql += f"{scoutKey}={tmpScoutKey},"
            sql = sql[:-1]
            sql += " WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, varMap)  # W2

        def setCleared(self, jediTaskID):
            scoutData = self.getScout(jediTaskID)
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID
            sql = "UPDATE ATLAS_PANDA.T_TASK SET "
            for scoutKey, scoutVal in scoutData.items():
                if scoutKey in ["newNG"]:
                    continue
                tmpScoutKey = f":{scoutKey}"
                varMap[tmpScoutKey] = scoutVal
                sql += f"{scoutKey}={tmpScoutKey},"
                scoutData = {}
            sql = sql[:-1]
            sql += " WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, varMap)  # W5

        def readTask(self, jediTaskID):
            sql = "SELECT mergewalltime, status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})
            return self.cur.fetchone()

        def readDatasets(self, jediTaskID):
            sql = "SELECT * FROM ATLAS_PANDA.JEDI_Datasets WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})
            return self.cur.fetchall()

        def readTaskTable(self, jediTaskID):
            sql = "SELECT * FROM ATLAS_PANDA.T_TASK WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})
            return self.cur.fetchall()

        def maxAttempt(self, jediTaskID):
            sql = "SELECT MAX(attemptNr) FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})
            return self.cur.fetchone()

        def countEvents(self, jediTaskID):
            sql = "SELECT COUNT(*) FROM ATLAS_PANDA.JEDI_Events WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID})
            return self.cur.fetchone()

        def lockTask(self, jediTaskID, owner):
            sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET lockedBy=:lockedBy WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID, ":lockedBy": owner})  # W3

        def doneEvents(self, jediTaskID, status):
            sql = "UPDATE ATLAS_PANDA.JEDI_Events SET status=:status WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": status})  # W4

        def retryTask(self, jediTaskID, attemptNr):
            sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET attemptNr=:attemptNr WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": jediTaskID, ":attemptNr": attemptNr})  # W6
    """


def _line(marker: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(SOURCE).splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    """The proxy read as the build does, with no junction: no guard's way ends at any column."""
    tmp_path: Path = tmp_path_factory.mktemp("sa")
    text = textwrap.dedent(SOURCE)
    path = tmp_path / PROXY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package="pandaserver", rel_path=PROXY, tree=parsed[1], source=text, blob_sha=blob_sha(text))]
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    writes: list[SetFrom] = []
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        attributor.learn_table_classes(modules)
        sqlwrite.extract(modules, "m", "v", attributor, key_froms=[], set_froms=writes)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        _guards, _parameters, sets, _written, _fields = heldfrom.guard_froms(
            [], sites, {module.rel_path: module.tree for module in modules}, calls, record, writes
        )
    return MapFragment(map_id="m", derived_from="v", set_froms=sets)


def _columns(fragment: MapFragment, marker: str) -> dict[str, SetFrom]:
    found = [one for one in fragment.set_froms if one.statement == _line(marker)]
    return {one.column: one for one in found}


def _read(one: SetFrom) -> set[str]:
    """The columns of the rows each way of *one* ends at, and the constants."""
    return {source.column if source.kind == "rows" else f"{source.kind} {source.name}" for source in one.sources}


def test_a_column_a_select_returns_is_read_where_no_guard_reads_it(built: MapFragment) -> None:
    """``readTask`` selects ``mergewalltime``: its write is read though no guard's way ends at it; ``mergecputime``,
    written by the same statement, no select returns -- nor ``lockedBy``."""
    assert set(_columns(built, "W1")) == {"jedi_tasks.mergewalltime"}
    assert _columns(built, "W3") == {}


def test_a_star_keeps_every_column_an_aggregate_its_own_and_a_count_none(built: MapFragment) -> None:
    """``SELECT *`` returns every column of JEDI_Datasets; ``MAX(attemptNr)`` one of attemptNr's values; ``COUNT(*)``
    none of JEDI_Events' columns."""
    assert set(_columns(built, "W2")) == {"jedi_datasets.walltime", "jedi_datasets.cputime"}
    assert set(_columns(built, "W6")) == {"jedi_tasks.attemptnr"}
    assert _columns(built, "W4") == {}


def test_a_loops_value_is_the_map_at_the_key_its_bind_spells(built: MapFragment) -> None:
    """``varMap[tmpScoutKey] = scoutVal`` fills ``:walltime`` with the map's value at ``'walltime'`` alone: the
    select's ``walltime`` -- not every value the map holds."""
    assert _read(_columns(built, "W1")["jedi_tasks.mergewalltime"]) == {"jobsarchived4.walltime"}


def test_a_value_bound_again_in_the_loop_is_not_read_at_the_key(built: MapFragment) -> None:
    """``scoutVal = scoutVal * 2`` gives the put another value than the loop's: read as it was, every value."""
    assert {"jobsarchived4.walltime", "jobsarchived4.cputime"} <= _read(_columns(built, "W2")["jedi_datasets.walltime"])


def test_a_map_bound_again_in_the_loop_is_not_read_at_the_key(built: MapFragment) -> None:
    """``scoutData = {}`` in the loop: a later pass's put reads another map -- read as it was, every value."""
    assert {"jobsarchived4.walltime", "jobsarchived4.cputime"} <= _read(_columns(built, "W5")["t_task.walltime"])


def test_a_read_whose_select_list_is_not_read_keeps_its_tables_whole() -> None:
    """A read site whose statement no run of its function reads (its line runs none), or in no function: every column
    of its table may be read back."""
    tree = ast.parse(textwrap.dedent(SOURCE))
    sites = [
        ReadSiteNode(
            name=ReadSiteNode.make_name("m", owner, line),
            map_id="m",
            derived_from="v",
            owner=owner,
            tables=[table],
            anchor=Anchor(package="pandaserver", file=PROXY, line_start=line),
        )
        for owner, line, table in (
            (f"{PROXY}::getScout", 3, "ATLAS_PANDA.JEDI_Tasks"),
            (PROXY, 1, "ATLAS_PANDA.JEDI_Events"),
        )
    ]
    assert heldfrom._selected_columns(sites, {PROXY: tree}) == (set(), {"jedi_tasks", "jedi_events"})


def test_a_put_read_at_its_key_is_made_once() -> None:
    """The put's value at the key is one node, asked twice: a reader keyed by a node's id meets no reused id."""
    tree = ast.parse("def f(d, m):\n    for k, v in d.items():\n        m[k] = int(v)\n")
    pathcond.attach_parents(tree)
    loop = tree.body[0].body[0]
    value = loop.body[0].value
    first = sql.at_key(value, "k", "walltime", loop=loop)
    assert ast.unparse(first) == "int(d['walltime'])"
    assert sql.at_key(value, "k", "walltime", loop=loop) is first
