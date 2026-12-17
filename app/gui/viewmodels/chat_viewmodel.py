"""ChatViewModel managing execution state transitions, streaming, and approvals."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from app.gui.adapters.ports import (
    ApprovalAdapter,
    ApprovalAck,
    ApprovalPresentationDTO,
    CancelResult,
    ExecutionAdapter,
    ExecutionEventDTO,
    ExecutionPresentationDTO,
    SubmissionResult,
    SubscriptionHandle,
    UIErrorDTO,
)
from app.gui.state import (
    ACTIVE_EXECUTION_STATES,
    TERMINAL_EXECUTION_STATES,
    ExecutionState,
    is_valid_execution_transition,
)
from app.gui.viewmodels.base import BaseViewModel

logger = logging.getLogger("SentinelAI.ChatViewModel")


class ChatViewModel(BaseViewModel):
    """Presentation ViewModel for conversational execution and approvals."""

    execution_state_changed = Signal(ExecutionState)
    token_received = Signal(str)
    approval_requested = Signal(object)  # ApprovalPresentationDTO
    execution_completed = Signal(object)  # ExecutionPresentationDTO
    execution_failed = Signal(object)  # UIErrorDTO
    execution_cancelled = Signal(str)

    def __init__(
        self,
        execution_adapter: ExecutionAdapter,
        approval_adapter: ApprovalAdapter,
        *,
        is_demo_mode: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=is_demo_mode, parent=parent)
        self._execution = execution_adapter
        self._approval = approval_adapter
        self._state = ExecutionState.IDLE
        self._active_execution_id: str | None = None
        self._active_subscription: SubscriptionHandle | None = None
        self._last_sequence = -1
        self._pending_approval: ApprovalPresentationDTO | None = None

    @property
    def execution_state(self) -> ExecutionState:
        return self._state

    @property
    def active_execution_id(self) -> str | None:
        return self._active_execution_id

    @property
    def pending_approval(self) -> ApprovalPresentationDTO | None:
        return self._pending_approval

    def _transition_state(self, target: ExecutionState) -> bool:
        if self._state == target:
            return True
        if not is_valid_execution_transition(self._state, target):
            logger.warning(
                "Rejected invalid execution state transition: %s -> %s",
                self._state.value,
                target.value,
            )
            return False
        self._state = target
        self.execution_state_changed.emit(target)
        return True

    def submit_prompt(self, text: str, workspace_id: str | None = None) -> SubmissionResult:
        """Submit a prompt/command through ExecutionAdapter."""
        if self._state in ACTIVE_EXECUTION_STATES:
            err = UIErrorDTO(
                code="EXECUTION_ACTIVE",
                title="Request in progress",
                message="Wait for the active request to finish or stop it first.",
            )
            self._set_error(err)
            return SubmissionResult(accepted=False, error=err)

        if self._state in TERMINAL_EXECUTION_STATES:
            self._transition_state(ExecutionState.IDLE)

        if not self._transition_state(ExecutionState.SUBMITTING):
            return SubmissionResult(accepted=False)

        result = self._execution.submit(text, workspace_id=workspace_id)
        if not result.accepted or not result.execution_id:
            self._transition_state(ExecutionState.FAILED)
            if result.error is not None:
                self._set_error(result.error)
                self.execution_failed.emit(result.error)
            return result

        self._cleanup_active_subscription()
        self._active_execution_id = result.execution_id
        self._last_sequence = -1
        self._pending_approval = None
        self._active_subscription = self.track_subscription(
            self._execution.subscribe(result.execution_id, self._on_execution_event)
        )
        return result

    def request_cancel(self) -> CancelResult:
        """Forward cooperative cancellation to ExecutionAdapter."""
        if not self._active_execution_id or self._state not in ACTIVE_EXECUTION_STATES:
            return CancelResult(requested=False, confirmed=False, reason="No active execution.")
        return self._execution.cancel(self._active_execution_id)

    def submit_approval(self, decision: str) -> ApprovalAck:
        """Forward user approval decision using the backend-issued reference."""
        if self._pending_approval is None:
            err = UIErrorDTO(
                code="NO_PENDING_APPROVAL",
                title="No pending approval",
                message="There is no active confirmation request.",
            )
            return ApprovalAck(accepted=False, approval_reference="", decision=decision, error=err)

        ack = self._approval.submit_decision(self._pending_approval.approval_reference, decision)
        if not ack.accepted and ack.error is not None:
            self._set_error(ack.error)
        return ack

    def _on_execution_event(self, event: ExecutionEventDTO) -> None:
        # Ignore stale or out-of-order events, or events for other executions
        if event.execution_id != self._active_execution_id:
            return
        if event.sequence <= self._last_sequence:
            logger.debug("Ignored stale/duplicate event seq=%s", event.sequence)
            return
        if self._state in TERMINAL_EXECUTION_STATES:
            logger.debug("Ignored event after terminal state %s", self._state.value)
            return

        self._last_sequence = event.sequence

        if event.event_type == "token":
            self._transition_state(ExecutionState.STREAMING)
            if event.token:
                self.token_received.emit(event.token)
            return

        if event.event_type == "approval" and event.approval is not None:
            self._pending_approval = event.approval
            self._transition_state(ExecutionState.AWAITING_APPROVAL)
            self.approval_requested.emit(event.approval)
            return

        if event.event_type == "completed":
            target = event.state or ExecutionState.COMPLETED
            self._pending_approval = None
            if target == ExecutionState.CANCELLED:
                self._transition_state(ExecutionState.CANCELLED)
                self.execution_cancelled.emit(
                    event.response_text or "Stopped by user."
                )
            elif target == ExecutionState.FAILED:
                self._transition_state(ExecutionState.FAILED)
                err = event.error or UIErrorDTO(
                    code="EXECUTION_FAILED",
                    title="Execution failed",
                    message=event.response_text or "Execution did not succeed.",
                )
                self._set_error(err)
                self.execution_failed.emit(err)
            else:
                self._transition_state(ExecutionState.COMPLETED)
                if event.execution is not None:
                    self.execution_completed.emit(event.execution)
            self._cleanup_active_subscription()
            return

        if event.event_type == "error":
            self._pending_approval = None
            self._transition_state(ExecutionState.FAILED)
            err = event.error or UIErrorDTO(
                code="EXECUTION_ERROR",
                title="Execution failed",
                message="An unexpected error occurred.",
            )
            self._set_error(err)
            self.execution_failed.emit(err)
            self._cleanup_active_subscription()
            return

        if event.event_type == "state" and event.state is not None:
            self._transition_state(event.state)
            if event.state == ExecutionState.CANCELLED:
                self._pending_approval = None
                self.execution_cancelled.emit("Stopped by user.")
                self._cleanup_active_subscription()

    def _cleanup_active_subscription(self) -> None:
        if self._active_subscription is not None:
            self._active_subscription.unsubscribe()
            self._active_subscription = None

    def dispose(self) -> None:
        self._cleanup_active_subscription()
        super().dispose()
