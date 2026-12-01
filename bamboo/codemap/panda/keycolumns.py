"""What columns a value is, read where its function uses it: the hole of a run's mark (:class:`RunKey`).

A run's mark holds a value -- ``<jediTaskID={jediTaskID}>`` -- and a reader
matching a history row to the run (the querier's F1) asks which column of
the row's class the value is.  A declaration says it where the hole is an
attribute of a name declared as one class; this reads the rest from the
records the build already keeps.

**Forward, where it is used** -- each use a column of the rows a statement
writes or reads, so a column is what the value is there.  The value is
followed as an object is (:func:`bamboo.codemap.objects.follow`): through
the names the function gives it, the calls it is handed to -- whole, inside
a list or a dict, or as a part of an object -- and what a call hands back.
In each function it is held in, by any path:

- a key of a row a statement of the function writes, or a column of a row
  it inserts (:attr:`ReachNode.writes`): ``killJob``'s ``pandaID`` keys the
  job rows it updates;
- a term a statement it runs picks its rows by, filled from the value -- a
  row's own column compared with ``=`` or ``IN``, not excluding, deciding the
  rows (:func:`sqltext.terms`, :func:`sql.bound_values`, as the read side
  reads a bind).

``TaskRefinerThread.runImpl``'s ``jediTaskID`` is the key of the rows
``getTaskParamsWithID_JEDI`` reads, two calls down; ``AdderGen``'s
``peekJobs([self.job_id])`` hands it to ``peekJob``, which selects the job
by ``PandaID``.  Where the walk stops -- a call not placed, ``*args``, its
caps -- the stop says where.

**Backward, in the function.**  A binding reaching the hole whose value is
an attribute of a name declared as one class gives that attribute
(``tmp_id = job.PandaID``); a name bound to a name is read again, as it
runs (:func:`pathcond.surviving_writes`).

**A statement's rows.**  A binding read no further -- a loop's target, a
call's value, an item or a position of one -- is read again as the reader
of the guards' ways reads it (:meth:`heldfrom._Reader.binding_rows`): a
value that is a select item of a statement's rows is that item's column.
``copyArchive``'s ``for (id,) in res`` over ``SELECT PandaID FROM
jobsActive4`` prints ``id``, which is ``JobSpec.PandaID``, as the guard
``int(id) in xmlIDs`` beside it reads it.  A part of the rows that is no one
item -- a row whole, a part of an item -- says so (``row_item``); a binding
some of whose ways are not rows keeps its stop as well.

**Backward, up the callers.**  A parameter is what each call placed at the
function hands it (:meth:`Calls.callers`, :meth:`Calls.handed`), read
backward there in the same way, up to :data:`CALLERS_UP` calls; the columns
are every caller's.  ``recordRetryHistoryJEDI``'s ``newPandaID`` is
``JobSpec.PandaID`` and ``JobSpec.jobsetID``: ``insertNewJob`` hands it
``job.PandaID`` at one call and ``job.jobsetID`` at another.  The uses are
not followed at a caller: what the value is used as is read where the key
is.  A parameter a call leaves to its default holds the default, read
where the function's signature writes it.  Where no call is placed, a
call's ``*args`` or ``**kwargs`` may fill it, or the callers go further up,
the stop says so.  On pin k the uses alone had named
all but 3 pair holes; on pin m 66 of the 382 run keys stopping at a
parameter are named this way.

**A field of a class holding no row.**  ``AdderGen.job_id``,
``Closer.panda_id``: the attribute of a class no table is held by is no
row's column, so the field is read in its class -- each assignment of it,
read backward there, and each method reading it, read forward there:
``Closer.__init__``'s ``self.panda_id = job.PandaID``.

**Spelled as the class declares it.**  A table's column is the attribute of
the class the table holds (:func:`bamboo.codemap.objects.table_classes`)
declared by that name, case aside (``jeditaskid`` is
``JediTaskSpec.jediTaskID``).  A table no class holds, or a column its class
does not declare, gives no column: no history row has it, and the why names
it where nothing else is named.
"""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING, Callable, Optional, cast

from bamboo.codemap import callfacts, objects, pathcond, reach
from bamboo.codemap import calls as C
from bamboo.codemap.models import (
    BIND_ELEMENT,
    KEY_USE_INSERT,
    KEY_USE_KEY,
    KEY_USE_TERM,
    MAP_KEY,
    KeyStop,
    KeyUse,
    MadeString,
    MapFragment,
    RowAggregate,
    RunKey,
    SourceModule,
    StringPart,
)
from bamboo.codemap.panda import changes, sql, sqltext
from bamboo.codemap.panda import objects as panda_objects
from bamboo.codemap.panda.objects import is_parameter
from bamboo.codemap.panda.recognizers import progress
from bamboo.codemap.reaching import reaching

if TYPE_CHECKING:
    from bamboo.codemap.panda import heldfrom

#: How many calls up a parameter is read at its callers.
CALLERS_UP = 6

#: ``(name, binding, file, function) -> (the ways ending at a statement's rows, whether every way does)``:
#: :meth:`heldfrom._Reader.binding_rows`.
RowItems = Callable[
    [ast.Name, ast.AST, str, ast.AST], tuple[list["heldfrom.RowItem"], bool]
]


