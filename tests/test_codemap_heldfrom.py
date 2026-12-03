"""What a name a guard reads holds, way by way across calls -- ``codemap.panda.heldfrom`` -- on the shape of JEDI's
task refiner: the task's parameters fetched by the proxy, returned through the task buffer, decoded, handed to the
refiner's guards."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach, trace
from bamboo.codemap.gates import (
    guard_parameters_are_read,
    guard_rows_are_read_sites,
    printed_holes_are_rows,
)
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    VALUE_TEXT_CUT,
    Anchor,
    Branch,
    FieldFrom,
    FunctionPrintsNode,
    GuardFrom,
    HeldSource,
    JunctionNode,
    KeyStop,
    MapFragment,
    ParameterFrom,
    SourceModule,
)
from bamboo.codemap.panda import attribution, endpoints, heldfrom, sql, sqltext
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite

PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
DBPROXY = "pandaserver/taskbuffer/OraDBProxy.py"
BUFFER = "pandajedi/jedicore/JediTaskBuffer.py"
UTILS = "pandajedi/jedirefine/RefinerUtils.py"
BASE = "pandajedi/jedirefine/TaskRefinerBase.py"
REFINER = "pandajedi/jediorder/TaskRefiner.py"

SOURCES = {
    PROXY: """\
        class TaskModule:
            def getTaskParamsWithID_JEDI(self, jediTaskID):
                comment = " /* JediDBProxy.getTaskParamsWithID_JEDI */"
                try:
                    sql = f"SELECT taskParams FROM {panda_config.schemaJEDI}.JEDI_TaskParams WHERE jediTaskID=:jediTaskID "
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    self.cur.execute(sql + comment, varMap)
                    retStr = ""
                    for (tmpItem,) in self.cur:
                        retStr = tmpItem
                        break
                    return retStr
                except Exception:
                    return None
        """,
    DBPROXY: """\
        from pandaserver.taskbuffer.db_proxy_mods.task_module import TaskModule

        class DBProxy(TaskModule):
            pass
        """,
    BUFFER: """\
        from pandaserver.taskbuffer.OraDBProxy import DBProxy

        class JediTaskBuffer:
            def __init__(self):
                self.proxy = DBProxy()

            def getTaskParamsWithID_JEDI(self, jediTaskID):
                return self.proxy.getTaskParamsWithID_JEDI(jediTaskID)
        """,
    UTILS: """\
        import json

        def unicodeConvert(input):
            return input

        def decodeJSON(inputStr):
            return json.loads(inputStr, object_hook=unicodeConvert)
        """,
    BASE: """\
        class TaskRefinerBase:
            def extractCommon(self, jediTaskID, taskParamMap):
                if "reqID" in taskParamMap:  # T1
                    self.reqID = taskParamMap["reqID"]  # R1
                else:
                    self.reqID = jediTaskID  # R2
                self.setSplitRule(taskParamMap, "nFilesPerJob", "NF")
                self.setSplitRule(None, taskParamMap["tgtNumEventsPerJob"], "NE")
                status = "fresh"
                if self.flag:
                    status = self.oldStatus
                if status == "fresh":  # T2
                    self.reset = True  # R3

            def setSplitRule(self, taskParamMap, key_or_value, rule_token):
                if taskParamMap is not None:  # T3
                    if key_or_value not in taskParamMap:  # T4
                        self.splitRule = None  # S1
        """,
    REFINER: """\
        from pandajedi.jedicore.JediTaskBuffer import JediTaskBuffer
        from pandajedi.jedirefine import RefinerUtils
        from pandajedi.jedirefine.TaskRefinerBase import TaskRefinerBase

        class TaskRefiner:
            def __init__(self, taskBufferIF: JediTaskBuffer):
                self.taskBufferIF = taskBufferIF

            def runImpl(self, jediTaskID, impl: TaskRefinerBase):
                taskParam = self.taskBufferIF.getTaskParamsWithID_JEDI(jediTaskID)  # C1
                taskParamMap = RefinerUtils.decodeJSON(taskParam)  # C2
                impl.extractCommon(jediTaskID, taskParamMap)  # C3
        """,
}


def _line(rel: str, marker: str, sources: dict[str, str] = SOURCES) -> int:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(sources[rel]).splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found


def _at(rel: str, marker: str) -> str:
    return f"{rel}:{_line(rel, marker)}"


def _build(
    tmp_path: Path,
    sources: dict[str, str] = SOURCES,
    arms: tuple[tuple[str, str], ...] = (
        ("extractCommon", "R1"),
        ("extractCommon", "R2"),
        ("extractCommon", "R3"),
        ("setSplitRule", "S1"),
    ),
    base: str = BASE,
    needed: bool = False,
) -> MapFragment:
    """Read the sources as the build does, with a junction for each arm marked in the refiner's base; with *needed*,
    the parameters the read sites' values wait for read too, as the plugin passes them."""
    modules = []
    for rel, text in sources.items():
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
    roots = {
        "pandaserver": tmp_path / "pandaserver",
        "pandajedi": tmp_path / "pandajedi",
    }
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    junctions = [
        JunctionNode(
            name=f"m:{owner}:{marker}",
            map_id="m",
            derived_from="v",
            subject="JediTaskSpec.splitRule",
            owner=f"{base}::{owner}",
            anchor=Anchor(
                package="pandajedi",
                file=base,
                line_start=_line(base, marker, sources),
            ),
            branches=[Branch(outcome=marker, line=_line(base, marker, sources))],
        )
        for owner, marker in arms
    ]
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(
            progress.spec_attributes(modules), attribution.class_bases(modules)
        )
        sites = sqlwrite.read_site_nodes(
            sqlwrite.read_side(modules, attributor, calls).statements, "m", "v"
        )
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        guards, parameters, _writes, _written, fields = heldfrom.guard_froms(
            junctions,
            sites,
            trees,
            calls,
            record,
            parameters=sqlwrite.needed_parameters(sites, junctions, trees) if needed else (),
        )
    return MapFragment(
        map_id="m",
        derived_from="v",
        junctions=junctions,
        read_sites=sites,
        guard_froms=guards,
        parameter_froms=parameters,
        field_froms=fields,
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(tmp_path_factory.mktemp("heldfrom"))


def _guard(fragment: MapFragment, owner: str, marker: str, name: str) -> GuardFrom:
    (found,) = [
        one
        for one in fragment.guard_froms
        if one.owner == f"{BASE}::{owner}"
        and one.test_line == _line(BASE, marker)
        and one.name == name
    ]
    return found


def _parameter(fragment: MapFragment, owner: str, name: str) -> ParameterFrom:
    (found,) = [
        one
        for one in fragment.parameter_froms
        if one.owner == f"{BASE}::{owner}" and one.parameter == name
    ]
    return found


def _ways(sources: list[HeldSource]) -> set[tuple]:
    return {
        (
            one.kind,
            one.name,
            one.column,
            tuple(one.steps),
            tuple(
                (call.call, call.at, call.gives, tuple(call.hooks))
                for call in one.through
            ),
            tuple(one.route),
        )
        for one in sources
    }


def test_a_guard_s_parameter_is_read_at_its_callers_back_to_the_rows_a_fetch_returns(
    built: MapFragment,
) -> None:
    """``'reqID' in taskParamMap``: the parameter, and what ``runImpl`` hands it -- the proxy's column where a row
    came, returned through the task buffer and ``runImpl``'s two calls, read again by ``json.loads`` with the
    corpus's ``unicodeConvert`` as its hook, handed in at ``extractCommon``'s call.  ``""`` where no row came and
    ``None`` where the read raised go no further than ``json.loads``, which raises on both."""
    guard = _guard(built, "extractCommon", "T1", "taskParamMap")
    assert guard.arms == [_line(BASE, "R1"), _line(BASE, "R2")]
    ((source,),) = [guard.sources]
    assert (source.kind, source.name, source.site_owner) == (
        "parameter",
        "taskParamMap",
        f"{BASE}::extractCommon",
    )
    route = (
        f"{BUFFER}:{_line_of(BUFFER, 'return self.proxy')}",
        _at(REFINER, "C1"),
        _at(REFINER, "C2"),
        _at(REFINER, "C3"),
    )
    loads = f"{UTILS}:{_line_of(UTILS, 'return json.loads')}"
    through = (("json.loads", loads, "decoded", (f"{UTILS}::unicodeConvert",)),)
    site = (
        f"panda:{PROXY}::getTaskParamsWithID_JEDI@{_line_of(PROXY, 'self.cur.execute')}"
    )
    parameter = _parameter(built, "extractCommon", "taskParamMap")
    assert _ways(parameter.sources) == {
        (
            "rows",
            site.replace("panda:", "m:"),
            "jedi_taskparams.taskparams",
            (),
            through,
            route,
        ),
    }
    assert sorted(parameter.stops, key=lambda one: one.name) == [
        KeyStop(
            kind="raises",
            name=name,
            what=f"json.loads raises {error}",
            at=[*route, loads],
        )
        for name, error in (("''", "JSONDecodeError"), ("None", "TypeError"))
    ]


def _line_of(rel: str, text: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(SOURCES[rel]).splitlines(), 1)
        if text in held
    ]
    return found


def test_an_item_is_its_root_s_ways_with_the_step_and_each_caller_is_a_way(
    built: MapFragment,
) -> None:
    """``setSplitRule`` is handed the task's parameters and ``None``; its ``key_or_value`` a literal and an item of
    the parameters, ``['tgtNumEventsPerJob']``, not the parameters themselves."""
    first = f"{BASE}:{_line_of(BASE, 'self.setSplitRule(taskParamMap')}"
    second = f"{BASE}:{_line_of(BASE, 'self.setSplitRule(None')}"
    assert _ways(_parameter(built, "setSplitRule", "taskParamMap").sources) == {
        ("parameter", "taskParamMap", "", (), (), (first,)),
        ("constant", "None", "", (), (), (second,)),
    }
    assert _ways(_parameter(built, "setSplitRule", "key_or_value").sources) == {
        ("constant", "'nFilesPerJob'", "", (), (), (first,)),
        ("parameter", "taskParamMap", "", ("['tgtNumEventsPerJob']",), (), (second,)),
    }
    assert {
        one.name for one in built.guard_froms if one.owner.endswith("::setSplitRule")
    } == {
        "taskParamMap",
        "key_or_value",
    }


def test_a_step_cuts_a_way_s_paths_and_a_part_no_way_reaches_is_read_as_unknown() -> (
    None
):
    """adder_gen 265's shape, ``self.adder_plugin.result``: a way that is the receiver takes the step; a way at parts
    of the receiver keeps the parts under the step, cut by it; one with no part under it is not in the value."""
    plugin = heldfrom._Way("self_field", "self.adder_plugin")
    job = heldfrom._Way("self_field", "self.job", paths=(".job", ".result.files[*]"))
    assert heldfrom._taken([plugin, job], ".result") == [
        plugin._replace(steps=(".result",)),
        job._replace(paths=(".files[*]",)),
    ]
    # A part taken whole is the source itself.
    assert heldfrom._taken([job._replace(paths=(".result",))], ".result") == [
        job._replace(paths=())
    ]
    # No way reaches the part: an attribute's value, not a way of a source that is elsewhere.
    alone = job._replace(paths=(".job",))
    assert heldfrom._taken([alone], ".result") == [
        heldfrom._Way("attribute", "self.job.result")
    ]
    # A with's __enter__() mostly gives the context itself: its paths stay.
    assert heldfrom._taken([alone], heldfrom._ENTER) == [
        alone._replace(steps=(heldfrom._ENTER,))
    ]
    # A loop over a dict takes its keys; an index does not.
    keyed = job._replace(paths=("[key]",))
    assert heldfrom._taken([keyed], "[*]", element=True) == [keyed._replace(paths=())]
    assert heldfrom._taken([keyed], "[*]") == [heldfrom._Way("unknown", "self.job[*]")]


def test_a_part_the_carry_places_a_source_at_is_not_the_source_but_a_part_the_reader_places_it_at_is() -> (
    None
):
    """``jobSpec.Files + pseudoFiles``: the carry says the sum holds ``jobSpec`` or a part of it at ``[*]``; an
    element is no job.  ``[taskSpec.site]`` holds ``taskSpec.site`` at ``[0]``, which the reader placed."""
    carried = heldfrom._Way("parameter", "jobSpec", paths=("[*]",), loose=True)
    assert heldfrom._taken([carried], "[*]", element=True) == [
        heldfrom._Way("unknown", "jobSpec[*]")
    ]
    unread = heldfrom._Way("unknown", "fileSpec")
    assert heldfrom._taken(
        [carried, carried._replace(name="other")], "[*]", unread=unread
    ) == [unread]
    site = heldfrom._Way("parameter", "taskSpec", steps=(".site",))
    placed = heldfrom._at("[0]", [site])
    assert placed == [site._replace(paths=("[0]",))]
    assert heldfrom._taken(placed, "[*]", element=True) == [site]
    # A comprehension at a place is taken by the place's step, not its element's.
    made = heldfrom._Through("<listcomp>", "x.py:1", "computed")
    listed = heldfrom._at("[0]", [site._replace(through=(made._replace(steps=1),))])
    assert heldfrom._taken(listed, "[0]") == [
        site._replace(through=(made._replace(steps=1),))
    ]
    # What a callee holds at a place stays there at the caller: ``return (self.SC_FAILED, inputChunk)``.
    chunk = heldfrom._Way("parameter", "chunk")
    returned = heldfrom._Way("parameter", "inputChunk", paths=("[1]",))
    assert heldfrom._onto(chunk, returned, (), ("x.py:2",)) == [
        chunk._replace(paths=("[1]",), route=("x.py:2",))
    ]
    # An argument at parts of what is handed is cut by the callee's steps.
    job = heldfrom._Way("parameter", "job", paths=(".Files[*]", ".extra"))
    files = heldfrom._Way("parameter", "j", steps=(".Files",))
    assert heldfrom._onto(job, files, (), ()) == [job._replace(paths=("[*]",))]
    # A container made empty and filled: what was put, cut by the steps after the element's -- with the put's place,
    # where a call's constants rule on the way (``_Way.put_at``).
    put = heldfrom._Change(
        "x.py:3",
        heldfrom.CHANGE_METHOD,
        heldfrom.changes_mod.EVERY,
        "append",
        (),
        tuple(placed),
    )
    rows = heldfrom._Way(
        "unknown", "[]", made_empty="collection", steps=("[0]", "[0]"), changes=(put,)
    )
    assert heldfrom._joined(rows) == [site._replace(put_at=("x.py:3",))]


PLACED = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.items = []
                self.specs = {}

            def extractCommon(self, jediTaskID, taskSpec, jobSpec):
                sites = [taskSpec.site]
                for site in sites:
                    if site == "a":  # T1
                        self.a = 1  # R1
                pair = (taskSpec.status, jobSpec)
                if pair[0] == "b":  # T2
                    self.b = 1  # R2
                names = []
                names += [taskSpec.name]
                for n in names:
                    if n == "d":  # T4
                        self.d = 1  # R4
                labels = {"k": taskSpec.label}
                if labels["k"] == "e":  # T5
                    self.e = 1  # R5
                chosen = taskSpec.first if jediTaskID else taskSpec.second
                if chosen == "f":  # T6
                    self.f = 1  # R6
                self.items.append(taskSpec.item)
                for item in self.items:
                    if item == "g":  # T7
                        self.g = 1  # R7
                for g in jobSpec.Files + self.pseudo(jobSpec):
                    if g.lfn == "h":  # T8
                        self.h = 1  # R8
                for key in list(self.specs):
                    self.specs[key + "x"] = self.specs[key]
                spec = self.specs["a"]
                if spec == "i":  # T9
                    self.i = 1  # R9
                count = taskSpec.nFiles or 0
                if count == 2:  # T10
                    self.j = 1  # R10
                both = taskSpec.first and jobSpec.PandaID
                if both == 3:  # T11
                    self.k = 1  # R11
                total = 0
                for f in jobSpec.Files:
                    total += f.fsize or 0
                if total == 4:  # T12
                    self.m = 1  # R12

            def pseudo(self, jobSpec):
                made = []
                made.append(jobSpec.PandaID)
                return made
        """,
}


def test_a_literal_a_conditional_and_a_sequence_joined_are_read_where_they_hold_each_value(
    tmp_path: Path,
) -> None:
    """The shapes the carry answered with a source or a part of it: a list, a tuple and a dict literal, an ``if``
    expression, an ``or`` and an ``and``, ``+=`` and ``+`` of sequences.  The reader reads them, each value where it
    sits, and a literal holding values is also the value itself (``container``), so its parts are parts of a value
    a source on the way is -- a step into it takes the parts, not the literal; what the carry alone says sits at a field's element (T7) is a value not read, not the task.  A field read
    as itself holds its own parts at its parts (T9, ``SiteMapper.siteSpecList``'s shape): its steps take them.  An
    ``or`` or an ``and`` is one of its operands (T10, T11), also where a ``+=`` adds it (T12,
    ``nFiles += datasetSpec.nFiles or 0``)."""
    arms = tuple(
        ("extractCommon", f"R{n}") for n in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12)
    )
    fragment = _build(tmp_path, PLACED, arms)

    def held(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, PLACED) and one.name == name
        ]
        return {
            (one.kind, one.name, tuple(one.steps), tuple(one.paths))
            for one in guard.sources
        }

    assert held("T1", "site") == {("parameter", "taskSpec", (".site",), ())}
    # A literal is the value itself too, its elements beside it where they sit.
    assert held("T2", "pair") == {
        ("container", "(taskSpec.status, jobSpec)", (), ()),
        ("parameter", "taskSpec", (".status",), ("[0]",)),
        ("parameter", "jobSpec", (), ("[1]",)),
    }
    # The empty list's element is a value nothing put there names, as before.
    assert held("T4", "n") == {
        ("unknown", "[]", ("[*]",), ()),
        ("parameter", "taskSpec", (".name",), ()),
    }
    assert held("T5", "labels") == {
        ("container", "{'k': taskSpec.label}", (), ()),
        ("parameter", "taskSpec", (".label",), ("['k']",)),
        ("constant", "'k'", (), ("[key]",)),
    }
    assert held("T6", "chosen") == {
        ("parameter", "taskSpec", (".first",), ()),
        ("parameter", "taskSpec", (".second",), ()),
    }
    assert held("T7", "item") == {
        ("unknown", "taskSpec[*]", (), ()),
        ("self_field", "self.items", ("[*]",), ()),
    }
    assert held("T8", "g") == {
        ("parameter", "jobSpec", (".Files", "[*]"), ()),
        ("parameter", "jobSpec", (".PandaID",), ()),
    }
    assert held("T9", "spec") == {("self_field", "self.specs", ("['a']",), ())}
    assert held("T10", "count") == {
        ("parameter", "taskSpec", (".nFiles",), ()),
        ("constant", "0", (), ()),
    }
    assert held("T11", "both") == {
        ("parameter", "taskSpec", (".first",), ()),
        ("parameter", "jobSpec", (".PandaID",), ()),
    }
    assert ("parameter", "jobSpec", (".Files", "[*]", ".fsize"), ()) in held(
        "T12", "total"
    )


DICT_KEYS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, ddm_if, dataset_name):
                replica_map = {dataset_name: ddm_if.listDatasetReplicas(dataset_name)}
                info = {}
                for rse, data_list in replica_map[dataset_name].items():
                    flag = False
                    for data in data_list:
                        if data["found"]:
                            flag = True
                    info[rse] = {"flag": flag}
                for rse in info:
                    if info[rse]["flag"]:  # T1
                        self.a = 1  # R1
                for name in {"x": 1, "y": 2}:
                    if name:  # T2
                        self.a = 2  # R2
                for value in [3, 4]:
                    if value:  # T3
                        self.a = 3  # R3
        """,
}


