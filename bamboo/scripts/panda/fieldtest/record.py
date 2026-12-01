"""Answer a run's asks of PanDA's logs from production, one record per ask.

    python -m bamboo.scripts.panda.fieldtest.record --asks <asks.jsonl> --records <dir>
    python -m bamboo.scripts.panda.fieldtest.record --cases <file> --shared <dir>
    python -m bamboo.scripts.panda.fieldtest.record --again (--records <dir> | --cases <file> --shared <dir>)

Run it where PanDA's credentials load: the ``.env`` holding the OIDC token is
read only from /Users/tmaeno/bamboo or below.

**A round.**  The querier stops on the asks it holds no record of and writes
them to ``--asks``.  This answers every one and writes ``records-r<n>.jsonl``
into the case's directory, *n* one past the last round there; the querier
reads the directory with ``--records``.  A round is written once, when every
file it read is settled; a round that cannot settle (a day file still being
compressed after ``--max-wait``) writes nothing and is run again.  Every API
answer is kept under ``answers-r<n>-<time>/`` before it is read.  The formats
are bamboo-e1's and bamboo-8f's (analyzer-handover/stage2-record-format.md,
live-harness/notes/to-querier-15.md and -16.md); the reader is
``bamboo.querier.recorded``.

**Several cases.**  ``--cases`` names, a line each, a case's asks file and its
directory, and one round answers them all: one list of the logs, and one grep
per machine and file with the strings of every case's asks reading it (31
cases asked panda-DBProxy.log on every server machine on 2026-10-29).  Each
case gets its own next round, ``records-r<n>.jsonl`` as one case's round
writes it; the API answers are kept once under ``--shared``, and each case's
``answers-r<n>-<time>/shared.json`` says where.  A later round reads the
rotated files those answers hold again, as it reads its own.

**Machines.**  An ask names its log, and the machine when the run wanted is
one machine's; its service is never its to say ("unsettled").  Both services
list the logs asked by name, and a machine whose list names a log holds it.  A
list is known (``listed``) only when it is done, not truncated, and every name
in it is one asked: an old processor ignores ``log_names`` and lists all.  An
ask with a machine asks that machine alone: ``not listed`` when no list has it,
``no such log`` when its list is known and lacks the log.  An ask without one
asks every machine that lists the log, and says which machines' lists are not
known (``list cut``, ``list failed``).

**What a file covers.**  A day's rotated file holds the lines from the previous
rotation on, and a little past its own: logrotate keeps the mtime it saw
before renaming the file, and the processes write to the renamed file until
postrotate stops them (up to 146 s past the file's mtime among 169 files on
2026-10-14).  So a rotated file covers from the machine's previous rotation to
its own plus :data:`MARGIN`, and neighbours overlap.  A machine's rotation on
a date is the latest mtime among the files it rotated that day in the round's
lists: a quiet log's mtime is its last write, hours before.  The lists hold
only the logs asked, so a round asking only of quiet logs takes their own
mtimes, and a line one writes while its process is being stopped may fall
past the margin (none of the 169 files measured).  The oldest file a list
holds of a log starts at the mtime of the log's file of the day before, as a
list an earlier round kept showed it (:func:`kept_mtimes`): a server keeps 31
of panda-DBProxy.log's day files, so a file a round reads can be the oldest one
(10-29's on four machines, 2026-11-29).  The file of the day before holds no
line written after its mtime, and none was written from it to the rotation, so
every line from it on is in this file or a later one; the start is that file's
own mtime, no later than the machine's rotation that day, which the kept list
may not show (it holds only the logs its round asked).  With no such list the
start is not known.  The current file is
read over its asks' windows alone:
from the earliest start to the latest end, each widened by
:data:`CONTINUE_SLACK`, which the server finds by the records' stamps
(panda-server 90f7c208; read by its tail, a live DBProxy past about 2 GB timed
out at 240 s on a cold disk, and it grows to 14-15 GB before it rotates,
2026-11-02).  It covers from where the read began (its first stamp; its
rotation when the read began at its first byte and that line predates the
list) to the record the read stopped before, or to when the grep was asked
where it read to the file's end, on this machine's clock, which ran 13-203 ms
behind the database's.  A window over 1 GiB is cut, and read on from where it
stopped.  A machine whose processor predates the window greps the whole file
and says no window: it covers from its rotation.  One read from its first byte
with no stamped line holds no record and covers from its rotation or its
mtime, whichever is earlier: server machines list an empty
``panda-JediDBProxy.log`` (2026-10-14), and from its mtime a log made a
second after its rotation left that second unsettled (2026-11-15).

**Greps.**  One request per machine and file, to that machine alone, with the
strings of every ask reading it.  An answer of several strings cut at 1 MB is
the cut answer of the strings that filled it -- each whose records hold at
least as large a part of the answer as the part of the file it read, so that
alone it would be cut as well -- and the others are asked again without them;
one that none filled, or that holds no stamped record, is asked again in
halves.  A string cut, alone or so, makes its files ``truncated``.  (Halving
threw each cut answer away: 1012 of the 1737 greps of pin m's round 6 were
cut, 5.8 of its 12.7 h of grep time, though the strings that were not cut
alone held 2.3 MB in aipanda085's JediDBProxy-20261030.gz; of the 861 strings
the rule takes in that round's 850 cut answers of several, none was read whole
by a grep of its own, 2026-10-31.)  A grep that fails fails its own strings
alone: the other greps are still asked
(a two-string half timed out after its file's 19 strings were cut,
2026-10-30).  A grep stopped at the API's timeout is asked again at once, up
to :data:`TIMEOUT_RETRIES` times: what keeps a whole read of a ``.gz`` past
240 s is the disk, and the part the stopped matcher read stays in the page
cache, so the next one goes further (aipanda093's DBProxy-20261029.gz, 1.4 GB
with 521 MB cached, took 312 s, 91 s of it CPU, 2026-10-30).  A rotated file still being compressed (its plain name listed, or a grep answered
:data:`BEING_COMPRESSED`) is waited for; past the day after its date it is
``unreadable``.  A rotated ``.gz`` does not change, so a string an earlier
round's answer for the same machine and file held uncut is read from it again,
and only the other strings are asked (a round asked 16 rotated files again
whole for their new strings, with the 2-17 strings each one's earlier answers
held, 2026-10-30).

**The list after.**  Once its greps are answered, a round lists the logs
again and holds each file it read to that list (:func:`moved`): a rotated file
to the size and mtime it was read at, with no plain name beside it; the
current file to no rotated file of its log the first list lacked, and to no
shrinking.  A log whose files changed is read again from the list after, and
the round lists again, up to :data:`RELIST_TRIES` times; a file still changed
then, or on a machine the list after does not know, fails its strings, so its
asks are deferred.  So a round may run while machines rotate (until
2026-11-01 none ran 06:30-08:30 UTC, the hours they rotate in; tmaeno: list
before and after, and read again what changed).  Each record's ``list_logs``
has ``after``: each list after, when it was asked, its answers, and what moved.

**A cut string.**  A cut string is read from the file's start to the second
before its answer's last record's: the cut can fall inside that second.  Where
an ask's window, widened by :data:`CONTINUE_SLACK` on each side, reaches past
that in a rotated file, the string is asked again in the API's pattern mode, a
regular expression for a line that starts with a stamp inside the stretch
still wanted and holds the string: one grep per machine and file for all such
strings.  An answer cut again is asked again from its last record's second on.
Each side's slack is read by one page at most: past a window's end the rest
of the slack goes unread, and a page that stops before the window's start is
followed from the start (rnd14's ask of a big task's ID over 9 minutes found
the abort's lines filling 1 MB per 1.7 s of log just after its window on
aipanda087, and was stopped with hours to go, 2026-11-20).  A file on a
machine is asked at most :data:`CONTINUE_MAX_PAGES` pattern pages in a round;
what is left is not read, and the output names it.  What the slack or the cap
leaves is not ``searched``, and the querier reads it as not read.
A page that reads no further (one second holding more than 1 MB of its
strings) leaves the string most of its records hold there, the rest of its
stretch not read, and the others are asked on without it: the asks of one file
share its grep, and one ask's busy second would end the others' (16 pages of
pin m's round 5 stopped so, and 69 asks of 20 cases kept holes that another
ask's string made, 2026-10-30).  Such a
grep reads only the lines that start with a stamp: a string inside a record's
later lines (a traceback's) is not found there.  A string an earlier round
read in part is not asked again with the strings: its records and what it
read are taken from that round, and only the rest of its stretch is asked.  A
cut string of the current file is not asked again; a later round reads the
file once it has rotated.  (rescueUnLockedTasksWithPicked_JEDI < vo=atlas
label=user > was cut at 10-28 11:00 in aipanda081's JediDBProxy-20261029.gz,
and its run at 10-29 00:49:09 named task 53348259: one pattern grep of
00:44-00:54 took 33 s for 337 records, 2026-10-30.)

**A record.**  Each ask's record copies the ask and lists, for every machine
it asks, every file whose span meets the window, read or not, with the records
whose lines hold one of the ask's strings: not cut to the window.  A file one
of whose ask's strings was cut also has ``searched``: the closed stretches of
its ``covers`` in which every one of the ask's strings was read (a start not
known stays null), and ``truncated`` says one was cut.  Without it the
querier read a cut file up to its last record, which another string's records
could carry past the cut string's (157 of pin m's 315 cut files, 2026-10-30).
Its ``read`` gives each cut string the stretches of ``covers`` read for it, in
the same form: ``searched`` is where they all meet, and a string of the ask
not in ``read`` was read over all of ``covers``.  So an ask narrower than the
record that holds none of the strings left at a stopped second is read over
its own strings' stretches, where ``searched`` would hole it at the stopped
string's (the querier's door, 2026-10-31: a list of the cut strings alone would
have it ask again strings read whole over their windows once they went on).

**Again.**  ``--again`` records again, as a new round, the asks of a case
whose latest record holds a cut file not searched over the ask's window (the
slack is not asked again): one written without ``searched``, or whose
``searched`` leaves a second of its ``covers`` there out; or a file whose start
was not known that a kept list now gives (:func:`start_now_known`), read over
the ask's window.  Each new record has
``replaces``, the round whose record of the ask the querier reads it instead
of.  A record of an earlier round reads the strings it read in part from that
round's answers, so only what it left is asked.

**A deferred ask.**  The querier never asks again what a record answers, so a
file a record says ``failed`` would stay unsearched though the failure passed
(a grep cut by a server's timeout, 2026-10-14).  An ask any of whose greps or
lists failed -- refused, failed on a machine, or got no response at all (a
connection dropped, 2026-10-26); a grep is the ask's when it held one of the
ask's strings -- gets no record: it is written to the round's
``answers-r<n>-<time>/deferred.jsonl`` with why, and the querier asks it again.
The next round reads the rotated files this one answered from this round's
answers.  ``unreadable``, ``truncated``, ``list cut``, ``not listed`` and ``no
such log`` say what a file or a list is, and are recorded.  A round whose every
ask is deferred writes no records file, and exits 4.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from bamboo.scripts.panda.fieldtest.run import FieldTestError
from bamboo.utils import panda_client as PC

#: how far past a rotation its file is still written to: a slack over the 146 s measured, not a bound
MARGIN = datetime.timedelta(minutes=10)
#: how often a day file being compressed is looked at again
COMPRESS_POLL = datetime.timedelta(minutes=10)
#: a grep of a rotated file still being compressed fails with this at the end of its error (panda-server bf5c9fe2)
BEING_COMPRESSED = "Being compressed"
#: the error of a grep the API stopped at its subprocess timeout (240 s), and how many times one is asked again
TIMED_OUT = "timeout"
TIMEOUT_RETRIES = 2
#: how many times a round reads again the logs whose files changed between its list and the list after its greps (a
#: machine rotates a log once a day, so once is the most a round is expected to need)
RELIST_TRIES = 2
#: how far past each end of an ask's window a cut string is asked again: the querier's EDGE, within which a run near
#: an end of what was searched may go on past it (its door asks again for that once).  Each side is read by one page
#: at most (:func:`slack_read`)
CONTINUE_SLACK = datetime.timedelta(minutes=10)
#: most strings one pattern grep takes: its pattern grows with each (pin m's most in one file was 30, 2026-10-30)
CONTINUE_MAX_STRINGS = 50
#: most pattern pages one file on one machine is asked in a round: a guard, not a budget -- the most read to the end so
#: far was 110 (aipanda089's JediDBProxy, 2026-10-31); rnd14's slack went on at 1 MB per 1.7 s of log (2026-11-20)
CONTINUE_MAX_PAGES = 100
SECOND = datetime.timedelta(seconds=1)
#: the open ends of a stretch: a file's start not known, and no end
LOW, HIGH = datetime.datetime.min, datetime.datetime.max
#: the characters rg's regular expressions read as syntax ("<" is not one, and stays unescaped: a newer rg reads "\<"
#: as a word's start; which rg the servers run is not known)
RG_META = set("\\.+*?()|[]{}^$#&-~")
STAMPED = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
#: the keys of an ask, as the querier writes them
ASK_KEYS = {"name", "service", "machine", "strings", "window", "whole_records"}
FMT = "%Y-%m-%d %H:%M:%S"
ROUND = re.compile(r"^records-r(\d+)\.jsonl$")
#: in a case's round directory: where a round of several cases kept the API answers they shared
SHARED = "shared.json"
#: a log's day file: a panda-* log, or a process's stdout / stderr, panda_<service>_std(out|err).log, which the log API
#: takes too (panda-server's is_log_file, deployed 2026-12-01: the daemon master writes its kills of a worker there)
DATED = re.compile(
    r"^(?P<log>panda-.+|panda_[a-z0-9]+_std(?:out|err)\.log)-(?P<date>\d{8})(?P<gz>\.gz)?$"
)


def utc_now() -> datetime.datetime:
    """This machine's clock in UTC, naive, cut to the second."""
    return datetime.datetime.now(datetime.timezone.utc).replace(
        tzinfo=None, microsecond=0
    )


