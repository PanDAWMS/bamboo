"""Map lane 2's parts: loop cuts a flag carries (the querier's ask A)."""

from __future__ import annotations

import ast

from bamboo.codemap.panda import flow
from bamboo.codemap.panda.recognizers import loopcut
from bamboo.codemap.pathcond import attach_parents
from tests.test_codemap import MAP_ID, VERSION, _module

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
