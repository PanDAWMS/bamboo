"""FA: a store after a copy on the way is read from the copy's statement (heldfrom._Reader._filled_always): the copy
is a new object, and the fills after it are its own."""

from tests import test_codemap_copies as CP

#: FA: pin s's doGenerateBuild cut to the run copy's way -- lib_file_spec made (2069), the early return of a failed
#: insert (2092-2094), ``runFileSpec = copy.copy(lib_file_spec)`` (2131) and its type (2134) -- with FileSpec as in
#: tests/test_codemap_copies.py; then the same with the store before the copy, a return between the copy and the
#: store, two copies with a return between them, and a copy in the caller of the function making the object.  Each
#: function's last statement returns the type read.
FA_FILES = """
import copy


class FileSpec:
    def __init__(self):
        self.type = None
        self.PandaID = None


class Maker:
    def buildFailing(self, ok):
        failedRet = None
        lib_file_spec = FileSpec()
        lib_file_spec.type = "output"
        if not ok:
            return failedRet
        runFileSpec = copy.copy(lib_file_spec)
        runFileSpec.type = "input"
        return runFileSpec.type

    def storedBeforeCopy(self):
        spec = FileSpec()
        spec.type = "output"
        clone = copy.copy(spec)
        return clone.type

    def leftBetween(self, ok):
        spec = FileSpec()
        clone = copy.copy(spec)
        if not ok:
            return None
        clone.type = "input"
        return clone.type

    def twoCopies(self, ok):
        spec = FileSpec()
        first = copy.copy(spec)
        if not ok:
            return None
        second = copy.copy(first)
        second.type = "input"
        return second.type

    def copyInCaller(self):
        spec = self.makeTyped()
        clone = copy.copy(spec)
        return clone.type

    def makeTyped(self):
        spec = FileSpec()
        spec.type = "output"
        return spec
"""


def _type_read(tmp_path, monkeypatch, function):
    """The value reader's ways of the type *function* returns at its last statement (the top-level ``return``;
    tests/test_codemap_copies.py's reader, on FA_FILES)."""
    monkeypatch.setattr(CP, "CP_FILES", FA_FILES)
    return CP._cp_ways(tmp_path, function, "return")


def test_a_store_after_a_copy_runs_whenever_the_copy_is_made_though_the_making_returns_early(tmp_path, monkeypatch):
    """doGenerateBuild's shape: a return between the making and the copy leaves the function without the copy, so
    every copy is followed by its store -- the type is the store's 'input'."""
    assert _type_read(tmp_path, monkeypatch, "buildFailing") == [("constant", "'input'", [])]


def test_a_store_before_the_copy_is_read_from_the_object_s_own_making(tmp_path, monkeypatch):
    """storedBeforeCopy stores spec.type before copying it: the copy holds what the store put there."""
    assert _type_read(tmp_path, monkeypatch, "storedBeforeCopy") == [("constant", "'output'", [])]


def test_a_return_between_the_copy_and_its_store_leaves_the_field_end(tmp_path, monkeypatch):
    """leftBetween may leave between the copy and the store: the store is not shown to run whenever the copy is
    made, and the type is the field's end, left as it is."""
    ways = _type_read(tmp_path, monkeypatch, "leftBetween")
    assert ("constant", "'input'", []) not in ways
    assert any(kind == "object" and steps == [".type"] for kind, _name, steps in ways)


def test_the_last_copy_before_the_store_is_the_object_made(tmp_path, monkeypatch):
    """twoCopies returns early between its first copy and its second: the store follows the second copy, which is
    the object read."""
    assert _type_read(tmp_path, monkeypatch, "twoCopies") == [("constant", "'input'", [])]


def test_a_copy_in_another_function_is_not_the_making_of_a_store_in_this_one(tmp_path, monkeypatch):
    """copyInCaller copies what makeTyped made and typed: makeTyped's store runs whenever its object is made; the
    caller's copy, before it in the file, is not that function's."""
    assert _type_read(tmp_path, monkeypatch, "copyInCaller") == [("constant", "'output'", [])]
