from __future__ import annotations

import re
from pathlib import Path

from subagent_observability.adapters.claude_hooks import (
    HOOK_EVENTS,
    adapter_metadata,
    find_repo_root,
    hook_command,
    settings_json_snippet,
)


def test_find_repo_root_walks_up_to_directory_containing_git_dir(tmp_path):
    repo_root = tmp_path / "myrepo"
    src_dir = repo_root / "projects" / "foo" / "src"
    src_dir.mkdir(parents=True)
    (repo_root / ".git").mkdir()
    assert find_repo_root(src_dir) == repo_root


def test_find_repo_root_handles_worktree_git_file(tmp_path):
    # In a git worktree, .git is a *file* (pointing at the main repo's
    # admin dir), not a directory -- must still be detected.
    repo_root = tmp_path / "worktree"
    src_dir = repo_root / "projects" / "foo" / "src"
    src_dir.mkdir(parents=True)
    (repo_root / ".git").write_text("gitdir: /somewhere/else")
    assert find_repo_root(src_dir) == repo_root


def test_find_repo_root_when_src_sits_directly_at_repo_root(tmp_path):
    # The layout after this project is extracted into its own repo:
    # src/ is not nested under projects/<id>/, it IS the repo root's child.
    repo_root = tmp_path / "standalone"
    src_dir = repo_root / "src"
    src_dir.mkdir(parents=True)
    (repo_root / ".git").mkdir()
    assert find_repo_root(src_dir) == repo_root


def test_find_repo_root_stops_at_the_nearest_git_marker_not_a_further_one(tmp_path):
    # An outer .git must not shadow a closer, more specific one.
    outer = tmp_path / "outer"
    outer.mkdir()
    (outer / ".git").mkdir()
    inner_repo = outer / "inner"
    src_dir = inner_repo / "src"
    src_dir.mkdir(parents=True)
    (inner_repo / ".git").mkdir()
    assert find_repo_root(src_dir) == inner_repo


def test_find_repo_root_returns_start_immediately_when_start_itself_has_git(tmp_path):
    repo_root = tmp_path / "self_is_root"
    repo_root.mkdir()
    (repo_root / ".git").mkdir()
    assert find_repo_root(repo_root) == repo_root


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
    # the repo root lives somewhere else entirely. Must also not hardcode a
    # specific nesting depth (e.g. "projects/<id>/src") -- that's only true
    # inside this monorepo and breaks once the project is extracted into
    # its own standalone repo, where src/ sits directly at the repo root.
    snippet = settings_json_snippet()
    command = snippet["PreToolUse"][0]["hooks"][0]["command"]
    assert "/home/" not in command
    match = re.search(r'PYTHONPATH="\$\{CLAUDE_PROJECT_DIR\}/([^"]+)"', command)
    assert match is not None, command
    relative_src_path = match.group(1)
    assert not relative_src_path.startswith("/")
    assert relative_src_path.endswith("src")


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
