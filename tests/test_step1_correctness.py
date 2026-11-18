"""Step 1 correctness batch (A–E).

A  executor fails closed on every unbound intent/tool pair
B  every workflow status maps explicitly to an outcome
C  confirmation conflicts never record success
D  policy, tools and Settings agree on what is implemented
E  the streaming callback is cleaned up on every exit path
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from app.context.manager import PendingConfirmation
from app.controller.assistant_controller import AssistantController
from app.core.history import (
    WORKFLOW_STATUS_OUTCOMES,
    ExecutionOutcome,
    ExecutionRecord,
    describe_record,
    normalize_outcome,
)
from app.models.plan import Plan, PlanStep
from app.policy.engine import PolicyEngine
from app.policy.rules import (
    FILESYSTEM_IMPLEMENTED_INTENTS,
    IMPLEMENTED_INTENTS,
    INTENT_TOOL_BINDING,
    POLICY_RULES,
    SUPPORTED_FILESYSTEM_PERMISSIONS,
)
from app.tools.executor import ToolExecutor
from app.tools.filesystem.tool import FilesystemTool
from app.tools.result import ExecutionResult


class _Recorder:
    def __init__(self):
        self.calls = []

    def execute(self, plan):
        self.calls.append(plan)
        return ExecutionResult(success=True, message="RAN")


# ───────────────────────────── A: executor fails closed ─────────────────────────────

def test_executor_refuses_unknown_intent_even_for_registered_tool():
    tool = _Recorder()
    result = ToolExecutor({"filesystem": tool}).execute(Plan(intent="totally_unknown", tool="filesystem", parameters={}))
    assert result.success is False
    assert tool.calls == []


@pytest.mark.parametrize(
    "intent,tool",
    [("", "filesystem"), ("read_file", "clipboard"), ("chat", "filesystem"), ("read_clipboard", "llm"), ("read_file", "")],
)
def test_executor_refuses_every_unbound_pair(intent, tool):
    recorder = _Recorder()
    registry = {name: recorder for name in ("filesystem", "clipboard", "llm", "browser", "application", "terminal", "")}
    result = ToolExecutor(registry).execute(Plan(intent=intent, tool=tool, parameters={}))
    assert result.success is False
    assert recorder.calls == []


def test_executor_still_runs_every_bound_pair_directly_without_policy():
    for intent, tools in INTENT_TOOL_BINDING.items():
        if intent == "unsupported_operation":
            continue
        for tool in tools:
            recorder = _Recorder()
            result = ToolExecutor({tool: recorder}).execute(Plan(intent=intent, tool=tool, parameters={}))
            assert result.success is True, (intent, tool)
            assert len(recorder.calls) == 1


# ───────────────────────────── D: capabilities agree ─────────────────────────────

def test_every_implemented_intent_has_a_rule_and_a_binding():
    assert IMPLEMENTED_INTENTS <= set(POLICY_RULES)
    assert IMPLEMENTED_INTENTS <= set(INTENT_TOOL_BINDING)


def test_unimplemented_intents_are_refused_as_unsupported_not_authorized():
    engine = PolicyEngine()
    for intent in set(POLICY_RULES) - IMPLEMENTED_INTENTS - {"unsupported_operation"}:
        tool = sorted(INTENT_TOOL_BINDING[intent])[0]
        decision = engine.evaluate(Plan(intent=intent, tool=tool, parameters={}))
        assert decision.allowed is False, intent
        assert decision.unsupported is True, intent
        assert decision.confirmation_required is False, intent


def test_filesystem_tool_and_policy_share_one_capability_list():
    assert FilesystemTool.SUPPORTED_INTENTS == FILESYSTEM_IMPLEMENTED_INTENTS
    fs_bound = {i for i, tools in INTENT_TOOL_BINDING.items() if tools == {"filesystem"}}
    assert (fs_bound & IMPLEMENTED_INTENTS) == set(FILESYSTEM_IMPLEMENTED_INTENTS)


def test_folder_creation_is_rejected_before_execution_and_recorded_unsupported():
    controller = AssistantController()
    plan = Plan(intent="create_folder", tool="filesystem", parameters={"path": "x"})
    with patch.object(controller.planner, "create_plan", return_value=plan), \
         patch.object(controller.executor, "execute") as execute:
        response = controller.process_message("make a folder x")
    execute.assert_not_called()
    assert "not implemented" in response
    record = controller.history.list_records()[-1]
    assert record.effective_outcome == ExecutionOutcome.UNSUPPORTED
    assert record.success is False


def test_settings_permissions_match_supported_capabilities():
    assert SUPPORTED_FILESYSTEM_PERMISSIONS == {"read": True, "write": False, "delete": False}


# ───────────────────────────── B: workflow outcome mapping ─────────────────────────────

def _workflow_statuses_in_source() -> set[str]:
    source = Path(__import__("app.workflows.workflow_executor", fromlist=["x"]).__file__).read_text(encoding="utf-8")
    found = set(re.findall(r'overall_status\s*=\s*"([A-Z_]+)"', source))
    found |= set(re.findall(r'WorkflowResult\([^)]*?status\s*=\s*"([A-Z_]+)"', source, re.S))
    return found


def test_every_workflow_status_in_source_has_an_explicit_mapping():
    statuses = _workflow_statuses_in_source()
    assert statuses, "could not discover workflow statuses"
    assert statuses <= set(WORKFLOW_STATUS_OUTCOMES), statuses - set(WORKFLOW_STATUS_OUTCOMES)


@pytest.mark.parametrize(
    "status,expected",
    [
        ("SUCCESS", ExecutionOutcome.SUCCEEDED),
        ("PARTIAL_SUCCESS", ExecutionOutcome.PARTIALLY_SUCCEEDED),
        ("WAITING_CONFIRMATION", ExecutionOutcome.AWAITING_CONFIRMATION),
        ("FAILED", ExecutionOutcome.FAILED),
        ("CANCELLED", ExecutionOutcome.CANCELLED),
    ],
)
def test_workflow_status_mapping_is_exact(status, expected):
    # The mapping must not depend on the caller's success flag being right.
    assert normalize_outcome(status, success=True if status != "SUCCESS" else None) == expected or status == "SUCCESS"
    assert normalize_outcome(status) == expected


def test_partial_success_is_never_reported_as_complete_success():
    assert normalize_outcome("PARTIAL_SUCCESS", success=True) != ExecutionOutcome.SUCCEEDED
    assert describe_record(
        ExecutionRecord(request_id="1", raw_message="x", success=False, outcome="PARTIAL_SUCCESS")
    )["label"] == "Partially completed"


def test_unknown_status_is_not_success():
    assert normalize_outcome("SOMETHING_NEW", success=True) == ExecutionOutcome.UNKNOWN
    assert normalize_outcome("SOMETHING_NEW", success=False) == ExecutionOutcome.FAILED
    assert normalize_outcome("WORKFLOW", success=True) == ExecutionOutcome.UNKNOWN  # intermediate, never final


def test_outcome_distinctions_are_preserved():
    assert normalize_outcome("BLOCKED") == ExecutionOutcome.DENIED
    assert normalize_outcome("UNSUPPORTED") == ExecutionOutcome.UNSUPPORTED
    assert normalize_outcome("CONFIRMATION_REQUIRED") == ExecutionOutcome.AWAITING_CONFIRMATION
    kinds = {o: describe_record(ExecutionRecord(request_id="1", raw_message="x", outcome=o.value))["kind"] for o in ExecutionOutcome}
    assert kinds[ExecutionOutcome.AWAITING_CONFIRMATION] == "warn"   # not a failure
    assert kinds[ExecutionOutcome.UNSUPPORTED] == "warn"             # not a policy violation
    assert kinds[ExecutionOutcome.DENIED] == "bad"
    assert kinds[ExecutionOutcome.PARTIALLY_SUCCEEDED] == "warn"


def test_workflow_waiting_for_confirmation_is_recorded_as_awaiting_not_failed():
    controller = AssistantController()
    plan = Plan(steps=[
        PlanStep(id="s1", intent="read_clipboard", tool="clipboard"),
        PlanStep(id="s2", intent="write_clipboard", tool="clipboard", parameters={"text": "x"}, depends_on=["s1"]),
    ])
    with patch.object(controller.planner, "create_plan", return_value=plan), \
         patch("app.tools.clipboard.tool._read_clipboard_text", return_value="ok"):
        controller.process_message("run workflow")
    record = controller.history.list_records()[-1]
    assert record.effective_outcome == ExecutionOutcome.AWAITING_CONFIRMATION
    assert record.success is False
    assert controller.context_manager.pending_confirmation is not None


def test_failed_workflow_is_recorded_with_success_false():
    controller = AssistantController()
    plan = Plan(steps=[
        PlanStep(id="s1", intent="read_clipboard", tool="clipboard"),
        PlanStep(id="s2", intent="read_clipboard", tool="clipboard", depends_on=["s1"]),
    ])
    with patch.object(controller.planner, "create_plan", return_value=plan), \
         patch("app.tools.clipboard.tool._read_clipboard_text", side_effect=OSError("boom")):
        controller.process_message("run workflow")
    record = controller.history.list_records()[-1]
    assert record.success is False
    assert record.effective_outcome == ExecutionOutcome.FAILED


# ───────────────────────────── C: confirmation conflicts ─────────────────────────────

def _pending(controller, age=0.0):
    controller.context_manager.pending_confirmation = PendingConfirmation(
        plan=Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "first"}),
        request_id="r1", risk_level="MEDIUM", message="m", timestamp=time.time() - age,
    )
    return controller.context_manager.pending_confirmation


def test_single_step_confirmation_conflict_is_denied_not_success():
    controller = AssistantController()
    first = _pending(controller)
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "second"})
    with patch.object(controller.planner, "create_plan", return_value=plan):
        response = controller.process_message("copy second to clipboard")
    assert "already pending" in response
    record = controller.history.list_records()[-1]
    assert record.effective_outcome == ExecutionOutcome.DENIED
    assert record.success is False
    assert controller.context_manager.pending_confirmation is first


def test_workflow_confirmation_conflict_is_denied_not_awaiting_or_success():
    controller = AssistantController()
    first = _pending(controller)
    plan = Plan(steps=[
        PlanStep(id="s1", intent="read_clipboard", tool="clipboard"),
        PlanStep(id="s2", intent="write_clipboard", tool="clipboard", parameters={"text": "x"}, depends_on=["s1"]),
    ])
    with patch.object(controller.planner, "create_plan", return_value=plan), \
         patch("app.tools.clipboard.tool._read_clipboard_text", return_value="ok"):
        controller.process_message("run workflow")
    record = controller.history.list_records()[-1]
    assert record.effective_outcome == ExecutionOutcome.DENIED
    assert record.success is False
    assert controller.context_manager.pending_confirmation is first


def test_expired_confirmation_is_cancelled_with_success_false():
    controller = AssistantController()
    _pending(controller, age=controller.CONFIRMATION_TTL_SECONDS + 5)
    with patch("app.tools.clipboard.tool._write_clipboard_text") as write:
        controller.process_message("yes")
    write.assert_not_called()
    record = controller.history.list_records()[-1] if controller.history.list_records() else None
    assert record is None or (record.effective_outcome == ExecutionOutcome.CANCELLED and record.success is False)


def test_cancelled_request_is_recorded_with_success_false():
    controller = AssistantController()
    with patch.object(controller, "is_cancellation_requested", return_value=True), \
         patch.object(controller, "reset_cancellation"):
        response = controller.process_message("hello there")
    assert "cancelled" in response.lower()
    record = controller.history.list_records()[-1]
    assert record.effective_outcome == ExecutionOutcome.CANCELLED
    assert record.success is False


# ───────────────────────────── E: streaming callback lifecycle ─────────────────────────────

def _chat_tool(controller):
    return controller.executor._registry.get("llm")


def _stream(tokens, error=None):
    def generator(prompt):
        for token in tokens:
            yield token
        if error is not None:
            raise error
    return generator


def test_normal_non_streaming_response_has_no_callback():
    controller = AssistantController()
    with patch("app.llm.client.LLMClient.generate", return_value="plain reply"):
        reply = controller.process_message("hello")
    assert "plain reply" in reply
    assert _chat_tool(controller)._streaming_callback is None
    assert controller.is_streaming_active() is False


def test_successful_streaming_delivers_tokens_then_clears_callback():
    controller = AssistantController()
    received = []
    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream(["Hel", "lo"])):
        with controller.streaming(received.append):
            assert controller.is_streaming_active() is True
            controller.process_message("hello")
    assert "".join(received) == "Hello"
    assert controller.was_last_request_streamed() is True      # cleanup must not hide that it streamed
    assert controller.is_streaming_active() is False
    assert _chat_tool(controller)._streaming_callback is None


def test_exception_before_first_token_clears_callback():
    controller = AssistantController()
    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream([], RuntimeError("before"))):
        with controller.streaming(lambda t: None):
            controller.process_message("hello")       # controller converts errors into a response
    assert controller.is_streaming_active() is False


def test_exception_during_streaming_clears_callback_and_keeps_partial_tokens():
    controller = AssistantController()
    received = []
    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream(["par", "tial"], RuntimeError("mid"))):
        with controller.streaming(received.append):
            controller.process_message("hello")
    assert received[:2] == ["par", "tial"]
    assert controller.is_streaming_active() is False


def test_exception_escaping_the_with_block_still_clears_callback():
    controller = AssistantController()
    with pytest.raises(ValueError):
        with controller.streaming(lambda t: None):
            raise ValueError("worker crashed")
    assert controller.is_streaming_active() is False


def test_cancellation_stops_streaming_and_clears_callback():
    controller = AssistantController()
    received = []

    def callback(token):
        received.append(token)
        controller.request_cancellation()

    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream(["a", "b", "c", "d"])), \
         patch("app.llm.client.LLMClient.abort"):
        with controller.streaming(callback):
            controller.process_message("hello")
    assert received == ["a"]                      # stopped after the first token
    assert controller.is_streaming_active() is False


def test_request_after_a_failed_streaming_request_works():
    controller = AssistantController()
    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream([], RuntimeError("boom"))):
        with controller.streaming(lambda t: None):
            controller.process_message("first")
    # Next request: fresh callback, normal streaming.
    received = []
    with patch("app.llm.client.LLMClient.generate_stream", side_effect=_stream(["ok"])):
        with controller.streaming(received.append):
            controller.process_message("second")
    assert received == ["ok"]
    assert controller.is_streaming_active() is False


def test_streaming_context_restores_a_previous_callback():
    controller = AssistantController()
    outer = lambda t: None  # noqa: E731
    controller.set_streaming_callback(outer)
    with controller.streaming(lambda t: None):
        pass
    assert _chat_tool(controller)._streaming_callback is outer
