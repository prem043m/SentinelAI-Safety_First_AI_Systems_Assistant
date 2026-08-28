"""Tests for Phase 10.1 — Clipboard Tool.

Tests cover:
1.  ClipboardTool construction
2.  Successful read
3.  Empty clipboard
4.  Clipboard API failure
5.  Successful write
6.  Write confirmation policy gating
7.  Capability metadata
8.  Planner recognition
9.  Unknown clipboard operation
10. Policy blocking
11. Artifact capture
12. Context resolution
13. No shell execution
14. No direct LLM invocation
15. Full integration flow

All clipboard OS calls are mocked — no real clipboard access during CI.
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch, PropertyMock

from app.artifacts.models import Artifact
from app.artifacts.store import ArtifactStore
from app.artifacts.types import ArtifactType
from app.context.manager import ContextManager
from app.context.resolver import ContextResolver
from app.models.plan import Plan, PlanOutcome
from app.planner.capabilities.models import ToolCapability
from app.planner.rule_planner import RulePlanner
from app.policy.engine import PolicyEngine
from app.tools.clipboard.capability import ClipboardCapabilityProvider
from app.tools.clipboard.tool import ClipboardTool
from app.tools.result import ExecutionResult


# ────────────────────────────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────────────────────────────

@pytest.fixture()
def tool() -> ClipboardTool:
    """A fresh ClipboardTool instance for each test."""
    return ClipboardTool()


@pytest.fixture()
def planner() -> RulePlanner:
    return RulePlanner()


@pytest.fixture()
def policy() -> PolicyEngine:
    return PolicyEngine()


# ────────────────────────────────────────────────────────────────────
# 1. Construction
# ────────────────────────────────────────────────────────────────────

def test_clipboard_tool_construction(tool):
    """ClipboardTool can be instantiated without arguments."""
    assert isinstance(tool, ClipboardTool)


def test_clipboard_tool_is_tool_subclass(tool):
    from app.tools.base import Tool
    assert isinstance(tool, Tool)


# ────────────────────────────────────────────────────────────────────
# 2. Successful read
# ────────────────────────────────────────────────────────────────────

def test_read_clipboard_success(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="hello world"):
        result = tool.execute(plan)

    assert result.success is True
    # Message now includes user-facing prefix
    assert "Clipboard contents:" in result.message
    assert "hello world" in result.message
    assert result.data["content"] == "hello world"


def test_read_clipboard_returns_execution_result(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="test"):
        result = tool.execute(plan)

    assert isinstance(result, ExecutionResult)


# ────────────────────────────────────────────────────────────────────
# 3. Empty clipboard
# ────────────────────────────────────────────────────────────────────

def test_read_clipboard_empty(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value=None):
        result = tool.execute(plan)

    assert result.success is True
    assert "empty" in result.message.lower()
    assert result.data["content"] == ""


def test_read_clipboard_whitespace_only(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="   "):
        result = tool.execute(plan)

    assert result.success is True
    assert "empty" in result.message.lower()


# ────────────────────────────────────────────────────────────────────
# 4. Clipboard API failure
# ────────────────────────────────────────────────────────────────────

def test_read_clipboard_os_error(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", side_effect=OSError("Access denied")):
        result = tool.execute(plan)

    assert result.success is False
    assert "Failed to read clipboard" in result.message
    assert "error" in result.data


def test_write_clipboard_os_error(tool):
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "test"})
    with patch("app.tools.clipboard.tool._write_clipboard_text", side_effect=OSError("write failed")):
        result = tool.execute(plan)

    assert result.success is False
    assert "Failed to write" in result.message


# ────────────────────────────────────────────────────────────────────
# 5. Successful write
# ────────────────────────────────────────────────────────────────────

def test_write_clipboard_success(tool):
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "copied text"})
    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        result = tool.execute(plan)

    mock_write.assert_called_once_with("copied text")
    assert result.success is True
    assert "11" in result.message  # length of "copied text"
    assert result.data["length"] == 11


def test_write_clipboard_no_text(tool):
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={})
    result = tool.execute(plan)

    assert result.success is False
    assert "No text" in result.message


# ────────────────────────────────────────────────────────────────────
# 6. Write confirmation policy
# ────────────────────────────────────────────────────────────────────

def test_write_clipboard_requires_confirmation(policy):
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})
    decision = policy.evaluate(plan)

    assert decision.allowed is True
    assert decision.confirmation_required is True


def test_read_clipboard_no_confirmation(policy):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    decision = policy.evaluate(plan)

    assert decision.allowed is True
    assert decision.confirmation_required is False


# ────────────────────────────────────────────────────────────────────
# 7. Capability metadata
# ────────────────────────────────────────────────────────────────────

def test_clipboard_capability_provider_builds():
    provider = ClipboardCapabilityProvider()
    capability = provider.build()

    assert isinstance(capability, ToolCapability)
    assert capability.tool_name == "clipboard"


def test_clipboard_capability_intents():
    provider = ClipboardCapabilityProvider()
    capability = provider.build()
    intent_names = [i.name for i in capability.intents]

    assert "read_clipboard" in intent_names
    assert "write_clipboard" in intent_names


def test_clipboard_read_produces_clipboard_artifact():
    provider = ClipboardCapabilityProvider()
    capability = provider.build()
    read_intent = next(i for i in capability.intents if i.name == "read_clipboard")

    assert ArtifactType.CLIPBOARD in read_intent.produces_artifacts


def test_clipboard_write_requires_confirmation():
    provider = ClipboardCapabilityProvider()
    capability = provider.build()
    write_intent = next(i for i in capability.intents if i.name == "write_clipboard")

    assert write_intent.requires_confirmation is True
    assert write_intent.side_effects is True


def test_clipboard_read_has_examples():
    provider = ClipboardCapabilityProvider()
    capability = provider.build()
    read_intent = next(i for i in capability.intents if i.name == "read_clipboard")

    assert len(read_intent.examples.examples) >= 2


# ────────────────────────────────────────────────────────────────────
# 8. Planner recognition
# ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("phrase", [
    "read my clipboard",
    "read clipboard",
    "show clipboard",
    "what's in my clipboard",
    "paste clipboard",
    "display clipboard",
    "get clipboard",
])
def test_planner_recognizes_read_clipboard(planner, phrase):
    plan = planner.create_plan(phrase)
    assert plan.intent == "read_clipboard"
    assert plan.tool == "clipboard"


@pytest.mark.parametrize("phrase,expected_text", [
    ("copy hello world to clipboard", "hello world"),
    ("copy some text to the clipboard", "some text"),
    ("write testing to clipboard", "testing"),
])
def test_planner_recognizes_write_clipboard(planner, phrase, expected_text):
    plan = planner.create_plan(phrase)
    assert plan.intent == "write_clipboard"
    assert plan.tool == "clipboard"
    assert plan.parameters["text"] == expected_text


# ────────────────────────────────────────────────────────────────────
# 9. Unknown clipboard operation
# ────────────────────────────────────────────────────────────────────

def test_unknown_clipboard_operation(tool):
    plan = Plan(intent="delete_clipboard", tool="clipboard", parameters={})
    result = tool.execute(plan)

    assert result.success is False
    assert "Unknown clipboard operation" in result.message


# ────────────────────────────────────────────────────────────────────
# 10. Policy blocking (if set to blocked)
# ────────────────────────────────────────────────────────────────────

def test_policy_allows_read_clipboard(policy):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    decision = policy.evaluate(plan)
    assert decision.allowed is True


def test_policy_allows_write_clipboard_with_confirmation(policy):
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})
    decision = policy.evaluate(plan)
    assert decision.allowed is True
    assert decision.confirmation_required is True


# ────────────────────────────────────────────────────────────────────
# 11. Artifact capture
# ────────────────────────────────────────────────────────────────────

def test_clipboard_read_result_captured_as_artifact():
    """ContextManager.add_tool_result should store clipboard text as a CLIPBOARD artifact."""
    from app.artifacts.models import ExecutionArtifactType
    ctx = ContextManager()
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    result = ExecutionResult(
        success=True,
        message="clipboard content here",
        data={"content": "clipboard content here", "source": "clipboard"},
    )

    ctx.add_tool_result(result, plan)
    artifacts = ctx.artifact_store.list_all()

    assert len(artifacts) == 1
    assert artifacts[0].type == ExecutionArtifactType.CLIPBOARD
    assert "clipboard content here" in artifacts[0].content


# ────────────────────────────────────────────────────────────────────
# 12. Context resolution
# ────────────────────────────────────────────────────────────────────

def test_clipboard_artifact_resolved_for_summarize():
    """After read_clipboard, a 'summarize it' query should resolve the clipboard artifact."""
    from app.artifacts.models import ExecutionArtifactType
    ctx = ContextManager()
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    result = ExecutionResult(
        success=True,
        message="some important text",
        data={"content": "some important text", "source": "clipboard"},
    )
    ctx.add_tool_result(result, plan)

    resolved = ctx.resolve_context("summarize it")
    assert len(resolved.artifacts) == 1
    assert resolved.artifacts[0].type == ExecutionArtifactType.CLIPBOARD



# ────────────────────────────────────────────────────────────────────
# 13. No shell execution
# ────────────────────────────────────────────────────────────────────

def test_clipboard_tool_never_calls_subprocess(tool):
    """ClipboardTool must never invoke subprocess or shell."""
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="data"), \
         patch("subprocess.run") as mock_subprocess, \
         patch("subprocess.Popen") as mock_popen, \
         patch("os.system") as mock_os_system:
        tool.execute(plan)

    mock_subprocess.assert_not_called()
    mock_popen.assert_not_called()
    mock_os_system.assert_not_called()


# ────────────────────────────────────────────────────────────────────
# 14. No direct LLM invocation
# ────────────────────────────────────────────────────────────────────

def test_clipboard_tool_never_calls_llm(tool):
    """ClipboardTool must never invoke the LLM client directly."""
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="data"), \
         patch("app.llm.client.LLMClient.generate") as mock_llm:
        tool.execute(plan)

    mock_llm.assert_not_called()


# ────────────────────────────────────────────────────────────────────
# 15. Truncation of very large clipboard content
# ────────────────────────────────────────────────────────────────────

def test_clipboard_read_truncates_large_content(tool):
    """Clipboard content exceeding _MAX_CONTENT_LENGTH is truncated."""
    large_text = "A" * (ClipboardTool._MAX_CONTENT_LENGTH + 1000)
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value=large_text):
        result = tool.execute(plan)

    assert result.success is True
    assert len(result.message) < len(large_text)
    assert "truncated" in result.message.lower()


# ────────────────────────────────────────────────────────────────────
# 16. Clipboard display formatting
# ────────────────────────────────────────────────────────────────────

def test_clipboard_read_output_visible(tool):
    plan = Plan(intent="read_clipboard", tool="clipboard", parameters={})
    with patch("app.tools.clipboard.tool._read_clipboard_text", return_value="test content"):
        result = tool.execute(plan)

    assert result.success is True
    assert "Clipboard contents:\n\ntest content" in result.message
    assert result.data["content"] == "test content"
    assert result.data["type"] == "clipboard"


# ────────────────────────────────────────────────────────────────────
# 17. Confirmation Workflow integration
# ────────────────────────────────────────────────────────────────────

def test_clipboard_write_confirmation_flow():
    from app.controller.assistant_controller import AssistantController
    controller = AssistantController()

    # Step 1: Write requires confirmation
    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        res = controller.process_message("copy hello world to clipboard")
        assert "Confirmation required" in res
        assert controller.context_manager.pending_confirmation is not None
        mock_write.assert_not_called()

    # Step 2: "yes" executes the pending plan
    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        res2 = controller.process_message("yes")
        assert "Copied 11 characters to the clipboard" in res2
        assert controller.context_manager.pending_confirmation is None
        mock_write.assert_called_once_with("hello world")


def test_clipboard_write_cancellation_flow():
    from app.controller.assistant_controller import AssistantController
    controller = AssistantController()

    # Step 1: Write requires confirmation
    controller.process_message("copy hello world to clipboard")
    assert controller.context_manager.pending_confirmation is not None

    # Step 2: "no" cancels
    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        res = controller.process_message("no")
        assert "Operation cancelled" in res
        assert controller.context_manager.pending_confirmation is None
        mock_write.assert_not_called()


def test_clipboard_write_replay_prevention():
    from app.controller.assistant_controller import AssistantController
    controller = AssistantController()

    controller.process_message("copy hello world to clipboard")

    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        controller.process_message("yes")
        mock_write.assert_called_once()

    # Replay "yes" must not execute write again because pending state is cleared
    with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        res = controller.process_message("yes")
        # Should fall back to chat LLM or normal response since no confirmation is pending
        mock_write.assert_not_called()


def test_clipboard_write_unrelated_request_handling():
    from app.controller.assistant_controller import AssistantController
    controller = AssistantController()

    controller.process_message("copy hello world to clipboard")
    assert controller.context_manager.pending_confirmation is not None

    # Process unrelated request — mock LLMClient.generate which returns a plain str
    with patch("app.llm.client.LLMClient.generate") as mock_generate, \
         patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
        # LLMClient.generate returns a str, not a dict
        mock_generate.return_value = "Python is a language."
        res = controller.process_message("what is Python?")

        # Clipboard write must not execute
        mock_write.assert_not_called()
        # Chat response must occur
        assert "Python is a language." in res
        # Reminder must be appended
        assert "Confirmation still pending for" in res
        assert "write_clipboard" in res

    # The pending confirmation state must still be active
    assert controller.context_manager.pending_confirmation is not None

