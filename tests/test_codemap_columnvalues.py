"""What a table's column is written with, by the writes the map reads (TableRecord.column_values)."""

from __future__ import annotations

from typing import cast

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