def stamp(text: str) -> datetime.datetime:
    return datetime.datetime.strptime(text[:19], FMT)


def text(t: datetime.datetime | None) -> str | None:
    return None if t is None else t.strftime(FMT)


# ---------------------------------------------------------------------------
# stretches of a file: closed, in seconds of its log clock
# ---------------------------------------------------------------------------

Stretches = list[tuple[datetime.datetime, datetime.datetime]]


def after(t: datetime.datetime) -> datetime.datetime:
    return t if t == HIGH else t + SECOND


def before(t: datetime.datetime) -> datetime.datetime:
    return t if t == LOW else t - SECOND


def joined(stretches: Stretches) -> Stretches:
    """*stretches* in order, those that overlap or touch made one."""
    out: Stretches = []
    for lo, hi in sorted(s for s in stretches if s[0] <= s[1]):
        if out and lo <= after(out[-1][1]):
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def common(a: Stretches, b: Stretches) -> Stretches:
    """The seconds in both."""
    return joined(
        [
            (max(x0, y0), min(x1, y1))
            for x0, x1 in a
            for y0, y1 in b
            if max(x0, y0) <= min(x1, y1)
        ]
    )


def minus(a: Stretches, b: Stretches) -> Stretches:
    """The seconds of *a* not in *b*."""
    out = joined(a)
    for y0, y1 in joined(b):
        rest: Stretches = []
        for x0, x1 in out:
            if y1 < x0 or x1 < y0:
                rest.append((x0, x1))
                continue
            if x0 < y0:
                rest.append((x0, before(y0)))
            if y1 < x1:
                rest.append((after(y1), x1))
        out = rest
    return out


def stretches_text(stretches: Stretches) -> list[list[str | None]]:
    return [
        [None if lo == LOW else text(lo), None if hi == HIGH else text(hi)]
        for lo, hi in stretches
    ]


def stretches_of(rows: list[list[str | None]]) -> Stretches:
    return [
        (LOW if lo is None else stamp(lo), HIGH if hi is None else stamp(hi))
        for lo, hi in rows
    ]


def last_stamp(records: list[dict]) -> datetime.datetime | None:
    """The stamp of the last record in the file's order that starts with one."""
    for r in sorted(records, key=lambda r: r["offset"], reverse=True):
        m = STAMPED.match(r["lines"][0]) if r.get("lines") else None
        if m:
            return stamp(m.group())
    return None


def read_before(last: datetime.datetime | None) -> Stretches:
    """What a grep cut after a record stamped *last* read: the file up to the second before, as the cut can fall
    inside that second (none when the answer held no stamped record)."""
    return [] if last is None else [(LOW, last - SECOND)]


def slack_read(
    windows: list[tuple[datetime.datetime, datetime.datetime]], read: Stretches
) -> Stretches:
    """The slack around *windows* not asked for any more: each side's :data:`CONTINUE_SLACK` that *read* already
    reaches into, less every window.  A page that reads into a side is that side's one page: past a window's end the
    rest goes unread, and before its start the next page begins at the start (rnd14's ask of a task's ID over 9 min
    read 59 MB of the abort's lines in the 2 min after its window on aipanda087, and went on, 2026-11-20)."""
    sides = [
        side
        for lo, hi in windows
        for side in (
            (lo - CONTINUE_SLACK, before(lo)),
            (after(hi), hi + CONTINUE_SLACK),
        )
        if common([side], read)
    ]
    return minus(joined(sides), joined(list(windows)))


#: a stamp's beginnings that a block of time shares: its size, whether a second starts one, the beginning's length
_BLOCKS = (
    (datetime.timedelta(days=1), lambda t: t.hour == t.minute == t.second == 0, 11),
    (datetime.timedelta(hours=1), lambda t: t.minute == t.second == 0, 14),
    (
        datetime.timedelta(minutes=10),
        lambda t: t.minute % 10 == 0 and t.second == 0,
        15,
    ),
    (datetime.timedelta(minutes=1), lambda t: t.second == 0, 17),
    (datetime.timedelta(seconds=10), lambda t: t.second % 10 == 0, 18),
    (SECOND, lambda t: True, 19),
)