class Reader:
    """The columns of values, read in the functions of *fragment*'s reach record."""

    def __init__(
        self,
        fragment: MapFragment,
        modules: list[SourceModule],
        calls: C.Calls,
        names: reach._Names,
        funcs: dict[str, tuple[str, ast.AST]],
        follow: Callable[[str, str, int], objects.ObjectReach],
        row_items: Optional[RowItems] = None,
    ):
        self.calls = calls
        #: :meth:`heldfrom._Reader.binding_rows`, where the build reads the guards' ways.
        self.row_items = row_items
        self.types = calls.types
        self.trees = {module.rel_path: module.tree for module in modules}
        self.names = names
        self.funcs = funcs
        #: :func:`objects.follow` on the reach record, read once per state by its caller's cache.
        self.follow = follow
        self.rows = {row.owner: row for row in fragment.reach_graph}
        self.tables = objects.table_classes(fragment.entities)
        #: The classes a table holds: a column of one is a row's.
        self.holding = frozenset(cls for cls in self.tables.values() if cls)
        self.declared = {
            cls: {name.lower(): name for name in attributes}
            for cls, attributes in progress.spec_attributes(modules).items()
        }
        self.paths = panda_objects.Paths()
        self._executions: dict[int, list[sql.Execution]] = {}
        #: (statement, bind) -> the paths of its function the bind is filled with (:meth:`_filled`).
        self._binds: dict[tuple[int, str], frozenset[str]] = {}
        #: The states each follow of the reading in progress reads (:meth:`read`'s *states*).
        self._states = objects.MAX_STATES
        #: Where the reading in progress keeps the constants its ways end at (:meth:`read`'s *literals*).
        self._literals: Optional[list[object]] = None
        #: Where the reading in progress keeps the strings made from parts its ways end at (:meth:`read`'s *made*).
        self._made: Optional[list[tuple[str, ast.AST, ast.expr, str]]] = None
        #: Where the reading in progress keeps the columns the value's elements are (:meth:`read`'s *listed*).
        self._listed: Optional[list[str]] = None
        #: Where the reading in progress keeps the uses naming the value a row's column (:meth:`read`'s *uses*).
        self._uses: Optional[list[KeyUse]] = None
        #: Where the reading in progress keeps the texts its ways end at that string methods make of one other value,
        #: as ``(file, function, that value, through)`` (:meth:`read`'s *transformed*).
        self._through: Optional[list[tuple[str, ast.AST, ast.expr, str]]] = None
        #: The values being read through a transform (:meth:`_transformed`): one bound to a transform of itself in a
        #: loop (``name = name.strip()``) is read once.
        self._through_active: set[int] = set()
        #: How many calls' returns the reading in progress is inside (:meth:`_returned`).
        self._down = 0
        #: The calls :meth:`_returned` reads down from, innermost last: each callee placed, the call, the caller's *up*.
        self._entered: list[tuple[C.Target, C.CallSite, int]] = []

    def _literal(self, node: Optional[ast.AST]) -> None:
        """Keep *node*, a way's end, where it is a constant and the reading keeps them (:meth:`read`)."""
        if self._literals is not None and isinstance(node, ast.Constant):
            self._literals.append(node.value)

    def _made_at(self, file: str, func: ast.AST, node: Optional[ast.AST], at: str) -> None:
        """Keep *node*, a way's end at *at* in *func*, where it is a string made from parts (:func:`made_parts`) and
        the reading keeps them (:meth:`read`)."""
        if self._made is not None and isinstance(node, ast.expr) and made_parts(node) is not None:
            self._made.append((file, func, node, at))

    def _through_at(self, file: str, func: ast.AST, node: Optional[ast.AST]) -> None:
        """Keep *node*, a way's end in *func*, where it is a text string methods make of one other value
        (:func:`transformed`) and the reading keeps them (:meth:`read`)."""
        if self._through is None or node is None:
            return
        shape = transformed(node)
        if shape is not None:
            self._through.append((file, func, *shape))

    def _use(self, column: Optional[str], kind: str, file: str, func: ast.AST, line: int, held: str) -> None:
        """Keep the use at *line* of *func* naming the value *column*, held there by the path *held*, where the
        reading keeps them (:meth:`read`)."""
        if self._uses is not None and column is not None:
            self._uses.append(
                KeyUse(column=column, kind=kind, statement=f"{file}::{C.def_name(func)}@{line}", held=held)
            )

    def holds_rows(self, column: str) -> bool:
        """Whether ``Class.attribute`` *column* is a column of a class a table holds."""
        return column.partition(".")[0] in self.holding

    def read(
        self,
        file: str,
        func: ast.AST,
        node: ast.expr,
        states: int = objects.MAX_STATES,
        literals: Optional[list[object]] = None,
        made: Optional[list[MadeString]] = None,
        listed: Optional[list[str]] = None,
        uses: Optional[list[KeyUse]] = None,
        transformed: Optional[list[RunKey]] = None,
    ) -> tuple[list[str], list[KeyStop]]:
        """``(columns, stops)`` of the value *node* holds in *func*: the columns sorted; the stops where each reading
        ended without a row's column, what the value is bound to first, then its uses, each follow of them reading
        at most *states* states.  With *literals*, the constants the ways a stop says ``a literal`` end at are put
        in it: a caller's, a default, one a name is bound to.  With *made*, each string made from parts a way ends
        at is put in it, part by part, each value part read as a value is here, one level deep
        (:class:`MadeString`).  With *listed*, the columns a use reads the value as a list of are put in it: a
        statement's ``IN`` list filled with the value, and, where neither the value's bindings nor its uses name a
        column of a class holding rows, with a list of its elements (:meth:`_elements`), whose columns are then
        among the columns too -- a list of keys, each a row's.  With *uses*, each use naming the value a row's
        column is put in it, sorted, once (:class:`KeyUse`).  With *transformed*, each other value a way ends at a
        text string methods make of (:func:`transformed`) is put in it, read as a key is, with the transform
        (:attr:`RunKey.transformed_from`).

        An attribute of a name declared as a class holding rows is that column
        and nothing else is read: the declaration says it.
        """
        ended: Optional[list[tuple[str, ast.AST, ast.expr, str]]] = [] if made is not None else None
        found_uses: Optional[list[KeyUse]] = [] if uses is not None else None
        through: Optional[list[tuple[str, ast.AST, ast.expr, str]]] = [] if transformed is not None else None
        held, self._literals = self._literals, literals
        held_made, self._made = self._made, ended
        held_listed, self._listed = self._listed, listed
        held_uses, self._uses = self._uses, found_uses
        held_through, self._through = self._through, through
        try:
            found = self._read(file, func, node, states)
        finally:
            self._literals = held
            self._made = held_made
            self._listed = held_listed
            self._uses = held_uses
            self._through = held_through
        if made is not None and ended:
            seen: set[int] = set()
            for at_file, at_func, string, at in ended:
                if id(string) in seen:
                    continue
                seen.add(id(string))
                made.append(self._string(at_file, at_func, string, at, states))
            # A part's own reading set the state count again.
            self._states = states
        if uses is not None and found_uses:
            once = {(one.column, one.statement, one.kind, one.held): one for one in found_uses}
            uses.extend(once[key] for key in sorted(once))
        if transformed is not None and through:
            read_through: set[int] = set()
            for at_file, at_func, value, how in through:
                if id(value) in read_through or id(value) in self._through_active:
                    continue
                read_through.add(id(value))
                self._through_active.add(id(value))
                try:
                    transformed.append(self._transformed(at_file, at_func, value, how, states))
                finally:
                    self._through_active.discard(id(value))
            # The value's own reading set the state count again.
            self._states = states
        return found

    def _transformed(self, file: str, func: ast.AST, value: ast.expr, through: str, states: int) -> RunKey:
        """*value*, which a way's text is made of by string methods at *func* (:func:`transformed`), read as a key is,
        with the transform *through*."""
        made: list[MadeString] = []
        uses: list[KeyUse] = []
        inner: list[RunKey] = []
        columns, stops = self.read(file, func, value, states, made=made, uses=uses, transformed=inner)
        return RunKey(
            expression=ast.unparse(value),
            columns=columns,
            stops=stops,
            made=made,
            uses=uses,
            through=through,
            transformed_from=inner,
        )

    def _string(self, file: str, func: ast.AST, node: ast.expr, at: str, states: int) -> MadeString:
        """*node*, a string made from parts at *at* in *func*, part by part: each value read as :meth:`read` reads
        one, its own made strings left as stops."""
        parts: list[StringPart] = []
        for part in made_parts(node) or []:
            if isinstance(part, str):
                parts.append(StringPart(text=part))
                continue
            columns, stops = self.read(file, func, part, states)
            parts.append(StringPart(expression=ast.unparse(part), columns=columns, stops=stops))
        return MadeString(at=at, parts=parts)

    def _read(
        self, file: str, func: ast.AST, node: ast.expr, states: int
    ) -> tuple[list[str], list[KeyStop]]:
        found: set[str] = set()
        bound: list[KeyStop] = []
        uses: list[KeyStop] = []
        seen: set[tuple[str, str]] = set()
        owner = self.names.of(func) or ""
        node = callfacts.unconverted(self.types, file, func, node)
        self._states = states
        try:
            self._backward(file, func, owner, node, found, bound, seen)
            if isinstance(node, ast.Attribute) and any(
                self.holds_rows(one) for one in found
            ):
                return sorted(found), []
            used: set[str] = set()
            self._forward(owner, self.paths.of(func, node), used, uses)
            if self._listed is not None and not any(self.holds_rows(one) for one in found | used):
                used |= set(self._elements(owner, self.paths.of(func, node)))
            if not any(self.holds_rows(one) for one in used) and not uses:
                uses.append(_stop("no_use", at=_short(owner)))
            found |= used
        except Exception as error:  # noqa: BLE001 -- a key unread, not the build's end
            uses.append(_stop("failed", what=type(error).__name__))
        return sorted(found), _merged([*bound, *uses])

    # -- the readings --------------------------------------------------------- #

    def _elements(self, owner: str, held: frozenset[str]) -> list[str]:
        """The columns of a class holding rows the elements of the list *owner* holds by the paths *held* are, read
        where they are used: a term whose bind is filled with a list holding them (:meth:`_used`'s *elements*), an
        ``IN`` list's, a new list among them -- reassignShare's ``jedi_task_ids`` handed to ``create_shards``, whose
        shards it runs ``jediTaskID IN (...)`` with.  A bind of one element, a write's key, is not read there -- the
        walk of elements is loose (BJ-6 (b)) -- but where a loop goes over the list held whole, its target is an
        element, read forward as a value is (:meth:`_turned`).  Where the walk stops short of a column it names none,
        and its stops are not kept: the value's own reading says them.  The columns found go into *listed* too."""
        found: set[str] = set()
        self._forward(owner, frozenset(path + "[]" for path in held), found, [], elements=True)
        found |= self._turned(owner, held)
        columns = sorted(one for one in found if self.holds_rows(one))
        if self._listed is not None:
            self._listed.extend(columns)
        return columns

    def _turned(self, owner: str, held: frozenset[str]) -> set[str]:
        """The columns the targets of the loops over the list *owner* holds by the paths *held* are used as: in each
        function the list is followed whole into (:func:`objects.follow`'s *held*), each ``for t in p`` over a path p
        holding it whole (a :data:`BIND_ELEMENT` binding of ``p[]``) binds t to an element, and t's uses are read as
        a value's (:meth:`_forward`): a write's key, a term's bind, the calls it is handed to.  job_api.reassign's
        ``job_ids``, handed whole to ``TaskBuffer.reassignJobs``, whose ``for tmp_id in ids`` hands each to
        ``resetJob`` and ``resetDefinedJob`` as the job row's key: ``JobSpec.PandaID``."""
        found: set[str] = set()
        for path in sorted(held):
            reach = self.follow(owner, path, self._states)
            for at, paths in sorted(reach.held.items()):
                row = self.rows.get(at)
                if row is None:
                    continue
                elements = {one + "[]" for one in paths}
                for binding in row.bindings:
                    if binding.how == BIND_ELEMENT and binding.path in elements and binding.name.isidentifier():
                        self._forward(at, frozenset({binding.name}), found, [])
        return found

    def _forward(
        self,
        owner: str,
        held: frozenset[str],
        found: set[str],
        stops: list[KeyStop],
        elements: bool = False,
    ) -> None:
        """The columns the value *owner* holds by the paths *held* is used as, wherever it is followed from there; where the walk stops short, the stop.

        Read again where a field's reading has read it (:meth:`_field`): the stops go to the list asked for.
        """
        for path in sorted(held):
            reach = self.follow(owner, path, self._states)
            for at, paths in reach.held.items():
                if at in self.funcs:
                    self._used(at, *self.funcs[at], set(paths), found, stops, elements)
            for site in reach.holes:
                kind = "spread" if site.how == objects.NO_PARAMETER else "hole"
                stops.append(_stop(kind, at=f"{_short(site.owner)}:{site.line}"))
            if reach.cut:
                what = "paths" if reach.cut == objects.HELD_SPENT else "states"
                stops.append(_stop("cut", what=what, at=_short(owner)))
            for site in reach.capped:
                stops.append(
                    _stop(
                        "capped",
                        name=site.how[len(_CAPPED) :],
                        at=f"{_short(site.owner)}:{site.line}",
                    )
                )

    def _used(
        self,
        owner: str,
        file: str,
        func: ast.AST,
        held: set[str],
        found: set[str],
        stops: list[KeyStop],
        elements: bool = False,
    ) -> None:
        """The columns *func* uses the value held by the paths *held* as -- its writes' keys, its statements' terms -- a path matched part by part (:func:`objects._holds`).

        With *elements*, *held* holds elements of a list: a term whose bind is filled with a list holding them is
        read (:meth:`_filled`'s *elements*) -- an ``IN`` list's, the only bind a list fills --, and no write's key.
        A scalar bind filled with a name whose elements a walk says *held* holds is not: ``nRowDone`` and ``nDiff``,
        both ``self.cur.rowcount``, summed into a map whose keys a loop binds to ``datasetID`` (ppEventServiceJob)."""
        row = self.rows.get(owner)
        if row is None:
            return
        here = _short(owner)
        for write in row.writes if not elements else []:
            named = [
                *((KEY_USE_KEY, one) for one in write.keys),
                *((KEY_USE_INSERT, one) for one in (write.columns if write.kind == "insert" else [])),
            ]
            for kind, value in named:
                if value.column == MAP_KEY:
                    columns = objects.map_key_columns(value.path, held)
                elif value.path and objects._holds(held, value.path):
                    columns = {value.column}
                else:
                    continue
                for column in sorted(columns):
                    named_column = self._column(
                        write.table,
                        column,
                        f"{here}:{write.lines[0]}",
                        found,
                        stops,
                    )
                    self._use(named_column, kind, file, func, write.lines[0], value.path)
        for run in self._executions_of(func):
            try:
                reading = sqltext.terms(run.reading)
            except Exception:  # noqa: BLE001 -- the statement's terms are not read
                continue
            for term in reading.terms:
                if term.scope != sqltext.ROW or term.excluding or not term.decided:
                    continue
                for key in term.binds:
                    if elements and not key.endswith(sqltext.IN_LIST_SUFFIX):
                        # Only an IN list's bind is filled with a list.
                        continue
                    filling = self._filled_by(file, func, run, key, held, elements)
                    if filling:
                        at_term: set[str] = set()
                        named_column = self._column(
                            term.table,
                            term.column,
                            f"{here}:{run.call.lineno}",
                            at_term,
                            stops,
                        )
                        found |= at_term
                        self._use(named_column, KEY_USE_TERM, file, func, run.call.lineno, filling[0])
                        if self._listed is not None and (elements or key.endswith(sqltext.IN_LIST_SUFFIX)):
                            # A list an IN list is filled with: the column is its elements'.
                            self._listed.extend(sorted(at_term))

    def _filled_by(
        self,
        file: str,
        func: ast.AST,
        run: sql.Execution,
        key: str,
        held: set[str],
        elements: bool = False,
    ) -> list[str]:
        """The paths of *func* holding the value *held* names that *run* fills its bind *key* with, sorted
        (:meth:`_filled`)."""
        self._filled(file, func, run, key, held, elements)
        return sorted(
            path
            for path in self._binds[(id(run), key)]
            if objects._holds(held, path + "[]" if elements else path)
        )

    def _filled(
        self,
        file: str,
        func: ast.AST,
        run: sql.Execution,
        key: str,
        held: set[str],
        elements: bool = False,
    ) -> bool:
        """Whether *run* fills its bind *key* with the value *held* names in *func*: the binds read once per
        statement and bind, as every value read meets the same statements.  With *elements*, whether it fills it
        with a list whose elements *held* names."""
        if (id(run), key) not in self._binds:
            # A function with executions is a definition.
            binds = sql.bound_values(
                cast("ast.FunctionDef | ast.AsyncFunctionDef", func),
                run.varmap or "",
                key,
                run.window,
                across=True,
                at=run,
            )
            if not run.varmap:
                binds = binds + sql.inline_binds(run.call, key)
            self._binds[(id(run), key)] = frozenset(
                path
                for bind in binds
                if pathcond.enclosing_function(bind.value) is func
                for path in self.paths.of(
                    func, callfacts.unconverted(self.types, file, func, bind.value)
                )
            )
        return any(
            objects._holds(held, path + "[]" if elements else path)
            for path in self._binds[(id(run), key)]
        )

    def _column(
        self, table: str, column: str, at: str, found: set[str], stops: list[KeyStop]
    ) -> Optional[str]:
        """*table*'s *column* as the attribute its class declares, put in *found* and returned, or the stop saying why
        it is none (``None``)."""
        cls = self.tables.get(table.rpartition(".")[2].lower())
        spelled = f"{table}.{column}"
        if cls is None:
            stops.append(_stop("no_class", name=spelled, at=at))
            return None
        attribute = self.declared.get(cls, {}).get(column.lower())
        if attribute is None:
            stops.append(_stop("not_declared", name=spelled, what=cls, at=at))
            return None
        named = f"{cls}.{attribute}"
        found.add(named)
        return named

    def _backward(
        self,
        file: str,
        func: ast.AST,
        owner: str,
        node: ast.expr,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int = 0,
    ) -> None:
        """What the bindings of *func* reaching *node* give it: an attribute of a declared name, read again through
        names, and a parameter what its callers hand (:meth:`_handed`), *up* calls up already."""
        at = f"{_short(owner)}:{getattr(node, 'lineno', '?')}"
        if isinstance(node, ast.Attribute):
            root = node.value
            try:
                if isinstance(root, ast.Name) and root.id == "self":
                    held = self.types.method_class(file, func)
                    declared = frozenset({held}) if held is not None else frozenset()
                else:
                    declared = self.types.declared(file, func, root) or frozenset()
            except Exception as error:  # noqa: BLE001 -- a declaration unread, not the build's end
                stops.append(
                    _stop(
                        "declaration_failed", name=_cut(root), what=type(error).__name__
                    )
                )
                return
            if not declared:
                stops.append(_stop("undeclared", name=_cut(root), at=at))
            elif len({cls.name for _where, cls in declared}) > 1:
                names = ", ".join(sorted({cls.name for _where, cls in declared}))
                stops.append(_stop("several", name=_cut(root), what=names, at=at))
            else:
                for where, cls in sorted(declared, key=lambda one: one[0]):
                    column = f"{cls.name}.{node.attr}"
                    found.add(column)
                    if not self.holds_rows(column):
                        self._field(where, cls, node.attr, found, stops, seen)
            return
        # An item or a slice of a list the function makes and only appends to holds what it appended:
        # copyArchive's ``str(jobs[iJob:iJob + nJob])``, ``jobs.append(id)`` for each row's PandaID.
        listed = node.value if isinstance(node, ast.Subscript) else node
        items = appended(func, listed, self.calls, file) if isinstance(listed, ast.Name) else None
        if items is not None:
            for item in items:
                item = callfacts.unconverted(self.types, file, func, item)
                self._backward(file, func, owner, item, found, stops, seen, up)
            return
        # One a comprehension makes holds its elements: copyArchive's ``jediJobs[iJob:iJob + nJob]`` of
        # ``jediJobs = [p for (p,) in res]``.
        if isinstance(node, ast.Subscript) and isinstance(listed, ast.Name) and comprehension_list(func, listed):
            self._backward(file, func, owner, listed, found, stops, seen, up)
            return
        # A text joined of a list's elements, a sorted copy, a difference: the elements of the list read.
        inner = joined(node) or _copied(node) or _operand(node, func, self.calls, file) or comprehended(node)
        if inner is not None:
            inner = callfacts.unconverted(self.types, file, func, inner)
            self._backward(file, func, owner, inner, found, stops, seen, up)
            return
        if not isinstance(node, ast.Name):
            stops.append(_stop("value", what=_kind(node), at=at))
            self._literal(node)
            self._made_at(file, func, node, at)
            self._through_at(file, func, node)
            return
        if (owner, f"{node.id}@{id(node)}") in seen:
            return
        seen.add((owner, f"{node.id}@{id(node)}"))
        clause = pathcond.comprehension_clause(func, node.id, node)
        if clause is not None:
            # A name a comprehension's own ``for`` binds is an element of the clause's iterable, read as a loop's
            # (``p`` of copyArchive's ``[p for (p,) in res]``); the function's bindings of the name are not it.
            over = callfacts.unconverted(self.types, file, func, clause.iter)
            stop = _stop("element", name=node.id, what=_kind(over), at=f"{_short(owner)}:{getattr(node, 'lineno', '?')}")
            self._at_binding(file, func, node, clause, stop, found, stops)
            return
        entry, bindings = self._reaching(func, node.id, node)
        if entry:
            self._handed(file, func, owner, node.id, found, stops, seen, up)
        elif not bindings:
            stops.append(_stop("outside", name=node.id, at=_short(owner)))
        for binding in bindings:
            where = f"{_short(owner)}:{getattr(binding.site, 'lineno', '?')}"
            value = binding.value
            if binding.kind == pathcond.BIND_FOR:
                iterable = getattr(binding.site, "iter", None)
                what = (
                    _kind(callfacts.unconverted(self.types, file, func, iterable))
                    if iterable is not None
                    else "a loop"
                )
                stop = _stop("element", name=node.id, what=what, at=where)
                self._at_binding(file, func, node, binding.site, stop, found, stops)
            elif value is None:
                stop = _stop(
                    "bound", name=node.id, what=f"a {binding.kind} target", at=where
                )
                self._at_binding(file, func, node, binding.site, stop, found, stops)
            elif binding.unpacked:
                if (
                    binding.slot is not None
                    and isinstance(value, (ast.Tuple, ast.List))
                    and len(value.elts) > binding.slot
                ):
                    self._given(
                        file,
                        func,
                        owner,
                        node,
                        binding.site,
                        value.elts[binding.slot],
                        found,
                        stops,
                        seen,
                        up,
                    )
                else:
                    stop = _stop(
                        "bound",
                        name=node.id,
                        what=f"a position of {_kind(callfacts.unconverted(self.types, file, func, value))}",
                        at=where,
                    )
                    self._at_binding(file, func, node, binding.site, stop, found, stops)
            else:
                self._given(
                    file, func, owner, node, binding.site, value, found, stops, seen, up
                )

    def _given(
        self,
        file: str,
        func: ast.AST,
        owner: str,
        node: ast.Name,
        site: ast.AST,
        value: ast.expr,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int,
    ) -> None:
        """What *value*, bound to *node*'s name at *site* of *func*, gives it: a name or an attribute read back
        (:meth:`_backward`), else the binding read as a statement's rows (:meth:`_at_binding`)."""
        value = callfacts.unconverted(self.types, file, func, value)
        if isinstance(value, (ast.Name, ast.Attribute)) or (
            joined(value) or _copied(value) or _operand(value, func, self.calls, file) or comprehended(value)
        ):
            self._backward(file, func, owner, value, found, stops, seen, up)
            return
        at = f"{_short(owner)}:{getattr(value, 'lineno', '?')}"
        stop = _stop("bound", name=node.id, what=_kind(value), at=at)
        self._at_binding(file, func, node, site, stop, found, stops)
        if any(one is stop for one in stops) and isinstance(value, ast.Call):
            if self._returned(file, func, value, found, stops, seen, up):
                stops[:] = [one for one in stops if one is not stop]
        if any(one is stop for one in stops):
            self._made_at(file, func, value, at)
            self._through_at(file, func, value)

    def _returned(
        self,
        file: str,
        func: ast.AST,
        call: ast.Call,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int,
    ) -> bool:
        """What *call*, made in *func*, hands back: each value its placed definitions return, read in each as a value
        here is (:meth:`_backward`), at most :data:`RETURN_HOPS` calls deep -- activator.py 71's ``panda_ids``, what
        ``TaskBuffer.updateInFilesReturnPandaIDs`` returns, the proxy's, its ``retList`` of each row's PandaID.  The
        columns of classes holding rows found are the value's; their readings' stops are kept beside them.  ``True``
        where every value returned names such a column (the binding's own stop then says nothing more); nothing is
        read where the call starts a thread or forwards to a function, whose returns do not come back through it.  A
        returned list the definition appends to (:func:`listed`) makes the value a list of those columns' values
        (:meth:`read`'s *listed*)."""
        if self._down >= RETURN_HOPS:
            return False
        placed = self.calls.callees(file, func, call)
        if placed.thread or placed.forwarded or not placed.targets:
            return False
        named: set[str] = set()
        ended: list[KeyStop] = []
        every = True
        self._down += 1
        try:
            for target in placed.targets:
                callee = self.names.of(target.func) or ""
                # A parameter of the callee is what this call hands it (:meth:`_handed`), not its other callers'.
                self._entered.append((target, C.CallSite(file, func, call), up))
                try:
                    for value in C.returns(target.func):
                        got: set[str] = set()
                        value = callfacts.unconverted(self.types, target.file, target.func, value)
                        if isinstance(value, ast.Call):
                            every = self._returned(target.file, target.func, value, got, ended, seen, up) and every
                        elif isinstance(value, (ast.Name, ast.Attribute)):
                            self._backward(target.file, target.func, callee, value, got, ended, seen, up)
                            # A list the definition appends to and returns: the call hands back several of its values.
                            if self._listed is not None and listed(self.types, target.file, target.func, value, self.calls):
                                self._listed.extend(sorted(one for one in got if self.holds_rows(one)))
                        else:
                            ended.append(_stop("value", what=_kind(value), at=f"{_short(callee)}:{getattr(value, 'lineno', '?')}"))
                        rows = {one for one in got if self.holds_rows(one)}
                        every = every and bool(rows)
                        named |= rows
                finally:
                    self._entered.pop()
        finally:
            self._down -= 1
        if not named:
            return False
        found |= named
        stops.extend(ended)
        return every

    def _at_binding(
        self,
        file: str,
        func: ast.AST,
        node: ast.Name,
        site: ast.AST,
        stop: KeyStop,
        found: set[str],
        stops: list[KeyStop],
    ) -> None:
        """The reading of *node* stopped at its binding *site* (*stop*): the binding read again as a statement's rows
        (:attr:`row_items`).  A way that is a select item whole is its column, spelled as the table's class declares
        it (:meth:`_column`) -- where the statement's texts give the item different columns, the one attribute their
        classes all declare them (:meth:`_texts_attribute`); one that is the rows but no one item whole says so
        (``row_item``); *stop* stands unless every way is the rows."""
        items: list = []
        every = False
        if self.row_items is not None:
            try:
                items, every = self.row_items(node, site, file, func)
            except Exception:  # noqa: BLE001 -- the binding unread as rows: its stop stands
                items, every = [], False
        if not every:
            stops.append(stop)
        where = stop.at[0] if stop.at else ""
        for item in items:
            if item.whole and item.column:
                table, _dot, column = item.column.rpartition(".")
                self._column(table, column, where, found, stops)
            elif item.whole and item.attr and self.holds_rows(item.attr):
                found.add(item.attr)
            elif item.whole and (attribute := self._texts_attribute(item.texts)):
                found.add(attribute)
            else:
                what = item.why or (
                    f"a value made from {item.column} ({item.made})"
                    if item.made and item.column
                    else f"a part of {item.column}"
                    if item.column
                    else ""
                )
                stop = _stop("row_item", name=item.site, what=what, at=where)
                if item.whole and item.aggregate is not None:
                    stop.aggregate = self._aggregate(item.aggregate)
                stops.append(stop)

    def _aggregate(self, aggregate) -> Optional[RowAggregate]:
        """*aggregate* (:class:`sqltext.Aggregate`) with its columns as their tables' classes declare them; ``None``
        where its own column's is not (``COUNT(*)`` has none)."""
        column = self._declared(aggregate.table, aggregate.column) if aggregate.column else ""
        if column is None:
            return None
        return RowAggregate(
            fn=aggregate.fn,
            column=column,
            value=aggregate.value,
            group_by=[
                self._declared(table, name) or (f"{table}.{name}" if table else name)
                for table, name in aggregate.group_by
            ],
            counted=[
                self._declared(table, name) or (f"{table}.{name}" if table else name)
                for table, name in aggregate.counted
            ],
        )

    def _declared(self, table: str, column: str) -> Optional[str]:
        """``Class.attribute`` of *table*'s *column*, as :meth:`_column` spells it, or ``None``."""
        cls = self.tables.get(table.rpartition(".")[2].lower())
        attribute = self.declared.get(cls, {}).get(column.lower()) if cls is not None else None
        return f"{cls}.{attribute}" if attribute is not None else None

    def _texts_attribute(self, texts: tuple[str, ...]) -> str:
        """The one ``Class.attribute`` the columns *texts* (``table.column``, each text's) are all declared as --
        ``jobsDefined4``'s and ``jobsActive4``'s ``PandaID`` are ``JobSpec.PandaID`` --, else ``""``: a text with no
        such item, a column no class declares, or two attributes."""
        declared = {self._declared(*text.rsplit(".", 1)) if "." in text else None for text in texts}
        return declared.pop() or "" if len(declared) == 1 else ""

    def _handed(
        self,
        file: str,
        func: ast.AST,
        owner: str,
        name: str,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int,
    ) -> None:
        """What each call placed at *func* hands its parameter *name*, read backward at the caller (:meth:`_backward`),
        up to :data:`CALLERS_UP` calls; where a call says nothing of it, the stop.  Where *func* is a callee read down
        from a call's value (:meth:`_returned`), what that call hands it alone, at the caller's own *up*: api/v1
        get_user_attributes' ``clean_user_id(user_raw)`` returns a value of its ``user_raw``, not of the names
        clean_user_id's other callers hand it."""
        entered = next((one for one in reversed(self._entered) if one[0].func is func), None)
        if entered is not None:
            callee, site, at_up = entered
            self._hand(file, func, owner, name, callee, site, found, stops, seen, at_up)
            return
        if (owner, f"{name}@parameter") in seen:
            return
        seen.add((owner, f"{name}@parameter"))
        if up >= CALLERS_UP:
            stops.append(
                _stop("callers_up", name=name, what=str(CALLERS_UP), at=_short(owner))
            )
            return
        tree = self.trees.get(file)
        target = C.Target(
            file, func, pathcond.class_of(tree, func) if tree is not None else None
        )
        try:
            sites = self.calls.callers(target)
        except Exception as error:  # noqa: BLE001 -- the callers unread, not the build's end
            stops.append(
                _stop("callers_failed", what=type(error).__name__, at=_short(owner))
            )
            return
        if not sites:
            stops.append(_stop("no_caller", name=name, at=_short(owner)))
        for site in sites:
            self._hand(file, func, owner, name, target, site, found, stops, seen, up + 1)

    def _hand(
        self,
        file: str,
        func: ast.AST,
        owner: str,
        name: str,
        target: C.Target,
        site: C.CallSite,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int,
    ) -> None:
        """What the call *site* hands *func*'s parameter *name*, read backward at the caller, *up* calls up
        (:meth:`_handed`)."""
        handed = self.calls.handed(site, target).get(name)
        caller = self.names.of(site.func) or ""
        if handed is None:
            at = f"{_short(caller) or site.file}:{site.call.lineno}"
            stops.append(_stop("handed_spread", name=name, at=at))
            return
        if name not in self.calls.filled(site, target):
            # Left to its default: written in the function's own signature, not at the call.
            at = f"{_short(owner)}:{getattr(handed, 'lineno', '?')}"
            stops.append(_stop("value", what=_kind(handed), at=at))
            self._literal(handed)
            self._made_at(file, func, handed, at)
            self._through_at(file, func, handed)
            return
        value = callfacts.unconverted(self.types, site.file, site.func, handed)
        self._backward(site.file, site.func, caller, value, found, stops, seen, up)

    def _bound(
        self,
        file: str,
        func: ast.AST,
        owner: str,
        name: str,
        value: ast.expr,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
        up: int = 0,
    ) -> None:
        """What *name* is given by *value*, bound to it in *func*: a name or an attribute read back, else the stop saying what it is."""
        value = callfacts.unconverted(self.types, file, func, value)
        if isinstance(value, (ast.Name, ast.Attribute)):
            self._backward(file, func, owner, value, found, stops, seen, up)
            return
        at = f"{_short(owner)}:{getattr(value, 'lineno', '?')}"
        stops.append(_stop("bound", name=name, what=_kind(value), at=at))
        self._made_at(file, func, value, at)
        self._through_at(file, func, value)

    def _reaching(
        self, func: ast.AST, name: str, node: ast.expr
    ) -> tuple[bool, list[pathcond.Binding]]:
        """Whether *func*'s entry binding of the parameter *name* reaches *node*, and the bindings in it that do."""
        bound = [one for one in pathcond.bindings(func, name) if not one.nested]
        sites = list({id(one.site): one.site for one in bound}.values())
        entry = is_parameter(func, name)
        if entry:
            sites = [func.args, *sites]  # type: ignore[attr-defined]
        if not sites:
            return False, []
        try:
            kept = pathcond.surviving_writes(sites, node, as_run=True)
        except Exception:  # noqa: BLE001 -- read as if every binding reached it
            kept = sites
        alive = {id(one) for one in kept}
        return (
            entry and id(func.args) in alive,  # type: ignore[attr-defined]
            [one for one in bound if id(one.site) in alive],
        )

    # -- a field -------------------------------------------------------------- #

    def _field(
        self,
        file: str,
        cls: ast.ClassDef,
        attribute: str,
        found: set[str],
        stops: list[KeyStop],
        seen: set[tuple[str, str]],
    ) -> None:
        """*cls*'s *attribute*, *cls* holding no row, read in its lineage: each assignment of it, and each method reading it."""
        found.add(f"{cls.name}.{attribute}")
        if (f"{file}::{cls.name}", attribute) in seen:
            return
        seen.add((f"{file}::{cls.name}", attribute))
        stops.append(_stop("no_row", name=cls.name))
        for holder_file, holder in self.types.lineage(file, cls):
            for method in pathcond.methods_of(holder):
                owner = self.names.of(method)
                if owner is None:
                    continue
                for value in pathcond.attribute_expressions(method, attribute):
                    self._bound(
                        holder_file,
                        method,
                        owner,
                        f"self.{attribute}",
                        value,
                        found,
                        stops,
                        seen,
                    )
                self._forward(owner, frozenset({f"self.{attribute}"}), found, stops)

    def _executions_of(self, func: ast.AST) -> list[sql.Execution]:
        if id(func) not in self._executions:
            try:
                self._executions[id(func)] = sql.executions(func)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001 -- the reach row has the hole
                self._executions[id(func)] = []
        return self._executions[id(func)]


