"""Map lane 2's parts: loop cuts a flag carries (the querier's ask A); rows a value holds only at a part of it
(ask H)."""

from __future__ import annotations

import ast
import json

from bamboo.codemap.panda import attribution, flow, heldfrom, keycolumns, sql
from bamboo.codemap.panda.recognizers import loopcut, progress, sqlwrite
from bamboo.codemap.pathcond import attach_parents
from tests.test_codemap import _SPECS, MAP_ID, VERSION, _keyed_corpus, _module

_REL = "pandaserver/daemons/scripts/datasetManager.py"

#: ``ActivatorWithRuleThr.run``'s shape: the reason is printed in the loop over a job's files, where the flag is
#: given the value that drops the job, and the ``continue`` of the loop over the jobs says nothing.
_ACTIVATOR = '''
def run(self):
    actJobs = []
    for tmpJob in jobs:
        allOK = True
        for tmpFile in tmpJob.Files:
            if tmpFile.type == "input" and tmpFile.status != "ready":
                if tmpFile.status != "ready":
                    allOK = False
                    _logger.debug(f"{tmpJob.PandaID} skip since {tmpFile.scope}:{tmpFile.lfn} is missing with rule")
                    break
        if not allOK:
            continue
        _logger.debug(f"{tmpJob.PandaID} to activate")
        actJobs.append(tmpJob)
    taskBuffer.activateJobs(actJobs)
'''


def _cuts(source: str):
    return loopcut.extract([_module(source, _REL)], MAP_ID, VERSION, set())


def test_a_flag_carries_the_cut_from_the_print_beside_its_binding():
    cuts, silent = _cuts(_ACTIVATOR)

    assert [cut.message for cut in cuts] == ["{} skip since {}:{} is missing with rule"]
    cut = cuts[0]
    assert cut.loop_line == 4 and cut.anchor is not None and cut.anchor.line_start == 13
    assert cut.conditions == [
        "tmpFile.type == 'input' and tmpFile.status != 'ready'",
        "tmpFile.status != 'ready'",
        "not allOK",
    ]
    assert "allOK" in cut.inputs and cut.log_level == "debug"
    assert silent == 0


def test_a_print_beside_a_flags_default_does_not_say_why_it_stayed():
    """``register_dispatch_datasets``: the flag starts ``False`` beside a print every turn makes, and a retry loop
    sets it ``True``; the print says nothing of why the dataset was skipped."""
    source = '''
def run(self):
    for block in blocks:
        tmp_logger.debug(f"register_dataset {block}")
        is_ok = False
        for attempt in range(3):
            try:
                rucioAPI.register_dataset(block)
                is_ok = True
                break
            except Exception:
                tmp_logger.error("register_dataset : failed")
        if not is_ok:
            continue
        done.append(block)
'''
    cuts, silent = _cuts(source)

    assert cuts == [] and silent == 1


def test_a_flag_given_its_value_without_a_print_leaves_the_cut_silent():
    source = '''
def run(self):
    for item in items:
        skip = False
        for part in item.parts:
            if part.bad:
                skip = True
                break
        if skip:
            continue
        keep.append(item)
'''
    cuts, silent = _cuts(source)

    assert cuts == [] and silent == 1


def test_a_guard_on_a_computed_value_carries_nothing():
    source = '''
def run(self):
    for item in items:
        allOK = self.check(item)
        if not allOK:
            continue
        keep.append(item)
'''
    cuts, silent = _cuts(source)

    assert cuts == [] and silent == 1


def test_a_continue_that_prints_its_own_reason_keeps_it():
    """``killUnusedEventServiceConsumers``' ``if not deletedFlag:``: the sentence beside the exit is the cut's
    name, as before; the flag's prints are read only where the exit says nothing."""
    source = '''
def run(self):
    for pandaID in ids:
        deletedFlag = False
        for table in tables:
            if self.delete(table, pandaID):
                tmp_log.debug(f"deleted {pandaID}")
                deletedFlag = True
                break
        if not deletedFlag:
            tmp_log.debug(f"skip to kill {pandaID} as already deleted")
            continue
        killed.append(pandaID)
'''
    cuts, silent = _cuts(source)

    assert [cut.message for cut in cuts] == ["skip to kill {} as already deleted"]
    assert silent == 0


def test_each_binding_that_takes_the_exit_names_its_own_cut_in_source_order():
    """A print before the binding in its block says the way as well as one after it."""
    source = '''
def run(self):
    for pandaID in ids:
        notToDelete = False
        for table in tables:
            if self.isMerge(table):
                tmp_log.debug(f"skip to kill merge {pandaID}")
                notToDelete = True
                break
            if self.isJumbo(table):
                tmp_log.debug(f"skip to kill jumbo {pandaID}")
                notToDelete = True
                break
        if notToDelete:
            continue
        killed.append(pandaID)
'''
    cuts, silent = _cuts(source)

    assert [(cut.message, cut.order) for cut in cuts] == [
        ("skip to kill merge {}", 0),
        ("skip to kill jumbo {}", 1),
    ]
    assert all(cut.anchor is not None and cut.anchor.line_start == 15 for cut in cuts)
    assert silent == 0


def _function(source: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    attach_parents(tree)
    func = tree.body[0]
    assert isinstance(func, ast.FunctionDef)
    return func


def _statements(func: ast.AST, kind: type) -> list:
    return sorted(
        (node for node in ast.walk(func) if isinstance(node, kind)), key=lambda node: node.lineno
    )


def test_carried_answers_each_binding_that_takes_the_exit_with_the_prints_that_say_it():
    func = _function(_ACTIVATOR)
    exit_ = _statements(func, ast.Continue)[0]
    prints = [node for node in _statements(func, ast.Expr) if isinstance(node.value, ast.Call)]

    ways = flow.carried(exit_, prints)

    assert [(way.binding.lineno, [one.lineno for one in way.prints]) for way in ways] == [(9, [10])]


def test_carried_answers_nothing_for_a_test_the_literals_do_not_settle():
    source = '''
def run(self):
    for item in items:
        flag = False
        if item.bad:
            tmpLog.debug("bad")
            flag = True
        if flag and item.size > limit:
            continue
        keep.append(item)
'''
    func = _function(source)
    exit_ = _statements(func, ast.Continue)[0]
    prints = [node for node in _statements(func, ast.Expr) if isinstance(node.value, ast.Call)]

    assert flow.carried(exit_, prints) == []


#: getTasksToBeProcessed_JEDI's shape: each task's template is fetched into the task, the task put with the cloud in a
#: tuple appended to a list a map holds per task, and the map's items returned as a list; the generator hands each
#: tuple's cloud on.  And bulk_fetch_panda_ids': a sequence's values appended to a list returned sorted.
_TASKS_PROXY = """
from pandaserver.taskbuffer.Specs import JediTaskSpec


class TaskModule:
    def getTasks_JEDI(self, cloudName, jediTaskIDs):
        return_map = {}
        for jediTaskID in jediTaskIDs:
            task_spec = JediTaskSpec()
            self.cur.execute("SELECT jobParamsTemplate FROM ATLAS_PANDA.JEDI_JobParams_Template WHERE jediTaskID=:jediTaskID ", {":jediTaskID": jediTaskID})
            for (clobJobP,) in self.cur:
                task_spec.jobParamsTemplate = clobJobP
                break
            if jediTaskID not in return_map:
                return_map[jediTaskID] = []
            return_map[jediTaskID].append((task_spec, cloudName, None))
        return_list = []
        for tmpJediTaskID, tmpTaskDsList in return_map.items():
            return_list.append((tmpJediTaskID, tmpTaskDsList))
        return return_list

    def fetch_ids(self, n):
        new_ids = []
        var_map = {":nIDs": n}
        sqlFID = "SELECT ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ.nextval FROM "
        sqlFID += "(SELECT level FROM dual CONNECT BY level<=:nIDs) "
        self.cur.execute(sqlFID, var_map)
        resFID = self.cur.fetchall()
        for (id,) in resFID:
            new_ids.append(id)
        return sorted(new_ids)
"""

_TASKS_CALLER = """
from pandaserver.taskbuffer.Specs import JediTaskSpec
from pandaserver.taskbuffer.db_proxy_mods.task_module import TaskModule


class Generator:
    def __init__(self, proxy: TaskModule):
        self.proxy = proxy

    def run(self, cloud, ids):
        tmpList = self.proxy.getTasks_JEDI(cloud, ids)
        for tmpJediTaskID, inputList in tmpList:
            for taskSpec, cloudName, inputChunk in inputList:
                self.doGenerate(taskSpec, cloudName)
        new_ids = self.proxy.fetch_ids(3)
        self.setID(new_ids[0])

    def doGenerate(self, taskSpec: JediTaskSpec, cloudName):
        pass

    def setID(self, pandaID):
        pass
"""


def _handed(tmp_path, function: str, parameter: str):
    """The ParameterFrom of *function*'s *parameter* in the generator, over the proxy and the generator above."""
    proxy, caller = "pandaserver/taskbuffer/db_proxy_mods/task_module.py", "pandajedi/jediorder/Generator.py"
    modules, calls, record = _keyed_corpus(
        tmp_path, {"pandaserver/taskbuffer/Specs.py": _SPECS, proxy: _TASKS_PROXY, caller: _TASKS_CALLER}
    )
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    trees = {module.rel_path: module.tree for module in modules}
    target = next(
        node for node in ast.walk(trees[caller]) if isinstance(node, ast.FunctionDef) and node.name == function
    )
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms(
            junctions, sites, trees, calls, record, parameters=[(caller, target, parameter)]
        )
    (found,) = [one for one in parameters if one.owner.endswith(f"::{function}") and one.parameter == parameter]
    return found


def test_rows_a_value_holds_only_at_a_part_of_it_are_not_the_value(tmp_path):
    """The template fetched into each tuple's task is no item of the tuple's cloud: the loop over the map's items is
    read by its binding, through the map, not ended at the template's rows."""
    found = _handed(tmp_path, "doGenerate", "cloudName")

    assert found.sources
    assert not [one for one in found.sources if one.kind == "rows"]
    assert not [one for one in found.sources if one.name.endswith("[1]")]


def test_a_part_the_carry_names_is_kept_beside_the_value_read_by_its_form(tmp_path):
    """``sorted(new_ids)`` holds the sequence's values at its elements: read by its form too, its element is still
    the sequence's value."""
    found = _handed(tmp_path, "setID", "pandaID")

    assert [one.kind for one in found.sources if one.kind == "sequence"] == ["sequence"]


#: JobGeneratorThread.runImpl's shape: one binding of the cloud per input, a print of it and of a part of the task,
#: then the call handing both on; and the other shapes: a print on one arm only, the name bound again after the print.
_PRINTS_CALLER = """
class Generator:
    def runImpl(self, inputs):
        for taskSpec, cloudName, inputChunk in inputs:
            tmpLog.info(f"start to generate with VO={taskSpec.vo} cloud={cloudName}")
            self.doGenerate(taskSpec, cloudName)

    def oneArm(self, inputs):
        for taskSpec, cloudName, inputChunk in inputs:
            if taskSpec.vo == "atlas":
                tmpLog.info(f"cloud={cloudName}")
            self.doGenerate(taskSpec, cloudName)

    def boundAgain(self, inputs):
        for taskSpec, cloudName, inputChunk in inputs:
            tmpLog.info(f"cloud={cloudName}")
            cloudName = "WORLD"
            self.doGenerate(taskSpec, cloudName)

    def brokered(self, inputs):
        for taskSpec, cloudName, inputChunk in inputs:
            tmpLog.info(f"VO={taskSpec.vo} cloud={cloudName}")
            self.broker.doBrokerage(taskSpec, cloudName)
            self.doGenerate(taskSpec, cloudName)

    def doGenerate(self, taskSpec, cloudName: str | None):
        pass
"""


def _handed_prints(tmp_path, parameter: str):
    rel = "pandajedi/jediorder/Generator.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: _PRINTS_CALLER})
    trees = {module.rel_path: module.tree for module in modules}
    target = next(
        node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "doGenerate"
    )
    with sql.across_calls(calls):
        _guards, parameters, *_rest = heldfrom.guard_froms([], [], trees, calls, record, parameters=[(rel, target, parameter)])
    (found,) = [one for one in parameters if one.parameter == parameter]
    return found


def test_a_callers_print_holds_the_value_its_call_hands(tmp_path):
    """The print is the last of the name's bindings and it on every way to the call: its record says the value the
    call handed.  Not a print on one arm only, nor one before the name is bound again.  A call between handing the
    value on changes nothing in place where the parameter is declared ``str | None``."""
    found = _handed_prints(tmp_path, "cloudName")

    rel = "pandajedi/jediorder/Generator.py"
    assert sorted((one.at, one.statement, one.hole, one.expression, one.steps) for one in found.printed) == [
        (f"{rel}:24", f"{rel}:22", 1, "cloudName", []),
        (f"{rel}:6", f"{rel}:5", 1, "cloudName", []),
    ]


def test_a_callers_print_of_a_part_of_the_value_says_the_part(tmp_path):
    """And not past a call that may change the object in place, the parameter declared nothing."""
    found = _handed_prints(tmp_path, "taskSpec")

    rel = "pandajedi/jediorder/Generator.py"
    assert [(one.at, one.hole, one.expression, one.steps) for one in found.printed] == [
        (f"{rel}:6", 0, "taskSpec.vo", [".vo"])
    ]


def test_a_value_put_in_a_list_a_map_holds_reads_back_to_what_was_put(tmp_path):
    """getTasksToBeProcessed_JEDI's shape, read on past the map and the list stored in it: the cloud each tuple holds
    is the getter's parameter (ask H's second part).  The list the map stores keeps its puts as the map's value, and
    the append on the map's item puts into that list."""
    found = _handed(tmp_path, "doGenerate", "cloudName")

    reached = [(one.kind, one.name, one.site_owner.rpartition("::")[2]) for one in found.sources if one.kind == "parameter"]
    assert reached == [("parameter", "cloudName", "getTasks_JEDI")]
    # Not the tuple's other elements: the list stored at the pair's [1] is read there, not at the pair whole.
    assert not [one for one in found.sources if one.kind in ("call", "constant", "object")]


_INNER_PUTS = """
class Broker:
    def run(self, sites, logger):
        weightMap = {}
        for site in sites:
            if site.weight not in weightMap:
                weightMap[site.weight] = []
            weightMap[site.weight].append((site, f"ok {site.name} by {logger}"))
        self.use(weightMap)

    def use(self, candidates):
        pass
"""


def test_a_change_inside_a_part_records_no_value_on_the_container(tmp_path):
    """``weightMap[w].append((site, msg))`` says which part changed and how on the map's way; what it puts is said only
    where an element is taken past the map -- every logger buffer and broker map would otherwise copy each put's value
    into every record holding the container."""
    rel = "pandajedi/jedibrokerage/Broker.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: _INNER_PUTS})
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "use")
    with sql.across_calls(calls):
        _guards, parameters, *_rest = heldfrom.guard_froms([], [], trees, calls, record, parameters=[(rel, target, "candidates")])
    (found,) = [one for one in parameters if one.parameter == "candidates"]
    changes = [change for source in found.sources for change in source.changes]
    assert {(change.kind, change.what) for change in changes} >= {("store", ""), ("inner", "append")}
    assert all(not change.value for change in changes if change.kind == "inner")
    assert [one.name for change in changes if change.kind == "store" for one in change.value] == ["[]"]


#: getDispatchDatasetsPerUser / doForPreStaging's shape: a map made empty keyed by a row's workingGroup or its user,
#: returned; the caller loops over its items and hands each key on.  And the same map given more keys another way.
_KEYED_PROXY = """
class MiscModule:
    def getDispatchDatasetsPerUser(self, vo):
        userDispMap = {}
        self.cur.execute("SELECT prodUserName,workingGroup FROM ATLAS_PANDA.jobsDefined4 WHERE vo=:vo ", {":vo": vo})
        resJ = self.cur.fetchall()
        for prodUserName, workingGroup in resJ:
            uid = workingGroup if workingGroup is not None else prodUserName
            userDispMap.setdefault(uid, {})
        return userDispMap

    def getMoreUsers(self, vo, other):
        userMap = {}
        self.cur.execute("SELECT prodUserName FROM ATLAS_PANDA.jobsDefined4 WHERE vo=:vo ", {":vo": vo})
        res = self.cur.fetchall()
        for (prodUserName,) in res:
            userMap[prodUserName] = 1
        userMap.update(other)
        return userMap
"""

_KEYED_CALLER = """
from pandaserver.taskbuffer.db_proxy_mods.misc_module import MiscModule


class WatchDog:
    def __init__(self, proxy: MiscModule):
        self.proxy = proxy

    def doForPreStaging(self, vo, other):
        dispUserTasks = self.proxy.getDispatchDatasetsPerUser(vo)
        for userName, userDict in dispUserTasks.items():
            self.note(userName)
        for userName in self.proxy.getMoreUsers(vo, other):
            self.more(userName)

    def note(self, userName):
        pass

    def more(self, userName):
        pass
"""


def _keyed(tmp_path, function: str):
    proxy, caller = "pandaserver/taskbuffer/db_proxy_mods/misc_module.py", "pandajedi/jedidog/WatchDog.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy: _KEYED_PROXY, caller: _KEYED_CALLER})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[caller]) if isinstance(node, ast.FunctionDef) and node.name == function)
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=[(caller, target, "userName")])
    (found,) = [one for one in parameters if one.owner.endswith(f"::{function}") and one.parameter == "userName"]
    return found


def test_a_key_of_a_map_made_empty_is_what_its_puts_were_keyed_by(tmp_path):
    """The user a loop over the returned map's items takes is the row's workingGroup or its user (ask AE)."""
    found = _keyed(tmp_path, "note")

    columns = sorted(one.column for one in found.sources if one.kind == "rows")
    assert columns == ["jobsdefined4.produsername", "jobsdefined4.workinggroup"]


def test_a_key_put_no_reading_says_keeps_the_map_beside_the_keys_read(tmp_path):
    """``userMap.update(other)`` may put keys no put spells: the map stays a way beside the row's user, not a set of
    keys narrowed to the ones read."""
    found = _keyed(tmp_path, "more")

    assert [one.column for one in found.sources if one.kind == "rows"] == ["jobsdefined4.produsername"]
    assert [one.made_empty for one in found.sources if one.made_empty] == ["mapping"]


_NESTED_PROXY = """
class TaskModule:
    def removeFiles(self, jediTaskID, datasetIDs):
        lfnMap = {}
        for datasetID in datasetIDs:
            if datasetID not in lfnMap:
                lfnMap[datasetID] = {}
            self.cur.execute("SELECT lfn,fileID FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE jediTaskID=:jediTaskID ",
                             {":jediTaskID": jediTaskID})
            tmpRes = self.cur.fetchall()
            for lfn, fileID in tmpRes:
                items = lfn.split(".")
                idx = items[1] + items[2]
                if idx not in lfnMap[datasetID]:
                    lfnMap[datasetID][idx] = []
                lfnMap[datasetID][idx].append(fileID)
        for datasetID in datasetIDs:
            for idx, fileIDs in lfnMap[datasetID].items():
                self.note(idx, fileIDs)

    def note(self, idx, fileIDs):
        pass
"""


def _nested(tmp_path, parameter: str):
    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy: _NESTED_PROXY})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[proxy]) if isinstance(node, ast.FunctionDef) and node.name == "note")
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=[(proxy, target, parameter)])
    (found,) = [one for one in parameters if one.parameter == parameter]
    return found


def test_a_key_of_a_dict_stored_in_a_map_is_what_its_items_were_stored_under(tmp_path):
    """removeFilesIndexInconsistent_JEDI's ``lfnMap[datasetID][idx] = []``: a key of ``lfnMap[datasetID]`` is idx, made
    from a row's lfn -- not the map kept beside the dict stored in it, nor that dict with its key unread."""
    found = _nested(tmp_path, "idx")

    assert [(one.kind, one.column) for one in found.sources] == [("rows", "jedi_dataset_contents.lfn")]


def test_a_put_into_a_part_of_a_part_puts_nothing_into_the_first_part(tmp_path):
    """``lfnMap[datasetID][idx].append(fileID)`` puts fileID into the list under idx: an element of
    ``lfnMap[datasetID]`` is that list, not a fileID."""
    found = _nested(tmp_path, "fileIDs")

    assert "jedi_dataset_contents.fileid" not in [one.column for one in found.sources if not one.steps]
    assert any(one.made_empty == "mapping" and one.steps == ["[*]"] for one in found.sources)


def test_a_change_levelled_again_keeps_its_readings():
    """A change's put value is levelled once (the same reading however often a way holding it is put) and its key's
    reading is not levelled at all (a key's ways carry no changes): ways holding SiteCandidate's
    ``self.overriddenAttrs[key] = ...`` from two readings of the candidate compare equal and are recorded once."""
    read = heldfrom._once(lambda: ())
    change = heldfrom._Change("m.py:1", "inner", "*", "x[k]", (), (), pending=read, key_pending=read)

    once, again = heldfrom._own_level(change), heldfrom._own_level(change)

    assert once == again
    assert once.key_pending is read
    assert once.pending is not read and heldfrom._own_level(once).pending is heldfrom._own_level(once).pending


_NUMBERED_PROXY = """
class TaskModule:
    def ranked(self, jediTaskID):
        self.cur.execute("SELECT lfn,fileID FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE jediTaskID=:jediTaskID ",
                         {":jediTaskID": jediTaskID})
        tmpRes = self.cur.fetchall()
        lfns = []
        for lfn, fileID in tmpRes:
            lfns.append(lfn)
        for idx, one in enumerate(lfns):
            self.note(idx, one)
        for idx, one in enumerate(lfns, 1):
            self.later(idx)
        loops = [(lfns, True)]
        loops.append((lfns, False))
        for idx, (part, check) in enumerate(loops):
            self.nested(idx, part, check)

    def note(self, idx, one):
        pass

    def later(self, idx):
        pass

    def nested(self, idx, part, check):
        pass
"""


def _numbered(tmp_path, function: str, parameter: str):
    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy: _NUMBERED_PROXY})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[proxy]) if isinstance(node, ast.FunctionDef) and node.name == function)
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=[(proxy, target, parameter)])
    (found,) = [one for one in parameters if one.parameter == parameter]
    return found


def test_an_enumerate_target_s_index_is_the_position_and_its_element_the_list_s(tmp_path):
    """AtlasProdJobBroker's ``for weightIdx, tmpWeight in enumerate(weightList)``: the index is a value enumerate
    makes, not the element's ``[0]``; the element is what the list holds, the row's lfn."""
    assert [(one.kind, one.name, one.steps) for one in _numbered(tmp_path, "note", "idx").sources] == [
        ("call", "enumerate", [])
    ]
    assert [(one.kind, one.column) for one in _numbered(tmp_path, "note", "one").sources] == [
        ("rows", "jedi_dataset_contents.lfn")
    ]


def test_an_enumerate_start_is_said_with_the_position(tmp_path):
    assert [one.name for one in _numbered(tmp_path, "later", "idx").sources] == ["enumerate(start=1)"]


def test_a_name_in_a_tuple_inside_a_loop_target_is_read_slot_by_slot(tmp_path):
    """AtlasAnalJobBroker's ``for i_loop, (scanSiteList, checkDataLocality) in enumerate(scan_site_list_loops)``:
    checkDataLocality is each pair's ``[1][1]`` -- True or False --, not any element of the pair (the position, the
    tuple, the list)."""
    assert sorted(one.name for one in _numbered(tmp_path, "nested", "check").sources) == ["False", "True"]
    part = _numbered(tmp_path, "nested", "part").sources
    assert {one.kind for one in part} == {"unknown", "rows"} and "enumerate" not in [one.name for one in part]
    assert [one.name for one in _numbered(tmp_path, "nested", "idx").sources] == ["enumerate"]


_SETS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def sent(self, shard):
        tmp_log = LogWrapper(_logger, "<sent>")
        self.cur.execute("SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "sent"})
        res = self.cur.fetchall()
        good = set()
        for (panda_id,) in res:
            good.add(int(panda_id))
        asked = set()
        for one in shard:
            asked.add(int(one))
        locked = asked - good
        tmp_log.debug(f"set {','.join([str(i) for i in good])}")  # K1
        tmp_log.debug(f"sorted {sorted(good)}")  # K3
        if locked:
            tmp_log.debug(f"skip {','.join([str(i) for i in locked])}")  # K4
        tmp_log.debug(f"n {len(good)}")  # K5
        given = set()
        for (panda_id,) in res:
            given.add(panda_id)
        given.update(shard)
        tmp_log.debug(f"given {sorted(given)}")
        for (panda_id,) in res:
            tmp_log.debug(f"before {panda_id - 1}")  # K7
"""


def _set_holes(tmp_path):
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    fragment = _runs_build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_SETS)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.sent")]
    return {(hole.expression, hole.line): hole for st in node.statements for row in st.rows for hole in row.holes}


def _set_line(marker: str) -> int:
    (found,) = [n for n, held in enumerate(_SETS.splitlines(), 1) if held.rstrip().endswith(f"# {marker}")]
    return found


def test_a_set_filled_by_add_prints_its_values_joined_or_whole(tmp_path):
    """reassignShare's ``set tasks {",".join([str(i) for i in good_taskid_set])}``: a set made ``set()`` and filled by
    ``add`` with each row's value is read as a list appended to -- joined or sorted, the hole prints several of that
    column's values; its length is a count, not one of them; a set also updated from elsewhere is not read."""
    holes = _set_holes(tmp_path)

    for expression, marker in (("','.join([str(i) for i in good])", "K1"), ("sorted(good)", "K3")):
        hole = holes[(expression, _set_line(marker))]
        assert (hole.columns, hole.listed) == (["JobSpec.PandaID"], True), expression
    assert holes[("len(good)", _set_line("K5"))].columns == []
    assert holes[("panda_id - 1", _set_line("K7"))].columns == []  # a number's difference is no value of the column
    tree = ast.parse(_SETS)
    attach_parents(tree)
    sent = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "sent")
    printed = {node.id: node for node in ast.walk(sent) if isinstance(node, ast.Name) and node.id in ("good", "given")}
    assert keycolumns.appended(sent, printed["good"]) is not None
    assert keycolumns.appended(sent, printed["given"]) is None


def test_a_difference_of_two_sets_prints_the_first_one_s_values(tmp_path):
    """reassignShare's ``locked_taskid_set = shard_taskid_set - good_taskid_set``: the locked are among the shard's,
    each ``int`` of a parameter's element -- no column, and no stop on the join or the difference themselves."""
    hole = _set_holes(tmp_path)[("','.join([str(i) for i in locked])", _set_line("K4"))]

    assert hole.columns == []
    assert "value" not in [stop.kind for stop in hole.stops]


_NUMBERED_IN = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def sent(self, panda_ids):
        tmp_log = LogWrapper(_logger, "<sent>")
        tmp_log.debug(f"start {panda_ids}")  # N1
        var_map = {":s": "sent"}
        taken = set()
        i = 0
        for _panda_id in panda_ids:
            panda_id = int(_panda_id)
            var_map[f":pid{i}"] = panda_id
            i += 1
            taken.add(panda_id)
        bindings = ",".join(f":pid{i}" for i in range(len(taken)))
        self.cur.execute(f"UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID IN ({bindings})", var_map)
"""


def test_a_numbered_in_list_written_out_by_hand_is_read_as_the_helper_s(tmp_path):
    """reassignShare's ``var_map[f":jtid{i}"] = jedi_task_id`` over ``for _task_id in shard`` and ``jediTaskID IN
    ({jtid_bindings})`` joined over ``range(len(shard_taskid_set))``: one placeholder for the list, as
    get_sql_IN_bind_variables' -- the list printed at the start is that column's values."""
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    fragment = _runs_build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_NUMBERED_IN)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.sent")]
    (hole,) = [hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "panda_ids"]

    # The list an IN list is filled with prints several of its column's values.
    assert (hole.columns, hole.listed) == (["JobSpec.PandaID"], True)


#: pin s' CoreUtils.create_shards (pandaserver/srvcore/CoreUtils.py 645-667), whole, with what it names.
_SHARDS = '''\
from typing import Generator, TypeVar

_ShardElement = TypeVar("_ShardElement")


def create_shards(input_list: list[_ShardElement], size: int) -> Generator[list[_ShardElement], None, None]:
    """
    Partitions input into shards of a given size for bulk operations.
    @author: Miguel Branco in DQ2 Site Services code

    Args:
        input_list (list): list to be partitioned
        size (int): size of the shards

    Returns:
        list: list of shards

    """
    shard, i = [], 0
    for element in input_list:
        shard.append(element)
        i += 1
        if i == size:
            yield shard
            shard, i = [], 0

    if i > 0:
        yield shard
'''

#: _NUMBERED_IN run in shards of 100, as reassignShare runs its SELECT at 473 over ``jedi_task_ids``.
_SHARDED_IN = _NUMBERED_IN.replace(
    "from pkg.proxy import DBProxy\n", "from pkg.proxy import DBProxy\nfrom pkg.shards import create_shards\n"
).replace(
    '''        var_map = {":s": "sent"}
        taken = set()
        i = 0
        for _panda_id in panda_ids:
            panda_id = int(_panda_id)
            var_map[f":pid{i}"] = panda_id
            i += 1
            taken.add(panda_id)
        bindings = ",".join(f":pid{i}" for i in range(len(taken)))
        self.cur.execute(f"UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID IN ({bindings})", var_map)
''',
    '''        for shard in create_shards(panda_ids, 100):
            var_map = {":s": "sent"}
            taken = set()
            i = 0
            for _panda_id in shard:
                panda_id = int(_panda_id)
                var_map[f":pid{i}"] = panda_id
                i += 1
                taken.add(panda_id)
            bindings = ",".join(f":pid{i}" for i in range(len(taken)))
            self.cur.execute(f"UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID IN ({bindings})", var_map)
''',
)


def test_a_list_whose_shards_fill_an_in_list_prints_that_column_s_values(tmp_path):
    """BJ-6 (b): reassignShare prints ``Start reassigning {jedi_task_ids}`` and runs its SELECT's ``jediTaskID IN
    (...)`` with each shard ``create_shards`` cuts the list into -- a new list holding the parameter's elements, so the
    list itself is used as no key.  Its elements are: the hole prints several of that column's values.  Where the
    shard's elements are each bound alone (``PandaID=:pid``, the key of the row the run writes), the list is not read
    so: a bind of one element, a write's key, is not an IN list's."""
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    assert _SHARDED_IN.count("create_shards(panda_ids, 100)") == 1
    alone = _SHARDED_IN.replace(
        '''            bindings = ",".join(f":pid{i}" for i in range(len(taken)))
            self.cur.execute(f"UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID IN ({bindings})", var_map)
''',
        '''            for _panda_id in shard:
                self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID=:pid", {":s": "sent", ":pid": _panda_id})
''',
    )
    assert alone != _SHARDED_IN
    for name, rows, expected in (("sharded", _SHARDED_IN, (["JobSpec.PandaID"], True)), ("alone", alone, ([], False))):
        fragment = _runs_build(tmp_path / name, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=rows, shards=_SHARDS)
        (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.sent")]
        (hole,) = [
            hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "panda_ids"
        ]
        assert (hole.columns, hole.listed) == expected, name


_ROWCOUNT = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def used(self, panda_ids):
        tmp_log = LogWrapper(_logger, "<used>")
        self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE jobStatus=:old", {":s": "done", ":old": "sent"})
        nRowDone = self.cur.rowcount
        tmp_log.debug(f"done {nRowDone}")  # R1
        nUsedMap = {}
        for panda_id in panda_ids:
            self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID=:pid", {":s": "used", ":pid": panda_id})
            nDiff = self.cur.rowcount
            if nDiff > 0:
                nUsedMap.setdefault(panda_id, 0)
                nUsedMap[panda_id] += nDiff
        for pandaID in nUsedMap:
            nDiff = nUsedMap[pandaID]
            tmp_log.debug(f"{pandaID} {nDiff}")
            varMap = {":s": "counted", ":PandaID": pandaID}
            self.cur.execute("UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID=:PandaID", varMap)
"""


def test_a_count_whose_walk_reaches_a_scalar_bind_is_no_list_of_its_column(tmp_path):
    """BJ-6 (b): ppEventServiceJob prints ``nRowDone``, ``self.cur.rowcount``; the walk of its elements goes on
    through ``nDiff``, the same ``self.cur.rowcount``, summed into a map whose keys a loop binds to ``datasetID``,
    which fills ``datasetID=:datasetID``.  A scalar bind is filled with no list, so the count is no list of that
    column: only an IN list's bind is read for a list's elements."""
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    fragment = _runs_build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_ROWCOUNT)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.used")]
    (hole,) = [hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "nRowDone"]
    assert (hole.columns, hole.listed) == ([], False)


_LAST_COLUMN = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def lock_jobs(self, panda_ids):
        panda_ids = list(panda_ids)
        names, var_map = get_sql_IN_bind_variables(panda_ids, prefix=":pid")
        var_map[":s"] = "locked"
        self.cur.execute(f"UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:s WHERE PandaID IN ({names})", var_map)

    def getJobs(self, nJobs):
        tmp_log = LogWrapper(_logger, "<getJobs>")
        for iJob in range(nJobs):
            self.cur.execute("SELECT jobStatus,PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s", {":s": "activated"})
            resIDs = self.cur.fetchall()
            unchecked = {tmpRes[-1] for tmpRes in resIDs if tmpRes[-1]}
            if unchecked:
                self.lock_jobs(unchecked)
            pandaIDs = []
            for tmpStatus, tmpPandaID in resIDs:
                varMapPL = {":s": tmpStatus}
                tmp_log.debug(str(varMapPL))
                pandaIDs.append(tmpPandaID)
            tmp_log.debug(f"{pandaIDs}")
"""


def test_a_negative_index_is_a_position_where_its_function_knows_the_length(tmp_path):
    """getJobs' ``{tmpRes[-1] for tmpRes in resIDs}`` beside ``for (tmpPandaID, ..., tmpTaskID) in resIDs``: the
    function unpacks the rows to four, so ``tmpRes[-1]`` is the last column, position 3 -- not "a position not known",
    which matched position 0 and walked a printed PandaID's bind map into the IN list of jediTaskIDs.  Here the rows
    are (jobStatus, PandaID): a printed status's bind map is no list of PandaIDs; a printed list of PandaIDs still is.
    Where the length is not known (a container bound twice, two lengths, no unpacking) a negative index stays no
    position."""
    import ast

    from bamboo.codemap import pathcond
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    fragment = _runs_build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_LAST_COLUMN)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.getJobs")]
    holes = {hole.expression: (hole.columns, hole.listed) for st in node.statements for row in st.rows for hole in row.holes}
    assert holes["str(varMapPL)"] == ([], False)
    assert holes["pandaIDs"] == (["JobSpec.PandaID"], True)

    def marked(source: str) -> list[tuple[str, int]]:
        tree = ast.parse(source)
        pathcond.attach_parents(tree)
        pathcond.attach_end_positions(tree)
        return [
            (ast.unparse(one), pathcond.literal_position(one.slice))
            for one in ast.walk(tree)
            if isinstance(one, ast.Subscript) and pathcond.literal_position(one.slice) is not None
        ]

    unpacked = "def f(rows):\n    a = {r[-1] for r in rows}\n    for x, y, z in rows:\n        pass\n"
    assert marked(unpacked) == [("r[-1]", 2)]
    assert marked("def f(rows):\n    for r in rows:\n        p, q = r\n        s = r[-2]\n") == [("r[-2]", 0)]
    assert marked(unpacked.replace("def f(rows):\n", "def f(rows):\n    rows = list(rows)\n")) == []
    assert marked(unpacked + "    for x, y in rows:\n        pass\n") == []
    assert marked("def f(path):\n    return path.split('/')[-1]\n") == []
    assert marked(unpacked.replace("r[-1]", "r[-4]")) == []


def test_a_numbered_in_list_s_loop_and_join_are_read_only_where_they_agree():
    """The join's range is the loop's list or a container the loop fills once per pass; a placeholder used alone is
    not an IN list.  A loop unpacking each row (``for (r,) in rows``) fills the list with the name it unpacks: the
    values are that fill's value, read where the loop binds it -- not the rows, whose elements are tuples."""
    from bamboo.codemap.panda import sql as sql_mod

    tree = ast.parse(
        "def f(xs, rows, leaves):\n"
        "    m = {}\n"
        "    for i, x in enumerate(xs):\n"
        "        m[f':x{i}'] = x\n"
        "    a = ','.join(f':x{i}' for i in range(len(xs)))\n"
        "    n = {}\n"
        "    i = 0\n"
        "    for (r,) in rows:\n"
        "        n[f':r{i}'] = int(r)\n"
        "        i += 1\n"
        "    b = ','.join(f':r{i}' for i in range(len(rows)))\n"
        "    for i, x in enumerate(xs):\n"
        "        m[f':y{i}'] = x\n"
        "    c = ','.join(f':y{i}' for i in range(len(leaves)))\n"
    )
    attach_parents(tree)
    found = sql_mod._numbered_lists(tree.body[0])

    assert [(held.names, held.bind, ast.unparse(held.values)) for held in found] == [
        ("a", ":x__in", "xs"),
        ("b", ":r__in", "int(r)"),
    ]


def test_a_numbered_in_list_s_join_names_only_placeholders_its_loop_bound():
    """The container the join measures is made empty before the loop and filled only there; the counter starts at
    0 and is added to after the bind -- else the join may name a placeholder no pass bound."""
    from bamboo.codemap.panda import sql as sql_mod

    def read(body: str) -> list[str]:
        tree = ast.parse("def f(xs, ys):\n    m = {}\n" + body)
        attach_parents(tree)
        return sorted(held.names for held in sql_mod._numbered_lists(tree.body[0]))

    fill = "    for t in xs:\n        m[f':t{i}'] = t\n        i += 1\n        seen.add(t)\n"
    join = "    a = ','.join(f':t{i}' for i in range(len(seen)))\n"
    assert read("    i = 0\n    seen = set()\n" + fill + join) == ["a"]
    assert read("    i = 0\n    seen = set(ys)\n" + fill + join) == []
    assert read("    i = 0\n    seen = set()\n    seen.add(1)\n" + fill + join) == []
    assert read("    i = 1\n    seen = set()\n" + fill + join) == []
    first = "    for t in xs:\n        i += 1\n        m[f':t{i}'] = t\n        seen.add(t)\n"
    assert read("    i = 0\n    seen = set()\n" + first + join) == []


#: BJ-6 (a): entity_module.py 431-541 (pin s), EntityModule.reassignShare whole.
_REASSIGN = r'''
class EntityModule:
    def reassignShare(self, jedi_task_ids: list[int], gshare: str, reassign_running: bool) -> tuple[int, str | None]:
        """
        Will reassign all tasks and their jobs that have not yet completed to specified share
        @param jedi_task_ids: task ids
        @param gshare: dest share
        @param reassign_running: whether to reassign running jobs
        """

        comment = " /* DBProxy.reassignShare */"
        tmp_log = self.create_tagged_logger(comment)
        tmp_log.debug(f"Start reassigning {jedi_task_ids} to gshare={gshare} and reassign_running={reassign_running}")

        try:
            if not self.is_valid_share(gshare):
                error_msg = f"Share {gshare} is not a leave share "
                tmp_log.debug(error_msg)
                ret_val = 1, error_msg
                tmp_log.debug(error_msg)
                return ret_val

            # begin transaction
            self.conn.begin()

            # update in shards of 100 task ids
            for shard in create_shards(jedi_task_ids, 100):
                # Prepare the bindings
                var_map: dict[str, Any] = {}
                shard_taskid_set = set()
                i = 0
                for _task_id in shard:
                    jedi_task_id = int(_task_id)
                    var_map[f":jtid{i}"] = jedi_task_id  # BJ6_F1
                    i += 1
                    shard_taskid_set.add(jedi_task_id)
                jtid_bindings = ",".join(f":jtid{i}" for i in range(len(shard_taskid_set)))

                # select only tasks without lock
                sql_tasks_not_locked = f"""
                       SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks
                       WHERE jediTaskID IN ({jtid_bindings}) AND lockedBy IS NULL
                       """

                self.cur.execute(sql_tasks_not_locked + comment, var_map)  # BJ6_S
                res = self.cur.fetchall()

                # Update the bindings and prepare var map
                var_map = {":gshare": gshare}
                good_taskid_set = set()
                i = 0
                for (_task_id,) in res:
                    jedi_task_id = int(_task_id)
                    var_map[f":jtid{i}"] = jedi_task_id  # BJ6_F2
                    i += 1
                    good_taskid_set.add(jedi_task_id)
                jtid_bindings = ",".join(f":jtid{i}" for i in range(len(good_taskid_set)))
                locked_taskid_set = shard_taskid_set - good_taskid_set
                if locked_taskid_set:
                    tmp_log.debug(f"skip locked tasks: {','.join([str(i) for i in locked_taskid_set])}")

                # Skip if there are no tasks to update
                if not jtid_bindings:
                    continue

                # update the task
                sql_task = f"""
                       UPDATE ATLAS_PANDA.jedi_tasks set gshare=:gshare
                       WHERE jeditaskid IN ({jtid_bindings})
                       """

                self.cur.execute(sql_task + comment, var_map)  # BJ6_T
                tmp_log.debug(f"""set tasks {",".join([str(i) for i in good_taskid_set])} to gshare={gshare}""")

                var_map[":pending"] = "pending"
                var_map[":defined"] = "defined"
                var_map[":assigned"] = "assigned"
                var_map[":waiting"] = "waiting"
                var_map[":activated"] = "activated"
                jobstatus = ":pending, :defined, :assigned, :waiting, :activated"

                # add running status in case these jobs also need to be reassigned
                if reassign_running:
                    jobstatus = f"{jobstatus}, :running, :starting"
                    var_map[":running"] = "running"
                    var_map[":starting"] = "starting"

                # update the jobs
                sql_jobs = """
                       UPDATE ATLAS_PANDA.{0} set gshare=:gshare
                       WHERE jeditaskid IN ({1})
                       AND jobstatus IN ({2})
                       """

                for table in ["jobsactive4", "jobsdefined4"]:
                    self.cur.execute(  # BJ6_J
                        sql_jobs.format(table, jtid_bindings, jobstatus) + comment,
                        var_map,
                    )

            # commit
            if not self._commit():
                raise RuntimeError("Commit error")

            tmp_log.debug("done")
            return 0, None

        except Exception:
            # roll back
            self._rollback()
            # dump error
            self.dump_error_message(tmp_log)
            return -1, None
'''


def test_a_name_joined_twice_is_two_in_lists_and_a_row_loop_s_list_holds_the_rows_column():
    """reassignShare joins ``jtid_bindings`` twice: over the parameter's shard for its SELECT (473), and over the
    rows that SELECT returned -- ``for (_task_id,) in res:``, ``var_map[f":jtid{i}"] = jedi_task_id`` -- for the
    task UPDATE (500) and the jobs UPDATE run once per table of ``["jobsactive4", "jobsdefined4"]`` (524).  Each
    statement reads ``jeditaskid IN (:jtid__in)``, filled by its own list: the shard at 473, the row's value at the
    others."""
    from bamboo.codemap.panda import sql as sql_mod
    from bamboo.codemap.panda import sqltext

    tree = ast.parse(_REASSIGN)
    attach_parents(tree)
    func = tree.body[0].body[0]
    line = {marker: next(n for n, held in enumerate(_REASSIGN.splitlines(), 1) if held.rstrip().endswith(f"# {marker}")) for marker in ("BJ6_F1", "BJ6_S", "BJ6_F2", "BJ6_T", "BJ6_J")}
    read: dict[tuple[int, str], list[tuple[str, int]]] = {}
    for run in sql_mod.executions(func):
        for term in sqltext.terms(run.reading).terms:
            if term.column.lower() != "jeditaskid":
                continue
            assert term.binds == (":jtid__in",), (run.call.lineno, term)
            binds = sql_mod.bound_values(func, run.varmap or "", ":jtid__in", run.window, across=True, at=run)
            read[(run.call.lineno, term.table.lower())] = sorted({(ast.unparse(one.value), one.site.lineno) for one in binds})

    shard, row = [("shard", line["BJ6_F1"])], [("jedi_task_id", line["BJ6_F2"])]
    assert read == {
        (line["BJ6_S"], "jedi_tasks"): shard,
        (line["BJ6_T"], "jedi_tasks"): row,
        (line["BJ6_J"], "jobsactive4"): row,
        (line["BJ6_J"], "jobsdefined4"): row,
    }



def _timed(source: str, line_of_run: int):
    from bamboo.codemap.panda import timing

    tree = ast.parse(source)
    attach_parents(tree)
    (run,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute" and node.lineno == line_of_run
    ]
    return [(one.line, one.where, one.between) for one in timing.timed_by(run, timing._fetch_after(run))]


def test_a_print_before_a_run_with_nothing_that_can_wait_between_times_it():
    """reactivatePendingTasks_JEDI's ``start`` at 4663 times the select at 4695: on every way to it, with the text and
    map built, the clock read and the transaction begun between -- those last named."""
    source = (
        "def f(self, vo):\n"
        "    tmpLog.debug('start')\n"
        "    varMap = {}\n"
        "    varMap[':t'] = naive_utcnow() - datetime.timedelta(minutes=5)\n"
        "    sql = 'SELECT a FROM t WHERE x=:t '\n"
        "    if vo is not None:\n"
        "        sql += 'AND vo=:vo '.format(vo)\n"
        "    self.conn.begin()\n"
        "    self.cur.execute(sql, varMap)\n"
        "    res = self.cur.fetchall()\n"
        "    tmpLog.debug(f'got {len(res)}')\n"
    )
    assert _timed(source, 9) == [
        (2, "before", ("naive_utcnow", "datetime.timedelta", "self.conn.begin")),
        (11, "after", ()),
    ]


def test_a_print_not_on_every_way_or_with_a_call_that_can_wait_between_times_nothing():
    branch = "def f(self, c):\n    if c:\n        log.debug('start')\n    self.cur.execute(sql)\n"
    assert _timed(branch, 4) == []
    call = "def f(self):\n    log.debug('start')\n    self.other()\n    self.cur.execute(sql)\n"
    assert _timed(call, 4) == []
    loop = "def f(self, xs):\n    log.debug('start')\n    for x in xs:\n        self.cur.execute(sql, x)\n"
    assert _timed(loop, 4) == []
    turn = "def f(self, xs):\n    for x in xs:\n        log.debug(x)\n        self.cur.execute(sql, x)\n"
    assert _timed(turn, 4) == [(3, "before", ())]


_TURN_PROXY = """
class TaskModule:
    def reactivate(self, rows):
        for jediTaskID, parent_tid in rows:
            if parent_tid not in [None, jediTaskID]:
                self.checkParent(parent_tid, jediTaskID)
            self.other(jediTaskID)
            self.checkParent(1, 2)

    def checkParent(self, parent_task_id, jedi_task_id):
        pass

    def other(self, task_id):
        pass
"""


def test_a_turn_calling_a_function_whose_run_is_keyed_by_the_turn_s_target_says_so(tmp_path):
    """reactivatePendingTasks_JEDI's loop calls checkParentTask_JEDI(parent_tid, jediTaskID) at 4705 under a test: the
    callee's run, marked ``<jediTaskID={jedi_task_id} parent={parent_task_id}>``, carries the turn's task -- on some
    turns only.  A call handing the run's keys no target value is none of the turn's."""
    from bamboo.codemap.models import RunKey, RunStart
    from bamboo.codemap.panda import exitkeeps

    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, _record = _keyed_corpus(tmp_path, {proxy: _TURN_PROXY})
    tree = next(module.tree for module in modules if module.rel_path == proxy)
    attach_parents(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "reactivate")
    loop = next(node for node in ast.walk(func) if isinstance(node, ast.For))
    run = RunStart(
        line=11,
        at=f"{proxy}::TaskModule.checkParent",
        logger="tmpLog",
        builder="create_tagged_logger",
        mark="<jediTaskID={} parent={}>",
        key=[
            RunKey(expression="jedi_task_id", parameter="checkParent.jedi_task_id"),
            RunKey(expression="parent_task_id", parameter="checkParent.parent_task_id"),
        ],
    )
    keyed = {(proxy, 10): (f"{proxy}::TaskModule.checkParent", [run])}

    from bamboo.codemap.setters import Setters

    turns = exitkeeps._TurnWalk(calls, keyed, Setters(calls), {})
    (found,) = exitkeeps._turn_runs(loop, {"jediTaskID", "parent_tid"}, proxy, func, turns)

    assert (found.callee, found.lines, found.keys, found.every) == (
        f"{proxy}::TaskModule.checkParent",
        [6],
        {"parent_task_id": "parent_tid", "jedi_task_id": "jediTaskID"},
        False,
    )


_FLAGGED = '''\
import logging

_logger = logging.getLogger("x")


def run(jobs):
    for job in jobs:
        _logger.debug(f"job {job}")  # F0
        allOK = True
        for tmpFile in job:
            if tmpFile is None:
                _logger.debug(f"{job} skip since a file is missing")  # F1
                allOK = False
                break
        if not allOK:
            continue  # F2
        found = False
        for other in job:
            if other:
                found = True
                _logger.debug("found")  # F3
            else:
                found = True
        if found:
            continue  # F4
'''


def _flagged_exits(tmp_path, text=None, markers=("F2", "F4")):
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        FunctionPrintsNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.panda.recognizers import sqlwrite as sqlwrite_mod

    text = _FLAGGED if text is None else text
    package, file = "pandaserver", "pandaserver/daemons/scripts/flagged.py"
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    parsed = calls_mod.parsed(path)
    modules = [SourceModule(package=package, rel_path=file, tree=parsed[1], source=text, blob_sha=blob_sha(text))]
    sqlwrite_mod.corpus_calls(modules, {package: tmp_path / package})
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
            anchor=Anchor(package=package, file=file, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({package: tmp_path / package}, [file])
    ]
    fragment = MapFragment(map_id="m", derived_from="v", function_prints=prints)
    exitkeeps.attach(fragment, modules, None)
    lines = {held.rsplit("# ", 1)[1]: n for n, held in enumerate(text.splitlines(), 1) if "  # " in held}
    return {marker: next(one for one in fragment.exit_keeps if one.exit.endswith(f"@{lines[marker]}")) for marker in markers}, lines


def test_an_exit_under_a_flag_holds_the_prints_of_every_way_the_flag_is_sent_there(tmp_path):
    """ActivatorWithRuleThr.run's ``if not allOK: continue``: allOK is False only after 963 prints, so every way to the
    ``continue`` printed it -- the exit's before and its turn's hold it; a flag one of whose ways prints nothing holds
    no print of it."""
    exits, lines = _flagged_exits(tmp_path)

    assert lines["F1"] in exits["F2"].before
    (turn,) = [one for one in exits["F2"].turns if one.loop == lines["F0"] - 1]
    assert lines["F1"] in turn.before
    assert lines["F3"] not in exits["F4"].before


_HANDLED = '''\
import logging

_logger = logging.getLogger("x")


class Feeder:
    def dump_error(self, log):
        log.error("failed")  # D1

    def feed(self, tasks):
        for task in tasks:
            broken = False
            try:
                if task is None:
                    raise ValueError("no task")  # R1
                _logger.debug("fed")
            except ValueError as e:
                _logger.error(f"failed due to {e}")  # H1
                self.dump_error(_logger)
                broken = True
            _logger.info("after")  # A1
            if broken:
                _logger.info("broken")  # A2
'''


def _handled_exit(tmp_path):
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach, trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        FunctionPrintsNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.panda.recognizers import sqlwrite as sqlwrite_mod

    package, file = "pandajedi", "pandajedi/jediorder/Feeder.py"
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_HANDLED)
    parsed = calls_mod.parsed(path)
    modules = [SourceModule(package=package, rel_path=file, tree=parsed[1], source=_HANDLED, blob_sha=blob_sha(_HANDLED))]
    calls = sqlwrite_mod.corpus_calls(modules, {package: tmp_path / package})
    record = reach.ReachGraph(reach.graph(calls, "m", "v"))
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
            anchor=Anchor(package=package, file=file, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({package: tmp_path / package}, [file])
    ]
    fragment = MapFragment(map_id="m", derived_from="v", function_prints=prints)
    exitkeeps.attach(fragment, modules, record)
    lines = {held.rsplit("# ", 1)[1]: n for n, held in enumerate(_HANDLED.splitlines(), 1) if "  # " in held}
    (keep,) = [one for one in fragment.exit_keeps if one.exit == f"raise@{lines['R1']}"]
    return keep, lines


def test_a_caught_raise_holds_its_handler_s_prints_and_the_prints_on_every_way_on(tmp_path):
    """copyArchive's raise at 1142, caught at 1180, whose handler prints 1181; ContentsFeeder's raise at 415, caught at
    457, whose handler prints 459 and falls on to the turn's end.  A helper the handler calls that prints on every way
    through it is the handler's print too (dump_error_message).  A print under a flag the handler sets is certain where
    the flag's literal decides its test: ``broken = True`` sends ``if broken:`` to A2."""
    keep, lines = _handled_exit(tmp_path)

    assert keep.handled == [lines["H1"]]
    assert list(keep.handled_by.values()) == [[lines["D1"]]]
    assert lines["A1"] in keep.after_handler
    assert lines["A2"] in keep.after_handler


_UNCAUGHT = '''\
import logging

_logger = logging.getLogger("x")


class Feeder:
    def feed(self, tasks):
        for task in tasks:
            _logger.debug(f"start {task}")  # U0
            self.ddm.get(task)
            _logger.info("end")  # U2
        _logger.info("done")  # U3
'''


def test_an_exception_no_handler_catches_says_the_turn_s_certain_prints_and_what_it_may_skip(tmp_path):
    """ContentsFeeder.feed_contents_to_tasks raises out to runImpl's except at 138: the turn's prints before its first
    call that may raise are certain, the prints after it a raise may skip -- the turn's end print at 790."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        FunctionPrintsNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import exitkeeps

    package, file = "pandajedi", "pandajedi/jediorder/Uncaught.py"
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_UNCAUGHT)
    parsed = calls_mod.parsed(path)
    modules = [SourceModule(package=package, rel_path=file, tree=parsed[1], source=_UNCAUGHT, blob_sha=blob_sha(_UNCAUGHT))]
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
            anchor=Anchor(package=package, file=file, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({package: tmp_path / package}, [file])
    ]
    fragment = MapFragment(map_id="m", derived_from="v", function_prints=prints)
    exitkeeps.attach(fragment, modules, None)
    lines = {held.rsplit("# ", 1)[1]: n for n, held in enumerate(_UNCAUGHT.splitlines(), 1) if "  # " in held}

    said = {one.exit: (one.before, one.may_skip_prints) for one in fragment.exit_keeps if one.exit.startswith("uncaught@")}
    assert said[f"uncaught@{lines['U0'] - 1}"] == ([lines["U0"]], [lines["U2"]])
    # Over the body, a raise in one turn may skip the later turns' prints too.
    assert said[f"uncaught@{lines['U0'] - 2}"] == ([lines["U0"]], [lines["U0"], lines["U2"], lines["U3"]])


_FLAG_SET = {
    "pandajedi/jedirefine/TaskRefinerBase.py": """\
        class TaskRefinerBase:
            def __init__(self):
                self.a = None

            def extractCommon(self, job, other):
                toPropagate = False
                if job.isEventService():
                    toPropagate = True  # S1
                elif other:
                    pass
                else:
                    toPropagate = True  # S2
                if other == 2:
                    toPropagate = (
                        True  # S3
                    )
                if toPropagate:  # T1
                    self.a = 1  # R1
        """,
}


def test_a_flag_s_constant_says_the_tests_its_assignment_runs_under():
    """archiveJob's flag set at 1759 under isEventServiceJob, and at 1762 under neither of two tests: each place of a
    constant on a guard's way says the tests reaching it -- which way of each it needs (T's shared part)."""
    import tempfile
    from pathlib import Path

    from tests.test_codemap_heldfrom import _build, _line

    base = "pandajedi/jedirefine/TaskRefinerBase.py"
    with tempfile.TemporaryDirectory() as held:
        fragment = _build(Path(held), _FLAG_SET, (("extractCommon", "R1"),))
    (guard,) = [one for one in fragment.guard_froms if one.test_line == _line(base, "T1", _FLAG_SET)]
    said = {at.rpartition(":")[2]: conditions for at, conditions in guard.at_conditions.items()}

    assert said[str(_line(base, "S1", _FLAG_SET))] == ["job.isEventService()"]
    assert said[str(_line(base, "S2", _FLAG_SET))] == ["not (job.isEventService())", "not (other)"]
    # A place inside a statement spread over lines is that statement's.
    assert said[str(_line(base, "S3", _FLAG_SET))] == ["other == 2"]



#: BK-2: pin s' AtlasAnalWatchDog.doForPreStaging 166-191 (its locks, config reads and the release call left out, an
#: arm put after the membership test), the container filled in the first loop and tested in the second.
_KEPT_THROTTLED = {
    "pandajedi/jedidog/AtlasAnalWatchDog.py": """\
        from typing import Any


        class AtlasAnalWatchDog:
            def __init__(self):
                self.released = None

            def doForPreStaging(self, dispUserTasks, thrUserTasks, maxPrestaging, maxTransfer):
                tmpLog = MsgWrapper(logger, " #ATM #KV doForPreStaging label=user")
                user_motion_to_keep_throttled: dict[str, Any] = {}
                for userName, userDict in dispUserTasks.items():
                    for transferType, maxSize in [("prestaging", maxPrestaging), ("transfer", maxTransfer)]:
                        if transferType not in userDict:
                            continue
                        userTotal = int(userDict[transferType]["size"] / 1024)
                        tmpLog.debug(f"user={userName} {transferType} total={userTotal} GB")
                        if userTotal > maxSize:
                            tmpLog.debug(f"user={userName} has too large {transferType} total={userTotal} GB")
                            user_motion_to_keep_throttled.setdefault(userName, set()).add(transferType)  # A1
                for userName, taskData in thrUserTasks.items():
                    for transferType, taskIDs in taskData.items():
                        if userName in user_motion_to_keep_throttled and transferType in user_motion_to_keep_throttled[userName]:  # T1
                            continue
                        self.released = taskIDs  # R1
        """,
}


def test_a_container_s_put_says_the_tests_it_is_made_under():
    """doForPreStaging's continue tests whether the user and transfer type are in the container the first loop
    filled: the put that adds them says the tests it runs under, as a flag's constant does (BK-2)."""
    import tempfile
    from pathlib import Path

    from tests.test_codemap_heldfrom import _build, _line

    base = "pandajedi/jedidog/AtlasAnalWatchDog.py"
    with tempfile.TemporaryDirectory() as held:
        fragment = _build(Path(held), _KEPT_THROTTLED, (("doForPreStaging", "R1"),), base=base)
    guards = [one for one in fragment.guard_froms if one.test_line == _line(base, "T1", _KEPT_THROTTLED)]
    assert guards
    said = {
        at.rpartition(":")[2]: conditions for guard in guards for at, conditions in guard.at_conditions.items()
    }

    assert said[str(_line(base, "A1", _KEPT_THROTTLED))] == ["userTotal > maxSize", "not (transferType not in userDict)"]

_FLAG_LAST_TURN = '''\
import logging

_logger = logging.getLogger("x")


def apply(errors):
    acted = False
    for error in errors:  # L0
        if acted:
            break  # L1
        _logger.debug(f"acting on {error}")  # L2
        acted = True
'''


def test_a_flag_set_in_an_earlier_turn_prints_before_the_exit_but_not_in_its_turn(tmp_path):
    """apply_retrial_rules' ``if acted_on_job: break`` at the top of a turn: the flag was set in an earlier turn, after
    its print -- before the exit from the entry, not in the exit's own turn."""
    exits, lines = _flagged_exits(tmp_path, _FLAG_LAST_TURN, ("L1",))

    assert lines["L2"] in exits["L1"].before
    (turn,) = [one for one in exits["L1"].turns if one.loop == lines["L0"]]
    assert lines["L2"] not in turn.before


_HANDED_PROXY = """
class Proxy:
    def isValid(self, pandaID, jediTaskID):
        pass

    def kill(self, pandaID):
        pass


class TaskBuffer:
    def __init__(self):
        self.proxy = Proxy()

    def isValid(self, pandaID, jediTaskID):
        ret = self.proxy.isValid(pandaID, jediTaskID)
        return ret

    def killJobs(self, ids, reason):
        for one in ids:
            self.proxy.kill(one)

    def other(self, pandaID):
        pandaID = 1
        self.proxy.kill(pandaID)


taskBuffer = TaskBuffer()


def main(res):
    for pandaID, jediTaskID in res:
        if taskBuffer.isValid(pandaID, jediTaskID) is False:
            taskBuffer.killJobs([pandaID], "gone")
        taskBuffer.other(pandaID)
"""


def _handed_turn_runs(tmp_path, source, cut=None, looped=None):
    """The keyed runs of *source*'s loop in ``main``, the proxy's isValid and kill keyed by their parameters."""
    from bamboo.codemap.models import RunKey, RunStart
    from bamboo.codemap.panda import exitkeeps

    proxy = "pandaserver/taskbuffer/handed.py"
    modules, calls, _record = _keyed_corpus(tmp_path, {proxy: source})
    tree = next(module.tree for module in modules if module.rel_path == proxy)
    attach_parents(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "main")
    loop = next(node for node in ast.walk(func) if isinstance(node, ast.For))
    proxies = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "Proxy"][0]
    at = {node.name: node.lineno for node in proxies.body if isinstance(node, ast.FunctionDef)}

    def run(name, *parameters):
        return RunStart(
            line=at[name] + 1,
            at=f"{proxy}::Proxy.{name}",
            logger="tmp_log",
            builder="create_tagged_logger",
            mark=" ".join(f"{one}={{}}" for one in parameters),
            key=[RunKey(expression=one, parameter=f"{name}.{one}") for one in parameters],
        )

    keyed = {
        (proxy, at["isValid"]): (f"{proxy}::Proxy.isValid", [run("isValid", "pandaID", "jediTaskID")]),
        (proxy, at["kill"]): (f"{proxy}::Proxy.kill", [run("kill", "pandaID")]),
    }

    from bamboo.codemap.setters import Setters

    turns = exitkeeps._TurnWalk(calls, keyed, Setters(calls), {})
    found = exitkeeps._turn_runs(loop, {"pandaID", "jediTaskID"}, proxy, func, turns)
    for said, held in ((cut, turns.cut), (looped, turns.looped)):
        if said is not None:
            said.extend(held)
    return found, proxy


def test_a_turn_s_value_handed_on_unchanged_reaches_a_keyed_run_through_a_wrapper(tmp_path):
    """copyArchive's loop at 1246 calls taskBuffer.isValidMergeJob(pandaID, jediTaskID) at 1248; TaskBuffer hands both
    on unchanged to the proxy's isValidMergeJob, whose run is keyed by them (TB:1957, the route); killJobs([pandaID])
    hands the list's element to killJob per element.  A parameter bound again on the way hands nothing of the turn."""
    found, proxy = _handed_turn_runs(tmp_path, _HANDED_PROXY)
    said = {one.callee.rpartition(".")[2]: (one.keys, one.route) for one in found}

    assert said["isValid"][0] == {"pandaID": "pandaID", "jediTaskID": "jediTaskID"}
    assert len(said["isValid"][1]) == 1 and said["isValid"][1][0].startswith(f"{proxy}:")
    assert said["kill"][0] == {"pandaID": "pandaID"}
    assert len(found) == 2  # other() binds pandaID again: none of the turn's


def test_a_run_a_turn_reaches_by_two_routes_is_one_row_per_route(tmp_path):
    """A turn reaching the proxy's kill through killJobs([pandaID]) and through killOne(pandaID): two rows, each with
    its own route and the line of its own call -- not one row with both lines and the first route found."""
    source = _HANDED_PROXY.replace(
        "    def other(self, pandaID):\n",
        "    def killOne(self, pandaID):\n        self.proxy.kill(pandaID)  # K1\n\n    def other(self, pandaID):\n",
    ).replace("        taskBuffer.other(pandaID)\n", "        taskBuffer.other(pandaID)\n        taskBuffer.killOne(pandaID)  # K0\n")
    found, proxy = _handed_turn_runs(tmp_path, source)
    kills = [one for one in found if one.callee.endswith(".kill")]
    lines = {mark: number for number, text in enumerate(source.splitlines(), 1) for mark in ("K0", "K1") if f"# {mark}" in text}

    assert len(kills) == 2
    (by_one,) = [one for one in kills if one.route == [f"{proxy}:{lines['K1']}"]]
    assert by_one.lines == [lines["K0"]]
    (by_list,) = [one for one in kills if one is not by_one]
    assert lines["K0"] not in by_list.lines and len(by_list.route) == 1


_HANDED_CYCLE = """
class Proxy:
    def isValid(self, pandaID, jediTaskID):
        pass

    def kill(self, pandaID):
        pass


class TaskBuffer:
    def __init__(self):
        self.proxy = Proxy()

    def walk(self, pandaID, depth):
        if depth:
            self.walk(pandaID, depth - 1)  # W1
        self.proxy.kill(pandaID)  # W2

    def ping(self, pandaID):
        self.pong(pandaID)  # P1

    def pong(self, pandaID):
        self.ping(pandaID)  # P2
        self.proxy.kill(pandaID)  # P3


taskBuffer = TaskBuffer()


def main(res):
    for pandaID, jediTaskID in res:
        taskBuffer.walk(pandaID, 3)  # M1
        taskBuffer.ping(pandaID)  # M2
"""


def test_a_turn_s_value_handed_back_to_a_function_on_the_way_is_not_followed_again(tmp_path):
    """replacePlaceHolders hands the turn's value to itself: a function already on the way -- itself, or one a cycle
    of two comes back to -- is not entered again, so a run it reaches is one row with the route without the
    recursion, and each stop is said (not cut by the cap)."""
    cut, looped = [], []
    found, proxy = _handed_turn_runs(tmp_path, _HANDED_CYCLE, cut, looped)
    lines = {
        mark: number
        for number, text in enumerate(_HANDED_CYCLE.splitlines(), 1)
        for mark in ("W1", "W2", "P1", "P2", "P3", "M1", "M2")
        if f"# {mark}" in text
    }
    kills = sorted((one.lines, one.route) for one in found if one.callee.endswith(".kill"))

    assert kills == [
        ([lines["M1"]], [f"{proxy}:{lines['W2']}"]),
        ([lines["M2"]], [f"{proxy}:{lines['P1']}", f"{proxy}:{lines['P3']}"]),
    ]
    assert sorted(one.split(" again after ")[0].rpartition("::")[2] for one in looped) == ["ping", "walk"]
    assert any(one.endswith(f"{proxy}:{lines['W1']}") for one in looped)
    assert any(one.endswith(f"{proxy}:{lines['P2']}") for one in looped)
    assert cut == []


_PACKED_SPEC = "pandaserver/taskbuffer/JediFileSpec.py"
_PACKED_PROXY = "pandaserver/taskbuffer/db_proxy_mods/task_standalone_module.py"
_PACKED = {
    _PACKED_SPEC: """\
        class JediFileSpec(object):
            _attributes = ("jediTaskID", "fileID", "lfn")

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def pack(self, values):
                for i in range(len(self._attributes)):
                    attr = self._attributes[i]
                    val = values[i]
                    object.__setattr__(self, attr, val)

            @classmethod
            def columnNames(cls, skipDefaultAttr=False):
                ret = ""
                for attr in cls._attributes:
                    if ret != "":
                        ret += ","
                    ret += attr
                return ret
        """,
    _PACKED_PROXY: """\
        from pandaserver.taskbuffer.JediFileSpec import JediFileSpec

        comment = " /* x */"


        class Holder:
            def __init__(self):
                self.spec = None


        class FileError(Exception):
            def __init__(self, lfn):
                self.lfn = lfn


        class TaskStandaloneModule:
            def getLib(self, fileID):
                try:
                    retList = []
                    sqlF = f"SELECT {JediFileSpec.columnNames()} FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE fileID=:fileID "
                    varMap = {}
                    varMap[":fileID"] = fileID
                    self.cur.execute(sqlF + comment, varMap)  # SELECT
                    resF = self.cur.fetchone()
                    if resF is not None:
                        tmpFileSpec = JediFileSpec()
                        tmpFileSpec.pack(resF)
                        retList.append(("user", tmpFileSpec))
                    return retList
                except Exception:
                    return []

            def getChanged(self, fileID):
                retList = []
                sqlF = f"SELECT {JediFileSpec.columnNames()} FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE fileID=:fileID "
                varMap = {}
                varMap[":fileID"] = fileID
                self.cur.execute(sqlF + comment, varMap)
                resF = self.cur.fetchone()
                tmpFileSpec = JediFileSpec()
                tmpFileSpec.pack(resF)
                tmpFileSpec.jediTaskID = None
                retList.append(("user", tmpFileSpec))
                return retList

            def getCond(self, fileID, flag):
                retList = []
                sqlF = f"SELECT {JediFileSpec.columnNames()} FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE fileID=:fileID "
                varMap = {}
                varMap[":fileID"] = fileID
                self.cur.execute(sqlF + comment, varMap)
                resF = self.cur.fetchone()
                tmpFileSpec = JediFileSpec()
                if flag:
                    tmpFileSpec.pack(resF)
                retList.append(("user", tmpFileSpec))
                return retList

            def getArgs(self, fileID):
                retList = []
                sqlF = f"SELECT {JediFileSpec.columnNames(skipDefaultAttr=True)} FROM ATLAS_PANDA.JEDI_Dataset_Contents "
                sqlF += "WHERE fileID=:fileID "
                varMap = {}
                varMap[":fileID"] = fileID
                self.cur.execute(sqlF + comment, varMap)
                resF = self.cur.fetchone()
                tmpFileSpec = JediFileSpec()
                tmpFileSpec.pack(resF)
                retList.append(("user", tmpFileSpec))
                return retList

            def getHelped(self, fileID):
                retList = []
                sqlF = f"SELECT {JediFileSpec.columnNames()} FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE fileID=:fileID "
                varMap = {}
                varMap[":fileID"] = fileID
                self.cur.execute(sqlF + comment, varMap)
                resF = self.cur.fetchone()
                tmpFileSpec = JediFileSpec()
                tmpFileSpec.pack(resF)
                unknown_helper(tmpFileSpec)
                retList.append(("user", tmpFileSpec))
                return retList

            def setLfn(self, jediTaskID, fileID, lfn):
                sqlU = "UPDATE ATLAS_PANDA.JEDI_Dataset_Contents SET lfn=:lfn WHERE jediTaskID=:jediTaskID AND fileID=:fileID "
                varMap = {":lfn": lfn, ":jediTaskID": jediTaskID, ":fileID": fileID}
                self.cur.execute(sqlU + comment, varMap)

            def kept(self, fileID):
                ret = []
                return ret

            def buildAll(self, jediTaskID, flag):
                built = []
                spec = JediFileSpec()
                spec.jediTaskID = jediTaskID
                built.append(spec)
                maybe = JediFileSpec()
                if flag:
                    maybe.jediTaskID = jediTaskID
                built.append(maybe)
                return built

            def bare(self):
                spec = JediFileSpec()
                return [spec]

            def listed(self, fileID):
                sqlF = "SELECT jediTaskID,fileID,lfn FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE fileID=:fileID "
                varMap = {}
                varMap[":fileID"] = fileID
                self.cur.execute(sqlF + comment, varMap)
                resF = self.cur.fetchone()
                spec = JediFileSpec()
                spec.pack(resF)
                return [spec]

            def keyed(self):
                spec = JediFileSpec()
                spec.lfn = "keyed"
                byKey = {}
                byKey[spec] = 1
                return byKey

            def fillSpec(self, spec):
                spec.lfn = "by-call"

            def loopChanged(self):
                specs = []
                spec = JediFileSpec()
                specs.append(spec)
                for s in specs:
                    s.lfn = "loop"
                return specs

            def indexChanged(self):
                specs = []
                spec = JediFileSpec()
                specs.append(spec)
                specs[0].lfn = "index"
                return specs

            def handedAfterPut(self):
                specs = []
                spec = JediFileSpec()
                specs.append(spec)
                self.fillSpec(spec)
                return specs

            def aliasAfterPut(self):
                specs = []
                spec = JediFileSpec()
                specs.append(spec)
                other = spec
                other.lfn = "alias"
                return specs

            def putThenChanged(self):
                specs = []
                spec = JediFileSpec()
                specs.append(spec)
                spec.lfn = "later"
                return specs

            def chained(self):
                other = JediFileSpec()
                other.lfn = "inner"
                middle = Holder()
                middle.spec = other
                holder = Holder()
                holder.spec = middle
                return [holder]

            def alive(self, flag):
                try:
                    machines = ["a"] if flag else []  # ELSE
                    return machines
                except Exception:
                    return []  # EMPTY

            def keyed(self, jedi_task_id):
                tmpLog = LogWrapper(_logger, f"jediTaskID={jedi_task_id}")  # KEYED

            def caller(self, fileID):
                for user, spec in self.getLib(fileID):
                    packed = spec.jediTaskID  # PACKED
                    tmpLog = LogWrapper(_logger, f"<jediTaskID={spec.jediTaskID}>")  # RUN
                    self.keyed(spec.jediTaskID)
                for user, spec in self.getChanged(fileID):
                    changed = spec.jediTaskID  # CHANGED
                for spec in self.kept(fileID):
                    bound = spec.lfn  # BOUND
                for user, spec in self.getCond(fileID, True):
                    conditional = spec.jediTaskID
                for user, spec in self.getArgs(fileID):
                    argued = spec.jediTaskID
                for user, spec in self.getHelped(fileID):
                    helped = spec.jediTaskID
                alive = self.alive(True)
                for spec in self.buildAll(fileID, False):
                    stored = spec.jediTaskID  # STORED
                for spec in self.bare():
                    made = spec.lfn  # MADE
                for spec in self.listed(fileID):
                    filled = spec.lfn  # FILLED
                    unlisted = spec.extra
                for holder in self.chained():
                    deep = holder.spec.spec.lfn
                for key in self.keyed():
                    keyField = key.lfn
                for spec in self.putThenChanged():
                    afterPut = spec.lfn
                for spec in self.loopChanged():
                    afterLoop = spec.lfn
                for spec in self.indexChanged():
                    afterIndex = spec.lfn
                for spec in self.handedAfterPut():
                    afterHanded = spec.lfn
                for spec in self.aliasAfterPut():
                    afterAlias = spec.lfn
                try:
                    self.listed(fileID)
                except FileError as error:
                    caught = error.lfn
        """,
}


def _packed_reader(tmp_path, sources=None):
    """The reader over :data:`_PACKED` (or *sources*), as the build makes it, with the corpus's calls and trees."""
    import textwrap

    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import sqltext
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    modules = []
    for rel, text in (sources or _PACKED).items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(
                package="pandaserver", rel_path=rel, tree=parsed[1], source=textwrap.dedent(text), blob_sha=blob_sha(text)
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    trees = {module.rel_path: module.tree for module in modules}
    schema = {"jedi_dataset_contents": frozenset({"jeditaskid", "fileid", "lfn"})}
    stack = [sql.across_calls(calls), sqltext.with_schema(schema, {"jedi_dataset_contents": frozenset({"fileid"})}, {})]
    for one in stack:
        one.__enter__()
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
    record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
    return heldfrom._Reader(calls, record, sites, set(), trees), calls, trees, stack


def _packed_line(marker: str) -> int:
    import textwrap

    lines = textwrap.dedent(_PACKED[_PACKED_PROXY]).splitlines()
    return next(number for number, text in enumerate(lines, 1) if f"# {marker}" in text)


def test_a_field_of_an_object_a_row_filled_is_the_row_s_column_and_a_returned_empty_literal_holds_none(tmp_path):
    """AtlasAnalWatchDog 84's ``tmpFileSpec.jediTaskID``: the object getLibForWaitingRunJob_JEDI packs a row of the
    statement at 2666 into is that row's column -- not the object and its fill -- and the except branch's
    ``return []`` gives no element.  A store of the field after the fill gives the store's value; a fill under a
    test, a select of ``columnNames(skipDefaultAttr=True)`` and an unread call handed the object after the fill keep
    the object; a name bound to ``[]`` keeps its element (a put may not be read)."""
    reader, _calls, trees, stack = _packed_reader(tmp_path)
    try:
        caller = next(
            node for node in ast.walk(trees[_PACKED_PROXY]) if isinstance(node, ast.FunctionDef) and node.name == "caller"
        )
        said = {}
        (whole,) = [
            node
            for node in ast.walk(caller)
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "alive"
        ]
        empties = [
            one for one in heldfrom._said(reader.read(whole.value, whole, _PACKED_PROXY, caller))[0] if one.made_empty
        ]
        for name in ("packed", "changed", "bound", "conditional", "argued", "helped"):
            (statement,) = [
                node
                for node in ast.walk(caller)
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
            ]
            said[name] = {
                (one.kind, one.name.rpartition("@")[2], one.steps, one.column, one.attr, bool(one.made_empty))
                for one in reader.read(statement.value, statement, _PACKED_PROXY, caller)
            }
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    select = str(_packed_line("SELECT"))
    assert said["packed"] == {("rows", select, (), "jedi_dataset_contents.jeditaskid", "", False)}
    # A store of the field after the fill: the store's value (R3).
    assert said["changed"] == {("constant", "None", (), "", "", False)}
    assert any(one[0] == "unknown" and one[5] for one in said["bound"])
    # The list read whole: the two empty literals one source, as before the returned one was marked.
    assert [sorted(int(at.rpartition(":")[2]) for at in one.at) for one in empties] == [
        sorted([_packed_line("ELSE"), _packed_line("EMPTY")])
    ]
    # A fill under a test of its own, a select of the class's columns as an argument changes them, a call the object
    # is handed after the fill: the object, as read before.
    for name in ("conditional", "argued", "helped"):
        assert "rows" not in {one[0] for one in said[name]}, name
        assert "object" in {one[0] for one in said[name]}, name


def test_a_run_key_is_read_to_its_ways_and_a_parameter_key_s_parameter_from_is_added(tmp_path):
    """AtlasAnalWatchDog 84's key ``tmpFileSpec.jediTaskID`` read where its logger is bound: the column of the rows
    the callee packs the object from.  bulk_insert_new_jobs' ``jedi_task_id``: its way ends at the parameter, and the
    ParameterFrom no guard asked is read and added, its callers' values read on."""
    from types import SimpleNamespace

    from bamboo.codemap.models import RunKey, RunStart

    reader, calls, trees, stack = _packed_reader(tmp_path)
    try:
        owner = f"{_PACKED_PROXY}::TaskStandaloneModule"
        runs = [
            RunStart(
                line=_packed_line("RUN"), at=f"{owner}.caller", logger="tmpLog", builder="LogWrapper",
                mark="<jediTaskID={}>", key=[RunKey(expression="spec.jediTaskID")],
            ),
            RunStart(
                line=_packed_line("KEYED"), at=f"{owner}.keyed", logger="tmpLog", builder="LogWrapper",
                mark="jediTaskID={}", key=[RunKey(expression="jedi_task_id", parameter="keyed.jedi_task_id")],
            ),
        ]
        fragment = SimpleNamespace(
            function_prints=[SimpleNamespace(runs=runs)], key_froms=[], parameter_froms=[], field_froms=[]
        )
        said = heldfrom.run_key_ways(fragment, reader, trees, calls)
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    assert said[0] == 2
    (packed,) = runs[0].key[0].sources
    assert (packed.kind, packed.column, packed.site_line) == ("rows", "jedi_dataset_contents.jeditaskid", _packed_line("SELECT"))
    (handed,) = runs[1].key[0].sources
    assert (handed.kind, handed.name) == ("parameter", "jedi_task_id")
    (added,) = [one for one in fragment.parameter_froms if one.parameter == "jedi_task_id"]
    assert {(one.kind, one.column) for one in added.sources} == {("rows", "jedi_dataset_contents.jeditaskid")}
    # The key was read through the object's field to the rows' column: the field's FieldFrom is read as where the way
    # ended at the object -- the field catalog keeps it.
    assert ("jediTaskID") in {one.field for one in fragment.field_froms if one.owner.endswith("::JediFileSpec")}


_STRICT = """
class Spec:
    def __init__(self):
        self.jediTaskID = None

    def reset(self):
        self.jediTaskID = None


class Proxy:
    def update(self, jedi_task_id):
        pass

    def touch(self, taskSpec):
        pass

    def insert(self, job):
        pass


class TaskBuffer:
    def __init__(self):
        self.proxy = Proxy()

    def updateTask(self, spec):
        self.proxy.update(spec.jediTaskID)  # H1

    def touchTask(self, spec):
        self.proxy.touch(spec)

    def changed(self, spec):
        spec.jediTaskID = 0
        self.proxy.update(spec.jediTaskID)

    def resetThen(self, spec):
        spec.reset()
        self.proxy.update(spec.jediTaskID)

    def store(self, jobs):
        for job in jobs:
            self.proxy.insert(job)  # S2

    def checked(self, spec):
        for key in ("status",):
            if hasattr(spec, key):
                pass
        self.proxy.update(spec.jediTaskID)

    def gotten(self, spec, key):
        getattr(spec, "set" + key)(1)
        self.proxy.update(spec.jediTaskID)

    def shadowed(self, spec, hasattr):
        hasattr(spec, "status")
        self.proxy.update(spec.jediTaskID)


taskBuffer = TaskBuffer()


def main(res, tasks):
    before = None
    for item in res:
        taskSpec, other = item
        taskBuffer.updateTask(taskSpec)  # U1
        taskBuffer.touchTask(taskSpec)  # T1
        taskBuffer.changed(taskSpec)
        taskBuffer.resetThen(taskSpec)
        before = item
        taskBuffer.updateTask(before)  # B1
        taskBuffer.checked(taskSpec)  # K1
        taskBuffer.gotten(taskSpec, "X")
        taskBuffer.shadowed(taskSpec, len)
    for task in tasks:
        taskBuffer.store(task.jobs)  # S1
"""


def _strict_turn_runs(tmp_path):
    """The keyed runs of :data:`_STRICT`'s two loops: Proxy.update keyed by its parameter, touch by ``taskSpec``'s
    task, insert by ``job``'s -- chains read off a parameter, no parameter of their own."""
    from bamboo.codemap.models import RunKey, RunStart
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.setters import Setters

    rel = "pandaserver/taskbuffer/strict.py"
    modules, calls, _record = _keyed_corpus(tmp_path, {rel: _STRICT})
    tree = next(module.tree for module in modules if module.rel_path == rel)
    attach_parents(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "main")
    loops = [node for node in ast.walk(func) if isinstance(node, ast.For)]
    proxies = next(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "Proxy")
    at = {node.name: node.lineno for node in proxies.body if isinstance(node, ast.FunctionDef)}

    def run(name, key):
        return RunStart(
            line=at[name] + 1, at=f"{rel}::Proxy.{name}", logger="tmp_log", builder="create_tagged_logger",
            mark="jediTaskID={}", key=[key],
        )

    keyed = {
        (rel, at["update"]): (f"{rel}::Proxy.update", [run("update", RunKey(expression="jedi_task_id", parameter="update.jedi_task_id"))]),
        (rel, at["touch"]): (f"{rel}::Proxy.touch", [run("touch", RunKey(expression="taskSpec.jediTaskID"))]),
        (rel, at["insert"]): (f"{rel}::Proxy.insert", [run("insert", RunKey(expression="job.jediTaskID"))]),
    }
    turns = exitkeeps._TurnWalk(calls, keyed, Setters(calls), {rel: tree})
    found = [
        exitkeeps._turn_runs(loop, exitkeeps._turn_names(loop, func, set(_target_names(loop)), turns.kept_out), rel, func, turns)
        for loop in loops
    ]
    return found, turns, rel


def _target_names(loop):
    return [one.id for one in ast.walk(loop.target) if isinstance(one, ast.Name)]


def test_a_turn_s_projection_and_a_chain_read_off_its_value_key_a_run_unless_changed_on_the_way(tmp_path):
    """updateTask_JEDI hands ``taskSpec.jediTaskID`` of the turn's ``taskSpec`` -- unpacked from the loop's target --
    to record_task_status_change: the run is keyed by the turn's ``taskSpec.jediTaskID``; a run keyed by the chain
    itself (``taskSpec.jediTaskID``, no parameter) too; ``for job in jobs`` of a carried list keys a run per element.
    A store of the chain, or a method that sets it, between entry and the call stops the walk there; a name bound
    before the loop too is not the turn's."""
    (first, second), turns, rel = _strict_turn_runs(tmp_path)
    said = {(one.callee.rpartition(".")[2], tuple(one.lines)): one.keys for one in first}
    lines = {
        mark: number
        for number, text in enumerate(_STRICT.splitlines(), 1)
        for mark in ("U1", "T1", "B1", "K1")
        if f"# {mark}" in text
    }

    assert said[("update", (lines["U1"],))] == {"jedi_task_id": "taskSpec.jediTaskID"}
    assert said[("touch", (lines["T1"],))] == {"taskSpec.jediTaskID": "taskSpec.jediTaskID"}
    # checked() asks hasattr of it, which sets nothing (updateTask_JEDI's hasattr(taskSpec, tmpKey) at 1433).
    assert said[("update", (lines["K1"],))] == {"jedi_task_id": "taskSpec.jediTaskID"}
    # changed() stores the chain, resetThen() calls a method setting it, gotten() calls what getattr hands out,
    # shadowed() calls a parameter named hasattr; ``before`` is bound before the loop too.
    assert set(said) == {("update", (lines["U1"],)), ("touch", (lines["T1"],)), ("update", (lines["K1"],))}
    assert len(turns.changed) == 4
    assert any(one.startswith("before@") for one in turns.kept_out)
    ((callee, keys),) = [(one.callee.rpartition(".")[2], one.keys) for one in second]
    assert (callee, keys) == ("insert", {"job.jediTaskID": "task.jobs[*].jediTaskID"})


_CALL_BOUND = {
    "pandaserver/taskbuffer/bound.py": """\
        class Spec:
            def __init__(self):
                self.jediTaskID = None


        class Proxy:
            def update(self, jedi_task_id):
                pass


        class TaskBuffer:
            def __init__(self):
                self.proxy = Proxy()

            def updateTask(self, spec):
                self.proxy.update(spec.jediTaskID)


        taskBuffer = TaskBuffer()


        def pick(items):
            return items[0]


        def other():
            return Spec()


        def first_of(xs):
            for x in xs:
                return x


        def main(groups):
            for group in groups:
                first = pick(group)
                taskBuffer.updateTask(first)  # F1
                fresh = other()
                taskBuffer.updateTask(fresh)  # F2
                some = first_of(groups)
                taskBuffer.updateTask(some)  # F3
                taskBuffer.updateTask(prev)  # F4
                prev = pick(group)
        """,
}


def test_a_call_s_value_the_turn_binds_is_the_turn_s_where_its_ways_end_at_the_target(tmp_path):
    """``first = pick(group)`` -- a call handed the turn's name, returning ``items[0]`` -- handed on: its ways end at
    ``group``'s with ``[0]`` after them, so the run's key is the turn's, equal to ``group[0]``.  Not the turn's: a value
    a call makes anew (``other()``'s Spec), an element of the container itself (``first_of(groups)``, which ends where
    ``group``'s way ends but is any element), a value carried from the turn before (``prev``) -- each refused, and
    counted by why."""
    import textwrap

    from bamboo.codemap.models import RunKey, RunStart
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.setters import Setters

    rel = "pandaserver/taskbuffer/bound.py"
    reader, calls, trees, stack = _packed_reader(tmp_path, _CALL_BOUND)
    try:
        tree = trees[rel]
        func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "main")
        loop = next(node for node in ast.walk(func) if isinstance(node, ast.For))
        update = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "update")
        keyed = {
            (rel, update.lineno): (
                f"{rel}::Proxy.update",
                [
                    RunStart(
                        line=update.lineno + 1, at=f"{rel}::Proxy.update", logger="tmp_log", builder="create_tagged_logger",
                        mark="jediTaskID={}", key=[RunKey(expression="jedi_task_id", parameter="update.jedi_task_id")],
                    )
                ],
            )
        }
        turns = exitkeeps._TurnWalk(calls, keyed, Setters(calls), trees, reader)
        names = exitkeeps._turn_names(loop, func, {"group"}, turns.kept_out)
        found = exitkeeps._turn_runs(loop, names, rel, func, turns)
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    lines = {
        mark: number
        for number, text in enumerate(textwrap.dedent(_CALL_BOUND[rel]).splitlines(), 1)
        for mark in ("F1", "F2")
        if f"# {mark}" in text
    }
    ((row_lines, keys, same),) = [(one.lines, one.keys, one.same_as) for one in found]
    assert row_lines == [lines["F1"]]
    assert keys == {"jedi_task_id": "first.jediTaskID"}
    assert same == {"jedi_task_id": "group[0].jediTaskID"}
    assert turns.admitted == 1
    assert turns.refused["a binding not a call handed a turn's name"] == 2  # other(), first_of(groups)
    assert turns.refused["a binding from another turn"] == 1  # prev


_REBOUND = """
class Spec:
    def __init__(self):
        self.jediTaskID = None

    def copy(self):
        return Spec()


class Lock:
    def __enter__(self):
        return Spec()

    def __exit__(self, *args):
        return False


class Proxy:
    def update(self, jedi_task_id):
        pass

    def locked(self, jedi_task_id):
        return Lock()


proxy = Proxy()


def locking(specs):
    for spec in specs:
        with proxy.locked(spec.jediTaskID) as locked:  # L0
            proxy.update(spec.jediTaskID)  # L1
            spec = locked  # LR
            orig = spec.jediTaskID
            proxy.update(spec.jediTaskID)  # L2
            proxy.update(orig)  # L3


def tested(specs, flag):
    for spec in specs:
        proxy.update(spec.jediTaskID)  # T1
        if flag:
            spec = spec.copy()  # TR
        proxy.update(spec.jediTaskID)  # T2


def nested(specs):
    for spec in specs:
        def inner():
            spec = None
            return spec
        others = [spec for spec in specs]
        proxy.update(spec.jediTaskID)  # N1


def held_as(specs):
    for spec in specs:
        with proxy.locked(spec.jediTaskID) as spec:  # W0
            proxy.update(spec.jediTaskID)  # W1
"""


def test_a_target_bound_again_otherwise_in_the_turn_is_not_the_turn_s_where_that_may_come_first(tmp_path):
    """process_active_workflows 3440's shape: ``workflow_spec = locked_workflow_spec`` under the turn's ``with
    self.workflow_lock(workflow_spec.workflow_id) as locked_workflow_spec``, the calls after it handing the locked
    copy.  A call before the binding again, or the ``with``'s own, hands the turn's value; one it may come first to --
    under a test too (a method's value of the target, ``spec.copy()``), a ``with ... as`` of the target itself -- does
    not, nor a name bound from the target after it.  A binding in a nested function or a comprehension's is not the
    turn's name's.  Each binding again is said in kept_out."""
    import textwrap

    from bamboo.codemap.models import RunKey, RunStart
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.setters import Setters

    rel = "pandaserver/taskbuffer/rebound.py"
    modules, calls, _record = _keyed_corpus(tmp_path, {rel: _REBOUND})
    tree = next(module.tree for module in modules if module.rel_path == rel)
    attach_parents(tree)
    proxies = next(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "Proxy")
    at = {node.name: node.lineno for node in proxies.body if isinstance(node, ast.FunctionDef)}
    keyed = {
        (rel, at[name]): (
            f"{rel}::Proxy.{name}",
            [
                RunStart(
                    line=at[name] + 1, at=f"{rel}::Proxy.{name}", logger="tmp_log", builder="create_tagged_logger",
                    mark="jediTaskID={}", key=[RunKey(expression="jedi_task_id", parameter=f"{name}.jedi_task_id")],
                )
            ],
        )
        for name in ("update", "locked")
    }
    turns = exitkeeps._TurnWalk(calls, keyed, Setters(calls), {rel: tree})
    said = {}
    for name in ("locking", "tested", "nested", "held_as"):
        func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
        loop = next(node for node in ast.walk(func) if isinstance(node, ast.For))
        names = exitkeeps._turn_names(loop, func, set(_target_names(loop)), turns.kept_out)
        for one in exitkeeps._turn_runs(loop, names, rel, func, turns):
            said[(name, one.callee.rpartition(".")[2])] = one.lines
    lines = {
        mark: number
        for number, text in enumerate(textwrap.dedent(_REBOUND).splitlines(), 1)
        for mark in ("L0", "L1", "LR", "T1", "TR", "N1", "W0")
        if f"# {mark}" in text
    }

    assert said == {
        ("locking", "locked"): [lines["L0"]],
        ("locking", "update"): [lines["L1"]],
        ("tested", "update"): [lines["T1"]],
        ("nested", "update"): [lines["N1"]],
        ("held_as", "locked"): [lines["W0"]],
    }
    assert sorted(turns.kept_out) == sorted(f"spec@{lines[mark]}" for mark in ("LR", "TR", "W0"))


def test_a_field_of_an_object_is_read_through_the_last_change_touching_it(tmp_path):
    """JobGenerator 1233's ``jobSpec.jediTaskID = taskSpec.jediTaskID``, read at 845 through doGenerate's return: the
    store's value, taken out through the call as a return is -- the caller's argument.  A store under a test of its
    own is not taken (the object stays); a field no change touched since the making is marked ``made``, one since a
    row fill whose column cannot be named (an explicit select) ``filled``."""
    reader, _calls, trees, stack = _packed_reader(tmp_path)
    try:
        caller = next(
            node for node in ast.walk(trees[_PACKED_PROXY]) if isinstance(node, ast.FunctionDef) and node.name == "caller"
        )
        said = {}
        after = ("afterPut", "afterLoop", "afterIndex", "afterHanded", "afterAlias")
        for name in ("stored", "made", "filled", "unlisted", "deep", "caught", "keyField", *after):
            (statement,) = [
                node
                for node in ast.walk(caller)
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
            ]
            said[name] = {
                (one.kind, one.name, one.steps, one.untouched)
                for one in reader.read(statement.value, statement, _PACKED_PROXY, caller)
            }
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    # The unconditional store: the caller's fileID, handed as jediTaskID.  The store under `if flag:` keeps its object.
    assert ("parameter", "fileID", (), "") in said["stored"]
    assert any(one[0] == "object" and one[2] == (".jediTaskID",) and not one[3] for one in said["stored"])
    assert said["made"] == {("object", "JediFileSpec", (".lfn",), "made")}
    assert said["filled"] == {("object", "JediFileSpec", (".lfn",), "filled")}
    # A field the fill does not set (not in _attributes): no change touched it since the making.
    assert said["unlisted"] == {("object", "JediFileSpec", (".extra",), "made")}
    # other.lfn was stored, but its change is dropped where middle is stored in holder: not "made".
    assert not any(one[3] for one in said["deep"])
    # An object a handler catches: what was done to it before the raise is not on the way.
    assert said["caught"] == {("object", "FileError", (".lfn",), "")}
    # An object used as a dict's key, its changes dropped where the key is read: not "made".
    assert not any(one[3] for one in said["keyField"])
    # An object changed after it was put into a list -- through the name it was put by, by a call handed it, through an
    # alias, through the list's element by index or by a loop over the list: none of them "made", none a store's value.
    for name in after:
        assert said[name] == {("object", "JediFileSpec", (".lfn",), "")}, name


_TWO_FILES = {
    "pandaserver/taskbuffer/JediFileSpec.py": _PACKED[_PACKED_SPEC],
    "pandaserver/taskbuffer/maker.py": """\
        from pandaserver.taskbuffer.JediFileSpec import JediFileSpec


        def make():
            return JediFileSpec()
        """,
    "pandaserver/taskbuffer/storer.py": """\
        from pandaserver.taskbuffer.maker import make
        def fill(flag):
            spec = make()
            if flag:
                x = 0
                spec.lfn = "set"
            return [spec]


        def read(flag):
            for spec in fill(flag):
                got = spec.lfn
        """,
}


def test_a_store_in_another_file_than_the_making_is_not_taken_by_line(tmp_path):
    """The making's line is its own file's: maker.py's ``JediFileSpec()`` at 5 is not storer.py's line 5 (``x = 0``,
    in the store's block, before it) -- the store under ``if flag:`` is not taken; the object stays."""
    reader, _calls, trees, stack = _packed_reader(tmp_path, _TWO_FILES)
    try:
        rel = "pandaserver/taskbuffer/storer.py"
        read = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "read")
        (statement,) = [node for node in ast.walk(read) if isinstance(node, ast.Assign)]
        said = {(one.kind, one.name) for one in reader.read(statement.value, statement, rel, read)}
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    assert ("constant", "'set'") not in said
    assert ("object", "JediFileSpec") in said


_CALLEE_CHANGED = {
    _PACKED_SPEC: _PACKED[_PACKED_SPEC],
    "pandaserver/dataservice/closer.py": """\
        class Closer:
            def __init__(self, taskBuffer, job):
                self.task_buffer = taskBuffer
                self.job = job
                self.all_subscription_finished = None

            def check_sub_datasets_in_jobset(self):
                if self.all_subscription_finished is not None:
                    return self.all_subscription_finished  # EARLY
                jobs = self.task_buffer.getOriginalConsumers(self.job.jediTaskID)
                for job_spec in jobs:
                    if job_spec.x != 0:
                        self.all_subscription_finished = False
                        break
                if self.all_subscription_finished is None:
                    self.all_subscription_finished = True
                return self.all_subscription_finished

            def deeper(self):
                self.all_subscription_finished = True
                return self.inner()

            def inner(self):
                return self.all_subscription_finished

            def keep(self, spec):
                self.held = spec
                spec.lfn = "kept"
                return self.held

            def other(self):
                self.job = None
                return self.all_subscription_finished
        """,
    "pandaserver/dataservice/later.py": """\
        from pandaserver.taskbuffer.JediFileSpec import JediFileSpec


        def make():
            spec = JediFileSpec()
            return spec


        def wrap(spec):
            box = []
            box.append(spec)
            spec.lfn = "late"
            return box[0]


        def by_name(spec):
            spec.lfn = "named"
            named = {}
            named["a"] = spec
            return named["a"]


        def pair():
            spec = JediFileSpec()
            return spec, 1
        """,
    "pandaserver/daemons/scripts/datasetManager.py": """\
        from pandaserver.dataservice.closer import Closer
        from pandaserver.dataservice.later import by_name, make, pair, wrap
        from pandaserver.taskbuffer.JediFileSpec import JediFileSpec


        def run(taskBuffer, job):
            cThr = Closer(taskBuffer, job)
            allFinished = cThr.check_sub_datasets_in_jobset()
            dThr = Closer(taskBuffer, job)
            deeper = dThr.deeper()
            kThr = Closer(taskBuffer, job)
            kept = kThr.keep(JediFileSpec()).lfn
            oThr = Closer(taskBuffer, job)
            other = oThr.other()
            made = make()
            made.lfn = "set"
            later = made.lfn
            wrapped = wrap(JediFileSpec()).lfn
            named = by_name(JediFileSpec()).lfn
            untouched = make().lfn
            listed = [make().lfn]
            r = pair()
            r[0].lfn = "set"
            element = r[0].lfn
        """,
}


def test_a_field_a_callee_changes_before_the_read_is_not_untouched(tmp_path):
    """Freezer.run 352's ``allFinished``: ``Closer.check_sub_datasets_in_jobset`` stores
    ``self.all_subscription_finished`` (in a loop, under ``is None``) before it returns it -- the receiver's field is
    not what ``__init__`` left.  Where the callee may change the field it reads off its ``self`` between its entry and
    the read -- also through a call on ``self`` (``self.inner()``) --, or a parameter a field of ``self`` holds
    (``return self.held``), the end is left as it is; a store of another field (other()) leaves the mark.  A store the
    caller makes after the call is on the way before the field is read (a field read at the callee's returns is not
    taken there), so is one of the element a container's change reaches (``r[0].lfn = x``); a put in the callee and
    the changes it dropped there go out of the call with the way.  The early return, before any store, and
    ``make().lfn`` -- also put into a list -- are ``made``."""
    reader, _calls, trees, stack = _packed_reader(tmp_path, _CALLEE_CHANGED)
    try:
        rel = "pandaserver/daemons/scripts/datasetManager.py"
        run = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "run")
        said = {}
        for statement in ast.walk(run):
            if not isinstance(statement, ast.Assign) or not isinstance(statement.targets[0], ast.Name):
                continue
            name = statement.targets[0].id
            said[name] = {
                (one.kind, one.name, one.steps, one.untouched, tuple(change.at.rpartition(":")[2] for change in one.changes))
                for one in reader.read(statement.value, statement, rel, run)
                if one.kind != "stop"
            }
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    field = (".all_subscription_finished",)
    assert said["allFinished"] == {("object", "Closer", field, "made", ()), ("object", "Closer", field, "", ())}
    assert said["deeper"] == {("object", "Closer", field, "", ())}
    assert ("object", "JediFileSpec", (".lfn",), "", ()) in said["kept"]
    assert said["other"] == {("object", "Closer", field, "made", ())}
    assert said["later"] == {("object", "JediFileSpec", (".lfn",), "", ("16",))}
    assert not any(one[3] for one in said["wrapped"] | said["named"])
    assert said["untouched"] == {("object", "JediFileSpec", (".lfn",), "made", ())}
    assert ("object", "JediFileSpec", (".lfn",), "made", ()) in said["listed"]
    assert {one[3] for one in said["element"]} == {""}


_PUT_FORMS = {
    _PACKED_SPEC: _PACKED[_PACKED_SPEC],
    "pandaserver/taskbuffer/puts.py": """\
        from pandaserver.taskbuffer.JediFileSpec import JediFileSpec


        class Holder:
            def __init__(self):
                self.spec = None


        def path_put():
            specs = []
            holder = Holder()
            holder.spec = JediFileSpec()
            specs.append(holder.spec)
            holder.spec.lfn = "path"
            return specs


        def enumerated():
            specs = []
            specs.append(JediFileSpec())
            for i, s in enumerate(specs):
                s.lfn = "enumerated"
            return specs


        def items():
            by_name = {}
            by_name["a"] = JediFileSpec()
            for name, s in by_name.items():
                s.lfn = "items"
            return list(by_name.values())


        def copied():
            specs = []
            specs.append(JediFileSpec())
            for s in specs[:]:
                s.lfn = "copied"
            return specs


        def kept_in_place():
            specs = []
            specs.append(JediFileSpec())
            for s in list(specs):
                count = 1
            return specs


        def caller():
            for spec in path_put():
                viaPath = spec.lfn
            for spec in enumerated():
                viaEnumerate = spec.lfn
            for spec in items():
                viaItems = spec.lfn
            for spec in copied():
                viaCopy = spec.lfn
            for spec in kept_in_place():
                viaKept = spec.lfn
        """,
}


def test_a_change_after_the_put_through_a_path_put_or_a_loop_of_any_form_over_the_container_is_read(tmp_path):
    """``specs.append(holder.spec)`` then ``holder.spec.lfn = x`` changes what was put; so does a loop over the
    container's ``enumerate``, ``items()``, a copy -- each name its target binds read.  None of them ``made``; a loop
    over the container that changes nothing leaves the mark."""
    reader, _calls, trees, stack = _packed_reader(tmp_path, _PUT_FORMS)
    try:
        rel = "pandaserver/taskbuffer/puts.py"
        caller = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "caller")
        said = {}
        for statement in ast.walk(caller):
            if isinstance(statement, ast.Assign) and isinstance(statement.targets[0], ast.Name):
                said[statement.targets[0].id] = {
                    (one.kind, one.name, one.steps, one.untouched)
                    for one in reader.read(statement.value, statement, rel, caller)
                    if one.kind == "object"
                }
        ends = dict(reader.field_ends)
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    for name in ("viaPath", "viaEnumerate", "viaItems", "viaCopy"):
        assert said[name] == {("object", "JediFileSpec", (".lfn",), "")}, name
    assert said["viaKept"] == {("object", "JediFileSpec", (".lfn",), "made")}
    assert len(ends["taken out of a container: a change after the put"]) == 1
    assert len(ends["taken out of a container: a change through an element after the put"]) == 3


def test_a_put_s_values_are_read_by_the_name_and_the_path_read_off_it():
    roots = heldfrom._put_roots([ast.parse(text, mode="eval").body for text in ("tmp.spec", "self.spec[k]", "(a, b)")])
    assert roots == [("a", ""), ("b", ""), ("k", ""), ("self", ".spec"), ("tmp", ".spec")]
    assert heldfrom._loop_names(ast.parse("for i, (k, *s) in x: pass").body[0].target) == ["i", "k", "s"]
    assert heldfrom._loop_names(ast.parse("for self.s in x: pass").body[0].target) is None


def test_two_ways_differing_only_in_being_caught_are_one_source():
    way = heldfrom._Way("object", name="FileError", line=3, steps=(".lfn",))
    sources, _stops = heldfrom._said([way, way._replace(caught=True)])
    assert len(sources) == 1


_ROUTED = {
    "pandaserver/dataservice/activated.py": """\
        def rename(dataset):
            dataset.name = "renamed"


        def look(dataset):
            return dataset.name


        class Activator:
            def __init__(self, dataset, taskBuffer):
                self.dataset = dataset
                self.taskBuffer = taskBuffer

            def run(self):
                tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R1
                ids = self.taskBuffer.update(self.dataset.name)  # C1

            def changed(self):
                tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R2
                self.dataset.name = "other"
                ids = self.taskBuffer.update(self.dataset.name)  # C2

            def branch(self, flag):
                if flag:
                    tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R3
                else:
                    ids = self.taskBuffer.update(self.dataset.name)  # C3

            def reloaded(self):
                tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R4
                self.reload()
                ids = self.taskBuffer.update(self.dataset.name)  # C4

            def handed(self):
                tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R5
                rename(self.dataset)
                ids = self.taskBuffer.update(self.dataset.name)  # C5

            def looked(self):
                tmpLog = LogWrapper(_logger, f"run-{self.dataset.name}")  # R6
                look(self.dataset)
                ids = self.taskBuffer.update(self.dataset.name)  # C6

            def turn(self, datasets):
                for ds in datasets:  # L7
                    ids = self.taskBuffer.update(ds.name)  # C7
                    tmpLog = LogWrapper(_logger, f"run-{ds.name}")  # R7

            def turnBefore(self, datasets):
                for ds in datasets:  # L8
                    tmpLog = LogWrapper(_logger, f"run-{ds.name}")  # R8
                    ids = self.taskBuffer.update(ds.name)  # C8

            def reload(self):
                self.dataset = None
        """,
}


def test_a_route_key_is_a_run_s_key_where_the_run_s_binding_leads_to_the_call_unchanged(tmp_path):
    """Activator.run's run at 65 is keyed ``self.dataset.name``, and its route at 70 into
    updateInFilesReturnPandaIDs hands the same: the route key holds the run's key.  Not where the chain is stored
    between (changed()), where the run is bound in one branch and the call is in the other (branch()), where a
    setter of a part of the chain is called between (reloaded(): ``self.reload()`` sets ``self.dataset``), or a
    part is handed to a call that sets the next attribute (handed(): ``rename(self.dataset)``) -- but one that sets
    none does not count (looked()).  A run bound after the call in its turn reaches the call only around the loop's
    top, where the loop binds the key's root again (turn()); one bound before the call in its turn holds it
    (turnBefore())."""
    import textwrap
    from types import SimpleNamespace

    from bamboo.codemap.models import RouteKey, RunKey, RunStart

    rel = "pandaserver/dataservice/activated.py"
    marks = ("R1", "C1", "R2", "C2", "R3", "C3", "R4", "C4", "R5", "C5", "R6", "C6", "L7", "C7", "R7", "L8", "R8", "C8")
    _reader, calls, trees, stack = _packed_reader(tmp_path, _ROUTED)
    try:
        lines = {
            mark: number
            for number, text in enumerate(textwrap.dedent(_ROUTED[rel]).splitlines(), 1)
            for mark in marks
            if f"# {mark}" in text
        }

        def node(name, run_mark, expression="self.dataset.name", per_turn_of=0):
            owner = f"{rel}::Activator.{name}"
            run = RunStart(
                line=lines[run_mark], at=owner, logger="tmpLog", builder="LogWrapper", mark="run-{}",
                key=[RunKey(expression=expression)], per_turn_of=per_turn_of,
            )
            return SimpleNamespace(owner=owner, runs=[run])

        keys = {
            mark: RouteKey(
                column="FileSpec.dispatchDBlock",
                expression="ds.name" if mark in ("C7", "C8") else "self.dataset.name",
                at=f"{rel}:{lines[mark]}",
            )
            for mark in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8")
        }
        fragment = SimpleNamespace(
            function_prints=[
                node("run", "R1"),
                node("changed", "R2"),
                node("branch", "R3"),
                node("reloaded", "R4"),
                node("handed", "R5"),
                node("looked", "R6"),
                node("turn", "R7", "ds.name", lines["L7"]),
                node("turnBefore", "R8", "ds.name", lines["L8"]),
            ],
            read_sites=[SimpleNamespace(call_readings=[SimpleNamespace(keys=list(keys.values()))])],
        )
        said = heldfrom.route_runs(fragment, trees, calls)
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    linked = {mark: [(one.owner.rpartition(".")[2], one.run, one.key) for one in key.runs] for mark, key in keys.items()}
    assert linked == {
        "C1": [("run", lines["R1"], 0)],
        "C2": [],
        "C3": [],
        "C4": [],
        "C5": [],
        "C6": [("looked", lines["R6"], 0)],
        "C7": [],
        "C8": [("turnBefore", lines["R8"], 0)],
    }
    assert said == {
        "linked": 3,
        "changed between": 2,
        "the binding does not lead to the call": 1,
        "changed between: a setter of a part": 1,
        "changed between: a call handed a part": 1,
    }


_STATUS_FAILURES = "".join(
    f"""
        if flag == {index}:
            return failedRet"""
    for index in range(11)
)
_STATUS = {
    "pandaserver/jedicore/Interaction.py": """\
class StatusCode(object):
    def __init__(self, value):
        self.value = value

    def __eq__(self, other):
        try:
            return bool(self.value == other.value)
        except Exception:
            return False


SC_SUCCEEDED = StatusCode(0)
SC_FAILED = StatusCode(1)
SC_FATAL = StatusCode(2)

statusCodeMap = {
    "SC_SUCCEEDED": SC_SUCCEEDED,
    "SC_FAILED": SC_FAILED,
    "SC_FATAL": SC_FATAL,
}


def installSC(cls):
    for sc, val in statusCodeMap.items():
        setattr(cls, sc, val)
""",
    "pandaserver/jediorder/JobGenerator.py": """\
from pandaserver.jedicore import Interaction


class JobGeneratorThread:
    SC_SUCCEEDED: Interaction.StatusCode
    SC_FAILED: Interaction.StatusCode

    def doGenerate(self, taskSpec, flag):
        failedRet = (
            Interaction.SC_FAILED,
            [],
            [],
        )"""
    + _STATUS_FAILURES
    + """
        jobSpecList = [taskSpec]
        if flag == 99:
            return self.compute(), jobSpecList, []
        return Interaction.SC_SUCCEEDED, jobSpecList, []

    def byFlag(self, taskSpec, flag):
        goForward = True
        try:
            tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
        except Exception:
            tmpStat = Interaction.SC_FAILED
        if tmpStat != Interaction.SC_SUCCEEDED:
            goForward = False
        if goForward:
            flagged = pandaJobs

    def direct(self, tasks, flag):
        for taskSpec in tasks:
            tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
            if tmpStat != Interaction.SC_SUCCEEDED:
                continue
            direct = pandaJobs

    def bySelf(self, taskSpec, flag):
        tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
        if tmpStat == self.SC_FAILED:
            return
        bySelf = pandaJobs

    def failedOnly(self, taskSpec, flag):
        tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
        if tmpStat != self.SC_FAILED:
            return
        failedOnly = pandaJobs

    def unresolved(self, taskSpec, flag):
        tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
        if tmpStat != self.SC_UNKNOWN:
            return
        unresolved = pandaJobs

    def doSetup(self, taskSpec, pandaJobs):
        if taskSpec:
            return Interaction.SC_FAILED
        return Interaction.SC_SUCCEEDED

    def runImpl(self, inputList, flag):
        for taskSpec in inputList:
            readyToSubmitJob = False
            goForward = True
            if not taskSpec:
                goForward = False
            if goForward:
                try:
                    tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
                except Exception:
                    tmpStat = Interaction.SC_FAILED
                if tmpStat != Interaction.SC_SUCCEEDED:
                    goForward = False
                elif not pandaJobs:
                    goForward = False
            if goForward:
                tmpStat = self.doSetup(taskSpec, pandaJobs)
                if tmpStat != Interaction.SC_SUCCEEDED:
                    taskSpec = None
                else:
                    readyToSubmitJob = True
            if readyToSubmitJob:
                submitted = pandaJobs

    def runAgain(self, inputList, flag):
        for taskSpec in inputList:
            readyToSubmitJob = False
            goForward = True
            if goForward:
                try:
                    tmpStat, pandaJobs, datasetToRegister = self.doGenerate(taskSpec, flag)
                except Exception:
                    tmpStat = Interaction.SC_FAILED
                if tmpStat != Interaction.SC_SUCCEEDED:
                    goForward = False
                if flag:
                    goForward = True
            if goForward:
                readyToSubmitJob = True
            if readyToSubmitJob:
                again = pandaJobs


Interaction.installSC(JobGeneratorThread)
""",
}


def test_a_callee_s_return_whose_status_the_caller_s_test_rules_out_is_left_out_where_it_is_read(tmp_path):
    """JobGenerator 771's ``tmpStat, pandaJobs, ... = self.doGenerate(...)``: doGenerate returns ``failedRet``
    (``Interaction.SC_FAILED``) at 11 places and ``Interaction.SC_SUCCEEDED`` once.  A read of pandaJobs past ``if
    tmpStat != Interaction.SC_SUCCEEDED: continue`` has the success return's ways alone; past ``if tmpStat ==
    self.SC_FAILED: return`` too -- ``self.SC_FAILED`` is what ``Interaction.installSC`` sets on the class, the same
    value as ``Interaction.SC_FAILED``; past ``if tmpStat != self.SC_FAILED: return`` the failures' alone, a spelling
    not being a value.  A return whose status is not read (``self.compute()``) is never left out, nor a way that may
    have left by it as well as by a failure.  A test of a flag set under one of the status (779's ``goForward``) rules
    them out through the flag's value there; a constant the corpus does not bind (``self.SC_UNKNOWN``) rules nothing
    out."""
    reader, _calls, trees, stack = _packed_reader(tmp_path, _STATUS)
    rel = "pandaserver/jediorder/JobGenerator.py"
    try:
        said = {}
        for name in ("flagged", "direct", "bySelf", "failedOnly", "unresolved"):
            (statement,) = [
                node
                for node in ast.walk(trees[rel])
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
            ]
            func = next(one for one in heldfrom.pathcond.ancestors(statement) if isinstance(one, ast.FunctionDef))
            said[name] = {
                place.rpartition(":")[2]
                for one in reader.read(statement.value, statement, rel, func)
                for place in one.chosen
                if place.startswith(rel)
            }
        ruled = {kind: len(marks) for kind, marks in reader.status_ruled.items()}
        lines = _STATUS[rel].splitlines()
        failures = {str(number) for number, text in enumerate(lines, 1) if text.strip() == "return failedRet"}
        (success,) = [
            str(number) for number, text in enumerate(lines, 1) if "return Interaction.SC_SUCCEEDED, jobSpecList" in text
        ]
        (unread,) = [str(number) for number, text in enumerate(lines, 1) if "return self.compute()" in text]
        # A way that may have left by a failure or by the unread return, past `continue` on a failure: kept.
        direct = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "direct")
        site = next(node for node in ast.walk(direct) if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple))
        (read,) = [node for node in ast.walk(direct) if isinstance(node, ast.Name) and node.id == "pandaJobs" and node.lineno > site.lineno]
        both = heldfrom._Way("unknown", "[]", 1, chosen=(f"{rel}:{min(failures)}", f"{rel}:{unread}"))
        once = both._replace(chosen=(f"{rel}:{min(failures)}",))
        kept = reader._status_kept("pandaJobs", read, site, rel, direct, [both, once])
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    assert len(failures) == 11
    assert kept == [both]
    assert said["direct"] == said["bySelf"] == {success, unread}
    assert said["failedOnly"] == failures | {unread}
    # 779's flag: goForward is False past the status test on every way a failure comes by (the walk, R4b).
    assert said["flagged"] & (failures | {success, unread}) == {success, unread}
    assert said["unresolved"] >= failures | {success, unread}
    assert ruled["left out"] == 11 + 11 + 1


def test_a_flag_set_under_a_test_of_the_status_rules_the_failure_returns_out_through_the_flag(tmp_path):
    """P43's shape (JobGenerator.runImpl): 630 / 632 set readyToSubmitJob and goForward at the turn's top; 779's ``if
    tmpStat != Interaction.SC_SUCCEEDED:`` sets goForward False (784); 799's ``if goForward:`` holds 802's tmpStat bound
    again and 818's ``readyToSubmitJob = True``; 829's ``if readyToSubmitJob:`` holds the read at 845.  With doGenerate's
    status a failure the walk (pathcond.flag_values) finds readyToSubmitJob False at 829 on every way: the failure
    returns are left out.  Where a way past the status test sets the flag True again (runAgain), nothing is."""
    reader, _calls, trees, stack = _packed_reader(tmp_path, _STATUS)
    rel = "pandaserver/jediorder/JobGenerator.py"
    try:
        said = {}
        for name in ("submitted", "again"):
            (statement,) = [
                node
                for node in ast.walk(trees[rel])
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
            ]
            func = next(one for one in heldfrom.pathcond.ancestors(statement) if isinstance(one, ast.FunctionDef))
            said[name] = {
                place.rpartition(":")[2]
                for one in reader.read(statement.value, statement, rel, func)
                for place in one.chosen
                if place.startswith(rel)
            }
        flagged = len(reader.status_ruled["left out by a flag"])
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)

    lines = _STATUS[rel].splitlines()
    failures = {str(number) for number, text in enumerate(lines, 1) if text.strip() == "return failedRet"}
    (success,) = [str(number) for number, text in enumerate(lines, 1) if "return Interaction.SC_SUCCEEDED, jobSpecList" in text]
    (unread,) = [str(number) for number, text in enumerate(lines, 1) if "return self.compute()" in text]
    returns = failures | {success, unread}
    assert said["submitted"] & returns == {success, unread}
    assert said["again"] & returns == returns
    assert flagged == 11


def test_flag_values_walks_only_the_arms_the_known_values_leave():
    """pathcond.flag_values from the unpacking with ``s`` failing: ``ok`` is False at ``if ok:`` on every way (779's
    ``else`` is not taken); with ``s`` unknown it is not known there; a flag no test reads is not walked; ``s`` bound
    again is no longer known."""
    from bamboo.codemap import pathcond

    tree = ast.parse(
        "def f(items):\n"
        "    for item in items:\n"
        "        ok = True\n"
        "        count = 0\n"
        "        s, value = g(item)\n"
        "        if s != 0:\n"
        "            ok = False\n"
        "        s = h()\n"
        "        if ok:\n"
        "            use(value)\n"
        "        if s:\n"
        "            pass\n"
    )
    attach_parents(tree)
    func = tree.body[0]
    loop = func.body[0]
    start, test_ok, test_s = loop.body[2], loop.body[5].test, loop.body[6].test
    assert pathcond.flags_of(func) == {"ok"}
    failed = pathcond.flag_values(func, start, {"s": 1})
    assert failed[id(test_ok)]["ok"] is False
    assert failed[id(test_s)]["s"] is pathcond.FLAG_UNKNOWN
    unknown = pathcond.flag_values(func, start, {"s": pathcond.FLAG_UNKNOWN})
    assert unknown[id(test_ok)]["ok"] is pathcond.FLAG_UNKNOWN


def test_flag_values_reads_a_case_body_a_finally_left_by_a_jump_and_no_flag_a_nested_function_binds():
    """A flag a ``case`` sets is walked (the case bodies and the way past them all), so ``ok`` is not False at ``if
    ok:``; a ``break`` leaving a ``try`` whose ``finally`` sets the flag leaves it unknown; a name a nested function
    binds (``nonlocal``) is no flag."""
    from bamboo.codemap import pathcond

    tree = ast.parse(
        "def f(items, kind):\n"
        "    ok = True\n"
        "    s, value = g()\n"
        "    if s != 0:\n"
        "        ok = False\n"
        "    match kind:\n"
        "        case 'x':\n"
        "            ok = True\n"
        "    if ok:\n"
        "        use(value)\n"
        "\n"
        "def h(items):\n"
        "    ok = True\n"
        "    s, value = g()\n"
        "    if s != 0:\n"
        "        ok = False\n"
        "    while True:\n"
        "        try:\n"
        "            break\n"
        "        finally:\n"
        "            ok = True\n"
        "    if ok:\n"
        "        use(value)\n"
        "\n"
        "def k(items):\n"
        "    ok = True\n"
        "    def reset():\n"
        "        nonlocal ok\n"
        "        ok = True\n"
        "    if ok:\n"
        "        reset()\n"
    )
    attach_parents(tree)
    f, h, k = tree.body
    test_f = f.body[4].test
    test_h = h.body[4].test
    assert pathcond.flag_values(f, f.body[1], {"s": 1})[id(test_f)]["ok"] is pathcond.FLAG_UNKNOWN
    assert pathcond.flag_values(h, h.body[1], {"s": 1})[id(test_h)]["ok"] is pathcond.FLAG_UNKNOWN
    assert "ok" not in pathcond.flags_of(k)


_JOB_REPORT = '''\
import logging

_logger = logging.getLogger("x")


class AdderGen:
    def process_job_report(self):
        _logger.debug("start")  # P0
        if self.job is None:
            _logger.debug("no job")  # P1
            return True
        if self.event_service:
            self.register_event_service_files()  # R1
            return True
        self.updated = self.taskBuffer.updateJobs([self.job])  # R2
        _logger.debug(f"updated {self.updated}")  # P2
        try:
            self.taskBuffer.archive(self.job)  # R3
            _logger.debug("archived")  # P3
        except Exception:
            _logger.error("archive failed")  # P4
        _logger.debug("end")  # P5
        return True

    def run(self):
        try:
            self.process_job_report()  # C1
            count = len(self.files)
            _logger.debug(f"{count}")
            try:
                self.inner()  # C2
            except Exception:  # H2
                pass
            try:
                self.other()  # C3
            except KeyError:  # H3
                pass
        except Exception:  # H1
            _logger.error("failed")

    def mixed(self, kind):
        try:
            match self.pick(kind):  # M1
                case "a":
                    self.handle_a()  # M2
                case _:
                    try:
                        self.handle_b()  # M3
                    except Exception:
                        pass
            if kind is None:
                raise ValueError("no kind")  # X1
            try:
                self.grouped()  # T1
            except* KeyError:
                pass
        except Exception:  # HM
            _logger.error("failed")
'''


def test_an_uncaught_exception_may_skip_what_any_raising_call_reaches_a_later_try_s_statements_too(tmp_path):
    """process_job_report's shape: its first call that may raise (R1) is in an early branch that returns, and 472's
    (R2) is not the first by line -- what an exception may skip is read from every such call; the prints under the
    later try catching all (P3, P4) are skipped all the same, that try not catching a raise from before it.  *before*:
    the prints on every way to every such call (P0)."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        FunctionPrintsNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import exitkeeps

    package, file = "pandaserver", "pandaserver/dataservice/adder_gen.py"
    path = tmp_path / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_JOB_REPORT)
    parsed = calls_mod.parsed(path)
    modules = [SourceModule(package=package, rel_path=file, tree=parsed[1], source=_JOB_REPORT, blob_sha=blob_sha(_JOB_REPORT))]
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
            anchor=Anchor(package=package, file=file, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({package: tmp_path / package}, [file])
    ]
    fragment = MapFragment(map_id="m", derived_from="v", function_prints=prints)
    exitkeeps.attach(fragment, modules, None)
    lines = {held.rsplit("# ", 1)[1]: n for n, held in enumerate(_JOB_REPORT.splitlines(), 1) if "  # " in held}
    report = lines["P0"] - 1

    (keep,) = [one for one in fragment.exit_keeps if one.exit == f"uncaught@{report}"]
    assert keep.before == [lines["P0"]]
    assert keep.may_skip_prints == [lines["P2"], lines["P3"], lines["P4"], lines["P5"]]


def test_a_handler_mark_says_the_statements_of_its_try_that_may_raise_into_it(tmp_path):
    """AdderGen.run's handler at 126 catches what ``self.process_job_report()`` at 114 raises: its mark's *raised_by*.
    A builtin's call and a print raise nothing here; a call an inner try catching all holds is that try's (H2), one
    an inner try naming a class holds is both (H3, H1)."""
    from bamboo.codemap import pathcond as pathcond_mod
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import handlermarks

    package = "pkg"
    file = f"{package}/m.py"
    root = tmp_path / package
    root.mkdir()
    (root / "__init__.py").write_text("")
    (root / "m.py").write_text(_JOB_REPORT)
    tree = ast.parse(_JOB_REPORT)
    pathcond_mod.attach_parents(tree)
    module = SourceModule(package=package, rel_path=file, tree=tree, source=_JOB_REPORT, blob_sha=blob_sha(_JOB_REPORT))
    calls = sqlwrite.corpus_calls([module], {package: root})
    marks = {one.line: one for one in handlermarks.handler_marks([module], calls, {})}
    lines = {held.rsplit("# ", 1)[1]: n for n, held in enumerate(_JOB_REPORT.splitlines(), 1) if "  # " in held}

    assert marks[lines["H1"]].raised_by == [lines["C1"], lines["C3"]]
    assert marks[lines["H2"]].raised_by == [lines["C2"]]
    assert marks[lines["H3"]].raised_by == [lines["C3"]]
    assert marks[lines["R3"] + 2].raised_by == [lines["R3"]]
    # A match's subject and its cases' calls, an explicit raise, a call under an inner try* naming a class -- not the
    # match line for a case's call, nor one under an inner try catching all, nor the try* line.
    assert marks[lines["HM"]].raised_by == [lines["M1"], lines["M2"], lines["X1"], lines["T1"]]


def test_may_raise_reads_a_match_s_subject_alone_and_no_explicit_raise_or_try_star():
    from bamboo.codemap.panda import exitkeeps

    tree = ast.parse(
        "match kind:\n"
        "    case 'a':\n"
        "        handle()\n"
        "raise Custom('x')\n"
        "try:\n"
        "    handle()\n"
        "except* KeyError:\n"
        "    pass\n"
        "match pick(kind):\n"
        "    case _:\n"
        "        pass\n"
    )
    match, raised, star, picked = tree.body
    assert not exitkeeps.may_raise(match)
    assert not exitkeeps.may_raise(raised)
    assert not exitkeeps.may_raise(star)
    assert exitkeeps.may_raise(picked)


#: DataCarousel 1044-1139 (pin s): _get_active_source_rses and _get_source_type_of_dataset, pasted whole.
_OWN_DC = r'''
class DataCarouselInterface(object):
    def _get_active_source_rses(self) -> set[str] | None:
        """
        Get the set of active source RSEs according to DC config

        Returns:
            set[str] | None : set of source RSEs if successful; None if failed with exception
        """
        tmp_log = LogWrapper(logger, "_get_active_source_tapes")
        try:
            active_source_tapes = self._get_active_source_tapes()
            if active_source_tapes is None:
                # a config that cannot be read means no tape is active, which is what the
                # per-RSE test below reached anyway, one logged traceback at a time
                active_source_tapes = set()
            active_source_rses_set = set()
            for rse, rse_config in self.dc_config_map.source_rses_config.items():
                try:
                    # both physical tape and RSE are active
                    if rse_config.tape in active_source_tapes and rse_config.active is not False:
                        active_source_rses_set.add(rse)
                except Exception:
                    # errors with the rse
                    tmp_log.error(f"got error with {rse} ; {traceback.format_exc()}")
                    continue
        except Exception:
            # other unexpected errors
            tmp_log.error(f"got error ; {traceback.format_exc()}")
            return None
        else:
            return active_source_rses_set

    def _get_source_type_of_dataset(
        self, dataset: str, active_source_rses_set: set[str] | None = None
    ) -> tuple[(str | None), set[str], (dict[str, Any] | None), bool, list[str]]:
        """
        Get source type and permanent (tape or datadisk) RSEs of a dataset

        Args:
            dataset (str): dataset name
            active_source_rses_set (set | None): active source RSE set to reuse. If None, will get a new one in the method

        Returns:
            str | None : source type of the dataset, "datadisk" if replica on any datadisk, "tape" if replica only on tapes, None if not found
            set : set of permanent RSEs, empty if none was found
            dict | None : staging rule as returned by DDM if existing, otherwise None
            bool : whether to pin the dataset
            list : list of suggested destination RSEs; currently only datadisks with full replicas to pin
        """
        tmp_log = LogWrapper(logger, f"_get_source_type_of_dataset dataset={dataset}")
        try:
            # initialize
            source_type = None
            rse_set = set()
            to_pin = False
            suggested_destination_rses_set = set()
            # get active source rses
            if active_source_rses_set is None:
                active_source_rses_set = self._get_active_source_rses()
            # get filtered replicas and staging rule of the dataset
            filtered_replicas_map, staging_rule, all_disk_repli_ruleless, orig_replicas_map = self._get_filtered_replicas(dataset)
            # algorithm
            if filtered_replicas_map["datadisk"]:
                # replicas already on datadisk and with rule
                source_type = "datadisk"
                # source datadisk RSEs from DDM
                rse_set = {replica for replica in filtered_replicas_map["datadisk"]}
            elif filtered_replicas_map["tape"]:
                # replicas on tape and without rule to pin it on datadisk
                source_type = "tape"
                # source tape RSEs from DDM
                rse_set = {replica for replica in filtered_replicas_map["tape"]}
                # filter out inactive source tape RSEs according to DC config
                if active_source_rses_set is not None:
                    rse_set &= active_source_rses_set
                # condiser unfound if no active source tape
                if not rse_set:
                    source_type = None
                    tmp_log.warning("all its source tapes are inactive")
                # dataset pinning
                if all_disk_repli_ruleless:
                    # replica on disks but without rule to pin on datadisk; to pin the dataset to datadisk
                    to_pin = True
                    suggested_destination_rses_set |= set(orig_replicas_map["datadisk"])
            else:
                # no replica found on tape nor on datadisk (can be on transient disk); skip
                pass
            # return
            tmp_log.debug(
                f"source_type={source_type} rse_set={rse_set} staging_rule={staging_rule} to_pin={to_pin} "
                f"suggested_destination_rses_set={suggested_destination_rses_set}"
            )
            return (source_type, rse_set, staging_rule, to_pin, list(suggested_destination_rses_set))
        except Exception as e:
            # other unexpected errors
            raise e
'''[1:]

#: request_shape.py 260-325 (pin s): parse_query, pasted whole.
_OWN_QUERY = r'''
def parse_query(raw: Any, position: int) -> Query:
    """
    Check the shape of a query, without the database.

    Args:
        raw(Any): the query as the request gives it
        position(int): its position in the request, which an "in" from an earlier query refers below

    Returns:
        Query: the query, names in lower case

    Raises:
        QueryRejected: when the query is not well formed
    """
    if not isinstance(raw, dict):
        raise QueryRejected("bad_shape", "a query must be an object")
    unknown = sorted(set(raw) - set(_QUERY_FIELDS))
    if unknown:
        raise QueryRejected("bad_shape", f"a query has no field {', '.join(map(str, unknown))}")
    # tables
    table_names = _list(raw.get("tables"), "tables")
    if not table_names:
        raise QueryRejected("bad_shape", "tables names no table")
    tables: list[AllowedTable] = []
    for name in table_names:
        table = get_allowed_table(name) if isinstance(name, str) else None
        if table is None:
            raise QueryRejected("unknown_table", f"{name!r} is not a table a request may read", table=name)
        tables.append(table)
    _unique([table.name for table in tables], "tables")
    # conditions
    raw_where = _list(raw.get("where", []), "where")
    if len(raw_where) > MAX_CONDITIONS:
        raise QueryRejected("bad_shape", f"a query has at most {MAX_CONDITIONS} conditions")
    where = tuple(_parse_condition(item, position) for item in raw_where)
    # what to return
    columns = None
    if "columns" in raw:
        columns = tuple(_name(item, "a column") for item in _list(raw["columns"], "columns"))
        if not columns:
            raise QueryRejected("bad_shape", "columns names no column")
        _unique(columns, "columns")
    group_by = tuple(_parse_group_key(item) for item in _list(raw.get("group_by", []), "group_by"))
    aggregates = tuple(_parse_aggregate(item) for item in _list(raw.get("aggregates", []), "aggregates"))
    _unique([key.name for key in group_by] + [aggregate.name for aggregate in aggregates], "group_by and aggregates")
    if columns is not None and (group_by or aggregates):
        raise QueryRejected("bad_shape", "a query with group_by or aggregates returns those, so it takes no columns")
    order_by = tuple(_parse_order_key(item) for item in _list(raw.get("order_by", []), "order_by"))
    _unique([key.name for key in order_by], "order_by")
    returned: Sequence[str] | None = columns
    if group_by or aggregates:
        returned = [key.name for key in group_by] + [aggregate.name for aggregate in aggregates]
    if returned is not None:
        for key in order_by:
            if key.name not in returned:
                raise QueryRejected("bad_shape", f"order_by names {key.name}, which the query does not return")
    else:
        for key in order_by:
            _name(key.name, "an order_by entry of a query returning columns")
    # rows
    limit = raw.get("limit", MAX_ROWS)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_ROWS:
        raise QueryRejected("bad_shape", f"limit must be from 1 to {MAX_ROWS}, got {limit!r}")
    return Query(tuple(tables), where, columns, group_by, aggregates, order_by, limit)
'''[1:]

#: AtlasTaskSetupper.py 31-352 (pin s): doSetup, pasted whole.
_OWN_SETUP = r'''
class AtlasTaskSetupper(TaskSetupperBase):
    def doSetup(self, taskSpec: JediTaskSpec, datasetToRegister: list[int | Null], pandaJobs: list[JobSpec]) -> Interaction.StatusCode:
        # make logger
        tmpLog = MsgWrapper(logger, f"< jediTaskID={taskSpec.jediTaskID} >")
        tmpLog.info(f"start label={taskSpec.prodSourceLabel} taskType={taskSpec.taskType}")

        # returns
        retFatal = self.SC_FATAL
        retOK = self.SC_SUCCEEDED

        try:
            # get DDM I/F
            ddmIF = self.ddmIF.getInterface(taskSpec.vo)
            if ddmIF is None:
                # nothing below can run without one, and the AttributeError this replaces
                # reached the same return through the except at the bottom
                tmpLog.error(f"no DDM interface for vo={taskSpec.vo}")
                return retFatal
            # register datasets
            if datasetToRegister != [] or taskSpec.prodSourceLabel in ["user"]:
                # prod vs anal
                userSetup = False
                if taskSpec.prodSourceLabel in ["user"]:
                    userSetup = True
                    # collect datasetID to register datasets/containers just in case
                    for tmpPandaJob in pandaJobs:
                        if not tmpPandaJob.produceUnMerge():
                            for tmpFileSpec in tmpPandaJob.Files:
                                if tmpFileSpec.type in ["output", "log"]:
                                    if tmpFileSpec.datasetID not in datasetToRegister:
                                        datasetToRegister.append(tmpFileSpec.datasetID)
                tmpLog.info(f"datasetToRegister={str(datasetToRegister)}")
                # get site mapper
                siteMapper = self.taskBufferIF.get_site_mapper()

                # loop over all datasets
                avDatasetList = []
                cnDatasetMap = {}
                for datasetID in datasetToRegister:
                    # get output and log datasets
                    tmpLog.info(f"getting datasetSpec with datasetID={datasetID}")
                    tmpStat, datasetSpec = self.taskBufferIF.getDatasetWithID_JEDI(taskSpec.jediTaskID, datasetID)
                    if not tmpStat:
                        tmpLog.error("failed to get output and log datasets")
                        return retFatal
                    if datasetSpec.isPseudo():
                        tmpLog.info("skip pseudo dataset")
                        continue
                    # DDM backend
                    ddmBackEnd = taskSpec.getDdmBackEnd()
                    tmpLog.info(f"checking {datasetSpec.datasetName}")
                    # secondary nucleus
                    nucleusSpec = siteMapper.getNucleus(taskSpec.nucleus)
                    secNucleusSpecBase = None
                    if nucleusSpec and not taskSpec.is_intermediate_task():
                        secondaryNucleus = nucleusSpec.get_secondary_nucleus()
                        if secondaryNucleus:
                            secNucleusSpecBase = siteMapper.getNucleus(secondaryNucleus)
                    siteInNucleus = None
                    if nucleusSpec:
                        # never None: SiteMapper adds a site to every nucleus it builds
                        nucleusSiteName = nucleusSpec.getOnePandaSite()
                        if nucleusSiteName is not None:
                            siteInNucleus = siteMapper.getSite(nucleusSiteName)
                    # check if dataset and container are available in DDM
                    for targetName in [datasetSpec.datasetName, datasetSpec.containerName]:
                        if targetName is None:
                            continue
                        if targetName not in avDatasetList:
                            # set lifetime
                            if targetName.startswith("panda"):
                                if datasetSpec.type == "trn_log" and taskSpec.prodSourceLabel == "managed":
                                    lifetime = 365
                                else:
                                    lifetime = 14
                            else:
                                lifetime = None
                            # check dataset/container in DDM
                            tmpList = ddmIF.listDatasets(targetName)
                            if tmpList == []:
                                # get location
                                location = None
                                locForRule = None
                                if targetName == datasetSpec.datasetName:
                                    # dataset
                                    if datasetSpec.site in ["", None]:
                                        if DataServiceUtils.getDistributedDestination(datasetSpec.storageToken) is not None:
                                            locForRule = datasetSpec.destination
                                        elif DataServiceUtils.getDestinationSE(datasetSpec.storageToken) is not None:
                                            location = DataServiceUtils.getDestinationSE(datasetSpec.storageToken)
                                    else:
                                        tmpLog.info(f"site={datasetSpec.site} token={datasetSpec.storageToken}")
                                        location = siteMapper.getDdmEndpoint(
                                            datasetSpec.site,
                                            datasetSpec.storageToken,
                                            taskSpec.prodSourceLabel,
                                            JobUtils.translate_tasktype_to_jobtype(taskSpec.taskType),
                                        )
                                if locForRule is None:
                                    locForRule = location
                                # set metadata
                                metaData: dict[str, Any] | None
                                if taskSpec.prodSourceLabel in ["managed", "test"] and targetName == datasetSpec.datasetName:
                                    metaData = {}
                                    metaData["task_id"] = taskSpec.jediTaskID
                                    if taskSpec.campaign not in [None, ""]:
                                        metaData["campaign"] = taskSpec.campaign
                                    if datasetSpec.getTransient() is not None:
                                        metaData["transient"] = datasetSpec.getTransient()
                                else:
                                    metaData = None
                                # use secondary nucleus only for production output
                                if (
                                    secNucleusSpecBase
                                    and taskSpec.prodSourceLabel in ["managed", "test"]
                                    and targetName == datasetSpec.datasetName
                                    and datasetSpec.type == "output"
                                ):
                                    secNucleusSpec = secNucleusSpecBase
                                else:
                                    secNucleusSpec = None
                                # register dataset/container
                                tmpLog.info(f"registering {targetName} with location={location} backend={ddmBackEnd} lifetime={lifetime} meta={str(metaData)}")
                                tmpStat = ddmIF.registerNewDataset(targetName, backEnd=ddmBackEnd, location=location, lifetime=lifetime, metaData=metaData)
                                if not tmpStat:
                                    tmpLog.error(f"failed to register {targetName}")
                                    return retFatal
                                # procedures for user
                                if userSetup or DataServiceUtils.getDistributedDestination(datasetSpec.storageToken) is not None or secNucleusSpec:
                                    # register location
                                    tmpToRegister = False
                                    if taskSpec.workingGroup:
                                        userName: str | None = taskSpec.workingGroup
                                    else:
                                        userName = taskSpec.userName
                                    if userSetup and targetName == datasetSpec.datasetName and datasetSpec.site not in ["", None]:
                                        grouping = None
                                        tmpToRegister = True
                                    elif DataServiceUtils.getDistributedDestination(datasetSpec.storageToken) is not None:
                                        userName = None
                                        grouping = "NONE"
                                        tmpToRegister = True
                                    elif secNucleusSpec:
                                        # never None: SiteMapper adds a site to every nucleus it builds
                                        secNucleusSiteName = secNucleusSpec.getOnePandaSite()
                                        if secNucleusSiteName is None:
                                            tmpLog.error(f"secondary nucleus={secNucleusSpec.name} has no site")
                                            return retFatal
                                        userName = None
                                        grouping = None
                                        tmpToRegister = True
                                        locForRule = siteMapper.getDdmEndpoint(
                                            secNucleusSiteName,
                                            datasetSpec.storageToken,
                                            taskSpec.prodSourceLabel,
                                            JobUtils.translate_tasktype_to_jobtype(taskSpec.taskType),
                                        )

                                    if tmpToRegister:
                                        activity = DataServiceUtils.getActivityForOut(taskSpec.prodSourceLabel)
                                        tmpLog.info(
                                            "registering location={} lifetime={} days activity={} grouping={} owner={}".format(
                                                locForRule, lifetime, activity, grouping, userName
                                            )
                                        )
                                        tmpStat = ddmIF.registerDatasetLocation(
                                            targetName, locForRule, owner=userName, lifetime=lifetime, backEnd=ddmBackEnd, activity=activity, grouping=grouping
                                        )
                                        if not tmpStat:
                                            tmpLog.error(f"failed to register location {locForRule} for {targetName}")
                                            return retFatal
                                        # double copy
                                        if userSetup and datasetSpec.type == "output":
                                            if datasetSpec.destination != datasetSpec.site:
                                                tmpLog.info(f"skip making double copy as destination={datasetSpec.destination} is not site={datasetSpec.site}")
                                            else:
                                                second_copy = True
                                                try:
                                                    if taskSpec.site:
                                                        panda_site = siteMapper.getSite(taskSpec.site)
                                                        if panda_site.catchall and "skip_2nd_copy" in panda_site.catchall:
                                                            tmpLog.info(f"skip making double copy as specified in {panda_site} catchall")
                                                            second_copy = False
                                                except Exception:
                                                    second_copy = True

                                                if second_copy:
                                                    locForDouble = f"(type=SCRATCHDISK)\\notforextracopy=True\\{locForRule}"
                                                    tmpMsg = "registering double copy "
                                                    tmpMsg += f'location="{locForDouble}" lifetime={lifetime}days activity={activity} for dataset={targetName}'
                                                    tmpLog.info(tmpMsg)
                                                    tmpStat = ddmIF.registerDatasetLocation(
                                                        targetName,
                                                        locForDouble,
                                                        copies=1,
                                                        owner=None,
                                                        lifetime=lifetime,
                                                        activity=activity,
                                                        grouping="NONE",
                                                        weight="freespace",
                                                        ignore_availability=False,
                                                    )
                                                    if not tmpStat:
                                                        tmpLog.error(f"failed to register double copy location {locForDouble} for {targetName}")
                                                        return retFatal
                                    # container-level rules for user
                                    if userSetup and datasetSpec.type == "output" and targetName == datasetSpec.containerName:
                                        # rule to keep the outputs where they are produced
                                        container_location = "type=SCRATCHDISK"
                                        tmpLog.info(f"registering container-level rule for {targetName}")
                                        tmpStat = ddmIF.registerDatasetLocation(
                                            targetName,
                                            container_location,
                                            owner=userName,
                                            lifetime=self.user_container_lifetime,
                                            backEnd=ddmBackEnd,
                                            activity=activity,
                                            grouping="DATASET",
                                        )
                                        if not tmpStat:
                                            tmpLog.error(f"failed to register location {container_location} for container {targetName}")
                                            return retFatal
                                        # rule with 2 copies and no grouping
                                        container_location = "(type=SCRATCHDISK)\\notforextracopy=True"
                                        tmpLog.info(f"registering container-level 2nd copy rule for {targetName}")
                                        tmpStat = ddmIF.registerDatasetLocation(
                                            targetName,
                                            container_location,
                                            copies=1,
                                            owner=None,
                                            lifetime=self.user_container_lifetime,
                                            activity=activity,
                                            grouping="NONE",
                                            weight="freespace",
                                            ignore_availability=False,
                                        )
                                        if not tmpStat:
                                            tmpLog.error(f"failed to register 2nd copy location {container_location} for container {targetName}")
                                            return retFatal
                                avDatasetList.append(targetName)
                            elif taskSpec.toMoveDatasets() and DataServiceUtils.getDistributedDestination(datasetSpec.storageToken) is None:
                                # the nucleus picked at brokerage can have dropped out of SiteMapper since
                                if siteInNucleus is None:
                                    tmpLog.error(f"cannot move {targetName} since nucleus={taskSpec.nucleus} is unknown")
                                    return retFatal
                                # get location
                                location = siteMapper.getDdmEndpoint(
                                    siteInNucleus.sitename,
                                    datasetSpec.storageToken,
                                    taskSpec.prodSourceLabel,
                                    JobUtils.translate_tasktype_to_jobtype(taskSpec.taskType),
                                )
                                # move replication rule
                                tmpLog.info(f"{targetName} already registered, but will be moved to {location}")
                                tmpStat = ddmIF.move_replication_rules(datasetSpec.datasetName, location)
                                if not tmpStat:
                                    tmpLog.error("failed to move replication rule")
                                    return retFatal
                            else:
                                tmpLog.info(f"{targetName} already registered")
                    # check if dataset is in the container
                    if datasetSpec.containerName is not None and datasetSpec.containerName != datasetSpec.datasetName:
                        # get list of constituent datasets in the container
                        if datasetSpec.containerName not in cnDatasetMap:
                            cnDatasetMap[datasetSpec.containerName] = ddmIF.listDatasetsInContainer(datasetSpec.containerName)
                        # add dataset
                        if datasetSpec.datasetName not in cnDatasetMap[datasetSpec.containerName]:
                            tmpLog.info(f"adding {datasetSpec.datasetName} to {datasetSpec.containerName}")
                            tmpStat = ddmIF.addDatasetsToContainer(datasetSpec.containerName, [datasetSpec.datasetName], backEnd=ddmBackEnd)
                            if not tmpStat:
                                tmpLog.error(f"failed to add {datasetSpec.datasetName} to {datasetSpec.containerName}")
                                return retFatal
                            cnDatasetMap[datasetSpec.containerName].append(datasetSpec.datasetName)
                        else:
                            tmpLog.info(f"{datasetSpec.datasetName} already in {datasetSpec.containerName}")
                    # update dataset
                    datasetSpec.status = "registered"
                    self.taskBufferIF.updateDataset_JEDI(datasetSpec, {"jediTaskID": taskSpec.jediTaskID, "datasetID": datasetID})
            # register ES datasets
            if taskSpec.registerEsFiles():
                targetName = EventServiceUtils.getEsDatasetName(taskSpec.jediTaskID)
                location = None
                metaData = {}
                metaData["task_id"] = taskSpec.jediTaskID
                metaData["hidden"] = True
                tmpLog.info(f"registering ES dataset {targetName} with location={location} meta={str(metaData)}")
                tmpStat = ddmIF.registerNewDataset(targetName, location=location, metaData=metaData, resurrect=True)
                if not tmpStat:
                    tmpLog.error(f"failed to register ES dataset {targetName}")
                    return retFatal
                # register rule
                location = "type=DATADISK"
                activity = DataServiceUtils.getActivityForOut(taskSpec.prodSourceLabel)
                grouping = "NONE"
                tmpLog.info(f"registering location={location} activity={activity} grouping={grouping}")
                tmpStat = ddmIF.registerDatasetLocation(targetName, location, activity=activity, grouping=grouping)
                if not tmpStat:
                    tmpLog.error(f"failed to register location {location} with {activity} for {targetName}")
                    return retFatal
            # open datasets
            if taskSpec.prodSourceLabel in ["managed", "test"]:
                # get the list of output/log datasets
                outDatasetList = []
                for tmpPandaJob in pandaJobs:
                    for tmpFileSpec in tmpPandaJob.Files:
                        if tmpFileSpec.type in ["output", "log"]:
                            if tmpFileSpec.destinationDBlock not in outDatasetList:
                                outDatasetList.append(tmpFileSpec.destinationDBlock)
                # open datasets
                for outDataset in outDatasetList:
                    tmpLog.info(f"open {outDataset}")
                    ddmIF.openDataset(outDataset)
                    # unset lifetime
                    ddmIF.setDatasetMetadata(outDataset, "lifetime", None)
            # return
            tmpLog.info("done")
            return retOK
        except Exception as e:
            tmpLog.error(f"doSetup failed with {str(e)}")
            tb = traceback.format_exc()
            taskSpec.setErrDiag(tmpLog.uploadLog(taskSpec.jediTaskID))
            tmpLog.error(tb)
            return retFatal
'''[1:]

#: AtlasQueueFillerWatchDog.py 619-763 (pin s): undo_preassign, pasted whole, below the module's ``DRY_RUN = False``.
_OWN_UNDO = r'''
DRY_RUN = False


class AtlasQueueFillerWatchDog(WatchDogBase):
    def undo_preassign(self) -> None:
        tmp_log = MsgWrapper(logger, "undo_preassign")
        # refresh
        self.refresh()
        # busy sites
        busy_sites_dict = self.get_busy_sites()
        # loop to undo preassigning
        for prod_source_label in self.prodSourceLabelList:
            # parameter from GDP config
            max_preassigned_tasks = self.taskBufferIF.getConfigValue("queue_filler", f"MAX_PREASSIGNED_TASKS_{prod_source_label}", "jedi", self.vo)
            if max_preassigned_tasks is None:
                max_preassigned_tasks = 3
            min_files_ready = self.taskBufferIF.getConfigValue("queue_filler", f"MIN_FILES_READY_{prod_source_label}", "jedi", self.vo)
            if min_files_ready is None:
                min_files_ready = 50
            min_files_remaining = self.taskBufferIF.getConfigValue("queue_filler", f"MIN_FILES_REMAINING_{prod_source_label}", "jedi", self.vo)
            if min_files_remaining is None:
                min_files_remaining = 100
            # clean up outdated blacklist
            blacklist_duration_hours = 12
            blacklisted_tasks_map_orig = self._get_from_bt_cache()
            blacklisted_tasks_map = copy.deepcopy(blacklisted_tasks_map_orig)
            now_time = naive_utcnow()
            min_allowed_time = now_time - datetime.timedelta(hours=blacklist_duration_hours)
            min_allowed_ts = int(min_allowed_time.timestamp())
            for ts_str in blacklisted_tasks_map_orig:
                ts = int(ts_str)
                if ts < min_allowed_ts:
                    del blacklisted_tasks_map[ts_str]
            self._update_to_bt_cache(blacklisted_tasks_map)
            n_bt_old = sum([len(bt_list) for bt_list in blacklisted_tasks_map_orig.values()])
            n_bt = sum([len(bt_list) for bt_list in blacklisted_tasks_map.values()])
            tmp_log.debug(f"done cleanup blacklist; before {n_bt_old} , now {n_bt} tasks in blacklist")
            # get a copy of preassigned_tasks_map from cache
            preassigned_tasks_map_orig = self._get_from_pt_cache()
            preassigned_tasks_map = copy.deepcopy(preassigned_tasks_map_orig)
            # clean up task_orig_attr_map in cache
            task_orig_attr_map_orig = self._get_from_attr_cache()
            task_orig_attr_map = copy.deepcopy(task_orig_attr_map_orig)
            all_preassigned_taskids = set()
            for taskid_list in preassigned_tasks_map_orig.values():
                all_preassigned_taskids |= set(taskid_list)
            for taskid_str in task_orig_attr_map_orig:
                taskid = int(taskid_str)
                if taskid not in all_preassigned_taskids:
                    del task_orig_attr_map[taskid_str]
            self._update_to_attr_cache(task_orig_attr_map)
            # loop on preassigned tasks in cache
            for key_name in preassigned_tasks_map_orig:
                # parse key name = site + resource_type
                site, resource_type = key_name.split("|")
                # preassigned tasks in cache
                preassigned_tasks_cached = preassigned_tasks_map.get(key_name, [])
                # force_undo=True for all tasks in busy sites, and force_undo=False for tasks not in status to generate jobs
                force_undo = False
                if site in busy_sites_dict or len(preassigned_tasks_cached) > max_preassigned_tasks:
                    force_undo = True
                reason_str = (
                    "site busy or offline or with too many preassigned tasks" if force_undo else "task paused/terminated or without enough files to process"
                )
                # parameters for undo, kinda ugly
                params_map = {
                    ":min_files_ready": min_files_ready,
                    ":min_files_remaining": min_files_remaining,
                }
                # undo preassign
                had_undo = False
                updated_tasks = []
                if DRY_RUN:
                    if force_undo:
                        updated_tasks = list(preassigned_tasks_cached)
                        n_tasks = len(updated_tasks)
                    else:
                        preassigned_tasks_list = []
                        preassigned_tasks_params_map = {}
                        for j, taskid in enumerate(preassigned_tasks_cached):
                            pt_param = f":pt_{j + 1}"
                            preassigned_tasks_list.append(pt_param)
                            preassigned_tasks_params_map[pt_param] = taskid
                        if not preassigned_tasks_list:
                            continue
                        preassigned_tasks_params_str = ",".join(preassigned_tasks_list)
                        dry_sql_query = (
                            "SELECT t.jediTaskID "
                            "FROM {jedi_schema}.JEDI_Tasks t "
                            "WHERE t.jediTaskID IN ({preassigned_tasks_params_str}) "
                            "AND t.site IS NOT NULL "
                            "AND NOT ( "
                            "t.status IN ('ready','running') "
                            "AND EXISTS ( "
                            "SELECT d.datasetID FROM {jedi_schema}.JEDI_Datasets d "
                            "WHERE t.jediTaskID=d.jediTaskID AND d.type='input' "
                            "AND d.nFilesToBeUsed-d.nFilesUsed>=:min_files_ready AND d.nFiles-d.nFilesUsed>=:min_files_remaining "
                            ") "
                            ") "
                        ).format(jedi_schema=jedi_config.db.schemaJEDI, preassigned_tasks_params_str=preassigned_tasks_params_str)
                        res = self.taskBufferIF.querySQL(dry_sql_query, preassigned_tasks_params_map)
                        n_tasks = 0 if res is None else len(res)
                        if n_tasks > 0:
                            updated_tasks = [x[0] for x in res]
                    # tmp_log.debug('[dry run] {} {} force={}'.format(key_name, str(updated_tasks), force_undo))
                    had_undo = True
                    if n_tasks > 0:
                        tmp_log.debug(f"[dry run] {key_name:<64} {n_tasks:>3} preassigned tasks would be undone ({reason_str}) ")
                else:
                    updated_tasks = self.taskBufferIF.undoPreassignedTasks_JEDI(
                        preassigned_tasks_cached, task_orig_attr_map=task_orig_attr_map, params_map=params_map, force=force_undo
                    )
                    if updated_tasks is None:
                        # dbproxy method failed
                        tmp_log.error(f"{key_name:<64} failed to undo preassigned tasks (force={force_undo})")
                    else:
                        had_undo = True
                        n_tasks = len(updated_tasks)
                        if n_tasks > 0:
                            tmp_log.info(f"{key_name:<64} {str(n_tasks):>3} preassigned tasks undone ({reason_str}) : {updated_tasks} ")
                            # Kibana log
                            for taskid in updated_tasks:
                                tmp_log.debug(
                                    f"#ATM #KV jediTaskID={taskid} action=undo_preassign site={site} rtype={resource_type} un-preassigned since {reason_str}"
                                )
                # update preassigned_tasks_map into cache
                if had_undo:
                    if force_undo:
                        del preassigned_tasks_map[key_name]
                    else:
                        tmp_tasks_set = set(preassigned_tasks_cached) - set(updated_tasks)
                        if not tmp_tasks_set:
                            del preassigned_tasks_map[key_name]
                        else:
                            preassigned_tasks_map[key_name] = list(tmp_tasks_set)
                    self._update_to_pt_cache(preassigned_tasks_map)
                # update blacklisted_tasks_map into cache
                if had_undo and not force_undo:
                    blacklisted_tasks_map_orig = self._get_from_bt_cache()
                    blacklisted_tasks_map = copy.deepcopy(blacklisted_tasks_map_orig)
                    now_time = naive_utcnow()
                    now_rounded_ts = int(now_time.replace(minute=0, second=0, microsecond=0).timestamp())
                    ts_str = str(now_rounded_ts)
                    if ts_str in blacklisted_tasks_map_orig:
                        tmp_bt_list = blacklisted_tasks_map[ts_str]
                        blacklisted_tasks_map[ts_str] = list(set(tmp_bt_list) | set(updated_tasks))
                    else:
                        blacklisted_tasks_map[ts_str] = list(updated_tasks)
                    self._update_to_bt_cache(blacklisted_tasks_map)
'''[1:]


def _own_read(tmp_path, rel, source, function, text, name):
    """The ways the reader gives *name*, read on the first line of *function* in *source* holding *text*: each
    ``(kind, name, line)``, stops ``(stop, what, at)``; and the lines of *source* by text, for the asserts."""
    from bamboo.codemap import pathcond

    reader, calls, trees, stack = _packed_reader(tmp_path, {rel: source})
    try:
        tree = trees[rel]
        attach_parents(tree)
        func = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function
        )
        lines = source.splitlines()
        line = next(
            number
            for number, one in enumerate(lines, 1)
            if text in one and func.lineno <= number <= (func.end_lineno or number)
        )
        node = next(
            one
            for one in ast.walk(func)
            if isinstance(one, ast.Name) and one.id == name and one.lineno == line and isinstance(one.ctx, ast.Load)
        )
        statement = next(one for one in [node, *pathcond.ancestors(node)] if isinstance(one, ast.stmt))
        ways = reader.read(node, statement, rel, func)
    finally:
        for one in reversed(stack):
            one.__exit__(None, None, None)
    return [
        (one.stop, one.what, one.at) if one.kind == "stop" else (one.kind, one.name, one.line) for one in ways
    ], lines


def _line_of(lines, text, start=1):
    return next(number for number, one in enumerate(lines, 1) if number >= start and text in one)


def test_a_none_return_a_name_s_own_test_rules_out_is_left_out(tmp_path):
    """DataCarousel 1117 (pin s, pasted whole): ``rse_set &= active_source_rses_set`` under ``if
    active_source_rses_set is not None:`` does not hold _get_active_source_rses's ``return None``, its handler's; the
    set it makes and returns stays."""
    ways, lines = _own_read(
        tmp_path, "pandaserver/taskbuffer/DataCarousel.py", _OWN_DC, "_get_source_type_of_dataset",
        "rse_set &= active_source_rses_set", "active_source_rses_set",
    )
    returned_none = _line_of(lines, "return None", _line_of(lines, "def _get_active_source_rses"))

    assert ("constant", "None", returned_none) not in ways
    assert ("call", "set", _line_of(lines, "active_source_rses_set = set()")) in ways


def test_a_test_on_one_arm_leaves_the_other_arm_s_constant(tmp_path):
    """request_shape.py's parse_query (pin s, pasted whole): ``columns = None``, then ``if "columns" in raw:`` binds a
    tuple and, on that arm alone, raises where it is empty.  ``returned = columns`` still holds the None: the test is
    the arm's own binding's.  Read under ``if returned is not None:``, the None is left out."""
    rel = "pandaserver/asyncprocess/db_read/request_shape.py"
    held, lines = _own_read(
        tmp_path, rel, _OWN_QUERY, "parse_query", "returned: Sequence[str] | None = columns", "columns"
    )
    ruled, _lines = _own_read(
        tmp_path / "second", rel, _OWN_QUERY, "parse_query", "if key.name not in returned:", "returned"
    )
    none = ("constant", "None", _line_of(lines, "columns = None"))

    made = ("call", "_name", _line_of(lines, 'columns = tuple(_name(item, "a column")'))
    assert none in held and made in held
    assert none not in ruled and made in ruled


def test_merged_constants_are_said_at_the_one_the_tests_leave(tmp_path):
    """AtlasTaskSetupper.doSetup (pin s, pasted whole): ``secNucleusSpec = secNucleusSpecBase`` under ``if
    secNucleusSpecBase and ...`` does not hold ``secNucleusSpecBase = None``; at ``elif secNucleusSpec:`` the None
    left is the ``else``'s ``secNucleusSpec = None`` alone -- the record's merged None said at that line, not at the
    base's."""
    ways, lines = _own_read(
        tmp_path, "pandajedi/jedisetup/AtlasTaskSetupper.py", _OWN_SETUP, "doSetup", "elif secNucleusSpec:",
        "secNucleusSpec",
    )

    assert {line for kind, name, line in ways if kind == "constant" and name == "None"} == {
        _line_of(lines, "secNucleusSpec = None")
    }


def test_a_read_no_run_reaches_keeps_its_constants(tmp_path):
    """AtlasQueueFillerWatchDog.undo_preassign (pin s, pasted whole): ``if force_undo:`` sits under ``if DRY_RUN:``,
    and the module binds ``DRY_RUN = False``.  No run reaches the read, which no test of force_undo's says: both its
    constants stay."""
    ways, lines = _own_read(
        tmp_path, "pandajedi/jedidog/AtlasQueueFillerWatchDog.py", _OWN_UNDO, "undo_preassign", "if force_undo:",
        "force_undo",
    )

    assert ("constant", "False", _line_of(lines, "force_undo = False")) in ways
    assert ("constant", "True", _line_of(lines, "force_undo = True")) in ways


def test_a_read_its_own_tests_leave_no_value_is_a_stop(tmp_path):
    """Every way of a read its own tests rule out: a stop ``ruled_out`` with the tests' lines, not no way."""
    import textwrap

    rel = "pandaserver/taskbuffer/never.py"
    source = textwrap.dedent(
        """\
        def use(value):
            return value


        def main():
            spec = None
            if spec is not None:
                use(spec)
        """
    )
    ways, lines = _own_read(tmp_path, rel, source, "main", "use(spec)", "spec")

    assert ways == [("ruled_out", str(_line_of(lines, "if spec is not None:")), f"{rel}:{_line_of(lines, 'use(spec)')}")]


def test_a_binding_whose_constant_the_test_rules_out_is_no_stop_where_another_binding_reaches(tmp_path):
    """setupper_atlas_plugin 171's shape: ``i_bunch = 0`` and the loop's ``i_bunch += 1`` reach ``if i_bunch != 0:``.
    The first binding's 0 is left out; the read is not one its tests leave no value -- the other binding's way
    stays, and no stop is said."""
    import textwrap

    rel = "pandaserver/dataservice/bunches.py"
    source = textwrap.dedent(
        """\
        def use(value):
            return value


        def main(jobs):
            i_bunch = 0
            for job in jobs:
                i_bunch += 1
            if i_bunch != 0:
                use(i_bunch)
        """
    )
    ways, lines = _own_read(tmp_path, rel, source, "main", "use(i_bunch)", "i_bunch")

    assert ways
    assert not [one for one in ways if one[0] == "ruled_out"]


#: ContentsFeeder.py (pin s): its imports, the logger, and ContentsFeederThread.feed_contents_to_tasks (142-791) with
#: updateDatasetStatus, pasted whole.
_AA2_FEEDER = r'''
import math
import os
import re
import socket
import time
import traceback
import uuid
from multiprocessing.connection import Connection
from typing import TYPE_CHECKING, Any

from pandajedi.jediconfig import jedi_config
from pandajedi.jedicore import Interaction
from pandajedi.jedicore.MsgWrapper import MsgWrapper
from pandajedi.jedicore.ScoutUtils import get_num_scout_chunks_for_dataset
from pandajedi.jedicore.ThreadUtils import ListWithLock, ThreadPool, WorkerThread
from pandajedi.jedirefine import RefinerUtils
from pandaserver.taskbuffer.JediDatasetSpec import JediDatasetSpec
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec

from .JediKnight import JediKnight

logger = PandaLogger().getLogger(__name__.split(".")[-1])


class ContentsFeederThread(WorkerThread):
    def feed_contents_to_tasks(self, task_ds_list: list[tuple[int, list[JediDatasetSpec]]], real_run: bool = True) -> None:
        # max number of file records per dataset
        maxFileRecords = 200000
        # loop over all tasks
        for jediTaskID, dsList in task_ds_list:
            allUpdated = True
            taskBroken = False
            taskOnHold = False
            runningTask = False
            taskToFinish = False
            missingMap = {}
            datasetsIdxConsistency = []

            # get task
            tmpStat, taskSpec = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID, False, real_run, self.pid, 10)
            if not tmpStat or taskSpec is None:
                self.logger.debug(f"failed to get taskSpec for jediTaskID={jediTaskID}")
                continue
            # get constituent datasets grouped by their master input datasetID
            # keyed by the master input dataset's datasetID, holding (datasetID, name)
            constituent_by_master: dict[int, list[tuple[int, str]]] = {}
            _, c_datasets = self.taskBufferIF.getDatasetsWithJediTaskID_JEDI(jediTaskID, [JediDatasetSpec.get_constituent_input_type()])
            if c_datasets:
                for c_ds in c_datasets:
                    constituent_by_master.setdefault(c_ds.masterID, []).append((c_ds.datasetID, c_ds.datasetName))  # type: ignore[arg-type]

            # make logger
            try:
                gshare = "_".join(taskSpec.gshare.split(" "))  # type: ignore[union-attr]
            except Exception:
                gshare = "Undefined"
            tmpLog = MsgWrapper(self.logger, f"<jediTaskID={jediTaskID} gshare={gshare}>")

            try:
                # get task parameters
                taskParam = self.taskBufferIF.getTaskParamsWithID_JEDI(jediTaskID)
                taskParamMap = RefinerUtils.decodeJSON(taskParam)  # type: ignore[arg-type]
            except Exception as e:
                tmpLog.error(f"task param conversion from json failed with {str(e)}")
                # unlock
                tmpStat = self.taskBufferIF.unlockSingleTask_JEDI(jediTaskID, self.pid)
                tmpLog.debug(f"unlocked with {tmpStat}")
                continue
            # renaming of parameters
            if "nEventsPerInputFile" in taskParamMap:
                taskParamMap["nEventsPerFile"] = taskParamMap["nEventsPerInputFile"]
            # the number of files per job
            nFilesPerJob = taskSpec.getNumFilesPerJob()
            # the number of chunks used by scout, shared by all master input datasets
            nChunksForScoutTotal = 10
            nChunksForScout = nChunksForScoutTotal

            # skip files used by another task
            if "skipFilesUsedBy" in taskParamMap:
                skipFilesUsedBy = taskParamMap["skipFilesUsedBy"]
            else:
                skipFilesUsedBy = None
            # check no wait
            noWaitParent = False
            parentOutDatasets = set()
            if taskSpec.noWaitParent() and taskSpec.parent_tid not in [None, taskSpec.jediTaskID]:
                tmpStat = self.taskBufferIF.checkParentTask_JEDI(taskSpec.parent_tid, taskSpec.jediTaskID)
                if tmpStat is None or tmpStat == "running":
                    noWaitParent = True
                    # get output datasets from parent task
                    tmpParentStat, tmpParentOutDatasets = self.taskBufferIF.getDatasetsWithJediTaskID_JEDI(taskSpec.parent_tid, ["output", "log"])
                    # collect dataset names
                    for tmpParentOutDataset in tmpParentOutDatasets:  # type: ignore[union-attr]
                        parentOutDatasets.add(tmpParentOutDataset.datasetName)
                        if tmpParentOutDataset.containerName:
                            if tmpParentOutDataset.containerName.endswith("/"):
                                parentOutDatasets.add(tmpParentOutDataset.containerName)
                                parentOutDatasets.add(tmpParentOutDataset.containerName[:-1])
                            else:
                                parentOutDatasets.add(tmpParentOutDataset.containerName)
                                parentOutDatasets.add(tmpParentOutDataset.containerName + "/")
            # loop over all datasets
            nFilesMaster = 0
            nFilesMasterReady = 0
            checkedMaster = False
            setFrozenTime = True
            master_offset = None
            master_is_open = False
            # the DDM plugin for the task's VO, None when the configuration has none for it
            ddmIF = None if taskBroken else self.ddmIF.getInterface(taskSpec.vo, taskSpec.cloud)
            if ddmIF is None and not taskBroken:
                # not a fault of the task, so the same answer the metadata and file lookups
                # below give for a DDM problem that may yet clear: hold it, and say what was
                # missing instead of raising AttributeError from somewhere inside the loop
                tmp_err_str = f"no DDM interface for vo={taskSpec.vo} cloud={taskSpec.cloud}"
                tmpLog.error(tmp_err_str)
                taskSpec.setErrDiag(tmp_err_str)
                taskOnHold = True
            if ddmIF is not None:
                origNumFiles = None
                if "nFiles" in taskParamMap:
                    origNumFiles = taskParamMap["nFiles"]
                # containerName is NULL for a dataset that is not in a container, and the
                # only reader below splits it, so those entries have nothing to offer
                id_to_container = {ds.datasetID: ds.containerName for ds in dsList if ds.containerName is not None}
                skip_secondaries = False
                # the number of master input datasets to which scout chunks are distributed
                num_remaining_scout_datasets = len(
                    [
                        tmpDatasetSpec
                        for tmpDatasetSpec in dsList
                        if tmpDatasetSpec.isMaster() and taskSpec.useScout() and (tmpDatasetSpec.status != "toupdate" or not taskSpec.isPostScout())
                    ]
                )
                for datasetSpec in dsList:
                    tmpLog.debug(f"start loop for {datasetSpec.datasetName}(id={datasetSpec.datasetID})")
                    if datasetSpec.datasetName is None or datasetSpec.datasetID is None:
                        # both are NOT NULL in the schema, so a spec read from the DB
                        # carries them; one that does not cannot be looked up at all
                        tmpLog.error("skip a dataset that has no name or no datasetID")
                        allUpdated = False
                        continue
                    if skip_secondaries and not datasetSpec.isMaster():
                        tmpLog.debug(f"skip {datasetSpec.datasetName} since it is secondary")
                        continue
                    # index consistency
                    if datasetSpec.indexConsistent():
                        datasetsIdxConsistency.append(datasetSpec.datasetID)
                    # prestaging
                    if taskSpec.inputPreStaging() and (datasetSpec.isMaster() or datasetSpec.isSeqNumber()):
                        if datasetSpec.is_no_staging():
                            inputPreStaging = False
                        elif (
                            (nStaging := self.taskBufferIF.getNumStagingFiles_JEDI(taskSpec.jediTaskID)) is not None  # type: ignore[arg-type]
                            and nStaging == 0
                            and (datasetSpec.nFiles or 0) > 0
                        ):
                            inputPreStaging = False
                        else:
                            inputPreStaging = True
                    else:
                        inputPreStaging = False
                    # get dataset metadata
                    tmpLog.debug("get metadata")
                    stateUpdateTime = naive_utcnow()
                    try:
                        if not datasetSpec.isPseudo():
                            tmpMetadata = ddmIF.getDatasetMetaData(datasetSpec.datasetName, ignore_missing=True)
                        else:
                            # dummy metadata for pseudo dataset
                            tmpMetadata = {"state": "closed"}
                        # check if master is open
                        if datasetSpec.isMaster() and tmpMetadata["state"] == "open":
                            master_is_open = True
                        # set mutable when the dataset is open and parent is running or task is configured to run until the dataset is closed
                        if (noWaitParent or taskSpec.runUntilClosed() or inputPreStaging) and (
                            tmpMetadata["state"] == "open"
                            or datasetSpec.datasetName in parentOutDatasets
                            or datasetSpec.datasetName.split(":")[-1] in parentOutDatasets
                            or inputPreStaging
                        ):
                            # dummy metadata when parent is running
                            tmpMetadata = {"state": "mutable"}
                        # set mutable when workflow holdup is set
                        if taskSpec.is_workflow_holdup():
                            tmpMetadata = {"state": "mutable"}
                    except Exception as e:
                        tmpLog.error(f"{self.__class__.__name__} failed to get metadata to {type(e).__name__}:{e}")
                        if type(e) == Interaction.JEDIFatalError:
                            # fatal error
                            datasetStatus = "broken"
                            taskBroken = True
                            # update dataset status
                            self.updateDatasetStatus(datasetSpec, datasetStatus, tmpLog)
                        else:
                            if not taskSpec.ignoreMissingInDS():
                                # temporary error
                                taskOnHold = True
                            else:
                                # ignore missing
                                datasetStatus = "failed"
                                # update dataset status
                                self.updateDatasetStatus(datasetSpec, datasetStatus, tmpLog)
                        taskSpec.setErrDiag(f"failed to get metadata for {datasetSpec.datasetName}")
                        if not taskSpec.ignoreMissingInDS():
                            allUpdated = False
                    else:
                        # to skip missing dataset
                        if tmpMetadata["state"] == "missing":
                            # ignore missing
                            datasetStatus = "finished"
                            # update dataset status
                            self.updateDatasetStatus(datasetSpec, datasetStatus, tmpLog, "closed")
                            tmpLog.debug(f"disabled missing {datasetSpec.datasetName}")
                            continue
                        # get file list specified in task parameters
                        if taskSpec.is_work_segmented() and not datasetSpec.isPseudo() and not datasetSpec.isMaster():
                            fileList: list[str] = []
                            includePatt: list[str] = []
                            excludePatt: list[str] = []
                            try:
                                segment_id = int(id_to_container[datasetSpec.masterID].split("/")[-1])
                                for item in taskParamMap["segmentSpecs"]:
                                    if item["id"] == segment_id:
                                        if "files" in item:
                                            fileList = item["files"]
                                        elif "datasets" in item:
                                            for tmpDatasetName in item["datasets"]:
                                                tmpRet = ddmIF.getFilesInDataset(tmpDatasetName)
                                                fileList += [tmpAttr["lfn"] for tmpAttr in tmpRet.values()]
                            except Exception:
                                pass
                        else:
                            fileList, includePatt, excludePatt = RefinerUtils.extractFileList(taskParamMap, datasetSpec.datasetName)
                        # get the number of events in metadata
                        if "getNumEventsInMetadata" in taskParamMap:
                            getNumEvents = True
                        else:
                            getNumEvents = False
                        # get file list from DDM
                        tmpLog.debug("get files")
                        try:
                            skipDuplicate = not datasetSpec.useDuplicatedFiles()
                            if not datasetSpec.isPseudo():
                                if fileList != [] and "useInFilesInContainer" in taskParamMap and datasetSpec.containerName not in ["", None]:
                                    # read files from container if file list is specified in task parameters
                                    tmpDatasetName = datasetSpec.containerName
                                else:
                                    tmpDatasetName = datasetSpec.datasetName
                                # use long format for LB
                                longFormat = False
                                if taskSpec.respectLumiblock() or taskSpec.orderByLB():
                                    longFormat = True
                                tmpRet = ddmIF.getFilesInDataset(tmpDatasetName, getNumEvents=getNumEvents, skipDuplicate=skipDuplicate, longFormat=longFormat)
                                tmpLog.debug(f"got {len(tmpRet)} files in {tmpDatasetName}")
                            else:
                                if datasetSpec.isSeqNumber():
                                    # make dummy files for seq_number
                                    num_records = datasetSpec.getNumRecords()
                                    if num_records is not None:
                                        nPFN = num_records
                                    elif origNumFiles is not None:
                                        nPFN = origNumFiles
                                        if "nEventsPerFile" in taskParamMap and taskSpec.get_min_granularity():
                                            nPFN = nPFN * taskParamMap["nEventsPerFile"] // taskSpec.get_min_granularity()
                                        elif (
                                            "nEventsPerJob" in taskParamMap
                                            and "nEventsPerFile" in taskParamMap
                                            and taskParamMap["nEventsPerFile"] > taskParamMap["nEventsPerJob"]
                                        ):
                                            nPFN = nPFN * math.ceil(taskParamMap["nEventsPerFile"] / taskParamMap["nEventsPerJob"])
                                        elif "nEventsPerJob" in taskParamMap and "nEventsPerFile" not in taskParamMap:
                                            max_events_in_file = self.taskBufferIF.get_max_events_in_dataset(jediTaskID, datasetSpec.masterID)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                                            if max_events_in_file and max_events_in_file > taskParamMap["nEventsPerJob"]:
                                                nPFN = nPFN * math.ceil(max_events_in_file / taskParamMap["nEventsPerJob"])
                                    elif "nEvents" in taskParamMap and "nEventsPerJob" in taskParamMap:
                                        nPFN = math.ceil(taskParamMap["nEvents"] / taskParamMap["nEventsPerJob"])
                                    elif "nEvents" in taskParamMap and "nEventsPerFile" in taskParamMap and taskSpec.getNumFilesPerJob() is not None:
                                        nPFN = math.ceil(taskParamMap["nEvents"] / taskParamMap["nEventsPerFile"] / taskSpec.getNumFilesPerJob())
                                    else:
                                        # the default number of records for seq_number
                                        seqDefNumRecords = 10000
                                        # get nFiles of the master
                                        tmpMasterAtt = self.taskBufferIF.getDatasetAttributes_JEDI(datasetSpec.jediTaskID, datasetSpec.masterID, ["nFiles"])  # type: ignore[arg-type]  # the id is a column, which is declared optional
                                        # use nFiles of the master as the number of records if it is larger than the default
                                        if "nFiles" in tmpMasterAtt and tmpMasterAtt["nFiles"] > seqDefNumRecords:
                                            nPFN = tmpMasterAtt["nFiles"]
                                        else:
                                            nPFN = seqDefNumRecords
                                        # check usedBy
                                        if skipFilesUsedBy is not None:
                                            for tmpJediTaskID in str(skipFilesUsedBy).split(","):
                                                tmpParentAtt = self.taskBufferIF.getDatasetAttributesWithMap_JEDI(
                                                    tmpJediTaskID, {"datasetName": datasetSpec.datasetName}, ["nFiles"]
                                                )
                                                if "nFiles" in tmpParentAtt and tmpParentAtt["nFiles"]:
                                                    nPFN += tmpParentAtt["nFiles"]
                                    if nPFN > maxFileRecords:
                                        raise Interaction.JEDIFatalError(f"Too many file records for seq_number >{maxFileRecords}")
                                    tmpRet = {}
                                    # get offset
                                    tmpOffset = datasetSpec.getOffset()
                                    tmpOffset += 1
                                    for iPFN in range(nPFN):
                                        tmpRet[str(uuid.uuid4())] = {
                                            "lfn": iPFN + tmpOffset,
                                            "scope": None,
                                            "filesize": 0,
                                            "checksum": None,
                                        }
                                elif not taskSpec.useListPFN():
                                    # dummy file list for pseudo dataset
                                    tmpRet = {
                                        str(uuid.uuid4()): {
                                            "lfn": "pseudo_lfn",
                                            "scope": None,
                                            "filesize": 0,
                                            "checksum": None,
                                        }
                                    }
                                else:
                                    # make dummy file list for PFN list
                                    if "nFiles" in taskParamMap:
                                        nPFN = taskParamMap["nFiles"]
                                    else:
                                        nPFN = 1
                                    tmpRet = {}
                                    for iPFN in range(nPFN):
                                        base_name = taskParamMap["pfnList"][iPFN].split("/")[-1]
                                        n_events = None
                                        if "^" in base_name:
                                            base_name, n_events = base_name.split("^")

                                        tmpRet[str(uuid.uuid4())] = {
                                            "lfn": f"{iPFN:06d}:{base_name}",
                                            "scope": None,
                                            "filesize": 0,
                                            "checksum": None,
                                            "events": n_events,
                                        }
                        except Exception as e:
                            reason = str(e)
                            tmpLog.error(f"failed to get files in {self.__class__.__name__}:{type(e).__name__} due to {reason}")
                            if type(e) == Interaction.JEDIFatalError:
                                # fatal error
                                datasetStatus = "broken"
                                taskBroken = True
                                # update dataset status
                                self.updateDatasetStatus(datasetSpec, datasetStatus, tmpLog)
                            else:
                                # temporary error
                                taskOnHold = True
                            taskSpec.setErrDiag(f"failed to get files for {datasetSpec.datasetName} due to {reason}")
                            allUpdated = False
                        else:
                            # parameters for master input
                            respectLB = False
                            useRealNumEvents = False
                            if datasetSpec.isMaster():
                                # respect LB boundaries
                                respectLB = taskSpec.respectLumiblock()
                                # use real number of events
                                useRealNumEvents = taskSpec.useRealNumEvents()
                            # the number of events per file
                            nEventsPerFile = None
                            nEventsPerJob = None
                            nEventsPerRange = None
                            tgtNumEventsPerJob = None
                            if (datasetSpec.isMaster() and ("nEventsPerFile" in taskParamMap or useRealNumEvents)) or (
                                datasetSpec.isPseudo() and "nEvents" in taskParamMap and not datasetSpec.isSeqNumber()
                            ):
                                if "nEventsPerFile" in taskParamMap:
                                    nEventsPerFile = taskParamMap["nEventsPerFile"]
                                elif datasetSpec.isMaster() and datasetSpec.isPseudo() and "nEvents" in taskParamMap:
                                    # use nEvents as nEventsPerFile for pseudo input
                                    nEventsPerFile = taskParamMap["nEvents"]
                                if taskSpec.get_min_granularity():
                                    nEventsPerRange = taskSpec.get_min_granularity()
                                elif "nEventsPerJob" in taskParamMap:
                                    nEventsPerJob = taskParamMap["nEventsPerJob"]
                                if "tgtNumEventsPerJob" in taskParamMap:
                                    tgtNumEventsPerJob = taskParamMap["tgtNumEventsPerJob"]
                                    # reset nEventsPerJob
                                    nEventsPerJob = None
                            # max attempts
                            maxAttempt = None
                            maxFailure = None
                            if datasetSpec.isMaster() or datasetSpec.toKeepTrack():
                                # max attempts
                                if taskSpec.disableAutoRetry():
                                    # disable auto retry
                                    maxAttempt = 1
                                elif "maxAttempt" in taskParamMap:
                                    maxAttempt = taskParamMap["maxAttempt"]
                                else:
                                    # use default value
                                    maxAttempt = 3
                                # max failure
                                if "maxFailure" in taskParamMap:
                                    maxFailure = taskParamMap["maxFailure"]
                            # first event number
                            firstEventNumber = None
                            if datasetSpec.isMaster():
                                # first event number
                                firstEventNumber = 1 + taskSpec.getFirstEventOffset()
                            # nMaxEvents
                            nMaxEvents = None
                            if datasetSpec.isMaster() and "nEvents" in taskParamMap:
                                nMaxEvents = taskParamMap["nEvents"]
                            # nMaxFiles
                            nMaxFiles = None
                            if "nFiles" in taskParamMap:
                                if datasetSpec.isMaster():
                                    nMaxFiles = taskParamMap["nFiles"]
                                else:
                                    # calculate for secondary
                                    if not datasetSpec.isPseudo() and origNumFiles is not None:
                                        # check nFilesPerJob
                                        nFilesPerJobSec = datasetSpec.getNumFilesPerJob()
                                        if nFilesPerJobSec is not None:
                                            nMaxFiles = origNumFiles * nFilesPerJobSec
                                    # check ratio
                                    if nMaxFiles is None and origNumFiles is not None:
                                        nMaxFiles = datasetSpec.getNumMultByRatio(origNumFiles)
                                    # multiplied by the number of jobs per file for event-level splitting
                                    if nMaxFiles is not None:
                                        if "nEventsPerFile" in taskParamMap:
                                            min_granularity = taskSpec.get_min_granularity()
                                            if min_granularity:
                                                if taskParamMap["nEventsPerFile"] > min_granularity:
                                                    nMaxFiles *= float(taskParamMap["nEventsPerFile"]) / float(min_granularity)
                                                    nMaxFiles = int(math.ceil(nMaxFiles))
                                            elif "nEventsPerJob" in taskParamMap:
                                                if taskParamMap["nEventsPerFile"] > taskParamMap["nEventsPerJob"]:
                                                    nMaxFiles *= float(taskParamMap["nEventsPerFile"]) / float(taskParamMap["nEventsPerJob"])
                                                    nMaxFiles = int(math.ceil(nMaxFiles))
                                        elif "useRealNumEvents" in taskParamMap:
                                            # reset nMaxFiles since it is unknown
                                            nMaxFiles = None
                            # use scout
                            useScout = False
                            if datasetSpec.isMaster() and taskSpec.useScout() and (datasetSpec.status != "toupdate" or not taskSpec.isPostScout()):
                                useScout = True
                            # the number of scout chunks for this dataset
                            if useScout:
                                nChunksForScoutDS = get_num_scout_chunks_for_dataset(nChunksForScout, num_remaining_scout_datasets)
                                num_remaining_scout_datasets -= 1
                                tmpLog.debug(f"{nChunksForScoutDS} scout chunks out of {nChunksForScout} for this dataset")
                            else:
                                nChunksForScoutDS = nChunksForScout
                            # use files with new attempt numbers
                            useFilesWithNewAttemptNr = False
                            if not datasetSpec.isPseudo() and fileList != [] and "useInFilesWithNewAttemptNr" in taskParamMap:
                                useFilesWithNewAttemptNr = True
                            # ramCount
                            ramCount = 0
                            # skip short input
                            if (
                                datasetSpec.isMaster()
                                and not datasetSpec.isPseudo()
                                and nEventsPerFile is not None
                                and nEventsPerJob is not None
                                and nEventsPerFile >= nEventsPerJob
                                and "skipShortInput" in taskParamMap
                                and taskParamMap["skipShortInput"] is True
                            ):
                                skipShortInput = True
                            else:
                                skipShortInput = False
                            # skip short output
                            if datasetSpec.isMaster() and not datasetSpec.isPseudo() and taskParamMap.get("skipShortOutput"):
                                skip_short_output = True
                            else:
                                skip_short_output = False
                            # skip empty input
                            if datasetSpec.isMaster() and not datasetSpec.isPseudo() and taskParamMap.get("skipEmptyInput"):
                                skip_empty_input = True
                            else:
                                skip_empty_input = False
                            # order by
                            if taskSpec.order_input_by() and datasetSpec.isMaster() and not datasetSpec.isPseudo():
                                orderBy = taskSpec.order_input_by()
                            else:
                                orderBy = None
                            # build LFN -> constituent datasetID map for this input dataset
                            lfn_constituent_map = {}
                            if datasetSpec.datasetID in constituent_by_master:
                                for c_id, c_name in constituent_by_master[datasetSpec.datasetID]:
                                    try:
                                        c_files = ddmIF.getFilesInDataset(c_name)
                                        for f_data in c_files.values():
                                            lfn_constituent_map[str(f_data["lfn"])] = c_id
                                    except Exception:
                                        tmpLog.warning(f"failed to get files for constituent dataset {c_name}")
                            # feed files to the contents table
                            tmpLog.debug("update contents")
                            res_dict = self.taskBufferIF.insertFilesForDataset_JEDI(
                                datasetSpec,
                                tmpRet,
                                tmpMetadata["state"],
                                stateUpdateTime,
                                nEventsPerFile,
                                nEventsPerJob,
                                maxAttempt,
                                firstEventNumber,
                                nMaxFiles,
                                nMaxEvents,
                                useScout,
                                fileList,
                                useFilesWithNewAttemptNr,
                                nFilesPerJob,
                                nEventsPerRange,
                                nChunksForScoutDS,
                                includePatt,
                                excludePatt,
                                noWaitParent,
                                taskSpec.parent_tid,
                                self.pid,
                                maxFailure,
                                useRealNumEvents,
                                respectLB,
                                tgtNumEventsPerJob,
                                skipFilesUsedBy,
                                ramCount,
                                taskSpec,
                                skipShortInput,
                                inputPreStaging,
                                orderBy,
                                maxFileRecords,
                                skip_short_output,
                                skip_empty_input,
                                lfn_constituent_map=lfn_constituent_map,
                            )
                            retDB = res_dict["ret_val"]
                            missingFileList = res_dict["missingFileList"]
                            nFilesUnique = res_dict["numUniqueLfn"]
                            diagMap = res_dict["diagMap"]
                            if retDB is False:
                                taskSpec.setErrDiag(f"failed to insert files for {datasetSpec.datasetName}. {diagMap['errMsg']}")
                                allUpdated = False
                                taskBroken = True
                                break
                            elif retDB is None:
                                # the dataset is locked by another or status is not applicable
                                allUpdated = False
                                tmpLog.debug("escape since task or dataset is locked")
                                break
                            elif missingFileList != []:
                                # files are missing
                                tmpErrStr = f"{len(missingFileList)} files missing in {datasetSpec.datasetName}"
                                tmpLog.debug(tmpErrStr)
                                taskSpec.setErrDiag(tmpErrStr)
                                allUpdated = False
                                taskOnHold = True
                                missingMap[datasetSpec.datasetName] = {"datasetSpec": datasetSpec, "missingFiles": missingFileList}
                            else:
                                # reduce the number of files to be read
                                if "nFiles" in taskParamMap:
                                    if datasetSpec.isMaster():
                                        taskParamMap["nFiles"] -= nFilesUnique
                                # reduce the number of files for scout
                                if useScout:
                                    nChunksForScout = max(nChunksForScout - (nChunksForScoutDS - diagMap["nChunksForScout"]), 0)
                                # number of master input files
                                if datasetSpec.isMaster():
                                    checkedMaster = True
                                    nFilesMaster += nFilesUnique
                                    nFilesMasterReady += res_dict.get("nReady", 0)
                                    master_offset = datasetSpec.getOffset()
                            # running task
                            if diagMap["isRunningTask"]:
                                runningTask = True
                            # no activated pending input for noWait
                            if (
                                (noWaitParent or inputPreStaging)
                                and diagMap["nActivatedPending"] == 0
                                and not (useScout and nChunksForScout < nChunksForScoutTotal)
                                and tmpMetadata["state"] != "closed"
                                and datasetSpec.isMaster()
                            ):
                                tmpErrStr = "insufficient inputs are ready. "
                                if inputPreStaging:
                                    # message for pending for staging
                                    tmpErrStr += "inputs are staging from a tape. "
                                tmpErrStr += diagMap["errMsg"]
                                tmpLog.debug(tmpErrStr + ". skipping secondary datasets from now")
                                taskSpec.setErrDiag(tmpErrStr)
                                taskOnHold = True
                                setFrozenTime = False
                                skip_secondaries = True
                    tmpLog.debug("end loop")
            # task holdup by workflow if not enough master inputs are ready and parent steps are not all done
            insufficient_ready_files = nFilesMasterReady == 0 or (nFilesPerJob and nFilesMasterReady < nFilesPerJob)
            if not taskOnHold and not taskBroken and allUpdated and insufficient_ready_files and checkedMaster and taskSpec.is_workflow_holdup():
                # hold up by the workflow
                taskOnHold = True
                tmpLog.debug("task to hold up by workflow")
            # no master input
            if not taskOnHold and not taskBroken and allUpdated and nFilesMaster == 0 and checkedMaster:
                tmpErrStr = "primary input dataset is empty or all files are excluded "
                if master_offset:
                    tmpErrStr += f" with offset={master_offset}"
                tmpLog.error(tmpErrStr)
                taskSpec.setErrDiag(tmpErrStr, None)
                if noWaitParent:
                    # parent is running
                    taskOnHold = True
                else:
                    # the task has no parent or parent is finished
                    if master_is_open and taskSpec.runUntilClosed():
                        # wait until the input dataset is closed
                        taskOnHold = True
                    elif not taskSpec.allowEmptyInput():
                        # empty input is not allowed
                        taskBroken = True
                    else:
                        # finish the task with empty input
                        taskToFinish = True
            # index consistency
            if not taskOnHold and not taskBroken and len(datasetsIdxConsistency) > 0:
                self.taskBufferIF.removeFilesIndexInconsistent_JEDI(jediTaskID, datasetsIdxConsistency)
            # update task status
            if taskBroken or taskToFinish:
                if taskBroken:
                    # task is broken
                    taskSpec.status = "tobroken"
                else:
                    taskSpec.status = "finishing"
                tmpMsg = f"set task_status={taskSpec.status}"
                tmpLog.info(tmpMsg)
                tmpLog.sendMsg(tmpMsg, self.msgType)
                self.taskBufferIF.updateTaskStatusByContFeeder_JEDI(jediTaskID, taskSpec, pid=self.pid)
            # change task status unless the task is running
            if not runningTask:
                # send prestaging request
                if taskSpec.inputPreStaging() and taskSpec.is_first_contents_feed():
                    tmpStat, prestagingErrStr = self.send_prestaging_request(taskSpec, taskParamMap, dsList, tmpLog)
                    if tmpStat:
                        taskSpec.set_first_contents_feed(False)
                    else:
                        tmpLog.debug(prestagingErrStr)
                        taskSpec.setErrDiag(prestagingErrStr)
                        taskOnHold = True
                if taskOnHold:
                    # go to pending state
                    if taskSpec.status not in ["broken", "tobroken", "finishing"]:
                        taskSpec.setOnHold()
                    tmpMsg = f"set task_status={taskSpec.status}"
                    tmpLog.info(tmpMsg)
                    tmpLog.sendMsg(tmpMsg, self.msgType)
                    self.taskBufferIF.updateTaskStatusByContFeeder_JEDI(jediTaskID, taskSpec, pid=self.pid, setFrozenTime=setFrozenTime)
                elif allUpdated:
                    # all OK
                    _, newTaskStatus = self.taskBufferIF.updateTaskStatusByContFeeder_JEDI(
                        jediTaskID, getTaskStatus=True, pid=self.pid, useWorldCloud=taskSpec.useWorldCloud()
                    )
                    tmpMsg = f"set task_status={newTaskStatus}"
                    tmpLog.info(tmpMsg)
                    tmpLog.sendMsg(tmpMsg, self.msgType)
                # just unlock
                retUnlock = self.taskBufferIF.unlockSingleTask_JEDI(jediTaskID, self.pid)
                tmpLog.debug(f"unlock not-running task with {retUnlock}")
            else:
                # just unlock
                retUnlock = self.taskBufferIF.unlockSingleTask_JEDI(jediTaskID, self.pid)
                tmpLog.debug(f"unlock task with {retUnlock}")
            # send message to job generator if new inputs are ready
            if not taskOnHold and not taskBroken and allUpdated and taskSpec.is_msg_driven():
                push_ret = self.taskBufferIF.push_task_trigger_message("jedi_job_generator", jediTaskID, task_spec=taskSpec)
                if push_ret:
                    tmpLog.debug("pushed trigger message to jedi_job_generator")
                else:
                    tmpLog.warning("failed to push trigger message to jedi_job_generator")
            tmpLog.debug("done")

    # update dataset
    def updateDatasetStatus(self, datasetSpec: JediDatasetSpec, datasetStatus: str, tmpLog: MsgWrapper, datasetState: str | None = None) -> None:
        # update dataset status
        datasetSpec.status = datasetStatus
        datasetSpec.lockedBy = None
        if datasetState:
            datasetSpec.state = datasetState
        tmpLog.info(f"update dataset status to {datasetSpec.status} state to {datasetSpec.state}")
        self.taskBufferIF.updateDataset_JEDI(datasetSpec, {"datasetID": datasetSpec.datasetID, "jediTaskID": datasetSpec.jediTaskID}, lockTask=True)

    # send prestaging request
'''[1:]

#: Interaction.py 464-465 (pin s): the class ContentsFeeder 415 raises.
_AA2_INTERACTION = r'''
class JEDIFatalError(Exception):
    pass
'''[1:]

#: ConBridge.py (pin s): its imports, the logger, HarmlessEx, and ConBridge.bridge_recv (200-268), pasted whole.
_AA2_BRIDGE = r'''
import os
import pickle
import random
import signal
import socket
import sys
import threading
import time
import traceback
import types
from typing import Any

from pandacommon.pandalogger.PandaLogger import PandaLogger

_logger = PandaLogger().getLogger("ConBridge")


# exception for normal termination
class HarmlessEx(Exception):
    pass


class ConBridge(object):
    def bridge_recv(self) -> tuple[bool, Any]:
        try:
            # set timeout
            if self.isMaster:
                self.mysock.settimeout(self.timeout)
            # get size
            strSize = None
            headSize = 50
            while strSize is None or len(strSize) < headSize:
                if strSize is None:
                    tmpSize = headSize
                else:
                    tmpSize = headSize - len(strSize)
                tmpStr = self.mysock.recv(tmpSize)
                if len(tmpStr) == 0:
                    if self.isMaster:
                        raise socket.error("empty packet")
                    else:
                        # master closed socket
                        raise HarmlessEx("empty packet")
                if strSize is None:
                    strSize = tmpStr
                else:
                    strSize += tmpStr
            if strSize is None:
                strSize = ""
            else:
                strSize = strSize.decode()
            # get body
            strBody = None
            bodySize = int(strSize)
            while strBody is None or len(strBody) < bodySize:
                if strBody is None:
                    tmpSize = bodySize
                else:
                    tmpSize = bodySize - len(strBody)
                tmpStr = self.mysock.recv(tmpSize)
                if len(tmpStr) == 0:
                    if self.isMaster:
                        raise socket.error("empty packet")
                    else:
                        # master closed socket
                        raise HarmlessEx("empty packet")
                if strBody is None:
                    strBody = tmpStr
                else:
                    strBody += tmpStr
            if strBody is None:
                strBody = "".encode()
            # set timeout back
            if self.isMaster:
                self.mysock.settimeout(None)
            # deserialize
            retVal = pickle.loads(strBody)
            return True, retVal
        except Exception as e:
            if self.isMaster:
                roleType = "master"
            else:
                roleType = "child "
            if isinstance(e, HarmlessEx):
                _logger.debug(f"{roleType} {self.pid} recv harmless ex : {str(e)}")
            else:
                _logger.error(f"{roleType} {self.pid} recv error : {str(e)} {traceback.format_exc()}")
            # terminate child
            if not self.isMaster:
                self.bridge_childExit()
            raise e
'''[1:]


def _aa2_keeps(tmp_path, files):
    """The exit_keeps of *files* (rel path -> text), read as the build reads them, with the corpus's calls."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach, trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        FunctionPrintsNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import exitkeeps
    from bamboo.codemap.panda.recognizers import sqlwrite as sqlwrite_mod

    modules = []
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        parsed = calls_mod.parsed(path)
        modules.append(
            SourceModule(package=rel.split("/")[0], rel_path=rel, tree=parsed[1], source=text, blob_sha=blob_sha(text))
        )
    roots = {top: tmp_path / top for top in {rel.split("/")[0] for rel in files}}
    calls = sqlwrite_mod.corpus_calls(modules, roots)
    record = reach.ReachGraph(reach.graph(calls, "m", "v"))
    prints = [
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
                package=found.owner.split("/")[0], file=found.owner.partition("::")[0], line_start=found.func.lineno,
                line_end=found.func.end_lineno,
            ),
        )
        for found in trace.function_prints(roots, list(files))
    ]
    fragment = MapFragment(map_id="m", derived_from="v", function_prints=prints)
    exitkeeps.attach(fragment, modules, record, calls=calls)
    return fragment.exit_keeps


def _aa2_line(text, holding, start=1):
    return next(number for number, one in enumerate(text.splitlines(), 1) if number >= start and holding in one)


_AA2_FEEDER_REL = "pandajedi/jediorder/ContentsFeeder.py"


def test_every_way_from_a_flag_s_binding_takes_the_arm_its_literal_decides():
    """ContentsFeeder.feed_contents_to_tasks (pin s, pasted whole): from the end of 457's handler arm for a
    ``JEDIFatalError`` -- ``taskBroken = True`` --, every way to the end of the task's turn (146) passes 746's
    ``tmpLog.info(tmpMsg)``: 740's ``if taskBroken or taskToFinish:`` has no way past its body (its skip edge is not
    taken), the dataset loop going round as often as it may.  From the handler's end with the arm not decided,
    taskBroken is not known there, and 746 is on no every-way."""
    from bamboo.codemap import pathcond
    from bamboo.codemap.panda import exitkeeps

    tree = ast.parse(_AA2_FEEDER)
    attach_parents(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "feed_contents_to_tasks")
    handler_line = _aa2_line(_AA2_FEEDER, "reason = str(e)") - 1
    handler = next(node for node in ast.walk(func) if isinstance(node, ast.ExceptHandler) and node.lineno == handler_line)
    test = next(node for node in ast.walk(handler) if isinstance(node, ast.If))
    loop = next(node for node in ast.walk(func) if isinstance(node, ast.For) and "task_ds_list" in ast.unparse(node.iter))
    printed = _aa2_line(_AA2_FEEDER, "tmpLog.info(tmpMsg)", _aa2_line(_AA2_FEEDER, "if taskBroken or taskToFinish:"))

    way = list(exitkeeps._decided_way(handler.body, {id(test): True}))
    assert exitkeeps._literals_on(way)["taskBroken"] is True
    decided = pathcond.passed_on_every_way(func, way[-1], exitkeeps._literals_on(way), ends=[loop])
    assert printed in [getattr(one, "lineno", 0) for one in decided]

    undecided = list(exitkeeps._decided_way(handler.body, {}))
    either = pathcond.passed_on_every_way(func, undecided[-1], exitkeeps._literals_on(undecided), ends=[loop])
    assert printed not in [getattr(one, "lineno", 0) for one in either]


def test_a_caught_raise_s_class_decides_its_handler_s_test_and_the_flag_it_sets(tmp_path):
    """ContentsFeeder 415's ``raise Interaction.JEDIFatalError(...)``, caught at 457 (pin s, pasted whole): the raised
    class, resolved to Interaction's definition, takes the handler's ``if type(e) == Interaction.JEDIFatalError:``,
    whose ``taskBroken = True`` sends 740 to 746 -- certain after the handler, to the end of the task's turn."""
    keeps = _aa2_keeps(
        tmp_path, {_AA2_FEEDER_REL: _AA2_FEEDER, "pandajedi/jedicore/Interaction.py": _AA2_INTERACTION}
    )
    raised = _aa2_line(_AA2_FEEDER, "raise Interaction.JEDIFatalError(f\"Too many file records")
    (keep,) = [one for one in keeps if one.exit == f"raise@{raised}"]

    assert keep.caught == _aa2_line(_AA2_FEEDER, "reason = str(e)") - 1
    assert _aa2_line(_AA2_FEEDER, "tmpLog.info(tmpMsg)", _aa2_line(_AA2_FEEDER, "if taskBroken or taskToFinish:")) in (
        keep.after_handler
    )


def test_an_isinstance_of_the_handler_is_decided_by_where_the_raised_class_is_defined(tmp_path):
    """ConBridge.bridge_recv (pin s, pasted whole): its handler prints the debug line under ``isinstance(e,
    HarmlessEx)`` for a ``raise HarmlessEx(...)``, the error line for a ``raise socket.error(...)`` -- a class outside
    the corpus, which no corpus class (HarmlessEx) can be a base of."""
    rel = "pandaserver/taskbuffer/ConBridge.py"
    keeps = {one.exit: one for one in _aa2_keeps(tmp_path, {rel: _AA2_BRIDGE})}
    start = _aa2_line(_AA2_BRIDGE, "def bridge_recv")
    harmless = [number for number, one in enumerate(_AA2_BRIDGE.splitlines(), 1) if 'raise HarmlessEx("empty packet")' in one]
    errors = [number for number, one in enumerate(_AA2_BRIDGE.splitlines(), 1) if 'raise socket.error("empty packet")' in one]
    debug = _aa2_line(_AA2_BRIDGE, "recv harmless ex", start)
    error = _aa2_line(_AA2_BRIDGE, "recv error", start)

    assert len(harmless) == 2 and len(errors) == 2
    for line in harmless:
        assert keeps[f"raise@{line}"].handled == [debug]
    for line in errors:
        assert keeps[f"raise@{line}"].handled == [error]


#: base_module.py 695-758 (pin s): BaseModule.record_job_status_change, pasted whole.
_X_STATUS = r'''
from typing import Any


class BaseModule:
    def record_job_status_change(
        self,
        pandaID: int,
        jobStatus: str,
        jobInfo: "JobSpec | None" = None,
        infoMap: dict[str, Any] = {},
        no_late_bulk_exec: bool = True,
        extracted_sqls: dict[str, Any] | None = None,
    ) -> None:
        """
        Insert a jobs_StatusLog row for a job status change.

        The row is written in the caller's transaction, so the caller calls this before it
        commits the status change, and the status change and the row are committed or rolled
        back together. With no_late_bulk_exec=False the row is queued in extracted_sqls for
        the bulk insert instead.

        :param pandaID: PandaID of the job
        :param jobStatus: the new status to record
        :param jobInfo: job spec to take computingSite, cloud and prodSourceLabel from
        :param infoMap: dict with those three keys, used when jobInfo is None
        :param no_late_bulk_exec: False to queue the row in extracted_sqls instead of executing it
        :param extracted_sqls: dict that collects the SQLs for the bulk insert
        :raises RuntimeError: if the insert fails
        """
        comment = " /* DBProxy.record_job_status_change */"
        tmp_log = self.create_tagged_logger(comment)
        # check config
        if not hasattr(panda_config, "record_statuschange") or panda_config.record_statuschange is not True:
            return
        # get job info
        varMap: dict[str, Any] = {}
        varMap[":PandaID"] = pandaID
        varMap[":jobStatus"] = jobStatus
        varMap[":modificationHost"] = self.myHostName
        if jobInfo is not None:
            varMap[":computingSite"] = jobInfo.computingSite
            varMap[":cloud"] = jobInfo.cloud
            varMap[":prodSourceLabel"] = jobInfo.prodSourceLabel
        elif infoMap is not None:
            varMap[":computingSite"] = infoMap["computingSite"]
            varMap[":cloud"] = infoMap["cloud"]
            varMap[":prodSourceLabel"] = infoMap["prodSourceLabel"]
        else:
            # no info
            return
        # convert NULL to None
        for tmpKey in varMap:
            if varMap[tmpKey] == "NULL":
                varMap[tmpKey] = None
        # insert
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog "
        sql += "(PandaID,modificationTime,jobStatus,prodSourceLabel,cloud,computingSite,modificationHost,modiftime_extended) "
        sql += "VALUES (:PandaID,CURRENT_DATE,:jobStatus,:prodSourceLabel,:cloud,:computingSite,:modificationHost,CURRENT_TIMESTAMP) "
        try:
            if no_late_bulk_exec:
                self.cur.execute(sql + comment, varMap)
            elif extracted_sqls is not None:
                extracted_sqls.setdefault("state_change", {"sql": sql + comment, "vars": []})
                extracted_sqls["state_change"]["vars"].append(varMap)
        except Exception:
            self.dump_error_message(tmp_log)
            raise RuntimeError("record_job_status_change failed")
        return
'''[1:]


_X_STORES = """\
class JobModule:
    def insertNewJob(self, job, files, no_late_bulk_exec=True, extracted_sqls=None):
        comment = " /* DBProxy.insertNewJob */"
        sql1 = "INSERT INTO ATLAS_PANDA.jobsDefined4 (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        if no_late_bulk_exec:
            varMap = job.valuesMap(useSeq=False)
            self.cur.execute(sql1 + comment, varMap)  # RUN JOB
        elif extracted_sqls is not None:
            extracted_sqls["job"] = {"sql": sql1 + comment, "vars": [job.valuesMap(useSeq=False)]}  # STORE JOB
        if self.cur.rowcount != 1:
            return False
        sqlFileW = "INSERT INTO ATLAS_PANDA.filesTable4 (row_ID,PandaID) VALUES (:row_ID,:PandaID)"
        varMapsForFile = []
        for file in files:
            varMapsForFile.append({":row_ID": file.row_ID, ":PandaID": job.PandaID})
        if no_late_bulk_exec:
            self.cur.executemany(sqlFileW + comment, varMapsForFile)  # RUN FILES
        elif extracted_sqls is not None:
            extracted_sqls["file"] = {"sql": sqlFileW + comment, "vars": varMapsForFile}  # STORE FILES
        return True
"""


def _x_runs(source, function):
    from bamboo.codemap.panda import sqleval

    tree = ast.parse(source)
    attach_parents(tree)
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == function)
    return func, [
        (one.call.lineno, one.deferred, one.varmap, isinstance(one.call, sqleval.DeferredCall), one.sql.split(" (")[0])
        for one in sql.executions(func)
    ]


def _x_line(source, text):
    return next(number for number, one in enumerate(source.splitlines(), 1) if text in one)


def test_a_statement_stored_with_its_binds_to_run_later_is_read_as_a_run_where_it_is_stored():
    """insertNewJob's shapes: under ``elif extracted_sqls is not None:`` the job's statement is stored with a list of
    one map -- a run of its text per map, at the store --, the files' statement with a name -- one ``executemany`` of
    the list it holds.  Each says where it is stored (:attr:`sql.Execution.deferred`); the run beside it in the
    ``if no_late_bulk_exec:`` arm, though its text and map are the same, is its own run."""
    _func, runs = _x_runs(_X_STORES, "insertNewJob")

    assert sorted(runs) == sorted(
        [
            (_x_line(_X_STORES, "# RUN JOB"), "", "varMap", False, "INSERT INTO ATLAS_PANDA.jobsDefined4"),
            (_x_line(_X_STORES, "# STORE JOB"), "extracted_sqls['job']", None, True, "INSERT INTO ATLAS_PANDA.jobsDefined4"),
            (_x_line(_X_STORES, "# RUN FILES"), "", "varMapsForFile", False, "INSERT INTO ATLAS_PANDA.filesTable4"),
            (
                _x_line(_X_STORES, "# STORE FILES"), "extracted_sqls['file']", "varMapsForFile", True,
                "INSERT INTO ATLAS_PANDA.filesTable4",
            ),
        ]
    )


def test_a_statement_stored_by_setdefault_runs_at_each_append_of_its_map():
    """BaseModule.record_job_status_change (pin s, pasted whole): ``extracted_sqls.setdefault("state_change", {"sql":
    sql + comment, "vars": []})`` and ``extracted_sqls["state_change"]["vars"].append(varMap)`` -- a run of the
    statement at the append, its map ``varMap``; the ``execute(sql + comment, varMap)`` of the other arm is another
    run, of the same text and map."""
    _func, runs = _x_runs(_X_STATUS, "record_job_status_change")
    executed = _x_line(_X_STATUS, "self.cur.execute(sql + comment, varMap)")
    appended = _x_line(_X_STATUS, 'extracted_sqls["state_change"]["vars"].append(varMap)')

    assert sorted(runs) == [
        (executed, "", "varMap", False, "INSERT INTO ATLAS_PANDA.jobs_StatusLog"),
        (appended, "extracted_sqls['state_change']", "varMap", True, "INSERT INTO ATLAS_PANDA.jobs_StatusLog"),
    ]


_X_TWO_STORES = """\
class JobModule:
    def record_status(self, pandaID, jobStatus, archived=False, extracted_sqls=None):
        varMap = {":PandaID": pandaID, ":jobStatus": jobStatus}
        if archived:
            sqlA = "INSERT INTO ATLAS_PANDA.jobsArchived4 (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
            extracted_sqls.setdefault("state", {"sql": sqlA, "vars": []})
        else:
            sqlL = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
            extracted_sqls.setdefault("state", {"sql": sqlL, "vars": []})
        extracted_sqls["state"]["vars"].append(varMap)  # APPEND
"""


def test_an_append_runs_each_statement_stored_at_its_key():
    """Two arms each store their own statement at ``extracted_sqls["state"]``, and one append after both adds the map:
    whichever arm ran, the append runs its statement -- one run of each, at the append, and no other."""
    _func, runs = _x_runs(_X_TWO_STORES, "record_status")
    appended = _x_line(_X_TWO_STORES, "# APPEND")

    assert sorted(runs) == [
        (appended, "extracted_sqls['state']", "varMap", True, "INSERT INTO ATLAS_PANDA.jobsArchived4"),
        (appended, "extracted_sqls['state']", "varMap", True, "INSERT INTO ATLAS_PANDA.jobs_StatusLog"),
    ]


def test_a_stored_statement_has_no_row_count_where_it_is_stored():
    """``cur.rowcount`` after a store is the previous run's: no ``if`` tests the stored statement's count."""
    from bamboo.codemap.panda import rowcounts

    func, _runs = _x_runs(_X_STORES, "insertNewJob")
    stored = next(one.call for one in sql.executions(func) if one.deferred == "extracted_sqls['job']")
    run = next(one.call for one in sql.executions(func) if one.call.lineno == _x_line(_X_STORES, "# RUN JOB"))

    assert rowcounts.tests_of(func, stored) == []
    assert [node.lineno for node, _body, _other in rowcounts.tests_of(func, run)] == [
        _x_line(_X_STORES, "if self.cur.rowcount != 1:")
    ]


def test_a_stored_statement_runs_in_no_transaction_where_it_is_stored():
    """insertNewJob (pin s, pasted whole) begins its transaction under ``if no_late_bulk_exec:``; under the ``elif``
    it stores its statements for bulk_insert_new_jobs to run in its own.  The ``UPDATE`` of T_TASK run at 3561 waits
    for the task's row in insertNewJob's transaction; the same statement stored at 3563 takes no lock there, and no
    store is one of the transaction's runs."""
    from bamboo.codemap.panda import transactions
    from tests.test_codemap import _module

    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    found = {one.owner: one for one in transactions.read([_module(_X_BULK, rel)])}
    runs = {run.line: run for run in found[f"{rel}::JobComplexModule.insertNewJob"].runs}
    stores = [
        _x_line(_X_BULK, text)
        for text in (
            'extracted_sqls["job"] = {',
            'extracted_sqls["event"] = {',
            'extracted_sqls["file"] = {',
            'extracted_sqls["dynamic"] = {',
            'extracted_sqls["t_task"] = {',
            'extracted_sqls["meta"] = {',
            'extracted_sqls["jobparams"] = {',
        )
    ]
    t_task = _x_line(_X_BULK, "self.cur.execute(sqlTtask + comment, varMap)")

    assert (runs[t_task].verb, runs[t_task].tables, runs[t_task].lock) == ("update", ["T_TASK"], "wait")
    assert [line for line in stores if line in runs] == []


def test_a_print_in_the_other_arm_is_not_the_print_of_a_run():
    """insertNewJob (pin s, pasted whole) prints ``sqlTtask + comment + str(varMap)`` at 3560 and runs it at 3561
    under ``if no_late_bulk_exec:``; under the ``elif`` it stores the same text and map at 3563.  The print is the
    run's, not the store's: no way runs both."""
    func, _runs = _x_runs(_X_BULK, "insertNewJob")
    printed = _x_line(_X_BULK, "tmp_log.debug(sqlTtask + comment + str(varMap))")
    run = _x_line(_X_BULK, "self.cur.execute(sqlTtask + comment, varMap)")
    stored = _x_line(_X_BULK, 'extracted_sqls["t_task"] = {')
    said = {
        one.call.lineno: [(by.line, by.where) for by in sqlwrite._printed_by(func, one)]
        for one in sql.executions(func)
        if one.call.lineno in (run, stored)
    }

    assert said == {run: [(printed, "before")], stored: []}


def test_a_stored_statement_s_key_record_says_where_it_is_stored(tmp_path):
    """record_job_status_change's insert (pin s, pasted whole): the key record of the run at the append says
    ``extracted_sqls['state_change']``, the one of the ``execute`` nothing."""
    from bamboo.codemap.models import KeyFrom

    rel = "pandaserver/taskbuffer/db_proxy_mods/base_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {"pandaserver/taskbuffer/Specs.py": _SPECS, rel: _X_STATUS})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    froms: list[KeyFrom] = []
    with sql.across_calls(calls):
        sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
    said = {one.statement: one.deferred for one in froms if one.owner.endswith("record_job_status_change")}

    assert said == {
        _x_line(_X_STATUS, "self.cur.execute(sql + comment, varMap)"): "",
        _x_line(_X_STATUS, 'extracted_sqls["state_change"]["vars"].append(varMap)'): "extracted_sqls['state_change']",
    }


#: job_complex_module.py 3032-3751 (pin s): JobComplexModule.insertNewJob and bulk_insert_new_jobs, pasted whole.
_X_BULK = r'''
from typing import Any


class JobComplexModule:
    def insertNewJob(
        self,
        job: JobSpec,
        user: str | None,
        serNum: int | None,
        weight: float = 0.0,
        priorityOffset: int = 0,
        userVO: str | None = None,
        toPending: bool = False,
        origEsJob: bool = False,
        eventServiceInfo: dict[str, Any] | None = None,
        oldPandaIDs: list[int] | None = None,
        relationType: str | None = None,
        fileIDPool: list[int] = [],
        origSpecialHandling: str | None = None,
        unprocessedMap: dict[str, Any] | None = None,
        prio_reduction: bool = True,
        no_late_bulk_exec: bool = True,
        extracted_sqls: dict[str, Any] | None = None,
        new_jobset_id: int | None = None,
    ) -> Any:
        comment = " /* DBProxy.insertNewJob */"
        tmp_log = self.create_tagged_logger(comment, f"<JediTaskID={job.jediTaskID} idPool={len(fileIDPool)}")

        # insert jobs to jobsDefined4
        table_name = "jobsDefined4"
        if not toPending:
            # direct submission to the PanDA server
            job.jobStatus = "defined"
        elif job.computingSite == EventServiceUtils.siteIdForWaitingCoJumboJobs:
            # put co-jumbo jobs in waiting
            job.jobStatus = "waiting"
        else:
            # jobs from JEDI
            job.jobStatus = "pending"

        sql1 = f"INSERT INTO {panda_config.schemaPANDA}.{table_name} ({JobSpec.columnNames()}) "
        sql1 += JobSpec.bindValuesExpression(useSeq=False)

        # host and time information
        job.modificationHost = self.hostname
        job.creationTime = naive_utcnow()
        job.modificationTime = job.creationTime
        job.stateChangeTime = job.creationTime
        job.prodDBUpdateTime = job.creationTime
        # DN
        if job.prodUserID == "NULL" or job.prodSourceLabel in ["user", "panda"]:
            job.prodUserID = user

        # compact username
        job.prodUserName = CoreUtils.clean_user_id(job.prodUserID)
        if job.prodUserName in ["", "NULL"]:
            # use prodUserID as compact username
            job.prodUserName = job.prodUserID

        # VO
        job.VO = userVO

        # priority
        if job.assignedPriority != "NULL":
            job.currentPriority = job.assignedPriority
        if job.prodSourceLabel == "install":
            job.currentPriority = 4100
        elif job.prodUserName in ["artprod"] and job.prodSourceLabel in [
            "user",
            "panda",
        ]:
            job.currentPriority = 7000
        elif job.prodSourceLabel == "user":
            if job.processingType == "pmerge" and job.currentPriority not in ["NULL", None]:
                # avoid prio reduction for merge jobs
                pass
            else:
                if not prio_reduction:
                    job.currentPriority = priorityOffset
                    if job.isScoutJob():
                        job.currentPriority += 1
                elif job.currentPriority not in ["NULL", None] and (job.isScoutJob() or job.currentPriority >= JobUtils.priorityTasksToJumpOver):  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py
                    pass
                else:
                    job.currentPriority = PrioUtil.calculatePriority(priorityOffset, serNum, weight)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                    if "express" in job.specialHandling:
                        job.currentPriority = 6000
        elif job.prodSourceLabel == "panda":
            job.currentPriority = 2000 + priorityOffset
            if "express" in job.specialHandling:
                job.currentPriority = 6500

        # set attempt numbers
        if job.prodSourceLabel in ["user", "panda"] + JobUtils.list_ptest_prod_sources:
            if job.attemptNr in [None, "NULL", ""]:
                job.attemptNr = 0
            if job.maxAttempt in [None, "NULL", ""]:
                job.maxAttempt = 0
            # set maxAttempt to attemptNr to disable server/pilot retry
            if job.maxAttempt == -1:
                job.maxAttempt = job.attemptNr
            else:
                # set maxAttempt to have server/pilot retries for retried jobs
                if job.maxAttempt <= job.attemptNr:  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py
                    job.maxAttempt = job.attemptNr + 2  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py

        # obtain the share and resource type
        if job.gshare in ("NULL", None, ""):
            job.gshare = get_entity_module(self).get_share_for_job(job)
        tmp_log.debug(f"resource_type is set to {job.resource_type}")
        tmp_log.debug(f"jediTaskID={job.jediTaskID} SH={origSpecialHandling} origEsJob={origEsJob} eInfo={eventServiceInfo}")
        if job.resource_type in ("NULL", None, ""):
            try:
                job.resource_type = get_entity_module(self).get_resource_type_job(job)
                tmp_log.debug(f"reset resource_type to {job.resource_type}")
            except Exception:
                job.resource_type = "Undefined"
                tmp_log.error(f"reset resource_type excepted with: {traceback.format_exc()}")

        try:
            # use JEDI
            if hasattr(panda_config, "useJEDI") and panda_config.useJEDI is True and job.lockedby == "jedi":
                useJEDI = True
            else:
                useJEDI = False

            # begin transaction
            if no_late_bulk_exec:
                self.conn.begin()

            # get jobsetID for event service
            if not no_late_bulk_exec and new_jobset_id is not None:
                job.jobsetID = new_jobset_id
            elif origEsJob:
                if self.backend == "mysql":
                    # fake sequence
                    sql = " INSERT INTO ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ (col) VALUES (NULL) "
                    self.cur.arraysize = 10
                    self.cur.execute(sql + comment, {})
                    sql2 = """ SELECT LAST_INSERT_ID() """
                    self.cur.execute(sql2 + comment, {})
                    (job.jobsetID,) = self.cur.fetchone()
                else:
                    sqlESS = "SELECT ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ.nextval FROM dual "
                    self.cur.arraysize = 10
                    self.cur.execute(sqlESS + comment, {})
                    (job.jobsetID,) = self.cur.fetchone()

            # get originPandaID
            originPandaID = None
            if oldPandaIDs is not None and len(oldPandaIDs) > 0:
                varMap: dict[str, Any] = {":jediTaskID": job.jediTaskID, ":pandaID": oldPandaIDs[0]}
                sqlOrigin = f"SELECT originPandaID FROM {panda_config.schemaJEDI}.JEDI_Job_Retry_History WHERE jediTaskID=:jediTaskID AND newPandaID=:pandaID "
                type_var_names_str, type_var_map = get_sql_IN_bind_variables(EventServiceUtils.relationTypesForJS, prefix=":", value_as_suffix=True)
                sqlOrigin += f"AND (relationType IS NULL OR NOT relationType IN ({type_var_names_str})) "
                varMap.update(type_var_map)
                self.cur.execute(sqlOrigin + comment, varMap)
                resOrigin = self.cur.fetchone()
                if resOrigin is not None:
                    (originPandaID,) = resOrigin
                else:
                    originPandaID = oldPandaIDs[0]
            if originPandaID is None:
                originPandaID = job.PandaID
            newJobName = re.sub("\$ORIGINPANDAID", str(originPandaID), job.jobName)
            # update jobName
            if newJobName != job.jobName:
                job.jobName = newJobName

            # insert job
            if no_late_bulk_exec:
                varMap = job.valuesMap(useSeq=False)
                self.cur.execute(sql1 + comment, varMap)
            elif extracted_sqls is not None:
                extracted_sqls["job"] = {"sql": sql1 + comment, "vars": [job.valuesMap(useSeq=False)]}

            # get jobsetID
            if job.jobsetID in [None, "NULL", -1]:
                jobsetID = 0
            else:
                jobsetID = job.jobsetID  # type: ignore[assignment]  # "NULL" sentinel, see spec_column.py
            # the $JOBSETID placeholder takes the padded form, not the number
            jobsetID_str = "%06d" % jobsetID
            try:
                strJediTaskID = str(job.jediTaskID)
            except Exception:
                strJediTaskID = ""

            # reset changed attribute list
            job.resetChangedList()
            # insert files
            tmp_log.debug(f"inserted {job.PandaID} label:{job.prodSourceLabel} prio:{job.currentPriority} jediTaskID:{job.jediTaskID}")
            # sql with SEQ
            sqlFile = f"INSERT INTO ATLAS_PANDA.filesTable4 ({FileSpec.columnNames()}) "
            sqlFile += FileSpec.bindValuesExpression(useSeq=True)
            sqlFile += " RETURNING row_ID INTO :newRowID"
            # sql without SEQ
            sqlFileW = f"INSERT INTO ATLAS_PANDA.filesTable4 ({FileSpec.columnNames()}) "
            sqlFileW += FileSpec.bindValuesExpression(useSeq=False)
            dynNumEvents = EventServiceUtils.isDynNumEventsSH(job.specialHandling)
            dynFileMap: dict[str, Any] = {}
            dynLfnIdMap = {}
            totalInputEvents = 0
            indexFileID = 0
            varMapsForFile: list[dict[str, Any]] = []
            nFilesWaitingMap = {}
            nEventsToProcess = 0

            # failed related ES jobs
            if origEsJob and eventServiceInfo is not None and not job.notDiscardEvents():
                get_task_event_module(self).updateRelatedEventServiceJobs(job, killEvents=False, forceFailed=True)
            for file in job.Files:
                file.row_ID = None
                if file.status not in ["ready", "cached"]:
                    file.status = "unknown"
                # replace $PANDAID with real PandaID
                file.lfn = re.sub("\$PANDAID", "%05d" % job.PandaID, file.lfn)  # type: ignore[str-format]  # "NULL" sentinel, see spec_column.py
                # replace $JOBSETID with real jobsetID
                if job.prodSourceLabel not in ["managed"]:
                    file.lfn = re.sub("\$JOBSETID", jobsetID_str, file.lfn)
                    try:
                        file.lfn = re.sub("\$JEDITASKID", strJediTaskID, file.lfn)
                    except Exception:
                        pass
                # avoid duplicated files for dynamic number of events
                toSkipInsert = False
                if dynNumEvents and file.type in ["input", "pseudo_input"]:
                    if file.lfn not in dynFileMap:
                        dynFileMap[file.lfn] = set()
                    else:
                        toSkipInsert = True
                        dynFileMap[file.lfn].add(
                            (
                                file.jediTaskID,
                                file.datasetID,
                                file.fileID,
                                file.attemptNr,
                            )
                        )
                # set scope
                if file.type in ["output", "log"] and job.VO in ["atlas"]:
                    file.scope = self.extractScope(file.dataset)
                # insert
                if not toSkipInsert:
                    if indexFileID < len(fileIDPool):
                        file.row_ID = fileIDPool[indexFileID]
                        varMap = file.valuesMap(useSeq=False)
                        varMapsForFile.append(varMap)
                        indexFileID += 1
                    else:
                        varMap = file.valuesMap(useSeq=True)
                        varMap[":newRowID"] = self.cur.var(varNUMBER)
                        self.cur.execute(sqlFile + comment, varMap)
                        # get rowID
                        val = self.getvalue_corrector(self.cur.getvalue(varMap[":newRowID"]))
                        file.row_ID = int(val)
                    dynLfnIdMap[file.lfn] = file.row_ID
                    # reset changed attribute list
                    file.resetChangedList()
                # update JEDI table
                if useJEDI:
                    # skip if no JEDI
                    if file.fileID == "NULL":
                        continue
                    # input for waiting co-jumbo jobs
                    isWaiting = None
                    isFileForWaitingCoJumbo = False
                    if file.type not in ["output", "log"]:
                        if job.computingSite == EventServiceUtils.siteIdForWaitingCoJumboJobs:
                            isFileForWaitingCoJumbo = True
                        # check is_waiting
                        sqlJediFileIsW = (
                            "SELECT is_waiting FROM ATLAS_PANDA.JEDI_Dataset_Contents WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                        )
                        varMap = {":fileID": file.fileID, ":jediTaskID": file.jediTaskID, ":datasetID": file.datasetID}
                        self.cur.execute(sqlJediFileIsW + comment, varMap)
                        resJediFileIsW = self.cur.fetchone()
                        if resJediFileIsW is not None:
                            (isWaiting,) = resJediFileIsW
                    # update Dataset_Contents table
                    varMap = {":fileID": file.fileID}
                    if isFileForWaitingCoJumbo:
                        # not change status for waiting co-jumbo jobs to allow new jobs to pickup files
                        varMap[":status"] = "picked"
                        varMap[":is_waiting"] = "Y"
                    else:
                        varMap[":status"] = "running"
                    varMap[":oldStatusI"] = "picked"
                    varMap[":oldStatusO"] = "defined"
                    varMap[":attemptNr"] = file.attemptNr
                    varMap[":datasetID"] = file.datasetID
                    varMap[":keepTrack"] = 1
                    varMap[":jediTaskID"] = file.jediTaskID
                    if isFileForWaitingCoJumbo:
                        varMap[":PandaID"] = job.jobsetID
                    else:
                        varMap[":PandaID"] = file.PandaID
                    varMap[":jobsetID"] = job.jobsetID
                    sqlJediFile = "UPDATE /*+ INDEX_RS_ASC(JEDI_DATASET_CONTENTS (JEDI_DATASET_CONTENTS.JEDITASKID JEDI_DATASET_CONTENTS.DATASETID JEDI_DATASET_CONTENTS.FILEID)) */ ATLAS_PANDA.JEDI_Dataset_Contents SET status=:status,PandaID=:PandaID,jobsetID=:jobsetID"
                    if file.type in ["output", "log"]:
                        sqlJediFile += ",outPandaID=:PandaID"
                    if isFileForWaitingCoJumbo:
                        sqlJediFile += ",is_waiting=:is_waiting"
                    else:
                        sqlJediFile += ",is_waiting=NULL"
                    sqlJediFile += (
                        " WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                        "AND attemptNr=:attemptNr AND status IN (:oldStatusI,:oldStatusO) AND keepTrack=:keepTrack "
                    )
                    self.cur.execute(sqlJediFile + comment, varMap)
                    # get number of inputs for waiting co-jumbo jobs
                    if (isFileForWaitingCoJumbo or isWaiting is not None) and self.cur.rowcount > 0:
                        if file.datasetID not in nFilesWaitingMap:
                            nFilesWaitingMap[file.datasetID] = 0
                        if isFileForWaitingCoJumbo and isWaiting is None:
                            nFilesWaitingMap[file.datasetID] += 1
                        elif not isFileForWaitingCoJumbo and isWaiting is not None:
                            nFilesWaitingMap[file.datasetID] -= 1
                    # no insert for dynamic number of events
                    if toSkipInsert:
                        continue
                    # insert events for ES
                    if origEsJob and eventServiceInfo is not None and file.lfn in eventServiceInfo:
                        # discard old successful event ranges
                        sqlJediOdEvt = (
                            "UPDATE /*+ INDEX_RS_ASC(tab JEDI_EVENTS_FILEID_IDX) NO_INDEX_FFS(tab JEDI_EVENTS_PK) NO_INDEX_SS(tab JEDI_EVENTS_PK) */ "
                            f"{panda_config.schemaJEDI}.JEDI_Events tab "
                            f"SET status=:newStatus "
                            f"WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                            f"AND status IN (:esFinished,:esDone) "
                        )
                        varMap = {":jediTaskID": file.jediTaskID, ":datasetID": file.datasetID, ":fileID": file.fileID}
                        if not job.notDiscardEvents():
                            varMap[":newStatus"] = EventServiceUtils.ST_discarded
                        else:
                            varMap[":newStatus"] = EventServiceUtils.ST_done
                        varMap[":esDone"] = EventServiceUtils.ST_done
                        varMap[":esFinished"] = EventServiceUtils.ST_finished
                        tmp_log.debug(sqlJediOdEvt + comment + str(varMap))
                        self.cur.execute(sqlJediOdEvt + comment, varMap)

                        # cancel old unprocessed event ranges
                        sqlJediCEvt = (
                            "UPDATE /*+ INDEX_RS_ASC(tab JEDI_EVENTS_FILEID_IDX) NO_INDEX_FFS(tab JEDI_EVENTS_PK) NO_INDEX_SS(tab JEDI_EVENTS_PK) */ "
                            f"{panda_config.schemaJEDI}.JEDI_Events tab "
                            "SET status=:newStatus "
                            "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                            "AND NOT status IN (:esFinished,:esDone,:esDiscarded,:esCancelled,:esFailed,:esFatal,:esCorrupted) "
                            "AND (is_jumbo IS NULL OR (is_jumbo=:isJumbo AND status NOT IN (:esSent,:esRunning))) "
                        )
                        varMap[":newStatus"] = EventServiceUtils.ST_cancelled
                        varMap[":esDiscarded"] = EventServiceUtils.ST_discarded
                        varMap[":esCancelled"] = EventServiceUtils.ST_cancelled
                        varMap[":esCorrupted"] = EventServiceUtils.ST_corrupted
                        varMap[":esFatal"] = EventServiceUtils.ST_fatal
                        varMap[":esFailed"] = EventServiceUtils.ST_failed
                        varMap[":esSent"] = EventServiceUtils.ST_sent
                        varMap[":esRunning"] = EventServiceUtils.ST_running
                        varMap[":isJumbo"] = EventServiceUtils.eventTableIsJumbo
                        tmp_log.debug(sqlJediCEvt + comment + str(varMap))
                        self.cur.execute(sqlJediCEvt + comment, varMap)
                        # unset processed_upto for old failed events
                        sqlJediFEvt = (
                            "UPDATE /*+ INDEX_RS_ASC(tab JEDI_EVENTS_FILEID_IDX) NO_INDEX_FFS(tab JEDI_EVENTS_PK) NO_INDEX_SS(tab JEDI_EVENTS_PK) */ "
                            f"{panda_config.schemaJEDI}.JEDI_Events tab "
                            "SET processed_upto_eventID=NULL "
                            "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                            "AND status=:esFailed AND processed_upto_eventID IS NOT NULL "
                        )

                        varMap = {
                            ":jediTaskID": file.jediTaskID,
                            ":datasetID": file.datasetID,
                            ":fileID": file.fileID,
                            ":esFailed": EventServiceUtils.ST_failed,
                        }
                        tmp_log.debug(sqlJediFEvt + comment + str(varMap))
                        self.cur.execute(sqlJediFEvt + comment, varMap)

                        # get successful event ranges
                        okRanges = set()
                        if job.notDiscardEvents():
                            sqlJediOks = (
                                "SELECT /*+ INDEX_RS_ASC(tab JEDI_EVENTS_FILEID_IDX) NO_INDEX_FFS(tab JEDI_EVENTS_PK) NO_INDEX_SS(tab JEDI_EVENTS_PK) */ "
                            )
                            sqlJediOks += (
                                f"jediTaskID,fileID,job_processID FROM {panda_config.schemaJEDI}.JEDI_Events tab "
                                "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID "
                                "AND (status=:esDone OR (is_jumbo=:isJumbo AND status IN (:esSent,:esRunning))) "
                            )
                            varMap = {
                                ":jediTaskID": file.jediTaskID,
                                ":datasetID": file.datasetID,
                                ":fileID": file.fileID,
                                ":esDone": EventServiceUtils.ST_done,
                                ":esSent": EventServiceUtils.ST_sent,
                                ":esRunning": EventServiceUtils.ST_running,
                                ":isJumbo": EventServiceUtils.eventTableIsJumbo,
                            }
                            self.cur.execute(sqlJediOks + comment, varMap)
                            resOks = self.cur.fetchall()
                            for (
                                tmpOk_jediTaskID,
                                tmpOk_fileID,
                                tmpOk_job_processID,
                            ) in resOks:
                                okRanges.add(f"{tmpOk_jediTaskID}-{tmpOk_fileID}-{tmpOk_job_processID}")
                        # insert new ranges
                        sqlJediEvent = (
                            f"INSERT INTO {panda_config.schemaJEDI}.JEDI_Events "
                            "(jediTaskID,datasetID,PandaID,fileID,attemptNr,status,"
                            "job_processID,def_min_eventID,def_max_eventID,processed_upto_eventID,"
                            "event_offset"
                            ") "
                            "VALUES(:jediTaskID,:datasetID,:pandaID,:fileID,:attemptNr,:eventStatus,"
                            ":startEvent,:startEvent,:lastEvent,:processedEvent,"
                            ":eventOffset"
                            ") "
                        )
                        varMaps: list[dict[str, Any]] = []
                        iEvent = 1
                        while iEvent <= eventServiceInfo[file.lfn]["nEvents"]:
                            varMap = {
                                ":jediTaskID": file.jediTaskID,
                                ":datasetID": file.datasetID,
                                ":pandaID": job.jobsetID,
                                ":fileID": file.fileID,
                                ":attemptNr": eventServiceInfo[file.lfn]["maxAttempt"],
                                ":eventStatus": EventServiceUtils.ST_ready,
                                ":processedEvent": 0,
                                ":startEvent": eventServiceInfo[file.lfn]["startEvent"] + iEvent,
                            }
                            iEvent += eventServiceInfo[file.lfn]["nEventsPerRange"]
                            if iEvent > eventServiceInfo[file.lfn]["nEvents"]:
                                iEvent = eventServiceInfo[file.lfn]["nEvents"] + 1
                            lastEvent = eventServiceInfo[file.lfn]["startEvent"] + iEvent - 1
                            varMap[":lastEvent"] = lastEvent
                            # add offset for positional event numbers
                            if not job.inFilePosEvtNum():
                                varMap[":startEvent"] += totalInputEvents
                                varMap[":lastEvent"] += totalInputEvents
                            # keep jobsetID
                            varMap[":eventOffset"] = job.jobsetID
                            # skip if already succeeded
                            tmpKey = f"{varMap[':jediTaskID']}-{varMap[':fileID']}-{varMap[':startEvent']}"
                            if tmpKey in okRanges:
                                continue
                            varMaps.append(varMap)
                            nEventsToProcess += 1
                        tmp_log.debug(f"{job.PandaID} insert {len(varMaps)} event ranges jediTaskID:{job.jediTaskID}")
                        if no_late_bulk_exec:
                            self.cur.executemany(sqlJediEvent + comment, varMaps)
                        elif extracted_sqls is not None:
                            extracted_sqls["event"] = {"sql": sqlJediEvent + comment, "vars": varMaps}
                        tmp_log.debug(f"{job.PandaID} inserted {len(varMaps)} event ranges jediTaskID:{job.jediTaskID}")
                        totalInputEvents += eventServiceInfo[file.lfn]["nEvents"]
            if job.notDiscardEvents() and origEsJob and nEventsToProcess == 0:
                job.setAllOkEvents()
                sqlJediJSH = "UPDATE ATLAS_PANDA.jobsDefined4 SET specialHandling=:specialHandling WHERE PandaID=:PandaID "
                varMap = {":specialHandling": job.specialHandling, ":PandaID": job.PandaID}
                self.cur.execute(sqlJediJSH + comment, varMap)
            # use score if not so many events are available
            if origEsJob and unprocessedMap is not None:
                unprocessedMap[job.jobsetID] = nEventsToProcess  # type: ignore[index]  # "NULL" sentinel, see spec_column.py
            if EventServiceUtils.isEventServiceJob(job) and not EventServiceUtils.isJobCloningJob(job) and unprocessedMap is not None:
                if job.coreCount not in [None, "", "NULL"] and job.coreCount > 1:  # type: ignore[operator]  # "NULL" sentinel, see spec_column.py
                    minUnprocessed = self.getConfigValue("dbproxy", "AES_MINEVENTSFORMCORE")
                    if minUnprocessed is not None:
                        minUnprocessed = max(minUnprocessed, job.coreCount)
                        if unprocessedMap[job.jobsetID] < minUnprocessed and unprocessedMap[job.jobsetID] > 0:  # type: ignore[index]  # "NULL" sentinel, see spec_column.py
                            get_task_event_module(self).setScoreSiteToEs(job, f"insertNewJob : {job.PandaID}", comment)
            # bulk insert files
            if len(varMapsForFile) > 0:
                tmp_log.debug(f"{job.PandaID} bulk insert {len(varMapsForFile)} files for jediTaskID:{job.jediTaskID}")
                if no_late_bulk_exec:
                    self.cur.executemany(sqlFileW + comment, varMapsForFile)
                elif extracted_sqls is not None:
                    extracted_sqls["file"] = {"sql": sqlFileW + comment, "vars": varMapsForFile}
            # update nFilesWaiting
            if len(nFilesWaitingMap) > 0:
                sqlJediNFW = (
                    f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
                    "SET nFilesWaiting=nFilesWaiting+:nDiff "
                    "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID "
                )
                for tmpDatasetID in nFilesWaitingMap:
                    nDiff = nFilesWaitingMap[tmpDatasetID]
                    varMap = {":jediTaskID": job.jediTaskID, ":datasetID": tmpDatasetID, ":nDiff": nDiff}
                    self.cur.execute(sqlJediNFW + comment, varMap)
            # insert events for dynamic number of events
            if dynFileMap != {}:
                # insert new ranges
                sqlJediEvent = (
                    f"INSERT INTO {panda_config.schemaJEDI}.JEDI_Events "
                    "(jediTaskID,datasetID,PandaID,fileID,attemptNr,status,"
                    "job_processID,def_min_eventID,def_max_eventID,processed_upto_eventID) "
                    "VALUES(:jediTaskID,:datasetID,:pandaID,:fileID,:attemptNr,:eventStatus,"
                    ":processID,:startEvent,:lastEvent,:processedEvent) "
                )
                varMaps = []
                for tmpLFN in dynFileMap:
                    dynFiles = dynFileMap[tmpLFN]
                    for (
                        tmpJediTaskID,
                        tmpDatasetID,
                        tmpFileID,
                        tmpAttemptNr,
                    ) in dynFiles:
                        varMap = {
                            ":jediTaskID": tmpJediTaskID,
                            ":datasetID": tmpDatasetID,
                            ":pandaID": job.PandaID,
                            ":fileID": tmpFileID,
                            ":attemptNr": tmpAttemptNr + 1,  # to avoid 0
                            ":eventStatus": EventServiceUtils.ST_discarded,
                            ":processID": dynLfnIdMap[tmpLFN],
                            ":processedEvent": -1,
                            ":startEvent": 0,
                            ":lastEvent": 0,
                        }
                        varMaps.append(varMap)
                if no_late_bulk_exec:
                    self.cur.executemany(sqlJediEvent + comment, varMaps)
                elif extracted_sqls is not None:
                    extracted_sqls["dynamic"] = {"sql": sqlJediEvent + comment, "vars": varMaps}
                tmp_log.debug(f"{job.PandaID} inserted {len(varMaps)} dyn events jediTaskID:{job.jediTaskID}")
            # update t_task
            if useJEDI and job.prodSourceLabel not in ["panda"] and job.processingType != "pmerge":
                varMap = {":jediTaskID": job.jediTaskID, ":nJobs": 1}
                schemaDEFT = panda_config.schemaDEFT
                sqlTtask = f"UPDATE {schemaDEFT}.T_TASK SET total_req_jobs=total_req_jobs+:nJobs,timestamp=CURRENT_DATE WHERE taskid=:jediTaskID "
                if no_late_bulk_exec:
                    tmp_log.debug(sqlTtask + comment + str(varMap))
                    self.cur.execute(sqlTtask + comment, varMap)
                elif extracted_sqls is not None:
                    extracted_sqls["t_task"] = {"sql": sqlTtask + comment, "vars": [varMap]}
                tmp_log.debug(f"{job.PandaID} updated T_TASK jediTaskID:{job.jediTaskID}")
            # metadata
            if job.prodSourceLabel in ["user", "panda"] and job.metadata != "":
                sqlMeta = "INSERT INTO ATLAS_PANDA.metaTable (PandaID,metaData) VALUES (:PandaID,:metaData)"
                varMap = {":PandaID": job.PandaID, ":metaData": job.metadata}
                tmp_log.debug(f"{job.PandaID} inserting meta jediTaskID:{job.jediTaskID}")
                if no_late_bulk_exec:
                    self.cur.execute(sqlMeta + comment, varMap)
                elif extracted_sqls is not None:
                    extracted_sqls["meta"] = {"sql": sqlMeta + comment, "vars": [varMap]}
                tmp_log.debug(f"{job.PandaID} inserted meta jediTaskID:{job.jediTaskID}")
            # job parameters
            if job.prodSourceLabel not in ["managed"]:
                job.jobParameters = re.sub("\$JOBSETID", jobsetID_str, job.jobParameters)
                try:
                    job.jobParameters = re.sub("\$JEDITASKID", strJediTaskID, job.jobParameters)
                except Exception:
                    pass
            sqlJob = "INSERT INTO ATLAS_PANDA.jobParamsTable (PandaID,jobParameters) VALUES (:PandaID,:param)"
            varMap = {":PandaID": job.PandaID, ":param": job.jobParameters}
            tmp_log.debug(f"{job.PandaID} inserting jobParam jediTaskID:{job.jediTaskID}")
            if no_late_bulk_exec:
                self.cur.execute(sqlJob + comment, varMap)
            elif extracted_sqls is not None:
                extracted_sqls["jobparams"] = {"sql": sqlJob + comment, "vars": [varMap]}
            tmp_log.debug(f"{job.PandaID} inserted jobParam jediTaskID:{job.jediTaskID}")
            # update input
            if (
                useJEDI
                and not EventServiceUtils.isJumboJob(job)
                and job.computingSite != EventServiceUtils.siteIdForWaitingCoJumboJobs
                and not (EventServiceUtils.isEventServiceJob(job) and not origEsJob)
            ):
                # the ids below are columns carrying the "NULL" sentinel, see spec_column.py
                get_task_event_module(self).updateInputStatusJedi(
                    job.jediTaskID,  # type: ignore[arg-type]
                    job.PandaID,  # type: ignore[arg-type]
                    "queued",
                    no_late_bulk_exec=no_late_bulk_exec,
                    extracted_sqls=extracted_sqls,
                )
            # record retry history
            if oldPandaIDs is not None and len(oldPandaIDs) > 0:
                tmp_log.debug(f"{job.PandaID} recording history nOld={len(oldPandaIDs)} jediTaskID:{job.jediTaskID}")
                self.recordRetryHistoryJEDI(job.jediTaskID, job.PandaID, oldPandaIDs, relationType, no_late_bulk_exec, extracted_sqls)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                tmp_log.debug(f"{job.PandaID} recorded history jediTaskID:{job.jediTaskID}")
            # record jobset
            if origEsJob:
                self.recordRetryHistoryJEDI(
                    job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    job.PandaID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    [job.jobsetID],  # type: ignore[list-item]  # "NULL" sentinel, see spec_column.py
                    EventServiceUtils.relationTypeJS_ID,
                    no_late_bulk_exec,
                    extracted_sqls,
                )
                # record jobset history
                if oldPandaIDs is not None and len(oldPandaIDs) > 0:
                    # get old jobsetID
                    for oldPandaID in oldPandaIDs:
                        oldJobsetID = self.getJobsetIDforPandaID(oldPandaID, job.jediTaskID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                        if oldJobsetID is not None:
                            self.recordRetryHistoryJEDI(
                                job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                                job.jobsetID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                                [oldJobsetID],
                                EventServiceUtils.relationTypeJS_Retry,
                                no_late_bulk_exec,
                                extracted_sqls,
                            )
            # record jobset mapping for event service
            if EventServiceUtils.isEventServiceJob(job) and EventServiceUtils.isResurrectConsumers(job.specialHandling):
                self.recordRetryHistoryJEDI(
                    job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    job.jobsetID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    [job.PandaID],  # type: ignore[list-item]  # "NULL" sentinel, see spec_column.py
                    EventServiceUtils.relationTypeJS_Map,
                    no_late_bulk_exec,
                    extracted_sqls,
                )
            # record status change in the same transaction as the insert, or queue it for the bulk insert
            self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job, no_late_bulk_exec=no_late_bulk_exec, extracted_sqls=extracted_sqls)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
            if no_late_bulk_exec:
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                tmp_log.debug(f"{job.PandaID} all OK jediTaskID:{job.jediTaskID}")
                self.push_job_status_message(job, job.PandaID, job.jobStatus, job.jediTaskID, origSpecialHandling)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
            if unprocessedMap is not None:
                return True, unprocessedMap
            return True
        except Exception:
            # error
            self.dump_error_message(tmp_log)
            if not no_late_bulk_exec:
                # some changes for the job, such as the input files set to running with its PandaID, were
                # executed in the bulk transaction already. raise so that the whole bulk is rolled back
                # rather than committed without the job
                raise
            # roll back
            self._rollback()
            if unprocessedMap is not None:
                return False, unprocessedMap
            return False

    # bulk insert new jobs
    def bulk_insert_new_jobs(
        self, jedi_task_id: int, arg_list: list[Any], new_jobset_id_list: list[Any], special_handling_list: list[Any]
    ) -> tuple[bool, Any, Any]:
        comment = " /* DBProxy.bulk_insert_new_jobs */"
        tmp_log = self.create_tagged_logger(comment, f"jediTaskID={jedi_task_id}")
        try:
            start_time = naive_utcnow()
            tmp_log.debug("start")
            sql_key_list = ["job", "event", "file", "dynamic", "t_task", "meta", "jobparams", "retry_history", "state_change", "jedi_input"]
            self.conn.begin()
            return_list = []
            extracted_sqls: dict[str, Any] = {}
            es_jobset_map = {}
            for args, kwargs, extra_params in arg_list:
                tmp_extracted_sqls: dict[str, Any] = {}
                new_kwargs = {
                    "no_late_bulk_exec": False,
                    "extracted_sqls": tmp_extracted_sqls,
                }
                if kwargs.get("origEsJob"):
                    new_kwargs["new_jobset_id"] = new_jobset_id_list.pop(0)
                    if extra_params["esIndex"]:
                        es_jobset_map[extra_params["esIndex"]] = new_kwargs["new_jobset_id"]
                elif kwargs.get("eventServiceInfo"):
                    if extra_params["esIndex"] in es_jobset_map:
                        new_kwargs["new_jobset_id"] = es_jobset_map[extra_params["esIndex"]]
                kwargs.update(new_kwargs)
                ret = self.insertNewJob(*args, **kwargs)
                job = args[0]
                if kwargs.get("unprocessedMap") is not None:
                    tmp_ret, _ = ret
                else:
                    tmp_ret = ret
                if not tmp_ret:
                    job.PandaID = None
                else:
                    # combine SQLs
                    for target_key in sql_key_list:
                        if target_key in tmp_extracted_sqls:
                            extracted_sqls.setdefault(target_key, {"sqls": [], "vars": {}})
                            if tmp_extracted_sqls[target_key]["sql"] not in extracted_sqls[target_key]["sqls"]:
                                extracted_sqls[target_key]["sqls"].append(tmp_extracted_sqls[target_key]["sql"])
                                extracted_sqls[target_key]["vars"][tmp_extracted_sqls[target_key]["sql"]] = []
                            extracted_sqls[target_key]["vars"][tmp_extracted_sqls[target_key]["sql"]] += tmp_extracted_sqls[target_key]["vars"]
                return_list.append([job, ret])
            # consolidate SQLs for t_task
            if "t_task" in extracted_sqls:
                for sql in extracted_sqls["t_task"]["sqls"]:
                    old_vars = extracted_sqls["t_task"]["vars"][sql]
                    n_jobs_map: dict[str, Any] = {}
                    for var in old_vars:
                        n_jobs_map.setdefault(var[":jediTaskID"], 0)
                        n_jobs_map[var[":jediTaskID"]] += var[":nJobs"]
                    extracted_sqls["t_task"]["vars"][sql] = []
                    for k, v in n_jobs_map.items():
                        extracted_sqls["t_task"]["vars"][sql].append({":jediTaskID": k, ":nJobs": v})
            # bulk execution
            tmp_log.debug(f"bulk execution for {len(arg_list)} jobs")
            for target_key in sql_key_list:
                if target_key not in extracted_sqls:
                    continue
                for sql in extracted_sqls[target_key]["sqls"]:
                    self.cur.executemany(sql, extracted_sqls[target_key]["vars"][sql])
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            # send messages
            for (job, _), special_handling in zip(return_list, special_handling_list):
                self.push_job_status_message(job, job.PandaID, job.jobStatus, job.jediTaskID, special_handling)
            exec_time = naive_utcnow() - start_time
            tmp_log.debug("done OK. took %s.%03d sec" % (exec_time.seconds, exec_time.microseconds / 1000))
            return True, return_list, es_jobset_map
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmp_log)
            exec_time = naive_utcnow() - start_time
            tmp_log.debug("done NG. took %s.%03d sec" % (exec_time.seconds, exec_time.microseconds / 1000))
            return False, None, None

    # get origin PandaIDs
'''[1:]


#: :data:`_SPECS` with pin s' JobSpec column methods (``valuesMap``, ``columnNames``, ``bindValuesExpression``,
#: pasted whole) over three of its attributes: insertNewJob's ``INSERT`` names its columns as on pin s.
_X_SPECS = _SPECS.replace(
    'class JobSpec(object):\n    _attributes = ("PandaID", "jobStatus")\n',
    """class JobSpec(object):
    _attributes = ("PandaID", "jobStatus", "specialHandling")
    _zeroAttrs = ()
    _suppAttrs = ("jobParameters", "metadata")
    _seqAttrMap = {"PandaID": "ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ.nextval"}
    _limitLength = {}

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

    # return column names for INSERT or full SELECT
    @classmethod
    def columnNames(cls) -> str:
        ret = ""
        for attr in cls._attributes:
            if ret != "":
                ret += ","
            ret += attr
        return ret

    # return expression of bind values for INSERT
    @classmethod
    def bindValuesExpression(cls, useSeq: bool = False) -> str:
        from pandaserver.config import panda_config

        ret = "VALUES("
        for attr in cls._attributes:
            if useSeq and attr in cls._seqAttrMap:
                if panda_config.backend == "mysql":
                    # mysql
                    ret += "NULL,"
                else:
                    # oracle
                    ret += f"{cls._seqAttrMap[attr]},"
            else:
                ret += f":{attr},"
        ret = ret[:-1]
        ret += ")"
        return ret
""",
)


def test_a_save_of_a_stored_statement_names_where_it_is_stored_and_the_run_that_runs_it(tmp_path):
    """insertNewJob and bulk_insert_new_jobs (pin s, pasted whole): ``job.jobStatus = "defined"`` is saved by the
    ``INSERT`` into jobsDefined4 run at 3200 under ``if no_late_bulk_exec:``, and by the same statement stored at 3202
    under ``elif extracted_sqls is not None:`` -- a save that says where it is stored and names bulk_insert_new_jobs'
    ``executemany`` at 3732, which runs what each insertNewJob stores (:attr:`ReachNode.runs_stored`).  The run at
    3200 says neither."""
    from bamboo.codemap import reach, saves
    from bamboo.codemap.models import MapFragment
    from bamboo.codemap.panda import objects as panda_objects
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap import _flushed

    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    # The records as the build reads them -- the arms, the statements, the flushes and the key sources --, and the
    # reach record with the calls the objects' reading makes the database.
    froms, _keys = _flushed(
        tmp_path / "records",
        _X_BULK,
        rel,
        more={"pandaserver/taskbuffer/Specs.py": _X_SPECS},
        table_keys={"jobsdefined4": frozenset({"pandaid"})},
    )
    modules, calls, _record = _keyed_corpus(tmp_path / "reach", {"pandaserver/taskbuffer/Specs.py": _X_SPECS, rel: _X_BULK})
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID, derived_from=VERSION, reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves())
        )
        panda_objects.attach(fragment, modules, calls)
    fragment.key_froms = froms
    run = _x_line(_X_BULK, "self.cur.execute(sql1 + comment, varMap)")
    stored = _x_line(_X_BULK, 'extracted_sqls["job"] = {"sql": sql1 + comment')
    bulk = _x_line(_X_BULK, 'self.cur.executemany(sql, extracted_sqls[target_key]["vars"][sql])')
    (row,) = [one for one in fragment.reach_graph if one.owner.endswith("::JobComplexModule.bulk_insert_new_jobs")]
    assert row.runs_stored == [bulk]

    owner = f"{rel}::insertNewJob"
    found, _opened = saves.row_saves(fragment, "JobSpec.jobStatus", owner, _x_line(_X_BULK, 'job.jobStatus = "defined"'))
    assert [(one.statement, one.deferred, one.run_by) for one in found] == [
        (run, "", ()),
        (stored, "extracted_sqls['job']", (f"{rel}::JobComplexModule.bulk_insert_new_jobs:{bulk}",)),
    ]


#: :data:`_X_BULK` with pin s' base: ``JobComplexModule(BaseModule)``, whose ``record_job_status_change`` is
#: :data:`_X_STATUS`'s.
_X_BULK_BASED = _X_BULK.replace(
    "from typing import Any\n\n\nclass JobComplexModule:\n",
    "from typing import Any\n\nfrom pandaserver.taskbuffer.db_proxy_mods.base_module import BaseModule\n\n\n"
    "class JobComplexModule(BaseModule):\n",
)

#: A runner of stored statements beside bulk_insert_new_jobs' form: ``flush_meta`` runs what ``stash_meta`` stores in
#: the mapping it hands it, and calls ``insertNewJob`` handing it none.
_X_FLUSHER = """\
from pandaserver.taskbuffer.db_proxy_mods.job_complex_module import JobComplexModule


class MetaFlusher(JobComplexModule):
    def stash_meta(self, job, extracted_sqls=None):
        sqlMeta = "INSERT INTO ATLAS_PANDA.metaTable (PandaID,metaData) VALUES (:PandaID,:metaData)"
        if extracted_sqls is not None:
            extracted_sqls["meta"] = {"sql": sqlMeta, "vars": [{":PandaID": job.PandaID, ":metaData": job.metadata}]}

    def flush_meta(self, jobs):
        extracted = {}
        for job in jobs:
            got = {}
            self.stash_meta(job, extracted_sqls=got)
            self.insertNewJob(job, None, None)
            for key in ["meta"]:
                if key in got:
                    extracted.setdefault(key, {"sqls": [], "vars": {}})
                    if got[key]["sql"] not in extracted[key]["sqls"]:
                        extracted[key]["sqls"].append(got[key]["sql"])
                        extracted[key]["vars"][got[key]["sql"]] = []
                    extracted[key]["vars"][got[key]["sql"]] += got[key]["vars"]
        for key in ["meta"]:
            if key not in extracted:
                continue
            for sql in extracted[key]["sqls"]:
                self.cur.executemany(sql, extracted[key]["vars"][sql])  # FLUSH META
"""


def _x_stored_rows(tmp_path, more=None):
    """The reach record of :data:`_X_BULK_BASED`, :data:`_X_STATUS` (and *more* modules), read with the objects'
    reading: ``(fragment, rows by owner)``."""
    from bamboo.codemap import reach
    from bamboo.codemap.models import MapFragment
    from bamboo.codemap.panda import objects as panda_objects
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    sources = {
        "pandaserver/taskbuffer/Specs.py": _X_SPECS,
        "pandaserver/taskbuffer/db_proxy_mods/base_module.py": _X_STATUS,
        "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py": _X_BULK_BASED,
        **(more or {}),
    }
    modules, calls, _record = _keyed_corpus(tmp_path, sources)
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID, derived_from=VERSION, reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves())
        )
        panda_objects.attach(fragment, modules, calls)
    return fragment, {row.owner: row for row in fragment.reach_graph}


def test_a_storer_handed_the_mapping_by_a_storer_names_the_runner_that_runs_its_store(tmp_path):
    """bulk_insert_new_jobs hands each insertNewJob ``tmp_extracted_sqls``, which insertNewJob hands on to
    record_job_status_change (pin s, the three pasted whole): the ``executemany`` at 3732 runs what both store, and
    each names it on its row (:attr:`ReachNode.stored_run_by`) -- record_job_status_change two calls away -- as a save
    of its store reads it (:attr:`saves.RowSave.run_by`)."""
    from bamboo.codemap import saves

    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    base = "pandaserver/taskbuffer/db_proxy_mods/base_module.py"
    fragment, rows = _x_stored_rows(tmp_path)
    bulk = _x_line(_X_BULK_BASED, 'self.cur.executemany(sql, extracted_sqls[target_key]["vars"][sql])')
    runner = f"{rel}::JobComplexModule.bulk_insert_new_jobs:{bulk}"

    assert rows[f"{rel}::JobComplexModule.bulk_insert_new_jobs"].runs_stored == [bulk]
    assert rows[f"{rel}::JobComplexModule.insertNewJob"].stored_run_by == [runner]
    assert rows[f"{base}::BaseModule.record_job_status_change"].stored_run_by == [runner]
    assert saves._run_by(fragment, f"{base}::record_job_status_change") == (runner,)


def test_a_runner_calling_a_storer_without_handing_it_the_mapping_does_not_run_its_store(tmp_path):
    """flush_meta runs what stash_meta stores in the mapping it hands it, and calls insertNewJob handing none: it runs
    stash_meta's store, not insertNewJob's, though it reaches insertNewJob by a call.  insertNewJob's runner is
    bulk_insert_new_jobs' alone."""
    from bamboo.codemap import saves

    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    flusher = "pandaserver/taskbuffer/db_proxy_mods/meta_flusher.py"
    fragment, rows = _x_stored_rows(tmp_path, {flusher: _X_FLUSHER})
    flushed = _x_line(_X_FLUSHER, "# FLUSH META")
    bulk = _x_line(_X_BULK_BASED, 'self.cur.executemany(sql, extracted_sqls[target_key]["vars"][sql])')

    assert rows[f"{flusher}::MetaFlusher.flush_meta"].runs_stored == [flushed]
    assert rows[f"{flusher}::MetaFlusher.stash_meta"].stored_run_by == [f"{flusher}::MetaFlusher.flush_meta:{flushed}"]
    assert rows[f"{rel}::JobComplexModule.insertNewJob"].stored_run_by == [
        f"{rel}::JobComplexModule.bulk_insert_new_jobs:{bulk}"
    ]
    assert saves._run_by(fragment, f"{rel}::insertNewJob") == (f"{rel}::JobComplexModule.bulk_insert_new_jobs:{bulk}",)


def _br_fragment():
    """A fragment whose ways hold one put's value three times -- two parameters' ways, and an ``after`` change of the
    same put -- with a put nested inside it (the value's own store), and a second value at the same site."""
    from bamboo.codemap.models import (
        CHANGE_METHOD,
        CHANGE_STORE,
        KEY_CONSTANT,
        KEY_PARAMETER,
        AfterChange,
        HeldChange,
        HeldSource,
        KeyStop,
        MapFragment,
        ParameterFrom,
    )

    inner = HeldChange(at="pkg/spec.py:40", kind=CHANGE_STORE, key=".errorDialog", value=[HeldSource(kind=KEY_CONSTANT, name="'failed'")])
    put = [HeldSource(kind=KEY_PARAMETER, name="spec", changes=[inner])]
    other = [HeldSource(kind=KEY_CONSTANT, name="None")]

    def change(value, stops=()):
        return HeldChange(at="pkg/proxy.py:12", kind=CHANGE_METHOD, key="*", what="append", value=value, value_stops=list(stops))

    ways = [
        HeldSource(kind=KEY_PARAMETER, name="specs", changes=[change(put)]),
        HeldSource(
            kind=KEY_PARAMETER,
            name="specs",
            changes=[change(put, [KeyStop(kind="uncarried", name="JobSpec")]), change(other)],
            after=[AfterChange(at="pkg/proxy.py:12", kind=CHANGE_METHOD, key="*", what="append", value=put, name="specs")],
        ),
    ]
    return MapFragment(
        map_id=MAP_ID,
        derived_from=VERSION,
        parameter_froms=[
            ParameterFrom(owner="pkg/proxy.py::flush", line=10, parameter="specs", sources=ways[:1]),
            ParameterFrom(owner="pkg/proxy.py::flush_all", line=20, parameter="specs", sources=ways[1:]),
        ],
    )


def test_a_dump_holds_each_put_s_value_once_and_reads_back_as_built():
    """BR-1: the dump writes each put's value once, under its site and a hash of its content, and each change names
    it; read through MapFragment, every change has its value again -- one object for the changes naming one put --
    and the fragment writes the dump it was built as, byte for byte.  A change's stops stay its own."""
    import json

    from bamboo.codemap import store
    from bamboo.codemap.models import MapFragment

    built = _br_fragment()
    plain = built.model_dump_json()
    factored = store.factored_json(built)
    raw = json.loads(factored)

    assert sorted(one.rsplit(" ", 1)[0] for one in raw["puts"]) == [
        "pkg/proxy.py:12 method * append",
        "pkg/proxy.py:12 method * append",
        "pkg/spec.py:40 store .errorDialog ",
    ]
    assert len(factored) < len(plain)
    for read in (MapFragment.model_validate_json(factored), MapFragment.model_validate(json.loads(factored))):
        assert read.model_dump_json() == plain
        first, second = (one.sources for one in read.parameter_froms)
        assert first[0].changes[0].value is second[0].changes[0].value is second[0].after[0].value
        assert [one.kind for one in second[0].changes[0].value_stops] == ["uncarried"] and not first[0].changes[0].value_stops
        assert "value_ref" not in read.model_dump_json() and "puts" not in read.model_dump()
    assert store.resolve_puts(json.loads(factored)) == json.loads(plain)


def test_a_put_s_id_holds_while_its_value_does():
    """A put's id is its site and its value's content: a second value put at the same site does not move the first
    one's id, so two builds' dumps name an unchanged value alike."""
    import json

    from bamboo.codemap import store
    from bamboo.codemap.models import KEY_CONSTANT, HeldSource

    built = _br_fragment()
    before = set(json.loads(store.factored_json(built))["puts"])
    built.parameter_froms[0].sources[0].changes.append(
        built.parameter_froms[1].sources[0].changes[1].model_copy(update={"value": [HeldSource(kind=KEY_CONSTANT, name="0")]})
    )
    after = set(json.loads(store.factored_json(built))["puts"])

    assert before < after and len(after - before) == 1


def test_a_dump_naming_its_values_is_no_fragment_to_a_reader_without_its_puts():
    """A dump whose changes name their values is ``{"dump_format": 2, "fragment": ..., "puts": ...}``: a reader of
    fragments without the puts' reading -- code from before it, a pinned copy, a reader of the JSON -- fails on it
    (no ``map_id``, no ``junctions``) rather than reading every value empty.  Its records read alone, without the
    puts, say so; a put the puts do not hold is said as well, by its id."""
    import json

    import pytest
    from pydantic import BaseModel, ValidationError

    from bamboo.codemap import store
    from bamboo.codemap.models import MapFragment, ParameterFrom

    class Before(BaseModel):
        map_id: str
        derived_from: str

    raw = json.loads(store.factored_json(_br_fragment()))

    assert sorted(raw) == ["dump_format", "fragment", "puts"]
    assert not any(name in raw for name, field in MapFragment.model_fields.items() if field.is_required())
    with pytest.raises(ValidationError):
        Before.model_validate(raw)
    with pytest.raises(KeyError):
        raw["junctions"]
    with pytest.raises(ValueError, match="no puts are read with it"):
        ParameterFrom.model_validate(raw["fragment"]["parameter_froms"][0])
    lost = json.loads(store.factored_json(_br_fragment()))
    lost["puts"].pop(next(iter(lost["puts"])))
    with pytest.raises(ValueError, match="the dump's puts hold no value"):
        MapFragment.model_validate(lost)
    with pytest.raises(ValueError, match="the dump's puts hold no value"):
        store.resolve_puts(json.loads(json.dumps(lost)))
    assert store.resolve_puts(_br_fragment().model_dump(mode="json")) == json.loads(_br_fragment().model_dump_json())


_KEPT_PROXY = """
class TaskModule:
    def statuses(self, jediTaskID, given):
        statusMap = {}
        statusMap[jediTaskID] = "failed"
        statusMap[given] = given.lower()
        for key, status in statusMap.items():
            self.note(key, status)

    def note(self, key, status):
        pass
"""


def test_a_map_kept_beside_its_values_says_a_constant_put_s_value_only(tmp_path):
    """A loop over a map's items reads each put's value on an element way, and keeps the map beside them (a mapping's
    ``[*]``).  On the map's way a put says its value only where it is constants -- ``"failed"``, the store's own fact
    -- and not ``given.lower()``, whose source the element way beside follows."""
    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy: _KEPT_PROXY})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[proxy]) if isinstance(node, ast.FunctionDef) and node.name == "note")
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=[(proxy, target, "status")])
    (found,) = [one for one in parameters if one.parameter == "status"]
    (kept,) = [one for one in found.sources if one.made_empty]

    assert sorted((one.kind, one.name) for one in found.sources if not one.made_empty) == [
        ("call", "given.lower"),
        ("constant", "'failed'"),
    ]
    assert [(one.value_text, [(v.kind, v.name) for v in one.value]) for one in kept.changes] == [
        ("'failed'", [("constant", "'failed'")]),
        ("given.lower()", []),
    ]


_SPREAD_BUFFER = """
from pandaserver.taskbuffer.db_proxy_mods.job_complex_module import JobComplexModule


class TaskBuffer:
    def __init__(self):
        self.proxy = JobComplexModule()

    def storeJobs(self, jobs, user, fqans=[], userVO="atlas", toPending=False):
        params_for_bulk_insert = []
        for job in jobs:
            serNum = 0
            weight = 0.0
            priorityOffset = 0
            params_for_bulk_insert.append(
                [
                    [job, user, serNum, weight, priorityOffset, userVO, toPending],
                    {"origEsJob": False, "eventServiceInfo": None},
                    {"esIndex": None},
                ]
            )
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""

_SPREAD_PROXY = """
class JobComplexModule:
    def insertNewJob(self, job, user, serNum, weight=0.0, priorityOffset=0, userVO=None, toPending=False,
                     origEsJob=False, eventServiceInfo=None, no_late_bulk_exec=True, extracted_sqls=None):
        self.note(user, userVO, origEsJob)

    def note(self, user, userVO, origEsJob):
        pass

    def bulk_insert_new_jobs(self, arg_list):
        for args, kwargs, extra_params in arg_list:
            new_kwargs = {"no_late_bulk_exec": False, "extracted_sqls": {}}
            kwargs.update(new_kwargs)
            ret = self.insertNewJob(*args, **kwargs)  # SPREAD

    def keyed(self, job):
        params = {"job": job, "user": "me", "serNum": 3}
        self.insertNewJob(**params)  # DISPLAY

    def mixed(self, rest):
        self.insertNewJob(*rest, 5)  # MIXED

    def keys(self):
        d = {"job": 1}
        self.insertNewJob(*d)  # KEYS

    def local(self, jobs):
        params = []
        for job in jobs:
            params.append([job, "me"])
        for args in params:
            self.insertNewJob(*args)  # LOCAL

    def minus(self, job, extra):
        args = [job, "me"] - extra
        self.insertNewJob(*args)  # MINUS

    def sliced(self, job):
        whole = [job, "me", 7]
        self.insertNewJob(*whole[1:])  # SLICED

    def given(self, rest, u):
        self.insertNewJob(*rest, **{"user": u})  # GIVEN
"""

_SPREAD_PILOT = """
def update_job(req, job_id, job_status, cpu_consumption_time=None, node=None):
    pass


def update_jobs_bulk(req, job_list, harvester_id=None):
    for job_dict in job_list:
        job_id = job_dict["job_id"]
        del job_dict["job_id"]
        status = job_dict["job_status"]
        del job_dict["job_status"]
        tmp_ret = update_job(req, job_id, status, **job_dict)
"""


def _spread_parameters(tmp_path, asked: list[tuple[str, str, str]]):
    """The ParameterFroms of *asked* (file, function, parameter) over the spread shapes, as the guard slice reads them."""
    files = {
        "pandaserver/taskbuffer/TaskBuffer.py": _SPREAD_BUFFER,
        "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py": _SPREAD_PROXY,
        "pandaserver/api/v1/pilot_api.py": _SPREAD_PILOT,
    }
    modules, calls, record = _keyed_corpus(tmp_path, files)
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    wanted = [
        (file, next(node for node in ast.walk(trees[file]) if isinstance(node, ast.FunctionDef) and node.name == func), name)
        for file, func, name in asked
    ]
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=wanted)
    return {(one.owner.rpartition("::")[2], one.parameter): one for one in parameters}


def _said_sources(found, line: int) -> tuple[list, list]:
    """*found*'s sources and stops through the call at *line* (the first of their route, a stop's at)."""
    return (
        sorted((one.kind, one.name, tuple(one.steps)) for one in found.sources if one.route[:1] and one.route[0].endswith(f":{line}")),
        sorted((one.kind, one.name, one.what) for one in found.stops if one.at[:1] and one.at[0].endswith(f":{line}")),
    )


def test_a_parameter_a_spread_fills_is_the_spread_s_item(tmp_path):
    """bulk_insert_new_jobs' ``self.insertNewJob(*args, **kwargs)`` (pin s JCM 3697, its arg_list TaskBuffer's list
    displays, TB 476-478): user is ``args[1]`` and userVO ``args[5]`` -- or ``kwargs["user"]`` where args is shorter
    --, read in the caller as its arg_list's element's parts, not a stop where the spread may fill them.  A parameter
    past args' items, origEsJob, is ``args[7]`` or ``kwargs["origEsJob"]`` the same way."""
    proxy = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    found = _spread_parameters(tmp_path, [(proxy, "insertNewJob", name) for name in ("user", "userVO", "origEsJob")])

    for name, position in (("user", 1), ("userVO", 5), ("origEsJob", 7)):
        assert _said_sources(found[("insertNewJob", name)], _x_line(_SPREAD_PROXY, "# SPREAD")) == (
            sorted([("parameter", "arg_list", ("[*]", "[0]", f"[{position}]")), ("parameter", "arg_list", ("[*]", "[1]", f"[{name!r}]"))]),
            [],
        ), name


def test_a_spread_too_short_for_a_parameter_hands_it_nothing(tmp_path):
    """``for args in params: self.insertNewJob(*args)``, each element of params a display of two -- job and ``"me"``:
    user is ``"me"``, and serNum, past the display's end, is handed nothing by the spread (no source through the
    call), not a value no way reaches."""
    proxy = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    found = _spread_parameters(tmp_path, [(proxy, "insertNewJob", name) for name in ("user", "serNum")])
    local = _x_line(_SPREAD_PROXY, "# LOCAL")

    assert _said_sources(found[("insertNewJob", "user")], local) == ([("constant", "'me'", ())], [])
    assert _said_sources(found[("insertNewJob", "serNum")], local) == ([], [])


def test_a_spread_s_item_not_known_absent_stays_unread(tmp_path):
    """Where the spread is not a display the reading knows whole -- ``[job, "me"] - extra``, an operation whose
    element the reading does not take --, a part past the display's end is not known to be absent: serNum keeps the
    unread way, not nothing."""
    proxy = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    found = _spread_parameters(tmp_path, [(proxy, "insertNewJob", "serNum")])

    assert _said_sources(found[("insertNewJob", "serNum")], _x_line(_SPREAD_PROXY, "# MINUS")) == (
        [("unknown", "args[2]", ())],
        [],
    )


def test_a_parameter_a_keyword_spread_may_fill_is_its_key_s_item(tmp_path):
    """pilot_api's update_jobs_bulk hands each job's dict with ``**job_dict`` (pin s 763): cpu_consumption_time is
    the dict's item under its name, a part of the job_list element the caller is handed -- where the reading stops,
    not a stop at the spread."""
    pilot = "pandaserver/api/v1/pilot_api.py"
    found = _spread_parameters(tmp_path, [(pilot, "update_job", "cpu_consumption_time")])

    assert _said_sources(found[("update_job", "cpu_consumption_time")], _x_line(_SPREAD_PILOT, "**job_dict")) == (
        [("parameter", "job_list", ("[*]", "['cpu_consumption_time']"))],
        [],
    )


def test_a_spread_pairs_a_parameter_only_where_its_place_is_known(tmp_path):
    """``**params`` of a dict display the function spells hands each key's value and leaves the others to their
    defaults; ``*rest`` before another argument, ``*d`` of a dict display (its keys) and ``*whole[1:]`` (a slice the
    reading takes whole) place no parameter -- the spread stays where the reading stops."""
    from bamboo.codemap import calls as C
    from tests.test_codemap import _module

    proxy = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    tree = _module(_SPREAD_PROXY, proxy).tree
    attach_parents(tree)
    cls = tree.body[0]
    target = C.Target(proxy, cls.body[0], cls)

    def handed(function: str) -> dict[str, str]:
        func = next(one for one in cls.body if isinstance(one, ast.FunctionDef) and one.name == function)
        call = next(
            node
            for node in ast.walk(func)
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "insertNewJob"
        )
        return {name: ast.unparse(one) for name, one in C.spread_items(func, call, target, False).items()}

    keyed = handed("keyed")
    assert {name: keyed[name] for name in ("job", "user", "serNum", "weight", "userVO")} == {
        "job": "job",
        "user": "'me'",
        "serNum": "3",
        "weight": "0.0",
        "userVO": "None",
    }
    assert handed("mixed") == {}
    assert handed("keys") == {}
    assert handed("sliced") == {}
    # A display's item the call spells is handed as it is, its parents its own: read in the caller as written.
    given = next(one for one in cls.body if isinstance(one, ast.FunctionDef) and one.name == "given")
    call = next(
        node for node in ast.walk(given) if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "insertNewJob"
    )
    display = next(node for node in ast.walk(call) if isinstance(node, ast.Dict))
    assert ast.unparse(C.spread_items(given, call, target, False)["user"]) == "rest[1] if len(rest) > 1 else u"
    assert display.values[0].parent is display


_BULK_PROXY = '''
class JobModule:
    def insertNewJob(self, job: JobSpec, user, no_late_bulk_exec=True, extracted_sqls=None):
        sql1 = f"INSERT INTO ATLAS_PANDA.jobsDefined4 ({JobSpec.columnNames()}) "
        sql1 += JobSpec.bindValuesExpression()
        self.cur.execute(sql1 + comment, job.valuesMap())  # NEW JOB

    def bulk_insert_new_jobs(self, arg_list):
        for args, kwargs, extra_params in arg_list:
            new_kwargs = {"no_late_bulk_exec": False, "extracted_sqls": {}}
            kwargs.update(new_kwargs)
            ret = self.insertNewJob(*args, **kwargs)

    def fetch_ids(self, n):
        self.cur.execute("SELECT ATLAS_PANDA.JOBSDEFINED4_PANDAID_SEQ.nextval FROM dual", {})
        return [one for (one,) in self.cur.fetchall()]
'''

_BULK_HEAD = """
from pandaserver.taskbuffer.Specs import JobSpec
from pandaserver.taskbuffer.db_proxy_mods.job_module import JobModule


class Buffer:
    def __init__(self, proxy: JobModule):
        self.proxy = proxy
"""

#: storeJobs' shape (pin s TB 358, 476-489, 510): the key assigned on every way to the append, then the bulk run --
#: the display as long as TB's, past the cut of a put's value_text.
_BULK_SET = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user, serNum=0, weight=0.0, priorityOffset=0, userVO=None, toPending=False):
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            job.PandaID = new_ids[idx]  # SET ID
            jobOldPandaIDs = None
            params_for_bulk_insert.append(
                [
                    [job, user, serNum, weight, priorityOffset, userVO, toPending],
                    {
                        "origEsJob": False,
                        "eventServiceInfo": None,
                        "oldPandaIDs": jobOldPandaIDs,
                    },
                    {"esIndex": None},
                ]
            )
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""

#: The key never assigned before the append.
_BULK_UNSET = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""

#: One way to the append round the assignment: a locked job is appended and the turn goes on.
_BULK_SKIP = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            if job.lockedby:
                params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
                continue
            job.PandaID = new_ids[idx]  # SET ID
            params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""

#: The display's [0][0] is a job given no key; another object beside it at [0][1] is given one.
_BULK_BESIDE = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user, parents: list[JobSpec]):
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            parent = parents[idx]
            parent.PandaID = new_ids[idx]  # SET PARENT
            params_for_bulk_insert.append([[job, parent], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""


def _bulk_mark(tmp_path, caller_source: str, proxy_source: str = _BULK_PROXY):
    """insertNewJob's INSERT mark after the births, its object handed by bulk_insert_new_jobs' spread from the list
    *caller_source*'s storeJobs builds -- as test_codemap's _handed_built reads it, the modules handed to the births.
    ``(new_row, new_row_by, new_row_at)``."""
    from bamboo.codemap.models import KeyFrom
    from bamboo.codemap.panda import sqltext
    from tests.test_codemap import _MAPPED_SPECS, _records_held

    proxy = "pandaserver/taskbuffer/db_proxy_mods/job_module.py"
    caller = "pandaserver/taskbuffer/Buffer.py"
    modules, calls, record = _keyed_corpus(
        tmp_path, {"pandaserver/taskbuffer/Specs.py": _MAPPED_SPECS, proxy: proxy_source, caller: caller_source}
    )
    _s, arms, *_rest = progress.extract(modules, MAP_ID, VERSION)
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_element_types(modules)
    attributor.learn_self_attributes(modules)
    attributor.learn_table_classes(modules)
    froms: list[KeyFrom] = []
    trees = {module.rel_path: module.tree for module in modules}
    with (
        sql.across_calls(calls),
        sqltext.with_schema(None, {"jobsdefined4": frozenset({"pandaid"})}, {}),
        _records_held(modules, calls, record),
    ):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        sqlwrite.attach_key_sources(
            [], junctions + arms, calls, record, key_froms=froms, read_sites=sites,
            table_class=attributor.class_for_table, modules=modules, attributor=attributor,
        )
        ends = sqlwrite.parameter_ends(froms)
        _guards, parameters, _sets, writes, _fields = heldfrom.guard_froms(
            junctions + arms, sites, trees, calls, record, parameters=ends
        )
    sqlwrite.handed_births(froms, junctions + arms, writes, parameters, modules)
    (mark,) = {(one.new_row, one.new_row_by, one.new_row_at) for one in froms if one.owner.endswith("::insertNewJob")}
    return mark


def test_an_insert_handed_its_object_through_a_spread_is_new_where_the_key_was_put_with_it(tmp_path):
    """storeJobs gives each job its PandaID and appends it to the list bulk_insert_new_jobs runs insertNewJob over by
    ``*args`` (pin s TB 358, 476-478, 510; JCM 3697): the INSERT is new, the key given where the job was put -- read
    through the hand-on, args' ``[*][0][0]`` landing on the display's job, kwargs' item for it no way (args holds it)."""
    caller = "pandaserver/taskbuffer/Buffer.py"
    assert _bulk_mark(tmp_path, _BULK_SET) == (True, "not of its class", f"{caller}:{_x_line(_BULK_SET, '# SET ID')}")


def test_an_insert_handed_an_object_put_without_its_key_is_not_said(tmp_path):
    """The same bulk run of jobs put without a PandaID -- on no way, on one way round the assignment (a locked job
    appended and the turn gone on), or with the key given to the object beside it at ``[0][1]`` -- leaves the INSERT
    not said."""
    for name, source in (("unset", _BULK_UNSET), ("skip", _BULK_SKIP), ("beside", _BULK_BESIDE)):
        assert _bulk_mark(tmp_path / name, source)[:2] == (None, "handed in as its class"), name


#: bulk_insert_new_jobs with no merge into kwargs before the call.
_BULK_PROXY_PLAIN = _BULK_PROXY.replace("            kwargs.update(new_kwargs)\n", "")

#: A locked job is put with no positional item -- its job is kwargs' -- and given its PandaID first.
_BULK_NAMED = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            job.PandaID = new_ids[idx]  # SET ID
            if job.lockedby:
                params_for_bulk_insert.append([[], {"job": job, "user": user}, {"esIndex": None}])
            else:
                params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""

#: The same, the PandaID given only to the job put by position.
_BULK_NAMED_UNSET = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            if job.lockedby:
                params_for_bulk_insert.append([[], {"job": job, "user": user}, {"esIndex": None}])
            else:
                job.PandaID = new_ids[idx]  # SET ID
                params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""


def test_a_put_holding_no_positional_item_hands_its_mapping_s(tmp_path):
    """Two appends to the list bulk_insert_new_jobs runs over, one holding no positional item: insertNewJob's job is
    ``args[0]`` at the other and ``kwargs['job']`` at it, so each put's own item is read -- the INSERT is new where
    both jobs are given the PandaID, not said where the one put by name is not, and not said where kwargs is merged
    into on the way to the call (``kwargs.update(new_kwargs)``, JCM 3696), which may put another job there."""
    caller = "pandaserver/taskbuffer/Buffer.py"
    assert _bulk_mark(tmp_path / "named", _BULK_NAMED, _BULK_PROXY_PLAIN) == (
        True,
        "not of its class",
        f"{caller}:{_x_line(_BULK_NAMED, '# SET ID')}",
    )
    assert _bulk_mark(tmp_path / "unset", _BULK_NAMED_UNSET, _BULK_PROXY_PLAIN)[:2] == (None, "handed in as its class")
    assert _bulk_mark(tmp_path / "merged", _BULK_NAMED)[:2] == (None, "handed in as its class")


#: The jobs put in a list of pairs, handed to a function putting each pair's parts in the list run over.
_BULK_TWICE = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        new_ids = self.proxy.fetch_ids(len(jobs))
        job_pairs = []
        for idx, job in enumerate(jobs):
            job.PandaID = new_ids[idx]  # SET ID
            job_pairs.append([job, user])
        self.insert_pairs(job_pairs)

    def insert_pairs(self, job_pairs):
        params_for_bulk_insert = []
        for pair in job_pairs:
            params_for_bulk_insert.append([[pair[0], pair[1]], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""


def test_an_object_put_by_a_part_of_what_its_function_was_handed_is_read_where_that_part_was_put(tmp_path):
    """insert_pairs puts each pair's ``pair[0]`` where bulk_insert_new_jobs' ``args[0]`` is taken: the job is read
    on in the pairs storeJobs put, given its PandaID before the append -- two hand-ons."""
    caller = "pandaserver/taskbuffer/Buffer.py"
    assert _bulk_mark(tmp_path, _BULK_TWICE) == (True, "not of its class", f"{caller}:{_x_line(_BULK_TWICE, '# SET ID')}")


#: The key cleared on each job in an earlier loop, then given again in the turn putting it.
_BULK_CLEARED = _BULK_HEAD + """
    def storeJobs(self, jobs: list[JobSpec], user):
        for job in jobs:
            job.PandaID = None  # CLEARED
        new_ids = self.proxy.fetch_ids(len(jobs))
        params_for_bulk_insert = []
        for idx, job in enumerate(jobs):
            job.PandaID = new_ids[idx]  # SET ID
            params_for_bulk_insert.append([[job, user], {"origEsJob": False}, {"esIndex": None}])
        self.proxy.bulk_insert_new_jobs(params_for_bulk_insert)
"""


def test_an_insert_handed_its_object_through_a_spread_is_new_where_the_key_reaching_the_put_was_given(tmp_path):
    """An assignment of the key that reaches no put -- the earlier loop's ``job.PandaID = None``, overwritten by the
    turn's own -- is not where the INSERT's key was given."""
    caller = "pandaserver/taskbuffer/Buffer.py"
    assert _bulk_mark(tmp_path, _BULK_CLEARED) == (
        True,
        "not of its class",
        f"{caller}:{_x_line(_BULK_CLEARED, '# SET ID')}",
    )


def test_a_display_a_route_hands_decides_what_its_length_decides():
    """A route's display (calls.Displayed) against a container: its length decides, its items never -- and the
    evaluator reads every display as a list, so the other's kind is not known.  ``labels != []`` on copyArchive
    718's ``["managed", "test"]`` is true; ``[]`` against ``[]`` is left open (``()`` reads as ``[]`` too); a set
    display is never empty; containment in a display spelling an item is left open, in an empty one false."""
    from bamboo.codemap import pathcond
    from bamboo.codemap.calls import _displayed

    def decided(test: str, handed: str) -> object:
        got = pathcond.decided(ast.parse(test, mode="eval").body, {"labels": _displayed(ast.parse(handed, mode="eval").body)})
        return "open" if got is pathcond.UNDECIDED else got

    assert [
        decided(test, handed)
        for test, handed in (
            ("labels != []", "['managed', 'test']"),
            ("labels != []", "('managed',)"),
            ("[] != labels", "['managed']"),
            ("labels != []", "[]"),
            ("labels == ['a']", "['managed', 'test']"),
            ("labels == ['a', 'b']", "['managed', 'test']"),
            ("labels == []", "{'a'}"),
            ("labels == {'x', 'y', 'z'}", "{'a', 'b'}"),
            ("'test' in labels", "['managed', 'test']"),
            ("'test' in labels", "[]"),
            ("'test' not in labels", "[]"),
        )
    ] == [True, True, True, "open", False, "open", False, "open", "open", False, True]


_LABELLED_LOCK = (
    "def lock(cur, statList, labels, clouds):\n"
    "    varMap = {}\n"
    "    stat_names, stat_map = get_sql_IN_bind_variables(statList, prefix=':stat')\n"
    "    sql = f'SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus IN ({stat_names}) '\n"
    "    varMap.update(stat_map)\n"
    "    if labels != []:\n"
    "        label_names, label_map = get_sql_IN_bind_variables(labels, prefix=':label')\n"
    "        sql += f'AND prodSourceLabel IN ({label_names}) '\n"
    "        varMap.update(label_map)\n"
    "    if clouds != []:\n"
    "        cloud_names, cloud_map = get_sql_IN_bind_variables(clouds, prefix=':cloud')\n"
    "        sql += f'AND cloud IN ({cloud_names}) '\n"
    "        varMap.update(cloud_map)\n"
    "    cur.execute(sql, varMap)\n"
)


def test_a_route_handing_a_list_of_labels_restricts_the_rows_to_them(tmp_path):
    """lockJobsForReassign's shape (pin s JSM 776-847): ``prodSourceLabel IN (labels)`` is built under ``if labels !=
    []``.  copyArchive 718 hands ``["managed", "test"]`` and 765 ``["managed"]``: on each route the term is built on
    every run, so the route's rows hold one of its labels -- a user job's is refused there (AZ-4).  The cloud term,
    under ``clouds != []`` with ``[]`` handed, is left open and asks no value."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution
    from tests.test_codemap_calls import PACKAGE, _tree

    main = (
        "from pkg.db import lock\n\n"
        "def run(cur):\n"
        "    lock(cur, ['defined'], ['managed', 'test'], [])\n"
        "    lock(cur, ['activated'], ['managed'], [])\n"
    )
    roots = _tree(tmp_path, db=_LABELLED_LOCK, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", _LABELLED_LOCK), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    by_chain = {tuple(one.chain): one for one in statement.call_readings}
    both, managed = by_chain[("pkg/main.py:4",)], by_chain[("pkg/main.py:5",)]
    assert both.restricts == [
        "jobsDefined4.jobStatus=defined",
        "jobsDefined4.prodSourceLabel=managed",
        "jobsDefined4.prodSourceLabel=test",
    ]
    assert managed.restricts == ["jobsDefined4.jobStatus=activated", "jobsDefined4.prodSourceLabel=managed"]
    for one in (both, managed):
        assert [tree.entry for tree in one.condition_trees] == [
            "jobStatus IN (:stat__in@5)",
            f"prodSourceLabel IN (:label__in@{_x_line(_LABELLED_LOCK, 'varMap.update(label_map)')})",
        ]


_SPELLED_COUNTER = (
    "def flagged(cur, labels):\n"
    "    sql = \"SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus='defined' \"\n"
    "    if labels != []:\n"
    "        sql += \"AND prodSourceLabel='managed' \"\n"
    "    cur.execute(sql, {})\n"
    "\n"
    "def grow(cur, labels, extra):\n"
    "    out = labels\n"
    "    for one in extra:\n"
    "        out.append(one)\n"
    "    sql = \"SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus='defined' \"\n"
    "    if labels is not None and out == ['w', 'x', 'y', 'z']:\n"
    "        sql += \"AND prodSourceLabel='managed' \"\n"
    "    cur.execute(sql, {})\n"
    "\n"
    "def joined(cur, labels):\n"
    "    both = labels + ['user']\n"
    "    sql = \"SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus='defined' \"\n"
    "    if labels is not None and both == ['x', 'y', 'z']:\n"
    "        sql += \"AND prodSourceLabel='managed' \"\n"
    "    cur.execute(sql, {})\n"
    "\n"
    "def same(cur, labels):\n"
    "    sql = \"SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus='defined' \"\n"
    "    if labels == ['x', 'y']:\n"
    "        sql += \"AND prodSourceLabel='managed' \"\n"
    "    cur.execute(sql, {})\n"
)


def test_a_route_s_display_once_changed_or_of_the_same_length_leaves_the_test_open(tmp_path):
    """Only a display as the route hands it has a known length, whether or not it reaches the text: ``labels !=
    []`` on ``["managed"]`` decides the term in where the name only decides a test.  A display appended to in a loop
    -- one item for its passes, which may be two --, a display joined to another list, and a display against a
    list of its own length (its items decide) leave the test open: the term is built on some runs, not restricting
    the rows."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution
    from tests.test_codemap_calls import PACKAGE, _tree

    main = (
        "from pkg.db import flagged, grow, joined, same\n\n"
        "def run(cur, extra):\n"
        "    flagged(cur, ['managed'])\n"
        "    grow(cur, ['managed', 'test'], extra)\n"
        "    joined(cur, ['managed'])\n"
        "    same(cur, ['managed', 'test'])\n"
    )
    roots = _tree(tmp_path, db=_SPELLED_COUNTER, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", _SPELLED_COUNTER), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    said = {}
    for (owner, _line), statement in side.statements.items():
        (route,) = statement.call_readings
        said[owner.rpartition("::")[2]] = (
            route.as_statement or "jobsDefined4.prodSourceLabel=managed" in route.selects,
            "jobsDefined4.prodSourceLabel=managed" in route.restricts,
        )
    assert said == {"flagged": (True, True), "grow": (True, False), "joined": (True, False), "same": (True, False)}


_ROUTED_LOCK = """
class JobModule:
    def lockJobsForReassign(self, statList, useJEDI=False, getEventService=False):
        if not useJEDI:
            sql = "SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 "
        elif getEventService:
            sql = "SELECT PandaID,lockedby,eventService,attemptNr,computingSite FROM ATLAS_PANDA.jobsDefined4 "
        else:
            sql = "SELECT PandaID,lockedby FROM ATLAS_PANDA.jobsDefined4 "
        sql += "WHERE jobStatus=:s "
        self.cur.execute(sql, {":s": statList})
        resList = self.cur.fetchall()
        return True, resList
"""

#: copyArchive 785's shape: the rows back from a route handing ``useJEDI`` and ``getEventService`` true.
_ROUTED_ARCHIVE = """
from pandaserver.taskbuffer.db_proxy_mods.job_module import JobModule


class Archive:
    def __init__(self, proxy: JobModule):
        self.proxy = proxy

    def main(self):
        status, res = self.proxy.lockJobsForReassign("activated", True, True)
        for (pandaID, lockedby, eventService, attemptNr, computingSite) in res:
            self.note(computingSite)

    def note(self, value):
        pass
"""

_ROUTED_ENTITY = """
def getHS06sec(startTime, corePower):
    return startTime * corePower


class EntityModule:
    def setHS06sec(self, pandaID, inActive=False):
        sqlJ = "SELECT jediTaskID,startTime,computingSite "
        if inActive:
            sqlJ += "FROM ATLAS_PANDA.jobsActive4 "
        else:
            sqlJ += "FROM ATLAS_PANDA.jobsArchived4 "
        sqlJ += "WHERE PandaID=:PandaID"
        self.cur.execute(sqlJ, {":PandaID": pandaID})
        resJ = self.cur.fetchone()
        jediTaskID, startTime, computingSite = resJ
        hs06sec = getHS06sec(startTime, 10)
        return hs06sec
"""

#: JCM 1497's shape: setHS06sec run with ``inActive`` true, what it made of its rows returned.
_ROUTED_ARCHIVE_JOB = """
from pandaserver.taskbuffer.db_proxy_mods.entity_module import EntityModule


class Archive:
    def __init__(self, entity: EntityModule):
        self.entity = entity

    def main(self, pandaID):
        hs06sec = self.entity.setHS06sec(pandaID, inActive=True)
        self.note(hs06sec)

    def note(self, value):
        pass
"""



def _routed_rows(tmp_path, proxy_source: str, caller_source: str, proxy: str = "job_module"):
    """The rows sources of ``Archive.note``'s ``value``: ``(column, column_unread, through's gives)``."""
    proxy_rel = f"pandaserver/taskbuffer/db_proxy_mods/{proxy}.py"
    caller = "pandaserver/daemons/scripts/copyArchive.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy_rel: proxy_source, caller: caller_source})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}
    target = next(node for node in ast.walk(trees[caller]) if isinstance(node, ast.FunctionDef) and node.name == "note")
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=[(caller, target, "value")])
    (found,) = [one for one in parameters if one.parameter == "value"]
    return [
        (one.column, one.column_unread, [through.gives for through in one.through])
        for one in found.sources
        if one.kind == "rows"
    ]


def test_a_row_item_read_after_a_route_is_chosen_over_that_route_s_select_lists(tmp_path):
    """copyArchive 785 / 816 (AZ-5): lockJobsForReassign's three select lists differ at item 4, but the route --
    ``useJEDI`` and ``getEventService`` true -- runs only the one with ``computingSite`` there."""
    assert _routed_rows(tmp_path, _ROUTED_LOCK, _ROUTED_ARCHIVE) == [("jobsdefined4.computingsite", "", [])]


def test_a_value_made_from_a_row_item_and_returned_through_a_route_is_that_route_s_column(tmp_path):
    """setHS06sec's shape: the item taken and computed inside (getHS06sec), the value returned at JCM 1497's call,
    ``inActive`` true -- a value made from ``jobsactive4.starttime``, not the archived table's or either."""
    assert _routed_rows(tmp_path, _ROUTED_ENTITY, _ROUTED_ARCHIVE_JOB, "entity_module") == [
        ("jobsactive4.starttime", "", ["computed"])
    ]


def test_a_route_leaving_its_statement_no_run_reads_the_item_over_every_run(tmp_path, monkeypatch):
    """A route whose constants leave the statement no run has no list of its own: where it agrees with the way, the
    item is read over every run as before -- the texts differ -- not over none, nor over another agreeing route's
    lists alone.  (The way's own reading drops such a route's rows where it reads the same constants; this is the
    case where it does not.)"""
    real = sqlwrite._Filled._routes

    def none_run(self):
        found = real(self)
        noted = f"pandaserver/daemons/scripts/copyArchive.py:{_x_line(_ROUTED_ARCHIVE, 'self.note(computingSite)')}"
        return [(chain, dict.fromkeys(lists, ())) for chain, lists in found] + [
            (chain + (noted,), lists) for chain, lists in found
        ]

    monkeypatch.setattr(sqlwrite._Filled, "_routes", none_run)
    assert _routed_rows(tmp_path, _ROUTED_LOCK, _ROUTED_ARCHIVE) == [("", "texts differ", [])]


def test_routes_agreeing_with_a_way_join_their_select_lists(tmp_path, monkeypatch):
    """Two routes whose chains agree with the way's -- one a part of the other -- each running one of the lists: the
    item is read over both, never one of them."""
    real = sqlwrite._Filled._routes

    def two(self):
        found = real(self)
        if not found:
            return found
        (chain, lists), *_rest = found
        every = {name: self.items(next(site for site in self.sites if site.name == name)) for name in lists}
        short = {name: tuple(one for one in held if len(one) == 2) for name, held in every.items()}
        long = {name: tuple(one for one in held if len(one) == 5) for name, held in every.items()}
        noted = f"pandaserver/daemons/scripts/copyArchive.py:{_x_line(_ROUTED_ARCHIVE, 'self.note(computingSite)')}"
        return [(chain, long), (chain + (noted,), short)]

    monkeypatch.setattr(sqlwrite._Filled, "_routes", two)
    assert _routed_rows(tmp_path, _ROUTED_LOCK, _ROUTED_ARCHIVE) == [("", "texts differ", [])]


_ROUTED_MAP = """
class MiscModule:
    def getDispatchDatasetsPerUser(self, onlyActive):
        if onlyActive:
            sql = "SELECT prodUserName,jediTaskID FROM ATLAS_PANDA.jobsActive4 "
        else:
            sql = "SELECT prodUserName,jediTaskID FROM ATLAS_PANDA.jobsArchived4 "
        self.cur.execute(sql + "WHERE vo=:vo", {":vo": "atlas"})
        resJ = self.cur.fetchall()
        userDispMap = {}
        for prodUserName, jediTaskID in resJ:
            userDispMap[prodUserName] = jediTaskID
        return userDispMap
"""

#: AtlasAnalWatchDog 154's shape: the map of the rows' items a route handing ``onlyActive`` true returns.
_ROUTED_MAP_CALLER = """
from pandaserver.taskbuffer.db_proxy_mods.misc_module import MiscModule


class Archive:
    def __init__(self, misc: MiscModule):
        self.misc = misc

    def main(self):
        dispUserTasks = self.misc.getDispatchDatasetsPerUser(True)
        for userName, task in dispUserTasks.items():
            self.note(task)

    def note(self, value):
        pass
"""


def test_a_row_item_put_in_a_map_its_function_returns_is_chosen_over_the_route_s_lists(tmp_path):
    """getDispatchDatasetsPerUser's shape (AtlasAnalWatchDog 154): the items taken in the function and put in the map
    it returns -- the caller reads them back off the map's puts, not through the call's return alone -- are chosen
    over the lists the route's ``onlyActive`` true runs: ``jobsactive4``'s."""
    assert _routed_rows(tmp_path, _ROUTED_MAP, _ROUTED_MAP_CALLER, "misc_module") == [("jobsactive4.jeditaskid", "", [])]


def test_a_route_s_select_list_every_run_s_reading_joins_away_is_its_own(tmp_path, monkeypatch):
    """A route's reading forks less than every run's and may spell a list every run's does not -- lockJobsForReassign
    on pin s: two tables by two lists at copyArchive 785, three lists over every run.  An item taken after the route is
    chosen over the route's own lists, those every run's would not name."""
    from bamboo.codemap.panda import sqltext

    real = sqlwrite._Filled._routes
    other = (
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsactive4", "pandaid"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsactive4", "lockedby"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsactive4", "eventservice"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsactive4", "attemptnr"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsactive4", "computingsite"),
    )

    def elsewhere(self):
        return [(chain, dict.fromkeys(lists, (other,))) for chain, lists in real(self)]

    monkeypatch.setattr(sqlwrite._Filled, "_routes", elsewhere)
    assert _routed_rows(tmp_path, _ROUTED_LOCK, _ROUTED_ARCHIVE) == [("jobsactive4.computingsite", "", [])]


def test_a_route_spelling_a_list_every_run_s_does_not_leaves_an_item_taken_inside_as_it_is(tmp_path, monkeypatch):
    """setHS06sec's shape, the item taken in the function: where the route it came back by spells a list every
    run's reading does not, that list's column at the item is not known (the texts are every run's), so the item is
    read as it was -- the texts differ -- not over the route's other list alone."""
    from bamboo.codemap.panda import sqltext

    real = sqlwrite._Filled._routes
    unseen = (
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsdefined4", "jeditaskid"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsdefined4", "starttime"),
        sqltext.SelectItem(sqltext.ITEM_COLUMN, "jobsdefined4", "computingsite"),
    )

    def partly(self):
        found = real(self)
        return [(chain, {name: (*held, unseen) for name, held in lists.items()}) for chain, lists in found]

    monkeypatch.setattr(sqlwrite._Filled, "_routes", partly)
    assert _routed_rows(tmp_path, _ROUTED_ENTITY, _ROUTED_ARCHIVE_JOB, "entity_module") == [
        ("", "texts differ", ["computed"])
    ]


_ROUTED_PRINTS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def state_of(self, inActive):
        if inActive:
            sql = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s"
        else:
            sql = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsArchived4 WHERE jobStatus=:s"
        self.cur.execute(sql, {":s": "running"})
        res = self.cur.fetchone()
        pandaID, jobStatus = res
        return jobStatus

    def show(self):
        tmp_log = LogWrapper(_logger, "<show>")
        state = self.state_of(True)
        tmp_log.debug(f"state {state}")  # R1
"""


def test_a_message_hole_printing_an_item_its_callee_returned_by_a_route_is_that_route_s_column(tmp_path):
    """A print's hole (the binding a message reads, keycolumns' reading): the item taken in the callee and returned by a
    route handing ``inActive`` true is ``jobsActive4``'s ``jobStatus`` -- not the texts' two tables'."""
    from tests.test_codemap_runs import PROXY, SPEC, _build, _line

    fragment = _build(tmp_path, [], read_rows=True, spec=SPEC, proxy=PROXY, rows=_ROUTED_PRINTS)
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.show")]
    (hole,) = [hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "state"]
    assert (hole.line, hole.columns, [stop.what for stop in hole.stops if stop.kind == "row_item"]) == (
        _line(_ROUTED_PRINTS, "R1"),
        ["JobSpec.jobStatus"],
        [],
    )


_ROUTED_TABLE_PRINTS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def lock(self, statList, getEventService):
        if statList[0] == "defined":
            table = "ATLAS_PANDA.jobsDefined4"
        else:
            table = "ATLAS_PANDA.jobsActive4"
        if getEventService:
            sql = f"SELECT PandaID,jobStatus FROM {table} WHERE jobStatus=:s"
        else:
            sql = f"SELECT PandaID FROM {table} WHERE jobStatus=:s"
        self.cur.execute(sql, {":s": statList[0]})
        res = self.cur.fetchall()
        return True, res

    def show(self):
        tmp_log = LogWrapper(_logger, "<show>")
        status, res = self.lock(["activated"], True)
        for pandaID, state in res:
            tmp_log.debug(f"state {state}")  # T1
"""


def test_a_message_hole_printing_an_item_the_route_s_tables_both_hold_is_their_attribute(tmp_path):
    """copyArchive 800 / 832's shape (AZ-5, ``computingSite`` there): the route (``getEventService`` true) runs the
    lists holding a second item, of either table -- the table picked by the statuses' items, open on the route.  The
    print's hole is the attribute both tables' column is, ``JobSpec.jobStatus``: the texts it is named from are the
    route's lists', not every run's, one of which has no second item."""
    from bamboo.codemap.models import EntityNode
    from tests.test_codemap_runs import ENTITIES, PROXY, SPEC, _build, _line

    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    fragment = _build(
        tmp_path, [], entities=[*ENTITIES, defined], read_rows=True, spec=SPEC, proxy=PROXY, rows=_ROUTED_TABLE_PRINTS
    )
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.show")]
    (hole,) = [hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "state"]
    assert (hole.line, hole.columns, [stop.what for stop in hole.stops if stop.kind == "row_item"]) == (
        _line(_ROUTED_TABLE_PRINTS, "T1"),
        ["JobSpec.jobStatus"],
        [],
    )


_ROUTED_INSIDE_PRINTS = """\
from pandacommon.pandalogger.LogWrapper import LogWrapper

from pkg.proxy import DBProxy

_logger = None


class Rows(DBProxy):
    def state_of(self, statList, archived):
        if statList[0] == "defined":
            table = "ATLAS_PANDA.jobsDefined4"
        elif archived:
            table = "ATLAS_PANDA.jobsArchived4"
        else:
            table = "ATLAS_PANDA.jobsActive4"
        self.cur.execute(f"SELECT PandaID,jobStatus FROM {table} WHERE jobStatus=:s", {":s": statList[0]})
        res = self.cur.fetchone()
        pandaID, jobStatus = res
        return jobStatus

    def show(self):
        tmp_log = LogWrapper(_logger, "<show>")
        state = self.state_of(["activated"], False)
        tmp_log.debug(f"state {state}")  # I1
"""


def test_an_item_taken_inside_and_returned_by_a_route_over_two_tables_is_their_attribute(tmp_path):
    """The item taken in the callee, over three tables every run may read -- jobsArchived4 among them, which no class
    holds here --, comes back by a route (``archived`` false) reading two, jobsDefined4 and jobsActive4: the texts
    the print's hole is named from are those two's, ``JobSpec.jobStatus``, not every run's three."""
    from bamboo.codemap.models import EntityNode
    from tests.test_codemap_runs import ENTITIES, PROXY, SPEC, _build, _line

    defined = EntityNode(name="jobsdefined4", map_id="m", derived_from="v", spec_class="JobSpec", tables=["jobsDefined4"])
    fragment = _build(
        tmp_path, [], entities=[*ENTITIES, defined], read_rows=True, spec=SPEC, proxy=PROXY, rows=_ROUTED_INSIDE_PRINTS
    )
    (node,) = [one for one in fragment.function_prints if one.owner.endswith("Rows.show")]
    (hole,) = [hole for st in node.statements for row in st.rows for hole in row.holes if hole.expression == "state"]
    assert (hole.line, hole.columns, [stop.what for stop in hole.stops if stop.kind == "row_item"]) == (
        _line(_ROUTED_INSIDE_PRINTS, "I1"),
        ["JobSpec.jobStatus"],
        [],
    )


#: P87's shape, pin s: TaskBuffer.storeJobs whole (206-558) -- insertNewJob at 455 under ``if not bulk_job_insert:``,
#: bulk_insert_new_jobs at 510 under ``if bulk_job_insert:`` --, the proxy from ``self.proxyPool.get()`` (DBProxyPool,
#: OraDBProxy's DBProxy over JobComplexModule as there), JobGenerator's submit (829-863, the call at 845 handing
#: ``bulk_job_insert=True``) and job_api.submit's call (742, no flag handed).  bulk_insert_new_jobs is pin s's
#: 3670-3697, ending at its call into insertNewJob; insertNewJob keeps its parameters and the job's statement run under
#: ``if no_late_bulk_exec:`` or stored under ``elif extracted_sqls is not None:`` (3198-3202), and reads a row as
#: 3168 does.
_P87_BUFFER = """\
import re
import traceback
from typing import Any

from pandaserver.taskbuffer.DBProxyPool import DBProxyPool
from pandaserver.taskbuffer.JobSpec import JobSpec


class TaskBuffer:
    proxyPool: DBProxyPool

    # store Jobs into DB
    def storeJobs(
        self,
        jobs: list[JobSpec],
        user: str | None,
        joinThr: bool = False,
        fqans: list[str] = [],
        hostname: str = "",
        checkSpecialHandling: bool = True,
        toPending: bool = False,
        oldPandaIDs: list[list[int]] | None = None,
        relationType: str | None = None,
        userVO: str = "atlas",
        esJobsetMap: dict[Any, Any] | None = None,
        getEsJobsetMap: bool = False,
        unprocessedMap: dict[Any, Any] | None = None,
        bulk_job_insert: bool = False,
        trust_user: bool = False,
    ) -> Any:
        try:
            tmpLog = LogWrapper(_logger, f"storeJobs <{CoreUtils.clean_user_id(user)} nJobs={len(jobs)}>")
            tmpLog.debug(f"start toPending={toPending}")
            # check quota for priority calculation
            weight = 0.0
            userJobID = -1
            userJobsetID: int | None = -1
            userStatus = True
            priorityOffset = 0
            userCountry = None
            siteMapper = self.get_site_mapper()

            # check ban user
            if not trust_user and len(jobs) > 0:
                # get DB proxy
                with self.proxyPool.get() as proxy:
                    # check user status
                    tmpStatus = proxy.checkBanUser(user, jobs[0].prodSourceLabel)
                # return if DN is blocked
                if not tmpStatus:
                    tmpLog.debug(f"end 1 since DN {user} is blocked")
                    if getEsJobsetMap:
                        return [], None, unprocessedMap
                    return []

            tmpLog.debug("checked ban user")
            # set parameters for user jobs
            if (
                len(jobs) > 0
                and (jobs[0].prodSourceLabel in JobUtils.analy_sources + JobUtils.list_ptest_prod_sources)
                and (not jobs[0].processingType in ["merge", "unmerge"])
            ):
                # get DB proxy
                with self.proxyPool.get() as proxy:
                    # get JobID and status
                    userJobID, userJobsetID, userStatus = proxy.getUserParameter(
                        user,
                        jobs[0].jobDefinitionID,  # type: ignore[arg-type]  # the id is a column, which is declared optional
                        jobs[0].jobsetID,
                    )

                # extract country group
                for tmpFQAN in fqans:
                    match = re.search("^/atlas/([^/]+)/", tmpFQAN)
                    if match is not None:
                        tmpCountry = match.group(1)
                        # use country code or usatlas
                        if len(tmpCountry) == 2:
                            userCountry = tmpCountry
                            break
                        # usatlas
                        if tmpCountry in ["usatlas"]:
                            userCountry = "us"
                            break
            tmpLog.debug("set user job parameters")

            # return if DN is blocked
            if not userStatus:
                tmpLog.debug(f"end 2 since {user} DN is blocked")
                if getEsJobsetMap:
                    return [], None, unprocessedMap
                return []
            # extract VO
            for tmpFQAN in fqans:
                match = re.search("^/([^/]+)/", tmpFQAN)
                if match is not None:
                    userVO = match.group(1)
                    break

            # get number of jobs currently in PandaDB
            serNum = 0
            userDefinedWG = False
            validWorkingGroup = False
            usingBuild = False
            withProdRole = False
            workingGroup = None
            prio_reduction = True
            if len(jobs) > 0 and (jobs[0].prodSourceLabel in JobUtils.analy_sources) and (not jobs[0].processingType in ["merge", "unmerge"]):
                # extract user's working group from FQANs
                userWorkingGroupList = []
                for tmpFQAN in fqans:
                    match = re.search("/([^/]+)/Role=production", tmpFQAN)
                    if match is not None:
                        userWorkingGroupList.append(match.group(1))
                # check workingGroup
                if jobs[0].workingGroup not in ["", None, "NULL"]:
                    userDefinedWG = True
                    # check with FQANs
                    if jobs[0].workingGroup in userWorkingGroupList:
                        validWorkingGroup = True
                # using build for analysis
                if jobs[0].prodSourceLabel == "panda":
                    usingBuild = True
                # get priority parameters for user
                (
                    withProdRole,
                    workingGroup,
                    priorityOffset,
                    serNum,
                    weight,
                    prio_reduction,
                ) = self.getPrioParameters(jobs, user, fqans, userDefinedWG, validWorkingGroup)
                tmpLog.debug(f"workingGroup={jobs[0].workingGroup} serNum={serNum} weight={weight} pOffset={priorityOffset} reduction={prio_reduction}")
            tmpLog.debug("got prio parameters")
            # get DB proxy
            with self.proxyPool.get() as proxy:
                tmpLog.debug("got proxy")
                # get total number of files
                totalNumFiles = 0
                for job in jobs:
                    totalNumFiles += len(job.Files)
                # bulk fetch PandaIDs
                new_panda_ids = proxy.bulk_fetch_panda_ids(len(jobs))
                tmpLog.debug("got PandaIDs")
                # bulk fetch fileIDs
                fileIDPool = []
                if totalNumFiles > 0:
                    fileIDPool = sorted(proxy.bulkFetchFileIDsPanda(totalNumFiles))
                # loop over all jobs
                ret = []
                newJobs = []
                if esJobsetMap is None:
                    esJobsetMap = {}
                try:
                    tmpLog.debug(f"jediTaskID={jobs[0].jediTaskID} len(esJobsetMap)={len(esJobsetMap)} nJobs={len(jobs)}")
                except Exception:
                    pass
                job_ret_list = []
                params_for_bulk_insert = []
                special_handling_list = []
                num_original_event_service_jobs = 0
                for idxJob, job in enumerate(jobs):
                    # set PandaID
                    job.PandaID = new_panda_ids[idxJob]
                    # set JobID. keep original JobID when retry
                    if (
                        userJobID != -1
                        and job.prodSourceLabel in JobUtils.analy_sources
                        and (job.attemptNr in [0, "0", "NULL"] or (job.jobExecutionID not in [0, "0", "NULL"]) or job.lockedby == "jedi")
                        and (not jobs[0].processingType in ["merge", "unmerge"])
                    ):
                        job.jobDefinitionID = userJobID
                    # set jobsetID
                    if job.prodSourceLabel in JobUtils.analy_sources + JobUtils.list_ptest_prod_sources:
                        job.jobsetID = userJobsetID
                    # set relocation flag
                    if job.computingSite != "NULL" and job.relocationFlag != 2:
                        job.relocationFlag = 1
                    # protection agains empty jobParameters
                    if job.jobParameters in ["", None, "NULL"]:
                        job.jobParameters = " "
                    # set country group and nJobs (=taskID)
                    if job.prodSourceLabel in JobUtils.analy_sources:
                        if job.lockedby != "jedi":
                            job.countryGroup = userCountry
                        # set workingGroup
                        if not validWorkingGroup:
                            if withProdRole:
                                # set country group if submitted with production role
                                job.workingGroup = workingGroup
                            else:
                                if userDefinedWG:
                                    # reset invalid working group
                                    job.workingGroup = None
                        # set nJobs (=taskID)
                        if usingBuild:
                            tmpNumBuild = 1
                            tmpNunRun = len(jobs) - 1
                        else:
                            tmpNumBuild = 0
                            tmpNunRun = len(jobs)
                        # encode
                        job.taskID = tmpNumBuild + (tmpNunRun << 1)
                    # set hostname
                    if hostname != "":
                        job.creationHost = hostname

                    # process and set the job_label
                    if not job.job_label or job.job_label not in (
                        JobUtils.PROD_PS,
                        JobUtils.ANALY_PS,
                    ):
                        tmpSiteSpec = siteMapper.getSite(job.computingSite)
                        queue_type = tmpSiteSpec.type
                        if queue_type == "analysis":
                            job.job_label = JobUtils.ANALY_PS
                        elif queue_type == "production":
                            job.job_label = JobUtils.PROD_PS
                        elif queue_type == "unified":
                            if job.prodSourceLabel in JobUtils.analy_sources:
                                job.job_label = JobUtils.ANALY_PS
                            else:
                                # set production as default if not specified and neutral prodsourcelabel
                                job.job_label = JobUtils.PROD_PS
                        else:  # e.g. type = special
                            job.job_label = JobUtils.PROD_PS

                    # extract file info, change specialHandling for event service
                    origSH = job.specialHandling
                    (
                        eventServiceInfo,
                        job.specialHandling,
                        esIndex,
                    ) = EventServiceUtils.decodeFileInfo(job.specialHandling)
                    origEsJob = False
                    if eventServiceInfo != {}:
                        # set jobsetID
                        if esIndex in esJobsetMap:
                            job.jobsetID = esJobsetMap[esIndex]
                        else:
                            origEsJob = True
                            num_original_event_service_jobs += 1
                            esJobsetMap[esIndex] = None
                        # sort files since file order is important for positional event number
                        job.sortFiles()
                    if oldPandaIDs is not None and len(oldPandaIDs) > idxJob:
                        jobOldPandaIDs = oldPandaIDs[idxJob]
                    else:
                        jobOldPandaIDs = None
                    # check events for jumbo jobs
                    isOK = True
                    if EventServiceUtils.isJumboJob(job):
                        hasReadyEvents = proxy.hasReadyEvents(job.jediTaskID)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                        if hasReadyEvents is False:
                            isOK = False
                    # insert job to DB
                    if not isOK:
                        # skip since there is no ready event
                        job.PandaID = None
                    if not bulk_job_insert:
                        tmp_ret_i = proxy.insertNewJob(
                            job,
                            user,
                            serNum,
                            weight,
                            priorityOffset,
                            userVO,
                            toPending,
                            origEsJob,
                            eventServiceInfo,
                            oldPandaIDs=jobOldPandaIDs,
                            relationType=relationType,
                            fileIDPool=fileIDPool,
                            origSpecialHandling=origSH,
                            unprocessedMap=unprocessedMap,
                            prio_reduction=prio_reduction,
                        )
                        if unprocessedMap is not None:
                            tmp_ret_i, unprocessedMap = tmp_ret_i
                    else:
                        # keep parameters for late bulk execution
                        params_for_bulk_insert.append(
                            [
                                [job, user, serNum, weight, priorityOffset, userVO, toPending],
                                {
                                    "origEsJob": origEsJob,
                                    "eventServiceInfo": eventServiceInfo,
                                    "oldPandaIDs": jobOldPandaIDs,
                                    "relationType": relationType,
                                    "fileIDPool": fileIDPool,
                                    "origSpecialHandling": origSH,
                                    "unprocessedMap": unprocessedMap,
                                    "prio_reduction": prio_reduction,
                                },
                                {"esIndex": esIndex},
                            ]
                        )
                        special_handling_list.append(origSH)
                        tmp_ret_i = True
                    if tmp_ret_i and origEsJob and not bulk_job_insert:
                        # mapping of jobsetID for event service
                        esJobsetMap[esIndex] = job.jobsetID
                    job_ret_list.append([job, tmp_ret_i])
                    serNum += 1
                    try:
                        fileIDPool = fileIDPool[len(job.Files) :]
                    except Exception:
                        fileIDPool = []
                # bulk insert
                if bulk_job_insert:
                    # get jobset IDs for event service jobs
                    if num_original_event_service_jobs > 0:
                        new_jobset_ids = proxy.bulk_fetch_panda_ids(num_original_event_service_jobs)
                    else:
                        new_jobset_ids = []
                    tmp_ret, job_ret_list, es_jobset_map = proxy.bulk_insert_new_jobs(
                        jobs[0].jediTaskID,  # type: ignore[arg-type]  # the id is a column, which is declared optional
                        params_for_bulk_insert,
                        new_jobset_ids,
                        special_handling_list,
                    )
                    if not tmp_ret:
                        raise RuntimeError("bulk job insert failed")
                    # update esJobsetMap
                    esJobsetMap.update(es_jobset_map)

                # check returns
                for job, tmp_ret_i in job_ret_list:
                    if not tmp_ret_i:
                        # reset if failed
                        job.PandaID = None
                    else:
                        # append
                        newJobs.append(job)
                    if job.prodSourceLabel in JobUtils.analy_sources + JobUtils.list_ptest_prod_sources:
                        ret.append((job.PandaID, job.jobDefinitionID, {"jobsetID": job.jobsetID}))
                    else:
                        ret.append((job.PandaID, job.jobDefinitionID, job.jobName))
            # set up dataset
            if not toPending:
                if joinThr:
                    thr = Setupper(
                        self,
                        newJobs,
                    )
                    thr.start()
                    thr.join()
                else:
                    # cannot use 'thr =' because it may trigger garbage collector
                    Setupper(
                        self,
                        newJobs,
                    ).start()
            # return jobIDs
            tmpLog.debug("end successfully")
            if getEsJobsetMap:
                return ret, esJobsetMap, unprocessedMap
            return ret
        except Exception as e:
            tmpLog.error(f"{str(e)} {traceback.format_exc()}")
            errStr = "ERROR: ServerError with storeJobs"
            if getEsJobsetMap:
                return errStr, None, unprocessedMap
            return errStr
"""

_P87_POOL = """\
from collections.abc import Generator
from contextlib import contextmanager

from pandaserver.taskbuffer import OraDBProxy as DBProxy


class DBProxyPool:
    @contextmanager
    def get(self) -> Generator["DBProxy.DBProxy", None, None]:
        proxy = self.getProxy()
        try:
            yield proxy
        finally:
            self.putProxy(proxy)
"""

_P87_PROXY = """\
from pandaserver.taskbuffer.db_proxy_mods import job_complex_module


class DBProxy(job_complex_module.JobComplexModule):
    pass
"""

_P87_JOBS = """\
from typing import Any

from pandaserver.taskbuffer.JobSpec import JobSpec


class JobComplexModule:
    def insertNewJob(
        self,
        job: JobSpec,
        user: str | None,
        serNum: int | None,
        weight: float = 0.0,
        priorityOffset: int = 0,
        userVO: str | None = None,
        toPending: bool = False,
        origEsJob: bool = False,
        eventServiceInfo: dict[str, Any] | None = None,
        oldPandaIDs: list[int] | None = None,
        relationType: str | None = None,
        fileIDPool: list[int] = [],
        origSpecialHandling: str | None = None,
        unprocessedMap: dict[str, Any] | None = None,
        prio_reduction: bool = True,
        no_late_bulk_exec: bool = True,
        extracted_sqls: dict[str, Any] | None = None,
        new_jobset_id: int | None = None,
    ) -> Any:
        comment = " /* DBProxy.insertNewJob */"
        originPandaID = None
        if oldPandaIDs is not None and len(oldPandaIDs) > 0:
            varMap = {":jediTaskID": job.jediTaskID, ":pandaID": oldPandaIDs[0]}
            sqlOrigin = "SELECT originPandaID FROM ATLAS_PANDA.JEDI_Job_Retry_History WHERE jediTaskID=:jediTaskID AND newPandaID=:pandaID "
            self.cur.execute(sqlOrigin + comment, varMap)  # READ ORIGIN
            resOrigin = self.cur.fetchone()
            if resOrigin is not None:
                (originPandaID,) = resOrigin
        sql1 = "UPDATE ATLAS_PANDA.jobsDefined4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID "
        varMap = {":PandaID": job.PandaID, ":jobStatus": "defined"}
        # insert job
        if no_late_bulk_exec:
            self.cur.execute(sql1 + comment, varMap)  # RUN JOB
        elif extracted_sqls is not None:
            extracted_sqls["job"] = {"sql": sql1 + comment, "vars": [varMap]}  # STORE JOB
        return True

    def bulk_insert_new_jobs(
        self, jedi_task_id: int, arg_list: list[Any], new_jobset_id_list: list[Any], special_handling_list: list[Any]
    ) -> tuple[bool, Any, Any]:
        comment = " /* DBProxy.bulk_insert_new_jobs */"
        tmp_log = self.create_tagged_logger(comment, f"jediTaskID={jedi_task_id}")
        try:
            start_time = naive_utcnow()
            tmp_log.debug("start")
            sql_key_list = ["job", "event", "file", "dynamic", "t_task", "meta", "jobparams", "retry_history", "state_change", "jedi_input"]
            self.conn.begin()
            return_list = []
            extracted_sqls: dict[str, Any] = {}
            es_jobset_map = {}
            for args, kwargs, extra_params in arg_list:
                tmp_extracted_sqls: dict[str, Any] = {}
                new_kwargs = {
                    "no_late_bulk_exec": False,
                    "extracted_sqls": tmp_extracted_sqls,
                }
                if kwargs.get("origEsJob"):
                    new_kwargs["new_jobset_id"] = new_jobset_id_list.pop(0)
                    if extra_params["esIndex"]:
                        es_jobset_map[extra_params["esIndex"]] = new_kwargs["new_jobset_id"]
                elif kwargs.get("eventServiceInfo"):
                    if extra_params["esIndex"] in es_jobset_map:
                        new_kwargs["new_jobset_id"] = es_jobset_map[extra_params["esIndex"]]
                kwargs.update(new_kwargs)
                ret = self.insertNewJob(*args, **kwargs)

                return_list.append(ret)
            return True, return_list, es_jobset_map
        except Exception:
            return False, None, None
"""

_P87_GENERATOR = """\
from typing import Any

from pandaserver.taskbuffer.TaskBuffer import TaskBuffer


class JobGeneratorThread:
    taskBufferIF: TaskBuffer

    def runImpl(self):
        taskSpec, inputChunk, pandaJobs, oldPandaIDs, readyToSubmitJob, tmpLog = self.prepared()
        if readyToSubmitJob:
            # type of relation
            if inputChunk.isMerging:
                relationType = "merge"
            else:
                relationType = "retry"
            # submit
            fqans = taskSpec.makeFQANs()
            tmpLog.info(f"submit njobs={len(pandaJobs)} jobs with FQAN={','.join(str(fqan) for fqan in fqans)}")
            tmpLog.debug(main_stop_watch.get_elapsed_time(f"{len(pandaJobs)} job submission"))
            iJobs = 0
            nJobsInBunch = 500
            resSubmit = []
            esJobsetMap: dict[str, Any] = {}
            unprocessedMap: dict[str, Any] = {}
            while iJobs < len(pandaJobs):
                tmpResSubmit, esJobsetMap, unprocessedMap = self.taskBufferIF.storeJobs(
                    pandaJobs[iJobs : iJobs + nJobsInBunch],
                    taskSpec.userName,
                    fqans=fqans,
                    toPending=True,
                    oldPandaIDs=oldPandaIDs[iJobs : iJobs + nJobsInBunch],
                    relationType=relationType,
                    esJobsetMap=esJobsetMap,
                    getEsJobsetMap=True,
                    unprocessedMap=unprocessedMap,
                    bulk_job_insert=True,
                    trust_user=True,
                )
                if isinstance(tmpResSubmit, str):
                    tmpLog.error(f"failed to store jobs with {tmpResSubmit}")
                    break
                resSubmit += tmpResSubmit
                self.taskBufferIF.lockTask_JEDI(taskSpec.jediTaskID, self.pid)  # type: ignore[arg-type]  # the id is a column, which is declared optional
                iJobs += nJobsInBunch
"""

_P87_API = """\
from pandaserver.taskbuffer.TaskBuffer import TaskBuffer

global_task_buffer: TaskBuffer = None  # type: ignore[assignment]


def submit(req, jobs):
    user = get_dn(req)
    fqans = get_fqan(req)
    host = req.get_remote_host()
    job_specs = JobUtils.load_jobs_json(jobs)
    user_vo = "atlas"
    # store jobs
    ret = global_task_buffer.storeJobs(job_specs, user, fqans=fqans, hostname=host, userVO=user_vo)
    return ret
"""


def _p87(tmp_path):
    """:data:`_P87_BUFFER` and the rest through :func:`sqlwrite.attach_routes` and the read side: insertNewJob's
    KeyFroms by their line, its read statement, and ``at(source, text)``, the ``file:line`` of *text* in a fixture."""
    from bamboo.codemap.panda.recognizers.progress import spec_attributes

    files = {
        "pandaserver/taskbuffer/JobSpec.py": _SPECS,
        "pandaserver/taskbuffer/TaskBuffer.py": _P87_BUFFER,
        "pandaserver/taskbuffer/DBProxyPool.py": _P87_POOL,
        "pandaserver/taskbuffer/OraDBProxy.py": _P87_PROXY,
        "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py": _P87_JOBS,
        "pandajedi/jediorder/JobGenerator.py": _P87_GENERATOR,
        "pandaserver/api/v1/job_api.py": _P87_API,
    }
    modules, calls, record = _keyed_corpus(tmp_path, files)
    attributor = attribution.SpecAttributor(spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    froms: list = []
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
        sqlwrite.attach_key_sources([], junctions, calls, record, key_froms=froms, read_sites=[])
        sqlwrite.attach_routes(froms, calls)
        side = sqlwrite.read_side(modules, attributor, calls)
    (read,) = side.statements.values()
    rels = {text: rel for rel, text in files.items()}

    def at(source: str, text: str) -> str:
        return f"{rels[source]}:{_x_line(source, text)}"

    return {one.statement: one for one in froms}, read, at


def _p87_routes(at):
    """P87's four routes into insertNewJob: storeJobs' call at 455 on JobGenerator's and on job_api's, and
    bulk_insert_new_jobs' at 3697 on storeJobs' 510 on each."""
    direct = at(_P87_BUFFER, "tmp_ret_i = proxy.insertNewJob(")
    bulk = [at(_P87_JOBS, "ret = self.insertNewJob(*args, **kwargs)"), at(_P87_BUFFER, "= proxy.bulk_insert_new_jobs(")]
    generator = at(_P87_GENERATOR, "= self.taskBufferIF.storeJobs(")
    api = at(_P87_API, "ret = global_task_buffer.storeJobs(")
    return [direct, generator], [direct, api], [*bulk, generator], [*bulk, api]


def test_a_route_whose_call_its_own_function_never_makes_is_out_and_says_where(tmp_path):
    """P87 (B1): storeJobs calls insertNewJob at 455 under ``if not bulk_job_insert:``, and JobGenerator's 845 hands
    ``bulk_job_insert=True`` -- that route never enters insertNewJob, whatever insertNewJob's own tests read; job_api's
    742 hands no flag, so 455 runs on it and 510, under ``if bulk_job_insert:``, does not.  Each write is out on both
    such routes and says the call each is ruled out at (``ruled_out_on``).  The run under ``if no_late_bulk_exec:`` is
    out too on the bulk route, which hands it ``False`` (3697), and the stored one on 455's job_api route, which
    leaves it ``True``: those routes enter the function."""
    froms, _read, at = _p87(tmp_path)
    generator_direct, api_direct, generator_bulk, api_bulk = _p87_routes(at)
    run, stored = froms[_x_line(_P87_JOBS, "# RUN JOB")], froms[_x_line(_P87_JOBS, "# STORE JOB")]
    ruled_out = [
        (generator_direct, at(_P87_BUFFER, "tmp_ret_i = proxy.insertNewJob(")),
        (api_bulk, at(_P87_BUFFER, "= proxy.bulk_insert_new_jobs(")),
    ]

    assert (run.routes, run.routes_open) == (stored.routes, stored.routes_open) == (4, False)
    assert sorted(run.out_on) == sorted([generator_direct, generator_bulk, api_bulk])
    assert sorted(stored.out_on) == sorted([generator_direct, api_direct, api_bulk])
    for one in (run, stored):
        assert sorted((entry.chain, entry.at) for entry in one.ruled_out_on) == sorted(ruled_out)


def test_a_read_on_a_route_ruled_out_at_a_call_is_not_run_and_carries_nothing(tmp_path):
    """The read under ``if oldPandaIDs is not None`` on P87's routes: on the two ruled out at a call (455 on
    JobGenerator's, 510 on job_api's) its statement is not run, the reading says where and carries no field; on the
    two entering insertNewJob it is read as the statement is."""
    from bamboo.codemap.models import CallReading

    _froms, read, at = _p87(tmp_path)
    generator_direct, api_direct, generator_bulk, api_bulk = _p87_routes(at)
    by_chain = {tuple(one.chain): one for one in read.call_readings}

    assert sorted(by_chain) == sorted(map(tuple, [generator_direct, api_direct, generator_bulk, api_bulk]))
    for chain, call in ((generator_direct, "tmp_ret_i = proxy.insertNewJob("), (api_bulk, "= proxy.bulk_insert_new_jobs(")):
        reading = by_chain[tuple(chain)]
        assert reading == CallReading(
            chain=chain, constants=reading.constants, stamped=reading.stamped, not_run=True, ruled_out_at=at(_P87_BUFFER, call)
        )
    for chain in (api_direct, generator_bulk):
        assert (by_chain[tuple(chain)].not_run, by_chain[tuple(chain)].ruled_out_at, by_chain[tuple(chain)].as_statement) == (
            False,
            "",
            True,
        )


def test_a_route_goes_on_through_a_part_of_a_callers_parameter_where_a_call_s_way_is_asked(tmp_path):
    """B1b: bulk_insert_new_jobs hands insertNewJob a loop's target over its ``arg_list`` (``*args, **kwargs``), and
    storeJobs hands bulk_insert_new_jobs ``jobs[0].jediTaskID``: with *parts* the route goes on out to storeJobs'
    callers.  Without, as the readers asking a route's constants alone read it, it stops at 3697."""
    from bamboo.codemap.calls import Target

    files = {
        "pandaserver/taskbuffer/JobSpec.py": _SPECS,
        "pandaserver/taskbuffer/TaskBuffer.py": _P87_BUFFER,
        "pandaserver/taskbuffer/DBProxyPool.py": _P87_POOL,
        "pandaserver/taskbuffer/OraDBProxy.py": _P87_PROXY,
        "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py": _P87_JOBS,
        "pandajedi/jediorder/JobGenerator.py": _P87_GENERATOR,
        "pandaserver/api/v1/job_api.py": _P87_API,
    }
    modules, calls, _record = _keyed_corpus(tmp_path, files)
    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    (tree,) = [module.tree for module in modules if module.rel_path == rel]
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "insertNewJob")
    target = Target(rel, func, "JobComplexModule")
    _generator_direct, _api_direct, generator_bulk, api_bulk = _p87_routes(
        lambda source, text: f"{next(rel for rel, one in files.items() if one is source)}:{_x_line(source, text)}"
    )

    with sql.across_calls(calls):
        whole, _stops = calls.routes(target)
        parted, _stops = calls.routes(target, parts=True)
    bulk_call = generator_bulk[0]
    assert [list(route.chain) for route in whole if route.chain[0] == bulk_call] == [[bulk_call]]
    assert sorted(list(route.chain) for route in parted if route.chain[0] == bulk_call) == sorted([generator_bulk, api_bulk])


_PEEKED = '''
class TaskModule:
    def fetch(self, jediTaskID, getNew):
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        varMap[":status"] = "ready"
        if not getNew:
            sqlU = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlU + comment, varMap)

    def tasks(self, jediTaskID, isPeeking):
        if isPeeking:
            return None
        self.fetch(jediTaskID, False)  # FETCH

    def daily(self):
        self.tasks(1, True)  # PEEK
        self.tasks(2, False)  # TAKE
'''


def test_a_route_is_ruled_out_at_a_call_an_if_before_it_leaves_ahead_of(tmp_path):
    """getTasksToBeProcessed_JEDI's shape (pin s 3282, ``if isPeeking: return`` above its calls): ``tasks`` never
    reaches its call into ``fetch`` on ``daily``'s first call, which hands ``isPeeking`` true, though ``fetch``'s write
    runs on what the call hands it.  The route goes out through ``jediTaskID`` handed whole, no part asked."""
    rel = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {"pandaserver/taskbuffer/Specs.py": _SPECS, rel: _PEEKED})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    froms: list = []
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
        sqlwrite.attach_key_sources([], junctions, calls, record, key_froms=froms, read_sites=[])
        sqlwrite.attach_routes(froms, calls)

    (write,) = froms
    fetch, peek = (f"{rel}:{_x_line(_PEEKED, mark)}" for mark in ("# FETCH", "# PEEK"))
    assert (write.routes, write.out_on) == (2, [[fetch, peek]])
    assert [(entry.chain, entry.at) for entry in write.ruled_out_on] == [([fetch, peek], fetch)]


_PART_HOP = '''
class TaskModule:
    def inner(self, jediTaskID, flag):
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        varMap[":status"] = "ready"
        if flag:
            sqlS = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlS + comment, varMap)
        if not flag:
            sqlC = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlC + comment, varMap)

    def middle(self, opts, go):
        if go:
            self.inner(opts[0], opts[1])  # INNER

    def outer(self, task):
        self.middle(task, task[2])  # MIDDLE

    def daily(self):
        self.outer([1, True, False])  # OUTER
'''


def test_a_part_handed_on_a_route_hands_no_constant(tmp_path):
    """The route into ``inner`` goes on through ``opts[0]`` to ``outer`` and ``daily``, whose display holds ``flag``
    true and ``go`` false -- a list display, which a parameter handed whole carries on (:class:`calls.Displayed`).  A
    part hands no constant on: ``flag`` is not read true, so the write is not out on the route and the read under ``if
    flag:`` is read on it with no constant, and ``go`` is not read false, so ``middle``'s call is not ruled out."""
    from bamboo.codemap.calls import Target

    rel = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {"pandaserver/taskbuffer/Specs.py": _SPECS, rel: _PART_HOP})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    froms: list = []
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
        sqlwrite.attach_key_sources([], junctions, calls, record, key_froms=froms, read_sites=[])
        sqlwrite.attach_routes(froms, calls)
        side = sqlwrite.read_side(modules, attributor, calls)
        (tree,) = [module.tree for module in modules if module.rel_path == rel]
        func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "inner")
        (route,), _stops = calls.routes(Target(rel, func, "TaskModule"), parts=True)

    chain = [f"{rel}:{_x_line(_PART_HOP, mark)}" for mark in ("# INNER", "# MIDDLE", "# OUTER")]
    (write,) = froms
    assert (write.routes, write.out_on, write.ruled_out_on) == (1, [], [])
    assert list(route.chain) == chain
    assert sqlwrite._route_constants(calls, Target(rel, func, "TaskModule"), route.sites, {"flag"}) == {}
    ((reading,),) = [statement.call_readings for statement in side.statements.values()]
    assert (reading.chain, reading.constants, reading.not_run, reading.ruled_out_at) == (chain, {}, False, "")


def test_a_part_of_a_parameter_is_an_item_or_field_of_it_or_of_a_loop_s_target_over_it():
    """What a route goes on through with *parts*: an item or field of a parameter, a loop's target over one (or a
    method's value of one) and a part of that, either side of a spread's ``IfExp``.  Not the parameter whole (a
    route goes on through it anyway), one the function binds again, a local, a loop over a local, a call's value."""
    from bamboo.codemap.calls import _part_of_parameter

    func = _function(
        "def f(self, jobs, arg_list, specs, flag, rebound):\n"
        "    rebound = []\n"
        "    local = {}\n"
        "    for args, kwargs, extra in arg_list:\n"
        "        pass\n"
        "    for key, spec in specs.items():\n"
        "        pass\n"
        "    for one in local:\n"
        "        pass\n"
        "    for item in rebound:\n"
        "        pass\n"
    )

    def part(text: str) -> bool:
        return _part_of_parameter(ast.parse(text, mode="eval").body, func)

    assert [
        text
        for text in (
            "jobs[0].jediTaskID",
            "jobs.x",
            "args",
            "kwargs['job']",
            "spec.name",
            "args[0] if len(args) > 0 else kwargs['job']",
            "None if flag else jobs[0]",
            "jobs",
            "rebound[0]",
            "local['a']",
            "one",
            "len(jobs)",
            "flag",
            "item",
        )
        if part(text)
    ] == [
        "jobs[0].jediTaskID",
        "jobs.x",
        "args",
        "kwargs['job']",
        "spec.name",
        "args[0] if len(args) > 0 else kwargs['job']",
        "None if flag else jobs[0]",
    ]


#: D1's shape: insertNewJob from pin s 3517 (the dynamic events' insert) to the end of its ``except`` (3667), in its
#: ``try``, with a function of a loop's turn beside it for a print on an ``else`` side.
_D1_JOBS = r'''
import re

from pandaserver.taskbuffer import EventServiceUtils


class JobComplexModule:
    def insertNewJob(self, job, user, serNum, weight=0.0, priorityOffset=0, userVO=None, toPending=False, origEsJob=False, eventServiceInfo=None, oldPandaIDs=None, relationType=None, fileIDPool=[], origSpecialHandling=None, unprocessedMap=None, prio_reduction=True, no_late_bulk_exec=True, extracted_sqls=None, new_jobset_id=None):
        comment = " /* DBProxy.insertNewJob */"
        tmp_log = self.create_tagged_logger(comment, f"<JediTaskID={job.jediTaskID} idPool={len(fileIDPool)}")
        try:
            # insert events for dynamic number of events
            if dynFileMap != {}:
                # insert new ranges
                sqlJediEvent = (
                    f"INSERT INTO {panda_config.schemaJEDI}.JEDI_Events "
                    "(jediTaskID,datasetID,PandaID,fileID,attemptNr,status,"
                    "job_processID,def_min_eventID,def_max_eventID,processed_upto_eventID) "
                    "VALUES(:jediTaskID,:datasetID,:pandaID,:fileID,:attemptNr,:eventStatus,"
                    ":processID,:startEvent,:lastEvent,:processedEvent) "
                )
                varMaps = []
                for tmpLFN in dynFileMap:
                    dynFiles = dynFileMap[tmpLFN]
                    for (
                        tmpJediTaskID,
                        tmpDatasetID,
                        tmpFileID,
                        tmpAttemptNr,
                    ) in dynFiles:
                        varMap = {
                            ":jediTaskID": tmpJediTaskID,
                            ":datasetID": tmpDatasetID,
                            ":pandaID": job.PandaID,
                            ":fileID": tmpFileID,
                            ":attemptNr": tmpAttemptNr + 1,  # to avoid 0
                            ":eventStatus": EventServiceUtils.ST_discarded,
                            ":processID": dynLfnIdMap[tmpLFN],
                            ":processedEvent": -1,
                            ":startEvent": 0,
                            ":lastEvent": 0,
                        }
                        varMaps.append(varMap)
                if no_late_bulk_exec:
                    self.cur.executemany(sqlJediEvent + comment, varMaps)
                elif extracted_sqls is not None:
                    extracted_sqls["dynamic"] = {"sql": sqlJediEvent + comment, "vars": varMaps}
                tmp_log.debug(f"{job.PandaID} inserted {len(varMaps)} dyn events jediTaskID:{job.jediTaskID}")
            # update t_task
            if useJEDI and job.prodSourceLabel not in ["panda"] and job.processingType != "pmerge":
                varMap = {":jediTaskID": job.jediTaskID, ":nJobs": 1}
                schemaDEFT = panda_config.schemaDEFT
                sqlTtask = f"UPDATE {schemaDEFT}.T_TASK SET total_req_jobs=total_req_jobs+:nJobs,timestamp=CURRENT_DATE WHERE taskid=:jediTaskID "
                if no_late_bulk_exec:
                    tmp_log.debug(sqlTtask + comment + str(varMap))
                    self.cur.execute(sqlTtask + comment, varMap)
                elif extracted_sqls is not None:
                    extracted_sqls["t_task"] = {"sql": sqlTtask + comment, "vars": [varMap]}
                tmp_log.debug(f"{job.PandaID} updated T_TASK jediTaskID:{job.jediTaskID}")
            # metadata
            if job.prodSourceLabel in ["user", "panda"] and job.metadata != "":
                sqlMeta = "INSERT INTO ATLAS_PANDA.metaTable (PandaID,metaData) VALUES (:PandaID,:metaData)"
                varMap = {":PandaID": job.PandaID, ":metaData": job.metadata}
                tmp_log.debug(f"{job.PandaID} inserting meta jediTaskID:{job.jediTaskID}")
                if no_late_bulk_exec:
                    self.cur.execute(sqlMeta + comment, varMap)
                elif extracted_sqls is not None:
                    extracted_sqls["meta"] = {"sql": sqlMeta + comment, "vars": [varMap]}
                tmp_log.debug(f"{job.PandaID} inserted meta jediTaskID:{job.jediTaskID}")
            # job parameters
            if job.prodSourceLabel not in ["managed"]:
                job.jobParameters = re.sub("\$JOBSETID", jobsetID_str, job.jobParameters)
                try:
                    job.jobParameters = re.sub("\$JEDITASKID", strJediTaskID, job.jobParameters)
                except Exception:
                    pass
            sqlJob = "INSERT INTO ATLAS_PANDA.jobParamsTable (PandaID,jobParameters) VALUES (:PandaID,:param)"
            varMap = {":PandaID": job.PandaID, ":param": job.jobParameters}
            tmp_log.debug(f"{job.PandaID} inserting jobParam jediTaskID:{job.jediTaskID}")
            if no_late_bulk_exec:
                self.cur.execute(sqlJob + comment, varMap)
            elif extracted_sqls is not None:
                extracted_sqls["jobparams"] = {"sql": sqlJob + comment, "vars": [varMap]}
            tmp_log.debug(f"{job.PandaID} inserted jobParam jediTaskID:{job.jediTaskID}")
            # update input
            if (
                useJEDI
                and not EventServiceUtils.isJumboJob(job)
                and job.computingSite != EventServiceUtils.siteIdForWaitingCoJumboJobs
                and not (EventServiceUtils.isEventServiceJob(job) and not origEsJob)
            ):
                # the ids below are columns carrying the "NULL" sentinel, see spec_column.py
                get_task_event_module(self).updateInputStatusJedi(
                    job.jediTaskID,  # type: ignore[arg-type]
                    job.PandaID,  # type: ignore[arg-type]
                    "queued",
                    no_late_bulk_exec=no_late_bulk_exec,
                    extracted_sqls=extracted_sqls,
                )
            # record retry history
            if oldPandaIDs is not None and len(oldPandaIDs) > 0:
                tmp_log.debug(f"{job.PandaID} recording history nOld={len(oldPandaIDs)} jediTaskID:{job.jediTaskID}")
                self.recordRetryHistoryJEDI(job.jediTaskID, job.PandaID, oldPandaIDs, relationType, no_late_bulk_exec, extracted_sqls)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                tmp_log.debug(f"{job.PandaID} recorded history jediTaskID:{job.jediTaskID}")
            # record jobset
            if origEsJob:
                self.recordRetryHistoryJEDI(
                    job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    job.PandaID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    [job.jobsetID],  # type: ignore[list-item]  # "NULL" sentinel, see spec_column.py
                    EventServiceUtils.relationTypeJS_ID,
                    no_late_bulk_exec,
                    extracted_sqls,
                )
                # record jobset history
                if oldPandaIDs is not None and len(oldPandaIDs) > 0:
                    # get old jobsetID
                    for oldPandaID in oldPandaIDs:
                        oldJobsetID = self.getJobsetIDforPandaID(oldPandaID, job.jediTaskID)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                        if oldJobsetID is not None:
                            self.recordRetryHistoryJEDI(
                                job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                                job.jobsetID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                                [oldJobsetID],
                                EventServiceUtils.relationTypeJS_Retry,
                                no_late_bulk_exec,
                                extracted_sqls,
                            )
            # record jobset mapping for event service
            if EventServiceUtils.isEventServiceJob(job) and EventServiceUtils.isResurrectConsumers(job.specialHandling):
                self.recordRetryHistoryJEDI(
                    job.jediTaskID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    job.jobsetID,  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
                    [job.PandaID],  # type: ignore[list-item]  # "NULL" sentinel, see spec_column.py
                    EventServiceUtils.relationTypeJS_Map,
                    no_late_bulk_exec,
                    extracted_sqls,
                )
            # record status change in the same transaction as the insert, or queue it for the bulk insert
            self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job, no_late_bulk_exec=no_late_bulk_exec, extracted_sqls=extracted_sqls)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
            if no_late_bulk_exec:
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                tmp_log.debug(f"{job.PandaID} all OK jediTaskID:{job.jediTaskID}")
                self.push_job_status_message(job, job.PandaID, job.jobStatus, job.jediTaskID, origSpecialHandling)  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
            if unprocessedMap is not None:
                return True, unprocessedMap
            return True
        except Exception:
            # error
            self.dump_error_message(tmp_log)
            if not no_late_bulk_exec:
                # some changes for the job, such as the input files set to running with its PandaID, were
                # executed in the bulk transaction already. raise so that the whole bulk is rolled back
                # rather than committed without the job
                raise
            # roll back
            self._rollback()
            if unprocessedMap is not None:
                return False, unprocessedMap
            return False

    def turns(self, rows, flag):
        tmp_log = self.create_tagged_logger("turns")
        for row in rows:
            if flag:
                tmp_log.debug(f"on {row}")
            else:
                tmp_log.debug(f"off {row}")
'''


def _d1_prints(tmp_path):
    """:data:`_D1_JOBS`'s modules and FunctionPrintsNodes, as the build reads them (:func:`trace.function_prints`)."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import FunctionPrintsNode, SourceModule

    rel = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_D1_JOBS)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=_D1_JOBS, blob_sha=blob_sha(_D1_JOBS))]
    prints = [
        FunctionPrintsNode(
            name=f"m:{found.owner}",
            map_id="m",
            derived_from="v",
            owner=found.owner,
            cls=found.cls,
            function=found.func.name,
            count=len(found.statements),
            statements=found.statements,
        )
        for found in trace.function_prints({"pandaserver": tmp_path / "pandaserver"}, [rel])
    ]
    return prints, modules


def test_a_print_says_every_test_whose_branch_holds_it_and_the_side(tmp_path):
    """P87 (D1): insertNewJob's print at 3560 sits under 3555's ``useJEDI and ...`` and 3559's ``no_late_bulk_exec``,
    3564 under 3555 alone, 3650 under 3646 (not under 3648's ``if not self._commit():``, whose body only raises);
    a print in the ``try`` under no ``if`` says none.  In a loop's turn, the ``else`` side and the loop are said."""
    from bamboo.codemap.models import EnclosingTest
    from bamboo.codemap.panda import exitkeeps

    prints, modules = _d1_prints(tmp_path)
    found = exitkeeps.attach_print_tests(prints, modules)
    tests = {statement.line: statement.tests for node in prints for statement in node.statements}
    use_jedi = EnclosingTest(
        line=_x_line(_D1_JOBS, "if useJEDI and job.prodSourceLabel not in"),
        test="useJEDI and job.prodSourceLabel not in ['panda'] and (job.processingType != 'pmerge')",
    )
    late = _x_line(_D1_JOBS, "tmp_log.debug(sqlTtask + comment + str(varMap))")
    committed = _x_line(_D1_JOBS, "all OK jediTaskID")
    loop = _x_line(_D1_JOBS, "for row in rows:")

    assert found == sum(1 for one in tests.values() if one)
    assert tests[late] == [use_jedi, EnclosingTest(line=late - 1, test="no_late_bulk_exec")]
    assert tests[_x_line(_D1_JOBS, "updated T_TASK jediTaskID")] == [use_jedi]
    assert tests[committed] == [EnclosingTest(line=_x_line(_D1_JOBS, "# commit") - 1, test="no_late_bulk_exec")]
    assert tests[_x_line(_D1_JOBS, "inserting jobParam jediTaskID")] == []
    assert tests[_x_line(_D1_JOBS, 'tmp_log.debug(f"on {row}")')] == [EnclosingTest(line=loop + 1, test="flag", loop=loop)]
    assert tests[_x_line(_D1_JOBS, 'tmp_log.debug(f"off {row}")')] == [
        EnclosingTest(line=loop + 1, test="flag", orelse=True, loop=loop)
    ]


_BEYOND = '''
class TaskModule:
    def fetch(self, jediTaskID, lockTask=False):
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        if lockTask:
            varMap[":status"] = "locked"
            sqlL = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlL + comment, varMap)
            sqlS = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlS + comment, varMap)

    def fetch2(self, jediTaskID, lockTask=False):
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        if lockTask:
            varMap[":status"] = "locked"
            sqlL2 = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlL2 + comment, varMap)
            sqlS2 = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlS2 + comment, varMap)

    def fetch3(self, jediTaskID, lockTask=False):
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        if lockTask:
            varMap[":status"] = "locked"
            sqlL3 = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlL3 + comment, varMap)
            sqlS3 = "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID "
            self.cur.execute(sqlS3 + comment, varMap)

    def post(self, task):
        self.fetch(task.jediTaskID)  # HOP1

    def post2(self, task):
        self.fetch2(task.jediTaskID, task.lock)  # HOP2

    def post3(self, task, go):
        if go:
            self.fetch3(task.jediTaskID, True)  # HOP3

    def daily(self, task):
        self.post(task)  # X1
        self.post2(task)  # X2
        self.post3(task, False)  # X3

    def weekly(self, task):
        self.post(task)  # Y1


def outside(proxy, task):
    proxy.post(task)
    proxy.post2(task)
    proxy.post3(task, True)
'''


def _beyond(tmp_path):
    """:data:`_BEYOND` through :func:`sqlwrite.attach_routes`, the read side and the arms' ``not_run_on``: the KeyFroms and
    the read statements by the variable of their text, the junctions, and ``at(mark)``, the ``file:line`` of a mark."""
    from bamboo.codemap.panda import plugin

    rel = "pandaserver/taskbuffer/db_proxy_mods/task_module.py"
    modules, calls, record = _keyed_corpus(tmp_path, {"pandaserver/taskbuffer/Specs.py": _SPECS, rel: _BEYOND})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    attributor.learn_table_classes(modules)
    froms: list = []
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor, key_froms=froms)
        sqlwrite.attach_key_sources([], junctions, calls, record, key_froms=froms, read_sites=[])
        sqlwrite.attach_routes(froms, calls)
        side = sqlwrite.read_side(modules, attributor, calls)
        plugin._attach_not_run_on(junctions, calls)
    lines = _BEYOND.split("\n")

    def variable(line: int) -> str:
        return lines[line - 1].split("execute(")[1].split(" ")[0]

    def at(mark: str) -> str:
        return f"{rel}:{_x_line(_BEYOND, mark)}"

    writes = {variable(one.statement): one for one in froms}
    reads = {variable(line): statement for (_owner, line), statement in side.statements.items()}
    return writes, reads, junctions, at


def test_a_caller_not_placed_beyond_a_part_leaves_the_routes_complete_where_every_route_is_out_on_this_side(tmp_path):
    """getTaskDatasetsWithID_JEDI 197's shape (B1b's (b)): ``post`` hands ``fetch`` a field of its ``task`` and no
    ``lockTask``, so both routes through it (``daily``'s and ``weekly``'s) leave the write under ``if lockTask:`` out by
    ``fetch``'s own default; a call of ``post`` on a receiver of no declared class may make another route, and that
    route is out too -- no constant crosses the part.  The write still never runs, and the read beside it has every way
    it may run; the stop is said."""
    writes, reads, _junctions, at = _beyond(tmp_path)

    lock = writes["sqlL"]
    assert (lock.routes, lock.routes_open) == (2, False)
    assert sorted(lock.out_on) == sorted([[at("# HOP1"), at("# X1")], [at("# HOP1"), at("# Y1")]])
    assert reads["sqlS"].callers_complete is True
    assert any(stop.startswith("post:") for stop in reads["sqlS"].callers_stop)


def test_a_caller_not_placed_beyond_a_part_opens_the_routes_where_a_route_through_it_may_run(tmp_path):
    """The counter-cases: ``post2``'s route runs the write (``lockTask`` a field of ``task``, no constant), so a route
    a caller not placed beyond ``post2`` makes may run it too; ``post3``'s route is out only at ``post3``'s own call
    under ``if go:`` (``daily`` hands ``go`` false), and a caller not placed beyond it may hand ``True``."""
    writes, reads, _junctions, at = _beyond(tmp_path)

    run, beyond = writes["sqlL2"], writes["sqlL3"]
    assert (run.routes, run.routes_open, run.out_on) == (1, True, [])
    assert (beyond.routes, beyond.routes_open, beyond.out_on) == (1, True, [[at("# HOP3"), at("# X3")]])
    assert [(one.chain, one.at) for one in beyond.ruled_out_on] == [([at("# HOP3"), at("# X3")], at("# HOP3"))]
    assert (reads["sqlS2"].callers_complete, reads["sqlS3"].callers_complete) == (False, False)


def test_an_arm_s_routes_not_run_are_spelled_as_the_read_beside_it_spells_its_routes(tmp_path):
    """``Branch.not_run_on`` and ``CallReading.chain`` spell one route alike, on through a part (the querier matches
    them exactly): the ``status`` arm under ``if lockTask:`` is not run on the routes through ``post`` the read beside it
    is not run on, and on the route ruled out at ``post3``'s call, which never enters ``fetch3``."""
    _writes, reads, junctions, at = _beyond(tmp_path)
    arms = {junction.owner.rpartition("::")[2]: [branch.not_run_on for branch in junction.branches] for junction in junctions}

    for function, read in (("fetch", "sqlS"), ("fetch3", "sqlS3")):
        not_run = sorted(reading.chain for reading in reads[read].call_readings if reading.not_run)
        assert arms[function] == [not_run]
    assert arms["fetch"] == [sorted([[at("# HOP1"), at("# X1")], [at("# HOP1"), at("# Y1")]])]
    assert arms["fetch3"] == [[[at("# HOP3"), at("# X3")]]]


def test_a_field_of_a_method_s_own_self_is_no_part_a_route_goes_on_through():
    """B1b's (a): in a method, ``self``'s fields and items, and a loop's target over one, are the object's state, not a
    part of a parameter; ``cls``'s too.  A static method's first parameter, and any other function's, is a parameter
    like the rest."""
    from bamboo.codemap.calls import _part_of_parameter

    tree = ast.parse(
        "class C:\n"
        "    def m(self, jobs):\n"
        "        for one in self.items:\n"
        "            pass\n"
        "        for job in jobs:\n"
        "            pass\n"
        "    @classmethod\n"
        "    def k(cls, jobs):\n"
        "        pass\n"
        "    @staticmethod\n"
        "    def s(jobs, other):\n"
        "        pass\n"
        "def f(self, jobs):\n"
        "    pass\n"
    )
    attach_parents(tree)
    funcs = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    def part(name: str, text: str) -> bool:
        return _part_of_parameter(ast.parse(text, mode="eval").body, funcs[name])

    assert [
        (name, text)
        for name, text in (
            ("m", "self.x"),
            ("m", "self.x[0]"),
            ("m", "one"),
            ("m", "one.name"),
            ("m", "job.name"),
            ("m", "jobs[0]"),
            ("k", "cls.x"),
            ("k", "jobs[0]"),
            ("s", "jobs[0]"),
            ("f", "self.x"),
        )
        if part(name, text)
    ] == [("m", "job.name"), ("m", "jobs[0]"), ("k", "jobs[0]"), ("s", "jobs[0]"), ("f", "self.x")]


#: B1b's (c): a read of :data:`tests.test_codemap_rowkeys.PROXY`'s shape under a flag, called with it false and true.
_ACTIVE_OF = '''
    def activeOf(self, name, onlyActive=False):
        varMap = {}
        varMap[":name"] = name
        if onlyActive:
            self.cur.execute("SELECT vuid,status FROM ATLAS_PANDA.Datasets WHERE name=:name", varMap)
            return self.cur.fetchall()
        return []


def actives(proxy: DBProxy, name):
    proxy.activeOf(name, False)  # A_OFF
    proxy.activeOf(name, True)  # A_ON
'''


def test_a_route_a_read_never_runs_on_carries_no_key(tmp_path, monkeypatch):
    """B1b's (c): ``activeOf``'s read runs under ``if onlyActive:``; on the route handing ``False`` it never runs and
    prints nothing a key could be matched against, so its reading carries none -- the route handing ``True`` keeps what
    its call hands for ``name=:name``."""
    from tests import test_codemap_rowkeys as rowkeys

    monkeypatch.setitem(rowkeys.FILES, "proxy", rowkeys.PROXY + _ACTIVE_OF)
    fragment = rowkeys._built(tmp_path)
    (site,) = [one for one in fragment.read_sites if one.owner == f"{rowkeys.PACKAGE}/proxy.py::activeOf"]
    by_call = {reading.chain[-1]: reading for reading in site.call_readings}
    text = rowkeys.PROXY + _ACTIVE_OF
    off, on = (by_call[f"{rowkeys.PACKAGE}/proxy.py:{rowkeys._line(text, mark)}"] for mark in ("A_OFF", "A_ON"))

    assert (off.not_run, off.keys) == (True, [])
    assert (on.not_run, [(key.column, key.expression) for key in on.keys]) == (False, [("DatasetSpec.name", "name")])


#: BD-2's shape (pin s JediMaster.py 30-118, ProcessUtils.py 12-22): the master starts each agent's module by its
#: name through its own ``launcher``, JobGenerator's through ``ProcessWrapper``; the agents' fields come from a recorded
#: ``procConfig`` list's items.
BD2_CONFIG = "class _SectionClass:\n    pass\n\njobgen: _SectionClass\n"

BD2_RECORD = {
    "instance": "one",
    "values": [
        {"file": "pandajedi/jediconfig/jedi_config.py", "name": "jobgen", "value": {"procConfig": "atlas:managed:1:WORLD"}}
    ],
}

BD2_UTILS = """\
import multiprocessing


class ProcessWrapper(multiprocessing.Process):
    def __init__(self, target, args):
        multiprocessing.Process.__init__(self, target=self.wrappedMain)
        self.target = target
        self.args = args

    def wrappedMain(self):
        while True:
            proc = multiprocessing.Process(target=self.target, args=self.args)
            proc.start()
            proc.join()
"""

BD2_MASTER = """\
import multiprocessing

from pandajedi.jediconfig import jedi_config
from pandajedi.jedicore.ProcessUtils import ProcessWrapper


class JediMaster:
    def launcher(self, moduleName, *args, **kwargs):
        mod = __import__(moduleName)
        for subModuleName in moduleName.split(".")[1:]:
            mod = getattr(mod, subModuleName)
        print(f"{moduleName}: start")
        mod.launcher(*args, **kwargs)  # INNER

    def convParams(self, itemStr):
        items = itemStr.split(":")
        newItems = []
        for item in items:
            newItems.append(item)
        return newItems

    def start(self, channel):
        for itemStr in jedi_config.jobgen.procConfig.split(";"):
            items = self.convParams(itemStr)
            vo = items[0]
            cloud = items[3]
            cycle = items[4] if len(items) > 4 else None
            if not isinstance(cloud, list):
                cloud = [cloud]
            proc = ProcessWrapper(target=self.launcher, args=("pandajedi.jediorder.JobGenerator", channel, vo, cloud, cycle))  # GEN
            proc.start()
        proc = multiprocessing.Process(target=self.launcher, args=("pandajedi.jediorder.TaskRefiner", channel, "atlas"))  # REFINE
        proc.start()
"""

BD2_GENERATOR = """\
class JobGenerator:
    def __init__(self, channel, vos, cloudList):
        self.cloudList = cloudList


def launcher(channel, vos, cloudList, loopCycle):
    return JobGenerator(channel, vos, cloudList)
"""

BD2_REFINER = "def launcher(channel, vos):\n    return vos\n"

BD2_LOOPS = """\
import multiprocessing


def loop(a, b, c):
    return a


def run_one(x):
    args = (x, 1, 2)
    multiprocessing.Process(target=loop, args=args).start()  # ONE


def run_any(x, rest):
    multiprocessing.Process(target=loop, args=rest).start()  # ANY
"""

_BD2_FILES = {
    "pandajedi/jediconfig/jedi_config.py": BD2_CONFIG,
    "pandajedi/jedicore/ProcessUtils.py": BD2_UTILS,
    "pandajedi/jediorder/JediMaster.py": BD2_MASTER,
    "pandajedi/jediorder/JobGenerator.py": BD2_GENERATOR,
    "pandajedi/jediorder/TaskRefiner.py": BD2_REFINER,
    "pandajedi/jediorder/loops.py": BD2_LOOPS,
}


def _bd2(tmp_path, master: str = BD2_MASTER):
    """:data:`_BD2_FILES` (the master's text *master*) written under *tmp_path*: their modules, the corpus's calls read
    with :data:`BD2_RECORD`, the reach record, and ``target(file, name)``, the Target of a function or method."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.calls import Target
    from bamboo.codemap.panda import plugin

    files = {**_BD2_FILES, "pandajedi/jediorder/JediMaster.py": master}
    for rel in files:
        for parent in (tmp_path / rel).parents:
            if parent == tmp_path:
                break
            parent.mkdir(parents=True, exist_ok=True)
            (parent / "__init__.py").touch()
    modules = []
    for rel, text in files.items():
        (tmp_path / rel).write_text(text)
        modules.append(_module(text, rel))
    record_file = tmp_path / "record.json"
    record_file.write_text(json.dumps(BD2_RECORD))
    recorded, _stamp = calls_mod.read_recorded(record_file)
    calls = sqlwrite.corpus_calls(modules, {"pandajedi": tmp_path / "pandajedi"}, recorded)
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, MAP_ID, VERSION, plugin._DatabaseLeaves()))

    def target(rel: str, name: str) -> Target:
        (tree,) = [module.tree for module in modules if module.rel_path == rel]
        func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
        owned = calls.types.method_class(rel, func)
        return Target(rel, func, owned[1] if owned else None)

    return modules, calls, record, target


def test_a_started_target_is_called_where_its_starter_is_built_on_its_thread(tmp_path):
    """BD-2's R1: ``multiprocessing.Process(target=self.launcher, args=(...))`` calls ``self.launcher(...)`` on the
    process it starts, at the construction's line, handing *args*' items by position; so does ``ProcessWrapper``,
    built on a ``Process`` and starting what it is handed so.  The call runs on another thread or process
    (:attr:`Placed.thread`); the inner ``Process(target=self.target, ...)`` of the wrapper names no definition and is
    no call."""
    _modules, calls, _record, target = _bd2(tmp_path)
    master = "pandajedi/jediorder/JediMaster.py"
    launcher = target(master, "launcher")

    sites = calls.callers(launcher)
    assert sorted(site.call.lineno for site in sites) == [_x_line(BD2_MASTER, "# GEN"), _x_line(BD2_MASTER, "# REFINE")]
    assert all(calls.callees(site.file, site.func, site.call).thread for site in sites)
    (generated,) = [site for site in sites if site.call.lineno == _x_line(BD2_MASTER, "# GEN")]
    assert ast.unparse(calls.handed(generated, launcher)["moduleName"]) == "'pandajedi.jediorder.JobGenerator'"
    assert calls.every_call().get("target", []) == []


def test_a_launcher_by_a_module_s_name_calls_the_module_each_call_names(tmp_path):
    """BD-2's R2: ``JediMaster.launcher`` imports the module its first parameter names and calls its ``launcher``
    with its own ``*args, **kwargs``; each call handing a constant naming a corpus module calls that module's
    ``launcher`` with the arguments after the name -- JobGenerator's from the ``ProcessWrapper`` line, TaskRefiner's
    from the ``Process`` line, each with its own arguments.  The call inside, placed nowhere, says why and is no stop
    for a module's ``launcher``: every call of the master's is read."""
    from bamboo.codemap.calls import UNPLACED_BY_MODULE

    _modules, calls, _record, target = _bd2(tmp_path)
    generator = target("pandajedi/jediorder/JobGenerator.py", "launcher")
    refiner = target("pandajedi/jediorder/TaskRefiner.py", "launcher")

    (site,) = calls.callers(generator)
    assert site.call.lineno == _x_line(BD2_MASTER, "# GEN")
    assert calls.callees(site.file, site.func, site.call).thread
    assert {name: ast.unparse(value) for name, value in calls.handed(site, generator).items()} == {
        "channel": "channel",
        "vos": "vo",
        "cloudList": "cloud",
        "loopCycle": "cycle",
    }
    (refined,) = calls.callers(refiner)
    assert {name: ast.unparse(value) for name, value in calls.handed(refined, refiner).items()} == {
        "channel": "channel",
        "vos": "'atlas'",
    }
    assert calls.missed(generator) == calls.missed(refiner) == []
    master = target("pandajedi/jediorder/JediMaster.py", "launcher")
    inner = next(
        node for node in ast.walk(master.func) if isinstance(node, ast.Call) and node.lineno == _x_line(BD2_MASTER, "# INNER")
    )
    assert calls.callees(master.file, master.func, inner).unplaced == UNPLACED_BY_MODULE


def test_a_launcher_handed_a_name_it_cannot_read_leaves_its_module_call_a_stop(tmp_path):
    """The counter-case: a call of the master's ``launcher`` handing a name no constant spells -- ``again(name)`` --
    may start any module's ``launcher``, so the call inside stays a stop for each, by its reason."""
    from bamboo.codemap.calls import UNPLACED_BY_MODULE

    named = BD2_MASTER + "\n    def again(self, name):\n        self.launcher(name, None)\n"
    _modules, calls, _record, target = _bd2(tmp_path, named)

    (stop,) = calls.missed(target("pandajedi/jediorder/JobGenerator.py", "launcher"))
    assert UNPLACED_BY_MODULE in stop


def test_a_starter_s_args_by_a_name_are_read_by_position_only_through_one_display(tmp_path):
    """``args=`` a name is handed as ``*name``: ``run_one``'s ``args = (x, 1, 2)`` is read by position, ``b`` the
    constant 1; ``run_any``'s parameter ``rest`` holds positions no reading says, and no constant reaches ``loop``'s
    parameters from it."""
    from bamboo.codemap.calls import UNSET

    _modules, calls, _record, target = _bd2(tmp_path)
    loop = target("pandajedi/jediorder/loops.py", "loop")
    by_line = {site.call.lineno: site for site in calls.callers(loop)}
    one, rest = by_line[_x_line(BD2_LOOPS, "# ONE")], by_line[_x_line(BD2_LOOPS, "# ANY")]

    assert {name: ast.unparse(value) for name, value in calls.handed(one, loop).items()} == {"a": "x", "b": "1", "c": "2"}
    assert calls.route_constant("b", loop, (one,)) == 1
    assert not [value for value in calls.handed(rest, loop).values() if isinstance(value, ast.Constant)]
    assert [calls.route_constant(name, loop, (rest,)) for name in ("a", "b", "c")] == [UNSET, UNSET, UNSET]


def test_a_launched_parameter_ends_at_the_recorded_process_list_s_field(tmp_path):
    """BD-2's process field: JobGenerator's ``launcher``'s ``cloudList`` is what the master's ``GEN`` line hands,
    ``cloud``: the field ``[3]`` of the items of the recorded ``jobgen`` list the loop walks -- read nowhere but in
    ``process_items`` --, or a list holding that field at ``[0]`` (``cloud = [cloud]``).  ``vos`` is the field
    ``[0]``; ``loopCycle`` the field ``[4]`` or ``None`` -- the field is the subscript, not its statement."""
    from bamboo.codemap.astwalk import walk as tree_walk

    modules, calls, record, target = _bd2(tmp_path)
    generator = target("pandajedi/jediorder/JobGenerator.py", "launcher")
    trees = {module.rel_path: module.tree for module in modules}
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    with sql.across_calls(calls):
        _subjects, junctions, *_rest = sqlwrite.extract(modules, MAP_ID, VERSION, attributor)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms(
            junctions,
            sites,
            trees,
            calls,
            record,
            parameters=[(generator.file, generator.func, name) for name in ("cloudList", "vos", "loopCycle")],
        )
    by = {one.parameter: one for one in parameters if one.owner.endswith("JobGenerator.py::launcher")}
    loop = next(node for node in tree_walk(trees["pandajedi/jediorder/JediMaster.py"]) if isinstance(node, ast.For) and isinstance(node.iter, ast.Call))
    field = ("process_field", "pandajedi/jediconfig/jedi_config.py::jobgen", "pandajedi/jediorder/JediMaster.py", loop.lineno)

    clouds = by["cloudList"].sources
    assert sorted(
        (one.kind, one.name, one.site_owner, one.site_line, one.steps, one.paths) for one in clouds if one.kind != "container"
    ) == [(*field, ["[3]"], []), (*field, ["[3]"], ["[0]"])]
    assert [(one.kind, one.name) for one in clouds if one.kind == "container"] == [("container", "[cloud]")]
    assert [(one.kind, one.name, one.site_owner, one.site_line, one.steps) for one in by["vos"].sources] == [(*field, ["[0]"])]
    assert sorted((one.kind, one.steps) for one in by["loopCycle"].sources) == [("constant", []), ("process_field", ["[4]"])]


def test_a_print_hole_naming_no_column_is_read_to_its_ways(tmp_path):
    """BD-2's 627 half (H1): a hole keycolumns names no column -- JobGeneratorThread.runImpl's ``cloud={cloudName}``,
    ``cloudName`` a position of the loop's item -- is read at the print by the reader every hole is, to the field
    and its steps the call beside it hands on."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    text = (
        "class Thread:\n"
        "    def __init__(self, inputList):\n"
        "        self.inputList = inputList\n"
        "\n"
        "    def runImpl(self, log):\n"
        "        for tmpInputItem in self.inputList:\n"
        "            taskSpec, cloudName, inputChunk = tmpInputItem\n"
        "            log.info(f'cloud={cloudName}')  # PRINT\n"
    )
    rel = "pandajedi/jediorder/Gen.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: text})
    trees = {module.rel_path: module.tree for module in modules}
    hole = SkeletonHole(expression="cloudName", prints="token")
    line = _x_line(text, "# PRINT")
    statement = SimpleNamespace(line=line, runs=[], handed_runs=[], rows=[SimpleNamespace(holes=[hole])])
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=f"{rel}::Thread.runImpl", runs=[], statements=[statement])],
        key_froms=[],
        entities=[],
    )
    with sql.across_calls(calls):
        heldfrom.hole_ways(fragment, heldfrom._Reader(calls, record, [], set(), trees), trees)

    assert [(one.kind, one.name, one.steps) for one in hole.sources] == [("self_field", "self.inputList", ["[*]", "[1]"])]


def test_a_record_with_more_sources_than_the_reader_keeps_says_how_many(tmp_path):
    """BD-2's cap, the reader's for every record it fills (:meth:`heldfrom._Reader.said`): a print hole whose value
    ends at more sources than the reader keeps, ending alike nowhere, keeps a ``sources_merged`` stop and a
    ``sources_capped`` one saying how many, and none of them; one at the cap keeps its sources.  So does a ParameterFrom, and a capped
    one names no place its constants are set at (``at_conditions`` empty), the uncapped one each."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    text = (
        "def report(log, a, b, c):\n"
        "    msg = 'x'\n"
        "    if a:\n"
        "        msg = 'y'\n"
        "    if b:\n"
        "        msg = 'z'\n"
        "    log.info(f'{msg} {c}')  # PRINT\n"
        "\n"
        "def inner(msg):\n"
        "    return msg\n"
        "\n"
        "def outer(a, b):\n"
        "    msg = 'x'\n"
        "    if a:\n"
        "        msg = 'y'\n"
        "    if b:\n"
        "        msg = 'z'\n"
        "    return inner(msg)\n"
    )
    rel = "pandajedi/jediorder/Report.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: text})
    trees = {module.rel_path: module.tree for module in modules}
    line = _x_line(text, "# PRINT")

    def read(cap: int) -> tuple[SkeletonHole, SkeletonHole]:
        holes = SkeletonHole(expression="msg", prints="token"), SkeletonHole(expression="c", prints="token")
        statement = SimpleNamespace(line=line, runs=[], handed_runs=[], rows=[SimpleNamespace(holes=list(holes))])
        fragment = SimpleNamespace(
            function_prints=[SimpleNamespace(owner=f"{rel}::report", runs=[], statements=[statement])],
            key_froms=[],
            entities=[],
        )
        with sql.across_calls(calls):
            heldfrom.hole_ways(fragment, heldfrom._Reader(calls, record, [], set(), trees, cap=cap), trees)
        return holes

    capped, kept = read(2)
    assert (capped.sources, [(one.kind, one.name, one.what, one.at) for one in capped.way_stops]) == (
        [],
        [
            ("sources_merged", "msg", "3 sources, 3 kept", [f"{rel}:{line}"]),
            ("sources_capped", "msg", "3 sources", [f"{rel}:{line}"]),
        ],
    )
    assert [one.kind for one in kept.sources] == ["parameter"]
    at_cap, _kept = read(3)
    assert sorted(one.name for one in at_cap.sources) == ["'x'", "'y'", "'z'"]
    assert at_cap.way_stops == []

    def parameter(cap: int):
        func = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.FunctionDef) and node.name == "inner")
        with sql.across_calls(calls):
            reader = heldfrom._Reader(calls, record, [], set(), trees, cap=cap)
            reader.ask_parameter(rel, func, "msg")
            reader.settle()
        (found,) = reader.parameters.values()
        heldfrom._at_conditions([(found, [(source, ()) for source in found.sources])], trees)
        return found

    capped_parameter, kept_parameter = parameter(2), parameter(3)
    assert (capped_parameter.sources, [one.kind for one in capped_parameter.stops], capped_parameter.at_conditions) == (
        [],
        ["sources_merged", "sources_capped"],
        {},
    )
    assert len(kept_parameter.sources) == 3 and kept_parameter.at_conditions


#: AtlasProdJobBroker.doBrokerage's shape (pin s 2030-2040): the message an f-string makes of a site and a weight
#: made of one value on two ways.
BD2_BROKER = """\
def broker(log, sites, flag):
    raw = 1  # RAW
    for site in sites:
        if flag:
            weight = int(raw)  # W1
        else:
            weight = float(raw)  # W2
        if weight > 0:
            okMsg = f"  use site={site} with weight={weight} criteria=+use"  # USE
        else:
            okMsg = f"  skip site={site} criteria=-skip"  # SKIP
        log.info(okMsg)  # PRINT
"""


def test_a_record_past_the_cap_keeps_each_end_once_per_f_string_it_is_made_through(tmp_path):
    """BD-2's rule past the cap: the ways of ``okMsg`` that end alike and are made through the same f-string are one
    source, the first; the stop ``sources_merged`` says how many there were.  The weight's ``1`` comes by ``int`` and
    by ``float`` (two ways, one end), each through the f-string at ``USE`` -- which the literal parts
    (`` criteria=+use``) are the constants of, so a printed line leads to the f-string and that to its values' ends.
    ``sites`` is kept once per f-string it is made through, ``USE``'s and ``SKIP``'s.  Of the ways ending alike, the one
    kept is the least by route and through (``float`` before ``int``), whatever order they were read in.
    At the cap nothing is merged; past it still after merging, the record keeps none."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandajedi/jedibrokerage/Broker.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: BD2_BROKER})
    trees = {module.rel_path: module.tree for module in modules}
    line = _x_line(BD2_BROKER, "# PRINT")
    made, skipped = (f"{rel}:{_x_line(BD2_BROKER, mark)}" for mark in ("# USE", "# SKIP"))

    def read(cap: int) -> SkeletonHole:
        hole = SkeletonHole(expression="okMsg", prints="token")
        statement = SimpleNamespace(line=line, runs=[], handed_runs=[], rows=[SimpleNamespace(holes=[hole])])
        fragment = SimpleNamespace(
            function_prints=[SimpleNamespace(owner=f"{rel}::broker", runs=[], statements=[statement])],
            key_froms=[],
            entities=[],
        )
        with sql.across_calls(calls):
            heldfrom.hole_ways(fragment, heldfrom._Reader(calls, record, [], set(), trees, cap=cap), trees)
        return hole

    whole = read(9)
    assert (len(whole.sources), whole.way_stops) == (9, [])
    assert sorted(step.call for one in whole.sources if one.name == "1" for step in one.through) == ["f''", "f''", "float", "int"]
    merged = read(8)
    assert sorted((one.kind, one.name, [step.at for step in one.through if step.call == "f''"]) for one in merged.sources) == [
        ("constant", "'  skip site='", [skipped]),
        ("constant", "'  use site='", [made]),
        ("constant", "' criteria=+use'", [made]),
        ("constant", "' criteria=-skip'", [skipped]),
        ("constant", "' with weight='", [made]),
        ("constant", "1", [made]),
        ("parameter", "sites", [skipped]),
        ("parameter", "sites", [made]),
    ]
    assert [(one.kind, one.what) for one in merged.way_stops] == [("sources_merged", "9 sources, 8 kept")]
    (weight,) = [one for one in merged.sources if one.name == "1"]
    assert [step.call for step in weight.through] == ["float", "f''"]
    capped = read(7)
    assert (capped.sources, [one.kind for one in capped.way_stops]) == ([], ["sources_merged", "sources_capped"])


#: BB-4's shape (pin s TaskBuffer.storeJobs 288-292, JediTaskSpec.makeFQANs 931-941, JobGenerator 836 / 845):
#: storeJobs takes its VO from the first path segment of an FQAN, a regex group of an element of ``fqans``.
BB4_SPEC = """\
class JediTaskSpec:
    def __init__(self):
        self.vo = None
        self.workingGroup = None

    def makeFQANs(self):
        if self.workingGroup is not None:
            fqan = f"/{self.vo}/{self.workingGroup}/Role=production"  # PROD
        else:
            if self.vo is not None:
                fqan = f"/{self.vo}/Role=NULL"  # NULL
            else:
                return []
        return [fqan]
"""

BB4_BUFFER = """\
import re

PAT = re.compile("x([0-9]+)", re.I)


class TaskBuffer:
    def storeJobs(self, jobs, user, fqans=[], userVO="atlas"):
        for tmpFQAN in fqans:
            match = re.search("^/([^/]+)/", tmpFQAN)
            if match is not None:
                userVO = match.group(1)  # GROUP
                break
        print(f"{userVO}")  # PRINT

    def others(self, text, pattern):
        a, b = re.match("([a-z]+)-([a-z]+)", text).groups()  # GROUPS
        c = re.search("a(b)", text, re.I | re.M)[1]  # ITEM
        d = PAT.match(text).group(1)  # COMPILED
        e = re.search(pattern, text).group(1)  # OPEN
        m = re.match("y", text)
        if a:
            m = re.match("z", text)
        f = m.group(0)  # TWICE
        g = re.match("([a-z]+)-([a-z]+)", text).groups()[1]  # GROUPS_ITEM
        print(f"{a} {b} {c} {d} {e} {f} {g}")  # OTHERS
"""

BB4_GENERATOR = """\
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec
from pandaserver.taskbuffer.TaskBuffer import TaskBuffer


class Generator:
    taskBufferIF: TaskBuffer

    def run(self, taskSpec: JediTaskSpec, jobs):
        fqans = taskSpec.makeFQANs()
        self.taskBufferIF.storeJobs(jobs, taskSpec.userName, fqans=fqans)  # STORE
"""


def _bb4(tmp_path, owner: str, mark: str, expressions: tuple[str, ...]):
    """:data:`BB4_BUFFER` and the rest: the holes *expressions* of *owner*'s print at *mark*, read by
    :func:`heldfrom.hole_ways`, and the reader after, its parameters read on (``reader.parameters``)."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandaserver/taskbuffer/TaskBuffer.py"
    files = {
        "pandaserver/taskbuffer/JediTaskSpec.py": BB4_SPEC,
        rel: BB4_BUFFER,
        "pandajedi/jediorder/Generator.py": BB4_GENERATOR,
    }
    modules, calls, record = _keyed_corpus(tmp_path, files)
    trees = {module.rel_path: module.tree for module in modules}
    holes = {expression: SkeletonHole(expression=expression, prints="token") for expression in expressions}
    statement = SimpleNamespace(line=_x_line(BB4_BUFFER, mark), runs=[], handed_runs=[], rows=[SimpleNamespace(holes=list(holes.values()))])
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=f"{rel}::TaskBuffer.{owner}", runs=[], statements=[statement])],
        key_froms=[],
        entities=[],
    )
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), trees)
        heldfrom.hole_ways(fragment, reader, trees)
        reader.queue([source for hole in holes.values() for source in hole.sources])
        reader.settle()
    return holes, reader


def _parts(source) -> list[tuple[str, str, int]]:
    return [(one.call, one.gives, one.after_steps) for one in source.through]


def test_a_regex_group_is_a_part_of_the_text_it_takes_it_from(tmp_path):
    """BB-4 (P58): storeJobs' ``userVO = match.group(1)`` after ``match = re.search("^/([^/]+)/", tmpFQAN)`` is a part
    of ``tmpFQAN``, an element of ``fqans``: the way goes on to the parameter through the match spelled with its
    pattern and group, the text ``_`` (gives ``part``, taken after the element step) -- and so ``fqans`` is read, to
    JobGenerator's ``taskSpec.makeFQANs()``: f-strings of the task's ``vo`` and ``workingGroup``.  The pattern is not
    run."""
    holes, reader = _bb4(tmp_path, "storeJobs", "# PRINT", ("userVO",))

    parted = [one for one in holes["userVO"].sources if one.kind == "parameter" and one.name == "fqans"]
    assert [(one.steps, _parts(one)) for one in parted] == [
        (["[*]"], [("re.search('^/([^/]+)/', _).group(1)", "part", 1)])
    ]
    (fqans,) = [one for one in reader.parameters.values() if one.parameter == "fqans"]
    made = f"pandaserver/taskbuffer/JediTaskSpec.py:{_x_line(BB4_SPEC, '# PROD')}"
    assert ("parameter", "taskSpec", [".vo"], [("f''", made)]) in [
        (one.kind, one.name, one.steps, [(step.call, step.at) for step in one.through]) for one in fqans.sources
    ]


def _bb4_others(tmp_path, *names: str) -> dict[str, list]:
    """The sources of ``others``' holes *names*, as (kind, name, steps, the through's call, gives, after_steps)."""
    holes, _reader = _bb4(tmp_path, "others", "# OTHERS", names)
    return {name: [(one.kind, one.name, one.steps, _parts(one)) for one in holes[name].sources] for name in names}


def test_a_regex_match_s_groups_is_a_tuple_of_parts_indexed_after_it(tmp_path):
    """``.groups()`` is a tuple of parts of the text: the index taken after it stays on the way (``a, b``: ``[0]``,
    ``[1]`` past the through; ``.groups()[1]`` the same)."""
    said = _bb4_others(tmp_path, "a", "b", "g")
    groups = "re.match('([a-z]+)-([a-z]+)', _).groups()"

    assert said == {
        "a": [("parameter", "text", ["[0]"], [(groups, "part", 0)])],
        "b": [("parameter", "text", ["[1]"], [(groups, "part", 0)])],
        "g": [("parameter", "text", ["[1]"], [(groups, "part", 0)])],
    }


def test_a_regex_match_s_item_is_a_part_with_its_flags(tmp_path):
    """``M[1]`` is ``M.group(1)``, the flags spelled with the pattern (``re.I | re.M``)."""
    said = _bb4_others(tmp_path, "c")

    assert said == {"c": [("parameter", "text", [], [("re.search('a(b)', _, re.I | re.M)[1]", "part", 0)])]}


def test_a_compiled_pattern_s_match_is_read_with_the_compile_s_pattern_and_an_unread_one_stays_a_call(tmp_path):
    """A compiled pattern's ``.match`` is spelled with the module's ``re.compile`` pattern and flags; a pattern no
    constant spells and a match bound twice stay the call they were (``KEY_CALL``).  Each spelling parses."""
    said = _bb4_others(tmp_path, "d", "e", "f")

    assert said == {
        "d": [("parameter", "text", [], [("re.compile('x([0-9]+)', re.I).match(_).group(1)", "part", 0)])],
        "e": [("call", "re.search(pattern, text).group", [], [])],
        "f": [("call", "m.group", [], [])],
    }
    assert ast.parse("re.compile('x([0-9]+)', re.I).match(_).group(1)", mode="eval")


# P58 part 1, the querier's NR-J-7424719827-prodUserName: pin s's getTasksToBeProcessed_JEDI shape -- the task made
# and filled in a callee (2130-2131), handed to a check that may store its userName (3360 -> 2272, under 2259's
# label test), copied (3375), changed (3460), appended into an item of a map made empty (3487 / 3491), and the items
# put into the list returned (3534-3538).
P58_SPEC = """\
class JediTaskSpec:
    def __init__(self):
        self.userName = None
        self.origUserName = None
        self.prodSourceLabel = None
        self.jobParamsTemplate = None

    def pack(self, values):
        self.userName = values[0]
        self.prodSourceLabel = values[1]
"""
P58_PROXY = """\
import copy

from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


class TaskComplexModule:
    def _read_task(self, task_id):
        self.cur.execute("SELECT userName, prodSourceLabel FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:id", {":id": task_id})
        res = self.cur.fetchone()
        spec = JediTaskSpec()
        spec.pack(res)  # FILL
        return spec

    def _check_task(self, task_id, original_task_spec):
        if original_task_spec.prodSourceLabel in ["user"]:
            self.cur.execute("SELECT dn FROM ATLAS_PANDA.users WHERE name=:name", {":name": original_task_spec.userName})
            res = self.cur.fetchone()
            original_task_spec.origUserName = original_task_spec.userName  # ORIG
            (original_task_spec.userName,) = res  # DN
        return True

    def getTasksToBeProcessed_JEDI(self, task_ids, cloud, tmp_log):
        return_map = {}
        for task_id in task_ids:
            orig_task_spec = self._read_task(task_id)  # READ
            self._check_task(task_id, orig_task_spec)  # CHECK
            return_map[task_id] = []
            task_spec = copy.copy(orig_task_spec)
            task_spec.jobParamsTemplate = "x"  # TEMPLATE
            return_map[task_id].append((task_spec, cloud))  # PUT
        return_list = []
        for task_id, task_list in return_map.items():
            return_list.append((task_id, task_list))  # LIST
        tmp_log.debug(f"returning {return_list}")  # RETURN
        return return_list
"""


def _p58_objects(tmp_path) -> list:
    """The ways ending at the task object, at any depth of the sources of getTasksToBeProcessed_JEDI's print hole
    ``return_list`` (:func:`heldfrom.hole_ways`), with the change each was found in."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
    files = {"pandaserver/taskbuffer/JediTaskSpec.py": P58_SPEC, rel: P58_PROXY}
    modules, calls, record = _keyed_corpus(tmp_path, files)
    trees = {module.rel_path: module.tree for module in modules}
    hole = SkeletonHole(expression="return_list", prints="token")
    statement = SimpleNamespace(line=_x_line(P58_PROXY, "# RETURN"), runs=[], handed_runs=[], rows=[SimpleNamespace(holes=[hole])])
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=f"{rel}::TaskComplexModule.getTasksToBeProcessed_JEDI", runs=[], statements=[statement])],
        key_froms=[],
        entities=[],
    )
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), trees)
        heldfrom.hole_ways(fragment, reader, trees)
    found: list = []

    def walk(sources, put):
        for one in sources:
            if one.kind == "object" and one.name == "JediTaskSpec":
                found.append((put, one))
            for change in one.changes:
                walk(change.value, change)

    walk(hole.sources, None)
    return found


def test_a_stored_object_carries_its_own_changes_by_where_and_how_past_the_level_it_carries_their_values(tmp_path):
    """P58 part 1: the task appended at PUT into an item of ``return_map`` that ``return_list`` holds is one put below
    the level whose values carry their changes.  It carries every change of its own on its way all the same -- the
    fill's stores in the callee (FILL), the check's ORIG and DN through the call handing it the object (CHECK), the
    store after the copy (TEMPLATE) --, in order, by where and how only: no value read, each with a stop
    ``uncarried``.  The put has no stop of its own.  A reader takes the last store of ``.userName`` -- DN, through
    CHECK -- and reads what it stored where the change is a parameter's (its SetFrom)."""
    rel = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"
    spec = "pandaserver/taskbuffer/JediTaskSpec.py"

    def at(marker: str) -> str:
        return f"{rel}:{_x_line(P58_PROXY, marker)}"

    ((put, task),) = _p58_objects(tmp_path)
    assert (put.at, put.value_stops) == (at("# PUT"), [])
    assert (task.route, task.paths) == ([at("# READ")], ["[0]"])
    assert [(one.at, one.kind, one.key, one.via, one.value) for one in task.changes] == [
        (f"{spec}:{_x_line(P58_SPEC, 'self.userName = values[0]')}", "store", ".userName", [at("# FILL")], []),
        (f"{spec}:{_x_line(P58_SPEC, 'self.prodSourceLabel = values[1]')}", "store", ".prodSourceLabel", [at("# FILL")], []),
        (at("# ORIG"), "store", ".origUserName", [at("# CHECK")], []),
        (at("# DN"), "store", ".userName", [at("# CHECK")], []),
        (at("# TEMPLATE"), "store", ".jobParamsTemplate", [], []),
    ]
    assert [[(stop.kind, stop.name, stop.what) for stop in one.value_stops] for one in task.changes] == [
        [("uncarried", "JediTaskSpec", one.at)] for one in task.changes
    ]


# P58 part 1: ddm.convert_list_dataset_replicas' shape (1150-1185) and DataCarousel._get_full_replicas_per_type's
# (927-937) -- an element of a call's result stored into at keys, appended to a list made empty, then each its "rse"
# taken as the key of a map returned, a caller putting those keys into a list.
P58_DDM = """\
class Key:
    def __init__(self):
        self.name = None


class Rucio:
    def convert(self, client, scope, dsn):
        retMap = {}
        items = []
        itr = client.list_dataset_replicas_vp(scope, dsn)
        for item in itr:
            if item["vp"]:
                if "length" not in item:
                    item["length"] = 1  # LENGTH
                if "site" in item and "rse" not in item:
                    item["rse"] = item["site"]  # RSE
                items.append(item)
        for item in items:
            rse = item["rse"]
            retMap[rse] = [{"total": item["length"]}]
        return retMap

    def keyed(self):
        out = {}
        key = Key()
        key.name = "x"  # NAMED
        out[key] = 1
        return out

    def use(self, client, tmpLog):
        tape = []
        for rse in self.convert(client, "s", "d"):
            tape.append(rse)  # TAPE
        names = []
        for key in self.keyed():
            names.append(key)  # NAMES
        ret = {"tape": tape, "names": names}
        tmpLog.debug(f"{ret}")  # PRINT
"""


def test_a_key_put_into_a_container_carries_its_own_changes_by_identity(tmp_path):
    """P58 part 1: ``rse = item["rse"]`` keys ``retMap``, *item* an element stored at the append with its own stores
    (LENGTH, RSE).  A key put into a container is a stored value: it carries its own changes by where and how -- the
    caller's ``rse``, put at TAPE, both stores, each with its key (the reader picks by the key, as it does a full
    change's) and a stop ``uncarried``; a Key object its store (NAMED), read where the key is put, the same way."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandaserver/dataservice/ddm.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: P58_DDM})
    trees = {module.rel_path: module.tree for module in modules}
    hole = SkeletonHole(expression="ret", prints="token")
    statement = SimpleNamespace(line=_x_line(P58_DDM, "# PRINT"), runs=[], handed_runs=[], rows=[SimpleNamespace(holes=[hole])])
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=f"{rel}::Rucio.use", runs=[], statements=[statement])], key_froms=[], entities=[]
    )
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), trees)
        heldfrom.hole_ways(fragment, reader, trees)

    def at(marker: str) -> str:
        return f"{rel}:{_x_line(P58_DDM, marker)}"

    (tape,) = [one for source in hole.sources for one in source.changes if one.at == at("# TAPE")]
    ((rse,),) = [[one for one in tape.value if one.steps == ["[*]", "['rse']"]]]
    assert rse.name == "client.list_dataset_replicas_vp"
    assert [(one.at, one.kind, one.key, one.value, [(stop.kind, stop.what) for stop in one.value_stops]) for one in rse.changes] == [
        (at("# LENGTH"), "store", "'length'", [], [("uncarried", at("# LENGTH"))]),
        (at("# RSE"), "store", "'rse'", [], [("uncarried", at("# RSE"))]),
    ]
    assert tape.value_stops == []
    (names,) = [one for source in hole.sources for one in source.changes if one.at == at("# NAMES")]
    ((key,),) = [names.value]
    assert (key.kind, key.name) == ("object", "Key")
    assert [(one.at, one.kind, one.key, one.value, [(stop.kind, stop.what) for stop in one.value_stops]) for one in key.changes] == [
        (at("# NAMED"), "store", ".name", [], [("uncarried", at("# NAMED"))])
    ]


# P58 part 1: event_picker.get_options_from_file's shape (140-186) and get_jedi_task_id's (188-205) -- a dict display
# whose item a line appends to (173), another of its items stored filtered from its own elements (175-177), the dict
# returned and handed on.  The elements carry the dict's append, an inner put a step past an element turns into a put
# of its value; stored again, the element carries it by identity, and what the append put is not read.
P58_PICKER = """\
import re


class EventPicker:
    def get_options_from_file(self):
        options = {
            "runEvent": [],
            "inputFileList": [],
            "params": "",
        }
        for tmp_line in self.event_picking_file:
            tmp_match = re.search("^([^=]+)=(.+)$", tmp_line)
            if tmp_match is not None:
                key, value = tmp_match.groups()
                if key in options:
                    if key == "runEvent":
                        tmp_run_event = value.split(",")
                        options[key].append(tmp_run_event)  # APPEND
                    elif key == "inputFileList":
                        options[key] = value.split(",")
                        options[key] = [item for item in options[key] if item != ""]  # FILTER
                    else:
                        options[key] = value  # STORE
        return options

    def get_jedi_task_id(self, options):
        self.params = options["params"]  # PARAMS
        return self.params

    def run(self):
        options = self.get_options_from_file()
        return self.get_jedi_task_id(options)
"""


def test_an_inner_put_a_stored_element_carries_by_identity_has_its_value_not_read(tmp_path):
    """P58 part 1: the elements of ``options[key]`` FILTER stores carry the dict's APPEND -- an inner put, which a step
    past an element turns into a put of its value with that value still to read.  Stored, each carries the APPEND by
    where and how: its value is never read (none on any of them, the pin's 2,340 readings of event_picker 173 left
    out), a stop ``uncarried`` on each."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandaserver/dataservice/event_picker.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: P58_PICKER})
    trees = {module.rel_path: module.tree for module in modules}
    hole = SkeletonHole(expression="options", prints="token")
    statement = SimpleNamespace(line=_x_line(P58_PICKER, "# PARAMS"), runs=[], handed_runs=[], rows=[SimpleNamespace(holes=[hole])])
    fragment = SimpleNamespace(
        function_prints=[SimpleNamespace(owner=f"{rel}::EventPicker.get_jedi_task_id", runs=[], statements=[statement])],
        key_froms=[],
        entities=[],
    )
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), trees)
        heldfrom.hole_ways(fragment, reader, trees)
        reader.queue(list(hole.sources))
        reader.settle()
    append = f"{rel}:{_x_line(P58_PICKER, '# APPEND')}"
    carried: list = []

    def walk(sources) -> None:
        for source in sources:
            for change in source.changes:
                if change.at == append and [stop.kind for stop in change.value_stops] == ["uncarried"]:
                    carried.append(change)
                walk(change.value)

    walk(hole.sources)
    for one in reader.parameters.values():
        walk(one.sources)
    assert {one.kind for one in carried} == {"inner", "method"}
    assert [one.value for one in carried] == [[] for _ in carried]


# P145: getTasksToRefine_JEDI's shape (task_standalone_module 1129-1388) -- a list made empty, appended a new task's
# tuple with the literal 'registered' and a selected task's tuple with its row's status --, handed to a ListWithLock
# (TaskRefiner 65-80) a thread takes one turn's tuples from (129-135), storing the status in a spec and handing it in a
# list to a write (220-226).
P145_PROXY = """\
class TaskStandaloneModule:
    def getTasksToRefine_JEDI(self, vo):
        retTaskIDs = []
        self.cur.execute("SELECT taskid,parent_tid FROM ATLAS_DEFT.T_TASK WHERE vo=:vo ", {":vo": vo})
        resList = self.cur.fetchall()
        for jediTaskID, parent_tid in resList:
            retTaskIDs.append((jediTaskID, None, "registered", parent_tid))  # NEW
        self.cur.execute("SELECT jediTaskID,splitRule,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE vo=:vo ", {":vo": vo})
        resList = self.cur.fetchall()
        for jediTaskID, splitRule, taskStatus, parent_tid in resList:
            retTaskIDs.append((jediTaskID, splitRule, taskStatus, parent_tid))  # SELECTED
        return retTaskIDs

    def updateTask_JEDI(self, jediTaskID, oldStatus):
        pass
"""
P145_LIST = """\
import threading


class ListWithLock:
    def __init__(self, dataList):
        self.lock = threading.Lock()
        self.dataList = dataList
        self.dataIndex = 0

    def get(self, num):
        self.lock.acquire()
        retList = self.dataList[self.dataIndex : self.dataIndex + num]
        self.dataIndex += len(retList)
        self.lock.release()
        return retList
"""
P145_REFINER = """\
from pandajedi.jedicore.ThreadUtils import ListWithLock
from pandaserver.taskbuffer.db_proxy_mods.task_standalone_module import TaskStandaloneModule


class TaskRefiner:
    def __init__(self, taskBufferIF: TaskStandaloneModule):
        self.taskBufferIF = taskBufferIF

    def start(self, vo, impl):
        tmpList = self.taskBufferIF.getTasksToRefine_JEDI(vo)
        taskList = ListWithLock(tmpList)
        thr = TaskRefinerThread(taskList, self.taskBufferIF)
        thr.runImpl(impl)


class TaskRefinerThread:
    def __init__(self, taskList: ListWithLock, taskBufferIF: TaskStandaloneModule):
        self.taskList = taskList
        self.taskBufferIF = taskBufferIF

    def runImpl(self, impl):
        taskList = self.taskList.get(10)
        for jediTaskID, splitRule, taskStatus, parent_tid in taskList:
            impl.taskSpec.status = taskStatus  # ESCAPE
            self.taskBufferIF.updateTask_JEDI(jediTaskID, oldStatus=[taskStatus])  # UPDATE
"""


def _p145(tmp_path) -> dict:
    """The ParameterFroms of P145's shape: the thread's taskList and the write's oldStatus."""
    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_standalone_module.py"
    listing = "pandajedi/jedicore/ThreadUtils.py"
    refiner = "pandajedi/jediorder/TaskRefiner.py"
    modules, calls, record = _keyed_corpus(tmp_path, {proxy: P145_PROXY, listing: P145_LIST, refiner: P145_REFINER})
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    trees = {module.rel_path: module.tree for module in modules}

    def function(rel: str, name: str, cls: str) -> ast.FunctionDef:
        owner = next(node for node in ast.walk(trees[rel]) if isinstance(node, ast.ClassDef) and node.name == cls)
        return next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name)

    asked = [
        (refiner, function(refiner, "__init__", "TaskRefinerThread"), "taskList"),
        (proxy, function(proxy, "updateTask_JEDI", "TaskStandaloneModule"), "oldStatus"),
    ]
    with sql.across_calls(calls):
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor).statements, MAP_ID, VERSION)
        _guards, parameters, *_rest = heldfrom.guard_froms([], sites, trees, calls, record, parameters=asked)
    return {one.parameter: one for one in parameters if one.parameter in ("taskList", "oldStatus")}


def test_a_turn_s_list_item_read_through_the_records_ends_at_values_no_change_in_place_reaches(tmp_path):
    """P145: the write's oldStatus is the turn's ``taskStatus``, ``self.taskList`` [.dataList, [*], [2]], with the
    escape of that value into ``impl.taskSpec.status`` (ESCAPE) on the way.  Read on through the records -- the
    thread's taskList, a ListWithLock whose elements are the list it was made with, a list made empty whose puts
    hold the tuples (NEW, SELECTED) --, item [2] is the literal 'registered' or the row's status: values no change in
    place reaches, so the escape changes neither (HeldSource.changes)."""
    found = _p145(tmp_path)
    refiner = "pandajedi/jediorder/TaskRefiner.py"
    proxy = "pandaserver/taskbuffer/db_proxy_mods/task_standalone_module.py"

    (way,) = [one for one in found["oldStatus"].sources if one.kind == "self_field"]
    assert (way.name, way.steps) == ("self.taskList", [".dataList", "[*]", "[2]"])
    assert [(one.at, one.kind, one.what) for one in way.changes] == [
        (f"{refiner}:{_x_line(P145_REFINER, '# ESCAPE')}", "escaped", "impl.taskSpec.status")
    ]

    ((wrapper,),) = [[one for one in found["taskList"].sources if one.kind == "object"]]
    (element,) = wrapper.elements
    assert (element.name, element.made_empty) == ("[]", "collection")
    values, stays = heldfrom.held_elements(element, "[*]")
    assert not stays
    items = [one for one in values if one.paths == ["[2]"]]
    assert sorted((one.kind, one.name if one.kind == "constant" else one.column) for one in items) == [
        ("constant", "'registered'"),
        ("rows", "jedi_tasks.status"),
    ]
    assert {one.at[0] if one.at else "" for one in items if one.kind == "constant"} == {f"{proxy}:{_x_line(P145_PROXY, '# NEW')}"}
    assert [(one.steps, one.through, one.changes) for one in items] == [([], [], []), ([], [], [])]


# BD-3 (P83): RefinerUtils.get_initial_global_share's shape (118-148) -- get_share_for_task's literal "Undefined" bound
# in one branch, raised on right after, the name returned after the branches --, and the shapes that must keep the
# constant: a break leaving the test's loop, a break in the test's body, a raise a handler catches, a break between
# the binding and the test, a read before the test or in its body, a test the constant does not take.
BD3_SHARES = """\
class TaskBuffer:
    def get_share_for_task(self, task):
        selected_share_name = "Undefined"
        for share in self.leave_shares:
            if share.matches(task):
                selected_share_name = share.name
                break
        return selected_share_name

    def is_valid_share(self, name):
        return name in self.shares


def get_initial_global_share(task_buffer: TaskBuffer, task_param_map, task_spec):
    if "gshare" in task_param_map and task_buffer.is_valid_share(task_param_map["gshare"]):
        gshare = task_param_map["gshare"]
    else:
        gshare = task_buffer.get_share_for_task(task_spec)
        if gshare == "Undefined":
            raise RuntimeError("task definition does not match any global share")
    return gshare


def scan(items):
    found = "none"
    for one in items:
        found = "Undefined"
        if found == "Undefined":
            break
    return found


def guarded(items):
    value = "none"
    for one in items:
        value = "Undefined"
        if value == "Undefined":
            if one:
                break
            raise RuntimeError("no share")
    return value


def caught():
    try:
        share = "Undefined"
        if share == "Undefined":
            raise RuntimeError("no share")
    except RuntimeError:
        return share
    return share


def between(items):
    mark = "none"
    for one in items:
        mark = "Undefined"
        if one:
            break
        if mark == "Undefined":
            raise RuntimeError("no share")
    return mark


def fine():
    label = "Fine"
    if label == "Undefined":
        raise RuntimeError("no share")
    return label


def early(tmpLog):
    share = "Undefined"
    tmpLog.debug(f"{share}")  # BEFORE
    if share == "Undefined":
        tmpLog.error(f"{share}")  # INSIDE
        raise RuntimeError("no share")
    return share


def looped(items, flag):
    if flag:
        share = "Undefined"
        for one in items:
            if one:
                break
        if share == "Undefined":
            raise RuntimeError("no share")
    else:
        share = "ok"
    return share


def only(flag):
    if flag:
        share = "Undefined"
        if share == "Undefined":
            raise RuntimeError("no share")
    else:
        share = "Undefined"
        if share == "Undefined":
            raise RuntimeError("no share")
    return share


class Caller:
    def run(self, buf: TaskBuffer, params, task, items, flag, tmpLog):
        share = get_initial_global_share(buf, params, task)
        scanned = scan(items)
        kept = guarded(items)
        handled = caught()
        marked = between(items)
        labelled = fine()
        nothing = only(flag)
        cycled = looped(items, flag)
        tmpLog.debug(f"{share} {scanned} {kept} {handled} {marked} {labelled} {nothing} {cycled}")  # PRINT
"""


def _bd3(tmp_path, owner: str, mark: str, expressions: tuple[str, ...]) -> dict:
    """The sources and way stops of *owner*'s print at *mark*, holes *expressions*, read by hole_ways."""
    from types import SimpleNamespace

    from bamboo.codemap.models import SkeletonHole

    rel = "pandajedi/jedirefine/RefinerUtils.py"
    modules, calls, record = _keyed_corpus(tmp_path, {rel: BD3_SHARES})
    trees = {module.rel_path: module.tree for module in modules}
    holes = {expression: SkeletonHole(expression=expression, prints="token") for expression in expressions}
    statement = SimpleNamespace(line=_x_line(BD3_SHARES, mark), runs=[], handed_runs=[], rows=[SimpleNamespace(holes=list(holes.values()))])
    fragment = SimpleNamespace(function_prints=[SimpleNamespace(owner=f"{rel}::{owner}", runs=[], statements=[statement])], key_froms=[], entities=[])
    with sql.across_calls(calls):
        reader = heldfrom._Reader(calls, record, [], set(), trees)
        heldfrom.hole_ways(fragment, reader, trees)
    return {
        expression: (
            sorted((one.kind, one.name) for one in hole.sources if one.kind == "constant"),
            [(stop.kind, stop.what) for stop in hole.way_stops if stop.kind == "ruled_out"],
        )
        for expression, hole in holes.items()
    }


def test_a_constant_a_test_after_its_binding_raises_on_is_not_what_the_return_gives(tmp_path):
    """BD-3 (P83): get_initial_global_share binds gshare to get_share_for_task's "Undefined" in one branch and raises
    on it right after; its ``return gshare`` never gives it -- the extractCommon 501's value has no "Undefined".  A
    loop between whose break is its own does not let it through (``looped``).  Where every binding's constant goes so
    (``only``), a stop ``ruled_out`` names the tests."""
    said = _bd3(tmp_path, "Caller.run", "# PRINT", ("share", "nothing", "cycled"))
    only_tests = [number for number, line in enumerate(BD3_SHARES.splitlines(), 1) if "if share ==" in line and number > _x_line(BD3_SHARES, "def only")]

    assert said["share"][0] == []
    assert said["cycled"][0] == [("constant", "'ok'")]
    assert said["nothing"] == ([], [("ruled_out", ", ".join(map(str, only_tests)))])


def test_a_constant_a_test_may_let_through_stays(tmp_path):
    """BD-3's counter-cases keep the constant: getDatasetsWithJediTaskID_JEDI's break out of the loop the return
    follows (``scan``), a break in the test's body (``guarded``), a raise a handler of the function catches and
    returns past (``caught``), a break between the binding and the test (``between``), and a test the constant does
    not take (``fine``)."""
    said = _bd3(tmp_path, "Caller.run", "# PRINT", ("scanned", "kept", "handled", "marked", "labelled"))

    assert said["scanned"][0] == [("constant", "'Undefined'"), ("constant", "'none'")]
    assert said["kept"][0] == [("constant", "'Undefined'"), ("constant", "'none'")]
    assert said["handled"][0] == [("constant", "'Undefined'")]
    assert said["marked"][0] == [("constant", "'Undefined'"), ("constant", "'none'")]
    assert said["labelled"][0] == [("constant", "'Fine'")]


def test_a_read_before_the_test_or_in_its_body_keeps_the_constant(tmp_path):
    """BD-3: the test rules the constant out only past it -- a read between the binding and the test (BEFORE), and one
    in the test's own body (INSIDE), hold it."""
    before = _bd3(tmp_path / "before", "early", "# BEFORE", ("share",))
    inside = _bd3(tmp_path / "inside", "early", "# INSIDE", ("share",))

    assert before["share"][0] == [("constant", "'Undefined'")]
    assert inside["share"][0] == [("constant", "'Undefined'")]


# P90 Q3 (U and K-B): ContentsFeederThread.feed_contents_to_tasks' shape.  156 unpacks taskSpec from
# getTaskWithID_JEDI on a receiver declared as the interface or the buffer; the buffer hands the proxy's result
# straight back, and the proxy packs the row it selected by its parameter.
P90_SPEC = """\
class JediTaskSpec:
    _attributes = ("jediTaskID", "status", "parent_tid")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)

    def pack(self, values):
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)

    def setOnHold(self):
        self.status = "pending"
"""

P90_TASKS = """\
from pkg.spec import JediTaskSpec


class TaskModule:
    def record_task_status_change(self, jedi_task_id):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jedi_task_id})

    def updateTaskStatus(self, jediTaskID, taskSpec):
        sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":status": taskSpec.status, ":jediTaskID": jediTaskID})
        self.record_task_status_change(jediTaskID)

    def getTaskWithID_JEDI(self, jediTaskID):
        failedRet = False, None
        sql = "SELECT jediTaskID,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        self.cur.execute(sql, varMap)
        res = self.cur.fetchone()
        if self.broken:
            return failedRet
        if res is not None:
            taskSpec = JediTaskSpec()
            taskSpec.pack(res)
        else:
            taskSpec = None
        return True, taskSpec

    def getTaskOrNew(self, jediTaskID):
        sql = "SELECT jediTaskID,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})
        res = self.cur.fetchone()
        if res is None:
            return JediTaskSpec()
        taskSpec = JediTaskSpec()
        taskSpec.pack(res)
        return taskSpec

    def getTaskPatched(self, jediTaskID, name, value):
        sql = "SELECT jediTaskID,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})
        res = self.cur.fetchone()
        taskSpec = JediTaskSpec()
        taskSpec.pack(res)
        setattr(taskSpec, name, value)
        return taskSpec

    def getTaskRepacked(self, jediTaskID, parent_tid):
        sql = "SELECT jediTaskID,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})
        res = self.cur.fetchone()
        taskSpec = JediTaskSpec()
        taskSpec.pack(res)
        self.cur.execute(sql, {":jediTaskID": parent_tid})
        res = self.cur.fetchone()
        taskSpec.pack(res)
        return taskSpec

    def getTaskByName(self, task_name):
        jediTaskID = int(task_name)
        sql = "SELECT jediTaskID,status,parent_tid FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jediTaskID})
        res = self.cur.fetchone()
        taskSpec = JediTaskSpec()
        taskSpec.pack(res)
        return taskSpec
"""

P90_BUFFER = """\
from pkg.spec import JediTaskSpec
from pkg.tasks import TaskModule


class TaskBuffer:
    def __init__(self):
        self.proxy = TaskModule()

    def getTaskWithID_JEDI(self, jediTaskID: int) -> tuple[bool, JediTaskSpec | None]:
        return self.proxy.getTaskWithID_JEDI(jediTaskID)

    def getTaskOrNew(self, jediTaskID: int) -> JediTaskSpec:
        return self.proxy.getTaskOrNew(jediTaskID)

    def getTaskByName(self, task_name: str) -> JediTaskSpec:
        return self.proxy.getTaskByName(task_name)

    def getTaskPatched(self, jediTaskID: int, name: str, value: int) -> JediTaskSpec:
        return self.proxy.getTaskPatched(jediTaskID, name, value)

    def getTaskRepacked(self, jediTaskID: int, parent_tid: int) -> JediTaskSpec:
        return self.proxy.getTaskRepacked(jediTaskID, parent_tid)

    def updateTaskStatus(self, jediTaskID: int, taskSpec: JediTaskSpec) -> None:
        self.proxy.updateTaskStatus(jediTaskID, taskSpec)


class OtherBuffer:
    def getTaskWithID_JEDI(self, jediTaskID: int) -> tuple[bool, JediTaskSpec | None]:
        return False, None
"""

P90_FACE = """\
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pkg.buffer import TaskBuffer

    _Proxied: Any = TaskBuffer
else:
    _Proxied = object


class TaskBufferInterface(_Proxied):
    def __init__(self):
        self.interface = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self.interface, name)
"""

P90_FEEDER = """\
from pkg.buffer import OtherBuffer, TaskBuffer
from pkg.face import TaskBufferInterface


class Feeder:
    def __init__(self, taskbufferIF: "TaskBufferInterface | TaskBuffer", other: "TaskBuffer | OtherBuffer"):
        self.taskBufferIF = taskbufferIF
        self.other = other

    def feed(self, task_list, broken):
        for jediTaskID, dsList in task_list:
            tmpStat, taskSpec = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID)  # F0
            if not tmpStat or taskSpec is None:
                continue
            if broken:
                taskSpec.status = "tobroken"  # A1
            else:
                taskSpec.setOnHold()  # A2
            self.taskBufferIF.updateTaskStatus(jediTaskID, taskSpec)  # H1

    def parent(self, jediTaskID):
        tmpStat, taskSpec = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID)  # P0
        if taskSpec is None:
            return
        tmpStat, parentSpec = self.taskBufferIF.getTaskWithID_JEDI(taskSpec.parent_tid)  # P1
        if parentSpec is None:
            return
        parentSpec.status = "broken"  # A3
        self.taskBufferIF.updateTaskStatus(jediTaskID, parentSpec)  # H3

    def rebound(self, task_list, other):
        for jediTaskID, dsList in task_list:
            tmpStat, taskSpec = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID)
            if taskSpec is None:
                continue
            taskSpec.status = "tobroken"  # A4
            jediTaskID = other
            self.taskBufferIF.updateTaskStatus(jediTaskID, taskSpec)  # H4

    def or_new(self, buffer: TaskBuffer, jediTaskID):
        taskSpec = buffer.getTaskOrNew(jediTaskID)
        taskSpec.status = "tobroken"  # A5
        buffer.updateTaskStatus(jediTaskID, taskSpec)  # H5

    def by_name(self, buffer: TaskBuffer, task_name, jediTaskID):
        taskSpec = buffer.getTaskByName(task_name)
        taskSpec.status = "tobroken"  # A6
        buffer.updateTaskStatus(jediTaskID, taskSpec)  # H6

    def patched(self, buffer: TaskBuffer, jediTaskID, name, value):
        taskSpec = buffer.getTaskPatched(jediTaskID, name, value)
        taskSpec.status = "tobroken"  # A7
        buffer.updateTaskStatus(jediTaskID, taskSpec)  # H7

    def repacked(self, buffer: TaskBuffer, jediTaskID, parent_tid):
        taskSpec = buffer.getTaskRepacked(jediTaskID, parent_tid)
        taskSpec.status = "tobroken"  # A8
        buffer.updateTaskStatus(jediTaskID, taskSpec)  # H8

    def kept(self, jediTaskID):
        tmpStat, self.held = self.taskBufferIF.getTaskWithID_JEDI(jediTaskID)  # K1

    def whole(self, jediTaskID):
        taskSpec = self.taskBufferIF.getTaskOrNew(jediTaskID)
        taskSpec.setOnHold()  # U2

    def apart(self, jediTaskID):
        tmpStat, taskSpec = self.other.getTaskWithID_JEDI(jediTaskID)
        if taskSpec is None:
            return
        taskSpec.setOnHold()  # U1
"""


def _p90(tmp_path, *markers):
    from tests.test_codemap_runs import _build as _runs_build

    arms = [("feeder", f"Feeder.{owner}", marker, "JediTaskSpec.status") for owner, marker in markers]
    fragment = _runs_build(
        tmp_path, arms, spec=P90_SPEC, tasks=P90_TASKS, buffer=P90_BUFFER, face=P90_FACE, feeder=P90_FEEDER
    )
    return fragment, {row.owner: row for row in fragment.reach_graph}


def _p90_rows(fragment, marker):
    from tests.test_codemap_runs import _branch

    return [(pair.call, pair.row, pair.row_why, pair.object) for pair in _branch(fragment, marker).history or []]


def test_a_call_on_a_receiver_declared_as_classes_that_find_its_method_at_one_definition_returns_what_it_declares(
    tmp_path,
):
    """P90 Q3 (U): feed_contents_to_tasks' ``self.taskBufferIF`` is declared the interface or the buffer, and the
    interface forwards to the buffer, so getTaskWithID_JEDI's ``tuple[bool, JediTaskSpec | None]`` types the taskSpec
    156 unpacks: its ``setOnHold()`` (763) is placed, as is a method on an assigned result (``whole``).  A union whose
    classes each define the method (``apart``) is not read."""
    from tests.test_codemap_runs import _line

    _fragment, rows = _p90(tmp_path)

    def placed(owner, marker):
        (binding,) = [
            one
            for one in rows[f"pkg/feeder.py::Feeder.{owner}"].call_bindings
            if one.line == _line(P90_FEEDER, marker) and one.parameter == "self"
        ]
        return binding.to

    assert placed("feed", "A2") == "pkg/spec.py::JediTaskSpec.setOnHold"
    assert placed("whole", "U2") == "pkg/spec.py::JediTaskSpec.setOnHold"
    assert placed("apart", "U1") == ""


def test_what_a_call_returns_holds_in_its_key_the_argument_the_callee_selected_its_row_by(tmp_path):
    """P90 Q3 (K-B): getTaskWithID_JEDI packs the row it selected by its parameter and returns it at [1] -- through the
    buffer, which hands the proxy's result back --, its other returns holding None there.  So the caller's taskSpec
    holds in jediTaskID the jediTaskID it hands, as archiveJob's ``dJob.PandaID`` holds ``downID``, and the parent's
    spec the ``taskSpec.parent_tid`` handed for it.  No tie where a return holds an object without it (getTaskOrNew),
    the row is selected by a local (getTaskByName), a setattr may set the key after the pack (getTaskPatched), a second
    pack sets it from another row (getTaskRepacked), or the result is a field's (``kept``)."""
    from tests.test_codemap_runs import _line

    _fragment, rows = _p90(tmp_path)

    def ties(owner):
        return sorted(
            (one.line, one.name, one.path)
            for one in rows[f"pkg/feeder.py::Feeder.{owner}"].bindings
            if one.how == "alias" and one.name.endswith(".jediTaskID")
        )

    assert ties("feed") == [(_line(P90_FEEDER, "F0"), "taskSpec.jediTaskID", "jediTaskID")]
    assert ties("parent") == [
        (_line(P90_FEEDER, "P0"), "taskSpec.jediTaskID", "jediTaskID"),
        (_line(P90_FEEDER, "P1"), "parentSpec.jediTaskID", "taskSpec.parent_tid"),
    ]
    assert ties("or_new") == ties("by_name") == ties("patched") == ties("repacked") == ties("kept") == []


def test_an_arm_on_what_a_call_returned_pairs_with_the_history_keyed_by_what_its_row_was_selected_by(tmp_path):
    """P90 Q3: feed_contents_to_tasks 742 / 744 (``taskSpec.status = ...``) and 763 (``taskSpec.setOnHold()``) pair
    with 748 / 767's ``updateTaskStatusByContFeeder_JEDI(jediTaskID, taskSpec)``, whose history is keyed by the
    jediTaskID taskSpec's row was selected by: the same row (runs' alias step back).  Another row where the arm's object
    is the parent's spec (A3), the key is bound again between (A4), a return holds no tie (A5), the row is selected
    by a local (A6), a setattr may set the key after the pack (A7), or a second pack sets it from another row (A8)."""
    from bamboo.codemap.models import HISTORY_ROW_SAME
    from bamboo.codemap.panda import runs
    from tests.test_codemap_runs import _line

    fragment, _rows = _p90(
        tmp_path,
        ("feed", "A1"),
        ("feed", "A2"),
        ("parent", "A3"),
        ("rebound", "A4"),
        ("or_new", "A5"),
        ("by_name", "A6"),
        ("patched", "A7"),
        ("repacked", "A8"),
    )

    assert _p90_rows(fragment, "A1") == [(_line(P90_FEEDER, "H1"), HISTORY_ROW_SAME, "", "taskSpec")]
    assert _p90_rows(fragment, "A2") == [(_line(P90_FEEDER, "H1"), HISTORY_ROW_SAME, "", "taskSpec")]
    for marker, writer in (("A3", "H3"), ("A4", "H4"), ("A5", "H5"), ("A6", "H6"), ("A7", "H7"), ("A8", "H8")):
        assert _p90_rows(fragment, marker) == [(_line(P90_FEEDER, writer), f"{runs.ROW_ANOTHER}jediTaskID", "", "")]


def _p90a(tmp_path, outcomes, test='newTaskStatus == "dummy"', rebound=False):
    """getTasksToExecCommand_JEDI pasted whole from pin s (tests.test_codemap_runs.COMMANDS), its arms at 4436
    (``newTaskStatus = taskOldStatus``) and 4446 (``commandStatusMap[commandStr]["doing"]``) marked, each branch's
    outcome as *outcomes* gives it; *test*, the IfExp's at ``actualNewStatus``; *rebound*, 4436's name kept in
    ``saved`` and bound again to a value no literal says before the IfExp, which then reads ``saved``."""
    from tests.test_codemap_runs import COMMANDS, PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    old = "newTaskStatus = taskOldStatus\n"
    at = COMMANDS.index(old)
    indent = COMMANDS[COMMANDS.rindex("\n", 0, at) + 1 : at]
    marked = "newTaskStatus = taskOldStatus  # PA_OLD\n"
    if rebound:
        marked += f"{indent}saved = newTaskStatus\n{indent}newTaskStatus = self.pick(newTaskStatus)\n"
    commands = COMMANDS.replace(old, marked, 1).replace(
        'newTaskStatus = commandStatusMap[commandStr]["doing"]\n',
        'newTaskStatus = commandStatusMap[commandStr]["doing"]  # PA_MAP\n',
        1,
    ).replace(
        'actualNewStatus = taskOldStatus if newTaskStatus == "dummy" else newTaskStatus',
        f"actualNewStatus = taskOldStatus if {test} else {'saved' if rebound else 'newTaskStatus'}",
        1,
    )
    arms = [("commands", "Commands.getTasksToExecCommand_JEDI", marker, "JediTaskSpec.status") for marker in outcomes]
    fragment = _runs_build(tmp_path, arms, spec=SPEC, proxy=PROXY, commands=commands, outcomes=outcomes)
    return fragment, commands


def _p90a_flags(fragment, commands, marker):
    from tests.test_codemap_runs import _branch, _line

    (pair,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(commands, "BL_H5")]
    return pair.taken, pair.taken_if_landed, pair.taken_if_changed


def test_an_arm_writing_its_branch_s_literal_by_a_name_is_taken_where_it_changed_the_value(tmp_path):
    """P90 (A): getTasksToExecCommand_JEDI's 4436 (``newTaskStatus = taskOldStatus``, branches 'running' /
    'scouting') and 4446 (``commandStatusMap[commandStr]["doing"]``, seven branches) record at 4514 under ``if
    actualNewStatus != taskStatus:``, ``actualNewStatus = taskOldStatus if newTaskStatus == "dummy" else
    newTaskStatus``.  No literal of the code decides the IfExp; the branch's own does -- none is "dummy" -- so the
    record follows wherever the UPDATE landed and changed the value, as for 4434's ``newTaskStatus = "running"``.  A
    display of strings decides it as well (``in``)."""
    fragment, commands = _p90a(tmp_path / "equal", {"PA_OLD": "running", "PA_MAP": "aborting"})
    listed, listed_text = _p90a(tmp_path / "listed", {"PA_MAP": "aborting"}, test='newTaskStatus in ["dummy", "none"]')

    assert _p90a_flags(fragment, commands, "PA_OLD") == (False, False, True)
    assert _p90a_flags(fragment, commands, "PA_MAP") == (False, False, True)
    assert _p90a_flags(listed, listed_text, "PA_MAP") == (False, False, True)


def test_a_branch_s_literal_decides_no_comparison_with_a_number_nor_a_value_computed_at_run_time(tmp_path):
    """P90 (A)'s limits.  The outcome is the junction's text of the value, read only against str constants: an IfExp
    comparing the name with 1 (``numbered``), with a display of numbers (``numbers``) or for its truth (``truth``) is
    not decided by the text "1" / "0".  A branch whose outcome is ``runtime(...)`` names no literal (``computed``).
    And where the name is bound again between the arm and the IfExp, the literal is not what the test reads
    (``rebound``: the IfExp then hands ``saved``, the arm's value, on its else side)."""
    cases = {
        "numbered": ({"PA_MAP": "1"}, "newTaskStatus == 1", False),
        "numbers": ({"PA_MAP": "1"}, "newTaskStatus in [1, 2]", False),
        "truth": ({"PA_MAP": "0"}, "not newTaskStatus", False),
        "computed": ({"PA_MAP": 'runtime(commandStatusMap[commandStr]["doing"])'}, 'newTaskStatus == "dummy"', False),
        "rebound": ({"PA_OLD": "running"}, 'newTaskStatus == "dummy"', True),
    }
    for name, (outcomes, test, rebound) in cases.items():
        fragment, commands = _p90a(tmp_path / name, outcomes, test=test, rebound=rebound)
        (marker,) = outcomes
        assert _p90a_flags(fragment, commands, marker) == (False, False, False), name


# P90 (S): killChildTasks_JEDI's shape (task_utils_module 1548-1590 on pin s): the children its select picks are
# updated and recorded one by one, and its children's children by its call of itself; doBasicPostProcess' shape
# (PostProcessorBase 74-123) calls it after its own updateTask_JEDI; doPostProcess (AtlasProdPostProcessor 108 / 129)
# writes 'paused' and calls doBasicPostProcess.
P90S_TASKS = """\
from pkg.spec import JediTaskSpec


class TaskModule:
    def record_task_status_change(self, jedi_task_id):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
        self.cur.execute(sql, {":jediTaskID": jedi_task_id})

    def updateTask_JEDI(self, taskSpec):
        statusUpdated = False
        self.cur.execute("SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID", {":jediTaskID": taskSpec.jediTaskID})
        res = self.cur.fetchone()
        if res is not None:
            (statusInDB,) = res
            if statusInDB != taskSpec.status:
                statusUpdated = True
        sqlU = f"UPDATE ATLAS_PANDA.JEDI_Tasks SET {taskSpec.bindUpdateChangesExpression()} WHERE jediTaskID=:jediTaskID"
        varMap = {":jediTaskID": taskSpec.jediTaskID}
        for key, value in taskSpec.valuesMap(onlyChanged=True).items():
            varMap[key] = value
        self.cur.execute(sqlU, varMap)
        nRows = self.cur.rowcount
        if nRows > 0:
            if statusUpdated:
                self.record_task_status_change(taskSpec.jediTaskID)

    def killChildTasks_JEDI(self, jediTaskID, taskStatus, useCommit=True):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status,errorDialog=:errorDialog WHERE jediTaskID=:jediTaskID "
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        self.cur.execute(sqlGT, varMap)
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            if cTaskStatus in ["done", "finished", "aborted"]:
                continue
            cTaskStatus = "aborting"  # KC_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            varMap[":errorDialog"] = f"parent task is {taskStatus}"
            self.cur.execute(sqlCT, varMap)
            self.record_task_status_change(cJediTaskID)
            tmpStat = self.killChildTasks_JEDI(cJediTaskID, cTaskStatus, useCommit=False)
            if not tmpStat:
                raise RuntimeError("Failed to kill child tasks")
        return True

    def killSometimes(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            cTaskStatus = "aborting"  # KS_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            self.cur.execute(sqlCT, varMap)
            if self.verbose:
                self.record_task_status_change(cJediTaskID)
        return True

    def killOther(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            cTaskStatus = "aborting"  # KO_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            self.cur.execute(sqlCT, varMap)
            self.record_task_status_change(self.current_task)
        return True

    def killHalf(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            cTaskStatus = "aborting"  # KH_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            self.cur.execute(sqlCT, varMap)
            self.record_task_status_change(cJediTaskID)
            self.killOtherHalf(cJediTaskID, cTaskStatus)
        return True

    def killRebound(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            cTaskStatus = "aborting"  # KR_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            self.cur.execute(sqlCT, varMap)
            cJediTaskID = self.next_task(cJediTaskID)
            self.record_task_status_change(cJediTaskID)
        return True

    def killObject(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            childSpec = JediTaskSpec()
            childSpec.jediTaskID = cJediTaskID
            childSpec.status = "aborting"  # KB_A
            sqlU = f"UPDATE ATLAS_PANDA.JEDI_Tasks SET {childSpec.bindUpdateChangesExpression()} WHERE jediTaskID=:jediTaskID"
            varMap = {":jediTaskID": childSpec.jediTaskID}
            for key, value in childSpec.valuesMap(onlyChanged=True).items():
                varMap[key] = value
            self.cur.execute(sqlU, varMap)
            self.record_task_status_change(childSpec.jediTaskID)
        return True

    def flushTask(self, taskSpec):
        sqlU = f"UPDATE ATLAS_PANDA.JEDI_Tasks SET {taskSpec.bindUpdateChangesExpression()} WHERE jediTaskID=:jediTaskID"
        varMap = {":jediTaskID": taskSpec.jediTaskID}
        for key, value in taskSpec.valuesMap(onlyChanged=True).items():
            varMap[key] = value
        self.cur.execute(sqlU, varMap)
        return True

    def killOtherHalf(self, jediTaskID, taskStatus):
        sqlGT = "SELECT jediTaskID,status FROM ATLAS_PANDA.JEDI_Tasks WHERE parent_tid=:jediTaskID AND parent_tid<>jediTaskID "
        sqlCT = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID "
        self.cur.execute(sqlGT, {":jediTaskID": jediTaskID})
        resList = self.cur.fetchall()
        for cJediTaskID, cTaskStatus in resList:
            cTaskStatus = "aborting"  # KT_A
            varMap = {}
            varMap[":jediTaskID"] = cJediTaskID
            varMap[":status"] = cTaskStatus
            self.cur.execute(sqlCT, varMap)
            self.record_task_status_change(cJediTaskID)
            self.killHalf(cJediTaskID, cTaskStatus)
        return True
"""

P90S_POST = """\
from pkg.tasks import TaskModule


class PostProcessor:
    def __init__(self):
        self.taskBufferIF = TaskModule()

    def final_status(self, taskSpec):
        if taskSpec.status == "paused":
            return "paused"
        return "done"

    def doBasicPostProcess(self, taskSpec):
        taskSpec.status = self.final_status(taskSpec)  # BP_A
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        if taskSpec.status in ["failed", "broken", "aborted"]:
            self.taskBufferIF.killChildTasks_JEDI(taskSpec.jediTaskID, taskSpec.status)  # BP_K

    def basicSometimes(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.killSometimes(taskSpec.jediTaskID, taskSpec.status)

    def basicOther(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.killOther(taskSpec.jediTaskID, taskSpec.status)

    def basicHalf(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.killHalf(taskSpec.jediTaskID, taskSpec.status)

    def basicRebound(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.killRebound(taskSpec.jediTaskID, taskSpec.status)

    def basicObject(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.killObject(taskSpec.jediTaskID, taskSpec.status)

    def basicFlush(self, taskSpec):
        self.taskBufferIF.updateTask_JEDI(taskSpec)
        self.taskBufferIF.flushTask(taskSpec)

    def doPostProcess(self, taskSpec, dup):
        if dup:
            taskSpec.status = "paused"  # PP_A
        self.doBasicPostProcess(taskSpec)  # PP_C

    def postSometimes(self, taskSpec):
        taskSpec.status = "paused"  # PS_A
        self.basicSometimes(taskSpec)  # PS_C

    def postOther(self, taskSpec):
        taskSpec.status = "paused"  # PO_A
        self.basicOther(taskSpec)  # PO_C

    def postHalf(self, taskSpec):
        taskSpec.status = "paused"  # PH_A
        self.basicHalf(taskSpec)  # PH_C

    def postRebound(self, taskSpec):
        taskSpec.status = "paused"  # PR_A
        self.basicRebound(taskSpec)  # PR_C

    def postObject(self, taskSpec):
        taskSpec.status = "paused"  # PB_A
        self.basicObject(taskSpec)  # PB_C

    def postFlush(self, taskSpec):
        taskSpec.status = "paused"  # PF_A
        self.basicFlush(taskSpec)  # PF_C
"""


def _p90s(tmp_path):
    from tests.test_codemap_runs import _build as _runs_build

    arms = [
        ("tasks", f"TaskModule.{owner}", marker, "JediTaskSpec.status")
        for owner, marker in (
            ("killChildTasks_JEDI", "KC_A"),
            ("killSometimes", "KS_A"),
            ("killOther", "KO_A"),
            ("killHalf", "KH_A"),
            ("killOtherHalf", "KT_A"),
            ("killRebound", "KR_A"),
            ("killObject", "KB_A"),
        )
    ] + [
        ("post", f"PostProcessor.{owner}", marker, "JediTaskSpec.status")
        for owner, marker in (
            ("doBasicPostProcess", "BP_A"),
            ("doPostProcess", "PP_A"),
            ("postSometimes", "PS_A"),
            ("postOther", "PO_A"),
            ("postHalf", "PH_A"),
            ("postRebound", "PR_A"),
            ("postFlush", "PF_A"),
            ("postObject", "PB_A"),
        )
    ]
    return _runs_build(
        tmp_path, arms, spec=P90_SPEC, tasks=P90S_TASKS, post=P90S_POST, outcomes={"BP_A": "runtime(self.final_status(taskSpec))"}
    )


def _p90s_written(fragment, marker, call):
    from tests.test_codemap_runs import _branch, _line

    text = P90S_POST if marker[:1] in "BP" else P90S_TASKS
    (pair,) = [one for one in _branch(fragment, marker).history or [] if one.call == _line(text, call)]
    return pair.writes_taken, pair.writes_taken_if_changed


def test_a_call_whose_callee_records_every_row_it_changes_starts_no_unrecorded_change(tmp_path):
    """P90 (S): doBasicPostProcess calls killChildTasks_JEDI after its own updateTask_JEDI.  killChildTasks_JEDI
    updates each child its select picks and records that child's row on every way on, and calls itself for the
    children's children: every change it makes is recorded, wherever it falls, so its call is no change after the
    record that would go unrecorded.  doPostProcess' 'paused' (PP_A) is then written with a record wherever its value
    changed (writes_taken_if_changed), as are doBasicPostProcess' arm to the killChildTasks_JEDI call and
    killChildTasks_JEDI's own arm to its call of itself."""
    fragment = _p90s(tmp_path)

    assert _p90s_written(fragment, "PP_A", "PP_C") == (False, True)
    assert _p90s_written(fragment, "BP_A", "BP_K") == (False, True)
    from tests.test_codemap_runs import _branch, _line

    (own,) = [one for one in _branch(fragment, "KC_A").history or [] if one.call == _line(P90S_TASKS, "KC_A") + 7]
    assert (own.writes_taken, own.writes_taken_if_changed) == (False, True)


def test_a_callee_recording_some_changes_only_or_another_row_s_starts_a_change(tmp_path):
    """P90 (S)'s counter-cases: the record under a test the change does not decide (``killSometimes``), keyed by
    another name (``killOther``), keyed by the name bound again after the change (``killRebound``), a call into a
    function that calls back into it (``killHalf`` / ``killOtherHalf``: only a call back into the function being
    read is read as recording while it is), a flush of the object with no record (``flushTask``), and an object arm's
    save, recorded but its row read off the object -- not read here (``killObject``)."""
    fragment = _p90s(tmp_path)

    cases = (("PS_A", "PS_C"), ("PO_A", "PO_C"), ("PR_A", "PR_C"), ("PH_A", "PH_C"), ("PF_A", "PF_C"), ("PB_A", "PB_C"))
    for marker, call in cases:
        assert _p90s_written(fragment, marker, call) == (False, False), marker


#: KW: pin s's restartTasksForContentsUpdate_JEDI (task_standalone_module 1771-1941) and undoPreassignedTasks_JEDI
#: (4954-5044) whole, with the history writer they call.
KW_ALTERNATIVES = r'''
import datetime
from typing import Any

from pandacommon.pandautils.PandaUtils import naive_utcnow
from pandaserver.config import panda_config
from pandaserver.taskbuffer.JediTaskSpec import is_msg_driven

from pkg.proxy import DBProxy


class Alternatives(DBProxy):
    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": None})

    def restartTasksForContentsUpdate_JEDI(self, vo: str | None, prodSourceLabel: str | None, timeLimit: int) -> tuple[int | None, set[int] | None]:
        comment = " /* JediDBProxy.restartTasksForContentsUpdate_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel} limit={timeLimit}min")
        tmpLog.debug("start")
        try:
            # sql to get stalled tasks in defined
            varMap: dict[str, Any] = {}
            varMap[":taskStatus1"] = "defined"
            varMap[":taskStatus2"] = "ready"
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=timeLimit)
            varMap[":dsType"] = "input"
            varMap[":dsState"] = "mutable"
            varMap[":dsStatus1"] = "ready"
            varMap[":dsStatus2"] = "toupdate"
            sqlTL = "SELECT distinct tabT.jediTaskID,tabT.status,tabT.splitRule "
            sqlTL += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_Datasets tabD,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
            sqlTL += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID AND tabT.jediTaskID=tabD.jediTaskID "
            sqlTL += "AND ((tabT.status=:taskStatus1 AND tabD.status=:dsStatus1) OR (tabT.status=:taskStatus2 AND tabD.status=:dsStatus2)) "
            sqlTL += "AND tabD.type=:dsType AND tabD.state=:dsState AND tabT.modificationTime<:timeLimit "
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
                sqlTL += "AND tabT.vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
                sqlTL += "AND tabT.prodSourceLabel=:prodSourceLabel "
            # get tasks in defined with only ready datasets
            sqlTR = "SELECT distinct tabT.jediTaskID "
            sqlTR += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_Datasets tabD,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
            sqlTR += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID AND tabT.jediTaskID=tabD.jediTaskID "
            sqlTR += "AND tabT.status=:taskStatus1 AND tabD.status=:dsStatus1 "
            sqlTR += "AND tabD.type=:dsType AND tabT.modificationTime<:timeLimit "
            sqlTR += "AND NOT EXISTS "
            sqlTR += f"(SELECT 1 FROM {panda_config.schemaJEDI}.JEDI_Datasets WHERE jediTaskID=tabT.jediTaskID AND type=:dsType AND status<>:dsStatus1) "
            if vo not in [None, "any"]:
                sqlTR += "AND tabT.vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                sqlTR += "AND tabT.prodSourceLabel=:prodSourceLabel "
            # get tasks in ready with defined datasets
            sqlTW = "SELECT distinct tabT.jediTaskID,tabT.splitRule "
            sqlTW += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_Datasets tabD,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
            sqlTW += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID AND tabT.jediTaskID=tabD.jediTaskID "
            sqlTW += "AND tabT.status=:taskStatus1 AND tabD.status=:dsStatus1 "
            sqlTW += "AND tabD.type=:dsType AND tabT.modificationTime<:timeLimit "
            if vo not in [None, "any"]:
                sqlTW += "AND tabT.vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                sqlTW += "AND tabT.prodSourceLabel=:prodSourceLabel "
            # sql to update mutable datasets
            sqlTU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlTU += "SET status=:newStatus "
            sqlTU += "WHERE jediTaskID=:jediTaskID AND type=:type AND state=:state AND status=:oldStatus "
            # sql to update ready datasets
            sqlRD = f"UPDATE {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlRD += "SET status=:newStatus "
            sqlRD += "WHERE jediTaskID=:jediTaskID AND type=:type AND status=:oldStatus "
            # sql to update task
            sqlTD = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTD += "SET status=:newStatus,modificationtime=CURRENT_DATE "
            sqlTD += "WHERE jediTaskID=:jediTaskID AND status=:oldStatus "
            # start transaction
            self.conn.begin()
            # get jediTaskIDs
            self.cur.execute(sqlTL + comment, varMap)
            resTL = self.cur.fetchall()
            # loop over all tasks
            nTasks = 0
            msg_driven_taskid_set = set()
            for jediTaskID, taskStatus, splitRule in resTL:
                nRow = 0
                if taskStatus == "defined":
                    # update mutable datasets
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":type"] = "input"
                    varMap[":state"] = "mutable"
                    varMap[":oldStatus"] = "ready"
                    varMap[":newStatus"] = "toupdate"
                    self.cur.execute(sqlTU + comment, varMap)
                    nRow = self.cur.rowcount
                    tmpLog.debug(f"jediTaskID={jediTaskID} toupdate {nRow} datasets")
                    if nRow > 0:
                        nTasks += 1
                        # update task
                        varMap = {}
                        varMap[":jediTaskID"] = jediTaskID
                        varMap[":oldStatus"] = "defined"
                        varMap[":newStatus"] = "defined"
                        self.cur.execute(sqlTD + comment, varMap)
                else:
                    # update task
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":oldStatus"] = "ready"
                    varMap[":newStatus"] = "defined"
                    self.cur.execute(sqlTD + comment, varMap)
                    nRow = self.cur.rowcount
                    if nRow > 0:
                        self.record_task_status_change(jediTaskID)
                        tmpLog.debug(f"jediTaskID={jediTaskID} back to defined")
                        nTasks += 1
                if nRow > 0 and is_msg_driven(splitRule):
                    # added msg driven tasks
                    msg_driven_taskid_set.add(jediTaskID)
            # get tasks in defined with only ready datasets
            varMap = {}
            varMap[":taskStatus1"] = "defined"
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=timeLimit)
            varMap[":dsType"] = "input"
            varMap[":dsStatus1"] = "ready"
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
            # get jediTaskIDs
            self.cur.execute(sqlTR + comment, varMap)
            resTR = self.cur.fetchall()
            for (jediTaskID,) in resTR:
                # update ready datasets
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":type"] = "input"
                varMap[":oldStatus"] = "ready"
                varMap[":newStatus"] = "defined"
                self.cur.execute(sqlRD + comment, varMap)
                nRow = self.cur.rowcount
                tmpLog.debug(f"jediTaskID={jediTaskID} reset {nRow} datasets in ready")
                if nRow > 0:
                    nTasks += 1
            # get tasks in ready with defined datasets
            varMap = {}
            varMap[":taskStatus1"] = "ready"
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=timeLimit)
            varMap[":dsType"] = "input"
            varMap[":dsStatus1"] = "defined"
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
            # get jediTaskIDs
            self.cur.execute(sqlTW + comment, varMap)
            resTW = self.cur.fetchall()
            for jediTaskID, splitRule in resTW:
                # update task
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":oldStatus"] = "ready"
                varMap[":newStatus"] = "defined"
                self.cur.execute(sqlTD + comment, varMap)
                nRow = self.cur.rowcount
                if nRow > 0:
                    self.record_task_status_change(jediTaskID)
                    self.push_task_status_message(None, jediTaskID, varMap[":newStatus"])
                    tmpLog.debug(f"jediTaskID={jediTaskID} reset to defined")
                    nTasks += 1
                    if is_msg_driven(splitRule):
                        # added msg driven tasks
                        msg_driven_taskid_set.add(jediTaskID)
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            # return
            tmpLog.debug("done")
            return nTasks, msg_driven_taskid_set
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None, None

    # kick exhausted tasks
    def undoPreassignedTasks_JEDI(
        self, jedi_taskids: list[int], task_orig_attr_map: dict[str, Any], params_map: dict[str, Any], force: bool
    ) -> list[int] | None:
        comment = " /* JediDBProxy.undoPreassignedTasks_JEDI */"
        tmpLog = self.create_tagged_logger(comment)
        magic_workqueue_id = 400
        # sql to undo a preassigned task if it moves off the status to generate jobs
        sqlUPT = (
            "UPDATE {0}.JEDI_Tasks t "
            "SET "
            "t.site=NULL, "
            "t.workQueue_ID=( "
            "CASE "
            "WHEN t.workQueue_ID=:magic_workqueue_id "
            "THEN :orig_workqueue_id "
            "ELSE t.workQueue_ID "
            "END "
            "), "
            "t.modificationtime=CURRENT_DATE "
            "WHERE t.jediTaskID=:jediTaskID "
            "AND t.site IS NOT NULL "
            "AND NOT ( "
            "t.status IN ('ready','running') "
            "AND EXISTS ( "
            "SELECT d.datasetID FROM {0}.JEDI_Datasets d "
            "WHERE t.jediTaskID=d.jediTaskID AND d.type='input' "
            "AND d.nFilesToBeUsed-d.nFilesUsed>=:min_files_ready AND d.nFiles-d.nFilesUsed>=:min_files_remaining "
            ") "
            ") "
        ).format(panda_config.schemaJEDI)
        # sql to force to undo a preassigned task no matter what
        sqlUPTF = (
            "UPDATE {0}.JEDI_Tasks t "
            "SET "
            "t.site=NULL, "
            "t.workQueue_ID=( "
            "CASE "
            "WHEN t.workQueue_ID=:magic_workqueue_id "
            "THEN :orig_workqueue_id "
            "ELSE t.workQueue_ID "
            "END "
            "), "
            "t.modificationtime=CURRENT_DATE "
            "WHERE t.jediTaskID=:jediTaskID "
            "AND t.site IS NOT NULL "
        ).format(panda_config.schemaJEDI)
        try:
            self.conn.begin()
            # loop over tasks
            n_updated = 0
            updated_tasks = []
            force_str = ""
            for jedi_taskid in jedi_taskids:
                try:
                    orig_attr = task_orig_attr_map[str(jedi_taskid)]
                    orig_workqueue_id = orig_attr["workQueue_ID"]
                except KeyError:
                    tmpLog.warning(f"missed original attributes of jediTaskID={jedi_taskid} ; use default values ")
                    orig_workqueue_id = magic_workqueue_id
                varMap: dict[str, Any] = {}
                varMap[":jediTaskID"] = jedi_taskid
                varMap[":orig_workqueue_id"] = orig_workqueue_id
                varMap[":magic_workqueue_id"] = magic_workqueue_id
                if force:
                    force_str = "force"
                    self.cur.execute(sqlUPTF + comment, varMap)
                else:
                    varMap[":min_files_ready"] = params_map[":min_files_ready"]
                    varMap[":min_files_remaining"] = params_map[":min_files_remaining"]
                    self.cur.execute(sqlUPT + comment, varMap)
                nRow = self.cur.rowcount
                if nRow == 1:
                    # self.record_task_status_change(jedi_taskid)
                    n_updated += 1
                    updated_tasks.append(jedi_taskid)
                    tmpLog.debug(f"{force_str} undid preassigned jediTaskID={jedi_taskid}")
                elif nRow > 1:
                    tmpLog.error(f"{force_str} updated {nRow} rows with same jediTaskID={jedi_taskid}")
            if not self._commit():
                raise RuntimeError("Commit error")
            tmpLog.debug(f"{force_str} done with {n_updated} rows")
            # return
            return updated_tasks
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None

    # set missing files according to iDDS messages
'''

#: KW: pin s's updateRelatedEventServiceJobs (task_event_module 1693-1810) whole, its record of the status change
#: (``record_job_status_change``) read as a call into a function writing nothing (``note_status``).
KW_RELATED = r'''
from typing import Any

from pandaserver.config import panda_config
from pandaserver.taskbuffer import EventServiceUtils

from pkg.proxy import DBProxy
from pkg.spec import JobSpec


class Related(DBProxy):
    def note_status(self, pandaID, jobStatus, infoMap=None):
        return None

    def killUsedEventRanges(self, jediTaskID, pandaID, notDiscardEvents=False):
        return None

    def updateRelatedEventServiceJobs(self, job: JobSpec, killEvents: bool = False, forceFailed: bool = False) -> None:
        """
        Set the related ES jobs in jobsArchived4 and the archive to the status of the given job.

        Runs in the caller's transaction and raises on error, so that the caller rolls back
        rather than committing the related jobs half updated.

        :param job: the ES or ES merge job whose status is propagated
        :param killEvents: True to kill the used event ranges of the updated jobs
        :param forceFailed: True to set the related jobs to failed whatever the job's status is
        """
        comment = " /* DBProxy.updateRelatedEventServiceJobs */"
        tmp_log = self.create_tagged_logger(comment, f"PandaID={job.PandaID}")
        if forceFailed:
            jobStatus = "failed"
        else:
            jobStatus = job.jobStatus
        if not forceFailed and jobStatus not in ["finished"] and not (killEvents and not job.notDiscardEvents()):
            tmp_log.debug(f"skip jobStatus={jobStatus} killEvents={killEvents} discard={job.notDiscardEvents()}")
            return
        tmp_log.debug(f"start jobStatus={jobStatus} killEvents={killEvents} discard={job.notDiscardEvents()}")
        try:
            # sql to read range
            sqlRR = "SELECT /*+ INDEX_RS_ASC(tab JEDI_EVENTS_FILEID_IDX) NO_INDEX_FFS(tab JEDI_EVENTS_PK) NO_INDEX_SS(tab JEDI_EVENTS_PK) */ "
            sqlRR += "distinct PandaID "
            sqlRR += f"FROM {panda_config.schemaJEDI}.JEDI_Events tab "
            sqlRR += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND fileID=:fileID AND status IN (:es_done,:es_finished,:es_merged) "
            # loop over all files
            esPandaIDs = set()
            for tmpFile in job.Files:
                # only for input
                if tmpFile.type in ["input", "pseudo_input"]:
                    # get ranges
                    if tmpFile.fileID in [None, "NULL"]:
                        continue
                    varMap: dict[str, Any] = {}
                    varMap[":jediTaskID"] = tmpFile.jediTaskID
                    varMap[":datasetID"] = tmpFile.datasetID
                    varMap[":fileID"] = tmpFile.fileID
                    varMap[":es_done"] = EventServiceUtils.ST_done
                    varMap[":es_finished"] = EventServiceUtils.ST_finished
                    varMap[":es_merged"] = EventServiceUtils.ST_merged
                    self.cur.execute(sqlRR + comment, varMap)
                    resRR = self.cur.fetchall()
                    for (tmpPandaID,) in resRR:
                        esPandaIDs.add(tmpPandaID)
            # sql to update ES job
            sqlUE = "UPDATE {0} SET jobStatus=:newStatus,stateChangeTime=CURRENT_DATE,taskBufferErrorDiag=:errDiag "
            if jobStatus in ["failed"]:
                updateSubStatus = True
                sqlUE += ",jobSubStatus=:jobSubStatus "
            else:
                updateSubStatus = False
            sqlUE += "WHERE PandaID=:PandaID AND jobStatus in (:oldStatus1,:oldStatus2,:oldStatus3) AND modificationTime>(CURRENT_DATE-90) "
            sqlUE += "AND NOT eventService IN (:esJumbo) "
            # sql to get the current status of the ES job whatever it is, to tell which table holds the job
            sqlSE = "SELECT jobStatus,cloud,computingSite,prodSourceLabel FROM {0} "
            sqlSE += "WHERE PandaID=:PandaID AND modificationTime>(CURRENT_DATE-90) "
            sqlSE += "AND NOT eventService IN (:esJumbo) FOR UPDATE "
            for tmpPandaID in esPandaIDs:
                varMap = {}
                varMap[":PandaID"] = tmpPandaID
                varMap[":newStatus"] = jobStatus
                varMap[":oldStatus1"] = "closed"
                varMap[":oldStatus2"] = "merging"
                varMap[":oldStatus3"] = "failed"
                varMap[":esJumbo"] = EventServiceUtils.jumboJobFlagNumber
                if updateSubStatus is True:
                    if forceFailed:
                        varMap[":jobSubStatus"] = "es_discard"
                    elif EventServiceUtils.isEventServiceMerge(job):
                        varMap[":jobSubStatus"] = f"es_merge_{jobStatus}"
                    else:
                        varMap[":jobSubStatus"] = f"es_ass_{jobStatus}"
                if forceFailed:
                    varMap[":errDiag"] = f"{jobStatus} to discard old events to retry in PandaID={job.PandaID}"
                else:
                    varMap[":errDiag"] = f"{jobStatus} since an associated ES or merge job PandaID={job.PandaID} {jobStatus}"
                isUpdated = False
                # a job stays in jobsArchived4 for a few days and is copied to the archive before it leaves,
                # so it can be in both tables. the first table holding the job gives its status, so that one
                # status change makes one status log row and an update of a stale archive copy makes none
                resStatus = None
                statusUpdated = False
                for tableName in [
                    "ATLAS_PANDA.jobsArchived4",
                    "ATLAS_PANDAARCH.jobsArchived",
                ]:
                    # get the current status
                    varMapS = {key: varMap[key] for key in [":PandaID", ":esJumbo"]}
                    self.cur.execute(sqlSE.format(tableName) + comment, varMapS)
                    resSE = self.cur.fetchone()
                    self.cur.execute(sqlUE.format(tableName) + comment, varMap)
                    nRow = self.cur.rowcount
                    if nRow > 0:
                        tmp_log.debug(f"change PandaID={tmpPandaID} in {tableName} to {jobStatus}")
                        isUpdated = True
                    if resSE is not None and resStatus is None:
                        resStatus = resSE
                        statusUpdated = nRow > 0
                # record status change
                if statusUpdated and resStatus is not None and resStatus[0] != jobStatus:
                    _, tmpCloud, tmpComputingSite, tmpProdSourceLabel = resStatus
                    self.note_status(
                        tmpPandaID,
                        jobStatus,
                        infoMap={"computingSite": tmpComputingSite, "cloud": tmpCloud, "prodSourceLabel": tmpProdSourceLabel},
                    )
                # kill processed events if necessary
                if killEvents and isUpdated:
                    self.killUsedEventRanges(job.jediTaskID, tmpPandaID, job.notDiscardEvents())  # type: ignore[arg-type]  # "NULL" sentinel, see spec_column.py
            tmp_log.debug("done")
        except Exception:
            # error. raise so that the caller rolls back the related jobs updated so far
            self.dump_error_message(tmp_log)
            raise

    # disable further reattempt for pmerge
'''


def _kw_build(tmp_path, monkeypatch, key_froms=(), **files):
    """Read *files* as tests.test_codemap_runs._build does, beside its SPEC and PROXY, and MapFragment.put_writes
    after runs.attach with the reader it read with -- as the plugin reads it -- and *key_froms*, what the build's key
    froms say of a statement's arms (none in that build), given before."""
    from bamboo.codemap.panda import putwrites, runs
    from tests.test_codemap_runs import PROXY, SPEC
    from tests.test_codemap_runs import _build as _runs_build

    real = runs.attach

    def attach(fragment, modules, calls, row_items=None, reader=None):
        reader = reader or runs.start(fragment, modules, calls, row_items)
        done = real(fragment, modules, calls, row_items, reader=reader)
        fragment.key_froms = list(key_froms)
        putwrites.attach(fragment, reader)
        return done

    monkeypatch.setattr(runs, "attach", attach)
    arms = files.pop("arms", [])
    return _runs_build(tmp_path, arms, spec=SPEC, proxy=PROXY, **files)


def _kw_at(text, snippet, after=1):
    """The first line at or after *after* holding *snippet*."""
    return next(number for number, line in enumerate(text.splitlines(), 1) if number >= after and snippet in line)


def _kw_commands(tmp_path, monkeypatch, old="", new="", arms=("# KW_ARM",)):
    """getTasksToExecCommand_JEDI pasted whole from pin s (tests.test_codemap_runs.COMMANDS), *old* read as *new*, its
    arm at 4436 (``newTaskStatus = taskOldStatus``) a junction's, and the key from of 4487's ``UPDATE`` saying it
    writes the arms on the lines holding *arms*, as the build's does."""
    from bamboo.codemap.models import KeyFrom
    from tests.test_codemap_runs import COMMANDS

    commands = COMMANDS.replace(old, new, 1) if old else COMMANDS
    commands = commands.replace("newTaskStatus = taskOldStatus\n", "newTaskStatus = taskOldStatus  # KW_ARM\n", 1)
    run = _kw_at(commands, "self.cur.execute(sqlTU + comment, varMap)")
    froms = [
        KeyFrom(
            owner="pkg/commands.py::getTasksToExecCommand_JEDI",
            statement=run,
            table="JEDI_Tasks",
            term="jediTaskID=:jediTaskID",
            writes={"JediTaskSpec.status": sorted(_kw_at(commands, one) for one in arms)},
        )
    ]
    junction = [("commands", "Commands.getTasksToExecCommand_JEDI", "KW_ARM", "JediTaskSpec.status")]
    return _kw_build(tmp_path, monkeypatch, froms, arms=junction, commands=commands), commands


def test_a_put_of_a_turn_s_key_says_the_writes_of_its_row_every_way_of_the_turn_passes_before(tmp_path, monkeypatch):
    """KW (HT-pending-late 3): getTasksToExecCommand_JEDI puts each task it hands back into ``retTaskIDs`` at 4529,
    keyed by the turn's ``jediTaskID``, after 4487's ``UPDATE`` of that task's row on every way of the turn -- read by
    the flags: the way around the ``UPDATE`` (``release``) sets ``sync_action_only = True``, and 4528's ``not
    sync_action_only`` shuts it -- and 4525's of its PRODSYS_COMM row.  The put waits on 4487's count: 4491's ``if
    nRow != 1:`` sets ``toSkip = True``, which 4517's ``if not toSkip:`` holding the put is shut by; its ``comment``
    is the ``errorDialog`` 4487 writes; 4514 recorded the change.  The orphans' put at 4615 is under 4614's test of
    4612's count itself."""
    from bamboo.codemap.models import EarlierWrite, PutTie, PutWrites, WriteArm

    fragment, commands = _kw_commands(tmp_path, monkeypatch)
    handed = _kw_at(commands, 'if commandStr not in ["pause", "resume"] and not sync_action_only:')
    loop = _kw_at(commands, "for jediTaskID, commandStr, comComment in resList:")
    run = _kw_at(commands, "self.cur.execute(sqlTU + comment, varMap)")
    count = _kw_at(commands, "if nRow != 1:", run)
    holding = _kw_at(commands, "if not toSkip:", run)
    orphans = _kw_at(commands, "for jediTaskID, comComment, oldStatus in resList:")
    orphan_run = _kw_at(commands, "self.cur.execute(sqlOrpU + comment, varMap)")
    orphan_count = _kw_at(commands, "if nRow == 1 and jediTaskID not in retTaskIDs:")
    columns = ["errorDialog", "frozenTime", "modificationTime", "oldStatus", "stateChangeTime", "status", "wallTimeUnit"]
    assert fragment.put_writes == [
        PutWrites(
            owner="pkg/commands.py::getTasksToExecCommand_JEDI",
            line=_kw_at(commands, 'retTaskIDs[jediTaskID] = {"command": commandStr, "comment": comComment, "oldStatus": taskStatus}'),
            kind="put",
            into="retTaskIDs",
            key=f"jediTaskID@{loop}",
            loop=loop,
            value_keys=["command", "comment", "oldStatus"],
            earlier=[
                EarlierWrite(
                    line=run,
                    table="JEDI_Tasks",
                    keys=[f"jediTaskID=jediTaskID@{loop}"],
                    columns=columns,
                    recorded_at=[_kw_at(commands, "# BL_H5")],
                    ties=[PutTie(test=count, side="one", flag=f"toSkip=True@{count + 2}", holding=[holding])],
                    arms=[WriteArm(line=_kw_at(commands, "# KW_ARM"), reaches=False, shut_at=[handed])],
                    values={"comment": [f"errorDialog <- comComment@{loop}"]},
                    read="flags",
                ),
                EarlierWrite(
                    line=_kw_at(commands, "self.cur.execute(sqlUC + comment, varMap)"),
                    table="PRODSYS_COMM",
                    keys=[f"comm_task=jediTaskID@{loop}"],
                    columns=["comm_cmd"],
                    read="flow",
                ),
            ],
        ),
        PutWrites(
            owner="pkg/commands.py::getTasksToExecCommand_JEDI",
            line=orphan_count + 1,
            kind="put",
            into="retTaskIDs",
            key=f"jediTaskID@{orphans}",
            loop=orphans,
            value_keys=["command", "comment", "oldStatus"],
            earlier=[
                EarlierWrite(
                    line=orphan_run,
                    table="JEDI_Tasks",
                    keys=[f"jediTaskID=jediTaskID@{orphans}"],
                    columns=["modificationtime"],
                    ties=[PutTie(test=orphan_count, side="one", holding=[orphan_count])],
                    read="flow",
                )
            ],
        ),
    ]


def test_a_put_not_held_by_the_flag_of_a_count_or_after_a_write_keyed_by_another_name_says_neither(
    tmp_path, monkeypatch
):
    """KW's counter-cases on getTasksToExecCommand_JEDI: 4491's ``if nRow != 1:`` setting a flag no test holding the
    put reads (``skipped``) ties nothing, the ``UPDATE`` still before it on every way; and the ``UPDATE`` keyed by
    another name than the turn's (``parentTaskID``) is not the turn's row's write."""
    fragment, commands = _kw_commands(
        tmp_path / "flag",
        monkeypatch,
        "                            toSkip = True\n                        else:",
        "                            skipped = True\n                        else:",
    )
    run = _kw_at(commands, "self.cur.execute(sqlTU + comment, varMap)")
    (put, _orphan) = fragment.put_writes
    assert [(one.line, one.ties, one.read) for one in put.earlier][0] == (run, [], "flags")

    fragment, commands = _kw_commands(
        tmp_path / "key",
        monkeypatch,
        'varMap[":jediTaskID"] = jediTaskID\n                        varMap[":taskStatus"] = taskStatus',
        'varMap[":jediTaskID"] = parentTaskID\n                        varMap[":taskStatus"] = taskStatus',
    )
    (put, _orphan) = fragment.put_writes
    assert [one.line for one in put.earlier] == [_kw_at(commands, "self.cur.execute(sqlUC + comment, varMap)")]


def test_a_turn_leaving_on_a_count_ties_the_put_and_writes_on_some_ways_or_the_record_give_none(tmp_path, monkeypatch):
    """KW on prepareTasksToBeFinished_JEDI (pin d, tests.test_codemap_runs.SCOUT_FINISH): the put of the task into
    ``ret_list`` at 4082, and the call handing it to ``push_task_status_message`` at 4079, come after 3886's lock --
    its ``if nRow != 1:`` at 3888 leaves the turn (``continue``), so every way on takes its ``one`` side -- and after
    4073's ``UPDATE``.  The writes 3922 / 3957 / 4036 / 4042 / 4049 / 4059, each under a test of the task, are on some
    ways only; the call into ``record_task_status_change`` at 4078 is the record of the change, which the history
    pairs hold."""
    from tests.test_codemap_runs import SCOUT_FINISH

    scout = SCOUT_FINISH + "\n    def push_task_status_message(self, task_spec, jedi_task_id, status):\n        return None\n"
    fragment = _kw_build(tmp_path, monkeypatch, scout=scout)
    loop = _kw_at(scout, "for jediTaskID in jediTaskIDList:")
    lock = _kw_at(scout, "self.cur.execute(sqlLK + comment, varMap)", loop)
    update = _kw_at(scout, "self.cur.execute(sqlTU + comment, varMap)", loop)
    count = _kw_at(scout, "if nRow != 1:", lock)
    push = _kw_at(scout, "self.push_task_status_message(taskSpec, jediTaskID, newTaskStatus)")
    put = _kw_at(scout, "ret_list.append(jediTaskID)")
    found = [(one.line, one.kind, one.into, one.key) for one in fragment.put_writes if one.loop == loop]
    assert found == [(push, "call", "pkg/scout.py::Scout.push_task_status_message", f"jediTaskID@{loop}"), (put, "put", "ret_list", f"jediTaskID@{loop}")]
    for one in fragment.put_writes:
        if one.loop == loop:
            assert [(write.line, write.table, [(tie.test, tie.side, tie.flag, tie.holding) for tie in write.ties], write.read) for write in one.earlier] == [
                (lock, "JEDI_Tasks", [(count, "one", "", [])], "flow"),
                (update, "JEDI_Tasks", [], "flow"),
            ]
    assert _kw_at(scout, "# BJ7_H1") not in [one.line for one in fragment.put_writes]


def test_writes_on_alternative_arms_each_on_some_ways_only_give_a_put_no_record(tmp_path, monkeypatch):
    """KW's stated limit: each write is read alone.  undoPreassignedTasks_JEDI runs one of two ``UPDATE`` texts of the
    task's row (``if force:`` 5019, else 5023) and puts the task at 5028 under ``if nRow == 1:``;
    restartTasksForContentsUpdate_JEDI updates the task's datasets (1848) or its row (1865) by its status and puts it
    at 1873 under ``if nRow > 0``: neither put has a record.  The same function's put at 1927, after 1918's ``UPDATE``
    on every way and under its ``if nRow > 0:``, has."""
    fragment = _kw_build(tmp_path, monkeypatch, alternatives=KW_ALTERNATIVES)
    loop = _kw_at(KW_ALTERNATIVES, "for jediTaskID, splitRule in resTW:")
    run = _kw_at(KW_ALTERNATIVES, "self.cur.execute(sqlTD + comment, varMap)", loop)
    put = _kw_at(KW_ALTERNATIVES, "msg_driven_taskid_set.add(jediTaskID)", loop)
    assert [(one.line, [(write.line, write.ties[0].test, write.ties[0].side, write.read) for write in one.earlier]) for one in fragment.put_writes] == [
        (put, [(run, run + 2, "some", "flow")])
    ]


def test_a_write_in_a_loop_over_a_display_of_tables_is_before_a_call_after_the_loop_on_every_way(tmp_path, monkeypatch):
    """KW: updateRelatedEventServiceJobs (pin s) updates each related job in each of its two tables, ``for tableName in
    ["ATLAS_PANDA.jobsArchived4", "ATLAS_PANDAARCH.jobsArchived"]:``, and after the loop calls with the job's id under
    ``if statusUpdated and ...``, ``statusUpdated`` the count of a table's run.  The loop runs a turn, the display
    being two tables: the flow reads the ``UPDATE`` before the call on every way, where the flags' walk, which lets
    any loop run none, does not."""
    fragment = _kw_build(tmp_path, monkeypatch, related=KW_RELATED)
    loop = _kw_at(KW_RELATED, "for tmpPandaID in esPandaIDs:")
    run = _kw_at(KW_RELATED, "self.cur.execute(sqlUE.format(tableName) + comment, varMap)")
    assert [(one.line, one.kind, [(write.line, write.keys, write.read) for write in one.earlier]) for one in fragment.put_writes] == [
        (_kw_at(KW_RELATED, "self.note_status("), "call", [(run, [f"PandaID=tmpPandaID@{loop}"], "flow")]),
        (_kw_at(KW_RELATED, "self.killUsedEventRanges(job.jediTaskID"), "call", [(run, [f"PandaID=tmpPandaID@{loop}"], "flow")]),
    ]


def test_a_record_of_the_row_before_its_arm_is_not_the_record_of_the_change(tmp_path, monkeypatch):
    """KW: getTasksToExecCommand_JEDI with a record of the task's row at the start of its turn, before the arm 4487
    writes: the arm pairs with it (``before``) and with 4514 (``after``); only 4514 records the change 4487 makes."""
    fragment, commands = _kw_commands(
        tmp_path,
        monkeypatch,
        "for jediTaskID, commandStr, comComment in resList:\n",
        "for jediTaskID, commandStr, comComment in resList:\n                self.record_task_status_change(jediTaskID)\n",
    )
    (put, _orphan) = fragment.put_writes
    assert put.earlier[0].recorded_at == [_kw_at(commands, "# BL_H5")]


#: KW: shapes of the turn's key no pin's put_writes has -- a name an inner loop binds again, and the name read before
#: the loop binding it, in a turn of a loop around (the key of the last round's turn).
KW_SHAPES = r'''
from pkg.proxy import DBProxy


class Shapes(DBProxy):
    def lock_children(self, groups):
        sqlL = "UPDATE ATLAS_PANDA.JEDI_Tasks SET lockedBy=:lockedBy WHERE jediTaskID=:jediTaskID "
        locked = {}
        for jediTaskID in groups:
            for jediTaskID in self.children(jediTaskID):
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":lockedBy"] = "lock_children"
                self.cur.execute(sqlL, varMap)
                locked[jediTaskID] = {"lockedBy": "lock_children"}
        return locked

    def lock_rounds(self, rounds):
        sqlL = "UPDATE ATLAS_PANDA.JEDI_Tasks SET lockedBy=:lockedBy WHERE jediTaskID=:jediTaskID "
        locked = {}
        for group in rounds:
            varMap = {}
            varMap[":jediTaskID"] = jediTaskID
            varMap[":lockedBy"] = "lock_rounds"
            self.cur.execute(sqlL, varMap)
            for jediTaskID in group:
                owner = "lock_rounds"
                locked[jediTaskID] = {"lockedBy": owner}
        return locked

    def children(self, jediTaskID):
        return []
'''


def test_the_turn_s_key_is_the_innermost_loop_s_binding_of_it_and_a_write_before_that_loop_is_another_turn_s(
    tmp_path, monkeypatch
):
    """KW: a name an inner loop binds again is that loop's turn's key (``lock_children``: the child's row, written in
    the inner turn before the put); a write before the loop binding the key, in a turn of a loop around it, writes the
    row of the key's last turn before (``lock_rounds``), not the put's."""
    fragment = _kw_build(tmp_path, monkeypatch, shapes=KW_SHAPES)
    inner = _kw_at(KW_SHAPES, "for jediTaskID in self.children(jediTaskID):")
    assert [(one.owner, one.line, one.loop, [write.line for write in one.earlier]) for one in fragment.put_writes] == [
        (
            "pkg/shapes.py::lock_children",
            _kw_at(KW_SHAPES, 'locked[jediTaskID] = {"lockedBy": "lock_children"}'),
            inner,
            [_kw_at(KW_SHAPES, "self.cur.execute(sqlL, varMap)", inner)],
        )
    ]


#: KW: pin s's getAchievedTasks_JEDI (task_standalone_module 3259-3420) whole.
KW_ACHIEVED = r'''
import datetime
from typing import Any

from pandacommon.pandautils.PandaUtils import naive_utcnow
from pandaserver.config import panda_config
from pandaserver.taskbuffer.JediDatasetSpec import JediDatasetSpec
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec

from pkg.proxy import DBProxy


class Achieved(DBProxy):
    def getAchievedTasks_JEDI(self, vo: str | None, prodSourceLabel: str | None, timeLimit: int, nTasks: int) -> list[Any] | None:
        comment = " /* JediDBProxy.getAchievedTasks_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel}")
        tmpLog.debug("start")
        # return value for failure
        failedRet = None
        try:
            # sql
            varMap: dict[str, Any] = {}
            varMap[":status1"] = "running"
            varMap[":status2"] = "pending"
            sqlRT = "SELECT tabT.jediTaskID,tabT.status,tabT.goal,tabT.splitRule,parent_tid "
            sqlRT += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
            sqlRT += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
            sqlRT += "AND tabT.status IN (:status1,:status2) "
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
                sqlRT += "AND tabT.vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
                sqlRT += "AND tabT.prodSourceLabel=:prodSourceLabel "
            sqlRT += "AND goal IS NOT NULL "
            sqlRT += "AND (assessmentTime IS NULL OR assessmentTime<:timeLimit) "
            sqlRT += f"AND rownum<{nTasks} "
            sqlLK = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET assessmentTime=CURRENT_DATE "
            sqlLK += "WHERE jediTaskID=:jediTaskID AND (assessmentTime IS NULL OR assessmentTime<:timeLimit) AND status=:status "
            sqlDS = "SELECT datasetID,type,nEvents,status "
            sqlDS += f"FROM {panda_config.schemaJEDI}.JEDI_Datasets "
            sqlDS += "WHERE jediTaskID=:jediTaskID "
            sqlDS += f"AND ((type IN ({INPUT_TYPES_var_str}) "
            sqlDS += "AND masterID IS NULL) OR (type=:type1)) "
            sqlFC = "SELECT COUNT(*) "
            sqlFC += f"FROM {panda_config.schemaJEDI}.JEDI_Dataset_Contents "
            sqlFC += "WHERE jediTaskID=:jediTaskID AND datasetID=:datasetID AND status=:status AND failedAttempt=:failedAttempt "
            # sql to check parent
            sqlCP = f"SELECT status FROM {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlCP += "WHERE jediTaskID=:parent_tid "
            # begin transaction
            self.conn.begin()
            self.cur.arraysize = 10000
            # get tasks
            timeToCheck = naive_utcnow() - datetime.timedelta(minutes=timeLimit)
            varMap[":timeLimit"] = timeToCheck
            tmpLog.debug(sqlRT + comment + str(varMap))
            self.cur.execute(sqlRT + comment, varMap)
            taskStatList = self.cur.fetchall()
            retTasks = []
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            # get tasks and datasets
            for jediTaskID, taskStatus, taskGoal, splitRule, parent_tid in taskStatList:
                # begin transaction
                self.conn.begin()
                # lock task
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":timeLimit"] = timeToCheck
                varMap[":status"] = taskStatus
                self.cur.execute(sqlLK + comment, varMap)
                nRow = self.cur.rowcount
                # commit
                if not self._commit():
                    raise RuntimeError("Commit error")
                if nRow == 1:
                    # make a task spec to check if auto finish is disabled
                    taskSpec = JediTaskSpec()
                    taskSpec.splitRule = splitRule
                    if taskSpec.disableAutoFinish():
                        tmpLog.debug(f"skip jediTaskID={jediTaskID} as auto-finish is disabled")
                        continue
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap.update(INPUT_TYPES_var_map)
                    varMap[":type1"] = "output"
                    # begin transaction
                    self.conn.begin()
                    # check parent
                    if parent_tid not in [None, jediTaskID]:
                        varMapTmp = {}
                        varMapTmp[":parent_tid"] = parent_tid
                        self.cur.execute(sqlCP + comment, varMapTmp)
                        resCP = self.cur.fetchone()
                        if resCP[0] not in ["finished", "failed", "done", "aborted", "broken"]:
                            tmpLog.debug(f"skip jediTaskID={jediTaskID} as parent {parent_tid} is still {resCP[0]}")
                            # commit
                            if not self._commit():
                                raise RuntimeError("Commit error")
                            continue
                    # check datasets
                    self.cur.execute(sqlDS + comment, varMap)
                    resDS = self.cur.fetchall()
                    totalInputEvents = 0
                    totalOutputEvents = 0
                    firstOutput = True
                    # loop over all datasets
                    taskToFinish = True
                    for datasetID, datasetType, nEvents, dsStatus in resDS:
                        # to update contents
                        if dsStatus in JediDatasetSpec.statusToUpdateContents():
                            tmpLog.debug(f"skip jediTaskID={jediTaskID} datasetID={datasetID} is in {dsStatus}")
                            taskToFinish = False
                            break
                        # counts events
                        if datasetType in JediDatasetSpec.getInputTypes():
                            # input
                            try:
                                totalInputEvents += nEvents
                            except Exception:
                                pass
                            # check if there are unused files
                            varMap = {}
                            varMap[":jediTaskID"] = jediTaskID
                            varMap[":datasetID"] = datasetID
                            varMap[":status"] = "ready"
                            varMap[":failedAttempt"] = 0
                            self.cur.execute(sqlFC + comment, varMap)
                            (nUnUsed,) = self.cur.fetchone()
                            if nUnUsed != 0:
                                tmpLog.debug(f"skip jediTaskID={jediTaskID} datasetID={datasetID} has {nUnUsed} unused files")
                                taskToFinish = False
                                break
                        else:
                            # only one output
                            if firstOutput:
                                # output
                                try:
                                    totalOutputEvents += nEvents
                                except Exception:
                                    pass
                            firstOutput = False
                    # commit
                    if not self._commit():
                        raise RuntimeError("Commit error")
                    # check number of events
                    if taskToFinish:
                        if totalInputEvents == 0:
                            # input has 0 events
                            tmpLog.debug(f"skip jediTaskID={jediTaskID} input has 0 events")
                            taskToFinish = False
                        elif float(totalOutputEvents) / float(totalInputEvents) * 1000.0 < taskGoal:
                            # goal is not yet reached
                            tmpLog.debug(
                                f"skip jediTaskID={jediTaskID} goal is not yet reached {taskGoal / 10}.{taskGoal % 10}%>{totalOutputEvents}/{totalInputEvents}"
                            )
                            taskToFinish = False
                        else:
                            tmpLog.debug(
                                f"to finsh jediTaskID={jediTaskID} goal is reached {taskGoal / 10}.{taskGoal % 10}%<={totalOutputEvents}/{totalInputEvents}"
                            )
                    # append
                    if taskToFinish:
                        retTasks.append(jediTaskID)
            tmpLog.debug(f"got {len(retTasks)} tasks")
            return retTasks
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return failedRet

    # get tasks to take periodic action
'''


def test_a_flag_a_count_s_side_sets_to_open_the_put_ties_nothing(tmp_path, monkeypatch):
    """KW: getAchievedTasks_JEDI puts the task at 3411 under 3323's ``if nRow == 1:`` of the lock at 3318, and under
    ``if taskToFinish:``, which that side sets ``True`` (3355) and later ways ``False``.  The count's test holding the
    put ties it; the flag the side sets to open the put says nothing of the count -- another way of the side shuts it."""
    fragment = _kw_build(tmp_path, monkeypatch, achieved=KW_ACHIEVED)
    run = _kw_at(KW_ACHIEVED, "self.cur.execute(sqlLK + comment, varMap)")
    count = _kw_at(KW_ACHIEVED, "if nRow == 1:", run)
    (put,) = fragment.put_writes
    assert (put.line, [(write.line, [(tie.test, tie.side, tie.flag, tie.holding) for tie in write.ties]) for write in put.earlier]) == (
        _kw_at(KW_ACHIEVED, "retTasks.append(jediTaskID)"),
        [(run, [(count, "one", "", [count])])],
    )


#: TC: pin s's getTasksToBeProcessed_JEDI (task_complex_module 3159-3545) whole, the helpers it calls stood in for by
#: stubs giving what it unpacks (_read_unprocessed_inputs printing typicalNumFilesPerJob as 2828 does).
TC_TO_PROCESS = r'''
import copy
import datetime
import math
import os
from typing import Any

from pandacommon.pandautils.PandaUtils import naive_utcnow
from pandaserver.config import panda_config
from pandaserver.srvcore import CoreUtils
from pandaserver.taskbuffer.InputChunk import InputChunk
from pandaserver.taskbuffer.JediDatasetSpec import JediDatasetSpec
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec
from pandaserver.taskbuffer.WorkQueue import WorkQueue

from pkg.proxy import DBProxy


class TaskComplexModule(DBProxy):
    def _get_tasks_datasets_with_unprocessed_inputs(self, comment, tmp_log, *args, **kwargs):
        return []

    def _make_dicts_tasks_datasets_with_unprocessed_inputs(self, res_list, tmp_log, *args):
        return {}, {}, [], {}, {}, {}

    def _read_task_with_unprocessed_inputs(self, jedi_task_id, task_status_map, locked_tasks_list, tmp_log, *args):
        tmp_log.debug(f"jediTaskID={jedi_task_id} read")
        return False, JediTaskSpec(), locked_tasks_list, []

    def _check_task_with_unprocessed_inputs(self, jedi_task_id, comment, tmp_log, task_spec, is_dry_run):
        return False, None, None

    def _get_memory_requirements_unprocessed_inputs(self, comment, tmp_log, jedi_task_id, *args):
        return False, [0]

    def _get_datasets_with_unprocessed_inputs(self, comment, tmp_log, input_chunk_list, task_spec, jedi_task_id, dataset_id, dataset_type, dataset_id_list, *args):
        return False, dataset_id_list, input_chunk_list

    def _read_unprocessed_inputs(self, comment, tmp_log, input_chunk_list, task_spec, jedi_task_id, *args):
        typical_num_files_per_job = 5
        tmp_log.debug(f"jediTaskID={jedi_task_id} typicalNumFilesPerJob={typical_num_files_per_job}")
        return input_chunk_list, typical_num_files_per_job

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
        """
        Get tasks to generate jobs.
        This method is also used for task brokerage and job throttler.

        :param pid: Process ID.
        :param vo: Virtual organization.
        :param workQueue: Work queue object.
        :param prodSourceLabel: Production source label.
        :param cloudName: Cloud name.
        :param nTasks: Max number of tasks to read.
        :param nFiles: Max number of files per task.
        :param isPeeking: Whether for job throttler to peek at the highest priority among waiting tasks without any interventions.
        :param simTasks: The list of tasks to read for dry run without locking them.
        :param minPriority: Minimum priority of tasks to read.
        :param maxNumJobs: Maximum number of jobs to generate.
        :param typicalNumFilesMap: Map of the typical number of input files per work type.
        :param fullSimulation: Whether to read files by ignoring file counts of the dataset for dry run.
        :param simDatasets: The list of datasets to read for dry run without locking them.
        :param mergeUnThrottled: Whether to read tasks with unprocessed unmerged inputs even if enough tasks have been already read.
        :param readMinFiles: Whether to read minimum files for task brokerage.
        :param numNewTaskWithJumbo: The Number of new tasks with jumbo jobs while the total number of running tasks with jumbo jobs is limited.
        :param resource_name: Resource name.
        :param ignore_lock: Whether to ignore lock when reading tasks.
        :param target_tasks: The list of tasks to read for message-driven processing or dry run.
        :param is_dry_run: Whether to read tasks for dry run.
        :param excluded_sites: Sites whose pinned tasks are skipped, e.g. sites the job throttler found saturated.

        :return: List of tasks to generate jobs, the highest priority among waiting tasks if isPeeking is True, or None in case of failure.
        """
        comment = " /* JediDBProxy.getTasksToBeProcessed_JEDI */"
        time_now = naive_utcnow().strftime("%Y/%m/%d %H:%M:%S")
        if simTasks is not None:
            target_tasks = simTasks
            is_dry_run = True
        if target_tasks:
            tmp_log = self.create_tagged_logger(comment, f"jediTasks={str(target_tasks)}")
        elif workQueue is None:
            tmp_log = self.create_tagged_logger(comment, f"vo={vo} queue={None} cloud={cloudName} pid={pid} {time_now}")
        else:
            tmp_log = self.create_tagged_logger(comment, f"vo={vo} queue={workQueue.queue_name} cloud={cloudName} pid={pid} {time_now}")
        tmp_log.debug(f"start label={prodSourceLabel} nTasks={nTasks} nFiles={nFiles} minPriority={minPriority}")
        tmp_log.debug(f"max_num_jobs={maxNumJobs} typicalNumFilesMap={str(typicalNumFilesMap)}")
        tmp_log.debug(f"is_dry_run={is_dry_run} mergeUnThrottled={str(mergeUnThrottled)} readMinFiles={readMinFiles}")
        tmp_log.debug(f"numNewTaskWithJumbo={numNewTaskWithJumbo}")
        if excluded_sites:
            tmp_log.debug(f"excluded_sites={excluded_sites}")

        mem_start = CoreUtils.getMemoryUsage()
        tmp_log.debug(f"memUsage start {mem_start} MB pid={os.getpid()}")
        # return value for failure
        failed_return = None
        # set max number of jobs if undefined
        if maxNumJobs is None:
            tmp_log.debug(f"set max_num_jobs={maxNumJobs} since undefined ")
        super_high_prio_task_ratio = self.getConfigValue("dbproxy", "SUPER_HIGH_PRIO_TASK_RATIO", "jedi")
        if super_high_prio_task_ratio is None:
            super_high_prio_task_ratio = 30
        # time limit to avoid duplication
        if hasattr(self.jedi_config.jobgen, "lockInterval"):
            lock_interval = self.jedi_config.jobgen.lockInterval
        else:
            lock_interval = 10
        time_limit = naive_utcnow() - datetime.timedelta(minutes=lock_interval)
        try:
            # attribute for GROUP BY
            if workQueue is not None:
                attr_name_for_group_by = self.getConfigValue("jobgen", f"GROUPBYATTR_{workQueue.queue_name}", "jedi")
            else:
                attr_name_for_group_by = None
            if attr_name_for_group_by is None or attr_name_for_group_by not in JediTaskSpec.attributes:
                attr_name_for_group_by = "userName"
                set_group_by_attr = False
            else:
                set_group_by_attr = True
            # get tasks and datasets with unprocessed inputs
            res_list = self._get_tasks_datasets_with_unprocessed_inputs(
                comment,
                tmp_log,
                vo,
                workQueue,
                prodSourceLabel,
                cloudName,
                attr_name_for_group_by,
                time_limit,
                minPriority,
                fullSimulation,
                simDatasets,
                mergeUnThrottled,
                resource_name,
                target_tasks,
                excluded_sites=excluded_sites,
            )

            # no tasks
            if res_list == [] and isPeeking:
                return 0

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
                # read datasets
                if not to_skip_task:
                    i_ds_per_task = 0
                    n_ds_per_task = 10
                    task_with_new_jumbo = False
                    for dataset_id, n_files_unprocessed, dataset_type, total_input_files, total_input_events, n_files_waiting, use_jumbo in task_dataset_map[
                        jediTaskID
                    ]:
                        primary_dataset_id = dataset_id
                        dataset_id_list = [dataset_id]
                        task_spec = copy.copy(orig_task_spec)
                        orig_n_files_unprocessed = n_files_unprocessed
                        # reduce NumInputFiles for HPO to avoid redundant workers
                        if num_hpo_samples is not None:
                            if dataset_id not in num_hpo_samples or num_hpo_samples[dataset_id] <= 0:
                                continue
                            if n_files_unprocessed > num_hpo_samples[dataset_id]:
                                n_files_unprocessed = num_hpo_samples[dataset_id]
                        # See if there are different memory requirements that need to be mapped to different chunks
                        to_skip_dataset, memory_requirements = self._get_memory_requirements_unprocessed_inputs(
                            comment,
                            tmp_log,
                            jediTaskID,
                            dataset_id,
                            dataset_type,
                            primary_dataset_id,
                            fullSimulation,
                            orig_n_files_unprocessed,
                            use_jumbo,
                            dataset_with_fake_co_jumbo,
                        )

                        # make InputChunks by ram count
                        input_chunk_list = []
                        if not to_skip_dataset:
                            if not to_skip_dataset:
                                for tmp_mem in memory_requirements:
                                    input_chunk_list.append(InputChunk(task_spec, ramCount=tmp_mem))
                                # merging
                                if dataset_type in JediDatasetSpec.getMergeProcessTypes():
                                    for input_chunk in input_chunk_list:
                                        input_chunk.isMerging = True
                                elif (
                                    use_jumbo in [JediTaskSpec.enum_useJumbo["running"], JediTaskSpec.enum_useJumbo["pending"]]
                                    or (use_jumbo == JediTaskSpec.enum_useJumbo["waiting"] and numNewTaskWithJumbo > 0)
                                ) and n_files_unprocessed > n_files_waiting:
                                    # set jumbo flag only to the first chunk
                                    if dataset_id in dataset_with_fake_co_jumbo:
                                        if orig_task_spec.useScout() and not orig_task_spec.isPostScout():
                                            tmp_log.debug(f"skip jediTaskID={jediTaskID} datasetID={primary_dataset_id} due to jumbo for scouting")
                                            continue
                                        input_chunk_list[0].useJumbo = "fake"
                                    else:
                                        input_chunk_list[0].useJumbo = "full"
                                    # overwrite tmpNumFiles
                                    n_files_unprocessed -= n_files_waiting
                                    if use_jumbo == JediTaskSpec.enum_useJumbo["waiting"]:
                                        task_with_new_jumbo = True
                                elif use_jumbo == JediTaskSpec.enum_useJumbo["lack"]:
                                    input_chunk_list[0].useJumbo = "only"
                                    n_files_unprocessed = 1
                                else:
                                    # only process merging or jumbo if enough jobs are already generated
                                    if maxNumJobs is not None and maxNumJobs <= 0:
                                        tmp_log.debug(f"skip jediTaskID={jediTaskID} datasetID={primary_dataset_id} due to non-merge + enough jobs")
                                        continue

                        # read datasets
                        if not to_skip_dataset:
                            to_skip_dataset, dataset_id_list, input_chunk_list = self._get_datasets_with_unprocessed_inputs(
                                comment,
                                tmp_log,
                                input_chunk_list,
                                task_spec,
                                jediTaskID,
                                dataset_id,
                                dataset_type,
                                dataset_id_list,
                                is_dry_run,
                                fullSimulation,
                                num_avalanche,
                                readMinFiles,
                            )

                        # read job params and files
                        if not to_skip_dataset:
                            # sql to read template
                            sql_read_job_param_template = (
                                f"SELECT jobParamsTemplate FROM {panda_config.schemaJEDI}.JEDI_JobParams_Template WHERE jediTaskID=:jediTaskID "
                            )
                            # read template to generate job parameters
                            var_map = {":jediTaskID": jediTaskID}
                            self.cur.execute(sql_read_job_param_template + comment, var_map)
                            for (clobJobP,) in self.cur:
                                if clobJobP is not None:
                                    task_spec.jobParamsTemplate = clobJobP
                                break
                            # read files
                            input_chunk_list, typical_num_files_per_job = self._read_unprocessed_inputs(
                                comment,
                                tmp_log,
                                input_chunk_list,
                                task_spec,
                                jediTaskID,
                                dataset_id_list,
                                total_input_files,
                                total_input_events,
                                typicalNumFilesMap,
                                maxNumJobs,
                                is_dry_run,
                                readMinFiles,
                                nFiles,
                                fullSimulation,
                                n_files_unprocessed,
                                primary_dataset_id,
                                use_jumbo,
                                orig_n_files_unprocessed,
                                dataset_with_fake_co_jumbo,
                            )

                            # add to return
                            if jediTaskID not in return_map:
                                return_map[jediTaskID] = []
                                i_tasks += 1
                            for input_chunk in input_chunk_list:
                                if not input_chunk.isEmpty:
                                    return_map[jediTaskID].append((task_spec, cloudName, input_chunk))  # type: ignore[arg-type]
                                    i_ds_per_task += 1
                                # reduce the number of jobs
                                if maxNumJobs is not None and not input_chunk.isMerging and input_chunk.masterDataset is not None:
                                    maxNumJobs -= int(math.ceil(float(len(input_chunk.masterDataset.Files)) / float(typical_num_files_per_job)))
                            if i_ds_per_task > n_ds_per_task:
                                tmp_log.debug("escape due to too many datasets to process")
                                break

                        if maxNumJobs is not None and maxNumJobs <= 0:
                            pass
                        # memory check
                        try:
                            mem_limit = 1 * 1024
                            mem_now = CoreUtils.getMemoryUsage()
                            tmp_log.debug(f"memUsage now {mem_now} MB pid={os.getpid()}")
                            if mem_now is not None and mem_start is not None and mem_now - mem_start > mem_limit:
                                tmp_log.warning(f"memory limit exceeds {mem_now}-{mem_start} > {mem_limit} MB : jediTaskID={jediTaskID}")
                                memory_exceed = True
                                break
                        except Exception:
                            pass
                    if task_with_new_jumbo:
                        numNewTaskWithJumbo -= 1
                if not to_skip_task:
                    # commit
                    if not self._commit():
                        raise RuntimeError("Commit error")
                else:
                    tmp_log.debug(f"rollback for jediTaskID={jediTaskID}")
                    # roll back
                    self._rollback()
                # enough tasks
                if i_tasks >= nTasks:
                    break
                # already read enough files to generate jobs
                if maxNumJobs is not None and maxNumJobs <= 0:
                    pass
                # memory limit exceeds
                if memory_exceed:
                    break
            tmp_log.debug(f"returning {i_tasks} tasks")
            # change map to list
            return_list = []
            for tmpJediTaskID, tmpTaskDsList in return_map.items():
                return_list.append((tmpJediTaskID, tmpTaskDsList))
            tmp_log.debug(f"memUsage end {CoreUtils.getMemoryUsage()} MB pid={os.getpid()}")
            return return_list
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmp_log)
            return failed_return

'''


def _tc_build(tmp_path, text, targets=()):
    """Read *text* (and the runs tests' SPEC / PROXY) as the build does -- the loop cuts, the function prints, the reach
    rows and their call bindings, the value reader -- with the LoopTargets of *targets*' lines, and fill
    LoopTarget.carried.  Returns the fragment's loop targets by line."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach, trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        FunctionPrintsNode,
        LoopTarget,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import objects as panda_objects
    from bamboo.codemap.panda import turncarry
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import PROXY, SPEC

    files = {"pkg/spec.py": SPEC, "pkg/proxy.py": PROXY, "pkg/to_process.py": text}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    roots = {"pkg": tmp_path / "pkg"}
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        cuts, _silent = loopcut.extract(modules, MAP_ID, VERSION, set())
        prints = [
            FunctionPrintsNode(
                name=f"m:{found.owner}",
                map_id=MAP_ID,
                derived_from=VERSION,
                owner=found.owner,
                cls=found.cls,
                function=found.func.name,
                count=len(found.statements),
                statements=found.statements,
            )
            for found in trace.function_prints(roots, [module.rel_path for module in modules], calls)
        ]
        fragment = MapFragment(
            map_id=MAP_ID,
            derived_from=VERSION,
            loop_cuts=cuts,
            function_prints=prints,
            reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()),
            loop_targets=[LoopTarget(owner="pkg/to_process.py::getTasksToBeProcessed_JEDI", line=line) for line in targets],
        )
        panda_objects.attach(fragment, modules, calls)
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, MAP_ID, VERSION)
        values = heldfrom.value_reader(
            [], sites, {module.rel_path: module.tree for module in modules}, calls, reach.ReachGraph(fragment.reach_graph)
        )
        turncarry.attach(fragment, modules, values)
    return {one.line: one for one in fragment.loop_targets}


def _tc_lines(text, snippet):
    return [number for number, line in enumerate(text.splitlines(), 1) if snippet in line]


def test_a_cut_reading_what_earlier_turns_took_down_says_the_name_each_turn_carries(tmp_path):
    """TC (the querier's P61 stage 2): getTasksToBeProcessed_JEDI's turn of a task is cut at 3329 under 3301's
    ``maxNumJobs is not None and maxNumJobs <= 0 or ...``; ``maxNumJobs`` is the parameter (printed at 3225 and, None,
    at 3237) and 3495 takes it down by each chunk a turn took -- under 3366 / 3450 / 3494, in the turns of 3489 and
    3370, after 3330's print and the calls 3340 / 3360 / 3384 / 3463, by the chunk's files over the typical files per
    job 3463 printed.  3297 carries it, and 3370 too for the cut 3430 in its turn; 3297 carries
    ``numNewTaskWithJumbo`` (3514) for the cuts 3415 and 3430 in 3370's turns.  ``i_tasks``, carried and read by no
    cut, has no record; 3370's LoopTarget, which none made before, is made."""
    text = TC_TO_PROCESS
    loop = _kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):")
    held = _kw_at(text, "if not to_skip_task:", loop)
    datasets = _kw_at(text, "for dataset_id, n_files_unprocessed, dataset_type", held)
    decrement = _kw_at(text, "maxNumJobs -= int(math.ceil(")
    chunks = _kw_at(text, "for input_chunk in input_chunk_list:", _kw_at(text, "# add to return"))
    read = _kw_at(text, "# read job params and files") + 1
    jumbo = _kw_at(text, "numNewTaskWithJumbo -= 1")
    skipping = _kw_at(text, "continue", _kw_at(text, "skipping no pmerge"))
    scouting = _kw_at(text, "continue", _kw_at(text, "due to jumbo for scouting"))
    enough = _kw_at(text, "continue", _kw_at(text, "due to non-merge + enough jobs"))
    calls = [
        _kw_at(text, "= self._read_task_with_unprocessed_inputs("),
        _kw_at(text, "= self._check_task_with_unprocessed_inputs("),
        _kw_at(text, "= self._get_memory_requirements_unprocessed_inputs("),
        _kw_at(text, "= self._read_unprocessed_inputs("),
    ]
    targets = _tc_build(tmp_path, text, targets=[loop])

    assert {line: [one.name for one in target.carried] for line, target in targets.items()} == {
        loop: ["maxNumJobs", "numNewTaskWithJumbo"],
        datasets: ["maxNumJobs"],
    }
    assert targets[datasets].iter == "task_dataset_map[jediTaskID]" and targets[datasets].last > decrement
    budget, taken = targets[loop].carried
    (step,) = budget.rebinds
    assert (budget.before, budget.before_prints) == ([0], [_kw_at(text, 'f"max_num_jobs='), _kw_at(text, "set max_num_jobs=")])
    assert (step.line, step.op, step.loops, [test.line for test in step.tests]) == (
        decrement, "-=", [chunks, datasets], [held, read, decrement - 1]
    )
    assert (step.prints.turn, step.prints.before, step.calls) == (loop, [_kw_at(text, "getting jediTaskID") - 1], calls)
    assert {(one.kind, one.name, tuple(one.steps)) for one in step.sources} >= {("constant", "5", ())}
    assert any(one.steps[-2:] == [".masterDataset", ".Files"] for one in step.sources)
    assert [printed.statement for one in step.sources if one.kind == "constant" for printed in one.printed] == [
        f"pkg/to_process.py:{_kw_at(text, 'typicalNumFilesPerJob=')}"
    ]
    assert not [one for one in step.sources if one.kind == "parameter" and one.name == "maxNumJobs"]
    assert budget.reads == sorted([_kw_at(text, "if (maxNumJobs is not None and maxNumJobs <= 0)"), decrement - 1, *_tc_lines(text, "if maxNumJobs is not None and maxNumJobs <= 0:")])
    assert budget.cuts == [skipping, enough]
    (inner,) = targets[datasets].carried[0].rebinds
    assert (targets[datasets].carried[0].cuts, inner.prints.turn, [test.line for test in inner.tests]) == (
        [enough], datasets, [read, decrement - 1]
    )
    assert (taken.before_prints, [(one.line, one.op, [test.line for test in one.tests]) for one in taken.rebinds], taken.cuts) == (
        [_kw_at(text, 'f"numNewTaskWithJumbo=')], [(jumbo, "-=", [held, jumbo - 1])], [scouting, enough]
    )


def test_a_name_bound_again_off_another_value_or_only_before_the_loop_is_carried_by_no_turn(tmp_path):
    """TC's counter-cases on getTasksToBeProcessed_JEDI: ``maxNumJobs`` bound again in the turn to another value
    (``n_jobs_left``) carries nothing from the turns before; ``numNewTaskWithJumbo`` taken down once before the loop,
    not in it, neither.  Bound again off its own value (``maxNumJobs = maxNumJobs - ...``), it is carried, the step's
    sources what it takes off, not the name's own.  Set anew for each task (``maxNumJobs = budget_per_task`` before
    its datasets), 3430's cut reads what the dataset loop's turns left and none of the task loop's, whose own cut 3329
    still reads what it carries."""
    text = TC_TO_PROCESS.replace("maxNumJobs -= int(math.ceil(", "maxNumJobs = maxNumJobs - int(math.ceil(")
    targets = _tc_build(tmp_path / "self", text)
    loop = _kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):")
    (step,) = targets[loop].carried[0].rebinds
    assert (targets[loop].carried[0].name, step.op) == ("maxNumJobs", "=")
    assert ("constant", "5") in {(one.kind, one.name) for one in step.sources}
    assert not [one for one in step.sources if one.kind == "parameter" and one.name == "maxNumJobs"]

    text = TC_TO_PROCESS.replace(
        "maxNumJobs -= int(math.ceil(float(len(input_chunk.masterDataset.Files)) / float(typical_num_files_per_job)))",
        "maxNumJobs = n_jobs_left",
    )
    targets = _tc_build(tmp_path / "other", text)
    assert {line: [one.name for one in target.carried] for line, target in targets.items()} == {
        _kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):"): ["numNewTaskWithJumbo"]
    }

    text = TC_TO_PROCESS.replace(
        "                    if task_with_new_jumbo:\n                        numNewTaskWithJumbo -= 1\n", ""
    ).replace("            i_tasks = 0\n", "            i_tasks = 0\n            numNewTaskWithJumbo -= 1\n")
    targets = _tc_build(tmp_path / "before", text)
    assert [(line, [one.name for one in target.carried]) for line, target in sorted(targets.items())] == [
        (_kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):"), ["maxNumJobs"]),
        (_kw_at(text, "for dataset_id, n_files_unprocessed, dataset_type", _kw_at(text, "if not to_skip_task:")), ["maxNumJobs"]),
    ]

    # A budget set anew for each task before its datasets: 3430 reads what 3370's turns left, not 3297's.
    text = TC_TO_PROCESS.replace(
        "                if not to_skip_task:\n                    i_ds_per_task = 0\n",
        "                if not to_skip_task:\n                    maxNumJobs = budget_per_task\n                    i_ds_per_task = 0\n",
    )
    targets = _tc_build(tmp_path / "anew", text)
    loop = _kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):")
    datasets = _kw_at(text, "for dataset_id, n_files_unprocessed, dataset_type", _kw_at(text, "if not to_skip_task:", loop))
    assert (targets[loop].carried[0].name, targets[loop].carried[0].cuts, targets[datasets].carried[0].cuts) == (
        "maxNumJobs",
        [_kw_at(text, "continue", _kw_at(text, "skipping no pmerge"))],
        [_kw_at(text, "continue", _kw_at(text, "due to non-merge + enough jobs"))],
    )


def test_what_a_loop_carries_comes_from_before_it_through_its_body(tmp_path):
    """TC on getTasksToBeProcessed_JEDI's shape: 3430's cut reading ``i_ds_per_task`` (bound anew to 0 at the top of
    each task's turn, 3367, and counted up in the dataset loop, 3492) reads what 3370's turns carry and none of 3297's;
    ``numNewTaskWithJumbo`` taken down in the dataset loop's ``else`` is 3297's, not 3370's; the budget printed after
    the loop is not a print of the value the loop starts with."""
    text = TC_TO_PROCESS.replace(
        "                                    if maxNumJobs is not None and maxNumJobs <= 0:\n"
        '                                        tmp_log.debug(f"skip jediTaskID={jediTaskID} datasetID={primary_dataset_id} due to non-merge + enough jobs")',
        "                                    if i_ds_per_task > n_ds_per_task:\n"
        '                                        tmp_log.debug(f"skip jediTaskID={jediTaskID} datasetID={primary_dataset_id} due to non-merge + enough jobs")',
    )
    text = text.replace(
        "                    if task_with_new_jumbo:\n                        numNewTaskWithJumbo -= 1\n",
        "                    else:\n                        if task_with_new_jumbo:\n                            numNewTaskWithJumbo -= 1\n",
    )
    text = text.replace(
        '            tmp_log.debug(f"returning {i_tasks} tasks")\n',
        '            tmp_log.debug(f"left max_num_jobs={maxNumJobs}")\n            tmp_log.debug(f"returning {i_tasks} tasks")\n',
    )
    targets = _tc_build(tmp_path, text)
    loop = _kw_at(text, "for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):")
    datasets = _kw_at(text, "for dataset_id, n_files_unprocessed, dataset_type", _kw_at(text, "if not to_skip_task:", loop))
    assert {line: [one.name for one in target.carried] for line, target in targets.items()} == {
        loop: ["maxNumJobs", "numNewTaskWithJumbo"],
        datasets: ["i_ds_per_task"],
    }
    assert targets[datasets].carried[0].before == [_kw_at(text, "i_ds_per_task = 0")]
    assert targets[loop].carried[0].before_prints == [_kw_at(text, 'f"max_num_jobs='), _kw_at(text, "set max_num_jobs=")]


def test_an_earlier_write_s_arms_say_which_lie_on_a_way_to_the_put(tmp_path, monkeypatch):
    """KW-2: 4487's UPDATE writes the status 4434 / 4436 / 4440 / 4443 / 4446 / 4469 chose.  4434 / 4436 (retry from
    exhausted), 4440 (avalanche) and 4443 (resume of a staging task) are each followed by ``sync_action_only = True``,
    which 4528's ``commandStr not in ["pause", "resume"] and not sync_action_only`` holding the put at 4529 reads: no
    task 4487 wrote from them is handed on.  4446 and 4469 are on a way to it as far as the flags go (4469's 'dummy'
    comes only from resume, which 4528 shuts -- a reading of commandStatusMap's values, not of the flags)."""
    snippets = [
        'newTaskStatus = "running"',
        "# KW_ARM",
        'newTaskStatus = "scouting"',
        'newTaskStatus = "staged"',
        'newTaskStatus = commandStatusMap[commandStr]["doing"]',
        'sqlTU += "SET status=oldStatus,"',
    ]
    fragment, commands = _kw_commands(tmp_path, monkeypatch, arms=snippets)
    handed = _kw_at(commands, 'if commandStr not in ["pause", "resume"] and not sync_action_only:')
    put = _kw_at(commands, 'retTaskIDs[jediTaskID] = {"command": commandStr, "comment": comComment, "oldStatus": taskStatus}')
    (record,) = [one for one in fragment.put_writes if one.line == put]
    assert [(arm.line, arm.reaches, arm.shut_at) for arm in record.earlier[0].arms] == [
        (_kw_at(commands, snippets[0]), False, [handed]),
        (_kw_at(commands, snippets[1]), False, [handed]),
        (_kw_at(commands, snippets[2]), False, [handed]),
        (_kw_at(commands, snippets[3]), False, [handed]),
        (_kw_at(commands, snippets[4]), True, []),
        (_kw_at(commands, snippets[5]), True, []),
    ]


def test_an_arm_a_literal_flag_s_test_shuts_or_one_before_the_loop_reaches_the_call(tmp_path, monkeypatch):
    """KW-2 on prepareTasksToBeFinished_JEDI (pin d, SCOUT_FINISH): 4076's ``setDeftStatus_JEDI`` call sits under
    ``if newTaskStatus == "exhausted":`` after 4073's UPDATE, ``newTaskStatus`` bound to literals only: the arm writing
    'exhausted' reaches it, those writing 'scouted', 'tobroken', 'defined', 'registered' and 'prepared' are shut at
    the test; the put into ``ret_list`` at 4082 is under none, so each reaches it.  The text's
    ``modificationTime=CURRENT_DATE`` (3838, before the loop) runs before every turn, and reaches both."""
    from bamboo.codemap.models import KeyFrom
    from tests.test_codemap_runs import SCOUT_FINISH

    scout = SCOUT_FINISH + "\n    def setDeftStatus_JEDI(self, jedi_task_id, status):\n        return None\n"
    loop = _kw_at(scout, "for jediTaskID in jediTaskIDList:")
    update = _kw_at(scout, "self.cur.execute(sqlTU + comment, varMap)", loop)
    statuses = ["exhausted", "scouted", "tobroken", "defined", "registered", "prepared"]
    arms = [_kw_at(scout, f'newTaskStatus = "{one}"', loop) for one in statuses]
    text = _kw_at(scout, 'sqlTU += "SET status=:status,modificationTime=CURRENT_DATE')
    froms = [
        KeyFrom(
            owner="pkg/scout.py::prepareTasksToBeFinished_JEDI",
            statement=update,
            table="JEDI_Tasks",
            term="jediTaskID=:jediTaskID",
            writes={"JediTaskSpec.status": arms, "JediTaskSpec.modificationTime": [text]},
        )
    ]
    fragment = _kw_build(tmp_path, monkeypatch, froms, scout=scout)
    exhausted = _kw_at(scout, 'if newTaskStatus == "exhausted":', update)
    deft = _kw_at(scout, "self.setDeftStatus_JEDI(jediTaskID, newTaskStatus)", update)
    put = _kw_at(scout, "ret_list.append(jediTaskID)")
    found = {one.line: [write for write in one.earlier if write.line == update][0].arms for one in fragment.put_writes if one.loop == loop}
    assert [(arm.line, arm.reaches, arm.shut_at) for arm in found[deft]] == [
        (text, True, []),
        (arms[0], True, []),
        *[(one, False, [exhausted]) for one in arms[1:]],
    ]
    assert [(arm.line, arm.reaches, arm.shut_at) for arm in found[put]] == [(one, True, []) for one in [text, *arms]]


#: KW-2: pin s's reactivatePendingTasks_JEDI (task_complex_module 4653-4761) whole, with the history writer and the
#: callees it calls in the turn.
KW2_PENDING = r'''
import datetime

from pandacommon.pandautils.PandaUtils import naive_utcnow
from pandaserver.config import panda_config
from pandaserver.taskbuffer.db_proxy_mods.task_utils_module import get_task_utils_module
from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec, is_msg_driven

from pkg.proxy import DBProxy


class Pending(DBProxy):
    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": None})

    def push_task_status_message(self, task_spec, jedi_task_id, status, split_rule=None):
        return None

    def setDeftStatus_JEDI(self, jediTaskID, taskStatus):
        return None

    def setSuperStatus_JEDI(self, jediTaskID, superStatus):
        return None

    def reactivatePendingTasks_JEDI(
        self,
        vo: str | None,
        prodSourceLabel: str | None,
        timeLimit: int,
        timeoutLimit: int | None = None,
        minPriority: int | None = None,
    ) -> tuple[int | None, set[int] | None]:
        comment = " /* JediDBProxy.reactivatePendingTasks_JEDI */"
        tmpLog = self.create_tagged_logger(comment, f"vo={vo} label={prodSourceLabel} limit={timeLimit} min timeout={timeoutLimit}hours minPrio={minPriority}")
        tmpLog.debug("start")
        try:
            timeoutDate = None
            if timeoutLimit is not None:
                timeoutDate = naive_utcnow() - datetime.timedelta(hours=timeoutLimit)
            # sql to get pending tasks
            varMap: dict[str, Any] = {}
            varMap[":status"] = "pending"
            varMap[":timeLimit"] = naive_utcnow() - datetime.timedelta(minutes=timeLimit)
            sqlTL = "SELECT jediTaskID,frozenTime,errorDialog,parent_tid,splitRule,startTime "
            sqlTL += "FROM {0}.JEDI_Tasks tabT,{0}.JEDI_AUX_Status_MinTaskID tabA ".format(panda_config.schemaJEDI)
            sqlTL += "WHERE tabT.status=tabA.status AND tabT.jediTaskID>=tabA.min_jediTaskID "
            sqlTL += "AND tabT.status=:status AND tabT.modificationTime<:timeLimit AND tabT.oldStatus IS NOT NULL "
            if vo not in [None, "any"]:
                varMap[":vo"] = vo
                sqlTL += "AND vo=:vo "
            if prodSourceLabel not in [None, "any"]:
                varMap[":prodSourceLabel"] = prodSourceLabel
                sqlTL += "AND prodSourceLabel=:prodSourceLabel "
            if minPriority is not None:
                varMap[":minPriority"] = minPriority
                sqlTL += "AND currentPriority>=:minPriority "
            # sql to update tasks
            sqlTU = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTU += "SET status=oldStatus,oldStatus=NULL "
            sqlTU += "WHERE jediTaskID=:jediTaskID AND oldStatus IS NOT NULL AND status=:oldStatus "
            # sql to timeout tasks
            sqlTO = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlTO += "SET status=:newStatus,errorDialog=:errorDialog,modificationtime=CURRENT_DATE,stateChangeTime=CURRENT_DATE "
            sqlTO += "WHERE jediTaskID=:jediTaskID AND status=:oldStatus "
            # start transaction
            self.conn.begin()
            self.cur.execute(sqlTL + comment, varMap)
            resTL = self.cur.fetchall()
            # loop over all tasks
            nRow = 0
            msg_driven_taskid_set = set()
            for jediTaskID, frozenTime, errorDialog, parent_tid, splitRule, startTime in resTL:
                timeoutFlag = False
                # check parent
                parentRunning = False
                if parent_tid not in [None, jediTaskID]:
                    tmpStat = get_task_utils_module(self).checkParentTask_JEDI(parent_tid, jediTaskID, use_commit=False)
                    # if parent is running
                    if tmpStat == "running":
                        parentRunning = True
                # if timeout
                if not parentRunning and timeoutDate is not None and frozenTime is not None and frozenTime < timeoutDate:
                    timeoutFlag = True
                    # go to exhausted
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":newStatus"] = "exhausted"
                    varMap[":oldStatus"] = "pending"
                    if errorDialog is None:
                        errorDialog = ""
                    else:
                        errorDialog += ". "
                    errorDialog += f"timeout while in pending since {frozenTime.strftime('%Y/%m/%d %H:%M:%S')}"
                    varMap[":errorDialog"] = errorDialog[: JediTaskSpec._limitLength["errorDialog"]]
                    sql = sqlTO
                else:
                    varMap = {}
                    varMap[":jediTaskID"] = jediTaskID
                    varMap[":oldStatus"] = "pending"
                    sql = sqlTU
                self.cur.execute(sql + comment, varMap)
                tmpRow = self.cur.rowcount
                if tmpRow > 0:
                    if timeoutFlag:
                        tmpLog.info(f"#ATM #KV jediTaskID={jediTaskID} timeout")
                    else:
                        tmpLog.info(f"#ATM #KV jediTaskID={jediTaskID} action=reactivate")
                        if is_msg_driven(splitRule):
                            # added msg driven tasks
                            msg_driven_taskid_set.add(jediTaskID)
                nRow += tmpRow
                if tmpRow > 0:
                    self.record_task_status_change(jediTaskID)
                # update DEFT for timeout
                if timeoutFlag:
                    self.push_task_status_message(None, jediTaskID, varMap[":newStatus"], splitRule)
                    deftStatus = varMap[":newStatus"]
                    self.setDeftStatus_JEDI(jediTaskID, deftStatus)
                    self.setSuperStatus_JEDI(jediTaskID, deftStatus)
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            # return
            tmpLog.debug(f"updated {nRow} rows")
            return nRow, msg_driven_taskid_set
        except Exception:
            # roll back
            self._rollback()
            # error
            self.dump_error_message(tmpLog)
            return None, None

    # insert lib dataset and files
'''


def test_a_flag_set_on_the_arm_s_way_shuts_the_put_or_the_calls_of_the_other_way(tmp_path, monkeypatch):
    """KW-2 on reactivatePendingTasks_JEDI (pin s): the UPDATE at 4729 writes 'exhausted' and an errorDialog
    (4715 / 4722, sqlTO 4723) where the task timed out (``timeoutFlag = True``), else sqlTU (4728).  The put into
    ``msg_driven_taskid_set`` at 4738 sits in ``if timeoutFlag:``'s ``else``: the timeout's arms are shut there and
    4728 reaches it; the calls 4744 / 4746 / 4747 under ``if timeoutFlag:`` are the other way round."""
    from bamboo.codemap.models import KeyFrom

    text = KW2_PENDING
    run = _kw_at(text, "self.cur.execute(sql + comment, varMap)")
    timeout = [_kw_at(text, 'varMap[":newStatus"] = "exhausted"'), _kw_at(text, 'varMap[":errorDialog"] = errorDialog['), _kw_at(text, "sql = sqlTO")]
    reactivate = _kw_at(text, "sql = sqlTU", run - 10)
    froms = [
        KeyFrom(
            owner="pkg/pending.py::reactivatePendingTasks_JEDI",
            statement=run,
            table="JEDI_Tasks",
            term="jediTaskID=:jediTaskID",
            writes={"JediTaskSpec.status": [timeout[0], timeout[2], reactivate], "JediTaskSpec.errorDialog": [timeout[1]]},
        )
    ]
    fragment = _kw_build(tmp_path, monkeypatch, froms, pending=text)
    put = _kw_at(text, "msg_driven_taskid_set.add(jediTaskID)")
    first = _kw_at(text, "if timeoutFlag:", run)
    then = _kw_at(text, "if timeoutFlag:", put)
    found = {one.line: [(arm.line, arm.reaches, arm.shut_at) for arm in one.earlier[0].arms] for one in fragment.put_writes}
    assert found[put] == [*[(one, False, [first]) for one in timeout], (reactivate, True, [])]
    for call in ("self.push_task_status_message(None, jediTaskID", "self.setDeftStatus_JEDI(jediTaskID, deftStatus)", "self.setSuperStatus_JEDI(jediTaskID, deftStatus)"):
        assert found[_kw_at(text, call)] == [*[(one, True, []) for one in timeout], (reactivate, False, [then])], call


#: JM: pin s's _make_dicts_tasks_datasets_with_unprocessed_inputs (task_complex_module 1902-2043) whole, for
#: TC_TO_PROCESS's stub of it.
JM_MAKE_DICTS = r'''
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

#: TC_TO_PROCESS's stub of _make_dicts_tasks_datasets_with_unprocessed_inputs.
_JM_STUB = """    def _make_dicts_tasks_datasets_with_unprocessed_inputs(self, res_list, tmp_log, *args):
        return {}, {}, [], {}, {}, {}
"""


def _jm_text(old="", new=""):
    """getTasksToBeProcessed_JEDI with the real _make_dicts beside it (*old* in it read as *new*), the line in 3301's
    body putting a dataset to the fake co-jumbo set marked as an arm's."""
    text = TC_TO_PROCESS.replace(_JM_STUB, JM_MAKE_DICTS.lstrip("\n")).replace("import copy\n", "import copy\nimport random\n", 1)
    if old:
        assert text.count(old) == 1
        text = text.replace(old, new)
    return text.replace("dataset_with_fake_co_jumbo.add(dataset_id)\n", "dataset_with_fake_co_jumbo.add(dataset_id)  # JM_ARM\n", 1)


def _jm_build(tmp_path, text):
    """Read *text* (and the runs tests' SPEC / PROXY) as the build does -- the function prints, the reach rows, the
    read sites, the guards on the way to the marked arm -- and fill HeldChange.prints.  Returns the fragment."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach, trace
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        Branch,
        FunctionPrintsNode,
        JunctionNode,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import putprints
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import PROXY, SPEC

    files = {"pkg/spec.py": SPEC, "pkg/proxy.py": PROXY, "pkg/to_process.py": text}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    roots = {"pkg": tmp_path / "pkg"}
    calls = sqlwrite.corpus_calls(modules, roots)
    line = _kw_at(text, "# JM_ARM")
    junctions = [
        JunctionNode(
            name="m:jm",
            map_id=MAP_ID,
            derived_from=VERSION,
            subject="JediDatasetSpec.useJumbo",
            owner="pkg/to_process.py::TaskComplexModule.getTasksToBeProcessed_JEDI",
            anchor=Anchor(package="pkg", file="pkg/to_process.py", line_start=line),
            branches=[Branch(outcome="'fake'", line=line)],
        )
    ]
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
        prints = [
            FunctionPrintsNode(
                name=f"m:{found.owner}",
                map_id=MAP_ID,
                derived_from=VERSION,
                owner=found.owner,
                cls=found.cls,
                function=found.func.name,
                count=len(found.statements),
                statements=found.statements,
            )
            for found in trace.function_prints(roots, [module.rel_path for module in modules], calls)
        ]
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, MAP_ID, VERSION)
        record = reach.ReachGraph(reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()))
        guards, parameters, _sets, _writes, _fields = heldfrom.guard_froms(junctions, sites, trees, calls, record)
    fragment = MapFragment(
        map_id=MAP_ID,
        derived_from=VERSION,
        junctions=junctions,
        function_prints=prints,
        guard_froms=guards,
        parameter_froms=parameters,
    )
    putprints.attach(fragment, modules)
    return fragment


def test_a_test_reading_an_item_of_a_filled_mapping_says_the_step_and_the_put_its_turn_s_print(tmp_path):
    """JM (P152, MT-ready-stuck 3): getTasksToBeProcessed_JEDI's 3301 reads ``task_with_jumbo_map[jediTaskID]``, a
    mapping _make_dicts_tasks_datasets_with_unprocessed_inputs made empty at 1928 and filled at 1959 off each row's
    ``use_jumbo``, returned at 2043 and unpacked at 3287.  The guard says the step (``[jediTaskID]``); held_elements
    with it gives the put's value, the row's ``[10]``; and the put is after the turn's print 1945, which says both
    the key and the value."""
    text = _jm_text()
    fragment = _jm_build(tmp_path, text)
    test = _kw_at(text, "if (maxNumJobs is not None and maxNumJobs <= 0) or task_with_jumbo_map[jediTaskID]")
    guard = next(one for one in fragment.guard_froms if one.test_line == test and one.name == "task_with_jumbo_map")
    assert guard.items == [["[jediTaskID]"]]
    (source,) = [one for one in guard.sources if one.made_empty]
    values, stays = heldfrom.held_elements(source, "[jediTaskID]")
    assert ([(one.kind, one.name, one.steps) for one in values], stays) == ([("parameter", "res_list", ["[*]", "[10]"])], False)
    put = _kw_at(text, "task_with_jumbo_map[jedi_task_id] = use_jumbo")
    (change,) = [one for one in source.changes if one.at == f"pkg/to_process.py:{put}"]
    assert change.prints == [_kw_at(text, "tmp_log.debug(", _kw_at(text, "in res_list:", _kw_at(text, "def _make_dicts")))]


def test_a_print_after_the_put_on_some_ways_or_before_its_name_is_bound_again_is_not_the_put_s(tmp_path):
    """JM's counter-cases: the turn's print moved after the put, or under an ``if`` before it, says nothing of what
    the put stores; and with the key bound again between the print and the put (``jedi_task_id = int(...)``), the
    put of a value the print does not hold (1957's ``task_status``) has none, while 1959's ``use_jumbo``, printed, keeps
    it.  A print before the loop is not the putting turn's."""
    from bamboo.codemap.panda import putprints

    start = "            tmp_log.debug(\n                \"jediTaskID={0} datasetID={1} tmpNumFiles={2} type={3} prio={4} useJumbo={5} nFilesWaiting={6}\".format(\n"
    print_block = start + "                    jedi_task_id, dataset_id, n_files_unprocessed, dataset_type, current_priority, use_jumbo, n_files_waiting\n                )\n            )\n"
    put_line = "            task_with_jumbo_map[jedi_task_id] = use_jumbo\n"

    after = _jm_text(print_block, "").replace(put_line, put_line + print_block, 1)
    some = _jm_text(print_block, "            if use_jumbo:\n" + "\n".join("    " + one if one else one for one in print_block.split("\n")))
    rebound = _jm_text(
        "            # make task-status mapping\n",
        "            jedi_task_id = int(jedi_task_id)\n            # make task-status mapping\n",
    )
    # A print before the loop is the call's, not the putting turn's, though what it prints holds at the put.
    before = _jm_text(
        "        task_merge_map: dict[str, Any] = {}\n",
        "        task_merge_map: dict[str, Any] = {}\n        tmp_log.debug(f\"work_queue={work_queue}\")\n",
    )
    fragment = _jm_build(tmp_path / "before", before)
    put = _kw_at(before, "task_with_jumbo_map[jedi_task_id] = use_jumbo")
    assert putprints._prints(f"pkg/to_process.py:{put}", "", "work_queue", *_jm_trees(fragment, before)) == []
    for name, text in (("after", after), ("some", some), ("rebound", rebound)):
        fragment = _jm_build(tmp_path / name, text)
        test = _kw_at(text, "if (maxNumJobs is not None and maxNumJobs <= 0) or task_with_jumbo_map[jediTaskID]")
        guard = next(one for one in fragment.guard_froms if one.test_line == test and one.name == "task_with_jumbo_map")
        (source,) = [one for one in guard.sources if one.made_empty]
        (change,) = source.changes
        if name == "rebound":
            assert change.prints == [_kw_at(text, "tmp_log.debug(", _kw_at(text, "in res_list:", _kw_at(text, "def _make_dicts")))], name
            status = _kw_at(text, "task_status_map[jedi_task_id] = task_status")
            assert putprints._prints(f"pkg/to_process.py:{status}", "jedi_task_id", "task_status", *_jm_trees(fragment, text)) == [], name
        else:
            assert change.prints == [], name


def _jm_trees(fragment, text):
    """The trees and print holes putprints reads, for *text* at pkg/to_process.py."""
    tree = ast.parse(text)
    attach_parents(tree)
    holes = {}
    for node in fragment.function_prints:
        for statement in node.statements:
            holes.setdefault(node.owner.partition("::")[0], {})[statement.line] = [
                hole.expression for row in statement.rows for hole in row.holes or []
            ]
    return {"pkg/to_process.py": tree}, holes


def test_the_item_steps_and_the_names_a_put_s_print_must_hold_are_read_as_spelled():
    """JM: a test's subscript steps on the name itself, the longest chain once -- getTasksToExecCommand_JEDI's
    ``commandStatusMap[commandStr]["doing"]`` by ``[commandStr]`` then ``['doing']``; a subscript of an attribute
    (``JediTaskSpec.enum_useJumbo['pending']``) is no step of ``JediTaskSpec``.  A put's texts are read by names and the
    attribute chains off them as spelled: a print of ``self.taskID`` says nothing of ``self.pid``."""
    from bamboo.codemap.panda import putprints

    def items(text, name):
        test = ast.parse(text, mode="eval").body
        attach_parents(test)
        return heldfrom._items_read(test, name)

    jumbo = "task_with_jumbo_map[jediTaskID] == JediTaskSpec.enum_useJumbo['pending'] or mergeUnThrottled"
    assert items(jumbo, "task_with_jumbo_map") == [["[jediTaskID]"]]
    assert items(jumbo, "JediTaskSpec") == []
    assert items('commandStatusMap[commandStr]["doing"] != "dummy"', "commandStatusMap") == [["[commandStr]", "['doing']"]]
    assert putprints._names("self.pid") == {"self.pid"}
    assert putprints._names("task_dataset_map[jedi_task_id] + data.items") == {"task_dataset_map", "jedi_task_id", "data.items"}


#: KS: TaskBuffer.storeJobs' late bulk path (pin s 352-500, cut to the parts the put reads), the bulk insert's loop
#: over what it was handed (job_complex_module 3683) and the call keeping unprocessedMap from what it returns
#: (455 / 473).
KS_STORE = r'''
from pkg.proxy import DBProxy


class Store(DBProxy):
    def storeJobs(self, jobs, user, serNum, bulk_job_insert, fileIDPool=[], unprocessedMap=None):
        params_for_bulk_insert = []
        for idxJob, job in enumerate(jobs):
            if not bulk_job_insert:
                tmp_ret_i = self.insertNewJob(job, user, serNum, fileIDPool=fileIDPool, unprocessedMap=unprocessedMap)
                if unprocessedMap is not None:
                    tmp_ret_i, unprocessedMap = tmp_ret_i
            else:
                # keep parameters for late bulk execution
                params_for_bulk_insert.append(
                    [
                        [job, user, serNum],
                        {
                            "fileIDPool": fileIDPool,
                            "unprocessedMap": unprocessedMap,
                        },
                    ]
                )
            serNum += 1
            try:
                fileIDPool = fileIDPool[len(job.Files) :]
            except Exception:
                fileIDPool = []
        if bulk_job_insert:
            self.bulk_insert_new_jobs(params_for_bulk_insert)

    def bulk_insert_new_jobs(self, arg_list):
        for args, kwargs in arg_list:
            if args[1] is None:
                continue
            job = args[0]  # KS_ARM
            self.insertNewJob(job, args[1], args[2], **kwargs)

    def insertNewJob(self, job, user, serNum, fileIDPool=None, unprocessedMap=None):
        return True, unprocessedMap

    def ordered(self, ids, rows):
        pool = ids
        for row in rows:
            pool = pool[1:]
        out = []
        for idx, one in enumerate(pool):
            out.append((one, row))
        for first, second in out:
            if first.jobStatus == "ready":
                first.jobStatus = "running"  # KS_FIRST_ARM
        self.take_ordered(out)

    def take_ordered(self, pairs):
        for one, row in pairs:
            if row.jobStatus == "ready":
                row.jobStatus = "running"  # KS_ORDER_ARM

    def keyed(self, ids, rows):
        pool = ids
        for row in rows:
            pool = pool[1:]
        by_id = {}
        for one in pool:
            by_id[one] = []
            by_id[one].append(row)
        pairs = []
        for key, values in by_id.items():
            pairs.append((key, values))
        self.take_keyed(pairs)

    def take_keyed(self, pairs):
        for key, values in pairs:
            for row in values:
                if row.jobStatus == "ready":
                    row.jobStatus = "running"  # KS_KEYED_ARM
'''


def test_a_put_value_s_stop_says_where_in_the_value_it_sits_and_a_read_of_another_part_leaves_the_container(tmp_path):
    """KS: storeJobs puts ``[[job, user, serNum], {"fileIDPool": fileIDPool, "unprocessedMap": unprocessedMap}]``
    into ``params_for_bulk_insert`` (TaskBuffer 476); ``fileIDPool`` is bound again from itself each turn (500) and
    ``unprocessedMap`` from what insertNewJob returns (473), so the value's reading stops at each -- in the kwargs, at
    ``[1]['fileIDPool']`` and ``[1]['unprocessedMap']``.  The bulk insert reads ``args[1]``, the user, ``[*][0][1]``:
    held_elements with those steps leaves the container out; one reaching a stop's place, or none given, keeps it."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        Anchor,
        Branch,
        JunctionNode,
        KeyStop,
        SourceModule,
    )
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import PROXY, SPEC

    files = {"pkg/spec.py": SPEC, "pkg/proxy.py": PROXY, "pkg/store.py": KS_STORE}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    junctions = [
        JunctionNode(
            name=f"m:ks:{function}",
            map_id=MAP_ID,
            derived_from=VERSION,
            subject="JobSpec.jobStatus",
            owner=f"pkg/store.py::Store.{function}",
            anchor=Anchor(package="pkg", file="pkg/store.py", line_start=_kw_at(KS_STORE, marker)),
            branches=[Branch(outcome="'defined'", line=_kw_at(KS_STORE, marker))],
        )
        for function, marker in (
            ("bulk_insert_new_jobs", "# KS_ARM"),
            ("take_ordered", "# KS_ORDER_ARM"),
            ("ordered", "# KS_FIRST_ARM"),
            ("take_keyed", "# KS_KEYED_ARM"),
        )
    ]
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()))
        guards, parameters, *_rest = heldfrom.guard_froms(junctions, [], {m.rel_path: m.tree for m in modules}, calls, record)
    (arg_list,) = [one for one in parameters if one.owner.endswith("bulk_insert_new_jobs") and one.parameter == "arg_list"]
    (container,) = [one for one in arg_list.sources if one.made_empty]
    (put,) = [one for one in container.changes if one.at == f"pkg/store.py:{_kw_at(KS_STORE, 'params_for_bulk_insert.append(')}"]
    assert sorted((stop.kind, stop.paths) for stop in put.value_stops) == [
        ("cycle", ["[1]['fileIDPool']"]),
        ("cycle", ["[1]['unprocessedMap']"]),
    ]
    assert heldfrom.held_elements(container, "[*]", ["[0]", "[1]"])[1] is False
    assert heldfrom.held_elements(container, "[*]", ["[1]", "['fileIDPool']"])[1] is True
    assert heldfrom.held_elements(container, "[*]", ["[1]", "[*]"])[1] is True
    assert heldfrom.held_elements(container, "[*]", ["[0]", "[0]", ".PandaID"])[1] is False
    assert heldfrom.held_elements(container, "[*]", ["[1]", ".keys"])[1] is True
    assert heldfrom.held_elements(container, "[*]")[1] is True
    # A stop on the value whole -- no place in it -- is on any read of it.
    assert heldfrom._stop_reached(KeyStop(kind="cycle", name="fileIDPool"), ["[0]", "[1]"]) is True
    # A place is where the stop sits in the value read: enumerate(pool)'s stop at [*][1], read by the loop's [*] and
    # its target's [1], is the element whole, put at [0] of the pair -- as 3536 puts jedi_task_id_list's element.
    (pairs,) = [one for one in parameters if one.owner.endswith("take_ordered") and one.parameter == "pairs"]
    (out,) = [one for one in pairs.sources if one.made_empty]
    (put,) = [one for one in out.changes if one.at == f"pkg/store.py:{_kw_at(KS_STORE, 'out.append(')}"]
    assert [(stop.kind, stop.name, stop.paths) for stop in put.value_stops] == [("cycle", "pool[1:]", ["[0]"])]
    assert heldfrom.held_elements(out, "[*]", ["[1]", ".jobStatus"])[1] is False
    # Read back in the function, out's [*] then [0] take the pair's first whole: the stop stands for it whole.
    (first,) = [one for one in guards if one.owner.endswith("ordered") and one.name == "first"]
    assert [(stop.kind, stop.name, stop.paths) for stop in first.stops] == [("cycle", "pool[1:]", [])]
    # The keys by_id.items() gives sit at [*][0], the values at [*][1]: the key's stop is the pair's [0], and the
    # value slot holds none of it.
    (keyed,) = [one for one in parameters if one.owner.endswith("take_keyed") and one.parameter == "pairs"]
    (pairs_made,) = [one for one in keyed.sources if one.made_empty]
    (pair,) = [one for one in pairs_made.changes if one.at == f"pkg/store.py:{_kw_at(KS_STORE, 'pairs.append(')}"]
    assert [(stop.kind, stop.name, stop.paths) for stop in pair.value_stops] == [("cycle", "pool[1:]", ["[0]"])]
    placed = heldfrom._Way(kind=heldfrom._STOP, stop="cycle", name="x", stop_paths=("[*][1]['k']",))

    def stepped(stop, *steps):
        ways = [stop]
        for step in steps:
            ways = [one for way in ways for one in heldfrom._stop_stepped(way, step)]
        return [one.stop_paths for one in ways]

    assert stepped(placed, "[0]") == [("[1]['k']",)]
    assert stepped(placed, "[3]", "[1]") == [("['k']",)]
    # A place [*] is at any index, and an index place is under [*]: at [*] the stop stays in [1], at [1][x] it
    # stays in [1] with [x] left, at [*][0] it leaves [*][1]; taken whole or by an attribute it stands for the part.
    assert stepped(placed._replace(stop_paths=("[*]",)), "[1]") == [()]
    assert stepped(placed._replace(stop_paths=("[1]['x']",)), "[*]") == [("['x']",)]
    assert stepped(placed._replace(stop_paths=("[*][0]",)), "[*]", "[1]") == []
    assert stepped(placed, "[0]", "[0]") == []
    assert stepped(placed, ".status") == [()]
    assert stepped(placed._replace(stop_paths=()), "[0]") == [()]
    # Steps taken one after another cut a stop's place, and so do a put's value's steps past the element.
    assert heldfrom._then(placed, ("[0]", "[1]"))[0].stop_paths == ("['k']",)
    held = heldfrom._Way(kind="unknown", name="[]", made_empty="collection", steps=("[*]", "[1]"))
    put_stop = placed._replace(stop_paths=("[1]['k']",))
    appended = heldfrom._Change(at="pkg/store.py:1", kind="method", key="*", what="append", via=(), value=(put_stop,))
    assert [one.stop_paths for one in heldfrom._joined(held._replace(changes=(appended,)))] == [("['k']",)]


UC_TASKS = r'''
from pkg.proxy import DBProxy


class Tasks(DBProxy):
    def by_items(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_list = []
        for task_id, chunks in return_map.items():
            return_list.append((task_id, chunks))
        return return_list

    def by_values(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_list = []
        for chunks in return_map.values():
            return_list.append((0, chunks))
        return return_list

    def by_key(self, rows, task_ids):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_list = []
        for task_id in task_ids:
            return_list.append((task_id, return_map[task_id]))
        return return_list

    def handed_on(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        self.sink.keep(return_map)
        return_list = []
        for task_id, chunks in return_map.items():
            return_list.append((task_id, chunks))
        return return_list

    def by_handing(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        self.take(return_map)

    def take(self, task_map):
        for task_id, chunks in task_map.items():
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_TAKE
                    spec.jobStatus = "running"  # UC_TAKE_ARM

    def by_handing_on(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        self.sink.keep(return_map)
        self.take_kept(return_map)

    def take_kept(self, task_map):
        for task_id, chunks in task_map.items():
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_KEPT
                    spec.jobStatus = "running"  # UC_KEPT_ARM

    def merged(self, rows, i, flag):
        if flag:
            spec = rows[i]
        else:
            for spec in rows:
                break
        if spec.jobStatus == "ready":  # UC_MERGED
            spec.jobStatus = "running"  # UC_MERGED_ARM

    def nested(self, rows):
        for spec in rows[0]:
            if spec.jobStatus == "ready":  # UC_NESTED
                spec.jobStatus = "running"  # UC_NESTED_ARM

    def run(self, rows, task_ids):
        for task_id, chunks in self.by_items(rows):
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_ITEMS
                    spec.jobStatus = "running"  # UC_ITEMS_ARM
        for task_id, chunks in self.by_values(rows):
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_VALUES
                    spec.jobStatus = "running"  # UC_VALUES_ARM
        for task_id, chunks in self.by_key(rows, task_ids):
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_KEY
                    spec.jobStatus = "running"  # UC_KEY_ARM
        for task_id, chunks in self.handed_on(rows):
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_HANDED
                    spec.jobStatus = "running"  # UC_HANDED_ARM

    def by_list(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_list = []
        for task_id, chunks in return_map.items():
            return_list.append((task_id, chunks))
        self.take_list(return_list)

    def take_list(self, task_list):
        for task_id, chunks in task_list:
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_LIST
                    spec.jobStatus = "running"  # UC_LIST_ARM

    def by_list_key(self, rows, task_ids):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_list = []
        for task_id in task_ids:
            return_list.append((task_id, return_map[task_id]))
        self.take_list_key(return_list)

    def take_list_key(self, task_list):
        for task_id, chunks in task_list:
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_LIST_KEY
                    spec.jobStatus = "running"  # UC_LIST_KEY_ARM

    def by_aug(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id] += [(spec, chunk)]
        for task_id, chunks in return_map.items():
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_AUG
                    spec.jobStatus = "running"  # UC_AUG_ARM

    def by_const(self, rows):
        return_map = {}
        for task_id, spec, chunk in rows:
            return_map[task_id] = "none"
        for task_id, chunks in return_map.items():
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_CONST
                    spec.jobStatus = "running"  # UC_CONST_ARM

    def by_update(self, rows, more):
        return_map = {}
        for task_id, spec, chunk in rows:
            if task_id not in return_map:
                return_map[task_id] = []
            return_map[task_id].append((spec, chunk))
        return_map.update(more)
        for task_id, chunks in return_map.items():
            for spec, chunk in chunks:
                if spec.jobStatus == "ready":  # UC_UPDATE
                    spec.jobStatus = "running"  # UC_UPDATE_ARM

    def merged_map(self, rows, task_id, flag):
        return_map = {}
        for one_id, spec, chunk in rows:
            if one_id not in return_map:
                return_map[one_id] = []
            return_map[one_id].append((spec, chunk))
        if flag:
            for one_id, chunks in return_map.items():
                break
        else:
            chunks = return_map[task_id]
        for spec, chunk in chunks:
            if spec.jobStatus == "ready":  # UC_MERGED_MAP
                spec.jobStatus = "running"  # UC_MERGED_MAP_ARM
'''


def _uc_read(tmp_path):
    """guard_froms and parameter_froms over UC_TASKS, a junction at each arm of ``run``."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import Anchor, Branch, JunctionNode, SourceModule
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import PROXY, SPEC

    files = {"pkg/spec.py": SPEC, "pkg/proxy.py": PROXY, "pkg/tasks.py": UC_TASKS}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    junctions = [
        JunctionNode(
            name=f"m:uc:{marker}",
            map_id=MAP_ID,
            derived_from=VERSION,
            subject="JobSpec.jobStatus",
            owner=f"pkg/tasks.py::Tasks.{function}",
            anchor=Anchor(package="pkg", file="pkg/tasks.py", line_start=_kw_at(UC_TASKS, f"# {marker}_ARM")),
            branches=[Branch(outcome="'running'", line=_kw_at(UC_TASKS, f"# {marker}_ARM"))],
        )
        for marker, function in (
            ("UC_ITEMS", "run"),
            ("UC_VALUES", "run"),
            ("UC_KEY", "run"),
            ("UC_HANDED", "run"),
            ("UC_TAKE", "take"),
            ("UC_KEPT", "take_kept"),
            ("UC_MERGED", "merged"),
            ("UC_NESTED", "nested"),
            ("UC_LIST", "take_list"),
            ("UC_LIST_KEY", "take_list_key"),
            ("UC_AUG", "by_aug"),
            ("UC_CONST", "by_const"),
            ("UC_UPDATE", "by_update"),
            ("UC_MERGED_MAP", "merged_map"),
        )
    ]
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()))
        guards, parameters, *_rest = heldfrom.guard_froms(junctions, [], {m.rel_path: m.tree for m in modules}, calls, record)
    return guards, parameters


def test_a_mapping_read_by_iterating_it_says_so_and_one_read_by_a_key_does_not(tmp_path):
    """UC: getTasksToBeProcessed_JEDI fills ``return_map = {}`` (3296) by ``return_map[jediTaskID] = []`` (3487) and
    ``return_map[jediTaskID].append(...)`` (3491), and reads it through ``return_map.items()`` (3535): the iteration
    reads only the lists put, which the element ways beside the map say.  The map stays a way with the places of its
    puts, and says it was iterated; a read by a key (``m[k]``, a key maybe never put) does not.  The step past a
    parameter says it too: take's ``task_map.items()``."""
    guards, _parameters = _uc_read(tmp_path)

    def ways(marker):
        line = _kw_at(UC_TASKS, f"# {marker}")
        (guard,) = [one for one in guards if one.test_line == line and one.name == "spec"]
        return [(one.kind, one.line, one.made_empty, one.steps, one.iterated) for one in guard.sources]

    for marker, function in (("UC_ITEMS", "by_items"), ("UC_VALUES", "by_values")):
        line = _kw_at(UC_TASKS, f"def {function}")
        assert ways(marker) == [
            ("parameter", line, "", ["[*]", "[1]"], True),
            ("unknown", line + 1, "mapping", ["[*]", "[*]", "[0]"], True),
        ], marker
    by_key = _kw_at(UC_TASKS, "def by_key")
    assert ways("UC_KEY") == [
        ("parameter", by_key, "", ["[*]", "[1]"], True),
        ("unknown", by_key + 1, "mapping", ["[*]", "[*]", "[0]"], False),
    ]
    handed = _kw_at(UC_TASKS, "def handed_on")
    assert ("unknown", handed + 1, "mapping", ["[*]", "[*]", "[0]"], True) in ways("UC_HANDED")
    # rows[i] and the loop over rows read rows' [*] alike: one way, not iterated, as a key maybe never put is not.
    assert ways("UC_MERGED") == [("parameter", _kw_at(UC_TASKS, "def merged"), "", ["[*]"], False)]
    # The loop iterates rows[0], not rows: the way's first step is the subscript.
    assert ways("UC_NESTED") == [("parameter", _kw_at(UC_TASKS, "def nested"), "", ["[0]", "[*]"], False)]


def test_held_elements_leaves_an_iterated_mapping_out_where_its_changes_reach_no_further_than_its_puts(tmp_path):
    """UC: take's ``task_map`` is the map by_handing made empty and filled, whole: its reader iterates it
    (``task_map.items()``), which reads only what was put -- held_elements with *iterated* says the map stays not and
    gives the lists put; without *iterated*, a key maybe never put keeps it.  The map handed to a call not read before
    take_kept has it keeps it either way."""
    from bamboo.codemap.models import HeldChange

    guards, parameters = _uc_read(tmp_path)

    def whole(function):
        (task_map,) = [one for one in parameters if one.owner.endswith(f"::{function}") and one.parameter == "task_map"]
        (mapping,) = [one for one in task_map.sources if one.made_empty == "mapping"]
        return mapping

    (guard,) = [one for one in guards if one.test_line == _kw_at(UC_TASKS, "# UC_TAKE") and one.name == "spec"]
    assert [(one.name, one.steps, one.iterated) for one in guard.sources] == [("task_map", ["[*]", "[*]", "[0]"], True)]
    taken = whole("take")
    values, stays = heldfrom.held_elements(taken, "[*]", iterated=True)
    assert stays is False and [(one.made_empty, one.line) for one in values] == [
        ("collection", _kw_at(UC_TASKS, "def by_handing") + 4)
    ]
    assert heldfrom.held_elements(taken, "[*]")[1] is True
    assert heldfrom.held_elements(whole("take_kept"), "[*]", iterated=True)[1] is True
    # A method other than the builtin containers' own may put what no put says: the map stays.
    foreign = HeldChange(at="pkg/tasks.py:1", kind="method", key="*", what="WeightedLists.merge")
    own = HeldChange(at="pkg/tasks.py:1", kind="method", key="*", what="setdefault")
    assert heldfrom._key_kept("mapping", "[*]", True, [*taken.changes, foreign]) is True
    assert heldfrom._key_kept("mapping", "[*]", True, [*taken.changes, own]) is False


def test_a_mapping_kept_beside_its_puts_values_says_it_adds_none_where_its_step_iterates_it(tmp_path):
    """UC2: the querier's insertNewJob user (JobGenerator 845) reads getTasksToBeProcessed_JEDI's ``return_list``
    (pin s), whose ``.append((tmpJediTaskID, tmpTaskDsList))`` (3536) puts at [1] ``return_map``'s [*] read through
    ``return_map.items()`` (3535): the build took that step, so the map is kept beside the list made at 3487 that
    carries 3491's tuple, its puts said without their values -- held_elements, for a container whole, keeps it.  The
    kept map says it adds no value of its own where the step iterates it and no change reaches past its puts:
    take_list's ``task_list``, and the maps of run's arms read through ``.items()`` / ``.values()``.  Not where a key
    may be never put (``m[k]``, on any way merged into the source), the map is handed to a call not read, or a put
    is not read (``+=``, ``update``)."""
    guards, parameters = _uc_read(tmp_path)

    def kept(marker):
        line = _kw_at(UC_TASKS, f"# {marker}")
        (guard,) = [one for one in guards if one.test_line == line and one.name == "spec"]
        return [(one.line, one.iterated, one.values_beside) for one in guard.sources if one.made_empty == "mapping"]

    def listed(function):
        (task_list,) = [one for one in parameters if one.owner.endswith(f"::{function}") and one.parameter == "task_list"]
        (whole,) = task_list.sources
        (append,) = whole.changes
        return [(one.made_empty, one.line, one.paths, one.steps, one.iterated, one.values_beside) for one in append.value]

    for marker, function in (("UC_ITEMS", "by_items"), ("UC_VALUES", "by_values")):
        assert kept(marker) == [(_kw_at(UC_TASKS, f"def {function}") + 1, True, True)], marker
    assert kept("UC_KEY") == [(_kw_at(UC_TASKS, "def by_key") + 1, False, False)]
    assert (_kw_at(UC_TASKS, "def handed_on") + 1, True, False) in kept("UC_HANDED")
    assert kept("UC_AUG") == [(_kw_at(UC_TASKS, "def by_aug") + 1, True, False)]
    assert kept("UC_UPDATE") == [(_kw_at(UC_TASKS, "def by_update") + 1, True, False)]
    # The map read by a key on one arm and iterated on the other is one way: a key maybe never put keeps it.
    assert kept("UC_MERGED_MAP") == [(_kw_at(UC_TASKS, "def merged_map") + 1, False, False)]
    # A constant put stays on the put, and is a way beside the map too.
    assert kept("UC_CONST") == [(_kw_at(UC_TASKS, "def by_const") + 1, True, True)]
    by_list = _kw_at(UC_TASKS, "def by_list(")
    assert [one for one in listed("take_list") if one[0]] == [
        ("collection", by_list + 4, ["[1]"], [], False, False),
        ("mapping", by_list + 1, ["[1]"], ["[*]"], True, True),
    ]
    by_list_key = _kw_at(UC_TASKS, "def by_list_key")
    assert [one for one in listed("take_list_key") if one[0]] == [
        ("collection", by_list_key + 4, ["[1]"], [], False, False),
        ("mapping", by_list_key + 1, ["[1]"], ["[*]"], False, False),
    ]
    (whole,) = [one for one in parameters if one.owner.endswith("::take_list")][0].sources
    (append,) = whole.changes
    (mapping,) = [one for one in append.value if one.made_empty == "mapping"]
    assert heldfrom.held_elements(mapping, "[*]", iterated=True) == ([], True)


def test_a_kept_mapping_adds_a_value_where_a_change_reaches_past_its_puts_or_no_way_is_beside_it():
    """UC2 on _joined itself: a map made empty, read past by an iterating ``[*]``, kept beside its puts' values, adds
    none only where each change is a put whose value is read or a builtin container's own method, and some way of
    those values is left beside it: a foreign method, a put not read, a step not iterating, and a put whose value sits
    only at parts the read does not take each leave it a way of a value of its own."""
    spec = heldfrom._Way(kind="parameter", name="spec", line=1)
    put = heldfrom._Change(at="pkg/t.py:3", kind="store", key="*", what="", via=(), value=(spec,))
    own = heldfrom._Change(at="pkg/t.py:4", kind="method", key="*", what="setdefault", via=(), value=(spec,))
    foreign = heldfrom._Change(at="pkg/t.py:4", kind="method", key="*", what="WeightedLists.merge", via=(), value=(spec,))
    unread = heldfrom._Change(at="pkg/t.py:5", kind="store", key="*", what="computed", via=(), value=())

    def beside(changes, iterated=True, steps=("[*]", ".jobStatus"), value=None):
        changes = tuple(one._replace(value=value) if value is not None and one.value else one for one in changes)
        way = heldfrom._Way(
            kind="unknown", name="{}", line=2, made_empty="mapping", steps=steps, changes=changes, iterated=iterated
        )
        found = heldfrom._joined(way)
        (kept,) = [one for one in found if one.made_empty]
        return kept.values_beside, [one.name for one in found if not one.made_empty]

    assert beside((put,)) == (True, ["spec"])
    assert beside((put, own)) == (True, ["spec", "spec"])
    assert beside((put, foreign)) == (False, ["spec", "spec"])
    assert beside((put, unread)) == (False, ["spec"])
    assert beside((put,), iterated=False) == (False, ["spec"])
    # The value sits only at [0] of what was put; the read takes [1]: no way is beside the map.
    at_first = (spec._replace(paths=("[0]",)),)
    assert beside((put,), steps=("[*]", "[1]"), value=at_first) == (False, [])


HRA_RESET = r'''
from typing import Any

from pkg.spec import JobSpec


class JobStandaloneModule:
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def resetDefinedJob(self, pandaID: int) -> JobSpec | None:
        comment = " /* DBProxy.resetDefinedJob */"
        sql1 = "UPDATE ATLAS_PANDA.jobsActive4 SET "
        sql1 += "jobStatus=:newJobStatus,"
        sql1 += "modificationTime=CURRENT_DATE"
        sql1 += " WHERE PandaID=:PandaID AND jobStatus IN (:oldJobStatus1,:oldJobStatus2,:oldJobStatus3) "
        sql2 = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 "
        sql2 += "WHERE PandaID=:PandaID"
        try:
            # begin transaction
            self.conn.begin()
            # update
            varMap: dict[str, Any] = {}
            varMap[":PandaID"] = pandaID
            varMap[":newJobStatus"] = "defined"  # HRA_ARM
            varMap[":oldJobStatus1"] = "assigned"
            varMap[":oldJobStatus2"] = "defined"
            varMap[":oldJobStatus3"] = "pending"
            self.cur.execute(sql1 + comment, varMap)
            retU = self.cur.rowcount
            # not found
            job = None
            if retU == 0:
                pass
            else:
                # select
                varMap = {}
                varMap[":PandaID"] = pandaID
                self.cur.execute(sql2 + comment, varMap)  # HRA_SELECT
                res = self.cur.fetchone()
                # not found
                if res is None:
                    raise RuntimeError("Not found for SELECT")
                # instantiate Job
                job = JobSpec()
                job.pack(res)  # HRA_PACK
                # HRA_BETWEEN
            # record status change in the same transaction as the update
            if job is not None:
                self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HRA_REC
            # commit
            if not self._commit():
                raise RuntimeError("Commit error")
            return job
        except Exception:
            # roll back
            self._rollback()
            return None
'''


HRA_AFTER = r'''
from pkg.spec import JobSpec


class JobStandaloneModule:
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def killConsumer(self, pandaID):
        comment = " /* DBProxy.killConsumer */"
        sqlS = "SELECT PandaID,jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID "
        sqlU = "UPDATE ATLAS_PANDA.jobsActive4 SET modificationTime=:modificationTime WHERE PandaID=:PandaID "
        varMap = {}
        varMap[":PandaID"] = pandaID
        self.cur.execute(sqlS + comment, varMap)
        res = self.cur.fetchall()
        if len(res) == 0:
            return
        dJob = JobSpec()
        dJob.pack(res[0])  # HRB_PACK
        dJob.jobStatus = "cancelled"
        # HRB_BETWEEN
        self.record_job_status_change(dJob.PandaID, dJob.jobStatus, jobInfo=dJob)  # HRB_REC
        varMap = {}
        varMap[":PandaID"] = pandaID
        varMap[":modificationTime"] = "now"  # HRB_ARM
        self.cur.execute(sqlU + comment, varMap)
'''


def test_a_recorder_keyed_by_an_object_packed_from_a_select_of_the_arms_key_records_the_arms_row(tmp_path):
    """HR-a (P1): resetDefinedJob (pin s 388) sets the row's jobStatus at 405 by ``WHERE PandaID=:PandaID`` with
    ``pandaID``, reads the row back by the same bind (421), packs it into ``job`` (428) and records
    ``job.PandaID`` (452).  ``job`` is also ``None`` (413) where the update took no row, so the alias was "bound
    otherwise" and the row 'can'; the pack ties ``job.PandaID`` to ``pandaID``, neither bound again before the
    recorder, so the row is the arm's, with the tie said.  Not where ``job`` or ``pandaID`` is bound again between
    the pack and the recorder."""
    from bamboo.codemap.models import HISTORY_ROW_CAN, HISTORY_ROW_SAME
    from tests.test_codemap_runs import SPEC, _branch, _build, _line

    module = "pkg/reset.py"
    arms = [("reset", "JobStandaloneModule.resetDefinedJob", "HRA_ARM", "JobSpec.jobStatus")]

    def pair(name, text):
        fragment = _build(tmp_path / name, arms, spec=SPEC, reset=text)
        (found,) = [one for one in _branch(fragment, "HRA_ARM").history or [] if one.call == _line(text, "HRA_REC")]
        return found

    found = pair("whole", HRA_RESET)
    assert (found.level, found.row, found.same_why, found.object) == (0, HISTORY_ROW_SAME, "", "pandaID")
    assert [one.model_dump() for one in found.row_ties] == [
        {
            "pack": f"{module}:{_line(HRA_RESET, 'HRA_PACK')}",
            "field": "job.PandaID",
            "name": "pandaID",
            "selects": [f"{module}:{_line(HRA_RESET, 'HRA_SELECT')}"],
        }
    ]
    # job bound again after the pack: the recorder's job is another object, whose key no tie holds.
    found = pair("job", HRA_RESET.replace("# HRA_BETWEEN", "job = self.other_job()"))
    assert (found.row, found.row_ties) == ("another: job@33.PandaID", [])
    # job bound again on some ways after the pack: the recorder's job may be another object.
    text = HRA_RESET.replace("# HRA_BETWEEN", "if retU > 1:\n                    job = self.other_job()")
    found = pair("some", text)
    pack = f"{module}::JobStandaloneModule.resetDefinedJob:{_line(text, 'HRA_PACK')}"
    assert (found.row, found.same_why, found.row_ties) == (
        HISTORY_ROW_CAN,
        f"job.PandaID or pandaID bound again after {pack}",
        [],
    )
    # A plain alias with two bindings beside a pack's tie: the one-binding rule, as before.
    text = HRA_RESET.replace(
        """            if job is not None:
                self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HRA_REC""",
        """            if job is not None:
                spec = job
            else:
                spec = JobSpec()
            self.record_job_status_change(spec.PandaID, spec.jobStatus, jobInfo=spec)  # HRA_REC""",
    )
    found = pair("plain", text)
    assert (found.row, found.same_why, found.row_ties) == (HISTORY_ROW_CAN, "alias spec.PandaID bound otherwise", [])
    # pandaID bound again before the recorder: job.PandaID holds the arm's key no more.
    found = pair("key", HRA_RESET.replace("# HRA_BETWEEN", "pandaID = None"))
    assert (found.row, found.same_why, found.row_ties) == (HISTORY_ROW_CAN, "pandaID bound again between", [])
    # killEventServiceConsumers' shape (pin s 788 / 827 / 838): the select and the pack come before the recorder,
    # the arm's write after it -- the tie holds as well.
    after = [("after", "JobStandaloneModule.killConsumer", "HRB_ARM", "JobSpec.modificationTime")]

    def later(name, text):
        fragment = _build(tmp_path / name, after, spec=SPEC, after=text)
        (found,) = [one for one in _branch(fragment, "HRB_ARM").history or [] if one.call == _line(text, "HRB_REC")]
        return found

    found = later("after", HRA_AFTER)
    assert (found.row, found.same_why) == (HISTORY_ROW_SAME, "")
    assert [(one.field, one.name) for one in found.row_ties] == [("dJob.PandaID", "pandaID")]
    # pandaID bound again on some ways between the pack and the recorder, outside the arm and the recorder.
    text = HRA_AFTER.replace("# HRB_BETWEEN", "if not res:\n            pandaID = None")
    found = later("after_some", text)
    pack = f"pkg/after.py::JobStandaloneModule.killConsumer:{_line(text, 'HRB_PACK')}"
    assert (found.row, found.same_why, found.row_ties) == (
        HISTORY_ROW_CAN,
        f"dJob.PandaID or pandaID bound again after {pack}",
        [],
    )
    # pandaID bound again between the pack and the recorder: the arm's key is another value, its row not dJob's.
    found = later("after_key", HRA_AFTER.replace("# HRB_BETWEEN", "pandaID = None"))
    assert (found.row, found.row_ties) == ("another: dJob.PandaID", [])


HRC_FLOW = r'''
from pkg.spec import JobSpec


class OtherProxy:
    def archiveJob(self, job: JobSpec, downID):
        return job


class Proxy:
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def archiveJob(self, job: JobSpec, downID):
        self.record_job_status_change(job.PandaID, "before")  # HRC_BEFORE
        sql = "INSERT INTO ATLAS_PANDA.jobsActive4 (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute(sql, varMap)  # HRC_FLUSH
        self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HRC_REC
        self.record_job_status_change(downID, "closed")  # HRC_DOWN


class Buffer:
    def __init__(self, proxy: Proxy):
        self.proxy = proxy

    def updateJobs(self, jobs, downID):
        for job in jobs:
            self.proxy.archiveJob(job, downID)  # HRC_CALL


class Plugin:
    def __init__(self, buffer: Buffer):
        self.buffer = buffer

    def run(self, job: JobSpec, downID):
        job.jobStatus = "failed"  # HRC_ARM
        self.buffer.updateJobs([job], downID)  # HRC_HAND
'''


def test_a_kept_write_at_a_flush_says_the_recorders_after_the_flushed_statement(tmp_path):
    """HR-c (1), P162: setupper_atlas_plugin's ``job.jobStatus = "failed"`` (557, pin s) is persisted where
    TaskBuffer.updateJobs hands the job to ``proxy.archiveJob`` (663), a flush; archiveJob records the job's row after
    its INSERT (1850) and a downstream job's (1392).  The kept write at the flush says each call after the flushed
    statement that leads to a history row, read as a branch's pair there: the job's own recorder the arm's row, the
    downstream one another's, the one before the flush not at all.  A record writing no history column, or a write
    at no flush, has none."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        HISTORY_ROW_SAME,
        KeptHop,
        KeptWrite,
        KeyFrom,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import keptrecorders, runs
    from bamboo.codemap.panda import objects as panda_objects
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import ENTITIES, SPEC, _line

    files = {"pkg/spec.py": SPEC, "pkg/flow.py": HRC_FLOW}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    flow_file = "pkg/flow.py"

    def at(marker):
        return _line(HRC_FLOW, marker)

    def kept(writes, statement):
        return KeyFrom(
            owner=f"{flow_file}::run",
            file=flow_file,
            term="PandaID=job.PandaID",
            statement=at("HRC_HAND"),
            writes=writes,
            unread="handed to a call",
            kept_hops=[
                KeptHop(
                    way="handed",
                    via=[f"{flow_file}:{at('HRC_HAND')}"],
                    owner=f"{flow_file}::updateJobs",
                    held=["jobs[*]"],
                    persisted=[KeptWrite(statement=statement, object="job")],
                )
            ],
        )

    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID,
            derived_from=VERSION,
            entities=[one.model_copy() for one in ENTITIES],
            reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()),
        )
        panda_objects.attach(fragment, modules, calls)
        reader = runs.start(fragment, modules, calls)
        runs.attach(fragment, modules, calls, reader=reader)
        fragment.key_froms = [
            kept({"JobSpec.jobStatus": [at("HRC_ARM")]}, at("HRC_CALL")),
            kept({"JobSpec.computingSite": [at("HRC_ARM")]}, at("HRC_CALL")),
            kept({"JobSpec.jobStatus": [at("HRC_ARM")]}, at("HRC_CALL") - 1),
            KeyFrom(
                owner=f"{flow_file}::updateJobs",
                file=flow_file,
                term="PandaID=job.PandaID",
                statement=at("HRC_CALL"),
                object="job",
                flushed_in=f"{flow_file}::archiveJob",
                flushed_lines=[at("HRC_FLUSH")],
            ),
            KeyFrom(
                owner=f"{flow_file}::archiveJob",
                file=flow_file,
                term="PandaID=:PandaID",
                statement=at("HRC_FLUSH"),
                object="job",
            ),
        ]
        assert keptrecorders.attach(fragment, reader) == 1
    status, other, elsewhere = (record.kept_hops[0].persisted[0] for record in fragment.key_froms[:3])
    assert [(pair.level, pair.point, pair.call, pair.row.split(":")[0], pair.taken) for pair in status.recorders] == [
        (0, at("HRC_FLUSH"), at("HRC_REC"), HISTORY_ROW_SAME, True),
        (0, at("HRC_FLUSH"), at("HRC_DOWN"), "another", True),
    ]
    assert other.recorders == [] and elsewhere.recorders == []


HRE_FLOW = r'''
from pkg.spec import JobSpec


class Proxy:
    def record_job_status_change(self, pandaID, jobStatus, jobInfo=None):
        sql = "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"
        self.cur.execute(sql, {":PandaID": pandaID, ":jobStatus": jobStatus})

    def updateJob(self, job: JobSpec):
        sql_last = "SELECT jobStatus FROM ATLAS_PANDA.jobsActive4 WHERE PandaID=:PandaID"
        self.cur.execute(sql_last, {":PandaID": job.PandaID})
        res_last = self.cur.fetchall()
        last_jobstatus = None
        for (js,) in res_last:
            last_jobstatus = js
            break
        updatedFlag = False
        sql = "UPDATE ATLAS_PANDA.jobsActive4 SET jobStatus=:jobStatus WHERE PandaID=:PandaID"
        varMap = {":PandaID": job.PandaID, ":jobStatus": job.jobStatus}
        self.cur.execute(sql, varMap)  # HRE_FLUSH
        n = self.cur.rowcount
        if n == 0:
            pass
        else:
            updatedFlag = True
        # HRE_BEFORE
        status_changed = updatedFlag and job.jobStatus != last_jobstatus
        # HRE_BETWEEN
        if status_changed:  # HRE_TEST
            self.record_job_status_change(job.PandaID, job.jobStatus, jobInfo=job)  # HRE_REC


class Buffer:
    def __init__(self, proxy: Proxy):
        self.proxy = proxy

    def updateJobs(self, jobs):
        for job in jobs:
            self.proxy.updateJob(job)  # HRE_CALL


class Plugin:
    def __init__(self, buffer: Buffer):
        self.buffer = buffer

    def run(self, job: JobSpec):
        job.jobStatus = "failed"
        self.buffer.updateJobs([job])  # HRE_HAND
'''


def _hre_recorder(tmp_path, text, own="job"):
    """The recorder HRE_FLOW's kept write at updateJobs' flush gets (keptrecorders over runs' pairs), the flushed
    function's own record naming the object *own*."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import (
        KeptHop,
        KeptWrite,
        KeyFrom,
        MapFragment,
        SourceModule,
    )
    from bamboo.codemap.panda import keptrecorders, runs
    from bamboo.codemap.panda import objects as panda_objects
    from bamboo.codemap.panda.plugin import _DatabaseLeaves
    from tests.test_codemap_runs import ENTITIES, SPEC, _line

    files = {"pkg/spec.py": SPEC, "pkg/flow.py": text}
    modules = []
    for rel, body in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        _source, tree = calls_mod.parsed(path)
        modules.append(SourceModule(package="pkg", rel_path=rel, tree=tree, source=body, blob_sha=blob_sha(body)))
    (tmp_path / "pkg" / "__init__.py").write_text("")
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    flow_file = "pkg/flow.py"
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID,
            derived_from=VERSION,
            entities=[one.model_copy() for one in ENTITIES],
            reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves()),
        )
        panda_objects.attach(fragment, modules, calls)
        reader = runs.start(fragment, modules, calls)
        runs.attach(fragment, modules, calls, reader=reader)
        write = KeptWrite(statement=_line(text, "HRE_CALL"), object="job")
        fragment.key_froms = [
            KeyFrom(
                owner=f"{flow_file}::run",
                file=flow_file,
                term="PandaID=job.PandaID",
                statement=_line(text, "HRE_HAND"),
                writes={"JobSpec.jobStatus": [_line(text, "HRE_HAND") - 1]},
                unread="handed to a call",
                kept_hops=[KeptHop(way="handed", owner=f"{flow_file}::updateJobs", held=["jobs[*]"], persisted=[write])],
            ),
            KeyFrom(
                owner=f"{flow_file}::updateJobs",
                file=flow_file,
                term="PandaID=job.PandaID",
                statement=_line(text, "HRE_CALL"),
                object="job",
                flushed_in=f"{flow_file}::updateJob",
                flushed_lines=[_line(text, "HRE_FLUSH")],
            ),
            KeyFrom(
                owner=f"{flow_file}::updateJob",
                file=flow_file,
                term="PandaID=:PandaID",
                statement=_line(text, "HRE_FLUSH"),
                object=own,
            ),
        ]
        keptrecorders.attach(fragment, reader)
    (found,) = [pair for pair in fragment.key_froms[0].kept_hops[0].persisted[0].recorders if pair.call == _line(text, "HRE_REC")]
    return found


def test_a_flushed_write_s_recorder_under_a_flag_holding_its_change_test_is_taken_where_the_value_changed(tmp_path):
    """HR-e (P90 ask 1): updateJob (pin s) flushes the job at 539, sets ``updatedFlag = True`` on the side of ``if n ==
    0:`` that changed a row, and records at 713 under ``if status_changed:`` with ``status_changed = updatedFlag and
    job.jobStatus != last_jobstatus`` (711).  The kept write's recorder is taken where the value changed: the flag
    read as its value, ``job.jobStatus`` the flushed object's attribute, the arm's value.  Not where a name the flag
    reads is bound again before the test, the flag has a second binding, the attribute is written after the flush,
    or the flushed function's record names another object."""
    from tests.test_codemap_runs import _line

    found = _hre_recorder(tmp_path / "whole", HRE_FLOW)
    test = _line(HRE_FLOW, "HRE_TEST")
    assert (found.row, found.taken_if_changed) == ("same", True)
    assert f"pkg/flow.py:{test} status_changed is True" in found.taken_tests
    for name, text, own in (
        ("between", HRE_FLOW.replace("# HRE_BETWEEN", "updatedFlag = True"), "job"),
        ("twice", HRE_FLOW.replace("# HRE_BEFORE", "status_changed = False"), "job"),
        ("written", HRE_FLOW.replace("# HRE_BEFORE", 'job.jobStatus = "closed"'), "job"),
        ("other", HRE_FLOW, "other"),
    ):
        assert _hre_recorder(tmp_path / name, text, own).taken_if_changed is False, name


HRF_RETRY = r'''
class TaskModule:
    def record_task_status_change(self, jediTaskID):
        sql = "INSERT INTO ATLAS_PANDA.TASKS_STATUSLOG (jediTaskID,status) VALUES (:jediTaskID,:status)"
        self.cur.execute(sql, {":jediTaskID": jediTaskID, ":status": "x"})

    def retry(self, jediTaskID, commStr, childID):
        sqlTK = "SELECT status,oldStatus FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID FOR UPDATE"
        self.cur.execute(sqlTK, {":jediTaskID": jediTaskID})
        resTK = self.cur.fetchone()
        taskStatus, taskOldStatus = resTK
        newTaskStatus = self.done_status(commStr)  # HRF_ARM
        varMap = {}
        varMap[":jediTaskID"] = jediTaskID
        varMap[":status"] = newTaskStatus
        if newTaskStatus != taskOldStatus and newTaskStatus != "exhausted":
            sqlUTN = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sqlUTN, varMap)
            self.record_task_status_change(jediTaskID)  # HRF_H1
        else:
            sqlUTB = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sqlUTB, varMap)
            if newTaskStatus == "exhausted" or newTaskStatus != taskStatus:  # HRF_T2
                self.record_task_status_change(jediTaskID)  # HRF_H2

    def done_status(self, commStr):
        return commStr
'''


def test_two_history_calls_of_an_arm_cover_every_statement_its_value_lands_in_together(tmp_path):
    """HR-f (P90 ask 3): retryTask_JEDI (pin s) lands 5349's value in 5368 (``if newTaskStatus != taskOldStatus and
    newTaskStatus != "exhausted":``) or in 5385 (its ``else``); 5377 records after the first, 5391 after the second
    under ``newTaskStatus == "exhausted" or newTaskStatus != taskStatus``, which holds where the value changed.  Neither
    is taken_if_changed; each is with the other, taking the other's tests too.  Not where the other side records
    nothing, its test is not decided, it records another row or another subject's history, or a third landed statement
    records nothing; nor for a call taken anyway (one before the landed statements)."""
    from tests.test_codemap_runs import _branch, _build, _line

    arms = [("retry", "TaskModule.retry", "HRF_ARM", "JediTaskSpec.status")]

    def pairs(name, text):
        fragment = _build(tmp_path / name, arms, outcomes={"HRF_ARM": "runtime(self.done_status(commStr))"}, retry=text)
        return {one.call: one for one in _branch(fragment, "HRF_ARM").history or [] if one.level == 0}

    found = pairs("whole", HRF_RETRY)
    h1, h2, t2 = (_line(HRF_RETRY, marker) for marker in ("HRF_H1", "HRF_H2", "HRF_T2"))
    assert (found[h1].taken_if_changed, found[h1].taken_if_changed_with) == (False, [h2])
    assert (found[h2].taken_if_changed, found[h2].taken_if_changed_with) == (False, [h1])
    spelled = f"pkg/retry.py:{t2} newTaskStatus == 'exhausted' or newTaskStatus != taskStatus is True"
    assert spelled in found[h1].taken_tests and spelled in found[h2].taken_tests
    recorder = "record_task_status_change(jediTaskID)  # HRF_H2"
    third = (
        '        elif commStr == "x":\n'
        '            sqlUTX = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"\n'
        "            self.cur.execute(sqlUTX, varMap)\n"
    )
    job_recorder = (
        "    def record_job_status_change(self, PandaID):\n"
        '        sql = "INSERT INTO ATLAS_PANDA.JOBS_STATUSLOG (PandaID,jobStatus) VALUES (:PandaID,:jobStatus)"\n'
        '        self.cur.execute(sql, {":PandaID": PandaID, ":jobStatus": "x"})\n\n'
    )
    for name, text in (
        ("nothing", HRF_RETRY.replace("self." + recorder, "pass  # HRF_H2")),
        ("open", HRF_RETRY.replace('"exhausted" or newTaskStatus != taskStatus:', "commStr:")),
        ("another", HRF_RETRY.replace(recorder, recorder.replace("(jediTaskID)", "(childID)"))),
        ("third", HRF_RETRY.replace("        else:\n            sqlUTB", third + "        else:\n            sqlUTB")),
        (
            "subject",
            HRF_RETRY.replace("    def done_status", job_recorder + "    def done_status").replace(
                recorder, recorder.replace("task_status", "job_status")
            ),
        ),
    ):
        assert all(not one.taken_if_changed_with for one in pairs(name, text).values()), name
    h0 = _line(HRF_RETRY, "HRF_ARM") + 1
    early = pairs("early", HRF_RETRY.replace("  # HRF_ARM\n", "  # HRF_ARM\n        self." + recorder.partition("  #")[0] + "\n"))
    assert early[h0].taken_if_changed
    assert {call: one.taken_if_changed_with for call, one in early.items()} == {
        h0: [],
        h1 + 1: [h2 + 1],
        h2 + 1: [h1 + 1],
    }
