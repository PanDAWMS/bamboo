"""Tests for the status-history, keyed-row, db_read and log calls of bamboo.utils.panda_client.

A stand-in HttpClient answers by endpoint the way the server's handlers are
documented to (pandaserver/api/v1/job_api.py get_status_history,
async_process_api.py get_result): a refusal is ``success`` false with the reason
in ``data``, a poll carries ``async_meta`` at the top level, and a grep or log
list is answered per machine (panda-server 67fff963).  The keyed rows
(job/get_datasets_by_name, job/get_description_incl_archive with
report_errors, task/get_detailed_info with split_rule_raw) follow
panda-server 5beba10b.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from bamboo.utils import panda_client as PC


def _when(text: str) -> dict:
    return {"__datetime__": text}


def _patched(route):
    """Stub HttpClient so that get/post(url, data) return ``(0, route(endpoint, data))``.

    The calls are recorded as (endpoint, data); ``methods`` holds each call's method.
    """
    calls: list[tuple[str, dict]] = []
    methods: list[str] = []

    def answer(method):
        def call(url, data):
            endpoint = url.split("/api/v1/", 1)[1]
            calls.append((endpoint, data))
            methods.append(method)
            return 0, route(endpoint, data)

        return call

    instance = MagicMock()
    instance.get.side_effect = answer("get")
    instance.post.side_effect = answer("post")
    module = MagicMock()
    module.HttpClient = MagicMock(return_value=instance)
    module.api_url_ssl = "https://mock-panda.example.com/api/v1"
    _patched.methods = methods
    return patch.dict("sys.modules", {"pandaserver.api.v1.http_client": module}), calls


def _history_server(budget: int, partitions: int):
    """job/get_status_history refusing past budget // partitions, as the handler does."""

    def route(endpoint, data):
        ids = data["job_ids"]
        if len(ids) * partitions > budget:
            return {
                "success": False,
                "message": "over budget",
                "data": {
                    "rejected": "probe_budget",
                    "keys": len(ids),
                    "partitions": partitions,
                    "budget": budget,
                },
            }
        first = ids[0]
        return {
            "success": True,
            "message": "",
            "data": {
                "rows": [{"PandaID": i, "jobStatus": "defined"} for i in ids],
                "as_of": _when(f"2026-10-13T10:00:{first % 60:02d}"),
                "retained_from": _when(f"2026-07-{1 + first % 28:02d}T00:00:00"),
                "since": None,
                "until": None,
                "partitions": partitions,
                "budget": budget,
                "record_statuschange": True,
            },
        }

    return route


async def test_history_splits_by_the_budget_the_refusal_states():
    ctx, calls = _patched(_history_server(budget=1000, partitions=93))
    with ctx:
        got = await PC.get_job_status_history(list(range(100, 125)))
    # the first call names all 25 and is refused; the rest name 1000 // 93 = 10 each
    assert [len(d["job_ids"]) for _, d in calls] == [25, 10, 10, 5]
    assert got["success"] is True
    assert [r["PandaID"] for r in got["rows"]] == list(range(100, 125))
    assert (
        len(got["calls"]) == 4 and got["calls"][0]["data"]["rejected"] == "probe_budget"
    )


async def test_history_keeps_the_weakest_guarantee_of_its_calls():
    ctx, _ = _patched(_history_server(budget=1000, partitions=93))
    with ctx:
        got = await PC.get_job_status_history(list(range(100, 125)))
    # every change committed by the earliest as_of is in the rows of every call
    # (the answered calls start at 100, 110, 120: seconds 40, 50, 00)
    assert got["as_of"] == _when("2026-10-13T10:00:00")
    # and only the latest retained_from holds for all of them (days 17, 27, 09)
    assert got["retained_from"] == _when("2026-07-27T00:00:00")


async def test_history_posts_the_ids_and_names_at_most_what_one_in_list_holds():
    ctx, calls = _patched(_history_server(budget=10**6, partitions=1))
    with ctx:
        got = await PC.get_job_status_history(list(range(2500)))
    # a POST body, not the URL: a GET's request line holds about 420 IDs
    assert _patched.methods == ["post"] * 3
    assert [len(d["job_ids"]) for _, d in calls] == [1000, 1000, 500]
    assert got["success"] is True and len(got["rows"]) == 2500


