"""The row an arm writes, tied to the value its function handed a call to pick it (:attr:`WriteFrom.row_keys`,
:mod:`bamboo.codemap.panda.heldfrom`), and a call's ways read with the constants it hands: on the shape of
``Watcher.run``, whose ``job`` is ``peekJobs([self.pandaID])[0]`` -- an element of the list ``peekJobs`` appends
each ``peekJob(jobID)`` to, the ``JobSpec`` ``peekJob`` packs from its select ``WHERE PandaID=:PandaID`` -- and
whose logger's mark is ``str(pandaID)``, kept in ``self.pandaID`` (:mod:`bamboo.codemap.panda.mustprints`)."""

from __future__ import annotations

from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach, trace
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    KEY_CALL,
    KEY_CONSTANT,
    KEY_OBJECT,
    KEY_PARAMETER,
    KEY_ROWS,
    MUST_PART_MARK,
    MUST_ROW_WRITTEN,
    ROUTE_KEY_NO_HOP,
    ROUTE_KEY_NO_ITEM,
    WRITE_OBJECT,
    Anchor,
    Branch,
    FunctionPrintsNode,
    JunctionNode,
    KeyFrom,
    MapFragment,
    MustName,
    RowKeyTie,
    SourceModule,
    WriteFrom,
)
from bamboo.codemap.panda import attribution, heldfrom, mustprints, runs, sql
from bamboo.codemap.panda import objects as panda_objects
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite
from tests.test_codemap_mustprints import DECLARED, TABLES
from tests.test_codemap_runs import ENTITIES

PACKAGE = "pkg"

SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobStatus", "computingSite")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def pack(self, values):
        for i in range(len(self._attributes)):
            object.__setattr__(self, self._attributes[i], values[i])

    def to_dict(self):
        return {}


class DatasetSpec:
    _attributes = ("vuid", "name", "status")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def pack(self, values):
        for i in range(len(self._attributes)):
            object.__setattr__(self, self._attributes[i], values[i])
"""

PROXY = """\
from pkg.spec import DatasetSpec, JobSpec


class DBProxy:
    def peekJob(self, pandaID, forAnal=False):
        if forAnal:
            return None
        varMap = {}
        varMap[":PandaID"] = pandaID
        self.cur.execute("SELECT PandaID,jobStatus,computingSite FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", varMap)
        res = self.cur.fetchall()
        if len(res) != 0:
            job = JobSpec()  # MADE
            job.pack(res[0])  # PACK
            return job
        return None

    def datasetOf(self, name, vuid):
        varMap = {}
        varMap[":name"] = name
        varMap[":vuid"] = vuid
        self.cur.execute("SELECT vuid,name,status FROM ATLAS_PANDA.Datasets WHERE name=:name AND vuid=:vuid", varMap)
        return self.cur.fetchall()

    def lockJobsForFinisher(self, rownum):
        varMap = {}
        varMap[":jobStatus"] = "transferring"
        sql = "SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:jobStatus FOR UPDATE "
        try:
            self.cur.execute(sql, varMap)  # LOCK_SELECT
            resList = self.cur.fetchall()
            retList = []
            for (tmpID,) in resList:
                retList.append(tmpID)
            retList.sort()
            return True, retList
        except Exception:
            return False, []

    def queryDatasetWithMap(self, map):
        sql = "SELECT vuid,name,status FROM ATLAS_PANDA.Datasets"
        varMap = {}
        for key in map:
            if len(varMap) == 0:
                sql += f" WHERE {key}=:{key}"
            else:
                sql += f" AND {key}=:{key}"
            varMap[f":{key}"] = map[key]
        self.cur.execute(sql, varMap)
        res = self.cur.fetchall()
        if res is not None and len(res) != 0:
            dataset = DatasetSpec()
            dataset.pack(res[0])
            return dataset
        return None

    def updateDatasets(self, datasets):
        for dataset in datasets:
            varMap = {}
            varMap[":status"] = dataset.status
            varMap[":name"] = dataset.name
            self.cur.execute("UPDATE ATLAS_PANDA.Datasets SET status=:status WHERE name=:name", varMap)

    def activateJob(self, job):
        job.jobStatus = "activated"  # ACT_ARM
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", varMap)

    def setStatus(self, pandaID, status):
        varMap = {}
        varMap[":PandaID"] = pandaID
        varMap[":jobStatus"] = status
        varMap[":computingSite"] = "x"
        self.cur.execute(
            "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus,computingSite=:computingSite WHERE PandaID=:PandaID",
            varMap,
        )
