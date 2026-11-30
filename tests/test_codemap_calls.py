"""Where a call lands, what it is handed, and what comes back -- ``codemap.calls``."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond

PACKAGE = "pkg"


def _tree(tmp_path: Path, **files: str) -> dict[str, Path]:
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    for name, text in files.items():
        (root / f"{name}.py").write_text(text)
    return {PACKAGE: root}


def _calls(roots):
    return calls_mod.Calls(calls_mod.Types(roots, {}))


def _function(calls, file, name):
    tree = calls.types.tree(f"{PACKAGE}/{file}.py")
    return next(
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _call_in(func, text):
    return next(
        node for node in ast.walk(func) if isinstance(node, ast.Call) and ast.unparse(node.func) == text
    )


def _placed(calls, file, func_name, call_text):
    func = _function(calls, file, func_name)
    return calls.callees(f"{PACKAGE}/{file}.py", func, _call_in(func, call_text))


def test_a_method_on_self_lands_in_the_class_or_a_base(tmp_path):
    roots = _tree(
        tmp_path,
        base="class Base:\n    def helper(self):\n        return 1\n",
        m="from pkg.base import Base\n\nclass C(Base):\n    def run(self):\n        return self.helper()\n",
    )
    calls = _calls(roots)

    placed = _placed(calls, "m", "run", "self.helper")

    (target,) = placed.targets
    assert (target.file, target.func.name, target.cls.name) == ("pkg/base.py", "helper", "Base")


def test_a_base_with_type_arguments_is_still_the_base_a_method_lands_in(tmp_path):
    """Eight JEDI factories are ``FactoryBase[...]``, and ``self.getImpl`` there is ``FactoryBase``'s.

    A subscript has no name, and the lineage dropped it: the class read as
    deriving from nothing, its inherited calls landed nowhere, and its
    ``FactoryBase.__init__(self, ...)`` call reached no constructor.
    """
    roots = _tree(
        tmp_path,
        base=(
            "class FactoryBase(Generic[T]):\n"
            "    def __init__(self, vos, logger):\n        self.logger = logger\n"
            "    def getImpl(self, vo):\n        return None\n"
        ),
        m=(
            "from pkg.base import FactoryBase\n\n"
            "class JobBroker(FactoryBase[JobBrokerBase]):\n"
            "    def run(self):\n        return self.getImpl('atlas')\n"
        ),
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "run", "self.getImpl").targets
    cls = next(n for n in calls.types.tree("pkg/m.py").body if isinstance(n, ast.ClassDef))

    assert (target.file, target.func.name) == ("pkg/base.py", "getImpl")
    assert [held.name for _where, held in calls.types.lineage("pkg/m.py", cls)] == ["JobBroker", "FactoryBase"]


def test_a_closure_calling_self_reads_the_enclosing_methods_class(tmp_path):
    """``getJobs`` builds its WHERE in a closure that calls ``self.construct_where_clause``."""
    roots = _tree(
        tmp_path,
        m='''\
class Proxy:
    def construct(self, site):
        return "WHERE site=:site", {":site": site}

    def get_jobs(self, site):
        def build():
            return self.construct(site)
        where, binds = build()
        return where
''',
    )
    calls = _calls(roots)

    (outer,) = _placed(calls, "m", "get_jobs", "build").targets
    (inner,) = _placed(calls, "m", "build", "self.construct").targets

    assert outer.func.name == "build"
    assert inner.func.name == "construct"


def test_a_method_of_a_class_a_function_defines_reads_the_functions_names(tmp_path):
    """``datasetManager.main`` defines ``setTobeDeletedToDis`` and ``CloserThr``, whose ``run`` calls it.

    A class body is no scope for its methods, so the name is the function's; read as stopping at the class, the
    call was "the name is bound to something that is not a function here".
    """
    roots = _tree(
        tmp_path,
        m='''\
def main():
    def mark(name):
        return name

    class Closer:
        def run(self):
            return mark("sub")

    Closer().run()
''',
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "run", "mark").targets

    assert (target.func.name, target.func.lineno) == ("mark", 2)


def test_a_class_a_function_defines_is_built_and_started_by_its_name_there(tmp_path):
    """``datasetManager.main`` defines ``FinisherThr`` and runs ``finThr = FinisherThr(...)``, ``finThr.start()``.

    A ``class`` statement binds its name where it runs, as a ``def`` does: read off the module's body alone, the
    construction was "a local or a parameter is called" and the start a receiver no declaration says.
    """
    roots = _tree(
        tmp_path,
        m='''\
import threading


def main(rows):
    if rows:
        def note(row):
            return row

    class Finisher(threading.Thread):
        def __init__(self, rows):
            threading.Thread.__init__(self)
            self.rows = rows

        def run(self):
            note(self.rows)

    thread = Finisher(rows)
    thread.start()
''',
    )
    calls = _calls(roots)

    (built,) = _placed(calls, "m", "main", "Finisher").targets
    started = _placed(calls, "m", "main", "thread.start")
    (noted,) = _placed(calls, "m", "run", "note").targets

    assert (built.func.name, built.cls.name) == ("__init__", "Finisher")
    assert started.thread and [(one.func.name, one.cls.name) for one in started.targets] == [("run", "Finisher")]
    assert (noted.func.name, noted.func.lineno) == ("note", 6)


def test_a_name_defined_more_than_once_lands_where_python_binds_it(tmp_path):
    """``CoreUtils.clean_user_id`` and ``TaskComplexModule._make_dicts_tasks_datasets_with_unprocessed_inputs``: the
    ``@overload`` stubs come first and the definition with the body last, which the name is bound to.

    Read as the first definition of the name, each call landed at a stub (49 calls on pin k, 46 of them
    ``clean_user_id``'s), and nothing the body returns or hands on was followed.
    """
    roots = _tree(
        tmp_path,
        core='''\
from typing import overload


@overload
def clean(dn: str) -> str: ...
@overload
def clean(dn: None) -> None: ...
def clean(dn):
    return dn


def again():
    return 1


def again():
    return 2


def local():
    return clean(None), again()
''',
        m='''\
from typing import overload

from pkg.core import clean


class Module:
    @overload
    def make(self, peek: bool) -> int: ...

    def make(self, peek):
        return peek

    def run(self, dn):
        self.make(True)
        return clean(dn)
''',
    )
    calls = _calls(roots)

    (made,) = _placed(calls, "m", "run", "self.make").targets
    (cleaned,) = _placed(calls, "m", "run", "clean").targets
    (local,) = _placed(calls, "core", "local", "clean").targets
    (again,) = _placed(calls, "core", "local", "again").targets
    stub = next(
        node
        for node in ast.walk(calls.types.tree("pkg/core.py"))
        if isinstance(node, ast.FunctionDef) and node.lineno == 5
    )

    assert (made.func.lineno, cleaned.func.lineno, local.func.lineno, again.func.lineno) == (10, 8, 8, 16)
    assert calls.callers(calls_mod.Target("pkg/core.py", stub, None)) == []
    assert sorted((site.file, site.call.lineno) for site in calls.callers(cleaned)) == [
        ("pkg/core.py", 21),
        ("pkg/m.py", 15),
    ]


def test_a_propertys_setter_stands_for_the_property_its_getter_made(tmp_path):
    """``DataCarouselRequestSpec.parameter_map`` and workflow_base's ``*_map``: ``@parameter_map.setter`` comes last,
    but it makes a property from the getter, so the name is read at the getter."""
    roots = _tree(
        tmp_path,
        m='''\
class Spec:
    @property
    def parameter_map(self) -> dict:
        return {}

    @parameter_map.setter
    def parameter_map(self, value) -> None:
        pass
''',
    )
    calls = _calls(roots)
    file, cls = calls.types.class_named("pkg/m.py", ast.Name(id="Spec", ctx=ast.Load()))

    _where, getter = calls.types.method(file, cls, "parameter_map")

    assert getter.lineno == 3


def test_a_receiver_is_placed_by_what_it_is_declared_to_be_not_by_its_name(tmp_path):
    roots = _tree(
        tmp_path,
        mapper="class SiteMapper:\n    def getSite(self, name):\n        return name\n",
        m='''\
from pkg.mapper import SiteMapper

def f(site_mapper: SiteMapper, other):
    site_mapper.getSite("a")
    other.getSite("b")
''',
    )
    calls = _calls(roots)

    assert _placed(calls, "m", "f", "site_mapper.getSite").targets
    unplaced = _placed(calls, "m", "f", "other.getSite")
    assert unplaced.targets == ()
    assert unplaced.unplaced == calls_mod.UNPLACED_RECEIVER


_TWO_BUFFERS = '''\
class TaskBuffer:
    def update(self, x):
        return x

class JediTaskBuffer(TaskBuffer):
    def update(self, x):
        return x
'''

_ANY_HOLDER = '''\
from typing import Any

class Interface:
    def __init__(self, task_buffer: Any):
        self.tbif = task_buffer

    def run(self):
        return self.tbif.update(1)
'''


def test_a_field_declared_any_is_every_class_its_constructions_hand_it(tmp_path):
    """``WorkflowInterface(task_buffer: Any)``: JEDI builds it with its task buffer, the server with ``TaskBuffer``.

    Each construction says which, so ``self.tbif.update(...)`` lands at both
    classes' ``update`` -- the override and the base.  A construction handing
    ``None`` adds nothing.
    """
    roots = _tree(
        tmp_path,
        buffers=_TWO_BUFFERS,
        wf=_ANY_HOLDER,
        server="from pkg.buffers import TaskBuffer\nfrom pkg.wf import Interface\n\ndef serve(tb: TaskBuffer):\n    return Interface(tb)\n",
        jedi=(
            "from pkg.buffers import JediTaskBuffer\nfrom pkg.wf import Interface\n\n"
            "def watch(tb: JediTaskBuffer):\n    return Interface(tb)\n\n"
            "def empty():\n    return Interface(None)\n"
        ),
    )
    calls = _calls(roots)

    placed = _placed(calls, "wf", "run", "self.tbif.update")

    assert sorted((t.cls.name, t.func.name) for t in placed.targets) == [
        ("JediTaskBuffer", "update"),
        ("TaskBuffer", "update"),
    ]
    assert placed.unplaced == ""


def test_a_parameter_declared_any_says_nothing_where_a_call_hands_what_is_not_declared(tmp_path):
    """One undeclared value, no call at all, or a cycle of ``Any`` parameters: the class is not read, not guessed.

    The daemons' ``main(tbuf: Any)`` is called by the name a configuration
    gives ``importlib``: no call in the corpus says what it is handed.
    """
    roots = _tree(
        tmp_path,
        buffers=_TWO_BUFFERS,
        wf=_ANY_HOLDER,
        server=(
            "from pkg.buffers import TaskBuffer\nfrom pkg.wf import Interface\n\n"
            "def serve(tb: TaskBuffer):\n    return Interface(tb)\n\n"
            "def other(tb):\n    return Interface(tb)\n"
        ),
        daemon="from typing import Any\n\ndef main(tbuf: Any = None):\n    return tbuf.update(1)\n",
        loop=(
            "from typing import Any\n\n"
            "def ping(x: Any):\n    x.update(1)\n    return pong(x)\n\n"
            "def pong(y: Any):\n    return ping(y)\n"
        ),
    )
    calls = _calls(roots)

    for file, func, call in (("wf", "run", "self.tbif.update"), ("daemon", "main", "tbuf.update"), ("loop", "ping", "x.update")):
        placed = _placed(calls, file, func, call)
        assert placed.targets == ()
        assert placed.unplaced == calls_mod.UNPLACED_RECEIVER


def test_an_alias_of_any_and_an_optional_any_are_any(tmp_path):
    """``TaskBufferLike: TypeAlias = Any`` -- the alias PanDA writes where it leaves a parameter open on purpose."""
    roots = _tree(
        tmp_path,
        buffers=_TWO_BUFFERS,
        like="from typing import Any, TypeAlias\n\nTaskBufferLike: TypeAlias = Any\n",
        run=(
            "from typing import Any, Optional\nfrom pkg.like import TaskBufferLike\n\n"
            "def run(tbuf: TaskBufferLike = None):\n    return tbuf.update(1)\n\n"
            "def handle(tb: Optional[Any]):\n    return tb.update(2)\n\n"
            "def other(tb: Any | None):\n    return tb.update(3)\n"
        ),
        caller=(
            "from pkg.buffers import TaskBuffer\nfrom pkg.run import handle, other, run\n\n"
            "def go(tb: TaskBuffer):\n    run(tbuf=tb)\n    handle(tb)\n    other(tb)\n"
        ),
    )
    calls = _calls(roots)

    for func, call in (("run", "tbuf.update"), ("handle", "tb.update"), ("other", "tb.update")):
        # A TaskBuffer handed in can be a JediTaskBuffer, which has its own update.
        landed = [
            (one.cls.name, one.func.name, [cls.name for _file, cls in one.bound])
            for one in _placed(calls, "run", func, call).targets
        ]
        assert landed == [("TaskBuffer", "update", ["TaskBuffer"]), ("JediTaskBuffer", "update", ["JediTaskBuffer"])]


def test_a_module_instance_is_what_the_module_constructs(tmp_path):
    """``taskBuffer = TaskBuffer()`` and ``rucioAPI = RucioAPI()`` are what daemons import."""
    roots = _tree(
        tmp_path,
        ddm="class RucioAPI:\n    def register(self, name):\n        return name\n\nrucioAPI = RucioAPI()\n",
        m="from pkg.ddm import rucioAPI\n\ndef f():\n    return rucioAPI.register('x')\n",
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "f", "rucioAPI.register").targets

    assert (target.cls.name, target.func.name) == ("RucioAPI", "register")


def test_a_with_binding_is_the_element_its_context_manager_yields(tmp_path):
    """``with self.proxyPool.get() as proxy`` is a ``DBProxy``, not an iterator."""
    roots = _tree(
        tmp_path,
        proxy="class DBProxy:\n    def peek(self, i):\n        return i\n",
        pool='''\
from typing import Iterator
from pkg import proxy as DBProxy

class Pool:
    def get(self) -> Iterator["DBProxy.DBProxy"]:
        yield DBProxy.DBProxy()
''',
        m='''\
from pkg.pool import Pool

class Buffer:
    def __init__(self, pool: Pool):
        self.proxyPool = pool

    def peek(self, i):
        with self.proxyPool.get() as proxy:
            return proxy.peek(i)
''',
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "peek", "proxy.peek").targets

    assert target.cls.name == "DBProxy"


def test_a_facade_that_forwards_every_call_is_said_to_and_not_guessed_through(tmp_path):
    roots = _tree(
        tmp_path,
        m='''\
from typing import Any

class Interface:
    def __getattr__(self, name: str) -> Any:
        return getattr(self.remote, name)

def f(tb: Interface):
    return tb.getPandaIDs(1)
''',
    )
    calls = _calls(roots)

    placed = _placed(calls, "m", "f", "tb.getPandaIDs")

    assert placed.unplaced == calls_mod.UNPLACED_FORWARDED


def test_a_base_class_read_off_by_name_is_a_method_of_that_class(tmp_path):
    roots = _tree(
        tmp_path,
        m='''\
class Base:
    def __init__(self, x):
        self.x = x

class Child(Base):
    def __init__(self, x):
        Base.__init__(self, x)
''',
    )
    calls = _calls(roots)

    tree = calls.types.tree("pkg/m.py")
    child = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Child")
    init = child.body[0]
    (target,) = calls.callees("pkg/m.py", init, _call_in(init, "Base.__init__")).targets

    assert target.cls.name == "Base"


_SPELLED = {
    "m": '''\
class Base:
    def __init__(self, x):
        self.x = x

    def helper(self, y):
        return y

class Chained(Base):
    def __init__(self, x):
        super().__init__(x)

class Named(Base):
    def __init__(self, x):
        Base.__init__(self, x)
        Base.helper(self, 1)

class Plain(Base):
    pass

def helper_function(z):
    return z

Rebound = Base
''',
    "u": '''\
from pkg.m import Base as Aliased, Plain, Chained, Rebound, helper_function as hf

def build(x):
    Aliased(x)
    Plain(x)
    Chained(x)
    Rebound(x)
    hf(x)
''',
}


def test_the_callers_of_a_constructor_are_every_spelling_that_lands_there(tmp_path):
    """The chain from a subclass, a subclass with no ``__init__`` of its own, and every alias -- not ``Chained(x)``."""
    calls = _calls(_tree(tmp_path, **_SPELLED))

    sites = calls.callers(_method(calls, "m", "Base", "__init__"))

    assert sorted(f"{site.file}:{ast.unparse(site.call.func)}" for site in sites) == [
        "pkg/m.py:Base.__init__",
        "pkg/m.py:super().__init__",
        "pkg/u.py:Aliased",
        "pkg/u.py:Plain",
        "pkg/u.py:Rebound",
    ]
    assert calls.missed(_method(calls, "m", "Base", "__init__")) == []


def test_every_call_placed_at_a_function_is_among_its_callers(tmp_path):
    """The consistency the census holds the corpus to: ``callees`` and ``callers`` read the same calls."""
    calls = _calls(_tree(tmp_path, **_SPELLED))

    lacking = [
        f"{site.file}:{site.call.lineno} {ast.unparse(site.call.func)} -> {target.owner}"
        for sites in calls.every_call().values()
        for site in sites
        for target in calls.callees(site.file, site.func, site.call).targets
        if not any(one.call is site.call for one in calls.callers(target))
    ]

    assert lacking == []
    function = calls.callers(calls_mod.Target("pkg/m.py", _function(calls, "m", "helper_function"), None))
    assert [ast.unparse(site.call.func) for site in function] == ["hf"]


def test_an_unplaced_init_call_is_missed_by_a_constructor_only_in_its_subclasses(tmp_path):
    """``other.__init__(self)`` in an unrelated class is not the chain to ``Base``; in a subclass it may be."""
    calls = _calls(
        _tree(
            tmp_path,
            m='''\
class Base:
    def __init__(self, x):
        self.x = x

class Sub(Base):
    def __init__(self, x, other):
        other.__init__(self, x)

class Elsewhere:
    def __init__(self, other):
        other.__init__(self)
''',
        )
    )

    assert calls.missed(_method(calls, "m", "Base", "__init__")) == [
        "Base: 1 call(s) by its name not placed -- the receiver's class is not declared (other 1)"
    ]



def test_a_class_a_builtin_holds_none_of_is_not_read_as_a_value(tmp_path):
    """``hasattr(Probed, name)``, ``getattr(Probed, name)`` and ``str(Named)`` read the class and hold none of it
    (:func:`callfacts.builds_nothing`): reached from outside.  ``getattr(x, name, Kept)`` may be ``Kept``."""
    calls = _calls(
        _tree(
            tmp_path,
            m='''\
class Probed:
    def __init__(self, job):
        self.job = job

class Named:
    def __init__(self, job):
        self.job = job

class Kept:
    def __init__(self, job):
        self.job = job

def look(x, name):
    if hasattr(Probed, name):
        return getattr(Probed, name)
    print(str(Named))
    return getattr(x, name, Kept)
''',
        )
    )

    for name in ("Probed", "Named"):
        assert calls.missed(_method(calls, "m", name, "__init__")) == [
            f"{name}: no call in the corpus names it -- reached from outside"
        ]
    assert calls.missed(_method(calls, "m", "Kept", "__init__")) == [
        "Kept: no call in the corpus names it; the class is read as a value at pkg/m.py:17, "
        "and a call of that value may build one"
    ]

def test_super_lands_at_the_next_class_in_the_order_of_every_object_it_runs_on(tmp_path):
    """A mixin's ``super().__init__`` reaches its base on its own and the next mixin on a class with both."""
    calls = _calls(
        _tree(
            tmp_path,
            m='''\
class Base:
    def __init__(self, log):
        self.log = log

class First(Base):
    def __init__(self, log):
        super().__init__(log)

class Second(Base):
    def __init__(self, log):
        super().__init__(log)

class Proxy(First, Second):
    def __init__(self):
        super().__init__("logger")
''',
        )
    )
    first = _method(calls, "m", "First", "__init__")
    chain = _call_in(first.func, "super().__init__")

    assert _where(calls.callees("pkg/m.py", first.func, chain)) == [("Base", "__init__"), ("Second", "__init__")]
    second = _method(calls, "m", "Second", "__init__")
    assert [site.call for site in calls.callers(second)] == [chain]
    assert calls.missed(second) == []
    proxy = _method(calls, "m", "Proxy", "__init__")
    assert _where(calls.callees("pkg/m.py", proxy.func, _call_in(proxy.func, "super().__init__"))) == [
        ("First", "__init__")
    ]


_BOUND_OTHERWISE = '''\
class FileSpec:
    def check(self):
        pass

class Site:
    def check(self):
        pass

class Job:
    Files: list[FileSpec]

def pair() -> tuple[Job, Site]:
    return Job(), Site()

def run(job: Job, sites: dict[str, Site]):
    for f in job.Files:
        f.check()
    for name, site in sites.items():
        site.check()
    j, s = pair()
    s.check()

def mixed(x):
    spec = Site()
    for spec in x:
        pass
    spec.check()

def outer():
    tb = Site()
    def inner():
        tb = FileSpec()
        return tb
    tb.check()

class Mapper:
    specs: dict[str, Site]

    def load(self, raw: dict):
        for name, spec in raw.items():
            pass
        spec = self.specs["x"]
        spec.check()
'''


def test_a_name_a_loop_an_unpacking_or_a_nested_scope_binds_is_read_by_the_declarations(tmp_path):
    """``for f in job.Files`` is a ``FileSpec``; a loop over an undeclared ``x`` says nothing of ``spec``; ``inner``'s ``tb`` is not ``outer``'s."""
    calls = _calls(_tree(tmp_path, m=_BOUND_OTHERWISE))

    def placed(owner, text):
        func = _function(calls, "m", owner)
        held = calls.callees("pkg/m.py", func, _call_in(func, text))
        return _where(held), held.unplaced

    assert placed("run", "f.check") == ([("FileSpec", "check")], "")
    assert placed("run", "site.check") == ([("Site", "check")], "")
    assert placed("run", "s.check") == ([("Site", "check")], "")
    # A loop over an undeclared ``x`` adds nothing and takes nothing from what ``spec = Site()`` says.
    assert placed("mixed", "spec.check") == ([("Site", "check")], "")
    assert placed("outer", "tb.check") == ([("Site", "check")], "")
    # ``spec`` is a ``Site`` where it is assigned; the loop over a bare ``dict`` says nothing.
    assert placed("load", "spec.check") == ([("Site", "check")], "")


def test_a_call_in_a_modules_own_body_is_a_caller_and_the_end_of_its_routes(tmp_path):
    """``g(1)`` at import and under ``__main__``: callers after the functions' calls, the end of every chain."""
    calls = _calls(
        _tree(
            tmp_path,
            m='''\
def g(x):
    return x

def f():
    g(2)

g(1)

if __name__ == "__main__":
    g(x=3)
''',
        )
    )
    g = calls_mod.Target("pkg/m.py", _function(calls, "m", "g"), None)

    sites = calls.callers(g)

    assert [(site.in_module, site.owner, site.call.lineno) for site in sites] == [
        (False, "pkg/m.py::f", 5),
        (True, "pkg/m.py::module-scope", 7),
        (True, "pkg/m.py::module-scope", 10),
    ]
    assert calls.missed(g) == []
    assert calls.called_from(g) == ["pkg/m.py:10", "pkg/m.py:5", "pkg/m.py:7"]
    assert [route.chain for route in calls.routes(g)[0]] == [("pkg/m.py:5",), ("pkg/m.py:7",), ("pkg/m.py:10",)]
    assert calls.handed_constants(g, {"x"}) == [(("pkg/m.py:5",), {"x": 2}), (("pkg/m.py:7",), {"x": 1}), (("pkg/m.py:10",), {"x": 3})]
    f = calls_mod.Target("pkg/m.py", _function(calls, "m", "f"), None)
    assert calls.missed(f) == ["f: no call in the corpus names it -- reached from outside"]


def test_a_test_scripts_calls_are_not_callers_by_the_rule_the_build_leaves_tests_out_with(tmp_path):
    """``jeditest/`` and ``*_test.py`` are test code to the build, so their calls are no function's callers."""
    roots = _tree(
        tmp_path,
        m="def g(x):\n    return x\n\ng(1)\n",
        pcwl_test="from pkg.m import g\n\ng(2)\n",
    )
    (roots["pkg"] / "jeditest").mkdir()
    (roots["pkg"] / "jeditest" / "run.py").write_text("from pkg.m import g\n\ng(3)\n")
    calls = _calls(roots)

    assert "pkg/jeditest/run.py" not in calls.types.corpus_files()
    assert [site.file for site in calls.callers(calls_mod.Target("pkg/m.py", _function(calls, "m", "g"), None))] == [
        "pkg/m.py"
    ]


def test_a_call_in_a_modules_own_body_on_an_imported_instance_is_placed_through_the_import(tmp_path):
    """``taskBuffer.init(...)`` at the top of a server module, on the ``taskBuffer`` another module builds."""
    calls = _calls(
        _tree(
            tmp_path,
            tb="class TaskBuffer:\n    def init(self, dbhost):\n        self.dbhost = dbhost\n\ntaskBuffer = TaskBuffer()\n",
            server="from pkg.tb import taskBuffer\n\ntaskBuffer.init(\"host\")\n",
        )
    )
    init = _method(calls, "tb", "TaskBuffer", "init")

    assert [(site.owner, site.call.lineno) for site in calls.callers(init)] == [("pkg/server.py::module-scope", 3)]
    assert calls.missed(init) == []


def test_a_constructor_no_call_names_is_not_said_reached_from_outside_where_its_class_is_held_as_a_value(tmp_path):
    """``cls = Plugin`` ... ``cls(job)`` builds one, and is placed there -- open,
    since a caller may hand ``make`` another class.  A class handed to a function
    that builds it is read as a value a call may build from.  A class only tested
    with ``isinstance`` is reached from outside."""
    calls = _calls(
        _tree(
            tmp_path,
            m='''\
class Plugin:
    def __init__(self, job):
        self.job = job

class Handed:
    def __init__(self, job):
        self.job = job

class Tested:
    def __init__(self, job):
        self.job = job

def make(job, cls=None):
    if cls is None:
        cls = Plugin
    return cls(job)

def build(kind, job):
    return kind(job)

def hand(job):
    return build(Handed, job)

def check(x: Tested) -> bool:
    return isinstance(x, Tested)
''',
        )
    )
    plugin = _method(calls, "m", "Plugin", "__init__")

    (site,) = calls.callers(plugin)
    assert (site.call.lineno, calls.opened(site)) == (16, calls_mod.UNPLACED_OPEN)
    assert calls.missed(plugin) == []
    assert calls.missed(_method(calls, "m", "Handed", "__init__")) == [
        "Handed: no call in the corpus names it; the class is read as a value at pkg/m.py:22, "
        "and a call of that value may build one"
    ]
    assert calls.missed(_method(calls, "m", "Tested", "__init__")) == [
        "Tested: no call in the corpus names it -- reached from outside"
    ]


def test_a_call_binds_positional_keyword_and_default_arguments(tmp_path):
    roots = _tree(
        tmp_path,
        m='''\
class Proxy:
    def lock(self, limit, states, labels, only=False, *, sites=()):
        return limit

def f(proxy: Proxy, t):
    proxy.lock(t, ["activated"], labels=["managed"])
''',
    )
    calls = _calls(roots)
    func = _function(calls, "m", "f")
    call = _call_in(func, "proxy.lock")
    (target,) = calls.callees("pkg/m.py", func, call).targets

    bound = {name: ast.unparse(value) if value is not None else None for name, value in calls_mod.bind(call, target).items()}

    assert bound == {
        "limit": "t",
        "states": "['activated']",
        "labels": "['managed']",
        "only": "False",
        "sites": "()",
    }


def test_a_method_read_off_its_class_is_handed_its_object_as_the_first_argument(tmp_path):
    """``Base.extract(self, 42)`` hands ``self`` to ``self`` and 42 to ``task_id``; a classmethod still takes its class."""
    roots = _tree(
        tmp_path,
        m='''\
class Base:
    def extract(self, task_id, label=None):
        return task_id

    @classmethod
    def make(cls, task_id):
        return task_id

class Refiner(Base):
    def run(self, obj: Base):
        Base.extract(self, 42)
        obj.extract(7)
        Base.make(9)
''',
    )
    calls = _calls(roots)
    func = _function(calls, "m", "run")

    def handed(text):
        call = _call_in(func, text)
        placed = calls.callees("pkg/m.py", func, call)
        (target,) = placed.targets
        bound = calls_mod.bind(call, target, placed.on_class)
        return (
            placed.on_class,
            {name: ast.unparse(value) if value is not None else None for name, value in bound.items()},
            calls_mod.said(call, target, placed.on_class),
        )

    assert handed("Base.extract") == (True, {"self": "self", "task_id": "42", "label": "None"}, {"self", "task_id"})
    assert handed("obj.extract") == (False, {"task_id": "7", "label": "None"}, {"task_id"})
    assert handed("Base.make") == (True, {"task_id": "9"}, {"task_id"})
    site = calls_mod.CallSite("pkg/m.py", func, _call_in(func, "Base.extract"))
    assert calls.handed(site, calls.callees(site.file, func, site.call).targets[0])["task_id"].value == 42


def test_a_spread_argument_leaves_what_it_could_fill_unsaid(tmp_path):
    roots = _tree(
        tmp_path,
        m="def g(a, b=1):\n    return a\n\ndef f(args):\n    return g(*args)\n",
    )
    calls = _calls(roots)
    func = _function(calls, "m", "f")
    call = _call_in(func, "g")
    (target,) = calls.callees("pkg/m.py", func, call).targets

    assert calls_mod.bind(call, target) == {"a": None, "b": None}


def test_a_kwargs_parameter_holds_the_keywords_no_named_parameter_takes(tmp_path):
    """``self.adder_plugin_class(self.job, taskBuffer=..., logger=...)`` into ``__init__(self, job, **params)``:
    ``params`` holds a dict of the keywords, its keys constant, one node per call and function, at the call and in it;
    empty where there are none, unknown where the call spreads a ``**``."""
    roots = _tree(
        tmp_path,
        m='''\
def g(a, *, b=1, **rest):
    return rest

def named(x):
    g(1, b=2, c=x, d="y")

def plain():
    g(2)

def spread(more):
    g(3, **more)
''',
    )
    calls = _calls(roots)

    def bound(owner):
        func = _function(calls, "m", owner)
        call = _call_in(func, "g")
        (target,) = calls.callees("pkg/m.py", func, call).targets
        return call, target, calls_mod.bind(call, target)

    call, target, got = bound("named")
    rest = got["rest"]
    assert isinstance(rest, ast.Dict)
    assert ast.unparse(rest) == "{'c': x, 'd': 'y'}"
    assert (ast.unparse(got["a"]), ast.unparse(got["b"])) == ("1", "2")
    assert rest.parent is call  # type: ignore[attr-defined]
    assert (rest.lineno, rest.col_offset) == (call.lineno, call.col_offset)
    assert calls_mod.bind(call, target)["rest"] is rest
    assert ast.unparse(bound("plain")[2]["rest"]) == "{}"
    assert bound("spread")[2]["rest"] is None


def test_what_a_function_returns_is_every_return_in_its_own_body(tmp_path):
    roots = _tree(
        tmp_path,
        m='''\
def f(x):
    def inner():
        return "not mine"
    if x:
        return "a", 1
    return
''',
    )
    calls = _calls(roots)

    returned = [ast.unparse(value) for value in calls_mod.returns(_function(calls, "m", "f"))]

    assert returned == ["('a', 1)", "None"]


def test_a_method_that_sets_a_field_is_a_write_of_it(tmp_path):
    """``set_fatal()`` is ``status_code = self.rc_fatal`` at the call that makes it."""
    roots = _tree(
        tmp_path,
        m='''\
class Result:
    def __init__(self):
        self.rc_fatal = 2
        self.status_code = 0

    def set_fatal(self):
        self.status_code = self.rc_fatal

    def fail_hard(self):
        self.set_fatal()
        self.errors.append("hard")
''',
    )
    calls = _calls(roots)
    cls_file, cls = calls.types.class_named("pkg/m.py", ast.Name(id="Result", ctx=ast.Load()))
    target = calls_mod.Target("pkg/m.py", _function(calls, "m", "fail_hard"), cls)

    writes = [(field, ast.unparse(value)) for field, value, _site, _where in calls.writes(target)]

    assert writes == [("status_code", "self.rc_fatal"), ("errors", "'hard'")]


def test_the_callers_of_a_function_are_the_calls_placed_there_and_no_others(tmp_path):
    """A name is how the candidates are found, never how they are kept."""
    roots = _tree(
        tmp_path,
        a="class A:\n    def run(self):\n        return 1\n",
        b="class B:\n    def run(self):\n        return 2\n",
        m='''\
from pkg.a import A
from pkg.b import B

def f(one: A, two: B, other):
    one.run()
    two.run()
    other.run()
''',
    )
    calls = _calls(roots)
    file, cls = calls.types.class_named("pkg/a.py", ast.Name(id="A", ctx=ast.Load()))
    run = next(node for node in cls.body if isinstance(node, ast.FunctionDef))

    sites = calls.callers(calls_mod.Target(file, run, cls))

    assert [ast.unparse(site.call.func) for site in sites] == ["one.run"]


def test_a_function_is_what_its_return_annotation_says_it_returns(tmp_path):
    """``get_task_utils_module(self)``, declared ``-> TaskUtilsModule``."""
    roots = _tree(
        tmp_path,
        utils='''\
class TaskUtilsModule:
    def getScout(self, task_id):
        return task_id


def get_task_utils_module(base) -> TaskUtilsModule:
    return base.get_composite_module("task_utils")
''',
        m="from pkg.utils import get_task_utils_module\n\ndef f(self, t):\n    return get_task_utils_module(self).getScout(t)\n",
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "f", "get_task_utils_module(self).getScout").targets

    assert (target.cls.name, target.func.name) == ("TaskUtilsModule", "getScout")


def test_a_module_instance_declared_with_an_annotation_is_of_that_class(tmp_path):
    """``global_task_buffer: TaskBuffer = None``: the annotation, not the placeholder."""
    roots = _tree(
        tmp_path,
        tb="class TaskBuffer:\n    def peek(self, i):\n        return i\n",
        m="from pkg.tb import TaskBuffer\n\nglobal_task_buffer: TaskBuffer = None\n\ndef f():\n    return global_task_buffer.peek(1)\n",
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "f", "global_task_buffer.peek").targets

    assert target.cls.name == "TaskBuffer"


def test_an_item_of_a_declared_container_is_of_its_element_class_through_an_alias(tmp_path):
    """``target = self.nuclei`` then ``target[name].add(...)``, with
    ``self.nuclei: dict[str, NucleusSpec]``."""
    roots = _tree(
        tmp_path,
        nucleus="class NucleusSpec:\n    def add(self, site):\n        return site\n",
        m='''\
from pkg.nucleus import NucleusSpec


class SiteMapper:
    def __init__(self):
        self.nuclei: dict[str, NucleusSpec] = {}

    def collect(self, name, site):
        target = self.nuclei
        target[name].add(site)
''',
    )
    calls = _calls(roots)

    (target,) = _placed(calls, "m", "collect", "target[name].add").targets

    assert target.cls.name == "NucleusSpec"


def test_a_name_rebound_from_names_rebound_many_times_is_read_once_per_depth(tmp_path):
    """Each name read once, not once per path to it.

    ``JobGenerator`` rebinds locals from calls on locals that are themselves
    rebound, and reading every assignment of every name afresh made one
    receiver cost the product of their counts -- a census stopped in one file
    for hours.  Five names, six assignments each: the answer is unchanged and
    the reading is linear in them.
    """
    chain = ["def run(n0: Spec):"]
    for level in range(1, 5):
        chain += [f"    n{level} = n{level - 1}.step()"] * 6
    chain.append("    return n4.step()")
    roots = _tree(
        tmp_path,
        m="class Spec:\n    def step(self) -> 'Spec':\n        return self\n\n\n"
        + "\n".join(chain)
        + "\n",
    )
    calls = _calls(roots)
    types = calls.types
    asked = []
    read = types.of_expression

    def counted(*args, **kwargs):
        asked.append(args)
        return read(*args, **kwargs)

    types.of_expression = counted
    func = _function(calls, "m", "run")
    returned = next(node for node in ast.walk(func) if isinstance(node, ast.Return))

    (target,) = calls.callees("pkg/m.py", func, returned.value).targets

    assert target.cls.name == "Spec"
    assert len(asked) < 100


# -- statements and binds read through calls (``sql.across_calls``) ---------


def _runs(calls, file, name):
    from bamboo.codemap.panda import sql

    func = _function(calls, file, name)
    with sql.across_calls(calls):
        return func, sql.executions(func)


def test_an_in_list_helper_is_read_as_one_bind_holding_the_list(tmp_path):
    from bamboo.codemap.panda import sql

    roots = _tree(
        tmp_path,
        db=(
            "def lock(cur, statList):\n"
            "    varMap = {}\n"
            "    sql = 'SELECT PandaID FROM jobsActive4 WHERE a=1 '\n"
            "    names, stat_map = get_sql_IN_bind_variables(statList, prefix=':stat')\n"
            "    sql += f'AND jobStatus IN ({names}) '\n"
            "    varMap.update(stat_map)\n"
            "    cur.execute(sql, varMap)\n"
        ),
    )
    calls = _calls(roots)
    func, runs = _runs(calls, "db", "lock")

    (run,) = runs
    assert "jobStatus IN (:stat__in)" in run.sql
    assert run.unresolved == ()
    (bind,) = sql.bound_values(func, "varMap", ":stat__in")
    assert ast.unparse(bind.value) == "statList"


def test_a_value_is_settled_through_the_list_a_caller_hands_the_parameter(tmp_path):
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db="def lock(statList):\n    return statList\n",
        tb="from pkg.db import lock\n\ndef forward(stats):\n    return lock(stats)\n",
        main="from pkg.tb import forward\n\ndef run():\n    forward(['activated', 'throttled'])\n",
    )
    calls = _calls(roots)
    func = _function(calls, "db", "lock")
    settle = values.handed(values.resolver(), calls)

    found = settle(ast.Name(id="statList"), func, "pkg/db.py")

    assert sorted(one.value for one in found) == ["activated", "throttled"]
    assert {one.via for one in found} == {("pkg/tb.py:4", "pkg/main.py:4")}


