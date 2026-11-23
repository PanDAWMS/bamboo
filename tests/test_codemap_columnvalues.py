"""What a table's column is written with, by the writes the map reads (TableRecord.column_values)."""

from __future__ import annotations

import ast
from typing import cast

from bamboo.codemap.excluded import Excluder
from bamboo.codemap.models import (
    KEY_CONSTANT,
    KEY_PARAMETER,
    KEY_ROWS,
    SET_BIND,
    SET_LITERAL,
    SET_OBJECT,
    HeldSource,
    SetFrom,
    TableRecord,
)
from bamboo.codemap.panda import sql
from bamboo.codemap.panda.attribution import SpecAttributor
from bamboo.codemap.panda.recognizers import tables

JCM = "pandaserver/taskbuffer/db_proxy_mods/job_complex_module.py"
JSM = "pandaserver/taskbuffer/db_proxy_mods/job_standalone_module.py"
TEM = "pandaserver/taskbuffer/db_proxy_mods/task_event_module.py"


class _Declared:
    """The one thing the fold asks of an attributor: a class's attributes as declared."""

    def declared_attributes(self, cls: str) -> list[str]:
        return {"JobSpec": ["PandaID", "jobStatus", "modificationTime"]}.get(cls, [])


def _set(owner: str, line: int, table: str, value: str, text: str, sources=(), new_row=False) -> SetFrom:
    return SetFrom(
        owner=owner,
        statement=line,
        table=table,
        column=f"{table.lower()}.jobstatus",
        value=value,
        text=text,
        new_row=new_row,
        sources=[HeldSource(kind=kind, name=name) for kind, name in sources],
    )


def test_a_tables_status_column_folds_its_writes_values_and_says_which_keep_it_open():
    """``jobsActive4``'s ``jobStatus`` on pin s: ``getJobs`` 2518 binds ``'sent'``, ``activateJob`` 86 inserts the
    object it set ``'activated'``, ``updateJobStatus`` 241 binds its parameter (the pilot's report) or a select's
    row: the values are the constants, and the parameter and the rows keep the column open.  ``jobsDefined4``'s
    writes all end at constants: closed.  ``jobsArchived`` holds ``JobSpec`` rows the corpus never inserts (the
    schema's procedure copies them): open whatever its writes put."""
    records = [
        TableRecord(name="jobsactive4", rows_of="JobSpec", inserted=True),
        TableRecord(name="jobsdefined4", rows_of="JobSpec", inserted=True),
        TableRecord(name="jobsarchived", rows_of="JobSpec", inserted=False),
        TableRecord(name="jobs_statuslog"),
    ]
    writes = [
        _set(f"{JCM}::JobComplexModule.getJobs", 2518, "jobsActive4", SET_BIND, ":newJobStatus", [(KEY_CONSTANT, "'sent'")]),
        _set(f"{JSM}::JobStandaloneModule.activateJob", 86, "jobsActive4", SET_OBJECT, "job.jobStatus",
             [(KEY_CONSTANT, "'activated'")], new_row=True),
        _set(f"{JCM}::JobComplexModule.updateJobStatus", 241, "jobsActive4", SET_BIND, ":jobStatus",
             [(KEY_PARAMETER, "jobStatus"), (KEY_ROWS, f"panda:{JCM}::JobComplexModule.updateJobStatus@227")]),
        _set(f"{JSM}::JobStandaloneModule.resetDefinedJob", 410, "jobsDefined4", SET_BIND, ":newJobStatus",
             [(KEY_CONSTANT, "'defined'")]),
        _set(f"{JSM}::JobStandaloneModule.keepJob", 189, "jobsDefined4", SET_LITERAL, "waiting"),
        _set(f"{TEM}::TaskEventModule.updateRelatedEventServiceJobs", 1785, "ATLAS_PANDAARCH.jobsArchived", SET_BIND,
             ":newStatus", [(KEY_CONSTANT, "'failed'")]),
    ]
    # The statement's table as the map lowers it: the archive's own name, its schema left off.
    writes[-1].column = "jobsarchived.jobstatus"

    tables.attach_column_values(records, writes, cast(SpecAttributor, _Declared()))

    active, defined, archived, history = records
    (status,) = active.column_values
    assert (status.attribute, status.column, status.values, status.closed) == (
        "JobSpec.jobStatus", "jobstatus", ["activated", "sent"], False
    )
    assert [(one.statement, one.values, one.open) for one in status.writes] == [
        (2518, ["sent"], []),
        (241, [], ["parameter jobStatus", f"rows panda:{JCM}::JobComplexModule.updateJobStatus@227"]),
        (86, ["activated"], []),
    ]
    assert [(one.values, one.closed) for one in defined.column_values] == [(["defined", "waiting"], True)]
    assert [(one.values, one.closed) for one in archived.column_values] == [(["failed"], False)]
    assert history.column_values == []


class _Excluder:
    """What the fold asks of an excluder, answered by name: the expressions that never hold a value, and the texts
    whose table a test picks against one."""

    def __init__(self, never: dict[str, set[str]], texts: set[tuple[str, str]]):
        self.never, self.texts = never, texts

    def excluded(self, file, func, node, expression, value, depth=0):
        return value in self.never.get(ast.unparse(expression), set())

    def by_text(self, file, func, call, table, written, value):
        return (table, value) in self.texts


