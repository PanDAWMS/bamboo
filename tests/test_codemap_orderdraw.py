"""BB-5: the random draws that decide the order of a container a function builds (``panda/orderdraw.py``).

The fixture is pin s's ``TaskComplexModule._make_dicts_tasks_datasets_with_unprocessed_inputs`` as written there
(task_complex_module.py 1902-2043), with the imports it reads: it builds ``jedi_task_id_list`` one task per group in
turn -- the groups shuffled (2010), the express group's tasks first where ``random.randint`` says so (2024), a group's
tasks in the order a shuffle drew (2001) -- and returns it to getTasksToBeProcessed_JEDI.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import LoopTarget, MapFragment, OrderDraw, SourceModule
from bamboo.codemap.panda import attribution, heldfrom, orderdraw, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite

BB5_REL = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
BB5_MAKE = '''\
import random
from typing import Any


class TaskComplexModule(BaseModule):
    def _make_dicts_tasks_datasets_with_unprocessed_inputs(
        self,
        res_list: list[tuple[Any, ...]],
        tmp_log: LogWrapper,
        work_queue: WorkQueue | None,
        is_peeking: bool,
        super_high_prio_task_ratio: int,
        set_group_by_attr: bool,
    ) -> tuple[dict[int, list[Any]], dict[int, str], list[int], dict[int, int], dict[int, Any], dict[int, str]] | int:
        """
        Make dictionaries for tasks and datasets with unprocessed inputs

        :param res_list: List of tasks and datasets with unprocessed inputs.
        :param tmp_log: Logger object.
        :param work_queue: Work queue object.
        :param is_peeking: Whether to peek at the highest priority among waiting tasks without any interventions.
        :param super_high_prio_task_ratio: Ratio for superhigh priority tasks.
        :param set_group_by_attr: Whether to aggregate tasks by an attribute.
        :return: The highest priority in peeking mode, otherwise various dictionaries of tasks and datasets for later processing.
        """
        # make return
        task_dataset_map: dict[int, list[Any]] = {}
        task_status_map = {}
        jedi_task_id_list = []
        task_user_prio_map: dict[str, Any] = {}
        task_prio_map = {}
        task_with_jumbo_map = {}
        task_group_by_attr_map = {}
        express_attr = "express_group_by"
        task_merge_map: dict[str, Any] = {}
        for (
            jedi_task_id,
            dataset_id,
            current_priority,
            n_files_unprocessed,
            dataset_type,
            task_status,
            group_by_name,
            total_input_files,
            total_input_events,
            n_files_waiting,
            use_jumbo,
        ) in res_list:
            tmp_log.debug(
                "jediTaskID={0} datasetID={1} tmpNumFiles={2} type={3} prio={4} useJumbo={5} nFilesWaiting={6}".format(
                    jedi_task_id, dataset_id, n_files_unprocessed, dataset_type, current_priority, use_jumbo, n_files_waiting
                )
            )

            # return the max priority for peeking mode
            if is_peeking:
                # the priority comes off an untyped row, and this is the peeking overload's answer
                max_priority: int = current_priority
                return max_priority
            # make task-status mapping
            task_status_map[jedi_task_id] = task_status
            # make task-useJumbo mapping
            task_with_jumbo_map[jedi_task_id] = use_jumbo
            # make task and group-by attribute mapping
            task_group_by_attr_map[jedi_task_id] = group_by_name
            # make task-dataset mapping
            if jedi_task_id not in task_dataset_map:
                task_dataset_map[jedi_task_id] = []
            data = (dataset_id, n_files_unprocessed, dataset_type, total_input_files, total_input_events, n_files_waiting, use_jumbo)
            if dataset_type in JediDatasetSpec.getMergeProcessTypes():
                task_dataset_map[jedi_task_id].insert(0, data)
            else:
                task_dataset_map[jedi_task_id].append(data)
            # overwrite group-by name to be a single value if WQ has a share
            if work_queue is not None and work_queue.queue_share is not None and not set_group_by_attr:
                group_by_name = ""
            elif current_priority >= JobUtils.priorityTasksToJumpOver:
                # use a special value to collect superhigh prio tasks into one group
                group_by_name = express_attr
            # increase priority so that scouts do not wait behind the bulk
            if task_status in ["scouting"]:
                current_priority += 1
            # make task-prio mapping
            task_prio_map[jedi_task_id] = current_priority
            if group_by_name not in task_user_prio_map:
                task_user_prio_map[group_by_name] = {}
            if current_priority not in task_user_prio_map[group_by_name]:
                task_user_prio_map[group_by_name][current_priority] = []
            if jedi_task_id not in task_user_prio_map[group_by_name][current_priority]:
                task_user_prio_map[group_by_name][current_priority].append(jedi_task_id)
            task_merge_map.setdefault(jedi_task_id, True)
            if dataset_type not in JediDatasetSpec.getMergeProcessTypes():
                task_merge_map[jedi_task_id] = False
        # sort tasks by priority per group
        sorted_tasks_per_group: dict[str, Any] = {}
        for group_by_name in task_user_prio_map.keys():
            # use high priority tasks first
            priority_list = sorted(task_user_prio_map[group_by_name].keys())
            priority_list.reverse()
            for current_priority in priority_list:
                tmp_merge_tasks = []
                sorted_tasks_per_group.setdefault(group_by_name, [])
                # randomize superhigh prio tasks to avoid that multiple threads try to get the same tasks
                if group_by_name == express_attr:
                    random.shuffle(task_user_prio_map[group_by_name][current_priority])
                for jedi_task_id in task_user_prio_map[group_by_name][current_priority]:
                    if task_merge_map[jedi_task_id]:
                        tmp_merge_tasks.append(jedi_task_id)
                    else:
                        sorted_tasks_per_group[group_by_name].append(jedi_task_id)
                sorted_tasks_per_group[group_by_name] = tmp_merge_tasks + sorted_tasks_per_group[group_by_name]
        # shuffle tasks to avoid too many tasks coming from a few groups
        group_by_name_list = list(sorted_tasks_per_group.keys())
        random.shuffle(group_by_name_list)
        tmp_log.debug(f"{len(group_by_name_list)} groupBy values for {len(task_dataset_map)} tasks")
        if express_attr in sorted_tasks_per_group:
            use_super_high = True
        else:
            use_super_high = False
        n_pick_up = 10
        while group_by_name_list:
            # pickup one task from each group
            for group_by_name in group_by_name_list:
                if not sorted_tasks_per_group[group_by_name]:
                    group_by_name_list.remove(group_by_name)
                else:
                    # add high prio tasks first
                    if use_super_high and express_attr in sorted_tasks_per_group and random.randint(1, 100) <= super_high_prio_task_ratio:
                        tmp_group_by_attr_list = [express_attr]
                    else:
                        tmp_group_by_attr_list = []
                    # add normal tasks
                    tmp_group_by_attr_list.append(group_by_name)
                    for tmp_group_by_attr in tmp_group_by_attr_list:
                        for _ in range(n_pick_up):
                            if len(sorted_tasks_per_group[tmp_group_by_attr]) > 0:
                                jedi_task_id = sorted_tasks_per_group[tmp_group_by_attr].pop(0)
                                jedi_task_id_list.append(jedi_task_id)
                                # add next task if contains only unmerged inputs
                                if not task_merge_map[jedi_task_id]:
                                    break
                            else:
                                break
        if is_peeking:
            # only reached with an empty res_list, which the caller answers before calling
            return 0
        return task_dataset_map, task_status_map, jedi_task_id_list, task_prio_map, task_with_jumbo_map, task_group_by_attr_map
'''
BB5_SHUFFLE_GROUPS = "random.shuffle(group_by_name_list)"
BB5_SHUFFLE_EXPRESS = "random.shuffle(task_user_prio_map[group_by_name][current_priority])"
BB5_RANDINT = "random.randint(1, 100) <= super_high_prio_task_ratio"
BB5_PICK = "for group_by_name in group_by_name_list:"
BB5_POP = "jedi_task_id = sorted_tasks_per_group[tmp_group_by_attr].pop(0)"
BB5_SORTED_PUT = "sorted_tasks_per_group[group_by_name].append(jedi_task_id)"


class _Module:
    def __init__(self, text: str) -> None:
        self.rel_path = BB5_REL
        self.tree = ast.parse(text)
        pathcond.attach_parents(self.tree)


def _bb5_line(text: str, needle: str) -> int:
    (found,) = [number for number, line in enumerate(text.splitlines(), 1) if needle in line]
    return found


def _bb5_draws(text: str) -> dict[tuple[str, int], list[str]]:
    fragment = MapFragment(map_id="m", derived_from="v")
    orderdraw.attach(fragment, [_Module(text)])
    found: dict[tuple[str, int], list[str]] = {}
    for one in fragment.order_draws:
        assert isinstance(one, OrderDraw)
        assert one.owner == f"{BB5_REL}::_make_dicts_tasks_datasets_with_unprocessed_inputs"
        found[(one.name, one.line)] = one.draws
    return found


def test_the_task_list_s_order_is_drawn_by_the_groups_shuffle_the_express_draw_and_the_express_shuffle() -> None:
    """jedi_task_id_list (1925) is put into at 2034 inside the loop over group_by_name_list (shuffled at 2010), over a
    list bound under 2024's random.randint test, with a task popped from a group's list -- filled in the loop over a
    priority's tasks, shuffled at 2001 for the express group.  The groups' list has its own shuffle; the list of the
    attributes to pick from, bound anew in each turn of the group loop, takes the draw of its binding's test alone."""
    text = BB5_MAKE
    found = _bb5_draws(text)
    made = _bb5_line(text, "jedi_task_id_list = []")
    shuffled_groups = _bb5_line(text, BB5_SHUFFLE_GROUPS)
    shuffled_express = _bb5_line(text, BB5_SHUFFLE_EXPRESS)
    drawn = _bb5_line(text, BB5_RANDINT)
    assert found[("jedi_task_id_list", made)] == [
        f"{shuffled_express} random.shuffle",
        f"{shuffled_groups} random.shuffle",
        f"{drawn} random.randint",
    ]
    assert found[("group_by_name_list", _bb5_line(text, "group_by_name_list = list("))] == [f"{shuffled_groups} random.shuffle"]
    attrs = [key for key in found if key[0] == "tmp_group_by_attr_list"]
    assert attrs and all(found[key] == [f"{drawn} random.randint"] for key in attrs), {key: found[key] for key in attrs}
    assert {name for name, _line in found} == {
        "jedi_task_id_list",
        "group_by_name_list",
        "tmp_group_by_attr_list",
        "tmp_merge_tasks",
    }


