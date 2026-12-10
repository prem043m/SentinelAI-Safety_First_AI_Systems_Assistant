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


def test_stream_ending_cleanly_after_cancel_is_recorded_cancelled() -> None:
    """When abort() closes the stream between tokens without yielding again, record CANCELLED."""
    import threading
    from unittest.mock import patch

    gate = threading.Event()
    controller = AssistantController()

    def stream_then_close(prompt: str):
        yield "tok1"
        gate.wait(timeout=2.0)

    def abort_stream() -> None:
        gate.set()

    def request_cancel_after_first_token(token: str) -> None:
        controller.request_cancellation()

    with patch("app.llm.client.LLMClient.generate_stream", side_effect=stream_then_close), \
         patch("app.llm.client.LLMClient.abort", side_effect=abort_stream):
        with controller.streaming(request_cancel_after_first_token):
            response = controller.process_message("hello")

    assert "[Generation stopped by user]" in response
    rec = controller.history.list_records()[-1]
    assert rec.outcome == ExecutionOutcome.CANCELLED.value
    assert rec.success is False
