"""Conditions: what rules and vetoes test on a record.

The core builds channel conditions; the extended profiles build field, span and template conditions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ._glob import glob_matches, is_glob
from ._record import Record


@dataclass(slots=True)
class Lookup:
    """One record as the conditions see it."""

    record: Record
    separator: str


class Condition(Protocol):
    def weight(self) -> int:
        """Weight in rule selection: more weight is more specific."""
        ...

    def matches(self, lookup: Lookup) -> bool: ...


def all_match(conditions: list[Condition], lookup: Lookup) -> bool:
    for c in conditions:  # noqa: SIM110 -- a loop, not all() with a generator: the hot path
        if not c.matches(lookup):
            return False
    return True


def name_matches(name: str, literal: bool, channel: str, separator: str) -> bool:
    """Tests a channel name of a rule or veto against a record's channel.

    A glob, or a name that matches itself and, with a hierarchy separator, its descendants. A quoted
    (literal) name is never a glob.
    """
    if not literal and is_glob(name):
        return glob_matches(name, channel)
    if name == channel:
        return True
    # A descendant is the name, the separator and at least one more character.
    return (
        separator != ""
        and len(channel) > len(name) + len(separator)
        and channel.startswith(name)
        and channel.startswith(separator, len(name))
    )


@dataclass(frozen=True, slots=True)
class ChannelName:
    name: str
    literal: bool


@dataclass(frozen=True, slots=True)
class ChannelMatch:
    """The channel test of a channel veto "!name": one or more names, globs or quoted literal names.

    A veto that holds nothing else is decided by the channel alone.
    """

    names: tuple[ChannelName, ...]

    def weight(self) -> int:
        return 1

    def matches(self, lookup: Lookup) -> bool:
        return self.matches_channel(lookup.record.channel(), lookup.separator)

    def matches_channel(self, channel: str, separator: str) -> bool:
        return any(name_matches(n.name, n.literal, channel, separator) for n in self.names)
