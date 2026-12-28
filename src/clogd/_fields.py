"""The Fields profile: one filter inside a field block {…}.

f, !f, f=a|b*, f=500..599, f!=a, f=~"re", f!~"re", f<n, each comparison optionally prefixed with "?"
(a missing field counts as a match).
"""

from __future__ import annotations

import dataclasses
import enum
import math
import re
from dataclasses import dataclass
from decimal import Decimal

from ._condition import Condition, Lookup
from ._diagnostics import DiagnosticCode as Code
from ._diagnostics import Diagnostics
from ._glob import glob_matches, is_glob
from ._profiles import EXTENSIONS, ProfileSet
from ._record import MISSING
from ._regex import Dialect, load_pattern
from ._scanner import is_space, split, trim, unquote


class _Op(enum.Enum):
    PRESENT = enum.auto()
    EQUALS = enum.auto()
    REGEX = enum.auto()
    LESS = enum.auto()
    LESS_OR_EQUAL = enum.auto()
    GREATER = enum.auto()
    GREATER_OR_EQUAL = enum.auto()


_COMPARISONS = {"<": _Op.LESS, "<=": _Op.LESS_OR_EQUAL, ">": _Op.GREATER, ">=": _Op.GREATER_OR_EQUAL}
_OPERATORS = ("=~", "!~", "!=", "<=", ">=", "=", "<", ">")


@dataclass(frozen=True, slots=True)
class _Value:
    text: str = ""
    is_range: bool = False
    min: float = 0.0
    max: float = 0.0


@dataclass(slots=True)
class FieldFilter:
    field: str
    op: _Op
    values: list[_Value] = dataclasses.field(default_factory=list)  # EQUALS
    regex: re.Pattern[str] | None = None  # REGEX
    limit: float = 0.0  # comparisons
    negate: bool = False
    optional: bool = False

    def weight(self) -> int:
        """One filter."""
        return 1

    def matches(self, lookup: Lookup) -> bool:
        return self.matches_value(lookup.record.field(self.field))

    def matches_value(self, raw: object) -> bool:
        """The test on one field value. A missing value, an empty one and one that is not a string,
        boolean or number count as missing."""
        value = field_text(raw)
        if not value:
            return self.negate if self.op is _Op.PRESENT else self.optional
        op = self.op
        if op is _Op.PRESENT:
            hit = True
        elif op in (_Op.LESS, _Op.LESS_OR_EQUAL, _Op.GREATER, _Op.GREATER_OR_EQUAL):
            n = numeric(value)
            if n is None:
                return False  # not a number: never matches
            if op is _Op.LESS:
                return n < self.limit
            if op is _Op.LESS_OR_EQUAL:
                return n <= self.limit
            if op is _Op.GREATER:
                return n > self.limit
            return n >= self.limit
        elif op is _Op.REGEX:
            assert self.regex is not None
            hit = self.regex.search(value) is not None
        else:
            hit = any(_equals(v, value) for v in self.values)
        return hit != self.negate


def _equals(v: _Value, value: str) -> bool:
    if v.is_range:
        n = numeric(value)
        return n is not None and v.min <= n <= v.max
    return v.text == value or (is_glob(v.text) and glob_matches(v.text, value))


def parse_field_block(text: str, block: str, variable: str, ps: ProfileSet, d: Diagnostics) -> list[Condition] | None:
    """Parses the filters of one field block; None after a reported error."""
    filters = parse_filters(text, block, variable, ps, d)
    return None if filters is None else list(filters)


def parse_filters(text: str, block: str, variable: str, ps: ProfileSet, d: Diagnostics) -> list[FieldFilter] | None:
    filters = []
    for part in split(text, ","):
        if not part:
            continue
        f = _parse_filter(part, variable, ps.regex, d)
        if f is None:
            return None
        filters.append(f)
    if not filters:
        d.add(Code.INVALID_FIELD_BLOCK, variable, block, "Empty field block.")
        return None
    return filters


