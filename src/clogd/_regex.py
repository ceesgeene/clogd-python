"""Bare patterns, as field filters and patterns write them, compiled to Python's re.

Unanchored, tested with search(); flags only inline, such as (?i).
"""

from __future__ import annotations

import enum
import functools
import re
import sys
import unicodedata
import warnings

from ._diagnostics import DiagnosticCode, Diagnostics


class Dialect(enum.Enum):
    """Which regular expressions field filters and patterns accept. Set in code, never by a variable."""

    #: The RE2-compatible subset, what RE2 and PCRE read the same way, translated to re so it reads
    #: as in the other implementations. A pattern outside it is E_INVALID_REGEX. The default.
    PORTABLE = "portable"
    #: Python's re as is, with no subset check or translation: only a pattern re cannot compile is
    #: E_INVALID_REGEX. Config.lint() reports a pattern outside the subset as W_NONPORTABLE_REGEX.
    NATIVE = "native"


def compile_pattern(pattern: str, dialect: Dialect) -> re.Pattern[str] | str:
    """Compiles an unanchored pattern; the reason as a str when it fails.

    In PORTABLE a pattern outside the subset, or without an re equivalent, is refused.
    """
    source = pattern
    if dialect is Dialect.PORTABLE:
        why = portable_violation(pattern)
        if why is not None:
            return why
        try:
            source = translate(pattern)
        except _Untranslatable as e:
            return str(e)
    try:
        # In NATIVE, re warns about class syntax it may read differently later ([a&&b]); the pattern
        # is the deployment's, so the warning would only be noise at startup.
        with warnings.catch_warnings(action="ignore", category=FutureWarning):
            return re.compile(source)
    except (re.error, OverflowError, RecursionError):
        return "does not compile"


def load_pattern(pattern: str, dialect: Dialect, variable: str, d: Diagnostics) -> re.Pattern[str] | None:
    """compile_pattern for a configuration: E_INVALID_REGEX when it fails, and in NATIVE a lint-only
    W_NONPORTABLE_REGEX when the pattern is outside the subset."""
    compiled = compile_pattern(pattern, dialect)
    if isinstance(compiled, str):
        d.add(DiagnosticCode.INVALID_REGEX, variable, pattern, f"The pattern {compiled}.")
        return None
    if dialect is Dialect.NATIVE:
        why = portable_violation(pattern)
        if why is not None:
            d.add_lint(
                DiagnosticCode.NONPORTABLE_REGEX,
                variable,
                pattern,
                f"The pattern {why}; other implementations may refuse it or read it differently.",
            )
    return compiled


def portable_violation(p: str) -> str | None:
    """Why a pattern is outside the portable subset; None when it is inside.

    Besides what RE2 lacks (lookaround, backreferences, atomic groups, possessive quantifiers,
    recursion, conditionals), the subset leaves out syntax that engines accept with different
    meanings: the class operators &&, -- and ~~, and the \\< and \\> escapes. A scan of the text, not
    a parse: it does not check that the pattern compiles.
    """
    in_class = False
    i = 0
    while i < len(p):
        c = p[i]
        nxt = p[i + 1] if i + 1 < len(p) else ""
        if c == "\\":
            if not in_class and (nxt in "123456789kg" and nxt):
                return "uses a backreference, which the RE2 subset does not allow"
            if not in_class and nxt in ("<", ">"):
                return "uses \\< or \\>, which engines read differently (word boundary or a literal)"
            if nxt in ("p", "P", "x") and i + 2 < len(p) and p[i + 2] == "{":
                # \p{L}, \x{263A}: their closing brace does not end a quantifier.
                close = p.find("}", i + 3)
                i = len(p) if close < 0 else close + 1
                continue
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
            elif c in "&-~" and nxt == c:
                return f"uses {c}{c} in a class, which engines read differently (a set operator or literal characters)"
        elif c == "[":
            in_class = True
            if nxt == "^":
                i += 1
            if i + 1 < len(p) and p[i + 1] == "]":
                i += 1
        elif c == "(" and nxt == "?":
            rest = p[i + 2 : i + 4]
            if rest and (rest[0] in "=!>(|R&#+0123456789" or rest in ("<=", "<!", "P>")):
                return (
                    "uses lookaround, an atomic group, recursion, a conditional or a comment, "
                    "which the RE2 subset does not allow"
                )
            i += 1
        elif c in "*+?}" and nxt == "+":
            return "uses a possessive quantifier, which the RE2 subset does not allow"
        i += 1
    return None