def test_a_name_bound_to_no_container_under_a_draw_has_no_order() -> None:
    """A flag bound under 2024's random.randint test is drawn, but holds no items to order: no record."""
    changed = BB5_MAKE.replace(
        "tmp_group_by_attr_list = [express_attr]",
        "tmp_group_by_attr_list = [express_attr]\n                        picked_express = True",
        1,
    )
    assert changed != BB5_MAKE
    found = _bb5_draws(changed)
    assert "picked_express" not in {name for name, _line in found}


@pytest.mark.parametrize(
    ("label", "old", "new", "gone"),
    [
        # The groups sorted in place: by value, no draw.
        ("sorted", BB5_SHUFFLE_GROUPS, "group_by_name_list.sort()", "groups"),
        # The groups walked in sorted order.
        ("walked sorted", BB5_PICK, "for group_by_name in sorted(group_by_name_list):", "groups"),
        # The express pick decided by no draw.
        ("no draw", BB5_RANDINT, "super_high_prio_task_ratio > 0", "randint"),
        # The task put not taken from a group's list by position.
        ("not popped", BB5_POP, "jedi_task_id = tmp_group_by_attr", "express"),
        # A group's tasks all go to the merge list first, which 2007 puts before the group's list: the express
        # shuffle reaches the task list through that concatenation alone.
        ("concatenated", BB5_SORTED_PUT, "tmp_merge_tasks.append(jedi_task_id)", ""),
    ],
    ids=["sorted", "walked-sorted", "no-draw", "not-popped", "concatenated"],
)
def test_a_draw_is_the_order_s_only_where_the_order_comes_from_it(label: str, old: str, new: str, gone: str) -> None:
    """Each change takes the one draw away from the task list's order and leaves the others."""
    changed = BB5_MAKE.replace(old, new, 1)
    assert changed != BB5_MAKE, label
    found = _bb5_draws(changed)
    lines = {
        "groups": _bb5_line(BB5_MAKE, BB5_SHUFFLE_GROUPS),
        "express": _bb5_line(BB5_MAKE, BB5_SHUFFLE_EXPRESS),
        "randint": _bb5_line(BB5_MAKE, BB5_RANDINT),
    }
    draws = found[("jedi_task_id_list", _bb5_line(changed, "jedi_task_id_list = []"))]
    left = {name for name, line in lines.items() if any(one.startswith(f"{line} ") for one in draws)}
    assert left == set(lines) - {gone}, (label, draws)


