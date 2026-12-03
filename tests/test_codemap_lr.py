"""A run on laid rows (LR) -- ``codemap.panda.runnable``'s :attr:`Runnable.laid` / :attr:`Runnable.built` and the
``returned`` ask, ``codemap.panda.rundef``'s run with *laid*, ``codemap.panda.laid.from_table`` -- on the shape of
``EntityModule.is_valid_share`` / ``get_share_for_task``: a proxy's ``reload_shares`` builds a tree of shares from
``get_shares``' rows (the top level, then each node's children, recursively), normalizes it, stores its leaves in
``self.leave_shares``, and only then reads another table and stores other fields."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.evaluate import UNKNOWN
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    KEY_ROWS,
    Anchor,
    Branch,
    HeldSource,
    JunctionNode,
    ReadSiteNode,
    Runnable,
    SourceModule,
    WriteFrom,
)
from bamboo.codemap.panda import laid, rundef, runnable, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import sqlwrite

SHARES = "pandaserver/taskbuffer/Shares.py"
PROXY = "pandaserver/taskbuffer/Proxy.py"
TASK = "pandaserver/taskbuffer/Task.py"
DRIVER = "pandaserver/taskbuffer/Driver.py"

SOURCES = {
    SHARES: """\
        class Node:
            def __init__(self):
                self.children = []

            def get_leaves(self, leaves=None):
                if leaves is None:
                    leaves = []
                if not self.children:
                    assert isinstance(self, Share)
                    leaves.append(self)
                    return leaves
                for child in self.children:
                    child.get_leaves(leaves)
                return leaves


        class Share(Node):
            _attributes = ("name", "value", "parent", "label")

            def __init__(self, name, value, parent, label):
                for attr in self._attributes:
                    setattr(self, attr, None)
                Node.__init__(self)
                self.name = name
                self.value = value
                self.parent = parent
                self.label = label

            def normalize(self, multiplier=100, divider=100):
                self.value *= multiplier * 1.0 / divider
                if not self.children:
                    return
                divider = 0
                for child in self.children:
                    divider += child.value
                multiplier = self.value
                for child in self.children:
                    child.normalize(multiplier=multiplier, divider=divider)

            def listed(self):
                found = [self]
                return found

            def aggregate(self, distribution):
                total = 0
                for child in self.children:
                    total += child.aggregate(distribution)
                distribution[self.name] = total
                return total
        """,
    TASK: """\
        class Task:
            def __init__(self):
                self.label = None
        """,
    PROXY: """\
        import datetime
        import re
        import time

        from pandacommon.pandalogger.LogWrapper import LogWrapper
        from pandaserver.taskbuffer import Shares


        class Plugin:
            def execute(self):
                self.cur.execute("SELECT NAME FROM ATLAS_PANDA.PLUGIN_STATE", {})  # PLUGIN
                return self.cur.fetchall()


        class Proxy:
            def __init__(self, log_stream):
                self.log_stream = log_stream
                self.cur = None
                self.tree = None
                self.leave_shares = None
                self.t_update = None  # FRESH
                self.distribution = None

            def create_logger(self, comment):
                return LogWrapper(self.log_stream, comment)

            def get_shares(self, parents=""):
                comment = " /* Proxy.get_shares */"
                tmp_log = self.create_logger(comment)
                tmp_log.debug("start")
                sql = "SELECT NAME, VALUE, PARENT, LABEL FROM ATLAS_PANDA.GLOBAL_SHARES "
                var_map = None
                if parents == "":
                    pass
                elif parents is None:
                    sql += "WHERE parent IS NULL"
                elif isinstance(parents, str):
                    var_map = {":parent": parents}
                    sql += "WHERE parent = :parent"
                self.cur.execute(sql + comment, var_map)  # SELECT
                res = self.cur.fetchall()  # FETCH
                tmp_log.debug("done")
                return res

            def load_branch(self, share):
                node = Shares.Share(share.name, share.value, share.parent, share.label)
                children = self.get_shares(parents=share.name)
                if not children:
                    return node
                for name, value, parent, label in children:
                    child = Shares.Share(name, value, parent, label)
                    node.children.append(self.load_branch(child))
                return node

            def distribution_of(self, leaves):
                self.cur.execute("SELECT GSHARE, HS FROM ATLAS_PANDA.SHARE_STATS", {})  # STATS
                found = {}
                for gshare, hs in self.cur.fetchall():
                    found[gshare] = hs
                for leaf in leaves:
                    found.setdefault(leaf.name, 0)
                return found

            def reload_shares(self, force=False):
                if (self.t_update is not None and self.t_update > datetime.datetime.now()) or force:  # CACHE
                    return
                tmp_log = self.create_logger(" /* Proxy.reload_shares */")
                t_before = time.time()
                tree = Shares.Share("root", 100, None, None)
                for name, value, parent, label in self.get_shares(parents=None):
                    share = Shares.Share(name, value, parent, label)
                    tree.children.append(self.load_branch(share))
                tree.normalize()
                leave_shares = tree.get_leaves()
                tmp_log.debug(f"took {time.time() - t_before}")
                self.leave_shares = leave_shares  # STORE
                self.t_update = datetime.datetime.now()
                distribution = self.distribution_of(leave_shares)
                tree.aggregate(distribution)
                self.tree = tree
                self.distribution = distribution
                self.cur.execute("SELECT GSHARE FROM ATLAS_PANDA.SHARE_LOG", {})  # LOG

            def reload_and_scale(self):
                tree = Shares.Share("root", 100, None, None)
                for name, value, parent, label in self.get_shares(parents=None):
                    tree.children.append(self.load_branch(Shares.Share(name, value, parent, label)))
                leave_shares = tree.get_leaves()
                self.leave_shares = leave_shares
                tree.normalize()

            def reload_twice(self):
                tree = Shares.Share("root", 100, None, None)
                for name, value, parent, label in self.get_shares(parents=None):
                    tree.children.append(self.load_branch(Shares.Share(name, value, parent, label)))
                self.leave_shares = tree.get_leaves()
                if self.t_update is None:
                    self.leave_shares = []

            def is_valid_twice(self, share_name):  # DEF_TWICE
                self.reload_twice()
                for share in self.leave_shares:
                    if share_name == share.name:
                        return True
                return False

            def label_of(self, share):
                n = 0
                while n < 1:  # WHILE
                    n += 1
                return share.label

            def first_label(self):  # DEF_FIRST
                self.reload_shares()  # RELOAD_FIRST
                label = self.label_of(self.leave_shares[0])
                return self.leave_shares[0].name

            def first_flushed(self):  # DEF_FLUSH
                self.reload_shares()  # RELOAD_FLUSH
                self.log_stream.flush_all()  # FLUSH
                return self.leave_shares[0].name

            def tree_listed(self):
                return self.tree.listed()

            def is_valid_share(self, share_name):  # DEF_VALID
                self.reload_shares()  # RELOAD
                for share in self.leave_shares:
                    if share_name == share.name:
                        return True
                return False

            def is_valid_scaled(self, share_name):  # DEF_SCALED
                self.reload_and_scale()
                for share in self.leave_shares:
                    if share_name == share.name:
                        return True
                return False

            def compare_share_task(self, share, task):
                if share.label is not None and task.label is not None and re.match(share.label, task.label) is None:
                    return False
                return True

            def get_share_for_task(self, task):  # DEF_TASK
                self.reload_shares()  # RELOAD_TASK
                selected = "Undefined"
                for share in self.leave_shares:
                    if self.compare_share_task(share, task):
                        selected = share.name
                        break
                if selected == "Undefined":
                    self.log_stream.warning("none")
                return selected

            def mark(self, task):  # DEF_MARK
                task.label = "seen"  # MARK
                return True
        """,
    DRIVER: """\
        from pandaserver.taskbuffer.Proxy import Proxy


        class Driver:
            def run(self, proxy: Proxy, name, task):
                if proxy.is_valid_share(name):  # A1
                    self.a = 1
                if proxy.is_valid_scaled(name):  # A2
                    self.b = 1
                if proxy.is_valid_twice(name):  # A3
                    self.c = 1
                self.gshare = proxy.get_share_for_task(task)  # W1
                self.marked = proxy.mark(task)  # W2
        """,
}

#: GLOBAL_SHARES laid whole, in the order the database gave it: two top shares, Production's two children, Analysis's
#: one -- the leaves MC, Data, User, depth first.
TABLE = [
    {"NAME": "Production", "VALUE": 60, "PARENT": None, "LABEL": "managed"},
    {"NAME": "Analysis", "VALUE": 40, "PARENT": None, "LABEL": "user"},
    {"NAME": "MC", "VALUE": 70, "PARENT": "Production", "LABEL": "managed"},
    {"NAME": "Data", "VALUE": 30, "PARENT": "Production", "LABEL": "manage."},
    {"NAME": "User", "VALUE": 100, "PARENT": "Analysis", "LABEL": "user"},
]


def _line(rel: str, marker: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(SOURCES[rel]).splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found


def _site(owner: str, marker: str) -> ReadSiteNode:
    line = _line(PROXY, marker)
    return ReadSiteNode(
        name=ReadSiteNode.make_name("m", f"{PROXY}::{owner}", line),
        map_id="m",
        derived_from="v",
        owner=f"{PROXY}::{owner}",
        anchor=Anchor(package="pandaserver", file=PROXY, line_start=line),
    )


SELECT = _site("get_shares", "SELECT")
STATS = _site("distribution_of", "STATS")
LOG = _site("reload_shares", "LOG")
PLUGIN = _site("execute", "PLUGIN")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Runnable], Path]:
    """The records the driver's arms and its gshare write ask, by the definition's name, and the source root."""
    tmp_path: Path = tmp_path_factory.mktemp("lr")
    modules = []
    for rel, text in SOURCES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(
                package="pandaserver",
                rel_path=rel,
                tree=parsed[1],
                source=textwrap.dedent(text),
                blob_sha=blob_sha(text),
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    lines = textwrap.dedent(SOURCES[DRIVER]).splitlines()
    junctions = [
        JunctionNode(
            name=f"m:{marker}",
            map_id="m",
            derived_from="v",
            subject="Driver.a",
            owner=f"{DRIVER}::run",
            anchor=Anchor(package="pandaserver", file=DRIVER, line_start=_line(DRIVER, marker) + 1),
            branches=[
                Branch(
                    outcome=marker,
                    line=_line(DRIVER, marker) + 1,
                    path_condition=[lines[_line(DRIVER, marker) - 1].strip()[3:].split(":  #")[0]],
                )
            ],
        )
        for marker in ("A1", "A2", "A3")
    ]
    write = WriteFrom(
        owner=f"{DRIVER}::run",
        line=_line(DRIVER, "W1"),
        subject="Driver.gshare",
        role="value",
        expression="proxy.get_share_for_task(task)",
        sources=[HeldSource(kind=KEY_ROWS, name=SELECT.name, route=[f"{DRIVER}:{_line(DRIVER, 'W1')}"])],
    )
    # A write whose object, not its value, is read at W2: the way asks nothing there.
    other = WriteFrom(
        owner=f"{DRIVER}::run",
        line=_line(DRIVER, "W2"),
        subject="Driver.marked",
        role="object",
        expression="self",
        sources=[HeldSource(kind=KEY_ROWS, name=SELECT.name, route=[f"{DRIVER}:{_line(DRIVER, 'W2')}"])],
    )
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        records = runnable.runnables(
            junctions, trees, calls, record, write_froms=[write, other], read_sites=[SELECT, STATS, LOG, PLUGIN]
        )
    return {one.owner.rpartition("::")[2]: one for one in records}, tmp_path


def _answer(rows: list[dict]):
    asked: list[tuple[str, object]] = []

    def answer(statement: str, text: str, binds: object):
        asked.append((statement, binds))
        return laid.from_table(rows, text, binds) if statement == SELECT.name else None

    return answer, asked


def test_a_field_a_callee_builds_from_selects_is_recorded_with_the_selects_before_its_store(
    built: tuple[dict[str, Runnable], Path],
) -> None:
    """is_valid_share reads self.leave_shares, which reload_shares (called at RELOAD) stores at STORE: built, with
    the stops after the store said -- the tree stored in self.tree after it, which tree_listed hands out later, is
    no change in this run; the select a run reaches before it is laid, with its fetch -- not the distribution's
    select, which runs after the store, nor Plugin.execute's, which only a cursor's execute placed by its name alone
    could land at."""
    records, _root = built
    one = records["is_valid_share"]
    assert not one.runnable
    assert [(field.field, field.call, field.by, field.store) for field in one.built] == [
        (
            "self.leave_shares",
            f"{PROXY}:{_line(PROXY, 'RELOAD')}",
            f"{PROXY}::reload_shares",
            f"{PROXY}:{_line(PROXY, 'STORE')}",
        )
    ]
    after = one.built[0].after
    assert after and all(int(stop.at.rpartition(":")[2]) > _line(PROXY, "STORE") for stop in after)
    assert {stop.kind for stop in after} >= {"changes", "clock", "callee"}
    assert [(select.statement, select.at, select.fetches) for select in one.laid] == [
        (SELECT.name, f"{PROXY}:{_line(PROXY, 'SELECT')}", [f"{PROXY}:{_line(PROXY, 'FETCH')}"])
    ]


def test_a_store_followed_by_a_change_of_what_it_holds_is_no_built_field(
    built: tuple[dict[str, Runnable], Path],
) -> None:
    """reload_and_scale normalizes the tree after storing its leaves: the shares the field holds change after the
    store, so no built field is said; the select is still laid."""
    records, _root = built
    one = records["is_valid_scaled"]
    assert one.built == []
    assert [select.statement for select in one.laid] == [SELECT.name]
    twice = records["is_valid_twice"]
    assert twice.built == []


def test_a_definition_a_writes_value_way_returns_through_is_asked(built: tuple[dict[str, Runnable], Path]) -> None:
    """The gshare write's value way goes through get_share_for_task's return at W1: asked as returned there, with
    its built field and laid select as is_valid_share's."""
    records, _root = built
    assert "mark" not in records
    one = records["get_share_for_task"]
    assert one.asked == ["returned"]
    assert one.asked_at == [f"{DRIVER}:{_line(DRIVER, 'W1')}"]
    assert [field.call for field in one.built] == [f"{PROXY}:{_line(PROXY, 'RELOAD_TASK')}"]
    assert [select.statement for select in one.laid] == [SELECT.name]


