"""Where the corpus's functions run -- ``codemap.panda.processes`` -- and a standard library logger's stream
(``codemap.panda.recognizers.logfile``)."""

from __future__ import annotations

import ast
from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    CHANGE_CALL,
    CHANGE_ENTRY,
    CHANGE_STORE,
    EXIT_BREAK,
    EXIT_END,
    EXIT_RETURN,
    LOG_FILES_FOLLOWED,
    LOG_FILES_OF_MODULE,
    START_PROCESS,
    START_THREAD,
    FieldChange,
    FieldState,
    KillWay,
    ModuleCall,
    ModuleDispatch,
    PrintStatement,
    ProcessEnd,
    ProcessExit,
    ProcessKill,
    ProcessStart,
    RunEnd,
    SignalHandler,
    SourceModule,
)
from bamboo.codemap.panda import fieldstate, heldfrom, processes, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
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


KILLS = """\
import importlib
import logging
import multiprocessing
import os
import signal
import subprocess
import threading
import time

import psutil

from pkg.stops import STOP_SIGNALS

END_SIGNALS = [signal.SIGINT, signal.SIGTERM]


def kill_tree(pid, sig=signal.SIGKILL):
    parent = psutil.Process(pid)
    children = parent.children(recursive=True)
    children.append(parent)
    for p in children:
        p.send_signal(sig)


def loop(conn, name=None, lifetime=0):
    def got_end(sig, frame):
        pass

    for sig in END_SIGNALS:
        signal.signal(sig, got_end)
    log = logging.getLogger("worker")
    if conn is None:
        log.error("no pipe")
        return
    while True:
        if time.time() > lifetime:
            log.info("lifetime reached")
            break
        try:
            the_module = importlib.import_module(name)
            while True:
                done = the_module.main(argv=())
                if not done:
                    break
            log.info("finish looping")
        except Exception:
            log.error("failed to run")
            break


class Worker:
    def make(self, conn):
        self.process = multiprocessing.Process(target=loop, args=(conn,))

    def kill(self):
        if self.process.pid is None:
            return
        return kill_tree(self.process.pid)

    def stop(self):
        self.process.terminate()

    def signal_all(self, sig):
        procs = []
        procs.append(self.process)
        for proc in procs:
            proc.send_signal(sig)

    def signal_listed(self, sig):
        for one in [self.process]:
            one.send_signal(sig)


class Spare:
    def make(self):
        self.proc = multiprocessing.Process(target=loop, args=(None,))

    def reset(self):
        self.proc = None

    def kill(self):
        kill_tree(self.proc.pid)


class Master:
    def __init__(self):
        self.pool = set()
        self.flags = {}

    def make_flags(self, names):
        flags = {}
        for name in names:
            entry = {}
            entry["busy"] = False
            flags[name] = entry
        self.flags = flags

    def cycle(self, worker: Worker, now, started, timeout):
        if now - started > timeout:
            self.log.warning("killing worker")
            self.kill_one(worker)
        for name in self.flags:
            attrs = self.flags[name]
            busy = attrs["busy"]
            if busy:
                continue
            attrs["busy"] = True
        if len(self.pool) < 2:
            self.pool.add(Worker())

    def kill_one(self, worker: Worker):
        worker.kill()
        self.pool.discard(worker)
        self.flags[worker.name]["busy"] = False


class Other:
    def check(self):
        if self.ready:
            self.ready = False


def kill_whole():
    os.killpg(os.getpgrp(), signal.SIGKILL)


def queued(queue):
    child = queue.get()
    os.kill(child.pid, signal.SIGKILL)


def serve():
    def stop(sig, frame):
        pass

    for sig in STOP_SIGNALS:
        signal.signal(sig, stop)


def run_command(cmd):
    matcher = subprocess.Popen(cmd)

    def stop():
        matcher.kill()

    timer = threading.Timer(5, stop)
    timer.start()
    return matcher.wait()
"""


STOPS = "import signal\n\nSTOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)\n"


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


def _line(text: str, snippet: str, nth: int = 0) -> int:
    return [number for number, line in enumerate(text.splitlines(), 1) if snippet in line][nth]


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


