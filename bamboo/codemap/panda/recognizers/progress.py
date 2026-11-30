"""Progress recognizer -- where the code settles a subject's value.

This slice produces the junctions the reasoning actually walks backwards from.

**Every write is recorded; only the outcome may be unresolved.**  The simplest
form, ``spec.status = "tobroken"``, states its outcome outright, and for a long
time it was the only form this slice read.  That was a modelling error rather
than a staged rollout: it left the map with two states for an attribute write,
literal or invisible, when the model has a third that the SQL slice was already
using -- the writer is known and the value is only settled at run time.  So a
right-hand side this slice cannot resolve produces a tier-2 branch reading
``runtime(<expression>)``, never an absence.

The distinction matters because pruning is *elimination*.  A candidate set with
a writer missing does not yield "unknown", it yields a confident wrong answer,
and the writers that were missing included the ones that carry a task out of
``pending`` -- ``taskSpec.status = taskSpec.oldStatus`` -- which is the very
edge the flagship symptom's backward walk needs.

Two further decisions worth stating.

**Which spec class a write belongs to is decided per write site, and the basis
is recorded.**  ``taskSpec.status = ...`` names an attribute eight classes
declare, so the class has to come from somewhere else; that resolution lives in
``bamboo.codemap.panda.attribution`` because selection needs the same answer.
A write whose class cannot be settled is still emitted, under the placeholder
subject: the writer is known even when the subject is not, and that is enough
for the steps that read observed values.

**A path condition records what decides, not merely that something decided.**
An ``else`` contributes the negation of its ``if``, and a condition written as
a bare local name carries the expression that produced it -- otherwise a
branch guarded by ``if not allowed:`` reads as "some condition held", which
cannot be checked against anything.
"""

from __future__ import annotations

import ast
import re
from typing import Any, Callable, Iterator, NamedTuple, Optional, Sequence, cast

from bamboo.codemap import callfacts, evaluate, pathcond, values
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import def_name, def_named
from bamboo.codemap.models import (
    KEY_ROWS,
    Accumulation,
    Anchor,
    AtomRead,
    Branch,
    ConditionAtom,
    ConditionValue,
    CountPrint,
    CoverageStat,
    DiagnosticTemplate,
    EnumerationWrite,
    GuardFrom,
    HandedParameter,
    JunctionNode,
    PrintedCount,
    SourceModule,
    SubjectNode,
)
from bamboo.codemap.panda import rowcounts, sql
from bamboo.codemap.panda.attribution import (
    NOT_A_SPEC,
    UNRESOLVED_CLASS,
    SpecAttributor,
    class_bases,
)
from bamboo.codemap.panda.recognizers.alias import find_aliases, setters_of
from bamboo.codemap.panda.recognizers.selection import log_level
from bamboo.codemap.pathcond import (
    arm_condition,
    assigned_expressions,
    assigned_targets,
    attach_parents,
    binding_tests,
    enclosing_class,
    enclosing_function,
    entries,
    exclusive,
    field_replacements,
    functions_with_owner,
    parted,
    path_condition,
    reaching_values,
    targets_of,
)

SLICE_NAME = "progress"

# Vocabulary-declaring methods return a list or dict of literals and take only
# ``cls``/``self``; a returned collection of >= 2 strings is the shape.
_MIN_VOCABULARY_SIZE = 2


# --------------------------------------------------------------------------- #
# declared vocabularies
# --------------------------------------------------------------------------- #


