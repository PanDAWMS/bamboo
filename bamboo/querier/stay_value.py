"""What a time column of the row held while its status held the observed value (M3(a)-1: analyzer handover
out/gm/qk-design.md "M3(a)-1 v2", tmaeno's OK 2026-11-14), where the rows file holds only the value after the move
(late's ``after``) and a mover's selecting statement compares the column -- copyArchive's
``modificationTime < now - 30 min`` on a job at ``sent``.  A time column is one an arm writes the time it runs
(``attr_time.NOW``); any other is not read here.

* The value as the stay began: every arm that can write the status's value has, in its pass, an arm of the column
  that writes the time it runs, tied to the same history call (the junction branches' ``HistoryPair``).  The column
  then holds the time of the history row that began the stay (part H: a history row's time is when its value was
  written).  getJobs' 2455 ``sent`` and 2452 ``CURRENT_DATE`` are both tied to its 2910 recordStatusChange.  An arm
  writing the status from a value known only at run time is read as not writing the value: a premise, said.
  Where the map ties an arm of the column to the status's arm itself (:func:`tied`: ``same_pass``, or the one arm of
  the column at its statement) that arm is its pass's, before any of the history call (bundle A, A-2); one writing
  the clock with an offset leaves the value to the timeline, the offset kept (``Before.offsets``).
* The column's arms that may write it while the value holds, the value's own list (tmaeno, 11-14: lockJobsForFinisher
  writes it only at transferring).  The map leaves an arm out where:
  - it is a birth, written as the row is made;
  - every statement the map has writing it there runs from no placed caller (``never_runs``);
  - every statement writing it there writes the status too, each of its arms of the status a literal: it writes only
    as the status moves, and the history keeps every move.  Not where one of them writes the status from a value known
    only at run time, or writes no status (bundle E, E-3): updateJobStatus's UPDATE at 241 writes ``jobStatus=
    :jobStatus`` and ``modificationTime=CURRENT_DATE`` at every heartbeat, the status unchanged, and records the
    history only where it changed;
  - its row precondition asks the status another value;
  - every statement writing it there has a row-naming term that takes no row at the value (``_term_off``): a term on
    the status filled only by other literals, or one every source of which is a selecting statement's rows restricting
    the status to other values -- lockJobsForFinisher's 906 by the PandaIDs its 900 selects at transferring;
  - every statement writing it there writes a table that holds no row of the class (the map's ``TableRecord.rows_of``)
    -- archiveJob's job.modificationTime copied to metaTable and jobParamsTable.  A statement whose table the map does
    not read (``''``: updateTask_JEDI's UPDATE built from ``bindUpdateChangesExpression``) is not known to write
    another table, and leaves the arm.
  The others may write the column in the stay: the value is then not known, and they are said.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bamboo.codemap.models import KEY_CONSTANT, KEY_ROWS
from bamboo.querier.attr_time import NOW

#: an arm's outcome that is a value known only at run time, not a literal
RUN_TIME = ("runtime(", "passthrough(")


@dataclass(frozen=True)
class Before:
    """What the map says of a time column's value while the status held the value."""

    #: the column held the time of the history row that began the stay, all the stay
    known: bool
    #: each arm writing the value, with the column's arm of its pass: "getJobs:2455 with 2452"
    starts: tuple[str, ...] = ()
    #: arms writing the value with no such arm: "func:line"
    lacking: tuple[str, ...] = ()
    #: arms writing the status from a value known at run time, read as not writing the value: "func:line"
    runtime: tuple[str, ...] = ()
    #: the column's arms that may write it while the value holds: "func:line"
    left: tuple[str, ...] = ()
    #: the column's arms left out, each with why: ("func:line", why)
    out: tuple[tuple[str, str], ...] = ()
    #: each of *starts* whose column arm writes the clock with an offset, and the offset in seconds (bundle A, A-2:
    #: updateTaskStatusByContFeeder_JEDI's 1370 'assigning' with 1373 ``naive_utcnow() - timedelta(hours=6)``, -21600)
    offsets: tuple[tuple[str, float], ...] = ()
    #: arms writing the value that make the row, left out where the row was there before the stay (A-3): "func:line"
    births: tuple[str, ...] = ()
    #: each of *runtime* with the column's arm the map ties to it as *starts* are tied (bundle E, E-2), "func:line with
    #: line": where the records show it began the stay (A-3), its pass wrote the column then
    runtime_starts: tuple[str, ...] = ()
    #: each of *runtime_starts* whose column arm writes the clock with an offset, and the offset in seconds
    runtime_offsets: tuple[tuple[str, float], ...] = ()
    #: arms writing the value whose row precondition does not take the status the row held before the stay (P1),
    #: with the values it asks: ("func:line", ("pending",))
    off_prior: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: arms writing the value on an object their callers' statements put in the row (P1, the map's
    #: ``HistoryPair.lands``), each with those statements: ("func:line", ("caller's statement", ...))
    landed: tuple[tuple[str, tuple[str, ...]], ...] = ()