def test_a_signal_sent_names_the_process_it_reaches_the_start_building_it_and_the_ways_into_it(tmp_path):
    calls, modules = _corpus(tmp_path, kills=KILLS)
    file = f"{PACKAGE}/kills.py"
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        starts = processes.process_starts(calls, modules)
        found = processes.process_kills(calls, modules, record, starts)

    def way(named: str, caller: str, owner_line: tuple, line: str, to: str, conditions=(), handed=()) -> KillWay:
        return KillWay(
            owner=f"{file}::{named}",
            owner_line=_line(KILLS, *owner_line),
            line=_line(KILLS, line),
            how="call",
            conditions=list(conditions),
            caller=f"{file}::{caller}",
            to=f"{file}::{to}",
            handed=list(handed),
        )

    started = f"{file}::Worker.make:{_line(KILLS, 'self.process = multiprocessing.Process(')}"
    # kill_tree's p is read back through the loop, the list's put and psutil's Process to pid, which Worker.kill hands
    # self.process.pid -- the field Worker.make binds, once, to the start of loop -- and Spare.kill self.proc.pid, a
    # field bound to a start and to None: no start is its.  The master's test is on the ways.
    assert found == [
        ProcessKill(
            owner=f"{file}::kill_tree",
            file=file,
            line=_line(KILLS, "p.send_signal(sig)"),
            by="send_signal",
            signal="sig",
            signal_default="signal.SIGKILL",
            whom="p",
            fields=[f"{file}::Spare.proc", f"{file}::Worker.process"],
            started=[started],
            ways=[
                way("Worker.kill", "Worker.kill", ("def kill(self):", 0), "kill_tree(self.process", "kill_tree",
                    ["not (self.process.pid is None)"], ["pid=self.process.pid"]),
                way("Spare.kill", "Spare.kill", ("def kill(self):", 1), "kill_tree(self.proc.pid)", "kill_tree",
                    [], ["pid=self.proc.pid"]),
                way("kill_one", "Master.kill_one", ("def kill_one(",), "worker.kill()", "Worker.kill"),
                way("cycle", "Master.cycle", ("def cycle(",), "self.kill_one(worker)", "Master.kill_one",
                    ["now - started > timeout"]),
            ],
        ),
        ProcessKill(
            owner=f"{file}::Worker.stop",
            file=file,
            line=_line(KILLS, "self.process.terminate()"),
            by="multiprocessing.Process.terminate",
            signal="signal.SIGTERM",
            whom="self.process",
            fields=[f"{file}::Worker.process"],
            started=[started],
        ),
        ProcessKill(
            owner=f"{file}::Worker.signal_all",
            file=file,
            line=_line(KILLS, "proc.send_signal(sig)"),
            by="send_signal",
            signal="sig",
            whom="proc",
            fields=[f"{file}::Worker.process"],
            started=[started],
        ),
        ProcessKill(
            owner=f"{file}::Worker.signal_listed",
            file=file,
            line=_line(KILLS, "one.send_signal(sig)"),
            by="send_signal",
            signal="sig",
            whom="one",
            fields=[f"{file}::Worker.process"],
            started=[started],
        ),
        ProcessKill(
            owner=f"{file}::kill_whole",
            file=file,
            line=_line(KILLS, "os.killpg("),
            by="os.killpg",
            signal="signal.SIGKILL",
            whom="os.getpgrp()",
            own=True,
        ),
        ProcessKill(
            owner=f"{file}::queued",
            file=file,
            line=_line(KILLS, "os.kill(child.pid"),
            by="os.kill",
            signal="signal.SIGKILL",
            whom="child.pid",
            open=[f"{file}:{_line(KILLS, 'child = queue.get()')} queue.get()"],
        ),
        # A process the code builds is the victim itself, read in the function the nested one reads it from.
        ProcessKill(
            owner=f"{file}::run_command.stop",
            file=file,
            line=_line(KILLS, "matcher.kill()"),
            by="subprocess.Popen.kill",
            signal="signal.SIGKILL",
            whom="matcher",
            made=[f"{file}:{_line(KILLS, 'matcher = subprocess.Popen(cmd)')}"],
            ways=[
                KillWay(
                    owner=f"{file}::run_command",
                    owner_line=_line(KILLS, "def run_command("),
                    line=_line(KILLS, "threading.Timer(5, stop)"),
                    how="handed",
                    caller=f"{file}::run_command",
                    to=f"{file}::run_command.stop",
                )
            ],
        ),
    ]


