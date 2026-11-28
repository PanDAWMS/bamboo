"""What a time column of the row held over a stay, read from the records (Q1 part 1: analyzer handover
out/gm/qk-design.md, the Q1 design summary, tmaeno's OK 2026-11-15 23:06), where M3(a)-1 (``stay_value``) leaves it open:
an arm that may write it in the stay (its ``left``), or one that may begin the stay without writing it (``lacking``).

A write is read where it shows, not where a run of the writer's own mark does: the map's must prints of the arm
(``Branch.must_prints``) whose hole it names as the row's key (``Branch.must_names``), found among the key's records
under any mark -- ``_read_task_with_unprocessed_inputs``' lock UPDATE prints its binds under its caller's
``getTasksToBeProcessed_JEDI < jediTasks=[...] >``.  A print of the statement's own bind map (part ``bind``) says the
statement ran there (``ran``); one of the message or the logger's mark says only that the pass reached the print, and
the arm may have run (``reached``).

The column's value is kept as bounds, not one value: the least and the most it may hold.  A write the arm makes with the
clock (``attr_time.NOW``) holds the print's time; any other value is not read here (the map gives no base and offset
for a write's outcome) and leaves the bounds open.  A ``reached`` write widens the bounds by its value; a ``ran`` one
sets them.  An arm neither read nor shown not to have written (judgement 3's premises) may write at any moment of the
stay: its writes widen the bounds from then on, unless the reader names it as having not (``assume``).

A term ``col < clock + offset`` is then surely true for the row at a moment where the most the column may hold is
below it, and surely false where the least is not.  NT-tobroken: modificationTime held at most 20:29:16.42 (the stay's
start) until the mover's own UPDATE at 20:34:44.34, so ``modificationtime < now - 5 min`` surely held from 20:34:16.42.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any

#: the bounds of a value nothing bounds
LOW = datetime.datetime.min
HIGH = datetime.datetime.max

#: how a print shows a write: the statement ran with the printed binds, or the pass reached the print
RAN = "ran"
REACHED = "reached"

#: A column a selecting statement tests ``IS NULL`` (Q1 batch 2 part 1, out/gm/qk-design.md, tmaeno's OK 2026-11-16)
#: holds one of two states, kept as a time column's value is, as bounds: NULL below any value, a value above it.
#: ``(NULL, NULL)`` is surely NULL, ``(SET, SET)`` surely a value, ``(NULL, SET)`` either; a write read, an open arm and
#: the stay's start set and widen them as they do a time's.  getTasksToBeFinished_JEDI's ``lockedBy IS NULL``.
NULL = LOW
SET = HIGH
#: the states an arm's outcome writes: the literal ``None``, a value, or either
NULL_ONLY = (NULL, NULL)
SET_ONLY = (SET, SET)
EITHER = (NULL, SET)


@dataclass(frozen=True)
class Write:
    """A write of the column the records show, at the print's time."""

    at: datetime.datetime
    #: the least and the most the column holds after it (``LOW``/``HIGH`` where its value is not read)
    lo: datetime.datetime
    hi: datetime.datetime
    #: ``RAN`` or ``REACHED``
    how: str
    #: the arms the print reads for, "func:line" each
    arms: tuple[str, ...]
    #: the print, "func:line"
    where: str
    #: the machine's short name, for the words and for comparing with other short names
    machine: str
    #: the machine as the print's record names it -- the log list's name, which an ask of its logs must carry
    host: str = ""


@dataclass(frozen=True)
class Opening:
    """An arm that may write the column at any moment of the stay: neither read nor shown not to have written."""

    arm: str
    #: the least and the most it writes, as offsets from the moment it runs (``None``: not read, any value)
    lo: datetime.timedelta | None
    hi: datetime.timedelta | None


