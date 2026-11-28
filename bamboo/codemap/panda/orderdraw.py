"""The random draws that decide the order of a container a function builds: :class:`~bamboo.codemap.models.OrderDraw`.

The querier's BB-5 (P61, NT-ready-late 2): ``_make_dicts_tasks_datasets_with_unprocessed_inputs`` builds the task
list ``jedi_task_id_list`` (1925) by picking one task from each group in turn (2034), the groups in an order
``random.shuffle`` drew (2010), the express group's tasks first where ``random.randint`` says so (2024), and its tasks
in an order another shuffle drew (2001).  A task's place in the list is drawn anew each run, and no print says it: a
reader of the list says the place is in no record, and why.

Within one function, the draws of a container -- a name, or a chain off one (``sorted_tasks_per_group[*]``, any
subscript one) -- are:

* ``random.shuffle`` of it;
* for each put into it -- ``append``, ``insert``, ``extend``, ``add``, ``setdefault``, an item store --: the
  containers the ``for`` loops holding the put walk in order (their draws), the ``if`` / ``while`` tests holding it
  that call ``random``, and the container its value is taken from by position (``V.pop(...)``, ``V[i]``), directly or
  through the one binding of a name reaching the put;
* for each binding of it to a container it makes (a display, a comprehension, a concatenation, a slice, ``list(...)``,
  ``sorted(...)`` and the like): the tests holding the binding that call ``random``, and the draws of the containers
  the made one takes its order from.

A value takes its order from (:func:`_in_order`): a container itself; the first argument of ``enumerate``, ``list``,
``tuple``, ``reversed``, ``iter``, every argument of ``zip``; the receiver of ``.items()``, ``.keys()``,
``.values()``, ``.copy()``; a slice's container; a concatenation's operands; a comprehension's iterables.
``range(...)`` and ``sorted(...)`` take none, the second ordering by value.

Each binding of a name the function puts into or shuffles, or binds to a container it makes, is recorded where it has
a draw: those of the puts and shuffles it reaches, and those it is made with; a binding made of the name's own earlier
container (``x = x[:1000]``) takes the draws of the bindings reaching it.

A loop walking such a container is told its draws (:attr:`LoopTarget.order_draws`): the bindings reaching the walked
name in the loop's own function, and the ends the value reader reads it to through the calls its way came back by.
"""

from __future__ import annotations

import ast
from typing import Any, Callable, Iterable, Iterator, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.models import MapFragment, OrderDraw
from bamboo.codemap.panda import heldfrom, mustprints
from bamboo.codemap.reaching import reaching

#: The calls of the ``random`` module that draw.
_DRAWS = frozenset(
    {"shuffle", "randint", "random", "choice", "choices", "sample", "uniform", "randrange", "getrandbits", "gauss"}
)
#: The methods that put into a container they are called on.
_PUTS = frozenset({"append", "insert", "extend", "add", "setdefault", "update", "appendleft"})
#: Calls that hand an iterable's items on in its order (``zip`` each argument's).
_IN_ORDER = frozenset({"enumerate", "list", "tuple", "reversed", "iter", "zip"})
#: Methods that give a container's items, keys or values in its order.
_VIEWS = frozenset({"items", "keys", "values", "copy"})
#: Displays and comprehensions that make a container.
_MADE = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp, ast.BinOp)
#: Calls that make a container.
_MAKERS = frozenset({"list", "dict", "set", "tuple", "sorted"})


def attach(fragment: MapFragment, modules: Iterable[object], reader: Any = None, calls: Any = None) -> int:
    """Set :attr:`MapFragment.order_draws`, and :attr:`LoopTarget.order_draws` where a loop walks such a container
    (read by *reader*, the calls its way came back by placed by *calls*); the count of containers."""
    found: list[OrderDraw] = []
    trees: dict[str, ast.AST] = {}
    for module in modules:
        tree = getattr(module, "tree", None)
        file = getattr(module, "rel_path", "")
        if tree is None:
            continue
        trees[file] = tree
        if not _draws_anywhere(tree):
            continue
        for func, _cls in pathcond.functions_with_owner(tree):
            if not _draws_anywhere(func):
                continue
            found += _Order(file, func).records()
    fragment.order_draws = found
    if reader is not None and calls is not None:
        _attach_loops(fragment, trees, reader, calls)
    return len(found)