def test_a_signal_handler_names_the_signals_a_loop_sets_it_for(tmp_path):
    calls, modules = _corpus(tmp_path, kills=KILLS, stops=STOPS)
    file = f"{PACKAGE}/kills.py"

    assert processes.signal_handlers(calls, modules) == [
        SignalHandler(
            owner=f"{file}::loop",
            file=file,
            line=_line(KILLS, "signal.signal(sig, got_end)"),
            signals=["signal.SIGINT", "signal.SIGTERM"],
            handler=[f"{file}::loop.got_end"],
            handler_text="got_end",
        ),
        SignalHandler(
            owner=f"{file}::serve",
            file=file,
            line=_line(KILLS, "signal.signal(sig, stop)"),
            signals=["signal.SIGTERM", "signal.SIGINT"],
            handler=[f"{file}::serve.stop"],
            handler_text="stop",
        ),
    ]


def test_the_tests_on_a_kill_s_ways_are_read_as_an_entered_function_s(tmp_path):
    calls, modules = _corpus(tmp_path, kills=KILLS)
    file = f"{PACKAGE}/kills.py"
    trees = {module.rel_path: module.tree for module in modules}
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        kills = processes.process_kills(calls, modules, record, processes.process_starts(calls, modules))
        guards, *_ = heldfrom.guard_froms([], [], trees, calls, record, entered=processes.kill_ways(kills))

    assert sorted((guard.owner, guard.test_line, guard.name, guard.calls) for guard in guards) == sorted(
        [
            (f"{file}::cycle", _line(KILLS, "if now - started > timeout"), name, [_line(KILLS, "self.kill_one(")])
            for name in ("now", "started", "timeout")
        ]
        + [
            (
                f"{file}::Worker.kill",
                _line(KILLS, "if self.process.pid is None"),
                "self.process",
                [_line(KILLS, "kill_tree(self.process")],
            )
        ]
    )


def test_a_started_process_ends_by_its_target_s_returns_end_and_the_breaks_out_of_its_last_loop(tmp_path):
    calls, modules = _corpus(tmp_path, kills=KILLS)
    file = f"{PACKAGE}/kills.py"
    printed = {file: {number for number, line in enumerate(KILLS.splitlines(), 1) if "log." in line}}
    starts = processes.process_starts(calls, modules)
    dispatches = processes.module_dispatches(calls, modules)

    ends, runs = processes.process_ends(calls, modules, starts, dispatches, printed)

    lifetime = ["time.time() > lifetime", "not (conn is None)"]
    went_on = ["not (conn is None)", "not (time.time() > lifetime)"]
    failed = ProcessExit(
        kind=EXIT_BREAK, line=_line(KILLS, "failed to run") + 1, conditions=went_on, prints=[_line(KILLS, "failed to")]
    )
    assert ends[1] == ProcessEnd(
        start=f"{file}::Worker.make:{_line(KILLS, 'self.process = multiprocessing.Process(')}",
        target=f"{file}::loop",
        exits=[
            ProcessExit(kind=EXIT_RETURN, line=_line(KILLS, "no pipe") + 1, conditions=["conn is None"],
                        prints=[_line(KILLS, "no pipe")]),
            ProcessExit(kind=EXIT_END, line=_line(KILLS, "failed to run") + 1),
        ],
        leaves=[
            ProcessExit(kind=EXIT_BREAK, line=_line(KILLS, "lifetime reached") + 1, conditions=lifetime,
                        prints=[_line(KILLS, "lifetime reached")]),
            failed,
        ],
        uncaught=ends[1].uncaught,
        uncaught_rows=ends[1].uncaught_rows,
    )
    # What the runtime writes where it raises past them: the start gives no name; no template, no file yet.
    assert [(row.text, row.pattern, row.files) for row in ends[1].uncaught_rows] == [
        ("Process Process-{n}:", r"Process\ Process-[\d:]+:", [])
    ]
    # Outside the try: the process may end there with no line of loop's; inside it, the handler takes the raise.
    assert _line(KILLS, 'log = logging.getLogger("worker")') in ends[1].uncaught
    assert _line(KILLS, "the_module = importlib") not in ends[1].uncaught
    # The run the dispatch makes: it returns past the loop's test to "finish looping", or raises into the handler,
    # which prints and leaves the worker's loop.
    assert runs == [
        RunEnd(
            owner=f"{file}::loop",
            file=file,
            line=_line(KILLS, "done = the_module.main"),
            returned=[_line(KILLS, "finish looping")],
            leaves=[
                ProcessExit(
                    kind=EXIT_BREAK,
                    line=_line(KILLS, "if not done:") + 1,
                    conditions=["not done  [done := the_module.main(argv=())]", *went_on],
                )
            ],
            handler=_line(KILLS, "except Exception:"),
            raised=[failed],
        )
    ]


