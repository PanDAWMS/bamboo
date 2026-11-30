"""RV-b part (3): an SQL arm writing back the column its row held when the pass read it (``Branch.read_back``).

The fixture is RN's (``tests/test_codemap_rn.py``): pin s's ``_read_task_with_unprocessed_inputs``,
``_check_task_with_unprocessed_inputs`` and ``getTasksToBeProcessed_JEDI``'s loop up to the call of ``_check_task``,
as written there.  ``_check_task`` binds ``var_map[":status"] = original_task_spec.status`` at 2306 and 2346 for
``UPDATE JEDI_Tasks SET lockedBy=NULL,lockedTime=NULL,status=:status,errorDialog=:err WHERE jediTaskID=:jediTaskID``;
the task is the one ``_read_task`` packed from its select of the same row (2115 or 2119, ``FOR UPDATE NOWAIT`` unless a
dry run), handed by the caller at 3340 / 3360 for its loop's ``jediTaskID``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    Branch,
    JunctionNode,
    MapFragment,
    SourceModule,
    writes_its_value,
)
from bamboo.codemap.panda import attribution, heldfrom, readback, sql, sqltext
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite
from tests.test_codemap_rg import RG_REL, RG_SPEC, RG_SPEC_REL, _rg_line, _rg_modules
from tests.test_codemap_rn import RN_CHECK_OWNER, RN_SKIP_TEST, RN_TASKS

RB_ARM = 'var_map[":status"] = original_task_spec.status'
RB_ARM_BIND = 'var_map[":status"] = '
RB_LOCK = "# lock task"


def _rb_value(text: str, line: int) -> str:
    """The value the arm's bind store at *line* binds, as its outcome spells it."""
    return ast.unparse(ast.parse(text.splitlines()[line - 1].partition(" = ")[2].strip(), mode="eval").body)
RB_SCHEMA = {
    "jedi_tasks": frozenset(
        {"jeditaskid", "status", "lockedby", "lockedtime", "username", "prodsourcelabel", "oldstatus", "errordialog"}
    )
}
RB_HPO = "# checks for HPO"
#: The first arm's indentation in the fixture.
RB_ARM_INDENT = next(line for line in RN_TASKS.splitlines() if line.strip() == RB_ARM).partition(RB_ARM)[0]
RB_CHECK_CALL = "jediTaskID, comment, tmp_log, orig_task_spec, is_dry_run"


#: JediTaskSpec.setOnHold as pin s writes it (JediTaskSpec.py 817-822), put after the fixture's class lines.
RB_ON_HOLD = """\
    # set task status on hold
    def setOnHold(self) -> None:
        # change status
        if self.status in ["ready", "running", "merging", "scouting", "defined", "topreprocess", "preprocessing", "registered", "prepared", "rerefine"]:
            self.oldStatus = self.status
            self.status = "pending"
"""


def _rb_modules(text: str, spec: str, tmp_path: Path) -> list[SourceModule]:
    modules = []
    for rel, source in ((RG_SPEC_REL, spec), (RG_REL, text)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=source, blob_sha=blob_sha(source))
        )
    return modules


