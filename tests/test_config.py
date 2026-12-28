from __future__ import annotations

import threading

import pytest

import clogd
from clogd import REDACTED, ConfigError, DiagnosticCode, Level, Levels, OnError, Option, Profile, Sink
from clogd._condition import name_matches

from records import allows, codes, rec, stderr


def test_errors_refuse_the_configuration_by_default() -> None:
    with pytest.raises(ConfigError) as e:
        clogd.load({"LOG_STDERR": "warnig, app=debug"})
    assert e.value.diagnostics[0].code is DiagnosticCode.UNKNOWN_LEVEL
    assert str(e.value).startswith("the logging configuration has 1 error:")
    assert isinstance(e.value, ValueError)

    config = clogd.load({"LOG_STDERR": "warnig, app=debug"}, on_error=OnError.DROP)
    assert codes(config) == ["E_UNKNOWN_LEVEL"]
    assert allows(config, "stderr", rec("app", Level.DEBUG))


def test_sink_names_are_looked_up_by_key() -> None:
    config = clogd.load({"LOG_SINKS": "My-Sink", "LOG_MY_SINK": "error"})
    assert config.sinks() == ["my_sink"]
    assert config.filter("my-sink") is not None
    assert config.effective("MY_SINK")[0].variable == "LOG_MY_SINK"


def test_only_declared_options_are_read() -> None:
    config = clogd.load(
        {"LOG_FILE_PATH": "/tmp/a.log", "LOG_FILE_SECRET": "x", "LOG_SINKS": "file"},
        sinks=[Sink("file", [Option("path")])],
    )
    assert config.options("file") == {"path": "/tmp/a.log"}
    assert config.lint()[0].variable == "LOG_FILE_SECRET"


def test_the_environment_beats_defaults() -> None:
    config = clogd.load(
        {"LOG_STDERR": "info", "LOG_SINKS": "stderr"},
        defaults={"STDERR": "debug", "FILE": "error"},
    )
    assert config.sinks() == ["stderr"]
    assert config.effective("stderr")[0].directive == "info"


def test_log_level_is_the_base_of_every_sink_and_takes_one_name() -> None:
    config = clogd.load({"LOG_LEVEL": "error", "LOG_STDERR": "app=debug"})
    assert [d.directive for d in config.effective("stderr")] == ["error", "app=debug"]
    assert not allows(config, "stderr", rec("php", Level.WARNING))

    config = clogd.load({"LOG_LEVEL": "error, app=debug"}, on_error=OnError.DROP)
    assert codes(config) == ["E_UNKNOWN_LEVEL"]


def test_reserved_and_unknown_sinks() -> None:
    config = clogd.load({"LOG_SINKS": "stderr,mail"}, sinks=[Sink("stderr")])
    assert config.sinks() == ["stderr"]
    assert codes(config) == ["W_UNKNOWN_SINK"]  # a warning: not refused

    with pytest.raises(ConfigError) as e:
        clogd.load({"LOG_SINKS": "stderr,include_x"})
    assert e.value.diagnostics[0].code is DiagnosticCode.RESERVED_SINK


def test_context_selects_its_sink_list() -> None:
    env = {"LOG_SINKS": "stderr", "LOG_SINKS_CLI": "file"}
    assert clogd.load(env, context="cli").sinks() == ["file"]
    assert clogd.load(env, context="web").sinks() == ["stderr"]
    config = clogd.load({**env, "LOG_CONTEXT": "cli"}, context="web")
    assert config.sinks() == ["file"]
    assert config.context() == "cli"
    assert clogd.load(env).context() is None


def test_compact_form_with_comments_and_sections() -> None:
    config = clogd.load({"LOG": "# defaults\n*: warning;\nstderr: app=debug;\n@noise: off, cron;\nfile: error, @noise"})
    assert config.sinks() == ["stderr", "file"]
    assert allows(config, "stderr", rec("app", Level.DEBUG))
    assert not allows(config, "file", rec("cron", Level.EMERGENCY))
    assert config.groups() == ["noise"]
    assert [d.directive for d in config.group("Noise")] == [" off, cron"]


def test_sections_need_a_key_and_separators() -> None:
    config = clogd.load({"LOG": "error; stderr: info, dblog: error"}, on_error=OnError.DROP)
    assert codes(config) == ["E_SECTION_NO_KEY", "E_MISSING_SEPARATOR"]


def test_custom_levels() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "verbose"}, levels=Levels({"verbose": 3})))
    assert f.may_allow(3, "app")
    assert not f.may_allow(2, "app")


def test_a_custom_prefix() -> None:
    config = clogd.load({"APP_LOG": "stderr: error", "LOG": "stderr: debug"}, prefix="APP_LOG_")
    assert config.effective("stderr")[0].variable == "APP_LOG"
    assert not allows(config, "stderr", rec("x", Level.WARNING))


@pytest.mark.parametrize("separator", ["*", " / "])
def test_an_invalid_separator_is_a_value_error(separator: str) -> None:
    with pytest.raises(ValueError, match="channel separator"):
        clogd.load({}, separator=separator)


