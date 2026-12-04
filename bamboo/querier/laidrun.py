"""Runs of the map's Runnables on rows the rows file lays (P202 / P204; the map's LR, codemap c1522fe).

The map says which selects a definition's run reaches (``Runnable.laid``), which self fields a callee on self builds
(``Runnable.built``), and asks a definition a write's value way goes through the return of (``asked`` "returned", at
the route's call: ``EntityModule.get_share_for_task`` at TaskBuffer 2101).  A reader runs one with
``rundef.run_definition(..., laid=answer)``, *answer* giving each select's rows out of a table the rows file lays
whole (``answers``: ``get_shares``' rows of GLOBAL_SHARES, laid by a hand round), by the function that asks it.

An argument a run is handed is the object the way hands the definition, read back through the map's ParameterFroms
along the way's route to the object the outer function built (``TaskRefinerBase.extractCommon``'s taskSpec); its
fields are the object's store changes, each store's arm read by its conditions on the task params the rows file
holds (:mod:`heldcol`: ``'transPath' in taskParamMap``), the last store that runs giving the field; a store's value
is read where it is a key of the task params (``taskParamMap['processingType']``, as the rows hold it) or a literal,
else the field is not handed (the map's F1: 234's ``taskSpec.site = self.siteName``).  What is read here is records;
the words are :mod:`render`'s.
"""
from __future__ import annotations

import ast
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from bamboo.codemap import pathcond
from bamboo.querier import mapdump
from bamboo.querier import rows as R

#: a field no store gives a value the reader reads
MISSING = object()
#: the rows file's sections a key of the task params is read in, by the column the map names (heldcol's HELD)
PARAMS = {"jedi_taskparams.taskparams": "task_params"}

_CORPUS: dict[str, Any] = {}


def answers(data: dict) -> dict[str, dict]:
    """The rows file's laid answers by the function asked (``get_shares``): its own, then each hop's rows'."""
    out: dict[str, dict] = {}
    for one in [data, *[(h or {}).get("rows") or {} for h in data.get("hops") or [] if isinstance(h, dict)]]:
        for name, entry in (one.get("answers") or {}).items() if isinstance(one, dict) else []:
            if isinstance(entry, dict) and isinstance(entry.get("rows"), list):
                out.setdefault(str(name), entry)
    return out


def asked_function(statement: str) -> str:
    """The function a read site names (``panda:...entity_module.py::get_shares@182`` -> ``get_shares``)."""
    return statement.rpartition("::")[2].partition("@")[0].rpartition(".")[2]


@dataclass
class Laid:
    """The reader's answer to a run's select: the laid answer of the function asking it, through ``from_table``;
    those it gave are kept (``used``), and every read site asked, answered or not (``asked``)."""

    held: dict[str, dict]
    used: dict[str, dict] = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)

    def __call__(self, statement: str, sql: str, binds: Any) -> Any:
        self.asked.add(statement)
        name = asked_function(statement)
        entry = self.held.get(name)
        if entry is None:
            return None
        from bamboo.codemap.panda import laid

        self.used[name] = entry
        return laid.from_table(entry["rows"], sql, binds)


def returned_on(route: list[str]) -> list[tuple[int, Any]]:
    """The map's Runnables asked "returned" at a call of *route* (a way's calls, the innermost first), each with
    that call's place in it, the innermost first."""
    out = []
    for r in getattr(mapdump.fragment(), "runnables", None) or []:
        if "returned" not in (getattr(r, "asked", None) or []):
            continue
        for at in getattr(r, "asked_at", None) or []:
            if str(at) in route:
                out.append((route.index(str(at)), r))
    return sorted(out, key=lambda x: x[0])


def way_records(source: Any) -> list[tuple[int, Any]]:
    """The records whose return is a value way's value: asked "returned" on its route (:func:`returned_on`), their
    def holding a line that chooses the way (``chosen``: entity_module 796's leaf name, in get_share_for_task) -- not
    one the way's start only goes through (the proxy pool's get, whose return the value is a field of)."""
    route = [str(x) for x in getattr(source, "route", None) or []]
    chosen = [str(x) for x in getattr(source, "chosen", None) or []]
    out = []
    for idx, r in returned_on(route):
        rel = str(r.owner).partition("::")[0]
        node = next((R.def_holding(rel, int(line)) for file, _, line in (c.rpartition(":") for c in chosen)
                     if file == rel and line.isdigit() and R.def_holding(rel, int(line)) is not None
                     and getattr(R.def_holding(rel, int(line)), "lineno", None) == int(r.line)), None)
        if node is not None:
            out.append((idx, r))
    return out