#: What :attr:`objects.ObjectReach.capped` says before the path not followed.
_CAPPED = objects.PARTS_SPENT.format(path="")


#: The calls a list is read by and not changed: its length, a printed or sorted copy of it.
_READS_A_LIST = frozenset({"len", "str", "repr", "sorted", "list", "tuple", "set"})
#: The methods filling a list or a set made empty, one value each (:func:`appended`).
_FILLERS = frozenset({"append", "add"})
#: How many calls deep :meth:`Reader._returned` reads what a call hands back: the facade's, the proxy module's, and
#: one helper more.
RETURN_HOPS = 3
#: The calls that hand on the elements of what they are handed, as another container.
_COPIES = frozenset({"sorted", "list", "tuple", "set"})
#: The conversions a joined element may go through: ``str(i)`` of each i.
_CONVERTERS = frozenset({"str", "int", "repr"})
#: Python's own string methods a text made of one other value is read through (:func:`transformed`), each with the
#: numbers of constant string arguments it takes; besides them ``S.join(X.split(T))``.
_TEXT_METHODS: dict[str, tuple[int, ...]] = {
    "replace": (2,),
    "lower": (0,),
    "upper": (0,),
    "strip": (0, 1),
    "lstrip": (0, 1),
    "rstrip": (0, 1),
    "removeprefix": (1,),
    "removesuffix": (1,),
}
#: How a transform (:attr:`RunKey.through`) writes the value it is made of.
THROUGH_VALUE = "value"


