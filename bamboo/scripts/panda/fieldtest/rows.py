"""Lay a fetch record out as the querier's rows file.

No API is called: the same record, pin and dump give the same file.  The
sections are the ones the querier reads (``rerun.py``): ``classes``,
``spellings``, ``rows``, ``statuslog``, and for a job ``files`` and
``collections``, for a task ``job_rows``, ``job_statuslog`` and ``counts``.

**The same rows by link.**  ``linked`` holds the rows each link of the fetch
(:data:`~bamboo.scripts.panda.fieldtest.fetch.LINKS`) named from the key's
rows, one entry per link and table: its ``class``, ``via`` (``{"from":
"JediTaskSpec.jediTaskID", "to": "JobSpec.jediTaskID"}``), the values
``asked`` by it, how the rows were read, and the ``rows`` -- those whose
``to`` column holds an asked value, or every row of the answer where the rows
do not carry that column (a task's jobs, read by the task's key).  The rows
step's answer to an ask naming its join (``via``, :func:`answered`) is laid
there too, one entry per ask (:func:`joined`): every table read in
``tables``, those with no row as well, each row with its ``table``, and a
table not read in ``not_read`` with why; it replaces the fetch's entries of
the same pair and values, whatever their table.  The querier asks no rows
``linked`` holds by the ask's pair for the row's value.
``statuslogs`` holds each class's status histories by the key of the row each
belongs to, each with the source and bounds of the call that read it, the rows
step's laid over the fetch's.  Both say again what the sections above say, so a reader can move
to them; the sections above stay as they were until it has.

**Columns.**  The querier reads a row by the spec class's attribute
(``PandaID``, ``specialHandling``).  The class's column list in PanDA's source
-- ``_attributes``, or ``attributes`` in JEDI's specs -- gives the columns and
their spelling (:func:`column_spellings`), read from the pin with ``ast``.  A
key's row and a job's files are kept to those columns: what else an endpoint
adds (a task's progress) is left out and named in ``about``, and a task's
``splitRule`` is the column as stored (``split_rule_raw``), not the server's
decoding of it.  The task's job rows keep R's lower-case names, as the querier
reads them.

**A task's parameters.**  ``task_params`` holds what task/get_detailed_info
answers as ``raw_task_params``: JEDI_TaskParams.taskParams, which the server
decodes with ``json.loads`` (``get_task_details_json``), so the map and not
the text as stored.  The refiner decodes the same column the same way
(``RefinerUtils.decodeJSON``), so it is the ``taskParamMap`` a refine would
have read when it was asked; the column may have been written since the task
was refined (``insertUpdateTaskParams_JEDI`` and others).  Its ``as_of`` and
``clock`` are the key row's.

**When.**  The endpoints that read a row by its key say no time of the
database's, so each value's source says when it was asked, on this machine's
clock, and its ``as_of`` is that moment cut down to its second: the row was
read after it.  R's and H's ``as_of`` are the database's.  Every ``as_of``
names its clock beside it, ``clock`` :data:`CLIENT` or :data:`DATABASE`, since
the two differ and a value read by key is not read at a history's ``as_of``.
A key's row is laid out whole, every column with the moment it
was read: a column may have been written between the moment a step of the
querier asks about and that one, and only the querier knows the step's moment
(``held``).

**Times.**  The querier compares a history's times with log stamps as text
(``rerun.py`` S5, ``time_extended < when``), so ``time`` is
``%Y-%m-%d %H:%M:%S`` and ``time_extended`` always carries six digits of
microseconds.  All are UTC, as the database gives them.  A history also says
the span it is whole for, ``as_of`` and ``retained_from`` (:func:`bounds_of`),
on the clock of its own times, so the querier can compare them as text too.
A task's ``counts`` and ``job_rows`` say the moment R read them as ``as_of``,
cut down to its second: R runs a batch's queries in one read-only transaction
and gives its moment, on the database's clock in UTC (``db_read_handlers``).
Read through task/get_job_rows instead (fetch ``--via endpoint``), the counts
are the first page's moment and the rows the last page's, and neither names a
table (a final job is in jobsArchived4 or the archive, any other in
jobsDefined4 or jobsActive4); the source says so.  task/get_dataset_rows'
rows are laid as R's of JEDI_Datasets, every page's, as of the last page.

**What is left out.**  A section whose answer is not complete -- rejected,
failed, past its deadline, truncated -- is left out, and ``about`` says why: a
cut set must not read as the whole.  The querier then stops where it needs the
section.  The entity names (``job``, ``file``, ``task``) and the spellings of a
variable holding a row (:data:`SPELLINGS`) are the querier's conventions, not
facts of a case.
"""

from __future__ import annotations

import ast
import datetime
import json
import re
from pathlib import Path
from typing import Any

from bamboo.codemap import store
from bamboo.scripts.panda.fieldtest.fetch import (
    FILES,
    JOB_WORKER_KEY,
    JOB_WORKER_ROWS,
    JOB_WORKER_TABLE,
    TASK_DATASET_ROWS,
    TASK_DATASET_TABLE,
    TASK_JOB_ROWS,
    Tables,
    held_rows,
    job_of,
    links_from,
    rows_of,
    task_of,
    values_by,
    when,
)