def test_a_run_on_laid_rows_builds_the_field_and_says_what_it_took_as_given(
    built: tuple[dict[str, Runnable], Path],
) -> None:
    """is_valid_share on GLOBAL_SHARES laid: a leaf is valid, a branch and names no row has are not; the run asks
    the top level and each node's children, builds on a fresh proxy (t_update None), ends reload_shares at its store,
    and says each."""
    records, root = built
    corpus = rundef.Corpus(root)
    answer, asked = _answer(TABLE)
    results = {
        name: rundef.run_definition(corpus, records["is_valid_share"], {}, (name,), laid=answer)
        for name in ("MC", "User", "Production", "NULL", None, "")
    }
    assert {name: ran.value for name, ran in results.items()} == {
        "MC": True, "User": True, "Production": False, "NULL": False, None: False, "": False
    }
    assert asked[:6] == [
        (SELECT.name, None),
        (SELECT.name, {":parent": "Production"}),
        (SELECT.name, {":parent": "MC"}),
        (SELECT.name, {":parent": "Data"}),
        (SELECT.name, {":parent": "Analysis"}),
        (SELECT.name, {":parent": "User"}),
    ]
    premises = results["MC"].premises
    assert f"a fresh object: its t_update is None, as {PROXY}:{_line(PROXY, 'FRESH')} stores it" in premises
    store = f"{PROXY}:{_line(PROXY, 'STORE')}"
    assert f"{PROXY}::reload_shares run to its store at {store}: nothing after it changes the field" in premises
    order = "each in the laid rows' order (no ORDER BY fixes it)"
    assert f"laid: {SELECT.name} answered 6 time(s) a run, {order}" in premises


