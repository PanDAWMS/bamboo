"""The conditions of a way's places and the exits a run from each can take before the value is read on --
``GuardFrom.at_conditions`` / ``at_exits`` and ``SetFrom.under``, read by ``codemap.panda.heldfrom`` -- on the shapes
of the querier's P203 (``_check_task_with_unprocessed_inputs`` sets ``to_skip = True`` at several places, leaves by a
``raise`` under ``not self._commit()`` or hands the flag back in a tuple; ``getTasksToBeProcessed_JEDI`` drops the
task on it) and P202 (``get_initial_global_share`` binds ``gshare`` one of two ways and raises on ``'Undefined'``
before its ``return``; ``reassignShare`` writes ``gshare`` only past ``if not self.is_valid_share(gshare): return``)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    EXIT_CONTINUE,
    EXIT_RAISE,
    EXIT_RETURN,
    GuardFrom,
    MapFragment,
    SetFrom,
    SourceModule,
)
from bamboo.codemap.panda import attribution, heldfrom, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves
from bamboo.codemap.panda.recognizers import progress, sqlwrite
from tests.test_codemap_heldfrom import PROXY, _build, _line

SOURCES = {
    PROXY: """\
        class TaskModule:
            def _check(self, task_id, label):
                to_skip = False  # F0
                self.cur.execute("SELECT nFiles FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:id", {":id": task_id})
                res = self.cur.fetchone()
                if res is None:
                    to_skip = True  # C1
                    return to_skip, None  # X1
                if label in ["user"]:
                    to_skip = True  # C2
                if to_skip:
                    if not self._commit():
                        raise RuntimeError("Commit error")  # X2
                    return to_skip, res  # X3
                return to_skip, res  # X4

            def process(self, task_ids, label):
                for task_id in task_ids:
                    to_skip_task, res = self._check(task_id, label)
                    if to_skip_task:  # T1
                        continue
                    self.flag = 1  # J1

            def initial_share(self, params):
                if "gshare" in params and self.valid(params["gshare"]):
                    gshare = params["gshare"]  # G1
                else:
                    gshare = self.default_share(params)  # G2
                if gshare == "Undefined":
                    raise RuntimeError("no share")  # X5
                return gshare  # X6

            def default_share(self, params):
                return params["default"]  # D1

            def submit(self, params):
                share = self.initial_share(params)
                if share == "express":  # T2
                    self.flag = 2  # J2

            def turns(self, items):
                for item in items:
                    ready = True  # R0
                    if item is None:
                        continue  # X7
                    if ready:  # T3
                        self.flag = 3  # J3

            def caller(self, items):
                mode = "fast"  # M0
                if not items:
                    return mode  # X8
                self.work(mode)  # H1
                return mode  # X9

            def work(self, mode):
                if mode == "fast":  # T4
                    self.flag = 4  # J4

            def reset(self, flag):
                value = 0  # V0
                if flag:
                    return None  # X10
                self.count = value  # B1
                return value  # X11

            def check(self):
                if self.count > 1:  # T5
                    self.flag = 5  # J5

            def scan(self, items):
                hit = False
                for item in items:
                    if item is None:
                        continue  # X12
                    hit = True  # K1
                if hit:  # T6
                    self.flag = 6  # J6

            def turns_after(self, items):
                ready = True  # R1
                for item in items:
                    if item is None:
                        continue  # X13
                    if ready:  # T7
                        self.flag = 7  # J7

            def pick(self):
                return self.cfg

            def caller_picked(self, flag):
                if flag:
                    mode = self.pick()  # M1
                else:
                    mode = "slow"
                if mode is None:
                    return None  # X14
                self.work(mode)  # H2

            def caller_literal(self):
                self.work("fast")  # H3
                return None  # X15

            def table(self, keys):
                found = {}
                for key in keys:
                    found[key] = True  # P2
                return found  # X16

            def use(self, keys):
                found = self.table(keys)
                if "a" in found:  # T8
                    self.flag = 8  # J8

            def _check_user(self, task_id, label):
                to_skip = task_id in self.skipped
                if label is not None:
                    if task_id is None:
                        to_skip = True  # C3
                    if to_skip:
                        return to_skip  # X17
                return to_skip  # X18

            def process_user(self, task_ids, label):
                for task_id in task_ids:
                    skip = self._check_user(task_id, label)
                    if skip:  # T9
                        continue
                    self.flag = 9  # J9

            def caller_returning(self):
                mode = "slow"  # M3
                return self.work(mode)  # H4

            def turns_twice(self, items):
                for item in items:
                    if item is None:
                        continue  # X19
                    ready = True  # R2
                    if item == 1:
                        continue  # X20
                    if ready:  # T10
                        self.flag = 10  # J10

            def _commit_user(self, task_id):
                try:
                    status = True  # W0
                    if not self._commit():
                        raise RuntimeError("Commit error")  # Y1
                    return status  # Y2
                except Exception:
                    self._rollback()
                    return status  # Y3

            def store_user(self, task_id):
                ok = self._commit_user(task_id)
                if ok:  # T11
                    self.flag = 11  # J11

            def _guarded_div(self, value):
                done = True  # W1
                try:
                    if value is None:
                        raise RuntimeError("missing")  # Y4
                    self.ratio = 1 / value
                except (ZeroDivisionError, TypeError):
                    return False  # Y5
                return done  # Y6

            def divide(self, value):
                ok = self._guarded_div(value)
                if ok:  # T12
                    self.flag = 12  # J12

            def _share_ok(self, share):
                valid = True  # W2
                try:
                    if share == "bad":
                        raise ShareError(share)  # Y7
                    return valid  # Y8
                except ValueError:
                    return False  # Y9

            def share(self, share):
                ok = self._share_ok(share)
                if ok:  # T13
                    self.flag = 13  # J13

            def _lookup(self, table, key):
                hit = True  # W3
                try:
                    if key not in table:
                        raise LookupError(key)  # Y10
                    return hit  # Y11
                except FATAL:  # E1
                    return False  # Y12

            def lookup(self, table, key):
                ok = self._lookup(table, key)
                if ok:  # T14
                    self.flag = 14  # J14

            def _nested(self, value):
                state = True  # W4
                try:
                    try:
                        self.ratio = 1 / value
                    except ZeroDivisionError:
                        raise ValueError("zero")  # Y13
                    return state  # Y14
                except Exception:
                    return state  # Y15

            def nested(self, value):
                ok = self._nested(value)
                if ok:  # T15
                    self.flag = 15  # J15

            def _rethrow(self, value):
                state = True  # W5
                try:
                    self.ratio = 1 / value
                except Exception:
                    raise RuntimeError("zero")  # Y16
                else:
                    if value > 10:
                        raise ValueError("big")  # Y17
                return state  # Y18

            def rethrow(self, value):
                ok = self._rethrow(value)
                if ok:  # T16
                    self.flag = 16  # J16

            def _passed(self, err):
                state = True  # W6
                try:
                    if err is not None:
                        raise err  # Y19
                    return state  # Y20
                except ValueError:  # E2
                    return False  # Y21

            def passed(self, err):
                ok = self._passed(err)
                if ok:  # T17
                    self.flag = 17  # J17

            def _first(self, err):
                hit = True  # W7
                try:
                    raise err  # Y22
                except ValueError:  # E3
                    return hit  # Y23

            def first(self, err):
                ok = self._first(err)
                if ok:  # T18
                    self.flag = 18  # J18

            def _second(self, err):
                hit = True  # W8
                try:
                    raise err  # Y24
                except:
                    return hit  # Y25

            def second(self, err):
                ok = self._second(err)
                if ok:  # T19
                    self.flag = 19  # J19

            def _deep(self, value):
                state = True  # W9
                try:
                    try:
                        if value is None:
                            raise RuntimeError("none")  # Y26
                        self.ratio = 1 / value
                    except ZeroDivisionError:
                        return False  # Y27
                    return state  # Y28
                except Exception:
                    return state  # Y29

            def deep(self, value):
                ok = self._deep(value)
                if ok:  # T20
                    self.flag = 20  # J20

            def _spelled(self):
                state = True  # W10
                try:
                    if self.broken:  # S1
                        raise self.Failure("x")  # Y30
                    return state  # Y31
                except self.Failure:
                    return False  # Y32

            def spelled(self):
                ok = self._spelled()
                if ok:  # T21
                    self.flag = 21  # J21


        class ShareError(ValueError):
            pass


        FATAL = (KeyError, IndexError)
        """,
}
ARMS = (
    ("TaskModule.process", "J1"),
    ("TaskModule.submit", "J2"),
    ("TaskModule.turns", "J3"),
    ("TaskModule.work", "J4"),
    ("TaskModule.check", "J5"),
    ("TaskModule.scan", "J6"),
    ("TaskModule.turns_after", "J7"),
    ("TaskModule.use", "J8"),
    ("TaskModule.process_user", "J9"),
    ("TaskModule.turns_twice", "J10"),
    ("TaskModule.store_user", "J11"),
    ("TaskModule.divide", "J12"),
    ("TaskModule.share", "J13"),
    ("TaskModule.lookup", "J14"),
    ("TaskModule.nested", "J15"),
    ("TaskModule.rethrow", "J16"),
    ("TaskModule.passed", "J17"),
    ("TaskModule.first", "J18"),
    ("TaskModule.second", "J19"),
    ("TaskModule.deep", "J20"),
    ("TaskModule.spelled", "J21"),
)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> MapFragment:
    return _build(tmp_path_factory.mktemp("wc"), sources=SOURCES, arms=ARMS, base=PROXY)


def _at(marker: str) -> str:
    return f"{PROXY}:{_line(PROXY, marker, SOURCES)}"


def _guard(fragment: MapFragment, marker: str, name: str) -> GuardFrom:
    (found,) = [
        one for one in fragment.guard_froms if one.test_line == _line(PROXY, marker, SOURCES) and one.name == name
    ]
    return found


def _exits(guard: GuardFrom, marker: str) -> list[tuple[str, str, bool, int | None, list[str]]]:
    return [(one.at, one.kind, one.hands, one.position, one.tests) for one in guard.at_exits.get(_at(marker), [])]


def test_a_flag_set_in_a_callee_says_each_exit_a_run_from_its_place_can_take(built: MapFragment) -> None:
    """P203: 2275's shape (C2) leaves by the raise under ``not self._commit()`` or hands the flag back at position 0;
    the last return is ruled out by the True it set (``if to_skip:`` always leaves).  C1 hands it at once.  The False
    of F0 reaches neither C1's return (bound again before it) nor the ``if to_skip:`` block -- only the last return."""
    guard = _guard(built, "T1", "to_skip_task")
    assert _exits(guard, "C2") == [
        (_at("X2"), EXIT_RAISE, False, None, ["to_skip", "not self._commit()"]),
        (_at("X3"), EXIT_RETURN, True, 0, ["to_skip", "not (not self._commit())"]),
    ]
    assert _exits(guard, "C1") == [(_at("X1"), EXIT_RETURN, True, 0, [])]
    assert _exits(guard, "F0") == [(_at("X4"), EXIT_RETURN, True, 0, ["not (res is None)", "not (to_skip)"])]


