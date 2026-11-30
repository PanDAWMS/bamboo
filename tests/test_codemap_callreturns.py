"""MapFragment.call_returns (bamboo.codemap.panda.callreturns): the returns of each function a call in an ``if`` /
``while`` test reads, with their values and the tests holding them."""

from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.recognizers import progress, sqlwrite

MAP_ID, VERSION = "m", "v"

#: RU: pin s's EntityModule.compare_share_task and get_share_for_task (entity_module 726-800) whole, the shares'
#: reload and the rtype lookup stood in for.
RU_ENTITY = '''
import re


class EntityModule:
    def __init__(self):
        self.leave_shares = []
        self.rtypes = {}
        self._log_stream = None

    def reload_shares(self):
        return None

    def get_rtype_site(self, site):
        return self.rtypes.get(site)

    def compare_share_task(self, share, task):
        """
        Logic to compare the relevant fields of share and task.
        Return: False if some condition does NOT match. True if all conditions match.
        """
        if share.prodsourcelabel is not None and task.prodSourceLabel is not None and re.match(share.prodsourcelabel, task.prodSourceLabel) is None:
            return False

        working_group = task.workingGroup
        if working_group is None:
            working_group = " "

        if share.workinggroup is not None and working_group is not None and re.match(share.workinggroup, working_group) is None:
            return False

        if share.campaign is not None and task.campaign and re.match(share.campaign, task.campaign) is None:
            return False

        if share.processingtype is not None and task.processingType is not None and re.match(share.processingtype, task.processingType) is None:
            return False

        if share.transpath is not None and task.transPath is not None and re.match(share.transpath, task.transPath) is None:
            return False

        if share.rtype is not None and task.site is not None:
            try:
                site = task.site.split(",")[0]  # if task assigned to more than one site, take the first one
                rtype_site = self.get_rtype_site(site)
                if rtype_site and re.match(share.rtype, rtype_site) is None:
                    return False
            except Exception:
                return False

        return True

    def get_share_for_task(self, task):
        """
        Return the share based on a task specification
        """
        self.reload_shares()
        selected_share_name = "Undefined"

        for share in self.leave_shares:
            if self.compare_share_task(share, task):
                selected_share_name = share.name
                break

        if selected_share_name == "Undefined":
            self._log_stream.warning(f"No share matching jediTaskId={task.jediTaskID}")
        return selected_share_name
'''

#: RU: pin s's PostProcessorBase.isTaskGoalReached (195-207) whole -- a value read off a call -- and three shapes the
#: corpus's tested functions do not hold: a body a run falls off, a bare return, a generator, and a function called
#: only outside a test.
RU_GOAL = '''
class PostProcessor:
    def getTaskCompleteness(self, taskSpec):
        return (0, 0, taskSpec.done)

    def isTaskGoalReached(self, taskSpec):
        """
        Check whether the task completeness reached the goal set on the task.
        """
        if taskSpec.goal is None:
            return False
        taskCompleteness = self.getTaskCompleteness(taskSpec)[-1]
        return taskCompleteness >= taskSpec.goal

    def is_ready(self, taskSpec):
        if taskSpec.status == "ready":
            return True

    def has_goal(self, taskSpec):
        if taskSpec.goal is None:
            return
        return taskSpec.goal

    def specs(self, taskSpec):
        yield taskSpec

    def counted(self, taskSpec):
        return 1

    def check(self, taskSpec):
        number = self.counted(taskSpec)
        if self.isTaskGoalReached(taskSpec):
            return number
        while self.is_ready(taskSpec):
            break
        if not self.has_goal(taskSpec):
            return 0
        if any(self.specs(taskSpec)):
            return 0
        return None
'''


