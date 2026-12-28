"""CLOGD (Compact Log Directives): logging configuration from LOG_* environment variables.

It reads the variables once, by name, and compiles one filter per sink::

    config = clogd.load(sinks=[clogd.Sink("stderr"), clogd.Sink("file_*", [clogd.Option("path")])], separator=".")
    stderr = config.filter("stderr")
    stderr.may_allow(clogd.Level.DEBUG, "orders.payment")

load() raises ConfigError for a refused configuration, with every diagnostic. The package implements
the Core profile and the extended profiles Fields, Patterns and Spans.
"""

from . import _fields, _patterns, _spans
from ._config import Config, Option, Sink, load
from ._diagnostics import ConfigError, Diagnostic, DiagnosticCode
from ._export import REDACTED, EnvExport
from ._filter import Filter
from ._levels import Level, Levels
from ._parser import Directive
from ._profiles import OnError, Profile
from ._record import MISSING, Record, dig
from ._regex import Dialect
from ._spans import HasSpans, Span, SpanList, Spans

del _fields, _patterns, _spans  # imported for their profiles; nothing to export

__all__ = [
    "MISSING",
    "REDACTED",
    "Config",
    "ConfigError",
    "Diagnostic",
    "DiagnosticCode",
    "Dialect",
    "Directive",
    "EnvExport",
    "Filter",
    "HasSpans",
    "Level",
    "Levels",
    "OnError",
    "Option",
    "Profile",
    "Record",
    "Sink",
    "Span",
    "SpanList",
    "Spans",
    "dig",
    "load",
]
