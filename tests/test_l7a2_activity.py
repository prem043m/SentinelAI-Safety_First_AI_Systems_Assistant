"""Milestone L7a.2 tests: Activity Execution History, Detail Panel, L6 Timeline, Audit Correlation & Home Deep Links."""

from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.archon.authority import ArchonAuthority
from app.audit.store import AuditStore
from app.controller.assistant_controller import AssistantController
from app.core.chat_store import ChatStore
from app.core.history import ExecutionRecord
from app.core.lifecycle import ExecutionLifecycleRecord, FailureCategory, LifecycleState
from app.core.recovery import ExecutionCheckpointStore
from app.gui.adapters import AdapterMode
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow
from app.gui.state import ViewMode
from app.gui.widgets.activity_view import ActivityCard, ActivityView
from app.models.plan import Plan
from app.policy.engine import PolicyEngine
from app.policy.risk import RiskLevel
from app.tools.executor import ToolExecutor
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.registry import create_default_registry


def _ensure_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _build_live_gui(tmp_path: Path) -> tuple[AssistantController, GuiController, Path]:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "notes.txt").write_text("hello", encoding="utf-8")

    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    sandbox.add_root(ws)
    authority = ArchonAuthority(sandbox=sandbox)
    registry = create_default_registry(authority=authority)
    backend = AssistantController(
        policy=PolicyEngine(),
        executor=ToolExecutor(registry=registry),
        authority=authority,
        audit=AuditStore(db_path=tmp_path / "audit.db"),
        checkpoint_store=ExecutionCheckpointStore(db_path=tmp_path / "executions.db"),
    )
    gui = GuiController(controller=backend, chat_store=ChatStore(tmp_path / "chats.db"))
    return backend, gui, ws


