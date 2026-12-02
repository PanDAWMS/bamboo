"""LKW, P55's querier side (out/gm/qk-design.md, the LKW section; the map's ExitKeeps / FallOff / GuardFrom records of
1ea7d95): a row lock a pass takes and does not give back.

A mover whose pass comes only after a take of a lock row -- its caller's turn goes on to the work that reaches it only
where a call returning True or False said True, and leaves the turn otherwise (add_main's AdderThread.run: ``got_lock =
lockJobOutputReport(...)``, ``if not got_lock: continue`` at 121, then ``adder_gen.run()``) -- runs on the row only once
the take succeeds.  The taker takes a row only where a condition with the clock holds (lockJobOutputReport's read at
2244: ``lockedBy IS NULL OR lockedBy=:lockedBy OR lockedTime<:lockedTime``, the bind ``naive_utcnow`` less
``time_limit`` minutes).  A pass of the work that reached none of its ways' prints whole -- no exit the map reads: it
was cut, or left by an exception no handler of it caught -- ran none of the releases those ways call (unlock, delete),
so the lock stayed until its time ran out.

This module reads the map's records alone: which take a mover's way in has (:func:`lock_take`), and a function's ways
with their prints and callees (:func:`ways_of`).  The records of the runs are the caller's to read
(``rerun.Rerun._lock_turn``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def norm(owner: str) -> str:
    """*owner* as ``<file name>::<function name>``: the map's records spell an owner with or without its class, and a
    callee key with its package path (``pandaserver/dataservice/adder_gen.py::AdderGen.run``, ``adder_gen.py::run``)."""
    file, _, qual = owner.partition("::")
    return f"{Path(file.rpartition(':')[2]).name}::{qual.rpartition('.')[2]}"


def shown(owner: str) -> str:
    """*owner*'s function as a sentence names it: its class and name (``AdderGen.run``), or its file and name where the
    record spells it without its class (``add_main.py::run``)."""
    file, _, qual = owner.partition("::")
    parts = qual.split(".")
    return ".".join(parts[-2:]) if len(parts) > 1 else f"{Path(file.rpartition(':')[2]).name}::{qual}"


@dataclass(frozen=True)
class Way:
    """One way a pass of a function ends: an exit statement (``return@2260``, an uncaught ``raise``) or a fall-off of
    its body (``after 125``), with the prints on every way to it and its callees on every way (*must*) and on some
    (*may*), as the map reads them."""

    words: str
    before: tuple[int, ...]
    must: tuple[str, ...]
    may: tuple[str, ...]


def ways_of(fragment: Any, owner: str) -> list[Way]:
    """The ways a pass of *owner* ends: its ExitKeeps that end the pass -- a return, a raise with no catching handler in
    it (``caught`` 0), neither inside a loop's turn that goes on -- and its FallOffs of the body (``loop`` 0)."""
    key = norm(owner)
    found: list[Way] = []
    for ek in getattr(fragment, "exit_keeps", None) or []:
        if norm(ek.owner) != key or not ek.exit.startswith(("return@", "raise@")):
            continue
        if ek.exit.startswith("raise@") and getattr(ek, "caught", 0):
            continue
        found.append(Way(ek.exit, tuple(getattr(ek, "before", None) or ()), tuple(getattr(ek, "must_calls", None) or {}),
                         tuple(getattr(ek, "may_calls", None) or {})))
    for fo in getattr(fragment, "fall_offs", None) or []:
        if norm(fo.owner) == key and not fo.loop:
            found.append(Way(f"the end after {fo.after}", tuple(fo.before or ()), tuple(fo.must_calls or {}),
                             tuple(fo.may_calls or {})))
    return found


@dataclass(frozen=True)
class LockTake:
    """A take on a mover's way in (:func:`lock_take`)."""

    caller: str
    taker: str
    exit: str
    test: str
    work: str
    site: int
    column: str
    clock: str
    per: float
    needs: tuple[str, ...] = field(default=())


def _clock_term(tree: Any) -> Any | None:
    """The compare of *tree* whose value is a bind on the clock less some seconds (``lockedTime<:lockedTime`` with
    ``naive_utcnow`` and ``scale_seconds`` -60), or None."""
    if tree is None:
        return None
    if getattr(tree, "node", "") == "compare":
        for v in getattr(tree, "values", None) or []:
            if getattr(v, "kind", "") == "bind" and getattr(v, "base", "") and (getattr(v, "scale_seconds", None) or 0) < 0:
                return tree
    for it in getattr(tree, "items", None) or []:
        if (got := _clock_term(it)) is not None:
            return got
    return None


def lock_take(fragment: Any, chain: list[str]) -> LockTake | None:
    """The take on the way in to the functions of *chain* (the mover and the callers the map enters it from): an exit
    of a caller's turn under a test whose name the map binds only to the constants True and False (a GuardFrom), that
    calls on every way a taker whose read of the row has a clock term -- where the same turn's pass-through calls on
    every way one of *chain* (the work).  None where no such take is read."""
    keys = {norm(o) for o in chain}
    guards = {(norm(g.owner), g.test_line): g for g in getattr(fragment, "guard_froms", None) or []}
    sites = getattr(fragment, "read_sites", None) or []
    for ek in getattr(fragment, "exit_keeps", None) or []:
        if not getattr(ek, "under", 0) or not ek.exit.startswith(("continue@", "return@")):
            continue
        g = guards.get((norm(ek.owner), ek.under))
        # a literal is the flag's value only with no step or through on its way (P148: not True, str(True))
        if g is None or not g.sources or any(s.kind != "constant" or str(s.name) not in ("True", "False")
                                             or getattr(s, "steps", None) or getattr(s, "through", None)
                                             for s in g.sources):
            continue
        loop = ek.turns[0].loop if getattr(ek, "turns", None) else 0
        work = next((c for fo in getattr(fragment, "fall_offs", None) or []
                     if norm(fo.owner) == norm(ek.owner) and fo.loop == loop for c in fo.must_calls or {} if norm(c) in keys), None)
        if work is None:
            continue
        for taker in getattr(ek, "must_calls", None) or {}:
            for site in sites:
                if norm(site.owner) != norm(taker):
                    continue
                for t in getattr(site, "condition_trees", None) or []:
                    term = _clock_term(t.tree)
                    if term is None:
                        continue
                    value = next(v for v in term.values if getattr(v, "kind", "") == "bind")
                    return LockTake(ek.owner, taker, ek.exit, ek.under_test, work, site.anchor.line_start, term.subject, t.entry,
                                    float(value.scale_seconds), tuple(getattr(value, "needs", None) or ()))
    return None
