"""The prints of a put's turn that say its key and its value: :attr:`HeldChange.prints`.

The querier's JM (P152, MT-ready-stuck 3): getTasksToBeProcessed_JEDI's cut at 3301 (pin s) reads
``task_with_jumbo_map[jediTaskID]``, a mapping _make_dicts_tasks_datasets_with_unprocessed_inputs made empty at 1928
and filled at 1959 (``task_with_jumbo_map[jedi_task_id] = use_jumbo``), one row of the select at 1877 a turn.  The
way to the put's value is in the records (:attr:`GuardFrom.items`, :func:`bamboo.codemap.panda.heldfrom.held_elements`);
which value the task's row put is said by the print the turn made before the put -- 1945's ``jediTaskID={0} ...
useJumbo={5}`` --, which no record tied to the put.

For each change putting a value, wherever a record holds it: the prints of the change's turn -- the innermost loop
holding it, else the call -- every way to it passes (:func:`bamboo.codemap.panda.mustprints._turn_prints`' *before*)
whose holes read a name of the change's key or value text, or the attribute chain off one as spelled, that name held
there by the bindings holding it at the change (:func:`bamboo.codemap.pathcond.held_at`): a name bound again between
says another value.  One reading per
change site and texts, shared by the records holding it.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from typing import Any, Iterable

from pydantic import BaseModel

from bamboo.codemap import pathcond
from bamboo.codemap.models import HeldChange, MapFragment
from bamboo.codemap.panda import flow, mustprints

#: An identifier in a text cut short, where it does not parse.
_NAME = re.compile(r"[A-Za-z_]\w*")


def attach(fragment: MapFragment, modules: Iterable[Any]) -> int:
    """Fill :attr:`HeldChange.prints` on every change putting a value in *fragment*'s records.  Returns how many
    changes have a print."""
    trees = {module.rel_path: module.tree for module in modules}
    holes: dict[str, dict[int, list[str]]] = defaultdict(dict)
    for node in fragment.function_prints:
        for statement in node.statements:
            holes[node.owner.partition("::")[0]][statement.line] = [
                hole.expression for row in statement.rows for hole in row.holes or []
            ]
    read: dict[tuple[str, str, str], list[int]] = {}
    found = 0
    for change in _changes(fragment):
        if not change.value_text:
            continue
        key = (change.at, change.key_text if change.key == "*" else "", change.value_text)
        if key not in read:
            read[key] = _prints(change.at, key[1], change.value_text, trees, holes)
        change.prints = list(read[key])
        found += bool(change.prints)
    return found


def _changes(fragment: MapFragment) -> Iterable[HeldChange]:
    """Every :class:`HeldChange` the fragment's records hold, each object once."""
    seen: set[int] = set()
    stack: list[Any] = [getattr(fragment, name) for name in type(fragment).model_fields]
    while stack:
        here = stack.pop()
        if isinstance(here, list):
            stack.extend(here)
            continue
        if isinstance(here, dict):
            stack.extend(here.values())
            continue
        if not isinstance(here, BaseModel) or id(here) in seen:
            continue
        seen.add(id(here))
        if isinstance(here, HeldChange):
            yield here
        for name in type(here).model_fields:
            value = getattr(here, name)
            if isinstance(value, (list, dict, BaseModel)):
                stack.append(value)


def _prints(at: str, key: str, value: str, trees: dict[str, ast.AST], holes: dict[str, dict[int, list[str]]]) -> list[int]:
    file, _sep, number = at.rpartition(":")
    tree = trees.get(file)
    if tree is None or not number.isdigit():
        return []
    mustprints._parented(tree)
    func = mustprints._function_at(tree, int(number))
    place = mustprints._statement_at(func, int(number)) if func is not None else None
    if func is None or place is None:
        return []
    names = _names(key) | _names(value)
    if not names:
        return []
    prints: dict[int, ast.stmt] = {}
    for line in holes.get(file, {}):
        if func.lineno <= line <= (func.end_lineno or func.lineno):  # type: ignore[attr-defined]
            statement = mustprints._statement_at(func, line)
            if statement is not None and statement is not place and mustprints._function_at(tree, line) is func:
                prints[line] = statement
    loops = flow.loops_around(place)
    turn = mustprints._turn_prints(func, place, loops[0] if loops else None, prints)
    found = []
    for line in turn.before:
        printed = {name for hole in holes[file].get(line, []) for name in _names(hole)} & names
        if any(_same(func, name.partition(".")[0], prints[line], place) for name in printed):
            found.append(line)
    return found


def _same(func: ast.AST, name: str, printed: ast.stmt, place: ast.stmt) -> bool:
    """Whether *name* holds at *printed* what it holds at *place*: the same bindings reach both."""
    try:
        there = pathcond.held_at(func, name, printed).sites  # type: ignore[arg-type]
        here = pathcond.held_at(func, name, place).sites  # type: ignore[arg-type]
    except ValueError:
        return False
    return bool(there) and {id(one) for one in there} == {id(one) for one in here}


def _names(text: str) -> set[str]:
    """What *text* reads, each a name or the attribute chain off one as spelled (``self.pid``, not ``self``): a
    print of ``self.taskID`` says nothing of ``self.pid``."""
    if not text:
        return set()
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return set(_NAME.findall(text.removesuffix("...")))
    inner = {id(one.value) for one in ast.walk(tree) if isinstance(one, ast.Attribute)}
    found = set()
    for one in ast.walk(tree):
        if isinstance(one, ast.Attribute) and id(one) not in inner:
            root: ast.expr = one
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                found.add(ast.unparse(one))
        elif isinstance(one, ast.Name) and id(one) not in inner:
            found.add(one.id)
    return found