def stamp_prefixes(lo: datetime.datetime, hi: datetime.datetime) -> list[str]:
    """The beginnings of a ``YYYY-MM-DD HH:MM:SS`` stamp one of which a stamp starts with just when it lies in
    *lo* .. *hi* (closed): the whole days, hours, ten minutes, minutes, ten seconds and seconds that fit, largest
    first."""
    out = []
    t = lo
    while t <= hi:
        for size, starts, width in _BLOCKS:
            if starts(t) and t + size - SECOND <= hi:
                out.append(t.strftime(FMT)[:width])
                t += size
                break
    return out


def rg_escaped(s: str) -> str:
    return "".join("\\" + c if c in RG_META else c for c in s)


def overlaps(prefix: str, s: str) -> list[str]:
    """The beginnings a line starting with *prefix* has where *s* starts inside *prefix*: *prefix* itself where *s*
    lies in it, else the part of *prefix* before *s* followed by *s* where *s* goes on from the rest of *prefix*."""
    out = []
    for k in range(len(prefix)):
        rest = prefix[k:]
        if rest.startswith(s):
            out.append(prefix)
        elif s.startswith(rest):
            out.append(prefix[:k] + s)
    return list(dict.fromkeys(out))


def continuation_pattern(wanted: dict[str, Stretches]) -> str:
    """A line that starts with a stamp inside one of a string's stretches and holds that string, for each string.

    The string may start inside the stamp's beginning as well as after it: a hand ask of every line by its stamps
    (``'2026-11-13 15:47:'``, rr25, 2026-12-01) holds its string at the line's head alone, and an arm that looked for
    it after the beginning only matched nothing, an empty answer taken as read."""
    arms = []
    for s, stretches in sorted(wanted.items()):
        prefixes = [p for lo, hi in stretches for p in stamp_prefixes(lo, hi)]
        starts = "|".join(rg_escaped(p) for p in prefixes)
        arms.append(f"(?:{starts}).*{rg_escaped(s)}")
        heads = list(dict.fromkeys(h for p in prefixes for h in overlaps(p, s)))
        if heads:
            arms.append("(?:" + "|".join(rg_escaped(h) for h in heads) + ")")
    return "^(?:" + "|".join(arms) + ")"


@dataclass
class Parts:
    """The API parts and clock a round calls; a test hands in stand-ins."""

    list_logs: Callable[..., Awaitable[dict]] = PC.list_logs
    grep_log: Callable[..., Awaitable[dict]] = PC.grep_log
    now: Callable[[], datetime.datetime] = utc_now
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep


async def responded(
    call: Callable[..., Awaitable[dict]], *args: Any, **kwargs: Any
) -> dict:
    """*call*'s response, or a refusal saying why when it had none to return.

    panda_client raises ``RuntimeError`` only when there is no response: the
    connection dropped, or what came back was no response object (2026-10-26:
    RemoteDisconnected on a grep's submit, 210 greps into a round, and the
    round wrote nothing).  Read as a refusal, the call's ask is deferred as a
    refused one is."""
    try:
        return await call(*args, **kwargs)
    except RuntimeError as exc:
        return {"success": False, "message": f"no response: {exc}"}


class NotSettled(Exception):
    """A file of the round could not be read within the wait: the round writes nothing."""


@dataclass
class Machine:
    """One machine as the lists say: its service, whether its list is known, and its files."""

    service: str
    status: str  # listed, list cut, list failed
    error: str | None
    truncated: bool
    entries: list[dict]  # {"name", "size", "mtime"}

    def holds(self, log: str) -> bool:
        return any(
            e["name"] == log or e["name"].startswith(log + "-") for e in self.entries
        )


@dataclass
class File:
    """A file of one log on one machine, and what it covers (start None: not known; end None: until read)."""

    machine: str
    log: str
    name: str
    kind: str  # rotated, compressing, current
    date: datetime.date | None
    mtime: datetime.datetime
    size: int
    start: datetime.datetime | None
    end: datetime.datetime | None
    margin: bool

    def meets(self, lo: datetime.datetime, hi: datetime.datetime) -> bool:
        return (self.start is None or self.start <= hi) and (
            self.end is None or lo <= self.end
        )


@dataclass
class WindowRead:
    """One grep of the current file over a window: the stamp and byte it began at (both None where the machine's
    processor read the whole file and said no window), the stamp of the record it stopped before (None: it read to
    the file's end), when it was asked, and whether it was cut at 1 GiB (*cut*) or went on from one that was
    (*then*)."""

    first: str | None
    offset: int | None
    end: str | None
    asked: datetime.datetime
    cut: bool = False
    then: bool = False
    whole: bool = False


@dataclass
class Job:
    """The greps of one file on one machine, for every ask reading it, and what they returned."""

    file: File
    strings: set[str]
    since: datetime.datetime  # the earliest window start of the asks reading it
    until: datetime.datetime = LOW  # the latest window end of the asks reading it
    status: str = ""
    error: str | None = None
    records: dict[int, dict] = field(default_factory=dict)  # by offset: head records
    fragments: dict[int, dict] = field(default_factory=dict)  # by offset: head false
    truncated: set[str] = field(
        default_factory=set
    )  # strings cut alone or filling a cut answer, or read in part by an earlier round
    read: dict[str, Stretches] = field(
        default_factory=dict
    )  # by string of truncated: what of the file was read for it
    windows: dict[str, list[tuple[datetime.datetime, datetime.datetime]]] = field(
        default_factory=dict
    )  # by string: the windows of the asks reading the file with it
    failed: dict[str, str] = field(
        default_factory=dict
    )  # strings whose grep failed: why
    reads: list[WindowRead] = field(default_factory=list)  # the current file's greps
    requests: list[dict] = field(default_factory=list)
    listed_at: datetime.datetime = LOW  # when the list its file is from was asked
    seen: tuple[int, datetime.datetime] | None = (
        None  # a rotated file's size and mtime as listed when it was read
    )


class Answers:
    """The round's directory of API answers, each kept as it came before it is read."""

    def __init__(self, root: Path, name: str) -> None:
        self.root, self.name = root, name
        self.count = 0

    def keep(self, kind: str, what: str, body: dict) -> str:
        self.count += 1
        rel = f"{self.name}/{self.count:04d}-{kind}-{re.sub(r'[^A-Za-z0-9._-]', '_', what)}.json"
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=1, default=str) + "\n")
        return rel


# ---------------------------------------------------------------------------
# asks and rounds
# ---------------------------------------------------------------------------


def key_of(ask: dict) -> str:
    return json.dumps(ask, sort_keys=True, separators=(",", ":"))


def read_asks(path: Path) -> list[dict]:
    """The asks file's lines, each ``{"ask", "step", "why"}``, the ask checked to be in its canonical form."""
    out = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        entry = json.loads(line)
        ask = entry["ask"]
        where = f"{path}:{n}"
        if set(ask) != ASK_KEYS:
            raise FieldTestError(
                f"{where}: an ask has the keys {sorted(ASK_KEYS)}, not {sorted(ask)}"
            )
        if ask["strings"] != sorted(set(ask["strings"])) or not ask["strings"]:
            raise FieldTestError(f"{where}: strings are not sorted, unique and some")
        window = ask["window"]
        if (
            len(window) != 2
            or any(len(w) != 19 for w in window)
            or stamp(window[0]) > stamp(window[1])
        ):
            raise FieldTestError(
                f"{where}: the window is not [from, to] in seconds, from <= to"
            )
        if ask["whole_records"] is not True:
            raise FieldTestError(f"{where}: whole_records must be true")
        out.append(entry)
    return out


def recorded_keys(directory: Path) -> tuple[int, set[str]]:
    """The last round in *directory* and the keys of every ask recorded there."""
    last, keys = 0, set()
    for path in sorted(directory.glob("records-r*.jsonl")):
        m = ROUND.match(path.name)
        if not m:
            continue
        last = max(last, int(m[1]))
        keys |= {
            key_of(json.loads(x)["ask"])
            for x in path.read_text().splitlines()
            if x.strip()
        }
    return last, keys


def latest_records(directory: Path) -> dict[str, tuple[int, dict]]:
    """By ask key, the round and the record the querier reads: the last, which replaces any before it."""
    out: dict[str, tuple[int, dict]] = {}
    for path in directory.glob("records-r*.jsonl"):
        m = ROUND.match(path.name)
        if not m:
            continue
        n = int(m[1])
        for x in path.read_text().splitlines():
            if x.strip():
                record = json.loads(x)
                key = key_of(record["ask"])
                if key not in out or out[key][0] < n:
                    out[key] = (n, record)
    return out


def cut_asks(directory: Path) -> list[dict]:
    """The asks whose latest record holds a cut file not searched over their window: one kind ``--again`` records
    (:func:`again_asks`)."""
    return [
        {"ask": record["ask"]}
        for _, (_, record) in sorted(latest_records(directory).items())
        if any(
            f.get("truncated") and not searched_over(f, record["ask"]["window"])
            for m in record["machines"].values()
            for f in m.get("files", [])
        )
    ]


def start_now_known(record: dict, kept: Kept) -> bool:
    """Whether *record* holds an answered file whose start was not known, its covers reaching the ask's window, that
    *kept* (:func:`kept_mtimes`) now gives a start: the mtime of its log's file of the day before on that machine."""
    lo = stamp(record["ask"]["window"][0])
    for machine, m in record["machines"].items():
        for f in m.get("files") or []:
            covers = f.get("covers")
            if f.get("status") != "answered" or not covers or covers[0] is not None:
                continue
            d = DATED.match(f.get("file") or "")
            if not d or not covers[1] or stamp(covers[1]) < lo:
                continue
            day = datetime.datetime.strptime(d["date"], "%Y%m%d").date()
            if day - datetime.timedelta(days=1) in kept.get((machine, d["log"]), {}):
                return True
    return False


