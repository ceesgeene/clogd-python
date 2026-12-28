"""configure(): one handler per active sink on the root logger."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .._config import Config, Option, Sink, load
from .._levels import Level, Levels
from .._profiles import OnError
from ._filter import ClogdFilter
from ._severity import to_python

#: Builds the handler of one sink from its options (LOG_<SINK>_<OPTION>, by lowercase name); None
#: builds nothing.
Factory = Callable[[dict[str, str]], "logging.Handler | None"]


@dataclass(frozen=True)
class SinkDef:
    """A sink the application offers: a name, or a family such as "file_*", the options it reads and
    the factory that builds it. The order counts: the first definition a sink matches wins."""

    name: str
    factory: Factory
    options: Sequence[Option] = ()


def configure(
    sinks: Sequence[SinkDef],
    *,
    env: Mapping[str, str] | None = None,
    prefix: str = "LOG_",
    defaults: Mapping[str, str] | None = None,
    context: str | None = None,
    levels: Levels | None = None,
    on_error: OnError = OnError.THROW,
    force: bool = True,
) -> tuple[Config, list[str]]:
    """Loads the configuration and installs one handler per active sink on the root logger.

    A sink that passes nothing is not built; a factory that raises is skipped, and its error is in
    the returned list. With force (the default), existing root handlers are removed first, as
    basicConfig(force=True) does. Raises clogd.ConfigError when the configuration has an error,
    before any handler is touched, unless on_error is BLOCK or DROP.

    Each handler gets level NOTSET: CLOGD decides, not the handler. The root logger's level is the
    lowest floor of the sinks, so calls below every sink's floor never create a record.
    """
    config = load(
        env,
        prefix=prefix,
        defaults=defaults,
        sinks=[Sink(s.name, s.options) for s in sinks],
        context=context,
        separator=".",
        levels=levels,
        on_error=on_error,
    )
    root = logging.getLogger()
    if force:
        for old in root.handlers[:]:
            root.removeHandler(old)
            old.close()

    errors: list[str] = []
    floors: list[int] = []
    for name in config.sinks():
        sink_filter = config.filter(name)
        index = config.declaration(name)
        if sink_filter is None or sink_filter.is_off() or index is None:
            continue
        try:
            handler = sinks[index].factory(config.options(name))
        except Exception as e:
            errors.append(f'Sink "{name}" failed to build: {e}')
            continue
        if handler is None:
            continue
        handler.setLevel(logging.NOTSET)
        handler.addFilter(ClogdFilter(sink_filter))
        root.addHandler(handler)
        floors.append(sink_filter.floor())

    root.setLevel(to_python(min(floors, default=int(Level.OFF))))
    return config, errors
