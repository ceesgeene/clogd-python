from __future__ import annotations

from decimal import Decimal

import pytest

import clogd
from clogd import MISSING, Level
from clogd._fields import field_text

from records import rec, stderr


def test_a_condition_rule_or_veto_needs_the_record() -> None:
    assert stderr(clogd.load({"LOG_STDERR": "warning, app{uid=1}=debug"})).needs_record()
    f = stderr(clogd.load({"LOG_STDERR": "warning, !app{uid=1}"}))
    assert f.needs_record()
    assert not f.allows(rec("app", Level.ERROR).field_value("uid", "1"))
    assert f.allows(rec("app", Level.ERROR).field_value("uid", "2"))


def test_may_allow_joins_the_ranges_of_condition_rules() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "error, app{uid=1}=debug"}))
    assert f.may_allow(5, "app")
    assert not f.may_allow(5, "php")
    assert f.allows(rec("app", Level.DEBUG).field_value("uid", "1"))
    assert not f.allows(rec("app", Level.DEBUG).field_value("uid", "2"))


def test_field_values_of_python_types() -> None:
    f = stderr(clogd.load({"LOG_STDERR": "off, app{status>=500, ok=false, user.id=7, ratio=0.5}=debug"}))
    record = (
        rec("app", Level.DEBUG)
        .field_value("status", 503)
        .field_value("ok", False)
        .field_value("user", {"id": 7})
        .field_value("ratio", Decimal("0.50"))
    )
    assert f.allows(record)
    record.field_value("status", [503])  # a list is no value
    assert not f.allows(record)


@pytest.mark.parametrize(
    ("value", "want"),
    [
        ("a", "a"),
        (True, "true"),
        (42, "42"),
        (-7, "-7"),
        (2.0, "2"),
        (0.5, "0.5"),
        (1e-07, "0.0000001"),
        (1e20, "100000000000000000000"),
        (-0.0, "0"),
        (Decimal("2.50"), "2.5"),
        (float("inf"), "+Inf"),
        ([1], ""),
        (None, ""),
        (MISSING, ""),
    ],
)
def test_field_text(value: object, want: str) -> None:
    assert field_text(value) == want
