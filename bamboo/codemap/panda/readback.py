"""An SQL arm that writes back the column its row held when the pass read it: :attr:`Branch.read_back`.

The querier's BB-6 (P61, MT-ready-stuck 3): ``_check_task_with_unprocessed_inputs`` binds ``var_map[":status"] =
original_task_spec.status`` at 2306 for ``UPDATE JEDI_Tasks SET ...,status=:status,... WHERE jediTaskID=:jediTaskID``,
and ``original_task_spec`` is the task ``_read_task_with_unprocessed_inputs`` packed from its select of the same row
(2115 or 2119, ``FOR UPDATE NOWAIT``), handed on by their common caller ``getTasksToBeProcessed_JEDI`` (3340, 3360)
with no commit between.  The arm writes the status the row held: a reader of who wrote a value the row holds skips it
(:func:`bamboo.codemap.models.writes_its_value`) where the row was locked from the read to the arm and nothing of the
pass wrote the column between.

What is read, on the records once they settle (the value reader of :mod:`bamboo.codemap.panda.heldfrom`):

* the arm's value, its bind (:func:`_bound`), read to its ways -- at the arm, or, where it ends at a parameter,
  at each call handing it (the ParameterFrom's routes) with the parameter's steps after the handed expression.  Every
  way must end at the rows of read statements, at the arm's own column of its one table (a packed object's field
  read as the column of its name).  An arm binding a name is read the same where one bind store hands the name on to
  the write, the name bound again on no way between (:func:`_named_store`): the querier's HP-5 (5), updateJobStatus'
  ``jobStatus = oldJobStatus`` (227, pin s), its branch's outcome the literal its test decides, and
  ``varMap[":jobStatus"] = jobStatus`` (240).  What runs between is read up to the store;
* the key: each read names its row by the arm's key column, filled by what fills the arm's -- in one function the
  same expression, its names bound again on no way from the read to the arm; across a caller, each a parameter handed
  the same name of the caller at the two calls, bound again on no way between;
* the lock: every text of each read takes the row's lock (:func:`transactions.lock_of`), or the pieces a text lacking
  it lacks are put under a test on a ``bool`` parameter that, tied as the key is, rules the arm out wherever they do
  not run (``is_dry_run``);
* what may run between, on the pass: a commit or rollback, a statement writing the column, a call reaching the
  database -- in the read's function from the read to the return the way left by, in the caller between the two
  calls, in the arm's function up to the arm -- unless the literals a way holds decide an ``if`` holding the arm
  against it (``runs._decided_against``).
"""

from __future__ import annotations

import ast
import re
from typing import Any, Iterable, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import (
    KEY_PARAMETER,
    KEY_ROWS,
    Branch,
    HeldSource,
    JunctionNode,
    MapFragment,
    ReadBack,
)
from bamboo.codemap.panda import heldfrom, mustprints, sql, sqltext, transactions
from bamboo.codemap.reaching import reaching, reaching_from

_FOR_UPDATE = re.compile(r"\bFOR\s+UPDATE\b", re.I)


def attach(fragment: MapFragment, modules: Iterable[Any], calls: Any, reader: Any, record: Any) -> int:
    """Set :attr:`Branch.read_back` on each SQL arm writing back its row's column; the count set."""
    if reader is None or calls is None or record is None:
        return 0
    trees = {module.rel_path: module.tree for module in modules}
    judge = _Judge(fragment, trees, calls, reader, record)
    count = 0
    for junction in fragment.junctions:
        for branch in junction.branches:
            found = judge.read_back(junction, branch)
            if found is not None:
                branch.read_back = found
                count += 1
    return count


class _Point:
    """Where a way is read and what fills a key there: the function, the statement, the file."""

    def __init__(self, file: str, func: ast.FunctionDef | ast.AsyncFunctionDef, statement: ast.stmt) -> None:
        self.file, self.func, self.statement = file, func, statement


