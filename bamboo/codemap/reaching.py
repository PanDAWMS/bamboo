"""Which writes can be what a statement reads: reaching definitions, one variable at a time.

The question every reader of a local asks -- the walk explaining a name, the
SQL slice asking which bind a run takes, the crossing asking whether the rows
that arrived are still in the name a call takes -- is the same one: of these
writes, which can still be what this statement reads?  It is answered here by
following the function's structure, the way it runs.

**Why structure and not a comparison of two writes.**  The rule this replaces
cancelled a write when a later one sat between it and the read, under no loop
the read was outside of and under no condition the read was not under.  Each
clause was a correct observation and the sum was wrong in both directions.
Over every read of a name with two or more writes in the corpus:

* It kept writes that cannot be read.  The loop's way round was invisible to
  it -- a write at the foot of a body reaching the head with the overwrite at
  the head in between -- and so were branches that cover the read between
  them (``if``/``else`` both assigning, an ``elif`` chain ending in
  ``return``).  24,898 and 344 (read, write) pairs, and noise in one walk in
  five.
* It dropped writes that can be.  ``retVal = False; try: ...; retVal = True;
  except: return retVal`` answered ``True`` on the path where the ``try``
  failed; ``match`` cases cancelled one another; a test spelt the same as an
  earlier one, on a name rebound in between, was read as the same condition
  (``JobSplitter.doSplit``'s ``maxSize``, ``getOriginalConsumers`` deciding
  which table to read).  50 pairs, wrong answers in 183 walks.

**What it gives up.**  The flow is path-insensitive: every branch both ways,
every loop any number of times, including none.  The old rule knew that two
``if taskSpec.useHS06():`` on an unchanged ``taskSpec`` take the same arm, and
this does not -- 31 pairs where a value is offered that only an impossible
path delivers.  That is the safe side: a value offered in excess is one a
later step can rule out, and a value dropped is one nothing brings back.  The
loop that runs no times is real Python (``i = -1; for i in items: ...; use(i)``)
and stays -- except a ``for`` over a list or tuple literal with an element and
no ``*``, which runs at least once: ``reserve_old_attributes`` resets each of
nine names it spells, and the way past the loop with none reset is not one.
And a ``for`` over ``range(1)``, or ``range(n)`` with ``n`` a name its scope
binds only to the literal ``1``, runs exactly once, with no way round:
``updateJobStatus``'s ``nTry = 1; for iTry in range(nTry):`` tries once, and
the bind map its corrupted-files arm fills is not read by a next try's write.
:func:`pathcond.can_reach` still filters the answer by the conditions on the
write and the read, as before.

**One variable at a time, and the caller says what it is.**  The writes are
handed in, not found: a name's assignments, a map's key, the names a row
arrived in.  So a statement either is one of them or is not, and the state is
which of them can be live -- a set of bits.  Two conventions carry over from
the old rule because they are about the reader, not the flow:

* ``x += y`` keeps what was there (it gens and kills nothing).
  :func:`pathcond.assigned_expressions` returns the right-hand side alone, so
  the walk can only reconstruct ``x`` as "the earlier writes, and this"; read
  as an overwrite, ``copyArchive.py``'s holding limit came out as sixty
  minutes and two SQL strings built with ``+=`` lost their ``SELECT``.
  ``x = f(x)`` does overwrite: once it has run, it is the whole answer.
  Handed in as a killer, a ``+=`` kills like any killer: a reader asking
  where a literal goes as itself (:func:`pathcond.replacements`) knows that
  past a ``+=`` it surely meets, the name holds another value.
* *rereads* are writes the caller knows keep what was there and a statement
  cannot show -- ``keyList.add(tmpKey)``, ``varMap[":diag"] = trunc(varMap[":diag"])``.

**Exceptions.**  The state at the entry of every statement that can raise
flows to the handlers of the ``try`` around it, and on outwards unless one
catches everything.  ``try: nRanges = int(nRanges) / except: nRanges = 8``
is two answers, not "always eight".  ``finally`` runs on every way out --
normal, raised, returned, broken -- and each continues where it was going.
``except ... as e`` unbinds ``e`` at the handler's end, as Python does.

Not modelled: a ``with`` that swallows an exception, a call that never
returns, a generator's suspension, ``global``/``nonlocal``.  The first is
watched: the build lists each context manager of the corpus that may
swallow (:func:`bamboo.codemap.panda.flow.swallowing_managers`), and the
``with-exits-are-read`` gate fails on one.
"""

