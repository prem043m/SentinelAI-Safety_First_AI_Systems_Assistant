"""Phase 0 Task 7 tests: confirmations bound to plan hash and single-use nonce."""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QCoreApplication

from app.context.manager import ContextManager, PendingConfirmation
from app.controller.assistant_controller import AssistantController
from app.gui.controllers.gui_controller import GuiController
from app.gui.state import AppState
from app.models.plan import Plan
from app.policy.confirmation import compute_plan_hash
from app.tools.executor import ToolExecutor
from app.tools.result import ExecutionResult


class _CountingClipboardTool:
    def __init__(self) -> None:
        self.calls: list[Plan] = []
        self.gate: threading.Event | None = None

    def execute(self, plan: Plan) -> ExecutionResult:
        if self.gate is not None:
            self.gate.wait(timeout=2.0)
        self.calls.append(plan)
        return ExecutionResult(success=True, message="Copied")


def test_plan_hash_changes_when_parameters_change() -> None:
    p1 = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})
    p2 = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "world"})
    p1_same = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})

    h1 = compute_plan_hash(p1)
    h2 = compute_plan_hash(p2)
    assert isinstance(h1, str) and len(h1) == 64
    assert h1 == compute_plan_hash(p1_same)
    assert h1 != h2


def test_wrong_nonce_refused_and_pending_kept() -> None:
    tool = _CountingClipboardTool()
    controller = AssistantController(executor=ToolExecutor({"clipboard": tool}))
    resp = controller.process_message("copy hello to clipboard")
    assert "Confirmation required" in resp
    pending = controller.context_manager.pending_confirmation
    assert pending is not None

    refusal = controller.resolve_confirmation("wrong-nonce-0000", True)
    assert "nonce" in refusal.lower() or "blocked" in refusal.lower()
    assert controller.context_manager.pending_confirmation is pending
    assert tool.calls == []


def test_nonce_is_single_use() -> None:
    tool = _CountingClipboardTool()
    controller = AssistantController(executor=ToolExecutor({"clipboard": tool}))
    controller.process_message("copy hello to clipboard")
    pending = controller.context_manager.pending_confirmation
    assert pending is not None
    nonce = pending.nonce

    first = controller.resolve_confirmation(nonce, True)
    assert first == "Copied"
    assert len(tool.calls) == 1

    second = controller.resolve_confirmation(nonce, True)
    assert len(tool.calls) == 1
    assert "pending" in second.lower() or "used" in second.lower() or "no operation" in second.lower()


def test_tampered_pending_plan_refused() -> None:
    tool = _CountingClipboardTool()
    controller = AssistantController(executor=ToolExecutor({"clipboard": tool}))
    controller.process_message("copy hello to clipboard")
    pending = controller.context_manager.pending_confirmation
    assert pending is not None

    # Tamper with the stored plan parameters after confirmation was created
    pending.plan.parameters["text"] = "evil payload"

    resp = controller.resolve_confirmation(pending.nonce, True)
    assert "blocked" in resp.lower()
    assert tool.calls == []
    assert controller.context_manager.pending_confirmation is None


def test_expired_confirmation_refused_with_message() -> None:
    tool = _CountingClipboardTool()
    ctx = ContextManager()
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "stale"})
    pending = PendingConfirmation(
        plan=plan,
        request_id="req-old",
        risk_level="MEDIUM",
        message="Confirmation required.",
        timestamp=time.time() - 301,
        plan_hash=compute_plan_hash(plan),
        nonce="abc123",
    )
    ctx.pending_confirmation = pending
    controller = AssistantController(
        executor=ToolExecutor({"clipboard": tool}),
        context_manager=ctx,
    )

    resp = controller.resolve_confirmation("abc123", True)
    assert "expired" in resp.lower()
    assert tool.calls == []
    assert ctx.pending_confirmation is None


def test_double_approve_executes_once() -> None:
    tool = _CountingClipboardTool()
    controller = AssistantController(executor=ToolExecutor({"clipboard": tool}))
    controller.process_message("copy hello to clipboard")
    pending = controller.context_manager.pending_confirmation
    assert pending is not None
    nonce = pending.nonce

    barrier = threading.Barrier(2)
    results: list[str] = []

    def worker() -> None:
        barrier.wait()
        results.append(controller.resolve_confirmation(nonce, True))

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert len(tool.calls) == 1
    assert len(results) == 2


def test_gui_approve_uses_nonce_not_text(qapp) -> None:
    tool = _CountingClipboardTool()
    backend = AssistantController(executor=ToolExecutor({"clipboard": tool}))
    backend.process_message("copy hello to clipboard")
    pending = backend.context_manager.pending_confirmation
    assert pending is not None
    expected_nonce = pending.nonce

    ctrl = GuiController(controller=backend)
    with patch.object(ctrl, "submit_message", side_effect=AssertionError("submit_message must not be called")), \
         patch.object(backend, "resolve_confirmation", wraps=backend.resolve_confirmation) as spy_resolve:
        accepted = ctrl.approve_confirmation()
        assert accepted is True

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and ctrl.state != AppState.IDLE:
            QCoreApplication.processEvents()
            time.sleep(0.01)

        spy_resolve.assert_called_once_with(expected_nonce, True)
    assert len(tool.calls) == 1
