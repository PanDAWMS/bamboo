"""Whether an expression never holds a value at a node -- ``codemap.excluded`` and ``pathcond.ruled_out_on``."""

from __future__ import annotations

import ast
from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond
from bamboo.codemap.excluded import Excluder

#: pilot_api.update_job's way to the proxy's updateJobStatus (pin s): an exit on a module's list, a local bound twice,
#: TimedMethod running the task buffer's method in a thread, which hands the status on unchanged.
_FILES = {
    "common": '''\
import threading
from typing import Any, Callable


class TimedMethod:
    def __init__(self, method: Callable[..., Any], timeout: int | None) -> None:
        self.method = method
        self.timeout = timeout

    def __call__(self, *var: Any, **kwargs: Any) -> None:
        self.result = self.method(*var, **kwargs)

    def run(self, *var: Any, **kwargs: Any) -> None:
        thr = threading.Thread(target=self, args=var, kwargs=kwargs)
        thr.start()
        thr.join()
''',
    "spec": '''\
class JobSpec:
    def valuesMap(self, useSeq=False):
        ret = {}
        for attr in ("jobStatus", "PandaID"):
            ret[f":{attr}"] = getattr(self, attr)
        return ret
''',
    "proxy": '''\
from pkg.spec import JobSpec


class Proxy:
    def updateJobStatus(self, jobID, jobStatus, param):
        varMap = {}
        varMap[":jobStatus"] = jobStatus
        self.cur.execute("UPDATE jobsActive4 SET jobStatus=:jobStatus", varMap)

    def ppEventServiceJob(self, jobSpec: JobSpec, currentJobStatus):
        jobSpec.jobStatus = currentJobStatus
        if jobSpec.jobStatus in ["defined", "assigned", "pending", "waiting"]:
            table_name = "jobsDefined4"
        else:
            table_name = "jobsActive4"
        sql1 = f"INSERT INTO {table_name} (a) VALUES (:a)"
        jobSpec.parentID = jobSpec.PandaID
        varMap = jobSpec.valuesMap()
        self.cur.execute(sql1, varMap)

    def resetJob(self, jobSpec: JobSpec, newStatus):
        if jobSpec.jobStatus in ["defined", "assigned"]:
            table_name = "jobsDefined4"
        else:
            table_name = "jobsActive4"
        jobSpec.jobStatus = newStatus
        self.cur.execute(f"UPDATE {table_name} SET jobStatus=:s", {":s": jobSpec.jobStatus})
''',
    "tb": '''\
from pkg.proxy import Proxy


class TaskBuffer:
    def updateJobStatus(self, jobID, jobStatus, param):
        proxy = Proxy()
        return proxy.updateJobStatus(jobID, jobStatus, param)
''',
    "api": '''\
from pkg.common import TimedMethod
from pkg.tb import TaskBuffer

VALID_JOB_STATES = ["running", "failed", "finished", "holding", "starting", "transferring"]
global_task_buffer = TaskBuffer()


def update_job(job_id, job_status, timeout=10):
    if job_status not in VALID_JOB_STATES:
        return False
    param = {}
    tmp_status = job_status
    if job_status in ("failed", "finished"):
        tmp_status = "holding"
    timed_method = TimedMethod(global_task_buffer.updateJobStatus, timeout)
    timed_method.run(job_id, tmp_status, param)
''',
}


def _excluder(tmp_path: Path, **files: str) -> tuple[Excluder, dict[str, ast.Module]]:
    root = tmp_path / "pkg"
    root.mkdir(parents=True)
    (root / "__init__.py").write_text("")
    trees = {}
    walked = {}
    for name, text in files.items():
        (root / f"{name}.py").write_text(text)
        tree = ast.parse(text)
        pathcond.attach_parents(tree)
        trees[name] = tree
        walked[f"pkg/{name}.py"] = ("", tree)
    calls = calls_mod.Calls(calls_mod.Types({"pkg": root}, walked))
    return Excluder(calls), trees


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)