ENTITY = {"JobSpec": "job", "FileSpec": "file", "JediTaskSpec": "task"}
#: how PanDA's code spells a variable holding the row (the querier's stand-in evaluator binds by these)
SPELLINGS = {"job": ["job", "self.job"], "file": ["file"], "task": []}
#: the querier's (rerun.py FINAL_STATES): a job leaves its active tables at these
FINAL_STATES = ("finished", "failed", "cancelled", "closed")
#: the clock an ``as_of`` is on: the machine that called the API, or the database's
CLIENT = "client"
DATABASE = "database"
#: the why of an answer cut at its rows' cap: read in part, unlike one refused or failed
TRUNCATED = "truncated"
#: the columns of a job's history row besides its status, times and host, spelt as the job's
#: attributes they copy: recordStatusChange copies them from the job (base_module.py:589-591)
JOB_HISTORY_COLUMNS = ("prodSourceLabel", "cloud", "computingSite")
#: the endpoint a key's row comes from
ENDPOINT = {
    "JobSpec": "job/get_description_incl_archive",
    "JediTaskSpec": "task/get_detailed_info",
}
#: where task/get_detailed_info holds the splitRule column as stored
SPLIT_RULE_RAW = "split_rule_raw"
#: where task/get_detailed_info holds the task's parameters, decoded
RAW_TASK_PARAMS = "raw_task_params"
DECLARED = re.compile(r"^(?P<cls>\w+) \((?P<path>[^)]+)\)$")


def column_spellings(
    pin: Path, dump: Path, classes: tuple[str, ...] = tuple(ENTITY)
) -> dict[str, dict[str, str]]:
    """class -> {lower-case column: the class's spelling}, from the column list in each class's source.

    The dump's ``declaration_yields`` says which file declares a class.  A class it names no file for, or whose
    source lists no columns as string constants (``attributes_with_types``' calls), is not in it.
    """
    declared = {}
    for name in store.resolve_puts(json.loads(dump.read_text()))["declaration_yields"]:
        if m := DECLARED.match(name):
            declared[m["cls"]] = m["path"]
    out = {}
    for cls in classes:
        if cls not in declared:
            continue
        tree = ast.parse((pin / declared[cls]).read_text())
        found = next(
            (
                n
                for n in ast.walk(tree)
                if isinstance(n, ast.ClassDef) and n.name == cls
            ),
            None,
        )
        names = next(
            (
                ast.literal_eval(n.value)
                for n in (found.body if found else [])
                if isinstance(n, ast.Assign)
                and any(
                    getattr(t, "id", "") in ("_attributes", "attributes")
                    for t in n.targets
                )
            ),
            None,
        )
        if names is not None:
            out[cls] = {c.lower(): c for c in names}
    return out


def text(value: Any) -> Any:
    """A value as the rows file holds it: a time as ``%Y-%m-%d %H:%M:%S`` (with microseconds when it has them)."""
    t = when(value)
    if t is None:
        return value
    return f"{t:%Y-%m-%d %H:%M:%S.%f}" if t.microsecond else f"{t:%Y-%m-%d %H:%M:%S}"


def down_to_second(value: str | None) -> str | None:
    """A time as :func:`text` writes it, cut down to its second: a moment claims no second it may not hold."""
    return value[:19] if value else None


def stamp(t: datetime.datetime | None) -> str:
    return f"{t:%Y-%m-%d %H:%M:%S.%f}" if t else ""


def _why(response: dict) -> str:
    """Why an endpoint's response holds no rows: its refusal or error, else its message."""
    data = response.get("data")
    said = data if isinstance(data, dict) else {}
    return str(
        said.get("rejected")
        or said.get("error")
        or response.get("message")
        or "no answer"
    )


def _lowered(row: dict) -> dict:
    """An endpoint's row, keyed as the class spells its columns, in R's lower case."""
    return {k.lower(): v for k, v in row.items()}


