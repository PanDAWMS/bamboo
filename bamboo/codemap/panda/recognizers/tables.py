"""Each table the corpus names, with what the schema and the corpus say of it (:class:`TableRecord`).

A reader asking rows of a kind -- the live-case harness's fetch -- needs four facts it kept by hand: how a row is
named (the table's key, as the class spells it), which tables hold one class's rows and are read together (a
``UNION``'s arms), how a table is partitioned (an archive asked by ``modificationTime``), and when a row was made
(the class's creation column).  The schema says the first and the third, the corpus the second and the fourth.
"""

from __future__ import annotations

import ast
import functools
from typing import TYPE_CHECKING, Callable, Iterable, Optional

from bamboo.codemap import values
from bamboo.codemap.calls import def_name
from bamboo.codemap.models import (
    KEY_CONSTANT,
    SET_BIND,
    SET_LITERAL,
    SET_OBJECT,
    ColumnValues,
    ColumnWrite,
    EntityNode,
    KeyFrom,
    ReadSiteNode,
    SetFrom,
    SourceModule,
    TableRecord,
    TableReference,
)
from bamboo.codemap.panda import sql, sqltext
from bamboo.codemap.panda.attribution import SpecAttributor
from bamboo.codemap.panda.runs import HISTORY_TABLES
from bamboo.codemap.pathcond import functions_with_owner

if TYPE_CHECKING:
    from bamboo.codemap.excluded import Excluder

#: The database's clocks a statement can write.
_DATABASE_CLOCKS = sqltext.DATABASE_CLOCKS


def records(
    modules: Iterable[SourceModule],
    entities: Iterable[EntityNode],
    read_sites: Iterable[ReadSiteNode],
    key_froms: Iterable[KeyFrom],
    attributor: SpecAttributor,
    table_class: Callable[[str], Optional[str]],
    columns: dict[str, frozenset[str]],
    keys: dict[str, frozenset[str]],
    partitions: dict[str, tuple[str, tuple[str, ...]]],
    declaring: dict[str, tuple[str, ...]],
    references: Optional[dict[str, list[sqltext.Reference]]] = None,
) -> list[TableRecord]:
    """One :class:`TableRecord` per table an entity, a read site, a write record or a family names, by its name
    lowered.  Read inside :func:`sql.across_calls` and :func:`sqltext.with_schema`, as the read sites were: a
    family is read off the texts each read site's run has.  *references* are the schema's foreign keys
    (:func:`sqltext.read_references`)."""
    modules, read_sites, key_froms = list(modules), list(read_sites), list(key_froms)
    spellings: dict[str, set[str]] = {}

    def name(spelled: str) -> None:
        if (
            spelled
            and "{" not in spelled
            and "$" not in spelled
            and not sqltext.is_hole(spelled)
        ):
            spellings.setdefault(spelled.lower(), set()).add(spelled)

    by_entity = {entity.name: entity for entity in entities}
    for entity in by_entity.values():
        for spelled in entity.tables:
            name(spelled)
    for site in read_sites:
        for spelled in site.tables:
            name(spelled)
    for key_from in key_froms:
        name(key_from.table)
    families = _families(modules, read_sites)
    for member in families:
        spellings.setdefault(member, set())
    classes = {
        cls: attributor.declared_attributes(cls)
        for cls in sorted(attributor.declared_classes())
    }
    created = _creation(key_froms, classes)
    found = []
    lowered = lowered_classes(attributor)

    def as_attrs(table: str, listed: tuple[str, ...]) -> list[str]:
        # Each column as the table's rows' class's attribute, "" where it has none; none where no class's rows.
        cls = rows_of(columns.get(table, frozenset()), lowered)
        spelled = {n.lower(): n for n in classes.get(cls, ())}
        return [f"{cls}.{spelled[c]}" if c in spelled else "" for c in listed] if cls else []

    for table in sorted(spellings):
        cls = rows_of(columns.get(table, frozenset()), lowered)
        attr_of = {n.lower(): n for n in classes.get(cls, ())}
        key = sorted(keys.get(table, ()))
        identity = sorted(sqltext.table_identity(table))
        kind, by = partitions.get(table, ("", ()))
        held = by_entity.get(table)
        found.append(
            TableRecord(
                name=table,
                spellings=sorted(spellings[table]),
                schema_names=list(declaring.get(table, ())),
                key=key,
                identity=identity,
                identity_attrs=[
                    f"{cls}.{attr_of[c]}" for c in identity if c in attr_of
                ],
                partition_kind=kind,
                partitioned_by=list(by),
                partitioned_by_attrs=[
                    f"{cls}.{attr_of[c]}" for c in by if c in attr_of
                ],
                rows_of=cls,
                spec_class=(held.spec_class if held is not None else None)
                or table_class(table)
                or "",
                inserted=bool(held is not None and held.created_by),
                family=sorted(families.get(table, set()) - {table}),
                creation=created.get(cls, []) if cls else [],
                history_of=HISTORY_TABLES.get(table, ""),
                references=[
                    TableReference(
                        columns=list(mine),
                        attrs=as_attrs(table, mine),
                        table=other,
                        table_columns=list(theirs),
                        table_attrs=as_attrs(other, theirs),
                    )
                    for mine, other, theirs in (references or {}).get(table, ())
                ],
            )
        )
    return found