def test_a_bound_parameter_is_read_up_through_its_callers_past_a_modules_list(tmp_path):
    """updateJobStatus 241's bind of jobStatus: the task buffer hands it on, TimedMethod runs it with update_job's
    tmp_status, which is job_status past the exit on VALID_JOB_STATES or 'holding' -- never 'defined', and never
    'activated'; 'running' may be.  A second caller handing its parameter unchecked leaves 'defined' open."""
    excluder, trees = _excluder(tmp_path, **_FILES)
    update = _function(trees["proxy"], "updateJobStatus")
    bind = next(node for node in ast.walk(update) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name))

    def excluded(value):
        return excluder.excluded("pkg/proxy.py", update, bind, bind.value, value)

    assert (excluded("defined"), excluded("activated"), excluded("running")) == (True, True, False)

    files = dict(_FILES)
    files["api"] = _FILES["api"] + "\n\ndef unchecked(job_id, job_status):\n    global_task_buffer.updateJobStatus(job_id, job_status, {})\n"
    other, trees = _excluder(tmp_path / "second", **files)
    update = _function(trees["proxy"], "updateJobStatus")
    bind = next(node for node in ast.walk(update) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name))
    assert other.excluded("pkg/proxy.py", update, bind, bind.value, "defined") is False


def test_a_text_whose_table_a_test_picks_never_runs_with_the_values_it_sends_elsewhere(tmp_path):
    """ppEventServiceJob 5327: table_name is jobsActive4 only where jobSpec.jobStatus is not one of the four, and
    nothing sets the status between that and the insert -- so the jobsActive4 text never runs with 'defined' or
    'assigned', and may with 'running'; the jobsDefined4 text never runs with 'running'.  resetJob sets the status
    after the test picked the table: nothing is ruled out."""
    excluder, trees = _excluder(tmp_path, **_FILES)
    insert = _function(trees["proxy"], "ppEventServiceJob")
    call = next(node for node in ast.walk(insert) if isinstance(node, ast.Call) and ast.unparse(node.func) == "self.cur.execute")
    status = ast.parse("jobSpec.jobStatus", mode="eval").body

    def by_text(table, value):
        return excluder.by_text("pkg/proxy.py", insert, call, table, [status], value)

    assert [by_text("jobsActive4", one) for one in ("defined", "assigned", "running")] == [True, True, False]
    assert by_text("ATLAS_PANDA.jobsDefined4", "running") is True

    reset = _function(trees["proxy"], "resetJob")
    call = next(node for node in ast.walk(reset) if isinstance(node, ast.Call) and ast.unparse(node.func) == "self.cur.execute")
    assert excluder.by_text("pkg/proxy.py", reset, call, "jobsActive4", [status], "defined") is False


def test_a_chain_is_ruled_out_by_a_test_on_it_until_something_assigns_it(tmp_path):
    """pathcond.ruled_out_on reads ``jobSpec.jobStatus`` through a copy of the test; an assignment to the chain
    between the test and the node, or a writer the caller names there, ends the ruling."""
    tree = ast.parse(
        '''\
def f(jobSpec, other):
    if jobSpec.jobStatus in ["defined"]:
        return
    a = 1
    jobSpec.reset()
    b = 2
    jobSpec.jobStatus = other
    c = 3
'''
    )
    pathcond.attach_parents(tree)
    func = tree.body[0]
    first, setter, second, last = func.body[1], func.body[2], func.body[3], func.body[5]
    chain = ast.parse("jobSpec.jobStatus", mode="eval").body
    assert pathcond.ruled_out_on(first, func, chain, "defined") is True
    assert pathcond.ruled_out_on(first, func, chain, "running") is False
    assert pathcond.ruled_out_on(second, func, chain, "defined") is True
    assert pathcond.ruled_out_on(second, func, chain, "defined", writers=[setter]) is False
    assert pathcond.ruled_out_on(last, func, chain, "defined") is False