def test_a_run_of_a_returned_definition_takes_the_first_leaf_in_the_laid_order(
    built: tuple[dict[str, Runnable], Path],
) -> None:
    """get_share_for_task on a handed task: a user task matches User alone; a managed one matches MC and Data's
    'manage.' -- the first in the laid order, MC, which the order premise says; no leaf matching gives Undefined."""
    records, root = built
    corpus = rundef.Corpus(root)
    answer, _asked = _answer(TABLE)

    def share(label: object) -> object:
        task = corpus.object(f"{TASK}::Task", {"label": label})
        return rundef.run_definition(corpus, records["get_share_for_task"], {}, (task,), laid=answer).value

    assert (share("user"), share("managed"), share("express")) == ("User", "MC", "Undefined")


def test_without_the_cut_or_with_a_raise_the_run_says_unknown(built: tuple[dict[str, Runnable], Path]) -> None:
    """Without the built field, reload_shares runs on past its store to the distribution's select, which no answer
    lays: unknown.  A branch whose children's values sum to zero makes normalize raise, as the code would: unknown.
    A record not runnable is not run without laid rows."""
    records, root = built
    corpus = rundef.Corpus(root)
    answer, _asked = _answer(TABLE)
    record = records["is_valid_share"].model_copy(update={"built": []})
    uncut = rundef.run_definition(corpus, record, {}, ("MC",), laid=answer)
    assert uncut.value is UNKNOWN
    stats = "self.cur.execute('SELECT GSHARE, HS FROM ATLAS_PANDA.SHARE_STATS', {})"
    assert f"not run: {stats} at {PROXY}:{_line(PROXY, 'STATS')}" in uncut.why
    zero = [dict(row, VALUE=0) if row["PARENT"] == "Production" else row for row in TABLE]
    zero_answer, _asked = _answer(zero)
    raised = rundef.run_definition(corpus, records["is_valid_share"], {}, ("MC",), laid=zero_answer)
    assert raised.value is UNKNOWN
    assert any(why.startswith("raises ZeroDivisionError") for why in raised.why)
    plain = rundef.run_definition(corpus, records["is_valid_share"], {}, ("MC",))
    assert plain.value is UNKNOWN and plain.why == (f"not runnable: {PROXY}::is_valid_share",)


