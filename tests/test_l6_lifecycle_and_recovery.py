"""Milestone L6 tests: Execution Lifecycle, Approval Binding, Recovery & GUI Integration."""

from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.archon.authority import ArchonAuthority
from app.tools.filesystem.sandbox import SandboxConfig
from app.audit.store import AuditStore
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionRecord
from app.core.lifecycle import (
    ExecutionLifecycleRecord,
    FailureCategory,
    InvalidTransitionError,
    LifecycleState,
    RECOVERABLE_LIFECYCLE_STATES,
    TERMINAL_LIFECYCLE_STATES,
    classify_failure,
    is_valid_lifecycle_transition,
)
from app.core.recovery import ExecutionCheckpointStore, RecoveryEngine
from app.models.plan import Plan
from app.policy.engine import PolicyEngine
from app.tools.executor import ToolExecutor
from app.tools.registry import create_default_registry


# ---------------------------------------------------------------------------
# 1. State machine & failure taxonomy
# ---------------------------------------------------------------------------


def test_lifecycle_valid_and_invalid_transitions() -> None:
    rec = ExecutionLifecycleRecord.create_default("REQ-L6-001", "list files")
    assert rec.state == LifecycleState.PLANNING

    rec.transition(LifecycleState.VALIDATING)
    rec.transition(LifecycleState.AWAITING_APPROVAL)
    rec.transition(LifecycleState.AUTHORIZED)
    rec.transition(LifecycleState.EXECUTING)
    rec.transition(LifecycleState.OBSERVING)
    rec.transition(LifecycleState.SUCCEEDED)
    assert rec.state in TERMINAL_LIFECYCLE_STATES

    with pytest.raises(InvalidTransitionError):
        rec.transition(LifecycleState.EXECUTING)

    assert not is_valid_lifecycle_transition(LifecycleState.CANCELLED, LifecycleState.EXECUTING)
    assert not is_valid_lifecycle_transition(LifecycleState.REJECTED, LifecycleState.AUTHORIZED)
    assert is_valid_lifecycle_transition(LifecycleState.PAUSED, LifecycleState.RECOVERING)
    assert is_valid_lifecycle_transition(LifecycleState.INTERRUPTED, LifecycleState.RECOVERING)


def test_failure_classification_covers_all_categories() -> None:
    assert classify_failure("Plan failed to parse") == FailureCategory.PLANNING_FAILURE
    assert classify_failure("Unsupported capability foo") == FailureCategory.INVALID_CAPABILITY
    assert classify_failure("Denied by PolicyEngine", outcome="DENIED") == FailureCategory.AUTHORIZATION_DENIED
    assert classify_failure("User rejected confirmation") == FailureCategory.APPROVAL_REJECTED
    assert classify_failure("Confirmation expired after TTL") == FailureCategory.APPROVAL_EXPIRED
    assert (
        classify_failure("Ollama down", error_category="provider_unavailable")
        == FailureCategory.PROVIDER_UNAVAILABLE
    )
    assert (
        classify_failure("Bad model", error_category="model_unavailable")
        == FailureCategory.MODEL_GENERATION_FAILURE
    )
    assert classify_failure("Path not under any allowed root") == FailureCategory.SANDBOX_VIOLATION
    assert classify_failure("Request timed out after 30s") == FailureCategory.TIMEOUT
    assert classify_failure("Network connection reset") == FailureCategory.NETWORK_INTERRUPTION
    assert classify_failure("Recovery aborted") == FailureCategory.RECOVERY_FAILURE
    assert classify_failure("Tool crashed", outcome="FAILED") == FailureCategory.TOOL_EXECUTION_FAILURE
    assert classify_failure("Something unexpected") == FailureCategory.UNKNOWN_INTERNAL_ERROR


# ---------------------------------------------------------------------------
# 2. Checkpoint store & RecoveryEngine safety invariants
# ---------------------------------------------------------------------------


