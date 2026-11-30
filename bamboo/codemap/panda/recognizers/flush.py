"""The write that happens somewhere other than where the value was decided.

JEDI is a read-modify-write system, and most of its writes are spelled the way
that implies::

    taskSpec.status = self.getFinalTaskStatus(taskSpec)   # decided here
    tmpLog.info(f"set task_status={taskSpec.status}")      # announced here
    self.taskBufferIF.updateTask_JEDI(taskSpec, {"jediTaskID": ...})   # written here

The proxy end of that is a generic flush::

    sqlU = f"UPDATE {schema}.JEDI_Tasks SET {taskSpec.bindUpdateChangesExpression()} "

whose ``SET`` clause the map cannot read, because there is nothing to read: the
columns are ``_changedAttrs``, which ``JediTaskSpec.__setattr__`` filled from
the caller's assignments.  So the write is not invisible, it is *displaced* --
the attribute slice already holds every decision at full coverage, and what was
missing is that the flush is where they land.

Two things follow, and only the second needs recording.

The decision is already a junction, so no new node is warranted here.  What is
not already recorded is the flush's own ``WHERE``: ``updateTask_JEDI`` appends
``status IN (:old_...)`` when its caller supplies ``oldStatus``, and twelve of
its twenty-two call sites do.  That is the same compare-and-set the SQL slice
records on a statement it can read whole, arriving in a different spelling --
and letting the two spellings disagree about one fact is the failure this map
has had to correct more than once.

Three readings keep it from over-claiming, each answering a way the naive rule
is wrong:

*Which columns the flush writes* is what the caller changed, since that is what
``_changedAttrs`` holds -- so a guard on a column this caller never touched is
row selection, not a race.

*Minus what the flush resets.*  ``updateTask_JEDI`` opens with
``taskSpec.resetChangedAttr("jediTaskID")``, which is the method saying outright
that it does not write the column its ``WHERE`` identifies rows by.

*Minus guards the caller did not ask for.*  The ``status IN`` fragment is
appended under ``if oldStatus is not None``, a path condition on a parameter,
so whether it applies is settled one step up at the call site -- the one hop
the backward-slicing rules allow for a formal argument.  Without it the ten
callers that pass no ``oldStatus`` would be told their write races when it
does not, and a caveat invented is worse here than a caveat missed: it is the
confirmed candidates it weakens.  Settled by what the call hands, not by its
handing something: ``updateJob`` adds its ``jobStatus`` test under ``if
inJobsDefined``, and ``updateJobs`` hands on its own flag, so the guard holds
when that flag does, which the call cannot say (``row_precondition_when``).
"""

from __future__ import annotations

import ast
import re
from typing import NamedTuple, Optional, cast

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond, values
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import own_nodes
from bamboo.codemap.models import (
    KEY_IN_CALLEE,
    KEY_NO_BIND,
    TAKES_ALL,
    TAKES_CHANGED,
    TAKES_EITHER,
    Branch,
    ConditionalGuard,
    Emit,
    JunctionNode,
    KeyFrom,
    RowKeySource,
    SourceModule,
    SubjectNode,
    Unchanged,
)
from bamboo.codemap.panda import sql, sqltext
from bamboo.codemap.panda.attribution import SpecAttributor
from bamboo.codemap.panda.recognizers import logfile, sqlwrite
from bamboo.codemap.panda.recognizers.emit import row_count_lines
from bamboo.codemap.panda.recognizers.trigger import sole_definitions
from bamboo.codemap.pathcond import (
    attach_parents,
    enclosing_function,
    functions_with_owner,
    path_condition,
    site_of,
    targets_of,
)
from bamboo.codemap.reaching import bound_once

#: The spec classes declare this to build a ``SET`` clause out of whatever was
#: assigned to them.  Its presence is the method saying it is a flush.
FLUSH_EXPRESSION = "bindUpdateChangesExpression"

#: And this to take a column back out of that clause.
RESET_CHANGED = "resetChangedAttr"


class Flush(NamedTuple):
    """A method that persists whatever its caller changed on a spec."""

    spec_classes: frozenset[str]
    #: (class, column) -> (the predicate term, for each way its text is written the statement running the statement
    #: and the statements of the method the text is written on: whether a call runs it is asked of their tests at the
    #: call, :func:`_carried_at`).  The class is the one the term's statement flushes: ``update_workflow``'s
    #: ``workflow_id=:workflow_id`` is a workflow's row, and a step has a column of that name too.
    guards: dict[tuple[str, str], tuple[str, tuple[tuple[ast.stmt, tuple[ast.stmt, ...]], ...]]]
    #: columns the method takes back out of the clause before writing
    excluded: frozenset[str]
    parameters: tuple[str, ...]
    #: lines the method writes about how many rows its write changed
    rows_emits: tuple[Emit, ...] = ()
    #: the method, ``file::name``
    owner: str = ""
    #: ``(class, line, table)`` of each statement flushing a spec of the class: whose own records name its rows
    flushed: frozenset[tuple[str, int, str]] = frozenset()
    #: the dict parameter whose items make those statements' ``WHERE`` (``updateTask_JEDI``'s ``criteria``), or ""
    criteria: str = ""
    #: (class, column) -> (the term as written, the method, {bind: its values in the method}) for a guard the method
    #: does not settle itself -- ``status IN (:old___in)`` from its ``oldStatus`` -- settled at each call
    #: (:func:`_guard_at`)
    guard_binds: dict = {}
    #: the method's ``def``, whose tests a call's arguments are read against
    method: Optional[ast.AST] = None
    #: the parameters the method tests and never binds again: the ones what a call hands decides
    flags: frozenset[str] = frozenset()
    #: ``(class, the execute call, the flush calls its SET came from)`` of each statement flushing a spec of the class:
    #: the method's own assignments a flush call takes write the row only where the statement's guards hold
    #: (:func:`_own_arms`)
    made_at: tuple[tuple[str, ast.Call, tuple[ast.Call, ...]], ...] = ()


