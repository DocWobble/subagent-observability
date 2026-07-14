"""Descriptor for the Claude Code provider-hook integration (priority 1 of 5).

This module never edits a live settings.json — it only describes the
integration and generates the snippet a human (or the update-config skill)
should merge in. Registration is an explicit, reviewable step because it
changes live agent behavior.
"""

from __future__ import annotations

import sys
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


def hook_command() -> list[str]:
    return [sys.executable, "-m", "subagent_observability.hook_capture"]


def settings_json_snippet() -> dict[str, list[dict[str, Any]]]:
    """Return the `hooks` block value to merge into Claude Code settings.json.

    The command is prefixed with PYTHONPATH so it resolves the package
    without requiring the caller to already have it importable.
    """
    command = f'PYTHONPATH="{_src_dir()}" {" ".join(hook_command())}'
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