class _Untranslatable(Exception):
    """A pattern of the subset that has no equivalent in re; the message is the reason."""


#: POSIX classes, which RE2 and PCRE accept inside […], as ranges.
_POSIX = {
    "alnum": "0-9A-Za-z",
    "alpha": "A-Za-z",
    "ascii": "\\x00-\\x7f",
    "blank": "\\t ",
    "cntrl": "\\x00-\\x1f\\x7f",
    "digit": "0-9",
    "graph": "!-~",
    "lower": "a-z",
    "print": " -~",
    "punct": "!-/:-@\\[-`{-~",
    "space": "\\t\\n\\x0b\\x0c\\r ",
    "upper": "A-Z",
    "word": "0-9A-Za-z_",
    "xdigit": "0-9A-Fa-f",
}

#: The ASCII meaning RE2 gives \d, \w and \s, as ranges.
_SHORTHAND = {"d": "0-9", "w": "0-9A-Za-z_", "s": "\\t\\n\\x0c\\r "}

_WORD = "[0-9A-Za-z_]"
_NOT_WORD = "[^0-9A-Za-z_]"
_INLINE_FLAGS = re.compile(r"\(\?([a-zA-Z]*)(?:-([a-zA-Z]*))?([:)])")
_QUANTIFIER = re.compile(r"\{\d+(?:,\d*)?\}")
_HEX = re.compile(r"\\x\{([0-9A-Fa-f]+)\}")
_POSIX_CLASS = re.compile(r"\[:(\^?)([a-z]+):\]")


def translate(pattern: str) -> str:
    """Writes a pattern of the RE2-compatible subset as an re pattern that reads the same.

    re reads some of the subset differently or not at all, so it is rewritten. Inline flags (?i),
    (?s) and (?m) become (?i:…) up to the end of their group, because re only takes global flags at
    the start. (?<name>…) becomes (?P<name>…), and \\z becomes \\Z. $ outside (?m) becomes \\Z, because
    re's $ also matches before a final newline. \\x{263A} becomes the character, and \\pL, \\p{Lu} and
    \\P{…} become classes of the Unicode general category, built from unicodedata. \\d, \\w, \\s and \\b
    get RE2's ASCII meaning, and [:alpha:] and the other POSIX classes inside […] become ranges. A
    literal {, } or [ that re would read differently is escaped.

    Raises _Untranslatable for what has no re equivalent: the (?U) flag, Unicode scripts, \\C, \\Q.
    """
    out: list[str] = []
    # Per open group: how many scoped flag groups a (?flags) opened in it, and whether (?m) is on.
    closers = [0]
    multiline = [False]
    i = 0
    n = len(pattern)
    while i < n:
        c = pattern[i]
        nxt = pattern[i + 1] if i + 1 < n else ""

        if c == "\\":
            piece, i = _escape(pattern, i, in_class=False)
            out.append(piece)
            continue

        if c == "[":
            piece, i = _class(pattern, i)
            out.append(piece)
            continue

        if c == "(":
            m = _INLINE_FLAGS.match(pattern, i) if nxt == "?" else None
            if m is not None:
                on, off, end = m.group(1), m.group(2) or "", m.group(3)
                bad = next((f for f in on + off if f not in "ims"), None)
                if bad is not None:
                    raise _Untranslatable(f"uses the (?{bad}) flag, which Python's re has no equivalent of")
                flags = f"(?{on}-{off}:" if off else f"(?{on}:"
                if not on and not off:
                    flags = "(?:"
                state = multiline[-1]
                if "m" in on:
                    state = True
                if "m" in off:
                    state = False
                if end == ")":  # (?flags): to the end of the enclosing group
                    out.append(flags)
                    closers[-1] += 1
                    multiline[-1] = state
                else:  # (?flags:…)
                    out.append(flags)
                    closers.append(0)
                    multiline.append(state)
                i = m.end()
                continue
            if nxt == "?" and pattern.startswith("<", i + 2):
                out.append("(?P<")  # (?<name>…); lookbehind is outside the subset
                i += 3
            else:
                out.append("(")
                i += 1
            closers.append(0)
            multiline.append(multiline[-1])
            continue

        if c == ")":
            out.append(")" * closers.pop())
            multiline.pop()
            if not closers:  # an unbalanced ")": re refuses it
                closers.append(0)
                multiline.append(False)
            out.append(")")
            i += 1
            continue

        if c == "{":
            m = _QUANTIFIER.match(pattern, i)
            if m is not None and out:
                out.append(m.group())
                i = m.end()
            else:
                out.append("\\{")  # a literal, as in RE2; re would read {,3} as a quantifier
                i += 1
            continue

        if c == "}":
            out.append("\\}")
        elif c == "$":
            out.append("$" if multiline[-1] else r"\Z")
        else:
            out.append(c)
        i += 1
    out.append(")" * closers.pop())
    return "".join(out)


