"""Loading a configuration: sources, context, sections, active sinks, options and filters."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ._condition import Condition
from ._diagnostics import ConfigError, Diagnostic, Diagnostics
from ._diagnostics import DiagnosticCode as Code
from ._export import REDACTED, EnvExport
from ._filter import Filter, compile_filter
from ._glob import glob_matches, is_glob
from ._levels import Levels
from ._names import env_name, name_key, valid_name
from ._parser import Directive, Parser
from ._profiles import OnError, Profile, ProfileSet, select_profiles
from ._regex import Dialect
from ._scanner import first, items, split, strip_comments, trim
from ._variables import PatternVariables

#: Reserved words that cannot be sink names: LOG_LEVEL would otherwise be both the base level and
#: the directive of a sink "level".
RESERVED_SINKS = frozenset({"sinks", "context", "level", "group", "include", "exclude", "clogd"})


@dataclass(frozen=True)
class Option:
    """An option a sink declares, read from LOG_<SINK>_<OPTION>.

    A secret option, such as a DSN or a token, never shows its value in a redacted export or in a
    Config's repr.
    """

    name: str
    secret: bool = False


@dataclass(frozen=True)
class Sink:
    """A sink the implementation provides, with the options it declares.

    A name with "*" or "?" is a family, such as "file_*": every active sink it matches gets its
    options, so the environment can add sinks of one kind.
    """

    name: str
    options: Sequence[Option] = ()


@dataclass(frozen=True, slots=True)
class _Section:
    keys: list[str]
    group: bool
    directive: str


class Config:
    """A loaded configuration: the active sinks and a compiled filter per sink."""

    def __init__(
        self,
        *,
        context: str | None,
        sinks: list[str],
        directives: dict[str, list[Directive]],
        filters: dict[str, Filter],
        options: dict[str, dict[str, str]],
        unread: list[str],
        diagnostics: list[Diagnostic],
        linted: list[Diagnostic],
        groups: list[tuple[str, list[Directive]]],
        export: EnvExport,
        secret_options: dict[str, set[str]],
        declarations: dict[str, int],
    ) -> None:
        self._context = context
        self._sinks = sinks
        self._directives = directives
        self._filters = filters
        self._options = options
        self._unread = unread
        self._diagnostics = diagnostics
        self._linted = linted
        self._groups = groups
        self._export = export
        self._secret_options = secret_options
        self._declarations = declarations

    def context(self) -> str | None:
        """The context; None when none is set."""
        return self._context

    def sinks(self) -> list[str]:
        """The active sinks, in order, including ones whose filter is_off()."""
        return list(self._sinks)

    def filter(self, sink: str) -> Filter | None:
        """The compiled filter of an active sink."""
        return self._filters.get(name_key(sink))

    def options(self, sink: str) -> dict[str, str]:
        """A sink's declared options that are set, by lowercase name."""
        return dict(self._options.get(name_key(sink), {}))

    def declaration(self, sink: str) -> int | None:
        """The index in sinks= of the entry an active sink came from: its own, else the first family
        that matches it. None for a sink that is not active, or when sinks= was None."""
        return self._declarations.get(name_key(sink))

    def effective(self, sink: str) -> list[Directive]:
        """A sink's directives, in order, each with the variable it came from.

        Each can be parsed on its own; a group reference stays a reference.
        """
        return list(self._directives.get(name_key(sink), []))

    def groups(self) -> list[str]:
        """The groups that active sinks reference, directly or through other groups."""
        return [name for name, _ in self._groups]

    def group(self, name: str) -> list[Directive]:
        """A group's directives, in order."""
        key = name_key(name)
        return next((list(d) for n, d in self._groups if n == key), [])

    def diagnostics(self) -> list[Diagnostic]:
        """Every diagnostic of the load, warnings included."""
        return list(self._diagnostics)

    def export_env(self) -> EnvExport:
        """The configuration written back out as variables. It holds secrets as given: do not log it."""
        return self._export

    def lint(self, ignore: Sequence[str] = ()) -> list[Diagnostic]:
        """An opt-in check, never part of diagnostics().

        What the profiles found while parsing (such as W_NONPORTABLE_REGEX), then variables under the
        prefix that nothing read, as W_UNKNOWN_VARIABLE. Globs in ignore skip names that belong to
        other tools.
        """
        out = list(self._linted)
        for name in self._unread:
            if not any(glob_matches(g.upper(), name) for g in ignore):
                out.append(Diagnostic(Code.UNKNOWN_VARIABLE, name, "", "Nothing reads this variable."))
        return out

    def __repr__(self) -> str:
        """The configuration with the values of secret options masked."""
        parts = [f"context={self._context!r}", f"sinks={self._sinks!r}"]
        for sink in self._sinks:
            for name, value in sorted(self._options.get(sink, {}).items()):
                shown = REDACTED if name in self._secret_options.get(sink, set()) else value
                parts.append(f"{sink}.{name}={shown!r}")
        return f"Config({', '.join(parts)})"


