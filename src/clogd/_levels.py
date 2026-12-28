"""Levels on the OpenTelemetry SeverityNumber scale (1-24)."""

from __future__ import annotations

import enum
from collections.abc import Mapping

from ._names import name_key, valid_name


class Level(enum.IntEnum):
    """A canonical level: the lowest severity of its band.

    Severities themselves stay ints, because records and declared levels use the whole scale,
    including the steps between bands.
    """

    TRACE = 1
    DEBUG = 5
    INFO = 9
    NOTICE = 10
    WARNING = 13
    ERROR = 17
    CRITICAL = 18
    ALERT = 19
    EMERGENCY = 21  # FATAL; 22-24 are in its band too
    OFF = 25  # above every level: passes nothing

    @classmethod
    def from_name(cls, name: str) -> Level | None:
        """The level of a canonical name or alias, in any case, with "-" or "_"; None when unknown.

        The aliases are all, warn, err, crit, emerg, fatal and none.
        """
        return _BY_NAME.get(name_key(name))

    @classmethod
    def band(cls, severity: int) -> Level:
        """The level a severity falls in: 14 is WARNING, 25 and above is OFF, below 1 is TRACE."""
        band = cls.TRACE
        for level in cls:
            if severity >= level:
                band = level
        return band

    @property
    def label(self) -> str:
        """The canonical name, such as "warning"."""
        return self.name.lower()

    def __str__(self) -> str:
        return self.label


_ALIASES = {
    "all": Level.TRACE,
    "warn": Level.WARNING,
    "err": Level.ERROR,
    "crit": Level.CRITICAL,
    "emerg": Level.EMERGENCY,
    "fatal": Level.EMERGENCY,
    "none": Level.OFF,
}


class Levels:
    """The level names: the canonical ones plus names an implementation declares."""

    __slots__ = ("_custom",)

    def __init__(self, custom: Mapping[str, int] | None = None) -> None:
        """The canonical levels plus declared names, each with a severity from 1 to 24.

        Raises ValueError for a name that is not ASCII, is canonical, or has no valid severity.
        """
        self._custom: dict[str, int] = {}
        for name in sorted(custom or {}):  # report the same error every time
            severity, key = (custom or {})[name], name_key(name)
            if not valid_name(key):
                raise ValueError(f"level {name!r} is not an ASCII name")
            if Level.from_name(key) is not None:
                raise ValueError(f"level {name!r} is canonical and cannot be redefined")
            if isinstance(severity, bool) or not isinstance(severity, int) or not 1 <= severity <= 24:
                raise ValueError(f"level {name!r} needs a severity from 1 to 24")
            self._custom[key] = severity

    def severity(self, name: str) -> int | None:
        """The severity of a canonical or declared name; None when unknown."""
        key = name_key(name)
        if key in self._custom:
            return self._custom[key]
        level = Level.from_name(key)
        return None if level is None else int(level)

    def name(self, severity: int) -> str:
        """The canonical name of the band a severity falls in."""
        return Level.band(severity).label


def ceiling(severity: int) -> int:
    """The exclusive upper bound of a range that ends at severity: the next canonical level above it.

    "..warning" passes the whole warning band (13-16).
    """
    for level in Level:
        if level > severity:
            return int(level)
    return int(Level.OFF)


#: Canonical names and aliases, for from_name().
_BY_NAME = {level.label: level for level in Level} | _ALIASES
