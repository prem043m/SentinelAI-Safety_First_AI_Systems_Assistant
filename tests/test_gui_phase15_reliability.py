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


def test_workflow_view_shows_all_steps_and_muted_disabled_stop(qapp) -> None:
    from app.gui.theme import COMMAND_CENTER_STYLESHEET
    from app.gui.widgets.workflow_view import WorkflowView
    from app.workflows.workflow_executor import WorkflowResult, WorkflowStepResult, WorkflowStepStatus

    view = WorkflowView()
    assert not view.stop_btn.isEnabled()

    # Disabled Stop button stylesheet must use muted neutral colors, not active red.
    disabled_block = COMMAND_CENTER_STYLESHEET.split("#StopButton:disabled", 1)[1].split("}", 1)[0]
    assert "#7f1d1d" not in disabled_block.lower()

    step1 = WorkflowStepResult(
        step_id="step-1",
        intent="read_file",
        tool="filesystem",
        status=WorkflowStepStatus.SUCCESS,
    )
    step2 = WorkflowStepResult(
        step_id="step-2",
        intent="write_clipboard",
        tool="clipboard",
        status=WorkflowStepStatus.WAITING_CONFIRMATION,
    )
    initial = WorkflowResult(plan_id="plan-abc", status="WAITING_CONFIRMATION", step_results=[step1, step2])
    view.update_workflow(initial, is_running=False)
    assert len(view._cards) == 2
    assert not view.stop_btn.isEnabled()

    # Resuming plan-abc with only step-2 result must still preserve step-1 in WorkflowView.
    resumed_step2 = WorkflowStepResult(
        step_id="step-2",
        intent="write_clipboard",
        tool="clipboard",
        status=WorkflowStepStatus.SUCCESS,
    )
    resumed = WorkflowResult(plan_id="plan-abc", status="SUCCESS", step_results=[resumed_step2])
    view.update_workflow(resumed, is_running=False)
    assert len(view._cards) == 2


def test_sidebar_uses_svg_icons_instead_of_text_glyphs(qapp) -> None:
    from app.gui.widgets.sidebar import Sidebar

    sidebar = Sidebar()
    glyphs = set("◉◈▣⌁⚙🗑◀▶")
    for btn, label in (
        (sidebar.chat_btn, "Chat"),
        (sidebar.workflows_btn, "Workflows"),
        (sidebar.artifacts_btn, "Artifacts"),
        (sidebar.activity_btn, "Activity"),
        (sidebar.settings_btn, "Settings"),
        (sidebar.clear_btn, "Clear Session"),
        (sidebar.collapse_btn, "Collapse"),
    ):
        assert not btn.icon().isNull()
        assert btn.text() == label
        assert not (set(btn.text()) & glyphs)


def test_top_bar_simplified_to_model_chip_and_status_dot(qapp) -> None:
    from app.gui.widgets.top_bar import TopBar

    top_bar = TopBar()
    top_bar.update_status({
        "ollama_connected": True,
        "model_name": "llama3.2:1b",
        "policy_version": "1.0",
        "tools_ready": 6,
        "workflow_status": "Idle",
    })

    assert top_bar.model_chip.isVisibleTo(top_bar)
    assert "llama3.2:1b" in top_bar.model_chip.text()
    assert top_bar.status_dot.isVisibleTo(top_bar)
    assert top_bar.refresh_btn.isVisibleTo(top_bar)
    assert not top_bar.refresh_btn.icon().isNull()

    # Engineering status pills are hidden from the primary bar.
    assert not top_bar.local_badge.isVisibleTo(top_bar)
    assert not top_bar.policy_status.isVisibleTo(top_bar)
    assert not top_bar.tools_status.isVisibleTo(top_bar)
    assert not top_bar.workflow_status.isVisibleTo(top_bar)