def _literal_strings(node: ast.AST) -> list[str]:
    """Collect string literals from a list/tuple/set/dict literal expression."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [
            e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)
        ]
    if isinstance(node, ast.Dict):
        out: list[str] = []
        for key, value in zip(node.keys, node.values, strict=False):
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                out.append(key.value)
            out.extend(_literal_strings(value))
        return out
    if isinstance(node, ast.BinOp):
        # ``["done"] + cls.statusToRetry()`` -- only the literal half is
        # recoverable here, and that is enough: the other half is declared by
        # the method it calls, which is collected in its own right.
        return _literal_strings(node.left) + _literal_strings(node.right)
    return []


def _described_attribute(method: str, attributes: set[str]) -> Optional[str]:
    """Return the attribute a vocabulary method describes, from its name.

    ``statusToReassign`` and ``statusForJobGenerator`` both declare values for
    ``status`` and say so in the name.  Reading it is what keeps a vocabulary
    attached to the field it belongs to: held per class instead, ``status``\'s
    value set would be compared against every other attribute of that class,
    and a free-form field like ``JediDatasetSpec.attributes`` would be judged
    against statuses it was never meant to hold.
    """
    for end in range(len(method), 0, -1):
        candidate = method[:end]
        if candidate in attributes:
            return candidate
    return None


def declared_vocabularies(
    modules: list[SourceModule], declarations: dict[str, set[str]]
) -> dict[tuple[str, str], set[str]]:
    """Return ``{(spec_class, attribute): {declared value, ...}}``.

    The strongest oracle in the codebase: a method returning a literal list of
    statuses states the vocabulary outright, so extracted outcomes can be
    checked against it without touching production data.  Keyed by attribute
    rather than by class, because a class declares vocabularies for some of its
    fields and not others.
    """
    vocabularies: dict[tuple[str, str], set[str]] = {}
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            attributes = declarations.get(cls.name, set())
            if not attributes:
                continue
            for func in cls.body:
                if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                attribute = _described_attribute(func.name, attributes)
                if attribute is None:
                    continue
                for stmt in walk(func):
                    if not isinstance(stmt, ast.Return) or stmt.value is None:
                        continue
                    literals = _literal_strings(stmt.value)
                    if len(literals) >= _MIN_VOCABULARY_SIZE:
                        vocabularies.setdefault((cls.name, attribute), set()).update(literals)
    return vocabularies


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #


def _attribute_writes(
    tree: ast.Module,
) -> Iterator[tuple[ast.Attribute, ast.expr, ast.stmt]]:
    """Yield ``(target, right-hand side, node)`` for every write of ``x.attr``.

    ``x.attr = <value>``; ``x.attr`` among a tuple's or list's targets, with
    the value its place gets (:func:`assigned_targets`); and ``x.attr +=
    <value>``, with the right-hand side it adds.  ``jobSpec.minRamCount,
    jobSpec.minRamUnit = ...`` and ``self.splitRule += "," + token`` were no
    branch: the one is no target the slice took, the other a branch only where
    an ``=`` of the field in its function reached it.

    The whole target is yielded, not just its name: attributing the write needs
    the object expression, which is where the class comes from.  The right-hand
    side is yielded unresolved -- what can be made of it is :func:`_resolve`'s
    question, and it needs the enclosing function this does not have.
    """
    for node in walk(tree):
        if isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Attribute):
                yield node.target, node.value, node
            continue
        for target, value in assigned_targets(node):
            if isinstance(target, ast.Attribute) and value is not None:
                yield target, value, cast(ast.stmt, node)  # only a statement assigns


# --------------------------------------------------------------------------- #
# the tag a branch names for itself, and the setter that persists it
# --------------------------------------------------------------------------- #


class _Setter(NamedTuple):
    """A method that writes one declared column from one of its parameters."""

    spec_class: str
    attribute: str
    parameter: str
    position: int


def spec_setters(
    modules: list[SourceModule], declarations: dict[str, set[str]]
) -> dict[str, _Setter]:
    """Methods whose call site writes a declared column, by method name.

    ``taskSpec.setErrDiag(errMsg)`` is how ``errorDialog`` is written 127 times
    in the corpus, and the attribute slice never saw one of them: a call is not
    an assignment.  That field is where an investigation starts -- it is in the
    record, so reading it costs one API call and no log window -- so the index
    that says *who wrote this message* has to cover the call form.

    Narrow on purpose, and the corpus drew both edges.

    **One column and one parameter.**  ``Share.__init__`` writes twelve and
    ``convertFromJobFileSpec`` ten; matching a call's arguments to those needs
    positional binding for a reading that buys nothing, since neither assembles
    a message.

    **One defining class.**  ``setDdmBackEnd`` writes ``JediTaskSpec.splitRule``
    in one class and ``JobSpec.specialHandling`` in another, so the name alone
    cannot say which field the text landed in -- the same restriction the
    trigger slice and ``callers_of`` put on every name-based hop, for the same
    reason.
    """
    found: dict[str, Optional[_Setter]] = {}
    for module in modules:
        for func, owner in functions_with_owner(module.tree):
            if owner not in declarations:
                continue
            parameters = [argument.arg for argument in func.args.args[1:]]
            if not parameters:
                continue
            written: dict[str, set[str]] = {}
            for node in walk(func):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                    continue  # targets_of reads no other node
                targets = targets_of(node)
                if len(targets) != 1:
                    continue
                target = targets[0]
                if not (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and target.attr in declarations[owner]
                ):
                    continue
                assigned = cast(ast.expr, node.value)  # an assignment targets_of reads has a value
                flowing = {
                    name.id for name in walk(assigned) if isinstance(name, ast.Name)
                } & set(parameters)
                if flowing:
                    written.setdefault(target.attr, set()).update(flowing)
            if len(written) != 1:
                continue
            attribute, flowing = next(iter(written.items()))
            if len(flowing) != 1:
                continue
            parameter = next(iter(flowing))
            setter = _Setter(owner, attribute, parameter, parameters.index(parameter))
            if found.setdefault(func.name, setter) != setter:
                # Two classes, two fields, one name: nothing here can say which.
                found[func.name] = None
    return {name: setter for name, setter in found.items() if setter is not None}


def _recorded_argument(call: ast.Call, setters: dict[str, _Setter]) -> Optional[ast.expr]:
    """The message *call* records, whether it logs it or persists it.

    Both spellings sit in the block that writes, and they are the same text:
    ``tmpLog.info(errMsg)`` is what a grep can find and
    ``taskSpec.setErrDiag(errMsg)`` is what the record keeps.
    """
    if not isinstance(call.func, ast.Attribute):
        return None
    setter = setters.get(call.func.attr)
    if setter is not None:
        for keyword in call.keywords:
            if keyword.arg == setter.parameter:
                return keyword.value
        if len(call.args) > setter.position:
            return call.args[setter.position]
        return None
    if call.args and log_level(call.args[0]) is not None:
        return call.args[0]
    return None


def _recorded_in(
    statement: ast.stmt,
    setters: dict[str, _Setter],
    settling: Optional[str],
    func: Optional[ast.AST] = None,
) -> Iterator[Optional[ast.expr]]:
    """Every message *statement* records, by any of the three spellings.

    Logged, handed to a setter, or written straight into a message column --
    ``PostProcessorBase.doPreCheck`` uses the third, and it is the one task in
    the production sample whose record says why it was exhausted in the words
    of the code rather than of a retry refusal.

    The column being settled is excluded from the third.  ``taskSpec.status =
    "exhausted"`` is a string assigned to a declared field like any other, and
    reading it as this branch's message would make the value its own
    description -- a frame that matches any message with the word in it.

    So is what an ``if`` testing a statement's row count records (*func*
    given): ``failed to lock jediTaskID=...`` under ``if n_row != 1:`` says how
    the lock ``UPDATE`` ran, not what the block decided
    (:func:`count_prints`).
    """
    counted: set[int] = set()
    if func is not None:
        for node in walk(statement):
            if isinstance(node, ast.If) and id(node) not in counted and rowcounts.is_count_test(node, func):
                counted.update(id(one) for one in walk(node))
    for node in walk(statement):
        if id(node) in counted:
            continue
        if isinstance(node, ast.Call):
            yield _recorded_argument(node, setters)
        elif (
            isinstance(node, (ast.Assign, ast.AnnAssign))  # targets_of reads no other node
            and len(targets_of(node)) == 1
            and isinstance(first := targets_of(node)[0], ast.Attribute)
            and first.attr != settling
            and isinstance(node.value, (ast.Constant, ast.JoinedStr, ast.BinOp))
        ):
            yield node.value


def _one_hop(argument: ast.expr, assignments: dict[str, list[ast.expr]]) -> list[ast.expr]:
    """Every expression *argument* can be, following a local back one step.

    All of them, because the index this feeds asks which texts can land in a
    field.  The reading that asks which text belongs to *one* write needs the
    definitions that reach it instead -- see :func:`_reaching`.
    """
    if isinstance(argument, ast.Name):
        return assignments.get(argument.id, [])
    return [argument]


def _reaching(
    name: str, write: ast.stmt | ast.Call, func: ast.FunctionDef | ast.AsyncFunctionDef
) -> list[ast.expr]:
    """The definitions of *name* that reach *write*.

    Following every definition instead is what the corpus punished: the six
    arms of ``setScoutJobData_JEDI`` all build their message in a local called
    ``errMsg``, so taking the whole function's definitions gave every arm all
    eight tags -- a branch table that names six reasons and cannot tell them
    apart is worse than one that names none.

    A later assignment shadows an earlier one **unless the two are arms of the
    same decision**, and an augmented one appends rather than replaces.  That
    second clause is not a refinement: ``reason=low_efficiency`` is assigned in
    the ``else`` of an IO-intensity check whose ``if`` assigns an untagged
    message, and dropping one arm because the other is written later would be
    picking by source order between two things that can both hold.
    """
    definitions = sorted(
        (
            cast("ast.Assign | ast.AnnAssign | ast.AugAssign", node)  # what targets_of or the test below reads
            for node in walk(func)
            if any(isinstance(t, ast.Name) and t.id == name for t in targets_of(node))
            or (
                isinstance(node, ast.AugAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == name
            )
        ),
        key=lambda node: node.lineno,
    )
    current: list[ast.Assign | ast.AnnAssign | ast.AugAssign] = []
    for definition in definitions:
        if definition.lineno > write.lineno:
            break
        if isinstance(definition, ast.AugAssign):
            current.append(definition)
            continue
        conditions = path_condition(definition)
        if parted(definition, write, exits=False):
            # An arm the write's own conditions rule out never ran.  Without
            # this, ``retryTask_JEDI`` -- five refusals in one ``elif`` chain,
            # each assigning the same local -- gave its fifth branch all five
            # messages, since the arms are mutually exclusive with each other
            # and that is exactly what the clause below preserves.
            continue
        # Read as written: whether *definition* replaced what was held is not
        # a question of whether the two can meet (see ``pathcond.compatible``).
        current = [
            held for held in current if exclusive(path_condition(held), conditions)
        ] + [definition]
    return [cast(ast.expr, definition.value) for definition in current]  # an assignment targets_of reads has a value


def _block_containing(node: ast.AST) -> list[ast.stmt]:
    """The statement list *node* is a member of."""
    parent = getattr(node, "parent", None)
    if parent is None:
        return []
    for _field, value in ast.iter_fields(parent):
        if isinstance(value, list) and any(statement is node for statement in value):
            return value
    return []


def recorded_signature(
    node: ast.stmt | ast.Call,
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    setters: dict[str, _Setter],
    attribute: Optional[str] = None,
) -> tuple[list[str], list[str]]:
    """``(tags, messages)`` the block around *node* records about its decision.

    **The block, not the path condition.**  ``setScoutJobData_JEDI`` reaches
    ``exhausted`` from six arms, and they are not ``if``/``elif`` siblings --
    each is its own ``if taskSpec.status != "exhausted":`` -- so nothing in the
    conditions contradicts anything, ``exclusive`` separates none of them, and
    attaching by non-exclusivity puts all nine tags on all six branches.  The
    block that records the line names one reason.

    **One hop through the local**, because ``reason=low_efficiency`` is assigned
    in the ``else`` arm of an unrelated check and only the local reaches the
    block that writes.

    **Both halves, because production writes the untagged one.**  The tag is the
    contract and survives rewording, but of thirty tasks found in ``exhausted``
    with a message on the record, *none* carried a tag: they are the retry
    refusals and the goal check, which write prose.  So the frame comes back
    alongside, and matching it is how those thirty name an arm -- weaker
    evidence, and the only evidence there is.

    **Refused when the block writes this same attribute twice.**  Which write
    the message is about is then unanswerable.  Two writes to *different*
    attributes are not the same problem: the block ran, so both happened, and a
    message naming it names both.
    """
    block = _block_containing(node)
    if not block:
        return [], []
    if attribute is not None:
        settling = sum(
            1
            for statement in block
            if any(
                isinstance(target, ast.Attribute) and target.attr == attribute
                for target in targets_of(statement)
            )
        )
        if settling > 1:
            return [], []
    tags: set[str] = set()
    messages: list[str] = []
    for statement in block:
        for argument in _recorded_in(statement, setters, attribute, func):
            if argument is None:
                continue
            held = (
                _reaching(argument.id, node, func)
                if isinstance(argument, ast.Name)
                else [argument]
            )
            for expression in held:
                text = values.rendered_text(expression)
                if not text:
                    continue
                tags.update(values.decision_tags(text))
                if values.has_literal_text(text) and text not in messages:
                    messages.append(text)
    return sorted(tags), messages


def count_prints(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    call: ast.AST,
    setters: dict[str, _Setter],
) -> list[CountPrint]:
    """What *func* records under each ``if`` testing the row count of the run *call* makes
    (:func:`rowcounts.tests_of`), with what each says of the rows changed -- frames read as
    :func:`recorded_signature` reads a block's, each at the line recording it."""
    found: dict[tuple[int, str, str], CountPrint] = {}
    for node, body, other in rowcounts.tests_of(func, call):
        for rows, block in ((body, node.body), (other, node.orelse)):
            if rows is None:
                continue
            for statement in block:
                for argument in _recorded_in(statement, setters, None, func):
                    if argument is None:
                        continue
                    at = pathcond.site_of(argument)
                    if not isinstance(at, ast.stmt):
                        continue
                    held = _reaching(argument.id, at, func) if isinstance(argument, ast.Name) else [argument]
                    for expression in held:
                        text = values.rendered_text(expression)
                        if text and values.has_literal_text(text):
                            found.setdefault(
                                (at.lineno, text, rows), CountPrint(line=at.lineno, frame=text, rows=rows)
                            )
    return [found[key] for key in sorted(found)]