def test_activity_history_detail_timeline_and_read_only(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    backend, gui, ws = _build_live_gui(tmp_path)

    # Execute a real authorized operation -> creates ExecutionRecord, L6 lifecycle, and AuditStore row
    out = backend.process_message(f"list files in {ws}")
    assert "notes.txt" in out
    rec = backend.history.list_records()[-1]

    view = ActivityView(controller=gui)
    view.refresh_from_controller()
    assert len(view._cards) == 1
    assert view._cards[0].entry.status_label == "Completed"

    # Clicking card opens detail panel with identity, L6 timeline, and AuditStore event
    view.select_execution(rec.request_id)
    detail_text = "\n".join(lbl.text() for lbl in view.detail_panel.findChildren(QLabel))
    assert rec.request_id in detail_text
    assert "list_directory" in detail_text
    assert "Planning" in detail_text
    assert "AuditStore Events" in detail_text
    assert "SUCCEEDED" in detail_text

    # Activity is strictly read-only: no retry, resume, replay, or delete buttons
    btn_texts = [b.text().lower() for b in view.detail_panel.findChildren(QPushButton)]
    assert not any(k in t for t in btn_texts for k in ("retry", "resume", "replay", "delete"))


def test_activity_missing_historical_lifecycle_and_audit_redaction(qapp, tmp_path: Path, monkeypatch) -> None:
    _ensure_qapp()
    audit = AuditStore(db_path=tmp_path / "audit.db")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySecretTokenValue123456")

    audit.append(
        ExecutionRecord(
            request_id="REQ-OLD-1",
            raw_message="Used key AIzaSySecretTokenValue123456 safely",
            plan=Plan(intent="chat", tool="llm", parameters={}),
            outcome="SUCCESS",
        )
    )
    audit.append(
        ExecutionRecord(
            request_id="REQ-OTHER-2",
            raw_message="Unrelated audit row",
            plan=Plan(intent="write_clipboard", tool="clipboard", parameters={}),
            outcome="DENIED",
            success=False,
        )
    )

    backend = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.history.list_records.return_value = [
        ExecutionRecord(
            request_id="REQ-OLD-1",
            raw_message="older request without L6",
            plan=Plan(intent="chat", tool="llm", parameters={}),
            outcome="SUCCESS",
        )
    ]
    backend.get_lifecycle_record.return_value = None
    backend.get_incomplete_executions.return_value = []
    backend.audit = audit

    gui = GuiController(controller=backend, chat_store=ChatStore(tmp_path / "chats.db"))
    view = ActivityView(controller=gui)
    view.refresh_from_controller()
    view.select_execution("REQ-OLD-1")

    detail_text = "\n".join(lbl.text() for lbl in view.detail_panel.findChildren(QLabel))
    assert "Historical lifecycle events unavailable for this record." in detail_text
    assert "[REDACTED]" in detail_text
    assert "AIzaSySecretTokenValue123456" not in detail_text
    assert "REQ-OTHER-2" not in detail_text
    assert "Unrelated audit row" not in detail_text


def test_activity_filters_combined_and_reset(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    now = time.time()
    old_ts = now - (14 * 86400)

    records = [
        ExecutionRecord(
            request_id="REQ-F1",
            raw_message="list files today",
            plan=Plan(intent="list_directory", tool="filesystem", parameters={}),
            outcome="SUCCESS",
            timestamp=now,
        ),
        ExecutionRecord(
            request_id="REQ-F2",
            raw_message="copy blocked",
            plan=Plan(intent="write_clipboard", tool="clipboard", parameters={}),
            outcome="DENIED",
            success=False,
            timestamp=now,
        ),
        ExecutionRecord(
            request_id="REQ-F3",
            raw_message="old list files",
            plan=Plan(intent="list_directory", tool="filesystem", parameters={}),
            outcome="SUCCESS",
            timestamp=old_ts,
        ),
    ]

    view = ActivityView()
    view.load_activity(records)
    assert len(view._cards) == 3

    # Combined status + type + date filters
    view.outcome_combo.setCurrentText("Completed")
    view.type_combo.setCurrentText("list_directory")
    view.date_combo.setCurrentText("Today")
    assert len(view._cards) == 1
    assert view._cards[0].entry.execution_id == "REQ-F1"
    assert view.active_filters_lbl.isHidden() is False

    # No-match state
    view.search_input.line_edit.setText("nonexistent-query")
    assert len(view._cards) == 0
    assert "No executions match" in view.empty_lbl.text()

    # Clear filters restores all 3
    view.clear_filters()
    assert len(view._cards) == 3
    assert view.active_filters_lbl.isHidden() is True


def test_home_to_activity_deep_link_and_missing_execution(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    backend, gui, ws = _build_live_gui(tmp_path)
    backend.process_message(f"list files in {ws}")
    target_id = backend.history.list_records()[-1].request_id

    win = ShellMainWindow(
        controller=gui,
        adapter_mode=AdapterMode.LIVE,
        warm_up_on_start=False,
        settings=QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat),
    )
    win.switch_view(ViewMode.HOME)
    win.home_view.refresh()

    # Click recent activity button on Home -> navigates to Activity and opens detail for target_id
    act_btns = win.home_view.activity_list_widget.findChildren(QPushButton)
    assert len(act_btns) == 1
    act_btns[0].click()
    QApplication.processEvents()

    assert win.shell_vm.active_view == ViewMode.ACTIVITY
    assert win.activity_view._selected_execution_id == target_id
    detail_text = "\n".join(lbl.text() for lbl in win.activity_view.detail_panel.findChildren(QLabel))
    assert target_id in detail_text

    # Missing execution ID handled honestly without crashing
    assert win.activity_view.focus_execution("REQ-MISSING-999") is False
    err_text = "\n".join(lbl.text() for lbl in win.activity_view.detail_panel.findChildren(QLabel))
    assert "could not be found" in err_text.lower()
    win.close()


def test_activity_data_retrieval_failure_not_masked_as_empty(qapp) -> None:
    _ensure_qapp()
    mock_ctrl = MagicMock()
    mock_ctrl.get_history_records.side_effect = RuntimeError("history backend offline")

    view = ActivityView(controller=mock_ctrl)
    view.refresh_from_controller()
    assert "Could not load execution history: history backend offline" in view.empty_lbl.text()


def test_activity_audit_correlation_beyond_200_records(qapp, tmp_path: Path, monkeypatch) -> None:
    _ensure_qapp()
    audit = AuditStore(db_path=tmp_path / "audit.db")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyDeepHistorySecret999")

    # Target audit row at position 1, followed by 250 newer unrelated rows
    audit.append(
        ExecutionRecord(
            request_id="REQ-DEEP-001",
            raw_message="Deep historical action with AIzaSyDeepHistorySecret999",
            plan=Plan(intent="chat", tool="llm", parameters={}),
            outcome="SUCCESS",
        )
    )
    for i in range(250):
        audit.append(
            ExecutionRecord(
                request_id=f"REQ-NOISE-{i}",
                raw_message=f"Newer record {i}",
                plan=Plan(intent="chat", tool="llm", parameters={}),
                outcome="SUCCESS",
            )
        )

    backend = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.history.list_records.return_value = [
        ExecutionRecord(
            request_id="REQ-DEEP-001",
            raw_message="Deep historical action",
            plan=Plan(intent="chat", tool="llm", parameters={}),
            outcome="SUCCESS",
        )
    ]
    backend.get_lifecycle_record.return_value = None
    backend.get_incomplete_executions.return_value = []
    backend.audit = audit

    gui = GuiController(controller=backend, chat_store=ChatStore(tmp_path / "chats.db"))
    view = ActivityView(controller=gui)
    view.refresh_from_controller()
    view.select_execution("REQ-DEEP-001")

    detail_text = "\n".join(lbl.text() for lbl in view.detail_panel.findChildren(QLabel))
    assert "REQ-DEEP-001" in detail_text
    assert "[REDACTED]" in detail_text
    assert "AIzaSyDeepHistorySecret999" not in detail_text
    assert "REQ-NOISE-" not in detail_text