def test_an_exit_a_test_on_the_way_shuts_is_not_said(built: MapFragment) -> None:
    """2268's shape: the flag set in a nested block, then ``if to_skip: ... return`` in the outer one -- the run from
    the place always leaves there; the last return is reached only by the other arm of a test the value decides.  The
    name is bound to a computed value too, so the place's literal is what decides it."""
    assert _exits(_guard(built, "T9", "skip"), "C3") == [(_at("X17"), EXIT_RETURN, True, None, ["to_skip"])]


def test_the_chosen_places_have_their_conditions_and_a_return_no_exits(built: MapFragment) -> None:
    """The callee's returns are one of several the way left it by: each has its tests, no exits of its own."""
    guard = _guard(built, "T1", "to_skip_task")
    assert guard.at_conditions[_at("X1")] == ["res is None"]
    assert guard.at_conditions[_at("X3")][0] == "to_skip"
    assert {_at(marker) for marker in ("X1", "X3", "X4")} <= set(guard.at_conditions)
    assert not {_at(marker) for marker in ("X1", "X3", "X4")} & set(guard.at_exits)


def test_a_binding_one_of_two_says_the_raise_after_it_and_the_return_handing_it(built: MapFragment) -> None:
    """P202: ``gshare`` bound under the share test (G1) or its else (G2): each is a chosen place with its test, and
    each run from it raises on ``'Undefined'`` or returns it whole past that test."""
    guard = _guard(built, "T2", "share")
    assert guard.at_conditions[_at("G1")] == ["'gshare' in params and self.valid(params['gshare'])"]
    assert guard.at_conditions[_at("G2")] == ["not ('gshare' in params and self.valid(params['gshare']))"]
    for place in ("G1", "G2"):
        assert _exits(guard, place) == [
            (_at("X5"), EXIT_RAISE, False, None, ["gshare == 'Undefined'"]),
            (_at("X6"), EXIT_RETURN, True, None, ["not (gshare == 'Undefined')"]),
        ]