"""

BUFFER = """\
from pkg.proxy import DBProxy


class TaskBuffer:
    def __init__(self, proxy: DBProxy):
        self.proxy = proxy

    def peekJobs(self, jobIDs, use_json=False):
        retJobs = []
        for jobID in jobIDs:
            res = self.proxy.peekJob(jobID)  # PEEK
            if res:
                if use_json:
                    retJobs.append(res.to_dict())  # JSON
                else:
                    retJobs.append(res)
            else:
                retJobs.append(None)  # NONE
        return retJobs

    def lockJobsForFinisher(self, rownum):
        res = self.proxy.lockJobsForFinisher(rownum)
        return res

    def updateJobs(self, jobs):
        for job in jobs:
            self.proxy.setStatus(job.PandaID, job.jobStatus)

    def activateJobs(self, jobs):
        for job in jobs:
            self.proxy.activateJob(job)

    def queryDatasetWithMap(self, map):
        ret = self.proxy.queryDatasetWithMap(map)
        return ret

    def datasetOf(self, name, vuid):
        return self.proxy.datasetOf(name, vuid)

    def updateDatasets(self, datasets):
        self.proxy.updateDatasets(datasets)

    def total(self, chunks, effective=False, events=False):
        best = 0
        while True:
            sizes = self.next_chunk(chunks)
            if sizes is None:
                break
            acc = 0
            for size in sizes:
                if effective:
                    acc += self.half(size)  # ACC_HALF
                elif events:
                    acc += self.count(size)
                else:
                    acc += size
            if best < acc:
                best = acc
        return best

    def next_chunk(self, chunks):
        if not chunks:
            return None
        return chunks.pop()

    def count(self, size):
        return 1

    def half(self, size):
        return size / 2  # HALF
"""

WATCHER = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.buffer import TaskBuffer

_logger = None


class Watcher:
    def __init__(self, taskBuffer: TaskBuffer, pandaID):
        self.taskBuffer = taskBuffer
        self.pandaID = pandaID
        self.logger = LogWrapper(_logger, str(pandaID))  # W0

    def run(self):
        job = self.taskBuffer.peekJobs([self.pandaID])[0]  # W_CALL
        if job is None:
            return
        self.logger.debug("timed out")  # W1
        job.jobStatus = "failed"  # W_ARM


class Adder:
    def __init__(self, taskBuffer: TaskBuffer, job_id):
        self.taskBuffer = taskBuffer
        self.job = None
        self.job_id = job_id
        self.logger = LogWrapper(_logger, str(self.job_id))  # AD0

    def run(self):
        self.job = self.taskBuffer.peekJobs([self.job_id])[0]  # AD_CALL
        if self.job is None:
            return
        self.process()

    def process(self):
        self.logger.debug("processing")  # AD1
        self.job.jobStatus = "added"  # AD_ARM


class Renamer:
    def __init__(self, taskBuffer: TaskBuffer, job_id):
        self.taskBuffer = taskBuffer
        self.job = None
        self.job_id = job_id
        self.logger = LogWrapper(_logger, str(self.job_id))

    def run(self):
        self.job = self.taskBuffer.peekJobs([self.job_id])[0]
        if self.job is None:
            return
        self.rename()
        self.process()

    def rename(self):
        self.job.PandaID = 0

    def process(self):
        self.logger.debug("processing")  # RN1
        self.job.jobStatus = "renamed"  # RN_ARM


class Dumper:
    def __init__(self, taskBuffer: TaskBuffer, pandaID):
        self.taskBuffer = taskBuffer
        self.pandaID = pandaID

    def run(self):
        job = self.taskBuffer.peekJobs([self.pandaID], use_json=True)[0]
        job.jobStatus = "dumped"  # D_ARM

    def sized(self, sizes):
        total = self.taskBuffer.total(sizes, effective=True)  # S_CALL
        job = self.taskBuffer.peekJobs([self.pandaID])[0]
        if total > 10:  # S_TEST
            job.jobStatus = "big"  # S_ARM

    def two(self, other):
        job = self.taskBuffer.peekJobs([self.pandaID, other])[0]
        job.jobStatus = "two"  # T_ARM


class Finisher:
    def __init__(self, taskBuffer: TaskBuffer, ids):
        self.taskBuffer = taskBuffer
        self.ids = ids

    def run(self):
        ids = self.ids
        jobs = self.taskBuffer.peekJobs(ids)  # F_CALL
        upJobs = []
        for job in jobs:
            if job is None:
                continue
            job.jobStatus = "failed"  # F_ARM
            upJobs.append(job)
        self.taskBuffer.updateJobs(upJobs)


class Closer:
    def __init__(self, taskBuffer: TaskBuffer, blocks):
        self.taskBuffer = taskBuffer
        self.blocks = blocks

    def run(self):
        for block in self.blocks:
            dataset = self.taskBuffer.queryDatasetWithMap({"name": block})  # C_CALL
            if dataset is None:
                continue
            dataset.status = "closed"  # C_ARM
            self.taskBuffer.updateDatasets([dataset])

    def by_map(self, block):
        criteria = {"name": block}
        return self.taskBuffer.queryDatasetWithMap(criteria)  # C_MAP


class Lookup:
    def __init__(self, taskBuffer: TaskBuffer):
        self.taskBuffer = taskBuffer

    def by_vuid(self, vuid, dataset):
        name = dataset.name
        return self.taskBuffer.datasetOf(name, vuid)  # L_HOP


def lookup(taskBuffer: TaskBuffer, dataset):
    return Lookup(taskBuffer).by_vuid("v1", dataset)  # L_LAST


class Activator:
    def __init__(self, taskBuffer: TaskBuffer, ids):
        self.taskBuffer = taskBuffer
        self.ids = ids

    def run(self):
        ids = self.ids
        jobs = self.taskBuffer.peekJobs(ids)  # A_CALL
        actJobs = []
        for job in jobs:
            if job is None:
                continue
            actJobs.append(job)  # A_PUT
        self.taskBuffer.activateJobs(actJobs)


def main(taskBuffer: TaskBuffer):
    for ii in range(10):
        ret, res = taskBuffer.lockJobsForFinisher(200)
        if res is None or len(res) == 0:
            break
        thr = Finisher(taskBuffer, res)
        thr.run()
        act = Activator(taskBuffer, res)
        act.run()
"""

