from __future__ import annotations

import queue
import subprocess
import threading
from typing import Any, Iterator, Sequence

from subagent_observability.adapters.base import AdapterCapabilities, AgentAdapter
from subagent_observability.events import Event
from subagent_observability.store import EventStore

_SENTINEL = object()


class ProcessWrapperAdapter(AgentAdapter):
    """Launches a local coding-agent CLI as a subprocess and captures stdout/stderr.

    This is the fallback integration point (priority 4 of 5) for agents that
    expose no provider hook, API callback, or dedicated CLI wrapper. It owns
    the process it launches; it cannot attach to one already running with
    complete history, and it cannot send it live instructions.
    """

    def __init__(
        self,
        store: EventStore,
        command: Sequence[str],
        *,
        session_id: str,
        agent_type: str,
        agent_version: str | None = None,
        task_id: str | None = None,
        host_id: str | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self._store = store
        self._command = list(command)
        self._session_id = session_id
        self._agent_type = agent_type
        self._agent_version = agent_version
        self._task_id = task_id
        self._host_id = host_id
        self._cwd = cwd
        self._env = env
        self._process: subprocess.Popen | None = None
        self._threads: list[threading.Thread] = []
        self._queue: "queue.Queue[Any]" = queue.Queue()
        self._exit_code: int | None = None
        self._wait_lock = threading.Lock()
        self._waited = False

    @property
    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            capture_stdout=True,
            capture_stderr=True,
            capture_tool_events=False,
            capture_file_events=False,
            receive_intervention=False,
            streaming_supported=True,
            structured_events_supported=False,
        )

    def metadata(self) -> dict[str, Any]:
        return {
            "adapter_type": "process_wrapper",
            "command": self._command,
            "session_id": self._session_id,
            "capabilities": self.capabilities.__dict__,
        }

    def launch(self) -> str:
        self._process = subprocess.Popen(
            self._command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=self._cwd,
            env=self._env,
        )
        self._store.start_session(
            self._session_id,
            agent_type=self._agent_type,
            agent_version=self._agent_version,
            task_id=self._task_id,
            host_id=self._host_id,
            process_id=self._process.pid,
            adapter_type="process_wrapper",
        )
        self._append("session_start", "adapter", "", metadata={"command": self._command})

        for stream, event_type in ((self._process.stdout, "stdout"), (self._process.stderr, "stderr")):
            if stream is None:
                continue
            t = threading.Thread(target=self._drain, args=(stream, event_type), daemon=True)
            t.start()
            self._threads.append(t)

        return self._session_id

    def _drain(self, stream, event_type: str) -> None:
        try:
            for line in iter(stream.readline, ""):
                if line == "":
                    break
                payload = line.rstrip("\n")
                event = self._append(event_type, "process", payload)
                if event is not None:
                    self._queue.put(event)
        finally:
            stream.close()

    def _append(self, event_type: str, source: str, payload: str, metadata: dict[str, Any] | None = None) -> Event | None:
        try:
            return self._store.append(self._session_id, event_type, source, payload, metadata=metadata)
        except Exception:
            return None

    def attach_if_supported(self, session_id: str) -> bool:
        return False

    def send_instruction_if_supported(self, instruction: str) -> bool:
        return False

    def stream_events(self) -> Iterator[Event]:
        while True:
            item = self._queue.get()
            if item is _SENTINEL:
                return
            yield item

    def wait(self, timeout: float | None = None) -> int | None:
        with self._wait_lock:
            if self._process is None:
                return None
            if not self._waited:
                exit_code = self._process.wait(timeout=timeout)
                for t in self._threads:
                    t.join(timeout=timeout)
                self._exit_code = exit_code
                self._append("session_end", "adapter", "", metadata={"exit_code": exit_code})
                self._store.end_session(self._session_id)
                self._queue.put(_SENTINEL)
                self._waited = True
            return self._exit_code

    def stop(self) -> None:
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
