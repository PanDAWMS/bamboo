"""A test's value from what is known: one evaluator for the map and its readers.

The map decides a test with the constants its code fixes --
:func:`bamboo.codemap.pathcond.decided` with the literal a caller
hands a flag parameter -- and a reader of a run decides it with what the run
printed and the rows it read.  The question is one, so the evaluator is one:
the values are the caller's, and each carries where it came from.

* **Three values.**  ``True``, ``False`` and :data:`UNKNOWN`, with ``and`` /
  ``or`` short-circuiting the way Python does and unknown only where it has
  to be: ``taskSpec.status == "running" or useScout`` is ``True`` with the
  status alone.
* **Literals fold.**  ``-1`` is a value, as :func:`ast.literal_eval` reads
  it; a list, tuple or set of known values is the list of them.
* **Comparisons are Python's.**  ``==``, ``in``, ``is``, the orderings and a
  chain of them (``0 < nRow <= limit``, false where any pair is); one Python
  cannot make is unknown, not an error: ``None in 3`` or ``None > 0`` says
  nothing of the run.
* **Arithmetic is on numbers.**  ``+``, ``-``, ``*``, ``/``, ``//``, ``%``
  and a sign on ints and floats known (:func:`_arithmetic`): sqlEA's
  ``totFinished >= totJobs * minSuccessScouts / 10`` is decided by the three
  counts.  A string's ``+``, a bool, ``**`` and a zero divisor are unknown.
* **A call is the reader's.**  The map runs no code of the corpus.  A call is
  looked up by its text, as a printed hole of it would be put
  (``str(self.job.altStgOutFileList())``), unless the reader hands a function
  for its name (:attr:`Env.call`): a reader that has read a helper as pure
  -- the querier's ``DataServiceUtils.getDestinationSE`` -- runs it there.
  A ``**`` spread is not read, so such a call is unknown.
* **A substitution that finds nothing** (:func:`_sub_unmatched`).  Where no
  hole and no reader's function says it, ``re.sub(pattern, repl, string)``
  whose pattern and string are known and do not match is the string, whatever
  it would have put in: insertNewJob's ``re.sub('\\$ORIGINPANDAID',
  str(originPandaID), job.jobName)`` on a name without the token.  A match is
  unknown, its replacement known or not.
* **A standard function on a literal** (:func:`run`).  A few functions of
  Python's own, whose value depends on what they are handed alone and which
  change nothing, are run on a known value: whether ``json.loads('')`` or
  ``int(None)`` raises is Python's to say, not a run's.
* **Decidable before the values** (:func:`decidable`).  Whether the test
  will be decided once named expressions get their values -- a printed hole
  is known by its text before its value is read -- on the evaluator's own
  shapes, so the answer and the later evaluation cannot disagree.
* **Solving backwards** (:func:`solve`).  A test whose outcome is known with
  some atoms unknown: every assignment of the unknown atoms is tried, and an
  atom that comes out the same in every assignment that reproduces the
  outcome is settled.  A settled ``a == b`` hands the known side's value to
  the other.
"""

from __future__ import annotations

import ast
import functools
import itertools
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple, Optional, Union


class _Unknown:
    def __repr__(self) -> str:
        return "UNKNOWN"

    def __bool__(self) -> bool:
        raise TypeError("an unknown value has no truth value")


#: What a value or a test is where what is known does not say.
UNKNOWN: Any = _Unknown()


class _NotRead:
    def __repr__(self) -> str:
        return "NOT_READ"


#: What :meth:`Env.value` gives for an expression it leaves to :func:`ev`.
NOT_READ: Any = _NotRead()

#: The comparisons a test is decided by.
_COMPARE: dict[type, Callable[[Any, Any], Any]] = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: lambda a, b: a is b,
    ast.IsNot: lambda a, b: a is not b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
}