#: getTasksToBeProcessed_JEDI as pin s writes it -- its signature (3159-3183), comment (3213), try (3247), and its
#: call of _make_dicts with the loop over the list it returns (3280-3300) --, put after BB5_MAKE in the class.
BB5_CALLER = '''\
    def getTasksToBeProcessed_JEDI(
        self,
        pid: str | None,
        vo: str | None,
        workQueue: WorkQueue | None,
        prodSourceLabel: str | None,
        cloudName: str | None,
        nTasks: int = 50,
        nFiles: int = 100,
        isPeeking: bool = False,
        simTasks: list[int] | None = None,
        minPriority: int | None = None,
        maxNumJobs: int | None = None,
        typicalNumFilesMap: dict[str, int] | None = None,
        fullSimulation: bool | None = False,
        simDatasets: list[int] | None = None,
        mergeUnThrottled: bool | None = None,
        readMinFiles: bool = False,
        numNewTaskWithJumbo: int = 0,
        resource_name: str | None = None,
        ignore_lock: bool = False,
        target_tasks: list[int] | None = None,
        is_dry_run: bool = False,
        excluded_sites: list[str] | None = None,
    ) -> list[tuple[int, list[tuple[JediTaskSpec, str, InputChunk]]]] | int | None:
        comment = " /* JediDBProxy.getTasksToBeProcessed_JEDI */"
        try:

            # make dictionaries with tasks and datasets
            if isPeeking:
                return self._make_dicts_tasks_datasets_with_unprocessed_inputs(
                    res_list, tmp_log, workQueue, True, super_high_prio_task_ratio, set_group_by_attr
                )

            task_dataset_map, task_status_map, jedi_task_id_list, task_prio_map, task_with_jumbo_map, task_group_by_attr_map = (
                self._make_dicts_tasks_datasets_with_unprocessed_inputs(res_list, tmp_log, workQueue, False, super_high_prio_task_ratio, set_group_by_attr)
            )

            # loop over all tasks to make return
            i_tasks = 0
            locked_tasks_list: list[Any] = []
            locked_tasks_by_another_list: list[Any] = []
            memory_exceed = False
            return_map: dict[int, list[tuple[JediTaskSpec, str, InputChunk]]] = {}
            for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):
                # process only merging if enough jobs are already generated
                dataset_with_fake_co_jumbo = set()
                contain_merging = False
        except Exception:
            raise
'''
BB5_LOOP = "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):"


