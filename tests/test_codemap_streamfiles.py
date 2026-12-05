"""The file a process's stream lands in, where a service template starts its script with a redirect --
``codemap.panda.streamfiles``."""

from __future__ import annotations

from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    Anchor,
    FunctionPrintsNode,
    ModuleDispatch,
    PrintStatement,
    ProcessEnd,
    SourceModule,
    StreamRedirect,
    UncaughtRow,
)
from bamboo.codemap.panda import sql, streamfiles
from bamboo.codemap.panda.plugin import _DatabaseLeaves

PACKAGE = "pkg"

MASTER = """\
import logging
import signal
import sys
import threading

from pkg import work


def main():
    log = logging.getLogger("master")
    log.addHandler(logging.StreamHandler(sys.stdout))
    log.info("master up")
    worker = threading.Thread(target=work.loop)
    worker.start()
    work.run_once("script")


def on_term(sig, frame):
    pass


def unused():
    work.never()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, on_term)
    main()
"""

OTHER = """\
from pkg import work


def main():
    work.alone()


if __name__ == "__main__":
    main()
"""

WORK = """\
import importlib


def loop():
    pass


def run_once(name):
    module = importlib.import_module(f".{name}", "pkg")
    module.main()


def alone():
    pass


def never():
    pass
"""

SCRIPT = """\
def main():
    pass
"""

SYSTEMD = (
    "[Service]\n"
    "EnvironmentFile=/etc/sysconfig/env\n"
    "ExecStart=/bin/sh -c '@@virtual_env_setup@@ && python -u @@install_purelib@@/pkg/master.py"
    " >> /var/log/x/master_stdout.log 2>> /var/log/x/master_stderr.log'\n"
    "Restart=on-failure\n"
)

INITD = """\
#!/bin/sh
# python -u @@install_purelib@@/pkg/master.py >> /var/log/x/commented.log
PROGNAME='python -u @@install_purelib@@/pkg/master.py'
if [[ -z "${LOCK_DIR}" ]]; then
    PIDFILE='/var/log/x/a.pid'
    OUT='/var/log/x/twice_a.log'
else
    PIDFILE=${LOCK_DIR}'/b.pid'
    OUT='/var/log/x/twice_b.log'
fi
LOGSTDOUT='/var/log/x/master_stdout.log'
LOGSTDERR="/var/log/x/master_err.log"
start() {
    $PROGNAME --pidfile $PIDFILE >> $LOGSTDOUT 2>> ${LOGSTDERR}
    $PROGNAME >> $OUT
    { $PROGNAME 2>&1; echo done; } | tee /var/log/x/piped.log
    $PROGNAME --check; echo checked >> /var/log/x/checked.log
    python -u @@install_purelib@@/pkg/elsewhere.py >> /var/log/x/elsewhere.log
}
"""

OTHER_INITD = """\
PROGNAME='python -u @@install_purelib@@/pkg/other.py'
nohup $PROGNAME >> /var/log/x/bg.log 2>> /var/log/x/bg_err.log &
"""


def _line(text: str, snippet: str) -> int:
    return next(number for number, line in enumerate(text.splitlines(), 1) if snippet in line)


def _corpus(tmp_path: Path):
    texts = {"master": MASTER, "other": OTHER, "work": WORK, "script": SCRIPT}
    root = tmp_path / PACKAGE
    root.mkdir(parents=True)
    (root / "__init__.py").write_text("")
    for name, text in texts.items():
        (root / f"{name}.py").write_text(text)
    for name, text in (
        ("systemd/master.service.template", SYSTEMD),
        ("init.d/master.exe.template", INITD),
        ("init.d/other.exe.template", OTHER_INITD),
    ):
        path = tmp_path / streamfiles.TEMPLATES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    calls = calls_mod.Calls(calls_mod.Types({PACKAGE: root}, {}))
    modules = [
        SourceModule(
            package=PACKAGE,
            rel_path=f"{PACKAGE}/{name}.py",
            tree=calls.types.tree(f"{PACKAGE}/{name}.py"),
            source=text,
            blob_sha=blob_sha(text),
        )
        for name, text in texts.items()
    ]
    return calls, modules