def test_a_continue_before_the_read_in_the_loop_is_an_exit_not_a_hand(built: MapFragment) -> None:
    """A flag the test reads in its own function: a run from its place leaves the turn by the ``continue`` before the
    test -- nothing is handed back (the read is here)."""
    guard = _guard(built, "T3", "ready")
    assert _exits(guard, "R0") == [(_at("X7"), EXIT_CONTINUE, False, None, ["item is None"])]


def test_a_parameter_s_place_says_the_exits_before_the_call_handing_it_in(built: MapFragment) -> None:
    """A ParameterFrom's way is read on at the caller's call handing the value in: the return before it is an exit
    that hands nothing on this way (it returns the name, to another caller), the return after it is no exit.  A
    binding at a call whose return the value is (M1) is where the value comes in, not a read: its exits are said.  A
    literal handed at the call itself (H3) is read on at once: no exits."""
    (parameter,) = [one for one in built.parameter_froms if one.owner.endswith("::work") and one.parameter == "mode"]
    assert [(one.at, one.kind, one.hands, one.tests) for one in parameter.at_exits[_at("M0")]] == [
        (_at("X8"), EXIT_RETURN, False, ["not items"])
    ]
    assert [(one.at, one.kind, one.hands, one.tests) for one in parameter.at_exits[_at("M1")]] == [
        (_at("X14"), EXIT_RETURN, False, ["mode is None"])
    ]
    assert _at("H3") in parameter.at_conditions and _at("H3") not in parameter.at_exits
    # A return handing the value in its call is the read, not an exit of the place before it.
    assert _at("M3") in parameter.at_conditions and _at("M3") not in parameter.at_exits


