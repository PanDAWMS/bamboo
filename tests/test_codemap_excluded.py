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