def _bb5_loops(text: str, rel: str, tmp_path: Path, needles: list[str]) -> list[list[str]]:
    """The draws read for the loops on the lines holding *needles* (LoopTarget.order_draws), with the map's own value
    reader and calls over the one module *text* at *rel*."""
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=text, blob_sha=blob_sha(text))]
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"})
    assert calls is not None
    loops = []
    for needle in needles:
        line = _bb5_line(text, needle)
        (statement,) = [one for one in ast.walk(parsed[1]) if isinstance(one, ast.For) and one.lineno == line]
        loops.append(LoopTarget(owner=f"{rel}::f", line=line, iter=ast.unparse(statement.iter), targets=[]))
    fragment = MapFragment(map_id="m", derived_from="v", loop_targets=loops)
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        values = heldfrom.value_reader([], sites, trees, calls, record)
        orderdraw.attach(fragment, modules, values, calls)
    return [one.order_draws for one in fragment.loop_targets]


def _bb5_loop(text: str, tmp_path: Path) -> list[str]:
    """The draws read for the caller's loop over the returned list (LoopTarget.order_draws)."""
    return _bb5_loops(text, BB5_REL, tmp_path, ["for tmpIdxTask, jediTaskID in enumerate("])[0]


def test_a_loop_over_the_list_a_call_returns_is_told_the_list_s_draws(tmp_path: Path) -> None:
    """getTasksToBeProcessed_JEDI walks jedi_task_id_list, which it binds from _make_dicts' return: read to the list
    made at 1925 through the call, the loop is told the draws of 2001, 2010 and 2024.  Walked sorted, none."""
    text = BB5_MAKE + "\n" + BB5_CALLER
    draws = _bb5_loop(text, tmp_path / "as-written")
    expected = [
        f"{BB5_REL}:{_bb5_line(text, BB5_SHUFFLE_EXPRESS)} random.shuffle",
        f"{BB5_REL}:{_bb5_line(text, BB5_SHUFFLE_GROUPS)} random.shuffle",
        f"{BB5_REL}:{_bb5_line(text, BB5_RANDINT)} random.randint",
    ]
    assert draws == expected
    walked = text.replace(BB5_LOOP, "for tmpIdxTask, jediTaskID in enumerate(sorted(jedi_task_id_list)):", 1)
    assert _bb5_loop(walked, tmp_path / "sorted") == []