def _name(owner: str, line) -> str:
    return f"{owner.rpartition('::')[2]}:{line}"


def _pairs(branch) -> set[tuple[str, int]]:
    """The history calls a branch's pass makes: ``(caller, call line)`` of each of its ``HistoryPair``."""
    return {(p.caller, p.call) for p in getattr(branch, "history", None) or []}


def _lines(branch) -> set[int]:
    return {branch.line, *(getattr(branch, "other_lines", None) or [])} - {None}


def _now_only(branch) -> float | None:
    """The seconds past the clock an arm writes, read only for the clock itself (:data:`attr_time.NOW`): 0; None for
    any other value.  ``before``'s callers hand a reader of the map's ``amount`` (rerun's ``_written_offset``)."""
    return 0.0 if branch.outcome in NOW else None


def tied(b, owner: str, subject: str, column: str, arms: list, key_froms: list,
         together: Callable[[str, int, int], bool] | None = None) -> list:
    """The column's *arms* (of *owner*) the map ties to the status arm *b* (bundle A, A-2, out/gm/qk-design.md,
    tmaeno's OK 2026-11-16): those whose ``same_pass`` names *b*'s line for the status, or that *b*'s ``same_pass``
    names -- updateTaskStatusByContFeeder_JEDI's 1373 names 1370 'assigning', where its 1352 (``timeNow``) is on
    another path; else the one arm of the column at every statement *b* writes at (``KeyFrom.writes``):
    prepareTasksToBeFinished_JEDI's 4075 writes 3971 'tobroken' and lockedBy only by 3839 (NULL).  Empty where the map
    ties none, or a statement of *b*'s holds more than one arm of the column and no ``same_pass`` picks one.
    The statement's one arm counts only where one call can run it and *b* (*together*, the map's ``flow.together``):
    reactivatePendingTasks_JEDI's execute at 4729 writes the status by 4715 ('exhausted') or 4728 (status=oldStatus),
    and modificationtime only by 4723, ``sql = sqlTO`` in 4715's arm of the ``if``, which 4728's run never passes
    (the investigator's u8 W9, NT-registered-late: 4728 began the stay of 'registered' writing no modificationtime)."""
    attr, col = subject.partition(".")[2], column.partition(".")[2]
    by_pass = [c for c in arms
               if any(s.column == attr and s.line in _lines(b) for s in getattr(c, "same_pass", None) or [])
               or any(s.column == col and s.line in _lines(c) for s in getattr(b, "same_pass", None) or [])]
    if by_pass:
        return by_pass
    statements = [kf for kf in key_froms if kf.owner == owner and set(kf.writes.get(subject, [])) & _lines(b)]
    lines = {line for kf in statements for line in kf.writes.get(column, [])}
    if len(lines) != 1 or not all(kf.writes.get(column) for kf in statements):
        return []
    return [c for c in arms if _lines(c) & lines and (together is None or together(owner, b.line, c.line))]


def time_column(column_junctions: list) -> bool:
    """Whether an arm of the column writes the time it runs."""
    return any(b.outcome in NOW for j in column_junctions for b in j.branches)