#: The arithmetic a value is computed by, on numbers (:func:`_number`): no ``**``, whose value can be too large to
#: compute.
_ARITHMETIC: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}
#: The signs a number is read with.
_SIGNS: dict[type, Callable[[Any], Any]] = {ast.USub: lambda a: -a, ast.UAdd: lambda a: +a}


@dataclass
class Value:
    """One known value and where it came from."""

    value: Any
    source: str


@dataclass
class Env:
    """What is known at one decision, each value with its source.

    A reader with more to look up -- the rows a run read, under the names
    its question binds -- extends :meth:`canonical` and :meth:`lookup`.
    """

    values: dict[str, Value] = field(default_factory=dict)
    #: expressions known not to hold what the test saw, with why
    stale: dict[str, str] = field(default_factory=dict)
    #: each expression a value was taken for, with its source (or why it was unknown)
    used: dict[str, str] = field(default_factory=dict)
    #: the function to run for a call's name, or None to look the call up by its text
    call: Optional[Callable[[str], Optional[Callable[..., Any]]]] = None

    def canonical(self, text: str) -> str:
        """The key *text* is held under."""
        return text

    def put(self, text: str, value: Any, source: str) -> None:
        self.values[self.canonical(text)] = Value(value, source)

    def put_printed(self, text: str, printed: str, source: str) -> None:
        """A value read out of a log line, as Python reads its repr where it can.

        A hole ``{str(x)}`` that reads back as a literal other than a string
        says what ``x`` was, too (``str(self.job.altStgOutFileList())``).
        """
        value, shared = _printed_literal(printed)
        if not shared:
            value = ast.literal_eval(printed)
        self.put(text, value, source)
        inner = _str_of(text)
        if (
            inner
            and not isinstance(value, str)
            and self.canonical(inner[1]) not in self.values
        ):
            self.put(inner[1], value, f"{source}, printed as str()")

    def value(self, node: ast.AST) -> Any:
        """What the reader reads *node* as itself, before :func:`ev` does, or :data:`NOT_READ` to leave it to
        :func:`ev`.  This reader reads none: a run's values are looked up by their text.  A reader running a definition
        of the corpus (:mod:`bamboo.codemap.panda.rundef`) reads its names, operators and calls as Python runs them,
        and leaves ``and`` / ``or`` / ``not`` and the comparisons to the three values here."""
        return NOT_READ

    def lookup(self, text: str) -> Any:
        key = self.canonical(text)
        for stale in (text, key):
            if stale in self.stale:
                self.used[text] = f"unknown: {self.stale[stale]}"
                return UNKNOWN
        if key in self.values:
            self.used[text] = self.values[key].source
            return self.values[key].value
        return UNKNOWN

    def knows(self, text: str) -> bool:
        """Whether :meth:`lookup` gives *text* a value, without taking it; a reader extending one extends both."""
        key = self.canonical(text)
        return key in self.values and text not in self.stale and key not in self.stale


#: The values a printed text reads back as that no one can change, and so may be handed to every env
_IMMUTABLE = (str, bytes, int, float, complex, type(None), type(Ellipsis))


def _unchangeable(value: Any) -> bool:
    return isinstance(value, _IMMUTABLE) or (isinstance(value, tuple) and all(_unchangeable(v) for v in value))


@functools.lru_cache(maxsize=None)
def _printed_literal(printed: str) -> tuple[Any, bool]:
    """*printed* as :meth:`Env.put_printed` reads it, and whether that value can be handed out again: read once per
    text, as a walk builds an env with the same holes at every test on every path.  A list, a dict or a set is read
    anew for each env (``False``), as one env's reader may change it."""
    try:
        value = ast.literal_eval(printed)
    except (ValueError, SyntaxError):
        return printed, True
    return value, _unchangeable(value)


@functools.lru_cache(maxsize=None)
def _str_of(text: str) -> Optional[re.Match]:
    """The match of a hole ``str(x)``'s text, read once per text (:meth:`Env.put_printed`)."""
    return re.fullmatch(r"str\((.+)\)", text)