async def test_history_asks_a_job_named_twice_once_and_passes_the_window():
    ctx, calls = _patched(_history_server(budget=1000, partitions=2))
    with ctx:
        await PC.get_job_status_history(["7", 7, 8], since="2026-10-01 00:00:00")
    assert calls == [
        ("job/get_status_history", {"job_ids": [7, 8], "since": "2026-10-01 00:00:00"})
    ]


async def test_history_returns_another_refusal_as_it_came():
    def route(endpoint, data):
        return {
            "success": False,
            "message": "ORA-00942",
            "data": {"error": "ORA-00942"},
        }

    ctx, calls = _patched(route)
    with ctx:
        got = await PC.get_job_status_history([1, 2])
    assert got["success"] is False and got["data"] == {"error": "ORA-00942"}
    assert len(calls) == 1 and got["calls"] == [route(None, None)]


async def test_history_gives_up_when_not_even_one_job_fits():
    ctx, calls = _patched(_history_server(budget=50, partitions=93))
    with ctx:
        got = await PC.get_job_status_history([1, 2, 3])
    assert len(calls) == 1
    assert got["success"] is False and got["data"]["rejected"] == "probe_budget"


async def test_db_read_polls_until_done_and_returns_the_answers():
    polls = iter(["pending", "running", "done"])

    def route(endpoint, data):
        if endpoint == "async_process/submit_db_read_request":
            return {
                "success": True,
                "message": "",
                "data": {"async_id": "a-1", "request_id": "a-1"},
            }
        status = next(polls)
        answers = {
            "as_of": _when("2026-10-13T10:00:00"),
            "answers": [{"status": "done", "truncated": False, "tables": []}],
        }
        return {
            "success": status == "done",
            "message": "",
            "data": answers if status == "done" else None,
            "async_meta": {"status": status, "attempts": 1},
        }

    ctx, calls = _patched(route)
    with ctx:
        got = await PC.db_read(
            [{"tables": ["jobsActive4"], "where": [["PandaID", "=", 1]]}],
            poll_seconds=0,
        )
    assert [e for e, _ in calls] == ["async_process/submit_db_read_request"] + [
        "async_process/get_result"
    ] * 3
    assert calls[0][1] == {
        "queries": [{"tables": ["jobsActive4"], "where": [["PandaID", "=", 1]]}]
    }
    assert calls[1][1] == {"async_id": "a-1"}
    assert got["async_id"] == "a-1" and got["async_meta"]["status"] == "done"
    assert got["data"]["answers"][0]["status"] == "done"


async def test_db_read_returns_a_refused_submit_and_a_failed_poll():
    def refused(endpoint, data):
        return {"success": False, "message": "DN not allowed", "data": None}

    ctx, calls = _patched(refused)
    with ctx:
        got = await PC.db_read([], poll_seconds=0)
    assert got["success"] is False and len(calls) == 1

    def not_found(endpoint, data):
        if endpoint.endswith("submit_db_read_request"):
            return {"success": True, "message": "", "data": {"async_id": "a-2"}}
        return {"success": False, "message": "not found", "data": None}

    ctx, calls = _patched(not_found)
    with ctx:
        got = await PC.db_read([], poll_seconds=0)
    assert got["success"] is False and got["async_id"] == "a-2" and len(calls) == 2


async def test_db_read_stops_waiting_and_names_the_request():
    def route(endpoint, data):
        if endpoint.endswith("submit_db_read_request"):
            return {"success": True, "message": "", "data": {"async_id": "a-3"}}
        return {
            "success": False,
            "message": "",
            "data": None,
            "async_meta": {"status": "running"},
        }

    ctx, _ = _patched(route)
    with ctx, pytest.raises(TimeoutError, match="a-3"):
        await PC.db_read([], poll_seconds=1, timeout_seconds=0)


async def test_task_history_returns_the_whole_response():
    def route(endpoint, data):
        assert (endpoint, data) == ("task/get_status_history", {"task_id": 40000001})
        return {"success": False, "message": "db", "data": {"error": "ORA-01013"}}

    ctx, _ = _patched(route)
    with ctx:
        got = await PC.get_task_status_history("40000001")
    assert got == {"success": False, "message": "db", "data": {"error": "ORA-01013"}}