def _parameters(func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    """Positional parameters in order, ``self`` included so indices line up."""
    return tuple(arg.arg for arg in func.args.args) + tuple(
        arg.arg for arg in func.args.kwonlyargs
    )


def _is_flush_call(node: object) -> bool:
    """Whether *node* is a ``spec.bindUpdateChangesExpression()`` call."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == FLUSH_EXPRESSION
    )


def _names_flush_call(source: str) -> bool:
    """Whether a hole's *source* -- the expression the run did not follow -- is a flush call."""
    try:
        return _is_flush_call(ast.parse(source, mode="eval").body)
    except SyntaxError:
        return False


def _flushed_set(run: sql.Execution, match: re.Match) -> bool:
    """Whether the ``SET`` of *match* is what a ``bindUpdateChangesExpression()`` call returned, as the run says.

    Its text came from the call -- a piece whose way passes it, or the hole
    that stands for it where the run did not follow it -- and nothing but
    whitespace came from anywhere else.  Where the build follows the call, the
    clause is the callee's loop: a hole where an attribute changed, nothing
    where none did.  The text alone cannot tell that nothing from a clause the
    method left empty: ``updateJob`` appends the ``SET`` of its
    ``JEDI_Datasets`` update under ``if cType == "hold"`` / ``elif cType ==
    "touse"`` with no ``else``, and on the third path the clause is empty --
    whose ``WHERE`` was then read as the flush's.
    """
    start = run.sql.upper().rfind("SET", match.start(), match.start(2)) + len("SET")
    end = match.end(2)
    rest = list(run.sql[start:end])
    called = False

    def came_from_the_call(begin: int, finish: int) -> None:
        nonlocal called
        called = True
        for at in range(max(begin, start), min(finish, end)):
            rest[at - start] = " "

    for at, hole in run.holes:
        if start <= at < end and _names_flush_call(hole.source):
            came_from_the_call(at, at + len("{}"))
    for begin, finish, way in run.pieces:
        if begin < end and start < finish and any(_is_flush_call(node) for node in way):
            came_from_the_call(begin, finish)
    return called and not "".join(rest).strip()


def _flushed_classes(
    run: sql.Execution,
    match: re.Match,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    attributor: SpecAttributor,
) -> set[str]:
    """The classes of the specs whose ``bindUpdateChangesExpression()`` the ``SET`` of *match* is: the call's object, in
    the hole standing for it or on the way of the piece it gave."""
    start = run.sql.upper().rfind("SET", match.start(), match.start(2))
    end = match.end(2)
    made = [
        ast.parse(hole.source, mode="eval").body.func  # type: ignore[attr-defined]
        for at, hole in run.holes
        if start <= at < end and _names_flush_call(hole.source)
    ]
    made += [
        node.func
        for begin, finish, way in run.pieces
        if begin < end and start < finish
        for node in way
        if _is_flush_call(node)
    ]
    return {spec for spelled in made if (spec := attributor.class_of(spelled.value, func, owner))}


def _criteria(run: sql.Execution, match: re.Match, parameters: tuple[str, ...], dicts: frozenset[str]) -> str:
    """The dict parameter whose items the ``WHERE`` of *match* is made of, or ``""``: a hole of the ``WHERE`` written
    in a loop over it -- ``updateTask_JEDI``'s ``for tmpKey, tmpVal in criteria.items(): sql += f"{tmpKey}={crKey}
    AND "``, its values bound by the keys.  The row is then the one the dict its caller hands it names, whatever the
    spec beside it holds."""
    for at, hole in run.holes:
        if at < match.end(2):
            continue
        node = hole.stmt
        while isinstance(node, ast.AST) and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if isinstance(node, (ast.For, ast.AsyncFor)):
                looped, known = node.iter, dicts
                if (
                    isinstance(looped, ast.Call)
                    and isinstance(looped.func, ast.Attribute)
                    and looped.func.attr in ("items", "keys")
                ):
                    looped, known = looped.func.value, frozenset(parameters)
                if isinstance(looped, ast.Name) and looped.id in parameters and looped.id in known:
                    return looped.id
            node = getattr(node, "parent", None)
    return ""


def _where_terms(run: sql.Execution, match: re.Match) -> dict[str, tuple[str, list[tuple[int, int]]]]:
    """``{column: (its test, where in the run's text)}`` of the ``WHERE`` *match* begins, read off the statement's tree
    as the SQL slice reads its own (:func:`sqltext.where_terms`): ``updateJob``'s ``(jobStatus=:oldJobStatus1 OR
    jobStatus=:oldJobStatus2)`` is one test, and read term by term it was its second half.  Where the tree does not
    read it, term by term, the first test of each column."""
    read = sqltext.where_terms(run.sql)
    if read is not None:
        return read
    found: dict[str, tuple[str, list[tuple[int, int]]]] = {}
    for term_match in sqltext._TERM.finditer(run.sql, match.end(2)):
        found.setdefault(term_match.group(2), (term_match.group(1), [term_match.span(1)]))
    return found


def _ways(
    func: ast.FunctionDef | ast.AsyncFunctionDef, run: sql.Execution, spans: list[tuple[int, int]]
) -> Optional[tuple[tuple[ast.stmt, tuple[ast.stmt, ...]], ...]]:
    """For the way of each piece of *run* holding a part of *spans*, the statement running *run* and the statements of
    *func* on the way.

    The ways are those of the pieces holding the term (:attr:`sql.Execution.pieces`) -- where its text was written
    and each name it was put into -- as the SQL slice reads the guards of a statement it can read whole
    (``sqlwrite._guard_conditions``); whether a call runs the term is asked of their tests at the call
    (:func:`_carried_at`).  Looking for the term's text among the method's literals instead tied it to nothing where
    the method formats it -- ``updateTask_JEDI`` appends ``f"status IN ({old_status_var_names_str}) AND "`` -- so
    every caller was told the guard; and to a test above the same text elsewhere -- ``registerTaskInOneShot_JEDI``'s
    ``jediTaskID=:jediTaskID``, unconditional in its flush, to ``taskParams``.

    ``None`` where no piece holds the term, or one was written under a test of another function, whose names say
    nothing here: the term is then not said, as the SQL slice leaves such a column out.
    """
    ways = [way for begin, finish, way in run.pieces if any(begin < end and start < finish for start, end in spans)]
    if not ways or any(sqlwrite._tests_on_way(func, way) is None for way in ways):
        return None
    execute = site_of(run.call)
    if not isinstance(execute, ast.stmt):
        return None
    return tuple(
        dict.fromkeys(
            (execute, tuple(node for node in way if isinstance(node, ast.stmt) and enclosing_function(node) is func))
            for way in ways
        )
    )


def flush_methods(
    modules: list[SourceModule], attributor: SpecAttributor
) -> dict[str, Flush]:
    """Return ``{method name: what it flushes}`` for the generic-update idiom.

    Keyed by name, so restricted to names one module implements -- the same
    limit the trigger slice puts on a cross-module hop, for the same reason.
    """
    only_here = sole_definitions(modules)
    # The same resolver the SQL slice builds, built again here rather than
    # threaded through ``attach``: both halves of a ``row_precondition`` have
    # to be settled by one rule, and the rule is ``sql.settled_precondition``
    # -- what each caller supplies is only the table of declared constants.
    settle = values.resolver(sql._CALLS)
    declared = logfile.declared_files(modules)
    inherited = logfile.inherited_files(modules, declared)
    found: dict[str, Flush] = {}
    for module in modules:
        # Whether a fragment is appended under a test is half of what this
        # reader needs, and that is unreadable without parent links.  Attached
        # here rather than relied on from an earlier slice: a recognizer that
        # works only when another ran first fails silently when it does not.
        attach_parents(module.tree)
        for func, owner in functions_with_owner(module.tree):
            if only_here.get(func.name) != module.rel_path:
                continue
            classes: set[str] = set()
            excluded: set[str] = set()
            for node in walk(func):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                if node.func.attr == FLUSH_EXPRESSION:
                    spec = attributor.class_of(node.func.value, func, owner)
                    if spec:
                        classes.add(spec)
                elif node.func.attr == RESET_CHANGED and node.args:
                    argument = node.args[0]
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        excluded.add(argument.value)
            if not classes:
                continue
            parameters = _parameters(func)
            guards: dict[tuple[str, str], tuple[str, tuple[tuple[ast.stmt, tuple[ast.stmt, ...]], ...]]] = {}
            guard_binds: dict[tuple[str, str], tuple] = {}
            flushed: set[tuple[str, int, str]] = set()
            made_at: list[tuple[str, ast.Call, tuple[ast.Call, ...]]] = []
            criteria = ""
            dicts = sqlwrite._dict_names(func)
            for run in sql.executions(func):
                for match in sqltext._UPDATE.finditer(run.sql):
                    if not _flushed_set(run, match):
                        # A readable ``SET`` is the SQL slice's business; this
                        # reader exists for the clause the spec writes.
                        continue
                    table = match.group(1).split(".")[-1]
                    here = _flushed_classes(run, match, func, owner, attributor)
                    flushed |= {(spec, run.call.lineno, table) for spec in here}
                    made_at.extend(
                        (spec, run.call, calls) for spec, calls in _made_calls(run, match, func, owner, attributor).items()
                    )
                    criteria = criteria or _criteria(run, match, parameters, dicts)
                    for column, (raw, spans) in sorted(_where_terms(run, match).items()):
                        ways = _ways(func, run, spans)
                        if ways is None:
                            continue
                        term = re.sub(r"\s+", " ", raw).strip()
                        # Settled here for the same reason the SQL slice
                        # settles its own: these terms land in the *same*
                        # ``row_precondition`` list, and one half spelling the
                        # bind while the other spells the value would leave the
                        # list unreadable and the gate comparing it against a
                        # reader's values half blind.
                        settled, done = sql.settled_precondition(
                            term, func, run.varmap, run.window, settle, at=run
                        )
                        for spec in sorted(here or classes):
                            held = guards.get((spec, column))
                            if held is not None:
                                # The same test written on another way is written on either.
                                if held[0] == settled:
                                    guards[(spec, column)] = (settled, tuple(dict.fromkeys(held[1] + ways)))
                                continue
                            guards[(spec, column)] = (settled, ways)
                            if not done and run.varmap is not None:
                                guard_binds[(spec, column)] = (
                                    term,
                                    func,
                                    {
                                        key: tuple(sql.bound_values(func, run.varmap, key, run.window, at=run))
                                        for key in sql.precondition_binds(term)
                                    },
                                )
            found[func.name] = Flush(
                spec_classes=frozenset(classes),
                guards=guards,
                excluded=frozenset(excluded),
                parameters=parameters,
                rows_emits=tuple(
                    row_count_lines(
                        func, logfile.files_of(module.rel_path, declared, inherited)
                    )
                ),
                owner=f"{module.rel_path}::{calls_mod.def_name(func)}",
                flushed=frozenset(flushed),
                criteria=criteria,
                guard_binds=guard_binds,
                method=func,
                flags=frozenset(sqlwrite._flag_parameters(func)),
                made_at=tuple(made_at),
            )
    return found


def _made_calls(
    run: sql.Execution,
    match: re.Match,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    attributor: SpecAttributor,
) -> dict[str, tuple[ast.Call, ...]]:
    """By class, the ``bindUpdateChangesExpression()`` calls of *func* the ``SET`` of *match* came from: on the way of
    a piece the run gave it, or, where the run left a hole for the call, the call of *func* spelled as the hole, before
    the statement -- keepJob's ``job.bindUpdateChangesExpression()`` at 172 for its ``UPDATE`` run at 189."""
    start = run.sql.upper().rfind("SET", match.start(), match.start(2))
    end = match.end(2)
    made: list[ast.Call] = [
        node
        for begin, finish, way in run.pieces
        if begin < end and start < finish
        for node in way
        if _is_flush_call(node) and isinstance(node, ast.Call)
    ]
    spelled = {hole.source for at, hole in run.holes if start <= at < end and _names_flush_call(hole.source)}
    if spelled:
        made += [
            node
            for node in walk(func)
            if _is_flush_call(node)
            and isinstance(node, ast.Call)
            and ast.unparse(node) in spelled
            and node.lineno <= run.call.lineno
        ]
    found: dict[str, list[ast.Call]] = {}
    for call in dict.fromkeys(made):
        spec = attributor.class_of(cast(ast.Attribute, call.func).value, func, owner)
        if spec:
            found.setdefault(spec, []).append(call)
    return {spec: tuple(calls) for spec, calls in found.items()}


class _Built:
    """What a call hands a parameter by an expression that makes a new value -- an operator, a comprehension, an
    f-string: not ``None``, and nothing else known.  ``JobGenerator.runImpl`` hands ``updateTask_JEDI``
    ``oldStatus=JediTaskSpec.statusForJobGenerator() + ["pending"]``, which ``if oldStatus is not None`` lets through.
    Its truth and what it equals raise the ``TypeError`` :func:`~bamboo.codemap.pathcond.decided` reads as
    undecided."""

    def __bool__(self) -> bool:
        raise TypeError("what a built value holds is not read")

    def __eq__(self, other: object) -> bool:
        if other is None:
            return False
        raise TypeError("what a built value holds is not read")

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    __hash__ = None  # type: ignore[assignment]


#: The expressions that make a new value whenever they run: none of them is ``None``.
_BUILDS = (ast.BinOp, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.JoinedStr, ast.Compare, ast.Lambda)


def _carried_at(
    call: ast.Call, flush: Flush, ways: tuple[tuple[ast.stmt, tuple[ast.stmt, ...]], ...]
) -> Optional[list[list[str]]]:
    """Whether *call* runs the text of a guard written on *ways* (:attr:`Flush.guards`): ``None`` where what the call
    hands rules out every way; ``[]`` where it runs one whatever else holds; else, for each way it may run, the
    tests left open, as the caller spells them (:func:`_open_at`).  A test the statement running the text is under
    too is none of the guard's: where it fails nothing is written, and every write the method makes carries the
    guard -- ``updateTask_JEDI`` returns at ``if criteria == {}`` before anything.

    ``updateJob`` adds ``(jobStatus=:oldJobStatus1 OR jobStatus=:oldJobStatus2)`` under ``if inJobsDefined:``, and
    ``updateJobs`` hands it its own ``inJobsDefined``: the guard holds where that does.  Read as "the call hands the
    parameter something", it held on every write ``updateJobs`` makes, its ``jobsActive4`` ones too.  What a call
    hands is read as a route's is (:func:`calls.bind`, the default where it hands nothing; a constant, a list
    display), with a value an expression makes not ``None`` (:class:`_Built`), and the tests by the evaluator a
    route's are (:func:`pathcond.ruled_out_by`).
    """
    method = flush.method
    if method is None:
        return []
    # Read as a method's, past its ``self``: every flush is a method, called on its object.
    held = getattr(method, "parent", None)
    handed = calls_mod.bind(
        call, calls_mod.Target(flush.owner.partition("::")[0], method, held if isinstance(held, ast.ClassDef) else None)
    )
    values: dict[str, object] = {}
    for name in flush.flags:
        given = handed.get(name)
        if isinstance(given, ast.Constant):
            values[name] = given.value
        elif (shown := calls_mod._displayed(given)) is not None:
            values[name] = shown
        elif isinstance(given, _BUILDS):
            values[name] = _Built()
    left: list[list[str]] = []
    for execute, way in ways:
        if any(pathcond.ruled_out_by(node, method, values) for node in (execute, *way)):
            continue
        runs = {(id(test), keeps) for test, keeps in pathcond._tests_on(execute, method)}
        tests = list(
            dict.fromkeys(one for node in way for one in _open_at(node, method, values, handed, flush.flags, runs))
        )
        if not tests:
            return []
        if tests not in left:
            left.append(tests)
    return left or None


def _open_at(
    node: ast.stmt,
    method: ast.AST,
    values: dict[str, object],
    handed: dict[str, Optional[ast.expr]],
    flags: frozenset[str],
    runs: set[tuple[int, bool]],
) -> list[str]:
    """The tests of *method* deciding whether *node* runs that *values* leave open, each as the caller spells it --
    every name in it a parameter the method never binds again, the expression the call hands put in its place
    (``not (...)`` where *node* runs when it fails, as :func:`pathcond.path_condition` spells an ``else``).  One of
    *runs* (``(id(test), the value it runs on)`` of the statement running the text) is left out, and so is a test
    reading any other name: the method's own state is not the caller's to say, and such a test was never read at
    the call."""
    said: list[str] = []
    for test, keeps in pathcond._tests_on(node, method):
        if (id(test), keeps) in runs or pathcond.decided(test, values) is not pathcond.UNDECIDED:
            continue
        names = {one.id for one in walk(test) if isinstance(one, ast.Name)}
        if not names or not names <= flags or any(handed.get(name) is None for name in names):
            continue
        spelled = ast.unparse(_handed_in(test, handed))
        said.append(spelled if keeps else f"not ({spelled})")
    return said


def _handed_in(test: ast.expr, handed: dict[str, Optional[ast.expr]]) -> ast.expr:
    """A fresh copy of *test* with each name *handed* gives an expression for replaced by that expression."""

    class Handed(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name) -> ast.expr:
            given = handed.get(node.id)
            return ast.parse(ast.unparse(given), mode="eval").body if given is not None else node

    copied = Handed().visit(ast.parse(ast.unparse(test), mode="eval").body)
    assert isinstance(copied, ast.expr)
    return copied


def _changed_attributes(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    attributor: SpecAttributor,
    spec_classes: frozenset[str],
) -> dict[str, set[str]]:
    """``{spec class: attributes assigned on it}`` inside *func*."""
    changed: dict[str, set[str]] = {}
    for node in walk(func):
        for target in targets_of(node):
            if not isinstance(target, ast.Attribute):
                continue
            spec = attributor.class_of(target.value, func, owner)
            if spec in spec_classes:
                changed.setdefault(spec, set()).add(target.attr)
    return changed


def attach(
    junctions: list[JunctionNode],
    modules: list[SourceModule],
    attributor: SpecAttributor,
    row_keys: Optional[list[RowKeySource]] = None,
    key_froms: Optional[list[KeyFrom]] = None,
) -> int:
    """Give each caller's branches the row its flush needed.  Returns how many.

    *row_keys*, where given, gets one :class:`RowKeySource` per guarded flush:
    the row a flush writes is the one its call names -- the spec it is handed,
    or a value beside it the method takes the key from -- so where that came
    from -- a parameter, a field, or this function's own query -- is who named
    the row.  ``TaskBuffer.updateJobs`` flushes each of the ``jobs`` its caller
    passed, and its guard requires ``defined`` of rows it never selected.
    *key_froms*, where given, gets the :class:`KeyFrom` s of every flush call
    (:func:`_call_key_froms`), which the RowKeySource is read from, and must
    already hold the flush methods' own (:func:`sqlwrite.extract`).

    Applied to every branch of a matching junction rather than to the writes
    that provably reach the flush call: a method that changes a spec and then
    flushes it flushes what it changed, and pairing each assignment with the
    call that dominates it would be a dominance analysis for a distinction the
    corpus does not appear to make.  Stated because it over-reads: a function
    that flushes on one path and not another has the caveat on both.
    """
    flushes = flush_methods(modules, attributor)
    if not flushes:
        return 0
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)

    # The calls' records first, every function's: a call is read in the function it is made in, and the annotation
    # below walks a function's nested ones too.
    owned: dict[tuple[str, int], list[KeyFrom]] = {}
    for record in key_froms or ():
        owned.setdefault((record.owner, record.statement), []).append(record)
    called: dict[int, list[KeyFrom]] = {}
    for module in modules:
        for func, owner in functions_with_owner(module.tree) if key_froms is not None else ():
            for call in sqlwrite._own_calls(func):
                flush = flushes.get(call.func.attr) if isinstance(call.func, ast.Attribute) else None
                if flush is not None:
                    called[id(call)] = _call_key_froms(call, func, owner, module.rel_path, flush, owned, attributor)
                    key_froms.extend(called[id(call)])  # type: ignore[union-attr]
    # Each call's records of the whole writes of what it hands, in the function it lands at (P57R (A)).
    if key_froms is not None:
        key_froms.extend(handed_whole_key_froms(modules, attributor, key_froms))

    # A guard's binds as the SQL slice settles its own (values.bind_settler), read at each call.
    settle = values.bind_settler(sql._CALLS)
    annotated = 0
    for module in modules:
        for func, owner in functions_with_owner(module.tree):
            here = by_owner.get(f"{module.rel_path}::{calls_mod.def_name(func)}")
            if not here:
                continue
            # The flush method's own arms first: what it assigns and flushes itself is guarded as a caller's is.
            own = next((one for one in flushes.values() if one.method is func), None)
            if own is not None:
                annotated += _own_arms(own, func, owner, here, attributor)
            uses = []
            for node in walk(func):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                flush = flushes.get(node.func.attr)
                if flush is None:
                    continue
                changed = _changed_attributes(func, owner, attributor, flush.spec_classes)
                for spec, attributes in changed.items():
                    written = attributes - flush.excluded
                    applied: list[tuple[str, str, str]] = []
                    # Each with the tests left open on each way the call may run it (:func:`_carried_at`).
                    conditional: list[tuple[str, str, str, list[list[str]]]] = []
                    for (one, column), (term, ways) in sorted(flush.guards.items()):
                        if one != spec or column not in written:
                            continue
                        left = _carried_at(node, flush, ways)
                        if left is None:
                            continue
                        settled = _guard_at(node, func, flush, (spec, column), term, settle)
                        if left:
                            conditional.append((column, term, settled, left))
                        else:
                            applied.append((column, term, settled))
                    uses.append((node, flush, spec, written, applied, conditional))
            # A guard settled at a call is said where every guarded flush call of the function settles the column
            # alike, and on the branches that call writes: the calls are alternatives, and a branch's guards a
            # conjunction.  TaskRefiner.runImpl hands registerTaskInOneShot_JEDI a status tested to be registered or
            # staged, and updateTask_JEDI the status it read (`[taskStatus]`), and either guard on every branch
            # would drop the other call's arms; read as the method has it, the bind drops none.
            at_calls: dict[str, set[str]] = {}
            for _node, _flush, _spec, _written, applied, conditional in uses:
                for column, _term, settled in [*applied, *((c, t, s) for c, t, s, _left in conditional)]:
                    at_calls.setdefault(column, set()).add(settled)
            for node, flush, spec, written, applied, conditional in uses:
                guards = sorted(term for _column, term, _settled in applied)
                if not guards and not conditional and not flush.rows_emits:
                    continue
                if row_keys is not None and (guards or conditional):
                    row_keys.append(
                        _row_key_source(
                            node,
                            func,
                            spec,
                            [column for column, _t, _s in applied] + [column for column, *_rest in conditional],
                            module,
                            called.get(id(node), []),
                        )
                    )
                alike = {
                    column: settled
                    for column, term, settled in [*applied, *((c, t, s) for c, t, s, _left in conditional)]
                    if settled != term and at_calls.get(column) == {settled}
                }
                # Where a guard holds only when the call's arguments do, the write carries it under the tests the call
                # is made under too, as a statement's is under its execute's (ConditionalGuard.when).
                around = path_condition(node) if conditional else []
                reached = _reached_lines(node, func, owner, spec, written, attributor) if alike else set()
                for junction in here:
                    if junction.subject not in {
                        SubjectNode.make_name(spec, attribute) for attribute in written
                    }:
                        continue
                    attribute = junction.subject.rpartition(".")[2]
                    for branch in junction.branches:
                        mine = any(
                            (attribute, line) in reached
                            for line in (branch.line, *branch.other_lines)
                            if line is not None
                        )
                        said = sorted(
                            alike[column] if mine and column in alike else term for column, term, _settled in applied
                        )
                        missing = [g for g in said if g not in branch.row_precondition]
                        if missing:
                            branch.row_precondition = sorted(
                                branch.row_precondition + missing
                            )
                        told = [
                            ConditionalGuard(
                                term=alike[column] if mine and column in alike else term,
                                when=[test for test in [*around, *tests] if test not in branch.path_condition],
                            )
                            for column, term, _settled, left in conditional
                            for tests in left
                        ]
                        told = [
                            guard
                            for guard in told
                            if guard.term not in branch.row_precondition and guard not in branch.row_precondition_when
                        ]
                        if told:
                            branch.row_precondition_when = sorted(
                                [*branch.row_precondition_when, *told], key=lambda guard: (guard.term, guard.when)
                            )
                        if missing or told:
                            annotated += 1
                        # The line saying whether the row actually moved is
                        # written by the flush, in the flush's own log, and
                        # the code that chose the value never sees it.
                        for line in flush.rows_emits:
                            if any(e.template == line.template for e in branch.emits):
                                continue
                            branch.emits.append(line)
            # An arm whose every flush call writes the row only where the column holds its value already.
            reached_at: dict[tuple[int, str], set[tuple[str, int]]] = {}
            for junction in here:
                for branch in junction.branches:
                    unchanged = _unchanged(
                        junction, branch, func, owner, uses, attributor, reached_at
                    )
                    if unchanged is not None:
                        branch.unchanged = unchanged
    return annotated


