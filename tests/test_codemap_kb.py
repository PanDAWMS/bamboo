"""An insert's key read back through its parameter's callers -- ``codemap.panda.wakers``' ``keyed_by`` and
``keyed_stops`` -- on the shape of sendCommandTaskPanda's kill from the workflow step handler, which hands
``int(step_spec.target_id)``, a field of a step its caller read, through TaskBuffer's relay, and from the API, whose
caller is no function."""

from __future__ import annotations

import ast
from pathlib import Path

from bamboo.codemap import pathcond
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    CHANGE_ROW,
    KEY_OBJECT,
    KEY_PARAMETER,
    KEY_ROWS,
    Anchor,
    ConditionNode,
    ConditionReading,
    ConditionValue,
    DbWrite,
    HeldChange,
    HeldSource,
    KeyStop,
    MapFragment,
    ParameterFrom,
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
    def send(self, task_id, command):
        stamp = len(command)
        self.cur.execute("INSERT INTO QUEUE (TASK, CMD, STAMP) VALUES (:t, :c, :s)", {":t": task_id, ":c": command, ":s": stamp})

    def relay(self, task_id, command):
        self.send(task_id, command)  # RELAY

    def handler(self, step):
        self.relay(int(step.target_id), "kill")  # KILL

    def api(self, task_id):
        self.send(task_id, "kill")  # API

    def commanded(self):
        self.cur.execute("SELECT TASK FROM QUEUE WHERE CMD IN (:c1)", {":c1": "kill"})
"""
STEP_ROWS = "m:pkg/proxy.py::get_step@40"
OTHER_ROWS = "m:pkg/proxy.py::get_other@50"
ELSEWHERE_ROWS = "m:pkg/proxy.py::get_elsewhere@60"
PAST_ROWS = "m:pkg/proxy.py::get_past@70"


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


def _at(marker: str) -> str:
    return f"{REL}:{_line(marker)}"


SEND = ReachNode(
    name=f"m:{REL}::DBProxy.send",
    map_id="m",
    derived_from="v",
    owner=f"{REL}::DBProxy.send",
    named_as=f"{REL}::send",
    cls=f"{REL}::DBProxy",
    function="send",
    anchor=Anchor(package=PACKAGE, file=REL, line_start=_def_line("send")),
    writes=[
        DbWrite(
            lines=[_def_line("send") + 2],
            table="QUEUE",
            kind="insert",
            columns=[
                WrittenValue(column="TASK", path="task_id"),
                WrittenValue(column="CMD", path="command"),
                WrittenValue(column="STAMP", path="stamp"),
                WrittenValue(column="OWNER", path="task_id.owner"),
                WrittenValue(column="HOST", path="self.host"),
            ],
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
                text="CMD IN (:c1)",
                subject="QUEUE.CMD",
                op="IN",
                values=[ConditionValue(kind="bind", text=":c1", constant="kill")],
                settled=True,
            ),
        )
    ],
    anchor=Anchor(package=PACKAGE, file=REL, line_start=_def_line("commanded") + 1),
)


def _parameters() -> list[ParameterFrom]:
    """send's task_id: relay's task_id on RELAY, api's task_id on API -- a way on another call, which no route takes,
    and one handed at RELAY through a call at 98, not the route's KILL; relay's task_id: handler's step at .target_id
    and its fallback (no ParameterFrom) on KILL, and rows handed at KILL through a call at 96, past the route's end;
    handler's step: an object filled by a row read; api's task_id: no caller."""
    return [
        ParameterFrom(
            owner=f"{REL}::send",
            line=_def_line("send"),
            parameter="task_id",
            sources=[
                HeldSource(kind=KEY_PARAMETER, name="task_id", site_owner=f"{REL}::relay", route=[_at("RELAY")]),
                HeldSource(kind=KEY_PARAMETER, name="task_id", site_owner=f"{REL}::api", route=[_at("API")]),
                HeldSource(kind=KEY_ROWS, name=OTHER_ROWS, route=[f"{REL}:99"]),
                HeldSource(kind=KEY_ROWS, name=ELSEWHERE_ROWS, route=[f"{REL}:98", _at("RELAY")]),
            ],
        ),
        ParameterFrom(
            owner=f"{REL}::relay",
            line=_def_line("relay"),
            parameter="task_id",
            sources=[
                HeldSource(
                    kind=KEY_PARAMETER,
                    name="step",
                    site_owner=f"{REL}::handler",
                    steps=[".target_id"],
                    route=[_at("KILL")],
                ),
                HeldSource(kind=KEY_PARAMETER, name="fallback", site_owner=f"{REL}::handler", route=[_at("KILL")]),
                HeldSource(kind=KEY_ROWS, name=PAST_ROWS, route=[f"{REL}:96", _at("KILL")]),
            ],
        ),
        ParameterFrom(
            owner=f"{REL}::handler",
            line=_def_line("handler"),
            parameter="step",
            sources=[
                HeldSource(
                    kind=KEY_OBJECT,
                    name="Step",
                    route=[f"{REL}:30"],
                    changes=[
                        HeldChange(
                            at=f"{REL}:31", kind=CHANGE_ROW, key="*", value=[HeldSource(kind=KEY_ROWS, name=STEP_ROWS)]
                        )
                    ],
                )
            ],
        ),
        ParameterFrom(
            owner=f"{REL}::api",
            line=_def_line("api"),
            parameter="task_id",
            stops=[KeyStop(kind="no_caller", name="task_id")],
        ),
    ]


def test_a_routes_key_is_read_back_through_the_callers_or_said_why_not(tmp_path: Path) -> None:
    """The handler's route, through the relay, is keyed by the row the step was filled from and by the rows handed
    past the route's end, and says the way through its fallback is not read; the API's says its parameter has no
    caller; the way on another call is no route's, nor the one handed at RELAY through another caller than KILL.
    STAMP's value send makes itself: no caller hands it; OWNER's is a part of a parameter, read as the parameter;
    HOST's is a field of the object send runs on."""
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[QUEUE.model_copy(deep=True)],
        reach_graph=[SEND.model_copy(deep=True)],
        parameter_froms=_parameters(),
    )
    wakers.attach(fragment, _calls(tmp_path))
    (waker,) = fragment.read_sites[0].wakers
    assert sorted(waker.routes) == sorted([[_at("RELAY"), _at("KILL")], [_at("API")]])
    assert waker.keyed_by == sorted([STEP_ROWS, PAST_ROWS])
    assert waker.keyed_stops == [
        "api's task_id: no_caller",
        "handler's fallback: not read",
        "send's self.host: a field of self",
        "send's stamp: made here",
    ]


