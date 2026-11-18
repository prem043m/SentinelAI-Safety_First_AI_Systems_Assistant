"""GUI Controller and background Worker for Sentinel Command Center.

Enforces:
1. Non-blocking UI thread (all backend execution runs on QThread worker).
2. Strict state machine transitions (IDLE, PROCESSING, STREAMING, CANCEL_REQUESTED, etc.).
3. Truthful cooperative cancellation (never fake cancelled).
4. Full telemetry and trace capture for collapsible execution traces.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from app.artifacts.models import Artifact
from app.config.settings import MODEL_NAME
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionRecord
from app.gui.state import AppState
from app.policy.version import POLICY_VERSION

if TYPE_CHECKING:
    from app.tools.filesystem.config import AllowedRoot
    from app.tools.filesystem.sandbox import SandboxConfig

logger = logging.getLogger("SentinelAI.GuiController")


class BackendWorker(QThread):
    """Executes AssistantController requests on a dedicated QThread."""

    token_emitted = Signal(str)
    finished = Signal(str, object)  # response_text, ExecutionRecord or None
    error_occurred = Signal(str, str)   # user_msg, request_id

    def __init__(self, controller: AssistantController, message: str) -> None:
        super().__init__()
        self.controller = controller
        self.message = message

    def run(self) -> None:
        """Execute request through the authoritative AssistantController.

        Called on the worker thread. Never touches UI thread directly.
        """
        try:
            # The streaming callback is scoped to this request and is always removed
            # afterwards (success, exception or cancellation) by the controller.
            if hasattr(self.controller, "streaming"):
                stream_ctx = self.controller.streaming(self._on_token)
            else:
                from contextlib import contextmanager

                @contextmanager
                def _fallback_streaming():
                    if hasattr(self.controller, "set_streaming_callback"):
                        self.controller.set_streaming_callback(self._on_token)
                    try:
                        yield
                    finally:
                        if hasattr(self.controller, "set_streaming_callback"):
                            self.controller.set_streaming_callback(None)

                stream_ctx = _fallback_streaming()

            with stream_ctx:
                response = self.controller.process_message(self.message)

            # Retrieve the latest ExecutionRecord from this run
            records = self.controller.history.list_records()
            latest_record = records[-1] if records else None

            self.finished.emit(response, latest_record)

        except Exception as exc:
            logger.error("Error during background execution: %s", exc, exc_info=True)
            from app.utils.error_sanitizer import format_user_error

            self.error_occurred.emit(format_user_error(exc), "ERR-SYS")

    def _on_token(self, token: str) -> None:
        """Streaming callback invoked on the worker thread — emits signal safely."""
        self.token_emitted.emit(token)


class GuiController(QObject):
    """Presentation controller coordinating GUI events with SentinelAI backend."""

    # UI State Signals
    state_changed = Signal(AppState)
    token_received = Signal(str)
    response_completed = Signal(str, object)  # text, ExecutionRecord
    confirmation_requested = Signal(str, str, str)  # intent, risk, prompt_message
    status_updated = Signal(dict)
    error_occurred = Signal(str, str)
    sandbox_updated = Signal()

    def __init__(self, controller: AssistantController | None = None) -> None:
        super().__init__()
        self.controller = controller or AssistantController()
        self._state: AppState = AppState.IDLE
        self._worker: BackendWorker | None = None
        self._tokens_streamed = False

    @property
    def state(self) -> AppState:
        return self._state

    def set_state(self, new_state: AppState) -> None:
        """Set state and notify observers."""
        if self._state != new_state:
            logger.info("GUI State: %s → %s", self._state.value, new_state.value)
            self._state = new_state
            self.state_changed.emit(new_state)

    def submit_message(self, message: str) -> bool:
        """Submit a user message to the backend pipeline.

        Returns:
            True if submission was accepted; False if already processing (duplicate rejected).
        """
        # Duplicate submission protection
        if self._state in (AppState.PROCESSING, AppState.STREAMING, AppState.CANCEL_REQUESTED):
            logger.warning("Submission rejected: in-flight request exists (state=%s)", self._state.value)
            return False

        trimmed = message.strip()
        if not trimmed:
            return False

        self._tokens_streamed = False
        self.set_state(AppState.PROCESSING)

        # Spawn worker on a dedicated QThread (subclass pattern — reliable on all Qt platforms)
        self._worker = BackendWorker(self.controller, trimmed)
        self._worker.token_emitted.connect(self._handle_token)
        self._worker.finished.connect(self._handle_finished)
        self._worker.error_occurred.connect(self._handle_error)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()
        return True

    def request_stop(self) -> None:
        """Request cooperative cancellation of the active operation.

        Sets CANCEL_REQUESTED state and signals the backend. The GUI transitions
        to CANCELLED only after the backend confirms cancellation.
        """
        if self._state not in (AppState.PROCESSING, AppState.STREAMING):
            logger.info("Stop ignored: not actively processing (state=%s)", self._state.value)
            return

        logger.info("User clicked STOP. Requesting immediate backend cancellation...")
        self.set_state(AppState.CANCEL_REQUESTED)
        self.controller.request_cancellation()

        # Immediate unblocking safety fallback: if thread takes > 400ms, force-terminate
        QTimer.singleShot(400, self._force_stop_if_stuck)

    def _force_stop_if_stuck(self) -> None:
        """Safety timeout handler: terminate worker thread if cancellation did not finish promptly."""
        if self._state == AppState.CANCEL_REQUESTED and self._worker is not None and self._worker.isRunning():
            logger.warning("Worker thread did not terminate within 400ms deadline; forcing termination.")
            try:
                self._worker.terminate()
                self._worker.wait(100)
            except Exception as exc:
                logger.debug("Error during worker force termination: %s", exc)
            self._handle_finished("[Generation stopped by user]", None)

    def approve_confirmation(self) -> bool:
        """Approve a pending confirmation through the backend lifecycle."""
        if self.controller.context_manager.pending_confirmation is None:
            return False
        return self.submit_message("yes")

    def cancel_confirmation(self) -> bool:
        """Cancel a pending confirmation through the backend lifecycle."""
        if self.controller.context_manager.pending_confirmation is None:
            return False
        return self.submit_message("no")

    def warm_up(self) -> dict[str, Any]:
        """Check Ollama connectivity and model health status."""
        try:
            status = self.controller.warm_up()
            tool_count = 0
            if hasattr(self.controller.executor, "_registry"):
                tool_count = len(self.controller.executor._registry)
            status_data = {
                "ollama_connected": status.get("connected", False),
                "model_installed": status.get("model_installed", False),
                "model_name": MODEL_NAME,
                "policy_active": True,
                "policy_version": POLICY_VERSION,
                "tools_ready": tool_count,
                "workflow_status": "Idle",
                "details": status.get("details", {}),
            }
            self.status_updated.emit(status_data)
            return status_data
        except Exception as exc:
            logger.warning("Warm-up failed: %s", exc)
            fallback = {
                "ollama_connected": False,
                "model_installed": False,
                "model_name": MODEL_NAME,
                "policy_active": True,
                "policy_version": POLICY_VERSION,
                "tools_ready": 0,
                "workflow_status": "Idle",
                "error": str(exc),
            }
            self.status_updated.emit(fallback)
            return fallback

    def get_artifacts(self) -> Sequence[Artifact]:
        """Retrieve all session artifacts from ArtifactStore."""
        return self.controller.context_manager.artifact_store.list_all()

    def get_history_records(self) -> Sequence[ExecutionRecord]:
        """Retrieve all execution history records."""
        return self.controller.history.list_records()

    def clear_session(self) -> None:
        """Clear conversation context, artifacts, and history."""
        self.controller.context_manager.clear()
        self.controller.history.clear()
        self.set_state(AppState.IDLE)

    # ── Archon Sandbox Management API (Phase A7) ───────────────────

    @property
    def sandbox_config(self) -> SandboxConfig:
        """Access the underlying SandboxConfig authority instance."""
        return self.controller.authority.sandbox_config

    def get_sandbox_roots(self) -> list[dict[str, Any]]:
        """Retrieve approved roots list from Archon authority."""
        return self.controller.authority.list_roots()

    def add_sandbox_root(
        self,
        path: str | Path,
        readable: bool = True,
        writable: bool = False,
        deletable: bool = False,
    ) -> AllowedRoot:
        """Add an approved filesystem root to SandboxConfig."""
        root = self.sandbox_config.add_root(
            path=path,
            readable=readable,
            writable=writable,
            deletable=deletable,
        )
        self.sandbox_updated.emit()
        return root

    def remove_sandbox_root(self, path: str | Path) -> bool:
        """Remove an approved filesystem root from SandboxConfig."""
        removed = self.sandbox_config.remove_root(path)
        if removed:
            self.sandbox_updated.emit()
        return removed

    def clear_sandbox_roots(self) -> None:
        """Clear all approved roots from SandboxConfig (revert to deny-all)."""
        self.sandbox_config.clear()
        self.sandbox_updated.emit()

    # ── Signal Handlers (run on GUI thread via Qt queued connections) ─

    def _handle_token(self, token: str) -> None:
        if self._state == AppState.PROCESSING:
            self.set_state(AppState.STREAMING)
        self._tokens_streamed = True
        self.token_received.emit(token)

    def _handle_finished(self, response: str, record: Any) -> None:
        """Handle completion — only transition to CANCELLED when backend confirms."""
        # Check if pending confirmation was set by the backend
        pending = self.controller.context_manager.pending_confirmation
        if pending is not None and "Confirmation required" in response:
            self.set_state(AppState.WAITING_CONFIRMATION)
            self.confirmation_requested.emit(
                pending.plan.intent,
                pending.risk_level,
                pending.message,
            )
            return

        # Determine if backend truly cancelled vs completed
        was_cancelled = (
            self.controller.is_cancellation_requested()
            and (
                "[Generation stopped by user]" in response
                or "cancelled by user" in response.lower()
                or (
                    record
                    and getattr(record, "tool_result", None)
                    and getattr(record.tool_result, "data", {}).get("cancelled")
                )
            )
        )

        if was_cancelled:
            self.set_state(AppState.CANCELLED)
        else:
            self.set_state(AppState.COMPLETED)

        self.response_completed.emit(response, record)
        self.set_state(AppState.IDLE)

    def _handle_error(self, message: str, request_id: str) -> None:
        self.set_state(AppState.FAILED)
        self.error_occurred.emit(message, request_id)
        self.set_state(AppState.IDLE)