def test_a_way_ends_at_its_first_exit(built: MapFragment) -> None:
    """R2 leaves the turn by the continue after it (X20); the next turn's continue before it (X19) is no exit of this
    way: it ended at X20."""
    assert _exits(_guard(built, "T10", "ready"), "R2") == [(_at("X20"), EXIT_CONTINUE, False, None, ["item == 1"])]


def test_a_loop_s_continue_is_an_exit_only_where_the_loop_holds_the_place_and_the_read(built: MapFragment) -> None:
    """A continue of a loop the read is outside of (K1, read after the loop) or the place is outside of (R1, set
    before the loop the read is in) keeps the value for the read: no exit."""
    assert _at("K1") in _guard(built, "T6", "hit").at_conditions and not _guard(built, "T6", "hit").at_exits
    assert _at("R1") in _guard(built, "T7", "ready").at_conditions and not _guard(built, "T7", "ready").at_exits


def test_a_put_is_handed_back_in_its_container(built: MapFragment) -> None:
    """A put into a container a membership reads (P2): the return of the container hands it."""
    guard = _guard(built, "T8", "found")
    assert _exits(guard, "P2") == [(_at("X16"), EXIT_RETURN, True, None, [])]


def test_a_field_s_place_says_the_exits_before_its_store(built: MapFragment) -> None:
    """A FieldFrom's way is read on at the binding's store: the return before it is an exit, the one after is not."""
    (field,) = [one for one in built.field_froms if one.field == "count"]
    assert [(one.at, one.kind, one.hands, one.tests) for one in field.at_exits[_at("V0")]] == [
        (_at("X10"), EXIT_RETURN, False, ["flag"])
    ]