async def test_task_command_history_returns_the_whole_response():
    answer = {
        "success": True,
        "message": "",
        "data": {"rows": [], "as_of": _when("2026-11-18T21:00:00"), "retained_from": None},
    }

    def route(endpoint, data):
        assert (endpoint, data) == ("task/get_command_history", {"task_id": 40000001})
        return answer

    ctx, _ = _patched(route)
    with ctx:
        assert await PC.get_task_command_history("40000001") == answer


def _job_rows_server(n_jobs: int, max_rows: int):
    """task/get_job_rows as panda-server 2c915d4e answers: PandaID order, at most max_rows a call, after_panda_id
    for the next page, every job counted on every call, each call its own moment."""
    jobs = [{"PandaID": 100 + i, "jobStatus": "finished"} for i in range(n_jobs)]
    moments = iter(f"2026-11-18T21:00:0{i}" for i in range(10))

    def route(endpoint, data):
        assert endpoint == "task/get_job_rows"
        after = data.get("after_panda_id")
        left = [j for j in jobs if after is None or j["PandaID"] > after]
        return {
            "success": True,
            "message": "",
            "data": {
                "rows": left[:max_rows],
                "truncated": len(left) > max_rows,
                "max_rows": max_rows,
                "counts": {"finished": n_jobs},
                "as_of": _when(next(moments)),
                "since": _when("2026-11-17T00:00:00"),
                "until": _when("2026-11-19T00:00:00"),
                "retained_from": None,
                "after_panda_id": after,
            },
        }

    return route


async def test_task_job_rows_reads_every_page_by_the_last_pandaid():
    ctx, calls = _patched(_job_rows_server(5, 2))
    with ctx:
        got = await PC.get_task_job_rows("40000001", since="2026-11-17 08:00:00")
    assert [d.get("after_panda_id") for _, d in calls] == [None, 101, 103]
    assert all(
        d["task_id"] == 40000001 and d["since"] == "2026-11-17 08:00:00" for _, d in calls
    )
    assert [r["PandaID"] for r in got["rows"]] == [100, 101, 102, 103, 104]
    assert got["success"] and not got["truncated"] and got["pages"] == 3
    # the counts and the moment are the first call's; every response is kept
    assert got["counts"] == {"finished": 5}
    assert got["as_of"] == _when("2026-11-18T21:00:00")
    assert len(got["calls"]) == 3


async def test_task_job_rows_stops_at_its_page_limit_and_says_truncated(monkeypatch):
    monkeypatch.setattr(PC, "TASK_JOB_PAGES", 2)
    ctx, calls = _patched(_job_rows_server(5, 2))
    with ctx:
        got = await PC.get_task_job_rows(40000001)
    assert "since" not in calls[0][1]
    assert len(calls) == 2 and got["truncated"]
    assert [r["PandaID"] for r in got["rows"]] == [100, 101, 102, 103]


async def test_task_job_rows_returns_a_refusal_as_it_came_with_the_calls():
    refusal = {
        "success": False,
        "message": "",
        "data": {"rejected": "probe_budget", "probes": 2000, "partitions": 998, "budget": 1000},
    }
    ctx, _ = _patched(lambda endpoint, data: refusal)
    with ctx:
        got = await PC.get_task_job_rows(40000001)
    assert got == {**refusal, "calls": [refusal]}


async def test_task_dataset_rows_of_one_page_is_the_response_with_its_call():
    answer = {
        "success": True,
        "message": "",
        "data": {"rows": [{"datasetID": 1}], "truncated": False, "max_rows": 1000, "as_of": _when("2026-11-18T21:00:00")},
    }

    def route(endpoint, data):
        assert (endpoint, data) == ("task/get_dataset_rows", {"task_id": 40000001})
        return answer

    ctx, _ = _patched(route)
    with ctx:
        assert await PC.get_task_dataset_rows("40000001") == {**answer, "pages": 1, "calls": [answer]}


async def test_job_worker_rows_is_one_call_by_job_id_and_its_response():
    answer = {
        "success": True,
        "message": "",
        "data": {
            "rows": [
                {
                    "harvesterID": "h1",
                    "workerID": 7,
                    "status": "running",
                    "pilotStartTime": None,
                }
            ],
            "truncated": False,
            "max_rows": 1000,
            "as_of": _when("2026-11-22T09:00:00"),
        },
    }

    def route(endpoint, data):
        assert (endpoint, data) == ("job/get_worker_rows", {"job_id": 7424482728})
        return answer

    ctx, _ = _patched(route)
    with ctx:
        assert await PC.get_job_worker_rows("7424482728") == answer