def _own_arms(
    flush: Flush,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    here: list[JunctionNode],
    attributor: SpecAttributor,
) -> int:
    """Give a flush method's own arms the guards of the statement flushing what they assign, as a caller's arms are
    given them.  keepJob sets ``job.jobStatus = "waiting"`` (171) and flushes it by ``UPDATE jobsDefined4 SET
    {job.bindUpdateChangesExpression()} WHERE PandaID=:PandaID AND (jobStatus=:oldJobStatus1 OR
    jobStatus=:oldJobStatus2)`` (189): the arm writes the row only where it holds 'assigned' or 'defined'.  An
    assignment counts where the statement's ``SET`` takes it (:func:`sqlwrite._fields_at` from the flush call making
    the clause, :attr:`Flush.made_at`); a guard whose text is written under a test the statement is not run under,
    and the arm is not either, holds when that test does (:attr:`Branch.row_precondition_when`).  An arm whose
    assignment also reaches another write of the object -- ``updateWorkers`` inserts a worker it has not found and
    flushes one it has -- gets none: on that way nothing was asked of the row.  Returns the branches given any."""
    statements: dict[int, ast.stmt] = {}
    for node in walk(func):
        if isinstance(node, ast.stmt) and node is not func:
            statements.setdefault(node.lineno, node)
    flushing = {id(call) for _one, call, _calls in flush.made_at}
    others = [
        (run.call, obj, made)
        for run in sql.executions(func)
        if id(run.call) not in flushing
        for obj, made in sqlwrite._objects_of(run, func)
    ]
    annotated = 0
    for junction in here:
        spec, _, column = junction.subject.rpartition(".")
        held = flush.guards.get((spec, column))
        if held is None or column in flush.excluded:
            continue
        term, ways = held
        for branch in junction.branches:
            statement = statements.get(branch.line or 0)
            target = (
                next((one for one in targets_of(statement) if isinstance(one, ast.Attribute) and one.attr == column), None)
                if statement is not None
                else None
            )
            if target is None or attributor.class_of(target.value, func, owner) != spec:
                continue
            if any(
                statement in sqlwrite._fields_at(func, obj, column, [call, made], spec)
                for call, obj, made in others
                if attributor.class_of(obj, func, owner) == spec
            ):
                continue
            open_tests: list[list[str]] = []
            for execute, way in ways:
                # Read as a call handing the flushed object to the write: the execute, the object as the flush call
                # spells it -- the build's records place the object on the execute's line, not on the clause's.
                takes = any(
                    statement
                    in sqlwrite._fields_at(func, cast(ast.Attribute, made.func).value, column, [call], spec)
                    for one, call, calls in flush.made_at
                    if one == spec and site_of(call) is execute
                    for made in calls
                )
                if not takes:
                    continue
                running = set(path_condition(execute))
                open_tests.append(
                    [
                        test
                        for test in sqlwrite._tests_on_way(func, way) or []
                        if test not in running and test not in branch.path_condition
                    ]
                )
            if not open_tests:
                continue
            told = False
            if any(not tests for tests in open_tests):
                if term not in branch.row_precondition:
                    branch.row_precondition = sorted([*branch.row_precondition, term])
                    told = True
            elif term not in branch.row_precondition:
                for tests in open_tests:
                    guard = ConditionalGuard(term=term, when=tests)
                    if guard not in branch.row_precondition_when:
                        branch.row_precondition_when = sorted(
                            [*branch.row_precondition_when, guard], key=lambda one: (one.term, one.when)
                        )
                        told = True
            annotated += told
    return annotated


