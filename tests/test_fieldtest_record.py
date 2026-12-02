"""The recording step: lists, files and what they cover, greps, and one record per ask (fieldtest.record)."""

from __future__ import annotations

import datetime
import json
import re

import pytest

from bamboo.scripts.panda.fieldtest import record as R
from bamboo.scripts.panda.fieldtest.run import FieldTestError

NOW = datetime.datetime(2026, 10, 14, 11, 50, 0)
SERVER = ("aipanda093.cern.ch", "aipanda095.cern.ch")
JEDI = ("aipanda082.cern.ch",)


def answer(rows: dict[str, dict]) -> dict:
    """A per-machine response as get_result gives it."""
    return {
        "success": True,
        "data": {
            "overall_status": "complete",
            "expected_machines": list(rows),
            "results": [
                {
                    "machine_name": m,
                    "status": r.get("status", "done"),
                    "truncated": r.get("truncated", False),
                    "error_msg": r.get("error"),
                    "return_code": None,
                    "result": json.dumps(r["result"]) if "result" in r else None,
                }
                for m, r in rows.items()
            ],
        },
    }


def entry(name: str, mtime: str, size: int = 1000) -> dict:
    return {"name": name, "size": size, "mtime": mtime}


def rec(offset: int, *lines: str, head: bool = True) -> dict:
    return {"offset": offset, "head": head, "lines": list(lines), "cut": False}


class FakePanda:
    """list_logs and grep_log over a dict of files per machine; each grep answers from *greps* by (machine, file),
    and each pattern grep from *patterns*, by default with no record.  A grep's call and a callable reply carry its
    window, ``(since, until)`` or None."""

    def __init__(
        self,
        lists: dict[str, dict[str, dict]],
        greps: dict[tuple[str, str], list],
        now=NOW,
        patterns: dict[tuple[str, str], list] | None = None,
    ) -> None:
        self.lists, self.greps = lists, greps
        self.patterns = patterns or {}
        self.clock = now
        self.calls: list[tuple] = []

    def parts(self) -> R.Parts:
        return R.Parts(
            list_logs=self.list_logs,
            grep_log=self.grep_log,
            now=lambda: self.clock,
            sleep=self.sleep,
        )

    async def sleep(self, seconds: float) -> None:
        self.clock += datetime.timedelta(seconds=seconds)

    async def list_logs(self, *, service=None, machine=None, log_names=None, **_):
        self.calls.append(("list", service or machine, tuple(log_names or ())))
        rows = (
            self.lists[service]
            if service
            else {machine: self.lists["by machine"][machine]}
        )
        if (
            machine
        ):  # the machine is in that state from now on, as its service lists it too
            for s in ("server", "jedi"):
                if machine in self.lists.get(s, {}):
                    self.lists[s][machine] = self.lists["by machine"][machine]
        out = {}
        for m, r in rows.items():
            r = dict(r)
            if "result" in r and not r.get("ignores_names"):
                r["result"] = [
                    e
                    for e in r["result"]
                    if any(
                        e["name"] == n or e["name"].startswith(n + "-")
                        for n in log_names
                    )
                ]
            out[m] = r
        return answer(out)

    async def grep_log(
        self,
        log_filename,
        fixed_strings=None,
        *,
        pattern=None,
        machine=None,
        since=None,
        until=None,
        **_,
    ):
        window = (since, until) if since or until else None
        if pattern is not None:
            self.calls.append(("pattern", machine, log_filename, pattern, window))
            replies = self.patterns.get((machine, log_filename)) or [
                {"result": {"records": [], "window": None}}
            ]
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
            return answer({machine: reply})
        self.calls.append(("grep", machine, log_filename, tuple(fixed_strings), window))
        replies = self.greps[(machine, log_filename)]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if callable(reply):
            reply = reply(fixed_strings, window)
        return answer({machine: reply})


def lists_with(
    server: dict[str, list[dict]], jedi: dict[str, list[dict]] | None = None
) -> dict:
    return {
        "server": {m: {"result": e} for m, e in server.items()},
        "jedi": {m: {"result": e} for m, e in (jedi or {m: [] for m in JEDI}).items()},
    }


def ask(
    name: str, strings: list[str], window: tuple[str, str], machine: str | None = None
) -> dict:
    return {
        "ask": {
            "name": name,
            "service": "unsettled",
            "machine": machine,
            "strings": sorted(strings),
            "window": list(window),
            "whole_records": True,
        },
        "step": "H2",
        "why": "test",
    }


async def run_round(tmp_path, panda: FakePanda, asks: list[dict], max_wait=3600):
    return await R.record_round(
        asks, tmp_path, panda.parts(), datetime.timedelta(seconds=max_wait)
    )


async def run(tmp_path, panda: FakePanda, asks: list[dict], max_wait=3600):
    """A round none of whose asks is deferred: the file written and its records."""
    path, records, deferred = await run_round(tmp_path, panda, asks, max_wait)
    assert deferred == []
    return path, records


ADDER = "panda-adder.log"
ADDER_FILES = [
    entry("panda-adder.log", "2026-10-14 11:49:00", 50_000),
    entry("panda-adder.log-20261013.gz", "2026-10-13 07:11:35"),
    entry("panda-adder.log-20261014.gz", "2026-10-14 06:59:58"),
    entry("panda-DBProxy.log-20261014.gz", "2026-10-14 07:00:01"),
]


def found(
    *records, first="2026-10-14 07:00:05,000", offset=0, end=None, cut=False
) -> dict:
    """An answer of *records*; its window, read only for the current file, runs to the file's end unless *end*."""
    return {
        "result": {
            "records": list(records),
            "window": {
                "offset": offset,
                "first_stamp": first,
                "end": None if end is None else offset + 1000,
                "end_stamp": end,
                "cut": cut,
            },
        }
    }


async def test_a_rotated_file_covers_from_the_rotation_before_it_to_its_own_plus_the_margin(
    tmp_path,
):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {
            (SERVER[0], "panda-adder.log-20261014.gz"): [
                found(rec(10, "2026-10-14 06:30:00,1 x 7339"))
            ]
        },
    )
    # the round also asks of panda-DBProxy.log (of a machine that holds none), so the list holds its files too
    asks = [
        ask(ADDER, ["7339"], ("2026-10-14 06:30:00", "2026-10-14 06:30:00"), SERVER[0]),
        ask(
            "panda-DBProxy.log",
            ["7339"],
            ("2026-10-14 06:30:00", "2026-10-14 06:30:00"),
            SERVER[1],
        ),
    ]
    _, (r, other) = await run(tmp_path, panda, asks)
    assert other["machines"][SERVER[1]]["status"] == "no such log"
    (f,) = r["machines"][SERVER[0]]["files"]
    # the machine rotated at 07:00:01 that day (its DBProxy's mtime), not at the adder's own 06:59:58
    assert f["covers"] == ["2026-10-13 07:11:35", "2026-10-14 07:10:01"]
    assert f["covers_to"] == "rotation"
    assert f["margin_s"] == 600 and f["status"] == "answered"
    assert [x["offset"] for x in f["records"]] == [10]


async def test_a_process_stdout_log_is_read_by_its_rotated_files_as_a_panda_log(
    tmp_path,
):
    # panda-server's log API takes panda_<service>_std(out|err).log and its rotated files (is_log_file, deployed
    # 2026-12-01): the daemon master writes its kills of a worker there, and a round reads its day files as any log
    stdout = "panda_daemon_stdout.log"
    files = [
        entry(stdout, "2026-10-14 11:49:00", 50_000),
        entry(f"{stdout}-20261013.gz", "2026-10-13 07:11:35"),
        entry(f"{stdout}-20261014.gz", "2026-10-14 06:59:58"),
        entry("panda-DBProxy.log-20261014.gz", "2026-10-14 07:00:01"),
    ]
    panda = FakePanda(
        lists_with({SERVER[0]: files, SERVER[1]: []}),
        {
            (SERVER[0], f"{stdout}-20261014.gz"): [
                found(rec(10, "2026-10-14 06:30:00,1 x 7339"))
            ]
        },
    )
    asks = [
        ask(
            stdout, ["7339"], ("2026-10-14 06:30:00", "2026-10-14 06:30:00"), SERVER[0]
        ),
        ask(
            "panda-DBProxy.log",
            ["7339"],
            ("2026-10-14 06:30:00", "2026-10-14 06:30:00"),
            SERVER[1],
        ),
    ]
    _, (r, _) = await run(tmp_path, panda, asks)
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["file"] == f"{stdout}-20261014.gz" and f["status"] == "answered"
    assert f["covers"] == ["2026-10-13 07:11:35", "2026-10-14 07:10:01"]
    assert [x["offset"] for x in f["records"]] == [10]
    assert (
        R.DATED.match("panda_jedi_stderr.log-20261014")["log"]
        == "panda_jedi_stderr.log"
    )
    assert not R.DATED.match("panda_server_access_log-20261014.gz")