def _bb5_records(text: str, rel: str) -> dict[tuple[str, int], list[str]]:
    module = _Module(text)
    module.rel_path = rel
    fragment = MapFragment(map_id="m", derived_from="v")
    orderdraw.attach(fragment, [module])
    return {(one.name, one.line): one.draws for one in fragment.order_draws}


#: TaskComplexModule.insertFilesForDataset_JEDI as pin s writes it, cut to the LFN list's hops: its bindings
#: (366-386), truncation (388-394), shuffle (397-398), the loop making a file spec per LFN and the unique keys
#: (412, 423, 430, 544-556), the specs to insert in the keys' order (827-829, 874) and the loop pairing them with new
#: file IDs (877-893).
BB5_LFN_REL = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
BB5_LFN = '''\
import random


class TaskComplexModule(BaseModule):
    def insertFilesForDataset_JEDI(self, datasetSpec, fileMap, order_by, nEventsPerJob, sqlFID, nInsert):
        # make map with LFN as key
        filelValMap = {}
        for guid, fileVal in fileMap.items():
            filelValMap[fileVal["lfn"]] = (guid, fileVal)
        # make LFN list
        if order_by == "eventsAlignment" and nEventsPerJob:
            aligned = []
            unaligned = dict()
            for tmpLFN, (tmpGUID, tmpFileVar) in filelValMap.items():
                if "events" in tmpFileVar and int(tmpFileVar["events"]) % nEventsPerJob == 0:
                    aligned.append(tmpLFN)
                else:
                    unaligned[tmpLFN] = int(tmpFileVar["events"])
            aligned.sort()
            unaligned_lfns = sorted(unaligned, key=lambda i: unaligned[i], reverse=True)
            lfnList = aligned + unaligned_lfns
        else:
            # sort by LFN
            lfnList = sorted(filelValMap.keys())

        # truncate if necessary
        if datasetSpec.isSeqNumber():
            offsetVal = 0
        else:
            offsetVal = datasetSpec.getOffset()
        if offsetVal > 0:
            lfnList = lfnList[offsetVal:]
        # randomize
        if datasetSpec.isRandom():
            random.shuffle(lfnList)
        # make file specs
        fileSpecMap = {}
        uniqueFileKeyList = []
        for tmpIdx, tmpLFN in enumerate(lfnList):
            fileSpec = JediFileSpec()
            fileSpec.lfn = tmpLFN
            tmpFileSpecList = [fileSpec]
            for fileSpec in tmpFileSpecList:
                uniqueFileKey = f"{fileSpec.lfn}.{fileSpec.startEvent}.{fileSpec.endEvent}.{fileSpec.boundaryID}"
                uniqueFileKeyList.append(uniqueFileKey)
                fileSpecMap[uniqueFileKey] = fileSpec
        fileSpecsForInsert = []
        for uniqueFileKey in uniqueFileKeyList:
            fileSpec = fileSpecMap[uniqueFileKey]
            fileSpecsForInsert.append(fileSpec)
        newFileIDs = []
        if nInsert > 0:
            varMap = {}
            varMap[":nIDs"] = nInsert
            self.cur.execute(sqlFID, varMap)
            resFID = self.cur.fetchall()
            for (fileID,) in resFID:
                newFileIDs.append(fileID)
        newFileIDs.sort()
        for fileID, fileSpec in zip(newFileIDs, fileSpecsForInsert):
            fileSpec.fileID = fileID
        return fileSpecsForInsert
'''
BB5_LFN_SHUFFLE = "random.shuffle(lfnList)"
BB5_LFN_ZIP = "for fileID, fileSpec in zip(newFileIDs, fileSpecsForInsert):"