WRITES = """\
    class TaskModule:
        def reassignShare(self, task_id, gshare):
            if not self.is_valid_share(gshare):
                return  # E1
            sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET gshare=:gshare WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":gshare": gshare, ":jediTaskID": task_id})  # W1

        def setStatus(self, task_id, force):
            status = "ready"  # S0
            if not force:
                return None  # E2
            sql = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":status": status, ":jediTaskID": task_id})  # W2
            return status  # E3

        def readShare(self, task_id):
            sql = "SELECT gshare, status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:jediTaskID"
            self.cur.execute(sql, {":jediTaskID": task_id})
            return self.cur.fetchone()
    """


def test_a_write_says_the_tests_its_statement_runs_under(tmp_path: Path) -> None:
    """P202: reassignShare's UPDATE runs only past the early return on an invalid share.  A SetFrom's way is read on
    at the write's statement: setStatus's return before it is an exit of the constant's place, the one after is not."""
    text = textwrap.dedent(WRITES)
    path = tmp_path / PROXY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    parsed = calls_mod.parsed(path)
    assert parsed is not None
    modules = [
        SourceModule(package="pandaserver", rel_path=PROXY, tree=parsed[1], source=text, blob_sha=blob_sha(text))
    ]
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    writes: list[SetFrom] = []
    with sql.across_calls(calls):
        attributor = attribution.SpecAttributor(progress.spec_attributes(modules), attribution.class_bases(modules))
        attributor.learn_table_classes(modules)
        sqlwrite.extract(modules, "m", "v", attributor, key_froms=[], set_froms=writes)
        sites = sqlwrite.read_site_nodes(sqlwrite.read_side(modules, attributor, calls).statements, "m", "v")
        record = reach.ReachGraph(reach.graph(calls, "m", "v", _DatabaseLeaves()))
        _guards, _parameters, sets, _written, _fields = heldfrom.guard_froms(
            [], sites, {module.rel_path: module.tree for module in modules}, calls, record, writes
        )
    (one,) = [one for one in sets if one.column == "jedi_tasks.gshare"]
    assert one.under == ["not (not self.is_valid_share(gshare))"]
    (status,) = [one for one in sets if one.column == "jedi_tasks.status"]
    place = f"{PROXY}:{_write_line('S0')}"
    assert status.at_conditions == {place: []}
    assert [(one.at, one.kind, one.hands, one.tests) for one in status.at_exits[place]] == [
        (f"{PROXY}:{_write_line('E2')}", EXIT_RETURN, False, ["not force"])
    ]


def _write_line(marker: str) -> int:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(WRITES).splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return found



def _leaving(fragment: MapFragment, test: str, place: str) -> list[tuple[str, str, bool, list[str], list[str]]]:
    return [
        (one.at, one.kind, one.hands, one.tests, one.open_handlers)
        for one in _guard(fragment, test, "ok").at_exits.get(_at(place), [])
    ]


def test_a_raise_a_try_of_its_function_takes_is_no_exit(built: MapFragment) -> None:
    """getUserParameter's shape (entity_module.py 3003, pin s): ``raise RuntimeError("Commit error")`` under ``except
    Exception:``, which hands the value back -- the run goes on in the handler, so the raise is no exit and the
    handler's return is one."""
    assert _leaving(built, "T11", "W0") == [
        (_at("Y2"), EXIT_RETURN, True, ["not (not self._commit())"], []),
        (_at("Y3"), EXIT_RETURN, True, [], []),
    ]


def test_a_raise_no_handler_takes_leaves_the_function(built: MapFragment) -> None:
    """``RuntimeError`` under ``except (ZeroDivisionError, TypeError)``: builtins, told apart by Python's own classes --
    the raise leaves the function, nothing open."""
    assert _leaving(built, "T12", "W1") == [
        (_at("Y4"), EXIT_RAISE, False, ["value is None"], []),
        (_at("Y5"), EXIT_RETURN, False, [], []),
        (_at("Y6"), EXIT_RETURN, True, [], []),
    ]