class Laid:
    """R's answers by role and why any is incomplete, and every other part's response.

    The endpoints that replace R (:data:`~bamboo.scripts.panda.fieldtest.fetch.TASK_JOB_ROWS`,
    :data:`~bamboo.scripts.panda.fieldtest.fetch.TASK_DATASET_ROWS`) are laid as R's answers of the roles
    they fill, in R's row form; ``via`` names the endpoint by role (R's roles have none), and a table it does
    not name is None.  ``not_read`` names, by role, each table whose answer is not whole and why (None for a
    failed query that names no table): a query refused, failed or past its deadline, or truncated.
    """

    def __init__(self, record: dict) -> None:
        self.rows: dict[str, list[tuple[str | None, dict]]] = {}
        self.incomplete: dict[str, list[str]] = {}
        self.not_read: dict[str, dict[str | None, str]] = {}
        self.as_of: dict[str, str] = {}
        self.via: dict[str, str] = {}
        self.responses: dict[str, dict] = {}
        self.requests: dict[str, dict] = {}
        for step in record["steps"]:
            if step["part"] == TASK_JOB_ROWS:
                self._job_rows(step["response"])
                continue
            if step["part"] == TASK_DATASET_ROWS:
                self._dataset_rows(step["response"])
                continue
            if step["part"] != "db_read":
                self.responses[step["part"]] = step["response"]
                self.requests[step["part"]] = step["request"]
                continue
            response = step["response"]
            data = response.get("data") if response.get("success") else None
            answers = (
                data["answers"]
                if isinstance(data, dict) and "answers" in data
                else [None] * len(step["roles"])
            )
            queries = (step.get("request") or {}).get("queries") or [{}] * len(
                step["roles"]
            )
            for role, answer, asked in zip(
                step["roles"], answers, queries, strict=True
            ):
                self.rows.setdefault(role, [])
                if data is not None:
                    self.as_of[role] = text(data["as_of"])
                got = rows_of(answer)
                why = None
                if got is None:
                    why = str(
                        (answer or {}).get("rule")
                        or (answer or {}).get("code")
                        or (answer or {}).get("status")
                        or response.get("message")
                        or "no answer"
                    )
                elif answer.get("truncated"):
                    why = "truncated"
                    self.rows[role] += got
                else:
                    self.rows[role] += got
                if why is not None:
                    self.incomplete.setdefault(role, []).append(why)
                    for t in asked.get("tables") or [None]:
                        self.not_read.setdefault(role, {})[t] = why

    def _job_rows(self, response: dict) -> None:
        """task/get_job_rows' pages as R's ``job_rows`` and ``job_counts``, no table: the counts are the first
        call's (every job of the window by jobStatus), as of its moment; the rows every page's, as of the last."""
        for role in ("job_rows", "job_counts"):
            self.rows.setdefault(role, [])
        if not response.get("success"):
            for role in ("job_rows", "job_counts"):
                self.incomplete.setdefault(role, []).append(_why(response))
            return
        pages = [c["data"] for c in response["calls"]]
        first, last = text(pages[0]["as_of"]), text(pages[-1]["as_of"])
        self.via["job_counts"] = "task/get_job_rows"
        self.via["job_rows"] = (
            "task/get_job_rows"
            if len(pages) == 1
            else f"task/get_job_rows in {len(pages)} pages from {first}"
        )
        self.as_of["job_counts"], self.as_of["job_rows"] = first, last
        self.rows["job_rows"] += [(None, _lowered(r)) for r in response["rows"]]
        self.rows["job_counts"] += [
            (None, {"jobstatus": status, "count(*)": n})
            for status, n in sorted(response["counts"].items())
        ]
        if response.get("truncated"):
            self.incomplete.setdefault("job_rows", []).append("truncated")

    def _dataset_rows(self, response: dict) -> None:
        """task/get_dataset_rows' pages as R's ``collection`` answer of its one table, as of the last page."""
        self.rows.setdefault("collection", [])
        self.via["collection"] = "task/get_dataset_rows"
        data = response.get("data") if response.get("success") else None
        if not isinstance(data, dict) or "rows" not in data:
            self.incomplete.setdefault("collection", []).append(_why(response))
            self.not_read.setdefault("collection", {})[TASK_DATASET_TABLE] = _why(
                response
            )
            return
        pages = [c["data"] for c in response.get("calls") or [response]]
        first, last = text(pages[0]["as_of"]), text(pages[-1]["as_of"])
        if len(pages) > 1:
            self.via["collection"] = (
                f"task/get_dataset_rows in {len(pages)} pages from {first}"
            )
        self.as_of["collection"] = last
        self.rows["collection"] += [
            (TASK_DATASET_TABLE, _lowered(r)) for r in data["rows"]
        ]
        if data.get("truncated"):
            self.incomplete.setdefault("collection", []).append("truncated")
            self.not_read.setdefault("collection", {})[TASK_DATASET_TABLE] = "truncated"

    def read_by(self, role: str) -> str:
        """What read *role*'s rows, for a source line: R, or the endpoint that replaced it."""
        return self.via.get(role, "R")

    def complete(self, role: str) -> bool:
        return role in self.rows and role not in self.incomplete


def columns(answer: dict, spelling: dict[str, str], other: set[str]) -> dict:
    """The answer's values of the class's columns, spelled as the class spells them; any other key goes to *other*."""
    out = {}
    for key, value in answer.items():
        if (col := spelling.get(key.lower())) is None:
            other.add(key)
        else:
            out[col] = text(value)
    return out


def key_row(laid: Laid, cls: str, key: str) -> tuple[dict | None, dict, str]:
    """The answer for the key's row, as it came, and when its values were read (``source``, ``as_of``, ``clock``); None and why when there is none."""
    response = laid.responses.get("jobs" if cls == "JobSpec" else "task")
    found, why = job_of(response, key) if cls == "JobSpec" else task_of(response)
    if found is None:
        return None, {}, why
    assert response is not None  # the row was read from it
    if cls == "JediTaskSpec":
        found = {k: v for k, v in found.items() if k != SPLIT_RULE_RAW} | {
            "splitRule": found.get(SPLIT_RULE_RAW)
        }
    source = f"{ENDPOINT[cls]}, asked at {response['asked_at']} on this machine's clock (UTC)"
    read = {
        "source": source,
        "as_of": down_to_second(response["asked_at"]),
        "clock": CLIENT,
    }
    return found, read, ""


