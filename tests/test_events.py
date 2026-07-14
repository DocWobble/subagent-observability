from __future__ import annotations

import pytest

from subagent_observability.events import (
    EVENT_TYPES,
    Event,
    normalize_event,
)


def test_normalize_event_assigns_all_required_fields():
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type="stdout",
        source="process",
        payload="hello world",
    )
    assert event.session_id == "sess-1"
    assert event.sequence_number == 1
    assert event.event_type == "stdout"
    assert event.source == "process"
    assert event.payload == "hello world"
    assert event.timestamp is not None
    assert event.metadata == {}
    assert event.truncated is False


def test_normalize_event_rejects_unknown_event_type():
    with pytest.raises(ValueError, match="unknown event_type"):
        normalize_event(
            session_id="sess-1",
            sequence_number=1,
            event_type="not_a_real_type",
            source="process",
            payload="x",
        )


@pytest.mark.parametrize("event_type", sorted(EVENT_TYPES))
def test_all_documented_event_types_are_accepted(event_type):
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type=event_type,
        source="test",
        payload="x",
    )
    assert event.event_type == event_type


def test_normalize_event_truncates_oversized_payload():
    big_payload = "a" * 100
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type="stdout",
        source="process",
        payload=big_payload,
        max_payload_bytes=10,
    )
    assert len(event.payload.encode("utf-8")) <= 10
    assert event.truncated is True


def test_normalize_event_does_not_mark_truncated_when_under_limit():
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type="stdout",
        source="process",
        payload="short",
        max_payload_bytes=1000,
    )
    assert event.truncated is False


def test_normalize_event_preserves_explicit_timestamp():
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type="stdout",
        source="process",
        payload="x",
        timestamp="2026-07-13T00:00:00Z",
    )
    assert event.timestamp == "2026-07-13T00:00:00Z"


def test_normalize_event_carries_metadata():
    event = normalize_event(
        session_id="sess-1",
        sequence_number=1,
        event_type="tool_call",
        source="claude_hook",
        payload="Read file.py",
        metadata={"tool_name": "Read"},
    )
    assert event.metadata == {"tool_name": "Read"}


def test_event_to_dict_round_trip():
    event = normalize_event(
        session_id="sess-1",
        sequence_number=3,
        event_type="error",
        source="process",
        payload="boom",
    )
    d = event.to_dict()
    assert d["session_id"] == "sess-1"
    assert d["sequence_number"] == 3
    assert d["event_type"] == "error"
    assert d["payload"] == "boom"
    assert "timestamp" in d
    assert "truncated" in d


def test_normalize_event_rejects_non_positive_sequence_number():
    with pytest.raises(ValueError, match="sequence_number"):
        normalize_event(
            session_id="sess-1",
            sequence_number=0,
            event_type="stdout",
            source="process",
            payload="x",
        )