def _dataset_rows_server(n_datasets: int, max_rows: int, pages: bool = True):
    """task/get_dataset_rows as panda-server 47ed0e57 answers: datasetID order, at most max_rows a call,
    after_dataset_id for the next page (ignored by a server before it, *pages* false), each call its own moment."""
    datasets = [{"datasetID": 700 + i, "jediTaskID": 40000001} for i in range(n_datasets)]
    moments = iter(f"2026-11-19T10:00:0{i}" for i in range(10))

    def route(endpoint, data):
        assert endpoint == "task/get_dataset_rows"
        after = data.get("after_dataset_id") if pages else None
        left = [d for d in datasets if after is None or d["datasetID"] > after]
        return {
            "success": True,
            "message": "",
            "data": {"rows": left[:max_rows], "truncated": len(left) > max_rows, "max_rows": max_rows, "as_of": _when(next(moments))},
        }

    return route


async def test_task_dataset_rows_reads_every_page_by_the_last_datasetid():
    ctx, calls = _patched(_dataset_rows_server(5, 2))
    with ctx:
        got = await PC.get_task_dataset_rows(40000001)
    assert [d.get("after_dataset_id") for _, d in calls] == [None, 701, 703]
    assert [r["datasetID"] for r in got["data"]["rows"]] == [700, 701, 702, 703, 704]
    assert got["success"] and not got["data"]["truncated"] and got["pages"] == 3
    # max_rows and the moment are the first call's; every response is kept
    assert (got["data"]["max_rows"], got["data"]["as_of"]) == (2, _when("2026-11-19T10:00:00"))
    assert len(got["calls"]) == 3


async def test_a_server_that_does_not_page_is_read_once_and_said_truncated():
    ctx, calls = _patched(_dataset_rows_server(5, 2, pages=False))
    with ctx:
        got = await PC.get_task_dataset_rows(40000001)
    # the second page came back from the first row again: kept in the calls, not in the rows
    assert [d.get("after_dataset_id") for _, d in calls] == [None, 701]
    assert [r["datasetID"] for r in got["data"]["rows"]] == [700, 701]
    assert got["data"]["truncated"] and len(got["calls"]) == 2


async def test_task_dataset_rows_returns_a_refusal_as_it_came_with_the_calls():
    refusal = {"success": False, "message": "task_id must be an integer", "data": None}
    ctx, _ = _patched(lambda endpoint, data: refusal)
    with ctx:
        got = await PC.get_task_dataset_rows(40000001)
    assert got == {**refusal, "calls": [refusal]}


def _per_machine_poll(expected, rows):
    complete = {
        r["machine_name"] for r in rows if r["status"] in ("done", "failed")
    } >= set(expected)
    return {
        "success": True,
        "message": "",
        "data": {
            "overall_status": "complete" if complete else "pending",
            "expected_machines": expected,
            "results": rows,
        },
    }


def _row(machine, status="done", result=None, **rest):
    return {
        "machine_name": machine,
        "status": status,
        "result": result,
        "truncated": 0,
        "error_msg": None,
        **rest,
    }


async def test_grep_sends_each_string_once_and_waits_for_every_machine():
    records = {
        "records": [
            {
                "offset": 120,
                "head": True,
                "lines": [
                    "2026-10-07 13:08:02,761 panda.log.adder: DEBUG    9000000001 new start"
                ],
                "cut": False,
            }
        ],
        "window": None,
    }
    polls = iter(
        [
            [_row("m1", "running")],
            [
                _row("m1", result=json.dumps(records)),
                _row(
                    "m2",
                    result=json.dumps({"records": [], "window": None}),
                    return_code=1,
                ),
            ],
        ]
    )

    def route(endpoint, data):
        if endpoint == "async_process/submit_grep_request":
            return {
                "success": True,
                "message": "",
                "data": {"async_id": "g-1", "request_id": "g-1"},
            }
        return _per_machine_poll(["m1", "m2"], next(polls))

    ctx, calls = _patched(route)
    with ctx:
        got = await PC.grep_log(
            "panda-adder.log-20261008.gz",
            ["9000000001", "9000000001"],
            service="server",
            poll_seconds=0,
        )
    assert calls[0] == (
        "async_process/submit_grep_request",
        {
            "log_filename": "panda-adder.log-20261008.gz",
            "fixed_strings": ["9000000001"],
            "whole_records": True,
            "service_name": "server",
        },
    )
    assert [e for e, _ in calls[1:]] == ["async_process/get_result"] * 2 and calls[1][
        1
    ] == {"async_id": "g-1"}
    assert got["async_id"] == "g-1" and got["data"]["overall_status"] == "complete"
    answers = PC.per_machine(got, json_result=True)
    assert (
        answers["m1"]["result"] == records and answers["m2"]["result"]["records"] == []
    )


