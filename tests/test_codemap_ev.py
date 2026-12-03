"""A library test of known strings, run -- ``codemap.evaluate``'s ``re.search`` / ``re.match`` / ``re.fullmatch``
and ``str.startswith`` / ``str.endswith`` -- on the shape of panda_callback_msg_processor's dataset callback, which
reads only ``_dis`` and ``_sub`` names."""

from __future__ import annotations

import pytest

from bamboo.codemap import evaluate
from bamboo.codemap.evaluate import UNKNOWN, Env

CALLBACK = r"""(re.search(r'_dis\d+$', dsn) is None) and (re.search(r'_sub\d+$', dsn) is None)"""


def _env(**values: object) -> Env:
    env = Env()
    for name, value in values.items():
        env.put(name, value, "given")
    return env


@pytest.mark.parametrize(
    ("dsn", "dropped"),
    [("mc23.x_dis12345", False), ("mc23.x_sub0001", False), ("mc23.x_dis12345.lib", True), ("data.x", True)],
)
def test_a_handlers_name_test_is_decided_by_the_pattern(dsn: str, dropped: bool) -> None:
    """The callback returns before its print for a name neither pattern ends it with."""
    env = _env(dsn=dsn)
    assert evaluate.evaluate(CALLBACK, env) is dropped
    assert env.used[r"re.search('_dis\\d+$', dsn)"] == "called re.search"


def test_a_match_is_true_and_none_is_none() -> None:
    """What a test asks of a match is whether there is one: True, or None as re gives it."""
    assert evaluate.evaluate(r"re.match(r'^\d+$', v)", _env(v="123")) is True
    assert evaluate.evaluate(r"re.match(r'^\d+$', v)", _env(v="12a")) is None
    assert evaluate.evaluate("re.fullmatch('a+', v)", _env(v="aab")) is None
    assert evaluate.evaluate("re.fullmatch('a+', v)", _env(v="aaa")) is True


@pytest.mark.parametrize(
    "test",
    [
        "re.search('_dis', unread)",
        "re.search(pattern, 'x')",
        "re.search('_dis', dsn, re.I)",
        "re.search('_dis', string=dsn)",
        "re.search('_DIS', dsn, flags=re.I)",
        "re.search('(', 'x')",
        "dsn.startswith(prefix)",
        "n.startswith('a')",
        "dsn.startswith(n)",
    ],
)
def test_an_unknown_part_or_a_form_not_read_is_unknown(test: str) -> None:
    """No value, a flag, a keyword, a pattern that does not compile, a receiver or an affix not a string: not
    run."""
    assert evaluate.evaluate(test, _env(n=3, dsn="x_dis1")) is UNKNOWN


def test_a_prefix_and_a_suffix_are_decided_on_a_known_string() -> None:
    assert evaluate.evaluate("dest.startswith('/queue')", _env(dest="/queue/x")) is True
    assert evaluate.evaluate("dest.startswith('/queue')", _env(dest="/topic/x")) is False
    assert evaluate.evaluate("name.endswith(('.tgz', '.tar'))", _env(name="lib.tgz")) is True
    assert evaluate.evaluate("name.endswith(('.tgz', '.tar'))", _env(name="lib.zip")) is False
    assert evaluate.evaluate("not name.endswith('.log')", _env(name="a.log")) is False
