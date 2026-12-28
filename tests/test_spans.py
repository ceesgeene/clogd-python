from __future__ import annotations

import clogd
from clogd import MISSING, Level, Span, SpanList

from records import SpanRec, allows, rec


def test_field_and_span_blocks_are_anded() -> None:
    config = clogd.load({"LOG_STDERR": "warning, app[request{user=5}]{action=save}=debug"})
    both = SpanRec("app", Level.DEBUG, Span("request", {"user": 5})).field_value("action", "save")
    no_span = rec("app", Level.DEBUG).field_value("action", "save")
    other_user = SpanRec("app", Level.DEBUG, Span("request", {"user": "6"})).field_value("action", "save")
    assert allows(config, "stderr", both)
    assert not allows(config, "stderr", no_span)
    assert not allows(config, "stderr", other_user)


def test_repeated_span_names_keep_their_own_fields() -> None:
    config = clogd.load({"LOG_STDERR": "warning, [request{user=5}]=debug"})
    record = SpanRec("app", Level.DEBUG, Span("request", {"user": "6"}), Span("request", {"user": "5"}))
    assert allows(config, "stderr", record)


def test_a_span_list() -> None:
    spans = SpanList([Span("outer", {"http": {"status": 500}}), Span("inner")])
    assert spans.names() == ["outer", "inner"]
    assert spans.field(0, "http.status") == 500
    assert spans.field(1, "x") is MISSING
    assert spans.field(2, "x") is MISSING
    assert isinstance(SpanRec("a", 1), clogd.HasSpans)
