"""An insert writing a literal wakes on every route into its function -- ``codemap.panda.wakers``' inserts -- on the
shape of insertTaskParamsPanda's ``incexec`` (a resubmission through the API) beside a function no call reaches."""

from __future__ import annotations

import ast
from pathlib import Path

from bamboo.codemap import pathcond
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    ConditionNode,
    ConditionReading,
    ConditionValue,
    DbWrite,
    MapFragment,
    ReachNode,
    ReadSiteNode,
    SourceModule,
    WrittenValue,
)
from bamboo.codemap.panda import wakers
from bamboo.codemap.panda.recognizers import sqlwrite

PACKAGE = "pkg"
REL = f"{PACKAGE}/proxy.py"

PROXY = """\
class DBProxy:
    def resubmit(self, task_id):
        self.cur.execute("INSERT INTO ATLAS_DEFT.QUEUE (TASK, CMD) VALUES (:t, 'incexec')", {":t": task_id})

    def lonely(self, task_id):
        self.cur.execute("INSERT INTO ATLAS_DEFT.QUEUE (TASK, CMD) VALUES (:t, 'retry')", {":t": task_id})

    def api(self, task_id):
        self.resubmit(task_id)  # RESUBMIT

    def commanded(self):
        self.cur.execute("SELECT TASK FROM QUEUE WHERE CMD IN (:c1, :c2)", {":c1": "incexec", ":c2": "retry"})
"""


def _line(marker: str) -> int:
    (found,) = [number for number, text in enumerate(PROXY.splitlines(), 1) if text.rstrip().endswith(f"# {marker}")]
    return found


def _def_line(name: str) -> int:
    (found,) = [
        number for number, text in enumerate(PROXY.splitlines(), 1) if text.strip().startswith(f"def {name}(")
    ]
    return found


def _calls(tmp_path: Path):
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    (root / "proxy.py").write_text(PROXY)
    tree = ast.parse(PROXY)
    pathcond.attach_parents(tree)
    module = SourceModule(package=PACKAGE, rel_path=REL, tree=tree, source=PROXY, blob_sha=blob_sha(PROXY))
    return sqlwrite.corpus_calls([module], {PACKAGE: root})


def _insert(name: str, command: str) -> ReachNode:
    return ReachNode(
        name=f"m:{REL}::DBProxy.{name}",
        map_id="m",
        derived_from="v",
        owner=f"{REL}::DBProxy.{name}",
        named_as=f"{REL}::{name}",
        cls=f"{REL}::DBProxy",
        function=name,
        anchor=Anchor(package=PACKAGE, file=REL, line_start=_def_line(name)),
        writes=[
            DbWrite(
                lines=[_def_line(name) + 1],
                table="QUEUE",
                kind="insert",
                columns=[WrittenValue(column="TASK", path="task_id"), WrittenValue(column="CMD", value=f"'{command}'")],
            )
        ],
    )


QUEUE = ReadSiteNode(
    name=ReadSiteNode.make_name("m", f"{REL}::commanded", _def_line("commanded") + 1),
    map_id="m",
    derived_from="v",
    owner=f"{REL}::commanded",
    selects=["QUEUE.STATUS=new"],
    condition_trees=[
        ConditionReading(
            entry="whole",
            tree=ConditionNode(
                node="equal",
                text="CMD IN (:c1, :c2)",
                subject="QUEUE.CMD",
                op="IN",
                values=[ConditionValue(kind="bind", text=":c", constant=one) for one in ("incexec", "retry")],
                settled=True,
            ),
        )
    ],
    anchor=Anchor(package=PACKAGE, file=REL, line_start=_def_line("commanded") + 1),
)


def test_a_literal_insert_wakes_on_every_route_into_its_function_and_says_why_none(tmp_path: Path) -> None:
    """``incexec`` is written on the API's route; ``retry``'s function no call reaches: no route, and why."""
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[QUEUE.model_copy(deep=True)],
        reach_graph=[_insert("resubmit", "incexec"), _insert("lonely", "retry")],
    )
    wakers.attach(fragment, _calls(tmp_path))
    (queue,) = fragment.read_sites
    found = {w.value: (w.kind, w.stated, w.routes, w.routes_none) for w in queue.wakers}
    assert found["incexec"] == ("insert", True, [[f"{REL}:{_line('RESUBMIT')}"]], "")
    kind, stated, routes, none = found["retry"]
    assert (kind, stated, routes) == ("insert", True, [])
    assert none


def test_a_born_waker_with_no_route_says_why(tmp_path: Path) -> None:
    """A born insert in a function no call reaches (the insert test's ``kill_one``): no route, and why."""
    from bamboo.codemap.models import WrittenValue as Written
    from tests.test_codemap_wakers_insert import _corpus, _poll, _report

    _modules, calls = _corpus(tmp_path)
    stamped = [
        Written(column="PandaID", path="task_id"),
        Written(column="jobStatus", value="'failed'"),
        Written(column="prodSourceLabel", path="command"),
        Written(column="timeStamp", value="naive_utcnow()"),
    ]
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[_poll("poll", 30, [])],
        reach_graph=[_report("kill_one", stamped)],
    )
    wakers.attach(fragment, calls, {"report": {"jobstatus": "'waiting'"}})
    (born,) = fragment.read_sites[0].wakers
    assert (born.kind, born.routes) == ("born", [])
    assert born.routes_none
