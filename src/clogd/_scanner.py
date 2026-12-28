"""The scanner finds separators outside "[ ]", "{ }" and quotes, and strips comment lines.

Every separator in the grammar is ASCII, so indices on code points and on bytes find the same places.
"""

#: What PHP's trim() removes; the spec trims the same set.
WHITESPACE = " \t\n\r\x00\x0b"


def trim(s: str) -> str:
    return s.strip(WHITESPACE)


def trim_left(s: str) -> str:
    return s.lstrip(WHITESPACE)


def trim_right(s: str) -> str:
    return s.rstrip(WHITESPACE)


def is_space(c: str) -> bool:
    """Whitespace as in a PCRE \\s without the Unicode flag."""
    return c in " \t\n\x0b\x0c\r"


_STRUCTURE = frozenset('"[]{}')


def _flat(s: str) -> bool:
    """Whether s has no brackets or quotes: then every character is top level, and str methods do the
    work of the character loops below. Most directives are like that."""
    return _STRUCTURE.isdisjoint(s)


def top_level(s: str) -> list[bool]:
    """Marks, per character, what is outside brackets and quotes."""
    mask = [False] * len(s)
    depth, quoted = 0, False
    i = 0
    while i < len(s):
        c = s[i]
        if quoted and c == "\\" and i + 1 < len(s):
            i += 1  # an escape inside quotes: both characters stay masked
        elif c == '"':
            quoted = not quoted
        elif not quoted and c in "[{":
            depth += 1
        elif not quoted and c in "]}" and depth > 0:
            depth -= 1
        else:
            mask[i] = not quoted and depth == 0
        i += 1
    return mask


def split(s: str, separator: str) -> list[str]:
    """The trimmed parts between top-level separators; empty parts stay."""
    if _flat(s):
        return [trim(p) for p in s.split(separator)]
    parts = []
    start = 0
    for i, top in enumerate(top_level(s)):
        if top and s[i] == separator:
            parts.append(trim(s[start:i]))
            start = i + 1
    parts.append(trim(s[start:]))
    return parts


def items(s: str, separator: str) -> list[str]:
    """The non-empty trimmed parts."""
    return [p for p in split(s, separator) if p]


def first(s: str, c: str) -> int:
    """The index of the first top-level c, or -1."""
    if _flat(s):
        return s.find(c)
    for i, top in enumerate(top_level(s)):
        if top and s[i] == c:
            return i
    return -1


def last(s: str, c: str) -> int:
    """The index of the last top-level c, or -1."""
    if _flat(s):
        return s.rfind(c)
    mask = top_level(s)
    for i in range(len(s) - 1, -1, -1):
        if mask[i] and s[i] == c:
            return i
    return -1


def outside(s: str) -> str:
    """The text outside brackets and quotes."""
    if _flat(s):
        return s
    return "".join(c for c, top in zip(s, top_level(s), strict=True) if top)


def block_start(s: str) -> int:
    """The index of the "[" or "{" that matches a final "]" or "}": the start of a target's last block; -1 when none."""
    if not s.endswith(("]", "}")):
        return -1
    stack: list[int] = []
    quoted = False
    i = 0
    while i < len(s):
        c = s[i]
        if quoted and c == "\\":
            i += 1  # skip the escaped character
        elif c == '"':
            quoted = not quoted
        elif not quoted and c in "[{":
            stack.append(i)
        elif not quoted and c in "]}" and stack:
            start = stack.pop()
            if i == len(s) - 1:
                return start if (s[start] == "[") == (c == "]") else -1
        i += 1
    return -1


def balanced(s: str) -> bool:
    """Whether brackets and quotes balance."""
    if _flat(s):
        return True
    stack: list[str] = []
    quoted = False
    i = 0
    while i < len(s):
        c = s[i]
        if quoted and c == "\\":
            i += 1
        elif c == '"':
            quoted = not quoted
        elif quoted:
            pass
        elif c in "[{":
            stack.append(c)
        elif c in "]}" and (not stack or stack.pop() != ("[" if c == "]" else "{")):
            return False
        i += 1
    return not quoted and not stack


def closing_quote(s: str, start: int) -> int:
    """The index of the quote that closes the one at start, skipping escapes; -1 when it is unclosed."""
    i = start + 1
    while i < len(s):
        if s[i] == "\\":
            i += 1
        elif s[i] == '"':
            return i
        i += 1
    return -1


def unquote(s: str) -> str:
    """Strips the quotes and turns \\" into " and \\\\ into \\; other backslashes stay.

    Unquoted text comes back trimmed, as it is.
    """
    s = trim(s)
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        return s
    inner = s[1:-1]
    out = []
    i = 0
    while i < len(inner):
        if inner[i] == "\\" and i + 1 < len(inner) and inner[i + 1] in '"\\':
            i += 1
        out.append(inner[i])
        i += 1
    return "".join(out)


def strip_comments(s: str) -> str:
    """Drops lines whose first non-whitespace character is "#"."""
    if "#" not in s:
        return s  # the usual case: no comment lines to drop
    lines = []
    start = 0
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\r":
            lines.append(s[start:i])
            if i + 1 < len(s) and s[i + 1] == "\n":
                i += 1
            start = i + 1
        elif c in "\n\x0b\x0c":
            lines.append(s[start:i])
            start = i + 1
        i += 1
    lines.append(s[start:])
    return "\n".join(line for line in lines if not trim_left(line).startswith("#"))


def without_quoted(s: str) -> str:
    """The text with every closed quoted string removed: what "#" and other checks look at."""
    out = []
    rest = s
    while True:
        start = rest.find('"')
        if start < 0:
            break
        end = closing_quote(rest, start)
        if end < 0:
            break
        out.append(rest[:start])
        rest = rest[end + 1 :]
    out.append(rest)
    return "".join(out)
