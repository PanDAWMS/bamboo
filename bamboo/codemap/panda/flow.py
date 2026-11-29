"""Which statements one call of a function can run after which: one question on the map's flow.

A reader of a run asks it of the statements around what the run printed: can the call have run this statement
between those two records, did every way between them pass it, can this print and that statement both be in one
call.  The map reads values by one flow (:mod:`bamboo.codemap.reaching`), so it answers these as well: the
question is :func:`runs_after`, and the others are made of it.

* **A statement has run once it is entered.**  A call that raised ran as far as the raise -- its writes, a
  callee's prints -- so a statement asked of counts from its start, its own raise to a handler included, and one
  a way must pass is passed once it is entered: a ``for`` whose iterable was read, with no pass.  A ``for``'s
  iterable is read once, as the loop is entered, not on each pass.
* **A print has run once it printed.**  A reader asks of prints whose records it read, and one that raised
  printed nothing: so a print counts from its end, and a way through its raise passes it -- the *stops*, and a
  *first* said *printed*.
* **The ways are the flow's.**  Every branch both ways; a loop any number of times, a ``while True`` leaving by
  its ``break`` only; a statement that can raise, to each handler around it and on out -- any attribute,
  subscript, call or format, a print's own logger call included; ``finally`` on every way out.
* **What a run adds.**  *once*: loops the run went round exactly once (a reader's ``once_loops``) have no way
  back and run their body, as a ``for`` over ``range(1)`` does.  *raised*: the handlers whose marks the run
  shows; handed them, a raise is read by where it is, not by what raises -- any statement of a ``try`` holding
  one, before a catch-all not among them -- and only they are entered (:func:`reaching.catching_try`).  A run
  with no mark hands none: every ``try`` ran to its end.
* **Where a run would have gone.**  :func:`kept_from` reads an exit as a ``pass`` too (:func:`reaching`'s
  *passing*): what a run leaving there no longer reaches and would have, the pass's or the turn's.
* **What a way's own literals rule out.**  The ways are path-insensitive, but a name a statement's way binds to one
  literal decides a test after it: :func:`ruled_out_after`.
* **A print prints only through a bound logger.**  A print through a name the function binds prints nothing on a way
  where no binding of it ran -- reading the name raises -- so a print's ways are counted from a binding of its
  logger (:func:`printed_before`, :func:`entry_print`); prints through one logger are those its bindings reach
  (:func:`logger_groups`), not those spelling it alike.
* **Not read.**  A ``with`` whose manager swallows what its body raised, and a call that never returns.  The
  first is watched: :func:`swallowing_managers` lists each such manager of the corpus into the dump, and the
  ``with-exits-are-read`` gate fails on one (none in PanDA).

The statements asked of must be of one function, on a tree with parent links
(:func:`bamboo.codemap.pathcond.attach_parents`).
"""

from __future__ import annotations

import ast
from typing import Iterable, Iterator, NamedTuple, Optional, Sequence

from bamboo.codemap import pathcond
from bamboo.codemap.models import SwallowingManager
from bamboo.codemap.reaching import reaching, reaching_each, reaching_end

#: The nodes whose body is a scope of its own, as :mod:`~bamboo.codemap.reaching` reads them.
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)
_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)

#: How a context manager may swallow what its ``with`` body raised (:attr:`SwallowingManager.kind`).
SWALLOW_CONTEXTMANAGER = "contextmanager"
SWALLOW_EXIT = "exit"
SWALLOW_SUPPRESS = "suppress"


def _scope(node: ast.AST) -> Optional[ast.AST]:
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        current = getattr(current, "parent", None)
    return current


def _one_function(*statements: ast.AST) -> None:
    scopes = set()
    for statement in statements:
        if getattr(statement, "parent", None) is None:
            raise ValueError(
                f"the flow needs parent links on the tree holding line {getattr(statement, 'lineno', '?')}"
            )
        scopes.add(id(_scope(statement)))
    if len(scopes) > 1:
        raise ValueError("the flow answers of one function's statements")


