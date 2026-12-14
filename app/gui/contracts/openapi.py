"""OpenAPI 3.1.0 specification generator for the proposed SentinelAI /api/v1 contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.gui.contracts.models import (
    ApiError,
    ApprovalDecision,
    ApprovalRequest,
    Artifact,
    Capability,
    ChatRequest,
    ChatResponse,
    ChatSession,
    CommandDefinition,
    ExecutionEvent,
    ExecutionStatus,
    HealthStatus,
    ModelStatus,
    SystemStatus,
    Workspace,
)

_SCHEMA_MODELS = (
    HealthStatus,
    ModelStatus,
    SystemStatus,
    ChatRequest,
    ChatResponse,
    ChatSession,
    ExecutionStatus,
    ExecutionEvent,
    ApprovalRequest,
    ApprovalDecision,
    Capability,
    CommandDefinition,
    Workspace,
    Artifact,
    ApiError,
)


def _ref(model_cls: type) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{model_cls.__name__}"}


def _error_responses() -> dict[str, Any]:
    return {
        "400": {"description": "Validation error", "content": {"application/json": {"schema": _ref(ApiError)}}},
        "403": {"description": "Policy / Archon authorization denied", "content": {"application/json": {"schema": _ref(ApiError)}}},
        "404": {"description": "Resource not found", "content": {"application/json": {"schema": _ref(ApiError)}}},
    }


def build_openapi_v1_spec() -> dict[str, Any]:
    """Build the OpenAPI 3.1.0 document for SentinelAI /api/v1."""
    schemas: dict[str, Any] = {}
    for model_cls in _SCHEMA_MODELS:
        schema = model_cls.model_json_schema(ref_template="#/components/schemas/{model}")
        defs = schema.pop("$defs", None)
        if isinstance(defs, dict):
            schemas.update(defs)
        schemas[model_cls.__name__] = schema

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "SentinelAI Local Desktop API",
            "version": "1.0.0",
            "description": (
                "Versioned /api/v1 contract for SentinelAI Desktop frontend-backend integration. "
                "Security enforcement remains exclusively in Archon and PolicyEngine."
            ),
        },
        "paths": {
            "/api/v1/health": {
                "get": {
                    "summary": "Service health check",
                    "responses": {
                        "200": {"description": "Healthy", "content": {"application/json": {"schema": _ref(HealthStatus)}}},
                    },
                }
            },
            "/api/v1/system/status": {
                "get": {
                    "summary": "System and policy status",
                    "responses": {
                        "200": {"description": "System status", "content": {"application/json": {"schema": _ref(SystemStatus)}}},
                    },
                }
            },
            "/api/v1/system/models": {
                "get": {
                    "summary": "Configured local model availability",
                    "responses": {
                        "200": {
                            "description": "Model list",
                            "content": {"application/json": {"schema": {"type": "array", "items": _ref(ModelStatus)}}},
                        },
                    },
                }
            },
            "/api/v1/chat/messages": {
                "post": {
                    "summary": "Submit a chat message or command",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": _ref(ChatRequest)}}},
                    "responses": {
                        "202": {"description": "Execution accepted", "content": {"application/json": {"schema": _ref(ChatResponse)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/chat/sessions": {
                "get": {
                    "summary": "List active in-memory session(s)",
                    "responses": {
                        "200": {"description": "Sessions", "content": {"application/json": {"schema": {"type": "array", "items": _ref(ChatSession)}}}},
                    },
                }
            },
            "/api/v1/chat/sessions/{session_id}": {
                "get": {
                    "summary": "Get session messages",
                    "responses": {
                        "200": {"description": "Session", "content": {"application/json": {"schema": _ref(ChatSession)}}},
                        **_error_responses(),
                    },
                },
                "delete": {
                    "summary": "Clear in-memory session",
                    "responses": {"204": {"description": "Cleared"}, **_error_responses()},
                },
            },
            "/api/v1/executions/{execution_id}": {
                "get": {
                    "summary": "Get execution status",
                    "responses": {
                        "200": {"description": "Execution status", "content": {"application/json": {"schema": _ref(ExecutionStatus)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/executions/{execution_id}/cancel": {
                "post": {
                    "summary": "Request cooperative execution cancellation",
                    "responses": {
                        "200": {"description": "Cancellation requested", "content": {"application/json": {"schema": _ref(ExecutionStatus)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/approvals/pending": {
                "get": {
                    "summary": "List pending backend-issued approvals",
                    "responses": {
                        "200": {"description": "Pending approvals", "content": {"application/json": {"schema": {"type": "array", "items": _ref(ApprovalRequest)}}}},
                    },
                }
            },
            "/api/v1/approvals/{approval_id}/decision": {
                "post": {
                    "summary": "Submit user approval decision",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": _ref(ApprovalDecision)}}},
                    "responses": {
                        "200": {"description": "Decision recorded", "content": {"application/json": {"schema": _ref(ApprovalRequest)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/capabilities": {
                "get": {
                    "summary": "List registered capabilities",
                    "responses": {
                        "200": {"description": "Capabilities", "content": {"application/json": {"schema": {"type": "array", "items": _ref(Capability)}}}},
                    },
                }
            },
            "/api/v1/capabilities/{capability_id}": {
                "get": {
                    "summary": "Get capability details",
                    "responses": {
                        "200": {"description": "Capability", "content": {"application/json": {"schema": _ref(Capability)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/commands": {
                "get": {
                    "summary": "List authoritative slash command definitions",
                    "responses": {
                        "200": {
                            "description": "Command definitions",
                            "content": {"application/json": {"schema": {"type": "array", "items": _ref(CommandDefinition)}}},
                        },
                    },
                }
            },
            "/api/v1/workspaces": {
                "get": {
                    "summary": "List Archon-approved workspaces",
                    "responses": {
                        "200": {"description": "Workspaces", "content": {"application/json": {"schema": {"type": "array", "items": _ref(Workspace)}}}},
                    },
                }
            },
            "/api/v1/workspaces/{workspace_id}": {
                "get": {
                    "summary": "Get workspace details",
                    "responses": {
                        "200": {"description": "Workspace", "content": {"application/json": {"schema": _ref(Workspace)}}},
                        **_error_responses(),
                    },
                }
            },
            "/api/v1/artifacts": {
                "get": {
                    "summary": "List session artifacts",
                    "responses": {
                        "200": {"description": "Artifacts", "content": {"application/json": {"schema": {"type": "array", "items": _ref(Artifact)}}}},
                    },
                }
            },
            "/api/v1/artifacts/{artifact_id}": {
                "get": {
                    "summary": "Get artifact details",
                    "responses": {
                        "200": {"description": "Artifact", "content": {"application/json": {"schema": _ref(Artifact)}}},
                        **_error_responses(),
                    },
                }
            },
        },
        "components": {"schemas": schemas},
    }


def export_openapi_v1(target: Path) -> Path:
    """Write the OpenAPI 3.1.0 specification JSON to *target*."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(build_openapi_v1_spec(), indent=2), encoding="utf-8")
    return target
