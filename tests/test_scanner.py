from __future__ import annotations

import pytest

from clogd._glob import glob_matches, is_glob
from clogd._scanner import (
    balanced,
    block_start,
    closing_quote,
    first,
    is_space,
    items,
    last,
    outside,
    split,
    strip_comments,
    trim,
    trim_left,
    trim_right,
    unquote,
    without_quoted,
)


def test_split_outside_brackets_and_quotes() -> None:
    assert split('a, b{x=1,2}, "c,d", e[s{f=1,2}]', ",") == ["a", "b{x=1,2}", '"c,d"', "e[s{f=1,2}]"]
    assert split("a,,b", ",") == ["a", "", "b"]  # empty parts stay
    assert items(" a , , b ", ",") == ["a", "b"]


def test_top_level_characters() -> None:
    assert first("a{x=1}=b", "=") == 6
    assert last("a=b=c", "=") == 3
    assert first('"a=b"', "=") == -1
    assert outside('a"x"{y}b') == "ab"


@pytest.mark.parametrize(("s", "want"), [("a[s]{f=1}", 4), ("a[s]", 1), ("a[s}", -1), ("a", -1)])
def test_block_start(s: str, want: int) -> None:
    assert block_start(s) == want


@pytest.mark.parametrize(("s", "want"), [('a[{"]"}]', True), ("a[{]}", False), ('a"', False)])
def test_balanced(s: str, want: bool) -> None:
    assert balanced(s) is want


def test_quotes_and_comments() -> None:
    assert unquote(' "a\\"b\\\\c\\d" ') == 'a"b\\c\\d'
    assert unquote("plain") == "plain"
    assert closing_quote('"a\\"b"c', 0) == 5
    assert strip_comments("a,\n  # note\nb") == "a,\nb"
    assert strip_comments("a,\r\n# note\rb") == "a,\nb"
    assert without_quoted('a"#b"c') == "ac"
    assert without_quoted('a"#b') == 'a"#b'  # unclosed


def test_trim_and_space() -> None:
    assert trim(" \t a b\x00\n") == "a b"
    assert trim_left(" a ") == "a "
    assert trim_right(" a \x0b") == " a"
    assert all(is_space(c) for c in " \t\n\x0b\x0c\r")
    assert not is_space("\x00")
    assert not is_space("a")


@pytest.mark.parametrize(
    ("glob", "value", "want"),
    [
        ("my_*", "my_module", True),
        ("*", "", True),
        ("a?c", "abc", True),
        ("a?c", "aéc", True),
        ("a?c", "abbc", False),
        ("*.payment", "orders.payment", True),
        ("App*", "app", False),
        ("a*b*c", "axxbyyc", True),
        ("a*b*c", "axxbyy", False),
        ("exact", "exact", True),
    ],
)
def test_globs(glob: str, value: str, want: bool) -> None:
    assert glob_matches(glob, value) is want


def test_is_glob() -> None:
    assert is_glob("a*")
    assert is_glob("a?")
    assert not is_glob("a.b")