from __future__ import annotations

import ast
from collections import OrderedDict
from typing import Collection, Iterator, Optional, Sequence

from bamboo.codemap import callfacts
from bamboo.codemap.astwalk import walk

#: The nodes whose body is a scope of its own.
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)

#: Expression nodes that cannot raise on their own.
_SAFE = (
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Del,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.expr_context,
    ast.Starred,
)

#: Statements that can raise whatever they hold.
_RAISING = (ast.Raise, ast.Assert, ast.Delete, ast.Import, ast.ImportFrom)

_CATCH_ALL = callfacts.CATCH_ALL

#: How many site sets a scope keeps flows for.
_KEPT = 32


def reaching(
    target: ast.AST,
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST] = (),
    rereads: Sequence[ast.AST] = (),
    *,
    entered: Sequence[ast.AST] = (),
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
    passing: Sequence[ast.stmt] = (),
) -> list[ast.AST]:
    """Of *sites*, the writes that can be what *target* reads, in the order given.

    *sites* and *killers* are writes to one variable: statements, or the
    ``ExceptHandler`` for ``except ... as``.  A killer overwrites like any
    other write and is never an answer -- the walk passes the writes outside
    the stretch it owns that way, since they still ran.  *rereads* add to the
    variable and kill nothing, as ``x += y`` does.

    Where a site writes is decided by what it is: a ``for`` at the top of
    each pass, a ``with`` or a handler on entering its body, a ``while`` or
    ``if`` holding ``:=`` at its test, a ``match`` on entering a case, any
    other statement once it has run -- and the function's parameter list
    (its ``args``) on entry, where the call hands the parameters their
    values.  So a parameter rebound on some paths only comes back beside
    the rebinding: ``if days is None: days = 3`` leaves both.  A ``:=``
    handed in as itself, the expression :func:`pathcond.bindings` names,
    writes where the statement holding it does, and comes back as itself.

    The scope is the one *target* is in.  A write inside a nested function is
    to another variable and reaches nothing here.  If no write is in this
    scope, the name is one an enclosing scope binds, read whenever this one
    runs, and every enclosing write comes back.

    Two readers of where control goes rather than what a statement wrote
    (:mod:`bamboo.codemap.panda.flow`) hand two more.  *entered* are writes
    among *sites* and *killers* that happen as their statement is entered:
    before it can raise, and a loop's before its first pass.  *once* are
    loops a run went round exactly once, read as a ``for`` over ``range(1)``
    is.

    *raised* is a third: the handlers a run's marks show it entered.  Handed
    them, a statement raises by where it is, not by what it holds -- any
    statement of a ``try`` body holding one of them, unless a catch-all
    handler not among them is met first (:func:`catching_try`) -- and only
    those handlers are entered; a raise out of the scope is not read.  None
    reads every expression but a literal, a name or a display of them as
    able to raise (:func:`may_raise`).

    *passing* are a fourth, for a reader asking where a run would have gone had it not left: ``return``,
    ``raise``, ``continue`` and ``break`` statements read as a ``pass`` -- the run goes on to the next statement,
    raising nothing (:func:`bamboo.codemap.panda.flow.kept_from`).
    """
    return reaching_each(
        [target], sites, killers, rereads, entered=entered, once=once, raised=raised, passing=passing
    )[0]


def reaching_each(
    targets: Sequence[ast.AST],
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST] = (),
    rereads: Sequence[ast.AST] = (),
    *,
    entered: Sequence[ast.AST] = (),
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
    passing: Sequence[ast.stmt] = (),
) -> list[list[ast.AST]]:
    """:func:`reaching` for each of *targets*, the writes read once per scope: what a reader asking of many
    statements with the same writes asks."""
    found: list[list[ast.AST]] = []
    read: dict[int, Optional[tuple[_Flow, dict[int, int]]]] = {}
    for target in targets:
        scope = _scope_of(target)
        if scope is None:
            found.append(list(sites))
            continue
        statement = (
            target
            if isinstance(target, (ast.stmt, ast.ExceptHandler))
            else _statement_of(target)
        )
        if statement is None:
            found.append(list(sites))
            continue
        if id(scope) not in read:
            read[id(scope)] = _writes(scope, sites, killers, rereads, entered, once, raised, passing)
        held = read[id(scope)]
        if held is None:
            found.append([site for site in sites if _encloses(_scope_of(site), scope)])
            continue
        flow, bits = held
        state = flow.entry.get(id(statement))
        found.append(
            [site for site in sites if state and state & bits.get(id(_placed(site)), 0)]
        )
    return found