def _rb_arms(
    text: str, tmp_path: Path, spec: str = RG_SPEC, prefix: str = RB_ARM_BIND, outcome: str = ""
) -> list[Branch]:
    """The two write-back arms of _check_task, read_back attached as the plugin attaches it: the statements starting
    with *prefix*, each branch's outcome *outcome* or the value its bind store binds."""
    modules = _rb_modules(text, spec, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    start = _rg_line(text, "def _check_task_with_unprocessed_inputs(")
    lines = [
        number
        for number, line in enumerate(text.splitlines(), 1)
        if number > start
        and line.strip().startswith(prefix)
        and not line.strip()[len(prefix) :].startswith('"')
    ]
    assert len(lines) == 2
    junction = JunctionNode(
        name="m:rb",
        map_id="m",
        derived_from="v",
        subject="JediTaskSpec.status",
        owner=RN_CHECK_OWNER,
        anchor=Anchor(package="pandaserver", file=RG_REL, line_start=lines[0]),
        branches=[Branch(outcome=outcome or f"runtime({_rb_value(text, one)})", line=one) for one in lines],
    )
    with sql.across_calls(calls), sqltext.with_schema(RB_SCHEMA, {}, {}):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        values = heldfrom.value_reader([junction], sites, trees, calls, record)
        _guards, parameters, _sets, writes, _fields = heldfrom.guard_froms(
            [junction], sites, trees, calls, record, reader=values
        )
        fragment = MapFragment(
            map_id="m", derived_from="v", junctions=[junction], read_sites=sites, parameter_froms=parameters, write_froms=writes
        )
        readback.attach(fragment, modules, calls, values, record)
    return junction.branches


def test_an_arm_writing_back_the_status_its_task_was_read_with_is_a_locked_read_back(tmp_path: Path) -> None:
    """Both arms write the status of the row 2115's or 2119's select read, for the jediTaskID both functions are
    handed at 3340 and 3360; the row is locked from the read on every pass reaching the arm (the dry run's text,
    without FOR UPDATE, runs only where 2292's ``not is_dry_run`` rules the arm out), and nothing of the pass writes
    the status or commits between -- 2282's 'tobroken' write runs where to_skip is True, which 2292 rules out, and
    _read_task's commits only on returns the caller's 3355 test leaves out (RN).  A reader of who wrote a status the
    row holds skips them."""
    reads = {_rg_line(RN_TASKS, "self.cur.execute(sql_read_task + comment, var_map)"), _rg_line(RN_TASKS, "self.cur.execute(sql_read_locked_task + comment, var_map)")}
    calls = {
        _rg_line(RN_TASKS, "to_skip_task, orig_task_spec, locked_tasks_list, locked_tasks_by_another_list = self._read_task_with_unprocessed_inputs("),
        _rg_line(RN_TASKS, "to_skip_task, num_avalanche, num_hpo_samples = self._check_task_with_unprocessed_inputs("),
    }
    for branch in _rb_arms(RN_TASKS, tmp_path):
        back = branch.read_back
        assert back is not None, branch.line
        assert {int(one.rpartition("@")[2]) for one in back.reads} == reads
        assert back.column == "jedi_tasks.status"
        assert back.keys == [f"jediTaskID at {RG_REL}:{min(calls)} and {RG_REL}:{max(calls)}"]
        assert back.locked and back.between == [], (back.locked, back.between)
        assert not writes_its_value(branch)


@pytest.mark.parametrize(
    ("label", "old", "new"),
    [
        # The arm runs on a dry run too: the select without FOR UPDATE may be the one it reads.
        ("dry run", "if not to_skip and not is_dry_run:", "if not to_skip:"),
        # The caller hands _check_task another task's id: the row read is not the row written.
        ("key", RB_CHECK_CALL, "tmpIdxTask, comment, tmp_log, orig_task_spec, is_dry_run"),
        # The status is written before the arm on its pass.
        (
            "written",
            "        " + RB_HPO,
            "        self.cur.execute(sql_update_task_status + comment, {':jediTaskID': jedi_task_id, ':status': 'x'})\n        "
            + RB_HPO,
        ),
        # The caller commits between the two calls: the lock ends.
        ("commit", RN_SKIP_TEST, "self._commit()\n                " + RN_SKIP_TEST),
        # The caller binds the task's id again between the two calls.
        ("rebound", RN_SKIP_TEST, "jediTaskID = task_prio_map[jediTaskID]\n                " + RN_SKIP_TEST),
        # A call reaching the database runs before the arm on its pass.
        (
            "call",
            "        " + RB_HPO,
            "        self._read_task_with_unprocessed_inputs(jedi_task_id, {}, [], tmp_log, comment, None, [], is_dry_run)\n        "
            + RB_HPO,
        ),
        # The arm writes a value computed from the status read, not the status.
        ("computed", RB_ARM, 'var_map[":status"] = original_task_spec.status.upper()'),
        # The arm writes a text made of the status read.
        ("text", RB_ARM, 'var_map[":status"] = f"{original_task_spec.status}"'),
        # The arm writes a name bound to a text made of the status read.
        ("bound text", RB_ARM, 'status_text = f"{original_task_spec.status}"\n' + RB_ARM_INDENT + 'var_map[":status"] = status_text'),
        # The arm writes a call's value on the status, which the reader reads to the status itself.
        ("str", RB_ARM, 'var_map[":status"] = str(original_task_spec.status)'),
        # The task is handed to a call no record reads before the arm: what it does to the status is not read.
        ("handed", "        " + RB_HPO, "        self.update_task_status(original_task_spec)\n        " + RB_HPO),
        # The arm writes back another column of the task than the one its write sets.
        ("other column", RB_ARM, 'var_map[":status"] = original_task_spec.oldStatus'),
        # The read's function writes the status after the read, on the way to the return the task leaves by.
        (
            "read's function",
            "            " + RB_LOCK,
            "            self.cur.execute(sql_to_lock_task.replace('lockedBy=:newLockedBy', 'status=:status') + comment, var_map)\n            "
            + RB_LOCK,
        ),
    ],
    ids=["dry-run", "key", "written", "commit", "rebound", "call", "computed", "text", "bound-text", "str", "handed", "other-column", "read-function"],
)
def test_a_read_back_is_unlocked_written_between_or_none_where_the_pass_may_change_the_row(
    label: str, old: str, new: str, tmp_path: Path
) -> None:
    """As written each arm is a locked read-back with nothing between; each change takes away what it rests on."""
    (first, _second) = _rb_arms(RN_TASKS, tmp_path / "as-written")
    assert first.read_back is not None and first.read_back.locked and not first.read_back.between
    changed = RN_TASKS.replace(old, new, 1)
    assert changed != RN_TASKS and RN_TASKS.count(old) >= 1, label
    (branch, _other) = _rb_arms(changed, tmp_path / label)
    back = branch.read_back
    if label in ("key", "rebound", "computed", "text", "bound text", "str", "handed", "other column"):
        assert back is None
        assert writes_its_value(branch)
        return
    assert back is not None, label
    if label == "dry run":
        assert not back.locked and back.between == []
    else:
        what = {"written": "write", "commit": "commit", "call": "call", "read's function": "write"}[label]
        line = _rg_line(changed, new.splitlines()[0].strip())
        assert back.locked and back.between == [f"{RG_REL}:{line} {what}"], back.between
    assert writes_its_value(branch)


@pytest.mark.parametrize(
    ("steps", "fields"),
    [((".status",), True), ((".taskSpec", ".status"), True), (("[*]", "['guid']"), False), ((".files", "[0]"), False)],
)
def test_a_parameter_s_way_is_read_back_only_through_fields(steps: tuple[str, ...], fields: bool) -> None:
    """The arm's value read at a caller is the handed expression with the parameter's steps: fields of an object
    (``original_task_spec.status``), not an element of a list handed (bulk_insert's ``files[*]['guid']``)."""
    assert readback._field_steps(steps) is fields


def test_a_function_s_own_statements_and_commits_are_no_call_between(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Where every call reached the database (on the pin, ``self.cur.execute`` lands in WrappedCursor), the read's
    function's own runs and fetches (the record's database lines) and its commits are still not listed as calls:
    a run writing the column is a write, a commit a commit."""
    modules = _rg_modules(RN_TASKS, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    with sql.across_calls(calls), sqltext.with_schema(RB_SCHEMA, {}, {}):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        judge = readback._Judge(MapFragment(map_id="m", derived_from="v"), trees, calls, None, record)
        monkeypatch.setattr(readback._Judge, "_reaches_database", lambda self, file, func, call: True)
        func = readback._Judge._function_at(judge, RG_REL, _rg_line(RN_TASKS, "self.cur.execute(sql_read_task + comment, var_map)"))
        assert func is not None
        found = judge._may_change(RG_REL, func, "jedi_tasks.status", set())
    owner = next(one for one in record.rows if one.endswith("._read_task_with_unprocessed_inputs"))
    database = set(record.rows[owner].database)
    commits = {
        number
        for number, line in enumerate(RN_TASKS.splitlines(), 1)
        if "self._commit()" in line and func.lineno <= number <= (func.end_lineno or 0)
    }
    listed = {statement.lineno for statement, what in found if what == "call"}
    assert database and commits and listed, (database, commits, listed)
    assert not listed & database and not listed & commits, (listed & database, listed & commits)
    assert {statement.lineno for statement, what in found if what == "commit"} == commits


def test_a_field_a_method_rewrites_after_the_fill_is_no_read_back(tmp_path: Path) -> None:
    """With pin s's JediTaskSpec.setOnHold, which stores self.status, run on the task before the arm, the status the
    arm writes may be the method's: no read-back, as prepareTasksToBeFinished_JEDI 4060's splitRule after
    setPreProcessed() at 4057.  Without the call, the same spec gives the read-back."""
    spec = RG_SPEC + RB_ON_HOLD
    (first, _second) = _rb_arms(RN_TASKS, tmp_path / "as-written", spec)
    assert first.read_back is not None and first.read_back.locked
    changed = RN_TASKS.replace("        " + RB_HPO, "        original_task_spec.setOnHold()\n        " + RB_HPO, 1)
    (branch, _other) = _rb_arms(changed, tmp_path / "on-hold", spec)
    assert branch.read_back is None
    assert writes_its_value(branch)


def test_a_value_made_of_the_column_is_no_read_back(tmp_path: Path) -> None:
    """``json.dumps(...)`` of the status read, with json imported: a value made of the column, not the column's."""
    changed = "import json\n" + RN_TASKS.replace(RB_ARM, 'var_map[":status"] = json.dumps(original_task_spec.status)', 1)
    (branch, _other) = _rb_arms(changed, tmp_path)
    assert branch.read_back is None


def test_a_field_chain_off_self_is_read_for_its_changes_without_failing(tmp_path: Path) -> None:
    """A chain whose root is ``self`` (``self.cur.rowcount``) is read for the changes after a fill as any other: the
    name read is placed where the chain's root is, as the reader reads a line off a self field's way."""
    modules = _rg_modules(RN_TASKS, tmp_path)
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    with sql.across_calls(calls), sqltext.with_schema(RB_SCHEMA, {}, {}):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        values = heldfrom.value_reader([], sites, trees, calls, record)
        judge = readback._Judge(MapFragment(map_id="m", derived_from="v"), trees, calls, values, record)
        line = _rg_line(RN_TASKS, "self.cur.execute(sql_read_task + comment, var_map)")
        func = judge._function_at(RG_REL, line)
        assert func is not None
        statement = next(one for one in ast.walk(func) if isinstance(one, ast.stmt) and one.lineno == line)
        chain = next(
            one for one in ast.walk(statement) if isinstance(one, ast.Attribute) and ast.unparse(one) == "self.cur.execute"
        )
        assert judge._field_touched(chain, readback._Point(RG_REL, func, statement)) is False


#: Pin s's TaskEventModule.changeTaskSplitRulePanda as written there (task_event_module.py 2232-2296), with the imports
#: it reads: it selects splitRule, splits it into items, drops and adds one, and writes the items joined back.
RB_SPLIT_REL = "pandaserver/taskbuffer/db_proxy_mods/task_event_module.py"
RB_SPLIT = '''\
from typing import Any

from pandaserver.config import panda_config


class TaskEventModule(BaseModule):
    # change split rule for task
    def changeTaskSplitRulePanda(self, jediTaskID: int, attrName: str, attrValue: Any, useCommit: bool = True, sendLog: bool = True) -> int | None:
        comment = " /* DBProxy.changeTaskSplitRulePanda */"
        tmp_log = self.create_tagged_logger(comment, f"jediTaskID={jediTaskID}")
        tmp_log.debug(f"changing {attrName}={attrValue}")
        try:
            # sql to get split rule
            sqlS = f"SELECT splitRule FROM {panda_config.schemaJEDI}.JEDI_Tasks "
            sqlS += "WHERE jediTaskID=:jediTaskID "
            # sql to update JEDI task table
            sqlT = f"UPDATE {panda_config.schemaJEDI}.JEDI_Tasks SET "
            sqlT += "splitRule=:splitRule WHERE jediTaskID=:jediTaskID "
            # start transaction
            if useCommit:
                self.conn.begin()
            # select
            self.cur.arraysize = 10
            varMap: dict[str, Any] = {}
            varMap[":jediTaskID"] = jediTaskID
            # get split rule
            self.cur.execute(sqlS + comment, varMap)
            resS = self.cur.fetchone()
            if resS is None:
                retVal = 0
            else:
                splitRule = resS[0]
                if splitRule is None:
                    items = []
                else:
                    items = splitRule.split(",")
                # remove old
                newItems = []
                for tmpItem in items:
                    if tmpItem.startswith(f"{attrName}="):
                        continue
                    newItems.append(tmpItem)
                # add new
                if attrValue not in [None, "", "None"]:
                    newItems.append(f"{attrName}={attrValue}")
                # update
                varMap = {}
                varMap[":jediTaskID"] = jediTaskID
                varMap[":splitRule"] = ",".join(newItems)
                self.cur.execute(sqlT + comment, varMap)
                retVal = 1
            # commit
            if useCommit:
                if not self._commit():
                    raise RuntimeError("Commit error")
            tmp_log.debug(f"done with {retVal}")
            if sendLog:
                tmp_log.sendMsg(
                    f"set {attrName}={attrValue} to splitRule",
                    "jedi",
                    "pandasrv",
                )
            return retVal
        except Exception:
            # roll back
            if useCommit:
                self._rollback()
            # error
            self.dump_error_message(tmp_log)
            return None

'''


def test_a_value_made_of_the_column_read_is_no_read_back_though_its_way_ends_at_the_column(tmp_path: Path) -> None:
    """changeTaskSplitRulePanda writes ``",".join(newItems)``, the items of the splitRule it read, one dropped and one
    added: the reader reads that value's way to the column read (a value made of a column and bound back), so only
    the arm's value says it is not the column's own -- a call, not a name or a field of one."""
    modules = []
    for rel, source in ((RG_SPEC_REL, RG_SPEC), (RB_SPLIT_REL, RB_SPLIT)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        modules.append(
            SourceModule(package="pandaserver", rel_path=rel, tree=parsed[1], source=source, blob_sha=blob_sha(source))
        )
    roots = {"pandaserver": tmp_path / "pandaserver", "pandajedi": tmp_path / "pandajedi"}
    calls = sqlwrite.corpus_calls(modules, roots)
    assert calls is not None
    line = next(n for n, text in enumerate(RB_SPLIT.splitlines(), 1) if text.strip().startswith('varMap[":splitRule"] = '))
    junction = JunctionNode(
        name="m:sr",
        map_id="m",
        derived_from="v",
        subject="JediTaskSpec.splitRule",
        owner=f"{RB_SPLIT_REL}::changeTaskSplitRulePanda",
        anchor=Anchor(package="pandaserver", file=RB_SPLIT_REL, line_start=line),
        branches=[Branch(outcome="runtime(','.join(newItems))", line=line)],
    )
    with sql.across_calls(calls), sqltext.with_schema({"jedi_tasks": frozenset({"jeditaskid", "splitrule"})}, {}, {}):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        trees = {module.rel_path: module.tree for module in modules}
        values = heldfrom.value_reader([junction], sites, trees, calls, record)
        _guards, parameters, _sets, writes, _fields = heldfrom.guard_froms(
            [junction], sites, trees, calls, record, reader=values
        )
        fragment = MapFragment(
            map_id="m", derived_from="v", junctions=[junction], read_sites=sites, parameter_froms=parameters, write_froms=writes
        )
        readback.attach(fragment, modules, calls, values, record)
    assert junction.branches[0].read_back is None


#: HP-5 (5): the arm binding a name the bind store then hands on, as updateJobStatus' ``jobStatus = oldJobStatus``
#: (227, pin s) and ``varMap[":jobStatus"] = jobStatus`` (240) for the UPDATE at 241.
RB_NAME = "status_back = original_task_spec.status"
RB_NAME_STORE = 'var_map[":status"] = status_back'


def _rb_split(text: str, between: str = "") -> str:
    """*text* with each write-back arm split into :data:`RB_NAME` and :data:`RB_NAME_STORE`, *between* them, at the
    arm's own indentation."""
    return re.sub(
        r"^(\s*)" + re.escape(RB_ARM) + "$",
        lambda found: "\n".join(found[1] + one for one in (RB_NAME, *([between] if between else []), RB_NAME_STORE)),
        text,
        flags=re.M,
    )


@pytest.mark.parametrize(
    ("between", "shown"),
    [
        ("", True),
        # The name is bound again between the arm and the store: the store hands another value.
        ("status_back = status_back.upper()", False),
        # The status is written between the arm and the store: read up to the store, it is between.
        ("self.cur.execute(sql_update_task_status + comment, {':jediTaskID': jedi_task_id, ':status': 'x'})", True),
    ],
    ids=["name", "rebound", "written"],
)
def test_a_name_arm_its_bind_store_hands_on_is_read_back_as_the_store_s_would_be(
    between: str, shown: bool, tmp_path: Path
) -> None:
    """A branch whose statement binds a name to the column the pass read -- its outcome the literal its test decides,
    not the value -- is read back where one bind store hands the name on to the write of that column, the name bound
    again on no way between: the same reads, key and lock as the store's own arm, what runs between read up to the
    store."""
    text = _rb_split(RN_TASKS, between)
    reads = {
        _rg_line(text, "self.cur.execute(sql_read_task + comment, var_map)"),
        _rg_line(text, "self.cur.execute(sql_read_locked_task + comment, var_map)"),
    }
    calls = {
        _rg_line(text, "to_skip_task, orig_task_spec, locked_tasks_list, locked_tasks_by_another_list = self._read_task_with_unprocessed_inputs("),
        _rg_line(text, "to_skip_task, num_avalanche, num_hpo_samples = self._check_task_with_unprocessed_inputs("),
    }
    for branch in _rb_arms(text, tmp_path, prefix=RB_NAME, outcome="ready"):
        back = branch.read_back
        if not shown:
            assert back is None, branch.line
            continue
        assert back is not None, branch.line
        assert {int(one.rpartition("@")[2]) for one in back.reads} == reads
        assert back.column == "jedi_tasks.status"
        assert back.keys == [f"jediTaskID at {RG_REL}:{min(calls)} and {RG_REL}:{max(calls)}"]
        if between:
            assert back.locked and back.between == [f"{RG_REL}:{branch.line + 1} write"], back.between
            assert writes_its_value(branch)
        else:
            assert back.locked and back.between == [], (back.locked, back.between)
            assert not writes_its_value(branch)


#: updateJobStatus' ``sql1W`` (pin s 108-110): a condition some ways add to the write's WHERE.
RB_NARROW_AT = "        ).format(panda_config.schemaJEDI)\n        # sql to get number of events"
RB_NARROW = (
    "        ).format(panda_config.schemaJEDI)\n"
    "        if original_task_spec.userName:\n"
    '            sql_update_task_status += "AND userName=:userName "\n'
    "        # sql to get number of events"
)


def test_a_condition_some_runs_add_to_the_write_leaves_the_key_every_run_has(tmp_path: Path) -> None:
    """HP-5 (5) on pin s: updateJobStatus' UPDATE at 241 keys ``PandaID`` on every way, ``attemptNr`` too on the ways
    adding ``AND attemptNr=:attemptNr``; the row it writes is the one ``PandaID`` names or none, so the arm is read
    back by that key as where no way adds the condition."""
    assert RN_TASKS.count(RB_NARROW_AT) == 1
    text = _rb_split(RN_TASKS.replace(RB_NARROW_AT, RB_NARROW))
    calls = {
        _rg_line(text, "to_skip_task, orig_task_spec, locked_tasks_list, locked_tasks_by_another_list = self._read_task_with_unprocessed_inputs("),
        _rg_line(text, "to_skip_task, num_avalanche, num_hpo_samples = self._check_task_with_unprocessed_inputs("),
    }
    branches = _rb_arms(text, tmp_path, prefix=RB_NAME, outcome="ready")
    for branch in branches:
        back = branch.read_back
        assert back is not None, branch.line
        assert back.column == "jedi_tasks.status"
        assert back.keys == [f"jediTaskID at {RG_REL}:{min(calls)} and {RG_REL}:{max(calls)}"]
        assert back.locked and back.between == [], (back.locked, back.between)