def load(
    env: Mapping[str, str] | None = None,
    *,
    prefix: str = "LOG_",
    defaults: Mapping[str, str] | None = None,
    sinks: Sequence[Sink] | None = None,
    context: str | None = None,
    separator: str = "",
    levels: Levels | None = None,
    profiles: Sequence[Profile] | None = None,
    regex: Dialect = Dialect.PORTABLE,
    on_error: OnError = OnError.THROW,
) -> Config:
    """Reads the configuration by looking names up; only pattern variables are found by prefix.

    env: the variables; None reads os.environ. To put values above the environment, such as from a
        command-line flag, merge them in: {**os.environ, "LOG_STDERR": "debug"}.
    prefix: of every variable. The compact variable is the prefix without its "_".
    defaults: the implementation defaults, names without prefix (LEVEL, SINKS, …), "" for the
        compact variable. The environment wins.
    sinks: the sinks the implementation provides; None is any sink, with no options. A sink's own
        entry wins, then the first family that matches it, in this order.
    context: as the integration knows it; None is none. LOG_CONTEXT wins.
    separator: of the channel hierarchy, such as "." or "::"; "" keeps channels flat. It may not
        contain whitespace, '"', '*' or '?'.
    levels: with the names the implementation declares; None has the canonical names only.
    profiles: narrows the extended profiles to these (Core is always on); None has every profile
        this build has. Fewer only to test E_UNSUPPORTED.
    regex: the dialect of field regexes and patterns.
    on_error: what errors do. With THROW, an E_ diagnostic raises ConfigError.

    Invalid arguments raise ValueError.
    """
    if any(c in separator for c in ' \t\n\r\x0b\x0c"*?'):
        raise ValueError("a channel separator may not contain whitespace, '\"', '*' or '?'")
    if profiles is not None and Profile.SPANS in profiles and Profile.FIELDS not in profiles:
        raise ValueError("the Spans profile needs the Fields profile")
    loader = _Loader(
        prefix=prefix.upper() or "LOG_",
        defaults=defaults or {},
        sinks=sinks,
        context=context,
        separator=separator,
        levels=levels or Levels(),
        profiles=select_profiles(profiles, regex),
        on_error=on_error,
    )
    return loader.load(os.environ if env is None else env)


