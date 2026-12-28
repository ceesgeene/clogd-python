"""Python's levels on the CLOGD scale."""

from __future__ import annotations

import logging

_TABLE = (
    (logging.DEBUG, 5),
    (logging.INFO, 9),
    (logging.WARNING, 13),
    (logging.ERROR, 17),
    (logging.CRITICAL, 21),  # = logging.FATAL: CLOGD's emergency, alias fatal
)


def from_python(level: int) -> int:
    """The severity of a Python level: that of the highest standard level at or below it; 1 below DEBUG."""
    severity = 1
    for value, s in _TABLE:
        if level >= value:
            severity = s
    return severity


def to_python(severity: int) -> int:
    """The lowest Python level whose severity is at least the given one."""
    if severity <= 1:
        return 1  # not 0: NOTSET would make the root logger pass nothing on its own terms
    for value, s in _TABLE:
        if s >= severity:
            return value
    return logging.CRITICAL + 1