async def test_a_window_across_a_rotation_reads_both_files_and_the_tail_covers_from_its_first_stamp(
    tmp_path,
):
    greps = {
        (SERVER[0], "panda-adder.log-20261014.gz"): [
            found(rec(10, "2026-10-14 06:59:59,1 a 7339"))
        ],
        (SERVER[0], ADDER): [
            found(
                rec(5, "2026-10-14 07:01:00,1 b 7339"),
                first="2026-10-14 07:00:30,000",
                offset=0,
            )
        ],
    }
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    _, (r,) = await run(
        tmp_path,
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-10-14 06:55:00", "2026-10-14 07:05:00"),
                SERVER[0],
            )
        ],
    )
    gz, cur = r["machines"][SERVER[0]]["files"]
    assert gz["file"] == "panda-adder.log-20261014.gz" and cur["file"] == ADDER
    # read from its first byte, with a line older than the list: the file listed, from the rotation before it (the
    # adder's own mtime: the round asked of no other log)
    assert (
        cur["covers"] == ["2026-10-14 06:59:58", "2026-10-14 11:50:00"]
        and cur["covers_from"] == "rotation"
    )
    assert "margin_s" not in cur


async def test_a_tail_that_began_inside_the_file_covers_from_its_first_stamp_and_none_without_one(
    tmp_path,
):
    greps = {(SERVER[0], ADDER): [found(first="2026-10-14 09:00:00,000", offset=4000)]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    _, (r,) = await run(
        tmp_path,
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-10-14 10:00:00", "2026-10-14 10:00:00"),
                SERVER[0],
            )
        ],
    )
    (cur,) = r["machines"][SERVER[0]]["files"]
    assert (
        cur["covers"] == ["2026-10-14 09:00:00", "2026-10-14 11:50:00"]
        and cur["covers_from"] == "first_stamp"
    )
    greps = {(SERVER[0], ADDER): [found(first=None, offset=4000)]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    _, (r,) = await run(
        tmp_path / "b",
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-10-14 10:00:00", "2026-10-14 10:00:00"),
                SERVER[0],
            )
        ],
    )
    assert r["machines"][SERVER[0]]["files"][0]["covers"] is None


async def test_an_empty_file_read_from_its_first_byte_covers_from_its_mtime(tmp_path):
    # aipanda095 lists a panda-JediDBProxy.log of 0 bytes last written 2025-12-19 (2026-10-14)
    log = "panda-JediDBProxy.log"
    greps = {(SERVER[1], log): [found(first=None, offset=0)]}
    panda = FakePanda(
        lists_with({SERVER[0]: [], SERVER[1]: [entry(log, "2025-12-19 15:30:35", 0)]}),
        greps,
    )
    _, (r,) = await run(
        tmp_path,
        panda,
        [ask(log, ["7358"], ("2026-10-14 10:00:00", "2026-10-14 10:00:00"), SERVER[1])],
    )
    (cur,) = r["machines"][SERVER[1]]["files"]
    assert cur["covers"] == ["2025-12-19 15:30:35", "2026-10-14 11:50:00"]
    assert cur["covers_from"] == "unstamped" and cur["covers_to"] == "asked"
    assert cur["status"] == "answered" and cur["error"] is None and cur["records"] == []
    # nothing more to read: asked once
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1


async def test_an_unstamped_current_file_covers_from_the_earlier_of_its_rotation_and_its_mtime(
    tmp_path,
):
    # aipanda098's panda-copyArchive.log was made at 08:24:45, a second after its rotation at 08:24:44, and held no
    # stamped line: from its mtime it left 08:24:44 unsettled (NJE-7425252125, 2026-11-15)
    made_late = [
        entry(ADDER, "2026-10-14 06:59:59", 0),
        entry("panda-adder.log-20261014.gz", "2026-10-14 06:59:58"),
    ]
    # an empty file older than its machine's last rotated one keeps its mtime
    old_empty = [
        entry(ADDER, "2026-10-13 05:00:00", 0),
        entry("panda-adder.log-20261013.gz", "2026-10-13 07:11:35"),
    ]
    greps = {
        (SERVER[0], ADDER): [found(first=None, offset=0)],
        (SERVER[1], ADDER): [found(first=None, offset=0)],
    }
    panda = FakePanda(lists_with({SERVER[0]: made_late, SERVER[1]: old_empty}), greps)
    window = ("2026-10-14 10:00:00", "2026-10-14 10:00:00")
    _, records = await run(
        tmp_path,
        panda,
        [
            ask(ADDER, ["7339"], window, SERVER[0]),
            ask(ADDER, ["7340"], window, SERVER[1]),
        ],
    )
    covers = {
        m: [f["covers"] for f in r["machines"][m]["files"] if f["file"] == ADDER]
        for r in records
        for m in r["machines"]
    }
    assert covers == {
        SERVER[0]: [["2026-10-14 06:59:58", "2026-10-14 11:50:00"]],
        SERVER[1]: [["2026-10-13 05:00:00", "2026-10-14 11:50:00"]],
    }


async def test_the_current_file_is_read_over_its_asks_windows_and_covers_to_the_record_the_read_stopped_before(
    tmp_path,
):
    # one grep for both asks, from the earliest start to past the latest end, each widened by the querier's EDGE
    reply = found(
        rec(5, "2026-10-14 09:00:00,1 a 7339"),
        rec(6, "2026-10-14 10:00:05,1 b 7340"),
        first="2026-10-14 08:49:00",
        offset=4000,
        end="2026-10-14 10:11:06",
    )
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], ADDER): [reply]},
    )
    asks = [
        ask(ADDER, ["7339"], ("2026-10-14 09:00:00", "2026-10-14 09:00:00"), SERVER[0]),
        ask(ADDER, ["7340"], ("2026-10-14 10:00:00", "2026-10-14 10:00:05"), SERVER[0]),
    ]
    _, (a, b) = await run(tmp_path, panda, asks)
    assert [c for c in panda.calls if c[0] == "grep"] == [
        (
            "grep",
            SERVER[0],
            ADDER,
            ("7339", "7340"),
            ("2026-10-14 08:50:00", "2026-10-14 10:10:06"),
        )
    ]
    fa, fb = a["machines"][SERVER[0]]["files"][0], b["machines"][SERVER[0]]["files"][0]
    assert (
        fa["covers"] == fb["covers"] == ["2026-10-14 08:49:00", "2026-10-14 10:11:06"]
    )
    assert fa["covers_from"] == "first_stamp" and fa["covers_to"] == "end_stamp"
    assert fa["since_until"] == ["2026-10-14 08:50:00", "2026-10-14 10:10:06"]
    assert [x["offset"] for x in fa["records"]] == [5]
    assert [x["offset"] for x in fb["records"]] == [6]


async def test_a_window_cut_at_1_gib_is_read_on_from_the_record_it_stopped_before(
    tmp_path,
):
    replies = [
        found(
            rec(5, "2026-10-14 09:00:00,1 a 7339"),
            first="2026-10-14 08:49:00",
            offset=4000,
            end="2026-10-14 09:30:00",
            cut=True,
        ),
        found(
            rec(9, "2026-10-14 10:00:00,1 b 7339"),
            first="2026-10-14 09:28:59",
            offset=900_000,
            end="2026-10-14 10:11:06",
        ),
    ]
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], ADDER): replies},
    )
    w = ("2026-10-14 09:00:00", "2026-10-14 10:00:05")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    assert [c[4] for c in panda.calls if c[0] == "grep"] == [
        ("2026-10-14 08:50:00", "2026-10-14 10:10:06"),
        ("2026-10-14 09:30:00", "2026-10-14 10:10:06"),
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["covers"] == ["2026-10-14 08:49:00", "2026-10-14 10:11:06"]
    assert [x["offset"] for x in f["records"]] == [5, 9] and not f["truncated"]


async def test_a_cut_past_the_asked_end_is_not_read_on(tmp_path):
    # the server's own 60 s past until is all the cut left out
    reply = found(
        rec(5, "2026-10-14 10:00:00,1 a 7339"),
        first="2026-10-14 09:49:00",
        offset=4000,
        end="2026-10-14 10:10:30",
        cut=True,
    )
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], ADDER): [reply]},
    )
    w = ("2026-10-14 10:00:00", "2026-10-14 10:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1
    (f,) = r["machines"][SERVER[0]]["files"]
    # the file goes on past the record the read stopped before
    assert f["covers"] == ["2026-10-14 09:49:00", "2026-10-14 10:10:30"]
    assert f["covers_to"] == "end_stamp"


async def test_a_machine_whose_processor_predates_the_window_reads_the_whole_current_file(
    tmp_path,
):
    # it ignores since and until, greps the whole file and says no window: the file listed, from its rotation
    reply = {
        "result": {"records": [rec(5, "2026-10-14 10:00:00,1 a 7339")], "window": None}
    }
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], ADDER): [reply]},
    )
    w = ("2026-10-14 10:00:00", "2026-10-14 10:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["covers"] == ["2026-10-14 06:59:58", "2026-10-14 11:50:00"]
    assert f["covers_from"] == "rotation" and f["status"] == "answered"
    assert f["covers_to"] == "asked"
    assert [x["offset"] for x in f["records"]] == [5]


async def test_the_oldest_file_has_no_start(tmp_path):
    greps = {(SERVER[0], "panda-adder.log-20261013.gz"): [found()]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    _, (r,) = await run(
        tmp_path,
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-09-01 00:00:00", "2026-09-01 00:00:00"),
                SERVER[0],
            )
        ],
    )
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["covers"][0] is None


