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
from typing import Callable, Optional

from bamboo.codemap import pathcond
from bamboo.codemap.astwalk import walk
from bamboo.codemap.calls import UNSET, Calls, CallSite, Route, Target, is_builtin_at
from bamboo.codemap.setters import Setters

#: How many calls a value is followed up to its callers through.
DEPTH = 4

#: A module constant the tests read that is no literal.
_NOT_LITERAL = object()


class Excluder:
    """:meth:`excluded` over the corpus *calls* reads, answers kept per question.

    Limits, each leaving a value open (never excluding it): a binding by a loop, a ``with`` or an unpacking; a
    value built by a call or an operator; a method two calls down setting a chain; more than :data:`DEPTH` calls up.
    """

    def __init__(
        self,
        calls: Calls,
        changed_values: Optional[Callable[[str, ast.AST, ast.AST, ast.expr], tuple[Optional[list[object]], str]]] = None,
    ):
        self.calls = calls
        self.types = calls.types
        self._held: dict[tuple, bool] = {}
        self._constants: dict[tuple[str, str], object] = {}
        self.setters = Setters(calls)
        #: The values an only-changed write of an attribute chain's object puts, read at a node: each way's assigned
        #: constant, none for a way holding the attribute as its row filled it (the panda layer's reader of values);
        #: None where a way is neither (:meth:`by_own_text`).
        self.changed_values = changed_values
        #: For each text site :meth:`by_own_text` read on routes (``file:line``), the outermost call of each route it
        #: found open for some value, with why where a reader of values said: what the build's log says.
        self.open_routes: dict[str, set[str]] = {}
        self._why = ""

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
        setters = self.setters.on(file, func, expression) if chain else []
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
            setters = self.setters.on(file, func, expression) if chain else []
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

    def by_own_text(
        self,
        file: str,
        func: ast.AST,
        call: Optional[ast.Call],
        sites: list[ast.stmt],
        written: list[ast.expr],
        value: object,
        only_changed: bool = False,
    ) -> bool:
        """Whether the text naming the write's table at *call* never runs with each of *written* holding *value*,
        *sites* being the statements only that text's ways run (``updateJob``'s ``sql1 = f"UPDATE
        ATLAS_PANDA.jobsActive4 SET ..."`` under ``else:`` of ``if inJobsDefined:``): one of them never running with
        it is enough, each being on every way of the text.  At a site: a test on its way rules the value out (step 1
        of :meth:`excluded`), with nothing binding the written expression again between the site and the statement
        within one building of the text (a way binding the text's names again builds another);
        or, for a chain on a parameter, every route of calls into the function that can run the site
        (:meth:`_on_routes`) hands a chain never holding it.  *only_changed*: the write puts an attribute only
        where it changed since its object was read (:attr:`SetFrom.only_changed`)."""
        if call is None or not sites or not written or isinstance(func, ast.Module):
            return False
        statement = next((one for one in pathcond.ancestors(call) if isinstance(one, ast.stmt)), None)
        if statement is None or not call.args:
            return False
        # One building of the text: a way that binds a name the text reads again builds another (updateJob's
        # record_job_status_change after 539 reaches it only through the next turn's ``sql1 = ...``).
        rebuilt = [
            one.site
            for name in sorted({node.id for node in walk(call.args[0]) if isinstance(node, ast.Name)})
            for one in pathcond.bindings(func, name)
            if not one.nested
        ]
        for expression in written:
            root = pathcond.chain_root(expression)
            if root is None:
                return False
            chain = isinstance(expression, ast.Attribute)
            setters = self.setters.on(file, func, expression) if chain else []
            between: list[ast.AST] = [one.site for one in pathcond.bindings(func, root) if not one.nested]
            if chain:
                between += [*pathcond.chain_writes(func, ast.unparse(expression)), *setters]
            if not any(
                not any(
                    one is not site
                    and pathcond.leads_to(site, one)
                    and pathcond.leads_to(one, statement, through=rebuilt)
                    for one in between
                )
                and (
                    pathcond.ruled_out_on(site, func, expression, value, self._known(file, func, site), setters)
                    or self._on_routes(file, func, site, root, ast.unparse(expression)[len(root) :], value, only_changed)
                )
                for site in sites
            ):
                return False
        return True

    def _on_routes(
        self, file: str, func: ast.AST, site: ast.stmt, root: str, suffix: str, value: object, only_changed: bool
    ) -> bool:
        """Every route of calls into *func* (:meth:`Calls.routes`) whose constants do not rule *site* out hands its
        parameter *root* something whose *suffix* chain never holds *value*: the parameters *site*'s tests read, as
        each route's constants fill them (:meth:`Calls.route_constant`, through forwarders), decide whether the route
        runs it -- ``TaskBuffer.updateJobs`` forwards ``inJobsDefined`` from ``AtlasAnalWatchDog`` 93's ``False`` and
        from Setupper's ``True``.  A function some caller of which is not placed answers no."""
        if root not in _parameters(func) or any(not one.nested for one in pathcond.bindings(func, root)):
            return False
        tree = self.types.tree(file)
        if tree is None:
            return False
        target = Target(file=file, func=func, cls=pathcond.class_of(tree, func))
        routes, missed = self.calls.routes(target)
        if missed or not routes:
            return False
        tested = {
            one.id
            for guard in pathcond.guards(site, func)
            for one in walk(guard.test)
            if isinstance(one, ast.Name) and one.id in _parameters(func)
        }
        closed = True
        for route in routes:
            constants = {
                name: held
                for name in sorted(tested)
                if (held := self.calls.route_constant(name, target, route.sites)) is not UNSET
            }
            if constants and pathcond.ruled_out_by(site, func, constants):
                continue
            self._why = ""
            if not self._along(route, target, root, suffix, value, only_changed):
                # Every route read, so the log names each one left open.
                said = f"{route.chain[-1]} ({self._why})" if self._why else route.chain[-1]
                self.open_routes.setdefault(f"{file}:{site.lineno}", set()).add(said)
                closed = False
        return closed

    def _along(self, route: Route, target: Target, root: str, suffix: str, value: object, only_changed: bool) -> bool:
        """The chain *root* + *suffix* of the function *target* is, read out along *route*: at each call, what the
        call hands the parameter -- a loop target over one of the caller's parameters read on as that parameter's
        elements (``for job in jobs:``; a display's elements at the next call) --, each assignment to the chain on
        the way never holding *value* and no method setting it; where the chain's root is bound in the caller, step 1
        of :meth:`excluded` there, or -- *only_changed* -- the values the object's changes put
        (:attr:`changed_values`).  A local list handed as the elements is read at each ``append`` of it
        (``datasetManager``'s ``upJobs.append(job)``)."""
        name, element = root, False
        callee = target
        for site in route.sites:
            if isinstance(site.func, ast.Module):
                return False
            handed = self.calls.handed(site, callee).get(name)
            if handed is None:
                return False
            if element and isinstance(handed, ast.Name):
                appended = self._appended(site, handed.id, suffix, value, only_changed)
                if appended is not True:
                    return False
                return True
            arguments = list(handed.elts) if element and isinstance(handed, (ast.List, ast.Tuple)) else [handed]
            if element and not isinstance(handed, (ast.List, ast.Tuple)):
                return False
            following: Optional[tuple[str, bool]] = None
            for argument in arguments:
                if isinstance(argument, ast.Starred):
                    return False
                try:
                    chain = ast.parse(ast.unparse(argument) + suffix, mode="eval").body
                except SyntaxError:
                    return False
                found = self._at_call(site, chain, value, only_changed)
                if found is True:
                    continue
                if found is False:
                    return False
                if following is not None and following != found:
                    return False
                following = found
            if following is None:
                return True
            owned = self.types.method_class(site.file, site.func)
            name, element = following
            callee = Target(site.file, site.func, owned[1] if owned else None)
        return False

    def _at_call(self, site: CallSite, chain: ast.expr, value: object, only_changed: bool) -> "bool | tuple[str, bool]":
        """At one call of a route: True where *chain* never holds *value* there, False where it may, or the name to
        read on at the next call out -- the caller's parameter it hangs from, and whether as that parameter's
        elements."""
        func, file = site.func, site.file
        statement = next((one for one in pathcond.ancestors(site.call) if isinstance(one, ast.stmt)), None)
        root = pathcond.chain_root(chain)
        if statement is None or root is None:
            return False
        is_chain = isinstance(chain, ast.Attribute)
        setters = self.setters.on(file, func, chain) if is_chain else []
        if pathcond.ruled_out_on(site.call, func, chain, value, self._known(file, func, site.call), setters):
            return True
        # What reaches the call on a way that does not bind the root again: a setter or an assignment of the
        # previous turn's element (TaskBuffer.updateJobs' ``proxy.archiveJob(job, ...)``) is another object's.  A
        # setter an assignment of the chain follows on every way decides nothing (setupper's ``activateJobs([job])``
        # before ``job.jobStatus = "finished"``).
        rebinding = [one.site for one in pathcond.bindings(func, root) if not one.nested]
        writes = (
            [
                one
                for one in pathcond.chain_writes(func, ast.unparse(chain))
                if pathcond.leads_to(one, statement, through=rebinding)
            ]
            if is_chain
            else []
        )
        if any(pathcond.leads_to(one, statement, through=[*rebinding, *writes]) for one in setters):
            return False
        if is_chain:
            if not all(self.excluded(file, func, one, pathcond.written_value(one), value) for one in writes):
                return False
            body = getattr(func, "body", None)
            if (
                writes
                and body
                and (any(body[0] is one for one in writes) or not pathcond.leads_to(body[0], statement, through=writes))
            ):
                # Assigned on every way to the call (a kill's ``job.jobStatus = "failed"``): what it holds there is
                # what those assignments put.
                return True
        bound = [one for one in pathcond.bindings(func, root) if not one.nested and pathcond.leads_to(one.site, statement)]
        if root in _parameters(func) and not bound:
            return (root, False)
        listed = _loop_over(bound[0].site, root) if len(bound) == 1 else None
        if (
            listed is not None
            and listed in _parameters(func)
            and not any(not one.nested for one in pathcond.bindings(func, listed))
        ):
            return (listed, True)
        if only_changed and is_chain and self.changed_values is not None:
            put, why = self.changed_values(file, func, site.call, chain)
            if put is not None:
                return value not in put
            self._why = why
        return self.excluded(file, func, site.call, chain, value)

    def _appended(self, site: CallSite, name: str, suffix: str, value: object, only_changed: bool) -> bool:
        """Whether every element the local list *name* holds where *site* hands it never holds *value* by its
        *suffix* chain: the list bound only to an empty display and grown only by ``<name>.append(<one>)``, each
        element read at its ``append`` (:meth:`_at_call` there), with nothing assigning the chain or setting it on a
        way from the ``append`` to the call that keeps the element's binding."""
        func = site.func
        statement = next((one for one in pathcond.ancestors(site.call) if isinstance(one, ast.stmt)), None)
        if statement is None or name in _parameters(func):
            return False
        bindings = [one for one in pathcond.bindings(func, name) if not one.nested]
        if not bindings or any(
            not (isinstance(one.value, ast.List) and not one.value.elts) for one in bindings if one.value is not None
        ):
            return False
        appends = [
            node
            for node in walk(func)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name
            and pathcond.enclosing_function(node) is func
        ]
        if not appends or any(
            not isinstance(one.func, ast.Attribute) or one.func.attr != "append" or len(one.args) != 1 or one.keywords
            for one in appends
        ):
            return False
        for one in appends:
            at = next((up for up in pathcond.ancestors(one) if isinstance(up, ast.stmt)), None)
            if at is None or not pathcond.leads_to(at, statement):
                continue
            try:
                chain = ast.parse(ast.unparse(one.args[0]) + suffix, mode="eval").body
            except SyntaxError:
                return False
            if self._at_call(CallSite(site.file, func, one), chain, value, only_changed) is not True:
                return False
            root = pathcond.chain_root(chain)
            if root is None:
                return False
            rebinding = [binding.site for binding in pathcond.bindings(func, root) if not binding.nested]
            later = [
                *(pathcond.chain_writes(func, ast.unparse(chain)) if isinstance(chain, ast.Attribute) else []),
                *(self.setters.on(site.file, func, chain) if isinstance(chain, ast.Attribute) else []),
            ]
            if any(
                pathcond.leads_to(at, other, through=rebinding) and pathcond.leads_to(other, statement, through=rebinding)
                for other in later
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


def _loop_over(site: ast.AST, name: str) -> Optional[str]:
    """The name *site* loops over where it binds *name* to each element: ``for job in jobs:``, or ``enumerate``'s
    second slot, ``for idxJob, job in enumerate(jobs):`` (``TaskBuffer.updateJobs``); None otherwise."""
    if not isinstance(site, ast.For):
        return None
    target, source = site.target, site.iter
    if (
        isinstance(source, ast.Call)
        and isinstance(source.func, ast.Name)
        and source.func.id == "enumerate"
        and is_builtin_at(source, "enumerate")
        and len(source.args) == 1
        and not source.keywords
        and isinstance(target, ast.Tuple)
        and len(target.elts) == 2
    ):
        target, source = target.elts[1], source.args[0]
    if isinstance(target, ast.Name) and target.id == name and isinstance(source, ast.Name):
        return source.id
    return None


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
