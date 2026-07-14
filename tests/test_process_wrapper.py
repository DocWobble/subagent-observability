from __future__ import annotations

import sys
import time

import pytest

from subagent_observability.adapters.process_wrapper import ProcessWrapperAdapter
from subagent_observability.store import EventStore, RetentionConfig


@pytest.fixture
def store(tmp_path):
    return EventStore(tmp_path / "e.db", retention=RetentionConfig(max_events=5000, max_bytes=5_000_000, max_event_size=4096))


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_launch_captures_stdout_lines(store):
    adapter = ProcessWrapperAdapter(
        store, _py("print('hello'); print('world')"), session_id="p1", agent_type="test_proc"
    )
    session_id = adapter.launch()
    adapter.wait(timeout=5)
    tailed = store.tail(session_id, 10)
    stdout_lines = [e.payload for e in tailed if e.event_type == "stdout"]
    assert stdout_lines == ["hello", "world"]


def test_launch_captures_stderr_lines(store):
    adapter = ProcessWrapperAdapter(
        store,
        _py("import sys; print('oops', file=sys.stderr)"),
        session_id="p2",
        agent_type="test_proc",
    )
    session_id = adapter.launch()
    adapter.wait(timeout=5)
    tailed = store.tail(session_id, 10)
    stderr_lines = [e.payload for e in tailed if e.event_type == "stderr"]
    assert stderr_lines == ["oops"]


def test_process_exit_recorded_with_exit_code(store):
    adapter = ProcessWrapperAdapter(
        store, _py("import sys; sys.exit(3)"), session_id="p3", agent_type="test_proc"
    )
    session_id = adapter.launch()
    exit_code = adapter.wait(timeout=5)
    assert exit_code == 3
    status = store.status(session_id)
    assert status["end_time"] is not None
    tailed = store.tail(session_id, 10)
    session_end = [e for e in tailed if e.event_type == "session_end"]
    assert len(session_end) == 1
    assert session_end[0].metadata["exit_code"] == 3


def test_large_output_all_lines_captured(store):
    code = "for i in range(300): print('line', i)"
    adapter = ProcessWrapperAdapter(store, _py(code), session_id="p4", agent_type="test_proc")
    session_id = adapter.launch()
    adapter.wait(timeout=10)
    status = store.status(session_id)
    stdout_count = status["events_retained"] - 2  # minus session_start/session_end
    assert stdout_count == 300


def test_fragmented_output_without_trailing_newline_is_captured(store):
    code = "import sys; sys.stdout.write('partial-no-newline'); sys.stdout.flush()"
    adapter = ProcessWrapperAdapter(store, _py(code), session_id="p5", agent_type="test_proc")
    session_id = adapter.launch()
    adapter.wait(timeout=5)
    tailed = store.tail(session_id, 10)
    stdout_lines = [e.payload for e in tailed if e.event_type == "stdout"]
    assert stdout_lines == ["partial-no-newline"]


def test_missing_stderr_stream_does_not_block_capture(store):
    adapter = ProcessWrapperAdapter(store, _py("print('only stdout')"), session_id="p6", agent_type="test_proc")
    session_id = adapter.launch()
    adapter.wait(timeout=5)
    tailed = store.tail(session_id, 10)
    assert any(e.event_type == "stdout" for e in tailed)
    assert not any(e.event_type == "stderr" for e in tailed)


def test_send_instruction_not_supported(store):
    adapter = ProcessWrapperAdapter(store, _py("pass"), session_id="p7", agent_type="test_proc")
    adapter.launch()
    assert adapter.send_instruction_if_supported("do something") is False
    adapter.wait(timeout=5)


def test_attach_not_supported(store):
    adapter = ProcessWrapperAdapter(store, _py("pass"), session_id="p8", agent_type="test_proc")
    assert adapter.attach_if_supported("p8") is False


def test_capabilities_declare_stdout_stderr_capture_only(store):
    adapter = ProcessWrapperAdapter(store, _py("pass"), session_id="p9", agent_type="test_proc")
    caps = adapter.capabilities
    assert caps.capture_stdout is True
    assert caps.capture_stderr is True
    assert caps.capture_tool_events is False
    assert caps.receive_intervention is False
    assert caps.streaming_supported is True


def test_metadata_reports_adapter_type_and_command(store):
    adapter = ProcessWrapperAdapter(store, _py("pass"), session_id="p10", agent_type="test_proc")
    meta = adapter.metadata()
    assert meta["adapter_type"] == "process_wrapper"
    assert meta["command"] == _py("pass")


def test_stop_terminates_running_process(store):
    adapter = ProcessWrapperAdapter(
        store, _py("import time; time.sleep(30)"), session_id="p11", agent_type="test_proc"
    )
    adapter.launch()
    time.sleep(0.2)
    adapter.stop()
    exit_code = adapter.wait(timeout=5)
    assert exit_code is not None
    assert exit_code != 0