def keep_list(directory, machine: str, *entries: dict) -> None:
    """A list answer an earlier round kept in *directory*, of *machine*'s *entries*."""
    d = directory / "answers-r0-20261012T120000"
    d.mkdir(parents=True, exist_ok=True)
    body = {
        "asked_at": "2026-10-12 12:00:00",
        "log_names": [ADDER],
        "response": answer({machine: {"result": list(entries)}}),
    }
    n = len(list(d.iterdir())) + 1
    (d / f"{n:04d}-list-server.json").write_text(json.dumps(body))


@pytest.mark.parametrize(
    "kept, start",
    [
        (
            [entry("panda-adder.log-20261012.gz", "2026-10-12 07:05:00")],
            "2026-10-12 07:05:00",
        ),
        # not the day before: what lies between is not known
        ([entry("panda-adder.log-20261011.gz", "2026-10-11 07:05:00")], None),
        # an mtime past the file's own is no start
        ([entry("panda-adder.log-20261012.gz", "2026-10-13 09:00:00")], None),
        # two lists differ: the later
        (
            [
                entry("panda-adder.log-20261012.gz", "2026-10-12 07:05:00"),
                entry("panda-adder.log-20261012.gz", "2026-10-12 07:06:10"),
            ],
            "2026-10-12 07:06:10",
        ),
    ],
)
async def test_the_oldest_file_starts_at_the_mtime_a_kept_list_showed_of_the_day_before(
    tmp_path, kept, start
):
    for e in kept:
        keep_list(tmp_path, SERVER[0], e)
    greps = {(SERVER[0], "panda-adder.log-20261013.gz"): [found()]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    w = ("2026-10-12 12:00:00", "2026-10-12 12:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["file"] == "panda-adder.log-20261013.gz"
    assert f["covers"][0] == start


async def test_again_records_an_ask_whose_oldest_file_had_no_start_once_a_kept_list_gives_it(
    tmp_path,
):
    a = ask(ADDER, ["7339"], ("2026-10-12 12:00:00", "2026-10-12 12:00:00"), SERVER[0])
    greps = {(SERVER[0], "panda-adder.log-20261013.gz"): [found()]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    _, (r,) = await run(tmp_path, panda, [a])
    assert r["machines"][SERVER[0]]["files"][0]["covers"][0] is None
    none_kept = R.kept_mtimes(R.kept_lists(tmp_path), {ADDER})
    assert R.again_asks(tmp_path, none_kept) == []
    keep_list(
        tmp_path, SERVER[0], entry("panda-adder.log-20261012.gz", "2026-10-12 07:05:00")
    )
    kept = R.kept_mtimes(R.kept_lists(tmp_path), {ADDER})
    asks = R.again_asks(tmp_path, kept)
    assert asks == [{"ask": a["ask"]}]
    greps_before = [c for c in panda.calls if c[0] != "list"]
    ((path, (r2,), deferred),) = await R.record_rounds(
        [(asks, tmp_path)], panda.parts(), datetime.timedelta(seconds=3600), None, True
    )
    assert path.name == "records-r2.jsonl" and deferred == []
    assert r2["round"] == 2 and r2["replaces"] == 1
    assert r2["machines"][SERVER[0]]["files"][0]["covers"][0] == "2026-10-12 07:05:00"
    # the file's answer is read from the first round's: no grep is asked again
    assert [c for c in panda.calls if c[0] != "list"] == greps_before
    assert R.again_asks(tmp_path, kept) == []


async def test_the_machine_an_ask_names_is_not_listed_or_holds_no_such_log(tmp_path):
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {})
    asks = [
        ask(
            ADDER,
            ["1"],
            ("2026-10-14 10:00:00", "2026-10-14 10:00:00"),
            "aipanda999.cern.ch",
        ),
        ask(ADDER, ["1"], ("2026-10-14 10:00:00", "2026-10-14 10:00:00"), SERVER[1]),
    ]
    _, (a, b) = await run(tmp_path, panda, asks)
    assert a["machines"] == {
        "aipanda999.cern.ch": {
            "service": None,
            "status": "not listed",
            "error": None,
            "files": [],
        }
    }
    assert (
        b["machines"][SERVER[1]]["status"] == "no such log"
        and b["machines"][SERVER[1]]["service"] == "server"
    )


async def test_a_list_cut_or_listing_names_not_asked_is_not_known(tmp_path):
    lists = lists_with(
        {
            SERVER[0]: ADDER_FILES,
            SERVER[1]: [entry("panda-Entry.log", "2026-10-14 11:00:00")],
        }
    )
    lists["server"][SERVER[1]]["ignores_names"] = True
    lists["jedi"] = {JEDI[0]: {"result": [], "truncated": True}}
    greps = {(SERVER[0], ADDER): [found(first="2026-10-14 07:00:30,000")]}
    panda = FakePanda(lists, greps)
    _, (r,) = await run(
        tmp_path,
        panda,
        [ask(ADDER, ["7339"], ("2026-10-14 10:00:00", "2026-10-14 10:00:00"))],
    )
    assert (
        r["machines"][SERVER[1]]["status"] == "list cut"
        and "log_names not honoured" in r["machines"][SERVER[1]]["error"]
    )
    assert r["machines"][JEDI[0]]["status"] == "list cut"
    assert r["machines"][SERVER[0]]["status"] == "listed"


async def test_asks_of_one_file_share_a_grep_and_each_record_keeps_its_own_strings(
    tmp_path,
):
    reply = found(
        rec(1, "2026-10-14 06:00:00,1 a 111"),
        rec(2, "2026-10-14 06:00:01,1 b 222"),
        rec(3, "x 111", head=False),
    )
    greps = {(SERVER[0], "panda-adder.log-20261014.gz"): [reply]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    _, (a, b) = await run(
        tmp_path,
        panda,
        [ask(ADDER, ["111"], w, SERVER[0]), ask(ADDER, ["222"], w, SERVER[0])],
    )
    assert [c for c in panda.calls if c[0] == "grep"] == [
        ("grep", SERVER[0], "panda-adder.log-20261014.gz", ("111", "222"), None)
    ]
    fa, fb = a["machines"][SERVER[0]]["files"][0], b["machines"][SERVER[0]]["files"][0]
    assert [x["offset"] for x in fa["records"]] == [1] and fa["fragments"] == 1
    assert [x["offset"] for x in fb["records"]] == [2] and fb["fragments"] == 0


async def test_a_cut_answer_with_no_stamped_record_is_asked_again_in_halves_and_a_string_cut_alone_marks_its_files(
    tmp_path,
):
    def reply(strings, _tail):
        if len(strings) > 1 or strings == ["111"]:
            return {**found(rec(1, "a 111")), "truncated": True}
        return found(rec(2, "b 222"))

    greps = {(SERVER[0], "panda-adder.log-20261014.gz"): [reply]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    _, (a, b) = await run(
        tmp_path,
        panda,
        [ask(ADDER, ["111"], w, SERVER[0]), ask(ADDER, ["222"], w, SERVER[0])],
    )
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [
        ("111", "222"),
        ("111",),
        ("222",),
    ]
    assert a["machines"][SERVER[0]]["files"][0]["truncated"] is True
    assert b["machines"][SERVER[0]]["files"][0]["truncated"] is False


async def test_a_cut_answer_of_several_is_the_cut_answer_of_the_strings_that_filled_it_and_the_rest_are_asked_again(
    tmp_path,
):
    # pin m's round 6 (2026-10-31): halving threw each cut answer away, 1012 of 1737 greps; one string filled
    # 97-99.7% of a file's first cut answer, and the strings not cut alone held 2.3 MB in aipanda085's 649
    busy = [rec(10 * i, f"2026-10-13 07:{12 + i:02d}:00,1 a 111") for i in range(1, 41)]
    rare = rec(185, "2026-10-13 07:30:30,5 b 222")

    def reply(strings, _tail):
        # cut in its first hour of the file's 24: "111" holds 40 of 41 records
        if "111" in strings:
            return {**found(*busy[:18], rare, *busy[18:]), "truncated": True}
        return found(rare, rec(1000, "2026-10-14 05:00:00,1 c 333"))

    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {(SERVER[0], DAY): [reply]}
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    _, (a, b, c) = await run(
        tmp_path, panda, [ask(ADDER, [s], w, SERVER[0]) for s in ("111", "222", "333")]
    )
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [
        ("111", "222", "333"),
        ("222", "333"),
    ]
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern(
            {"111": [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:01"))]}
        )
    ]
    fa, fb, fc = (r["machines"][SERVER[0]]["files"][0] for r in (a, b, c))
    assert fa["truncated"] is True and [x["offset"] for x in fa["records"]] == list(
        range(10, 410, 10)
    )
    assert fa["read"] == {
        "111": [
            [fa["covers"][0], "2026-10-13 07:51:59"],
            ["2026-10-14 05:50:00", "2026-10-14 06:10:01"],
        ]
    }
    assert fb["truncated"] is False and [x["offset"] for x in fb["records"]] == [185]
    assert fc["truncated"] is False and [x["offset"] for x in fc["records"]] == [1000]


def test_a_string_fills_a_cut_answer_when_it_holds_as_large_a_part_of_it_as_the_part_of_the_file_read():
    lo, hi = t("2026-10-14 00:00:00"), t("2026-10-14 10:00:00")
    one = [rec(1, "2026-10-14 01:00:00,1 111"), rec(2, "2026-10-14 01:00:00,2 222")]
    # an answer that read a tenth of the file: each string holds half of it
    assert R.filled_by(one, ["111", "222", "333"], lo, hi) == ["111", "222"]
    # one that read nine tenths: neither half fills it, so neither would fill a page alone
    late = [rec(1, "2026-10-14 09:00:00,1 111"), rec(2, "2026-10-14 09:00:00,2 222")]
    assert R.filled_by(late, ["111", "222"], lo, hi) == []
    # no stamped record, or a file whose start is not known: nothing to measure by
    assert R.filled_by([rec(1, "111")], ["111", "222"], lo, hi) == []
    assert R.filled_by(one, ["111", "222"], None, hi) == []


async def test_a_half_whose_grep_fails_defers_the_asks_of_its_strings_alone(tmp_path):
    day = "panda-adder.log-20261014.gz"

    def reply(strings, _tail):
        if len(strings) > 2:  # no stamped record: halved
            return {**found(rec(1, "a 111")), "truncated": True}
        if strings == ["111", "222"]:
            return {"status": "failed", "error": "timeout"}
        return found(rec(3, "2026-10-14 06:00:00,3 c 333"), rec(4, "d 444"))

    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {(SERVER[0], day): [reply]}
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    asks = [ask(ADDER, [s], w, SERVER[0]) for s in ("111", "222", "333", "444")]
    _, records, deferred = await run_round(tmp_path, panda, asks)
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [
        ("111", "222", "333", "444"),
        *[("111", "222")] * (1 + R.TIMEOUT_RETRIES),
        ("333", "444"),
    ]
    assert [d["ask"]["strings"] for d in deferred] == [["111"], ["222"]]
    assert {w for d in deferred for w in d["why"]} == {
        f"{SERVER[0]} {day}: failed: timeout"
    }
    assert [r["ask"]["strings"] for r in records] == [["333"], ["444"]]
    f333, f444 = (r["machines"][SERVER[0]]["files"][0] for r in records)
    assert f333["status"] == "answered" and [x["offset"] for x in f333["records"]] == [
        3
    ]
    assert f444["status"] == "answered" and [x["offset"] for x in f444["records"]] == [
        4
    ]


async def test_a_grep_stopped_at_the_timeout_is_asked_again_and_its_answer_taken(
    tmp_path,
):
    day = "panda-adder.log-20261014.gz"
    replies = [
        {"status": "failed", "error": "timeout"},
        found(rec(1, "2026-10-14 06:00:00,1 a 7339")),
    ]
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {(SERVER[0], day): replies}
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [("7339",), ("7339",)]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["status"] == "answered" and [x["offset"] for x in f["records"]] == [1]
    assert [q["error"] for q in r["requests"]] == ["timeout", None]


@pytest.mark.parametrize(
    "error, greps", [("timeout", 1 + R.TIMEOUT_RETRIES), ("killed", 1)]
)
async def test_a_grep_is_asked_again_only_after_a_timeout_and_only_so_often(
    tmp_path, error, greps
):
    day = "panda-adder.log-20261014.gz"
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], day): [{"status": "failed", "error": error}]},
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, records, (d,) = await run_round(
        tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])]
    )
    assert len([c for c in panda.calls if c[0] == "grep"]) == greps
    assert records == [] and d["why"] == [f"{SERVER[0]} {day}: failed: {error}"]


