"""The portable subset and its translation to re.

The translation is checked against RE2 itself when the google-re2 package is installed: every
pattern of the corpus must find the same match, at the same place, in every input.
"""

from __future__ import annotations

import re

import pytest

from clogd._regex import Dialect, compile_pattern, portable_violation, translate

VIOLATIONS = {
    "(a)\\1": True,
    "\\<a": True,
    "a\\>": True,
    "[a&&b]": True,
    "[a--b]": True,
    "[a~~b]": True,
    "(?=a)": True,
    "(?<!a)": True,
    "(?>a)": True,
    "a++": True,
    "a{2}+": True,
    "(?#c)": True,
    "^a+b?$": False,
    "\\d{2,3}": False,
    "(?i)abc": False,
    "[a-z]\\.": False,
    "\\p{L}+": False,
    "\\x{41}+": False,
    "(?P<x>a)": False,
}


@pytest.mark.parametrize(("pattern", "bad"), VIOLATIONS.items())
def test_portable_violations(pattern: str, bad: bool) -> None:
    assert (portable_violation(pattern) is not None) is bad


# Patterns of the subset that re reads differently or not at all, and ones it reads the same way.
CORPUS = [
    "^\\p{Lu}+$",
    "\\pL\\PL",
    "[\\p{Lu}\\d]+",
    "[^\\P{Ll}]",
    "\\x{263A}+",
    "[\\x{41}-\\x{5A}]+",
    "a$",
    "(?m)a$",
    "(?m:a$)b",
    "a\\z",
    "\\Aab",
    "a(?i)b(c)d",
    "(?i:x)Y",
    "(?s).",
    "(?i-s:a.)",
    "\\d+",
    "\\w+",
    "\\s",
    "\\D\\W\\S",
    "[\\d_]x",
    "[^\\D]",
    "[\\Da]",
    "\\bword\\b",
    "\\Bor\\B",
    "[[:alpha:]]+",
    "[[:^digit:]]",
    "a{,3}",
    "a{2}",
    "a{2,}b{1,3}",
    "x{",
    "a}",
    "(?P<n>a)(?<m>b)",
    "[]a]",
    "[^]a]",
    "[a|b]",
    "[\\]]",
    "\\.\\*\\-",
    "a\\.b",
    "(a|b)*?c",
    "\\0101",
    "\\x41\\t",
]

INPUTS = [
    "",
    "abc",
    "ABC",
    "Ab",
    "aB",
    "a\n",
    "a\nb",
    "ab\n",
    "☺☺",
    "AZ",
    "123 x_y",
    "٣٤",  # Arabic-Indic digits: not \d in RE2
    "é ü",  # letters, not \w in RE2
    "\u00a0",  # no-break space: not \s in RE2
    "word words sword",
    "for",
    "a{,3}",
    "aaa",
    "aabbb",
    "x{",
    "a}",
    "]a|",
    ".*-",
    "a.b",
    "abac",
    "A\t",
    "a\u000bb",
    "ÀÉ",
    "xXyY",
]


@pytest.mark.parametrize("pattern", CORPUS)
def test_the_translation_reads_as_re2(pattern: str) -> None:
    re2 = pytest.importorskip("re2")
    assert portable_violation(pattern) is None
    compiled = compile_pattern(pattern, Dialect.PORTABLE)
    assert isinstance(compiled, re.Pattern), compiled
    oracle = re2.compile(pattern)
    for text in INPUTS:
        want = oracle.search(text)
        got = compiled.search(text)
        assert (got and got.span()) == (want and want.span()), f"{pattern!r} on {text!r}: re {got}, RE2 {want}"


@pytest.mark.parametrize(
    ("pattern", "want"),
    [
        ("a(?i)b(c)d", "a(?i:b(c)d)"),
        ("(?m)^a$", "(?m:^a$)"),
        ("a$", "a\\Z"),
        ("[[:alpha:]]", "[A-Za-z]"),
        ("a{,3}", "a\\{,3\\}"),
        ("(?<n>a)", "(?P<n>a)"),
        ("\\x{263A}", "\\U0000263a"),
    ],
)
def test_translations(pattern: str, want: str) -> None:
    assert translate(pattern) == want


@pytest.mark.parametrize(
    ("pattern", "reason"),
    [
        ("(?U)a+", "(?U) flag"),
        ("\\p{Greek}", "script"),
        ("\\Qa.b\\E", "\\Q"),
        ("a\\Z", "\\Z"),
        ("\\u0041", "\\u"),
        ("[a", "unclosed"),
        ("a\\", "backslash"),
    ],
)
def test_what_re_has_no_equivalent_of_is_refused(pattern: str, reason: str) -> None:
    compiled = compile_pattern(pattern, Dialect.PORTABLE)
    assert isinstance(compiled, str)
    assert reason in compiled


def test_native_compiles_as_re_does() -> None:
    compiled = compile_pattern("a$", Dialect.NATIVE)
    assert isinstance(compiled, re.Pattern)
    assert compiled.search("a\n")  # re's $, not RE2's
    assert compile_pattern("(", Dialect.NATIVE) == "does not compile"