KNIGHTS = """\
import multiprocessing


def risky(conn):
    conn.recv()


def safe(conn):
    try:
        conn.recv()
    except Exception:
        pass


def raises(conn):
    raise RuntimeError("no")


class Knight(multiprocessing.Process):
    def run(self):
        self.conn.recv()


def start(conn, label):
    multiprocessing.Process(target=risky, args=(conn,)).start()
    multiprocessing.Process(target=risky, args=(conn,), name="feeder").start()
    multiprocessing.Process(target=risky, args=(conn,), name=f"knight-{label}").start()
    multiprocessing.Process(target=safe, args=(conn,)).start()
    multiprocessing.Process(target=raises, args=(conn,)).start()
    knight = Knight()
    knight.start()
    Knight().start()
"""


def test_a_process_whose_target_raises_past_its_handlers_says_the_runtime_s_first_line_with_its_name(tmp_path):
    """multiprocessing writes ``Process <name>:`` and the traceback: the name the start is built with, or the class's
    default; a start read at its ``start()`` call does not read the name its object was built with; a target
    catching everything writes none."""
    calls, modules = _corpus(tmp_path, knights=KNIGHTS)
    starts = processes.process_starts(calls, modules)

    ends, _runs = processes.process_ends(calls, modules, starts, [], {})

    said = {
        (end.start.rpartition(":")[2], end.target.rpartition("::")[2]): [
            (row.text, row.pattern, row.premises[1:]) for row in end.uncaught_rows
        ]
        for end in ends
    }
    default, given, unread = processes.PREMISE_NAME_DEFAULT, processes.PREMISE_NAME_GIVEN, processes.PREMISE_NAME_UNREAD
    assert said == {
        (str(_line(KNIGHTS, "(conn,)).start()")), "risky"): [
            ("Process Process-{n}:", r"Process\ Process-[\d:]+:", [default])
        ],
        (str(_line(KNIGHTS, 'name="feeder"')), "risky"): [("Process feeder:", r"Process\ feeder:", [given])],
        (str(_line(KNIGHTS, 'name=f"knight-')), "risky"): [("Process {f'knight-{label}'}:", r"Process\ .*:", [given])],
        (str(_line(KNIGHTS, "target=safe")), "safe"): [],
        (str(_line(KNIGHTS, "target=raises")), "raises"): [
            ("Process Process-{n}:", r"Process\ Process-[\d:]+:", [default])
        ],
        (str(_line(KNIGHTS, "knight.start()")), "Knight.run"): [("Process {name}:", r"Process\ .*:", [unread])],
        # Built where it is started, with no name: its class's default.
        (str(_line(KNIGHTS, "Knight().start()")), "Knight.run"): [
            ("Process Knight-{n}:", r"Process\ Knight-[\d:]+:", [default])
        ],
    }
    assert all(row.premises[0] == processes.PREMISE_BOOTSTRAP for end in ends for row in end.uncaught_rows)


STOPPER = """\
import os
import signal
import sys


def start(fatal):
    log.info("starting")
    if fatal:
        print(f"killing the group {os.getpgrp()}", file=sys.stderr)
        log.error("killing")
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os.kill(os.getpid(), signal.SIGTERM)
"""


def test_a_kill_says_the_tests_it_sits_under_and_the_prints_before_it_in_its_block(tmp_path):
    """As a way's: ``JediMaster.start``'s ``os.killpg`` 173 under its test, after its ``print()`` 172 -- a print
    outside the kill's block (``starting``) is not one before it there."""
    calls, modules = _corpus(tmp_path, stopper=STOPPER)
    file = f"{PACKAGE}/stopper.py"
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        kills = processes.process_kills(calls, modules, record, processes.process_starts(calls, modules))
    processes.attach_kill_prints(
        kills, modules, {file: {number for number, line in enumerate(STOPPER.splitlines(), 1) if "print(" in line
                                or "log." in line}}
    )

    assert [(kill.line, kill.own, kill.conditions, kill.prints) for kill in kills] == [
        (_line(STOPPER, "os.killpg("), True, ["fatal"], [_line(STOPPER, "print("), _line(STOPPER, '"killing"')]),
        (_line(STOPPER, "os.kill("), True, [], [_line(STOPPER, '"starting"')]),
    ]


