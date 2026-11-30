"""Where a function begins and ends its transactions, and the row locks its statements take (panda.transactions)."""

from __future__ import annotations

import ast

from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import LOCK_NOWAIT, LOCK_SKIP_LOCKED, LOCK_WAIT, SourceModule
from bamboo.codemap.panda import transactions

PROXY = '''
class Proxy:
    def reactivate(self, vo):
        comment = " /* JediDBProxy.reactivatePendingTasks_JEDI */"
        sqlTL = "SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks WHERE status=:status "
        sqlTU = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=oldStatus WHERE jediTaskID=:jediTaskID AND status=:oldStatus "
        try:
            self.conn.begin()  # B
            self.cur.execute(sqlTL + comment, {":status": "pending"})  # S
            resList = self.cur.fetchall()
            for (jediTaskID,) in resList:
                self.cur.execute(sqlTU + comment, {":jediTaskID": jediTaskID, ":oldStatus": "pending"})  # U
            if not self._commit():  # C
                raise RuntimeError("Commit error")
            return True
        except Exception:
            self._rollback()  # R
            return False

    def lock(self, jediTaskID):
        sql = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE NOWAIT "
        self.cur.execute(sql, {":jediTaskID": jediTaskID})  # N
        sql = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE SKIP LOCKED"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})  # K
        sql = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE WAIT 10"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})  # W

    def plain(self):
        self.cur.execute("SELECT 1 FROM dual", {})
'''


def _line(marker: str) -> int:
    return next(n for n, text in enumerate(PROXY.split("\n"), 1) if text.endswith(f"# {marker}"))


def test_a_statement_says_the_locks_it_takes_and_the_transaction_holding_them():
    """``reactivatePendingTasks_JEDI`` begins one transaction, runs its select's rows one by one -- each ``UPDATE``
    locking the task's row and waiting where another transaction holds it -- and commits after the last: each lock
    is held until the commit or the rollback.  A ``FOR UPDATE`` says how it waits; a function with neither a
    transaction nor a lock is not listed."""
    module = SourceModule(
        package="pkg", rel_path="pkg/proxy.py", tree=ast.parse(PROXY), source=PROXY, blob_sha=blob_sha(PROXY)
    )
    found = {one.owner: one for one in transactions.read([module])}
    assert sorted(found) == ["pkg/proxy.py::Proxy.lock", "pkg/proxy.py::Proxy.reactivate"]
    reactivate = found["pkg/proxy.py::Proxy.reactivate"]
    begin, commit, rollback = _line("B"), _line("C"), _line("R")
    assert (reactivate.begins, reactivate.commits, reactivate.rollbacks) == ([begin], [commit], [rollback])
    assert [(run.line, run.verb, run.tables, run.lock, run.begins, run.ends) for run in reactivate.runs] == [
        (_line("S"), "select", [], "", [begin], [commit, rollback]),
        (_line("U"), "update", ["JEDI_Tasks"], LOCK_WAIT, [begin], [commit, rollback]),
    ]
    locked = found["pkg/proxy.py::Proxy.lock"]
    assert (locked.begins, locked.commits, locked.rollbacks) == ([], [], [])
    assert [(run.line, run.lock, run.seconds, run.begins, run.ends) for run in locked.runs] == [
        (_line("N"), LOCK_NOWAIT, None, [], []),
        (_line("K"), LOCK_SKIP_LOCKED, None, [], []),
        (_line("W"), LOCK_WAIT, 10, [], []),
    ]
