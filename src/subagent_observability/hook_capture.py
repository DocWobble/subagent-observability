"""Capture wrapper for the Claude Code hook integration point (priority 1).

Registered as a command under Claude Code's `hooks` setting. Claude Code
invokes this script once per hook event and pipes a JSON payload on stdin
(see settings.json hook configuration in the project README). This script
must never block or fail the calling agent session: on any internal error
it reports the failure to stderr and still exits 0.
"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from typing import Any, TextIO

from subagent_observability.config import load_config
from subagent_observability.events import Event
from subagent_observability.store import EventStore

AGENT_TYPE = "claude_code"
ADAPTER_TYPE = "claude_code_hook"

# Claude Code hook_event_name -> our normalized event_type
_EVENT_TYPE_MAP = {
    "SessionStart": "session_start",
    "SessionEnd": "session_end",
    "PreToolUse": "tool_call",
    "PostToolUse": "tool_result",
    "UserPromptSubmit": "progress",
    "Stop": "progress",
    "SubagentStop": "progress",
    "Notification": "warning",
    "PreCompact": "progress",
}


def _payload_for(hook_event_name: str, body: dict[str, Any]) -> tuple[str, str]:
    """Return (source, human_readable_payload) for a given hook event body."""
    if hook_event_name == "SessionStart":
        return "adapter", str(body.get("source", ""))
    if hook_event_name == "SessionEnd":
        return "adapter", str(body.get("reason", ""))
    if hook_event_name == "PreToolUse":
        tool_name = body.get("tool_name", "unknown_tool")
        tool_input = json.dumps(body.get("tool_input", {}), default=str)
        return "agent", f"{tool_name} {tool_input}"
    if hook_event_name == "PostToolUse":
        tool_name = body.get("tool_name", "unknown_tool")
        tool_input = json.dumps(body.get("tool_input", {}), default=str)
        return "agent", f"{tool_name} {tool_input}"
    if hook_event_name == "UserPromptSubmit":
        return "user", str(body.get("prompt", ""))
    if hook_event_name == "Notification":
        return "adapter", str(body.get("message", ""))
    return "adapter", ""


def normalize_hook_payload(body: dict[str, Any]) -> tuple[str, str, str, dict[str, Any]]:
    """Return (session_id, event_type, payload, metadata) for a raw hook JSON body."""
    session_id = body.get("session_id")
    if not session_id:
        raise ValueError("hook payload missing required field: session_id")

    hook_event_name = body.get("hook_event_name", "Unknown")
    event_type = _EVENT_TYPE_MAP.get(hook_event_name, "progress")
    source, payload = _payload_for(hook_event_name, body)

    metadata: dict[str, Any] = {"hook_event_name": hook_event_name}
    for key in ("tool_name", "cwd", "stop_hook_active"):
        if key in body:
            metadata[key] = body[key]

    return session_id, event_type, payload, metadata


def ingest_hook_event(store: EventStore, body: dict[str, Any]) -> Event:
    session_id, event_type, payload, metadata = normalize_hook_payload(body)
    source = {
        "PreToolUse": "agent",
        "PostToolUse": "agent",
        "UserPromptSubmit": "user",
        "Notification": "adapter",
    }.get(body.get("hook_event_name", ""), "adapter")

    store.start_session(
        session_id,
        agent_type=AGENT_TYPE,
        adapter_type=ADAPTER_TYPE,
        host_id=platform.node(),
        task_id=body.get("cwd"),
    )
    event = store.append(session_id, event_type, source, payload, metadata=metadata)
    if event_type == "session_end":
        store.end_session(session_id)
    return event


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    db_path: str | Path | None = None,
) -> int:
    stdin = stdin or sys.stdin
    try:
        raw = stdin.read()
        body = json.loads(raw)
        config = load_config()
        store = EventStore(db_path or config.db_path, retention=config.retention)
        ingest_hook_event(store, body)
        return 0
    except Exception as exc:  # capture layer treats agent I/O as untrusted; never raise
        print(f"subagent_observability hook_capture failed: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