def task_params(raw: dict, read: dict) -> tuple[dict | None, str]:
    """The task's parameters from its row's answer, read when the row was; None and why when there are none."""
    # the server leaves the key out when it cannot read or decode the column (get_task_details_json)
    value = raw.get(RAW_TASK_PARAMS)
    if not isinstance(value, dict):
        return (
            None,
            f"{RAW_TASK_PARAMS} is {type(value).__name__ if value is not None else 'absent'}",
        )
    return {
        "jediTaskID": raw.get("jediTaskID"),
        "value": value,
        "as_of": read["as_of"],
        "clock": read["clock"],
        "source": f"{read['source']}, as {RAW_TASK_PARAMS}: JEDI_TaskParams.taskParams decoded by the server, not the text as stored",
    }, ""


def states_of(response: dict | None, kind: str) -> tuple[list[dict] | None, str]:
    """The history's rows as the querier reads them, and the source; None when the call did not succeed."""
    if not response or not response.get("success"):
        data = (response or {}).get("data") or {}
        return None, f"{response.get('message') if response else 'not asked'} {data}"
    out = []
    for r in response["rows"] if "rows" in response else response["data"]["rows"]:
        if kind == "job":
            t, tx = (
                when(r["modificationTime"]),
                when(r["modiftime_extended"]) or when(r["modificationTime"]),
            )
            out.append(
                {
                    "pandaid": r["PandaID"],
                    "status": r["jobStatus"],
                    "time": f"{t:%Y-%m-%d %H:%M:%S}",
                    "time_extended": stamp(tx),
                    "host": r["modificationHost"],
                    **{c: r[c] for c in JOB_HISTORY_COLUMNS},
                }
            )
        else:
            t = when(r["modificationTime"])
            out.append(
                {
                    "status": r["status"],
                    "time": f"{t:%Y-%m-%d %H:%M:%S}",
                    "time_extended": stamp(t),
                    "attemptnr": r["attemptNr"],
                    "reason": r["reason"],
                    "host": r["modificationHost"],
                }
            )
    data = response if "as_of" in response else response["data"]
    source = (
        f"H as of {text(data['as_of'])}, kept from {text(data.get('retained_from'))}"
    )
    if data.get("since"):
        source += f", since {text(data['since'])}"
    return out, source


def bounds_of(response: dict) -> dict[str, str | None]:
    """The span this answer is whole for: every change from ``retained_from`` to ``as_of`` is in it.

    Not the server's two values as they are: the answer holds only what was
    asked, so ``retained_from`` is raised to the asked ``since`` and ``as_of``
    lowered to just before the asked ``until``.  All are on the clock of the
    history's own times, the database's, in UTC: the server sets every Oracle
    session to UTC (``WrappedCursor.initialize``), a job's history row takes
    ``CURRENT_DATE`` and a task's ``CURRENT_TIMESTAMP``, ``as_of`` is
    ``SYS_EXTRACT_UTC(CURRENT_TIMESTAMP)`` taken before the read, and
    ``retained_from`` is a bound of the partitions on that same column.  Each is
    cut to seconds the safe way, ``as_of`` down and ``retained_from`` up, so
    neither claims a second the answer may not hold.  ``retained_from`` is None
    when the server cannot tell.
    """
    data = response if "as_of" in response else response["data"]
    upper = when(data["as_of"])
    assert upper is not None, f"as_of {data['as_of']!r} is not a time the API wrote"
    until = when(data.get("until"))
    if until is not None:
        upper = min(upper, until - datetime.timedelta(microseconds=1))
    lower = when(data.get("retained_from"))
    since = when(data.get("since"))
    if lower is not None and since is not None:
        lower = max(lower, since)
    if lower is not None and lower.microsecond:
        lower = lower.replace(microsecond=0) + datetime.timedelta(seconds=1)
    return {
        "as_of": f"{upper:%Y-%m-%d %H:%M:%S}",
        "clock": DATABASE,
        "retained_from": f"{lower:%Y-%m-%d %H:%M:%S}" if lower else None,
    }


