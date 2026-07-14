from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from subagent_observability.store import EventStore

SRC = Path(__file__).resolve().parents[1] / "src"


def _run_hook(db_path: Path, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "subagent_observability.hook_capture"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        timeout=10,
    )


def test_concurrent_hook_invocations_as_separate_processes_never_drop_events(tmp_path):
    db_path = tmp_path / "e.db"
    EventStore(db_path)  # pre-create schema to avoid a schema-init race

    procs = []
    for i in range(20):
        payload = {
            "session_id": "multi-proc-session",
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"n": i},
        }
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "subagent_observability.hook_capture"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin", "SUBAGENT_OBSERVABILITY_DB": str(db_path)},
            )
        )
        procs[-1].stdin.write(json.dumps(payload))
        procs[-1].stdin.close()

    for p in procs:
        err = p.stderr.read()
        p.stdout.read()
        returncode = p.wait(timeout=15)
        assert returncode == 0, err

    store = EventStore(db_path)
    status = store.status("multi-proc-session")
    assert status["events_seen"] == 20
    assert status["events_retained"] == 20
    assert status["events_dropped"] == 0

    events = store.events("multi-proc-session", limit=20)
    sequence_numbers = [e.sequence_number for e in events]
    assert sequence_numbers == list(range(1, 21))