#: A run-time outcome that is one name: ``runtime(taskStatus)``.
_RUNTIME_NAME = re.compile(r"runtime\((\w+)\)")


def _unchanged(
    junction: JunctionNode,
    branch: Branch,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    uses: list,
    attributor: SpecAttributor,
    reached_at: dict[tuple[int, str], set[tuple[str, int]]],
) -> Optional[Unchanged]:
    """What shows *branch* leaves its column as the row held it (:attr:`~bamboo.codemap.models.Branch.unchanged`),
    or ``None``: its outcome is a name its function binds at one place (:func:`~bamboo.codemap.reaching.bound_once`),
    its assignment reaches a flush call (:func:`_reached_lines`), and every flush call it reaches hands that name to the
    precondition on the column the call has on every way it runs the write -- not one left under the call's own tests
    -- (:func:`_hands`).  ``TaskRefiner.runImpl`` sets ``status = taskStatus``, the status it read off the row, and
    hands ``updateTask_JEDI`` ``oldStatus=[taskStatus]``: the row is written only where it holds that status.  Within
    one run of the binding the name holds one value; an assignment reaching a call through a later run of it is not
    told apart.  *uses* are :func:`attach`'s, the function's flush calls; *reached_at* keeps what each call reaches."""
    match = _RUNTIME_NAME.fullmatch(branch.outcome)
    if match is None or not bound_once(func, match.group(1)):
        return None
    name = match.group(1)
    spec, _, attribute = junction.subject.rpartition(".")
    lines = {line for line in (branch.line, *branch.other_lines) if line is not None}
    calls: set[int] = set()
    terms: set[str] = set()
    for node, flush, one, written, applied, _conditional in uses:
        if one != spec or attribute not in written:
            continue
        key = (id(node), one)
        if key not in reached_at:
            reached_at[key] = _reached_lines(
                node, func, owner, one, written, attributor
            )
        if not any((attribute, line) in reached_at[key] for line in lines):
            continue
        term = next(
            (term for column, term, _settled in applied if column == attribute), None
        )
        if term is None or not _hands(node, flush, (spec, attribute), name):
            return None
        calls.add(node.lineno)
        terms.add(term)
    return (
        Unchanged(name=name, calls=sorted(calls), terms=sorted(terms))
        if calls
        else None
    )