def test_a_loop_over_a_value_known_as_a_dict_takes_its_keys_not_what_its_values_hold(
    tmp_path: Path,
) -> None:
    """``get_sites_with_data``'s shape: ``replica_availability_info[tmp_rse] = {...}`` puts a dict under a key that is
    not a constant, so its value sits at ``[*]``, where a list's element sits too; ``for tmp_rse in
    replica_availability_info`` read the dict put as ``tmp_rse`` -- its ``False`` / ``True`` and its key ``'flag'``.
    A loop over a value known as a dict (the path carry's ``_is_dict``) takes its keys alone: a key of the dict made
    empty is what its put was keyed by -- ``rse``, each pair's first of what ``listDatasetReplicas`` returns, a call
    outside --; a dict literal's keys are ``'x'`` and ``'y'``, not its values too; a list's elements are as before."""
    arms = tuple(("extractCommon", f"R{n}") for n in (1, 2, 3))
    fragment = _build(tmp_path, DICT_KEYS, arms)

    def held(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, DICT_KEYS) and one.name == name
        ]
        return {
            (one.kind, one.name, tuple(one.steps), tuple(one.paths))
            for one in guard.sources
        }

    assert held("T1", "rse") == {("unknown", "ddm_if.listDatasetReplicas[*][0]", (), ())}
    assert held("T2", "name") == {
        ("constant", "'x'", (), ()),
        ("constant", "'y'", (), ()),
    }
    assert held("T3", "value") == {
        ("constant", "3", (), ()),
        ("constant", "4", (), ()),
    }


SITE_DATA = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
KEYED_PUTS = {
    BASE: """\
        from pandaserver.taskbuffer.db_proxy_mods.task_module import Checker


        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, scanSiteList):
                nWNmap = Checker().getCurrentSiteData()
                for tmpSiteName in scanSiteList:
                    one = nWNmap[tmpSiteName]["getJob"]
                    if one == 0:  # T1
                        self.a = 1  # R1
                    other = nWNmap[tmpSiteName]["flag"]
                    if other:  # T2
                        self.a = 2  # R2
        """,
    SITE_DATA: """\
        class Checker:
            def getCurrentSiteData(self):
                sql = "SELECT siteid,getJob,updateJob FROM ATLAS_PANDAMETA.SiteData WHERE HOURS=3 "
                self.cur.execute(sql, {})
                res = self.cur.fetchall()
                ret = {}
                for site, getJob, updateJob in res:
                    ret[site] = {"getJob": getJob, "updateJob": updateJob}
                return ret
        """,
}


def test_a_step_cutting_away_some_of_a_value_s_ways_leaves_them_out_and_falls_back_once_where_it_cuts_away_all(
    tmp_path: Path,
) -> None:
    """``doBrokerage``'s ``nPilot``: the callee puts ``{"getJob": getJob, "updateJob": updateJob}`` into ``ret``
    under each site, and the caller reads ``nWNmap[tmpSiteName]["getJob"]``.  The step ``['getJob']`` takes the
    local ``getJob`` (the rows' second column) and cuts away the literal's keys and its other value.  Each way cut
    away was read as a value no way reaches -- ``'getJob'['getJob']``, ``'updateJob'['getJob']``,
    ``self.cur.fetchall[*][2]['getJob']`` --; now they are left out, and only where the step leaves none of the
    value's ways (``["flag"]``, which no put holds) is the part a value no way reaches, once: here the dict's own
    element, which a put under a key not read may hold."""
    arms = (("extractCommon", "R1"), ("extractCommon", "R2"))
    fragment = _build(tmp_path, KEYED_PUTS, arms)

    def held(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, KEYED_PUTS) and one.name == name
        ]
        return {
            (one.kind, one.name, tuple(one.steps), tuple(one.paths))
            for one in guard.sources
        }

    assert held("T1", "one") == {
        ("database", "self.cur.fetchall", ("[*]", "[1]"), ()),
        ("unknown", "{}", ("[*]", "['getJob']"), ()),
    }
    assert held("T2", "other") == {("unknown", "{}", ("[*]", "['flag']"), ())}


def _held_through(
    fragment: MapFragment, sources: dict[str, str], marker: str, name: str
) -> set[tuple]:
    (guard,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(BASE, marker, sources) and one.name == name
    ]
    return {
        (
            one.kind,
            one.name,
            tuple(one.steps),
            tuple(one.paths),
            tuple((through.call, through.gives) for through in one.through),
        )
        for one in guard.sources
    }


FORMATTED = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, user):
                text = f"killed by {user}"
                if text == "x":  # T1
                    self.a = 1  # R1
        """,
}


def test_an_f_string_holds_its_values_and_literal_parts_through_it_not_a_value_itself(
    tmp_path: Path,
) -> None:
    """An f-string was left to the path carry, which says only that a source or a part of it sits in the value:
    ``f'killed by {user}'`` was ``user`` itself.  It is read in place now: each ``{}``'s value and each literal
    part, through ``f''`` (text, a text holding it)."""
    fragment = _build(tmp_path, FORMATTED, (("extractCommon", "R1"),))
    assert _held_through(fragment, FORMATTED, "T1", "text") == {
        ("constant", "'killed by '", (), (), (("f''", "text"),)),
        ("parameter", "user", (), (), (("f''", "text"),)),
    }


OPERATED = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def choose(self, rse_set):
                return list(rse_set)[0]

            def counted(self, stats_list, extra):
                return stats_list + extra

            def extractCommon(self, taskSpec, user):
                product = taskSpec.walltime * 2
                if product > 3:  # T1
                    self.a = 1  # R1
                wall = taskSpec.walltime
                wall *= 2
                if wall > 3:  # T2
                    self.a = 2  # R2
                message = "%s/%s" % (user, taskSpec.name)
                if message:  # T3
                    self.a = 3  # R3
                first = list(taskSpec.sites - taskSpec.excluded)[0]
                if first:  # T4
                    self.a = 4  # R4
                either = list(taskSpec.sites | user)[0]
                if either:  # T5
                    self.a = 5  # R5
                both = set(taskSpec.sites)
                both &= set(user)
                chosen = self.choose(both)
                if chosen:  # T6
                    self.a = 6  # R6
                kept = set(taskSpec.sites)
                kept -= set(taskSpec.excluded)
                picked = self.choose(kept)
                if picked:  # T7
                    self.a = 7  # R7
                parts = {"k": taskSpec.nfiles - user.nused}
                whole = parts["k"]
                if whole:  # T8
                    self.a = 8  # R8
                for job in taskSpec.jobs + [user]:
                    if job:  # T9
                        self.a = 9  # R9
                stats_list = list(taskSpec.counts.items())
                stats_list += list(user.counts.items())
                for site, count in stats_list:
                    if count:  # T10
                        self.a = 10  # R10
                joined = self.counted(list(taskSpec.counts.items()), user.extra)
                for host, number in joined:
                    if number:  # T11
                        self.a = 11  # R11
        """,
}


def test_an_operator_s_value_holds_both_operands_through_the_operator_not_either_itself(
    tmp_path: Path,
) -> None:
    """An arithmetic operator other than ``+`` and its augmented assignment were left to the path carry:
    ``taskSpec.walltime * 2`` was a value no way reaches, ``wall *= 2`` the parameter ``taskSpec`` whole.  They are
    read in place now, as a ``+`` is: both operands through the operator's symbol, computed -- text for a ``%`` on a
    text literal.  (``wall`` still holds ``taskSpec.walltime`` itself too, by the ``=`` that reaches past the
    ``*=``.)  An element of a set or a sequence such an operator makes is an operand's element, past the copy made
    of it and through no operator: both sides' of a ``|``, never the right side's of a ``-``
    (``DataCarousel``'s ``destination_rse`` held ``excluded_destinations[0]``) -- also where a callee takes the
    element of a set an augmented assignment made in its caller (``_choose_tape_source_rse``'s ``list(rse_set)[0]``
    of ``rse_set &= ...``), which the join across the call had left through the ``&``.  A part a container holds
    such a value at is the value whole: ``{"k": a - b}["k"]`` is both operands through the ``-`` (it was ``a``
    itself, ``b`` dropped: ``JobThrottlerBase``'s ``nNotRun_queuelimit``, returned in a dict).  Parts an operand
    held its source at before the operator are the value's own: an element of ``jobs + [user]`` is ``user`` itself,
    of a list of ``.items()`` joined by ``+=`` a value of either dict -- also where the callee joined them -- not
    through the ``+`` (``setupper``'s ``for job in self.jobs + [None]``, ``JobThrottlerBase``'s ``stats_list``)."""
    fragment = _build(
        tmp_path,
        OPERATED,
        tuple(("extractCommon", f"R{n}") for n in range(1, 12)),
    )
    times = (("*", "computed"),)
    assert _held_through(fragment, OPERATED, "T1", "product") == {
        ("constant", "2", (), (), times),
        ("parameter", "taskSpec", (".walltime",), (), times),
    }
    wall = _held_through(fragment, OPERATED, "T2", "wall")
    assert {
        ("constant", "2", (), (), times),
        ("parameter", "taskSpec", (".walltime",), (), times),
    } <= wall
    assert not [one for one in wall if one[:3] == ("parameter", "taskSpec", ())]
    assert _held_through(fragment, OPERATED, "T3", "message") == {
        ("constant", "'%s/%s'", (), (), (("%", "text"),)),
        ("container", "(user, taskSpec.name)", (), (), (("%", "text"),)),
        ("parameter", "user", (), ("[0]",), (("%", "text"),)),
        ("parameter", "taskSpec", (".name",), ("[1]",), (("%", "text"),)),
    }
    copied = (("list", "copy"),)
    assert _held_through(fragment, OPERATED, "T4", "first") == {
        ("parameter", "taskSpec", (".sites", "[0]"), (), copied),
    }
    assert _held_through(fragment, OPERATED, "T5", "either") == {
        ("parameter", "taskSpec", (".sites", "[0]"), (), copied),
        ("parameter", "user", ("[0]",), (), copied),
    }
    copied_twice = (("set", "copy"), ("list", "copy"))
    assert _held_through(fragment, OPERATED, "T6", "chosen") == {
        ("parameter", "taskSpec", (".sites", "[0]"), (), copied_twice),
        ("parameter", "user", ("[0]",), (), copied_twice),
    }
    assert _held_through(fragment, OPERATED, "T7", "picked") == {
        ("parameter", "taskSpec", (".sites", "[0]"), (), copied_twice),
    }
    minus = (("-", "computed"),)
    assert _held_through(fragment, OPERATED, "T8", "whole") == {
        ("parameter", "taskSpec", (".nfiles",), (), minus),
        ("parameter", "user", (".nused",), (), minus),
    }
    assert _held_through(fragment, OPERATED, "T9", "job") == {
        ("parameter", "taskSpec", (".jobs", "[*]"), (), ()),
        ("parameter", "user", (), (), ()),
    }
    assert _held_through(fragment, OPERATED, "T10", "count") == {
        ("parameter", "taskSpec", (".counts", "[*]"), (), copied),
        ("parameter", "user", (".counts", "[*]"), (), copied),
    }
    assert _held_through(fragment, OPERATED, "T11", "number") == {
        ("parameter", "taskSpec", (".counts", "[*]"), (), copied),
        ("parameter", "user", (".extra", "[*]", "[1]"), (), ()),
    }


PUTS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, code, ids, flag, first, second):
                data = {"job_ids": ids}
                if code:
                    data["code"] = code
                sent = data["code"]
                if sent == 3:  # T1
                    self.a = 1  # R1
                ids_sent = data["job_ids"]
                if ids_sent:  # T2
                    self.a = 2  # R2
                other = {"task_id": ids}
                if flag:
                    other["flag"] = True
                got = other.get("flag", False)
                if got:  # T3
                    self.a = 3  # R3
                both = {"k": first}
                both["k"] = second
                kept = both["k"]
                if kept:  # T4
                    self.a = 4  # R4
        """,
}


def test_an_element_of_a_literal_s_container_is_also_what_is_put_into_it_under_that_key(
    tmp_path: Path,
) -> None:
    """An element step on a container a literal made with entries read its entries alone: a key put into it later
    was a value no way reaches (``Client.kill_jobs`` builds ``{"job_ids": job_ids}`` and puts ``code`` under ``if
    code:``).  The puts into the value are read as a container made empty has them read: each put's value the step
    may take, beside the entries."""
    fragment = _build(
        tmp_path, PUTS, tuple(("extractCommon", f"R{n}") for n in range(1, 5))
    )
    assert _held_through(fragment, PUTS, "T1", "sent") == {
        ("parameter", "code", (), (), ())
    }
    assert _held_through(fragment, PUTS, "T2", "ids_sent") == {
        ("parameter", "ids", (), (), ())
    }
    assert _held_through(fragment, PUTS, "T3", "got") == {
        ("constant", "True", (), (), ()),
        ("constant", "False", (), (), ()),
    }
    assert _held_through(fragment, PUTS, "T4", "kept") == {
        ("parameter", "first", (), (), ()),
        ("parameter", "second", (), (), ()),
    }


API = "pandaserver/api/v1/job_api.py"
CLIENT = "pandaserver/userinterface/Client.py"
SENT = {
    "pandaserver/api/v1/http_client.py": """\
        api_url_ssl = "https://server/api/v1"


        class HttpClient:
            def get(self, url, data):
                return 0, data

            def post(self, url, data):
                return 0, data

            def post_files(self, url, data, encoding=None):
                return 0, data
        """,
    "pandaserver/server/panda.py": """\
        from pandaserver.api.v1 import job_api as job_api_v1


        def module_mapping():
            return {"v1": {"job": {"module": job_api_v1}}}
        """,
    API: """\
        def kill(req, job_ids, code=None):
            if code == 10:  # T1
                req.killed = job_ids  # R1
            return job_ids
        """,
    CLIENT: """\
        from pandaserver.api.v1.http_client import HttpClient as HttpClientV1
        from pandaserver.api.v1.http_client import api_url_ssl as api_url_ssl_v1


        def kill_jobs(job_ids, code=None):
            http_client = HttpClientV1()
            url = f"{api_url_ssl_v1}/job/kill"
            data = {"job_ids": job_ids}
            if code:
                data["code"] = code
            status, output = http_client.post(url, data)  # P1
            return status, output
        """,
    "pandaserver/daemons/scripts/copyArchive.py": """\
        from pandaserver.userinterface import Client


        def main():
            Client.kill_jobs([1], 10)
        """,
}


def test_an_endpoint_s_parameter_is_also_what_the_corpus_s_client_sends_its_route(
    tmp_path: Path,
) -> None:
    """An endpoint's parameter had no caller in the corpus, only the server's routing: ``job_api.kill``'s ``code``
    was a stop.  The corpus's client sends to the route (``f"{api_url_ssl_v1}/job/kill"``): the request's element
    under the parameter's name is read at the send, through ``HttpClient.post`` (decoded), and where the request
    may lack the key -- ``code`` is put under ``if code:`` -- the parameter's default, which the server binds then.
    The callers outside the corpus stay a stop.  Both ways are marked sent, the send last on their route; the ways of
    ``Client.kill_jobs``' ``code``, from a call of the corpus, are not."""
    fragment = _build(tmp_path, SENT, (("kill", "R1"),), base=API)
    send = f"{CLIENT}:{_line(CLIENT, 'P1', SENT)}"

    def record(owner: str, name: str) -> ParameterFrom:
        (found,) = [
            one
            for one in fragment.parameter_froms
            if one.owner == owner and one.parameter == name
        ]
        return found

    code = record(f"{API}::kill", "code")
    assert {
        (
            one.kind,
            one.name,
            tuple((call.call, call.gives) for call in one.through),
            tuple(one.route),
            one.sent,
        )
        for one in code.sources
    } == {
        ("parameter", "code", (("HttpClient.post", "decoded"),), (send,), True),
        ("constant", "None", (), (send,), True),
    }
    assert [one.kind for one in code.stops] == ["no_caller", "missed"]
    assert {
        (one.kind, one.name, one.sent)
        for one in record(f"{CLIENT}::kill_jobs", "code").sources
    } == {("constant", "10", False)}


def test_a_send_of_the_corpus_s_client_is_a_way_into_its_route_s_handler(tmp_path: Path) -> None:
    """``Client.kill_jobs`` posts to ``f"{api_url_ssl_v1}/job/kill"`` and returns the reply: the server's
    ``job_api.kill`` runs within its pass.  No call of the corpus names the handler -- the server's routing table runs
    it --, so copyArchive's ``main``, which kills jobs through the client, reached nothing the kill writes (walk w14,
    W14-a's third).  The send is an edge into the handler (``sent``, its callee the route), beside the call into
    ``HttpClient.post`` at the same line, and a closure from ``main`` goes on into the handler.  Placed once: the same
    sends again add nothing."""
    modules = []
    for rel, text in SENT.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(
                package=rel.split("/", 1)[0],
                rel_path=rel,
                tree=parsed[1],
                source=textwrap.dedent(text),
                blob_sha=blob_sha(text),
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    rows = reach.graph(calls, "m", "v", _DatabaseLeaves())
    assert reach.add_sent(rows, endpoints.sent_ways(calls, trees)) == 1
    (client,) = [row for row in rows if row.owner == f"{CLIENT}::kill_jobs"]
    send = _line(CLIENT, "P1", SENT)
    assert [
        (one.how, one.callee, one.to, one.lines, one.conditions)
        for one in client.calls
        if one.line == send
    ] == [
        ("call", "http_client.post", "pandaserver/api/v1/http_client.py::HttpClient.post", [send], []),
        (reach.HOW_SENT, "v1 job/kill", f"{API}::kill", [send], []),
    ]
    came = reach.ReachGraph(rows).closure(["pandaserver/daemons/scripts/copyArchive.py::main"])
    assert (f"{API}::kill", "") in came
    assert reach.add_sent(rows, endpoints.sent_ways(calls, trees)) == 0


CHOSEN = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def counted(self, params, wanted):
                if wanted:  # T1
                    size = int(params["nEvents"])  # B1
                    return size
                raise ValueError("not wanted")

            def items(self, params, flag):
                if flag:  # T2
                    found = params["jobParameters"]  # B2
                else:
                    found = params["log"]  # B3
                return found

            def extractCommon(self, params, wanted, flag):
                size = self.counted(params, wanted)
                if size > 10:  # T3
                    self.a = 1  # R1
                for item in self.items(params, flag):
                    if item["type"] == "template":  # T4
                        self.a = 2  # R2
        """,
}


def test_the_tests_on_the_way_to_a_place_a_way_goes_through_have_guard_froms(
    tmp_path: Path,
) -> None:
    """The tests on the way to where a way ends had GuardFroms (which binding a run made); a way that went on past a
    statement left its tests unasked.  So do the tests on the way to a call outside the corpus or an operator the way
    went through (``int(params["nEvents"])`` under ``if wanted:``, the way ending at the parameter) and to a binding
    that was one of several reaching its read (``found = params["jobParameters"]`` under ``if flag:``, ``found =
    params["log"]`` under its ``else``), which the way's source keeps as *chosen*.  A read one binding reaches
    chooses nothing."""
    fragment = _build(
        tmp_path, CHOSEN, (("extractCommon", "R1"), ("extractCommon", "R2"))
    )

    def place(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, CHOSEN)}"

    def guard(marker: str, name: str) -> GuardFrom:
        (found,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, CHOSEN) and one.name == name
        ]
        return found

    assert _line(BASE, "B1", CHOSEN) in guard("T1", "wanted").calls
    assert {_line(BASE, "B2", CHOSEN), _line(BASE, "B3", CHOSEN)} <= set(
        guard("T2", "flag").calls
    )
    assert {
        (tuple(through.at for through in one.through), tuple(one.chosen))
        for one in guard("T3", "size").sources
    } == {((place("B1"),), ())}
    assert {
        (tuple(one.steps), tuple(one.chosen)) for one in guard("T4", "item").sources
    } == {
        (("['jobParameters']", "[*]"), (place("B2"),)),
        (("['log']", "[*]"), (place("B3"),)),
    }


ROUTED = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def counted(self, params):
                return params["nEvents"]

            def sized(self, params, wanted):
                if wanted:  # T1
                    return self.counted(params)  # C1
                raise ValueError("not wanted")

            def extractCommon(self, params, wanted):
                size = self.sized(params, wanted)  # C2
                if size > 10:  # T2
                    self.a = 1  # R1
        """,
}


