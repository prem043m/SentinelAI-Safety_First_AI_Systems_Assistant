"""Phase 0 Task 6 tests: cooperative worker thread lifecycle without QThread.terminate."""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock

from PySide6.QtCore import QCoreApplication, QThread
from PySide6.QtGui import QCloseEvent

from app.context.manager import ContextManager, PendingConfirmation
from app.controller.assistant_controller import AssistantController
from app.gui.controllers.gui_controller import BackendWorker, GuiController
from app.gui.state import AppState
from app.gui.views.main_window import MainWindow
from app.models.plan import Plan


def test_worker_does_not_shadow_qthread_finished() -> None:
    assert BackendWorker.finished is QThread.finished
    assert hasattr(BackendWorker, "completed")


def test_stuck_worker_is_never_terminated(qapp) -> None:
    backend = MagicMock(spec=AssistantController)
    backend.context_manager = ContextManager()
    backend.history = MagicMock()
    backend.history.list_records.return_value = []

    ctrl = GuiController(controller=backend)
    statuses: list[dict] = []
    ctrl.status_updated.connect(statuses.append)

    class _FakeStuckWorker:
        def isRunning(self) -> bool:
            return True

        def terminate(self) -> None:
            raise AssertionError("QThread.terminate() must never be called")

    ctrl._worker = _FakeStuckWorker()  # type: ignore[assignment]
    ctrl.set_state(AppState.PROCESSING)

    ctrl.request_stop()
    assert ctrl.state == AppState.CANCEL_REQUESTED

    # Trigger the 400ms deadline check directly — worker must NOT be terminated
    ctrl._force_stop_if_stuck()

    assert ctrl.state == AppState.CANCEL_REQUESTED
    assert any(s.get("workflow_status") == "Stopping..." for s in statuses)

    # Only when the worker completes does state move to CANCELLED -> IDLE
    backend.is_cancellation_requested.return_value = True
    ctrl._on_worker_completed("[Generation stopped by user]", None)
    assert ctrl.state == AppState.IDLE


def test_stop_during_pending_confirmation_returns_idle(qapp) -> None:
    ctx = ContextManager()
    ctx.pending_confirmation = PendingConfirmation(
        plan=Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hi"}),
        request_id="req-1",
        risk_level="MEDIUM",
        message="Confirmation required.",
        timestamp=time.time(),
    )
    backend = AssistantController(context_manager=ctx)
    ctrl = GuiController(controller=backend)
    ctrl.set_state(AppState.WAITING_CONFIRMATION)

    ctrl.request_stop()

    assert ctrl.state == AppState.IDLE
    assert ctx.pending_confirmation is None


def test_close_waits_for_worker(qapp) -> None:
    release = threading.Event()

    class _SlowController(AssistantController):
        def process_message(self, message: str) -> str:
            release.wait(timeout=2.0)
            return "[Generation stopped by user]"

        def request_cancellation(self) -> None:
            super().request_cancellation()
            release.set()

    ctrl = GuiController(controller=_SlowController())
    ctrl.warm_up = MagicMock(return_value={"ollama_connected": False})  # type: ignore[method-assign]
    win = MainWindow(controller=ctrl)

    with MagicMock() as _:
        shutdown_called = []
        orig_shutdown = ctrl.shutdown

        def spy_shutdown(timeout_ms: int = 3000) -> bool:
            result = orig_shutdown(timeout_ms=timeout_ms)
            shutdown_called.append(result)
            return result

        ctrl.shutdown = spy_shutdown  # type: ignore[method-assign]
        ctrl.submit_message("hello")
        QCoreApplication.processEvents()

        event = QCloseEvent()
        win.closeEvent(event)

        assert event.isAccepted()
        assert shutdown_called == [True]