def test_a_value_a_test_around_the_read_rules_out_is_not_handed_there(tmp_path):
    """``getEventRanges`` binds ``:datasetID`` under ``if segment_id is not None:``; a call handing None never runs it."""
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db=(
            "def get(segment_id):\n"
            "    vm = {}\n"
            "    if segment_id is not None:\n"
            "        vm[':datasetID'] = segment_id\n"
            "    return vm\n"
        ),
        tb="from pkg.db import get\n\ndef forward(segment_id):\n    return get(segment_id)\n",
        main=(
            "from pkg.db import get\n"
            "from pkg.tb import forward\n"
            "\n"
            "def run():\n"
            "    get(None)\n"
            "    forward(None)\n"
            "    get(7)\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "get")
    settle = values.handed(values.resolver(), calls)
    (read,) = [
        node.value for node in ast.walk(func) if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)
    ]

    found = settle(read, func, "pkg/db.py")

    assert [(one.value, one.via) for one in found] == [("7", ("pkg/main.py:7",))]
    # Where nothing tests it, every call's value is the parameter's.
    assert sorted(one.value for one in settle(ast.Name(id="segment_id"), func, "pkg/db.py")) == ["7", "None", "None"]


def test_a_call_handing_a_flag_says_what_the_statement_refuses_and_requires_there(tmp_path):
    """``copyArchive`` hands ``lockJobsForReassign`` ``onlyReassignable=True`` at two calls of four.

    Only there is ``relocationFlag=2`` refused -- the statement's own reading,
    over every call, cannot say it -- and only there is the test required.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def lock(cur, status, onlyReassignable):\n"
        "    varMap = {':status': status, ':relocationFlag': 2}\n"
        "    sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus=:status '\n"
        "    if onlyReassignable:\n"
        "        sql += 'AND (relocationFlag IS NULL OR relocationFlag<>:relocationFlag) '\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = "from pkg.db import lock\n\ndef run(cur):\n    lock(cur, 'defined', False)\n    lock(cur, 'activated', True)\n"
    roots = _tree(tmp_path, db=db, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", db), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    # Over every call the test is appended on some paths only: neither
    # refused nor required.
    assert statement.refuses == frozenset()
    assert statement.conditions == []
    assert statement.callers_complete and statement.callers_stop == ()
    unreassignable, reassignable = statement.call_readings
    assert (unreassignable.chain, unreassignable.constants) == (["pkg/main.py:4"], {"onlyReassignable": "False"})
    assert (unreassignable.selects, unreassignable.excludes, unreassignable.refuses, unreassignable.condition_trees) == (
        ["jobsDefined4.jobStatus=defined"], [], [], []
    )
    assert (reassignable.chain, reassignable.constants) == (["pkg/main.py:5"], {"onlyReassignable": "True"})
    assert (reassignable.selects, reassignable.refuses, reassignable.restricts) == (
        ["jobsDefined4.jobStatus=activated"], ["jobsDefined4.relocationFlag=2"], ["jobsDefined4.jobStatus=activated"]
    )
    assert [one.entry for one in reassignable.condition_trees] == [
        "relocationFlag IS NULL OR relocationFlag<>:relocationFlag@2"
    ]


def test_a_route_handing_a_value_not_known_names_no_value_of_the_bind_it_fills(tmp_path):
    """``prepareTasksToBeFinished_JEDI`` fills ``:prodSourceLabel`` with the label handed, or ``'managed'`` where none
    is.  A route handing a label read at run time -- PostProcessor's loop over its configured labels -- holds any
    label: it restricts the rows to no value, as the statement's own reading says, and not to the literal alone.  A
    route handing a constant does restrict them to it."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def prepare(cur, label):\n"
        "    varMap = {}\n"
        "    if label:\n"
        "        varMap[':label'] = label\n"
        "    else:\n"
        "        varMap[':label'] = 'managed'\n"
        "    sql = 'SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks WHERE prodSourceLabel=:label'\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = (
        "from pkg.db import prepare\n\n"
        "def run(cur, labels):\n"
        "    for label in labels:\n"
        "        prepare(cur, label)\n"
        "    prepare(cur, 'user')\n"
    )
    roots = _tree(tmp_path, db=db, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", db), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    assert [pair for pair in statement.restricts if pair[0].endswith(".prodSourceLabel")] == []
    by_chain = {tuple(one.chain): one for one in statement.call_readings}
    looped, constant = by_chain[("pkg/main.py:5",)], by_chain[("pkg/main.py:6",)]
    assert looped.as_statement
    assert (looped.restricts, looped.selects) == ([], [])
    assert not constant.as_statement
    assert constant.restricts == ["JEDI_Tasks.prodSourceLabel=user"]


def test_a_bind_written_again_with_a_value_not_settled_restricts_the_rows_to_no_value(tmp_path):
    """``getOutputFiles_JEDI`` binds ``:type1`` to ``'output'``, then under its flags to ``'trn_' + varMap[':type1']``
    and the like: the rows are not ``output`` ones alone, and the literal is not every value of the bind.  A bind
    written again with another literal restricts the rows to both."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def outputs(cur, merging):\n"
        "    varMap = {}\n"
        "    varMap[':type'] = 'output'\n"
        "    if merging:\n"
        "        varMap[':type'] = 'trn_' + varMap[':type']\n"
        "    sql = 'SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE type=:type'\n"
        "    cur.execute(sql, varMap)\n"
        "\n"
        "def statuses(cur, late):\n"
        "    varMap = {}\n"
        "    varMap[':status'] = 'ready'\n"
        "    if late:\n"
        "        varMap[':status'] = 'pending'\n"
        "    sql = 'SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks WHERE status=:status'\n"
        "    cur.execute(sql, varMap)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    by_owner = {owner.rsplit("::", 1)[-1]: statement for (owner, _line), statement in side.statements.items()}
    assert sorted(by_owner["outputs"].restricts) == []
    assert sorted(by_owner["statuses"].restricts) == [("JEDI_Tasks.status", "pending"), ("JEDI_Tasks.status", "ready")]


def test_a_call_placed_nowhere_is_on_no_route_naming_a_placed_call_past_it(tmp_path):
    """``getConfigValue`` is reached through ``TaskBuffer.getConfigValue``, and calls by either name on an object of no
    known class are placed nowhere: neither function's calls are all known.  Those calls are not the route through a
    placed call: ``AtlasAnalJobBroker``'s handing ``'analy_eval'`` restricts the rows to it.  The run-time vo it hands
    is no value on its route, and the statement's own reading, every run any call makes, names none."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def get(cur, component, key, app, vo):\n"
        "    varMap = {':component': component, ':key': key, ':app': app}\n"
        "    sql = 'SELECT value FROM ATLAS_PANDA.CONFIG WHERE component=:component AND key=:key AND app=:app'\n"
        "    if vo:\n"
        "        varMap[':vo'] = vo\n"
        "        sql += ' AND (vo=:vo or vo IS NULL)'\n"
        "    cur.execute(sql, varMap)\n"
    )
    fwd = (
        "from pkg.db import get\n\n"
        "def get_value(cur, component, key, app='pandaserver', vo=None):\n"
        "    return get(cur, component, key, app, vo)\n"
    )
    main = (
        "from pkg.fwd import get_value\n\n"
        "def run(cur, spec):\n"
        "    get_value(cur, 'analy_eval', 'THRESHOLD', 'pandaserver', spec.vo)\n"
        "    get_value(cur, 'jobbroker', 'LIMIT', 'jedi', 'atlas')\n\n"
        "def other(cur, thing):\n"
        "    thing.get_value(cur, 'misc', 'K')\n"
        "    thing.get(cur, 'misc', 'K', 'jedi', None)\n"
    )
    roots = _tree(tmp_path, db=db, fwd=fwd, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", db), ("fwd", fwd), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    assert statement.restricts == frozenset()
    by_chain = {tuple(one.chain): one for one in statement.call_readings}
    analysis, broker = by_chain[("pkg/fwd.py:4", "pkg/main.py:4")], by_chain[("pkg/fwd.py:4", "pkg/main.py:5")]
    assert analysis.restricts == ["CONFIG.app=pandaserver", "CONFIG.component=analy_eval", "CONFIG.key=THRESHOLD"]
    assert analysis.selects == analysis.restricts
    assert broker.selects == ["CONFIG.app=jedi", "CONFIG.component=jobbroker", "CONFIG.key=LIMIT", "CONFIG.vo=atlas"]


def test_a_route_reading_as_the_statement_says_so_and_one_settling_more_does_not(tmp_path):
    """Each route is read in full and compared with the statement, field by field off the model.

    The two calls of ``scan`` hand the same flag and nothing else, and read
    as the statement does.  The two of ``lock`` hand time limits of their own:
    the statement waits for the parameter, each route settles it, and so
    neither reads as the statement -- though no constant differs.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import CALL_READING_ROUTE, CallReading, SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def scan(cur, active):\n"
        "    sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s'\n"
        "    varMap = {':s': 'running'}\n"
        "    cur.execute(sql, varMap)\n"
        "\n"
        "def lock(cur, minutes):\n"
        "    sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s AND modificationTime<:t'\n"
        "    varMap = {':s': 'running', ':t': naive_utcnow() - datetime.timedelta(minutes=minutes)}\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = (
        "from pkg.db import lock, scan\n\n"
        "def run(cur):\n    scan(cur, True)\n    scan(cur, True)\n    lock(cur, 30)\n    lock(cur, 60)\n"
    )
    roots = _tree(tmp_path, db=db, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", db), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    scanned = next(one for (owner, _line), one in side.statements.items() if owner.endswith("::scan"))
    locked = next(one for (owner, _line), one in side.statements.items() if owner.endswith("::lock"))
    assert [one.as_statement for one in scanned.call_readings] == [True, True]
    # A record reading as the statement carries nothing; expanded, it is the statement.
    assert all(one.selects == [] for one in scanned.call_readings)
    assert sorted(f"{s}={v}" for s, v in scanned.selects) == ["jobsActive4.jobStatus=running"]
    assert [one.as_statement for one in locked.call_readings] == [False, False]
    offsets = [
        one.condition_trees[0].tree.items[0].items[0].values[0].offset_seconds for one in locked.call_readings
    ]
    assert offsets == [-1800.0, -3600.0]
    (statement_tree,) = locked.condition_trees
    assert statement_tree.tree.items[0].items[0].values[0].needs == ["lock.minutes"]
    # The comparison is every field of the model but the route's own: one
    # added later is compared without anyone listing it.
    compared = {name for name in CallReading.model_fields if name not in CALL_READING_ROUTE}
    assert compared == {"tables", "selects", "excludes", "consults", "refuses", "restricts", "condition_trees"}
    assert CALL_READING_ROUTE == {"chain", "constants", "stamped", "not_run", "ruled_out_at", "as_statement", "open", "keys"}


def test_a_call_requiring_several_conditions_reads_each_as_a_tree_of_its_own(tmp_path):
    """``A AND B OR C`` is ``(A AND B) OR C`` to SQL: the ``OR`` term is one condition, its own tree."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "def lock(cur, status, onlyReassignable):\n"
        "    varMap = {':status': status, ':relocationFlag': 2, ':timeLimit': 1}\n"
        "    sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus=:status '\n"
        "    if onlyReassignable:\n"
        "        sql += 'AND modificationTime<:timeLimit '\n"
        "        sql += 'AND (relocationFlag IS NULL OR relocationFlag<>:relocationFlag) '\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = "from pkg.db import lock\n\ndef run(cur):\n    lock(cur, 'defined', False)\n    lock(cur, 'activated', True)\n"
    roots = _tree(tmp_path, db=db, main=main)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in (("db", db), ("main", main))
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    _, reassignable = statement.call_readings
    assert [(one.entry, one.tree.items[0].items[0].node if len(one.tree.items) == 1 else "any") for one in reassignable.condition_trees] == [
        ("modificationTime<:timeLimit@2", "compare"),
        ("relocationFlag IS NULL OR relocationFlag<>:relocationFlag@2", "any"),
    ]


def test_a_callee_building_two_statements_hands_over_two_alternatives_not_one(tmp_path):
    roots = _tree(
        tmp_path,
        db=(
            "def order(by_age):\n"
            "    if by_age:\n"
            "        text = 'ORDER BY age'\n"
            "    else:\n"
            "        text = 'ORDER BY share'\n"
            "    return text\n"
            "\n"
            "def get(cur, by_age):\n"
            "    tail = order(by_age)\n"
            "    sql = 'SELECT PandaID FROM jobsActive4 '\n"
            "    sql += tail\n"
            "    cur.execute(sql, {})\n"
        ),
    )
    calls = _calls(roots)
    _func, runs = _runs(calls, "db", "get")

    assert sorted(run.sql for run in runs) == [
        "SELECT PandaID FROM jobsActive4 ORDER BY age",
        "SELECT PandaID FROM jobsActive4 ORDER BY share",
    ]


def test_a_local_name_settles_only_where_every_binding_of_it_does(tmp_path):
    """``pandaID = 0`` before the loop that rebinds it from the rows is no value asked by."""
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db=(
            "def get(cur, rows, labels):\n"
            "    pandaID = 0\n"
            "    for pandaID, other in rows:\n"
            "        break\n"
            "    status = 'activated'\n"
            "    if labels:\n"
            "        status = 'throttled'\n"
            "    return pandaID, status\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "get")
    settle = values.handed(values.resolver(), calls)

    assert settle(ast.Name(id="pandaID"), func, "pkg/db.py") == []
    assert sorted(one.value for one in settle(ast.Name(id="status"), func, "pkg/db.py")) == [
        "activated",
        "throttled",
    ]


def test_a_local_name_a_loop_also_binds_settles_where_only_literals_reach_the_read(tmp_path):
    """``prepareTasksToBeFinished_JEDI``: a loop takes ``taskstatus`` from the rows, and later ``taskstatus =
    "scouting"`` sits just above ``varMap[":taskstatus"] = taskstatus``.  The name as a whole does not settle, but the
    one write reaching the bind does.  Inside the loop the loop's own binding reaches: nothing settles there."""
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db=(
            "def prepare(cur, rows):\n"
            "    for jediTaskID, taskstatus in rows:\n"
            "        inLoop = {':s': taskstatus}\n"
            "    taskstatus = 'scouting'\n"
            "    varMap = {}\n"
            "    varMap[':taskstatus'] = taskstatus\n"
            "    return varMap, inLoop\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "prepare")
    settle = values.handed(values.resolver(), calls)
    after, inside = (
        next(node.value for node in ast.walk(func) if isinstance(node, ast.Assign) and node.lineno == 6),
        next(node.value.values[0] for node in ast.walk(func) if isinstance(node, ast.Assign) and node.lineno == 3),
    )
    assert [one.value for one in settle(after, func, "pkg/db.py")] == ["scouting"]
    assert settle(inside, func, "pkg/db.py") == []
    assert settle(ast.Name(id="taskstatus"), func, "pkg/db.py") == []


def test_an_imported_in_list_is_read_with_the_values_its_module_builds_it_from(tmp_path):
    from bamboo.codemap import values
    from bamboo.codemap.panda import sql

    roots = _tree(
        tmp_path,
        spec=(
            "class DatasetSpec:\n"
            "    @classmethod\n"
            "    def input_types(cls):\n"
            "        return ['input', 'pseudo_input']\n"
            "\n"
            "    @classmethod\n"
            "    def process_types(cls):\n"
            "        return cls.input_types() + ['pp_input']\n"
            "\n"
            "TYPES_var_str, TYPES_var_map = get_sql_IN_bind_variables(DatasetSpec.process_types(), prefix=':type_')\n"
        ),
        db=(
            "from pkg.spec import TYPES_var_str, TYPES_var_map\n"
            "\n"
            "def get(cur):\n"
            "    varMap = {}\n"
            "    sql = 'SELECT datasetID FROM JEDI_Datasets '\n"
            "    sql += f'WHERE type IN ({TYPES_var_str}) '\n"
            "    varMap.update(TYPES_var_map)\n"
            "    cur.execute(sql, varMap)\n"
        ),
    )
    calls = _calls(roots)
    func, runs = _runs(calls, "db", "get")

    (run,) = runs
    assert run.sql == "SELECT datasetID FROM JEDI_Datasets WHERE type IN (:type___in) "
    with sql.across_calls(calls):
        (bind,) = sql.bound_values(func, "varMap", ":type___in", across=True)
    settle = values.handed(values.resolver(), calls)
    where = calls.types.tree("pkg/spec.py")
    assert sorted(one.value for one in settle(bind.value, where, "pkg/spec.py")) == [
        "input",
        "pp_input",
        "pseudo_input",
    ]


#: MA1 (the querier's P159 (e)): _get_tasks_datasets_with_unprocessed_inputs' shape (pin s 1811-1822) -- three lists
#: one prefix makes with value_as_suffix=True, one chosen through an alias by a test, another added under the same
#: test; a function using one list alone; two numbered lists of one prefix.
_TOLD_APART = {
    "spec": (
        "class DatasetSpec:\n"
        "    @classmethod\n"
        "    def input_types(cls):\n"
        "        return ['input', 'pseudo_input']\n"
        "\n"
        "    @classmethod\n"
        "    def process_types(cls):\n"
        "        return cls.input_types() + ['trn_log']\n"
        "\n"
        "    @classmethod\n"
        "    def merge_types(cls):\n"
        "        return ['trn_log', 'trn_output']\n"
        "\n"
        "INPUT_var_str, INPUT_var_map = get_sql_IN_bind_variables(DatasetSpec.input_types(), prefix=':type_', "
        "value_as_suffix=True)\n"
        "PROCESS_var_str, PROCESS_var_map = get_sql_IN_bind_variables(DatasetSpec.process_types(), prefix=':type_', "
        "value_as_suffix=True)\n"
        "MERGE_var_str, MERGE_var_map = get_sql_IN_bind_variables(DatasetSpec.merge_types(), prefix=':type_', "
        "value_as_suffix=True)\n"
    ),
    "db": (
        "from pkg.spec import DatasetSpec, INPUT_var_map, INPUT_var_str, MERGE_var_map, MERGE_var_str, "
        "PROCESS_var_map, PROCESS_var_str\n"
        "\n"
        "def get(cur, merge):\n"
        "    var_map = {}\n"
        "    sql = 'SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE jediTaskID>0 AND (nFiles>0 '\n"
        "    if merge is True:\n"
        "        names = MERGE_var_str\n"
        "        values = MERGE_var_map\n"
        "    else:\n"
        "        names = PROCESS_var_str\n"
        "        values = PROCESS_var_map\n"
        "    var_map.update(values)  # UPDATE\n"
        "    sql += f'OR type IN ({names}) '\n"
        "    if merge is True:\n"
        "        sql += f'OR (nEvents>0 AND type IN ({INPUT_var_str})) '\n"
        "        var_map.update(INPUT_var_map)  # JUMBO\n"
        "    sql += ') '\n"
        "    cur.execute(sql, var_map)\n"
        "\n"
        "def alone(cur):\n"
        "    var_map = {}\n"
        "    sql = f'SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE type IN ({INPUT_var_str}) '\n"
        "    var_map.update(INPUT_var_map)  # ALONE\n"
        "    cur.execute(sql, var_map)\n"
        "\n"
        "def numbered(cur):\n"
        "    var_map = {}\n"
        "    first_str, first_map = get_sql_IN_bind_variables(DatasetSpec.input_types(), prefix=':n_')\n"
        "    second_str, second_map = get_sql_IN_bind_variables(DatasetSpec.merge_types(), prefix=':n_')\n"
        "    sql = f'SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE type IN ({first_str}) '\n"
        "    var_map.update(first_map)\n"
        "    sql += f'AND status IN ({second_str}) '\n"
        "    var_map.update(second_map)\n"
        "    cur.execute(sql, var_map)\n"
        "\n"
        "def own(cur):\n"
        "    var_map = {}\n"
        "    a_str, a_map = get_sql_IN_bind_variables(DatasetSpec.input_types(), prefix=':t_', value_as_suffix=True)\n"
        "    b_str, b_map = get_sql_IN_bind_variables(DatasetSpec.merge_types(), prefix=':t_', value_as_suffix=True)\n"
        "    sql = f'SELECT datasetID FROM ATLAS_PANDA.JEDI_Datasets WHERE type IN ({a_str}) AND status IN ({b_str}) '\n"
        "    var_map.update(a_map)\n"
        "    var_map.update(b_map)\n"
        "    cur.execute(sql, var_map)\n"
    ),
    "main": (
        "from pkg.db import alone, get, numbered, own\n"
        "\n"
        "def run(cur, merge):\n"
        "    get(cur, merge)\n"
        "    alone(cur)\n"
        "    numbered(cur)\n"
        "    own(cur)\n"
    ),
}


def _in_terms(statement) -> dict[str, list[list[str]]]:
    """``{term text: [its values, per way]}`` of each ``IN`` term in *statement*'s condition trees."""
    found: dict[str, list[list[str]]] = {}

    def walk(node) -> None:
        if node.op == "IN":
            values = sorted(one.constant or one.said for one in node.values)
            if values not in found.setdefault(node.text, []):
                found[node.text].append(values)
        for one in node.items:
            walk(one)

    for reading in statement.condition_trees:
        walk(reading.tree)
    return found


def test_lists_one_prefix_spells_alike_are_told_apart_where_a_function_uses_two(tmp_path):
    """MA1: the merge way holds two terms whose lists one prefix spells ``:type___in``, MERGE's (through an alias,
    filled by UPDATE) and INPUT's (filled by JUMBO); a value-suffixed list's placeholders are its values, so the two
    never displace each other and each term compares with its own list -- where the map settled both with JUMBO's.
    Each is spelled by its own name, and the alias's update is read: the other way's term holds PROCESS's.  A list a
    function uses alone keeps its prefix's spelling, and so do numbered lists, which do share placeholders."""
    side = _read_side(tmp_path, **_TOLD_APART)

    def marked(marker: str) -> int:
        (found,) = [n for n, held in enumerate(_TOLD_APART["db"].splitlines(), 1) if held.endswith(f"# {marker}")]
        return found

    update, jumbo, alone = marked("UPDATE"), marked("JUMBO"), marked("ALONE")
    by_owner = {owner.rpartition("::")[2]: one for (owner, _number), one in side.statements.items()}

    got = by_owner["get"]
    assert _in_terms(got) == {
        "type IN (:type_MERGE_var_str__in)": [["trn_log", "trn_output"]],
        "type IN (:type_INPUT_var_str__in)": [["input", "pseudo_input"]],
        "type IN (:type_PROCESS_var_str__in)": [["input", "pseudo_input", "trn_log"]],
    }
    assert any(
        f":type_MERGE_var_str__in@{update})" in one and f":type_INPUT_var_str__in@{jumbo})" in one for one in got.conditions
    )
    assert any(f":type_PROCESS_var_str__in@{update})" in one for one in got.conditions)

    assert _in_terms(by_owner["alone"]) == {"type IN (:type___in)": [["input", "pseudo_input"]]}
    assert any(f":type___in@{alone}" in one for one in by_owner["alone"].conditions)
    assert set(_in_terms(by_owner["numbered"])) == {"type IN (:n___in)", "status IN (:n___in)"}
    # Two lists a function makes itself, one statement holding both.
    assert _in_terms(by_owner["own"]) == {
        "type IN (:t_a_str__in)": [["input", "pseudo_input"]],
        "status IN (:t_b_str__in)": [["trn_log", "trn_output"]],
    }


_FLAGGED = {
    "db": (
        "class Proxy:\n"
        "    def ids(self, cur, task_id, only_active):\n"
        "        tables = ['jobsDefined4', 'jobsActive4']\n"
        "        if not only_active:\n"
        "            tables += ['jobsArchived4']\n"
        "        for table in tables:\n"
        "            sql = f'SELECT PandaID FROM {table} WHERE jediTaskID=:t '\n"
        "            cur.execute(sql, {':t': task_id})\n"
    ),
    "tb": (
        "from pkg.db import Proxy\n"
        "\n"
        "class Buffer:\n"
        "    def __init__(self):\n"
        "        self.proxy = Proxy()\n"
        "\n"
        "    def ids(self, task_id, only_active):\n"
        "        return self.proxy.ids(None, task_id, only_active)\n"
    ),
    "cmd": (
        "from pkg.tb import Buffer\n"
        "\n"
        "def run(task_id):\n"
        "    Buffer().ids(task_id, True)\n"
        "    Buffer().ids(task_id, False)\n"
    ),
}


def test_a_flag_a_call_hands_is_followed_through_a_forwarding_method(tmp_path):
    roots = _tree(tmp_path, **_FLAGGED)
    calls = _calls(roots)
    func = _function(calls, "db", "ids")
    cls = calls.types.method_class("pkg/db.py", func)
    target = calls_mod.Target("pkg/db.py", func, cls[1])

    found = calls.handed_constants(target, {"only_active"})

    assert sorted(found) == [
        (("pkg/tb.py:8", "pkg/cmd.py:4"), {"only_active": True}),
        (("pkg/tb.py:8", "pkg/cmd.py:5"), {"only_active": False}),
    ]


def test_a_call_sites_constant_rules_out_what_its_flag_decides_against(tmp_path):
    from bamboo.codemap.panda import sql

    roots = _tree(tmp_path, **_FLAGGED)
    calls = _calls(roots)
    func = _function(calls, "db", "ids")

    with sql.across_calls(calls):
        every = sorted(run.sql for run in sql.executions(func))
        with sql.at_call(func, {"only_active": True}):
            active = sorted(run.sql for run in sql.executions(func))

    assert [text.split()[3] for text in every] == ["jobsActive4", "jobsArchived4", "jobsDefined4"]
    assert [text.split()[3] for text in active] == ["jobsActive4", "jobsDefined4"]


def test_order_and_limit_are_read_off_the_statement():
    from bamboo.codemap.panda import sqltext

    text = (
        "SELECT * FROM (SELECT PandaID FROM jobsActive4 WHERE jobStatus=:s "
        "ORDER BY currentPriority DESC, PandaID ASC) WHERE ROWNUM <= :njobs"
    )

    assert sqltext.ordering(text) == (["currentPriority DESC, PandaID ASC"], [(":njobs", False)])
    assert sqltext.ordering("SELECT a FROM t WHERE rownum<3 ORDER BY a FOR UPDATE") == (["a"], [("3", True)])
    nested = "SELECT * FROM (SELECT a FROM t ORDER BY (CASE {} ELSE {} END), b desc) WHERE ROWNUM <= :n"
    assert sqltext.ordering(nested)[0] == ["(CASE {} ELSE {} END), b desc"]


def test_a_statement_composed_under_a_name_is_read_where_it_runs(tmp_path):

    roots = _tree(
        tmp_path,
        db=(
            "import re\n"
            "\n"
            "def stats(cur, flag):\n"
            "    sql_jt = 'SELECT computingSite FROM %s WHERE jobStatus=:s '\n"
            "    for table in ('ATLAS_PANDA.jobsActive4', 'ATLAS_PANDA.jobsDefined4'):\n"
            "        sql_exe = sql_jt % table\n"
            "        cur.execute(sql_exe, {':s': 'running'})\n"
            "\n"
            "def cached(cur):\n"
            "    base = 'SELECT a FROM t WHERE b=:b '\n"
            "    hinted = re.sub('SELECT ', 'SELECT /*+ RESULT_CACHE */ ', base)\n"
            "    cur.execute(hinted, {':b': 1})\n"
        ),
    )
    calls = _calls(roots)
    _func, runs = _runs(calls, "db", "stats")
    _func, cached = _runs(calls, "db", "cached")

    assert sorted(run.sql for run in runs) == [
        "SELECT computingSite FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s ",
        "SELECT computingSite FROM ATLAS_PANDA.jobsDefined4 WHERE jobStatus=:s ",
    ]
    assert [run.sql for run in cached] == ["SELECT /*+ RESULT_CACHE */ a FROM t WHERE b=:b "]


def test_a_format_field_the_call_cannot_fill_is_a_hole_like_any_other(tmp_path):
    from bamboo.codemap.panda import sqltext

    roots = _tree(
        tmp_path,
        db=(
            "def metadata(cur, pairs):\n"
            "    sqlC = 'SELECT j.PandaID FROM {0} j,{1} m '\n"
            "    sqlC += 'WHERE j.jediTaskID=:t AND m.PandaID=j.PandaID '\n"
            "    for a, m in pairs:\n"
            "        sql = sqlC.format(a, m)\n"
            "        cur.execute(sql, {':t': 1})\n"
            "\n"
            "def chunk(cur, n, m):\n"
            "    sql_read = 'SELECT * FROM (SELECT fileID FROM t WHERE f=:f ORDER BY {0}) WHERE rownum <= {1}'\n"
            "    cur.execute(sql_read.format('fileID', n - m), {':f': 1})\n"
        ),
    )
    calls = _calls(roots)
    _func, runs = _runs(calls, "db", "metadata")
    _func, chunk = _runs(calls, "db", "chunk")

    (run,) = runs
    assert run.sql == "SELECT j.PandaID FROM {} j,{} m WHERE j.jediTaskID=:t AND m.PandaID=j.PandaID "
    assert [table for table, _columns in sqltext.reads(run.sql)] == ["{}"]
    assert [run.sql for run in chunk] == [
        "SELECT * FROM (SELECT fileID FROM t WHERE f=:f ORDER BY fileID) WHERE rownum <= {}"
    ]


def test_a_function_is_said_to_be_called_through_the_door_that_forwards_to_it(tmp_path):
    roots = _tree(tmp_path, **_FLAGGED)
    calls = _calls(roots)
    func = _function(calls, "db", "ids")
    cls = calls.types.method_class("pkg/db.py", func)

    assert calls.called_from(calls_mod.Target("pkg/db.py", func, cls[1])) == [
        "pkg/cmd.py:4 -> pkg/tb.py:8",
        "pkg/cmd.py:5 -> pkg/tb.py:8",
    ]


def test_every_chain_into_a_function_is_listed_however_many_there_are(tmp_path):
    """A function not in the list does not call it within two hops: a list cut short could not say that."""
    callers = "".join(f"def f{i}():\n    g()\n\ndef h{i}():\n    f{i}()\n\n" for i in range(20))
    calls = _calls(_tree(tmp_path, m=f"def g():\n    pass\n\n{callers}"))
    g = calls_mod.Target("pkg/m.py", _function(calls, "m", "g"), None)

    chains = calls.called_from(g)

    assert len(chains) == 20
    # The last in order, which a list of 16 left out.
    assert chains[-1] == "pkg/m.py:98 -> pkg/m.py:95"
    assert not [chain for chain in chains if chain.startswith("…")]


def test_an_interface_method_calling_the_far_system_is_an_outbound_boundary(tmp_path, monkeypatch):
    from bamboo.codemap.panda.recognizers import outbound

    roots = _tree(
        tmp_path,
        ddm=(
            "from rucio.client import Client as RucioClient\n"
            "from pandacommon.log import Logger\n"
            "\n"
            "class API:\n"
            "    def _client(self) -> RucioClient:\n"
            "        return RucioClient()\n"
            "\n"
            "    def register(self, name):\n"
            "        client = self._client()\n"
            "        client.add_dataset(name=name)\n"
            "        client.add_files_to_dataset(name=name, files=[])\n"
            "\n"
            "    def scope(self, name, log: Logger):\n"
            "        log.debug(name)\n"
            "        return name.split(':')[0]\n"
            "\n"
            "api = API()\n"
        ),
        setup="from pkg.ddm import api\n\ndef run():\n    api.register('user.x')\n",
    )
    monkeypatch.setattr(outbound, "INTERFACE_CLASSES", {"pkg/ddm.py::API": "DDM"})
    monkeypatch.setattr(outbound, "OUTSIDE_PACKAGES", {"DDM": ("rucio",)})

    (node,) = outbound.extract([], _calls(roots), "m", "v")

    assert (node.interface, node.direction, node.kind) == ("pkg/ddm.py::API.register", "outbound", "transports_causation")
    assert node.verbs == ["attaches", "creates"]
    assert node.calls_out == ["rucio.client.Client.add_dataset", "rucio.client.Client.add_files_to_dataset"]
    assert node.call_sites == ["pkg/setup.py:4"]


def test_building_a_class_with_no_init_in_the_corpus_says_so(tmp_path):
    """``Interaction.JEDITemporaryError(...)``: nothing of the corpus runs, and the reason says why.

    Placed nowhere and given no reason, ninety-nine calls read in the census as
    a gap with no name -- the one class of stop nobody could act on.
    """
    roots = _tree(
        tmp_path,
        errors="class Retry(Exception):\n    pass\n\nclass Plain:\n    pass\n",
        m=(
            "from pkg import errors\nfrom pkg.errors import Plain\n\n"
            "def run():\n    errors.Retry('x')\n    Plain()\n"
        ),
    )
    calls = _calls(roots)

    assert _placed(calls, "m", "run", "errors.Retry").unplaced == calls_mod.UNPLACED_NO_INIT
    assert _placed(calls, "m", "run", "Plain").unplaced == calls_mod.UNPLACED_NO_INIT


def test_the_build_lists_every_call_to_its_own_functions_it_cannot_place(tmp_path):
    """A call to ``json.loads`` names nothing to enter, and a logger's lands in a file."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import plugin

    texts = {
        "m": (
            "import json\n\n"
            "def helper():\n    return 1\n\n"
            "def debug():\n    return 2\n\n"
            "def run(spec, logger):\n"
            "    helper()\n"
            "    spec.helper()\n"
            "    logger.debug('x')\n"
            "    json.loads('1')\n"
        ),
    }
    roots = _tree(tmp_path, **texts)
    calls = _calls(roots)
    modules = [
        SourceModule(
            package=PACKAGE,
            rel_path=f"{PACKAGE}/{name}.py",
            tree=calls.types.tree(f"{PACKAGE}/{name}.py"),
            source=text,
            blob_sha=blob_sha(text),
        )
        for name, text in texts.items()
    ]

    considered, stops, opened = plugin._call_stops(calls, modules)
    assert opened == []

    assert considered == 2  # ``helper()`` and ``spec.helper()``
    assert [(stop.line, stop.callee, stop.reason) for stop in stops] == [
        (11, "spec.helper", calls_mod.UNPLACED_RECEIVER)
    ]
    assert stops[0].owner == f"{PACKAGE}/m.py::run"


@pytest.mark.parametrize("method", ["sendMsg", "keepMsg"])
def test_a_loggers_method_is_no_stop_though_the_corpus_defines_one_so_named(tmp_path, method):
    """``tmp_log.sendMsg(msg, ...)`` sends the line to the HTTP logger and ``keepMsg`` keeps it: a logger's methods
    (callfacts.LOG_METHODS) as ``debug`` is, which say nothing about a value wherever they land -- JEDI's
    ``MsgWrapper`` defines both, and a receiver not declared is not a stop for them."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import plugin

    texts = {
        "m": (
            "class MsgWrapper:\n"
            f"    def {method}(self, msg):\n        return msg\n\n"
            "def helper():\n    return 1\n\n"
            "def run(spec, tmp_log):\n"
            "    spec.helper()\n"
            f"    tmp_log.{method}('x')\n"
        ),
    }
    roots = _tree(tmp_path, **texts)
    calls = _calls(roots)
    modules = [
        SourceModule(
            package=PACKAGE,
            rel_path=f"{PACKAGE}/{name}.py",
            tree=calls.types.tree(f"{PACKAGE}/{name}.py"),
            source=text,
            blob_sha=blob_sha(text),
        )
        for name, text in texts.items()
    ]

    considered, stops, opened = plugin._call_stops(calls, modules)

    assert considered == 1  # ``spec.helper()``
    assert [(stop.line, stop.callee) for stop in stops] == [(9, "spec.helper")]


def test_a_term_a_callee_or_a_local_appends_on_some_paths_is_not_required(tmp_path):
    """``getJobs`` appends what ``construct_where_clause`` returns, through a closure.

    Its ``minRamCount`` term is appended under ``if mem not in [0, "0"]:`` in
    the callee, and ``_read_unprocessed_inputs`` appends a local that holds
    its constituent filter only ``if skip_constituent_ids:``.  Read as one
    piece each, every run of the statement required them.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def construct_where_clause(self, mem):\n"
        "        clause = 'WHERE jobStatus=:st '\n"
        "        if mem:\n"
        "            clause += 'AND minRamCount<=:mem '\n"
        "        clause += 'AND maxCpuCount>:cpu '\n"
        "        return clause, {}\n"
        "\n"
        "    def getJobs(self, mem, skip):\n"
        "        def build_where_clause():\n"
        "            where, values = self.construct_where_clause(mem)\n"
        "            return where, values\n"
        "\n"
        "        sql_where_clause, var_map = build_where_clause()\n"
        "        extra = ''\n"
        "        if skip:\n"
        "            extra = 'AND jediTaskID NOT IN (:skip) '\n"
        "        sqlP = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 '\n"
        "        sqlP += sql_where_clause\n"
        "        sqlP += extra\n"
        "        self.cur.execute(sqlP, {':st': 'activated', ':cpu': 1})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    assert statement.conditions == ["maxCpuCount>:cpu"]


def test_a_bind_reused_across_branches_is_read_per_branch(tmp_path):
    """``construct_where_clause``'s branches reuse ``:prodSourceLabel1..N`` with other values.

    Read by key, every branch asked for every label: ``managed`` -- asked
    under one branch only -- was in every build and read as required, and the
    ``IN`` list was placed at the fragment that puts the same binds inside an
    ``OR`` with ``processingType``.  ``test`` is asked by both branches and is
    required.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def getJobs(self, label):\n"
        "        var_map = {':site': 'X'}\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE computingSite=:site '\n"
        "        if label == 'managed':\n"
        "            sql += 'AND prodSourceLabel IN (:l1,:l2) '\n"
        "            var_map[':l1'] = 'managed'\n"
        "            var_map[':l2'] = 'test'\n"
        "        else:\n"
        "            sql += 'AND (processingType=:pt OR prodSourceLabel IN (:l1,:l2)) '\n"
        "            var_map[':pt'] = 'gangarobot'\n"
        "            var_map[':l1'] = 'prod_test'\n"
        "            var_map[':l2'] = 'test'\n"
        "        self.cur.execute(sql, var_map)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    added = {(one.field, one.term.split("=")[-1] if one.field == "selects" else one.term): one for one in statement.added_under}
    assert ("selects", "test") not in added
    for label, line in (("managed", 6), ("prod_test", 10), ("gangarobot", 10)):
        (place,) = added[("selects", label)].places
        assert place.fragment.endswith(f"db.py:{line}")
    # The IN list it is asked in, not the OR the other branch puts the same binds in.
    assert [place.term.split(" (")[0] for place in added[("selects", "managed")].places] == ["prodSourceLabel IN"]
    assert [place.term.split("=")[0] for place in added[("selects", "gangarobot")].places] == ["processingType"]
    (in_list,) = [one for key, one in added.items() if key[0] == "conditions" and key[1].startswith("prodSourceLabel")]
    assert [place.fragment.rsplit(":", 1)[1] for place in in_list.places] == ["6"]


def test_a_bind_filled_under_a_second_if_testing_the_same_thing_is_read_with_its_branch(tmp_path):
    """``getJobStatisticsForExtIF`` picks its statement under one ``if source_type == "analysis"`` and fills the binds under another.

    Two ``if`` statements, one decision: nothing between them gives
    ``source_type`` a new value.  ``managed`` is the production branch's
    label and was placed at the analysis statement, which names the same
    bind.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def stats(self, source_type):\n"
        "        if source_type == 'analysis':\n"
        "            sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE prodSourceLabel IN (:l1,:l2) '\n"
        "        else:\n"
        "            sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE prodSourceLabel IN (:l1) AND jobExecutionID=1 '\n"
        "        var_map = {}\n"
        "        if source_type == 'analysis':\n"
        "            var_map[':l1'] = 'user'\n"
        "            var_map[':l2'] = 'panda'\n"
        "        else:\n"
        "            var_map[':l1'] = 'managed'\n"
        "        self.cur.execute(sql, var_map)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    placed = {
        one.term.split("=")[-1]: sorted(place.fragment.rsplit(":", 1)[1] for place in one.places)
        for one in statement.added_under
        if one.field == "selects"
    }
    assert placed == {"user": ["4"], "panda": ["4"], "managed": ["6"]}


def test_a_pair_is_placed_in_its_own_term_not_in_the_fragment_that_appends_it(tmp_path):
    """``_read_unprocessed_inputs`` appends ``status=:status`` and an ``OR`` on attempts in one fragment.

    The pair's term is ``status=:status``.  Spelled as the fragment, the pair
    read as asked inside an ``OR`` -- another term's -- and so as allowed,
    not required.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Files:\n"
        "    def unprocessed(self, flag):\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE computingSite=:site '\n"
        "        if flag:\n"
        "            sql += 'AND jobStatus=:status AND (maxAttempt IS NULL OR attemptNr<maxAttempt) '\n"
        "        self.cur.execute(sql, {':site': 'X', ':status': 'activated'})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    (added,) = [one for one in statement.added_under if one.field == "selects"]
    assert added.term.endswith(".jobStatus=activated")
    assert [place.term.split("@")[0] for place in added.places] == ["jobStatus=:status"]


def test_a_place_says_whether_its_term_decides_the_pair(tmp_path):
    """``getJobs`` appends ``processingType OR prodSourceLabel`` under one ``if``; ``lockJobsForReassign`` a null-safe ``<>`` under another.

    The first term only allows its pairs -- a row passes on either column --
    and the second leaves the value out of every row of the builds it is in.
    The spelling cannot tell them apart: both are an ``OR``.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def pick(self, flag, only):\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE computingSite=:site '\n"
        "        if flag:\n"
        "            sql += 'AND (processingType=:pt OR prodSourceLabel=:psl) '\n"
        "        if only:\n"
        "            sql += 'AND (relocationFlag IS NULL OR relocationFlag<>:r) '\n"
        "        self.cur.execute(sql, {':site': 'X', ':pt': 'pmerge', ':psl': 'user', ':r': 'two'})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    decides = {
        (one.field, one.term.split(".")[-1]): [place.decides for place in one.places]
        for one in statement.added_under
        if one.field != "conditions"
    }
    assert decides == {
        ("selects", "processingType=pmerge"): [False],
        ("selects", "prodSourceLabel=user"): [False],
        ("excludes", "relocationFlag=two"): [True],
    }
    assert [pair for pair in statement.restricts if pair[0].endswith(".computingSite")] == [
        (next(s for s, _v in statement.selects if s.endswith(".computingSite")), "X")
    ]


def test_a_statement_says_its_conditions_as_trees_and_the_prints_of_its_text(tmp_path):
    """The time a bind holds, read through the write that reaches it, and the logging calls a record can be cut by.

    ``timeLimit`` is written twice and the bind reads the second; the locked
    time waits for the caller's ``time_limit``, 60 seconds back a unit of it.  Of the three prints, two
    hold the executed text and map -- one whole, one less its comment and
    after the ``execute`` -- and the third prints another map.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def pick(self, time_limit, other):\n"
        "        comment = ' /* DBProxy.pick */'\n"
        "        varMap = {}\n"
        "        varMap[':st'] = 'activated'\n"
        "        timeLimit = naive_utcnow() - datetime.timedelta(hours=1)\n"
        "        timeLimit = naive_utcnow() - datetime.timedelta(days=7)\n"
        "        varMap[':t'] = timeLimit\n"
        "        varMap[':l'] = naive_utcnow() - datetime.timedelta(minutes=time_limit)\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:st AND modificationTime<:t '\n"
        "        sql += 'AND (lockedTime IS NULL OR lockedTime<:l)'\n"
        "        self.log.debug(sql + comment + str(varMap))\n"
        "        self.cur.execute(sql + comment, varMap)\n"
        "        self.log.debug(f'running sql: {sql} {varMap}')\n"
        "        self.log.debug(sql + str(other))\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    trees = {one.entry.split("@")[0]: one.tree for one in statement.condition_trees}
    assert set(trees) == {"modificationTime<:t", "lockedTime IS NULL OR lockedTime<:l"}
    (limit,) = trees["modificationTime<:t"].items[0].items
    (value,) = limit.values
    assert (limit.node, limit.op, value.base, value.offset_seconds, value.scale_seconds) == (
        "compare",
        "<",
        "naive_utcnow",
        -604800.0,
        None,
    )
    locked = trees["lockedTime IS NULL OR lockedTime<:l"]
    assert [branch.items[0].node for branch in locked.items] == ["null", "compare"]
    (waits,) = locked.items[1].items[0].values
    assert (waits.base, waits.offset_seconds, waits.needs, waits.scale_seconds) == (
        "naive_utcnow",
        None,
        ["pick.time_limit"],
        -60.0,
    )
    assert [(one.line, one.where, one.text, one.lead, one.gap) for one in statement.printed_by] == [
        (12, "before", "whole", "", ""),
        (14, "after", "without comment", "running sql: ", " "),
    ]


def test_a_bind_of_the_clock_less_hours_of_a_value_not_settled_is_the_clock_and_seconds_per_unit_of_it(tmp_path):
    """copyArchive's ``naive_utcnow() - datetime.timedelta(hours=workflow_timeout_map['analysis'])``: the clock, -3600
    times the value the map does not settle, the whole said."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def pick(self, timeout_map):\n"
        "        comment = ' /* DBProxy.pick */'\n"
        "        varMap = {}\n"
        "        varMap[':st'] = 'activated'\n"
        "        varMap[':c'] = naive_utcnow() - datetime.timedelta(hours=timeout_map['analysis'])\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:st AND modificationTime<:c'\n"
        "        self.cur.execute(sql + comment, varMap)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)
    (statement,) = side.statements.values()
    trees = {one.entry.split("@")[0]: one.tree for one in statement.condition_trees}
    (limit,) = trees["modificationTime<:c"].items[0].items
    (value,) = limit.values
    assert (value.base, value.offset_seconds, value.needs, value.scale_seconds) == ("naive_utcnow", None, [], -3600.0)
    assert value.said == "naive_utcnow() - datetime.timedelta(hours=timeout_map['analysis'])@6"


def test_a_term_about_other_rows_carries_them_with_its_binds_settled_by_the_same_run(tmp_path):
    """``NOT EXISTS`` over the task's datasets: the term stays ``other``, and says the rows, the correlation by
    subject, and the subquery's clause with its bind read off the run as a statement's own clause is."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Tasks:\n"
        "    def pick(self):\n"
        "        comment = ' /* JediDBProxy.pick */'\n"
        "        varMap = {}\n"
        "        varMap[':s'] = 'running'\n"
        "        varMap[':ds'] = 'ready'\n"
        "        sql = 'SELECT tabT.jediTaskID FROM ATLAS_PANDA.JEDI_Tasks tabT WHERE tabT.status=:s AND NOT EXISTS '\n"
        "        sql += '(SELECT 1 FROM ATLAS_PANDA.JEDI_Datasets tabD WHERE tabD.jediTaskID=tabT.jediTaskID '\n"
        "        sql += 'AND tabD.status=:ds AND nFilesToBeUsed>nFilesFinished+nFilesFailed)'\n"
        "        self.cur.execute(sql + comment, varMap)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    (reading,) = [one for one in statement.condition_trees if one.entry.startswith("NOT EXISTS")]
    (term,) = reading.tree.items[0].items
    rows = term.rows
    assert (term.node, term.settled, rows.op, rows.tables) == ("other", False, "NOT EXISTS", ["JEDI_Datasets"])
    assert rows.correlated == ["JEDI_Datasets.jediTaskID=JEDI_Tasks.jediTaskID"]
    status, files = rows.tree.items[0].items
    assert (status.subject, [value.constant for value in status.values], status.settled) == (
        "JEDI_Datasets.status",
        ["ready"],
        True,
    )
    (expression,) = files.values
    assert (files.subject, expression.kind, expression.columns) == (
        "JEDI_Datasets.nFilesToBeUsed",
        "other",
        ["JEDI_Datasets.nFilesFinished", "JEDI_Datasets.nFilesFailed"],
    )


def test_an_order_a_loop_builds_says_its_column_and_an_order_a_format_hands_says_its_test(tmp_path):
    """``getJobs``' share ranking and ``_read_unprocessed_inputs``' ``ORDER BY {0}``.

    The ranking is blanked in the map -- its members are a loop's -- and the
    template the loop appends says it ranks by ``gshare``.  The other order
    is a value the ``execute`` formats in, written under an ``if``: that
    write is where the order is chosen.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def criteria(self, n):\n"
        "        var_map = {}\n"
        "        tmp_list = []\n"
        "        leaves = self.sorted_leaves()\n"
        "        i = 0\n"
        "        for leave in leaves:\n"
        "            var_map[f':leave{i}'] = leave\n"
        "            tmp_list.append('WHEN gshare=:leave{0} THEN {0}'.format(i))\n"
        "            i += 1\n"
        "        bindings = ' '.join(tmp_list)\n"
        "        ret_sql = f' ORDER BY (CASE {bindings} ELSE {len(leaves)} END), currentpriority desc'\n"
        "        return ret_sql, var_map\n"
        "\n"
        "    def pick(self, sorting):\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s '\n"
        "        varMap = {':s': 'activated'}\n"
        "        if sorting:\n"
        "            order, more = self.criteria(5)\n"
        "            sql += order\n"
        "            varMap.update(more)\n"
        "        self.cur.execute(sql, varMap)\n"
        "\n"
        "    def files(self, mode):\n"
        "        sql = 'SELECT fileID FROM ATLAS_PANDA.filesTable4 WHERE status=:s ORDER BY {0}'\n"
        "        if mode == 'lumi':\n"
        "            order_by_policy = 'lumiBlockNr,lfn'\n"
        "        else:\n"
        "            order_by_policy = 'fileID'\n"
        "        self.cur.execute(sql.format(order_by_policy), {':s': 'ready'})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    picked = next(one for (owner, _line), one in side.statements.items() if owner.endswith("::pick"))
    (hole,) = picked.order_holes
    assert (hole.order, hole.item, hole.subjects) == ("(CASE {} ELSE {} END), currentpriority desc", 0, ["jobsActive4.gshare"])
    assert hole.templates == ["WHEN gshare=:leave{} THEN {}"]
    assert hole.computed_at == "pkg/db.py:7 for leave in leaves (leaves = self.sorted_leaves()@5)"
    files = next(one for (owner, _line), one in side.statements.items() if owner.endswith("::files"))
    chosen = {one.term: [test.test for place in one.places for test in place.tests] for one in files.added_under if one.field == "order_by"}
    assert chosen == {"fileID": ["not (mode == 'lumi')"], "lumiBlockNr,lfn": ["mode == 'lumi'"]}


def test_a_term_whose_text_several_fragments_make_is_placed_where_they_are(tmp_path):
    """``analy_pmerge_jobs_wait_time`` formats a status list into ``jobStatus IN {q}``, the list written before an
    ``if`` and again under it; ``getJobs`` wraps a loop's ``WHEN`` arms in ``ORDER BY (CASE ... END)``.  Run, each
    term's text is a template's words and what a branch or a loop writes, and no fragment's text names it whole: both
    were "the fragment appending it was not found".  Placed by where the term is, a term is under every test above a
    fragment of it, but not above what the loop's passes write: the ``CASE`` is there however many arms the loop
    gives it.  The list written before the ``if`` is under none -- the ``if`` that does not rewrite it is no test
    above it -- and is said so."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def wait(self, site, workflow):\n"
        "        template = 'SELECT COUNT(*) FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus IN {q} AND computingSite=:site'\n"
        "        q = \"('activated', 'sent')\"\n"
        "        if workflow == 'push':\n"
        "            q = \"('activated', 'sent', 'starting')\"\n"
        "        self.cur.execute(template.format(q=q), {':site': site})\n"
        "\n"
        "    def pick(self, leaves, sorting):\n"
        "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE jobStatus=:s '\n"
        "        if sorting:\n"
        "            arms = []\n"
        "            for leaf in leaves:\n"
        "                if leaf == 'Test':\n"
        "                    arms.append(f'WHEN gshare=:leave{leaf} THEN 0')\n"
        "                else:\n"
        "                    arms.append(f'WHEN gshare=:leave{leaf} THEN {leaf}')\n"
        "            sql += f'ORDER BY (CASE {\" \".join(arms)} ELSE 1 END), currentpriority desc'\n"
        "        self.cur.execute(sql, {':s': 'activated'})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    def placed(owner: str) -> dict:
        statement = next(one for (name, _line), one in side.statements.items() if name.endswith(f"::{owner}"))
        return {
            (one.field, one.term): [(place.fragment.rsplit(":", 1)[1], [test.test for test in place.tests]) for place in one.places]
            or one.unplaced.split(":")[0]
            for one in statement.added_under
        }

    assert placed("wait") == {
        ("conditions", "jobStatus IN ('activated', 'sent', 'starting')"): [("6", ["workflow == 'push'"])],
        ("conditions", "jobStatus IN ('activated', 'sent')"): "no test chooses it",
        ("selects", "jobsActive4.jobStatus=starting"): [("6", ["workflow == 'push'"])],
    }
    assert placed("pick") == {
        ("order_by", "(CASE {} ELSE 1 END), currentpriority desc"): [("18", ["sorting"])],
    }


def test_a_term_appended_before_re_sub_adds_a_hint_is_placed_under_its_test(tmp_path):
    """``_read_unprocessed_inputs`` appends ``AND (maxAttempt IS NULL OR attemptNr<maxAttempt)`` under ``if not
    simulation_with_file_stat`` and then adds a hint with ``re.sub``.  The term was "no test chooses it": the
    statement read was one text ``re.sub`` wrote."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "import re\n"
        "class Files:\n"
        "    def read(self, sim):\n"
        "        sql = 'SELECT fileID FROM ATLAS_PANDA.filesTable4 WHERE PandaID=:PandaID '\n"
        "        if not sim:\n"
        "            sql += 'AND (maxAttempt IS NULL OR attemptNr<maxAttempt) '\n"
        "        hinted = re.sub('PandaID=:PandaID ', 'PandaID=:PandaID AND is_waiting IS NULL ', sql)\n"
        "        self.cur.execute(hinted, {':PandaID': 1})\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    assert {
        one.term: [(place.fragment.rsplit(":", 1)[1], [test.test for test in place.tests]) for place in one.places]
        or one.unplaced
        for one in statement.added_under
    } == {"maxAttempt IS NULL OR attemptNr<maxAttempt": [("6", ["not sim"])]}


def test_a_term_a_callee_appends_is_placed_in_the_callee_with_the_way_its_test_is_handed_in(tmp_path):
    """``getJobs``: ``construct_where_clause`` appends the term under ``if mem``, and returns the clause through ``build_where_clause``.

    The test is the callee's, and ``mem`` is handed in from ``getJobs``'s own
    parameter.  Read by name, the way stopped at ``sqlP += sql_where_clause``
    and every test was said to be in ``getJobs``, with nothing handed in.
    """
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    db = (
        "class Jobs:\n"
        "    def construct_where_clause(self, mem, disk_space):\n"
        "        clause = 'WHERE jobStatus=:oldJobStatus '\n"
        "        if mem not in [0, '0']:\n"
        "            clause += 'AND (minRamCount<=:minRamCount OR minRamCount=0) '\n"
        "        return clause, {':oldJobStatus': 'activated', ':minRamCount': mem}\n"
        "    def getJobs(self, mem, diskSpace):\n"
        "        def build_where_clause():\n"
        "            tmp_clause, tmp_map = self.construct_where_clause(mem=mem, disk_space=diskSpace)\n"
        "            return tmp_clause, tmp_map\n"
        "        sql_where_clause, var_map = build_where_clause()\n"
        "        sqlP = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 '\n"
        "        sqlP += sql_where_clause\n"
        "        self.cur.execute(sqlP, var_map)\n"
    )
    roots = _tree(tmp_path, db=db)
    modules = [SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/db.py", tree=ast.parse(db), source=db, blob_sha=blob_sha(db))]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)

    with sql.across_calls(calls):
        side = sqlwrite.read_side(modules, attributor, calls)

    (statement,) = side.statements.values()
    (added,) = [one for one in statement.added_under if one.field == "conditions" and "minRamCount" in one.term]
    (place,) = added.places
    assert place.fragment == f"{PACKAGE}/db.py:5"
    (test,) = place.tests
    assert (test.test, test.at, test.function) == ("mem not in [0, '0']", f"{PACKAGE}/db.py:4", "construct_where_clause")
    (read,) = test.reads
    assert (read.parameter, read.at_site) == ("construct_where_clause.mem", "getJobs.mem")


# ---------------------------------------------------------------------------
# A class named through a module-level name, and an object declared as several
# ---------------------------------------------------------------------------


def _method(calls, file, cls_name, name):
    found = calls.types.class_named(f"{PACKAGE}/{file}.py", ast.Name(id=cls_name, ctx=ast.Load()))
    assert found is not None
    where, cls = found
    func = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    return calls_mod.Target(where, func, cls)


def _where(placed):
    return [(target.cls.name, target.func.name) for target in placed.targets]


_BUFFER = '''\
class JediTaskBuffer:
    def getTask(self, x):
        return x
'''

_INTERFACE = '''\
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pkg.tb import JediTaskBuffer

    _Proxied: Any = JediTaskBuffer
else:
    _Proxied = object


class Interface(_Proxied):
    def __getattr__(self, name: str) -> Any:
        return getattr(self.remote, name)

    def own(self):
        return 1
'''


def test_a_base_bound_to_a_class_at_module_level_is_that_class_whatever_its_annotation(tmp_path):
    """``_Proxied: Any = JediTaskBuffer`` under ``TYPE_CHECKING``: the value, not ``Any``, and not ``object``."""
    roots = _tree(
        tmp_path,
        tb=_BUFFER,
        iface=_INTERFACE,
        m='''\
from pkg.iface import Interface

def f(tb: Interface):
    tb.getTask(1)
    tb.own()
    tb.nowhere()
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "m", "f", "tb.getTask")) == [("JediTaskBuffer", "getTask")]
    assert _placed(calls, "m", "f", "tb.getTask").unplaced == ""
    assert _where(_placed(calls, "m", "f", "tb.own")) == [("Interface", "own")]
    assert _placed(calls, "m", "f", "tb.nowhere").unplaced == calls_mod.UNPLACED_FORWARDED


_PROXY = '''\
class BaseModule:
    def transaction(self):
        return 1


class Proxy(BaseModule):
    def work(self):
        return self.transaction() + self.config()

    def config(self):
        return 2
'''

_FACADE = '''\
from typing import TYPE_CHECKING, Any

from pkg import proxy

if TYPE_CHECKING:
    _API = proxy.Proxy
else:
    _API = object

if not TYPE_CHECKING:
    _Negated = object
else:
    _Negated = proxy.Proxy

Plain = proxy.Proxy


class Buffer(_API):
    def transaction(self):
        return 3

    def config(self):
        return 4

    if not TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any:
            return getattr(self.pool.get(), name)


class Negated(_Negated):
    pass


class Inherits(Plain):
    def config(self):
        return 5
'''

_CHILD = '''\
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pkg.facade import Buffer

    _Proxied: Any = Buffer
else:
    _Proxied = object


class Child(_Proxied):
    def __getattr__(self, name: str) -> Any:
        return getattr(self.remote, name)
'''


def test_a_method_found_through_a_base_named_only_for_a_type_checker_runs_on_that_class_s_object(tmp_path):
    """``class TaskBuffer(_DBProxyAPI)``, the name a DBProxy only under ``TYPE_CHECKING``: Python builds TaskBuffer on
    ``object``, and a DBProxy method a TaskBuffer forwards runs on a DBProxy -- its ``self.config()`` is the
    DBProxy's, never TaskBuffer's own ``config``."""
    roots = _tree(
        tmp_path,
        proxy=_PROXY,
        facade=_FACADE,
        child=_CHILD,
        m='''\
from pkg.child import Child
from pkg.facade import Buffer, Inherits, Negated

def f(tb: Buffer, ch: Child, ng: Negated, inh: Inherits):
    tb.work()
    tb.config()
    ch.work()
    ch.config()
    ch.nowhere()
    ng.work()
    inh.work()
''',
    )
    calls = _calls(roots)
    types = calls.types

    def bound(placed):
        return [(one.cls.name, one.func.name, [cls.name for _file, cls in one.bound]) for one in placed.targets]

    def named(file, name):
        found = types.class_named(f"{PACKAGE}/{file}.py", ast.Name(id=name, ctx=ast.Load()))
        assert found is not None
        return found

    assert bound(_placed(calls, "m", "f", "tb.work")) == [("Proxy", "work", ["Proxy"])]
    assert _placed(calls, "m", "f", "tb.work").unplaced == ""
    assert bound(_placed(calls, "m", "f", "tb.config")) == [("Buffer", "config", ["Buffer"])]
    # two hops: the child forwards to a Buffer, which forwards what it lacks to a Proxy
    assert bound(_placed(calls, "m", "f", "ch.work")) == [("Proxy", "work", ["Proxy"])]
    assert bound(_placed(calls, "m", "f", "ch.config")) == [("Buffer", "config", ["Buffer"])]
    assert _placed(calls, "m", "f", "ch.nowhere").unplaced == calls_mod.UNPLACED_FORWARDED
    assert bound(_placed(calls, "m", "f", "ng.work")) == [("Proxy", "work", ["Proxy"])]
    # a name bound to the class at run time is a base at run time
    assert bound(_placed(calls, "m", "f", "inh.work")) == [("Proxy", "work", ["Inherits"])]

    # self in the Proxy's method is a Proxy, or a class built on it at run time -- never the Buffer
    assert _where(_placed(calls, "proxy", "work", "self.transaction")) == [("BaseModule", "transaction")]
    assert sorted(_where(_placed(calls, "proxy", "work", "self.config"))) == [("Inherits", "config"), ("Proxy", "config")]
    assert [cls.name for _file, cls in calls.subclasses(*named("proxy", "Proxy"))] == ["Inherits"]
    assert [cls.name for _file, cls in types.mro(*named("facade", "Buffer"))] == ["Buffer"]
    assert [cls.name for _file, cls in types.forwarded(*named("child", "Child"))] == ["Buffer"]
    held = types.method(*named("facade", "Buffer"), "work")
    assert held is not None and held[1].name == "work" and held[0].endswith("proxy.py")


def test_a_receiver_a_nested_function_reads_from_its_enclosing_function_is_declared_there(tmp_path):
    """``record_response``, nested in ``run_logged_task_command``, calls ``task_buffer.set_task_command_response`` on
    the enclosing function's parameter, declared a TaskBuffer: Python reads the name there, and so does the
    placement.  A nested function declaring the name ``global`` reads the module's."""
    roots = _tree(
        tmp_path,
        tb=_BUFFER,
        m='''\
from pkg.tb import JediTaskBuffer

task_buffer = None

def run(task_buffer: JediTaskBuffer):
    def record():
        task_buffer.getTask(1)

    def elsewhere():
        global task_buffer
        task_buffer.getTask(2)

    return record, elsewhere
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "m", "record", "task_buffer.getTask")) == [("JediTaskBuffer", "getTask")]
    assert _placed(calls, "m", "elsewhere", "task_buffer.getTask").targets == ()


def test_a_type_alias_names_the_class_it_quotes(tmp_path):
    """``TaskBufferLike: TypeAlias = "TaskBuffer"``, the class imported under ``TYPE_CHECKING``: a parameter declared
    the alias is a TaskBuffer.  A string bound without ``TypeAlias`` is a string."""
    roots = _tree(
        tmp_path,
        tb=_BUFFER,
        alias='''\
from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from pkg.tb import JediTaskBuffer

BufferLike: TypeAlias = "JediTaskBuffer"
NotAnAlias = "JediTaskBuffer"
''',
        m='''\
from pkg.alias import BufferLike, NotAnAlias

def f(tb: BufferLike, other: NotAnAlias):
    tb.getTask(1)
    other.getTask(1)
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "m", "f", "tb.getTask")) == [("JediTaskBuffer", "getTask")]
    assert _placed(calls, "m", "f", "other.getTask").targets == ()


#: InputChunk.py's alias of a generic, its names imported under TYPE_CHECKING, and JobSplitter.py's TypedDict of it
#: (panda-server's sub-chunk annotations, AH-2's trial A).
_SUB_CHUNK = {
    "specs": '''\
class JediDatasetSpec:
    def isMaster(self):
        return True


class JediFileSpec:
    def convertToJobFileSpec(self, datasetSpec):
        return None
''',
    "chunk": '''\
from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from pkg.specs import JediDatasetSpec, JediFileSpec

SubChunk: TypeAlias = "list[tuple[JediDatasetSpec, list[JediFileSpec]]]"
NotAnAlias = "list[tuple[JediDatasetSpec, list[JediFileSpec]]]"
''',
    "splitter": '''\
from typing import Any, TypedDict

from pkg.chunk import SubChunk


class SiteChunks(TypedDict):
    siteName: str
    subChunks: list[SubChunk]
    siteCandidate: Any
''',
}


def test_a_parameter_declared_a_modules_alias_of_a_generic_is_read_as_what_it_names(tmp_path):
    """makeJobParameters' ``inSubChunk: SubChunk``: the alias's list of (dataset, files) pairs, its names read in
    InputChunk.py -- the loop's dataset is a JediDatasetSpec, and each of its files, the pair's list unpacked, a
    JediFileSpec.  A string bound without TypeAlias is a string, as for a class's alias."""
    roots = _tree(
        tmp_path,
        **_SUB_CHUNK,
        gen='''\
from pkg.chunk import NotAnAlias, SubChunk


def makeJobParameters(inSubChunk: SubChunk, other: NotAnAlias):
    for tmpDatasetSpec, tmpFileSpecList in inSubChunk:
        tmpDatasetSpec.isMaster()
        for tmpFileSpec in tmpFileSpecList:
            tmpFileSpec.convertToJobFileSpec(tmpDatasetSpec)
    for otherDatasetSpec, otherFiles in other:
        otherDatasetSpec.isMaster()
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "gen", "makeJobParameters", "tmpDatasetSpec.isMaster")) == [
        ("JediDatasetSpec", "isMaster")
    ]
    assert _where(_placed(calls, "gen", "makeJobParameters", "tmpFileSpec.convertToJobFileSpec")) == [
        ("JediFileSpec", "convertToJobFileSpec")
    ]
    assert _placed(calls, "gen", "makeJobParameters", "otherDatasetSpec.isMaster").targets == ()


def test_a_typed_dicts_field_read_by_its_key_is_declared_as_the_class_declares_it(tmp_path):
    """doGenerate's ``inSubChunkList: list[SiteChunks]``, iterated by two loops as doGenerate does:
    ``tmpInChunk["subChunks"]`` is the TypedDict's ``list[SubChunk]``, each of it a SubChunk, down to the files'
    JediFileSpec.  A key the class does not declare says nothing, and neither does a name two loops bind over two
    declarations."""
    roots = _tree(
        tmp_path,
        **_SUB_CHUNK,
        gen='''\
from pkg.splitter import SiteChunks


def doGenerate(inSubChunkList: list[SiteChunks], other: list[str]):
    for tmpInChunk in inSubChunkList:
        tmpInChunk["siteName"]
    for tmpInChunk in inSubChunkList:
        inSubChunks = tmpInChunk["subChunks"]
        for inSubChunk in inSubChunks:
            for tmpDatasetSpec, tmpFileSpecList in inSubChunk:
                tmpDatasetSpec.isMaster()
                for tmpFileSpec in tmpFileSpecList:
                    tmpFileSpec.convertToJobFileSpec(tmpDatasetSpec)
        tmpInChunk["notDeclared"].isMaster()
    for twice in inSubChunkList:
        twice["subChunks"][0][0][0].isMaster()
    for twice in other:
        pass
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "gen", "doGenerate", "tmpDatasetSpec.isMaster")) == [("JediDatasetSpec", "isMaster")]
    assert _where(_placed(calls, "gen", "doGenerate", "tmpFileSpec.convertToJobFileSpec")) == [
        ("JediFileSpec", "convertToJobFileSpec")
    ]
    assert _placed(calls, "gen", "doGenerate", "tmpInChunk['notDeclared'].isMaster").targets == ()
    assert _placed(calls, "gen", "doGenerate", "twice['subChunks'][0][0][0].isMaster").targets == ()


def test_a_loop_target_is_declared_as_the_element_its_iterable_is_declared_with(tmp_path):
    """getLargestAttemptNr as written before the alias, ``inSubChunk: list[tuple[JediDatasetSpec,
    list[JediFileSpec]]]``: the files' loop is over a name the outer loop unpacked, declared as the pair's second
    member.  A name bound by the loop and by an assignment too is not read so."""
    roots = _tree(
        tmp_path,
        **_SUB_CHUNK,
        gen='''\
from pkg.specs import JediDatasetSpec, JediFileSpec


def getLargestAttemptNr(inSubChunk: list[tuple[JediDatasetSpec, list[JediFileSpec]]], other):
    for tmpDatasetSpec, tmpFileSpecList in inSubChunk:
        for tmpFileSpec in tmpFileSpecList:
            tmpFileSpec.convertToJobFileSpec(tmpDatasetSpec)
    for files in other:
        pass
    for pair in inSubChunk:
        files = pair[1]
        for fileSpec in files:
            fileSpec.convertToJobFileSpec(None)
''',
    )
    calls = _calls(roots)

    assert _where(_placed(calls, "gen", "getLargestAttemptNr", "tmpFileSpec.convertToJobFileSpec")) == [
        ("JediFileSpec", "convertToJobFileSpec")
    ]
    assert _placed(calls, "gen", "getLargestAttemptNr", "fileSpec.convertToJobFileSpec").targets == ()


def test_a_name_bound_to_two_corpus_classes_names_neither(tmp_path):
    roots = _tree(
        tmp_path,
        tb=_BUFFER,
        other="class Other:\n    def getTask(self, x):\n        return x\n",
        m='''\
import sys

from pkg.other import Other
from pkg.tb import JediTaskBuffer

if sys.version_info > (3,):
    Chosen = JediTaskBuffer
else:
    Chosen = Other


class C(Chosen):
    pass


def f(c: C):
    c.getTask(1)
''',
    )
    calls = _calls(roots)

    assert _placed(calls, "m", "f", "c.getTask").unplaced == calls_mod.UNPLACED_NO_METHOD


_CONNECTIONS = '''\
class Oracle:
    def __getattribute__(self, name):
        return object.__getattribute__(self, name)

    def cursor(self):
        return 1


class Postgres:
    def __getattribute__(self, name):
        return object.__getattribute__(self, name)

    def begin(self):
        pass

    def cursor(self):
        return 2


class Base:
    conn: "Oracle | Postgres"

    def run(self):
        self.conn.begin()
        self.conn.cursor()
        self.conn.close()


def one(conn: Oracle):
    conn.cursor()
    conn.close()
'''


def test_an_object_declared_as_several_classes_lands_in_each_that_has_the_method(tmp_path):
    """``self.conn: WrappedOracleConn | WrappedPostgresConn``: a class that may only forward the name opens the placement."""
    roots = _tree(tmp_path, m=_CONNECTIONS)
    calls = _calls(roots)

    begin = _placed(calls, "m", "run", "self.conn.begin")
    cursor = _placed(calls, "m", "run", "self.conn.cursor")
    close = _placed(calls, "m", "run", "self.conn.close")

    assert (_where(begin), begin.unplaced) == ([("Postgres", "begin")], calls_mod.UNPLACED_OPEN)
    assert (_where(cursor), cursor.unplaced) == ([("Oracle", "cursor"), ("Postgres", "cursor")], "")
    assert (_where(close), close.unplaced) == ([], calls_mod.UNPLACED_GETATTRIBUTE)


def test_a_name_getattribute_may_supply_is_said_so_and_a_method_the_class_defines_is_still_placed(tmp_path):
    roots = _tree(tmp_path, m=_CONNECTIONS)
    calls = _calls(roots)

    assert _where(_placed(calls, "m", "one", "conn.cursor")) == [("Oracle", "cursor")]
    assert _placed(calls, "m", "one", "conn.cursor").unplaced == ""
    assert _placed(calls, "m", "one", "conn.close").unplaced == calls_mod.UNPLACED_GETATTRIBUTE


_FEEDER = '''\
from typing import Any


class Interface:
    def __getattr__(self, name: str) -> Any:
        return getattr(self.remote, name)


class Buffer:
    def getTask(self, x):
        return x + 1


class Other:
    def getTask(self, x):
        return x


class Feeder:
    def __init__(self, taskbufferIF: "Interface | Buffer"):
        self.taskBufferIF = taskbufferIF

    def run(self, a):
        self.taskBufferIF.getTask(a)
        self.taskBufferIF.elsewhere(a)
'''


def test_a_union_is_read_through_the_field_its_parameter_is_assigned_to(tmp_path):
    """The declaration is two classes wherever a single one would be read; a single-class answer is still none."""
    roots = _tree(tmp_path, m=_FEEDER)
    calls = _calls(roots)

    got = _placed(calls, "m", "run", "self.taskBufferIF.getTask")
    forwarded = _placed(calls, "m", "run", "self.taskBufferIF.elsewhere")
    run = _function(calls, "m", "run")
    receiver = _call_in(run, "self.taskBufferIF.getTask").func.value

    assert (_where(got), got.unplaced) == ([("Buffer", "getTask")], calls_mod.UNPLACED_OPEN)
    assert (_where(forwarded), forwarded.unplaced) == ([], calls_mod.UNPLACED_FORWARDED)
    assert sorted(cls.name for _file, cls in calls.types.declared("pkg/m.py", run, receiver)) == ["Buffer", "Interface"]
    assert calls.types.of_expression("pkg/m.py", run, receiver) is None


def test_a_call_placed_open_at_another_definition_may_miss_this_one(tmp_path):
    """``Other.getTask`` is not where ``self.taskBufferIF.getTask`` lands -- unless it is where the interface forwards it."""
    roots = _tree(tmp_path, m=_FEEDER)
    calls = _calls(roots)

    other = _method(calls, "m", "Other", "getTask")
    buffer = _method(calls, "m", "Buffer", "getTask")

    assert calls.missed(other) == [
        "getTask: 1 call(s) by its name placed elsewhere -- "
        f"{calls_mod.UNPLACED_OPEN} (self.taskBufferIF 1)"
    ]
    assert [ast.unparse(site.call.func) for site in calls.callers(buffer)] == ["self.taskBufferIF.getTask"]
    assert calls.missed(buffer) == []


def test_a_value_built_as_a_class_that_only_forwards_opens_the_placement(tmp_path):
    """Read from the values as from a union: ``Interface()`` adds no definition, and says the call may go elsewhere."""
    roots = _tree(
        tmp_path,
        m=_FEEDER + '''

def f(flag, a):
    if flag:
        tb = Interface()
    else:
        tb = Buffer()
    tb.getTask(a)
    tb.elsewhere(a)
''',
    )
    calls = _calls(roots)

    got = _placed(calls, "m", "f", "tb.getTask")

    assert (_where(got), got.unplaced) == ([("Buffer", "getTask")], calls_mod.UNPLACED_OPEN)
    assert _placed(calls, "m", "f", "tb.elsewhere").unplaced == calls_mod.UNPLACED_FORWARDED


def test_what_a_call_placed_open_hands_back_is_not_known_where_a_statement_reads_it(tmp_path):
    """A partial answer would read as all of it: the readers of :func:`sql.returned` take empty for "not known"."""
    from bamboo.codemap.panda import sql

    roots = _tree(
        tmp_path,
        m='''\
from typing import Any


class Interface:
    def __getattr__(self, name: str) -> Any:
        return getattr(self.remote, name)


class Buffer:
    def where(self):
        return " AND x=1", {}


class Holder:
    def __init__(self, source: "Interface | Buffer", buffer: Buffer):
        self.source = source
        self.buffer = buffer

    def run(self):
        opened, _ = self.source.where()
        closed, _ = self.buffer.where()
''',
    )
    calls = _calls(roots)
    run = _function(calls, "m", "run")

    with sql.across_calls(calls):
        opened = sql.returned(run, "opened")
        closed = sql.returned(run, "closed")

    assert _placed(calls, "m", "run", "self.source.where").unplaced == calls_mod.UNPLACED_OPEN
    assert opened == []
    assert [(callee.name, ast.unparse(value)) for callee, value in closed] == [("where", "' AND x=1'")]


# -- X5: a call placed open, said where callers are listed ----------------------


def test_a_listing_of_callers_says_which_call_was_placed_open(tmp_path):
    """``called_from`` lists ``self.taskBufferIF.getTask(...)`` at ``Buffer.getTask`` and says it may land elsewhere."""
    roots = _tree(tmp_path, m=_FEEDER)
    calls = _calls(roots)
    buffer = _method(calls, "m", "Buffer", "getTask")
    (site,) = calls.callers(buffer)

    assert calls.opened(site) == calls_mod.UNPLACED_OPEN
    assert calls.called_from(buffer) == [f"pkg/m.py:{site.call.lineno} (placed open -- {calls_mod.UNPLACED_OPEN})"]


def test_the_build_lists_the_calls_it_places_open_apart_from_those_it_cannot_place(tmp_path):
    """A call placed open is entered, so it is no stop; it is listed on its own with its reason."""
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import plugin

    roots = _tree(tmp_path, m=_FEEDER)
    calls = _calls(roots)
    modules = [
        SourceModule(
            package=PACKAGE, rel_path="pkg/m.py", tree=calls.types.tree("pkg/m.py"), source=_FEEDER, blob_sha=blob_sha(_FEEDER)
        )
    ]

    considered, stops, opened = plugin._call_stops(calls, modules)

    assert [(one.callee, one.reason) for one in opened] == [("self.taskBufferIF.getTask", calls_mod.UNPLACED_OPEN)]
    assert all(one.callee != "self.taskBufferIF.getTask" for one in stops)


_OPEN_ROUTE_DB = (
    "from typing import Any\n"
    "\n"
    "class Interface:\n"
    "    def __getattr__(self, name: str) -> Any:\n"
    "        return getattr(self.remote, name)\n"
    "\n"
    "class Buffer:\n"
    "    def scan(self, cur, label):\n"
    "        sql = 'SELECT PandaID FROM ATLAS_PANDA.jobsActive4 WHERE prodSourceLabel=:l'\n"
    "        varMap = {':l': label}\n"
    "        cur.execute(sql, varMap)\n"
)


def _read_side(tmp_path, **texts):
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import SourceModule
    from bamboo.codemap.panda import attribution, sql
    from bamboo.codemap.panda.recognizers import progress, sqlwrite

    roots = _tree(tmp_path, **texts)
    modules = [
        SourceModule(package=PACKAGE, rel_path=f"{PACKAGE}/{name}.py", tree=ast.parse(text), source=text, blob_sha=blob_sha(text))
        for name, text in texts.items()
    ]
    attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
    calls = sqlwrite.corpus_calls(modules, roots)
    with sql.across_calls(calls):
        return sqlwrite.read_side(modules, attributor, calls)


def test_a_route_through_a_call_placed_open_says_so(tmp_path):
    """The route is read like any other, and its record names the call that may land elsewhere and why."""
    main = (
        "from pkg.db import Buffer, Interface\n"
        "\n"
        "class Feeder:\n"
        "    def __init__(self, tb: 'Interface | Buffer'):\n"
        "        self.tb = tb\n"
        "\n"
        "    def run(self, cur):\n"
        "        self.tb.scan(cur, 'managed')\n"
    )
    side = _read_side(tmp_path, db=_OPEN_ROUTE_DB, main=main)

    (scanned,) = [one for (owner, _line), one in side.statements.items() if owner.endswith("::scan")]
    (route,) = scanned.call_readings
    assert route.chain == ["pkg/main.py:8"]
    assert route.open == [f"pkg/main.py:8 -- {calls_mod.UNPLACED_OPEN}"]
    # In the list, so the list is not short of it.
    assert scanned.callers_complete is True


def test_a_statement_says_no_value_where_one_of_its_calls_hands_one_not_known(tmp_path):
    """``getCache_JEDI``: one call hands ``main_key="AtlasSites"``, another an attribute.

    The statement's own fields, every run any call makes, name no value -- the
    union of the calls that settle is not every value.  Each route still reads
    what its own call hands, and the route whose call hands the attribute reads
    none; a route that read as the statement before now carries its own field.
    """
    db = (
        "def get_cache(cur, main_key):\n"
        "    sql = 'SELECT data FROM ATLAS_PANDA.JEDI_Cache WHERE main_key=:k'\n"
        "    varMap = {':k': main_key}\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = (
        "from pkg.db import get_cache\n"
        "\n"
        "class Watchdog:\n"
        "    def __init__(self):\n"
        "        self.key = 'Filler'\n"
        "\n"
        "    def sites(self, cur):\n"
        "        get_cache(cur, 'AtlasSites')\n"
        "\n"
        "    def filler(self, cur):\n"
        "        get_cache(cur, self.key)\n"
    )
    side = _read_side(tmp_path, db=db, main=main)

    (cached,) = [one for (owner, _line), one in side.statements.items() if owner.endswith("::get_cache")]
    assert cached.selects == set()
    routes = {tuple(one.chain): one for one in cached.call_readings}
    assert routes[("pkg/main.py:8",)].as_statement is False
    assert routes[("pkg/main.py:8",)].selects == ["JEDI_Cache.main_key=AtlasSites"]
    assert routes[("pkg/main.py:11",)].selects == []


def test_a_value_settles_from_callers_only_where_every_call_is_known(tmp_path):
    """Handed marks, not silence: a call by the name placed nowhere, a value passed through ``*``, a value not settled."""
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db="def lock(statList):\n    return statList\n",
        main=(
            "from pkg.db import lock\n"
            "\n"
            "def run(more, rows):\n"
            "    lock(['activated'])\n"
            "    lock(*more)\n"
            "    lock(rows[0])\n"
            "    unknown.lock(['held'])\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "lock")
    settle = values.handed(values.resolver(), calls)

    found = settle(ast.Name(id="statList"), func, "pkg/db.py")

    assert [(one.value, one.via) for one in found if not one.unknown] == [("activated", ("pkg/main.py:4",))]
    assert sorted(one.via for one in found if one.unknown) == [(), ("pkg/main.py:5",), ("pkg/main.py:6",)]
    assert values.known(found) == []


def test_a_route_read_as_the_statement_is_checked_against_the_statements_fields():
    """The build stops where a route marked as the statement read otherwise -- every field the mark stands for."""
    import pytest

    from bamboo.codemap.models import CallReading
    from bamboo.codemap.panda.recognizers import sqlwrite

    at = sqlwrite.ReadStatement(
        owner="pkg/db.py::scan", package=PACKAGE, file="pkg/db.py", blob_sha="", line=4, window=None,
        selects={("jobsActive4.jobStatus", "running")}, excludes=set(), consults=set(), keys=set(),
        order_by=set(), limits=set(), tables={"jobsActive4"}, conditions=[], unresolved=(),
    )
    same = CallReading(chain=["pkg/main.py:4"], tables=["jobsActive4"], selects=["jobsActive4.jobStatus=running"])
    other = same.model_copy(update={"selects": []})

    sqlwrite._check_as_statement([(("pkg/db.py::scan", 4), ("pkg/main.py:4",), same)], {("pkg/db.py::scan", 4): at})
    with pytest.raises(RuntimeError, match="1 route.*selects"):
        sqlwrite._check_as_statement([(("pkg/db.py::scan", 4), ("pkg/main.py:4",), other)], {("pkg/db.py::scan", 4): at})


def test_every_caller_is_read_however_many_there_are(tmp_path):
    """No call count past which a function's routes or constants are not read; ``missed`` says only what is missing."""
    callers = "".join(f"    lock({i})\n" for i in range(20))
    roots = _tree(
        tmp_path,
        db="def lock(minutes):\n    return minutes\n",
        main=f"from pkg.db import lock\n\ndef run():\n{callers}",
    )
    calls = _calls(roots)
    target = calls_mod.Target("pkg/db.py", _function(calls, "db", "lock"), None)

    routes, stops = calls.routes(target)

    assert len(routes) == 20 and stops == []
    assert len(calls.handed_constants(target, {"minutes"})) == 20
    assert calls.missed(target) == []


def test_a_name_shared_with_every_container_names_five_receivers_and_counts_the_rest(tmp_path):
    """``update``'s 168 calls on ``varMap``, ``var_map``, ... would make one clause of seven hundred characters."""
    body = "".join(f"    d{i}.update(x)\n" for i in range(8))
    roots = _tree(
        tmp_path,
        m=f"class Mine:\n    def update(self, x):\n        return x\n\ndef run(x, {', '.join(f'd{i}' for i in range(8))}):\n{body}",
    )
    calls = _calls(roots)

    (why,) = calls.missed(_method(calls, "m", "Mine", "update"))

    assert why.endswith("(d0 1, d1 1, d2 1, d3 1, d4 1, … 3 more)")


# -- X5: a statement read at a call ---------------------------------------------


def test_a_fragment_under_a_test_no_pass_of_its_loop_decides_is_added_under_it_not_required(tmp_path):
    """``getPandaIDsWithTask_JEDI``: ``modificationTime>(CURRENT_DATE-30)`` is appended under a test of the table name.

    No pass can say whether ``{}.jobsArchived`` starts with the archive schema,
    so each pass may append the fragment or not -- some statement has it in
    every part, some in none -- and it is kept as appended under that ``if``,
    not as what every branch requires.
    """
    from bamboo.codemap.panda import sql

    db = (
        "from pandaserver.config import panda_config\n"
        "\n"
        "\n"
        "def get_ids(cur, jediTaskID, onlyActive):\n"
        "    tables = [\n"
        "        f\"{panda_config.schemaPANDA}.jobsDefined4\",\n"
        "        f\"{panda_config.schemaPANDA}.jobsActive4\",\n"
        "    ]\n"
        "    if not onlyActive:\n"
        "        tables += [f\"{panda_config.schemaPANDA}.jobsArchived4\", f\"{panda_config.schemaPANDAARCH}.jobsArchived\"]\n"
        "    sqlP = \"\"\n"
        "    for tableName in tables:\n"
        "        if sqlP != \"\":\n"
        "            sqlP += \"UNION ALL \"\n"
        "        sqlP += f\"SELECT PandaID FROM {tableName} WHERE jediTaskID=:jediTaskID \"\n"
        "        if tableName.startswith(panda_config.schemaPANDAARCH):\n"
        "            sqlP += \"AND modificationTime>(CURRENT_DATE-30) \"\n"
        "    varMap = {}\n"
        "    varMap[\":jediTaskID\"] = jediTaskID\n"
        "    cur.execute(sqlP, varMap)\n"
    )
    main = "from pkg.db import get_ids\n\ndef run(cur):\n    get_ids(cur, 1, True)\n    get_ids(cur, 2, False)\n"
    side = _read_side(tmp_path, db=db, main=main)

    (got,) = side.statements.values()
    runs = sql.executions(_function(_calls(_tree(tmp_path, db=db, main=main)), "db", "get_ids"))
    assert {run.sql.count("AND modificationTime>(CURRENT_DATE-30)") for run in runs} >= {0, 4}
    assert got.conditions == []
    (added,) = [one for one in got.added_under if one.field == "conditions"]
    assert added.term == "modificationTime>(CURRENT_DATE-30)"
    assert [test.test for test in added.places[0].tests] == [
        "a loop at 12 runs", "tableName.startswith(panda_config.schemaPANDAARCH)"
    ]
    assert all(route.condition_trees == [] for route in got.call_readings)


def test_a_key_term_appended_under_a_test_is_added_under_it(tmp_path):
    """AK (the querier's u44 asks 4 and 3): getTasksToBeFinished_JEDI appends ``AND tabT.vo=:vo`` only where ``vo not
    in [None, "any"]``, and _get_tasks_datasets_with_unprocessed_inputs ``AND gshare=:wq_name`` where the queue is a
    global share, else ``AND workQueue_ID=:wq_id``.  Each such key is in added_under, field ``keys``, with the test
    adding it, so that a run whose value is None is read as not picking rows by it.  A key every build holds is not,
    nor one an excluding term (``vo<>:other``) names in every build beside it, nor a key of a ``WHERE {key}=:{key}``
    built over a mapping, which no build is read for."""
    db = (
        "def get(cur, vo, wq, is_share, task, other):\n"
        "    sql = 'SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:task AND vo<>:other '\n"
        "    varMap = {':task': task, ':other': other}\n"
        "    if vo not in [None, 'any']:\n"
        "        varMap[':vo'] = vo\n"
        "        sql += 'AND vo=:vo '\n"
        "    if is_share:\n"
        "        sql += 'AND gshare=:wq_name '\n"
        "        varMap[':wq_name'] = wq\n"
        "    else:\n"
        "        sql += 'AND workQueue_ID=:wq_id '\n"
        "        varMap[':wq_id'] = wq\n"
        "    cur.execute(sql, varMap)\n"
        "\n"
        "\n"
        "def by_map(cur, criteria):\n"
        "    sql = 'SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE '\n"
        "    varMap = {}\n"
        "    for key in criteria:\n"
        "        sql += f'{key}=:{key} AND '\n"
        "        varMap[f':{key}'] = criteria[key]\n"
        "    sql = sql[:-4]\n"
        "    cur.execute(sql, varMap)\n"
    )
    main = (
        "from pkg.db import by_map, get\n\n"
        "def run(cur, vo, wq, share, task, other):\n"
        "    get(cur, vo, wq, share, task, other)\n"
        "    by_map(cur, {'taskName': 'x', 'status': 'y'})\n"
    )
    side = _read_side(tmp_path, db=db, main=main)

    read = {
        tuple(sorted(got.keys)): {
            one.term: [[(test.kind, test.test) for test in place.tests] for place in one.places] or one.unplaced
            for one in got.added_under
            if one.field == "keys"
        }
        for got in side.statements.values()
    }
    assert read == {
        ("JEDI_Tasks.gshare", "JEDI_Tasks.jediTaskID", "JEDI_Tasks.vo", "JEDI_Tasks.workQueue_ID"): {
            "JEDI_Tasks.gshare": [[("if", "is_share")]],
            "JEDI_Tasks.vo": [[("if", "vo not in [None, 'any']")]],
            "JEDI_Tasks.workQueue_ID": [[("else", "not (is_share)")]],
        },
        ("JEDI_Tasks.status", "JEDI_Tasks.taskName"): {},
    }


def test_a_route_constant_is_handed_through_a_forwarder_only_as_it_came(tmp_path):
    """Renamed and passed by position, it is the caller's; bound again on the route, it is what the one binding the
    route runs binds, else no one's; a literal or a default is the forwarder's."""
    roots = _tree(
        tmp_path,
        db="def lock(flag, other=False, more=None):\n    if flag or other or more:\n        return 1\n",
        tb=(
            "from pkg.db import lock\n"
            "\n"
            "def renamed(f):\n    return lock(f)\n"
            "\n"
            "def rebound(flag, sim):\n    if sim:\n        flag = True\n    return lock(flag, sim)\n"
            "\n"
            "def maybe(flag, sim):\n    if sim:\n        flag = True\n    return lock(flag, sim)\n"
            "\n"
            "def opened(flag, sim):\n    if sim:\n        flag = True\n    return lock(flag, sim)\n"
            "\n"
            "def looped(flag, sim):\n    for one in sim:\n        flag = one\n    return lock(flag, sim)\n"
            "\n"
            "def fixed(flag):\n    return lock(True, flag)\n"
            "\n"
            "def spread(**kwargs):\n    return lock(False, **kwargs)\n"
        ),
        main=(
            "from pkg.tb import fixed, looped, maybe, opened, rebound, renamed, spread\n"
            "\n"
            "def run(n):\n    renamed(False)\n    rebound(False, [1])\n    fixed(False)\n    spread(other=True)\n"
            "    maybe(False, None)\n    opened(False, n)\n    looped(False, (2,))\n"
        ),
    )
    calls = _calls(roots)
    target = calls_mod.Target("pkg/db.py", _function(calls, "db", "lock"), None)
    routes, _stops = calls.routes(target)

    def constants(owner):
        (route,) = [one for one in routes if one.sites[0].func.name == owner]
        found = {name: calls.route_constant(name, target, route.sites) for name in ("flag", "other", "more")}
        return {name: value for name, value in found.items() if value is not calls_mod.UNSET}

    assert constants("renamed") == {"flag": False, "other": False, "more": None}
    # ``sim`` is handed on as it came, so the route goes on out to ``run``, which hands a display: the
    # binding runs, and ``lock`` gets what it binds, not what ``run`` handed ``flag``.
    rebound = constants("rebound")
    assert rebound.pop("flag") is True and repr(rebound.pop("other")) == "[...]"
    assert rebound == {"more": None}
    # Bound again under a test the route leaves open, or in a loop: it is no one's.
    assert constants("opened") == {"more": None}
    looped = constants("looped")
    assert repr(looped.pop("other")) == "[...]" and looped == {"more": None}
    # The same binding under a test the route's own constant rules out is not on the route.
    assert constants("maybe") == {"flag": False, "other": None, "more": None}
    # ``other`` is handed on as it came: the outer call's.
    assert constants("fixed") == {"flag": True, "other": False, "more": None}
    assert constants("spread") == {"flag": False}


# -- X6: a builtin type's method is not a corpus function's -----------------------

_LISTS = '''\
import collections
from collections import defaultdict


class ListWithLock:
    def append(self, x):
        return x

    def add(self, x):
        return x


def build(x, given):
    items = []
    items.append(x)
    seen = set()
    seen.add(x)
    named = [one for one in given]
    named.append(x)
    grouped = defaultdict(list)
    grouped.setdefault(x, [])
    counted = collections.Counter()
    counted.update(x)
    given.append(x)


def either(flag, x):
    held = [] if flag else None
    if flag:
        held = ListWithLock()
    else:
        held = []
    held.append(x)


def shadowed(x):
    set = ListWithLock
    mine = set()
    mine.add(x)
'''


def test_a_receiver_built_as_a_builtin_lands_outside_the_corpus(tmp_path):
    """``items = []``, ``set()``, a comprehension, a library container: a builtin's method, not ``ListWithLock``'s."""
    calls = _calls(_tree(tmp_path, m=_LISTS))

    for text in ("items.append", "seen.add", "named.append", "grouped.setdefault", "counted.update"):
        placed = _placed(calls, "m", "build", text)
        assert (placed.targets, placed.unplaced) == ((), calls_mod.UNPLACED_OUTSIDE), text
    given = _placed(calls, "m", "build", "given.append")
    assert (given.targets, given.unplaced) == ((), calls_mod.UNPLACED_RECEIVER)



def test_a_receiver_a_builtin_function_makes_is_of_the_type_callfacts_says(tmp_path):
    """``out = open(path)`` is a file and ``n = len(xs)`` an int: their methods are a builtin's, not ``Log.write``'s.
    ``type(xs)`` is a class, whose type callfacts does not say."""
    calls = _calls(
        _tree(
            tmp_path,
            m="class Log:\n    def write(self, x):\n        return x\n\n"
            "def run(path, xs):\n"
            "    out = open(path)\n"
            "    out.write(xs)\n"
            "    n = len(xs)\n"
            "    n.write(xs)\n"
            "    kind = type(xs)\n"
            "    kind.write(xs)\n",
        )
    )

    for text in ("out.write", "n.write"):
        placed = _placed(calls, "m", "run", text)
        assert (placed.targets, placed.unplaced) == ((), calls_mod.UNPLACED_OUTSIDE), text
    assert _placed(calls, "m", "run", "kind.write").unplaced != calls_mod.UNPLACED_OUTSIDE


def test_a_receiver_a_builtin_s_method_hands_back_is_of_the_type_callfacts_says(tmp_path):
    """``msg = update_msg.copy()`` of a dict is a dict, and ``parts = text.split(",")`` of a text a list: their
    methods are a builtin's, not ``PickleSpec.update``'s or ``Parts.append``'s.  What ``given.copy()`` hands back is
    not known where ``given``'s class is not."""
    calls = _calls(
        _tree(
            tmp_path,
            m="class PickleSpec:\n    def update(self, x):\n        return x\n\n"
            "class Parts:\n    def append(self, x):\n        return x\n\n"
            "def run(given, x):\n"
            "    update_msg = {'a': 1}\n"
            "    msg = update_msg.copy()\n"
            "    msg.update(x)\n"
            "    parts = 'a,b'.split(',')\n"
            "    parts.append(x)\n"
            "    other = given.copy()\n"
            "    other.update(x)\n",
        )
    )

    for text in ("msg.update", "parts.append"):
        placed = _placed(calls, "m", "run", text)
        assert (placed.targets, placed.unplaced) == ((), calls_mod.UNPLACED_OUTSIDE), text
    assert _placed(calls, "m", "run", "other.update").unplaced == calls_mod.UNPLACED_RECEIVER


def test_a_builtin_beside_a_corpus_class_leaves_the_call_open_as_before(tmp_path):
    """``held`` is a list on one branch and a ``ListWithLock`` on the other: either may run the call."""
    calls = _calls(_tree(tmp_path, m=_LISTS))

    placed = _placed(calls, "m", "either", "held.append")

    assert (_where(placed), placed.unplaced) == ([("ListWithLock", "append")], calls_mod.UNPLACED_OPEN)


def test_a_builtin_name_the_function_rebinds_is_not_the_builtin(tmp_path):
    """``set = ListWithLock``: ``set()`` builds what the name holds."""
    calls = _calls(_tree(tmp_path, m=_LISTS))

    placed = _placed(calls, "m", "shadowed", "mine.add")

    assert _where(placed) == [("ListWithLock", "add")]


def test_a_builtin_name_the_module_defines_is_not_the_builtin(tmp_path):
    calls = _calls(
        _tree(
            tmp_path,
            m="class Box:\n    def add(self, x):\n        return x\n\n"
            "def sorted(x):\n    return Box()\n\n"
            "def run(x):\n    held = sorted(x)\n    held.add(x)\n",
        )
    )

    placed = _placed(calls, "m", "run", "held.add")

    assert placed.unplaced != calls_mod.UNPLACED_OUTSIDE


def test_what_a_builtins_method_returns_is_not_read_so_the_call_stays_open(tmp_path):
    """``self.task_setupper_map = {}`` ... ``.get(key)``: the dict's values are not read here, so a class beside them is not all."""
    calls = _calls(
        _tree(
            tmp_path,
            m="class Setupper:\n    def initializeMods(self):\n        return 1\n\n"
            "class Processor:\n    def __init__(self):\n        self.task_setupper_map = {}\n\n"
            "    def run(self, key):\n        taskSetupper = self.task_setupper_map.get(key)\n"
            "        if taskSetupper is None:\n            taskSetupper = Setupper()\n"
            "        taskSetupper.initializeMods()\n",
        )
    )

    placed = _placed(calls, "m", "run", "taskSetupper.initializeMods")

    assert (_where(placed), placed.unplaced) == ([("Setupper", "initializeMods")], calls_mod.UNPLACED_OPEN)


def test_a_call_landing_outside_the_corpus_is_not_counted_as_a_call_the_list_misses(tmp_path):
    """``ListWithLock.append`` misses ``given.append`` -- its receiver's class is not known -- and not ``items.append``."""
    calls = _calls(_tree(tmp_path, m=_LISTS))

    (why,) = calls.missed(_method(calls, "m", "ListWithLock", "append"))

    assert why.startswith("append: 1 call(s) by its name not placed -- the receiver's class is not declared (given 1)")


def test_a_function_whose_calls_by_name_all_land_outside_says_so_and_not_that_nothing_names_it(tmp_path):
    """``WorkQueueMapper.dump``: ``json.dump(...)`` names it and lands in ``json``; ``in`` asks ``__contains__`` unread."""
    calls = _calls(
        _tree(
            tmp_path,
            m="import json\n\nclass Mapper:\n    def dump(self):\n        return 1\n\n    def unused(self):\n        return 2\n\n"
            "def save(x, f):\n    json.dump(x, f)\n    json.dump(x, f)\n",
        )
    )

    assert calls.missed(_method(calls, "m", "Mapper", "dump")) == [
        "dump: no call this reading places lands at it -- 2 call(s) by its name land outside the corpus (json 2)"
    ]
    assert calls.missed(_method(calls, "m", "Mapper", "unused")) == [
        "unused: no call in the corpus names it -- reached from outside"
    ]


def test_a_list_with_one_element_unsettled_settles_to_no_value_not_to_the_rest(tmp_path):
    """``[a, b]`` with ``b`` unknown is not ``{a}`` -- as a name with one unsettled write is not its other writes."""
    from bamboo.codemap import values

    roots = _tree(
        tmp_path,
        db=(
            "def get(other, more):\n"
            "    known = ['activated', 'throttled']\n"
            "    partly = ['activated', other]\n"
            "    spread = ['activated', *more]\n"
            "    return known, partly, spread\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "get")
    settle = values.handed(values.resolver(), calls)
    lists = {
        node.targets[0].id: node.value
        for node in ast.walk(func)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.List)
    }

    assert sorted(one.value for one in settle(lists["known"], func, "pkg/db.py")) == ["activated", "throttled"]
    assert settle(lists["partly"], func, "pkg/db.py") == []
    assert settle(lists["spread"], func, "pkg/db.py") == []


_PLUGINS = {
    "base": (
        "class PluginBase:\n"
        "    def __init__(self, job, logger):\n"
        "        self.logger = logger\n"
    ),
    "atlas": (
        "from pkg.base import PluginBase\n"
        "\n"
        "class AtlasPlugin(PluginBase):\n"
        "    def __init__(self, job, logger):\n"
        "        PluginBase.__init__(self, job, logger)\n"
    ),
    "dummy": "from pkg.base import PluginBase\n\nclass DummyPlugin(PluginBase):\n    pass\n",
    "config": "g_map = {}\n\ndef getPlugin(name):\n    return g_map[name]\n",
}


def test_a_call_on_a_local_holding_a_plugin_class_lands_at_the_constructors_of_its_family(tmp_path):
    """``setupper_plugin_class(...)`` builds what ``getPlugin`` returned, or the
    default class imported beside it: placed at the default's ``__init__`` and at
    the other plugins of its base, and open, since the configuration may name a
    class this reading cannot.  The constructors have that call as a caller."""
    roots = _tree(
        tmp_path,
        **_PLUGINS,
        m=(
            "from pkg import config\n"
            "\n"
            "def run(job, logger):\n"
            "    plugin_class = config.getPlugin('x')\n"
            "    if plugin_class is None:\n"
            "        from pkg.atlas import AtlasPlugin\n"
            "        plugin_class = AtlasPlugin\n"
            "    plugin_class(job, logger)\n"
        ),
    )
    calls = _calls(roots)

    placed = _placed(calls, "m", "run", "plugin_class")

    assert sorted((t.cls.name, t.func.name) for t in placed.targets) == [("AtlasPlugin", "__init__"), ("PluginBase", "__init__")]
    assert placed.unplaced == calls_mod.UNPLACED_OPEN
    for cls_name, file in (("AtlasPlugin", "atlas"), ("PluginBase", "base")):
        assert [site.call.lineno for site in calls.callers(_method(calls, file, cls_name, "__init__")) if site.file == "pkg/m.py"] == [8]


def test_a_plugin_class_is_read_from_an_instance_s_record_of_the_map_getplugin_returns_from(tmp_path):
    """``getPlugin`` returns ``g_map[name]``, which the code alone cannot say: a configuration fills it.  With one
    instance's record of ``g_map`` the call lands at what the record holds at any key, closed -- nothing (as on
    ATLAS's production server, ``{'adder_plugins': {}, 'setupper_plugins': {}}`` two keys down), so the default alone;
    DummyPlugin, on an instance configuring it, built by PluginBase's ``__init__`` --; a record naming a class
    outside the corpus, or a value not a class, leaves it open; without a record, as the code alone says.  The
    record is read from its file with a stamp; one naming what no module-level assignment of the corpus binds -- a
    module moved, a name renamed -- stops the reading rather than be read nowhere."""
    roots = _tree(
        tmp_path,
        **_PLUGINS,
        m=(
            "from pkg import config\n"
            "\n"
            "def run(job, logger):\n"
            "    plugin_class = config.getPlugin('x')\n"
            "    if plugin_class is None:\n"
            "        from pkg.atlas import AtlasPlugin\n"
            "        plugin_class = AtlasPlugin\n"
            "    plugin_class(job, logger)\n"
        ),
    )
    record = tmp_path / "record.json"
    record.write_text(
        '{"instance": "one", "values": [{"file": "pkg/config.py", "name": "g_map",'
        ' "value": {"x": {"class": "pkg.dummy.DummyPlugin"}}}]}'
    )

    def placed(recorded):
        one = _placed(calls_mod.Calls(calls_mod.Types(roots, {}, recorded)), "m", "run", "plugin_class")
        return sorted(t.cls.name for t in one.targets), one.unplaced

    read, stamp = calls_mod.read_recorded(record)
    key = ("pkg/config.py", "g_map")
    assert read == {key: {"x": calls_mod.RecordedClass("pkg.dummy.DummyPlugin")}}
    assert stamp.startswith(f"{record}: one, 1 value(s), ")
    assert placed({key: {}}) == (["AtlasPlugin"], "")
    assert placed(read) == (["AtlasPlugin", "PluginBase"], "")
    assert placed({key: {"x": calls_mod.RecordedClass("elsewhere.Plugin")}})[1] == calls_mod.UNPLACED_OPEN
    assert placed({key: {"x": {}}})[1] == calls_mod.UNPLACED_OPEN
    assert placed(None) == (["AtlasPlugin", "PluginBase"], calls_mod.UNPLACED_OPEN)
    for stale in (("pkg/config.py", "g_other"), ("pkg/moved.py", "g_map")):
        with pytest.raises(ValueError, match="no module-level assignment binds"):
            calls_mod.Types(roots, {}, {stale: {}})


def test_a_field_holding_a_plugin_class_is_read_through_the_method_that_returns_it(tmp_path):
    """``AdderGen`` keeps its class in ``self.adder_plugin_class``, set from
    ``get_plugin_class()``, which returns that field."""
    roots = _tree(
        tmp_path,
        **_PLUGINS,
        m=(
            "from pkg import config\n"
            "from pkg.atlas import AtlasPlugin\n"
            "\n"
            "class Gen:\n"
            "    def get_plugin_class(self):\n"
            "        self.plugin_class = config.getPlugin('x')\n"
            "        if self.plugin_class is None:\n"
            "            self.plugin_class = AtlasPlugin\n"
            "        return self.plugin_class\n"
            "\n"
            "    def run(self, job):\n"
            "        self.plugin_class = self.get_plugin_class()\n"
            "        self.plugin = self.plugin_class(job, self.logger)\n"
        ),
    )
    calls = _calls(roots)

    placed = _placed(calls, "m", "run", "self.plugin_class")

    assert sorted(t.cls.name for t in placed.targets) == ["AtlasPlugin", "PluginBase"]
    assert placed.unplaced == calls_mod.UNPLACED_OPEN


def test_a_local_holding_one_class_only_lands_there_closed_and_one_holding_nothing_readable_stays_unplaced(tmp_path):
    """The family is taken only beside a binding this cannot read."""
    roots = _tree(
        tmp_path,
        **_PLUGINS,
        m=(
            "from pkg import config\n"
            "from pkg.atlas import AtlasPlugin\n"
            "\n"
            "def known(job, logger):\n"
            "    plugin_class = AtlasPlugin\n"
            "    plugin_class(job, logger)\n"
            "\n"
            "def unknown(job, logger):\n"
            "    other_class = config.getPlugin('x')\n"
            "    other_class(job, logger)\n"
        ),
    )
    calls = _calls(roots)

    known = _placed(calls, "m", "known", "plugin_class")
    unknown = _placed(calls, "m", "unknown", "other_class")

    assert [(t.cls.name, known.unplaced) for t in known.targets] == [("AtlasPlugin", "")]
    assert (unknown.targets, unknown.unplaced) == ((), calls_mod.UNPLACED_NAME)


# -- the class a method is looked up for --------------------------------------

_WORKERS = {
    "threads": (
        "import threading\n\n"
        "class WorkerThread(threading.Thread):\n"
        "    def runImpl(self):\n"
        "        raise NotImplementedError\n\n"
        "    def run(self):\n"
        "        self.runImpl()\n"
    ),
    "gen": (
        "from pkg.threads import WorkerThread\n\n"
        "class JobGeneratorThread(WorkerThread):\n"
        "    def runImpl(self):\n"
        "        return 'gen'\n\n"
        "def generate():\n"
        "    thr = JobGeneratorThread()\n"
        "    thr.start()\n"
    ),
    "cmd": (
        "from pkg.threads import WorkerThread\n\n"
        "class TaskCommandoThread(WorkerThread):\n"
        "    def runImpl(self):\n"
        "        return 'cmd'\n\n"
        "def command():\n"
        "    thr = TaskCommandoThread()\n"
        "    thr.start()\n"
    ),
}


def _class(calls, file, name):
    tree = calls.types.tree(f"{PACKAGE}/{file}.py")
    return f"{PACKAGE}/{file}.py", next(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == name)


def _landed(placed):
    return sorted((one.cls.name, one.func.name, [cls.name for _file, cls in one.bound]) for one in placed.targets)


def test_a_call_on_self_lands_at_the_definition_each_class_the_object_can_be_finds(tmp_path):
    """``self.runImpl()`` in ``WorkerThread.run`` runs the subclass's ``runImpl`` on a subclass's object, not the stub."""
    calls = _calls(_tree(tmp_path, **_WORKERS))

    placed = _placed(calls, "threads", "run", "self.runImpl")

    assert _landed(placed) == [
        ("JobGeneratorThread", "runImpl", ["JobGeneratorThread"]),
        ("TaskCommandoThread", "runImpl", ["TaskCommandoThread"]),
        ("WorkerThread", "runImpl", ["WorkerThread"]),
    ]
    assert placed.unplaced == ""


def test_a_method_found_by_inheritance_runs_as_the_class_it_was_looked_up_for(tmp_path):
    """Entered as JobGeneratorThread's ``run``, ``self.runImpl()`` is JobGeneratorThread's alone."""
    calls = _calls(_tree(tmp_path, **_WORKERS))
    func = _function(calls, "threads", "run")
    call = _call_in(func, "self.runImpl")

    placed = calls.callees("pkg/threads.py", func, call, (_class(calls, "gen", "JobGeneratorThread"),))

    assert _landed(placed) == [("JobGeneratorThread", "runImpl", ["JobGeneratorThread"])]


def test_start_on_a_thread_runs_its_run_on_another_thread_as_its_own_class(tmp_path):
    """``thr.start()`` is ``WorkerThread.run`` run as JobGeneratorThread's, and nothing ``run`` returns comes back."""
    calls = _calls(_tree(tmp_path, **_WORKERS))

    placed = _placed(calls, "gen", "generate", "thr.start")

    assert _landed(placed) == [("WorkerThread", "run", ["JobGeneratorThread"])]
    assert placed.thread
    (run,) = placed.targets
    assert "start" in calls.spellings(run)
    # Called by the start() of a JobGeneratorThread, not of a TaskCommandoThread.
    assert [site.owner for site in calls.callers(run)] == ["pkg/gen.py::generate"]
    assert sorted(site.owner for site in calls.callers(run._replace(bound=()))) == ["pkg/cmd.py::command", "pkg/gen.py::generate"]


def test_called_from_takes_the_hop_out_on_the_class_the_first_hop_lands_for(tmp_path):
    """JobGeneratorThread.runImpl is reached from WorkerThread.run, and that from JobGeneratorThread's start() only."""
    calls = _calls(_tree(tmp_path, **_WORKERS))
    where, cls = _class(calls, "gen", "JobGeneratorThread")
    runimpl = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "runImpl")

    assert calls.called_from(calls_mod.Target(where, runimpl, cls)) == ["pkg/gen.py:9 -> pkg/threads.py:8"]


def _statement_of(call):
    return next(one for one in pathcond.ancestors(call) if isinstance(one, ast.stmt))


def test_a_called_from_entry_reads_back_to_the_statements_of_its_calls(tmp_path):
    """Each hop of ``called_from`` is the statement holding the call ``callers`` placed, in the same tree, found by
    its line: ``thr.start()`` spells ``start`` and runs ``run``."""
    calls = _calls(_tree(tmp_path, **_WORKERS))
    where, cls = _class(calls, "gen", "JobGeneratorThread")
    func = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "runImpl")
    runimpl = calls_mod.Target(where, func, cls)
    (entry,) = calls.called_from(runimpl)

    assert [[ast.unparse(stmt) for stmt in hop] for hop in calls_mod.call_chain(tmp_path, entry)] == [
        ["thr.start()"],
        ["self.runImpl()"],
    ]
    sites = calls.callers(runimpl) + calls.callers(_method(calls, "threads", "WorkerThread", "run")._replace(bound=()))
    assert len(sites) == 3
    for site in sites:
        assert calls_mod.call_statements(tmp_path, calls.hop(site)) == [_statement_of(site.call)]


def test_a_hop_at_a_construction_names_the_statement_that_builds_the_object(tmp_path):
    """``Mapper(buffer)`` is placed at ``Mapper.__init__``; the hop names the assignment, whose guards are read as
    any statement's are."""
    calls = _calls(
        _tree(
            tmp_path,
            m=(
                "class Mapper:\n"
                "    def __init__(self, buffer):\n"
                "        self.buffer = buffer\n\n"
                "def make(buffer):\n"
                "    if buffer:\n"
                "        mapper = Mapper(buffer)\n"
                "        return mapper\n"
            ),
        )
    )
    init = _method(calls, "m", "Mapper", "__init__")

    assert calls.called_from(init) == ["pkg/m.py:7"]
    (stmt,) = calls_mod.call_statements(tmp_path, "pkg/m.py:7")
    assert ast.unparse(stmt) == "mapper = Mapper(buffer)"
    assert pathcond.path_condition(stmt) == ["buffer"]


def test_a_hop_is_read_by_its_line_whatever_follows_it_or_shares_it(tmp_path):
    """A hop placed open reads as its line; a line of two statements names both; a file that will not read, none."""
    calls = _calls(_tree(tmp_path, m=_FEEDER, two="def g(x):\n    return x\n\ndef f():\n    g(1); g(2)\n"))
    buffer = _method(calls, "m", "Buffer", "getTask")
    (site,) = calls.callers(buffer)
    (entry,) = calls.called_from(buffer)

    assert "(placed open -- " in entry
    assert calls_mod.call_statements(tmp_path, entry) == [_statement_of(site.call)]
    assert [ast.unparse(stmt) for stmt in calls_mod.call_statements(tmp_path, "pkg/two.py:5")] == ["g(1)", "g(2)"]
    assert calls_mod.call_statements(tmp_path, "pkg/none.py:5") == []


def test_a_call_on_self_in_a_mixin_lands_at_the_sibling_base_that_defines_it(tmp_path):
    """``self.fetch()`` in mixin A runs B's on a P(A, B) -- found by P's method resolution order."""
    calls = _calls(
        _tree(
            tmp_path,
            m=(
                "class A:\n    def go(self):\n        return self.fetch()\n\n"
                "class B:\n    def fetch(self):\n        return 1\n\n"
                "class P(A, B):\n    pass\n"
            ),
        )
    )

    placed = _placed(calls, "m", "go", "self.fetch")

    assert _landed(placed) == [("B", "fetch", ["P"])]
    assert placed.unplaced == ""


def test_a_copy_is_an_object_of_the_class_it_copies_unless_the_class_copies_itself(tmp_path):
    """``copy.copy(x)`` is what ``x`` is; a class defining ``__copy__`` is what that returns."""
    roots = _tree(
        tmp_path,
        m=(
            "import copy\n"
            "from copy import deepcopy\n"
            "\n"
            "class Job:\n"
            "    def run(self):\n"
            "        pass\n"
            "\n"
            "class Other:\n"
            "    pass\n"
            "\n"
            "class Selfish:\n"
            "    def __copy__(self) -> Other:\n"
            "        return Other()\n"
            "\n"
            "def shallow(job: Job):\n"
            "    clone = copy.copy(job)\n"
            "    clone.run()\n"
            "\n"
            "def deep(job: Job):\n"
            "    return deepcopy(job)\n"
            "\n"
            "def hooked(thing: Selfish):\n"
            "    return copy.copy(thing)\n"
            "\n"
            "def untyped(job):\n"
            "    held = Job()\n"
            "    clone = copy.copy(held)\n"
            "    clone.run()\n"
        ),
    )
    calls = _calls(roots)
    types = calls.types

    def declared(name, text):
        func = _function(calls, "m", name)
        node = next(n for n in ast.walk(func) if isinstance(n, ast.Call) and ast.unparse(n) == text)
        return sorted(cls.name for _file, cls in types.declared("pkg/m.py", func, node) or ())

    assert declared("shallow", "copy.copy(job)") == ["Job"]
    assert declared("deep", "deepcopy(job)") == ["Job"]
    assert declared("hooked", "copy.copy(thing)") == ["Other"]
    # Where nothing declares the copied value, it is read from the values.
    assert [t.cls.name for t in _placed(calls, "m", "untyped", "clone.run").targets] == ["Job"]
    assert [t.cls.name for t in _placed(calls, "m", "shallow", "clone.run").targets] == ["Job"]


_GENERIC_FACTORY = '''\
from typing import Generic, TypeVar

T = TypeVar("T")


class FactoryBase(Generic[T]):
    def getImpl(self, vo: str) -> T | None:
        return None

    def requireImpl(self, vo: str) -> T:
        raise NotImplementedError
'''

_GENERIC_PLUGINS = '''\
class PluginBase:
    def doAction(self):
        return 1


class AtlasPlugin(PluginBase):
    def doAction(self):
        return 2
'''


def test_a_generic_class_given_a_class_hands_it_back_where_its_methods_return_the_parameter(tmp_path):
    """``class WatchDog(JediKnight, FactoryBase[WatchDogBase])`` and ``implFactory:
    FactoryBase[PostProcessorBase]``: ``getImpl(...) -> T | None`` is the plugin family, as PanDA
    says ("FactoryBase[WatchDogBase] lets the knight call it").  Read without the parameter, the
    impl's calls were holes ("declared T, not read")."""
    roots = _tree(
        tmp_path,
        factory=_GENERIC_FACTORY,
        plugins=_GENERIC_PLUGINS,
        m='''\
from pkg.factory import FactoryBase
from pkg.plugins import PluginBase


class Knight(FactoryBase[PluginBase]):
    def start(self):
        impl = self.getImpl("atlas")
        impl.doAction()


class Broker(FactoryBase[PluginBase]):
    pass


class Thread:
    def __init__(self, implFactory: FactoryBase[PluginBase]):
        self.implFactory = implFactory

    def run(self):
        impl = self.implFactory.getImpl("atlas")
        impl.doAction()


def build(factory: FactoryBase[PluginBase], broker: Broker):
    factory.requireImpl("atlas").doAction()
    broker.requireImpl("atlas").doAction()


def unbound(factory: FactoryBase):
    factory.requireImpl("atlas").doAction()
''',
    )
    calls = _calls(roots)

    def landed(func, text):
        return sorted(t.cls.name for t in _placed(calls, "m", func, text).targets)

    plugins = ["AtlasPlugin", "PluginBase"]
    assert landed("start", "impl.doAction") == plugins
    assert landed("run", "self.implFactory.getImpl") == ["FactoryBase"]
    assert landed("run", "impl.doAction") == plugins
    assert landed("build", "factory.requireImpl('atlas').doAction") == plugins
    assert landed("build", "broker.requireImpl('atlas').doAction") == plugins
    # A parameter nothing here binds is each class the corpus binds it to: PluginBase.
    assert landed("unbound", "factory.requireImpl") == ["FactoryBase"]
    assert landed("unbound", "factory.requireImpl('atlas').doAction") == plugins


_GENERIC_HOLDER = '''\
from typing import Generic, Protocol, TypeVar


class _Plugin(Protocol):
    def refresh(self) -> None: ...


T = TypeVar("T", bound=_Plugin)


class FactoryBase(Generic[T]):
    def __init__(self) -> None:
        self.implMap: dict[str, dict[str, T]] = {}

    def getImpl(self, vo: str, sub: str) -> T | None:
        voImplMap = self.implMap[vo]
        tmpImpl = voImplMap[sub]
        tmpImpl.refresh()
        return tmpImpl

    def requireImpl(self, vo: str, sub: str) -> T:
        impl = self.getImpl(vo, sub)
        impl.refresh()
        return impl
'''

_REFRESHED_PLUGINS = '''\
class BrokerBase:
    def refresh(self) -> None:
        pass


class AtlasBroker(BrokerBase):
    def refresh(self) -> None:
        pass


class DogBase:
    def refresh(self) -> None:
        pass


class Unrelated:
    def refresh(self) -> None:
        pass
'''


def test_a_type_parameter_inside_its_generic_class_is_what_the_class_of_self_binds_it_to(tmp_path):
    """``FactoryBase.getImpl``: ``tmpImpl = voImplMap[sub]``, ``voImplMap = self.implMap[vo]``, ``self.implMap:
    dict[str, dict[str, T]]``.  ``tmpImpl.refresh()`` lands at the family ``self``'s class binds ``T`` to -- read as
    no subclass, at each family the corpus binds it to -- and not at every ``refresh``: undeclared, it was placed by
    the name at JEDI's 12, the ``_Plugin`` stub's and a decorator's among them (FGT)."""
    roots = _tree(
        tmp_path,
        factory=_GENERIC_HOLDER,
        plugins=_REFRESHED_PLUGINS,
        m='''\
from pkg.factory import FactoryBase
from pkg.plugins import BrokerBase, DogBase


class Broker(FactoryBase[BrokerBase]):
    pass


class WatchDog(FactoryBase[DogBase]):
    pass
''',
    )
    calls = _calls(roots)
    module = f"{PACKAGE}/m.py"
    broker = next(n for n in ast.walk(calls.types.tree(module)) if isinstance(n, ast.ClassDef) and n.name == "Broker")

    def landed(func_name, text, bound=()):
        func = _function(calls, "factory", func_name)
        placed = calls.callees(f"{PACKAGE}/factory.py", func, _call_in(func, text), bound)
        return sorted(t.cls.name for t in placed.targets)

    families = ["AtlasBroker", "BrokerBase", "DogBase"]
    assert landed("getImpl", "tmpImpl.refresh") == families
    assert landed("getImpl", "tmpImpl.refresh", ((module, broker),)) == ["AtlasBroker", "BrokerBase"]
    # What a method of ``self`` returns, declared ``T``, is read so too.
    assert landed("requireImpl", "impl.refresh") == families
    assert landed("requireImpl", "impl.refresh", ((module, broker),)) == ["AtlasBroker", "BrokerBase"]


def test_an_alias_of_a_containers_element_is_declared_as_the_element(tmp_path):
    """``row = self.sites[a]`` then ``row[b].check()``, ``self.sites: dict[str, dict[str, Site]]``: ``row`` is
    declared ``dict[str, Site]``, so ``row[b]`` is a ``Site``."""
    roots = _tree(
        tmp_path,
        m='''\
class Site:
    def check(self) -> None:
        pass


class Other:
    def check(self) -> None:
        pass


class Mapper:
    def __init__(self) -> None:
        self.sites: dict[str, dict[str, Site]] = {}

    def run(self, a: str, b: str) -> None:
        row = self.sites[a]
        row[b].check()
''',
    )
    calls = _calls(roots)

    assert [t.cls.name for t in _placed(calls, "m", "run", "row[b].check").targets] == ["Site"]


def test_a_field_declared_with_a_descriptor_reads_as_what_its_get_returns(tmp_path):
    """``PandaID: SpecColumn[int]`` (spec_column.py) is an ``int`` or ``"NULL"`` on an instance, not
    a ``SpecColumn``: a subscripted generic stating its class must not make every spec column one."""
    roots = _tree(
        tmp_path,
        col='''\
from typing import Generic, Literal, TypeVar

_T = TypeVar("_T")
Null = Literal["NULL"]


class SpecColumn(Generic[_T]):
    def __get__(self, obj: object, objtype: "type | None" = None) -> "_T | Null":
        raise NotImplementedError
''',
        m='''\
from pkg.col import SpecColumn


class Site:
    def go(self):
        return 1


class JobSpec:
    PandaID: SpecColumn[int]
    site: SpecColumn[Site]
    plain: Site
''',
    )
    calls = _calls(roots)
    file = f"{PACKAGE}/m.py"
    spec = calls.types.class_def(file, "JobSpec")

    def read(field):
        found = calls.types.of_field(file, spec, field, 0)
        return sorted(cls.name for _where, cls in found) if found else None

    assert read("PandaID") is None
    assert read("site") == ["Site"]
    assert read("plain") == ["Site"]


_TIMED = (
    "import threading\n\n"
    "class Timed:\n"
    "    def __init__(self, method, timeout):\n"
    "        self.method = method\n"
    "        self.result = None\n\n"
    "    def __call__(self, *var, **kwargs):\n"
    "        self.result = self.method(*var, **kwargs)\n\n"
    "    def run(self, *var, **kwargs):\n"
    "        thr = threading.Thread(target=self, args=var, kwargs=kwargs)\n"
    "        thr.start()\n"
    "        thr.join()\n"
)
_UPDATING = "class Buffer:\n    def update(self, job_id, param):\n        return 1\n"


def _api(body: str = "") -> str:
    return (
        "from pkg.timed import Timed\n"
        "from pkg.buffer import Buffer\n\n"
        "buffer: Buffer = None\n\n"
        "def log(value):\n"
        "    return value\n\n"
        "def update(job_id, param):\n"
        "    timed = Timed(buffer.update, 10)\n"
        "    timed.run(job_id, param)\n"
        f"{body}"
        "    return timed.result\n"
    )


def test_a_call_on_an_object_built_with_a_function_it_hands_its_arguments_to_lands_at_the_function(tmp_path):
    """``Timed`` keeps ``method``; ``run`` starts a thread on the object with its own arguments and joins it, and the
    thread's ``__call__`` calls ``method`` with them: ``timed.run(job_id, param)`` calls ``buffer.update(job_id,
    param)`` and returns nothing, keeping what it returns in ``timed.result``.  It is placed there, handed its
    arguments as a call of it is, run on ``buffer``, and is among ``update``'s callers -- which leave nothing missed
    -- and the read of ``buffer.update`` that built the object is one whose every call hands it on."""
    roots = _tree(tmp_path, timed=_TIMED, buffer=_UPDATING, api=_api())
    calls = _calls(roots)
    func = _function(calls, "api", "update")
    call = _call_in(func, "timed.run")

    placed = calls.callees("pkg/api.py", func, call)

    (target,) = placed.targets
    assert (target.file, target.func.name) == ("pkg/buffer.py", "update")
    assert [ast.unparse(one) for one in placed.forwarded] == ["buffer.update"]
    assert (placed.thread, placed.on_class, placed.returns_none, placed.kept_at) == (False, False, True, "result")
    assert ast.unparse(calls.made_on("pkg/api.py", func, call)) == "buffer"
    (site,) = calls.callers(target)
    assert site.call is call
    assert {name: ast.unparse(value) for name, value in calls.handed(site, target).items()} == {
        "job_id": "job_id",
        "param": "param",
    }
    assert calls.missed(target) == []
    timed = calls.types.class_named("pkg/api.py", ast.Name(id="Timed", ctx=ast.Load()))
    assert (calls.forwarding(timed, "run"), calls.forwarding(timed, "__call__")) == ("method", "method")
    assert calls.forwarded_reads() == {id(placed.forwarded[0])}


def test_a_wrapper_hands_its_arguments_on_by_calling_the_function_or_itself(tmp_path):
    """The three ways a method hands its own arguments to the function the object keeps: calling it, calling the
    object -- whose ``__call__`` calls it --, or a thread started on the object and joined.  These drop what it
    returns: the object keeps none of it."""
    forms = {
        "direct": "    def run(self, *var, **kwargs):\n        self.method(*var, **kwargs)\n",
        "called": (
            "    def __call__(self, *var):\n        self.method(*var)\n\n"
            "    def run(self, *var):\n        self(*var)\n"
        ),
    }
    for name, body in forms.items():
        wrapper = f"class Timed:\n    def __init__(self, method, timeout):\n        self.method = method\n\n{body}"
        calls = _calls(_tree(tmp_path / name, timed=wrapper, buffer=_UPDATING, api=_api()))
        placed = _placed(calls, "api", "update", "timed.run")
        assert [(one.file, one.func.name) for one in placed.targets] == [("pkg/buffer.py", "update")], name
        assert placed.kept_at == "", name


def test_a_wrapper_or_an_object_whose_function_may_be_called_some_other_way_is_not_read_through(tmp_path):
    """Not read through, and the call stays on the wrapper's method: a method returning what the function returns (the
    call's value is no longer None), a thread not joined, a field read some other way in the class, an argument
    added; and an object handed on, its field read, or bound otherwise.  The function built in is then read as a
    value, as any function handed is."""
    wrappers = {
        "returns": "    def run(self, *var, **kwargs):\n        return self.method(*var, **kwargs)\n",
        "unjoined": (
            "    def __call__(self, *var, **kwargs):\n        self.result = self.method(*var, **kwargs)\n\n"
            "    def run(self, *var, **kwargs):\n"
            "        thr = threading.Thread(target=self, args=var, kwargs=kwargs)\n"
            "        thr.start()\n"
        ),
        "peeked": (
            "    def run(self, *var, **kwargs):\n        self.method(*var, **kwargs)\n\n"
            "    def peek(self):\n        return self.method\n"
        ),
        "added": "    def run(self, *var, **kwargs):\n        self.method(*var, 1, **kwargs)\n",
    }
    for name, body in wrappers.items():
        wrapper = (
            "import threading\n\n"
            f"class Timed:\n    def __init__(self, method, timeout):\n        self.method = method\n\n{body}"
        )
        calls = _calls(_tree(tmp_path / name, timed=wrapper, buffer=_UPDATING, api=_api()))
        placed = _placed(calls, "api", "update", "timed.run")
        assert placed.forwarded == (), name
        assert [one.func.name for one in placed.targets] == ["run"], name
        assert calls.forwarded_reads() == set(), name
    uses = {
        "handed": "    log(timed)\n",
        "field": "    log(timed.method)\n",
        "rebound": "    timed = log(None)\n",
    }
    for name, body in uses.items():
        calls = _calls(_tree(tmp_path / f"use_{name}", timed=_TIMED, buffer=_UPDATING, api=_api(body)))
        placed = _placed(calls, "api", "update", "timed.run")
        assert placed.forwarded == (), name
        assert calls.forwarded_reads() == set(), name


_CONTAINERS_DECLARED = '''
from collections.abc import Collection
from typing import Generator, Iterator

class Spec:
    def check(self):
        pass

def made() -> Generator[Spec, None, None]:
    yield Spec()

def run(specs: Collection[Spec], queue: Iterator[Spec], by_name: dict[str, Spec]):
    for spec in specs:
        spec.check()
    for one in made():
        one.check()
    for other in queue:
        other.check()
    by_name["x"].check()
'''


def test_a_loop_takes_a_collections_element_and_a_generators_first_argument(tmp_path):
    """``Collection[Spec]`` holds ``Spec``s as ``list[Spec]`` does, ``Generator[Spec, None, None]`` yields its first
    argument, not the three, and ``dict[str, Spec]``'s subscript is its value (callfacts.CONTAINERS)."""
    calls = _calls(_tree(tmp_path, m=_CONTAINERS_DECLARED))
    for text in ("spec.check", "one.check", "other.check", "by_name['x'].check"):
        assert _where(_placed(calls, "m", "run", text)) == [("Spec", "check")], text


_OPTIONAL_CONTAINERS = """
from typing import Optional

class Spec:
    def check(self):
        pass

def run(specs: list[Spec] | None = None, others: Optional[list[Spec]] = None, by_name: dict[str, Spec] | None = None):
    if specs:
        for spec in specs:
            spec.check()
    if others:
        for other in others:
            other.check()
        others[0].check()
    if by_name:
        by_name["x"].check()
"""


def test_none_is_left_out_of_a_containers_union_for_its_element(tmp_path):
    """``list[Spec] | None`` and ``Optional[list[Spec]]`` hold ``Spec``s as ``list[Spec]`` does: a loop over one, or a
    subscript of one, is on the container (upsert_workflow_entities' ``data_specs: list[WFDataSpec] | None``)."""
    calls = _calls(_tree(tmp_path, m=_OPTIONAL_CONTAINERS))
    for text in ("spec.check", "other.check", "others[0].check", "by_name['x'].check"):
        assert _where(_placed(calls, "m", "run", text)) == [("Spec", "check")], text


def test_an_arm_the_constants_of_a_route_rule_out_names_the_route(tmp_path):
    """``getTaskWithID_JEDI``'s shape: ``lockedBy`` is written under ``if lock:``, so a route handing ``lock`` the
    default ``False`` -- the facade's own default, or a literal -- never runs that arm, and says so
    (:func:`sqlwrite.routes_ruling_out`, read into ``Branch.not_run_on``); one handing a caller's parameter may run it.
    The arm outside the test runs on every route."""
    from bamboo.codemap.panda.recognizers import sqlwrite

    roots = _tree(
        tmp_path,
        db=(
            "def get_task(task, task_id, lock=False, pid=None):\n"
            "    if lock:\n"
            "        task.lockedBy = pid\n"
            "    task.status = 'x'\n"
        ),
        tb=("from pkg.db import get_task\n\ndef forward(task, task_id, lock=False, pid=None):\n"
            "    return get_task(task, task_id, lock, pid)\n"),
        main=(
            "from pkg.db import get_task\n"
            "from pkg.tb import forward\n"
            "\n"
            "def feed(task, real_run, pid):\n    forward(task, 1, real_run, pid)\n"
            "\n"
            "def peek(task):\n    forward(task, 1)\n"
            "\n"
            "def direct(task):\n    get_task(task, 2, False, None)\n"
        ),
    )
    calls = _calls(roots)
    func = _function(calls, "db", "get_task")
    locked, status = sqlwrite.routes_ruling_out(calls, "pkg/db.py", func, [(3,), (4,)])

    assert sorted(locked) == [["pkg/main.py:11"], ["pkg/tb.py:4", "pkg/main.py:8"]]
    assert status == []


_NESTED_SCOPES = '''
import os


def outer(a, b=lambda x: x + 1):
    if a:
        def inner(c):
            return [c for c in range(3)]
    else:
        class Inner:
            def method(self):
                return self
    try:
        def inner(c):
            return c
    except ValueError:
        pass
    key = sorted([a, b], key=lambda one: one)
    return inner, key


class Top:
    attr = 1

    def run(self):
        return outer(self.attr)
'''


def _own_nodes_walked(scope):
    for child in ast.iter_child_nodes(scope):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield child
        yield from _own_nodes_walked(child)


def _bound_defs_walked(scope):
    for child in ast.iter_child_nodes(scope):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield child
        elif not isinstance(child, ast.Lambda):
            yield from _bound_defs_walked(child)


_ASKED = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.If, ast.Try, ast.For)