def _escape(p: str, i: int, *, in_class: bool) -> tuple[str, int]:
    """Translates the escape at i; returns it and the index after it."""
    nxt = p[i + 1] if i + 1 < len(p) else ""
    if nxt == "":
        raise _Untranslatable("ends with a backslash")
    if nxt == "x" and p.startswith("{", i + 2):
        m = _HEX.match(p, i)
        if m is None or int(m.group(1), 16) > sys.maxunicode:
            raise _Untranslatable("uses \\x{ without a valid code point")
        return _char(int(m.group(1), 16)), m.end()
    if nxt in "pP":
        if p.startswith("{", i + 2):
            close = p.find("}", i + 3)
            if close < 0:
                raise _Untranslatable(f"uses \\{nxt}{{ without a closing brace")
            name, end = p[i + 3 : close], close + 1
        elif i + 2 < len(p) and p[i + 2].isalpha():
            name, end = p[i + 2], i + 3
        else:
            raise _Untranslatable(f"uses \\{nxt} without a property name")
        negated = nxt == "P"
        if name.startswith("^"):
            name, negated = name[1:], not negated
        ranges = _category(name)
        if in_class:
            if negated:
                raise _NegatedInClass(ranges)
            return ranges, end
        return f"[{'^' if negated else ''}{ranges}]", end
    if nxt in "dws":
        return (_SHORTHAND[nxt] if in_class else f"[{_SHORTHAND[nxt]}]"), i + 2
    if nxt in "DWS":
        if in_class:
            raise _NegatedInClass(_SHORTHAND[nxt.lower()])
        return f"[^{_SHORTHAND[nxt.lower()]}]", i + 2
    if in_class:
        if nxt in "afnrtv":
            return p[i : i + 2], i + 2
        if nxt.isalnum():
            raise _Untranslatable(f"uses \\{nxt}, which RE2 does not read the same way")
        return "\\" + nxt, i + 2
    if nxt == "b":
        return f"(?:(?<!{_WORD})(?={_WORD})|(?<={_WORD})(?!{_WORD}))", i + 2
    if nxt == "B":
        return f"(?:(?<={_WORD})(?={_WORD})|(?<!{_WORD})(?!{_WORD}))", i + 2
    if nxt == "z":
        return r"\Z", i + 2
    if nxt in "Aafnrtv":
        return p[i : i + 2], i + 2
    if nxt == "x":
        m = re.compile(r"\\x[0-9A-Fa-f]{2}").match(p, i)
        if m is None:
            raise _Untranslatable("uses \\x without two hexadecimal digits")
        return m.group(), m.end()
    if nxt == "0":
        m = re.compile(r"\\0[0-7]{0,2}").match(p, i)
        assert m is not None
        return _char(int(m.group()[1:], 8)), m.end()
    if nxt.isalnum():
        # \Q…\E, \C and letters RE2 does not know, such as \Z, \u or \N.
        raise _Untranslatable(f"uses \\{nxt}, which Python's re has no equivalent of or reads differently")
    return "\\" + nxt, i + 2


