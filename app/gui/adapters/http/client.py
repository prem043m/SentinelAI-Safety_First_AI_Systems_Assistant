"""HTTP REST + SSE client for future SentinelAI backend API integration."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError
import requests

from app.gui.adapters.ports import UIErrorDTO
from app.gui.contracts.models import (
    ApiError,
    ApprovalDecision,
    ApprovalDecisionEnum,
    ApprovalRequest,
    Artifact,
    Capability,
    ChatRequest,
    ChatResponse,
    CommandDefinition,
    ExecutionEvent,
    ExecutionStatus,
    HealthStatus,
    SystemStatus,
    Workspace,
)
from app.gui.services.api_config import ApiConfig
from app.gui.services.streaming import StreamEventProcessor

logger = logging.getLogger("SentinelAI.HttpClient")

_T = TypeVar("_T", bound=BaseModel)


class HttpBackendError(RuntimeError):
    """Normalized exception carrying a UIErrorDTO for adapter callers."""

    def __init__(self, error: UIErrorDTO) -> None:
        super().__init__(error.message)
        self.error = error


class HttpBackendClient:
    """Typed REST client for /api/v1 with safe-GET retries and error normalization."""

    def __init__(
        self,
        config: ApiConfig,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self._config = config
        self._session = session or requests.Session()
        self._stream_processor = StreamEventProcessor()

    @property
    def config(self) -> ApiConfig:
        return self._config

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        safe_retry: bool = False,
    ) -> Any:
        url = self._config.endpoint(path)
        attempts = (self._config.max_safe_retries + 1) if safe_retry else 1
        last_exc: Exception | None = None

        for attempt in range(attempts):
            try:
                resp = self._session.request(
                    method=method,
                    url=url,
                    json=json_body,
                    timeout=self._config.timeout_seconds,
                )
                if resp.status_code >= 400:
                    raise self._normalize_http_error(resp)
                if resp.status_code == 204 or not resp.content:
                    return None
                return resp.json()
            except HttpBackendError:
                raise
            except (requests.Timeout, requests.ConnectionError, requests.RequestException, ValueError) as exc:
                last_exc = exc
                logger.warning(
                    "HTTP %s %s failed (attempt %d/%d): %s",
                    method,
                    path,
                    attempt + 1,
                    attempts,
                    type(exc).__name__,
                )
                if attempt + 1 < attempts:
                    time.sleep(self._config.retry_backoff_seconds * (attempt + 1))

        raise HttpBackendError(
            UIErrorDTO(
                code="BACKEND_CONNECTION_ERROR",
                title="Backend unreachable",
                message=f"Could not reach SentinelAI API ({type(last_exc).__name__ if last_exc else 'error'}).",
                recoverable=True,
                action_label="Retry",
            )
        )

    @staticmethod
    def _normalize_http_error(resp: requests.Response) -> HttpBackendError:
        try:
            payload = resp.json()
            api_err = ApiError.model_validate(payload)
            return HttpBackendError(
                UIErrorDTO(
                    code=api_err.code,
                    title=api_err.title,
                    message=api_err.message,
                    recoverable=api_err.recoverable,
                    request_id=api_err.request_id,
                )
            )
        except Exception:
            return HttpBackendError(
                UIErrorDTO(
                    code=f"HTTP_{resp.status_code}",
                    title="API request failed",
                    message=f"Backend returned HTTP {resp.status_code}.",
                    recoverable=resp.status_code >= 500,
                )
            )

    @staticmethod
    def _validate(model_cls: type[_T], data: Any) -> _T:
        try:
            return model_cls.model_validate(data)
        except ValidationError as exc:
            raise HttpBackendError(
                UIErrorDTO(
                    code="CONTRACT_VALIDATION_ERROR",
                    title="Invalid backend response",
                    message=f"Response failed {model_cls.__name__} validation.",
                    recoverable=False,
                )
            ) from exc

    def get_health(self) -> HealthStatus:
        return self._validate(HealthStatus, self._request("GET", "/health", safe_retry=True))

    def get_system_status(self) -> SystemStatus:
        return self._validate(SystemStatus, self._request("GET", "/system/status", safe_retry=True))

    def submit_chat(self, message: str, *, session_id: str | None = None, workspace_id: str | None = None) -> ChatResponse:
        req = ChatRequest(message=message, session_id=session_id, workspace_id=workspace_id)
        data = self._request("POST", "/chat/messages", json_body=req.model_dump(mode="json"))
        return self._validate(ChatResponse, data)

    def get_execution(self, execution_id: str) -> ExecutionStatus:
        return self._validate(ExecutionStatus, self._request("GET", f"/executions/{execution_id}", safe_retry=True))

    def cancel_execution(self, execution_id: str) -> ExecutionStatus:
        return self._validate(ExecutionStatus, self._request("POST", f"/executions/{execution_id}/cancel"))

    def submit_approval(self, approval_id: str, decision: ApprovalDecisionEnum, *, comment: str | None = None) -> ApprovalRequest:
        body = ApprovalDecision(decision=decision, comment=comment).model_dump(mode="json")
        data = self._request("POST", f"/approvals/{approval_id}/decision", json_body=body)
        return self._validate(ApprovalRequest, data)

    def list_capabilities(self) -> list[Capability]:
        data = self._request("GET", "/capabilities", safe_retry=True) or []
        return [self._validate(Capability, item) for item in data]

    def list_commands(self) -> list[CommandDefinition]:
        data = self._request("GET", "/commands", safe_retry=True) or []
        return [self._validate(CommandDefinition, item) for item in data]

    def list_workspaces(self) -> list[Workspace]:
        data = self._request("GET", "/workspaces", safe_retry=True) or []
        return [self._validate(Workspace, item) for item in data]

    def list_artifacts(self) -> list[Artifact]:
        data = self._request("GET", "/artifacts", safe_retry=True) or []
        return [self._validate(Artifact, item) for item in data]

    def consume_sse_lines(
        self,
        lines: Any,
        on_event: Callable[[ExecutionEvent], None],
    ) -> int:
        """Parse SSE `data: {...}` lines through StreamEventProcessor."""
        processed = 0
        for raw_line in lines:
            line = raw_line.decode("utf-8") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            if self._stream_processor.process_raw_json(payload, on_event):
                processed += 1
        return processed
