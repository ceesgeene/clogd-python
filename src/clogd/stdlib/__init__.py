"""CLOGD for the standard logging module: a filter per sink, configured from LOG_* variables.

The channel is the logger name (the root logger is the empty channel), and the dot is the channel
hierarchy separator, so a rule for orders also covers orders.payment. record.msg, the format string
before % interpolation, is the template; record attributes, including those passed with extra=, are
the fields.

configure() puts one handler per active sink on the root logger. Frameworks that configure logging
from a dict, such as Django, use sink_filter() in their filters instead.
"""

from ._configure import SinkDef, configure
from ._dictconfig import sink_filter
from ._filter import ClogdFilter
from ._record import PythonRecord
from ._severity import from_python, to_python
from ._stderr import STDERR_SINK, JsonFormatter, stderr_sink

__all__ = [
    "STDERR_SINK",
    "ClogdFilter",
    "JsonFormatter",
    "PythonRecord",
    "SinkDef",
    "configure",
    "from_python",
    "sink_filter",
    "stderr_sink",
    "to_python",
]
