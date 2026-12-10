"""Regression test suite for BUG-01: Confirmed execution return value and outcome tracking.

Verifies:
1. Single-step operation confirmed and executed successfully returns actual result.
2. Single-step operation confirmed but execution fails returns error message with success=False.
3. User rejects confirmation ("no") cancels cleanly.
4. User cancels confirmation using synonyms ("cancel", "stop").
5. Policy Engine denies operation during re-evaluation, blocking execution.
6. Workflow confirmation continues to work properly.
7. GUI receives correct non-None structured response and ExecutionRecord.
8. Confirmed operation is executed exactly once.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from app.controller.assistant_controller import AssistantController
from app.models.plan import Plan, PlanOutcome, PlanStep
from app.models.policy_decision import PolicyDecision
from app.policy.risk import RiskLevel
from app.tools.result import ExecutionResult


@pytest.fixture()
def controller() -> AssistantController:
    return AssistantController()


class TestBUG01ConfirmedExecution:
    """BUG-01 Regression Suite: Confirmation lifecycle, execution, and return values."""

    def test_single_step_confirmed_and_executed_successfully(self, controller: AssistantController) -> None:
        """Requirement 1 & 3: Confirmed operation returns actual execution result to caller."""
        with patch("app.tools.clipboard.tool._write_clipboard_text"):
            prompt_res = controller.process_message("write Hello World to clipboard")
            assert "Confirmation required" in prompt_res
            assert controller.context_manager.pending_confirmation is not None

            # Approve confirmation
            confirm_res = controller.process_message("yes")

            # Must return actual execution result message, NOT None
            assert confirm_res is not None
            assert isinstance(confirm_res, str)
            assert "Copied" in confirm_res or "clipboard" in confirm_res.lower()

            # Verify pending confirmation is cleared
            assert controller.context_manager.pending_confirmation is None

            # Verify history record accurately reflects success
            records = controller.history.list_records()
            assert len(records) >= 2
            confirm_record = records[-1]
            assert confirm_record.success is True
            assert confirm_record.tool_result is not None
            assert confirm_record.tool_result.success is True

    def test_single_step_confirmed_but_execution_fails(self, controller: AssistantController) -> None:
        """Requirement 2: Confirmed operation that fails returns error result with success=False."""
        prompt_res = controller.process_message("write confidential data to clipboard")
        assert "Confirmation required" in prompt_res
        assert controller.context_manager.pending_confirmation is not None

        # Simulate OS error during clipboard write
        with patch(
            "app.tools.clipboard.tool._write_clipboard_text",
            side_effect=OSError("Clipboard is locked by another process"),
        ):
            confirm_res = controller.process_message("yes")

            assert confirm_res is not None
            assert isinstance(confirm_res, str)
            assert "Failed to write to clipboard" in confirm_res

            # State cleared
            assert controller.context_manager.pending_confirmation is None

            # History record must record success=False accurately (not fabricated success)
            records = controller.history.list_records()
            confirm_record = records[-1]
            assert confirm_record.success is False
            assert confirm_record.tool_result is not None
            assert confirm_record.tool_result.success is False

    def test_user_rejects_confirmation(self, controller: AssistantController) -> None:
        """Requirement 8: User rejects confirmation ('no') -> distinguishable as cancelled."""
        with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
            controller.process_message("write secret to clipboard")
            assert controller.context_manager.pending_confirmation is not None

            res = controller.process_message("no")

            assert res is not None
            assert "cancelled" in res.lower()
            mock_write.assert_not_called()
            assert controller.context_manager.pending_confirmation is None

            # Execution history records failure/cancelled
            records = controller.history.list_records()
            assert records[-1].success is False

    def test_user_cancels_confirmation_synonyms(self, controller: AssistantController) -> None:
        """Requirement 8: Synonyms 'cancel' and 'stop' clear confirmation cleanly."""
        for synonym in ("cancel", "stop", "cancel it", "don't"):
            controller.process_message("write token to clipboard")
            assert controller.context_manager.pending_confirmation is not None

            res = controller.process_message(synonym)
            assert "cancelled" in res.lower()
            assert controller.context_manager.pending_confirmation is None
            assert controller.history.list_records()[-1].success is False

    def test_policy_engine_denies_confirmed_operation(self, controller: AssistantController) -> None:
        """Requirement 7: Policy Engine re-evaluation active; denial blocks execution."""
        controller.process_message("write sensitive item to clipboard")
        assert controller.context_manager.pending_confirmation is not None

        # Policy changes to block during re-evaluation
        denied_decision = PolicyDecision(
            allowed=False,
            risk=RiskLevel.HIGH,
            confirmation_required=False,
            reason="Blocked by administrative policy override",
        )
        with patch.object(controller.policy, "evaluate", return_value=denied_decision), \
             patch.object(controller.executor, "execute") as mock_exec:
            res = controller.process_message("yes")

            mock_exec.assert_not_called()
            assert res is not None
            assert "Blocked by Policy Engine" in res
            assert "Blocked by administrative policy override" in res

            # History record reflects failure
            records = controller.history.list_records()
            assert records[-1].success is False

    def test_workflow_confirmation_continues_to_work(self, controller: AssistantController) -> None:
        """Requirement 6: Multi-step workflow confirmation functions correctly."""
        step1 = PlanStep(id="step-1", intent="read_clipboard", tool="clipboard")
        step2 = PlanStep(
            id="step-2",
            intent="write_clipboard",
            tool="clipboard",
            parameters={"text": "workflow test"},
            depends_on=["step-1"],
        )
        wf_plan = Plan(steps=[step1, step2], plan_id="wf-test-01")

        with patch.object(controller.planner, "create_plan", return_value=wf_plan), \
             patch("app.tools.clipboard.tool._read_clipboard_text", return_value="initial"), \
             patch("app.tools.clipboard.tool._write_clipboard_text"):
            # Execute step 1, pause at step 2 (requires confirmation)
            res1 = controller.process_message("run workflow")
            assert "Confirmation required" in res1
            assert controller.context_manager.pending_confirmation is not None

            # Resume workflow on confirmation
            res2 = controller.process_message("yes")
            assert res2 is not None
            assert controller.context_manager.pending_confirmation is None
            records = controller.history.list_records()
            assert records[-1].success is True

    def test_gui_receives_correct_structured_result(self, controller: AssistantController) -> None:
        """Requirement 9: Confirmed execution produces valid response and record for GUI."""
        with patch("app.tools.clipboard.tool._write_clipboard_text"):
            controller.process_message("write GUI text to clipboard")
            response = controller.process_message("yes")

            # Check that response is non-empty string and not None
            assert response is not None
            assert isinstance(response, str)
            assert len(response) > 0

            # Check that latest ExecutionRecord is populated with tool_result
            records = controller.history.list_records()
            latest = records[-1]
            assert latest.tool_result is not None
            assert latest.tool_result.success is True
            assert latest.tool_result.message == response

    def test_operation_is_executed_exactly_once(self, controller: AssistantController) -> None:
        """Requirement 6 & 8: Confirmed operation is executed exactly once."""
        with patch("app.tools.clipboard.tool._write_clipboard_text") as mock_write:
            # 1. Initial request -> confirmation required, NO write executed yet
            controller.process_message("write unique payload to clipboard")
            mock_write.assert_not_called()

            # 2. Confirmation approval -> executed exactly once
            controller.process_message("yes")
            assert mock_write.call_count == 1
            mock_write.assert_called_once_with("unique payload")

            # 3. Subsequent 'yes' -> does NOT execute again (replay prevented)
            controller.process_message("yes")
            assert mock_write.call_count == 1