def printed_counts(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    call: ast.AST,
    setters: dict[str, _Setter],
) -> list[PrintedCount]:
    """What *func* records with the row count of the run *call* makes in a hole (:func:`rowcounts.count_of_run`),
    under a test of it or not -- ``nUp={nUp}`` --, frames read as :func:`count_prints` reads them, each at the line
    recording it, with the holes holding the count."""
    found: dict[tuple[int, str], PrintedCount] = {}
    for statement in func.body:
        for argument in _recorded_in(statement, setters, None):
            if argument is None:
                continue
            at = pathcond.site_of(argument)
            if not isinstance(at, ast.stmt):
                continue
            held = _reaching(argument.id, at, func) if isinstance(argument, ast.Name) else [argument]
            for expression in held:
                if not isinstance(expression, ast.JoinedStr):
                    continue
                parts = [part for part in expression.values if isinstance(part, ast.FormattedValue)]
                holes = [number for number, part in enumerate(parts) if rowcounts.count_of_run(part.value, func, call)]
                text = values.rendered_text(expression)
                if holes and text and values.has_literal_text(text):
                    found.setdefault((at.lineno, text), PrintedCount(line=at.lineno, frame=text, holes=holes))
    return [found[key] for key in sorted(found)]


def _persisted_templates(
    module: SourceModule,
    setters: dict[str, _Setter],
    map_id: str,
    derived_from: str,
) -> list[DiagnosticTemplate]:
    """Index rows for the text a setter call persists into a declared column.

    Anchored where the text is *assembled*, not where the setter is called:
    the index answers "this message was seen, who wrote it", and the frame is
    written in the block that decided, which is the place worth reading.  One
    row per piece for the same reason :func:`assigned_expressions` keeps them
    apart -- an ``errMsg +=`` under a condition may not have run.
    """
    found: list[DiagnosticTemplate] = []
    seen: set[tuple[str, str, int]] = set()
    for func, _owner in functions_with_owner(module.tree):
        assignments = assigned_expressions(func)
        for call in walk(func):
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)):
                continue
            setter = setters.get(call.func.attr)
            if setter is None:
                continue
            argument = _recorded_argument(call, setters)
            if argument is None:
                continue
            field = SubjectNode.make_name(setter.spec_class, setter.attribute)
            for expression in _one_hop(argument, assignments):
                template = values.diagnostic_template(expression)
                if template is None:
                    continue
                key = (template, field, expression.lineno)
                if key in seen:
                    continue
                seen.add(key)
                found.append(
                    DiagnosticTemplate(
                        map_id=map_id,
                        derived_from=derived_from,
                        template=template,
                        field=field,
                        form="alias",
                        anchor=Anchor(
                            package=module.package,
                            file=module.rel_path,
                            line_start=expression.lineno,
                            line_end=expression.end_lineno,
                            blob_sha=module.blob_sha,
                        ),
                    )
                )
    return found


def unclaimed_tags(
    modules: list[SourceModule], junctions: list[JunctionNode]
) -> list[tuple[str, list[str]]]:
    """Tags named in a function that settles subjects, that no branch claims.

    The second reading of the same fact, and the only one that can report a
    message whose action never happens.  The corpus already has one: a block
    logs ``action=set_exhausted reason=scout_memory_leak`` with the write on
    the next line commented out, so production can carry a tag saying the task
    was exhausted by a path that no longer exhausts it.

    Restricted to functions that own a junction.  Half the corpus names an
    action for something this slice does not model -- a priority boost, a share
    reassignment -- and reporting those as unclaimed would be reporting that
    the map is a map of subjects.
    """
    claimed: dict[str, set[str]] = {}
    for junction in junctions:
        for branch in junction.branches:
            claimed.setdefault(junction.owner, set()).update(branch.tags)
    found: list[tuple[str, list[str]]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for module in modules:
        for func, _owner in functions_with_owner(module.tree):
            owner = f"{module.rel_path}::{def_name(func)}"
            if owner not in claimed:
                continue
            # A literal piece of an f-string renders as itself and the whole
            # renders as the frame, so counting both reports every tag twice.
            inside = {
                id(part)
                for node in walk(func)
                if isinstance(node, ast.JoinedStr)
                for part in node.values
            }
            for node in walk(func):
                if not isinstance(node, (ast.Constant, ast.JoinedStr)) or id(node) in inside:
                    continue
                text = values.rendered_text(node)
                if not text:
                    continue
                left = tuple(sorted(values.decision_tags(text) - claimed[owner]))
                key = (f"{module.rel_path}:{node.lineno}", left)
                if left and key not in seen:
                    seen.add(key)
                    found.append((key[0], list(left)))
    return found


# --------------------------------------------------------------------------- #
# what the right-hand side settles
# --------------------------------------------------------------------------- #


class Resolved(NamedTuple):
    """One outcome a write's right-hand side can produce.

    ``conditions`` are guards *beyond* the write's own path condition -- what
    left a local holding this value -- and are kept separate so the caller can
    drop the ones it already has.  A tuple, because a shared mutable default on
    a NamedTuple is one edit away from a bug.
    """

    outcome: str
    tier: int
    conditions: tuple[str, ...] = ()
    #: Every text a run-time value can be -- see ``Branch.value_frames``.
    frames: tuple[str, ...] = ()
    #: The lengths the code cuts the value to -- see ``Branch.value_cuts``.
    cuts: tuple[int, ...] = ()
    #: A run-time value as a base plus an offset -- see ``Branch.amount``.
    amount: Optional[ConditionValue] = None
    #: A parameter as the call hands it -- see ``Branch.handed``.
    handed: Optional[HandedParameter] = None


def _runtime(value: ast.expr) -> str:
    """Render an outcome that is only settled when the code runs.

    Spelled as a call so nothing mistakes it for a value the code writes, and
    spelled the same way the SQL slice spells it -- the two slices see the same
    shapes and one map should not describe them two ways.
    """
    try:
        return f"runtime({ast.unparse(value)})"
    except Exception:  # noqa: BLE001 -- unparse fails on synthesised nodes
        return "runtime(?)"


def _defers_to_return_alias(value: ast.expr) -> bool:
    """Whether the return-alias slice owns this right-hand side.

    ``taskSpec.status = self.getFinalTaskStatus(...)`` is resolved one hop up,
    into a branch per value the helper can return.  A second reading of the
    same write here would put "the value is decided at run time" beside the
    thirteen branches that say what it is: a weaker claim contradicting a
    stronger one at the same junction, on the very junction that gate found
    ``aborted`` missing from.

    Safe only because that slice records the calls it *cannot* follow as
    run-time outcomes too, so staying out of this shape drops no writer.
    """
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and isinstance(value.func.value, ast.Name)
        and value.func.value.id == "self"
    )


def _resolve(
    value: ast.expr,
    *,
    func: Optional[ast.FunctionDef | ast.AsyncFunctionDef],
    dominating: list[str],
    attributor: SpecAttributor,
    owner_class: Optional[str],
    spec_names: set[str],
    settle,
    at: ast.AST,
) -> list[Resolved]:
    """Return every outcome *value* can settle to, with the tier of each.

    A ladder, strongest rung first, and it never falls off the bottom: the last
    rung says "settled at run time" rather than declining to record the write.

    The rung that needs stating is the one for a bare name.  A local is resolved
    by reaching definitions -- every one that reaches the write, a binding that
    settles nothing read as the right-hand side it binds is read
    (:func:`~bamboo.codemap.pathcond.reaching_values`) -- and, where none
    settles, becomes ``runtime(<name>)`` -- **not** ``passthrough(<name>)``.  ``passthrough(X)`` claims the value lives
    in X and the backward walk continues there, which is only true when X is a
    qualified field name: a spec attribute, or a table column.  A local variable
    is a step in a computation, not a place a value lives, so a passthrough onto
    one is a type error in the map's own vocabulary -- an edge whose far end
    cannot exist.  Nothing catches it either: the reference gate deliberately
    excuses a passthrough that lands off the promoted set, because a genuine
    provenance terminal looks exactly like that.

    *settle* is the corpus-level value resolver, which is what lets a subscript
    of a declared mapping come out as the values it can hold.  *at* is the
    write, which a local's values are read at.
    """
    if isinstance(value, ast.Constant):
        if isinstance(value.value, str):
            return [Resolved(value.value, 1)]
        # ``taskSpec.oldStatus = None`` clears the field, which decides it as
        # much as any word does; the same goes for a count or a flag.  Spelled
        # as the source spells it, which is also how a log line interpolating
        # the field would read.
        return [Resolved(ast.unparse(value), 1)]

    if isinstance(value, ast.Name) and func is not None:
        reached = reaching_values(func, value.id, settle, at)
        if reached:
            found: list[Resolved] = []
            for one in reached:
                tests = tuple(binding_tests(one.conditions, dominating, one.site, at))
                if one.values:
                    found.extend(Resolved(literal, 1, tests) for literal in one.values)
                else:
                    # What the binding holds, read as a right-hand side that
                    # settles nothing is; a parameter, a slot or a ``+=``
                    # holds the name.
                    held = one.expression if one.expression is not None else value
                    unsettled = _unsettled(
                        held,
                        func=func,
                        attributor=attributor,
                        owner_class=owner_class,
                        spec_names=spec_names,
                    )
                    found.append(unsettled._replace(conditions=tests))
            return found

    settled = settle(value, func)
    if settled:
        # ``commandStatusMap()[commandStr]["done"]`` -- the key is only known at
        # run time, the values it can select are not.
        return [Resolved(outcome, 1) for outcome in settled]
    return [
        _unsettled(
            value,
            func=func,
            attributor=attributor,
            owner_class=owner_class,
            spec_names=spec_names,
        )
    ]


