"""RG: a fetch after an ``if`` whose arms run two statements takes the rows of either (:func:`sql.tails`).

The fixture is pin s's ``TaskComplexModule._read_task_with_unprocessed_inputs`` (task_complex_module.py 2046-2190) as
it is written there: ``sql_read_task`` is executed at 2115 in the body of 2113's ``if``, ``sql_read_locked_task`` at
2119 in its ``else``, and ``tmp_res = self.cur.fetchone()`` at 2120 takes the rows of whichever ran.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import gates, pathcond, reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    Branch,
    EntityNode,
    JunctionNode,
    MapFragment,
    SourceModule,
)
from bamboo.codemap.panda import attribution, fills, heldfrom, sql, sqltext
from bamboo.codemap.panda import objects as panda_objects
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite

RG_REL = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
RG_OWNER = f"{RG_REL}::_read_task_with_unprocessed_inputs"
RG_SPEC_REL = "pandaserver/taskbuffer/JediTaskSpec.py"

#: pin s's JediTaskSpec.py 1-397: the attributes, pack and columnNames the read fills by.
RG_SPEC = '''\
import datetime
import enum
import json
import math
import re
from typing import TYPE_CHECKING, Any, Sequence

from pandaserver.taskbuffer import task_split_rules

if TYPE_CHECKING:
    from pandaserver.taskbuffer.JediDatasetSpec import JediDatasetSpec
    from pandaserver.taskbuffer.NucleusSpec import NucleusSpec
    from pandaserver.taskbuffer.SiteSpec import SiteSpec

"""
task specification for JEDI

