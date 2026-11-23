"""The prints that tell whether a guard's constant was set in a turn: ``GuardFrom.at_prints``
(``codemap.panda.mustprints.attach_at_prints``), on ContentsFeeder.feed_contents_to_tasks' shape."""

from __future__ import annotations

import textwrap
from pathlib import Path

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
