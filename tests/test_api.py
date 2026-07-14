from __future__ import annotations

import pytest

from subagent_observability import api
from subagent_observability.store import EventStore, RetentionConfig, SessionNotFoundError


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "e.db", retention=RetentionConfig(max_events=3, max_bytes=100000, max_event_size=1000))
    s.start_session("s1", agent_type="codex", adapter_type="process_wrapper")
    for i in range(5):
        s.append("s1", "stdout", "process", f"line {i}")
    return s


def test_tail_returns_bounded_response_shape(store):
    result = api.tail(store, "s1", 2)
    assert result["session_id"] == "s1"
    assert result["requested"] == 2
    assert result["returned"] == 2
    assert len(result["events"]) == 2
    assert result["events"][0]["payload"] == "line 3"
    assert result["events"][1]["payload"] == "line 4"


def test_tail_reports_history_truncated_when_events_were_dropped(store):
    # max_events=3, we appended 5 -> 2 dropped
    result = api.tail(store, "s1", 10)
    assert result["returned"] == 3
    assert result["history_truncated"] is True


def test_tail_unknown_session_raises(store):
    with pytest.raises(SessionNotFoundError):
        api.tail(store, "ghost", 5)


def test_status_returns_session_dict(store):
    result = api.status(store, "s1")
    assert result["session_id"] == "s1"
    assert result["events_seen"] == 5


def test_events_returns_bounded_response_shape(store):
    result = api.events(store, "s1", event_type="stdout")
    assert result["session_id"] == "s1"
    assert result["returned"] == len(result["events"])
    assert all(e["event_type"] == "stdout" for e in result["events"])


def test_events_ordering_is_deterministic(store):
    result = api.events(store, "s1")
    sequence_numbers = [e["sequence_number"] for e in result["events"]]
    assert sequence_numbers == sorted(sequence_numbers)


def test_list_sessions_returns_all(store):
    store.start_session("s2", agent_type="codex", adapter_type="process_wrapper")
    result = api.list_sessions(store)
    assert result["returned"] == 2
    ids = {s["session_id"] for s in result["sessions"]}
    assert ids == {"s1", "s2"}