def reaching_from(start: ast.AST, target: ast.AST, sites: Sequence[ast.AST]) -> list[ast.AST]:
    """Of *sites*, the writes that can be what *target* reads on a way from the statement *start* within one turn of
    each loop holding both -- *start* first where such a way runs none of them: :func:`reaching` with *start* read as
    a write too, kept where *start* reaches it with the loops' heads ending the turn.  A count read after the run it
    counts (:func:`bamboo.codemap.panda.rowcounts.tests_from`); a value an arm binds, read at a test after it."""
    loops = [
        one
        for one in _ancestors(start)
        if isinstance(one, (ast.For, ast.AsyncFor, ast.While)) and any(up is one for up in _ancestors(target))
    ]
    found: list[ast.AST] = []
    for site in reaching(target, [start, *sites], loops):
        if site is start:
            if not any(one is start for one in found):
                found.insert(0, start)
        elif reaching(site, [start], loops, entered=[start]):
            found.append(site)
    return found


def _ancestors(node: ast.AST) -> Iterator[ast.AST]:
    current = getattr(node, "parent", None)
    while current is not None:
        yield current
        current = getattr(current, "parent", None)


def _placed(node: ast.AST) -> ast.AST:
    """Where a write sits in the flow: a ``:=`` at the statement holding it, any other write as itself."""
    if isinstance(node, ast.NamedExpr):
        return _statement_of(node) or node
    return node


#: The flows :func:`_writes` read last, by what it was asked: readers ask one scope with the same writes again and
#: again (a build asks some 1.3 million times for some 90 thousand flows).  Keyed by the nodes themselves, so a
#: node's id is never taken for another's, and bounded, so a long run does not hold every tree it read.  A flow
#: is only read once made.
_FLOWS: OrderedDict[tuple, Optional[tuple[_Flow, dict[int, int]]]] = OrderedDict()
_FLOWS_KEPT = 8192


def _writes(
    scope: ast.AST,
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST],
    rereads: Sequence[ast.AST],
    entered: Sequence[ast.AST] = (),
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
    passing: Sequence[ast.stmt] = (),
) -> Optional[tuple[_Flow, dict[int, int]]]:
    """The flow of *scope* for these writes, and each write's bit; None where none is the scope's own.  Read once
    while kept (:data:`_FLOWS`)."""
    key = (
        scope,
        tuple(sites),
        tuple(killers),
        tuple(rereads),
        tuple(entered),
        tuple(once),
        None if raised is None else tuple(raised),
        tuple(passing),
    )
    if key in _FLOWS:
        _FLOWS.move_to_end(key)
        return _FLOWS[key]
    held = _writes_read(scope, sites, killers, rereads, entered, once, raised, passing)
    _FLOWS[key] = held
    if len(_FLOWS) > _FLOWS_KEPT:
        _FLOWS.popitem(last=False)
    return held


def _writes_read(
    scope: ast.AST,
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST],
    rereads: Sequence[ast.AST],
    entered: Sequence[ast.AST],
    once: Sequence[ast.AST],
    raised: Optional[Sequence[ast.ExceptHandler]],
    passing: Sequence[ast.stmt],
) -> Optional[tuple[_Flow, dict[int, int]]]:
    own = [_placed(node) for node in (*sites, *killers) if _scope_of(node) is scope]
    if not own:
        return None
    again = {id(_placed(node)) for node in rereads if _scope_of(node) is scope}
    ids = sorted({id(node) for node in own} | again)
    bits = {key: 1 << index for index, key in enumerate(ids)}
    # A ``+=`` handed in as a killer kills, as every killer does: the caller
    # knows the value goes no further as itself.
    killed = {id(_placed(node)) for node in killers} - again
    keeps = 0
    for node in own:
        adds = isinstance(node, ast.AugAssign) and id(node) not in killed
        if adds or id(node) in again:
            keeps |= bits[id(node)]
    for key in again:
        keeps |= bits[key]
    on_entry = frozenset(id(_placed(node)) for node in entered if id(_placed(node)) in bits)
    entered_handlers = None if raised is None else frozenset(id(node) for node in raised)
    return (
        _flow(
            scope,
            bits,
            keeps,
            on_entry,
            frozenset(id(node) for node in once),
            entered_handlers,
            frozenset(id(node) for node in passing),
        ),
        bits,
    )