def build(record: dict, spellings: dict[str, dict[str, str]], tables: Tables) -> dict:
    q = record["question"]
    cls = record["key_class"]
    entity = ENTITY[cls]
    laid = Laid(record)
    left_out: list[str] = []
    other: set[str] = set()
    out: dict[str, Any] = {
        "about": (
            f"Built by bamboo.scripts.panda.fieldtest.rows from a fetch record ({record['server']}, {record['started']}) "
            f"for {cls} {q['key']}.  Every value is as it was at the time its source names."
        ),
        "classes": {"about": "The class each row is.", entity: cls},
        "spellings": {
            "about": "How PanDA's code spells a variable holding the row (the querier's convention).",
            **{
                e: SPELLINGS[e]
                for e in ([entity, "file"] if cls == "JobSpec" else [entity])
            },
        },
    }

    # the history of the key
    history_part = "job_history" if cls == "JobSpec" else "task_history"
    states, history_source = states_of(
        laid.responses.get(history_part), "job" if cls == "JobSpec" else "task"
    )
    if states is None:
        left_out.append(f"statuslog: {history_source}")
    else:
        out["statuslog"] = {
            "source": history_source,
            **bounds_of(laid.responses[history_part]),
            "states": [{k: v for k, v in s.items() if k != "pandaid"} for s in states],
        }

    raw, read, why = key_row(laid, cls, q["key"])
    if raw is None:
        left_out.append(
            f"rows.{entity}{', files' if cls == 'JobSpec' else ', task_params'}: {tables.key[cls]}={q['key']}: {why}"
        )
    else:
        row = columns(
            {k: v for k, v in raw.items() if k not in (FILES, RAW_TASK_PARAMS)},
            spellings[cls],
            other,
        )
        out["rows"] = {entity: {c: {"value": v, **read} for c, v in row.items()}}

    if cls == "JobSpec":
        if raw is not None:
            _job_files(out, raw, read, spellings, other)
    else:
        if raw is not None:
            params, why = task_params(raw, read)
            if params is None:
                left_out.append(f"task_params: {why}")
            else:
                out["task_params"] = params
        _task_sections(out, laid, left_out)
    out["linked"] = linked(laid, cls, int(q["key"]), raw, read, spellings, tables)
    out["statuslogs"] = statuslogs(record["steps"], int(q["key"]), tables)

    if other:
        out["about"] += (
            f"  {len(other)} key(s) of the answers that are not columns of their class, left out: {sorted(other)}."
        )
    if left_out:
        out["about"] += "  Left out: " + "; ".join(left_out) + "."
    return out


def _job_files(
    out: dict,
    raw: dict,
    read: dict,
    spellings: dict[str, dict[str, str]],
    other: set[str],
) -> None:
    out["files"] = [
        {
            c: {"value": v, **read}
            for c, v in columns(f, spellings["FileSpec"], other).items()
        }
        for f in raw.get(FILES) or []
    ]
    out["collections"] = {
        "about": "JobSpec.Files holds the job's FileSpec rows (PanDA's schema).",
        "job.Files": {"rows": "files", "entity": "file"},
    }


def answered(
    docs: list[dict],
    key_class: str,
    key: str,
    spellings: dict[str, dict[str, str]],
    tables: Tables,
) -> tuple[dict, list[str]]:
    """The sections the answers to the querier's rows asks give, round by round (a later round's over an
    earlier's), and what is left out and why.

    A statement's rows, their histories and counts are the sections a task's fetch gives (``job_rows``,
    ``job_statuslog``, ``counts``), and a job's harvester workers ``linked`` entries (:func:`workers`); the key's
    job's ``Files``, its ``files`` and ``collections``; the rows of
    a class joined to a row by the ask's one pair (``via``), ``linked`` entries (:func:`joined`); another row
    a row ask read by its key, in ``rows_by_key`` (:func:`_row_by_key`).  The rows of another row's attribute
    have no section yet, and are left out; an sql ask no call answers is left out with
    its why (a hand's answer is laid by :func:`hand_answers`).  *spellings* holds the classes the answers'
    rows are of, those it can.  Every status history an answer read is in ``statuslogs``, by its class and
    the key of its row (:func:`statuslogs`; a job's task's and a task's parent's, design H).
    """
    out: dict[str, Any] = {}
    left_out: list[str] = []
    linked_by: dict[tuple, dict] = {}
    logs: dict[str, dict] = {}
    for doc in docs:
        for a in doc["answers"]:
            ask = a["ask"]["rows"]
            name = f"{ask['kind']} {ask.get('name') or ask.get('method') or ask.get('attr') or ask.get('entity') or (ask.get('row') or {}).get('entity')}"
            if a["why"]:
                left_out.append(f"{name}: {a['why']}")
                continue
            laid = Laid({"steps": a["steps"]})
            logs = lay_statuslogs(logs, statuslogs(a["steps"], key, tables))
            if ask["kind"] == "statement" and any(
                s["part"] == JOB_WORKER_ROWS for s in a["steps"]
            ):
                entries, whys = workers(a["steps"])
                left_out += [f"{name}: {w}" for w in whys]
                for e in entries:
                    linked_by[_linked_key(e)] = e
            elif ask["kind"] == "statement" or any(
                s["part"] == TASK_JOB_ROWS for s in a["steps"]
            ):
                # a collection of a task's jobs read by task/get_job_rows lays out as a statement's (rowsask)
                _task_sections(out, laid, left_out)
            elif ask["kind"] == "row":
                _row_by_key(out, laid, ask["row"], spellings, left_out)
            elif ask["kind"] == "collection":
                row = ask["row"]
                mine = row["entity"] == key_class == "JobSpec" and [
                    str(v) for v in row["key"].values()
                ] == [str(key)]
                raw, read, why = (
                    key_row(laid, key_class, key) if mine else (None, {}, "")
                )
                if raw is not None:
                    _job_files(out, raw, read, spellings, set())
                elif ask.get("via"):
                    entries, why = joined(ask, a["steps"], spellings, tables)
                    if why:
                        left_out.append(f"{name}: {why}")
                    for e in entries:
                        linked_by[_linked_key(e)] = e
                else:
                    held = f"{row['entity']}.{ask['attr']}"
                    left_out.append(
                        f"{name}: {why or 'no section of the rows file holds the rows of ' + held + ' yet'}"
                    )
    if linked_by:
        out["linked"] = list(linked_by.values())
    if logs:
        out["statuslogs"] = logs
    return out, left_out


