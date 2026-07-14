from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Iterator


@dataclass(frozen=True)
class AdapterCapabilities:
    """What an adapter can actually observe or control.

    The runtime must degrade gracefully when a capability is False rather
    than pretending it is available.
    """

    capture_stdout: bool = False
    capture_stderr: bool = False
    capture_tool_events: bool = False
    capture_file_events: bool = False
    receive_intervention: bool = False
    streaming_supported: bool = False
    structured_events_supported: bool = False


class AgentAdapter(ABC):
    """Common integration boundary for a supported coding agent."""

    @abstractmethod
    def launch(self) -> str:
        """Start the agent (or create a session for an out-of-process hook) and return session_id."""

    @abstractmethod
    def attach_if_supported(self, session_id: str) -> bool:
        """Attach to an already-running agent's telemetry if the adapter supports it. Never claims complete history."""

    @abstractmethod
    def stream_events(self) -> Iterator[Any]:
        """Yield normalized events as they are captured, without blocking the agent."""

    @abstractmethod
    def send_instruction_if_supported(self, instruction: str) -> bool:
        """Attempt to deliver a live instruction to the agent. Returns False if unsupported."""

    @abstractmethod
    def stop(self) -> None:
        """Stop capture (and the underlying process, if this adapter owns it)."""

    @abstractmethod
    def metadata(self) -> dict[str, Any]:
        """Static descriptive metadata about this adapter instance."""

    @property
    @abstractmethod
    def capabilities(self) -> AdapterCapabilities:
        """Declared capabilities for this adapter."""
