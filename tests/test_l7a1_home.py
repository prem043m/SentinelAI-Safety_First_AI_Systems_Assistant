"""Milestone L7a.1 tests: Home Operational Dashboard."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.core.chat_store import ChatStore
from app.core.history import ExecutionRecord
from app.core.lifecycle import ExecutionLifecycleRecord, LifecycleState
from app.gui.adapters import AdapterMode, create_adapter_bundle
from app.gui.controllers.gui_controller import GuiController
from app.gui.screens.home_view import HomeView
from app.gui.shell.main_window import ShellMainWindow
from app.gui.state import AppState, ViewMode
from app.gui.widgets.chat_area import MessageCard
from app.models.plan import Plan
from app.policy.engine import PolicyDecision
from app.policy.risk import RiskLevel
from app.tools.base import ExecutionResult


def _ensure_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_mock_backend() -> MagicMock:
    backend = MagicMock()
    backend.context_manager = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.context_manager.artifact_store.list_all.return_value = []
    backend.history.list_records.return_value = []
    backend.authority.list_roots.return_value = []
    backend.executor = MagicMock()
    backend.executor._registry = {}
    backend.warm_up.return_value = {"connected": False, "model_installed": False}
    backend.is_cancellation_requested.return_value = False
    backend.last_quiz_session = None
    backend.last_lifecycle_record = None
    return backend


def test_home_operational_status_never_fakes_ready(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    gui = GuiController(controller=_make_mock_backend(), chat_store=ChatStore(tmp_path / "chats.db"))
    adapters = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui)
    home = HomeView(adapters, controller=gui)

    # Initial disconnected state -> Unavailable (NOT Ready)
    assert home.operational_badge.text() == "Unavailable"

    # Missing credentials -> Not configured
    home.update_status(
        {
            "provider_name": "Google Gemini",
            "model_name": "gemini-2.5-flash",
            "classification": "Cloud",
            "credential_configured": False,
            "ollama_connected": False,
        }
    )
    assert home.operational_badge.text() == "Not configured"
    assert "Not configured" in home.health_status_lbl.text()

    # Connected & configured -> Ready
    home.update_status(
        {
            "provider_name": "Ollama",
            "model_name": "llama3.2:1b",
            "classification": "Local",
            "credential_configured": True,
            "ollama_connected": True,
        }
    )
    assert home.operational_badge.text() == "Ready"
    assert "llama3.2:1b" in home.health_status_lbl.text()

    # Working & Waiting for approval transitions
    home.update_execution_state(AppState.PROCESSING)
    assert home.operational_badge.text() == "Working"

    home.update_execution_state(AppState.WAITING_CONFIRMATION)
    assert home.operational_badge.text() == "Waiting for approval"


def test_home_current_execution_and_interrupted_state(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    gui = GuiController(controller=_make_mock_backend(), chat_store=ChatStore(tmp_path / "chats.db"))
    adapters = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui)
    home = HomeView(adapters, controller=gui)

    # Idle -> empty state, Open in Chat button hidden
    assert home.exec_open_btn.isHidden() is True
    assert "No active execution" in home.exec_summary_lbl.text()

    # Interrupted L6 lifecycle record -> Interrupted badge + Open in Chat visible
    lc = ExecutionLifecycleRecord.create_default("REQ-INT-1", "list workspace files")
    lc.intent = "list_directory"
    lc.transition(LifecycleState.VALIDATING)
    lc.transition(LifecycleState.AUTHORIZED)
    lc.transition(LifecycleState.EXECUTING)
    lc.transition(LifecycleState.INTERRUPTED)
    home.update_lifecycle(lc)

    assert home.operational_badge.text() == "Interrupted"
    assert "list workspace files" in home.exec_summary_lbl.text()
    assert home.exec_open_btn.isHidden() is False


def test_home_recent_conversations_restore_and_new_chat(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    store = ChatStore(tmp_path / "chats.db")
    s1 = store.create_session("Project Review")
    store.append_message(s1.id, "user", "Summarize README")
    store.append_message(s1.id, "assistant", "README summary ready.")

    gui = GuiController(controller=_make_mock_backend(), chat_store=store)
    adapters = create_adapter_bundle(mode=AdapterMode.MOCK, gui_controller=gui)
    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    win = ShellMainWindow(
        controller=gui,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=settings,
    )
    win.switch_view(ViewMode.HOME)

    # Home lists the ChatStore session
    conv_btns = win.home_view.convs_list_widget.findChildren(QPushButton)
    assert len(conv_btns) == 1
    assert "Project Review" in conv_btns[0].text()

    # Clicking the conversation restores it and navigates to Chat
    conv_btns[0].click()
    QApplication.processEvents()
    assert win.shell_vm.active_view == ViewMode.CHAT
    assert len(win.chat_area.findChildren(MessageCard)) == 2

    # Clicking New Chat from Home creates a new session and opens empty Chat
    win.switch_view(ViewMode.HOME)
    win.home_view.new_chat_btn.click()
    QApplication.processEvents()
    assert win.shell_vm.active_view == ViewMode.CHAT
    assert len(gui.list_sessions()) == 2
    assert win.chat_area.findChildren(MessageCard) == []
    win.close()


def test_home_recent_activity_and_suggestions_from_real_state(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    backend = _make_mock_backend()
    rec = ExecutionRecord(
        request_id="REQ-HOME-1",
        raw_message="list files in workspace",
        plan=Plan(intent="list_directory", tool="filesystem", parameters={}),
        policy_decision=PolicyDecision(allowed=True, risk=RiskLevel.LOW, confirmation_required=False),
        tool_result=ExecutionResult(success=True, message="3 items"),
        timings={"total": 18.4},
        outcome="SUCCESS",
    )
    backend.history.list_records.return_value = [rec]

    gui = GuiController(controller=backend, chat_store=ChatStore(tmp_path / "chats.db"))
    adapters = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui)
    home = HomeView(adapters, controller=gui)

    act_btns = home.activity_list_widget.findChildren(QPushButton)
    assert len(act_btns) == 1
    assert "18.4 ms" in act_btns[0].text()
    assert "list files in workspace" in act_btns[0].text()

    opened_execs: list[str] = []
    home.open_execution_requested.connect(opened_execs.append)
    act_btns[0].click()
    assert opened_execs == ["REQ-HOME-1"]

    # Suggestions derived from real state (offline provider, empty roots, no sessions)
    sug_text = "\n".join(lbl.text() for lbl in home.suggestions_card.findChildren(QLabel))
    assert "offline" in sug_text.lower()
    assert "workspace folder" in sug_text.lower()
    assert "new chat" in sug_text.lower()


def test_home_data_retrieval_failure_does_not_masquerade_as_empty(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    gui = GuiController(controller=_make_mock_backend(), chat_store=ChatStore(tmp_path / "chats.db"))
    gui.list_sessions = MagicMock(side_effect=RuntimeError("chats.db locked"))
    gui.get_history_records = MagicMock(side_effect=RuntimeError("history unavailable"))

    adapters = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui)
    home = HomeView(adapters, controller=gui)

    conv_labels = "\n".join(lbl.text() for lbl in home.convs_list_widget.findChildren(QLabel))
    act_labels = "\n".join(lbl.text() for lbl in home.activity_list_widget.findChildren(QLabel))
    assert "Could not load conversations: chats.db locked" in conv_labels
    assert "Could not load executions: history unavailable" in act_labels


def test_home_responsive_layout_and_suggestion_sync(qapp, tmp_path: Path) -> None:
    _ensure_qapp()
    from PySide6.QtCore import Qt

    gui = GuiController(controller=_make_mock_backend(), chat_store=ChatStore(tmp_path / "chats.db"))
    adapters = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui)
    home = HomeView(adapters, controller=gui)
    home.show()

    assert home.scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff

    # Wide desktop: 2-column grids
    home.resize(900, 720)
    QApplication.processEvents()
    assert home._is_narrow_cards is False
    assert home.top_grid.indexOf(home.exec_card) >= 0
    _, col, _, _ = home.top_grid.getItemPosition(home.top_grid.indexOf(home.exec_card))
    assert col == 1

    # Narrow 860x620 window with Inspector open (~390px HomeView width): 1-column stack
    home.resize(390, 560)
    QApplication.processEvents()
    assert home._is_narrow_cards is True
    row, col, _, _ = home.top_grid.getItemPosition(home.top_grid.indexOf(home.exec_card))
    assert (row, col) == (1, 0)
    assert home._quick_cols == 2

    # Suggested Actions syncs immediately on update_status()
    home.update_status(
        {
            "provider_name": "Google Gemini",
            "model_name": "gemini-2.5-flash",
            "classification": "Cloud",
            "credential_configured": False,
            "ollama_connected": False,
        }
    )
    sug_text = "\n".join(lbl.text() for lbl in home.suggestions_card.findChildren(QLabel))
    assert "credentials missing" in sug_text.lower()