def strip_annotation(text: str) -> str:
    """Drop the ``  [name := expr]`` a path condition carries for a bare local."""
    return re.sub(r"\s+\[\w+ := .*\]$", "", text)


def read_elsewhere(text: str) -> bool:
    """Whether a path condition is read where the function's passes cannot say it: ``  [in f()]``, tested in a
    method the function calls, its names the callee's; ``  [at N]``, a later write's test, its names as they are
    when line N's test runs, after the branch's write."""
    return re.search(r"\s+\[(in \w+\(\)|at \d+)\]$", text) is not None


def text_of(node: ast.AST) -> str:
    """``ast.unparse`` of *node*, kept on it: a test is read again for each set of values, and unparsing it was most
    of :func:`pathcond.decided`'s time."""
    held = getattr(node, "_evaluate_text", None)
    if held is None:
        held = ast.unparse(node)
        node._evaluate_text = held  # type: ignore[attr-defined]
    return held


def _call(node: ast.Call, env: Env) -> Any:
    # A printed hole is known by its text first, as :func:`decidable` reads it: the value a run printed, not one
    # run again from what else is known.
    if env.knows(text_of(node)):
        return env.lookup(text_of(node))
    name = text_of(node.func)
    run = env.call(name) if env.call is not None else None
    if run is None:
        unmatched = _sub_unmatched(node, name, env)
        if unmatched is not UNKNOWN:
            env.used[text_of(node)] = "re.sub: the pattern does not match"
            return unmatched
        tested = _predicate(node, name, env)
        if tested is not UNKNOWN:
            env.used[text_of(node)] = f"called {name}"
            return tested
        return env.lookup(text_of(node))
    if any(one.arg is None for one in node.keywords):
        return UNKNOWN  # a ** spread: what it hands is not read
    args = [ev(one, env) for one in node.args]
    kwargs = {one.arg: ev(one.value, env) for one in node.keywords if one.arg}
    if any(one is UNKNOWN for one in [*args, *kwargs.values()]):
        return UNKNOWN
    result = run(*args, **kwargs)
    env.used[text_of(node)] = f"called {name}"
    return result


def _sub_unmatched(node: ast.Call, name: str, env: Env) -> Any:
    """The string of ``re.sub(pattern, repl, string)`` -- three arguments by position, no keyword -- where the
    known pattern does not match the known string, the replacement unread; :data:`UNKNOWN` otherwise.  Whether
    it matches is a value's question, so :func:`decidable` does not read the call."""
    if name != "re.sub" or len(node.args) != 3 or node.keywords:
        return UNKNOWN
    pattern, string = ev(node.args[0], env), ev(node.args[2], env)
    if not (isinstance(pattern, str) and isinstance(string, str)):
        return UNKNOWN
    try:
        found = re.search(pattern, string)
    except re.error:
        return UNKNOWN
    return string if found is None else UNKNOWN


#: The matches :func:`_predicate` runs, by the name a reader spells them with.
_MATCHES: dict[str, Callable[[str, str], Any]] = {
    "re.search": re.search,
    "re.match": re.match,
    "re.fullmatch": re.fullmatch,
}
#: The string methods :func:`_predicate` runs: a prefix's and a suffix's test.
_AFFIXES = ("startswith", "endswith")