"""


class JediTaskSpec(object):
    # attributes
    attributes = (
        "jediTaskID",
        "taskName",
        "status",
        "userName",
        "creationDate",
        "modificationTime",
        "startTime",
        "endTime",
        "frozenTime",
        "prodSourceLabel",
        "workingGroup",
        "vo",
        "coreCount",
        "taskType",
        "processingType",
        "taskPriority",
        "currentPriority",
        "architecture",
        "transUses",
        "transHome",
        "transPath",
        "lockedBy",
        "lockedTime",
        "termCondition",
        "splitRule",
        "walltime",
        "walltimeUnit",
        "outDiskCount",
        "outDiskUnit",
        "workDiskCount",
        "workDiskUnit",
        "ramCount",
        "ramUnit",
        "ioIntensity",
        "ioIntensityUnit",
        "workQueue_ID",
        "progress",
        "failureRate",
        "errorDialog",
        "reqID",
        "oldStatus",
        "cloud",
        "site",
        "countryGroup",
        "parent_tid",
        "eventService",
        "ticketID",
        "ticketSystemType",
        "stateChangeTime",
        "superStatus",
        "campaign",
        "mergeRamCount",
        "mergeRamUnit",
        "mergeWalltime",
        "mergeWalltimeUnit",
        "throttledTime",
        "numThrottled",
        "mergeCoreCount",
        "goal",
        "assessmentTime",
        "cpuTime",
        "cpuTimeUnit",
        "cpuEfficiency",
        "baseWalltime",
        "nucleus",
        "baseRamCount",
        "ttcRequested",
        "ttcPredicted",
        "ttcPredictionDate",
        "rescueTime",
        "requestType",
        "gshare",
        "resource_type",
        "useJumbo",
        "diskIO",
        "diskIOUnit",
        "memory_leak_core",
        "memory_leak_x2",
        "attemptNr",
        "container_name",
        "framework",
        "activatedTime",
        "queuedTime",
        "actionTime",
    )

    # Column types, taken from the Oracle schema of ATLAS_PANDA.JEDI_TASKS (panda-database
    # repo, schema/oracle). The columns are installed by __init__ via setattr, so a type
    # checker sees none of them without these declarations. They carry no value, which
    # both keeps them out of the class dict and keeps __slots__ classes importable.
    # Unset columns really are None here -- this class has no "NULL" sentinel.
    jediTaskID: int | None
    taskName: str | None
    status: str | None
    userName: str | None
    creationDate: datetime.datetime | None
    modificationTime: datetime.datetime | None
    startTime: datetime.datetime | None
    endTime: datetime.datetime | None
    frozenTime: datetime.datetime | None
    prodSourceLabel: str | None
    workingGroup: str | None
    vo: str | None
    coreCount: int | None
    taskType: str | None
    processingType: str | None
    taskPriority: int | None
    currentPriority: int | None
    architecture: str | None
    transUses: str | None
    transHome: str | None
    transPath: str | None
    lockedBy: str | None
    lockedTime: datetime.datetime | None
    termCondition: str | None
    splitRule: str | None
    walltime: int | None
    walltimeUnit: str | None
    outDiskCount: int | None
    outDiskUnit: str | None
    workDiskCount: int | None
    workDiskUnit: str | None
    ramCount: int | None
    ramUnit: str | None
    ioIntensity: int | None
    ioIntensityUnit: str | None
    workQueue_ID: int | None
    progress: int | None
    failureRate: int | None
    errorDialog: str | None
    reqID: int | None
    oldStatus: str | None
    cloud: str | None
    site: str | None
    countryGroup: str | None
    parent_tid: int | None
    eventService: int | None
    ticketID: str | None
    ticketSystemType: str | None
    stateChangeTime: datetime.datetime | None
    superStatus: str | None
    campaign: str | None
    mergeRamCount: int | None
    mergeRamUnit: str | None
    mergeWalltime: int | None
    mergeWalltimeUnit: str | None
    throttledTime: datetime.datetime | None
    numThrottled: int | None
    mergeCoreCount: int | None
    goal: int | None
    assessmentTime: datetime.datetime | None
    cpuTime: int | None
    cpuTimeUnit: str | None
    cpuEfficiency: int | None
    baseWalltime: int | None
    nucleus: str | None
    baseRamCount: int | None
    ttcRequested: datetime.datetime | None
    ttcPredicted: datetime.datetime | None
    ttcPredictionDate: datetime.datetime | None
    rescueTime: datetime.datetime | None
    requestType: str | None
    gshare: str | None
    resource_type: str | None
    useJumbo: str | None
    diskIO: int | None
    diskIOUnit: str | None
    memory_leak_core: int | None
    memory_leak_x2: float | None
    attemptNr: int | None
    container_name: str | None
    framework: str | None
    activatedTime: datetime.datetime | None
    queuedTime: datetime.datetime | None
    actionTime: datetime.datetime | None
    # attributes which have 0 by default
    _zeroAttrs = ()
    # attributes to force update
    _forceUpdateAttrs = ("lockedBy", "lockedTime")
    # mapping between sequence and attr
    _seqAttrMap: dict[str, Any] = {}
    # limit length
    _limitLength = {"errorDialog": 510}
    # attribute length
    _attrLength = {"workingGroup": 32}

    # tokens for split rule
    splitRuleToken = task_split_rules.split_rule_dict

    # enum for preprocessing (derived from task_split_rules.enum_usePrePro)
    _inv = {v: k for k, v in task_split_rules.enum_usePrePro.items()}
    enum_toPreProcess = _inv["toPreProcess"]
    enum_preProcessed = _inv["preProcessed"]
    enum_postPProcess = _inv["postPProcess"]
    # enum for limited sites (single source of truth in task_split_rules)
    enum_limitedSites = task_split_rules.enum_limitedSites
    # enum for scout (derived from task_split_rules.enum_useScout)
    _inv = {v: k for k, v in task_split_rules.enum_useScout.items()}
    enum_noScout = _inv["no_use"]
    enum_useScout = _inv["will_update_requirements"]
    enum_postScout = _inv["updated_requirements"]
    # enum for dataset registration (derived from task_split_rules.enum_registerDatasets)
    _inv = {v: k for k, v in task_split_rules.enum_registerDatasets.items()}
    enum_toRegisterDS = _inv["registering"]
    enum_registeredDS = _inv["registered"]
    enum_moveDS = _inv["moving"]
    # enum for IP connectivity (single source of truth in task_split_rules)
    enum_ipConnectivity = task_split_rules.enum_ipConnectivity
    # enum for IP stack (single source of truth in task_split_rules)
    enum_ipStack = task_split_rules.enum_ipStack
    # enum for alternative stage-out (single source of truth in task_split_rules)
    enum_altStageOut = task_split_rules.enum_altStageOut
    # enum for local direct access (single source of truth in task_split_rules)
    enum_inputLAN = task_split_rules.enum_inputLAN
    # world cloud name
    worldCloudName = "WORLD"

    # enum for contents feeder
    class FirstContentsFeed(enum.Enum):
        TRUE = "1"
        FALSE = "0"

    # enum for useJumbo
    enum_useJumbo = {"waiting": "W", "running": "R", "pending": "P", "lack": "L", "disabled": "D"}

    # enum for input prestaging (inverted from task_split_rules.enum_inputPreStaging)
    enum_inputPreStaging = {v: k for k, v in task_split_rules.enum_inputPreStaging.items()}

    # enum for full chain
    class FullChain(str, enum.Enum):
        Only = "1"
        Require = "2"
        Capable = "3"

    # enum for order input by
    class OrderInputBy(str, enum.Enum):
        eventsAlignment = "1"

    # Bookkeeping attributes installed by __init__ via object.__setattr__, so a type
    # checker sees none of them without these declarations.
    # _changedAttrs maps a column name to the value last assigned to it.
    _changedAttrs: dict[str, Any]
    # jobParamsTemplate holds the JSON template used to build job parameters.
    jobParamsTemplate: str
    # datasetSpecList is filled by the DB proxy when the task is read with its datasets.
    datasetSpecList: list["JediDatasetSpec"]
    # origErrorDialog keeps the full errorDialog before it is truncated by __setattr__.
    origErrorDialog: str | None
    # origUserName keeps the requester name before it is overwritten for a retried task.
    origUserName: str | None

    # constructor
    def __init__(self) -> None:
        # install attributes
        for attr in self.attributes:
            if attr in self._zeroAttrs:
                object.__setattr__(self, attr, 0)
            else:
                object.__setattr__(self, attr, None)
        # map of changed attributes
        object.__setattr__(self, "_changedAttrs", {})
        # template to generate job parameters
        object.__setattr__(self, "jobParamsTemplate", "")
        # associated datasets
        object.__setattr__(self, "datasetSpecList", [])
        # original error dialog
        object.__setattr__(self, "origErrorDialog", None)
        # original user name
        object.__setattr__(self, "origUserName", None)

    # override __setattr__ to collect the changed attributes
    def __setattr__(self, name: str, value: Any) -> None:
        oldVal = getattr(self, name)
        if name in self._limitLength and value is not None:
            # keep original dialog
            if name == "errorDialog":
                object.__setattr__(self, "origErrorDialog", value)
            value = value[: self._limitLength[name]]
        object.__setattr__(self, name, value)
        newVal = getattr(self, name)
        # collect changed attributes
        if oldVal != newVal or name in self._forceUpdateAttrs:
            self._changedAttrs[name] = value

    # copy old attributes
    def copyAttributes(self, oldTaskSpec: "JediTaskSpec") -> None:
        for attr in self.attributes + ("jobParamsTemplate",):
            if "Time" in attr:
                continue
            if "Date" in attr:
                continue
            if attr in ["progress", "failureRate", "errorDialog", "status", "oldStatus", "lockedBy"]:
                continue
            self.__setattr__(attr, getattr(oldTaskSpec, attr))

    # reset changed attribute list
    def resetChangedList(self) -> None:
        object.__setattr__(self, "_changedAttrs", {})

    # reset changed attribute
    def resetChangedAttr(self, name: str) -> None:
        try:
            del self._changedAttrs[name]
        except Exception:
            pass

    # discard changes of metrics-related attributes
    def discard_metrics_changes(self) -> None:
        """
        Discard the changes of metrics-related attributes, so that the current values in the database are kept for them.
        The values in memory are not touched. startTime and currentPriority are not metrics as such, but are handled together.
        """
        for attName in [
            "ramCount",
            "walltime",
            "cpuTime",
            "startTime",
            "cpuTimeUnit",
            "outDiskCount",
            "workDiskCount",
            "ioIntensity",
            "diskIO",
            "currentPriority",
        ]:
            self.resetChangedAttr(attName)

    # force update
    def forceUpdate(self, name: str) -> None:
        if name in self.attributes:
            self._changedAttrs[name] = getattr(self, name)

    # return map of values
    def valuesMap(self, useSeq: bool = False, onlyChanged: bool = False) -> dict[str, Any]:
        ret = {}
        for attr in self.attributes:
            # use sequence
            if useSeq and attr in self._seqAttrMap:
                continue
            # only changed attributes
            if onlyChanged:
                if attr not in self._changedAttrs:
                    continue
            val = getattr(self, attr)
            if val is None:
                if attr in self._zeroAttrs:
                    val = 0
                else:
                    val = None
            # truncate too long values
            if attr in self._limitLength:
                if val is not None:
                    val = val[: self._limitLength[attr]]
            ret[f":{attr}"] = val
        return ret

    # pack tuple into TaskSpec
    def pack(self, values: Sequence[Any]) -> None:
        for i in range(len(self.attributes)):
            attr = self.attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    # return column names for INSERT
    @classmethod
    def columnNames(cls, prefix: str | None = None) -> str:
        ret = ""
        for attr in cls.attributes:
            if prefix is not None:
                ret += f"{prefix}."
            ret += f"{attr},"
        ret = ret[:-1]
        return ret

    # return expression of bind variables for INSERT
'''

#: pin s's function, whole; the lock arm (2163) marked.
RG_TASKS = '''\
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec, is_msg_driven


class TaskComplexModule(BaseModule):
    def _read_task_with_unprocessed_inputs(
        self,
        jedi_task_id: int,
        task_status_map: dict[int, str],
        locked_tasks: list[int],
        tmp_log: LogWrapper,
        comment: str,
        pid: str,
        locked_by_another: list[int],
        is_dry_run: bool,
        ignore_lock: bool,
        task_dataset_map: dict[int, list[Any]],
        contain_merging: bool,
        ds_with_fake_co_jumbo: set[int],
        time_limit: datetime.datetime,
        target_tasks: list[int] | None,
    ) -> tuple[bool, JediTaskSpec | None, list[int], list[int]]:
        """
        Read a task with unprocessed inputs

        :param jedi_task_id: JEDI task ID.
        :param task_status_map: Mapping of task status.
        :param locked_tasks: List of locked tasks.
        :param tmp_log: Logger object.
        :param comment: Comment for SQL queries.
        :param pid: Process ID.
        :param locked_by_another: List of tasks locked by another process.
        :param is_dry_run: Whether it is a dry run.
        :param ignore_lock: Whether to ignore the lock.
        :param task_dataset_map: Mapping of tasks and datasets.
        :param contain_merging: Whether the task contains unmerged inputs.
        :param ds_with_fake_co_jumbo: Set of datasets with fake co-jumbo.
        :param time_limit: Time limit for locking tasks.
        :param target_tasks: List of targeted tasks.
        :return Tuple of (flag to skip, task specification, updated locked task list, updated locked by another list, updated task list).
        """

        # sql to read a task
        sql_read_task = f"SELECT {JediTaskSpec.columnNames()} "
        sql_read_task += f"FROM {panda_config.schemaJEDI}.JEDI_Tasks "
        sql_read_task += "WHERE jediTaskID=:jediTaskID AND status=:statusInDB "
        if not ignore_lock:
            sql_read_task += "AND lockedBy IS NULL "
        if not is_dry_run:
            sql_read_task += "FOR UPDATE NOWAIT "
        # sql to read a locked task
        sql_read_locked_task = f"SELECT {JediTaskSpec.columnNames()} "
        sql_read_locked_task += f"FROM {panda_config.schemaJEDI}.JEDI_Tasks "
        sql_read_locked_task += "WHERE jediTaskID=:jediTaskID AND status=:statusInDB AND lockedBy=:newLockedBy "
        if not is_dry_run:
            sql_read_locked_task += "FOR UPDATE NOWAIT "
        # sql to lock task
        sql_to_lock_task = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks  "
        sql_to_lock_task += "SET lockedBy=:newLockedBy,lockedTime=CURRENT_DATE,modificationTime=CURRENT_DATE "
        sql_to_lock_task += "WHERE jediTaskID=:jediTaskID AND status=:status AND lockedBy IS NULL AND modificationTime<:timeLimit "
        # sql to check files
        sel_check_files = (
            f"SELECT nFilesToBeUsed-nFilesUsed FROM {panda_config.schemaJEDI}.JEDI_Datasets WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
        )
        # read task
        to_skip = False
        orig_task_spec = None
        try:
            # read task
            var_map: dict[str, Any] = {}
            var_map[":jediTaskID"] = jedi_task_id
            var_map[":statusInDB"] = task_status_map[jedi_task_id]
            if jedi_task_id not in locked_tasks:
                tmp_log.debug(sql_read_task + comment + str(var_map))
                self.cur.execute(sql_read_task + comment, var_map)
            else:
                var_map[":newLockedBy"] = pid
                tmp_log.debug(sql_read_locked_task + comment + str(var_map))
                self.cur.execute(sql_read_locked_task + comment, var_map)
            tmp_res = self.cur.fetchone()
            # locked by another
            if tmp_res is None:
                to_skip = True
                tmp_log.debug(f"skip locked jediTaskID={jedi_task_id}")
                locked_by_another.append(jedi_task_id)
                if not self._commit():
                    raise RuntimeError("Commit error")
                return to_skip, orig_task_spec, locked_tasks, locked_by_another
            else:
                orig_task_spec = JediTaskSpec()
                orig_task_spec.pack(tmp_res)
            # check nFiles in datasets
            if not is_dry_run and not ignore_lock and not target_tasks:
                to_skip = False
                for tmp_item in task_dataset_map[jedi_task_id]:
                    tmp_dataset_id, n_files_unprocessed = tmp_item[:2]
                    var_map = {}
                    var_map[":jediTaskID"] = jedi_task_id
                    var_map[":datasetID"] = tmp_dataset_id
                    self.cur.execute(sel_check_files + comment, var_map)
                    (newNumFiles,) = self.cur.fetchone()
                    tmp_log.debug(f"jediTaskID={jedi_task_id} datasetID={tmp_dataset_id} nFilesToBeUsed-nFilesUsed old:{n_files_unprocessed} new:{newNumFiles}")
                    if n_files_unprocessed > newNumFiles:
                        tmp_log.debug(f"skip jediTaskID={jedi_task_id} since nFilesToBeUsed-nFilesUsed decreased")
                        locked_by_another.append(jedi_task_id)
                        to_skip = True
                        break
                if to_skip:
                    if not self._commit():
                        raise RuntimeError("Commit error")
                    return to_skip, orig_task_spec, locked_tasks, locked_by_another
            # skip fake co-jumbo for scouting
            if not contain_merging and len(ds_with_fake_co_jumbo) > 0 and orig_task_spec.useScout() and not orig_task_spec.isPostScout():
                to_skip = True
                tmp_log.debug(f"skip scouting jumbo jediTaskID={jedi_task_id}")
                if not self._commit():
                    raise RuntimeError("Commit error")
                return to_skip, orig_task_spec, locked_tasks, locked_by_another
            # lock task
            if not is_dry_run and jedi_task_id not in locked_tasks:
                var_map = {}
                var_map[":jediTaskID"] = jedi_task_id
                var_map[":newLockedBy"] = pid  # RG_ARM
                var_map[":status"] = task_status_map[jedi_task_id]
                var_map[":timeLimit"] = time_limit
                tmp_log.debug(sql_to_lock_task + comment + str(var_map))
                self.cur.execute(sql_to_lock_task + comment, var_map)
                n_row = self.cur.rowcount
                if n_row != 1:
                    tmp_log.debug(f"failed to lock jediTaskID={jedi_task_id}")
                    locked_by_another.append(jedi_task_id)
                    to_skip = True
                    if not self._commit():
                        raise RuntimeError("Commit error")
                    return to_skip, orig_task_spec, locked_tasks, locked_by_another
                # list of locked tasks
                if jedi_task_id not in locked_tasks:
                    locked_tasks.append(jedi_task_id)
            return to_skip, orig_task_spec, locked_tasks, locked_by_another
        except Exception as e:
            if self.is_no_wait_exception(e):
                # resource busy and acquire with NOWAIT specified
                to_skip = True
                tmp_log.debug(f"skip locked with NOWAIT jediTaskID={jedi_task_id}")
                if not self._commit():
                    raise RuntimeError("Commit error")
                return to_skip, orig_task_spec, locked_tasks, locked_by_another
            else:
                # failed with something else
                raise
'''


def _rg_line(text: str, needle: str) -> int:
    (found,) = [number for number, line in enumerate(text.splitlines(), 1) if line.strip() == needle]
    return found


RG_BODY_READ = "self.cur.execute(sql_read_task + comment, var_map)"
RG_ELSE_READ = "self.cur.execute(sql_read_locked_task + comment, var_map)"
RG_NO_ROWS_RETURN = "return to_skip, orig_task_spec, locked_tasks, locked_by_another"


def _rg_function(text: str) -> ast.FunctionDef:
    tree = ast.parse(text)
    pathcond.attach_parents(tree)
    (func,) = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    return func


def _rg_modules(text: str, tmp_path: Path) -> list[SourceModule]:
    modules = []
    for rel, source in ((RG_SPEC_REL, RG_SPEC), (RG_REL, text)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=source, blob_sha=blob_sha(source))
        )
    return modules


def test_a_fetch_after_an_if_whose_arms_run_two_reads_is_each_read_s_rows(tmp_path: Path) -> None:
    """2115's select (the body) and 2119's (the else) both reach 2120's fetch: each read site has the exit taken where
    nothing came back (2128's return under ``tmp_res is None``), as the else's alone had before."""
    modules = _rg_modules(RG_TASKS, tmp_path)
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    nodes = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, "m", "v")
    returns = [
        number
        for number, line in enumerate(RG_TASKS.splitlines(), 1)
        if line.strip() == RG_NO_ROWS_RETURN
    ]
    no_rows = f"no-rows:return@{returns[0]}"
    for needle in (RG_BODY_READ, RG_ELSE_READ):
        (node,) = [one for one in nodes if one.anchor.line_start == _rg_line(RG_TASKS, needle)]
        assert no_rows in node.exits, (needle, node.exits)
    # The body's select says the stretch past its region where its rows land, and the gate takes the exit there.
    (body,) = [one for one in nodes if one.anchor.line_start == _rg_line(RG_TASKS, RG_BODY_READ)]
    assert body.tail[0] == _rg_line(RG_TASKS, "tmp_res = self.cur.fetchone()") and body.region[1] < body.tail[0]
    (other,) = [one for one in nodes if one.anchor.line_start == _rg_line(RG_TASKS, RG_ELSE_READ)]
    assert other.tail == []
    found = gates.statement_leads_resolve(MapFragment(map_id="m", derived_from="v", read_sites=nodes))
    assert found.passed, found.finding


@pytest.mark.parametrize(
    ("label", "old", "new"),
    [
        # The body's arm leaves after its select: it never reaches the fetch after the if.
        ("leaves", RG_BODY_READ, RG_BODY_READ + "\n                return to_skip, orig_task_spec, locked_tasks, locked_by_another"),
        # The body's arm fetches its own rows.
        ("fetches", RG_BODY_READ, RG_BODY_READ + "\n                tmp_res = self.cur.fetchone()"),
        # The body's arm runs a statement giving no rows (the lock update) where the else selects.
        ("other rows", RG_BODY_READ, "self.cur.execute(sql_to_lock_task + comment, var_map)"),
    ],
    ids=["leaves", "fetches", "other-rows"],
)
def test_a_run_has_no_tail_where_its_arm_leaves_fetches_or_gives_other_rows(label: str, old: str, new: str) -> None:
    """The tail is the body's select's only where its arm falls through to the if's end with its rows unfetched, and
    the else's statement gives rows as it does."""
    func = _rg_function(RG_TASKS)
    assert sql.tails(func, sql.executions(func)) == {
        _rg_line(RG_TASKS, RG_BODY_READ): (
            _rg_line(RG_TASKS, "tmp_res = self.cur.fetchone()"),
            sql.regions(func, sql.executions(func))[_rg_line(RG_TASKS, RG_ELSE_READ)][1],
        )
    }
    changed = RG_TASKS.replace("                " + old, "                " + new, 1)
    assert changed != RG_TASKS, label
    func = _rg_function(changed)
    assert _rg_line(changed, RG_ELSE_READ) not in sql.tails(func, sql.executions(func))
    assert not [line for line in sql.tails(func, sql.executions(func)) if line < _rg_line(changed, RG_ELSE_READ)], label


def test_an_atom_on_a_row_fetched_after_two_reads_names_both_sites(tmp_path: Path) -> None:
    """The lock arm at 2163 runs past 2121's ``if tmp_res is None: ... return``: its atom ``tmp_res is None`` is read
    from the rows of 2115's or 2119's select, so it names both (``reads``), and no one site (``read``)."""
    modules = _rg_modules(RG_TASKS, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    line = _rg_line(RG_TASKS, 'var_map[":newLockedBy"] = pid  # RG_ARM')
    junction = JunctionNode(
        name="m:rg",
        map_id="m",
        derived_from="v",
        subject="JediTaskSpec.lockedBy",
        owner=RG_OWNER,
        anchor=Anchor(package="pandaserver", file=RG_REL, line_start=line),
        branches=[
            Branch(
                outcome="runtime(pid)",
                line=line,
                path_condition=["not is_dry_run and jedi_task_id not in locked_tasks", "not (tmp_res is None)"],
            )
        ],
    )
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        guards, _parameters, _sets, _writes, _fields = heldfrom.guard_froms([junction], sites, trees, calls, record)
        progress.attach_condition_atoms([junction], modules, attributor, {}, guards)
    (atom,) = [one for one in junction.branches[0].condition_atoms if one.text == "tmp_res is None"]
    named = {_rg_line(RG_TASKS, needle) for needle in (RG_BODY_READ, RG_ELSE_READ)}
    assert (atom.read, atom.read_column) == ("", "")
    assert {int(one.site.rpartition("@")[2]) for one in atom.reads} == named
    assert [one.site for one in atom.reads] == sorted(one.site for one in atom.reads)
    assert {one.column for one in atom.reads} == {""}
    # The task packed at 2131 from the row fetched at 2120 is filled by either select's rows.
    (scout,) = [one for one in guards if one.name == "orig_task_spec" and "useScout" in one.test]
    filled = {
        int(value.name.rpartition("@")[2])
        for source in scout.sources
        for change in source.changes
        if change.kind == "row"
        for value in change.value
    }
    assert filled == named


def test_a_local_filled_by_a_fetch_after_two_reads_is_filled_by_each_read_s_text(tmp_path: Path) -> None:
    """``tmp_res`` at 2122's ``if tmp_res is None:`` is filled at 2120 from the rows of 2115's select or 2119's: the
    fill reads both runs' texts (:func:`fills.row_fills`, which the querier asks at run time), not the else's alone."""
    modules = _rg_modules(RG_TASKS, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    tree = next(module.tree for module in modules if module.rel_path == RG_REL)
    pathcond.attach_parents(tree)
    (func,) = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith("_read_task")]
    test = next(node for node in ast.walk(func) if isinstance(node, ast.If) and ast.unparse(node.test) == "tmp_res is None")
    read = next(one for one in ast.walk(test.test) if isinstance(one, ast.Name) and one.id == "tmp_res")
    with sql.across_calls(calls):
        held = fills.row_fills(calls, RG_REL, func, read)
    (fill,) = held.fills
    assert {one.run.call.lineno for one in fill.reads} == {
        _rg_line(RG_TASKS, needle) for needle in (RG_BODY_READ, RG_ELSE_READ)
    }


def test_a_packed_object_is_tied_only_by_the_binds_every_read_s_row_is_asked_by(tmp_path: Path) -> None:
    """The task packed at 2131 holds a row of 2115's select or of 2119's: both ask ``jediTaskID=:jediTaskID AND
    status=:statusInDB``, and only 2119's ``lockedBy=:newLockedBy`` -- so the object's jediTaskID and status are tied
    to those binds' values, and its lockedBy to none (it was ``pid``, from the else's select alone)."""
    modules = _rg_modules(RG_TASKS, tmp_path)
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    tables = [EntityNode(name="jedi_tasks", map_id="m", derived_from="v", spec_class="JediTaskSpec", tables=["JEDI_Tasks"])]
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id="m",
            derived_from="v",
            reach_graph=reach.graph(calls, "m", "v", _DatabaseLeaves()),
            entities=tables,
        )
        panda_objects.attach(fragment, modules, calls)
    (row,) = [one for one in fragment.reach_graph if one.owner.endswith("._read_task_with_unprocessed_inputs")]
    ties = {
        (binding.name.partition(".")[2], binding.path)
        for binding in row.bindings
        if binding.how == "alias" and binding.name.startswith("orig_task_spec@")
    }
    assert ties == {("jediTaskID", "jedi_task_id"), ("status", "task_status_map[]")}


RG_CONSUMERS_REL = "pandaserver/taskbuffer/db_proxy_mods/misc_standalone_module.py"
RG_JOB_REL = "pandaserver/taskbuffer/JobSpec.py"
RG_FILE_REL = "pandaserver/taskbuffer/FileSpec.py"

#: pin s's MiscStandaloneModule.getOriginalConsumers (misc_standalone_module.py 1761-1863), whole: 1821's ``if
#: inArchived:`` selects a job from ATLAS_PANDAARCH.jobsArchived, its else from ATLAS_PANDA.jobsArchived4, and 1825
#: fetches whichever; its parameters likewise from jobParamsTable_ARCH or jobParamsTable, looped over at 1846.  The
#: last function is not pin s's: Closer.check_sub_datasets_in_jobset's reading of a consumer's PandaID (closer.py
#: 68-88) cut to one function of the module, the call made on self.
RG_CONSUMERS = '''\
from pandaserver.taskbuffer.FileSpec import FileSpec
from pandaserver.taskbuffer.JobSpec import JobSpec


class MiscStandaloneModule(BaseModule):
    def getOriginalConsumers(self, jediTaskID: int, jobsetID: int, pandaID: int) -> list[Any]:
        comment = " /* DBProxy.getOriginalConsumers */"
        tmp_log = self.create_tagged_logger(comment, f"jediTaskID={jediTaskID} jobsetID={jobsetID} PandaID={pandaID}")
        tmp_log.debug("start")
        try:
            # sql to get sites where consumers are active
            sqlA = "SELECT computingSite FROM ATLAS_PANDA.jobsActive4 WHERE jediTaskID=:jediTaskID AND jobsetID=:jobsetID "
            sqlA += "UNION "
            sqlA += "SELECT computingSite FROM ATLAS_PANDA.jobsDefined4 WHERE jediTaskID=:jediTaskID AND jobsetID=:jobsetID "
            # sql to get original IDs
            sqlG = f"SELECT oldPandaID FROM {panda_config.schemaJEDI}.JEDI_Job_Retry_History "
            sqlG += "WHERE jediTaskID=:jediTaskID AND newPandaID=:jobsetID AND relationType=:relationType "
            # sql to check computingSite
            sqlC1 = "SELECT computingSite FROM ATLAS_PANDA.jobsArchived4 WHERE PandaID=:PandaID "
            sqlC2 = "SELECT computingSite FROM ATLAS_PANDAARCH.jobsArchived WHERE PandaID=:PandaID AND modificationTime>(CURRENT_DATE-30) "
            # sql to get job info
            sqlJ = f"SELECT {JobSpec.columnNames()} "
            sqlJ += "FROM {0} "
            sqlJ += "WHERE PandaID=:PandaID AND modificationTime>(CURRENT_DATE-30) "
            sqlF = f"SELECT {FileSpec.columnNames()} FROM ATLAS_PANDA.filesTable4 "
            sqlF += "WHERE PandaID=:PandaID "
            sqlP = "SELECT jobParameters FROM {0} WHERE PandaID=:PandaID "
            # get sites
            aSites = set()
            varMap: dict[str, Any] = dict()
            varMap[":jediTaskID"] = jediTaskID
            varMap[":jobsetID"] = jobsetID
            self.cur.execute(sqlA + comment, varMap)
            resA = self.cur.fetchall()
            for (computingSite,) in resA:
                aSites.add(computingSite)
            # get original IDs
            varMap = dict()
            varMap[":jediTaskID"] = jediTaskID
            varMap[":jobsetID"] = jobsetID
            varMap[":relationType"] = EventServiceUtils.relationTypeJS_Map
            self.cur.execute(sqlG + comment, varMap)
            resG = self.cur.fetchall()
            jobList = []
            for (pandaID,) in resG:
                # check computingSite
                varMap = dict()
                varMap[":PandaID"] = pandaID
                self.cur.execute(sqlC1 + comment, varMap)
                resC = self.cur.fetchone()
                if resC is None:
                    # try archived
                    self.cur.execute(sqlC2 + comment, varMap)
                    resC = self.cur.fetchone()
                    inArchived = True
                else:
                    inArchived = False
                # skip since it is not yet archived and thus is still active
                if resC is None:
                    continue
                (computingSite,) = resC
                # skip since there is an active consumer at the site
                if computingSite in aSites:
                    continue
                # get job
                if inArchived:
                    self.cur.execute(sqlJ.format("ATLAS_PANDAARCH.jobsArchived") + comment, varMap)
                else:
                    self.cur.execute(sqlJ.format("ATLAS_PANDA.jobsArchived4") + comment, varMap)
                resJ = self.cur.fetchone()
                if resJ is not None:
                    jobSpec = JobSpec()
                    jobSpec.pack(resJ)
                    # get files
                    self.cur.execute(sqlF + comment, varMap)
                    resFs = self.cur.fetchall()
                    if len(resFs) == 0:
                        continue
                    for resF in resFs:
                        fileSpec = FileSpec()
                        fileSpec.pack(resF)
                        jobSpec.addFile(fileSpec)
                    # get job params
                    if inArchived:
                        self.cur.execute(
                            sqlP.format("ATLAS_PANDAARCH.jobParamsTable_ARCH") + comment,
                            varMap,
                        )
                    else:
                        self.cur.execute(sqlP.format("ATLAS_PANDA.jobParamsTable") + comment, varMap)
                    for (clobJobP,) in self.cur:
                        if clobJobP is not None:
                            try:
                                jobSpec.jobParameters = clobJobP.read()
                            except AttributeError:
                                jobSpec.jobParameters = str(clobJobP)
                        break
                    # add
                    jobList.append(jobSpec)
                    aSites.add(computingSite)
            tmp_log.debug(f"got {len(jobList)} consumers")
            return jobList
        except Exception:
            # error
            self.dump_error_message(tmp_log)
            return []

    # update unmerged datasets to trigger merging

    def check_consumers(self, jediTaskID: int, jobsetID: int, pandaID: int) -> None:
        jobs = self.getOriginalConsumers(jediTaskID, jobsetID, pandaID)
        for job_spec in jobs:
            if job_spec.Files:
                self.last_consumer = job_spec.PandaID  # RG_PICK
'''

#: pin s's JobSpec.py 1-503 and FileSpec.py 1-192: the attributes, pack and columnNames the reads fill by.
RG_JOB_SPEC = '''\
"""
job specification

"""

import datetime
import json
import re
from typing import Any, Sequence

from pandacommon.pandautils.PandaUtils import naive_utcnow

from pandaserver.taskbuffer.FileSpec import FileSpec
from pandaserver.taskbuffer.spec_column import SpecColumn

reserveChangedState = False


class JobSpec(object):
    # attributes
    _attributes = (
        "PandaID",
        "jobDefinitionID",
        "schedulerID",
        "pilotID",
        "creationTime",
        "creationHost",
        "modificationTime",
        "modificationHost",
        "AtlasRelease",
        "transformation",
        "homepackage",
        "prodSeriesLabel",
        "prodSourceLabel",
        "prodUserID",
        "assignedPriority",
        "currentPriority",
        "attemptNr",
        "maxAttempt",
        "jobStatus",
        "jobName",
        "maxCpuCount",
        "maxCpuUnit",
        "maxDiskCount",
        "maxDiskUnit",
        "ipConnectivity",
        "minRamCount",
        "minRamUnit",
        "startTime",
        "endTime",
        "cpuConsumptionTime",
        "cpuConsumptionUnit",
        "commandToPilot",
        "transExitCode",
        "pilotErrorCode",
        "pilotErrorDiag",
        "exeErrorCode",
        "exeErrorDiag",
        "supErrorCode",
        "supErrorDiag",
        "ddmErrorCode",
        "ddmErrorDiag",
        "brokerageErrorCode",
        "brokerageErrorDiag",
        "jobDispatcherErrorCode",
        "jobDispatcherErrorDiag",
        "taskBufferErrorCode",
        "taskBufferErrorDiag",
        "computingSite",
        "computingElement",
        "jobParameters",
        "metadata",
        "prodDBlock",
        "dispatchDBlock",
        "destinationDBlock",
        "destinationSE",
        "nEvents",
        "grid",
        "cloud",
        "cpuConversion",
        "sourceSite",
        "destinationSite",
        "transferType",
        "taskID",
        "cmtConfig",
        "stateChangeTime",
        "prodDBUpdateTime",
        "lockedby",
        "relocationFlag",
        "jobExecutionID",
        "VO",
        "pilotTiming",
        "workingGroup",
        "processingType",
        "prodUserName",
        "nInputFiles",
        "countryGroup",
        "batchID",
        "parentID",
        "specialHandling",
        "jobsetID",
        "coreCount",
        "nInputDataFiles",
        "inputFileType",
        "inputFileProject",
        "inputFileBytes",
        "nOutputDataFiles",
        "outputFileBytes",
        "jobMetrics",
        "workQueue_ID",
        "jediTaskID",
        "jobSubStatus",
        "actualCoreCount",
        "reqID",
        "maxRSS",
        "maxVMEM",
        "maxSWAP",
        "maxPSS",
        "avgRSS",
        "avgVMEM",
        "avgSWAP",
        "avgPSS",
        "maxWalltime",
        "nucleus",
        "eventService",
        "failedAttempt",
        "hs06sec",
        "gshare",
        "hs06",
        "totRCHAR",
        "totWCHAR",
        "totRBYTES",
        "totWBYTES",
        "rateRCHAR",
        "rateWCHAR",
        "rateRBYTES",
        "rateWBYTES",
        "resource_type",
        "diskIO",
        "memory_leak",
        "memory_leak_x2",
        "container_name",
        "job_label",
        "gco2_regional",
        "gco2_global",
        "cpu_architecture_level",
        "outputFileType",
    )

    # Column types, taken from the Oracle schema of ATLAS_PANDA.JOBSACTIVE4 (panda-database
    # repo, schema/oracle). The columns are installed by __init__ via setattr, so a type
    # checker sees none of them without these declarations. They carry no value: this
    # class uses __slots__ built from an expression, and a value here would raise at
    # import time.
    #
    # SpecColumn is not decoration. __getattribute__ below substitutes the string "NULL"
    # for a column that is still None, so a read yields either the column type or that
    # sentinel -- which is what makes `spec.numberfiles + 1` a latent TypeError -- while a
    # write takes the column type or None. See spec_column.py.
    PandaID: SpecColumn[int]
    jobDefinitionID: SpecColumn[int]
    schedulerID: SpecColumn[str]
    pilotID: SpecColumn[str]
    creationTime: SpecColumn[datetime.datetime]
    creationHost: SpecColumn[str]
    modificationTime: SpecColumn[datetime.datetime]
    modificationHost: SpecColumn[str]
    AtlasRelease: SpecColumn[str]
    transformation: SpecColumn[str]
    homepackage: SpecColumn[str]
    prodSeriesLabel: SpecColumn[str]
    prodSourceLabel: SpecColumn[str]
    prodUserID: SpecColumn[str]
    assignedPriority: SpecColumn[int]
    currentPriority: SpecColumn[int]
    attemptNr: SpecColumn[int]
    maxAttempt: SpecColumn[int]
    jobStatus: SpecColumn[str]
    jobName: SpecColumn[str]
    maxCpuCount: SpecColumn[int]
    maxCpuUnit: SpecColumn[str]
    maxDiskCount: SpecColumn[int]
    maxDiskUnit: SpecColumn[str]
    ipConnectivity: SpecColumn[str]
    minRamCount: SpecColumn[int]
    minRamUnit: SpecColumn[str]
    startTime: SpecColumn[datetime.datetime]
    endTime: SpecColumn[datetime.datetime]
    cpuConsumptionTime: SpecColumn[int]
    cpuConsumptionUnit: SpecColumn[str]
    commandToPilot: SpecColumn[str]
    transExitCode: SpecColumn[str]
    pilotErrorCode: SpecColumn[int]
    pilotErrorDiag: SpecColumn[str]
    exeErrorCode: SpecColumn[int]
    exeErrorDiag: SpecColumn[str]
    supErrorCode: SpecColumn[int]
    supErrorDiag: SpecColumn[str]
    ddmErrorCode: SpecColumn[int]
    ddmErrorDiag: SpecColumn[str]
    brokerageErrorCode: SpecColumn[int]
    brokerageErrorDiag: SpecColumn[str]
    jobDispatcherErrorCode: SpecColumn[int]
    jobDispatcherErrorDiag: SpecColumn[str]
    taskBufferErrorCode: SpecColumn[int]
    taskBufferErrorDiag: SpecColumn[str]
    computingSite: SpecColumn[str]
    computingElement: SpecColumn[str]
    jobParameters: SpecColumn[str]
    # a CLOB on the way to and from the DB, but set_task_attribute() and the ES merge
    # bookkeeping keep a list in it while the job is in memory, so the read type is Any
    metadata: SpecColumn[Any]
    prodDBlock: SpecColumn[str]
    dispatchDBlock: SpecColumn[str]
    destinationDBlock: SpecColumn[str]
    destinationSE: SpecColumn[str]
    nEvents: SpecColumn[int]
    grid: SpecColumn[str]
    cloud: SpecColumn[str]
    cpuConversion: SpecColumn[float]
    sourceSite: SpecColumn[str]
    destinationSite: SpecColumn[str]
    transferType: SpecColumn[str]
    taskID: SpecColumn[int]
    cmtConfig: SpecColumn[str]
    stateChangeTime: SpecColumn[datetime.datetime]
    prodDBUpdateTime: SpecColumn[datetime.datetime]
    lockedby: SpecColumn[str]
    relocationFlag: SpecColumn[int]
    jobExecutionID: SpecColumn[int]
    VO: SpecColumn[str]
    pilotTiming: SpecColumn[str]
    workingGroup: SpecColumn[str]
    processingType: SpecColumn[str]
    prodUserName: SpecColumn[str]
    nInputFiles: SpecColumn[int]
    countryGroup: SpecColumn[str]
    batchID: SpecColumn[str]
    parentID: SpecColumn[int]
    specialHandling: SpecColumn[str]
    jobsetID: SpecColumn[int]
    coreCount: SpecColumn[int]
    nInputDataFiles: SpecColumn[int]
    inputFileType: SpecColumn[str]
    inputFileProject: SpecColumn[str]
    inputFileBytes: SpecColumn[int]
    nOutputDataFiles: SpecColumn[int]
    outputFileBytes: SpecColumn[int]
    jobMetrics: SpecColumn[str]
    workQueue_ID: SpecColumn[int]
    jediTaskID: SpecColumn[int]
    jobSubStatus: SpecColumn[str]
    actualCoreCount: SpecColumn[int]
    reqID: SpecColumn[int]
    maxRSS: SpecColumn[int]
    maxVMEM: SpecColumn[int]
    maxSWAP: SpecColumn[int]
    maxPSS: SpecColumn[int]
    avgRSS: SpecColumn[int]
    avgVMEM: SpecColumn[int]
    avgSWAP: SpecColumn[int]
    avgPSS: SpecColumn[int]
    maxWalltime: SpecColumn[int]
    nucleus: SpecColumn[str]
    eventService: SpecColumn[int]
    failedAttempt: SpecColumn[int]
    hs06sec: SpecColumn[int]
    gshare: SpecColumn[str]
    hs06: SpecColumn[int]
    totRCHAR: SpecColumn[int]
    totWCHAR: SpecColumn[int]
    totRBYTES: SpecColumn[int]
    totWBYTES: SpecColumn[int]
    rateRCHAR: SpecColumn[int]
    rateWCHAR: SpecColumn[int]
    rateRBYTES: SpecColumn[int]
    rateWBYTES: SpecColumn[int]
    resource_type: SpecColumn[str]
    diskIO: SpecColumn[int]
    memory_leak: SpecColumn[int]
    memory_leak_x2: SpecColumn[float]
    container_name: SpecColumn[str]
    job_label: SpecColumn[str]
    gco2_regional: SpecColumn[float]
    gco2_global: SpecColumn[float]
    cpu_architecture_level: SpecColumn[str]
    outputFileType: SpecColumn[str]
    # the file list this spec carries. Declared here rather than only in __slots__
    # below, since __slots__ is built from an expression and type checkers cannot
    # see the names it adds
    Files: list[FileSpec]
    # slots
    __slots__ = _attributes + ("Files", "_changedAttrs", "_reserveChangedState")
    # attributes which have 0 by default
    _zeroAttrs = (
        "assignedPriority",
        "currentPriority",
        "attemptNr",
        "maxAttempt",
        "maxCpuCount",
        "maxDiskCount",
        "minRamCount",
        "cpuConsumptionTime",
        "pilotErrorCode",
        "exeErrorCode",
        "supErrorCode",
        "ddmErrorCode",
        "brokerageErrorCode",
        "jobDispatcherErrorCode",
        "taskBufferErrorCode",
        "nEvents",
        "relocationFlag",
        "jobExecutionID",
        "nOutputDataFiles",
        "outputFileBytes",
    )
    # attribute to be suppressed. They are in another table
    _suppAttrs = ("jobParameters", "metadata")
    # mapping between sequence and attr
    _seqAttrMap = {"PandaID": "ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ.nextval"}
    # limit length
    _limitLength = {
        "ddmErrorDiag": 500,
        "taskBufferErrorDiag": 300,
        "jobDispatcherErrorDiag": 250,
        "brokerageErrorDiag": 250,
        "pilotErrorDiag": 500,
        "exeErrorDiag": 500,
        "jobSubStatus": 80,
        "supErrorDiag": 250,
        "commandToPilot": 250,
        "inputFileType": 32,
        "outputFileType": 32,
        "grid": 50,
        "sourceSite": 36,
        "destinationSite": 36,
    }
    # tag for special handling
    _tagForSH = {
        "altStgOut": "ao",
        "acceptPartial": "ap",
        "allOkEvents": "at",
        "buildJob": "bj",
        "notDiscardEvents": "de",
        "decAttOnFailedES": "df",
        "debugMode": "dm",
        "dynamicNumEvents": "dy",
        "encJobParams": "ej",
        "fakeJobToIgnore": "fake",
        "homeCloud": "hc",
        "hpoWorkflow": "ho",
        "inFilePosEvtNum": "if",
        "inputPrestaging": "ip",
        "lumiBlock": "lb",
        "noLoopingCheck": "lc",
        "mergeAtOs": "mo",
        "noExecStrCnv": "nc",
        "onSiteMerging": "om",
        "pushStatusChanges": "pc",
        "pushJob": "pj",
        "pmergeJob": "pm",
        "putLogToOS": "po",
        "registerEsFiles": "re",
        "retryRam": "rr",
        "resurrectConsumers": "rs",
        "requestType": "rt",
        "jobCloning": "sc",
        "scoutJob": "sj",
        "taskQueuedTime": "tq",
        "usePrefetcher": "up",
        "useSecrets": "us",
        "useZipToPin": "uz",
        "writeInputToFile": "wf",
    }

    # constructor
    def __init__(self) -> None:
        # install attributes
        for attr in self._attributes:
            object.__setattr__(self, attr, None)
        # files list
        object.__setattr__(self, "Files", [])
        # map of changed attributes
        object.__setattr__(self, "_changedAttrs", {})
        # reserve changed state at instance level
        object.__setattr__(self, "_reserveChangedState", False)

    # override __getattribute__ for SQL
    def __getattribute__(self, name: str) -> Any:
        ret = object.__getattribute__(self, name)
        if ret is None:
            return "NULL"
        return ret

    # override __setattr__ to collect the changed attributes
    def __setattr__(self, name: str, value: Any) -> None:
        oldVal = getattr(self, name)
        object.__setattr__(self, name, value)
        newVal = getattr(self, name)
        if name == "jobStatus":
            if oldVal != newVal:
                self.stateChangeTime = naive_utcnow()
        # files keep their own PandaID, so a new one is pushed to them and recorded there as a
        # change. A file is expected to belong to one job only: after copy.copy(job), which
        # shares the Files list, replace Files before changing PandaID, or the original job's
        # files change too
        elif name == "PandaID":
            for file_spec in self.Files:
                file_spec.PandaID = value
        # collect changed attributes
        if oldVal != newVal and name not in self._suppAttrs:
            self._changedAttrs[name] = value

    # reset changed attribute list
    def resetChangedList(self) -> None:
        object.__setattr__(self, "_changedAttrs", {})

    # add File to files list
    def addFile(self, file: FileSpec) -> None:
        # give the file this job's PandaID. The raw value is used so that an unset one stays None
        file.set_panda_id_unchanged(object.__getattribute__(self, "PandaID"))
        # append
        self.Files.append(file)

    # pack tuple into JobSpec
    def pack(self, values: Sequence[Any]) -> None:
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    # return a tuple of values
    def values(self) -> tuple[Any, ...]:
        ret = []
        for attr in self._attributes:
            val = getattr(self, attr)
            ret.append(val)
        return tuple(ret)

    # return map of values
    def valuesMap(self, useSeq: bool = False, onlyChanged: bool = False) -> dict[str, Any]:
        ret = {}
        for attr in self._attributes:
            if useSeq and attr in self._seqAttrMap:
                continue
            if onlyChanged:
                if attr not in self._changedAttrs:
                    continue
            val = getattr(self, attr)
            if val == "NULL":
                if attr in self._zeroAttrs:
                    val = 0
                else:
                    val = None
            # jobParameters/metadata go to another table
            if attr in self._suppAttrs:
                val = None
            # truncate too long values
            if attr in self._limitLength:
                if val is not None:
                    val = val[: self._limitLength[attr]]
            ret[f":{attr}"] = val
        return ret

    # return state values to be pickled
    def __getstate__(self) -> list[Any]:
        state = []
        for attr in self._attributes:
            val = getattr(self, attr)
            state.append(val)
        if reserveChangedState or self._reserveChangedState:
            state.append(self._changedAttrs)
        # append File info
        state.append(self.Files)
        return state

    # restore state from the unpickled state values
    def __setstate__(self, state: list[Any]) -> None:
        for i in range(len(self._attributes)):
            # schema evolution is supported only when adding attributes
            if i + 1 < len(state):
                object.__setattr__(self, self._attributes[i], state[i])
            else:
                object.__setattr__(self, self._attributes[i], "NULL")
        object.__setattr__(self, "Files", state[-1])
        if not hasattr(self, "_reserveChangedState"):
            object.__setattr__(self, "_reserveChangedState", False)
        if reserveChangedState or self._reserveChangedState:
            object.__setattr__(self, "_changedAttrs", state[-2])
        else:
            object.__setattr__(self, "_changedAttrs", {})

    # return column names for INSERT or full SELECT
    @classmethod
    def columnNames(cls) -> str:
        ret = ""
        for attr in cls._attributes:
            if ret != "":
                ret += ","
            ret += attr
        return ret

    # return expression of values for INSERT
'''
RG_FILE_SPEC = '''\
"""
file specification

"""

from typing import Any, Sequence

from pandaserver.taskbuffer.spec_column import SpecColumn

reserveChangedState = False


class FileSpec(object):
    # attributes
    _attributes = (
        "row_ID",
        "PandaID",
        "GUID",
        "lfn",
        "type",
        "dataset",
        "status",
        "prodDBlock",
        "prodDBlockToken",
        "dispatchDBlock",
        "dispatchDBlockToken",
        "destinationDBlock",
        "destinationDBlockToken",
        "destinationSE",
        "fsize",
        "md5sum",
        "checksum",
        "scope",
        "jediTaskID",
        "datasetID",
        "fileID",
        "attemptNr",
    )

    # Column types, taken from the Oracle schema of ATLAS_PANDA.FILESTABLE4 (panda-database
    # repo, schema/oracle). The columns are installed by __init__ via setattr, so a type
    # checker sees none of them without these declarations. They carry no value: this
    # class uses __slots__ built from an expression, and a value here would raise at
    # import time.
    #
    # SpecColumn is not decoration. __getattribute__ below substitutes the string "NULL"
    # for a column that is still None, so a read yields either the column type or that
    # sentinel -- which is what makes `spec.numberfiles + 1` a latent TypeError -- while a
    # write takes the column type or None. See spec_column.py.
    row_ID: SpecColumn[int]
    PandaID: SpecColumn[int]
    GUID: SpecColumn[str]
    lfn: SpecColumn[str]
    type: SpecColumn[str]
    dataset: SpecColumn[str]
    status: SpecColumn[str]
    prodDBlock: SpecColumn[str]
    prodDBlockToken: SpecColumn[str]
    dispatchDBlock: SpecColumn[str]
    dispatchDBlockToken: SpecColumn[str]
    destinationDBlock: SpecColumn[str]
    destinationDBlockToken: SpecColumn[str]
    destinationSE: SpecColumn[str]
    fsize: SpecColumn[int]
    md5sum: SpecColumn[str]
    checksum: SpecColumn[str]
    scope: SpecColumn[str]
    jediTaskID: SpecColumn[int]
    datasetID: SpecColumn[int]
    fileID: SpecColumn[int]
    attemptNr: SpecColumn[int]
    # slots
    __slots__ = _attributes + (
        "_changedAttrs",
        "_reserveChangedState",
    )
    # attributes which have 0 by default
    _zeroAttrs = ("fsize",)
    # mapping between sequence and attr
    _seqAttrMap = {"row_ID": "ATLAS_PANDA.FILESTABLE4_ROW_ID_SEQ.nextval"}

    # constructor
    def __init__(self) -> None:
        # install attributes
        for attr in self._attributes:
            object.__setattr__(self, attr, None)
        # map of changed attributes
        object.__setattr__(self, "_changedAttrs", {})
        # reserve changed state at instance level
        object.__setattr__(self, "_reserveChangedState", False)

    # override __getattribute__ for SQL
    def __getattribute__(self, name: str) -> Any:
        ret = object.__getattribute__(self, name)
        if ret is None:
            return "NULL"
        return ret

    # override __setattr__ to collect the changed attributes
    def __setattr__(self, name: str, value: Any) -> None:
        oldVal = getattr(self, name)
        object.__setattr__(self, name, value)
        newVal = getattr(self, name)
        # collect changed attributes
        if oldVal != newVal:
            self._changedAttrs[name] = value

    # take the PandaID of the job this file is added to, without recording it as a change.
    # JobSpec.addFile calls this; later changes of the job's PandaID reach the file through
    # JobSpec.__setattr__ and are recorded like any other column
    def set_panda_id_unchanged(self, panda_id: int | None) -> None:
        object.__setattr__(self, "PandaID", panda_id)
        self._changedAttrs.pop("PandaID", None)

    # reset changed attribute list
    def resetChangedList(self) -> None:
        object.__setattr__(self, "_changedAttrs", {})

    # return a tuple of values
    def values(self) -> tuple[Any, ...]:
        ret = []
        for attr in self._attributes:
            val = getattr(self, attr)
            ret.append(val)
        return tuple(ret)

    # return map of values
    def valuesMap(self, useSeq: bool = False, onlyChanged: bool = False) -> dict[str, Any]:
        ret = {}
        for attr in self._attributes:
            if useSeq and attr in self._seqAttrMap:
                continue
            if onlyChanged and attr not in self._changedAttrs:
                continue
            val = getattr(self, attr)
            if val == "NULL":
                if attr in self._zeroAttrs:
                    val = 0
                else:
                    val = None
            ret[f":{attr}"] = val
        return ret

    # pack tuple into FileSpec
    def pack(self, values: Sequence[Any]) -> None:
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    # return state values to be pickled
    def __getstate__(self) -> list[Any]:
        state = []
        for attr in self._attributes:
            val = getattr(self, attr)
            state.append(val)
        if reserveChangedState or self._reserveChangedState:
            state.append(self._changedAttrs)
        # the last entry once carried the owner JobSpec. It stays as a None placeholder so that
        # the layout matches what panda-client sends and what older versions read
        state.append(None)
        return state

    # restore state from the unpickled state values
    def __setstate__(self, state: list[Any]) -> None:
        for i in range(len(self._attributes)):
            if i + 1 < len(state):
                object.__setattr__(self, self._attributes[i], state[i])
            else:
                object.__setattr__(self, self._attributes[i], "NULL")
        # state[-1] is the placeholder where the owner JobSpec used to be. It is ignored, even
        # when a state from an older version still carries a JobSpec there
        if not hasattr(self, "_reserveChangedState"):
            object.__setattr__(self, "_reserveChangedState", False)
        if reserveChangedState or self._reserveChangedState:
            object.__setattr__(self, "_changedAttrs", state[-2])
        else:
            object.__setattr__(self, "_changedAttrs", {})

    # return column names for INSERT
    @classmethod
    def columnNames(cls, withMod: bool = False) -> str:
        ret = ""
        for attr in cls._attributes:
            if ret != "":
                ret += ","
            ret += attr
        # add modificationTime
        if withMod:
            ret += ",modificationTime"
        return ret

'''

#: The columns the two archives' rows are read by here (the build's schema has both tables).
RG_SCHEMA = {
    "jobsarchived": frozenset({"pandaid", "jobsetid", "jeditaskid"}),
    "jobsarchived4": frozenset({"pandaid", "jobsetid", "jeditaskid"}),
    "jobparamstable": frozenset({"pandaid", "jobparameters"}),
    "jobparamstable_arch": frozenset({"pandaid", "jobparameters"}),
}


def _rg_consumers(tmp_path: Path, junctions: list[JunctionNode]):
    modules = []
    for rel, source in ((RG_JOB_REL, RG_JOB_SPEC), (RG_FILE_REL, RG_FILE_SPEC), (RG_CONSUMERS_REL, RG_CONSUMERS)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=source, blob_sha=blob_sha(source))
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    with sql.across_calls(calls), sqltext.with_schema(RG_SCHEMA, {}, {}):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        guards, _parameters, _sets, writes, _fields = heldfrom.guard_froms(junctions, sites, trees, calls, record)
        progress.attach_condition_atoms(junctions, modules, attributor, {}, guards)
    return writes


def _rg_arm(subject: str, owner: str, needle: str, outcome: str, condition: list[str]) -> JunctionNode:
    line = _rg_line(RG_CONSUMERS, needle)
    return JunctionNode(
        name=f"m:{needle}",
        map_id="m",
        derived_from="v",
        subject=subject,
        owner=f"{RG_CONSUMERS_REL}::{owner}",
        anchor=Anchor(package="pandaserver", file=RG_CONSUMERS_REL, line_start=line),
        branches=[Branch(outcome=outcome, line=line, path_condition=condition)],
    )


def test_an_atom_read_from_two_archives_names_each_site_with_its_own_column(tmp_path: Path) -> None:
    """1849's ``jobSpec.jobParameters = clobJobP.read()`` runs under ``clobJobP is not None``, clobJobP a row of
    jobParamsTable_ARCH's select (1840) or jobParamsTable's (1845): one atom naming both sites, each by its own column
    -- they spell the column in two tables -- where one column alone dropped it."""
    arm = _rg_arm(
        "JobSpec.jobParameters",
        "getOriginalConsumers",
        "jobSpec.jobParameters = clobJobP.read()",
        "runtime(clobJobP.read())",
        ["resJ is not None", "clobJobP is not None"],
    )
    _rg_consumers(tmp_path, [arm])
    (atom,) = [one for one in arm.branches[0].condition_atoms if one.text == "clobJobP is not None"]
    assert (atom.read, atom.read_column) == ("", "")
    assert [one.column for one in atom.reads] == ["jobparamstable_arch.jobparameters", "jobparamstable.jobparameters"]
    (row,) = [one for one in arm.branches[0].condition_atoms if one.text == "resJ is not None"]
    assert len(row.reads) == 2 and {one.column for one in row.reads} == {""}


def test_a_field_of_an_object_packed_from_either_archive_is_each_archive_s_column(tmp_path: Path) -> None:
    """``job_spec.PandaID`` of a job getOriginalConsumers packed at 1827 from 1825's fetch: the rows of the ARCH
    select (1822) or of jobsArchived4's (1824), so the value is either table's pandaid -- where the fill of one
    statement's rows alone was read (jobsarchived4's), and two fills none."""
    arm = _rg_arm(
        "MiscStandaloneModule.last_consumer",
        "check_consumers",
        "self.last_consumer = job_spec.PandaID  # RG_PICK",
        "runtime(job_spec.PandaID)",
        ["job_spec.Files"],
    )
    writes = _rg_consumers(tmp_path, [arm])
    (picked,) = [one for one in writes if one.expression == "job_spec.PandaID"]
    assert sorted(source.column for source in picked.sources) == ["jobsarchived.pandaid", "jobsarchived4.pandaid"]