def asked_values(texts: list[str], attr: str) -> set[str] | None:
    """The values ``attr = v`` or ``attr IN (a, b)`` in *texts* ask (a branch's ``row_precondition``); None where
    none of them tests *attr*, or one tests it against a bind (``status=:currentStatus``, throttleTask_JEDI's 2969):
    what that takes is known only at run time, so the term says no values (P1's measure)."""
    found: set[str] = set()
    tested = False
    for text in texts or []:
        m = re.fullmatch(rf"\s*{re.escape(attr)}\s*(?:=\s*(.+?)|\s+IN\s*\((.*)\))\s*", text, flags=re.I)
        if not m:
            continue
        values = {v.strip().strip("'\"") for v in (m[1] or m[2] or "").split(",") if v.strip()}
        if any(v.startswith(":") for v in values):
            return None
        tested = True
        found |= values
    return found if tested else None


def restricted_values(statement, subject: str) -> set[str] | None:
    """The values a selecting statement restricts *subject* to (its ``restricts`` pairs); None where it does not."""
    values = {p.partition("=")[2] for p in getattr(statement, "restricts", None) or [] if p.partition("=")[0] == subject}
    return values or None


def before(status_junctions: list, column_junctions: list, subject: str, value: str, column: str, key_froms: list,
           running: Callable[[object], bool], read_at: Callable[[str, int], object | None], row_tables: set[str],
           born: Callable[[str, object], bool], nulls: bool = False, existed: bool = False,
           status_born: Callable[[str, object], bool] | None = None,
           offset_of: Callable[[object], float | None] = _now_only,
           together: Callable[[str, int, int], bool] | None = None,
           held: Callable[[str], tuple[bool, object]] | None = None, prior: str | None = None) -> Before | None:
    """*column* (``Class.attr``) of a row while *subject* held *value*: see the module; None for a column no arm
    writes the time it runs.  *status_junctions* and *column_junctions* are the map's writers of the two; *key_froms*
    the dump's KeyFroms (each statement's row-naming terms, the subjects it writes by line, its table, its sources),
    *running* whether a placed caller may run one; *read_at* (owner, line) the map's selecting statement there;
    *row_tables* the tables (lower case) that hold rows of the column's class; *born* (owner, branch) whether the
    branch makes the row.

    *nulls*: the column is one a selecting statement tests ``IS NULL`` (Q1 batch 2 part 1), its states read on a
    timeline: an arm of the value's pass may be tied with any arm of it, whatever that writes, each such arm kept
    (``starts``: "func:line with l1,l2"), and the value is never ``known`` here.

    *existed* (bundle A, A-3): the row's status history holds a state before the stay's, so an arm writing the value
    that makes the row (*status_born*, owner and branch) did not begin it: left out (``births``) --
    getTasksToRefine_JEDI's 1190 INSERT of a task at 'registered' for NT-registered-late, whose stay
    reactivatePendingTasks_JEDI's ``SET status=oldStatus`` began.  *offset_of*: the seconds past the clock an arm writes
    (rerun.s ``_written_offset``), None for no clock; the default reads the clock itself only.  *held*: ``(known,
    value)`` of another column of the row all the stay, for a statement whose rows are restricted on it
    (:func:`_term_off`: getCoJumboJobsToBeFinished's 1455 takes eventService 5, the job held NULL).

    *prior* (P1, walk w17 / w19, u4 NT-exhausted-late 5): the status the row's history holds just before the stay's
    row.  An arm writing the value whose row precondition asks the status in values without it could not have moved
    that row in: left out (``off_prior``, with the values it asks) -- reactivatePendingTasks_JEDI's 4715 (pending) and
    kickExhaustedTasks_JEDI's 1980 (exhausted), the row having been scouting."""
    if not nulls and not time_column(column_junctions):
        return None
    attr = subject.partition(".")[2]
    now_arms: dict[str, list] = {}
    column_arms: dict[str, list] = {}
    for j in column_junctions:
        for b in j.branches:
            column_arms.setdefault(j.owner, []).append(b)
            if nulls or b.outcome in NOW:
                now_arms.setdefault(j.owner, []).append(b)
    starts, lacking, runtime, births = [], [], [], []
    off_prior: list[tuple[str, list[str]]] = []
    landed: list[tuple[str, list[str]]] = []
    offsets: list[tuple[str, float]] = []
    runtime_starts: list[str] = []
    runtime_offsets: list[tuple[str, float]] = []
    status_outcomes: dict[tuple[str, int], str] = {}
    status_arms: dict[str, list] = {}
    for j in status_junctions:
        if j.subject != subject:
            continue
        for b in j.branches:
            status_arms.setdefault(j.owner, []).append(b)
            outcome = b.outcome or ""
            for line in _lines(b):
                status_outcomes[(j.owner, line)] = outcome
            if outcome.startswith(RUN_TIME):
                runtime.append(_name(j.owner, b.line))
                # E-2: its pass's column arm, tied as a start's is, with the clock
                if not nulls:
                    rt_ties = [c for c in tied(b, j.owner, subject, column, column_arms.get(j.owner, []), key_froms, together)
                               if offset_of(c) is not None]
                    if rt_ties:
                        mate = min(c.line for c in rt_ties)
                        said = f"{_name(j.owner, b.line)} with {mate}"
                        runtime_starts.append(said)
                        shift = {offset_of(c) for c in rt_ties if c.line == mate} - {0.0, None}
                        if shift:
                            runtime_offsets.append((said, min(s for s in shift if s is not None)))
                continue
            if outcome.strip("'\"") != value:
                continue
            if existed and status_born is not None and status_born(j.owner, b):
                births.append(_name(j.owner, b.line))
                continue
            # P1: the row's status before the stay is not one its row precondition takes
            asked_prior = asked_values(getattr(b, "row_precondition", None) or [], attr) if prior is not None else None
            if asked_prior is not None and prior not in asked_prior:
                off_prior.append((_name(j.owner, b.line), sorted(asked_prior)))
                continue
            # P1 (walk w19's gap 1, the map's BJ-7): an arm writing the value on an object its callers' statements put
            # in the row is no write of its own -- those statements' arms are, read as such
            if (through := _landed_elsewhere(b, j.owner, subject, key_froms)) is not None:
                landed.append((_name(j.owner, b.line), through))
                continue
            # A-2: the column's arms the map ties to this one (same_pass, or its statement's one arm of the column) --
            # a clock with an offset among them -- before those of its history call
            ties = [c for c in tied(b, j.owner, subject, column, column_arms.get(j.owner, []), key_froms, together)
                    if nulls or offset_of(c) is not None]
            if ties:
                mates = sorted({c.line for c in ties})
            else:
                pairs = _pairs(b)
                mates = sorted(c.line for c in now_arms.get(j.owner, []) if pairs & _pairs(c))
            if mates:
                said = f"{_name(j.owner, b.line)} with {','.join(map(str, mates)) if nulls else mates[0]}"
                starts.append(said)
                shift = {offset_of(c) for c in ties if c.line == mates[0]} if ties and not nulls else {0.0}
                if shift - {0.0, None}:
                    offsets.append((said, min(s for s in shift if s is not None)))
            else:
                lacking.append(_name(j.owner, b.line))
    left: list[str] = []
    out: list[tuple[str, str]] = []
    for j in column_junctions:
        for b in j.branches:
            name, lines = _name(j.owner, b.line), _lines(b)
            every = [kf for kf in key_froms if kf.owner == j.owner and set(kf.writes.get(column, [])) & lines]
            statements = [kf for kf in every if running(kf)]
            asked = asked_values(getattr(b, "row_precondition", None) or [], attr)
            if born(j.owner, b):
                out.append((name, "a birth: written as the row is made"))
            elif every and not statements:
                out.append((name, f"its statement(s) {sorted({kf.statement for kf in every})} run from no placed caller"))
            elif (moves := _moves_only(statements, subject, status_outcomes)) and _writes_status_with(
                    b, j.owner, statements, subject, column, status_arms.get(j.owner, []), column_arms.get(j.owner, []),
                    key_froms, together):
                out.append((name, f"its statement at {moves[0]} writes {attr} too, to {moves[1]}"))
            elif asked is not None and value not in asked:
                out.append((name, f"its row precondition asks {attr} in {sorted(asked)}"))
            elif statements and all(offs := [_statement_off(terms, subject, value, read_at, held)
                                             for terms in _by_statement(statements).values()]):
                out.append((name, "; ".join(sorted(set(offs)))))
            elif statements and all(kf.table for kf in statements) and not {kf.table.lower() for kf in statements} & row_tables:
                out.append((name, f"it writes {sorted({kf.table for kf in statements if kf.table})}, which hold no row of "
                                  f"{column.partition('.')[0]}"))
            else:
                left.append(name)
    # a start whose column arm writes the clock with an offset leaves the value to the timeline (``offsets``)
    known = bool(starts) and not lacking and not left and not nulls and not offsets
    return Before(known, tuple(starts), tuple(lacking), tuple(runtime), tuple(left), tuple(out), tuple(offsets),
                  tuple(births), tuple(runtime_starts), tuple(runtime_offsets),
                  tuple((n, tuple(v)) for n, v in off_prior), tuple((n, tuple(v)) for n, v in landed))


