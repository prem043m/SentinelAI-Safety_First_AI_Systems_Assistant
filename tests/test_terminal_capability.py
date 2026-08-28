"""Tests for TerminalCapabilityProvider registration and dynamic discovery."""

from __future__ import annotations

from app.planner.capabilities.loader import CapabilityLoader
from app.tools.terminal.capability import TerminalCapabilityProvider


def test_terminal_capability_provider_metadata():
    provider = TerminalCapabilityProvider()
    capability = provider.build()

    assert capability.tool_name == "terminal"
    assert len(capability.intents) == 6

    intents = {intent.name: intent for intent in capability.intents}
    assert "python_version" in intents
    assert "git_version" in intents
    assert "whoami" in intents
    assert "hostname" in intents
    assert "system_info" in intents
    assert "where" in intents

    # Verify risk levels
    assert intents["python_version"].risk_level == "low"
    assert intents["system_info"].risk_level == "medium"

    # Verify parameters
    where_params = intents["where"].parameters
    assert len(where_params) == 1
    assert where_params[0].name == "executable"
    assert where_params[0].required is True


def test_dynamic_discovery_finds_terminal_provider():
    loader = CapabilityLoader()
    registry = loader.discover_and_load("app.tools")

    # Verify that terminal tool capability is present in the registered capabilities
    capability = registry.lookup_tool("terminal")
    assert capability is not None
    assert len(capability.intents) == 6
    intent_names = {intent.name for intent in capability.intents}
    assert "python_version" in intent_names
    assert "git_version" in intent_names
    assert "where" in intent_names
