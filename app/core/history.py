"""Execution history tracking for SentinelAI.

Maintains a session-scoped database of all request executions, recording the
full pipeline trace (request -> plan -> policy -> tool -> result -> latency).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime, timezone
from typing import Any, Sequence

from app.policy.version import POLICY_VERSION

logger = logging.getLogger("SentinelAI.ExecutionHistory")


class ExecutionOutcome(str, Enum):
    """Canonical, user-visible result of a request.

    Distinguishes "the request was processed" from "the requested operation
    succeeded". Every UI surface derives its status from this value; none may
    default to success.
    """

    SUCCEEDED = "SUCCEEDED"            # a tool performed the requested operation
    PARTIALLY_SUCCEEDED = "PARTIALLY_SUCCEEDED"  # a workflow finished some steps but not all
    ANSWERED = "ANSWERED"              # the LLM produced a conversational answer (no tool ran)
    FAILED = "FAILED"                  # operation attempted but did not succeed
    DENIED = "DENIED"                  # policy or sandbox refused it
    UNSUPPORTED = "UNSUPPORTED"        # SentinelAI does not support the request
    CANCELLED = "CANCELLED"            # the user cancelled
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    ERROR = "ERROR"                    # unexpected internal error
    UNKNOWN = "UNKNOWN"                # status could not be established; never shown as success


# Explicit mapping for every status the controller or WorkflowExecutor can produce.
# Unknown values are NOT guessed to be successes (see normalize_outcome).
WORKFLOW_STATUS_OUTCOMES: dict[str, ExecutionOutcome] = {
    "SUCCESS": ExecutionOutcome.SUCCEEDED,
    "PARTIAL_SUCCESS": ExecutionOutcome.PARTIALLY_SUCCEEDED,
    "WAITING_CONFIRMATION": ExecutionOutcome.AWAITING_CONFIRMATION,
    "FAILED": ExecutionOutcome.FAILED,
    "CANCELLED": ExecutionOutcome.CANCELLED,
}

_CONTROLLER_STATUS_OUTCOMES: dict[str, ExecutionOutcome] = {
    "EXECUTED": ExecutionOutcome.SUCCEEDED,
    "BLOCKED": ExecutionOutcome.DENIED,
    "DENIED": ExecutionOutcome.DENIED,
    "UNSUPPORTED": ExecutionOutcome.UNSUPPORTED,
    "CONFIRMATION_REQUIRED": ExecutionOutcome.AWAITING_CONFIRMATION,
    "ERROR": ExecutionOutcome.ERROR,
}


def normalize_outcome(raw: Any, plan: Any | None = None, success: bool | None = None) -> ExecutionOutcome:
    """Map controller/workflow status strings onto :class:`ExecutionOutcome`.

    * Every workflow status and controller status has an explicit mapping.
    * An unrecognised status is never treated as success: it becomes FAILED when
      ``success`` is False and UNKNOWN otherwise (and is logged).
    * A SUCCEEDED outcome is downgraded to FAILED if the caller says it failed.
    """
    if isinstance(raw, ExecutionOutcome):
        outcome = raw
    else:
        text = str(raw or "").strip().upper()
        if text in WORKFLOW_STATUS_OUTCOMES:
            outcome = WORKFLOW_STATUS_OUTCOMES[text]
        elif text in _CONTROLLER_STATUS_OUTCOMES:
            outcome = _CONTROLLER_STATUS_OUTCOMES[text]
        else:
            try:
                outcome = ExecutionOutcome(text)
            except ValueError:
                logger.warning("Unrecognised execution status %r; not treating it as success.", raw)
                outcome = ExecutionOutcome.FAILED if success is False else ExecutionOutcome.UNKNOWN

    if outcome is ExecutionOutcome.SUCCEEDED and success is False:
        return ExecutionOutcome.FAILED
    if (
        outcome is ExecutionOutcome.SUCCEEDED
        and not getattr(plan, "steps", None)
        and (getattr(plan, "tool", None) == "llm" or getattr(plan, "intent", None) == "chat")
    ):
        return ExecutionOutcome.ANSWERED
    return outcome


OUTCOME_STYLE: dict[ExecutionOutcome, tuple[str, str, str]] = {
    ExecutionOutcome.SUCCEEDED: ("✓", "Succeeded", "ok"),
    ExecutionOutcome.ANSWERED: ("✓", "Answered by LLM", "ok"),
    ExecutionOutcome.PARTIALLY_SUCCEEDED: ("◐", "Partially completed", "warn"),
    ExecutionOutcome.FAILED: ("✕", "Failed", "bad"),
    ExecutionOutcome.DENIED: ("⛔", "Denied", "bad"),
    ExecutionOutcome.UNSUPPORTED: ("⚠", "Unsupported", "warn"),
    ExecutionOutcome.CANCELLED: ("■", "Cancelled", "warn"),
    ExecutionOutcome.AWAITING_CONFIRMATION: ("…", "Awaiting confirmation", "warn"),
    ExecutionOutcome.ERROR: ("✕", "Error", "bad"),
    ExecutionOutcome.UNKNOWN: ("?", "Unknown", "warn"),
}


def describe_record(record: Any) -> dict[str, str]:
    """Presentation facts derived solely from the record (never defaulting to success)."""
    outcome = record.effective_outcome
    icon, label, kind = OUTCOME_STYLE[outcome]
    decision = getattr(record, "policy_decision", None)
    if decision is None:
        policy = "Not evaluated"
    else:
        policy = "Allowed" if getattr(decision, "allowed", False) else "Denied"
    tool = getattr(getattr(record, "plan", None), "tool", None) or "none"
    if outcome is ExecutionOutcome.ANSWERED:
        tool = "LLM chat (no tool executed)"
    elif outcome in (ExecutionOutcome.UNSUPPORTED, ExecutionOutcome.DENIED):
        tool = "none (nothing executed)"
    return {"icon": icon, "label": label, "kind": kind, "policy": policy, "tool": tool}


@dataclass(frozen=True, slots=True)
class ExecutionRecord:
    """A trace recording the execution pipeline of a single request.

    Attributes:
        request_id: Unique correlation ID.
        timestamp: Time when the request was processed.
        raw_message: The raw input message from the user.
        plan: The generated Plan, if planning succeeded.
        policy_decision: The policy evaluation result, if evaluated.
        tool_result: The executed tool's result, if executed.
        timings: Latency metrics recorded across different layers (in ms).
        success: True if the request was processed without exceptions.
        policy_version: Policy revision identifier (defaults to POLICY_VERSION).
        parent_request_id: Correlation ID of parent request if confirmed execution.
    """

    request_id: str
    raw_message: str
    plan: Any | None = None
    policy_decision: Any | None = None
    tool_result: Any | None = None
    timings: dict[str, float] = field(default_factory=dict)
    success: bool = True
    policy_version: str = POLICY_VERSION
    parent_request_id: str | None = None
    timestamp: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    outcome: str = ""

    @property
    def effective_outcome(self) -> ExecutionOutcome:
        """The canonical outcome; derived conservatively when not recorded.

        Never defaults to success: a missing policy decision or failed tool
        result yields a non-success outcome.
        """
        if self.outcome:
            return normalize_outcome(self.outcome, self.plan, self.success)
        decision = self.policy_decision
        if decision is not None and not getattr(decision, "allowed", False):
            if getattr(self.plan, "intent", "") == "unsupported_operation":
                return ExecutionOutcome.UNSUPPORTED
            return ExecutionOutcome.DENIED
        if not self.success or (self.tool_result is not None and not getattr(self.tool_result, "success", False)):
            return ExecutionOutcome.FAILED
        return normalize_outcome("SUCCEEDED", self.plan, self.success)


class ExecutionHistory:
    """In-memory session history database for request execution traces.

    Allows diagnostics, shadow evaluation statistics, and performance analysis.
    """

    def __init__(self, max_records: int = 200) -> None:
        if max_records < 1:
            raise ValueError("max_records must be at least 1.")
        self._max_records = max_records
        self._records: dict[str, ExecutionRecord] = {}

    def add_record(self, record: ExecutionRecord) -> None:
        """Add an execution record to the history trace.

        Args:
            record: The execution record to register.
        """
        if record.request_id in self._records:
            self._records.pop(record.request_id, None)
        self._records[record.request_id] = record
        while len(self._records) > self._max_records:
            oldest_key = next(iter(self._records))
            self._records.pop(oldest_key, None)
        logger.info(
            "Execution history trace recorded: request_id=%s, success=%s, total_latency=%.1f ms",
            record.request_id,
            record.success,
            record.timings.get("total", 0.0),
        )

    def get_record(self, request_id: str) -> ExecutionRecord | None:
        """Retrieve an execution record by request ID.

        Args:
            request_id: The request correlation ID.

        Returns:
            The ExecutionRecord if found, else None.
        """
        return self._records.get(request_id)

    def list_records(self) -> Sequence[ExecutionRecord]:
        """List all execution records in chronological order.

        Returns:
            A sequence of all recorded traces.
        """
        return sorted(self._records.values(), key=lambda r: r.timestamp)

    def clear(self) -> None:
        """Clear all session history records."""
        self._records.clear()
        logger.debug("Execution history cleared.")
