"""Running a definition the map says runnable with a run's row -- :mod:`bamboo.codemap.panda.rundef` -- on the shapes
of ``JediTaskSpec``'s split rule tests: ``cloud_as_vo`` through ``check_split_rule``, a constant made of another
module's dict, one made by the class's comprehension, a number read out of the rule, and what is not run."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap.evaluate import UNKNOWN
from bamboo.codemap.models import Runnable
from bamboo.codemap.panda import rundef

RULES = "pandaserver/taskbuffer/task_split_rules.py"
SPEC = "pandaserver/taskbuffer/JediTaskSpec.py"

SOURCES = {
    RULES: """\
        split_rule_dict = {
            "cloudAsVO": "CV",
            "nGBPerJob": "NG",
            "usePrePro": "UP",
        }
        enum_usePrePro = {"1": "toPreProcess", "2": "preProcessed"}
        """,
    SPEC: """\
        import re

        from pandaserver.taskbuffer import task_split_rules


        class JediTaskSpec(object):
            _attributes = ("jediTaskID", "splitRule", "status")
            splitRuleToken = task_split_rules.split_rule_dict
            _inv = {v: k for k, v in task_split_rules.enum_usePrePro.items()}
            enum_toPreProcess = _inv["toPreProcess"]

            def __init__(self):
                for attr in self._attributes:
                    object.__setattr__(self, attr, None)

            def check_split_rule(self, key):  # DEF_CHECK
                if self.splitRule is not None:
                    if re.search(self.splitRuleToken[key] + r"=(\\d+)", self.splitRule):
                        return True
                return False

            def cloud_as_vo(self):  # DEF_CLOUD
                return self.check_split_rule("cloudAsVO")

            def usePrePro(self):  # DEF_PREPRO
                if self.splitRule is not None:
                    tmpMatch = re.search(self.splitRuleToken["usePrePro"] + r"=(\\d+)", self.splitRule)
                    if tmpMatch is not None and tmpMatch.group(1) == self.enum_toPreProcess:
                        return True
                return False

            def getMaxSizePerJob(self):  # DEF_SIZE
                if self.splitRule is not None:
                    tmpMatch = re.search(self.splitRuleToken["nGBPerJob"] + r"=(\\d+)", self.splitRule)
                    if tmpMatch is not None:
                        nGBPerJob = int(tmpMatch.group(1)) * 1024 * 1024 * 1024
                        return nGBPerJob
                return None

            def countRules(self):  # DEF_COUNT
                n = 0
                for token in self.splitRule.split(","):  # LOOP
                    n += 1
                return n

            def countWhile(self):  # DEF_WHILE
                n = 0
                while n < len(self.splitRule):  # WHILE
                    n += 1
                return n
        """,
}


def _line(marker: str) -> int:
    (found,) = [
        number
        for number, text in enumerate(textwrap.dedent(SOURCES[SPEC]).splitlines(), 1)
        if text.rstrip().endswith(f"# {marker}")
    ]
    return found


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> rundef.Corpus:
    root: Path = tmp_path_factory.mktemp("rundef")
    for rel, text in SOURCES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return rundef.Corpus(root)


def _record(name: str, marker: str, runnable: bool = True) -> Runnable:
    return Runnable(
        owner=f"{SPEC}::{name}", line=_line(marker), bound=[f"{SPEC}::JediTaskSpec"], runnable=runnable
    )


def test_a_method_on_the_row_s_field_gives_what_python_does_and_says_the_field(corpus: rundef.Corpus) -> None:
    """``cloud_as_vo`` runs ``check_split_rule("cloudAsVO")``: the token ``CV`` out of another module's dict, then
    ``re.search`` on the task's ``splitRule``.  ``None`` is a value -- the test before the search is false --, and a
    field not handed is unknown, named."""
    record = _record("cloud_as_vo", "DEF_CLOUD")
    ran = rundef.run_definition(corpus, record, {"splitRule": "UB=1,CV=1"})
    assert (ran.value, ran.reads, ran.why) == (True, ("splitRule",), ())
    assert rundef.run_definition(corpus, record, {"splitRule": "UP=2"}).value is False
    assert rundef.run_definition(corpus, record, {"splitRule": None}).value is False
    unhanded = rundef.run_definition(corpus, record, {})
    assert unhanded.value is UNKNOWN
    assert unhanded.reads == ("splitRule",)
    assert unhanded.why[0] == "the field splitRule is not handed"


def test_a_constant_the_class_makes_by_a_comprehension_is_made_as_python_makes_it(corpus: rundef.Corpus) -> None:
    """``enum_toPreProcess`` is ``_inv["toPreProcess"]``, ``_inv`` the class's comprehension inverting another
    module's dict: ``"1"``, which ``UP=1`` names and ``UP=2`` does not."""
    record = _record("usePrePro", "DEF_PREPRO")
    assert rundef.run_definition(corpus, record, {"splitRule": "UP=1"}).value is True
    assert rundef.run_definition(corpus, record, {"splitRule": "CV=1,UP=2"}).value is False


def test_a_number_read_out_of_the_rule_is_computed(corpus: rundef.Corpus) -> None:
    """``int(tmpMatch.group(1)) * 1024 * 1024 * 1024``: a builtin and arithmetic on known values; no ``NG`` falls
    off to ``return None``."""
    record = _record("getMaxSizePerJob", "DEF_SIZE")
    assert rundef.run_definition(corpus, record, {"splitRule": "NG=2"}).value == 2 * 1024**3
    ran = rundef.run_definition(corpus, record, {"splitRule": "CV=1"})
    assert (ran.value, ran.why) == (None, ())


def test_what_is_not_run_is_unknown_and_says_why(corpus: rundef.Corpus) -> None:
    """A ``for`` over a known value is run (LR1), a ``while`` is not; a key the module's dict does not hold raises, as
    it would in the run; a record the map does not say runnable is not run at all."""
    looped = rundef.run_definition(corpus, _record("countRules", "DEF_COUNT"), {"splitRule": "CV=1,NG=2"})
    assert (looped.value, looped.why) == (2, ())
    whiled = rundef.run_definition(corpus, _record("countWhile", "DEF_WHILE"), {"splitRule": "CV=1"})
    assert whiled.value is UNKNOWN
    assert whiled.why == (f"not run: While at {SPEC}:{_line('WHILE')}",)
    raised = rundef.run_definition(corpus, _record("check_split_rule", "DEF_CHECK"), {"splitRule": "CV=1"}, ("nope",))
    assert raised.value is UNKNOWN
    assert raised.why[0].startswith("raises KeyError at ")
    stopped = rundef.run_definition(corpus, _record("cloud_as_vo", "DEF_CLOUD", runnable=False), {"splitRule": "CV=1"})
    assert (stopped.value, stopped.why) == (UNKNOWN, (f"not runnable: {SPEC}::cloud_as_vo",))
