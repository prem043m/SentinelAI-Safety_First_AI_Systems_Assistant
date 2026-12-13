"""Unit tests for Milestone I1 ViewModels, state transitions, and Qt threading."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.archon.authority import ArchonAuthority
from app.gui.adapters import (
    AdapterMode,
    ApprovalPresentationDTO,
    ExecutionEventDTO,
    OutcomeCategory,
    ReadinessState,
    UIErrorDTO,
    create_adapter_bundle,
)
from app.gui.adapters.live import LiveWorkspaceAdapter
from app.gui.state import ExecutionState, ViewMode, is_valid_execution_transition
from app.gui.viewmodels import (
    AutomationsViewModel,
    CapabilitiesViewModel,
    ChatViewModel,
    ShellViewModel,
    WorkspaceViewModel,
)
from app.tools.filesystem.sandbox import SandboxConfig


def test_execution_state_transition_rules() -> None:
    assert is_valid_execution_transition(ExecutionState.IDLE, ExecutionState.SUBMITTING) is True
    assert is_valid_execution_transition(ExecutionState.SUBMITTING, ExecutionState.STREAMING) is True
    assert is_valid_execution_transition(ExecutionState.COMPLETED, ExecutionState.STREAMING) is False
    assert is_valid_execution_transition(ExecutionState.CANCELLED, ExecutionState.DOING) is False


def test_shell_viewmodel_state_and_demo_mode(qapp) -> None:
    bundle = create_adapter_bundle(AdapterMode.MOCK)
    vm = ShellViewModel(bundle)
    try:
        assert vm.is_demo_mode is True
        assert vm.active_view == ViewMode.CHAT
        vm.set_active_view(ViewMode.CAPABILITIES)
        assert vm.active_view == ViewMode.CAPABILITIES
        assert vm.toggle_inspector() is False
        vm.set_inspector_width(9999)
        assert vm.inspector_width == 520
    finally:
        vm.dispose()
        bundle.dispose()


def test_chat_viewmodel_lifecycle_stale_rejection_and_cleanup(qapp) -> None:
    bundle = create_adapter_bundle(AdapterMode.MOCK)
    vm = ChatViewModel(
        bundle.execution,
        bundle.approval,
        is_demo_mode=bundle.is_demo_mode,
    )
    tokens: list[str] = []
    completed: list[object] = []
    vm.token_received.connect(tokens.append)
    vm.execution_completed.connect(completed.append)

    try:
        sub = vm.submit_prompt("Hello")
        assert sub.accepted is True
        assert vm.execution_state == ExecutionState.SUBMITTING

        # Duplicate submit while active is rejected
        dup = vm.submit_prompt("Second")
        assert dup.accepted is False

        # Stream token
        vm._on_execution_event(
            ExecutionEventDTO(
                execution_id=sub.execution_id,
                event_type="token",
                sequence=1,
                token="Hi ",
            )
        )
        assert vm.execution_state == ExecutionState.STREAMING
        assert tokens == ["Hi "]

        # Stale/duplicate sequence is ignored
        vm._on_execution_event(
            ExecutionEventDTO(
                execution_id=sub.execution_id,
                event_type="token",
                sequence=1,
                token="DUPLICATE",
            )
        )
        assert tokens == ["Hi "]

        # Complete execution
        bundle.execution.emit_demo_completion(sub.execution_id, "Hi there!")  # type: ignore[attr-defined]
        assert vm.execution_state == ExecutionState.COMPLETED
        assert len(completed) == 1

        # Events after terminal state are ignored
        vm._on_execution_event(
            ExecutionEventDTO(
                execution_id=sub.execution_id,
                event_type="token",
                sequence=999,
                token="AFTER_TERMINAL",
            )
        )
        assert tokens == ["Hi "]
    finally:
        vm.dispose()
        bundle.dispose()


def test_chat_viewmodel_approval_and_cancellation(qapp) -> None:
    bundle = create_adapter_bundle(AdapterMode.MOCK)
    vm = ChatViewModel(bundle.execution, bundle.approval, is_demo_mode=True)
    try:
        sub = vm.submit_prompt("/copy hello")
        assert sub.accepted is True

        approval = ApprovalPresentationDTO(
            approval_reference="nonce-123",
            target_description="clipboard",
            operation_description="Copy to Clipboard",
            reason="Requires confirmation",
            scope_description="Single-step",
            consequences="Writes text to clipboard",
        )
        vm._on_execution_event(
            ExecutionEventDTO(
                execution_id=sub.execution_id,
                event_type="approval",
                sequence=1,
                approval=approval,
            )
        )
        assert vm.execution_state == ExecutionState.AWAITING_APPROVAL
        ack = vm.submit_approval("approve")
        assert ack.accepted is True

        cancel_res = vm.request_cancel()
        assert cancel_res.requested is True
        assert vm.execution_state == ExecutionState.CANCELLED
    finally:
        vm.dispose()
        bundle.dispose()


def test_capabilities_viewmodel_filtering(qapp) -> None:
    bundle = create_adapter_bundle(AdapterMode.MOCK)
    vm = CapabilitiesViewModel(bundle.capabilities)
    try:
        all_caps = vm.refresh()
        assert len(all_caps) >= 3
        avail = vm.set_filters(readiness=ReadinessState.AVAILABLE)
        assert all(c.readiness == ReadinessState.AVAILABLE for c in avail)
        searched = vm.set_filters(search_query="clipboard")
        assert len(searched) == 1
        assert searched[0].capability_id == "clipboard.write_clipboard"
    finally:
        vm.dispose()
        bundle.dispose()


def test_workspace_viewmodel_async_worker_and_error(qapp, tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (allowed / "doc.txt").write_text("ok", encoding="utf-8")

    sandbox = SandboxConfig(persistence_path=tmp_path / "sb.json")
    sandbox.add_root(allowed, readable=True, writable=False, deletable=False)
    adapter = LiveWorkspaceAdapter(ArchonAuthority(sandbox))
    vm = WorkspaceViewModel(adapter)

    loaded: list[list] = []
    errors: list[UIErrorDTO] = []
    vm.directory_loaded.connect(loaded.append)
    vm.error_occurred.connect(errors.append)

    try:
        vm.load_directory_async(str(allowed))
        for _ in range(50):
            QCoreApplication.processEvents()
            if loaded:
                break
            import time
            time.sleep(0.01)

        assert len(loaded) == 1
        assert [n.name for n in loaded[0]] == ["doc.txt"]

        vm.load_directory_async(str(tmp_path / "unapproved"))
        for _ in range(50):
            QCoreApplication.processEvents()
            if errors:
                break
            import time
            time.sleep(0.01)

        assert len(errors) == 1
        assert errors[0].code == "WORKSPACE_ACCESS_ERROR"
    finally:
        vm.dispose()


def test_automations_viewmodel_unavailable_honest(qapp) -> None:
    from app.gui.adapters.unavailable import UnavailableAutomationAdapter

    vm = AutomationsViewModel(UnavailableAutomationAdapter())
    try:
        assert vm.is_unavailable is True
        assert vm.unavailable_reason is not None
        assert vm.refresh() == []
    finally:
        vm.dispose()


def test_base_viewmodel_dispose_handles_lingering_worker_safely(qapp, monkeypatch) -> None:
    import time
    from app.gui.viewmodels.base import _LINGERING_WORKERS, BaseViewModel

    vm = BaseViewModel()
    callbacks: list[object] = []

    def _slow() -> str:
        time.sleep(0.05)
        return "done"

    worker = vm._run_worker(_slow, on_success=callbacks.append)
    # Force wait() to simulate >2s timeout
    orig_wait = worker.wait
    monkeypatch.setattr(worker, "wait", lambda _ms=0: False)
    vm.dispose()
    assert worker in _LINGERING_WORKERS
    # Now actually wait for the background thread to exit and process finished cleanup
    orig_wait(2000)
    for _ in range(30):
        QCoreApplication.processEvents()
        if worker not in _LINGERING_WORKERS:
            break
        time.sleep(0.01)
    assert worker not in _LINGERING_WORKERS
    assert callbacks == []