def appended(
    func: ast.AST, read: ast.Name, calls: Optional["C.Calls"] = None, file: str = ""
) -> Optional[list[ast.expr]]:
    """What the local list *read* reads in *func* holds, where every binding of the name reaching *read* binds it to
    an empty list and the uses of the name those bindings reach only append to it: each value appended --
    copyArchive's ``jobs = []`` at 875 and ``jobs.append(id)`` at 878, read at 885.  A set made ``set()`` and filled by
    ``add`` likewise: reassignShare's ``good_taskid_set``.  The name's other bindings are other lists and are not
    asked: the same ``jobs`` made again for other queries at 754, 857 and 924, or bound to ``jobsMap[site]`` at 907.
    Read where it is sliced, indexed, iterated (by a loop or a comprehension), tested, measured, copied, printed or an
    operand (``shard_taskid_set - good_taskid_set``), and where it is returned: what a caller does with it runs after
    every read here (updateInFilesReturnPandaIDs' ``retList``, printed at 1462 and returned at 1463).  Handed whole to
    a call that changes nothing of it (:func:`changes.call_changes`, with the corpus's *calls*, the call made in *file*):
    ``Client.kill_jobs(jobs, 2)`` at 760 before 761 prints ``str(jobs)``.  ``None`` where anything else is done with
    it -- handed to a call that may change it, or to any call without *calls*, extended, put into, yielded, bound to
    another name -- or nothing is appended."""
    own = [one for one in pathcond.bindings(func, read.id) if not one.nested]
    sites = [one.site for one in own]
    made = (
        {id(site) for site in reaching(pathcond.site_of(read), sites)}
        if sites
        else set()
    )
    if not made or not all(_empty_list(one) for one in own if id(one.site) in made):
        return None
    values: list[ast.expr] = []
    for node in C.own_nodes(func):
        if not (
            isinstance(node, ast.Name)
            and node.id == read.id
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        if not any(
            id(site) in made for site in reaching(pathcond.site_of(node), sites)
        ):
            continue
        parent = getattr(node, "parent", None)
        if isinstance(parent, ast.Attribute):
            call = getattr(parent, "parent", None)
            if not (
                parent.attr in _FILLERS
                and isinstance(call, ast.Call)
                and call.func is parent
                and len(call.args) == 1
            ):
                return None
            values.append(call.args[0])
        elif (
            isinstance(parent, ast.Subscript)
            and parent.value is node
            and isinstance(parent.ctx, ast.Load)
        ):
            continue
        elif isinstance(parent, ast.Call) and node in parent.args:
            if not (
                isinstance(parent.func, ast.Name) and parent.func.id in _READS_A_LIST
            ) and (
                calls is None or changes.call_changes(calls, file, func, parent, read.id)
            ):
                return None
        elif isinstance(parent, ast.Return):
            continue
        elif isinstance(parent, ast.comprehension):
            if parent.iter is not node:
                return None
        elif not isinstance(
            parent,
            (
                ast.If,
                ast.While,
                ast.IfExp,
                ast.UnaryOp,
                ast.BoolOp,
                ast.Compare,
                ast.For,
                ast.BinOp,
                ast.FormattedValue,
            ),
        ):
            return None
        elif isinstance(parent, ast.For) and parent.iter is not node:
            return None
    return values or None


def _empty_list(binding: pathcond.Binding) -> bool:
    """Whether *binding* binds its name, whole, to ``[]`` or ``set()``."""
    value = binding.value
    return (
        binding.kind in (pathcond.BIND_ASSIGN, pathcond.BIND_ANNOTATED)
        and not binding.unpacked
        and (
            (isinstance(value, ast.List) and not value.elts)
            or (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "set"
                and not value.args
                and not value.keywords
            )
        )
    )


def listed(types, file: str, func: ast.AST, node: ast.expr, calls: Optional["C.Calls"] = None) -> bool:
    """Whether *node* prints several values of a list :func:`appended` reads (with the corpus's *calls*) or a
    comprehension makes (:func:`comprehended`, :func:`comprehension_list`) -- the list, a slice of it, a sorted copy,
    a text joined of its elements (:func:`joined`), or a difference of it and another."""
    node = callfacts.unconverted(types, file, func, node)
    if isinstance(node, ast.Subscript):
        if not isinstance(node.slice, ast.Slice):
            return False
        node = node.value
    if comprehended(node) is not None:
        return True
    inner = joined(node) or _copied(node) or _operand(node, func, calls, file)
    if inner is not None:
        return listed(types, file, func, inner, calls)
    return isinstance(node, ast.Name) and (
        appended(func, node, calls, file) is not None or comprehension_list(func, node)
    )


def comprehended(node: ast.AST) -> Optional[ast.Name]:
    """The element of a list or set comprehension that is, converted or not, a name: each of the value's elements is
    that name's value, the one its own ``for`` binds or the function's (copyArchive's ``[p for (p,) in res]``).
    ``None`` for anything else -- a generator, whose ``str()`` prints no value (:func:`joined` reads one a join
    consumes), an element made of a name (``row[0]``)."""
    if not isinstance(node, (ast.ListComp, ast.SetComp)):
        return None
    element = node.elt
    while isinstance(element, ast.Call) and isinstance(element.func, ast.Name) and element.func.id in _CONVERTERS:
        if len(element.args) != 1 or element.keywords:
            return None
        element = element.args[0]
    return element if isinstance(element, ast.Name) else None


def comprehension_list(func: ast.AST, name: ast.Name) -> bool:
    """Whether every binding of the name *name* reads in *func* that reaches the read is an ``=`` of a comprehension
    :func:`comprehended` reads: a list the function makes, its elements the comprehension's (copyArchive's
    ``jediJobs = [p for (p,) in res]`` at 627, read at 633).  The name's other bindings are other values and are not
    asked, as :func:`appended` does not ask them (``jediJobs`` made again and appended to at 697 and after).  Not a
    parameter, whose callers hand it on the ways no binding is taken."""
    if is_parameter(func, name.id):
        return False
    own = [one for one in pathcond.bindings(func, name.id) if not one.nested]
    sites = [one.site for one in own]
    made = {id(site) for site in reaching(pathcond.site_of(name), sites)} if sites else set()
    return bool(made) and all(
        one.kind == pathcond.BIND_ASSIGN
        and one.value is not None
        and comprehended(one.value) is not None
        for one in own
        if id(one.site) in made
    )


def joined(node: ast.AST) -> Optional[ast.expr]:
    """What ``sep.join(X)`` joins the elements of: X a name, or the iterable of a comprehension of one ``for`` and no
    ``if`` whose element is its target, converted or not -- reassignShare's ``",".join([str(i) for i in
    good_taskid_set])`` joins good_taskid_set's.  ``None`` for anything else."""
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and isinstance(node.func.value, (ast.Constant, ast.Name))
        and len(node.args) == 1
        and not node.keywords
    ):
        return None
    joins = node.args[0]
    if isinstance(joins, ast.Name):
        return joins
    if not isinstance(joins, (ast.ListComp, ast.GeneratorExp, ast.SetComp)) or len(joins.generators) != 1:
        return None
    clause = joins.generators[0]
    element = joins.elt
    while isinstance(element, ast.Call) and isinstance(element.func, ast.Name) and element.func.id in _CONVERTERS:
        if len(element.args) != 1 or element.keywords:
            return None
        element = element.args[0]
    if clause.ifs or not (isinstance(clause.target, ast.Name) and isinstance(element, ast.Name)):
        return None
    return clause.iter if element.id == clause.target.id else None