def _plain_owner(owner: str) -> str:
    """*owner* as ``file::function``: without a repository's ``panda:`` before its file, nor a class before the
    function (a history pair's caller spells ``TaskComplexModule.prepareTasksToBeFinished_JEDI``, a KeyFrom's and a
    junction's owner the function alone)."""
    rel, _, qual = (owner.partition(":")[2] if owner.startswith("panda:") else owner).partition("::")
    return f"{rel}::{qual.rpartition('.')[2]}"


def _landed_elsewhere(b: Any, owner: str, subject: str, key_froms: list) -> list[str] | None:
    """P1 (walk w19's gap 1; the map's BJ-7, ``HistoryPair.lands``): where every history pair of the arm *b* is in a
    function other than its own *owner*, the row the arm's object is, and lands its value in the row at statements of
    that function writing *subject* (the map's KeyFrom) -- setScoutJobData_JEDI's 'exhausted' at 1426, which writes no
    row itself, put in the row by prepareTasksToBeFinished_JEDI's 4075 and setScoutJobDataToTasks_JEDI's 3607 --
    those statements, "func's line"; None where the arm has no pair, a pair is its own function's or another row's, or
    lands nowhere a KeyFrom of that function writes the subject."""
    pairs = list(getattr(b, "history", None) or [])
    if not pairs:
        return None
    here = _plain_owner(owner)
    out: list[str] = []
    for p in pairs:
        caller, lands = str(getattr(p, "caller", "") or ""), list(getattr(p, "lands", None) or [])
        if not caller or _plain_owner(caller) == here or not lands or getattr(p, "row", "") != "same":
            return None
        for st in lands:
            if not any(_plain_owner(kf.owner) == _plain_owner(caller) and str(kf.statement) == str(st)
                       and (kf.writes or {}).get(subject) for kf in key_froms):
                return None
            out.append(f"{caller.rpartition('::')[2].rpartition('.')[2]}'s {st}")
    return list(dict.fromkeys(out))