def test_the_fields_a_kill_s_classes_test_name_every_change_of_them(tmp_path):
    calls, modules = _corpus(tmp_path, kills=KILLS)
    file = f"{PACKAGE}/kills.py"
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        kills = processes.process_kills(calls, modules, record, processes.process_starts(calls, modules))

    found = fieldstate.field_states(modules, processes.kill_owners(kills))
    processes.attach_kill_prints(
        kills, modules, {file: {number for number, line in enumerate(KILLS.splitlines(), 1) if "log." in line}}
    )
    assert [(way.caller, way.prints) for way in kills[0].ways if way.prints] == [
        (f"{file}::Master.cycle", [_line(KILLS, "killing worker")])
    ]

    def change(owner: str, snippet: str, how: str, value: str, conditions=()) -> FieldChange:
        return FieldChange(
            owner=f"{file}::{owner}", line=_line(KILLS, snippet), how=how, value=value, conditions=list(conditions)
        )

    # busy: read through a local bound to the entry's key, itself read off a local bound to an entry of flags; an
    # entry make_flags builds whole and puts in the field through a local; a store through the entry's local; one
    # through the field.  Spare tests nothing; Other is on no kill's way.
    assert found == [
        FieldState(
            cls=f"{file}::Worker",
            field="process",
            tests=[f"{file}::Worker.kill:{_line(KILLS, 'if self.process.pid is None')}"],
            changes=[
                change("Worker.make", "self.process = multiprocessing", CHANGE_STORE,
                       "multiprocessing.Process(target=loop, args=(conn,))")
            ],
        ),
        FieldState(
            cls=f"{file}::Master",
            field="flags",
            key="busy",
            tests=[f"{file}::Master.cycle:{_line(KILLS, 'if busy:')}"],
            changes=[
                change("Master.make_flags", 'entry["busy"] = False', CHANGE_ENTRY, "False"),
                change("Master.cycle", 'attrs["busy"] = True', CHANGE_STORE, "True",
                       ["not (busy)  [busy := attrs['busy']]"]),
                change("Master.kill_one", 'self.flags[worker.name]["busy"]', CHANGE_STORE, "False"),
            ],
        ),
        FieldState(
            cls=f"{file}::Master",
            field="pool",
            tests=[f"{file}::Master.cycle:{_line(KILLS, 'if len(self.pool) < 2')}"],
            changes=[
                change("Master.__init__", "self.pool = set()", CHANGE_STORE, "set()"),
                change("Master.cycle", "self.pool.add(", CHANGE_CALL, "self.pool.add(Worker())", ["len(self.pool) < 2"]
                       ),
                change("Master.kill_one", "self.pool.discard(", CHANGE_CALL, "self.pool.discard(worker)"),
            ],
        ),
    ]


