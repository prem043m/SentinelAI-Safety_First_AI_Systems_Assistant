"""Main Window for Sentinel Command Center.

Assembles top status bar, collapsible sidebar navigation, chat area, composer,
and dedicated views for Workflows, Artifacts, Activity, and Settings.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord
from app.gui.branding import load_app_icon
from app.gui.controllers.gui_controller import GuiController
from app.gui.state import AppState, ViewMode
from app.gui.theme import COMMAND_CENTER_STYLESHEET
from app.gui.widgets.activity_view import ActivityView
from app.gui.widgets.artifact_view import ArtifactView
from app.gui.widgets.chat_area import ChatArea
from app.gui.widgets.composer import Composer
from app.gui.widgets.settings_view import SettingsView
from app.gui.widgets.sidebar import Sidebar
from app.gui.widgets.top_bar import TopBar
from app.gui.widgets.workflow_view import WorkflowView

logger = logging.getLogger("SentinelAI.MainWindow")


class MainWindow(QMainWindow):
    """Primary application window for the Sentinel Command Center."""

    def __init__(self, controller: GuiController | None = None) -> None:
        super().__init__()
        self.controller = controller or GuiController()
        self.setWindowTitle("SentinelAI — Command Center")
        self.setWindowIcon(load_app_icon())
        self.resize(1200, 800)
        self.setMinimumSize(960, 600)

        # Apply dark command center theme
        self.setStyleSheet(COMMAND_CENTER_STYLESHEET)

        self._init_ui()
        self._setup_shortcuts()
        self._connect_signals()

        # Perform initial warm-up and status check
        self.controller.warm_up()

    def _init_ui(self) -> None:
        root_widget = QWidget(self)
        root_layout = QVBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ── 1. Top Bar ──────────────────────────────────────────────
        self.top_bar = TopBar(self)
        root_layout.addWidget(self.top_bar)

        # ── 2. Body Area (Sidebar + Stacked Views) ───────────────────
        body_widget = QWidget()
        body_layout = QHBoxLayout(body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.sidebar = Sidebar(self)
        body_layout.addWidget(self.sidebar)

        # Stacked Views Container
        self.view_stack = QStackedWidget(self)

        # View 0: Chat View (ChatArea + Composer)
        chat_container = QWidget()
        chat_layout = QVBoxLayout(chat_container)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)

        self.chat_area = ChatArea(self)
        chat_layout.addWidget(self.chat_area, 1)

        self.composer = Composer(self)
        chat_layout.addWidget(self.composer)
        self.view_stack.addWidget(chat_container)

        # View 1: Workflows View
        self.workflow_view = WorkflowView(self)
        self.view_stack.addWidget(self.workflow_view)

        # View 2: Artifacts View
        self.artifact_view = ArtifactView(self)
        self.view_stack.addWidget(self.artifact_view)

        # View 3: Activity View
        self.activity_view = ActivityView(self)
        self.view_stack.addWidget(self.activity_view)

        # View 4: Settings View
        self.settings_view = SettingsView(controller=self.controller, parent=self)
        self.view_stack.addWidget(self.settings_view)

        body_layout.addWidget(self.view_stack, 1)
        root_layout.addWidget(body_widget, 1)

        self.setCentralWidget(root_widget)

    def _setup_shortcuts(self) -> None:
        """Register keyboard shortcuts for fast operation."""
        # Ctrl+L: Focus Composer Input
        sc_focus = QShortcut(QKeySequence("Ctrl+L"), self)
        sc_focus.activated.connect(self.composer.input_edit.setFocus)

        # Ctrl+K: Clear Session
        sc_clear = QShortcut(QKeySequence("Ctrl+K"), self)
        sc_clear.activated.connect(self._handle_clear_session)

        # Ctrl+,: Settings
        sc_settings = QShortcut(QKeySequence("Ctrl+,"), self)
        sc_settings.activated.connect(lambda: self._switch_view(ViewMode.SETTINGS))

        # Ctrl+Shift+A: Artifacts
        sc_artifacts = QShortcut(QKeySequence("Ctrl+Shift+A"), self)
        sc_artifacts.activated.connect(lambda: self._switch_view(ViewMode.ARTIFACTS))

        # Esc: Stop active operation
        sc_stop = QShortcut(QKeySequence(Qt.Key_Escape), self)
        sc_stop.activated.connect(self.controller.request_stop)

    def _connect_signals(self) -> None:
        """Wire UI events to GuiController and vice versa."""
        # Composer -> Controller
        self.composer.message_submitted.connect(self._handle_user_message)
        self.composer.stop_requested.connect(self.controller.request_stop)

        # Confirmation Banner -> Controller
        self.chat_area.approval_submitted.connect(self._handle_approval)
        self.chat_area.cancellation_submitted.connect(self.controller.cancel_confirmation)

        # Workflow View -> Controller
        self.workflow_view.stop_requested.connect(self.controller.request_stop)

        # Top Bar Refresh
        self.top_bar.refresh_requested.connect(self.controller.warm_up)

        # Sidebar Navigation & Utilities
        self.sidebar.view_changed.connect(self._switch_view)
        self.sidebar.clear_session_requested.connect(self._handle_clear_session)

        # Controller Signals -> UI
        self.controller.state_changed.connect(self._on_state_changed)
        self.controller.token_received.connect(self.chat_area.append_stream_token)
        self.controller.response_completed.connect(self._on_response_completed)
        self.controller.confirmation_requested.connect(self._on_confirmation_requested)
        self.controller.status_updated.connect(self.top_bar.update_status)
        self.controller.error_occurred.connect(self.chat_area.show_error)

    # ── Event Handlers ──────────────────────────────────────────

    def _handle_user_message(self, text: str) -> None:
        """Add user message to chat and submit to controller."""
        self.chat_area.add_user_message(text)
        self.chat_area.start_streaming_assistant_message()
        success = self.controller.submit_message(text)
        if not success:
            self.chat_area.discard_active_assistant_card()
            self.chat_area.discard_last_user_message()
            logger.warning("Submission rejected by controller")

    def _handle_approval(self) -> None:
        """Start a fresh assistant card below the banner and submit approval."""
        self.chat_area.start_streaming_assistant_message()
        if not self.controller.approve_confirmation():
            self.chat_area.discard_active_assistant_card()

    def _handle_clear_session(self) -> None:
        self.controller.clear_session()
        self.chat_area.clear_chat()
        self.artifact_view.load_artifacts([])
        self.activity_view.load_activity([])
        self.workflow_view.clear_workflow()

    def _switch_view(self, mode: ViewMode) -> None:
        mode_indices = {
            ViewMode.CHAT: 0,
            ViewMode.WORKFLOWS: 1,
            ViewMode.ARTIFACTS: 2,
            ViewMode.ACTIVITY: 3,
            ViewMode.SETTINGS: 4,
        }
        idx = mode_indices.get(mode, 0)
        self.view_stack.setCurrentIndex(idx)
        self.sidebar.set_active_view(mode)

        # Refresh data for active view
        if mode == ViewMode.WORKFLOWS:
            records = self.controller.get_history_records()
            for rec in reversed(records):
                tr = getattr(rec, "tool_result", None)
                if tr and hasattr(tr, "data") and isinstance(tr.data, dict) and "workflow_result" in tr.data:
                    self.workflow_view.update_workflow(tr.data["workflow_result"])
                    break
        elif mode == ViewMode.ARTIFACTS:
            self.artifact_view.load_artifacts(self.controller.get_artifacts())
        elif mode == ViewMode.ACTIVITY:
            self.activity_view.load_activity(self.controller.get_history_records())
        elif mode == ViewMode.SETTINGS:
            if hasattr(self.settings_view, "refresh_sandbox"):
                self.settings_view.refresh_sandbox()

    def _on_state_changed(self, state: AppState) -> None:
        self.composer.update_state(state)

    def _on_response_completed(self, text: str, record: ExecutionRecord | None) -> None:
        self.chat_area.finish_assistant_message(text, record)
        # Check if workflow result was produced
        wf_result = getattr(record, "tool_result", None) if record else None
        if wf_result and hasattr(wf_result, "data") and isinstance(wf_result.data, dict):
            wf_res = wf_result.data.get("workflow_result")
            if wf_res:
                self.workflow_view.update_workflow(wf_res)

    def _on_confirmation_requested(self, intent: str, risk: str, message: str) -> None:
        self.chat_area.discard_active_assistant_card()
        self.chat_area.show_confirmation_banner(intent, risk, message)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Safely handle window close while processing."""
        if hasattr(self.controller, "shutdown"):
            self.controller.shutdown()
        elif self.controller.state in (AppState.PROCESSING, AppState.STREAMING):
            logger.info("Window closing during active processing. Requesting cancellation...")
            self.controller.request_stop()
        event.accept()
