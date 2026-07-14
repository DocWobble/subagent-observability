from __future__ import annotations

from subagent_observability.adapters.claude_hooks import (
    HOOK_EVENTS,
    adapter_metadata,
    hook_command,
    settings_json_snippet,
)


def test_hook_events_include_both_subagent_lifecycle_events():
    assert "SubagentStart" in HOOK_EVENTS
    assert "SubagentStop" in HOOK_EVENTS


def test_hook_command_invokes_hook_capture_module():
    cmd = hook_command()
    assert cmd[-2:] == ["-m", "subagent_observability.hook_capture"]


def test_settings_json_snippet_covers_all_declared_hook_events():
    snippet = settings_json_snippet()
    assert set(snippet.keys()) == set(HOOK_EVENTS)
    for event_name, matchers in snippet.items():
        assert isinstance(matchers, list)
        assert matchers[0]["hooks"][0]["type"] == "command"
        assert "subagent_observability.hook_capture" in matchers[0]["hooks"][0]["command"]


def test_adapter_metadata_declares_provider_hook_integration():
    meta = adapter_metadata()
    assert meta["adapter_type"] == "claude_code_hook"
    assert meta["integration_kind"] == "provider_hook"
    assert meta["capabilities"]["capture_tool_events"] is True
    assert meta["capabilities"]["capture_stdout"] is False
    assert meta["capabilities"]["receive_intervention"] is False