class _Judge:
    def __init__(self, fragment: MapFragment, trees: dict[str, ast.AST], calls: Any, reader: Any, record: Any) -> None:
        self.trees, self.calls, self.reader, self.record = trees, calls, reader, record
        self.parameters = {(one.owner, one.parameter): one for one in fragment.parameter_froms}

    # -- the arm ------------------------------------------------------------------------------------------------

    def read_back(self, junction: JunctionNode, branch: Branch) -> Optional[ReadBack]:
        if branch.other_lines:
            return None
        sites = mustprints._sites(junction, branch, self.trees)
        if isinstance(sites, str) or len(sites) != 1:
            return None
        (site,) = sites
        func, statement = site.func, site.statement
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or not isinstance(statement, ast.Assign):
            return None
        column = junction.subject.rpartition(".")[2].lower()
        file = junction.owner.partition("::")[0]
        # An SQL arm binding its value (its outcome that value), or a name arm whose name one bind store hands on:
        # updateJobStatus' ``jobStatus = oldJobStatus`` (227, pin s; its branch's outcome the literal its test
        # decides) and ``varMap[":jobStatus"] = jobStatus`` (240) for the UPDATE at 241.
        store: Optional[ast.Assign] = None
        value = _bound(statement, branch.outcome) if branch.outcome.startswith("runtime(") else None
        if value is not None:
            arm_runs = _arm_runs(func, statement, column)
        else:
            named = _named_store(func, statement)
            if named is None:
                return None
            value, store = named
            arm_runs = _arm_runs(func, store, column)
        # The value read as it is: a name or a field of one, not something made of it (``','.join(newItems)``),
        # which the reader may read to the column again.
        if not _direct(value) or not arm_runs:
            return None
        tables = {write.table.rpartition(".")[2].lower() for _run, write in arm_runs}
        if len(tables) != 1:
            return None
        (table,) = tables
        # The one key every run's WHERE has: a condition only some runs add (updateJobStatus' ``AND
        # attemptNr=:attemptNr`` on the ways setting ``sql1W`` so, pin s) narrows the row that key names to it or none.
        keyed = set.intersection(*({key.lower() for key in write.keys} for _run, write in arm_runs))
        if len(keyed) != 1:
            return None
        (key,) = keyed
        arm = _Point(file, func, statement)
        # Read from the read to the statement handing the value to its run: the bind store, for a name arm.
        handing = _Point(file, func, store) if store is not None else arm
        readings = self._readings(arm, value)
        if not readings:
            return None
        reads: set[str] = set()
        ties: set[str] = set()
        locked = True
        between: set[str] = set()
        for point, ways, handed in readings:
            for way in ways:
                if way.kind != KEY_ROWS or not way.column or way.steps or _computed(way):
                    return None
                if way.column != f"{table}.{column}":
                    return None
                found = self._judge_way(handing, arm_runs, key, handing if point is arm else point, handed, way)
                if found is None:
                    return None
                tie, way_locked, way_between = found
                reads.add(way.name.partition(":")[2])
                ties.add(tie)
                locked = locked and way_locked
                between |= way_between
        return ReadBack(
            reads=sorted(reads), column=f"{table}.{column}", keys=sorted(ties), locked=locked, between=sorted(between)
        )

    def _readings(self, arm: _Point, value: ast.expr) -> list[tuple[_Point, list[HeldSource], Optional[ast.Call]]]:
        """Where the arm's value is read to its ways: at the arm, or at each call handing the parameter it ends at
        (with that call); empty where a way ends elsewhere."""
        ways = self._said(value, arm)
        if ways is None or self._field_touched(value, arm):
            return []
        if all(way.kind == KEY_ROWS for way in ways):
            return [(arm, ways, None)]
        if len(ways) != 1 or ways[0].kind != KEY_PARAMETER or _computed(ways[0]) or not _field_steps(ways[0].steps):
            return []
        parameter, steps = ways[0].name, "".join(ways[0].steps)
        found = self.parameters.get((heldfrom.owner_of(arm.file, arm.func), parameter))
        if found is None:
            return []
        out: list[tuple[_Point, list[HeldSource], Optional[ast.Call]]] = []
        for place in sorted({source.route[-1] for source in found.sources if source.route}):
            call_file, _sep, line = place.rpartition(":")
            caller = self._function_at(call_file, int(line))
            if caller is None:
                return []
            call = _call_at(caller, int(line), arm.func.name)
            handed = _handed(call, arm.func, parameter) if call is not None else None
            if call is None or handed is None:
                return []
            statement = _statement_of(call)
            if statement is None:
                return []
            point = _Point(call_file, caller, statement)
            expr = ast.parse(ast.unparse(handed) + steps, mode="eval").body
            read = self._said(expr, point, parent=statement)
            if read is None or not read or self._field_touched(expr, point):
                return []
            out.append((point, read, call))
        if not out or any(not source.route for source in found.sources):
            return []
        return out

    def _said(self, expr: ast.expr, point: _Point, parent: Optional[ast.AST] = None) -> Optional[list[HeldSource]]:
        if parent is not None:
            # Parent links as the build's are, none on the nodes every tree shares (pathcond.SHARED_NODES).
            pathcond.attach_parents(expr)
            expr.parent = parent  # type: ignore[attr-defined]
        ways = self.reader.read(expr, point.statement, point.file, point.func)
        sources, stops = self.reader.said(ways, ast.unparse(expr), f"{point.file}:{point.statement.lineno}")
        if stops:
            return None
        return list(sources)

    def _field_touched(self, expr: ast.expr, point: _Point) -> bool:
        """Whether a change after its row fill may reach the field *expr* reads off an object (``taskSpec.splitRule``):
        the object's ways, read at *point*, carry one past their last fill -- 4057's ``taskSpec.setPreProcessed()``
        stores ``self.splitRule`` (JediTaskSpec 723-731) after 3880's ``taskSpec.pack(resRT)``.  The field's own way
        may not show it: a value made of the field and stored back is read to the field again.  A name read whole
        has no field."""
        if not isinstance(expr, ast.Attribute):
            return False
        chain: list[str] = []
        node: ast.expr = expr
        while isinstance(node, ast.Attribute):
            chain.insert(0, f".{node.attr}")
            node = node.value
        # A name of its own, placed where the chain's is: a reader reads a line off it (``self``'s field ways).
        root = ast.copy_location(ast.Name(id=node.id, ctx=ast.Load()), node) if isinstance(node, ast.Name) else None
        if root is None:
            return True
        ways = self._said(root, point, parent=point.statement)
        if ways is None:
            return True
        for way in ways:
            filled = [index for index, change in enumerate(way.changes) if change.kind == "row"]
            after = way.changes[filled[-1] + 1 :] if filled else way.changes
            if any(heldfrom._touches_path(change, chain[0]) for change in after):  # type: ignore[arg-type]
                return True
        return False

    def _function_at(self, file: str, line: int) -> Optional[ast.FunctionDef | ast.AsyncFunctionDef]:
        tree = self.trees.get(file)
        if tree is None:
            return None
        found = mustprints._function_at(tree, line)
        return found if isinstance(found, (ast.FunctionDef, ast.AsyncFunctionDef)) else None

    # -- one way ------------------------------------------------------------------------------------------------

    def _judge_way(
        self,
        arm: _Point,
        arm_runs: list[tuple[sql.Execution, sqltext.SqlWrite]],
        key: str,
        point: _Point,
        handed: Optional[ast.Call],
        way: HeldSource,
    ) -> Optional[tuple[str, bool, set[str]]]:
        """``(the key tie, locked, what may run between)`` for one way of the arm's value, None where the read's
        row is not shown to be the arm's."""
        owner, _sep, line = way.name.partition(":")[2].rpartition("@")
        read_file = owner.partition("::")[0]
        read_func = self._function_at(read_file, int(line))
        if read_func is None:
            return None
        read_runs = [run for run in sql.executions(read_func) if run.call.lineno == int(line)]
        read_statement = _statement_of(read_runs[0].call) if read_runs else None
        if read_statement is None:
            return None
        # Where the read is met in the reading function: itself, or the call its way came back through.
        came = None
        if way.route:
            came_file, _sep, came_line = way.route[0].rpartition(":")
            if came_file != point.file:
                return None
            came = _call_at(point.func, int(came_line), read_func.name)
            if came is None:
                return None
        met = _statement_of(came) if came is not None else read_statement
        if met is None or (came is None and read_func is not point.func):
            return None
        # The key: what fills the read's and the arm's, as the reading function spells it.
        read_keys = {
            _read_key_fill(read_func, run, key, came) for run in read_runs
        }
        arm_keys = {_arm_key_fill(arm.func, run, write, key, handed) for run, write in arm_runs}
        if None in read_keys or None in arm_keys or len(read_keys | arm_keys) != 1:
            return None
        (tie,) = read_keys | arm_keys
        assert tie is not None
        root = pathcond.chain_root(ast.parse(tie, mode="eval").body)
        until = point.statement
        if root is None or _bound_between(point.func, root, met, until):
            return None
        locked = self._locked(read_func, read_runs, came, arm, handed, point, met)
        between = self._between(arm, arm_runs, read_func, read_statement, way, point, met, until, came)
        where = f"{point.file}:{met.lineno}" if came is not None else f"{read_file}:{read_statement.lineno}"
        return f"{tie} at {where} and {point.file}:{until.lineno}", locked, between

    def _locked(
        self,
        read_func: ast.FunctionDef | ast.AsyncFunctionDef,
        read_runs: list[sql.Execution],
        came: Optional[ast.Call],
        arm: _Point,
        handed: Optional[ast.Call],
        point: _Point,
        met: ast.stmt,
    ) -> bool:
        """Whether every text of the read that may run on the arm's pass takes the row's lock."""
        locking = [run for run in read_runs if transactions.lock_of(run.sql)[2]]
        if len(locking) == len(read_runs):
            return True
        if not locking:
            return False
        pieces: list[ast.stmt] = []
        for run in locking:
            held = _FOR_UPDATE.search(run.sql)
            if held is None:
                return False
            for start, end, way_of in run.pieces:
                if start <= held.start() < end:
                    pieces += [one for one in way_of if isinstance(one, ast.stmt) and pathcond.enclosing_function(one) is read_func]
        if not pieces:
            return False
        flags = _bool_parameters(read_func)
        tested = {
            one.id
            for piece in pieces
            for test, _keeps in pathcond._tests_on(piece, read_func)
            for one in walk(test)
            if isinstance(one, ast.Name) and one.id in flags
        }
        if len(tested) != 1:
            return False
        (flag,) = tested
        # The arm's flag: the same parameter where the read is the arm's function's own, else the one handed the
        # same name at the two calls.
        arm_flag = flag
        if read_func is not arm.func:
            name = _handed_name(came, read_func, flag) if came is not None else None
            if name is None or _bound_between(point.func, name, met, point.statement):
                return False
            arm_flag = next(
                (one for one in _bool_parameters(arm.func) if handed is not None and _handed_name(handed, arm.func, one) == name),
                "",
            )
            if not arm_flag:
                return False
        for value in (True, False):
            if pathcond.ruled_out_by(arm.statement, arm.func, {arm_flag: value}):
                continue
            if not all(pathcond.runs_by(piece, read_func, {flag: value}) for piece in pieces):
                return False
        return True

    def _between(
        self,
        arm: _Point,
        arm_runs: list[tuple[sql.Execution, sqltext.SqlWrite]],
        read_func: ast.FunctionDef | ast.AsyncFunctionDef,
        read_statement: ast.stmt,
        way: HeldSource,
        point: _Point,
        met: ast.stmt,
        until: ast.stmt,
        came: Optional[ast.Call],
    ) -> set[str]:
        """``file:line what`` of each commit, rollback, write of the column or call reaching the database that may
        run on the pass from the read to the arm."""
        column = way.column
        found: set[str] = set()
        arm_lines = {run.call.lineno for run, _write in arm_runs}
        stretches: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, ast.stmt, list[ast.stmt]]] = []
        if came is not None:
            returns: list[ast.stmt] = [
                one
                for one in walk(read_func)
                if isinstance(one, ast.Return)
                and pathcond.enclosing_function(one) is read_func
                and f"{_file_of(self.trees, read_func)}:{one.lineno}" in way.chosen
            ]
            stretches.append((_file_of(self.trees, read_func), read_func, read_statement, returns or [one for one in walk(read_func) if isinstance(one, ast.Return)]))
        stretches.append((point.file, point.func, met, [until]))
        if point.func is not arm.func:
            first = arm.func.body[0]
            stretches.append((arm.file, arm.func, first, [arm.statement]))
        for file, func, start, ends in stretches:
            for statement, what in self._may_change(file, func, column, arm_lines):
                if statement is start or any(statement is end for end in ends):
                    continue
                if not (reaching_from(start, statement, []) or statement is start):
                    continue
                if not any(reaching_from(statement, end, []) for end in ends):
                    continue
                if all(runs_decided_against(func, statement, end) for end in ends):
                    continue
                found.add(f"{file}:{statement.lineno} {what}")
        return found

    def _may_change(
        self, file: str, func: ast.FunctionDef | ast.AsyncFunctionDef, column: str, skip: set[int]
    ) -> list[tuple[ast.stmt, str]]:
        """The statements of *func* that may end the transaction or change *column* (``table.column``): a commit or
        rollback, a run writing it, a call reaching the database that is no run, fetch or commit of its own."""
        table, _sep, field = column.partition(".")
        _begins, commits, rollbacks = transactions._ends_of(func)
        found: list[tuple[ast.stmt, str]] = [(one, "commit") for one in commits] + [(one, "rollback") for one in rollbacks]
        ended = {id(one) for one, _what in found}
        for run in sql.executions(func):
            if run.call.lineno in skip:
                continue
            if any(
                write.table.rpartition(".")[2].lower() == table and (not write.columns or field in {one.lower() for one in write.columns})
                for write in sqltext.writes(run.sql)
            ):
                statement = _statement_of(run.call)
                if statement is not None:
                    found.append((statement, "write"))
        for node in walk(func):
            if not isinstance(node, ast.Call) or pathcond.enclosing_function(node) is not func:
                continue
            statement = _statement_of(node)
            # The function's own statements and fetches (a write among them is read above) and its commits are no
            # call into another's.
            if statement is None or id(statement) in ended or self.record.is_database(file, node):
                continue
            if self._reaches_database(file, func, node):
                found.append((statement, "call"))
        return found

    def _reaches_database(self, file: str, func: ast.AST, call: ast.Call) -> bool:
        placed = self.calls.callees(file, func, call)
        # The reach record spells a method with its class (``file::Class.method``).
        owners = [f"{target.file}::{pathcond.qualified_name(target.func)}" for target in placed.targets]
        owners = [one for one in owners if one in self.record.rows]
        if not owners:
            return False
        return any(self.record.rows[owner].database for owner, _cls in self.record.closure(owners))