@pytest.mark.parametrize(
    "source", [_NESTED_SCOPES, Path(calls_mod.__file__).read_text()], ids=["nested", "calls-module"]
)
def test_a_scopes_own_nodes_and_defs_read_once_are_what_walking_it_gives_in_its_order(source):
    """:func:`own_nodes` and :func:`bound_defs` keep what they read of a scope: the same nodes, in the same order, as
    walking the scope gives -- on the first ask, and on the next, from what was kept.  A statement that is no scope is
    read each time."""
    tree = ast.parse(source)
    asked = [node for node in ast.walk(tree) if isinstance(node, _ASKED)]
    assert len(asked) > 5
    for _ in range(2):
        for node in asked:
            assert [id(one) for one in calls_mod.own_nodes(node)] == [id(one) for one in _own_nodes_walked(node)]
            assert [id(one) for one in calls_mod.bound_defs(node)] == [id(one) for one in _bound_defs_walked(node)]
    if source == _NESTED_SCOPES:
        (outer,) = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "outer"]
        assert [one.name for one in calls_mod.bound_defs(outer)] == ["inner", "Inner", "inner"]


_OWNERS = """\
from typing import overload


def solo():
    def inner():
        pass


def run():
    pass


class A:
    def run(self):
        pass


class B:
    def run(self):
        pass


class C:
    @property
    def value(self):
        return 1

    @value.setter
    def value(self, given):
        pass


@overload
def clean(x: int) -> int: ...
@overload
def clean(x: str) -> str: ...
def clean(x):
    return x
"""