def transformed(node: ast.AST) -> Optional[tuple[ast.expr, str]]:
    """``(X, through)`` where *node* is a text Python's own string methods make of the one value X with constant
    arguments -- ``S.join(X.split(T))`` (S and T strings, T not empty: X with each T as S), ``X.replace(A, B)``,
    ``X.lower()``, ``X.upper()``, ``X.strip(C)`` and its sides, ``X.removeprefix(C)``, ``X.removesuffix(C)``, one
    inside another, no keyword --, *through* the call with X written :data:`THROUGH_VALUE`: JobGenerator.start's
    ``"_".join(workQueue.queue_name.split(" "))`` is ``workQueue.queue_name`` and ``'_'.join(value.split(' '))``.
    X is a name, an attribute or a subscript.  ``None`` for anything else: a datetime's ``replace(tzinfo=None)``
    takes a keyword, an item of a split is no text made of the value, a join of a list's elements is
    :func:`joined`'s."""
    if not isinstance(node, ast.Call):
        return None
    return _through(node)


def _through(node: ast.expr) -> Optional[tuple[ast.expr, str]]:
    """:func:`transformed` of *node*, which may be X itself."""
    if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
        return node, THROUGH_VALUE
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)) or node.keywords:
        return None
    method, receiver, args = node.func.attr, node.func.value, node.args
    if method == "join":
        split = args[0] if len(args) == 1 else None
        if not (
            _text(receiver)
            and isinstance(split, ast.Call)
            and isinstance(split.func, ast.Attribute)
            and split.func.attr == "split"
            and not split.keywords
            and len(split.args) == 1
            and _text(split.args[0])
            and cast(ast.Constant, split.args[0]).value
        ):
            return None
        inner = _through(split.func.value)
        if inner is None:
            return None
        sep, by = cast(ast.Constant, receiver).value, cast(ast.Constant, split.args[0]).value
        return inner[0], f"{sep!r}.join({inner[1]}.split({by!r}))"
    if len(args) not in _TEXT_METHODS.get(method, ()) or not all(_text(one) for one in args):
        return None
    inner = _through(receiver)
    if inner is None:
        return None
    said = ", ".join(repr(cast(ast.Constant, one).value) for one in args)
    return inner[0], f"{inner[1]}.{method}({said})"


