"""Authoritative L6 Execution Lifecycle State Machine, Step Timeline, and Failure Taxonomy."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import time
from typing import Any

from app.utils.error_sanitizer import sanitize_text


class LifecycleState(str, Enum):
    """Authoritative backend execution lifecycle states (Milestone L6)."""

    IDLE = "IDLE"
    PLANNING = "PLANNING"
    VALIDATING = "VALIDATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    AUTHORIZED = "AUTHORIZED"
    EXECUTING = "EXECUTING"
    OBSERVING = "OBSERVING"
    PAUSED = "PAUSED"
    RECOVERING = "RECOVERING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    INTERRUPTED = "INTERRUPTED"


TERMINAL_LIFECYCLE_STATES: frozenset[LifecycleState] = frozenset(
    {
        LifecycleState.SUCCEEDED,
        LifecycleState.FAILED,
        LifecycleState.CANCELLED,
        LifecycleState.REJECTED,
    }
)

RECOVERABLE_LIFECYCLE_STATES: frozenset[LifecycleState] = frozenset(
    {
        LifecycleState.FAILED,
        LifecycleState.INTERRUPTED,
        LifecycleState.PAUSED,
    }
)


class InvalidTransitionError(ValueError):
    """Raised when an invalid lifecycle state transition is attempted."""


VALID_LIFECYCLE_TRANSITIONS: dict[LifecycleState, frozenset[LifecycleState]] = {
    LifecycleState.IDLE: frozenset({LifecycleState.IDLE, LifecycleState.PLANNING}),
    LifecycleState.PLANNING: frozenset(
        {
            LifecycleState.VALIDATING,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.VALIDATING: frozenset(
        {
            LifecycleState.AWAITING_APPROVAL,
            LifecycleState.AUTHORIZED,
            LifecycleState.REJECTED,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.AWAITING_APPROVAL: frozenset(
        {
            LifecycleState.AUTHORIZED,
            LifecycleState.REJECTED,
            LifecycleState.CANCELLED,
            LifecycleState.FAILED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.AUTHORIZED: frozenset(
        {
            LifecycleState.EXECUTING,
            LifecycleState.PAUSED,
            LifecycleState.CANCELLED,
            LifecycleState.FAILED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.EXECUTING: frozenset(
        {
            LifecycleState.OBSERVING,
            LifecycleState.PAUSED,
            LifecycleState.AWAITING_APPROVAL,
            LifecycleState.SUCCEEDED,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.OBSERVING: frozenset(
        {
            LifecycleState.SUCCEEDED,
            LifecycleState.FAILED,
            LifecycleState.RECOVERING,
            LifecycleState.CANCELLED,
            LifecycleState.INTERRUPTED,
        }
    ),
    LifecycleState.PAUSED: frozenset(
        {
            LifecycleState.VALIDATING,
            LifecycleState.EXECUTING,
            LifecycleState.RECOVERING,
            LifecycleState.CANCELLED,
            LifecycleState.FAILED,
        }
    ),
    LifecycleState.RECOVERING: frozenset(
        {
            LifecycleState.VALIDATING,
            LifecycleState.EXECUTING,
            LifecycleState.SUCCEEDED,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
        }
    ),
    LifecycleState.INTERRUPTED: frozenset(
        {
            LifecycleState.RECOVERING,
            LifecycleState.FAILED,
            LifecycleState.CANCELLED,
        }
    ),
    LifecycleState.SUCCEEDED: frozenset({LifecycleState.IDLE}),
    LifecycleState.FAILED: frozenset({LifecycleState.IDLE, LifecycleState.RECOVERING}),
    LifecycleState.CANCELLED: frozenset({LifecycleState.IDLE}),
    LifecycleState.REJECTED: frozenset({LifecycleState.IDLE}),
}


def is_valid_lifecycle_transition(current: LifecycleState, target: LifecycleState) -> bool:
    """Return True if transitioning from *current* to *target* is permitted."""
    return target in VALID_LIFECYCLE_TRANSITIONS.get(current, frozenset())


class FailureCategory(str, Enum):
    """Consistent, user-explainable failure taxonomy (Milestone L6)."""

    PLANNING_FAILURE = "planning_failure"
    INVALID_CAPABILITY = "invalid_capability"
    AUTHORIZATION_DENIED = "authorization_denied"
    APPROVAL_REJECTED = "approval_rejected"
    APPROVAL_EXPIRED = "approval_expired"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    MODEL_GENERATION_FAILURE = "model_generation_failure"
    TOOL_EXECUTION_FAILURE = "tool_execution_failure"
    SANDBOX_VIOLATION = "sandbox_violation"
    TIMEOUT = "timeout"
    NETWORK_INTERRUPTION = "network_interruption"
    RECOVERY_FAILURE = "recovery_failure"
    UNKNOWN_INTERNAL_ERROR = "unknown_internal_error"


def classify_failure(
    message: str,
    *,
    outcome: str | None = None,
    error_category: str | None = None,
) -> FailureCategory:
    """Classify an error or failed outcome into a normalized FailureCategory."""
    if error_category:
        cat_lower = error_category.strip().lower()
        mapping = {
            "missing_credentials": FailureCategory.PROVIDER_UNAVAILABLE,
            "invalid_credentials": FailureCategory.PROVIDER_UNAVAILABLE,
            "provider_unavailable": FailureCategory.PROVIDER_UNAVAILABLE,
            "network_timeout": FailureCategory.TIMEOUT,
            "rate_limit": FailureCategory.PROVIDER_UNAVAILABLE,
            "quota_exceeded": FailureCategory.PROVIDER_UNAVAILABLE,
            "model_unavailable": FailureCategory.MODEL_GENERATION_FAILURE,
            "generation_failure": FailureCategory.MODEL_GENERATION_FAILURE,
            "invalid_response": FailureCategory.MODEL_GENERATION_FAILURE,
        }
        if cat_lower in mapping:
            return mapping[cat_lower]

    msg = (message or "").lower()
    out = (outcome or "").upper()

    if "expired" in msg and ("confirm" in msg or "approval" in msg):
        return FailureCategory.APPROVAL_EXPIRED
    if out == "DENIED" or "policy" in msg and ("denied" in msg or "blocked" in msg):
        return FailureCategory.AUTHORIZATION_DENIED
    if "not under any allowed" in msg or "sandbox" in msg or "traversal" in msg:
        return FailureCategory.SANDBOX_VIOLATION
    if "unsupported" in msg or "unknown command" in msg or out == "UNSUPPORTED":
        return FailureCategory.INVALID_CAPABILITY
    if "timed out" in msg or "timeout" in msg:
        return FailureCategory.TIMEOUT
    if "unreachable" in msg or "connection" in msg or "network" in msg:
        return FailureCategory.NETWORK_INTERRUPTION
    if "rejected" in msg or ("cancel" in msg and "approval" in msg):
        return FailureCategory.APPROVAL_REJECTED
    if "plan" in msg and ("fail" in msg or "parse" in msg):
        return FailureCategory.PLANNING_FAILURE
    if "recovery" in msg:
        return FailureCategory.RECOVERY_FAILURE
    if out in ("FAILED", "ERROR"):
        return FailureCategory.TOOL_EXECUTION_FAILURE
    return FailureCategory.UNKNOWN_INTERNAL_ERROR


@dataclass
class LifecycleStep:
    """Observable step in an execution's lifecycle timeline."""

    step_id: str
    name: str
    description: str
    state: str = "pending"  # "pending" | "active" | "completed" | "failed" | "skipped"
    started_at: float | None = None
    completed_at: float | None = None
    result_summary: str = ""
    error_message: str = ""