def _hands(call: ast.Call, flush: Flush, key: tuple[str, str], name: str) -> bool:
    """Whether *call* hands *name* to every bind of the flush's precondition on *key*: as the bind itself where the
    precondition tests one value (``status=:preStatus``), as the one element of a list written into the call where it
    tests a list (``status IN (:old___in)``, handed ``oldStatus=[taskStatus]``).  A bind is a part of a parameter, read
    as the same part of what the call hands it (:func:`_rerooted`)."""
    held = flush.guard_binds.get(key)
    if held is None:
        return False
    raw, _method, binds = held
    listed = sql.tests_list(raw)
    names = sql.precondition_binds(raw)
    if listed is None or not names:
        return False
    for bind in (one for bind_name in names for one in binds.get(bind_name) or [None]):
        root = sqlwrite._root(bind.value) if bind is not None else None
        if root is None or root.id not in flush.parameters[1:]:
            return False
        handed = _argument(call, root.id, flush.parameters)
        moved = _rerooted(bind.value, root.id, handed) if handed is not None else None
        if listed and isinstance(moved, (ast.List, ast.Tuple)) and len(moved.elts) == 1:
            moved = moved.elts[0]
        if not (isinstance(moved, ast.Name) and moved.id == name):
            return False
    return True


def _reached_lines(
    call: ast.Call,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    spec: str,
    attributes: set[str],
    attributor: SpecAttributor,
) -> set[tuple[str, int]]:
    """``(attribute, line)`` of each assignment on a spec *call* is handed that reaches it -- what the call's
    records write (:func:`_call_key_froms`, :func:`sqlwrite._fields_at`), read here because those are filled after
    the reach record."""
    found: set[tuple[str, int]] = set()
    for obj in (
        argument
        for argument in (*call.args, *(keyword.value for keyword in call.keywords))
        if not isinstance(argument, ast.Starred) and attributor.class_of(argument, func, owner) == spec
    ):
        for attribute in attributes:
            found |= {(attribute, node.lineno) for node in sqlwrite._fields_at(func, obj, attribute, [call], spec)}
    return found


