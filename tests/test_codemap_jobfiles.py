"""MapFragment.job_files (bamboo.codemap.panda.jobfiles): each file a function adds to a job it makes, with its type
and name there."""

from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.recognizers import progress, sqlwrite

MAP_ID, VERSION = "m", "v"

#: P58-files: pin s's three makers of JobGenerator cut to the statements on their files' ways -- doGenerateBuild's
#: lib.tgz output (2056-2077), the early return of its failed insert (2092-2094) and its run copy (2131-2134),
#: doGenerate's copy of it into each turn's job (1800-1801),
#: doGeneratePrePro's log file -- with JobSpec.addFile (JobSpec 418-423); and a job handed in, and one a callee makes.
JF_MAKERS = """
import copy


class FileSpec:
    def __init__(self):
        self.type = None
        self.lfn = None
        self.PandaID = None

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
    def doGenerateBuild(self, libDsName, tmpStat):
        failedRet = None, None
        buildJobSpec = JobSpec()
        lib_file_spec = FileSpec()
        lib_file_spec.lfn = libDsName + ".lib.tgz"
        lib_file_spec.type = "output"
        buildJobSpec.addFile(lib_file_spec)
        if not tmpStat:
            return failedRet
        runFileSpec = copy.copy(lib_file_spec)
        runFileSpec.type = "input"
        return buildJobSpec, runFileSpec

    def doGenerate(self, chunks, libDsName):
        _buildJob, buildFileSpec = self.doGenerateBuild(libDsName, chunks)
        jobs = []
        for chunk in chunks:
            jobSpec = JobSpec()
            if buildFileSpec is not None and chunk:
                tmpBuildFileSpec = copy.copy(buildFileSpec)
                jobSpec.addFile(tmpBuildFileSpec)
            jobs.append(jobSpec)
        return jobs

    def doGeneratePrePro(self):
        jobSpec = JobSpec()
        tmpOutFileSpec = FileSpec()
        tmpOutFileSpec.type = "log"
        jobSpec.addFile(tmpOutFileSpec)
        return jobSpec

    def makeJob(self) -> JobSpec:
        return JobSpec()

    def addToMade(self):
        jobSpec = self.makeJob()
        fileSpec = FileSpec()
        fileSpec.type = "output"
        jobSpec.addFile(fileSpec)
        return jobSpec

    def addTo(self, jobSpec: JobSpec):
        fileSpec = FileSpec()
        fileSpec.type = "output"
        jobSpec.addFile(fileSpec)
"""


def _jf_build(tmp_path):
    from bamboo.codemap import calls as calls_mod
    from bamboo.codemap import reach
    from bamboo.codemap.gitsource import blob_sha
    from bamboo.codemap.models import MapFragment, SourceModule
    from bamboo.codemap.panda import jobfiles
    from bamboo.codemap.panda.plugin import _DatabaseLeaves

    rel = "pkg/jf.py"
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(JF_MAKERS)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    _source, tree = calls_mod.parsed(path)
    modules = [SourceModule(package="pkg", rel_path=rel, tree=tree, source=JF_MAKERS, blob_sha=blob_sha(JF_MAKERS))]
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
        jobfiles.attach(fragment, modules, values)
    return fragment.job_files


def _jf_at(snippet, after=1):
    return next(number for number, line in enumerate(JF_MAKERS.splitlines(), 1) if number >= after and snippet in line)


def test_each_file_a_maker_adds_to_its_own_job_says_its_type_and_name_there(tmp_path):
    """P58-files: doGenerateBuild adds the lib.tgz typed 'output', its name carrying '.lib.tgz'; doGenerate adds each
    turn a copy of the build's run spec, typed 'input' (CP: the copies earlier turns' jobs kept are new objects);
    doGeneratePrePro adds a log.  addTo adds to a job it is handed and addToMade to one makeJob makes, neither
    the function's own: no record."""
    records = _jf_build(tmp_path)
    got = [
        (
            one.owner.rpartition(".")[2],
            one.line,
            one.job,
            one.made,
            one.file,
            [(way.kind, way.name) for way in one.type],
        )
        for one in records
    ]
    assert got == [
        ("doGenerate", _jf_at("jobSpec.addFile(tmpBuildFileSpec)"), "jobSpec", [_jf_at("jobSpec = JobSpec()", _jf_at("def doGenerate("))],
         "tmpBuildFileSpec", [("constant", "'input'")]),
        ("doGenerateBuild", _jf_at("buildJobSpec.addFile(lib_file_spec)"), "buildJobSpec", [_jf_at("buildJobSpec = JobSpec()")],
         "lib_file_spec", [("constant", "'output'")]),
        ("doGeneratePrePro", _jf_at("jobSpec.addFile(tmpOutFileSpec)"), "jobSpec", [_jf_at("jobSpec = JobSpec()", _jf_at("def doGeneratePrePro"))],
         "tmpOutFileSpec", [("constant", "'log'")]),
    ]
    build = next(one for one in records if one.owner.endswith("doGenerateBuild"))
    assert ("constant", "'.lib.tgz'") in [(way.kind, way.name) for way in build.lfn]
