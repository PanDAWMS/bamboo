"""Where runs start, and the history rows written in the same pass as an arm -- ``codemap.panda.runs``."""

from __future__ import annotations

import ast
import textwrap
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
    KeyFrom,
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

    def kill_listed(self, job, rows):
        job.jobStatus = "killed"  # TK_ARM25
        info_map = {key: {"computingSite": site} for key, site in rows}
        for key, info in info_map.items():
            self.gated_note(job.PandaID, job.jobStatus, extra=info)  # TK_H26
        for key in info_map:
            self.gated_note(job.PandaID, job.jobStatus, extra=key)  # TK_H27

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
    outcomes: dict[str, str] | None = None,
    key_froms: list[KeyFrom] | None = None,
    **files: str,
) -> MapFragment:
    """Read *files* as the build does, with one junction per (file, owner, marker, subject) of *arms*, and the
    tables *entities* (:data:`ENTITIES` where none) hold; with *read_rows*, the keys read a binding as a statement's
    rows as the build does (the read sites, the guards' value reader).  Each branch's outcome is its marker, or what
    *outcomes* gives it (``passthrough(JediTaskSpec.oldStatus)``, as the build says an SQL arm's).  *key_froms*, the
    SQL slice's records the runs read (a flush's, :attr:`KeyFrom.flushed_in`), as the build has them by then."""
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
                    branches=[Branch(outcome=(outcomes or {}).get(marker, marker), line=line)],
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
        fragment.key_froms = list(key_froms or [])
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
    """The branch of *marker*'s junction (:func:`_build` names it ``m:<owner>:<marker>``), whatever its outcome."""
    (branch,) = [
        b for j in fragment.junctions for b in j.branches if b.outcome == marker or j.name.endswith(f":{marker}")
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


def test_a_name_holding_a_comprehension_s_values_decides_a_test_of_none_on_it(tmp_path: Path) -> None:
    """throttleUserJobs' shape (pin j job_standalone_module 1710-1728): ``extra=info`` where ``info`` takes the
    values of a dict comprehension whose value is a display -- no ``None``, so the call writes, given the
    configuration.  A loop over the same dict takes its keys: not read, the test stays open."""
    fragment = _proxy(tmp_path, ("DBProxy.kill_listed", "TK_ARM25"))
    by_call = {pair.call: pair.writes_taken for pair in _branch(fragment, "TK_ARM25").history or []}
    assert by_call == {_line(PROXY, "TK_H26"): True, _line(PROXY, "TK_H27"): False}


def test_a_name_is_read_as_a_display_only_where_every_binding_of_it_holds_one() -> None:
    """A name handed is read by its function's own bindings (:func:`runs._named_shape`): an ``=`` to a display or a
    comprehension, a loop over a dict's ``.items()`` / ``.values()`` or a sequence's elements, each holding one; a
    parameter, a name also bound to something else, and a dict's keys are not read."""
    caller = ast.parse(
        textwrap.dedent(
            """\
            def f(rows, other, given):
                info_map = {key: {"site": site} for key, site in rows}
                for key, info in info_map.items():
                    g(m=info)
                for value in info_map.values():
                    g(m=value)
                listed = [{"a": 1} for _ in rows]
                for one in listed:
                    g(m=one)
                built = {k: v for k, v in rows}
                g(m=built)
                mixed = {}
                mixed = other
                g(m=mixed)
                g(m=other)
                for key in info_map:
                    g(m=key)
                for one_more in [other]:
                    g(m=one_more)
                if rows:
                    given = {}
                g(m=given)
            """
        )
    ).body[0]
    callee = ast.parse("def g(m=None): pass").body[0]
    calls = [node for node in ast.walk(caller) if isinstance(node, ast.Call) and ast.unparse(node.func) == "g"]
    test = ast.parse("m is not None", mode="eval").body
    decided = {
        ast.unparse(call.keywords[0].value): pathcond.decided(
            test, runs._handed_values(caller, [call.lineno], "g", callee)
        )
        for call in calls
    }
    assert {name: side for name, side in decided.items() if isinstance(side, bool)} == {
        "info": True,
        "value": True,
        "one": True,
        "built": True,
    }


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
    left by its ``continue``; the loop over ``failed`` holds it in a turn, so the
    row is the arm's (BAG).  ``AtlasProdTaskBroker``: ``if not candidates``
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
    assert (failed.row, failed.taken) == (HISTORY_ROW_SAME, True)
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
    default is what a call leaving it hands, a spread the item it fills the parameter with (``ids[0]`` of the caller's
    own ``*ids``, where the reading stops); read one call up at most, the caller's parameter is where it stops."""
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
        KeyStop(kind="value", what="an item of ids", at=[f"Keys.hands_spread:{_line(KEYS, 'K24')}"]),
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
    one item; the items of a fetched row a callee returns are theirs.  A second item only one of the texts has is
    that text's where the call's route runs it alone: ``self.lock(True)`` runs the ``jobStatus`` text (AZ-5b)."""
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
    assert (second.columns, [stop.what for stop in second.stops if stop.kind == "row_item"]) == (["JobSpec.jobStatus"], [])


def test_a_select_item_whose_texts_name_one_attribute_by_several_tables_is_that_attribute(tmp_path: Path) -> None:
    """lockJobsForReassign picks its table by the statuses it is asked for, ``jobsDefined4`` or ``jobsActive4``: the
    first select item is ``jobsdefined4.pandaid`` on one text and ``jobsactive4.pandaid`` on the other, both
    ``JobSpec.PandaID`` -- read so in the function and in its caller.  An item the texts give two attributes, or one
    no class declares, is none -- in the function, which every run reaches; in the caller, whose route
    (``self.pick(True)``) runs the ``jobsDefined4`` text alone, it is that text's ``jobStatus`` (AZ-5b)."""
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
    also = holes[("also", _line(CALLED_ROWS, "C6"))]
    assert (also.columns, [stop.what for stop in also.stops if stop.kind == "row_item"]) == ([], ["texts differ"])
    other = holes[("other", _line(CALLED_ROWS, "C5"))]
    assert (other.columns, [stop.what for stop in other.stops if stop.kind == "row_item"]) == (["JobSpec.jobStatus"], [])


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
    # finish_job records the job's change at BI_H1 (under ``if n_rows > 0:``) and its child's at BI_H2 on every way:
    # the child's record is another object's, so the row is read on BI_H1, and BI_H2 does not make writes_taken.
    finished = pair("BI_A4", "BI_C4")
    assert (finished.row, finished.same_why) == (HISTORY_ROW_SAME, "")
    assert sorted(finished.carries) == [f"{module}::StatusProxy.update_job_status:{_line(GENERATOR, 'BI_H1')}"]
    assert finished.writes_taken is False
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


COMMANDS = r'''
from pandaserver.config import panda_config

from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class Commands(DBProxy):
    def record_job_status_change(self, pandaID, jobStatus, infoMap=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": None})

    def updateJobStatus(
        self, pandaID: int, jobStatus: str, param: dict[str, Any], updateStateChange: bool = False, attemptNr: int | None = None
    ) -> tuple[Any, Any]:
        comment = " /* DBProxy.updateJobStatus */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={pandaID}")
        tmp_log.debug(f"attemptNr={attemptNr} status={jobStatus}")
        sql0 = (
            "SELECT commandToPilot, endTime, specialHandling, jobStatus, computingSite, cloud, prodSourceLabel, lockedby, jediTaskID, "
            "jobsetID, jobDispatcherErrorDiag, supErrorCode, eventService, batchID "
            "FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID "
        )
        varMap0 = {":PandaID": pandaID}
        sql1 = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus"
        varMap: dict[str, Any] = {}
        presetEndTime = False
        for key in list(param):
            if key in ["corruptedFiles"]:
                continue
            if param[key] is not None or key in ["jobDispatcherErrorDiag"]:
                param[key] = JobSpec.truncateStringAttr(key, param[key])
                sql1 += f",{key}=:{key}"
                varMap[f":{key}"] = param[key]
                if key == "endTime":
                    presetEndTime = True
                try:
                    # store positive error code even for pilot retry
                    if key == "pilotErrorCode" and param[key].startswith("-"):
                        varMap[f":{key}"] = param[key][1:]
                except Exception:
                    pass
            if key == "jobMetrics":
                # extract the memory leak from the pilot jobMetrics
                try:
                    tmpM = re.search("leak=(-?\d+\.*\d+)", param[key])
                    if tmpM is not None:
                        # keep measurement under 11 digits because of DB declaration
                        memoryLeak = min(int(float(tmpM.group(1))), 10**11 - 1)
                        tmpKey = "memory_leak"
                        sql1 += ",{0}=:{0}".format(tmpKey)
                        varMap[f":{tmpKey}"] = memoryLeak
                except Exception:
                    pass

                # extract the chi2 measurement for the memory leak fitting
                try:
                    tmpM = re.search("chi2=(-?\d+\.*\d+)", param[key])
                    if tmpM is not None:
                        # keep measurement under 11 digits because of DB declaration
                        memory_leak_x2 = min(float(tmpM.group(1)), 10**11 - 1)
                        tmpKey = "memory_leak_x2"
                        sql1 += ",{0}=:{0}".format(tmpKey)
                        varMap[f":{tmpKey}"] = memory_leak_x2
                except Exception:
                    pass
        sql1W = " WHERE PandaID=:PandaID "
        varMap[":PandaID"] = pandaID
        if attemptNr is not None:
            sql0 += "AND attemptNr=:attemptNr "
            sql1W += "AND attemptNr=:attemptNr "
            varMap[":attemptNr"] = attemptNr
            varMap0[":attemptNr"] = attemptNr
        # prevent change from holding to transferring which doesn't register files to sub/tid
        if jobStatus == "transferring":
            sql1W += "AND NOT jobStatus=:ngStatus "
            varMap[":ngStatus"] = "holding"
        updatedFlag = False
        action_in_downstream = None
        nTry = 1
        for iTry in range(nTry):
            try:
                # begin transaction
                self.conn.begin()
                # select
                self.cur.arraysize = 10
                self.cur.execute(sql0 + comment, varMap0)
                res = self.cur.fetchone()
                if res is not None:
                    ret = ""
                    (
                        commandToPilot,
                        endTime,
                        specialHandling,
                        oldJobStatus,
                        computingSite,
                        cloud,
                        prodSourceLabel,
                        lockedby,
                        jediTaskID,
                        jobsetID,
                        jobDispatcherErrorDiag,
                        supErrorCode,
                        eventService,
                        batchID,
                    ) = res
                    # check debug mode and job cloning with runonce
                    is_job_cloning = False
                    if specialHandling:
                        tmpJobSpec = JobSpec()
                        tmpJobSpec.specialHandling = specialHandling
                        if tmpJobSpec.is_debug_mode():
                            ret += "debug,"
                        if EventServiceUtils.getJobCloningType(tmpJobSpec) == "runonce":
                            is_job_cloning = True
                    # FIXME
                    # else:
                    #    ret += 'debugoff,'
                    # kill command
                    if commandToPilot not in [None, ""]:
                        # soft kill
                        if supErrorCode in [ErrorCode.EC_EventServicePreemption]:
                            # commandToPilot = 'softkill'
                            pass
                        ret += f"{commandToPilot},"
                    ret = ret[:-1]
                    # convert empty to NULL
                    if ret == "":
                        ret = "NULL"
                    if oldJobStatus == "failed" and jobStatus in [
                        "holding",
                        "transferring",
                        "starting",
                        "running",
                    ]:
                        tmp_log.debug(f"skip to set {jobStatus} since it is already {oldJobStatus}")
                        ret = "alreadydone"
                    elif oldJobStatus == "transferring" and jobStatus == "holding" and jobDispatcherErrorDiag in [None, ""]:
                        # skip transferring -> holding
                        tmp_log.debug("skip to set holding since it is alredy in transferring")
                        ret = "alreadydone"
                    elif (
                        oldJobStatus == "holding"
                        and jobStatus == "holding"
                        and ("jobDispatcherErrorDiag" not in param or param["jobDispatcherErrorDiag"] not in [None, ""])
                    ):
                        # just ignore heartbeats for job recovery
                        tmp_log.debug("skip to reset holding")
                    elif (
                        oldJobStatus == "holding"
                        and jobStatus == "holding"
                        and jobDispatcherErrorDiag in [None, ""]
                        and "jobDispatcherErrorDiag" in param
                        and param["jobDispatcherErrorDiag"] in [None, ""]
                    ):
                        # special return to avoid duplicated XMLs
                        tmp_log.debug("skip to set holding since it was already set to holding by the final heartbeat")
                        ret = "alreadydone"
                    elif oldJobStatus == "merging":
                        # don't update merging
                        tmp_log.debug("skip to change from merging")
                    elif oldJobStatus in ["holding", "transferring"] and jobStatus in ["running", "starting"]:
                        # don't update post-processing state
                        tmp_log.debug(f"skip to change {oldJobStatus} to {jobStatus} to avoid inconsistency")
                    elif (
                        batchID not in ["", None]
                        and "batchID" in param
                        and param["batchID"] not in ["", None]
                        and batchID != param["batchID"]
                        and re.search("^\d+\.*\d+$", batchID) is None
                        and re.search("^\d+\.*\d+$", param["batchID"]) is None
                    ):
                        # invalid batchID
                        tmp_log.debug(
                            "to be killed since batchID mismatch old {} in {} vs new {} in {}".format(
                                batchID.replace("\n", ""),
                                oldJobStatus,
                                param["batchID"].replace("\n", ""),
                                jobStatus,
                            )
                        )
                        ret = "tobekilled"
                        # set supErrorCode and supErrorDiag
                        varMap = {":PandaID": pandaID, ":code": SupErrors.error_codes["INVALID_BATCH_ID"]}
                        clean_batch_id = param["batchID"].replace("\n", "")
                        varMap[":diag"] = f"got an update request with invalid batchID={clean_batch_id}"
                        varMap[":diag"] = JobSpec.truncateStringAttr("supErrorDiag", varMap[":diag"])
                        sqlSUP = "UPDATE ATLAS_PANDA.jobsActive4 SET supErrorCode=:code,supErrorDiag=:diag WHERE PandaID=:PandaID "
                        self.cur.execute(sqlSUP + comment, varMap)
                    else:
                        # change starting to running
                        if oldJobStatus == "running" and jobStatus == "starting":
                            tmp_log.debug(f"changed to {oldJobStatus} from {jobStatus} to avoid inconsistent update")
                            jobStatus = oldJobStatus  # BL_A2
                        # update stateChangeTime
                        if updateStateChange or (jobStatus != oldJobStatus):
                            sql1 += ",stateChangeTime=CURRENT_DATE"
                        # set endTime if undefined for holding
                        if (jobStatus == "holding" or (jobStatus == "transferring" and oldJobStatus == "running")) and endTime is None and not presetEndTime:
                            sql1 += ",endTime=CURRENT_DATE "
                        # update startTime
                        if oldJobStatus in ["sent", "starting"] and jobStatus == "running" and ":startTime" not in varMap:
                            sql1 += ",startTime=CURRENT_DATE"
                        # update modification time
                        sql1 += ",modificationTime=CURRENT_DATE"
                        # update
                        varMap[":jobStatus"] = jobStatus  # BL_A1
                        self.cur.execute(sql1 + sql1W + comment, varMap)
                        nUp = self.cur.rowcount
                        tmp_log.debug(f"attemptNr={attemptNr} nUp={nUp} old={oldJobStatus} new={jobStatus}")
                        if nUp == 1:
                            updatedFlag = True
                        if nUp == 0 and jobStatus == "transferring":
                            tmp_log.debug("ignore to update for transferring")
                        # update waiting ES jobs not to get reassigned
                        if updatedFlag and EventServiceUtils.isEventServiceSH(specialHandling):
                            # sql to update ES jobs
                            sqlUEA = "SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jediTaskID=:jediTaskID AND jobsetID=:jobsetID AND jobStatus=:jobStatus "

                            sqlUEL = "SELECT modificationTime FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID FOR UPDATE NOWAIT "

                            sqlUE = "UPDATE ATLAS_PANDA.jobsActive4 SET modificationTime=CURRENT_DATE WHERE PandaID=:PandaID "

                            varMap = {":jediTaskID": jediTaskID, ":jobsetID": jobsetID, ":jobStatus": "activated"}
                            self.cur.execute(sqlUEA + comment, varMap)
                            resUEA = self.cur.fetchall()
                            nUE = 0
                            for (ueaPandaID,) in resUEA:
                                varMap = {":PandaID": ueaPandaID}
                                try:
                                    # lock with NOWAIT
                                    self.cur.execute(sqlUEL + comment, varMap)
                                    resUEL = self.cur.fetchone()
                                    if resUEL is None:
                                        continue
                                except Exception:
                                    tmp_log.debug(f"skip to update associated ES={ueaPandaID}")
                                    continue
                                self.cur.execute(sqlUE + comment, varMap)
                                nUE += self.cur.rowcount
                            tmp_log.debug(f"updated {nUE} ES jobs")
                        # update fake co-jumbo jobs
                        if updatedFlag and eventService == EventServiceUtils.jumboJobFlagNumber:
                            # sql to update fake co-jumbo
                            sqlIFL = (
                                "SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 "
                                "WHERE jediTaskID=:jediTaskID AND eventService=:eventService AND jobStatus=:jobStatus "
                                "FOR UPDATE NOWAIT "
                            )
                            sqlIF = (
                                "UPDATE ATLAS_PANDA.jobsDefined4 SET modificationTime=CURRENT_DATE "
                                "WHERE jediTaskID=:jediTaskID AND eventService=:eventService AND jobStatus=:jobStatus "
                            )
                            varMap = {":jediTaskID": jediTaskID, ":eventService": EventServiceUtils.coJumboJobFlagNumber, ":jobStatus": "waiting"}
                            try:
                                # lock with NOWAIT
                                self.cur.execute(sqlIFL + comment, varMap)
                                self.cur.fetchall()
                                self.cur.execute(sqlIF + comment, varMap)
                                nUE = self.cur.rowcount
                                tmp_log.debug(f"updated {nUE} fake co-jumbo jobs")
                            except Exception:
                                tmp_log.debug("skip to update fake co-jumbo jobs")
                        # update nFilesOnHold for JEDI RW calculation
                        if (
                            updatedFlag
                            and jobStatus == "transferring"
                            and oldJobStatus == "holding"
                            and hasattr(panda_config, "useJEDI")
                            and panda_config.useJEDI is True
                            and lockedby == "jedi"
                            and get_task_event_module(self).checkTaskStatusJEDI(jediTaskID, self.cur)
                        ):
                            # SQL to get file list from Panda
                            sqlJediFP = (
                                "SELECT datasetID, fileID, attemptNr FROM ATLAS_PANDA.filesTable4 "
                                "WHERE PandaID=:pandaID AND type IN (:type1,:type2) ORDER BY datasetID, fileID "
                            )
                            # SQL to check JEDI files
                            sqlJediFJ = (
                                "SELECT /*+ INDEX_RS_ASC(JEDI_DATASET_CONTENTS (JEDI_DATASET_CONTENTS.JEDITASKID JEDI_DATASET_CONTENTS.DATASETID JEDI_DATASET_CONTENTS.FILEID)) */ 1 FROM ATLAS_PANDA.JEDI_Dataset_Contents "
                                "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                                "AND attemptNr=:attemptNr AND status=:status AND keepTrack=:keepTrack "
                            )
                            # get file list
                            varMap = {":pandaID": pandaID, ":type1": "input", ":type2": "pseudo_input"}
                            self.cur.arraysize = 100000
                            self.cur.execute(sqlJediFP + comment, varMap)
                            resJediFile = self.cur.fetchall()
                            datasetContentsStat = {}
                            # loop over all files
                            for tmpDatasetID, tmpFileID, tmpAttemptNr in resJediFile:
                                # check file in JEDI
                                varMap = {
                                    ":jediTaskID": jediTaskID,
                                    ":datasetID": tmpDatasetID,
                                    ":fileID": tmpFileID,
                                    ":attemptNr": tmpAttemptNr,
                                    ":status": "running",
                                    ":keepTrack": 1,
                                }
                                self.cur.execute(sqlJediFJ + comment, varMap)
                                res = self.cur.fetchone()
                                if res is not None:
                                    if tmpDatasetID not in datasetContentsStat:
                                        datasetContentsStat[tmpDatasetID] = 0
                                    if jobStatus == "transferring":
                                        # increment nOnHold
                                        datasetContentsStat[tmpDatasetID] += 1
                                    else:
                                        # decrement nOnHold
                                        datasetContentsStat[tmpDatasetID] -= 1
                            # loop over all datasets
                            tmpDatasetIDs = sorted(datasetContentsStat)
                            for tmpDatasetID in tmpDatasetIDs:
                                diffNum = datasetContentsStat[tmpDatasetID]
                                # no difference
                                if diffNum == 0:
                                    continue
                                # SQL to lock
                                sqlJediDL = (
                                    "SELECT nFilesOnHold FROM ATLAS_PANDA.JEDI_Datasets "
                                    "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
                                    "FOR UPDATE NOWAIT "
                                )
                                varMap = {":jediTaskID": jediTaskID, ":datasetID": tmpDatasetID}
                                tmp_log.debug(sqlJediDL + comment + str(varMap))
                                self.cur.execute(sqlJediDL + comment, varMap)
                                # SQL to update
                                sqlJediDU = "UPDATE ATLAS_PANDA.JEDI_Datasets SET "
                                if diffNum > 0:
                                    sqlJediDU += "nFilesOnHold=nFilesOnHold+:diffNum "
                                else:
                                    sqlJediDU += "nFilesOnHold=nFilesOnHold-:diffNum "
                                sqlJediDU += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND NOT type IN (:ngType1,:ngType2) "
                                varMap = {
                                    ":jediTaskID": jediTaskID,
                                    ":datasetID": tmpDatasetID,
                                    ":diffNum": abs(diffNum),
                                    ":ngType1": "trn_log",
                                    ":ngType2": "trn_output",
                                }
                                tmp_log.debug(sqlJediDU + comment + str(varMap))
                                self.cur.execute(sqlJediDU + comment, varMap)
                        # first transition to running
                        if oldJobStatus in ("starting", "sent") and jobStatus == "running":
                            # update lastStart
                            sql_last_start_lock = (
                                "SELECT lastStart FROM ATLAS_PANDAMETA.siteData "
                                "WHERE site=:site AND hours=:hours AND flag IN (:flag1,:flag2) "
                                "FOR UPDATE NOWAIT "
                            )
                            sqlLS = "UPDATE ATLAS_PANDAMETA.siteData SET lastStart=CURRENT_DATE WHERE site=:site AND hours=:hours AND flag IN (:flag1,:flag2) "
                            varMap = {":site": computingSite, ":hours": 3, ":flag1": "production", ":flag2": "analysis"}
                            try:
                                self.cur.execute(sql_last_start_lock + comment, varMap)
                                self.cur.execute(sqlLS + comment, varMap)
                                tmp_log.debug("updated lastStart")
                            except Exception:
                                tmp_log.debug("skip to update lastStart")
                            # record queuing period
                            if jediTaskID and get_task_queued_time(specialHandling):
                                tmp_success = get_metrics_module(self).record_job_queuing_period(pandaID)
                                if tmp_success is True:
                                    tmp_log.debug("recorded queuing period")
                        # update input
                        if updatedFlag and jediTaskID is not None and jobStatus == "running" and oldJobStatus != jobStatus:
                            get_task_event_module(self).updateInputStatusJedi(jediTaskID, pandaID, jobStatus)
                        # register corrupted zip files
                        if updatedFlag and "corruptedFiles" in param and eventService == EventServiceUtils.esMergeJobFlagNumber:
                            # get exiting files
                            sqlCorF = "SELECT lfn FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID AND type=:type "
                            varMap = {":PandaID": pandaID, ":type": "zipinput"}
                            self.cur.execute(sqlCorF + comment, varMap)
                            resCorF = self.cur.fetchall()
                            exCorFiles = set()
                            for (tmpLFN,) in resCorF:
                                exCorFiles.add(tmpLFN)
                            # register files
                            tmpJobSpec = JobSpec()
                            tmpJobSpec.PandaID = pandaID
                            sqlCorIN = f"INSERT INTO ATLAS_PANDA.filesTable4 ({FileSpec.columnNames()}) "
                            sqlCorIN += FileSpec.bindValuesExpression(useSeq=True)
                            for tmpLFN in param["corruptedFiles"].split(","):
                                tmpLFN = tmpLFN.strip()
                                if tmpLFN in exCorFiles or tmpLFN == "":
                                    continue
                                tmpFileSpec = FileSpec()
                                tmpFileSpec.jediTaskID = jediTaskID
                                tmpFileSpec.fsize = 0
                                tmpFileSpec.lfn = tmpLFN
                                tmpFileSpec.type = "zipinput"
                                tmpFileSpec.status = "corrupted"
                                tmpJobSpec.addFile(tmpFileSpec)
                                varMap = tmpFileSpec.valuesMap(useSeq=True)
                                self.cur.execute(sqlCorIN + comment, varMap)
                        # add params to execute getEventRanges later
                        if updatedFlag and is_job_cloning and jobStatus == "running" and oldJobStatus in ["sent", "starting"]:
                            action_in_downstream = {"action": "get_event", "pandaID": pandaID, "jobsetID": jobsetID, "jediTaskID": jediTaskID}
                            tmp_log.debug(f"take action={action_in_downstream['action']} in downstream")
                        # try to update the lastupdate column in the harvester_rel_job_worker table to propagate
                        # changes to ElasticSearch
                        sqlJWU = "UPDATE ATLAS_PANDA.Harvester_Rel_Jobs_Workers SET lastUpdate=:lastUpdate WHERE PandaID=:PandaID "
                        varMap = {
                            ":PandaID": pandaID,
                            ":lastUpdate": naive_utcnow(),
                        }
                        self.cur.execute(sqlJWU + comment, varMap)
                        nRow = self.cur.rowcount
                        tmp_log.debug(f"{nRow} workers updated")

                        try:
                            # try to update the computing element from the harvester worker table
                            sql_ce = """
                                     UPDATE ATLAS_PANDA.jobsActive4
                                     SET computingelement = (SELECT * FROM (
                                       SELECT computingelement FROM ATLAS_PANDA.harvester_workers hw, ATLAS_PANDA.Harvester_Rel_Jobs_Workers hrjw
                                       WHERE hw.workerid = hrjw.workerid AND hw.harvesterid = hrjw.harvesterid AND hrjw.pandaid = :PandaID ORDER BY hw.workerid DESC
                                       ) WHERE rownum=1)
                                     WHERE PandaID=:PandaID
                                     """
                            varMap = {":PandaID": pandaID}
                            self.cur.execute(sql_ce + comment, varMap)
                            nRow = self.cur.rowcount
                            tmp_log.debug(f"succeeded to update CE from harvester table (rowcount={nRow})")
                        except Exception:
                            tmp_log.error(f"updateJobStatus : failed to update CE from harvester table with {traceback.format_exc()}")
                    # push status change
                    self.push_job_status_message(None, pandaID, jobStatus, jediTaskID, specialHandling, extra_data={"computingsite": computingSite})
                else:
                    tmp_log.debug("not found")
                    # already deleted or bad attempt number
                    ret = "tobekilled"
                # record status change in the same transaction as the update
                if updatedFlag and oldJobStatus is not None and oldJobStatus != jobStatus:  # BL_T1
                    self.record_job_status_change(  # BL_H1
                        pandaID,
                        jobStatus,
                        infoMap={
                            "computingSite": computingSite,
                            "cloud": cloud,
                            "prodSourceLabel": prodSourceLabel,
                        },
                    )
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                tmp_log.debug("done")
                return ret, action_in_downstream
            except Exception:
                # roll back
                self._rollback(True)
                if iTry + 1 < nTry:
                    tmp_log.debug(f"retry : {iTry}")
                    time.sleep(random.randint(10, 20))
                    continue
                # dump error
                self.dump_error_message(tmp_log)
                return False, None
        # the retry above only continues while another attempt is left, so the last one
        # returns and this is not reached
        raise RuntimeError("updateJobStatus reached the end of its retry loop without a result")

    def setCloudToTasks_JEDI(self, taskCloudMap: dict[int, Any]) -> bool:
        comment = " /* JediDBProxy.setCloudToTasks_JEDI */"
        tmpLog = self.create_tagged_logger(comment)
        tmpLog.debug("start")
        try:
            if taskCloudMap != {}:
                for jediTaskID, tmpVal in taskCloudMap.items():
                    # begin transaction
                    self.conn.begin()
                    if isinstance(tmpVal, str):
                        # sql to set cloud
                        sql = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
                        sql += "SET cloud=:cloud,status=:status,oldStatus=NULL,stateChangeTime=CURRENT_DATE "
                        sql += "WHERE jediTaskID=:jediTaskID AND cloud IS NULL "
                        varMap: dict[str, Any] = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":status"] = "ready"  # BL_A3
                        varMap[":cloud"] = tmpVal
                        # set cloud
                        self.cur.execute(sql + comment, varMap)
                        nRow = self.cur.rowcount
                        tmpLog.debug(f"set cloud={tmpVal} for jediTaskID={jediTaskID} with {nRow}")
                    else:
                        # sql to set destinations for WORLD cloud
                        sql = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
                        sql += "SET storageToken=:token,destination=:destination "
                        sql += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
                        for tmpItem in tmpVal["datasets"]:
                            varMap = {}
                            varMap[":jediTaskID"] = jediTaskID
                            varMap[":datasetID"] = tmpItem["datasetID"]
                            varMap[":token"] = tmpItem["token"]
                            varMap[":destination"] = tmpItem["destination"]
                            self.cur.execute(sql + comment, varMap)
                            tmpLog.debug(f"set token={tmpItem['token']} for jediTaskID={jediTaskID} datasetID={tmpItem['datasetID']}")
                        # sql to set ready
                        sql = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
                        sql += "SET nucleus=:nucleus,status=:newStatus,oldStatus=NULL,stateChangeTime=CURRENT_DATE,modificationTime=CURRENT_DATE-1/24 "
                        sql += "WHERE jediTaskID=:jediTaskID AND status=:oldStatus "
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":nucleus"] = tmpVal["nucleus"]
                        varMap[":newStatus"] = "ready"  # BL_A4
                        varMap[":oldStatus"] = "assigning"
                        self.cur.execute(sql + comment, varMap)
                        nRow = self.cur.rowcount
                        tmpLog.debug(f"set nucleus={tmpVal['nucleus']} for jediTaskID={jediTaskID} with {nRow}")
                        newStatus = varMap[":newStatus"]
                    # update DEFT
                    if nRow > 0:  # BL_T3
                        deftStatus = "ready"
                        self.setDeftStatus_JEDI(jediTaskID, deftStatus)
                        self.setSuperStatus_JEDI(jediTaskID, deftStatus)
                        # get parameters to enable jumbo
                        sqlRT = f"SELECT eventService,site,useJumbo,splitRule FROM {panda_config.schemaJEDI}.JEDI_Tasks "
                        sqlRT += "WHERE jediTaskID=:jediTaskID "
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        self.cur.execute(sqlRT + comment, varMap)
                        resRT = self.cur.fetchone()
                        if resRT is not None:
                            eventService, site, useJumbo, splitRule = resRT
                            # enable jumbo
                            get_task_utils_module(self).enableJumboInTask_JEDI(jediTaskID, eventService, site, useJumbo, splitRule)
                        # task status logging
                        self.record_task_status_change(jediTaskID)  # BL_H3
                        try:
                            (newStatus, splitRule)
                        except NameError:
                            pass
                        else:
                            self.push_task_status_message(None, jediTaskID, newStatus, splitRule)
                    # set queued time
                    get_metrics_module(self).update_task_queued_activated_times(jediTaskID)
                    # commit
                    if not self._commit():
                        raise RuntimeError("Commit error")
            # return
            tmpLog.debug("done")
            return True
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return False

    def getTasksToExecCommand_JEDI(self, vo: str | None, prodSourceLabel: str | None) -> list[tuple[int, dict[str, Any]]] | None:
        comment = " /* JediDBProxy.getTasksToExecCommand_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel}")
        tmpLog.debug("start")
        retTaskIDs = {}
        commandStatusMap = JediTaskSpec.commandStatusMap()
        try:
            # sql to get jediTaskIDs to exec a command from the command table. Internal commands are
            # never taken from there; their tasks are picked up below as orphans in the doing status
            external_commands = [c for c in commandStatusMap if c not in JediTaskSpec.internal_commands()]
            comm_var_names_str, comm_var_map = get_sql_IN_bind_variables(external_commands, prefix=":comm_cmd_", value_as_suffix=True)
            sqlC = (
                f"SELECT comm_task,comm_cmd,comm_comment FROM {panda_config.schemaDEFT}.PRODSYS_COMM "
                f"WHERE comm_owner=:comm_owner AND comm_cmd IN ({comm_var_names_str}) "
                "ORDER BY comm_ts "
            )
            varMap = {":comm_owner": "DEFT", **comm_var_map}

            # start transaction
            self.conn.begin()
            self.cur.arraysize = 10000
            tmpLog.debug(sqlC + comment + str(varMap))
            self.cur.execute(sqlC + comment, varMap)
            resList = self.cur.fetchall()
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            tmpLog.debug(f"got {len(resList)} tasks")
            for jediTaskID, commandStr, comComment in resList:
                tmpLog.debug(f"start jediTaskID={jediTaskID} command={commandStr}")
                # start transaction
                self.conn.begin()
                # lock
                varMap = {":comm_task": jediTaskID}
                sqlLock = f"SELECT comm_cmd FROM {panda_config.schemaDEFT}.PRODSYS_COMM WHERE comm_task=:comm_task FOR UPDATE "
                toSkip = False
                sync_action_only = False
                resetFrozenTime = False
                try:
                    tmpLog.debug(sqlLock + comment + str(varMap))
                    self.cur.execute(sqlLock + comment, varMap)
                except Exception as e:
                    if self.is_no_wait_exception(e):
                        # resource busy and acquire with NOWAIT specified
                        toSkip = True
                        tmpLog.debug(f"skip locked+nowauit jediTaskID={jediTaskID}")
                    else:
                        # failed with something else
                        raise
                isOK = True
                update_task = True
                if not toSkip:
                    if isOK:
                        # check task status
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        sqlTC = f"SELECT status,oldStatus,wallTimeUnit,splitRule FROM {panda_config.schemaJEDI}.JEDI_Tasks "
                        sqlTC += "WHERE jediTaskID=:jediTaskID FOR UPDATE "
                        self.cur.execute(sqlTC + comment, varMap)
                        resTC = self.cur.fetchone()
                        if resTC is None or resTC[0] is None:
                            tmpLog.warning(f"jediTaskID={jediTaskID} is not found in JEDI_Tasks")
                            isOK = False
                        else:
                            taskStatus, taskOldStatus, wallTimeUnit, splitRule = resTC
                            tmpLog.debug(f"jediTaskID={jediTaskID} in status:{taskStatus} old:{taskOldStatus} com:{commandStr}")
                            if commandStr == "retry":
                                if taskStatus not in JediTaskSpec.statusToRetry():
                                    # task is in a status which rejects retry
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for retry")
                                    isOK = False
                            elif commandStr == "incexec":
                                if taskStatus not in JediTaskSpec.statusToIncexec():
                                    # task is in a status which rejects retry
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for incexec")
                                    isOK = False
                            elif commandStr == "pause":
                                if taskStatus in JediTaskSpec.statusNotToPause():
                                    # task is in a status which rejects pause
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for pause")
                                    isOK = False
                            elif commandStr == "resume":
                                if taskStatus not in ["paused", "throttled", "staging"]:
                                    # task is in a status which rejects resume
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for resume")
                                    isOK = False
                            elif commandStr == "avalanche":
                                if taskStatus not in ["scouting"]:
                                    # task is in a status which rejects avalanche
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for avalanche")
                                    isOK = False
                            elif commandStr == "release":
                                if taskStatus not in ["scouting", "pending", "running", "ready", "assigning", "defined"]:
                                    # task is in a status which rejects avalanche
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not applicable")
                                    isOK = False
                                update_task = False
                                sync_action_only = True
                            elif commandStr == "reassign":
                                if taskStatus in ["failed", "aborted", "broken"]:
                                    # task is in a status which rejects reassign
                                    tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr}. status={taskStatus} is not for reassign")
                                    isOK = False
                            elif taskStatus in JediTaskSpec.statusToRejectExtChange():
                                # task is in a status which rejects external changes
                                tmpLog.warning(f"jediTaskID={jediTaskID} rejected command={commandStr} (due to status={taskStatus})")
                                isOK = False
                            if isOK:
                                # set new task status
                                if commandStr == "retry" and taskStatus == "exhausted" and taskOldStatus in ["running", "scouting"]:
                                    # change task status only since retryTask increments attemptNrs for existing jobs
                                    if taskOldStatus == "scouting" and wallTimeUnit:
                                        # go to running since scouting passed, to avoid being prepared again
                                        newTaskStatus = "running"  # BL_A5
                                    else:
                                        newTaskStatus = taskOldStatus
                                    sync_action_only = True
                                    resetFrozenTime = True
                                elif commandStr in ["avalanche"]:
                                    newTaskStatus = "scouting"
                                    sync_action_only = True
                                elif commandStr == "resume" and taskStatus == "staging":
                                    newTaskStatus = "staged"
                                    sync_action_only = True
                                elif commandStr in commandStatusMap:
                                    newTaskStatus = commandStatusMap[commandStr]["doing"]
                                else:
                                    tmpLog.warning(f"jediTaskID={jediTaskID} new status is undefined for command={commandStr}")
                                    isOK = False
                    if isOK:
                        # actions in transaction
                        if commandStr == "release":
                            get_task_utils_module(self).updateInputDatasetsStaged_JEDI(jediTaskID, None, use_commit=False, by="release")
                    if isOK and update_task:
                        # update task status
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":taskStatus"] = taskStatus
                        if newTaskStatus != "dummy":
                            varMap[":status"] = newTaskStatus
                        varMap[":errDiag"] = comComment
                        sqlTU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
                        if newTaskStatus != "dummy":
                            sqlTU += "SET status=:status,"
                        else:
                            if taskOldStatus is None:
                                tmpLog.error(f"jediTaskID={jediTaskID} has oldStatus=None and status={taskStatus} for {commandStr}")
                                isOK = False
                            sqlTU += "SET status=oldStatus,"  # BL_A6
                        if taskStatus in ["paused"] or sync_action_only:
                            sqlTU += "oldStatus=NULL,"
                        elif taskStatus in ["throttled"] and commandStr in ["pause", "reassign"]:
                            # unchange oldStatus when throttled->paused/toreassign
                            pass
                        elif taskStatus not in ["pending"]:
                            sqlTU += "oldStatus=status,"
                        if commandStr in ["avalanche"]:
                            # set dummy wallTimeUnit to trigger avalanche
                            sqlTU += "wallTimeUnit=:wallTimeUnit,"
                            varMap[":wallTimeUnit"] = "ava"
                        if resetFrozenTime:
                            sqlTU += "frozenTime=NULL,"
                        sqlTU += "modificationTime=CURRENT_DATE,errorDialog=:errDiag,stateChangeTime=CURRENT_DATE "
                        sqlTU += "WHERE jediTaskID=:jediTaskID AND status=:taskStatus "
                        if isOK:
                            tmpLog.debug(sqlTU + comment + str(varMap))
                            self.cur.execute(sqlTU + comment, varMap)
                            nRow = self.cur.rowcount
                        else:
                            nRow = 0
                        if nRow != 1:  # BL_T5
                            tmpLog.debug(f"skip updated jediTaskID={jediTaskID}")
                            toSkip = True
                        else:
                            # dummy means the task went back to oldStatus (resume)
                            actualNewStatus = taskOldStatus if newTaskStatus == "dummy" else newTaskStatus
                            # update T_TASK, judged on the status the task lands in, so a resume
                            # (dummy) clears the paused superStatus and DEFT status
                            if (
                                actualNewStatus in ["paused"]
                                or (actualNewStatus in ["running", "ready", "scouting"] and taskStatus in ["paused", "exhausted"])
                                or actualNewStatus in ["staged"]
                            ):
                                if actualNewStatus == "scouting":
                                    deftStatus = "submitting"
                                elif actualNewStatus == "staged":
                                    deftStatus = "registered"
                                else:
                                    deftStatus = actualNewStatus
                                self.setDeftStatus_JEDI(jediTaskID, deftStatus)
                                self.setSuperStatus_JEDI(jediTaskID, deftStatus)
                            # task status logging
                            if actualNewStatus != taskStatus:  # BL_T6
                                self.record_task_status_change(jediTaskID)  # BL_H5
                                self.push_task_status_message(None, jediTaskID, actualNewStatus, splitRule)
                    # update command table
                    if not toSkip:
                        varMap = {}
                        varMap[":comm_task"] = jediTaskID
                        if isOK:
                            varMap[":comm_cmd"] = commandStr + "ing"
                        else:
                            varMap[":comm_cmd"] = commandStr + " failed"
                        sqlUC = f"UPDATE {panda_config.schemaDEFT}.PRODSYS_COMM SET comm_cmd=:comm_cmd WHERE comm_task=:comm_task "
                        self.cur.execute(sqlUC + comment, varMap)
                        # append
                        if isOK:
                            if commandStr not in ["pause", "resume"] and not sync_action_only:
                                retTaskIDs[jediTaskID] = {"command": commandStr, "comment": comComment, "oldStatus": taskStatus}
                                # use old status if pending or throttled
                                if taskStatus in ["pending", "throttled"]:
                                    retTaskIDs[jediTaskID]["oldStatus"] = taskOldStatus
                            # update job table
                            if commandStr in ["pause", "resume"]:
                                if commandStr == "resume":
                                    newJobStatus = "activated"
                                    oldJobStatus = "throttled"
                                else:
                                    newJobStatus = "throttled"
                                    oldJobStatus = "activated"
                                # get jobs, then update them one by one to record each status change
                                sqlJS = f"SELECT PandaID,cloud,computingSite,prodSourceLabel FROM {panda_config.schemaPANDA}.jobsActive4 "
                                sqlJS += "WHERE jediTaskID=:jediTaskID AND jobStatus=:oldJobStatus "
                                sqlJT = f"UPDATE {panda_config.schemaPANDA}.jobsActive4 "
                                sqlJT += "SET jobStatus=:newJobStatus "
                                sqlJT += "WHERE PandaID=:PandaID AND jobStatus=:oldJobStatus "
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":oldJobStatus"] = oldJobStatus
                                self.cur.arraysize = 100000
                                self.cur.execute(sqlJS + comment, varMap)
                                resJS = self.cur.fetchall()
                                for jobPandaID, jobCloud, jobComputingSite, jobProdSourceLabel in resJS:
                                    varMap = {}
                                    varMap[":PandaID"] = jobPandaID
                                    varMap[":newJobStatus"] = newJobStatus
                                    varMap[":oldJobStatus"] = oldJobStatus
                                    self.cur.execute(sqlJT + comment, varMap)
                                    if self.cur.rowcount > 0:
                                        self.record_job_status_change(
                                            jobPandaID,
                                            newJobStatus,
                                            infoMap={"computingSite": jobComputingSite, "cloud": jobCloud, "prodSourceLabel": jobProdSourceLabel},
                                        )
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
            # find orphaned tasks to rescue
            for commandStr, taskStatusMap in commandStatusMap.items():
                varMap = {}
                varMap[":status"] = taskStatusMap["doing"]
                # skip dummy status
                if varMap[":status"] in ["dummy", "paused"]:
                    continue
                self.conn.begin()
                varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=5)
                sqlOrpS = "SELECT jediTaskID,errorDialog,oldStatus "
                sqlOrpS += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
                sqlOrpS += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
                sqlOrpS += "AND tabT.status=:status AND tabT.modificationtime<:timeLimit "
                if vo not in [None, "any"]:
                    sqlOrpS += "AND vo=:vo "
                    varMap[":vo"] = vo
                if prodSourceLabel not in [None, "any"]:
                    sqlOrpS += "AND prodSourceLabel=:prodSourceLabel "
                    varMap[":prodSourceLabel"] = prodSourceLabel
                tmpLog.debug(sqlOrpS + comment + str(varMap))
                self.cur.execute(sqlOrpS + comment, varMap)
                resList = self.cur.fetchall()
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                # update modtime to avoid immediate reattempts
                sql_orphaned_lock = f"SELECT modificationtime FROM {panda_config.schemaJEDI}.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE NOWAIT "
                sqlOrpU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET modificationtime=CURRENT_DATE "
                sqlOrpU += "WHERE jediTaskID=:jediTaskID "
                for jediTaskID, comComment, oldStatus in resList:
                    self.conn.begin()
                    # lock
                    try:
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        self.cur.execute(sql_orphaned_lock + comment, varMap)
                    except Exception as e:
                        tmpLog.debug(f"skip locked jediTaskID={jediTaskID} due to {str(e)}")
                        # commit
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        continue
                    # update
                    tmpLog.debug(sqlOrpU + comment + str(varMap))
                    self.cur.execute(sqlOrpU + comment, varMap)
                    nRow = self.cur.rowcount
                    if nRow == 1 and jediTaskID not in retTaskIDs:
                        retTaskIDs[jediTaskID] = {"command": commandStr, "comment": comComment, "oldStatus": oldStatus}
                    # commit
                    if not self._commit():
                        raise RuntimeError("Commit error")
            # read clob
            sqlCC = f"SELECT comm_parameters FROM {panda_config.schemaDEFT}.PRODSYS_COMM WHERE comm_task=:comm_task "
            for jediTaskID in retTaskIDs.keys():
                if retTaskIDs[jediTaskID]["command"] in ["incexec"]:
                    # start transaction
                    self.conn.begin()
                    varMap = {}
                    varMap[":comm_task"] = jediTaskID
                    self.cur.execute(sqlCC + comment, varMap)
                    tmpComComment = None
                    for (clobCC,) in self.cur:
                        if clobCC is not None:
                            tmpComComment = clobCC
                        break
                    if tmpComComment not in ["", None]:
                        retTaskIDs[jediTaskID]["comment"] = tmpComComment
                    # commit
                    if not self._commit():
                        raise RuntimeError("Commit error")
            # convert to list
            retTaskList = []
            for jediTaskID, varMap in retTaskIDs.items():
                retTaskList.append((jediTaskID, varMap))
            # return
            tmpLog.debug(f"return {len(retTaskList)} tasks")
            return retTaskList
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None
'''


def test_a_pair_is_taken_where_the_write_landed_or_changed_the_value_as_pin_s_writes_them(tmp_path: Path) -> None:
    """BL T (P90), updateJobStatus, setCloudToTasks_JEDI and getTasksToExecCommand_JEDI pasted whole from pin s.
    setCloudToTasks_JEDI records under ``if nRow > 0:``, ``nRow`` bound after the UPDATE of each arm's side: read
    from each UPDATE, it is that one's count -- taken where it landed.  getTasksToExecCommand_JEDI's ``nRow`` is ``0``
    where nothing ran, and its record is under ``if actualNewStatus != taskStatus:``, ``actualNewStatus`` the arm's
    ``newTaskStatus`` for any status but ``"dummy"`` against the status the row was read with: taken where the UPDATE
    landed and changed the value.  updateJobStatus' ``if updatedFlag and oldJobStatus is not None and oldJobStatus !=
    jobStatus:``, the flag set where the UPDATE changed a row, the row's status read before: the same -- but after
    ``jobStatus = oldJobStatus`` (T3b) the two names hold one value, the test is False on every way, and the record
    pairs with nothing: that arm writes the row's status back unchanged.  The dummy
    way's ``SET status=oldStatus`` (4469) writes the row's own old status, which ``actualNewStatus`` holds as
    ``taskOldStatus`` (RV-c: the ``oldStatus`` of the row 4377 read for the same ``jediTaskID``, the build's
    ``passthrough(JediTaskSpec.oldStatus)``): taken where it landed and changed the value, as the arm at 4434."""
    fragment = _build(
        tmp_path,
        [
            ("commands", "Commands.updateJobStatus", "BL_A1", "JobSpec.jobStatus"),
            ("commands", "Commands.updateJobStatus", "BL_A2", "JobSpec.jobStatus"),
            ("commands", "Commands.setCloudToTasks_JEDI", "BL_A3", "JediTaskSpec.status"),
            ("commands", "Commands.setCloudToTasks_JEDI", "BL_A4", "JediTaskSpec.status"),
            ("commands", "Commands.getTasksToExecCommand_JEDI", "BL_A5", "JediTaskSpec.status"),
            ("commands", "Commands.getTasksToExecCommand_JEDI", "BL_A6", "JediTaskSpec.status"),
        ],
        spec=SPEC,
        proxy=PROXY,
        commands=COMMANDS,
        outcomes={"BL_A6": "passthrough(JediTaskSpec.oldStatus)"},
    )

    def read(marker: str, call: str) -> tuple[bool, bool, bool, list[str]]:
        (pair,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(COMMANDS, call)]
        lines = [int(one.split(" ", 1)[0].rpartition(":")[2]) for one in pair.taken_tests]
        return pair.taken, pair.taken_if_landed, pair.taken_if_changed, [
            f"{line} {one.rpartition(' is ')[2]}" for line, one in zip(lines, pair.taken_tests, strict=True)
        ]

    t1 = f"{_line(COMMANDS, 'BL_T1')} True"
    assert read("BL_A1", "BL_H1") == (False, False, True, [t1])
    assert not [one for one in _branch(fragment, "BL_A2").history or [] if one.call == _line(COMMANDS, "BL_H1")]
    t3 = f"{_line(COMMANDS, 'BL_T3')} True"
    assert read("BL_A3", "BL_H3") == (False, True, True, [t3])
    assert read("BL_A4", "BL_H3") == (False, True, True, [t3])
    assert read("BL_A5", "BL_H5") == (
        False,
        False,
        True,
        sorted([f"{_line(COMMANDS, 'BL_T5')} False", f"{_line(COMMANDS, 'BL_T6')} True"], key=lambda one: int(one.split()[0])),
    )
    assert read("BL_A6", "BL_H5") == (
        False,
        False,
        True,
        sorted([f"{_line(COMMANDS, 'BL_T5')} False", f"{_line(COMMANDS, 'BL_T6')} True"], key=lambda one: int(one.split()[0])),
    )


DOWNSTREAM = r'''
from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Downstream(DBProxy):
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def archive_downstream(self, job, useCommit, useJEDI):
        comment = " /* DBProxy.archiveJob */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID}")
        updatedJobList = []
        if job.prodSourceLabel == "panda" and job.jobStatus == "failed":
            # look for outputs
            upOutputs = []
            for file in job.Files:
                if file.type == "output":
                    upOutputs.append(file.lfn)
            toBeClosedSubList: dict[Any, Any] = {}
            topUserDsList = []
            # look for downstream jobs
            sqlD = "SELECT PandaID FROM ATLAS_PANDA.filesTable4 WHERE type=:type AND lfn=:lfn GROUP BY PandaID"

            sqlDJS = f"SELECT {JobSpec.columnNames()} FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID"

            sqlDJD = "DELETE FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID"

            sqlDJI = f"INSERT INTO ATLAS_PANDA.jobsArchived4 ({JobSpec.columnNames()}) "
            sqlDJI += JobSpec.bindValuesExpression()

            sqlDFup = "UPDATE ATLAS_PANDA.filesTable4 SET status=:status WHERE PandaID=:PandaID AND type IN (:type1,:type2)"

            sqlFMod = "UPDATE ATLAS_PANDA.filesTable4 SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
            sqlMMod = "UPDATE ATLAS_PANDA.metaTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
            sqlPMod = "UPDATE ATLAS_PANDA.jobParamsTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"

            sqlGetSub = "SELECT DISTINCT destinationDBlock FROM ATLAS_PANDA.filesTable4 WHERE type=:type AND PandaID=:PandaID"

            sqlCloseSub = (
                'UPDATE /*+ INDEX_RS_ASC(TAB("DATASETS"."NAME")) */ ATLAS_PANDA.Datasets tab '
                "SET status=:status,modificationDate=CURRENT_DATE WHERE name=:name"
            )

            sqlDFile = f"SELECT {FileSpec.columnNames()} FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID"

            for upFile in upOutputs:
                tmp_log.debug(f"look for downstream jobs for {upFile}")
                if useCommit:
                    self.conn.begin()
                # select PandaID
                varMap: dict[str, Any] = {":lfn": upFile, ":type": "input"}
                self.cur.arraysize = 100000
                self.cur.execute(sqlD + comment, varMap)
                res = self.cur.fetchall()
                if useCommit:
                    if not self._commit():
                        raise RuntimeError("Commit error")
                iDownJobs = 0
                nDownJobs = len(res)
                nDownChunk = 20
                inTransaction = False
                tmp_log.debug(f"found {nDownJobs} downstream jobs for {upFile}")
                # loop over all downstream IDs
                for (downID,) in res:
                    if useCommit:
                        if not inTransaction:
                            self.conn.begin()
                            inTransaction = True
                    tmp_log.debug(f"delete : {downID} ({iDownJobs}/{nDownJobs})")
                    iDownJobs += 1
                    # select jobs
                    varMap = {":PandaID": downID}
                    self.cur.arraysize = 10
                    self.cur.execute(sqlDJS + comment, varMap)
                    resJob = self.cur.fetchall()
                    if len(resJob) == 0:
                        if useCommit and (iDownJobs % nDownChunk) == 0:
                            if not self._commit():
                                raise RuntimeError("Commit error")
                            inTransaction = False
                        continue
                    # instantiate JobSpec
                    dJob = JobSpec()
                    dJob.pack(resJob[0])
                    # delete
                    varMap = {":PandaID": downID}
                    self.cur.execute(sqlDJD + comment, varMap)
                    retD = self.cur.rowcount
                    if retD == 0:
                        if useCommit and (iDownJobs % nDownChunk) == 0:
                            if not self._commit():
                                raise RuntimeError("Commit error")
                            inTransaction = False
                        continue
                    # error code
                    dJob.jobStatus = "cancelled"  # BL_A7
                    dJob.endTime = naive_utcnow()
                    dJob.taskBufferErrorCode = ErrorCode.EC_Kill
                    dJob.taskBufferErrorDiag = "killed by Panda server : upstream job failed"
                    dJob.modificationTime = dJob.endTime
                    dJob.stateChangeTime = dJob.endTime
                    # insert
                    self.cur.execute(sqlDJI + comment, dJob.valuesMap())
                    # record status change in the same transaction as the move
                    self.record_job_status_change(downID, dJob.jobStatus, jobInfo=dJob)  # BL_H7
                    # update file status
                    varMap = {":PandaID": downID, ":status": "failed", ":type1": "output", ":type2": "log"}
                    self.cur.execute(sqlDFup + comment, varMap)
                    # update files,metadata,parameters
                    varMap = {":PandaID": downID, ":modificationTime": dJob.modificationTime}
                    self.cur.execute(sqlFMod + comment, varMap)
                    self.cur.execute(sqlMMod + comment, varMap)
                    self.cur.execute(sqlPMod + comment, varMap)
                    # collect to push state change
                    updatedJobList.append(dJob)
'''


def test_a_downstream_job_packed_from_the_row_its_key_selected_is_the_row_its_record_is_keyed_by(tmp_path: Path) -> None:
    """BL R3, archiveJob's downstream jobs as pin s writes them (job_complex_module 1300-1402): ``dJob`` packed from
    the row the SELECT read by ``downID``, so ``dJob.PandaID`` holds ``downID`` (an alias the way steps back along);
    the arm sets ``dJob.jobStatus`` and the record is keyed by ``downID``, neither bound again between: the arm's
    row."""
    # jobsDefined4 holds JobSpec rows as jobsActive4 does: the SELECT's rows are the spec's.
    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    fragment = _build(
        tmp_path,
        [("downstream", "Downstream.archive_downstream", "BL_A7", "JobSpec.jobStatus")],
        [*ENTITIES, defined],
        spec=SPEC,
        proxy=PROXY,
        downstream=DOWNSTREAM,
    )
    (pair,) = [one for one in _branch(fragment, "BL_A7").history or [] if one.call == _line(DOWNSTREAM, "BL_H7")]
    assert (pair.row, pair.same_why, pair.taken, pair.writes_taken) == (HISTORY_ROW_SAME, "", True, True)
    # The key the record takes bound again after the pack: not the packed row's key.
    moved = DOWNSTREAM.replace(
        "                    # record status change in the same transaction as the move\n",
        "                    # record status change in the same transaction as the move\n                    downID = job.PandaID\n",
    )
    assert moved != DOWNSTREAM
    fragment = _build(
        tmp_path / "moved",
        [("downstream", "Downstream.archive_downstream", "BL_A7", "JobSpec.jobStatus")],
        [*ENTITIES, defined],
        spec=SPEC,
        proxy=PROXY,
        downstream=moved,
    )
    (pair,) = [one for one in _branch(fragment, "BL_A7").history or [] if one.call == _line(moved, "BL_H7")]
    assert pair.row != HISTORY_ROW_SAME


SCOUT = r'''
from pandaserver.config import panda_config

from pkg.proxy import DBProxy


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class Scout(DBProxy):
    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": None})

    def setScoutJobData_JEDI(self, taskSpec: JediTaskSpec, useCommit: bool, useExhausted: bool, site_mapper: "SiteMapper | None") -> tuple[bool, bool | None]:
        comment = " /* JediDBProxy.setScoutJobData_JEDI */"
        jediTaskID = taskSpec.jediTaskID
        tmpLog = self.create_tagged_logger(comment, f"jediTaskID={jediTaskID} label={taskSpec.prodSourceLabel}")
        tmpLog.debug("start")
        # get thresholds for exhausted
        ramThr = self.getConfigValue("dbproxy", "RAM_THR_EXAUSTED", "jedi")
        if ramThr is None:
            ramThr = 4
        ramThr *= 1000
        # send tasks to exhausted when task.successRate > rate >= thr
        minNumOkScoutsForExhausted = self.getConfigValue("dbproxy", f"SCOUT_MIN_OK_RATE_EXHAUSTED_{taskSpec.prodSourceLabel}", "jedi")
        scoutSuccessRate = taskSpec.getScoutSuccessRate()
        if scoutSuccessRate and minNumOkScoutsForExhausted:
            if scoutSuccessRate > minNumOkScoutsForExhausted * 10:
                scoutSuccessRate = minNumOkScoutsForExhausted * 10
            else:
                minNumOkScoutsForExhausted = None
        if useCommit:
            # begin transaction
            self.conn.begin()
        # provided by TaskStandaloneModule, a sibling module of the same DBProxy
        task_params_str = self.getTaskParamsWithID_JEDI(jediTaskID, use_commit=False)  # type: ignore[attr-defined]
        task_params_map = json.loads(task_params_str)
        # set average job data
        scoutSucceeded, scoutData, extraInfo = self.getScoutJobData_JEDI(
            jediTaskID,
            scoutSuccessRate=scoutSuccessRate,
            flagJob=True,
            site_mapper=site_mapper,
            task_spec=taskSpec,
            task_params_map=task_params_map,
        )
        # sql to update task data
        if scoutData != {}:
            varMap: dict[str, Any] = {}
            varMap[":jediTaskID"] = jediTaskID
            sqlTSD = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET "
            for scoutKey, scoutVal in scoutData.items():
                # skip new NG
                if scoutKey in ["newNG"]:
                    continue
                tmpScoutKey = f":{scoutKey}"
                varMap[tmpScoutKey] = scoutVal
                sqlTSD += f"{scoutKey}={tmpScoutKey},"
            sqlTSD = sqlTSD[:-1]
            sqlTSD += " WHERE jediTaskID=:jediTaskID "
            tmpLog.debug(sqlTSD + comment + str(varMap))
            self.cur.execute(sqlTSD + comment, varMap)
            # update NG
            if "newNG" in scoutData:
                taskSpec.setSplitRule("nGBPerJob", str(scoutData["newNG"]))
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":splitRule"] = taskSpec.splitRule
                sqlTSL = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET splitRule=:splitRule "
                sqlTSL += " WHERE jediTaskID=:jediTaskID "
                tmpLog.debug(sqlTSL + comment + str(varMap))
                self.cur.execute(sqlTSL + comment, varMap)

        # set average merge job data
        mergeScoutSucceeded = None
        if taskSpec.mergeOutput():
            mergeScoutSucceeded, mergeScoutData, mergeExtraInfo = self.getScoutJobData_JEDI(jediTaskID, mergeScout=True, task_params_map=task_params_map)
            if mergeScoutData != {}:
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                sqlTSD = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET "
                for mergeScoutKey, mergeScoutVal in mergeScoutData.items():
                    # only walltime and ramCount
                    if not mergeScoutKey.startswith("walltime") and not mergeScoutKey.startswith("ram"):
                        continue
                    tmpScoutKey = f":{mergeScoutKey}"
                    varMap[tmpScoutKey] = mergeScoutVal
                    sqlTSD += f"merge{mergeScoutKey}={tmpScoutKey},"
                sqlTSD = sqlTSD[:-1]
                sqlTSD += " WHERE jediTaskID=:jediTaskID "
                tmpLog.debug(sqlTSD + comment + str(varMap))
                self.cur.execute(sqlTSD + comment, varMap)

        # go to exhausted if necessary
        nNewJobsCutoff = 20
        if useExhausted and scoutSucceeded and extraInfo["nNewJobs"] > nNewJobsCutoff:
            # check cpuTime
            if taskSpec.useHS06() and "cpuTime" in scoutData and "execTime" in extraInfo:
                minExecTime = 24
                wrong_cputime_thr = self.getConfigValue("dbproxy", "SCOUT_WRONG_CPUTIME_THRESHOLD", "jedi")
                if wrong_cputime_thr is None:
                    wrong_cputime_thr = 2
                if (
                    wrong_cputime_thr > 0
                    and extraInfo["oldCpuTime"] not in [0, None]
                    and scoutData["cpuTime"] > wrong_cputime_thr * extraInfo["oldCpuTime"]
                    and extraInfo["execTime"] > datetime.timedelta(hours=minExecTime)
                ):
                    errMsg = f"""#KV #ATM action=set_exhausted reason=scout_cpuTime scout cpuTime ({scoutData["cpuTime"]}) is larger than {wrong_cputime_thr}*task_cpuTime ({extraInfo["oldCpuTime"]}) and execTime ({extraInfo["execTime"]}) > {minExecTime} hours"""
                    tmpLog.info(errMsg)
                    taskSpec.setErrDiag(errMsg)
                    taskSpec.status = "exhausted"  # BL_A8

            # check ramCount
            if taskSpec.status != "exhausted":
                if (
                    taskSpec.ramPerCore()
                    and "ramCount" in scoutData
                    and extraInfo["oldRamCount"] is not None
                    and extraInfo["oldRamCount"] < ramThr < scoutData["ramCount"]
                ):
                    errMsg = f"#KV #ATM action=set_exhausted reason=scout_ramCount scout ramCount {scoutData['ramCount']} MB is larger than {ramThr} MB "
                    errMsg += f"while requested task_ramCount {extraInfo['oldRamCount']} MB is less than {ramThr} MB"
                    tmpLog.info(errMsg)
                    taskSpec.setErrDiag(errMsg)
                    taskSpec.status = "exhausted"

            # check memory leak
            if taskSpec.status != "exhausted":
                memory_leak_core_max = self.getConfigValue("dbproxy", f"SCOUT_MEM_LEAK_PER_CORE_{taskSpec.prodSourceLabel}", "jedi")
                memory_leak_core = scoutData.get("memory_leak_core")
                # TODO: decide what to do with scoutData's memory_leak_x2, which nothing reads
                if memory_leak_core and memory_leak_core_max and memory_leak_core > memory_leak_core_max:
                    errMsg = f"#ATM #KV action=set_exhausted reason=scout_memory_leak scout memory leak per core {memory_leak_core} is larger than {memory_leak_core_max}"
                    tmpLog.info(errMsg)
                    taskSpec.setErrDiag(errMsg)
                    # taskSpec.status = 'exhausted'

            # short job check
            sl_changed = False
            if taskSpec.status != "exhausted":
                # get exectime threshold for exhausted
                maxShortJobs = self.getConfigValue("dbproxy", f"SCOUT_NUM_SHORT_{taskSpec.prodSourceLabel}", "jedi")
                shortJobCutoff = self.getConfigValue("dbproxy", f"SCOUT_THR_SHORT_{taskSpec.prodSourceLabel}", "jedi")
                if maxShortJobs and shortJobCutoff:
                    # many short jobs w/o copy-to-scratch
                    had_many_short_jobs = (
                        extraInfo["total_jobs_including_short_jobs"] > 0
                        and extraInfo["n_all_short_jobs"] / extraInfo["total_jobs_including_short_jobs"] >= maxShortJobs / 10
                    )
                    if had_many_short_jobs:
                        toExhausted = True
                        # check expected number of jobs
                        if shortJobCutoff and min(extraInfo["expectedNumJobs"], extraInfo["expectedNumJobsWithEvent"]) < shortJobCutoff:
                            tmpLog.debug(
                                "not to set exhausted or change split rule since expect num of jobs min({} file-based, {} event-based) is less than {}".format(
                                    extraInfo["expectedNumJobs"], extraInfo["expectedNumJobsWithEvent"], shortJobCutoff
                                )
                            )
                            toExhausted = False
                        # remove wrong rules
                        if toExhausted and self.getConfigValue("dbproxy", f"SCOUT_CHANGE_SR_{taskSpec.prodSourceLabel}", "jedi"):
                            updateSL = []
                            removeSL = []
                            if taskSpec.getNumFilesPerJob() is not None:
                                taskSpec.removeNumFilesPerJob()
                                removeSL.append("nFilesPerJob")
                            if taskSpec.getMaxSizePerJob() is not None:
                                taskSpec.removeMaxSizePerJob()
                                removeSL.append("nGBPerJob")
                            MAX_NUM_FILES = 200
                            max_num_files_per_job = taskSpec.getMaxNumFilesPerJob()
                            if max_num_files_per_job is not None and max_num_files_per_job < MAX_NUM_FILES:
                                taskSpec.setMaxNumFilesPerJob(str(MAX_NUM_FILES))
                                updateSL.append("MF")
                            if updateSL or removeSL:
                                sl_changed = True
                                tmpMsg = "#KV #ATM action=change_split_rule reason=many_shorter_jobs"
                                if removeSL:
                                    tmpMsg += f" removed {','.join(removeSL)},"
                                if updateSL:
                                    tmpMsg += f" changed {','.join(updateSL)},"
                                tmpMsg = tmpMsg[:-1]
                                tmpLog.info(tmpMsg)
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":splitRule"] = taskSpec.splitRule
                                sqlTSL = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET splitRule=:splitRule "
                                sqlTSL += " WHERE jediTaskID=:jediTaskID "
                                tmpLog.debug(sqlTSL + comment + str(varMap))
                                self.cur.execute(sqlTSL + comment, varMap)
                                toExhausted = False
                        # check scaled walltime
                        if toExhausted and taskSpec.getNumEventsPerJob() is None:
                            scMsg = ""
                            if taskSpec.useScout():
                                scaled_max_walltime = extraInfo["longestShortExecTime"]
                                scaled_max_walltime *= InputChunk.maxInputSizeAvalanche / InputChunk.maxInputSizeScouts
                                scaled_max_walltime = int(scaled_max_walltime / 60)
                                if scaled_max_walltime > extraInfo["shortExecTime"]:
                                    tmpLog.debug(
                                        "not to set exhausted since estimated execution time scaled with avalanced job size / scout job size ({} min) is longer "
                                        "than {} min".format(scaled_max_walltime, extraInfo["shortExecTime"])
                                    )
                                    toExhausted = False
                                else:
                                    scMsg = " and estimated execution time scaled with avalanced job size / scout job size ({} = walltime * {}/{}) less than {} min".format(
                                        scaled_max_walltime, InputChunk.maxInputSizeAvalanche, InputChunk.maxInputSizeScouts, extraInfo["shortExecTime"]
                                    )
                        # check if copy-to-scratch was imposed
                        if toExhausted:
                            if (
                                extraInfo["total_jobs_including_short_jobs"] > 0
                                and (extraInfo["n_all_short_jobs"] - extraInfo["n_short_jobs_with_copy_to_scratch"])
                                / extraInfo["total_jobs_including_short_jobs"]
                                < maxShortJobs / 10
                            ):
                                tmpLog.debug(
                                    "not to set exhausted since {}/{} scout jobs were enforced to run with copy-to-scratch".format(
                                        extraInfo["n_short_jobs_with_copy_to_scratch"], extraInfo["total_jobs_including_short_jobs"]
                                    )
                                )
                            toExhausted = False
                        # go to exhausted
                        if toExhausted:
                            errMsg = "#ATM #KV action=set_exhausted since reason=many_shorter_jobs "
                            errMsg += (
                                "{}/{} jobs (greater than {}0%, excluding {} jobs forced "
                                "to run with copy-to-scratch) ran faster than {} min, "
                                "and the expected num of jobs min({} file-based, {} event-based) exceeds {} {}".format(
                                    (extraInfo["n_all_short_jobs"] - extraInfo["n_short_jobs_with_copy_to_scratch"]),
                                    extraInfo["total_jobs_including_short_jobs"],
                                    maxShortJobs,
                                    extraInfo["n_short_jobs_with_copy_to_scratch"],
                                    extraInfo["shortExecTime"],
                                    extraInfo["expectedNumJobs"],
                                    extraInfo["expectedNumJobsWithEvent"],
                                    shortJobCutoff,
                                    scMsg,
                                )
                            )
                            tmpLog.info(errMsg)
                            taskSpec.setErrDiag(errMsg)
                            taskSpec.status = "exhausted"

            # CPU efficiency
            if taskSpec.status != "exhausted" and not sl_changed:
                # OK if minCpuEfficiency is satisfied
                min_cpu_efficiency = taskSpec.getMinCpuEfficiency()
                if min_cpu_efficiency and extraInfo["minCpuEfficiency"] >= min_cpu_efficiency:
                    pass
                else:
                    # get inefficiency threshold for exhausted
                    maxIneffJobs = self.getConfigValue("dbproxy", f"SCOUT_NUM_CPU_INEFFICIENT_{taskSpec.prodSourceLabel}", "jedi")
                    ineffJobCutoff = self.getConfigValue("dbproxy", f"SCOUT_THR_CPU_INEFFICIENT_{taskSpec.prodSourceLabel}", "jedi")
                    tmp_skip = False
                    # check if low CPU efficiency is due to high IO intensity, and if so, allow more inefficient jobs
                    max_io_intensity_for_exhausted = self.getConfigValue("dbproxy", f"SCOUT_MAX_IO_INTENSITY_FOR_EXHAUSTED_{taskSpec.prodSourceLabel}", "jedi")
                    io_intensity = scoutData.get("ioIntensity", 0)
                    if max_io_intensity_for_exhausted is not None and max_io_intensity_for_exhausted < io_intensity:
                        high_io_intensity = True
                        errMsg = (
                            f"not to set exhausted since high IO intensity ({io_intensity} kBPerS) is greater than {max_io_intensity_for_exhausted}, although "
                        )
                    else:
                        high_io_intensity = False
                        errMsg = "#ATM #KV action=set_exhausted reason=low_efficiency "
                    if taskSpec.getMinCpuEfficiency() and extraInfo["minCpuEfficiency"] < taskSpec.getMinCpuEfficiency():
                        tmp_skip = True
                        errMsg += f"lowest CPU efficiency {extraInfo['minCpuEfficiency']} is less than getMinCpuEfficiency={taskSpec.getMinCpuEfficiency()}"
                    elif (
                        maxIneffJobs
                        and extraInfo["nTotalForIneff"] > 0
                        and extraInfo["nInefficientJobs"] / extraInfo["nTotalForIneff"] >= maxIneffJobs / 10
                        and ineffJobCutoff
                        and max(extraInfo["expectedNumJobs"], extraInfo["expectedNumJobsWithEvent"]) > ineffJobCutoff
                    ):
                        tmp_skip = True
                        errMsg += (
                            "{}/{} jobs (greater than {}/10) had lower CPU efficiencies than {} "
                            "and expected num of jobs max({} file-based est, {} event-based est) is larger than {}".format(
                                extraInfo["nInefficientJobs"],
                                extraInfo["nTotalForIneff"],
                                maxIneffJobs,
                                extraInfo["cpuEfficiencyCap"],
                                extraInfo["expectedNumJobs"],
                                extraInfo["expectedNumJobsWithEvent"],
                                ineffJobCutoff,
                            )
                        )
                    if tmp_skip:
                        tmpLog.info(errMsg)
                        # set exhausted if not due to high IO intensity, continue otherwise
                        if not high_io_intensity:
                            taskSpec.setErrDiag(errMsg)
                            taskSpec.status = "exhausted"  # BL_A9

            # cpu abuse
            if taskSpec.status != "exhausted":
                try:
                    abuseOffset = 2
                    if extraInfo["maxCpuConsumptionTime"] > extraInfo["maxExecTime"].total_seconds() * extraInfo["defCoreCount"] * abuseOffset:
                        errMsg = f"#ATM #KV action=set_exhausted reason=over_cpu_consumption CPU consumption time {extraInfo['maxCpuConsumptionTime']} sec "
                        errMsg += "is larger than jobDuration*coreCount*safety ({0}*{1}*{2}). ".format(
                            extraInfo["maxExecTime"].total_seconds(), extraInfo["defCoreCount"], abuseOffset
                        )
                        errMsg += "Running multi-core payload on single core queues? #ATM"
                        tmpLog.info(errMsg)
                        taskSpec.setErrDiag(errMsg)
                        taskSpec.status = "exhausted"
                except Exception:
                    tmpLog.error("failed to check CPU abuse")
                    pass

            # low success rate
            if taskSpec.status != "exhausted" and minNumOkScoutsForExhausted:
                scout_success_rate = taskSpec.getScoutSuccessRate()
                if scout_success_rate and "successRate" in extraInfo and extraInfo["successRate"] < scout_success_rate / 10:
                    errMsg = f"#ATM #KV action=set_exhausted reason=low_success_rate job success rate {scout_success_rate / 10} is lower than {minNumOkScoutsForExhausted} "
                    tmpLog.info(errMsg)
                    taskSpec.setErrDiag(errMsg)
                    taskSpec.status = "exhausted"

        if useCommit:
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
        # reset the task resource type
        try:
            # provided by EntityModule, a sibling module of the same DBProxy
            self.reset_resource_type_task(jediTaskID, useCommit)  # type: ignore[attr-defined]
        except Exception:
            tmpLog.error(f"reset_resource_type_task excepted with: {traceback.format_exc()}")

        return scoutSucceeded, mergeScoutSucceeded

    def setScoutJobDataToTasks_JEDI(self, vo: str | None, prodSourceLabel: str | None, site_mapper: "SiteMapper") -> bool | None:
        comment = " /* JediDBProxy.setScoutJobDataToTasks_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel}")
        tmpLog.debug("start")
        try:
            # sql to get tasks to set scout job data
            varMap: dict[str, Any] = {}
            varMap[":status"] = "running"
            varMap[":minJobs"] = 5
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(hours=24)
            sqlSCF = "SELECT tabT.jediTaskID "
            sqlSCF += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA,{1}.T_TASK tabD ".format(panda_config.schemaJEDI, panda_config.schemaDEFT)
            sqlSCF += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
            sqlSCF += "AND tabT.jediTaskID=tabD.taskID AND tabT.modificationTime>:timeLimit "
            sqlSCF += "AND tabT.status=:status AND tabT.walltimeUnit IS NULL "
            sqlSCF += "AND tabD.total_done_jobs>=:minJobs "
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
                sqlSCF += "AND tabT.vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
                sqlSCF += "AND tabT.prodSourceLabel=:prodSourceLabel "
            # sql to update task status
            sqlTU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTU += "SET status=:newStatus,modificationTime=CURRENT_DATE,"
            sqlTU += "errorDialog=:errorDialog,stateChangeTime=CURRENT_DATE "
            sqlTU += "WHERE jediTaskID=:jediTaskID AND status=:oldStatus "
            # begin transaction
            self.conn.begin()
            # get tasks
            tmpLog.debug(sqlSCF + comment + str(varMap))
            self.cur.execute(sqlSCF + comment, varMap)
            resList = self.cur.fetchall()
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            nTasks = 0
            for (jediTaskID,) in resList:
                # get task
                tmpStat, taskSpec = self.getTaskWithID_JEDI(jediTaskID, False)
                if tmpStat and taskSpec is not None:
                    tmpLog.debug(f"set jediTaskID={jediTaskID}")
                    try:
                        self.setScoutJobData_JEDI(taskSpec, True, True, site_mapper)
                    except Exception as e:
                        if self.is_deadlock_exception(e):
                            tmpLog.warning(f"skip jediTaskID={jediTaskID} due to deadlock")
                            self._rollback()
                            continue
                        raise
                    # update exhausted task status
                    if taskSpec.status == "exhausted":
                        # begin transaction
                        self.conn.begin()
                        # update task status
                        varMap = {}
                        varMap[":jediTaskID"] = taskSpec.jediTaskID
                        varMap[":newStatus"] = taskSpec.status
                        varMap[":oldStatus"] = "running"
                        varMap[":errorDialog"] = taskSpec.errorDialog
                        self.cur.execute(sqlTU + comment, varMap)  # BL_L8
                        nRow = self.cur.rowcount
                        # update DEFT task
                        if nRow > 0:  # BL_T8
                            self.setDeftStatus_JEDI(taskSpec.jediTaskID, taskSpec.status)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                            self.setSuperStatus_JEDI(taskSpec.jediTaskID, taskSpec.status)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                            self.record_task_status_change(taskSpec.jediTaskID)  # type: ignore[arg-type]  # the id is a column, which is declared optional  # BL_H8
                            self.push_task_status_message(taskSpec, taskSpec.jediTaskID, taskSpec.status)
                        # commit
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        tmpLog.debug(f"set status={taskSpec.status} to jediTaskID={taskSpec.jediTaskID} with {nRow} since {taskSpec.errorDialog}")
                    nTasks += 1
            # return
            tmpLog.debug(f"done with {nTasks} tasks")
            return True
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None
'''


def test_a_pair_above_the_arm_is_taken_where_the_caller_s_write_of_the_arm_s_value_landed(tmp_path: Path) -> None:
    """BL T4, setScoutJobDataToTasks_JEDI and setScoutJobData_JEDI as pin d writes them (task_complex_module
    3545-3626, task_utils_module 1144-1465; ``get_task_utils_module(self).`` read as ``self.``, both in one class).
    The callee's arms set ``taskSpec.status = "exhausted"``; the caller fills ``varMap[":newStatus"]`` with
    ``taskSpec.status`` for its UPDATE and records under ``if nRow > 0:``.  Not taken on every way from the call, but
    taken where the caller's UPDATE of the arm's value landed."""
    fragment = _build(
        tmp_path,
        [
            ("scout", "Scout.setScoutJobData_JEDI", "BL_A8", "JediTaskSpec.status"),
            ("scout", "Scout.setScoutJobData_JEDI", "BL_A9", "JediTaskSpec.status"),
        ],
        spec=SPEC,
        proxy=PROXY,
        scout=SCOUT,
    )
    for marker in ("BL_A8", "BL_A9"):
        (pair,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(SCOUT, "BL_H8")]
        assert (pair.level, pair.row, pair.taken, pair.taken_if_landed) == (1, HISTORY_ROW_SAME, False, True)
        assert [one.split(" ", 1)[0].rpartition(":")[2] for one in pair.taken_tests] == [str(_line(SCOUT, "BL_T8"))]


#: BJ-7: pin d's prepareTasksToBeFinished_JEDI (task_complex_module 3629-4103) whole beside the scout methods,
#: ``get_task_utils_module(self).`` read as ``self.``.
SCOUT_FINISH = SCOUT + r'''
    def prepareTasksToBeFinished_JEDI(
        self,
        vo: str | None,
        prodSourceLabel: str | None,
        nTasks: int = 50,
        simTasks: list[int] | None = None,
        pid: str = "lock",
        noBroken: bool = False,
        site_mapper: "SiteMapper | None" = None,
    ) -> list[int] | None:
        comment = " /* JediDBProxy.prepareTasksToBeFinished_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel}")
        tmpLog.debug("start")
        # return value for failure
        failedRet = None
        # return list of taskids
        ret_list = []
        try:
            # sql to get tasks/datasets
            if simTasks is None:
                varMap: dict[str, Any] = {}
                varMap[":taskstatus1"] = "running"
                varMap[":taskstatus2"] = "scouting"
                varMap[":taskstatus3"] = "merging"
                varMap[":taskstatus4"] = "preprocessing"
                varMap[":taskstatus5"] = "ready"
                varMap[":taskstatus6"] = "throttled"
                varMap[":dsEndStatus1"] = "finished"
                varMap[":dsEndStatus2"] = "done"
                varMap[":dsEndStatus3"] = "failed"
                varMap[":dsEndStatus4"] = "removed"
                if vo is not None:
                    varMap[":vo"] = vo
                if prodSourceLabel is not None:
                    varMap[":prodSourceLabel"] = prodSourceLabel
                sql = "SELECT tabT.jediTaskID,tabT.status "
                sql += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
                sql += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
                sql += "AND tabT.status IN (:taskstatus1,:taskstatus2,:taskstatus3,:taskstatus4,:taskstatus5,:taskstatus6) "
                if vo is not None:
                    sql += "AND tabT.vo=:vo "
                if prodSourceLabel is not None:
                    sql += "AND prodSourceLabel=:prodSourceLabel "
                sql += "AND tabT.lockedBy IS NULL AND NOT EXISTS "
                sql += f"(SELECT 1 FROM {panda_config.schemaJEDI}.JEDI_Datasets tabD "
                sql += "WHERE tabD.jediTaskID=tabT.jediTaskID AND masterID IS NULL "
                sql += f"AND type IN ({PROCESS_TYPES_var_str}) "
                varMap.update(PROCESS_TYPES_var_map)
                sql += "AND NOT status IN (:dsEndStatus1,:dsEndStatus2,:dsEndStatus3,:dsEndStatus4) AND ("
                sql += "nFilesToBeUsed>nFilesFinished+nFilesFailed "
                sql += "OR (nFilesUsed=0 AND nFilesToBeUsed IS NOT NULL AND nFilesToBeUsed>0) "
                sql += "OR (nFilesToBeUsed IS NOT NULL AND nFilesToBeUsed>nFilesFinished+nFilesFailed)) "
                sql += f") AND rownum<={nTasks}"
            else:
                varMap = {}
                sql = "SELECT tabT.jediTaskID,tabT.status "
                sql += f"FROM {panda_config.schemaJEDI}.JEDI_Tasks tabT "
                taskid_var_names_str, taskid_var_map = get_sql_IN_bind_variables(simTasks, prefix=":jediTaskID")
                sql += f"WHERE jediTaskID IN ({taskid_var_names_str}) "
                varMap.update(taskid_var_map)
            # begin transaction
            self.conn.begin()
            self.cur.arraysize = 10000
            # get tasks
            tmpLog.debug(sql + comment + str(varMap))
            self.cur.execute(sql + comment, varMap)
            resList = self.cur.fetchall()
            # make list
            jediTaskIDstatusMap = {}
            set_scout_data_only = set()
            for jediTaskID, taskStatus in resList:
                jediTaskIDstatusMap[jediTaskID] = taskStatus
            # tasks to force avalanche
            toAvalancheTasks = set()
            # get tasks for early avalanche
            if simTasks is None:
                minSuccessScouts = 5
                timeToCheck = naive_utcnow() - datetime.timedelta(minutes=10)
                varMap = {}
                varMap[":scouting"] = "scouting"
                varMap[":running"] = "running"
                if prodSourceLabel:
                    varMap[":prodSourceLabel"] = prodSourceLabel
                else:
                    varMap[":prodSourceLabel"] = "managed"
                varMap[":timeLimit"] = timeToCheck
                if vo is not None:
                    varMap[":vo"] = vo
                sqlEA = "SELECT jediTaskID,t_status,walltimeUnit, COUNT(*),SUM(CASE WHEN f_status='finished' THEN 1 ELSE 0 END) FROM "
                sqlEA += "(SELECT DISTINCT tabT.jediTaskID,tabT.status as t_status,tabT.walltimeUnit,tabF.PandaID,tabF.status as f_status "
                sqlEA += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA,{0}.JEDI_Datasets tabD,{0}.JEDI_Dataset_Contents tabF ".format(
                    panda_config.schemaJEDI
                )
                sqlEA += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
                sqlEA += "AND tabT.jediTaskID=tabD.jediTaskID "
                sqlEA += "AND tabD.jediTaskID=tabF.jediTaskID AND tabD.datasetID=tabF.datasetID "
                sqlEA += "AND (tabT.status=:scouting OR (tabT.status=:running AND tabT.walltimeUnit IS NULL)) "
                sqlEA += "AND tabT.prodSourceLabel=:prodSourceLabel "
                sqlEA += "AND (tabT.assessmentTime IS NULL OR tabT.assessmentTime<:timeLimit) "
                if vo is not None:
                    sqlEA += "AND tabT.vo=:vo "
                sqlEA += "AND tabT.lockedBy IS NULL "
                sqlEA += "AND tabD.masterID IS NULL AND tabD.nFilesToBeUsed>0 "
                sqlEA += f"AND tabD.type IN ({INPUT_TYPES_var_str}) "
                varMap.update(INPUT_TYPES_var_map)
                sqlEA += "AND tabF.PandaID IS NOT NULL "
                sqlEA += ") "
                sqlEA += "GROUP BY jediTaskID,t_status,walltimeUnit "
                # get tasks
                tmpLog.debug(sqlEA + comment + str(varMap))
                self.cur.execute(sqlEA + comment, varMap)
                resList = self.cur.fetchall()
                # update assessmentTime
                sqlLK = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET assessmentTime=CURRENT_DATE "
                sqlLK += "WHERE jediTaskID=:jediTaskID AND (assessmentTime IS NULL OR assessmentTime<:timeLimit) "
                sqlLK += "AND (status=:scouting OR (status=:running AND walltimeUnit IS NULL)) "
                # append to list
                for jediTaskID, taskstatus, walltimeUnit, totJobs, totFinished in resList:
                    # update assessmentTime to avoid frequent check
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":timeLimit"] = timeToCheck
                    varMap[":scouting"] = "scouting"
                    varMap[":running"] = "running"
                    self.cur.execute(sqlLK + comment, varMap)
                    nRow = self.cur.rowcount
                    if nRow and totFinished and jediTaskID not in jediTaskIDstatusMap:
                        to_trigger = False
                        if taskstatus == "scouting" and totFinished >= totJobs * minSuccessScouts / 10:
                            msg_piece = "early avalanche"
                            to_trigger = True
                        elif totFinished >= 1 and walltimeUnit is None:
                            set_scout_data_only.add(jediTaskID)
                            msg_piece = f"reset in {taskstatus}"
                            to_trigger = True
                        if to_trigger:
                            jediTaskIDstatusMap[jediTaskID] = taskstatus
                            tmpLog.debug(f"got jediTaskID={jediTaskID} {totFinished}/{totJobs} finished for {msg_piece}")

            # get tasks to force avalanche
            if simTasks is None:
                taskstatus = "scouting"
                varMap = {}
                varMap[":taskstatus"] = taskstatus
                varMap[":walltimeUnit"] = "ava"
                sqlFA = "SELECT jediTaskID "
                sqlFA += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
                sqlFA += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
                sqlFA += "AND tabT.status=:taskstatus "
                if prodSourceLabel is not None:
                    sqlFA += "AND prodSourceLabel=:prodSourceLabel "
                    varMap[":prodSourceLabel"] = prodSourceLabel
                if vo is not None:
                    sqlFA += "AND tabT.vo=:vo "
                    varMap[":vo"] = vo
                sqlFA += "AND tabT.walltimeUnit=:walltimeUnit "
                # get tasks
                tmpLog.debug(sqlFA + comment + str(varMap))
                self.cur.execute(sqlFA + comment, varMap)
                resList = self.cur.fetchall()
                # append to list
                for (jediTaskID,) in resList:
                    if jediTaskID not in jediTaskIDstatusMap:
                        jediTaskIDstatusMap[jediTaskID] = taskstatus
                        toAvalancheTasks.add(jediTaskID)
                        tmpLog.debug(f"got jediTaskID={jediTaskID} to force avalanche")
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            jediTaskIDList = list(jediTaskIDstatusMap.keys())
            random.shuffle(jediTaskIDList)
            tmpLog.debug(f"got {len(jediTaskIDList)} tasks")
            # sql to read task
            sqlRT = f"SELECT {JediTaskSpec.columnNames()} "
            sqlRT += f"FROM {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlRT += "WHERE jediTaskID=:jediTaskID AND status=:statusInDB AND lockedBy IS NULL FOR UPDATE NOWAIT "
            # sql to lock task
            sqlLK = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET lockedBy=:newLockedBy "
            sqlLK += "WHERE jediTaskID=:jediTaskID AND status=:status AND lockedBy IS NULL "
            # sql to read dataset status
            sqlRD = "SELECT datasetID,status,nFiles,nFilesFinished,nFilesFailed,masterID,state "
            sqlRD += f"FROM {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlRD += f"WHERE jediTaskID=:jediTaskID AND status=:status AND type IN ({PROCESS_TYPES_var_str}) "
            # sql to check if there is mutable dataset
            sqlMTC = f"SELECT COUNT(*) FROM {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlMTC += "WHERE jediTaskID=:jediTaskID AND state=:state AND masterID IS NULL "
            sqlMTC += f"AND type IN ({INPUT_TYPES_var_str}) "
            # sql to update input dataset status
            sqlDIU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets SET status=:status,modificationTime=CURRENT_DATE "
            sqlDIU += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
            # sql to update output/log dataset status
            sqlDOU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets SET status=:status,modificationTime=CURRENT_DATE "
            sqlDOU += "WHERE jediTaskID=:jediTaskID AND type IN (:type1,:type2) "
            # sql to update status of mutable dataset
            sqlMUT = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets SET status=:status,modificationTime=CURRENT_DATE "
            sqlMUT += "WHERE jediTaskID=:jediTaskID AND state=:state "
            # sql to get nFilesToBeUsed of dataset
            sqlFUD = "SELECT tabD.datasetID,COUNT(*) FROM {0}.JEDI_Datasets tabD,{0}.JEDI_Dataset_Contents tabC ".format(panda_config.schemaJEDI)
            sqlFUD += "WHERE tabD.jediTaskID=tabC.jediTaskID AND tabD.datasetID=tabC.datasetID "
            sqlFUD += f"AND tabD.type IN ({INPUT_TYPES_var_str}) "
            sqlFUD += "AND tabD.jediTaskID=:jediTaskID AND tabD.masterID IS NULL "
            sqlFUD += "AND NOT tabC.status IN (:status1,:status2,:status3,:status4) "
            sqlFUD += "GROUP BY tabD.datasetID "
            # sql to update nFiles of dataset
            sqlFUU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets SET nFilesToBeUsed=:nFilesToBeUsed,modificationTime=CURRENT_DATE "
            sqlFUU += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
            # sql to update task status
            sqlTU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTU += "SET status=:status,modificationTime=CURRENT_DATE,lockedBy=NULL,lockedTime=NULL,"
            sqlTU += "errorDialog=:errorDialog,splitRule=:splitRule,stateChangeTime=CURRENT_DATE,oldStatus=:oldStatus "
            sqlTU += "WHERE jediTaskID=:jediTaskID "
            # sql to unlock task
            sqlTUU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTUU += "SET lockedBy=NULL,lockedTime=NULL "
            sqlTUU += "WHERE jediTaskID=:jediTaskID AND status=:status "
            # sql to update split rule
            sqlUSL = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlUSL += "SET splitRule=:splitRule WHERE jediTaskID=:jediTaskID "
            # sql to reset walltimeUnit
            sqlRWU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET walltimeUnit=NULL "
            sqlRWU += "WHERE jediTaskID=:jediTaskID AND status=:status AND walltimeUnit IS NOT NULL "
            # loop over all tasks
            iTasks = 1
            for jediTaskID in jediTaskIDList:
                taskStatus = jediTaskIDstatusMap[jediTaskID]
                tmpLog.debug(f"start {iTasks}/{len(jediTaskIDList)} jediTaskID={jediTaskID} status={taskStatus}")
                iTasks += 1
                # begin transaction
                self.conn.begin()
                # read task
                toSkip = False
                errorDialog = None
                oldStatus = None
                try:
                    # read task
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":statusInDB"] = taskStatus
                    self.cur.execute(sqlRT + comment, varMap)
                    resRT = self.cur.fetchone()
                    # locked by another
                    if resRT is None:
                        tmpLog.debug(f"skip jediTaskID={jediTaskID} since status has changed")
                        toSkip = True
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        continue
                    else:
                        taskSpec = JediTaskSpec()
                        taskSpec.pack(resRT)
                        taskSpec.lockedBy = None
                        taskSpec.lockedTime = None
                    # lock
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":newLockedBy"] = pid
                    varMap[":status"] = taskStatus
                    self.cur.execute(sqlLK + comment, varMap)
                    nRow = self.cur.rowcount
                    if nRow != 1:
                        tmpLog.debug(f"failed to lock jediTaskID={jediTaskID}")
                        toSkip = True
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        continue
                except Exception as e:
                    if self.is_no_wait_exception(e):
                        # resource busy and acquire with NOWAIT specified
                        toSkip = True
                        tmpLog.debug(f"skip locked jediTaskID={jediTaskID}")
                        if not self._commit():
                            raise RuntimeError("Commit error")
                        continue
                    else:
                        # failed with something else
                        raise
                # update dataset
                if not toSkip:
                    tmpLog.debug(
                        "jediTaskID={} status={} useScout={} isPostScout={} onlyData={}".format(
                            jediTaskID, taskSpec.status, taskSpec.useScout(), taskSpec.isPostScout(), jediTaskID in set_scout_data_only
                        )
                    )
                    if (
                        taskSpec.status == "scouting"
                        or jediTaskID in set_scout_data_only
                        or (taskSpec.status == "ready" and taskSpec.useScout() and not taskSpec.isPostScout())
                    ):
                        # reset walltimeUnit
                        if jediTaskID in toAvalancheTasks:
                            varMap = {}
                            varMap[":jediTaskID"] = jediTaskID
                            varMap[":status"] = taskSpec.status
                            self.cur.execute(sqlRWU + comment, varMap)
                        # set average job data
                        if jediTaskID in set_scout_data_only:
                            use_exhausted = False
                        else:
                            use_exhausted = True
                        try:
                            scoutSucceeded, mergeScoutSucceeded = self.setScoutJobData_JEDI(taskSpec, False, use_exhausted, site_mapper)  # BJ7_C1
                        except Exception as e:
                            if self.is_deadlock_exception(e):
                                tmpLog.warning(f"skip jediTaskID={jediTaskID} due to deadlock")
                                self._rollback()
                                continue
                            raise
                        if jediTaskID in set_scout_data_only:
                            toSkip = True
                            tmpLog.debug(f"done set only scout data for jediTaskID={jediTaskID} in status={taskSpec.status}")
                        else:
                            # get nFiles to be used
                            varMap = {}
                            varMap[":jediTaskID"] = jediTaskID
                            varMap[":status1"] = "pending"
                            varMap[":status2"] = "lost"
                            varMap[":status3"] = "missing"
                            varMap[":status4"] = "staging"
                            varMap.update(INPUT_TYPES_var_map)
                            self.cur.execute(sqlFUD + comment, varMap)
                            resFUD = self.cur.fetchall()
                            # update nFiles to be used
                            for datasetID, nReadyFiles in resFUD:
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":nFilesToBeUsed"] = nReadyFiles
                                tmpLog.debug(f"jediTaskID={jediTaskID} datasetID={datasetID} set nFilesToBeUsed={nReadyFiles}")
                                self.cur.execute(sqlFUU + comment, varMap)
                            # new task status
                            if scoutSucceeded or noBroken or jediTaskID in toAvalancheTasks:
                                if taskSpec.status == "exhausted":
                                    # went to exhausted since real cpuTime etc is too large
                                    newTaskStatus = "exhausted"  # BJ7_B1
                                    errorDialog = taskSpec.errorDialog
                                    oldStatus = taskStatus
                                else:
                                    newTaskStatus = "scouted"
                                taskSpec.setPostScout()
                            else:
                                newTaskStatus = "tobroken"
                                if taskSpec.getScoutSuccessRate() is None:
                                    errorDialog = "no scout jobs succeeded"
                                else:
                                    errorDialog = "not enough scout jobs succeeded"
                    elif taskSpec.status in ["running", "merging", "preprocessing", "ready", "throttled"]:
                        # get input datasets
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":status"] = "ready"
                        varMap.update(PROCESS_TYPES_var_map)
                        self.cur.execute(sqlRD + comment, varMap)
                        resRD = self.cur.fetchall()
                        varMapList: list[dict[str, Any]] = []
                        mutableFlag = False
                        preprocessedFlag = False
                        for datasetID, dsStatus, nFiles, nFilesFinished, nFilesFailed, masterID, dsState in resRD:
                            # parent could be still running
                            if dsState == "mutable" and masterID is None:
                                mutableFlag = True
                                break
                            # check if there are unprocessed files
                            if masterID is None and nFiles and nFiles > nFilesFinished + nFilesFailed:
                                tmpLog.debug(f"skip jediTaskID={jediTaskID} datasetID={datasetID} has unprocessed files")
                                toSkip = True
                                break
                            # set status for input datasets
                            varMap = {}
                            varMap[":datasetID"] = datasetID
                            varMap[":jediTaskID"] = jediTaskID
                            if masterID is not None:
                                # secondary dataset, this will be reset in post-processor
                                varMap[":status"] = "done"
                            else:
                                # master dataset
                                if nFiles == nFilesFinished:
                                    # all succeeded
                                    varMap[":status"] = "done"
                                    preprocessedFlag = True
                                elif nFilesFinished == 0:
                                    # all failed
                                    varMap[":status"] = "failed"
                                else:
                                    # partially succeeded
                                    varMap[":status"] = "finished"
                            varMapList.append(varMap)
                        if not toSkip:
                            # check just in case if there is mutable dataset
                            if not mutableFlag:
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":state"] = "mutable"
                                varMap.update(INPUT_TYPES_var_map)
                                self.cur.execute(sqlMTC + comment, varMap)
                                resMTC = self.cur.fetchone()
                                (numMutable,) = resMTC
                                tmpLog.debug(f"jediTaskID={jediTaskID} has {numMutable} mutable datasets")
                                if numMutable > 0:
                                    mutableFlag = True
                            if mutableFlag:
                                # go to defined to trigger CF
                                newTaskStatus = "defined"
                                # change status of mutable datasets to trigger CF
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":state"] = "mutable"
                                varMap[":status"] = "toupdate"
                                self.cur.execute(sqlMUT + comment, varMap)
                                nRow = self.cur.rowcount
                                tmpLog.debug(f"jediTaskID={jediTaskID} updated {nRow} mutable datasets")
                            else:
                                # update input datasets
                                for varMap in varMapList:
                                    self.cur.execute(sqlDIU + comment, varMap)
                                # update output datasets
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":type1"] = "log"
                                varMap[":type2"] = "output"
                                varMap[":status"] = "prepared"
                                self.cur.execute(sqlDOU + comment, varMap)
                                # new task status
                                if taskSpec.status == "preprocessing" and preprocessedFlag:
                                    # failed preprocess goes to prepared to terminate the task
                                    newTaskStatus = "registered"
                                    # update split rule
                                    taskSpec.setPreProcessed()
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":splitRule"] = taskSpec.splitRule
                                    self.cur.execute(sqlUSL + comment, varMap)
                                else:
                                    newTaskStatus = "prepared"
                    else:
                        toSkip = True
                        tmpLog.debug(f"skip jediTaskID={jediTaskID} due to status={taskSpec.status}")
                    # update tasks
                    if not toSkip:
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":status"] = newTaskStatus  # BJ7_F1
                        varMap[":oldStatus"] = oldStatus
                        varMap[":errorDialog"] = errorDialog
                        varMap[":splitRule"] = taskSpec.splitRule
                        self.cur.execute(sqlTU + comment, varMap)  # BJ7_U1
                        tmpLog.debug(f"done new status={newTaskStatus} for jediTaskID={jediTaskID}{f' since {errorDialog}' if errorDialog else ''}")
                        if newTaskStatus == "exhausted":
                            self.setDeftStatus_JEDI(jediTaskID, newTaskStatus)
                            self.setSuperStatus_JEDI(jediTaskID, newTaskStatus)
                        self.record_task_status_change(jediTaskID)  # BJ7_H1
                        self.push_task_status_message(taskSpec, jediTaskID, newTaskStatus)
                        get_metrics_module(self).update_task_queued_activated_times(jediTaskID)
                        get_metrics_module(self).unset_task_activated_time(jediTaskID, newTaskStatus)
                        ret_list.append(jediTaskID)
                    else:
                        # unlock
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":status"] = taskSpec.status
                        self.cur.execute(sqlTUU + comment, varMap)
                        nRow = self.cur.rowcount
                        tmpLog.debug(f"unlock jediTaskID={jediTaskID} in status={taskSpec.status} with {nRow}")
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
            tmpLog.debug("done")
            return ret_list
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return failedRet

    # get tasks to be assigned
'''


def _scout_variant(old: str, new: str) -> str:
    """SCOUT_FINISH with *old* (once) read as *new*."""
    assert SCOUT_FINISH.count(old) == 1
    return SCOUT_FINISH.replace(old, new)


def test_an_arm_set_in_memory_lands_where_a_caller_persists_it_through_a_test_of_its_value(tmp_path: Path) -> None:
    """BJ-7: setScoutJobData_JEDI's ``taskSpec.status = "exhausted"`` (BL_A8, BL_A9) is persisted by
    setScoutJobDataToTasks_JEDI's UPDATE with ``varMap[":newStatus"] = taskSpec.status`` and by
    prepareTasksToBeFinished_JEDI's only through ``if taskSpec.status == "exhausted": newTaskStatus = "exhausted"``
    -> ``varMap[":status"] = newTaskStatus``: each pair lands at its caller's UPDATE (lands), and the one at
    prepareTasksToBeFinished_JEDI's record is taken where it landed.  Not where the test is of another literal, nor
    where the name is bound again before the fill."""
    arms = [
        ("scout", "Scout.setScoutJobData_JEDI", "BL_A8", "JediTaskSpec.status"),
        ("scout", "Scout.setScoutJobData_JEDI", "BL_A9", "JediTaskSpec.status"),
    ]
    fragment = _build(tmp_path / "whole", arms, spec=SPEC, proxy=PROXY, scout=SCOUT_FINISH)
    for marker in ("BL_A8", "BL_A9"):
        pairs = _branch(fragment, marker).history or []
        (finish,) = [one for one in pairs if one.call == _line(SCOUT_FINISH, "BJ7_H1")]
        (to_tasks,) = [one for one in pairs if one.call == _line(SCOUT_FINISH, "BL_H8")]
        assert (finish.level, finish.lands, finish.taken_if_landed) == (1, [_line(SCOUT_FINISH, "BJ7_U1")], True)
        assert to_tasks.lands == [_line(SCOUT_FINISH, "BL_L8")]

    for name, scout in (
        ("other", _scout_variant('if taskSpec.status == "exhausted":\n                                    # went', 'if taskSpec.status == "scouted":\n                                    # went')),
        ("again", _scout_variant('varMap[":status"] = newTaskStatus  # BJ7_F1', 'newTaskStatus = taskStatus\n                        varMap[":status"] = newTaskStatus  # BJ7_F1')),
    ):
        fragment = _build(tmp_path / name, arms, spec=SPEC, proxy=PROXY, scout=scout)
        for marker in ("BL_A8", "BL_A9"):
            (finish,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(scout, "BJ7_H1")]
            assert finish.lands == [], name


UNMERGED = r'''
from typing import Any

from pkg.spec import JobSpec


class JobComplexModule:
    # Stubs: the history writer, and two callees that write the row of the job they are handed.
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def propagateResultToJEDI(self, jobSpec, cur, oldJobStatus=None, extraInfo=None, finishPending=False, waitLock=False, async_params=None):
        sql = f"UPDATE ATLAS_PANDA.jobsActive4 SET {jobSpec.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        cur.execute(sql, jobSpec.valuesMap(onlyChanged=True))

    def checkClonedJob(self, jobSpec, useCommit=True):
        sql = f"UPDATE ATLAS_PANDA.jobsActive4 SET {jobSpec.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        self.cur.execute(sql, jobSpec.valuesMap(onlyChanged=True))
        return {"lock": True, "last": True, "win": None}

    def updateUnmergedJobs(self, job: JobSpec, fileIDs: list[int] | set[int] | None = None, async_params: dict[str, Any] | None = None) -> None:
        comment = " /* JediDBProxy.updateUnmergedJobs */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID}")
        tmp_log.debug(f"start with {async_params}")
        # get PandaID which produced unmerged files
        umPandaIDs = []
        umCheckedIDs = []
        file_id_set: set[int] | list[int] = set() if fileIDs is None else fileIDs
        # sql to get PandaIDs
        sqlUMP = (
            "SELECT PandaID,attemptNr FROM ATLAS_PANDA.filesTable4 "
            "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
            "AND type IN (:type1,:type2) ORDER BY attemptNr DESC "
        )

        # sql to check job status
        sqlUMS = "SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID "
        # look for unmerged files
        for tmpFile in job.Files:
            if tmpFile.isUnMergedInput():
                # only fileIDs which reach max attempt
                if len(file_id_set) > 0 and tmpFile.fileID not in file_id_set:
                    continue
                varMap: dict[str, Any] = {
                    ":jediTaskID": tmpFile.jediTaskID,
                    ":datasetID": tmpFile.datasetID,
                    ":fileID": tmpFile.fileID,
                    ":type1": "output",
                    ":type2": "log",
                }
                self.cur.arraysize = 100
                self.cur.execute(sqlUMP + comment, varMap)
                resUMP = self.cur.fetchall()
                # loop for job in merging state
                for tmpPandaID, tmpAttemptNr in resUMP:
                    # skip checked PandaIDs
                    if tmpPandaID in umCheckedIDs:
                        continue
                    # append to avoid redundant check
                    umCheckedIDs.append(tmpPandaID)
                    # check job status
                    varMap = {":PandaID": tmpPandaID}
                    self.cur.execute(sqlUMS + comment, varMap)
                    resUMS = self.cur.fetchone()
                    # unmerged job should be in merging state
                    if resUMS is not None and resUMS[0] == "merging":
                        # append
                        umPandaIDs.append(tmpPandaID)
                        break
        # finish unmerge jobs
        sqlJFJ = f"SELECT {JobSpec.columnNames()} FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID"

        sqlJFF = f"SELECT {FileSpec.columnNames()} FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID"

        for tmpPandaID in umPandaIDs:
            # read job
            varMap = {":PandaID": tmpPandaID}
            self.cur.arraysize = 10
            self.cur.execute(sqlJFJ + comment, varMap)
            resJFJ = self.cur.fetchone()
            umJob = JobSpec()
            umJob.pack(resJFJ)
            umJob.jobStatus = job.jobStatus  # R1_A1
            if umJob.jobStatus in ["failed"] or umJob.isCancelled():
                umJob.taskBufferErrorCode = ErrorCode.EC_MergeFailed
                umJob.taskBufferErrorDiag = f"merge job {umJob.jobStatus}"
                umJob.jobSubStatus = f"merge_{umJob.jobStatus}"
            # read files
            self.cur.arraysize = 10000
            self.cur.execute(sqlJFF + comment, varMap)
            resJFFs = self.cur.fetchall()
            for resJFF in resJFFs:
                umFile = FileSpec()
                umFile.pack(resJFF)
                if umFile.status not in ["nooutput"]:
                    umFile.status = umJob.jobStatus
                umJob.addFile(umFile)
            # finish
            tmp_log.debug(f"update unmerged PandaID={umJob.PandaID}")
            self.archiveJob(umJob, False, useCommit=False, async_params=async_params)  # R1_C1
        return

    def archiveJob(
        self,
        job: JobSpec,
        fromJobsDefined: bool,
        useCommit: bool = True,
        extraInfo: dict[str, Any] | None = None,
        fromJobsWaiting: bool = False,
        async_params: dict[str, Any] | None = None,
    ) -> bool:
        comment = " /* DBProxy.archiveJob */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID} jediTaskID={job.jediTaskID}")
        tmp_log.debug(f"start status={job.jobStatus} label={job.prodSourceLabel} type={job.processingType} async_params={async_params}")
        start_time = naive_utcnow()
        if fromJobsDefined or fromJobsWaiting:
            sql0 = "SELECT jobStatus FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID "
            sql1 = "DELETE FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID AND (jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2)"
        else:
            sql0 = "SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID FOR UPDATE "
            sql1 = "DELETE FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID"

        sql2 = f"INSERT INTO ATLAS_PANDA.jobsArchived4 ({JobSpec.columnNames()}) "
        sql2 += JobSpec.bindValuesExpression()

        updatedJobList = []
        nTry = 1
        for iTry in range(nTry):
            try:
                # begin transaction
                if useCommit:
                    self.conn.begin()
                # check if JEDI is used
                useJEDI = False
                if (
                    hasattr(panda_config, "useJEDI")
                    and panda_config.useJEDI is True
                    and job.lockedby == "jedi"
                    and get_task_event_module(self).checkTaskStatusJEDI(job.jediTaskID, self.cur)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                ):
                    useJEDI = True
                if useCommit:
                    if not self._commit():
                        raise RuntimeError("Commit error")
                # delete downstream jobs first
                if job.prodSourceLabel == "panda" and job.jobStatus == "failed":
                    # look for outputs
                    upOutputs = []
                    for file in job.Files:
                        if file.type == "output":
                            upOutputs.append(file.lfn)
                    toBeClosedSubList: dict[Any, Any] = {}
                    topUserDsList = []
                    # look for downstream jobs
                    sqlD = "SELECT PandaID FROM ATLAS_PANDA.filesTable4 WHERE type=:type AND lfn=:lfn GROUP BY PandaID"

                    sqlDJS = f"SELECT {JobSpec.columnNames()} FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID"

                    sqlDJD = "DELETE FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID"

                    sqlDJI = f"INSERT INTO ATLAS_PANDA.jobsArchived4 ({JobSpec.columnNames()}) "
                    sqlDJI += JobSpec.bindValuesExpression()

                    sqlDFup = "UPDATE ATLAS_PANDA.filesTable4 SET status=:status WHERE PandaID=:PandaID AND type IN (:type1,:type2)"

                    sqlFMod = "UPDATE ATLAS_PANDA.filesTable4 SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
                    sqlMMod = "UPDATE ATLAS_PANDA.metaTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
                    sqlPMod = "UPDATE ATLAS_PANDA.jobParamsTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"

                    sqlGetSub = "SELECT DISTINCT destinationDBlock FROM ATLAS_PANDA.filesTable4 WHERE type=:type AND PandaID=:PandaID"

                    sqlCloseSub = (
                        'UPDATE /*+ INDEX_RS_ASC(TAB("DATASETS"."NAME")) */ ATLAS_PANDA.Datasets tab '
                        "SET status=:status,modificationDate=CURRENT_DATE WHERE name=:name"
                    )

                    sqlDFile = f"SELECT {FileSpec.columnNames()} FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID"

                    for upFile in upOutputs:
                        tmp_log.debug(f"look for downstream jobs for {upFile}")
                        if useCommit:
                            self.conn.begin()
                        # select PandaID
                        varMap: dict[str, Any] = {":lfn": upFile, ":type": "input"}
                        self.cur.arraysize = 100000
                        self.cur.execute(sqlD + comment, varMap)
                        res = self.cur.fetchall()
                        if useCommit:
                            if not self._commit():
                                raise RuntimeError("Commit error")
                        iDownJobs = 0
                        nDownJobs = len(res)
                        nDownChunk = 20
                        inTransaction = False
                        tmp_log.debug(f"found {nDownJobs} downstream jobs for {upFile}")
                        # loop over all downstream IDs
                        for (downID,) in res:
                            if useCommit:
                                if not inTransaction:
                                    self.conn.begin()
                                    inTransaction = True
                            tmp_log.debug(f"delete : {downID} ({iDownJobs}/{nDownJobs})")
                            iDownJobs += 1
                            # select jobs
                            varMap = {":PandaID": downID}
                            self.cur.arraysize = 10
                            self.cur.execute(sqlDJS + comment, varMap)
                            resJob = self.cur.fetchall()
                            if len(resJob) == 0:
                                if useCommit and (iDownJobs % nDownChunk) == 0:
                                    if not self._commit():
                                        raise RuntimeError("Commit error")
                                    inTransaction = False
                                continue
                            # instantiate JobSpec
                            dJob = JobSpec()
                            dJob.pack(resJob[0])
                            # delete
                            varMap = {":PandaID": downID}
                            self.cur.execute(sqlDJD + comment, varMap)
                            retD = self.cur.rowcount
                            if retD == 0:
                                if useCommit and (iDownJobs % nDownChunk) == 0:
                                    if not self._commit():
                                        raise RuntimeError("Commit error")
                                    inTransaction = False
                                continue
                            # error code
                            dJob.jobStatus = "cancelled"
                            dJob.endTime = naive_utcnow()
                            dJob.taskBufferErrorCode = ErrorCode.EC_Kill
                            dJob.taskBufferErrorDiag = "killed by Panda server : upstream job failed"
                            dJob.modificationTime = dJob.endTime
                            dJob.stateChangeTime = dJob.endTime
                            # insert
                            self.cur.execute(sqlDJI + comment, dJob.valuesMap())
                            # record status change in the same transaction as the move
                            self.record_job_status_change(downID, dJob.jobStatus, jobInfo=dJob)  # R1_H2
                            # update file status
                            varMap = {":PandaID": downID, ":status": "failed", ":type1": "output", ":type2": "log"}
                            self.cur.execute(sqlDFup + comment, varMap)
                            # update files,metadata,parameters
                            varMap = {":PandaID": downID, ":modificationTime": dJob.modificationTime}
                            self.cur.execute(sqlFMod + comment, varMap)
                            self.cur.execute(sqlMMod + comment, varMap)
                            self.cur.execute(sqlPMod + comment, varMap)
                            # collect to push state change
                            updatedJobList.append(dJob)
                            # update JEDI tables
                            if useJEDI:
                                # read files
                                varMap = {":PandaID": downID}
                                self.cur.arraysize = 100000
                                self.cur.execute(sqlDFile + comment, varMap)
                                resDFiles = self.cur.fetchall()
                                for resDFile in resDFiles:
                                    tmpDFile = FileSpec()
                                    tmpDFile.pack(resDFile)
                                    dJob.addFile(tmpDFile)
                                self.propagateResultToJEDI(dJob, self.cur)  # R1_S1
                            # set tobeclosed to sub datasets
                            if dJob.jobDefinitionID not in toBeClosedSubList:
                                # init
                                toBeClosedSubList[dJob.jobDefinitionID] = []
                                # get sub datasets
                                varMap = {":type": "output", ":PandaID": downID}
                                self.cur.arraysize = 1000
                                self.cur.execute(sqlGetSub + comment, varMap)
                                resGetSub = self.cur.fetchall()
                                if len(resGetSub) == 0:
                                    if useCommit and (iDownJobs % nDownChunk) == 0:
                                        if not self._commit():
                                            raise RuntimeError("Commit error")
                                        inTransaction = False
                                    continue
                                # loop over all sub datasets
                                for (tmpDestinationDBlock,) in resGetSub:
                                    if re.search("_sub\d+$", tmpDestinationDBlock) is None:
                                        continue
                                    if tmpDestinationDBlock not in toBeClosedSubList[dJob.jobDefinitionID]:
                                        # set tobeclosed
                                        varMap = {":status": "tobeclosed", ":name": tmpDestinationDBlock}
                                        self.cur.execute(sqlCloseSub + comment, varMap)
                                        tmp_log.debug(f"set tobeclosed for {tmpDestinationDBlock}")
                                        # append
                                        toBeClosedSubList[dJob.jobDefinitionID].append(tmpDestinationDBlock)
                                        # close top-level user dataset
                                        topUserDsName = re.sub("_sub\d+$", "", tmpDestinationDBlock)
                                        if not useJEDI and topUserDsName != tmpDestinationDBlock and topUserDsName not in topUserDsList:
                                            # set tobeclosed
                                            varMap = {}
                                            if dJob.processingType.startswith("gangarobot") or dJob.processingType.startswith("hammercloud"):
                                                varMap[":status"] = "completed"
                                            else:
                                                varMap[":status"] = "tobeclosed"
                                            varMap[":name"] = topUserDsName
                                            self.cur.execute(sqlCloseSub + comment, varMap)
                                            tmp_log.debug(f"set {varMap[':status']} for {topUserDsName}")
                                            # append
                                            topUserDsList.append(topUserDsName)
                            if useCommit and (iDownJobs % nDownChunk) == 0:
                                if not self._commit():
                                    raise RuntimeError("Commit error")
                                inTransaction = False
                        if useCommit and inTransaction:
                            if not self._commit():
                                raise RuntimeError("Commit error")

                # main job
                if useCommit:
                    self.conn.begin()
                oldJobSubStatus = None
                # get current status
                currentJobStatus = None
                if fromJobsDefined or fromJobsWaiting:
                    varMap = {":PandaID": job.PandaID}
                    self.cur.execute(sql0 + comment, varMap)
                    res0 = self.cur.fetchone()
                    if res0 is not None:
                        (currentJobStatus,) = res0
                else:
                    # lock job so that events are not dispatched during the processing
                    varMap = {":PandaID": job.PandaID}
                    self.cur.execute(sql0 + comment, varMap)
                    res0 = self.cur.fetchone()
                # check input status for ES merge
                if useJEDI and EventServiceUtils.isEventServiceMerge(job) and job.jobStatus == "finished":
                    retInputStat = get_task_event_module(self).checkInputFileStatusInJEDI(job, useCommit=False, withLock=True)
                    tmp_log.debug(f"checkInput for ES merge -> {retInputStat}")
                    if retInputStat is None:
                        raise RuntimeError(f"archiveJob : {job.PandaID} failed to check input")
                    if not retInputStat:
                        tmp_log.debug("set jobStatus=failed due to inconsistent input")
                        job.jobStatus = "failed"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceInconsistentIn
                        job.taskBufferErrorDiag = "inconsistent file status between Panda and JEDI"
                        for fileSpec in job.Files:
                            if fileSpec.type in ["output", "log"]:
                                fileSpec.status = "failed"
                # actions for jobs without tasks
                if not useJEDI:
                    # update HS06sec for non-JEDI jobs (e.g. HC)
                    hs06sec = get_entity_module(self).setHS06sec(job.PandaID, inActive=True)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    tmp_log.debug(f"calculated hs06sec {hs06sec}")
                    if hs06sec is not None:
                        job.hs06sec = hs06sec  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py

                    # update the g of CO2 emitted by the job
                    try:
                        gco2_regional, gco2_global = get_entity_module(self).set_co2_emissions(job.PandaID, in_active=True)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                        tmp_log.debug(f"calculated gCO2 regional {gco2_regional} and global {gco2_global}")
                        if gco2_regional is not None:
                            job.gco2_regional = gco2_regional
                        if gco2_global is not None:
                            job.gco2_global = gco2_global
                    except Exception:
                        tmp_log.error(f"failed calculating gCO2 with {traceback.format_exc()}")

                    # fill pilot attributes from pilotID and pilotTiming if the pilot didn't report them
                    try:
                        get_metrics_module(self).backfill_pilot_attributes(job)
                    except Exception:
                        tmp_log.error(f"failed backfilling pilot attributes with {traceback.format_exc()}")

                # actions for successful normal ES jobs
                if useJEDI and EventServiceUtils.isEventServiceJob(job) and not EventServiceUtils.isJobCloningJob(job):
                    # update some job attributes
                    hs06sec = get_entity_module(self).setHS06sec(job.PandaID, inActive=True)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    if hs06sec is not None:
                        job.hs06sec = hs06sec  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py

                    # update the g of CO2 emitted by the job
                    try:
                        gco2_regional, gco2_global = get_entity_module(self).set_co2_emissions(job.PandaID, in_active=True)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                        tmp_log.debug(f"calculated gCO2 regional {gco2_regional} and global {gco2_global}")
                        if gco2_regional is not None:
                            job.gco2_regional = gco2_regional
                        if gco2_global is not None:
                            job.gco2_global = gco2_global
                    except Exception:
                        tmp_log.error(f"failed calculating gCO2 with {traceback.format_exc()}")

                    # fill pilot attributes from pilotID and pilotTiming if the pilot didn't report them
                    try:
                        get_metrics_module(self).backfill_pilot_attributes(job)
                    except Exception:
                        tmp_log.error(f"failed backfilling pilot attributes with {traceback.format_exc()}")

                    # post-processing
                    oldJobSubStatus = job.jobSubStatus
                    if oldJobSubStatus == "NULL":
                        oldJobSubStatus = None
                    retEvS, retNewPandaID = self.ppEventServiceJob(job, currentJobStatus, False)
                    tmp_log.debug(f"ppE -> {retEvS}")
                    # DB error
                    if retEvS is None:
                        raise RuntimeError("Failed to retry for Event Service")
                    elif retEvS == 0:
                        # retry event ranges
                        job.jobStatus = "merging"
                        job.jobSubStatus = "es_retry"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceRetried
                        job.taskBufferErrorDiag = f"closed to retry unprocessed event ranges in PandaID={retNewPandaID}"
                    elif retEvS in [2, 10]:
                        # goes to merging
                        if retEvS == 2:
                            job.jobStatus = "merging"
                        else:
                            job.jobStatus = "closed"
                        job.jobSubStatus = "es_merge"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceMerge
                        job.taskBufferErrorDiag = f"closed to merge pre-merged files in PandaID={retNewPandaID}"
                        # kill unused event service consumers
                        get_task_event_module(self).killUnusedEventServiceConsumers(job, False, killAll=True)
                    elif retEvS == 3:
                        # maximum attempts reached
                        job.jobStatus = "failed"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceMaxAttempt
                        job.taskBufferErrorDiag = "maximum event attempts reached"
                        # kill other consumers
                        get_task_event_module(self).killEventServiceConsumers(job, False, False)
                        get_task_event_module(self).killUnusedEventServiceConsumers(job, False, killAll=True, checkAttemptNr=True)
                    elif retEvS == 4:
                        # other consumers are running
                        job.jobStatus = "merging"
                        job.jobSubStatus = "es_wait"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceWaitOthers
                        job.taskBufferErrorDiag = "no further action since other Event Service consumers were still running"
                    elif retEvS == 5:
                        # didn't process any event ranges
                        job.jobStatus = "closed"
                        job.jobSubStatus = "es_inaction"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceUnprocessed
                        job.taskBufferErrorDiag = "didn't process any events on WN or reached last job attempt and take no further action"
                    elif retEvS == 6:
                        # didn't process any event ranges and last consumer
                        job.jobStatus = "failed"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceLastUnprocessed
                        job.taskBufferErrorDiag = "didn't process any events on WN and give up since this is the last consumer"
                    elif retEvS == 7:
                        # all event ranges failed
                        job.jobStatus = "failed"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceAllFailed
                        job.taskBufferErrorDiag = "all event ranges failed"
                    elif retEvS == 8:
                        # retry event ranges but no events were processed
                        job.jobStatus = "closed"
                        job.jobSubStatus = "es_noevent"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceNoEvent
                        job.taskBufferErrorDiag = f"didn't process any events on WN and retry unprocessed even ranges in PandaID={retNewPandaID}"
                    elif retEvS == 9:
                        # closed in bad job status
                        job.jobStatus = "closed"
                        job.jobSubStatus = "es_badstatus"
                        job.taskBufferErrorCode = ErrorCode.EC_EventServiceBadStatus
                        job.taskBufferErrorDiag = "closed in bad jobStatus like defined and pending"
                    # additional actions when retry
                    codeListWithRetry = [0, 4, 5, 8, 9]
                    if retEvS in codeListWithRetry and job.computingSite != EventServiceUtils.siteIdForWaitingCoJumboJobs:
                        # check jumbo flag
                        sqlJumbo = f"SELECT useJumbo FROM {panda_config.schemaJEDI}.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
                        varMap = {":jediTaskID": job.jediTaskID}
                        self.cur.execute(sqlJumbo + comment, varMap)
                        resJumbo = self.cur.fetchone()
                        if resJumbo is not None:
                            (useJumbo,) = resJumbo
                        else:
                            useJumbo = None
                        tmp_log.debug(f"useJumbo={useJumbo}")
                        # no new jobs
                        if retNewPandaID is None and (retEvS != 4 or EventServiceUtils.isCoJumboJob(job) or useJumbo is not None):
                            nActiveConsumers = get_task_event_module(self).getActiveConsumers(job.jediTaskID, job.jobsetID, job.PandaID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                            # create a fake cojumbo
                            if (
                                nActiveConsumers == 0
                                and retEvS in [4, 5]
                                and (EventServiceUtils.isCoJumboJob(job) or useJumbo is not None)
                                and job.computingSite != EventServiceUtils.siteIdForWaitingCoJumboJobs
                            ):
                                nActiveConsumers = get_task_event_module(self).makeFakeCoJumbo(job)
                            # no ES queues for retry
                            if nActiveConsumers == 0:
                                job.jobStatus = "failed"
                                job.taskBufferErrorCode = ErrorCode.EC_EventServiceNoEsQueues
                                job.taskBufferErrorDiag = "no ES queues available for new consumers"
                                tmp_log.debug(f"set {job.jobStatus} since {job.taskBufferErrorDiag}")
                    # kill unused event ranges
                    if job.jobStatus == "failed":
                        if not job.notDiscardEvents():
                            get_task_event_module(self).killUnusedEventRanges(job.jediTaskID, job.jobsetID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                        get_task_event_module(self).updateRelatedEventServiceJobs(job, True)
                elif useJEDI and EventServiceUtils.isEventServiceJob(job) and EventServiceUtils.isJobCloningJob(job):
                    # check for cloned jobs
                    retJC = self.checkClonedJob(job, False)  # R1_S2
                    # DB error
                    if retJC is None:
                        raise RuntimeError("Failed to take post-action for cloned job")  # R1_R2
                    elif retJC["lock"] is True:
                        # kill other clones if the job done after locking semaphore
                        get_task_event_module(self).killEventServiceConsumers(job, False, False)
                        get_task_event_module(self).killUnusedEventServiceConsumers(job, False, killAll=True)
                    else:
                        # failed to lock semaphore
                        if retJC["last"] is False:
                            # set closed if it is not the last clone
                            job.jobStatus = "closed"
                            job.jobSubStatus = "jc_unlock"
                            job.taskBufferErrorCode = ErrorCode.EC_JobCloningUnlock
                            if retJC["win"] is not None:
                                job.taskBufferErrorDiag = f"closed since another clone PandaID={retJC['win']} got semaphore"
                            else:
                                job.taskBufferErrorDiag = "closed since failed to lock semaphore"
                elif useJEDI and EventServiceUtils.is_fine_grained_job(job):
                    # fine-grained
                    n_done, n_remain = self.check_fine_grained_processing(job)
                    if n_done > 0 or n_remain == 0:
                        job.jobStatus = "finished"
                        if n_remain == 0:
                            job.jobSubStatus = "fg_done"
                        else:
                            job.jobSubStatus = "fg_partial"
                    else:
                        job.jobSubStatus = "fg_stumble"
                # release unprocessed samples for HPO
                if job.is_hpo_workflow():
                    get_task_event_module(self).release_unprocessed_events(job.jediTaskID, job.PandaID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                # delete from jobsDefined/Active
                varMap = {":PandaID": job.PandaID}
                if fromJobsDefined:
                    varMap[":oldJobStatus1"] = "assigned"
                    varMap[":oldJobStatus2"] = "defined"
                self.cur.execute(sql1 + comment, varMap)
                n = self.cur.rowcount
                if n == 0:
                    # already deleted
                    raise RuntimeError(f"PandaID={job.PandaID} already deleted")  # R1_R1
                else:
                    # insert
                    job.modificationTime = naive_utcnow()
                    job.stateChangeTime = job.modificationTime
                    if job.endTime == "NULL":
                        job.endTime = job.modificationTime
                    self.cur.execute(sql2 + comment, job.valuesMap())
                    # update files
                    for file in job.Files:
                        sqlF = f"UPDATE ATLAS_PANDA.filesTable4 SET {file.bindUpdateChangesExpression()}" + "WHERE row_ID=:row_ID"
                        varMap = file.valuesMap(onlyChanged=True)
                        if varMap != {}:
                            varMap[":row_ID"] = file.row_ID
                            tmp_log.debug(sqlF + comment + str(varMap))
                            self.cur.execute(sqlF + comment, varMap)
                    # update metadata and parameters
                    sqlFMod = "UPDATE ATLAS_PANDA.filesTable4 SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
                    sqlMMod = "UPDATE ATLAS_PANDA.metaTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
                    sqlPMod = "UPDATE ATLAS_PANDA.jobParamsTable SET modificationTime=:modificationTime WHERE PandaID=:PandaID"
                    varMap = {":PandaID": job.PandaID, ":modificationTime": job.modificationTime}
                    self.cur.execute(sqlFMod + comment, varMap)
                    self.cur.execute(sqlMMod + comment, varMap)
                    self.cur.execute(sqlPMod + comment, varMap)
                    # increment the number of failed jobs in _dis
                    myDisList = []
                    if job.jobStatus == "failed" and job.prodSourceLabel in [
                        "managed",
                        "test",
                    ]:
                        for tmpFile in job.Files:
                            if tmpFile.type == "input" and tmpFile.dispatchDBlock not in ["", "NULL", None] and tmpFile.dispatchDBlock not in myDisList:
                                varMap = {":name": tmpFile.dispatchDBlock}
                                # check currentfiles
                                sqlGetCurFiles = (
                                    "SELECT /*+ BEGIN_OUTLINE_DATA "
                                    'INDEX_RS_ASC(@"SEL$1" "TAB"@"SEL$1" ("DATASETS"."NAME")) '
                                    'OUTLINE_LEAF(@"SEL$1") ALL_ROWS '
                                    "IGNORE_OPTIM_EMBEDDED_HINTS "
                                    "END_OUTLINE_DATA */ "
                                    "currentfiles,vuid FROM ATLAS_PANDA.Datasets tab WHERE name=:name"
                                )
                                self.cur.execute(sqlGetCurFiles + comment, varMap)
                                resCurFiles = self.cur.fetchone()
                                tmp_log.debug(f"{str(resCurFiles)}")
                                if resCurFiles is not None:
                                    # increment currentfiles only for the first failed job since that is enough
                                    tmpCurrentFiles, tmpVUID = resCurFiles
                                    tmp_log.debug(f"{tmpFile.dispatchDBlock} currentfiles={tmpCurrentFiles}")
                                    if tmpCurrentFiles == 0:
                                        tmp_log.debug(f"{tmpFile.dispatchDBlock} update currentfiles")
                                        varMap = {":vuid": tmpVUID}
                                        sqlFailedInDis = "UPDATE ATLAS_PANDA.Datasets SET currentfiles=currentfiles+1 WHERE vuid=:vuid"
                                        self.cur.execute(sqlFailedInDis + comment, varMap)
                                myDisList.append(tmpFile.dispatchDBlock)
                    # collect to record state change
                    updatedJobList.append(job)
                    # updates JEDI tables except for a successful ES consumer job awaiting merging or other active
                    # consumers, or a closed/cancelled cloning job without getting a semaphore
                    if useJEDI:
                        to_propagate = True
                        if EventServiceUtils.isEventServiceJob(job):
                            if EventServiceUtils.isJobCloningJob(job):
                                if job.isCancelled():
                                    # check semaphore
                                    check_jc = self.checkClonedJob(job, False)
                                    if check_jc is not None and check_jc["lock"] is False:
                                        tmp_log.debug("not propagate results to JEDI for cloning job without semaphore")
                                        to_propagate = False
                            elif job.isCancelled() or job.jobStatus == "merging":
                                tmp_log.debug("not propagate results to JEDI for intermediate ES consumer")
                                to_propagate = False
                        if to_propagate:
                            self.propagateResultToJEDI(
                                job,
                                self.cur,
                                extraInfo=extraInfo,
                                async_params=async_params,
                            )
                    # update related ES jobs when ES-merge job is done
                    if (
                        useJEDI
                        and EventServiceUtils.isEventServiceMerge(job)
                        and job.taskBufferErrorCode not in [ErrorCode.EC_PilotRetried]
                        and not job.isCancelled()
                    ):
                        if job.jobStatus == "failed":
                            get_task_event_module(self).updateRelatedEventServiceJobs(job, True)
                        else:
                            get_task_event_module(self).updateRelatedEventServiceJobs(job)
                # propagate successful result to unmerge job
                if useJEDI and job.processingType == "pmerge" and job.jobStatus == "finished":
                    self.updateUnmergedJobs(job, async_params=async_params)
                # overwrite job status
                tmpJobStatus = job.jobStatus
                sqlPRE = "SELECT /* use_json_type */ scj.data.pledgedcpu FROM ATLAS_PANDA.schedconfig_json scj WHERE scj.panda_queue=:siteID "

                sqlOJS = "UPDATE ATLAS_PANDA.jobsArchived4 SET jobStatus=:jobStatus,jobSubStatus=:jobSubStatus WHERE PandaID=:PandaID "
                if (
                    oldJobSubStatus in ["pilot_failed", "es_heartbeat"]
                    or oldJobSubStatus == "pilot_killed"
                    and job.jobSubStatus in ["es_noevent", "es_inaction"]
                ):
                    # check if preemptable
                    isPreemptable = False
                    varMap = {":siteID": job.computingSite}
                    self.cur.execute(sqlPRE + comment, varMap)
                    resPRE = self.cur.fetchone()
                    if resPRE is not None:
                        try:
                            if int(resPRE[0]) == -1:
                                isPreemptable = True
                        except Exception:
                            pass
                    # overwrite job status
                    varMap = {":PandaID": job.PandaID}
                    if isPreemptable and oldJobSubStatus not in ["pilot_failed"]:
                        varMap[":jobStatus"] = "closed"
                        varMap[":jobSubStatus"] = "es_preempted"
                    else:
                        varMap[":jobStatus"] = "failed"
                        varMap[":jobSubStatus"] = oldJobSubStatus
                    self.cur.execute(sqlOJS + comment, varMap)
                    tmpJobStatus = varMap[":jobStatus"]
                if EventServiceUtils.isEventServiceJob(job):
                    if (
                        job.jobStatus in ["failed", "closed"]
                        and job.taskBufferErrorCode
                        in [
                            ErrorCode.EC_EventServiceLastUnprocessed,
                            ErrorCode.EC_EventServiceUnprocessed,
                        ]
                        and job.nEvents > 0  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py
                    ):
                        varMap = {":PandaID": job.PandaID, ":jobStatus": "merging"}
                        if oldJobSubStatus in ["es_toolong"]:
                            varMap[":jobSubStatus"] = oldJobSubStatus
                        else:
                            varMap[":jobSubStatus"] = "es_wait"
                        self.cur.execute(sqlOJS + comment, varMap)
                        tmpJobStatus = varMap[":jobStatus"]
                        tmp_log.debug("change failed to merging")
                    elif (
                        job.jobStatus in ["failed"]
                        and job.taskBufferErrorCode
                        in [
                            ErrorCode.EC_EventServiceLastUnprocessed,
                            ErrorCode.EC_EventServiceUnprocessed,
                        ]
                        and (
                            oldJobSubStatus in ["pilot_noevents"]
                            or (job.pilotErrorCode == 0 and job.ddmErrorCode == 0 and job.supErrorCode == 0 and job.jobDispatcherErrorCode == 0)
                        )
                    ):
                        varMap = {":PandaID": job.PandaID, ":jobStatus": "closed", ":jobSubStatus": oldJobSubStatus}
                        self.cur.execute(sqlOJS + comment, varMap)
                        tmpJobStatus = varMap[":jobStatus"]
                        tmp_log.debug(f"change failed to closed for {oldJobSubStatus}")
                # record status change of the main job in the same transaction as the move.
                # downstream jobs were recorded when they were moved
                self.record_job_status_change(job.PandaID, tmpJobStatus, jobInfo=job)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py  # R1_H1
                # commit
                if useCommit:
                    if not self._commit():
                        raise RuntimeError("Commit error")
                # push status changes
                try:
                    for tmpJob in updatedJobList:
                        if tmpJob is job:
                            tmp_job_status = tmpJobStatus
                        else:
                            tmp_job_status = tmpJob.jobStatus
                        extra_info_dict = {
                            "job_nevents": tmpJob.nEvents,
                            "job_ninputfiles": tmpJob.nInputFiles,
                            "job_noutputdatafiles": tmpJob.nOutputDataFiles,
                            "job_ninputdatafiles": tmpJob.nInputDataFiles,
                            "job_inputfilebytes": tmpJob.inputFileBytes,
                            "job_outputfilebytes": tmpJob.outputFileBytes,
                            "job_hs06sec": tmpJob.hs06sec,
                        }
                        self.push_job_status_message(
                            tmpJob,
                            tmpJob.PandaID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                            tmp_job_status,
                            extra_data=extra_info_dict,
                        )
                except Exception:
                    tmp_log.error("push_job_status_message in archiveJob")
                exec_time = naive_utcnow() - start_time
                tmp_log.debug("done OK. took %s.%03d sec" % (exec_time.seconds, exec_time.microseconds / 1000))
                return True
            except Exception as e:
                # roll back
                if useCommit:
                    self._rollback(True)
                # error
                if self.is_no_wait_exception(e):
                    # resource busy and acquire with NOWAIT specified. Expected when another process holds the lock
                    tmp_log.debug("skipped with NOWAIT since resource is locked")
                else:
                    self.dump_error_message(tmp_log)
                exec_time = naive_utcnow() - start_time
                tmp_log.debug("done NG. took %s.%03d sec" % (exec_time.seconds, exec_time.microseconds / 1000))
                if not useCommit:
                    raise RuntimeError("archiveJob failed")
                return False
        # nTry is 1 and every path through the loop body returns or raises, so the loop cannot
        # fall out of the bottom. Saying so here rather than returning None keeps the bool
        # promise: a None would read as a failed archive at the caller instead of failing here.
        raise RuntimeError("archiveJob reached the end of its retry loop without a result")
'''


def test_a_call_s_history_writes_are_read_for_the_object_the_arm_s_row_is_held_by(tmp_path: Path) -> None:
    """BL R1, updateUnmergedJobs' ``umJob.jobStatus = job.jobStatus`` and archiveJob as pin s writes them
    (job_complex_module 1174-1255, 1257-1900): archiveJob records the job at 1850 and its downstream jobs at 1392.
    The record of the downstream jobs is another object's: the row is the arm's, read on 1850.  Of the statements
    changing the value, the downstream job's (``self.propagateResultToJEDI(dJob, self.cur)``, dJob made by
    ``JobSpec()``) is none of the job's; the way from ``self.checkClonedJob(job, False)`` to the raises at 1651 and
    1690 is rolled back by ``except Exception:`` running ``self._rollback(True)``.  So the call writes the job's
    history row on every way its value changed, not on every way through it."""
    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    archived = EntityNode(name="jobsarchived4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsArchived4"])

    def unmerged_pair(text: str, where: Path):
        fragment = _build(
            where,
            [("unmerged", "JobComplexModule.updateUnmergedJobs", "R1_A1", "JobSpec.jobStatus")],
            [*ENTITIES, defined, archived],
            spec=SPEC,
            unmerged=text,
        )
        (pair,) = [one for one in _branch(fragment, "R1_A1").history or [] if one.call == _line(text, "R1_C1")]
        return pair

    pair = unmerged_pair(UNMERGED, tmp_path)
    module = f"{PACKAGE}/unmerged.py::JobComplexModule"
    assert sorted(pair.writes) == [f"{module}.archiveJob:{_line(UNMERGED, 'R1_H2')}", f"{module}.archiveJob:{_line(UNMERGED, 'R1_H1')}"]
    assert sorted(pair.carries) == [f"{module}.archiveJob:{_line(UNMERGED, 'R1_H1')}"]
    assert (pair.order, pair.row, pair.same_why) == ("after", HISTORY_ROW_SAME, "")
    assert (pair.writes_taken, pair.writes_taken_if_changed) == (False, True)
    # A commit between the change and the raise keeps the change: that way leaves it unrecorded.
    committed = UNMERGED.replace(
        "retJC = self.checkClonedJob(job, False)  # R1_S2\n",
        "retJC = self.checkClonedJob(job, False)  # R1_S2\n                    self._commit()\n",
    )
    assert committed != UNMERGED
    pair = unmerged_pair(committed, tmp_path / "committed")
    assert (pair.row, pair.writes_taken_if_changed) == (HISTORY_ROW_SAME, False)
    # The downstream job's change handed a name read off the loop over the downstream rows is still its own; handed a
    # value read off the job, it may be the job's.
    for handed, where, landed in (("downID", "loop", True), ("job.PandaID", "handed", False)):
        text = UNMERGED.replace(
            "self.propagateResultToJEDI(dJob, self.cur)  # R1_S1",
            f"self.propagateResultToJEDI(dJob, self.cur, {handed})  # R1_S1",
        )
        assert text != UNMERGED
        pair = unmerged_pair(text, tmp_path / where)
        assert (pair.row, pair.writes_taken_if_changed) == (HISTORY_ROW_SAME, landed)