def reaching_exit(
    scope: ast.AST,
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST] = (),
    rereads: Sequence[ast.AST] = (),
) -> list[ast.AST]:
    """Of *sites*, the writes that can be live where *scope* returns normally: at a ``return``, or off its end.

    As :func:`reaching` reads them, a function's own.  A raise out of the
    function is not a normal return: the caller goes on from there only
    through a handler of its own, which its flow reads from the state before
    the call.
    """
    held = _writes(scope, sites, killers, rereads)
    if held is None:
        return []
    flow, bits = held
    state = flow.exit
    if not state:
        return []
    return [site for site in sites if state & bits.get(id(_placed(site)), 0)]


def reaching_end(
    scope: ast.AST,
    sites: Sequence[ast.AST],
    killers: Sequence[ast.AST] = (),
    rereads: Sequence[ast.AST] = (),
    *,
    entered: Sequence[ast.AST] = (),
    once: Sequence[ast.AST] = (),
    raised: Optional[Sequence[ast.ExceptHandler]] = None,
) -> list[ast.AST]:
    """Of *sites*, the writes that can be live where *scope*'s body runs off its end: not at a ``return``, not by
    a raise.  The rest as :func:`reaching` reads them.

    A reader of where control goes asks it (:func:`bamboo.codemap.panda.flow.ends_after`): a call that ends
    there took none of the function's ``return`` statements it may be choosing among.
    """
    held = _writes(scope, sites, killers, rereads, entered, once, raised)
    if held is None:
        return []
    flow, bits = held
    state = flow.end
    if not state:
        return []
    return [site for site in sites if state & bits.get(id(_placed(site)), 0)]


def _scope_of(node: ast.AST) -> Optional[ast.AST]:
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        current = getattr(current, "parent", None)
    return current


def _encloses(outer: Optional[ast.AST], scope: ast.AST) -> bool:
    current: Optional[ast.AST] = scope
    while current is not None:
        if current is outer:
            return True
        current = getattr(current, "parent", None)
    return False


def _statement_of(node: ast.AST) -> Optional[ast.AST]:
    current: Optional[ast.AST] = node
    while current is not None and not isinstance(current, ast.stmt):
        current = getattr(current, "parent", None)
    return current


def _flow(
    scope: ast.AST,
    bits: dict[int, int],
    keeps: int,
    entered: frozenset[int] = frozenset(),
    once: frozenset[int] = frozenset(),
    raised: Optional[frozenset[int]] = None,
    passing: frozenset[int] = frozenset(),
) -> _Flow:
    """The flow for this set of writes, kept on the scope -- by everything that makes it, *passing* too.

    The walk asks about one name from every statement that reads it, the SQL
    slice about one key from every run, so the same writes come back with a
    new target many times.
    """
    held: Optional[dict[tuple, _Flow]] = getattr(
        scope, "_reaching_flows", None
    )
    if held is None:
        held = {}
        scope._reaching_flows = held  # type: ignore[attr-defined]
    key = (tuple(bits), keeps, entered, once, raised, passing)
    flow = held.get(key)
    if flow is None:
        if len(held) >= _KEPT:
            del held[next(iter(held))]
        flow = held[key] = _Flow(scope, bits, keeps, entered, once, raised, passing)
    return flow


def _join(one: Optional[int], other: Optional[int]) -> Optional[int]:
    if one is None:
        return other
    if other is None:
        return one
    return one | other