# -- helpers --------------------------------------------------------------------------------------------------------


def _bound(statement: ast.stmt, outcome: str) -> Optional[ast.expr]:
    """The value an SQL arm's statement binds, where the arm's runtime outcome is that value: ``original_task_spec.status``
    for ``var_map[":status"] = original_task_spec.status`` with the outcome ``runtime(original_task_spec.status)``;
    None for any other statement."""
    if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
        return None
    target = statement.targets[0]
    if not (
        isinstance(target, ast.Subscript)
        and isinstance(target.slice, ast.Constant)
        and isinstance(target.slice.value, str)
        and target.slice.value.startswith(":")
    ):
        return None
    return statement.value if outcome == f"runtime({ast.unparse(statement.value)})" else None


def runs_decided_against(func: ast.AST, point: ast.stmt, site: ast.stmt) -> bool:
    from bamboo.codemap.panda import runs

    return runs._decided_against(func, point, site)


def _file_of(trees: dict[str, ast.AST], func: ast.AST) -> str:
    root: Any = func
    while getattr(root, "parent", None) is not None:
        root = root.parent
    return next((file for file, tree in trees.items() if tree is root), "")


def _named_store(
    func: ast.FunctionDef | ast.AsyncFunctionDef, statement: ast.Assign
) -> Optional[tuple[ast.expr, ast.Assign]]:
    """For an arm binding a name (``jobStatus = oldJobStatus``), its value and the one bind store of *func* handing
    the name on (``varMap[":jobStatus"] = jobStatus``) that the arm's binding reaches with the name bound again on no
    way between; None where the arm binds no name or no such store, or several, is found."""
    if len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
        return None
    name = statement.targets[0].id
    sites = [one.site for one in pathcond.bindings(func, name) if not one.nested]
    stores = [
        node
        for node in walk(func)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Subscript)
        and isinstance(node.targets[0].slice, ast.Constant)
        and isinstance(node.targets[0].slice.value, str)
        and node.targets[0].slice.value.startswith(":")
        and isinstance(node.value, ast.Name)
        and node.value.id == name
        and pathcond.leads_to(statement, node)
        and all(one is statement for one in reaching_from(statement, node, sites))
    ]
    if len(stores) != 1:
        return None
    return statement.value, stores[0]