def _row_by_key(
    out: dict,
    laid: Laid,
    row: dict,
    spellings: dict[str, dict[str, str]],
    left_out: list[str],
) -> None:
    """Another row a row ask read by its key, in ``rows_by_key`` by its class and key: when it was read, its columns as
    the class spells them, and a job's ``Files`` its answer holds; a key with no row is left out with its why."""
    cls, ((attr, key),) = row["entity"], row["key"].items()
    raw, read, why = key_row(laid, cls, str(key))
    if raw is None:
        left_out.append(f"row {cls} {attr}={key}: no {cls} row for {attr} {key}: {why}")
        return
    entry = {
        **read,
        "row": columns(
            {k: v for k, v in raw.items() if k not in (FILES, RAW_TASK_PARAMS)},
            spellings[cls],
            set(),
        ),
    }
    if cls == "JobSpec":
        entry["files"] = [
            columns(f, spellings["FileSpec"], set()) for f in raw.get(FILES) or []
        ]
    out.setdefault("rows_by_key", {}).setdefault(cls, {})[str(key)] = entry


#: a hand's answers to the querier's sql asks in a records directory, round by round
HAND_ROUND = re.compile(r"^hand-r(\d+)\.json$")


def hand_answers(docs: list[dict]) -> dict:
    """The answers a hand read for the querier's sql asks (``hand-r<n>.json`` in the case's records directory, a
    later round's over an earlier's), as the querier reads them: ``answers[<name>]`` ``{"source", "rows"}``, the
    rows with the columns the ask's SQL names, and ``as_of`` and ``clock`` where the hand's file says when the SQL
    ran.  No call answers such an ask (rowsask lists it for a hand), so a file holds what was run (``source``, each
    answer's ``sql``) beside its rows."""
    out: dict[str, dict] = {}
    for doc in docs:
        when = {"as_of": doc["as_of"], "clock": DATABASE} if doc.get("as_of") else {}
        for name, a in doc["answers"].items():
            out[name] = {"source": doc["source"], "rows": a["rows"]} | when
    return out


def joined(
    ask: dict, steps: list[dict], spellings: dict[str, dict[str, str]], tables: Tables
) -> tuple[list[dict], str]:
    """A joined class's rows the rows step read for *ask*, as one ``linked`` entry, or why none.

    The entry's ``rows`` are those of every table read, each row with the ``table`` it came from; ``tables`` names
    the tables read, those with no row too, so the querier sees each was read.  A row two tables hold is kept
    once, by the class's identity, as the first table read holds it (the live one: a file's row stays in
    filesTable4 for 30 days after it is copied to the archive).  ``not_read`` names each table whose answer is not
    whole and why (refused, failed, truncated), and is absent where every table was read: the entry's rows are
    the read tables' only, never the whole.  A truncated table was read in part: its rows are laid, and
    ``not_read`` says it was cut (a producer's one output row among a dataset's first 1000, rr1).  No table read,
    or a failure naming no table: no entry, and why."""
    via, element = ask["via"], ask["entity"]
    if len(via) != 1:
        return [], f"a linked entry names one pair, and the ask {len(via)}: {via}"
    laid = Laid({"steps": steps})
    skipped = laid.not_read.get("collection", {})
    unread = {t: w for t, w in skipped.items() if w != TRUNCATED}
    read_tables = [
        t
        for t in dict.fromkeys(tables_answered(steps, "collection"))
        if t not in unread
    ]
    if "collection" not in laid.rows or None in unread or not read_tables:
        return [], "; ".join(laid.incomplete.get("collection", ["not asked"]))
    if element not in spellings:
        return [], f"no column list of {element} was read from the pin"
    (pair,) = via
    identity = tables.identity.get(element, ())
    seen: set[tuple] = set()
    rows = []
    for table, r in laid.rows["collection"]:
        if table in unread:
            continue
        row = columns(r, spellings[element], set())
        ident = tuple(row.get(a) for a in identity)
        if identity and None not in ident:
            if ident in seen:
                continue
            seen.add(ident)
        rows.append({**row, "table": table})
    return [
        {
            "class": element,
            "via": pair,
            "asked": [ask["where"][pair["to"].partition(".")[2]]],
            "tables": read_tables,
            "source": f"{laid.read_by('collection')} as of {laid.as_of.get('collection')}, where {ask['where']}",
            "as_of": down_to_second(laid.as_of.get("collection")),
            "clock": DATABASE,
            "rows": rows,
            **(
                {"not_read": {str(t): w for t, w in skipped.items()}} if skipped else {}
            ),
        }
    ], ""


