from __future__ import annotations

import pytest

import clogd
from clogd import ConfigError, DiagnosticCode, Dialect, Level, Profile

from records import Rec, allows


def test_patterns_without_fields() -> None:
    config = clogd.load({"LOG_STDERR": 'debug, !~"^Health"'}, profiles=[Profile.CORE, Profile.PATTERNS])
    assert not allows(config, "stderr", Rec("app", Level.INFO, template="Health check"))
    assert allows(config, "stderr", Rec("app", Level.INFO, template="Saved"))


def test_patterns_match_the_message_without_a_template() -> None:
    config = clogd.load({"LOG_STDERR": "debug, !~^Health"})
    assert not allows(config, "stderr", Rec("app", Level.INFO, message="Health check"))


def test_the_suffix_is_exported_as_a_quoted_pattern_item() -> None:
    expanded = clogd.load({"LOG_STDERR": 'info/a"b'}).export_env().expanded()
    assert expanded["LOG_STDERR"] == 'info, ~"a\\"b"'


def test_native_regexes_are_linted_not_refused() -> None:
    config = clogd.load(
        {"LOG_STDERR": 'info, !~"[a&&b]", app{path=~"^/[a~~z]"}=debug, !~"plain"'}, regex=Dialect.NATIVE
    )
    assert config.diagnostics() == []
    assert [(d.code, d.text) for d in config.lint()] == [
        (DiagnosticCode.NONPORTABLE_REGEX, "[a&&b]"),
        (DiagnosticCode.NONPORTABLE_REGEX, "^/[a~~z]"),
    ]


def test_portable_refuses_what_native_lints() -> None:
    with pytest.raises(ConfigError) as e:
        clogd.load({"LOG_STDERR": 'info, !~"[a&&b]"'})
    assert e.value.diagnostics[0].code is DiagnosticCode.INVALID_REGEX
