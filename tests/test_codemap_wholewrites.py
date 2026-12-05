"""What is set on the object a changed-attributes write writes, way by way -- ``codemap.panda.wholewrites``."""

from __future__ import annotations

from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    SET_OBJECT,
    SPEC_SET_CALL,
    SPEC_SET_STORE,
    MapFragment,
    SetFrom,
    SourceModule,
    SpecSet,
)
from bamboo.codemap.panda import sql, wholewrites
from bamboo.codemap.panda.recognizers import sqlwrite

PACKAGE = "pkg"

# As pin j's data carousel: the module's UPDATE writes the spec's changed attributes; TaskBuffer hands the spec on;
# stage_request reads the spec again under its lock and sets status and start_time; another caller sets nothing.
CAROUSEL = """\
class Spec:
    _attributes = ("request_id", "status", "start_time", "modification_time", "parameters")

    def update_parameters(self, params):
        self.parameters = str(params)

    def bindUpdateChangesExpression(self):
        return ""

    def valuesMap(self, useSeq=False, onlyChanged=False):
        return {}


def now():
    return 0


class Module:
    def update_request(self, dc_req_spec: Spec):
        dc_req_spec.modification_time = now()  # M1
        sql = f"UPDATE ATLAS_PANDA.data_carousel_requests SET {dc_req_spec.bindUpdateChangesExpression()} "
        var_map = dc_req_spec.valuesMap(useSeq=False, onlyChanged=True)
        self.cur.execute(sql, var_map)  # W1


class Buffer:
    def __init__(self):
        self.module = Module()

    def update_request(self, dc_req_spec: Spec):
        return self.module.update_request(dc_req_spec)  # F1


class Carousel:
    def __init__(self):
        self.buffer = Buffer()

    def lock(self, spec):
        return spec

    def cancel(self, spec):
        return spec

    def stage(self, dc_req_spec: Spec, extra=None):
        dc_req_spec.ddm_rule_id = "early"  # E0
        locked = self.lock(dc_req_spec)
        dc_req_spec = locked  # B1
        if extra:
            dc_req_spec.update_parameters(extra)  # U1
        self.cancel(dc_req_spec)  # H1
        dc_req_spec.status = "staging"  # S1
        dc_req_spec.start_time = now()  # S2
        self.buffer.update_request(dc_req_spec)  # C1

    def resubmit(self, dc_req_spec: Spec):
        self.buffer.update_request(dc_req_spec)  # C2


def write(spec: Spec, cur):
    cur.execute(f"UPDATE ATLAS_PANDA.workflows SET {spec.bindUpdateChangesExpression()} ", spec.valuesMap())  # W3


def hop3(spec: Spec, cur):
    write(spec, cur)


def hop2(spec: Spec, cur):
    hop3(spec, cur)


def hop1(spec: Spec, cur):
    hop2(spec, cur)


def outer(spec: Spec, cur):
    hop1(spec, cur)  # O1


def outermost(cur):
    outer(Spec(), cur)


class Transaction:
    def update_spec(self, dc_req_spec: Spec):
        sql = f"UPDATE ATLAS_PANDA.data_carousel_requests SET {dc_req_spec.bindUpdateChangesExpression()} "
        self.cur.execute(sql, dc_req_spec.valuesMap(onlyChanged=True))  # W2
"""


def _line(text: str, marker: str) -> int:
    return next(number for number, line in enumerate(text.splitlines(), 1) if line.rstrip().endswith(f"# {marker}"))