# JediMaster.py on pin 88de65c7: launcher whole, two of start's process starts as written (the modules renamed into
# the fixture's package), kill_whole and the __main__ block whole.
JEDI_MASTER = """\
import grp
import multiprocessing
import optparse
import os
import pwd
import signal
import sys
import time
from multiprocessing.synchronize import Event
from types import FrameType
from typing import Any

import daemon
from pandacommon.pandautils.PandaUtils import naive_utcnow

from pandajedi.jediconfig import jedi_config


# the master class of JEDI which runs the main process
class JediMaster:
    # constrictor
    def __init__(self) -> None:
        self.stopEventList: list[Event] = []

    # spawn a knight to have own file descriptors
    def launcher(self, moduleName: str, *args: Any, **kwargs: Any) -> None:
        # import module
        mod = __import__(moduleName)
        for subModuleName in moduleName.split(".")[1:]:
            mod = getattr(mod, subModuleName)
        # launch
        timeNow = naive_utcnow()
        print(f"{str(timeNow)} {moduleName}: INFO    start launcher with pid={os.getpid()}")
        mod.launcher(*args, **kwargs)

    # main loop
    def start(self) -> None:
        taskBufferIF = None
        ddmIF = None
        # the list of JEDI knights
        knightList = []
        # setup TaskRefiner
        for itemStr in jedi_config.taskrefine.procConfig.split(";"):
            items = self.convParams(itemStr)
            vo = items[0]
            plabel = items[1]
            nProc = items[2]
            for iproc in range(nProc):
                parent_conn, child_conn = multiprocessing.Pipe()
                proc = multiprocessing.Process(
                    target=self.launcher, args=("pkg.knight_a", child_conn, taskBufferIF, ddmIF, vo, plabel)
                )
                proc.start()
                knightList.append(proc)
        # setup PostProcessor
        for itemStr in jedi_config.postprocessor.procConfig.split(";"):
            items = self.convParams(itemStr)
            vo = items[0]
            plabel = items[1]
            nProc = items[2]
            for iproc in range(nProc):
                parent_conn, child_conn = multiprocessing.Pipe()
                proc = multiprocessing.Process(
                    target=self.launcher, args=("pkg.knight_b", child_conn, taskBufferIF, ddmIF, vo, plabel)
                )
                proc.start()
                knightList.append(proc)
        # join
        for knight in knightList:
            knight.join()

    def convParams(self, itemStr: str) -> list[Any]:
        return itemStr.split(":")

    # graceful stop
    def stop(self) -> None:
        for stop_event in self.stopEventList:
            stop_event.set()


# kill whole process
def kill_whole(sig: int, frame: FrameType | None) -> None:
    # kill
    os.killpg(os.getpgrp(), signal.SIGKILL)


# main
if __name__ == "__main__":
    # parse option
    parser = optparse.OptionParser()
    parser.add_option("--pid", action="store", dest="pid", default=None, help="pid filename")
    options, args = parser.parse_args()
    uid = None
    gid = None
    if "PANDA_NO_ROOT" not in os.environ:
        if jedi_config.master.uname:
            uid = pwd.getpwnam(jedi_config.master.uname).pw_uid
        if jedi_config.master.gname:
            gid = grp.getgrnam(jedi_config.master.gname).gr_gid
    timeNow = naive_utcnow()
    print(f"{str(timeNow)} JediMaster: INFO    start")
    # make daemon context
    dc = daemon.DaemonContext(stdout=sys.stdout, stderr=sys.stderr, uid=uid, gid=gid)
    with dc:
        # record PID
        go_ahead = True
        try:
            if options.pid:  # pid files are no longer necessary in systemd
                pidFile = open(options.pid, "x")
        except FileExistsError:
            print(f"{str(timeNow)} JediMaster: ERROR    terminated since pid file {options.pid} already exists")
            go_ahead = False
        if go_ahead:
            if options.pid:  # pid files are no longer necessary in systemd
                pidFile.write(f"{os.getpid()}")
                pidFile.close()

            # master
            master = JediMaster()

            # set handler
            def catch_sig(sig: int, frame: FrameType | None) -> None:
                master.stop()
                time.sleep(3)
                kill_whole(sig, frame)

            signal.signal(signal.SIGINT, catch_sig)
            signal.signal(signal.SIGHUP, catch_sig)
            signal.signal(signal.SIGTERM, catch_sig)
            # start master
            master.start()
"""

KNIGHT_A = """\
def launcher(commuChannel, taskBufferIF, ddmIF, vo=None, prodSourceLabel=None):
    return commuChannel
"""

# A knight whose own process sets SIGTERM again.
KNIGHT_B = """\
import signal


def stop(sig, frame):
    return sig


def launcher(commuChannel, taskBufferIF, ddmIF, vo=None, prodSourceLabel=None):
    signal.signal(signal.SIGTERM, stop)
    return commuChannel
"""

# A set at import, not in a __main__ block.
AT_IMPORT = "import signal\n\nsignal.signal(signal.SIGUSR1, signal.SIG_IGN)\n"

# A call of the launcher handing a name the map cannot read.
UNNAMED = """\
from pkg.master import JediMaster


def run(name):
    JediMaster().launcher(name, None, None, None)
"""