def rows_of(columns: frozenset[str], classes: dict[str, frozenset[str]]) -> str:
    """The spec class of *classes* (``{class: its attributes lowered}``) every attribute of which is one of a table's
    *columns* (lowered), where exactly one is: the class whose rows the table holds (:attr:`TableRecord.rows_of`),
    the schema's reading -- ``filesTable_ARCH`` holds ``FileSpec``'s, which the corpus never inserts and nothing
    learns.  ``""`` where none, or more than one, is."""
    found = [cls for cls, names in classes.items() if names and names <= columns]
    return found[0] if len(found) == 1 else ""


#: Why a write is open on a table it may write: the statement's table is named at run time, unread.
OPEN_RUN_TIME_TABLE = "table named at run time"


def attach_column_values(
    records: Iterable[TableRecord],
    set_froms: Iterable[SetFrom],
    attributor: SpecAttributor,
    excluder: Optional["Excluder"] = None,
) -> None:
    """Fill :attr:`TableRecord.column_values` from *set_froms*: for each column of a record's *rows_of* class some
    write sets, every statement writing it, the values its literal or its ways' constant ends put, and why the rest
    are not read.  ``jobsActive4``'s ``jobStatus`` by its ten statements, open by the three whose ways end at a
    parameter.

    With *excluder*, each open write's :attr:`ColumnWrite.excludes` and each column's :attr:`ColumnValues.never`:
    of the values any write of the attribute puts on any table (text values; a ``None`` or a number is not asked), those
    an open write cannot put (:func:`_excludes`).  A write whose table the code names at run time (the reading left
    it a hole: :func:`sqltext.table_unread`) is an open write of each inserted table holding the column
    (:data:`OPEN_RUN_TIME_TABLE`): it may put any value there, unless its own ways exclude it."""
    by_table = {record.name: record for record in records if record.rows_of}
    spelled = {
        cls: {name.lower(): name for name in attributor.declared_attributes(cls)}
        for cls in {record.rows_of for record in by_table.values()}
    }
    found: dict[tuple[str, str], dict[tuple[str, int], ColumnWrite]] = {}
    made_of: dict[int, list[SetFrom]] = {}
    for one in set_froms:
        table, _sep, column = one.column.rpartition(".")
        put, why = _written(one)
        if table in by_table:
            holding = [by_table[table]]
        elif sqltext.table_unread(table):
            # A table the code names at run time may be any table holding the column whose rows the corpus makes: an
            # open write on each, so that none of them says a value is never there that this write may put.
            holding = [record for record in by_table.values() if record.inserted]
            why = [*why, OPEN_RUN_TIME_TABLE]
        else:
            holding = []
        for record in holding:
            if column not in spelled[record.rows_of]:
                continue
            # One statement may carry several records of a column (a row and the object's map); it is one write.
            write = found.setdefault((record.name, column), {}).setdefault(
                (one.owner, one.statement), ColumnWrite(owner=one.owner, statement=one.statement, new_row=one.new_row)
            )
            write.values = sorted(set(write.values) | set(put))
            write.open = sorted(set(write.open) | set(why))
            made_of.setdefault(id(write), []).append(one)
    folded: list[tuple[TableRecord, ColumnValues]] = []
    for (table, column), writes in found.items():
        record = by_table[table]
        held = [writes[key] for key in sorted(writes)]
        values = ColumnValues(
            attribute=f"{record.rows_of}.{spelled[record.rows_of][column]}",
            column=column,
            values=sorted({value for write in held for value in write.values}),
            closed=record.inserted and not any(write.open for write in held),
            writes=held,
        )
        record.column_values.append(values)
        folded.append((record, values))
    if excluder is not None:
        # The candidates of an attribute: every text value any write of it puts, on any of its tables.
        candidates: dict[str, set[str]] = {}
        for _record, values in folded:
            candidates.setdefault(values.attribute, set()).update(_texts(values))
        read_once: dict[int, list[tuple[str, ast.AST, list]]] = {}
        for record, values in folded:
            asked = sorted(candidates[values.attribute] - set(values.values))
            for write in values.writes:
                if write.open and asked:
                    write.excludes = [one for one in asked if _excludes(made_of[id(write)], one, excluder, read_once)]
            if record.inserted and asked:
                values.never = [
                    one for one in asked if all(not write.open or one in write.excludes for write in values.writes)
                ]
    for record in by_table.values():
        record.column_values.sort(key=lambda one: one.column)


