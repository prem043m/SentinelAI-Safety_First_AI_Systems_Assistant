"""Typed presentation DTOs and Adapter Protocol ports for the SentinelAI GUI.

All DTOs are immutable snapshots (frozen dataclasses). Adapters declare an explicit
``AdapterMode`` (MOCK, LIVE, UNAVAILABLE) and never duplicate backend authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol

from app.gui.state import ExecutionState


class AdapterMode(str, Enum):
    """Explicit provenance mode for every presentation adapter."""

    MOCK = "MOCK"
    LIVE = "LIVE"
    UNAVAILABLE = "UNAVAILABLE"


class ReadinessState(str, Enum):
    """Capability / command readiness state."""

    AVAILABLE = "AVAILABLE"
    NEEDS_SETUP = "NEEDS_SETUP"
    COMING_LATER = "COMING_LATER"


class ApprovalStatus(str, Enum):
    """Lifecycle status of a backend-issued confirmation request."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"


class OutcomeCategory(str, Enum):
    """Explicitly distinguished execution outcome categories."""

    COMPLETED = "COMPLETED"
    USER_CANCELLED = "USER_CANCELLED"
    APPROVAL_DENIED = "APPROVAL_DENIED"
    POLICY_REJECTED = "POLICY_REJECTED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    CONNECTION_LOST = "CONNECTION_LOST"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class UIErrorDTO:
    """Structured, human-readable error payload for GUI presentation."""

    code: str
    title: str
    message: str
    recoverable: bool = True
    action_label: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class CapabilityPresentationDTO:
    """Immutable presentation projection of a ManifestRegistry capability/operation."""

    capability_id: str
    display_name: str
    description: str
    icon_name: str
    category: str
    readiness: ReadinessState
    unavailable_reason: str | None = None
    configuration_required: str | None = None
    supported_entry_points: tuple[str, ...] = ()
    input_schema: tuple[tuple[str, str], ...] = ()
    slash_command: str | None = None
    risk_level: str = "LOW"
    requires_confirmation: bool = False
    tool_name: str = ""
    implemented: bool = True
    allowed: bool = True
    aliases: tuple[str, ...] = ()
    example_usage: str = ""
    limitations: str | None = None


@dataclass(frozen=True, slots=True)
class CommandPresentationDTO:
    """Immutable presentation projection of an authoritative slash command."""

    command: str
    description: str
    capability_id: str
    usage: str = ""
    aliases: tuple[str, ...] = ()
    readiness: ReadinessState = ReadinessState.AVAILABLE
    unavailable_reason: str | None = None
    requires_confirmation: bool = False


@dataclass(frozen=True, slots=True)
class ApprovalPresentationDTO:
    """Immutable presentation snapshot of a backend-issued PendingConfirmation.

    ``approval_reference`` is an opaque backend-issued token (e.g. PendingConfirmation.nonce).
    The GUI must never manufacture or modify it.
    """

    approval_reference: str
    target_description: str
    operation_description: str
    reason: str
    scope_description: str
    consequences: str
    allowed_decisions: tuple[str, ...] = ("approve", "deny")
    status: ApprovalStatus = ApprovalStatus.PENDING
    risk_level: str = "MEDIUM"


@dataclass(frozen=True, slots=True)
class ExecutionPresentationDTO:
    """Immutable presentation snapshot of an execution run."""

    execution_id: str
    capability_id: str
    state: ExecutionState
    current_operation: str
    completed_steps: int = 0
    total_steps: int = 0
    elapsed_ms: float | None = None
    result_summary: str | None = None
    outcome: OutcomeCategory = OutcomeCategory.UNKNOWN
    error: UIErrorDTO | None = None
    source_mode: AdapterMode = AdapterMode.LIVE
    created_at_iso: str = ""
    is_state_inferred: bool = False


@dataclass(frozen=True, slots=True)
class ExecutionEventDTO:
    """Typed event delivered from an ExecutionAdapter to subscribed ViewModels."""

    execution_id: str
    event_type: str  # "state" | "token" | "approval" | "completed" | "error"
    sequence: int = 0
    state: ExecutionState | None = None
    token: str | None = None
    response_text: str | None = None
    approval: ApprovalPresentationDTO | None = None
    execution: ExecutionPresentationDTO | None = None
    error: UIErrorDTO | None = None
    is_state_inferred: bool = False


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    """Result of submitting a user request through an ExecutionAdapter."""

    accepted: bool
    execution_id: str | None = None
    error: UIErrorDTO | None = None


@dataclass(frozen=True, slots=True)
class CancelResult:
    """Result of requesting cooperative cancellation through an ExecutionAdapter."""

    requested: bool
    confirmed: bool = False
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ApprovalAck:
    """Acknowledgement of forwarding a user's approval decision to the backend."""

    accepted: bool
    approval_reference: str
    decision: str
    error: UIErrorDTO | None = None


@dataclass(frozen=True, slots=True)
class ApprovedRootPresentationDTO:
    """Immutable presentation of an Archon-approved filesystem root."""

    path: str
    readable: bool = True
    writable: bool = False
    deletable: bool = False


@dataclass(frozen=True, slots=True)
class WorkspacePresentationDTO:
    """Immutable presentation of a workspace / approved root entry."""

    workspace_id: str
    name: str
    root_path: str
    access_summary: str
    is_active: bool = False


@dataclass(frozen=True, slots=True)
class FileNodePresentationDTO:
    """Immutable presentation of a file or directory inside an approved root."""

    name: str
    path: str
    is_dir: bool
    size_bytes: int | None = None
    access_scope: str = "Read-only"
    modified_ts: float | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceValidationResult:
    """Structured result of Archon-backed workspace path validation."""

    valid: bool
    path: str
    root_path: str | None = None
    status: str = "ready"
    reason: str = ""


