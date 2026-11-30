"""HR-c (2): KeptHop.sorts (bamboo.codemap.panda.keptsorts) -- how a container a kept object is handed on in was
filled from what its function was handed."""

from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.recognizers import progress, sqlwrite

MAP_ID, VERSION = "m", "v"

#: HR-c (2): pin s's Setupper.update_jobs (setupper.py 143-232) pasted whole, with the call handing it the plugin's
#: jobs (Setupper.run 132, cut to that statement) and the classes it calls stubbed; then a function whose list is
#: filled other than by an element's append, one looping over its own list, and a call not into the function.
HRS_FILES = '''from typing import Any, List


class LogWrapper:
    def debug(self, text):
        pass


class JobSpec:
    def __init__(self):
        self.jobStatus = None
        self.dispatchDBlock = None

    def notDiscardEvents(self):
        return True

    def allOkEvents(self):
        return True


class EventServiceUtils:
    @staticmethod
    def isEventServiceMerge(job):
        return False


class TaskBuffer:
    def activateJobs(self, jobs):
        pass

    def updateJobs(self, jobs, flag):
        pass

    def keepJobs(self, jobs):
        pass

    def moveJobs(self, jobs, others):
        pass


class Plugin:
    def __init__(self):
        self.jobs = []
        self.jumbo_jobs = []


class Setupper:
    def __init__(self, task_buffer: TaskBuffer):
        self.task_buffer = task_buffer
        self.jobs = []
        self.mode = "all"

    def run(self, setupper_plugin: Plugin, tmp_log: LogWrapper):
        self.update_jobs(setupper_plugin.jobs + setupper_plugin.jumbo_jobs, tmp_log)
        self.extended(setupper_plugin.jobs)
        self.own_list(setupper_plugin.jobs)
        self.guarded(setupper_plugin.jobs, True)
        self.mixed(setupper_plugin.jobs, True)
        self.removed(setupper_plugin.jobs)
        self.two_lists(setupper_plugin.jobs)

    #  update jobs
    def update_jobs(self, job_list: List[Any], tmp_log: LogWrapper) -> None:
        """
        This method is responsible for updating the status of jobs in the PanDA server.
        It sorts the jobs by their status into different categories: failed, waiting, no input, and normal jobs.
        For each category, it performs the appropriate actions. For example, it changes their status to "assigned".
        It also handles the activation of jobs. If a job should not discard any events, all events in the job are okay, and the job is not an Event Service Merge job, then the job's status is updated to "finished".
        This method also updates the database with the new job statuses.

        :param job_list: The list of jobs to be updated.
        :param tmp_log: The logger to be used for logging.
        :return: None
        """
        update_jobs: List[Any] = []
        failed_jobs: List[Any] = []
        activate_jobs: List[Any] = []
        waiting_jobs: List[Any] = []
        # sort jobs by status
        for job in job_list:
            # failed jobs
            if job.jobStatus in ["failed", "cancelled"]:
                failed_jobs.append(job)
            # waiting
            elif job.jobStatus == "waiting":
                waiting_jobs.append(job)
            # no input jobs
            elif job.dispatchDBlock == "NULL":
                activate_jobs.append(job)
            # normal jobs
            else:
                # change status
                job.jobStatus = "assigned"
                update_jobs.append(job)

        # trigger merge generation if all events are done
        new_activate_jobs = []
        n_finished = 0
        # Iterate over each job in the activate_jobs list
        for job in activate_jobs:
            # Check if the job should not discard events, if all events are okay, and if the job is not an Event Service Merge job
            # notDiscardEvents() returns True if the job should not discard any events
            # allOkEvents() returns True if all events in the job are okay (no errors or issues)
            if job.notDiscardEvents() and job.allOkEvents() and not EventServiceUtils.isEventServiceMerge(job):
                # If all conditions are met, update the job in the task buffer
                self.task_buffer.activateJobs([job])
                # Change the job status to "finished"
                job.jobStatus = "finished"
                # Update the job in the task buffer again with the new status
                # The second parameter False indicates that the job status should not be checked before the update
                self.task_buffer.updateJobs([job], False)
                # Increment the counter for finished jobs
                n_finished += 1
            else:
                # If any of the conditions are not met, add the job to a new list new_activate_jobs
                new_activate_jobs.append(job)
        # Replace the activate_jobs list with new_activate_jobs
        activate_jobs = new_activate_jobs
        tmp_log.debug(f"# of finished jobs in activated : {n_finished}")
        new_update_jobs = []
        n_finished = 0
        # Repeat a similar process for the update_jobs list
        for job in update_jobs:
            if job.notDiscardEvents() and job.allOkEvents() and not EventServiceUtils.isEventServiceMerge(job):
                # The second parameter True indicates that the job status should be checked before the update
                self.task_buffer.updateJobs([job], True)
                # change status
                job.jobStatus = "finished"
                self.task_buffer.updateJobs([job], True)
                n_finished += 1
            else:
                new_update_jobs.append(job)
        update_jobs = new_update_jobs
        tmp_log.debug(f"# of finished jobs in defined : {n_finished}")
        # Update the database
        tmp_log.debug(f"# of activated jobs : {len(activate_jobs)}")
        self.task_buffer.activateJobs(activate_jobs)
        tmp_log.debug(f"# of updated jobs : {len(update_jobs)}")
        # Update the jobs in the 'update_jobs' list. The 'True' argument indicates that the jobs are to be updated immediately
        self.task_buffer.updateJobs(update_jobs, True)
        tmp_log.debug(f"# of failed jobs : {len(failed_jobs)}")
        # Update the failed jobs in the 'failed_jobs' list. The 'True' argument indicates that the jobs are to be updated immediately
        self.task_buffer.updateJobs(failed_jobs, True)
        tmp_log.debug(f"# of waiting jobs : {len(waiting_jobs)}")
        # Keep the jobs in the 'waiting_jobs' list in the waiting state
        self.task_buffer.keepJobs(waiting_jobs)
        # delete local values
        del update_jobs
        del failed_jobs
        del activate_jobs
        del waiting_jobs

    def extended(self, job_list):
        failed_jobs = []
        for job in job_list:
            if job.jobStatus == "failed":
                failed_jobs.extend([job])
        self.task_buffer.updateJobs(failed_jobs, True)

    def own_list(self, job_list):
        failed_jobs = []
        for job in self.jobs:
            if job.jobStatus == "failed":
                failed_jobs.append(job)
        self.task_buffer.updateJobs(failed_jobs, True)

    def guarded(self, job_list, flag):
        failed_jobs = []
        if self.mode == "all":
            for job in job_list:
                if job.jobStatus == "failed":
                    failed_jobs.append(job)
            self.task_buffer.updateJobs(failed_jobs, flag)

    def removed(self, job_list):
        failed_jobs = []
        for job in job_list:
            failed_jobs.append(job)
        for job in job_list:
            if job.jobStatus == "running":
                failed_jobs.remove(job)
        self.task_buffer.updateJobs(failed_jobs, True)

    def mixed(self, job_list, flag):
        failed_jobs = [] if flag else job_list
        for job in job_list:
            failed_jobs.append(job)
        self.task_buffer.updateJobs(failed_jobs, True)

    def two_lists(self, job_list):
        failed_jobs = []
        own_jobs = []
        held = self.jobs
        for job in job_list:
            failed_jobs.append(job)
        for job in held:
            own_jobs.append(job)
        self.task_buffer.moveJobs(failed_jobs, own_jobs)
'''