FILES = {"spec": SPEC, "proxy": PROXY, "buffer": BUFFER, "watcher": WATCHER}

ARMS = [
    ("watcher", "Watcher.run", "W_ARM", "JobSpec.jobStatus"),
    ("watcher", "Dumper.run", "D_ARM", "JobSpec.jobStatus"),
    ("watcher", "Dumper.two", "T_ARM", "JobSpec.jobStatus"),
    ("watcher", "Dumper.sized", "S_ARM", "JobSpec.jobStatus"),
    ("watcher", "Adder.process", "AD_ARM", "JobSpec.jobStatus"),
    ("watcher", "Renamer.process", "RN_ARM", "JobSpec.jobStatus"),
    ("watcher", "Finisher.run", "F_ARM", "JobSpec.jobStatus"),
    ("proxy", "DBProxy.activateJob", "ACT_ARM", "JobSpec.jobStatus"),
    ("watcher", "Closer.run", "C_ARM", "DatasetSpec.status"),
]


def _line(text: str, marker: str) -> int:
    (found,) = [number for number, line in enumerate(text.splitlines(), 1) if line.rstrip().endswith(f"# {marker}")]
    return found


def _built(tmp_path: Path) -> MapFragment:
    """Read the files as the build does: the prints, the read sites and their terms' KeyFroms, the guards' and
    writes' records, the runs, then the must prints."""
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    modules = []
    for name, text in FILES.items():
        (root / f"{name}.py").write_text(text)
        source, tree = calls_mod.parsed(root / f"{name}.py")
        modules.append(
            SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=tree, source=source, blob_sha=blob_sha(text))
        )
    roots = {PACKAGE: root}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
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
                anchor=Anchor(package=PACKAGE, file=found.file, line_start=found.func.lineno, line_end=found.func.end_lineno),
            )
            for found in trace.function_prints(roots, [module.rel_path for module in modules], calls)
        ]
        junctions = [
            JunctionNode(
                name=f"m:{owner}:{marker}",
                map_id="m",
                derived_from="v",
                subject=subject,
                owner=f"{PACKAGE}/{name}.py::{owner}",
                anchor=Anchor(package=PACKAGE, file=f"{PACKAGE}/{name}.py", line_start=_line(FILES[name], marker)),
                branches=[Branch(outcome=marker, line=_line(FILES[name], marker))],
            )
            for name, owner, marker, subject in ARMS
        ]
        fragment = MapFragment(
            map_id="m",
            derived_from="v",
            entities=[one.model_copy() for one in ENTITIES],
            junctions=junctions,
            function_prints=prints,
            reach_graph=reach.graph(calls, "m", "v", _DatabaseLeaves()),
        )
        panda_objects.attach(fragment, modules, calls)
        record = reach.ReachGraph(fragment.reach_graph)
        attributor = attribution.SpecAttributor(
            progress.spec_attributes(modules), attribution.class_bases(modules)
        )
        attributor.learn_table_classes(modules)
        fragment.read_sites = sqlwrite.read_site_nodes(
            sqlwrite.read_side(modules, attributor, calls).statements, "m", "v"
        )
        froms: list[KeyFrom] = []
        sqlwrite.attach_key_sources(
            [],
            junctions,
            calls,
            record,
            key_froms=froms,
            read_sites=fragment.read_sites,
            table_class=attributor.class_for_table,
            modules=modules,
            attributor=attributor,
        )
        fragment.key_froms = froms
        (
            fragment.guard_froms,
            fragment.parameter_froms,
            fragment.set_froms,
            fragment.write_froms,
            fragment.field_froms,
        ) = heldfrom.guard_froms(
            junctions,
            fragment.read_sites,
            trees,
            calls,
            record,
            parameters=sqlwrite.parameter_ends(froms),
            key_froms=froms,
        )
        runs.attach(fragment, modules, calls)
        mustprints.attach(
            junctions,
            prints,
            modules,
            DECLARED,
            froms,
            TABLES,
            calls,
            fragment.field_froms,
            fragment.write_froms,
        )
    return fragment