#: BL's N: an arm whose own function records another job's history, and whose caller records the arm's job.
OTHER_ROW = """\
from pkg.spec import JobSpec


class DBProxy:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})

    def mark(self, job: JobSpec, other: JobSpec):
        job.jobStatus = "closed"  # N_ARM
        self.note_change(other.PandaID, other.jobStatus)  # N_H0

    def outer(self, job: JobSpec, other: JobSpec):
        self.mark(job, other)  # N_UP
        self.note_change(job.PandaID, job.jobStatus)  # N_H1

    def marked(self, job: JobSpec):
        job.jobStatus = "closed"  # N_ARM2
        self.note_change(job.PandaID, job.jobStatus)  # N_H2

    def outer2(self, job: JobSpec):
        self.marked(job)  # N_UP2
        self.note_change(job.PandaID, job.jobStatus)  # N_H3

    def mark3(self, job: JobSpec, other: JobSpec):
        job.jobStatus = "closed"  # N_ARM3
        self.note_change(other.PandaID, other.jobStatus)  # N_H4

    def middle(self, job: JobSpec, other: JobSpec):
        self.mark3(job, other)  # N_UP3
        self.note_change(other.PandaID, other.jobStatus)  # N_H5

    def top(self, job: JobSpec, other: JobSpec):
        self.middle(job, other)  # N_UP4
        self.note_change(job.PandaID, job.jobStatus)  # N_H6

    def mark4(self, job: JobSpec, other: JobSpec):
        job.jobStatus = "closed"  # N_ARM4

    def twice(self, job: JobSpec, other: JobSpec, flag):
        if flag:
            self.mark4(job, other)  # N_UP5
            self.note_change(other.PandaID, other.jobStatus)  # N_H7
        else:
            self.mark4(job, other)  # N_UP6

    def top4(self, job: JobSpec, other: JobSpec, flag):
        self.twice(job, other, flag)  # N_UP7
        self.note_change(other.PandaID, other.jobStatus)  # N_H8
"""