def _texts(values: ColumnValues) -> set[str]:
    """The values of *values* that are texts, as a write puts them: a constant way's end shown (:func:`_shown`) as
    ``None`` or a number is written is no text asked."""
    found: set[str] = set()
    for write in values.writes:
        for one in write.values:
            try:
                ast.literal_eval(one)
            except (ValueError, SyntaxError):
                found.add(one)
    return found


def _excludes(
    made_of: list[SetFrom], value: str, excluder: "Excluder", read_once: dict[int, list[tuple[str, ast.AST, list]]]
) -> bool:
    """Whether none of the records *made_of* one write can put *value*: each either names its table in a text a test
    picks against *value* (:meth:`Excluder.by_text`), or has every bind's value -- at the bind's own statement --
    never holding it (:meth:`Excluder.excluded`).  A literal puts its own text; any other kind of write is open.
    *read_once* keeps each record's binds (:attr:`SetFrom._reads`) read once for every value asked."""
    for one in made_of:
        if one.value == SET_LITERAL:
            if one.text == value:
                return False
            continue
        if one.value not in (SET_BIND, SET_OBJECT) or not one._reads:
            return False
        if all(_text_excludes(one, file, func, value, excluder) for file, func, _read in one._reads):
            continue
        if id(one) not in read_once:
            read_once[id(one)] = [(file, func, list(read())) for file, func, read in one._reads]
        for file, func, binds in read_once[id(one)]:
            for bind in binds:
                if not excluder.excluded(file, func, bind.site, bind.value, value):
                    return False
    return True


def _text_excludes(one: SetFrom, file: str, func: ast.AST, value: str, excluder: "Excluder") -> bool:
    """:meth:`Excluder.by_text` for *one*: its object's attribute chain (``jobSpec.jobStatus``) for an object write;
    else :meth:`Excluder.by_own_text` on the statements only its text's ways run (:func:`_own_text_statements`)."""
    if one.value != SET_OBJECT:
        return False
    try:
        written = ast.parse(one.text, mode="eval").body
    except SyntaxError:
        return False
    if excluder.by_text(file, func, one._call, one.table, [written], value):
        return True
    return excluder.by_own_text(
        file, func, one._call, _own_text_statements(one, func), [written], value, one.only_changed
    )


def _own_text_statements(one: SetFrom, func: ast.AST) -> list[ast.stmt]:
    """The statements only the texts naming *one*'s table run at its call: those every way of building each such
    text runs (the call's runs read as writing that table), less any a text naming another table runs --
    ``updateJob``'s ``sql1 = f"UPDATE ATLAS_PANDA.jobsActive4 SET ..."`` under ``else:``, not the ``WHERE`` both add.
    A run whose text reads as writing no table (its hole rendered empty) is neither.  None where no other table's
    text runs at the call."""
    if one._call is None or not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    wanted = one.table.rpartition(".")[2].lower()
    mine: list[list[ast.AST]] = []
    others: list[list[ast.AST]] = []
    for run in sql.executions(func):
        if not any(call is one._call for call in run.run_at):
            continue
        named = {write.table.rpartition(".")[2].lower() for write in sqltext.writes(run.sql)}
        if not named:
            continue
        (mine if wanted in named else others).append(sql.text_statements(func, run))
    if not mine or not others:
        return []
    common = [statement for statement in mine[0] if all(any(statement is one for one in way) for way in mine[1:])]
    theirs = {id(statement) for statements in others for statement in statements}
    return [statement for statement in common if isinstance(statement, ast.stmt) and id(statement) not in theirs]


def _written(one: SetFrom) -> tuple[list[str], list[str]]:
    """The values *one* puts into its column, and why the rest are not read (:class:`ColumnWrite`)."""
    if one.value == SET_LITERAL:
        return [one.text], []
    if one.value not in (SET_BIND, SET_OBJECT):
        return [], [f"{one.value} {one.text}"]
    put = [_shown(source.name) for source in one.sources if source.kind == KEY_CONSTANT]
    why = [f"{source.kind} {source.name}".strip() for source in one.sources if source.kind != KEY_CONSTANT]
    why += [f"stop {stop.kind} {stop.name}".strip() for stop in one.stops]
    if not one.sources and not one.stops:
        why.append("no way read")
    return put, why