def test_a_statement_not_run_in_a_callee_leaves_the_run_unknown(built: tuple[dict[str, Runnable], Path]) -> None:
    """label_of's while is not run: what first_label returns after it is not known, its assignment's value unused or
    not -- the callee may have changed what the run reads.  A method of a value not known that reads nothing named
    (flush_all on the fresh proxy's log_stream) is not run either."""
    records, root = built
    corpus = rundef.Corpus(root)
    answer, _asked = _answer(TABLE)
    valid = records["is_valid_share"]
    for definition, marker, reload, why in (
        ("first_label", "DEF_FIRST", "RELOAD_FIRST", f"not run: While at {PROXY}:{_line(PROXY, 'WHILE')}"),
        (
            "first_flushed",
            "DEF_FLUSH",
            "RELOAD_FLUSH",
            f"not run: self.log_stream.flush_all() at {PROXY}:{_line(PROXY, 'FLUSH')}, on a value not known",
        ),
    ):
        record = Runnable(
            owner=f"{PROXY}::{definition}",
            line=_line(PROXY, marker),
            runnable=False,
            laid=valid.laid,
            built=[valid.built[0].model_copy(update={"call": f"{PROXY}:{_line(PROXY, reload)}"})],
        )
        ran = rundef.run_definition(corpus, record, {}, (), laid=answer)
        assert ran.value is UNKNOWN, definition
        assert why in ran.why, definition


