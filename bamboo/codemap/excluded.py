"""Whether an expression never holds a value at a node: what :attr:`ColumnWrite.excludes` rests on.

``jobsActive4.jobStatus`` is never ``defined`` (the querier's P94) because each write of it either puts other values
or cannot put that one, and the second half is read here, one value at a time:

1. a test on the node's way rules the value out -- :func:`pathcond.ruled_out_on`, a name or an attribute chain on
   one, with a module's constants the test reads handed in (``if job_status not in VALID_JOB_STATES: return``);
2. else a local: every binding of it that reaches the node gives a constant other than the value, or a name or a
   chain excluded at that binding (``tmp_status = job_status`` past the exit, ``tmp_status = "holding"``);
3. else a parameter the function never binds again: excluded at every call the map places at the function, by what
   that call hands it (``timed_method.run(job_id, tmp_status, ...)`` into ``TaskBuffer.updateJobStatus``, which
   hands its ``jobStatus`` on to the proxy's).  A function no placed call reaches excludes nothing by a parameter.

An attribute chain (``job.jobStatus``) is read as a name is, its bindings being the assignments to the chain, and
its root's binding: a parameter root's chain is what each caller's argument's chain is.  A method of the corpus
called on the root, or handed it, that assigns the attribute on its object or parameter may set the chain another
way: such a call on a way to the node leaves the value open.  One level only -- a method calling another that sets
it is not read -- which the docstring of :class:`Excluder` says as the reading's limit.
"""

from __future__ import annotations

import ast
from typing import Optional

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import Calls, CallSite, Target

#: How many calls a value is followed up to its callers through.
DEPTH = 4

#: A module constant the tests read that is no literal.
_NOT_LITERAL = object()


