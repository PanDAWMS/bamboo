"""The prints that tell whether a guard's constant was set in a turn: ``GuardFrom.at_prints``
(``codemap.panda.mustprints.attach_at_prints``), on ContentsFeeder.feed_contents_to_tasks' shape."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import trace
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import Anchor, FunctionPrintsNode, GuardFrom, SourceModule
from bamboo.codemap.panda import mustprints

PACKAGE = "pandajedi"
FILE = "pandajedi/jediorder/ContentsFeeder.py"
TEXT = textwrap.dedent(
    """\
    import logging

    logger = logging.getLogger("x")


    class ContentsFeederThread:
        def feed_contents_to_tasks(self, task_ds_list):
            for jediTaskID, dsList in task_ds_list:  # TASKS
                taskBroken = False  # RESET
                taskSpec = self.get(jediTaskID)
                if taskSpec is None:
                    logger.debug("failed to get taskSpec")  # NOTASK
                    continue
                for datasetSpec in dsList:  # DATASETS
                    logger.debug("start loop")  # START
                    try:
                        tmpMetadata = self.meta(datasetSpec)
                    except Exception as e:
                        logger.error("failed to get metadata")  # METAFAIL
                        if self.fatal(e):
                            taskBroken = True  # BROKEN_META
                    else:
                        retDB = self.insert(datasetSpec, tmpMetadata)
                        if retDB is False:
                            taskBroken = True  # BROKEN_INSERT
                            break  # BREAK
                        elif retDB is None:
                            logger.debug("escape since task or dataset is locked")  # LOCKED
                            break
                    logger.debug("end loop")  # END_LOOP
                if taskBroken:  # TEST
                    taskSpec.status = "tobroken"
                logger.debug("done")  # DONE
    """
)
LINES = {
    line.rpartition("# ")[2]: number for number, line in enumerate(TEXT.splitlines(), 1) if "  # " in line
}


def _read(tmp_path: Path) -> GuardFrom:
    path = tmp_path / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEXT)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package=PACKAGE, rel_path=FILE, tree=parsed[1], source=TEXT, blob_sha=blob_sha(TEXT))]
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
            anchor=Anchor(package=PACKAGE, file=FILE, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({PACKAGE: tmp_path / PACKAGE}, [FILE])
    ]
    guard = GuardFrom(
        owner=f"{FILE}::feed_contents_to_tasks",
        test_line=LINES["TEST"],
        test="taskBroken",
        name="taskBroken",
        at_conditions={f"{FILE}:{LINES[marker]}": [] for marker in ("RESET", "BROKEN_META", "BROKEN_INSERT")},
    )
    assert mustprints.attach_at_prints([guard], prints, modules) == 3
    return guard


def _said(guard: GuardFrom, marker: str) -> dict[str, dict[str, list[str]]]:
    named = {number: name for name, number in LINES.items()}
    return {
        named.get(one.turn, "call"): {
            field: [named.get(line, str(line)) for line in getattr(one, field)]
            for field in ("before", "after", "exits", "skips")
        }
        for one in guard.at_prints[f"{FILE}:{LINES[marker]}"]
    }


def test_a_guard_s_constant_place_has_the_prints_of_each_turn_it_is_read_in(tmp_path: Path) -> None:
    """``taskBroken = True`` after a failed insert (657): in the dataset's turn, 'start loop' before it, the break
    leaving the turn, and the prints that cannot print in a turn it ran in -- the except's, the locked escape's, 'end
    loop'; in the task's turn, which sets the flag False first, 'done' after it, and the task-less continue's print and
    the locked escape's (both end the dataset loop as it does) cannot print beside it.  Set in an ``except`` (308), a
    run that set it entered that handler: 'end loop' and 'done' follow it.  'start loop' always prints before either:
    never a skip.  The reset at the turn's top (148) has the turn's continue as its exit."""
    guard = _read(tmp_path)
    assert _said(guard, "BROKEN_INSERT") == {
        "DATASETS": {"before": ["START"], "after": [], "exits": ["BREAK"], "skips": ["METAFAIL", "LOCKED", "END_LOOP"]},
        "TASKS": {"before": ["START"], "after": ["DONE"], "exits": [], "skips": ["NOTASK", "LOCKED"]},
    }
    assert _said(guard, "BROKEN_META") == {
        "DATASETS": {"before": ["START", "METAFAIL"], "after": ["END_LOOP"], "exits": [], "skips": ["LOCKED"]},
        "TASKS": {"before": ["START", "METAFAIL"], "after": ["END_LOOP", "DONE"], "exits": [], "skips": ["NOTASK"]},
    }
    continued = str(LINES["NOTASK"] + 1)
    assert _said(guard, "RESET") == {
        "TASKS": {"before": [], "after": [], "exits": [continued], "skips": []},
        "call": {"before": [], "after": [], "exits": [], "skips": []},
    }


LOOP_TEXT = textwrap.dedent(
    """\
    import logging

    logger = logging.getLogger("x")


    class ContentsFeederThread:
        def feed_contents_to_tasks(self, dsList):
            for datasetSpec in dsList:  # LOOP
                logger.debug("start loop")  # START
                if datasetSpec.datasetName is None:
                    logger.error("skip a dataset that has no name")  # SKIP
                    continue  # CONT
                logger.debug("get metadata")  # META
                try:
                    tmpMetadata = self.meta(datasetSpec)
                except Exception:
                    logger.error("failed to get metadata")  # FAILED
                    raise  # RAISE
                with self.lock:
                    logger.debug("locked")  # LOCKED
                for attempt in range(3):  # RETRY
                    logger.debug("try")  # TRY
                try:
                    self.insert(datasetSpec, tmpMetadata)
                finally:
                    logger.debug("inserted")  # FINALLY
                if tmpMetadata is None:
                    logger.debug("escape")  # ESCAPE
                    break  # BREAK
                logger.debug("end loop")  # END
            else:
                logger.debug("all done")  # ELSE
    """
)
LOOP_LINES = {
    line.rpartition("# ")[2]: number for number, line in enumerate(LOOP_TEXT.splitlines(), 1) if "  # " in line
}


def test_a_loop_s_prints_say_which_a_turn_prints_once_every_turn_or_unless_it_leaves_early(tmp_path: Path) -> None:
    """The dataset loop of ContentsFeeder.feed_contents_to_tasks' shape (pin d 241-690): 'start loop' every turn;
    'end loop', 'get metadata', the ``with``'s and the ``finally``'s prints unless the turn leaves early, each with the
    jumps skipping it -- the continue, the re-raise, the break; the prints under a test or in a handler neither.  The
    retry loop's print is its own loop's, and the ``else``'s print no turn's."""
    path = tmp_path / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(LOOP_TEXT)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [
        SourceModule(package=PACKAGE, rel_path=FILE, tree=parsed[1], source=LOOP_TEXT, blob_sha=blob_sha(LOOP_TEXT))
    ]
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
        for found in trace.function_prints({PACKAGE: tmp_path / PACKAGE}, [FILE])
    ]
    assert mustprints.attach_loop_prints(prints, modules) == 2
    named = {number: name for name, number in LOOP_LINES.items()}
    ((node,),) = [[one for one in prints if one.loops]]
    said = {
        named[loop.line]: {
            "once": [named[line] for line in loop.once],
            "every": [named[line] for line in loop.every],
            "unless_early": [named[line] for line in loop.unless_early],
            "skipped_by": {named[one.line]: [named[jump] for jump in one.jumps] for one in loop.skipped_by},
        }
        for loop in node.loops
    }
    assert said == {
        "LOOP": {
            "once": ["START", "SKIP", "META", "FAILED", "LOCKED", "FINALLY", "ESCAPE", "END"],
            "every": ["START"],
            "unless_early": ["META", "LOCKED", "FINALLY", "END"],
            "skipped_by": {
                "SKIP": ["RAISE", "BREAK"],
                "META": ["CONT"],
                "FAILED": ["CONT", "BREAK"],
                "LOCKED": ["CONT", "RAISE"],
                "FINALLY": ["CONT", "RAISE"],
                "ESCAPE": ["CONT", "RAISE"],
                "END": ["CONT", "RAISE", "BREAK"],
            },
        },
        "RETRY": {"once": ["TRY"], "every": ["TRY"], "unless_early": [], "skipped_by": {}},
    }


#: JobGeneratorThread.runImpl as pin s writes it, cut to one input's turn of the brokerage (607-614, 628-632,
#: 679-712): the brokerage's failure prints 'brokerage failed ...' (700) and sets ``goForward = False`` (705), as the
#: jumbo branch (696) does without the print; ``if goForward:`` (712) reads it.
PB_FILE = "pandajedi/jediorder/JobGenerator.py"
PB_TEXT = textwrap.dedent(
    """\
    import logging

    logger = logging.getLogger("x")


    class JobGeneratorThread:
        def runImpl(self, taskInputList, jobBroker, cloudName, taskParamMap, Interaction):
            for tmpJediTaskID, inputList in taskInputList:
                nBrokergeFailed = 0
                nSubmitSucceeded = 0
                for idxInputList, tmpInputItem in enumerate(inputList):  # TURN
                    taskSpec, cloudName, inputChunk = tmpInputItem
                    goForward = True  # RESET
                    # run brokerage
                    if goForward:
                        logger.debug("run brokerage")  # RUN
                        try:
                            tmpStat, inputChunk = jobBroker.doBrokerage(taskSpec, cloudName, inputChunk, taskParamMap)
                        except Exception as e:
                            logger.error(f"brokerage crashed with {type(e).__name__}:{e}")  # CRASHED
                            tmpStat = Interaction.SC_FAILED
                        if tmpStat != Interaction.SC_SUCCEEDED:
                            nBrokergeFailed += 1
                            if inputChunk is not None and inputChunk.hasCandidatesForJumbo():
                                pendingJumbo = True
                            else:
                                tmpErrStr = f"brokerage failed for {nBrokergeFailed} input datasets when trying {len(inputList)} datasets."
                                logger.error(f"{tmpErrStr} {taskSpec.get_original_error_dialog()}")  # FAILED
                                if nSubmitSucceeded == 0:
                                    taskSpec.setOnHold()
                                    noFrozenTime = tmpStat == Interaction.SC_WAITING
                                taskSpec.setErrDiag(tmpErrStr, True)
                            goForward = False  # STOP
                        else:
                            logger.debug("brokerage succeeded")  # SUCCEEDED
                    # run splitter
                    if goForward:  # TEST
                        logger.debug("run splitter")  # SPLIT
    """
)
PB_LINES = {
    line.rpartition("# ")[2]: number for number, line in enumerate(PB_TEXT.splitlines(), 1) if "  # " in line
}


def _pb_read(text: str, tmp_path: Path) -> GuardFrom:
    lines = {line.rpartition("# ")[2]: number for number, line in enumerate(text.splitlines(), 1) if "  # " in line}
    path = tmp_path / PB_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [SourceModule(package=PACKAGE, rel_path=PB_FILE, tree=parsed[1], source=text, blob_sha=blob_sha(text))]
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
            anchor=Anchor(package=PACKAGE, file=PB_FILE, line_start=found.func.lineno, line_end=found.func.end_lineno),
        )
        for found in trace.function_prints({PACKAGE: tmp_path / PACKAGE}, [PB_FILE])
    ]
    guard = GuardFrom(
        owner=f"{PB_FILE}::runImpl",
        test_line=lines["TEST"],
        test="goForward",
        name="goForward",
        at_conditions={f"{PB_FILE}:{lines['STOP']}": []},
    )
    assert mustprints.attach_at_prints([guard], prints, modules) == 1
    return guard


def _pb_said(guard: GuardFrom, text: str) -> dict[str, list[str]]:
    """The innermost turn's before and leads of ``goForward = False``, by marker."""
    lines = {line.rpartition("# ")[2]: number for number, line in enumerate(text.splitlines(), 1) if "  # " in line}
    named = {number: name for name, number in lines.items()}
    (turn,) = [one for one in guard.at_prints[f"{PB_FILE}:{lines['STOP']}"] if one.turn == lines["TURN"]]
    return {field: [named.get(line, str(line)) for line in getattr(turn, field)] for field in ("before", "leads")}