async def test_grep_refuses_what_the_server_would_before_sending():
    ctx, calls = _patched(lambda e, d: pytest.fail("sent"))
    with ctx:
        for strings, target in (
            ([], {"service": "server"}),
            ([str(i) for i in range(1001)], {"service": "server"}),
            (["k"], {}),
            (["k"], {"service": "server", "machine": "m1"}),
        ):
            with pytest.raises(ValueError):
                await PC.grep_log("panda-adder.log", strings, **target)
        for strings, pattern in ((None, None), (["k"], "^k"), (None, "")):
            with pytest.raises(ValueError):
                await PC.grep_log(
                    "panda-adder.log", strings, pattern=pattern, machine="m1"
                )
    assert calls == []


async def test_a_grep_by_pattern_sends_the_pattern_in_place_of_strings():
    def route(endpoint, data):
        if endpoint == "async_process/submit_grep_request":
            return {"success": True, "message": "", "data": {"async_id": "g-2"}}
        return _per_machine_poll(
            ["m1"], [_row("m1", result=json.dumps({"records": [], "window": None}))]
        )

    ctx, calls = _patched(route)
    with ctx:
        await PC.grep_log(
            "panda-adder.log-20261008.gz",
            pattern="^2026-10-08 06:.*7339",
            machine="m1",
            poll_seconds=0,
        )
    assert calls[0] == (
        "async_process/submit_grep_request",
        {
            "log_filename": "panda-adder.log-20261008.gz",
            "pattern": "^2026-10-08 06:.*7339",
            "whole_records": True,
            "machine_name": "m1",
        },
    )


async def test_a_grep_of_a_window_sends_since_and_until_and_refuses_what_the_server_would():
    def route(endpoint, data):
        if endpoint == "async_process/submit_grep_request":
            return {"success": True, "message": "", "data": {"async_id": "g-3"}}
        return _per_machine_poll(
            ["m1"], [_row("m1", result=json.dumps({"records": [], "window": None}))]
        )

    ctx, calls = _patched(route)
    with ctx:
        await PC.grep_log(
            "panda-DBProxy.log",
            ["7383377087"],
            machine="m1",
            since="2026-11-02 15:14:55",
            until="2026-11-02 15:14:56",
            poll_seconds=0,
        )
        for name, kwargs in (
            ("panda-DBProxy.log", {"tail_bytes": 1000, "since": "2026-11-02 15:14:55"}),
            ("panda-DBProxy.log-20261102.gz", {"since": "2026-11-02 15:14:55"}),
            (
                "panda-DBProxy.log",
                {"until": "2026-11-02 15:14:56", "whole_records": False},
            ),
            (
                "panda-DBProxy.log",
                {"since": "2026-11-02 15:14:56", "until": "2026-11-02 15:14:56"},
            ),
        ):
            with pytest.raises(ValueError):
                await PC.grep_log(name, ["k"], machine="m1", **kwargs)
    assert [c for c in calls if c[0] == "async_process/submit_grep_request"] == [
        (
            "async_process/submit_grep_request",
            {
                "log_filename": "panda-DBProxy.log",
                "fixed_strings": ["7383377087"],
                "whole_records": True,
                "machine_name": "m1",
                "since": "2026-11-02 15:14:55",
                "until": "2026-11-02 15:14:56",
            },
        )
    ]


