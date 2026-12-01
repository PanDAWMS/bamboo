"""Where the corpus's functions run -- ``codemap.panda.processes`` -- and a standard library logger's stream
(``codemap.panda.recognizers.logfile``)."""

from __future__ import annotations

import ast
from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    LOG_FILES_FOLLOWED,
    LOG_FILES_OF_MODULE,
    START_PROCESS,
    START_THREAD,
    ModuleDispatch,
    PrintStatement,
    ProcessStart,
    SourceModule,
)
from bamboo.codemap.panda import processes
from bamboo.codemap.panda.recognizers import logfile

PACKAGE = "pkg"

DAEMON = """\
import importlib
import multiprocessing
import threading


class Adder:
    def run(self):
        pass

    def launch(self):
        self.process = multiprocessing.Process(target=self.run)
        self.process.start()


class Ticker(threading.Thread):
    def run(self):
        pass


def spin():
    ticker = Ticker()
    ticker.start()


def loop(names, package):
    module_map = {}
    for name in names:
        the_module = importlib.import_module(f".{name}", package)
        module_map[name] = the_module
    for name in names:
        the_module = module_map[name]
        the_module.main(argv=(), tbuf=None)


def fixed():
    known = importlib.import_module("pkg.a")
    known.main(argv=())


def mixed(name, other):
    either = importlib.import_module(name)
    if other:
        either = other.load()
    either.main(argv=())
"""

SCRIPTS = {
    "a": "def main(argv=(), tbuf=None, **kwargs):\n    return True\n",
    "b": "def main(tbuf=None, **kwargs):\n    return True\n",
    "c": "def main():\n    pass\n",
    "d": "def main(job, argv=(), tbuf=None, **kwargs):\n    return True\n",
}

LOGGING = """\
import logging
import sys


def get_logger():
    my_logger = logging.getLogger("Master")
    handler = logging.StreamHandler(sys.stdout)
    my_logger.addHandler(handler)
    return my_logger


def get_err_logger():
    err_logger = logging.getLogger("Errors")
    err_logger.addHandler(logging.StreamHandler())
    return err_logger


class Master:
    def __init__(self, logger):
        self.logger = logger

    def cycle(self):
        self.logger.warning("killing worker")


def main():
    master = Master(logger=get_logger())
    master.cycle()


def errors():
    get_err_logger().error("failed")


def quiet():
    log = logging.getLogger("other")
    log.info("x")


def serve():
    def on_signal(sig):
        log.info(f"got {sig}")

    def shadowed():
        log.info("x")
        log = logging.getLogger("other")

    def declared():
        global log
        log.info("x")

    # Bound after the definitions: the nested function sees it when it runs.
    log = get_logger()
    return on_signal, shadowed, declared
"""


def _corpus(tmp_path: Path, **texts: str):
    root = tmp_path / PACKAGE
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("")
    for name, text in texts.items():
        (root / f"{name}.py").write_text(text)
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


def _line(text: str, snippet: str) -> int:
    return next(number for number, line in enumerate(text.splitlines(), 1) if snippet in line)


def test_a_starter_handed_a_target_and_a_thread_s_start_say_the_target_runs_in_a_process_or_on_a_thread(tmp_path):
    calls, modules = _corpus(tmp_path, daemon=DAEMON, **SCRIPTS)

    found = processes.process_starts(calls, modules)

    assert found == [
        ProcessStart(
            owner=f"{PACKAGE}/daemon.py::Adder.launch",
            file=f"{PACKAGE}/daemon.py",
            line=_line(DAEMON, "multiprocessing.Process(target=self.run)"),
            targets=[f"{PACKAGE}/daemon.py::Adder.run"],
            kind=START_PROCESS,
            by="multiprocessing.Process",
        ),
        ProcessStart(
            owner=f"{PACKAGE}/daemon.py::spin",
            file=f"{PACKAGE}/daemon.py",
            line=_line(DAEMON, "ticker.start()"),
            targets=[f"{PACKAGE}/daemon.py::Ticker.run"],
            kind=START_THREAD,
            by=f"{PACKAGE}/daemon.py::Ticker",
        ),
    ]


def test_a_module_imported_by_a_name_and_called_names_the_module_level_functions_taking_the_call_s_arguments(tmp_path):
    calls, modules = _corpus(tmp_path, daemon=DAEMON, **SCRIPTS)

    found = processes.module_dispatches(calls, modules)

    # c's main takes no keyword, d's is not given its job; fixed() imports by a literal name; mixed() binds the name
    # to another call's value on one way.
    assert found == [
        ModuleDispatch(
            owner=f"{PACKAGE}/daemon.py::loop",
            file=f"{PACKAGE}/daemon.py",
            lines=[_line(DAEMON, "the_module.main(argv=(), tbuf=None)")],
            function="main",
            imported_at=[_line(DAEMON, "importlib.import_module(f\".{name}\", package)")],
            name="f'.{name}'",
            package="package",
            candidates=[f"{PACKAGE}/a.py::main", f"{PACKAGE}/b.py::main"],
        )
    ]


def _logging_call(calls, function: str, text: str):
    tree = calls.types.tree(f"{PACKAGE}/logs.py")
    func = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == function)
    call = next(node for node in ast.walk(func) if isinstance(node, ast.Call) and ast.unparse(node.func) == text)
    return func, call


def test_a_standard_library_logger_s_stream_handler_names_its_stream_beside_the_files(tmp_path):
    calls, _modules = _corpus(tmp_path, logs=LOGGING)
    reader = logfile.LoggerFiles(calls, {}, {})

    func, call = _logging_call(calls, "cycle", "self.logger.warning")
    landing = reader.of_call(f"{PACKAGE}/logs.py", func, call)
    assert (landing.files, landing.basis, landing.streams) == ([], LOG_FILES_FOLLOWED, ("stdout",))

    func, call = _logging_call(calls, "errors", "get_err_logger().error")
    assert reader.of_call(f"{PACKAGE}/logs.py", func, call).streams == ("stderr",)

    func, call = _logging_call(calls, "quiet", "log.info")
    landing = reader.of_call(f"{PACKAGE}/logs.py", func, call)
    assert (landing.files, landing.basis, landing.streams) == ([], LOG_FILES_FOLLOWED, ())

    assert PrintStatement(line=1, level="info", rows=[]).log_streams == []


def test_a_nested_function_s_logger_is_read_where_its_enclosing_function_binds_it(tmp_path):
    calls, _modules = _corpus(tmp_path, logs=LOGGING)
    reader = logfile.LoggerFiles(calls, {}, {})

    func, call = _logging_call(calls, "on_signal", "log.info")
    landing = reader.of_call(f"{PACKAGE}/logs.py", func, call)
    assert (landing.files, landing.basis, landing.streams) == ([], LOG_FILES_FOLLOWED, ("stdout",))

    # Python's rule: a name the function binds is its own, though bound after the call; one it declares global is
    # the module's.  Neither is serve's: nothing is followed.
    for name in ("shadowed", "declared"):
        func, call = _logging_call(calls, name, "log.info")
        landing = reader.of_call(f"{PACKAGE}/logs.py", func, call)
        assert (landing.basis, landing.streams) == (LOG_FILES_OF_MODULE, ()), name
