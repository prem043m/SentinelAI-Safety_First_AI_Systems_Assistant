"""Four-layer MainWindow shell for SentinelAI Desktop (Milestone I3)."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord
from app.gui.adapters import AdapterBundle, AdapterMode, create_adapter_bundle
from app.gui.adapters.ports import GlobalSearchResultDTO
from app.gui.branding import load_app_icon
from app.gui.components import EmptyStateWidget, SentinelCard
from app.gui.controllers.gui_controller import GuiController
from app.gui.icons import IconName
from app.gui.screens import (
    AutomationsView,
    CapabilitiesView,
    HomeView,
    WorkspaceView,
)
from app.gui.shell.inspector import ContextualInspector
from app.gui.shell.sidebar import ShellSidebar
from app.gui.shell.status_bar import FooterStatusBar
from app.gui.shell.top_bar import ShellTopBar
from app.gui.state import AppState, ViewMode
from app.gui.theme import COMMAND_CENTER_STYLESHEET, ColorTokens, Spacing
from app.gui.viewmodels import ShellViewModel
from app.gui.widgets.activity_view import ActivityView
from app.gui.widgets.artifact_view import ArtifactView
from app.gui.widgets.chat_area import ChatArea
from app.gui.widgets.composer import Composer
from app.gui.widgets.global_search_dialog import GlobalSearchDialog
from app.gui.widgets.settings_view import SettingsView

logger = logging.getLogger("SentinelAI.ShellMainWindow")


class _ScreenPlaceholder(QWidget):
    """Honest placeholder container for screens whose full UX arrives in I5/I7."""

    def __init__(
        self,
        title: str,
        description: str,
        *,
        icon_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        layout.setSpacing(Spacing.LG)
        layout.addWidget(
            EmptyStateWidget(title, description, icon_name=icon_name, parent=self)
        )
        layout.addStretch(1)


class ShellMainWindow(QMainWindow):
    """Four-layer SentinelAI Desktop shell (Navigation, Canvas, Inspector, Composer)."""

    _SETTINGS_ORG = "SentinelAI"
    _SETTINGS_APP = "Desktop"
    _KEY_INSPECTOR_WIDTH = "shell/inspector_width"
    _KEY_INSPECTOR_VISIBLE = "shell/inspector_visible"

    def __init__(
        self,
        controller: GuiController | None = None,
        *,
        adapter_mode: AdapterMode = AdapterMode.LIVE,
        adapters: AdapterBundle | None = None,
        warm_up_on_start: bool = True,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__()
        self.controller = controller or GuiController()
        self.adapters = adapters or create_adapter_bundle(
            mode=adapter_mode,
            gui_controller=self.controller if adapter_mode == AdapterMode.LIVE else None,
        )
        self.shell_vm = ShellViewModel(self.adapters, parent=self)
        self._settings = settings or QSettings(self._SETTINGS_ORG, self._SETTINGS_APP)

        self.setWindowTitle("SentinelAI")
        self.setWindowIcon(load_app_icon())
        self.resize(1280, 820)
        self.setMinimumSize(800, 560)
        self.setStyleSheet(COMMAND_CENTER_STYLESHEET)

        self._init_ui()
        self._restore_preferences()
        self._setup_shortcuts()
        self._connect_signals()

        self.top_bar.set_workspaces(self.adapters.workspace.list_workspaces())
        self._restore_chat_sessions()
        if warm_up_on_start and not self.adapters.is_demo_mode:
            self.controller.warm_up()

    def _init_ui(self) -> None:
        root_widget = QWidget(self)
        root_widget.setObjectName("ShellRoot")
        root_widget.setStyleSheet(f"#ShellRoot {{ background-color: {ColorTokens.BG_APP}; }}")
        root_layout = QVBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Layer 1a: Global Top Bar
        self.top_bar = ShellTopBar(is_demo_mode=self.adapters.is_demo_mode, parent=self)
        root_layout.addWidget(self.top_bar)

        # Body: Sidebar + Splitter(Workspace Canvas, Contextual Inspector)
        body_widget = QWidget(self)
        body_layout = QHBoxLayout(body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # Layer 1b: 7-section Global Sidebar
        self.sidebar = ShellSidebar(self)
        body_layout.addWidget(self.sidebar)

        # Splitter between Layer 2 (Workspace Canvas) and Layer 3 (Contextual Inspector)
        self.splitter = QSplitter(Qt.Horizontal, body_widget)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(2)
        self.splitter.setStyleSheet(
            f"QSplitter::handle {{ background-color: {ColorTokens.BORDER_SUBTLE}; }}"
        )

        # Layer 2: Workspace Canvas (7 destinations + Settings)
        self.view_stack = QStackedWidget(self.splitter)
        self._view_indices: dict[ViewMode, int] = {}

        # 0. Home
        self.home_view = HomeView(self.adapters, controller=self.controller, parent=self)
        self.home_view.navigate_requested.connect(self.switch_view)
        self.home_view.new_chat_requested.connect(self._handle_new_session)
        self.home_view.open_session_requested.connect(self._handle_switch_session)
        self.home_view.open_execution_requested.connect(self._open_activity_execution)
        self.home_view.refresh_requested.connect(self.controller.warm_up)
        self._register_view(ViewMode.HOME, self.home_view)

        # 1. Workspace
        self.workspace_view = WorkspaceView(self.adapters.workspace, controller=self.controller, parent=self)
        self.workspace_view.configure_roots_requested.connect(lambda: self.switch_view(ViewMode.SETTINGS))
        self._register_view(ViewMode.WORKSPACE, self.workspace_view)

        # 2. Chat (+ Layer 4 Command Composer)
        chat_container = QWidget(self)
        chat_layout = QVBoxLayout(chat_container)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)
        self.chat_area = ChatArea(chat_container)
        chat_layout.addWidget(self.chat_area, 1)
        self.composer = Composer(chat_container)
        self.composer.set_commands(self.adapters.capabilities.list_commands())
        chat_layout.addWidget(self.composer)
        self._register_view(ViewMode.CHAT, chat_container)

        # 3. Capabilities
        self.capabilities_view = CapabilitiesView(self.adapters.capabilities, parent=self)
        self.capabilities_view.open_settings_requested.connect(lambda: self.switch_view(ViewMode.SETTINGS))
        self.capabilities_view.use_command_requested.connect(self._use_command_in_chat)
        self._register_view(ViewMode.CAPABILITIES, self.capabilities_view)

        # 4. Automations (honest UNAVAILABLE state)
        self.automations_view = AutomationsView(self.adapters.automations, parent=self)
        self._register_view(ViewMode.AUTOMATIONS, self.automations_view)

        # 5. Activity
        self.activity_view = ActivityView(self, controller=self.controller)
        self._register_view(ViewMode.ACTIVITY, self.activity_view)

        # 6. Artifacts
        self.artifact_view = ArtifactView(self, adapter=self.adapters.artifacts, controller=self.controller)
        self._register_view(ViewMode.ARTIFACTS, self.artifact_view)

        # 7. Settings (opened from Top Bar)
        self.settings_view = SettingsView(controller=self.controller, parent=self, settings=self._settings)
        self.chat_area.set_details_mode(self.settings_view.details_mode_combo.currentText())
        self.settings_view.details_mode_changed.connect(self.chat_area.set_details_mode)
        self.settings_view.appearance_changed.connect(self._apply_appearance_preferences)
        self._register_view(ViewMode.SETTINGS, self.settings_view)

        self.splitter.addWidget(self.view_stack)

        # Layer 3: Contextual Inspector
        self.inspector = ContextualInspector(self.splitter)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)

        body_layout.addWidget(self.splitter, 1)
        root_layout.addWidget(body_widget, 1)

        # Layer 1c: Footer Status Bar
        self.status_bar = FooterStatusBar(parent=self)
        root_layout.addWidget(self.status_bar)

        self.setCentralWidget(root_widget)
        landing_map = {
            "Chat": ViewMode.CHAT,
            "Home": ViewMode.HOME,
            "Workspace": ViewMode.WORKSPACE,
            "Activity": ViewMode.ACTIVITY,
        }
        landing_name = str(self._settings.value("app/default_landing_page", "Chat"))
        self.switch_view(landing_map.get(landing_name, ViewMode.CHAT))
        self._apply_appearance_preferences(
            str(self._settings.value("appearance/accent_color", ColorTokens.ACCENT_PRIMARY)),
            str(self._settings.value("appearance/density", "Standard")),
        )

    def _apply_appearance_preferences(self, _accent: str, density: str) -> None:
        spacing = 10 if density == "Compact" else 16
        if hasattr(self.chat_area, "_layout"):
            self.chat_area._layout.setSpacing(spacing)

    def _register_view(self, mode: ViewMode, widget: QWidget) -> None:
        idx = self.view_stack.addWidget(widget)
        self._view_indices[mode] = idx

    def _restore_preferences(self) -> None:
        saved_width = self._settings.value(self._KEY_INSPECTOR_WIDTH, 320, type=int)
        saved_visible = self._settings.value(self._KEY_INSPECTOR_VISIBLE, True, type=bool)
        clamped_w = max(240, min(520, int(saved_width)))
        self.shell_vm.set_inspector_width(clamped_w)
        self.splitter.setSizes([max(500, self.width() - clamped_w), clamped_w])
        self.inspector.setVisible(bool(saved_visible))
        if not saved_visible:
            self.shell_vm.toggle_inspector()

    def _save_preferences(self) -> None:
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and sizes[1] > 0:
            self._settings.setValue(self._KEY_INSPECTOR_WIDTH, sizes[1])
        self._settings.setValue(self._KEY_INSPECTOR_VISIBLE, self.inspector.isVisible())

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.top_bar.focus_search)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._handle_new_chat)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self.toggle_inspector)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._focus_composer)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.switch_view(ViewMode.SETTINGS))
        QShortcut(
            QKeySequence("Ctrl+Shift+A"),
            self,
            activated=lambda: self.switch_view(ViewMode.ARTIFACTS),
        )
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._handle_escape)

    def _connect_signals(self) -> None:
        self.top_bar.refresh_requested.connect(self.controller.warm_up)
        self.top_bar.settings_requested.connect(lambda: self.switch_view(ViewMode.SETTINGS))
        self.top_bar.inspector_toggle_requested.connect(self.toggle_inspector)
        self.top_bar.workspace_selected.connect(self._handle_workspace_selected)
        self.top_bar.search_submitted.connect(self._open_global_search)

        self.sidebar.view_changed.connect(self.switch_view)
        self.sidebar.clear_session_requested.connect(self._handle_clear_session)
        self.sidebar.new_chat_requested.connect(self._handle_new_session)
        self.sidebar.session_selected.connect(self._handle_switch_session)
        self.sidebar.session_rename_requested.connect(self.controller.rename_session)
        self.sidebar.session_delete_requested.connect(self._handle_delete_session)

        self.inspector.close_requested.connect(self.toggle_inspector)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        # Chat + Composer <-> GuiController
        self.composer.message_submitted.connect(self._handle_user_message)
        self.composer.stop_requested.connect(self.controller.request_stop)
        self.chat_area.approval_submitted.connect(self._handle_approval)
        self.chat_area.cancellation_submitted.connect(self.controller.cancel_confirmation)
        self.chat_area.prompt_selected.connect(self._handle_prompt_selected)
        self.chat_area.retry_requested.connect(self._handle_user_message)
        self.chat_area.lifecycle_retry_requested.connect(self.controller.retry_execution)
        self.chat_area.quiz_restart_requested.connect(lambda: self._use_command_in_chat("/quiz"))

        self.controller.state_changed.connect(self.composer.update_state)
        self.controller.state_changed.connect(self.home_view.update_execution_state)
        self.controller.token_received.connect(self.chat_area.append_stream_token)
        self.controller.response_completed.connect(self._on_response_completed)
        self.controller.quiz_started.connect(self.chat_area.show_quiz_card)
        self.controller.lifecycle_updated.connect(self._on_lifecycle_updated)
        self.controller.confirmation_requested.connect(self._on_confirmation_requested)
        self.controller.status_updated.connect(self._on_status_updated)
        self.controller.error_occurred.connect(self.chat_area.show_error)
        self.controller.sandbox_updated.connect(self._refresh_workspaces)
        self.controller.workspace_changed.connect(self._on_workspace_changed)
        self.controller.sessions_updated.connect(self._refresh_sidebar_sessions)
        self.controller.session_changed.connect(lambda _sid: self._refresh_sidebar_sessions())

    def _restore_chat_sessions(self) -> None:
        self._refresh_sidebar_sessions()
        sid = getattr(self.controller, "active_session_id", None)
        if isinstance(sid, str) and sid:
            msgs = self.controller.get_session_messages()
            if isinstance(msgs, list) and msgs:
                self.chat_area.load_session_messages(msgs)

    def _refresh_sidebar_sessions(self, *_args: object) -> None:
        self.sidebar.set_sessions(
            self.controller.list_sessions(),
            active_session_id=self.controller.active_session_id,
        )
        self.home_view.refresh_conversations()

    def _handle_new_session(self) -> None:
        self.controller.create_new_session()
        self.chat_area.clear_chat()
        self.switch_view(ViewMode.CHAT)
        self.composer.input_edit.setFocus()

    def _handle_switch_session(self, session_id: str) -> None:
        messages = self.controller.switch_session(session_id)
        self.chat_area.load_session_messages(messages)
        self.switch_view(ViewMode.CHAT)

    def _handle_delete_session(self, session_id: str) -> None:
        self.controller.delete_session(session_id)
        self.chat_area.load_session_messages(self.controller.get_session_messages())

    def _refresh_workspaces(self) -> None:
        self.top_bar.set_workspaces(self.adapters.workspace.list_workspaces())
        self.workspace_view.refresh()
        self.home_view.refresh()

    def _on_workspace_changed(self, _path: str) -> None:
        self.top_bar.set_workspaces(self.adapters.workspace.list_workspaces())
        self.home_view.refresh()

    def _handle_workspace_selected(self, workspace_id: str) -> None:
        if not workspace_id:
            self.controller.clear_active_workspace()
            return
        for ws in self.adapters.workspace.list_workspaces():
            if ws.workspace_id == workspace_id and ws.root_path:
                self.controller.set_active_workspace(ws.root_path)
                break

    def _on_status_updated(self, status: dict[str, Any]) -> None:
        self.top_bar.update_status(status)
        self.status_bar.update_status(status)
        self.home_view.update_status(status)

    def _open_activity_execution(self, execution_id: str) -> None:
        self.switch_view(ViewMode.ACTIVITY)
        self.activity_view.focus_execution(execution_id)

    def _open_global_search(self, query: str = "") -> None:
        if self.adapters.search is None:
            return
        if getattr(self, "global_search_dialog", None) is None:
            self.global_search_dialog = GlobalSearchDialog(self.adapters.search, parent=self)
            self.global_search_dialog.result_activated.connect(self._handle_search_result_activated)
        self.global_search_dialog.open_with_query(query)

    def _handle_search_result_activated(self, dto: GlobalSearchResultDTO) -> None:
        dlg = getattr(self, "global_search_dialog", None)
        if dto.source_type == "conversations":
            sess = self.controller.chat_store.get_session(dto.resource_id)
            if sess is None:
                if dlg is not None:
                    dlg.show_navigation_error("Conversation no longer exists.")
                return
            self._handle_switch_session(dto.resource_id)
            if dlg is not None:
                dlg.hide()
        elif dto.source_type == "activity":
            records = {getattr(r, "request_id", ""): r for r in self.controller.get_history_records()}
            if dto.resource_id not in records:
                if dlg is not None:
                    dlg.show_navigation_error("Execution record is no longer available in session history.")
                return
            self._open_activity_execution(dto.resource_id)
            if dlg is not None:
                dlg.hide()
        elif dto.source_type == "artifacts":
            self.switch_view(ViewMode.ARTIFACTS)
            if not self.artifact_view.select_artifact_by_id(dto.resource_id):
                if dlg is not None:
                    dlg.show_navigation_error("Artifact is no longer available in session store.")
                return
            if dlg is not None:
                dlg.hide()
        elif dto.source_type == "capabilities":
            self.switch_view(ViewMode.CAPABILITIES)
            if hasattr(self.capabilities_view, "viewmodel"):
                self.capabilities_view.viewmodel.select_capability(dto.resource_id)
            if dlg is not None:
                dlg.hide()

    def _on_lifecycle_updated(self, record: object) -> None:
        self.chat_area.show_lifecycle_card(record)
        self.workspace_view.update_execution_context(record)
        self.home_view.update_lifecycle(record)
        self.home_view.refresh()
        if self.shell_vm.active_view == ViewMode.ACTIVITY:
            self.activity_view.refresh_from_controller()

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and sizes[1] > 0:
            self.shell_vm.set_inspector_width(sizes[1])
            self._settings.setValue(self._KEY_INSPECTOR_WIDTH, sizes[1])

    def toggle_inspector(self) -> None:
        visible = self.shell_vm.toggle_inspector()
        self.inspector.setVisible(visible)
        self._settings.setValue(self._KEY_INSPECTOR_VISIBLE, visible)

    def switch_view(self, mode: ViewMode) -> None:
        idx = self._view_indices.get(mode)
        if idx is None:
            return
        self.view_stack.setCurrentIndex(idx)
        self.sidebar.set_active_view(mode)
        self.shell_vm.set_active_view(mode)
        self.inspector.set_context(mode)

        if mode == ViewMode.HOME:
            self.home_view.refresh()
        elif mode == ViewMode.WORKSPACE:
            self.workspace_view.refresh()
        elif mode == ViewMode.CAPABILITIES:
            self.capabilities_view.refresh()
        elif mode == ViewMode.ARTIFACTS:
            self.artifact_view.refresh()
        elif mode == ViewMode.ACTIVITY:
            self.activity_view.refresh_from_controller()
        elif mode == ViewMode.SETTINGS and hasattr(self.settings_view, "refresh_sandbox"):
            self.settings_view.refresh_sandbox()

    def _focus_composer(self) -> None:
        self.switch_view(ViewMode.CHAT)
        self.composer.input_edit.setFocus()

    def _handle_prompt_selected(self, prompt_text: str) -> None:
        self.composer.input_edit.setPlainText(prompt_text)
        self.composer.input_edit.setFocus()

    def _use_command_in_chat(self, command: str) -> None:
        self.switch_view(ViewMode.CHAT)
        self.composer.input_edit.setPlainText(f"{command} ")
        cursor = self.composer.input_edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.composer.input_edit.setTextCursor(cursor)
        self.composer.input_edit.setFocus()

    def _handle_new_chat(self) -> None:
        self.switch_view(ViewMode.CHAT)
        self.composer.input_edit.setFocus()

    def _handle_escape(self) -> None:
        if self.top_bar.search_input.line_edit.hasFocus():
            self.top_bar.search_input.clear()
            self.view_stack.currentWidget().setFocus()
            return
        self.controller.request_stop()

    def _handle_user_message(self, text: str) -> None:
        self.chat_area.add_user_message(text)
        self.chat_area.start_streaming_assistant_message()
        if not self.controller.submit_message(text):
            self.chat_area.discard_active_assistant_card()
            self.chat_area.discard_last_user_message()

    def _handle_approval(self) -> None:
        self.chat_area.start_streaming_assistant_message()
        if not self.controller.approve_confirmation():
            self.chat_area.discard_active_assistant_card()

    def _handle_clear_session(self) -> None:
        self.controller.clear_session()
        self.chat_area.clear_chat()
        self.artifact_view.load_artifacts([])
        self.activity_view.load_activity([])

    def _on_response_completed(self, text: str, record: ExecutionRecord | None) -> None:
        self.chat_area.finish_assistant_message(text, record)
        self.home_view.refresh()
        self.artifact_view.refresh()

    def _on_confirmation_requested(self, intent: str, risk: str, message: str) -> None:
        self.chat_area.discard_active_assistant_card()
        self.chat_area.show_confirmation_banner(intent, risk, message)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._save_preferences()
        self.status_bar.stop_timers()
        self.shell_vm.dispose()
        self.adapters.dispose()
        if hasattr(self.controller, "shutdown"):
            self.controller.shutdown()
        elif self.controller.state in (AppState.PROCESSING, AppState.STREAMING):
            self.controller.request_stop()
        event.accept()