def again_asks(directory: Path, kept: Kept) -> list[dict]:
    """What ``--again`` records: the asks of :func:`cut_asks`, and those whose latest record holds a file whose start
    a kept list now gives (:func:`start_now_known`)."""
    cut = {key_of(a["ask"]) for a in cut_asks(directory)}
    return [
        {"ask": record["ask"]}
        for key, (_, record) in sorted(latest_records(directory).items())
        if key in cut or start_now_known(record, kept)
    ]


def searched_over(f: dict, window: list[str]) -> bool:
    """Whether a cut file's ``searched`` holds every second of its ``covers`` in *window*.  The slack around it is
    read by one page a side at most (:func:`slack_read`), so what it leaves is not asked again.  A file whose covers
    are not known (a window holding no stamp) is not read better by asking again."""
    if "searched" not in f:
        return False
    if not f.get("covers"):
        return True
    lo, hi = (stamp(w) for w in window)
    wanted = common([(lo, hi)], stretches_of([f["covers"]]))
    return not minus(wanted, stretches_of(f["searched"]))


# ---------------------------------------------------------------------------
# lists
# ---------------------------------------------------------------------------


def stray_names(entries: list[dict], names: list[str]) -> list[str]:
    """The listed names that are no asked log's (an old processor lists every file)."""
    return [
        e["name"]
        for e in entries
        if not any(e["name"] == n or e["name"].startswith(n + "-") for n in names)
    ]


async def list_machines(
    parts: Parts, names: list[str], answers: Answers
) -> tuple[dict[str, Machine], dict[str, str], dict[str, str], datetime.datetime]:
    """Every machine of both services as their lists of *names* say; the services whose list failed, and why; the
    kept answers by service; and when the lists were asked."""
    asked_at = parts.now()

    async def one(service: str, chunk: list[str]) -> tuple[str, list[str], dict]:
        return (
            service,
            chunk,
            await responded(parts.list_logs, service=service, log_names=chunk),
        )

    chunks = [
        names[i : i + PC.LIST_MAX_NAMES]
        for i in range(0, len(names), PC.LIST_MAX_NAMES)
    ]
    got = await asyncio.gather(*(one(s, c) for s in PC.LOG_SERVICES for c in chunks))
    machines: dict[str, Machine] = {}
    failed: dict[str, str] = {}
    kept: dict[str, str] = {}
    for service, chunk, response in got:
        kept[service] = answers.keep(
            "list",
            service,
            {"asked_at": text(asked_at), "log_names": chunk, "response": response},
        )
        if not response.get("success"):
            failed[service] = response.get("message") or "the list was refused"
            continue
        for name, a in PC.per_machine(response, True).items():
            entries = (a.get("result") or []) if a.get("status") == "done" else []
            stray = stray_names(entries, chunk)
            if a.get("status") != "done":
                status, error = "list failed", a.get("error") or a.get("status")
            elif a.get("truncated"):
                status, error = "list cut", "truncated at 1 MB"
            elif stray:
                status, error = "list cut", f"log_names not honoured: {stray[0]} listed"
            else:
                status, error = "listed", None
            m = machines.setdefault(name, Machine(service, "listed", None, False, []))
            m.entries.extend(entries)
            m.truncated = m.truncated or bool(a.get("truncated"))
            if status != "listed" and m.status != "list failed":
                m.status, m.error = status, error
    return machines, failed, kept, asked_at


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------


def rotations(entries: list[dict]) -> dict[datetime.date, datetime.datetime]:
    """When the machine rotated on each date: the latest mtime of the files it rotated that day."""
    out: dict[datetime.date, datetime.datetime] = {}
    for e in entries:
        m = DATED.match(e["name"])
        if m:
            day = datetime.datetime.strptime(m["date"], "%Y%m%d").date()
            out[day] = max(out.get(day, datetime.datetime.min), stamp(e["mtime"]))
    return out


Kept = dict[tuple[str, str], dict[datetime.date, datetime.datetime]]


def kept_lists(*directories: Path) -> list[Path]:
    """The list answers earlier rounds kept in *directories*: a case's ``answers-r<n>-<time>``, a shared
    directory's ``answers-<time>``."""
    return sorted({p for d in directories for p in d.glob("answers-*/*-list-*.json")})


def kept_mtimes(paths: list[Path], logs: set[str]) -> Kept:
    """By (machine, log) of *logs*, each rotated file's mtime by its date, as the kept lists in *paths* show it; where
    two lists differ, the later mtime (a start no earlier than either)."""
    out: Kept = {}
    for path in paths:
        response = json.loads(path.read_text()).get("response") or {}
        if not response.get("success"):
            continue
        for machine, a in PC.per_machine(response, True).items():
            if a.get("status") != "done" or a.get("truncated"):
                continue
            for e in a.get("result") or []:
                d = DATED.match(e["name"])
                if not d or d["log"] not in logs:
                    continue
                day = datetime.datetime.strptime(d["date"], "%Y%m%d").date()
                days = out.setdefault((machine, d["log"]), {})
                days[day] = max(days.get(day, datetime.datetime.min), stamp(e["mtime"]))
    return out


def chain(
    machine: str,
    log: str,
    m: Machine,
    earlier: dict[datetime.date, datetime.datetime] | None = None,
) -> tuple[list[File], list[str]]:
    """The files of *log* on the machine, oldest first, with what each covers; and what was set aside, and why."""
    rot = rotations(m.entries)
    days: dict[datetime.date, dict[str, dict]] = {}
    current = None
    notes = []
    for e in m.entries:
        if e["name"] == log:
            current = e
            continue
        d = DATED.match(e["name"])
        if not d or d["log"] != log:
            if e["name"].startswith(log + "-"):
                notes.append(
                    f"{machine}: {e['name']} is no rotated file of {log}: not read"
                )
            continue
        day = datetime.datetime.strptime(d["date"], "%Y%m%d").date()
        days.setdefault(day, {})["gz" if d["gz"] else "plain"] = e
    dated = []
    for day, kinds in days.items():
        plain = kinds.get("plain")
        e = plain or kinds["gz"]  # one of the two is there
        name = f"{log}-{day:%Y%m%d}.gz"
        kind = "compressing" if plain else "rotated"
        dated.append(
            File(
                machine,
                log,
                name,
                kind,
                day,
                stamp(e["mtime"]),
                int(e["size"]),
                None,
                None,
                True,
            )
        )
    dated.sort(key=lambda f: f.mtime)
    dates = [f.date for f in dated if f.date is not None]  # every one of them is dated
    if dates != sorted(dates):
        notes.append(
            f"{machine}: the rotated files of {log} are not in their dates' order by mtime; read by mtime"
        )
    before = None
    if dated and earlier and dated[0].date == min(dates):
        # the oldest listed file starts at the day before's file's own mtime, as a kept list showed it
        prev = earlier.get(dates[0] - datetime.timedelta(days=1))
        if prev is not None and prev < dated[0].mtime:
            before = prev
    for f in dated:
        assert f.date is not None
        f.start = before
        f.end = max(rot.get(f.date, f.mtime), f.mtime) + MARGIN
        before = max(rot.get(f.date, f.mtime), f.mtime)
    files = list(dated)
    if current is not None:
        files.append(
            File(
                machine,
                log,
                log,
                "current",
                None,
                stamp(current["mtime"]),
                int(current["size"]),
                before,
                None,
                False,
            )
        )
    return files, notes


def current_window(job: Job) -> tuple[datetime.datetime, datetime.datetime]:
    """The window the current file is read over for its asks: their earliest start to past their latest end (the
    API's *until* is exclusive), each widened by :data:`CONTINUE_SLACK`."""
    return job.since - CONTINUE_SLACK, job.until + CONTINUE_SLACK + SECOND


# ---------------------------------------------------------------------------
# greps
# ---------------------------------------------------------------------------


@dataclass
class Earlier:
    """Answers kept by earlier rounds for rotated files, by (machine, file): each leaf's strings and records."""

    leaves: dict[tuple[str, str], list[dict]] = field(default_factory=dict)

    @classmethod
    def read(cls, *directories: Path) -> Earlier:
        """The leaves kept in each case directory's rounds, and in the shared answers a round of several cases kept."""
        out = cls()
        kept: list[Path] = []
        for directory in directories:
            for round_dir in sorted(directory.glob("answers-r*")):
                if (round_dir / "leaves.jsonl").exists():
                    kept.append(round_dir)
                if (pointer := round_dir / SHARED).exists():
                    kept.append(Path(json.loads(pointer.read_text())["answers"]))
        for path in dict.fromkeys(d / "leaves.jsonl" for d in kept):
            if not path.exists():
                continue
            for line in path.read_text().splitlines():
                if line.strip():
                    leaf = json.loads(line)
                    out.leaves.setdefault((leaf["machine"], leaf["file"]), []).append(
                        leaf
                    )
        return out

    def cover(
        self, machine: str, file: str, strings: set[str]
    ) -> tuple[list[dict], set[str], dict[str, Stretches]]:
        """The leaves that held one of *strings*, the strings none of them held, and, by string some held only in
        part, what of the file they read for it."""
        found: list[dict] = []
        whole: set[str] = set()
        part: dict[str, Stretches] = {}
        for leaf in self.leaves.get((machine, file), []):
            mine = strings & set(leaf["strings"])
            if not mine:
                continue
            found.append(leaf)
            read = leaf_read(leaf)
            if read is None:
                whole |= mine
            else:
                for s in mine:
                    part.setdefault(s, []).extend(read.get(s, []))
        part = {s: joined(v) for s, v in part.items() if s not in whole}
        return found, strings - whole - part.keys(), part


