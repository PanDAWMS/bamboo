"""The history writes a kept object's flush reaches after it persists the object: :attr:`KeptWrite.recorders`.

The querier's HR-c (P162): setupper_atlas_plugin's ``job.jobStatus = "failed"`` (557, pin s) is kept on the plugin's
jobs, and persisted where ``Setupper.update_jobs`` hands them to ``TaskBuffer.updateJobs``, whose
``proxy.archiveJob(job, ...)`` (663) and ``proxy.updateJob(job, ...)`` (667) are flushes (:attr:`KeyFrom.flushed_in`).
The history row of the change is written in the flushed function after it persists the job -- archiveJob's
``record_job_status_change(job.PandaID, ...)`` at 1850 --, which the arm's own pairs, read up its callers, do not
reach.

For each :class:`KeptWrite` of a record writing a history column (:data:`runs.HISTORY_TABLES`' subjects) at a flush:
the pairs of the flushed function's persisting statement (:attr:`KeyFrom.flushed_lines`), read as a branch's are at
level 0 (:meth:`bamboo.codemap.panda.runs._Reader._pairs_at`), with the object the flushed function's own record of
that statement names as the arm's, the calls after it only.  One reading per flushed statement and subject, shared by
the writes reaching it.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Optional

from bamboo.codemap.models import HISTORY_AFTER, HistoryPair, KeyFrom, MapFragment
from bamboo.codemap.panda import mustprints
from bamboo.codemap.panda.runs import HISTORY_TABLES, _Arm

if TYPE_CHECKING:
    from bamboo.codemap.panda.runs import _Reader

_SUBJECTS = frozenset(HISTORY_TABLES.values())


def attach(fragment: MapFragment, reader: "_Reader") -> int:
    """Fill :attr:`KeptWrite.recorders`.  Returns how many writes have a recorder."""
    flushes: dict[tuple[str, int], list[KeyFrom]] = {}
    own: dict[tuple[str, int], list[KeyFrom]] = {}
    for record in fragment.key_froms:
        own.setdefault((record.owner, record.statement), []).append(record)
        if record.flushed_in:
            flushes.setdefault((record.owner, record.statement), []).append(record)
    read: dict[tuple[str, tuple[int, ...], str], list[HistoryPair]] = {}
    found = 0
    for record in fragment.key_froms:
        subjects = sorted(_SUBJECTS & set(record.writes))
        if not subjects or record.flushed_in:
            continue
        for hop in record.kept_hops:
            for write in hop.persisted:
                held: dict[int, HistoryPair] = {}
                for flush in flushes.get((hop.owner, write.statement), []):
                    for subject in subjects:
                        key = (flush.flushed_in, tuple(flush.flushed_lines), subject)
                        if key not in read:
                            read[key] = _recorders(reader, flush, subject, own)
                        for pair in read[key]:
                            held.setdefault(pair.call, pair)
                write.recorders = [held[call].model_copy(deep=True) for call in sorted(held)]
                found += bool(write.recorders)
    return found


def _recorders(
    reader: "_Reader", flush: KeyFrom, subject: str, own: dict[tuple[str, int], list[KeyFrom]]
) -> list[HistoryPair]:
    """The pairs after the flushed statement of *flush* in its function, the object its records there name the arm's."""
    file, _sep, name = flush.flushed_in.partition("::")
    for line in flush.flushed_lines:
        placed = _placed(reader, file, name, line)
        if placed is None:
            continue
        owner, func = placed
        point = mustprints._statement_at(func, line)
        objects = frozenset(one.object for one in own.get((flush.flushed_in, line), []) if one.object)
        if point is None or not objects:
            continue
        arm = _Arm(owner, objects, frozenset(), frozenset(flush.flushed_lines))
        return [
            pair for pair in reader._pairs_at(owner, func, point, 0, subject, None, arm) if pair.order == HISTORY_AFTER
        ]
    return []


def _placed(reader: "_Reader", file: str, name: str, line: int) -> Optional[tuple[str, ast.AST]]:
    """The reader's owner and tree of the function *name* of *file* holding *line*: a record's ``file::name`` names a
    method without its class."""
    for owner, (where, func) in reader.funcs.items():
        if where != file or getattr(func, "name", None) != name:
            continue
        first = getattr(func, "lineno", 0)
        if first <= line <= (getattr(func, "end_lineno", None) or first):
            return owner, func
    return None
