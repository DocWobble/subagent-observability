from __future__ import annotations

import threading

import pytest

from subagent_observability.store import EventStore, RetentionConfig


@pytest.fixture
def store(tmp_path):
    s = EventStore(tmp_path / "e.db", retention=RetentionConfig(max_events=10_000, max_bytes=10_000_000, max_event_size=4096))
    s.start_session("s1", agent_type="codex", adapter_type="process_wrapper")
    return s


def test_concurrent_appends_from_multiple_threads_never_collide_or_drop(store):
    errors: list[Exception] = []

    def worker(source: str, count: int) -> None:
        for i in range(count):
            try:
                store.append("s1", "stdout", source, f"{source}-{i}")
            except Exception as exc:  # pragma: no cover - failure path under test
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"t{n}", 50)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert errors == []
    status = store.status("s1")
    assert status["events_seen"] == 200
    assert status["events_retained"] == 200
    assert status["events_dropped"] == 0

    events = store.events("s1", limit=200)
    sequence_numbers = [e.sequence_number for e in events]
    assert sequence_numbers == list(range(1, 201))
    assert len(set(sequence_numbers)) == 200