def test_a_run_on_laid_rows_changes_only_what_it_made(built: tuple[dict[str, Runnable], Path]) -> None:
    """mark stores on the task it is handed: not run, and the task is as it was."""
    _records, root = built
    corpus = rundef.Corpus(root)
    answer, _asked = _answer(TABLE)
    task = corpus.object(f"{TASK}::Task", {"label": "user"})
    record = Runnable(owner=f"{PROXY}::mark", line=_line(PROXY, "DEF_MARK"), runnable=False)
    ran = rundef.run_definition(corpus, record, {}, (task,), laid=answer)
    assert ran.value is UNKNOWN
    assert ran.why == (f"not run: Assign at {PROXY}:{_line(PROXY, 'MARK')}",)
    assert task.fields == {"label": "user"}


def test_a_select_is_answered_from_a_table_laid_whole() -> None:
    """IS NULL, = a bind, IN binds and a literal, AND-ed, in the laid order; a NULL bind takes no row; what the
    statement says beyond columns and such terms is not answered."""
    head = "SELECT NAME, PARENT FROM ATLAS_PANDA.GLOBAL_SHARES "
    assert laid.from_table(TABLE, head + "WHERE parent IS NULL /* c */") == [("Production", None), ("Analysis", None)]
    assert laid.from_table(TABLE, head + "WHERE parent = :parent", {":parent": "Production"}) == [
        ("MC", "Production"),
        ("Data", "Production"),
    ]
    assert laid.from_table(TABLE, head + "WHERE parent = :parent", {":parent": None}) == []
    assert laid.from_table(TABLE, head + "WHERE name IN (:a, :b) AND label = 'user'", {":a": "User", ":b": "MC"}) == [
        ("User", "Analysis")
    ]
    assert laid.from_table(TABLE, head + "WHERE parent IS NOT NULL AND value = 30") == [("Data", "Production")]
    assert laid.from_table(TABLE, head) == [(row["NAME"], row["PARENT"]) for row in TABLE]
    for text in (
        head + "WHERE parent IS NULL OR name = 'MC'",
        head + "ORDER BY name",
        "SELECT NAME, VO FROM ATLAS_PANDA.GLOBAL_SHARES",
        "SELECT COUNT(*) FROM ATLAS_PANDA.GLOBAL_SHARES",
        head + "WHERE parent = :missing",
        head + "WHERE value > 10",
    ):
        assert laid.from_table(TABLE, text, {}) is None, text
