"""A value a name holds by several bindings, read where the carry says rows -- ``codemap.panda.heldfrom`` -- on the
shape of getScoutJobData_JEDI's walltime: ``maxWallTime`` is the scouts' rows' maximum, or ``0`` under ``if
maxWallTime < 60 * 60``, and ``median`` made of it is stored into the map the function returns."""

from __future__ import annotations

import pytest

from bamboo.codemap.models import GuardFrom, HeldSource, MapFragment
from tests.test_codemap_heldfrom import PROXY, _build, _line

SOURCES = {
    PROXY: """\
        class TaskModule:
            def getScout(self, taskID):
                returnMap = {}
                sql = "SELECT cpuConsumptionTime FROM ATLAS_PANDA.jobsArchived4 WHERE jediTaskID=:taskID "
                self.cur.execute(sql, {":taskID": taskID})
                res = self.cur.fetchall()
                walltimeList = []
                for (cpu,) in res:
                    walltimeList.append(cpu)
                if walltimeList != []:
                    maxWallTime = max(walltimeList)  # B942
                    if maxWallTime < 60 * 60:  # T948
                        maxWallTime = 0  # B949
                    median = float(maxWallTime) * 1.5
                    returnMap["walltime"] = int(median)  # S952
                    doubled = max(walltimeList) * 2
                    returnMap["doubled"] = int(doubled)  # S953
                    if res:
                        picked = list(walltimeList)
                    returnMap["picked"] = int(max(picked) * 2)  # S955
                if returnMap["walltime"] > 10:  # T954
                    self.flag = 1  # J1
                return returnMap
        """,
}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(
        tmp_path_factory.mktemp("gb"), sources=SOURCES, arms=(("TaskModule.getScout", "J1"),), base=PROXY
    )


def _at(marker: str) -> str:
    return f"{PROXY}:{_line(PROXY, marker, SOURCES)}"


def _stored(fragment: MapFragment, marker: str) -> list[HeldSource]:
    """The ways of what the store at *marker* puts, on the map's way read by the test at T954."""
    (guard,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(PROXY, "T954", SOURCES) and one.name == "returnMap"
    ]
    return [
        value
        for source in guard.sources
        for change in source.changes
        if change.at == _at(marker)
        for value in change.value
    ]


def _guard(fragment: MapFragment, marker: str, name: str) -> list[GuardFrom]:
    return [one for one in fragment.guard_froms if one.test_line == _line(PROXY, marker, SOURCES) and one.name == name]


def test_a_name_bound_twice_is_read_by_each_binding_where_the_carry_says_rows(built: MapFragment) -> None:
    """``median`` holds the rows by 942 and ``0`` by 949: both ways, each chosen at its binding -- not the carry's
    rows alone, which left 949 unread."""
    values = _stored(built, "S952")
    rows = [one for one in values if one.kind == "rows"]
    zero = [one for one in values if one.kind == "constant" and one.name == "0"]
    assert rows and all(one.chosen == [_at("B942")] for one in rows)
    assert len(zero) == 1 and zero[0].chosen == [_at("B949")]


@pytest.mark.parametrize("marker", ["S953", "S955"])
def test_a_name_bound_once_stays_the_carrys_rows(built: MapFragment, marker: str) -> None:
    """``doubled`` reads ``walltimeList``, bound once; ``last`` is bound in a loop, the function's entry reaching it
    too, which gives a local no value: the carry's rows, nothing chosen."""
    values = _stored(built, marker)
    assert values and {one.kind for one in values} <= {"rows", "constant"}
    assert all(not one.chosen for one in values)


def test_the_test_guarding_a_stored_values_binding_has_its_guard_from(built: MapFragment) -> None:
    """948 decides which binding 952 stores: its GuardFrom of ``maxWallTime``, the call list holding 949."""
    (guard,) = _guard(built, "T948", "maxWallTime")
    assert _line(PROXY, "B949", SOURCES) in guard.calls
    assert {one.kind for one in guard.sources} == {"rows"}


def test_a_memo_answer_made_for_another_node_at_the_same_id_is_not_taken(tmp_path) -> None:
    """Whether an expression reads a twice-bound local is kept by the node's id; a node a read makes for the time it
    reads (``_field_of``'s ``value.field``) is freed after, and another can get its id (retryJob's two object
    SetFroms of one INSERT took the four ways of ``job``'s second binding by turns, run to run).  The answer kept for
    one node is not the answer for another at the same id."""
    from bamboo.codemap import pathcond
    from bamboo.codemap.panda import heldfrom, sql
    from tests.test_codemap import _keyed_corpus

    text = "def f(a, flag):\n    x = 1\n    if flag:\n        x = 2\n    y = 3\n    return x + a, y + a\n"
    modules, calls, record = _keyed_corpus(tmp_path, {"pandaserver/m.py": text})
    tree = modules[0].tree
    pathcond.attach_parents(tree)
    func = tree.body[0]
    twice, once = func.body[-1].value.elts  # type: ignore[attr-defined]
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), {"pandaserver/m.py": tree})
        assert reader._several_bound(twice, func) is True
        assert reader._several_bound(once, func) is False
        # As if *once* had got the id *twice* had when its answer was kept.
        reader._several[(id(func), id(once))] = reader._several[(id(func), id(twice))]
        assert reader._several_bound(once, func) is False