async def test_a_day_being_compressed_is_waited_for_and_read_when_done(tmp_path):
    plain = [entry("panda-adder.log-20261014", "2026-10-14 07:00:03"), *ADDER_FILES[:2]]
    lists = lists_with({SERVER[0]: plain, SERVER[1]: []})
    lists["by machine"] = {SERVER[0]: {"result": ADDER_FILES}}
    greps = {(SERVER[0], "panda-adder.log-20261014.gz"): [found(rec(1, "a 7339"))]}
    panda = FakePanda(lists, greps)
    _, (r,) = await run(
        tmp_path,
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-10-14 06:00:00", "2026-10-14 06:00:00"),
                SERVER[0],
            )
        ],
    )
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["status"] == "answered" and [x["offset"] for x in f["records"]] == [1]
    # the plain file's mtime is its last write, when the processes stopped
    assert f["covers"][1] == "2026-10-14 07:10:03"
    assert panda.clock == NOW + R.COMPRESS_POLL


async def test_a_grep_refused_as_being_compressed_waits_and_a_day_past_its_next_is_unreadable(
    tmp_path,
):
    files = [
        entry("panda-adder.log", "2026-10-14 11:49:00"),
        entry("panda-adder.log-20261010.gz", "2026-10-10 07:00:00"),
        entry("panda-adder.log-20261011", "2026-10-11 07:00:00"),
    ]
    lists = lists_with({SERVER[0]: files, SERVER[1]: []})
    panda = FakePanda(lists, {})
    _, (r,) = await run(
        tmp_path,
        panda,
        [
            ask(
                ADDER,
                ["7339"],
                ("2026-10-11 06:00:00", "2026-10-11 06:00:00"),
                SERVER[0],
            )
        ],
    )
    (f,) = r["machines"][SERVER[0]]["files"]
    assert (
        f["status"] == "unreadable"
        and f["error"] == "being compressed past 2026-10-12 23:59:59"
    )
    assert not [c for c in panda.calls if c[0] == "grep"]


async def test_a_round_that_cannot_settle_writes_nothing(tmp_path):
    files = [
        entry("panda-adder.log", "2026-10-14 11:49:00"),
        entry("panda-adder.log-20261014", "2026-10-14 07:00:00"),
    ]
    lists = lists_with({SERVER[0]: files, SERVER[1]: []})
    lists["by machine"] = {SERVER[0]: {"result": files}}
    panda = FakePanda(lists, {})
    with pytest.raises(R.NotSettled):
        await run(
            tmp_path,
            panda,
            [
                ask(
                    ADDER,
                    ["7339"],
                    ("2026-10-14 06:00:00", "2026-10-14 06:00:00"),
                    SERVER[0],
                )
            ],
            max_wait=1200,
        )
    assert not list(tmp_path.glob("records-r*.jsonl"))


