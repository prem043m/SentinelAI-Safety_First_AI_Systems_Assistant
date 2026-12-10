"""Phase 0 Task 5 tests: cancelled streaming chat outcome and notice isolation."""

from __future__ import annotations

from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionOutcome
from app.models.plan import Plan
from app.tools.executor import ToolExecutor
from app.tools.result import ExecutionResult


class _CancelledChatTool:
    def execute(self, plan: Plan) -> ExecutionResult:
        return ExecutionResult(
            success=True,
            message="partial\n\n[Generation stopped by user]",
            data={"type": "chat", "cancelled": True},
        )


def test_cancelled_chat_recorded_cancelled() -> None:
    controller = AssistantController(
        executor=ToolExecutor({"llm": _CancelledChatTool()}),
    )

    response = controller.process_message("hello")
    assert "partial" in response

    records = controller.history.list_records()
    assert len(records) == 1
    assert records[-1].outcome == ExecutionOutcome.CANCELLED.value
    assert records[-1].success is False

    # Partial cancelled text must be kept as a notice (visible in history(), excluded from prompt_history()).
    all_entries = controller.context_manager.history()
    assert any("partial" in e.content and e.metadata.get("notice") is True for e in all_entries)
    prompt_entries = controller.context_manager.prompt_history()
    assert all("partial" not in e.content for e in prompt_entries)