def _hrs_sorts(tmp_path, vias):
    """Build HRS_FILES as the build reads it, one KeyFrom with a kept hop per *via* (``[(function, snippet), ...]``
    placed at the snippet's line), run keptsorts.attach, and give each hop's sorts."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import KeptHop, KeyFrom, MapFragment, SourceModule
    from bamboo.codemap.panda import keptsorts
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    rel = "pkg/hrs.py"
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HRS_FILES)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    _source, tree = calls_mod.parsed(path)
    modules = [SourceModule(package="pkg", rel_path=rel, tree=tree, source=HRS_FILES, blob_sha=blob_sha(HRS_FILES))]
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID, derived_from=VERSION, reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves())
        )
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, MAP_ID, VERSION)
        values = heldfrom.value_reader(
            [], sites, {module.rel_path: module.tree for module in modules}, calls, reach.ReachGraph(fragment.reach_graph)
        )
        hops = [KeptHop(way="handed", via=[f"{rel}:{_hrs_at(*one)}" for one in via]) for via in vias]
        fragment.key_froms = [KeyFrom(owner=f"{rel}::Plugin.arm", term="JobSpec.jobStatus", kept_hops=hops)]
        keptsorts.attach(fragment, modules, values)
    return [
        [
            (
                [int(fill.rpartition(":")[2]) for fill in sort.fills],
                sort.into,
                [(int(t.at.rpartition(":")[2]), t.holds, t.column, t.op, t.values) for t in sort.tests],
            )
            for sort in hop.sorts
        ]
        for hop in fragment.key_froms[0].kept_hops
    ]


def _hrs_at(function, snippet):
    lines = HRS_FILES.splitlines()
    start = next(number for number, line in enumerate(lines, 1) if line.lstrip().startswith(f"def {function}("))
    return next(number for number, line in enumerate(lines, 1) if number > start and snippet in line)


_RUN = ("run", "self.update_jobs(")


def _uj(snippet):
    return _hrs_at("update_jobs", snippet)


def test_a_hop_through_update_jobs_says_which_list_each_call_hands_and_the_tests_filling_it(tmp_path):
    """HR-c (2), NJ-defined-stuck: the plugin's jobs reach update_jobs from Setupper.run (132), whose loop over
    job_list sorts them into four lists by job.jobStatus and job.dispatchDBlock (161-175).  The call handing
    failed_jobs (224) gets the fill under the status test; activate_jobs (218), rebound to new_activate_jobs (199),
    the fills at 170 and 197 with the tests around both; a [job] display (187) in the loop over activate_jobs, the
    fill at 170 and the test around the call; one (207) in the loop over update_jobs, the fill at 175
    under the else of the sort."""
    calls = {
        "failed": "self.task_buffer.updateJobs(failed_jobs, True)",
        "waiting": "self.task_buffer.keepJobs(waiting_jobs)",
        "activated": "self.task_buffer.activateJobs(activate_jobs)",
        "updated": "self.task_buffer.updateJobs(update_jobs, True)",
        "one activated": "self.task_buffer.activateJobs([job])",
        "one updated": "self.task_buffer.updateJobs([job], True)",
    }
    names = list(calls)
    got = dict(zip(names, _hrs_sorts(tmp_path, [[_RUN, ("update_jobs", calls[name])] for name in names]), strict=True))
    status = (_uj('if job.jobStatus in ["failed", "cancelled"]:'), "jobStatus", "in", ["'failed'", "'cancelled'"])
    waiting = (_uj('elif job.jobStatus == "waiting":'), "jobStatus", "==", ["'waiting'"])
    no_input = (_uj('elif job.dispatchDBlock == "NULL":'), "dispatchDBlock", "==", ["'NULL'"])
    events = _uj("if job.notDiscardEvents() and job.allOkEvents()")

    def test(one, holds):
        return (one[0], holds, one[1], one[2], one[3])

    assert got["failed"] == [([_uj("failed_jobs.append(job)")], "failed_jobs", [test(status, True)])]
    assert got["waiting"] == [
        ([_uj("waiting_jobs.append(job)")], "waiting_jobs", [test(status, False), test(waiting, True)])
    ]
    assert got["activated"] == [
        (
            [_uj("activate_jobs.append(job)"), _uj("new_activate_jobs.append(job)")],
            "activate_jobs",
            [test(status, False), test(waiting, False), test(no_input, True), (events, False, "", "", [])],
        )
    ]
    events_updated = next(
        number
        for number, line in enumerate(HRS_FILES.splitlines(), 1)
        if number > _uj("for job in update_jobs:") and "if job.notDiscardEvents()" in line
    )
    assert got["updated"] == [
        (
            [_uj("update_jobs.append(job)"), _uj("new_update_jobs.append(job)")],
            "update_jobs",
            [test(status, False), test(waiting, False), test(no_input, False), (events_updated, False, "", "", [])],
        )
    ]
    assert got["one updated"] == [
        (
            [_uj("update_jobs.append(job)")],
            "update_jobs",
            [test(status, False), test(waiting, False), test(no_input, False), (events_updated, True, "", "", [])],
        )
    ]
    assert got["one activated"] == [
        (
            [_uj("activate_jobs.append(job)")],
            "activate_jobs",
            [test(status, False), test(waiting, False), test(no_input, True), (events, True, "", "", [])],
        )
    ]


def test_a_container_not_traced_and_a_call_not_into_the_function_give_no_sort(tmp_path):
    """A list filled by extend or changed by another method (remove), filled from a loop over a list the function did
    not fill from what it was handed, or one that may be the handed list itself, is not traced: no sort -- nor for a call handing it beside a list that is
    traced.  A pair of calls whose first does not land in the function of the second (run's two calls; the call
    into extended, then update_jobs' call) is no sort either."""
    got = _hrs_sorts(
        tmp_path,
        [
            [("run", "self.extended("), ("extended", "self.task_buffer.updateJobs(failed_jobs, True)")],
            [("run", "self.own_list("), ("own_list", "self.task_buffer.updateJobs(failed_jobs, True)")],
            [("run", "self.mixed("), ("mixed", "self.task_buffer.updateJobs(failed_jobs, True)")],
            [("run", "self.removed("), ("removed", "self.task_buffer.updateJobs(failed_jobs, True)")],
            [("run", "self.two_lists("), ("two_lists", "self.task_buffer.moveJobs(failed_jobs, own_jobs)")],
            [_RUN, ("run", "self.extended(")],
            [("run", "self.extended("), ("update_jobs", "self.task_buffer.updateJobs(failed_jobs, True)")],
        ],
    )
    assert got == [[], [], [], [], [], [], []]


def test_a_test_around_both_the_sort_and_the_call_is_said_once_and_a_test_of_another_name_has_no_column(tmp_path):
    """guarded sorts and hands its list on under ``if self.mode == "all":``: the test is said once, with no column
    (it tests no element); the list's call hands a parameter beside it, which is no container."""
    (got,) = _hrs_sorts(
        tmp_path, [[("run", "self.guarded("), ("guarded", "self.task_buffer.updateJobs(failed_jobs, flag)")]]
    )
    mode = _hrs_at("guarded", 'if self.mode == "all":')
    status = _hrs_at("guarded", 'if job.jobStatus == "failed":')
    assert got == [
        (
            [_hrs_at("guarded", "failed_jobs.append(job)")],
            "failed_jobs",
            [(mode, True, "", "", []), (status, True, "jobStatus", "==", ["'failed'"])],
        )
    ]