def test_an_owner_names_a_function_bare_where_its_module_defines_the_name_once_else_by_its_id() -> None:
    """``run`` is defined three times in the module, so each is named by its id -- the top-level one ``run``, the
    methods ``A.run`` and ``B.run`` --; ``solo`` and the nested ``inner`` once, so bare.  A property's setter repeats
    its getter's name in one scope: ``C.value`` and ``C.value#2``.  ``clean``'s ``@overload`` stubs do not count, so
    it is bare, and the name finds the body that runs.  The id spells a function too (``solo.inner``), not the bare name of a repeated one.  An owner's bare name drops the nesting and the ``#n``."""
    tree = ast.parse(_OWNERS)
    pathcond.attach_parents(tree)
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    named = sorted((node.lineno, calls_mod.def_name(node)) for node in functions)
    assert named == [
        (4, "solo"),
        (5, "inner"),
        (9, "run"),
        (14, "A.run"),
        (19, "B.run"),
        (25, "C.value"),
        (29, "C.value#2"),
        (34, "clean"),
        (36, "clean"),
        (37, "clean"),
    ]
    for line, spelled in named:
        if spelled != "clean":
            assert calls_mod.def_named(tree, spelled).lineno == line  # type: ignore[union-attr]
    assert calls_mod.def_named(tree, "clean").lineno == 37  # type: ignore[union-attr]
    assert calls_mod.def_named(tree, "C") is None
    inner = calls_mod.def_named(tree, "solo.inner")
    assert inner is calls_mod.def_named(tree, "inner") and inner is not None
    assert calls_mod.spells(inner, "inner") and calls_mod.spells(inner, "solo.inner")
    method = calls_mod.def_named(tree, "A.run")
    assert method is not None and not calls_mod.spells(method, "run")
    assert calls_mod.def_name(ast.parse("def loose(): pass").body[0]) == "loose"
    assert [calls_mod.bare_name(f"f.py::{spelled}") for spelled in ("A.run", "C.value#2", "solo")] == [
        "run",
        "value",
        "solo",
    ]