def _shown(constant: str) -> str:
    """A constant way's end as a print shows the value: ``'holding'`` is ``holding``; ``None`` and numbers as
    written."""
    try:
        value = ast.literal_eval(constant)
    except (ValueError, SyntaxError):
        return constant
    return value if isinstance(value, str) else constant


@functools.lru_cache(maxsize=4)
def lowered_classes(attributor: SpecAttributor) -> dict[str, frozenset[str]]:
    """``{class: its declared attributes lowered}`` for every class *attributor* declares, as :func:`rows_of` reads
    them."""
    return {
        cls: frozenset(name.lower() for name in attributor.declared_attributes(cls))
        for cls in sorted(attributor.declared_classes())
    }


def _families(
    modules: list[SourceModule], read_sites: list[ReadSiteNode]
) -> dict[str, set[str]]:
    """``{table: its family}``: the tables a read site's texts' ``UNION`` arms read in one place
    (:func:`sqltext.union_places`), joined across statements."""
    functions: dict[tuple[str, str], list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for module in modules:
        for func, _owner in functions_with_owner(module.tree):
            functions.setdefault((module.rel_path, def_name(func)), []).append(func)
    parent: dict[str, str] = {}

    def root(table: str) -> str:
        parent.setdefault(table, table)
        while parent[table] != table:
            parent[table] = parent[parent[table]]
            table = parent[table]
        return table

    for site in read_sites:
        line = site.anchor.line_start
        owned = [
            func
            for func in functions.get(
                (site.anchor.file, site.owner.rsplit("::", 1)[-1]), ()
            )
            if func.lineno <= line <= (func.end_lineno or func.lineno)
        ]
        if not owned:
            continue
        texts = {
            run.reading for run in sql.executions(owned[-1]) if run.call.lineno == line
        }
        for text in texts:
            for a, b in sqltext.union_places(text):
                parent[root(a)] = root(b)
    joined: dict[str, set[str]] = {}
    for table in list(parent):
        joined.setdefault(root(table), set()).add(table)
    return {table: members for members in joined.values() for table in members}


def _creation(
    key_froms: list[KeyFrom], classes: dict[str, set[str]]
) -> dict[str, list[str]]:
    """``{class: its attributes set when a row is made and never after}``: every write record writing the subject
    is an ``INSERT``'s (``new_row`` said, or why not), and every write puts the time now -- a clock, no offset,
    in Python (:func:`values.stated`) or in the statement (``CURRENT_DATE``)."""
    writes: dict[str, list[tuple[KeyFrom, int]]] = {}
    for key_from in key_froms:
        for subject, lines in key_from.writes.items():
            writes.setdefault(subject, []).extend((key_from, line) for line in lines)
    found: dict[str, list[str]] = {}
    for cls, names in classes.items():
        for attribute in sorted(names):
            listed = writes.get(f"{cls}.{attribute}", [])
            if listed and all(
                _is_insert(record) and _now(record, attribute, line)
                for record, line in listed
            ):
                found.setdefault(cls, []).append(f"{cls}.{attribute}")
    return found


def _is_insert(record: KeyFrom) -> bool:
    return record.new_row is not None or bool(record.new_row_by)


def _now(record: KeyFrom, attribute: str, line: int) -> bool:
    """Whether *record*'s write of *attribute* at *line* puts the time now: an assignment to the field there, or the
    value the statement's ``INSERT`` gives the column."""
    func = (record._runs or record._binds or (None,))[0]
    if func is None:
        return False
    for node in ast.walk(func):
        if getattr(node, "lineno", None) != line or not isinstance(
            node, (ast.Assign, ast.AnnAssign)
        ):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if any(
            isinstance(t, ast.Attribute) and t.attr.lower() == attribute.lower()
            for t in targets
        ):
            return node.value is not None and _clock(node.value, func)
    told = False
    for run in record._executions:
        for written in sqltext.writes(run.reading):
            value = next(
                (
                    v
                    for c, v in written.columns.items()
                    if c.lower() == attribute.lower()
                ),
                None,
            )
            if written.kind != "insert" or value is None:
                continue
            if (
                value.kind == "expression"
                and value.text.strip().upper() in _DATABASE_CLOCKS
            ):
                told = True
            elif value.kind == "bind" and run.varmap is not None:
                bound = sql.bound_values(func, run.varmap, value.text, at=run)
                if not bound or not all(_clock(bind.value, func) for bind in bound):
                    return False
                told = True
            else:
                return False
    return told


def _clock(expression: ast.expr, func: ast.AST) -> bool:
    stated = values.stated(expression, func)
    return values.is_clock(stated.base) and stated.offset == 0