def test_the_tests_on_the_way_to_a_call_of_the_corpus_a_way_goes_through_have_guard_froms(
    tmp_path: Path,
) -> None:
    """A call of the corpus on a way -- one whose return the value is, or the caller's that hands it in -- is a place
    on it as an operator's statement is: the tests on the way to it say whether the call that gave the value ran
    (``return self.counted(params)`` under ``if wanted:``, the way going on to the parameter).  They have
    GuardFroms, the call's line among their *calls*."""
    fragment = _build(tmp_path, ROUTED, (("extractCommon", "R1"),))

    def place(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, ROUTED)}"

    (size,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(BASE, "T2", ROUTED) and one.name == "size"
    ]
    assert {
        (one.kind, one.name, frozenset(one.route), tuple(one.at), tuple(one.through))
        for one in size.sources
    } == {("parameter", "params", frozenset({place("C1"), place("C2")}), (), ())}
    (wanted,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(BASE, "T1", ROUTED) and one.name == "wanted"
    ]
    assert _line(BASE, "C1", ROUTED) in wanted.calls


MIXED_ROWS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def recordQueuing(self, spec):
                if spec is None:
                    self.cur.execute("SELECT jediTaskID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {})
                    res = self.cur.fetchone()
                    taskID, status = res
                else:
                    taskID = spec.jediTaskID
                if taskID:  # T1
                    self.a = 1  # R1

            def fixFiles(self, secondary_id):
                if secondary_id is not None:
                    idList = [secondary_id]
                else:
                    self.cur.execute("SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE jediTaskID=:t", {})
                    res = self.cur.fetchall()
                    idList = [one for (one,) in res]
                for one_id in idList:
                    if one_id:  # T2
                        self.a = 2  # R2
        """,
}


def test_a_binding_the_carry_says_holds_rows_and_other_ways_is_read_as_any_other(
    tmp_path: Path,
) -> None:
    """Where the path carry's answer for an unpacking or a loop's target held rows, it was kept whole, its other
    ways too -- the carry's word that a source or a part of it sits somewhere in the value: ``taskID`` held ``spec``
    whole, of the ``else`` branch's ``spec.jediTaskID`` (and ``for fileSpec in jobSpec.Files``, refilled with files
    packed from rows, held ``job``, which ``jobSpec`` copies).  Only an answer of rows alone is kept now; another is
    read as any binding is: ``taskID`` is a row's or ``spec.jediTaskID``; ``one_id``, of ``[secondary_id]`` or of
    rows, keeps ``secondary_id`` itself, as before."""
    fragment = _build(
        tmp_path, MIXED_ROWS, (("recordQueuing", "R1"), ("fixFiles", "R2"))
    )
    assert _held_through(fragment, MIXED_ROWS, "T1", "taskID") == {
        ("rows", f"m:{BASE}::recordQueuing@7", (), (), ()),
        ("parameter", "spec", (".jediTaskID",), (), ()),
    }
    assert _held_through(fragment, MIXED_ROWS, "T2", "one_id") == {
        ("rows", f"m:{BASE}::fixFiles@19", (), (), ()),
        ("parameter", "secondary_id", (), (), ()),
    }


VIEWS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.specs = {}

            def extractCommon(self, jediTaskID, taskSpec, jobSpec):
                for spec in self.specs.values():
                    if spec.site == "a":  # T1
                        self.a = 1  # R1
                chosen = list(self.specs.values())
                if chosen[0] == "b":  # T2
                    self.b = 1  # R2
                for key, value in taskSpec.params.items():
                    if key == "c" and value == "d":  # T3
                        self.c = 1  # R3
                kept = jobSpec.Files.copy()
                if kept[0].lfn == "e":  # T4
                    self.e = 1  # R4
                pair = taskSpec.params.popitem()
                if pair[1] == "f":  # T5
                    self.f = 1  # R5
                names = list(self.specs.keys())
                if names[0] == "g":  # T6
                    self.g = 1  # R6
                local = {"k": jobSpec}
                for one in local.values():
                    if one.PandaID == 1:  # T7
                        self.h = 1  # R7
        """,
}


def test_a_view_or_a_copy_of_a_container_holds_its_values_where_callfacts_says_and_none_of_its_keys(
    tmp_path: Path,
) -> None:
    """``d.values()`` and ``xs.copy()`` hold the container's values at ``[*]``, ``d.items()`` at each pair's
    second, ``d.popitem()`` at its second (callfacts.Give, as the path carry reads them): a loop over a view takes
    the container's value.  A key is not read -- what is put records its spelling, not its ways --: a pair's first is
    a value not read, a view of the keys a call not read, and a dict literal's key is not one of its values (T7)."""
    arms = tuple(("extractCommon", f"R{n}") for n in range(1, 8))
    fragment = _build(tmp_path, VIEWS, arms)

    def held(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, VIEWS) and one.name == name
        ]
        return {
            (one.kind, one.name, tuple(one.steps), tuple(one.paths))
            for one in guard.sources
        }

    assert held("T1", "spec") == {("self_field", "self.specs", ("[*]",), ())}
    assert held("T2", "chosen") == {("self_field", "self.specs", ("[*]",), ("[*]",))}
    assert held("T3", "key") == {("unknown", "taskSpec.params[*][0]", (), ())}
    assert held("T3", "value") == {("parameter", "taskSpec", (".params", "[*]"), ())}
    assert held("T4", "kept") == {("parameter", "jobSpec", (".Files", "[*]"), ("[*]",))}
    assert held("T5", "pair") == {
        ("parameter", "taskSpec", (".params", "[*]"), ("[1]",))
    }
    assert {kind for kind, *_rest in held("T6", "names")} == {"call"}
    assert held("T7", "one") == {("parameter", "jobSpec", (), ())}


JOB_MODULE = "pandaserver/taskbuffer/db_proxy_mods/job_module.py"
JOINED = {
    JOB_MODULE: """\
        comment = " /* x */"


        class JobModule:
            def listReports(self, limit):
                sql = "SELECT PandaID,jobStatus,attemptNr FROM ATLAS_PANDA.Job_Output_Report WHERE rownum<=:limit "
                self.cur.execute(sql + comment, {":limit": limit})
                retVal = self.cur.fetchall()
                head = retVal[: limit // 10]
                if head == []:  # T1
                    self.a = 1  # R1
                retVal = head + retVal[limit // 10 :]
                retVal = retVal[:limit]
                for one in retVal:
                    if one[2] == 3:  # T2
                        self.b = 1  # R2
                    tries = one[2] + 1
                    if tries == 4:  # T3
                        self.c = 1  # R3
                total = 0
                for one in retVal:
                    total += one[2]
                if total == 5:  # T4
                    self.d = 1  # R4
        """,
}


def test_a_slice_is_the_value_itself_and_a_plus_holds_its_sides_whose_element_is_a_side_s(
    tmp_path: Path,
) -> None:
    """``listJobOutputReport``'s shape: a slice of the rows is the rows (T1), not a row; the rows joined of two
    slices and sliced again are the rows, a row of them a row (T2).  A ``+`` holds each side's ways through the
    ``+`` -- ``one[2] + 1`` computed from the row's ``[2]`` and ``1`` (T3) --; an element of its value is a side's,
    the ``+`` left.  A ``+=`` is a ``+`` of what the name held and its value, each ``+=`` once in a loop (T4)."""
    arms = tuple(("listReports", f"R{n}") for n in range(1, 5))
    fragment = _build(tmp_path, JOINED, arms, base=JOB_MODULE)

    def held(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(JOB_MODULE, marker, JOINED) and one.name == name
        ]
        return {
            (
                one.kind,
                one.name,
                tuple(one.steps),
                tuple(one.paths),
                tuple((t.call, t.gives, t.after_steps) for t in one.through),
            )
            for one in guard.sources
        }

    added = ("+", "added")
    assert held("T1", "head") == {("database", "self.cur.fetchall", (), (), ())}
    assert held("T2", "one") == {("database", "self.cur.fetchall", ("[*]",), (), ())}
    assert held("T3", "tries") == {
        ("database", "self.cur.fetchall", ("[*]", "[2]"), (), ((*added, 2),)),
        ("constant", "1", (), (), ((*added, 0),)),
    }
    assert held("T4", "total") == {
        ("constant", "0", (), (), ()),
        ("constant", "0", (), (), ((*added, 0),)),
        ("database", "self.cur.fetchall", ("[*]", "[2]"), (), ((*added, 2),)),
    }


BINDINGS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.flag = None

            def extractCommon(self, jediTaskID, taskSpec, jobSpec):
                if jobSpec:  # T2
                    modTime = taskSpec.modificationTime  # B7
                else:
                    modTime = 0  # B3
                if (jediTaskID - modTime) > 24:  # T0
                    ignore = False  # B1
                else:
                    ignore = True  # B2
                self.check(ignore)
                self.check(self.chosen(jediTaskID))

            def chosen(self, value):
                if value:  # T4
                    return "a"  # B4
                else:
                    return "b"  # B5

            def check(self, ignore_error, strict=False):  # B6
                if ignore_error or strict:  # T1
                    self.a = 1  # R1
        """,
}


def test_the_tests_on_the_way_to_a_source_s_own_statement_have_guards_on_through_their_own_sources(
    tmp_path: Path,
) -> None:
    """Which of the constants one call hands in a run made is told by the test on the way to its binding
    (``add_main``'s ``if (timeNow - modTime) > ...: ignoreTmpError = False``): each source says where it ends
    (:attr:`HeldSource.at`) and the tests on the way there have GuardFroms, its line among their *calls* -- in the
    callee for a value a return hands back (T4), and on through those guards' own sources (T2 guards ``modTime``'s
    ``0``).  A parameter's default the call leaves it to is where it is written, in the callee."""
    fragment = _build(tmp_path, BINDINGS, (("check", "R1"),))

    def at(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, BINDINGS)}"

    def ends(func: str, parameter: str) -> set[tuple]:
        (record,) = [
            one
            for one in fragment.parameter_froms
            if one.owner.endswith(f"::{func}") and one.parameter == parameter
        ]
        return {(one.kind, one.name, tuple(one.at)) for one in record.sources}

    assert ends("check", "ignore_error") == {
        ("constant", "False", (at("B1"),)),
        ("constant", "True", (at("B2"),)),
        ("constant", "'a'", (at("B4"),)),
        ("constant", "'b'", (at("B5"),)),
    }
    assert ends("check", "strict") == {("constant", "False", (at("B6"),))}
    # A parameter is bound where the function is entered, by no statement.
    assert ends("chosen", "value") == {("parameter", "jediTaskID", ())}

    def calls(func: str, marker: str) -> set[int]:
        guards = [
            one
            for one in fragment.guard_froms
            if one.owner.endswith(f"::{func}")
            and one.test_line == _line(BASE, marker, BINDINGS)
        ]
        assert guards, (func, marker)
        return {line for one in guards for line in one.calls}

    def line(marker: str) -> int:
        return _line(BASE, marker, BINDINGS)

    assert calls("extractCommon", "T0") == {line("B1"), line("B2")}
    assert calls("chosen", "T4") == {line("B4"), line("B5")}
    # B7's way ends at the parameter, at no statement; it is one of the two bindings the read at T0 reaches (chosen).
    assert calls("extractCommon", "T2") == {line("B7"), line("B3")}


CHECKER = "pandajedi/jedicore/Checker.py"
DEFAULTED = {
    BASE: """\
        from pandajedi.jedicore.Checker import Checker


        class TaskRefinerBase:
            def extractCommon(self, jediTaskID):
                checker = Checker()
                checker.look(jediTaskID)
                checker.look(jediTaskID, use_json=True)  # C1
        """,
    CHECKER: """\
        class Checker:
            def __init__(self):
                self.a = None

            def look(self, jobs, use_json=False):  # D1
                if use_json:  # T1
                    self.a = 1  # R1
        """,
}


def test_a_parameter_s_default_is_placed_where_it_is_written_not_in_the_caller_s_file(
    tmp_path: Path,
) -> None:
    """``peekJobs``' ``use_json: bool = False``, which a call in ``copyArchive.main`` leaves to its default: the
    default ends at its line in the callee's file, though the caller's function spans the same line number in its
    own file."""
    fragment = _build(tmp_path, DEFAULTED, (("look", "R1"),), base=CHECKER)
    (record,) = [
        one
        for one in fragment.parameter_froms
        if one.owner.endswith("::look") and one.parameter == "use_json"
    ]
    assert _line(CHECKER, "D1", DEFAULTED) == 5
    assert 5 in range(5, _line(BASE, "C1", DEFAULTED) + 1)
    assert {(one.kind, one.name, tuple(one.at)) for one in record.sources} == {
        ("constant", "False", (f"{CHECKER}:5",)),
        ("constant", "True", (f"{BASE}:{_line(BASE, 'C1', DEFAULTED)}",)),
    }


EXCEPTIONS = "pandaserver/srvcore/exceptions.py"
DDM = "pandaserver/dataservice/ddm.py"
PLUGIN = "pandaserver/dataservice/adder_atlas_plugin.py"
CAUGHT = {
    EXCEPTIONS: """\
        class FileRegistrationError(Exception):
            def __init__(self, message: str = "", fatal: bool = False):  # E1
                super().__init__(message)
                self.fatal = fatal
        """,
    DDM: """\
        from pandaserver.srvcore.exceptions import FileRegistrationError


        class RucioAPI:
            def register(self, files):
                if not files:
                    raise FileRegistrationError("no files", fatal=True)  # F1
                raise FileRegistrationError("failed")  # F2
        """,
    PLUGIN: """\
        from pandaserver.dataservice.ddm import RucioAPI
        from pandaserver.srvcore.exceptions import FileRegistrationError


        class AdderAtlasPlugin:
            def __init__(self):
                self.result = None

            def register_files(self, files):
                try:
                    RucioAPI().register(files)
                except FileRegistrationError as e:  # H1
                    is_fatal = e.fatal
                    if is_fatal:  # T1
                        self.result = 1  # R1
                except Exception as e:
                    if e.args:  # T2
                        self.result = 2  # R2
        """,
}


def test_a_name_a_handler_binds_is_an_object_of_the_class_caught_whose_field_is_read_from_the_raises(
    tmp_path: Path,
) -> None:
    """``AdderAtlasPlugin.register_files``' ``except FileRegistrationError as e: is_fatal = e.fatal``: ``e`` is an
    object of the class, placed at the handler, so ``fatal`` is read where the class sets it -- the ``__init__``'s
    parameter, handed ``True`` by one raise and left to its default by the other.  ``except Exception as e`` names
    no class of the corpus: no object."""
    fragment = _build(
        tmp_path,
        CAUGHT,
        (("register_files", "R1"), ("register_files", "R2")),
        base=PLUGIN,
    )
    (fatal,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(PLUGIN, "T1", CAUGHT)
    ]
    assert fatal.name == "is_fatal"
    assert {
        (one.kind, one.name, tuple(one.steps), one.site_owner, tuple(one.at))
        for one in fatal.sources
    } == {
        (
            "object",
            "FileRegistrationError",
            (".fatal",),
            f"{EXCEPTIONS}::FileRegistrationError",
            (f"{PLUGIN}:{_line(PLUGIN, 'H1', CAUGHT)}",),
        )
    }
    (field,) = [
        one
        for one in fragment.field_froms
        if one.owner == f"{EXCEPTIONS}::FileRegistrationError" and one.field == "fatal"
    ]
    assert {
        (source.kind, source.name)
        for binding in field.bindings
        for source in binding.sources
    } == {("parameter", "fatal")}
    (handed,) = [
        one
        for one in fragment.parameter_froms
        if one.owner == f"{EXCEPTIONS}::__init__" and one.parameter == "fatal"
    ]
    assert {(one.kind, one.name, tuple(one.at)) for one in handed.sources} == {
        ("constant", "True", (f"{DDM}:{_line(DDM, 'F1', CAUGHT)}",)),
        ("constant", "False", (f"{EXCEPTIONS}:{_line(EXCEPTIONS, 'E1', CAUGHT)}",)),
    }
    (other,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(PLUGIN, "T2", CAUGHT)
    ]
    assert "object" not in {one.kind for one in other.sources}


WALRUS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, ds_list_dict, f):
                if pseudo := ds_list_dict["pseudo"]:  # T1
                    self.a = 1  # R1
                if (n := f.count()) is not None and n == 0:  # T2
                    self.a = 2  # R2
                if m := f.other():  # T3
                    if m > 3:  # T4
                        self.a = 3  # R3
        """,
}


def test_a_walrus_is_its_value_where_its_own_test_reads_it_and_after(
    tmp_path: Path,
) -> None:
    """``if pseudo_coll_list := ds_list_dict["pseudo_coll_list"]:`` in ``TaskRefiner.runImpl``: the guard reads the
    name the test binds -- at the walrus itself, or after it in the same test (``nStaging == 0``) -- as its value;
    bindings are read by statements, which once left it unbound there.  A later statement reads it the same."""
    fragment = _build(
        tmp_path,
        WALRUS,
        (("extractCommon", "R1"), ("extractCommon", "R2"), ("extractCommon", "R3")),
    )

    def ways(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, WALRUS) and one.name == name
        ]
        assert guard.stops == []
        return {
            (one.kind, one.name, tuple(one.steps), tuple(one.at))
            for one in guard.sources
        }

    def at(marker: str) -> tuple[str]:
        return (f"{BASE}:{_line(BASE, marker, WALRUS)}",)

    assert ways("T1", "pseudo") == {("parameter", "ds_list_dict", ("['pseudo']",), ())}
    assert ways("T2", "n") == {("call", "f.count", (), at("T2"))}
    assert ways("T3", "m") == {("call", "f.other", (), at("T3"))}
    assert ways("T4", "m") == {("call", "f.other", (), at("T3"))}


MERGE = "pandaserver/taskbuffer/db_proxy_mods/job_module.py"
RETURNED = {
    BASE: """\
        from pandaserver.taskbuffer.db_proxy_mods.job_module import JobModule


        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, pandaID):
                isValid, tmpMsg = JobModule().viaName(pandaID)
                if isValid is False:  # T1
                    self.a = 1  # R1
                pair = JobModule().isValidMergeJob(pandaID)
                if pair:  # T2
                    self.a = 2  # R2
        """,
    MERGE: """\
        class JobModule:
            def isValidMergeJob(self, pandaIDs):
                try:
                    retVal = True  # V1
                    retMsg = ""  # M1
                    sqlC = "SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID "
                    for tmpPandaID in pandaIDs:
                        varMap = {}
                        varMap[":PandaID"] = tmpPandaID
                        self.cur.execute(sqlC, varMap)
                        resC = self.cur.fetchone()
                        if resC[0] != "merging":
                            retVal = False  # V2
                            retMsg = resC[0]  # M2
                            break
                    return retVal, retMsg
                except Exception:
                    return None, ""  # E1

            def viaName(self, pandaIDs):
                ret = self.isValidMergeJob(pandaIDs)
                return ret
        """,
}


def test_a_returned_tuple_holding_a_row_s_value_holds_its_other_elements_too(
    tmp_path: Path,
) -> None:
    """``isValid, tmpMsg = taskBuffer.isValidMergeJob(pandaID, jediTaskID)`` in ``copyArchive.main``: the proxy's
    ``return retVal, retMsg``, handed back through ``TaskBuffer``'s ``ret``, holds ``retVal``'s ``True`` and
    ``False`` at ``[0]`` though ``retMsg`` holds a row's value -- a literal is read by its elements before the carry
    is asked whether it is rows, which once took the tuple whole for the row and left only the handler's ``None``."""
    fragment = _build(
        tmp_path, RETURNED, (("extractCommon", "R1"), ("extractCommon", "R2"))
    )

    def ways(marker: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.owner.startswith(f"{BASE}::")
            and one.test_line == _line(BASE, marker, RETURNED)
        ]
        return {(one.kind, one.name, tuple(one.at)) for one in guard.sources}

    def at(*markers: str) -> tuple[str, ...]:
        return tuple(f"{MERGE}:{_line(MERGE, marker, RETURNED)}" for marker in markers)

    assert ways("T1") == {
        ("constant", "True", at("V1")),
        ("constant", "False", at("V2")),
        ("constant", "None", at("E1")),
    }
    assert {(kind, name) for kind, name, _at in ways("T2")} >= {
        ("constant", "True"),
        ("constant", "False"),
        ("constant", "''"),
        ("constant", "None"),
    }
    assert "rows" in {kind for kind, _name, _at in ways("T2")}


