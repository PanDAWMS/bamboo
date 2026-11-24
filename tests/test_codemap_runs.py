"""Where runs start, and the history rows written in the same pass as an arm -- ``codemap.panda.runs``."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, reach, trace
from bamboo.codemap.gates import history_pairs_resolve
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    COPY_BEFORE,
    COPY_ROW,
    COPY_UNREAD,
    HANDED_BOUND,
    HANDED_DEFAULT,
    HANDED_EXPRESSION,
    HISTORY_AFTER,
    HISTORY_BEFORE,
    HISTORY_CARRIES_OWN,
    HISTORY_CARRIES_PRIOR,
    HISTORY_ROW_CAN,
    HISTORY_ROW_SAME,
    REWRITE_COLUMNS_UNRECORDED,
    REWRITE_NOT_ATTRIBUTE,
    REWRITE_ROW_KEY,
    REWRITE_RUN_TIME_COLUMNS,
    REWRITE_STATEMENT_UNREAD,
    REWRITE_UNPLACED,
    RUN_KEY_TIME,
    Anchor,
    Branch,
    EntityNode,
    FunctionPrintsNode,
    HistoryPair,
    HistoryRekey,
    JunctionNode,
    KeyStop,
    MapFragment,
    RunHanded,
    RunKey,
    RunRef,
    SkeletonHole,
    SourceModule,
)
from bamboo.codemap.panda import (
    attribution,
    heldfrom,
    keycolumns,
    rewrites,
    runs,
    sql,
    sqltext,
)
from bamboo.codemap.panda import objects as panda_objects
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite

PACKAGE = "pkg"

SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobStatus")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def pack(self, values):
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    def set_failed(self):
        self.jobStatus = "failed"


class JediDatasetSpec:
    pass
"""

PROXY = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper
from pandaserver.config import panda_config

from pkg.spec import JobSpec

_logger = None


