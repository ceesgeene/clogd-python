"""Records as a filter sees them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Protocol, final


@final
class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


#: What Record.field() returns for a field that is not there. None is a real value in Python.
MISSING: Final = _Missing()


class Record(Protocol):
    """One log record, as an adapter presents it to a filter."""

    def channel(self) -> str:
        """The channel as the logger gives it; "" for a record without one."""
        ...

    def level(self) -> int:
        """The severity on the OpenTelemetry scale, 1-24; above 24 counts as 24, below 1 as 1."""
        ...

    def message(self) -> str:
        """The final message, after placeholders are filled in."""
        ...

    def template(self) -> str | None:
        """The message before placeholders are filled in; None when the library keeps none.

        Patterns then match message().
        """
        ...

    def field(self, path: str) -> object:
        """One of the record's own fields, for field filters such as {user.id=5}; MISSING when absent.

        A field is data the record carries, never its message or channel. Dotted paths reach nested
        values. Strings, booleans and numbers can match; other values count as missing.
        """
        ...


def dig(fields: Mapping[str, object], path: str) -> object:
    """Looks a dotted path up in nested mappings: the whole key first, then each segment.

    MISSING when absent; None counts as missing.
    """
    value = fields.get(path, MISSING)
    if value is not MISSING:
        return MISSING if value is None else value
    head, dot, rest = path.partition(".")
    if not dot:
        return MISSING
    inner = fields.get(head)
    if not isinstance(inner, Mapping):
        return MISSING
    return dig(inner, rest)