def test_a_way_up_goes_past_a_level_whose_pairs_record_other_rows(tmp_path: Path) -> None:
    """mark's own pair records another job's row: the way up goes on to outer, whose pair records the arm's job, and
    both are said.  marked's own pair records its job: the way stops there, outer2's pair is not read.  A level
    passed above the arm's own keeps none of its pairs: mark3's way passes middle's other-row pair to top's.  A way
    that has passed no level with pairs keeps its first as before, though one that has passed one reached the
    function first: mark4's way by twice's else reaches top4 after the way by its if, which passed N_H7."""
    fragment = _build(
        tmp_path,
        [
            ("proxy", "DBProxy.mark", "N_ARM", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.marked", "N_ARM2", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.mark3", "N_ARM3", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.mark4", "N_ARM4", "JobSpec.jobStatus"),
        ],
        spec=SPEC,
        proxy=OTHER_ROW,
    )
    said = [(pair.level, pair.call, pair.row.split(":")[0]) for pair in _branch(fragment, "N_ARM").history or []]
    assert said == [
        (0, _line(OTHER_ROW, "N_H0"), said[0][2]),
        (1, _line(OTHER_ROW, "N_H1"), "same"),
    ]
    assert said[0][2] not in ("same", "can")
    assert [(pair.level, pair.call) for pair in _branch(fragment, "N_ARM2").history or []] == [
        (0, _line(OTHER_ROW, "N_H2"))
    ]
    assert [(pair.level, pair.call) for pair in _branch(fragment, "N_ARM3").history or []] == [
        (0, _line(OTHER_ROW, "N_H4")),
        (2, _line(OTHER_ROW, "N_H6")),
    ]
    said4 = [(pair.level, pair.call, pair.row.split(":")[0]) for pair in _branch(fragment, "N_ARM4").history or []]
    assert [(level, call) for level, call, _row in said4] == [
        (1, _line(OTHER_ROW, "N_H7")),
        (2, _line(OTHER_ROW, "N_H8")),
    ]
    assert not {row for _level, _call, row in said4} & {"same", "can"}


def _cycle_values(graph: dict[str, list[str]], own: set[str], order: list[str]) -> tuple[dict[str, bool], dict[str, int]]:
    """Each key of *graph* asked in *order* from one :class:`runs._Cycles`: a key writes where it writes itself or a
    key it calls does; and how many times each was read."""
    from bamboo.codemap.panda.runs import _Cycles

    cycles: _Cycles[str, bool] = _Cycles(False)
    reads: dict[str, int] = {}

    def read(key: str) -> bool:
        reads[key] = reads.get(key, 0) + 1
        # Every callee is read, as a function's calls are, whatever the first gives.
        called = [cycles.get(one, lambda one=one: read(one)) for one in graph[key]]
        return key in own or any(called)

    return {key: cycles.get(key, lambda key=key: read(key)) for key in order}, reads


def test_a_value_on_a_cycle_of_calls_is_the_same_whichever_key_is_asked_first():
    """archiveJob calls propagateResultToJEDI, whose writes reach archiveJob again: a key asked while it is being read
    gave False, and the cache kept what the other key read from it -- the value depended on which was asked first.
    Here A calls B, B calls A and C, and C writes: asked B first, A read B's False and was kept False.  Every key of a
    cycle is read again until no value changes, each from what the round before gave it; a cycle of three entered at
    its last key rises whole; a key reading another while that one is read again rises with it; a key of a cycle is read
    once each round however many of its keys read it, and one off any cycle once however many reach it."""
    graph = {"A": ["B"], "B": ["A", "C"], "C": []}
    for order in (["A", "B"], ["B", "A"]):
        values, _reads = _cycle_values(graph, {"C"}, order)
        assert values == {"A": True, "B": True}, order

    ring = {"A": ["B"], "B": ["C"], "C": ["A", "D"], "D": []}
    for order in (["C", "A", "B"], ["A", "B", "C"], ["B", "C", "A"]):
        values, _reads = _cycle_values(ring, {"D"}, order)
        assert values == {"A": True, "B": True, "C": True}, order

    # archiveJob's cycle on pin s (cgdbg2): R reads U, U reads A, A writes and reads R and P, P reads U -- P read U
    # while U was being read again and got False each round, so it was kept False asked after R, True asked first.
    nested = {"R": ["U"], "U": ["A"], "A": ["R", "P"], "P": ["U"]}
    for order in (["R", "P"], ["P", "R"], ["U", "P"], ["A", "P"]):
        values, _reads = _cycle_values(nested, {"A"}, order)
        assert values["P"] is True, order

    quiet = {"A": ["B"], "B": ["A"]}
    values, _reads = _cycle_values(quiet, set(), ["B", "A"])
    assert values == {"B": False, "A": False}

    # Two keys of a cycle read a third: it is read once each time the cycle is read, not once for each reader.
    shared = {"A": ["B", "C"], "B": ["M"], "C": ["M"], "M": ["A"]}
    values, reads = _cycle_values(shared, set(), ["A"])
    assert values == {"A": False}
    assert reads["M"] == reads["A"]

    diamond = {"A": ["B", "C"], "B": ["D"], "C": ["D"], "D": []}
    values, reads = _cycle_values(diamond, set(), ["A", "D"])
    assert values == {"A": False, "D": False}
    assert reads["D"] == 1


#: AZ-5 / AO-1: lists of keys printed through a list appended to and through what a call returns.  The shapes of pin s'
#: misc_standalone_module.updateInFilesReturnPandaIDs (1429-1463, the retry loop and the update cut), TaskBuffer's
#: (1232-1237, its proxy a field here), activator.Activator.run (68-71) and copyArchive main (750-761).
_KEY_LISTS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Files(DBProxy):
    def updateInFilesReturnPandaIDs(self, dataset: str, status: str, fileLFN: str = "") -> list[int]:
        tmp_log = LogWrapper(_logger, f"dataset={dataset}")
        sql0 = "SELECT row_ID,PandaID FROM ATLAS_PANDA.filesTable4 tab WHERE status<>:status AND dispatchDBlock=:dispatchDBlock"
        varMap = {}
        varMap[":status"] = status
        varMap[":dispatchDBlock"] = dataset
        self.cur.execute(sql0, varMap)
        resS = self.cur.fetchall()
        # collect PandaIDs
        retList = []
        for tmpRowID, tmpPandaID in resS:
            # append
            if tmpPandaID not in retList:
                retList.append(tmpPandaID)
        # return
        tmp_log.debug(f"ret={str(retList)}")  # AO_RET
        return retList

    def nothing(self):
        return []


class TaskBuffer:
    def __init__(self, proxy: Files):
        self.proxy = proxy

    def updateInFilesReturnPandaIDs(self, dataset: str, status: str, fileLFN: str = "") -> list[int]:
        proxy = self.proxy
        retList = []
        # query PandaID
        retList = proxy.updateInFilesReturnPandaIDs(dataset, status, fileLFN)
        return retList


class Activator:
    def __init__(self, taskBuffer: TaskBuffer, dataset: str, files: Files):
        self.task_buffer = taskBuffer
        self.dataset = dataset
        self.files = files

    def run(self) -> None:
        tmp_log = LogWrapper(_logger, f"run-{self.dataset}")
        # update input files
        panda_ids = self.task_buffer.updateInFilesReturnPandaIDs(self.dataset, "ready")
        tmp_log.debug(f"IDs: {panda_ids}")  # AO_IDS
        none = self.files.nothing()
        tmp_log.debug(f"none: {none}")  # AO_NONE


def kill_jobs(ids, code):
    return [str(one) for one in ids], code


def keep(ids):
    ids.append(0)


class Stalled(DBProxy):
    def stalled(self):
        tmp_log = LogWrapper(_logger, "<stalled>")
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "defined"})
        res = self.cur.fetchall()
        jobs = []
        if res is not None:
            for (id,) in res:
                jobs.append(id)
        # kill
        if len(jobs):
            kill_jobs(jobs, 2)
            tmp_log.debug(f"reassign stalled defined jobs ({str(jobs)})")  # AZ_JOBS
        kept = []
        for (id,) in res:
            kept.append(id)
        keep(kept)
        tmp_log.debug(f"kept ({str(kept)})")  # AZ_KEPT