def test_a_template_line_running_a_corpus_script_says_the_file_each_stream_is_sent_to(tmp_path):
    _calls, modules = _corpus(tmp_path)
    found = streamfiles.redirects(tmp_path, modules)

    systemd = "templates/systemd/master.service.template"
    initd = "templates/init.d/master.exe.template"
    other = "templates/init.d/other.exe.template"
    run = _line(INITD, "$PROGNAME --pidfile")
    named = _line(INITD, "PROGNAME=")
    assert sorted((one.template, one.line, one.entry, one.stream, one.file, one.at) for one in found) == sorted(
        [
            (systemd, 3, "pkg/master.py", "stdout", "master_stdout.log", []),
            (systemd, 3, "pkg/master.py", "stderr", "master_stderr.log", []),
            (initd, run, "pkg/master.py", "stdout", "master_stdout.log", [named, _line(INITD, "LOGSTDOUT=")]),
            (initd, run, "pkg/master.py", "stderr", "master_err.log", [named, _line(INITD, "LOGSTDERR=")]),
            (other, 2, "pkg/other.py", "stdout", "bg.log", [1]),
            (other, 2, "pkg/other.py", "stderr", "bg_err.log", [1]),
        ]
    )
    # Not files: a comment; a variable set twice ($OUT); a stream sent to another and the rest into a pipe; another
    # command's redirect after `;`; a script the corpus does not hold.
    assert next(one for one in found if one.template == systemd).path == "/var/log/x/master_stdout.log"
    assert isinstance(found[0], StreamRedirect)
    assert streamfiles.redirects(None, modules) == []
    assert streamfiles.redirects(tmp_path / "nowhere", modules) == []


def _node(owner: str, *streams: list[str]) -> FunctionPrintsNode:
    file = owner.partition("::")[0]
    statements = [
        PrintStatement(
            line=number, level="info", rows=[], log_files=["kept.log"] if number == 1 else [], log_streams=one
        )
        for number, one in enumerate(streams, 1)
    ]
    return FunctionPrintsNode(
        name=f"m:{owner}",
        map_id="m",
        derived_from="v",
        owner=owner,
        function=owner.rpartition("::")[2],
        count=len(statements),
        statements=statements,
        log_files=sorted({file for statement in statements for file in statement.log_files}),
        anchor=Anchor(package=PACKAGE, file=file, line_start=1, line_end=2),
    )


def test_a_stream_print_of_a_process_a_template_starts_lands_in_the_file_its_stream_is_sent_to(tmp_path):
    calls, modules = _corpus(tmp_path)
    found = streamfiles.redirects(tmp_path, modules)
    nodes = {
        owner: _node(owner, *streams)
        for owner, streams in (
            ("pkg/master.py::main", (["stdout"], [])),
            ("pkg/work.py::loop", (["stderr"],)),
            ("pkg/work.py::run_once", ([],)),
            ("pkg/script.py::main", (["stdout"],)),
            ("pkg/work.py::alone", (["stdout"], ["stderr"])),
            ("pkg/master.py::unused", (["stdout"],)),
            ("pkg/master.py::on_term", (["stdout"],)),
            ("pkg/work.py::never", (["stdout"],)),
        )
    }
    dispatch = ModuleDispatch(
        owner="pkg/work.py::run_once",
        file="pkg/work.py",
        lines=[_line(WORK, "module.main()")],
        function="main",
        imported_at=[_line(WORK, "import_module")],
        name="f'.{name}'",
        package="'pkg'",
        candidates=["pkg/script.py::main"],
    )
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        placed = streamfiles.attach(list(nodes.values()), found, calls, record, [dispatch])

    systemd = "templates/systemd/master.service.template:3"
    initd = f"templates/init.d/master.exe.template:{_line(INITD, '$PROGNAME --pidfile')}"
    said = {
        (owner, statement.line): (statement.log_files, statement.log_files_from)
        for owner, node in nodes.items()
        for statement in node.statements or []
    }
    assert said == {
        # The entry module's body calls main: its stdout line is in the file both templates send stdout to.
        ("pkg/master.py::main", 1): (["kept.log", "master_stdout.log"], [initd, systemd]),
        ("pkg/master.py::main", 2): ([], []),
        # A thread main starts writes to the same stderr: each template's file for it.
        ("pkg/work.py::loop", 1): (["kept.log", "master_err.log", "master_stderr.log"], [initd, systemd]),
        ("pkg/work.py::run_once", 1): (["kept.log"], []),
        # A function a module dispatch in the process runs.
        ("pkg/script.py::main", 1): (["kept.log", "master_stdout.log"], [initd, systemd]),
        # Another entry's process: its own template's files.
        ("pkg/work.py::alone", 1): (["bg.log", "kept.log"], ["templates/init.d/other.exe.template:2"]),
        ("pkg/work.py::alone", 2): (["bg_err.log"], ["templates/init.d/other.exe.template:2"]),
        # A handler the entry module's body hands on runs in its process.
        ("pkg/master.py::on_term", 1): (["kept.log", "master_stdout.log"], [initd, systemd]),
        # No process a template starts runs them: only the entry module's own body is a root.
        ("pkg/master.py::unused", 1): (["kept.log"], []),
        ("pkg/work.py::never", 1): (["kept.log"], []),
    }
    assert placed == 6
    assert nodes["pkg/work.py::alone"].log_files == ["bg.log", "bg_err.log", "kept.log"]
    assert nodes["pkg/master.py::unused"].log_files == ["kept.log"]


