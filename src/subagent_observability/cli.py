"""agentctl: Phase 1 CLI inspection surface for the event store.

Commands: list, status SESSION, tail SESSION [--lines N], events SESSION [filters].
Every command supports --json for machine-readable output.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import TextIO

from subagent_observability import api
from subagent_observability.config import load_config
from subagent_observability.store import EventStore, SessionNotFoundError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentctl")
    parser.add_argument("--db-path", default=None, help="Override the event store database path")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List known sessions")
    p_list.add_argument("--json", action="store_true")

    p_status = sub.add_parser("status", help="Show a session's status")
    p_status.add_argument("session_id")
    p_status.add_argument("--json", action="store_true")

    p_tail = sub.add_parser("tail", help="Show the most recent N events for a session")
    p_tail.add_argument("session_id")
    p_tail.add_argument("--lines", "-n", type=int, default=20)
    p_tail.add_argument("--json", action="store_true")

    p_events = sub.add_parser("events", help="List events for a session, optionally filtered")
    p_events.add_argument("session_id")
    p_events.add_argument("--type", dest="event_type", default=None)
    p_events.add_argument("--source", default=None)
    p_events.add_argument("--since", dest="since_sequence", type=int, default=None)
    p_events.add_argument("--limit", type=int, default=None)
    p_events.add_argument("--json", action="store_true")

    return parser


def _format_event_line(event: dict) -> str:
    trunc = " [truncated]" if event.get("truncated") else ""
    return f"[{event['timestamp']}] {event['event_type']:<12} {event['source']}: {event['payload']}{trunc}"


def _print_status(status: dict, out: TextIO) -> None:
    for key in (
        "session_id",
        "agent_type",
        "agent_version",
        "task_id",
        "host_id",
        "adapter_type",
        "start_time",
        "end_time",
        "events_seen",
        "events_retained",
        "events_dropped",
        "bytes_seen",
        "bytes_retained",
        "history_truncated",
    ):
        print(f"{key}: {status.get(key)}", file=out)


def main(
    argv: list[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    parser = build_parser()
    args = parser.parse_args(argv)

    config = load_config()
    db_path = args.db_path or config.db_path
    store = EventStore(db_path, retention=config.retention, max_query_events=config.max_query_events)

    try:
        if args.command == "list":
            result = api.list_sessions(store)
            if args.json:
                print(json.dumps(result), file=out)
            elif result["returned"] == 0:
                print("no sessions recorded", file=out)
            else:
                for s in result["sessions"]:
                    print(
                        f"{s['session_id']}\t{s['agent_type']}\t{s['adapter_type']}\t"
                        f"start={s['start_time']}\tend={s['end_time']}\t"
                        f"retained={s['events_retained']}\tdropped={s['events_dropped']}",
                        file=out,
                    )
            return 0

        if args.command == "status":
            result = api.status(store, args.session_id)
            if args.json:
                print(json.dumps(result), file=out)
            else:
                _print_status(result, out)
            return 0

        if args.command == "tail":
            result = api.tail(store, args.session_id, args.lines)
            if args.json:
                print(json.dumps(result), file=out)
            else:
                for event in result["events"]:
                    print(_format_event_line(event), file=out)
                if result["history_truncated"]:
                    print("(older history was discarded by retention limits)", file=err)
            return 0

        if args.command == "events":
            result = api.events(
                store,
                args.session_id,
                event_type=args.event_type,
                source=args.source,
                since_sequence=args.since_sequence,
                limit=args.limit,
            )
            if args.json:
                print(json.dumps(result), file=out)
            else:
                for event in result["events"]:
                    print(_format_event_line(event), file=out)
            return 0

        parser.error(f"unknown command {args.command!r}")
        return 2
    except SessionNotFoundError:
        message = f"session not found: {args.session_id!r}"
        if getattr(args, "json", False):
            print(json.dumps({"error": "session_not_found", "session_id": args.session_id}), file=out)
        print(message, file=err)
        return 1


if __name__ == "__main__":
    sys.exit(main())