def _guard_at(
    call: ast.Call,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    flush: Flush,
    key: tuple[str, str],
    term: str,
    settle,
) -> str:
    """A flush's guard as *call* has it: one the method settles itself as it is, else its binds filled by the call --
    each a parameter's part read as the same part of the call's argument (:func:`_rerooted`), settled in the caller
    (*settle*, and a test above the call saying what a name equals: :func:`sql.tested_values`); the method's own value
    as the method settles it.  ``JobGenerator.runImpl`` hands ``updateTask_JEDI`` ``oldStatus=JediTaskSpec.
    statusForJobGenerator() + ["pending"]``: its guard is that list, not the bind -- and another caller's list is not
    its.  One bind not settled leaves the guard as the method has it (``TaskRefiner.runImpl``'s ``[taskStatus]``, the
    status it read off the row: a compare-and-set)."""
    held = flush.guard_binds.get(key)
    if held is None:
        return term
    raw, method, binds = held
    at = site_of(call)
    plain = values.resolver(sql._CALLS)

    def held_by(key: str) -> Optional[set[str]]:
        found: set[str] = set()
        for bind in binds.get(key, ()):
            root = sqlwrite._root(bind.value)
            handed = (
                _argument(call, root.id, flush.parameters)
                if root is not None and root.id in flush.parameters[1:]
                else None
            )
            if handed is not None:
                moved = _rerooted(bind.value, root.id, handed)  # type: ignore[union-attr]
                got = (settle(moved, func) or sql.tested_values(moved, at, func)) if moved is not None else []
            else:
                got = plain(bind.value, method)
            if not got:
                return None
            found.update(got)
        return found or None

    settled, done = sql.settled_term(raw, held_by)
    return settled if done else term


def _argument(call: ast.Call, parameter: str, parameters: tuple[str, ...]) -> Optional[ast.expr]:
    """What this call passes *parameter* by position or by keyword, or ``None``."""
    for keyword in call.keywords:
        if keyword.arg == parameter:
            return keyword.value
    if parameter in parameters:
        index = parameters.index(parameter) - (1 if parameters and parameters[0] == "self" else 0)
        if 0 <= index < len(call.args) and not isinstance(call.args[index], ast.Starred):
            return call.args[index]
    return None


def _rerooted(value: ast.expr, parameter: str, argument: ast.expr) -> Optional[ast.expr]:
    """*value*, a part of the method's *parameter* (``job.PandaID``), as the caller holds it: the same part of the
    *argument* the call hands it (``jobSpec.PandaID``) -- the argument's elements, where the part is the whole of a
    list written into the call (``oldStatus=["assigning"]``, opened into an ``IN`` list) -- or ``None`` where
    *value* is no part of *parameter*."""
    steps: list[ast.Attribute | ast.Subscript] = []
    node: ast.expr = value
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        steps.append(node)
        node = node.value
    if not (isinstance(node, ast.Name) and node.id == parameter):
        return None
    built: ast.expr = argument
    for step in reversed(steps):
        if isinstance(step, ast.Attribute):
            built = ast.copy_location(ast.Attribute(value=built, attr=step.attr, ctx=ast.Load()), argument)
        else:
            built = ast.copy_location(ast.Subscript(value=built, slice=step.slice, ctx=ast.Load()), argument)
        built.parent = getattr(argument, "parent", None)  # type: ignore[union-attr]
    return built