def leaf_read(leaf: dict) -> dict[str, Stretches] | None:
    """What of its file a kept leaf read for each of its strings, None where it read them whole.  A cut leaf kept
    before leaves said so read from the file's start to the second before its last record's."""
    if "read" in leaf:
        return {s: stretches_of(rows) for s, rows in leaf["read"].items()}
    if not leaf["truncated"]:
        return None
    return {s: read_before(last_stamp(leaf["records"])) for s in leaf["strings"]}


class Grepper:
    """Runs the round's jobs: a grep per machine and file, asked again without the strings filling it when cut,
    waited for when being compressed."""

    def __init__(
        self,
        parts: Parts,
        answers: Answers,
        earlier: Earlier,
        deadline: datetime.datetime,
    ) -> None:
        self.parts, self.answers, self.earlier = parts, answers, earlier
        self.deadline = deadline
        self.leaves: list[dict] = []

    async def run(self, job: Job) -> None:
        f = job.file
        if f.kind == "rotated":
            job.seen = (f.size, f.mtime)
        if f.kind == "compressing" and not await self.compressed(job):
            return
        reused: list[dict] = []
        asking = job.strings
        if f.kind != "current":
            reused, asking, part = self.earlier.cover(f.machine, f.name, job.strings)
            for leaf in reused:
                self.take(job, leaf["records"], leaf["fragments"])
                job.requests.append(
                    {"machine": f.machine, "file": f.name, "reused": leaf["answer"]}
                )
            for s, read in part.items():
                job.truncated.add(s)
                job.read[s] = read
        while asking:
            job.status = ""
            job.failed.clear()
            outcome = await self.grep(job, sorted(asking))
            if outcome != "compressing":
                break
            if not await self.compressed(job):
                return
        if reused:  # the earlier answers hold the other strings; a failed string fails its own asks alone
            job.status = "answered"
        elif (
            job.failed and job.status != "answered"
        ):  # every grep failed: the file is failed
            job.status, job.error = "failed", next(iter(job.failed.values()))
        if f.kind == "rotated" and job.status == "answered":
            await self.continue_cut(job)

    async def continue_cut(self, job: Job) -> None:
        """Ask again, by pattern, for what of their asks' windows the cut strings were not read for."""
        f = job.file
        span = [(f.start or LOW, f.end or HIGH)]
        wanted = {}
        for s in sorted(job.truncated - job.failed.keys()):
            windows = job.windows.get(s, [])
            around = joined(
                [(lo - CONTINUE_SLACK, hi + CONTINUE_SLACK) for lo, hi in windows]
            )
            read = job.read.get(s, [])
            rest = minus(minus(common(around, span), read), slack_read(windows, read))
            if rest:
                wanted[s] = rest
        strings = sorted(wanted)
        for i in range(0, len(strings), CONTINUE_MAX_STRINGS):
            group = {s: wanted[s] for s in strings[i : i + CONTINUE_MAX_STRINGS]}
            if self.capped(job, group):
                break
            await self.page(job, group)

    @staticmethod
    def capped(job: Job, wanted: dict[str, Stretches]) -> bool:
        """Whether the file's pattern pages reached :data:`CONTINUE_MAX_PAGES`: *wanted* is then not asked, and goes
        unread (not ``searched``), said on the output."""
        pages = sum(1 for r in job.requests if r.get("pattern"))
        if pages < CONTINUE_MAX_PAGES:
            return False
        f = job.file
        for s, v in sorted(wanted.items()):
            print(
                f"page cap: {f.machine} {f.name}: {pages} pages; not read for {s!r}: "
                f"{stretches_text(v)}"
            )
        return True

    async def page(
        self, job: Job, wanted: dict[str, Stretches], retries: int = TIMEOUT_RETRIES
    ) -> None:
        """One pattern grep for *wanted*; cut, the next from its last record's second on, while it gets further,
        and one that gets no further goes on without the string most of its records hold.  The slack a page reached
        into is not asked on (:func:`slack_read`), nor anything past :data:`CONTINUE_MAX_PAGES`.  A grep that fails
        fails its strings, as a grep of the strings does."""
        f = job.file
        pattern = continuation_pattern(wanted)
        asked = self.parts.now()
        response = await responded(
            self.parts.grep_log, f.name, pattern=pattern, machine=f.machine
        )
        answered = self.parts.now()
        kept = self.answers.keep(
            "continue",
            f"{f.machine}-{f.name}",
            {
                "asked_at": text(asked),
                "wanted": {s: stretches_text(v) for s, v in wanted.items()},
                "pattern": pattern,
                "response": response,
            },
        )
        request = {
            "machine": f.machine,
            "file": f.name,
            "strings": len(wanted),
            "pattern": True,
            "submitted_at": text(asked),
            "answered_at": text(answered),
            "answer": kept,
        }
        job.requests.append(request)
        if not response.get("success"):
            request["status"] = "refused"
            why = response.get("message") or "the grep was refused"
            job.failed.update(dict.fromkeys(wanted, why))
            return
        got = PC.per_machine(response, True).get(f.machine) or {"status": "no result"}
        request["status"], request["error"] = got.get("status"), got.get("error")
        if got.get("status") != "done":
            if got.get("error") == TIMED_OUT and retries:
                return await self.page(job, wanted, retries - 1)
            job.failed.update(
                dict.fromkeys(wanted, str(got.get("error") or got.get("status")))
            )
            return
        records = (got.get("result") or {}).get("records") or []
        heads = [r for r in records if r.get("head")]
        fragments = [r for r in records if not r.get("head")]
        self.take(job, heads, fragments)
        cut = bool(got.get("truncated"))
        read = (
            {s: common(v, read_before(last_stamp(heads))) for s, v in wanted.items()}
            if cut
            else wanted
        )
        for s, v in read.items():
            job.read[s] = joined(job.read.get(s, []) + v)
        self.leaves.append(
            {
                "machine": f.machine,
                "file": f.name,
                "strings": sorted(wanted),
                "pattern": pattern,
                "truncated": cut,
                "answer": kept,
                "records": heads,
                "fragments": fragments,
                "read": {s: stretches_text(v) for s, v in read.items()},
            }
        )
        if cut:
            rest = {s: r for s, v in wanted.items() if (r := minus(v, job.read[s]))}
            if rest == wanted:
                # one second holds more than a page: the string filling it stays there, and the others go on
                held = {
                    s: n
                    for s in wanted
                    if (n := sum(1 for r in heads if holds_any(r, {s})))
                }
                if held:
                    del rest[min(held, key=lambda s: (-held[s], s))]
            rest = {
                s: r
                for s, v in rest.items()
                if (r := minus(v, slack_read(job.windows.get(s, []), job.read[s])))
            }
            if rest and rest != wanted and not self.capped(job, rest):
                await self.page(job, rest)

    async def compressed(self, job: Job) -> bool:
        """Wait for the file's day to be compressed; False when it is now unreadable (the job is settled)."""
        f = job.file
        assert f.date is not None  # a compressing file is a dated one
        give_up = datetime.datetime.combine(
            f.date, datetime.time()
        ) + datetime.timedelta(days=2)
        while True:
            now = self.parts.now()
            if now >= give_up:
                job.status, job.error = (
                    "unreadable",
                    f"being compressed past {give_up - datetime.timedelta(seconds=1):%Y-%m-%d %H:%M:%S}",
                )
                return False
            if now >= self.deadline:
                raise NotSettled(
                    f"{f.machine} {f.name}: still being compressed at {text(now)}"
                )
            if f.kind == "compressing":
                await self.parts.sleep(COMPRESS_POLL.total_seconds())
                response = await responded(
                    self.parts.list_logs, machine=f.machine, log_names=[f.log]
                )
                kept = self.answers.keep(
                    "relist", f"{f.machine}-{f.log}", {"response": response}
                )
                got = PC.per_machine(response, True).get(f.machine) or {}
                listed = (
                    {e["name"]: e for e in (got.get("result") or [])}
                    if got.get("status") == "done"
                    else {}
                )
                plain = f.name[: -len(".gz")]
                job.requests.append(
                    {
                        "machine": f.machine,
                        "file": f.log,
                        "list": kept,
                        "plain_listed": plain in listed,
                    }
                )
                if (
                    got.get("status") == "done"
                    and plain not in listed
                    and f.name in listed
                ):
                    f.kind = "rotated"
                    e = listed[f.name]
                    job.seen = (int(e["size"]), stamp(e["mtime"]))
                    return True
            else:
                f.kind = "compressing"

    async def grep(self, job: Job, strings: list[str]) -> str:
        """Grep *strings* in the job's file; while an answer of several is cut, ask again without the strings that
        filled it (:func:`filled_by`), in halves where none did.  'compressing' when refused for it;
        'failed' when a grep failed, once every other grep was asked (:attr:`Job.failed` holds its strings)."""
        f = job.file
        window = current_window(job) if f.kind == "current" else None
        outcomes = []
        for i in range(0, len(strings), PC.GREP_MAX_STRINGS):
            chunk = strings[i : i + PC.GREP_MAX_STRINGS]
            outcome = await self.leaf(job, chunk, window)
            if outcome == "compressing":
                return outcome
            outcomes.append(outcome)
        return "failed" if "failed" in outcomes else "answered"

    async def leaf(
        self,
        job: Job,
        strings: list[str],
        window: tuple[datetime.datetime, datetime.datetime] | None,
        retries: int = TIMEOUT_RETRIES,
        then: bool = False,
    ) -> str:
        """One grep of *strings*, over *window* in the current file; *then*: it goes on from a read cut at 1 GiB."""
        f = job.file
        asked = self.parts.now()
        bounds = {"since": text(window[0]), "until": text(window[1])} if window else {}
        response = await responded(
            self.parts.grep_log, f.name, strings, machine=f.machine, **bounds
        )
        answered = self.parts.now()
        kept = self.answers.keep(
            "grep",
            f"{f.machine}-{f.name}",
            {
                "asked_at": text(asked),
                "strings": strings,
                **bounds,
                "response": response,
            },
        )
        request = {
            "machine": f.machine,
            "file": f.name,
            "strings": len(strings),
            **bounds,
            "submitted_at": text(asked),
            "answered_at": text(answered),
            "answer": kept,
        }
        job.requests.append(request)
        if not response.get("success"):
            request["status"] = "refused"
            why = response.get("message") or "the grep was refused"
            job.failed.update(dict.fromkeys(strings, why))
            return "failed"
        got = PC.per_machine(response, True).get(f.machine) or {"status": "no result"}
        request["status"], request["error"] = got.get("status"), got.get("error")
        if got.get("status") == "failed" and (got.get("error") or "").rstrip().endswith(
            BEING_COMPRESSED
        ):
            return "compressing"
        if got.get("status") != "done":
            if got.get("error") == TIMED_OUT and retries:
                # the matcher left what it read in the page cache: asked again, it reads that from memory and
                # goes on from where the disk stopped it
                return await self.leaf(job, strings, window, retries - 1, then)
            job.failed.update(
                dict.fromkeys(strings, str(got.get("error") or got.get("status")))
            )
            return "failed"
        result = got.get("result") or {}
        records = result.get("records") or []
        rest: list[str] = []
        searched = result.get("window") if window else None
        if got.get("truncated") and len(strings) > 1:
            began = (searched or {}).get("first_stamp")
            ended = (searched or {}).get("end_stamp")
            filled = filled_by(
                records,
                strings,
                stamp(began) if began else f.start,
                stamp(ended) if ended else f.end or asked,
            )
            if not filled:
                half = len(strings) // 2
                halves = []
                for part in (strings[:half], strings[half:]):
                    outcome = await self.leaf(job, part, window, then=then)
                    if outcome == "compressing":
                        return outcome
                    halves.append(outcome)
                return "failed" if "failed" in halves else "answered"
            # the answer is the cut answer of the strings that filled it; the others are asked again without them
            rest = [s for s in strings if s not in filled]
            strings = filled
            records = [r for r in records if holds_any(r, set(filled))]
        outcomes: list[str] = []
        heads = [r for r in records if r.get("head")]
        fragments = [r for r in records if not r.get("head")]
        self.take(job, heads, fragments)
        cut = bool(got.get("truncated"))
        if cut:
            job.truncated.update(strings)
            for s in strings:
                job.read[s] = joined(
                    job.read.get(s, []) + read_before(last_stamp(heads))
                )
        if f.kind == "current":
            w = searched or {}
            # cut short of the window's end: read on from the record it stopped before, the same strings but those
            # cut at 1 MB (a cut string of the current file is read once it has rotated)
            go_on = bool(
                window
                and w.get("cut")
                and w.get("end_stamp")
                and stamp(w["end_stamp"]) < window[1]
            )
            job.reads.append(
                WindowRead(
                    w.get("first_stamp"),
                    w.get("offset"),
                    w.get("end_stamp"),
                    asked,
                    cut=go_on,
                    then=then,
                    whole=searched is None,
                )
            )
            more = [s for s in strings if s not in job.truncated]
            if go_on and window and more:
                outcomes.append(
                    await self.leaf(
                        job, more, (stamp(w["end_stamp"]), window[1]), then=True
                    )
                )
        else:
            self.leaves.append(
                {
                    "machine": f.machine,
                    "file": f.name,
                    "strings": strings,
                    **(
                        {"read": {s: stretches_text(job.read[s]) for s in strings}}
                        if cut
                        else {}
                    ),
                    "truncated": cut,
                    "answer": kept,
                    "records": heads,
                    "fragments": fragments,
                }
            )
        job.status = "answered"
        if rest:
            outcomes.append(await self.leaf(job, rest, window, then=then))
        return "failed" if "failed" in outcomes else "answered"

    def take(self, job: Job, heads: list[dict], fragments: list[dict]) -> None:
        for r in heads:
            job.records.setdefault(r["offset"], r)
        for r in fragments:
            job.fragments.setdefault(r["offset"], r)