def _predicate(node: ast.Call, name: str, env: Env) -> Any:
    """A library test of known strings, run: ``re.search`` / ``re.match`` / ``re.fullmatch`` of a known pattern on a
    known string -- two arguments by position, no keyword, so no flags -- True where it matches (what a test asks of a
    match: a Match object is no value to keep) and None where not; a known string's ``startswith`` / ``endswith`` of
    a known string or tuple of strings, True or False.  :data:`UNKNOWN` otherwise, and where the pattern does not
    compile.  ``panda_callback_msg_processor``'s ``re.search(r"_dis\\d+$", dsn) is None`` is decided with ``dsn``."""
    if node.keywords:
        return UNKNOWN
    matcher = _MATCHES.get(name)
    if matcher is not None:
        if len(node.args) != 2:
            return UNKNOWN
        pattern, string = ev(node.args[0], env), ev(node.args[1], env)
        if not (isinstance(pattern, str) and isinstance(string, str)):
            return UNKNOWN
        try:
            return True if matcher(pattern, string) is not None else None
        except re.error:
            return UNKNOWN
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in _AFFIXES and len(node.args) == 1:
        receiver, affix = ev(func.value, env), ev(node.args[0], env)
        if not isinstance(receiver, str):
            return UNKNOWN
        if isinstance(affix, (list, tuple)) and affix and all(isinstance(one, str) for one in affix):
            affix = tuple(affix)  # ev gives a tuple's literal as a list
        if isinstance(affix, (str, tuple)):
            return receiver.startswith(affix) if func.attr == "startswith" else receiver.endswith(affix)
    return UNKNOWN


def _literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)  # type: ignore[arg-type]
    except (ValueError, SyntaxError, TypeError):
        return UNKNOWN


