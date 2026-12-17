"""GUI session management tests for Phase 1.5-D ChatStore integration."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.core.chat_store import ChatStore
from app.gui.adapters import AdapterMode
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow
from app.gui.widgets.chat_area import MessageCard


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
    backend.executor._registry = {}
    backend.warm_up.return_value = {"connected": False, "model_installed": False}
    backend.is_cancellation_requested.return_value = False
    backend.last_quiz_session = None
    backend.last_lifecycle_record = None
    return backend


def test_gui_controller_session_persistence_and_restart_restore(tmp_path: Path) -> None:
    _ensure_qapp()
    db_path = tmp_path / "chats.db"

    # Session 1 & Session 2 created in first run
    store1 = ChatStore(db_path=db_path)
    s1 = store1.create_session("First Chat")
    store1.append_message(s1.id, "user", "Hello Sentinel")
    store1.append_message(s1.id, "assistant", "Hello! How can I help?")

    s2 = store1.create_session("Second Chat")
    store1.append_message(s2.id, "user", "Check workspace")
    store1.append_message(s2.id, "assistant", "Workspace ready.")

    # Simulate restart with fresh GuiController & ChatStore pointing to same SQLite DB
    store2 = ChatStore(db_path=db_path)
    gui = GuiController(controller=_make_mock_backend(), chat_store=store2)
    assert gui.active_session_id == s2.id
    restored = gui.get_session_messages()
    assert [m.content for m in restored] == ["Check workspace", "Workspace ready."]

    # Switch back to Session 1
    switched = gui.switch_session(s1.id)
    assert gui.active_session_id == s1.id
    assert [m.content for m in switched] == ["Hello Sentinel", "Hello! How can I help?"]

    # Rename & Delete
    assert gui.rename_session(s1.id, "Renamed Chat") is True
    assert store2.get_session(s1.id).title == "Renamed Chat"
    assert gui.delete_session(s1.id) is True
    assert gui.active_session_id == s2.id


def test_shell_window_recent_chats_new_switch_and_restore(tmp_path: Path) -> None:
    _ensure_qapp()
    db_path = tmp_path / "chats.db"
    store = ChatStore(db_path=db_path)
    s1 = store.create_session("Alpha Session")
    store.append_message(s1.id, "user", "First prompt")
    store.append_message(s1.id, "assistant", "First reply")

    gui = GuiController(controller=_make_mock_backend(), chat_store=store)
    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    win = ShellMainWindow(
        controller=gui,
        adapter_mode=AdapterMode.MOCK,
        warm_up_on_start=False,
        settings=settings,
    )

    # Restored session rendered in ChatArea and listed in Sidebar Recent Chats
    cards = win.chat_area.findChildren(MessageCard)
    assert len(cards) == 2
    assert len(win.sidebar._session_buttons) == 1
    assert win.sidebar._session_buttons[0].text() == "Alpha Session"

    # Clicking + New Chat creates a fresh session and clears ChatArea
    win.sidebar.new_chat_btn.click()
    QApplication.processEvents()
    assert len(win.sidebar._session_buttons) == 2
    assert win.chat_area.findChildren(MessageCard) == []
    assert win.chat_area._welcome_widget.isHidden() is False

    # Switching back to Alpha Session restores its messages
    win.sidebar.session_selected.emit(s1.id)
    QApplication.processEvents()
    assert len(win.chat_area.findChildren(MessageCard)) == 2
    win.close()


def test_gui_controller_persists_once_handles_failure_cancellation_and_isolation(tmp_path: Path) -> None:
    _ensure_qapp()
    db_path = tmp_path / "chats.db"
    store = ChatStore(db_path=db_path)

    backend = _make_mock_backend()
    # Use a real ContextManager-like list tracker so we can verify isolation
    entries: list[tuple[str, str]] = []
    backend.context_manager.clear.side_effect = lambda: entries.clear()
    backend.context_manager.add_user_message.side_effect = lambda c: entries.append(("user", c))
    backend.context_manager.add_assistant_message.side_effect = lambda c: entries.append(("assistant", c))

    gui = GuiController(controller=backend, chat_store=store)
    s1 = gui.create_new_session("Session One")

    # Simulate single submit + completion -> persisted exactly once
    assert gui.submit_message("hello one") is True
    gui._on_worker_completed("reply one", MagicMock(request_id="REQ-1"))
    if gui._worker is not None:
        gui._worker.wait(2000)

    msgs1 = store.get_messages(s1.id)
    assert [(m.role, m.content) for m in msgs1] == [("user", "hello one"), ("assistant", "reply one")]

    # Simulate failed generation -> no phantom assistant reply persisted
    assert gui.submit_message("failing prompt") is True
    gui._handle_error("Backend failure", "REQ-ERR")
    if gui._worker is not None:
        gui._worker.wait(2000)
    msgs1_after_err = store.get_messages(s1.id)
    assert len(msgs1_after_err) == 3  # 2 previous + user prompt, no error persisted as assistant

    # Simulate cancelled/interrupted generation -> cancelled marker not persisted as assistant reply
    backend.is_cancellation_requested.return_value = True
    assert gui.submit_message("cancelled prompt") is True
    gui._on_worker_completed("[Generation stopped by user]", None)
    if gui._worker is not None:
        gui._worker.wait(2000)
    msgs1_after_cancel = store.get_messages(s1.id)
    assert all("stopped by user" not in m.content for m in msgs1_after_cancel)

    # Create Session Two -> isolated from Session One
    backend.is_cancellation_requested.return_value = False
    s2 = gui.create_new_session("Session Two")
    assert entries == []
    assert store.get_messages(s2.id) == []

    # Switching back to Session One hydrates ONLY Session One messages
    gui.switch_session(s1.id)
    assert all("Session Two" not in c for _, c in entries)
    assert ("user", "hello one") in entries
    assert ("assistant", "reply one") in entries