PRINTED = {
    BASE: """\
        from pandaserver.taskbuffer.db_proxy_mods.job_module import JobModule


        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, jediTaskID, flag):
                scoutSucceeded, extraInfo = JobModule().getScoutJobData_JEDI(jediTaskID)  # C1
                if scoutSucceeded and extraInfo["nNewJobs"] > 2:  # T1
                    self.a = 1  # R1
                ids = JobModule().getIDs(jediTaskID, flag)  # C2
                if ids == []:  # T2
                    self.a = 2  # R2
                value = JobModule().getFlag(flag)  # C3
                if value:  # T3
                    self.a = 3  # R3
                info = JobModule().getInfo()  # C4
                part = info["a"]
                if part:  # T4
                    self.a = 4  # R4
        """,
    MERGE: """\
        import logging

        _logger = logging.getLogger("x")


        class JobModule:
            def getScoutJobData_JEDI(self, jediTaskID):
                extraInfo = {}  # V0
                scoutSucceeded = True  # V1
                if not jediTaskID:
                    scoutSucceeded = False  # V2
                extraInfo["nNewJobs"] = 3
                _logger.debug(f"succeeded={scoutSucceeded} extra={str(extraInfo)} n={len(extraInfo)}")  # P1
                return scoutSucceeded, extraInfo

            def getIDs(self, jediTaskID, flag):
                ids = []  # V3
                if flag:
                    _logger.debug(f"one side {len(ids)}")  # P2
                    return ids
                _logger.debug(f"got {len(ids)} ids")  # P3
                ids.append(jediTaskID)
                return ids

            def getFlag(self, flag):
                value = None  # V4
                if flag:
                    _logger.debug(f"flag {value}")  # P4
                return value

            def getInfo(self):
                info = {"a": 1}  # V5
                _logger.debug(f"info={info}")  # P5
                return info
        """,
}


def test_a_way_through_a_call_s_return_names_the_callee_s_prints_holding_the_value_it_gives(
    tmp_path: Path,
) -> None:
    """``setScoutJobData_JEDI`` reads ``scoutSucceeded`` and ``extraInfo`` from ``getScoutJobData_JEDI``, which
    prints both just before returning them: each way through the call names the print's holes holding its value,
    ``str`` and ``len`` of it too, as the reader reads them off the run's record.  A print on one side of an ``if``
    only, or one after which the value is changed in place before the ``return``, holds no value it gives; nor is a
    print of a container the way's end sits in (``{"a": 1}``), whose part the caller takes: the way's steps say
    nothing of that part."""
    fragment = _build(
        tmp_path,
        PRINTED,
        (("extractCommon", "R1"), ("extractCommon", "R2"), ("extractCommon", "R3"), ("extractCommon", "R4")),
    )

    def printed(marker: str, name: str) -> list[tuple]:
        """Each way of the guard's *name*: its end, the kinds of its changes, and its prints, sorted."""
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, PRINTED) and one.name == name
        ]
        return sorted(
            (
                one.name,
                tuple(one.at),
                tuple(change.kind for change in one.changes),
                tuple(
                    (
                        held.at,
                        held.statement,
                        held.hole,
                        held.expression,
                        tuple(held.steps),
                        tuple((call.call, call.gives) for call in held.through),
                        held.after_steps,
                    )
                    for held in one.printed
                ),
            )
            for one in guard.sources
        )

    def at(rel: str, marker: str) -> str:
        return f"{rel}:{_line(rel, marker, PRINTED)}"

    call, statement = at(BASE, "C1"), at(MERGE, "P1")
    assert printed("T1", "scoutSucceeded") == [
        ("False", (at(MERGE, "V2"),), (), ((call, statement, 0, "scoutSucceeded", (), (), 0),)),
        ("True", (at(MERGE, "V1"),), (), ((call, statement, 0, "scoutSucceeded", (), (), 0),)),
    ]
    assert printed("T1", "extraInfo") == [
        (
            "{}",
            (at(MERGE, "V0"),),
            ("store",),
            (
                (call, statement, 1, "str(extraInfo)", (), (("str", "converted"),), 0),
                (call, statement, 2, "len(extraInfo)", (), (("len", "computed"),), 0),
            ),
        ),
    ]
    # Two ways from the one binding: through the return under ``if flag:``, after its print, and through the last
    # return, past the ``append`` that follows the print before it.
    assert printed("T2", "ids") == [
        ("[]", (at(MERGE, "V3"),), (), ((at(BASE, "C2"), at(MERGE, "P2"), 0, "len(ids)", (), (("len", "computed"),), 0),)),
        ("[]", (at(MERGE, "V3"),), ("method",), ()),
    ]
    assert printed("T3", "value") == [("None", (at(MERGE, "V4"),), (), ())]
    assert [held for *_way, held in printed("T4", "part")] == [()]


WRAPPED = {
    BASE: """\
        from pandaserver.taskbuffer.db_proxy_mods.job_module import JobModule


        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, pandaID):
                isValid, tmpMsg = JobModule().isValidMergeJob(pandaID)  # C1
                if isValid is False:  # T1
                    self.a = 1  # R1
        """,
    MERGE: """\
        import logging

        _logger = logging.getLogger("x")


        class JobModule:
            def isValidMergeJob(self, pandaID):
                ret = self.checkMergeJob(pandaID)  # W1
                return ret

            def checkMergeJob(self, pandaID):
                retVal = True  # V1
                retMsg = ""
                if not pandaID:
                    retVal = False  # V2
                    retMsg = "gone"
                _logger.debug(f"ret={retVal}")  # P1
                return retVal, retMsg
        """,
}


def test_a_way_through_a_wrapper_returning_a_call_s_value_keeps_the_callee_s_prints_of_its_element(
    tmp_path: Path,
) -> None:
    """``copyArchive``'s ``isValid, tmpMsg = taskBuffer.isValidMergeJob(...)``: TaskBuffer binds ``ret =
    proxy.isValidMergeJob(...)`` and returns it, and the proxy prints ``ret={retVal}`` before ``return retVal,
    retMsg``.  The element the caller takes is the inner call's element, so each way of ``isValid`` names the print
    holding it -- not the tuple read whole and stepped, whose element ways sit at parts and name none."""
    fragment = _build(tmp_path, WRAPPED, (("extractCommon", "R1"),))
    (guard,) = [one for one in fragment.guard_froms if one.test_line == _line(BASE, "T1", WRAPPED) and one.name == "isValid"]
    said = sorted(
        (one.name, tuple(one.at), tuple((held.statement, held.hole, held.expression) for held in one.printed))
        for one in guard.sources
    )
    statement = f"{MERGE}:{_line(MERGE, 'P1', WRAPPED)}"
    assert said == [
        ("False", (f"{MERGE}:{_line(MERGE, 'V2', WRAPPED)}",), ((statement, 0, "retVal"),)),
        ("True", (f"{MERGE}:{_line(MERGE, 'V1', WRAPPED)}",), ((statement, 0, "retVal"),)),
    ]


def test_a_print_of_a_call_s_value_is_a_hole_every_row_of_the_print_has(tmp_path: Path) -> None:
    """``printed-holes-are-rows``: the holes the ways name are where the map's rows of the print put them -- a row a
    binding wrote spells ``scoutSucceeded`` as ``True`` there --, and a hole no row has fails."""
    fragment = _build(tmp_path, PRINTED, (("extractCommon", "R1"), ("extractCommon", "R2")))
    fragment.function_prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
        )
        for found in trace.function_prints({"pandaserver": tmp_path / "pandaserver"}, [MERGE])
    ]
    passed = printed_holes_are_rows(fragment)
    assert passed.passed, passed.failures
    # ``scoutSucceeded``'s two ways, one hole each; ``extraInfo``'s ``str`` and ``len``; ``ids``' ``len``.
    assert passed.checked == 5
    (source,) = [
        one for guard in fragment.guard_froms if guard.name == "extraInfo" for one in guard.sources
    ]
    source.printed[0].hole = 5
    failed = printed_holes_are_rows(fragment)
    assert not failed.passed
    assert "hole 5: a row has 3 hole(s)" in failed.failures[0]


UNBOUND = {
    BASE: """\
        SETTING = None


        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, rows, flag):
                global SETTING
                try:
                    retVal: list | None = None  # B1
                    retVal = rows.fetch()
                except Exception:
                    if retVal:  # T1
                        self.a = 1  # R1
                if flag:
                    mode = "x"  # B3
                if mode == "x":  # T2
                    self.a = 2  # R2
                if SETTING:  # T3
                    self.a = 3  # R3
                SETTING = 1  # B5
                if SETTING:  # T5
                    self.a = 5  # R5
                if flag:
                    import json as codec
                else:
                    codec = None  # B4
                if codec:  # T4
                    self.a = 4  # R4
                from os import sep as separator
                if separator:  # T6
                    self.a = 6  # R6
        """,
}


def test_the_entry_reaching_a_local_gives_no_way_but_a_binding_not_read_is_a_stop(
    tmp_path: Path,
) -> None:
    """A local read where no binding of it may have run -- ``return retVal`` in the handler of a ``try`` whose first
    statement binds it (``listJobOutputReport``), ``mode`` bound under one test and read under another -- gets no
    value by that way: the read raises, or the way is not taken.  A name declared ``global`` is the module's by
    that way, and its binding's where the binding reaches the read.  A name an import may bind is the function's
    own, an import its only binding too; it is read as far as the bindings read, and a stop says the import."""
    fragment = _build(
        tmp_path, UNBOUND, tuple(("extractCommon", f"R{n}") for n in range(1, 7))
    )

    def guard(marker: str) -> GuardFrom:
        (found,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, UNBOUND) and one.name != "flag"
        ]
        return found

    def at(marker: str) -> tuple[str]:
        return (f"{BASE}:{_line(BASE, marker, UNBOUND)}",)

    def ways(marker: str) -> set[tuple]:
        return {(one.kind, one.name, tuple(one.at)) for one in guard(marker).sources}

    assert ways("T1") == {("constant", "None", at("B1"))}
    assert ways("T2") == {("constant", "'x'", at("B3"))}
    assert ways("T3") == {("global", "SETTING", at("T3"))}
    assert ways("T4") == {("constant", "None", at("B4"))}
    assert ways("T5") == {("constant", "1", at("B5"))}
    assert ways("T6") == set()
    for marker in ("T1", "T2", "T3", "T5"):
        assert guard(marker).stops == []
    assert [(one.kind, one.name, one.what, one.at) for one in guard("T4").stops] == [
        ("unread_binding", "codec", "an import", list(at("T4")))
    ]
    assert [(one.kind, one.name, one.what, one.at) for one in guard("T6").stops] == [
        ("unread_binding", "separator", "an import", list(at("T6")))
    ]


def test_a_local_is_one_way_per_binding_that_reaches_the_read(
    built: MapFragment,
) -> None:
    """``status`` is ``"fresh"`` or, where the flag held, the object's ``oldStatus``."""
    guard = _guard(built, "extractCommon", "T2", "status")
    assert _ways(guard.sources) == {
        ("constant", "'fresh'", "", (), (), ()),
        ("self_field", "self.oldStatus", "", (), (), ()),
    }


def test_the_cursor_a_statement_runs_on_is_no_source_of_what_a_loop_over_it_gives(
    built: MapFragment,
) -> None:
    sources = [one for guard in built.guard_froms for one in guard.sources]
    sources += [one for parameter in built.parameter_froms for one in parameter.sources]
    assert not [
        one for one in sources if one.kind == "self_field" and one.name == "self.cur"
    ]


def test_the_ways_name_read_sites_and_recorded_parameters(built: MapFragment) -> None:
    assert guard_rows_are_read_sites(built).passed
    assert guard_parameters_are_read(built).passed
    assert not guard_rows_are_read_sites(
        built.model_copy(update={"read_sites": []})
    ).passed
    kept = [
        one for one in built.parameter_froms if one.owner != f"{BASE}::extractCommon"
    ]
    assert not guard_parameters_are_read(
        built.model_copy(update={"parameter_froms": kept})
    ).passed


CHANGING = "pandajedi/jedirefine/BaseRefiner.py"
SUBCLASS = "pandajedi/jedirefine/AnalRefiner.py"
DRIVER = "pandajedi/jediorder/Refiner.py"

CHANGED = {
    CHANGING: """\
        class BaseRefiner:
            def extractCommon(self, jediTaskID, taskParamMap):
                self.fill(taskParamMap)  # P1
                if "transPath" in taskParamMap:  # T1
                    self.transPath = taskParamMap["transPath"]  # R1
                    taskParamMap["late"] = 2  # L1
                self.queue.append(taskParamMap)  # Q1
                if "filled" in taskParamMap:  # T2
                    self.filled = True  # R2

            def fill(self, params):
                params["filled"] = True  # F1

            def touch(self):
                self.saved["touched"] = 3  # H1

            def count(self, jediTaskID: int, varMap):
                varMap[":id"] = jediTaskID
                varMap[":map"] = varMap.copy()
                if jediTaskID > 0 and ":map" in varMap:  # T3
                    self.counted = True  # R3
        """,
    SUBCLASS: """\
        from pandajedi.jedirefine.BaseRefiner import BaseRefiner

        class AnalRefiner(BaseRefiner):
            def extractCommon(self, jediTaskID, taskParamMap):
                if "transPath" not in taskParamMap:
                    taskParamMap["transPath"] = "runGen"  # A1
                self.saved = taskParamMap  # A2
                BaseRefiner.extractCommon(self, jediTaskID, taskParamMap)  # A3
        """,
    DRIVER: """\
        import json

        from pandajedi.jedirefine.AnalRefiner import AnalRefiner

        class Refiner:
            def runImpl(self, impl: AnalRefiner, text):
                taskParamMap = json.loads(text)  # C1
                impl.extractCommon(1, taskParamMap)  # C2
        """,
}


