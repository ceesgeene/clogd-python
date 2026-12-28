"""One sink's compiled filter."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._condition import ChannelMatch, Condition, Lookup, all_match
from ._levels import Level
from ._parser import Directive, Parser
from ._record import Record
from ._rule import LevelRange, Rule

_OFF = LevelRange(int(Level.OFF))


@dataclass(slots=True)
class _ForChannel:
    """What a channel needs: the range of its static rule (or the default), and the rules with
    conditions that match its name, most specific first."""

    levels: LevelRange
    conditional: list[Rule] = field(default_factory=list)


class Filter:
    """One sink's compiled filter.

    Safe to share between threads: the per-channel cache is a dict, filled once per new channel with
    single-key operations, which are atomic.
    """

    __slots__ = ("_cache", "_channel_vetoes", "_default", "_needs_record", "_rules", "_separator", "_vetoes")

    def __init__(self, default: LevelRange, rules: list[Rule], vetoes: list[list[Condition]], separator: str) -> None:
        self._default = default
        self._rules = sorted(rules, key=Rule.specificity, reverse=True)  # most specific first
        #: The vetoes that test the channel alone, resolved in the cache.
        self._channel_vetoes: list[ChannelMatch] = []
        #: Every other veto: each a list of conditions (AND); the list is OR'd.
        self._vetoes: list[list[Condition]] = []
        for v in vetoes:
            if len(v) == 1 and isinstance(v[0], ChannelMatch):
                self._channel_vetoes.append(v[0])
            else:
                self._vetoes.append(v)
        self._separator = separator
        self._cache: dict[str, _ForChannel] = {}
        #: Whether a rule or veto reads more than the level and the channel; decided once.
        self._needs_record = bool(self._vetoes) or any(r.conditions for r in self._rules)

    def allows(self, record: Record) -> bool:
        """The full decision on a record: rules, then vetoes. Call it after the adapter's processors have run."""
        # A severity outside 1-24 counts as the nearest end of the scale, so "off" drops it. Inline
        # comparisons, not helper calls: in CPython each call costs more than the check.
        severity = record.level()
        if severity < 1:
            severity = 1
        elif severity > 24:
            severity = 24
        name = record.channel()
        channel = self._cache.get(name) or self._for_channel(name)
        levels = channel.levels

        # Fast path: nothing for this channel reads the record, so the level decides alone.
        if not channel.conditional:
            if not levels.min <= severity < levels.below:
                return False
            if not self._vetoes:
                return True

        lookup = Lookup(record, self._separator)
        for rule in channel.conditional:
            if all_match(rule.conditions, lookup):
                levels = rule.levels
                break
        if not levels.min <= severity < levels.below:
            return False
        for v in self._vetoes:  # noqa: SIM110 -- a loop, not any() with a generator: the hot path
            if all_match(v, lookup):
                return False
        return True

    def may_allow(self, severity: int, channel: str) -> bool:
        """A cheap upper bound with only the severity and the channel: False when no record of them can
        pass. Channel vetoes included."""
        if severity < 1:  # clamped as in allows()
            severity = 1
        elif severity > 24:
            severity = 24
        c = self._cache.get(channel) or self._for_channel(channel)
        levels = c.levels
        if levels.min <= severity < levels.below:
            return True
        for r in c.conditional:  # noqa: SIM110 -- a loop, not any() with a generator: the hot path
            if r.levels.min <= severity < r.levels.below:
                return True
        return False

    def needs_record(self) -> bool:
        """False when levels and channel vetoes decide alone: may_allow() is then the whole decision,
        and an adapter can skip building a record for it."""
        return self._needs_record

    def is_off(self) -> bool:
        """Whether the filter passes nothing: then do not build the sink."""
        return self._default.min >= Level.OFF and all(r.levels.min >= Level.OFF for r in self._rules)

    def floor(self) -> int:
        """The lowest severity any rule can pass; adapters use it as a cheap global threshold."""
        return min([self._default.min, *(r.levels.min for r in self._rules)])

    def _for_channel(self, channel: str) -> _ForChannel:
        c = self._cache.get(channel)
        if c is None:
            c = self._cache.setdefault(channel, self._resolve_channel(channel))
        return c

    def _resolve_channel(self, channel: str) -> _ForChannel:
        if any(v.matches_channel(channel, self._separator) for v in self._channel_vetoes):
            return _ForChannel(_OFF)
        # Rules with conditions sort before all static rules, so the first static match is the most
        # specific.
        c = _ForChannel(self._default)
        for r in self._rules:
            if not r.matches_channel(channel, self._separator):
                continue
            if r.conditions:
                c.conditional.append(r)
                continue
            c.levels = r.levels
            break
        return c


def compile_filter(
    directives: list[Directive],
    parser: Parser,
    vetoes: list[list[Condition]],
    includes: list[Condition],
    separator: str,
) -> Filter | None:
    """Builds a sink's filter from its directives; None when a directive is blocked: the sink must
    not be built."""
    blocked = False
    default = LevelRange(int(Level.WARNING))
    rules: list[Rule] = []
    vetoes, includes = list(vetoes), list(includes)
    for d in directives:
        parsed = parser.directive(d.directive, d.variable)
        blocked = blocked or parsed.blocked
        if parsed.lead is not None:
            default = parsed.lead  # the last default wins
        for r in parsed.rules:
            rules.append(Rule(r.channel, r.any_channel, r.literal, r.conditions, r.levels, len(rules)))
        vetoes += parsed.vetoes
        includes += parsed.includes

    # "~P" items and the sink's include variables are OR'd: drop records that match none.
    if includes:
        vetoes.append(includes)
    if blocked:
        return None
    return Filter(default, rules, vetoes, separator)
