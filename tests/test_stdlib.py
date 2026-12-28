from __future__ import annotations

import io
import json
import logging
import logging.config
import threading
from collections.abc import Callable, Iterator

import pytest

import clogd
from clogd import ConfigError, Option
from clogd.stdlib import (
    STDERR_SINK,
    PythonRecord,
    SinkDef,
    configure,
    from_python,
    sink_filter,
    stderr_sink,
    to_python,
)
from clogd.stdlib._dictconfig import shared_config


class Collect(logging.Handler):
    """A handler that keeps the messages it gets."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []
        self._lock_messages = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        with self._lock_messages:
            self.messages.append(record.getMessage())


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    for h in root.handlers[:]:
        root.removeHandler(h)
    for h in handlers:
        root.addHandler(h)
    root.setLevel(level)
    shared_config.cache_clear()


def collecting(*names: str) -> tuple[list[SinkDef], dict[str, Collect]]:
    handlers = {name: Collect() for name in names}

    def factory(handler: Collect) -> Callable[[dict[str, str]], logging.Handler]:
        return lambda _options: handler

    return [SinkDef(name, factory(h)) for name, h in handlers.items()], handlers


@pytest.mark.parametrize(
    ("level", "severity"),
    [
        (logging.DEBUG, 5),
        (logging.INFO, 9),
        (logging.WARNING, 13),
        (logging.ERROR, 17),
        (logging.CRITICAL, 21),
        (5, 1),
        (25, 9),
    ],
)
def test_from_python(level: int, severity: int) -> None:
    assert from_python(level) == severity


@pytest.mark.parametrize(
    ("severity", "level"), [(1, 1), (5, logging.DEBUG), (6, logging.INFO), (13, logging.WARNING), (25, 51)]
)
def test_to_python(severity: int, level: int) -> None:
    assert to_python(severity) == level


def test_a_python_record() -> None:
    logger = logging.getLogger("orders.payment")
    record = logger.makeRecord(
        "orders.payment", logging.INFO, "f.py", 1, "Order %s paid", (1042,), None, extra={"http": {"status": 200}}
    )
    r = PythonRecord(record)
    assert r.channel() == "orders.payment"
    assert r.level() == 9
    assert r.template() == "Order %s paid"
    assert r.message() == "Order 1042 paid"
    assert r.field("http.status") == 200
    assert r.field("lineno") == 1  # standard attributes are fields too
    assert r.field("funcName") is clogd.MISSING  # None counts as missing
    assert r.field("nope") is clogd.MISSING
    root = logging.getLogger().makeRecord("root", logging.INFO, "f.py", 1, "%s %s", ("only one",), None)
    assert PythonRecord(root).channel() == ""
    assert PythonRecord(root).message() == "%s %s"  # bad arguments: the template


def test_configure_routes_records_to_the_sinks_that_allow_them() -> None:
    sinks, handlers = collecting("stderr", "file")
    config, errors = configure(
        sinks, env={"LOG_SINKS": "stderr,file", "LOG": "stderr: info, orders=debug; file: error"}
    )
    assert errors == []
    assert config.sinks() == ["stderr", "file"]
    logging.getLogger("orders.payment").debug("orders debug")  # the dot is the hierarchy separator
    logging.getLogger("app").info("app info")
    logging.getLogger("app").debug("app debug")
    logging.getLogger().error("root error")
    assert handlers["stderr"].messages == ["orders debug", "app info", "root error"]
    assert handlers["file"].messages == ["root error"]
    assert logging.getLogger().level == logging.DEBUG  # the lowest floor


def test_field_filters_reach_extra_and_dotted_paths() -> None:
    sinks, handlers = collecting("stderr")
    configure(sinks, env={"LOG_STDERR": "warning, app{http.status>=500}=debug"})
    log = logging.getLogger("app")
    log.debug("server error", extra={"http": {"status": 503}})
    log.debug("client error", extra={"http": {"status": 404}})
    assert handlers["stderr"].messages == ["server error"]


def test_patterns_match_the_template() -> None:
    sinks, handlers = collecting("stderr")
    configure(sinks, env={"LOG_STDERR": "info, !~^Health, !~failed$"})
    log = logging.getLogger("app")
    log.error("Health check %s", "failed")  # matched on the template, not the message
    log.error("Order %s paid", "failed")
    assert handlers["stderr"].messages == ["Order failed paid"]


def test_a_sink_that_is_off_or_fails_is_not_built() -> None:
    def broken(options: dict[str, str]) -> logging.Handler:
        raise OSError("disk full")

    sinks, handlers = collecting("stderr", "audit")
    config, errors = configure(
        [*sinks, SinkDef("file", broken)], env={"LOG_SINKS": "stderr,audit,file", "LOG_AUDIT": "off"}
    )
    assert config.sinks() == ["stderr", "audit", "file"]
    assert errors == ['Sink "file" failed to build: disk full']
    assert logging.getLogger().handlers == [handlers["stderr"]]


def test_a_refused_configuration_touches_no_handler() -> None:
    keep = Collect()
    logging.getLogger().addHandler(keep)
    with pytest.raises(ConfigError):
        configure([STDERR_SINK], env={"LOG_STDERR": "nope"})
    assert keep in logging.getLogger().handlers


def test_a_family_uses_its_factory() -> None:
    built: list[str] = []

    def file(options: dict[str, str]) -> logging.Handler:
        built.append(options["path"])
        return logging.NullHandler()

    configure(
        [STDERR_SINK, SinkDef("file_*", file, [Option("path")])],
        env={"LOG_SINKS": "file_a,file_b", "LOG_FILE_A_PATH": "/a", "LOG_FILE_B_PATH": "/b"},
    )
    assert built == ["/a", "/b"]


def test_the_stderr_sink() -> None:
    handler = stderr_sink({"format": "json"})
    out = io.StringIO()
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(out)
    record = logging.getLogger("orders").makeRecord(
        "orders", logging.WARNING, "f.py", 1, "Order %s", (7,), None, extra={"order": 7}
    )
    handler.handle(record)
    line = json.loads(out.getvalue())
    assert line["level"] == "warning"
    assert line["channel"] == "orders"
    assert line["message"] == "Order 7"
    assert line["order"] == 7
    with pytest.raises(ValueError, match="format"):
        stderr_sink({"format": "xml"})


def test_sink_filter_for_dict_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_SINKS", "stderr")
    monkeypatch.setenv("LOG_STDERR", "error, orders=debug")
    collect = Collect()
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {
                "clogd_stderr": {"()": "clogd.stdlib.sink_filter", "sink": "stderr"},
                "clogd_mail": {"()": "clogd.stdlib.sink_filter", "sink": "mail"},
            },
            "handlers": {
                "stderr": {"()": lambda: collect, "filters": ["clogd_stderr"]},
                "mail": {"class": "logging.NullHandler", "filters": ["clogd_mail"]},
            },
            "root": {"handlers": ["stderr", "mail"], "level": "DEBUG"},
        }
    )
    logging.getLogger("orders").debug("orders debug")
    logging.getLogger("app").warning("app warning")
    assert collect.messages == ["orders debug"]
    assert not sink_filter("mail").filter(logging.LogRecord("x", logging.CRITICAL, "", 0, "", (), None))


def test_concurrent_logging() -> None:
    sinks, handlers = collecting("stderr")
    configure(sinks, env={"LOG_STDERR": "warning, app.*=debug"})

    def work(g: int) -> None:
        log = logging.getLogger(f"app.{g}")
        for i in range(100):
            log.debug("m %s", i)

    threads = [threading.Thread(target=work, args=(g,)) for g in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(handlers["stderr"].messages) == 800
