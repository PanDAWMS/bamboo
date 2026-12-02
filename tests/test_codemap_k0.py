"""A spec's row read the corpus holds and reads as outside it -- SpecBase's ``pack`` (callfacts.READ_OUTSIDE) -- on an
object built of a spec class: ``codemap.panda.changes`` says it as the row it fills the object from, not as every
method of the corpus named ``pack`` (the workflow module's ``step_spec.pack(res)``)."""

from __future__ import annotations

import ast

import pytest

from bamboo.codemap.panda import changes
from tests.test_codemap_callfacts import PACKAGE, _with_pandautils


def test_a_read_outside_row_read_on_a_built_spec_is_the_row_it_is_handed(tmp_path) -> None:
    calls = _with_pandautils(tmp_path)
    file = f"{PACKAGE}/mod.py"
    func = next(
        node for node in ast.walk(calls.types.tree(file)) if isinstance(node, ast.FunctionDef) and node.name == "reads"
    )
    made = next(node for node in func.body if ast.unparse(node) == "spec = Spec()")
    put = next(node for node in func.body if ast.unparse(node).startswith("spec.__setstate__"))
    found = [
        (change.kind, change.key, change.what, change.line, None if change.value is None else ast.unparse(change.value))
        for change in changes.object_changes(calls, file, func, "spec", made, put)
    ]
    pack_line = next(node.lineno for node in func.body if ast.unparse(node) == "spec.pack(v)")
    assert found == [(changes.CHANGE_ROW, changes.EVERY, "spec.pack", pack_line, "v")]


BASE = (
    "class SpecBase(object):\n"
    "    attributes: tuple[str, ...] = ()\n\n"
    "    def _orig_setattr(self, name, value):\n"
    "        object.__setattr__(self, name, value)\n\n"
    "    def pack(self, values):\n"
    "        for i in range(len(self.attributes)):\n"
    "            self._orig_setattr(self.attributes[i], values[i])\n"
)
MOD = (
    "from pandacommon.pandautils.base import SpecBase\n\n\n"
    "class Spec(SpecBase):\n"
    "    attributes = ('a', 'b')\n\n\n"
    "class Bare:\n"
    "    attributes = ('a',)\n\n\n"
    "def reads(v, maker):\n"
    "    spec = Spec()\n"
    "    spec.pack(v)\n"
    "    spec.done = 1\n"
    "    bare = Bare()\n"
    "    bare.pack(v)\n"
    "    bare.done = 1\n"
    "    other = maker()\n"
    "    other.pack(v)\n"
    "    other.done = 1\n"
    "    mixed = Spec() if v else maker()\n"
    "    mixed.pack(v)\n"
    "    mixed.done = 1\n"
    "    if v:\n"
    "        two = Spec()\n"
    "    else:\n"
    "        two = maker()\n"
    "    two.pack(v)\n"
    "    two.done = 1\n"
    "    if v:\n"
    "        both = Spec()\n"
    "    else:\n"
    "        both = []\n"
    "    both.pack(v)\n"
    "    both.done = 1\n"
)


def _corpus(tmp_path):
    from bamboo.codemap import calls as calls_mod

    (tmp_path / "pkg").mkdir(parents=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "mod.py").write_text(MOD)
    common = tmp_path / "pandacommon"
    (common / "pandautils").mkdir(parents=True)
    (common / "__init__.py").write_text("")
    (common / "pandautils" / "__init__.py").write_text("")
    (common / "pandautils" / "base.py").write_text(BASE)
    calls = calls_mod.Calls(calls_mod.Types({"pkg": tmp_path / "pkg", "pandacommon": common}, {}))
    file = "pkg/mod.py"
    func = next(
        node for node in ast.walk(calls.types.tree(file)) if isinstance(node, ast.FunctionDef) and node.name == "reads"
    )
    return calls, file, func


def _rows_of(tmp_path, name: str) -> list[str]:
    calls, file, func = _corpus(tmp_path)
    made = next(node for node in func.body if ast.unparse(node).startswith(f"{name} = "))
    put = next(node for node in func.body if ast.unparse(node) == f"{name}.done = 1")
    return [change.kind for change in changes.object_changes(calls, file, func, name, made, put)]


def test_the_row_read_is_said_only_where_the_receivers_order_finds_the_outside_pack(tmp_path) -> None:
    """``Spec()``'s pack is SpecBase's: the row.  ``Bare`` declares columns and has no pack, and ``maker()``'s object
    is no class read, nor ``mixed``'s, a Spec or that: none is a row read."""
    assert _rows_of(tmp_path / "spec", "spec") == [changes.CHANGE_ROW]
    assert changes.CHANGE_ROW not in _rows_of(tmp_path / "bare", "bare")
    assert changes.CHANGE_ROW not in _rows_of(tmp_path / "other", "other")
    assert changes.CHANGE_ROW not in _rows_of(tmp_path / "mixed", "mixed")


@pytest.mark.parametrize("name", ["two", "both"])
def test_a_receiver_that_may_be_another_object_is_no_row_read(tmp_path, name: str) -> None:
    """``two`` may be ``maker()``'s object, ``both`` a list: the read asks every class the receiver can be, and these
    are not all read -- so not a row read (object_changes would drop the change anyway, the binding being two)."""
    calls, file, func = _corpus(tmp_path)
    call = next(
        node for node in ast.walk(func) if isinstance(node, ast.Call) and ast.unparse(node) == f"{name}.pack(v)"
    )
    reading = changes._Reading(calls)
    assert reading._reads_row(call, calls.callees(file, func, call), file, func) is False
