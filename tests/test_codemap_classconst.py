"""A class constant a test reads off the class's name has a GuardFrom (CA) -- ``codemap.panda.heldfrom`` -- on the
shape of getTasksToBeProcessed_JEDI's cut at 3301 (pin s): ``task_with_jumbo_map[jediTaskID] ==
JediTaskSpec.enum_useJumbo["pending"]``, the dict bound once in JediTaskSpec's body (247)."""

from __future__ import annotations

import pytest

from bamboo.codemap.models import GuardFrom, MapFragment
from tests.test_codemap_heldfrom import _build, _line

SPEC = "pandaserver/taskbuffer/JediTaskSpec.py"
USES = "pandaserver/taskbuffer/JediDatasetSpec.py"
CODES = "pandaserver/taskbuffer/ErrorCode.py"
TCM = "pandaserver/taskbuffer/db_proxy_mods/task_complex_module.py"

SOURCES = {
    SPEC: """\
        class JediTaskSpec(object):
            # enum for useJumbo
            enum_useJumbo = {"waiting": "W", "running": "R", "pending": "P", "lack": "L", "disabled": "D"}  # C1
            # tag for special handling
            _tagForSH = {"altStgOut": "ao", "dynamicNumEvents": "dy"}  # C2
            registered = "registered"  # C3
            checked = "checked"
            final_statuses = (registered, checked)
            twice = "a"
            twice = "b"
            changed_list = ["x"]
            escaped_map = {"a": "A"}
            escaped_text = "text"  # C4
            nested_map = {"a": ["A"]}
            shadowed = "s"
            set_by_name = "n"
            item_stored = {"k": "w"}

            def __init__(self):
                self.shadowed = "t"

            @classmethod
            def statusToIncexec(cls):
                return ["done"]


        class JediTaskSpecSub(JediTaskSpec):
            pass
        """,
    USES: """\
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec


        def extend():
            JediTaskSpec.changed_list.append("y")
            setattr(JediTaskSpec, "set_by_name", "m")
            JediTaskSpec.item_stored["k"] = "v"
            held = JediTaskSpec.escaped_map
            text = JediTaskSpec.escaped_text
            return held, text
        """,
    CODES: """\
        EC_Kill = 100
        """,
    TCM: """\
        from pandaserver.taskbuffer import ErrorCode
        from pandaserver.taskbuffer.JediTaskSpec import JediTaskSpec, JediTaskSpecSub


        class TaskComplexModule:
            def getTasksToBeProcessed_JEDI(self, maxNumJobs, mergeUnThrottled, jedi_task_id_list, task_with_jumbo_map):
                for tmpIdxTask, jediTaskID in enumerate(jedi_task_id_list):
                    # process only merging if enough jobs are already generated
                    dataset_with_fake_co_jumbo = set()
                    contain_merging = False
                    if (maxNumJobs is not None and maxNumJobs <= 0) or task_with_jumbo_map[jediTaskID] == JediTaskSpec.enum_useJumbo["pending"] or mergeUnThrottled:  # T1
                        contain_merging = True  # R1
                return dataset_with_fake_co_jumbo, contain_merging

            def others(self, status, sh, code, tag):
                if status == JediTaskSpec.registered and sh == JediTaskSpecSub._tagForSH["altStgOut"]:  # T2
                    status = None  # R2
                if status in JediTaskSpec.final_statuses or status == JediTaskSpec.twice or tag in JediTaskSpec.changed_list or tag == JediTaskSpec.set_by_name or tag in JediTaskSpec.item_stored:  # T3
                    status = None  # R3
                if tag in JediTaskSpec.escaped_map or tag == JediTaskSpec.escaped_text or tag in JediTaskSpec.nested_map:  # T4
                    status = None  # R4
                if status in JediTaskSpec.statusToIncexec() or code == ErrorCode.EC_Kill or tag == JediTaskSpec.shadowed:  # T5
                    status = None  # R5
                return status

            def shadowing(self, tag, JediTaskSpec):
                status = tag
                if tag == JediTaskSpec.registered:  # T6
                    status = None  # R6
                return status
        """,
}
ARMS = (
    ("getTasksToBeProcessed_JEDI", "R1"),
    ("others", "R2"),
    ("others", "R3"),
    ("others", "R4"),
    ("others", "R5"),
    ("shadowing", "R6"),
)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(tmp_path_factory.mktemp("classconst"), SOURCES, ARMS, TCM)


