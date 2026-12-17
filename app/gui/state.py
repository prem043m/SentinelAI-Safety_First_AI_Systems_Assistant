"""Explicit state definitions for the Sentinel Command Center GUI.

Enforces clear state transitions and avoids scattered boolean flags.
"""

from __future__ import annotations

from enum import Enum


class AppState(str, Enum):
    """Primary lifecycle state of the GUI assistant."""

    IDLE = "IDLE"
    PROCESSING = "PROCESSING"
    STREAMING = "STREAMING"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ExecutionState(str, Enum):
    """Authoritative v5.1 execution lifecycle states for the presentation layer."""

    IDLE = "IDLE"
    SUBMITTING = "SUBMITTING"
    ROUTING = "ROUTING"
    THINKING = "THINKING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    DOING = "DOING"
    STREAMING = "STREAMING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


TERMINAL_EXECUTION_STATES: frozenset[ExecutionState] = frozenset(
    {
        ExecutionState.COMPLETED,
        ExecutionState.CANCELLED,
        ExecutionState.FAILED,
    }
)

ACTIVE_EXECUTION_STATES: frozenset[ExecutionState] = frozenset(
    {
        ExecutionState.SUBMITTING,
        ExecutionState.ROUTING,
        ExecutionState.THINKING,
        ExecutionState.AWAITING_APPROVAL,
        ExecutionState.DOING,
        ExecutionState.STREAMING,
    }
)

VALID_EXECUTION_TRANSITIONS: dict[ExecutionState, frozenset[ExecutionState]] = {
    ExecutionState.IDLE: frozenset({ExecutionState.IDLE, ExecutionState.SUBMITTING}),
    ExecutionState.SUBMITTING: frozenset(
        {
            ExecutionState.ROUTING,
            ExecutionState.THINKING,
            ExecutionState.DOING,
            ExecutionState.STREAMING,
            ExecutionState.AWAITING_APPROVAL,
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }
    ),
    ExecutionState.ROUTING: frozenset(
        {
            ExecutionState.THINKING,
            ExecutionState.DOING,
            ExecutionState.STREAMING,
            ExecutionState.AWAITING_APPROVAL,
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }
    ),
    ExecutionState.THINKING: frozenset(
        {
            ExecutionState.AWAITING_APPROVAL,
            ExecutionState.DOING,
            ExecutionState.STREAMING,
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }
    ),
    ExecutionState.AWAITING_APPROVAL: frozenset(
        {
            ExecutionState.DOING,
            ExecutionState.STREAMING,
            ExecutionState.COMPLETED,
            ExecutionState.CANCELLED,
            ExecutionState.FAILED,
        }
    ),
    ExecutionState.DOING: frozenset(
        {
            ExecutionState.AWAITING_APPROVAL,
            ExecutionState.DOING,
            ExecutionState.STREAMING,
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }
    ),
    ExecutionState.STREAMING: frozenset(
        {
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.CANCELLED,
        }
    ),
    ExecutionState.COMPLETED: frozenset({ExecutionState.IDLE, ExecutionState.SUBMITTING}),
    ExecutionState.CANCELLED: frozenset({ExecutionState.IDLE, ExecutionState.SUBMITTING}),
    ExecutionState.FAILED: frozenset({ExecutionState.IDLE, ExecutionState.SUBMITTING}),
}


def is_valid_execution_transition(
    current: ExecutionState,
    target: ExecutionState,
) -> bool:
    """Return True if transitioning from *current* to *target* is valid."""
    return target in VALID_EXECUTION_TRANSITIONS.get(current, frozenset())


class ViewMode(str, Enum):
    """Active navigation view in the SentinelAI shell."""

    HOME = "HOME"
    WORKSPACE = "WORKSPACE"
    CHAT = "CHAT"
    CAPABILITIES = "CAPABILITIES"
    AUTOMATIONS = "AUTOMATIONS"
    WORKFLOWS = "WORKFLOWS"  # Preserved for legacy MainWindow compatibility
    ARTIFACTS = "ARTIFACTS"
    ACTIVITY = "ACTIVITY"
    SETTINGS = "SETTINGS"
