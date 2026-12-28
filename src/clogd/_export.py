"""The configuration written back out as variables."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from ._names import env_name, name_key
from ._parser import Directive, split_suffix
from ._scanner import items, last, split, strip_comments

#: What a secret value is replaced with.
REDACTED = "[redacted]"


@dataclass(frozen=True, repr=False)
class EnvExport:
    """The configuration written back out as variables, from Config.export_env().

    Every form holds the variables' values as given, secrets included: do not log them. redacted()
    gives the same forms with the values of secret options masked, for showing a configuration to
    people.
    """

    _prefix: str
    _sinks: tuple[str, ...]
    _directives: dict[str, list[Directive]]
    _groups: tuple[tuple[str, list[Directive]], ...]
    _effective: dict[str, str]  # variables that took effect, with prefix
    _defaulted: frozenset[str]  # names, with prefix, that have an implementation default
    _named_sinks: tuple[str, ...] | None  # sinks named by LOG sections, when they set the list
    _secrets: frozenset[str]  # names, with prefix, of secret options

    def redacted(self) -> EnvExport:
        """The same export with the values of secret options masked.

        It does not load back to the same configuration: use it for display only.
        """
        effective = {k: REDACTED if k in self._secrets else v for k, v in self._effective.items()}
        return dataclasses.replace(self, _effective=effective)

    def __repr__(self) -> str:
        return f"EnvExport({self.redacted()._effective!r})"

    def effective(self) -> dict[str, str]:
        """The variables that took effect, with prefix: loaded again with the same settings, they build
        the same configuration."""
        return dict(self._effective)

    def expanded(self) -> dict[str, str]:
        """One variable per thing: LOG_<SINK> per active sink and LOG_GROUP_<NAME> per referenced group,
        each the last lead followed by every item in order; no LOG and no LOG_LEVEL.

        Options, patterns and context stay as they are.
        """
        env = self.effective()
        env.pop(self._compact_name(), None)
        env.pop(self._prefix + "LEVEL", None)
        if self._named_sinks is not None:
            env[self._prefix + "SINKS"] = ",".join(self._named_sinks)  # LOG sections named them
        for sink in self._sinks:
            directive = merge(self._directives.get(sink, []))
            if directive:
                env[self._prefix + env_name(sink)] = directive
        for name, directives in self._groups:
            env[self._prefix + "GROUP_" + env_name(name)] = merge(directives)
        return env

    def compact(self) -> dict[str, str]:
        """expanded() with sink and group directives folded into LOG sections, except where a default
        exists for that variable: the default would replace the section again on loading."""
        env = self.expanded()
        sections, folded = [], []
        for sink in self._sinks:
            name = self._prefix + env_name(sink)
            if name in env and name not in self._defaulted:
                sections.append(f"{sink}: {env.pop(name)}")
                folded.append(sink)
        for group, _ in self._groups:
            name = self._prefix + "GROUP_" + env_name(group)
            if name in env and name not in self._defaulted:
                sections.append(f"@{group}: {env.pop(name)}")

        # LOG_SINKS can go when the sections name exactly the active sinks and nothing else sets the list.
        list_name = self._prefix + "SINKS"
        by_context = any(n.startswith(list_name + "_") for n in env)
        if list_name in env:
            listed = [name_key(s) for s in items(env[list_name], ",")]
            sinks = list(self._sinks)
            if list_name not in self._defaulted and not by_context and folded == sinks and listed == sinks:
                del env[list_name]
        if sections:
            env[self._compact_name()] = "; ".join(sections)
        return env

    def _compact_name(self) -> str:
        return self._prefix.rstrip("_")


def merge(directives: list[Directive]) -> str:
    """Joins directives into one: the last lead, then every item in order.

    A /regex suffix becomes a ~"regex" item, because the suffix may only end a directive.
    """
    lead = ""
    out: list[str] = []
    for d in directives:
        text, suffix = split_suffix(strip_comments(d.directive))
        for position, item in enumerate(split(text, ",")):
            if not item:
                continue
            if position == 0 and last(item, "=") < 0 and not any(c in item for c in '|@[{!~"'):
                lead = item  # only the last lead counts
            else:
                out.append(item)
        if not suffix:
            pass
        elif "#" in suffix:
            out.append("~" + suffix)  # invalid as a suffix, so kept unquoted: it stays invalid
        else:
            # escaped, so the quoted pattern reads back the same
            out.append('~"' + suffix.replace("\\", "\\\\").replace('"', '\\"') + '"')
    if lead:
        out.insert(0, lead)
    return ", ".join(out)
