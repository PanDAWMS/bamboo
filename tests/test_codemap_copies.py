"""CP: the changes reader keeps a copy apart from an alias (changes._Reading._copies), and a field end reads a
constant store through inner changes (heldfrom._constant_under_inner)."""

import ast
import copy

from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.recognizers import progress, sqlwrite

MAP_ID, VERSION = "m", "v"

#: CP: pin s's JobSpec.addFile (JobSpec 418-423) with the FileSpec setter it calls; doGenerateBuild's lib.tgz spec and
#: its run copy (JobGenerator 2069-2071, 2131-2134) and doGenerate's turns copying it into each job (1800-1801), cut
#: to the statements on the file's way; one spec handed to every turn's job; a spec whose shared list a shallow copy
#: and a deep copy append to, and one whose shallow copies jobs keep.
CP_FILES = """
import copy


class FileSpec:
    def __init__(self):
        self.type = None
        self.PandaID = None
        self.tags = []

    def set_panda_id_unchanged(self, panda_id):
        self.PandaID = panda_id


class JobSpec:
    def __init__(self):
        self.Files = []
        self.PandaID = None

    def addFile(self, file):
        file.set_panda_id_unchanged(self.PandaID)
        self.Files.append(file)


class JobGenerator:
    def doGenerateBuild(self):
        lib_file_spec = FileSpec()
        lib_file_spec.type = "output"
        runFileSpec = copy.copy(lib_file_spec)
        runFileSpec.type = "input"
        return runFileSpec

    def doGenerate(self, chunks):
        buildFileSpec = self.doGenerateBuild()
        jobs = []
        for chunk in chunks:
            jobSpec = JobSpec()
            if buildFileSpec is not None and chunk:
                tmpBuildFileSpec = copy.copy(buildFileSpec)
                jobSpec.addFile(tmpBuildFileSpec)
            jobs.append(jobSpec)
        return jobs

    def doGenerateTurns(self, jobs):
        fileSpec = FileSpec()
        fileSpec.type = "input"
        for jobSpec in jobs:
            jobSpec.addFile(fileSpec)
        return jobs

    def tagShallow(self, names):
        spec = FileSpec()
        spec.tags = ["lib"]
        for name in names:
            clone = copy.copy(spec)
            clone.tags.append(name)
        return spec.tags

    def tagKept(self, jobs):
        spec = FileSpec()
        spec.tags = ["lib"]
        for jobSpec in jobs:
            clone = copy.copy(spec)
            jobSpec.addFile(clone)
        return spec.tags

    def keptThenCopied(self, jobs):
        spec = FileSpec()
        spec.type = "input"
        jobs[0].addFile(spec)
        clone = copy.copy(spec)
        jobs[1].addFile(clone)
        return spec.type

    def tagDeep(self, names):
        spec = FileSpec()
        spec.tags = ["lib"]
        for name in names:
            clone = copy.deepcopy(spec)
            clone.tags.append(name)
        return spec.tags
"""


def _cp_ways(tmp_path, function, read):
    """The value reader's ways of *read* (``"addFile.type"``: the field ``type`` of the file handed to *function*'s
    addFile call; ``"return"``: the value *function* returns), read at that statement."""
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import MapFragment, SourceModule
    from bamboo.codemap.panda import mustprints
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    rel = "pkg/cp.py"
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CP_FILES)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    _source, tree = calls_mod.parsed(path)
    modules = [SourceModule(package="pkg", rel_path=rel, tree=tree, source=CP_FILES, blob_sha=blob_sha(CP_FILES))]
    calls = sqlwrite.corpus_calls(modules, {"pkg": tmp_path / "pkg"})
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id=MAP_ID, derived_from=VERSION, reach_graph=reach.graph(calls, MAP_ID, VERSION, _DatabaseLeaves())
        )
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, MAP_ID, VERSION)
        values = heldfrom.value_reader(
            [], sites, {module.rel_path: module.tree for module in modules}, calls, reach.ReachGraph(fragment.reach_graph)
        )
        assert values is not None
        mustprints._parented(tree)
        func = next(one for one in ast.walk(tree) if isinstance(one, ast.FunctionDef) and one.name == function)
        if read == "return":
            statement = next(one for one in ast.walk(func) if isinstance(one, ast.Return))
            expr = statement.value
        else:
            call = next(
                one for one in ast.walk(func) if isinstance(one, ast.Call) and getattr(one.func, "attr", "") == "addFile"
            )
            statement = mustprints._statement_at(func, call.lineno)
            expr = ast.Attribute(value=copy.copy(call.args[0]), attr="type", ctx=ast.Load())
            ast.copy_location(expr, call.args[0])
            expr.parent = call  # type: ignore[attr-defined]
            expr.value.parent = expr  # type: ignore[attr-defined]
        ways = values.read(expr, statement, rel, func)
    return [(way.kind, way.name, list(way.steps)) for way in ways]


def test_a_copy_kept_by_a_job_in_a_turn_is_no_change_of_the_object_it_copies(tmp_path):
    """CP (P58-files): doGenerate copies the build's lib.tgz spec into each turn's job (1800-1801).  The copy that an
    earlier turn's addFile kept is a new object, so its PandaID and its place in the job are not buildFileSpec's;
    only what changes their shared values in place is (none can change a text).  The type handed is the run copy's
    ``runFileSpec.type = "input"``."""
    assert _cp_ways(tmp_path, "doGenerate", "addFile.type") == [("constant", "'input'", [])]


def test_an_object_kept_by_every_turn_s_job_is_changed_as_a_whole(tmp_path):
    """doGenerateTurns hands one fileSpec itself to each job: from the second turn on, the job of the turn before
    keeps the object, and what holds it may store into it -- the type is the field's end, left as it is."""
    ways = _cp_ways(tmp_path, "doGenerateTurns", "addFile.type")
    assert ("constant", "'input'", []) not in ways
    assert any(kind == "object" and steps == [".type"] for kind, _name, steps in ways)


def test_a_shallow_copy_s_append_into_a_shared_list_changes_the_object_and_a_deep_copy_s_does_not(tmp_path):
    """tagShallow's clones share spec.tags, and each appends to it: the field end is left (an inner change).
    tagDeep's clones each have a list of their own: spec.tags is what the store put there."""
    shallow = _cp_ways(tmp_path, "tagShallow", "return")
    assert any(kind == "object" and steps == [".tags"] for kind, _name, steps in shallow)
    deep = _cp_ways(tmp_path, "tagDeep", "return")
    assert not any(steps == [".tags"] for _kind, _name, steps in deep)


def test_a_shallow_copy_kept_elsewhere_may_change_the_values_it_shares(tmp_path):
    """tagKept hands each turn's shallow copy of spec to a job, which keeps it: what holds the copy may change
    spec.tags in place (the list is shared), so the field end is left -- not the list the store put there."""
    ways = _cp_ways(tmp_path, "tagKept", "return")
    assert any(kind == "object" and steps == [".tags"] for kind, _name, steps in ways)


def test_a_constant_store_before_the_object_itself_was_kept_is_not_read_through(tmp_path):
    """keptThenCopied stores spec.type, hands spec itself to a job that keeps it, then a shallow copy to another: the
    copy's keeping is an inner change, but before it the object itself was kept, and what holds it may store into
    it -- the type is the field's end, left as it is."""
    ways = _cp_ways(tmp_path, "keptThenCopied", "return")
    assert ("constant", "'input'", []) not in ways
    assert any(kind == "object" and steps == [".type"] for kind, _name, steps in ways)