def _text(node: Optional[ast.AST]) -> bool:
    """Whether *node* is a constant string."""
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def apply_through(through: str, value: object) -> Optional[str]:
    """What the transform *through* (:attr:`RunKey.through`) makes of *value*, a column's value: ``'_'.join(value
    .split(' '))`` of ``"Express Analysis"`` is ``"Express_Analysis"``.  Only the shapes :func:`transformed` reads,
    of :data:`THROUGH_VALUE`, on a string; ``None`` for anything else."""
    if not isinstance(value, str):
        return None
    try:
        node = ast.parse(through, mode="eval").body
    except SyntaxError:
        return None
    shape = _through(node)
    if shape is None or not (isinstance(shape[0], ast.Name) and shape[0].id == THROUGH_VALUE):
        return None
    return _run_through(node, value)


def _run_through(node: ast.expr, value: str) -> str:
    """*node*, a shape :func:`_through` read, run on *value*."""
    if not isinstance(node, ast.Call):
        return value
    func = cast(ast.Attribute, node.func)
    if func.attr == "join":
        split = cast(ast.Call, node.args[0])
        # _through read both as constant strings.
        joined_by = str(cast(ast.Constant, func.value).value)
        split_by = str(cast(ast.Constant, split.args[0]).value)
        return joined_by.join(_run_through(cast(ast.Attribute, split.func).value, value).split(split_by))
    args = [cast(ast.Constant, one).value for one in node.args]
    return str(getattr(_run_through(func.value, value), func.attr)(*args))