# As pin s's master.py and daemons/utils.py: the master sets a handler and starts a worker, whose loop sets one of
# its own and runs a script by name; the script starts a process (add_main.py's AdderThread.proc_launch).
SUPERVISOR = """\
import importlib
import multiprocessing
import signal


def got_end(sig, frame):
    return sig


def end_master(sig, frame):
    return sig


def worker_loop(names, package):
    signal.signal(signal.SIGTERM, got_end)
    for name in names:
        the_module = importlib.import_module(f".{name}", package)
        the_module.main(argv=())


def main():
    signal.signal(signal.SIGTERM, end_master)
    worker = multiprocessing.Process(target=worker_loop, args=(["adder"], "pkg"))
    worker.start()
"""

ADDER = """\
import multiprocessing


def run():
    pass


def main(argv=()):
    child = multiprocessing.Process(target=run)
    child.start()
"""


# A knight whose process starts a child that sets SIGTERM itself.
KNIGHT_PARENT = """\
import multiprocessing
import signal


def quiet(sig, frame):
    return sig


def helper():
    signal.signal(signal.SIGTERM, quiet)


def launcher(commuChannel, taskBufferIF, ddmIF, vo=None, prodSourceLabel=None):
    child = multiprocessing.Process(target=helper)
    child.start()
    return commuChannel
"""


def _knight_starts():
    # The construction's line: the one before its arguments'.
    return [_line(JEDI_MASTER, '"pkg.knight_a"') - 1, _line(JEDI_MASTER, '"pkg.knight_b"') - 1]


def test_a_launcher_by_a_module_s_name_says_the_function_each_call_naming_a_module_runs(tmp_path):
    calls, modules = _corpus(tmp_path, master=JEDI_MASTER, knight_a=KNIGHT_A, knight_b=KNIGHT_B)
    file = f"{PACKAGE}/master.py"
    first, second = _knight_starts()

    found = processes.module_dispatches(calls, modules)

    assert found == [
        ModuleDispatch(
            owner=f"{file}::JediMaster.launcher",
            file=file,
            lines=[_line(JEDI_MASTER, "mod.launcher(*args, **kwargs)")],
            function="launcher",
            imported_at=[_line(JEDI_MASTER, "mod = __import__(moduleName)")],
            name="moduleName",
            package="",
            candidates=[f"{PACKAGE}/knight_a.py::launcher", f"{PACKAGE}/knight_b.py::launcher"],
            named=[
                ModuleCall(
                    at=f"{file}:{first}",
                    caller=f"{file}::JediMaster.start",
                    module="pkg.knight_a",
                    target=f"{PACKAGE}/knight_a.py::launcher",
                    started=True,
                ),
                ModuleCall(
                    at=f"{file}:{second}",
                    caller=f"{file}::JediMaster.start",
                    module="pkg.knight_b",
                    target=f"{PACKAGE}/knight_b.py::launcher",
                    started=True,
                ),
            ],
            whole=True,
        )
    ]
    starts = processes.process_starts(calls, modules)
    assert [(one.line, one.targets) for one in starts if one.kind == START_PROCESS] == [
        (first, [f"{file}::JediMaster.launcher"]),
        (second, [f"{file}::JediMaster.launcher"]),
    ]


def test_a_launcher_called_with_a_name_the_map_cannot_read_is_not_whole(tmp_path):
    calls, modules = _corpus(tmp_path, master=JEDI_MASTER, knight_a=KNIGHT_A, knight_b=KNIGHT_B, unnamed=UNNAMED)

    (found,) = processes.module_dispatches(calls, modules)

    assert [one.module for one in found.named] == ["pkg.knight_a", "pkg.knight_b"]
    assert found.whole is False