def _call_key_froms(
    call: ast.Call,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    rel_path: str,
    flush: Flush,
    owned: dict[tuple[str, int], list[KeyFrom]],
    attributor: SpecAttributor,
) -> list[KeyFrom]:
    """The :class:`KeyFrom` s of a flush call, one per term naming the row it writes for each spec it is handed: the
    method's own records of the statement it flushes the spec's class into (*owned*), each bind of a parameter's
    part read as the same part of the call's argument for it (:func:`_rerooted`), on a column the caller does not
    write (a term on one is its compare-and-set) and where the call appends the term; and, where the method's
    ``WHERE`` is made of a dict parameter's items, one per key of the dict the call hands it.  A term the method
    fills only with values of its own -- its rows, its ``self`` -- is :data:`KEY_IN_CALLEE`.  Its object is the spec,
    and what it writes is read after the reach record: the caller's assignments on the spec that reach the call.  Each
    says the method and its statements it was read from (*flushed_in*, *flushed_lines*), and compares each element
    of its bind's value where the method's own term does and the call hands no list literal split into its elements
    (*each_element*)."""
    caller = f"{rel_path}::{calls_mod.def_name(func)}"
    found: dict[tuple[str, str, str], KeyFrom] = {}

    def put(table: str, term: str, spelled: str, spec: str, binds: list, unread: str, line: int, each: bool) -> None:
        record = found.get((table, term, spelled))
        if record is None:
            record = found[(table, term, spelled)] = KeyFrom(
                owner=caller,
                file=rel_path,
                statement=call.lineno,
                table=table,
                term=term,
                object=spelled,
                # A flush writes what changed (``bindUpdateChangesExpression``), less what the method resets.
                takes=TAKES_CHANGED,
                drops=sorted(flush.excluded),
                flushed_in=flush.owner,
                each_element=each,
            )
            record._binds = (func, rel_path, [])
            record._object = (spelled, spec, [call], flush.excluded)
            record._runs = (func, [call])
        held = cast(tuple, record._binds)  # set above, where the record was made
        held[2].extend(binds)
        record.unread = "" if held[2] else unread
        record.each_element = record.each_element and each
        record.flushed_lines = sorted({*record.flushed_lines, line})

    at = cast(ast.stmt, site_of(call))  # a call in a function sits in a statement
    for spec in sorted(flush.spec_classes):
        statements = sorted((line, table) for one, line, table in flush.flushed if one == spec)
        for obj in (
            argument
            for argument in (*call.args, *(keyword.value for keyword in call.keywords))
            if not isinstance(argument, ast.Starred) and attributor.class_of(argument, func, owner) == spec
        ):
            spelled = ast.unparse(obj)
            assigned = {
                target.attr
                for node in own_nodes(func)
                for target in targets_of(node)
                if isinstance(target, ast.Attribute) and ast.unparse(target.value) == spelled
            }
            written = {
                attribute.lower()
                for attribute in assigned - flush.excluded
                if sqlwrite._fields_at(func, obj, attribute, [call], spec)
            }
            given = _argument(call, flush.criteria, flush.parameters) if flush.criteria else None
            for first, table in statements[:1] if given is not None else ():
                if not isinstance(given, ast.Dict):
                    put(
                        table,
                        f"{flush.criteria}={ast.unparse(cast(ast.expr, given))}",  # the loop runs with one given
                        spelled,
                        spec,
                        [sql.Bind(cast(ast.expr, given), at)],
                        "",
                        first,
                        False,
                    )
                    continue
                for key, value in zip(given.keys, given.values, strict=True):
                    named = key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else None
                    if named is not None and named.lower() not in written:
                        put(
                            table,
                            f'{named}={flush.criteria}["{named}"]',
                            spelled,
                            spec,
                            [sql.Bind(value, at)],
                            "",
                            first,
                            False,
                        )
            for line, table in statements:
                for record in owned.get((flush.owner, line), ()):
                    if record._insert is not None or record.table.lower() != table.lower():
                        continue
                    column = re.match(r"\s*(\w+)", record.term)
                    if column is None or column.group(1).lower() in written:
                        continue
                    ways = next(
                        (
                            ways
                            for (one, name), (_term, ways) in flush.guards.items()
                            if one == spec and name.lower() == column.group(1).lower()
                        ),
                        None,
                    )
                    if ways is not None and _carried_at(call, flush, ways) is None:
                        continue
                    binds: list[sql.Bind] = []
                    own, split = False, False
                    for bind in (record._binds or (None, None, []))[2]:
                        root = sqlwrite._root(bind.value)
                        handed = (
                            _argument(call, root.id, flush.parameters)
                            if root is not None and root.id in flush.parameters[1:]
                            else None
                        )
                        moved = (
                            _rerooted(bind.value, root.id, handed)  # type: ignore[union-attr]
                            if handed is not None
                            else None
                        )
                        if moved is None:
                            own = True
                            continue
                        values = moved.elts if isinstance(moved, (ast.List, ast.Tuple, ast.Set)) else [moved]
                        split = split or isinstance(moved, (ast.List, ast.Tuple, ast.Set))
                        binds.extend(sql.Bind(one, at) for one in values if not isinstance(one, ast.Starred))
                    unread = KEY_IN_CALLEE if own else record.unread or KEY_NO_BIND
                    put(record.table, record.term, spelled, spec, binds, unread, line, record.each_element and not split)
    return list(found.values())


#: How many calls up a callee's whole write of the object it is handed is named: a function handing its parameter on
#: is read as the writer is, a round later.
HANDED_DEPTH = 3