def workers(steps: list[dict]) -> tuple[list[dict], list[str]]:
    """The harvester workers job/get_worker_rows read, a ``linked`` entry per job asked (P80), and why for each job
    with none.  The rows are as the endpoint spells them (WorkerSpec's columns and the pilot's four), each of
    ``Harvester_Workers``, as of the database's time of the read; an entry says the job's workers now, since PanDA
    keeps no history of a worker's status.  A truncated answer names the table as not read whole; a failed one
    gives no entry, and why."""
    relation, _, column = JOB_WORKER_KEY.partition(".")
    out, whys = [], []
    for step in steps:
        if step["part"] != JOB_WORKER_ROWS:
            continue
        job = step["request"]["job_id"]
        response = step["response"]
        data = response.get("data") if response.get("success") else None
        if not isinstance(data, dict) or "rows" not in data:
            whys.append(f"job {job}: {_why(response)}")
            continue
        as_of = text(data.get("as_of"))
        out.append(
            {
                "class": "WorkerSpec",
                "via": {"from": "JobSpec.PandaID", "to": JOB_WORKER_KEY},
                "asked": [job],
                "tables": [JOB_WORKER_TABLE],
                "source": f"job/get_worker_rows as of {as_of}, the workers whose {relation} row holds {column} {job}",
                "as_of": down_to_second(as_of),
                "clock": DATABASE,
                "rows": [
                    {**{k: text(v) for k, v in r.items()}, "table": JOB_WORKER_TABLE}
                    for r in data["rows"]
                ],
                **(
                    {"not_read": {JOB_WORKER_TABLE: "truncated"}}
                    if data.get("truncated")
                    else {}
                ),
            }
        )
    return out, whys


def tables_answered(steps: list[dict], role: str) -> list[str]:
    """The tables a done db_read answer of *role* holds, those with no row too; task/get_dataset_rows' one table
    for ``collection``."""
    out = []
    for step in steps:
        response = step["response"]
        data = response.get("data") if response.get("success") else None
        if step["part"] == TASK_DATASET_ROWS:
            if role == "collection" and isinstance(data, dict) and "rows" in data:
                out.append(TASK_DATASET_TABLE)
            continue
        if (
            step["part"] != "db_read"
            or not isinstance(data, dict)
            or "answers" not in data
        ):
            continue
        for r, answer in zip(step["roles"], data["answers"], strict=True):
            if r == role and answer and answer.get("status") == "done":
                out += [t["table"] for t in answer["tables"]]
    return out


def _linked_key(entry: dict) -> tuple:
    return (
        entry["class"],
        entry["via"]["from"],
        entry["via"]["to"],
        tuple(map(str, entry["asked"])),
    )


def lay_linked(built: list[dict], entries: list[dict]) -> list[dict]:
    """The fetch's ``linked`` with the rows step's *entries* laid over it: a rows step's entry (one per ask, every
    table's rows) replaces the fetch's entries of the same class, pair and asked values, whatever their table,
    where the first of them stood."""
    over = {_linked_key(e): e for e in entries}
    out, placed = [], set()
    for e in built:
        k = _linked_key(e)
        if k not in over:
            out.append(e)
        elif k not in placed:
            out.append(over[k])
            placed.add(k)
    return out + [e for k, e in over.items() if k not in placed]


#: what a task's jobs read through task/get_job_rows say of the table each is in, which the endpoint does not name
NO_TABLE = (
    "no table named: a final job is in jobsArchived4 or the archive, "
    "any other in jobsDefined4 or jobsActive4"
)


def _task_sections(out: dict, laid: Laid, left_out: list[str]) -> None:
    # the counts are read apart from the rows, so neither waits on the other
    if laid.complete("job_counts"):
        by = (
            "table and jobStatus"
            if "job_counts" not in laid.via
            else f"jobStatus ({NO_TABLE})"
        )
        out["counts"] = {
            "source": f"{laid.read_by('job_counts')} as of {laid.as_of.get('job_counts')}, every job of the task by {by}",
            "as_of": down_to_second(laid.as_of.get("job_counts")),
            "clock": DATABASE,
            "rows": [
                {
                    **({"table": t} if t else {}),
                    "jobStatus": r["jobstatus"],
                    "n": r["count(*)"],
                }
                for t, r in laid.rows["job_counts"]
            ],
        }
    else:
        left_out.append(f"counts: {laid.incomplete.get('job_counts', 'not asked')}")
    if not laid.complete("job_rows"):
        left_out.append(
            f"job_rows, job_statuslog: {laid.incomplete.get('job_rows', 'not asked')}"
        )
        return
    states, source = (
        states_of(laid.responses.get("job_history"), "job")
        if laid.rows["job_rows"]
        else ([], "no jobs")
    )
    if states is None:
        left_out.append(f"job_rows, job_statuslog: {source}")
        return
    by_pandaid: dict[str, list[dict]] = {}
    for s in states:
        by_pandaid.setdefault(str(s["pandaid"]), []).append(
            {k: v for k, v in s.items() if k != "pandaid"}
        )
    rows = []
    for table, r in laid.rows["job_rows"]:
        history = by_pandaid.get(str(r["pandaid"]), [])
        final = next((h["time"] for h in history if h["status"] in FINAL_STATES), None)
        rows.append(
            {
                **({"tbl": table} if table else {}),
                **{c: text(v) for c, v in r.items()},
                "t_final": final,
            }
        )
    where = (
        f"in {sorted({t for t, _ in laid.rows['job_rows'] if t})}; a PandaID in two tables is two rows"
        if "job_rows" not in laid.via
        else f"in every table, a row the same in two tables once; {NO_TABLE}"
    )
    out["job_rows"] = {
        "source": f"{laid.read_by('job_rows')} as of {laid.as_of.get('job_rows')}, the jobs of the task {where}",
        "as_of": down_to_second(laid.as_of.get("job_rows")),
        "clock": DATABASE,
        "rows": rows,
    }
    out["job_statuslog"] = {
        "source": source,
        **(bounds_of(laid.responses["job_history"]) if laid.rows["job_rows"] else {}),
        "by_pandaid": by_pandaid,
    }


