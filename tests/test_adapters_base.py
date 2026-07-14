from __future__ import annotations

import pytest

from subagent_observability.adapters.base import AdapterCapabilities, AgentAdapter


def test_adapter_capabilities_default_all_false():
    caps = AdapterCapabilities()
    assert caps.capture_stdout is False
    assert caps.capture_stderr is False
    assert caps.capture_tool_events is False
    assert caps.capture_file_events is False
    assert caps.receive_intervention is False
    assert caps.streaming_supported is False
    assert caps.structured_events_supported is False


def test_agent_adapter_is_abstract_and_cannot_be_instantiated():
    with pytest.raises(TypeError):
        AgentAdapter()  # type: ignore[abstract]


def test_agent_adapter_subclass_must_implement_all_methods():
    class Incomplete(AgentAdapter):
        def launch(self):
            return "s"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]