def condition_records(at: str) -> list[Any]:
    """The map's Runnables asked as a "condition" at *at* (``file:line``): reassignShare's 444 is_valid_share."""
    return [r for r in getattr(mapdump.fragment(), "runnables", None) or []
            if "condition" in (getattr(r, "asked", None) or []) and str(at) in (getattr(r, "asked_at", None) or [])]


def parameters(record: Any) -> list[str]:
    """The positional parameters of *record*'s def but the one it is bound by."""
    rel, _, name = str(record.owner).partition("::")
    try:
        fn = R.function(rel, name, within=[int(record.line)])
    except (LookupError, ValueError, SyntaxError, OSError):
        return []
    args = [a.arg for a in [*fn.node.args.posonlyargs, *fn.node.args.args]]
    return args[1:] if args and args[0] in ("self", "cls") else args


def _froms(owner: str, parameter: str) -> list[Any]:
    return [p for p in getattr(mapdump.fragment(), "parameter_froms", None) or []
            if str(p.owner) == owner and str(p.parameter) == parameter]


def object_on(owner: str, parameter: str, route: list[str], at: int) -> Any | None:
    """The object source *owner*'s *parameter* is handed on *route* from its call at *at* outward: at each step the
    ParameterFrom's one source whose calls are the route's next ones -- a parameter followed into its function, up
    to an ``object`` (the taskSpec extractCommon built) -- None where a step has none or more than one."""
    idx, o, p = at, owner, parameter
    while idx < len(route):
        found = [s for pf in _froms(o, p) for s in pf.sources or []
                 if list(s.route or []) and route[idx:idx + len(s.route)] == [str(x) for x in s.route]]
        if len(found) != 1:
            return None
        one = found[0]
        if str(one.kind) == "object":
            return one
        if str(one.kind) != "parameter" or not getattr(one, "site_owner", ""):
            return None
        idx += len(one.route)
        o, p = str(one.site_owner), str(one.name)
    return None


def params_of(data: dict) -> dict | None:
    """The task params the rows file holds decoded (``task_params``' value), or None."""
    held = data.get(PARAMS["jedi_taskparams.taskparams"]) or {}
    value = held.get("value") if isinstance(held, dict) else None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _is_params(owner: str, name: str, depth: int = 3) -> bool:
    """Whether *owner*'s parameter *name* is handed the task params on every way the map gives: the rows of their
    column, or a caller's parameter handed them (``extractCommon``'s taskParamMap, from TaskRefiner 211's rows or a
    refiner's own extractCommon), *depth* callers out."""
    srcs = [s for pf in _froms(owner, name) for s in pf.sources or []]
    if not srcs or depth <= 0:
        return False
    for s in srcs:
        kind = str(getattr(s, "kind", ""))
        whole = not list(getattr(s, "steps", None) or [])
        if kind == "rows" and str(getattr(s, "column", "")) in PARAMS and whole:
            continue
        caller = str(getattr(s, "site_owner", "") or "")
        if kind == "parameter" and caller and whole and _is_params(caller, str(s.name), depth - 1):
            continue
        return False
    return True


def _store_value(change: Any, params: dict | None) -> Any:
    """A store's value: a key of the task params (as the rows hold it), or a literal; else MISSING."""
    values = list(getattr(change, "value", None) or [])
    if len(values) != 1:
        return MISSING
    v = values[0]
    kind, name, steps = str(v.kind), str(v.name), [str(x) for x in getattr(v, "steps", None) or []]
    if kind == "constant" and not steps:
        try:
            return ast.literal_eval(name)
        except (ValueError, SyntaxError):
            return MISSING
    if kind == "parameter" and len(steps) == 1 and params is not None:
        owner = str(getattr(v, "site_owner", "") or "")
        key = steps[0]
        if not (key.startswith("['") and key.endswith("']")) or (owner and not _is_params(owner, name)):
            return MISSING
        return params.get(key[2:-2], MISSING)
    return MISSING


def _store_runs(at: str, read_test: Callable[[str, str, int], Any]) -> bool | None:
    """Whether the store at *at* runs: its arm's conditions read by *read_test* -- all true, one false, else None."""
    file, _, line = at.rpartition(":")
    if not line.isdigit():
        return None
    node = R.def_holding(file, int(line))
    if node is None:
        return None
    stmt = R.statement_at(node, int(line))
    if stmt is None:
        return None
    owner = R.owner_of(file, node)
    got = [read_test(owner, g, int(line)) for g in pathcond.arm_condition(stmt)]
    if any(x is False for x in got):
        return False
    return True if all(x is True for x in got) else None


@dataclass
class Fields:
    """What the object's store changes give it: the fields read (*given*), those whose stores are not read -- a
    condition unread, or a value neither a key of the params nor a literal (*unread*) --, and those no store runs
    for, every condition read false (*unset*: their keys not in the params)."""

    given: dict[str, Any]
    unread: list[str]
    unset: list[str]