def handed_whole_key_froms(
    modules: list[SourceModule], attributor: SpecAttributor, key_froms: list[KeyFrom]
) -> list[KeyFrom]:
    """The :class:`KeyFrom` s a call gets of a callee's writes of the whole object it is handed.

    ``activateJobs`` hands each job to ``activateJob``, whose ``INSERT`` into ``jobsActive4`` takes
    ``job.valuesMap()``: the call's flush records name only the method's changed flush, and ``TaskBuffer.updateJobs``
    handing a job to ``archiveJob`` (whose ``INSERT`` into ``jobsArchived4`` takes it whole) had no record at all.
    Each call placed at a function (:meth:`Calls.callees`) gets, of each record of that function whose object is one
    of its parameters as the record spells it and that takes the object whole (``all`` / ``either``), one record as a
    flush call's (:func:`_call_key_froms`): the callee's table, term, takes and drops; the object the argument as the
    call spells it, of the record's class; each bind of a part of a parameter read as the same part of what the call
    hands it (:func:`_rerooted`), a bind of anything else :data:`KEY_IN_CALLEE`; *flushed_in* / *flushed_lines* the
    function and lines the statement is in.  None where the call's constants rule out every place the callee runs
    the statement from (:func:`pathcond.ruled_out_by` over its flag parameters).  A record made so is no
    ``INSERT``'s at the call: *new_row* stays the callee's.  One whose object is the caller's own parameter is read
    again at the caller's callers, :data:`HANDED_DEPTH` rounds.  Left for later: a write of an element of a list
    parameter (``registerTaskInOneShot_JEDI``'s file loop), where the call hands the list."""
    calls = sql._CALLS
    if calls is None:
        return []
    functions: dict[int, tuple[ast.FunctionDef | ast.AsyncFunctionDef, Optional[str], str, str]] = {}
    for module in modules:
        for func, owner in functions_with_owner(module.tree):
            functions[id(func)] = (func, owner, module.rel_path, f"{module.rel_path}::{calls_mod.def_name(func)}")
    existing = {
        (record.owner, record.statement, record.table.lower(), record.term, record.object): record
        for record in key_froms
        if record.flushed_in
    }
    fresh: dict[str, list[KeyFrom]] = {}
    for record in key_froms:
        if _whole_of_a_parameter(record):
            fresh.setdefault(record.owner, []).append(record)
    made: list[KeyFrom] = []
    for _round in range(HANDED_DEPTH):
        added: dict[str, list[KeyFrom]] = {}
        for func, owner, rel_path, name in functions.values():
            for call in sqlwrite._own_calls(func):
                try:
                    where = calls.callees(rel_path, func, call)
                except Exception:  # noqa: BLE001 -- a call not placed hands nothing on
                    continue
                if where is None or where.forwarded or where.built:
                    continue
                for target in where.targets:
                    callee = functions.get(id(target.func))
                    records = fresh.get(callee[3], []) if callee is not None else []
                    if callee is None or not records:
                        continue
                    handed = calls_mod.bind(call, target, on_class=where.on_class)
                    at = cast(ast.stmt, site_of(call))
                    for record in records:
                        one = _handed_whole(call, at, func, owner, rel_path, name, callee, handed, record, attributor)
                        if one is None:
                            continue
                        key = (name, call.lineno, one.table.lower(), one.term, one.object)
                        before = existing.get(key)
                        if before is not None:
                            # Already said at this call (a flush's changed record, or a record of another statement):
                            # one record, taking what each takes.
                            if before.takes != one.takes:
                                before.takes = TAKES_EITHER
                            before.flushed_lines = sorted({*before.flushed_lines, *one.flushed_lines})
                            continue
                        existing[key] = one
                        made.append(one)
                        if _whole_of_a_parameter(one):
                            added.setdefault(name, []).append(one)
        if not added:
            break
        fresh = added
    return made


def _whole_of_a_parameter(record: KeyFrom) -> bool:
    """Whether *record* is a write taking the whole of one of its function's parameters, as the record spells it."""
    if record.reads or record.takes not in (TAKES_ALL, TAKES_EITHER) or record._object is None or not record._runs:
        return False
    func = record._runs[0]
    args = func.args
    return record.object in {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)} - {"self", "cls"}


def _handed_whole(
    call: ast.Call,
    at: ast.stmt,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: Optional[str],
    rel_path: str,
    name: str,
    callee: tuple[ast.FunctionDef | ast.AsyncFunctionDef, Optional[str], str, str],
    handed: dict[str, Optional[ast.expr]],
    record: KeyFrom,
    attributor: SpecAttributor,
) -> Optional[KeyFrom]:
    """The record *call* gets of the callee's *record* (:func:`handed_whole_key_froms`), or ``None``."""
    argument = handed.get(record.object)
    spec = cast(tuple, record._object)[1]
    if argument is None or isinstance(argument, ast.Starred) or not spec:
        return None
    if attributor.class_of(argument, func, owner) != spec:
        return None
    callee_func, places = cast(tuple, record._runs)
    constants: dict[str, object] = {
        flag: given.value
        for flag in sqlwrite._flag_parameters(callee_func)
        if isinstance(given := handed.get(flag), ast.Constant)
    }
    if constants and places:
        sites = [site_of(place) or place for place in places]
        if all(pathcond.ruled_out_by(site, callee_func, constants) for site in sites):
            return None
    binds: list[sql.Bind] = []
    own, split = False, False
    parameters = set(handed)
    for bind in (record._binds or (None, None, []))[2]:
        root = sqlwrite._root(bind.value)
        given = handed.get(root.id) if root is not None and root.id in parameters else None
        moved = _rerooted(bind.value, root.id, given) if root is not None and given is not None else None
        if moved is None:
            own = True
            continue
        values = moved.elts if isinstance(moved, (ast.List, ast.Tuple, ast.Set)) else [moved]
        split = split or isinstance(moved, (ast.List, ast.Tuple, ast.Set))
        binds.extend(sql.Bind(value, at) for value in values if not isinstance(value, ast.Starred))
    spelled = ast.unparse(argument)
    made = KeyFrom(
        owner=name,
        file=rel_path,
        statement=call.lineno,
        table=record.table,
        term=record.term,
        object=spelled,
        takes=record.takes,
        drops=list(record.drops),
        flushed_in=record.flushed_in or callee[3],
        flushed_lines=list(record.flushed_lines) or [record.statement],
        each_element=record.each_element and not split,
    )
    made._binds = (func, rel_path, binds)
    made._object = (spelled, spec, [call], frozenset(record.drops))
    made._runs = (func, [call])
    # Nothing of what the call hands fills the key: the callee fills it (a sequence's, a bind of its own), unless the
    # callee's own record says why it is not read.
    made.unread = "" if binds else (KEY_IN_CALLEE if own or not record.unread else record.unread)
    return made


def _row_key_source(
    call: ast.Call,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    spec: str,
    columns: list[str],
    module: SourceModule,
    records: list[KeyFrom],
) -> RowKeySource:
    """A guarded flush's row keys, the terms of its call's records for *spec* (:func:`_call_key_froms`); whether the
    caller handed it them is read after the reach record (:func:`sqlwrite.attach_key_sources`), from the same
    values: ``updateTask_JEDI`` names its row by the criteria it is handed, not by the spec beside them."""
    mine = [record for record in records if record._object is not None and record._object[1] == spec]
    source = RowKeySource(
        owner=f"{module.rel_path}::{calls_mod.def_name(func)}",
        file=module.rel_path,
        statement=call.lineno,
        columns=sorted(columns),
        keys=[record.term for record in mine],
    )
    # The key's value itself, as the records hold it: a field of the spec handed in (``jobSpec.PandaID``), a value of
    # the criteria (``taskSpec.jediTaskID``).
    # every record of mine has its binds (put)
    source._filled = (
        cast(tuple, mine[0]._binds)[0] if mine else func,
        module.rel_path,
        [(bind.value, call, frozenset()) for record in mine for bind in cast(tuple, record._binds)[2]],
    )
    return source