def test_a_class_of_the_corpus_is_taken_by_a_handler_naming_a_base_of_it(built: MapFragment) -> None:
    """``ShareError(ValueError)`` under ``except ValueError``: its lineage reaches the handler's class."""
    assert _leaving(built, "T13", "W2") == [
        (_at("Y8"), EXIT_RETURN, True, ["not (share == 'bad')"], []),
        (_at("Y9"), EXIT_RETURN, False, [], []),
    ]


def test_a_raise_the_map_cannot_tell_is_an_exit_with_its_open_handlers(built: MapFragment) -> None:
    """A handler naming a module's tuple (``except FATAL``), and a raised name (``raise err``) under ``except
    ValueError``: the class is not resolved -- the raise is an exit and the handler that may take it is open; the run
    goes on through it too."""
    assert _leaving(built, "T14", "W3") == [
        (_at("Y10"), EXIT_RAISE, False, ["key not in table"], [_at("E1")]),
        (_at("Y11"), EXIT_RETURN, True, ["not (key not in table)"], []),
        (_at("Y12"), EXIT_RETURN, False, [], []),
    ]
    assert _leaving(built, "T17", "W6") == [
        (_at("Y19"), EXIT_RAISE, False, ["err is not None"], [_at("E2")]),
        (_at("Y20"), EXIT_RETURN, True, ["not (err is not None)"], []),
        (_at("Y21"), EXIT_RETURN, False, [], []),
    ]


def test_a_raise_in_a_handler_is_taken_only_by_a_try_around_that_try(built: MapFragment) -> None:
    """A raise in an inner handler is held in the outer ``try``'s body: its ``except Exception:`` takes it.  One in
    a handler or the ``else`` of the only ``try`` leaves the function, though its handler catches all."""
    assert _leaving(built, "T15", "W4") == [
        (_at("Y14"), EXIT_RETURN, True, [], []),
        (_at("Y15"), EXIT_RETURN, True, [], []),
    ]
    assert _leaving(built, "T16", "W5") == [
        (_at("Y16"), EXIT_RAISE, False, [], []),
        (_at("Y17"), EXIT_RAISE, False, ["value > 10"], []),
        (_at("Y18"), EXIT_RETURN, True, [], []),
    ]


def test_a_raise_is_the_only_way_into_its_handler(built: MapFragment) -> None:
    """The place just before the ``try``: the way reaches the handler only through the raise.  One a handler may
    take (``raise err`` under ``except ValueError``) is an exit and the way goes on into the handler's return; one a
    handler takes for sure (a bare ``except:`` takes whatever is raised) is no exit, and the way goes on all the
    same."""
    assert _leaving(built, "T18", "W7") == [
        (_at("Y22"), EXIT_RAISE, False, [], [_at("E3")]),
        (_at("Y23"), EXIT_RETURN, True, [], []),
    ]
    assert _leaving(built, "T19", "W8") == [(_at("Y25"), EXIT_RETURN, True, [], [])]


def test_an_outer_try_takes_what_an_inner_one_does_not(built: MapFragment) -> None:
    """``RuntimeError`` in the body of an inner ``try`` whose ``except ZeroDivisionError`` does not take it, held in an
    outer one's body whose ``except Exception:`` does: no exit."""
    assert _leaving(built, "T20", "W9") == [
        (_at("Y27"), EXIT_RETURN, False, [], []),
        (_at("Y28"), EXIT_RETURN, True, [], []),
        (_at("Y29"), EXIT_RETURN, True, [], []),
    ]


def test_a_class_not_resolved_is_taken_where_the_handler_spells_it_as_the_raise_does(built: MapFragment) -> None:
    """``raise self.Failure(...)`` under ``except self.Failure:``: neither resolves, both spell one class."""
    assert _leaving(built, "T21", "W10") == [
        (_at("Y31"), EXIT_RETURN, True, [f"not (self.broken)  [at {_line(PROXY, 'S1', SOURCES)}]"], []),
        (_at("Y32"), EXIT_RETURN, False, [], []),
    ]