def _moves_only(statements: list, subject: str, status_outcomes: dict[tuple[str, int], str]) -> tuple[int, list[str]] | None:
    """Where every statement of *statements* (KeyFroms of the statements writing a column at an arm) writes *subject*
    too, each of its arms of it a literal (*status_outcomes*, by owner and line): the first statement's line and the
    literals, sorted.  None where one writes no *subject*, or writes it from a value known only at run time or by a line
    the map has no arm of (bundle E, E-3)."""
    by = _by_statement(statements)
    if not by:
        return None
    literals: set[str] = set()
    for (owner, _), group in by.items():
        lines = {line for kf in group for line in kf.writes.get(subject, [])}
        if not lines:
            return None
        for line in lines:
            outcome = status_outcomes.get((owner, line))
            if outcome is None or outcome.startswith(RUN_TIME):
                return None
            literals.add(outcome.strip("'\""))
    return min(statement for _, statement in by), sorted(literals)


def _writes_status_with(b, owner: str, statements: list, subject: str, column: str, status_arms: list, column_arms: list,
                        key_froms: list, together: Callable[[str, int, int], bool] | None) -> bool:
    """The investigator's u10 W13: whether *statements* (writing *column* at the arm *b* of *owner*) write *subject*
    whenever *b* writes.  A SQL statement writes every column it names; a flush of an object's changed fields (the map's
    ``KeyFrom.flushed_in``) writes *subject* only where a pass set it, so only where the map ties *b* to a status arm
    of *owner* (:func:`tied`): doBasicPostProcess's 76 ``lockedBy=None`` with its 77 status, flushed by updateTask_JEDI
    at 116; not JobGenerator's runImpl unlock at 941, flushed at 949 with no status in its SET."""
    if not any(getattr(kf, "flushed_in", "") for kf in statements):
        return True
    return any(any(c is b for c in tied(sb, owner, subject, column, column_arms, key_froms, together)) for sb in status_arms)


