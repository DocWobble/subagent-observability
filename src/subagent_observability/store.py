from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from subagent_observability.events import Event, normalize_event


class SessionNotFoundError(KeyError):
    """Raised when a query references a session the store has no record of."""


class SessionAlreadyExistsError(ValueError):
    """Raised when a session is (re)started with a mismatched adapter/agent."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class RetentionConfig:
    max_events: int = 2000
    max_bytes: int = 2_000_000
    max_event_size: int = 8192
    session_ttl_seconds: int = 24 * 3600


DEFAULT_MAX_QUERY_EVENTS = 1000


class EventStore:
    """Bounded, append-only, multi-process-safe event store backed by SQLite.

    Each call opens a short-lived connection so that independent processes
    (e.g. one per Claude Code hook invocation) can append concurrently
    without holding a long-lived lock on the shared database file.
    """

    def __init__(
        self,
        db_path: str | Path,
        retention: RetentionConfig | None = None,
        max_query_events: int = DEFAULT_MAX_QUERY_EVENTS,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.retention = retention or RetentionConfig()
        self.max_query_events = max_query_events
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        """Serialize read-modify-write session/event mutations.

        Acquires SQLite's write lock (BEGIN IMMEDIATE) before any read, so
        concurrent threads or processes appending to the same session cannot
        race on sequence-number assignment. Losers block (up to
        busy_timeout) rather than silently corrupting or dropping events.
        """
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    agent_type TEXT NOT NULL,
                    agent_version TEXT,
                    task_id TEXT,
                    host_id TEXT,
                    process_id INTEGER,
                    adapter_type TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    events_seen INTEGER NOT NULL DEFAULT 0,
                    events_retained INTEGER NOT NULL DEFAULT 0,
                    events_dropped INTEGER NOT NULL DEFAULT 0,
                    bytes_seen INTEGER NOT NULL DEFAULT 0,
                    bytes_retained INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    session_id TEXT NOT NULL,
                    sequence_number INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    truncated INTEGER NOT NULL,
                    payload_bytes INTEGER NOT NULL,
                    PRIMARY KEY (session_id, sequence_number)
                )
                """
            )

    # -- session lifecycle -------------------------------------------------

    def start_session(
        self,
        session_id: str,
        *,
        agent_type: str,
        adapter_type: str,
        agent_version: str | None = None,
        task_id: str | None = None,
        host_id: str | None = None,
        process_id: int | None = None,
        start_time: str | None = None,
    ) -> dict[str, Any]:
        with self._write_transaction() as conn:
            row = conn.execute(
                "SELECT agent_type, adapter_type FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is not None:
                if row["agent_type"] != agent_type or row["adapter_type"] != adapter_type:
                    raise SessionAlreadyExistsError(
                        f"session {session_id!r} already exists with agent_type="
                        f"{row['agent_type']!r} adapter_type={row['adapter_type']!r}; "
                        f"refusing to reattach with agent_type={agent_type!r} "
                        f"adapter_type={adapter_type!r}"
                    )
                return self._status(conn, session_id)

            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, agent_type, agent_version, task_id, host_id,
                    process_id, adapter_type, start_time
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    agent_type,
                    agent_version,
                    task_id,
                    host_id,
                    process_id,
                    adapter_type,
                    start_time or _utc_now_iso(),
                ),
            )
            return self._status(conn, session_id)

    def end_session(self, session_id: str, end_time: str | None = None) -> None:
        with self._write_transaction() as conn:
            self._require_session(conn, session_id)
            conn.execute(
                "UPDATE sessions SET end_time = ? WHERE session_id = ?",
                (end_time or _utc_now_iso(), session_id),
            )

    # -- event ingestion -----------------------------------------------------

    def append(
        self,
        session_id: str,
        event_type: str,
        source: str,
        payload: str,
        metadata: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> Event:
        import json

        with self._write_transaction() as conn:
            session = self._require_session(conn, session_id)
            next_seq = session["events_seen"] + 1

            raw_bytes = len(payload.encode("utf-8"))
            event = normalize_event(
                session_id=session_id,
                sequence_number=next_seq,
                event_type=event_type,
                source=source,
                payload=payload,
                metadata=metadata,
                timestamp=timestamp,
                max_payload_bytes=self.retention.max_event_size,
            )
            stored_bytes = len(event.payload.encode("utf-8"))

            conn.execute(
                """
                INSERT INTO events (
                    session_id, sequence_number, timestamp, event_type, source,
                    payload, metadata, truncated, payload_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    event.sequence_number,
                    event.timestamp,
                    event.event_type,
                    event.source,
                    event.payload,
                    json.dumps(event.metadata),
                    int(event.truncated),
                    stored_bytes,
                ),
            )

            events_seen = session["events_seen"] + 1
            events_retained = session["events_retained"] + 1
            bytes_seen = session["bytes_seen"] + raw_bytes
            bytes_retained = session["bytes_retained"] + stored_bytes
            events_dropped = session["events_dropped"]

            events_dropped_now, bytes_retained = self._enforce_retention(
                conn, session_id, events_retained, bytes_retained
            )
            events_retained -= events_dropped_now
            events_dropped += events_dropped_now

            conn.execute(
                """
                UPDATE sessions
                SET events_seen = ?, events_retained = ?, events_dropped = ?,
                    bytes_seen = ?, bytes_retained = ?
                WHERE session_id = ?
                """,
                (events_seen, events_retained, events_dropped, bytes_seen, bytes_retained, session_id),
            )
            return event

    def _enforce_retention(
        self, conn: sqlite3.Connection, session_id: str, events_retained: int, bytes_retained: int
    ) -> tuple[int, int]:
        """Evict oldest events past configured bounds. Returns (dropped_count, bytes_retained)."""
        dropped = 0
        while events_retained > self.retention.max_events:
            dropped_bytes = self._evict_oldest(conn, session_id)
            if dropped_bytes is None:
                break
            bytes_retained -= dropped_bytes
            events_retained -= 1
            dropped += 1
        while bytes_retained > self.retention.max_bytes and events_retained > 0:
            dropped_bytes = self._evict_oldest(conn, session_id)
            if dropped_bytes is None:
                break
            bytes_retained -= dropped_bytes
            events_retained -= 1
            dropped += 1
        return dropped, bytes_retained

    def _evict_oldest(self, conn: sqlite3.Connection, session_id: str) -> int | None:
        row = conn.execute(
            """
            SELECT sequence_number, payload_bytes FROM events
            WHERE session_id = ? ORDER BY sequence_number ASC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "DELETE FROM events WHERE session_id = ? AND sequence_number = ?",
            (session_id, row["sequence_number"]),
        )
        return row["payload_bytes"]

    # -- queries -------------------------------------------------------------

    def tail(self, session_id: str, n: int) -> list[Event]:
        n = max(0, min(n, self.max_query_events))
        with self._connect() as conn:
            self._require_session(conn, session_id)
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM events WHERE session_id = ?
                    ORDER BY sequence_number DESC LIMIT ?
                ) ORDER BY sequence_number ASC
                """,
                (session_id, n),
            ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def events(
        self,
        session_id: str,
        event_type: str | None = None,
        source: str | None = None,
        since_sequence: int | None = None,
        limit: int | None = None,
    ) -> list[Event]:
        effective_limit = self.max_query_events if limit is None else max(0, min(limit, self.max_query_events))
        with self._connect() as conn:
            self._require_session(conn, session_id)
            query = "SELECT * FROM events WHERE session_id = ?"
            params: list[Any] = [session_id]
            if event_type is not None:
                query += " AND event_type = ?"
                params.append(event_type)
            if source is not None:
                query += " AND source = ?"
                params.append(source)
            if since_sequence is not None:
                query += " AND sequence_number > ?"
                params.append(since_sequence)
            query += " ORDER BY sequence_number ASC LIMIT ?"
            params.append(effective_limit)
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_event(r) for r in rows]

    def status(self, session_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            return self._status(conn, session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT session_id FROM sessions ORDER BY start_time ASC"
            ).fetchall()
            return [self._status(conn, r["session_id"]) for r in rows]

    # -- internals -------------------------------------------------------------

    def _require_session(self, conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            raise SessionNotFoundError(f"unknown session_id {session_id!r}")
        return row

    def _status(self, conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
        row = self._require_session(conn, session_id)
        return {
            "session_id": row["session_id"],
            "agent_type": row["agent_type"],
            "agent_version": row["agent_version"],
            "task_id": row["task_id"],
            "host_id": row["host_id"],
            "process_id": row["process_id"],
            "adapter_type": row["adapter_type"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "events_seen": row["events_seen"],
            "events_retained": row["events_retained"],
            "events_dropped": row["events_dropped"],
            "bytes_seen": row["bytes_seen"],
            "bytes_retained": row["bytes_retained"],
            "history_truncated": row["events_dropped"] > 0,
        }

    def _row_to_event(self, row: sqlite3.Row) -> Event:
        import json

        return Event(
            session_id=row["session_id"],
            sequence_number=row["sequence_number"],
            timestamp=row["timestamp"],
            event_type=row["event_type"],
            source=row["source"],
            payload=row["payload"],
            metadata=json.loads(row["metadata"]),
            truncated=bool(row["truncated"]),
        )