def _parse_filter(text: str, variable: str, dialect: Dialect, d: Diagnostics) -> FieldFilter | None:
    parsed = _split_filter(text)
    if parsed is None:
        d.add(Code.INVALID_FIELD_FILTER, variable, text, "Malformed field filter.")
        return None
    prefix, name, op, value = parsed
    value = trim(value)

    if op == "":
        if prefix == "?":
            d.add(Code.INVALID_FIELD_FILTER, variable, text, '"?" needs a comparison.')
            return None
        return FieldFilter(name, _Op.PRESENT, negate=prefix == "!")
    if prefix == "!":
        d.add(Code.INVALID_FIELD_FILTER, variable, text, 'Use != or !~ instead of a leading "!".')
        return None
    optional = prefix == "?"
    if op in ("=~", "!~"):
        regex = load_pattern(unquote(value), dialect, variable, d)
        if regex is None:
            return None
        return FieldFilter(name, _Op.REGEX, regex=regex, negate=op == "!~", optional=optional)
    if op in _COMPARISONS:
        limit = plain_number(value)
        if limit is None:
            d.add(Code.INVALID_FIELD_FILTER, variable, text, "Compare with a number, such as 500 or 0.25.")
            return None
        return FieldFilter(name, _COMPARISONS[op], limit=limit, optional=optional)

    values = []
    for part in split(value, "|"):
        # A bare "min..max" of two numbers is a numeric range, both ends included; quoted, it is text.
        a, dots, b = part.partition("..")
        if dots:
            lowest, highest = plain_number(a), plain_number(b)
            if lowest is not None and highest is not None:
                if lowest > highest:
                    d.add(Code.INVALID_FIELD_FILTER, variable, text, "A range is min..max with min at most max.")
                    return None
                values.append(_Value(is_range=True, min=lowest, max=highest))
                continue
        values.append(_Value(text=unquote(part)))
    return FieldFilter(name, _Op.EQUALS, values=values, negate=op == "!=", optional=optional)


_PLAIN_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
#: A number written as text, as PHP's is_numeric accepts it: surrounding whitespace, a sign, digits
#: with an optional fraction, an optional exponent.
_NUMERIC = re.compile(r"[ \t\n\r\x0b\x0c]*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[ \t\n\r\x0b\x0c]*")


def plain_number(s: str) -> float | None:
    """Reads -?\\d+(\\.\\d+)?: the numbers a directive can hold."""
    return float(s) if _PLAIN_NUMBER.fullmatch(s) else None


def numeric(s: str) -> float | None:
    """The number a field value holds; None when it holds none."""
    return float(s.strip(" \t\n\r\x0b\x0c")) if _NUMERIC.fullmatch(s) else None


def _split_filter(text: str) -> tuple[str, str, str, str] | None:
    """Reads ^\\s*([!?]?)\\s*([^=!~?<>\\s][^=!~<>]*?)\\s*(?:(=~|!~|!=|<=|>=|=|<|>)(.*))?$ as the
    prefix, the field, the operator ("" = none) and the value."""
    s = _trim_space_left(text)
    prefix = ""
    if s and s[0] in "!?":
        prefix, s = s[0], _trim_space_left(s[1:])
    if not s or s[0] in "=!~?<>" or is_space(s[0]):
        return None
    end = next((i for i, c in enumerate(s) if c in "=!~<>"), len(s))
    name = s[:end].rstrip(" \t\n\r\x0b\x0c")
    rest = s[end:]
    if not rest:
        return prefix, name, "", ""
    for op in _OPERATORS:
        if rest.startswith(op):
            return prefix, name, op, rest[len(op) :]
    return None


def _trim_space_left(s: str) -> str:
    return s.lstrip(" \t\n\r\x0b\x0c")


def field_text(value: object) -> str:
    """A field value as the text that values, globs and regexes match; "" when it has none.

    Numbers as digits (2.0 as "2"), booleans as true and false. Other values have no text.
    """
    if value is MISSING or value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "+Inf" if value > 0 else "-Inf"
        return _plain_decimal(Decimal(repr(value)))
    if isinstance(value, Decimal):
        return _plain_decimal(value) if value.is_finite() else str(value)
    return ""


def _plain_decimal(d: Decimal) -> str:
    """Positional notation without trailing zeros: 2.0 as "2", 1e-07 as "0.0000001"."""
    text = format(d.normalize(), "f")
    return "0" if text == "-0" else text


EXTENSIONS.field_filters = parse_field_block
