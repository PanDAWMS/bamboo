"""The plugins JEDI's factories hand out and the processes its master starts, read from an instance's record."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap.calls import parsed
from bamboo.codemap.models import SourceModule
from bamboo.codemap.panda.recognizers import factories

_FILES = {
    "jediconfig/jedi_config.py": (
        "class _SectionClass:\n"
        "    pass\n"
        "\n"
        "watchdog: _SectionClass\n"
        "jobgen: _SectionClass\n"
    ),
    "jedicore/FactoryBase.py": (
        "class FactoryBase:\n"
        "    def __init__(self, vos, sourceLabels, logger, modConfig):\n"
        "        self.modConfig = modConfig\n"
        "\n"
        "    def getImpl(self, vo, sourceLabel, subType='any'):\n"
        "        return None\n"
    ),
    "jedidog/ProdDog.py": "class ProdDog:\n    pass\n",
    "jedidog/UserDog.py": "class UserDog:\n    pass\n",
    "jediorder/WatchDog.py": (
        "from pandajedi.jediconfig import jedi_config\n"
        "from pandajedi.jedicore.FactoryBase import FactoryBase\n"
        "\n"
        "class WatchDog(FactoryBase):\n"
        "    def __init__(self, vos, labels):\n"
        "        FactoryBase.__init__(self, vos, labels, None, jedi_config.watchdog.modConfig)\n"
        "\n"
        "class Literal(FactoryBase):\n"
        "    def __init__(self):\n"
        "        FactoryBase.__init__(self, None, None, None, 'atlas:any:pandajedi.jedidog.ProdDog:ProdDog')\n"
        "\n"
        "def make():\n"
        "    return FactoryBase(vos=None, sourceLabels=None, logger=None, modConfig=jedi_config.watchdog.modConfig)\n"
    ),
    "jediorder/JediMaster.py": (
        "from pandajedi.jediconfig import jedi_config\n"
        "\n"
        "class JediMaster:\n"
        "    def convParams(self, itemStr):\n"
        "        return itemStr.split(':')\n"
        "\n"
        "    def start(self, launch):\n"
        "        for itemStr in jedi_config.jobgen.procConfig.split(';'):\n"
        "            items = self.convParams(itemStr)\n"
        "            vo = items[0]\n"
        "            plabel = items[1]\n"
        "            nProc = items[2]\n"
        "            cloud = items[3]\n"
        "            try:\n"
        "                loop_cycle = items[4]\n"
        "            except IndexError:\n"
        "                loop_cycle = None\n"
        "            launch('pandajedi.jediorder.WatchDog', vo, plabel, nProc, cloud, loop_cycle)\n"
        "        for configStr in jedi_config.watchdog.modConfig.split(','):\n"
        "            launch(configStr)\n"
    ),
    "jedimsgprocessor/msg.py": (
        "from pandajedi.jediconfig import jedi_config\n"
        "\n"
        "def convert(text):\n"
        "    return text.split(':')\n"
        "\n"
        "def parse(text):\n"
        "    return text.split('|')\n"
        "\n"
        "def initialize(found):\n"
        "    for itemStr in jedi_config.watchdog.procConfig.split(';'):\n"
        "        items = convert(itemStr)\n"
        "        vos = parse(items[0])\n"
        "        labels = parse(items[1])\n"
        "        found.append((vos, labels))\n"
    ),
}

_RECORD = {
    "instance": "one",
    "values": [
        {
            "file": "pandajedi/jediconfig/jedi_config.py",
            "name": "watchdog",
            "value": {
                "modConfig": (
                    "atlas:managed|test:pandajedi.jedidog.ProdDog:ProdDog,"
                    " atlas:user:pandajedi.jedidog.UserDog:UserDog,"
                    "any:any:elsewhere.Dog:Dog:async|sync,"
                    "wrong:item"
                ),
                "procConfig": "atlas:user:1:UserDog:60",
            },
        },
        {
            "file": "pandajedi/jediconfig/jedi_config.py",
            "name": "jobgen",
            "value": {"procConfig": "atlas:managed|test:2:WORLD:180;atlas:user:1::180"},
        },
    ],
}


def _tree(tmp_path: Path) -> dict[str, Path]:
    root = tmp_path / "pandajedi"
    for rel, text in {"__init__.py": "", **_FILES}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        (path.parent / "__init__.py").touch()
        path.write_text(text)
    return {"pandajedi": root}


def _modules(roots: dict[str, Path]) -> list[SourceModule]:
    root = roots["pandajedi"]
    found = []
    for path in sorted(root.rglob("*.py")):
        source, tree = parsed(path)  # type: ignore[misc]
        found.append(
            SourceModule(
                package="pandajedi",
                rel_path=f"pandajedi/{path.relative_to(root)}",
                tree=tree,
                source=source,
                blob_sha="",
            )
        )
    return found


def test_a_factory_s_plugins_and_a_process_list_s_items_are_read_from_the_instance_s_record(tmp_path):
    """``WatchDog`` hands ``FactoryBase.__init__`` ``jedi_config.watchdog.modConfig``, and ``make`` builds a
    ``FactoryBase`` with it: two factories of one recorded string, named by the class the object is.  The string's
    items are the plugins by vo, label and sub type -- ``any`` where an item names none, a dotted path where the
    corpus has no such class, an item of fewer than four fields skipped as ``initializeMods`` skips it; a literal
    string is no record's.  ``JediMaster.start``'s loop over ``jedi_config.jobgen.procConfig`` reads one row per
    item, its fields named by the loop's ``name = items[i]`` (one in a ``try``), an empty field kept as text, and
    the module it launches; ``msg.initialize`` reads ``watchdog``'s list too, naming fields through one call
    (``vos = parse(items[0])``) and launching nothing; a loop over a ``modConfig`` is no process list.  Without a
    record, nothing."""
    roots = _tree(tmp_path)
    record = tmp_path / "record.json"
    record.write_text(json.dumps(_RECORD))
    recorded, _stamp = calls_mod.read_recorded(record)
    calls = calls_mod.Calls(calls_mod.Types(roots, {}, recorded))

    found, choices = factories.plugin_factories(calls)
    config = "pandajedi/jediconfig/jedi_config.py::watchdog"
    assert [(one.factory, one.config, one.sites) for one in found] == [
        ("pandajedi/jedicore/FactoryBase.py::FactoryBase", config, ["pandajedi/jediorder/WatchDog.py:13"]),
        ("pandajedi/jediorder/WatchDog.py::WatchDog", config, ["pandajedi/jediorder/WatchDog.py:6"]),
    ]
    assert [(one.vo, one.label, one.sub_type, one.plugin) for one in choices] == [
        ("atlas", "managed", "any", "pandajedi/jedidog/ProdDog.py::ProdDog"),
        ("atlas", "test", "any", "pandajedi/jedidog/ProdDog.py::ProdDog"),
        ("atlas", "user", "any", "pandajedi/jedidog/UserDog.py::UserDog"),
        ("any", "any", "async", "elsewhere.Dog.Dog"),
        ("any", "any", "sync", "elsewhere.Dog.Dog"),
    ]
    assert {one.config for one in choices} == {config}

    items = factories.process_items(calls, _modules(roots))
    assert [(one.config, one.item, one.loop, one.launches) for one in items] == [
        ("pandajedi/jediconfig/jedi_config.py::jobgen", 0, "pandajedi/jediorder/JediMaster.py:8", "pandajedi.jediorder.WatchDog"),
        ("pandajedi/jediconfig/jedi_config.py::jobgen", 1, "pandajedi/jediorder/JediMaster.py:8", "pandajedi.jediorder.WatchDog"),
        (config, 0, "pandajedi/jedimsgprocessor/msg.py:10", ""),
    ]
    assert [[(field.index, field.name, field.text) for field in one.fields] for one in items] == [
        [(0, "vo", "atlas"), (1, "plabel", "managed|test"), (2, "nProc", "2"), (3, "cloud", "WORLD"), (4, "loop_cycle", "180")],
        [(0, "vo", "atlas"), (1, "plabel", "user"), (2, "nProc", "1"), (3, "cloud", ""), (4, "loop_cycle", "180")],
        [(0, "vos", "atlas"), (1, "labels", "user"), (2, "", "1"), (3, "", "UserDog"), (4, "", "60")],
    ]

    bare = calls_mod.Calls(calls_mod.Types(roots, {}))
    assert factories.plugin_factories(bare) == ([], [])
    assert factories.process_items(bare, _modules(roots)) == []


_STAMP_FILES = {
    "jediconfig/jedi_config.py": "class _SectionClass:\n    pass\n\nwatchdog: _SectionClass\n",
    "jedicore/FactoryBase.py": (
        "def _stamp(impl, vo, sourceLabel):\n"
        "    setattr(impl, 'vo', vo)\n"
        "    setattr(impl, 'prodSourceLabel', sourceLabel)\n"
        "\n"
        "class FactoryBase:\n"
        "    def __init__(self, vos, sourceLabels, logger, modConfig):\n"
        "        self.modConfig = modConfig\n"
        "\n"
        "    def initializeMods(self, *args):\n"
        "        for configStr in self.modConfig.split(','):\n"
        "            items = configStr.split(':')\n"
        "            vos = items[0].split('|')\n"
        "            sourceLabels = items[1].split('|')\n"
        "            for vo in vos:\n"
        "                for sourceLabel in sourceLabels:\n"
        "                    mod = __import__(items[2])\n"
        "                    cls = getattr(mod, items[3])\n"
        "                    impl = cls(*args)\n"
        "                    _stamp(impl, vo, sourceLabel)\n"
    ),
    "jediorder/WatchDog.py": (
        "from pandajedi.jediconfig import jedi_config\n"
        "from pandajedi.jedicore.FactoryBase import FactoryBase\n"
        "\n"
        "class WatchDog(FactoryBase):\n"
        "    def __init__(self):\n"
        "        FactoryBase.__init__(self, None, None, None, jedi_config.watchdog.modConfig)\n"
    ),
    "jedicore/TaskBuffer.py": (
        "def release(cur, vo, label):\n"
        "    varMap = {':vo': vo}\n"
        "    sql = 'SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks WHERE vo=:vo '\n"
        "    if label not in [None, 'any']:\n"
        "        sql += 'AND prodSourceLabel=:label '\n"
        "        varMap[':label'] = label\n"
        "    cur.execute(sql, varMap)\n"
    ),
    "jedidog/DogBase.py": (
        "class DogBase:\n"
        "    def __init__(self, taskBuffer):\n"
        "        self.taskBuffer = taskBuffer\n"
        "        self.vo = None\n"
        "        self.prodSourceLabel = None\n"
        "\n"
        "    def base_vo(self):\n"
        "        return self.vo\n"
    ),
    "jedidog/TypicalBase.py": (
        "from pandajedi.jedidog.DogBase import DogBase\n"
        "\n"
        "class TypicalBase(DogBase):\n"
        "    def typical_label(self):\n"
        "        return self.prodSourceLabel\n"
    ),
    "jedidog/ProdDog.py": (
        "from pandajedi.jedicore.TaskBuffer import release\n"
        "from pandajedi.jedidog.TypicalBase import TypicalBase\n"
        "\n"
        "class ProdDog(TypicalBase):\n"
        "    def __init__(self, taskBuffer):\n"
        "        TypicalBase.__init__(self, taskBuffer)\n"
        "        self.vo = 'atlas'\n"
        "\n"
        "    def label(self):\n"
        "        return self.prodSourceLabel\n"
        "\n"
        "    def vo_of(self):\n"
        "        return self.vo\n"
        "\n"
        "    def other(self, dog):\n"
        "        def inner():\n"
        "            return self.prodSourceLabel\n"
        "        return dog.prodSourceLabel, inner\n"
        "\n"
        "    def act(self, cur):\n"
        "        release(cur, self.vo, self.prodSourceLabel)\n"
    ),
    "jedidog/UserDog.py": (
        "from pandajedi.jedicore.TaskBuffer import release\n"
        "from pandajedi.jedidog.TypicalBase import TypicalBase\n"
        "\n"
        "class UserDog(TypicalBase):\n"
        "    def act(self, cur):\n"
        "        release(cur, self.vo, self.prodSourceLabel)\n"
    ),
    "jedidog/AnyDog.py": (
        "from pandajedi.jedidog.DogBase import DogBase\n"
        "\n"
        "class AnyDog(DogBase):\n"
        "    def label(self):\n"
        "        return self.prodSourceLabel\n"
    ),
    "jedidog/BuiltDog.py": (
        "from pandajedi.jedidog.DogBase import DogBase\n"
        "\n"
        "class BuiltDog(DogBase):\n"
        "    def label(self):\n"
        "        return self.prodSourceLabel\n"
        "\n"
        "def make(taskBuffer):\n"
        "    return BuiltDog(taskBuffer)\n"
    ),
    "jedidog/ResetDog.py": (
        "from pandajedi.jedidog.DogBase import DogBase\n"
        "\n"
        "class ResetDog(DogBase):\n"
        "    def reset(self):\n"
        "        self.prodSourceLabel = 'managed'\n"
        "\n"
        "    def label(self):\n"
        "        return self.prodSourceLabel\n"
    ),
    "jedidog/Jumbo.py": (
        "class Jumbo:\n"
        "    def __init__(self, vo):\n"
        "        self.vo = vo\n"
        "\n"
        "    def vo_of(self):\n"
        "        return self.vo\n"
    ),
}

_STAMP_RECORD = {
    "instance": "one",
    "values": [
        {
            "file": "pandajedi/jediconfig/jedi_config.py",
            "name": "watchdog",
            "value": {
                "modConfig": (
                    "atlas:managed|test:pandajedi.jedidog.ProdDog:ProdDog,"
                    "atlas:user:pandajedi.jedidog.UserDog:UserDog,"
                    "any:any:pandajedi.jedidog.AnyDog:AnyDog,"
                    "atlas:managed:pandajedi.jedidog.BuiltDog:BuiltDog,"
                    "atlas:managed:pandajedi.jedidog.ResetDog:ResetDog"
                ),
            },
        },
    ],
}


def _stamp_tree(tmp_path: Path) -> tuple[dict[str, Path], calls_mod.Calls]:
    root = tmp_path / "pandajedi"
    for rel, text in {"__init__.py": "", **_STAMP_FILES}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        (path.parent / "__init__.py").touch()
        path.write_text(text)
    record = tmp_path / "record.json"
    record.write_text(json.dumps(_STAMP_RECORD))
    recorded, _stamp = calls_mod.read_recorded(record)
    roots = {"pandajedi": root}
    return roots, calls_mod.Calls(calls_mod.Types(roots, {}, recorded))


def _returned(calls: calls_mod.Calls, rel: str, cls: str, method: str) -> tuple[ast.AST, ast.Attribute]:
    """*method* of *cls* in *rel* and the first attribute its first ``return`` reads."""
    file = f"pandajedi/{rel}"
    found = calls.types.class_def(file, cls)
    assert found is not None
    (func,) = [one for one in found.body if isinstance(one, ast.FunctionDef) and one.name == method]
    (returned,) = [one for one in ast.walk(func) if isinstance(one, ast.Return)][:1]
    (attribute,) = [one for one in ast.walk(returned) if isinstance(one, ast.Attribute)][:1]
    return func, attribute


def test_a_plugin_s_attribute_the_factory_stamps_holds_its_rows_values(tmp_path):
    """``initializeMods`` makes each plugin and hands it to ``_stamp``, whose ``setattr``s set ``vo`` and
    ``prodSourceLabel`` to the loops' values over the item's first two fields.  In a method of ``ProdDog``,
    ``self.prodSourceLabel`` holds one of its rows' labels, and in ``TypicalBase``'s one of its two plugins'; the
    ``vo`` its ``__init__`` sets is the stamp's after it.  Not read: ``DogBase`` (``AnyDog``'s row is ``any``), a
    class built outside the factory (``BuiltDog``), one whose method sets the attribute again (``ResetDog``), a class
    no row names (``Jumbo``), another object's attribute and a nested function's ``self``."""
    _roots, calls = _stamp_tree(tmp_path)
    assert factories.stamps(calls) == {"vo": "vo", "prodSourceLabel": "label"}
    _found, choices = factories.plugin_factories(calls)
    read = factories.stamped_reader(calls, choices)
    assert read is not None

    def values(rel: str, cls: str, method: str):
        func, attribute = _returned(calls, rel, cls, method)
        return read(f"pandajedi/{rel}", func, attribute)

    assert values("jedidog/ProdDog.py", "ProdDog", "label") == ["managed", "test"]
    assert values("jedidog/ProdDog.py", "ProdDog", "vo_of") == ["atlas"]
    assert values("jedidog/TypicalBase.py", "TypicalBase", "typical_label") == ["managed", "test", "user"]
    assert values("jedidog/DogBase.py", "DogBase", "base_vo") is None
    assert values("jedidog/AnyDog.py", "AnyDog", "label") is None
    assert values("jedidog/BuiltDog.py", "BuiltDog", "label") is None
    assert values("jedidog/ResetDog.py", "ResetDog", "label") is None
    assert values("jedidog/Jumbo.py", "Jumbo", "vo_of") is None
    other, dog = _returned(calls, "jedidog/ProdDog.py", "ProdDog", "other")
    assert read("pandajedi/jedidog/ProdDog.py", other, dog) is None
    (inner,) = [one for one in ast.walk(other) if isinstance(one, ast.FunctionDef) and one.name == "inner"]
    (own,) = [one for one in ast.walk(inner) if isinstance(one, ast.Attribute)]
    assert read("pandajedi/jedidog/ProdDog.py", inner, own) is None

    bare = calls_mod.Calls(calls_mod.Types(_roots, {}))
    assert factories.stamped_reader(bare, []) is None


def test_a_route_from_a_plugin_restricts_the_rows_to_the_values_stamped_on_it(tmp_path):
    """``release`` selects the tasks of the vo it is handed, and of the label where one is given -- the term is added
    under ``if label not in [None, 'any']``, as ``releaseThrottledTasks_JEDI``'s is; ``ProdDog.act`` and
    ``UserDog.act`` hand it their stamped ``self.vo`` and ``self.prodSourceLabel``.  Each route is read once per
    stamped label, which decides the test, and restricts the rows to its plugin's values; the statement's own
    reading, every run any call makes, restricts the vo alone.  Without the stamp nothing is known of either."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    roots, calls = _stamp_tree(tmp_path)
    root = roots["pandajedi"]
    modules = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text()
        modules.append(
            SourceModule(
                package="pandajedi",
                rel_path=f"pandajedi/{path.relative_to(root)}",
                tree=ast.parse(text),
                source=text,
                blob_sha=blob_sha(text),
            )
        )
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    built = sqlwrite.corpus_calls(modules, roots, calls.types.recorded)
    assert built is not None
    _found, choices = factories.plugin_factories(built)
    read = factories.stamped_reader(built, choices)

    with sql.across_calls(built):
        side = sqlwrite.read_side(modules, attributor, built, read)
        plain = sqlwrite.read_side(modules, attributor, built)

    (statement,) = side.statements.values()
    routes = {tuple(one.chain): (one.stamped, one.restricts) for one in statement.call_readings}
    assert routes == {
        ("pandajedi/jedidog/ProdDog.py:21",): (
            {"label": ["managed", "test"]},
            ["JEDI_Tasks.prodSourceLabel=managed", "JEDI_Tasks.prodSourceLabel=test", "JEDI_Tasks.vo=atlas"],
        ),
        ("pandajedi/jedidog/UserDog.py:6",): (
            {"label": ["user"]},
            ["JEDI_Tasks.prodSourceLabel=user", "JEDI_Tasks.vo=atlas"],
        ),
    }
    assert sorted(f"{subject}={value}" for subject, value in statement.restricts) == ["JEDI_Tasks.vo=atlas"]
    (unstamped,) = plain.statements.values()
    assert [(one.stamped, one.restricts) for one in unstamped.call_readings] == [({}, []), ({}, [])]
    assert unstamped.restricts == frozenset()