def _names_at(fragment: MapFragment, marker: str) -> set[str]:
    return {one.name for one in fragment.guard_froms if one.test_line == _line(TCM, marker, SOURCES)}


def _guard(fragment: MapFragment, marker: str, name: str) -> GuardFrom:
    (found,) = [
        one
        for one in fragment.guard_froms
        if one.test_line == _line(TCM, marker, SOURCES) and one.name == name
    ]
    return found


def _sources(guard: GuardFrom) -> set[tuple]:
    return {(one.kind, one.name, tuple(one.paths), tuple(one.at), one.site_owner) for one in guard.sources}


def test_a_class_constant_read_off_the_class_s_name_is_a_guard_with_the_literal_s_ways(built: MapFragment) -> None:
    """3301's dict: its own way, as written, at the class's body with the class as its site, and each value at its
    key and each key; the item the test reads it by; the test's other names as before."""
    assert _names_at(built, "T1") == {
        "maxNumJobs",
        "task_with_jumbo_map",
        "jediTaskID",
        "mergeUnThrottled",
        "JediTaskSpec.enum_useJumbo",
    }
    guard = _guard(built, "T1", "JediTaskSpec.enum_useJumbo")
    at = f"{SPEC}:{_line(SPEC, 'C1', SOURCES)}"
    literal = "{'waiting': 'W', 'running': 'R', 'pending': 'P', 'lack': 'L', 'disabled': 'D'}"
    values = {"waiting": "W", "running": "R", "pending": "P", "lack": "L", "disabled": "D"}
    assert _sources(guard) == {
        ("container", literal, (), (at,), f"{SPEC}::JediTaskSpec"),
        *{("constant", repr(value), (f"[{key!r}]",), (at,), "") for key, value in values.items()},
        *{("constant", repr(key), ("[key]",), (at,), "") for key in values},
    }
    assert guard.stops == []
    assert guard.items == [["['pending']"]]
    assert guard.chains == []
    assert guard.arms == [_line(TCM, "R1", SOURCES)]


def test_a_constant_inherited_and_a_text_handed_on_are_read_in_the_class_binding_them(built: MapFragment) -> None:
    """``JediTaskSpecSub._tagForSH`` is JediTaskSpec's binding, its site JediTaskSpec; a text is a constant though
    a read of it is handed on elsewhere -- no change reaches a text -- and a text's way is the text."""
    assert _names_at(built, "T2") == {"status", "sh", "JediTaskSpec.registered", "JediTaskSpecSub._tagForSH"}
    registered = _guard(built, "T2", "JediTaskSpec.registered")
    assert _sources(registered) == {
        ("constant", "'registered'", (), (f"{SPEC}:{_line(SPEC, 'C3', SOURCES)}",), f"{SPEC}::JediTaskSpec")
    }
    assert registered.items == []
    tag = _guard(built, "T2", "JediTaskSpecSub._tagForSH")
    at = f"{SPEC}:{_line(SPEC, 'C2', SOURCES)}"
    assert ("container", "{'altStgOut': 'ao', 'dynamicNumEvents': 'dy'}", (), (at,), f"{SPEC}::JediTaskSpec") in (
        _sources(tag)
    )
    assert ("constant", "'ao'", ("['altStgOut']",), (at,), "") in _sources(tag)
    assert tag.items == [["['altStgOut']"]]
    text = _guard(built, "T4", "JediTaskSpec.escaped_text")
    assert _sources(text) == {
        ("constant", "'text'", (), (f"{SPEC}:{_line(SPEC, 'C4', SOURCES)}",), f"{SPEC}::JediTaskSpec")
    }


def test_no_guard_for_an_attribute_that_is_no_class_constant(built: MapFragment) -> None:
    """A tuple of the class's names, a name bound twice, a list a method changes elsewhere, a text set by name, a
    dict an item is stored in, a dict a read hands on, a dict holding a list, a method, a module's name, an attribute
    an instance stores, and the attribute of a parameter spelled as the class: each test's own names only."""
    assert _names_at(built, "T3") == {"status", "tag"}
    assert _names_at(built, "T4") == {"tag", "JediTaskSpec.escaped_text"}
    assert _names_at(built, "T5") == {"status", "code", "tag"}
    assert _names_at(built, "T6") == {"tag", "JediTaskSpec"}
    shadowed = _guard(built, "T6", "JediTaskSpec")
    assert [(one.kind, one.name) for one in shadowed.sources] == [("parameter", "JediTaskSpec")]