def window_covers(
    job: Job, listed_at: datetime.datetime
) -> tuple[list[str | None] | None, str, str | None]:
    """What the current file's reads covered, from what and to what: each chain's -- a read and those that went on
    from it where it was cut at 1 GiB -- narrowed to what all of them read.

    A read that began at the file's first byte with a line older than the list is the file listed, whole: it covers
    from the rotation before it, as does a read with no window, which the machine's processor made of the whole
    file.  Reads that all began at the first byte and found no stamped line read a file that holds no record: it
    covers from the earlier of the rotation before it, when it was made, and its mtime, after which nothing was
    written to it (an empty file a machine's processes never log to, such as JediDBProxy's on a server machine,
    whose rotation may be unknown or later than its mtime; from its mtime, one made a second after its rotation
    left the rotation's second to the margin of the file before it, which the querier does not settle,
    2026-11-15).  Otherwise it covers from its first stamp; one with no stamp covers nothing.  A chain covers to the
    record its last read stopped before (``end_stamp``: the file goes on past it), or to when that read was asked
    where it read to the file's end (``asked``: nothing more is there yet); at a tie the first, which the querier's
    door widens past (its EDGE: a run near the end may go on, 2026-11-02)."""
    reads = job.reads
    if reads and all(r.offset == 0 and not r.first and not r.whole for r in reads):
        made, mtime = job.file.start, job.file.mtime
        return (
            [
                text(mtime if made is None or made > mtime else made),
                text(min(r.asked for r in reads)),
            ],
            "unstamped",
            "asked",
        )
    starts: list[datetime.datetime | None] = []
    whole_all = True
    for r in reads:
        if r.then:
            continue
        if r.whole:
            starts.append(job.file.start)
            continue
        if not r.first:
            return None, "first_stamp", None
        t = stamp(r.first)
        whole = r.offset == 0 and t < listed_at
        whole_all = whole_all and whole
        starts.append(
            (job.file.start if job.file.start is not None else t) if whole else t
        )
    ends = [
        (stamp(r.end), "end_stamp") if r.end else (r.asked, "asked")
        for r in reads
        if not r.cut
    ]
    if not starts or not ends:
        return None, "first_stamp", None
    known = [t for t in starts if t is not None]
    end, covers_to = min(ends, key=lambda e: (e[0], e[1] != "end_stamp"))
    return (
        [text(max(known)) if known else None, text(end)],
        "rotation" if whole_all else "first_stamp",
        covers_to,
    )


async def run_jobs(grepper: Grepper, jobs: list[Job]) -> None:
    await asyncio.gather(*(grepper.run(j) for j in jobs))


def dates_of(entries: list[dict], log: str) -> set[str]:
    """The dates of *log*'s rotated files in a list, compressed or not."""
    return {
        d["date"] for e in entries if (d := DATED.match(e["name"])) and d["log"] == log
    }


def moved(job: Job, before: Machine, after: Machine | None) -> str | None:
    """Why the file a job read may not be the one the list after its greps names, or None when it is.

    A rotated file listed with the size and mtime it was read with, and not being compressed, is the file read: a
    rotated ``.gz`` does not change once written.  The current file is the one read while no rotated file of its log
    is listed that *before*, the list it was read from, lacks, and it has not shrunk: it grows as it is written, so
    its size says no more."""
    f = job.file
    if after is None or after.status != "listed":
        return f"the list after: {f'{after.status}: {after.error}' if after else 'not listed'}"
    listed = {e["name"]: e for e in after.entries}
    if f.kind == "current":
        if new := dates_of(after.entries, f.log) - dates_of(before.entries, f.log):
            return f"{f.log} rotated after it was listed ({', '.join(sorted(new))})"
        e = listed.get(f.log)
        if e is None or int(e["size"]) < f.size:
            return f"{f.log} {'is gone' if e is None else 'shrank'} after it was listed"
        return None
    if f.name[: -len(".gz")] in listed:
        return f"{f.name} is being compressed"
    e = listed.get(f.name)
    if e is None:
        return f"{f.name} is no longer listed"
    if job.seen != (int(e["size"]), stamp(e["mtime"])):
        size, mtime = job.seen or (None, None)
        return f"{f.name} was listed as {size} bytes at {text(mtime)}, now as {e['size']} bytes at {e['mtime']}"
    return None


