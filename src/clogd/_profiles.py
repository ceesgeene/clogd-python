"""Conformance profiles, error modes and the hooks the extended profiles fill in."""

from __future__ import annotations

import enum
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._condition import Condition
from ._diagnostics import Diagnostics
from ._regex import Dialect

if TYPE_CHECKING:
    from ._parser import Pattern


class Profile(enum.StrEnum):
    """One of the spec's conformance profiles."""

    CORE = "core"  #: levels, channels, globs, groups, sections, sinks, context
    FIELDS = "fields"  #: field blocks {…}, comparisons, vetoes with blocks
    PATTERNS = "patterns"  #: pattern items, directive patterns, /regex, include and exclude
    SPANS = "spans"  #: span blocks […]

    @property
    def implemented(self) -> bool:
        """Whether this build of the package has the profile."""
        if self is Profile.FIELDS:
            return EXTENSIONS.field_filters is not None
        if self is Profile.PATTERNS:
            return EXTENSIONS.template is not None
        if self is Profile.SPANS:
            return EXTENSIONS.span is not None
        return True


class OnError(enum.Enum):
    """What load() does with a configuration that has errors (E_ diagnostics)."""

    #: Refuse the configuration: load() raises ConfigError with every diagnostic. The default.
    THROW = "throw"
    #: Drop what is invalid, but build no sink that would lose a filter that keeps records out: a
    #: veto, a pattern item, the /regex suffix, an include or exclude variable.
    BLOCK = "block"
    #: Drop what is invalid and build every sink; diagnostics are the only trace.
    DROP = "drop"


@dataclass(frozen=True, slots=True)
class ProfileSet:
    """The profiles of one load: the implemented ones, narrowed to the requested ones."""

    fields: bool
    patterns: bool
    spans: bool
    regex: Dialect

    def has(self, profile: Profile) -> bool:
        if profile is Profile.FIELDS:
            return self.fields
        if profile is Profile.PATTERNS:
            return self.patterns
        if profile is Profile.SPANS:
            return self.spans
        return True


def select_profiles(requested: Sequence[Profile] | None, regex: Dialect) -> ProfileSet:
    def on(p: Profile) -> bool:
        return p.implemented and (requested is None or p in requested)

    return ProfileSet(
        fields=on(Profile.FIELDS),
        patterns=on(Profile.PATTERNS),
        spans=on(Profile.SPANS),
        regex=regex,
    )


FieldFilters = Callable[[str, str, str, ProfileSet, Diagnostics], "list[Condition] | None"]
SpanBlock = Callable[[str, str, ProfileSet, Diagnostics], "Condition | None"]
Template = Callable[[str, bool, str, ProfileSet, Diagnostics], "Condition | None"]
Patterns = Callable[[str, str, Diagnostics], "list[Pattern] | None"]


class _Extensions:
    """What the extended profiles add. Each profile's module sets its part; without it, the
    profile's syntax gives E_UNSUPPORTED."""

    __slots__ = ("field_filters", "patterns", "span", "template")

    def __init__(self) -> None:
        #: Parses the filters of one field block {…} (text, block, variable); None after a reported error.
        self.field_filters: FieldFilters | None = None
        #: Parses the text of one span block […]; None after a reported error.
        self.span: SpanBlock | None = None
        #: A condition on the record's template: it matches regex, or with negate it does not.
        #: None after E_INVALID_REGEX.
        self.template: Template | None = None
        #: Reads one or more "~P" or "!~P" (text, variable); None after a reported error.
        self.patterns: Patterns | None = None


EXTENSIONS = _Extensions()
