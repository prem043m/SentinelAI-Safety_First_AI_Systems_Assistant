"""GUI tests for low-noise Chat execution UI, Details toggle, Auto/Always/Never, and banner folding."""

from __future__ import annotations

import os
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QLabel

from app.core.history import ExecutionRecord
from app.core.lifecycle import ExecutionLifecycleRecord, FailureCategory, LifecycleState
from app.gui.widgets.chat_area import ChatArea, MessageCard
from app.gui.widgets.confirmation_dialog import ConfirmationBanner
from app.gui.widgets.execution_card import ExecutionLifecycleCard
from app.gui.widgets.settings_view import SettingsView
from app.gui.widgets.trace_widget import TraceWidget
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


def test_one_request_one_message_block_and_collapsed_success(qapp) -> None:
    _ensure_qapp()
    chat = ChatArea()
    chat.set_details_mode("Auto")

    chat.add_user_message("read my clipboard")
    chat.start_streaming_assistant_message()

    rec = ExecutionRecord(
        request_id="REQ-UI-1",
        raw_message="read my clipboard",
        plan=Plan(intent="read_clipboard", tool="clipboard", parameters={}),
        policy_decision=PolicyDecision(allowed=True, risk=RiskLevel.LOW, confirmation_required=False),
        tool_result=ExecutionResult(success=True, message="hello"),
        timings={"planning": 1.2, "tool_execution": 14.5, "total": 15.7},
    )
    chat.finish_assistant_message("hello", rec)

    lc = ExecutionLifecycleRecord.create_default("REQ-UI-1", "read my clipboard")
    lc.intent = "read_clipboard"
    lc.tool = "clipboard"
    lc.risk_level = "LOW"
    lc.set_step_state("planning", "completed", result_summary="Intent: read_clipboard")
    lc.set_step_state("execution", "completed", result_summary="Copied 5 chars")
    lc.transition(LifecycleState.VALIDATING)
    lc.transition(LifecycleState.AUTHORIZED)
    lc.transition(LifecycleState.EXECUTING)
    lc.transition(LifecycleState.OBSERVING)
    lc.transition(LifecycleState.SUCCEEDED)
    chat.show_lifecycle_card(lc)

    # Exactly one assistant MessageCard and zero standalone ExecutionLifecycleCards
    assistant_cards = [c for c in chat.findChildren(MessageCard) if not c.is_user]
    assert len(assistant_cards) == 1
    assert chat.findChildren(ExecutionLifecycleCard) == []

    traces = assistant_cards[0].findChildren(TraceWidget)
    assert len(traces) == 1
    tw = traces[0]
    assert "15.7 ms" in tw.status_badge.text()
    assert tw.details_btn.text() == "Details ▸"
    assert tw.details_box.isHidden()
    assert tw.risk_badge.isHidden()


def test_auto_expand_rules_and_collapse_on_finish(qapp) -> None:
    _ensure_qapp()
    tw = TraceWidget(details_mode="Auto")

    # Multi-step active task auto-expands
    lc = ExecutionLifecycleRecord.create_default("REQ-MULTI", "multi step")
    lc.intent = "multi_step"
    lc.set_step_state("planning", "completed", result_summary="2 steps planned")
    lc.set_step_state("execution", "active", result_summary="Running step 1")
    lc.transition(LifecycleState.VALIDATING)
    lc.transition(LifecycleState.AUTHORIZED)
    lc.transition(LifecycleState.EXECUTING)
    tw.attach_lifecycle(lc)
    assert not tw.details_box.isHidden()
    assert tw.details_btn.text() == "Details ▾"

    # Collapses back to one line when finished
    lc.transition(LifecycleState.OBSERVING)
    lc.transition(LifecycleState.SUCCEEDED)
    tw.attach_lifecycle(lc)
    assert tw.details_box.isHidden()
    assert tw.details_btn.text() == "Details ▸"

    # Approval pending auto-expands
    lc_wait = ExecutionLifecycleRecord.create_default("REQ-WAIT", "copy")
    lc_wait.intent = "write_clipboard"
    lc_wait.risk_level = "MEDIUM"
    lc_wait.transition(LifecycleState.VALIDATING)
    lc_wait.transition(LifecycleState.AWAITING_APPROVAL)
    tw.attach_lifecycle(lc_wait)
    assert not tw.details_box.isHidden()
    assert not tw.risk_badge.isHidden()
    assert "MEDIUM" in tw.risk_badge.text()

    # Failure auto-expands
    lc_fail = ExecutionLifecycleRecord.create_default("REQ-FAIL", "list")
    lc_fail.intent = "list_directory"
    lc_fail.failure_category = FailureCategory.TIMEOUT
    lc_fail.failure_explanation = "Timed out"
    lc_fail.transition(LifecycleState.FAILED)
    tw.attach_lifecycle(lc_fail)
    assert not tw.details_box.isHidden()