def tidy(dn):
    name = dn
    return name


class Shown(DBProxy):
    def ids(self):
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "defined"})
        res = self.cur.fetchall()
        for (pandaID,) in res:
            tidy(pandaID)

    def shown(self, req):
        tmp_log = LogWrapper(_logger, "<shown>")
        user_raw = req.subprocess_env["SSL_CLIENT_S_DN"]
        user_clean = tidy(user_raw)
        tmp_log.debug(f"user {user_clean}")  # R_OTHER
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "running"})
        res = self.cur.fetchall()
        for (pandaID,) in res:
            own = tidy(pandaID)
            tmp_log.debug(f"own {own}")  # R_OWN
"""

_KEY_COMPREHENSIONS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


def kill_jobs(ids, code, keep_unmerged=False):
    return [str(one) for one in ids], code


class Overshoot(DBProxy):
    def overshoot(self, computingSite: str, excess: int):
        tmp_log = LogWrapper(_logger, "<overshoot>")
        jediJobs = "none yet"
        tmp_log.debug(f"before {jediJobs}")
        sql = "SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE computingSite=:computingSite AND rownum<=:nRows"
        self.cur.execute(sql, {":computingSite": computingSite, ":nRows": excess})
        res = self.cur.fetchall()
        jediJobs = [p for (p,) in res]
        tmp_log.debug(f"got {len(jediJobs)} jobs to kill excess={excess}")
        if jediJobs:
            nJob = 100
            iJob = 0
            while iJob < len(jediJobs):
                tmp_log.debug(f"reassignJobs at Nq/Nr overshoot site {computingSite} ({str(jediJobs[iJob : iJob + nJob])})")  # C_SLICE
                kill_jobs(jediJobs[iJob : iJob + nJob], 10, keep_unmerged=True)
                iJob += nJob
        first = jediJobs[0]
        tmp_log.debug(f"first {first}")  # C_ITEM
        texts = {str(p) for (p,) in res}  # C_SET
        tmp_log.debug(f"texts {texts}")
        tmp_log.debug(f"inline {str([p for (p,) in res])}")  # C_INLINE
        gen = (p for (p,) in res)
        tmp_log.debug(f"gen {str(gen)}")  # C_GEN
        if excess:
            mixed = [p for (p,) in res]
        else:
            mixed = str(res)
        tmp_log.debug(f"mixed {str(mixed[:3])}")  # C_MIXED

    def given(self, ids=None):
        tmp_log = LogWrapper(_logger, "<given>")
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "defined"})
        res = self.cur.fetchall()
        if ids is None:
            ids = [p for (p,) in res]
        tmp_log.debug(f"given {str(ids[:3])}")  # C_PARAM
"""