def _unsettled(
    value: ast.expr,
    *,
    func: Optional[ast.FunctionDef | ast.AsyncFunctionDef],
    attributor: SpecAttributor,
    owner_class: Optional[str],
    spec_names: set[str],
) -> Resolved:
    """The rungs of :func:`_resolve` below the settled ones: what *value* is when it settles to nothing."""
    if isinstance(value, ast.Attribute) and value.attr in spec_names:
        source, _basis = attributor.attribute_write(
            value, func=func, enclosing_class=owner_class
        )
        if source is not None:
            outcome = f"passthrough({SubjectNode.make_name(source, value.attr)})"
            return Resolved(outcome, 2)

    # Assembled text lands here too, and the rendered expression is its own
    # search key: ``runtime(f'no files for {name}')`` carries the literal frame
    # a production diagnostic can be matched against.  It is deliberately not
    # copied into ``emits``, which means "the branch logs this" -- true of a
    # diagnostic, false of a computed ``lfn``, and nothing distinguishes the two
    # from structure alone (measured: the readings that look like they would --
    # the template reading as prose, the field never being compared -- misclassify
    # ``errorDialog`` and ``datasetName`` in opposite directions).  What it can
    # be is kept beside it, read back through the locals that build it: that
    # is a bound on the text, not a claim about what kind of text it is.
    reading = values.value_reading(value, func)
    written = values.written(value, func)
    return Resolved(
        _runtime(value),
        2,
        frames=tuple(reading.frames),
        cuts=tuple(reading.cuts),
        amount=written.amount,
        handed=written.handed,
    )


def _declared_names(value: ast.expr) -> set[str]:
    """The column names one declaration states, whichever form it takes.

    Two forms carry names, and they are read the same way because they say the
    same thing:

    * ``attributes = ("jediTaskID", "status", ...)`` -- a tuple of strings.
    * ``attributes_with_types = (AttributeWithType("status", str), ...)`` --
      the newer form, which adds the column's type.

    A class using the second one also assigns ``attributes``, but derives it
    (``tuple([a.attribute for a in attributes_with_types])``), so reading only
    literals takes nothing from it.  Nothing about that is visible at the
    assignment: the name matches, the statement is there, and the result is
    empty.  ``spec-declarations-are-read`` exists because of it.
    """
    if isinstance(value, (ast.Tuple, ast.List)):
        names = {
            element.value
            for element in value.elts
            if isinstance(element, ast.Constant) and isinstance(element.value, str)
        }
        if names:
            return names
        # A tuple of AttributeWithType(...) calls: the column name is the first
        # argument, and the type beside it is more than the older form states.
        return {
            call.args[0].value
            for call in value.elts
            if isinstance(call, ast.Call)
            and call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, str)
        }
    return set()


def spec_declarations(modules: list[SourceModule]) -> list[tuple[str, str, set[str]]]:
    """Every class-level column declaration in the corpus: ``(class, file, names)``.

    Kept separate from :func:`spec_attributes` so that a declaration yielding
    *nothing* is still on the list.  That is the whole point -- a form the
    reader does not understand is indistinguishable from an absent declaration
    once the names have been merged into a dict.

    An annotated declaration counts, and the promise above is why it has to.
    Accepting only ``ast.Assign`` meant ``_attributes: tuple[str, ...] = (...)``
    was not misread but never looked at, so the class contributed no entry and
    the gate had nothing to count -- a reader able to lose every column of a
    class while the gate passes.  ``pandacommon`` already writes
    ``attributes: tuple[str, ...] = ()``, so the form is arriving rather than
    hypothetical.

    **A declaration assigns the list.**  That is the discriminator, and it is a
    reading rather than a heuristic: ``JediDatasetSpec`` has a column *called*
    ``attributes``, and the type block near the top of the class states its
    type (``attributes: str | None``) without assigning anything.  Requiring a
    value keeps that statement out, whatever the aggregation upstream happens
    to do with an empty result.

    **An empty literal declares no column.**  ``SpecBase``'s ``attributes:
    tuple[str, ...] = ()`` is read, and holds none: the base its specs declare
    theirs over.  It is left off the list, as a class with nothing to declare.
    """
    found: list[tuple[str, str, set[str]]] = []
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            for stmt in cls.body:
                names = {t.id for t in targets_of(stmt) if isinstance(t, ast.Name)}
                if not names & callfacts.SPEC_DECLARATION_NAMES:
                    continue
                value = getattr(stmt, "value", None)
                if isinstance(value, (ast.Tuple, ast.List)) and not value.elts:
                    continue
                found.append((cls.name, module.rel_path, _declared_names(cast(ast.expr, value))))
    return found


def spec_attributes(modules: list[SourceModule]) -> dict[str, set[str]]:
    """Return ``{spec_class: {declared attribute, ...}}``.

    The declaration bounds attribution: a write can only belong to a class that
    says it has the attribute.  Without that bound, overlap alone hands every
    status-like write to whichever class declares the largest vocabulary --
    ``JobSpec.jobStatus`` lands under ``JediTaskSpec`` because task and job
    statuses share words like "running" and "failed".
    """
    declarations: dict[str, set[str]] = {}
    for cls_name, _file, names in spec_declarations(modules):
        if names:
            declarations.setdefault(cls_name, set()).update(names)
    return declarations


#: The class attribute PanDA's specs name their length limits in.
LENGTH_LIMITS = "_limitLength"


def spec_unset_values(modules: list[SourceModule]) -> dict[tuple[str, str], str]:
    """``{(spec_class, attribute): value}`` a spec's map writes for a field no code set.

    ``JobSpec()`` starts every field ``None``, read back as ``"NULL"``, and its
    ``valuesMap`` writes ``0`` for one of ``_zeroAttrs`` that is still so --
    ``if val == "NULL": if attr in self._zeroAttrs: val = 0`` -- so a row
    made of a job no one gave a ``taskBufferErrorCode`` holds ``0``.
    ``JediFileSpec`` tests ``val is None`` the same way.

    **The test, not the name.**  As :func:`spec_length_limits` reads a cut:
    a tuple of names in the class counts only where its own body replaces an
    unset value by a literal under a test of the attribute's membership in it,
    the value tested unset (``== "NULL"`` or ``is None``) around it.  The
    ``else`` writing ``None`` is no value: a field unset is ``NULL``, which is
    what a row not given it holds anyway.
    """
    found: dict[tuple[str, str], str] = {}
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            declared = _name_tuples(cls)
            unset_tests = [n for n in walk(cls) if isinstance(n, ast.If) and _tests_unset(n.test)]
            inner = [n for outer in unset_tests for stmt in outer.body for n in walk(stmt) if isinstance(n, ast.If)]
            for test in inner:
                held = _unset_membership(test.test)
                if held is None or held not in declared:
                    continue
                literal = next(
                    (
                        repr(stmt.value.value)
                        for stmt in test.body
                        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
                        and stmt.value.value is not None
                    ),
                    None,
                )
                if literal is not None:
                    found.update(((cls.name, attribute), literal) for attribute in declared[held])
    return found


def _name_tuples(cls: ast.ClassDef) -> dict[str, list[str]]:
    """The tuples or lists of names *cls*'s body binds, by name: ``_attributes``, ``_zeroAttrs``."""
    declared: dict[str, list[str]] = {}
    for stmt in cls.body:
        value = getattr(stmt, "value", None)
        if not isinstance(value, (ast.Tuple, ast.List)):
            continue
        names = [one.value for one in value.elts if isinstance(one, ast.Constant) and isinstance(one.value, str)]
        if len(names) != len(value.elts):
            continue
        for target in targets_of(stmt):
            if isinstance(target, ast.Name):
                declared[target.id] = names
    return declared


