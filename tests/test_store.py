from __future__ import annotations

import pytest

from subagent_observability.store import (
    EventStore,
    RetentionConfig,
    SessionAlreadyExistsError,
    SessionNotFoundError,
)


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "events.db"
    return EventStore(db_path, retention=RetentionConfig(max_events=5, max_bytes=10_000, max_event_size=1000))


def start(store, session_id="s1", **kw):
    defaults = dict(agent_type="codex", agent_version="1.0", task_id="t1", host_id="h1", adapter_type="process_wrapper")
    defaults.update(kw)
    return store.start_session(session_id, **defaults)


def test_start_and_status_returns_session_metadata(store):
    start(store)
    status = store.status("s1")
    assert status["session_id"] == "s1"
    assert status["agent_type"] == "codex"
    assert status["adapter_type"] == "process_wrapper"
    assert status["end_time"] is None
    assert status["events_seen"] == 0
    assert status["events_retained"] == 0
    assert status["events_dropped"] == 0


def test_append_assigns_monotonic_sequence_numbers(store):
    start(store)
    e1 = store.append("s1", "stdout", "process", "line one")
    e2 = store.append("s1", "stdout", "process", "line two")
    e3 = store.append("s1", "stdout", "process", "line three")
    assert [e1.sequence_number, e2.sequence_number, e3.sequence_number] == [1, 2, 3]


def test_append_to_unknown_session_raises(store):
    with pytest.raises(SessionNotFoundError):
        store.append("ghost", "stdout", "process", "x")


def test_status_of_unknown_session_raises(store):
    with pytest.raises(SessionNotFoundError):
        store.status("ghost")


def test_tail_of_unknown_session_raises(store):
    with pytest.raises(SessionNotFoundError):
        store.tail("ghost", 5)


def test_tail_returns_most_recent_n_in_chronological_order(store):
    start(store)
    for i in range(5):
        store.append("s1", "stdout", "process", f"line {i}")
    tailed = store.tail("s1", 2)
    assert [e.payload for e in tailed] == ["line 3", "line 4"]


def test_tail_requested_more_than_available_returns_all_available(store):
    start(store)
    store.append("s1", "stdout", "process", "only one")
    tailed = store.tail("s1", 50)
    assert len(tailed) == 1
    assert len(tailed) <= 50


def test_events_filter_by_event_type(store):
    start(store)
    store.append("s1", "stdout", "process", "out")
    store.append("s1", "stderr", "process", "err")
    store.append("s1", "stdout", "process", "out2")
    results = store.events("s1", event_type="stderr")
    assert len(results) == 1
    assert results[0].event_type == "stderr"


def test_events_hard_query_limit_enforced(store):
    start(store)
    for i in range(5):
        store.append("s1", "stdout", "process", f"line {i}")
    results = store.events("s1", limit=10_000_000)
    assert len(results) <= store.max_query_events


def test_bounded_retention_by_max_events_drops_oldest(store):
    start(store)  # retention configured with max_events=5
    for i in range(8):
        store.append("s1", "stdout", "process", f"line {i}")
    status = store.status("s1")
    assert status["events_seen"] == 8
    assert status["events_retained"] == 5
    assert status["events_dropped"] == 3
    tailed = store.tail("s1", 5)
    assert [e.payload for e in tailed] == ["line 3", "line 4", "line 5", "line 6", "line 7"]


def test_bounded_retention_by_max_bytes_drops_oldest(tmp_path):
    store = EventStore(tmp_path / "e.db", retention=RetentionConfig(max_events=1000, max_bytes=30, max_event_size=1000))
    start(store)
    for i in range(10):
        store.append("s1", "stdout", "process", "x" * 10)
    status = store.status("s1")
    assert status["bytes_retained"] <= 30
    assert status["events_dropped"] > 0


def test_event_payload_truncated_when_exceeds_max_event_size(tmp_path):
    store = EventStore(tmp_path / "e.db", retention=RetentionConfig(max_events=100, max_bytes=1_000_000, max_event_size=5))
    start(store)
    event = store.append("s1", "stdout", "process", "0123456789")
    assert event.truncated is True
    assert len(event.payload.encode("utf-8")) <= 5


def test_end_session_sets_end_time(store):
    start(store)
    store.end_session("s1")
    status = store.status("s1")
    assert status["end_time"] is not None


def test_end_session_unknown_raises(store):
    with pytest.raises(SessionNotFoundError):
        store.end_session("ghost")


def test_list_sessions_returns_summaries(store):
    start(store, session_id="s1")
    start(store, session_id="s2")
    store.append("s1", "stdout", "process", "x")
    sessions = store.list_sessions()
    ids = {s["session_id"] for s in sessions}
    assert ids == {"s1", "s2"}


def test_start_session_idempotent_same_adapter(store):
    start(store)
    start(store)  # should not raise
    status = store.status("s1")
    assert status["session_id"] == "s1"


def test_start_session_mismatched_adapter_raises(store):
    start(store, adapter_type="process_wrapper")
    with pytest.raises(SessionAlreadyExistsError):
        start(store, adapter_type="claude_hook")


def test_status_reports_history_truncated_flag(store):
    start(store)
    for i in range(8):
        store.append("s1", "stdout", "process", f"line {i}")
    status = store.status("s1")
    assert status["history_truncated"] is True


def test_status_history_truncated_false_when_nothing_dropped(store):
    start(store)
    store.append("s1", "stdout", "process", "only")
    status = store.status("s1")
    assert status["history_truncated"] is False