def test_each_binding_the_shuffle_reaches_is_drawn_whatever_made_it() -> None:
    """The LFN list is bound to a concatenation, to sorted(...) and to a slice of itself; the shuffle under
    datasetSpec.isRandom() reaches each.  The unique keys and the specs to insert are put in the turns of loops over
    the list and the keys; the new file IDs, put in a loop over the fetched rows and sorted, have no draw."""
    found = _bb5_records(BB5_LFN, BB5_LFN_REL)
    shuffled = [f"{_bb5_line(BB5_LFN, BB5_LFN_SHUFFLE)} random.shuffle"]
    expected = {
        ("lfnList", _bb5_line(BB5_LFN, "lfnList = aligned + unaligned_lfns")): shuffled,
        ("lfnList", _bb5_line(BB5_LFN, "lfnList = sorted(filelValMap.keys())")): shuffled,
        ("lfnList", _bb5_line(BB5_LFN, "lfnList = lfnList[offsetVal:]")): shuffled,
        ("fileSpecMap", _bb5_line(BB5_LFN, "fileSpecMap = {}")): shuffled,
        ("uniqueFileKeyList", _bb5_line(BB5_LFN, "uniqueFileKeyList = []")): shuffled,
        ("fileSpecsForInsert", _bb5_line(BB5_LFN, "fileSpecsForInsert = []")): shuffled,
    }
    assert found == expected


def test_a_loop_walking_a_drawn_list_in_order_is_told_its_draws_by_the_bindings_reaching_it(tmp_path: Path) -> None:
    """In the function itself: enumerate(lfnList) reaches the three bindings, the keys' loop the keys' list, and
    zip(...) the specs to insert beside the sorted file IDs -- each walks a list in an order the shuffle drew."""
    needles = ["for tmpIdx, tmpLFN in enumerate(lfnList):", "for uniqueFileKey in uniqueFileKeyList:", BB5_LFN_ZIP]
    shuffled = [f"{BB5_LFN_REL}:{_bb5_line(BB5_LFN, BB5_LFN_SHUFFLE)} random.shuffle"]
    assert _bb5_loops(BB5_LFN, BB5_LFN_REL, tmp_path / "as-written", needles) == [shuffled, shuffled, shuffled]
    unshuffled = BB5_LFN.replace(BB5_LFN_SHUFFLE, "lfnList.sort()", 1)
    assert _bb5_loops(unshuffled, BB5_LFN_REL, tmp_path / "unshuffled", needles) == [[], [], []]