def _direct(value: ast.expr) -> bool:
    """Whether *value* is a name or a chain of fields off one (``original_task_spec.status``)."""
    while isinstance(value, ast.Attribute):
        value = value.value
    return isinstance(value, ast.Name)


def _computed(way: HeldSource) -> bool:
    """Whether *way*'s value is made from its end, not the end's own: through a call or an operator
    (``status_text = f"{original_task_spec.status}"``).  A change on the end's object is read apart
    (:meth:`_Judge._field_touched`)."""
    return bool(way.through)


def _field_steps(steps: Iterable[str]) -> bool:
    """Whether *steps* are fields alone (``.status``), as an object's field the arm writes back is read: an element
    (``[*]``) or an item is no one row's column."""
    return all(re.fullmatch(r"\.[A-Za-z_][A-Za-z0-9_]*", step) for step in steps)


def _statement_of(node: Optional[ast.AST]) -> Optional[ast.stmt]:
    if node is None:
        return None
    if isinstance(node, ast.stmt):
        return node
    return next((one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None)


def _arm_runs(
    func: ast.FunctionDef | ast.AsyncFunctionDef, statement: ast.Assign, column: str
) -> list[tuple[sql.Execution, sqltext.SqlWrite]]:
    """Each run *statement*'s bind store fills, with its write of *column*: the bind store ``m[":c"] = v`` reaching
    the run, the run's ``SET`` giving *column* that bind."""
    target = statement.targets[0]
    if not (
        isinstance(target, ast.Subscript)
        and isinstance(target.value, ast.Name)
        and isinstance(target.slice, ast.Constant)
        and isinstance(target.slice.value, str)
    ):
        return []
    varmap, bind = target.value.id, target.slice.value
    found = []
    for run in sql.executions(func):
        if run.varmap != varmap:
            continue
        if not any(one.site is statement for one in sql.bound_values(func, varmap, bind, at=run.call)):
            continue
        for write in sqltext.writes(run.sql):
            given = {name.lower(): value for name, value in write.columns.items()}.get(column)
            if write.kind == "update" and given is not None and given.kind == "bind" and given.text == bind:
                found.append((run, write))
    return found


def _read_key_fill(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, key: str, came: Optional[ast.Call]
) -> Optional[str]:
    """What fills the read's ``<key> = :bind``, as the reading function spells it: the expression in its own
    function, or -- read in a callee -- what the call it came back through hands the parameter filling it."""
    clauses = sqltext.where_clauses(run.sql)
    if not clauses or run.varmap is None:
        return None
    terms = sqltext._keys("WHERE " + clauses[0], set())
    bind = next((one for column, one in terms.items() if column.lower() == key), None)
    if bind is None:
        return None
    filled = sql.bound_values(func, run.varmap, bind, at=run)
    if len({ast.unparse(one.value) for one in filled}) != 1:
        return None
    value = filled[0].value
    if came is None:
        return ast.unparse(value) if pathcond.chain_root(value) is not None else None
    if not isinstance(value, ast.Name) or not _parameter_at(func, value):
        return None
    return _handed_name(came, func, value.id)


def _arm_key_fill(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    run: sql.Execution,
    write: sqltext.SqlWrite,
    key: str,
    handed: Optional[ast.Call],
) -> Optional[str]:
    bind = next((one for column, one in write.keys.items() if column.lower() == key), None)
    if bind is None or run.varmap is None:
        return None
    filled = sql.bound_values(func, run.varmap, bind, at=run)
    if len({ast.unparse(one.value) for one in filled}) != 1:
        return None
    value = filled[0].value
    if handed is None:
        return ast.unparse(value) if pathcond.chain_root(value) is not None else None
    if not isinstance(value, ast.Name) or not _parameter_at(func, value):
        return None
    return _handed_name(handed, func, value.id)


def _parameter_at(func: ast.FunctionDef | ast.AsyncFunctionDef, name: ast.Name) -> bool:
    """Whether the bare *name* holds the parameter of its name where it is read: no binding of the function's but the
    parameter list reaches it."""
    sites = [one.site for one in pathcond.bindings(func, name.id) if not one.nested]
    return list(reaching(name, [func.args, *sites])) == [func.args]


def _bool_parameters(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = func.args
    return {
        one.arg
        for one in [*args.posonlyargs, *args.args, *args.kwonlyargs]
        if isinstance(one.annotation, ast.Name) and one.annotation.id == "bool"
    }


def _handed(call: ast.Call, callee: ast.FunctionDef | ast.AsyncFunctionDef, parameter: str) -> Optional[ast.expr]:
    """What *call* hands *callee*'s *parameter*: by keyword, or by position (``self`` not counted for a method called
    on a receiver); None where a star may move it or nothing is handed."""
    given = next((one.value for one in call.keywords if one.arg == parameter), None)
    if given is not None:
        return given
    names = [one.arg for one in [*callee.args.posonlyargs, *callee.args.args]]
    if names and names[0] in ("self", "cls") and isinstance(call.func, ast.Attribute):
        names = names[1:]
    if parameter not in names:
        return None
    index = names.index(parameter)
    if index >= len(call.args) or any(isinstance(one, ast.Starred) for one in call.args[: index + 1]):
        return None
    return call.args[index]


def _handed_name(call: ast.Call, callee: ast.FunctionDef | ast.AsyncFunctionDef, parameter: str) -> Optional[str]:
    given = _handed(call, callee, parameter)
    return given.id if isinstance(given, ast.Name) else None


def _call_at(func: ast.AST, line: int, name: str) -> Optional[ast.Call]:
    """The one call of *func*'s own on *line* (its first line) of a function named *name*."""
    found = [
        node
        for node in walk(func)
        if isinstance(node, ast.Call)
        and node.lineno == line
        and pathcond.enclosing_function(node) is func
        and (node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")) == name
    ]
    return found[0] if len(found) == 1 else None


def _bound_between(func: ast.AST, name: str, start: ast.stmt, end: ast.stmt) -> bool:
    """Whether a binding of *name* in *func* may run on a way from *start* to *end*, other than *start* itself."""
    sites = [one.site for one in pathcond.bindings(func, name) if not one.nested]
    return any(site is not start for site in reaching_from(start, end, sites))