class _NegatedInClass(Exception):
    """A negated set, such as \\D or \\P{L}, inside a class; args[0] is the set it negates, as ranges."""


def _class(p: str, i: int) -> tuple[str, int]:
    """Translates the class that starts at i; returns it and the index after it.

    A class that holds negated sets, such as [\\Dx] or [^\\P{L}_], is written as an alternation or
    lookaheads, because re has no set operators.
    """
    i += 1
    negated = p.startswith("^", i)
    if negated:
        i += 1
    parts: list[str] = []
    excluded: list[str] = []  # sets the class holds the complement of
    first = True
    while True:
        if i >= len(p):
            raise _Untranslatable("has an unclosed [")
        c = p[i]
        if c == "]" and not first:
            i += 1
            break
        first = False
        if c == "\\":
            try:
                piece, i = _escape(p, i, in_class=True)
            except _NegatedInClass as e:
                excluded.append(e.args[0])
                i = _after_escape(p, i)
                continue
            parts.append(piece)
            continue
        m = _POSIX_CLASS.match(p, i)
        if m is not None:
            ranges = _POSIX.get(m.group(2))
            if ranges is None:
                raise _Untranslatable(f"uses the unknown class [:{m.group(2)}:]")
            if m.group(1):
                excluded.append(ranges)
            else:
                parts.append(ranges)
            i = m.end()
            continue
        parts.append("\\" + c if c in "[]|&~\\" else c)
        i += 1
    body = "".join(parts)
    if not excluded:
        if not body:
            raise _Untranslatable("has an empty class")
        return f"[{'^' if negated else ''}{body}]", i
    if not negated:
        options = ([f"[{body}]"] if body else []) + [f"[^{x}]" for x in excluded]
        return f"(?:{'|'.join(options)})", i
    lookaheads = "".join(f"(?=[{x}])" for x in excluded)
    rest = f"[^{body}]" if body else r"[\s\S]"
    return f"(?:{lookaheads}{rest})", i


def _after_escape(p: str, i: int) -> int:
    """The index after the negated-set escape at i: \\D, \\P{…} or \\PL."""
    if p[i + 1] in "pP":
        if p.startswith("{", i + 2):
            return p.find("}", i + 3) + 1
        return i + 3
    return i + 2


def _char(code: int) -> str:
    """One code point, escaped for a pattern or a class."""
    return f"\\U{code:08x}"


#: General categories RE2 names, with their one-letter groups. Cn (unassigned) is in none.
# fmt: off
_CATEGORIES = frozenset({
    "C", "Cc", "Cf", "Co", "Cs", "L", "Ll", "Lm", "Lo", "Lt", "Lu", "M", "Mc", "Me", "Mn", "N", "Nd", "Nl", "No",
    "P", "Pc", "Pd", "Pe", "Pf", "Pi", "Po", "Ps", "S", "Sc", "Sk", "Sm", "So", "Z", "Zl", "Zp", "Zs",
})
# fmt: on


@functools.cache
def _category(name: str) -> str:
    """The code points of a Unicode general category, or Any, as class ranges."""
    if name == "Any":
        return "\\U00000000-\\U0010ffff"
    if name not in _CATEGORIES:
        raise _Untranslatable(f"uses \\p{{{name}}}, a Unicode script or property that Python's re has no equivalent of")
    return _ranges(_all_categories().get(name, []))


@functools.cache
def _all_categories() -> dict[str, list[tuple[int, int]]]:
    """Every general category and one-letter group, as ranges, from one pass over the code points."""
    out: dict[str, list[tuple[int, int]]] = {}
    for code in range(sys.maxunicode + 1):
        cat = unicodedata.category(chr(code))
        if cat == "Cn":
            continue
        for key in (cat, cat[0]):
            ranges = out.setdefault(key, [])
            if ranges and ranges[-1][1] == code - 1:
                ranges[-1] = (ranges[-1][0], code)
            else:
                ranges.append((code, code))
    return out


def _ranges(ranges: list[tuple[int, int]]) -> str:
    return "".join(_char(a) if a == b else f"{_char(a)}-{_char(b)}" for a, b in ranges)
