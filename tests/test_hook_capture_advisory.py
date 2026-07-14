from __future__ import annotations

import io
import json

from subagent_observability.hook_capture import advisory_for, main
from subagent_observability.store import EventStore


def test_advisory_for_agent_tool_pre_tool_use_returns_a_message():
    body = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent"}
    message = advisory_for(body)
    assert message is not None
    assert "agentctl" in message
    assert "snapshot" in message.lower()


def test_advisory_message_states_the_prohibition_on_direct_access():
    body = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent"}
    message = advisory_for(body)
    lowered = message.lower()
    assert "not permitted" in lowered or "prohibited" in lowered
    assert "stream" in lowered


def test_advisory_for_non_agent_tool_pre_tool_use_returns_none():
    body = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Read"}
    assert advisory_for(body) is None


def test_advisory_for_other_hook_events_returns_none():
    body = {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"}
    assert advisory_for(body) is None


def test_advisory_for_post_tool_use_on_agent_returns_none():
    # advisory fires on spawn (PreToolUse), not on completion
    body = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Agent"}
    assert advisory_for(body) is None


def test_main_prints_hook_specific_output_for_agent_spawn(tmp_path):
    db_path = tmp_path / "e.db"
    payload = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {}}
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    exit_code = main(stdin=stdin, stdout=stdout, db_path=db_path)
    assert exit_code == 0
    output = json.loads(stdout.getvalue())
    hook_output = output["hookSpecificOutput"]
    assert hook_output["hookEventName"] == "PreToolUse"
    assert hook_output["permissionDecision"] == "allow"
    assert "agentctl" in hook_output["additionalContext"]

    store = EventStore(db_path)
    status = store.status("s1")
    assert status["events_retained"] == 1  # event capture still happens


def test_main_prints_nothing_for_non_agent_tool(tmp_path):
    db_path = tmp_path / "e.db"
    payload = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {}}
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    exit_code = main(stdin=stdin, stdout=stdout, db_path=db_path)
    assert exit_code == 0
    assert stdout.getvalue() == ""


def test_main_never_denies_or_blocks_the_agent_spawn(tmp_path):
    db_path = tmp_path / "e.db"
    payload = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {}}
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    main(stdin=stdin, stdout=stdout, db_path=db_path)
    output = json.loads(stdout.getvalue())
    assert output["hookSpecificOutput"]["permissionDecision"] == "allow"
