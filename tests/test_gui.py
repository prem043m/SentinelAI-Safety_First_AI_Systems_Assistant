"""Comprehensive tests for the SentinelAI Command Center GUI.

Validates:
1. Top bar status indicators.
2. State machine transitions + duplicate submission protection.
3. Warm-up gracefully handles offline Ollama.
4. Composer button state changes.
5. MANDATORY negative fake-cancellation test.
6. Confirmation lifecycle (approve / cancel through AssistantController).
7. Collapsible execution trace and 'Explain What Happened'.
8. Artifact cards and detail dialog.
9. Workflow view step rendering.
10. MainWindow launch / view switching / safe close.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

from app.artifacts.models import Artifact, ExecutionArtifactType
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionHistory, ExecutionRecord
from app.gui.controllers.gui_controller import GuiController
from app.gui.state import AppState, ViewMode
from app.gui.views.main_window import MainWindow
from app.gui.widgets.artifact_view import ArtifactCard, ArtifactDetailDialog
from app.gui.widgets.composer import Composer
from app.gui.widgets.confirmation_dialog import ConfirmationBanner
from app.gui.widgets.top_bar import TopBar
from app.gui.widgets.trace_widget import TraceWidget
from app.gui.widgets.workflow_view import WorkflowView
from app.models.plan import Plan, PlanStep
from app.policy.engine import PolicyDecision
from app.policy.risk import RiskLevel
from app.tools.result import ExecutionResult
from app.workflows.workflow_executor import WorkflowResult, WorkflowStepResult, WorkflowStepStatus


@pytest.fixture(scope="session")
def qapp():
    """Ensure a singleton QApplication for all GUI tests."""
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)


def _pump_events(timeout_s: float = 3.0) -> None:
    """Process Qt events for up to timeout_s seconds."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def _wait_for_idle(ctrl: GuiController, timeout_s: float = 5.0) -> None:
    """Spin-wait until GuiController returns to IDLE."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if ctrl.state == AppState.IDLE:
            return
        time.sleep(0.01)


# ── Test 1: TopBar Status Indicators ─────────────────────────────────────────

def test_top_bar_status_updates(qapp):
    """TopBar must correctly format real-time Sentinel status indicators."""
    top_bar = TopBar()
    top_bar.update_status({
        "ollama_connected": True,
        "model_name": "llama3.2:1b",
        "policy_version": "1.0",
        "tools_ready": 12,
        "workflow_status": "Running",
    })
    assert "● Ollama: llama3.2:1b" in top_bar.ollama_status.text()
    assert "Policy: Active (v1.0)" in top_bar.policy_status.text()
    assert "Tools: 12 Ready" in top_bar.tools_status.text()
    assert "Workflow: Running" in top_bar.workflow_status.text()

    top_bar.update_status({"ollama_connected": False, "workflow_status": "Idle"})
    assert "○ Ollama: Disconnected" in top_bar.ollama_status.text()
    assert "Workflow: Idle" in top_bar.workflow_status.text()


# ── Test 2: State Machine + Duplicate Protection ──────────────────────────────

def test_gui_state_transitions_and_duplicate_protection(qapp):
    """State machine transitions and duplicate submission rejection."""
    backend = MagicMock(spec=AssistantController)
    backend.process_message = MagicMock(return_value="Done")
    backend.context_manager = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.history = MagicMock()
    backend.history.list_records = MagicMock(return_value=[])
    backend.is_cancellation_requested = MagicMock(return_value=False)
    backend.request_cancellation = MagicMock()
    backend.reset_cancellation = MagicMock()

    ctrl = GuiController(controller=backend)
    assert ctrl.state == AppState.IDLE

    accepted = ctrl.submit_message("Hello")
    assert accepted is True
    assert ctrl.state in (AppState.PROCESSING, AppState.STREAMING)

    # Duplicate submission must be rejected
    rejected = ctrl.submit_message("Duplicate")
    assert rejected is False

    _wait_for_idle(ctrl, timeout_s=10.0)
    assert ctrl.state == AppState.IDLE


# ── Test 3: Warm-up Offline Tolerance ────────────────────────────────────────

def test_gui_warm_up_offline_does_not_crash(qapp):
    """Ollama offline must not crash the application."""
    backend = MagicMock(spec=AssistantController)
    backend.warm_up.side_effect = ConnectionError("Ollama unreachable")
    backend.executor = MagicMock()

    ctrl = GuiController(controller=backend)
    status = ctrl.warm_up()

    assert status["ollama_connected"] is False
    assert "Ollama unreachable" in status.get("error", "")


# ── Test 4: Composer Button States ───────────────────────────────────────────

def test_composer_state_updates(qapp):
    """Composer must reflect Send/Stop/Cancelling states correctly."""
    c = Composer()
    assert c.action_btn.text() == "Send"

    c.update_state(AppState.PROCESSING)
    assert c.action_btn.text() == "Stop"
    assert c.action_btn.isEnabled() is True

    c.update_state(AppState.STREAMING)
    assert c.action_btn.text() == "Stop"

    c.update_state(AppState.CANCEL_REQUESTED)
    assert c.action_btn.text() == "Cancelling..."
    assert c.action_btn.isEnabled() is False

    c.update_state(AppState.IDLE)
    assert c.action_btn.text() == "Send"
    assert c.action_btn.isEnabled() is True


# ── Test 5: MANDATORY NEGATIVE Fake-Cancellation Test ─────────────────────────

def test_mandatory_negative_fake_cancellation(qapp):
    """MANDATORY: STOP must NOT fake cancellation.

    Sequence:
    1. Submit → PROCESSING
    2. Press STOP → CANCEL_REQUESTED (must NOT jump to CANCELLED yet)
    3. Backend observes flag and returns truthfully
    4. Only then: CANCELLED → IDLE
    """
    # Track cancellation flag state at moment STOP was pressed
    cancel_observed = threading.Event()
    state_at_stop = []

    class SlowBackend:
        """Simulates a backend that sees cancellation after some delay."""
        context_manager = MagicMock()
        history = MagicMock()
        _cancellation_requested = False

        def warm_up(self):
            return {}

        def process_message(self, msg):
            # Simulate token streaming while checking cancellation
            for _ in range(30):
                if self._cancellation_requested:
                    cancel_observed.set()
                    return "[Generation stopped by user]"
                time.sleep(0.02)
            return "Completed normally"

        def set_streaming_callback(self, cb):
            self._streaming_callback = cb

        def request_cancellation(self):
            self._cancellation_requested = True

        def reset_cancellation(self):
            self._cancellation_requested = False

        def is_cancellation_requested(self):
            return self._cancellation_requested

    slow_backend = SlowBackend()
    slow_backend.context_manager.pending_confirmation = None
    slow_backend.history.list_records = MagicMock(return_value=[])

    ctrl = GuiController(controller=slow_backend)

    # 1. Start
    ctrl.submit_message("Generate something long")
    assert ctrl.state in (AppState.PROCESSING, AppState.STREAMING)

    # Give backend a tiny slice to start
    _pump_events(0.1)

    # 2. Press STOP
    ctrl.request_stop()

    # 3. CRITICAL: state MUST be CANCEL_REQUESTED, NOT CANCELLED yet
    assert ctrl.state == AppState.CANCEL_REQUESTED, (
        f"FAILED negative test: GUI jumped to {ctrl.state} before backend confirmed!"
    )

    # 4. Wait for backend to observe and confirm
    cancel_observed.wait(timeout=5.0)
    assert cancel_observed.is_set(), "Backend never observed cancellation flag"

    # 5. Wait for IDLE
    _wait_for_idle(ctrl, timeout_s=5.0)
    assert ctrl.state == AppState.IDLE


# ── Test 6: Confirmation Lifecycle ───────────────────────────────────────────

def test_confirmation_lifecycle_approve_cancel(qapp):
    """Approve / cancel must route strictly through nonce-bound resolve_confirmation, not text."""
    backend = MagicMock(spec=AssistantController)
    pending = MagicMock()
    pending.nonce = "nonce-test-123"
    backend.context_manager = MagicMock()
    backend.context_manager.pending_confirmation = pending
    backend.history = MagicMock()
    backend.history.list_records.return_value = []
    backend.is_cancellation_requested.return_value = False
    backend.resolve_confirmation.return_value = "Done"

    ctrl = GuiController(controller=backend)

    with patch.object(ctrl, "submit_message", side_effect=AssertionError("must not submit text")):
        assert ctrl.approve_confirmation() is True
        _wait_for_idle(ctrl, timeout_s=5.0)
        backend.resolve_confirmation.assert_called_once_with("nonce-test-123", True)

    backend.resolve_confirmation.reset_mock()
    with patch.object(ctrl, "submit_message", side_effect=AssertionError("must not submit text")):
        assert ctrl.cancel_confirmation() is True
        _wait_for_idle(ctrl, timeout_s=5.0)
        backend.resolve_confirmation.assert_called_once_with("nonce-test-123", False)


# ── Test 7: Trace Widget Rendering ───────────────────────────────────────────

def test_collapsible_trace_and_explain_what_happened(qapp):
    """TraceWidget must render latency numbers and toggle expanded sections."""
    record = ExecutionRecord(
        request_id="REQ-TEST-42",
        raw_message="Read my clipboard",
        plan=Plan(intent="read_clipboard", tool="clipboard", parameters={}),
        policy_decision=PolicyDecision(allowed=True, risk=RiskLevel.LOW, confirmation_required=False),
        tool_result=ExecutionResult(success=True, message="Sample clipboard text"),
        timings={"planning": 12.0, "policy_evaluation": 1.5, "tool_execution": 42.0, "total": 55.5},
    )

    trace = TraceWidget(record=record)
    assert "55.5 ms" in trace.status_badge.text()
    assert "REQ-TEST-42" in trace.req_label.text()

    # Initially collapsed
    assert trace.explain_box.isHidden()
    assert trace.trace_box.isHidden()

    trace._toggle_explain()
    assert not trace.explain_box.isHidden()
    assert trace._is_explain_open is True

    trace._toggle_trace()
    assert not trace.trace_box.isHidden()
    assert trace._is_trace_open is True


# ── Test 8: Artifact Cards ───────────────────────────────────────────────────

def test_artifact_cards_and_detail_dialog(qapp):
    """ArtifactCard and ArtifactDetailDialog must render artifact data correctly."""
    art = Artifact(
        id="ART-999",
        name="Clipboard Snapshot",
        type=ExecutionArtifactType.CLIPBOARD,
        content="Sensitive clipboard content",
        request_id="REQ-100",
        timestamp=1700000000.0,
    )

    card = ArtifactCard(art)
    assert card.artifact.id == "ART-999"

    dlg = ArtifactDetailDialog(art)
    assert "ART-999" in dlg.windowTitle()


# ── Test 9: Workflow View ────────────────────────────────────────────────────

def test_workflow_view_renders_steps(qapp):
    """WorkflowView must render step cards and enable Stop button when running."""
    view = WorkflowView()
    wf_result = WorkflowResult(
        plan_id="plan-wf-1",
        status="RUNNING",
        step_results=[
            WorkflowStepResult("s1", "Read config", "filesystem", WorkflowStepStatus.SUCCESS),
            WorkflowStepResult("s2", "Scan deps", "terminal", WorkflowStepStatus.BLOCKED),
            WorkflowStepResult("s3", "Generate report", "llm", WorkflowStepStatus.CANCELLED, reason="Cancelled by user"),
        ],
    )
    view.update_workflow(wf_result, is_running=True)
    assert view.stop_btn.isEnabled() is True

    # Idle workflow disables stop button
    view.update_workflow(WorkflowResult("plan-wf-2", "COMPLETED", []), is_running=False)
    assert view.stop_btn.isEnabled() is False


# ── Test 10: MainWindow Launch + View Switching ───────────────────────────────

def test_main_window_launch_and_view_switching(qapp):
    """MainWindow must launch cleanly, switch all 5 views, and close safely."""
    # Use plain MagicMock (no spec) so instance attrs like history and executor are auto-created
    backend = MagicMock()
    backend.warm_up.return_value = {"connected": True}
    backend.context_manager = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.context_manager.artifact_store.list_all.return_value = []
    backend.history.list_records.return_value = []
    backend.executor = MagicMock()
    backend.executor._registry = {}

    ctrl = GuiController(controller=backend)

    with patch.object(ctrl, "warm_up", return_value={}):
        window = MainWindow(controller=ctrl)

    assert window.windowTitle() == "SentinelAI — Command Center"
    assert window.view_stack.count() == 5

    for mode, expected_idx in [
        (ViewMode.WORKFLOWS, 1),
        (ViewMode.ARTIFACTS, 2),
        (ViewMode.ACTIVITY, 3),
        (ViewMode.SETTINGS, 4),
        (ViewMode.CHAT, 0),
    ]:
        window._switch_view(mode)
        assert window.view_stack.currentIndex() == expected_idx

    window.close()


# ── Test 11: Confirmation Banner Signals ─────────────────────────────────────

def test_confirmation_banner_disables_buttons_after_click(qapp):
    """Confirmation banner must disable both buttons after a single approve click."""
    banner = ConfirmationBanner("read_clipboard", "MEDIUM", "Confirm?")

    approved_events = []
    banner.approved.connect(lambda: approved_events.append(True))

    banner._on_approve()

    assert not banner.approve_btn.isEnabled()
    assert not banner.cancel_btn.isEnabled()
    assert len(approved_events) == 1
