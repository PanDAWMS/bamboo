"""A print holding a guard's name's value under a container's key -- ``GuardFrom.kept_printed``, read by
``codemap.panda.heldfrom`` -- on the shape of getScoutJobData_JEDI's ``maxWallTime``: stored into
``extraInfo["maxCpuConsumptionTime"]`` at 943, tested at 948, printed as ``extra={str(extraInfo)}`` at 1140 before
the ``return``."""

from __future__ import annotations

import pytest

from bamboo.codemap.models import GuardFrom, MapFragment
from tests.test_codemap_heldfrom import PROXY, _build, _line

SOURCES = {
    PROXY: """\
        class TaskModule:
            def getScout(self, taskID):
                extraInfo = {}
                sql = "SELECT cpuConsumptionTime FROM ATLAS_PANDA.jobsArchived4 WHERE jediTaskID=:taskID "
                self.cur.execute(sql, {":taskID": taskID})
                res = self.cur.fetchall()
                walltimeList = []
                for (cpu,) in res:
                    walltimeList.append(cpu)
                if walltimeList != []:
                    maxWallTime = max(walltimeList)
                    extraInfo["maxCpuConsumptionTime"] = maxWallTime  # K1
                    extraInfo["other"] = 1
                    if maxWallTime < 60 * 60:  # T1
                        self.flag = 1  # J1
                tmpLog.debug(f"extra={str(extraInfo)} max={extraInfo['maxCpuConsumptionTime']} o={extraInfo['other']}")  # P1
                return extraInfo

            def rebound(self, value):
                extraInfo = {}
                extraInfo["value"] = value
                value = 5
                if value > 1:  # T2
                    self.flag = 2  # J2
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo

            def stored_again(self, value):
                extraInfo = {}
                extraInfo["value"] = value
                if value > 1:  # T3
                    self.flag = 3  # J3
                extraInfo["value"] = 0
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo

            def printed_on_one_side(self, value, verbose):
                extraInfo = {}
                extraInfo["value"] = value
                if value > 1:  # T4
                    self.flag = 4  # J4
                if verbose:
                    tmpLog.debug(f"extra={extraInfo}")

            def made_again(self, value):
                extraInfo = {}
                extraInfo["value"] = value
                if value > 1:  # T5
                    self.flag = 5  # J5
                extraInfo = {}
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo

            def in_a_loop(self, values):
                extraInfo = {}
                for value in values:
                    extraInfo["value"] = value
                    if value > 1:  # T6
                        self.flag = 6  # J6
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo

            def left_early(self, value):
                extraInfo = {}
                extraInfo["value"] = value
                if value > 1:  # T7
                    self.flag = 7  # J7
                    return extraInfo
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo

            def cleared(self, value):
                extraInfo = {}
                extraInfo["value"] = value
                if value > 1:  # T8
                    self.flag = 8  # J8
                extraInfo.clear()
                tmpLog.debug(f"extra={extraInfo}")
                return extraInfo
        """,
}
ARMS = tuple((f"TaskModule.{name}", f"J{number}") for number, name in enumerate(
    ("getScout", "rebound", "stored_again", "printed_on_one_side", "made_again", "in_a_loop", "left_early", "cleared"),
    1,
))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(tmp_path_factory.mktemp("pc"), sources=SOURCES, arms=ARMS, base=PROXY)


def _guard(fragment: MapFragment, marker: str, name: str) -> GuardFrom:
    (found,) = [
        one for one in fragment.guard_froms if one.test_line == _line(PROXY, marker, SOURCES) and one.name == name
    ]
    return found


def test_a_print_holding_the_value_under_the_stores_key_is_kept_printed(built: MapFragment) -> None:
    """943 -> 948 -> 1140's shape: the whole map through ``str`` and the item itself; not the item at another key."""
    kept = _guard(built, "T1", "maxWallTime").kept_printed
    assert [(one.store, one.container, one.key, one.statement) for one in kept] == [
        (
            f"{PROXY}:{_line(PROXY, 'K1', SOURCES)}",
            "extraInfo",
            "['maxCpuConsumptionTime']",
            f"{PROXY}:{_line(PROXY, 'P1', SOURCES)}",
        )
    ] * 2
    assert [(one.hole, one.expression, one.steps, [call.call for call in one.through]) for one in kept] == [
        (0, "str(extraInfo)", [], ["str"]),
        (1, "extraInfo['maxCpuConsumptionTime']", ["['maxCpuConsumptionTime']"], []),
    ]


@pytest.mark.parametrize(
    ("marker", "name"),
    [
        ("T2", "value"),  # bound again between the store and the test
        ("T3", "value"),  # stored again at the key before the print
        ("T4", "value"),  # the print on one side of an if only, the function run off its end on the other
        ("T5", "value"),  # the container made again before the print
        ("T6", "value"),  # the store run again in a later turn before the print after the loop
        ("T7", "value"),  # a return on a way from the store that passes no print
        ("T8", "value"),  # the container changed at every key before the print
    ],
)
def test_no_print_is_kept_where_its_item_may_not_hold_the_value(built: MapFragment, marker: str, name: str) -> None:
    assert _guard(built, marker, name).kept_printed == []