@pytest.fixture(scope="module")
def changed(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(
        tmp_path_factory.mktemp("heldchanges"),
        CHANGED,
        (("extractCommon", "R1"), ("extractCommon", "R2"), ("count", "R3")),
        CHANGING,
    )


def _changes(source: HeldSource) -> list[tuple]:
    return [
        (
            one.kind,
            one.key,
            one.at,
            one.via,
            [(way.kind, way.name) for way in one.value],
        )
        for one in source.changes
    ]


def test_a_way_names_each_change_of_the_object_in_the_functions_it_passes(
    changed: MapFragment,
) -> None:
    """``'transPath' in taskParamMap`` in the base reads the map ``AnalRefiner.extractCommon`` hands it, after storing
    ``transPath`` there -- and after putting it in ``self.saved``, through which ``touch`` stores ``touched`` -- and
    what ``fill`` stored in the base before the test.  The base's own store under the test, and what follows, come
    after it; before the second test, they are on the way: ``self.queue.append`` keeps the map where it is not
    followed."""

    def at(rel: str, marker: str) -> str:
        return f"{rel}:{_line(rel, marker, CHANGED)}"

    (guard,) = [
        one
        for one in changed.guard_froms
        if one.test_line == _line(CHANGING, "T1", CHANGED)
    ]
    ((source,),) = [guard.sources]
    filled = (
        "store",
        "'filled'",
        at(CHANGING, "F1"),
        [at(CHANGING, "P1")],
        [("constant", "True")],
    )
    assert _changes(source) == [filled]
    parameter = next(
        one
        for one in changed.parameter_froms
        if one.owner == f"{CHANGING}::extractCommon"
    )
    ((handed,),) = [parameter.sources]
    assert (handed.kind, handed.name, handed.route) == (
        "parameter",
        "taskParamMap",
        [at(SUBCLASS, "A3")],
    )
    assert _changes(handed) == [
        ("store", "'transPath'", at(SUBCLASS, "A1"), [], [("constant", "'runGen'")]),
        (
            "store",
            "'touched'",
            at(CHANGING, "H1"),
            [at(SUBCLASS, "A2")],
            [("constant", "3")],
        ),
    ]
    (second,) = [
        one
        for one in changed.guard_froms
        if one.test_line == _line(CHANGING, "T2", CHANGED)
    ]
    assert [(kind, key) for kind, key, *_rest in _changes(second.sources[0])] == [
        ("store", "'filled'"),
        ("store", "'late'"),
        ("escaped", "*"),
    ]
    driven = next(
        one
        for one in changed.parameter_froms
        if one.owner == f"{SUBCLASS}::extractCommon"
    )
    assert [_changes(one) for one in driven.sources] == [[]]


def test_a_value_no_change_in_place_can_touch_is_asked_of_none(
    changed: MapFragment,
) -> None:
    """``jediTaskID: int`` put in ``varMap`` is not changed through it; ``varMap`` itself is, before the test."""
    by_name = {
        one.name: one
        for one in changed.guard_froms
        if one.test_line == _line(CHANGING, "T3", CHANGED)
    }
    assert [source.changes for source in by_name["jediTaskID"].sources] == [[]]
    ((source,),) = [by_name["varMap"].sources]
    assert [(one.kind, one.key) for one in source.changes] == [
        ("store", "':id'"),
        ("store", "':map'"),
    ]


LITERALS = "pandajedi/jedirefine/LiteralRefiner.py"

THROUGH = {
    LITERALS: """\
        import copy
        import json
        import math as m

        def hook(pairs):
            return pairs

        class LiteralRefiner:
            def refine(self, flag):
                text = ""
                count = None
                if flag:
                    text = '{"a": 1}'
                    count = "3"
                params = json.loads(text, object_hook=hook)  # L1
                limit = int(count)  # I1
                nested = int(json.loads("null"))  # N1
                kept = copy.copy(params)  # K1
                cores = m.ceil(None)  # M1
                size = len(params)  # S1
                custom = json.loads("", cls=hook)  # J1
                item = json.loads(text)["a"]  # A1
                pair = None
                first = int(pair[0])  # P1
                if limit and "a" in kept and nested and cores and size and custom and item and first:  # T1
                    self.ok = True  # R1
        """,
}


@pytest.fixture(scope="module")
def through(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(
        tmp_path_factory.mktemp("heldthrough"), THROUGH, (("refine", "R1"),), LITERALS
    )


def test_a_call_gone_through_says_what_its_value_is_and_a_literal_it_raises_on_stops(
    through: MapFragment,
) -> None:
    """Each call outside the corpus a way goes through says what its value is of what it is handed, as callfacts
    says it, ``math.ceil`` by its module's name under ``import math as m``.  A literal goes no further than the call
    that raises on it, run in turn on what the one before made -- ``int(json.loads("null"))`` raises at ``int`` --
    while each is one evaluate runs and is handed the literal itself: ``json.loads`` handed a hook makes what the
    hook makes, one handed ``cls`` parses its own way, and ``int(pair[0])`` is handed an item, not the literal; an
    item taken after the call (``json.loads(text)["a"]``) does not save a literal the call raises on."""

    def at(marker: str) -> str:
        return f"{LITERALS}:{_line(LITERALS, marker, THROUGH)}"

    guards = {
        one.name: one
        for one in through.guard_froms
        if one.test_line == _line(LITERALS, "T1", THROUGH)
    }
    loads = ("json.loads", at("L1"), "decoded", (f"{LITERALS}::hook",))

    def said(name: str) -> tuple[set[tuple], list[tuple]]:
        guard = guards[name]
        return _ways(guard.sources), [
            (one.kind, one.name, one.what, one.at) for one in guard.stops
        ]

    assert said("limit") == (
        {("constant", "'3'", "", (), (("int", at("I1"), "converted", ()),), ())},
        [("raises", "None", "int raises TypeError", [at("I1")])],
    )
    assert said("nested") == (
        set(),
        [("raises", "'null'", "int raises TypeError", [at("N1")])],
    )
    assert said("kept") == (
        {
            (
                "constant",
                """'{"a": 1}'""",
                "",
                (),
                (loads, ("copy.copy", at("K1"), "copy", ())),
                (),
            )
        },
        [("raises", "''", "json.loads raises JSONDecodeError", [at("L1")])],
    )
    assert said("cores") == (
        set(),
        [("raises", "None", "math.ceil raises TypeError", [at("M1")])],
    )
    assert said("size")[0] == {
        (
            "constant",
            """'{"a": 1}'""",
            "",
            (),
            (loads, ("len", at("S1"), "computed", ())),
            (),
        )
    }
    assert said("custom") == (
        {
            (
                "constant",
                "''",
                "",
                (),
                (("json.loads", at("J1"), "decoded", (f"{LITERALS}::hook",)),),
                (),
            )
        },
        [],
    )
    assert said("item") == (
        {
            (
                "constant",
                """'{"a": 1}'""",
                "",
                ("['a']",),
                (("json.loads", at("A1"), "decoded", ()),),
                (),
            )
        },
        [("raises", "''", "json.loads raises JSONDecodeError", [at("A1")])],
    )
    assert said("first") == (
        {("constant", "None", "", ("[0]",), (("int", at("P1"), "converted", ()),), ())},
        [],
    )
    # Where each call comes among the steps: ``int`` is handed ``pair[0]``, ``json.loads`` the text itself.
    assert [
        [call.after_steps for call in source.through]
        for name in ("first", "item")
        for source in guards[name].sources
    ] == [[1], [0]]


RETURNS_SPEC = "pandaserver/taskbuffer/JediTaskSpec.py"
RETURNS_PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_utils_module.py"

RETURNS = {
    RETURNS_SPEC: """\
        class JediTaskSpec(object):
            _attributes = ("jediTaskID", "status", "splitRule")

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    attr = self._attributes[i]
                    val = values[i]
                    object.__setattr__(self, attr, val)
        """,
    RETURNS_PROXY: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec

        comment = " /* x */"


        class TaskUtilsModule:
            def getTaskWithID_JEDI(self, jediTaskID):
                sql = "SELECT jediTaskID,status,splitRule FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                self.cur.execute(sql + comment, varMap)  # SELECT
                res = self.cur.fetchone()
                if res is None:
                    return False, None
                taskSpec = JediTaskSpec()
                taskSpec.pack(res)
                return True, taskSpec

            def fresh(self, jediTaskID):
                taskSpec = JediTaskSpec()
                taskSpec.jediTaskID = jediTaskID
                return True, taskSpec

            def facade(self, jediTaskID):
                return self.getTaskWithID_JEDI(jediTaskID)  # FACADE

            def caller(self, jediTaskID):
                tmpStat, taskSpec = self.getTaskWithID_JEDI(jediTaskID)
                unpacked = taskSpec.splitRule  # UNPACKED
                tmpStat, other = self.fresh(jediTaskID)
                built = other.splitRule  # BUILT
                indexed = self.getTaskWithID_JEDI(jediTaskID)[1].splitRule  # INDEXED
                tmpStat, viaFacade = self.facade(jediTaskID)
                faced = viaFacade.splitRule  # FACED
                status = taskSpec.status  # STATUS
        """,
}


@pytest.fixture(scope="module")
def returned(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[tuple]]:
    """What each local of ``caller`` holds, read as the build reads it: by the reader over the read sites, the corpus's
    calls and the reach record, under the schema."""
    tmp_path: Path = tmp_path_factory.mktemp("returned")
    modules = []
    for rel, text in RETURNS.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        _source, tree = parsed
        modules.append(
            SourceModule(
                package="pandaserver",
                rel_path=rel,
                tree=tree,
                source=textwrap.dedent(text),
                blob_sha=blob_sha(text),
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    caller = next(
        node
        for node in ast.walk(trees[RETURNS_PROXY])
        if isinstance(node, ast.FunctionDef) and node.name == "caller"
    )
    schema = {"jedi_tasks": frozenset({"jeditaskid", "status", "splitrule"})}
    with (
        sql.across_calls(calls),
        sqltext.with_schema(schema, {"jedi_tasks": frozenset({"jeditaskid"})}, {}),
    ):
        attributor = attribution.SpecAttributor(
            progress.spec_attributes(modules), attribution.class_bases(modules)
        )
        attributor.learn_table_classes(modules)
        sites = sqlwrite.read_site_nodes(
            sqlwrite.read_side(modules, attributor, calls).statements, "m", "v"
        )
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        reader = heldfrom._Reader(calls, record, sites, set(), trees)
        found: dict[str, set[tuple]] = {}
        for stmt in caller.body:
            if not isinstance(stmt, ast.Assign):
                continue
            target = stmt.targets[0]
            if isinstance(target, ast.Name) and target.id != "tmpStat":
                found[target.id] = {
                    (
                        one.kind,
                        one.name.rpartition("::")[2],
                        one.steps,
                        one.column,
                        tuple(int(where.rpartition(":")[2]) for where in one.route),
                    )
                    for one in reader.read(stmt.value, stmt, RETURNS_PROXY, caller)
                }
    return found


def test_a_field_of_what_a_call_returns_is_read_in_the_callee_at_its_returns(
    returned: dict[str, set[tuple]],
) -> None:
    """``taskSpec.splitRule`` of ``tmpStat, taskSpec = self.getTaskWithID_JEDI(jediTaskID)``: the callee packs the
    row it selects into the object it returns, so the field is the row's column -- read there, at the return, not
    as the object the caller would see built (``JediTaskSpec()``).  So too a call's element read directly and through
    a facade; the failed ``return False, None`` gives a field of ``None``.  An object the callee builds itself stays
    an object with the field's step."""

    def at(marker: str) -> int:
        return _line(RETURNS_PROXY, marker, RETURNS)

    select = f"getTaskWithID_JEDI@{at('SELECT')}"

    def row(column: str, *route: int) -> set[tuple]:
        return {
            ("rows", select, (), f"jedi_tasks.{column}", route),
            (
                "constant",
                "None",
                (f".{'splitRule' if column == 'splitrule' else column}",),
                "",
                route,
            ),
        }

    assert returned["unpacked"] == row("splitrule", at("UNPACKED") - 1)
    assert returned["indexed"] == row("splitrule", at("INDEXED"))
    assert returned["faced"] == row("splitrule", at("FACED") - 1, at("FACADE"))
    assert returned["status"] == row("status", at("UNPACKED") - 1)
    assert returned["built"] == {
        ("object", "JediTaskSpec", (".splitRule",), "", (at("BUILT") - 1,))
    }


_FACTORY = """\
    from typing import Generic, TypeVar

    T = TypeVar("T")


    class FactoryBase(Generic[T]):
        def __init__(self) -> None:
            self.implMap: dict[str, T] = {}

        def getImpl(self, vo: str) -> T:
            tmpImpl = self.implMap[vo]
            tmpImpl.refresh()
            return tmpImpl

        def requireImpl(self, vo: str) -> T:
            impl = self.getImpl(vo)
            return impl
"""

_PLUGINS = """\
    class BrokerBase:
        def refresh(self) -> None:
            self.siteMapper = 1  # B


    class DogBase:
        def refresh(self) -> None:
            self.lastRun = 2  # D
"""

_KNIGHTS = """\
    from pkg.factory import FactoryBase
    from pkg.plugins import BrokerBase, DogBase


    class Broker(FactoryBase[BrokerBase]):
        pass


    class WatchDog(FactoryBase[DogBase]):
        pass


    def run(broker: Broker, dog: WatchDog) -> None:
        brokered = broker.requireImpl("atlas")
        watched = dog.requireImpl("atlas")
        if brokered and watched:
            pass
"""


def test_a_way_through_a_factory_reads_the_changes_of_the_family_the_factory_hands(
    tmp_path: Path,
) -> None:
    """``jobBroker.requireImpl(...)`` on a ``JobBroker(FactoryBase[JobBrokerBase])``: ``FactoryBase.getImpl`` runs
    ``tmpImpl.refresh()`` before it returns the plugin, and that is ``JobBrokerBase.refresh`` -- read with ``self`` a
    ``JobBroker`` there, the way's changes are that family's stores, not every family's (FGT)."""
    root = tmp_path / "pkg"
    root.mkdir()
    (root / "__init__.py").write_text("")
    for name, text in (("factory", _FACTORY), ("plugins", _PLUGINS), ("m", _KNIGHTS)):
        (root / f"{name}.py").write_text(textwrap.dedent(text))
    calls = calls_mod.Calls(calls_mod.Types({"pkg": root}, {}))
    trees = {
        f"pkg/{name}.py": calls.types.tree(f"pkg/{name}.py")
        for name in ("factory", "plugins", "m")
    }
    run = next(
        n
        for n in ast.walk(trees["pkg/m.py"])
        if isinstance(n, ast.FunctionDef) and n.name == "run"
    )
    test = next(n for n in ast.walk(run) if isinstance(n, ast.If))

    class _Record:
        def is_database(self, file: str, node: ast.AST) -> bool:
            return False

    def changed(name: str) -> set[str]:
        node = next(
            n for n in ast.walk(test.test) if isinstance(n, ast.Name) and n.id == name
        )
        with sql.across_calls(calls):
            reader = heldfrom._Reader(calls, _Record(), [], set(), trees)
            ways = reader.read(node, test, "pkg/m.py", run)
        return {change.at for way in ways for change in way.changes}

    plugins = textwrap.dedent(_PLUGINS).splitlines()
    store = {
        mark: f"pkg/plugins.py:{plugins.index(next(t for t in plugins if t.endswith(mark))) + 1}"
        for mark in ("# B", "# D")
    }
    assert changed("brokered") == {store["# B"]}
    assert changed("watched") == {store["# D"]}


FIELDS_SPEC = "pandaserver/taskbuffer/JediTaskSpec.py"
FIELDS_PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"

FIELDS = {
    FIELDS_SPEC: """\
        class JediTaskSpec(object):
            _attributes = ("jediTaskID", "status")
            _renames = {"jediTaskID": "status", "status": "jediTaskID"}

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)  # INIT
                object.__setattr__(self, "datasetSpecList", [])  # LIST

            def __setattr__(self, name, value):
                object.__setattr__(self, name, value)  # MECHANISM

            def pack(self, values):
                for i in range(len(self._attributes)):
                    attr = self._attributes[i]
                    val = values[i]
                    object.__setattr__(self, attr, val)  # PACK

            def copyAttributes(self, oldTaskSpec: "JediTaskSpec"):
                for attr in self._attributes:
                    self.__setattr__(attr, getattr(oldTaskSpec, attr))  # COPY

            def copyRenamed(self, other):
                for attr in self._attributes:
                    renamed = self._renames[attr]
                    val = getattr(other, attr)
                    setattr(self, renamed, val)  # RENAMED
        """,
    FIELDS_PROXY: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


        class JediDatasetSpec(object):
            _attributes = ("datasetID", "nFiles")

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    object.__setattr__(self, self._attributes[i], values[i])

            def __setstate__(self, state):
                for i in range(len(self._attributes)):
                    object.__setattr__(self, self._attributes[i], state[i])  # RESTORE

            def copyFrom(self, other: "JediDatasetSpec"):
                for attr in self._attributes:
                    setattr(self, attr, getattr(other, attr))  # COPIED


        class LooseSpec(object):
            _attributes = ("nFiles",)

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    object.__setattr__(self, self._attributes[i], values[i])

            def copyLoose(self, other):
                for attr in self._attributes:
                    setattr(self, attr, getattr(other, attr))  # LOOSE


        class TaskModule:
            def getTasks(self, rows):
                retTasks = []
                for res in rows:
                    taskSpec = JediTaskSpec()
                    taskSpec.pack(res)
                    retTasks.append(taskSpec)
                    datasetSpec = JediDatasetSpec()
                    row = list(res)
                    row.append(0)  # PAD
                    datasetSpec.pack(row)  # FILL
                    taskSpec.datasetSpecList.append(datasetSpec)  # APPEND
                return retTasks

            def unsaid(self, thing, datasetSpec):
                thing.datasetSpecList.append(datasetSpec)  # UNSAID

            def leak(self, datasetSpec: JediDatasetSpec, loose: LooseSpec):
                unknown_function(datasetSpec.nFiles)  # LEAK
                unknown_function(loose.nFiles)  # LEAK_LOOSE

            def hold(self, holder: Holder, values):
                names = list(values)
                names.append(1)  # NAMES
                holder.items.append(names)  # PUT_NAMES
                spec = JediDatasetSpec()
                spec.pack(values)  # SPEC_FILL
                holder.items.append(spec)  # PUT_SPEC

            def names_of(self, values):
                names = list(values)
                names.append(2)  # CALLED_NAMES
                return names

            def hold_called(self, holder: Holder, values):
                holder.items.append(self.names_of(values))  # PUT_CALLED

            def found(self, key):
                if key is None:
                    return None
                return JediDatasetSpec()

            def hold_found(self, holder: Holder, key, values):
                spec = self.found(key)
                spec.pack(values)  # FOUND_FILL
                holder.items.append(spec)  # PUT_FOUND


        class Holder(object):
            def __init__(self):
                self.items = []
        """,
}


@pytest.fixture(scope="module")
def spec_fields(tmp_path_factory: pytest.TempPathFactory) -> dict[str, FieldFrom]:
    """The FieldFroms of the spec's fields, read as the build reads them."""
    tmp_path: Path = tmp_path_factory.mktemp("fields")
    modules = []
    for rel, text in FIELDS.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        _source, tree = parsed
        modules.append(
            SourceModule(
                package="pandaserver",
                rel_path=rel,
                tree=tree,
                source=textwrap.dedent(text),
                blob_sha=blob_sha(text),
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(
            progress.spec_attributes(modules), attribution.class_bases(modules)
        )
        sites = sqlwrite.read_site_nodes(
            sqlwrite.read_side(modules, attributor, calls).statements, "m", "v"
        )
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        reader = heldfrom._Reader(calls, record, sites, set(), trees)
        made = {
            field: reader._field_from(f"{FIELDS_SPEC}::JediTaskSpec", field)
            for field in ("status", "datasetSpecList")
        }
        made["nFiles"] = reader._field_from(
            f"{FIELDS_PROXY}::JediDatasetSpec", "nFiles"
        )
        made["loose"] = reader._field_from(f"{FIELDS_PROXY}::LooseSpec", "nFiles")
        made["items"] = reader._field_from(f"{FIELDS_PROXY}::Holder", "items")
        return made


def test_a_field_a_spec_sets_around_its_own_setattr_is_bound(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """``object.__setattr__(self, "datasetSpecList", [])`` binds the field as ``setattr`` does
    (:func:`callfacts.named_write`); a computed name binds as the spec's write of it says (:mod:`specwrites`):
    ``__init__``'s first value, a copy's other object's field of the name, nothing for ``__setattr__``'s own write
    -- its caller's assignment -- and a field the names leave out is not bound by them.  ``pack``, the spec's row
    read (callfacts.ROW_READ), binds each column to the row it is handed, stepped by the field's name."""

    def at(marker: str) -> str:
        return f"{FIELDS_SPEC}:{_line(FIELDS_SPEC, marker, FIELDS)}"

    listed = spec_fields["datasetSpecList"]
    assert [(one.at, one.how) for one in listed.bindings] == [(at("LIST"), "setattr")]
    assert [one for one in listed.stops if one.kind == "computed"] == []
    status = spec_fields["status"]
    assert [(one.at, one.how) for one in status.bindings] == [
        (at("INIT"), "setattr"),
        (at("PACK"), "row"),
        (at("COPY"), "setattr"),
    ]
    (first,), (row,), (copied,) = (one.sources for one in status.bindings)
    assert (first.kind, first.name) == ("constant", "None")
    assert (row.kind, row.name, row.steps) == ("parameter", "values", [".status"])
    assert (copied.kind, copied.name, copied.steps) == (
        "parameter",
        "oldTaskSpec",
        [".status"],
    )
    # A copy read off the other object by another name than it sets (``WorkQueue``'s ``attr_wq``): the name may be
    # any of the other object's.
    assert [(stop.kind, stop.at) for stop in status.stops] == [
        ("computed", [at("RENAMED")])
    ]


def test_what_a_field_holds_changed_on_an_object_of_its_class_outside_its_methods_is_a_change(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """``taskSpec.datasetSpecList.append(datasetSpec)``, ``taskSpec`` made a ``JediTaskSpec`` in another class's
    method, changes what the field holds (:func:`changes.class_field_changes`): a change of the record, its value
    the object put.  Where the object's class is not said, the change is named by the attribute's name: a stop."""
    listed = spec_fields["datasetSpecList"]
    proxy = f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, 'APPEND', FIELDS)}"
    assert [(one.at, one.kind, one.what) for one in listed.changes] == [
        (proxy, "method", "append")
    ]
    # The value put, as the source spells it: what a reader ties to the name bound where it was made.
    assert [one.value_text for one in listed.changes] == ["datasetSpec"]
    ((put,),) = [one.value for one in listed.changes]
    assert (put.kind, put.name) == ("object", "JediDatasetSpec")
    assert [(one.kind, one.at) for one in listed.stops] == [
        ("outside", [f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, 'UNSAID', FIELDS)}"])
    ]


def test_a_value_put_by_a_change_keeps_what_changed_it_before(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """The object 1712 appends to ``taskSpec.datasetSpecList`` was filled at 1711 by ``datasetSpec.pack(res)``: the
    change's value keeps that row read, which names the rows that filled this object -- not every caller's of
    ``pack``.  One level: the row it was filled from carries its own change (PAD) by where and how only -- what it
    put not read, a stop ``uncarried`` on the change saying so --, and the fill no stop of its own."""
    ((put,),) = [one.value for one in spec_fields["datasetSpecList"].changes]
    fill = f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, 'FILL', FIELDS)}"
    assert [(one.at, one.kind, one.key, one.what) for one in put.changes] == [
        (fill, "row", "*", "datasetSpec.pack")
    ]
    assert [one.value_text for one in put.changes] == ["row"]
    ((row,),) = [one.value for one in put.changes]
    pad = f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, 'PAD', FIELDS)}"
    assert row.name == "rows"
    assert [(one.at, one.kind, one.key, one.what, one.via, one.value_text, one.value) for one in row.changes] == [
        (pad, "method", "*", "append", [], "0", [])
    ]
    assert [(one.kind, one.name, one.what) for one in row.changes[0].value_stops] == [("uncarried", "rows", pad)]
    assert put.changes[0].value_stops == []


def test_a_stored_object_carries_its_changes_another_value_theirs_by_identity_and_a_fixed_value_none(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """An object a corpus class builds (PUT_SPEC) carries its own changes with what they store (SPEC_FILL).  A list a
    change stores (PUT_NAMES) carries its own (NAMES) by where and how only, each with a stop ``uncarried`` and
    nothing read for its value; the put has no stop of its own.  A value nothing changes in place by itself -- the
    ``None`` ``found`` may give (PUT_FOUND), on the way the object it may give is changed through (FOUND_FILL) --
    carries none."""

    def at(marker: str) -> str:
        return f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, marker, FIELDS)}"

    stored = {one.at: one for one in spec_fields["items"].changes}
    names, spec, found = stored[at("PUT_NAMES")], stored[at("PUT_SPEC")], stored[at("PUT_FOUND")]
    assert [[(change.at, change.what, change.value) for change in one.changes] for one in names.value] == [
        [(at("NAMES"), "append", [])]
    ]
    assert [[stop.kind for stop in change.value_stops] for one in names.value for change in one.changes] == [
        ["uncarried"]
    ]
    assert names.value_stops == []
    assert [[change.at for change in one.changes] for one in spec.value] == [[at("SPEC_FILL")]]
    assert [bool(change.value) and change.value_stops == [] for one in spec.value for change in one.changes] == [True]
    assert spec.value_stops == []
    ways = {one.kind: one for one in found.value}
    assert sorted(ways) == ["constant", "object"]
    assert ways["constant"].changes == []
    assert {tuple(change.via) for change in ways["object"].changes} == {(at("FOUND_FILL"),)}
    assert all(change.value and not change.value_stops for change in ways["object"].changes)
    assert found.value_stops == []


def test_a_stored_value_s_changes_ride_on_its_way_with_the_calls_it_came_back_through(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """``names_of`` returns a list it changed (CALLED_NAMES), stored at PUT_CALLED: the value's way keeps the call it
    came back through (its route) and carries the change by where and how, so a reader that rules that call out rules
    the change out with the way; the put has no stop of its own.  The change's *via* counts from ``names_of``, where
    it was read: the call is the way's, not the change's."""

    def at(marker: str) -> str:
        return f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, marker, FIELDS)}"

    stored = {one.at: one for one in spec_fields["items"].changes}
    called = stored[at("PUT_CALLED")]
    assert [one.route for one in called.value] == [[at("PUT_CALLED")]]
    ((names,),) = [called.value]
    assert [
        (one.at, one.kind, one.what, one.via, one.value, [(stop.kind, stop.what) for stop in one.value_stops])
        for one in names.changes
    ] == [(at("CALLED_NAMES"), "method", "append", [], [], [("uncarried", at("CALLED_NAMES"))])]
    assert called.value_stops == []


def test_a_column_a_row_read_fills_holds_its_value_nothing_changes_in_place(
    spec_fields: dict[str, FieldFrom],
) -> None:
    """``nFiles`` is bound to ``None`` in ``__init__`` and to the row's item in ``pack``: a column's value, as a rows
    way's is, which nothing changes in place -- so ``datasetSpec.nFiles`` handed where it is not followed (LEAK)
    changes nothing it holds.  ``__setstate__`` (RESTORE) and a copy off another ``JediDatasetSpec`` (COPIED) put
    the field's own value back: the other bindings decide.  A copy off an object whose class is not said (LOOSE) may
    bring anything, so what ``loose.nFiles`` is handed to may change it."""
    files = spec_fields["nFiles"]
    assert [one.how for one in files.bindings] == [
        "setattr",
        "row",
        "setattr",
        "setattr",
    ]
    assert files.changes == []
    loose = spec_fields["loose"]
    assert [one.how for one in loose.bindings] == ["setattr", "row", "setattr"]
    leak = f"{FIELDS_PROXY}:{_line(FIELDS_PROXY, 'LEAK_LOOSE', FIELDS)}"
    assert [(one.at, one.kind) for one in loose.changes] == [(leak, "unread")]


def test_a_selection_by_a_computed_key_keeps_the_key_each_part_the_reader_placed_sat_under() -> (
    None
):
    """``d[k]`` with ``k`` computed: a source the reader placed under a key is taken with that key kept, a way per
    key (one source under two keys is two ways); a part under no key is cut as ``[*]`` cuts it, keyed with nothing;
    a part the path carry placed (``loose``) is not known to sit under the key, and is read as before."""
    select = ("p/m.py:7", "command")
    dummy = heldfrom._Way(
        "constant", "'dummy'", 3, paths=("['resume']['doing']", "['release']['doing']")
    )
    aborting = heldfrom._Way("constant", "'aborting'", 2, paths=("['kill']['doing']",))
    anywhere = heldfrom._Way("parameter", "extra", paths=("[*]",))
    assert heldfrom._taken([dummy, aborting, anywhere], "[*]", select=select) == [
        dummy._replace(
            paths=("['doing']",), keyed=(("p/m.py:7", "command", "'resume'"),)
        ),
        dummy._replace(
            paths=("['doing']",), keyed=(("p/m.py:7", "command", "'release'"),)
        ),
        aborting._replace(
            paths=("['doing']",), keyed=(("p/m.py:7", "command", "'kill'"),)
        ),
        anywhere._replace(paths=()),
    ]
    # Without the selection -- a loop's element, a key not computed -- nothing is keyed, as before.
    assert heldfrom._taken([dummy], "[*]") == [dummy._replace(paths=("['doing']",))]
    loose = dummy._replace(loose=True)
    assert heldfrom._taken([loose], "[*]", select=select) == heldfrom._taken(
        [loose], "[*]"
    )
    # A whole value -- a parameter's, a field's -- takes the step, read on past the end with no key known.
    whole = heldfrom._Way("parameter", "status_map")
    assert heldfrom._taken([whole], "[*]", select=select) == [
        whole._replace(steps=("[*]",))
    ]


KEYED = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def statusMap(self):
                return {
                    "kill": {"doing": "aborting"},
                    "resume": {"doing": "dummy"},
                    "release": {"doing": "dummy"},
                }

            def extractCommon(self, command, index, first, second, flag):
                status_map = self.statusMap()
                new = status_map[command]["doing"]  # S1
                if new == "dummy":  # T1
                    self.a = 1  # R1
                local_map = {"kill": "aborting", "pause": "paused"}
                got = local_map.get(command)  # S2
                if got:  # T2
                    self.a = 2  # R2
                for name, value in local_map.items():  # S3
                    if value == "paused":  # T3
                        self.a = name  # R3
                picked = [first, second][index]  # S4
                if picked:  # T4
                    self.a = 4  # R4
                data = {"job_ids": first}
                if flag:
                    data["code"] = second
                sent = data[command]  # S5
                if sent:  # T5
                    self.a = 5  # R5
                last = [first, second][-1]  # S6
                if last:  # T6
                    self.a = 6  # R6
        """,
}


def test_a_value_chosen_by_a_computed_key_keeps_the_key_it_sat_under_and_the_key_s_names_have_guards(
    tmp_path: Path,
) -> None:
    """getTasksToExecCommand_JEDI's ``commandStatusMap()[commandStr]["doing"]``: ``'dummy'`` under ``'resume'`` and
    ``'release'`` is two sources, each keyed with the selection and its key, and ``'aborting'`` one under ``'kill'``;
    so is a local dict's ``.get(k)`` (its ``None`` keyed with nothing), a pair of ``.items()`` with the name the loop
    binds the key to, a list literal by an index, and a value a put stored under a constant key.  The names a
    selection's key reads have a GuardFrom at the selection's line, the line among its *calls*; a pair's key, the
    pair's own, has none.  A constant's expression as the key (``[-1]``, which counts from the end) selects by no
    value: nothing is keyed and no GuardFrom is made."""
    fragment = _build(
        tmp_path, KEYED, tuple(("extractCommon", f"R{n}") for n in range(1, 7))
    )

    def at(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, KEYED)}"

    def keyed(marker: str, name: str) -> set[tuple]:
        (guard,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, KEYED) and one.name == name
        ]
        return {
            (one.name, tuple((k.at, k.by, k.key) for k in one.keyed))
            for one in guard.sources
        }

    assert keyed("T1", "new") == {
        ("'aborting'", ((at("S1"), "command", "'kill'"),)),
        ("'dummy'", ((at("S1"), "command", "'resume'"),)),
        ("'dummy'", ((at("S1"), "command", "'release'"),)),
    }
    assert keyed("T2", "got") == {
        ("'aborting'", ((at("S2"), "command", "'kill'"),)),
        ("'paused'", ((at("S2"), "command", "'pause'"),)),
        ("None", ()),
    }
    assert keyed("T3", "value") == {
        ("'aborting'", ((at("S3"), "name", "'kill'"),)),
        ("'paused'", ((at("S3"), "name", "'pause'"),)),
    }
    assert keyed("T4", "picked") == {
        ("first", ((at("S4"), "index", "0"),)),
        ("second", ((at("S4"), "index", "1"),)),
    }
    assert keyed("T5", "sent") == {
        ("first", ((at("S5"), "command", "'job_ids'"),)),
        ("second", ((at("S5"), "command", "'code'"),)),
    }
    assert keyed("T6", "last") == {("first", ()), ("second", ())}
    selections = {
        (
            one.test_line,
            one.test,
            one.name,
            tuple(one.calls),
            tuple(source.name for source in one.sources),
        )
        for one in fragment.guard_froms
        if one.test_line in {_line(BASE, f"S{n}", KEYED) for n in range(1, 7)}
    }
    assert selections == {
        (
            _line(BASE, "S1", KEYED),
            "status_map[command]",
            "command",
            (_line(BASE, "S1", KEYED),),
            ("command",),
        ),
        (
            _line(BASE, "S2", KEYED),
            "local_map.get(command)",
            "command",
            (_line(BASE, "S2", KEYED),),
            ("command",),
        ),
        (
            _line(BASE, "S4", KEYED),
            "[first, second][index]",
            "index",
            (_line(BASE, "S4", KEYED),),
            ("index",),
        ),
        (
            _line(BASE, "S5", KEYED),
            "data[command]",
            "command",
            (_line(BASE, "S5", KEYED),),
            ("command",),
        ),
    }


def test_a_change_s_value_text_is_cut_at_its_bound() -> None:
    """:attr:`HeldChange.value_text` keeps a short value whole and cuts a long one, ``...`` ending it."""
    assert heldfrom._value_text(ast.parse("tmpJob", mode="eval").body) == "tmpJob"
    assert heldfrom._value_text(None) == ""
    long = heldfrom._value_text(ast.parse("f(" + ", ".join(f"a{i}" for i in range(60)) + ")", mode="eval").body)
    assert len(long) == VALUE_TEXT_CUT and long.endswith("...")


_HANDING = """\
    class ListWithLock:
        def __init__(self, dataList):
            self.dataList = dataList
            self.dataIndex = 0

        def __iter__(self):
            return self

        def __next__(self):
            val = self.dataList[self.dataIndex]
            self.dataIndex += 1
            return val


    class MapWithLock:
        def __init__(self, dataMap=None):  # I
            if dataMap is None:
                dataMap = {}  # D
            self.dataMap = dataMap

        def get(self, item):
            if item not in self.dataMap:
                return 0
            return self.dataMap[item]


    class Pair:
        def __init__(self, first, second):
            self.first = first
            self.second = second

        def get(self, which):
            if which:
                return self.first
            return self.second


    class Wrapped:
        def __init__(self, items):
            self.items = items

        def __iter__(self):
            return iter(self.items)

        def __next__(self):
            return self.items[0]
"""

_HANDED = """\
    from pkg.handing import ListWithLock, MapWithLock, Pair, Wrapped

    def run(tasks, sites):
        queue = ListWithLock(tasks)  # Q
        counts = MapWithLock(sites)  # C
        bare = MapWithLock()  # B
        pair = Pair(tasks, sites)
        wrapped = Wrapped(tasks)
        field = ListWithLock(tasks).dataList
"""


def test_an_object_whose_class_hands_out_a_field_holds_as_elements_what_its_construction_binds_the_field_to(
    tmp_path: Path,
) -> None:
    """``ListWithLock(tasks)``: the class's ``__next__`` hands out ``self.dataList``'s items where its ``__iter__``
    returns the object, and ``__init__`` binds ``self.dataList`` to the parameter, so the object's elements are
    ``tasks``' -- read at the construction, the object staying an object.  A ``get`` handing out a part of the field
    does too (``MapWithLock``): ``__init__`` binds it to the parameter or the ``{}`` put in its stead, and to the
    default where the construction hands nothing.  No elements where the class hands out two fields (``Pair``),
    where ``__iter__`` does not return the object (``Wrapped``), or where the way takes a step of the object."""
    root = tmp_path / "pkg"
    root.mkdir()
    (root / "__init__.py").write_text("")
    for name, text in (("handing", _HANDING), ("m", _HANDED)):
        (root / f"{name}.py").write_text(textwrap.dedent(text))
    calls = calls_mod.Calls(calls_mod.Types({"pkg": root}, {}))
    trees = {f"pkg/{name}.py": calls.types.tree(f"pkg/{name}.py") for name in ("handing", "m")}
    run = next(n for n in ast.walk(trees["pkg/m.py"]) if isinstance(n, ast.FunctionDef) and n.name == "run")

    class _Record:
        def is_database(self, file: str, node: ast.AST) -> bool:
            return False

    def line(text: str, marker: str) -> int:
        return _line("x", marker, {"x": text})

    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, _Record(), [], set(), trees)
        held: dict[str, list[HeldSource]] = {}
        for statement in run.body:
            if isinstance(statement, ast.Assign) and isinstance(statement.targets[0], ast.Name):
                held[statement.targets[0].id] = heldfrom._said(
                    reader.read(statement.value, statement, "pkg/m.py", run)
                )[0]

    def elements(name: str) -> list[set[tuple]]:
        return [
            {(one.kind, one.name, one.made_empty, tuple(one.at), tuple(one.route)) for one in source.elements}
            for source in held[name]
        ]

    assert [(one.kind, one.name, one.steps) for one in held["queue"]] == [("object", "ListWithLock", [])]
    at_queue, at_counts, at_bare = (f"pkg/m.py:{line(_HANDED, marker)}" for marker in ("Q", "C", "B"))
    assert elements("queue") == [{("parameter", "tasks", "", (), (at_queue,))}]
    made = ("unknown", "{}", "mapping", (f"pkg/handing.py:{line(_HANDING, 'D')}",))
    assert elements("counts") == [{("parameter", "sites", "", (), (at_counts,)), made + ((at_counts,),)}]
    assert elements("bare") == [
        {("constant", "None", "", (f"pkg/handing.py:{line(_HANDING, 'I')}",), (at_bare,)), made + ((at_bare,),)}
    ]
    assert elements("pair") == [set()]
    assert elements("wrapped") == [set()]
    assert [(one.kind, one.steps, one.elements) for one in held["field"]] == [("object", [".dataList"], [])]


CLOSURE = {
    BASE: """\
        def main(argv, tbuf):
            lock_interval = 10  # L1
            retries = 1  # W1
            retries = 2  # W2

            class Worker:
                def run(self, flag):
                    if lock_interval > 5:  # T1
                        self.a = 1  # R1
                    if tbuf is None:  # T2
                        self.a = 2  # R2
                    if retries:  # T3
                        self.a = 3  # R3
                    if unknown_name:  # T4
                        self.a = 4  # R4
        """,
}


def test_a_name_a_nested_function_reads_from_its_enclosing_function_is_read_there(
    tmp_path: Path,
) -> None:
    """``add_main.main``'s ``AdderThread.run`` reads ``lock_interval``, which ``main`` binds to ``10``: by Python's
    rule a name the method neither binds nor declares is the nearest enclosing function's that holds it, the
    class's body passed over -- not the module's, where it was read before and gave no guard at all.  Each binding
    of the enclosing function is a way (the method may run after any of them), its parameter its ParameterFrom; a
    name no function holds is still the module's, with no guard."""
    fragment = _build(tmp_path, CLOSURE, (("run", "R1"), ("run", "R2"), ("run", "R3"), ("run", "R4")))

    def ways(marker: str) -> set[tuple]:
        (guard,) = [one for one in fragment.guard_froms if one.test_line == _line(BASE, marker, CLOSURE)]
        assert guard.stops == []
        return {(one.kind, one.name, tuple(one.at), one.site_owner, tuple(one.chosen)) for one in guard.sources}

    def at(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, CLOSURE)}"

    assert ways("T1") == {("constant", "10", (at("L1"),), "", ())}
    assert ways("T2") == {("parameter", "tbuf", (), f"{BASE}::main", ())}
    assert ways("T3") == {
        ("constant", "1", (at("W1"),), "", (at("W1"),)),
        ("constant", "2", (at("W2"),), "", (at("W2"),)),
    }
    assert not [one for one in fragment.guard_froms if one.test_line == _line(BASE, "T4", CLOSURE)]
    (parameter,) = [one for one in fragment.parameter_froms if one.owner == f"{BASE}::main"]
    assert parameter.parameter == "tbuf"


