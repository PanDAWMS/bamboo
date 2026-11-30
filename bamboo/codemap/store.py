"""Read a Code Map's dump.

The map is kept as dumps (``build-map --dump``), one per source version, and is
read from the dump itself (:func:`load_dump`, handed to ``lookup.CodeMap``).  No
database holds it: Neo4j holds the incident graph only.  While the map was stored
there, beside the incident graph under labels of its own, every reading was a
lookup by label and property; a dump is read as it is.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from bamboo.codemap import models
from bamboo.codemap.models import MapFragment


def factored_json(fragment: MapFragment) -> str:
    """*fragment* as a dump: ``{"dump_format": 2, "fragment": {records}, "puts": {id: value}}``
    (:data:`models.DUMP_FORMAT_PUTS`) -- each put's value written once, under an id of its site and its content
    (:func:`models.put_id`), and each change naming its value's id (``value_ref``) where it held a copy.  On pin s a
    value is held on 33 ways in the mean, by 1,630 at most (JediTaskSpec 920's ``errorDialog`` store).  Read through
    :class:`MapFragment` the dump is the fragment again; a reader without that reading fails on it.  A fragment no
    change of which holds a value is written as its records alone."""
    token = models._PUTS_OUT.set({})
    try:
        written = fragment.model_dump_json()
        puts = models._PUTS_OUT.get() or {}
    finally:
        models._PUTS_OUT.reset(token)
    if not puts:
        return written
    return (
        f'{{"dump_format":{models.DUMP_FORMAT_PUTS},"fragment":'
        + written
        + ',"puts":'
        + json.dumps(puts, ensure_ascii=False, separators=(",", ":"))
        + "}"
    )


def resolve_puts(raw: dict[str, Any]) -> dict[str, Any]:
    """The records of *raw*, a dump as ``json.load`` reads it, each change's value put back from its puts: the
    fragment as built, for a reader of the JSON itself.  Each entry is put back once and its object shared by the
    changes naming it.  A dump of the records alone is returned as it is."""
    records, puts = models.dump_parts(raw)
    if puts is None:
        return records
    done: set[str] = set()

    def fill(node: Any) -> None:
        stack = [node]
        while stack:
            here = stack.pop()
            if isinstance(here, dict):
                ref = here.pop("value_ref", None)
                if ref is not None:
                    if ref not in puts:
                        raise ValueError(f"{here.get('at')}: the dump's puts hold no value {ref}")
                    if ref not in done:
                        done.add(ref)
                        fill(puts[ref])
                    here["value"] = puts[ref]
                stack.extend(value for key, value in here.items() if key != "value" or ref is None)
            elif isinstance(here, list):
                stack.extend(here)

    fill(records)
    return records


def load_dump(path: Path, source_root: Optional[Path] = None) -> MapFragment:
    """The map ``build-map --dump`` wrote at *path*, for ``lookup.CodeMap``.

    Where *source_root* is given and the dump names the tree it was built from,
    a dump of another tree is refused -- the readers walk *source_root* beside
    the map, and a map of a different corpus answers about lines that are not
    there.  A build of a git checkout is stamped with its description instead
    (``git:...``), which says no path to compare, and is taken as it is.
    """
    # Parsed first, then validated: MapFragment reads a dump's puts in a validator of its own, before which pydantic
    # parses JSON into Python anyway -- through model_validate_json the parse is held twice (x55s: 7.7 GB at the
    # peak, 3.8 GB so).
    fragment = MapFragment.model_validate(json.loads(Path(path).read_bytes()))
    built_on = fragment.derived_from.removeprefix("source-root:")
    if (
        source_root is not None
        and built_on != fragment.derived_from
        and Path(built_on).resolve() != Path(source_root).resolve()
    ):
        raise ValueError(
            f"the map dump {path} was built on {built_on}, not on {source_root}"
        )
    return fragment