@dataclass(frozen=True)
class Timeline:
    """The column over [start, end]: its bounds as the stay began, the writes read in the stay, the arms open."""

    start: datetime.datetime
    end: datetime.datetime
    #: the bounds as the stay began; and the same where the open arms are named as having not written it
    first: tuple[datetime.datetime, datetime.datetime]
    first_assumed: tuple[datetime.datetime, datetime.datetime]
    writes: tuple[Write, ...] = ()
    opens: tuple[Opening, ...] = ()
    #: the arms shown not to have written it (judgement 3's premises held), "func:line" each
    absent: tuple[str, ...] = ()
    #: where the arms that may have begun the stay were narrowed (P3), those left, as M3(a)-1 names them
    begun_by: tuple[str, ...] = ()
    #: those of them no print names the row at the stay's start, while another's does: named, where the open arms
    #: are, as having not begun it (*first_assumed* leaves them out)
    begun_assumed: tuple[str, ...] = ()
    #: a column tested ``IS NULL``: the arms read as writing a value they know only at run time, as one that is not
    #: None (``runtime(pid)``), "func:line" each
    premised: tuple[str, ...] = ()
    #: the writes a print reached whose statement's guard the pass's printed values read false: not written, each
    #: ``(at, "func:line", machine, the guard with its values)`` (bundle A, A-1)
    not_run: tuple[tuple[datetime.datetime, str, str, Any], ...] = ()
    #: arms writing the status from a value known only at run time whose write the records show as the stay began,
    #: read as having written the value seen (A-3), "func:line" each
    begun_runtime: tuple[str, ...] = ()
    #: arms writing the status from a value known only at run time, in no function of an arm that may begin it with
    #: the value itself, of which no write was read as it began: read, as M3(a)-1 reads them, as not having begun it --
    #: a premise said with *begun_by* (A-3), "func:line" each
    runtime_unread: tuple[str, ...] = ()
    #: the row's value of the column as the rows file read it, where every arm of the column writes the clock with one
    #: offset: ``(written at, the value, the arms, when it was read)`` -- the last write was then, and none since
    #: (bundle A, A-4: P24, NT-scouting-late's assessmentTime 19:53:41 by prepareTasksToBeFinished_JEDI:3744 or
    #: getAchievedTasks_JEDI:3283); bundle F, F-3 adds the arms put apart, each with why M3(a)-1 left it out of the
    #: stay (getAchievedTasks_JEDI:3283's statement takes running and pending rows only); K-1, where the arms write
    #: other values too, the write the records show whose clock is the value, with the arms writing another value
    #: named as having not written it again after them (NJ-holding-late's endTime by updateJobStatus:233)
    row_value: tuple[Any, ...] | None = None
    #: K-2 (a): writes a print reached, read as run, the statuslog showing their statement's own status value then:
    #: ``(at, "func:line", what showed it)`` each (prepareTasksToBeFinished_JEDI's 4075, lockedBy NULL with 'tobroken')
    confirmed: tuple[tuple[datetime.datetime, str, Any], ...] = ()
    #: K-3 (b): stretches a print of the column's value shows it held: ``(since, until, value, the arms, the print
    #: "func:line", the print's machine, the write's machine)`` -- the write the records show whose clock the printed
    #: value is ran at *since*, and nothing wrote the column from then to the print at *until* (NT-defined-late's
    #: lockedTime 14:56:41, written by getTaskWithID_JEDI:1818 on aipanda082 and printed by unlockTasks_JEDI:897 on
    #: aipanda081 at 15:57:05.666)
    witnessed: tuple[tuple[datetime.datetime, datetime.datetime, datetime.datetime, tuple[str, ...], str, str, str],
                     ...] = ()
    #: K-3 (c): stretches where open arms did not write the column, their statements writing another column a print
    #: shows held a value then: ``(since, until, the arms, that column)`` (lockedBy's unlock arms, which null
    #: lockedTime too, while lockedTime held 14:56:41)
    quiet: tuple[tuple[datetime.datetime, datetime.datetime, tuple[str, ...], str], ...] = ()
    #: K-3 (c): writes a print reached, read as run, their statement's write of another column of the row read as run
    #: by a print of that column (*witnessed* of its timeline): ``(at, "func:line", what showed it)`` each
    #: (getTaskWithID_JEDI:1847's lockedBy at 14:56:41.571, by its 1818's lockedTime)
    tied: tuple[tuple[datetime.datetime, str, Any], ...] = ()
    #: P1: the arms writing the value whose row precondition does not take the status the row held before the stay
    #: (*prior*), with the values it asks: ("func:line", ("pending",)) -- they could not have begun it
    begun_off_prior: tuple[tuple[str, tuple[str, ...]], ...] = ()
    prior: str = ""
    #: P1 (the map's HistoryPair.lands): arms writing the value on an object their callers' statements put in the row,
    #: each with those statements -- no write of their own, so not a begin of their own
    begun_landed: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: P1 (the map's BJ-8): arms whose object comes only from rows a select picks by a status the row never held before
    #: the stay, each with the said reading: ("func:line", said)
    begun_off_rows: tuple[tuple[str, Any], ...] = ()
    #: P81: writes their callers' own later writes of the column cannot undo while the row holds the stay's value:
    #: ``(at, "func:line", callers "file:line", their arms, the values they take, the status, the stay's value)``
    stood: tuple[tuple[datetime.datetime, str, tuple[str, ...], tuple[str, ...], tuple[str, ...], str, str], ...] = ()
    #: P81b: for each *stood* write, its caller's pass that made it -- the caller's turn on the row, asked on the
    #: write's machine -- and what its prints settle of the caller's guard names, or the asks kept for it: said, each
    stood_pass: tuple[Any, ...] = ()
    #: P132: the column's write the stay's start pass printed, read on the start row's host where no arm the map ties
    #: to the column is read as beginning the stay: ``(the value, "func:line", machine, printed at)``; *first* is it
    start_written: tuple[Any, ...] = ()

    def read(self) -> bool:
        """Whether the records or the row read anything of the column: a write, an arm shown not to, the row's value."""
        return bool(self.writes or self.absent or self.row_value or self.witnessed)

    def pieces(self, assume: bool = False) -> list[tuple[datetime.datetime, datetime.datetime, datetime.datetime,
                                                          datetime.datetime, tuple[Opening, ...]]]:
        """``(from, to, lo, hi, opens)`` over [start, end], cut at each write read: the bounds the writes read leave,
        and the arms that may write it in the piece (none where *assume* names them as having not).  From the row's
        value's write on (*row_value*), the column holds that value and no arm writes it; so too inside each stretch a
        print shows (*witnessed*); inside each *quiet* stretch, the arms it names do not write it."""
        out = []
        lo, hi = self.first_assumed if assume else self.first
        at = self.start
        opens = () if assume else self.opens
        for w in sorted(self.writes, key=lambda w: w.at):
            if not self.start < w.at <= self.end:
                continue
            out.append((at, w.at, lo, hi, opens))
            lo, hi = (w.lo, w.hi) if w.how == RAN else (min(lo, w.lo), max(hi, w.hi))
            at = w.at
        out.append((at, self.end, lo, hi, opens))
        if self.row_value is not None:
            since, value = self.row_value[0], self.row_value[1]
            out = _within(out, since, HIGH, lambda p: (value, value, ()))
        for since, until, value, *_ in self.witnessed:
            out = _within(out, since, until, lambda p, v=value: (v, v, ()))
        for since, until, arms, _ in self.quiet:
            out = _within(out, since, until, lambda p, n=arms: (p[2], p[3], tuple(o for o in p[4] if o.arm not in n)))
        return out


def _within(pieces, since: datetime.datetime, until: datetime.datetime, change):
    """*pieces* with their parts inside [*since*, *until*) changed: *change* takes a piece and gives its ``(lo, hi,
    opens)`` there; a piece across either end is cut at it."""
    out = []
    for p in pieces:
        a, z = p[0], p[1]
        if z <= since or a >= until:
            out.append(p)
            continue
        if a < since:
            out.append((a, since, *p[2:]))
        inner = (max(a, since), min(z, until), *p[2:])
        out.append((inner[0], inner[1], *change(inner)))
        if z > until:
            out.append((until, z, *p[2:]))
    return out


def fold(writes, lo: datetime.datetime, hi: datetime.datetime) -> tuple[datetime.datetime, datetime.datetime]:
    """The bounds *writes* leave, in time order, from *lo* and *hi*: a ``RAN`` write sets them, a ``REACHED`` one widens
    them by its value."""
    for w in sorted(writes, key=lambda w: w.at):
        lo, hi = (w.lo, w.hi) if w.how == RAN else (min(lo, w.lo), max(hi, w.hi))
    return lo, hi


def state_opening(arm: str, states: tuple[datetime.datetime, datetime.datetime]) -> Opening:
    """An open arm of a column tested ``IS NULL`` writing *states* (``NULL_ONLY``, ``SET_ONLY``, ``EITHER``): the state
    it writes holds whatever moment it runs, so its offsets are the farthest ones, which ``_plus`` holds at ``NULL``
    and ``SET``."""
    return Opening(arm, None if states[0] == NULL else datetime.timedelta.max,
                   None if states[1] == SET else datetime.timedelta.min)


def first_bounds(begun: datetime.datetime, since: datetime.datetime, starts: bool, lacking: bool, writes,
                 opens, start: tuple[datetime.datetime, datetime.datetime] | None = None) -> tuple[datetime.datetime, datetime.datetime]:
    """The column's bounds as the stay began at *begun*: *begun* itself where an arm writing the value and the column
    may have begun it (*starts*) -- *start*, where the column's arm of that pass writes another value than the clock
    (the states of a column tested ``IS NULL``; the clock with an offset, bundle A's A-2); where one writing the value
    alone may have (*lacking*), or none
    writing both is read, what the writes read from *since* to *begun* leave, from no bound, widened by *opens* -- the
    last write before the stay may be older than *since*, and is then not read."""
    ways = []
    if starts:
        ways.append(start or (begun, begun))
    if lacking or not starts:
        lo, hi = fold([w for w in writes if since <= w.at <= begun], LOW, HIGH)
        for o in opens:
            lo = LOW if o.lo is None else min(lo, _plus(since, o.lo))
            hi = HIGH if o.hi is None else max(hi, _plus(begun, o.hi))
        ways.append((lo, hi))
    return min(w[0] for w in ways), max(w[1] for w in ways)


def _plus(t: datetime.datetime, d: datetime.timedelta) -> datetime.datetime:
    try:
        return t + d
    except OverflowError:
        return HIGH if d > datetime.timedelta(0) else LOW


def bounds_at(piece, t: datetime.datetime) -> tuple[datetime.datetime, datetime.datetime]:
    """The column's bounds at *t* inside *piece*: the piece's, widened by what an open arm may have written from the
    piece's start to *t* -- its value at a moment *u* lies in [u + lo, u + hi]."""
    a, _, lo, hi, opens = piece
    for o in opens:
        lo = LOW if o.lo is None else min(lo, _plus(a, o.lo))
        hi = HIGH if o.hi is None else max(hi, _plus(t, o.hi))
    return lo, hi


def surely_true(op: str, offset: datetime.timedelta, pieces) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Where ``col <op> clock + offset`` surely holds: below it, the most the column may hold; above it, the least.
    An open arm whose most is the moment it runs (the clock) never lets ``<`` with a negative offset surely hold."""
    out = []
    for p in pieces:
        a, b = p[0], p[1]
        if op in ("<", "<="):
            # col < t + offset for every value the column may hold at t: an open arm's write at u <= t holds at most
            # u + o.hi <= t + o.hi, below t + offset only where o.hi < offset; the writes read hold at most hi
            if any(o.hi is None or o.hi >= offset for o in p[4]):
                continue
            turn = _plus(p[3], -offset)
            if turn < b:
                out.append((max(a, turn), b))
        elif op in (">", ">="):
            lo, _ = bounds_at(p, a)
            turn = _plus(lo, -offset)
            if turn > a:
                out.append((a, min(b, turn)))
    # the pieces' spans joined where they meet
    joined: list[tuple[datetime.datetime, datetime.datetime]] = []
    for a, b in out:
        if joined and a <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], b))
        else:
            joined.append((a, b))
    return joined


def surely_false(op: str, offset: datetime.timedelta, pieces) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Where ``col <op> clock + offset`` surely fails, piece by piece as :func:`surely_false_between` reads one: below
    it, up to where the least the column may hold, less the offset, is reached; above it, from where the most is."""
    out = []
    for p in pieces:
        a, b = p[0], p[1]
        if op in ("<", "<="):
            lo, _ = bounds_at(p, a)
            turn = _plus(lo, -offset)
            if lo != LOW and turn >= a:
                out.append((a, min(b, turn)))
        elif op in (">", ">="):
            if any(o.hi is None or o.hi > offset for o in p[4]) or p[3] == HIGH:
                continue
            turn = _plus(p[3], -offset)
            if turn <= b:
                out.append((max(a, turn), b))
    joined: list[tuple[datetime.datetime, datetime.datetime]] = []
    for a, b in out:
        if joined and a <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], b))
        else:
            joined.append((a, b))
    return joined


