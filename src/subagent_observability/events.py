from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

EVENT_TYPES = frozenset(
    {
        "session_start",
        "session_end",
        "stdout",
        "stderr",
        "tool_call",
        "tool_result",
        "file_change",
        "command_run",
        "test_result",
        "error",
        "warning",
        "progress",
        "prompt_version",
        "intervention",
        "verification",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class Event:
    session_id: str
    sequence_number: int
    timestamp: str
    event_type: str
    source: str
    payload: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "sequence_number": self.sequence_number,
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "source": self.source,
            "payload": self.payload,
            "metadata": dict(self.metadata),
            "truncated": self.truncated,
        }


def normalize_event(
    *,
    session_id: str,
    sequence_number: int,
    event_type: str,
    source: str,
    payload: str,
    metadata: Mapping[str, Any] | None = None,
    timestamp: str | None = None,
    max_payload_bytes: int | None = None,
) -> Event:
    if event_type not in EVENT_TYPES:
        raise ValueError(
            f"unknown event_type {event_type!r}; must be one of {sorted(EVENT_TYPES)}"
        )
    if sequence_number < 1:
        raise ValueError("sequence_number must be a positive integer")

    truncated = False
    if max_payload_bytes is not None:
        encoded = payload.encode("utf-8")
        if len(encoded) > max_payload_bytes:
            payload = encoded[:max_payload_bytes].decode("utf-8", errors="ignore")
            truncated = True

    return Event(
        session_id=session_id,
        sequence_number=sequence_number,
        timestamp=timestamp if timestamp is not None else _utc_now_iso(),
        event_type=event_type,
        source=source,
        payload=payload,
        metadata=dict(metadata) if metadata else {},
        truncated=truncated,
    )
