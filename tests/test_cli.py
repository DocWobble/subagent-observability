from __future__ import annotations

import io
import json

import pytest

from subagent_observability import cli
from subagent_observability.store import EventStore, RetentionConfig


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "e.db"


def seed(db_path, session_id="s1", n=5, max_events=1000):
    store = EventStore(db_path, retention=RetentionConfig(max_events=max_events, max_bytes=10_000_000, max_event_size=4096))
    store.start_session(session_id, agent_type="codex", adapter_type="process_wrapper")
    for i in range(n):
        store.append(session_id, "stdout", "process", f"line {i}")
    return store


def run(argv, db_path):
    out = io.StringIO()
    err = io.StringIO()
    exit_code = cli.main(["--db-path", str(db_path), *argv], stdout=out, stderr=err)
    return exit_code, out.getvalue(), err.getvalue()


def test_list_with_no_sessions_reports_empty(db_path):
    EventStore(db_path)  # initialize empty store
    exit_code, out, err = run(["list"], db_path)
    assert exit_code == 0
    assert "no sessions" in out.lower()


def test_list_json_output(db_path):
    seed(db_path)
    exit_code, out, err = run(["list", "--json"], db_path)
    assert exit_code == 0
    data = json.loads(out)
    assert data["returned"] == 1
    assert data["sessions"][0]["session_id"] == "s1"


def test_status_unknown_session_nonzero_exit_and_clear_message(db_path):
    EventStore(db_path)
    exit_code, out, err = run(["status", "ghost"], db_path)
    assert exit_code != 0
    assert "ghost" in err.lower()
    assert "not found" in err.lower()


def test_status_known_session_text_output(db_path):
    seed(db_path)
    exit_code, out, err = run(["status", "s1"], db_path)
    assert exit_code == 0
    assert "s1" in out
    assert "events_retained" in out


def test_tail_lines_flag_bounds_output(db_path):
    seed(db_path, n=5)
    exit_code, out, err = run(["tail", "s1", "--lines", "2"], db_path)
    assert exit_code == 0
    lines = [l for l in out.splitlines() if l.strip()]
    assert len(lines) == 2
    assert "line 3" in lines[0]
    assert "line 4" in lines[1]


def test_tail_json_matches_api_shape(db_path):
    seed(db_path, n=3)
    exit_code, out, err = run(["tail", "s1", "--lines", "2", "--json"], db_path)
    data = json.loads(out)
    assert data["session_id"] == "s1"
    assert data["requested"] == 2
    assert data["returned"] == 2
    assert len(data["events"]) == 2


def test_tail_reports_history_truncated_when_dropped(db_path):
    seed(db_path, n=8, max_events=3)
    exit_code, out, err = run(["tail", "s1", "--lines", "10", "--json"], db_path)
    data = json.loads(out)
    assert data["returned"] == 3
    assert data["history_truncated"] is True


def test_events_filter_by_type(db_path):
    store = EventStore(db_path, retention=RetentionConfig())
    store.start_session("s1", agent_type="codex", adapter_type="process_wrapper")
    store.append("s1", "stdout", "process", "out")
    store.append("s1", "stderr", "process", "err")
    exit_code, out, err = run(["events", "s1", "--type", "stderr", "--json"], db_path)
    data = json.loads(out)
    assert data["returned"] == 1
    assert data["events"][0]["event_type"] == "stderr"


def test_events_unknown_session_nonzero_exit(db_path):
    EventStore(db_path)
    exit_code, out, err = run(["events", "ghost"], db_path)
    assert exit_code != 0
    assert "not found" in err.lower()