SEVERAL_RETURNS = {
    BASE: """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None
                self.SC_WAITING = 2
                self.SC_FAILED = 1

            def broker(self, load):
                waiting = self.SC_WAITING
                failed = self.SC_FAILED
                if load > 90:  # T1
                    return waiting  # E1
                if load < 0:  # T2
                    return failed  # E2
                return failed  # E3

            def single(self, load):
                return self.SC_FAILED

            def extractCommon(self, load):
                status = self.broker(load)
                if status != 0:  # T3
                    self.a = 1  # R1
                other = self.single(load)
                if other != 0:  # T4
                    self.a = 2  # R2
        """,
}


def test_a_way_out_of_one_of_several_returns_chose_it_and_the_tests_on_the_way_to_it_have_guard_froms(
    tmp_path: Path,
) -> None:
    """A call's value left its callee by one of the callee's returns: where the callee has several, the way keeps the
    return among its *chosen*, as it keeps one of several bindings, and the tests on the way to that return have
    GuardFroms holding its line (``load > 90`` above ``return waiting``).  Two returns giving the same way are one
    way choosing both.  A callee with one return chooses nothing."""
    fragment = _build(tmp_path, SEVERAL_RETURNS, (("extractCommon", "R1"), ("extractCommon", "R2")))

    def place(marker: str) -> str:
        return f"{BASE}:{_line(BASE, marker, SEVERAL_RETURNS)}"

    def guard(marker: str, name: str) -> GuardFrom:
        (found,) = [
            one
            for one in fragment.guard_froms
            if one.test_line == _line(BASE, marker, SEVERAL_RETURNS) and one.name == name
        ]
        return found

    returned = {place(marker) for marker in ("E1", "E2", "E3")}
    by_return = {
        (tuple(one.steps), tuple(sorted(set(one.chosen) & returned))) for one in guard("T3", "status").sources
    }
    assert by_return == {((".SC_WAITING",), (place("E1"),)), ((".SC_FAILED",), (place("E2"), place("E3")))}
    assert not any(set(one.chosen) & returned for one in guard("T4", "other").sources)
    assert _line(BASE, "E1", SEVERAL_RETURNS) in guard("T1", "load").calls
    assert _line(BASE, "E2", SEVERAL_RETURNS) in guard("T2", "load").calls