class Excluder:
    """:meth:`excluded` over the corpus *calls* reads, answers kept per question.

    Limits, each leaving a value open (never excluding it): a binding by a loop, a ``with`` or an unpacking; a
    value built by a call or an operator; a method two calls down setting a chain; more than :data:`DEPTH` calls up.
    """

    def __init__(self, calls: Calls):
        self.calls = calls
        self.types = calls.types
        self._held: dict[tuple, bool] = {}
        self._constants: dict[tuple[str, str], object] = {}
        self._setters: dict[int, frozenset[str]] = {}

    def excluded(
        self, file: str, func: ast.AST, node: ast.AST, expression: Optional[ast.expr], value: object, depth: int = 0
    ) -> bool:
        """Whether *expression*, read at *node* in *func* of *file*, never holds *value*."""
        if expression is None:
            return False
        if isinstance(expression, ast.Constant):
            return bool(expression.value != value)
        key = (id(func), id(node), ast.unparse(expression), repr(value))
        if key in self._held:
            return self._held[key]
        # Asked again while it is being read (a cycle through callers or bindings): not excluded on that way.
        self._held[key] = False
        found = self._read(file, func, node, expression, value, depth)
        self._held[key] = found
        return found

    def _read(self, file: str, func: ast.AST, node: ast.AST, expression: ast.expr, value: object, depth: int) -> bool:
        root = pathcond.chain_root(expression)
        if root is None or isinstance(func, ast.Module):
            return False
        statement = node if isinstance(node, ast.stmt) else next(
            (one for one in pathcond.ancestors(node) if isinstance(one, ast.stmt)), None
        )
        if statement is None:
            return False
        chain = isinstance(expression, ast.Attribute)
        setters = self._setters_on(file, func, expression) if chain else []
        if pathcond.ruled_out_on(node, func, expression, value, self._known(file, func, node), setters):
            return True
        if depth >= DEPTH or any(pathcond.leads_to(one, statement) for one in setters):
            return False
        parameter = root in _parameters(func)
        rebound = [
            one for one in pathcond.bindings(func, root) if not one.nested and pathcond.leads_to(one.site, statement)
        ]
        if not chain:
            # What a binding on the way gives, and -- for a parameter, whose value as the call made it may reach the
            # node on a way no binding lies on -- what every caller hands it.
            if not rebound and not parameter:
                return False
            if not self._by_bindings(file, func, rebound, value, depth):
                return False
            return not parameter or self._at_callers(file, func, root, "", value, depth)
        if rebound or not parameter:
            # The chain hangs from an object bound here: what its attribute holds is not read.
            return False
        writes = [one for one in pathcond.chain_writes(func, ast.unparse(expression)) if pathcond.leads_to(one, statement)]
        if not all(self.excluded(file, func, one, pathcond.written_value(one), value, depth) for one in writes):
            return False
        suffix = ast.unparse(expression)[len(root):]
        return self._at_callers(file, func, root, suffix, value, depth)

    def by_text(
        self, file: str, func: ast.AST, call: Optional[ast.Call], table: str, written: list[ast.expr], value: object
    ) -> bool:
        """Whether the statement *call* runs never runs its text naming *table* with each of *written* holding *value*.

        The text's table is a constant some name its SQL reads is bound to -- ``table_name = "jobsActive4"`` read by
        ``f"INSERT INTO ...{table_name} ..."`` --; at each such binding a test rules the value out (step 1 of
        :meth:`excluded`), and nothing binds the written expression again between that binding and the statement:
        ``ppEventServiceJob`` binds ``table_name`` to ``jobsDefined4`` where ``jobSpec.jobStatus in ["defined",
        "assigned", "pending", "waiting"]`` and to ``jobsActive4`` otherwise.  The name is the one the statement's
        text reads, followed through its bindings -- not a name spelled like a table.
        """
        if call is None or not call.args or not written or isinstance(func, ast.Module):
            return False
        statement = next((one for one in pathcond.ancestors(call) if isinstance(one, ast.stmt)), None)
        sites = self._text_sites(func, call.args[0], table)
        if statement is None or not sites:
            return False
        for expression in written:
            root = pathcond.chain_root(expression)
            if root is None:
                return False
            chain = isinstance(expression, ast.Attribute)
            setters = self._setters_on(file, func, expression) if chain else []
            between: list[ast.AST] = [one.site for one in pathcond.bindings(func, root) if not one.nested]
            if chain:
                between += [*pathcond.chain_writes(func, ast.unparse(expression)), *setters]
            for site in sites:
                if not pathcond.ruled_out_on(site, func, expression, value, self._known(file, func, site), setters):
                    return False
                if any(
                    one is not site and pathcond.leads_to(site, one) and pathcond.leads_to(one, statement)
                    for one in between
                ):
                    return False
        return True

    def _text_sites(self, func: ast.AST, sql: ast.expr, table: str) -> list[ast.stmt]:
        """The statements of *func* binding a name the statement's text *sql* reads -- through the bindings of the
        names it reads, as far as they go -- to the constant naming *table* (its schema left off, case aside)."""
        wanted = table.rpartition(".")[2].lower()
        names: set[str] = set()
        todo: list[ast.expr] = [sql]
        while todo and len(names) < 64:
            for one in walk(todo.pop()):
                if isinstance(one, ast.Name) and one.id not in names:
                    names.add(one.id)
                    todo.extend(
                        found.value for found in pathcond.bindings(func, one.id) if not found.nested and found.value is not None
                    )
        sites: list[ast.stmt] = []
        for name in sorted(names):
            for binding in pathcond.bindings(func, name):
                if (
                    not binding.nested
                    and binding.kind in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED)
                    and not binding.unpacked
                    and isinstance(binding.value, ast.Constant)
                    and isinstance(binding.value.value, str)
                    and binding.value.value.rpartition(".")[2].lower() == wanted
                    and isinstance(binding.site, ast.stmt)
                ):
                    sites.append(binding.site)
        return sites

    def _by_bindings(self, file: str, func: ast.AST, reaching: list[pathcond.Binding], value: object, depth: int) -> bool:
        """Every one of the bindings *reaching* the node gives no *value*."""
        for one in reaching:
            if one.kind not in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED) or one.unpacked or one.value is None:
                return False
            if not self.excluded(file, func, one.site, one.value, value, depth):
                return False
        return True

    def _at_callers(self, file: str, func: ast.AST, name: str, suffix: str, value: object, depth: int) -> bool:
        """Every call placed at *func* hands its parameter *name* something whose *suffix* chain never holds
        *value* there."""
        tree = self.types.tree(file)
        if tree is None:
            return False
        target = Target(file=file, func=func, cls=pathcond.class_of(tree, func))
        sites = self.calls.callers(target)
        if not sites:
            return False
        for site in sites:
            if isinstance(site.func, ast.Module):
                return False
            handed = self.calls.handed(site, target).get(name)
            if handed is None:
                return False
            argument = handed
            if suffix:
                try:
                    argument = ast.parse(ast.unparse(handed) + suffix, mode="eval").body
                except SyntaxError:
                    return False
                if pathcond.chain_root(argument) is None:
                    return False
            if not self._excluded_at_call(site, argument, value, depth + 1):
                return False
        return True

    def _excluded_at_call(self, site: CallSite, argument: ast.expr, value: object, depth: int) -> bool:
        if isinstance(argument, ast.Constant):
            return bool(argument.value != value)
        return self.excluded(site.file, site.func, site.call, argument, value, depth)

    def _known(self, file: str, func: ast.AST, node: ast.AST) -> dict[str, object]:
        """The literal values of the module-level names the tests on *node*'s way read, *func* binding none of them."""
        local = _parameters(func) | set(_names_bound(func))
        known: dict[str, object] = {}
        for guard in pathcond.guards(node, func):
            for one in walk(guard.test):
                if isinstance(one, ast.Name) and one.id not in local and one.id not in known:
                    held = self._constant(file, one.id)
                    if held is not _NOT_LITERAL:
                        known[one.id] = held
        return known

    def _constant(self, file: str, name: str) -> object:
        key = (file, name)
        if key not in self._constants:
            found = self.types._module_alias(file, name)
            held: object = _NOT_LITERAL
            if found is not None and found[1] is not None:
                try:
                    held = ast.literal_eval(found[1])
                except (ValueError, SyntaxError, TypeError):
                    held = _NOT_LITERAL
            self._constants[key] = held
        return self._constants[key]

    def _setters_on(self, file: str, func: ast.AST, expression: ast.expr) -> list[ast.stmt]:
        """The statements of *func* calling a function of the corpus, on the chain's root or handed it, that assigns
        the chain's last attribute on its object or a parameter (:meth:`_sets`); none for a name."""
        if not isinstance(expression, ast.Attribute):
            return []
        root = pathcond.chain_root(expression)
        attribute = expression.attr
        found: list[ast.stmt] = []
        for call in walk(func):
            if not isinstance(call, ast.Call):
                continue
            on_root = isinstance(call.func, ast.Attribute) and pathcond.chain_root(call.func.value) == root
            handed = any(isinstance(one, ast.Name) and one.id == root for one in [*call.args, *(k.value for k in call.keywords)])
            if not (on_root or handed):
                continue
            try:
                placed = self.calls.callees(file, func, call)
            except Exception:  # noqa: BLE001 -- a call not placed: read as one that may set it
                placed = None
            if placed is None or not placed.targets or any(
                attribute in self._sets(one.func) or "*" in self._sets(one.func) for one in placed.targets
            ):
                statement = next((one for one in pathcond.ancestors(call) if isinstance(one, ast.stmt)), None)
                if statement is not None and statement not in found:
                    found.append(statement)
        return found

    def _sets(self, func: ast.AST) -> frozenset[str]:
        """The attributes *func* assigns on any name (``self.jobStatus = ...``, ``job.jobStatus = ...``), and every
        one where it calls ``setattr``."""
        key = id(func)
        if key not in self._setters:
            names: set[str] = set()
            for node in walk(func):
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = [node.target] if isinstance(node, ast.AugAssign) else pathcond.targets_of(node)
                    for target in targets:
                        for one in walk(target):
                            if isinstance(one, ast.Attribute):
                                names.add(one.attr)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr":
                    names.add("*")
            self._setters[key] = frozenset(names)
        return self._setters[key]


def _parameters(func: ast.AST) -> set[str]:
    args = getattr(func, "args", None)
    if args is None:
        return set()
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if args.vararg is not None:
        every.append(args.vararg)
    if args.kwarg is not None:
        every.append(args.kwarg)
    return {one.arg for one in every}


def _names_bound(func: ast.AST) -> list[str]:
    found: list[str] = []
    for node in walk(func):
        for target in pathcond.targets_of(node):
            found.extend(name for name, _slot, _unpacked in pathcond.names_bound_by(target))
        if isinstance(node, (ast.For, ast.AsyncFor)):
            found.extend(name for name, _slot, _unpacked in pathcond.names_bound_by(node.target))
    return found