def test_a_builtin_handed_the_root_sets_nothing_but_getattr_and_a_shadowed_name_may(tmp_path):
    """updateTask_JEDI asks ``hasattr(taskSpec, tmpKey)`` between a test of the chain and its read: a builtin that sets
    nothing, so the test still rules the value out.  ``getattr(jobSpec, "set" + key)(...)`` calls what getattr hands
    out, and a parameter named ``hasattr`` is no builtin: either may set the chain, and the value stays open."""
    proxy = """\
class Proxy:
    def checked(self, jobSpec, key):
        if jobSpec.jobStatus in ["defined"]:
            return
        hasattr(jobSpec, key)
        varMap = {":jobStatus": jobSpec.jobStatus}

    def gotten(self, jobSpec, key):
        if jobSpec.jobStatus in ["defined"]:
            return
        getattr(jobSpec, "set" + key)("defined")
        varMap = {":jobStatus": jobSpec.jobStatus}

    def shadowed(self, jobSpec, hasattr):
        if jobSpec.jobStatus in ["defined"]:
            return
        hasattr(jobSpec, "jobStatus")
        varMap = {":jobStatus": jobSpec.jobStatus}
"""
    excluder, trees = _excluder(tmp_path, proxy=proxy)
    chain = ast.parse("jobSpec.jobStatus", mode="eval").body

    def excluded(name):
        func = _function(trees["proxy"], name)
        read = func.body[-1]
        return excluder.excluded("pkg/proxy.py", func, read, chain, "defined")

    assert (excluded("checked"), excluded("gotten"), excluded("shadowed")) == (True, False, False)