#: JobStandaloneModule.listJobOutputReport as pin s writes it, cut to the rows' list (2400-2409): the tail shuffled.
BB5_REPORT_REL = "pandaserver/taskbuffer/db_proxy_mods/job_standalone_module.py"
BB5_REPORT = '''\
import random


class JobStandaloneModule(BaseModule):
    def listJobOutputReport(self, limit, sqlGR, comment, varMap):
        # check
        self.cur.execute(sqlGR + comment, varMap)
        separator = limit // 10
        retVal = self.cur.fetchall()
        # shuffle tail to avoid conflict
        ret_head = retVal[:separator]
        ret_tail = retVal[separator:]
        random.shuffle(ret_tail)
        retVal = ret_head + ret_tail
        retVal = retVal[:limit]
        return retVal
'''


def test_a_list_made_of_another_takes_the_draws_of_its_bindings_reaching_there_only() -> None:
    """The head is a slice of the fetched rows, whose name is bound later to the head and the shuffled tail: the
    head takes none of that later binding's draw.  The tail's shuffle reaches the concatenation and its slice."""
    found = _bb5_records(BB5_REPORT, BB5_REPORT_REL)
    shuffled = [f"{_bb5_line(BB5_REPORT, 'random.shuffle(ret_tail)')} random.shuffle"]
    assert found == {
        ("ret_tail", _bb5_line(BB5_REPORT, "ret_tail = retVal[separator:]")): shuffled,
        ("retVal", _bb5_line(BB5_REPORT, "retVal = ret_head + ret_tail")): shuffled,
        ("retVal", _bb5_line(BB5_REPORT, "retVal = retVal[:limit]")): shuffled,
    }


#: TaskUtilsModule.getScoutJobData_JEDI as pin s writes it, cut to the maps and the loop over the jobs: the maps
#: (555-562), the input sizes summed per job (571-577), the jobs' list made of their keys, shuffled and cut (649-651),
#: the loop over it adding the jobs' sizes, events and execution times (652-704, 788) and the loop over the times (1041).
BB5_SCOUT_REL = "pandaserver/taskbuffer/db_proxy_mods/task_utils_module.py"
BB5_SCOUT = '''\
import random


class TaskUtilsModule(BaseModule):
    def getScoutJobData_JEDI(self, resList, sqlSCDN, comment):
        inFSizeMap = {}
        inEventsMap = {}
        execTimeMap = {}
        for pandaID, fsize, startEvent, endEvent, nEvents, fType in resList:
            if pandaID not in inFSizeMap:
                inFSizeMap[pandaID] = 0.0
            # get effective file size
            effectiveFsize = CoreUtils.getEffectiveFileSize(fsize, startEvent, endEvent, nEvents)
            inFSizeMap[pandaID] += effectiveFsize
        # loop over all jobs
        loopPandaIDs = list(inFSizeMap.keys())
        random.shuffle(loopPandaIDs)
        loopPandaIDs = loopPandaIDs[:1000]
        for loopPandaID in loopPandaIDs:
            totalFSize = inFSizeMap[loopPandaID]
            # get job data
            varMap = {}
            varMap[":pandaID"] = loopPandaID
            self.cur.execute(sqlSCDN + comment, varMap)
            resData = self.cur.fetchone()
            if resData is not None:
                resDataList = [resData]
                for oneResData in resDataList:
                    (pandaID, startTime, endTime, nEvents) = oneResData
                    # add inputSize and nEvents
                    if pandaID not in inFSizeMap:
                        inFSizeMap[pandaID] = totalFSize
                    if pandaID not in inEventsMap:
                        inEventsMap[pandaID] = nEvents
                    execTimeMap[pandaID] = endTime - startTime
        longestShortExecTime = 0
        for tmpPandaID, tmpExecTime in execTimeMap.items():
            longestShortExecTime = max(longestShortExecTime, tmpExecTime.total_seconds())
        return longestShortExecTime
'''
BB5_SCOUT_LOOP = "for tmpPandaID, tmpExecTime in execTimeMap.items():"


