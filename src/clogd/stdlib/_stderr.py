"""A ready-made stderr sink."""

from __future__ import annotations

import json
import logging
import sys

from .._config import Option
from ._configure import SinkDef

_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    """One JSON object per record: time, level, channel, message, extra fields and the exception."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, object] = {
            "time": self.formatTime(record),
            "level": record.levelname.lower(),
            "channel": record.name,
            "message": record.getMessage(),
        }
        data.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str)


def stderr_sink(options: dict[str, str]) -> logging.Handler:
    """Options: format json (default) or text, stream stderr (default) or stdout."""
    stream = options.get("stream", "stderr")
    if stream not in ("stderr", "stdout"):
        raise ValueError(f"unknown stream {stream!r}")
    handler = logging.StreamHandler(sys.stdout if stream == "stdout" else sys.stderr)
    fmt = options.get("format", "json")
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    elif fmt == "text":
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    else:
        raise ValueError(f"unknown format {fmt!r}")
    return handler


#: stderr_sink with its options, for a list of sink definitions.
STDERR_SINK = SinkDef("stderr", stderr_sink, (Option("format"), Option("stream")))