Answer = list[tuple[str | None, dict, set | None, list[dict]]]


def _task_jobs_read(laid: Laid, spellings: dict[str, dict[str, str]]) -> Answer | None:
    if not laid.complete("job_rows"):
        return None
    read = {
        "source": f"{laid.read_by('job_rows')} as of {laid.as_of.get('job_rows')}",
        "as_of": down_to_second(laid.as_of.get("job_rows")),
        "clock": DATABASE,
    }
    by_table: dict[str | None, list[dict]] = {}
    for table, r in laid.rows["job_rows"]:
        by_table.setdefault(table, []).append(columns(r, spellings["JobSpec"], set()))
    return [(t, read, None, rows) for t, rows in by_table.items()]


#: where the rows a link names are in a fetch record, by where it leads: for each table, the table, how
#: they were read, the values the call was asked with (None where it was asked by the key alone) and the
#: rows as their class spells them; None where that answer is not complete
LINK_ANSWERS = {
    "JobSpec.jediTaskID": _task_jobs_read,
}
#: the part answering a class's status histories, and how :func:`states_of` reads it
HISTORIES = {
    "JobSpec": ("job_history", "job"),
    "JediTaskSpec": ("task_history", "task"),
}


def linked(
    laid: Laid,
    key_class: str,
    key: int,
    raw: dict | None,
    read: dict,
    spellings: dict[str, dict[str, str]],
    tables: Tables,
) -> list[dict]:
    """The rows each link from the key's rows named: one entry per link and table, with the values it asked.

    The rows a link holds in its source row's answer (a job's files) are all
    that link's; of an answer asked for several links, a link's are those
    whose ``to`` column holds one of its asked values.
    """
    held = held_rows(key_class, raw)
    out = []
    for cls, got in held.items():
        for link in links_from(cls):
            values = sorted(values_by(link, got, key_class, key, tables))
            if not values or (link.held and not got):
                continue
            answers: list[tuple[str | None, dict, set | None, list[dict]]] | None
            if link.held:
                spelling = spellings[link.dst_class]
                answers = [
                    (
                        None,
                        read,
                        None,
                        [columns(r, spelling, set()) for r in held[link.dst_class]],
                    )
                ]
            else:
                answers = LINK_ANSWERS[link.dst](laid, spellings)
                if answers is None:
                    continue
            forms, to = set(values), link.dst.partition(".")[2]
            for table, how, sent, rows in answers:
                if not (asked := sorted(forms if sent is None else forms & sent)):
                    continue
                named = {str(v) for v in asked}
                out.append(
                    {
                        "class": link.dst_class,
                        "via": link.via(),
                        "asked": asked,
                        **({"table": table} if table else {}),
                        **how,
                        "rows": [
                            r
                            for r in rows
                            if link.held or to not in r or str(r[to]) in named
                        ],
                    }
                )
    return out


def statuslogs(steps: list[dict], key: int | str, tables: Tables) -> dict:
    """Each class's status histories that were answered, by the key of the row each belongs to, each with the source
    and bounds of the call that read it (a rows step's answer reads one task's per call); every key asked is there."""
    part_of = {part: (cls, kind) for cls, (part, kind) in HISTORIES.items()}
    out: dict[str, dict] = {}
    for step in steps:
        if step["part"] not in part_of:
            continue
        cls, kind = part_of[step["part"]]
        response, request = step["response"], step["request"]
        states, source = states_of(response, kind)
        if states is None:
            continue
        mine = request.get("task_id", key)
        by_key: dict[str, list[dict]] = {
            str(k): [] for k in request.get("job_ids") or [mine]
        }
        for s in states:
            by_key.setdefault(str(s.get("pandaid", mine)), []).append(
                {k: v for k, v in s.items() if k != "pandaid"}
            )
        read = {"source": source, **bounds_of(response)}
        entry = out.setdefault(cls, {"key": f"{cls}.{tables.key[cls]}", "by_key": {}})
        entry["by_key"].update({k: {**read, "states": v} for k, v in by_key.items()})
    return out


def lay_statuslogs(built: dict, laid: dict) -> dict:
    """The fetch's ``statuslogs`` with the rows step's *laid* over it: a class's key read again is the later's."""
    out = {cls: {**e, "by_key": dict(e["by_key"])} for cls, e in built.items()}
    for cls, e in laid.items():
        out.setdefault(cls, {"key": e["key"], "by_key": {}})["by_key"].update(
            e["by_key"]
        )
    return out
