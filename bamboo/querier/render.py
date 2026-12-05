"""What the querier says, as data: a STOP, an END or a branch's label is a :class:`Said` -- a kind of :data:`TEMPLATES`
and its facts -- and its English is made here when it is read: out.txt as the run goes, fieldtest's one line, any
reader of result.json.  result.json keeps the records, not the sentences (the map's rule for its whys, RK1; the
analyzer handover's out/odata/odata-design.md), so a rewording is an edit here and no run again.

A fact is JSON (a string, a number, a list, an object, None), another :class:`Said`, or a value JSON does not hold,
kept as a :class:`Lit` (its ``repr`` and ``str``) so a template's ``!r`` and plain field render it as the walk wrote
it.  A fact may still be a sentence a part makes whose own step comes later: a string, rendered as it is.  A template
is :meth:`str.format`'s, with three more specs: ``{x:join=SEP}`` joins a list's items' ``str``, ``{x:rjoin=SEP}``
their ``repr`` (a record's, its sentence's), and ``{x:gap_texts}`` says a list of the map's gap records
(``ReaderGap``) in the map's words.
"""

from __future__ import annotations

import json
import string
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Said:
    """One sentence as data: *kind* names its template in :data:`TEMPLATES`, *facts* fill it.  The facts are taken as
    they are when it is said, as the f-string it replaces took them: a list is copied, a value JSON does not hold
    becomes a :class:`Lit` there."""

    kind: str
    facts: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        assert self.kind in TEMPLATES, self.kind
        object.__setattr__(self, "facts", {k: _taken(v) for k, v in self.facts.items()})

    def __str__(self) -> str:
        return text(self)

    def __format__(self, spec: str) -> str:
        return format(text(self), spec)


@dataclass(frozen=True)
class Lit:
    """A value JSON does not hold, as the walk wrote it: *r* for ``!r``, *s* otherwise."""

    r: str
    s: str

    def __repr__(self) -> str:
        return self.r

    def __str__(self) -> str:
        return self.s

    def __format__(self, spec: str) -> str:
        return format(self.s, spec)


class _Formatter(string.Formatter):
    def get_value(self, key: Any, args: Any, kwargs: Any) -> Any:
        # a record made before a template gained a field says none of it (Q5, P113b: old result.json records)
        if isinstance(key, str) and key not in kwargs:
            return ""
        return super().get_value(key, args, kwargs)

    def format_field(self, value: Any, format_spec: str) -> str:
        if format_spec.startswith("join="):
            return format_spec[len("join=") :].join(str(v) for v in value)
        if format_spec.startswith("rjoin="):
            return format_spec[len("rjoin=") :].join(repr(text(v) if isinstance(v, Said) else v) for v in value)
        if format_spec == "gap_texts":
            return "; ".join(_gap_texts(value))
        return format(value, format_spec)


def _gap_texts(gaps: list[dict]) -> list[str]:
    """The map's words for a function's gaps (``strategy.gap_texts``), from their records as result.json keeps them."""
    from bamboo.codemap import strategy
    from bamboo.codemap.models import ReaderGap

    return strategy.gap_texts([ReaderGap.model_validate(g) for g in gaps])


_FORMAT = _Formatter()


def text(said: Said | str) -> str:
    """The English of *said*: a :class:`Said`'s template filled with its facts; a sentence not made data yet, as is."""
    if isinstance(said, str):
        return said
    return _FORMAT.vformat(TEMPLATES[said.kind], (), said.facts)


def at(step: str, what: Said | str) -> Said:
    """*what* said at *step*: ``H3: ...``."""
    return Said("at-step", {"step": step, "what": what})


def to_json(said: Said | str) -> Any:
    """*said* for result.json: ``{"kind", "facts"}``; a sentence not made data yet, as is."""
    if isinstance(said, str):
        return said
    return {"kind": said.kind, "facts": {k: _json(v) for k, v in said.facts.items()}}


def _taken(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str, Said, Lit)):
        return v
    if type(v) is list:
        return [_taken(x) for x in v]
    if type(v) is dict and all(isinstance(k, str) for k in v):
        return {k: _taken(x) for k, x in v.items()}
    return Lit(repr(v), str(v))


def _json(v: Any) -> Any:
    if isinstance(v, Said):
        return {"said": to_json(v)}
    if isinstance(v, list):
        return [_json(x) for x in v]
    if isinstance(v, Lit):
        return {"lit": [v.r, v.s]}
    if isinstance(v, dict):
        return {"obj": {k: _json(x) for k, x in v.items()}}
    return v


def from_json(d: Any) -> Said | str:
    """:func:`to_json` read back."""
    if isinstance(d, str):
        return d
    return Said(d["kind"], {k: _value(v) for k, v in d["facts"].items()})


def _value(v: Any) -> Any:
    if isinstance(v, dict):
        if "obj" in v:
            return {k: _value(x) for k, x in v["obj"].items()}
        return from_json(v["said"]) if "said" in v else Lit(*v["lit"])
    if isinstance(v, list):
        return [_value(x) for x in v]
    return v


def same_read_back(said: Said | str) -> bool:
    """Whether *said* reads back from its JSON to the same sentence: what result.json keeps says what the run said."""
    return text(from_json(json.loads(json.dumps(to_json(said))))) == text(said)


def outcome_text(outcome: dict) -> str | None:
    """result.json's ``outcome`` as the run's last lines said it: its END lines (its ``record``, an ``ends``), or its
    STOP line (its ``record``, the stop, and ``hand_used``)."""
    record = outcome.get("record")
    if outcome["kind"] == "end":
        return None if record is None else text(from_json(record))
    used = outcome.get("hand_used") or []
    return f"STOP {text(from_json(record))}; HAND used {len(used)} time(s) {used}"


