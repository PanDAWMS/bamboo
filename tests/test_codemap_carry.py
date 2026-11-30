"""Which writes hold a statement's rows, carried through the function as it runs.

Each shape marks the statements the rows arrive in ``# rows`` and a statement
whose call arguments (or returned value) should or should not hold a part of
them ``# holds`` / ``# not`` -- or hold them only where a value the map cannot
read is held as before U1, as the crossing pass reads (``# unread``:
:attr:`sqlwrite._Reading.unread_kept`).  ``sqlwrite._PathCarry`` is asked,
starting from the marked statements, both ways -- over no corpus, so no call is
placed and none keeps or returns anything of what it is handed.
"""

from __future__ import annotations

import ast
import textwrap

import pytest

from bamboo.codemap import reach
from bamboo.codemap.calls import Calls, Types
from bamboo.codemap.panda.recognizers.sqlwrite import (
    _PathCarry,
    _Reading,
    _spelled_paths,
    paths_under,
    unspelled_path,
)
from bamboo.codemap.pathcond import attach_parents

SHAPES = {
    "a link written before the rows arrived": """
        def f(self, res):
            y = res
            res = self.cur.fetchall()  # rows
            g(y)  # not
            h(res)  # holds
    """,
    "overwritten before the use": """
        def f(self):
            res = self.cur.fetchall()  # rows
            res = other()
            return res  # not
    """,
    "overwritten on one branch only": """
        def f(self, c):
            res = self.cur.fetchall()  # rows
            if c:
                res = other()
            return res  # holds
    """,
    "carried round the loop": """
        def f(self):
            y = None
            for i in range(3):
                g(y)  # holds
                res = self.cur.fetchall()  # rows
                y = res
    """,
    "filed into a dict": """
        def f(self):
            res = self.cur.fetchall()  # rows
            d = {}
            for r in res:
                d[r[0]] = r
            return d  # holds
    """,
    "filed as a dict's keys": """
        def f(self):
            res = self.cur.fetchall()  # rows
            d = {}
            for (task_id,) in res:
                d[task_id] = set()
            return d  # holds
    """,
    "a dict's keys iterated, its values holding them": """
        def f(self, names):
            res = self.cur.fetchall()  # rows
            d = {}
            for name in names:
                d[name] = res
            for k in d:
                g(k)  # not
            for k in sorted(d):
                g(k)  # not
            ks = sorted(d)
            for k in ks:
                g(k)  # not
            g([k for k in d])  # not
            g(list(d))  # not
            for i, k in enumerate(d):
                g(k)  # not
            for v in d.values():
                g(v)  # holds
            for k in d:
                g(d[k])  # holds
    """,
    "a dict's keys iterated, its keys holding them": """
        def f(self):
            res = self.cur.fetchall()  # rows
            d: dict[str, list] = {}
            for (task_id,) in res:
                d.setdefault(task_id, []).append(1)
            for k in sorted(d):
                g(k)  # holds
    """,
    "a defaultdict keyed by them": """
        def f(self):
            res = self.cur.fetchall()  # rows
            d = defaultdict(list)
            for (task_id,) in res:
                d[task_id].append(1)
            for k in d:
                g(k)  # holds
    """,
    "a nested dict keyed by them": """
        def f(self, names):
            res = self.cur.fetchall()  # rows
            d = {}
            for (task_id,) in res:
                for name in names:
                    d[task_id][name] = 1
            for k in d:
                g(k)  # holds
    """,
    "a parameter annotated as a dict": """
        def f(self, d: Optional[dict[str, Any]], e):
            res = self.cur.fetchall()  # rows
            d[e] = res
            for k in d:
                g(k)  # not
    """,
    "a name bound to a dict and to a list, iterated": """
        def f(self, c):
            res = self.cur.fetchall()  # rows
            d = {}
            if c:
                d = []
            d.append(res)
            for k in d:
                g(k)  # holds
    """,
    "appended": """
        def f(self):
            out = []
            res = self.cur.fetchall()  # rows
            for r in res:
                out.append(r)
            return out  # holds
    """,
    "appended, then the list replaced": """
        def f(self):
            out = []
            res = self.cur.fetchall()  # rows
            for r in res:
                out.append(r)
            out = []
            return out  # not
    """,
    "a status name the next call reuses": """
        def f(self):
            ret_val, a = self.proxy.get()  # rows
            ret_val, b = self.proxy.other()
            use(a)  # holds
            use(ret_val)  # not
    """,
    "rebound from its own value": """
        def f(self):
            limit = self.proxy.get()  # rows
            limit = max(limit, 100)
            use(limit)  # holds
    """,
    "used only to choose, under a loop name used again": """
        def f(self):
            res = self.cur.fetchall()  # rows
            seen = set()
            for (task_id,) in res:
                seen.add(task_id)
            out = []
            for task_id in self.candidates:
                if task_id in seen:
                    out.append(task_id)
            return out  # not
    """,
    # A sum of the rows' values is a number computed from them, none of the rows (U1).
    "added up": """
        def f(self):
            total = 0
            res = self.cur.fetchall()  # rows
            for r in res:
                total += r[1]
            return total  # not
    """,
    "rebound in the loop after the use": """
        def f(self):
            res = self.cur.fetchall()  # rows
            for i in range(3):
                g(res)  # holds
                res = other()
    """,
    "caught under the same name": """
        def f(self):
            try:
                res = self.cur.fetchall()  # rows
            except Exception as res:
                return res  # not
            return res  # holds
    """,
    "read by a nested function": """
        def f(self):
            res = self.cur.fetchall()  # rows
            def inner():
                g(res)  # holds
            return inner
    """,
    "with ... as the same name": """
        def f(self, p):
            res = self.cur.fetchall()  # rows
            with open(p) as res:
                g(res)  # not
    """,
    "a comprehension's own target": """
        def f(self):
            res = self.cur.fetchall()  # rows
            names = [res for res in range(3)]
            g(res)  # holds
    """,
    "returned before the rows arrive": """
        def f(self, c):
            out = []
            if c:
                return out  # not
            res = self.cur.fetchall()  # rows
            for r in res:
                out.append(r)
            return out  # holds
    """,
    # U1: what a + is of, read from the function -- a list made here, a name
    # bound to one, a dict whose values are made lists, a value holding the
    # rows only in its elements; a number or a type the code does not say.
    "joined onto a list made here": """
        def f(self):
            out = []
            res = self.cur.fetchall()  # rows
            out += res
            return out  # holds
    """,
    "a field joined to a name bound to a list": """
        def f(self):
            extra = self.more()
            extra = []
            res = self.cur.fetchall()  # rows
            return self.files + res + extra  # holds
    """,
    "joined onto a dict's made list": """
        def f(self, k):
            d = {}
            d[k] = []
            res = self.cur.fetchall()  # rows
            d[k] += res
            return d  # holds
    """,
    "held in its elements, joined to a field": """
        def f(self):
            res = self.cur.fetchall()  # rows
            got = self.start()
            for r in res:
                got.append(r)
            return got + self.others  # holds
    """,
    "added to a name of no written kind": """
        def f(self):
            n = self.start()
            res = self.cur.fetchone()  # rows
            n += res[0]
            return n  # unread
    """,
    "another system's answer": """
        def f(self):
            res = self.cur.fetchall()  # rows
            return self.ddm.lookup(res)  # unread
    """,
    "a flag": """
        def f(self):
            res = self.cur.fetchall()  # rows
            return bool(res)  # not
    """,
    "one value in a template held in a name": """
        def f(self, tmpl):
            res = self.cur.fetchone()  # rows
            return tmpl.format(res[0])  # holds
    """,
    "a message of two values in a template held in a name": """
        def f(self, tmpl):
            res = self.cur.fetchone()  # rows
            return tmpl.format(res[0], res[1])  # not
    """,
    "one value reshaped by a pattern": """
        def f(self):
            res = self.cur.fetchone()  # rows
            return re.sub("_sub[0-9]+$", "", res[0])  # holds
    """,
    "a pattern putting one value into another": """
        def f(self):
            res = self.cur.fetchone()  # rows
            return re.sub("[.][0-9]+$", res[1], res[0])  # unread
    """,
    "a path made of one value": """
        def f(self, base):
            res = self.cur.fetchone()  # rows
            return os.path.join(base, res[0])  # holds
    """,
    # AdderPluginBase.__init__'s loop over the keywords AdderGen hands the plugin: each key's value goes to the field
    # the key names -- the job's field holds none of what extra_info does.
    "set by the field its key names": """
        def f(self, other):
            res = self.cur.fetchall()  # rows
            params = {"extra_info": res, "logger": other}
            for key, value in params.items():
                setattr(self, key, value)
            g(self.extra_info)  # holds
            g(self.job)  # not
    """,
    "set by a key not known": """
        def f(self, name):
            res = self.cur.fetchall()  # rows
            params = {name: res}
            for key, value in params.items():
                setattr(self, key, value)
            g(self.job)  # holds
    """,
    # Over no corpus no method is placed, so what ``pack`` keeps of its
    # argument is not read (``_get_datasets_with_unprocessed_inputs``; placed,
    # it is -- test_codemap's rows put into an object).
    "packed into an element by a method": """
        def f(self, chunks):
            for chunk in chunks:
                res = self.cur.fetchone()  # rows
                spec = Spec()
                spec.pack(res)
                chunk.addMasterDS(spec)
            return chunks  # not
    """,
}