@dataclass(frozen=True, slots=True)
class TimelineStepDTO:
    """Immutable presentation of a single execution trace / audit step."""

    step_id: str
    label: str
    status: str
    detail: str = ""
    duration_ms: float | None = None
    policy_note: str | None = None


@dataclass(frozen=True, slots=True)
class ArtifactPresentationDTO:
    """Immutable presentation summary of a generated artifact."""

    artifact_id: str
    name: str
    artifact_type: str
    size_bytes: int
    created_at_iso: str
    summary: str = ""
    originating_execution_id: str | None = None
    disk_path: str | None = None
    request_id: str = ""
    originating_task: str = ""
    location_label: str = "Session Store (In-Memory)"
    disk_accessible: bool = False
    access_status: str = "in_memory"
    access_reason: str = ""


@dataclass(frozen=True, slots=True)
class ArtifactPreviewDTO:
    """Immutable preview payload for a selected artifact."""

    artifact_id: str
    name: str
    content_preview: str
    truncated: bool = False
    mime_hint: str = "text/plain"
    preview_available: bool = True
    unavailable_reason: str = ""
    disk_path: str | None = None
    access_status: str = "in_memory"


@dataclass(frozen=True, slots=True)
class ArtifactActionResult:
    """Result of an authorized artifact open/reveal operation."""

    allowed: bool
    status: str
    reason: str = ""
    canonical_path: str | None = None


@dataclass(frozen=True, slots=True)
class GlobalSearchRequest:
    """Typed request for Global Search across supported backend sources."""

    query: str
    source_types: tuple[str, ...] = ()
    limit: int = 50


@dataclass(frozen=True, slots=True)
class GlobalSearchResultDTO:
    """Immutable presentation of one search match from an authoritative source."""

    result_id: str
    source_type: str
    title: str
    excerpt: str
    timestamp_iso: str = ""
    resource_id: str = ""
    subtitle: str = ""
    access_status: str = "ready"


@dataclass(frozen=True, slots=True)
class GlobalSearchResponseDTO:
    """Aggregated Global Search response with per-source error/unavailability reporting."""

    query: str
    results: list[GlobalSearchResultDTO]
    source_errors: dict[str, str]
    unavailable_sources: dict[str, str]
    total_count: int = 0


@dataclass(frozen=True, slots=True)
class AutomationRecipeDTO:
    """Immutable presentation of an automation recipe (Phase 5 placeholder)."""

    recipe_id: str
    name: str
    description: str
    trigger_summary: str
    readiness: ReadinessState = ReadinessState.COMING_LATER
    unavailable_reason: str | None = None


class SubscriptionHandle(Protocol):
    """Handle returned by ``subscribe()`` for explicit lifecycle cleanup."""

    def unsubscribe(self) -> None: ...


ExecutionEventListener = Callable[[ExecutionEventDTO], None]


class CapabilityAdapter(Protocol):
    """Frontend port for discovering capabilities from ManifestRegistry."""

    mode: AdapterMode

    def list_capabilities(self) -> list[CapabilityPresentationDTO]: ...

    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None: ...

    def list_commands(self) -> list[CommandPresentationDTO]: ...


class ExecutionAdapter(Protocol):
    """Frontend port for submitting, cancelling, and observing executions."""

    mode: AdapterMode

    def submit(self, request_text: str, workspace_id: str | None = None) -> SubmissionResult: ...

    def cancel(self, execution_id: str) -> CancelResult: ...

    def subscribe(
        self,
        execution_id: str,
        listener: ExecutionEventListener,
    ) -> SubscriptionHandle: ...


class ApprovalAdapter(Protocol):
    """Frontend port for forwarding user approval decisions to the backend."""

    mode: AdapterMode

    def submit_decision(self, approval_reference: str, decision: str) -> ApprovalAck: ...


class WorkspaceAdapter(Protocol):
    """Frontend port for inspecting Archon-approved roots and workspace files."""

    mode: AdapterMode

    def list_workspaces(self) -> list[WorkspacePresentationDTO]: ...

    def list_directory(self, path: str) -> list[FileNodePresentationDTO]: ...

    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]: ...

    def validate_workspace_path(self, path: str) -> WorkspaceValidationResult: ...


class ActivityAdapter(Protocol):
    """Frontend port for execution history and step timelines."""

    mode: AdapterMode

    def list_executions(
        self, filter_state: str | None = None
    ) -> list[ExecutionPresentationDTO]: ...

    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]: ...


class ArtifactAdapter(Protocol):
    """Frontend port for listing and previewing session artifacts."""

    mode: AdapterMode

    def list_artifacts(self) -> list[ArtifactPresentationDTO]: ...

    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None: ...

    def authorize_artifact_path(self, artifact_id: str) -> ArtifactActionResult: ...


class AutomationAdapter(Protocol):
    """Frontend port for saved recipes, suggestions, and schedules."""

    mode: AdapterMode

    def list_recipes(self) -> list[AutomationRecipeDTO]: ...

    def unavailable_reason(self) -> str | None: ...


class SearchAdapter(Protocol):
    """Frontend port for Global Search across supported backend sources."""

    mode: AdapterMode

    def supported_sources(self) -> tuple[str, ...]: ...

    def unavailable_sources(self) -> dict[str, str]: ...

    def search(self, request: GlobalSearchRequest) -> GlobalSearchResponseDTO: ...