def test_checkpoint_store_startup_interruption_and_safe_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "executions.db"
    store = ExecutionCheckpointStore(db_path)
    engine = RecoveryEngine(store)

    # Active in-flight idempotent execution when app restarted
    in_flight = ExecutionLifecycleRecord.create_default("REQ-INFLIGHT", "list files")
    in_flight.intent = "list_directory"
    in_flight.tool = "filesystem"
    in_flight.transition(LifecycleState.VALIDATING)
    in_flight.transition(LifecycleState.AUTHORIZED)
    in_flight.transition(LifecycleState.EXECUTING)
    store.save(in_flight)

    # Incomplete non-idempotent execution
    unsafe = ExecutionLifecycleRecord.create_default("REQ-UNSAFE", "write clipboard")
    unsafe.intent = "write_clipboard"
    unsafe.tool = "clipboard"
    unsafe.transition(LifecycleState.FAILED)
    store.save(unsafe)

    # Simulate startup: active in-flight becomes INTERRUPTED, never auto-replayed
    marked = store.mark_interrupted_on_startup()
    assert len(marked) == 1
    reloaded = store.get("REQ-INFLIGHT")
    assert reloaded is not None
    assert reloaded.state == LifecycleState.INTERRUPTED
    assert reloaded.state in RECOVERABLE_LIFECYCLE_STATES

    # Safe idempotent operation is eligible for user-triggered recovery
    ok_assessment = engine.assess_recovery(reloaded)
    assert ok_assessment.eligible is True

    # Non-idempotent operation is NEVER eligible for automatic/blind retry
    bad_assessment = engine.assess_recovery(unsafe)
    assert bad_assessment.eligible is False
    assert "not idempotent" in bad_assessment.reason.lower()


def test_recovery_engine_blocks_expired_approval_and_sandbox_violation(tmp_path: Path) -> None:
    store = ExecutionCheckpointStore(tmp_path / "executions.db")
    engine = RecoveryEngine(store)

    expired = ExecutionLifecycleRecord.create_default("REQ-EXP", "list files")
    expired.intent = "list_directory"
    expired.approval_expires_at = time.time() - 10.0
    expired.transition(LifecycleState.FAILED)
    res_exp = engine.assess_recovery(expired)
    assert res_exp.eligible is False
    assert "expired" in res_exp.reason.lower()

    sandbox_err = ExecutionLifecycleRecord.create_default("REQ-SBX", "list C:\\Windows")
    sandbox_err.intent = "list_directory"
    sandbox_err.failure_category = FailureCategory.SANDBOX_VIOLATION
    sandbox_err.transition(LifecycleState.FAILED)
    res_sbx = engine.assess_recovery(sandbox_err)
    assert res_sbx.eligible is False
    assert "security" in res_sbx.reason.lower() or "sandbox" in res_sbx.reason.lower()


# ---------------------------------------------------------------------------
# 3. AssistantController integration
# ---------------------------------------------------------------------------


def _build_controller(tmp_path: Path, approved_root: Path) -> AssistantController:
    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    sandbox.add_root(approved_root)
    authority = ArchonAuthority(sandbox=sandbox)
    mock_llm = MagicMock()
    mock_llm.generate.return_value = "Mocked response"

    registry = create_default_registry(
        llm=mock_llm,
        authority=authority,
    )
    policy = PolicyEngine()
    executor = ToolExecutor(registry=registry)
    audit_store = AuditStore(db_path=tmp_path / "audit.db")
    checkpoint_store = ExecutionCheckpointStore(db_path=tmp_path / "executions.db")

    return AssistantController(
        policy=policy,
        executor=executor,
        authority=authority,
        audit=audit_store,
        checkpoint_store=checkpoint_store,
    )