def _written(fragment: MapFragment, marker: str) -> WriteFrom:
    (found,) = [
        one
        for one in fragment.write_froms
        if one.line == _line(WATCHER, marker) and one.role == WRITE_OBJECT and one.owner.startswith(f"{PACKAGE}/watcher.py::")
    ]
    return found


def test_a_way_the_constants_a_call_hands_rule_out_in_its_callee_is_not_one_of_the_call_s(tmp_path: Path) -> None:
    """``Watcher.run`` leaves ``use_json`` its default ``False``: the way through ``res.to_dict()`` under ``if
    use_json:`` is not one of its job's -- its ways are the packed ``JobSpec`` and the ``None``s.  ``Dumper.run``
    hands ``use_json=True``: the job it puts under ``else`` is ruled out there -- the packed ``JobSpec`` and the
    ``None`` ``peekJob`` returns --, and the ``to_dict()`` way and the ``None`` put when nothing is found are its."""
    fragment = _built(tmp_path)
    watcher = _written(fragment, "W_ARM")
    assert sorted((one.kind, one.name) for one in watcher.sources) == [
        (KEY_CONSTANT, "None"),
        (KEY_CONSTANT, "None"),
        (KEY_OBJECT, "JobSpec"),
    ]
    assert watcher.stops == []
    dumper = _written(fragment, "D_ARM")
    assert sorted((one.kind, one.name, one.line) for one in dumper.sources) == [
        (KEY_CALL, "res.to_dict", _line(BUFFER, "JSON")),
        (KEY_CONSTANT, "None", _line(BUFFER, "NONE")),
    ]


