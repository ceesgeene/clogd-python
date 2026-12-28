"""The Spans profile: a span block [name], [name{…}] or [{…}] tests the spans around a record,
innermost first; one matching span is enough."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from ._condition import Condition, Lookup
from ._diagnostics import DiagnosticCode as Code
from ._diagnostics import Diagnostics
from ._fields import FieldFilter, parse_filters
from ._glob import glob_matches, is_glob
from ._profiles import EXTENSIONS, ProfileSet
from ._record import MISSING, dig
from ._scanner import block_start, trim, unquote


class Spans(Protocol):
    """The spans around a record, innermost first (depth 0).

    Fields are looked up one at a time, so an adapter answers from where they already are.
    """

    def names(self) -> Sequence[str]:
        """The span names, innermost first; names may repeat."""
        ...

    def field(self, depth: int, path: str) -> object:
        """A field of the span at depth; MISSING when absent."""
        ...


@runtime_checkable
class HasSpans(Protocol):
    """What a Record implements to give its spans. Without it, span blocks never match."""

    def spans(self) -> Spans | None: ...


@dataclass(frozen=True)
class Span:
    """One span of a SpanList."""

    name: str
    fields: Mapping[str, object] = field(default_factory=dict)  #: nested mappings by dotted paths


class SpanList(tuple[Span, ...]):
    """Spans as values, innermost first, for adapters whose spans are not kept elsewhere and for tests."""

    __slots__ = ()

    def names(self) -> Sequence[str]:
        return [s.name for s in self]

    def field(self, depth: int, path: str) -> object:
        """A field of the span at depth: the whole key first, then a dotted path through nested mappings."""
        if not 0 <= depth < len(self):
            return MISSING
        return dig(self[depth].fields, path)


_SPAN_NAME = re.compile(r"[A-Za-z0-9_*?][A-Za-z0-9_.:/*?-]*")


@dataclass(frozen=True, slots=True)
class SpanFilter:
    name: str  # glob allowed; "*" = any span
    inner: tuple[FieldFilter, ...]

    def weight(self) -> int:
        """One, plus one per filter inside the block."""
        return 1 + len(self.inner)

    def matches(self, lookup: Lookup) -> bool:
        record = lookup.record
        if not isinstance(record, HasSpans):
            return False
        spans = record.spans()
        if spans is None:
            return False
        for depth, span in enumerate(spans.names()):
            if span != self.name and not (is_glob(self.name) and glob_matches(self.name, span)):
                continue
            if all(f.matches_value(spans.field(depth, f.field)) for f in self.inner):
                return True
        return False


def parse_span_block(text: str, variable: str, ps: ProfileSet, d: Diagnostics) -> Condition | None:
    """Reads [name], [name{…}] or [{…}] (any span). The name may be a glob or quoted."""
    block = "[" + text + "]"
    head = text
    inner: list[FieldFilter] | None = None
    start = block_start(text)
    if start >= 0 and text[start] == "{":
        head = text[:start]
        inner = parse_filters(text[start + 1 : -1], block, variable, ps, d)
        if inner is None:
            return None
    head = trim(head)
    if not head and inner is None:
        d.add(Code.INVALID_FIELD_BLOCK, variable, block, "Empty span block.")
        return None
    name = head or "*"
    quoted = name.startswith('"')
    if not quoted and any(c in name for c in '=~|[]{}"'):
        message = (
            "A span block holds a span name, then optional {field=value}; record fields follow the block: "
            "name[span]{field=value}."
        )
        if "|" in name:
            message = "One span per block; repeat the rule for alternatives."
        d.add(Code.INVALID_FIELD_BLOCK, variable, block, message)
        return None
    if not quoted and name != "*" and not _SPAN_NAME.fullmatch(name):
        d.add(Code.INVALID_FIELD_BLOCK, variable, block, "Not a span name.")
        return None
    if quoted:
        name = unquote(name)
    return SpanFilter(name, tuple(inner or ()))


EXTENSIONS.span = parse_span_block
