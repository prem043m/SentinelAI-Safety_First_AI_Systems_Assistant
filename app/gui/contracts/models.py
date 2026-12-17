"""Typed Pydantic v2 API contracts for SentinelAI frontend-backend integration (/api/v1).

These contracts define the authoritative request, response, and streaming event schemas
for local, HTTP REST, and SSE/WebSocket adapters without duplicating backend authority.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class ExecutionStatusEnum(str, Enum):
    """Lifecycle states for an execution run."""

    IDLE = "idle"
    PREPARING = "preparing"
    SUBMITTED = "submitted"
    STARTED = "started"
    AWAITING_APPROVAL = "awaiting_approval"
    TOOL_EXECUTING = "tool_executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StreamEventType(str, Enum):
    """Server-Sent Events / WebSocket event types for execution streaming."""

    EXECUTION_STARTED = "execution.started"
    EXECUTION_UPDATED = "execution.updated"
    EXECUTION_AWAITING_APPROVAL = "execution.awaiting_approval"
    EXECUTION_TOOL_STARTED = "execution.tool_started"
    EXECUTION_TOOL_COMPLETED = "execution.tool_completed"
    EXECUTION_COMPLETED = "execution.completed"
    EXECUTION_FAILED = "execution.failed"
    EXECUTION_CANCELLED = "execution.cancelled"


class ApprovalStateEnum(str, Enum):
    """Lifecycle status of a backend-issued approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class ApprovalDecisionEnum(str, Enum):
    """Explicit user decisions accepted for a pending approval."""

    APPROVE = "approve"
    DENY = "deny"


class HealthStatus(_ContractModel):
    """Response contract for GET /api/v1/health."""

    status: str = Field(..., description="Service health ('ok' or 'degraded').")
    version: str = Field(..., description="Backend application version.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ModelStatus(_ContractModel):
    """Availability status for a configured local LLM model."""

    model_name: str = Field(..., min_length=1)
    provider: str = Field(default="ollama")
    available: bool = Field(...)
    endpoint: str | None = Field(default=None, description="Sanitized model endpoint URL.")


class SystemStatus(_ContractModel):
    """Response contract for GET /api/v1/system/status."""

    healthy: bool
    policy_version: str = Field(default="1.0")
    active_workspace_count: int = Field(default=0, ge=0)
    models: list[ModelStatus] = Field(default_factory=list)
    active_execution_id: str | None = None


class ChatMessage(_ContractModel):
    """A single session-scoped conversation message."""

    message_id: str = Field(..., min_length=1)
    role: str = Field(..., pattern="^(user|assistant|system)$")
    content: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    execution_id: str | None = None


class ChatRequest(_ContractModel):
    """Request contract for POST /api/v1/chat/messages."""

    message: str = Field(..., min_length=1, max_length=32000)
    session_id: str | None = None
    workspace_id: str | None = None


class ChatResponse(_ContractModel):
    """Response contract for POST /api/v1/chat/messages."""

    session_id: str = Field(..., min_length=1)
    execution_id: str = Field(..., min_length=1)
    status: ExecutionStatusEnum
    message: ChatMessage | None = None


class ChatSession(_ContractModel):
    """Session-only conversation summary (no persistent disk history implied)."""

    session_id: str = Field(..., min_length=1)
    messages: list[ChatMessage] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ToolExecution(_ContractModel):
    """Status of a single tool invocation within an execution."""

    tool_name: str = Field(..., min_length=1)
    intent: str = Field(..., min_length=1)
    status: ExecutionStatusEnum
    duration_ms: float | None = Field(default=None, ge=0.0)
    summary: str | None = None


class ApiError(_ContractModel):
    """Normalized API error envelope."""

    code: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    recoverable: bool = True
    request_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ExecutionStatus(_ContractModel):
    """Response contract for GET /api/v1/executions/{execution_id}."""

    execution_id: str = Field(..., min_length=1)
    status: ExecutionStatusEnum
    capability_id: str | None = None
    current_operation: str = ""
    tool_executions: list[ToolExecution] = Field(default_factory=list)
    result_text: str | None = None
    error: ApiError | None = None
    elapsed_ms: float | None = Field(default=None, ge=0.0)


class ExecutionEvent(_ContractModel):
    """Typed streaming event contract for SSE/WebSocket integration."""

    event_id: str = Field(..., min_length=1)
    execution_id: str = Field(..., min_length=1)
    event_type: StreamEventType
    sequence: int = Field(default=0, ge=0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequest(_ContractModel):
    """Backend-issued confirmation request (bound to backend nonce/hash)."""

    approval_id: str = Field(..., min_length=1)
    execution_id: str = Field(..., min_length=1)
    requested_operation: str = Field(..., min_length=1)
    requested_capability: str = Field(..., min_length=1)
    target_resource: str = Field(default="")
    risk_level: str = Field(..., pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    reason: str = Field(..., min_length=1)
    allowed_decisions: list[ApprovalDecisionEnum] = Field(
        default_factory=lambda: [ApprovalDecisionEnum.APPROVE, ApprovalDecisionEnum.DENY]
    )
    status: ApprovalStateEnum = ApprovalStateEnum.PENDING


class ApprovalDecision(_ContractModel):
    """Request contract for POST /api/v1/approvals/{approval_id}/decision."""

    decision: ApprovalDecisionEnum
    comment: str | None = Field(default=None, max_length=500)


class Capability(_ContractModel):
    """Response contract for GET /api/v1/capabilities."""

    capability_id: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    description: str
    category: str
    readiness: str = Field(..., pattern="^(AVAILABLE|NEEDS_SETUP|COMING_LATER)$")
    risk_level: str = Field(default="LOW")
    requires_confirmation: bool = False
    slash_command: str | None = None
    restrictions: str | None = None


class CommandDefinition(_ContractModel):
    """Response contract for GET /api/v1/commands."""

    command: str = Field(..., min_length=1)
    description: str = Field(default="")
    capability_id: str = Field(..., min_length=1)
    usage: str = Field(default="")
    aliases: list[str] = Field(default_factory=list)
    readiness: str = Field(default="AVAILABLE", pattern="^(AVAILABLE|NEEDS_SETUP|COMING_LATER)$")
    unavailable_reason: str | None = None
    requires_confirmation: bool = False


class Workspace(_ContractModel):
    """Response contract for GET /api/v1/workspaces (Archon-approved root)."""

    workspace_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    root_path: str = Field(..., min_length=1)
    readable: bool = True
    writable: bool = False
    deletable: bool = False
    is_active: bool = False


class Automation(_ContractModel):
    """Response contract for planned automation capabilities."""

    automation_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = ""
    available: bool = False
    unavailable_reason: str | None = None


class Artifact(_ContractModel):
    """Response contract for GET /api/v1/artifacts."""

    artifact_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    artifact_type: str = Field(..., min_length=1)
    size_bytes: int = Field(default=0, ge=0)
    created_at: str = ""
    preview: str = ""
    content: str | None = None
