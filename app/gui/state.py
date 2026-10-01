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


class ViewMode(str, Enum):
    """Active navigation view in the Command Center."""

    CHAT = "CHAT"
    WORKFLOWS = "WORKFLOWS"
    ARTIFACTS = "ARTIFACTS"
    ACTIVITY = "ACTIVITY"
    SETTINGS = "SETTINGS"