NEEDS_PROXY = "pandaserver/taskbuffer/db_proxy_mods/job_standalone_module.py"
NEEDS_BUFFER = "pandaserver/taskbuffer/TaskBuffer.py"
NEEDS_MAIN = "pandaserver/daemons/scripts/add_main.py"
NEEDS_SOURCES = {
    NEEDS_PROXY: """\
        import datetime
        from typing import Any


        class JobStandaloneModule:
            def lockJobOutputReport(self, panda_id: int, attempt_nr: int, pid: str, time_limit: int, take_over_from: str | None = None) -> list[Any] | bool:
                comment = " /* DBProxy.lockJobOutputReport */"
                sqlGL = (
                    "SELECT PandaID,attemptNr "
                    "FROM ATLAS_PANDA.Job_Output_Report "
                    "WHERE PandaID=:PandaID AND attemptNr=:attemptNr "
                    "AND (lockedBy IS NULL OR lockedBy=:lockedBy OR lockedTime<:lockedTime) "
                    "FOR UPDATE NOWAIT "
                )
                varMap: dict[str, Any] = {}
                varMap[":PandaID"] = panda_id
                varMap[":attemptNr"] = attempt_nr
                varMap[":lockedBy"] = pid
                varMap[":lockedTime"] = naive_utcnow() - datetime.timedelta(minutes=time_limit)
                self.cur.execute(sqlGL + comment, varMap)
                return self.cur.fetchall()

            def unlockJobOutputReport(self, panda_id: int, attempt_nr: int | None, pid: str | None, lock_offset: int) -> list[Any] | bool:
                comment = " /* DBProxy.unlockJobOutputReport */"
                sqlUL = "UPDATE ATLAS_PANDA.Job_Output_Report SET lockedTime=:lockedTime WHERE PandaID=:PandaID AND attemptNr=:attemptNr "
                varMap: dict[str, Any] = {}
                varMap[":PandaID"] = panda_id
                varMap[":attemptNr"] = attempt_nr
                varMap[":lockedTime"] = naive_utcnow() - datetime.timedelta(minutes=lock_offset)  # UNLOCK
                self.cur.execute(sqlUL + comment, varMap)
                return True
        """,
    NEEDS_BUFFER: """\
        class TaskBuffer:
            def lockJobOutputReport(self, panda_id, attempt_nr, pid, time_limit, take_over_from=None):
                with self.proxyPool.get() as proxy:
                    return proxy.lockJobOutputReport(panda_id, attempt_nr, pid, time_limit, take_over_from)
        """,
    NEEDS_MAIN: """\
        from pandaserver.taskbuffer.db_proxy_mods.job_standalone_module import JobStandaloneModule


        def main(proxy: JobStandaloneModule) -> None:
            lock_interval = 10  # INTERVAL
            proxy.lockJobOutputReport(panda_id=1, attempt_nr=0, pid="me", time_limit=lock_interval)


        def periodic(proxy: JobStandaloneModule, interval: int) -> None:
            proxy.lockJobOutputReport(panda_id=1, attempt_nr=0, pid="me", time_limit=interval)  # PERIODIC
        """,
}


def test_a_value_s_need_is_owned_by_the_function_it_was_read_in_and_its_parameter_from_is_read(
    tmp_path: Path,
) -> None:
    """``lockedTime<:lockedTime`` waits for ``lockJobOutputReport.time_limit``, a bare name TaskBuffer's wrapper
    shares: the need is the proxy's, where the statement was read, and its ParameterFrom says what the callers hand
    (add_main's ``lock_interval`` 10, the parameter of a function no call names).  A call reading's need is the
    route's outermost function's (``periodic.interval``).  A junction's amount and a branch's kept bind name the
    junction's function: ``unlockJobOutputReport``'s ``lock_offset`` (AZ-2's Job_Output_Report.lockedTime at
    2348)."""
    from bamboo.codemap.models import ConditionValue, PreconditionBind

    built = _build(tmp_path, sources=NEEDS_SOURCES, arms=(), needed=True)
    (site,) = [one for one in built.read_sites if one.owner.endswith("::lockJobOutputReport")]
    (value,) = [one for reading in site.condition_trees for one in sqlwrite._needing(reading)]
    assert value.need_owners == {"lockJobOutputReport.time_limit": f"{NEEDS_PROXY}::lockJobOutputReport"}
    (routed,) = [one for route in site.call_readings for reading in route.condition_trees for one in sqlwrite._needing(reading)]
    assert routed.need_owners == {"periodic.interval": f"{NEEDS_MAIN}::periodic"}
    (limit,) = [one for one in built.parameter_froms if one.parameter == "time_limit"]
    assert limit.owner == f"{NEEDS_PROXY}::lockJobOutputReport"
    assert {(one.kind, one.name, tuple(one.at)) for one in limit.sources} == {
        ("constant", "10", (f"{NEEDS_MAIN}:{_line(NEEDS_MAIN, 'INTERVAL', NEEDS_SOURCES)}",)),
        ("parameter", "interval", ()),
    }
    (interval,) = [one for one in built.parameter_froms if one.parameter == "interval"]
    assert interval.owner == f"{NEEDS_MAIN}::periodic"
    # Without them, no record reads either parameter.
    unread = _build(tmp_path / "unread", sources=NEEDS_SOURCES, arms=())
    assert not [one for one in unread.parameter_froms if one.parameter in ("time_limit", "interval")]

    # A junction's amount and a branch's kept bind: the junction's own function.
    amount = ConditionValue(kind="bind", text=":lockedTime", base="naive_utcnow", needs=["unlockJobOutputReport.lock_offset"])
    kept = PreconditionBind(
        term="PandaID=:PandaID", bind=":PandaID", owner=f"{NEEDS_PROXY}::unlockJobOutputReport", parameter="panda_id"
    )
    line = _line(NEEDS_PROXY, "UNLOCK", NEEDS_SOURCES)
    junction = JunctionNode(
        name="m:unlock",
        map_id="m",
        derived_from="v",
        subject="Job_Output_Report.lockedTime",
        owner=f"{NEEDS_PROXY}::unlockJobOutputReport",
        anchor=Anchor(package="pandaserver", file=NEEDS_PROXY, line_start=line),
        branches=[Branch(outcome="unlocked", line=line, amount=amount, row_precondition_binds=[kept])],
    )
    tree = ast.parse(textwrap.dedent(NEEDS_SOURCES[NEEDS_PROXY]))
    needed = sqlwrite.needed_parameters([], [junction], {NEEDS_PROXY: tree})
    assert sorted((file, func.name, parameter) for file, func, parameter in needed) == [
        (NEEDS_PROXY, "unlockJobOutputReport", "lock_offset"),
        (NEEDS_PROXY, "unlockJobOutputReport", "panda_id"),
    ]
    assert amount.need_owners == {"unlockJobOutputReport.lock_offset": f"{NEEDS_PROXY}::unlockJobOutputReport"}


#: MA2 (the querier's P159 (e)): _get_tasks_datasets_with_unprocessed_inputs' merge_un_throttled (pin s 1740, 1812),
#: handed by position by getTasksToBeProcessed_JEDI (3259) from its own parameter, which JobGenerator hands a local
#: bound None (306) or computed (324); a test on the receiver's field beside it.
ADDED_PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
ADDED_MAIN = "pandajedi/jediorder/JobGenerator.py"
ADDED_SOURCES = {
    ADDED_PROXY: """\
        from typing import Any


        class TaskComplexModule:
            def _select(self, comment: str, merge_un_throttled: bool | None, vo: str | None) -> list[Any]:
                var_map: dict[str, Any] = {":vo": vo}
                sql = "SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Datasets WHERE vo=:vo "
                if merge_un_throttled is True:  # MERGE
                    sql += "AND type=:merge "
                    var_map[":merge"] = "trn_log"
                if self.backend == "postgres":  # RECEIVER
                    sql += "AND nFiles>0 "
                self.cur.execute(sql + comment, var_map)
                return self.cur.fetchall()

            def getTasksToBeProcessed_JEDI(self, vo: str | None, mergeUnThrottled: bool | None = None) -> list[Any]:
                return self._select(" /* x */", mergeUnThrottled, vo)  # FORWARD
        """,
    ADDED_MAIN: """\
        from pandaserver.taskbuffer.db_proxy_mods.task_complex_module import TaskComplexModule


        def run(proxy: TaskComplexModule, throttled: bool) -> None:
            mergeUnThrottled = None  # UNSET
            if throttled:
                mergeUnThrottled = not throttled  # LEVELED
            proxy.getTasksToBeProcessed_JEDI("atlas", mergeUnThrottled=mergeUnThrottled)
        """,
}


def test_a_parameter_an_added_term_s_test_reads_has_its_parameter_from(tmp_path: Path) -> None:
    """MA2: ``type=:merge`` is added under ``merge_un_throttled is True``, whose name the read site's function was
    handed: its ParameterFrom says what the callers hand -- getTasksToBeProcessed_JEDI's own parameter, whose
    ParameterFrom holds JobGenerator's None and its computed value.  The receiver a test reads a field of is read
    through its fields: no ParameterFrom.  The gate asks it of every such parameter."""
    from bamboo.codemap import gates

    built = _build(tmp_path, sources=ADDED_SOURCES, arms=(), needed=True)
    (site,) = [one for one in built.read_sites if one.owner.endswith("::_select")]
    reads = {
        (one.name, one.at_site)
        for added in site.added_under or []
        for place in added.places
        for test in place.tests
        for one in test.reads
    }
    assert reads == {("merge_un_throttled", "_select.merge_un_throttled"), ("self", "_select.self")}
    held = {(one.owner.rpartition("::")[2], one.parameter): one for one in built.parameter_froms}
    assert ("_select", "self") not in held
    assert {(one.kind, one.name) for one in held[("_select", "merge_un_throttled")].sources} == {
        ("parameter", "mergeUnThrottled")
    }
    handed = {(one.kind, one.name, tuple(one.at)) for one in held[("getTasksToBeProcessed_JEDI", "mergeUnThrottled")].sources}
    assert handed == {
        ("constant", "None", (f"{ADDED_MAIN}:{_line(ADDED_MAIN, 'UNSET', ADDED_SOURCES)}",)),
        ("unknown", "not throttled", (f"{ADDED_MAIN}:{_line(ADDED_MAIN, 'LEVELED', ADDED_SOURCES)}",)),
    }

    assert gates.added_test_parameters_are_read(built).passed
    kept = [one for one in built.parameter_froms if one.parameter != "merge_un_throttled"]
    assert gates.added_test_parameters_are_read(built.model_copy(update={"parameter_froms": kept})).failures == [
        f"{ADDED_PROXY}::_select merge_un_throttled"
    ]


#: insertFilesForDataset_JEDI's shape (pin s 1137-1146, 715-736): a run keyed by the dataset's jediTaskID / datasetID;
#: the master's status read by a statement whose datasetID is the dataset's masterID; the dataset's own row read by its
#: own datasetID; the object's status printed as held.
HOLES_PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
HOLES_SOURCES = {
    "pandaserver/taskbuffer/JediDatasetSpec.py": """
class JediDatasetSpec(object):
    _attributes = ("jediTaskID", "datasetID", "masterID", "status")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def isMaster(self):
        return self.masterID is None
""",
    HOLES_PROXY: """
from pandaserver.taskbuffer.JediDatasetSpec import JediDatasetSpec


class TaskComplexModule:
    def insertFilesForDataset_JEDI(self, datasetSpec: JediDatasetSpec):
        comment = " /* JediDBProxy.insertFilesForDataset_JEDI */"
        tmpLog = LogWrapper(_logger, f"<jediTaskID={datasetSpec.jediTaskID} datasetID={datasetSpec.datasetID}>")  # RUN
        sqlDs = "SELECT status FROM ATLAS_PANDA.JEDI_Datasets WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
        sqlMS = "SELECT status FROM ATLAS_PANDA.JEDI_Datasets WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
        masterStatus = None
        if not datasetSpec.isMaster():
            varMap = {}
            varMap[":jediTaskID"] = datasetSpec.jediTaskID
            varMap[":datasetID"] = datasetSpec.masterID
            self.cur.execute(sqlMS + comment, varMap)  # MASTER
            resMS = self.cur.fetchone()
            (masterStatus,) = resMS
        tmpLog.debug(f"masterStatus={masterStatus}")  # PRINT_MS
        varMap = {}
        varMap[":jediTaskID"] = datasetSpec.jediTaskID
        varMap[":datasetID"] = datasetSpec.datasetID
        self.cur.execute(sqlDs + comment, varMap)  # OWN
        resDs = self.cur.fetchone()
        oldDsStatus = resDs[0]
        tmpLog.debug(f"oldDsStatus={oldDsStatus} status={datasetSpec.status}")  # PRINT_DS
""",
}


def test_a_print_hole_says_whether_its_value_is_the_run_s_own_row_or_another_s(tmp_path):
    """BH: insertFilesForDataset_JEDI's run is keyed by the dataset's jediTaskID / datasetID.  ``masterStatus`` is the
    status of the rows a statement picks by ``datasetID`` = the dataset's masterID -- another row, as read (or None
    from the master's own branch); ``oldDsStatus`` is its own row's, as read; ``datasetSpec.status`` its own row's
    field, as held.  The key terms are KeyFrom records as the build writes them (owner spelled without the class)."""
    from types import SimpleNamespace

    from bamboo.codemap.models import KeyFrom, KeySource, RunKey, RunStart, SkeletonHole

    modules = []
    for rel, text in HOLES_SOURCES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(
                package="pandaserver", rel_path=rel, tree=parsed[1], source=textwrap.dedent(text), blob_sha=blob_sha(text)
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    line = {
        marker: _line(HOLES_PROXY, marker, HOLES_SOURCES) for marker in ("RUN", "MASTER", "PRINT_MS", "OWN", "PRINT_DS")
    }
    owner = f"{HOLES_PROXY}::TaskComplexModule.insertFilesForDataset_JEDI"
    bare = f"{HOLES_PROXY}::insertFilesForDataset_JEDI"

    def term(at: str, column: str, attr: str) -> KeyFrom:
        return KeyFrom(
            owner=bare,
            file=HOLES_PROXY,
            statement=line[at],
            table="JEDI_Datasets",
            term=f"{column}=:{column}",
            reads=True,
            attr=f"JediDatasetSpec.{column}",
            sources=[KeySource(kind="parameter", line=line[at] - 1, name="datasetSpec", attr=attr)],
        )

    run = RunStart(
        line=line["RUN"],
        at=owner,
        logger="tmpLog",
        builder="LogWrapper",
        mark="<jediTaskID={} datasetID={}>",
        key=[
            RunKey(expression="datasetSpec.jediTaskID", columns=["JediDatasetSpec.jediTaskID"]),
            RunKey(expression="datasetSpec.datasetID", columns=["JediDatasetSpec.datasetID"]),
        ],
    )
    holes = {
        "masterStatus": SkeletonHole(expression="masterStatus", prints="x", columns=["JediDatasetSpec.status"]),
        "oldDsStatus": SkeletonHole(expression="oldDsStatus", prints="x", columns=["JediDatasetSpec.status"]),
        "datasetSpec.status": SkeletonHole(expression="datasetSpec.status", prints="x", columns=["JediDatasetSpec.status"]),
    }
    statements = [
        SimpleNamespace(line=line["PRINT_MS"], runs=[run.line], handed_runs=[], rows=[SimpleNamespace(holes=[holes["masterStatus"]])]),
        SimpleNamespace(
            line=line["PRINT_DS"],
            runs=[run.line],
            handed_runs=[],
            rows=[SimpleNamespace(holes=[holes["oldDsStatus"], holes["datasetSpec.status"]])],
        ),
    ]
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=owner, runs=[run], statements=statements)],
        key_froms=[
            term("MASTER", "jediTaskID", "JediDatasetSpec.jediTaskID"),
            term("MASTER", "datasetID", "JediDatasetSpec.masterID"),
            term("OWN", "jediTaskID", "JediDatasetSpec.jediTaskID"),
            term("OWN", "datasetID", "JediDatasetSpec.datasetID"),
        ],
        entities=[SimpleNamespace(name="panda:JEDI_Datasets", tables=["ATLAS_PANDA.JEDI_Datasets"], spec_class="JediDatasetSpec")],
    )
    schema = {"jedi_datasets": frozenset({"jeditaskid", "datasetid", "masterid", "status"})}
    with (
        sql.across_calls(calls),
        sqltext.with_schema(schema, {"jedi_datasets": frozenset({"jeditaskid", "datasetid"})}, {}),
    ):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        attributor.learn_table_classes(modules)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        said = heldfrom.hole_ways(fragment, heldfrom._Reader(calls, record, sites, set(), trees), trees)

    master = holes["masterStatus"]
    assert {(one.kind, one.column, one.site_line) for one in master.sources} >= {
        ("rows", "jedi_datasets.status", line["MASTER"])
    }
    assert "constant" in {one.kind for one in master.sources}
    assert [(one.row, one.by, one.value, one.site) for one in master.rows] == [
        ("another", ["datasetID <- JediDatasetSpec.masterID"], "read", line["MASTER"])
    ]
    assert [(one.row, one.by, one.value, one.site) for one in holes["oldDsStatus"].rows] == [
        ("own", [], "read", line["OWN"])
    ]
    assert [(one.row, one.value, one.column) for one in holes["datasetSpec.status"].rows] == [
        ("own", "held", "JediDatasetSpec.status")
    ]
    assert said == {"another": 1, "own": 2}


RETRY_TASKS = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
RETRY_JOBS = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
RETRY_SOURCES = {
    "pandaserver/taskbuffer/JediTaskSpec.py": """
class JediTaskSpec(object):
    _attributes = ("jediTaskID", "parent_tid", "vo", "prodSourceLabel", "status", "oldStatus")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)
""",
    "pandaserver/taskbuffer/JobSpec.py": """
class JobSpec(object):
    _attributes = ("PandaID", "jobStatus", "attemptNr")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def pack(self, values):
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    @classmethod
    def columnNames(cls):
        ret = ""
        for attr in cls._attributes:
            if ret != "":
                ret += ","
            ret += attr
        return ret
""",
    RETRY_TASKS: """
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


class TaskComplexModule:
    def getTasksToBeFinished_JEDI(self, vo, prodSourceLabel, pid):
        comment = " /* JediDBProxy.getTasksToBeFinished_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel} pid={pid}")  # RUN_F
        sqlRT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE vo=:vo AND prodSourceLabel=:prodSourceLabel "
        varMap = {}
        varMap[":vo"] = vo
        varMap[":prodSourceLabel"] = prodSourceLabel
        self.cur.execute(sqlRT + comment, varMap)  # SELECT_F
        resList = self.cur.fetchall()
        for jediTaskID, taskStatus in resList:
            tmpLog.debug(f"skip locked jediTaskID={jediTaskID}")  # PRINT_F

    def retryTask_JEDI(self, jediTaskID, commStr):
        comment = " /* JediDBProxy.retryTask_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"jediTaskID={jediTaskID}")  # RUN_T
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        sqlTK = "SELECT status,oldStatus FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE "
        self.cur.execute(sqlTK + comment, varMap)  # SELECT_T
        resTK = self.cur.fetchone()
        taskStatus, taskOldStatus = resTK
        tmpLog.debug(f"oldStatus={taskOldStatus}")  # PRINT_T
""",
    RETRY_JOBS: """
from pandaserver.taskbuffer.JobSpec import JobSpec


class JobComplexModule:
    def retryJob(self, pandaID, param):
        comment = " /* DBProxy.retryJob */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={pandaID}")  # RUN_J
        sql1 = f"SELECT {JobSpec.columnNames()} FROM ATLAS_PANDA.jobsActive4 "
        sql1 += "WHERE PandaID=:PandaID "
        varMap = {}
        varMap[":PandaID"] = pandaID
        self.cur.execute(sql1 + comment, varMap)  # SELECT_J
        res = self.cur.fetchall()
        job = JobSpec()
        job.pack(res[0])
        tmp_log.debug(f"bad attemptNr job.{job.attemptNr}")  # PRINT_J
""",
}