# ---------------------------------------------------------------------------
# the round
# ---------------------------------------------------------------------------


def place(
    asks: list[dict],
    plans: list[dict[str, dict]],
    machines: dict[str, Machine],
    listed_at: datetime.datetime,
    sources: dict[tuple[str, str], tuple[Machine, datetime.datetime]],
    chains: dict[tuple[str, str], list[File]],
    jobs: dict[tuple[str, str], Job],
    ignored: list[str],
    kept: Kept | None = None,
) -> list[Job]:
    """Give each listed machine of each ask's plan the files that meet its window, and each file a job: the jobs
    made now.  A log's files are from its list in *sources*, by default the round's (*machines*, *listed_at*); the
    oldest one's start from the mtimes earlier rounds' lists showed (*kept*, :func:`kept_mtimes`)."""
    made: dict[tuple[str, str], Job] = {}
    for entry, plan in zip(asks, plans, strict=True):
        ask = entry["ask"]
        lo, hi = (stamp(w) for w in ask["window"])
        for name, p in plan.items():
            if p["status"] != "listed":
                continue
            at = (name, ask["name"])
            m, at_time = sources.setdefault(at, (machines[name], listed_at))
            if at not in chains:
                chains[at], notes = chain(name, ask["name"], m, (kept or {}).get(at))
                ignored.extend(notes)
            p["files"] = [f for f in chains[at] if f.meets(lo, hi)]
            for f in p["files"]:
                key = (name, f.name)
                if key not in jobs:
                    jobs[key] = made[key] = Job(
                        f, set(), lo, until=hi, listed_at=at_time
                    )
                job = made.get(key)
                if job is None:  # read already, from a list that has not changed
                    continue
                job.strings.update(ask["strings"])
                job.since = min(job.since, lo)
                job.until = max(job.until, hi)
                for s in ask["strings"]:
                    job.windows.setdefault(s, []).append((lo, hi))
    return list(made.values())


def holds_any(record: dict, strings: set[str]) -> bool:
    return any(s in line for line in record.get("lines", []) for s in strings)


def filled_by(
    records: list[dict],
    strings: list[str],
    lo: datetime.datetime | None,
    hi: datetime.datetime,
) -> list[str]:
    """The strings of a cut answer that alone would be cut as well: each whose records hold at least as large a
    part of the answer as the part of the file the answer read -- from *lo* to its last record's stamp, of *lo* to
    *hi*.  None where there is no time to measure that part by (no stamped record, a file whose start is not
    known)."""
    last = last_stamp(records)
    if last is None or lo is None or hi <= lo:
        return []
    part = (last - lo) / (hi - lo)
    sizes = [len(json.dumps(r)) for r in records]
    whole = sum(sizes)
    held = {
        s: sum(n for r, n in zip(records, sizes, strict=True) if holds_any(r, {s}))
        for s in strings
    }
    return [s for s in strings if held[s] and held[s] >= part * whole]


def file_entry(
    job: Job | None, f: File, strings: set[str], listed_at: datetime.datetime
) -> dict:
    """One file of a record: what it covers and, read, the records of the ask's strings.

    The current file not read covers from its rotation to when it was listed: not searched, so said.  ``covers_to``
    says what its end is: a rotated file's rotation (with its margin), the record a read of the current file stopped
    before (the file goes on past it), when it was asked (it read to the file's end), or the list."""
    covers_from = "mtime"
    covers_to: str | None = "rotation"
    covers: list[str | None] | None
    if f.kind != "current":
        covers = [text(f.start), text(f.end)]
    elif job and job.status == "answered":
        covers, covers_from, covers_to = window_covers(job, listed_at)
    else:
        covers, covers_from, covers_to = (
            [text(f.start), text(listed_at)],
            "list",
            "list",
        )
    # a grep that failed is the ask's when it held one of the ask's strings; the file's other greps answer the rest
    failed = sorted({job.failed[s] for s in strings & job.failed.keys()}) if job else []
    entry: dict[str, Any] = {
        "file": f.name,
        "covers": covers,
        "covers_from": covers_from,
        "covers_to": covers_to,
        # the window the current file was asked over (the API's since and until)
        "since_until": [text(t) for t in current_window(job)]
        if job and f.kind == "current"
        else None,
        "status": "failed"
        if failed
        else job.status
        if job and job.status
        else "failed",
        "error": "; ".join(failed) if failed else job.error if job else "not read",
        "truncated": bool(job and strings & job.truncated),
        "records": [r for _, r in sorted(job.records.items()) if holds_any(r, strings)]
        if job
        else [],
        "fragments": sum(1 for r in job.fragments.values() if holds_any(r, strings))
        if job
        else 0,
    }
    if f.margin:
        entry["margin_s"] = int(MARGIN.total_seconds())
    if job and (cut := strings & job.truncated):
        span: Stretches = []
        if covers is not None:
            span = [
                (
                    stamp(covers[0]) if covers[0] else LOW,
                    stamp(covers[1]) if covers[1] else HIGH,
                )
            ]
        read = {s: common(span, job.read.get(s, [])) for s in sorted(cut)}
        searched = span
        for s in sorted(cut):
            searched = common(searched, read[s])
        entry["searched"] = stretches_text(searched)
        entry["read"] = {s: stretches_text(r) for s, r in read.items()}
    if (
        entry["status"] == "answered"
        and f.kind == "current"
        and entry["covers"] is None
    ):
        entry["error"] = entry["error"] or "the window held no stamp"
    return entry


async def record_round(
    asks: list[dict], directory: Path, parts: Parts, max_wait: datetime.timedelta
) -> tuple[Path | None, list[dict], list[dict]]:
    """Answer *asks* and write them as the next round in *directory*: the file written (None where every ask was
    deferred), its records, and the asks deferred with why."""
    (out,) = await record_rounds([(asks, directory)], parts, max_wait)
    return out


