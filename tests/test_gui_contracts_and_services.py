"""Tests for Milestone I4 typed API contracts, OpenAPI spec, services, streaming, and screens."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
import requests

from app.gui.adapters import AdapterMode
from app.gui.adapters.http import HttpBackendClient, HttpBackendError
from app.gui.contracts import (
    ApiError,
    ApprovalDecision,
    ApprovalDecisionEnum,
    ApprovalRequest,
    ChatRequest,
    ChatResponse,
    ExecutionEvent,
    ExecutionStatusEnum,
    HealthStatus,
    StreamEventType,
    build_openapi_v1_spec,
)
from app.gui.services import ApiConfig, ApiConnectionMode, BackendService, StreamEventProcessor
from app.gui.shell.main_window import ShellMainWindow
from app.gui.state import AppState, ViewMode


def test_pydantic_contracts_and_openapi_v1() -> None:
    health = HealthStatus(status="ok", version="0.2.0")
    assert health.status == "ok"

    req = ChatRequest(message="List files in my workspace", workspace_id="root-0")
    assert req.message == "List files in my workspace"

    resp = ChatResponse(
        session_id="sess-1",
        execution_id="exec-1",
        status=ExecutionStatusEnum.STARTED,
    )
    assert resp.status == ExecutionStatusEnum.STARTED

    approval = ApprovalRequest(
        approval_id="nonce-123",
        execution_id="exec-1",
        requested_operation="write_clipboard",
        requested_capability="clipboard",
        target_resource="clipboard",
        risk_level="MEDIUM",
        reason="Explicit confirmation required",
    )
    assert approval.allowed_decisions == [ApprovalDecisionEnum.APPROVE, ApprovalDecisionEnum.DENY]

    dec = ApprovalDecision(decision=ApprovalDecisionEnum.APPROVE)
    assert dec.decision == ApprovalDecisionEnum.APPROVE

    spec = build_openapi_v1_spec()
    assert spec["openapi"] == "3.1.0"
    assert "/api/v1/health" in spec["paths"]
    assert "/api/v1/chat/messages" in spec["paths"]
    assert "/api/v1/approvals/{approval_id}/decision" in spec["paths"]
    assert "ExecutionEvent" in spec["components"]["schemas"]


def test_api_config_and_backend_service_modes() -> None:
    cfg = ApiConfig(mode=ApiConnectionMode.HTTP, base_url="http://127.0.0.1:8000")
    assert cfg.endpoint("/health") == "http://127.0.0.1:8000/api/v1/health"

    with pytest.raises(ValueError):
        ApiConfig(base_url="ftp://invalid")

    demo_svc = BackendService.create(ApiConfig(mode=ApiConnectionMode.DEMO))
    assert demo_svc.adapters.mode == AdapterMode.MOCK

    http_svc = BackendService.create(ApiConfig(mode=ApiConnectionMode.HTTP))
    assert http_svc.adapters.mode == AdapterMode.LIVE


def test_stream_event_processor_ordering_and_deduplication() -> None:
    proc = StreamEventProcessor()
    seen: list[str] = []

    ev1 = ExecutionEvent(
        event_id="ev-1",
        execution_id="exec-1",
        event_type=StreamEventType.EXECUTION_STARTED,
        sequence=1,
    )
    ev1_dup = ExecutionEvent(
        event_id="ev-1",
        execution_id="exec-1",
        event_type=StreamEventType.EXECUTION_STARTED,
        sequence=1,
    )
    ev_stale = ExecutionEvent(
        event_id="ev-0",
        execution_id="exec-1",
        event_type=StreamEventType.EXECUTION_UPDATED,
        sequence=0,
    )
    ev2 = ExecutionEvent(
        event_id="ev-2",
        execution_id="exec-1",
        event_type=StreamEventType.EXECUTION_COMPLETED,
        sequence=2,
    )

    assert proc.process_raw_json(ev1.model_dump_json(), lambda e: seen.append(e.event_id)) is True
    assert proc.process_raw_json(ev1_dup.model_dump_json(), lambda e: seen.append(e.event_id)) is False
    assert proc.process_raw_json(ev_stale.model_dump_json(), lambda e: seen.append(e.event_id)) is False
    assert proc.process_raw_json(ev2.model_dump_json(), lambda e: seen.append(e.event_id)) is True
    assert seen == ["ev-1", "ev-2"]


def test_http_client_connection_failure_and_sse_parsing() -> None:
    session = MagicMock()
    session.request.side_effect = requests.ConnectionError("refused")

    client = HttpBackendClient(
        ApiConfig(mode=ApiConnectionMode.HTTP, max_safe_retries=1, retry_backoff_seconds=0.0),
        session=session,
    )
    with pytest.raises(HttpBackendError) as exc_info:
        client.get_health()
    assert exc_info.value.error.code == "BACKEND_CONNECTION_ERROR"
    assert session.request.call_count == 2

    ev = ExecutionEvent(
        event_id="sse-1",
        execution_id="exec-9",
        event_type=StreamEventType.EXECUTION_TOOL_STARTED,
        sequence=0,
        payload={"tool": "filesystem"},
    )
    received: list[ExecutionEvent] = []
    count = client.consume_sse_lines(
        [f"data: {ev.model_dump_json()}", f"data: {ev.model_dump_json()}", "data: [DONE]"],
        received.append,
    )
    assert count == 1
    assert received[0].event_type == StreamEventType.EXECUTION_TOOL_STARTED


def test_shell_screens_and_chat_copy_status(qapp, tmp_path) -> None:
    from PySide6.QtCore import QSettings

    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat)
    win = ShellMainWindow(adapter_mode=AdapterMode.MOCK, warm_up_on_start=False, settings=settings)
    try:
        win.show()
        for mode in (ViewMode.HOME, ViewMode.WORKSPACE, ViewMode.CAPABILITIES, ViewMode.AUTOMATIONS, ViewMode.CHAT):
            win.switch_view(mode)
            qapp.processEvents()

        win.composer.update_state(AppState.WAITING_CONFIRMATION)
        assert "approval" in win.composer.status_label.text().lower()

        win.chat_area.add_user_message("Copyable message")
        card = win.chat_area._last_user_row.findChild(type(win.chat_area._welcome_widget).__mro__[1], "UserMessageCard")
        assert card is not None
        card.copy_btn.click()
        assert qapp.clipboard().text() == "Copyable message"
    finally:
        win.close()