def spec_initial_values(modules: list[SourceModule]) -> dict[tuple[str, str], str]:
    """``{(spec_class, attribute): value}`` a spec's constructor leaves in each field, as the literal's ``repr``:
    ``JobSpec()`` starts every field ``None``; ``JediTaskSpec()`` and ``JediFileSpec()`` start a field of
    ``_zeroAttrs`` at ``0`` and every other ``None``.  What the object holds in memory, not what its row is given:
    :func:`spec_unset_values` reads that, ``valuesMap``'s ``0`` for a ``JobSpec`` field of ``_zeroAttrs`` left
    ``None``.

    **The stores, not the names.**  ``__init__``'s own loop over a tuple of names the class declares -- ``for attr
    in self._attributes:`` -- storing a literal into ``self`` by the loop's name (``object.__setattr__(self, attr,
    None)``, ``setattr(self, attr, None)``) gives each name that literal; under ``if attr in self._zeroAttrs:`` the
    body's for the names of that tuple, the ``else``'s for the rest.  A constructor storing any other way gives
    nothing for its fields.
    """
    found: dict[tuple[str, str], str] = {}
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            init = next(
                (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"),
                None,
            )
            if init is None:
                continue
            declared = _name_tuples(cls)
            for loop in init.body:
                if not (
                    isinstance(loop, ast.For)
                    and isinstance(loop.target, ast.Name)
                    and isinstance(loop.iter, ast.Attribute)
                    and isinstance(loop.iter.value, ast.Name)
                    and loop.iter.value.id == "self"
                    and loop.iter.attr in declared
                ):
                    continue
                for attribute in declared[loop.iter.attr]:
                    value = _initial_in(loop.body, loop.target.id, attribute, declared)
                    if value is not None:
                        found[(cls.name, attribute)] = value
    return found


def _initial_in(
    body: list[ast.stmt], variable: str, attribute: str, declared: dict[str, list[str]]
) -> Optional[str]:
    """The literal *body* stores into ``self`` by *variable* when it holds *attribute*, as its ``repr``; None where
    the way to the store is not read."""
    for stmt in body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            stores = (
                isinstance(call.func, ast.Attribute)
                and call.func.attr == "__setattr__"
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "object"
            ) or (isinstance(call.func, ast.Name) and call.func.id == "setattr")
            if (
                stores
                and len(call.args) == 3
                and isinstance(call.args[0], ast.Name)
                and call.args[0].id == "self"
                and isinstance(call.args[1], ast.Name)
                and call.args[1].id == variable
                and isinstance(call.args[2], ast.Constant)
            ):
                return repr(call.args[2].value)
        elif isinstance(stmt, ast.If):
            held = _unset_membership(stmt.test)
            left = stmt.test.left if isinstance(stmt.test, ast.Compare) else None
            if held is None or held not in declared or not (isinstance(left, ast.Name) and left.id == variable):
                return None
            return _initial_in(stmt.body if attribute in declared[held] else stmt.orelse, variable, attribute, declared)
    return None


def spec_map_keys(modules: list[SourceModule]) -> dict[str, str]:
    """``{spec_class: prefix}``: the key a spec's ``valuesMap`` stores each attribute under, a fixed prefix and the
    attribute's name -- ``ret[f":{attr}"] = val`` in its loop over its attributes is ``":"``.

    **The store, not the name.**  As :func:`spec_unset_values` reads a value: off the method's own body, the stores
    into the dict it returns made in a ``for`` over an attribute of ``self``, each keyed by an f-string of a literal
    and the loop's variable, one prefix for all.  A class keying them any other way -- ``ret[attr.upper()]``, two
    forms -- has none here, and a reader binding a column to that map's key reads nothing.
    """
    found: dict[str, str] = {}
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            method = next(
                (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "valuesMap"),
                None,
            )
            if method is None:
                continue
            returned = {n.value.id for n in walk(method) if isinstance(n, ast.Return) and isinstance(n.value, ast.Name)}
            forms: set[Optional[str]] = set()
            for loop in (n for n in walk(method) if isinstance(n, ast.For)):
                if not (
                    isinstance(loop.target, ast.Name)
                    and isinstance(loop.iter, ast.Attribute)
                    and isinstance(loop.iter.value, ast.Name)
                    and loop.iter.value.id == "self"
                ):
                    continue
                for node in walk(loop):
                    for target in node.targets if isinstance(node, ast.Assign) else ():
                        if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and (
                            target.value.id in returned
                        ):
                            forms.add(_key_prefix(target.slice, loop.target.id))
            if len(forms) == 1 and None not in forms:
                found[cls.name] = forms.pop()  # type: ignore[assignment]
    return found


def _key_prefix(key: ast.expr, variable: str) -> Optional[str]:
    """``":"`` of ``f":{attr}"`` where *variable* is ``attr``; ``None`` for any other key."""
    if (
        isinstance(key, ast.JoinedStr)
        and len(key.values) == 2
        and isinstance(key.values[0], ast.Constant)
        and isinstance(key.values[0].value, str)
        and isinstance(key.values[1], ast.FormattedValue)
        and key.values[1].conversion == -1
        and key.values[1].format_spec is None
        and isinstance(key.values[1].value, ast.Name)
        and key.values[1].value.id == variable
    ):
        return key.values[0].value
    return None


def _unset_membership(test: ast.expr) -> Optional[str]:
    """``_zeroAttrs`` of ``attr in self._zeroAttrs``; ``None`` for any other test."""
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.In)
        and isinstance(test.comparators[0], ast.Attribute)
        and isinstance(test.comparators[0].value, ast.Name)
        and test.comparators[0].value.id == "self"
    ):
        return test.comparators[0].attr
    return None