def _copied(node: ast.AST) -> Optional[ast.expr]:
    """X of ``sorted(X)``, ``list(X)``, ``set(X)``, ``tuple(X)``: the same elements; ``None`` otherwise."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _COPIES
        and len(node.args) == 1
        and not node.keywords
    ):
        return node.args[0]
    return None


def _operand(
    node: ast.AST, func: ast.AST, calls: Optional["C.Calls"] = None, file: str = ""
) -> Optional[ast.expr]:
    """A of ``A - B`` and ``A & B`` where A is a list or set :func:`appended` reads -- what the value's elements are
    among (reassignShare's ``shard_taskid_set - good_taskid_set``); ``None`` otherwise, a number's difference among
    them (``max_task - 1`` is no value of max_task's column)."""
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, (ast.Sub, ast.BitAnd))
        and isinstance(node.left, ast.Name)
        and appended(func, node.left, calls, file) is not None
    ):
        return node.left
    return None


def _stop(kind: str, name: str = "", what: str = "", at: str = "") -> KeyStop:
    return KeyStop(kind=kind, name=name, what=what, at=[at] if at else [])


def _merged(stops: list[KeyStop]) -> list[KeyStop]:
    """*stops* once each, those saying one thing at several sites as one, with each site."""
    kept: dict[tuple[str, str, str, str], KeyStop] = {}
    for stop in stops:
        held = kept.setdefault(
            (stop.kind, stop.name, stop.what, stop.aggregate.model_dump_json() if stop.aggregate else ""),
            KeyStop(kind=stop.kind, name=stop.name, what=stop.what, aggregate=stop.aggregate),
        )
        held.at.extend(site for site in stop.at if site not in held.at)
    return list(kept.values())


