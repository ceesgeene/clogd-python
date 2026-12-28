"""A logging.LogRecord seen as a clogd.Record."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from .._record import MISSING
from ._severity import from_python


def channel_of(record: logging.LogRecord) -> str:
    """The logger name; the root logger is the empty channel."""
    return "" if record.name == "root" else record.name


class PythonRecord:
    """A logging.LogRecord seen as a clogd.Record.

    The template is record.msg, the format string before % interpolation; the fields are the record's
    attributes, including those passed with extra=.
    """

    __slots__ = ("_r",)

    def __init__(self, record: logging.LogRecord) -> None:
        self._r = record

    def channel(self) -> str:
        return channel_of(self._r)

    def level(self) -> int:
        return from_python(self._r.levelno)

    def message(self) -> str:
        try:
            return self._r.getMessage()
        except Exception:  # bad arguments for the format string
            return str(self._r.msg)

    def template(self) -> str | None:
        return str(self._r.msg)

    def field(self, path: str) -> object:
        return _dig(vars(self._r), path)


def _dig(value: object, path: str) -> object:
    """The whole key first, then a dotted path through mappings and attributes; None counts as missing."""
    if isinstance(value, Mapping) and path in value:
        found = value[path]
        return MISSING if found is None else found
    head, dot, rest = path.partition(".")
    child = value.get(head, MISSING) if isinstance(value, Mapping) else getattr(value, head, MISSING)
    if child is None:
        return MISSING
    if child is MISSING or not dot:
        return child
    return _dig(child, rest)
