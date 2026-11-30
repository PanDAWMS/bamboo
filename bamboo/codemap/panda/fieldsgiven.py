"""The fields a function gives one object from one other object under the same tests: :class:`FieldsGiven`.

A reader carrying a fact from one row to another asks whether two fields of a row were given from one other row:
``propagateResultToJEDI`` adds a finished file of an input type to its dataset's ``nFilesFinished``, and a selection
counts the datasets of input types -- the two meet where the file's type is the type of the dataset its
``datasetID`` names.  The map's records say it where they say both arms' ways (:class:`WriteFrom`): read off the
junctions' passthrough arms and their WriteFroms alone, no source.

- An arm counts where its outcome is a passthrough, its object's ways and its value's way are read to their ends,
  and its value has one way whose last step reads the field the passthrough names: ``datasetSpec.type`` ends at the
  parameter ``datasetSpec`` with the step ``.type``.
- Arms of one function whose objects' ways end alike, whose values' ways end alike but for that step, and whose
  path conditions are the same make one record, where they give two fields or more.
"""

from __future__ import annotations

from typing import Iterable

from bamboo.codemap.models import (
    CHANGE_STORE,
    WRITE_OBJECT,
    WRITE_VALUE,
    FieldsGiven,
    GivenField,
    JunctionNode,
    WriteFrom,
)

_PASSTHROUGH = "passthrough("


def given(junctions: Iterable[JunctionNode], write_froms: Iterable[WriteFrom]) -> list[FieldsGiven]:
    """Each :class:`FieldsGiven` the arms of *junctions* and their *write_froms* say, by owner and first line."""
    arms: dict[tuple[str, str, int], tuple[str, list[str]]] = {}
    for junction in junctions:
        for branch in junction.branches:
            if not branch.outcome.startswith(_PASSTHROUGH) or not branch.outcome.endswith(")"):
                continue
            for line in (branch.line, *branch.other_lines):
                if line is not None:
                    arms[(junction.owner, junction.subject, line)] = (
                        branch.outcome[len(_PASSTHROUGH) : -1],
                        list(branch.path_condition),
                    )
    objects: dict[tuple[str, str, int], WriteFrom] = {}
    values: dict[tuple[str, str, int], WriteFrom] = {}
    for write in write_froms:
        if write.role == WRITE_OBJECT:
            objects[(write.owner, write.subject, write.line)] = write
        elif write.role == WRITE_VALUE:
            values[(write.owner, write.subject, write.line)] = write
    groups: dict[tuple[str, ...], FieldsGiven] = {}
    for key, value in values.items():
        arm = arms.get(key)
        target = objects.get(key)
        if arm is None or target is None or target.stops or value.stops or len(value.sources) != 1:
            continue
        source_field, condition = arm
        (way,) = value.sources
        step = "." + source_field.rpartition(".")[2]
        if not way.steps or way.steps[-1] != step:
            continue
        # The object the fields are read off, without the stores of the field each is read off: those are the given
        # field's, not the object's (``job.creationTime = ...`` before ``job.modificationTime = job.creationTime``).
        source = way.model_copy(
            update={"steps": way.steps[:-1], "changes": [one for one in way.changes if one.kind != CHANGE_STORE]}
        )
        group = (
            key[0],
            *(one.model_dump_json() for one in target.sources),
            "|",
            source.model_dump_json(),
            "|",
            *condition,
        )
        record = groups.setdefault(
            group, FieldsGiven(owner=key[0], target=target.sources, source=source, path_condition=condition)
        )
        record.given.append(GivenField(field=key[1], line=key[2], source_field=source_field))
    found = []
    for record in groups.values():
        if len({one.field for one in record.given}) < 2:
            continue
        record.given.sort(key=lambda one: (one.line, one.field))
        found.append(record)
    return sorted(found, key=lambda one: (one.owner, one.given[0].line))