def _number(value: Any) -> bool:
    """Whether *value* is one arithmetic is read on: an int or a float, not a bool -- a flag added to a count is
    more likely a misread than the run's."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _arithmetic(node: Union[ast.BinOp, ast.UnaryOp], env: Env) -> Any:
    """A sum, difference, product, quotient or remainder (:data:`_ARITHMETIC`), or a sign (:data:`_SIGNS`), of
    numbers known: :data:`UNKNOWN` where an operand is unknown or not a number, or where Python raises (a zero
    divisor)."""
    compute: Optional[Callable[..., Any]]
    if isinstance(node, ast.BinOp):
        compute = _ARITHMETIC.get(type(node.op))
        operands = [node.left, node.right]
    else:
        compute = _SIGNS.get(type(node.op))
        operands = [node.operand]
    if compute is None:
        return UNKNOWN
    values = [ev(one, env) for one in operands]
    if not all(_number(one) for one in values):
        return UNKNOWN
    try:
        return compute(*values)
    except ArithmeticError:
        return UNKNOWN


def ev(node: ast.AST, env: Env) -> Any:
    """What *node* holds by what *env* knows, or :data:`UNKNOWN` -- as the reader reads it first, where it does
    (:meth:`Env.value`)."""
    own = env.value(node)
    if own is not NOT_READ:
        return own
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
        folded = _literal(node)
        return folded if folded is not UNKNOWN else _arithmetic(node, env)
    if isinstance(node, ast.BinOp):
        return _arithmetic(node, env)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        items = [ev(one, env) for one in node.elts]
        return UNKNOWN if any(one is UNKNOWN for one in items) else items
    if isinstance(node, ast.BoolOp):
        both = isinstance(node.op, ast.And)
        pending = False
        for one in node.values:
            value = ev(one, env)
            if value is UNKNOWN:
                pending = True
                continue
            if both and not value:
                return value
            if not both and value:
                return value
        return UNKNOWN if pending else both
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        value = ev(node.operand, env)
        return UNKNOWN if value is UNKNOWN else (not value)
    if isinstance(node, ast.Compare):
        # A chain is each pair in turn, as Python makes it: false where any pair is.
        left = ev(node.left, env)
        pending = False
        result: Any = True
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            compare = _COMPARE.get(type(op))
            right = ev(comparator, env)
            if compare is None or left is UNKNOWN or right is UNKNOWN:
                pending = True
            else:
                try:
                    result = compare(left, right)
                except TypeError:
                    pending = True
                else:
                    if not result:
                        return result
            left = right
        return UNKNOWN if pending else result
    if isinstance(node, ast.Call):
        return _call(node, env)
    if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
        return env.lookup(text_of(node))
    return UNKNOWN


def decidable(node: ast.AST, known: set[str], env: Env) -> bool:
    """Whether :func:`ev` gives *node* a value whatever the expressions spelled in *known* hold, with what *env*
    knows: the question a reader asks before the values are read -- a printed hole is known by its text first.

    The shapes are :func:`ev`'s own, so a test said decidable here is one the evaluator decides once the values
    come: every part of a ``BoolOp`` (its short circuit hangs on values not yet read), a comparison :func:`ev`
    makes, a chain's every part, a call the reader runs (:attr:`Env.call`) on decidable arguments, the arithmetic
    :func:`ev` computes on decidable operands.  It is a question of shapes: a value of a type the shape cannot take
    -- ``None > 0``, ``count * None`` -- still comes out unknown.
    """
    text = text_of(node)
    if text in known or env.knows(text):
        return True
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
        return _literal(node) is not UNKNOWN or (
            type(node.op) in _SIGNS and decidable(node.operand, known, env)
        )
    if isinstance(node, ast.BinOp):
        return type(node.op) in _ARITHMETIC and all(
            decidable(one, known, env) for one in (node.left, node.right)
        )
    if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.BoolOp)):
        return all(
            decidable(one, known, env)
            for one in (node.values if isinstance(node, ast.BoolOp) else node.elts)
        )
    if isinstance(node, ast.UnaryOp):
        return decidable(node.operand, known, env)
    if isinstance(node, ast.Compare):
        return all(type(op) in _COMPARE for op in node.ops) and all(
            decidable(one, known, env) for one in (node.left, *node.comparators)
        )
    if isinstance(node, ast.Call):
        return (
            env.call is not None
            and env.call(text_of(node.func)) is not None
            and all(decidable(one, known, env) for one in node.args)
            and all(
                one.arg is not None and decidable(one.value, known, env)
                for one in node.keywords
            )
        )
    return False


def evaluate(test: Union[str, ast.AST], env: Env) -> Any:
    """:func:`ev` of a test, given as source (a path condition's text, its annotation dropped) or as a node."""
    node = (
        ast.parse(strip_annotation(test), mode="eval").body
        if isinstance(test, str)
        else test
    )
    return ev(node, env)


# -- solving backwards ------------------------------------------------------- #


def atoms(node: ast.AST) -> list[ast.AST]:
    """The atoms of a test: what ``and``, ``or`` and ``not`` combine."""
    if isinstance(node, ast.BoolOp):
        return [one for value in node.values for one in atoms(value)]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return atoms(node.operand)
    return [node]


def truth(node: ast.AST, fixed: dict[str, bool], env: Env) -> Any:
    """Whether *node* holds, its atoms read from *fixed* (by their text) before *env*; :data:`UNKNOWN` where
    neither decides it."""
    text = text_of(node)
    if text in fixed:
        return fixed[text]
    if isinstance(node, ast.BoolOp):
        values = [truth(one, fixed, env) for one in node.values]
        stop = isinstance(node.op, ast.Or)
        if any(value is stop for value in values):
            return stop
        return UNKNOWN if any(value is UNKNOWN for value in values) else (not stop)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        value = truth(node.operand, fixed, env)
        return UNKNOWN if value is UNKNOWN else (not value)
    value = ev(node, env)
    if value is UNKNOWN:
        return UNKNOWN
    try:
        return bool(value)
    except TypeError:
        return UNKNOWN


@dataclass
class Solved:
    """What a test's known outcome says of its atoms (:func:`solve`)."""

    test: str
    outcome: bool
    #: atom -> its truth by what was known
    known: dict[str, bool]
    #: atom -> its truth in every assignment of the unknown atoms that gives the outcome
    settled: dict[str, bool]
    #: the unknown atoms the outcome leaves open
    open: list[str]
    #: expression -> (its value, why): the other side of a settled equality
    derived: dict[str, tuple[Any, str]]
    #: whether any assignment gives the outcome
    consistent: bool


@functools.lru_cache(maxsize=None)
def _parsed_test(test: str) -> tuple[ast.expr, tuple[tuple[str, ast.AST], ...]]:
    """*test* parsed, and its atoms by their text, first one first: read once per text, so that the nodes, and the
    texts :func:`text_of` keeps on them, serve every :func:`solve` of it.  Nothing here writes a node but its
    text."""
    tree = ast.parse(strip_annotation(test), mode="eval").body
    found: dict[str, ast.AST] = {}
    for atom in atoms(tree):
        found.setdefault(text_of(atom), atom)
    return tree, tuple(found.items())


@functools.lru_cache(maxsize=None)
def _fits(
    test: str, outcome: bool, known: tuple[tuple[str, bool], ...], unknown: tuple[str, ...]
) -> tuple[tuple[bool, ...], ...]:
    """The values of the *unknown* atoms, in their order, with which *test* comes out *outcome*, its other atoms
    *known*: :func:`solve`'s assignments, read once per test and truths of its atoms.  Every atom is fixed, so
    :func:`truth` reads no env (an empty one is handed)."""
    tree, _ = _parsed_test(test)
    return tuple(
        values
        for values in itertools.product((True, False), repeat=len(unknown))
        if truth(tree, {**dict(known), **dict(zip(unknown, values, strict=True))}, Env()) is outcome
    )


def solve(test: str, outcome: bool, env: Env) -> Solved:
    """What *test* coming out *outcome* says of its unknown atoms.  The test is parsed once per text
    (:func:`_parsed_test`): the walk solves the same test on every path through it."""
    _, parsed = _parsed_test(test)
    found: dict[str, ast.AST] = dict(parsed)
    known: dict[str, bool] = {}
    unknown: list[str] = []
    for text, atom in found.items():
        value = truth(atom, {}, env)
        if value is UNKNOWN:
            unknown.append(text)
        else:
            known[text] = value
    fits = [dict(zip(unknown, values, strict=True)) for values in _fits(test, outcome, tuple(known.items()), tuple(unknown))]
    settled = {
        one: fits[0][one]
        for one in unknown
        if fits and all(fit[one] == fits[0][one] for fit in fits)
    }
    derived: dict[str, tuple[Any, str]] = {}
    for text, held in settled.items():
        atom = found[text]
        if not (isinstance(atom, ast.Compare) and len(atom.ops) == 1):
            continue
        operator = atom.ops[0]
        if not (
            (isinstance(operator, ast.Eq) and held)
            or (isinstance(operator, ast.NotEq) and not held)
        ):
            continue
        left, right = atom.left, atom.comparators[0]
        left_value, right_value = ev(left, env), ev(right, env)
        if left_value is UNKNOWN and right_value is not UNKNOWN:
            derived[ast.unparse(left)] = (
                right_value,
                f"{text} is {held} and {ast.unparse(right)} = {right_value!r}",
            )
        elif right_value is UNKNOWN and left_value is not UNKNOWN:
            derived[ast.unparse(right)] = (
                left_value,
                f"{text} is {held} and {ast.unparse(left)} = {left_value!r}",
            )
    return Solved(
        test,
        outcome,
        known,
        settled,
        [one for one in unknown if one not in settled],
        derived,
        bool(fits),
    )


#: The standard functions :func:`run` runs, by the name a reader spells them
#: with.  ``json.loads`` is run as it parses, without a hook it is handed
#: (``object_hook=``): a text it cannot parse raises before a hook runs.
RUNS: dict[str, Callable[[Any], Any]] = {
    "json.loads": json.loads,
    "int": int,
    "float": float,
    "math.ceil": math.ceil,
    "math.floor": math.floor,
}


class Raised(NamedTuple):
    """What a run of a standard function raised: the exception's class name."""

    error: str


def run(name: str, value: Any) -> Any:
    """What the standard function *name* (:data:`RUNS`) makes of the known
    *value*: its value, or :class:`Raised` where it raises; :data:`UNKNOWN`
    for a function not there or an unknown value."""
    function = RUNS.get(name)
    if function is None or value is UNKNOWN:
        return UNKNOWN
    try:
        return function(value)
    except Exception as error:  # noqa: BLE001 -- whatever it raises, the value goes no further
        return Raised(type(error).__name__)