async def record_rounds(
    cases: list[tuple[list[dict], Path]],
    parts: Parts,
    max_wait: datetime.timedelta,
    shared: Path | None = None,
    again: bool = False,
) -> list[tuple[Path | None, list[dict], list[dict]]]:
    """Answer the asks of several cases in one round, each written as the next round in its own directory.

    One list of the logs and one grep per machine and file serve every case's
    asks, and each record keeps its own ask's strings, as the asks of one case
    share them.  The API answers are kept once, under *shared*, and each case's
    round directory says where (:data:`SHARED`); with one case and no *shared*
    they sit in its own round directory.  With *again* every ask is one already
    recorded, and its record says the round it ``replaces``.  By case, as
    :func:`record_round` returns them."""
    if shared is None and len(cases) != 1:
        raise FieldTestError(
            "a round of several cases keeps its answers in a shared directory"
        )
    rounds, replaced = [], []
    for case_asks, directory in cases:
        last, keys = recorded_keys(directory)
        if again:
            latest = latest_records(directory)
            missing = [a["ask"] for a in case_asks if key_of(a["ask"]) not in latest]
            if missing:
                raise FieldTestError(
                    f"{len(missing)} ask(s) to record again not recorded in {directory}, e.g. {key_of(missing[0])}"
                )
            replaced.append(
                {key_of(a["ask"]): latest[key_of(a["ask"])][0] for a in case_asks}
            )
        else:
            recorded = [a["ask"] for a in case_asks if key_of(a["ask"]) in keys]
            if recorded:
                raise FieldTestError(
                    f"{len(recorded)} ask(s) already recorded in {directory}, e.g. {key_of(recorded[0])}"
                )
            replaced.append({})
        rounds.append(last + 1)
    started = parts.now()
    if shared is None:
        answers = Answers(cases[0][1], f"answers-r{rounds[0]}-{started:%Y%m%dT%H%M%S}")
    else:
        answers = Answers(shared, f"answers-{started:%Y%m%dT%H%M%S}")
    asks = [a for case_asks, _ in cases for a in case_asks]
    round_of = [
        n for (case_asks, _), n in zip(cases, rounds, strict=True) for _ in case_asks
    ]
    replaces_of = [
        rep.get(key_of(a["ask"]))
        for (case_asks, _), rep in zip(cases, replaced, strict=True)
        for a in case_asks
    ]
    names = sorted({a["ask"]["name"] for a in asks})
    machines, failed, kept, listed_at = await list_machines(parts, names, answers)

    # each ask's machines
    plans: list[dict[str, dict]] = []
    for entry in asks:
        ask = entry["ask"]
        plan: dict[str, dict] = {}
        if ask["machine"] is not None:
            m = machines.get(ask["machine"])
            if m is None:
                why = "; ".join(
                    f"the {s} list failed: {e}" for s, e in sorted(failed.items())
                )
                plan[ask["machine"]] = {
                    "status": "list failed" if failed else "not listed",
                    "error": why or None,
                    "service": None,
                }
            elif m.status != "listed":
                plan[ask["machine"]] = {
                    "status": m.status,
                    "error": m.error,
                    "service": m.service,
                }
            elif not m.holds(ask["name"]):
                plan[ask["machine"]] = {
                    "status": "no such log",
                    "error": None,
                    "service": m.service,
                }
            else:
                plan[ask["machine"]] = {
                    "status": "listed",
                    "error": None,
                    "service": m.service,
                }
        else:
            for name, m in sorted(machines.items()):
                if m.status != "listed":
                    plan[name] = {
                        "status": m.status,
                        "error": m.error,
                        "service": m.service,
                    }
                elif m.holds(ask["name"]):
                    plan[name] = {
                        "status": "listed",
                        "error": None,
                        "service": m.service,
                    }
            for service, err in sorted(failed.items()):
                plan[f"every {service} machine"] = {
                    "status": "list failed",
                    "error": err,
                    "service": service,
                }
        plans.append(plan)

    # the files of each that meet its window, read, and listed again after: a log whose files changed meanwhile is
    # read again from the list after
    sources: dict[tuple[str, str], tuple[Machine, datetime.datetime]] = {}
    chains: dict[tuple[str, str], list[File]] = {}
    jobs: dict[tuple[str, str], Job] = {}
    ignored: list[str] = []
    after_lists: list[dict] = []
    earlier = Earlier.read(*(directory for _, directory in cases))
    starts = kept_mtimes(
        kept_lists(
            *(directory for _, directory in cases), *([shared] if shared else [])
        ),
        set(names),
    )
    grepper = Grepper(parts, answers, earlier, started + max_wait)
    for tries in range(RELIST_TRIES + 1):
        fresh = place(
            asks, plans, machines, listed_at, sources, chains, jobs, ignored, starts
        )
        await run_jobs(grepper, fresh)
        after, _, after_kept, after_at = await list_machines(parts, names, answers)
        moves: dict[tuple[str, str], str] = {}
        for job in jobs.values():
            at = (job.file.machine, job.file.log)
            if job.status == "answered" and at not in moves:
                moved_why = moved(job, sources[at][0], after.get(job.file.machine))
                if moved_why:
                    moves[at] = moved_why
        after_lists.append(
            {
                "asked_at": text(after_at),
                "answers": after_kept,
                "moved": {f"{m} {log}": why for (m, log), why in sorted(moves.items())},
            }
        )
        if not moves:
            break
        if tries == RELIST_TRIES:
            # still moving: its asks are asked again in a later round
            for job in jobs.values():
                if moved_why := moves.get((job.file.machine, job.file.log)):
                    job.failed.update(
                        dict.fromkeys(
                            job.strings,
                            f"not known to be the file listed after the greps: {moved_why}",
                        )
                    )
            break
        for at in moves:
            m = after.get(at[0])
            if m is None or m.status != "listed":
                continue  # not known after the greps: listed again, not read again
            sources[at] = (m, after_at)
            del chains[at]
            for key in [
                k for k, j in jobs.items() if (j.file.machine, j.file.log) == at
            ]:
                del jobs[key]

    records = []
    for entry, plan, n, replaces in zip(
        asks, plans, round_of, replaces_of, strict=True
    ):
        ask = entry["ask"]
        strings = set(ask["strings"])
        out_machines = {}
        requests = []
        for name, p in plan.items():
            files = []
            for f in p.get("files", []):
                got_job = jobs.get((name, f.name))
                files.append(
                    file_entry(
                        got_job, f, strings, got_job.listed_at if got_job else listed_at
                    )
                )
                requests.extend(got_job.requests if got_job else [])
            out_machines[name] = {
                "service": p["service"],
                "status": p["status"],
                "error": p["error"],
                "files": files,
            }
        records.append(
            {
                "ask": ask,
                "round": n,
                **({"replaces": replaces} if replaces is not None else {}),
                "machines": out_machines,
                "list_logs": {
                    "asked_at": text(listed_at),
                    "answers": kept,
                    "machines": {
                        m: {
                            "service": machines[m].service,
                            "status": machines[m].status,
                            "truncated": machines[m].truncated,
                            "error": machines[m].error,
                        }
                        for m in out_machines
                        if m in machines
                    },
                    "failed": failed,
                    "after": after_lists,
                },
                "ignored": sorted(set(ignored)),
                "requests": requests,
            }
        )
    kept_dir = answers.root / answers.name
    kept_dir.mkdir(parents=True, exist_ok=True)
    (kept_dir / "leaves.jsonl").write_text(
        "".join(json.dumps(leaf) + "\n" for leaf in grepper.leaves)
    )
    out: list[tuple[Path | None, list[dict], list[dict]]] = []
    start = 0
    for (case_asks, directory), n in zip(cases, rounds, strict=True):
        mine = records[start : start + len(case_asks)]
        start += len(case_asks)
        # an ask a list or a grep failed for is asked again rather than recorded with a hole no round would fill
        deferred = [
            {"ask": r["ask"], "why": whys}
            for r in mine
            if (whys := failures(r["machines"]))
        ]
        mine = [r for r in mine if not failures(r["machines"])]
        round_dir = (
            kept_dir
            if shared is None
            else directory / f"answers-r{n}-{started:%Y%m%dT%H%M%S}"
        )
        round_dir.mkdir(parents=True, exist_ok=True)
        if shared is not None:
            (round_dir / SHARED).write_text(
                json.dumps({"answers": str(kept_dir)}) + "\n"
            )
        if deferred:
            (round_dir / "deferred.jsonl").write_text(
                "".join(json.dumps(d) + "\n" for d in deferred)
            )
        if not mine:
            out.append((None, [], deferred))
            continue
        path = directory / f"records-r{n}.jsonl"
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r) + "\n" for r in mine))
        tmp.rename(path)
        out.append((path, mine, deferred))
    return out


def failures(machines: dict) -> list[str]:
    """What a later round may still read: each machine of a record whose list failed, each file whose grep failed."""
    out = []
    for name, m in machines.items():
        if m["status"] == "list failed":
            out.append(f"{name}: list failed: {m['error']}")
        out.extend(
            f"{name} {f['file']}: failed: {f['error']}"
            for f in m["files"]
            if f["status"] == "failed"
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m bamboo.scripts.panda.fieldtest.record",
        description=__doc__.split("\n\n")[0],
    )
    ap.add_argument("--asks", help="the asks file the querier wrote")
    ap.add_argument("--records", help="the case's directory of records-r<n>.jsonl")
    ap.add_argument(
        "--cases",
        help="several cases in one round: a file of lines '<asks file> <records directory>'",
    )
    ap.add_argument(
        "--shared", help="with --cases: where the round keeps the API answers once"
    )
    ap.add_argument(
        "--max-wait",
        type=float,
        default=7200.0,
        help="seconds to wait for a day file being compressed",
    )
    ap.add_argument(
        "--again",
        action="store_true",
        help="record again the asks whose latest record holds a cut file not searched over their window, or a file "
        "whose start a kept list now gives; with --cases, a line names a records directory alone",
    )
    a = ap.parse_args(argv)
    if a.again:
        if (
            bool(a.cases) == bool(a.records)
            or a.asks
            or bool(a.cases) != bool(a.shared)
        ):
            ap.error("with --again give --records, or --cases and --shared")
    elif bool(a.cases) == bool(a.asks or a.records) or bool(a.cases) != bool(a.shared):
        ap.error("give --asks and --records, or --cases and --shared")
    if a.cases:
        pairs = [
            line.split()
            for line in Path(a.cases).read_text().splitlines()
            if line.strip()
        ]
        shared = Path(a.shared)
        shared.mkdir(parents=True, exist_ok=True)
    else:
        pairs, shared = [[a.records] if a.again else [a.asks, a.records]], None
    cases = []
    for pair in pairs:
        if a.again:
            (records,) = pair
            logs = {r["ask"]["name"] for _, r in latest_records(Path(records)).values()}
            kept = kept_mtimes(
                kept_lists(Path(records), *([shared] if shared else [])), logs
            )
            asks = again_asks(Path(records), kept)
            if not asks:
                print(
                    f"{records}: no cut file not searched over its window, and no file whose start a kept list gives"
                )
                continue
        else:
            asks_file, records = pair
            asks = read_asks(Path(asks_file))
            if not asks:
                print(f"{asks_file}: no asks")
                continue
        directory = Path(records)
        directory.mkdir(parents=True, exist_ok=True)
        cases.append((asks, directory))
    if not cases:
        return 0
    try:
        out = asyncio.run(
            record_rounds(
                cases, Parts(), datetime.timedelta(seconds=a.max_wait), shared, a.again
            )
        )
    except NotSettled as e:
        print(f"not settled, nothing written: {e}", file=sys.stderr)
        return 3
    written = 0
    for (_, directory), (path, written_records, deferred) in zip(
        cases, out, strict=True
    ):
        for d in deferred:
            print(f"deferred {key_of(d['ask'])}: {'; '.join(d['why'])}")
        if path is None:
            print(
                f"{directory}: nothing written: every one of {len(deferred)} ask(s) deferred",
                file=sys.stderr,
            )
            continue
        written += 1
        print(
            f"{path}: {len(written_records)} record(s), {len(deferred)} ask(s) deferred"
        )
    return 0 if written else 4


if __name__ == "__main__":
    sys.exit(main())
