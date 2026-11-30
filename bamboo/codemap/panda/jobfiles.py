"""The files each function adds to a job it makes, with what the value reader says of each file's type and name at
the call (:class:`~bamboo.codemap.models.JobFile`).

The querier's P58-files: which of JobGenerator's makers a job came from is told by its files -- doGenerateBuild adds
the lib.tgz as an output (``lib_file_spec.type = "output"``, 2071 on pin s), doGenerate adds a copy of the build's run
spec as an input (``runFileSpec.type = "input"``, 2134, copied at 1800 and added at 1801), doGeneratePrePro adds only
a log and a pseudo input.  No record said which files a job a function makes is given, or what each file's type is
where it is added.

One record per call of ``JobSpec.addFile`` the reach rows place, on a job the function makes itself (the value
reader's object way of the receiver made in the function): the job and file as spelled, the lines making the job,
and the value reader's ways of the file's ``type`` and ``lfn`` read at the call -- an ``lfn`` made of constants and
other values keeps its constant parts (``'.lib.tgz'``) among its sources."""

from __future__ import annotations

import ast
import copy
from typing import Any, Sequence

from bamboo.codemap.models import KEY_OBJECT, JobFile, MapFragment
from bamboo.codemap.panda import mustprints

#: The method of the job's class taking a file into the job's files, as the reach rows' owners spell it.
ADD_FILE = "JobSpec.addFile"
#: The file's fields read at the call.
FIELDS = ("type", "lfn")


def attach(fragment: MapFragment, modules: Sequence[Any], values: Any) -> int:
    """Fill :attr:`MapFragment.job_files`.  *values*: the value reader (:func:`heldfrom.value_reader`); none, no
    record.  Returns how many records."""
    if values is None:
        fragment.job_files = []
        return 0
    trees = {module.rel_path: module.tree for module in modules}
    found: list[JobFile] = []
    for row in fragment.reach_graph:
        lines = sorted(
            {
                line
                for call in row.calls
                if call.how == "call" and call.to.endswith("::" + ADD_FILE)
                for line in (call.lines or [call.line])
            }
        )
        file = row.owner.partition("::")[0]
        tree = trees.get(file)
        if not lines or tree is None:
            continue
        mustprints._parented(tree)
        for line in lines:
            func = mustprints._function_at(tree, line)
            statement = mustprints._statement_at(func, line) if func is not None else None
            if func is None or statement is None:
                continue
            for call in ast.walk(statement):
                if not (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == ADD_FILE.rpartition(".")[2]
                    and call.lineno == line
                    and len(call.args) == 1
                ):
                    continue
                made = _made(values, call.func.value, statement, file, func)
                if not made:
                    continue
                record = JobFile(
                    owner=row.owner,
                    line=line,
                    job=ast.unparse(call.func.value),
                    made=made,
                    file=ast.unparse(call.args[0]),
                )
                for field in FIELDS:
                    expr = ast.Attribute(value=copy.copy(call.args[0]), attr=field, ctx=ast.Load())
                    ast.copy_location(expr, call.args[0])
                    expr.parent = call  # type: ignore[attr-defined]
                    expr.value.parent = expr  # type: ignore[attr-defined]
                    ways = values.read(expr, statement, file, func)
                    sources, stops = values.said(ways, f"{record.file}.{field}", f"{file}:{line}")
                    setattr(record, field, sources)
                    setattr(record, f"{field}_stops", stops)
                found.append(record)
    fragment.job_files = sorted(found, key=lambda one: (one.owner, one.line))
    return len(found)


def _made(values: Any, job: ast.expr, statement: ast.stmt, file: str, func: ast.AST) -> list[int]:
    """The lines of *func* making the job *job* holds at *statement*: its object ways made in *func* itself (no
    route: not handed back by a call)."""
    return sorted(
        {
            way.line
            for way in values.read(job, statement, file, func)
            if way.kind == KEY_OBJECT and way.line is not None and not way.route
        }
    )