def _cases() -> list[tuple[str, int]]:
    return [
        (title, number)
        for title, source in SHAPES.items()
        for number, line in enumerate(textwrap.dedent(source).splitlines(), 1)
        if line.rstrip().endswith(("# holds", "# not", "# unread"))
    ]


def _taken(statement: ast.stmt) -> list[ast.AST]:
    if isinstance(statement, ast.Return):
        return [statement.value]
    assert isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
    return list(statement.value.args)


@pytest.mark.parametrize("unread_kept", [False, True], ids=["strict", "unread kept"])
@pytest.mark.parametrize(("title", "line"), _cases(), ids=[f"{t}@{n}" for t, n in _cases()])
def test_a_write_holds_the_rows_where_some_run_brings_them(title, line, unread_kept):
    text = textwrap.dedent(SHAPES[title])
    tree = ast.parse(text)
    attach_parents(tree)
    lines = text.splitlines()
    statements = {node.lineno: node for node in ast.walk(tree) if isinstance(node, ast.stmt)}
    rows = [statements[n] for n, text_line in enumerate(lines, 1) if text_line.rstrip().endswith("# rows")]
    reading = _Reading(Calls(Types({}, {})), set(), reach.ReachGraph([]), unread_kept)
    carry = _PathCarry(reading, "f.py", tree.body[0], start=rows)

    use = statements[line]
    held = any(carry.held(taken, use) for taken in _taken(use))

    mark = lines[line - 1].rstrip()
    assert held == (mark.endswith("# holds") or (unread_kept and mark.endswith("# unread")))


