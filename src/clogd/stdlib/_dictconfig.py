"""sink_filter(): CLOGD filters for logging.config.dictConfig and Django's LOGGING."""

from __future__ import annotations

import functools
import logging

from .._config import Config, load
from ._filter import ClogdFilter


@functools.cache
def shared_config(context: str | None = None) -> Config:
    """The configuration from the process environment, read once per process and context."""
    return load(context=context, separator=".")


def sink_filter(sink: str, context: str | None = None) -> logging.Filter:
    """A dictConfig filter factory: {"()": "clogd.stdlib.sink_filter", "sink": "stderr"}.

    A sink that is not active gets a filter that drops everything. Raises clogd.ConfigError when the
    configuration has an error, so the process fails to start rather than log unfiltered.
    """
    f = shared_config(context).filter(sink)
    return ClogdFilter(f) if f is not None else _DropAll()


class _DropAll(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False