def test_a_print_hole_s_row_is_read_by_the_terms_its_function_fills_on_the_columns_naming_the_rows(tmp_path):
    """BH v3, the records as the build writes them on pins s and d.  retryTask_JEDI's run key ``jediTaskID`` is
    compared with JediTaskSpec.parent_tid too, a column naming a task's children: its select by
    ``jediTaskID=:jediTaskID`` is the run's own row -- of the key's columns of JEDI_Tasks, the one its key holds is
    read -- and the bind's source through calls (retryChildTasks_JEDI's rows handing ``jediTaskID``) is the caller's,
    not another value here.  retryJob's select at its key carries an object record at its line (``job``, packed from
    it and persisted later: ``PandaID=job.PandaID``, no source), not a term of the read.  getTasksToBeFinished_JEDI's
    run is keyed by what selects its rows (vo, prodSourceLabel): every column of it is read."""
    from types import SimpleNamespace

    from bamboo.codemap.models import KeyFrom, KeySource, RunKey, RunStart, SkeletonHole

    modules = []
    for rel, text in RETRY_SOURCES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(
                package="pandaserver", rel_path=rel, tree=parsed[1], source=textwrap.dedent(text), blob_sha=blob_sha(text)
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    line = {
        marker: _line(RETRY_TASKS, marker, RETRY_SOURCES)
        for marker in ("RUN_F", "SELECT_F", "PRINT_F", "RUN_T", "SELECT_T", "PRINT_T")
    } | {marker: _line(RETRY_JOBS, marker, RETRY_SOURCES) for marker in ("RUN_J", "SELECT_J", "PRINT_J")}
    finished = f"{RETRY_TASKS}::TaskComplexModule.getTasksToBeFinished_JEDI"
    task = f"{RETRY_TASKS}::TaskComplexModule.retryTask_JEDI"
    job = f"{RETRY_JOBS}::JobComplexModule.retryJob"

    def parameter(file: str, function: str, assigned: int, name: str, defined: int) -> KeySource:
        return KeySource(
            kind="parameter", line=assigned, name=name, site_owner=f"{file}::{function}", site_line=defined, paths=["()"]
        )

    runs = {
        "F": RunStart(
            line=line["RUN_F"],
            at=finished,
            logger="tmpLog",
            builder="create_tagged_logger",
            mark="vo={} label={} pid={}",
            key=[
                RunKey(expression="vo", parameter="getTasksToBeFinished_JEDI.vo", columns=["JediTaskSpec.vo"]),
                RunKey(
                    expression="prodSourceLabel",
                    parameter="getTasksToBeFinished_JEDI.prodSourceLabel",
                    columns=["JediTaskSpec.prodSourceLabel"],
                ),
                RunKey(expression="pid", parameter="getTasksToBeFinished_JEDI.pid", columns=["PostProcessor.pid"]),
            ],
        ),
        "T": RunStart(
            line=line["RUN_T"],
            at=task,
            logger="tmpLog",
            builder="create_tagged_logger",
            mark="jediTaskID={}",
            key=[
                RunKey(
                    expression="jediTaskID",
                    parameter="retryTask_JEDI.jediTaskID",
                    columns=[
                        "JediDatasetSpec.jediTaskID",
                        "JediFileSpec.jediTaskID",
                        "JediTaskSpec.jediTaskID",
                        "JediTaskSpec.parent_tid",
                        "JobSpec.jediTaskID",
                    ],
                )
            ],
        ),
        "J": RunStart(
            line=line["RUN_J"],
            at=job,
            logger="tmp_log",
            builder="create_tagged_logger",
            mark="PandaID={}",
            key=[
                RunKey(
                    expression="pandaID",
                    parameter="retryJob.pandaID",
                    columns=["FileSpec.PandaID", "JediFileSpec.PandaID", "JobSpec.PandaID"],
                )
            ],
        ),
    }
    holes = {
        "F": SkeletonHole(expression="jediTaskID", prints="x", columns=["JediTaskSpec.jediTaskID"]),
        "T": SkeletonHole(expression="taskOldStatus", prints="x", columns=["JediTaskSpec.oldStatus"]),
        "J": SkeletonHole(expression="job.attemptNr", prints="x", columns=["JobSpec.attemptNr"]),
    }
    nodes = [
        SimpleNamespace(
            owner=owner,
            runs=[runs[one]],
            statements=[
                SimpleNamespace(line=line[f"PRINT_{one}"], runs=[runs[one].line], handed_runs=[], rows=[SimpleNamespace(holes=[holes[one]])])
            ],
        )
        for one, owner in (("F", finished), ("T", task), ("J", job))
    ]
    key_froms = [
        KeyFrom(
            owner=f"{RETRY_TASKS}::getTasksToBeFinished_JEDI",
            file=RETRY_TASKS,
            statement=line["SELECT_F"],
            table="JEDI_Tasks",
            term=f"{column}=:{column}",
            reads=True,
            attr=f"JediTaskSpec.{column}",
            sources=[parameter(RETRY_TASKS, "getTasksToBeFinished_JEDI", line["SELECT_F"] - back, column, line["RUN_F"] - 2)],
        )
        for column, back in (("vo", 2), ("prodSourceLabel", 1))
    ] + [
        KeyFrom(
            owner=f"{RETRY_TASKS}::retryTask_JEDI",
            file=RETRY_TASKS,
            statement=line["SELECT_T"],
            table="JEDI_Tasks",
            term="jediTaskID=:jediTaskID",
            reads=True,
            attr="JediTaskSpec.jediTaskID",
            sources=[
                parameter(RETRY_TASKS, "retryTask_JEDI", line["SELECT_T"] - 2, "jediTaskID", line["RUN_T"] - 2),
                KeySource(
                    kind="rows",
                    line=line["SELECT_T"] - 2,
                    name=f"panda:{RETRY_TASKS}::retryChildTasks_JEDI@5471",
                    site_owner=f"{RETRY_TASKS}::retryChildTasks_JEDI",
                    site_line=5471,
                    paths=["()"],
                    column="jedi_tasks.jeditaskid",
                    attr="JediTaskSpec.jediTaskID",
                    via=[f"{RETRY_TASKS}:5508"],
                ),
            ],
        ),
        KeyFrom(
            owner=f"{RETRY_JOBS}::retryJob",
            file=RETRY_JOBS,
            statement=line["SELECT_J"],
            table="jobsActive4",
            term="PandaID=job.PandaID",
            attr="JobSpec.PandaID",
            object="job",
            takes="all",
            new_row=True,
            new_row_by="sequence",
            new_row_line=line["SELECT_J"],
        ),
        KeyFrom(
            owner=f"{RETRY_JOBS}::retryJob",
            file=RETRY_JOBS,
            statement=line["SELECT_J"],
            table="jobsActive4",
            term="PandaID=:PandaID",
            reads=True,
            attr="JobSpec.PandaID",
            sources=[
                parameter(RETRY_JOBS, "retryJob", line["SELECT_J"] - 1, "pandaID", line["RUN_J"] - 2),
                KeySource(
                    kind="rows",
                    line=line["SELECT_J"] - 1,
                    name="panda:pandaserver/daemons/scripts/copyArchive.py::main@696",
                    site_owner="pandaserver/daemons/scripts/copyArchive.py::main",
                    site_line=696,
                    paths=["()"],
                    column="jobsactive4.pandaid",
                    attr="JobSpec.PandaID",
                    via=["pandaserver/daemons/scripts/copyArchive.py:704", "pandaserver/taskbuffer/TaskBuffer.py:823"],
                ),
            ],
        ),
    ]
    fragment = SimpleNamespace(
        function_prints=nodes,
        key_froms=key_froms,
        entities=[
            SimpleNamespace(name="panda:JEDI_Tasks", tables=["ATLAS_PANDA.JEDI_Tasks"], spec_class="JediTaskSpec"),
            SimpleNamespace(name="panda:jobsActive4", tables=["ATLAS_PANDA.jobsActive4"], spec_class="JobSpec"),
        ],
    )
    schema = {
        "jedi_tasks": frozenset({"jeditaskid", "parent_tid", "vo", "prodsourcelabel", "status", "oldstatus"}),
        "jobsactive4": frozenset({"pandaid", "jobstatus", "attemptnr"}),
    }
    with (
        sql.across_calls(calls),
        sqltext.with_schema(schema, {"jedi_tasks": frozenset({"jeditaskid"}), "jobsactive4": frozenset({"pandaid"})}, {}),
    ):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        attributor.learn_table_classes(modules)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        said = heldfrom.hole_ways(fragment, heldfrom._Reader(calls, record, sites, set(), trees), trees)

    assert [(one.row, one.by, one.value, one.site) for one in holes["F"].rows] == [("own", [], "read", line["SELECT_F"])]
    assert [(one.row, one.by, one.value, one.site) for one in holes["T"].rows] == [("own", [], "read", line["SELECT_T"])]
    assert [(one.row, one.by, one.value, one.site) for one in holes["J"].rows] == [("own", [], "read", line["SELECT_J"])]
    assert said == {"own": 3}


DN_TCM = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
DN = {
    "pandaserver/taskbuffer/JediTaskSpec.py": """\
        class JediTaskSpec(object):
            _attributes = ("jediTaskID", "status", "userName")

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    object.__setattr__(self, self._attributes[i], values[i])
        """,
    DN_TCM: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


        class TaskComplexModule:
            def _check_task_with_unprocessed_inputs(self, original_task_spec):
                sql_dn = "SELECT dn FROM ATLAS_PANDAMETA.users WHERE name=:name "
                var_map = {}
                var_map[":name"] = original_task_spec.userName
                self.cur.execute(sql_dn, var_map)  # DN_READ
                tmp_res = self.cur.fetchone()
                if tmp_res is None:
                    return False
                original_task_spec.origUserName = original_task_spec.userName
                (original_task_spec.userName,) = tmp_res  # DN
                return True

            def getTasksToBeProcessed_JEDI(self, res):
                orig_task_spec = JediTaskSpec()
                orig_task_spec.pack(res)
                self._check_task_with_unprocessed_inputs(orig_task_spec)  # CHECK
                if orig_task_spec.userName is None:  # T1
                    orig_task_spec.status = "broken"  # R1
                return orig_task_spec
        """,
}


def test_a_store_into_a_tuple_target_holds_its_element_s_value_and_column(tmp_path: Path) -> None:
    """BB-1: _check_task_with_unprocessed_inputs (TaskComplexModule 2272 on pin s) stores the user's DN into the spec
    by unpacking a fetched row, ``(original_task_spec.userName,) = tmp_res``: the change the guard of
    getTasksToBeProcessed_JEDI on ``orig_task_spec.userName`` reads holds that element -- item 0 of the select at
    DN_READ, users.dn -- not no value."""
    fragment = _build(tmp_path, DN, (("getTasksToBeProcessed_JEDI", "R1"),), base=DN_TCM)
    stored = {
        (change.at, one.kind, one.site_line, one.column)
        for guard in fragment.guard_froms
        for source in guard.sources
        for change in source.changes
        if change.key == ".userName"
        for one in change.value
    }
    assert stored == {(f"{DN_TCM}:{_line(DN_TCM, 'DN', DN)}", "rows", _line(DN_TCM, "DN_READ", DN), "users.dn")}


#: AC (E1 (1), P134): pin s JobGenerator 938-955 handing setOldModTime to JediTaskBuffer.updateTask_JEDI 197-208,
#: which hands it on to TaskComplexModule.updateTask_JEDI, whose 1440 tests it before the arm at 1441.
AC_TCM = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
AC_GENERATOR = "pandajedi/jediorder/JobGenerator.py"
AC_SET_OLD = {
    AC_TCM: """\
        import datetime


        class TaskComplexModule:
            def updateTask_JEDI(self, taskSpec, criteria, oldStatus=None, updateDEFT=True, insertUnknown=None, setFrozenTime=True, setOldModTime=False):
                try:
                    # set attributes
                    timeNow = naive_utcnow()
                    taskSpec.resetChangedAttr("jediTaskID")
                    if setOldModTime:  # T1
                        taskSpec.modificationTime = timeNow - datetime.timedelta(hours=1)  # R1
                    else:
                        taskSpec.modificationTime = timeNow
                except Exception:
                    return False, None
        """,
    "pandaserver/taskbuffer/OraDBProxy.py": """\
        from pandaserver.taskbuffer.db_proxy_mods.task_complex_module import TaskComplexModule

        class DBProxy(TaskComplexModule):
            pass
        """,
    BUFFER: """\
        from pandaserver.taskbuffer.OraDBProxy import DBProxy

        class JediTaskBuffer:
            def __init__(self):
                self.proxy = DBProxy()

            def updateTask_JEDI(self, taskSpec, criteria, oldStatus=None, updateDEFT=False, insertUnknown=None, setFrozenTime=True, setOldModTime=False):
                return self.proxy.updateTask_JEDI(taskSpec, criteria, oldStatus, updateDEFT, insertUnknown, setFrozenTime, setOldModTime)
        """,
    AC_GENERATOR: """\
        from pandajedi.jedicore.JediTaskBuffer import JediTaskBuffer

        class JobGeneratorThread:
            def __init__(self, taskBufferIF: JediTaskBuffer):
                self.taskBufferIF = taskBufferIF

            def runImpl(self, taskSpec, inputList, idxInputList, noFrozenTime):
                # unset lockedBy when all inputs are done for a task
                setOldModTime = False  # S0
                if idxInputList + 1 == len(inputList):
                    taskSpec.lockedBy = None
                    taskSpec.lockedTime = None
                    if taskSpec.status in ["running", "scouting"]:
                        setOldModTime = True  # S1
                else:
                    taskSpec.lockedBy = self.pid
                    taskSpec.lockedTime = naive_utcnow()
                # update task
                retDB = self.taskBufferIF.updateTask_JEDI(
                    taskSpec,
                    {"jediTaskID": taskSpec.jediTaskID},
                    oldStatus=JediTaskSpec.statusForJobGenerator() + ["pending"],
                    setOldModTime=setOldModTime,
                    setFrozenTime=not noFrozenTime,
                )
        """,
}


def test_a_parameter_s_constant_says_the_tests_its_assignment_runs_under(tmp_path: Path) -> None:
    """AC (E1 (1)): updateTask_JEDI's ``if setOldModTime:`` reads a parameter, whose JobGenerator constants are set at
    939 under no test and at 944 under 940's and 943's: the ParameterFrom says them as a guard says its own
    constants' (GuardFrom.at_conditions), so a reader of the guard learns which way of the caller handed True."""
    fragment = _build(tmp_path, AC_SET_OLD, (("updateTask_JEDI", "R1"),), base=AC_TCM)
    (record,) = [
        one
        for one in fragment.parameter_froms
        if one.owner == f"{BUFFER}::updateTask_JEDI" and one.parameter == "setOldModTime"
    ]
    said = {at: conditions for at, conditions in record.at_conditions.items() if at.startswith(AC_GENERATOR)}
    assert said == {
        f"{AC_GENERATOR}:{_line(AC_GENERATOR, 'S0', AC_SET_OLD)}": [],
        f"{AC_GENERATOR}:{_line(AC_GENERATOR, 'S1', AC_SET_OLD)}": [
            "idxInputList + 1 == len(inputList)",
            "taskSpec.status in ['running', 'scouting']",
        ],
    }


#: AC (F1', P138): pin s GlobalShares.Node.get_leaves 23-38 and EntityModule's leave_shares -- bound at 68 and, from
#: tree.get_leaves(), at 262 -- read by get_share_for_task's loop 794-795 into compare_share_task's tests.
AC_SHARES = "pandaserver/taskbuffer/GlobalShares.py"
AC_ENTITY = "pandaserver/taskbuffer/db_proxy_mods/entity_module.py"
AC_LEAVES = {
    AC_SHARES: """\
        class Node(object):
            def __init__(self) -> None:
                self.children: list["Share"] = []

            def add_child(self, node: "Share") -> None:
                self.children.append(node)

            def get_leaves(self, leaves: list["Share"] | None = None) -> list["Share"]:
                if leaves is None:
                    leaves = []
                # If the node has no leaves, return the node in a list
                if not self.children:
                    # nothing instantiates Node and Share is its only subclass, so this states the
                    # invariant the tree and its consumers already depend on rather than widening them
                    assert isinstance(self, Share)
                    leaves.append(self)  # P1
                    return leaves

                # Recursively get to the bottom
                for child in self.children:
                    child.get_leaves(leaves)

                return leaves


        class Share(Node):
            def __init__(self, name, value, prodsourcelabel):
                Node.__init__(self)
                self.name = name
                self.value = value
                self.prodsourcelabel = prodsourcelabel
        """,
    AC_ENTITY: """\
        from pandaserver.taskbuffer import GlobalShares


        class EntityModule:
            def __init__(self, log_stream):
                self.tree = None
                self.leave_shares = None  # B0

            def reload_shares(self):
                tree = GlobalShares.Share("root", 100, None)
                # get the leave shares (the ones not having more children)
                leave_shares = tree.get_leaves()
                self.leave_shares = leave_shares  # B1

            def get_share_for_task(self, task):
                self.reload_shares()
                selected_share_name = "Undefined"
                for share in self.leave_shares:
                    if self.compare_share_task(share, task):
                        selected_share_name = share.name
                        break
                return selected_share_name

            def compare_share_task(self, share: GlobalShares.Share, task) -> bool:
                if share.prodsourcelabel is not None and task.prodSourceLabel is not None:  # T1
                    self.matched = share.name  # R1
                return True
        """,
}


def test_a_field_s_container_says_the_tests_its_puts_run_under(tmp_path: Path) -> None:
    """AC (F1'): compare_share_task's guard reads its parameter, handed an element of ``self.leave_shares``, which
    262 binds to the list get_leaves made empty and appended to at 31 under ``if not self.children:``: the FieldFrom
    says that test at the put, as a guard says a container's -- a leaf is a share with no children.  The constant
    ``None`` of 68 runs under no test.  The places the way's value was chosen too (P202 / P203): get_leaves' binding
    ``leaves = []`` one of two (the parameter's), and its two returns."""
    fragment = _build(tmp_path, AC_LEAVES, (("compare_share_task", "R1"),), base=AC_ENTITY)
    (record,) = [one for one in fragment.field_froms if one.owner == f"{AC_ENTITY}::EntityModule" and one.field == "leave_shares"]
    put = _line(AC_SHARES, "P1", AC_LEAVES)
    assert record.at_conditions == {
        f"{AC_SHARES}:{put}": ["not self.children"],
        f"{AC_ENTITY}:{_line(AC_ENTITY, 'B0', AC_LEAVES)}": [],
        f"{AC_SHARES}:{put - 6}": ["leaves is None"],
        f"{AC_SHARES}:{put + 1}": ["not self.children"],
        f"{AC_SHARES}:{put + 7}": ["not (not self.children)"],
    }