async def test_a_log_rotated_during_the_round_is_read_again_from_the_list_after(
    tmp_path,
):
    older = entry("panda-adder.log-20261013.gz", "2026-10-13 07:11:35")
    before = [entry(ADDER, "2026-10-14 11:49:00", 50_000), older]
    rotated = [
        entry(ADDER, "2026-10-14 11:50:00", 100),
        entry("panda-adder.log-20261014", "2026-10-14 11:49:30", 50_000),
        older,
    ]
    done = [
        rotated[0],
        entry("panda-adder.log-20261014.gz", "2026-10-14 11:49:30", 9_000),
        older,
    ]
    lists = lists_with({SERVER[0]: before, SERVER[1]: []})
    lists["by machine"] = {SERVER[0]: {"result": done}}

    def rotate(strings, tail):  # the machine rotates the log while its grep runs
        lists["server"][SERVER[0]] = {"result": rotated}
        return found(rec(1, "2026-10-14 10:00:00,1 a 7339"))

    day = "panda-adder.log-20261014.gz"
    greps = {
        (SERVER[0], ADDER): [rotate],
        (SERVER[0], day): [found(rec(7, "2026-10-14 10:00:00,1 a 7339"))],
    }
    panda = FakePanda(lists, greps)
    w = ("2026-10-14 10:00:00", "2026-10-14 10:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])])
    assert [c[2] for c in panda.calls if c[0] == "grep"] == [ADDER, day]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["file"] == day and f["status"] == "answered"
    assert [x["offset"] for x in f["records"]] == [7]
    assert [a["moved"] for a in r["list_logs"]["after"]] == [
        {f"{SERVER[0]} {ADDER}": f"{ADDER} rotated after it was listed (20261014)"},
        {},
    ]


async def test_a_file_that_still_changes_after_the_last_list_defers_its_asks(
    tmp_path,
):
    files = list(ADDER_FILES)
    lists = lists_with({SERVER[0]: files, SERVER[1]: []})
    day = "panda-adder.log-20261014.gz"

    def grow(strings, tail):
        files[2] = entry(day, "2026-10-14 06:59:58", files[2]["size"] + 1)
        return found(rec(1, "2026-10-14 06:00:00,1 a 7339"))

    panda = FakePanda(lists, {(SERVER[0], day): [grow]})
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, records, (d,) = await run_round(
        tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])]
    )
    assert records == []
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1 + R.RELIST_TRIES
    assert d["why"] == [
        f"{SERVER[0]} {day}: failed: not known to be the file listed after the greps: {day} was listed as 1002 bytes at"
        " 2026-10-14 06:59:58, now as 1003 bytes at 2026-10-14 06:59:58"
    ]


async def test_a_machine_whose_list_after_fails_is_listed_again_and_its_asks_deferred(
    tmp_path,
):
    lists = lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []})
    day = "panda-adder.log-20261014.gz"

    def fail_after(strings, tail):
        lists["server"][SERVER[0]] = {"status": "failed", "error": "boom"}
        return found(rec(1, "2026-10-14 06:00:00,1 a 7339"))

    panda = FakePanda(lists, {(SERVER[0], day): [fail_after]})
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, records, (d,) = await run_round(
        tmp_path, panda, [ask(ADDER, ["7339"], w, SERVER[0])]
    )
    assert records == []
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1
    # once before the greps and 1 + RELIST_TRIES times after, each by both services
    assert len([c for c in panda.calls if c[0] == "list"]) == 2 * (2 + R.RELIST_TRIES)
    assert d["why"] == [
        f"{SERVER[0]} {day}: failed: not known to be the file listed after the greps: the list after: list failed: boom"
    ]


async def test_a_later_round_reads_a_rotated_files_earlier_answer_again(tmp_path):
    greps = {
        (SERVER[0], "panda-adder.log-20261014.gz"): [
            found(rec(1, "2026-10-14 06:00:00,1 a 7339"))
        ]
    }
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    first = ask(
        ADDER, ["7339"], ("2026-10-14 06:00:00", "2026-10-14 06:00:00"), SERVER[0]
    )
    p1, _ = await run(tmp_path, panda, [first])
    wider = ask(
        ADDER, ["7339"], ("2026-10-14 05:00:00", "2026-10-14 06:00:00"), SERVER[0]
    )
    p2, (r,) = await run(tmp_path, panda, [wider])
    assert (p1.name, p2.name) == ("records-r1.jsonl", "records-r2.jsonl")
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1] and r["requests"][0][
        "reused"
    ].startswith("answers-r1-")


def by_string(strings, _tail):
    """A grep's answer: a record per string, at the offset of its first digit."""
    return found(
        *(rec(int(s[0]), f"2026-10-14 06:00:00,{s[0]} x {s}") for s in strings)
    )


async def test_a_later_round_asks_only_the_strings_no_earlier_answer_held(tmp_path):
    day = "panda-adder.log-20261014.gz"
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], day): [by_string]},
    )
    w1 = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    await run(tmp_path, panda, [ask(ADDER, [s], w1, SERVER[0]) for s in ("111", "222")])
    w2 = ("2026-10-14 05:00:00", "2026-10-14 06:00:00")
    _, (a, b) = await run(
        tmp_path, panda, [ask(ADDER, [s], w2, SERVER[0]) for s in ("111", "333")]
    )
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [("111", "222"), ("333",)]
    fa, fb = a["machines"][SERVER[0]]["files"][0], b["machines"][SERVER[0]]["files"][0]
    assert [x["offset"] for x in fa["records"]] == [1]
    assert [x["offset"] for x in fb["records"]] == [3]
    assert a["requests"][0]["reused"].startswith("answers-r1-")


async def test_a_held_strings_ask_is_answered_when_the_new_strings_grep_fails(
    tmp_path,
):
    day = "panda-adder.log-20261014.gz"

    def reply(strings, tail):
        if "333" in strings:
            return {"status": "failed", "error": "timeout"}
        return by_string(strings, tail)

    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {(SERVER[0], day): [reply]}
    )
    w1 = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    await run(tmp_path, panda, [ask(ADDER, ["111"], w1, SERVER[0])])
    w2 = ("2026-10-14 05:00:00", "2026-10-14 06:00:00")
    _, records, deferred = await run_round(
        tmp_path, panda, [ask(ADDER, [s], w2, SERVER[0]) for s in ("111", "333")]
    )
    assert [d["ask"]["strings"] for d in deferred] == [["333"]]
    (r,) = records
    (f,) = r["machines"][SERVER[0]]["files"]
    assert r["ask"]["strings"] == ["111"] and f["status"] == "answered"
    assert [x["offset"] for x in f["records"]] == [1]


DAY = "panda-adder.log-20261014.gz"


def t(s: str) -> datetime.datetime:
    return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


def cut_alone(cut_at: str, uncut: tuple[str, str] = ("222", "2026-10-14 06:30:00")):
    """A grep's answer where "111" alone is cut after its record at *cut_at*, and the *uncut* string is not."""

    def reply(strings, _tail):
        if len(strings) > 1:
            return {**found(rec(1, f"{cut_at},1 a 111")), "truncated": True}
        if strings == ["111"]:
            return {**found(rec(1, f"{cut_at},1 a 111")), "truncated": True}
        return found(rec(2, f"{uncut[1]},1 b {uncut[0]}"))

    return reply


async def test_a_cut_string_is_read_to_the_second_before_its_last_record_and_asked_again_by_pattern(
    tmp_path,
):
    # MR-T-53354737-queuedTime (2026-10-30): the file's other string ran past the cut one's last record, and the
    # querier read the window as searched; and the cut one's window lay past its cut
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={(SERVER[0], DAY): [found(rec(3, "2026-10-14 06:00:00,7 a 111"))]},
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["111", "222"], w, SERVER[0])])
    assert [c[3] for c in panda.calls if c[0] == "grep"] == [("111", "222"), ("222",)]
    wanted = {"111": [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:01"))]}
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern(wanted)
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["truncated"] is True and [x["offset"] for x in f["records"]] == [1, 2, 3]
    assert f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:50:00", "2026-10-14 06:10:01"],
    ]


async def test_an_uncut_file_says_nothing_of_what_was_searched(tmp_path):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    _, (a, b) = await run(
        tmp_path,
        panda,
        [ask(ADDER, ["111"], w, SERVER[0]), ask(ADDER, ["222"], w, SERVER[0])],
    )
    fa, fb = a["machines"][SERVER[0]]["files"][0], b["machines"][SERVER[0]]["files"][0]
    assert "searched" in fa and "searched" not in fb and fb["truncated"] is False
    assert fa["read"] == {"111": fa["searched"]} and "read" not in fb


async def test_a_continuation_cut_again_goes_on_from_its_last_records_second_while_it_gets_further(
    tmp_path,
):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={
            (SERVER[0], DAY): [
                {**found(rec(10, "2026-10-14 05:55:00,1 a 111")), "truncated": True},
                {**found(rec(11, "2026-10-14 05:55:00,9 a 111")), "truncated": True},
            ]
        },
    )
    w = ("2026-10-14 05:50:00", "2026-10-14 06:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["111"], w, SERVER[0])])
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern(
            {"111": [(t("2026-10-14 05:40:00"), t("2026-10-14 06:10:00"))]}
        ),
        R.continuation_pattern(
            {"111": [(t("2026-10-14 05:55:00"), t("2026-10-14 06:10:00"))]}
        ),
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1, 10, 11]
    assert f["status"] == "answered" and f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:40:00", "2026-10-14 05:54:59"],
    ]


