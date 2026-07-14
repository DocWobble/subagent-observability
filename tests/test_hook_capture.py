from __future__ import annotations

import io
import json

import pytest

from subagent_observability.hook_capture import ingest_hook_event, main
from subagent_observability.store import EventStore, RetentionConfig, SessionNotFoundError


@pytest.fixture
def store(tmp_path):
    return EventStore(tmp_path / "e.db", retention=RetentionConfig())


def test_ingest_creates_session_lazily_on_first_pre_tool_use_event(store):
    payload = {
        "session_id": "claude-abc123",
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "foo.py"},
        "cwd": "/repo",
    }
    event = ingest_hook_event(store, payload)
    assert event.event_type == "tool_call"
    assert "Read" in event.payload
    status = store.status("claude-abc123")
    assert status["agent_type"] == "claude_code"
    assert status["adapter_type"] == "claude_code_hook"


def test_ingest_session_start_event(store):
    payload = {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "session_start"
    assert event.payload == "startup"


def test_ingest_post_tool_use_event_maps_to_tool_result(store):
    payload = {
        "session_id": "s1",
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "tool_response": {"output": "file.txt"},
    }
    event = ingest_hook_event(store, payload)
    assert event.event_type == "tool_result"
    assert "Bash" in event.payload
    assert event.metadata["tool_name"] == "Bash"


def test_ingest_user_prompt_submit_maps_to_progress(store):
    payload = {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "fix the bug"}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "progress"
    assert event.payload == "fix the bug"
    assert event.source == "user"


def test_ingest_stop_event(store):
    payload = {"session_id": "s1", "hook_event_name": "Stop", "stop_hook_active": False}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "progress"
    assert event.metadata["hook_event_name"] == "Stop"


def test_ingest_notification_maps_to_warning(store):
    payload = {"session_id": "s1", "hook_event_name": "Notification", "message": "waiting for input"}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "warning"
    assert event.payload == "waiting for input"


def test_ingest_session_end_event_ends_session(store):
    ingest_hook_event(store, {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"})
    ingest_hook_event(store, {"session_id": "s1", "hook_event_name": "SessionEnd", "reason": "exit"})
    status = store.status("s1")
    assert status["end_time"] is not None


def test_ingest_missing_session_id_raises_value_error(store):
    with pytest.raises(ValueError, match="session_id"):
        ingest_hook_event(store, {"hook_event_name": "Stop"})


def test_ingest_subagent_start_is_explicitly_mapped_not_a_fallback(store):
    payload = {"session_id": "s1", "hook_event_name": "SubagentStart"}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "progress"
    assert event.metadata["hook_event_name"] == "SubagentStart"


def test_ingest_unknown_hook_event_name_falls_back_to_progress(store):
    payload = {"session_id": "s1", "hook_event_name": "SomeFutureHookType", "foo": "bar"}
    event = ingest_hook_event(store, payload)
    assert event.event_type == "progress"
    assert event.metadata["hook_event_name"] == "SomeFutureHookType"


def test_main_reads_stdin_json_and_appends_event(tmp_path):
    db_path = tmp_path / "e.db"
    payload = {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"}
    stdin = io.StringIO(json.dumps(payload))
    exit_code = main(stdin=stdin, db_path=db_path)
    assert exit_code == 0
    store = EventStore(db_path)
    status = store.status("s1")
    assert status["events_retained"] == 1


def test_main_exits_zero_and_never_raises_on_malformed_json(tmp_path):
    db_path = tmp_path / "e.db"
    stdin = io.StringIO("not valid json{{{")
    exit_code = main(stdin=stdin, db_path=db_path)
    assert exit_code == 0


def test_main_exits_zero_when_store_is_unavailable(tmp_path):
    unwritable = tmp_path / "no" / "such" / "parent-is-a-file"
    (tmp_path / "no").write_text("blocking file where a directory is expected")
    stdin = io.StringIO(json.dumps({"session_id": "s1", "hook_event_name": "Stop"}))
    exit_code = main(stdin=stdin, db_path=unwritable / "events.db")
    assert exit_code == 0
