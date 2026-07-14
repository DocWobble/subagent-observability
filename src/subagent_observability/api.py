"""Local query API: tail / status / events / list_sessions.

Every response is bounded, deterministically ordered, and explicit about
truncation or missing history (never silently returns a partial view).
"""

from __future__ import annotations

from typing import Any

from subagent_observability.store import EventStore


def tail(store: EventStore, session_id: str, n: int) -> dict[str, Any]:
    events = store.tail(session_id, n)
    status_dict = store.status(session_id)
    return {
        "session_id": session_id,
        "requested": n,
        "returned": len(events),
        "events": [e.to_dict() for e in events],
        "history_truncated": status_dict["history_truncated"],
    }


def status(store: EventStore, session_id: str) -> dict[str, Any]:
    return store.status(session_id)


def events(
    store: EventStore,
    session_id: str,
    event_type: str | None = None,
    source: str | None = None,
    since_sequence: int | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    requested = limit if limit is not None else store.max_query_events
    result = store.events(
        session_id, event_type=event_type, source=source, since_sequence=since_sequence, limit=limit
    )
    return {
        "session_id": session_id,
        "requested": requested,
        "returned": len(result),
        "events": [e.to_dict() for e in result],
        "query_limit_reached": len(result) >= store.max_query_events,
    }


def list_sessions(store: EventStore) -> dict[str, Any]:
    sessions = store.list_sessions()
    return {"returned": len(sessions), "sessions": sessions}