async def test_a_page_past_a_windows_end_is_the_slacks_one_page_and_the_rest_of_it_goes_unread(
    tmp_path,
):
    # rnd14 (2026-11-20): MT-aborting-late's ask of its task's ID over 9 min went on through the abort's lines in the
    # 10 min after its window, 1 MB per 1.7 s of log on aipanda087
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={
            (SERVER[0], DAY): [
                {**found(rec(10, "2026-10-14 06:01:00,1 a 111")), "truncated": True},
                found(rec(11, "2026-10-14 06:05:00,1 a 111")),
            ]
        },
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    a = ask(ADDER, ["111"], w, SERVER[0])
    _, (r,) = await run(tmp_path, panda, [a])
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern(
            {"111": [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:00"))]}
        )
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1, 10]
    assert f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:50:00", "2026-10-14 06:00:59"],
    ]
    assert R.cut_asks(tmp_path) == []


async def test_a_page_that_stops_before_a_windows_start_is_followed_from_the_start(
    tmp_path,
):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={
            (SERVER[0], DAY): [
                {**found(rec(10, "2026-10-14 05:52:00,1 a 111")), "truncated": True},
                found(rec(11, "2026-10-14 06:00:00,1 a 111")),
            ]
        },
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["111"], w, SERVER[0])])
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern(
            {"111": [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:00"))]}
        ),
        R.continuation_pattern(
            {"111": [(t("2026-10-14 06:00:00"), t("2026-10-14 06:10:00"))]}
        ),
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1, 10, 11]
    assert f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:50:00", "2026-10-14 05:51:59"],
        ["2026-10-14 06:00:00", "2026-10-14 06:10:00"],
    ]


async def test_a_file_is_asked_no_more_pattern_pages_than_the_cap_and_says_what_it_left(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(R, "CONTINUE_MAX_PAGES", 2)
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={
            (SERVER[0], DAY): [
                {**found(rec(10, f"2026-10-14 05:{m}:00,1 a 111")), "truncated": True}
                for m in (32, 34, 36)
            ]
        },
    )
    w = ("2026-10-14 05:30:00", "2026-10-14 06:00:00")
    a = ask(ADDER, ["111"], w, SERVER[0])
    _, (r,) = await run(tmp_path, panda, [a])
    assert len([c for c in panda.calls if c[0] == "pattern"]) == 2
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:20:00", "2026-10-14 05:33:59"],
    ]
    assert (
        f"page cap: {SERVER[0]} {DAY}: 2 pages; not read for '111': "
        "[['2026-10-14 05:34:00', '2026-10-14 06:10:00']]"
    ) in capsys.readouterr().out
    assert R.cut_asks(tmp_path) == [{"ask": a["ask"]}]


def stalled_second() -> FakePanda:
    """A file where "111" and "333" are each cut alone, and their continuation stops at 05:50:00, a second holding two
    records of "111" and one of "333", before "333" goes on to its record at 06:00:00."""

    def reply(strings, _tail):
        last = {"111": (1, "2026-10-14 01:00:00"), "333": (2, "2026-10-14 02:00:00")}
        return {
            **found(*(rec(last[s][0], f"{last[s][1]},1 {s}") for s in strings)),
            "truncated": True,
        }

    busy = "2026-10-14 05:50:00"
    return FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [reply]},
        patterns={
            (SERVER[0], DAY): [
                {
                    **found(
                        rec(10, f"{busy},1 111"),
                        rec(11, f"{busy},2 111"),
                        rec(12, f"{busy},3 333"),
                    ),
                    "truncated": True,
                },
                found(rec(13, "2026-10-14 06:00:00,5 333")),
            ]
        },
    )


async def test_a_page_that_reads_no_further_goes_on_without_the_string_most_of_its_records_hold(
    tmp_path,
):
    # pin m's round 5 (2026-10-30): a call printing a row per task filled 1 MB in one second of aipanda088's
    # JediDBProxy.log, and the rarer strings of other asks sharing the grep were not read past it
    panda = stalled_second()
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    a, b = ask(ADDER, ["111"], w, SERVER[0]), ask(ADDER, ["333"], w, SERVER[0])
    _, (ra, rb) = await run(tmp_path, panda, [a, b])
    around = [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:00"))]
    assert [c[3] for c in panda.calls if c[0] == "pattern"] == [
        R.continuation_pattern({"111": around, "333": around}),
        R.continuation_pattern({"333": around}),
    ]
    (fa,), (fb,) = (
        ra["machines"][SERVER[0]]["files"],
        rb["machines"][SERVER[0]]["files"],
    )
    assert fa["searched"] == [[fa["covers"][0], "2026-10-14 00:59:59"]]
    assert fb["searched"] == [
        [fb["covers"][0], "2026-10-14 01:59:59"],
        ["2026-10-14 05:50:00", "2026-10-14 06:10:00"],
    ]
    assert [x["offset"] for x in fb["records"]] == [2, 12, 13]
    assert R.cut_asks(tmp_path) == [{"ask": a["ask"]}]


async def test_a_cut_file_gives_each_cut_string_what_was_read_for_it_and_searched_is_where_they_meet(
    tmp_path,
):
    # the querier's door (2026-10-31): an ask narrower than the record that holds only "333" is read over "333"'s
    # stretches, which went on past the second "111" stopped at; "searched" holes it there
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, (r,) = await run(
        tmp_path, stalled_second(), [ask(ADDER, ["111", "333"], w, SERVER[0])]
    )
    (f,) = r["machines"][SERVER[0]]["files"]
    start = f["covers"][0]
    assert f["read"] == {
        "111": [[start, "2026-10-14 00:59:59"]],
        "333": [
            [start, "2026-10-14 01:59:59"],
            ["2026-10-14 05:50:00", "2026-10-14 06:10:00"],
        ],
    }
    assert f["searched"] == [[start, "2026-10-14 00:59:59"]]


@pytest.mark.parametrize(
    "entry, over",
    [
        (
            {
                "truncated": True,
                "covers": ["2026-10-14 00:00:00", "2026-10-14 07:00:00"],
            },
            False,
        ),
        ({"truncated": True, "covers": None, "searched": []}, True),
        (
            {
                "truncated": True,
                "covers": [None, "2026-10-14 07:00:00"],
                "searched": [
                    [None, "2026-10-14 01:00:00"],
                    ["2026-10-14 05:50:00", "2026-10-14 06:10:00"],
                ],
            },
            True,
        ),
        (
            {
                "truncated": True,
                "covers": ["2026-10-14 00:00:00", "2026-10-14 06:05:00"],
                "searched": [["2026-10-14 05:50:00", "2026-10-14 05:59:59"]],
            },
            False,
        ),
        (  # the slack around the window is not asked again
            {
                "truncated": True,
                "covers": ["2026-10-14 00:00:00", "2026-10-14 07:00:00"],
                "searched": [["2026-10-14 05:58:00", "2026-10-14 06:00:20"]],
            },
            True,
        ),
        (
            {
                "truncated": True,
                "covers": ["2026-10-14 06:05:00", "2026-10-14 07:00:00"],
                "searched": [["2026-10-14 06:05:00", "2026-10-14 06:10:00"]],
            },
            True,
        ),
    ],
)
def test_a_cut_file_is_searched_over_its_window_when_its_covers_there_are_all_searched(
    entry, over
):
    assert (
        R.searched_over(entry, ["2026-10-14 06:00:00", "2026-10-14 06:00:00"]) is over
    )


async def test_a_continuation_that_fails_defers_its_asks_after_its_timeouts(tmp_path):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={(SERVER[0], DAY): [{"status": "failed", "error": "timeout"}]},
    )
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    _, records, deferred = await run_round(
        tmp_path,
        panda,
        [ask(ADDER, ["111"], w, SERVER[0]), ask(ADDER, ["222"], w, SERVER[0])],
    )
    assert len([c for c in panda.calls if c[0] == "pattern"]) == 1 + R.TIMEOUT_RETRIES
    assert [d["ask"]["strings"] for d in deferred] == [["111"]]
    assert deferred[0]["why"] == [f"{SERVER[0]} {DAY}: failed: timeout"]
    assert [r["ask"]["strings"] for r in records] == [["222"]]


async def test_a_cut_string_of_the_current_file_is_not_asked_again(tmp_path):
    current = "panda-adder.log"
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {
            (SERVER[0], current): [
                cut_alone("2026-10-14 10:00:00", ("222", "2026-10-14 11:30:00"))
            ]
        },
    )
    w = ("2026-10-14 11:00:00", "2026-10-14 11:00:01")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["111", "222"], w, SERVER[0])])
    assert [c for c in panda.calls if c[0] == "pattern"] == []
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["file"] == current and f["searched"] == [
        [f["covers"][0], "2026-10-14 09:59:59"]
    ]