def _ru_build(tmp_path, text):
    """Read *text* as the build does -- the reach rows, the value reader -- and fill MapFragment.call_returns.
    Returns the records by function name."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import MapFragment, SourceModule
    from bamboo.codemap.panda import callreturns
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    rel = "pkg/ru.py"
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    _source, tree = calls_mod.parsed(path)
    modules = [SourceModule(package="pkg", rel_path=rel, tree=tree, source=text, blob_sha=blob_sha(text))]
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
        callreturns.attach(fragment, modules, values)
    return {one.owner.rpartition(".")[2]: one for one in fragment.call_returns}


def _ru_at(text, snippet, after=1):
    return next(number for number, line in enumerate(text.splitlines(), 1) if number >= after and snippet in line)


def test_a_function_a_test_calls_says_each_return_its_value_and_the_tests_holding_it(tmp_path):
    """RU (P138): get_share_for_task's ``if self.compare_share_task(share, task):`` reads compare_share_task's value.
    Its seven ``return False`` each sit under the field test before it, 755 under 750's rtype test and 754's, 757 in
    the ``except`` (a raise in the try's body), and ``return True`` under none.  No other function a test calls:
    re.match is outside the corpus, and get_rtype_site's call is no test's."""
    found = _ru_build(tmp_path, RU_ENTITY)
    assert sorted(found) == ["compare_share_task"]
    record = found["compare_share_task"]
    text = RU_ENTITY
    assert record.line == _ru_at(text, "def compare_share_task")
    assert record.tests == [f"pkg/ru.py:{_ru_at(text, 'if self.compare_share_task(share, task):')}"]
    fields = ["share.prodsourcelabel", "share.workinggroup", "share.campaign", "share.processingtype", "share.transpath"]
    tests = [_ru_at(text, f"if {one} is not None") for one in fields]
    rtype = _ru_at(text, "if share.rtype is not None")
    site = _ru_at(text, "if rtype_site and")
    handler = _ru_at(text, "except Exception:", rtype)
    expected = [(test + 1, "False", [(test, False)], 0) for test in tests]
    expected += [
        (site + 1, "False", [(rtype, False), (site, False)], 0),
        (handler + 1, "False", [(rtype, False)], handler),
        (_ru_at(text, "return True"), "True", [], 0),
    ]
    assert [
        (one.line, one.value, [(test.line, test.orelse) for test in one.tests], one.handler) for one in record.returns
    ] == expected
    assert not any(one.fall or one.sources or one.stops for one in record.returns)


def test_a_return_of_a_value_says_its_ways_and_a_body_run_off_its_end_returns_none(tmp_path):
    """isTaskGoalReached's ``return taskCompleteness >= taskSpec.goal`` is no constant: its ways say it.  is_ready
    returns True under its test and None where a run falls off past it (the test's else); has_goal's bare ``return``
    is None too.  The generator ``specs``, whose call hands back no return, and ``counted``, called outside a test,
    have no record."""
    found = _ru_build(tmp_path, RU_GOAL)
    assert sorted(found) == ["has_goal", "isTaskGoalReached", "is_ready"]
    text = RU_GOAL
    goal = found["isTaskGoalReached"]
    assert goal.tests == [f"pkg/ru.py:{_ru_at(text, 'if self.isTaskGoalReached(taskSpec):')}"]
    first, last = goal.returns
    assert (first.line, first.value) == (_ru_at(text, "return False"), "False")
    assert (last.line, last.value) == (_ru_at(text, "return taskCompleteness >= taskSpec.goal"), "")
    assert last.sources or last.stops
    ready = found["is_ready"]
    assert ready.tests == [f"pkg/ru.py:{_ru_at(text, 'while self.is_ready(taskSpec):')}"]
    test = _ru_at(text, 'if taskSpec.status == "ready":')
    assert [(one.line, one.fall, one.value, [(t.line, t.orelse) for t in one.tests]) for one in ready.returns] == [
        (test, True, "None", [(test, True)]),
        (test + 1, False, "True", [(test, False)]),
    ]
    goal_test = _ru_at(text, "if taskSpec.goal is None:", _ru_at(text, "def has_goal"))
    assert [(one.line, one.value, bool(one.sources or one.stops)) for one in found["has_goal"].returns] == [
        (goal_test + 1, "None", False),
        (goal_test + 2, "", True),
    ]
