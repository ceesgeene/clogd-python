"""A logging.Filter per sink."""

from __future__ import annotations

import logging

from .._filter import Filter
from ._record import PythonRecord, channel_of
from ._severity import from_python


class ClogdFilter(logging.Filter):
    """Lets a record through to one sink's handler when that sink's filter allows it."""

    def __init__(self, sink_filter: Filter) -> None:
        super().__init__()
        self._f = sink_filter

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._f.may_allow(from_python(record.levelno), channel_of(record)):
            return False
        return not self._f.needs_record() or self._f.allows(PythonRecord(record))