def test_a_handler_a_main_block_sets_is_kept_by_the_processes_started_after_it_unless_one_sets_it_again(tmp_path):
    calls, modules = _corpus(
        tmp_path, master=JEDI_MASTER, knight_a=KNIGHT_A, knight_b=KNIGHT_B, at_import=AT_IMPORT
    )
    file = f"{PACKAGE}/master.py"
    first, second = _knight_starts()
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
    starts = processes.process_starts(calls, modules)
    dispatches = processes.module_dispatches(calls, modules)

    found = processes.signal_handlers(calls, modules, record, starts, dispatches)

    both = [f"{file}::JediMaster.start:{first}", f"{file}::JediMaster.start:{second}"]

    def jedi(signal: str, kept: list[str], replaced: list[str]) -> SignalHandler:
        return SignalHandler(
            owner=f"{file}::<module>",
            file=file,
            line=_line(JEDI_MASTER, f"signal.signal({signal}, catch_sig)"),
            signals=[signal],
            handler=[f"{file}::catch_sig"],
            handler_text="catch_sig",
            script=True,
            kept_by=kept,
            replaced_in=replaced,
            kept_premise=processes.KEPT_FORK,
        )

    assert found == [
        SignalHandler(
            owner=f"{PACKAGE}/at_import.py::<module>",
            file=f"{PACKAGE}/at_import.py",
            line=3,
            signals=["signal.SIGUSR1"],
            handler=[],
            handler_text="signal.SIG_IGN",
        ),
        SignalHandler(
            owner=f"{PACKAGE}/knight_b.py::launcher",
            file=f"{PACKAGE}/knight_b.py",
            line=_line(KNIGHT_B, "signal.signal("),
            signals=["signal.SIGTERM"],
            handler=[f"{PACKAGE}/knight_b.py::stop"],
            handler_text="stop",
        ),
        jedi("signal.SIGINT", both, []),
        jedi("signal.SIGHUP", both, []),
        jedi("signal.SIGTERM", both[:1], both[1:]),
    ]


def test_a_handler_set_again_after_it_in_the_same_process_is_kept_by_no_start(tmp_path):
    again = JEDI_MASTER.replace(
        "            # start master\n",
        "            signal.signal(signal.SIGINT, signal.SIG_DFL)\n            # start master\n",
    )
    calls, modules = _corpus(tmp_path, master=again, knight_a=KNIGHT_A, knight_b=KNIGHT_B)
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
    starts = processes.process_starts(calls, modules)
    dispatches = processes.module_dispatches(calls, modules)

    found = processes.signal_handlers(calls, modules, record, starts, dispatches)

    sigint = next(one for one in found if one.handler_text == "catch_sig" and one.signals == ["signal.SIGINT"])
    assert sigint.kept_by == [] and sigint.replaced_in == []
    assert sigint.kept_premise == (
        f"the setting process sets these signals again ({PACKAGE}/master.py:"
        f"{_line(again, 'signal.SIG_DFL')}): not read"
    )


def test_a_start_in_a_process_that_sets_the_signal_again_keeps_that_process_s_handler_not_the_first(tmp_path):
    calls, modules = _corpus(tmp_path, supervisor=SUPERVISOR, adder=ADDER)
    file = f"{PACKAGE}/supervisor.py"
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
    starts = processes.process_starts(calls, modules)
    dispatches = processes.module_dispatches(calls, modules)

    found = processes.signal_handlers(calls, modules, record, starts, dispatches)

    worker = f"{file}::main:{_line(SUPERVISOR, 'multiprocessing.Process(')}"
    child = f"{PACKAGE}/adder.py::main:{_line(ADDER, 'multiprocessing.Process(')}"
    assert [(one.owner, one.kept_by, one.replaced_in, one.kept_premise) for one in found] == [
        (f"{file}::worker_loop", [child], [], processes.KEPT_FORK),
        (f"{file}::main", [], [worker], ""),
    ]


def test_the_starts_a_process_keeping_the_handler_reaches_are_read_the_same_way(tmp_path):
    calls, modules = _corpus(tmp_path, master=JEDI_MASTER, knight_a=KNIGHT_PARENT, knight_b=KNIGHT_A)
    file = f"{PACKAGE}/master.py"
    first, second = (f"{file}::JediMaster.start:{line}" for line in _knight_starts())
    with sql.across_calls(calls):
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
    starts = processes.process_starts(calls, modules)
    dispatches = processes.module_dispatches(calls, modules)

    found = processes.signal_handlers(calls, modules, record, starts, dispatches)

    child = f"{PACKAGE}/knight_a.py::launcher:{_line(KNIGHT_PARENT, 'multiprocessing.Process(')}"
    jedi = {one.signals[0]: one for one in found if one.handler_text == "catch_sig"}
    assert (jedi["signal.SIGINT"].kept_by, jedi["signal.SIGINT"].replaced_in) == ([child, first, second], [])
    assert (jedi["signal.SIGTERM"].kept_by, jedi["signal.SIGTERM"].replaced_in) == ([first, second], [child])