#: updateJob as pin s writes it (job_complex_module 498, pasted whole), TaskBuffer.updateJobs' loop (TaskBuffer 615:
#: enumerate, the jumbo statuses, archiveJob for the final ones, the proxy placed by its class here), and the routes
#: into it: AtlasAnalWatchDog 93 (a job just peeked, False), a kill (``failed``, False), a merge (``merging``, False,
#: adder_gen 472's kind), a setup (``defined``, True), setupper 192's activation (a setter, then ``finished``) and
#: datasetManager 761's finisher (a list grown by ``append``, ``failed`` on its kill branch).
_UPDATE_JOB = {
    "spec": '''\
class JobSpec:
    def valuesMap(self, useSeq=False, onlyChanged=False):
        return {}

    def bindUpdateChangesExpression(self):
        return ""
''',
    "proxy": r'''\
from pkg.spec import JobSpec


class Proxy:
    def updateJob(self, job: JobSpec, inJobsDefined: bool, oldJobStatus: str | None = None, extraInfo: dict[str, Any] | None = None) -> bool:
        comment = " /* DBProxy.updateJob */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID}")
        nTry = 3
        for iTry in range(nTry):
            # reset for each attempt since a failed attempt is rolled back
            updatedFlag = False
            try:
                job.modificationTime = naive_utcnow()
                # set stateChangeTime for defined->assigned
                if inJobsDefined:
                    job.stateChangeTime = job.modificationTime
                # make SQL
                if inJobsDefined:
                    sql1 = f"UPDATE ATLAS_PANDA.jobsDefined4 SET {job.bindUpdateChangesExpression()} "
                    sql_last_jobstatus = "SELECT jobStatus FROM ATLAS_PANDA.jobsDefined4 "
                else:
                    sql1 = f"UPDATE ATLAS_PANDA.jobsActive4 SET {job.bindUpdateChangesExpression()} "
                    sql_last_jobstatus = "SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 "
                sql1 += "WHERE PandaID=:PandaID "
                sql_last_jobstatus += "WHERE PandaID=:PandaID "
                if inJobsDefined:
                    sql1 += " AND (jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2) "
                # begin transaction
                self.conn.begin()
                # get jobstatus before update
                varMap = {":PandaID": job.PandaID}
                tmp_log.debug(sql_last_jobstatus + comment + str(varMap))
                self.cur.execute(sql_last_jobstatus + comment, varMap)
                res_last_jobstatus = self.cur.fetchall()
                last_jobstatus = None
                for (js,) in res_last_jobstatus:
                    last_jobstatus = js
                    break
                # update
                varMap = job.valuesMap(onlyChanged=True)
                varMap[":PandaID"] = job.PandaID
                if inJobsDefined:
                    varMap[":oldJobStatus1"] = "assigned"  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py
                    varMap[":oldJobStatus2"] = "defined"  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py
                tmp_log.debug(sql1 + comment + str(varMap))
                self.cur.execute(sql1 + comment, varMap)
                n = self.cur.rowcount
                if n == 0:
                    # already killed or activated
                    tmp_log.debug("Not found")
                else:
                    # check if JEDI is used
                    useJEDI = False
                    if (
                        oldJobStatus != job.jobStatus
                        and (job.jobStatus in ["transferring", "merging"] or oldJobStatus in ["transferring", "merging"])
                        and hasattr(panda_config, "useJEDI")
                        and panda_config.useJEDI is True
                        and job.lockedby == "jedi"
                        and get_task_event_module(self).checkTaskStatusJEDI(job.jediTaskID, self.cur)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    ):
                        useJEDI = True
                    # SQL to check JEDI files
                    sqlJediFJ = (
                        "SELECT /*+ INDEX_RS_ASC(JEDI_DATASET_CONTENTS (JEDI_DATASET_CONTENTS.JEDITASKID JEDI_DATASET_CONTENTS.DATASETID JEDI_DATASET_CONTENTS.FILEID)) */ 1 "
                        "FROM ATLAS_PANDA.JEDI_Dataset_Contents "
                        "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                        "AND attemptNr=:attemptNr AND status=:status AND keepTrack=:keepTrack "
                    )
                    datasetContentsStat: dict[Any, dict[str, Any]] = {}
                    # loop over all files
                    for file in job.Files:
                        sqlF = f"UPDATE ATLAS_PANDA.filesTable4 SET {file.bindUpdateChangesExpression()} WHERE row_ID=:row_ID"
                        varMap = file.valuesMap(onlyChanged=True)
                        if varMap != {}:
                            varMap[":row_ID"] = file.row_ID
                            tmp_log.debug(sqlF + comment + str(varMap))
                            self.cur.execute(sqlF + comment, varMap)
                        # actions for JEDI. Files without JEDI IDs, such as the tarBallViaDDM input, have no
                        # JEDI_Dataset_Contents row, and their unset IDs cannot be bound
                        if (
                            useJEDI
                            and (job.jobStatus == "transferring" or oldJobStatus == "transferring")
                            and file.type in ["input", "pseudo_input"]
                            and file.fileID not in [None, "NULL"]
                            and job.processingType != "pmerge"
                        ):
                            # check file in JEDI
                            varMap = {
                                ":jediTaskID": file.jediTaskID,
                                ":datasetID": file.datasetID,
                                ":fileID": file.fileID,
                                ":attemptNr": file.attemptNr,
                                ":status": "running",  # type: ignore[dict-item]  # "NULL" sentinel, see spec_column.py
                                ":keepTrack": 1,
                            }
                            self.cur.execute(sqlJediFJ + comment, varMap)
                            res = self.cur.fetchone()
                            if res is not None:
                                if file.datasetID not in datasetContentsStat:
                                    datasetContentsStat[file.datasetID] = {
                                        "diff": 0,
                                        "cType": "hold",
                                    }
                                if job.jobStatus == "transferring":
                                    # increment nOnHold
                                    datasetContentsStat[file.datasetID]["diff"] += 1
                                else:
                                    # decrement nOnHold
                                    datasetContentsStat[file.datasetID]["diff"] -= 1
                        elif useJEDI and job.jobStatus == "merging" and file.type in ["log", "output"] and file.status != "nooutput":
                            # SQL to update JEDI files
                            varMap = {
                                ":fileID": file.fileID,
                                ":attemptNr": file.attemptNr,
                                ":datasetID": file.datasetID,
                                ":keepTrack": 1,
                                ":jediTaskID": file.jediTaskID,
                                ":status": "ready",  # type: ignore[dict-item]  # "NULL" sentinel, see spec_column.py
                                ":boundaryID": job.PandaID,
                                ":maxAttempt": file.attemptNr + 3,  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py
                            }
                            sqlJFile = "UPDATE ATLAS_PANDA.JEDI_Dataset_Contents SET status=:status,boundaryID=:boundaryID,maxAttempt=:maxAttempt"
                            for tmpKey in ["lfn", "GUID", "fsize", "checksum"]:
                                tmpVal = getattr(file, tmpKey)
                                if tmpVal == "NULL":
                                    if tmpKey in file._zeroAttrs:
                                        tmpVal = 0
                                    else:
                                        tmpVal = None
                                tmpMapKey = f":{tmpKey}"
                                sqlJFile += f",{tmpKey}={tmpMapKey}"
                                varMap[tmpMapKey] = tmpVal
                            sqlJFile += (
                                " WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID AND attemptNr=:attemptNr AND keepTrack=:keepTrack "
                            )
                            # update JEDI file
                            tmp_log.debug(sqlJFile + comment + str(varMap))
                            self.cur.execute(sqlJFile + comment, varMap)
                            nRow = self.cur.rowcount
                            if nRow == 1:
                                if file.datasetID not in datasetContentsStat:
                                    datasetContentsStat[file.datasetID] = {
                                        "diff": 0,
                                        "cType": "hold",
                                    }
                                datasetContentsStat[file.datasetID]["diff"] += 1
                        # update metadata in JEDI
                        if useJEDI and file.type in ["output", "log"] and extraInfo is not None:
                            varMap = {}
                            sqlFileMeta = ""
                            if "nevents" in extraInfo and file.lfn in extraInfo["nevents"]:
                                tmpKey = "nEvents"
                                tmpMapKey = f":{tmpKey}"
                                sqlFileMeta += f"{tmpKey}={tmpMapKey},"
                                varMap[tmpMapKey] = extraInfo["nevents"][file.lfn]
                            if "lbnr" in extraInfo and file.lfn in extraInfo["lbnr"]:
                                tmpKey = "lumiBlockNr"
                                tmpMapKey = f":{tmpKey}"
                                sqlFileMeta += f"{tmpKey}={tmpMapKey},"
                                varMap[tmpMapKey] = extraInfo["lbnr"][file.lfn]
                            if varMap != {}:
                                # update
                                varMap[":fileID"] = file.fileID
                                varMap[":attemptNr"] = file.attemptNr
                                varMap[":datasetID"] = file.datasetID
                                varMap[":jediTaskID"] = file.jediTaskID
                                varMap[":keepTrack"] = 1
                                sqlFileMeta = "UPDATE ATLAS_PANDA.JEDI_Dataset_Contents SET " + sqlFileMeta
                                sqlFileMeta = sqlFileMeta[:-1]
                                sqlFileMeta += (
                                    " WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                                    "AND attemptNr=:attemptNr AND keepTrack=:keepTrack "
                                )
                                tmp_log.debug(sqlFileMeta + comment + str(varMap))
                                self.cur.execute(sqlFileMeta + comment, varMap)
                    # loop over all JEDI datasets
                    tmpDatasetIDs = sorted(datasetContentsStat)
                    for tmpDatasetID in tmpDatasetIDs:
                        valMap = datasetContentsStat[tmpDatasetID]
                        diffNum = valMap["diff"]
                        cType = valMap["cType"]
                        # no difference
                        if diffNum == 0:
                            continue
                        # SQL to check lock
                        varMap = {":jediTaskID": job.jediTaskID, ":datasetID": tmpDatasetID}
                        sqlJediCL = (
                            "SELECT nFilesTobeUsed,nFilesOnHold,status FROM ATLAS_PANDA.JEDI_Datasets "
                            "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
                            "FOR UPDATE NOWAIT "
                        )
                        tmp_log.debug(sqlJediCL + comment + str(varMap))
                        self.cur.execute(sqlJediCL + comment, varMap)
                        # SQL to update dataset
                        varMap = {":jediTaskID": job.jediTaskID, ":datasetID": tmpDatasetID, ":diffNum": abs(diffNum)}
                        sqlJediDU = "UPDATE ATLAS_PANDA.JEDI_Datasets SET "
                        if cType == "hold":
                            if diffNum > 0:
                                sqlJediDU += "nFilesOnHold=nFilesOnHold+:diffNum "
                            else:
                                sqlJediDU += "nFilesOnHold=nFilesOnHold-:diffNum "
                        elif cType == "touse":
                            varMap[":status"] = "ready"  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py
                            sqlJediDU += "nFilesTobeUsed=nFilesTobeUsed+:diffNum,status=:status "
                        sqlJediDU += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
                        tmp_log.debug(sqlJediDU + comment + str(varMap))
                        self.cur.execute(sqlJediDU + comment, varMap)
                    # update job parameters
                    sqlJobP = "UPDATE ATLAS_PANDA.jobParamsTable SET jobParameters=:param WHERE PandaID=:PandaID"
                    varMap = {":PandaID": job.PandaID, ":param": job.jobParameters}  # type: ignore[dict-item]  # "NULL" sentinel, see spec_column.py
                    self.cur.execute(sqlJobP + comment, varMap)
                    updatedFlag = True
                    # update input
                    if useJEDI and job.jobStatus in ["transferring"]:
                        get_task_event_module(self).updateInputStatusJedi(job.jediTaskID, job.PandaID, job.jobStatus)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                # record status change in the same transaction as the update
                status_changed = updatedFlag and job.jobStatus != last_jobstatus
                if status_changed:
                    self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                # push status change after the commit
                try:
                    if status_changed:
                        self.push_job_status_message(job, job.PandaID, job.jobStatus)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                except Exception:
                    tmp_log.error("push_job_status_message in updateJob")
                return True
            except Exception as e:
                # roll back
                self._rollback(True)
                if iTry + 1 < nTry:
                    tmp_log.debug(f"retry : {iTry}")
                    time.sleep(random.randint(3, 10))
                    continue
                if self.is_no_wait_exception(e):
                    # resource busy and acquire with NOWAIT specified. Expected when another process holds the lock
                    tmp_log.debug("skipped with NOWAIT since resource is locked")
                else:
                    self.dump_error_message(tmp_log)
                return False
        # the retry above only continues while another attempt is left, so the last one
        # returns and this is not reached
        raise RuntimeError("updateJob reached the end of its retry loop without a result")

    # cleanup jumbo jobs
''',
    "tb": '''\
from pkg.proxy import Proxy


class TaskBuffer:
    def activateJobs(self, jobs):
        for job in jobs:
            job.jobStatus = "activated"

    def updateJobs(self, jobs, inJobsDefined, oldJobStatusList=None, extraInfo=None):
        proxy = Proxy()
        returns = []
        for idxJob, job in enumerate(jobs):
            if oldJobStatusList is not None and idxJob < len(oldJobStatusList):
                oldJobStatus = oldJobStatusList[idxJob]
            else:
                oldJobStatus = None
            if job.isJumbo:
                if job.jobStatus in ["defined", "assigned", "activated"]:
                    pass
                else:
                    if job.hasDone:
                        job.jobStatus = "finished"
                    else:
                        if job.pilotErrorCode in [1144, "1144"]:
                            job.jobStatus = "cancelled"
                        else:
                            job.jobStatus = "failed"
            if job.jobStatus in ["finished", "failed", "cancelled"]:
                ret = proxy.archiveJob(job, inJobsDefined, extraInfo=extraInfo)
            else:
                ret = proxy.updateJob(job, inJobsDefined, oldJobStatus=oldJobStatus, extraInfo=extraInfo)
            returns.append(ret)
        return returns
''',
    "callers": '''\
from pkg.tb import TaskBuffer

taskBufferIF = TaskBuffer()


def watch(libList):
    for prodUserName, datasetName, tmpFileSpec in libList:
        if tmpFileSpec.status == "failed":
            pandaJobSpecs = taskBufferIF.peekJobs([tmpFileSpec.PandaID], fromDefined=False, fromActive=False)
            pandaJobSpec = pandaJobSpecs[0]
            if pandaJobSpec is not None:
                taskBufferIF.updateJobs([pandaJobSpec], False)


def kill(job):
    job.jobStatus = "failed"
    taskBufferIF.updateJobs([job], False)


def merge(job):
    job.jobStatus = "merging"
    taskBufferIF.updateJobs([job], False)


def setup(job):
    job.jobStatus = "defined"
    taskBufferIF.updateJobs([job], True)


def activate(activate_jobs):
    for job in activate_jobs:
        if job.notDiscardEvents() and job.allOkEvents() and not EventServiceUtils.isEventServiceMerge(job):
            taskBufferIF.activateJobs([job])
            job.jobStatus = "finished"
            taskBufferIF.updateJobs([job], False)


def finish(ids):
    jobs = taskBufferIF.peekJobs(ids, fromDefined=False, fromArchived=False, fromWaiting=False)
    upJobs = []
    for job in jobs:
        if job.toKill:
            job.jobStatus = "failed"
        upJobs.append(job)
    taskBufferIF.updateJobs(upJobs, False)
''',
}


