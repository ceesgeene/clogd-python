"""Test records and helpers."""

from __future__ import annotations

import clogd
from clogd import Level, Span, SpanList


class Rec:
    """A record with dict fields; it counts field lookups so tests can see the fast path."""

    def __init__(self, channel: str, level: int, template: str | None = None, message: str = "") -> None:
        self._channel = channel
        self._level = int(level)
        self._template = template
        self._message = message
        self.fields: dict[str, object] = {}
        self.lookups = 0

    def field_value(self, name: str, value: object) -> Rec:
        self.fields[name] = value
        return self

    def channel(self) -> str:
        return self._channel

    def level(self) -> int:
        return self._level

    def message(self) -> str:
        return self._message

    def template(self) -> str | None:
        return self._template

    def field(self, path: str) -> object:
        self.lookups += 1
        return clogd.dig(self.fields, path)


class SpanRec(Rec):
    def __init__(self, channel: str, level: int, *spans: Span) -> None:
        super().__init__(channel, level)
        self._spans = SpanList(spans)

    def spans(self) -> SpanList:
        return self._spans


def rec(channel: str, level: Level | int) -> Rec:
    return Rec(channel, level)


def stderr(config: clogd.Config, sink: str = "stderr") -> clogd.Filter:
    f = config.filter(sink)
    assert f is not None, f"no filter for {sink}"
    return f


def allows(config: clogd.Config, sink: str, record: clogd.Record) -> bool:
    f = config.filter(sink)
    return f is not None and f.allows(record)


def codes(config: clogd.Config) -> list[str]:
    return [d.code.value for d in config.diagnostics()]