@pytest.mark.parametrize(
    ("spelled", "steps"),
    [
        ("()", ()),
        (".job.ddmErrorDiag", (".job", ".ddmErrorDiag")),
        (".subscription_map[*][*][2]...", (".subscription_map", "[*]", "[*]", "[2]", "...")),
        ("['x]y'][key].*", ("['x]y']", "[key]", ".*")),
        ('["a"][0]', ('["a"]', "[0]")),
    ],
)
def test_a_spelled_path_reads_back_as_its_steps(spelled: str, steps: tuple[str, ...]) -> None:
    assert unspelled_path(spelled) == steps
    assert _spelled_paths(frozenset({steps})) == [spelled]


@pytest.mark.parametrize(
    ("step", "spelled", "element", "under"),
    [
        # adder_gen 265 ``self.adder_plugin.result``: of the plugin's parts, those under .result, cut by it.
        (".result", [".result.status_code", ".job", ".dataset_map[key]"], False, [".status_code"]),
        (".result", [".result"], False, ["()"]),
        (".result", [".job"], False, []),
        ("[0]", ["[*].name"], False, [".name"]),
        ("['k']", ["[*]"], False, ["()"]),
        (".a", [".*.b"], False, [".b"]),
        (".a", ["....b"], False, ["()"]),
        # A key is no value an index takes, but it is an element a loop over a dict takes.
        ("[*]", ["[key]"], False, []),
        ("[*]", ["[key]", "[*].x"], True, ["()", ".x"]),
    ],
)
def test_the_part_a_step_takes_holds_the_parts_under_it(
    step: str, spelled: list[str], element: bool, under: list[str]
) -> None:
    assert paths_under(step, spelled, element) == under


