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


def test_hook_command_uses_bare_python3_not_an_absolute_interpreter_path():
    # sys.executable (e.g. a venv path, or an interpreter only present on the
    # generating machine) would break in a fresh clone / cloud sandbox / CI
    # runner. Rely on PATH instead -- the runtime is stdlib-only so any
    # python3 works.
    cmd = hook_command()
    assert cmd[0] == "python3"


def test_settings_json_snippet_covers_all_declared_hook_events():
    snippet = settings_json_snippet()
    assert set(snippet.keys()) == set(HOOK_EVENTS)
    for event_name, matchers in snippet.items():
        assert isinstance(matchers, list)
        assert matchers[0]["hooks"][0]["type"] == "command"
        assert "subagent_observability.hook_capture" in matchers[0]["hooks"][0]["command"]


def test_settings_json_snippet_uses_project_relative_portable_path():
    # Must not bake in an absolute path from the generating machine -- that
    # breaks in a fresh clone, a GitHub-hosted cloud sandbox, or CI, where
    # the repo root lives somewhere else entirely.
    snippet = settings_json_snippet()
    command = snippet["PreToolUse"][0]["hooks"][0]["command"]
    assert "${CLAUDE_PROJECT_DIR}" in command
    assert "/home/" not in command
    assert command.count("${CLAUDE_PROJECT_DIR}") >= 1
    assert "projects/subagent_observability/src" in command


def test_settings_json_snippet_command_never_blocks_the_agent_on_failure():
    # If CLAUDE_PROJECT_DIR is unset, python3 is missing, or the path is
    # wrong in some unforeseen sandbox, the hook command itself must still
    # exit 0 so a telemetry failure can never block a real tool call.
    snippet = settings_json_snippet()
    for event_name, matchers in snippet.items():
        command = matchers[0]["hooks"][0]["command"]
        assert command.rstrip().endswith("|| true")


def test_adapter_metadata_declares_provider_hook_integration():
    meta = adapter_metadata()
    assert meta["adapter_type"] == "claude_code_hook"
    assert meta["integration_kind"] == "provider_hook"
    assert meta["capabilities"]["capture_tool_events"] is True
    assert meta["capabilities"]["capture_stdout"] is False
    assert meta["capabilities"]["receive_intervention"] is False
