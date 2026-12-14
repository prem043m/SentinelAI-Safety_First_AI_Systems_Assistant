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
from typing import TYPE_CHECKING, Any, Callable, Sequence

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from app.artifacts.models import Artifact
from app.config.env import is_provider_credential_configured, load_environment
from app.config.settings import MODEL_NAME
from app.controller.assistant_controller import AssistantController
from app.core.chat_store import ChatMessage, ChatSession, ChatStore
from app.core.history import ExecutionRecord
from app.gui.state import AppState
from app.llm.providers import LLMProviderError, ModelMetadata, ProviderInfo
from app.llm.registry import get_default_provider_registry
from app.policy.version import POLICY_VERSION

if TYPE_CHECKING:
    from app.tools.filesystem.config import AllowedRoot
    from app.tools.filesystem.sandbox import SandboxConfig

logger = logging.getLogger("SentinelAI.GuiController")


class BackendWorker(QThread):
    """Executes AssistantController requests on a dedicated QThread."""

    token_emitted = Signal(str)
    completed = Signal(str, object)  # response_text, ExecutionRecord or None
    error_occurred = Signal(str, str)   # user_msg, request_id

    def __init__(
        self,
        controller: AssistantController,
        message: str | None = None,
        action: Callable[[], str] | None = None,
    ) -> None:
        super().__init__()
        self.controller = controller
        self.message = message or ""
        self.action = action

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
                if self.action is not None:
                    response = self.action()
                else:
                    response = self.controller.process_message(self.message)

            # Retrieve the latest ExecutionRecord from this run
            records = self.controller.history.list_records()
            latest_record = records[-1] if records else None

            self.completed.emit(response, latest_record)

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
    quiz_started = Signal(object)  # QuizSession
    lifecycle_updated = Signal(object)  # ExecutionLifecycleRecord
    session_changed = Signal(str)  # active session_id ("" when none)
    sessions_updated = Signal(list)  # list[ChatSession]

    def __init__(
        self,
        controller: AssistantController | None = None,
        chat_store: ChatStore | None = None,
    ) -> None:
        super().__init__()
        self.controller = controller or AssistantController()
        self.chat_store = chat_store if chat_store is not None else ChatStore()
        self._active_session_id: str | None = None
        self._state: AppState = AppState.IDLE
        self._worker: BackendWorker | None = None
        self._tokens_streamed = False
        self._last_status: dict[str, Any] = {
            "ollama_connected": False,
            "model_installed": False,
            "model_name": MODEL_NAME,
            "policy_active": True,
            "policy_version": POLICY_VERSION,
            "tools_ready": 0,
            "workflow_status": "Idle",
        }
        recent = self.chat_store.list_sessions(limit=1)
        if recent:
            self._active_session_id = recent[0].id
            self._hydrate_context_from_session(recent[0].id)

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
        trimmed = message.strip()
        if not trimmed:
            return False

        accepted = self._start_worker(message=trimmed)
        if accepted:
            if self._active_session_id is None:
                sess = self.chat_store.create_session()
                self._active_session_id = sess.id
                self.session_changed.emit(sess.id)
            self.chat_store.append_message(self._active_session_id, "user", trimmed)
            self.sessions_updated.emit(self.list_sessions())
        return accepted

    # ── Persistent Chat Sessions (Phase 1.5-D ChatStore) ───────────

    @property
    def active_session_id(self) -> str | None:
        return self._active_session_id

    def list_sessions(self, limit: int = 30) -> list[ChatSession]:
        return self.chat_store.list_sessions(limit=limit)

    def get_session_messages(self, session_id: str | None = None) -> list[ChatMessage]:
        sid = session_id if session_id is not None else self._active_session_id
        if not sid:
            return []
        return self.chat_store.get_messages(sid)

    def create_new_session(self, title: str = "New Chat") -> ChatSession:
        self.controller.context_manager.clear()
        self.controller.history.clear()
        sess = self.chat_store.create_session(title=title)
        self._active_session_id = sess.id
        self.session_changed.emit(sess.id)
        self.sessions_updated.emit(self.list_sessions())
        return sess

    def switch_session(self, session_id: str) -> list[ChatMessage]:
        sess = self.chat_store.get_session(session_id)
        if sess is None:
            return []
        self._active_session_id = sess.id
        messages = self._hydrate_context_from_session(sess.id)
        self.session_changed.emit(sess.id)
        self.sessions_updated.emit(self.list_sessions())
        return messages

    def rename_session(self, session_id: str, title: str) -> bool:
        ok = self.chat_store.rename_session(session_id, title)
        if ok:
            self.sessions_updated.emit(self.list_sessions())
        return ok

    def delete_session(self, session_id: str) -> bool:
        ok = self.chat_store.delete_session(session_id)
        if not ok:
            return False
        if self._active_session_id == session_id:
            self.controller.context_manager.clear()
            remaining = self.chat_store.list_sessions(limit=1)
            if remaining:
                self._active_session_id = remaining[0].id
                self._hydrate_context_from_session(remaining[0].id)
            else:
                self._active_session_id = None
            self.session_changed.emit(self._active_session_id or "")
        self.sessions_updated.emit(self.list_sessions())
        return True

    def _hydrate_context_from_session(self, session_id: str) -> list[ChatMessage]:
        messages = self.chat_store.get_messages(session_id)
        ctx = getattr(self.controller, "context_manager", None)
        if ctx is None:
            return messages
        # Never wipe an active pending confirmation when wrapping an existing controller
        if getattr(ctx, "pending_confirmation", None) is not None:
            return messages
        ctx.clear()
        for msg in messages:
            if msg.role == "user":
                ctx.add_user_message(msg.content)
            elif msg.role == "assistant":
                ctx.add_assistant_message(msg.content)
        return messages

    def _start_worker(
        self,
        *,
        message: str | None = None,
        action: Callable[[], str] | None = None,
    ) -> bool:
        """Start a single BackendWorker if idle/waiting; reject duplicates."""
        if self._state in (AppState.PROCESSING, AppState.STREAMING, AppState.CANCEL_REQUESTED):
            logger.warning("Submission rejected: in-flight request exists (state=%s)", self._state.value)
            return False

        self._tokens_streamed = False
        self.set_state(AppState.PROCESSING)

        # Spawn worker on a dedicated QThread (subclass pattern — reliable on all Qt platforms)
        worker = BackendWorker(self.controller, message=message, action=action)
        self._worker = worker
        worker.token_emitted.connect(self._handle_token)
        worker.completed.connect(self._on_worker_completed)
        worker.error_occurred.connect(self._handle_error)
        worker.finished.connect(lambda w=worker: self._clear_worker(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return True

    def request_stop(self) -> None:
        """Request cooperative cancellation of the active operation.

        Sets CANCEL_REQUESTED state and signals the backend. The GUI transitions
        to CANCELLED only after the backend confirms cancellation.
        """
        if self._state == AppState.WAITING_CONFIRMATION:
            logger.info("Stop requested while awaiting confirmation; clearing pending confirmation.")
            ctx = getattr(self.controller, "context_manager", None)
            if ctx is not None:
                ctx.pending_confirmation = None
            if hasattr(self.controller, "request_cancellation"):
                self.controller.request_cancellation()
            self.set_state(AppState.CANCELLED)
            self._emit_workflow_status("Idle")
            self.set_state(AppState.IDLE)
            return

        if self._state not in (AppState.PROCESSING, AppState.STREAMING):
            logger.info("Stop ignored: not actively processing (state=%s)", self._state.value)
            return

        logger.info("User clicked STOP. Requesting immediate backend cancellation...")
        self.set_state(AppState.CANCEL_REQUESTED)
        self.controller.request_cancellation()

        # Cooperative wait check: after 400ms update status to "Stopping..." and keep waiting.
        QTimer.singleShot(400, self._force_stop_if_stuck)

    def _force_stop_if_stuck(self) -> None:
        """Cooperative stop status notifier (never calls QThread.terminate)."""
        if self._state == AppState.CANCEL_REQUESTED and self._worker is not None and self._worker.isRunning():
            logger.info("Worker still stopping cooperatively after 400ms; continuing to wait.")
            self._emit_workflow_status("Stopping...")

    def shutdown(self, timeout_ms: int = 3000) -> bool:
        """Cooperatively stop any active work and wait for the worker thread to exit."""
        if self._state in (
            AppState.PROCESSING,
            AppState.STREAMING,
            AppState.CANCEL_REQUESTED,
            AppState.WAITING_CONFIRMATION,
        ):
            self.request_stop()

        worker = self._worker
        if worker is not None:
            try:
                if worker.isRunning():
                    return bool(worker.wait(timeout_ms))
            except RuntimeError:
                return True
        return True

    def _clear_worker(self, worker: BackendWorker) -> None:
        if self._worker is worker:
            self._worker = None

    def _emit_workflow_status(self, workflow_status: str) -> None:
        payload = dict(self._last_status)
        payload["workflow_status"] = workflow_status
        self._last_status = payload
        self.status_updated.emit(payload)

    def approve_confirmation(self) -> bool:
        """Approve a pending confirmation using its single-use nonce."""
        pending = self.controller.context_manager.pending_confirmation
        if pending is None:
            return False
        nonce = pending.nonce
        return self._start_worker(
            action=lambda n=nonce: self.controller.resolve_confirmation(n, True),
        )

    def cancel_confirmation(self) -> bool:
        """Cancel a pending confirmation using its single-use nonce."""
        pending = self.controller.context_manager.pending_confirmation
        if pending is None:
            return False
        nonce = pending.nonce
        return self._start_worker(
            action=lambda n=nonce: self.controller.resolve_confirmation(n, False),
        )

    def retry_execution(self, execution_id: str) -> bool:
        """Safely retry an eligible execution through RecoveryEngine + PolicyEngine."""
        return self._start_worker(
            action=lambda eid=execution_id: self.controller.retry_execution(eid),
        )

    def get_incomplete_executions(self) -> list[Any]:
        """Return incomplete/interrupted executions from previous sessions (never auto-replayed)."""
        if hasattr(self.controller, "get_incomplete_executions"):
            return self.controller.get_incomplete_executions()
        return []

    def warm_up(self) -> dict[str, Any]:
        """Check active LLM provider connectivity and model health status."""
        info = self.get_active_llm_info()
        try:
            status = self.controller.warm_up()
            tool_count = 0
            if hasattr(self.controller.executor, "_registry"):
                tool_count = len(self.controller.executor._registry)
            status_data = {
                "ollama_connected": status.get("connected", False),
                "model_installed": status.get("model_installed", False),
                "provider_id": info["provider_id"],
                "provider_name": info["provider_name"],
                "classification": info["classification"],
                "model_name": info["model_name"],
                "policy_active": True,
                "policy_version": POLICY_VERSION,
                "tools_ready": tool_count,
                "workflow_status": "Idle",
                "details": status.get("details", {}),
            }
            self._last_status = dict(status_data)
            self.status_updated.emit(status_data)
            return status_data
        except Exception as exc:
            logger.warning("Warm-up failed: %s", exc)
            fallback = {
                "ollama_connected": False,
                "model_installed": False,
                "provider_id": info["provider_id"],
                "provider_name": info["provider_name"],
                "classification": info["classification"],
                "model_name": info["model_name"],
                "policy_active": True,
                "policy_version": POLICY_VERSION,
                "tools_ready": 0,
                "workflow_status": "Idle",
                "error": str(exc),
            }
            self._last_status = dict(fallback)
            self.status_updated.emit(fallback)
            return fallback

    # ── Multi-Provider LLM Selection & Discovery API ────────────────

    def _get_llm_service(self) -> Any:
        if hasattr(self.controller.executor, "_registry"):
            chat_tool = self.controller.executor._registry.get("llm")
            return getattr(chat_tool, "_llm", None) or getattr(chat_tool, "llm_client", None)
        return None

    def get_llm_providers(self) -> list[ProviderInfo]:
        return get_default_provider_registry().list_providers()

    def get_active_llm_info(self) -> dict[str, Any]:
        llm = self._get_llm_service()
        pid = getattr(llm, "active_provider_id", "ollama")
        pname = getattr(llm, "active_provider_name", "Ollama")
        cls_name = getattr(llm, "active_classification", "Local")
        model = getattr(llm, "active_model", MODEL_NAME)
        return {
            "provider_id": pid,
            "provider_name": pname,
            "classification": cls_name,
            "model_name": model,
            "credential_configured": is_provider_credential_configured(pid),
        }

    def is_provider_configured(self, provider_id: str) -> bool:
        return is_provider_credential_configured(provider_id)

    def discover_models(self, provider_id: str) -> list[ModelMetadata]:
        adapter = get_default_provider_registry().create(provider_id)
        return adapter.list_models()

    def test_provider_connection(self, provider_id: str, model_id: str | None = None) -> dict[str, Any]:
        adapter = get_default_provider_registry().create(provider_id, model=model_id or "")
        return adapter.validate_connection()

    def reload_llm_env(self) -> dict[str, str]:
        return load_environment(override=True)

    def switch_llm(self, provider_id: str, model_id: str) -> dict[str, Any]:
        """Switch active LLM provider/model safely without interrupting active requests."""
        if self._state in (
            AppState.PROCESSING,
            AppState.STREAMING,
            AppState.WAITING_CONFIRMATION,
            AppState.CANCEL_REQUESTED,
        ):
            raise RuntimeError("Cannot switch LLM provider/model while a request is active.")

        llm = self._get_llm_service()
        if llm is None or not hasattr(llm, "switch_provider"):
            raise RuntimeError("Active LLMService does not support runtime provider switching.")

        llm.switch_provider(provider_id, model_id, validate=True)
        return self.warm_up()

    def get_artifacts(self) -> Sequence[Artifact]:
        """Retrieve all session artifacts from ArtifactStore."""
        return self.controller.context_manager.artifact_store.list_all()

    def get_history_records(self) -> Sequence[ExecutionRecord]:
        """Retrieve all execution history records."""
        return self.controller.history.list_records()

    def clear_session(self) -> None:
        """Clear current in-memory conversation context and start a fresh active session."""
        self.controller.context_manager.clear()
        self.controller.history.clear()
        self._active_session_id = None
        self.session_changed.emit("")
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

    def _on_worker_completed(self, response: str, record: Any) -> None:
        """Handle completion — only transition to CANCELLED when backend confirms."""
        self._emit_workflow_status("Idle")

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

        if self._active_session_id and response and not was_cancelled:
            req_id = getattr(record, "request_id", "") if record is not None else ""
            meta = {"request_id": req_id} if req_id else None
            self.chat_store.append_message(self._active_session_id, "assistant", response, metadata=meta)
            self.sessions_updated.emit(self.list_sessions())

        self.response_completed.emit(response, record)
        quiz_session = getattr(self.controller, "last_quiz_session", None)
        if quiz_session is not None:
            self.quiz_started.emit(quiz_session)
        lc = getattr(self.controller, "last_lifecycle_record", None)
        if lc is not None:
            self.lifecycle_updated.emit(lc)
        self.set_state(AppState.IDLE)

    def _handle_error(self, message: str, request_id: str) -> None:
        self._emit_workflow_status("Idle")
        self.set_state(AppState.FAILED)
        self.error_occurred.emit(message, request_id)
        self.set_state(AppState.IDLE)