BB5_SCOUT_CUT = "loopPandaIDs = loopPandaIDs[:1000]"


@pytest.mark.parametrize(
    "cut",
    [BB5_SCOUT_CUT, "loopPandaIDs = [one for one in loopPandaIDs[:1000]]"],
    ids=["as-written", "comprehension"],
)
def test_a_map_filled_in_a_drawn_order_is_drawn_though_the_drawn_list_is_made_of_its_keys(cut: str, tmp_path: Path) -> None:
    """The jobs' list is made of the size map's keys, shuffled and cut (or copied in order by a comprehension); the
    loop over it adds to the size map, the events map and the times map, so each has the shuffle's draw -- the size map
    too, though answering it goes back through the list made of it.  The map bound anew in each turn has none.  The
    loop over the times map's items walks it in its order."""
    text = BB5_SCOUT.replace(BB5_SCOUT_CUT, cut, 1)
    assert cut == BB5_SCOUT_CUT or text != BB5_SCOUT
    found = _bb5_records(text, BB5_SCOUT_REL)
    line = _bb5_line(text, "random.shuffle(loopPandaIDs)")
    shuffled = [f"{line} random.shuffle"]
    assert found == {
        ("inFSizeMap", _bb5_line(text, "inFSizeMap = {}")): shuffled,
        ("inEventsMap", _bb5_line(text, "inEventsMap = {}")): shuffled,
        ("execTimeMap", _bb5_line(text, "execTimeMap = {}")): shuffled,
        ("loopPandaIDs", _bb5_line(text, "loopPandaIDs = list(inFSizeMap.keys())")): shuffled,
        ("loopPandaIDs", _bb5_line(text, cut)): shuffled,
    }
    assert _bb5_loops(text, BB5_SCOUT_REL, tmp_path, [BB5_SCOUT_LOOP]) == [[f"{BB5_SCOUT_REL}:{line} random.shuffle"]]


#: JobGeneratorThread.start as pin s writes it, cut to the loops over its lists (240-256): the clouds' list, a field,
#: shuffled in each turn of the labels' loop and walked next.
BB5_GEN_REL = "pandajedi/jediorder/JobGenerator.py"
BB5_GEN = '''\
import random


class JobGenerator(JediKnight):
    def start(self) -> None:
        while True:
            try:
                # loop over all vos
                tmpLog.debug("go into loop")
                for vo in self.vos:
                    # loop over all sourceLabels
                    for prodSourceLabel in self.prodSourceLabels:
                        # loop over all clouds
                        random.shuffle(self.cloudList)
                        workQueueList = workQueueMapper.getAlignedQueueList(vo, prodSourceLabel)
                        for cloudName in self.cloudList:
                            tmpLog.debug(f"{len(workQueueList)} workqueues for vo:{vo} label:{prodSourceLabel}")
            except Exception:
                pass
'''


def test_a_loop_over_a_shuffled_field_is_told_the_shuffle_in_a_function_with_no_record(tmp_path: Path) -> None:
    """The clouds' list is a field, so no binding of the function is recorded; the loop over it is still read, and
    told the shuffle.  The vos' loop has none."""
    line = _bb5_line(BB5_GEN, "random.shuffle(self.cloudList)")
    assert _bb5_records(BB5_GEN, BB5_GEN_REL) == {}
    needles = ["for cloudName in self.cloudList:", "for vo in self.vos:"]
    assert _bb5_loops(BB5_GEN, BB5_GEN_REL, tmp_path, needles) == [[f"{BB5_GEN_REL}:{line} random.shuffle"], []]