def fields_of(source: Any, params: dict | None, read_test: Callable[[str, str, int], Any]) -> Fields:
    """The fields the object's store changes give it, each by the last store that runs (its conditions read on the
    task params)."""
    by: dict[str, list[Any]] = {}
    for c in getattr(source, "changes", None) or []:
        key = str(getattr(c, "key", ""))
        if str(getattr(c, "kind", "")) != "store" or not key.startswith(".") or not key[1:].isidentifier():
            continue
        by.setdefault(key[1:], []).append(c)
    given: dict[str, Any] = {}
    unread: list[str] = []
    unset: list[str] = []
    for name, stores in by.items():
        value, known = MISSING, True
        for c in stores:
            runs = _store_runs(str(c.at), read_test)
            if runs is False:
                continue
            got = _store_value(c, params) if runs else MISSING
            if got is MISSING:
                known = False
                break
            value = got
        if not known:
            unread.append(name)
        elif value is not MISSING:
            given[name] = value
        else:
            unset.append(name)
    return Fields(given, sorted(unread), sorted(unset))


def unreached(record: Any, laid: Laid, value: Any) -> list[tuple[str, str]]:
    """The selects the map gives *record*'s run as reachable (``Runnable.laid``) that a run with *value* did not ask
    through *laid*, as ``(function, file:line)``: the run reached none of them -- on laid rows a select it reaches
    asks the reader, and one unasked or unanswered is refused, which leaves the value unknown.  Nothing for an
    unknown value."""
    if unknown(value):
        return []
    out = []
    for one in getattr(record, "laid", None) or []:
        statement = str(getattr(one, "statement", ""))
        if statement and statement not in laid.asked:
            out.append((asked_function(statement), str(getattr(one, "at", "")).rpartition("/")[2]))
    return out


@dataclass
class WayRun:
    """A value way run on the laid rows: the record run, its value (or UNKNOWN), the map's ``Ran``, the laid answers
    it was given, and the object handed: its class, the fields it took None for (no store ran) and those not read;
    and the selects the map gives it that it did not reach (:func:`unreached`)."""

    record: Any
    value: Any
    ran: Any
    used: dict[str, dict]
    cls: str = ""
    unset: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    unreached: list[tuple[str, str]] = field(default_factory=list)

    @property
    def known(self) -> bool:
        return not unknown(self.value)


def run_way(source: Any, data: dict, read_test: Callable[[str, str, int], Any]) -> WayRun | None:
    """*source* (a value way) run on the rows *data* lays: each record whose return is its value
    (:func:`way_records`), the innermost first, its arguments the objects the way hands it, built from their store
    changes on the task params; the first known value, else the last run (its ``why`` says what it lacked).  None
    where no record's arguments can be built or *data* lays no answer."""
    held = answers(data)
    if not held:
        return None
    route = [str(x) for x in getattr(source, "route", None) or []]
    params = params_of(data)
    last: WayRun | None = None
    for idx, rec in way_records(source):
        names = parameters(rec)
        found = [object_on(str(rec.owner), p, route, idx) for p in names]
        objects = [o for o in found if o is not None]
        if not names or len(objects) != len(names):
            continue
        args: list[Any] = []
        unset: list[str] = []
        unread: list[str] = []
        cls = ""
        for o in objects:
            got = fields_of(o, params, read_test)
            cls = str(o.site_owner)
            args.append(corpus().object(cls, {**got.given, **dict.fromkeys(got.unset)}))
            unset += got.unset
            unread += got.unread
        laid = Laid(held)
        ran = run(rec, tuple(args), laid)
        last = WayRun(rec, ran.value, ran, dict(laid.used), cls, unset, unread, unreached(rec, laid, ran.value))
        if last.known:
            return last
    return last


def corpus() -> Any:
    """The map's corpus of the run's pin (``PANDA_PIN``), kept."""
    from bamboo.codemap.panda.rundef import Corpus

    pin = os.environ.get("PANDA_PIN", "")
    if pin not in _CORPUS:
        _CORPUS[pin] = Corpus(Path(pin))
    return _CORPUS[pin]


def run(record: Any, args: tuple, laid: Laid) -> Any:
    """*record* run on the laid rows with *args*: the map's ``Ran`` (value, reads, why, premises)."""
    from bamboo.codemap.panda.rundef import run_definition

    return run_definition(corpus(), record, {}, args, laid=laid)


def unknown(value: Any) -> bool:
    """Whether a run's value is the map's UNKNOWN."""
    from bamboo.codemap.evaluate import UNKNOWN

    return value is UNKNOWN