def test_spans_needs_fields() -> None:
    with pytest.raises(ValueError, match="Spans profile needs the Fields profile"):
        clogd.load({}, profiles=[Profile.CORE, Profile.SPANS])


def test_the_process_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_STDERR", "error")
    assert clogd.load().effective("stderr")[0].directive == "error"


# --- Filter ---


def test_level_only_filters_need_no_record_and_read_no_field() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "warning, app=debug, !php"}))
    assert not f.needs_record()
    record = rec("app", Level.DEBUG)
    assert f.allows(record)
    assert record.lookups == 0
    assert not f.may_allow(21, "php")  # the channel veto, without a record
    assert f.floor() == Level.DEBUG


def test_a_range_ends_with_the_band_of_its_max() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "off, app=info..warning"}))
    assert f.may_allow(16, "app")
    assert not f.may_allow(17, "app")
    assert not f.may_allow(8, "app")


def test_a_sink_that_passes_nothing_is_off() -> None:
    assert stderr(clogd.load({"LOG_STDERR": "off"})).is_off()
    assert not stderr(clogd.load({"LOG_STDERR": "off, app=error"})).is_off()


def test_severities_outside_the_scale_count_as_its_nearest_end() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "warning, cron=off, app=error..emergency, debug=trace..trace"}))
    for severity in (25, 99, 1 << 40):
        assert not f.allows(rec("cron", severity))
        assert not f.may_allow(severity, "cron")
        assert f.allows(rec("app", severity))
        assert f.may_allow(severity, "app")
    assert f.allows(rec("debug", 0))
    assert not f.allows(rec("php", -5))


# --- Channel hierarchy ---


@pytest.mark.parametrize(
    ("name", "literal", "channel", "separator", "want"),
    [
        ("orders", False, "orders.payment", ".", True),
        ("orders", False, "orderservice", ".", False),
        ("orders", False, "orders.payment", "", False),
        ("a", True, "a::b", "::", True),
        ("a*", True, "ab", "", False),
        ("a*", False, "ab", "", True),
    ],
)
def test_name_matches(name: str, literal: bool, channel: str, separator: str, want: bool) -> None:
    assert name_matches(name, literal, channel, separator) is want


def test_a_separator_makes_rules_cover_descendants() -> None:
    env = {"LOG_STDERR": "warning, orders=debug, orders::legacy=error, order*=info"}
    f = stderr(clogd.load(env, separator="::"))
    assert f.may_allow(5, "orders::payment")  # ancestor beats glob
    assert not f.may_allow(13, "orders::legacy::import")  # the deeper ancestor wins
    assert f.may_allow(9, "orderservice")  # not a descendant: the glob
    assert f.may_allow(9, "ordersx::a")  # not a descendant of orders: the glob order*
    assert not stderr(clogd.load(env)).may_allow(5, "orders::payment")  # flat: the glob


def test_a_trailing_separator_makes_no_descendant() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "warning, app=debug"}, separator="."))
    assert f.may_allow(5, "app.db")
    assert not f.may_allow(5, "app.")


def test_a_veto_drops_descendants_too() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "debug, !app::health"}, separator="::"))
    assert not f.may_allow(21, "app::health::probe")
    assert f.may_allow(21, "app::healthy")


def test_the_filter_is_safe_for_concurrent_use() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "warning, app*=debug, !app.health"}))
    errors: list[BaseException] = []

    def work(g: int) -> None:
        try:
            for i in range(500):
                assert f.may_allow(5, f"app.{(g * 500 + i) % 97}")
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=work, args=(g,)) for g in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


# --- Sinks and options ---


def test_a_sink_family_lets_the_environment_add_sinks_of_one_kind() -> None:
    config = clogd.load(
        {
            "LOG_SINKS": "stderr,file_errors,file_audit,file_app,syslog",
            "LOG_FILE_ERRORS_PATH": "/var/log/errors.log",
            "LOG_FILE_AUDIT_PATH": "/var/log/audit.log",
            "LOG_FILE_AUDIT_MODE": "0600",
            "LOG_FILE_APP_PATH": "/var/log/app.log",
            "LOG_FILE_APP_ROTATE": "daily",
        },
        sinks=[
            Sink("stderr"),
            Sink("file_app", [Option("path"), Option("rotate")]),  # its own entry wins over the family
            Sink("file_*", [Option("path")]),
            Sink("file_a*", [Option("path"), Option("mode")]),  # after file_*: never chosen
        ],
    )
    assert config.sinks() == ["stderr", "file_errors", "file_audit", "file_app"]
    assert codes(config) == ["W_UNKNOWN_SINK"]
    assert config.options("file_audit") == {"path": "/var/log/audit.log"}
    assert len(config.options("file_app")) == 2
    assert config.declaration("file_audit") == 2
    assert config.declaration("file_app") == 1
    assert config.declaration("syslog") is None