def test_a_text_whose_table_a_route_s_argument_picks_is_read_on_the_routes_that_run_it(tmp_path):
    """BJ-2 (AS-2c): updateJob 539 runs its jobsActive4 text only where ``inJobsDefined`` is False -- the routes
    through TaskBuffer.updateJobs that hand False: a job just peeked (its status unchanged, so the only-changed
    UPDATE puts none: the reader of values says so in the build, a stub here), a kill's ``failed`` (sent to
    archiveJob before the call), a merge's ``merging``, an activation's ``finished`` after a setter (the setter
    decides nothing), a finisher's appended jobs (``failed`` or unchanged).  The setup's ``defined`` goes by True to
    the jobsDefined4 text alone.  So the jobsActive4 text never runs with ``defined`` and may with ``merging``; the jobsDefined4 text
    may with ``defined``."""
    files = dict(_UPDATE_JOB)
    excluder, trees = _excluder(tmp_path, **files)
    # The reader of values' answers, as the build reads them: the peeked job's status unchanged (puts nothing); the
    # finisher's appended job assigned "failed" on its kill branch, unchanged on the other.
    put = {"pandaJobSpec.jobStatus": [], "job.jobStatus@finish": ["failed"]}
    excluder.changed_values = lambda file, func, at, chain: (
        put.get(ast.unparse(chain) + ("@finish" if getattr(func, "name", "") == "finish" else "")),
        "",
    )
    update = _function(trees["proxy"], "updateJob")
    call = next(
        node
        for node in ast.walk(update)
        if isinstance(node, ast.Call) and ast.unparse(node) == "self.cur.execute(sql1 + comment, varMap)"
    )
    status = ast.parse("job.jobStatus", mode="eval").body

    def by_own_text(table, value):
        sites = [
            node
            for node in ast.walk(update)
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.JoinedStr)
            and f"ATLAS_PANDA.{table} SET" in ast.unparse(node.value)
        ]
        assert len(sites) == 1
        return excluder.by_own_text("pkg/proxy.py", update, call, sites, [status], value, only_changed=True)

    assert [by_own_text("jobsActive4", one) for one in ("defined", "failed", "merging")] == [True, True, False]
    assert by_own_text("jobsDefined4", "defined") is False
    # Without the route's constant the setup's ``defined`` reaches the jobsActive4 text too: no route is skipped
    # where the caller hands the flag no constant.
    files["callers"] = files["callers"].replace("taskBufferIF.updateJobs([job], True)", "taskBufferIF.updateJobs([job], job.flag)")
    other, trees = _excluder(tmp_path / "second", **files)
    other.changed_values = excluder.changed_values
    update = _function(trees["proxy"], "updateJob")
    call = next(
        node
        for node in ast.walk(update)
        if isinstance(node, ast.Call) and ast.unparse(node) == "self.cur.execute(sql1 + comment, varMap)"
    )
    sites = [
        node
        for node in ast.walk(update)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.JoinedStr)
        and "ATLAS_PANDA.jobsActive4 SET" in ast.unparse(node.value)
    ]
    assert other.by_own_text("pkg/proxy.py", update, call, sites, [status], "defined", only_changed=True) is False
