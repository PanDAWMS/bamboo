"""Where a method sets attributes of ``self`` by a computed name (:mod:`bamboo.codemap.panda.spreads`)."""

from __future__ import annotations

import ast

from bamboo.codemap.models import SPREAD_EVERY, SourceModule
from bamboo.codemap.panda.spreads import spread_sets

# JobSpec's own shapes (pin s): __init__ over _attributes, __setattr__ writing its caller's name, pack through locals
# bound in a range(len(...)) loop, __setstate__ with a short state's "NULL"; a plugin base setting its keyword
# parameters by their keys.
SPEC = """\
class JobSpec:
    _attributes = ("PandaID", "jobStatus", "destinationDBlock")

    def __init__(self):
        for attr in self._attributes:
            object.__setattr__(self, attr, None)  # INIT
        object.__setattr__(self, "Files", [])

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)

    def pack(self, values):
        for i in range(len(self._attributes)):
            attr = self._attributes[i]
            val = values[i]
            object.__setattr__(self, attr, val)  # PACK

    def __setstate__(self, state):
        for i in range(len(self._attributes)):
            if i + 1 < len(state):
                object.__setattr__(self, self._attributes[i], state[i])  # STATE
            else:
                object.__setattr__(self, self._attributes[i], "NULL")  # SHORT


class JediTaskSpec:
    attributes = ("jediTaskID", "status", "nFiles")
    _zeroAttrs = ("nFiles",)

    def __init__(self):
        for attr in self.attributes:
            if attr in self._zeroAttrs:
                object.__setattr__(self, attr, 0)  # ZERO
            else:
                object.__setattr__(self, attr, None)  # NONE


class DatasetSpec:
    _attributes = ("vuid", "name")

    def __setstate__(self, state):
        for i, attr in enumerate(self._attributes):
            if i < len(state):
                setattr(self, attr, state[i])  # ENUM


class WorkerSpec:
    _attributes = ("workerID", "status")

    def __setstate__(self, state):
        i = 0
        for attr in self._attributes:
            if i >= len(state) - 1:
                break
            object.__setattr__(self, attr, state[i])  # COUNTER
            i += 1


class SetupperPluginBase:
    def __init__(self, taskBuffer, jobs, logger, params, default_map):
        for key, value in params.items():
            setattr(self, key, value)  # PARAMS
        self.task_buffer = taskBuffer
"""


def _line(marker: str) -> int:
    return next(number for number, text in enumerate(SPEC.splitlines(), 1) if text.endswith(f"# {marker}"))


def _module(source: str, rel: str) -> SourceModule:
    return SourceModule(package="pandaserver", rel_path=rel, tree=ast.parse(source), source=source, blob_sha="x")


def test_a_spec_s_init_pack_and_setstate_set_every_attribute_and_a_plugin_s_keyword_setter_its_keys() -> None:
    """``JobSpec.__setstate__`` sets every attribute in ``_attributes`` with an element of ``state`` (``"NULL"`` past
    a short state's end), ``pack`` with an element of ``values`` through the locals its loop binds, ``__init__`` with
    ``None``; ``__setattr__`` writes the name its caller assigned and is none.  JEDI's specs list ``attributes``;
    ``enumerate`` and a counter the loop steps read alike.  A plugin base's keyword setter sets the names its
    parameters' keys are: not every attribute."""
    found = spread_sets([_module(SPEC, "pandaserver/taskbuffer/JobSpec.py")])
    said = {
        (one.owner.rpartition("::")[2], one.line): (one.names, one.value, one.parameter, one.steps, one.under, one.under_else)
        for one in found
    }
    assert said == {
        ("JobSpec.__init__", _line("INIT")): (SPREAD_EVERY, "None", "", "", "", False),
        ("JobSpec.pack", _line("PACK")): (SPREAD_EVERY, "val", "values", "[*]", "", False),
        ("JobSpec.__setstate__", _line("STATE")): (SPREAD_EVERY, "state[i]", "state", "[*]", "i + 1 < len(state)", False),
        ("JobSpec.__setstate__", _line("SHORT")): (SPREAD_EVERY, "'NULL'", "", "", "i + 1 < len(state)", True),
        ("JediTaskSpec.__init__", _line("ZERO")): (SPREAD_EVERY, "0", "", "", "attr in self._zeroAttrs", False),
        ("JediTaskSpec.__init__", _line("NONE")): (SPREAD_EVERY, "None", "", "", "attr in self._zeroAttrs", True),
        ("DatasetSpec.__setstate__", _line("ENUM")): (SPREAD_EVERY, "state[i]", "state", "[*]", "i < len(state)", False),
        ("WorkerSpec.__setstate__", _line("COUNTER")): (SPREAD_EVERY, "state[i]", "state", "[*]", "", False),
        ("SetupperPluginBase.__init__", _line("PARAMS")): ("key", "value", "", "", "", False),
    }
    setstate = next(one for one in found if one.line == _line("STATE"))
    assert (setstate.cls, setstate.function_line) == ("pandaserver/taskbuffer/JobSpec.py::JobSpec", 18)