_KEY_LISTS_SPEC = SPEC + """

class FileSpec:
    _attributes = ("row_ID", "PandaID", "status", "dispatchDBlock")
"""


def test_a_list_of_keys_is_read_through_its_return_a_call_reading_it_and_what_the_call_hands_back(tmp_path):
    """updateInFilesReturnPandaIDs prints ``str(retList)`` and returns it: what a caller does with it runs after the
    print, so the list it appends each row's PandaID to is read.  Activator.run prints what the facade returns, the
    proxy's ``retList``: a list of those keys.  copyArchive prints ``str(jobs)`` after handing it to a call that
    changes nothing of it.  A list a call appends to is not read; a call returning only a literal names nothing.  A
    callee's parameter read through its return is what the call read hands it, not what its other callers hand."""
    entities = [
        *ENTITIES,
        EntityNode(name="filestable4", map_id="m", derived_from="v", spec_class="FileSpec", tables=["filesTable4"]),
    ]
    fragment = _build(tmp_path, [], entities=entities, read_rows=True, spec=_KEY_LISTS_SPEC, proxy=PROXY, rows=_KEY_LISTS)
    holes = {
        (hole.expression, hole.line or statement.line): hole
        for node in fragment.function_prints
        for statement in node.statements
        for row in statement.rows
        for hole in row.holes
    }

    def said(expression: str, marker: str) -> tuple[list[str], bool]:
        hole = holes[(expression, _line(_KEY_LISTS, marker))]
        return hole.columns, hole.listed

    assert said("str(retList)", "AO_RET") == (["FileSpec.PandaID"], True)
    assert said("panda_ids", "AO_IDS") == (["FileSpec.PandaID"], True)
    assert said("str(jobs)", "AZ_JOBS") == (["JobSpec.PandaID"], True)
    assert said("str(kept)", "AZ_KEPT") == ([], False)
    assert said("none", "AO_NONE") == ([], False)
    # What tidy returns is what each call hands it: a request's DN here, not the PandaIDs its other callers hand.
    assert said("user_clean", "R_OTHER") == ([], False)
    assert said("own", "R_OWN") == (["JobSpec.PandaID"], False)


def test_a_list_a_comprehension_makes_of_a_loops_element_is_read_as_the_elements_and_so_is_a_slice_of_it(tmp_path):
    """copyArchive prints a slice of ``jediJobs = [p for (p,) in res]``, a select's PandaIDs: the comprehension's
    element is the name its own ``for`` binds, read as a loop's element is, and a slice of a list that only such a
    comprehension makes holds its elements -- several of them, an item one -- whatever the name is bound to on ways
    that do not reach the read.  A set comprehension of the values
    converted is the same, and so is one printed where it is made.  A generator prints no value; a slice of a name
    that is a text on another way is a part of that text, and one of a parameter the callers' value on the way no
    binding is taken: neither is a list of keys."""
    fragment = _build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_KEY_COMPREHENSIONS)
    holes = {
        (hole.expression, hole.line or statement.line): hole
        for node in fragment.function_prints
        for statement in node.statements
        for row in statement.rows
        for hole in row.holes
    }

    def said(expression: str, marker: str) -> tuple[list[str], bool]:
        hole = holes[(expression, _line(_KEY_COMPREHENSIONS, marker))]
        return hole.columns, hole.listed

    assert said("str(jediJobs[iJob:iJob + nJob])", "C_SLICE") == (["JobSpec.PandaID"], True)
    assert said("first", "C_ITEM") == (["JobSpec.PandaID"], False)
    assert said("{str(p) for p, in res}", "C_SET") == (["JobSpec.PandaID"], True)
    assert said("str([p for p, in res])", "C_INLINE") == (["JobSpec.PandaID"], True)
    assert said("str(gen)", "C_GEN") == ([], False)
    assert said("str(mixed[:3])", "C_MIXED") == ([], False)
    assert said("str(ids[:3])", "C_PARAM") == ([], False)


