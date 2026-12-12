"""Phase 1.5-A GUI reliability tests."""

from __future__ import annotations

import sys

import pytest
from PySide6.QtWidgets import QApplication

from app.gui.widgets.chat_area import ChatArea
from app.gui.widgets.confirmation_dialog import ConfirmationBanner


@pytest.fixture(scope="session")
def qapp():
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)


def test_confirmation_banner_escapes_ampersand_and_collapses_on_approval(qapp) -> None:
    banner = ConfirmationBanner(
        intent="write_clipboard",
        risk_level="medium",
        message="Write clipboard content",
    )
    assert banner.approve_btn.text() == "Approve && Continue"

    chat = ChatArea()
    chat.show_confirmation_banner("write_clipboard", "medium", "Write clipboard content")
    active = chat._active_confirmation_banner
    assert active is not None
    assert active.approve_btn.text() == "Approve && Continue"

    active.approve_btn.click()
    assert not active.approve_btn.isVisibleTo(active)
    assert not active.cancel_btn.isVisibleTo(active)
    assert active.resolved_label.isVisibleTo(active)
    assert "Approved" in active.resolved_label.text()
    assert "write_clipboard" in active.resolved_label.text()


def test_confirmation_banner_collapses_on_cancellation(qapp) -> None:
    chat = ChatArea()
    chat.show_confirmation_banner("write_clipboard", "medium", "Write clipboard content")
    active = chat._active_confirmation_banner
    assert active is not None

    active.cancel_btn.click()
    assert not active.approve_btn.isVisibleTo(active)
    assert not active.cancel_btn.isVisibleTo(active)
    assert active.resolved_label.isVisibleTo(active)
    assert "Cancelled" in active.resolved_label.text()


def test_message_card_sizes_from_document_at_real_viewport_width(qapp) -> None:
    chat = ChatArea()
    chat.resize(900, 600)
    chat.show()
    qapp.processEvents()

    text = (
        "SentinelAI read README.md safely and summarized the key capabilities "
        "without exceeding the approved folder boundaries."
    )
    chat.finish_assistant_message(text)
    qapp.processEvents()

    # Locate the newly inserted MessageCard
    cards = chat.findChildren(type(chat._active_assistant_card) if chat._active_assistant_card else object)
    from app.gui.widgets.chat_area import MessageCard

    cards = chat.findChildren(MessageCard)
    assert len(cards) == 1
    card = cards[0]

    assert card.browser.viewport().width() >= 400
    assert card.browser.document().textWidth() >= 400
    assert card.browser.height() < 120

