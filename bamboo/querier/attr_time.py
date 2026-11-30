"""When an attribute no history records took the value it holds: H2 for such a subject (the harness's ask b, 10-29).

A job's and a task's history keep their status (and a few columns beside it, ``windows.value_held``); an attribute
such as ``JobSpec.nucleus`` or ``JediTaskSpec.rescueTime`` has no row of its own to say when it was written.  The map
says two things that give the time of the write that left the value:

* the value is the time: every arm that can write it writes the time it runs -- ``runtime(CURRENT_DATE)`` on the
  database's clock, ``runtime(naive_utcnow())`` on the writer's (``NOW``).  A name bound to the time earlier in the
  pass (``timeNow``) or the time less a span (``CURRENT_DATE-1``) is not read so.
* the arm's pass writes a history row of the object: the junction branch's :class:`HistoryPair` with ``row`` same or
  can (``bamboo.codemap.panda.runs``) -- at the arm's function or a caller on the way up.  The rows that pass can
  write are the status values its history call records, where they are literals, or any row.

An arm on no row of the object -- its pairs are another object's (``another: ...``), or the record does not follow
the object to the call (``row`` empty), or it has none -- leaves the time not known: its run may have written the
value after any row (KNOWN_ISSUES.md K37).  Only the last write is asked: a write of the same value before it is not.
Two such arms are read all the same (KNOWN_ISSUES.md K37, tmaeno: "build it", 10-31): a birth (``Arm.born``, the
INSERT that makes the object's row, K29) wrote as the row was made, at its creation (``creation_of``), before any
write that came after; and an arm whose runs are marked by the object's key is asked over the object's life (F3), each
run it shows read as a row is.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

#: an arm's outcome that is the time the write runs
NOW = frozenset({"runtime(CURRENT_DATE)", "runtime(naive_utcnow())"})
#: :attr:`HistoryPair.row` values that put the history row on the arm's object
ON_THE_ROW = frozenset({"same", "can"})


@dataclass(frozen=True)
class Arm:
    """One writer line of the subject, as the map's junction branch has it."""

    owner: str  # the reading's ``file::function``
    line: int
    outcome: str | None
    #: the pairs whose history row is the arm's object's
    placed: tuple
    #: why it is on no row of the object; "" when placed
    unplaced: str
    #: its branch makes the object's row (*born* of :func:`arms`): it wrote as the row was made
    born: bool = False
    #: the prints its function can run after its write (the branch's ``after_prints``; Q5, ``rerun.after_marks``), not
    #: compared: an arm is a key by its line
    after_prints: tuple = field(default=(), compare=False)
    #: the branch's ``amount`` (a clock plus a settled offset; Q3's P42, ``rerun._written_offset``), not compared
    amount: object = field(default=None, compare=False)
    #: the branch's ``taken_back`` (the resets that take its change back; P41, ``which_ran.taken_back``), not compared
    taken_back: object = field(default=None, compare=False)
    #: the map's branch itself, for what is read of it by its identity (a copy's clock, ``rerun._copied_offset``); None
    #: where the map has none.  Not compared
    branch: object = field(default=None, compare=False)


def arms(fragment, subject: str, readings: list, born: Callable[[str, object], bool] | None = None,
         every: bool = False) -> list[Arm]:
    """Each line of *readings* (H1's writers of *subject*) with the junction branch the map has for it.  A reading's
    owner is ``file::function``, a junction's ``file::Class.function``: they are matched by the file, the function's
    name and the line.  *born* says whether a junction's branch (its owner, the branch) makes the row.  A line the map
    gives several branches (getTasksToExecCommand_JEDI's 4442, one per command's 'doing' value) is its first; with
    *every*, an arm per branch (Q1: P1 reads each)."""
    branches: dict[tuple[str, str, int], list[tuple[str, Any]]] = {}
    for j in (fragment.junctions if fragment else []):
        if j.subject != subject:
            continue
        file, _, qual = j.owner.partition("::")
        for b in j.branches:
            branches.setdefault((file, qual.rpartition(".")[2], b.line), []).append((j.owner, b))
    out = []
    for r in readings:
        file, _, func = r.owner.partition("::")
        for line in r.lines:
            found = branches.get((file, func.rpartition(".")[2], line))
            if not found:
                out.append(Arm(r.owner, line, None, (), "the map has no branch of it"))
                continue
            for owner, b in found if every else found[:1]:
                pairs = b.history or []
                placed = tuple(p for p in pairs if p.row in ON_THE_ROW)
                why = "" if placed else _unplaced(pairs, b.history_hole)
                out.append(Arm(r.owner, line, b.outcome, placed, why, bool(born and born(cast(str, owner), b)),
                               tuple(getattr(b, "after_prints", None) or ()), getattr(b, "amount", None),
                               getattr(b, "taken_back", None), b))
    return out