#: E2 (P90's rest): UNMERGED's archiveJob under TaskBuffer.updateJobs and Watcher.run, pasted whole from pin s.
E2_JOBS = UNMERGED + r'''

# E2: TaskBuffer.updateJobs (pin s TaskBuffer.py 614-669) and Watcher (pin s Watcher.py 27-204) as pin s writes
# them, over a DBProxy holding archiveJob above and a stub updateJob that records the job's history.
from contextlib import contextmanager
from typing import Generator


class DBProxy(JobComplexModule):
    def hasDoneEvents(self, jediTaskID, PandaID, job):
        return True

    def updateJob(self, job, inJobsDefined, oldJobStatus=None, extraInfo=None):
        sql = f"UPDATE ATLAS_PANDA.jobsActive4 SET {job.bindUpdateChangesExpression()} WHERE PandaID=:PandaID"
        self.cur.execute(sql, job.valuesMap(onlyChanged=True))
        self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)
        return True


class DBProxyPool:
    @contextmanager
    def get(self) -> Generator[DBProxy, None, None]:
        yield DBProxy()


class TaskBuffer:
    proxyPool: DBProxyPool

    # update overall job information
    def updateJobs(
        self,
        jobs: list[JobSpec],
        inJobsDefined: bool,
        oldJobStatusList: list[str | None] | None = None,
        extraInfo: dict[str, Any] | None = None,
        async_dataset_update: bool = False,
    ) -> list[bool]:
        # get DB proxy
        with self.proxyPool.get() as proxy:
            # loop over all jobs
            returns = []
            for idxJob, job in enumerate(jobs):
                # update DB
                if oldJobStatusList is not None and idxJob < len(oldJobStatusList):
                    oldJobStatus = oldJobStatusList[idxJob]
                else:
                    oldJobStatus = None
                # check for jumbo jobs
                if EventServiceUtils.isJumboJob(job):
                    if job.jobStatus in ["defined", "assigned", "activated"]:
                        pass
                    else:
                        # check if there are done events
                        hasDone = proxy.hasDoneEvents(
                            job.jediTaskID,  # type: ignore[arg-type]  # the id is a column, which is declared optional
                            job.PandaID,  # type: ignore[arg-type]  # the id is a column, which is declared optional
                            job,
                        )
                        if hasDone:
                            job.jobStatus = "finished"  # E2_A2
                        else:
                            if job.pilotErrorCode in [1144, "1144"]:
                                job.jobStatus = "cancelled"
                            else:
                                job.jobStatus = "failed"
                            if job.taskBufferErrorDiag in ["", "NULL", None]:
                                job.taskBufferErrorDiag = f"set {job.jobStatus} since no successful events"
                                job.taskBufferErrorCode = ErrorCode.EC_EventServiceNoEvent
                if job.jobStatus in ["finished", "failed", "cancelled"]:
                    if async_dataset_update and job.jediTaskID not in [None, "NULL"]:
                        async_params = {
                            "exec_order": 0,
                            "PandaID": job.PandaID,
                            "jediTaskID": job.jediTaskID,
                        }
                    else:
                        async_params = None
                    ret = proxy.archiveJob(job, inJobsDefined, extraInfo=extraInfo, async_params=async_params)  # E2_C1
                    if async_params is not None and ret:
                        proxy.async_update_datasets(job.PandaID)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                else:
                    ret = proxy.updateJob(job, inJobsDefined, oldJobStatus=oldJobStatus, extraInfo=extraInfo)  # E2_C2
                returns.append(ret)
        return returns


class Watcher(threading.Thread):
    # constructor
    def __init__(
        self,
        taskBuffer: TaskBuffer,
        pandaID: int,
        single: bool = False,
        sleepTime: int = 360,
        sitemapper: SiteMapper | None = None,
    ) -> None:
        threading.Thread.__init__(self)
        self.pandaID = pandaID
        self.taskBuffer = taskBuffer
        self.sleepTime = sleepTime
        self.single = single
        self.siteMapper = sitemapper
        self.logger = LogWrapper(_logger, str(pandaID))

    # main
    def run(self) -> None:
        try:
            while True:
                self.logger.debug("start")
                # query job
                job = self.taskBuffer.peekJobs(
                    [self.pandaID],
                    fromDefined=False,
                    fromArchived=False,
                    fromWaiting=False,
                )[0]
                # check job status
                if job is None:
                    self.logger.debug("escape : not found")
                    return
                self.logger.debug(f"in {job.jobStatus}")
                if job.jobStatus not in [
                    "running",
                    "sent",
                    "starting",
                    "holding",
                    "stagein",
                    "stageout",
                ]:
                    if job.jobStatus == "transferring" and (job.prodSourceLabel in ["user", "panda"] or job.jobSubStatus not in [None, "NULL", ""]):
                        pass
                    else:
                        self.logger.debug(f"escape : wrong status {job.jobStatus}")
                        return
                # time limit
                timeLimit = naive_utcnow() - datetime.timedelta(minutes=self.sleepTime)
                if job.modificationTime < timeLimit or (job.endTime != "NULL" and job.endTime < timeLimit):
                    self.logger.debug(f"{job.jobStatus} lastmod:{str(job.modificationTime)} endtime:{str(job.endTime)}")
                    destDBList = []
                    if job.jobStatus == "sent":
                        # sent job didn't receive reply from pilot within 30 min
                        job.jobDispatcherErrorCode = ErrorCode.EC_SendError
                        job.jobDispatcherErrorDiag = "Sent job didn't receive reply from pilot within 30 min"
                    elif job.exeErrorDiag == "NULL" and job.pilotErrorDiag == "NULL":
                        # lost heartbeat
                        if job.jobDispatcherErrorDiag == "NULL":
                            if job.endTime == "NULL":
                                # normal lost heartbeat
                                job.jobDispatcherErrorCode = ErrorCode.EC_Watcher
                                job.jobDispatcherErrorDiag = f"lost heartbeat : {str(job.modificationTime)}"
                            else:
                                if job.jobStatus == "holding":
                                    job.jobDispatcherErrorCode = ErrorCode.EC_Holding
                                elif job.jobStatus == "transferring":
                                    job.jobDispatcherErrorCode = ErrorCode.EC_Transferring
                                else:
                                    job.jobDispatcherErrorCode = ErrorCode.EC_Timeout
                                job.jobDispatcherErrorDiag = f"timeout in {job.jobStatus} : last heartbeat at {str(job.endTime)}"
                            # get worker
                            workerSpecs = self.taskBuffer.getWorkersForJob(job.PandaID)
                            if len(workerSpecs) > 0:
                                workerSpec = workerSpecs[0]
                                if workerSpec.status in [
                                    "finished",
                                    "failed",
                                    "cancelled",
                                    "missed",
                                ]:
                                    job.supErrorCode = SupErrors.error_codes["WORKER_ALREADY_DONE"]
                                    job.supErrorDiag = f"worker already {workerSpec.status} at {str(workerSpec.endTime)} with {workerSpec.diagMessage}"
                                    job.supErrorDiag = JobSpec.truncateStringAttr("supErrorDiag", job.supErrorDiag)
                    else:
                        # job recovery failed
                        job.jobDispatcherErrorCode = ErrorCode.EC_Recovery
                        job.jobDispatcherErrorDiag = f"job recovery failed for {self.sleepTime / 60} hours"
                    # set job status
                    job.jobStatus = "failed"  # E2_A1
                    # set endTime for lost heartbeat
                    if job.endTime == "NULL":
                        # normal lost heartbeat
                        job.endTime = job.modificationTime
                    # set files status
                    for file in job.Files:
                        if file.type == "output" or file.type == "log":
                            file.status = "failed"
                            if file.destinationDBlock not in destDBList:
                                destDBList.append(file.destinationDBlock)
                    # event service
                    if EventServiceUtils.isEventServiceJob(job) and not EventServiceUtils.isJobCloningJob(job):
                        eventStat = self.taskBuffer.getEventStat(job.jediTaskID, job.PandaID)
                        # set sub status when no successful events
                        if EventServiceUtils.ST_finished not in eventStat:
                            job.jobSubStatus = "es_heartbeat"
                    # update job
                    self.taskBuffer.updateJobs([job], False)  # E2_C3
                    # start closer
                    if job.jobStatus == "failed":
                        source = "jobDispatcherErrorCode"
                        error_code = job.jobDispatcherErrorCode
                        error_diag = job.jobDispatcherErrorDiag
                        errors = [
                            {
                                "source": source,
                                "error_code": error_code,
                                "error_diag": error_diag,
                            }
                        ]

                        try:
                            self.logger.debug("Watcher will call job_failure_postprocessing")
                            retryModule.job_failure_postprocessing(self.taskBuffer, job.PandaID, errors, job.attemptNr)
                            self.logger.debug("job_failure_postprocessing is back")
                        except Exception as e:
                            self.logger.debug(f"job_failure_postprocessing excepted and needs to be investigated ({e}): {traceback.format_exc()}")

                        # updateJobs was successful and it failed a job with taskBufferErrorCode
                        try:
                            self.logger.debug("Watcher.run will peek the job")
                            job_tmp = self.taskBuffer.peekJobs(
                                [job.PandaID],
                                fromDefined=False,
                                fromArchived=True,
                                fromWaiting=False,
                            )[0]
                            if job_tmp.taskBufferErrorCode:
                                source = "taskBufferErrorCode"
                                error_code = job_tmp.taskBufferErrorCode
                                error_diag = job_tmp.taskBufferErrorDiag
                                errors = [
                                    {
                                        "source": source,
                                        "error_code": error_code,
                                        "error_diag": error_diag,
                                    }
                                ]
                                # only the retry rules here, not the whole postprocessing: the error
                                # classification reads the errors off the job spec rather than from
                                # this list, so the call above has already run it on this same job,
                                # and increase_max_failure() adds one to maxFailure each time
                                self.logger.debug("Watcher.run 2 will call apply_retrial_rules")
                                retryModule.apply_retrial_rules(
                                    self.taskBuffer,
                                    job_tmp,
                                    errors,
                                    job_tmp.attemptNr,
                                )
                                self.logger.debug("apply_retrial_rules 2 is back")
                        except IndexError:
                            pass
                        except Exception as e:
                            self.logger.error(f"apply_retrial_rules 2 excepted and needs to be investigated ({e}): {traceback.format_exc()}")

                        cThr = Closer(self.taskBuffer, destDBList, job)
                        cThr.run()
                    self.logger.debug("done")
                    return
                # single action
                if self.single:
                    return
                # sleep
                time.sleep(60 * self.sleepTime)
        except Exception as e:
            self.logger.error(f"run() : {str(e)} {traceback.format_exc()}")
            return
'''


def _e2_fragment(text: str, where: Path, marker: str, owner: str) -> MapFragment:
    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    archived = EntityNode(name="jobsarchived4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsArchived4"])
    return _build(where, [("e2", owner, marker, "JobSpec.jobStatus")], [*ENTITIES, defined, archived], spec=SPEC, e2=text)


def _e2_pairs(text: str, where: Path, marker: str, owner: str) -> dict[int, HistoryPair]:
    fragment = _e2_fragment(text, where, marker, owner)
    return {one.call: one for one in _branch(fragment, marker).history or [] if one.level == 0}


def _e2_variant(old: str, new: str) -> str:
    assert E2_JOBS.count(old) == 1, old
    return E2_JOBS.replace(old, new)


def test_a_one_element_display_hands_its_object_whole_to_the_loop_over_it(tmp_path: Path) -> None:
    """E2 (P90's rest): Watcher.run's ``job.jobStatus = "failed"`` and ``self.taskBuffer.updateJobs([job], False)``
    as pin s writes them (Watcher.py 117 / 135): updateJobs binds each element of ``jobs`` in turn (``for idxJob, job
    in enumerate(jobs)``), the display's one element is the arm's job, and archiveJob records ``job.PandaID``: the
    row is the arm's.  Not where the display holds another element, nor where updateJobs changes the list first."""
    call = _line(E2_JOBS, "E2_C3")
    pair = _e2_pairs(E2_JOBS, tmp_path, "E2_A1", "Watcher.run")[call]
    assert (pair.order, pair.row, pair.same_why) == ("after", HISTORY_ROW_SAME, "")
    assert pair.taken
    for name, text in (
        ("two", _e2_variant("self.taskBuffer.updateJobs([job], False)", "self.taskBuffer.updateJobs([job, self.other], False)")),
        (
            "changed",
            _e2_variant(
                "            returns = []\n            for idxJob, job in enumerate(jobs):",
                "            returns = []\n            jobs.append(self.other)\n            for idxJob, job in enumerate(jobs):",
            ),
        ),
    ):
        pair = _e2_pairs(text, tmp_path / name, "E2_A1", "Watcher.run")[_line(text, "E2_C3")]
        assert (pair.row, pair.same_why.startswith("handed as jobs[0]")) == (HISTORY_ROW_CAN, True), name


BAG_JOBS = E2_JOBS + r'''

# BAG: setupper.update_jobs (pin s setupper.py 144-226) as pin s writes it; a loop putting each job in a list it hands
# whole after the loop (datasetManager's FinisherThr.run, 660-761); a list handed on whole by a callee
# (subscribe_dispatch_data_block 1105-1111, update_failed_jobs 79-85); jobs sorted into two lists, a ``continue``
# after the first (correct_lfn 1242-1270); and an ``if`` / ``else`` each handing the job.


class Setupper:
    task_buffer: TaskBuffer

    def update_jobs(self, job_list: list[JobSpec], tmp_log: Any) -> None:
        update_jobs: list[Any] = []
        failed_jobs: list[Any] = []
        activate_jobs: list[Any] = []
        waiting_jobs: list[Any] = []
        for job in job_list:
            if job.jobStatus in ["failed", "cancelled"]:
                failed_jobs.append(job)
            elif job.jobStatus == "waiting":
                waiting_jobs.append(job)
            elif job.dispatchDBlock == "NULL":
                activate_jobs.append(job)
            else:
                job.jobStatus = "assigned"  # BAG_A1
                update_jobs.append(job)
        new_update_jobs = []
        n_finished = 0
        for job in update_jobs:
            if job.notDiscardEvents() and job.allOkEvents() and not EventServiceUtils.isEventServiceMerge(job):  # BAG_T1
                self.task_buffer.updateJobs([job], True)  # BAG_C1
                job.jobStatus = "finished"
                self.task_buffer.updateJobs([job], True)  # BAG_C2
                n_finished += 1
            else:
                new_update_jobs.append(job)
        update_jobs = new_update_jobs
        tmp_log.debug(f"# of updated jobs : {len(update_jobs)}")
        self.task_buffer.updateJobs(update_jobs, True)  # BAG_C3
        self.task_buffer.updateJobs(failed_jobs, True)
        del update_jobs
        del failed_jobs


class FinisherThr:
    def run(self, taskBuffer: TaskBuffer, jobs: list[JobSpec], late: bool) -> None:
        upJobs = []
        for job in jobs:
            if job is None or job.jobStatus == "unknown":
                continue
            if late:
                job.jobStatus = "failed"  # BAG_A2
            upJobs.append(job)
        taskBuffer.updateJobs(upJobs, False)  # BAG_C4


class Plugin:
    task_buffer: TaskBuffer

    def update_failed_jobs(self, jobs: list[JobSpec]) -> None:
        for job in jobs:
            for file in job.Files:
                if file.type in ["output", "log"]:
                    file.status = "failed"
        self.task_buffer.updateJobs(jobs, True)

    def subscribe(self, jobs: list[JobSpec], errors: dict[str, str]) -> None:
        failed_jobs = []
        for job in jobs:
            if errors.get(job.dispatchDBlock):
                job.jobStatus = "failed"  # BAG_A3
                failed_jobs.append(job)
        self.update_failed_jobs(failed_jobs)  # BAG_C5

    def sort(self, jobs: list[JobSpec], missing: set[str]) -> None:
        jobs_failed = []
        jobs_waiting = []
        for job in jobs:
            is_failed = False
            if job.dispatchDBlock in missing:
                job.jobStatus = "failed"  # BAG_A4
                jobs_failed.append(job)
                is_failed = True
            if is_failed:
                continue
            jobs_waiting.append(job)
        self.task_buffer.updateJobs(jobs_waiting, False)  # BAG_C6
        self.update_failed_jobs(jobs_failed)  # BAG_C7

    def either(self, job: JobSpec, flag: bool) -> None:
        job.jobStatus = "closed"  # BAG_A5
        if flag:
            self.task_buffer.updateJobs([job], True)  # BAG_C8
        else:
            self.task_buffer.updateJobs([job], False)  # BAG_C9
'''


def _bag_variant(old: str, new: str) -> str:
    assert BAG_JOBS.count(old) == 1, old
    return BAG_JOBS.replace(old, new)


def test_an_object_a_list_holds_is_the_row_of_each_call_the_list_or_its_element_is_handed(tmp_path: Path) -> None:
    """BAG (the querier's NJ-defined-stuck ask): setupper.update_jobs' 174 puts the job in update_jobs (175); the
    turn of 204's loop holding it hands ``[job]`` at 207 and 210 under 205's ``if``, or puts it in new_update_jobs
    (213), which 214 names update_jobs and 221 hands whole to updateJobs.  Each of the three writes the arm's row on
    its way, none on every way alone, and together they make up every way (taken_with).  A list a loop fills and the
    caller hands whole after it is taken, as is one a callee hands on whole; a list the arm's turn never fills
    (``continue`` first) is not the arm's, and an ``if`` and its ``else`` each handing the job cover too."""
    t1, c1, c2, c3 = (_line(BAG_JOBS, one) for one in ("BAG_T1", "BAG_C1", "BAG_C2", "BAG_C3"))
    pairs = _e2_pairs(BAG_JOBS, tmp_path / "uj", "BAG_A1", "Setupper.update_jobs")
    for call, others in ((c1, [c3]), (c2, [c3]), (c3, [c1, c2])):
        pair = pairs[call]
        assert (pair.row, pair.same_why, pair.taken, pair.taken_with) == (HISTORY_ROW_SAME, "", False, others), call
        assert (pair.taken_if_landed, pair.taken_if_changed) == (False, False), call
        assert [one.rpartition(" is ")[2] for one in pair.taken_tests if one.startswith(f"pkg/e2.py:{t1} ")] == [
            "False",
            "True",
        ], call
    assert [step.split(" ", 2)[1] for step in pairs[c3].row_via[:5]] == ["fill", "element", "fill", "alias", "->"]

    finisher = _e2_pairs(BAG_JOBS, tmp_path / "fin", "BAG_A2", "FinisherThr.run")[_line(BAG_JOBS, "BAG_C4")]
    assert (finisher.row, finisher.taken, finisher.taken_with) == (HISTORY_ROW_SAME, True, [])
    handed_on = _e2_pairs(BAG_JOBS, tmp_path / "sub", "BAG_A3", "Plugin.subscribe")[_line(BAG_JOBS, "BAG_C5")]
    assert (handed_on.row, handed_on.taken) == (HISTORY_ROW_SAME, True)
    sorted_out = _e2_pairs(BAG_JOBS, tmp_path / "sort", "BAG_A4", "Plugin.sort")
    assert (sorted_out[_line(BAG_JOBS, "BAG_C7")].row, sorted_out[_line(BAG_JOBS, "BAG_C7")].taken) == (
        HISTORY_ROW_SAME,
        True,
    )
    assert sorted_out[_line(BAG_JOBS, "BAG_C6")].row == HISTORY_ROW_CAN
    c8, c9 = _line(BAG_JOBS, "BAG_C8"), _line(BAG_JOBS, "BAG_C9")
    either = _e2_pairs(BAG_JOBS, tmp_path / "either", "BAG_A5", "Plugin.either")
    assert [(either[one].row, either[one].taken, either[one].taken_with) for one in (c8, c9)] == [
        (HISTORY_ROW_SAME, False, [c9]),
        (HISTORY_ROW_SAME, False, [c8]),
    ]

    # The calls covering together name each other (history-pairs-resolve), and a one-sided name fails it.
    fragment = _e2_fragment(BAG_JOBS, tmp_path / "gate", "BAG_A1", "Setupper.update_jobs")
    assert history_pairs_resolve(fragment).passed
    (last,) = [one for one in _branch(fragment, "BAG_A1").history or [] if one.level == 0 and one.call == c3]
    last.taken_with = [c1]
    assert [failure.rpartition(": ")[2] for failure in history_pairs_resolve(fragment).failures] == [
        f"taken_with {c3} is no same pair of the arm naming it back"
    ]


def test_an_object_a_list_holds_is_not_the_row_where_the_list_is_cut_or_its_loop_may_leave_early(
    tmp_path: Path,
) -> None:
    """BAG: the same lists, the row read ``can`` again -- and no call covering with another -- where the list loses
    an element on the way (``pop``), is handed where it may (a call of the corpus), a loop over it may end before the
    object's turn (``break``), or the turn never puts it in the list 221 hands (the ``else`` left empty)."""
    for name, text, marker, owner, calls in (
        (
            "pop",
            _bag_variant("        taskBuffer.updateJobs(upJobs, False)", "        upJobs.pop()\n        taskBuffer.updateJobs(upJobs, False)"),
            "BAG_A2",
            "FinisherThr.run",
            ["BAG_C4"],
        ),
        (
            "handed",
            _bag_variant(
                "        self.update_failed_jobs(failed_jobs)  # BAG_C5",
                "        self.sort(failed_jobs, set())\n        self.update_failed_jobs(failed_jobs)  # BAG_C5",
            ),
            "BAG_A3",
            "Plugin.subscribe",
            ["BAG_C5"],
        ),
        (
            "break",
            _bag_variant("                n_finished += 1\n", "                n_finished += 1\n                if n_finished > 3:\n                    break\n"),
            "BAG_A1",
            "Setupper.update_jobs",
            ["BAG_C1", "BAG_C2", "BAG_C3"],
        ),
    ):
        pairs = _e2_pairs(text, tmp_path / name, marker, owner)
        for call in calls:
            pair = pairs[_line(text, call)]
            assert (pair.row, pair.taken_with) == (HISTORY_ROW_CAN, []), (name, call)
    two_ifs = _bag_variant("        else:\n            self.task_buffer.updateJobs([job], False)  # BAG_C9",
                           "        if job.computingSite:\n            self.task_buffer.updateJobs([job], False)  # BAG_C9")
    pairs = _e2_pairs(two_ifs, tmp_path / "two_ifs", "BAG_A5", "Plugin.either")
    assert [pairs[_line(two_ifs, one)].taken_with for one in ("BAG_C8", "BAG_C9")] == [[], []]
    empty = _bag_variant("                new_update_jobs.append(job)\n", "                pass\n")
    pairs = _e2_pairs(empty, tmp_path / "empty", "BAG_A1", "Setupper.update_jobs")
    assert [pairs[_line(empty, one)].taken_with for one in ("BAG_C1", "BAG_C2")] == [[], []]
    assert pairs[_line(empty, "BAG_C3")].row != HISTORY_ROW_SAME


def test_an_attribute_the_arm_sets_to_a_literal_decides_the_test_on_it_after_the_arm(tmp_path: Path) -> None:
    """E2 (P90's rest, BL's T3 for this shape): TaskBuffer.updateJobs' ``job.jobStatus = "finished"`` (pin s 645)
    decides ``if job.jobStatus in ["finished", "failed", "cancelled"]:`` toward archiveJob at 663: that pair is taken,
    and updateJob at 667, on the other side, runs on no way from the arm -- no pair.  Not where a call handed the job
    runs between the arm and the test: it may set the attribute."""
    archive, update = _line(E2_JOBS, "E2_C1"), _line(E2_JOBS, "E2_C2")
    pairs = _e2_pairs(E2_JOBS, tmp_path, "E2_A2", "TaskBuffer.updateJobs")
    assert sorted(pairs) == [archive]
    pair = pairs[archive]
    assert (pair.row, pair.taken, pair.taken_if_landed, pair.taken_if_changed) == (HISTORY_ROW_SAME, True, True, True)
    text = _e2_variant(
        '                            job.jobStatus = "finished"  # E2_A2\n',
        '                            job.jobStatus = "finished"  # E2_A2\n                            proxy.checkClonedJob(job)\n',
    )
    archive, update = _line(text, "E2_C1"), _line(text, "E2_C2")
    pairs = _e2_pairs(text, tmp_path / "call", "E2_A2", "TaskBuffer.updateJobs")
    assert sorted(pairs) == [archive, update]
    assert (pairs[archive].taken, pairs[update].taken) == (False, False)


#: E2: a caller's call on the way to the arm binds a name the test after it reads.
E2_REBOUND = """\
from pkg.spec import JobSpec


class DBProxy:
    def note_change(self, panda_id, status):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": panda_id, ":jobStatus": status})

    def make(self, job: JobSpec) -> JobSpec:
        job.jobStatus = "closed"  # RB_ARM
        return job

    def outer(self, job: JobSpec):
        made = None
        made = self.make(job)  # RB_UP
        if not made:
            self.note_change(job.PandaID, job.jobStatus)  # RB_H1
"""


def test_a_name_the_point_binds_again_holds_no_literal_it_held_before(tmp_path: Path) -> None:
    """JediJobGeneratorMsgProcPlugin.process's shape (pin s 82 / 110-111): ``taskSpec = None``, then the call on the
    way to the arm binds it again (``_, taskSpec = self.tbIF.getTaskWithID_JEDI(task_id)``) -- ``if not taskSpec:``
    after it is not decided by the ``None`` held before: the pair under it is kept and not taken."""
    fragment = _build(tmp_path, [("rebound", "DBProxy.make", "RB_ARM", "JobSpec.jobStatus")], spec=SPEC, rebound=E2_REBOUND)
    (pair,) = [one for one in _branch(fragment, "RB_ARM").history or [] if one.call == _line(E2_REBOUND, "RB_H1")]
    assert (pair.level, pair.point, pair.taken) == (1, _line(E2_REBOUND, "RB_UP"), False)