async def test_a_later_round_reads_a_cut_string_from_the_earlier_answer_and_asks_only_the_rest(
    tmp_path,
):
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
        patterns={(SERVER[0], DAY): [found(rec(3, "2026-10-14 06:00:00,7 a 111"))]},
    )
    w1 = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    await run(tmp_path, panda, [ask(ADDER, ["111"], w1, SERVER[0])])
    before = len(panda.calls)
    w2 = ("2026-10-14 06:05:00", "2026-10-14 06:20:00")
    _, (r,) = await run(tmp_path, panda, [ask(ADDER, ["111"], w2, SERVER[0])])
    later = panda.calls[before:]
    assert [c for c in later if c[0] == "grep"] == []
    assert [c[3] for c in later if c[0] == "pattern"] == [
        R.continuation_pattern(
            {"111": [(t("2026-10-14 06:10:01"), t("2026-10-14 06:30:00"))]}
        )
    ]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1, 3]
    assert f["searched"] == [
        [f["covers"][0], "2026-10-14 00:59:59"],
        ["2026-10-14 05:50:00", "2026-10-14 06:30:00"],
    ]


async def test_again_records_a_cut_files_ask_once_more_saying_the_round_it_replaces(
    tmp_path,
):
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:00")
    a = ask(ADDER, ["111"], w, SERVER[0])
    old = {  # a record written before cut files said what was searched
        "ask": a["ask"],
        "round": 1,
        "machines": {SERVER[0]: {"files": [{"file": DAY, "truncated": True}]}},
    }
    (tmp_path / "records-r1.jsonl").write_text(json.dumps(old) + "\n")
    assert R.cut_asks(tmp_path) == [{"ask": a["ask"]}]
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}),
        {(SERVER[0], DAY): [cut_alone("2026-10-14 01:00:00")]},
    )
    with pytest.raises(FieldTestError, match="already recorded"):
        await run_round(tmp_path, panda, R.cut_asks(tmp_path))
    ((path, (r,), deferred),) = await R.record_rounds(
        [(R.cut_asks(tmp_path), tmp_path)],
        panda.parts(),
        datetime.timedelta(seconds=3600),
        None,
        True,
    )
    assert path.name == "records-r2.jsonl" and deferred == []
    assert r["round"] == 2 and r["replaces"] == 1
    assert "searched" in r["machines"][SERVER[0]]["files"][0]
    assert R.cut_asks(tmp_path) == []
    with pytest.raises(FieldTestError, match="not recorded"):
        await R.record_rounds(
            [([ask(ADDER, ["999"], w, SERVER[0])], tmp_path)],
            panda.parts(),
            datetime.timedelta(seconds=3600),
            None,
            True,
        )


@pytest.mark.parametrize(
    "lo, hi",
    [
        ("2026-10-14 05:50:00", "2026-10-14 06:10:01"),
        ("2026-10-13 23:59:58", "2026-10-14 00:00:02"),
        ("2026-10-14 05:55:07", "2026-10-14 05:55:07"),
        ("2026-10-14 05:59:59", "2026-10-14 07:00:00"),
        ("2026-10-14 05:53:00", "2026-10-14 06:21:30"),
        ("2026-10-14 05:53:07", "2026-10-14 05:55:31"),
    ],
)
def test_the_stamp_prefixes_of_a_stretch_hold_just_its_seconds(lo, hi):
    prefixes = R.stamp_prefixes(t(lo), t(hi))
    second = t(lo) - datetime.timedelta(hours=1)
    while second <= t(hi) + datetime.timedelta(hours=1):
        s = second.strftime("%Y-%m-%d %H:%M:%S")
        assert any(s.startswith(p) for p in prefixes) == (lo <= s <= hi), s
        second += datetime.timedelta(seconds=1)
    assert len(prefixes) <= 20


def test_the_stamp_prefixes_of_days_are_the_days():
    assert R.stamp_prefixes(t("2026-10-12 00:00:00"), t("2026-10-13 23:59:59")) == [
        "2026-10-12 ",
        "2026-10-13 ",
    ]


def test_a_continuation_pattern_matches_a_stamped_line_in_its_strings_stretch_holding_it():
    s = "getTasks_JEDI < vo=a.b label=c+d > (x)|$"
    pattern = R.continuation_pattern(
        {
            s: [(t("2026-10-14 05:50:00"), t("2026-10-14 06:10:00"))],
            "7339": [(t("2026-10-14 08:00:00"), t("2026-10-14 08:00:00"))],
        }
    )
    m = re.compile(pattern)
    assert m.search(f"2026-10-14 06:00:00,123 panda.log.X: DEBUG    {s} done")
    assert m.search("2026-10-14 08:00:00,9 x 7339")
    assert not m.search(f"2026-10-14 06:10:01,0 x {s}")
    assert not m.search("2026-10-14 06:00:00,0 x 7339")
    assert not m.search(f"  File x, line 3, in {s}")
    assert not m.search(
        "2026-10-14 06:00:00,0 x getTasks_JEDI < vo=aXb label=c+d > (x)|$"
    )


def test_a_continuation_pattern_finds_a_string_that_is_part_of_the_stamp():
    # rr25 (2026-12-01): a hand ask of every line by its minute stamps ('2026-11-13 15:47:') was cut inside each
    # minute; the arm '(?:<stamp prefixes>).*<string>' looked for the string after the stamp's head only, matched
    # nothing, and the empty answer was taken as read, so r7 kept each minute's first 17-43 s
    minute, ten_s = "2026-11-13 15:47:", "2026-11-13 15:46:2"
    m = re.compile(
        R.continuation_pattern(
            {
                minute: [(t("2026-11-13 15:47:17"), t("2026-11-13 16:06:45"))],
                ten_s: [(t("2026-11-13 15:46:27"), t("2026-11-13 16:06:50"))],
                "5:53:0": [(t("2026-11-13 15:00:00"), t("2026-11-13 15:59:59"))],
            }
        )
    )
    assert m.search("2026-11-13 15:47:30,000 panda.log.adder: DEBUG    x")
    assert m.search("2026-11-13 15:47:17,000 panda.log.adder: DEBUG    x")
    assert m.search("2026-11-13 15:46:28,5 x")
    assert m.search("2026-11-13 15:53:01,5 x")
    assert m.search("2026-11-13 15:30:00,5 x at 15:53:07")
    assert not m.search("2026-11-13 15:47:16,999 panda.log.adder: DEBUG    x")
    assert not m.search("2026-11-13 15:48:00,000 panda.log.adder: DEBUG    x")
    assert not m.search("2026-11-13 15:46:26,9 x")
    assert not m.search("2026-11-13 15:46:30,0 x")
    assert not m.search("2026-11-13 15:30:00,5 x")


async def test_an_ask_already_recorded_is_refused(tmp_path):
    greps = {(SERVER[0], "panda-adder.log-20261014.gz"): [found()]}
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    a = ask(ADDER, ["7339"], ("2026-10-14 06:00:00", "2026-10-14 06:00:00"), SERVER[0])
    await run(tmp_path, panda, [a])
    with pytest.raises(FieldTestError, match="already recorded"):
        await run(tmp_path, panda, [a])


def test_an_ask_not_in_its_canonical_form_is_refused(tmp_path):
    bad = ask(ADDER, ["b", "a"], ("2026-10-14 06:00:00", "2026-10-14 06:00:00"))
    bad["ask"]["strings"] = ["b", "a"]
    path = tmp_path / "asks.jsonl"
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(FieldTestError, match="sorted"):
        R.read_asks(path)


# ------------------------------------------------------------------ deferred asks


def _adder_on(machine: str) -> dict:
    return ask(ADDER, ["7339"], ("2026-10-14 06:00:00", "2026-10-14 06:00:00"), machine)


async def test_an_ask_a_grep_failed_for_is_deferred_and_answered_in_a_later_round(
    tmp_path,
):
    day = "panda-adder.log-20261014.gz"
    greps = {
        (SERVER[0], day): [
            {"status": "failed", "error": "timed out"},
            found(rec(1, "2026-10-14 06:00:00,1 a 7339")),
        ],
        (SERVER[1], day): [found(rec(2, "2026-10-14 06:00:00,2 b 7339"))],
    }
    lists = lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: ADDER_FILES})
    panda = FakePanda(lists, greps)
    failing, fine = _adder_on(SERVER[0]), _adder_on(SERVER[1])

    p1, records, deferred = await run_round(tmp_path, panda, [failing, fine])
    assert p1.name == "records-r1.jsonl" and [r["ask"] for r in records] == [
        fine["ask"]
    ]
    (d,) = deferred
    assert d["ask"] == failing["ask"] and d["why"] == [
        f"{SERVER[0]} {day}: failed: timed out"
    ]
    (kept,) = tmp_path.glob("answers-r1-*/deferred.jsonl")
    assert [json.loads(x)["ask"] for x in kept.read_text().splitlines()] == [
        failing["ask"]
    ]

    p2, (r,) = await run(tmp_path, panda, [failing])
    assert p2.name == "records-r2.jsonl" and r["ask"] == failing["ask"]
    (f,) = r["machines"][SERVER[0]]["files"]
    assert f["status"] == "answered" and [x["offset"] for x in f["records"]] == [1]