#: every kind a :class:`Said` can be, and its template
TEMPLATES: dict[str, str] = {
    "at-step": "{step}: {what}",
    "a-run-that-shows-ran": "a run that shows {fn_name}:{chosen_line} ran ({why})",
    "left-by-elimination-no-pass": "left by elimination, no pass of it at the window",
    "no-pass-at-the-window": "no pass of it at the window; {left}",
    "no-run-shows-the-line-ran": "{said} ({by_elimination}no run shows the line ran; {how}), {at}{holes}{store}{laid}{counted}{clock}",
    "clock-writers": "; chosen over the other positive arms, each writing the clock: {others:join=; }",
    "clock-writer-in": "{name} was last only where its write fell within {second} (its run {first} .. {last})",
    "clock-writer-off": "{name}'s run ({first} .. {last}) holds no write at {second}",
    "counted-over-linked": ("; the rows file's {cls} rows linked by {via} count it: {n} of {m}{unread} with "
                            "{atoms:join= and } ({per:join=, } read as those rows), {base} {op} {n} x {amount} = "
                            "{bound}{total}, {match}; its condition as the map writes it, {rest:join=; }, read in those "
                            "atoms alone"),
    "the-observed-value": "the observed value",
    "not-the-observed-value": "not the observed value {observed!r}",
    "the-observed-value-or-not": "the observed value {observed!r} or not, by the rows not read",
    "tables-not-read": " read ({tables})",
    "at-least": "at least ",
    "at-most": "at most ",
    "by-elimination": "by elimination: ",
    "not-searched-there": "; not searched there: {holes:join=; }",
    "its-conditions": " (its conditions: {unread:join=, })",
    "values-the-guard-reads": "the values its guard reads at its run{conditions}",
    "values-held-on": "where the values its guards held on come from, its run showing it ran ({held:join=; })",
    "values-held-on-from": (
        "where the values its guards held on come from, its run showing it ran ({held:join=; }); where each term's ways "
        "end: {terms:join=; }; its entry: {entry}; {left}"
    ),
    "ran-where-every-value-ends": (
        "{fn}:{line} ran, its run showing it, and every value its guards held on ends ({held:join=; }): "
        "{terms:join=; }; its entry: {entry}"
    ),
    "term-ends": "{term} -> {ends:join=, }",
    "way-end": "{end} ({why}){at}{returned}{route}{via}{changes}{split}",
    "told-apart-by-an-if": (
        ", the constants {call} hands told apart by the if at {ifs:join=, } ({guards:rjoin=, }), read by the map's "
        "records ({asked}): its terms {terms:join=; }"
    ),
    # what a split says of its caller's run (Split.asked): not asked, or what Q5's ask of it answered
    "split-run-not-asked": "its run not asked",
    "split-run-no-log": "its caller's run not asked which binding ran (Q5): no log of it to hand",
    "split-run-unexamined": "its caller's run asked which binding ran (Q5), not answered",
    "split-run-none-shown": "its caller's run asked which binding ran (Q5): it shows none",
    "split-run-several-shown": "its caller's run asked which binding ran (Q5): it shows more than one",
    "way-end-at": " at {at}",
    "way-end-at-handler": " at {at}, in the except handler at {handler} (S3: which exception)",
    "way-end-at-caught": " at {at}, read off the exception the except handler at {handler} caught (K: its run's traceback)",
    "way-end-unread": " at {at}: {operand!r} decided the test on its run",
    "way-end-written": " at {at}: its {part} as written there, of the object made at {made}",
    "made-by-a-change": (
        ", changed between it and the read by {change}, {how}; read as an arm at {site}: its terms {terms:join=; }; its "
        "entry: {entry}"
    ),
    "made-by-a-change-unread": ", changed between it and the read by {change}, {how}; at {site}, its guards ({guards:join=, }) not read",
    "change-shown-by-its-run": "its run showing it",
    "change-left-by-elimination": (
        "left by elimination (it stores what the run printed, its function's rows are in the run, and every other "
        "change is shown not to have run or to store another value)"
    ),
    "change-left-start-other": (
        "left by elimination (it stores what the run printed, its function's rows are in the run, and every other "
        "change is shown not to have run or to store another value), and what the object held of {part} at its start "
        "({start:join= or }) is not what the run printed"
    ),
    "change-left-start-same": (
        "left by elimination (it stores what the run printed, its function's rows are in the run, and every other "
        "change is shown not to have run or to store another value), but what the object held of {part} at its start "
        "({start:join= or }) is what the run printed too: the run does not tell the change from the start"
    ),
    "change-left-start-unread": (
        "left by elimination (it stores what the run printed, its function's rows are in the run, and every other "
        "change is shown not to have run or to store another value), but what the object held of {part} at its start "
        "is not read{why}"
    ),
    "no-field-from": " (the map holds no FieldFrom of {field})",
    "changed-between": ", changed between it and the read: {changes:join=; }",
    "a-change": "{at}{made}",
    "made-by": " made by {via:join= -> }",
    "returned-by": ", returned{line} by {route:join= -> }",
    "returned-from": " from callee line {line}",
    "came-in-by": ", in by {route:join= -> }",
    "bound-via": ", through the field bindings at {via:join= -> }",
    "first-term-stops": "it stops at {term!r} (in {guard!r})",
    "first-term-stops-further": "it stops at {term!r} (in {guard!r}){made}{s3}",
    "first-term-stops-at-a-raise": (
        "it stops at {term!r} (in {guard!r}){made}, at the {type} its run raised at {at}, caught by the except handler"
        " at {handler} (K: its run's traceback)"
    ),
    "raised-at-other": "{at} ({other}: its run's code, not the pin's)",
    "reached-down": ", in {steps:join=, then }",
    "the-arm-of-a-change": "the arm that made the change at {site}",
    "the-if-telling-constants-apart": "the if at {at} that tells apart the constants {call} hands",
    "bound-in-a-handler": ", bound in the except handler at {lines:join=, } (S3: which exception)",
    "terms-end-entry-stops": "every term ends; its entry does not",
    "for-a-call-handing-a-value": "for the call at {site} that may have handed the value",
    "for-a-binding-a-call-hands": "for which binding the call at {site} hands ran (Q5)",
    "for-a-call-that-may-have-entered-it": "for the call at {site} that may have entered it",
    "for-a-call-across-a-send": "for the call at {site} that may have sent the value across the send at {send}",
    "for-the-rows-after-a-call-across-a-send": "for the rows the call at {site} prints after it returns, across the send at {send}",
    "for-the-entry-a-send-entered": "for the run of {entry} the send at {send} entered, its first line closing the caller's window",
    "guard-held-on": "{guard!r} held{on}",
    "held-on-values": " on {values:join=, }",
    "term-printed": "{term} = {value!r} ({where})",
    "printed-values-read-false": "its run's printed values read {guard!r} false{on}, though its run shows it ran",
    "no-guard-to-read": "{fn}:{line} has no guard of its own to read: what made it run is its callers'",
    "the-only-way-to-the-value": (
        "{fn}:{line}'s value {value!r} comes from {callee}(): the one of its {n} way(s) to it the values read leave, its "
        "run showing it ran ({terms:join=; })"
    ),
    "ways-left-to-the-value": "{fn}:{line}'s value {value!r} comes from {callee}(): {k} of its {n} way(s) to it the values read leave ({ways:join= | })",
    "no-way-to-the-value-holds": "{fn}:{line}'s value {value!r} comes from {callee}(): each of its {n} way(s) to it reads a term false ({ways:join= | }){shown}",
    "though-its-run-shows-it-ran": ", though its run shows it ran",
    "one-way": "{terms:join=, }",
    "guard-held-the-only-way": "{guard!r} held, the only way to the value",
    "guard-not-read-held": "{guard!r} not read ({keys:join=; })",
    "its-guards-hold-with-held": "{how}; {held}",
    "its-guards-hold-held": "its guards hold: {held}",
    "held-column-read": "{guards:rjoin=, } read in the rows file's {section} as fetched at {as_of}{shown}: the column as the pass left it, no later write of it read (KNOWN_ISSUES.md K49)",
    "held-route-shown": ", on {route}, the route its run shows",
    "held-read-false": "{guard!r} read false in the rows file's {section} as fetched at {as_of}",
    "held-key": "{use} {value!r} on {routes:join=, } ({why})",
    "held-key-not-read": "{use} not read on {routes:join=, } ({why})",
    "held-as-fetched": "held as fetched{gone}",
    "not-held-as-fetched": "not held as fetched{gone}",
    "held-gone": "; {gone:join=; }",
    "held-change": "{kind} {key} at {at}",
    "held-change-did-not-run": "{change} did not run: {test!r} at {at} read {read}",
    "held-way-not-taken": "{at} is not reached: {test!r} at {line} reads {read} in the rows file's {section} as fetched at {as_of}",
    "held-may-be-changed": "may be changed by {changes:join=, }",
    "held-no-section": "the rows file holds no {section}",
    "held-way-part": "a part of the value read ({steps})",
    "held-way-made": "a value made of the one read, through {calls:join=, } (P148)",
    "held-way-handed": "what {owner} is handed as {name} is not read",
    "held-way-stopped": "a way stopped ({kind})",
    "held-way-ends": "a way ends at {kind} {name}",
    "held-way-after-not-read": "the changes after the read not read ({stops:join=, })",
    "stops-at-a-terminal": "{label}:{line} stops at {terminal} ({detail}){loose}",
    "loose-not-looked-up": "; the walk does not say what {loose} was looked up with",
    "a-mover-with-a-run-to-hand": "a mover with a run of the key in a log to hand{window}{unsearched}",
    "every-mover-ruled-out": ("none of the {n} mover(s) moved it in the window: each is ruled out above "
                              "({how:join=, }), for the reason said there"),
    # P196: Q4's movers refused by a clock term that turns after the window: the exit inside PanDA, waiting on time
    "ruled-and-waits": "{ruled}; inside PanDA, {waits:join=; } (P196)",
    "mover-waits-on-its-term": ("{movers:join=, } can take it, by {statement}, only once its clock term turns true for "
                                "the row, from {turn}, after the window{arms}"),
    # P199 (c): what such a mover writes, its arms read on the row by their spec guards (P43)
    "mover-arms-left": " -- then {shut:join=; }, so the arm left writes {left:join=, } (P199)",
    "mover-arms-stay": (" -- then {shut:join=; }, so the arm left writes {left:join=, } again: it does not move the row "
                        "(P199)"),
    "an-arm-shut": ("its arm writing {value} at {line} is shut, under {guard!r}, false by running {cls}.{method}() on "
                    "{cls} {key}'s row (P43)"),
    # P196 (b): the command rows S1's movers take, by who writes them
    "ruled-and-commands": ("{ruled}; the command rows its movers take come from {commands:join=; } -- whether a "
                           "command its reader is not shown to refuse acts on a row at this value is not read (P196)"),
    "command-exit": "{value} {parts:join=, }",
    "command-outside": "outside at {at:join=, }",
    "command-refused": "from PanDA's {at:join=, }",
    "command-open": "from PanDA's {at:join=, } (not read)",
    # P196 (b): an insert of a literal, the map giving no route into its function
    "command-unrouted": "from PanDA's {at:join=, } (its callers not given by the map: not read)",
    # the map's Waker.keyed_stops: each way the key's parameter is read back through the callers that ends before rows
    "command-unkeyed": "{at}'s key not read back to rows, its ways ending before them: {stops:join=; } (KB)",
    "command-client-channel": "{caller} is run by {readers:join=, } on the {prefix:join=, }* files {writers:join=; } (FC)",
    "a-channel-writer-endpoint": "{fn} writes from outside ({route})",
    "a-channel-writer-unread": "{fn} writes, no endpoint the map reads and no caller placed: not read",
    "values-through-calls": "{calls:join=}",
    "value-through-a-call": "; its value came back through {callee} (the call at {call}): {reads:join=; } (P197)",
    "a-way-run-left": ", run on the laid rows: {fn} gives {value!r} (P204)",
    "a-way-run-off": "run on the laid rows, {fn} gives {value!r}, not {observed!r}: {inputs} (P204)",
    "a-value-run-on-laid-rows": "; its value is {fn}'s on the laid rows, {value!r}: {inputs} (P204)",
    "laid-run-inputs": ("on the {cls} the way hands it, its fields as the stores before the call set them from the params "
                        "as fetched {params_as_of}{unset}, and {answers:join=, }, taken as they were at the write"
                        "{unreached}; {premises:join=; }"),
    "laid-answer": "{fn}'s {count} laid row(s) as fetched {as_of}",
    "laid-unreached": "; the run did not reach {selects:join=, }, which the map gives among the selects it may reach",
    "laid-select": "{fn}'s select ({at})",
    "a-condition-run-false": ("its write runs only where '{cond}' holds, and {method}({value!r}) run on the laid rows "
                              "({answers:join=, }, taken as they were whenever it ran{unreached}{premises}) gives {got!r} "
                              "(asked at "
                              "{at})"),
    "laid-premises": "; {premises:join=; }",
    "copied-writers-asked": ("{copied}'s writers asked at {value!r}{also} on its hop's rows (P202): {count} reading(s) "
                             "from the map"),
    "empty-as-none": " ('' with it: Oracle stores it as NULL, read back as None)",
    "copied-writer-out": "{writer} ({tags:join=, })",
    "guard-read-by-the-copied-column": (
        "{guard!r} read {got}: {field} came in as {arms:join=, } copied it from {copied} of {key}, and no writer of "
        "{copied} can write {values:join=, } on its hop's rows (the params as fetched {as_of}): {writers:join=; } -- "
        "the empty string read as NULL, no other writer storing an emptied value, the object taken as carrying its "
        "copy (P202)"),
    "laid-unset": (" ({fields:join=, } taken as None: no store of it runs, its key not in the params; {cls}'s "
                   "constructor's value, which the map does not read)"),
    "a-callee-guard-held": ("'{test}' at {line} held on {name} = {value!r} ({where}: {kept}, stored at {store}{premise}), "
                            "so the binding at {at:join=, } was taken"),
    "a-callee-guard-failed": ("'{test}' at {line} did not hold on {name} = {value!r} ({where}: {kept}, stored at "
                              "{store}{premise}), so the binding at {at:join=, } was not taken"),
    # P197: the map's GuardFrom.kept_printed gives no print keeping the value the names had at the test (a print
    # holding a name after a later store does not keep it: 1140's str(returnMap) after 955 / 958)
    "callee-guards-not-read": ("{guards:join=, } not read: the map gives no print of the callee keeping the value "
                               "{names:join=, } had at the test"),
    # P197: a print the map keeps for the names, whose records in the pass gave no value the test reads
    "callee-guards-print-not-read": "{guards:join=, } not read on the pass's records of {kept:join=, }",
    "a-callee-guard-at": "'{test}' at {line} (before {at:join=, })",
    "a-callee-print-premise": "; {premise}",
    # P200: the writer's own gate on the way to its insert, run on the value and the row's
    "command-writer-refused": ("refused at {observed} by its writer, {writer}, where {gate} run on it gives "
                               "{got:join=, } on every way, so its routes into it move nothing ({routes:join=, }) (P200)"),
    "command-writer-only": ("taken at {observed} by its writer, {writer}, only where {passing:join=, } ({gate} run on "
                            "it, the request's values both ways) (P200)"),
    # walk-w58's after-section: a column every insert writes with one value names no command
    "command-on-every-row": "{column}={value} on every command row (each insert writes it), no exit of its own",
    # P199 (b1): a route a step of which is under a guard a spec method reads false on the row
    "command-shut": "shut on the row at {at:join=, and at } (P199)",
    "command-rejected": ("refused at {observed} by its reader, {reader} ({tests:join=; }{given}), so none of its routes "
                         "moves the row ({routes:join=, }) (P199)"),
    "command-rejected-given": "; given its other tests on the way there passed: {taken:join=; }",
    # P192: Q4 where a mover moves it on only on a request from outside PanDA
    "every-mover-ruled-out-outside": ("{ruled}; {movers:join=, } move(s) it on only on a request from outside "
                                      "PanDA{holding}, entered at {routes:join=, }{keyed}, which no PanDA code sends: "
                                      "no request it served took the row in the stay, and what the requests asked is "
                                      "the outside's (P192){capped}"),
    # P206: a request whose terms the row met could still take other rows ahead of it, where the select caps its rows
    "outside-capped": (", taken that no request whose terms the row met took other rows ahead of it: {reads:join=; } "
                       "(the map's limits and order_by) (P206)"),
    "a-capped-read": "{at} returns the first rows ({limits:join=, }) by {orders:join= or }",
    # P192 (b): a mover taking the row by its key, entered only from outside -- its request already holds the key
    "outside-holding-the-key": " already holding the row's key",
    "outside-keyed": "; {movers:join=, } only on such a request already holding the row's key, entered at {routes:join=, }",
    # P191: a mover P1 rules out whose runs found in the window ended before the stay began
    "runs-before-the-stay": ("its {n} run(s) found in the window ended by {last}, before the stay began at {since}: "
                             "none is a pass of the stay (P191)"),
    "in-parens": " ({what})",
    "not-searched-all-the-window": "; not searched all the window for {unsearched}",
    "a-pass-in-the-window-that-holds-the-key": "a pass of {func} in the window that holds the key: none of its {unkeyed} there prints it",
    "a-pass-of-the-mover-in-the-window": "a pass of the mover in the window",
    "the-same-tables": "the walk's stop and this call to name the same tables (the stop: {named}, the call: {at_call}){unread}",
    "and-read-every-proxy-method": " and read every proxy method (the stop does not read {named_unread})",
    "the-where-and-binds-of-the-call": "the WHERE and binds of the call that moved it on{failure}",
    "a-count-under-the-order-that-took-it": "a count of the rows ahead of it under {took!r}, the order the call that took it sorted by (KNOWN_ISSUES.md K48: not built)",
    "at-least-within-an-hour": " -- at least: the earliest entry counted, {first}, is within an hour of the lookback {lookback}",
    "read-as-now": "; read as now: {as_now:join=, }",
    "ends": "END {ends:join=\nEND }",
    "stop-line": "STOP {stop}",
    "excluded-line": "excluded {stop}",
    "numbered": "{n} ({said})",
    "arm-label": "{arm} ({rows})",
    # a try's row (rerun._row_said) and an arm's rows (rerun._at_rows)
    "row-statuslog": "{status!r} {time}",
    "row-made": "the row's making {time}",
    "row-run": "a run of the key {time}",
    "row-life": "the object's life {time}",
    "at-rows": "{rows:join=, }",
    "wrote-at": "wrote at {row}",
    "may-have-at": "may have at {row}",
    "wrote": "wrote",
    "may-have": "may have",
    # H3's end: what was written last, by which line, how and when
    "written-last-by": "{subject}={observed!r} written last by {fn}:{line}{via}",
    # W10: a branch's arm no run shows ran, with no guard of its own
    "written-last-by-if-it-ran": "{subject}={observed!r} written last by {fn}:{line}{via} if it ran",
    "it-has-no-guard-callers-unread": "it has no guard of its own, and its callers' conditions, which made it run or not, are not read",
    "called-at": ", called at {fn}:{line}",
    "its-guards-hold-in-the-run": "its guards hold in the run's values",
    "its-guards-hold-in-the-rows": "its guards hold in the rows' values",
    "its-guards-held-as-it-ran": "its guards hold as its run shows it ran ({guards:join=, }){rest}",
    "guard-quoted": "{guard!r}",
    "the-rest-in-the-run": "; the others in the run's values",
    "its-guards-held-the-only-way": "its guards held, the only way to the value ({guards:join=, }){rest}",
    "the-rest-in-the-rows": "; the others in the rows' values",
    "the-only-writer-left": "the one writer of the value left, none dropped by a guard: ",
    "it-has-no-guard": "it has no guard",
    "in-the-pass-of-the-row": "in the pass of the statuslog row {status!r} at {time}",
    "as-the-row-was-made": "as the row was made, at {time}",
    "at-a-try-s-row": "at {row}",
    "at-time": "at {time}",
    "in-window": "in {lo} .. {hi}",
    "log-on": "{log} on {machines:join=, }",
    "left-by-elimination": "by elimination",
    "it-may-have": "it may have: {premises:join=; }",
    "shown-to-write": "shown to write",
    "guard-read-false": "{guard!r} read false",
    "guard-read-false-on": "{guard!r} read false{on}",
    "a-printed-count-of-none": "its statement changed no row, as the count printed at {line} says (E-4)",
    "guard-not-read": "{guard!r} not read",
    # a window's why (windows.Asking.why)
    "window-at-transition": "the statuslog's {status!r} at {time}, {where}",
    "on-the-rows-host": "on {host}, the row's host",
    "on-every-machine-no-host": "on every machine (the row names no host)",
    "rows-carry-no": "the statuslog rows carry no {column}",
    "last-row-holds-another": "the last statuslog row ({status!r} at {time}) holds {column}={value!r}: written after it, and no row closes the window",
    "first-row-no-creation": "the first statuslog row ({status!r} at {time}) holds {column}={value!r} and the row's creation time is not known",
    "value-held": "{column}={value!r} {since} to the statuslog's {status!r} at {time}{kept}, on every machine (no row says which run wrote it)",
    "held-at-the-rows-after": " (and at its {n} row(s) after it, to {status!r} at {time}: not changed at them)",
    "after-the-row-holding": "after the statuslog's {status!r} at {time} ({column}={value!r})",
    "from-the-creation": "from the row's creation at {created}",
    "value-not-a-time": "{column}={value!r}, which its writers set to the time they run, is not a time",
    "value-now": "{column}={value!r}, the time its writer ran: every writer of it writes the time it runs (the last write), on every machine",
    "creation-not-known": "the row's creation time is not known",
    "read-time-not-known": "when the value was read is not known",
    "lifetime": "the object's life, from the row's creation at {lo} to when the value was read at {hi}, on every machine, for {strings:rjoin=, }",
    "near-value": "{column}={value!r} less and plus {slack}, from {lo} to {hi}: when it ran, if it wrote the value, on every machine, for {strings:rjoin=, }",
    "near-ran": "{column}={value!r}, a clock plus {offset} s: it ran at {ran} if it wrote the value; from {lo} to {hi}, {slack} either side, on every machine, for the key",
    "no-as-of": "the statuslog says no as_of (when it was read)",
    "no-row-for": "the statuslog has no row for {observed!r}",
    "last-part": "{observed!r} since {since}; from {bound} {span} to {end}",
    "its-row-less": "its row less",
    "as-of-less": "as_of less",
    "the-move-less": "the move less",
    "the-statuslogs-as-of": "the statuslog's as_of {as_of}",
    "the-move-at": "the move {move}",
    "rest-of": "{observed!r} since {since}; the rest of the window, from its row less {slack} to the last {span}, for a mover with no run of its own in those",
    "hours": "{h} h",
    "minutes": "{m} min",
    "the-time-handed-for": "the time handed for {value}, on every machine",
    "a-run-of-the-key-f3": "a run of {key} at {first}..{last} (F3), on every machine",
    "from-the-stays-start": "from the stay's start to the move, {how}",
    "for-marks": "for {marks:rjoin=, }",
    "for-the-key-alone": "for the key alone (its mark holds none)",
    "for-its-row-texts": "for {n} text(s) of its prints holding the key before its arms (its mark holds none)",
    # what an arm H2 left rests on (rerun.Premise)
    "its-condition-not-read": "its condition {guard!r} not read",
    "functions-between-not-read": "the {n} function(s) between the call and it not read",
    "its-run-does-not-show": "its run does not show the line ran ({reason})",
    "a-birth-no-run": "a birth: it wrote as the row was made, at {time}; no run is read",
    # P43: the run that made the row (rerun._birth_said)
    "a-birth-its-run": "a birth: it wrote as the row was made, at {time}; the run that made it: {runs:join=; }{more} "
                       "({funcs:join=, }, the INSERT its write is born by); whether the arm ran in that pass is not read",
    "more-runs": " and {n} more",
    "for-the-birth": "the run of {funcs:join=, } that made the row at {time}, on every machine",
    "logs-not-searched-whole-over": "its logs were not searched whole over {why}: it may have written in what was not",
    "no-line-holds-the-key": "no line of {logs:join=, } in the records holds {key}: its runs are not shown to name it",
    # the run that recorded the row (rerun._recorder_read, KNOWN_ISSUES.md K67)
    "its-pass-recorded-the-row": "its pass at the row is {run}: {methods:join=, }'s run of {key} ran inside its call at "
                                 "{site}; whether the line ran in it is not read",
    "its-call-at-the-row": "its call at {site} ran while the row was written: the pass printed at {before} just before "
                           "the call and at {after} just after it, the row between; {callee}, which it calls there, prints "
                           "nothing, so this is the call's place, not a run of it",
    "no-recorder-run-at-the-row": "{methods:join=, } ran no run of {key} near the row on {machine} ({logs:join=, }, read "
                                  "whole there): no pass through its call that records the row wrote it",
    "for-the-recorders-pass": "the pass of {func} around its call at {call}, for {marks:rjoin=, }",
    "for-the-rows-recorder-anywhere": "for the key in the runs of {methods:join=, } that record the row ({status}, {time}) within EDGE of it, on every machine (no row says which)",
    "for-the-rows-recorder": "the run of {methods:join=, } that records the statuslog's {status!r} at {time}, on {machine}, "
                             "the row's host",
    # L1's stay (rerun._stay_of, _stays_said)
    "a-statuslog-row-for": "a statuslog row for {observed!r}",
    "a-stay-beginning-at": "a stay of {observed!r} beginning at {since} (--since)",
    "one-stay-or-since": "one stay of {observed!r}, or --since naming the one asked: the statuslog holds {stays}",
    # P187: the default question with no --since, the value's stay the row holds now
    "the-stay-held-now": ("the stay of {observed!r} the row holds now, the last of the statuslog's {stays}; --since names "
                          "another (P187)"),
    "a-statuslog-row-at": "a statuslog row at {since} (--since)",
    # P187 (b): an attribute asked at the row --since names
    "value-held-at-since": ("the value {value!r} asked as held at {since} (--since): written by then, so no row or run "
                            "after it is read for it (P187)"),
    "stays": "{n} stays: the first {first}, the last {last}, the longest that ended {longest}",
    "stay-on": "{begins} (on)",
    "stay-lasted": "{begins} ({hours:.2f} h)",
    # a run's line (records.Run.said)
    "run-line": "{where} token={token} {n} record(s) {first} .. {last} (key on {found}{cut}{asked})",
    "log-at-machine": "{log}@{machine}",
    "read-as-cut": "; read as cut: {cut}",
    "read-alone": "; read alone: its logger writes no mark, so the token is the line's first word{then}",
    "asked-for-its-rows": "; asked for {method}'s rows and WARNING and above",
    "mover-label": "mover {owner}",
    "others-excluded": "; the other {n_excluded} arm(s) left excluded ({excluded:join=, })",
    "one-arm-ended": "{ends:join= / }{rests}{older}{others}",
    "rests-on": "; it rests on: {premises:join=; }",
    "an-end-resting-on": "{what}{rests}",
    "the-one-arm-left-moved-it-on": "the one arm H2 left moved it on, {arm} ({premises:join=; }; KNOWN_ISSUES.md K38)",
    "the-pass-changed-it": "the pass changed it: {arm} is shown to write it, and which of it and the pass's other writes {others:join=, } wrote it last is not read",
    "or-older": "; or at an older row it may have written at: {older:join=, }",
    "one-of-the-arms-left": "one of the {n_left} arm(s) left",
    "arm-ended": "{n} {arm}: ended",
    "arm-open": "{n} {arm}: open ({kinds:join=, })",
    "a-branch-not-excluded": "a branch that was not excluded (each of the {n_branches} was)",
    "a-call-behind": "a call behind {q_name}",
    "a-complete-key-set-for":"a complete key set for {fg_other}",
    "a-facade-s-the-method-the-walk": "a facade's {callee}, the method the walk's stop names, and its calls on the proxy",
    "a-final-state-for-every-job-in": "a final state for every job in {q_name} before the value moved",
    "a-frame-at-the-corpus-boundary-or": "a frame at the corpus boundary, or an innermost frame in the corpus",
    "a-guard-the-passes-made-false-against": "a guard the passes made false against every arm (none shown against arm {unshown:join=, })",
    "a-history-of-to-ask-the-window": "a history of {subject} to ask the window of",
    "a-job-in-at-the-value-not": "a job in {at_call} at {tables_at}, the value not moved by {as_of} (none: the arm kept off was open)",
    "a-legitimate-wait-emptied-at-and-the": "a legitimate wait: {q_name} emptied at {last} and the value moved at {moved_time}; each group waited on is a question of its own (not followed){aside}",
    "passes-set-aside": "{n} pass(es) whose way is shown went alike; set aside, no row showing its way: {passes:join=; }",
    "passes-set-aside-premise": "; set aside, no row showing its way: {passes:join=; }",
    "message-pushes": ("P21: {column}'s writing passes in the stay at {writes:join=, } run functions {receiver} reaches, which "
                       "messages of type {types:join=, } start (sent at {senders:join=, }, the key read as the row's); the "
                       "key's pushes ({marks:join=, }) from {lo} to {hi}: {pushes:join=, }; {gaps:join=; }; which push "
                       "started each writing pass, if any, and when it was taken, is not read"),
    "message-pushes-in-the-stay": "in the stay before the last pass: {pushes:join=, }",
    "message-pushes-none-in-the-stay": "none of them in the stay before the passes{last}",
    "message-push-last-before": " (the last at {at} on {machine}, before the stay began at {start})",
    "message-pushes-asked": "the key's pushes before the writes {receiver} reaches (P21)",
    "a-legitimate-wait-emptied-next": ("a legitimate wait: {q_name} emptied at {last} and the value moved at {moved_time} -- "
                                       "next: {next}; each other job waited on is a question of its own (not followed){aside}"),
    "a-log-of-to-hand": "a log of {func} to hand ({files})",
    "a-log-to-look-for-a-run": "a log to look for a run of a writer of {subject} in ({funcs}: the map names none; KNOWN_ISSUES.md K25)",
    "a-make-call-whose-function-printed-the": "a make call whose function printed the object's name, in a run holding one of the job's rows and naming the job",
    "a-pass-of-at-the-move-to": "a pass of {owner}:{chosen_line} at the move, to read what moved it on in",
    "a-pass-of-before-the-one-that": "a pass of {func} before the one that moved it on at {q_before}: none from {since}, asked {asking_why} -- the delay is in what calls {func_2} on the row, not followed here (KNOWN_ISSUES.md K45)",
    "a-pass-of-before-the-one-that-2": "a pass of {func} before the one that moved it on at {q_before}: none found from {since}, asked {asking_why}, and not ruled out: {q_unsure:join=; } (KNOWN_ISSUES.md K45)",
    "a-pass-printing-no-key-not-found": "a pass printing no line with the key is not found",
    "a-pass-printing-not-its-row-texts-not-found": "a pass printing none of {texts:join=, } is not found",
    # U1, U2: the callers of a mover none of whose passes took the row (KNOWN_ISSUES.md K55)
    "a-caller-the-map-lists": "a caller of {func} that called_from lists (KNOWN_ISSUES.md K55)",
    "caller-branch": "the caller {caller} at {lines}",
    # Q1 part 2: a caller's passes read by its callees' runs (rerun._call_tied)
    "for-the-callers-callees": "for the runs of the key of {caller}'s {n} callee(s) that print it, over {start} .. {end}",
    "for-the-step-s-run": "for {callee}'s own run, from {start} to {end}",
    "a-caller-pass-by-its-callees": "{machine} {first} .. {last}: {callees:join=, } ({way})",
    "it-called-the-mover": "it called the mover",
    "not-into-the-mover": "not into the mover",
    "a-callee-run-is-the-caller-s": "each run of {callee} read is {caller}'s call: {n} other function(s) reach {callee} within 3 calls, and that one of them ran it on the row then is not excluded",
    "a-callee-marked-by-a-reference": "each run of {callee} read is marked by {attr}, which holds a {cls}'s key by the foreign key(s) the schema declares ({keys:join=; }): a run marked by the key is read as the key's (E-1)",
    "one-process-a-machine": "one process of {caller} on {machine}: the two runs are one pass of it",
    "took-it-in-the-next-step": "{mover} took the row at {at} on {machine} in the step after {callee}'s in one pass of {caller}, which calls {callee} at {lines} before {mover} at {mover_lines}: the stay began in that step, at {began}, {rest}; its passes read by its callees: {passes:join=; }{others}; premises: {premises:join=; }",
    # P159 (d): the caller's cycles on the other machines, beside P8's END
    "cycles-beside-not-recorded": "; {caller}'s cycles on every machine are not in the records (asked) (P159)",
    "cycles-beside-none-passed": ("; of {caller}'s cycles for label {label} on {machines} machine(s), none selected between "
                                  "the row's becoming selectable and the one that took it (P159)"),
    "cycles-beside-passed": ("; {n} cycle(s) of {caller} for label {label} on {on} machine(s) selected from {first} to "
                             "{last} and did not take it, {callee} returning {counts:join=, } row(s){why:join=} (P159)"),
    "cycles-beside-premises": "; premises: {premises:join=; }",
    "cycles-beside-why-not-read": "why is not read",
    "after-a-colon": ": {what}",
    "the-step-ended-at": "and the step went on to {last}, {rest} s after{gap}",
    # P198: where a long step's time went, by the widest gap in its pass's own lines
    "the-step-s-gap": ("; {gap} s of it lie between its line at {a} ({at_a}{said_a}) and its line at {b} ({at_b}{said_b}) "
                       "on {machine}"
                       ", the calls it makes between those lines: {calls:join=, }{read} (P198); premises: the lines are "
                       "one pass's, and a gap in its prints is not proof it did nothing else"),
    "the-gap-not-asked": "; what they printed then is not asked (no call between, or no key the first line prints)",
    "the-gap-asked": "; their lines and those of what they reach ({n} function(s)) under {key} over the gap are asked",
    "the-gap-none": "; none of them nor what they reach ({n} function(s)) printed a line under {key} then",
    "the-gap-read": ("; under {key} then, the step's call: {callees:join=, }{premise}{others}; the last line before "
                     "{end} is {last}'s at {at}{said}, none printing after it"),
    "the-gap-step-premise": (" (premise: the first run of {callees:join=, } in the gap is the step's call, beginning "
                             "{after} s after its line at {line} -- by its time, the lines carrying no process id)"),
    "the-gap-others": ("; another call on the key: {others:join=, } (a second run of a function the step calls once "
                       "there, {once:join=, }, or a function its calls do not reach); after that call's first line, "
                       "which call printed is not told: {untold:join=, }"),
    "a-gap-callee": "{callee} {first} .. {last} ({n} line(s))",
    "a-gap-line": ", {level} {text!r}",
    "a-gap-line-bare": ", {text!r}",
    "for-the-gap-s-callees": "for the lines under {key} from {start} to {end}, of the calls a step's gap holds (P198)",
    "the-step-s-end-not-read": "and where the step ended is not read ({callee}'s run under its own mark is not in the records)",
    "the-caller-s-passes-by-its-callees": "{caller}'s passes on the row, read by its callees' runs: {passes:join=; }; premises: {premises:join=; }; not known: {unknown}",
    "why-each-pass-took-its-way": "why each pass took its way, which {caller}'s own log ({files:join=, }) would say",
    "a-caller-s-run-printing-the-key": "a run of {caller} (calling at {lines}) printing the key: no mark of it holds the key and no row of it prints a key column (KNOWN_ISSUES.md K55)",
    # P99: a caller's run whose mark key holds what the mover's key route hands (the map's RouteKey.runs)
    "a-caller-s-run-by-the-route-key": ("a run of {caller} (calling at {lines}) printing the key: no mark of it holds the "
                                        "key, but {keys:join=; }{asked} (P99)"),
    "caller-run-by-the-route-key": ("its run at {run} holds, as its mark's key {key}, what the route hands {site} for "
                                    "{column} (the map's RouteKey.runs), and the row holds {n} value(s) of it"
                                    "{taken}{read:join=}"),
    # P92b: a print of the caller holding the column the caller's own call hands a read site its rows by
    "caller-print-by-the-route-key": ("its print at {line} holds {column} in a hole (the map's hole columns), the column "
                                      "its call at {at} hands {site} its rows by, and the row holds {n} value(s) of it"
                                      "{taken}{read:join=}"),
    "route-key-taken": " (of its linked rows read at {as_of}, in the window, those the site takes then)",
    "route-key-prints": "; by one, {n} record(s) of that print holding it in the window, from {first} to {last}",
    "route-key-no-print": "; by one, no record of that print holding it in the window{holes}",
    "by-the-route-key-print": ("for the records of {caller}'s print at {line} by the row's {column}, from {start} to "
                               "{end} (P92b)"),
    "route-key-passes": "; by one, {n} pass(es) in the window, from {first} to {last}, which of them took the row not read",
    "route-key-no-pass": "; by one, no pass in the window{holes}",
    "route-key-not-searched-whole": " (not searched whole)",
    "route-key-asked": "; its logs asked by them over the window ({n} ask(s) kept for a records round)",
    "by-the-route-key": ("for the runs of {caller}'s run at {run} by the row's {column}, its mark's key, from {start} "
                         "to {end} (P99)"),
    "over-the-movers-window": "from {start} to {end}, {how}",
    "over-the-stay-for-the-lock": "over the stay ({start} .. {end}), for the runs of {lock} on the row (P55)",
    "no-lock-writer-read": "no other writer of the lock's columns is read",
    "no-lock-writer-ran": "no other writer of the lock's columns ran on the key over the stay -- {writers:join=, }: no run of the key in {logs:join=, } -- so no take was undone between the takes, and each lock stood until a later take took it",
    "a-lock-writer-ran": "the other writers of the lock's columns ran on the key: {runs:join=; }",
    "lock-call-unplaced": "; the call into it at {at} is not placed: {reason}",
    "the-takers-runs-ended": "; the run of the key in {logs:join=, } on the taking machine after each take but the last: {runs:join=; }",
    "every-pass-stopped-the-lock-width": "every pass ({n}) of {func} in the window stopped in a call before the value it set reached the row ({calls:join=, }); {caller} calls on toward it at {line} only past {lock}'s take, and {lock}'s calls on the row took it at {takes:join=, } ({gaps:join=, } apart) and refused it {refused} time(s) ({by:join=, }): its term reads lockedTime < now - {width} on the way {caller} calls it (the map), and every refusal came within {width} of the take before it, every later take past {width} after the one before it -- the lock a pass took kept the others off for its width{ended}; {unlock} (P55)",
    "every-pass-stopped-the-lock-read": "every pass ({n}) of {func} in the window stopped in a call before the value it set reached the row ({calls:join=, }); {caller} calls on toward it at {line} only past {lock}'s take, and {lock}'s calls on the row took it at {takes:join=, } ({gaps:join=, } apart) and refused it {refused} time(s) ({by:join=, }), each refusal after a take and before the next: the others were kept off while a lock taken before them stood{ended}; why each later take came when it did is not read: the width the lock's term reads is not settled on the way the run came (the map{why}); {unlock} (P55)",
    "a-waker-named-by-the-row-s-values": "{mover} moved it on at {moved} after taking a row {reader} selects, which {waker} wrote: its writes print no row a run would show them by, but the row's {attr} holds its {at}'s format '{template}' ({holes:join=, }), the one waker of them whose writes of the row's columns match the row (P45); premises: {premises:join=; }",
    "the-waker-s-pass-wrote-both": "the pass that wrote the row's column at {at} also wrote the row the mover took at {line} (not read)",
    "the-row-s-value-as-fetched": "the row's {attr} as the rows file fetched it, no later write of another format over it",
    "waker-writes-unshown": "the writes {writes:join=, } print no row a run would show them by: an earlier one of theirs is not ruled out (C)",
    "every-pass-stopped-in-a-call": "every pass ({n}) of {func} in the window stopped in a call before the value it set reached the row ({calls:join=, }): what kept another pass from taking the row between -- a lock its caller takes, its selection -- is not read here (P55)",
    # P193: why a pass stopped in its call -- how the process it ran in ended
    "every-pass-stopped-killed": "{stopped}; the process each pass ran in was killed before its call returned: {ends:join=; } (P193)",
    "every-pass-stopped-ends": "{stopped}; how the process each pass ran in ended: {ends:join=; } (P193)",
    "process-killed": ("its process ended at {at} on {machine}: {print} printed \"{text}\" ({values:join=, }) -- the "
                       "map's kill at {kill}, by way of {way} when {conditions:join= and }, signals the process {target} "
                       "runs in{under}{named}{bound}"),
    # P195: the kill bound to the pass by the run it ended
    "process-run-bound": ("; no run of {modules:join=, } ended on {machine} from the pass's first record ({start}) to "
                          "the kill ({kill}) -- none of its run's end lines ({prints:join=, }) -- so the pass ran in the "
                          "run the kill ended (P195); premise: one run of a daemon at a time under its master"),
    "process-run-not-bound": ("; a run of {modules:join=, } ended on {machine} at {at} ({print}), between the pass's "
                              "first record ({start}) and the kill ({kill}): the kill is not bound to the pass's run (P195)"),
    "process-run-asked": ("; whether a run of {modules:join=, } ended on {machine} from the pass's first record ({start}) "
                          "to the kill ({kill}) is asked of the records (P195)"),
    "process-run-not-read": ("; whether a run of {modules:join=, } ended on {machine} from the pass's first record "
                             "({start}) to the kill ({kill}) is not read: the map gives no end line of the run (P195)"),
    "before-the-kill-for-run-ends": "from the pass's first record to the kill, for {print}'s lines, a run's end (P195)",
    "process-named-module": ("; the line's daemon is taken as the module of that name ({modules:join=, }): which module "
                             "a daemon runs is the deployed config's, not read (a premise)"),
    "process-killed-above": "at {at} on {machine}, as said above",
    # P194: a loop cut an outside service's answer decides, read by the inbound messages that would make it pass
    "for-the-inbound-messages": ("for the inbound messages ({receivers:join=, }) naming the row's {n} input file(s) "
                                 "waited on, as the cut's outside answer is said (P194)"),
    "guards-decided-outside": "(P194) a guard settled here is decided by {answers:join=; }",
    "an-outside-answer": ("{system}'s answer to {interface} (called at {site}{asked}), read by the test at "
                          "{test}{beside:join=}: {printed}"),
    # P194's follow-up: what the call asked, each parameter by the ways its value comes whole (the map's ParameterFrom)
    "answer-asked": "; asked with {params:join=; } -- which way the run took is not read",
    "an-asked-parameter": "{name} {ways:join= or }{printed}",
    "an-asked-way": "{what} ({at})",
    "an-asked-way-unread": "set at {at}, its value not read",
    "an-asked-way-filled": "{name}, a {held} made at {at}{puts}",
    "an-asked-puts": " and put into at {at:join=, }",
    "an-asked-printed": ", printed by the caller at {lines:join=, }",
    "answer-read-with": " with {names:join=, }",
    "an-answer-beside": "{name} (from {froms:join=, })",
    "an-answer-beside-bare": "{name}",
    "an-answer-printed": "printed ({name}) at {lines:join=, }",
    "an-answer-print-not-named": ("no print of the function names it ({name}); a print of a value holding it is not "
                                  "read"),
    "an-answer-print-not-read": "whether a log prints it is not read",
    "for-the-handlers-lines": ("for the lines the inbound messages' handlers ({handlers:join=, }) print, of any name, "
                               "to read the row's names' absence (P194)"),
    "inbound-messages-unread": ("(P194) the cut is decided by {answers:join=; }; none of the inbound messages "
                                "({receivers:join=, }) named the row's {n} input file(s) from {start} to {end}, and no "
                                "line of their handlers' prints is in the log then: their level or configuration may "
                                "keep them off, so that absence is not read"),
    "inbound-messages-live-asked": ("(P194) the cut is decided by {answers:join=; }; none of the inbound messages "
                                    "({receivers:join=, }) named the row's {n} input file(s) from {start} to {end}; "
                                    "their handlers' own lines then are asked, to read that absence"),
    "inbound-messages-quiet-unread": ("(P194) the cut is decided by {answers:join=; }; none of the inbound "
                                      "messages ({receivers:join=, }) named the row's {n} input file(s) from "
                                      "{start} to {end}; their handlers printed {live} line(s) of other names "
                                      "then ({printing:join=, }), but {quiet:join=, } none: a configuration "
                                      "gating it before its print fits that as well as no message coming, so "
                                      "that absence is not read"),
    # P201: a live handler's own test on the message's name lets some asked names through to its print
    "inbound-messages-quiet-partly-read": ("(P194) the cut is decided by {answers:join=; }; none of the inbound "
                                           "messages ({receivers:join=, }) named the row's {n} input file(s) from "
                                           "{start} to {end}; their handlers printed {live} line(s) of other names "
                                           "then ({printing:join=, }), and {by:join=; }: none came, so the outside "
                                           "did not report those then (P201); {quiet:join=, } printed none: a "
                                           "configuration gating it before its print fits that as well as no message "
                                           "coming, so the absence of the rest is not read"),
    "a-handler-would-print": "{handler} would print {k} of the asked names (its test at {at:join=, } lets them through)",
    "inbound-messages-asked": ("(P194) the cut is decided by {answers:join=; }; the inbound messages ({receivers:join=, }) "
                               "naming the row's {n} input file(s) from {start} to {end} are asked"),
    "inbound-messages-came": ("(P194) the cut is decided by {answers:join=; }, but {m} line(s) of the inbound messages "
                              "({receivers:join=, }) named the row's input files from {start} to {end}, the first at "
                              "{first}{before}: the outside reported them then; what PanDA did after it is read on as "
                              "before"),
    "handed-none-decided-outside": ("{handed}; that turn's cut is decided by {answers:join=; }, and none of the "
                                    "inbound messages that make a file ready ({receivers:join=, }) named the row's {n} "
                                    "input file(s) waited on from {start} to {end}, while their handlers printed "
                                    "{live} line(s) of other names then ({printing:join=, }): the outside did not "
                                    "report them whole (P194); premises: a file turns ready by such a message or that "
                                    "answer, no other writer of it is read, and a message its handler leaves before "
                                    "printing (by its configuration) is not read"),
    "cut-decided-outside": ("{cut}; that cut is decided by {answers:join=; }, and none of the inbound messages that "
                            "make a file ready ({receivers:join=, }) named the row's {n} input file(s) waited on from "
                            "{start} to {end}, while their handlers printed {live} line(s) of other names then "
                            "({printing:join=, }): the outside did not report them whole (P194); premises: a file turns "
                            "ready by such a message or that answer, no other writer of it is read, and a message its "
                            "handler leaves before printing (by its configuration) is not read"),
    "process-under": ("; {mover} runs in a process under it ({chain:join=, }), which the kill reaches as it signals that "
                      "process's descendants too: the map records whom it signals, not that (a premise)"),
    "process-end-asked": "how its process ended is asked of the records on {machine}, {start} .. {end} ({n} ask(s), kept)",
    "process-end-not-printed": "no kill of its process is printed on {machine}, {start} .. {end} ({logs:join=, })",
    "after-the-pass-for-its-end": "after the pass's last record, for {print}'s lines (P193)",
    "caller-called-mover-not-found": "{mover}'s pass on the row inside {caller}'s call at {line}: every pass of {caller} on the row called there, and no pass of {mover} holding the key was found; its run inside the call is not read (KNOWN_ISSUES.md K55)",
    "one-call-statement-at": "one statement calling at {site}, or two with the same guards ({n} found)",
    "caller-bare-mark-holds-the-key": "its runs' mark is the key alone, on every line",
    "caller-marks-hold-the-key": "its marks {marks:rjoin=, } hold the key on every line",
    "caller-asked-by-the-key-alone": "asked by the key alone, a pass of it printing no line with the key is not found",
    # P100: none found by the key is the shape of a pass keeping the row
    "a-pass-of-the-caller-kept-the-row": ("a pass of {caller} on the row from {start} to {end}: none found by the key, and a pass "
                                          "keeping the row prints no line with it: {ways:join=; } (the map's exit_keeps), and from "
                                          "every line of the turn naming the key ({prints:join=, }); why its "
                                          "passes kept the row is those exits' tests, which no line with the key says (P100)"),
    "kept-from-the-call": "{exits:join= / } keep the turn from the call at {call}",
    # P40 (b): a writer keying the row by a column a must print lists among others (the map's MI)
    "element-listed-none": ("its print at {line} lists, on every way to its write, the values of {column} its statement "
                            "keys the row by (the map's must names, part element): no run of it from {start} to {end} "
                            "listed the row's, its logs searched whole, so it did not write the row then (P40b)"),
    "element-listed-runs": ("its print at {line} lists, on every way to its write, the values of {column} its statement "
                            "keys the row by (the map's must names, part element): {n} line(s) of it from {start} to "
                            "{end} listed the row's, from {first} to {last}; which of them wrote the row is not read "
                            "(P40b)"),
    "element-listed-other-value": ("its print at {line} lists, on every way to its write, the values of {column} its "
                                   "statement keys the row by (the map's must names, part element): {n} line(s) of it "
                                   "from {start} to {end} listed the row's, from {first} to {last}, and each printed "
                                   "in {hole}, the value its write sets (the map's must names, value written), another "
                                   "value than {written!r} ({printed:rjoin=, }), its logs searched whole, so it did not "
                                   "write that value then (P142)"),
    "element-listed-not-whole": ("its print at {line} lists the values of {column} its statement keys the row by (the "
                                 "map's must names, part element): no run of it from {start} to {end} listed the "
                                 "row's, but its logs were not searched whole (P40b)"),
    "element-listed-asked": ("its print at {line} lists the values of {column} its statement keys the row by (the map's "
                             "must names, part element): its logs asked from {start} to {end} by the text before the "
                             "list ({n} ask(s) kept for a records round) (P40b)"),
    # P113: the keeping exits read on what the move's line with the key printed (walk w21; the map's BK-2)
    "a-pass-of-the-caller-kept-the-row-by": ("a pass of {caller} on the row from {start} to {end}: none found by the key, and a "
                                             "pass keeping the row prints no line with it: {ways:join=; } (the map's "
                                             "exit_keeps), and from every line of the turn naming the key "
                                             "({prints:join=, }); why its passes kept the row is those exits' tests, which "
                                             "no line with the key says (P100){move}"),
    "kept-by-the-move-s-values": ("; the last line naming the key at the move, {line} at {at}, prints the turn's "
                                  "{values:join=, }{off}{on}{left:join=} (P113){over:join=}{every}"),
    "every-turn-led": ("; every turn there printed {leads:join=/}, which leads to {put} (the map's at_prints), but the "
                       "{k} whose {start} is at {under:join=, }: {n_led} line(s) of {leads:join=/} to {n} of {start}"
                       "{quiet} (P113b)"),
    "release-quiet-before": ", and {release:join=/} printed no line before {move}",
    "kept-in-every-turn": ("; so every turn of the row's before {move} left before its call(s) into the mover: "
                           "{by:join=; } (P113b)"),
    "call-kept-by": "{call} by {exits:join= / }",
    "caller-kept-the-row-in-every-turn": ("{caller} took the row in no turn from {start} to {end}: no line of it names "
                                          "the key there, and its exits kept every turn of the row's from its calls "
                                          "into the mover{move}"),
    "move-values-not-said": "values (from columns, not said)",
    "move-exits-off": "; on them {exits:join= / } keep(s) no turn of the row's",
    "move-exits-on": "; on them {exits:join= / } keep(s) every turn of the row's",
    "kept-where-put": ("; {exit} keeps it where {container} holds the turn's values, which {put} puts into it (the "
                       "map's GuardFrom), and every way to {put} prints {prints:join=, } before it in its turn (the "
                       "map's at_prints)"),
    "kept-where-put-unprinted": ("; {exit} keeps it where {container} holds the turn's values, which {put} puts into it "
                                 "(the map's GuardFrom), and no print is on every way to {put} in its turn (the map's "
                                 "at_prints): which passes put them is not printed"),
    "kept-from-the-arm": "{exits:join= / } keep the turn from the arm at {arm}",
    # P108: a keeping exit with the test it sits under (the map's BG)
    "an-exit-where-holds": "{exit} (where {line}'s `{test}` holds)",
    "an-exit-where-false": "{exit} (where {line}'s `{test}` is false)",
    # P105: every pass read as left by the one exit the map leaves in the turn, read, not shown
    "passes-read-as-left-by": ("{func}'s passes read as left by {exit}, the one exit the map's ExitKeeps leave in their "
                               "turn (no print shows the way), so where {tests:join=, } held (P105){premise}"),
    "passes-left-by-premise": "; premise: no pass {ways:join=; or }",
    # P106: an END over a caller's passes read only in part is a stop
    "an-end-over-passes-read": "{what} -- but {unread:join=; } (P106)",
    "passes-left-unread": ("that reads only the {read} pass(es) of {caller} printing the key from {start} to {end}; its other "
                           "{n} there{cover} print no line with it, and a pass keeping the row prints none: {ways:join=; } (the map's "
                           "exit_keeps), and from every line of the turn naming the key ({prints:join=, }) -- they are not read"),
    "passes-left-unshown": ("that reads only the {read} pass(es) of {caller} printing the key from {start} to {end}; its "
                            "other {n} there{cover} print no line with it, and it is not shown that a pass holding the row prints "
                            "one -- they are not read"),
    "passes-read-as-holding-none": ("the {n} pass(es) of {caller} from {start} to {end}{cover} printing no line with the key, beside "
                                    "the {read} read, are read as holding no row of it: {premise}"),
    "passes-kept-in-every-turn": ("the {n} pass(es) of {caller} from {start} to {end}{cover} printing no line with the "
                                  "key, beside the {read} read, took the row in no turn{move}"),
    "passes-records-end": (" (those its records hold, which end before {end} on {n} of the {of} machines, the earliest "
                           "at {at})"),
    "an-end-taking-passes-unread": "{what}; premise: {shown:join=; } (P106)",
    "an-exclusion-taking-passes-unread": "{what}; premise: {premise} (P106)",
    # P106: the premise a pass printing no line with the key is read as one for other rows on (K47)
    "premise-unshown": "not shown that a pass holding the row prints a line with the key",
    "premise-kept": ("a pass keeping the row prints no line with the key: {ways:join=; } (the map's exit_keeps), and from "
                     "every line of the turn naming it ({prints:join=, })"),
    "premise-shown": "shown that a pass holding the row prints the key: {how:join=; }{raised}",
    "turn-prints-the-key": "every turn of the loop at {loop} prints {prints:join= / } (the map's ways ending its turns)",
    "way-prints-the-key": "every way to {line} prints {prints:join= / }",
    "unless-it-raised": ", unless it raised at {lines:join= / } (its error lines not checked)",
    "no-pass-of-the-caller-handed-the-row": "no pass of {caller} on the row from {start} to {end} ({n} read) handed it to {mover} by its call(s) at {lines}: {why:join=; }{after}; premises: {premises:join=; }",
    "a-handing-prints-the-element": "every way to an append filling the list its call(s) at {lines} hand prints row(s) {rows}, which begin with the element's key: a pass handing the key's element prints a record of it",
    "a-handing-prints-no-element": "a list its call(s) at {lines} hand is filled by no append every way to which prints the element's key: a pass handing the key's element may print no record of it",
    "the-mover-s-last-pass": "; {mover}'s last pass on the row ended at {last}: {way}",
    "passes-left-by": "its {n} pass(es) in the stay left by {exit}",
    "passes-ran-no-arm": "its {n} pass(es) in the stay ran none of its arms, leaving by one of {left_by} or running on past them",
    "passes-took-none": "its {n} pass(es) in the stay took none of its candidates",
    "a-pass-of-the-caller-on-the-row": "a pass of {caller} on the row from {start} to {end}: none found, and not ruled out: {failing:join=; } (KNOWN_ISSUES.md K55)",
    # the narrow ask (rerun._by_row_texts, prints_naming's asked)
    "asked-by-its-row-texts": "  {func}: asked by {n} text(s) of its prints holding the key before its arms (rows {lines:join=, }), not by the key alone over {logs:join=, } across a move of the row",
    "prints-of-the-key-not-asked": "the arm(s) at {lines:join=, } print the key before the write in no print whose text was asked (rows {asked:join=, })",
    # P25 (rerun._writer_caller_take)
    "writer-called-in-a-pass-whose-selection-took-it": "{writer}'s run was called in {caller}'s pass on {machine}, in which its selection {site} handed the row on: its row {line} printed at {at}: {text!r} (P25)",
    "writer-caller-asked": "what called {writer}'s run: {callers:join=, }'s logs on {machine} before it are asked ({n} ask(s)) (P25)",
    "writer-caller-not-read": "what called {writer}'s run: no record of a sure row of {callers:join=, } by the key on {machine} from {start} to {end}, so it is not read here (P25)",
    "for-the-writer-s-caller": "for what called {writer}'s run, from {start} to {end} on {machine}",
    # H-3 at an H2 row (rerun._jedi_only_off)
    "not-its-row-a-jedi-writer": "it runs in JEDI's processes alone (every route into it passes {sites:join=, }), and the row was recorded on {host}, a {service} machine as the records say (H-3)",
    "a-reading-that-can-write-the-row": "a reading of the map that can have written the row recorded on {host}, a {service} machine as the records say: each runs in JEDI's processes alone (H-3), so the writer is outside the map's readings",
    # u26's W22: a later row H-3 leaves no reading of the map for: its change kept the value
    "held-before-the-row": ("no reading of the map writes {attr} at the statuslog's {status!r} at {time}, recorded on "
                            "{host}, a {service} machine as the records say: each runs in JEDI's processes alone (H-3); the "
                            "key's row was there before it, so this row's change wrote other columns and kept the value it "
                            "held (the corpus holds the row's writers: a premise)"),
    "why-the-caller-ran-on-the-row-only": "what made {caller} run on the row: none of its passes from {start} to {end} took it, and what makes it run on the row -- its own selection, or a caller past hop {hop} of the map's two -- is not read here (KNOWN_ISSUES.md K55)",
    # P49: a caller shown to have run on the row neither in the stay nor at the move: the branch is excluded
    "own-selects-cannot-pick-the-row": "its arms write only rows its own select picks, and that select cannot pick the row: {selects:join=; }; no arm of it wrote the row (P18)",
    "own-select-refuses": "at {line} (for {arms:join=, }) {why}",
    "key-made-by": "{func}'s key {column} is {expression} at {at}: it reaches the row only where the {cls} running it holds the row's {column} in its {field}, and the {cls} is handed its {field} at {makers:join=; }{more} (P13)",
    "key-maker": "{call} (the {entity} row {site} picks by {keys:join=, } at {at}{held})",
    "key-held-in-field": ", where {expression} is {element}{cls}.{field}, handed to the {cls} at {makers}{more} (Z)",
    "key-held-ways-stopped": " and {n} way(s) the map stops ({whys:join=, })",
    "key-maker-ways-stopped": "; {n} other way(s) of it the map stops ({whys:join=, })",
    "key-selects-cannot-pick-the-row":"its arms write only rows the selects their keys come from pick, and none can pick the row: {selects:join=; }; no arm of it wrote the row (P18)",
    "key-select-refuses": "{owner}@{line}, its rows handed in by {via:join= -> } (for {arms:join=, }) {why}",
    "own-select-read-refused": "L2 reads it refused for the row all the window, as said above",
    "refusal-contradicted-by-a-take": "the reading below refuses it, yet a run shows it returned the row in the stay: a premise of that reading (a route's constants, or a value read as the row's) does not hold here (W18)",
    # P128 (rerun.Rerun._hands_empty)
    "the-caller-hands-an-empty-container": ("{caller} hands {mover} {parameter} only as the empty {kind} made at "
                                            "{ends:join=, } (every way through its call(s) at {lines:join=, }, no change "
                                            "of it on the way), and each arm moving the row ({arms:join=, }) is under "
                                            "{tests:join=, }: no way through it took the row (P128)"),
    "the-callers-select-cannot-pick-the-row":"{caller} hands {mover} only rows its select at {line} picks, and that select cannot pick the row: {why}; no way through it took the row",
    "a-run-of-the-caller-on-a-row-it-picked": "a run of {caller} on the row as one its select at {line} picks by {keys}: its mark holds the row it picked by, not the row's key; not asked (KNOWN_ISSUES.md K55)",
    "the-caller-did-not-run-on-the-row": "{caller} ran on the row neither from {start} to {end} (hop {hop}) nor at the move: no way through it took the row to {mover}",
    "for-an-agent-s-cycles": "for {agent}'s cycles around its call to {callee}, by {strings:rjoin=, } (its lines hold no key), on every machine",
    "ran-when-an-agent-s-cycle-took-it": "{caller} ran on the row when {agent}'s cycles took it: {takes:join=; }{before:join=}{kept:join=}{refused}{idle}; premises: {premises:join=; }{unknown:join=}",
    "for-a-callee-by-a-linked-value": "for {callee}'s runs by the row's linked {column} values, from {start} to {end}",
    "moved-by-the-caller-through-a-linked-callee": "{caller} moved it: its pass on {machine} ran {callee} (its call at {lines}) from {start}, its run marked by the row's linked {column}, and then {mover} at {at}; of the mover's callers only {caller}'s calls reach {callee} (the map's calls) -- {next}; premises: {premises:join=; }",
    # P74: what called the caller (rerun._linked_caller_up)
    "next-what-called": "next: what called {caller}",
    "next-what-called-asked": "next: what called {caller} -- its callers' logs ({uppers:join=, }) are asked by the linked value ({n} ask(s))",
    "next-what-called-not-told": "next: what called {caller} -- of its callers ({uppers:join=, }), those with a run printing the linked value there: {ran:join=, }{unread}",
    "started-by-a-caller-of-the-caller": "{upper}'s run on {machine} from {start}, printing the linked value, started {caller}, running when its pass began (of its other callers, none of {others:join=, } ran there so{unread}); {upper} is called by {callers:join=, } (the map's calls)",
    "for-the-callers-of-the-caller": "for the callers of {caller} by the linked value, from {start} to {end} on {machine}",
    "for-the-worker-s-passes-before": "for {worker}'s passes on other rows on {machine}, by {head!r} (its run mark before the key)",
    "the-worker-s-passes-before": "; on {machine}, between the selection's return at {start} and that pass at {end}, {worker} ran on {n} other row(s){span}{how}",
    "the-worker-s-passes-before-asked": "; what ran on {machine} between the selection's return at {start} and that pass at {end} is asked",
    "idle-cycles": "; on {machines:join=, } no cycle selected from {start} to {end}: {items:join=; }",
    "an-idle-cycle": "{machine}'s cycle {mark} printed its line {line} at {start} and its next, {next_line}, at {end}: it was in {calls:join=, } meanwhile",
    "passed-over-refused": "; the {n} selection(s) on {machines} machine(s) from {start} to {end} before the take did not take it: {callee}'s statement refused the row then ({terms:join=; })",
    # Q1 batch 2 part 2: the passed-over selections P5 does not read all of
    "passed-over-left": "; the {n} selection(s) on {machines} machine(s) from {start} to {end} before the take did not take it{parts:join=}",
    "passed-refused-part": " -- {n} refused the row by {callee}'s terms then ({terms:join=; })",
    "passed-shown-part": " -- {n} dropped it after the select at {way}, printed by {prints:join=, } ({times:join=, })",
    "passed-excluded-part": " -- {rest}not {items:join=; }",
    "excluded-term-true": "{entry} (true for the row then)",
    "excluded-step-unprinted": "{way} ({prints:join=, } names the row in none of them, searched)",
    "which-left-it-out": "; not known: what left the row out of each of the other {n} selection(s), one of {alternatives:join=; } -- no log prints which",
    "left-by-a-term": "{entry} (not read either way then: {why:join=; })",
    "term-open-arms": "{arms:join=, } may have written its columns in the stay, printing no line naming the row",
    "term-reached-writes": "{arms:join=, } reached the row before it, no line saying whether they wrote it",
    "left-by-a-term-turning": "{entry} (it turned within the selection; the SELECT's own moment is not printed)",
    "left-by-a-joined-key": "{terms:join= or } (against {sources:join=, }, another table's column)",
    "left-by-a-handed-key": "{terms:join=, } (the values the agent handed the selection, its cycles printing no label)",
    "left-by-the-cap": "its cap ({limits:join=, }: which rows a capped selection leaves out)",
    "left-by-a-silent-step": "{way} after the select (decided at {decided}, printing no line naming the row)",
    "handed-keys-as-the-row-s": "the selections read are those {agent} made with the row's {terms:join=, } (its cycles for {label})",
    "for-the-later-steps": "for the ways after {func}'s select that print the row's key ({prints:join=, }), from {start} to {end}",
    "an-agent-s-take": "{machine}'s cycle {mark} took it ({callee} ran between {after} and {at} and returned {count} row(s)), and the pass on it began at {first}{moved}",
    "and-it-moved-it-on": ", the one that moved it on",
    # Q1 P17: a selection that took the row with no pass of the worker on it after (rerun._unrun_takes)
    "an-agent-s-unrun-take": "{machine}'s cycle {mark} took it ({callee} ran between {after} and {at} and returned {count} row(s); {where} names the row), and no pass of {caller} on it followed there before {until}",
    "a-cycle-s-lock-on-the-row": "{machine}'s {callee} between {after} and {at} returned the row and its lock ({sets}) changed it: {where} prints the statement's binds naming the row, and neither the rows returned nor those locked print",
    "a-cycle-s-lock-changed-it": "{machine}'s lock between {after} and {at} ({sets}) changed the row: {where} prints the lock's binds, not the rows it changed",
    "ran-while-a-take-did": "the selection(s) that ran while a take did ({items:join=, }) did not take it as the take's lock came first, which their lines do not tell",
    "a-selection-s-span": "{machine} {start} .. {end}",
    "no-pass-after-a-cycle-s-take":"no pass of {caller} on the row ran on {machine} after that take but those read",
    "why-a-cycle-left-it": "; not known: why {machine}'s cycle did not hand the row on after taking it, which {files:join=, } on {machine} from {at} would say",
    "kept-off-by-the-lock": "; the {n} selection(s) on {machines} machine(s) from {start} to {end} did not take it: {callee} skips a row locked less than {span} ago ({term}; {bound}) and its take locks it ({sets})",
    "one-process-a-label": "one process of {agent} selects for {label} on each of {machines:join=, } (no two of its cycles there overlap; two processes taking turns would not show)",
    # P47 (rerun.message_ways): a way in by a message, read in the map's message receivers
    "another-way-in-by-a-message": "{worker}'s parts given at {at} by a message ({types:join=, }) are not read: {how:join=; } (P47)",
    "message-sent-at": "{msg_type} is sent at {senders:join=, }",
    "message-sent-by-an-unread-type": "no send in PanDA names {msg_type}; {open:join=, } send(s) a type not read, which could carry it",
    "message-from-outside": "{msg_type} comes from outside PanDA (the map's boundary at {boundary})",
    "another-way-in-closed": "{worker}'s parts given at {at}: no send in PanDA names {types:join=, }, none of a type not read could carry it, and none comes from outside, by the map's message receivers: none come that way (P47)",
    "another-way-in-not-read": "{worker}'s parts given at {at:join=, } (another way in, a message processor's) are not read",
    # M3(a)-cap: the first selection below its cap after the statement's turn took the row
    "ran-when-its-ordered-selection-took-it-within-the-cap": "{caller} ran on the row when {agent}'s selection took it within its cap: {where} returns at most {cap} row(s) ordered by {order} and began to return the row at {turn}; from then {full} selection(s) on {machines} machine(s) returned {cap} and their calls printed no turn of the row's ({lines:join=, }) -- {cap} rows ahead of it in that order -- and {empty} none; {machine}'s cycle {mark} returned {count} at {at} and its call printed the row's turn: the row ranked within the cap then, and the pass on it began at {first} (P48); premises: {premises:join=; }",
    "ran-when-the-first-selection-below-its-cap-took-it": "{caller} ran on the row when {agent}'s first selection below its cap took it: {where} returns at most {cap} row(s) and began to return the row at {turn}; from then {full} selection(s) on {machines} machine(s) returned {cap} (rows ahead of it) and {empty} none; {machine}'s cycle {mark} returned {count} at {at}, fewer than {cap}: every row selectable then, and the pass on it began at {first}; premises: {premises:join=; }",
    # L4: the mover's first pass after its statement turned for the row took it
    "took-it-at-its-first-pass-after-the-turn": "{func} took the row at its first pass after {where} turned for it: {false} surely false for the row from the stay's start {since} to {turn}, so no pass of it that ended before then took it ({before} read, on {on:join=, }); no pass of it began between {turn} and its pass on {machine} from {first}, which took it at {moved}, on the {n} machine(s) its log was asked of ({logs:join=, }){called}; premises: {premises:join=; }",
    "its-marks-hold-the-row-s-values": "the passes that may have selected the row are those whose marks hold the row's {pairs:join=, }, as the rows file holds them",
    "held-from-the-stay-s-start": "{column} held the value the stay began with: none of {arms:join=, } wrote it in the stay",
    "an-empty-selection-lost-the-rows": "the {n} selection(s) that returned none ran beside one of {callee} that took the same rows",
    "the-row-s-label-by-the-take-s-place": "{agent}'s lines name no label: the selection for the row's {keys:join=, } (read at as_of) is selection {place} of each cycle's {width}, the only one cycle {mark} returned rows at",
    "another-width-another-label": "the {n} selection(s) of {agent}'s cycles of another width than {width} are another label's (one of the row's below its cap would have taken it)",
    # A2: a mover keyed only by rows another table's wakers write runs on the row when one is written for its key
    "over-the-stay-for-its-wakers": "over the stay from {start} to {end}, for the key: the writes of the rows {reader} selects (the map's wakers)",
    # P45: the key handed in by the callers a selection's rows reach (rerun._waker_turn, agents.crossed_readers)
    "handed-on-by": "handed on by {callers:join=, }, which its rows reach",
    "the-key-from-the-callers": "its writes carry no key of their own (the object is handed in): that the key is a row {reader} selects is read from the map's crosses_to to {callers:join=, }",
    "ran-on-a-row-its-wakers-wrote": "{mover} moved it on {after} s after {waker}:{line} wrote {what} at {at} on {machine}{through}: it takes the row only by the rows {reader} selects ({column}); {earlier}{lock}; premises: {premises:join=; }",
    "lock-not-given-back": "; it was not taken sooner: its pass comes only after {caller} takes the row's lock by {taker} (else {exit} under '{test}'), which takes a row only where {clock} (the clock less {per} s per {needs:join=, }); the first pass a take of the key went on to, {work} on {first_on} from {first_at}, printed {printed:join=, } and none of its ways' prints whole ({ways:join=; }): it reached no exit the map reads (cut, or left by an exception no handler of it caught), so none of the lock's releases ({releases:join=, }) ran; the next such pass, on {next_on} from {next_at}, came {gap} s after it (LKW)",
    "a-way-with-its-prints": "{way}: {prints:join=, }",
    "moved-after-a-lock-not-given-back": "{mover} moved it on at {moved}{lock}",
    "over-the-stay-for-the-lock-s-work": "over the stay from {start} to {end}, for the passes of {work} the lock's take goes on to",
    "for-the-ordered-selection-s-turns": "from {start} to {end}, for the calls of {func} whose turns print the row's key (P48)",
    "a-row-holding": "a row for it holding {subject}={value}",
    "a-row-for-it": "a row for it",
    "through-the-entry": ", entered from {entries:join=, }",
    "through-requests": (", entered by a request to {routes:join= or } (every way {ways} is an endpoint's: an outside request "
                         "made the row)"),
    # P14a: the stay said as a sum where an outside request made the row; the ways in that are no request ruled out
    "through-requests-stay": (", entered by a request to {routes:join= or } (every way {ways} is an endpoint's: an outside "
                              "request made the row){stay}"),
    "through-requests-left": (", entered by a request to {routes:join= or }: the other way(s) in, {ruled:join=, }, ran for "
                              "no such key around the write (their runs read whole: P14a), so an outside request made "
                              "the row{stay}"),
    "around-a-write-for-its-way-in": "around the write at {at}, for the way in at {entry} (P14a)",
    # P124: a request's way beside a way in the map leaves open, not ruled out: which made the row is not read
    "through-requests-or-open": (", entered by a request to {routes:join= or } or by a way in the map leaves open, "
                                 "{opens:join=; }: which of them made the row is not read (P124)"),
    "an-open-way": "{at} ({what}: {text}), {state}",
    # P209a (walk w62's W40): every way in not ruled out named, a request's or not, open or placed
    "through-requests-or-others": (", entered by a request to {routes:join= or } or by another way in, {ways:join=; }: "
                                   "which of them made the row is not read (P124)"),
    "through-ways-left": ", entered by one of its ways in, {ways:join=; }: which of them made the row is not read (P124)",
    "through-one-way-left": (", entered from {way}: the other way(s) in, {ruled:join=, }, ran for no such key around the "
                             "write (their runs read whole: P14a)"),
    "through-every-way-ruled": (", entered by none of its ways in as read: {ruled:join=, } ran for no such key around the "
                                "write (their runs read whole: P14a), so which made the row is not read"),
    # P209b (out/gm/p209-design.md): the ways in the writing run's own lines rule out, a value or a service
    "p209b-through": "{through}{own}",
    "p209b-own-lines": "; by the writing run's own lines, not entered from {ruled:join=, nor }{equal} ({premises:join=; }) (P209b)",
    "p209b-every-way-ruled": ("; the writing run's own lines would rule out every way in, {ruled:join=, and }: a premise "
                              "fails ({premises:join=; }), so they rule out none (P209b)"),
    "p209b-by-value": "{way}, whose route hands {parameter}={handed!r} where {statement} printed {hole}={printed!r}",
    "p209b-by-service": ("{way}, which runs in {processes:join=, } ({services:join= / }), while {log} is written by "
                         "{writers:join= / }'s processes alone"),
    "p209b-equal": "; {ways:join=; }",
    "p209b-equal-way": "{way} hands the values printed in {holes:join=, }",
    "p209b-hole-as-handed": "{statement}'s {hole} prints the {parameter} a route hands{via}{others}",
    "p209b-hole-via": ", past {calls:join=, }",
    "p209b-hole-others": ", not a value of its other sources ({at:join=, })",
    "p209b-values-as-str": "a literal or default a route hands prints as its str()",
    "p209b-service-run": "{process} runs {way} ({rule}: {premises:join=, })",
    "p209b-log-services": "{log} is written by {services:join= / }'s processes alone (the logger declared in {declared})",
    "a-way-left": "{at} ({readers:join=, }), {state}",
    "a-way-left-bare": "{at}, {state}",
    "an-open-way-left": "{at} (a way in the map leaves open, {what}: {text}), {state}",
    "an-open-way-alone": "{at} (a way in the map leaves open, {what}: {text})",
    "way-ran": "ran for the key around the write",
    "open-kind-hole": "a call no reading placed",
    "open-kind-open_call": "a call placed elsewhere that may land here too",
    "open-kind-taken": "its value taken where nothing calls it",
    "open-kind-named_at_run_time": "a call of a name read at run time",
    "open-kind-endpoint": "the server runs it for a request",
    "open-kind-handler": "the server runs it for a request",
    "open-kind-other": "{kind}",
    "open-way-ran": "{readers:join=, } ran for the key around the write",
    "open-way-unread": "its runs around the write not read",
    "stay-as-sum": ("; the stay of {length} from {start} is {parts:join= + }: its end is the request's time and the step "
                    "after it, no time a rule reads (P14a)"),
    "stay-part-born": "{span} to the {cls}'s birth at {at}",
    "stay-part-write": "{span} to the request's write at {at}",
    "stay-part-move": "{span} to the move",
    "through-no-one-entry": "",
    "no-earlier-write-in-the-stay": "no waker wrote one for its key earlier in the stay (from {since}; their logs searched whole on every machine)",
    "earlier-writes-in-the-stay": "its wakers wrote {n} more for its key earlier in the stay ({at:join=, }), each refused or of another value (not read)",
    # P20's rest: a caller's moving pass on the object a selection's rows hand it (rerun._caller_waker_turn)
    "caller-ran-on-a-row-its-wakers-wrote": "{caller} moved it on {after} s after {waker}:{line} wrote {what} at {at} on {machine}{through}, for the {cls} its moving pass ran on ({key}): {caller} is handed a {cls} by the rows {reader} selects, and ran on this one in the stay only in that pass (U2); {earlier}; premises: {premises:join=; }",
    "the-caller-s-key-from-the-rows": "{caller}'s {name} comes from the rows {reader} selects by the map's ways of it{outside}",
    "and-an-api-s-request": ", and from {ways:join=, } (an API caller's request, not read)",
    "its-first-pass-after-the-write": "{mover}'s first pass after the write took it (its passes print no key: not read)",
    "h-ran-after-other-rows-moved-on": "{mover} moved it on {delta} s after {where}'s {polarity} term on {inner} began to hold at {at}: the last of the row's {n} {cls} row(s) by {via} to reach one of {values:join=, } was {key}, {value} at {at} on {machine}; the stay from {since} waited on them{later} -- next: {next}; premises: {premises:join=; }",
    "h-made-later": " ({n} {cls} row(s) made after the move not read)",
    "for-the-waited-rows-birth": "for {cls} {key}'s birth by {makers:join=, } near {at}, on every machine",
    "waited-birth-asked": "{cls} {key}'s birth: the runs of {makers:join=, } holding it are asked ({n} ask(s))",
    "waited-birth-run": "{cls} {key} was made by {maker}'s run at {first} on {machine}",
    "waited-birth-unread": "{cls} {key}'s birth: no run of {makers:join=, } holding it is read near its creation",
    "before-the-birth-for-its-wakers": "over the 10 minutes before the {cls} was made, from {start} to {end}, for the key: the writes of the rows {reader} selects (the map's wakers)",
    "waited-trigger": "its maker's selection {where} takes rows its wakers write: the last such write for the key in the 10 minutes before the {cls} was made was {waker}:{line}'s ({values:join=, }) at {at} on {machine}",
    "waited-trigger-asked": "its maker's selection {where}: its wakers' writes for the key from {since} to {until} are asked ({n} ask(s))",
    "waited-trigger-unread": "its maker's selection {where}: its wakers' writes are not read ({why})",
    "waited-trigger-earlier": "its maker's selection {where}: no waker of it wrote for the key from {since} to {until}; the last such write the records show before that was {waker}:{line}'s ({values:join=, }) at {at} on {machine}, {hours} h before the {cls} was made: why the maker made it only then is not read (P76)",
    # P76's rest (rerun._maker_passes)
    "for-the-maker-s-passes": "for {maker}'s passes on the key from {start} to {end}, by its marks",
    "for-the-worker-s-passes": "for {worker}'s passes from {start} to {end}, after the hand-ons (P75)",
    "arm-in-a-loop-not-at-the-key": "arm {arm_line} {outcomes}: in {loop}; no pass printed it for the key, so the loop had no turn of the key's: no guard to read (P75)",
    "a-hand-on-the-pass-printed": "a hand-on of {func}'s selections whose print pass {n} ({first}) made for the key, its arms in loops that never came to it",
    "the-worker-the-call-hands-its-rows-to": "the worker the call(s) at {calls:join=, } hand {func}'s rows to, alone filling its list, as the mover that moved it on",
    "the-worker-s-pass-after-the-hand-on": "{worker}'s pass on {machine} after {stamp}, before {func}'s next pass there",
    "handed-on-to-the-mover": "{func} ran none of its arms that move it, in {loops:join=; }, none of whose turns came to the key; each of its {n} pass(es) handed the row on -- {handed:join=; } -- through {agent}'s call at {call}, whose worker {worker}, the mover that moved it on, took it each time (P75){aside}",
    "kick-mark-object-state": "the write ran under {cls} {key}'s mark: its last status before it was {status} at {time} on {machine}, {gap} s before (P77)",
    "kick-mark-object-asked": "the write ran under {cls} {key}'s mark: its row and history are not in the rows file: asked (P77)",
    "kick-mark-object-missing": "the write ran under {cls} {key}'s mark: its row and history are not in the rows file (P77)",
    "kick-mark-object-none-before": "the write ran under {cls} {key}'s mark: its history holds no status before the write (P77)",
    "kick-callers": "{waker}'s callers {callers:join=, } asked for {key}'s runs on {machine} from {start} to {end}: {ran_said}{sep}{asked_said} (P77)",
    "kick-callers-ran": "{ran:join=; } ran",
    "kick-callers-none-ran": "none of them ran in the logs read",
    "kick-callers-asked": "the logs of {asked:join=, } there are not in the records: asked",
    "for-the-kicks-callers": "for {caller}'s runs of {key} near the waker's write, from {start} to {end} (P77)",
    "kept-off-by-an-unprinted-lock": "; the {n} selection(s) passed over before it and the take at {take} fit {callee}'s own lock ({term}, {span}) set on the row between {lo} and {hi}, which its take prints no key for: the selections then were {selections:join=; } (P17)",
    "a-selection-that-may-have-locked": "{machine}'s from {after} to {at} (got {count}), {after_it}{process}",
    "then-said": "; {what}",
    "for-a-selection-s-calls": "for {callee}'s calls naming the row from {start} to {end}, on every machine (S3)",
    "calls-placed-by-their-run": " (the calls read being of its run at {lines:join= / }, which starts only on the routes through {via:join=, }: the list made at {places:join=, }, by the map's RunStart.calls)",
    "selections-left-before-the-row": "{caller} was handed no part holding the row before the move: its list is made at {places} place(s), each of what {callee} returned{placed}, and {callee}'s {n} {unit} naming the row on {machines} machine(s) from {first} to {last} each named it among the rows it read{early} but printed none of its loop's turn rows for it (the loop at {loop} over {over}, every turn of which prints {rows} with its {names:join=, } before it can end): each left that loop before the row's turn, by one of its exits ({exits:join=; }){how}; where the row stood in its order is not read{came}",
    "selections-left-before-the-row-drawn": "{caller} was handed no part holding the row before the move: its list is made at {places} place(s), each of what {callee} returned{placed}, and {callee}'s {n} {unit} naming the row on {machines} machine(s) from {first} to {last} each named it among the rows it read{early} but printed none of its loop's turn rows for it (the loop at {loop} over {over}, every turn of which prints {rows} with its {names:join=, } before it can end): each left that loop before the row's turn, by one of its exits ({exits:join=; }){how}; where the row stood in its order each call drew anew ({draws:join=, }), and no record holds it{came}",
    "left-by-exits": ": by the values each call printed, {counts:join=, }{asked}",
    "exits-asked": "; which exit {n} call(s) took is asked, by each call's mark and the lines telling its exits, one ask on each of {machines} machine(s)",
    "exits-all-asked": "; which exit each took is asked ({n} mark(s)), by each mark and the lines telling its calls and exits, one ask on each of {machines} machine(s)",
    "for-each-call-s-exit": "for the lines telling which exit each of {callee}'s {n} call(s) on {machine} took, by its mark (S3c)",
    "a-call-at-the-row-s-turn": "{machine} at {at}",
    "calls-at-the-row-s-turn": "; the call(s) that came to the row's turn: {items:join=, }",
    "past-the-returns-before": ", two or more times, so past its returns before the loop ({returns:join=; })",
    "the-take-s-process-replaced": "{machine}'s next selection read after the take, at {first}, ran under another process's mark than the take's ({callee}'s mark holds {field}, one per {agent} object; {n} such mark(s) after it, the take's none): the one process selecting there was replaced before it handed the row on",
    "the-take-s-process-went-on": "the process that took it on {machine} selected there again at {first}",
    # P208 (walk-w60, NT-prepared-late 5): the ways the map gives for the replaced process to end
    "what-ended-the-process": "what ended it is not read: {processes:join=; }{unread}{streams} (P208)",
    "a-process-s-ends": ("the process {starter} starts at {site} on {target}{via} ends by {kills:join=; by }; by its "
                         "own ends, {ends:join=; }; or by a kill from outside PanDA, which prints nothing"),
    "dispatching-to": " (dispatching to {to:join=, })",
    "a-kill-of-it": "{kill} ({by} {signal}, {whom}){when}{handler}, {prints}",
    # P208 step 2: the conditions the map's ProcessKill.conditions give the kill statement's own path
    "kill-when": ", when {conditions:join= and }",
    "kill-of-its-start": "of it, by its start",
    "kill-of-its-group": "of its own group",
    "kill-of-its-starter-s-group": "of the group of the process that started it, which holds it unless it left (a premise)",
    "from-a-handler-it-keeps": ", from {handler} on {signals:join=, } ({at}; kept in it: {premise})",
    "printing-before-it": "printing {at:join=, } before it",
    "no-print-before-it": "no print before it",
    "no-print-given-before-it": "the map giving no print before it",
    "an-own-end": "{target}'s {kind} at {line}, {prints}",
    "an-uncaught-raise": ("a raise uncaught at {lines:join=, }, whose traceback goes to the process's stderr{files}, of "
                          "which the map gives no row"),
    "in-files": " ({files:join=, })",
    "streams-not-read": "; the map gives no print in {files:join=, }, so they are not read",
    # P208 step 2 (the map's batch 2: PR / KP / UT): the uncaught rows, and the streams read for the map's prints
    "an-uncaught-raise-rows": ("a raise uncaught at {lines:join=, }, whose traceback goes to the process's "
                               "stderr{files}: {rows:join=; } ({premises:join=; })"),
    "an-uncaught-row": "{text!r} then {then!r}",
    "streams-read": "; its streams: {reads:join=; }",
    "stream-read": "{file} on {machine}, {start} .. {end}, read for {what}: {found}",
    "stream-asked": "{file} on {machine}, {start} .. {end}, is asked for {what} ({n} ask(s), kept)",
    "stream-for-prints": "the {n} print(s) the map places there",
    "stream-for-traceback": "the traceback line the map's uncaught rows print ({then!r})",
    "stream-for-both": "{prints} and {traceback}",
    "stream-lines": "{lines:join=; }{others}",
    "stream-line": "{print} at {first}{more}",
    "stream-line-more": " .. {last} ({n} lines)",
    "stream-line-unstamped": "{print}: {n} unstamped line(s) in its file covering the window",
    "stream-others": "; no line of the other {n}",
    "stream-no-line": "no line found",
    "stream-no-text": "{file}: the map's prints there hold no text to ask by, so it is not read",
    "for-a-replaced-process-s-stream": "for {file} on {machine}, {start} .. {end}, after the take (P208)",
    # P207 (walk-w61, NJ-defined-late 7): the run the stay's writer handed the row to
    "p207-the-start-write": "{where}, printed at {printed}, at {at} on {host}",
    "p207-handed": ("the run of {targets:join= / } that {callers:join= / } started after the write that began the stay "
                    "({sites:join= / }, {kinds:join= / }; {write})"),
    "p207-no-start-after-the-call": ("the write that began the stay ({write}) is {writer}'s, and {callers:join= / } "
                                     "start(s) {targets:join= / } only at or before its call into it "
                                     "({sites:join= / }) (P207)"),
    "p207-run-not-timed": "{handed}: the map does not mark its run by its start time, so the run is not picked out (P207)",
    "p207-ask-the-key": "for the key's lines of {targets:join= / }'s run on {host}, from the write that began the stay to the move (P207)",
    "p207-ask-the-run": "for the lines of the run {mark} on {host}, from its start to the move (P207)",
    "p207-asked": "{handed}: its lines naming the key in {logs:join=, } on {host} are asked (P207)",
    "p207-no-run": "{handed}: no run of it in {logs:join=, } on {host} names the key from {lo} to the move (P207)",
    "p207-run-asked": "{handed} took the row ({took}, its mark {mark}{more}): its lines are asked (P207)",
    "p207-more-runs": "; {n} run(s) after it name the key too",
    "p207-ran-and-stopped": ("{handed} took the row (its line naming the key at {took}, its mark {mark}{more}) and "
                             "reached {func}; {stopped}{reaches}{rotation} (P207)"),
    "p207-the-call-reaches": "; the call reaches {movers:join=, }",
    "p207-rotation": ("; its lines end {gap} s after {log}'s rotation on {host}, in the rotated file ({file}, mtime "
                      "{mtime}): written after the rotation took it, and the next file ({next}, searched for the run's "
                      "mark to {next_end}) holds none of them; {tie}"),
    "p207-rotation-tied": ("the map's rotation of it ({stanza}, {globs:join=, }) stops at its line {stop} "
                           "(`{command}`) {processes:join= / }, the process {callers:join= / } ran in "
                           "({rules:join= / }), with {signals:join= / } first (via {via:join=, }); taken that {host} "
                           "runs that rotation and those units as the map reads them: {premises:join=; }"),
    "p207-rotation-no-stanza": "the map holds no rotation of {log}, so no stop is tied to the process the run was in",
    "p207-rotation-no-service": ("the map names no service whose process runs the start(s) {callers:join= / } made, "
                                 "so no rotation's stop is tied to the process the run was in"),
    "p207-rotation-not-reached": ("the map's rotation of it ({stanzas:join=, }) stops {reached:join= / }, not "
                                  "{missing:join= / }; {callers:join= / } ran in {processes:join= / }"),
    "p207-the-call-s-movers": "{name}: the call it stopped in, at {call}, reaches {movers:join=, }, {verdict} (P207)",
    "p207-each-did-not-run": "each read here as did not run: the call did not reach the row",
    "p207-verdicts-read": "read here as {verdicts:join=, }: what the call did on the row is not read",
    "p212-ran-and-came-back": ("{handed} took the row (its line naming the key at {took}, its mark {mark}{more}) and ran "
                               "{func} (rows {rows:join=, }, from {first} to {last}); the run went on after them, to "
                               "{end}, so it came back (P212)"),
    "the-take-s-process-asked": "{machine}'s selections after the take, by {head!r}, are asked: whether its process went on is read next round",
    "for-a-take-s-process": "for {machine}'s selections by {head!r} from {start} to {end}, whether the process that took the row went on (S1)",
    "its-worker-pass-after": "a pass of {worker} on the row there at {at}",
    "no-worker-pass-after": "no pass of {worker} on the row there after it before the take",
    "its-worker-pass-after-asked": "the worker's passes there not in the records: asked",
    "its-worker-pass-after-not-read": "the worker's passes there not read",
    "for-the-worker-s-pass-after-a-lock": "for {worker}'s passes on the row on {machine} from {start} to {end}, after a selection that may have locked it (P17)",
    "maker-passes": "{maker}'s passes on the key from {since} to {until}: {n}, each printing {common:join=, }; by the rows the rest printed: {ends:join=; }{unsearched}; why they went so is not read (P76)",
    "maker-pass-group": "{n} printed {rows:join=, }",
    "maker-row": "{line} ({text})",
    "maker-passes-asked": "{maker}'s passes on the key from {since} to {until} are asked ({n} ask(s)) (P76)",
    "maker-passes-none": "{maker}: no pass on the key found from {since} to {until}{unsearched} (P76)",
    "maker-passes-unread": "{maker}'s passes on the key are not read: {why} (P76)",
    "no-log-to-hand": "no log of {files:join=, } to hand",
    "logs-not-all-searched": "; {logs:join=, } not searched over all of it",
    "waited-trigger-none": "its maker's selection {where}: no waker of it wrote for the key from {since} to {until}",
    "waited-life": "{cls} {key}'s history: {life:join=, }",
    "h-next-late": "why {cls} {key}{made} held {held} from {since} to {until}{site}, the longest of its {status} stays in that span",
    "h-stay-site": " at {site}",
    "h-made-at": " (made at {at}, after the stay began)",
    # P79a: the waited row whose own stay overlapped the wait longest, with the rows waited on
    "h-next-waited": ("why {cls} {key}{made} held {held} from {since} to {until}{site}, its own stay overlapping the wait "
                      "longest of the {n} {cls} row(s) waited on ({values:join=, }, {how}){last}"),
    "h-next-waited-last": "; the last of them to reach a final state was {key}",
    # P79d: the same where that stay goes on still (a stuck stay's rows not moved on by the window's end)
    "h-next-waited-stuck": ("why {cls} {key}{made} has not left {held} since {since}{site}, its own stay overlapping the "
                            "wait longest of the {n} {cls} row(s) waited on ({values:join=, }, {how}){last}"),
    "h-next-stuck": "why {cls} {key} has not left {value} since {since}, its {status}",
    # P123: the stay a row was in at the one moment a stuck question reads (rerun.Rerun's P14 producer)
    "h-next-held": "why {cls} {key} held {held} from {since} to {until}{site}, the stay it was in at {at}",
    # P123: a next question with no hop laid, its rows asked (rerun.Rerun._ask_next_rows)
    "h-next-asked": "{next}; its row and history asked, to read on (P123)",
    # P83: a writer copying another object's column, the row's reference naming the object (rerun.Rerun._copied_off)
    "copy-of": ("  if {arms:join=, } wrote it, the value is a copy of {copied} of {key}, the object the row's {column} "
                "names ({ties:join=, } write(s) it off the same {param}): what wrote it there (P83)"),
    # W41: P83's copy gone on to only where H2 left its arm (rerun.Rerun._copied_next)
    "copy-gone-on": "  H2 {how}: what wrote {copied} of {key} there (P83)",
    "copy-not-gone-on": "  H2 {how}, not {arms:join=, }: the copy of {copied} of {key} is not gone on to (W41)",
    "h2-chose": "chose {arm}",
    "h2-left": "left {arms:join=, }",
    "h2-stopped": "stopped before choosing",
    "h-next-none": "why {cls} {key} had not moved on (its history holds no row)",
    # P79b: the next question read on in the same process, on the rows the harness laid for it (rerun._read_on)
    "h-next-read": "{next} -- read on: {read}",
    "h-read-on-end": "END {ends:join=; END }",
    "h-read-on-stop": "it stopped: {stop}",
    "h-read-on-end-outside": "END outside: {stop}",
    "caller-key-sources-closed": ("{caller} ran on no row of the key from {start} to {end}: the {param} it hands "
                                  "{mover} at {calls:join=, } comes only from selections that picked no row of the key "
                                  "then -- {sites:join=; } (B)"),
    "site-restricts-the-row-out": ("{site} restricts {column} to [{values:join=, }], and the row held [{held:join=, }] "
                                   "from {start} to {end}"),
    "site-rows-no-waker-wrote": ("{site} takes only the rows its wakers ({wakers:join=, }) write, and none wrote one "
                                 "for the key from {start} to {end}"),
    "stored-run-asked": ("for the statement {funcs:join=, } stored, its runner {runner}:{line}'s run at the row, "
                         "{lo} .. {hi} (P37b)"),
    "stored-run-not-recorded": ("{funcs:join=, }: the runner of the statement stored, {runner}:{line}, {lo} .. {hi}, "
                                "is not in the records: asked (P37b)"),
    "stored-run-found": ("{funcs:join=, }: the runner of the statement stored, {runner}:{line}, ran at the row, "
                         "its first record {first} ({n} record(s) on {machines} machine(s)) (P37b)"),
    "stored-run-none": ("{funcs:join=, }: no run of the runner of the statement stored, {runner}:{line}, in "
                        "{lo} .. {hi} (P37b)"),
    "kept-off-by-what-one-add-put": ("{fn_name}'s test at {line}, {guard}, was false in every pass ({n}): {member} "
                                     "was in {box}, which it makes empty at {made} and puts a value in only by the "
                                     "add at {add} -- so that add ran with it, under {conditions:join=; }; why those "
                                     "held is not read here{aside}"),
    "h-rows-it-waits-on": "{where}'s {polarity} term on {inner} did not hold up to {until}, the window's end: {n} of the row's {total} {cls} row(s) by {via} not in one of {values:join=, } then ({open:join=, }): it waits on them -- next: {next}; premises: {premises:join=; } (KNOWN_ISSUES.md K77)",
    # P25 (i): a count the selection groups turned (rerun._count_turn)
    "h-count-turned": "{mover} took it {delta} s after {where}'s count at {line} turned: {test} holds at the {name} the take printed ({k}; {printed}) and not at {less}; of the row's {n} {cls} row(s) by {via}, the one that brought it to {k} by getting a status under which {counted}={value!r} is written was {key}, {status} at {at} on {machine}{later} -- next: {next}; premises: {premises:join=; }",
    "h-rows-stand-for-the-count": "the rows the count is over are the row's; its {cls} rows by {via} stand for them, one per {cls} row (which of them hold {counted} rows is not read)",
    "h-count-ways-not-read": "the writing arm's other atoms ({atoms:join=; }) are not read: a way through them may write it at another status",
    "h-moved-by-column": "by the writers' accumulations, row by row, a column moves only under some of those values: {columns:join=; } (the map's Branch.accumulated; the others as recorded)",
    # P19 (walk w4's W4-a): values moving the closing side only under a premise of their own
    "h-closes-only-under": ("{values:join=, } move the closing side ({closing:join=, }) only where {under:join=; }: their rows "
                            "are read as waited on, not as closing it (P19)"),
    "h-carried-by": "the term's columns ({inner:join=, }) are written by {writers:join=, }, which {carriers:join=, } reach as they record {status} (the map's calls; read by function, not by its arms)",
    "p96-over-the-stay": "over the stay, for the key: the prints of {where}'s term's columns ({columns:join=, }) on the {cls} rows it links (P96)",
    "p96-asked": "{head}; the prints of its columns ({prints:join=, }) on its linked rows are asked over the stay by their runs' marks holding {key}: {n} ask(s) of the logs not in the records, kept (P96)",
    "p96-false-at-every-pass": "{where}'s {polarity} term on {inner} was false at each of the {n} pass(es) of the prints of its columns in the stay ({first} .. {last}): the {cls} row(s) {rows:join=; } met its inner terms there, so {mover} could not take the row by it -- next: why those rows stayed so (their columns' writers); premises: {premises:join=; } (KNOWN_ISSUES.md K77, P96)",
    "p96-a-hole-holds-the-row-s-column": "a hole of {prints:join=, } holds the column of its run's own row as the pass read it (the map says neither read nor written, nor which row: AQ's rest)",
    "p96-a-hole-holds-the-row-s-column-bh": "a hole of {prints:join=, } holds the column of its run's own row as a statement of the pass read it (the map's HoleRow: own, read; holes of another row's, or of an object's field as held, not read)",
    "p96-rows-file-columns-unchanged": "the columns no print names ({columns:join=, }) are the rows file's, read as unchanged in the stay",
    "p96-nothing-between-the-passes": "between the passes nothing is read",
    "h-rows-stand-for-the-term-s": "the {inner} rows the term counts are the row's; its {cls} rows by {via} stand for them (which of them hold those rows is not read)",
    "h-a-later-write-not-read": "a write of the term's columns later than its row's move (a queued update) is not read: the move came {delta} s after it",
    "an-outside-writer-of-the-table": "{system} writes {table} too, with no log here",
    "a-waker-s-write-in-the-stay": "a row {reader} selects written for the key by its wakers ({wakers:join=, }) from {since} to {before}, before {mover} moved it on: none shown in PanDA's logs, searched whole{unshown}{outside} (KNOWN_ISSUES.md K55)",
    "no-row-its-wakers-wrote-in-the-window": "{mover} takes the row only by the rows {reader} selects ({column}), and its wakers ({wakers:join=, }) wrote none for the key from {since} to {until}, the window's end, every one's log searched whole and the table written here alone: no row it takes came for the key (A2s); premises: {premises:join=; }",
    "the-wakers-write-every-row-it-takes": "the map's wakers of {reader} are every writer of the rows it selects",
    "a-waker-s-write-in-the-window": "a row {reader} selects written for the key by its wakers ({wakers:join=, }) from {since} to {until}, the window's end, with {mover} not having taken it: none shown in PanDA's logs, searched whole{unshown}{outside} (KNOWN_ISSUES.md K55)",
    "wakers-unshown-clause": "; of the wakers, {writes:join=, } print no row a run would show their write by, so a write of theirs is not shown absent",
    # M3(a)-2: a time column closed by a run of the row printing it; a pass reaching a selection told by its key line
    "held-as-printed": "{column} held {value} until {at}: {where} printed it then on {machine}, of the row by its key, and the arms that may write it in the stay ({arms:join=, }) write the clock",
    "for-a-print-of-the-column": "from {start} to {end}, for the key: {where}'s print of {column}",
    "ran-at-the-first-pass-reaching-it-after-its-turn": "{caller} ran on the row at its first pass to reach {where} after its turn {turn}: {where} returns every row it holds (no cap), and a pass reaching it prints each row's key at {line} before any exit; no line of {caller}'s with the key from {turn} to {first}, its logs searched whole on every machine; premises: {premises:join=; }",
    "a-pass-reaching-it-after-its-turn": "a pass of {caller} reaching {where} from its turn {turn} to {end}, the window's end: none -- each would print the row's key at {line}, and no line of {caller}'s holds it, its logs searched whole on every machine; premises: {premises:join=; } (KNOWN_ISSUES.md K55)",
    # P157 (walk w36): the caller's runs beside its first pass after the turn
    "caller-runs-asked": "for {caller}'s runs, by its start print at {line}, on every machine (P157)",
    "caller-runs-read": ("{caller}'s runs by its start print at {line} ({text!r}), asked on every machine from {lo} to "
                         "{hi}: {n} began on {machines} machine(s); the last to begin by its turn at {before}, the one the "
                         "moving pass is in at {after}; between them began {between:join=, } -- each printing no line of "
                         "the key (P157)"),
    "a-pass-stopped-before-it-not-told": "a pass that stopped before {where} (an error before it) is not told from one that did not run: its lines hold no key",
    "written-outside-too": "; {writers:join=, }",
    "written-here-alone": "",
    # U3: which call ran an arm with no guard of its own (KNOWN_ISSUES.md K56)
    "the-arm-s-run-mark": "which row {fn}'s call handed it: no mark the map records for {fn} reads a row's identity in its run {token!r} (KNOWN_ISSUES.md K56)",
    "a-call-handing-the-mark-on": "a call of {fn}'s whose caller's run marks hold the row its run's mark holds: none of {sites:join=, } does (KNOWN_ISSUES.md K56)",
    "over-the-arm-s-run": "over the arm's run, {start} .. {end}, for {marks:rjoin=, }",
    "a-caller-s-run-holding-the-arm-s": "a run of {callers:join=, } holding {fn}'s run whole ({start} .. {end}, on its machine): {n} run(s) found, none holds it (KNOWN_ISSUES.md K56)",
    "which-call-of-the-caller": "which of {caller}'s calls at {lines} ran {fn}: one run of {caller} holds {fn}'s, and which call it was is not read (KNOWN_ISSUES.md K56)",
    "the-call-has-no-guard": "{caller}:{line} calls {fn} with no guard of its own: what made it run is {caller}'s callers' (KNOWN_ISSUES.md K56)",
    "the-call-that-ran-it": "{fn}:{line} ran inside {caller}'s call at {call_line}, which ran under its guards: {what} (KNOWN_ISSUES.md K56)",
    "files-not-searched-all-the-window": "{files:join=, } not searched all the window",
    "files-not-to-hand": "{files:join=, } not to hand",
    "written-by-its-caller-s-run-at-the-value": ("{subject}={value!r} written by {arm}, the only writer with a run at the "
                                                 "value's second: its caller {caller}'s run beginning {at} on {machine} "
                                                 "(P119), no other writer's pass found in the window's records (H2 left "
                                                 "none); a premise: that run reached the row, its turn on the row not "
                                                 "read (P176)"),
    "a-pass-that-wrote-at-the-statuslog": "a pass that wrote {subject}={value!r} at the {of_rows} statuslog row(s) its writers' passes can write (none shows a writer's pass: KNOWN_ISSUES.md K38)",
    "a-print-of-s-text-and-binds": "a print of {where}'s text and binds in its function (the map's printed_by)",
    "a-run-of-at": "a run of {key} at {when}",
    "writes-in-a-batch-no-run-held": "  {func}:{line} writes in a batch (assigned in the loop at {loop}, handed on to {call} at "
                                     "{statement}): no run of the key held from the row before ({before}) to {when}; not asked",
    "writes-in-a-batch-its-run": "  {func}:{line} writes in a batch (assigned in the loop at {loop}, handed on to {call} at "
                                 "{statement}): its run is the key's latest from the row before ({before}) to {when}, "
                                 "{first}..{last} in {log}, the log searched with no hole; it rests on no other pass of it "
                                 "printing the key between",
    "a-run-that-shows-ran-to-read": "a run that shows {fn_name}:{chosen_line} ran, to read its guards in ({left}; its conditions: {unread:join=, })",
    "a-settled-comparison-of-two-values": "a settled comparison of two values",
    "a-statuslog-row-after": "a statuslog row after {q_observed!r}",
    "a-statuslog-row-after-with-what-the": "a statuslog row after {after} with what the kept-off arm writes {q_outcomes}",
    "a-statuslog-row-for-to-start-the": "a statuslog row for {observed!r} to start the window at",
    "a-statuslog-row-the-writers-of-can": "a statuslog row the writers of {subject} can write",
    "a-statuslog-time-for": "a statuslog time for {value}: {asking_why}",
    "a-statuslog-time-for-2": "a statuslog time for {value}",
    "a-term-of-the-call-s-where": "a term of the call's WHERE on {subject} alone, which the history's value stands for ({f} reads {fact} too)",
    "a-time-for": "a time for {value}: {asking_why}",
    "a-traceback-through-in-the-run": "a traceback through {fn_name} in the run",
    "a-wait-still-open-no-statuslog-row": "a wait still open: no statuslog row after {after} by {as_of}, and {q_name} would hold the {n_named} job(s) in {at_call} at {tables_at}: {named_item}{fact}; each is a question of its own (not followed){aside}",
    "a-way-on-from": "a way on from {name} = {step_value}",
    "a-way-to-compare-the-operands-of": "a way to compare the operands of {fg_kind!r}",
    "a-window-to-ask-the-logs-over": "a window to ask the logs over: {asking_why}",
    "a-writer-of-in-the-map": "a writer of {subject} in the map",
    "a-writer-of-in-the-map-to": "a writer of {subject} in the map, to say when it took {value!r}",
    "an-arm-of-s-own-that-writes": "an arm of {func}'s own that writes another value (S2 reads no arm of what it calls: KNOWN_ISSUES.md K14)",
    # P26: a mover with no arm of its own, whose loop dropped the row's turns before what it hands on
    "the-row-s-turns-cut": ("{mover} has no arm of its own that writes (KNOWN_ISSUES.md K14), but from {start} to {end} "
                            "its records of the key show the row's turns dropped by a loop before what the loop hands "
                            "on: {cuts:join=; }{left} (P26){before}"),
    # P159 (u42 Q7): the mover's calls in the window's spans with none naming the row
    "rows-writer-asked": "for {func}'s runs that wrote the rows of {site}, by its prints naming the row's key (P160)",
    "caller-marks-in-span-asked": ("for {caller}'s runs in a span with no call of {mover} naming the row, by its mark "
                                   "at {line} holding the row's values, on every machine (P159 (c))"),
    "calls-in-spans": "; in the span(s) of the window with no call of it naming the row: {said:join=; } (P159 (c))",
    "caller-runs-in-spans": ("{caller}'s runs under its mark at {line} holding the row's {columns:join=, } (columns its "
                             "selection keys on), in {n} span(s): {parts:join=; }"),
    "caller-runs-in-a-span": "from {lo} to {hi}, {n} line(s) on {machines} machine(s), by print: {prints}{could}",
    # P159 (e): the cycles of a span that called the mover, and what their calls could select
    "span-cycles-read": " -- {sites:join=; }",
    "span-cycles-could-not-return": ("{n} cycle(s) called it at {call}; their calls handed {bound:join=, } (by their "
                                     "prints' tests; by constants: {static:join=, }), and in {k} of them {site} could "
                                     "not select the row: of the {rows} row(s) it joins, each has a term false -- "
                                     "{false:join=; } (P159 (e))"),
    "caller-runs-in-a-span-none": "from {lo} to {hi}, none",
    "sender-runs-asked": ("for {caller}'s runs on the row's {columns:join=, } by its mark at {line}, on every machine: it "
                          "calls {sender} at {calls}, which sends {mover}'s key to {endpoint} (P158)"),
    "sender-runs-not-recorded": ("its key comes by a request: {sender} sends it to {endpoint}, and {caller} calls that at "
                                 "{calls}; {caller}'s lines under its mark at {line} holding the row's {columns:join=, } "
                                 "around its making ({made}), from {lo} to {hi}, on every machine, asked: not in the "
                                 "records yet (P158)"),
    "sender-runs-none": ("its key comes by a request: {sender} sends it to {endpoint}, and {caller} calls that at "
                         "{calls}; {caller}'s lines under its mark at {line} holding the row's {columns:join=, } around "
                         "its making ({made}), from {lo} to {hi}, on every machine: none (P158)"),
    "sender-call-ran": ("its key comes by a request: {sender} sends it to {endpoint}, and {caller} calls that at "
                        "{calls}; {caller}'s lines under its mark at {line} holding the row's {columns:join=, } around its "
                        "making ({made}), from {lo} to {hi}: {n} on {machines} machine(s), and after its call: {after} -- "
                        "the call ran{unread} (P158)"),
    "endpoint-runs-asked": ("for {endpoint}'s runs whose mark at {line} ({mark!r}) lists the row's key, around its making "
                            "({made}), on every machine (P158)"),
    "endpoint-runs-not-recorded": ("{mover}'s key comes by a request to {endpoint}: its runs whose mark at {line} "
                                   "({mark!r}) lists the row's key, from {lo} to {hi}, on every machine, asked: not in "
                                   "the records yet (P158)"),
    "endpoint-runs-none": ("{mover}'s key comes by a request to {endpoint}: no run of it from {lo} to {hi}, around the "
                           "row's making ({made}), listed the row's key in its mark at {line} ({mark!r}), on every "
                           "machine: no request then held it (P158)"),
    "endpoint-run-held-key": ("{mover}'s key comes by a request to {endpoint}: {n} run(s) of it on {machines} machine(s) "
                              "listed the row's key in its mark at {line} ({mark!r}), the first at {first}, around the "
                              "row's making ({made}): a request then held it (P158)"),
    "sender-call-not-shown": ("its key comes by a request: {sender} sends it to {endpoint}, and {caller} calls that at "
                              "{calls}; {caller}'s lines under its mark at {line} holding the row's {columns:join=, } "
                              "around its making ({made}), from {lo} to {hi}: {n} on {machines} machine(s), none of a "
                              "print that comes only after its call; its last: {last} (P158)"),
    "cut-calls-left-before-the-row": ("; and {n} {unit} naming the row from {first} to {last} on {machines} machine(s) "
                                      "came to no turn of it: each left the loop at {loop} before the row's turn, by one "
                                      "of its exits ({exits:join=; }){how} (P152)"),
    "loop-cut-turns": ("{owner}'s loop at {loop} left the row's turn at {line}, printing {message!r}, {n} time(s) from "
                       "{first} to {last} (the map's loop cut, under: {conditions:join=; })"),
    "loop-cut-turns-read": ("{owner}'s loop at {loop} left the row's turn at {line}, printing {message!r}, {n} time(s) "
                            "from {first} to {last} (the map's loop cut, under: {conditions:join=; }); {read}"),
    "cut-disjuncts": ("of its disjuncts, in each of the {n} call(s) holding it, read up to its cut record (the map's "
                      "carry of {carried:join=, }): {read:join=; } (P152)"),
    "cut-disjuncts-held": ("of its disjuncts, in each of the {n} call(s) holding it, read up to its cut record (the map's "
                           "carry of {carried:join=, }): {read:join=; }; so the one of {carried:join=, } held, every "
                           "other false (P152)"),
    "an-arm-of-that-writes-another-value": "an arm of {func} that writes another value than {q_observed!r}",
    "an-arm-that-could-have-written-each": "an arm that could have written {subject}={value!r}: each of the {n_entries} left is excluded ({items:join=; }; KNOWN_ISSUES.md K38)",
    "an-input-the-two-sides-part-on": "an input the two sides part on, ending in a stop",
    "arm-wrote-in-the-passes-not-the": "arm {arm_line} wrote {values} in the passes, not the value observed alone, yet the value stayed {observed!r}: not read",
    "ask-s-of-the-logs-not-in": "{n} ask(s) of the logs not in the records (written to {asks})",
    "empty-before-the-value-moved": "{q_name} empty before the value moved",
    "every-arm-runs-only-in-an-except": "every arm of {fn_name} runs only in an except handler (at {handlers:join=, }), and every pass printed row {rows:join=, } with nothing after it in the try that may raise",
    "every-proxy-method-reaches-at-this-call": "every proxy method {callee} reaches at this call read (not read: {unread}; the stop: {fact})",
    "every-writer-of-on-a-history-row": "every writer of {subject} on a history row of the object, a birth or marking its runs by the object's key, to say when it took {value!r} ({n_unplaced} of {n_found} not: KNOWN_ISSUES.md K37)",
    "exactly-one-test-that-came-out-the": "exactly one test that came out the other way",
    "it-did-not-write-at-any-row": "{where}: it did not write at any row it may have written at",
    "its-own-group-among-the-rows-that": "its own group among the rows that left {miss_observed!r} in the window",
    "of-branch-es-stopped": "{n_stops} of {n_q_branches} branch(es) stopped: {stops:join=; }",
    "of-the-arm-s-left-stopped-on": "{n_unrecorded} of the {n_entries} arm(s) left stopped on what the records do not answer yet: {stopped:join=; }",
    "one-alternative-and-one-guard-against-it": "one alternative and one guard against it",
    "one-arm-that-wrote-last-of-left": "one arm that wrote {subject}={value!r} last, of {n_arms} left: {said:join=; } (KNOWN_ISSUES.md K38)",
    "one-binding-of-in-every-pass": "one binding of {name} in every pass",
    "one-binding-of-the-key-for-the": "one binding of the key, for the same row, whose value is in the key set",
    "one-exit-every-pass-took": "one exit every pass took",
    "one-expression-of-the-line-that-raises": "one expression of the line that raises {ch_exc_type}",
    "one-function-among-the-makers": "one function among the makers",
    "one-guard-against-the-nearest-arm-s": "one guard against the nearest arm(s)",
    "one-input-of-the-guard-besides-the": "one input of the guard besides the loop's row",
    "one-name-the-guard-reads": "one name the guard reads",
    "one-order-the-call-that-moved-it": "one order the call that moved it on used, in its SQL",
    "one-other-order-the-statement-can-be": "one other order the statement can be built with",
    "one-thing-is-computed-from": "one thing {expr} is computed from",
    "ran-in-every-pass-and-wrote-the-by-requests": "{fn_name}:{arm_line} ran in every pass ({n_q_passes}) and wrote {name} = {observed!r}, the value observed: the mover kept the value, each pass entered by a request to {routes:join= or } (every way in is an endpoint's), the last at {last}: what the requests reported is the outside's, and none came after it to the window's end (P104)",
    # P104 on a late value (P79b): the passes before the one that moved it on, each a request
    "ran-in-every-pass-and-wrote-the-by-requests-late": "{fn_name}:{arm_line} ran in every pass ({n_q_passes}) and wrote {name} = {observed!r}, the value observed: the mover kept the value, each pass entered by a request to {routes:join= or } (every way in is an endpoint's), the last before the move at {last}: what the requests reported is the outside's (P104)",
    "ran-in-every-pass-and-wrote-the": "{fn_name}:{arm_line} ran in every pass ({n_q_passes}) and wrote {name} = {observed!r}, the value observed: the mover kept the value",
    "reading-s-assumption-at-that-moment-no": "reading 2's assumption at that moment: no final job in {at_call}, and none not yet final outside them",
    "reading-to-give-every-count-the-passes": "reading 2 to give every count the passes printed",
    "s-print-at-among-its-rows": "{func}'s print at {printed_line} among its rows",
    "said": "{what} = {found}",
    "shown-in-its-run": "{said} (shown in its run; {how}), {at}: {question_describe}{store}{through}{laid}{counted}{clock}",
    # what an attribute's END leaves unread of its value reaching the row (KNOWN_ISSUES.md K41)
    "row-written-later-not-read": "; its row is written by a later statement or call, which is not read (KNOWN_ISSUES.md K41)",
    "row-written-later-not-followed": ("; its row is written by a later statement or call, which is not read: the map names no "
                                       "write saving it, {n} way(s) of the object not followed (as {first}) (KNOWN_ISSUES.md K41)"),
    # P57: the map's saves of the arm's column (rerun._row_saves_said)
    "row-saved-by": "; its row is written by {saves}{history}{dropping}{ruled}{open}",
    # P57 (walk w5's W5-c): the saves narrowed by the writers of the pass's history row
    "saves-by-the-history": ("; of the saves, only these reach {writers:join=, }, the only writer(s) of {value!r} on a "
                             "row at {before!r}, the state before the pass's row in the row's history (their row "
                             "preconditions)"),
    "saves-by-the-birth": ("; of the saves, only these reach {writers:join=, }, the only writer(s) making a row at "
                           "{value!r}, the pass's row being the row's first in its history"),
    "saves-reach-no-history-writer": ("; none of them reaches {writers:join=, }, the writer(s) of the pass's row "
                                      "{value!r} on a row at {before!r}: its save is on a way the map leaves open"),
    "saves-several": "one of {saves:join=; } (which one this run took is not read)",
    "a-row-save": "{func}:{lines:join=, } ({tables:join=, }){takes}{ways}",
    "a-row-save-lines": "{func}:{lines:join=, } ({tables:join=, }; the lines this run passed are not read){takes}{ways}",
    # P87a: a statement stored to run later (the map's X)
    "a-row-save-stored": "{func}:{lines:join=, } ({tables:join=, }; the statement stored in {deferred}, {run}{passed}){takes}{ways}",
    "save-run-by": "run by {runners:join= or }",
    "save-run-by-not-read": "its runner not read",
    "save-lines-not-read": "; the lines this run passed are not read",
    "save-takes-changed": ", where the arm's value changed the column (it writes the changed fields)",
    "save-takes-either": ", all the fields or the changed ones by run",
    "save-takes-unread": ", which fields it takes not read",
    "save-by-a-way": ", the object {way} via {via}",
    "save-by-ways": ", the object reaching it by {n} ways, the shortest {way} via {via}",
    "saves-dropping": "; {saves:join=, } take(s) the field back out before writing",
    "saves-all-drop": "; the writes persisting its object ({saves:join=, }) take the field back out: none writes its column (KNOWN_ISSUES.md K41)",
    "saves-open": "; {n} way(s) of the object not followed (as {first})",
    # P80: the rows of the object a stay waited on, as answered (rerun.Rerun._hop_rows_said)
    "hop-row-read": ("{cls}{ident} ({table}), the object it waited on, as last written: {times:join=, }; "
                     "{states:join=, }; in the stay ({since} .. {until}) the longest wait was from {from} to {to} "
                     "({wait}){outside}{unread} (P80)"),
    # P80's rest: both ends of that wait written by requests alone (rerun._outside_wait)
    "hop-wait-outside": ": both its ends are written only by requests ({routes:join=, }), so the wait is the outside's",
    "hop-no-row-read": "no {cls} row holds it in {tables:join=, }{unread} (P80)",
    "hop-tables-not-read": "; of its tables, {tables}",
    # P55's shape (walk w6's W6-a): a pass whose turn of a loop did not end (rerun.Rerun._turn_unended)
    "turn-did-not-end": ("the exits it may have left by ({exits:join=, }) end no turn of the loop at {loop}; that turn's "
                         "other exits are excluded above, and every way it falls off prints {ends:join=, }, none of which "
                         "is in its run (its last record at {last}): its turn did not end -- an exception no handler of "
                         "it caught, or its process stopped{calls} (P55)"),
    "turn-calls-unrun": "; the call(s) every such way makes ({calls:join=, }) did not run",
    "every-turn-unended": "every pass ({n}) of {func} on the row ran none of its arms and did not end its turn: {turns:join=; }; none of them moved the value (P55)",
    # P87: saves the map marks as not running on their way (959abb7's RowSave.ruled_out / ruled_out_at)
    "saves-ruled-out": "; ruled out on the object's way: {saves:join=, } (P87)",
    # P1's value-free way (walk w6's W6-b, w7's q4): an arm whose every pass records a history row, none in the stay
    "history-shows-no-write": ("every pass of its arm(s) {arms:join=, } records the row's history after it ({calls:join=, })"
                               "{persisted}{landed}{together}{changed}, and the history{kept} holds no row from the stay's start ({since}) to {end} ({moved}): "
                               "it did not write the row in the stay{given}{back} (P1)"),
    # Q5: an arm writing back what its pass read of the row
    "history-reads-back": ("; {arms:join=, } write(s) back what its pass read of the row, which in this stay is the "
                           "held value (Q5)"),
    # P170: some arm writes a value known at run time, recorded where it changed the value
    "history-shows-no-move": ("every pass of its arm(s) {arms:join=, } that changed the value records the row's history "
                              "after it ({calls:join=, }){persisted}{landed}{together}{changed}, and the history{kept} holds no row "
                              "from the "
                              "stay's start ({since}) to {end} ({moved}): it moved no row in the stay{given} -- a pass of "
                              "{same:join=, } writes a value known at run time, the stay's own, which moves nothing, or "
                              "another, which it records{back} (P1, P170)"),
    "history-kept": ", kept from {start} to {end},",
    # P162 (the map's HR-c): an arm keeping its value on the object it was handed
    "history-kept-persisted": (" -- its value kept on the object it was handed, which only {writes:join=, } persist, by "
                               "the sorts the value passes, each recording it (P162)"),
    "history-written-if-changed": (" where the value changed ({tests:join=; }), as a write of another value than the row "
                                   "held changes it (P90)"),
    "history-recorded-where-landed": " where its write changed the row",
    # P186 (the map's taken_with): calls each made on some ways, one of them on each way of the pass
    "history-recorded-together": (" -- one of them on each way of the pass holding the object, the ways parting at "
                                  "{tests:join=; } (P186)"),
    "history-written-given": ", given {tests:join=; }",
    # P167 (d) (walk w35 b-3): a mover with no arm of its own whose every writer reached is closed
    "mover-not-needed-its-writers-closed": ("not needed: {mover} has no arm of its own, and every writer its reach reaches "
                                            "is closed -- {writers:join=, } -- so no pass of it moved the row but through "
                                            "them ({stop}) (P167)"),
    # P161 (walk w34 a): the I-2 callers of a mover whose arms writing another value left no history row in the stay
    "callers-history-held": ("its arm(s) writing another value wrote no row in the stay ({history}): a caller branch its "
                             "records do not read ends on that (P161)"),
    # P166 (u41 Q9 (4)): a mover's branch closed by P1 at the movers' fork
    # P185 (walk-w43 4): a mover that moved nothing in the stay, and the reading of why its passes did not take it
    "mover-did-not-move-it-and-why": ("{mover} did not move the row in the stay -- {held} -- and why its passes did not "
                                      "take it is read over the span its reading names, the rest of the stay not read for "
                                      "why: {why} (P185)"),
    "its-writers-ruled-out": "it has no arm of its own, and every writer its reach reaches did not: {writers:join=, }",
    # P166 (c): P1's reading as P1 says it -- no row written, or (P170) none moved
    "mover-closed-by-history": "{mover}: {history}; what stopped its branch is not needed ({stop}) (P166)",
    # walk w34 e (u40 Q9 (c)): a caller branch of the mover that moved the row, beside the one that read the move
    # P155 (walk w34 d): H2's birth arms on the birth row alone
    # P155 (a) with P94: a birth arm writing its clock, the birth row not at the value's time
    "birth-clock-apart": ("as a birth it wrote at the row's birth row alone, which is not within the slack of {at}: it did "
                          "not write the value (P155, P94)"),
    "births-at-the-birth-row": ("each writes as the row is made (P43's birth), so at the row's birth row alone: off "
                                "{n} later row pair(s) (P155)"),
    "caller-not-needed-the-move-read": ("not needed: the pass that moved the row is read in branch(es) {by:join=, } "
                                        "with positive evidence, and one run comes in by one caller's way ({stop})"),
    "caller-closed-by-history": ("{caller} (calling at {lines}) is not read on the row, but {mover}'s arm(s) "
                                 "{arms:join=, } writing another value wrote no row in the stay, whatever it handed "
                                 "{mover}: each records the row's history ({calls:join=, }){persisted}, and the history "
                                 "holds no "
                                 "row from {since} to {moved}{given}{back} (P1, P161)"),
    # P95: a caller's test on the way to its call into a mover that did not run, read off the value its callee printed
    "caller-judged": ("{caller} calls {mover} (at {calls:join=, }) only where `{test}` ({test_line}), {name} being what "
                      "{callee} gives, printed at {print} ({expression}) (the map's GuardFrom): of its {n} run(s) of "
                      "the key in the window{held}{opened}{unread}{silent}; {tie}{others} (P95)"),
    "judged-held": ", {n} printed a value the test is false on ({values:join=; }), so the call was not made after them",
    "judged-opened": ", {n} printed a value the test is not false on ({values:join=; }): the call's way was open then",
    "judged-unread": ", {n} printed a value not read ({spans:join=, })",
    "judged-silent": ", {n} did not print it: a way the print is not on ({ways:join=, }), not read",
    "turn-tie": "each run is the turn of the loop at {loop} that holds the call, as the map's TurnRun says{guarded}",
    "turn-tie-guarded": ", and the call at {calls:join=, } hands the turn's own target: no other turn hands it the key",
    "turn-tie-no-loop": "neither call is in a loop: a pass makes each once",
    "turn-tie-apart": "the loop at {loop} holds one of the calls (at {at}) and not the other: which pass made which is not read",
    "turn-tie-missing": "the map does not tie a run of the call at {at} to a turn of the loop at {loop} (no TurnRun): that a run is the turn holding the call is not read",
    "turn-tie-not-read": "the call at {at} is not read: that a run is the pass holding the call is not read",
    "judged-other-doors": "; the callee's way is entered from elsewhere too ({others:join=, }): a run may be theirs",
    "for-a-caller-s-judgment": "for {callee}'s print at {line}, what {caller}'s test `{test}` ({test_line}) reads",
    # P98: no reading of the map wrote the row; the value the row was made with came in from outside the corpus
    "came-in-from-outside": ("{attr} came in from outside the corpus: {maker} made the row{birth} from its {param}, the object "
                             "built at {built} and handed on by {route:join= -> }, which {stores:join=, } filled with "
                             "every attribute (by {via:join= -> }) from what came in by {outside:join=; }{off}{parts}; "
                             "no reading of the map writes it on the way (P98)"),
    # P98b: the object came in by several ways of the map's, said together
    "came-in-from-outside-by-ways": ("{attr} came in from outside the corpus: {maker} made the row{birth} from its {param}, "
                                     "the object built at {built} and handed on by {routes:join= or by } (which way the "
                                     "run took is not read), which {stores:join=, } filled with every attribute (by "
                                     "{via:join= -> }) from what came in by {outside:join=; }{off}{parts}; no reading of the "
                                     "map writes it on the way (P98)"),
    "came-in-birth": " (its first status row {status!r} at {time} on {host})",
    "came-in-off": "; not by {stores:join=, }, a literal other than the row's value",
    "came-in-parts": "; with the fill's own part, a literal through an operator at {parts:join=, }",
    # P93: a caller handing the mover only objects filled from rows a select picked, which the select could not pick
    # G-5: a caller whose calls hand a parameter the moving run printed only other literals
    "not-the-caller-of-the-moving-run": "{caller} at {lines}: not the caller of the run that moved it: {why} (G-5)",
    # P188 (b): L4's END, the callers G-5 leaves of the run that took the row
    "took-it-called-by": " -- that pass called by {callers:join=, } ({gone:join=; }) (P188)",
    "handed-rows-refuse": ("{caller} at {lines}: not the caller of a pass on the row: its call hands {mover} only "
                           "objects filled from rows picked by {ties:join=; } (P93)"),
    "handed-rows-select": ("{element}{expression} at {at}, the rows of {select} (via {via:join=, }), which asks {subject} in "
                           "{values}: {why} -- the select never took the row, whatever the fill ({fill:join=, }) read "
                           "of it later"),
    "every-caller-excluded": ("no caller of {mover} the map lists ran it on the row: each of the {n} was excluded "
                              "({callers:join=; })"),
    "every-caller-hands-other-rows": ("no caller of {mover} the map lists hands it the row: each of the {n} hands only "
                                      "objects of rows a select could not pick (P93)"),
    "saves-all-ruled-out": "; every write the map names as persisting its object is ruled out on its way ({saves:join=, }): the write that saved it is not read (P87){open}",
    "failure-caught-not-read": "; its statement's failure is caught in {fn} (except at {line}) and the call returns: that it "
                               "wrote is not read (KNOWN_ISSUES.md K41)",
    "the-answer-to-holding-the-column-s": "the answer to {ask!r} holding the column(s) {lacking} (it holds {held}; run the SQL above)",
    "the-answers-to-in-the-rows-file": "the answers to {asks} in the rows file",
    "the-client-builds": "the client {inner_rel} builds",
    "the-counts-place-every-job": "the counts to place every job in or out of {at_call} (they leave {unplaced}, partly in them by its jobStatus)",
    "the-container-is-drawn-from": "the container {fg_operand} is drawn from",
    "the-frame-s-source-line-matches-the": "the frame's source line matches the corpus",
    "the-if-whose-test-is": "the if whose test is {guard!r}",
    "the-implicit-else-of": "the implicit else of {i_lineno}",
    "the-job-rows-read-at-the-counts": "the job rows read at the counts' moment ({tables_at}; they were read at {rows_at})",
    "the-job-rows-read-from-the-counts": "the job rows read at or after the counts' moment ({tables_at}; they were read up to {rows_at})",
    "the-job-rows-to-hold-the-row": "the job rows to hold the {n_held} row(s) the counts put in {at_call} (they hold {n_open_rows})",
    "the-key-set-the-walk-gives-consistent": "the key set the walk gives, consistent with the exception",
    "the-loop-that-binds": "the loop that binds {make_first_arg}",
    "the-make-call-of-the-object": "the make call of the object",
    "the-map-s-answer-to-what-moves": "the map's answer to what moves the value on",
    "the-map-s-condition-trees-and-routes": "the map's condition trees and routes of calls (R2, 2079b2a and later)",
    "the-map-s-prints-of-a-statement": "the map's prints of a statement and their cut (printed_by, sqltext.cut and unfilled; R2, 2079b2a and later)",
    "the-object-s-life-to-ask-over": "the object's life, to ask {names} over: {life_why}",
    "the-object-the-exception-names-seen-earlier": "the object the exception names, seen earlier in the run",
    "the-outside-says-the-object-is-missing": "the outside says the object is missing",
    "the-rebuilt-inputs-raise-what-the-log": "the rebuilt inputs raise what the log shows",
    "the-row-itself-once-in-its-own": "the row itself, once, in its own group of those that held {miss_observed!r} at the move under the call's WHERE (the answer counts it {fact} time(s) there, {fact_2} in all; the terms read on the row as it is now: {fact_3})",
    "the-rows-file-s-row-of-its": 'the rows file\'s row of {cls} (its "classes" say which row is which class)',
    "the-rows-returned-in-each-pass-the": "the rows {callee} returned in each pass (the rows file has none)",
    "the-job-rows-held-in-part": "every job of the key not final at the first pass {first} (the rows file holds {tables:join=, } in part: P115)",
    "the-run-of-at": "the run of {candidate_func} at {when}",
    "the-run-s-value-of-every-bind": "the run's value of every bind of the call's WHERE (not written in: {unfilled})",
    "the-same-guards-against-the-arms-in": "the same guards against the arms in every pass",
    "the-statement-at": "the statement at {frame_func}:{frame_line}",
    "the-statement-that-moved-the-value-on": "the statement that moved the value on returns the first rows of an order",
    "the-statuslog-read-after-the-last-pass": "the statuslog read after the last pass ({after}; it was read at {as_of})",
    "the-tables-read-after-the-last-pass": "the tables read after the last pass ({after}; they were read at {tables_at})",
    "the-tables-rows-of-the-key-by": "the tables' rows of the key by table and jobStatus at one moment (the rows file has no counts)",
    "the-time-the-counts-were-read-their": "the time the counts were read (their as_of), to name the jobs in the tables then",
    "the-time-the-statuslog-was-read-its": "the time the statuslog was read (its as_of), to say the value had not moved by then",
    "the-value-of-a-field-of-the": "the value of {what} (a field of the {fact} row: {why})",
    "the-value-of-arm-wrote-in-every": "the value of {name} arm {arm_line} wrote in every pass: a row after it in its block that prints it, nothing binding {name_2} between",
    "the-whole-traceback-of-the-search-cut": "the whole traceback of {record_span} (the search cut it after 200 lines)",
    "what-arm-wrote-yet-the-value-stayed": "what arm {arm_line} wrote, yet the value stayed {observed!r}: one value known at run time (it writes {arm_outcomes})",
    "what-is-computed-from-in-the-walk": "what {expr} is computed from, in the walk",
    "when-the-row-was-made-for-the": "when the row was made, for the birth {names} (its creation column, attr_time.creation_of)",
    "which-candidate-ran": "which candidate ran",
    "which-way-it-went": "which way it went",
    "which-way-pass-went": "which way pass {n} went",
    "why-took-it-only-at-and-it": "why {name} took it only at {q_moved}: {where} {held}, and it returns no first rows of an order (not read)",
    "written-last-by-which-the-data-does": "{subject}={value!r} written last by {who}, which the data does not decide: {listed:join=; }{others} (KNOWN_ISSUES.md K38)",
    "written-last-by-the-one-arm-left": "{subject}={value!r} written last by the one arm left, the others excluded: {listed:join=; }{others} (KNOWN_ISSUES.md K38)",
    # a mover's premises (judgement 3): prints_naming, every_log_asked, _searched_whole
    "prints-no-key-column": "the rows file says no column of the row holds the key",
    "prints-no-arm-of-its-own": "no arm of its own: what it calls prints, if anything",
    "prints-no-line-before": "no line runs before the arm(s) at {lines} on every path",
    "prints-a-key-not-shown-the-row-s": "the lines before the arm(s) at {lines} print a hole of {columns} the map does not show is the written row's ({why}): not known",
    "prints-read-whole-none-names": "the lines before the arm(s) at {lines} were read whole and none names the written row's {columns}: a search by the key cannot show a run absent",
    "prints-not-read-before": "the map did not read the lines before [{unread:rjoin=, }]",
    "line-hole": "{line}: {hole}",
    "prints-not-known-named": "no line before the arm(s) at {lines} is known to name the written row's {columns}: the map did not read their names whole (KNOWN_ISSUES.md K19)",
    "prints-name-the-key": "a line before every arm at {lines} names the written row's {columns}",
    "logs-the-maps-reading": "the logs are the map's reading's, not where it places the prints (ROWS_FROM)",
    "logs-no-prints-of-its-own": "the map has no prints of its own for it",
    "logs-placed-by": "the map places some of its prints by {bases}, not by their logger: where they land is not known whole",
    "logs-in-no-file": "the map places its prints in no file",
    "logs-not-asked": "not asked: {missing}",
    "logs-every-file-asked": "every file the map places its prints in was asked: {files}",
    "window-no-log-asked": "no log was asked",
    "window-door-over-files": "the door over files does not say what of the window a file holds",
    "window-not-searched-all": "{logs:join=, } not searched all the window",
    "window-asks-not-answered": "{n} ask(s) not answered yet",
    "window-searched-from-only": "searched from {start} only",
    "window-searched": "{start} .. {end} searched in {to_hand}, none of it unsearched",
    "window-not-asked": "not asked",
    # a mover's gaps, in the map's words
    "map-could-not-read-all": "the map could not read all of it ({gaps:gap_texts})",
    # a mover's reasons (S1 / L2)
    "births": "{births:join=, }",
    "birth-by-at": "{by} at {at}",
    "birth-by": "{by}",
    "births-not-arms": "its writes at {made} make the row (births: {births}): not arms (KNOWN_ISSUES.md K29)",
    "kept-def-not-found": "its def is not found",
    "kept-calls-into": "it calls into {reached}",
    "kept-may-call-into": "it may call into {cut}, whose callers the map lists only in part",
    "kept-hands-rows-on": "it hands its rows on",
    "kept-rows-hidden": "the map could not read where all its rows go",
    "kept-nothing-reached": "no call it makes reaches a writer of another value within the two hops the map lists, and a write further down is not seen (KNOWN_ISSUES.md K14)",
    "no-arm-kept": "no arm of its own, kept: {kept:join=; }",
    "no-arm-through-ruled-out": ("{was}, and no arm of its own: it moves the value only through what it calls or hands "
                                 "its rows to, and every mover with an arm of its own ({armed}) is ruled out above, so "
                                 "it is too (P189)"),
    "reach-own-arms": "reach: its def holds an arm moving it off by the map's junctions {own_arms}, though S1 counts none: kept",
    "reach-reaches-writers": "reach: reaches {n} writer(s) of another value: {names}",
    "reach-left-open": "reach: reaches no write of another value, but {holes} call(s) on the way are left open, e.g. {first_holes}",
    "reach-rows-hidden": "reach: reaches no write of another value and leaves nothing open, but the map could not read where all its rows go: kept",
    "reach-closed-by-name": "; {n} call(s) closed by name, e.g. {first_closed}",
    "reach-dropped": "no arm of its own, and reaches no write of another value with nothing left open (closure {closure}; assuming {assumptions}{closed}): dropped",
    "its-waker": "not a mover, but it writes {writes:join=; } for rows selected at the value, which {movers:join=, } asks: its waker (the map's wakers; KNOWN_ISSUES.md K39)",
    "writes-at": "{writes} at {line}",
    "rows-select-reach-none": "the rows {selects:join=, } select(s) reach none of its arms {arms}: the map names each one's row by a key they do not fill",
    "reach-writes-no-other-by-key": "{whose}, and the reach from it, those arms left out, writes no other value with nothing left open (closure {closure}; assuming {assumptions}): a writer that takes a row by its key (KNOWN_ISSUES.md K16)",
    "kept-by-reach": "{whose}; kept: {said}",
    "the-reach-was-not-asked": "the reach was not asked",
    "refused-at-the-moment-read": "refused at the moment read, one moment of the window: not dropped",
    "prints-nothing-not-followed": "{n} arm(s) that write another value {arms}; the map has no prints of its own for it, so no run in a log is its own: not followed (KNOWN_ISSUES.md K25)",
    "over-the-whole-window": " over the whole window",
    "from-the-last-part-by-key": " from {start}, the window's last part, which alone is asked of a writer that takes a row by its key (KNOWN_ISSUES.md K16)",
    # bundle G, G-3: the stay's start, where a writer taking the row by its key may have run as the call that began it did
    "the-stay-s-start-by-key": "from {start} to {end}, the stay's start, where a writer taking the row by its key may have run as the call that began the stay did (G-3)",
    "unkeyed-selector-read-by-its-terms": ("its runs' marks hold no key: it prints the key only where it takes the row, "
                                           "so no run of the key is no sign it did not run; what its selection "
                                           "waits on is read instead (P32)"),
    # P9's rest: a caller's loop turns on the row's combination, read by the line every turn prints
    "combination-turns-asked": ("the lines of the {n} prints of {where}, by the text each begins with, for its turns on "
                                "the row's combination (kept where {compared:join=, } hold the row's; not compared: "
                                "{unheld:join=, }) (P9)"),
    "combination-columns": ("{compared:join=, } the row's, the columns the row held all the stay; not compared, the "
                            "row's value after the move not being the stay's: {unheld:join=, }"),
    # P117: a stuck value's mover handed rows by a statement not settled then, its caller's turns read over the stay
    "stuck-turns-read": ("no pass of it is on the row and {caller}'s statement handing it rows is not settled then: "
                         "{caller}'s turns on the row's combination from {start} to {end} are read (P117)"),
    "stuck-turns-not-read": "{caller}'s turns on the row's combination are not read here, as said above (P117)",
    # P188 (a): a mover P1 rules out, its caller's turns read beside it, no branch of them
    "stuck-turns-beside": ("{caller}'s turns on the row's combination from {start} to {end}, read beside the history: "
                           "why it did not hand it the row by its call at {calls:join=, } (P188)"),
    "combination-turns": ("P9: {where} turned on the row's combination by {head} ({cols}) {n} time(s) from {first} "
                          "to {last} on {machines:join=, }, the longest gap "
                          "between turns {gap}: {groups:join=; }; premise: one run of {caller} at a time on a machine, "
                          "its lines in the file's order (not read)"),
    "combination-turn-group": "{n} turn(s) from {first} to {last} printed {printed}, and {way}{later:join=}",
    "combination-turn-went-on": "went on to the call at {calls:join=, } ({ways:join=, })",
    "combination-turn-ended": "ended ({ways:join=, })",
    "combination-turn-not-read": ("the rest is not read: no next turn's line follows in its file, and what it printed "
                                  "after {head} ends no one way"),
    "combination-aggregate-beyond": ("; {line}'s {expression}, {fn} of {column} over the combination, printed {value}, "
                                     "{side} than the row's own {own}: a row of the combination held a {side} one{unless}"),
    "combination-aggregate-other-source": (", if the combination is one {sites:join=, } gave: the hole has another "
                                           "source too ({others:join=, }), whose value is no such aggregate"),
    "combination-turns-each-left-before-the-call": ("{turns}; each turn left before the call at {calls:join=, } {until}; "
                                                    "the selection at {line} returns the row from {turn}, and the first "
                                                    "turn on it came {after} after (P9)"),
    "combination-until-the-last": "until the one at {last}, which went on to it",
    # P182: no one aggregate selection; the caller's cycles in the window, each begun by its mark, read instead
    "combination-cycles-asked": "the lines of {where}'s cycle mark {mark} over the window, for its cycles (P182)",
    "combination-every-cycle-turned": ("{caller}'s {n} cycle(s) in the window from {first} to {last} on "
                                       "{machines:join=, }, each begun by {mark} '{text}' (on every way to a turn, under "
                                       "no test), each turned on the row's combination before the next: every cycle "
                                       "took the row, the first {after} after the window's start {start} (P182)"),
    "combination-cycles-unturned": ("{k} of {caller}'s {n} cycle(s) begun by {mark} '{text}' in the window printed no "
                                    "turn on the row's combination before the next ({at:join=, }): the row not in "
                                    "their selection, or the cycle ended before the loop -- not told apart (P182)"),
    "combination-no-cycle-in-window": ("no line of {caller}'s cycle mark {mark} '{text}' from {start} to {end}: no "
                                       "cycle read (P182)"),
    "combination-cycles-not-each": "{none}, and its cycles in the window do not each turn on it (said above)",
    "combination-turns-each-cycle-turned": ("{turns}; each turn left before the call at {calls:join=, } {until}; "
                                            "{cycles} (P9)"),
    # P89 (the investigator's u24 W20): turns read, the branch not ended by them
    "combination-turns-unanchored": ("{caller}'s {n} turn(s) on the row's combination from {first} to {last} are read "
                                     "(said above), and do not end the branch: {why} (P9)"),
    "combination-no-one-selection": "{n} selection(s) of aggregate rows by {caller} in the map, so when it began to return the row is not read",
    "combination-first-turn-unfollowed": "the first turn is not read to follow the selection at {line} beginning to return the row ({turn})",
    "combination-turns-unread": "a turn's way out is not read",
    "combination-turns-went-on-else": "the turns going on to the call are not the last one alone ({went:join=, })",
    "combination-turns-went-on-stuck": "a turn went on to the call ({went:join=, }) though the value stayed",
    "combination-to-the-window-end": "to the window's end {end}",
    "did-not-run-judgement-3": "no run of its own found in {to_hand}{over}: it did not run (judgement 3)",
    "no-run-found-not-ruled-out": "no run of its own found in {to_hand}{over}: not followed, though not ruled out (KNOWN_ISSUES.md K19)",
    # a mover's reasons (MT, L2)
    "statement-kind": "{where} {kind}{holds}",
    "holds-for-the-row": ", holds for the row {spans}",
    "all-the-window": "all the window",
    "spans-from-to": "{spans:join=, }",
    "from-to": "from {a} to {b}",
    "writes-refuse-a-row": "its writes of another value refuse a row holding {observed!r}: {arms:join=; }",
    "not-reached-from-the-value-s-reads": "no read of {observed!r}'s rows reaches it ({reads:join=, }); only reads of other values do, and no API endpoint: not a mover off {observed!r} (M2)",
    "writes-only-on-a-row-holding": "{line} writes {outcome} only on a row holding {column} in {values}",
    "statements-refused": "{said:join=; }",
    "no-arm-through-calls": "no arm of its own: it writes, if at all, through what it calls (KNOWN_ISSUES.md K14)",
    "taken-by-its-key": "its write requires the value: taken by its key (KNOWN_ISSUES.md K15)",
    "asks-rows-by-run-time-value": "{where} asks rows by a value known at run time ({keys:join=, }): never surely true",
    "not-compared": "{where}: {subject} not compared ({why})",
    "after-only-why": "written at the move or later; its row here holds only the value after",
    "after-only-before-why": "written at the move or later; its row here holds only the value after, and the map does not settle it at {value!r}: {why:join=; }",
    "before-no-start": "no arm writing the value is read",
    "before-written-without": "{arms:join=, } write the value without writing it the time they run",
    "before-may-be-written": "{arms:join=, } may write it while the value holds",
    "born-only-held": "{subject} read from the row after the move: every arm writing it makes the row ({arms:join=, }), so it held that value all the stay",
    "written-only-before-held": "{subject} read from the row after the move: no arm writing it lands on the row from {since} to the reading -- its key's selections return no row of the object, or the writes persisting what it sets take the row in other states: {arms:join=; } (I-4, K-4b), so it held that value from then on",
    "held-before": "{subject} read as {value} all the stay:the time of the statuslog row of {observed!r}, to within the pass of {starts:join=, } that wrote both; {out} other line(s) writing it left out{premises:join=}",
    # Q1 part 1: a time column read over the stay from the records (rerun._timeline)
    "for-the-column-s-writes": "for the writes of {where} over {start} .. {end}",
    # S-3: a tested name's value, read off its callee's print inside the pass (rerun._callee_print)
    "for-a-callee-s-print": "for {callee}'s print at {line} of what its call at {at} gives, inside the pass {first} .. {last}",
    "false-on-the-values-read": "{fn_name}'s test at {line} was false in every pass ({n}) on the values read, by {parts:rjoin=, }{whatever}: the arms were kept off there; why those values were what they were is not read here{aside}",
    "whatever-they-held": ", whatever {unread:rjoin=, } held",
    # P168 (u41 Q9 (4)): S4's guard decided on the row's own history column, which the stay held
    "false-on-the-row-s-own-value": "{fn_name}'s test at {line} was false in every pass ({n}) on the values read, by "
                                    "{parts:rjoin=, }{whatever}: {name} is the row's own {subject} at the pass's select, "
                                    "read by its key at {sites:join=, }, and the stay held {value!r} -- the stay's own "
                                    "value kept the arms off there (P168){aside}",
    # P53's rest: every pass that ran no arm handed the key at once to a function that writes only the observed value
    "rewrote-the-observed-value": "every pass ({n}) of {fn_name} ran none of its arms, and on the key printed {rows:join=, } and then called {callees:join=, } at {calls:join=, }, which writes only {observed!r} (S1): {kept}{under}{why}",
    "kept-or-refused": "it kept the value, or its call refused the row",
    # P14 (i): the callee's precondition bind filled on the call's route (the map's AX)
    "its-call-refused-the-row": ("its call refused the row: {callee}'s write at {line} needs {term}, and the call's route "
                                 "hands {bind} {value} (at {at}, the map's row_precondition_binds), while the row held "
                                 "{observed!r}"),
    # P14 (the map's L): the tests on the way to the call each pass made, as the map writes the call's path condition
    "call-runs-under": "; the call at {line} runs only where each of these holds (the map's ReachCall.conditions): {conditions:join=, }",
    "why-the-way-not-read": "; why it took that way is not read here",
    # P14: why a pass took the way to its keyed print, read off the other prints of the same loop turn
    "turn-reasons": ("; why it took that way, by the other prints of its turn of the loop at {loop} (the turn's "
                     "{hole}, a value of {columns:join=/}, and {values}) (P14): {prints:join=; }{over}"),
    # P107: the turn's prints over the whole stay, line by line, where a keeping way prints no key (P106's kept)
    "turn-lines-over-the-stay": ("; over the stay ({start} .. {end}), by its lines on every machine, not by pass (P107): "
                                 "{prints:join=; }{after:join=}{kept}"),
    "turn-lines-seen": "{line} in {n} line(s) from {first} to {last} ({ranges:join=, })",
    "turn-lines-after": "; after the last {line} ({last}): {other} in {n} line(s) from {first} ({ranges:join=, })",
    "turn-lines-asked": ("; over the stay ({start} .. {end}) its lines are asked of the logs by the turn's value ({n} "
                         "ask(s) kept for a records round) (P107)"),
    "for-a-turn-s-lines-over-the-stay": "for {func}'s turn prints {prints:join=, } over the stay, by the turn's {hole} alone (P107)",
    "turn-print-seen": "{line} in {n} of the {of} passes ({ranges:join=, })",
    "turn-print-none": "{line} in none of them",
    # P102: a later pass that did not take the row read as the reached write having run
    "a-later-pass-read-the-write-as-run": ("{n} pass(es) after {old}, the first on {machine} from {first}, did not take "
                                           "the row, where on the value before the write at {at} by {arms:join=/} "
                                           "(reached: {where} on {machine_w}) the statement was not surely false then: "
                                           "that write is read as run, though no print shows it ran -- it is the one "
                                           "write of the column a print reached there, and it alone puts the turn "
                                           "between the passes that did not take the row and the one that did (P102) "
                                           "-- so the statement was surely false for the row to {turn}, and the pass "
                                           "from {took} took it; premises: no other write of the column there (the "
                                           "arms named as having not written it), and its other terms held at those "
                                           "passes as at the take"),
    "turn-prints-asked": ("; why it took that way is in the other prints of its turn of the loop at {loop} "
                          "({prints:join=, }), which hold the turn's {hole} (a value of {columns:join=/}) and "
                          "{values}, not the key: asked of the logs by it ({n} ask(s) kept for a records round) (P14){over}"),
    "for-a-turn-s-prints": "for {func}'s prints {prints} in the turn of its print at {line}, by its hole {hole}",
    # P50: every pass's exit read off the test holding it, on what the pass printed before it
    "left-by-an-exit-on-the-values-read": "every pass ({n}) of {fn_name} left by {exits:join=, }, its test {tests:join=; } on the values it printed before it, and each exit keeps a pass from the arms {arms:join=, } (the map's ExitKeeps): no arm was come to; why those values were what they were is not read here",
    "timeline-read": "{subject} over the stay ({start} .. {end}) and the {slack} min before it, from the records: {writes}{rowvalue}{confirmed}{witnessed}{tied}{notrun}{absent}{opens}{quiet:join=}{begun:join=}{stood:join=}{stood_pass:join=}",
    # P81: a write its callers' own later writes of the column cannot undo, the row holding the stay's value
    "timeline-stood": "; the write at {at} by {arm} stood as far as its callers go: they ({callers:join=, }) write the column again only by {rewrites:join=, }, whose row preconditions take {status} in [{takes:join=, }], not {observed} (P81)",
    # P81b: the pass of a caller that made a stood write, its turn on the row on the write's machine
    "timeline-stood-pass": ("; the write at {at}'s pass of {caller} (calling at {lines}), its turn on the row on {machine} "
                            "from {first} to {last}: {settled}"),
    "timeline-stood-pass-settles": "its prints settle {names:join=; } (P81)",
    "timeline-stood-pass-settles-none": "its prints settle none of its guard names the map reads back to literals (P81)",
    "timeline-stood-pass-call": ("its prints settle {names:join=; } (P81), so the calls at {off:join=, } did not run in "
                                 "it, the test holding each taking the other side: the write's call is {call}'s (P149)"),
    "timeline-stood-pass-calls": ("its prints settle {names:join=; } (P81), so the calls at {off:join=, } did not run "
                                  "in it, the test holding each taking the other side (P149)"),
    "timeline-stood-pass-asked": ("; the write at {at}'s pass of {caller} (calling at {lines}): its turns on the row "
                                  "asked on {machine} from {start} to {end} ({n} ask(s) kept for a records round) (P81)"),
    "timeline-stood-pass-none": ("; the write at {at}'s pass of {caller} (calling at {lines}): no turn of it on the row "
                                 "begun on {machine} from {start} to the write{holes} (P81)"),
    "for-the-stood-write-s-pass": ("for the turns of {caller} (calling at {lines}) on the row on {machine}, from {start} to "
                                   "{end}, around the write at {at} (P81)"),
    # K-2 (a): a reached write read as run, its statement's status value the statuslog shows then
    "timeline-confirmed": "; read as run, the statuslog showing their statement's own status value then: {writes:join=; }",
    "timeline-confirmed-write": "{at} by {arm} ({by} writes {value} {statement}; the statuslog's row at {then})",
    # K-3 (b): a write whose clock a later print of the column's value is, read as run, the value held to the print
    "timeline-witnessed": "; read as run, a later print showing the value it wrote: {writes:join=; }",
    "timeline-witnessed-write": "{at} by {arms:join= or } (its clock then is {value}, which {where} on {machine} printed as the row's at {printed}: none wrote it between)",
    # K-3 (c): a write whose statement's write of another column of the row a later print shows run
    "timeline-tied": "; read as run, its statement's write of another column of the row shown run by a later print: {writes:join=; }",
    "timeline-tied-write": "{at} by {arm} (its statement writes {column} by {arms:join=/}, {value} then, which {where} on {machine} printed at {printed})",
    "timeline-quiet": "; {arms:join=, } did not write it from {since} to {until}: their statements write {column} too, which a print shows held its value then",
    # K-2 (b): a reached write whose key's selection takes other states than the row's then
    "its-selection-takes-other-states": "its key's selection {site} takes {takes:join=, } only, the statuslog holding {state} then",
    "timeline-begun-off-prior": "; not begun by {arms:join=, }, whose row preconditions take another status than {prior}, the row's before the stay (P1)",
    "timeline-begun-off-rows": "; not begun by {arms:join=; } (P1)",
    "begun-off-by-rows": "{arm}, whose {param} comes only from the rows {selects:join=, }{stopped}",
    "object-rows-select": "{select}{via} picks, which ask the status in {values}: {why}",
    "object-rows-via": " (through {site}, which reads them by the key those return)",
    "object-rows-stopped": " (premise: no other way, though the map stops on {stops:join=; })",
    "timeline-begun-landed": ("; not begun by {arms:join=, } on their own: each writes the value on an object those "
                              "statements of its callers put in the row (the map's HistoryPair.lands), read as theirs (P1)"),
    "timeline-begun-by": "; the stay begun by {arms:join=, } (the other arms writing the value shown not to then, judgement 3)",
    "timeline-begun-unread": "; {arms:join=, }, which may have begun the stay, print nothing naming the row as it began, while another arm that may have does",
    "timeline-begun-runtime": "; {arms:join=, }, writing the status from a value known only at run time, printed the row as the stay began: read as having written the value seen (a premise)",
    "timeline-begun-runtime-premise": "; that reads the {n} arm(s) writing the status from a value known only at run time, of which no write naming the row was read as it began, as not having begun it (a premise)",
    "none-began-the-stay": "none of {arms:join=, } began the stay (they print nothing naming the row as it began, while another arm that may have does)",
    "timeline-writes": "written at {writes:join=; }",
    "timeline-no-write": "no write of it read",
    "timeline-write": "{at} by {arms:join=/} ({how}: {where} on {machine}{before})",
    # bundle F, F-5: the row's birth, at its creation column's value
    "timeline-birth-write": "{at} by {arms:join=/} ({how}: the row's birth, at {where}{before})",
    "timeline-before-the-stay": ", before the stay",
    "timeline-absent": "; shown not written by {arms:join=, } (judgement 3)",
    "timeline-row-value": "; the row's value {value}, read at {as_of}, was last written at {at} by {arms:join= or } ({how}){apart}, none writing it since",
    "timeline-row-value-clock": "each writes the clock with one offset",
    # K-1: a column whose arms write other values too, its value matched to the write the records show
    "timeline-row-value-matched": "its clock then, the write the records show; an arm writing the clock later would hold a later time, and {named:join=, } (writing another value) named as having not written it again",
    "timeline-row-value-matched-clock": "its clock then, the write the records show; an arm writing the clock later would hold a later time",
    # bundle F, F-3: a writer M3(a)-1 left out of the stay is not the row value's
    "timeline-row-value-apart": "; not {apart:join=, or }, left out of the stay",
    "timeline-not-run": "; read as not run in their pass: {writes:join=; }",
    # K-3 (e): a write its pass does not reach, as the judge reads a run (rule 4)
    "its-must-rows-not-in-the-pass": "{why}",
    "timeline-not-run-write": "{at} by {arm} on {machine} ({guards:join=, })",
    "timeline-opens": "; not all read, so they may write it: {arms:join=, }",
    "timeline-read-so-far": "the records show {n} write(s) of it in the stay ({m} more in the {slack} min before it) and {k} arm(s) not writing it",
    "timeline-gap-row-value": "the row's value, read at {as_of}, shows none wrote it from {at} on",
    "false-on-the-timeline": "on its {n} write(s) read in the stay ({m} more in the {slack} min before it), {absent} arm(s) shown not to write it and the others writing at any moment: false for the row all the window",
    "none-of-wrote-it-besides": "none of {arms:join=, } wrote {column} in the stay, besides the {n} write(s) the records show",
    "a-run-time-value-not-none": "the value {arms:join=, } write(s) to {column}, known only at run time, is not None (the map does not rule None out)",
    "timeline-term-held": "{term}: surely held for the row {spans}, on the writes the records show",
    "timeline-term-false-if": "{term}: false for the row at every moment of the stay where {said} is at least {least} (in units of {unit} s): on its {n} write(s) read in the stay ({m} more in the {slack} min before it), {opens} arm(s) writing at any moment, the column was never more than {age} old there (E-5)",
    "timeline-term-held-if": "{term}: surely held for the row {spans}, on the writes the records show, where {named:join= and }",
    "none-of-wrote-it": "none of {arms:join=, } wrote {column} in the stay",
    "none-of-began-it": "none of {arms:join=, } began the stay",
    "timeline-term-not-held": "{term}: neither surely held nor surely failed at any moment of the stay, on the writes the records show ({why})",
    "timeline-term-open-start": "its value as the stay began is not read",
    "timeline-term-open-value": "a value not read leaves it open",
    # K-3 (d): a term comparing a time column with the clock, where it surely failed
    "timeline-term-failed": "{term}: surely false for the row {spans}, on the writes the records show",
    "timeline-term-failed-if": "{term}: surely false for the row {spans}, on the writes the records show, where {named:join= and }",
    # K-3 (a): a term IS NULL or IS NOT NULL on its column's states
    "timeline-state-term": "{term}: {parts:join=; }, on the writes the records show{where}",
    "state-term-held": "surely held for the row {spans}",
    "state-term-failed": "surely false for the row {spans}",
    "state-term-where": ", where {named:join= and }",
    "held-for-the-row-if": "held for the row {spans} where {premises:join=; }",
    "before-premise-runtime": "; premise: {arms:join=, } write the status from a value known at run time, read as not writing {observed!r}",
    "rows-no-column-why": "its row here holds no {attr}",
    "rows-no-row-why": "no row of {owner}",
    "history-no-column-why": "its status history here holds no {attr}",
    "logs-not-asked-not-ruled-out": "its logs are not asked: a run not found would not rule it out ({failing:join=; }) (KNOWN_ISSUES.md K15)",
    "premise-why": "{premise}: {why}",
    # the harness's rnd14 costs: a writer marking no run by the key, over a window holding the row's move
    "shared-logs-not-asked-bare": "  {func}: {logs:join=, } not asked by the key alone from {start} to {end} (the records do not answer it): its marks hold no key, and the window holds the row's move at {move}, where every call of the key's object and of the rows tied to it prints the key there (the logs most functions print into); not searched there",
    # P65: a guard on a parameter read with the one literal its ways hand
    "it-copies-a-column-the-row-holds-apart": "{fn}:{line} writes {subject} as a copy of {copied}, and the rows file holds the two apart: it did not write last (P35 (e); premises: no writer the map names rewrites {copied} after the copy; the copy is stored as assigned, no truncation or conversion between the two columns)",
    "its-callers-did-not-call-it": "{fn}:{line}: its function was not called on the row: every way in the map names runs under a guard read false ({ways:join=; })",
    "a-way-in-shut": "{caller}:{line} under {guard!r}, false by running {cls}.{method}() on {cls} {key}'s row (P43)",
    "guard-read-by-running-the-method": "{guard!r} read {got} by running {cls}.{method}() on {cls} {key}'s row ({fields:join=, } handed; the map's runnable, P43)",
    "guard-read-by-the-handed-value": "{guard!r} read {got}: every way of {name} hands {value} (the map's ParameterFrom; a caller leaving it hands its default)",
    # P24: a selection whose rows key a write of a time column, read as having returned the row at that write
    "took-it-in-its-loop": "took it at {at:join=, }: a print of its loop over its rows, with the row's key in the loop's name, is in the records then (P56)",
    "took-it-by-its-writes": "took it at {at:join=, }: {arms:join=, } writes {column} on each row it returns, and the column's writes read in the stay show it then{every}",
    "take-interval": "; its term {term} takes a row only where {column} is more than {width} before the clock{ways}, and every arm writing {column} writes the clock, so it takes the row at most once every {width}{prior}{last} (P24)",
    "take-interval-ways": " on every way it is called ({ways:join=, })",
    "take-interval-from": ": after the write at {at} ({arms:join=, }), from {first} on",
    "take-interval-last": "; {at}, the row's value, its last take",
    # P56: a writer of the observed value alone
    "writes-only-the-value": "every write of {subject} the map reads in it writes {observed!r} (at {lines:join=, }): it moves no row off {observed!r}",
    # P70: a mover read from its last take on
    "the-last-take": "{where:join=, } surely held for the row in {n} span(s) from {first} to {end} before the one it was moved on in, and surely failed between them, on the writes the records show{premises}; the value stayed {observed!r} till {moved}: its passes are read from just after the take before the last ({prev}), the last at {end}",
    "the-last-take-premises": ", where {premises:join= and }",
    "passes-before-the-last-take": "{n} pass(es) ending before {begin} not read: {why}",
    "ran-followed-for-late": "ran: a run of the key in {logs} between {window:join= and }, and L1 names another mover: followed on its own, which way its passes in the stay went (KNOWN_ISSUES.md K15)",
    "no-pass-of-in-the-stay": "no pass of {func} with the key in the stay ({since} .. {moved}): its runs fall outside it, so it did not take the row there (KNOWN_ISSUES.md K15)",
    "mover-that-moved-it-label": "mover {owner}, which moved it on",
    # bundle F, F-1: the mover's own passes before the one that moved it, whose selection took the row
    "mover-earlier-takes-label": "mover {owner}, its passes before the one that moved it on, whose selection took the row",
    "held-at-times-not-known-taken-before": "held for the row at times not known; {takes:join=; }: which way each pass read from its mark's records went is read on its own (S2)",
    # P132: a term needing a time column older than the clock by an amount, the column written as the stay began
    # (rerun.Rerun._earliest_true)
    "held-for-the-row-not-before": ("could hold for the row only from {earliest} on, {before} before the move: {term} needs "
                                    "{column} {amount} old, and the pass that began the stay wrote it at {value} ({print}'s "
                                    "printed bind map on {machine}); the {clock} arm(s) writing the clock in the stay would "
                                    "only put that off{unwritten}{premises} (P132)"),
    "not-before-if-none-of": "; if none of {arms:join=, }, which may write an earlier time, wrote it in the stay",
    # P132b: of the arms that may write an earlier time, those read as not writing in the stay
    # (rerun.Rerun._earlier_unwritten)
    "not-before-unwritten": "; of the arms that may write an earlier time, {arms:join=; }",
    "earlier-arm-history": "{arms:join=, }: {why}{handed:join=}",
    # P178: of those left, an arm marking its runs by the row's key, asked over the stay (rerun.Rerun._earlier_unrun)
    "earlier-arm-runs-asked": "for {arm}'s runs with the row's key in the stay, by its marks, on every machine (P178)",
    "earlier-arm-no-run": ("{arm}: no run of it with the row's key in the stay after its start ({since} .. {moved}), "
                           "{logs:join=, } searched all of it on every machine: it did not write the row there (P178)"),
    "earlier-arm-handed": "; {arm} writes with {lines:join=, } on every way its call comes in, as {tests:join=; } (P132b)",
    "earlier-arm-condition-handed": "{test} holds there: {parameter} is handed {ends:join=, }",
    "earlier-arm-unselected": ("{arm}: its key's selections return no row of the object, or the writes persisting what it "
                               "sets take the row in other states, in the stay: {why} (P132b)"),
    "earlier-arm-put-site": ("@{site} its rows put at {put} only past {write}'s write of the row ({table}; {test}'s "
                             "count one), whose arms record the row's history ({recorded:join=, }){shut:join=}{history}"),
    "earlier-arm-put-shut": "; arms {arms:join=, } reach no put (shut at {tests:join=, }, the map's arms)",
    "earlier-arm-put-history": ": {h}",
    "earlier-arm-put-left": ("{arm}: its key comes in only from selections whose rows return no row of the object in "
                             "the stay, or reach it only through puts made past a recorded write of the row: "
                             "{why:join=; }; left: {left:join=, }, which the map's arms say reach the put and whose "
                             "write in the stay the history does not show (KW)"),
    "not-before-if-none-of-read": ("; if none of {arms:join=, }, which may write an earlier time, wrote it in the stay "
                                   "(read so far: {read:join=; })"),
    "earlier-arm-put": ("{arm}: its key comes in only from selections whose rows return no row of the object in the "
                        "stay, or reach it only through puts made past a recorded write of the row: {why:join=; } "
                        "(KW, the map's put_writes)"),
    # P119: a writer whose own runs no mark of the row's key holds, read by a caller's marks keyed by what the row's
    # files reference (rerun.Rerun._caller_marked)
    "caller-marks-asked": "{caller}'s marks for {value}, from {lo} to {hi}, on every machine",
    "caller-marked": ("  {arm}: its runs are marked by no key of the row; {caller} reaches it and marks its runs {mark!r}, "
                      "keyed by {column}, which the row's files' {link} references: asked for {value} from {lo} to {hi} "
                      "on every machine{outcome} (P119)"),
    "caller-marked-unrecorded": ", not in the records: the ask is kept",
    "caller-marked-runs": ": its runs there begin at {runs:join=, }",
    "caller-marked-none": ": the records hold no run of it there",
    # P133 (ii): where the key's producer held its value since before the row was made, another way into the mover
    "caller-marked-waited": ("so the row waited on another way into {arm}: {caller} reaches it and marks its runs {mark!r}, "
                             "keyed by {column}, which the row's files' {link} references: asked for {value} over the stay, "
                             "from {lo} to {hi}, on every machine{outcome} (P133)"),
    # P82's rest: when the pass of a turn H2 said read its list (rerun.Rerun._turn_lists); P136: the moving pass's
    "turn-head-if": "    if the turn at {turn} on {machine} is {func}'s: ",
    "turn-head-moving": "    the moving pass of {func}, its turn at {turn} on {machine}: ",
    "turn-list": ("{head}its pass began at {start}, its list's time (printed at {prints:join=, } before its select at "
                  "{site}, the map's timed_by){in}; the turn came {delta} after it{since} ({part})"),
    "moved-by-its-list-before-the-stay": (
        "the move at {moved} is the turn at {turn} of {func}'s pass on {machine} from {began}, whose list it read "
        "before the stay (printed at {prints:join=, } before its select at {site}, in the {status} stay from "
        "{listed_since}); {where} surely false for the row from the stay's start {since} to the move ({false}), so no "
        "pass of it reading its list in the stay took the row: the stay lasted from the row's write that began it to "
        "that turn, no time a rule reads (P144); premises: {premises:join=; }"),
    "its-passes-one-at-a-time": "{func}'s passes on {machine} run one at a time, so its pass from its list's time is "
                                "the moving one",
    "turn-list-in": ", the row {status} since {since}, which the select takes",
    "turn-list-refused": ", the row {status} then, which the select does not take: the turn is not that pass's",
    "turn-list-since": "; the row was written since, before its move: {rows:join=, }",
    "turn-list-row": "{status} at {at} on {machine}",
    "turn-list-asked": ("{head}when its pass read its list (printed at {prints:join=, } before its select at {site}) is "
                        "asked by its mark from {first} to {last} on {machine}, from the start of the stay {status} its "
                        "select takes the row in: not in the records, the ask is kept ({part})"),
    "turn-list-none": ("{head}the records, asked from {first} to {last} on {machine}, hold no pass of it starting before "
                       "the turn ({part})"),
    "turn-list-unread": ("{head}when its pass read its list (printed at {prints:join=, } before its select at {site}) is "
                         "not asked: no head of its mark is read for the row ({part})"),
    "turn-list-no-stay": ("{head}no stay before it in which its select at {site} takes the row lasts longer than the "
                          "windows' slack: when its list was read is not asked ({part})"),
    # P137: a turn inside the run H2 chose the mover by (rerun.Rerun._turn_in_chosen)
    "turn-in-chosen-run": ("    the turn at {turn} on {machine} lies in the run the mover was chosen by ({first} to {last}, "
                           "{log}), and {via}, the mover, reaches {callee} (the map's calls): it is that run's call of "
                           "{callee}, not read as a turn of {func}'s loop (P137)"),
    "turn-in-chosen-run-via": ("    the turn at {turn} on {machine} lies in the run the mover was chosen by ({first} to "
                               "{last}, {log}), and {via} reaches both {mover} and {callee} (the map's calls): it is that "
                               "run's call of {callee}, not read as a turn of {func}'s loop (P137)"),
    "held-at-times-not-known-taken-before-unread": "held for the row at times not known; {takes:join=; }",
    "took-it-before": "{func}{lines:join=, } took it before, at {at} on {machine}",
    "took-it-before-uncut": "{func}{lines:join=, } took it before, at {at} on {machine}, in a run of the key's records with no record of its entry row, not cut into passes: which way that pass went is not read (no mark of it to ask its pass by)",
    # bundle H, H-2 (P5): a selection that stamps its own term's column each time it takes the row, by the writes read
    "stamps-itself-by-writes": "{func} writes {subject} with the clock itself on the rows it takes (at {arms:join=, }), and every write of it the records show in the stay ({n}, {first} .. {last}) is one of those: each pass of it that took the row stamped it again, so it took the row no more often than its term's gap (on the writes the records show)",
    # bundle H, H-1 (F-1b): a take's pass asked by the mover's marks' heads on its machine around it
    "the-take-s-pass-by-heads": "{func}'s pass at {at} on {machine}, by its mark from {first} to {last}",
    "took-it-before-heads-asked": "{func}{lines:join=, } took it before, at {at} on {machine}: its pass is asked by its mark there from {first} to {last} ({n} ask(s))",
    "took-it-before-heads-uncut": "{func}{lines:join=, } took it before, at {at} on {machine}: its mark's records there from {first} to {last} hold no pass of it cut around the take: which way that pass went is not read",
    # bundle F, F-4: a take the row's value of a time column the mover's own arms alone wrote shows
    "took-it-by-the-row-value": "{func} took it{then} at {at}, writing {column} by {arms:join= or } (the row's value): its pass on {machine} from {first} to {last}",
    "took-it-by-the-row-value-asked": "{func} took it{then} at {at}, writing {column} by {arms:join= or } (the row's value): its pass then is asked by its mark on {on} from {first} to {last} ({n} ask(s))",
    "every-machine": "every machine",
    "every-jedi-machine": "every JEDI machine",
    "not-asked-off-jedi": "{func}'s passes are not asked of {logs:join=, }, machines the records name another service's: every route into it passes {entered:join=, }, in pandajedi, whose code runs in JEDI's processes alone (H-3)",
    "took-it-by-the-row-value-others": "{func}'s logs on {n} other machine-file(s) around {at} are not in the records: asked by its mark from {first} to {last} (P177); till answered, another pass of it there writing {column} then is not ruled out",
    "took-it-by-the-row-value-unread": "{func} took it{then} at {at}, writing {column} by {arms:join= or } (the row's value): its pass then is not read",
    "unprinted-take": "and that pass printed no key at {line}, which {func} prints for a row it selects and keeps: its condition, {condition}, was false for the row then (read: {read:join=, }; open: {open:join=, }); premises: {premises:join=; }",
    "unprinted-take-count-zero": "and that pass printed no key at {line}, which {func} prints for a row it selects and keeps: its condition, {condition}, holds for every {name} from 1 to {n} (read: {read:join=, }), so {name} was 0 then; premises: {premises:join=; }",
    "as-the-print-needs": "{atom} was {held}, as the print needs it",
    "unprinted-read": "{name}={value!r} {why}",
    "unprinted-the-stay": "(the row's value in the stay)",
    "unprinted-the-selection": "(the selection it took the row by holds with no other value on the row's values then)",
    "unprinted-the-rows-file": "(the rows file's, read at {as_of} with no statuslog row between; a write that leaves none is not read, K22)",
    "for-the-key-before-the-moving-pass": "for the key alone in {func}'s prints' logs, from the stay's start {since} to its moving pass at {before}",
    "asks-of-its-logs-not-recorded": "{n} ask(s) of its logs not in the records ({why}): whether it ran is not known yet",
}