@dataclass
class _Loader:
    prefix: str
    defaults: Mapping[str, str]
    sinks: Sequence[Sink] | None
    context: str | None
    separator: str
    levels: Levels
    profiles: ProfileSet
    on_error: OnError
    d: Diagnostics = field(default_factory=Diagnostics)
    vars: dict[str, str] = field(default_factory=dict)  # name without prefix, uppercase => winning value
    from_env: set[str] = field(default_factory=set)
    defaulted: set[str] = field(default_factory=set)  # names with prefix that have an implementation default
    read: set[str] = field(default_factory=set)

    @property
    def compact(self) -> str:
        return self.prefix.rstrip("_")

    def display(self, name: str) -> str:
        return self.compact if name == "" else self.prefix + name

    def get(self, name: str) -> str | None:
        """Looks a name up and records the read, so unread names can be listed for the lint."""
        self.read.add(name)
        return self.vars.get(name)

    def with_prefix(self, start: str) -> list[tuple[str, str]]:
        """The variables whose name starts with start, sorted by name."""
        out = sorted((n, v) for n, v in self.vars.items() if n.startswith(start))
        self.read.update(n for n, _ in out)
        return out

    def pattern_variables(self, start: str) -> PatternVariables:
        """Reads INCLUDE and EXCLUDE after start, by name and by prefix."""
        scope = PatternVariables()
        for kind, found in (("INCLUDE", scope.include), ("EXCLUDE", scope.exclude)):
            base = start + kind
            value = self.get(base)
            if value is not None:
                found.append((self.display(base), value))
            found += [(self.display(n), v) for n, v in self.with_prefix(base + "_")]
        return scope

    def load(self, env: Mapping[str, str]) -> Config:
        d = self.d

        # 1. Sources, per name: environment > defaults. Names without prefix, uppercase. An empty
        # value is unset, except for a pattern variable.
        def put(name: str, value: str, default: bool) -> None:
            name = name.upper()
            if value == "" and not _is_pattern_variable(name):
                return
            self.vars[name] = value
            if default:
                self.defaulted.add(self.display(name))

        for n in sorted(self.defaults):
            put(n, self.defaults[n], True)
        from_env: dict[str, str] = {}
        for raw, value in env.items():
            key = raw.upper()
            if key == self.compact:
                from_env[""] = value
            elif key.startswith(self.prefix):
                from_env[key[len(self.prefix) :]] = value
        for n, v in from_env.items():
            self.from_env.add(n)
            put(n, v, False)

        # 2. Context: LOG_CONTEXT > set by the integration > none. Never inferred here.
        context = self.get("CONTEXT")
        if context is None:
            context = self.context or ""
        if trim(context) == "":
            context = ""
        else:
            context = name_key(context)
            if not valid_name(context):
                d.add(
                    Code.INVALID_NAME,
                    self.display("CONTEXT"),
                    context,
                    'A context is ASCII: a letter, then letters, digits, "_" or "-".',
                )
                context = ""

        # 3. The compact variable: sections separated by ";".
        sections = self._sections(strip_comments(self.get("") or ""))
        named: list[str] = []
        section_groups: dict[str, list[Directive]] = {}
        for s in sections:
            for key in s.keys:
                if s.group:
                    section_groups.setdefault(key[1:], []).append(Directive(self.compact, s.directive))
                elif key != "*" and key not in named:
                    named.append(key)

        # 4. Active sinks: LOG_SINKS_<CONTEXT> (with a context) > LOG_SINKS > named in LOG > stderr.
        list_value = self.get("SINKS_" + env_name(context)) if context else None
        if list_value is None:
            list_value = self.get("SINKS")
        named_sinks: list[str] | None = None
        if list_value is not None:
            candidates = [name_key(s) for s in items(list_value, ",")]
        elif named:
            candidates = named_sinks = named
        else:
            candidates = ["stderr"]
        sinks: list[str] = []
        for sink in candidates:
            if sink in sinks:
                continue
            if not valid_name(sink):
                d.add(
                    Code.INVALID_NAME,
                    self.display("SINKS"),
                    sink,
                    'A sink name is ASCII: a letter, then letters, digits, "_" or "-".',
                )
            elif sink in RESERVED_SINKS or sink.startswith(("include_", "exclude_")):
                d.add(Code.RESERVED_SINK, self.display("SINKS"), sink, "A reserved word cannot be a sink name.")
            elif self.sinks is not None and self._declaration(sink) is None:
                d.add(
                    Code.UNKNOWN_SINK,
                    self.display("SINKS"),
                    sink,
                    "The implementation does not provide this sink.",
                )
            else:
                sinks.append(sink)

        # 5. Per active sink, by name: directive, declared options, pattern variables.
        sink_variables: dict[str, Directive] = {}
        options: dict[str, dict[str, str]] = {}
        secret_options: dict[str, set[str]] = {}
        secrets: set[str] = set()
        patterns: dict[str, PatternVariables] = {}
        declarations: dict[str, int] = {}
        for sink in sinks:
            declared_at = self._declaration(sink)
            declared: Sequence[Option] = ()
            if declared_at is not None and self.sinks is not None:
                declarations[sink] = declared_at
                declared = self.sinks[declared_at].options
            name = env_name(sink)
            directive = self.get(name)
            if directive is not None:
                sink_variables[sink] = Directive(self.display(name), directive)
            for option in declared:
                variable = name + "_" + option.name.upper()
                key = option.name.lower()
                option_value = self.get(variable)
                if option_value is not None:
                    options.setdefault(sink, {})[key] = option_value
                if option.secret:
                    secret_options.setdefault(sink, set()).add(key)
                    secrets.add(self.display(variable))
            patterns[sink] = self.pattern_variables(name + "_")
        global_patterns = self.pattern_variables("")

        # 6. LOG_LEVEL: one level name, the base directive of every sink.
        base: list[Directive] = []
        level = self.get("LEVEL")
        if level is not None:
            if self.levels.severity(level) is not None and not any(c in level for c in ',|@[{!=~/"'):
                base = [Directive(self.display("LEVEL"), trim(level))]
            else:
                d.add(Code.UNKNOWN_LEVEL, self.display("LEVEL"), level, "LOG_LEVEL takes one level name.")

        # 7. Groups, looked up when referenced: LOG_GROUP_<NAME> replaces "@name:" sections.
        def groups(group: str) -> list[Directive] | None:
            variable = "GROUP_" + env_name(group)
            value = self.get(variable)
            if value is not None:
                return [Directive(self.display(variable), value)]
            return section_groups.get(group)

        # 8. Directives and a compiled filter per active sink.
        parser = Parser(groups, self.levels, d, self.profiles, self.on_error)
        has_patterns = self.profiles.has(Profile.PATTERNS)
        # Include and exclude variables keep records out: unless errors are dropped, losing one
        # stops the sink.
        stops = self.on_error is not OnError.DROP

        def unsupported(scope: PatternVariables, what: str) -> bool:
            variables = scope.variables()
            tail = f"; {what} not built." if stops else "."
            for v in variables:
                d.add(
                    Code.UNSUPPORTED,
                    v,
                    "",
                    "Needs the Patterns profile, which this configuration does not implement" + tail,
                )
            return stops and bool(variables)

        # Without Patterns, a global include or exclude variable stops every sink.
        if not has_patterns and unsupported(global_patterns, "no sink is"):
            sinks = []
        before = len(d.items)
        global_vetoes: list[list[Condition]] = []
        if has_patterns:
            global_vetoes = global_patterns.vetoes(self.profiles, d)
        if stops and len(d.items) > before:
            sinks = []  # a global include or exclude variable is invalid

        directives: dict[str, list[Directive]] = {}
        filters: dict[str, Filter] = {}
        built: list[str] = []
        for sink in sinks:
            sink_directives = list(base)
            if sink in sink_variables:
                sink_directives.append(sink_variables[sink])
            else:
                for s in sections:
                    if not s.group and (sink in s.keys or "*" in s.keys):
                        sink_directives.append(Directive(self.compact, s.directive))
            scope = patterns[sink]
            if not has_patterns and unsupported(scope, "the sink is"):
                continue
            # Sink includes stay separate: the filter ORs them with the sink's "~P" items.
            vetoes = list(global_vetoes)
            includes: list[Condition] = []
            if has_patterns:
                before = len(d.items)
                vetoes += scope.exclude_vetoes(self.profiles, d)
                includes = scope.include_conditions(self.profiles, d)
                if stops and len(d.items) > before:
                    continue  # an include or exclude variable of this sink is invalid
            compiled = compile_filter(sink_directives, parser, vetoes, includes, self.separator)
            if compiled is None:
                continue  # blocked: it would lose a veto, pattern item or include
            directives[sink] = sink_directives
            filters[sink] = compiled
            built.append(sink)

        # Only names that came from the environment count for the lint.
        unread = sorted(self.display(n) for n in self.from_env if n not in self.read)

        # The variables that took effect: read and set, with their winning value. Empty pattern
        # variables stay (they disable a pattern); unset names are left out.
        effective = {self.display(n): v for n, v in self.vars.items() if n in self.read}

        if self.on_error is OnError.THROW and any(x.is_error for x in d.items):
            raise ConfigError(d.items)
        return Config(
            context=context or None,
            sinks=built,
            directives=directives,
            filters=filters,
            options=options,
            unread=unread,
            diagnostics=d.items,
            linted=d.lint,
            groups=parser.group_directives,
            secret_options=secret_options,
            declarations=declarations,
            export=EnvExport(
                self.prefix,
                tuple(built),
                directives,
                tuple(parser.group_directives),
                effective,
                frozenset(self.defaulted),
                None if named_sinks is None else tuple(named_sinks),
                frozenset(secrets),
            ),
        )

    def _sections(self, text: str) -> list[_Section]:
        sections = []
        for s in split(text, ";"):
            if not s:
                continue
            colon = first(s, ":")
            if colon < 0:
                self.d.add(Code.SECTION_NO_KEY, self.compact, s, 'A section starts with "keys:".')
                continue
            keys = []
            group_keys = 0
            for raw in split(s[:colon], "|"):
                if raw in ("*", ""):
                    key = raw
                elif raw.startswith("@"):
                    key = "@" + name_key(raw[1:])
                    group_keys += 1
                else:
                    key = name_key(raw)
                keys.append(key)
            if "" in keys:
                self.d.add(Code.SECTION_EMPTY_KEY, self.compact, s, "Empty key.")
                continue
            invalid = next((k for k in keys if k != "*" and not valid_name(k.removeprefix("@"))), None)
            if invalid is not None:
                self.d.add(
                    Code.INVALID_NAME,
                    self.compact,
                    invalid,
                    'Sink and group names are ASCII: a letter, then letters, digits, "_" or "-".',
                )
                continue
            if group_keys not in (0, len(keys)):
                self.d.add(Code.SECTION_MIXED_KEYS, self.compact, s, "A section names sinks or groups, not both.")
                continue
            sections.append(_Section(keys, group_keys != 0, s[colon + 1 :]))
        return sections

    def _declaration(self, sink: str) -> int | None:
        """The index in sinks of the sink's own entry, else of the first family (a name with "*" or
        "?") that matches it; None when there is none."""
        if self.sinks is None:
            return None
        for i, s in enumerate(self.sinks):
            if name_key(s.name) == sink:
                return i
        for i, s in enumerate(self.sinks):
            key = name_key(s.name)
            if is_glob(key) and glob_matches(key, sink):
                return i
        return None


def _is_pattern_variable(name: str) -> bool:
    parts = name.split("_")
    return "INCLUDE" in parts or "EXCLUDE" in parts
