from __future__ import annotations

import pytest

from clogd import Level, Levels
from clogd._levels import ceiling
from clogd._names import env_name, name_key, valid_name


def test_names() -> None:
    assert name_key(" My-Sink ") == "my_sink"
    assert env_name("my-sink") == "MY_SINK"


@pytest.mark.parametrize(
    ("name", "want"), [("my_sink2", True), ("my__sink", False), ("_sink", False), ("sink_", False), ("2sink", False)]
)
def test_valid_name(name: str, want: bool) -> None:
    assert valid_name(name) is want


def test_levels() -> None:
    levels = Levels({"verbose": 7})
    for name, want in {"Warn": 13, "FATAL": 21, "verbose": 7, "all": 1, "none": 25}.items():
        assert levels.severity(name) == want
    assert levels.severity("loud") is None
    assert levels.name(14) == "warning"
    assert ceiling(13) == 17
    assert Levels().severity("debug") == 5


@pytest.mark.parametrize("bad", [{"info": 9}, {"2x": 5}, {"loud": 30}, {"loud": True}])
def test_invalid_custom_levels(bad: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="level"):
        Levels(bad)


def test_level() -> None:
    assert Level.from_name("WARN") is Level.WARNING
    assert Level.from_name("loud") is None
    assert Level.band(14) is Level.WARNING
    assert Level.band(99) is Level.OFF
    assert Level.band(-3) is Level.TRACE
    assert str(Level.EMERGENCY) == "emergency"