def test_always_and_never_details_modes(qapp) -> None:
    _ensure_qapp()
    lc_ok = ExecutionLifecycleRecord.create_default("REQ-OK", "hi")
    lc_ok.transition(LifecycleState.VALIDATING)
    lc_ok.transition(LifecycleState.AUTHORIZED)
    lc_ok.transition(LifecycleState.EXECUTING)
    lc_ok.transition(LifecycleState.OBSERVING)
    lc_ok.transition(LifecycleState.SUCCEEDED)
    tw = TraceWidget(lifecycle=lc_ok, details_mode="Always")
    assert not tw.details_box.isHidden()

    lc_fail = ExecutionLifecycleRecord.create_default("REQ-BAD", "boom")
    lc_fail.failure_category = FailureCategory.TIMEOUT
    lc_fail.transition(LifecycleState.FAILED)
    tw.attach_lifecycle(lc_fail)
    tw.set_details_mode("Never")
    assert tw.details_box.isHidden()


def test_resolved_approval_banner_folds_into_request_block(qapp) -> None:
    _ensure_qapp()
    chat = ChatArea()
    chat.add_user_message("copy hello to clipboard")
    chat.show_confirmation_banner("write_clipboard", "MEDIUM", "Confirm?")
    assert len(chat.findChildren(ConfirmationBanner)) == 1

    # Simulate user clicking Approve
    banner = chat.findChildren(ConfirmationBanner)[0]
    banner.approve_btn.click()
    QApplication.processEvents()

    # Amber banner is removed, not left in the stream
    assert chat._active_confirmation_banner is None
    assert chat._pending_approval_note == "Approved: write_clipboard"

    chat.start_streaming_assistant_message()
    chat.finish_assistant_message("Copied 5 characters.")
    assistant_cards = [c for c in chat.findChildren(MessageCard) if not c.is_user]
    assert len(assistant_cards) == 1
    tw = assistant_cards[0].findChildren(TraceWidget)[0]
    assert "Approved: write_clipboard" in tw.approval_chip.text()


def test_no_zero_ms_or_template_descriptions_in_details(qapp) -> None:
    _ensure_qapp()
    lc = ExecutionLifecycleRecord.create_default("REQ-REAL", "list files")
    lc.intent = "list_directory"
    lc.set_step_state("planning", "completed", result_summary="Intent: list_directory")
    # Set zero-delta timestamps (0 ms) -> must NOT render "0 ms"
    lc.steps[0].started_at = 100.0
    lc.steps[0].completed_at = 100.0
    # Unpopulated step with only template description -> must NOT render template description
    lc.steps[1].result_summary = ""
    lc.steps[1].error_message = ""
    lc.transition(LifecycleState.FAILED)

    tw = TraceWidget(lifecycle=lc, details_mode="Always")
    labels_text = "\n".join(lbl.text() for lbl in tw.details_box.findChildren(QLabel))
    assert "0 ms" not in labels_text
    assert "Verify capability and target parameters" not in labels_text
    assert "Intent: list_directory" in labels_text


def test_settings_view_details_mode_selector(qapp) -> None:
    _ensure_qapp()
    from PySide6.QtCore import QSettings

    qs = QSettings("SentinelAI", "Desktop")
    prev = qs.value("chat/execution_details_mode", "Auto")
    qs.setValue("chat/execution_details_mode", "Auto")
    try:
        sv = SettingsView(controller=MagicMock())
        items = [sv.details_mode_combo.itemText(i) for i in range(sv.details_mode_combo.count())]
        assert items == ["Auto", "Always", "Never"]

        received: list[str] = []
        sv.details_mode_changed.connect(received.append)
        sv.details_mode_combo.setCurrentText("Never")
        assert received == ["Never"]
    finally:
        qs.setValue("chat/execution_details_mode", prev)