def test_a_print_every_way_on_from_which_sets_the_constant_says_it_was_set(tmp_path: Path) -> None:
    """'brokerage failed ...' (700) is followed on every way by ``goForward = False`` (705), which the jumbo branch
    reaches without it: the print leads to the place and is in no *before*.  'run brokerage' and the crash print may be
    followed by the success branch, which sets nothing."""
    assert _pb_said(_pb_read(PB_TEXT, tmp_path), PB_TEXT) == {"before": ["RUN"], "leads": ["FAILED"]}


@pytest.mark.parametrize(
    ("label", "old", "new"),
    [
        # A way from the print that leaves the turn first.
        ("continue", "                            if nSubmitSucceeded == 0:\n",
         "                            if nSubmitSucceeded < 0:\n                                continue\n                            if nSubmitSucceeded == 0:\n"),
        # A way from the print that returns.
        ("return", "                            if nSubmitSucceeded == 0:\n",
         "                            if nSubmitSucceeded < 0:\n                                return\n                            if nSubmitSucceeded == 0:\n"),
        # The constant set on one branch after the print only.
        ("one branch", "                        goForward = False  # STOP\n",
         "                        if nSubmitSucceeded == 0:\n                            goForward = False  # STOP\n"),
    ],
    ids=["continue", "return", "one-branch"],
)
def test_a_print_some_way_on_from_which_misses_the_constant_says_nothing(label: str, old: str, new: str, tmp_path: Path) -> None:
    """A way on from the print that ends the turn, or passes the place's branch by, takes the print out of *leads*."""
    text = PB_TEXT.replace(old, new, 1)
    assert text != PB_TEXT, label
    assert "FAILED" not in _pb_said(_pb_read(text, tmp_path), text)["leads"], label


def test_a_print_in_a_handler_leads_where_the_handler_goes_on_to_the_place(tmp_path: Path) -> None:
    """A run that printed in the ``except`` entered it: where the handler sets ``goForward = False`` after its print,
    the crash print leads to that place (and is passed before it).  The failure print, on the other way, does not;
    'run brokerage' may be followed by the success that sets nothing."""
    text = PB_TEXT.replace("                        goForward = False  # STOP\n", "                        goForward = False\n", 1)
    text = text.replace(
        "                        tmpStat = Interaction.SC_FAILED\n",
        "                        goForward = False  # STOP\n                        tmpStat = Interaction.SC_FAILED\n",
        1,
    )
    assert text.count("# STOP") == 1 and text != PB_TEXT
    assert _pb_said(_pb_read(text, tmp_path), text) == {"before": ["RUN", "CRASHED"], "leads": ["CRASHED"]}