def test_the_row_an_arm_writes_is_tied_to_the_value_its_function_handed_to_pick_it(tmp_path: Path) -> None:
    """Every way of Watcher's ``job`` but ``None`` is the ``JobSpec`` packed from ``peekJob``'s select, whose term
    ``PandaID=:PandaID`` its parameter ``pandaID`` fills; ``peekJobs`` hands it an element of ``jobIDs``, and
    ``run`` hands ``jobIDs`` the list ``[self.pandaID]``: the job's ``PandaID`` is what ``self.pandaID`` held at the
    call.  ``Dumper.two`` hands a list of two: which element picked the first row is not said, only that one did
    (*element*)."""
    fragment = _built(tmp_path)
    (site,) = [one.name for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::peekJob"]
    assert _written(fragment, "W_ARM").row_keys == [
        RowKeyTie(
            column="JobSpec.PandaID",
            expression="self.pandaID",
            at=f"{PACKAGE}/watcher.py:{_line(WATCHER, 'W_CALL')}",
            sites=[site],
        )
    ]
    assert _written(fragment, "T_ARM").row_keys == [
        RowKeyTie(
            column="JobSpec.PandaID",
            expression="[self.pandaID, other]",
            element=True,
            at=f"{PACKAGE}/watcher.py:{_line(WATCHER, 'T_ARM') - 1}",
            sites=[site],
        )
    ]


def test_a_mark_kept_in_the_field_the_row_was_picked_by_names_the_written_row(tmp_path: Path) -> None:
    """Watcher's mark ``str(pandaID)`` is kept in ``self.pandaID``, the value its ``run`` handed to pick the job's
    row, and nothing binds either between the call and the arm: the mark names the row the arm writes."""
    fragment = _built(tmp_path)
    (branch,) = [one for junction in fragment.junctions for one in junction.branches if one.outcome == "W_ARM"]
    assert branch.must_names == [
        MustName(
            line=_line(WATCHER, "W1"),
            expression="str(pandaID)",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]


def test_an_accumulation_s_way_is_kept_where_the_call_runs_its_own_binding(tmp_path: Path) -> None:
    """``total(chunks, effective=True)`` adds ``half(size)`` under ``if effective:``: that way is the call's, though
    the accumulator's other bindings, under ``elif events:`` and ``else:``, are not."""
    fragment = _built(tmp_path)
    (guard,) = [
        one
        for one in fragment.guard_froms
        if one.owner == f"{PACKAGE}/watcher.py::Dumper.sized" and one.test_line == _line(WATCHER, "S_TEST")
    ]
    halves = [one for one in guard.sources if one.line == _line(BUFFER, "HALF")]
    assert halves and all(f"{PACKAGE}/buffer.py:{_line(BUFFER, 'ACC_HALF')}" in one.route for one in halves)


def test_a_way_is_ruled_on_each_place_it_passes_in_the_callee() -> None:
    """A way's places in a callee: the call it came out of (else its end there), each binding of several it came
    through (*chosen*) and each put it was taken from a container by.  Read on the reader's ways, each path apart --
    ``InputChunk.getMaxAtomSize(effectiveSize=True)`` keeps the way through ``tmpAtomSize += ...`` under ``if
    effectiveSize:`` and drops the one carried through the binding under ``elif getNumEvents:`` -- not on a record's
    source, whose *chosen* joins every path merged into it."""
    way = heldfrom._Way("constant", "1", line=3, end_file="x.py", chosen=("x.py:5",), put_at=("x.py:7",))
    assert heldfrom._places_in(way) == ["x.py:3", "x.py:5", "x.py:7"]
    assert heldfrom._places_in(way._replace(route=("x.py:9",))) == ["x.py:9", "x.py:5", "x.py:7"]


def test_a_field_s_row_tied_by_a_field_bound_once_names_the_row_in_every_method(tmp_path: Path) -> None:
    """``Adder.run`` stores ``peekJobs([self.job_id])[0]`` in ``self.job``: the binding's row is picked by
    ``self.job_id`` (:attr:`FieldBinding.row_keys`), bound once in ``__init__``.  ``process`` writes ``self.job`` and
    prints through the logger ``__init__`` made with ``str(self.job_id)``: the mark names the written row, though the
    row was fetched in another method."""
    fragment = _built(tmp_path)
    (job,) = [one for one in fragment.field_froms if one.owner == f"{PACKAGE}/watcher.py::Adder" and one.field == "job"]
    ((binding_ties),) = [one.row_keys for one in job.bindings if one.row_keys]
    assert [(one.column, one.expression, one.at) for one in binding_ties] == [
        ("JobSpec.PandaID", "self.job_id", f"{PACKAGE}/watcher.py:{_line(WATCHER, 'AD_CALL')}")
    ]
    (branch,) = [one for junction in fragment.junctions for one in junction.branches if one.outcome == "AD_ARM"]
    assert branch.must_names == [
        MustName(
            line=_line(WATCHER, "AD1"),
            expression="str(self.job_id)",
            column="JobSpec.PandaID",
            row=MUST_ROW_WRITTEN,
            part=MUST_PART_MARK,
        )
    ]


def test_a_field_s_row_tie_does_not_hold_where_the_class_stores_the_key(tmp_path: Path) -> None:
    """``Renamer.rename`` stores ``self.job.PandaID``: the job ``process`` writes may hold another key than the row
    ``self.job_id`` picked, so the mark is said with why, not as the written row."""
    fragment = _built(tmp_path)
    (branch,) = [one for junction in fragment.junctions for one in junction.branches if one.outcome == "RN_ARM"]
    assert [(one.line, one.expression, one.row, one.why) for one in branch.must_names] == [
        (_line(WATCHER, "RN1"), "str(self.job_id)", "", mustprints.WHY_KEY_UNSHOWN)
    ]


def test_a_row_picked_by_an_element_of_a_handed_list_is_tied_to_the_list_and_keys_the_object(tmp_path: Path) -> None:
    """``Finisher.run`` (datasetManager's ``FinisherThr``) hands ``peekJobs`` its ``ids`` whole, and ``peekJobs``
    hands ``peekJob`` each element: the job's row is picked by one element of ``ids`` -- a tie with *element*, which
    names no row for a mark.  The job, handed to ``updateJobs`` and written by no statement here, takes its key from
    that tie: ``ids`` is ``self.ids``, bound once in ``__init__`` from the parameter ``main`` hands the ``res`` of
    ``lockJobsForFinisher``, a list made empty and filled with the ``PandaID`` of each row of its select."""
    fragment = _built(tmp_path)
    (peek,) = [one.name for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::peekJob"]
    (lock,) = [one for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::lockJobsForFinisher"]
    call = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'F_CALL')}"
    assert _written(fragment, "F_ARM").row_keys == [
        RowKeyTie(column="JobSpec.PandaID", expression="ids", element=True, at=call, sites=[peek])
    ]
    (record,) = [
        one for one in fragment.key_froms if one.owner == f"{PACKAGE}/watcher.py::Finisher.run" and one.object == "job"
    ]
    assert (record.attr, record.tied_at, record.tied_through) == (
        "JobSpec.PandaID",
        call,
        [f"{PACKAGE}/watcher.py::Finisher.ids"],
    )
    assert [(one.kind, one.name, one.column) for one in record.sources] == [
        (KEY_ROWS, lock.name, "jobsactive4.pandaid")
    ]
    (branch,) = [one for junction in fragment.junctions for one in junction.branches if one.outcome == "F_ARM"]
    assert branch.must_names == []


def test_an_object_a_change_puts_into_a_list_handed_on_is_tied_to_what_picked_its_row(tmp_path: Path) -> None:
    """datasetManager's ``ActivatorThr.run``: it appends each job ``peekJobs(ids)`` gives to ``actJobs`` and hands the
    list to ``activateJobs``, and ``activateJob`` writes the job.  The way ``activateJobs``' ``jobs`` takes is the
    list made empty, the append putting the job: that job carries the tie ``Finisher``'s arm has -- an element of
    ``ids`` at the call -- and the tie's value read on: ``self.ids``, bound once in ``__init__`` from the ``res`` of
    ``lockJobsForFinisher``, the rows of its select."""
    fragment = _built(tmp_path)
    (peek,) = [one.name for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::peekJob"]
    (lock,) = [one for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::lockJobsForFinisher"]
    (handed,) = [
        one for one in fragment.parameter_froms if one.owner == f"{PACKAGE}/buffer.py::activateJobs" and one.parameter == "jobs"
    ]
    put_at = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'A_PUT')}"
    puts = [put for source in handed.sources for change in source.changes if change.at == put_at for put in change.value]
    (job,) = [put for put in puts if put.kind == KEY_OBJECT]
    assert job.name == "JobSpec"
    assert [put.row_keys for put in puts if put.kind != KEY_OBJECT] == [[] for put in puts if put.kind != KEY_OBJECT]
    (tie,) = job.row_keys
    assert (tie.column, tie.expression, tie.element, tie.at, tie.sites) == (
        "JobSpec.PandaID",
        "ids",
        True,
        f"{PACKAGE}/watcher.py:{_line(WATCHER, 'A_CALL')}",
        [peek],
    )
    assert [(one.kind, one.name, one.column) for one in tie.sources] == [(KEY_ROWS, lock.name, "jobsactive4.pandaid")]
    assert tie.through == [f"{PACKAGE}/watcher.py::Activator.ids"]


def test_a_row_picked_by_a_term_built_from_a_mapping_s_keys_is_tied_to_the_dict_display_s_value(tmp_path: Path) -> None:
    """``queryDatasetWithMap`` (misc_standalone_module) builds ``WHERE {key}=:{key}`` for each key of its ``map`` and
    binds ``map[key]``: its ``name=:name`` is filled by ``map["name"]``.  ``Closer.run`` hands it
    ``{"name": block}``: the dataset's ``name`` is what ``block`` held at the call."""
    fragment = _built(tmp_path)
    (site,) = [one.name for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::queryDatasetWithMap"]
    (written,) = [
        one
        for one in fragment.write_froms
        if one.line == _line(WATCHER, "C_ARM") and one.role == WRITE_OBJECT and one.owner.endswith("::Closer.run")
    ]
    assert written.row_keys == [
        RowKeyTie(
            column="DatasetSpec.name",
            expression="block",
            at=f"{PACKAGE}/watcher.py:{_line(WATCHER, 'C_CALL')}",
            sites=[site],
        )
    ]


def test_each_route_running_a_read_says_what_its_last_call_hands_for_the_term(tmp_path: Path) -> None:
    """The read site of ``queryDatasetWithMap`` keeps, on each route of calls running it (:attr:`CallReading.keys`),
    what the route's last call hands for ``name=:name``: the route through ``TaskBuffer``'s forwarder to
    ``Closer.run`` hands ``block``; the one ending at ``by_map`` hands ``criteria``, a name for the dict and no dict
    display at the call, and says so -- a reader holding a dataset come back by that route stops there instead of
    finding nothing."""
    fragment = _built(tmp_path)
    (site,) = [one for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::queryDatasetWithMap"]
    by_call = {reading.chain[-1]: reading.keys for reading in site.call_readings}
    call = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'C_CALL')}"
    by_map = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'C_MAP')}"
    ((closed,), (mapped,)) = by_call[call], by_call[by_map]
    assert (closed.column, closed.expression, closed.unread, closed.at, closed.steps) == (
        "DatasetSpec.name",
        "block",
        "",
        call,
        [],
    )
    assert [(one.kind, one.name, one.steps) for one in closed.sources] == [("self_field", "self.blocks", ["[*]"])]
    assert (mapped.column, mapped.expression, mapped.unread, mapped.at, mapped.steps) == (
        "DatasetSpec.name",
        "",
        ROUTE_KEY_NO_ITEM,
        by_map,
        ["['name']"],
    )
    assert ("container", "{'name': block}") in [(one.kind, one.name) for one in mapped.sources]