def _tests_unset(test: ast.expr) -> bool:
    """Whether *test* asks a value unset: ``== "NULL"`` or ``is None``."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.comparators[0], ast.Constant)):
        return False
    right = test.comparators[0].value
    return (isinstance(test.ops[0], ast.Eq) and right == "NULL") or (isinstance(test.ops[0], ast.Is) and right is None)


def spec_length_limits(modules: list[SourceModule]) -> dict[tuple[str, str], int]:
    """``{(spec_class, attribute): characters}`` a spec cuts the field to.

    ``JobSpec`` keeps the first 500 characters of a ``ddmErrorDiag`` when it
    builds the row it stores, and ``JediTaskSpec`` the first 510 of an
    ``errorDialog`` the moment it is set.  A value read back from the table may
    so be the head of what the code wrote, which an elimination by the written
    text has to know -- see ``Branch.value_frames``.

    **The cut, not the name.**  A class counts only where its own body slices
    by the declaration (``val[: self._limitLength[attr]]``): a dict of numbers
    by that name states a limit, and the slice is what says the class applies
    it rather than leaving the database to refuse.
    """
    found: dict[tuple[str, str], int] = {}
    for module in modules:
        for cls in (n for n in walk(module.tree) if isinstance(n, ast.ClassDef)):
            declared: dict[str, int] = {}
            for stmt in cls.body:
                if not any(isinstance(t, ast.Name) and t.id == LENGTH_LIMITS for t in targets_of(stmt)):
                    continue
                value = getattr(stmt, "value", None)
                if not isinstance(value, ast.Dict):
                    continue
                for key, limit in zip(value.keys, value.values, strict=False):
                    if (
                        isinstance(key, ast.Constant)
                        and isinstance(key.value, str)
                        and isinstance(limit, ast.Constant)
                        and type(limit.value) is int
                    ):
                        declared[key.value] = limit.value
            if declared and any(
                isinstance(node, ast.Slice)
                and isinstance(node.upper, ast.Subscript)
                and isinstance(node.upper.value, ast.Attribute)
                and node.upper.value.attr == LENGTH_LIMITS
                for node in walk(cls)
            ):
                found.update(((cls.name, attribute), limit) for attribute, limit in declared.items())
    return found


def _named_constant(value: ast.expr) -> Optional[str]:
    """The bare name of the module constant a right-hand side reads, if it is one.

    ``ErrorCode.EC_Kill`` and ``pandaserver.taskbuffer.ErrorCode.EC_Transfer``
    both give ``EC_Kill``-shaped answers, and the qualifier is deliberately
    dropped: the constant's own name is what the value-enum index knows it by,
    and matching on the name alone means no import has to be resolved.  Safe
    because the names are effectively unique -- 44 ``EC_`` constants over 43
    distinct names, and the one collision is between two modules that declare
    no error codes at all.
    """
    if isinstance(value, ast.Attribute):
        return value.attr
    if isinstance(value, ast.Name):
        return value.id
    return None


#: A comparison's operator, as a :class:`ConditionAtom` spells it.
_ATOM_OPS = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.In: "in",
    ast.NotIn: "not in",
    ast.Is: "is",
    ast.IsNot: "is not",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}
#: The operator a comparison read with its sides swapped has: ``'x' == a.b`` is ``a.b == 'x'``.
_SWAPPED = {"==": "==", "!=": "!=", "is": "is", "is not": "is not", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


def _constant(node: ast.expr) -> bool:
    """Whether *node* is a constant as written: a literal, or a signed number (``-1``)."""
    return isinstance(node, ast.Constant) or (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, (ast.USub, ast.UAdd))
        and isinstance(node.operand, ast.Constant)
    )


def _constants(node: ast.expr) -> Optional[list[str]]:
    """*node* as constants written: one, or each of a tuple, list or set of them; ``None`` for anything else."""
    if _constant(node):
        return [ast.unparse(node)]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and all(_constant(one) for one in node.elts):
        return [ast.unparse(one) for one in node.elts]
    return None


def equipped_attributor(modules: list[SourceModule], declarations: dict[str, set[str]]) -> SpecAttributor:
    """The attributor the progress slice places objects with: the corpus's element types, ``self`` attributes,
    return types and import aliases learned."""
    attributor = SpecAttributor(declarations, class_bases(modules))
    attributor.learn_element_types(modules)
    attributor.learn_self_attributes(modules)
    attributor.learn_return_types(modules)
    attributor.learn_import_aliases(modules)
    return attributor


def attach_condition_atoms(
    junctions: list[JunctionNode],
    modules: list[SourceModule],
    attributor: SpecAttributor,
    declarations: dict[str, set[str]],
    guard_froms: Sequence[GuardFrom] = (),
) -> int:
    """Each branch's :attr:`Branch.condition_atoms` (:func:`condition_atoms`) and :attr:`Branch.accumulated`
    (:func:`accumulations`), whichever recognizer made it -- an attribute's write, an SQL write, a producer's return, a
    field's unset default: the function its junction's owner names, and the class enclosing that.  A local the
    *guard_froms* read from one site's fetched row at a test enclosing the branch's statement gives read atoms
    (:attr:`ConditionAtom.read`).  The branches given any atom."""
    reads_by_owner = _row_reads(guard_froms)
    trees = {module.rel_path: module.tree for module in modules}
    for tree in trees.values():
        # Path conditions are read up the parent links (:func:`accumulations`); a tree the build has not linked yet is.
        if tree.body and getattr(tree.body[0], "parent", None) is None:
            attach_parents(tree)
    by_owner: dict[str, list[JunctionNode]] = {}
    for junction in junctions:
        by_owner.setdefault(junction.owner, []).append(junction)
    bound_by_owner: dict[str, Callable[[str], Optional[_Written]]] = {}
    given = 0
    for junction in junctions:
        rel_path, _, name = junction.owner.partition("::")
        tree = trees.get(rel_path)
        func = def_named(tree, name) if tree is not None else None
        owner_class = enclosing_class(func) if func is not None else None
        bound = None
        reads = reads_by_owner.get(junction.owner, {})
        if func is not None:
            bound = bound_by_owner.get(junction.owner)
            if bound is None:
                bound = bound_by_owner[junction.owner] = _bound_subjects(func, by_owner[junction.owner])
        for branch in junction.branches:
            statement = _statement_at(func, branch.line or 0) if func is not None and reads else None
            branch.condition_atoms = condition_atoms(
                branch.path_condition,
                func,
                attributor,
                owner_class,
                declarations,
                bound,
                _read_at(reads, _enclosing_tests(statement)) if statement is not None else None,
            )
            branch.accumulated = accumulations(
                branch.outcome, func, attributor, owner_class, declarations, bound, branch.line or 0, reads
            )
            given += bool(branch.condition_atoms)
    return given


#: A bare local's written value (:attr:`ConditionAtom.written`): the junction's subject, and the lines of its branches
#: filling the bind (:attr:`ConditionAtom.filled_at`).
_Written = tuple[str, list[int]]
#: Where a local is read from a fetched row (:attr:`ConditionAtom.read`, :attr:`ConditionAtom.reads`): each read site
#: with the column its rows source names, sorted.
_Read = tuple[tuple[str, str], ...]


def _row_reads(guard_froms: Sequence[GuardFrom]) -> dict[str, dict[str, list[tuple[int, _Read]]]]:
    """By owner and name, each test a :class:`GuardFrom` reads the name at with every way ending at the rows of read
    sites, and no stop: (the test's line, each site with the column its rows source names -- '' for the row itself --,
    sorted).  More than one site where the fetch after an ``if`` takes the rows of whichever arm's statement ran
    (:func:`bamboo.codemap.panda.sql.tails`), each by its own column (``jobParamsTable_ARCH``'s and
    ``jobParamsTable``'s)."""
    found: dict[str, dict[str, list[tuple[int, _Read]]]] = {}
    for guard in guard_froms:
        reads = tuple(sorted({(source.name, source.column) for source in guard.sources}))
        if (
            guard.stops
            or not reads
            or any(source.kind != KEY_ROWS for source in guard.sources)
            or len({site for site, _column in reads}) != len(reads)
        ):
            continue
        found.setdefault(guard.owner, {}).setdefault(guard.name, []).append((guard.test_line, reads))
    return found


def _enclosing_tests(statement: Optional[ast.AST]) -> set[int]:
    """The lines of the tests a run of *statement* passed: each ``if`` or ``while`` around it, and each ``if`` of an
    early exit above it (:func:`pathcond.exits_above_at`)."""
    if statement is None:
        return set()
    lines = {
        ancestor.test.lineno
        for ancestor in pathcond.ancestors(statement)
        if isinstance(ancestor, (ast.If, ast.While)) and ancestor is not statement
    }
    lines.update(line for _, at in pathcond.exits_above_at(statement) for line in at)
    return lines


def _read_at(reads: dict[str, list[tuple[int, _Read]]], tests: set[int]) -> Callable[[str], Optional[_Read]]:
    """Where a local is read from a fetched row at one of *tests* (:func:`_row_reads`): one set of sites with their
    columns, or ``None`` where none, or several, are."""

    def read(name: str) -> Optional[_Read]:
        found = {held for line, held in reads.get(name, ()) if line in tests}
        return found.pop() if len(found) == 1 else None

    return read


def _read_fields(held: _Read) -> dict[str, Any]:
    """:attr:`ConditionAtom.read` and :attr:`ConditionAtom.read_column` for one site, :attr:`ConditionAtom.reads` for
    several."""
    if len(held) == 1:
        return {"read": held[0][0], "read_column": held[0][1]}
    return {"reads": [AtomRead(site=site, column=column) for site, column in held]}


def _bound_subjects(
    func: ast.FunctionDef | ast.AsyncFunctionDef, junctions: list[JunctionNode]
) -> Callable[[str], Optional[_Written]]:
    """The subject a bare local of *func* holds the value this run writes to, and the lines of the branches filling
    it: a local defined once from an SQL bind -- propagateResultToJEDI's ``fileStatus = varMap[':status']`` --, where
    the statements filling that bind (``varMap[':status'] = ...``) are the branches of one of *junctions*, the
    function's own (JediFileSpec.status's at 3993 to 4017, not its 4162).  None for any other local, and where the
    bind's branches are several junctions'."""
    held: dict[str, Optional[_Written]] = {}

    def subject(name: str) -> Optional[_Written]:
        if name not in held:
            held[name] = None
            value = pathcond.single_definition(func, name)
            if (
                isinstance(value, ast.Subscript)
                and isinstance(value.value, ast.Name)
                and isinstance(value.slice, ast.Constant)
                and isinstance(value.slice.value, str)
            ):
                container, key = value.value.id, value.slice.value
                filled = {
                    one.lineno
                    for one in walk(func)
                    if isinstance(one, ast.Assign)
                    and any(
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == container
                        and isinstance(target.slice, ast.Constant)
                        and target.slice.value == key
                        for target in one.targets
                    )
                }
                filling: dict[str, set[int]] = {}
                for junction in junctions:
                    for branch in junction.branches:
                        if branch.line in filled or filled & set(branch.other_lines):
                            filling.setdefault(junction.subject, set()).add(branch.line or 0)
                if len(filling) == 1:
                    subject_filled, lines = filling.popitem()
                    held[name] = (subject_filled, sorted(lines))
        return held[name]

    return subject


#: A counter write whose increment is a value the statement takes from a container: ``runtime(nFilesFinished + {})``.
_COUNTED = re.compile(r"^runtime\((\w+) [+-] \{\}\)$")


def accumulations(
    outcome: str,
    func: Optional[ast.FunctionDef | ast.AsyncFunctionDef],
    attributor: Optional[SpecAttributor],
    owner_class: Optional[str],
    declarations: dict[str, set[str]],
    bound: Optional[Callable[[str], Optional[_Written]]] = None,
    line: int = 0,
    reads: Optional[dict[str, list[tuple[int, _Read]]]] = None,
) -> list[Accumulation]:
    """:attr:`Branch.accumulated` of a branch of *func* at *line* whose outcome is *outcome*.

    Where the outcome is a column plus or less a value taken from a container (:data:`_COUNTED`): each statement of
    *func* adding to or taking from an entry keyed by the column's name --
    ``datasetContentsStat[datasetID]['nFilesFinished'] += 1``.  Where the branch's statement sets an attribute of an
    object (:func:`_set_attribute`) -- setupper's ``tmp_job.nInputDataFiles = 0`` --: each statement of *func* after
    it adding to or taking from that attribute, spelled the same, inside the block that holds the branch's statement
    (``tmp_job.nInputDataFiles += 1``), so that each run of the branch is followed by them -- less one a later set
    of the attribute always runs before, the nearer set's (event_picker's ``self.user_task_name += "/"``).  Each
    with its path condition read as a write's branch's is (its tests, then the exits above it), its atoms, and the
    loops it runs once an element of that do not hold the branch's statement (*per*); a local *reads* says is read
    from a fetched row at a test around the statement gives read atoms (:func:`_row_reads`: 4153's attempt test).
    Not read: an entry rebuilt whole (``C[k]['col'] = C[k]['col'] + 1``), an attribute set again from itself (``o.a =
    o.a + 1``)."""
    if func is None:
        return []
    start = _statement_at(func, line)
    counted = _COUNTED.match(outcome)
    target = _set_attribute(start)
    if counted is None and target is None:
        return []
    column = counted.group(1).lower() if counted is not None else ""
    found = []
    for node in walk(func):
        if not (isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Add, ast.Sub))):
            continue
        if counted is not None:
            if not (
                isinstance(node.target, ast.Subscript)
                and isinstance(node.target.slice, ast.Constant)
                and str(node.target.slice.value).lower() == column
            ):
                continue
        elif not (
            start is not None
            and ast.unparse(node.target) == target
            and node.lineno > start.lineno
            and _follows(start, node)
            and not any(
                start.lineno < other.lineno < node.lineno and _follows(other, node)
                for other in walk(func)
                if isinstance(other, ast.stmt) and other is not start and _set_attribute(other) == target
            )
        ):
            continue
        tests = pathcond.path_condition(node)
        entries = tests + [one for one in pathcond.exits_above(node) if one not in tests]
        found.append(
            Accumulation(
                line=node.lineno,
                op="+" if isinstance(node.op, ast.Add) else "-",
                amount=ast.unparse(node.value),
                path_condition=entries,
                condition_atoms=condition_atoms(
                    entries,
                    func,
                    attributor,
                    owner_class,
                    declarations,
                    bound,
                    _read_at(reads, _enclosing_tests(node)) if reads else None,
                ),
                per=_loops_apart(node, start, func),
            )
        )
    return sorted(found, key=lambda one: one.line)