def test_a_family_never_makes_a_reserved_word_a_sink() -> None:
    config = clogd.load({"LOG_SINKS": "stderr,level,include_x"}, on_error=OnError.DROP, sinks=[Sink("*")])
    assert config.sinks() == ["stderr"]
    assert codes(config) == ["E_RESERVED_SINK", "E_RESERVED_SINK"]


DSN = "https://key@sentry.example/1"
SECRET_SINKS = [Sink("stderr", [Option("format")]), Sink("sentry", [Option("dsn", secret=True)])]
SECRET_ENV = {"LOG_SINKS": "stderr,sentry", "LOG_STDERR_FORMAT": "json", "LOG_SENTRY": "error"}


def _secret_config() -> clogd.Config:
    return clogd.load(SECRET_ENV, sinks=SECRET_SINKS, defaults={"SENTRY_DSN": DSN})


def test_the_adapter_gets_a_secret_options_value() -> None:
    config = _secret_config()
    assert config.options("sentry") == {"dsn": DSN}
    assert config.options("stderr") == {"format": "json"}


def test_exports_keep_a_secret_and_redacted_exports_mask_it() -> None:
    config = _secret_config()
    assert config.export_env().effective()["LOG_SENTRY_DSN"] == DSN
    redacted = config.export_env().redacted()
    for env in (redacted.effective(), redacted.expanded(), redacted.compact()):
        assert env["LOG_SENTRY_DSN"] == REDACTED
        assert env["LOG_STDERR_FORMAT"] == "json"


def test_reprs_never_show_a_secret_or_the_environment() -> None:
    config = clogd.load({**SECRET_ENV, "DB_PASSWORD": "hunter2"}, sinks=SECRET_SINKS, defaults={"SENTRY_DSN": DSN})
    for dump in (repr(config), str(config), repr(config.export_env())):
        assert DSN not in dump
        assert "hunter2" not in dump


def test_a_secret_option_of_a_family_is_masked() -> None:
    config = clogd.load(
        {"LOG_SINKS": "sentry_eu", "LOG_SENTRY_EU_DSN": DSN},
        sinks=[Sink("sentry_*", [Option("dsn", secret=True)])],
        defaults={"SENTRY_US_DSN": DSN},
    )
    assert config.options("sentry_eu") == {"dsn": DSN}
    assert DSN not in repr(config)
    assert config.export_env().redacted().effective()["LOG_SENTRY_EU_DSN"] == REDACTED


# --- Export and lint ---


def test_export_forms() -> None:
    config = clogd.load(
        {"LOG": "stderr: info, @audit; @audit: info, user", "LOG_LEVEL": "error", "LOG_STDERR_FORMAT": "json"}
    )
    export = config.export_env()
    assert export.effective()["LOG_LEVEL"] == "error"
    expanded = export.expanded()
    assert expanded["LOG_STDERR"] == "info, @audit"
    assert expanded["LOG_GROUP_AUDIT"] == "info, user"
    assert "LOG" not in expanded
    assert "LOG_LEVEL" not in expanded
    assert export.compact()["LOG"] == "stderr: info, @audit; @audit: info, user"


def test_compact_keeps_a_variable_that_has_a_default() -> None:
    compact = clogd.load({"LOG_STDERR": "info"}, defaults={"STDERR": "error"}).export_env().compact()
    assert compact["LOG_STDERR"] == "info"
    assert "LOG" not in compact


def test_lint_lists_unread_variables_on_request_only() -> None:
    config = clogd.load({"LOG_STDERR": "info", "LOG_SLACK_URL": "x", "LOG_FORMAT": "y", "OTHER": "z"})
    assert config.diagnostics() == []
    assert [str(d) for d in config.lint(["log_slack_*"])] == [
        "W_UNKNOWN_VARIABLE in LOG_FORMAT: Nothing reads this variable. ()"
    ]


# --- Profiles ---


def test_a_missing_profile_drops_a_rule_but_stops_a_sink_that_would_lose_a_veto() -> None:
    core = [Profile.CORE]
    config = clogd.load({"LOG_STDERR": "warning, app{uid=1}=debug"}, profiles=core, on_error=OnError.BLOCK)
    assert codes(config) == ["E_UNSUPPORTED"]
    assert config.sinks() == ["stderr"]
    assert clogd.load({"LOG_STDERR": "warning, !app{uid=1}"}, profiles=core, on_error=OnError.BLOCK).sinks() == []
    assert clogd.load({"LOG_STDERR": "warning, !~health"}, profiles=core, on_error=OnError.DROP).sinks() == ["stderr"]
    assert clogd.load({"LOG_EXCLUDE": "health"}, profiles=core, on_error=OnError.BLOCK).sinks() == []


def test_dig() -> None:
    fields = {"a.b": 1, "http": {"status": 500}, "x": None}
    assert clogd.dig(fields, "a.b") == 1
    assert clogd.dig(fields, "http.status") == 500
    for path in ("x", "http.code", "nope.status"):
        assert clogd.dig(fields, path) is clogd.MISSING