COMPREHENSIONS = """
def f(self, other):
    res = self.cur.fetchall()  # rows
    ids = [r[0] for r in res]
    pairs = {k: [v for v in res if v] for k in other}
    g(ids, pairs, [other for _ in res], (x for x in [res]))
    h(r, k, v, x, res)
"""


def _carry(text: str) -> tuple[ast.AST, _PathCarry]:
    tree = ast.parse(textwrap.dedent(text))
    attach_parents(tree)
    lines = textwrap.dedent(text).splitlines()
    statements = {node.lineno: node for node in ast.walk(tree) if isinstance(node, ast.stmt)}
    rows = [statements[n] for n, line in enumerate(lines, 1) if line.rstrip().endswith("# rows")]
    reading = _Reading(Calls(Types({}, {})), set(), reach.ReachGraph([]), True)
    return tree, _PathCarry(reading, "f.py", tree.body[0], start=rows)


@pytest.mark.parametrize("title", [*SHAPES, "comprehensions"])
def test_the_names_holding_rows_are_those_a_write_of_which_holds_a_path(title):
    """``_of_name`` answers nothing for a name outside :attr:`_PathCarry.holding` without scanning its writes."""
    _tree, carry = _carry(COMPREHENSIONS if title == "comprehensions" else SHAPES[title])
    assert carry.holding == {write.name for write in carry.writes if write.paths}


@pytest.mark.parametrize("title", [*SHAPES, "comprehensions"])
def test_a_name_no_comprehension_holds_reads_as_it_did_walking_up_its_parents(title, monkeypatch):
    """:func:`sqlwrite._outside_comprehensions` holds the names :meth:`_PathCarry._comprehension` would find no
    comprehension above; every name reads the same with it as by walking the parents each time."""
    from bamboo.codemap.panda.recognizers import sqlwrite

    tree, carry = _carry(COMPREHENSIONS if title == "comprehensions" else SHAPES[title])
    func = tree.body[0]
    names = [node for node in ast.walk(func) if isinstance(node, ast.Name)]
    outside = sqlwrite._outside_comprehensions(func)
    kinds = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
    for node in names:
        above = []
        scope = node.parent
        while scope is not None and scope is not func:
            above.append(scope)
            scope = getattr(scope, "parent", None)
        assert (id(node) in outside) == (not any(isinstance(one, kinds) for one in above))
    passed = [carry.held(node, node) for node in names]
    monkeypatch.setattr(sqlwrite, "_outside_comprehensions", lambda _func: frozenset())
    _tree, again = _carry(COMPREHENSIONS if title == "comprehensions" else SHAPES[title])
    names_again = [node for node in ast.walk(_tree.body[0]) if isinstance(node, ast.Name)]
    assert [again.held(node, node) for node in names_again] == passed
    if title == "comprehensions":
        assert any(passed) and len(outside) < len(names)


def test_a_loop_elements_field_reaches_an_aliases_containers_but_a_write_on_the_alias_does_not():
    """KH (the querier's P90 ask 2): ``for job in jobs_list: job.status = v`` after ``jobs_list = self.jobs[i:]``
    puts at ``.jobs[*].status`` of ``self``, as setup_destination's 999 does.  ``entry["status"] = v`` after ``entry =
    self.table[key]`` (getTaskWithJumbo_JEDI's ``taskData``), ``entry[name] = v``, ``jobs_list[0].status = v`` and
    ``jobs_list[start].status = v`` are writes made on the name itself, carried nowhere: the name is read as a
    container of others' elements, not as the object it may be."""
    text = """
        def f(self, key, start, name):
            entry = self.table[key]
            entry["status"] = 1
            jobs_list = self.jobs[start:]
            for job in jobs_list:
                job.status = 2
            jobs_list[0].status = 3
            entry[name] = 4
            jobs_list[start].status = 5
    """
    tree = ast.parse(textwrap.dedent(text))
    attach_parents(tree)
    writes = _PathCarry.read_writes(tree.body[0])
    of_self = sorted(
        (write.steps, getattr(write.node, "lineno", 0)) for write in writes if write.name == "self" and write.steps
    )
    assert of_self == [((".jobs", "[*]", ".status"), 7)]