def _by_statement(key_froms: list) -> dict[tuple[str, int], list]:
    """KeyFroms by their statement: the map keeps one for each row-naming term of a statement."""
    out: dict[tuple[str, int], list] = {}
    for kf in key_froms:
        out.setdefault((kf.owner, kf.statement), []).append(kf)
    return out


def _statement_off(terms: list, subject: str, value: str, read_at: Callable[[str, int], object | None],
                   held: Callable[[str], tuple[bool, object]] | None = None) -> str:
    """Why a statement, by its terms' KeyFroms, takes no row holding *value*: one of its terms takes none
    (``_term_off``); "" where none of them says so."""
    return next((said for kf in terms if (said := _term_off(kf, subject, value, read_at, held))), "")


def _other_off(statement, subject: str, held: Callable[[str], tuple[bool, object]]) -> str:
    """A restriction of *statement* on another column of *subject*'s class that the row's value all the stay
    (*held*) fails: ``"eventService in ['5'], the row held None"``; "" where none (a NULL fails every equality)."""
    cls = subject.partition(".")[0]
    by: dict[str, set[str]] = {}
    for p in getattr(statement, "restricts", None) or []:
        col, _, v = p.partition("=")
        if col != subject and col.partition(".")[0] == cls:
            by.setdefault(col, set()).add(v)
    for col, values in sorted(by.items()):
        known, v = held(col)
        if known and (v is None or str(v) not in values):
            return f"{col.partition('.')[2]} in {sorted(values)}, the row held {v!r} all the stay"
    return ""


def _term_off(kf, subject: str, value: str, read_at: Callable[[str, int], object | None],
              held: Callable[[str], tuple[bool, object]] | None = None) -> str:
    """Why a statement's row-naming term (its KeyFrom) takes no row holding *value*: a term on *subject*'s column
    filled only by literals of other values (updateJobStatus' 297 asks jobStatus 'waiting'), or a term every source of
    which is a selecting statement's rows restricting *subject* to other values (lockJobsForFinisher's 906 by the
    PandaIDs its 900 selects at transferring) -- rows of another function's statement only where the map places every
    route into the statement (``routes_open`` false).  A source of any other kind (a parameter an API fills: killJob's
    pandaID) leaves the term open: "".  A selecting statement restricting another column of the row to values the row
    did not hold all the stay (*held*) takes none of its rows either: getCoJumboJobsToBeFinished's 1455 takes
    eventService 5, and the job held NULL from its birth (P24)."""
    attr = subject.partition(".")[2]
    sources = getattr(kf, "sources", None) or []
    if not sources:
        return ""
    column = re.split(r"\s*(?:!=|<>|>=|<=|=|<|>|\bIN\b)", kf.term or "", maxsplit=1, flags=re.I)[0].strip()
    if column.lower() == attr.lower() and all(getattr(s, "kind", "") == KEY_CONSTANT for s in sources):
        constants = {s.name.strip("'\"") for s in sources}
        return f"its statement at {kf.statement} asks {attr} in {sorted(constants)}" if value not in constants else ""
    said = []
    for s in sources:
        owner = getattr(s, "site_owner", "") or kf.owner
        if getattr(s, "kind", "") != KEY_ROWS or not getattr(s, "site_line", None):
            return ""
        if owner != kf.owner and getattr(kf, "routes_open", True) is not False:
            return ""
        rs = read_at(owner, s.site_line)
        values = restricted_values(rs, subject) if rs is not None else None
        if values is not None and value not in values:
            said.append(f"{owner.rpartition('::')[2]}@{s.site_line} ({attr} in {sorted(values)})")
            continue
        other = _other_off(rs, subject, held) if rs is not None and held is not None else ""
        if not other:
            return ""
        said.append(f"{owner.rpartition('::')[2]}@{s.site_line} ({other})")
    return f"its statement at {kf.statement} takes the rows of {', '.join(said)}"