#: T3b (BL T3, P90): retryTask_JEDI as pin s writes it (task_complex_module.py 4862-5419), with a history writer
#: stub; its arms bind ``newTaskStatus = taskOldStatus`` and ``newTaskStatus = "exhausted"`` before the record tests.
T3B_RETRY = r'''
from typing import Any

from pkg.proxy import DBProxy


class JediTaskSpec:
    _attributes = ("jediTaskID", "status")


class Retry(DBProxy):
    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": None})

    def retryTask_JEDI(
        self,
        jediTaskID: int,
        commStr: str,
        maxAttempt: int = 5,
        useCommit: bool = True,
        statusCheck: bool = True,
        retryChildTasks: bool = True,
        discardEvents: bool = False,
        release_unstaged: bool = False,
        keep_share_priority: bool = False,
        ignore_hard_exhausted: bool = False,
    ) -> tuple[bool | None, str | None, list[int]]:
        comment = " /* JediDBProxy.retryTask_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"jediTaskID={jediTaskID}")
        tmpLog.debug(
            f"start command={commStr} retry_child={retryChildTasks} discard_events={discardEvents} release_unstaged={release_unstaged} keep_share_priority={keep_share_priority} ignore_hard_exhausted={ignore_hard_exhausted}"
        )
        newTaskStatus = None
        retried_tasks: list[Any] = []
        # check command
        if commStr not in ["retry", "incexec"]:
            tmpLog.debug(f"unknown command={commStr}")
            return False, None, retried_tasks
        try:
            # sql to retry files without maxFailure
            sqlRFO = f"UPDATE {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlRFO += "SET maxAttempt=maxAttempt+:maxAttempt,proc_status=:proc_status "
            sqlRFO += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status "
            sqlRFO += "AND keepTrack=:keepTrack AND maxAttempt IS NOT NULL AND maxAttempt<=attemptNr AND maxFailure IS NULL "
            # sql to retry files with maxFailure
            sqlRFF = f"UPDATE {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlRFF += "SET maxAttempt=maxAttempt+:maxAttempt,maxFailure=maxFailure+:maxAttempt,proc_status=:proc_status "
            sqlRFF += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status "
            sqlRFF += "AND keepTrack=:keepTrack AND maxAttempt IS NOT NULL AND maxFailure IS NOT NULL AND (maxAttempt<=attemptNr OR maxFailure<=failedAttempt) "
            # sql to reset ramCount
            sqlRRC = f"UPDATE {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlRRC += "SET ramCount=0 "
            sqlRRC += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status "
            sqlRRC += "AND keepTrack=:keepTrack "
            # sql to count unprocessed files
            sqlCU = f"SELECT COUNT(*) FROM {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlCU += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status "
            sqlCU += "AND keepTrack=:keepTrack AND maxAttempt IS NOT NULL AND maxAttempt>attemptNr "
            sqlCU += "AND (maxFailure IS NULL OR maxFailure>failedAttempt) "
            # sql to count failed files
            sqlCF = f"SELECT COUNT(*) FROM {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlCF += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status "
            sqlCF += "AND keepTrack=:keepTrack AND ((maxAttempt IS NOT NULL AND maxAttempt<=attemptNr) "
            sqlCF += "OR (maxFailure IS NOT NULL AND maxFailure<=failedAttempt)) "
            # sql to retry/incexecute datasets
            sqlRD = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlRD += (
                "SET status=:status,"
                "nFilesUsed=(CASE WHEN nFilesUsed-:nDiff-:nRun > 0 THEN nFilesUsed-:nDiff-:nRun ELSE 0 END),"
                "nFilesFailed=(CASE WHEN nFilesFailed-:nDiff > 0 THEN nFilesFailed-:nDiff ELSE 0 END) "
            )
            sqlRD += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
            # sql to reset lost files in datasets
            sqlRL = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlRL += "SET nFiles=nFiles+nFilesMissing,nFilesToBeUsed=nFilesToBeUsed+nFilesMissing,nFilesMissing=0 "
            sqlRL += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
            # sql to update task status
            sqlUTB = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlUTB += "SET status=:status,oldStatus=NULL,modificationtime=:updateTime,errorDialog=:errorDialog,stateChangeTime=CURRENT_DATE "
            sqlUTB += "WHERE jediTaskID=:jediTaskID "
            sqlUTN = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlUTN += "SET status=:status,oldStatus=NULL,modificationtime=:updateTime,errorDialog=:errorDialog,"
            sqlUTN += "stateChangeTime=CURRENT_DATE,startTime=NULL,attemptNr=attemptNr+1,frozenTime=NULL "
            if not keep_share_priority:
                sqlUTN += ",currentPriority=taskPriority "
            sqlUTN += "WHERE jediTaskID=:jediTaskID "
            # sql to update DEFT task status
            sqlTT = f"UPDATE {panda_config.schemaDEFT}.T_TASK "
            sqlTT += "SET status=:status,timeStamp=CURRENT_DATE,start_time=NULL "
            sqlTT += "WHERE taskID=:jediTaskID AND start_time IS NOT NULL "
            # sql to discard events
            sqlDE = f"UPDATE {panda_config.schemaJEDI}.JEDI_Events "
            sqlDE += "SET status=:newStatus "
            sqlDE += "WHERE jediTaskID=:jediTaskID "
            sqlDE += "AND status IN (:esFinished,:esDone) "
            # sql to reset running files
            sqlRR = f"UPDATE {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlRR += "SET status=:newStatus,attemptNr=attemptNr+1,maxAttempt=maxAttempt+:maxAttempt,proc_status=:proc_status "
            sqlRR += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status IN (:oldStatus1,:oldStatus2) "
            sqlRR += "AND keepTrack=:keepTrack AND maxAttempt IS NOT NULL "
            # sql to update output/lib/log datasets
            sqlUO = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlUO += "SET status=:status "
            sqlUO += "WHERE jediTaskID=:jediTaskID AND type IN (:type1,:type2,:type3) "
            # start transaction
            if useCommit:
                self.conn.begin()
            self.cur.arraysize = 100000
            # check task status
            varMap: dict[str, Any] = {}
            varMap[":jediTaskID"] = jediTaskID
            sqlTK = f"SELECT status,oldStatus,attemptNr,prodSourceLabel FROM {panda_config.schemaJEDI}.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE "
            self.cur.execute(sqlTK + comment, varMap)
            resTK = self.cur.fetchone()
            if resTK is None:
                # task not found
                msgStr = "task not found"
                tmpLog.debug(msgStr)
            else:
                # check task status
                taskStatus, taskOldStatus, task_attempt_number, prod_source_label = resTK
                # limits for attempt
                task_max_attempt = self.getConfigValue("retry_task", f"TASK_MAX_ATTEMPT_{prod_source_label}", "jedi")
                job_max_attempt = self.getConfigValue("retry_task", f"JOB_MAX_ATTEMPT_{prod_source_label}", "jedi")
                max_job_failure_rate = self.getConfigValue("retry_task", f"MAX_JOB_FAILURE_RATE_{prod_source_label}", "jedi")
                max_failed_hep_score_rate = self.getConfigValue("retry_task", f"MAX_FAILED_HEP_SCORE_RATE_{prod_source_label}", "jedi")
                max_failed_hep_score_hours = self.getConfigValue("retry_task", f"MAX_FAILED_HEP_SCORE_HOURS_{prod_source_label}", "jedi")
                min_cpu_efficiency = self.getConfigValue("retry_task", f"MIN_CPU_EFFICIENCY_{prod_source_label}", "jedi")
                newTaskStatus = None
                newErrorDialog = None
                if taskOldStatus == "done" and commStr == "retry" and statusCheck:
                    # no retry for finished task
                    msgStr = f"no {commStr} for task in {taskOldStatus} status"
                    tmpLog.debug(msgStr)
                    newTaskStatus = taskOldStatus  # T3B_A1
                    newErrorDialog = msgStr
                elif taskOldStatus not in JediTaskSpec.statusToIncexec() and statusCheck:
                    # only tasks in a relevant final status
                    msgStr = f"no {commStr} since not in relevant final status ({taskOldStatus})"
                    tmpLog.debug(msgStr)
                    newTaskStatus = taskOldStatus
                    newErrorDialog = msgStr
                else:
                    # get failure metrics
                    failure_metrics = get_metrics_module(self).get_task_failure_metrics(jediTaskID, False)
                    # get scout metrics
                    try:
                        scout_metics_ok, scout_metrics, scout_metrics_extra = get_task_utils_module(self).getScoutJobData_JEDI(jediTaskID)
                    except Exception as e:
                        tmpLog.debug(f"Failed to get scout metrics: {str(e)} {traceback.format_exc()}")
                        scout_metics_ok = False
                        scout_metrics_extra = {}
                    # check max attempts
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    sqlMAX = "SELECT MAX(c.maxAttempt) "
                    sqlMAX += "FROM {0}.JEDI_Datasets d, {0}.JEDI_Dataset_Contents c ".format(panda_config.schemaJEDI)
                    sqlMAX += "WHERE c.jediTaskID=d.jediTaskID AND c.datasetID=d.datasetID "
                    sqlMAX += f"AND d.jediTaskID=:jediTaskID AND d.type IN ({INPUT_TYPES_var_str}) "
                    varMap.update(INPUT_TYPES_var_map)
                    self.cur.execute(sqlMAX + comment, varMap)
                    resMAX = self.cur.fetchone()
                    if (
                        not ignore_hard_exhausted
                        and task_max_attempt is not None
                        and task_attempt_number is not None
                        and task_attempt_number >= task_max_attempt > 0
                    ):
                        # too many attempts
                        msg_str = (
                            f"This task can no longer continue following the retry attempt because too many task attempts "
                            f"more than {task_max_attempt} are forbidden. No further retries are accepted."
                        )
                        tmpLog.debug(msg_str)
                        newTaskStatus = "exhausted"  # T3B_A2
                        newErrorDialog = msg_str
                    elif (
                        not ignore_hard_exhausted
                        and max_failed_hep_score_hours is not None
                        and failure_metrics
                        and failure_metrics["failed_hep_score_hour"] is not None
                        and failure_metrics["failed_hep_score_hour"] >= max_failed_hep_score_hours > 0
                    ):
                        # failed HEP score hours are too large
                        msg_val: Any = str(failure_metrics["failed_hep_score_hour"])
                        msg_str = (
                            f"This task can no longer continue following the retry attempt because HEP score hours used by failed jobs "
                            f"({msg_val} hours) exceed {max_failed_hep_score_hours} hours. No further retries are accepted."
                        )
                        tmpLog.debug(msg_str)
                        newTaskStatus = "exhausted"
                        newErrorDialog = msg_str
                    elif (
                        not ignore_hard_exhausted
                        and max_failed_hep_score_rate is not None
                        and failure_metrics
                        and failure_metrics["failed_hep_score_ratio"] is not None
                        and failure_metrics["failed_hep_score_ratio"] >= max_failed_hep_score_rate > 0
                    ):
                        # failed HEP score hours are too large
                        msg_val = str(failure_metrics["failed_hep_score_ratio"])
                        msg_str = (
                            f"This task can no longer continue following the retry attempt because failed/total HEP score rate "
                            f"({msg_val}) exceeds {max_failed_hep_score_rate}. No further retries are accepted."
                        )
                        tmpLog.debug(msg_str)
                        newTaskStatus = "exhausted"
                        newErrorDialog = msg_str
                    elif (
                        not ignore_hard_exhausted
                        and max_job_failure_rate is not None
                        and failure_metrics
                        and failure_metrics["single_failure_rate"] is not None
                        and failure_metrics["single_failure_rate"] >= max_job_failure_rate > 0
                    ):
                        # high failure rate
                        msg_val = str(failure_metrics["single_failure_rate"])
                        msg_str = (
                            f"This task can no longer continue following the retry attempt because single job failure rate "
                            f"({msg_val}) is higher than {max_job_failure_rate}. No further retries are accepted."
                        )
                        tmpLog.debug(msg_str)
                        newTaskStatus = "exhausted"
                        newErrorDialog = msg_str
                    elif (
                        not ignore_hard_exhausted
                        and job_max_attempt is not None
                        and resMAX is not None
                        and resMAX[0] is not None
                        and resMAX[0] >= job_max_attempt
                    ):
                        # too many job attempts
                        msgStr = f"{commStr} was rejected due to too many attempts ({resMAX[0]} >= {job_max_attempt}) for some jobs"
                        tmpLog.debug(msgStr)
                        newTaskStatus = taskOldStatus
                        newErrorDialog = msgStr
                    elif (
                        not ignore_hard_exhausted
                        and min_cpu_efficiency is not None
                        and scout_metics_ok
                        and scout_metrics_extra.get("minCpuEfficiency") is not None
                        and min_cpu_efficiency > scout_metrics_extra.get("minCpuEfficiency")
                    ):
                        # inefficient CPU usage
                        msg_val = scout_metrics_extra.get("minCpuEfficiency")
                        msg_str = (
                            f"This task can no longer continue following the retry attempt because average CPU efficiency across finished jobs "
                            f"({msg_val}%) is less than {min_cpu_efficiency}%. No further retries are accepted."
                        )
                        tmpLog.debug(msg_str)
                        newTaskStatus = "exhausted"
                        newErrorDialog = msg_str
                    else:
                        # get input datasets
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        sqlDS = "SELECT datasetID,masterID,nFiles,nFilesFinished,nFilesFailed,nFilesUsed,status,state,type,datasetName,nFilesMissing "
                        sqlDS += f"FROM {panda_config.schemaJEDI}.JEDI_Datasets "
                        sqlDS += "WHERE jediTaskID=:jediTaskID "
                        sqlDS += f"AND type IN ({INPUT_TYPES_var_str}) "
                        varMap.update(INPUT_TYPES_var_map)
                        self.cur.execute(sqlDS + comment, varMap)
                        resDS = self.cur.fetchall()
                        changedMasterList = []
                        secMap: dict[str, Any] = {}
                        for (
                            datasetID,
                            masterID,
                            nFiles,
                            nFilesFinished,
                            nFilesFailed,
                            nFilesUsed,
                            status,
                            state,
                            datasetType,
                            datasetName,
                            nFilesMissing,
                        ) in resDS:
                            if masterID is not None:
                                if state not in [None, ""]:
                                    # keep secondary dataset info
                                    if masterID not in secMap:
                                        secMap[masterID] = []
                                    secMap[masterID].append((datasetID, nFilesFinished, status, state, datasetType))
                                    # update dataset
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":nDiff"] = 0
                                    varMap[":nRun"] = 0
                                    varMap[":status"] = "ready"
                                    tmpLog.debug(f"set status={varMap[':status']} for 2nd datasetID={datasetID}")
                                    self.cur.execute(sqlRD + comment, varMap)
                                else:
                                    # set dataset status to defined to trigger file lookup when state is not set
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":nDiff"] = 0
                                    varMap[":nRun"] = 0
                                    varMap[":status"] = "defined"
                                    tmpLog.debug(f"set status={varMap[':status']} for 2nd datasetID={datasetID}")
                                    self.cur.execute(sqlRD + comment, varMap)
                            else:
                                # set done if no more try is needed
                                if nFiles == nFilesFinished and status == "failed":
                                    # update dataset
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":nDiff"] = 0
                                    varMap[":nRun"] = 0
                                    varMap[":status"] = "done"
                                    tmpLog.debug(f"set status={varMap[':status']} for datasetID={datasetID}")
                                    self.cur.execute(sqlRD + comment, varMap)
                                # no retry if master dataset successfully finished
                                if commStr == "retry" and nFiles == nFilesFinished:
                                    tmpLog.debug(f"no {commStr} for datasetID={datasetID} : nFiles==nFilesFinished")
                                    continue
                                # count unprocessed files
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":status"] = "ready"
                                varMap[":keepTrack"] = 1
                                self.cur.execute(sqlCU + comment, varMap)
                                (nUnp,) = self.cur.fetchone()
                                # update files
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":status"] = "ready"
                                varMap[":proc_status"] = "ready"
                                varMap[":maxAttempt"] = maxAttempt
                                varMap[":keepTrack"] = 1
                                nDiff = 0
                                self.cur.execute(sqlRFO + comment, varMap)
                                nDiff += self.cur.rowcount
                                self.cur.execute(sqlRFF + comment, varMap)
                                nDiff += self.cur.rowcount
                                # reset running files
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":oldStatus1"] = "picked"
                                if taskOldStatus == "exhausted":
                                    varMap[":oldStatus2"] = "dummy"
                                else:
                                    varMap[":oldStatus2"] = "running"
                                varMap[":newStatus"] = "ready"
                                varMap[":proc_status"] = "ready"
                                varMap[":keepTrack"] = 1
                                varMap[":maxAttempt"] = maxAttempt
                                self.cur.execute(sqlRR + comment, varMap)
                                nRun = self.cur.rowcount
                                # reset ramCount
                                if commStr == "incexec":
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":status"] = "ready"
                                    varMap[":keepTrack"] = 1
                                    self.cur.execute(sqlRRC + comment, varMap)
                                    # reset lost files
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":oldStatus1"] = "lost"
                                    varMap[":oldStatus2"] = "missing"
                                    varMap[":newStatus"] = "ready"
                                    varMap[":proc_status"] = "ready"
                                    varMap[":keepTrack"] = 1
                                    varMap[":maxAttempt"] = maxAttempt
                                    self.cur.execute(sqlRR + comment, varMap)
                                    nLost = self.cur.rowcount
                                    if nLost > 0 and nFilesMissing:
                                        varMap = {}
                                        varMap[":jediTaskID"] = jediTaskID
                                        varMap[":datasetID"] = datasetID
                                        self.cur.execute(sqlRL + comment, varMap)
                                        tmpLog.debug(f"reset nFilesMissing for datasetID={datasetID}")
                                # no retry if no failed files
                                if commStr == "retry" and nDiff == 0 and nUnp == 0 and nRun == 0 and state != "mutable":
                                    tmpLog.debug(f"no {commStr} for datasetID={datasetID} : nDiff/nReady/nRun=0")
                                    continue
                                # count failed files which could be screwed up when files are lost
                                if nDiff == 0 and nRun == 0 and nFilesUsed <= (nFilesFinished + nFilesFailed):
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":status"] = "ready"
                                    varMap[":keepTrack"] = 1
                                    self.cur.execute(sqlCF + comment, varMap)
                                    (newNumFailed,) = self.cur.fetchone()
                                    nDiff = nFilesFailed - newNumFailed
                                    tmpLog.debug(f"got nFilesFailed={newNumFailed} while {nFilesFailed} in DB for datasetID={datasetID}")
                                # update dataset
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":nDiff"] = nDiff
                                varMap[":nRun"] = nRun
                                if commStr == "retry":
                                    varMap[":status"] = "ready"
                                    tmpLog.debug(f"set status={varMap[':status']} for datasetID={datasetID} diff={nDiff}")
                                elif commStr == "incexec":
                                    varMap[":status"] = "toupdate"
                                self.cur.execute(sqlRD + comment, varMap)
                                # collect masterIDs
                                changedMasterList.append(datasetID)
                                # release unstaged
                                if release_unstaged:
                                    get_task_utils_module(self).updateInputDatasetsStaged_JEDI(
                                        jediTaskID, datasetName.split(":")[0], [datasetName.split(":")[-1]], use_commit=False, by="retry"
                                    )
                        # update secondary
                        for masterID in changedMasterList:
                            # no secondary
                            if masterID not in secMap:
                                continue
                            # loop over all datasets
                            for datasetID, nFilesFinished, status, state, datasetType in secMap[masterID]:
                                # update files
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":status"] = "ready"
                                varMap[":proc_status"] = "ready"
                                varMap[":maxAttempt"] = maxAttempt
                                varMap[":keepTrack"] = 1
                                nDiff = 0
                                self.cur.execute(sqlRFO + comment, varMap)
                                nDiff += self.cur.rowcount
                                self.cur.execute(sqlRFF + comment, varMap)
                                nDiff += self.cur.rowcount
                                # reset running files
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":oldStatus1"] = "picked"
                                if taskOldStatus == "exhausted":
                                    varMap[":oldStatus2"] = "dummy"
                                else:
                                    varMap[":oldStatus2"] = "running"
                                varMap[":newStatus"] = "ready"
                                varMap[":proc_status"] = "ready"
                                varMap[":keepTrack"] = 1
                                varMap[":maxAttempt"] = maxAttempt
                                self.cur.execute(sqlRR + comment, varMap)
                                nRun = self.cur.rowcount
                                # reset ramCount
                                if commStr == "incexec":
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":status"] = "ready"
                                    varMap[":keepTrack"] = 1
                                    self.cur.execute(sqlRRC + comment, varMap)
                                    # reset lost files
                                    varMap = {}
                                    varMap[":jediTaskID"] = jediTaskID
                                    varMap[":datasetID"] = datasetID
                                    varMap[":oldStatus1"] = "lost"
                                    varMap[":oldStatus2"] = "missing"
                                    varMap[":newStatus"] = "ready"
                                    varMap[":proc_status"] = "ready"
                                    varMap[":keepTrack"] = 1
                                    varMap[":maxAttempt"] = maxAttempt
                                    self.cur.execute(sqlRR + comment, varMap)
                                    nLost = self.cur.rowcount
                                    if nLost > 0 and nFilesMissing:
                                        varMap = {}
                                        varMap[":jediTaskID"] = jediTaskID
                                        varMap[":datasetID"] = datasetID
                                        self.cur.execute(sqlRL + comment, varMap)
                                        tmpLog.debug(f"reset nFilesMissing for datasetID={datasetID}")
                                # update dataset
                                varMap = {}
                                varMap[":jediTaskID"] = jediTaskID
                                varMap[":datasetID"] = datasetID
                                varMap[":nDiff"] = nDiff
                                varMap[":nRun"] = nRun
                                if commStr == "incexec" and datasetType == "input":
                                    varMap[":status"] = "toupdate"
                                else:
                                    varMap[":status"] = "ready"
                                tmpLog.debug(f"set status={varMap[':status']} for associated 2nd datasetID={datasetID}")
                                self.cur.execute(sqlRD + comment, varMap)
                        # discard events
                        if discardEvents:
                            varMap = {}
                            varMap[":jediTaskID"] = jediTaskID
                            varMap[":newStatus"] = EventServiceUtils.ST_discarded
                            varMap[":esDone"] = EventServiceUtils.ST_done
                            varMap[":esFinished"] = EventServiceUtils.ST_finished
                            self.cur.execute(sqlDE + comment, varMap)
                            nDE = self.cur.rowcount
                            tmpLog.debug(f"discarded {nDE} events")
                        # update task
                        if commStr == "retry":
                            if changedMasterList != [] or taskOldStatus == "exhausted":
                                newTaskStatus = JediTaskSpec.commandStatusMap()[commStr]["done"]
                            else:
                                # to finalization since no files left in ready status
                                msgStr = f"no {commStr} since no new/unprocessed files available"
                                tmpLog.debug(msgStr)
                                newTaskStatus = taskOldStatus
                                newErrorDialog = msgStr
                        else:
                            # for incremental execution
                            newTaskStatus = JediTaskSpec.commandStatusMap()[commStr]["done"]
                # update task
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":status"] = newTaskStatus  # T3B_A3
                varMap[":errorDialog"] = newErrorDialog
                if newTaskStatus != taskOldStatus and newTaskStatus != "exhausted":  # T3B_T1
                    tmpLog.debug(f"set taskStatus={newTaskStatus} from {taskStatus} for command={commStr}")
                    # set old update time to trigger subsequent process
                    varMap[":updateTime"] = naive_utcnow() - datetime.timedelta(hours=6)
                    self.cur.execute(sqlUTN + comment, varMap)
                    deftStatus = "ready"
                    self.setSuperStatus_JEDI(jediTaskID, deftStatus)
                    # update DEFT
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":status"] = deftStatus
                    self.cur.execute(sqlTT + comment, varMap)
                    # task status log
                    self.record_task_status_change(jediTaskID)  # T3B_H1
                    self.push_task_status_message(None, jediTaskID, newTaskStatus)
                    # task attempt start log
                    get_task_utils_module(self).log_task_attempt_start(jediTaskID)
                    retried_tasks.append(jediTaskID)
                else:
                    tmpLog.debug(f"back to taskStatus={newTaskStatus} for command={commStr}")
                    varMap[":updateTime"] = naive_utcnow()
                    self.cur.execute(sqlUTB + comment, varMap)
                    if newTaskStatus == "exhausted":
                        self.setDeftStatus_JEDI(jediTaskID, newTaskStatus)
                        self.setSuperStatus_JEDI(jediTaskID, newTaskStatus)
                    # task status log, also when the task goes back to the status before the command
                    if newTaskStatus == "exhausted" or newTaskStatus != taskStatus:  # T3B_T2
                        self.record_task_status_change(jediTaskID)  # T3B_H2
                # update output/lib/log
                if newTaskStatus != taskOldStatus and taskStatus != "exhausted" and newTaskStatus != "exhausted":
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":type1"] = "output"
                    varMap[":type2"] = "lib"
                    varMap[":type3"] = "log"
                    varMap[":status"] = "done"
                    self.cur.execute(sqlUO + comment, varMap)
                # retry or reactivate child tasks
                if retryChildTasks and newTaskStatus != taskOldStatus and taskStatus != "exhausted" and newTaskStatus != "exhausted":
                    _, tmp_retried_tasks = self.retryChildTasks_JEDI(jediTaskID, keep_share_priority=keep_share_priority, useCommit=False)
                    retried_tasks += tmp_retried_tasks
            if useCommit:
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
            # return
            tmpLog.debug("done")
            return True, newTaskStatus, retried_tasks
        except Exception:
            if useCommit:
                # roll back
                self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None, None, retried_tasks
'''


def _t3b_pairs(text: str, where: Path, marker: str) -> dict[int, HistoryPair]:
    fragment = _build(where, [("t3b", "Retry.retryTask_JEDI", marker, "JediTaskSpec.status")], spec=SPEC, proxy=PROXY, t3b=text)
    return {one.call: one for one in _branch(fragment, marker).history or [] if one.level == 0}


def _t3b_variant(old: str, new: str) -> str:
    assert T3B_RETRY.count(old) == 1, old
    return T3B_RETRY.replace(old, new)


def test_a_name_assigned_another_decides_their_comparison_after_it(tmp_path: Path) -> None:
    """T3b (BL T3, P90): retryTask_JEDI's ``newTaskStatus = taskOldStatus`` (pin s 4982), neither name bound again
    before ``if newTaskStatus != taskOldStatus and newTaskStatus != "exhausted":`` (5364): the two hold one value, the
    test is False on every way from the arm, so the record under it (5377) pairs with nothing, and the one on the
    other side (5391, under a value-change test) is taken where the arm changed the value.  Not where the row's old
    status is read again between on one way; not from a statement that binds neither name, with the alias before
    it."""
    first, second = _line(T3B_RETRY, "T3B_H1"), _line(T3B_RETRY, "T3B_H2")
    pairs = _t3b_pairs(T3B_RETRY, tmp_path, "T3B_A1")
    assert first not in pairs
    pair = pairs[second]
    assert (pair.row, pair.taken, pair.taken_if_changed) == (HISTORY_ROW_SAME, False, True)
    text = _t3b_variant(
        "                    newTaskStatus = taskOldStatus  # T3B_A1\n",
        "                    newTaskStatus = taskOldStatus  # T3B_A1\n"
        '                    if commStr == "incexec":\n'
        "                        taskOldStatus = self.reread(jediTaskID)\n",
    )
    pairs = _t3b_pairs(text, tmp_path / "reread", "T3B_A1")
    assert (pairs[_line(text, "T3B_H1")].taken, pairs[_line(text, "T3B_H2")].taken_if_changed) == (False, False)
    pairs = _t3b_pairs(T3B_RETRY, tmp_path / "point", "T3B_A3")
    assert (pairs[first].taken, pairs[second].taken) == (False, False)


def test_the_literals_decide_a_test_where_its_other_names_hold_none(tmp_path: Path) -> None:
    """T3b (BL T3, P90): retryTask_JEDI's ``newTaskStatus = "exhausted"`` (pin s 5022) decides 5364's ``... and
    newTaskStatus != "exhausted"`` False and 5390's ``newTaskStatus == "exhausted" or ...`` True, though
    ``taskOldStatus`` and ``taskStatus`` hold no literal: the record at 5377 pairs with nothing, the one at 5391 is
    taken.  Not where the arm's literal settles neither."""
    first, second = _line(T3B_RETRY, "T3B_H1"), _line(T3B_RETRY, "T3B_H2")
    pairs = _t3b_pairs(T3B_RETRY, tmp_path, "T3B_A2")
    assert first not in pairs
    assert (pairs[second].row, pairs[second].taken) == (HISTORY_ROW_SAME, True)
    text = _t3b_variant('newTaskStatus = "exhausted"  # T3B_A2', 'newTaskStatus = "running"  # T3B_A2')
    pairs = _t3b_pairs(text, tmp_path / "running", "T3B_A2")
    assert (pairs[first].taken, pairs[second].taken) == (False, False)


def test_an_attribute_the_arm_sets_decides_a_test_whose_other_chain_holds_no_literal(tmp_path: Path) -> None:
    """T3b's unknown names hold for an attribute chain too: updateJobs' ``job.jobStatus = "finished"`` (E2's arm)
    decides ``if job.jobStatus in [...] or job.computingSite == "x":`` toward archiveJob though ``job.computingSite``
    holds no literal -- taken, and updateJob on the other side pairs with nothing."""
    text = _e2_variant(
        '                if job.jobStatus in ["finished", "failed", "cancelled"]:\n',
        '                if job.jobStatus in ["finished", "failed", "cancelled"] or job.computingSite == "x":\n',
    )
    archive = _line(text, "E2_C1")
    pairs = _e2_pairs(text, tmp_path, "E2_A2", "TaskBuffer.updateJobs")
    assert sorted(pairs) == [archive]
    assert pairs[archive].taken


def test_an_if_comparing_a_name_with_a_literal_gives_it_that_literal_on_its_side(tmp_path: Path) -> None:
    """RV-d (P90): retryTask_JEDI's ``self.setSuperStatus_JEDI(jediTaskID, newTaskStatus)`` under ``if newTaskStatus
    == "exhausted":`` (pin s 5386 / 5388): the name holds "exhausted" there, nothing binds it before 5390's
    ``newTaskStatus == "exhausted" or ...``, so the record at 5391 is taken.  Not where the test reads ``in``, nor
    where the name is bound again between the test and the arm."""
    arm = "                        self.setSuperStatus_JEDI(jediTaskID, newTaskStatus)\n"
    marked = arm.rstrip("\n") + "  # RVD_A1\n"
    text = _t3b_variant(arm, marked)
    assert _t3b_pairs(text, tmp_path, "RVD_A1")[_line(text, "T3B_H2")].taken
    for name, old, new in (
        (
            "in",
            '                    if newTaskStatus == "exhausted":\n                        self.setDeftStatus_JEDI',
            '                    if newTaskStatus in ["exhausted"]:\n                        self.setDeftStatus_JEDI',
        ),
        ("bound", marked, "                        newTaskStatus = self.next(newTaskStatus)\n" + marked),
    ):
        assert text.count(old) == 1, name
        variant = text.replace(old, new)
        assert not _t3b_pairs(variant, tmp_path / name, "RVD_A1")[_line(variant, "T3B_H2")].taken, name


def test_the_else_of_a_name_unequal_to_a_literal_gives_it_that_literal() -> None:
    """RV-d: getTasksToExecCommand_JEDI's dummy way as pin s writes it -- ``sqlTU += "SET status=oldStatus,"`` (4469)
    in the ``else`` of ``if newTaskStatus != "dummy":`` -- holds ``newTaskStatus == "dummy"``; the body's ``sqlTU +=
    "SET status=:status,"`` holds no literal of it.  And ``if commandStr == "resume":`` gives its body "resume", not
    its ``else``."""
    tree = ast.parse(COMMANDS)
    pathcond.attach_parents(tree)
    func = next(one for one in ast.walk(tree) if isinstance(one, ast.FunctionDef) and one.name == "getTasksToExecCommand_JEDI")

    def statement(line: int) -> ast.stmt:
        return next(one for one in ast.walk(func) if isinstance(one, ast.stmt) and one.lineno == line)

    sites = [one.site for one in pathcond.bindings(func, "newTaskStatus") if not one.nested]
    dummy = statement(_line(COMMANDS, "BL_A6"))
    assert runs._tested_literal(func, dummy, "newTaskStatus", sites) == "dummy"
    body = statement(next(n for n, one in enumerate(COMMANDS.split("\n"), 1) if one.strip() == 'sqlTU += "SET status=:status,"'))
    assert runs._tested_literal(func, body, "newTaskStatus", sites) is runs._NO_LITERAL
    # ``if commandStr == "resume":`` (4535) gives its body the literal, not its ``else``.
    sites = [one.site for one in pathcond.bindings(func, "commandStr") if not one.nested]
    lines = COMMANDS.split("\n")
    resume = statement(next(n for n, one in enumerate(lines, 1) if one.strip() == 'newJobStatus = "activated"'))
    pause = statement(next(n for n, one in enumerate(lines, 1) if one.strip() == 'newJobStatus = "throttled"'))
    assert runs._tested_literal(func, resume, "commandStr", sites) == "resume"
    assert runs._tested_literal(func, pause, "commandStr", sites) is runs._NO_LITERAL
    # Another name's comparison says nothing of this one.
    sites = [one.site for one in pathcond.bindings(func, "newTaskStatus") if not one.nested]
    assert runs._tested_literal(func, resume, "newTaskStatus", sites) is runs._NO_LITERAL


def _rvc_pair(tmp_path: Path, text: str, outcome: str = "passthrough(JediTaskSpec.oldStatus)") -> HistoryPair:
    fragment = _build(
        tmp_path,
        [("commands", "Commands.getTasksToExecCommand_JEDI", "BL_A6", "JediTaskSpec.status")],
        spec=SPEC,
        proxy=PROXY,
        commands=text,
        outcomes={"BL_A6": outcome},
    )
    (pair,) = [one for one in _branch(fragment, "BL_A6").history or [] if one.call == _line(text, "BL_H5")]
    return pair


def test_a_name_read_from_the_column_an_sql_arm_writes_its_own_from_holds_the_arm_s_value(tmp_path: Path) -> None:
    """RV-c (P90's 4469): getTasksToExecCommand_JEDI's dummy way ``SET status=oldStatus`` writes the row's own
    ``oldStatus``; ``taskOldStatus`` was read from that column (``SELECT status,oldStatus,...`` at 4377, unpacked at
    4385) of the row the UPDATE names, the same ``jediTaskID`` of the loop's turn, so ``actualNewStatus =
    taskOldStatus if newTaskStatus == "dummy" else newTaskStatus`` holds the arm's value there: the record under
    ``if actualNewStatus != taskStatus:`` is taken where the value changed.  Not where the select list puts the name
    at another column, or reads another table, nor where the read names its row by another value, nor where the pass
    writes the column between the read and the arm; nor for an arm passing another class's attribute."""
    assert _rvc_pair(tmp_path, COMMANDS).taken_if_changed
    assert not _rvc_pair(tmp_path / "class", COMMANDS, "passthrough(JediDatasetSpec.oldStatus)").taken_if_changed
    for name, old, new in (
        (
            "table",
            'oldStatus,wallTimeUnit,splitRule FROM {panda_config.schemaJEDI}.JEDI_Tasks "',
            'oldStatus,wallTimeUnit,splitRule FROM {panda_config.schemaJEDI}.JEDI_Datasets "',
        ),
        (
            "order",
            'sqlTC = f"SELECT status,oldStatus,wallTimeUnit,splitRule FROM',
            'sqlTC = f"SELECT oldStatus,status,wallTimeUnit,splitRule FROM',
        ),
        (
            "key",
            '                        varMap[":jediTaskID"] = jediTaskID\n                        sqlTC = f"SELECT',
            '                        varMap[":jediTaskID"] = self.otherTaskID\n                        sqlTC = f"SELECT',
        ),
        (
            "between",
            "                            taskStatus, taskOldStatus, wallTimeUnit, splitRule = resTC\n",
            "                            taskStatus, taskOldStatus, wallTimeUnit, splitRule = resTC\n"
            '                            self.cur.execute("UPDATE ATLAS_PANDA.JEDI_Tasks SET oldStatus=NULL WHERE jediTaskID=:jediTaskID", varMap)\n',
        ),
    ):
        assert COMMANDS.count(old) == 1, name
        assert not _rvc_pair(tmp_path / name, COMMANDS.replace(old, new)).taken_if_changed, name


# -- RKU: a run key's column says the use it was read at; a text made of another value is read through ------------ #

RKU_SPEC = """\
class JediTaskSpec:
    _attributes = ("jediTaskID", "status", "gshare", "workQueue_ID")


class WorkQueue:
    def __init__(self):
        self.queue_id = None
        self.queue_name = None
        self.is_global_share = False
"""