def test_a_key_through_a_field_of_a_row_filled_object_names_the_field(tmp_path: Path) -> None:
    """KF: the handler's route reaches STEP_ROWS through ``step.target_id`` (relay's ``int(step.target_id)``) -- TASK is
    the step's ``target_id``, OWNER (``task_id.owner``) its ``target_id.owner``; PAST_ROWS's rows are handed as they
    are, so no field is said for them."""
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[QUEUE.model_copy(deep=True)],
        reach_graph=[SEND.model_copy(deep=True)],
        parameter_froms=_parameters(),
    )
    wakers.attach(fragment, _calls(tmp_path))
    (waker,) = fragment.read_sites[0].wakers
    assert waker.keyed_fields == {STEP_ROWS: ["Step.target_id", "Step.target_id.owner"]}


WHOLE_ROWS = "m:pkg/proxy.py::get_whole@80"


def test_a_field_path_starts_at_the_objects_own_steps_and_a_whole_object_names_none(tmp_path: Path) -> None:
    """The handler's step handed as a field of the object a row filled (``.inner``) puts it before the hops' steps; an
    object handed whole at KILL names no field for TASK, only OWNER's ``.owner`` of it."""
    parameters = _parameters()
    (handler,) = [one for one in parameters if one.owner.endswith("::handler")]
    handler.sources[0].steps = [".inner"]
    (relay,) = [one for one in parameters if one.owner.endswith("::relay")]
    relay.sources.append(
        HeldSource(
            kind=KEY_OBJECT,
            name="Whole",
            route=[_at("KILL")],
            changes=[
                HeldChange(at=f"{REL}:81", kind=CHANGE_ROW, key="*", value=[HeldSource(kind=KEY_ROWS, name=WHOLE_ROWS)])
            ],
        )
    )
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[QUEUE.model_copy(deep=True)],
        reach_graph=[SEND.model_copy(deep=True)],
        parameter_froms=parameters,
    )
    wakers.attach(fragment, _calls(tmp_path))
    (waker,) = fragment.read_sites[0].wakers
    assert waker.keyed_fields == {
        STEP_ROWS: ["Step.inner.target_id", "Step.inner.target_id.owner"],
        WHOLE_ROWS: ["Whole.owner"],
    }


def test_a_key_taken_of_a_handed_value_by_a_subscript_names_no_field(tmp_path: Path) -> None:
    """relay hands ``bag["target_id"]`` where the handler's step stood: the ParameterFrom holds a container's values, not
    which key each is at, so the way still names STEP_ROWS but no field of it."""
    parameters = _parameters()
    (relay,) = [one for one in parameters if one.owner.endswith("::relay")]
    relay.sources[0].steps = ["['target_id']"]
    fragment = MapFragment(
        map_id="m",
        derived_from="v",
        read_sites=[QUEUE.model_copy(deep=True)],
        reach_graph=[SEND.model_copy(deep=True)],
        parameter_froms=parameters,
    )
    wakers.attach(fragment, _calls(tmp_path))
    (waker,) = fragment.read_sites[0].wakers
    assert STEP_ROWS in waker.keyed_by
    assert waker.keyed_fields == {}
