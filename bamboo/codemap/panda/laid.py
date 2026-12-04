"""A select's rows answered from a table a reader laid whole: what a run on laid rows
(:func:`bamboo.codemap.panda.rundef.run_definition`'s *laid*) hands a statement it asks.

A reader lays a table's rows once -- ``get_shares('')``'s ``SELECT ... FROM ATLAS_PANDA.GLOBAL_SHARES``, every row, in
the order the database gave them -- and a run asks the statements its code builds of it: ``reload_shares``'
``WHERE parent IS NULL``, then ``WHERE parent = :parent`` for each node.  :func:`from_table` answers one of those
from the laid rows as the database would, where the statement says only which columns and which rows:

- its select list is the table's columns, each named (no expression, no ``*``, no ``DISTINCT``);
- it reads one table, joins nothing, groups nothing, orders nothing, limits nothing;
- its ``WHERE`` -- where it has one -- is terms joined by ``AND``, each ``col IS NULL``, ``col IS NOT NULL``,
  ``col = <value>`` or ``col IN (<value>, ...)``, a value a bind (``:parent``, from *binds*) or a literal.  A term
  with ``NULL`` on one side takes no row, as the database's.

Anything else is ``None``: not answered.  The rows come in the laid order, which a statement with no ``ORDER BY``
does not fix: the database may give the rows of a narrower statement in another order -- a premise of the run, which
it reports (:attr:`~bamboo.codemap.panda.rundef.Ran.premises`).
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

#: Why a term or a statement is not answered: it names something the laid rows do not say.
_NOT = object()


def from_table(
    rows: Sequence[Mapping[str, Any]], sql: str, binds: Optional[Mapping[str, Any]] = None
) -> Optional[list[tuple[Any, ...]]]:
    """The rows *sql* gives, run with *binds*, out of a table laid whole as *rows* -- each a row by its columns'
    names, any case --, each a tuple in the select list's order; ``None`` where the statement is not one this answers
    or names a column the rows do not hold."""
    try:
        tree = sqlglot.parse_one(sql, read="oracle")
    except SqlglotError:
        return None
    if not isinstance(tree, exp.Select) or tree.args.get("distinct") is not None:
        return None
    if any(tree.args.get(name) for name in ("joins", "group", "having", "order", "limit", "offset", "with")):
        return None
    source = tree.args.get("from_") or tree.args.get("from")
    if source is None or not isinstance(source.this, exp.Table):
        return None
    columns: list[str] = []
    for one in tree.expressions:
        if not isinstance(one, exp.Column) or isinstance(one.this, exp.Star):
            return None
        columns.append(one.name.upper())
    laid = [{str(key).upper(): value for key, value in row.items()} for row in rows]
    if any(column not in row for row in laid for column in columns):
        return None
    where = tree.args.get("where")
    terms = _terms(where.this) if where is not None else []
    if terms is None:
        return None
    upper = {str(key).lstrip(":").upper(): value for key, value in (binds or {}).items()}
    found: list[tuple[Any, ...]] = []
    for row in laid:
        taken = True
        for term in terms:
            held = _holds(term, row, upper)
            if held is _NOT:
                return None
            if not held:
                taken = False
                break
        if taken:
            found.append(tuple(row[column] for column in columns))
    return found


def _terms(node: exp.Expression) -> Optional[list[exp.Expression]]:
    """The terms an ``AND`` of them is; ``None`` where an ``OR`` or a ``NOT`` joins them."""
    if isinstance(node, exp.Paren):
        return _terms(node.this)
    if isinstance(node, exp.And):
        left, right = _terms(node.this), _terms(node.expression)
        return None if left is None or right is None else [*left, *right]
    if isinstance(node, exp.Not) and isinstance(node.this, exp.Is):
        return [node]
    if isinstance(node, (exp.Or, exp.Not, exp.Xor)):
        return None
    return [node]


def _holds(term: exp.Expression, row: Mapping[str, Any], binds: Mapping[str, Any]) -> Any:
    """Whether *row* passes *term*; :data:`_NOT` where the term is not one this answers."""
    if isinstance(term, exp.Is) and isinstance(term.this, exp.Column) and isinstance(term.expression, exp.Null):
        column = term.this.name.upper()
        return row[column] is None if column in row else _NOT
    if isinstance(term, exp.Not) and isinstance(term.this, exp.Is):
        held = _holds(term.this, row, binds)
        return held if held is _NOT else not held
    if isinstance(term, exp.EQ) and isinstance(term.this, exp.Column):
        column = term.this.name.upper()
        value = _value(term.expression, binds)
        if column not in row or value is _NOT:
            return _NOT
        return row[column] is not None and value is not None and row[column] == value
    if isinstance(term, exp.In) and isinstance(term.this, exp.Column) and not term.args.get("query"):
        column = term.this.name.upper()
        values = [_value(one, binds) for one in term.expressions]
        if column not in row or any(one is _NOT for one in values):
            return _NOT
        return row[column] is not None and any(one is not None and row[column] == one for one in values)
    return _NOT


def _value(node: exp.Expression, binds: Mapping[str, Any]) -> Any:
    """What a term's value side holds: a bind's value, a literal, ``NULL``; :data:`_NOT` for anything else or a bind
    not handed."""
    if isinstance(node, exp.Placeholder):
        name = str(node.this or "").upper()
        return binds[name] if name in binds else _NOT
    if isinstance(node, exp.Null):
        return None
    if isinstance(node, exp.Literal):
        if node.is_string:
            return node.this
        try:
            number = float(node.this)
        except ValueError:
            return _NOT
        return int(number) if number.is_integer() and "." not in node.this else number
    return _NOT