def test_per_machine_tells_a_silent_machine_from_a_missing_file():
    response = _per_machine_poll(
        ["m1", "m2", "m3"],
        [
            _row(
                "m1",
                result=json.dumps(
                    {
                        "records": [],
                        "window": {"offset": 0, "first_stamp": "2026-10-13 09:00:00"},
                    }
                ),
            ),
            _row(
                "m2",
                "failed",
                error_msg="/var/log/panda/panda-adder.log-20261008.gz: No such file or directory",
            ),
        ],
    )
    got = PC.per_machine(response, json_result=True)
    assert got["m1"]["result"]["window"]["first_stamp"] == "2026-10-13 09:00:00"
    assert (
        got["m2"]["status"] == "failed"
        and "No such file" in got["m2"]["error"]
        and got["m2"]["result"] is None
    )
    assert got["m3"] == {"status": "no result"}


async def test_wait_returns_the_pending_answer_when_the_wait_ends_first():
    def route(endpoint, data):
        if endpoint.endswith("submit_log_list_request"):
            return {"success": True, "message": "", "data": {"async_id": "l-1"}}
        return _per_machine_poll(
            ["m1", "m2"],
            [
                _row(
                    "m1",
                    result=json.dumps(
                        [
                            {
                                "name": "panda-adder.log",
                                "size": 10,
                                "mtime": "2026-10-13 18:00:00",
                            }
                        ]
                    ),
                )
            ],
        )

    ctx, calls = _patched(route)
    with ctx:
        got = await PC.list_logs(machine="m1", poll_seconds=1, timeout_seconds=0)
    assert calls[0] == ("async_process/submit_log_list_request", {"machine_name": "m1"})
    assert got["async_id"] == "l-1" and got["data"]["overall_status"] == "pending"
    answers = PC.per_machine(got, json_result=True)
    assert answers["m1"]["result"][0]["name"] == "panda-adder.log" and answers[
        "m2"
    ] == {"status": "no result"}


async def test_a_list_is_asked_for_named_logs_once_each_and_within_the_limit():
    def route(endpoint, data):
        return {"success": True, "message": "", "data": {"async_id": "l-2"}}

    ctx, calls = _patched(route)
    with ctx:
        await PC.list_logs(
            service="jedi",
            log_names=["panda-JediDBProxy.log", "panda-JediDBProxy.log"],
            poll_seconds=1,
            timeout_seconds=0,
        )
        for wrong in ([], [f"panda-{i}.log" for i in range(PC.LIST_MAX_NAMES + 1)]):
            with pytest.raises(ValueError, match="log names"):
                await PC.list_logs(service="jedi", log_names=wrong)
    assert calls[0] == (
        "async_process/submit_log_list_request",
        {"service_name": "jedi", "log_names": ["panda-JediDBProxy.log"]},
    )


def _datasets_server(budget: int, partitions: int):
    """job/get_datasets_by_name refusing past budget // partitions, as the handler does."""

    def route(endpoint, data):
        names = data["names"]
        if len(names) * partitions > budget:
            return {
                "success": False,
                "message": "over budget",
                "data": {
                    "rejected": "probe_budget",
                    "keys": len(names),
                    "partitions": partitions,
                    "budget": budget,
                },
            }
        return {
            "success": True,
            "message": "",
            "data": {
                "rows": [
                    {"name": n, "creationdate": _when("2026-10-07T13:06:45")}
                    for n in names
                    if not n.startswith("gone")
                ],
                "as_of": _when(f"2026-10-14T10:00:{len(names) % 60:02d}"),
                "retained_from": _when("2026-07-01T00:00:00"),
                "partitions": partitions,
                "budget": budget,
            },
        }

    return route


async def test_datasets_split_by_the_budget_the_refusal_states_and_ask_a_name_once():
    ctx, calls = _patched(_datasets_server(budget=1000, partitions=5))
    names = [f"user.x_sub{i}" for i in range(450)] + ["user.x_sub0", "gone.y_sub1"]
    with ctx:
        got = await PC.get_datasets_by_name(names)
    assert _patched.methods == ["post"] * 4
    assert [len(d["names"]) for _, d in calls] == [451, 200, 200, 51]
    assert got["success"] is True and len(got["rows"]) == 450
    # a name with no row has none; the span is the weakest of the calls
    assert "gone.y_sub1" not in {r["name"] for r in got["rows"]}
    assert got["as_of"] == _when("2026-10-14T10:00:20")
    assert got["retained_from"] == _when("2026-07-01T00:00:00")


