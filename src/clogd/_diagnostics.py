"""Diagnostics: the spec's normative codes and the findings of one load."""

from __future__ import annotations

import enum
from dataclasses import dataclass


class DiagnosticCode(enum.StrEnum):
    """One of the spec's normative codes: E_ for errors, W_ for warnings."""

    UNBALANCED = "E_UNBALANCED"
    MISSING_SEPARATOR = "E_MISSING_SEPARATOR"
    UNKNOWN_LEVEL = "E_UNKNOWN_LEVEL"
    INVALID_LEVEL_RANGE = "E_INVALID_LEVEL_RANGE"
    INVALID_ITEM = "E_INVALID_ITEM"
    EMPTY_NAME = "E_EMPTY_NAME"
    UNKNOWN_GROUP = "E_UNKNOWN_GROUP"
    RECURSIVE_GROUP = "E_RECURSIVE_GROUP"
    VETO_IN_GROUP = "E_VETO_IN_GROUP"
    INVALID_FIELD_BLOCK = "E_INVALID_FIELD_BLOCK"
    INVALID_FIELD_FILTER = "E_INVALID_FIELD_FILTER"
    INVALID_REGEX = "E_INVALID_REGEX"
    SECTION_NO_KEY = "E_SECTION_NO_KEY"
    SECTION_EMPTY_KEY = "E_SECTION_EMPTY_KEY"
    SECTION_MIXED_KEYS = "E_SECTION_MIXED_KEYS"
    RESERVED_SINK = "E_RESERVED_SINK"
    INVALID_NAME = "E_INVALID_NAME"
    UNSUPPORTED = "E_UNSUPPORTED"
    UNKNOWN_SINK = "W_UNKNOWN_SINK"
    UNKNOWN_VARIABLE = "W_UNKNOWN_VARIABLE"
    NONPORTABLE_REGEX = "W_NONPORTABLE_REGEX"

    @property
    def is_error(self) -> bool:
        """Whether the code is an error (E_) rather than a warning (W_)."""
        return self.value.startswith("E_")


@dataclass(frozen=True)
class Diagnostic:
    """One finding about a configuration."""

    code: DiagnosticCode
    variable: str  #: the variable it was found in, such as LOG_STDERR
    text: str  #: the offending text
    message: str  #: what is wrong, in words; implementation-defined

    @property
    def is_error(self) -> bool:
        """Whether this is an error (E_) rather than a warning (W_)."""
        return self.code.is_error

    def __str__(self) -> str:
        return f"{self.code} in {self.variable}: {self.message} ({self.text})"


class ConfigError(ValueError):
    """A refused configuration: load() raises it with OnError.THROW when there is an E_ diagnostic.

    It holds every diagnostic, warnings included.
    """

    def __init__(self, diagnostics: list[Diagnostic]) -> None:
        self.diagnostics = diagnostics
        errors = sum(1 for d in diagnostics if d.is_error)
        lines = [f"the logging configuration has {errors} error{'' if errors == 1 else 's'}:"]
        lines += [f"- {d}" for d in diagnostics]
        super().__init__("\n".join(lines))


class Diagnostics:
    """The findings of one load, deduplicated: a shared directive is parsed once per sink."""

    __slots__ = ("_seen", "items", "lint")

    def __init__(self) -> None:
        self.items: list[Diagnostic] = []
        self.lint: list[Diagnostic] = []  # lint-only findings: Config.lint(), never Config.diagnostics()
        self._seen: set[tuple[str, str, str]] = set()

    def add(self, code: DiagnosticCode, variable: str, text: str, message: str) -> None:
        key = (code.value, variable, text)
        if key not in self._seen:
            self._seen.add(key)
            self.items.append(Diagnostic(code, variable, text, message))

    def add_lint(self, code: DiagnosticCode, variable: str, text: str, message: str) -> None:
        """A finding for Config.lint() only, such as W_NONPORTABLE_REGEX."""
        if not any(x.code == code and x.variable == variable and x.text == text for x in self.lint):
            self.lint.append(Diagnostic(code, variable, text, message))