def _short(owner: str) -> str:
    return owner.rpartition("::")[2]


def _cut(node: ast.AST) -> str:
    text = ast.unparse(node)
    return text if len(text) <= 60 else text[:57] + "..."


#: One conversion of a ``%`` format: ``%s``, ``%-5d``, ``%.2f``; ``%%`` is a percent sign, ``%(name)s`` takes a
#: mapping (not read).
_CONVERSION = re.compile(r"%(\([^)]*\))?[-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[hlL]?([diouxXeEfFgGcrsa%])")


def made_parts(node: ast.AST) -> Optional[list[str | ast.expr]]:
    """*node*'s parts in order -- text, or a value it puts in -- where it is a string made from parts, else ``None``:
    an f-string with a value in it; a ``+`` chain one of whose operands is text (an f-string operand's parts taken in
    place); a ``%`` of text by a tuple, or by one value, where the conversions can be counted against the values and
    none takes a mapping.  Texts side by side are one."""
    parts: list[str | ast.expr] = []
    if isinstance(node, ast.JoinedStr):
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append(value.value)
            else:
                return None
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        operands: list[ast.expr] = []
        todo: list[ast.expr] = [node]
        while todo:
            one = todo.pop()
            if isinstance(one, ast.BinOp) and isinstance(one.op, ast.Add):
                todo.extend([one.right, one.left])
            else:
                operands.append(one)
        if not any(_texty(one) for one in operands):
            return None
        for one in operands:
            if isinstance(one, ast.Constant) and isinstance(one.value, str):
                parts.append(one.value)
            elif isinstance(one, ast.JoinedStr):
                inner = made_parts(one)
                if inner is None:
                    return None
                parts.extend(inner)
            else:
                parts.append(one)
    elif (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Mod)
        and isinstance(node.left, ast.Constant)
        and isinstance(node.left.value, str)
    ):
        template = node.left.value
        values = list(node.right.elts) if isinstance(node.right, ast.Tuple) else [node.right]
        at = 0
        taken = 0
        for match in _CONVERSION.finditer(template):
            parts.append(template[at : match.start()])
            at = match.end()
            if match.group(2) == "%":
                parts.append("%")
                continue
            if match.group(1) is not None or "*" in match.group(0) or taken >= len(values):
                return None
            parts.append(values[taken])
            taken += 1
        if taken != len(values) or any(isinstance(one, ast.Starred) for one in values):
            return None
        parts.append(template[at:])
    else:
        return None
    joined: list[str | ast.expr] = []
    for part in parts:
        if isinstance(part, str):
            if not part:
                continue
            if joined and isinstance(joined[-1], str):
                joined[-1] += part
                continue
        joined.append(part)
    return joined if any(not isinstance(one, str) for one in joined) else None


def _texty(node: ast.expr) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)) or isinstance(node, ast.JoinedStr)


def _kind(node: Optional[ast.AST]) -> str:
    """What *node* is, as a stop says it."""
    if isinstance(node, ast.Constant):
        return "a literal"
    if isinstance(node, ast.Call):
        return f"what {_cut(node.func)}() returns"
    if isinstance(node, ast.Subscript):
        return f"an item of {_cut(node.value)}"
    if isinstance(node, (ast.Name, ast.Attribute)):
        return _cut(node)
    return "a value made from parts"