def _datasets_server_both_forms(budget: int, partitions: int, max_keys: int):
    """job/get_datasets_by_name as of panda-server 100f79b4: each name looked up in two forms,
    both limits counted in those keys, and keys_per_name in every answer."""

    def route(endpoint, data):
        keys = 2 * len(data["names"])
        said = {"keys_per_name": 2, "partitions": partitions, "budget": budget}
        if keys > max_keys:
            return {
                "success": False,
                "message": "too many",
                "data": {
                    "rejected": "too_many_keys",
                    "keys": keys,
                    "max_keys": max_keys,
                    "keys_per_name": 2,
                },
            }
        if keys * partitions > budget:
            return {
                "success": False,
                "message": f"{keys} names x {partitions} partitions",
                "data": {"rejected": "probe_budget", "keys": keys, **said},
            }
        return {
            "success": True,
            "message": "",
            "data": {
                "rows": [{"name": n, "asked_as": [n]} for n in data["names"]],
                "as_of": _when("2026-10-14T10:00:00"),
                "retained_from": _when("2026-07-01T00:00:00"),
                **said,
            },
        }

    return route


async def test_datasets_split_by_the_keys_each_name_costs_where_the_server_says_it():
    # the probe budget: 1000 // (2 * 5) = 100 names a call, not the 200 of one form
    ctx, calls = _patched(
        _datasets_server_both_forms(budget=1000, partitions=5, max_keys=1000)
    )
    names = [f"user.x_sub{i}" for i in range(250)]
    with ctx:
        got = await PC.get_datasets_by_name(names)
    assert [len(d["names"]) for _, d in calls] == [250, 100, 100, 50]
    assert got["success"] is True and len(got["rows"]) == 250
    # the IN list: 1000 keys // 2 = 500 names a call
    ctx, calls = _patched(
        _datasets_server_both_forms(budget=10**6, partitions=1, max_keys=1000)
    )
    names = [f"user.x_sub{i}" for i in range(600)]
    with ctx:
        got = await PC.get_datasets_by_name(names)
    assert [len(d["names"]) for _, d in calls] == [600, 500, 100]
    assert got["success"] is True and len(got["rows"]) == 600


async def test_jobs_tell_an_error_from_a_job_not_found_and_go_a_few_dozen_at_a_time():
    def route(endpoint, data):
        assert endpoint == "job/get_description_incl_archive"
        assert data["report_errors"] is True
        out = []
        for i in data["job_ids"]:
            if i == 13:
                out.append({"error": "ORA-01013"})
            elif i == 14:
                out.append(None)
            else:
                out.append({"PandaID": i, "jobStatus": "failed", "Files": []})
        return {"success": True, "message": "", "data": out}

    ctx, calls = _patched(route)
    ids = list(range(1, 41)) + [13]
    with ctx:
        got = await PC.get_jobs_incl_archive(ids)
    assert _patched.methods == ["post"] * 2
    assert [len(d["job_ids"]) for _, d in calls] == [
        PC.JOBS_PER_CALL,
        40 - PC.JOBS_PER_CALL,
    ]
    assert got["success"] is True and len(got["jobs"]) == 40
    assert got["jobs"][13] == {"error": "ORA-01013"} and got["jobs"][14] is None
    assert got["jobs"][7]["jobStatus"] == "failed"
    assert len(got["asked_at"]) == len("2026-10-14 10:00:00")


async def test_jobs_return_a_refusal_or_a_short_answer_as_it_came():
    def route(endpoint, data):
        return {"success": True, "message": "", "data": [None]}

    ctx, _ = _patched(route)
    with ctx:
        got = await PC.get_jobs_incl_archive([1, 2])
    # two asked, one answered: not laid out as if the second were not found
    assert got["data"] == [None] and "jobs" not in got and len(got["calls"]) == 1


async def test_task_detailed_info_keeps_the_whole_response_and_the_raw_split_rule():
    def route(endpoint, data):
        assert (endpoint, data) == ("task/get_detailed_info", {"task_id": 40000001})
        return {
            "success": True,
            "message": "",
            "data": {
                "jediTaskID": 40000001,
                "splitRule": "nGBPerJob=10",
                "split_rule_raw": "GB=10",
            },
        }

    ctx, _ = _patched(route)
    with ctx:
        got = await PC.get_task_detailed_info("40000001")
    assert got["success"] is True and got["data"]["split_rule_raw"] == "GB=10"
    assert "asked_at" in got
