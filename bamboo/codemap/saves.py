"""The writes that save an attribute arm's column on its row, joined from a map's records when it is read.

An attribute arm assigns a field of an object -- ``insertNewJob``'s ``job.prodUserName = ...`` at 3082 -- and the row
holds the value only once a write persists the object.  The map reads those writes at build time, in two records, and
:func:`row_saves` joins them for one arm:

- a :class:`~bamboo.codemap.models.KeyFrom` of the arm's own function that writes a table and lists the arm's line
  for its subject in *writes*: the arm's assignment reaches the write (its ``valuesMap()``, the flush call), and the
  write takes the field -- ``insertNewJob``'s ``INSERT`` at 3200 into ``jobsDefined4``.  A :data:`SAVE_OWN`.
- a KeyFrom of the arm's function of an object no write there persists (*unread*: kept in what it was handed,
  returned, handed to a call), whose :class:`~bamboo.codemap.models.KeptHop` s follow the object to the callers and
  callees holding it, each with the writes there persisting it (*persisted*): ``extractCommon``'s ``taskSpec`` kept as
  ``self.taskSpec``, flushed by ``TaskRefiner.runImpl`` at 226 after ``impl.extractCommon(...)`` at 211.  A
  :data:`SAVE_HOP`, its write read from that function's own KeyFroms of the statement.

Each save says whether it takes the arm's field (:attr:`RowSave.takes`, :attr:`RowSave.dropped`): a write of the
fields changed on the object (``valuesMap(onlyChanged=True)``, a flush's ``bindUpdateChangesExpression()``) writes the
column only where the arm's value changed it, and a flushed method that resets a field (``updateTask_JEDI``'s
``resetChangedAttr("jediTaskID")``) never writes it.  Where no save is named, :class:`SaveOpen` says where the reading
stopped.

**Not a rewrite.**  :attr:`Branch.rewrites` are the writes that may replace the arm's value after it; a save carries
the value to the row.  A reader of rewrites reads each as a replacement, so the saves are not among them.

**A stored statement.**  A write its function stores with its binds to run later -- ``insertNewJob``'s
``extracted_sqls["job"] = {"sql": sql1 + comment, "vars": [...]}`` at 3202 -- is a save at the put
(:attr:`RowSave.deferred`), and names the runner calls that run it (:attr:`RowSave.run_by`):
``bulk_insert_new_jobs``' ``executemany`` at 3732, read from the reach record.

**Read, not stored.**  Both records are in the dump already; joining them at build time would store each hop's writes
once per arm.  Which of several saves a run takes (``Setupper.update_jobs`` by the job's status) is not read: the
reader chooses by the run's records.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from bamboo.codemap.models import TAKES_ALL, TAKES_EITHER, KeyFrom

#: :attr:`RowSave.kind`: a write of the arm's own function, or one a :class:`~bamboo.codemap.models.KeptHop` reaches.
SAVE_OWN = "own"
SAVE_HOP = "hop"


@dataclass(frozen=True)
class RowSave:
    """One write that persists the arm's object, and with it the arm's column."""

    kind: str
    #: The function holding the write (``file::name``, as :attr:`KeyFrom.owner`).
    owner: str
    #: Its :attr:`KeyFrom.statement`: the line running the statement, or the flush call.
    statement: int
    #: The tables it writes the object's rows into.
    tables: tuple[str, ...]
    #: :attr:`KeyFrom.takes` of its records: which of the object's fields the write takes; ``all`` for a bind map's
    #: record, which binds the value it lists the arm's line for as it is; ``either`` where its records differ.
    takes: str
    #: The write takes the arm's field back out before writing, whatever changed (:attr:`KeyFrom.drops`).
    dropped: bool
    #: A flush call's method (:attr:`KeyFrom.flushed_in`), else empty.
    flushed_in: str = ""
    #: A hop's: how the object reached *owner* (:attr:`KeptHop.way`) and the calls on the way (:attr:`KeptHop.via`).
    way: str = ""
    via: tuple[str, ...] = ()
    #: The object as the write's function spells it.
    object: str = ""
    #: A hop's: the first call of *via* that the constants the calls before it hand rule out in its function
    #: (:attr:`KeptHop.ruled_out_at`) -- the save does not run on that way; empty where none is.
    ruled_out_at: str = ""
    #: A hop's: the constants *via* hands rule the write itself out (:attr:`KeptWrite.ruled_out`):
    #: ``insertNewJob``'s write under ``if no_late_bulk_exec:`` on ``bulk_insert_new_jobs``' way.
    ruled_out: bool = False
    #: Where the write's function stores the statement to run later, the mapping and key as spelled
    #: (:attr:`KeyFrom.deferred`): ``extracted_sqls['job']``; empty for a statement run at *statement*.
    deferred: str = ""
    #: A stored statement's: each runner call that runs what its callees stored (:attr:`ReachNode.runs_stored`) and
    #: whose function reaches *owner* through its calls, as ``file:line owner`` --
    #: ``.../job_complex_module.py:3732 JobComplexModule.bulk_insert_new_jobs``.  Empty, the save made all the same,
    #: where none is found.
    run_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class SaveOpen:
    """Where the reading of the arm's saves stopped: a KeyFrom of an object no write of the arm's function persists,
    with no hop naming a write (*why* its :attr:`KeyFrom.unread`), or a hop not read on (*why* its
    :attr:`KeptHop.open`, *via* its calls)."""

    owner: str
    line: int
    why: str
    via: tuple[str, ...] = ()
    handed_to: tuple[str, ...] = ()


_INDEX: dict[int, tuple[Any, dict, dict]] = {}
_RUNNERS: dict[int, tuple[Any, dict[str, tuple[str, ...]]]] = {}

#: How many calls :func:`_run_by` follows from a function running stored statements to the one storing them.
_RUN_BY_HOPS = 6


def _run_by(fragment: Any, owner: str) -> tuple[str, ...]:
    """The runner calls that run what *owner* (a KeyFrom's spelling) stores (:attr:`RowSave.run_by`): each line of a
    reach row's *runs_stored* whose function reaches *owner* through its calls, up to :data:`_RUN_BY_HOPS` of them."""
    held = _RUNNERS.get(id(fragment))
    if held is None or held[0] is not fragment:
        rows = {row.owner: row for row in getattr(fragment, "reach_graph", None) or []}
        reached: dict[str, list[str]] = {}
        for row in rows.values():
            if not getattr(row, "runs_stored", None):
                continue
            file = row.owner.partition("::")[0]
            name = row.owner.partition("::")[2]
            spelled = [f"{file}:{line} {name}" for line in row.runs_stored]
            seen = {row.owner}
            todo = [(row.owner, 0)]
            while todo:
                at, hops = todo.pop()
                for call in rows[at].calls if at in rows else ():
                    if call.to in seen or hops >= _RUN_BY_HOPS:
                        continue
                    seen.add(call.to)
                    # By the other records' spelling of the function (:attr:`ReachNode.named_as`), a KeyFrom's.
                    named = getattr(rows.get(call.to), "named_as", "") or call.to
                    reached.setdefault(named, []).extend(spelled)
                    todo.append((call.to, hops + 1))
        held = (fragment, {key: tuple(sorted(set(value))) for key, value in reached.items()})
        _RUNNERS.clear()
        _RUNNERS[id(fragment)] = held
    return held[1].get(owner, ())


def _index(fragment: Any) -> tuple[dict, dict]:
    """The fragment's KeyFroms by ``(owner, subject, line)`` of *writes* and by ``(owner, statement)``, read once per
    fragment."""
    held = _INDEX.get(id(fragment))
    if held is not None and held[0] is fragment:
        return held[1], held[2]
    by_line: dict[tuple[str, str, int], list[KeyFrom]] = {}
    by_statement: dict[tuple[str, int], list[KeyFrom]] = {}
    for record in fragment.key_froms:
        if record.reads:
            continue
        by_statement.setdefault((record.owner, record.statement), []).append(record)
        for subject, lines in record.writes.items():
            for line in lines:
                by_line.setdefault((record.owner, subject, line), []).append(record)
    _INDEX.clear()
    _INDEX[id(fragment)] = (fragment, by_line, by_statement)
    return by_line, by_statement


def _save(
    fragment: Any,
    kind: str,
    owner: str,
    statement: int,
    records: list[KeyFrom],
    field: str,
    way: str = "",
    via: tuple[str, ...] = (),
    ruled_out_at: str = "",
    ruled_out: bool = False,
) -> RowSave:
    """A save of *records*, one statement's: a record of a bind map (no object) takes the value it lists in *writes*
    as it is."""
    takes = {record.takes if record.object else TAKES_ALL for record in records}
    deferred = next((record.deferred for record in records if record.deferred), "")
    return RowSave(
        kind=kind,
        owner=owner,
        statement=statement,
        tables=tuple(sorted({record.table for record in records if record.table})),
        takes=takes.pop() if len(takes) == 1 else TAKES_EITHER,
        dropped=any(field in record.drops for record in records),
        flushed_in=next((record.flushed_in for record in records if record.flushed_in), ""),
        way=way,
        via=via,
        object=next((record.object for record in records if record.object), ""),
        ruled_out_at=ruled_out_at,
        ruled_out=ruled_out,
        deferred=deferred,
        run_by=_run_by(fragment, owner) if deferred else (),
    )


def row_saves(fragment: Any, subject: str, owner: str, line: int) -> tuple[list[RowSave], list[SaveOpen]]:
    """The writes saving *subject*'s column assigned at *owner*:*line* (an attribute arm: a junction's branch line),
    and where the reading of them stopped.  Empty lists where no KeyFrom lists the line for *subject*."""
    by_line, by_statement = _index(fragment)
    field = subject.rpartition(".")[2]
    saves: dict[tuple, RowSave] = {}
    opened: dict[tuple, SaveOpen] = {}
    records = by_line.get((owner, subject, line), [])
    own: dict[int, list[KeyFrom]] = {}
    for record in records:
        if record.table:
            own.setdefault(record.statement, []).append(record)
    for statement, written in own.items():
        saves[(SAVE_OWN, owner, statement)] = _save(fragment, SAVE_OWN, owner, statement, written, field)
    for record in records:
        if record.table:
            continue
        named = False
        for hop in record.kept_hops:
            if hop.open:
                via = tuple(hop.via)
                opened[(record.statement, hop.open, via)] = SaveOpen(
                    owner=record.owner, line=record.statement, why=hop.open, via=via
                )
                continue
            for write in hop.persisted:
                persisting = [
                    one for one in by_statement.get((hop.owner, write.statement), []) if one.object == write.object
                ]
                if not persisting:
                    continue
                named = True
                via = tuple(hop.via)
                saves[(SAVE_HOP, hop.owner, write.statement, via)] = _save(
                    fragment,
                    SAVE_HOP,
                    hop.owner,
                    write.statement,
                    persisting,
                    field,
                    way=hop.way,
                    via=via,
                    ruled_out_at=hop.ruled_out_at,
                    ruled_out=write.ruled_out,
                )
        if not named:
            opened[(record.statement, record.unread, ())] = SaveOpen(
                owner=record.owner,
                line=record.statement,
                why=record.unread,
                handed_to=tuple(record.handed_to),
            )
    ordered = sorted(saves.values(), key=lambda one: (one.kind != SAVE_OWN, one.owner, one.statement, one.via))
    return ordered, sorted(opened.values(), key=lambda one: (one.line, one.why, one.via))
