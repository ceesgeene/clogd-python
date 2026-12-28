"""The Patterns profile: a regular expression tested against the record's template, or its message
when the logging library keeps no format string.

Not a field filter: no field of the record can stand in for the template.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ._condition import Condition, Lookup
from ._diagnostics import DiagnosticCode as Code
from ._diagnostics import Diagnostics
from ._parser import Pattern
from ._profiles import EXTENSIONS, ProfileSet
from ._regex import load_pattern
from ._scanner import closing_quote, trim, trim_left, unquote

#: The characters that end a bare pattern.
PATTERN_END = '~/: \t\r\n=;,|[]{}"'


@dataclass(frozen=True, slots=True)
class TemplatePattern:
    regex: re.Pattern[str]
    negate: bool

    def weight(self) -> int:
        """Counts as one filter."""
        return 1

    def matches(self, lookup: Lookup) -> bool:
        template = lookup.record.template()
        if template is None:
            template = lookup.record.message()
        return (self.regex.search(template) is not None) != self.negate


def template_pattern(regex: str, negate: bool, variable: str, ps: ProfileSet, d: Diagnostics) -> Condition | None:
    """Matches when the template matches regex, or, with negate, when it does not. None after E_INVALID_REGEX."""
    compiled = load_pattern(regex, ps.regex, variable, d)
    return None if compiled is None else TemplatePattern(compiled, negate)


def read_patterns(text: str, variable: str, d: Diagnostics) -> list[Pattern] | None:
    """Reads one or more "~P" or "!~P"; None after a reported error."""
    out = []
    s = trim(text)
    while s:
        negate = s.startswith("!~")
        if not negate and not s.startswith("~"):
            message = "Expected ~pattern or !~pattern."
            if s.startswith("="):
                message = 'Pattern items have no level; quote a pattern that contains "=".'
            d.add(Code.INVALID_ITEM, variable, text, message)
            return None
        s = trim_left(s[2:] if negate else s[1:])

        if s.startswith('"'):
            end = closing_quote(s, 0)
            if end < 0:
                return None  # unclosed: reported as E_UNBALANCED
            regex = unquote(s[: end + 1])
            s = trim_left(s[end + 1 :])
        else:
            length = next((i for i, c in enumerate(s) if c in PATTERN_END), len(s))
            # In "a!~b" the "!" starts the next pattern.
            if length > 0 and s[length - 1] == "!" and length < len(s) and s[length] == "~":
                length -= 1
            regex = s[:length]
            s = trim_left(s[length:])

        if not regex:
            d.add(Code.INVALID_ITEM, variable, text, "Empty pattern.")
            return None
        out.append(Pattern(negate, regex))
    return out


EXTENSIONS.template = template_pattern
EXTENSIONS.patterns = read_patterns