def test_a_print_in_the_script_s_own_body_lands_in_its_stream_s_file_and_another_module_s_body_is_not_placed(
    tmp_path,
):
    """The entry script's ``__main__`` block runs in its process: a ``print()`` there (``file::<module>``) is in the
    file its stream is sent to.  Another module's body runs where it is imported, which the record does not say."""
    calls, modules = _corpus(tmp_path)
    found = streamfiles.redirects(tmp_path, modules)
    nodes = {owner: _node(owner, ["stdout"], ["stderr"]) for owner in ("pkg/master.py::<module>", "pkg/work.py::<module>")}
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        placed = streamfiles.attach(list(nodes.values()), found, calls, record)

    systemd = "templates/systemd/master.service.template:3"
    initd = f"templates/init.d/master.exe.template:{_line(INITD, '$PROGNAME --pidfile')}"
    assert [(s.log_files, s.log_files_from) for s in nodes["pkg/master.py::<module>"].statements] == [
        (["kept.log", "master_stdout.log"], [initd, systemd]),
        (["master_err.log", "master_stderr.log"], [initd, systemd]),
    ]
    assert [(s.log_files, s.log_files_from) for s in nodes["pkg/work.py::<module>"].statements] == [
        (["kept.log"], []),
        ([], []),
    ]
    assert placed == 2


def test_a_started_process_s_traceback_is_in_the_file_its_starter_s_stderr_is_sent_to(tmp_path):
    """A process started in the entry's process inherits its stderr: the runtime's ``Process <name>:`` lands in each
    template's file for it.  A start no template's process runs places none."""
    calls, modules = _corpus(tmp_path)
    found = streamfiles.redirects(tmp_path, modules)

    def end(owner: str) -> ProcessEnd:
        row = UncaughtRow(text="Process Process-{n}:", pattern=r"Process\ Process-[\d:]+:", premises=["runtime"])
        return ProcessEnd(start=f"{owner}:9", target="pkg/work.py::loop", uncaught=[3], uncaught_rows=[row])

    ends = [end("pkg/master.py::main"), end("pkg/work.py::never")]
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        placed = streamfiles.attach_uncaught(ends, found, calls, record)

    systemd = "templates/systemd/master.service.template:3"
    initd = f"templates/init.d/master.exe.template:{_line(INITD, '$PROGNAME --pidfile')}"
    (started,), (never,) = (one.uncaught_rows for one in ends)
    assert (started.files, started.files_from) == (["master_err.log", "master_stderr.log"], [initd, systemd])
    assert started.premises == ["runtime", streamfiles.PREMISE_INHERITED]
    assert (never.files, never.files_from, never.premises) == ([], [], ["runtime"])
    assert placed == 1
