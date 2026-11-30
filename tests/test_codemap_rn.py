"""RN: a return's status read from the name it hands back first (``heldfrom._returned_name_literal``).

The fixture is pin s's ``TaskComplexModule`` as it is written there: ``_read_task_with_unprocessed_inputs`` (2046-2190,
RG's fixture), ``_check_task_with_unprocessed_inputs`` (2192-2382), and ``getTasksToBeProcessed_JEDI``'s signature
(3159-3183), its ``comment`` (3213) and ``try`` (3247), and its loop up to the call of ``_check_task`` and the test after it (3291-3364).
``_read_task`` returns ``to_skip, orig_task_spec, ...`` after each commit with ``to_skip`` True; the caller leaves
those out by ``if to_skip_task or orig_task_spec is None: continue`` before it hands ``orig_task_spec`` on at 3360.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bamboo.codemap import reach
from bamboo.codemap.models import Anchor, Branch, JunctionNode
from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite
from tests.test_codemap_rg import RG_REL, RG_TASKS, _rg_line, _rg_modules

RN_CHECK_OWNER = f"{RG_REL}::_check_task_with_unprocessed_inputs"
RN_REST = '''\
    # check a task with unprocessed inputs
    def _check_task_with_unprocessed_inputs(
        self, jedi_task_id: int, comment: str, tmp_log: LogWrapper, original_task_spec: JediTaskSpec, is_dry_run: bool
    ) -> tuple[bool, int | None, dict[str, Any] | None]:
        """
        Check a task with unprocessed inputs. Count the number of available files when the task avalanches. Change userName for user tasks. Get the number of HPO workers and finish the task if enough workers have been done.

        :param jedi_task_id: JEDI task ID.
        :param comment: Comment for SQL queries.
        :param tmp_log: Logger object.
        :param original_task_spec: Original task specification.
        :param is_dry_run: Whether it is a dry run.
        :return: Tuple of (flag to skip, the number of files for avalanche, dict for the number of HPO samples)
        """
        # sql to count the number of files for avalanche
        sql_avalanche = f"SELECT SUM(nFiles-nFilesToBeUsed) FROM {panda_config.schemaJEDI}.JEDI_Datasets "
        sql_avalanche += f"WHERE jediTaskID=:jediTaskID AND type IN ({INPUT_TYPES_var_str}) "
        sql_avalanche += "AND masterID IS NULL "
        # sql to read DN
        sql_dn = f"SELECT dn FROM {panda_config.schemaMETA}.users WHERE name=:name "
        # sql to update task status
        sql_update_task_status = (
            "UPDATE {0}.JEDI_Tasks SET lockedBy=NULL,lockedTime=NULL,status=:status,errorDialog=:err WHERE jediTaskID=:jediTaskID "
        ).format(panda_config.schemaJEDI)
        # sql to get number of events
        sql_get_n_events = ("SELECT COUNT(*),datasetID FROM {0}.JEDI_Events WHERE jediTaskID=:jediTaskID AND status=:eventStatus GROUP BY datasetID ").format(
            panda_config.schemaJEDI
        )
        # sql to get number of ready HPO workers
        sql_get_n_hpo_workers = (
            "SELECT COUNT(*),datasetID FROM ("
            "(SELECT j.PandaID,f.datasetID FROM {0}.jobsDefined4 j, {0}.filesTable4 f "
            "WHERE j.jediTaskID=:jediTaskID AND f.PandaID=j.PandaID AND f.type=:f_type "
            "UNION "
            "SELECT j.PandaID,f.datasetID FROM {0}.jobsActive4 j, {0}.filesTable4 f "
            "WHERE j.jediTaskID=:jediTaskID AND f.PandaID=j.PandaID AND f.type=:f_type) "
            "MINUS "
            "SELECT PandaID,datasetID FROM {1}.JEDI_Events "
            "WHERE  jediTaskID=:jediTaskID AND "
            "status IN (:esSent,:esRunning)"
            ") t GROUP BY datasetID"
        ).format(panda_config.schemaPANDA, panda_config.schemaJEDI)
        # sql to set frozenTime
        sql_update_frozen_time = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET frozenTime=:frozenTime WHERE jediTaskID=:jediTaskID "

        to_skip = False
        num_avalanche = None
        num_hpo_workers = None
        # count the number of files for avalanche
        if not to_skip:
            var_map: dict[str, Any] = {}
            var_map[":jediTaskID"] = jedi_task_id
            var_map.update(INPUT_TYPES_var_map)
            tmp_log.debug(sql_avalanche + comment + str(var_map))
            self.cur.execute(sql_avalanche + comment, var_map)
            tmp_res = self.cur.fetchone()
            tmp_log.debug(str(tmp_res))
            if tmp_res is None:
                # no file info
                to_skip = True
                tmp_log.error("skipped since failed to get number of files for avalanche")
                return to_skip, num_avalanche, num_hpo_workers
            else:
                (num_avalanche,) = tmp_res
        # change userName for analysis
        if not to_skip:
            # for analysis use DN as userName
            if original_task_spec.prodSourceLabel in ["user"]:
                var_map = {}
                var_map[":name"] = original_task_spec.userName
                tmp_log.debug(sql_dn + comment + str(var_map))
                self.cur.execute(sql_dn + comment, var_map)
                tmp_res = self.cur.fetchone()
                tmp_log.debug(tmp_res)
                if tmp_res is None:
                    # no user info
                    to_skip = True
                    tmp_log.error(f"skipped since failed to get DN for {original_task_spec.userName} jediTaskID={jedi_task_id}")
                else:
                    original_task_spec.origUserName = original_task_spec.userName
                    (original_task_spec.userName,) = tmp_res
                    if original_task_spec.userName in ["", None]:
                        # DN is empty
                        to_skip = True
                        err_msg = f"{original_task_spec.origUserName} has an empty DN"
                        tmp_log.error(f"{err_msg} for jediTaskID={jedi_task_id}")
                        var_map = {}
                        var_map[":jediTaskID"] = jedi_task_id
                        var_map[":status"] = "tobroken"
                        var_map[":err"] = err_msg
                        self.cur.execute(sql_update_task_status + comment, var_map)
                        self.record_task_status_change(jedi_task_id)
                    else:
                        # reset the change to preserve userName
                        original_task_spec.resetChangedAttr("userName")
                if to_skip:
                    if not self._commit():
                        raise RuntimeError("Commit error")
                    return to_skip, num_avalanche, num_hpo_workers
        # checks for HPO
        if not to_skip and not is_dry_run:
            if original_task_spec.is_hpo_workflow():
                # number of HPO jobs
                num_max_hpo_jobs = original_task_spec.get_max_num_jobs()
                if num_max_hpo_jobs is not None:
                    sql_n_hpo_jobs = f"SELECT total_req_jobs FROM {panda_config.schemaDEFT}.T_TASK "
                    sql_n_hpo_jobs += "WHERE taskid=:taskid "
                    var_map = {}
                    var_map[":taskid"] = jedi_task_id
                    self.cur.execute(sql_n_hpo_jobs + comment, var_map)
                    (tmp_num_hpo_jobs,) = self.cur.fetchone()
                    if tmp_num_hpo_jobs >= num_max_hpo_jobs:
                        var_map = {}
                        var_map[":jediTaskID"] = jedi_task_id
                        var_map[":status"] = original_task_spec.status
                        var_map[":err"] = "skipped max number of HPO jobs reached"
                        self.cur.execute(sql_update_task_status + comment, var_map)
                        tmp_log.debug(f"jediTaskID={jedi_task_id} to finish due to maxNumHpoJobs={num_max_hpo_jobs} numHpoJobs={tmp_num_hpo_jobs}")
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        # send finish command
                        get_task_event_module(self).sendCommandTaskPanda(
                            jedi_task_id, "HPO task finished since max_num_jobs reached", True, "finish", comQualifier="soft"
                        )
                        to_skip = True
                        return to_skip, num_avalanche, num_hpo_workers
                # get number of active samples
                var_map = {}
                var_map[":jediTaskID"] = jedi_task_id
                var_map[":eventStatus"] = EventServiceUtils.ST_ready
                self.cur.execute(sql_get_n_events + comment, var_map)
                tmp_res = self.cur.fetchall()
                num_hpo_workers = {}
                total_num_events_hpo = 0
                for tmp_num_events_hpo, dataset_id_hpo in tmp_res:
                    num_hpo_workers[dataset_id_hpo] = tmp_num_events_hpo
                    total_num_events_hpo += tmp_num_events_hpo
                # subtract ready workers
                var_map = {}
                var_map[":jediTaskID"] = jedi_task_id
                var_map[":esSent"] = EventServiceUtils.ST_sent
                var_map[":esRunning"] = EventServiceUtils.ST_running
                var_map[":f_type"] = "pseudo_input"
                self.cur.execute(sql_get_n_hpo_workers + comment, var_map)
                tmp_res = self.cur.fetchall()
                total_num_workers_hpo = 0
                for tmp_num_workers_hpo, dataset_id_hpo in tmp_res:
                    total_num_workers_hpo += tmp_num_workers_hpo
                    if dataset_id_hpo in num_hpo_workers:
                        num_hpo_workers[dataset_id_hpo] -= tmp_num_workers_hpo
                # go to pending if no events (samples)
                if not [i for i in num_hpo_workers.values() if i > 0]:
                    var_map = {}
                    var_map[":jediTaskID"] = jedi_task_id
                    var_map[":status"] = original_task_spec.status
                    if not num_hpo_workers:
                        var_map[":err"] = "skipped since no HP points to evaluate"
                    else:
                        var_map[":err"] = "skipped since enough HPO jobs are running or scheduled"
                    self.cur.execute(sql_update_task_status + comment, var_map)
                    # set frozenTime
                    if total_num_events_hpo + total_num_workers_hpo == 0 and original_task_spec.frozenTime is None:
                        var_map = {}
                        var_map[":jediTaskID"] = jedi_task_id
                        var_map[":frozenTime"] = naive_utcnow()
                        self.cur.execute(sql_update_frozen_time + comment, var_map)
                    elif total_num_events_hpo + total_num_workers_hpo > 0 and original_task_spec.frozenTime is not None:
                        var_map = {}
                        var_map[":jediTaskID"] = jedi_task_id
                        var_map[":frozenTime"] = None
                        self.cur.execute(sql_update_frozen_time + comment, var_map)
                    tmp_log.debug(
                        f"HPO jediTaskID={jedi_task_id} skipped due to nSamplesToEvaluate={total_num_events_hpo} nReadyWorkers={total_num_workers_hpo}"
                    )
                    if not self._commit():
                        raise RuntimeError("Commit error")
                    # terminate if inactive for long time
                    wait_interval = 24
                    if (
                        total_num_events_hpo + total_num_workers_hpo == 0
                        and original_task_spec.frozenTime is not None
                        and naive_utcnow() - original_task_spec.frozenTime > datetime.timedelta(hours=wait_interval)
                    ):
                        # send finish command
                        get_task_event_module(self).sendCommandTaskPanda(
                            jedi_task_id, "HPO task finished since inactive for one day", True, "finish", comQualifier="soft"
                        )
                    to_skip = True
                    return to_skip, num_avalanche, num_hpo_workers
        return to_skip, num_avalanche, num_hpo_workers


    # RN_CALLER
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
                if (maxNumJobs is not None and maxNumJobs <= 0) or task_with_jumbo_map[jediTaskID] == JediTaskSpec.enum_useJumbo["pending"] or mergeUnThrottled:
                    for dataset_id, n_files_unprocessed, dataset_type, total_input_files, total_input_events, n_files_waiting, use_jumbo in task_dataset_map[
                        jediTaskID
                    ]:
                        if dataset_type in JediDatasetSpec.getMergeProcessTypes():
                            # internal merging
                            contain_merging = True
                            if use_jumbo is None or use_jumbo == JediTaskSpec.enum_useJumbo["disabled"]:
                                break
                        elif (
                            use_jumbo is None
                            or use_jumbo == JediTaskSpec.enum_useJumbo["disabled"]
                            or (n_files_unprocessed - n_files_waiting <= 0 and use_jumbo != JediTaskSpec.enum_useJumbo["lack"])
                        ):
                            # no jumbo or no more co-jumbo
                            pass
                        elif use_jumbo in [
                            JediTaskSpec.enum_useJumbo["running"],
                            JediTaskSpec.enum_useJumbo["pending"],
                            JediTaskSpec.enum_useJumbo["lack"],
                        ] or (use_jumbo == JediTaskSpec.enum_useJumbo["waiting"] and numNewTaskWithJumbo > 0):
                            # jumbo with fake co-jumbo
                            dataset_with_fake_co_jumbo.add(dataset_id)
                    if not contain_merging and len(dataset_with_fake_co_jumbo) == 0:
                        tmp_log.debug(
                            f"skipping no pmerge or jumbo jediTaskID={jediTaskID} {tmpIdxTask}/{len(jedi_task_id_list)}/{i_tasks} prio={task_prio_map[jediTaskID]}"
                        )

                        continue
                tmp_log.debug(
                    f"getting jediTaskID={jediTaskID} {tmpIdxTask}/{len(jedi_task_id_list)}/{i_tasks} prio={task_prio_map[jediTaskID]} by={task_group_by_attr_map[jediTaskID]}"
                )
                # locked by another
                if jediTaskID in locked_tasks_by_another_list:
                    tmp_log.debug(f"skip locked by another jediTaskID={jediTaskID}")
                    continue
                # begin transaction
                self.conn.begin()
                # read task
                to_skip_task, orig_task_spec, locked_tasks_list, locked_tasks_by_another_list = self._read_task_with_unprocessed_inputs(
                    jediTaskID,
                    task_status_map,
                    locked_tasks_list,
                    tmp_log,
                    comment,
                    pid,  # type: ignore[arg-type]  # the id is a column, which is declared optional
                    locked_tasks_by_another_list,
                    is_dry_run,
                    ignore_lock,
                    task_dataset_map,
                    contain_merging,
                    dataset_with_fake_co_jumbo,
                    time_limit,
                    target_tasks,
                )
                if to_skip_task or orig_task_spec is None:
                    # the task spec is None only when the helper tells the caller to skip
                    continue
                # count the number of files for avalanche, check username, and get the number of samples for HPO tasks
                to_skip_task, num_avalanche, num_hpo_samples = self._check_task_with_unprocessed_inputs(
                    jediTaskID, comment, tmp_log, orig_task_spec, is_dry_run
                )
                if to_skip_task:
                    continue
        except Exception:
            raise
'''
RN_TASKS = RG_TASKS + "\n" + RN_REST
RN_RETURN = "return to_skip, orig_task_spec, locked_tasks, locked_by_another"
RN_ARM = "original_task_spec.origUserName = original_task_spec.userName"
RN_SKIP_TEST = "if to_skip_task or orig_task_spec is None:"


def _rn_returns(text: str) -> list[int]:
    """_read_task's returns in order: no rows (2128), nFiles (2151), jumbo (2158), lock (2175), the main one (2179),
    NOWAIT (2187)."""
    return [number for number, line in enumerate(text.splitlines(), 1) if line.strip() == RN_RETURN]


def _rn_chosen(text: str, tmp_path: Path) -> tuple[set[int], set[str]]:
    """The returns of _read_task the ways of _check_task's original_task_spec may have left by, and those ways'
    kinds: its ParameterFrom, read for the guard of the arm at 2269."""
    modules = _rg_modules(text, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    line = _rg_line(text, RN_ARM)
    junction = JunctionNode(
        name="m:rn",
        map_id="m",
        derived_from="v",
        subject="JediTaskSpec.origUserName",
        owner=RN_CHECK_OWNER,
        anchor=Anchor(package="pandaserver", file=RG_REL, line_start=line),
        branches=[
            Branch(
                outcome="runtime(original_task_spec.userName)",
                line=line,
                path_condition=["not to_skip", 'original_task_spec.prodSourceLabel in ["user"]', "not (tmp_res is None)"],
            )
        ],
    )
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        _guards, parameters, _sets, _writes, _fields = heldfrom.guard_froms([junction], sites, trees, calls, record)
    (found,) = [one for one in parameters if one.owner.endswith("_check_task_with_unprocessed_inputs") and one.parameter == "original_task_spec"]
    chosen = {
        int(place.rpartition(":")[2])
        for source in found.sources
        for place in source.chosen
        if place.startswith(f"{RG_REL}:")
    }
    return chosen, {source.kind for source in found.sources}


def test_a_return_handing_back_a_name_bound_true_on_its_way_is_left_out_by_the_caller_s_test(tmp_path: Path) -> None:
    """Each return after a commit hands back to_skip bound True on its way -- 2151 under 2148's ``if to_skip:``
    though 2134 binds False -- and the caller's ``if to_skip_task or orig_task_spec is None: continue`` leaves it
    out: the task _check_task is handed comes back by the main return alone, the one whose to_skip may be either."""
    no_rows, n_files, jumbo, lock, main, nowait = _rn_returns(RN_TASKS)
    chosen, kinds = _rn_chosen(RN_TASKS, tmp_path)
    assert main in chosen
    assert not chosen & {n_files, jumbo, lock, nowait}, sorted(chosen)
    # 2128's return, before the task is made, hands back None: left out too.
    assert no_rows not in chosen and "constant" not in kinds, (sorted(chosen), kinds)


RN_LOCK_SKIP = """\
                    to_skip = True
                    if not self._commit():"""


@pytest.mark.parametrize(
    ("label", "old", "new"),
    [
        # The caller tests the task alone: a return's status decides nothing.
        ("caller", RN_SKIP_TEST, "if orig_task_spec is None:"),
        # On the lock way something computed may be bound to to_skip after the literal: its return's status is none.
        (
            "computed",
            RN_LOCK_SKIP,
            RN_LOCK_SKIP.replace(
                "\n                    if not self._commit():",
                "\n                    if n_row > 1:\n                        to_skip = n_row != 1\n                    if not self._commit():",
            ),
        ),
    ],
    ids=["caller", "computed"],
)
def test_a_return_s_way_stays_where_the_caller_does_not_test_it_or_the_name_is_computed(
    label: str, old: str, new: str, tmp_path: Path
) -> None:
    """As written, the returns after a commit go; without the caller's test on the status every return the task
    leaves by stays, and with something computed reaching to_skip at the lock way's return, that return stays."""
    _no_rows, n_files, jumbo, lock, main, nowait = _rn_returns(RN_TASKS)
    chosen, _kinds = _rn_chosen(RN_TASKS, tmp_path / "as-written")
    assert main in chosen and not chosen & {n_files, jumbo, lock, nowait}, sorted(chosen)
    changed = RN_TASKS.replace(old, new, 1)
    assert changed != RN_TASKS and changed.count(new) == 1, label
    _no_rows, n_files, jumbo, lock, main, nowait = _rn_returns(changed)
    chosen, _kinds = _rn_chosen(changed, tmp_path / label)
    if label == "caller":
        assert {n_files, jumbo, lock, main, nowait} <= chosen, sorted(chosen)
    else:
        assert lock in chosen and main in chosen and not chosen & {n_files, jumbo, nowait}, sorted(chosen)