class DBProxy:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})

    def archiveJob(self, job: JobSpec, other: JobSpec, c):
        tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")  # R0
        tmp_log.debug("start")  # P0
        if c:
            job.jobStatus = "failed"  # A1
        else:
            job.jobStatus = "finished"  # A2
        self.note_change(job.PandaID, job.jobStatus)  # H1
        self.note_change(other.PandaID, other.jobStatus)  # H2

    def update(self, job: JobSpec, c):
        if c:
            job.jobStatus = "running"  # A3
        self.note_change(job.PandaID, job.jobStatus)  # H3

    def loop(self, jobs):
        for job in jobs:
            self.note_change(job.PandaID, "sent")  # H4
            job.jobStatus = "sent"  # A4

    def set_status(self, job):
        job.jobStatus = "holding"  # A5

    def run(self, job: JobSpec):
        tmp_log = LogWrapper(_logger, "<PandaID={0}>".format(job.PandaID))  # R1
        tmp_log.debug("run")
        self.set_status(job)  # C1
        self.archive_history(job)  # C2

    def archive_history(self, job):
        self.note_change(job.PandaID, job.jobStatus)  # H5

    def handed(self, job, pool):
        job.jobStatus = "closed"  # A6
        pool.submit(self.archive_history, job)  # C3

    def dataset(self, ds):
        ds.status = "done"  # D1
        self.note_change(1, "x")

    def archive_all(self, jobs):
        done = []
        for job in jobs:  # B1
            done.append(job)  # B2
        for one in done:  # B3
            self.note_change(one.PandaID, one.jobStatus)  # H6

    def held_back(self, job, c):
        job.jobStatus = "paused"  # TK_ARM1
        if c:
            return
        self.note_change(job.PandaID, job.jobStatus)  # TK_H1

    def maybe_note(self, job):
        if job.jobStatus != "queued":
            self.note_change(job.PandaID, job.jobStatus)

    def always_note(self, job):
        self.note_change(job.PandaID, job.jobStatus)

    def via(self, job):
        job.jobStatus = "queued"  # TK_ARM2
        self.maybe_note(job)  # TK_H2
        self.always_note(job)  # TK_H3

    def lower_raises(self, job, c):
        job.jobStatus = "broken"  # TK_ARM3
        if c:
            raise RuntimeError("bad")

    def upper(self, job, c):
        self.lower_raises(job, c)  # TK_UP
        self.note_change(job.PandaID, job.jobStatus)  # TK_H4

    def kill_job(self, code):
        self.conn.begin()  # TK_BEGIN
        updated = False
        for table in ("jobsDefined4", "jobsActive4"):
            job = JobSpec()
            if code:
                continue
            job.jobStatus = "closed"  # TK_ARM4
            updated = True
            break
        if updated:
            self.note_change(job.PandaID, job.jobStatus)  # TK_H5
        self._commit()  # TK_COMMIT

    def close_all(self, jobs):
        for job in jobs:
            job.jobStatus = "done"  # TK_ARM5
        self.note_change(job.PandaID, job.jobStatus)  # TK_H6

    def gated_note(self, panda_id, status, info=None, extra={}, now=True):
        if not hasattr(panda_config, "record_statuschange") or panda_config.record_statuschange is not True:  # TK_CFG
            return
        if info is not None:
            status = info.jobStatus
        elif extra is not None:
            status = extra.get("jobStatus", status)
        else:
            return
        if now:
            self.note_change(panda_id, status)

    def kick(self, panda_id):
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:newStatus WHERE PandaID=:PandaID AND jobStatus=:oldStatus"
        varMap = {}
        varMap[":PandaID"] = panda_id
        varMap[":oldStatus"] = "running"
        varMap[":newStatus"] = "holding"  # TK_ARM6
        self.cur.execute(sql, varMap)
        nRow = self.cur.rowcount
        if nRow > 0:
            self.note_change(panda_id, "holding")  # TK_H7

    def activate(self, panda_id):
        for iTry in range(3):
            updatedFlag = False
            try:
                sqlJ = "UPDATE ATLAS_PANDA.jobsDefined4 SET jobStatus=:newStatus WHERE PandaID=:PandaID AND jobStatus=:oldStatus"
                varMap = {}
                varMap[":PandaID"] = panda_id
                varMap[":oldStatus"] = "assigned"
                varMap[":newStatus"] = "activated"  # TK_ARM_BJ1
                self.cur.execute(sqlJ, varMap)
                n = self.cur.rowcount
                if n == 0:
                    pass
                else:
                    updatedFlag = True
                if updatedFlag:
                    self.note_change(panda_id, "activated")  # TK_H_BJ1
                if not self._commit():
                    raise RuntimeError("Commit error")
                return True
            except Exception:
                self._rollback()
                if iTry + 1 < 3:
                    continue
                return False

    def activate_moved(self, job: JobSpec, allOK):
        for iTry in range(3):
            updatedFlag = False
            try:
                if allOK:
                    job.jobStatus = "activated"  # TK_ARM_BJ3
                    sql1 = "DELETE FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID AND jobStatus=:oldJobStatus1"
                    varMap = {}
                    varMap[":PandaID"] = job.PandaID
                    varMap[":oldJobStatus1"] = "assigned"
                    self.cur.execute(sql1, varMap)
                    n = self.cur.rowcount
                    if n == 0:
                        pass
                    else:
                        sql2 = f"INSERT INTO ATLAS_PANDA.jobsActive4 ({JobSpec.columnNames()}) {JobSpec.bindValuesExpression()}"
                        self.cur.execute(sql2, job.valuesMap())
                        updatedFlag = True
                else:
                    sqlJ = f"UPDATE ATLAS_PANDA.jobsDefined4 SET {job.bindUpdateChangesExpression()} " + "WHERE PandaID=:PandaID"
                    varMap = job.valuesMap(onlyChanged=True)
                    varMap[":PandaID"] = job.PandaID
                    self.cur.execute(sqlJ, varMap)
                    n = self.cur.rowcount
                    if n == 0:
                        pass
                    else:
                        updatedFlag = True
                if updatedFlag:
                    self.note_change(job.PandaID, job.jobStatus)  # TK_H_BJ3
                if not self._commit():
                    raise RuntimeError("Commit error")
                return True
            except Exception:
                self._rollback()
                if iTry + 1 < 3:
                    continue
                return False

    def keepJob(self, job: JobSpec) -> bool:
        comment = " /* DBProxy.keepJob */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID}")
        tmp_log.debug("start")
        # set status
        job.jobStatus = "waiting"  # TK_ARM_BJ5
        sql1 = f"UPDATE ATLAS_PANDA.jobsDefined4 SET {job.bindUpdateChangesExpression()} "
        sql1 += "WHERE PandaID=:PandaID AND (jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2) AND commandToPilot IS NULL"
        # time information
        job.modificationTime = naive_utcnow()
        job.stateChangeTime = job.modificationTime
        nTry = 3
        for iTry in range(nTry):
            # reset for each attempt since a failed attempt is rolled back
            updatedFlag = False
            try:
                # begin transaction
                self.conn.begin()
                # update
                varMap = job.valuesMap(onlyChanged=True)
                varMap[":PandaID"] = job.PandaID
                varMap[":oldJobStatus1"] = "assigned"
                varMap[":oldJobStatus2"] = "defined"
                self.cur.execute(sql1 + comment, varMap)
                n = self.cur.rowcount
                if n == 0:
                    # already killed
                    tmp_log.debug("Not found")
                else:
                    # update files
                    for file in job.Files:
                        sqlF = f"UPDATE ATLAS_PANDA.filesTable4 SET {file.bindUpdateChangesExpression()}" + "WHERE row_ID=:row_ID"
                        varMap = file.valuesMap(onlyChanged=True)
                        if varMap != {}:
                            varMap[":row_ID"] = file.row_ID
                            self.cur.execute(sqlF + comment, varMap)
                    # update parameters
                    sqlJob = "UPDATE ATLAS_PANDA.jobParamsTable SET jobParameters=:param WHERE PandaID=:PandaID"
                    varMap = {}
                    varMap[":PandaID"] = job.PandaID
                    varMap[":param"] = job.jobParameters
                    self.cur.execute(sqlJob + comment, varMap)
                    updatedFlag = True
                # record status change in the same transaction as the update
                if updatedFlag:
                    self.note_change(job.PandaID, job.jobStatus)  # TK_H_BJ5
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                # push status change after the commit
                try:
                    if updatedFlag:
                        self.push_job_status_message(job, job.PandaID, job.jobStatus)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                except Exception:
                    tmp_log.error("push_job_status_message in keepJob")
                return True
            except Exception:
                # roll back
                self._rollback()
                if iTry + 1 < nTry:
                    tmp_log.debug(f"retry : {iTry}")
                    time.sleep(random.randint(10, 20))
                    continue
                # dump error
                self.dump_error_message(tmp_log)
                return False
        # the retry above only continues while another attempt is left, so the last one
        # returns and this is not reached
        raise RuntimeError("keepJob reached the end of its retry loop without a result")

    # reset job in jobsActive

    def activateJob(self, job: JobSpec) -> bool:
        comment = " /* DBProxy.activateJob */"
        if job is None:
            tmp_id = None
        else:
            tmp_id = job.PandaID
        tmp_log = self.create_tagged_logger(comment, f"PandaID={tmp_id}")
        if job is None:
            tmp_log.debug("skip job=None")
            return True
        tmp_log.debug("start")
        sql0 = "SELECT row_ID FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID AND type=:type AND NOT status IN (:status1,:status2) "
        sql1 = "DELETE FROM ATLAS_PANDA.jobsDefined4 "
        sql1 += "WHERE PandaID=:PandaID AND (jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2) AND commandToPilot IS NULL"
        sql2 = f"INSERT INTO ATLAS_PANDA.jobsActive4 ({JobSpec.columnNames()}) "
        sql2 += JobSpec.bindValuesExpression()
        # host and time information
        job.modificationTime = naive_utcnow()
        # set stateChangeTime for defined->activated but not for assigned->activated
        if job.jobStatus in ["defined"]:
            job.stateChangeTime = job.modificationTime
        nTry = 3
        to_push = False
        for iTry in range(nTry):
            # reset for each attempt since a failed attempt is rolled back
            updatedFlag = False
            try:
                # check if all files are ready
                allOK = True
                for file in job.Files:
                    if file.type == "input" and file.status not in ["ready", "cached"]:
                        allOK = False
                        break
                # begin transaction
                self.conn.begin()
                # check all inputs are ready
                varMap: dict[str, Any] = {}
                varMap[":type"] = "input"
                varMap[":status1"] = "ready"
                varMap[":status2"] = "cached"
                varMap[":PandaID"] = job.PandaID
                self.cur.arraysize = 100
                self.cur.execute(sql0 + comment, varMap)
                res = self.cur.fetchall()
                if len(res) == 0 or allOK:
                    # check resource share
                    job.jobStatus = "activated"  # TK_ARM_BJ6

                    # delete
                    varMap = {}
                    varMap[":PandaID"] = job.PandaID
                    varMap[":oldJobStatus1"] = "assigned"
                    varMap[":oldJobStatus2"] = "defined"
                    self.cur.execute(sql1 + comment, varMap)
                    n = self.cur.rowcount
                    if n == 0:
                        # already killed or activated
                        tmp_log.debug("Job not found to activate")
                    else:
                        # insert
                        self.cur.execute(sql2 + comment, job.valuesMap())
                        # update files
                        for file in job.Files:
                            sqlF = f"UPDATE ATLAS_PANDA.filesTable4 SET {file.bindUpdateChangesExpression()}" + "WHERE row_ID=:row_ID"
                            varMap = file.valuesMap(onlyChanged=True)
                            if varMap != {}:
                                varMap[":row_ID"] = file.row_ID
                                tmp_log.debug(sqlF + comment + str(varMap))
                                self.cur.execute(sqlF + comment, varMap)
                        # job parameters
                        sqlJob = "UPDATE ATLAS_PANDA.jobParamsTable SET jobParameters=:param WHERE PandaID=:PandaID"
                        varMap = {}
                        varMap[":PandaID"] = job.PandaID
                        varMap[":param"] = job.jobParameters
                        self.cur.execute(sqlJob + comment, varMap)
                        updatedFlag = True
                        to_push = job.is_push_job()
                else:
                    # update job
                    sqlJ = (
                        f"UPDATE ATLAS_PANDA.jobsDefined4 SET {job.bindUpdateChangesExpression()} "
                    ) + "WHERE PandaID=:PandaID AND (jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2)"
                    varMap = job.valuesMap(onlyChanged=True)
                    varMap[":PandaID"] = job.PandaID
                    varMap[":oldJobStatus1"] = "assigned"
                    varMap[":oldJobStatus2"] = "defined"
                    tmp_log.debug(sqlJ + comment + str(varMap))
                    self.cur.execute(sqlJ + comment, varMap)
                    n = self.cur.rowcount
                    if n == 0:
                        # already killed or activated
                        tmp_log.debug("Job not found to update")
                    else:
                        # update files
                        for file in job.Files:
                            sqlF = f"UPDATE ATLAS_PANDA.filesTable4 SET {file.bindUpdateChangesExpression()}" + "WHERE row_ID=:row_ID"
                            varMap = file.valuesMap(onlyChanged=True)
                            if varMap != {}:
                                varMap[":row_ID"] = file.row_ID
                                tmp_log.debug(sqlF + comment + str(varMap))
                                self.cur.execute(sqlF + comment, varMap)
                        # job parameters
                        sqlJob = "UPDATE ATLAS_PANDA.jobParamsTable SET jobParameters=:param WHERE PandaID=:PandaID"
                        varMap = {}
                        varMap[":PandaID"] = job.PandaID
                        varMap[":param"] = job.jobParameters
                        self.cur.execute(sqlJob + comment, varMap)
                        updatedFlag = True
                # record status change in the same transaction as the move or update
                if updatedFlag:
                    self.note_change(job.PandaID, job.jobStatus)  # TK_H_BJ6
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                self.push_job_status_message(job, job.PandaID, job.jobStatus)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                # push job
                if to_push:
                    mb_proxy_queue = self.get_mb_proxy("panda_pilot_queue")
                    mb_proxy_topic = self.get_mb_proxy("panda_pilot_topic")
                    if mb_proxy_queue and mb_proxy_topic:
                        tmp_log.debug("push job")
                        srv_msg_utils.send_job_message(mb_proxy_queue, mb_proxy_topic, job.jediTaskID, job.PandaID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    else:
                        tmp_log.debug("message queue/topic not configured")
                tmp_log.debug("done")
                return True
            except Exception:
                # roll back
                self._rollback()
                if iTry + 1 < nTry:
                    tmp_log.debug(f"retry: {iTry}")
                    time.sleep(random.randint(10, 20))
                    continue
                self.dump_error_message(tmp_log)
                return False
        # the retry above only continues while another attempt is left, so the last one
        # returns and this is not reached
        raise RuntimeError("activateJob reached the end of its retry loop without a result")

    # send job to jobsWaiting

    def reset_defined(self, panda_id):
        try:
            sql1 = "UPDATE ATLAS_PANDA.jobsDefined4 SET jobStatus=:newStatus WHERE PandaID=:PandaID AND jobStatus=:oldStatus"
            varMap = {}
            varMap[":PandaID"] = panda_id
            varMap[":oldStatus"] = "assigned"
            varMap[":newStatus"] = "defined"  # TK_ARM_BJ2
            self.cur.execute(sql1, varMap)
            retU = self.cur.rowcount
            job = None
            if retU == 0:
                pass
            else:
                sql2 = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID"
                varMap = {}
                varMap[":PandaID"] = panda_id
                self.cur.execute(sql2, varMap)
                res = self.cur.fetchone()
                if res is None:
                    raise RuntimeError("Not found for SELECT")
                job = JobSpec()
                job.pack(res)
            if job is not None:
                self.note_change(job.PandaID, job.jobStatus)  # TK_H_BJ2
            if not self._commit():
                raise RuntimeError("Commit error")
            return job
        except Exception:
            self._rollback()
            return None

    def kick_all(self, panda_ids):
        sql = "UPDATE ATLAS_PANDA.jobsActive4 "
        sql += "SET jobStatus='holding' WHERE PandaID=:PandaID"  # TK_ARM8
        for panda_id in panda_ids:
            varMap = {}
            varMap[":PandaID"] = panda_id
            self.cur.execute(sql, varMap)
            nRow = self.cur.rowcount
            if nRow > 0:
                self.note_change(panda_id, "holding")  # TK_H10

    def reactivate(self, rows):
        sqlTU = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:newStatus WHERE PandaID=:PandaID AND jobStatus=:oldStatus"
        nRow = 0
        for panda_id, frozen_time in rows:
            varMap = {}
            varMap[":PandaID"] = panda_id
            varMap[":oldStatus"] = "pending"
            varMap[":newStatus"] = "activated"  # TK_ARM9
            self.cur.execute(sqlTU, varMap)
            tmpRow = self.cur.rowcount
            nRow += tmpRow
            if tmpRow > 0:
                self.note_change(panda_id, "activated")  # TK_H11
        return nRow

    def reactivate_next(self, rows):
        sqlTU = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:newStatus WHERE PandaID=:PandaID AND jobStatus=:oldStatus"
        for panda_id, next_id in rows:
            varMap = {}
            varMap[":PandaID"] = panda_id
            varMap[":oldStatus"] = "pending"
            varMap[":newStatus"] = "activated"  # TK_ARM10
            self.cur.execute(sqlTU, varMap)
            panda_id = next_id
            self.note_change(panda_id, "activated")  # TK_H12

    def dispatch(self, rows):
        ids = []
        for panda_id, label in rows:
            ids.append(panda_id)
        sqlJ = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:newJobStatus WHERE PandaID=:PandaID AND jobStatus=:oldJobStatus"
        for index, panda_id in enumerate(ids):
            varMap = {":PandaID": panda_id, ":newJobStatus": "sent", ":oldJobStatus": "activated"}  # TK_ARM11
            self.cur.execute(sqlJ, varMap)
            retU = self.cur.rowcount
            if retU != 0:
                self.note_change(panda_id, "sent")  # TK_H13

    def kill_noted(self, job):
        job.jobStatus = "killed"  # TK_ARM7
        self.gated_note(job.PandaID, job.jobStatus, info=job)  # TK_H8
        self.gated_note(job.PandaID, job.jobStatus, info=job, now=False)  # TK_H9

    def kill_mapped(self, job, site, job_info):
        job.jobStatus = "killed"  # TK_ARM24
        self.gated_note(job.PandaID, job.jobStatus, extra={"jobStatus": job.jobStatus, "computingSite": site})  # TK_H24
        self.gated_note(job.PandaID, job.jobStatus, extra=job_info)  # TK_H25

    def finish(self, job: JobSpec):
        job.jobStatus = "finished"  # A9
        self.archive_all([job])  # C4

    def kill(self, panda_id):
        var_map = {}
        var_map[":PandaID"] = panda_id
        var_map[":jobStatus"] = "cancelled"  # A10
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)
        self.note_change(panda_id, "cancelled")  # H7

    def peek(self, panda_id):
        job = JobSpec()
        job.jobStatus = "closed"  # A11
        return 1

    def close(self, job: JobSpec):
        self.peek(job.PandaID)  # C5
        self.note_change(job.PandaID, "closed")  # H8

    def hold(self, job: JobSpec):
        job.set_failed()  # A12
        self.note_change(job.PandaID, "failed")  # H9

    def lock(self, panda_id):
        var_map = {}
        var_map[":PandaID"] = panda_id
        var_map[":jobStatus"] = "locked"  # A13
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)

    def refine(self, panda_id):
        self.lock(panda_id)  # C6
        holder = Holder()
        holder.extract(panda_id)  # X1
        self.note_change(holder.job.PandaID, "locked")  # H10

    def archive_main(self, job: JobSpec):
        job.jobStatus = "finished"  # TK_ARM14
        self.cur.execute("DELETE FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        n = self.cur.rowcount
        if n == 0:
            raise RuntimeError("already deleted")
        else:
            sql2 = f"INSERT INTO ATLAS_PANDA.jobsArchived4 ({JobSpec.columnNames()}) {JobSpec.bindValuesExpression()}"
            self.cur.execute(sql2, job.valuesMap())  # TK_SAVE14
        self.note_change(job.PandaID, job.jobStatus)  # TK_H15

    def update_changed(self, job: JobSpec, criteria):
        updatedFlag = False
        if criteria == {}:
            return False
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res_last_jobstatus = self.cur.fetchall()
        last_jobstatus = None
        for (js,) in res_last_jobstatus:
            last_jobstatus = js
            break
        sql1 = f"UPDATE ATLAS_PANDA.jobsActive4 SET {job.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        varMap = job.valuesMap(onlyChanged=True)
        varMap[":PandaID"] = job.PandaID
        self.cur.execute(sql1, varMap)
        n = self.cur.rowcount
        if n == 0:
            updatedFlag = False
        else:
            updatedFlag = True
        status_changed = updatedFlag and job.jobStatus != last_jobstatus
        if status_changed:  # TK_IF17
            self.note_change(job.PandaID, job.jobStatus)

    def set_running(self, job: JobSpec, criteria):
        job.jobStatus = "running"  # TK_ARM16
        self.update_changed(job, criteria)  # TK_H17

    def update_flagged(self, job: JobSpec, criteria):
        if criteria == {}:
            return False
        statusUpdated = False
        self.cur.execute("SELECT jobStatus,modificationTime FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res = self.cur.fetchone()
        if res is not None:
            statusInDB, frozenTime = res
            if statusInDB != job.jobStatus:
                statusUpdated = True
        sqlU = f"UPDATE ATLAS_PANDA.jobsActive4 SET {job.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        varMap = {":PandaID": job.PandaID}
        for key, value in job.valuesMap(onlyChanged=True).items():
            varMap[key] = value
        self.cur.execute(sqlU, varMap)
        nRows = self.cur.rowcount
        if nRows > 0:  # TK_IF19A
            if statusUpdated:  # TK_IF19B
                self.note_change(job.PandaID, job.jobStatus)

    def update_flagged_held(self, job: JobSpec, criteria):
        with self.conn:
            return self.update_flagged(job, criteria)

    def set_holding(self, job: JobSpec, criteria):
        job.jobStatus = "holding"  # TK_ARM18
        self.update_flagged_held(job, criteria)  # TK_H19

    def update_other(self, job: JobSpec):
        changed = False
        self.cur.execute("SELECT modificationTime FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res = self.cur.fetchone()
        if res is not None:
            (timeInDB,) = res
            if timeInDB != job.modificationTime:
                changed = True
        sqlU = f"UPDATE ATLAS_PANDA.jobsActive4 SET {job.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        self.cur.execute(sqlU, job.valuesMap(onlyChanged=True))
        if changed:
            self.note_change(job.PandaID, job.jobStatus)

    def set_closed(self, job: JobSpec):
        job.jobStatus = "closed"  # TK_ARM20
        self.update_other(job)  # TK_H20

    def set_site_running(self, job: JobSpec, criteria):
        job.computingSite = "CERN"  # TK_ARM21
        self.update_changed(job, criteria)  # TK_H21

    def set_status_sql(self, panda_id):
        varMap = {":PandaID": panda_id, ":jobStatus": "closed"}  # TK_SQL22
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", varMap)

    def update_both(self, job: JobSpec, criteria):
        self.update_changed(job, criteria)
        self.set_status_sql(job.PandaID)

    def set_mixed(self, job: JobSpec, criteria):
        job.jobStatus = "running"  # TK_ARM22
        self.update_both(job, criteria)  # TK_H22

    def set_status_sql_noted(self, panda_id):
        varMap = {":PandaID": panda_id, ":jobStatus": "closed"}  # TK_SQL23
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", varMap)
        nRow = self.cur.rowcount
        if nRow > 0:  # TK_IF23
            self.note_change(panda_id, "closed")

    def update_both_noted(self, job: JobSpec, criteria):
        self.update_changed(job, criteria)
        self.set_status_sql_noted(job.PandaID)

    def set_mixed_noted(self, job: JobSpec, criteria):
        job.jobStatus = "running"  # TK_ARM23
        self.update_both_noted(job, criteria)  # TK_H23


class Holder:
    def extract(self, panda_id):
        job = JobSpec()
        job.PandaID = panda_id
        self.job = job
"""

WATCHER = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy
from pkg.spec import JobSpec

_logger = None


class Watcher:
    def __init__(self, pandaID):
        self.logger = LogWrapper(_logger, str(pandaID))  # W0

    def run(self, job: JobSpec, proxy: DBProxy):
        self.logger.debug("watching")  # W1
        job.jobStatus = "failed"  # A7
        proxy.note_change(job.PandaID, job.jobStatus)  # W2


class Rebinder:
    def __init__(self):
        self.logger = LogWrapper(_logger, "fixed")

    def reset(self):
        self.logger = LogWrapper(_logger, None)

    def run(self, job: JobSpec, proxy: DBProxy):
        self.logger.debug("rebinding")
        job.jobStatus = "failed"  # A8
        proxy.note_change(job.PandaID, job.jobStatus)
"""

FLAGS = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Flags(DBProxy):
    def set_diag(self, job: JobSpec, append=False):
        if append:
            job.jobStatus = "appended"  # F1
        else:
            job.jobStatus = "set"  # F2

    def plain(self, job: JobSpec):
        self.set_diag(job)
        self.note_change(job.PandaID, job.jobStatus)  # G1

    def appending(self, job: JobSpec):
        self.set_diag(job, True)
        self.note_change(job.PandaID, job.jobStatus)  # G2

    def forward(self, job: JobSpec, flag):
        self.set_diag(job, append=flag)

    def forwarding(self, job: JobSpec):
        self.forward(job, False)
        self.note_change(job.PandaID, job.jobStatus)  # G3

    def via_true(self, job: JobSpec):
        self.set_diag(job, True)

    def via_plain(self, job: JobSpec):
        self.set_diag(job)

    def top(self, job: JobSpec):
        self.via_true(job)
        self.via_plain(job)
        self.note_change(job.PandaID, job.jobStatus)  # G4

    def peek_one(self, job: JobSpec, for_anal=False):
        if for_anal:
            return None
        job.jobStatus = "unknown"  # F3
        return job

    def analysed(self, job: JobSpec):
        self.peek_one(job, for_anal=True)
        self.note_change(job.PandaID, job.jobStatus)  # G5
"""

MARKS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper
from pandacommon.pandalogger.logger_utils import make_logger

from pandajedi.jedicore.MsgWrapper import MsgWrapper

_logger = None


def marks(task, n):
    a = MsgWrapper(_logger)
    b = make_logger(_logger)
    c = LogWrapper(_logger, None)
    d = LogWrapper(_logger)
    e = MsgWrapper(_logger, token=f"<jediTaskID={task.jediTaskID} n={n}>")  # M0
    a.debug("1")
    b.debug("2")
    c.debug("3")
    d.debug("4")
    e.debug("5")
"""


TURNS = """\
from pandajedi.jedicore.MsgWrapper import MsgWrapper

_logger = None


def feed(tasks):
    head = MsgWrapper(_logger)
    head.debug("start")
    for task in tasks:  # L0
        tmpLog = MsgWrapper(_logger, f"<jediTaskID={task.jediTaskID}>")  # T0
        tmpLog.debug("turn")
        if task.done:
            continue
        tmpLog.debug("end")
"""


#: The tables the spec classes hold, as the build learns them (EntityNode.spec_class).
ENTITIES = [
    EntityNode(
        name="jobsactive4",
        map_id="m",
        derived_from="v",
        spec_class="JobSpec",
        tables=["jobsActive4"],
    ),
    EntityNode(
        name="jedi_tasks",
        map_id="m",
        derived_from="v",
        spec_class="JediTaskSpec",
        tables=["JEDI_Tasks"],
    ),
]


def _line(text: str, marker: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(text.splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found


def _build(
    tmp_path: Path,
    arms: list[tuple[str, str, str, str]],
    entities: list[EntityNode] | None = None,
    read_rows: bool = False,
    **files: str,
) -> MapFragment:
    """Read *files* as the build does, with one junction per (file, owner, marker, subject) of *arms*, and the
    tables *entities* (:data:`ENTITIES` where none) hold; with *read_rows*, the keys read a binding as a statement's
    rows as the build does (the read sites, the guards' value reader)."""
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    modules = []
    for name, text in files.items():
        (root / f"{name}.py").write_text(text)
        # The process's one tree for the file, as the build reads it (``calls.parsed``).
        _source, tree = calls_mod.parsed(root / f"{name}.py")
        modules.append(
            SourceModule(
                package=PACKAGE,
                rel_path=f"{PACKAGE}/{name}.py",
                tree=tree,
                source=text,
                blob_sha=blob_sha(text),
            )
        )
    roots = {PACKAGE: root}
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        nodes = [
            FunctionPrintsNode(
                name=f"m:{found.owner}",
                map_id="m",
                derived_from="v",
                owner=found.owner,
                cls=found.cls,
                function=found.func.name,
                count=len(found.statements),
                statements=found.statements,
                anchor=Anchor(
                    package=PACKAGE,
                    file=found.file,
                    line_start=found.func.lineno,
                    line_end=found.func.end_lineno,
                ),
            )
            for found in trace.function_prints(
                roots, [module.rel_path for module in modules], calls
            )
        ]
        junctions = []
        for name, owner, marker, subject in arms:
            line = _line(files[name], marker)
            junctions.append(
                JunctionNode(
                    name=f"m:{owner}:{marker}",
                    map_id="m",
                    derived_from="v",
                    subject=subject,
                    owner=f"{PACKAGE}/{name}.py::{owner}",
                    anchor=Anchor(
                        package=PACKAGE, file=f"{PACKAGE}/{name}.py", line_start=line
                    ),
                    branches=[Branch(outcome=marker, line=line)],
                )
            )
        fragment = MapFragment(
            map_id="m",
            derived_from="v",
            entities=[
                one.model_copy() for one in (ENTITIES if entities is None else entities)
            ],
            junctions=junctions,
            function_prints=nodes,
            reach_graph=reach.graph(calls, "m", "v", _DatabaseLeaves()),
        )
        panda_objects.attach(fragment, modules, calls)
        row_items = None
        if read_rows:
            attributor = attribution.SpecAttributor(
                progress.spec_attributes(modules), attribution.class_bases(modules)
            )
            attributor.learn_table_classes(modules)
            fragment.read_sites = sqlwrite.read_site_nodes(
                sqlwrite.read_side(modules, attributor, calls).statements, "m", "v"
            )
            values = heldfrom.value_reader(
                junctions,
                fragment.read_sites,
                {module.rel_path: module.tree for module in modules},
                calls,
                reach.ReachGraph(fragment.reach_graph),
            )
            assert values is not None
            row_items = values.binding_rows
        runs.attach(fragment, modules, calls, row_items)
    return fragment


def _branch(fragment: MapFragment, marker: str) -> Branch:
    (branch,) = [
        b for j in fragment.junctions for b in j.branches if b.outcome == marker
    ]
    return branch


def _proxy(tmp_path: Path, *markers: tuple[str, str]) -> MapFragment:
    arms = [("proxy", owner, marker, "JobSpec.jobStatus") for owner, marker in markers]
    return _build(tmp_path, arms, spec=SPEC, proxy=PROXY)


def test_a_writer_is_found_by_what_its_sql_inserts_into_not_by_its_name(
    tmp_path: Path,
) -> None:
    fragment = _proxy(tmp_path)
    rows = {row.owner: row for row in fragment.reach_graph}
    archive = rows["pkg/proxy.py::DBProxy.archiveJob"]
    assert [(held.line, held.subject) for held in archive.history] == [
        (_line(PROXY, "H1"), "JobSpec.jobStatus"),
        (_line(PROXY, "H2"), "JobSpec.jobStatus"),
    ]
    # The writer itself and a function calling nothing that writes have none.
    assert rows["pkg/proxy.py::DBProxy.note_change"].history == []
    assert rows["pkg/proxy.py::DBProxy.set_status"].history == []


def test_a_history_call_records_the_arms_that_reach_it_and_a_way_past_them(
    tmp_path: Path,
) -> None:
    fragment = _proxy(
        tmp_path,
        ("DBProxy.archiveJob", "A1"),
        ("DBProxy.archiveJob", "A2"),
        ("DBProxy.update", "A3"),
    )
    rows = {row.owner: row for row in fragment.reach_graph}
    (first, _second) = rows["pkg/proxy.py::DBProxy.archiveJob"].history
    assert (first.values, first.passed) == (["A1", "A2"], False)
    (only,) = rows["pkg/proxy.py::DBProxy.update"].history
    assert (only.values, only.passed) == (["A3"], True)
    # update prints nothing, so its runs have no node to be on.
    (pair,) = _branch(fragment, "A3").history or []
    assert (pair.runs, pair.run_hole) == ([], runs.RUN_NO_PRINTS)


def test_a_pair_says_whether_its_call_runs_on_every_way_and_writes_on_every_way_through_it(
    tmp_path: Path,
) -> None:
    """A history pair is reachable; *taken* says the call runs on every way of the pass after the arm (``archiveJob``'s
    ``note_change`` below both arms; not ``held_back``'s, which a ``return`` under a test can skip), and
    *writes_taken* that the call writes on every way through it (``note_change`` inserts, ``always_note`` calls it on
    every way; ``maybe_note`` only under a test)."""
    fragment = _proxy(
        tmp_path, ("DBProxy.archiveJob", "A1"), ("DBProxy.held_back", "TK_ARM1"), ("DBProxy.via", "TK_ARM2")
    )
    same, _another = _branch(fragment, "A1").history or []
    assert (same.call, same.taken, same.writes_taken) == (_line(PROXY, "H1"), True, True)
    (held,) = _branch(fragment, "TK_ARM1").history or []
    assert (held.call, held.taken, held.writes_taken) == (_line(PROXY, "TK_H1"), False, True)
    by_call = {pair.call: (pair.taken, pair.writes_taken) for pair in _branch(fragment, "TK_ARM2").history or []}
    assert by_call == {_line(PROXY, "TK_H2"): (True, False), _line(PROXY, "TK_H3"): (True, True)}


def test_a_pair_under_a_test_of_its_arm_s_statement_s_row_count_is_taken_where_the_write_landed(
    tmp_path: Path,
) -> None:
    """kickExhaustedTasks_JEDI's shape: the history call runs under ``if nRow > 0:`` after the arm's ``UPDATE``, so not
    on every way from the arm, but on every way where the ``UPDATE`` changed the row."""
    fragment = _proxy(tmp_path, ("DBProxy.kick", "TK_ARM6"))
    (pair,) = _branch(fragment, "TK_ARM6").history or []
    assert (pair.call, pair.taken, pair.taken_if_landed, pair.writes_taken) == (_line(PROXY, "TK_H7"), False, True, True)


def test_a_pair_under_a_flag_or_a_value_set_where_the_row_changed_is_taken_where_the_write_landed(
    tmp_path: Path,
) -> None:
    """BJ-1, activateJob's and keepJob's shape (pin s, job_standalone_module 136 / 211): the history call under ``if
    updatedFlag:``, the flag set only on the side of ``if n == 0:`` saying the UPDATE changed a row, in a retry loop
    resetting the flag at its top whose handler rolls back and goes on to the next turn; resetDefinedJob's
    (452): under ``if job is not None:``, ``job = None`` before and ``job = JobSpec()`` only on that side, whose other
    way raises.  Not taken, but taken where the UPDATE landed."""
    fragment = _proxy(
        tmp_path,
        ("DBProxy.activate", "TK_ARM_BJ1"),
        ("DBProxy.reset_defined", "TK_ARM_BJ2"),
        ("DBProxy.activate_moved", "TK_ARM_BJ3"),
    )
    (flagged,) = _branch(fragment, "TK_ARM_BJ1").history or []
    assert (flagged.call, flagged.taken, flagged.taken_if_landed) == (_line(PROXY, "TK_H_BJ1"), False, True)
    # activateJob's moving branch: the INSERT the arm hands its value to runs only on the side of the DELETE's count
    # test that moved the row, and nothing tests the INSERT's own count: read from the INSERT itself.
    (moved,) = _branch(fragment, "TK_ARM_BJ3").history or []
    assert (moved.call, moved.taken, moved.taken_if_landed) == (_line(PROXY, "TK_H_BJ3"), False, True)
    (made,) = _branch(fragment, "TK_ARM_BJ2").history or []
    assert (made.call, made.taken, made.taken_if_landed) == (_line(PROXY, "TK_H_BJ2"), False, True)


def test_keep_job_s_pair_is_taken_where_its_update_landed_through_its_file_loop(tmp_path: Path) -> None:
    """BJ-1, keepJob as pin s writes it (job_standalone_module 165-233): the arm hands its object to the UPDATE, to
    the files' UPDATE in a loop over job.Files on the changed side, and to the job parameters' UPDATE, the flag set
    after them, the history call under ``if updatedFlag:`` in the retry loop.  From the files' UPDATE every way passes
    the test within the retry loop's turn, its own loop going round as often as it may."""
    fragment = _proxy(tmp_path, ("DBProxy.keepJob", "TK_ARM_BJ5"))
    (pair,) = _branch(fragment, "TK_ARM_BJ5").history or []
    assert (pair.call, pair.taken, pair.taken_if_landed) == (_line(PROXY, "TK_H_BJ5"), False, True)


def test_activate_job_s_pair_is_taken_where_its_save_landed_not_after_its_files_select(tmp_path: Path) -> None:
    """BJ-1, activateJob as pin s writes it (job_standalone_module 26-163): the retry loop's SELECT of the job's files
    runs with ``varMap`` bound to ``{}`` just before it; ``varMap = job.valuesMap(onlyChanged=True)`` of an earlier
    turn's update does not reach it, so it is not a save of the job's row.  From the saves -- the INSERT under the
    DELETE's count test, the UPDATE under its own, the files' UPDATEs in their loops -- every way runs the history
    call under ``if updatedFlag:``."""
    fragment = _proxy(tmp_path, ("DBProxy.activateJob", "TK_ARM_BJ6"))
    (pair,) = _branch(fragment, "TK_ARM_BJ6").history or []
    assert (pair.call, pair.taken, pair.taken_if_landed) == (_line(PROXY, "TK_H_BJ6"), False, True)


def test_an_object_arm_s_pair_is_taken_where_the_save_of_its_row_landed(tmp_path: Path) -> None:
    """archiveJob's main way: ``job.jobStatus = "finished"``, the job's row deleted, a raise where nothing was, else
    the row inserted with ``job.valuesMap()``, then the history call.  Not taken (the raise skips it), but taken where
    the save landed: every way on from the ``INSERT`` writing the arm's object runs the call."""
    fragment = _proxy(tmp_path, ("DBProxy.archive_main", "TK_ARM14"))
    (pair,) = _branch(fragment, "TK_ARM14").history or []
    assert (pair.call, pair.taken, pair.taken_if_landed) == (_line(PROXY, "TK_H15"), False, True)


def test_a_call_writing_its_history_where_the_value_changed_says_so_with_the_tests(tmp_path: Path) -> None:
    """updateJob's shape: the row's status read first, the row written by the object's flush
    (``bindUpdateChangesExpression``, ``valuesMap``), the history call under ``status_changed = updatedFlag and
    job.jobStatus != last_jobstatus``; updateTask_JEDI's, reached through a wrapper returning its call: under ``if
    nRows > 0:`` and ``if statusUpdated:``, set where the row's status differs from the object's.  Each returns before
    its ``UPDATE`` where the criteria handed are empty, writing nothing: neither writes on every way through it, both
    on every way where the value changed -- read from the flush on -- and say the tests.  A history call under a
    change of another attribute (``update_other``'s modificationTime), or under any other test (``maybe_note``'s), says
    neither."""
    fragment = _proxy(
        tmp_path,
        ("DBProxy.set_running", "TK_ARM16"),
        ("DBProxy.set_holding", "TK_ARM18"),
        ("DBProxy.set_closed", "TK_ARM20"),
        ("DBProxy.via", "TK_ARM2"),
    )
    (running,) = _branch(fragment, "TK_ARM16").history or []
    assert (running.call, running.writes_taken, running.writes_taken_if_changed) == (_line(PROXY, "TK_H17"), False, True)
    assert running.writes_if_changed == [f"pkg/proxy.py:{_line(PROXY, 'TK_IF17')} status_changed is True"]
    (holding,) = _branch(fragment, "TK_ARM18").history or []
    assert (holding.call, holding.writes_taken, holding.writes_taken_if_changed) == (_line(PROXY, "TK_H19"), False, True)
    assert holding.writes_if_changed == [
        f"pkg/proxy.py:{_line(PROXY, 'TK_IF19A')} nRows > 0 is True",
        f"pkg/proxy.py:{_line(PROXY, 'TK_IF19B')} statusUpdated is True",
    ]
    (closed,) = _branch(fragment, "TK_ARM20").history or []
    assert (closed.call, closed.writes_taken, closed.writes_taken_if_changed, closed.writes_if_changed) == (
        _line(PROXY, "TK_H20"),
        False,
        False,
        [],
    )
    by_call = {pair.call: (pair.writes_taken, pair.writes_taken_if_changed) for pair in _branch(fragment, "TK_ARM2").history or []}
    assert by_call == {_line(PROXY, "TK_H2"): (False, False), _line(PROXY, "TK_H3"): (True, False)}


def test_a_call_writing_its_history_where_the_value_changed_says_so_for_an_arm_of_another_attribute(
    tmp_path: Path,
) -> None:
    """JobGenerator's doGenerate shape: an arm writing another attribute (computingSite) in the pass of a call whose
    history is of the status -- the call writes it where the status changed, as writes_taken says of the call
    whatever the arm writes: the change test is of the attribute the history is of."""
    fragment = _build(tmp_path, [("proxy", "DBProxy.set_site_running", "TK_ARM21", "JobSpec.computingSite")], spec=SPEC, proxy=PROXY)
    (pair,) = _branch(fragment, "TK_ARM21").history or []
    assert (pair.call, pair.history, pair.writes_taken, pair.writes_taken_if_changed) == (
        _line(PROXY, "TK_H21"),
        ["JobSpec.jobStatus"],
        False,
        True,
    )
    assert pair.writes_if_changed == [f"pkg/proxy.py:{_line(PROXY, 'TK_IF17')} status_changed is True"]


def test_a_call_changing_the_value_by_an_sql_arm_without_history_is_read_as_a_change(tmp_path: Path) -> None:
    """setCloudToTasks_JEDI's shape: a callee writing the status by an SQL arm (``SET jobStatus=:jobStatus``) is a
    statement that may change the value -- the map's arm, not only an object's flush.  Beside a call that writes its
    history where the value changed, one writing the status with no history makes the call not written-if-changed;
    one recording under its row count's changed side keeps it, with both tests."""
    jobs = "JobSpec.jobStatus"
    fragment = _build(
        tmp_path,
        [
            ("proxy", "DBProxy.set_mixed", "TK_ARM22", jobs),
            ("proxy", "DBProxy.set_status_sql", "TK_SQL22", jobs),
            ("proxy", "DBProxy.set_mixed_noted", "TK_ARM23", jobs),
            ("proxy", "DBProxy.set_status_sql_noted", "TK_SQL23", jobs),
        ],
        spec=SPEC,
        proxy=PROXY,
    )
    (mixed,) = _branch(fragment, "TK_ARM22").history or []
    assert (mixed.call, mixed.writes_taken, mixed.writes_taken_if_changed) == (_line(PROXY, "TK_H22"), False, False)
    (noted,) = _branch(fragment, "TK_ARM23").history or []
    assert (noted.call, noted.writes_taken, noted.writes_taken_if_changed) == (_line(PROXY, "TK_H23"), False, True)
    assert noted.writes_if_changed == [
        f"pkg/proxy.py:{_line(PROXY, 'TK_IF17')} status_changed is True",
        f"pkg/proxy.py:{_line(PROXY, 'TK_IF23')} nRow > 0 is True",
    ]


def test_an_sql_arm_s_row_is_the_history_call_s_where_the_call_is_handed_the_name_the_statement_keys_it_by(
    tmp_path: Path,
) -> None:
    """reactivatePendingTasks_JEDI's shape: each turn binds ``varMap[":PandaID"] = panda_id`` for the ``UPDATE`` and
    hands ``note_change`` the same ``panda_id``, bound again on no way between them in the turn: the history row is the
    row the statement wrote ('same'), not only one it can write.  ``reactivate_next`` binds ``panda_id`` anew between
    the two: no longer the statement's row.  ``dispatch`` is getJobs' shape: ``panda_id`` is bound by two loops, so
    the statement's key names its binding (``panda_id@<line>``); the call names the variable, the same binding."""
    fragment = _proxy(
        tmp_path,
        ("DBProxy.reactivate", "TK_ARM9"),
        ("DBProxy.reactivate_next", "TK_ARM10"),
        ("DBProxy.dispatch", "TK_ARM11"),
    )
    (pair,) = _branch(fragment, "TK_ARM9").history or []
    assert (pair.call, pair.row, pair.taken_if_landed) == (_line(PROXY, "TK_H11"), HISTORY_ROW_SAME, True)
    (moved,) = _branch(fragment, "TK_ARM10").history or []
    assert moved.call == _line(PROXY, "TK_H12")
    assert moved.row != HISTORY_ROW_SAME
    (sent,) = _branch(fragment, "TK_ARM11").history or []
    assert (sent.call, sent.row, sent.object.partition("@")[0]) == (_line(PROXY, "TK_H13"), HISTORY_ROW_SAME, "panda_id")


def test_a_pair_is_taken_where_the_write_landed_though_the_arm_s_text_comes_before_the_loop_running_it(
    tmp_path: Path,
) -> None:
    """kickExhaustedTasks_JEDI's ``SET`` text at 1963: the arm is a piece of the ``UPDATE``'s text before the loop
    that runs it, so a way from the arm may run no turn and no call -- but it lands nothing either.  Read from the
    ``UPDATE`` on, the call under ``if nRow > 0:`` runs on every way where the write landed."""
    fragment = _proxy(tmp_path, ("DBProxy.kick_all", "TK_ARM8"))
    (pair,) = _branch(fragment, "TK_ARM8").history or []
    assert (pair.call, pair.taken, pair.taken_if_landed) == (_line(PROXY, "TK_H10"), False, True)


def test_a_call_s_constants_and_the_callee_s_defaults_decide_whether_it_writes_and_configuration_is_a_premise(
    tmp_path: Path,
) -> None:
    """record_job_status_change's shape: ``gated_note`` returns at once unless the configuration says to record, and
    inserts only ``if now:``.  Handed nothing for ``now`` (its default ``True``) and ``extra`` left at ``{}``, the call
    writes on every way, given the configuration; handed ``now=False``, it never writes.  ``info``, handed a name, is
    not read, and neither side of its test leaves."""
    fragment = _proxy(tmp_path, ("DBProxy.kill_noted", "TK_ARM7"))
    by_call = {
        pair.call: (pair.taken, pair.writes_taken, pair.writes_given) for pair in _branch(fragment, "TK_ARM7").history or []
    }
    premise = (
        f"pkg/proxy.py:{_line(PROXY, 'TK_CFG')} not hasattr(panda_config, 'record_statuschange') or "
        "panda_config.record_statuschange is not True is False"
    )
    assert by_call == {_line(PROXY, "TK_H8"): (True, True, [premise]), _line(PROXY, "TK_H9"): (True, False, [])}


def test_a_call_handing_a_display_of_names_decides_a_test_of_none_on_it(tmp_path: Path) -> None:
    """updateJobStatus' shape (pin s job_complex_module 469): record_job_status_change handed ``infoMap={...}`` of
    names, ``jobInfo`` left at ``None`` -- the display is no ``None``, so the ``else: return`` past ``elif infoMap is
    not None`` is no way and the call writes, given the configuration.  Handed a name, the same test stays open."""
    fragment = _proxy(tmp_path, ("DBProxy.kill_mapped", "TK_ARM24"))
    by_call = {pair.call: (pair.taken, pair.writes_taken) for pair in _branch(fragment, "TK_ARM24").history or []}
    assert by_call == {_line(PROXY, "TK_H24"): (True, True), _line(PROXY, "TK_H25"): (True, False)}


def test_a_display_of_names_is_no_none_and_true_and_leaves_its_items_undecided() -> None:
    """What a handed display decides: ``is None`` / ``is not None`` and its truth where it holds an item of its own;
    no comparison of its items, and no truth for one that only spreads."""
    values = runs._handed_values(
        ast.parse("def f():\n    g(m={'a': x}, xs=[*ys], t=(x,))").body[0],
        [2],
        "g",
        ast.parse("def g(m=None, xs=None, t=None): pass").body[0],
    )
    decided = {
        test: pathcond.decided(ast.parse(test, mode="eval").body, values)
        for test in ("m is not None", "m is None", "m", "m == {}", "'a' in m", "xs is not None", "xs", "t")
    }
    assert {test: side for test, side in decided.items() if isinstance(side, bool)} == {
        "m is not None": True,
        "m is None": False,
        "m": True,
        "xs is not None": True,
        "t": True,
    }


def test_a_pair_after_a_loop_the_arm_s_turn_leaves_by_break_is_on_the_row_and_taken_through_its_flag(
    tmp_path: Path,
) -> None:
    """killJob's shape: each turn of the table loop binds ``job`` anew, and the turn that writes the arm sets
    ``updated = True`` and leaves by ``break``, so ``note_change`` under ``if updated:`` after the loop records the
    arm's job (no binding of ``job`` on a way between them) and runs on every way from the arm (the flag decides the
    test), between the ``begin()`` and the commit that hold the arm.  ``close_all``'s loop binds ``job`` again in the
    turns after the arm's: not the arm's row, though the call still runs on every way."""
    fragment = _proxy(tmp_path, ("DBProxy.kill_job", "TK_ARM4"), ("DBProxy.close_all", "TK_ARM5"))
    (killed,) = _branch(fragment, "TK_ARM4").history or []
    assert (killed.call, killed.row, killed.taken, killed.writes_taken) == (
        _line(PROXY, "TK_H5"),
        HISTORY_ROW_SAME,
        True,
        True,
    )
    assert (killed.begins, killed.ends) == ([_line(PROXY, "TK_BEGIN")], [_line(PROXY, "TK_COMMIT")])
    (closed,) = _branch(fragment, "TK_ARM5").history or []
    assert (closed.call, closed.row, closed.row_why, closed.taken) == (
        _line(PROXY, "TK_H6"),
        "",
        runs.ROW_REBOUND,
        True,
    )


def test_a_pair_above_the_arm_s_function_is_not_taken_where_a_function_below_can_raise_after_its_point(
    tmp_path: Path,
) -> None:
    """``lower_raises`` writes the arm and may raise after it: ``upper``'s ``note_change`` after its call runs on every
    way of ``upper``'s pass, but the call into ``lower_raises`` can end by the raise, so the pair is not taken."""
    fragment = _proxy(tmp_path, ("DBProxy.lower_raises", "TK_ARM3"))
    (pair,) = _branch(fragment, "TK_ARM3").history or []
    assert (pair.level, pair.point, pair.call) == (1, _line(PROXY, "TK_UP"), _line(PROXY, "TK_H4"))
    assert (pair.taken, pair.writes_taken) == (False, True)


def test_an_arm_pairs_with_the_writer_called_after_it_on_the_same_row(
    tmp_path: Path,
) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.archiveJob", "A1"))
    branch = _branch(fragment, "A1")
    assert branch.history is not None, branch.history_hole
    same, another = branch.history
    assert (same.level, same.point, same.call, same.order) == (
        0,
        _line(PROXY, "A1"),
        _line(PROXY, "H1"),
        HISTORY_AFTER,
    )
    assert same.writes == [f"pkg/proxy.py::DBProxy.archiveJob:{_line(PROXY, 'H1')}"]
    assert same.history == ["JobSpec.jobStatus"]
    assert (same.row, same.row_why) == (HISTORY_ROW_SAME, "")
    assert same.runs == [_line(PROXY, "R0")]
    assert (another.call, another.row) == (
        _line(PROXY, "H2"),
        "another: other.PandaID",
    )


KEYED = """\
from pkg.spec import JobSpec


class DBProxy:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})

    def update_status(self, panda_id, status, param):
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus"
        varMap = {}
        varMap[":jobStatus"] = status
        for key in list(param):
            sql += f",{key}=:{key}"
            varMap[f":{key}"] = param[key]  # K1
        sql += " WHERE PandaID=:PandaID"
        varMap[":PandaID"] = panda_id
        self.cur.execute(sql, varMap)
        self.note_change(panda_id, status)  # K2


def update_job(proxy: DBProxy, panda_id, code):
    param = {}
    param["transExitCode"] = code
    proxy.update_status(panda_id, "running", param)
"""


def test_a_column_named_by_a_mapping_s_key_is_on_the_row_its_statement_keys(
    tmp_path: Path,
) -> None:
    """``updateJobStatus``' ``,{key}=:{key}`` writes ``transExitCode`` from the put at K1 (sql.with_keyed_columns):
    the statement's row is the one ``WHERE PandaID=:PandaID`` names, and the history call after it, on
    ``panda_id``, is that row's -- as for a column the statement spells."""
    spec = SPEC.replace(
        '("PandaID", "jobStatus")', '("PandaID", "jobStatus", "transExitCode")'
    )
    arms = [("keyed", "DBProxy.update_status", "K1", "JobSpec.transExitCode")]
    fragment = _build(tmp_path, arms, spec=spec, keyed=KEYED)
    branch = _branch(fragment, "K1")
    assert branch.history is not None, branch.history_hole
    (pair,) = branch.history
    assert (pair.call, pair.order) == (_line(KEYED, "K2"), HISTORY_AFTER)
    assert (pair.row, pair.row_why, pair.object) == (HISTORY_ROW_SAME, "", "panda_id")


def test_a_fragment_the_build_read_through_the_callers_keys_is_named_in_the_census(tmp_path: Path) -> None:
    """``update_status``' ``,{key}=:{key}`` over a parameter: once the build has read the ``SET`` items for the keys
    ``update_job`` states (``sql.with_keyed_columns``), the census -- the build report's ``sql-key-built`` -- counts
    the fragment as named.  Before, it counted every such fragment unresolved, the ones the map read included, and a
    key the walk lost moved nothing."""
    spec = SPEC.replace('("PandaID", "jobStatus")', '("PandaID", "jobStatus", "transExitCode")')
    before, after, columns = _keyed_columns(tmp_path, {"spec": spec, "keyed": KEYED}, "update_status")

    assert "transExitCode" in columns
    assert (before.loops, before.resolved, after.resolved) == (1, 0, 1)


def _keyed_columns(
    tmp_path: Path, sources: dict[str, str], owner: str
) -> tuple[sql.KeyColumnCensus, sql.KeyColumnCensus, dict[str, sqltext.ColumnValue]]:
    """*owner*'s key census before and after its statements are read with :func:`sql.with_keyed_columns`, and the
    columns they write so."""
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    modules = []
    for name, text in sources.items():
        (root / f"{name}.py").write_text(text)
        _source, tree = calls_mod.parsed(root / f"{name}.py")
        modules.append(
            SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=tree, source=text, blob_sha=blob_sha(text))
        )
    calls = sqlwrite.corpus_calls(modules, {PACKAGE: root})
    func = next(
        node
        for module in modules
        for node in ast.walk(module.tree)
        if isinstance(node, ast.FunctionDef) and node.name == owner
    )
    columns: dict[str, sqltext.ColumnValue] = {}
    with sql.across_calls(calls):
        before = sql.key_column_census(func)
        for run in sql.executions(func):
            for statement in sqltext.writes(run.reading):
                columns.update(sql.with_keyed_columns(func, run, statement).columns)
        after = sql.key_column_census(func)
    return before, after, columns


COUNTED = """\
class DBProxy:
    def propagate(self, task_id, files):
        stats = {}
        for dataset_id, status in files:
            if dataset_id not in stats:
                stats[dataset_id] = {"nFilesFinished": 0, "nFilesFailed": 0}
            if status == "finished":
                stats[dataset_id]["nFilesFinished"] += 1
            else:
                stats[dataset_id]["nFilesFailed"] += 1
        for dataset_id in sorted(stats):
            counts = stats[dataset_id]
            sql = "UPDATE ATLAS_PANDA.JEDI_Datasets SET "
            for key in counts:
                value = counts[key]
                if value == 0:
                    continue
                if value > 0:
                    sql += f"{key}={key}+{value},"  # C1
                else:
                    sql += f"{key}={key}-{abs(value)},"  # C2
            sql = sql[:-1]
            sql += " WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID"
            self.cur.execute(sql, {":jediTaskID": task_id, ":datasetID": dataset_id})
"""


def test_a_column_named_by_a_key_and_changed_by_an_amount_is_written_whichever_amount_a_pass_skips(
    tmp_path: Path,
) -> None:
    """``propagateResultToJEDI``'s ``{k}={k}+{v},`` / ``{k}={k}-{abs(v)},`` over a dataset's file counts, the counts a
    dict literal put under each dataset ID, a count of 0 skipped.  Each key's column is written, changed by an amount
    the map does not read: the skip reads the key only as the count at it, so it says which passes write the column,
    not which columns are written (``sql._kept_keys``).  Before, the skip it could not decide declined the loop, and
    the statement wrote no column the map could name."""
    before, after, columns = _keyed_columns(tmp_path, {"counted": COUNTED}, "propagate")

    assert {column: (value.kind, value.text) for column, value in columns.items()} == {
        "nFilesFinished": ("expression", "nFilesFinished + {} or nFilesFinished - {}"),
        "nFilesFailed": ("expression", "nFilesFailed + {} or nFilesFailed - {}"),
    }
    assert (before.loops, before.resolved, after.resolved) == (2, 0, 2)


def test_a_column_named_by_a_key_and_changed_by_an_amount_is_a_branch_at_each_fragment_putting_it(
    tmp_path: Path,
) -> None:
    """The text spells no column, so no reading of it finds where a value was put, and the statement wrote no column
    the junctions named.  Each fragment putting an item in is where its value is decided, under its own tests: the
    ``+`` at C1, the ``-`` at C2."""
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    (root / "counted.py").write_text(COUNTED)
    _source, tree = calls_mod.parsed(root / "counted.py")
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/counted.py", tree=tree, source=COUNTED, blob_sha=blob_sha(COUNTED))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    with sql.across_calls(sqlwrite.corpus_calls(modules, {PACKAGE: root})):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, "panda", "test", attributor)
    branches = {
        junction.subject: sorted((branch.outcome, branch.line) for branch in junction.branches)
        for junction in junctions
        if junction.subject.startswith("JEDI_Datasets.nFiles")
    }

    assert branches == {
        f"JEDI_Datasets.{column}": [
            (f"runtime({column} + {{}})", _line(COUNTED, "C1")),
            (f"runtime({column} - {{}})", _line(COUNTED, "C2")),
        ]
        for column in ("nFilesFinished", "nFilesFailed")
    }


def test_a_skip_on_anything_but_the_value_at_the_key_still_declines_the_loop(tmp_path: Path) -> None:
    """A ``continue`` on what the map cannot decide for a key, other than the value at it, may drop a key on every
    pass: the loop stays unread, its columns unnamed."""
    skipped = COUNTED.replace("if value == 0:", "if value == 0 or task_id in self.frozen:")
    _before, _after, columns = _keyed_columns(tmp_path, {"counted": skipped}, "propagate")

    assert columns == {}


def test_the_next_turn_of_a_loop_is_another_pass(tmp_path: Path) -> None:
    """The writer before the arm in the loop is before it, never after: the next turn is another job's."""
    fragment = _proxy(tmp_path, ("DBProxy.loop", "A4"))
    (pair,) = _branch(fragment, "A4").history or []
    assert (pair.call, pair.order) == (_line(PROXY, "H4"), HISTORY_BEFORE)


def test_an_arm_in_a_callee_pairs_at_the_caller_with_its_object_followed_to_the_writer(
    tmp_path: Path,
) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.set_status", "A5"))
    (pair,) = _branch(fragment, "A5").history or []
    assert (pair.level, pair.caller, pair.point, pair.call) == (
        1,
        "pkg/proxy.py::DBProxy.run",
        _line(PROXY, "C1"),
        _line(PROXY, "C2"),
    )
    write = f"pkg/proxy.py::DBProxy.archive_history:{_line(PROXY, 'H5')}"
    assert pair.writes == [write]
    # set_status is handed the job whole and run hands it on whole: the way is one the job must take.
    assert (pair.row, pair.row_why, pair.same_why, pair.object) == (HISTORY_ROW_SAME, "", "", "job")
    assert pair.row_via == [
        f"pkg/proxy.py::DBProxy.run:{_line(PROXY, 'C2')} -> pkg/proxy.py::DBProxy.archive_history job",
        f"{write} job.PandaID",
    ]
    assert pair.runs == [_line(PROXY, "R1")]


def test_a_row_written_for_each_element_of_a_list_can_be_the_arms(
    tmp_path: Path,
) -> None:
    """``[job]`` handed on, put in a local list and run over: the row is one of the elements', the arm's among them."""
    fragment = _proxy(tmp_path, ("DBProxy.finish", "A9"))
    (pair,) = _branch(fragment, "A9").history or []
    write = f"pkg/proxy.py::DBProxy.archive_all:{_line(PROXY, 'H6')}"
    assert (pair.level, pair.call, pair.row, pair.object) == (
        0,
        _line(PROXY, "C4"),
        HISTORY_ROW_CAN,
        "job",
    )
    archive_all = "pkg/proxy.py::DBProxy.archive_all"
    assert pair.row_via == [
        f"pkg/proxy.py::DBProxy.finish:{_line(PROXY, 'C4')} -> {archive_all} jobs[0]",
        f"{archive_all}:{_line(PROXY, 'B1')} element job",
        f"{archive_all}:{_line(PROXY, 'B2')} fill done[]",
        f"{archive_all}:{_line(PROXY, 'B3')} element one",
        f"{write} one.PandaID",
    ]


def test_an_sql_arm_is_the_row_its_statement_keys(tmp_path: Path) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.kill", "A10"))
    (pair,) = _branch(fragment, "A10").history or []
    assert (pair.call, pair.row, pair.object) == (
        _line(PROXY, "H7"),
        HISTORY_ROW_SAME,
        "panda_id",
    )


def test_a_method_of_the_class_run_on_the_object_is_an_arm_on_it(
    tmp_path: Path,
) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.hold", "A12"))
    (pair,) = _branch(fragment, "A12").history or []
    assert (pair.call, pair.row, pair.object) == (
        _line(PROXY, "H9"),
        HISTORY_ROW_SAME,
        "job",
    )


def test_a_key_a_callee_keeps_on_its_self_comes_back_to_the_caller(
    tmp_path: Path,
) -> None:
    """TaskRefiner: extractCommon keeps jediTaskID on self.taskSpec, and the caller's history call names impl.taskSpec.jediTaskID."""
    fragment = _proxy(tmp_path, ("DBProxy.lock", "A13"))
    (pair,) = _branch(fragment, "A13").history or []
    refine = "pkg/proxy.py::DBProxy.refine"
    assert (pair.level, pair.caller, pair.point, pair.call) == (
        1,
        refine,
        _line(PROXY, "C6"),
        _line(PROXY, "H10"),
    )
    assert (pair.row, pair.object) == (HISTORY_ROW_CAN, "panda_id")
    assert pair.row_via == [
        f"{refine}:{_line(PROXY, 'X1')} <- pkg/proxy.py::Holder.extract holder.job.PandaID",
        f"{refine}:{_line(PROXY, 'H10')} holder.job.PandaID",
    ]
    assert history_pairs_resolve(fragment).passed


def test_an_object_the_callee_builds_is_not_the_callers(tmp_path: Path) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.peek", "A11"))
    (pair,) = _branch(fragment, "A11").history or []
    assert (pair.level, pair.caller, pair.call) == (
        1,
        "pkg/proxy.py::DBProxy.close",
        _line(PROXY, "H8"),
    )
    assert (pair.row, pair.row_why, pair.object) == ("", runs.ROW_NOT_HANDED, "")


MADE = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Made(DBProxy):
    def generate(self):
        made = []
        job = JobSpec()
        job.jobStatus = "generated"  # G1
        made.append(job)
        return True, made

    def submit(self):
        ok, jobs = self.generate()  # G2
        self.archive_all(jobs[0:10])  # G3
"""


def test_an_object_the_callee_builds_and_returns_is_followed_from_the_caller(
    tmp_path: Path,
) -> None:
    """runImpl: doGenerate's jobs come back in a list in a tuple, unpacked, and a slice of the list is stored."""
    fragment = _build(
        tmp_path,
        [("made", "Made.generate", "G1", "JobSpec.jobStatus")],
        spec=SPEC,
        proxy=PROXY,
        made=MADE,
    )
    (pair,) = _branch(fragment, "G1").history or []
    submit, archive_all = (
        "pkg/made.py::Made.submit",
        "pkg/proxy.py::DBProxy.archive_all",
    )
    assert (pair.level, pair.caller, pair.point, pair.call) == (
        1,
        submit,
        _line(MADE, "G2"),
        _line(MADE, "G3"),
    )
    assert (pair.row, pair.row_why, pair.object) == (HISTORY_ROW_CAN, "", "jobs[]")
    assert pair.row_via == [
        f"{submit}:{_line(MADE, 'G3')} -> {archive_all} jobs[]",
        f"{archive_all}:{_line(PROXY, 'B1')} element job",
        f"{archive_all}:{_line(PROXY, 'B2')} fill done[]",
        f"{archive_all}:{_line(PROXY, 'B3')} element one",
        f"{archive_all}:{_line(PROXY, 'H6')} one.PandaID",
    ]
    assert history_pairs_resolve(fragment).passed


def test_a_function_handed_on_is_not_the_same_pass(tmp_path: Path) -> None:
    fragment = _proxy(tmp_path, ("DBProxy.handed", "A6"))
    branch = _branch(fragment, "A6")
    assert (branch.history, branch.history_hole) == ([], "")


THREADS = """\
from pkg.spec import JobSpec


class Recorder:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})


class Worker:
    def run(self):
        self.runImpl()


class Generator(Worker):
    def runImpl(self):
        Recorder().note_change(1, "generated")  # T1


class Closer(Worker):
    def runImpl(self):
        Recorder().note_change(2, "closed")  # T2


def process(job: JobSpec):
    job.jobStatus = "queued"  # A20
    thread = Generator()
    thread.run()  # T0
"""


def test_a_call_writes_the_history_its_callee_writes_as_the_class_it_runs_as(
    tmp_path: Path,
) -> None:
    # Worker.run's self.runImpl() is Generator's for a Generator: the pair
    # names Generator.runImpl's write, not Closer's (map_todo W11).
    fragment = _build(
        tmp_path,
        [("threads", "process", "A20", "JobSpec.jobStatus")],
        spec=SPEC,
        threads=THREADS,
    )
    (pair,) = _branch(fragment, "A20").history or []
    assert (pair.call, pair.history) == (_line(THREADS, "T0"), ["JobSpec.jobStatus"])
    assert pair.writes == [f"pkg/threads.py::Generator.runImpl:{_line(THREADS, 'T1')}"]


WAYS = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Ways(DBProxy):
    def kill_both(self, job: JobSpec):
        var_map = {}
        var_map[":PandaID"] = job.PandaID
        var_map[":jobStatus"] = "cancelled"  # V1
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)
        self.update_both([job])  # V2

    def update_both(self, jobs):
        for job in jobs:  # V11
            params = {"PandaID": job.PandaID}  # V12
            self.archive_both(params, job)  # V13

    def archive_both(self, async_params, job):
        done = [job]  # V3
        for one in done:  # V4
            self.note_change(one.PandaID, one.jobStatus)  # V5

    def peek_job(self, panda_id):
        job = JobSpec()
        job.PandaID = panda_id
        return job

    def kill_ids(self, ids):
        for one_id in ids:  # V6
            found = self.peek_job(one_id)  # V7
            self.note_change(found.PandaID, "killed")  # V8

    def kill_one(self, panda_id):
        var_map = {}
        var_map[":PandaID"] = panda_id
        var_map[":jobStatus"] = "cancelled"  # V9
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)
        self.kill_ids([panda_id])  # V10
"""


def _ways(tmp_path: Path, marker: str) -> MapFragment:
    owner = {"V1": "Ways.kill_both", "V9": "Ways.kill_one"}[marker]
    return _build(
        tmp_path,
        [("ways", owner, marker, "JobSpec.jobStatus")],
        spec=SPEC,
        proxy=PROXY,
        ways=WAYS,
    )


def test_a_way_goes_by_the_path_that_reaches_the_write_not_the_first_one_in(
    tmp_path: Path,
) -> None:
    """updateJobs: one call hands archiveJob the job and a dict of its PandaID; the dict comes in first, the job's row
    is written from the job."""
    fragment = _ways(tmp_path, "V1")
    (pair,) = _branch(fragment, "V1").history or []
    update, both = "pkg/ways.py::Ways.update_both", "pkg/ways.py::Ways.archive_both"
    assert (pair.row, pair.object) == (HISTORY_ROW_CAN, "job.PandaID")
    assert pair.row_via == [
        f"pkg/ways.py::Ways.kill_both:{_line(WAYS, 'V2')} -> {update} jobs[0].PandaID",
        f"{update}:{_line(WAYS, 'V11')} element job.PandaID",
        f"{update}:{_line(WAYS, 'V13')} -> {both} job.PandaID",
        f"{both}:{_line(WAYS, 'V3')} fill done[0].PandaID",
        f"{both}:{_line(WAYS, 'V4')} element one.PandaID",
        f"{both}:{_line(WAYS, 'V5')} one.PandaID",
    ]
    assert history_pairs_resolve(fragment).passed
    pair.row_via = [
        *pair.row_via[:2],
        f"{update}:{_line(WAYS, 'V12')} fill params['PandaID']",
        f"{update}:{_line(WAYS, 'V13')} -> {both} async_params['PandaID']",
        pair.row_via[-1],
    ]
    assert any(
        "below no path it holds" in failure
        for failure in history_pairs_resolve(fragment).failures
    )


def test_a_way_through_a_call_that_hands_the_object_back_says_how_it_went_in(
    tmp_path: Path,
) -> None:
    """killJobs: each id of the list goes into peekJob, whose job comes back with it as its PandaID."""
    fragment = _ways(tmp_path, "V9")
    (pair,) = _branch(fragment, "V9").history or []
    ways, kill_ids = "pkg/ways.py::Ways", "pkg/ways.py::Ways.kill_ids"
    assert (pair.row, pair.object) == (HISTORY_ROW_CAN, "panda_id")
    assert pair.row_via == [
        f"{ways}.kill_one:{_line(WAYS, 'V10')} -> {kill_ids} ids[0]",
        f"{kill_ids}:{_line(WAYS, 'V6')} element one_id",
        f"{kill_ids}:{_line(WAYS, 'V7')} <- {ways}.peek_job found.PandaID",
        f"{kill_ids}:{_line(WAYS, 'V8')} found.PandaID",
    ]
    assert history_pairs_resolve(fragment).passed
    pair.row_via = [pair.row_via[0], *pair.row_via[2:]]
    assert any(
        "the call takes no path held" in failure
        for failure in history_pairs_resolve(fragment).failures
    )


REKEYS = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Rekeys(DBProxy):
    def retry(self, job: JobSpec, new_id):
        job.jobStatus = "retried"  # K1
        job.PandaID = int(new_id)  # K2
        self.note_change(job.PandaID, job.jobStatus)  # K3

    def drop(self, job: JobSpec):
        job.jobStatus = "dropped"  # K4
        self.clear_key(job)  # K5
        self.note_change(job.PandaID, job.jobStatus)  # K6

    def clear_key(self, job):
        job.PandaID = None  # K7

    def store(self, jobs, new_ids):
        for i, job in enumerate(jobs):  # K8
            job.PandaID = new_ids[i]  # K9
            job.jobStatus = "defined"  # K10
            self.note_change(job.PandaID, job.jobStatus)  # K11

    def renew(self, job: JobSpec):
        job.jobStatus = "renewed"  # K12
        self.renew_and_note(job)  # K13

    def renew_and_note(self, job):
        job.PandaID = int(self.new_id())  # K14
        self.note_change(job.PandaID, job.jobStatus)  # K15

    def new_id(self):
        return 1

    def check(self):
        self.job.jobStatus = "checked"  # K16
        self.reload_job()  # K17
        self.note_change(self.job.PandaID, self.job.jobStatus)  # K18

    def reload_job(self):
        self.job = self.peek_new(self.job_id)  # K19

    def peek_new(self, panda_id):
        job = JobSpec()
        job.PandaID = panda_id  # K20
        return job
"""


def _rekeys(tmp_path: Path, *arms: tuple[str, str]) -> MapFragment:
    return _build(
        tmp_path,
        [
            ("rekeys", f"Rekeys.{owner}", marker, "JobSpec.jobStatus")
            for owner, marker in arms
        ],
        spec=SPEC,
        proxy=PROXY,
        rekeys=REKEYS,
    )


def test_a_key_given_again_between_the_arm_and_the_history_call_is_said(
    tmp_path: Path,
) -> None:
    """retryJob: the job is given the new PandaID after its arms and before its history row, which is the new key's."""
    fragment = _rekeys(
        tmp_path,
        ("retry", "K1"),
        ("drop", "K4"),
        ("store", "K10"),
        ("renew", "K12"),
        ("check", "K16"),
    )
    rekeys = "pkg/rekeys.py::Rekeys"
    (retried,) = _branch(fragment, "K1").history or []
    assert (retried.row, retried.call) == (HISTORY_ROW_SAME, _line(REKEYS, "K3"))
    assert retried.rekeyed == [
        HistoryRekey(at=f"{rekeys}.retry:{_line(REKEYS, 'K2')}", path="job.PandaID")
    ]
    # A call between them that is handed the job and clears its key; the literal is said.
    (dropped,) = _branch(fragment, "K4").history or []
    assert dropped.rekeyed == [
        HistoryRekey(
            at=f"{rekeys}.clear_key:{_line(REKEYS, 'K7')}",
            path="job.PandaID",
            value="None",
        )
    ]
    # The key given before the arm in the same pass is the pass's own; the next pass binds job again.
    (stored,) = _branch(fragment, "K10").history or []
    assert (stored.row, stored.rekeyed) == (HISTORY_ROW_SAME, [])
    # In the function the way goes into: the job handed whole and not bound again, its key given again there.
    (renewed,) = _branch(fragment, "K12").history or []
    assert renewed.row == HISTORY_ROW_SAME
    assert renewed.rekeyed == [
        HistoryRekey(
            at=f"{rekeys}.renew_and_note:{_line(REKEYS, 'K14')}", path="job.PandaID"
        )
    ]
    # A call between that binds the path again first: another object is loaded, not this one given a key.
    (checked,) = _branch(fragment, "K16").history or []
    assert (checked.row, checked.rekeyed) == (HISTORY_ROW_SAME, [])
    assert history_pairs_resolve(fragment).passed
    retried.rekeyed = [
        HistoryRekey(at=f"{rekeys}.retry:{_line(REKEYS, 'K1')}", path="job.PandaID")
    ]
    assert any(
        "no assignment of it on the line" in failure
        for failure in history_pairs_resolve(fragment).failures
    )


SPEC_PARENT = SPEC.replace(
    '("PandaID", "jobStatus")', '("PandaID", "jobStatus", "parentID")'
)

NEW_KEYS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy
from pkg.spec import JobSpec

_logger = None


class NewKeys(DBProxy):
    def retry(self, job: JobSpec, new_id):
        tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")  # N0
        tmp_log.debug(f"retry {job.PandaID}")  # N1
        job.jobStatus = "retried"  # N2
        job.parentID = job.PandaID  # N3
        job.PandaID = int(new_id)  # N4
        tmp_log.debug(f"new PandaID {job.parentID} -> {job.PandaID}")  # N5
        self.note_change(job.PandaID, job.jobStatus)  # N6

    def clone(self, job: JobSpec, new_id):
        tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")  # N7
        job.jobStatus = "cloned"  # N8
        job.PandaID = int(new_id)  # N9
        self.note_change(job.PandaID, job.jobStatus)  # N10
        tmp_log.debug("done")  # N11

    def lose(self, job: JobSpec, other: JobSpec, new_id):
        tmp_log = LogWrapper(_logger, f"PandaID={job.PandaID}")  # N12
        job.jobStatus = "lost"  # N13
        job.parentID = job.PandaID  # N14
        job.parentID = None  # N15
        job.PandaID = int(new_id)  # N16
        tmp_log.debug(f"other {other.PandaID}")  # N17
        self.note_change(job.PandaID, job.jobStatus)  # N18
"""


def test_a_key_given_again_names_where_the_old_key_is_kept_and_where_the_new_one_is_printed(
    tmp_path: Path,
) -> None:
    """retryJob: parentID is given the old PandaID before the new one, and a print after it prints the new one."""
    fragment = _build(
        tmp_path,
        [
            ("new_keys", f"NewKeys.{owner}", marker, "JobSpec.jobStatus")
            for owner, marker in (("retry", "N2"), ("clone", "N8"), ("lose", "N13"))
        ],
        spec=SPEC_PARENT,
        proxy=PROXY,
        new_keys=NEW_KEYS,
    )
    owner = "pkg/new_keys.py::NewKeys"
    (retried,) = _branch(fragment, "N2").history or []
    # The print before the new key is the old key's; the one after prints both.
    assert retried.rekeyed == [
        HistoryRekey(
            at=f"{owner}.retry:{_line(NEW_KEYS, 'N4')}",
            path="job.PandaID",
            kept_in=["parentID"],
            printed_at=[_line(NEW_KEYS, "N5")],
        )
    ]
    # Nothing keeps the old key, and no print after names the new one: said by both lists empty.
    (cloned,) = _branch(fragment, "N8").history or []
    assert cloned.rekeyed == [
        HistoryRekey(at=f"{owner}.clone:{_line(NEW_KEYS, 'N9')}", path="job.PandaID")
    ]
    # The old key kept, then given another value; a print of another object's key.
    (lost,) = _branch(fragment, "N13").history or []
    assert lost.rekeyed == [
        HistoryRekey(at=f"{owner}.lose:{_line(NEW_KEYS, 'N16')}", path="job.PandaID")
    ]
    assert history_pairs_resolve(fragment).passed
    retried.rekeyed[0].kept_in = ["jobStatus"]
    retried.rekeyed[0].printed_at = [_line(NEW_KEYS, "N2")]
    failures = history_pairs_resolve(fragment).failures
    assert any(
        "jobStatus is bound to the key by no alias of the row" in one
        for one in failures
    )
    assert any(
        "is no print of the function spelling the key" in one for one in failures
    )


TASKS = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class Tasks(DBProxy):
    def note_task(self, task_id, status):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": task_id, ":status": status})

    def clear(self, spec):
        spec.jediTaskID = None  # T1

    def job_side(self, job: JobSpec):
        job.jobStatus = "x"  # T2
        self.clear(job)  # T3
        self.note_change(job.PandaID, job.jobStatus)  # T4

    def task_side(self, task: JediTaskSpec):
        task.status = "y"  # T5
        self.clear(task)  # T6
        self.note_task(task.jediTaskID, task.status)  # T7
"""


def test_a_call_between_is_read_for_the_key_of_the_pairs_class(tmp_path: Path) -> None:
    """One callee, one path, asked for a job's PandaID and then for a task's jediTaskID: each its own answer."""
    fragment = _build(
        tmp_path,
        [
            ("tasks", "Tasks.job_side", "T2", "JobSpec.jobStatus"),
            ("tasks", "Tasks.task_side", "T5", "JediTaskSpec.status"),
        ],
        spec=SPEC,
        proxy=PROXY,
        tasks=TASKS,
    )
    (job,) = _branch(fragment, "T2").history or []
    (task,) = _branch(fragment, "T5").history or []
    assert (job.row, job.rekeyed) == (HISTORY_ROW_SAME, [])
    assert task.row == HISTORY_ROW_SAME
    assert task.rekeyed == [
        HistoryRekey(
            at=f"pkg/tasks.py::Tasks.clear:{_line(TASKS, 'T1')}",
            path="spec.jediTaskID",
            value="None",
        )
    ]


LOOPS = """\
from pkg.proxy import DBProxy


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class Loops(DBProxy):
    def note_task(self, task_id, status):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": task_id, ":status": status})

    def restart(self, first, second):
        sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"
        for task_id in first:  # L1F
            var_map = {}
            var_map[":jediTaskID"] = task_id
            var_map[":status"] = "defined"  # L1
            self.cur.execute(sql, var_map)  # L1X
        for task_id in second:  # L2F
            var_map = {}
            var_map[":jediTaskID"] = task_id
            var_map[":status"] = "ready"  # L2
            self.cur.execute(sql, var_map)  # L2X
            self.note_task(task_id, "ready")  # L3

    def retry(self, task_id, done):
        new_status = None  # L4
        if done:
            new_status = "finished"  # L5
        else:
            new_status = "ready"
        var_map = {":jediTaskID": task_id, ":status": new_status}
        self.cur.execute("UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID", var_map)
        self.note_task(task_id, new_status)  # L6

    def broken(self, task_id):
        sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status='broken' "  # L7
        sql += "WHERE jediTaskID=:jediTaskID"
        var_map = {":jediTaskID": task_id}
        self.cur.execute(sql, var_map)  # L7X
        self.cur.execute(sql, var_map)  # L7Y
        self.note_task(task_id, "broken")  # L8

    def retry_text(self, task_id, ok):
        sql_new ="UPDATE ATLAS_PANDA.JEDI_Tasks SET status='ready' WHERE jediTaskID=:jediTaskID"  # R1
        sql_back = "UPDATE ATLAS_PANDA.JEDI_Tasks SET modificationTime=CURRENT_DATE WHERE jediTaskID=:jediTaskID"
        var_map = {":jediTaskID": task_id}
        if ok:
            self.cur.execute(sql_new, var_map)
            self.note_task(task_id, "ready")  # R2
        else:
            self.cur.execute(sql_back, var_map)
            self.note_task(task_id, "kept")  # R3
"""


def test_an_sql_arm_is_the_row_of_the_calls_it_gives_its_value_to(
    tmp_path: Path,
) -> None:
    """A loop's map bound again is that loop's own; a value through a name, or in the text, is the arm's."""
    fragment = _build(
        tmp_path,
        [
            ("loops", f"Loops.{owner}", marker, "JediTaskSpec.status")
            for owner, marker in (
                ("restart", "L1"),
                ("restart", "L2"),
                ("retry", "L4"),
                ("retry", "L5"),
                ("broken", "L7"),
            )
        ],
        spec=SPEC,
        proxy=PROXY,
        loops=LOOPS,
    )
    rows = {row.owner: row for row in fragment.reach_graph}
    # One statement run in two loops, each with its own map, is two writes; run twice with one map, one.
    first, second = (f"task_id@{_line(LOOPS, marker)}" for marker in ("L1F", "L2F"))
    assert [
        (write.lines, [key.path for key in write.keys])
        for write in rows["pkg/loops.py::Loops.restart"].writes
    ] == [([_line(LOOPS, "L1X")], [first]), ([_line(LOOPS, "L2X")], [second])]
    (twice,) = rows["pkg/loops.py::Loops.broken"].writes
    assert twice.lines == [_line(LOOPS, "L7X"), _line(LOOPS, "L7Y")]

    def row(marker: str) -> tuple[str, str]:
        (pair,) = _branch(fragment, marker).history or []
        return pair.row, pair.row_why

    assert row("L1") == (f"{runs.ROW_ANOTHER}{second}", "")
    assert row("L2") == (HISTORY_ROW_SAME, "")
    # None is assigned again on every way to the bind: no call writes it.
    assert row("L4") == ("", runs.ROW_NO_START)
    assert row("L5") == (HISTORY_ROW_SAME, "")
    assert row("L7") == (HISTORY_ROW_SAME, "")


ONEPASS = """\
from pkg.proxy import DBProxy


class OnePass(DBProxy):
    def sort_jobs(self, jobs):
        activate = []
        update = []
        for job in jobs:
            if job.jobStatus == "failed":
                continue
            elif job.dispatchDBlock == "NULL":
                activate.append(job)  # O1
            else:
                update.append(job)  # O2
        for job in activate:
            job.jobStatus = "finished"  # O3
        for other in update:
            self.record(other)  # O4

    def record(self, job):
        self.note_change(job.PandaID, job.jobStatus)

    def jumbo(self, jobs):
        failed = []
        for job in jobs:
            if job.jobStatus == "failed":
                failed.append(job)  # J0
                continue
            try:
                self.register(job)
            except Exception:
                job.jobStatus = "failed"  # J1
                failed.append(job)  # J2
                continue
        for one in failed:
            self.note_change(one.PandaID, one.jobStatus)  # J3

    def check(self, jobs, candidates):
        for job in jobs:
            if not candidates:
                continue
            job.jobStatus = "checked"  # K1
            taken = job  # K2
            candidates = [one for one in candidates if one != job.computingSite]
            if not candidates:
                self.note_change(taken.PandaID, taken.jobStatus)  # K3
"""


def test_a_way_is_one_that_runs_in_one_pass(tmp_path: Path) -> None:
    """The record reads a container's elements without order or branches; a way it gives is checked before ``can``.

    ``Setupper.update_jobs``: a job goes into ``activate`` in the ``elif`` or
    into ``update`` in the ``else``, so ``activate``'s jobs are not
    ``update``'s.  ``setup_jumbo_jobs``: a job failed in the ``except`` goes
    into ``failed`` at J2, not at J0 above it, which a pass that reaches J1 has
    left by its ``continue``.  ``AtlasProdTaskBroker``: ``if not candidates``
    tested after ``candidates`` is given a new value does not contradict the
    early exit above.  An SQL arm in an ``if`` is not the row the ``else``
    records.
    """
    fragment = _build(
        tmp_path,
        [
            ("onepass", "OnePass.sort_jobs", "O3", "JobSpec.jobStatus"),
            ("onepass", "OnePass.jumbo", "J1", "JobSpec.jobStatus"),
            ("onepass", "OnePass.check", "K1", "JobSpec.jobStatus"),
            ("loops", "Loops.retry_text", "R1", "JediTaskSpec.status"),
        ],
        spec=SPEC,
        proxy=PROXY,
        onepass=ONEPASS,
        loops=LOOPS,
    )

    def pairs(marker: str) -> list[HistoryPair]:
        return _branch(fragment, marker).history or []

    (sorted_out,) = pairs("O3")
    assert (sorted_out.row, sorted_out.row_why.split(":")[0]) == (
        "",
        runs.ROW_NO_WAY.split(":")[0],
    )
    assert "OnePass.sort_jobs:" in sorted_out.row_why

    (failed,) = pairs("J1")
    assert failed.row == HISTORY_ROW_CAN
    assert any(f":{_line(ONEPASS, 'J2')} " in step for step in failed.row_via)
    assert not any(f":{_line(ONEPASS, 'J0')} " in step for step in failed.row_via)

    (checked,) = pairs("K1")
    assert checked.row == HISTORY_ROW_CAN

    rows = {pair.call: pair.row for pair in pairs("R1")}
    assert rows == {_line(LOOPS, "R2"): HISTORY_ROW_SAME, _line(LOOPS, "R3"): ""}


def _flags(tmp_path: Path, *markers: str) -> MapFragment:
    arms = [
        ("flags", f"Flags.{owner}", marker, "JobSpec.jobStatus")
        for owner, marker in (
            ("set_diag", "F1"),
            ("set_diag", "F2"),
            ("peek_one", "F3"),
        )
        if marker in markers
    ]
    return _build(tmp_path, arms, spec=SPEC, proxy=PROXY, flags=FLAGS)


def _callers(branch: Branch) -> set[str]:
    return {pair.caller.rpartition(".")[2] for pair in branch.history or []}


def test_a_flag_a_call_hands_rules_out_the_arm_it_tests(tmp_path: Path) -> None:
    """``setErrDiag(diag)`` leaves ``append`` False: its append arm is not on that caller's pass, and is on the one handing True."""
    fragment = _flags(tmp_path, "F1", "F2")
    assert _callers(_branch(fragment, "F1")) == {"appending", "top"}
    assert _callers(_branch(fragment, "F2")) == {"plain", "forwarding", "top"}


def test_a_flag_handed_on_is_read_where_it_is_given(tmp_path: Path) -> None:
    """``forward(job, flag)`` hands ``flag`` on as ``append``; ``forwarding`` gives it False."""
    fragment = _flags(tmp_path, "F1")
    assert "forwarding" not in _callers(_branch(fragment, "F1"))


def test_a_way_ruled_out_does_not_stop_another_way_to_the_same_caller(
    tmp_path: Path,
) -> None:
    """``top`` calls ``via_true`` and ``via_plain``: the arm each rules out is still ``top``'s through the other."""
    fragment = _flags(tmp_path, "F1", "F2")
    for marker, through in (("F1", "via_true"), ("F2", "via_plain")):
        (pair,) = [
            one
            for one in _branch(fragment, marker).history or []
            if one.caller.endswith("top")
        ]
        assert pair.level == 2
        assert f"Flags.{through}" not in pair.caller


def test_an_early_exit_a_call_decides_rules_out_what_follows_it(
    tmp_path: Path,
) -> None:
    fragment = _flags(tmp_path, "F3")
    branch = _branch(fragment, "F3")
    assert branch.history == []
    assert runs.HISTORY_RULED_OUT in branch.history_hole


DAEMON = """\
from typing import Any

from pkg.spec import JobSpec


def main(tbuf: Any, job: JobSpec, pool: Any):
    job.jobStatus = "closed"  # U1
    pool.peek(job.PandaID)
    tbuf.archiveJob(job, job, True)  # T1


def quiet(pool: Any, job: JobSpec):
    job.jobStatus = "closed"  # U2
    pool.peek(job.PandaID)
"""


def test_a_call_the_record_cannot_place_named_as_a_history_writer_way_is_said(
    tmp_path: Path,
) -> None:
    """``add_sub.main`` archives a job through a ``taskBuffer`` declared ``Any``: no
    pair is found, and without the hole the empty list says the pass writes none.
    ``peek`` is a corpus name too, of a function that leads to no history write, and
    says nothing.
    """
    arms = [
        ("daemon", "main", "U1", "JobSpec.jobStatus"),
        ("daemon", "quiet", "U2", "JobSpec.jobStatus"),
    ]
    fragment = _build(tmp_path, arms, spec=SPEC, proxy=PROXY, daemon=DAEMON)

    unplaced = _branch(fragment, "U1")
    assert unplaced.history == []
    assert unplaced.history_hole == runs.HISTORY_UNPLACED.format(
        calls=f"main:{_line(DAEMON, 'T1')} tbuf.archiveJob"
    )
    quiet = _branch(fragment, "U2")
    assert quiet.history == []
    assert quiet.history_hole == ""


CARRY = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Carry(DBProxy):
    def archive(self, job: JobSpec, down: JobSpec, c, d, e):
        done = []
        down.jobStatus = "cancelled"  # K1
        done.append(down)
        if c:
            job.jobStatus = "failed"  # K2
        if e:
            job.jobStatus = "merging"  # K3
        done.append(job)
        status = job.jobStatus
        var_map = {}
        if d:
            var_map[":jobStatus"] = "closed"
            status = var_map[":jobStatus"]
        for one in done:
            self.note_change(one.PandaID, status)  # K4

    def set_given(self, panda_id, status):
        var_map = {}
        var_map[":PandaID"] = panda_id
        var_map[":jobStatus"] = status  # S1
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)
        self.note_change(panda_id, status)  # S2

    def set_again(self, panda_id, status):
        var_map = {}
        var_map[":PandaID"] = panda_id
        var_map[":jobStatus"] = status  # S3
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID", var_map)
        status = "held"
        self.note_change(panda_id, status)  # S4

    def move_down(self, down_id):
        down = JobSpec()
        down.PandaID = down_id
        down.jobStatus = "cancelled"  # K5
        self.note_change(down_id, down.jobStatus)  # K6

    def command(self, panda_id, resume):
        if resume:
            new = "activated"  # K7
        else:
            new = "throttled"  # K8
        var_map = {":PandaID": panda_id, ":newJobStatus": new}
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:newJobStatus WHERE PandaID=:PandaID", var_map)
        self.note_change(panda_id, new)  # K9
"""


def _carry(tmp_path: Path, *markers: tuple[str, str]) -> MapFragment:
    arms = [("carry", owner, marker, "JobSpec.jobStatus") for owner, marker in markers]
    return _build(tmp_path, arms, spec=SPEC, proxy=PROXY, carry=CARRY)


def _carried(branch: Branch) -> dict[str, list[str]]:
    """The branch's carries, each write's owner cut to its function."""
    return {
        write.rpartition("::")[2]: values
        for pair in branch.history or []
        for write, values in pair.carries.items()
    }


def test_what_a_row_records_is_the_writers_argument_read_back_to_the_object(
    tmp_path: Path,
) -> None:
    """``archiveJob`` records ``tmpJobStatus`` for every job of ``updatedJobList``:
    for the job, its own status or the literal it is set to after; for a downstream
    job it cancelled, the job's status -- not ``cancelled``.  An arm on the job after
    another one can replace it in the row, and one before cannot.
    """
    fragment = _carry(
        tmp_path,
        ("Carry.archive", "K1"),
        ("Carry.archive", "K2"),
        ("Carry.archive", "K3"),
    )
    write = f"Carry.archive:{_line(CARRY, 'K4')}"
    # K3's outcome, as the junction says it: a branch here is named by its marker.
    assert _carried(_branch(fragment, "K2")) == {
        write: ["K3", "closed", HISTORY_CARRIES_OWN]
    }
    assert _carried(_branch(fragment, "K3")) == {write: ["closed", HISTORY_CARRIES_OWN]}
    assert _carried(_branch(fragment, "K1")) == {
        write: ["closed", "runtime(job.jobStatus)"]
    }
    assert history_pairs_resolve(fragment).passed


def test_a_name_holding_what_an_sql_arm_writes_records_the_arms_own_value(
    tmp_path: Path,
) -> None:
    """``updateJobStatus`` binds ``:jobStatus`` to its parameter ``jobStatus`` and
    records ``jobStatus``: the arm's own value.  Bound again before the writer, the
    name records what it is bound to.  A row another object's key writes records
    nothing for the arm.
    """
    fragment = _carry(tmp_path, ("Carry.set_given", "S1"), ("Carry.set_again", "S3"))
    assert _carried(_branch(fragment, "S1")) == {
        f"Carry.set_given:{_line(CARRY, 'S2')}": [HISTORY_CARRIES_OWN]
    }
    assert _carried(_branch(fragment, "S3")) == {
        f"Carry.set_again:{_line(CARRY, 'S4')}": ["held"]
    }
    another = _proxy(tmp_path / "proxy", ("DBProxy.archiveJob", "A1"))
    pairs = {pair.call: pair for pair in _branch(another, "A1").history or []}
    assert pairs[_line(PROXY, "H2")].carries == {}
    assert pairs[_line(PROXY, "H1")].carries == {
        f"pkg/proxy.py::DBProxy.archiveJob:{_line(PROXY, 'H1')}": [HISTORY_CARRIES_OWN]
    }


def test_a_row_keyed_by_a_local_holding_the_objects_key_records_its_own_value(
    tmp_path: Path,
) -> None:
    """``archiveJob`` records a downstream job it moved by ``downID``, the key the
    job's row was read by, handing ``dJob.jobStatus``: the way to the record starts
    by the job's key, and the row is still the job's, its own value."""
    fragment = _carry(tmp_path, ("Carry.move_down", "K5"))
    assert _carried(_branch(fragment, "K5")) == {
        f"Carry.move_down:{_line(CARRY, 'K6')}": [HISTORY_CARRIES_OWN]
    }


def test_a_local_the_arm_binds_records_only_the_arms_own_binding(
    tmp_path: Path,
) -> None:
    """``getTasksToExecCommand_JEDI`` binds ``newJobStatus`` to ``activated`` or
    ``throttled``, writes it and records it: each arm's row records the value its
    own binding gives, not the other branch's."""
    fragment = _carry(tmp_path, ("Carry.command", "K7"), ("Carry.command", "K8"))
    write = f"Carry.command:{_line(CARRY, 'K9')}"
    assert _carried(_branch(fragment, "K7")) == {write: ["activated"]}
    assert _carried(_branch(fragment, "K8")) == {write: ["throttled"]}


TASK_CARRY = """\
from pkg.proxy import DBProxy


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class TaskCarry(DBProxy):
    def copy_task(self, task_id):
        sql = (
            "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) "
            "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        )
        self.cur.execute(sql, {":jediTaskID": task_id})

    def move(self, task: JediTaskSpec):
        self.copy_task(task.jediTaskID)  # Q0
        task.status = "running"  # Q1
        self.copy_task(task.jediTaskID)  # Q2
"""


def test_a_row_copied_from_the_table_records_the_value_as_it_stands_when_written(
    tmp_path: Path,
) -> None:
    """``record_task_status_change`` copies the task's status from ``JEDI_Tasks``
    (``INSERT ... SELECT``): called after the arm, the row records the arm's value;
    before it, the one before."""
    fragment = _build(
        tmp_path,
        [("taskcarry", "TaskCarry.move", "Q1", "JediTaskSpec.status")],
        spec=SPEC,
        proxy=PROXY,
        taskcarry=TASK_CARRY,
    )
    pairs = {pair.call: pair for pair in _branch(fragment, "Q1").history or []}
    owner = "pkg/taskcarry.py::TaskCarry.move"
    before, after = _line(TASK_CARRY, "Q0"), _line(TASK_CARRY, "Q2")
    assert pairs[before].carries == {f"{owner}:{before}": [HISTORY_CARRIES_PRIOR]}
    assert pairs[after].carries == {f"{owner}:{after}": [HISTORY_CARRIES_OWN]}
    assert history_pairs_resolve(fragment).passed


def test_ruled_out_by_reads_an_early_exit_and_leaves_an_open_one_open() -> None:
    tree = ast.parse(
        "def f(a, b, c):\n"
        "    if a:\n"
        "        return\n"
        "    for x in c:\n"
        "        if b is None:\n"
        "            continue\n"
        "        y = 1\n"
        "    if not a and c:\n"
        "        raise ValueError\n"
        "    z = 2\n"
    )
    pathcond.attach_parents(tree)
    func = tree.body[0]
    y = func.body[1].body[1]
    z = func.body[3]
    assert pathcond.ruled_out_by(y, func, {"a": True})
    assert pathcond.ruled_out_by(y, func, {"a": False, "b": None})
    assert not pathcond.ruled_out_by(y, func, {"a": False, "b": 1})
    assert not pathcond.ruled_out_by(z, func, {"a": False})  # c is open
    assert pathcond.ruled_out_by(z, func, {"a": True})
    assert [ast.unparse(one) for one in pathcond.tests_on(z, func)] == [
        "a",
        "not a and c",
    ]


def test_a_subject_no_history_table_records_is_not_read(tmp_path: Path) -> None:
    fragment = _build(
        tmp_path,
        [("proxy", "DBProxy.dataset", "D1", "JediDatasetSpec.status")],
        spec=SPEC,
        proxy=PROXY,
    )
    branch = _branch(fragment, "D1")
    assert branch.history is None
    assert branch.history_hole == runs.HISTORY_NOT_RECORDED.format(
        cls="JediDatasetSpec"
    )


def test_a_run_says_its_mark_and_the_column_a_declared_hole_holds(
    tmp_path: Path,
) -> None:
    fragment = _proxy(tmp_path)
    prints = {node.owner: node for node in fragment.function_prints}
    (archive,) = prints["pkg/proxy.py::DBProxy.archiveJob"].runs
    assert (archive.logger, archive.builder, archive.mark, archive.object) == (
        "tmp_log",
        "LogWrapper",
        "PandaID={}",
        False,
    )
    assert archive.key == [
        RunKey(expression="job.PandaID", columns=["JobSpec.PandaID"])
    ]
    (run,) = prints["pkg/proxy.py::DBProxy.run"].runs
    assert run.mark == "<PandaID={}>"
    assert [key.columns for key in run.key] == [["JobSpec.PandaID"]]
    (statement,) = prints["pkg/proxy.py::DBProxy.archiveJob"].statements
    assert statement.runs == [_line(PROXY, "R0")]


def test_a_mark_given_none_is_a_time_stamp_or_nothing_as_its_factory_writes(
    tmp_path: Path,
) -> None:
    fragment = _build(tmp_path, [], marks=MARKS)
    (node,) = fragment.function_prints
    by_logger = {run.logger: run for run in node.runs}
    time = [RunKey(expression="", columns=[RUN_KEY_TIME])]
    assert by_logger["a"].key == time
    assert by_logger["b"].key == []
    assert by_logger["c"].key == time
    assert by_logger["d"].key == []
    assert by_logger["e"].mark == "<jediTaskID={} n={}>"
    line = _line(MARKS, "M0")
    no_use = KeyStop(kind="no_use", at=["marks"])
    assert [(key.columns, key.stops) for key in by_logger["e"].key] == [
        ([], [KeyStop(kind="undeclared", name="task", at=[f"marks:{line}"]), no_use]),
        ([], [KeyStop(kind="no_caller", name="n", at=["marks"]), no_use]),
    ]
    assert [statement.runs for statement in node.statements] == [
        [by_logger[name].line] for name in "abcde"
    ]


def test_a_run_bound_in_a_loop_starts_anew_each_turn(tmp_path: Path) -> None:
    """``ContentsFeeder``'s ``tmpLog = MsgWrapper(..., f"<jediTaskID={...} gshare={...}>")`` at 173 inside the loop at
    146: the same task's turns, hours apart, print under one mark, each turn a run of its own.  The run says the loop
    it starts anew in; one bound before the loop says none."""
    fragment = _build(tmp_path, [], marks=TURNS)
    (node,) = fragment.function_prints
    by_logger = {run.logger: run for run in node.runs}
    assert (by_logger["tmpLog"].per_turn_of, by_logger["head"].per_turn_of) == (_line(TURNS, "L0"), 0)


def test_an_objects_run_is_its_init_logger_unless_bound_again(tmp_path: Path) -> None:
    fragment = _build(
        tmp_path,
        [
            ("watcher", "Watcher.run", "A7", "JobSpec.jobStatus"),
            ("watcher", "Rebinder.run", "A8", "JobSpec.jobStatus"),
        ],
        spec=SPEC,
        proxy=PROXY,
        watcher=WATCHER,
    )
    prints = {node.owner: node for node in fragment.function_prints}
    (run,) = prints["pkg/watcher.py::Watcher.run"].runs
    assert (run.line, run.at, run.logger, run.object) == (
        _line(WATCHER, "W0"),
        "pkg/watcher.py::Watcher.__init__",
        "self.logger",
        True,
    )
    assert run.key == [
        RunKey(
            expression="str(pandaID)",
            stops=[
                KeyStop(
                    kind="no_caller",
                    name="pandaID",
                    at=["Watcher.__init__"],
                ),
                KeyStop(kind="no_use", at=["Watcher.__init__"]),
            ],
        )
    ]
    (statement,) = prints["pkg/watcher.py::Watcher.run"].statements
    assert statement.runs == [_line(WATCHER, "W0")]
    (pair,) = _branch(fragment, "A7").history or []
    assert (pair.call, pair.runs, pair.row) == (
        _line(WATCHER, "W2"),
        [_line(WATCHER, "W0")],
        HISTORY_ROW_SAME,
    )
    assert prints["pkg/watcher.py::Rebinder.run"].runs == []
    (rebound,) = _branch(fragment, "A8").history or []
    assert (rebound.runs, rebound.run_hole) == (
        [],
        runs.RUN_OBJECT_REBOUND.format(
            logger="self.logger", where="pkg/watcher.py::Rebinder.reset"
        ),
    )


def test_the_gate_passes_on_the_build_and_fails_on_a_write_no_reader_finds(
    tmp_path: Path,
) -> None:
    fragment = _proxy(
        tmp_path, ("DBProxy.archiveJob", "A1"), ("DBProxy.set_status", "A5")
    )
    assert history_pairs_resolve(fragment).passed
    (followed,) = _branch(fragment, "A5").history or []
    followed.row_via = [
        "pkg/proxy.py::DBProxy.run:1 -> pkg/proxy.py::DBProxy.archive_history job",
        *followed.row_via[1:],
    ]
    result = history_pairs_resolve(fragment)
    assert not result.passed
    assert any(
        "no call binding of the line into the callee" in failure
        for failure in result.failures
    )
    followed.row_via = [
        f"pkg/proxy.py::DBProxy.run:{_line(PROXY, 'C2')} -> pkg/proxy.py::DBProxy.archive_history other",
        *followed.row_via[1:],
    ]
    result = history_pairs_resolve(fragment)
    assert any(
        "the call hands no path held as the one the callee takes" in failure
        for failure in result.failures
    )
    for row in fragment.reach_graph:
        row.history = []
    result = history_pairs_resolve(fragment)
    assert not result.passed
    assert any("is no history call" in failure for failure in result.failures)


SETUP = """\
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Setup:
    def __init__(self, jobs: list[JobSpec]):
        self.jobs = jobs
        self.proxy: DBProxy = DBProxy()

    def run(self):
        tag = self.jobs[0]
        for one in self.jobs:
            pass
        self.assign()  # S1
        self.archive()  # S2

    def assign(self):
        for job in self.jobs + [None]:
            job.jobStatus = "assigned"  # A20

    def archive(self):
        for job in self.jobs:
            self.proxy.note_change(job.PandaID, job.jobStatus)  # H20
"""


def test_a_loop_over_a_sum_runs_over_its_terms_and_the_object_is_any_element(
    tmp_path: Path,
) -> None:
    """setupper: ``for job in self.jobs + [None]``; the caller reads ``self.jobs[0]`` too, but the arm's is any job."""
    fragment = _build(
        tmp_path,
        [("setup", "Setup.assign", "A20", "JobSpec.jobStatus")],
        spec=SPEC,
        proxy=PROXY,
        setup=SETUP,
    )
    (pair,) = [
        one
        for one in _branch(fragment, "A20").history or []
        if one.call == _line(SETUP, "S2")
    ]
    assert (pair.level, pair.caller, pair.point, pair.row, pair.object) == (
        1,
        "pkg/setup.py::Setup.run",
        _line(SETUP, "S1"),
        HISTORY_ROW_CAN,
        "self.jobs[]",
    )


KEYS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy
from pkg.spec import JobSpec

_logger = None


def sender_of():
    return None


class Keys(DBProxy):
    def kill(self, panda_id):
        tmp_log = LogWrapper(_logger, f"PandaID={panda_id}")  # K1
        tmp_log.debug("kill")
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID=:PandaID", {":PandaID": panda_id, ":s": "x"})

    def peek(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K2
        tmp_log.debug("peek")
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE pandaid=:id", {":id": pid})

    def refine(self, job_id):
        tmp_log = LogWrapper(_logger, f"<job={job_id}>")  # K3
        tmp_log.debug("refine")
        self.read_params(job_id)

    def read_params(self, panda_id):
        self.select_params(panda_id)

    def select_params(self, one):
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:p", {":p": one})

    def other_table(self, task_id):
        tmp_log = LogWrapper(_logger, f"<task={task_id}>")  # K4
        tmp_log.debug("other")
        self.cur.execute("SELECT taskName FROM ATLAS_PANDA.T_TASK WHERE taskID=:t", {":t": task_id})  # K5
        self.cur.execute("SELECT status FROM ATLAS_PANDA.T_TASK WHERE taskID=:t", {":t": task_id})  # K5b

    def listed(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K6
        tmp_log.debug("listed")
        self.peek_jobs([pid])  # K7

    def peek_jobs(self, ids):
        for one in ids:
            self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:p", {":p": one})

    def aliased(self, panda_id):
        tmp_log = LogWrapper(_logger, f"<id={panda_id}>")  # K11
        tmp_log.debug("aliased")
        tmp_id = panda_id
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:p", {":p": tmp_id})

    def part(self, task):
        tmp_log = LogWrapper(_logger, f"<id={task.panda_id}>")  # K12
        tmp_log.debug("part")
        self.select_part(task)

    def select_part(self, one):
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:p", {":p": one.panda_id})

    def made(self, pid):
        held = self.make(pid)
        tmp_log = LogWrapper(_logger, f"<id={held.panda_id}>")  # K13
        tmp_log.debug("made")

    def make(self, one):
        held = Box()
        held.panda_id = one
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:p", {":p": held.panda_id})
        return held

    def handed_on(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K14
        tmp_log.debug("handed on")
        self.many(pid)  # K15
        senders = {"x": sender_of()}
        senders["x"].send(pid)  # K16

    def many(self, *ids):
        pass

    def deep(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K17
        tmp_log.debug("deep")
        box = Box()
        box.a.b.c.d.e.f.g = pid  # K18

    def bound(self, job: JobSpec):
        tmp_id = job.PandaID
        tmp_log = LogWrapper(_logger, f"<PandaID={tmp_id}>")  # K8
        tmp_log.debug("bound")

    def handed_key(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K21
        tmp_log.debug("handed key")

    def hands_key(self, job: JobSpec):
        self.handed_key(job.PandaID)

    def deep_key(self, pid):
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K25
        tmp_log.debug("deep key")

    def through_once(self, tmp_id):
        self.deep_key(tmp_id)  # K22

    def through_caller(self, job: JobSpec):
        self.through_once(job.PandaID)

    def defaulted(self, pid=None):  # K26
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # K23
        tmp_log.debug("defaulted")

    def hands_default(self):
        self.defaulted()

    def hands_spread(self, *ids):
        self.defaulted(*ids)  # K24


class Closer:
    def __init__(self, job: JobSpec):
        self.panda_id = job.PandaID
        self.logger = LogWrapper(_logger, f"<PandaID={self.panda_id}>")  # K9

    def run(self):
        self.logger.debug("close")


class Adder:
    def __init__(self, job_id):
        self.job_id = job_id
        self.logger = LogWrapper(_logger, str(self.job_id))  # K10

    def run(self):
        self.logger.debug("add")


class Box:
    def send(self, one):
        pass


class Sender:
    def __init__(self, pid):
        self.pid = pid
        self.logger = LogWrapper(_logger, str(self.pid))  # K19
        senders = {"x": sender_of()}
        senders["x"].send(self.pid)  # K20

    def run(self):
        self.logger.debug("send")
"""


def _keys(tmp_path: Path) -> dict[int, RunKey]:
    """The one key of each run of KEYS, by the line the run starts on."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, keys=KEYS)
    found: dict[int, RunKey] = {}
    for node in fragment.function_prints:
        for run in node.runs:
            (found[run.line],) = run.key
    return found


def test_a_key_no_declaration_names_is_the_column_its_function_uses_it_as(
    tmp_path: Path,
) -> None:
    """A key of a row the function writes, a term it reads rows by (spelled as the class declares it), two calls down;
    named, it still says where a reading stopped: a parameter no call of is placed, a value no use names."""
    keys = _keys(tmp_path)
    stops = {
        "K1": [KeyStop(kind="no_caller", name="panda_id", at=["Keys.kill"])],
        "K2": [],
        "K3": [KeyStop(kind="no_caller", name="job_id", at=["Keys.refine"])],
        "K8": [KeyStop(kind="no_use", at=["Keys.bound"])],
    }
    for marker, said in stops.items():
        key = keys[_line(KEYS, marker)]
        assert (key.columns, key.stops) == (["JobSpec.PandaID"], said), marker


REBOUND = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Keys(DBProxy):
    def rebound(self, pid):
        pid = pid.strip()
        tmp_log = LogWrapper(_logger, f"<pid={pid}>")  # R1
        tmp_log.debug("rebound")

    def later(self, pid, limit: int):
        tmp_log = LogWrapper(_logger, f"<pid={pid} limit={limit}>")  # R2
        limit = naive_utcnow() - datetime.timedelta(minutes=limit)
        tmp_log.debug("later")
"""


def test_a_hole_of_a_mark_holding_a_parameter_as_handed_names_it(tmp_path: Path) -> None:
    """``limit={timeLimit}`` in ``reactivatePendingTasks_JEDI``'s mark prints the minutes its statement's amount waits
    for, so the hole names the parameter as the amount's needs spell it (:attr:`RunKey.parameter`).  A parameter
    bound again before the mark, an attribute of one, a local holding another value: none.  One bound again after
    the mark is still the call's value where the mark prints it."""
    keys = _keys(tmp_path)
    parameters = {marker: keys[_line(KEYS, marker)].parameter for marker in ("K1", "K23", "K12", "K13", "K8")}

    assert parameters == {"K1": "kill.panda_id", "K23": "defaulted.pid", "K12": "", "K13": "", "K8": ""}

    fragment = _build(tmp_path / "rebound", [], spec=SPEC, proxy=PROXY, keys=REBOUND)
    runs = {run.line: [key.parameter for key in run.key] for node in fragment.function_prints for run in node.runs}

    assert runs[_line(REBOUND, "R1")] == [""]
    assert runs[_line(REBOUND, "R2")] == ["later.pid", "later.limit"]


def test_a_key_is_the_column_it_is_used_as_wherever_it_is_followed(
    tmp_path: Path,
) -> None:
    """Followed as an object is: inside a list to a callee looping over it, through a name the function gives it, as a part of an object handed whole, and into the call returning the object it is read from."""
    keys = _keys(tmp_path)
    stops = {
        "K6": [KeyStop(kind="no_caller", name="pid", at=["Keys.listed"])],
        "K11": [KeyStop(kind="no_caller", name="panda_id", at=["Keys.aliased"])],
        "K12": [
            KeyStop(
                kind="undeclared", name="task", at=[f"Keys.part:{_line(KEYS, 'K12')}"]
            )
        ],
        "K13": [
            KeyStop(
                kind="undeclared", name="held", at=[f"Keys.made:{_line(KEYS, 'K13')}"]
            )
        ],
    }
    for marker, said in stops.items():
        key = keys[_line(KEYS, marker)]
        assert (key.columns, key.stops) == (["JobSpec.PandaID"], said), marker


def test_a_key_its_uses_name_no_rows_column_says_where_the_reading_stopped(
    tmp_path: Path,
) -> None:
    """A table no class holds names no column, its sites said once; where following it stops, the stop says where."""
    keys = _keys(tmp_path)
    sites = [
        f"Keys.other_table:{_line(KEYS, 'K5')}",
        f"Keys.other_table:{_line(KEYS, 'K5b')}",
    ]
    assert (keys[_line(KEYS, "K4")].columns, keys[_line(KEYS, "K4")].stops) == (
        [],
        [
            KeyStop(kind="no_caller", name="task_id", at=["Keys.other_table"]),
            KeyStop(kind="no_class", name="T_TASK.taskID", at=sites),
        ],
    )
    assert (keys[_line(KEYS, "K14")].columns, keys[_line(KEYS, "K14")].stops) == (
        [],
        [
            KeyStop(kind="no_caller", name="pid", at=["Keys.handed_on"]),
            KeyStop(kind="spread", at=[f"Keys.handed_on:{_line(KEYS, 'K15')}"]),
            KeyStop(kind="hole", at=[f"Keys.handed_on:{_line(KEYS, 'K16')}"]),
        ],
    )
    assert (keys[_line(KEYS, "K17")].columns, keys[_line(KEYS, "K17")].stops) == (
        [],
        [
            KeyStop(kind="no_caller", name="pid", at=["Keys.deep"]),
            KeyStop(
                kind="capped",
                name="box.a.b.c.d.e.f.g",
                at=[f"Keys.deep:{_line(KEYS, 'K18')}"],
            ),
        ],
    )


def test_a_parameter_key_is_what_its_callers_hand_read_up_to_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``handed_key``'s pid is the ``job.PandaID`` its caller hands, ``deep_key``'s the one handed two calls up; a
    default is what a call leaving it hands, a spread says where it may fill the parameter; read one call up at most,
    the caller's parameter is where it stops."""
    keys = _keys(tmp_path)
    for marker, function in (("K21", "Keys.handed_key"), ("K25", "Keys.deep_key")):
        assert (keys[_line(KEYS, marker)].columns, keys[_line(KEYS, marker)].stops) == (
            ["JobSpec.PandaID"],
            [KeyStop(kind="no_use", at=[function])],
        ), marker
    assert keys[_line(KEYS, "K23")].stops == [
        KeyStop(
            kind="value", what="a literal", at=[f"Keys.defaulted:{_line(KEYS, 'K26')}"]
        ),
        KeyStop(
            kind="handed_spread",
            name="pid",
            at=[f"Keys.hands_spread:{_line(KEYS, 'K24')}"],
        ),
        KeyStop(kind="no_use", at=["Keys.defaulted"]),
    ]
    monkeypatch.setattr(keycolumns, "CALLERS_UP", 1)
    keys = _keys(tmp_path / "capped")
    assert keys[_line(KEYS, "K21")].columns == ["JobSpec.PandaID"]
    assert (keys[_line(KEYS, "K25")].columns, keys[_line(KEYS, "K25")].stops) == (
        [],
        [
            KeyStop(
                kind="callers_up", name="tmp_id", what="1", at=["Keys.through_once"]
            ),
            KeyStop(kind="no_use", at=["Keys.deep_key"]),
        ],
    )


def test_a_field_of_a_class_holding_no_row_is_read_in_its_class(tmp_path: Path) -> None:
    """``Closer.panda_id`` is assigned ``job.PandaID``; ``Adder.job_id`` a parameter no call of is placed."""
    keys = _keys(tmp_path)
    assert (keys[_line(KEYS, "K9")].columns, keys[_line(KEYS, "K9")].stops) == (
        ["Closer.panda_id", "JobSpec.PandaID"],
        [],
    )
    adder = keys[_line(KEYS, "K10")]
    assert adder.columns == ["Adder.job_id"]
    assert adder.stops == [
        KeyStop(kind="no_row", name="Adder"),
        KeyStop(kind="no_caller", name="job_id", at=["Adder.__init__"]),
        KeyStop(kind="no_use", at=["Adder.__init__"]),
    ]
    sender = keys[_line(KEYS, "K19")]
    assert sender.stops == [
        KeyStop(kind="no_row", name="Sender"),
        KeyStop(kind="no_caller", name="pid", at=["Sender.__init__"]),
        KeyStop(kind="hole", at=[f"Sender.__init__:{_line(KEYS, 'K20')}"]),
    ]


def test_a_keys_why_is_its_stops_said_and_is_not_kept_in_the_dump() -> None:
    """The wording is the reader's: rewording a stop moves no map."""
    key = RunKey(
        expression="task_id",
        stops=[
            KeyStop(kind="no_caller", name="task_id", at=["Keys.other_table"]),
            KeyStop(
                kind="no_class",
                name="T_TASK.taskID",
                at=["Keys.other_table:5", "Keys.other_table:6"],
            ),
        ],
    )
    assert key.why == (
        "task_id is a parameter of Keys.other_table, and no call of it is placed; "
        "keys T_TASK.taskID, a table no class holds, at Keys.other_table:5, Keys.other_table:6"
    )
    assert "why" not in key.model_dump()
    cut = RunKey(
        expression="pid",
        stops=[KeyStop(kind="cut", what="states", at=["Keys.deep"])],
    )
    assert cut.why == (
        "following it from Keys.deep stopped at its cap on states, so it can be used further than read"
    )
    assert RunKey(expression="", columns=[RUN_KEY_TIME]).why == ""


HANDED = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy
from pkg.spec import JobSpec

_logger = None


class Post(DBProxy):
    def process(self, job: JobSpec):
        tmp_log = LogWrapper(_logger, f"<PandaID={job.PandaID}>")  # L0
        tmp_log.debug("start")
        self.post(job, tmp_log)

    def post(self, job: JobSpec, log):
        log.debug("post")
        job.jobStatus = "done"  # L1
        self.note_change(job.PandaID, job.jobStatus)

    def quiet(self, job: JobSpec):
        _logger.debug("quiet")
        job.jobStatus = "quiet"  # L2
        self.note_change(job.PandaID, job.jobStatus)
"""


def test_a_pair_printing_through_a_handed_logger_is_in_the_run_of_who_builds_it(
    tmp_path: Path,
) -> None:
    """``doPostProcess(task_spec, tmp_log)``: the runs are the caller's that builds the logger; the module's marks none."""
    fragment = _build(
        tmp_path,
        [
            ("handed", "Post.post", "L1", "JobSpec.jobStatus"),
            ("handed", "Post.quiet", "L2", "JobSpec.jobStatus"),
        ],
        spec=SPEC,
        proxy=PROXY,
        handed=HANDED,
    )
    (handed,) = _branch(fragment, "L1").history or []
    assert (handed.caller, handed.runs, handed.runs_in, handed.run_hole) == (
        "pkg/handed.py::Post.post",
        [_line(HANDED, "L0")],
        "pkg/handed.py::Post.process",
        "",
    )
    (quiet,) = _branch(fragment, "L2").history or []
    assert (quiet.runs, quiet.runs_in, quiet.run_hole) == (
        [],
        "",
        runs.RUN_MODULE.format(logger="_logger"),
    )
    assert history_pairs_resolve(fragment).passed
    handed.runs_in = ""
    assert any(
        "is not one of the caller's runs" in one
        for one in history_pairs_resolve(fragment).failures
    )


def test_a_statement_printing_through_a_handed_logger_names_the_run_that_builds_it(
    tmp_path: Path,
) -> None:
    """``doGenerate`` prints through the ``tmpLog`` its caller binds: the statement names that run where a reader
    finds it, the caller's node and line.  A statement on the owner's own logger, or the module's, names none."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, handed=HANDED)
    prints = {node.owner: node for node in fragment.function_prints}
    built = RunRef(owner="pkg/handed.py::Post.process", line=_line(HANDED, "L0"))
    (post,) = prints["pkg/handed.py::Post.post"].statements
    assert (post.runs, post.handed_runs) == ([], [built])
    (start,) = prints["pkg/handed.py::Post.process"].statements
    assert (start.runs, start.handed_runs) == ([_line(HANDED, "L0")], [])
    (quiet,) = prints["pkg/handed.py::Post.quiet"].statements
    assert (quiet.runs, quiet.handed_runs) == ([], [])
    assert history_pairs_resolve(fragment).passed
    post.handed_runs = [RunRef(owner="pkg/handed.py::Post.quiet", line=built.line)]
    assert any(
        "is in no node" in one for one in history_pairs_resolve(fragment).failures
    )


HANDED_MANY = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.spec import JobSpec

_logger = None


class Gen:
    def __init__(self, job: JobSpec):
        self.logger = LogWrapper(_logger, f"<PandaID={job.PandaID}>")  # G0

    def run(self):
        self.logger.debug("run")
        Plugin(self.logger).execute()


class Plugin:
    def __init__(self, log):
        self.log = log

    def execute(self):
        self.log.debug("execute")


def first(job: JobSpec):
    tmp_log = LogWrapper(_logger, f"<PandaID={job.PandaID}>")  # F0
    tmp_log.debug("first")
    helper(tmp_log)


def second(job: JobSpec):
    tmp_log = LogWrapper(_logger, f"<jediTaskID={job.jediTaskID}>")  # S0
    tmp_log.debug("second")
    helper(tmp_log)


class Proxy:
    def create_tagged_logger(self, comment, tag=None):
        return LogWrapper(_logger, f"{comment} < {tag} >")

    def archive(self, job: JobSpec):
        tmp_log = self.create_tagged_logger("archive", f"PandaID={job.PandaID}")  # C0
        tmp_log.debug("archive")
        helper(tmp_log)


def helper(log):
    log.debug("help")
"""


def test_a_handed_logger_names_every_run_it_can_be_and_an_objects_run_by_a_node_holding_it(
    tmp_path: Path,
) -> None:
    """``dump_error_message`` is handed every DB proxy method's logger, and names a run for each -- one made by
    ``create_tagged_logger`` where the caller binds it.  An object's run whose ``__init__`` prints nothing is named
    by the class's method that prints and so holds it."""
    fragment = _build(tmp_path, [], spec=SPEC, many=HANDED_MANY)
    prints = {node.owner: node for node in fragment.function_prints}
    (helped,) = prints["pkg/many.py::helper"].statements
    assert helped.handed_runs == [
        RunRef(owner="pkg/many.py::Proxy.archive", line=_line(HANDED_MANY, "C0")),
        RunRef(owner="pkg/many.py::first", line=_line(HANDED_MANY, "F0")),
        RunRef(owner="pkg/many.py::second", line=_line(HANDED_MANY, "S0")),
    ]
    assert "pkg/many.py::Gen.__init__" not in prints
    (executed,) = prints["pkg/many.py::Plugin.execute"].statements
    assert executed.handed_runs == [
        RunRef(owner="pkg/many.py::Gen.run", line=_line(HANDED_MANY, "G0"))
    ]
    assert history_pairs_resolve(fragment).passed


HOLES = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy
from pkg.spec import JobSpec

_logger = None


class Holes(DBProxy):
    def massage(self, job: JobSpec, status):
        tmp_log = LogWrapper(_logger, "<massage>")
        tmp_msg = f"pick {status} after {job.PandaID}"  # M1
        tmp_log.debug(tmp_msg)  # M2
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": status})
        tmp_log.debug(f"picked {len(status)}")  # M3

    def handed(self, status):
        tmp_log = LogWrapper(_logger, f"<status={status}>")  # M4
        tmp_log.debug(f"pick {status}")  # M5
        self.pick(status)

    def pick(self, one):
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": one})
"""


def test_a_message_hole_says_the_column_its_value_is_where_the_message_is_written(
    tmp_path: Path,
) -> None:
    """``doForPriorityMassage`` names the rows it boosts by ``prodUserName`` and ``workingGroup`` in its messages, not
    in a mark, and a reader asks a log by them.  A hole of the message is read as a mark's is, where the message is
    written out -- here a local built before the print -- by its declaration or its uses; a value no column is says
    where the reading stopped."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, holes=HOLES)
    (node,) = [
        one for one in fragment.function_prints if one.owner.endswith("Holes.massage")
    ]
    holes = {
        (hole.expression, hole.line): hole
        for st in node.statements
        for row in st.rows
        for hole in row.holes
    }

    status = holes[("status", _line(HOLES, "M1"))]
    assert (status.columns, status.stops) == (
        ["JobSpec.jobStatus"],
        [KeyStop(kind="no_caller", name="status", at=["Holes.massage"])],
    )
    assert holes[("job.PandaID", _line(HOLES, "M1"))].columns == ["JobSpec.PandaID"]
    counted = holes[("len(status)", _line(HOLES, "M3"))]
    assert counted.columns == []
    assert [stop.kind for stop in counted.stops] == ["value", "no_use"]


LITERALS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

_logger = None


class Broker:
    def summary(self, tmp_log, n, message):
        tmp_log.debug(f"{n} candidates passed {message}")  # L1

    def check(self, candidates):
        tmp_log = LogWrapper(_logger, "<check>")
        self.summary(tmp_log, len(candidates), "status check")
        self.summary(tmp_log, len(candidates), "input data check")

    def retry(self):
        tmp_log = LogWrapper(_logger, "<retry>")
        n_tries = 3
        tmp_log.debug(f"giving up after {n_tries}")  # L2

    def named(self, name):
        tmp_log = LogWrapper(_logger, "<named>")
        tmp_log.debug(f"for {name}")  # L3
"""


def test_a_message_hole_every_way_of_which_is_a_literal_prints_those_alone(tmp_path: Path) -> None:
    """``JobBrokerBase.add_summary_message`` prints ``f"{n} candidates passed {message}"`` with one of the texts its
    callers hand: the hole's class is those texts, so a record of another row holding the same words -- the caller's
    own ``"N candidates passed data check"`` -- is not this row's line.  A constant a name is bound to is a literal
    too; a parameter no caller is read for, or a count, prints any text."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, literals=LITERALS)
    rows = {
        row.holes[-1].line: row
        for node in fragment.function_prints
        for st in node.statements
        for row in st.rows
        if row.holes
    }
    summary = rows[_line(LITERALS, "L1")]
    counted, message = summary.holes
    assert (counted.literals, message.literals) == ([], ["input data check", "status check"])
    assert summary.capture.endswith("candidates\\ passed\\ (input\\ data\\ check|status\\ check)")
    assert trace.reads_whole(summary, "<check>", "35 candidates passed status check")
    assert trace.reads_whole(summary, "<check>", "35 candidates passed data check") is False
    # The name bound to a constant is read as the constant where it is bound.
    (retried,) = [row for row in rows.values() if row.capture.startswith("giving")]
    assert (retried.holes[0].literals, retried.capture) == (["3"], "giving\\ up\\ after\\ (3)")
    assert rows[_line(LITERALS, "L3")].holes[0].literals == []


ROWS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def sent(self):
        tmp_log = LogWrapper(_logger, "<sent>")
        self.cur.execute("SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "sent"})
        res = self.cur.fetchall()
        for (panda_id, status) in res:
            tmp_log.debug(f"sent {panda_id} in {status}")  # W1
        for row in res:
            tmp_log.debug(f"row {row}")  # W2
        for other in self.others():
            tmp_log.debug(f"other {other}")  # W3
        ids = ""
        for (panda_id, status) in res:
            ids += f"{panda_id},"
        ids = ids[:-1]
        tmp_log.debug(f"ids {ids}")  # W4
        jobs = []
        for (panda_id, status) in res:
            jobs.append(status)
        self.others(jobs)
        jobs = []
        for (panda_id, status) in res:
            jobs.append(panda_id)
        if len(jobs):
            tmp_log.debug(f"kill ({str(jobs[0:100])})")  # W5
            tmp_log.debug(f"first {jobs[0]}")  # W6
        jobs = self.others()
        tmp_log.debug(f"again ({str(jobs[0:100])})")  # W8
        more = []
        for (panda_id, status) in res:
            more.append(panda_id)
        more.extend(self.others())
        tmp_log.debug(f"more ({str(more[0:100])})")  # W7
        self.cur.execute(
            "SELECT jobStatus,MAX(PandaID),COUNT(*) FROM ATLAS_PANDA.jobsActive4 "
            "WHERE jobStatus IN (:s1,:s2) GROUP BY jobStatus",
            {":s1": "sent", ":s2": "running"},
        )
        grouped = self.cur.fetchall()
        for (status, newest, n) in grouped:
            tmp_log.debug(f"newest {newest} of {n} in {status}")  # W9

    def others(self):
        return [1, 2]
"""


def _row_holes(tmp_path: Path, read_rows: bool) -> dict[tuple[str, int], SkeletonHole]:
    fragment = _build(
        tmp_path, [], read_rows=read_rows, spec=SPEC, proxy=PROXY, rows=ROWS
    )
    (node,) = [
        one for one in fragment.function_prints if one.owner.endswith("Rows.sent")
    ]
    return {
        (hole.expression, hole.line): hole
        for st in node.statements
        for row in st.rows
        for hole in row.holes
    }


def test_a_message_hole_that_is_a_select_item_of_a_statement_s_rows_is_that_item_s_column(
    tmp_path: Path,
) -> None:
    """``copyArchive``'s ``for (id,) in res`` over ``SELECT PandaID FROM jobsActive4`` prints ``id``: the loop's
    target is read no further than an element of ``res``, though the guards' ways read the same value as the select
    item.  Read so, each target unpacked from a row is its item's column, and the element stop goes; a row whole is
    the rows but no one item, and says so; a loop over what is no statement's rows keeps its element stop."""
    before = _row_holes(tmp_path / "before", read_rows=False)
    sent = before[("panda_id", _line(ROWS, "W1"))]
    assert sent.columns == []
    assert [stop.kind for stop in sent.stops] == ["element", "no_use"]

    holes = _row_holes(tmp_path / "after", read_rows=True)
    sent = holes[("panda_id", _line(ROWS, "W1"))]
    assert (sent.columns, [stop.kind for stop in sent.stops]) == (
        ["JobSpec.PandaID"],
        ["no_use"],
    )
    assert holes[("status", _line(ROWS, "W1"))].columns == ["JobSpec.jobStatus"]
    row = holes[("row", _line(ROWS, "W2"))]
    assert row.columns == []
    assert "element" not in [stop.kind for stop in row.stops]
    (item,) = [stop for stop in row.stops if stop.kind == "row_item"]
    # The statement on the line of its execute, three above W1; a row of two items holds neither whole.
    assert (item.name.rpartition("@")[2], item.what) == (
        str(_line(ROWS, "W1") - 3),
        "no item",
    )
    other = holes[("other", _line(ROWS, "W3"))]
    assert (other.columns, [stop.kind for stop in other.stops][:1]) == ([], ["element"])


def test_a_message_hole_printing_a_list_of_a_select_item_s_values_is_that_item_s_column_listed(
    tmp_path: Path,
) -> None:
    """copyArchive's ``killJobs for Pending ({str(jobs[iJob:iJob + nJob])})``: the ``jobs`` the print reads is made
    empty and only appended to, each ``id`` of the rows of ``SELECT PandaID``, so a slice of it prints that column's
    values, several at once (:attr:`SkeletonHole.listed`); an item of it, one.  The name's other bindings are other
    lists -- copyArchive makes ``jobs`` again for each query, hands one whole to ``Client.kill_jobs`` and binds it to
    ``jobsMap[site]`` -- and say nothing of this one: the statuses appended to the first ``jobs`` here, which is
    handed to a call, are not in it, and the ``jobs`` bound to a call's value after it is not a list read here.  A
    list that is also extended holds what else it was given too: not read."""
    holes = _row_holes(tmp_path, read_rows=True)
    kill = holes[("str(jobs[0:100])", _line(ROWS, "W5"))]
    assert (kill.columns, kill.listed) == (["JobSpec.PandaID"], True)
    first = holes[("jobs[0]", _line(ROWS, "W6"))]
    assert (first.columns, first.listed) == (["JobSpec.PandaID"], False)
    again = holes[("str(jobs[0:100])", _line(ROWS, "W8"))]
    assert again.listed is False
    more = holes[("str(more[0:100])", _line(ROWS, "W7"))]
    assert (more.columns, more.listed) == ([], False)


CALLED_ROWS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def lock(self, use):
        if use:
            sql = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s"
        else:
            sql = "SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s"
        self.cur.execute(sql, {":s": "defined"})
        resList = self.cur.fetchall()
        retList = []
        for tmpItem in resList:
            retList.append(tmpItem)
        retList.sort()
        return True, retList

    def one(self):
        self.cur.execute("SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "sent"})
        res = self.cur.fetchone()
        return res

    def pick(self, defined):
        tmp_log = LogWrapper(_logger, "<pick>")
        if defined:
            sql = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus=:s"
        else:
            sql = "SELECT PandaID,modificationTime FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s"
        self.cur.execute(sql, {":s": "defined"})
        res = self.cur.fetchall()
        for (own, also) in res:
            tmp_log.debug(f"own {own} {also}")  # C6
        return res

    def sent(self):
        tmp_log = LogWrapper(_logger, "<sent>")
        status, res = self.lock(True)
        jediJobs = []
        for id, job_status in res:
            if job_status == "defined":
                jediJobs.append(id)
        iJob = 0
        while iJob < len(jediJobs):
            tmp_log.debug(f"reassign ({jediJobs[iJob:iJob + 100]})")  # C1
            iJob += 100
        for row in res:
            tmp_log.debug(f"row {row}")  # C2
        (first, state) = self.one()
        tmp_log.debug(f"one {first} in {state}")  # C3
        for (panda_id, second) in res:
            tmp_log.debug(f"second {second}")  # C4
        for (picked, other) in self.pick(True):
            tmp_log.debug(f"picked {picked} {other}")  # C5
"""


def test_a_message_hole_printing_a_callee_s_rows_item_is_that_item_s_column(tmp_path: Path) -> None:
    """copyArchive's ``reassignJobs for JEDI defined jobs ({jediJobs[iJob:iJob + nJob]})``: ``jediJobs`` is filled
    with the ``id`` of each row ``taskBuffer.lockJobsForReassign`` returns, ``SELECT PandaID,lockedby`` run in the
    callee.  The callee's rows come back as the rows whole, and the caller's loop takes a row and then its first
    item: that item is ``PandaID``, as where the caller ran the statement itself -- through the tuple returned, the
    list the rows are appended to and the statement's two texts, whose first items agree.  A row whole is still no
    one item, nor is a second item only one of the texts has; the items of a fetched row a callee returns are
    theirs."""
    fragment = _build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=CALLED_ROWS)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.sent")]
    holes = {(hole.expression, hole.line): hole for st in node.statements for row in st.rows for hole in row.holes}
    kill = holes[("jediJobs[iJob:iJob + 100]", _line(CALLED_ROWS, "C1"))]
    assert (kill.columns, kill.listed, [stop.kind for stop in kill.stops]) == (["JobSpec.PandaID"], True, ["no_use"])
    row = holes[("row", _line(CALLED_ROWS, "C2"))]
    assert (row.columns, [(stop.kind, stop.what) for stop in row.stops][:1]) == ([], [("row_item", "no item")])
    assert holes[("first", _line(CALLED_ROWS, "C3"))].columns == ["JobSpec.PandaID"]
    assert holes[("state", _line(CALLED_ROWS, "C3"))].columns == ["JobSpec.jobStatus"]
    second = holes[("second", _line(CALLED_ROWS, "C4"))]
    assert (second.columns, [stop.what for stop in second.stops][:1]) == ([], ["texts differ"])


def test_a_select_item_whose_texts_name_one_attribute_by_several_tables_is_that_attribute(tmp_path: Path) -> None:
    """lockJobsForReassign picks its table by the statuses it is asked for, ``jobsDefined4`` or ``jobsActive4``: the
    first select item is ``jobsdefined4.pandaid`` on one text and ``jobsactive4.pandaid`` on the other, both
    ``JobSpec.PandaID`` -- read so in the function and in its caller.  An item the texts give two attributes, or one
    no class declares, is none."""
    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    fragment = _build(
        tmp_path, [], entities=[*ENTITIES, defined], read_rows=True, spec=SPEC, proxy=PROXY, rows=CALLED_ROWS
    )
    holes = {
        (hole.expression, hole.line): hole
        for node in fragment.function_prints
        for st in node.statements
        for row in st.rows
        for hole in row.holes
    }
    for name, marker in (("own", "C6"), ("picked", "C5")):
        assert holes[(name, _line(CALLED_ROWS, marker))].columns == ["JobSpec.PandaID"]
    for name, marker in (("also", "C6"), ("other", "C5")):
        hole = holes[(name, _line(CALLED_ROWS, marker))]
        assert (hole.columns, [stop.what for stop in hole.stops if stop.kind == "row_item"]) == ([], ["texts differ"])


def test_a_message_hole_printing_a_column_s_max_over_a_group_is_that_aggregate_not_the_column(
    tmp_path: Path,
) -> None:
    """copyArchive's ``maxModTime={maxModificationTime}``: the item is ``MAX(creationTime)`` of ``jobsDefined4``
    grouped by ``jobDefinitionID, ...`` -- the greatest of a group's values, no row's.  So the hole names no column,
    and says the aggregate (:attr:`SkeletonHole.aggregate`): the function, the column and the grouping, as the
    classes declare them.  A ``COUNT(*)`` is no column's value either: how many rows the group has, no column; the
    grouping column itself is that column."""
    holes = _row_holes(tmp_path, read_rows=True)
    line = _line(ROWS, "W9")
    newest = holes[("newest", line)]
    assert newest.columns == []
    assert newest.aggregate is not None
    assert (newest.aggregate.fn, newest.aggregate.column, newest.aggregate.group_by) == (
        "MAX",
        "JobSpec.PandaID",
        ["JobSpec.jobStatus"],
    )
    counted = holes[("n", line)]
    assert counted.columns == []
    assert counted.aggregate is not None
    assert (counted.aggregate.fn, counted.aggregate.column, counted.aggregate.group_by) == (
        "COUNT",
        "",
        ["JobSpec.jobStatus"],
    )
    assert (holes[("status", line)].columns, holes[("status", line)].aggregate) == (["JobSpec.jobStatus"], None)


def test_a_message_hole_holding_a_text_made_from_a_select_item_is_not_that_item_s_column(
    tmp_path: Path,
) -> None:
    """``registerTaskInOneShot_JEDI``'s ``tmpErrStr += f"{tmpJediTaskID},"`` over ``SELECT jediTaskID`` rows, then
    ``tmpErrStr = tmpErrStr[:-1]``, prints a text made from the item, not the item: it says so (``row_item``) and
    names no column."""
    holes = _row_holes(tmp_path, read_rows=True)
    ids = holes[("ids", _line(ROWS, "W4"))]
    assert ids.columns == []
    made = [stop.what for stop in ids.stops if stop.kind == "row_item"]
    assert made and all(
        what.startswith("a value made from jobsactive4.pandaid (") for what in made
    ), made


def _handed(tmp_path: Path) -> tuple[list[str], SkeletonHole]:
    """``Holes.handed``'s mark key columns and its message's hole."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, holes=HOLES)
    (node,) = [
        one for one in fragment.function_prints if one.owner.endswith("Holes.handed")
    ]
    (run,) = node.runs
    (key,) = run.key
    (hole,) = [
        hole
        for st in node.statements
        for row in st.rows
        for hole in row.holes
        if hole.line == _line(HOLES, "M5")
    ]
    return key.columns, hole


def test_a_message_hole_s_uses_are_followed_through_fewer_states_than_a_mark_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hole's value followed into the call using it, as a mark's is; capped at one state, the hole's follow stops
    there and says so, and the mark's, followed apart, still reaches the use."""
    columns, hole = _handed(tmp_path)
    assert columns == ["JobSpec.jobStatus"]
    assert (hole.columns, hole.stops) == (
        ["JobSpec.jobStatus"],
        [KeyStop(kind="no_caller", name="status", at=["Holes.handed"])],
    )
    monkeypatch.setattr(runs, "HOLE_STATES", 1)
    columns, hole = _handed(tmp_path / "capped")
    assert columns == ["JobSpec.jobStatus"]
    assert (hole.columns, hole.stops) == (
        [],
        [
            KeyStop(kind="no_caller", name="status", at=["Holes.handed"]),
            KeyStop(kind="cut", what="states", at=["Holes.handed"]),
        ],
    )


REWRITE_SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobStatus", "jobSubStatus", "ddmErrorCode", "ddmErrorDiag")


class DatasetSpec:
    _attributes = ("name", "state")
"""

REWRITTEN = """\
from pkg.spec import DatasetSpec, JobSpec


class Proxy:
    def updateJobs(self, jobs):
        for job in jobs:
            self.archiveJob(job)

    def archiveJob(self, job: JobSpec):
        var_map = {}
        var_map[":PandaID"] = job.PandaID
        var_map[":jobStatus"] = "failed"  # S1
        var_map[":jobSubStatus"] = job.jobSubStatus  # S2
        self.cur.execute(  # S3
            "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus,jobSubStatus=:jobSubStatus WHERE PandaID=:PandaID",
            var_map,
        )


class Adder:
    def __init__(self, job: JobSpec, proxy: Proxy):
        self.job = job
        self.proxy = proxy

    def plugin(self):
        try:
            self.job.name = "x"
        except Exception:
            self.job.ddmErrorDiag = "plugin failure"  # P1

    def parse(self):
        if self.job.ddmErrorCode:
            self.job.jobStatus = "failed"  # A2
            self.job.ddmErrorCode = 200  # A2C
            self.job.ddmErrorDiag = "missing output"  # A2D
        return 0

    def process(self, ok):
        self.job.jobStatus = "running"  # A1
        self.parse()  # C1
        self.plugin()  # C2
        if not ok:
            self.job.jobStatus = "failed"  # A3
        self.proxy.updateJobs([self.job])  # C3

    def mark(self, ds: DatasetSpec):
        ds.state = "done"  # D1

    def time_out(self, jobs):
        done = []
        for job in jobs:
            job.jobStatus = "failed"  # A4
            done.append(job)
        self.proxy.updateJobs(done)  # C4
"""


def _rewritten(tmp_path: Path) -> MapFragment:
    arms = [
        ("rewritten", "Adder.process", "A1", "JobSpec.jobStatus"),
        ("rewritten", "Adder.parse", "A2", "JobSpec.jobStatus"),
        ("rewritten", "Proxy.archiveJob", "S1", "JobSpec.jobStatus"),
        ("rewritten", "Adder.mark", "D1", "DatasetSpec.state"),
        ("rewritten", "Adder.time_out", "A4", "JobSpec.jobStatus"),
    ]
    return _build(tmp_path, arms, spec=REWRITE_SPEC, rewritten=REWRITTEN)


def _said(branch: Branch, column: str) -> list[tuple]:
    return [
        (
            one.level,
            one.how,
            one.line,
            [
                (
                    site.owner.rpartition("::")[2],
                    site.line,
                    site.how,
                    site.values,
                    site.written,
                )
                for site in one.sites
            ],
        )
        for one in branch.rewrites or []
        if one.column == column
    ]


def test_a_later_write_of_the_arm_s_column_is_read_in_its_function_and_in_the_calls_after_it(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "A1")
    said = _said(branch, "jobStatus")
    line = lambda marker: _line(REWRITTEN, marker)  # noqa: E731
    # The rewrite two statements down is a store, though the calls between may read the value first.
    a3 = (
        0,
        "store",
        line("A3"),
        [("Adder.process", line("A3"), "store", ["failed"], True)],
    )
    assert a3 in said
    # parse's run assigns it and writes no row: assigned only.
    c1 = (
        0,
        "call",
        line("C1"),
        [("Adder.parse", line("A2"), "store", ["failed"], False)],
    )
    assert c1 in said
    # updateJobs' run writes the column on the job's row by its key, a value of its own.
    (c3,) = [one for one in said if one[2] == line("C3")]
    assert ("Proxy.archiveJob", line("S3"), "row", ["failed"], True) in c3[3]
    # plugin writes no jobStatus.
    assert not [one for one in said if one[2] == line("C2")]
    assert branch.rewrites_open == []


def test_a_caller_s_later_writes_are_read_where_it_holds_the_arm_s_object(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "A2")
    said = _said(branch, "jobStatus")
    line = lambda marker: _line(REWRITTEN, marker)  # noqa: E731
    assert (
        1,
        "store",
        line("A3"),
        [("Adder.process", line("A3"), "store", ["failed"], True)],
    ) in said
    assert [one[2] for one in said if one[:2] == (1, "call")] == [line("C3")]
    assert {one.point for one in branch.rewrites or [] if one.level == 1} == {
        line("C1")
    }


def test_the_block_s_other_columns_are_the_arm_s_same_pass_and_read_for_later_writes(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "A2")
    line = lambda marker: _line(REWRITTEN, marker)  # noqa: E731
    assert [(one.column, one.line, one.values) for one in branch.same_pass or []] == [
        ("ddmErrorCode", line("A2C"), ["200"]),
        ("ddmErrorDiag", line("A2D"), ["missing output"]),
    ]
    # The plugin's except writes the text again, later in the pass.
    assert _said(branch, "ddmErrorDiag") == [
        (
            1,
            "call",
            line("C2"),
            [("Adder.plugin", line("P1"), "store", ["plugin failure"], False)],
        )
    ]
    assert _said(branch, "ddmErrorCode") == []


def test_an_sql_arm_s_same_pass_is_another_column_its_statement_sets_and_its_later_writes_are_not_read(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "S1")
    assert [(one.column, one.line, one.values) for one in branch.same_pass or []] == [
        ("jobSubStatus", _line(REWRITTEN, "S2"), ["runtime(job.jobSubStatus)"])
    ]
    assert branch.rewrites is None
    assert [one.why for one in branch.rewrites_open] == [REWRITE_NOT_ATTRIBUTE]


COPY_SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobStatus", "modificationTime", "stateChangeTime", "endTime")
"""

COPIES = """\
from pkg.spec import JobSpec


def naive_utcnow():
    return 0


class Proxy:
    def updateJob(self, job: JobSpec, inJobsDefined):
        job.modificationTime = naive_utcnow()  # M1
        if inJobsDefined:
            job.stateChangeTime = job.modificationTime  # passthrough(JobSpec.modificationTime) T1

    def finish(self, job: JobSpec, ok):
        if ok:
            job.modificationTime = naive_utcnow()  # M2
        job.endTime = job.modificationTime  # passthrough(JobSpec.modificationTime) T2

    def other(self, job: JobSpec, old: JobSpec):
        job.endTime = old.modificationTime  # passthrough(JobSpec.modificationTime) T3

    def reset(self, pandaID):
        self.cur.execute(  # passthrough(JobSpec.modificationTime) T4
            "UPDATE ATLAS_PANDA.jobsActive4 SET stateChangeTime=modificationTime WHERE PandaID=:PandaID",
            {":PandaID": pandaID},
        )
"""


def test_a_copy_names_the_writes_of_its_pass_it_copies(tmp_path: Path) -> None:
    """``updateJob``'s ``job.stateChangeTime = job.modificationTime`` under ``if inJobsDefined:`` copies 506's
    ``naive_utcnow()`` on every way, though the two are not one block (``same_pass``); a copy whose write runs on some
    ways only may copy what the object held before; a copy of another object's field no record here places, and a
    statement's ``SET stateChangeTime=modificationTime`` the row's column as it was."""
    markers = [f"passthrough(JobSpec.modificationTime) T{n}" for n in range(1, 5)]
    owners = ["Proxy.updateJob", "Proxy.finish", "Proxy.other", "Proxy.reset"]
    subjects = ["JobSpec.stateChangeTime", "JobSpec.endTime", "JobSpec.endTime", "JobSpec.stateChangeTime"]
    arms = [("copies", owner, marker, subject) for owner, marker, subject in zip(owners, markers, subjects, strict=True)]
    fragment = _build(tmp_path, arms, spec=COPY_SPEC, copies=COPIES)
    line = lambda marker: _line(COPIES, marker)  # noqa: E731
    read = [(_branch(fragment, marker).copied_from, _branch(fragment, marker).copied_open) for marker in markers]
    assert read == [
        ([line("M1")], ""),
        ([line("M2")], COPY_BEFORE),
        (None, COPY_UNREAD),
        ([], COPY_ROW),
    ]


def test_a_column_the_reach_record_keeps_no_assignment_of_is_said_not_read(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "D1")
    assert branch.rewrites == []
    assert [(one.column, one.why) for one in branch.rewrites_open] == [
        ("state", REWRITE_COLUMNS_UNRECORDED)
    ]


def test_each_reason_may_change_leaves_open_has_its_kind() -> None:
    from bamboo.codemap import objects

    assert (
        rewrites.open_kind(
            objects.NOT_FOLLOWED_KEY.format(column="jobStatus", key="job.PandaID")
        )
        == REWRITE_ROW_KEY
    )
    assert (
        rewrites.open_kind(objects.UNREAD_KEY.format(column="jobStatus"))
        == REWRITE_ROW_KEY
    )
    assert (
        rewrites.open_kind(
            objects.HOLE_NAMED.format(name="archiveJob", column="jobStatus")
        )
        == REWRITE_UNPLACED
    )
    assert rewrites.open_kind(objects.HOLE_UNNAMED) == REWRITE_UNPLACED
    assert (
        rewrites.open_kind(objects.NAMED_AT_RUN_TIME.format(column="jobStatus"))
        == REWRITE_RUN_TIME_COLUMNS
    )
    assert (
        rewrites.open_kind("the statement is not read: a name")
        == REWRITE_STATEMENT_UNREAD
    )


def test_a_call_handed_a_list_the_arm_s_object_is_put_in_is_read_for_later_writes(
    tmp_path: Path,
) -> None:
    branch = _branch(_rewritten(tmp_path), "A4")
    line = lambda marker: _line(REWRITTEN, marker)  # noqa: E731
    (c4,) = [one for one in _said(branch, "jobStatus") if one[2] == line("C4")]
    assert c4[:2] == (0, "call")
    assert ("Proxy.archiveJob", line("S3"), "row", ["failed"], True) in c4[3]


CALLED = """\
from pkg.spec import JobSpec


class Proxy:
    def store(self, jobs, bulk=False):
        for job in jobs:
            if not bulk:
                job.jobStatus = "direct"  # B1
            else:
                job.ddmErrorDiag = "bulk"  # B2


class Maker:
    def __init__(self, proxy: Proxy):
        self.proxy = proxy

    def make(self, job: JobSpec):
        job.jobStatus = "defined"  # M1
        self.proxy.store([job], bulk=True)  # M2

    def make_direct(self, job: JobSpec):
        job.jobStatus = "defined"  # M3
        self.proxy.store([job])  # M4
"""


def test_a_call_s_constants_rule_out_what_its_callee_s_ifs_keep_from_running(
    tmp_path: Path,
) -> None:
    """``store([job], bulk=True)`` never runs store's ``if not bulk:`` block, so its jobStatus is no later write of
    that call; ``store([job])`` leaves bulk False and runs it."""
    arms = [
        ("called", "Maker.make", "M1", "JobSpec.jobStatus"),
        ("called", "Maker.make_direct", "M3", "JobSpec.jobStatus"),
    ]
    fragment = _build(tmp_path, arms, spec=REWRITE_SPEC, called=CALLED)
    line = lambda marker: _line(CALLED, marker)  # noqa: E731
    bulk = _said(_branch(fragment, "M1"), "jobStatus")
    assert not [one for one in bulk if one[2] == line("M2")]
    direct = _said(_branch(fragment, "M3"), "jobStatus")
    (m4,) = [one for one in direct if one[2] == line("M4")]
    assert ("Proxy.store", line("B1"), "store", ["direct"], False) in m4[3]


PRIOR_SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobName", "jobStatus")
"""

PRIOR_WRITTEN = """\
import re

from pkg.spec import JobSpec


class Store:
    def insertNewJob(self, job: JobSpec, originPandaID):
        newJobName = re.sub("\\\\$ORIGINPANDAID", str(originPandaID), job.jobName)
        if newJobName != job.jobName:
            job.jobName = newJobName  # L1


class Gen:
    def augmented(self, job: JobSpec, flag):
        job.jobName = "t"  # A1
        if flag:
            job.jobName += ".x"  # G1

    def direct(self, job: JobSpec, flag):
        job.jobName = "t"  # A2
        if flag:
            job.jobName = job.jobName.strip()  # D1

    def other(self, job: JobSpec, src: JobSpec, flag):
        job.jobName = "t"  # A3
        if flag:
            job.jobName = src.jobName  # O1

    def two(self, job: JobSpec, flag, more):
        job.jobName = "t"  # A4
        if flag:
            name = job.jobName + "a"
        else:
            name = job.jobName + "b"
        if more:
            job.jobName = name  # T1

    def handed(self, store: Store, n):
        job = JobSpec()
        job.jobName = "t.$ORIGINPANDAID"  # A5
        store.insertNewJob(job, n)  # C1

    def name_it(self, job: JobSpec):
        job.jobName = "t"  # A6

    def outer(self):
        job = JobSpec()
        self.name_it(job)  # C2
        job.jobName = job.jobName + ".1"  # U1
"""


def test_a_store_reading_the_value_it_replaces_says_its_value_as_an_expression_of_it(
    tmp_path: Path,
) -> None:
    """A later store whose value reads the same holder's column -- in the value, by an augmented assignment, or in
    the one binding reaching the local it is -- says its value with the replaced one as ``PRIOR``, in the arm's
    function, in a call's run, and in a caller; another object's column, or a local two bindings reach, says
    nothing.  The arm's own function's later stores are under a test, so the arm's value reaches a read."""
    owners = ["augmented", "direct", "other", "two", "handed", "name_it"]
    arms = [
        ("prior", f"Gen.{owner}", f"A{n}", "JobSpec.jobName")
        for n, owner in enumerate(owners, 1)
    ]
    fragment = _build(tmp_path, arms, spec=PRIOR_SPEC, prior=PRIOR_WRITTEN)
    line = lambda marker: _line(PRIOR_WRITTEN, marker)  # noqa: E731

    def said(marker: str) -> list[tuple]:
        return [
            (
                one.level,
                one.how,
                one.line,
                [
                    (site.owner.rpartition("::")[2], site.line, site.of_prior)
                    for site in one.sites
                ],
            )
            for one in _branch(fragment, marker).rewrites or []
            if one.column == "jobName"
        ]

    assert said("A1") == [
        (0, "store", line("G1"), [("Gen.augmented", line("G1"), "PRIOR + '.x'")])
    ]
    assert said("A2") == [
        (0, "store", line("D1"), [("Gen.direct", line("D1"), "PRIOR.strip()")])
    ]
    assert said("A3") == [(0, "store", line("O1"), [("Gen.other", line("O1"), "")])]
    assert said("A4") == [(0, "store", line("T1"), [("Gen.two", line("T1"), "")])]
    # 3175's shape: the local's one binding reads the prior value; the store is under a test, not carried.
    assert said("A5") == [
        (
            0,
            "call",
            line("C1"),
            [
                (
                    "Store.insertNewJob",
                    line("L1"),
                    r"re.sub('\\$ORIGINPANDAID', str(originPandaID), PRIOR)",
                )
            ],
        )
    ]
    assert said("A6") == [
        (1, "store", line("U1"), [("Gen.outer", line("U1"), "PRIOR + '.1'")])
    ]
    # The value the store writes is said as before.
    (g1,) = _branch(fragment, "A1").rewrites or []
    assert g1.sites[0].values == ["runtime(job.jobName + '.x')"]


LOGGED = """\
from pkg.spec import JobSpec


class Log:
    def record(self, job: JobSpec):
        var_map = {}
        var_map[":PandaID"] = job.PandaID
        var_map[":jobStatus"] = job.jobStatus
        self.cur.execute(
            "UPDATE ATLAS_PANDA.jobs_StatusLog SET jobStatus=:jobStatus WHERE PandaID=:PandaID",
            var_map,
        )


class Closer:
    def close(self, job: JobSpec):
        job.jobStatus = "closed"  # A1
        var_map = {}
        var_map[":PandaID"] = job.PandaID
        self.cur.execute(  # L1
            "UPDATE ATLAS_PANDA.jobs_StatusLog SET jobStatus='logged' WHERE PandaID=:PandaID",
            var_map,
        )
        var_map[":jobStatus"] = "closing"
        self.cur.execute(  # W1
            "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID",
            var_map,
        )
"""

#: :data:`ENTITIES`, and a table the build learned no class for: a log's.
LOG_ENTITIES = [
    *ENTITIES,
    EntityNode(
        name="jobs_statuslog", map_id="m", derived_from="v", tables=["jobs_StatusLog"]
    ),
]


def test_a_write_of_a_table_with_no_class_is_not_a_later_write_on_the_object_s_row(
    tmp_path: Path,
) -> None:
    from bamboo.codemap import objects

    arms = [("logged", "Closer.close", "A1", "JobSpec.jobStatus")]
    fragment = _build(
        tmp_path, arms, entities=LOG_ENTITIES, spec=REWRITE_SPEC, logged=LOGGED
    )
    line = lambda marker: _line(LOGGED, marker)  # noqa: E731
    # The job's table, by the job's key, is written later; the log's, by the same key, is not the job's row.
    assert _said(_branch(fragment, "A1"), "jobStatus") == [
        (0, "row", line("W1"), [("Closer.close", line("W1"), "row", ["closing"], True)])
    ]
    # Nor is a function writing only the log a writer of the job's column, for a call the record cannot place.
    rows = {row.owner: row for row in fragment.reach_graph}
    writers = objects.writers_of(
        rows, "jobStatus", "JobSpec", objects.table_classes(fragment.entities)
    )
    assert "pkg/logged.py::Closer.close" in writers
    assert "pkg/logged.py::Log.record" not in writers


MADE_STRINGS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.spec import JobSpec

_logger = None


class Broker:
    def broker(self, job: JobSpec, dataset, c):
        if c:
            msg_tag = f"<PandaID={job.PandaID} datasetID={dataset}>"  # M1
        else:
            msg_tag = f"<PandaID={job.PandaID}>"  # M2
        tmp_log = LogWrapper(_logger, msg_tag)  # M3
        tmp_log.debug("start")  # M4

    def joined(self, job: JobSpec):
        tmp_log = LogWrapper(_logger, "<PandaID=" + str(job.PandaID) + ">")  # M5
        tmp_log.debug("start")

    def formatted(self, job: JobSpec, n):
        tmp_log = LogWrapper(_logger, "<PandaID=%s n=%d%%>" % (job.PandaID, n))  # M6
        tmp_log.debug("start")

    def named(self, job: JobSpec):
        tmp_log = LogWrapper(_logger, "<PandaID=%(id)s>" % {"id": job.PandaID})  # M7
        tmp_log.debug("start")
"""


def test_a_mark_made_from_parts_says_each_way_s_text_and_values(tmp_path: Path) -> None:
    """``AtlasAnalJobBroker.doBrokerage``'s mark is ``msg_tag``, an f-string bound one of two ways: the mark is no
    column, and each way's parts say what a reader asks a log by -- ``<PandaID=`` and the job's ``PandaID``, then
    `` datasetID=`` on one way, ``>`` on the other.  A ``%`` of text by a tuple reads the same way (``%%`` is a
    percent sign); a ``%`` by a mapping is not read into parts; a ``+`` in the mark itself is the mark's pieces."""
    fragment = _build(tmp_path, [], spec=SPEC, proxy=PROXY, made=MADE_STRINGS)
    keys = {
        run.line: run.key
        for node in fragment.function_prints
        if node.owner.endswith("Broker.broker") or node.owner.rpartition(".")[2] in ("joined", "formatted", "named")
        for run in node.runs
    }

    def said(made):
        return [
            (one.at, [part.text or (part.expression, part.columns) for part in one.parts]) for one in made
        ]

    (tag,) = keys[_line(MADE_STRINGS, "M3")]
    assert (tag.expression, tag.columns) == ("msg_tag", [])
    assert any(stop.what == "a value made from parts" for stop in tag.stops)
    assert said(tag.made) == [
        (
            f"Broker.broker:{_line(MADE_STRINGS, 'M1')}",
            ["<PandaID=", ("job.PandaID", ["JobSpec.PandaID"]), " datasetID=", ("dataset", []), ">"],
        ),
        (f"Broker.broker:{_line(MADE_STRINGS, 'M2')}", ["<PandaID=", ("job.PandaID", ["JobSpec.PandaID"]), ">"]),
    ]
    # A ``+`` written in the mark itself is the mark's own pieces already; one bound to a name is read as made.
    (joined,) = keys[_line(MADE_STRINGS, "M5")]
    assert (joined.expression, joined.columns, joined.made) == ("str(job.PandaID)", ["JobSpec.PandaID"], [])
    (formatted,) = keys[_line(MADE_STRINGS, "M6")]
    assert said(formatted.made) == [
        (
            f"Broker.formatted:{_line(MADE_STRINGS, 'M6')}",
            ["<PandaID=", ("job.PandaID", ["JobSpec.PandaID"]), " n=", ("n", []), "%>"],
        )
    ]
    (named,) = keys[_line(MADE_STRINGS, "M7")]
    assert named.made == [] and any(stop.what == "a value made from parts" for stop in named.stops)


GETTER = """\
from pandajedi.jedicore.MsgWrapper import MsgWrapper

_logger = None


def get_tasks(vo, target_tasks=None, sim_tasks=None):
    if sim_tasks is not None:
        target_tasks = sim_tasks
    if target_tasks:
        log = MsgWrapper(_logger, f"jediTasks={target_tasks}")  # G0
    else:
        log = MsgWrapper(_logger, f"vo={vo}")  # G1
    log.debug("start")


def forward(vo, target_tasks=None):
    return get_tasks(vo, target_tasks=target_tasks)  # G5


def periodic(vo):
    get_tasks(vo)  # G2


def on_message(vo, tasks):
    forward(vo, tasks)  # G3


def dry_run(vo):
    get_tasks(vo, sim_tasks=[1, 2])  # G4
"""


def test_a_run_says_the_tests_it_starts_under_and_what_each_call_hands_them(tmp_path: Path) -> None:
    """``getTasksToBeProcessed_JEDI``'s two marks start under ``if target_tasks:`` and its else.  The periodic call
    leaves ``target_tasks`` to its default ``None`` and never starts the first; the message's goes through a
    forwarder handing its own parameter on, and is read where the value is written; the dry run's hands
    ``sim_tasks``, which binds ``target_tasks`` again to a list display, and never starts the second."""
    fragment = _build(tmp_path, [], getter=GETTER)
    prints = {node.owner: node for node in fragment.function_prints}
    runs = {run.line: run for run in prints["pkg/getter.py::get_tasks"].runs}
    targeted, plain = runs[_line(GETTER, "G0")], runs[_line(GETTER, "G1")]
    assert targeted.path_condition == ["target_tasks  [target_tasks := sim_tasks]"]
    assert plain.path_condition == ["not (target_tasks)  [target_tasks := sim_tasks]"]
    forward, periodic, message, dry = (f"pkg/getter.py:{_line(GETTER, marker)}" for marker in ("G5", "G2", "G3", "G4"))
    assert [(call.chain, call.handed, call.ruled_out) for call in targeted.calls] == [
        ([forward, message], [RunHanded(parameter="target_tasks", value="tasks", how=HANDED_EXPRESSION, at=message)], False),
        ([periodic], [RunHanded(parameter="target_tasks", value="None", how=HANDED_DEFAULT, at=periodic)], True),
        ([dry], [RunHanded(parameter="target_tasks", value="[..., ...]", how=HANDED_BOUND)], False),
    ]
    assert [call.at for call in targeted.calls] == [forward, periodic, dry]
    assert [(call.chain[-1], call.ruled_out) for call in plain.calls] == [(message, False), (periodic, False), (dry, True)]


SPEC_SET = SPEC.replace('        self.jobStatus = "failed"\n', '        self.jobStatus = "failed"  # BI_S1\n')

GENERATOR = """\
from pkg.spec import JobSpec


class StatusProxy:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})

    def update_job_status(self, job, criteria):
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID"
        self.cur.execute(sql, {":jobStatus": job.jobStatus, ":PandaID": criteria["PandaID"]})
        n_rows = self.cur.rowcount
        if n_rows > 0:
            self.note_change(job.PandaID, job.jobStatus)  # BI_H1
        return n_rows


class Buffer:
    def __init__(self, proxy: StatusProxy):
        self.proxy = proxy

    def update_job(self, job: JobSpec, criteria):
        return self.proxy.update_job_status(job, criteria)  # BI_B1

    def finish_job(self, job: JobSpec, child_id):
        self.proxy.update_job_status(job, {"PandaID": job.PandaID})  # BI_B2
        self.proxy.note_change(child_id, "killed")  # BI_H2


class Refiner:
    def __init__(self, job: JobSpec):
        self.job = job
        self.note = ""

    def refresh(self):
        self.job.jobStatus = "refreshed"  # BI_A6


class Generator:
    def __init__(self, buffer: Buffer):
        self.buffer = buffer

    def run(self, items: list[tuple[JobSpec, str]]):
        for index, item in enumerate(items):
            job, site = item
            if not site:
                job.jobStatus = "exhausted"  # BI_A1
            self.buffer.update_job(job, {"PandaID": job.PandaID})  # BI_C1

    def refine(self, impl, failed):
        impl.job.jobStatus = "refined"  # BI_A2
        if failed:
            if impl is None:
                spec = JobSpec()
            else:
                spec = impl.job
            self.buffer.update_job(spec, {"PandaID": spec.PandaID})  # BI_C2

    def rerun(self, job: JobSpec, other: JobSpec, swap):
        job.jobStatus = "rerun"  # BI_A3
        if swap:
            job = other
        self.buffer.update_job(job, {"PandaID": job.PandaID})  # BI_C3

    def finish(self, job: JobSpec, child_id):
        job.jobStatus = "finished"  # BI_A4
        self.buffer.finish_job(job, child_id)  # BI_C4

    def fail(self, job: JobSpec):
        job.set_failed()  # BI_C5
        self.buffer.update_job(job, {"PandaID": job.PandaID})  # BI_C6

    def refresh(self, refiner: Refiner):
        refiner.refresh()  # BI_C7
        self.buffer.update_job(refiner.job, {"PandaID": refiner.job.PandaID})  # BI_C8

    def refine_held(self, job: JobSpec, other: JobSpec, failed):
        impl = Refiner(job)
        if failed:
            impl = Refiner(other)
        impl.job.jobStatus = "pending"  # BI_A8
        impl.job.set_failed()  # BI_C9
        impl.job.errorDialog = "held"
        self.buffer.update_job(impl.job, {"PandaID": impl.job.PandaID})  # BI_C10
"""


def test_a_way_the_object_must_take_to_the_writer_is_the_arms_row(tmp_path: Path) -> None:
    """JobGeneratorThread.runImpl: the arm sets the status of the job unpacked from the turn's item, hands the job
    to the buffer, which hands it to the proxy recording the job's key where its update took a row -- the row is
    the arm's at any level, where each call hands the object whole and nothing binds it again on the way.  Not so
    through an alias bound otherwise (TaskRefiner's tmpTaskSpec: a new spec on one side of an ``if``), a name bound
    again between, a call that writes another key's history too, or an object below what a call is handed."""
    arms = [
        ("generator", f"Generator.{owner}", marker, "JobSpec.jobStatus")
        for owner, marker in (("run", "BI_A1"), ("refine", "BI_A2"), ("rerun", "BI_A3"), ("finish", "BI_A4"))
    ] + [
        ("spec", "JobSpec.set_failed", "BI_S1", "JobSpec.jobStatus"),
        ("generator", "Refiner.refresh", "BI_A6", "JobSpec.jobStatus"),
        ("generator", "Generator.refine_held", "BI_A8", "JobSpec.jobStatus"),
    ]
    fragment = _build(tmp_path, arms, spec=SPEC_SET, generator=GENERATOR)
    module = "pkg/generator.py"

    def pair(marker: str, call: str) -> HistoryPair:
        (found,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(GENERATOR, call)]
        return found

    ran = pair("BI_A1", "BI_C1")
    assert (ran.level, ran.row, ran.same_why, ran.object) == (0, HISTORY_ROW_SAME, "", "job")
    assert ran.row_via == [
        f"{module}::Generator.run:{_line(GENERATOR, 'BI_C1')} -> {module}::Buffer.update_job job",
        f"{module}::Buffer.update_job:{_line(GENERATOR, 'BI_B1')} -> {module}::StatusProxy.update_job_status job",
        f"{module}::StatusProxy.update_job_status:{_line(GENERATOR, 'BI_H1')} job.PandaID",
    ]
    failed = pair("BI_S1", "BI_C6")
    assert (failed.level, failed.caller, failed.row, failed.same_why) == (
        1,
        f"{module}::Generator.fail",
        HISTORY_ROW_SAME,
        "",
    )
    refined = pair("BI_A2", "BI_C2")
    assert (refined.row, refined.same_why) == (HISTORY_ROW_CAN, "alias spec bound otherwise")
    rerun = pair("BI_A3", "BI_C3")
    assert (rerun.row, rerun.same_why) == (HISTORY_ROW_CAN, "job bound again between")
    finished = pair("BI_A4", "BI_C4")
    assert (finished.row, finished.same_why) == (
        HISTORY_ROW_CAN,
        f"another write {module}::Buffer.finish_job:{_line(GENERATOR, 'BI_H2')}",
    )
    # TaskRefiner.runImpl: impl bound on two ways, both reaching the arm and the call; a field of impl.taskSpec set and a
    # method run on it between -- neither binds impl.taskSpec again, and the two versions of impl there are one.
    held = pair("BI_A8", "BI_C10")
    assert (held.level, held.row, held.same_why) == (0, HISTORY_ROW_SAME, "")
    assert held.object.startswith("impl@") and held.object.endswith(".job")
    (held_up,) = [one for one in _branch(fragment, "BI_S1").history or [] if one.caller.endswith("refine_held")]
    assert (held_up.level, held_up.call, held_up.row, held_up.same_why) == (1, _line(GENERATOR, "BI_C10"), HISTORY_ROW_SAME, "")
    refreshed = pair("BI_A6", "BI_C8")
    assert (refreshed.level, refreshed.row, refreshed.same_why) == (
        1,
        HISTORY_ROW_CAN,
        f"held in {module}::Refiner.refresh by no parameter",
    )
    assert history_pairs_resolve(fragment).passed