def _own_expressions(statement: ast.AST) -> list[ast.AST]:
    """The expression nodes *statement* evaluates itself -- not its blocks, not a nested scope."""
    found: list[ast.AST] = []
    stack = [
        child
        for child in ast.iter_child_nodes(statement)
        if not isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
    ]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Lambda):
            continue
        found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _unpacks(statement: ast.AST) -> bool:
    """Whether *statement* binds by unpacking, which raises on a wrong length or type."""
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif isinstance(statement, (ast.For, ast.AsyncFor)):
        targets = [statement.target]
    elif isinstance(statement, (ast.With, ast.AsyncWith)):
        targets = [
            item.optional_vars
            for item in statement.items
            if item.optional_vars is not None
        ]
    else:
        return False
    return any(isinstance(target, (ast.Tuple, ast.List)) for target in targets)


def _raises(statement: ast.AST) -> bool:
    """Whether *statement* can raise before it is done -- its own expressions, not its blocks."""
    held = getattr(statement, "_reaching_raises", None)
    if held is None:
        held = (
            isinstance(statement, _RAISING)
            or _unpacks(statement)
            or any(not isinstance(node, _SAFE) for node in _own_expressions(statement))
        )
        statement._reaching_raises = held  # type: ignore[attr-defined]
    return held


def may_raise(node: ast.AST) -> bool:
    """Whether *node* can raise before it is done, as this flow reads exceptions: a statement by its own
    expressions, not its blocks -- a ``raise``, ``assert``, ``del`` or ``import``, an unpacking, any expression
    but a literal, a name or a display of them --, an expression by any part of it.  The walker forks the
    ways out of its paths by it."""
    if isinstance(node, ast.stmt):
        return _raises(node)
    stack = [node]
    while stack:
        here = stack.pop()
        if isinstance(here, ast.Lambda):
            continue
        if not isinstance(here, _SAFE):
            return True
        stack.extend(ast.iter_child_nodes(here))
    return False


def _runs_once(node: ast.For | ast.AsyncFor) -> bool:
    """Whether the loop runs at least once: over a list or tuple literal with an element and no ``*``."""
    items = node.iter
    return (
        isinstance(items, (ast.List, ast.Tuple))
        and bool(items.elts)
        and not any(isinstance(one, ast.Starred) for one in items.elts)
    )


def _runs_exactly_once(node: ast.For | ast.AsyncFor) -> bool:
    """Whether the loop runs its body exactly once: over ``range(1)``, or ``range(n)`` with *n* a name its scope
    binds only to the literal ``1`` -- and ``range`` not one the scope binds."""
    held = getattr(node, "_reaching_once", None)
    if held is None:
        items = node.iter
        scope = _scope_of(node)
        held = (
            scope is not None
            and isinstance(items, ast.Call)
            and isinstance(items.func, ast.Name)
            and items.func.id == "range"
            and len(items.args) == 1
            and not items.keywords
            and not _binds(scope, "range")
            and (
                _is_one(items.args[0])
                or (
                    isinstance(items.args[0], ast.Name)
                    and _bound_only_to_one(scope, items.args[0].id)
                )
            )
        )
        node._reaching_once = held  # type: ignore[union-attr]
    return held


def _is_one(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant) and type(node.value) is int and node.value == 1
    )


def _bound_only_to_one(scope: ast.AST, name: str) -> bool:
    """Whether *scope* binds *name*, and only by plain assignments of the literal ``1`` -- in its nested scopes
    neither, nor declared global or nonlocal."""
    allowed = {
        id(one)
        for node in walk(scope)
        if isinstance(node, ast.Assign) and _is_one(node.value)
        for one in node.targets
        if isinstance(one, ast.Name) and one.id == name
    }
    return bool(allowed) and not _binds(scope, name, allowed)


def bound_once(scope: ast.AST, name: str) -> bool:
    """Whether *scope* binds *name* at one place only, its nested scopes counted -- a parameter, an assignment's or a
    loop's target, an ``except`` or ``with`` name, an import, a ``global`` or ``nonlocal`` saying it is bound
    elsewhere: within one run of that place the name holds one value."""
    found = _binders(scope, name)
    return next(found, None) is not None and next(found, None) is None


def _binds(
    scope: ast.AST, name: str, allowed: frozenset[int] | set[int] = frozenset()
) -> bool:
    """Whether anything inside *scope* -- its nested scopes too -- binds *name*, besides the nodes in *allowed*."""
    return any(id(node) not in allowed for node in _binders(scope, name))