def test_a_changed_attributes_write_says_what_each_way_sets_on_its_object_before_it(tmp_path: Path) -> None:
    """The write's function sets modification_time; stage reads the spec again (B1, so E0's ddm_rule_id is on another
    object), may set parameters through its method, hands it to cancel (not read) and sets status and start_time;
    resubmit sets nothing and is handed the spec by no placed call, which the way says, as does a write no call
    reaches.  A write of the whole map (not only_changed) is not one."""
    root = tmp_path / PACKAGE
    root.mkdir()
    (root / "__init__.py").write_text("")
    (root / "dc.py").write_text(CAROUSEL)
    _source, tree = calls_mod.parsed(root / "dc.py")
    modules = [
        SourceModule(package=PACKAGE, rel_path="pkg/dc.py", tree=tree, source=CAROUSEL, blob_sha=blob_sha(CAROUSEL))
    ]
    calls = sqlwrite.corpus_calls(modules, {PACKAGE: root})
    written = SetFrom(
        # As the build names a SetFrom's owner, as a junction's: the file and the function's name alone.
        owner="pkg/dc.py::update_request",
        statement=_line(CAROUSEL, "W1"),
        table="data_carousel_requests",
        column="data_carousel_requests.status",
        value=SET_OBJECT,
        text="dc_req_spec.status",
        only_changed=True,
    )
    whole_map = written.model_copy(update={"statement": _line(CAROUSEL, "M1"), "only_changed": False})
    orphan = written.model_copy(update={"owner": "pkg/dc.py::update_spec", "statement": _line(CAROUSEL, "W2")})
    far = written.model_copy(
        update={
            "owner": "pkg/dc.py::write",
            "statement": _line(CAROUSEL, "W3"),
            "table": "workflows",
            "text": "spec.status",
        }
    )
    # A name the function does not bind is said so, not read as its parameter.
    unbound = written.model_copy(update={"statement": _line(CAROUSEL, "M1"), "text": "other.status"})
    fragment = MapFragment(map_id="m", derived_from="v", set_froms=[written, whole_map, orphan, far, unbound])
    with sql.across_calls(calls):
        assert wholewrites.attach(fragment, calls) == 4

    nobody, whole, alone, written_far = fragment.whole_writes
    assert (nobody.object, nobody.origin, nobody.ways) == (
        "other",
        wholewrites.ORIGIN_UNBOUND.format(at=f"pkg/dc.py:{_line(CAROUSEL, 'M1')}", name="other"),
        [],
    )
    # Four calls out, the route reader stops at outer's call: outermost's call into outer is placed and not read.
    (cut,) = written_far.ways
    assert cut.chain[-1] == f"pkg/dc.py:{_line(CAROUSEL, 'O1')}"
    assert cut.missed == [wholewrites.MISSED_HOPS.format(hops=4, owner="pkg/dc.py::outer")]
    assert (alone.owner, alone.ways) == ("pkg/dc.py::update_spec", [])
    assert alone.origin == wholewrites.ORIGIN_PARAMETER.format(
        name="dc_req_spec", owner="pkg/dc.py::Transaction.update_spec"
    )
    assert alone.missed == ["update_spec: no call in the corpus names it -- reached from outside"]
    markers = ("M1", "F1", "B1", "U1", "H1", "S1", "S2", "C1", "C2")
    at = {marker: f"pkg/dc.py:{_line(CAROUSEL, marker)}" for marker in markers}
    assert (whole.table, whole.object, whole.origin, whole.open) == ("data_carousel_requests", "dc_req_spec", "", [])
    assert whole.sets == [SpecSet(attribute="modification_time", at=at["M1"], value="now()", how=SPEC_SET_STORE)]
    ways = {way.chain[-1]: way for way in whole.ways}
    assert sorted(ways) == [at["C1"], at["C2"]]
    staged = ways[at["C1"]]
    assert (staged.chain, staged.names) == ([at["F1"], at["C1"]], ["dc_req_spec", "dc_req_spec"])
    assert staged.sets == [
        SpecSet(attribute="parameters", at=at["U1"], value="dc_req_spec.update_parameters(extra)", how=SPEC_SET_CALL),
        SpecSet(attribute="start_time", at=at["S2"], value="now()", how=SPEC_SET_STORE),
        SpecSet(attribute="status", at=at["S1"], value="'staging'", how=SPEC_SET_STORE),
    ]
    assert staged.open == [f"{at['H1']} self.cancel(dc_req_spec)"]
    assert staged.origin == f"{at['B1']} dc_req_spec = locked"
    resubmitted = ways[at["C2"]]
    assert (resubmitted.sets, resubmitted.open) == ([], [])
    assert resubmitted.origin == wholewrites.ORIGIN_PARAMETER.format(
        name="dc_req_spec", owner="pkg/dc.py::Carousel.resubmit"
    )
    assert resubmitted.missed == ["resubmit: no call in the corpus names it -- reached from outside"]
    assert staged.missed == []