def _statement_at(func: ast.FunctionDef | ast.AsyncFunctionDef, line: int) -> Optional[ast.stmt]:
    """The first statement of *func* (its own, a nested function's left out) starting at *line*; ``None`` where none
    does."""
    found = [node for node in walk(func) if isinstance(node, ast.stmt) and node is not func and node.lineno == line]
    return min(found, key=lambda node: node.col_offset) if found else None


def _follows(statement: ast.stmt, node: ast.stmt) -> bool:
    """Whether *node* is in a statement after *statement* in the block holding it, or is one: whenever *node* runs
    there, *statement* ran before it (a loop's next pass aside).  The block, not its owner: the ``else`` of an
    ``if`` whose body holds *statement* is the other way (JobSpec.setLumiBlockNr's ``specialHandling`` set and
    ``+=``)."""
    parent = getattr(statement, "parent", None)
    for field in ("body", "orelse", "finalbody"):
        block = getattr(parent, field, None)
        if not isinstance(block, list):
            continue
        at = next((index for index, one in enumerate(block) if one is statement), None)
        if at is None:
            continue
        later = {id(one) for one in block[at + 1:]}
        return id(node) in later or any(id(one) in later for one in pathcond.ancestors(node))
    return False


def _set_attribute(statement: Optional[ast.stmt]) -> Optional[str]:
    """``o.a`` where *statement* is ``o.a = value`` (one target), its value not read off ``o.a`` itself; else ``None``."""
    if not (isinstance(statement, ast.Assign) and len(statement.targets) == 1):
        return None
    target = statement.targets[0]
    if not isinstance(target, ast.Attribute):
        return None
    spelled = ast.unparse(target)
    if any(isinstance(node, ast.Attribute) and ast.unparse(node) == spelled for node in walk(statement.value)):
        return None
    return spelled


def _loops_apart(
    node: ast.AST, start: Optional[ast.stmt], func: ast.FunctionDef | ast.AsyncFunctionDef
) -> list[str]:
    """The ``for`` loops of *func* around *node* that are not around *start*, outermost first, as ``target in
    iterable``: *node* runs once for each element of them its condition admits, for each run of *start*."""
    held = set(map(id, pathcond.ancestors(start))) if start is not None else set()
    loops = []
    for ancestor in pathcond.ancestors(node):
        if ancestor is func:
            break
        if isinstance(ancestor, (ast.For, ast.AsyncFor)) and id(ancestor) not in held:
            loops.append(f"{ast.unparse(ancestor.target)} in {ast.unparse(ancestor.iter)}")
    return loops[::-1]


def condition_atoms(
    entries: list[str],
    func: Optional[ast.FunctionDef | ast.AsyncFunctionDef],
    attributor: Optional[SpecAttributor],
    owner_class: Optional[str],
    declarations: dict[str, set[str]],
    bound: Optional[Callable[[str], Optional[_Written]]] = None,
    read: Optional[Callable[[str], Optional[_Read]]] = None,
) -> list[ConditionAtom]:
    """:attr:`Branch.condition_atoms` of a branch of *func* whose path condition is *entries*: each comparison of an
    object's attribute with constants, read again from the entry's text, the object placed in its class by
    *attributor* where the class declares the attribute (*declarations*), and named as *func*'s parameter where it is
    one; each comparison of a bare local *bound* places on the column whose written value it holds, with the
    branches filling it (:attr:`ConditionAtom.written`, ``filled_at``); and each comparison of a bare local *read*
    says is read from a fetched row, with constants or with another local read from the same row
    (:attr:`ConditionAtom.read`).  A comparison of anything else -- a call's value, two attributes, another name --
    is none, and so is an entry read where *func*'s names are not its own (:func:`evaluate.read_elsewhere`: a
    callee's test, a later write's)."""
    arguments = getattr(func, "args", None)
    parameters = (
        {one.arg for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}
        if arguments is not None
        else set()
    )
    found: list[ConditionAtom] = []
    for index, entry in enumerate(entries):
        if evaluate.read_elsewhere(entry):
            continue
        try:
            tree = ast.parse(evaluate.strip_annotation(entry), mode="eval")
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare) or len(node.ops) != 1:
                continue
            op = _ATOM_OPS.get(type(node.ops[0]))
            left, right = node.left, node.comparators[0]
            if op is None:
                continue
            compared: Optional[ast.expr] = None
            constants: list[str] = []
            if isinstance(left, (ast.Attribute, ast.Name)) and (held := _constants(right)) is not None:
                compared, constants = left, held
            elif (
                isinstance(right, (ast.Attribute, ast.Name))
                and op in _SWAPPED
                and (held := _constants(left)) is not None
            ):
                compared, constants, op = right, held, _SWAPPED[op]
            elif isinstance(left, ast.Name) and isinstance(right, ast.Name) and read is not None:
                one, other = read(left.id), read(right.id)
                # Two locals of one row: the same sites, and the other's column one for all of them.
                if (
                    one is not None
                    and other is not None
                    and [site for site, _ in one] == [site for site, _ in other]
                    and len({column for _, column in other}) == 1
                ):
                    found.append(
                        ConditionAtom(
                            entry=index,
                            text=ast.unparse(node),
                            op=op,
                            object=left.id,
                            **_read_fields(one),
                            against=other[0][1],
                        )
                    )
                continue
            if isinstance(compared, ast.Name):
                written = bound(compared.id) if bound is not None and compared.id not in parameters else None
                fetched = read(compared.id) if read is not None and compared.id not in parameters else None
                if written:
                    found.append(
                        ConditionAtom(
                            entry=index,
                            text=ast.unparse(node),
                            subject=written[0],
                            op=op,
                            values=constants,
                            object=compared.id,
                            written=True,
                            filled_at=written[1],
                        )
                    )
                elif fetched:
                    found.append(
                        ConditionAtom(
                            entry=index,
                            text=ast.unparse(node),
                            op=op,
                            values=constants,
                            object=compared.id,
                            **_read_fields(fetched),
                        )
                    )
                continue
            if not isinstance(compared, ast.Attribute):
                continue
            cls = attributor.class_of(compared.value, func, owner_class) if attributor is not None else None
            found.append(
                ConditionAtom(
                    entry=index,
                    text=ast.unparse(node),
                    subject=f"{cls}.{compared.attr}" if cls and compared.attr in declarations.get(cls, ()) else "",
                    op=op,
                    values=constants,
                    object=ast.unparse(compared.value),
                    parameter=compared.value.id
                    if isinstance(compared.value, ast.Name) and compared.value.id in parameters
                    else "",
                )
            )
    return found