SAFE_IDEMPOTENT_INTENTS: frozenset[str] = frozenset(
    {
        "chat",
        "read_file",
        "list_directory",
        "search_files",
        "file_info",
        "read_clipboard",
        "python_version",
        "git_version",
        "whoami",
        "hostname",
        "system_info",
        "where",
    }
)


@dataclass
class ExecutionLifecycleRecord:
    """Authoritative correlation record for one execution lifecycle."""

    execution_id: str
    user_request: str
    state: LifecycleState = LifecycleState.PLANNING
    intent: str = ""
    tool: str = ""
    risk_level: str = "LOW"
    steps: list[LifecycleStep] = field(default_factory=list)
    failure_category: FailureCategory | None = None
    failure_explanation: str = ""
    result_summary: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    approval_nonce: str | None = None
    approval_expires_at: float | None = None
    plan_hash: str | None = None
    recovery_attempts: int = 0

    @property
    def is_safe_to_retry(self) -> bool:
        return self.intent in SAFE_IDEMPOTENT_INTENTS and self.state in RECOVERABLE_LIFECYCLE_STATES

    def transition(self, target: LifecycleState) -> None:
        if self.state == target:
            return
        if not is_valid_lifecycle_transition(self.state, target):
            raise InvalidTransitionError(
                f"Invalid lifecycle transition: {self.state.value} -> {target.value}"
            )
        self.state = target
        self.updated_at = time.time()

    def set_step_state(
        self,
        step_id: str,
        state: str,
        *,
        result_summary: str = "",
        error_message: str = "",
    ) -> None:
        now = time.time()
        for step in self.steps:
            if step.step_id == step_id:
                step.state = state
                if state == "active" and step.started_at is None:
                    step.started_at = now
                if state in ("completed", "failed", "skipped"):
                    if step.started_at is None:
                        step.started_at = now
                    step.completed_at = now
                if result_summary:
                    step.result_summary = sanitize_text(result_summary)[:300]
                if error_message:
                    step.error_message = sanitize_text(error_message)[:300]
                self.updated_at = now
                return

    @classmethod
    def create_default(cls, execution_id: str, user_request: str) -> "ExecutionLifecycleRecord":
        steps = [
            LifecycleStep("planning", "Planning", "Parse request and construct inert plan."),
            LifecycleStep("validation", "Validation", "Verify capability and target parameters."),
            LifecycleStep("authorization", "Authorization", "Evaluate PolicyEngine and Archon rules."),
            LifecycleStep("approval", "Approval", "User consent when required by risk policy."),
            LifecycleStep("execution", "Tool Execution", "Execute authorized operation."),
            LifecycleStep("observation", "Observation", "Capture output and record audit trace."),
            LifecycleStep("completion", "Completion", "Finalize execution outcome."),
        ]
        return cls(
            execution_id=execution_id,
            user_request=sanitize_text(user_request)[:300],
            state=LifecycleState.PLANNING,
            steps=steps,
        )