def _attach_loops(fragment: MapFragment, trees: dict[str, ast.AST], reader: Any, calls: Any) -> None:
    """Each loop walking a container with draws: :attr:`LoopTarget.order_draws`.  Only loops in a function that draws
    or calls one by the name of a function with a record are read (the reader is slow)."""
    index: dict[tuple[str, int], list[str]] = {}
    for one in fragment.order_draws:
        index[(one.owner, one.line)] = [f"{one.owner.partition('::')[0]}:{draw}" for draw in one.draws]
    named = {owner.rpartition("::")[2].rpartition(".")[2] for owner, _line in index}
    orders: dict[int, _Order] = {}
    read: dict[int, bool] = {}
    for loop in fragment.loop_targets:
        file = loop.owner.partition("::")[0]
        tree = trees.get(file)
        if tree is None or not loop.iter:
            continue
        func = mustprints._function_at(tree, loop.line)
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if id(func) not in read:
            read[id(func)] = _draws_anywhere(func) or _calls_named(func, named)
        if not read[id(func)]:
            continue
        statement = next(
            (one for one in walk(func) if isinstance(one, (ast.For, ast.AsyncFor)) and one.lineno == loop.line), None
        )
        if statement is None:
            continue
        order = orders.get(id(func))
        if order is None:
            order = orders[id(func)] = _Order(file, func)
        draws: set[str] = set()
        for expr in _in_order(statement.iter):
            draws.update(f"{file}:{line} {call}" for line, call in order.draws_at(expr))
            ways = reader.read(expr, statement, file, func)
            sources, _stops = reader.said(ways, ast.unparse(expr), f"{file}:{loop.line}")
            for source in sources:
                for end_file, end_func in _ends(file, func, source.route, calls, trees):
                    draws.update(index.get((heldfrom.owner_of(end_file, end_func), source.line), []))
        loop.order_draws = sorted(draws, key=_draw_order)


def _draw_order(draw: str) -> tuple[str, int]:
    place = draw.partition(" ")[0]
    file, _sep, line = place.rpartition(":")
    return file, int(line) if line.isdigit() else 0


def _calls_named(func: ast.AST, names: set[str]) -> bool:
    return any(
        isinstance(node, ast.Call)
        and (node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")) in names
        for node in walk(func)
    )


def _in_order(expr: ast.expr) -> list[ast.expr]:
    """The containers *expr* takes its order from, each a chain off a name: itself; the first argument of a call
    handing its items on in order (``enumerate(x)``), each of ``zip``'s; the receiver of a view (``d.items()``); a
    slice's container; a concatenation's operands; a comprehension's iterables.  None for ``range(...)``,
    ``sorted(...)`` and anything else."""
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id in _IN_ORDER:
        handed = expr.args if expr.func.id == "zip" else expr.args[:1]
        return [one for argument in handed for one in _in_order(argument)]
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr in _VIEWS and not expr.args:
        return _in_order(expr.func.value)
    if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Slice):
        return _in_order(expr.value)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _in_order(expr.left) + _in_order(expr.right)
    if isinstance(expr, (ast.ListComp, ast.GeneratorExp, ast.DictComp)):
        return [one for generator in expr.generators for one in _in_order(generator.iter)]
    return [expr] if _key(expr) is not None else []


def _makes(value: ast.expr) -> bool:
    """Whether *value* makes a container: a display, a comprehension, a concatenation, a slice, or a call of
    ``list`` / ``dict`` / ``set`` / ``tuple`` / ``sorted``."""
    if isinstance(value, _MADE):
        return True
    if isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Slice):
        return True
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in _MAKERS


def _ends(
    file: str, func: ast.AST, route: list[str], calls: Any, trees: dict[str, ast.AST]
) -> list[tuple[str, ast.AST]]:
    """The functions a way's end may be in: the reading one, then the callee of each call of its route in turn."""
    current: list[tuple[str, ast.AST]] = [(file, func)]
    for place in route:
        place_file, _sep, line = place.rpartition(":")
        following: list[tuple[str, ast.AST]] = []
        for here_file, here in current:
            if here_file != place_file:
                continue
            for node in walk(here):
                if isinstance(node, ast.Call) and node.lineno == int(line) and pathcond.enclosing_function(node) is here:
                    following += [(target.file, target.func) for target in calls.callees(here_file, here, node).targets]
        current = following
        if not current:
            break
    return current


def _draws_anywhere(node: ast.AST) -> bool:
    return any(_draw(one) is not None for one in walk(node))