def test_a_spread_mapping_hands_the_constant_it_certainly_holds_under_a_name():
    """``bulk_insert_new_jobs`` calls ``insertNewJob(*args, **kwargs)`` right after ``kwargs.update(new_kwargs)``,
    ``new_kwargs`` a display holding ``"no_late_bulk_exec": False`` and stored into at another key: the spread hands
    that ``False``.  A store at the key decides too; a statement touching the mapping otherwise says nothing."""
    from bamboo.codemap import calls as C
    from bamboo.codemap.pathcond import attach_parents

    text = (
        "def bulk(self, args, kwargs, more):\n"
        "    new_kwargs = {'no_late_bulk_exec': False, 'extracted': {}}\n"
        "    if more:\n"
        "        new_kwargs['new_jobset_id'] = 1\n"
        "    kwargs.update(new_kwargs)\n"
        "    self.insert(*args, **kwargs)\n"
        "    kwargs['flag'] = True\n"
        "    self.insert(**kwargs)\n"
        "    kwargs.pop('flag')\n"
        "    self.insert(**kwargs)\n"
    )
    tree = ast.parse(text)
    attach_parents(tree)
    func = tree.body[0]
    first, second, third = [node for node in ast.walk(func) if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "insert"]
    held = C.spread_constant(func, first, "kwargs", "no_late_bulk_exec")
    assert isinstance(held, ast.Constant) and held.value is False
    assert C.spread_constant(func, first, "kwargs", "new_jobset_id") is None
    assert C.spread_constant(func, first, "kwargs", "absent") is None
    flag = C.spread_constant(func, second, "kwargs", "flag")
    assert isinstance(flag, ast.Constant) and flag.value is True
    assert C.spread_constant(func, second, "kwargs", "no_late_bulk_exec").value is False
    assert C.spread_constant(func, third, "kwargs", "no_late_bulk_exec") is None