def test_a_route_key_holds_the_ways_of_its_value_where_a_call_of_the_route_writes_it(tmp_path: Path) -> None:
    """The ways of what fills a route's term, read as a ParameterFrom's sources are, at the call holding it: the
    loop's ``block`` at ``Closer.run``'s call ends at the field ``self.blocks`` with ``[*]``, whose FieldFrom is read
    on.  On the route ``lookup`` -> ``Lookup.by_vuid`` -> the forwarder -> ``datasetOf``, ``by_vuid`` hands its own
    ``vuid`` on but a local ``name``: the name's value is written at ``by_vuid``'s call, not at the route's end, and
    the key says that call, with the way of ``name`` to the parameter ``dataset``'s ``.name``, whose ParameterFrom
    is read on to ``lookup``'s.  The vuid's is the route's last call's constant."""
    fragment = _built(tmp_path)
    (site,) = [one for one in fragment.read_sites if one.owner == f"{PACKAGE}/proxy.py::datasetOf"]
    hop = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'L_HOP')}"
    last = f"{PACKAGE}/watcher.py:{_line(WATCHER, 'L_LAST')}"
    (reading,) = [one for one in site.call_readings if one.chain[-1] == last]
    by_column = {key.column: key for key in reading.keys}
    name, vuid = by_column["DatasetSpec.name"], by_column["DatasetSpec.vuid"]
    assert (name.expression, name.unread, name.at, name.steps) == ("", ROUTE_KEY_NO_HOP, hop, [])
    assert [(one.kind, one.name, one.steps) for one in name.sources] == [(KEY_PARAMETER, "dataset", [".name"])]
    assert (vuid.expression, vuid.unread, vuid.at) == ("'v1'", "", last)
    assert [(one.kind, one.name) for one in vuid.sources] == [("constant", "'v1'")]
    (dataset,) = [
        one for one in fragment.parameter_froms if one.parameter == "dataset" and one.owner.endswith("by_vuid")
    ]
    assert [(one.kind, one.name, one.route) for one in dataset.sources] == [(KEY_PARAMETER, "dataset", [last])]
    assert any(field.field == "blocks" for field in fragment.field_froms if field.owner.endswith("::Closer"))