def _binders(scope: ast.AST, name: str) -> Iterator[ast.AST]:
    """Each node inside *scope* -- its nested scopes too -- that binds *name*, in :func:`walk`'s order."""
    for node in walk(scope):
        if (
            isinstance(node, ast.Name)
            and node.id == name
            and not isinstance(node.ctx, ast.Load)
        ):
            yield node
        if isinstance(node, ast.arg) and node.arg == name:
            yield node
        if isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names:
            yield node
        if (
            isinstance(node, ast.alias)
            and (node.asname or node.name.split(".")[0]) == name
        ):
            yield node
        if (
            isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
            and node.name == name
        ):
            yield node
        if isinstance(node, ast.MatchMapping) and node.rest == name:
            yield node
        if (
            node is not scope
            and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.name == name
        ):
            yield node


#: ``try`` and ``except*``, which hold the same fields.  Python 3.10, which the project still runs on, has no
#: ``ast.TryStar``.
_TRIES: tuple[type[ast.Try], ...] = (ast.Try, getattr(ast, "TryStar", ast.Try))


def catching_try(node: ast.AST, raised: Collection[ast.ExceptHandler]) -> Optional[ast.Try]:
    """The ``try`` a raise at *node* reaches a handler of *raised* in -- the handlers a run's marks show it entered
    --: the innermost holding *node* in its body, in *node*'s own scope, with one of them; None where a ``try``
    with a catch-all handler not among them comes first, or no such ``try`` holds it.  :func:`reaching` with
    *raised* reads its raises so; a reader of one statement asks this."""
    entered = {id(handler) for handler in raised}
    child: ast.AST = node
    current = getattr(node, "parent", None)
    while current is not None and not isinstance(current, _SCOPES):
        if isinstance(current, _TRIES) and any(child is one for one in current.body):
            if any(id(handler) in entered for handler in current.handlers):
                return current  # type: ignore[return-value]
            if any(catches_all(handler) for handler in current.handlers):
                return None
        child = current
        current = getattr(current, "parent", None)
    return None


def catches_all(handler: ast.ExceptHandler) -> bool:
    """Whether *handler* catches every exception: a bare ``except``, or one naming ``Exception`` or
    ``BaseException`` (alone or in a tuple)."""
    kind = handler.type
    if kind is None:
        return True
    names = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    return any(isinstance(name, ast.Name) and name.id in _CATCH_ALL for name in names)


def _irrefutable(case: ast.match_case) -> bool:
    pattern = case.pattern
    return (
        case.guard is None
        and isinstance(pattern, ast.MatchAs)
        and pattern.pattern is None
    )


class _Handlers:
    """A ``try``'s handlers, collecting the state at every point that can raise into them; *opens*, whether a
    raise can be caught by one (one of a run's *raised*, or any where none are handed)."""

    __slots__ = ("catches_all", "opens", "state")

    def __init__(self, catches_all: bool, opens: bool = True) -> None:
        self.catches_all = catches_all
        self.opens = opens
        self.state: Optional[int] = None


class _Finally:
    """A ``finally``, collecting each way out that passes through it."""

    __slots__ = ("raised", "returned", "jumps")

    def __init__(self) -> None:
        self.raised: Optional[int] = None
        self.returned: Optional[int] = None
        # id(loop) -> (loop, [breaks, continues])
        self.jumps: dict[int, tuple[_Loop, list[Optional[int]]]] = {}


class _Loop:
    __slots__ = ("depth", "breaks", "continues")

    def __init__(self, depth: int) -> None:
        # How many catchers were open when the loop started: a ``break``
        # leaves the ``finally`` blocks above that and no others.
        self.depth = depth
        self.breaks: Optional[int] = None
        self.continues: Optional[int] = None