def creation_of(fragment, cls: str) -> str:
    """*cls*'s attribute set as its row is made and never after, by the map's tables (``TableRecord.creation``:
    ``JediTaskSpec.creationDate``, ``JobSpec.creationTime``), bare; "" where no table of the class names one, or its
    tables name two."""
    found = {c for t in (getattr(fragment, "tables", None) or []) if cls in (t.rows_of, t.spec_class) for c in t.creation}
    return found.pop().partition(".")[2] if len(found) == 1 else ""


def _unplaced(pairs: list, hole: str) -> str:
    if not pairs:
        return hole or "no call in its pass writes a history row"
    another = sorted({p.row.removeprefix("another: ") for p in pairs if p.row.startswith("another: ")})
    if another:
        return f"its passes' history rows are another object's ({', '.join(another)})"
    return f"the object is not followed to its passes' history call ({pairs[0].row_why})"


def now_valued(found: list[Arm]) -> bool:
    """Every arm writes the time it runs."""
    return bool(found) and all(a.outcome in NOW for a in found)


#: What :func:`recorded_values` gives for a history write whose row can record a value no arm of it names.
ANY_RECORDED = "runtime(?)"


def recorded_values(fragment) -> dict[str, list[str]]:
    """``owner:line`` of each history write -> the values its row can record (:class:`HistoryCall`): its ``values``,
    and :data:`ANY_RECORDED` besides where a way to the call passes no arm of the subject (``passed``: the row records
    what the object came in with or was given elsewhere) or the values are not read (``hole``).  updateTask_JEDI's 1570
    records no value of its own (``[]``, passed): a pass reaching it and killChildTasks_JEDI's 1581 ('aborting') can
    write any row, not the 'aborting' ones alone."""
    return {f"{n.owner}:{h.line}": list(h.values) + ([ANY_RECORDED] if getattr(h, "passed", False) or getattr(h, "hole", "") else [])
            for n in (fragment.reach_graph if fragment else []) for h in (n.history or [])}


def row_writers(found: list[Arm], states: list[dict], values: dict[str, list[str]]) -> list[tuple[dict, list[Arm]]]:
    """The statuslog rows the placed arms' passes can write, newest first, each with those arms: a pair whose history
    call records literal statuses can write the rows holding one of them; any other, any row.  H2 asks a row of its own
    arms' logs only (the harness's to-querier-61, step 1): a row only one writer's passes can write is not asked of the
    others' logs."""
    by_row: dict[int, list[Arm]] = {}
    for a in found:
        for p in a.placed:
            recorded = [v for w in p.writes for v in values.get(w, [ANY_RECORDED])]
            literal = bool(recorded) and not any(v.startswith("runtime(") for v in recorded)
            for i, s in enumerate(states):
                if (not literal or s["status"] in recorded) and a not in by_row.get(i, []):
                    by_row.setdefault(i, []).append(a)
    return [(states[i], by_row[i]) for i in sorted(by_row, reverse=True)]


def after_on_row(found: list[Arm], state: dict, values: dict[str, list[str]]) -> set[str]:
    """The owners (a reading's ``file::function``) each of whose pairs that can write *state*, as :func:`row_writers`
    reads them, has its history call after the arm's write (``HistoryPair.order`` ``after``), one pair at least: a pass
    of theirs writes the row after its write, and can print its last before the row's time (P37,
    ``which_ran.ends_before``)."""
    after: dict[str, bool] = {}
    for a in found:
        for p in a.placed:
            recorded = [v for w in p.writes for v in values.get(w, [ANY_RECORDED])]
            if recorded and not any(v.startswith("runtime(") for v in recorded) and state.get("status") not in recorded:
                continue
            after[a.owner] = after.get(a.owner, True) and getattr(p, "order", "") == "after"
    return {owner for owner, yes in after.items() if yes}


def readings_of(readings: list, arms: list[Arm]) -> list:
    """*readings* cut to the lines of *arms*: the writers H2 asks one row of (``row_writers``)."""
    lines: dict[str, set[int]] = {}
    for a in arms:
        lines.setdefault(a.owner, set()).add(a.line)
    out = []
    for r in readings:
        keep = [line for line in r.lines if line in lines.get(r.owner, ())]
        if len(keep) == len(r.lines):
            out.append(r)
        elif keep:
            out.append(r.model_copy(update={"lines": keep}))
    return out