def runs_after(
    first: ast.stmt,
    then: ast.stmt,
    stops: Sequence[ast.stmt] = (),
    *,
    once: Sequence[ast.AST] = (),
    printed: bool = False,
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether one call can run *then* after *first* has started -- or, *printed*, after the print *first* printed
    -- with none of *stops* (prints, passed once they printed) run between.

    *once* for a question about one turn -- *then* after *first* in the same turn of each loop holding both -- is
    every such loop (:func:`turn_loops`): a loop holding both left out of it is gone round, and a way leaving the
    turn after *first* comes to *then* in a later one."""
    _one_function(first, then)
    killers = [stop for stop in stops if stop is not first]
    return bool(
        reaching(
            then,
            [first],
            killers,
            entered=[] if printed else [first],
            once=once,
            raised=raised,
        )
    )


def runs_between(
    first: ast.stmt,
    last: ast.stmt,
    site: ast.stmt,
    prints: Sequence[ast.stmt],
    *,
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether *site* can run after the print *first* and before the print *last*, with none of *prints* between.

    A run's two records in a row of a function's prints then hold the call's pass by *site*, though no print
    every way runs is next to it: ``feed_contents_to_tasks`` calls ``updateTaskStatusByContFeeder_JEDI`` at the
    end of an arm, and its next print is in another.

    *once* as :func:`runs_after` says, for both halves: for one turn, every loop holding *first*, *site* and *last*."""
    if any(site is one for one in prints):
        return False
    return runs_after(
        first, site, prints, once=once, printed=True, raised=raised
    ) and runs_after(site, last, prints, once=once, raised=raised)


def passes_through(
    first: ast.stmt,
    last: ast.stmt,
    site: ast.stmt,
    prints: Sequence[ast.stmt],
    *,
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether every way from the print *first* to the print *last* with none of *prints* between passes *site*,
    so two records in a row say the call ran it: ``TaskRefinerThread.runImpl`` prints at 205 and 563 around its
    call of ``extractCommon`` at 211, which prints nothing."""
    if not runs_between(first, last, site, prints, once=once, raised=raised):
        return False
    stops = [stop for stop in prints if stop is not first]
    return not reaching(
        last, [first], [*stops, site], entered=[site], once=once, raised=raised
    )


def passes_before(
    printed: ast.stmt,
    sites: Sequence[ast.stmt],
    *,
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether every way from the entry of the function holding the print *printed* to its end passes one of
    *sites*, so its record says the call ran one of them: ``setupper_atlas_plugin.run`` prints ``end`` at 206
    only after calling ``setup_jumbo_jobs`` at 202, which prints nothing.

    Each of *sites* is passed once entered, a raise inside it to a handler included, and a site the print holds
    (``log.debug(f"{fn()}")``) is passed before it prints.  Hand every site of the question at once: after
    ``if a: fn(1)`` / ``else: fn(2)`` each way passes one, and neither alone."""
    _one_function(printed, *sites)
    if any(site is printed for site in sites):
        return True
    func = _scope(printed)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("the flow answers from a function's entry")
    return not reaching(
        printed, [func.args], sites, entered=sites, once=once, raised=raised
    )


def together(
    printed: ast.stmt,
    site: ast.stmt,
    *,
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether one call can print *printed* and run *site*, in either order.

    Where it cannot, a call that printed it did not run *site*: below the ``return`` every way from the print
    ends at, in the other arm of an ``if`` no loop holds with it, in another arm of a pass of a loop *once* says
    went round once."""
    return runs_after(
        printed, site, once=once, printed=True, raised=raised
    ) or runs_after(site, printed, once=once, raised=raised)


def passes_after(first: ast.stmt, then: ast.stmt, *, raised: Sequence[ast.ExceptHandler] = ()) -> bool:
    """Whether every way a call goes on by after *first* passes *then* before the turn of the innermost loop around
    *first* ends -- before the call ends where no loop holds it: ``TaskCommando.runImpl`` prints ``set
    task_status=...`` after its ``tmpTaskSpec.status`` arm on every way.  A *then* outside that turn -- past the
    loop, in its ``else`` -- is passed in no turn of it.

    Read for a run that entered no handler but *raised* (none by default) and those a run at *first* entered
    (:func:`entered_at`), as a reader of a run with no other handler's mark reads it: a statement raises only into
    them (:func:`reaching`'s *raised*), and a ``raise`` statement ends its way short of *then*.  With every
    statement able to raise, almost no print would follow every way.  Where no way from *first* comes to *then* so
    read, the answer is ``False``: a pass read nowhere passes nothing for sure."""
    _one_function(first, then)
    func = _scope(first)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("the flow answers of a function's pass")
    loops = loops_around(first)
    if loops and not any(then is one or _under(then, one) for one in loops[0].body):  # type: ignore[attr-defined]
        return False
    ends = [node for node in _own(func) if isinstance(node, (ast.Return, ast.Raise))]
    held = ways_on(first, then, ends, once=loops, raised=raised)
    if held is None:
        return False
    if loops and turn_ends_short(first, then, loops[0], raised=held):
        return False
    return not reaching_end(func, [first], [then], entered=[first], once=loops, raised=held)


def turn_ends_short(first: ast.stmt, then: ast.stmt, turn: ast.AST, *, raised: Sequence[ast.ExceptHandler] = ()) -> bool:
    """Whether a way on from *first* ends *turn*'s turn short of *then*: it comes to the first statement of *turn*'s
    body again -- round its back edge, or out of the loop and in again through a loop around it -- without passing
    *then*.  The loops around *first* go round as often as they may here: the readers that go round them once see no
    end of the turn there, and where the function cannot end from *first* (a daemon's ``while True`` around it) they
    would find every statement "passed"."""
    body = getattr(turn, "body", None) or []
    return bool(body) and any(reaching_each([body[0]], [first], [then], entered=[first], raised=raised))


def ways_on(
    first: ast.stmt,
    then: ast.stmt,
    ends: Sequence[ast.AST],
    *,
    once: Sequence[ast.AST] = (),
    raised: Sequence[ast.ExceptHandler] = (),
) -> Optional[list[ast.ExceptHandler]]:
    """The handlers the ways on from *first* are read with (:func:`entered_at`), where a way on from *first* comes to
    *then* and none comes to one of *ends* (``return`` / ``raise`` statements) without passing it, the loops *once*
    gone round once; ``None`` where not.  The every-way readers' first two questions, asked in one read: a *first* no
    way so read comes to *then* from claims nothing.  A *then* that is itself one of *ends* is passed by coming to it:
    getDatasetMetaData's error print is followed by its ``return`` on every way.  Read with *raised* and the handlers
    around *first* first; only where no way from *first* comes to anything at all is it asked which other handlers a
    run at *first* entered."""
    ends = [one for one in ends if one is not then]
    held = _with(raised, handlers_around(first))
    found = reaching_each([then, *ends], [first], [then], entered=[first], once=once, raised=held)
    if not found[0] and not any(found[1:]):
        entered = entered_at(first, raised)
        if len(entered) > len(held):
            held = entered
            found = reaching_each([then, *ends], [first], [then], entered=[first], once=once, raised=held)
    return held if found[0] and not any(found[1:]) else None


def entered_at(first: ast.stmt, raised: Sequence[ast.ExceptHandler] = ()) -> list[ast.ExceptHandler]:
    """The handlers a run at *first* is read as having entered: *raised* and the ``except`` handlers whose body holds
    *first* (:func:`handlers_around`: getTasksToRefine_JEDI's 1276, in the handler of a ``try`` in another handler,
    entered both); where no run entering only those comes to *first* -- a statement after a ``try`` whose body leaves
    on every way (getLatestDBRelease's bindings after the ``try`` going on to the next turn, getFilesInDataset's
    error read after its two handlers) --, every handler of its function.  A run there entered one of them at least;
    the ways read with all of them entered hold the ways of any such run."""
    func = _scope(first)
    held = _with(raised, handlers_around(first))
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or reaching(
        first, [func.args], entered=[func.args], raised=held
    ):
        return held
    return _with(held, (one for one in _own(func) if isinstance(one, ast.ExceptHandler)))


def handlers_around(node: ast.AST) -> list[ast.ExceptHandler]:
    """The ``except`` handlers whose body holds *node* in its function, inside out: a run at *node* entered each."""
    found: list[ast.ExceptHandler] = []
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, ast.ExceptHandler):
            found.append(current)
        current = getattr(current, "parent", None)
    return found


def _with(held: Sequence[ast.ExceptHandler], more: Iterable[ast.ExceptHandler]) -> list[ast.ExceptHandler]:
    """*held* and those of *more* not among them, in order."""
    found = list(held)
    for one in more:
        if not any(one is mine for mine in found):
            found.append(one)
    return found


def turn_loops(first: ast.stmt, then: ast.stmt) -> list[ast.AST]:
    """The loops around *first* whose body holds *then* too, inside out: a way from *first* to *then* stays in one
    turn of each, and goes round any other as often as it may -- a print past the loop follows the arm's turn and
    every later one."""
    return [loop for loop in loops_around(first) if any(then is one or _under(then, one) for one in loop.body)]  # type: ignore[attr-defined]


def changed_between(first: ast.stmt, then: ast.stmt, sites: Sequence[ast.AST]) -> bool:
    """Whether one of *sites* -- statements that bind or change a value -- can run on a way from *first* to *then*,
    in one turn of each loop holding both (:func:`turn_loops`): after an arm and before a print after it.

    A site reaching *then* on a way that never ran *first* is not between them -- ``TaskCommando.runImpl``'s
    ``tmpTaskSpec.status = oldStatus`` at 181, on the way that skips the arm at 197.  A site that is the last write
    before *then* on some way and that *first* reaches is: the two ways make one."""
    _one_function(first, then)
    others = [site for site in sites if site is not first and site is not then]
    if not others:
        return False
    once = turn_loops(first, then)
    last = reaching(then, [first, *others], once=once)
    return any(site is not first and reaching(site, [first], entered=[first], once=once) for site in last)


def ruled_out_after(first: ast.stmt, then: ast.stmt) -> bool:
    """Whether a call that ran *first* cannot run *then* after it in the same turn of each loop around *first* that
    holds *then* (:func:`turn_loops`), by the values *first*'s way gives: a test on *then*'s way reads a name that
    holds one literal where *first* runs (:func:`pathcond.held_at`), nothing binds it again on a way from *first* to
    *then* in that turn, and the literal decides the test against *then* (:func:`pathcond.ruled_out_at`).

    ``reactivatePendingTasks_JEDI``'s ``sql = sqlTU`` arm runs with the ``timeoutFlag = False`` its turn starts
    with, so ``if timeoutFlag:`` keeps it from the ``timeout`` print after the run, which its ``sqlTO`` arm, beside
    ``timeoutFlag = True``, reaches.  False where no test is so decided: a test on a value computed, or on a name
    bound to different literals on the ways to *first*, rules on nothing."""
    _one_function(first, then)
    func = _scope(first)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    once = turn_loops(first, then)
    names = sorted(
        {node.id for test in pathcond.tests_on(then, func) for node in ast.walk(test) if isinstance(node, ast.Name)}
    )
    for name in names:
        held = pathcond.held_at(func, name, first)
        if held.kind != pathcond.HELD_CONSTANT:
            continue
        # A parameter is bound as the call starts, before any turn.
        sites = [
            one.site if isinstance(one.site, (ast.stmt, ast.ExceptHandler)) else pathcond.site_of(one.site)
            for one in pathcond.bindings(func, name)
            if not one.nested and not isinstance(one.site, ast.arg)
        ]
        if any(
            reaching(site, [first], entered=[first], once=once) and reaching(then, [site], once=once)
            for site in sites
        ):
            continue
        if pathcond.ruled_out_at(then, func, name, held.value):
            return True
    return False


class Carried(NamedTuple):
    """One binding of a flag that sends an exit's guard to the exit (:func:`carried`), and the prints of the question
    that say the way through it, in source order: none where the exit is silent on that way."""

    binding: ast.stmt
    prints: list[ast.stmt]


def carried(exit_: ast.stmt, prints: Sequence[ast.stmt]) -> list[Carried]:
    """The bindings of a flag that carry a run to *exit_*, each with the prints of *prints* that say why.

    The exit's guard is the innermost ``if`` holding it in its loop, or in its function outside one.  A name the
    guard tests is a flag the call carries when every binding of it reaching the test gives it a literal; each
    binding whose literal sends the test to the exit is one way the exit is taken.  A print says that way when (i) a
    call passing the binding on to the exit has printed it: it stands before the binding in the binding's own
    block, or every way from the binding to the exit, the flag not bound again, passes it; and (ii) no binding whose
    literal keeps the run from the exit can run after it and before the test in the turn of each loop holding both
    -- a print beside a flag's default, ``is_ok = False`` before a retry loop that sets it ``True``, says nothing of
    why the flag stayed.  ``ActivatorWithRuleThr.run`` binds ``allOK = False`` at 962 and prints ``... is missing
    with rule`` at 963 before leaving its loop over the job's files; ``if not allOK: continue`` at 965 drops the job
    from the turn of the loop over the jobs, which binds ``allOK = True`` at 937 before 962 on every way.

    Empty where the guard tests no such flag: a name a computed value reaches, a test the literals do not settle."""
    _one_function(exit_, *prints)
    func = _scope(exit_)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    guard, taken = _guard(exit_)
    if guard is None:
        return []
    for name in sorted({node.id for node in ast.walk(guard.test) if isinstance(node, ast.Name)}):
        bound = [one for one in pathcond.bindings(func, name) if not one.nested]
        sites = [one.site for one in bound]
        reached = sorted(reaching(guard, sites), key=lambda site: (site.lineno, site.col_offset))  # type: ignore[attr-defined]
        literals: list[tuple[ast.stmt, object]] = []
        for site in reached:
            binding = next(one for one in bound if one.site is site)
            if (
                binding.kind not in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED)
                or binding.slot is not None
                or not isinstance(binding.value, ast.Constant)
                or not isinstance(site, ast.stmt)
            ):
                break
            literals.append((site, binding.value.value))
        else:
            if not literals:
                continue
            sends = [(site, pathcond.decided(guard.test, {name: value})) for site, value in literals]
            if any(result is pathcond.UNDECIDED for _, result in sends):
                return []
            keeps = [site for site, result in sends if result is not taken]
            return [
                Carried(site, _saying(site, exit_, guard, prints, [one for one in sites if one is not site], keeps))
                for site, result in sends
                if result is taken
            ]
    return []


def _guard(exit_: ast.stmt) -> tuple[Optional[ast.If], bool]:
    """The innermost ``if`` holding *exit_* below its loop or function, and whether *exit_* is in its body."""
    child: ast.AST = exit_
    current = getattr(exit_, "parent", None)
    while current is not None and not isinstance(current, (ast.For, ast.AsyncFor, ast.While, *_SCOPES)):
        if isinstance(current, ast.If):
            return current, any(one is child for one in current.body)
        child, current = current, getattr(current, "parent", None)
    return None, False


def _saying(
    binding: ast.stmt,
    exit_: ast.stmt,
    guard: ast.If,
    prints: Sequence[ast.stmt],
    others: Sequence[ast.AST],
    keeps: Sequence[ast.stmt],
) -> list[ast.stmt]:
    """Of *prints*, those that say the way through the flag's *binding* to *exit_* (:func:`carried`'s (i) and (ii))."""
    block = _block_of(binding)
    earlier = block[: next(index for index, one in enumerate(block) if one is binding)]
    once = turn_loops(binding, exit_)
    said = []
    for printed in prints:
        if not any(printed is one for one in earlier) and reaching(
            exit_, [binding], [printed, *others], once=once
        ):
            continue
        turn = turn_loops(printed, guard)
        if any(reaching(keep, [printed], once=turn) and reaching(guard, [keep], once=turn) for keep in keeps):
            continue
        said.append(printed)
    return said


def _block_of(statement: ast.stmt) -> list[ast.stmt]:
    """The statement list holding *statement*: a body, an ``else``, a ``finally``, a handler's body."""
    parent = getattr(statement, "parent", None)
    for field in ("body", "orelse", "finalbody"):
        block = getattr(parent, field, None)
        if isinstance(block, list) and any(one is statement for one in block):
            return block
    return [statement]


def printed_before(
    first: ast.stmt, then: ast.stmt, *, raised: Optional[Sequence[ast.ExceptHandler]] = None
) -> bool:
    """Whether every way of one call from its entry to the print *then*, on which the logger *then* prints through is
    bound there, passes the print *first* printed -- so a pass that printed *then* printed *first* before it.

    A logger the function binds counts only ways through one of its bindings: on any other way reading it raises and
    *then* prints nothing.  ``AtlasAnalWatchDog.doForPreStaging`` binds ``tmpLog`` at 135 inside its ``try`` and prints
    ``start`` at 136; its handler prints through ``tmpLog`` at 296.  A raise before 135 reaches 296 with ``tmpLog``
    unbound: no way of it.  A raise of 136 itself does reach 296 bound, so 136 comes before 296 only for a run that
    shows no handler's mark (*raised* ``[]``), not where every statement may raise (None) or the run shows the
    handler (``[handler]``).  A logger the call is handed, an attribute's or a global's, is bound from the entry."""
    _one_function(first, then)
    if first is then:
        return True
    func = _scope(first)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("the flow answers from a function's entry")
    sites = _logger_bindings(func, then)
    if sites is None:
        return not reaching(then, [func.args], [first], raised=raised)
    # The last binding before *then* on a way that does not print *first*, and a way from the entry to it that does
    # not either: together one way.
    return not any(
        reaching(site, [func.args], [first], raised=raised) for site in reaching(then, sites, [first], raised=raised)
    )


def entry_print(
    prints: Sequence[ast.stmt], *, raised: Optional[Sequence[ast.ExceptHandler]] = None
) -> Optional[ast.stmt]:
    """Of *prints* -- one function's prints through one logger (:func:`logger_groups`) -- the one every other is
    printed after on every way (:func:`printed_before`): each pass prints it once, before the others, so a run under
    a mark many passes share is cut at its records.  None where none is, or one print is all."""
    if len(prints) < 2:
        return None
    for one in sorted(prints, key=lambda statement: (statement.lineno, statement.col_offset)):
        if all(other is one or printed_before(one, other, raised=raised) for other in prints):
            return one
    return None


def logger_groups(prints: Sequence[ast.stmt]) -> list[list[ast.stmt]]:
    """*prints* of one function by the logger each prints through, in order of their first print: a logger the
    function binds by what the bindings reaching the print make it (:func:`_made_by`) -- ``JobGenerator.runImpl``
    binds ``tmpLog`` at 602 for its ``submitted`` line and again at 622 for each input chunk's mark: two loggers --,
    any other by its spelling (``self.logger``)."""
    groups: dict[object, list[ast.stmt]] = {}
    for one in prints:
        receiver = _receiver(one)
        func = _scope(one)
        sites = (
            _logger_bindings(func, one)
            if receiver is not None and isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef))
            else None
        )
        if sites is None:
            key: object = ("spelled", ast.unparse(receiver) if receiver is not None else "")
        else:
            key = ("bound", frozenset(_made_by(site) for site in reaching(one, sites)))
        groups.setdefault(key, []).append(one)
    return list(groups.values())


def _made_by(site: ast.AST) -> object:
    """What a binding of a logger makes it: the value's text for an assignment -- ``main_log = get_logger()`` bound
    again at the end of ``master.main`` is the same logger --, else the binding itself."""
    value = getattr(site, "value", None)
    if isinstance(site, (ast.Assign, ast.AnnAssign)) and value is not None:
        return ast.unparse(value)
    return id(site)


def _receiver(printed: ast.stmt) -> Optional[ast.expr]:
    """The logger *printed* calls a method of: ``tmpLog`` of ``tmpLog.debug(...)``."""
    value = getattr(printed, "value", None)
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
        return value.func.value
    return None


def _logger_bindings(func: ast.AST, printed: ast.stmt) -> Optional[list[ast.AST]]:
    """Where the name *printed*'s logger is bound in *func* -- the entry too, for a parameter -- or None where it is
    no name *func* binds (an attribute, a global): bound from the entry."""
    receiver = _receiver(printed)
    if not isinstance(receiver, ast.Name):
        return None
    sites: list[ast.AST] = []
    for binding in pathcond.bindings(func, receiver.id):
        if binding.nested:
            continue
        if isinstance(binding.site, ast.arg):
            sites.append(func.args)  # type: ignore[attr-defined]
        elif isinstance(binding.site, (ast.stmt, ast.ExceptHandler)):
            sites.append(binding.site)
        else:
            sites.append(pathcond.site_of(binding.site))
    return sites or None


def ends_after(
    first: ast.stmt | ast.arguments,
    stops: Sequence[ast.stmt] = (),
    *,
    passed: Sequence[ast.stmt] = (),
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> bool:
    """Whether one call can end its pass after the print *first* -- print *first* again, or run off the end of
    the function -- with none of *stops* (prints, passed once they printed) or *passed* (statements, passed once
    entered) on the way.  *first* the function's parameters (its ``args``) asks from the call's entry.

    A reader that cuts a run at each record of a print every pass starts with reads a pass as running to the
    next one, and chooses the way it went among *passed* -- arms, the function's own ``return`` statements; a
    way that ends past all of them is one more.  ``check_output_file_metadata`` leaves by a ``return`` or after
    its loop over the files with none taken, and no print is on every way there.  A ``return`` and a raise out
    of the function are not its end: the reader asks of them as statements."""
    _one_function(first, *stops, *passed)
    func = _scope(first)
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("the flow answers of a function's pass")
    killers = [*(stop for stop in stops if stop is not first), *passed]
    if isinstance(first, ast.stmt) and reaching(
        first, [first], killers, entered=passed, once=once, raised=raised
    ):
        return True
    return bool(
        reaching_end(func, [first], killers, entered=passed, once=once, raised=raised)
    )


def kept_from(
    exit_: ast.Return | ast.Raise | ast.Continue | ast.Break,
    statements: Sequence[ast.stmt],
    over: Optional[ast.AST] = None,
) -> list[ast.stmt]:
    """Of *statements*, the ones a run leaving by *exit_* can no longer reach and could have reached had it gone on
    past it as a ``pass``, in the order given: what the exit keeps the run from.

    A ``return`` or a raise ends the call's pass: a ``finally`` it runs and a handler catching the raise -- and what
    follows them -- are still reached.  A ``continue`` or a ``break`` ends one turn of its loop: the loop and every
    loop around it are read as gone round once, and only statements in the loop's body or ``else`` count (a
    ``break`` keeps the run from the ``else``; a ``continue`` does not).  So ``getTasksToBeFinished_JEDI``'s
    ``continue`` at 1667 keeps a run from the turn's writes at 1673, 1676 and 1690, and its ``raise`` at 1666,
    caught by the ``except`` around the loop that returns, from the count print at 1717 after the loop.

    *over*, a loop whose body holds *exit_*, asks the same over one turn of it, whatever the exit: that loop and
    every loop around it gone round once, every loop inside it as often as it may, and only statements in its body
    or ``else`` counted.  ``TaskCommandoThread.runImpl``'s ``break`` at 211, over a turn of the ``for`` at 123 around
    its own loop, keeps a run from the arms another turn of its own loop reaches.

    The flow is path-insensitive on both sides: a statement only an impossible way after the exit reaches is read as
    reached, so an answer may leave out what the exit does keep the run from; and one only an impossible way past the
    exit reaches is read as reachable, so an answer may hold what no run going on past it could reach."""
    _one_function(exit_, *statements)
    once: list[ast.AST] = []
    asked = list(statements)
    loops = loops_around(exit_)
    if over is None and isinstance(exit_, (ast.Continue, ast.Break)):
        if not loops:
            return []
        over = loops[0]
    if over is not None:
        index = next((number for number, loop in enumerate(loops) if loop is over), None)
        if index is None:
            raise ValueError(f"line {getattr(over, 'lineno', '?')} is no loop whose body holds the exit")
        once = loops[index:]
        asked = [statement for statement in statements if _under(statement, over)]
    if not asked:
        return []
    after = reaching_each(asked, [exit_], entered=[exit_], once=once)
    passing = reaching_each(asked, [exit_], entered=[exit_], once=once, passing=[exit_])
    return [statement for statement, left, went in zip(asked, after, passing, strict=True) if went and not left]


def loops_around(node: ast.AST) -> list[ast.AST]:
    """The loops whose body holds *node* in its function, inside out: a ``continue`` or ``break`` in a loop's
    ``else`` is the loop around it's."""
    found: list[ast.AST] = []
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, (ast.For, ast.AsyncFor, ast.While)) and any(one is child for one in current.body):
            found.append(current)
        child, current = current, getattr(current, "parent", None)
    return found


def _under(node: ast.AST, ancestor: ast.AST) -> bool:
    current = getattr(node, "parent", None)
    while current is not None:
        if current is ancestor:
            return True
        current = getattr(current, "parent", None)
    return False


# -- the premise: no with goes on past a raise in its body ------------------------------------------------------ #


def _own(node: ast.AST) -> Iterator[ast.AST]:
    """``ast.walk`` below *node* that does not go into a nested function, class or lambda."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        one = stack.pop()
        yield one
        if not isinstance(one, _NESTED):
            stack.extend(ast.iter_child_nodes(one))


def _always_raises(block: list[ast.stmt]) -> bool:
    if not block:
        return False
    last = block[-1]
    if isinstance(last, ast.Raise):
        return True
    return (
        isinstance(last, ast.If)
        and _always_raises(last.body)
        and _always_raises(last.orelse)
    )


def _swallows_around_yield(func: ast.AST) -> Optional[int]:
    """The line where a ``contextmanager`` function may swallow what its ``with`` body raised: a handler around
    its ``yield`` that may end without raising, or a ``return`` in a ``finally`` around it."""
    for node in _own(func):
        if not isinstance(node, ast.Try) or not any(
            isinstance(one, (ast.Yield, ast.YieldFrom))
            for part in node.body
            for one in [part, *_own(part)]
        ):
            continue
        for handler in node.handlers:
            if not _always_raises(handler.body):
                return handler.lineno
        for part in node.finalbody:
            for one in [part, *_own(part)]:
                if isinstance(one, ast.Return):
                    return one.lineno
    return None


def _exit_swallows(method: ast.AST) -> Optional[int]:
    """The line of a ``return`` of an ``__exit__`` that may hand back what is not None or False."""
    for node in _own(method):
        if isinstance(node, ast.Return) and node.value is not None:
            if not (
                isinstance(node.value, ast.Constant)
                and node.value.value in (None, False)
            ):
                return node.lineno
    return None


def swallowing_managers(
    modules: Iterable[tuple[str, ast.AST]],
) -> tuple[int, list[SwallowingManager]]:
    """``(read, swallowing)``: how many context managers *modules* (each its path and tree) define or name, and
    those that may swallow what a ``with`` body raised -- the flow's stated limit, checked over the corpus.

    A manager from outside the corpus is read as not swallowing, ``contextlib.suppress`` aside."""
    read = 0
    found: list[SwallowingManager] = []
    for path, tree in modules:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = {ast.unparse(one).split(".")[-1] for one in node.decorator_list}
                if names & {"contextmanager", "asynccontextmanager"}:
                    read += 1
                    line = _swallows_around_yield(node)
                    if line is not None:
                        found.append(
                            SwallowingManager(
                                file=path,
                                line=line,
                                name=node.name,
                                kind=SWALLOW_CONTEXTMANAGER,
                            )
                        )
            elif isinstance(node, ast.ClassDef):
                for method in node.body:
                    if isinstance(
                        method, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and method.name in (
                        "__exit__",
                        "__aexit__",
                    ):
                        read += 1
                        line = _exit_swallows(method)
                        if line is not None:
                            found.append(
                                SwallowingManager(
                                    file=path,
                                    line=line,
                                    name=f"{node.name}.{method.name}",
                                    kind=SWALLOW_EXIT,
                                )
                            )
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    expression = item.context_expr
                    called = (
                        expression.func
                        if isinstance(expression, ast.Call)
                        else expression
                    )
                    if ast.unparse(called).split(".")[-1] == "suppress":
                        read += 1
                        found.append(
                            SwallowingManager(
                                file=path,
                                line=node.lineno,
                                name=ast.unparse(expression)[:80],
                                kind=SWALLOW_SUPPRESS,
                            )
                        )
    return read, found
