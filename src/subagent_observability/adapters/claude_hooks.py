"""Descriptor for the Claude Code provider-hook integration (priority 1 of 5).

This module never edits a live settings.json — it only describes the
integration and generates the snippet a human (or the update-config skill)
should merge in. Registration is an explicit, reviewable step because it
changes live agent behavior.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from subagent_observability.adapters.base import AdapterCapabilities

CAPABILITIES = AdapterCapabilities(
    capture_stdout=False,
    capture_stderr=False,
    capture_tool_events=True,
    capture_file_events=False,
    receive_intervention=False,
    streaming_supported=False,
    structured_events_supported=True,
)

HOOK_EVENTS = [
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStart",
    "SubagentStop",
    "Notification",
    "SessionEnd",
]


def _src_dir() -> Path:
    # .../subagent_observability/src/subagent_observability/adapters/claude_hooks.py -> src/
    return Path(__file__).resolve().parents[2]


def find_repo_root(start: Path) -> Path:
    """Walk up from `start` to the nearest directory containing `.git`.

    `.git` may be a directory (a normal checkout) or a file (a worktree,
    pointing at the main repo's admin dir) -- both count. Falls back to
    `start` itself if no `.git` marker is found anywhere above it.

    This makes path resolution independent of *how deep* this project is
    nested under a repo root: `projects/<id>/src` inside a monorepo like
    this one, or plain `src` once extracted into its own standalone repo.
    """
    current = start
    while current != current.parent:
        if (current / ".git").exists():
            return current
        current = current.parent
    return start


def _project_relative_src_dir() -> str:
    """Path to src/, relative to the repo root, in posix form.

    Computed from this file's own location and the actual repo root
    (detected via find_repo_root) rather than a hardcoded nesting depth,
    so the generated command is portable across machines, fresh clones,
    cloud sandboxes, and different repo layouts (monorepo subdirectory vs.
    a standalone repo where src/ sits at the root) -- none of which share
    the absolute path, or even the directory depth, of the machine that
    generated the snippet.
    """
    src_dir = _src_dir()
    repo_root = find_repo_root(src_dir)
    return src_dir.relative_to(repo_root).as_posix()


def hook_command() -> list[str]:
    # Bare "python3", resolved via PATH at hook-invocation time -- not
    # sys.executable, which may be a venv or an interpreter path that only
    # exists on the machine that generated this snippet. The runtime is
    # stdlib-only, so any python3 on PATH works.
    return ["python3", "-m", "subagent_observability.hook_capture"]


def settings_json_snippet() -> dict[str, list[dict[str, Any]]]:
    """Return the `hooks` block value to merge into Claude Code settings.json.

    Uses ${CLAUDE_PROJECT_DIR} (a Claude Code-provided env var available in
    local, cloud/remote, and CI hook invocations) instead of an absolute
    path, so the same generated snippet works after a fresh clone or in a
    different sandbox. `|| true` guarantees the command itself always exits
    0 -- if CLAUDE_PROJECT_DIR is unset, python3 is missing, or the path is
    wrong in some unforeseen environment, this observational hook must
    still never block a real tool call.
    """
    pythonpath = f"${{CLAUDE_PROJECT_DIR}}/{_project_relative_src_dir()}"
    command = f'PYTHONPATH="{pythonpath}" {" ".join(hook_command())} || true'
    entry = {"matcher": "*", "hooks": [{"type": "command", "command": command}]}
    return {event: [entry] for event in HOOK_EVENTS}


def adapter_metadata() -> dict[str, Any]:
    return {
        "adapter_type": "claude_code_hook",
        "integration_kind": "provider_hook",
        "hook_events": HOOK_EVENTS,
        "capabilities": CAPABILITIES.__dict__,
        "notes": (
            "Uses Claude Code's supported hooks setting. Does not access "
            "hidden model internals or chain-of-thought; only what the hook "
            "payload exposes (tool calls, prompts, lifecycle events)."
        ),
    }