async def test_a_round_whose_every_ask_is_deferred_writes_no_records(tmp_path):
    greps = {
        (SERVER[0], "panda-adder.log-20261014.gz"): [
            {"status": "failed", "error": "timed out"}
        ]
    }
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    path, records, (d,) = await run_round(tmp_path, panda, [_adder_on(SERVER[0])])
    assert path is None and records == [] and "failed: timed out" in d["why"][0]
    assert not list(tmp_path.glob("records-r*.jsonl"))
    assert list(tmp_path.glob("answers-r1-*/leaves.jsonl"))


async def test_an_ask_whose_machine_list_failed_is_deferred(tmp_path):
    lists = lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []})
    lists["server"][SERVER[0]] = {"status": "failed", "error": "no answer"}
    panda = FakePanda(lists, {})
    path, records, (d,) = await run_round(tmp_path, panda, [_adder_on(SERVER[0])])
    assert path is None and d["why"] == [f"{SERVER[0]}: list failed: no answer"]


DROPPED = (
    "PanDA connection error for 'async_process/submit_grep_request': ('Connection"
    " aborted.', RemoteDisconnected('Remote end closed connection without response'))"
)


def dropped(*_):
    raise RuntimeError(DROPPED)


async def test_an_ask_whose_grep_got_no_response_is_deferred_and_the_round_goes_on(
    tmp_path,
):
    # 2026-10-26: a connection dropped on a grep's submit raised out of the round, which wrote nothing
    day = "panda-adder.log-20261014.gz"
    greps = {
        (SERVER[0], day): [dropped, found(rec(1, "2026-10-14 06:00:00,1 a 7339"))],
        (SERVER[1], day): [found(rec(2, "2026-10-14 06:00:00,2 b 7339"))],
    }
    lists = lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: ADDER_FILES})
    panda = FakePanda(lists, greps)
    failing, fine = _adder_on(SERVER[0]), _adder_on(SERVER[1])

    p1, records, (d,) = await run_round(tmp_path, panda, [failing, fine])
    assert p1.name == "records-r1.jsonl" and [r["ask"] for r in records] == [
        fine["ask"]
    ]
    assert d["ask"] == failing["ask"] and d["why"] == [
        f"{SERVER[0]} {day}: failed: no response: {DROPPED}"
    ]

    p2, (r,) = await run(tmp_path, panda, [failing])
    assert p2.name == "records-r2.jsonl" and r["ask"] == failing["ask"]


async def test_an_ask_whose_list_got_no_response_is_deferred(tmp_path):
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {})
    parts = panda.parts()

    async def list_dropped(**_):
        raise RuntimeError(DROPPED)

    parts.list_logs = list_dropped
    asking = ask(ADDER, ["7339"], ("2026-10-14 06:00:00", "2026-10-14 06:00:00"))
    path, records, (d,) = await R.record_round(
        [asking], tmp_path, parts, datetime.timedelta(seconds=3600)
    )
    assert path is None and records == [] and d["ask"] == asking["ask"]
    assert all(f"list failed: no response: {DROPPED}" in w for w in d["why"])
    assert {w.split(":")[0] for w in d["why"]} == {
        "every jedi machine",
        "every server machine",
    }


# ------------------------------------------------------------------ several cases in one round


async def run_cases(tmp_path, panda: FakePanda, cases: list, max_wait=3600):
    return await R.record_rounds(
        cases, panda.parts(), datetime.timedelta(seconds=max_wait), tmp_path / "shared"
    )


async def test_the_asks_of_several_cases_share_one_list_and_one_grep_and_each_case_keeps_its_own_round(
    tmp_path,
):
    reply = found(
        rec(1, "2026-10-14 06:00:00,1 a 111"),
        rec(2, "2026-10-14 06:00:01,1 b 222"),
    )
    greps = {
        (SERVER[0], "panda-adder.log-20261014.gz"): [reply],
        (SERVER[0], "panda-adder.log-20261013.gz"): [found()],
    }
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    w = ("2026-10-14 06:00:00", "2026-10-14 06:00:01")
    a, b = tmp_path / "a", tmp_path / "b"
    # b has a round of its own already: its next is its second
    await run(b, panda, [ask(ADDER, ["333"], ("2026-10-13 06:00:00",) * 2, SERVER[0])])
    calls_before = len(panda.calls)

    (pa, (ra,), _), (pb, (rb,), _) = await run_cases(
        tmp_path,
        panda,
        [
            ([ask(ADDER, ["111"], w, SERVER[0])], a),
            ([ask(ADDER, ["222"], w, SERVER[0])], b),
        ],
    )
    calls = panda.calls[calls_before:]
    assert [c for c in calls if c[0] == "grep"] == [
        ("grep", SERVER[0], "panda-adder.log-20261014.gz", ("111", "222"), None)
    ]
    assert (
        len([c for c in calls if c[0] == "list"]) == 4
    )  # once per service before the greps and once after, for both cases
    assert (pa, pb) == (a / "records-r1.jsonl", b / "records-r2.jsonl")
    assert (ra["round"], rb["round"]) == (1, 2)
    fa, fb = (
        ra["machines"][SERVER[0]]["files"][0],
        rb["machines"][SERVER[0]]["files"][0],
    )
    assert [x["offset"] for x in fa["records"]] == [1]
    assert [x["offset"] for x in fb["records"]] == [2]
    # the answers are kept once, and each case's round says where
    (kept,) = (tmp_path / "shared").glob("answers-*/leaves.jsonl")
    for d, n in ((a, 1), (b, 2)):
        (pointer,) = d.glob(f"answers-r{n}-*/shared.json")
        assert json.loads(pointer.read_text()) == {"answers": str(kept.parent)}
        assert not list(d.glob(f"answers-r{n}-*/leaves.jsonl"))


async def test_a_later_round_of_one_case_reads_the_rotated_file_the_shared_round_answered(
    tmp_path,
):
    greps = {
        (SERVER[0], "panda-adder.log-20261014.gz"): [
            found(rec(1, "2026-10-14 06:00:00,1 a 7339"))
        ]
    }
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), greps)
    a, b = tmp_path / "a", tmp_path / "b"
    first = _adder_on(SERVER[0])
    other = ask(ADDER, ["8000"], ("2026-10-14 06:00:00",) * 2, SERVER[0])
    await run_cases(tmp_path, panda, [([first], a), ([other], b)])
    wider = ask(
        ADDER, ["7339"], ("2026-10-14 05:00:00", "2026-10-14 06:00:00"), SERVER[0]
    )
    p2, (r,) = await run(a, panda, [wider])
    assert p2.name == "records-r2.jsonl"
    assert len([c for c in panda.calls if c[0] == "grep"]) == 1
    (f,) = r["machines"][SERVER[0]]["files"]
    assert [x["offset"] for x in f["records"]] == [1]
    assert r["requests"][0]["reused"].startswith("answers-")


async def test_a_deferred_ask_stays_in_its_own_cases_round(tmp_path):
    day = "panda-adder.log-20261014.gz"
    greps = {
        (SERVER[0], day): [found(rec(1, "2026-10-14 06:00:00,1 a 7339"))],
        (SERVER[1], day): [{"status": "failed", "error": "timeout"}],
    }
    panda = FakePanda(
        lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: ADDER_FILES}), greps
    )
    a, b = tmp_path / "a", tmp_path / "b"
    (pa, ra, da), (pb, rb, (d,)) = await run_cases(
        tmp_path, panda, [([_adder_on(SERVER[0])], a), ([_adder_on(SERVER[1])], b)]
    )
    assert pa == a / "records-r1.jsonl" and len(ra) == 1 and da == []
    assert (
        pb is None and rb == [] and d["why"] == [f"{SERVER[1]} {day}: failed: timeout"]
    )
    assert not list(b.glob("records-r*.jsonl"))
    (kept,) = b.glob("answers-r1-*/deferred.jsonl")
    assert [json.loads(x)["ask"] for x in kept.read_text().splitlines()] == [d["ask"]]
    assert not list(a.glob("answers-r1-*/deferred.jsonl"))


async def test_several_cases_need_a_shared_directory(tmp_path):
    panda = FakePanda(lists_with({SERVER[0]: ADDER_FILES, SERVER[1]: []}), {})
    with pytest.raises(FieldTestError, match="shared directory"):
        await R.record_rounds(
            [([_adder_on(SERVER[0])], tmp_path / "a"), ([], tmp_path / "b")],
            panda.parts(),
            datetime.timedelta(seconds=60),
        )