def test_controller_records_lifecycle_for_success_and_rejection(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("hello", encoding="utf-8")

    ctrl = _build_controller(tmp_path, workspace)

    # 1. Safe list_directory succeeds and persists lifecycle record
    out = ctrl.process_message(f"list files in {workspace}")
    assert "notes.txt" in out
    rec = ctrl.last_lifecycle_record
    assert rec is not None
    assert rec.state == LifecycleState.SUCCEEDED
    assert rec.intent == "list_directory"
    assert ctrl.get_lifecycle_record(rec.execution_id) is not None

    # 2. write_clipboard requires confirmation -> reject transitions to REJECTED
    prompt = ctrl.process_message("write hello to clipboard")
    assert "confirm" in prompt.lower() or "confirmation" in prompt.lower()
    awaiting = ctrl.last_lifecycle_record
    assert awaiting is not None
    assert awaiting.state == LifecycleState.AWAITING_APPROVAL

    rejected_msg = ctrl.resolve_confirmation(awaiting.approval_nonce or "", approve=False)
    assert "cancel" in rejected_msg.lower() or "denied" in rejected_msg.lower()
    rejected = ctrl.last_lifecycle_record
    assert rejected is not None
    assert rejected.state == LifecycleState.CANCELLED
    assert rejected.is_safe_to_retry is False

    # Retrying a cancelled non-idempotent execution must be refused
    retry_res = ctrl.retry_execution(rejected.execution_id)
    assert "recovery blocked" in retry_res.lower() or "cannot" in retry_res.lower()


# ---------------------------------------------------------------------------
# 4. GUI component integration (LifecycleCard, ActivityView, WorkspaceView)
# ---------------------------------------------------------------------------


def _ensure_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_gui_lifecycle_card_activity_filter_and_workspace_context(tmp_path: Path) -> None:
    _ensure_qapp()
    from app.gui.widgets.execution_card import ExecutionLifecycleCard
    from app.gui.widgets.activity_view import ActivityView
    from app.gui.widgets.confirmation_dialog import ConfirmationBanner
    from app.gui.screens.workspace_view import WorkspaceView
    from app.gui.adapters.ports import ApprovedRootPresentationDTO, FileNodePresentationDTO

    # ExecutionLifecycleCard: failed idempotent op shows Safe Retry & timeline toggle
    rec = ExecutionLifecycleRecord.create_default("REQ-GUI-1", "list files")
    rec.intent = "list_directory"
    rec.risk_level = "LOW"
    rec.transition(LifecycleState.FAILED)
    rec.failure_category = FailureCategory.TIMEOUT
    rec.failure_explanation = "Timed out listing directory"

    card = ExecutionLifecycleCard(rec)
    assert card.state_badge.text() == "FAILED"
    assert card.retry_btn is not None
    assert card.retry_btn.isVisible() is False or card.retry_btn.isEnabled()

    emitted: list[str] = []
    card.retry_requested.connect(emitted.append)
    card.retry_btn.click()
    assert emitted == ["REQ-GUI-1"]

    card._toggle_timeline()
    assert card.timeline_box.isHidden() is False

    # ActivityView search & outcome filtering
    act_view = ActivityView()
    records = [
        ExecutionRecord(
            request_id="REQ-1",
            raw_message="list files",
            plan=Plan(intent="list_directory", tool="filesystem"),
            outcome="SUCCESS",
        ),
        ExecutionRecord(
            request_id="REQ-2",
            raw_message="write file",
            plan=Plan(intent="write_file", tool="filesystem"),
            outcome="DENIED",
            success=False,
        ),
    ]
    act_view.load_activity(records)
    assert len(act_view._cards) == 2

    act_view.outcome_combo.setCurrentText("Denied")
    assert len(act_view._cards) == 1

    act_view.outcome_combo.setCurrentText("All")
    act_view.search_input.line_edit.setText("list_dir")
    assert len(act_view._cards) == 1

    # WorkspaceView active execution context banner
    mock_ws = MagicMock()
    mock_ws.get_approved_roots.return_value = [
        ApprovedRootPresentationDTO(path=str(tmp_path), readable=True)
    ]
    mock_ws.list_directory.return_value = [
        FileNodePresentationDTO(name="a.txt", path=str(tmp_path / "a.txt"), is_dir=False, size_bytes=5)
    ]
    ws_view = WorkspaceView(mock_ws)
    ws_view.update_execution_context(rec)
    assert ws_view.active_exec_badge.text() == "FAILED"
    assert "REQ-GUI-1" in ws_view.active_exec_lbl.text()

    # ConfirmationBanner mentions expiration & binding
    banner = ConfirmationBanner("write_clipboard", "MEDIUM", "Write 5 chars to clipboard")
    assert "300s" in banner._reason_lbl.text()