def extract(
    modules: list[SourceModule],
    map_id: str,
    derived_from: str,
    enumerations: Optional[dict[str, str]] = None,
) -> tuple[
    list[SubjectNode],
    list[JunctionNode],
    list[CoverageStat],
    list[DiagnosticTemplate],
    list[EnumerationWrite],
]:
    """Extract subjects, junctions for attribute writes, and coverage.

    *enumerations* maps a constant's bare name to the namespace the value-enum
    index keys it under, and is what turns ``jobSpec.taskBufferErrorCode =
    ErrorCode.EC_Kill`` into a binding between a field and an enumeration.  The
    slice cannot derive it -- the constants belong to the (c) slice -- so it is
    handed in, the way the attributor is.  Omitted, no bindings are recorded and
    everything else is unchanged.

    Coverage measures *attribution*, not resolution: candidates are the writes
    that could belong to a spec, explained are those whose spec class could be
    settled.  It kept that meaning when the slice widened past literals, so the
    denominator grew from 278 to the real number of writes -- which is the point
    of widening, and makes the figure incomparable with the earlier one.  A write
    whose class is unresolved is still emitted, under the placeholder subject:
    that is a gap in attribution, and dropping it would lose the fact that the
    attribute is written here at all.

    The diagnostic index comes back alongside rather than as part of the
    junctions, because it answers another question: no criterion marks a
    message field, and the writes that assemble its text are still the answer
    to "who wrote this line".
    """
    declarations = spec_attributes(modules)
    vocabularies = declared_vocabularies(modules, declarations)
    setters = spec_setters(modules, declarations)
    attributor = equipped_attributor(modules, declarations)
    settle = values.resolver(sql._CALLS)
    aliases = find_aliases(modules, declarations)
    memo: dict = {}

    # The subject universe is what the spec classes declare.  Without this
    # bound every ``x.attr = "literal"`` in the corpus becomes a junction --
    # ``self.plugin_flavor``, ``self.comp_name``, message-processor bookkeeping
    # -- none of which any spec declares, none of which can ever be attributed,
    # and all of which would sit in the map as permanently unresolved noise.
    spec_attribute_names = set().union(*declarations.values()) if declarations else set()

    junctions: dict[str, JunctionNode] = {}
    coverage: list[CoverageStat] = []
    attributed: set[tuple[str, str]] = set()
    diagnostics: list[DiagnosticTemplate] = []
    bindings: list[EnumerationWrite] = []
    enumerations = enumerations or {}

    for module in modules:
        attach_parents(module.tree)
        diagnostics.extend(_persisted_templates(module, setters, map_id, derived_from))
        candidates = 0
        explained = 0
        for target, value, node in _attribute_writes(module.tree):
            if target.attr not in spec_attribute_names:
                continue
            # A ``+=`` adds to what the field held: its right-hand side is a
            # fragment, no value of the field, which the return-alias slice,
            # the diagnostics and the enumerations read.
            augmented = isinstance(node, ast.AugAssign)
            if not augmented and _defers_to_return_alias(value):
                continue
            func = enclosing_function(node)
            owner_class = enclosing_class(node)
            spec_class, basis = attributor.attribute_write(
                target,
                # Module scope is a scope.  ``SiteMapper`` builds its default
                # site at import time -- ``DEFAULT_SITE = SiteSpec()`` and then
                # eight writes to it -- and passing ``None`` here meant the
                # constructor one line above was never looked for, so writes
                # the code types outright came out unresolved.
                func=func if func is not None else module.tree,
                enclosing_class=owner_class,
            )
            if basis == NOT_A_SPEC:
                # Not a candidate at all, so it is not counted as one: a
                # WatchDog's own ``vo`` field would otherwise sit in the
                # denominator forever as coverage the slice can never reach.
                continue
            candidates += 1
            if spec_class is not None:
                explained += 1
                attributed.add((spec_class, target.attr))

            qualname = def_name(func) if func is not None else "<module>"
            owner = f"{module.rel_path}::{qualname}"
            subject = SubjectNode.make_name(spec_class or UNRESOLVED_CLASS, target.attr)
            name = JunctionNode.make_name(map_id, subject, owner)

            anchor = Anchor(
                package=module.package,
                file=module.rel_path,
                line_start=node.lineno,
                line_end=node.end_lineno,
                blob_sha=module.blob_sha,
            )

            template = None if augmented else values.diagnostic_template(value)
            if template:
                diagnostics.append(
                    DiagnosticTemplate(
                        map_id=map_id,
                        derived_from=derived_from,
                        template=template,
                        field=subject,
                        form="attribute",
                        anchor=anchor,
                    )
                )

            constant = None if augmented else _named_constant(value)
            if constant in enumerations:
                bindings.append(
                    EnumerationWrite(
                        map_id=map_id,
                        derived_from=derived_from,
                        field=subject,
                        constant=constant,
                        namespace=enumerations[constant],
                        anchor=anchor,
                    )
                )

            # What the field still holds where the object leaves: no branch
            # where it never does -- ``remAttribute`` rewrites ``self.attributes``
            # four times before ``if self.attributes == "":`` -- and an entry per
            # later write that can replace it.
            callee = setters_of(aliases, attributor, target.attr)
            if augmented:
                # A ``+=`` whose sum leaves is a write of what the function
                # makes of the field, whatever it added to: ``self.attributes
                # = ""`` then ``+= attr`` in ``setDatasetAttribute``, and
                # ``self.splitRule += "," + token`` on the value the task came
                # with in ``setLimitedSites``.  Module level reads none.
                replaced = (
                    field_replacements(node, target.value, target.attr, None, callee, memo)
                    if func is not None
                    else None
                )
            else:
                replaced = (
                    field_replacements(node, target.value, target.attr, value, callee, memo)
                    if func is not None
                    else []
                )
            if replaced is None:
                continue

            structural = attributor.structural_class(target, func, owner_class)
            junction = junctions.get(name)
            if junction is None:
                junction = JunctionNode(
                    map_id=map_id,
                    derived_from=derived_from,
                    name=name,
                    subject=subject,
                    owner=owner,
                    attribution=basis,
                    structural_subject=(
                        SubjectNode.make_name(structural, target.attr) if structural else None
                    ),
                    anchor=anchor,
                )
                junctions[name] = junction

            # The write's own guards, shared by every outcome its right-hand
            # side can produce: reaching a write is necessary for any of them.
            dominating = arm_condition(node)
            later = entries(replaced, dominating)
            tags, messages = (
                recorded_signature(node, func, setters, target.attr)
                if func is not None
                else ([], [])
            )
            if isinstance(node, ast.AugAssign):
                junction.branches.append(
                    Branch(
                        outcome=_runtime(ast.BinOp(left=node.target, op=node.op, right=node.value)),
                        path_condition=dominating + later,
                        order=len(junction.branches),
                        tier=2,
                        tags=tags,
                        messages=messages,
                        line=node.lineno,
                    )
                )
            else:
                for resolved in _resolve(
                    value,
                    func=func,
                    dominating=dominating,
                    attributor=attributor,
                    owner_class=owner_class,
                    spec_names=spec_attribute_names,
                    settle=settle,
                    at=node,
                ):
                    junction.branches.append(
                        Branch(
                            outcome=resolved.outcome,
                            path_condition=dominating
                            + list(resolved.conditions)
                            + [entry for entry in later if entry not in resolved.conditions],
                            order=len(junction.branches),
                            tier=resolved.tier,
                            tags=tags,
                            messages=messages,
                            line=node.lineno,
                            value_frames=list(resolved.frames),
                            value_cuts=list(resolved.cuts),
                            amount=resolved.amount,
                            handed=resolved.handed,
                        )
                    )
        if candidates:
            coverage.append(
                CoverageStat(
                    slice_name=SLICE_NAME,
                    file=module.rel_path,
                    candidates=candidates,
                    explained=explained,
                )
            )

    # Subjects are emitted alongside so a gate can check an outcome against the
    # vocabulary without being handed the source again -- the fragment carries
    # both halves of the comparison.
    subjects = [
        SubjectNode(
            map_id=map_id,
            derived_from=derived_from,
            name=SubjectNode.make_name(spec_class, attribute),
            spec_class=spec_class,
            attribute=attribute,
            criteria=_attribution_evidence(spec_class, attribute, declarations, vocabularies),
            vocabulary=sorted(vocabularies.get((spec_class, attribute), set())),
        )
        for spec_class, attribute in sorted(attributed)
    ]
    return subjects, list(junctions.values()), coverage, diagnostics, bindings


def _attribution_evidence(
    spec_class: str,
    attribute: str,
    declarations: dict[str, set[str]],
    vocabularies: dict[tuple[str, str], set[str]],
) -> list[str]:
    """Record which evidence attributed the write, so the claim can be audited."""
    evidence = ["declared-attribute"]
    if sum(1 for attrs in declarations.values() if attribute in attrs) > 1:
        # Several classes declare the name, so something else had to decide;
        # which one is recorded per junction in ``JunctionNode.attribution``.
        evidence.append("shared-attribute-name")
    if vocabularies.get((spec_class, attribute)):
        evidence.append("declared-vocabulary")
    return evidence


def unattributed_outcomes(
    modules: list[SourceModule],
) -> dict[str, set[str]]:
    """Return ``{attribute: outcomes}`` that no declared vocabulary covers.

    Either the vocabulary is incomplete or the extraction is wrong; both are
    worth looking at, and neither is served by quietly assigning the write to
    the nearest-looking class.

    Deliberately literal-only, unlike the extraction: this compares outcomes
    against a declared word list, and a value settled at run time cannot be
    compared against anything.  Widening it would report every
    ``runtime(...)`` as a word no list mentions, which is true and useless.
    """
    declarations = spec_attributes(modules)
    vocabularies = declared_vocabularies(modules, declarations)
    declared = set().union(*vocabularies.values()) if vocabularies else set()
    unattributed: dict[str, set[str]] = {}
    for module in modules:
        for target, value, node in _attribute_writes(module.tree):
            # A ``+=`` adds a fragment, no value of the field.
            if isinstance(node, ast.AugAssign):
                continue
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                continue
            if value.value not in declared:
                unattributed.setdefault(target.attr, set()).add(value.value)
    return unattributed
