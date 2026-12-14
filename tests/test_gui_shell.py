"""Unit tests for Milestone I3 Four-Layer Application Shell."""

from __future__ import annotations

from unittest.mock import MagicMock

from PySide6.QtCore import QSettings

from app.core.chat_store import ChatStore
from app.gui.adapters import AdapterMode
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell import ShellMainWindow, ShellSidebar
from app.gui.state import ViewMode


def _make_mock_controller(tmp_path=None) -> GuiController:
    backend = MagicMock()
    backend.warm_up.return_value = {"connected": True}
    backend.context_manager = MagicMock()
    backend.context_manager.pending_confirmation = None
    backend.context_manager.artifact_store.list_all.return_value = []
    backend.history.list_records.return_value = []
    backend.executor = MagicMock()
    backend.executor._registry = {}
    store = ChatStore(db_path=(tmp_path / "chats.db")) if tmp_path is not None else None
    return GuiController(controller=backend, chat_store=store)


def _make_settings(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "test_settings.ini"), QSettings.IniFormat)


def test_shell_seven_sections_and_settings_navigation(qapp, tmp_path) -> None:
    ctrl = _make_mock_controller()
    window = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=_make_settings(tmp_path),
    )
    try:
        assert window.top_bar.demo_badge.isVisibleTo(window.top_bar) is True
        assert window.view_stack.count() == 8

        for mode in (
            ViewMode.HOME,
            ViewMode.WORKSPACE,
            ViewMode.CHAT,
            ViewMode.CAPABILITIES,
            ViewMode.AUTOMATIONS,
            ViewMode.ACTIVITY,
            ViewMode.ARTIFACTS,
            ViewMode.SETTINGS,
        ):
            window.switch_view(mode)
            assert window.shell_vm.active_view == mode

        # Top bar settings button navigates to Settings
        window.switch_view(ViewMode.CHAT)
        window.top_bar.settings_btn.click()
        assert window.shell_vm.active_view == ViewMode.SETTINGS
    finally:
        window.close()


def test_shell_inspector_toggle_and_persistence(qapp, tmp_path) -> None:
    settings = _make_settings(tmp_path)
    ctrl = _make_mock_controller()
    window = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=settings,
    )
    try:
        window.show()
        assert window.inspector.isVisible() is True
        window.toggle_inspector()
        assert window.inspector.isVisible() is False
        window.toggle_inspector()
        assert window.inspector.isVisible() is True

        # Context-sensitive inspector title updates per ViewMode
        window.switch_view(ViewMode.WORKSPACE)
        assert window.inspector.context_card.title_label is not None
        assert "File" in window.inspector.context_card.title_label.text()
    finally:
        window.close()


def test_shell_sidebar_collapse_and_clear_session_separate(qapp) -> None:
    sidebar = ShellSidebar()
    assert sidebar.is_collapsed is False
    sidebar.set_collapsed(True, animate=False)
    assert sidebar.is_collapsed is True
    assert sidebar.width() == 56
    assert sidebar.chat_btn.text() == ""
    sidebar.set_collapsed(False, animate=False)
    assert sidebar.width() == 208
    assert sidebar.chat_btn.text() == "Chat"


def test_shell_ctrl_k_focuses_search_without_clearing_session(qapp, tmp_path) -> None:
    ctrl = _make_mock_controller()
    ctrl.clear_session = MagicMock()
    window = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=_make_settings(tmp_path),
    )
    try:
        window.show()
        window.top_bar.focus_search()
        ctrl.clear_session.assert_not_called()

        # Resize across breakpoints cleanly
        window.resize(1440, 900)
        window.resize(1024, 768)
        window.resize(800, 560)
    finally:
        window.close()


def test_chat_welcome_lifecycle_and_prompt_selection(qapp, tmp_path) -> None:
    ctrl = _make_mock_controller(tmp_path)
    ctrl.clear_session = MagicMock()
    window = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=_make_settings(tmp_path),
    )
    try:
        window.show()
        assert window.chat_area._welcome_widget.isVisible()

        window.chat_area.prompt_selected.emit("What capabilities do you have?")
        assert window.composer.input_edit.toPlainText() == "What capabilities do you have?"

        window.chat_area.add_user_message("Hello")
        assert not window.chat_area._welcome_widget.isVisible()

        window.chat_area.clear_chat()
        assert window.chat_area._welcome_widget.isVisible()
    finally:
        window.close()


def test_message_card_has_transparent_browser_and_compact_height(qapp) -> None:
    from app.gui.widgets.chat_area import MessageCard

    user_card = MessageCard(is_user=True, content="List files in my workspace")
    assistant_card = MessageCard(is_user=False, content="Found 3 files in workspace.")
    user_card.resize(640, 200)
    assistant_card.resize(640, 200)
    user_card.show()
    assistant_card.show()
    qapp.processEvents()

    try:
        for card in (user_card, assistant_card):
            assert not card.browser.viewport().autoFillBackground()
            assert card.browser.height() < 120
            assert card.sizeHint().height() < 160
    finally:
        user_card.close()
        assistant_card.close()
