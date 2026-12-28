"""The parser turns directives into resolved rules, vetoes and includes.

A target is names[span]{fields}: a span block (Spans profile), then a field block (Fields profile),
both optional and ANDed. The parser reads the full grammar; syntax of a profile that is not enabled
is reported as E_UNSUPPORTED and dropped. When what is dropped keeps records out (a veto, a pattern
item, the /regex suffix), the directive is blocked: its sink must not be built, unless errors are
dropped.

A veto is a list of conditions (AND); a sink's vetoes are OR'd. Includes are "template does not
match P" conditions from "~P" items; the filter joins them, with the sink's include variables, into
one veto.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ._condition import ChannelMatch, ChannelName, Condition
from ._diagnostics import DiagnosticCode as Code
from ._diagnostics import Diagnostics
from ._levels import Level, Levels, ceiling
from ._names import name_key
from ._profiles import EXTENSIONS, OnError, Profile, ProfileSet
from ._rule import LevelRange
from ._scanner import (
    balanced,
    block_start,
    closing_quote,
    first,
    is_space,
    last,
    outside,
    split,
    strip_comments,
    trim,
    trim_right,
    unquote,
    without_quoted,
)


@dataclass(frozen=True)
class Directive:
    """One directive and the variable it came from."""

    variable: str
    directive: str


@dataclass(frozen=True, slots=True)
class Pattern:
    negate: bool
    regex: str


@dataclass(slots=True)
class Entry:
    target: str
    patterns: list[Pattern]
    levels: LevelRange | None


@dataclass(slots=True)
class Items:
    lead: LevelRange | None = None
    entries: list[Entry] = field(default_factory=list)
    vetoes: list[list[Condition]] = field(default_factory=list)
    includes: list[Condition] = field(default_factory=list)


@dataclass(slots=True)
class Member:
    entry: Entry
    variable: str


@dataclass(slots=True)
class Group:
    default_levels: LevelRange | None = None
    members: list[Member] = field(default_factory=list)
    vetoes: list[list[Condition]] = field(default_factory=list)
    includes: list[Condition] = field(default_factory=list)
    blocked: bool = False


@dataclass(slots=True)
class ResolvedRule:
    channel: str
    any_channel: bool
    literal: bool
    conditions: list[Condition]
    levels: LevelRange


@dataclass(slots=True)
class ParsedDirective:
    lead: LevelRange | None
    rules: list[ResolvedRule]
    vetoes: list[list[Condition]]
    includes: list[Condition]
    blocked: bool  #: the sink must not be built


class Parser:
    def __init__(
        self,
        groups: Callable[[str], list[Directive] | None],
        levels: Levels,
        diagnostics: Diagnostics,
        profiles: ProfileSet,
        on_error: OnError,
    ) -> None:
        self._groups = groups
        self._levels = levels
        self.d = diagnostics
        self.profiles = profiles
        self._on_error = on_error
        self._parsed_groups: dict[str, Group | None] = {}  # None: no such group
        #: Every group looked up, in order, with its directives.
        self.group_directives: list[tuple[str, list[Directive]]] = []
        # Set when something that keeps records out was dropped; read and reset by directive().
        self._blocked = False

    def directive(self, directive: str, variable: str) -> ParsedDirective:
        self._blocked = False
        it = self._items(directive, variable, in_group=False)
        rules: list[ResolvedRule] = []
        for e in it.entries:
            rules += self._resolve(
                e.target, e.patterns, e.levels, LevelRange(int(Level.TRACE)), variable, set(), it.vetoes, it.includes
            )
        return ParsedDirective(it.lead, rules, it.vetoes, it.includes, self._blocked)

    def _unsupported(self, profile: Profile, variable: str, text: str, blocks: bool) -> None:
        """Reports syntax of a missing profile; blocks when dropping it would let records through."""
        tail = "; the sink is not built" if blocks else ""
        self.d.add(
            Code.UNSUPPORTED,
            variable,
            text,
            f"Needs the {profile.value.capitalize()} profile, which this configuration does not implement{tail}.",
        )
        self._blocked = self._blocked or (blocks and self._on_error is not OnError.DROP)

    def _kept_out_dropped(self) -> None:
        """A filter that keeps records out was invalid and dropped: under BLOCK, the sink is not built."""
        self._blocked = self._blocked or self._on_error is OnError.BLOCK

    def _items(self, directive: str, variable: str, in_group: bool) -> Items:
        directive = strip_comments(directive)

        # Rust's "/regex" suffix: everything after the first top-level "/", taken literally.
        directive, suffix = split_suffix(directive)
        if suffix is not None and "#" in suffix:
            self.d.add(
                Code.INVALID_ITEM, variable, "/" + suffix, 'Use a quoted pattern for a regex with "#": ~"#\\d+".'
            )
            self._kept_out_dropped()
            suffix = None

        if not balanced(directive):
            self.d.add(Code.UNBALANCED, variable, directive, "Brackets or quotes do not balance.")

        it = Items()
        for position, item in enumerate(split(directive, ",")):
            if not item:
                continue

            # A line break in a name, or a top-level ":" before whitespace, means a missing "," or ";".
            # Other colons belong to a name: hyper::proto, app:db.
            if missing_separator(outside(item)):
                self.d.add(Code.MISSING_SEPARATOR, variable, item, 'Missing "," or ";".')
                continue

            # "#" is reserved outside quotes: it only starts a comment line.
            if "#" in without_quoted(item):
                self.d.add(
                    Code.INVALID_ITEM, variable, item, 'Quote a name or value with "#": "app#1", {color="#fff"}.'
                )
                if item.startswith("!") or is_pattern_item(item):
                    self._kept_out_dropped()
                continue

            # Pattern items, also allowed in groups: "~P" is an include, "!~P" a veto.
            if is_pattern_item(item):
                if not self.profiles.has(Profile.PATTERNS):
                    self._unsupported(Profile.PATTERNS, variable, item, True)
                elif not self._pattern_item(item, variable, it):
                    self._kept_out_dropped()
                continue

            if item.startswith("!"):
                vetoes = self._veto(item[1:], item, variable, in_group)
                if vetoes is None:
                    self._kept_out_dropped()
                else:
                    it.vetoes += vetoes
                continue

            eq = last(item, "=")

            # The lead: a single bare word in first position is always a level.
            if position == 0 and eq < 0 and not any(c in item for c in '|@[{!~"'):
                lead = self._level_range(item, item, variable, "The first word of a directive must be a level.")
                if lead is not None:
                    it.lead = lead
                continue

            target = item
            levels = None
            if eq >= 0:
                levels = self._level_range(item[eq + 1 :], item, variable, 'Unknown level after "=".')
                if levels is None:
                    continue
                target = trim(item[:eq])

            # Directive patterns: "T~P" or "T!~P" after the names and blocks.
            target, pattern_text = split_target(target)
            patterns: list[Pattern] = []
            if pattern_text is not None:
                if not self.profiles.has(Profile.PATTERNS):
                    self._unsupported(Profile.PATTERNS, variable, item, False)
                    continue
                assert EXTENSIONS.patterns is not None  # the Patterns profile sets it
                parsed = EXTENSIONS.patterns(pattern_text, variable, self.d)
                if parsed is None:
                    continue
                patterns = parsed

            if not target:
                self.d.add(Code.INVALID_ITEM, variable, item, "Empty target.")
                continue
            it.entries.append(Entry(target, patterns, levels))

        if suffix is not None:
            if not self.profiles.has(Profile.PATTERNS):
                self._unsupported(Profile.PATTERNS, variable, "/" + suffix, True)
            elif suffix == "":
                self.d.add(Code.INVALID_ITEM, variable, "/", 'Empty regex after "/".')
                self._kept_out_dropped()
            elif not self._add_pattern(False, suffix, variable, it):
                self._kept_out_dropped()
        return it

    def _level_range(self, text: str, item: str, variable: str, unknown: str) -> LevelRange | None:
        """Reads "info" as (9, none) and "info..warning" as (9, 17), the ceiling of warning's band."""
        parts = trim(text).split("..")
        if len(parts) == 1:
            lowest = self._levels.severity(parts[0])
            if lowest is None:
                self.d.add(Code.UNKNOWN_LEVEL, variable, item, unknown)
                return None
            return LevelRange(lowest)
        if len(parts) != 2 or not trim(parts[0]) or not trim(parts[1]):
            self.d.add(Code.INVALID_LEVEL_RANGE, variable, item, "A level range is min..max.")
            return None
        lowest, highest = self._levels.severity(parts[0]), self._levels.severity(parts[1])
        if lowest is None or highest is None:
            self.d.add(Code.UNKNOWN_LEVEL, variable, item, unknown)
            return None
        if lowest >= Level.OFF or highest >= Level.OFF or highest < lowest:
            self.d.add(
                Code.INVALID_LEVEL_RANGE,
                variable,
                item,
                'A level range is min..max with min at most max, and without "off".',
            )
            return None
        return LevelRange(lowest, ceiling(highest))

    def _veto(self, target: str, item: str, variable: str, in_group: bool) -> list[list[Condition]] | None:
        if in_group:
            self.d.add(
                Code.VETO_IN_GROUP,
                variable,
                item,
                "Group definitions cannot contain full vetoes; pattern items are allowed.",
            )
            return None
        if last(target, "=") >= 0:
            self.d.add(Code.INVALID_ITEM, variable, item, "A veto has no level.")
            return None
        if first(target, "~") >= 0:
            self.d.add(
                Code.INVALID_ITEM,
                variable,
                item,
                "A veto takes no directive pattern: !~P drops matching records from the whole sink.",
            )
            return None

        split_up = self._split_blocks(trim(target), variable, True)
        if split_up is None:
            return None
        names, blocks = split_up
        if not names and not blocks:
            self.d.add(
                Code.INVALID_ITEM,
                variable,
                item,
                'A veto is "!" followed by channels, a span block, a field block or a combination: '
                "!php, !app{uid=1}, ![span].",
            )
            return None
        if not names:
            return [blocks]

        # "!a|b" drops those channels; with blocks, only their records that match the blocks.
        channels = []
        for name in split(names, "|"):
            if not name:
                self.d.add(Code.EMPTY_NAME, variable, item, 'Empty name between "|".')
                return None
            if name.startswith("@"):
                self.d.add(Code.INVALID_ITEM, variable, item, "A veto names channels, not groups.")
                return None
            channel = self._channel_name(name, variable, item)
            if channel is None:
                return None
            channels.append(channel)
        return [[ChannelMatch(tuple(channels)), *blocks]]

    def _channel_name(self, name: str, variable: str, text: str) -> ChannelName | None:
        """Reads a channel name of a rule or veto; a quoted name must be quoted whole."""
        if '"' not in name:
            return ChannelName(name, False)
        if name[0] != '"' or closing_quote(name, 0) != len(name) - 1 or len(name) < 3:
            self.d.add(Code.INVALID_ITEM, variable, text, 'Quote a whole channel name: "app:db".')
            return None
        return ChannelName(unquote(name), True)

    def _resolve(
        self,
        target: str,
        patterns: list[Pattern],
        forced: LevelRange | None,
        fallback: LevelRange,
        variable: str,
        seen: set[str],
        vetoes: list[list[Condition]],
        includes: list[Condition],
    ) -> list[ResolvedRule]:
        split_up = self._split_blocks(target, variable, False)
        if split_up is None:
            return []
        names, conditions = split_up
        if not names and not conditions:
            self.d.add(Code.INVALID_ITEM, variable, target, "Empty target.")
            return []

        # T{f=v}~P adds a condition on the template.
        for pat in patterns:
            assert EXTENSIONS.template is not None  # patterns are only parsed with the Patterns profile
            c = EXTENSIONS.template(pat.regex, pat.negate, variable, self.profiles, self.d)
            if c is None:
                return []  # never widen a rule
            conditions.append(c)

        levels = fallback if forced is None else forced
        if not names:
            return [ResolvedRule("", True, False, conditions, levels)]

        out: list[ResolvedRule] = []
        for name in split(names, "|"):
            if not name:
                self.d.add(Code.EMPTY_NAME, variable, target, 'Empty name between "|".')
                continue
            if not name.startswith("@"):
                channel = self._channel_name(name, variable, target)
                if channel is not None:
                    out.append(ResolvedRule(channel.name, False, channel.literal, conditions, levels))
                continue

            group_name = name_key(name[1:])
            if group_name in seen:
                self.d.add(Code.RECURSIVE_GROUP, variable, name, "The group contains itself.")
                continue
            g = self._group(group_name)
            if g is None:
                self.d.add(Code.UNKNOWN_GROUP, variable, name, "No such group.")
                continue

            self._blocked = self._blocked or g.blocked
            # Pattern items in a group apply to the sink that references it.
            vetoes += g.vetoes
            includes += g.includes

            inner = seen | {group_name}
            group_fallback = fallback if g.default_levels is None else g.default_levels
            for m in g.members:
                member_forced = forced if forced is not None else m.entry.levels
                # The outer conditions combine with every member rule's conditions.
                for r in self._resolve(
                    m.entry.target, m.entry.patterns, member_forced, group_fallback, m.variable, inner, vetoes, includes
                ):
                    r.conditions = [*conditions, *r.conditions]
                    out.append(r)
        return out

    def _split_blocks(self, target: str, variable: str, in_veto: bool) -> tuple[str, list[Condition]] | None:
        """Reads `a|b[request{user=5}]{g, h=~"re"}` as "a|b" and the conditions of its blocks, ANDed.

        None after a reported error.
        """
        field_text = span_text = None
        start = block_start(target)
        if start >= 0 and target[start] == "{":
            field_text = target[start + 1 : -1]
            target = trim_right(target[:start])
            start = block_start(target)
        if start >= 0 and target[start] == "[":
            span_text = target[start + 1 : -1]
            target = trim_right(target[:start])
        if any(c in target for c in "[]{}"):
            self.d.add(
                Code.INVALID_FIELD_BLOCK,
                variable,
                target,
                "Blocks follow the name, once each: name[span]{field=value}.",
            )
            return None

        conditions: list[Condition] = []
        if span_text is not None:
            if not self.profiles.has(Profile.SPANS) or EXTENSIONS.span is None:
                self._unsupported(Profile.SPANS, variable, "[" + span_text + "]", in_veto)
                return None  # never widen a rule
            c = EXTENSIONS.span(span_text, variable, self.profiles, self.d)
            if c is None:
                return None
            conditions.append(c)
        if field_text is not None:
            if not self.profiles.has(Profile.FIELDS) or EXTENSIONS.field_filters is None:
                self._unsupported(Profile.FIELDS, variable, "{" + field_text + "}", in_veto)
                return None
            filters = EXTENSIONS.field_filters(field_text, "{" + field_text + "}", variable, self.profiles, self.d)
            if filters is None:
                return None
            conditions += filters
        return target, conditions

    def _pattern_item(self, item: str, variable: str, it: Items) -> bool:
        """Reads one pattern item: "!~P" becomes a veto on a matching template; "~P" joins the include
        veto as a not-matching condition. False when the item was invalid and dropped."""
        assert EXTENSIONS.patterns is not None  # only called with the Patterns profile
        patterns = EXTENSIONS.patterns(item, variable, self.d)
        if patterns is None:
            return False
        if len(patterns) != 1:
            self.d.add(Code.INVALID_ITEM, variable, item, "A pattern item holds one pattern.")
            return False
        return self._add_pattern(patterns[0].negate, patterns[0].regex, variable, it)

    def _add_pattern(self, negate: bool, regex: str, variable: str, it: Items) -> bool:
        # "!~P" vetoes records whose template matches; "~P" joins the include veto as "does not match".
        assert EXTENSIONS.template is not None  # only called with the Patterns profile
        c = EXTENSIONS.template(regex, not negate, variable, self.profiles, self.d)
        if c is None:
            return False
        if negate:
            it.vetoes.append([c])
        else:
            it.includes.append(c)
        return True

    def _group(self, name: str) -> Group | None:
        if name in self._parsed_groups:
            return self._parsed_groups[name]
        directives = self._groups(name)
        if directives is None:
            self._parsed_groups[name] = None
            return None
        self.group_directives.append((name, directives))

        g = Group()
        outer = self._blocked
        self._blocked = False
        for d in directives:
            it = self._items(d.directive, d.variable, in_group=True)
            if it.lead is not None:
                g.default_levels = it.lead
            g.members += [Member(e, d.variable) for e in it.entries]
            g.vetoes += it.vetoes
            g.includes += it.includes
        g.blocked = self._blocked
        self._blocked = outer
        self._parsed_groups[name] = g
        return g


def missing_separator(top: str) -> bool:
    if "\r" not in top and "\n" not in top and ":" not in top:
        return False
    return any(c in "\r\n" or (c == ":" and (i + 1 == len(top) or is_space(top[i + 1]))) for i, c in enumerate(top))


def is_pattern_item(item: str) -> bool:
    """Whether an item is a pattern item: "~P" or "!~P" at its start."""
    return item.startswith(("~", "!~"))


def split_suffix(directive: str) -> tuple[str, str | None]:
    """Splits Rust's /regex suffix off a directive: everything after the first top-level "/"."""
    slash = first(directive, "/")
    if slash < 0:
        return directive, None
    return directive[:slash], trim(directive[slash + 1 :])


def split_target(target: str) -> tuple[str, str | None]:
    """Splits directive patterns off a target: `a[s]{f=v}!~P` gives `a[s]{f=v}` and `!~P`."""
    tilde = first(target, "~")
    if tilde < 0:
        return target, None
    cut = tilde - 1 if tilde > 0 and target[tilde - 1] == "!" else tilde
    return trim(target[:cut]), target[cut:]