RKU_DB = """\
from pkg.spec import WorkQueue


class TaskDB:
    def get_tasks(self, wq: WorkQueue):
        sql = "SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks WHERE status=:status "
        var_map = {":status": "ready"}
        if wq.is_global_share:
            sql += "AND gshare=:wq_name "
            var_map[":wq_name"] = wq.queue_name
        else:
            sql += "AND workQueue_ID=:wq_id "
            var_map[":wq_id"] = wq.queue_id
        self.cur.execute(sql, var_map)  # E1
        return self.cur.fetchall()

    def set_queue(self, task_id, wq_id):
        # Which class JEDI_Tasks holds is learnt from the columns its writes name.
        sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status, gshare=:gshare, workQueue_ID=:wq WHERE jediTaskID=:t"
        self.cur.execute(sql, {":status": "ready", ":gshare": "x", ":wq": wq_id, ":t": task_id})
"""

RKU_GEN = """\
from pandajedi.jedicore.MsgWrapper import MsgWrapper

from pkg.db import TaskDB
from pkg.spec import WorkQueue

_logger = None


class Generator:
    def start(self, db: TaskDB, work_queue: WorkQueue, stamp, path, names, labels):
        nice = "_".join(work_queue.queue_name.split(" "))
        when = stamp.replace(tzinfo=None)
        first = path.split("/")[0]
        joined = "_".join(names)
        label = ""
        for one in labels:
            label = label.strip()
        log = MsgWrapper(_logger, f"queue={nice} ( id={work_queue.queue_id} ) {when} {first} {joined} {label}")  # G1
        log.debug("start")
        db.get_tasks(work_queue)
"""


def test_a_run_key_says_the_use_of_each_column_and_reads_a_text_made_of_another_value_through_it(
    tmp_path: Path,
) -> None:
    """RKU (the querier's u44 ask 3): JobGenerator.start's mark prints ``workQueue.queue_id`` and
    ``workqueue_name_nice = "_".join(workQueue.queue_name.split(" "))``; the queue, handed whole, picks its tasks by
    ``gshare=:wq_name`` where it is a global share, else by ``workQueue_ID=:wq_id``.  The id's column says the
    statement and the path it is read at, so that the statement's read site says the arm (AK's added_under).  The
    nice name is no column; it is the queue's name read through the transform, which runs on a column's value.  A
    datetime's replace with a keyword, a split's item and a join of a list are not read through; a name a loop binds
    to a transform of itself is read once."""
    fragment = _build(tmp_path, [], read_rows=True, spec=RKU_SPEC, db=RKU_DB, gen=RKU_GEN)
    (run,) = [run for node in fragment.function_prints if node.owner.endswith("Generator.start") for run in node.runs]
    keys = {key.expression: key for key in run.key}
    statement = f"pkg/db.py::get_tasks@{_line(RKU_DB, 'E1')}"

    ident = keys["work_queue.queue_id"]
    assert "JediTaskSpec.workQueue_ID" in ident.columns
    assert [(use.column, use.kind, use.statement, use.held) for use in ident.uses] == [
        ("JediTaskSpec.workQueue_ID", "term", statement, "wq.queue_id")
    ]
    assert ident.transformed_from == [] and ident.through == ""
    # The statement's read site, by the use's name, says which builds hold the term: the else of the share test.
    (site,) = [one for one in fragment.read_sites if one.name == f"m:{statement}"]
    added = {one.term: one for one in site.added_under if one.field == "keys"}
    assert [(test.kind, test.test) for test in added["JediTaskSpec.workQueue_ID"].places[0].tests] == [
        ("else", "not (wq.is_global_share)")
    ]
    assert [(test.kind, test.test) for test in added["JediTaskSpec.gshare"].places[0].tests] == [
        ("if", "wq.is_global_share")
    ]

    nice = keys["nice"]
    assert nice.columns == [] and nice.uses == []
    assert any(stop.kind == "bound" and stop.what.endswith("join() returns") for stop in nice.stops)
    (name,) = nice.transformed_from
    assert (name.expression, name.through) == ("work_queue.queue_name", "'_'.join(value.split(' '))")
    assert "JediTaskSpec.gshare" in name.columns
    assert [(use.column, use.kind, use.statement, use.held) for use in name.uses] == [
        ("JediTaskSpec.gshare", "term", statement, "wq.queue_name")
    ]
    assert keycolumns.apply_through(name.through, "Express Analysis") == "Express_Analysis"

    for other in ("when", "first", "joined"):
        assert keys[other].transformed_from == [], other
    (stripped,) = keys["label"].transformed_from
    assert (stripped.expression, stripped.through, stripped.transformed_from) == ("label", "value.strip()", [])


def test_a_transform_runs_only_the_shapes_it_is_read_through() -> None:
    """apply_through runs the transforms transformed() reads, of the value, on a string, and nothing else."""
    assert keycolumns.apply_through("'_'.join(value.split(' '))", "Express Analysis") == "Express_Analysis"
    assert keycolumns.apply_through("value.strip().lower()", " AbC ") == "abc"
    assert keycolumns.apply_through("value.replace('a', 'b').upper()", "aXa") == "BXB"
    assert keycolumns.apply_through("value.removeprefix('x_')", "x_y") == "y"
    for through in (
        "'_'.join(value.split(''))",
        "'_'.join(value.split())",
        "value.replace(tzinfo=None)",
        "value.split('/')[0]",
        "value.title()",
        "other.lower()",
        "'_'.join(names)",
        "value.replace('a')",
        "value.lower(x=1)",
        "'_'.join(value.strip(' '))",
        "not python(",
    ):
        assert keycolumns.apply_through(through, "a b") is None, through
    assert keycolumns.apply_through("value.lower()", 3) is None


#: HP-5 (1): an object arm whose value lands where a later call flushes the object, a ``return`` between that can
#: skip it (runImpl's lock ``continue`` before its ``updateTask_JEDI`` at 949, pin s).
HP5_PROXY = PROXY.replace(
    "\n\nclass Holder:",
    '''
    def set_holding_locked(self, job: JobSpec, criteria, locked):
        job.jobStatus = "holding"  # HP5_ARM_A
        if not locked:
            return
        self.update_flagged_held(job, criteria)  # HP5_H_A

    def set_holding_saved(self, job: JobSpec, criteria, locked):
        job.jobStatus = "holding"  # HP5_ARM_B
        if not locked:
            return
        self.update_flagged_held(job, criteria)  # HP5_F_B
        self.note_change(job.PandaID, job.jobStatus)  # HP5_H_B

    def peek_job(self, job: JobSpec):
        return job.jobStatus

    def set_holding_read(self, job: JobSpec, criteria, locked):
        job.jobStatus = "holding"  # HP5_ARM_C
        if not locked:
            return
        self.peek_job(job)
        self.update_flagged_held(job.PandaID, criteria)
        self.note_change(job.PandaID, job.jobStatus)  # HP5_H_C

    def set_holding_either(self, job: JobSpec, criteria, flagged):
        job.jobStatus = "holding"  # HP5_ARM_D
        if flagged:
            self.update_flagged_held(job, criteria)  # HP5_H_D1
        else:
            self.update_changed(job, criteria)  # HP5_H_D2

    def set_holding_looped(self, jobs, criteria):
        for job in jobs:
            self.update_flagged_held(job, criteria)  # HP5_L_F
            job.jobStatus = "holding"  # HP5_ARM_L
            self.note_change(job.PandaID, job.jobStatus)  # HP5_L_H

    def set_holding_rebound(self, job: JobSpec, criteria, other: JobSpec):
        job.jobStatus = "holding"  # HP5_ARM_R
        job = other
        self.update_flagged_held(job, criteria)  # HP5_R_F

    def set_holding_other(self, job: JobSpec, criteria, other: JobSpec):
        job.jobStatus = "holding"  # HP5_ARM_O
        self.update_flagged_held(other, criteria)  # HP5_O_F

    def set_holding_noted_first(self, job: JobSpec, criteria, flagged):
        job.jobStatus = "holding"  # HP5_ARM_N
        if flagged:
            self.note_change(job.PandaID, job.jobStatus)  # HP5_N_H
            return
        self.update_flagged_held(job, criteria)  # HP5_N_F

    def fail_listed(self, items, criteria):
        for item in items:
            job, _other = item
            job.set_failed()  # HP5_ARM_S
            self.update_flagged_held(job, criteria)  # HP5_S_F

    def note_listed(self, items, criteria):
        for item in items:
            job, _other = item
            job.note_change(job.PandaID, "x")  # HP5_ARM_U
            self.update_flagged_held(job, criteria)  # HP5_U_F

    def set_holding_versioned(self, jobs, criteria):
        job = jobs[0]
        self.note_change(job.PandaID, job.jobStatus)
        for job in jobs:
            job.jobStatus = "holding"  # HP5_ARM_V
            self.update_flagged_held(job, criteria)  # HP5_V_F


class Holder:''',
)


def test_an_object_arm_lands_where_a_later_call_flushes_its_object(tmp_path: Path) -> None:
    """HP-5 (1), runImpl's shape (pin s): ``taskSpec.status = "exhausted"`` at 810, a lock's ``continue`` that can
    skip the rest, and ``updateTask_JEDI(taskSpec, ...)`` at 949 -- a flush of the object (its record says
    :attr:`KeyFrom.flushed_in`), which records the status where its own statement changed it.  The arm's value lands at
    the call: the pair at that call is not taken (the ``return`` skips it) but is taken where the value landed and
    where it changed -- the landed statement is the call itself.  A recorder after the flush is taken from it on.  A
    call with no flush record (handed the object's key, or the object whole but only reading it), a flush of another
    object, one reached only through the loop's next turn (runImpl's ``doSetup(taskSpec, ...)`` at 802, before 810),
    and one after the path is bound again are no landing.  A path the function binds at more than one line, held by
    its version at the arm (storeJobs' ``job@356``, pin s), lands at the record's unversioned one."""
    proxy_file = f"{PACKAGE}/proxy.py"

    def flush(function: str, marker: str, path: str = "job") -> KeyFrom:
        return KeyFrom(
            owner=f"{proxy_file}::{function}",
            file=proxy_file,
            term="PandaID=job.PandaID",
            statement=_line(HP5_PROXY, marker),
            object=path,
            flushed_in=f"{proxy_file}::update_flagged",
            flushed_lines=[next(at for at, text in enumerate(HP5_PROXY.splitlines(), 1) if "def update_flagged(" in text)],
        )

    fragment = _build(
        tmp_path,
        [
            ("proxy", "DBProxy.set_holding_locked", "HP5_ARM_A", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_saved", "HP5_ARM_B", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_read", "HP5_ARM_C", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_either", "HP5_ARM_D", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_looped", "HP5_ARM_L", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_rebound", "HP5_ARM_R", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_other", "HP5_ARM_O", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_versioned", "HP5_ARM_V", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.set_holding_noted_first", "HP5_ARM_N", "JobSpec.jobStatus"),
        ],
        spec=SPEC,
        proxy=HP5_PROXY,
        key_froms=[
            flush("set_holding_locked", "HP5_H_A"),
            flush("set_holding_saved", "HP5_F_B"),
            flush("set_holding_either", "HP5_H_D1"),
            flush("set_holding_either", "HP5_H_D2"),
            flush("set_holding_looped", "HP5_L_F"),
            flush("set_holding_rebound", "HP5_R_F"),
            flush("set_holding_other", "HP5_O_F", "other"),
            flush("set_holding_versioned", "HP5_V_F"),
            flush("set_holding_noted_first", "HP5_N_F"),
        ],
    )
    (flushed,) = _branch(fragment, "HP5_ARM_A").history or []
    assert (
        flushed.call,
        flushed.lands,
        flushed.taken,
        flushed.taken_if_landed,
        flushed.taken_if_changed,
        flushed.writes_taken_if_changed,
    ) == (_line(HP5_PROXY, "HP5_H_A"), [_line(HP5_PROXY, "HP5_H_A")], False, True, True, True)
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_B").history or []}
    noted = by_call[_line(HP5_PROXY, "HP5_H_B")]
    assert (noted.lands, noted.taken, noted.taken_if_landed, noted.writes_taken) == (
        [_line(HP5_PROXY, "HP5_F_B")],
        False,
        True,
        True,
    )
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_C").history or []}
    read = by_call[_line(HP5_PROXY, "HP5_H_C")]
    assert (read.lands, read.taken, read.taken_if_landed) == ([], False, False)
    # Two flushes on the two sides of an ``if`` (updateJobs' archiveJob at 663 / updateJob at 667, pin s): each covers
    # where the value landed in itself, the two together every landing.
    first, second = _line(HP5_PROXY, "HP5_H_D1"), _line(HP5_PROXY, "HP5_H_D2")
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_D").history or []}
    assert {
        call: (pair.lands, pair.taken_if_landed, pair.taken_if_changed, pair.taken_if_changed_with)
        for call, pair in by_call.items()
    } == {first: ([first, second], False, False, [second]), second: ([first, second], False, False, [first])}
    # A call covering no landing (it records where the value never landed) is taken with no other call.
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_N").history or []}
    noted, landing = by_call[_line(HP5_PROXY, "HP5_N_H")], by_call[_line(HP5_PROXY, "HP5_N_F")]
    assert (noted.lands, noted.taken_if_changed, noted.taken_if_changed_with) == (
        [_line(HP5_PROXY, "HP5_N_F")],
        False,
        [],
    )
    assert (landing.taken_if_landed, landing.taken_if_changed) == (True, True)
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_V").history or []}
    versioned = by_call[_line(HP5_PROXY, "HP5_V_F")]
    assert (versioned.lands, versioned.taken_if_landed) == ([_line(HP5_PROXY, "HP5_V_F")], True)
    for marker in ("HP5_ARM_L", "HP5_ARM_R", "HP5_ARM_O"):
        pairs = _branch(fragment, marker).history or []
        assert pairs, marker
        assert [(pair.call, pair.lands, pair.taken_if_landed) for pair in pairs] == [
            (pair.call, [], pair.taken) for pair in pairs
        ], marker


def test_a_setter_arm_on_a_receiver_the_calls_do_not_type_holds_the_receiver(tmp_path: Path) -> None:
    """The querier on x102 (pin s): JobGenerator's ``taskSpec.setOnHold()`` (643 ...) -- taskSpec an element of
    ``ListWithLock.get``'s ``list[Any]``, so the calls place no callee -- is an arm of JediTaskSpec.status as its
    junction says; its object is the receiver, as where the callee is placed, when the subject's class declares the
    method the statement calls on it.  It then lands at 949's flush of taskSpec.  A method the class does not declare
    holds nothing."""
    proxy_file = f"{PACKAGE}/proxy.py"

    def flush(function: str, marker: str) -> KeyFrom:
        return KeyFrom(
            owner=f"{proxy_file}::{function}",
            file=proxy_file,
            term="PandaID=job.PandaID",
            statement=_line(HP5_PROXY, marker),
            object="job",
            flushed_in=f"{proxy_file}::update_flagged",
            flushed_lines=[next(at for at, text in enumerate(HP5_PROXY.splitlines(), 1) if "def update_flagged(" in text)],
        )

    fragment = _build(
        tmp_path,
        [
            ("proxy", "DBProxy.fail_listed", "HP5_ARM_S", "JobSpec.jobStatus"),
            ("proxy", "DBProxy.note_listed", "HP5_ARM_U", "JobSpec.jobStatus"),
        ],
        spec=SPEC,
        proxy=HP5_PROXY,
        key_froms=[flush("fail_listed", "HP5_S_F"), flush("note_listed", "HP5_U_F")],
    )
    rows = {row.owner: row for row in fragment.reach_graph}
    (bound,) = [one for one in rows[f"{proxy_file}::DBProxy.fail_listed"].call_bindings if one.line == _line(HP5_PROXY, "HP5_ARM_S")]
    assert (bound.path, bound.parameter, bound.to) == ("job", "self", "")
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_S").history or []}
    flushed = by_call[_line(HP5_PROXY, "HP5_S_F")]
    assert (flushed.row, flushed.object, flushed.lands, flushed.taken_if_landed) == (
        HISTORY_ROW_SAME,
        "job",
        [_line(HP5_PROXY, "HP5_S_F")],
        True,
    )
    by_call = {pair.call: pair for pair in _branch(fragment, "HP5_ARM_U").history or []}
    unknown = by_call[_line(HP5_PROXY, "HP5_U_F")]
    assert (unknown.row, unknown.object, unknown.lands) == ("", "", [])


#: HP-5 (3): a flushed function recording the status under a flag set only where the row's status differed from the
#: object's (updateTask_JEDI's ``statusUpdated``, pin s 1461 / 1466-1468 / 1569), after its count test.
HP5_FLOW = r'''
from pkg.spec import JobSpec


class Proxy:
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def updateJob(self, job: JobSpec):
        statusUpdated = False
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res = self.cur.fetchone()
        if res is not None:
            (statusInDB,) = res
            if statusInDB != job.jobStatus:
                statusUpdated = True
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID"
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute(sql, varMap)  # HP5_FLUSH
        nRows = self.cur.rowcount
        if nRows > 0:  # HP5_IF_A
            if statusUpdated:  # HP5_IF_B
                self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HP5_REC

    def updateJobReset(self, job: JobSpec):
        statusUpdated = False
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res = self.cur.fetchone()
        if res is not None:
            (statusInDB,) = res
            if statusInDB != job.jobStatus:
                statusUpdated = True
        job.jobStatus = "closed"
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID"
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute(sql, varMap)  # HP5_FLUSH_R
        nRows = self.cur.rowcount
        if nRows > 0:
            if statusUpdated:
                self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HP5_REC_R


    def updateJobAny(self, job: JobSpec):
        statusUpdated = False
        self.cur.execute("SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID", {":PandaID": job.PandaID})
        res = self.cur.fetchone()
        if res is not None:
            statusUpdated = True
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID"
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute(sql, varMap)  # HP5_FLUSH_A
        nRows = self.cur.rowcount
        if nRows > 0:
            if statusUpdated:
                self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HP5_REC_A


class Buffer:
    def __init__(self, proxy: Proxy):
        self.proxy = proxy

    def updateJobs(self, jobs):
        for job in jobs:
            self.proxy.updateJob(job)  # HP5_CALL
            self.proxy.updateJobReset(job)  # HP5_CALL_R
            self.proxy.updateJobAny(job)  # HP5_CALL_A


class Plugin:
    def __init__(self, buffer: Buffer):
        self.buffer = buffer

    def run(self, job: JobSpec):
        job.jobStatus = "failed"  # HP5_ARM
        self.buffer.updateJobs([job])  # HP5_HAND
'''


def test_a_kept_recorder_under_a_flag_set_where_the_status_differed_is_taken_where_it_changed(tmp_path: Path) -> None:
    """HP-5 (3): TaskRefiner.runImpl's writes kept at ``updateTask_JEDI``'s flush (pin s, 1484) are recorded at
    1570 under ``if nRows > 0:`` and ``if statusUpdated:``, the flag ``False`` at 1461 and ``True`` at 1468 under
    1466's ``statusInDB != taskSpec.status``.  The flag holds wherever the flushed statement changed the status, as
    the callee's own reading takes it (*writes_taken_if_changed*): the recorder is taken where it changed.  Where the
    object's status is written between the flag's test and the flush, or the flag is set wherever the row was read,
    the flag says nothing of what the flush writes."""
    from bamboo.codemap.models import KeptHop, KeptWrite, KeyFrom
    from bamboo.codemap.panda import keptrecorders

    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    modules = []
    for name, text in (("spec", SPEC), ("flow", HP5_FLOW)):
        (root / f"{name}.py").write_text(text)
        _source, tree = calls_mod.parsed(root / f"{name}.py")
        modules.append(
            SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=tree, source=text, blob_sha=blob_sha(text))
        )
    calls = sqlwrite.corpus_calls(modules, {PACKAGE: root})
    flow_file = f"{PACKAGE}/flow.py"

    def at(marker: str) -> int:
        return _line(HP5_FLOW, marker)

    def kept(statement: int) -> KeyFrom:
        return KeyFrom(
            owner=f"{flow_file}::run",
            file=flow_file,
            term="PandaID=job.PandaID",
            statement=at("HP5_HAND"),
            writes={"JobSpec.jobStatus": [at("HP5_ARM")]},
            unread="handed to a call",
            kept_hops=[
                KeptHop(
                    way="handed",
                    via=[f"{flow_file}:{at('HP5_HAND')}"],
                    owner=f"{flow_file}::updateJobs",
                    held=["jobs[*]"],
                    persisted=[KeptWrite(statement=statement, object="job")],
                )
            ],
        )

    def flushed(call: str, flush: str, function: str) -> list[KeyFrom]:
        return [
            KeyFrom(
                owner=f"{flow_file}::updateJobs",
                file=flow_file,
                term="PandaID=job.PandaID",
                statement=at(call),
                object="job",
                flushed_in=f"{flow_file}::{function}",
                flushed_lines=[at(flush)],
            ),
            KeyFrom(owner=f"{flow_file}::{function}", file=flow_file, term="PandaID=:PandaID", statement=at(flush), object="job"),
        ]

    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id="m",
            derived_from="v",
            entities=[one.model_copy() for one in ENTITIES],
            reach_graph=reach.graph(calls, "m", "v", _DatabaseLeaves()),
        )
        panda_objects.attach(fragment, modules, calls)
        reader = runs.start(fragment, modules, calls)
        runs.attach(fragment, modules, calls, reader=reader)
        fragment.key_froms = [
            kept(at("HP5_CALL")),
            kept(at("HP5_CALL_R")),
            kept(at("HP5_CALL_A")),
            *flushed("HP5_CALL", "HP5_FLUSH", "updateJob"),
            *flushed("HP5_CALL_R", "HP5_FLUSH_R", "updateJobReset"),
            *flushed("HP5_CALL_A", "HP5_FLUSH_A", "updateJobAny"),
        ]
        keptrecorders.attach(fragment, reader)
    flagged, reset, anyway = (record.kept_hops[0].persisted[0] for record in fragment.key_froms[:3])
    (pair,) = flagged.recorders
    assert (pair.point, pair.call, pair.row, pair.taken, pair.taken_if_landed, pair.taken_if_changed) == (
        at("HP5_FLUSH"),
        at("HP5_REC"),
        HISTORY_ROW_SAME,
        False,
        False,
        True,
    )
    assert pair.taken_tests == [
        f"{flow_file}:{at('HP5_IF_A')} nRows > 0 is True",
        f"{flow_file}:{at('HP5_IF_B')} statusUpdated is True",
    ]
    (other,) = reset.recorders
    assert (other.call, other.taken_if_changed) == (at("HP5_REC_R"), False)
    # A flag set wherever the row was read, changed or not, says nothing of a change.
    (unflagged,) = anyway.recorders
    assert (unflagged.call, unflagged.taken_if_changed) == (at("HP5_REC_A"), False)


#: job_api.reassign's shape on pin s (the querier's u55 ask 2, NJ-pending-late): the mark prints the list of PandaIDs
#: handed whole to TaskBuffer.reassignJobs, whose loop resets each element's job by its key.  ``others`` the same,
#: but the loop goes over another list.
_REASSIGN = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def reassign(self, job_ids):
        tmp_log = LogWrapper(_logger, f"reassign job_ids={job_ids}")  # CN_MARK
        tmp_log.debug("start")
        self.reassign_jobs(job_ids)

    def others(self, job_ids):
        tmp_log = LogWrapper(_logger, f"others job_ids={job_ids}")  # CN_OTHERS
        tmp_log.debug("start")
        self.reassign_others(job_ids)

    def reassign_jobs(self, ids):
        tmp_log = LogWrapper(_logger, "reassignJobs")
        tmp_log.debug(f"start for {len(ids)} IDs")
        for tmp_id in ids:
            ret = self.reset_job(tmp_id)
            if ret is not None:
                continue

    def reassign_others(self, ids):
        tmp_log = LogWrapper(_logger, "reassignOthers")
        tmp_log.debug(f"start for {len(ids)} IDs")
        for tmp_id in self.pending:
            self.reset_job(tmp_id)

    def reset_job(self, panda_id):
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID=:pid", {":s": "activated", ":pid": panda_id})
        return self.cur.rowcount
"""


def test_a_marks_list_a_loop_hands_each_element_of_as_a_rows_key_is_a_list_of_that_column(tmp_path: Path) -> None:
    """CN-2: ``reassign job_ids={job_ids}`` -- the list, handed whole to a function looping over it, whose target is
    the job row's key where it is handed on -- is ``JobSpec.PandaID``, *listed*: a reader finds a row's key among
    the printed values.  A loop over another list in the function the hole is handed to says nothing of it."""
    fragment = _build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_REASSIGN)
    keys = {
        run.line: run.key
        for node in fragment.function_prints
        if node.owner.endswith(("Rows.reassign", "Rows.others"))
        for run in node.runs
    }
    (mark,) = keys[_line(_REASSIGN, "CN_MARK")]
    assert (mark.expression, mark.columns, mark.listed) == ("job_ids", ["JobSpec.PandaID"], True)
    assert [stop.kind for stop in mark.stops] == ["no_caller"]
    assert {use.column for use in mark.uses} == {"JobSpec.PandaID"}
    (other,) = keys[_line(_REASSIGN, "CN_OTHERS")]
    assert (other.columns, other.listed) == ([], False)
    assert [stop.kind for stop in other.stops] == ["no_caller", "no_use"]


# As pin s's setupper.py and setupper_atlas_plugin.py: the setupper binds a run stamped with the time and hands its
# logger to the plugin, whose methods build their own runs over it.
SETUPPER = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

_logger = None


class PluginBase:
    def __init__(self, logger):
        self.logger = logger


class AtlasPlugin(PluginBase):
    def __init__(self, logger, **params):
        PluginBase.__init__(self, logger)

    def run(self):
        tmp_logger = LogWrapper(self.logger, "<run>")  # P0
        tmp_logger.debug("start")


class Setupper:
    def run(self):
        tmp_log = LogWrapper(_logger, None)  # S0
        tmp_log.debug("start")
        plugin = AtlasPlugin(tmp_log, resubmit=False)
        plugin.run()


def wrap(log):
    tmp_log = LogWrapper(log, "<wrap>")  # W0
    tmp_log.debug("wrap")


class Proxy:
    def create_tagged_logger(self, comment, tag=None):
        return LogWrapper(_logger, f"{comment} < {tag} >")

    def archive(self):
        tmp_log = self.create_tagged_logger("archive")  # C0
        tmp_log.debug("archive")
"""


def test_a_run_built_over_a_handed_run_s_logger_says_that_run(tmp_path: Path) -> None:
    """``SetupperAtlasPlugin.run``'s ``LogWrapper(self.logger, "<run>")`` wraps the ``tmp_log`` ``Setupper.run`` binds
    and hands the plugin: its lines carry that run's stamp first.  A run over the module's logger is over none; one
    over a parameter no call hands is open; one ``create_tagged_logger`` makes wraps the logger its body names."""
    fragment = _build(tmp_path, [], spec=SPEC, setupper=SETUPPER)
    runs_by = {(run.at, run.line): run for node in fragment.function_prints for run in node.runs}
    plugin = runs_by[("pkg/setupper.py::AtlasPlugin.run", _line(SETUPPER, "P0"))]
    assert (plugin.over, plugin.over_open) == (
        [RunRef(owner="pkg/setupper.py::Setupper.run", line=_line(SETUPPER, "S0"))],
        False,
    )
    setupper = runs_by[("pkg/setupper.py::Setupper.run", _line(SETUPPER, "S0"))]
    assert (setupper.over, setupper.over_open) == ([], False)
    wrapped = runs_by[("pkg/setupper.py::wrap", _line(SETUPPER, "W0"))]
    assert (wrapped.over, wrapped.over_open) == ([], True)
    tagged = runs_by[("pkg/setupper.py::Proxy.archive", _line(SETUPPER, "C0"))]
    assert (tagged.builder, tagged.over, tagged.over_open) == ("create_tagged_logger", [], False)


# As pin j's send_command_task_panda_db: the proxy prints what TaskBuffer's forwarder hands it, and each caller of the
# forwarder hands com_str a literal, an expression, or leaves comment to its default.
HANDED_LITERALS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

_logger = None


class Proxy:
    def send(self, task_id, com_str, comment=None):
        tmp_log = LogWrapper(_logger, f"<jediTaskID={task_id}>")
        tmp_log.debug(f"start com={com_str} comment={comment}")  # P1
        tmp_log.debug(f"done {task_id}")  # P2
        tmp_log.debug("plain")  # P3


class Buffer:
    def __init__(self):
        self.proxy = Proxy()

    def send_command(self, task_id, com_str, comment=None):
        return self.proxy.send(task_id, com_str, comment)


def watchdog(buffer: Buffer, task_id, why):
    buffer.send_command(task_id, "pause", f"due to {why}")  # W1


def commando(buffer: Buffer, task_id, command, note):
    buffer.send_command(task_id, command, note)  # C1


def refiner(buffer: Buffer, task_id):
    buffer.send_command(task_id, "finish")  # R1


def nightly(buffer: Buffer):
    buffer.send_command(42, f"{buffer}")  # N1
"""


def test_a_print_says_the_literals_and_defaults_its_holes_parameters_are_handed(tmp_path: Path) -> None:
    """``start com={com_str} comment={comment}`` reads two parameters: the watchdog hands com_str ``'pause'``, the
    refiner ``'finish'`` and comment its default, both past the forwarder.  The commando hands each an expression, so
    its route is not said.  ``done {task_id}`` hears the task 42 the nightly call hands, and so does ``plain``,
    whose line holds the run's prefix."""
    from bamboo.codemap.models import KEY_PARAMETER, HeldSource

    fragment = _build(tmp_path, [], spec=SPEC, la=HANDED_LITERALS)
    nodes = {node.owner: node for node in fragment.function_prints}
    statements = {statement.line: statement for statement in nodes["pkg/la.py::Proxy.send"].statements}
    printed = statements[_line(HANDED_LITERALS, "P1")]
    for row in printed.rows:
        for hole in row.holes:
            hole.sources = [HeldSource(kind=KEY_PARAMETER, name=hole.expression)]
    for row in statements[_line(HANDED_LITERALS, "P2")].rows:
        for hole in row.holes:
            hole.sources = [HeldSource(kind=KEY_PARAMETER, name=hole.expression)]
    plain = statements[_line(HANDED_LITERALS, "P3")]
    for row in plain.rows:
        for hole in row.prefix_holes:
            hole.sources = [HeldSource(kind=KEY_PARAMETER, name=hole.expression)]
    modules = [
        SourceModule(
            package=PACKAGE,
            rel_path=f"{PACKAGE}/{name}.py",
            tree=calls_mod.parsed(tmp_path / PACKAGE / f"{name}.py")[1],
            source=text,
            blob_sha=blob_sha(text),
        )
        for name, text in (("spec", SPEC), ("la", HANDED_LITERALS))
    ]
    calls = sqlwrite.corpus_calls(modules, {PACKAGE: tmp_path / PACKAGE})
    with sql.across_calls(calls):
        reader = runs.start(fragment, modules, calls)
        given = runs.print_handed(reader)

    said = {
        call.chain[-1]: [(one.parameter, one.how, one.value, one.at) for one in call.handed]
        for call in printed.handed
    }
    r1, w1, n1 = (f"pkg/la.py:{_line(HANDED_LITERALS, mark)}" for mark in ("R1", "W1", "N1"))
    assert said == {
        r1: [("com_str", "literal", "'finish'", r1), ("comment", HANDED_DEFAULT, "None", r1)],
        w1: [("com_str", "literal", "'pause'", w1), ("comment", HANDED_EXPRESSION, "f'due to {why}'", w1)],
        n1: [("com_str", HANDED_EXPRESSION, "f'{buffer}'", n1), ("comment", HANDED_DEFAULT, "None", n1)],
    }
    for statement in (statements[_line(HANDED_LITERALS, "P2")], plain):
        assert [[(one.parameter, one.how, one.value, one.at) for one in call.handed] for call in statement.handed] == [
            [("task_id", "literal", "42", n1)]
        ]
    assert given == 3