def _read(one: SetFrom, *values: str) -> SetFrom:
    """*one* with the binds its write reads: each value an expression at a statement of its own."""
    func = ast.parse("def f():\n    pass\n").body[0]
    binds = [sql.Bind(ast.parse(value, mode="eval").body, func.body[0]) for value in values]
    one._reads = [("pkg/m.py", func, lambda: binds)]
    return one


def test_a_value_no_write_of_a_table_puts_and_every_open_one_excludes_is_never_there():
    """P94's question of jobsActive4: 'defined' is put on jobsDefined4 only.  updateJobStatus 241's bind of its
    parameter never holds it (the pilot's report, past VALID_JOB_STATES) and ppEventServiceJob 5327's jobsActive4
    text never runs with it: 'defined' is never in jobsActive4.  jobsDefined4's one write is closed, so the
    'activated' only jobsActive4's writes put is never there.  A table whose rows the corpus does not insert
    (jobsArchived) has no never, its open write's excludes said all the same; and an open write excluding nothing
    keeps the value possible."""
    records = [
        TableRecord(name="jobsactive4", rows_of="JobSpec", inserted=True),
        TableRecord(name="jobsdefined4", rows_of="JobSpec", inserted=True),
        TableRecord(name="jobsarchived", rows_of="JobSpec", inserted=False),
    ]
    status = _read(
        _set(f"{JCM}::JobComplexModule.updateJobStatus", 241, "jobsActive4", SET_BIND, ":jobStatus",
             [(KEY_PARAMETER, "jobStatus")]),
        "jobStatus",
    )
    inserted = _read(
        _set(f"{JCM}::JobComplexModule.ppEventServiceJob", 5327, "jobsActive4", SET_OBJECT, "jobSpec.jobStatus",
             [(KEY_CONSTANT, "'activated'"), (KEY_PARAMETER, "currentJobStatus")], new_row=True),
        "currentJobStatus",
    )
    writes = [
        status,
        inserted,
        _set(f"{JSM}::JobStandaloneModule.resetDefinedJob", 410, "jobsDefined4", SET_BIND, ":newJobStatus",
             [(KEY_CONSTANT, "'defined'")]),
        _read(
            _set(f"{TEM}::TaskEventModule.updateRelatedEventServiceJobs", 1785, "jobsArchived", SET_BIND, ":s",
                 [(KEY_PARAMETER, "s")]),
            "s",
        ),
    ]
    excluder = _Excluder({"jobStatus": {"defined"}, "s": {"defined"}}, {("jobsActive4", "defined")})

    tables.attach_column_values(records, writes, cast(SpecAttributor, _Declared()), cast(Excluder, excluder))

    active, defined, archived = records
    (column,) = active.column_values
    assert [(one.statement, one.excludes) for one in column.writes] == [(5327, ["defined"]), (241, ["defined"])]
    assert column.never == ["defined"]
    assert defined.column_values[0].never == ["activated"]
    assert archived.column_values[0].writes[0].excludes == ["defined"]
    assert archived.column_values[0].never == []

    records[0].column_values = []
    blind = _Excluder({"s": {"defined"}}, set())
    tables.attach_column_values(records[:1], [status, inserted], cast(SpecAttributor, _Declared()), cast(Excluder, blind))
    assert records[0].column_values[0].never == []


def test_a_write_whose_table_is_named_at_run_time_is_an_open_write_of_every_inserted_table_holding_the_column():
    """A statement whose table the reading left a hole (``UPDATE {} SET jobStatus=:s``, the name supplied at run time)
    may write any table holding the column: it is an open write of jobsActive4 and of jobsDefined4, whose rows the
    corpus makes, so 'defined' is never in jobsActive4 only where this write's own way excludes it too -- and of no
    table whose rows the corpus does not make."""
    def records() -> list[TableRecord]:
        return [
            TableRecord(name="jobsactive4", rows_of="JobSpec", inserted=True),
            TableRecord(name="jobsdefined4", rows_of="JobSpec", inserted=True),
            TableRecord(name="jobsarchived", rows_of="JobSpec", inserted=False),
        ]

    def writes() -> list[SetFrom]:
        return [
            _read(
                _set(f"{JCM}::JobComplexModule.updateJobStatus", 241, "jobsActive4", SET_BIND, ":jobStatus",
                     [(KEY_PARAMETER, "jobStatus")]),
                "jobStatus",
            ),
            _set(f"{JSM}::JobStandaloneModule.resetDefinedJob", 410, "jobsDefined4", SET_BIND, ":newJobStatus",
                 [(KEY_CONSTANT, "'defined'")]),
            _read(_set(f"{TEM}::TaskEventModule.relabel", 1740, "{}", SET_BIND, ":s", [(KEY_PARAMETER, "s")]), "s"),
        ]

    held = records()
    tables.attach_column_values(
        held, writes(), cast(SpecAttributor, _Declared()), cast(Excluder, _Excluder({"jobStatus": {"defined"}}, set()))
    )
    active, defined, archived = held
    assert [(one.statement, one.open) for one in active.column_values[0].writes] == [
        (241, ["parameter jobStatus"]),
        (1740, ["parameter s", tables.OPEN_RUN_TIME_TABLE]),
    ]
    assert active.column_values[0].never == []
    assert [one.statement for one in defined.column_values[0].writes] == [410, 1740]
    assert archived.column_values == []

    held = records()
    tables.attach_column_values(
        held,
        writes(),
        cast(SpecAttributor, _Declared()),
        cast(Excluder, _Excluder({"jobStatus": {"defined"}, "s": {"defined"}}, set())),
    )
    assert held[0].column_values[0].never == ["defined"]
