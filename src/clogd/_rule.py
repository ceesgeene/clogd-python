"""Rules: a channel (or any), conditions that must all match, and a level range."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._condition import Condition, name_matches
from ._glob import is_glob

#: The ceiling of a range without one.
NO_CEILING = 1 << 30


@dataclass(frozen=True, slots=True)
class LevelRange:
    """A threshold (the lowest severity that passes) and a ceiling (the lowest severity above min..max)."""

    min: int
    below: int = NO_CEILING

    def passes(self, severity: int) -> bool:
        return self.min <= severity < self.below


@dataclass(slots=True)
class Rule:
    channel: str  # exact name or glob
    any_channel: bool  # no channel name: any channel
    literal: bool  # a quoted channel name: never a glob
    conditions: list[Condition]
    levels: LevelRange
    order: int = 0
    _specificity: tuple[int, ...] | None = field(default=None, repr=False)

    def matches_channel(self, channel: str, separator: str) -> bool:
        return self.any_channel or name_matches(self.channel, self.literal, channel, separator)

    def is_glob(self) -> bool:
        return not self.any_channel and not self.literal and is_glob(self.channel)

    def specificity(self) -> tuple[int, ...]:
        """Orders rules: conditions first, then any channel name over none, the longest literal prefix
        (a glob's characters before the first "*" or "?", or a whole name), the most literal
        characters, a name over a glob, more filters, later definition.

        For the channel a rule is chosen for, a matching name is the channel itself or one of its
        ancestors, so the exact match always has the longest prefix.
        """
        if self._specificity is None:
            prefix = literals = 0
            if self.any_channel:
                pass
            elif self.is_glob():
                prefix = len(self.channel.replace("?", "*").partition("*")[0])
                literals = len(self.channel.replace("*", "").replace("?", ""))
            else:
                prefix = literals = len(self.channel)
            self._specificity = (
                int(bool(self.conditions)),
                int(not self.any_channel),
                prefix,
                literals,
                int(not self.any_channel and not self.is_glob()),
                sum(c.weight() for c in self.conditions),
                self.order,
            )
        return self._specificity
