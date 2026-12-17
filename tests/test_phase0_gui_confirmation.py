"""Phase 0 Tasks 3 & 4 tests: GUI confirmation bubble & banner lifecycle."""

from __future__ import annotations

from unittest.mock import MagicMock

from PySide6.QtWidgets import QLabel

from app.gui.controllers.gui_controller import GuiController
from app.gui.state import AppState
from app.gui.views.main_window import MainWindow
from app.gui.widgets.chat_area import MessageCard
from app.gui.widgets.confirmation_dialog import ConfirmationBanner
from app.models.plan import Plan
from app.policy.confirmation import format_confirmation_message


def _make_window(monkeypatch) -> tuple[MainWindow, MagicMock]:
    mock_ctrl = MagicMock(spec=GuiController)
    mock_ctrl.state = AppState.IDLE
    mock_ctrl.warm_up.return_value = {"ollama_connected": False}
    mock_ctrl.get_sandbox_roots.return_value = []
    mock_ctrl.submit_message.return_value = True
    mock_ctrl.approve_confirmation.return_value = True
    win = MainWindow(controller=mock_ctrl)
    return win, mock_ctrl


def test_confirmation_removes_empty_bubble(qapp, monkeypatch) -> None:
    win, _ = _make_window(monkeypatch)
    win._handle_user_message("copy hello to clipboard")
    win._on_confirmation_requested("write_clipboard", "MEDIUM", "Confirmation required.")

    assistant_cards = [
        c for c in win.chat_area.findChildren(MessageCard) if not c.is_user
    ]
    assert assistant_cards == []
    assert win.chat_area._active_assistant_card is None
    banners = win.chat_area.findChildren(ConfirmationBanner)
    assert len(banners) == 1
    win.close()


def test_rejected_submit_leaks_no_bubble(qapp, monkeypatch) -> None:
    win, mock_ctrl = _make_window(monkeypatch)
    before = len(win.chat_area.findChildren(MessageCard))
    mock_ctrl.submit_message.return_value = False

    win._handle_user_message("hello")

    after = len(win.chat_area.findChildren(MessageCard))
    assert after == before
    assert win.chat_area._active_assistant_card is None
    win.close()


def test_approve_starts_new_bubble_below_banner(qapp, monkeypatch) -> None:
    win, mock_ctrl = _make_window(monkeypatch)
    win._handle_user_message("copy hello to clipboard")
    win._on_confirmation_requested("write_clipboard", "MEDIUM", "Confirmation required.")

    banners = win.chat_area.findChildren(ConfirmationBanner)
    assert len(banners) == 1
    banners[0].approve_btn.click()
    assert mock_ctrl.approve_confirmation.called

    # Resolved amber banner is folded (not left in chat stream) and approval note is tracked
    assert win.chat_area._active_confirmation_banner is None
    assert win.chat_area._pending_approval_note == "Approved: write_clipboard"
    active_card = win.chat_area._active_assistant_card
    assert active_card is not None
    win.close()


def test_banner_renders_target_and_consequence(qapp) -> None:
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hello"})
    msg = format_confirmation_message(plan, "MEDIUM")
    banner = ConfirmationBanner("write_clipboard", "MEDIUM", msg)

    labels_text = "\n".join(lbl.text() for lbl in banner.findChildren(QLabel))
    assert "Target: System Clipboard" in labels_text
    assert "Consequence:" in labels_text
    assert "Continue? [yes/no]" not in labels_text
