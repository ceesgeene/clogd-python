"""The shared conformance vectors, from the clogd-spec package; CLOGD_VECTORS points the runner at a
directory of vector files instead, such as a spec checkout's conformance/vectors."""

from __future__ import annotations

import json
import os
import pathlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pytest

import clogd
from clogd import MISSING, ConfigError, Diagnostic, OnError, Profile, Span, SpanList


def _vector_files() -> dict[str, str]:
    directory = os.environ.get("CLOGD_VECTORS")
    if directory:
        files = {p.name: p.read_text(encoding="utf-8") for p in sorted(pathlib.Path(directory).glob("*.json"))}
        if not files:
            raise RuntimeError(f"CLOGD_VECTORS={directory} holds no vector files")
        return files
    import clogd_spec  # noqa: PLC0415 - only needed without CLOGD_VECTORS

    vectors: dict[str, str] = clogd_spec.vectors()
    return vectors


def _vectors() -> list[Any]:
    out = []
    for name, text in _vector_files().items():
        for vector in json.loads(text):
            out.append(pytest.param(vector, id=f"{name}: {vector['name']}"))
    return out


@dataclass
class VectorRecord:
    """A record from a vector case. Fields named "message" or "template" are ordinary fields."""

    _channel: str
    _level: int
    _message: str
    _template: str | None
    _fields: Mapping[str, object]
    _spans: SpanList

    def channel(self) -> str:
        return self._channel

    def level(self) -> int:
        return self._level

    def message(self) -> str:
        return self._message

    def template(self) -> str | None:
        return self._template

    def field(self, path: str) -> object:
        return clogd.dig(self._fields, path)

    def spans(self) -> SpanList:
        return self._spans


def _profiles(vector: Mapping[str, Any]) -> list[Profile] | None:
    """The profiles to load a vector with; None when this build cannot run it."""
    names = [vector.get("profile") or "core", *vector.get("implements", [])]
    if not all(Profile(n).implemented for n in names):
        return None
    if "implements" in vector:
        return [Profile(n) for n in vector["implements"]]
    return [p for p in Profile if p.implemented]


def _load(
    vector: Mapping[str, Any], env: Mapping[str, str], profiles: list[Profile], mode: OnError
) -> tuple[clogd.Config | None, list[Diagnostic]]:
    try:
        config = clogd.load(
            env,
            context=vector.get("context"),
            separator=vector.get("separator", ""),
            profiles=profiles,
            regex=clogd.Dialect.NATIVE if vector.get("regex") == "native" else clogd.Dialect.PORTABLE,
            on_error=mode,
        )
    except ConfigError as e:
        return None, e.diagnostics
    return config, config.diagnostics()


def _codes(diagnostics: list[Diagnostic]) -> list[str]:
    return [d.code.value for d in diagnostics]


def _check_cases(vector: Mapping[str, Any], config: clogd.Config, label: str, failures: list[str]) -> None:
    levels = clogd.Levels()
    for i, case in enumerate(vector.get("cases", [])):
        severity = levels.severity(case["level"])
        assert severity is not None, case["level"]
        record = VectorRecord(
            case["channel"],
            severity,
            case.get("message", ""),
            case.get("template"),
            case.get("fields", {}),
            SpanList(Span(s["name"], s.get("fields", {})) for s in case.get("spans", [])),
        )
        f = config.filter(vector.get("sink", ""))
        allowed = f is not None and not f.is_off() and f.allows(record)
        if allowed != case["expect"]:
            failures.append(f"{label}case {i}: expected {case['expect']}, got {allowed}: {case}")


def _check(vector: Mapping[str, Any], profiles: list[Profile], failures: list[str]) -> None:
    """Compares the diagnostics, active sinks, effective directives and cases."""
    config, diagnostics = _load(vector, vector.get("env", {}), profiles, _mode(vector))
    if "diagnostics" in vector and _codes(diagnostics) != vector["diagnostics"]:
        failures.append(f"diagnostics: expected {vector['diagnostics']}, got {_codes(diagnostics)}")
    if config is None:
        if any(k in vector for k in ("sinks", "effective", "cases")):
            failures.append("refused, but the vector has sinks, effective or cases")
        return
    if "sinks" in vector and config.sinks() != vector["sinks"]:
        failures.append(f"active sinks: expected {vector['sinks']}, got {config.sinks()}")
    if "effective" in vector:
        got = ", ".join(d.directive for d in config.effective(vector.get("sink", "")))
        if got != vector["effective"]:
            failures.append(f"effective directives: expected {vector['effective']!r}, got {got!r}")
    _check_cases(vector, config, "", failures)


def _check_round_trip(vector: Mapping[str, Any], profiles: list[Profile], failures: list[str]) -> None:
    """Loads each export form again: the same configuration, with the same diagnostics.

    Expanded and compact are written from what was parsed, so a LOG section without a usable key and
    an invalid LOG_LEVEL leave no diagnostic behind there.
    """
    mode = _mode(vector)
    config, diagnostics = _load(vector, vector.get("env", {}), profiles, mode)
    # A refused configuration is exported from the same variables loaded with DROP.
    source = config if config is not None else _load(vector, vector.get("env", {}), profiles, OnError.DROP)[0]
    if source is None:
        failures.append("round trip: not even loaded with DROP")
        return
    export = source.export_env()
    for form, env in (
        ("effective", export.effective()),
        ("expanded", export.expanded()),
        ("compact", export.compact()),
    ):
        kept = [
            d
            for d in diagnostics
            if form == "effective" or (not d.code.startswith("E_SECTION_") and not d.variable.endswith("LEVEL"))
        ]
        again, again_diagnostics = _load(vector, env, profiles, mode)
        if _codes(kept) != _codes(again_diagnostics):
            failures.append(f"{form}: diagnostics: expected {_codes(kept)}, got {_codes(again_diagnostics)} from {env}")
        refused = mode is OnError.THROW and any(d.is_error for d in kept)
        if refused != (again is None):
            failures.append(f"{form}: refused: expected {refused}, got {again is None}")
        if config is not None and again is not None:
            if config.sinks() != again.sinks():
                failures.append(f"{form}: active sinks: expected {config.sinks()}, got {again.sinks()}")
            _check_cases(vector, again, f"{form}: ", failures)


def _mode(vector: Mapping[str, Any]) -> OnError:
    return OnError(vector.get("on_error", "throw"))


@pytest.mark.parametrize("vector", _vectors())
def test_vector(vector: Mapping[str, Any]) -> None:
    profiles = _profiles(vector)
    if profiles is None:
        pytest.skip("needs a profile this build does not implement")
    failures: list[str] = []
    _check(vector, profiles, failures)
    _check_round_trip(vector, profiles, failures)
    assert not failures, "\n".join(failures)


def test_missing_is_falsy_and_named() -> None:
    assert not MISSING
    assert repr(MISSING) == "MISSING"