def _draw(node: ast.AST) -> Optional[str]:
    """``random.<call>`` where *node* is a call of a drawing function of the ``random`` module; None else."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "random"
        and node.func.attr in _DRAWS
    ):
        return f"random.{node.func.attr}"
    return None


def _key(expr: ast.AST) -> Optional[str]:
    """A container's spelling as a chain off a name: ``x``, ``x.f``, ``x[*]`` for any subscript; None for anything
    else."""
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        inner = _key(expr.value)
        return f"{inner}.{expr.attr}" if inner is not None else None
    if isinstance(expr, ast.Subscript):
        inner = _key(expr.value)
        return f"{inner}[*]" if inner is not None else None
    return None


class _Order:
    """The draws of the containers of one function."""

    def __init__(self, file: str, func: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.file, self.func = file, func
        self.shuffles: dict[str, list[ast.Call]] = {}
        #: Per container: each put's statement and the expression put (None where the put hands no one value).
        self.puts: dict[str, list[tuple[ast.stmt, Optional[ast.expr]]]] = {}
        self.bindings: dict[str, list[ast.Assign]] = {}
        #: Finished answers, by a chain's key or a (name, id of a write) mark.
        self.done: dict[object, frozenset[tuple[int, str]]] = {}
        #: The marks being answered, by their depth; per depth, the lowest depth a cycle beneath it went back to.
        self.depth: dict[object, int] = {}
        self.low: list[int] = []
        self.sites_of: dict[str, list[ast.AST]] = {}
        for node in self._own():
            if isinstance(node, ast.Call):
                self._read_call(node)
            elif isinstance(node, ast.Assign):
                self._read_assign(node)

    def _own(self) -> Iterator[ast.AST]:
        for node in walk(self.func):
            if pathcond.enclosing_function(node) is self.func:
                yield node

    def _read_call(self, node: ast.Call) -> None:
        if _draw(node) == "random.shuffle" and node.args:
            key = _key(node.args[0])
            if key is not None:
                self.shuffles.setdefault(key, []).append(node)
            return
        if isinstance(node.func, ast.Attribute) and node.func.attr in _PUTS:
            key = _key(node.func.value)
            statement = _statement(node)
            if key is not None and statement is not None:
                value = node.args[-1] if node.args else None
                self.puts.setdefault(key, []).append((statement, value))

    def _read_assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Subscript):
                key = _key(target.value)
                if key is not None:
                    self.puts.setdefault(key, []).append((node, node.value))
            key = _key(target)
            if key is not None:
                self.bindings.setdefault(key, []).append(node)

    def _sites(self, name: str) -> list[ast.AST]:
        """The writes of the plain name *name* in the function, its value on entry (the parameters) first."""
        if name not in self.sites_of:
            sites: list[ast.AST] = [self.func.args]
            for one in pathcond.bindings(self.func, name):
                if not one.nested and not any(one.site is held for held in sites):
                    sites.append(one.site)
            self.sites_of[name] = sites
        return self.sites_of[name]

    # -- draws ----------------------------------------------------------------------------------------------------

    def _answer(self, mark: object, compute: Callable[[], set[tuple[int, str]]]) -> frozenset[tuple[int, str]]:
        """*compute*'s answer for *mark*, kept once final.  A mark asked again while it is being answered (a
        container filled from one made of it) gives nothing there; an answer reached through such a cycle back to
        a mark still open below is not kept, since it lacks that mark's draws -- the open mark's own is final, the
        draws being a union."""
        if mark in self.done:
            return self.done[mark]
        if mark in self.depth:
            self.low[-1] = min(self.low[-1], self.depth[mark])
            return frozenset()
        depth = len(self.low)
        self.depth[mark] = depth
        self.low.append(depth)
        try:
            result = frozenset(compute())
        finally:
            low = self.low.pop()
            del self.depth[mark]
        if self.low:
            self.low[-1] = min(self.low[-1], low)
        if low >= depth:
            self.done[mark] = result
        return result

    def draws_at(self, expr: ast.expr) -> set[tuple[int, str]]:
        """The draws of the container *expr* holds where it is read: for a plain name, those of the writes of it
        reaching the read; for a chain off one (``x[*]``, ``x.f``), the chain's."""
        if isinstance(expr, ast.Name):
            found: set[tuple[int, str]] = set()
            for site in reaching(expr, self._sites(expr.id)):
                found |= self.site_draws(expr.id, site)
            return found
        key = _key(expr)
        return set(self.draws(key)) if key is not None else set()

    def site_draws(self, name: str, site: ast.AST) -> frozenset[tuple[int, str]]:
        """The draws of the container the plain name *name* holds from its write *site*: the shuffles of it and the
        puts into it that write reaches, and for a container the write makes, those it is made with."""

        def compute() -> set[tuple[int, str]]:
            found: set[tuple[int, str]] = set()
            if isinstance(site, ast.Assign):
                found |= self._bound(site)
            for call in self.shuffles.get(name, []):
                if self._reaches(call.args[0], name, site):
                    found.add((call.lineno, "random.shuffle"))
            for statement, value in self.puts.get(name, []):
                receiver = _receiver(statement, name)
                if receiver is None or not self._reaches(receiver, name, site):
                    continue
                found |= self._held(statement, site if isinstance(site, ast.Assign) else None)
                if value is not None:
                    found |= self._taken_from(value, statement)
            return found

        return self._answer((name, id(site)), compute)

    def _reaches(self, node: ast.AST, name: str, site: ast.AST) -> bool:
        return any(one is site for one in reaching(node, self._sites(name)))

    def draws(self, key: str) -> frozenset[tuple[int, str]]:
        """The draws of the chain *key* (``x[*]``, ``x.f``): its shuffles, the puts into it and its bindings."""

        def compute() -> set[tuple[int, str]]:
            found: set[tuple[int, str]] = {(one.lineno, "random.shuffle") for one in self.shuffles.get(key, [])}
            for statement, value in self.puts.get(key, []):
                found |= self._held(statement)
                if value is not None:
                    found |= self._taken_from(value, statement)
            for binding in self.bindings.get(key, []):
                found |= self._bound(binding)
            return found

        return self._answer(key, compute)

    def _bound(self, binding: ast.Assign) -> set[tuple[int, str]]:
        """The draws a binding to a container it makes gives it: the tests holding the binding, and the draws of
        what it takes its order from where it is read (``tmp_merge_tasks + sorted_tasks_per_group[g]``,
        ``list(d.keys())``, ``x[:1000]``).  Nothing for a binding to anything else."""
        if not _makes(binding.value):
            return set()
        found = self._tested(binding)
        for operand in _in_order(binding.value):
            found |= self.draws_at(operand)
        return found

    def _held(self, statement: ast.stmt, made: Optional[ast.AST] = None) -> set[tuple[int, str]]:
        """The draws of the containers the loops holding *statement* walk in order and of the tests holding it --
        of the loops not holding the binding *made* of the container: one bound anew in each turn takes none of its
        loop's order."""
        found = self._tested(statement)
        for holder in pathcond.ancestors(statement):
            if holder is self.func:
                break
            if made is not None and _under(made, holder):
                continue
            if isinstance(holder, (ast.For, ast.AsyncFor)) and not _under(statement, holder.iter):
                for walked in _in_order(holder.iter):
                    found |= self.draws_at(walked)
        return found

    def _tested(self, statement: ast.AST) -> set[tuple[int, str]]:
        """The draws the ``if`` / ``while`` tests holding *statement* make."""
        found: set[tuple[int, str]] = set()
        for holder in pathcond.ancestors(statement):
            if holder is self.func:
                break
            if isinstance(holder, (ast.If, ast.While)):
                for node in walk(holder.test):
                    call = _draw(node)
                    if call is not None and isinstance(node, ast.Call):
                        found.add((node.lineno, call))
        return found

    def _taken_from(self, value: ast.expr, statement: ast.stmt) -> set[tuple[int, str]]:
        """The draws of the container *value* is taken from by position, directly or through the one binding of a
        name reaching *statement*."""
        if isinstance(value, ast.Name):
            reached = [one for one in reaching(value, self._sites(value.id)) if isinstance(one, ast.Assign)]
            if len(reached) != 1:
                return set()
            value = reached[0].value
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "pop":
            return self.draws_at(value.func.value)
        if isinstance(value, ast.Subscript):
            return self.draws_at(value.value)
        return set()

    # -- records ----------------------------------------------------------------------------------------------------

    def records(self) -> list[OrderDraw]:
        """One record for each binding of a plain name that has a draw (:meth:`site_draws`): a name bound anew,
        ``varMap = {}`` in each turn, is another container."""
        found: list[OrderDraw] = []
        owner = heldfrom.owner_of(self.file, self.func)
        for key, bound in sorted(self.bindings.items()):
            if "." in key or "[" in key:
                continue
            for binding in bound:
                draws = self.site_draws(key, binding)
                if draws:
                    found.append(
                        OrderDraw(
                            owner=owner,
                            name=key,
                            line=binding.lineno,
                            draws=[f"{line} {call}" for line, call in sorted(draws)],
                        )
                    )
        return found


def _receiver(statement: ast.stmt, key: str) -> Optional[ast.Name]:
    """The name *key* that *statement* puts into: the receiver of its put call, or its item store's container."""
    for node in walk(statement):
        if isinstance(node, ast.Name) and node.id == key:
            return node
    return None


def _statement(node: ast.AST) -> Optional[ast.stmt]:
    return next((one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None)


def _under(node: ast.AST, holder: ast.AST) -> bool:
    return any(one is holder for one in pathcond.ancestors(node))