def surely_false_all(op: str, offset: datetime.timedelta, pieces) -> bool:
    """Whether ``col <op> clock + offset`` surely fails at every moment of the pieces."""
    return bool(pieces) and surely_false_between(op, offset, pieces, pieces[0][0], pieces[-1][1])


def surely_false_between(op: str, offset: datetime.timedelta, pieces, a: datetime.datetime, b: datetime.datetime) -> bool:
    """Whether ``col <op> clock + offset`` surely fails at every moment of [a, b]: a selection that ran then did not
    return the row on it (P5).  An open arm writes from its piece's start, not from *a*."""
    met = False
    for p in pieces:
        lo_t, hi_t = max(p[0], a), min(p[1], b)
        if lo_t > hi_t:
            continue
        met = True
        if op in ("<", "<="):
            # col >= t + offset for every value at t: lo(t) >= t + offset, worst at the latest t
            lo, _ = bounds_at(p, hi_t)
            if lo == LOW or _plus(lo, -offset) < hi_t:
                return False
        elif op in (">", ">="):
            # col <= t + offset for every value at t: an open arm's at most t + o.hi, the writes read's at most hi
            if any(o.hi is None or o.hi > offset for o in p[4]) or p[3] == HIGH or _plus(p[3], -offset) > lo_t:
                return False
        else:
            return False
    return met


def surely_state_between(null: bool, pieces, a: datetime.datetime, b: datetime.datetime) -> bool:
    """Whether a column tested ``IS NULL`` surely is NULL (*null*), or surely holds a value, at every moment of
    [*a*, *b*]: its bounds there, widened by the open arms (:func:`bounds_at`), are that state alone."""
    met = False
    for p in pieces:
        lo_t, hi_t = max(p[0], a), min(p[1], b)
        if lo_t > hi_t:
            continue
        met = True
        lo, hi = bounds_at(p, hi_t)
        if (hi != NULL) if null else (lo != SET):
            return False
    return met


def state_spans(null: bool, pieces) -> list[tuple[datetime.datetime, datetime.datetime]]:
    """Where a column tested ``IS NULL`` surely is NULL (*null*), or surely holds a value: the pieces whose bounds,
    widened by their open arms to the piece's end, are that state alone, joined where they meet."""
    joined: list[tuple[datetime.datetime, datetime.datetime]] = []
    for p in pieces:
        if not surely_state_between(null, [p], p[0], p[1]):
            continue
        if joined and p[0] <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], p[1]))
        else:
            joined.append((p[0], p[1]))
    return joined