class _Flow:
    """The state at the entry of every statement in one scope, for one set of writes.

    A state is the set of writes that can be live, as bits; ``None`` is a
    point nothing runs to.  Loops are iterated to a fixpoint, so the entry of
    a statement in a loop holds what any pass brings to it.
    """

    def __init__(
        self,
        scope: ast.AST,
        bits: dict[int, int],
        keeps: int,
        entered: frozenset[int] = frozenset(),
        once: frozenset[int] = frozenset(),
        raised: Optional[frozenset[int]] = None,
        passing: frozenset[int] = frozenset(),
    ) -> None:
        self.bits = bits
        self.keeps = keeps
        #: writes made as their statement is entered (:func:`reaching`'s *entered*)
        self.entered = entered
        #: loops a run went round exactly once
        self.once = once
        #: statements read as a ``pass`` (:func:`reaching`'s *passing*)
        self.passing = passing
        #: the handlers a run entered (:func:`reaching`'s *raised*), by id; None reads (a)
        self.raised = raised
        self.entry: dict[int, int] = {}
        #: The state where the scope returns normally: each ``return`` that leaves it, and off its end.
        self.exit: Optional[int] = None
        #: The state where the scope's body runs off its end: no ``return``, no raise.
        self.end: Optional[int] = None
        self._catchers: list[_Handlers | _Finally] = []
        self._loops: list[_Loop] = []
        # A parameter list among the writes holds at entry: the call wrote it.
        self.end = self._block(scope.body, bits.get(id(getattr(scope, "args", None)), 0))  # type: ignore[attr-defined]
        self.exit = _join(self.exit, self.end)

    # -- plumbing -------------------------------------------------------------
    def _gen(self, state: Optional[int], node: ast.AST) -> Optional[int]:
        bit = self.bits.get(id(node))
        if bit is None or state is None:
            return state
        return state | bit if bit & self.keeps else bit

    def _record(self, node: ast.AST, state: Optional[int]) -> None:
        if state is None:
            return
        held = self.entry.get(id(node))
        self.entry[id(node)] = state if held is None else held | state

    def _raise(self, state: Optional[int]) -> None:
        if state is None or (self.raised is not None and not self._opens()):
            return
        for catcher in reversed(self._catchers):
            if isinstance(catcher, _Finally):
                catcher.raised = _join(catcher.raised, state)
                return
            if catcher.opens:
                catcher.state = _join(catcher.state, state)
            if catcher.catches_all:
                return

    def _opens(self) -> bool:
        """Whether a raise here can reach a handler a run entered: a ``try`` holding one, inside out, before a
        catch-all not entered; never out of the scope."""
        for catcher in reversed(self._catchers):
            if isinstance(catcher, _Handlers):
                if catcher.opens:
                    return True
                if catcher.catches_all:
                    return False
        return False

    def _return(self, state: Optional[int]) -> None:
        if state is None:
            return
        for catcher in reversed(self._catchers):
            if isinstance(catcher, _Finally):
                catcher.returned = _join(catcher.returned, state)
                return
        self.exit = _join(self.exit, state)

    def _jump(self, state: Optional[int], loop: _Loop, which: int) -> None:
        """A ``break`` (0) or ``continue`` (1): through any ``finally`` inside the loop first."""
        if state is None:
            return
        for catcher in reversed(self._catchers[loop.depth :]):
            if isinstance(catcher, _Finally):
                _held, jumps = catcher.jumps.setdefault(id(loop), (loop, [None, None]))
                jumps[which] = _join(jumps[which], state)
                return
        if which == 0:
            loop.breaks = _join(loop.breaks, state)
        else:
            loop.continues = _join(loop.continues, state)

    def _block(self, statements: list[ast.stmt], state: Optional[int]) -> Optional[int]:
        for statement in statements:
            if state is None:
                break
            state = self._statement(statement, state)
        return state

    def _statement(self, node: ast.stmt, state: Optional[int]) -> Optional[int]:
        self._record(node, state)
        if id(node) in self.entered:
            state = self._gen(state, node)
        # A statement read as a ``pass`` raises only as a ``pass`` would, and goes on to the next.
        passing = id(node) in self.passing
        if self.raised is not None or (not passing and _raises(node)):
            self._raise(state)
        method = None if passing else getattr(self, "_" + type(node).__name__, None)
        if method is None:
            return self._gen(state, node)
        handled: Optional[int] = method(node, state)
        return handled

    # -- leaving a block ------------------------------------------------------
    def _Return(self, node: ast.Return, state: Optional[int]) -> Optional[int]:
        self._return(state)
        return None

    def _Raise(self, node: ast.Raise, state: Optional[int]) -> Optional[int]:
        return None

    def _Break(self, node: ast.Break, state: Optional[int]) -> Optional[int]:
        if self._loops:
            self._jump(state, self._loops[-1], 0)
        return None

    def _Continue(self, node: ast.Continue, state: Optional[int]) -> Optional[int]:
        if self._loops:
            self._jump(state, self._loops[-1], 1)
        return None

    # -- compound statements --------------------------------------------------
    def _If(self, node: ast.If, state: Optional[int]) -> Optional[int]:
        state = self._gen(state, node)
        return _join(self._block(node.body, state), self._block(node.orelse, state))

    def _With(
        self, node: ast.With | ast.AsyncWith, state: Optional[int]
    ) -> Optional[int]:
        return self._block(node.body, self._gen(state, node))

    _AsyncWith = _With

    def _loop(
        self, node: ast.For | ast.AsyncFor | ast.While, before: int, rounds: bool = True
    ) -> tuple[int, Optional[int], Optional[int]]:
        """Iterate the body to a fixpoint, or once where it has no way round: (the state at the head, the
        ``break`` paths, the state after a pass)."""
        head = before
        while True:
            loop = _Loop(len(self._catchers))
            self._loops.append(loop)
            end = self._block(node.body, self._gen(head, node))
            self._loops.pop()
            passed = _join(end, loop.continues)
            again = before | (passed or 0)
            if again == head or not rounds:
                return head, loop.breaks, passed
            head = again

    def _For(self, node: ast.For | ast.AsyncFor, state: Optional[int]) -> Optional[int]:
        if state is None:
            return None
        once = id(node) in self.once or _runs_exactly_once(node)
        head, breaks, passed = self._loop(node, state, rounds=not once)
        self._raise(head)  # ``next()`` on the iterator, every time round
        # Over a literal with an element, or range(1), the loop ends after a pass, never before the first.
        done = passed if once or _runs_once(node) else head
        return _join(self._block(node.orelse, done), breaks)

    _AsyncFor = _For

    def _While(self, node: ast.While, state: Optional[int]) -> Optional[int]:
        if state is None:
            return None
        once = id(node) in self.once
        head, breaks, passed = self._loop(node, state, rounds=not once)
        # The test is read at the head, every time round; gone round once, again after the pass, and false then.
        tested = _join(head, passed) if once else head
        self._record(node, tested)
        if self.raised is not None or _raises(node):
            self._raise(tested)
        if isinstance(node.test, ast.Constant) and node.test.value:
            return breaks
        return _join(self._block(node.orelse, self._gen(passed if once else head, node)), breaks)

    def _Try(self, node: ast.Try, state: Optional[int]) -> Optional[int]:
        guard = _Finally() if node.finalbody else None
        if guard is not None:
            self._catchers.append(guard)
        caught = (
            _Handlers(
                any(catches_all(h) for h in node.handlers),
                self.raised is None or any(id(h) in self.raised for h in node.handlers),
            )
            if node.handlers
            else None
        )
        if caught is not None:
            self._catchers.append(caught)
        body = self._block(node.body, state)
        if caught is not None:
            self._catchers.pop()
        normal = self._block(node.orelse, body)
        if caught is not None and caught.state is not None:
            for handler in node.handlers:
                if self.raised is not None and id(handler) not in self.raised:
                    continue
                self._record(handler, caught.state)
                out = self._block(handler.body, self._gen(caught.state, handler))
                if out is not None and handler.name and id(handler) in self.bits:
                    out = 0  # Python deletes the name at the handler's end
                normal = _join(normal, out)
        if guard is None:
            return normal
        self._catchers.pop()
        # Each way out runs the ``finally`` and goes on where it was going.
        if guard.raised is not None:
            self._raise(self._block(node.finalbody, guard.raised))
        if guard.returned is not None:
            self._return(self._block(node.finalbody, guard.returned))
        for loop, (breaks, continues) in guard.jumps.values():
            if breaks is not None:
                self._jump(self._block(node.finalbody, breaks), loop, 0)
            if continues is not None:
                self._jump(self._block(node.finalbody, continues), loop, 1)
        if normal is not None:
            normal = self._block(node.finalbody, normal)
        return normal

    _TryStar = _Try

    def _Match(self, node: ast.Match, state: Optional[int]) -> Optional[int]:
        entered = self._gen(state, node)
        out: Optional[int] = None
        for case in node.cases:
            out = _join(out, self._block(case.body, entered))
        if not any(_irrefutable(case) for case in node.cases):
            out = _join(out, state)  # no case matched
        return out
