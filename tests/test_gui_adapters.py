"""Unit and integration tests for Milestone I1 presentation adapters."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from app.archon.authority import ArchonAuthority
from app.context.manager import PendingConfirmation
from app.gui.adapters import (
    AdapterMode,
    ApprovalStatus,
    CapabilityPresentationDTO,
    ReadinessState,
    create_adapter_bundle,
)
from app.gui.adapters.live import (
    LiveApprovalAdapter,
    LiveCapabilityAdapter,
    LiveExecutionAdapter,
    LiveWorkspaceAdapter,
)
from app.gui.controllers.gui_controller import GuiController
from app.gui.state import ExecutionState
from app.models.plan import Plan
from app.tools.filesystem.sandbox import SandboxConfig


def test_presentation_dtos_are_immutable() -> None:
    dto = CapabilityPresentationDTO(
        capability_id="chat.chat",
        display_name="Chat",
        description="General chat",
        icon_name="chat",
        category="Chat",
        readiness=ReadinessState.AVAILABLE,
    )
    with pytest.raises(FrozenInstanceError):
        dto.display_name = "Mutated"  # type: ignore[misc]


def test_adapter_bundle_explicit_modes_and_demo_flag(qapp, tmp_path: Path) -> None:
    mock_bundle = create_adapter_bundle(AdapterMode.MOCK)
    assert mock_bundle.mode == AdapterMode.MOCK
    assert mock_bundle.is_demo_mode is True
    assert mock_bundle.capabilities.mode == AdapterMode.MOCK

    mock_ctrl = MagicMock(spec=GuiController)
    mock_ctrl.controller = MagicMock()
    mock_ctrl.controller.authority = ArchonAuthority(SandboxConfig(persistence_path=tmp_path / "sb.json"))
    live_bundle = create_adapter_bundle(AdapterMode.LIVE, gui_controller=mock_ctrl)
    try:
        assert live_bundle.mode == AdapterMode.LIVE
        assert live_bundle.is_demo_mode is False
        assert live_bundle.capabilities.mode == AdapterMode.LIVE
        assert live_bundle.automations.mode == AdapterMode.UNAVAILABLE
        assert live_bundle.automations.list_recipes() == []
        assert live_bundle.automations.unavailable_reason() is not None
    finally:
        live_bundle.dispose()


def test_invalid_bundle_mode_raises() -> None:
    with pytest.raises(ValueError):
        create_adapter_bundle(AdapterMode.UNAVAILABLE)


def test_mock_adapters_deterministic_and_isolated() -> None:
    bundle = create_adapter_bundle(AdapterMode.MOCK)
    caps = bundle.capabilities.list_capabilities()
    assert len(caps) >= 2
    assert bundle.capabilities.get_capability("unknown.cap") is None

    sub = bundle.execution.submit("hello")
    assert sub.accepted is True
    assert sub.execution_id is not None

    received = []
    handle = bundle.execution.subscribe(sub.execution_id, received.append)
    bundle.execution.emit_demo_completion(sub.execution_id, "demo reply")  # type: ignore[attr-defined]
    assert len(received) == 1
    assert received[0].state == ExecutionState.COMPLETED
    handle.unsubscribe()

    roots = bundle.workspace.get_approved_roots()
    assert len(roots) == 1
    assert "DemoWorkspace" in roots[0].path


def test_live_capability_adapter_reads_manifest_registry() -> None:
    adapter = LiveCapabilityAdapter()
    caps = adapter.list_capabilities()
    ids = {c.capability_id for c in caps}
    assert "chat.chat" in ids
    assert "filesystem.read_file" in ids
    assert adapter.get_capability("nonexistent.op") is None

    read_cap = adapter.get_capability("filesystem.read_file")
    assert read_cap is not None
    assert read_cap.readiness == ReadinessState.AVAILABLE


def test_live_workspace_adapter_enforces_archon_authority(tmp_path: Path) -> None:
    allowed_dir = tmp_path / "approved"
    allowed_dir.mkdir()
    (allowed_dir / "notes.txt").write_text("hello", encoding="utf-8")

    forbidden_dir = tmp_path / "forbidden"
    forbidden_dir.mkdir()
    (forbidden_dir / "secret.txt").write_text("nope", encoding="utf-8")

    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    sandbox.add_root(allowed_dir, readable=True, writable=False, deletable=False)
    authority = ArchonAuthority(sandbox)

    adapter = LiveWorkspaceAdapter(authority)
    roots = adapter.get_approved_roots()
    assert len(roots) == 1
    assert roots[0].readable is True
    assert roots[0].writable is False

    nodes = adapter.list_directory(str(allowed_dir))
    assert [n.name for n in nodes] == ["notes.txt"]
    assert nodes[0].access_scope == "Read-only"

    with pytest.raises(PermissionError):
        adapter.list_directory(str(forbidden_dir))

    # Parent-directory traversal (..)
    with pytest.raises(PermissionError):
        adapter.list_directory(str(allowed_dir / ".." / "forbidden"))

    # Nonexistent path outside or inside root
    with pytest.raises(PermissionError):
        adapter.list_directory(str(tmp_path / "does_not_exist"))

    # Symlink / junction escape check (when OS permits symlink creation)
    escape_link = allowed_dir / "escape_link"
    try:
        escape_link.symlink_to(forbidden_dir, target_is_directory=True)
    except OSError:
        pass
    else:
        with pytest.raises(PermissionError):
            adapter.list_directory(str(escape_link))


def test_live_approval_adapter_requires_matching_backend_nonce(qapp) -> None:
    gui_ctrl = GuiController()
    plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "hi"})
    pending = PendingConfirmation(
        plan=plan,
        request_id="req-1",
        risk_level="MEDIUM",
        message="Allow clipboard write?",
        timestamp=1000.0,
    )
    gui_ctrl.controller.context_manager.pending_confirmation = pending
    gui_ctrl.approve_confirmation = MagicMock(return_value=True)
    gui_ctrl.cancel_confirmation = MagicMock(return_value=True)

    adapter = LiveApprovalAdapter(gui_ctrl)

    # Rejects fabricated / mismatched nonce
    bad_ack = adapter.submit_decision("fabricated-nonce", "approve")
    assert bad_ack.accepted is False
    assert bad_ack.error is not None
    gui_ctrl.approve_confirmation.assert_not_called()

    # Rejects invalid decision
    invalid_dec = adapter.submit_decision(pending.nonce, "always_allow")
    assert invalid_dec.accepted is False

    # Accepts matching backend-issued nonce
    ok_ack = adapter.submit_decision(pending.nonce, "approve")
    assert ok_ack.accepted is True
    gui_ctrl.approve_confirmation.assert_called_once()


def test_live_execution_adapter_does_not_fabricate_granularity_or_fallback(qapp) -> None:
    gui_ctrl = GuiController()
    gui_ctrl.submit_message = MagicMock(return_value=False)

    adapter = LiveExecutionAdapter(gui_ctrl)
    try:
        res = adapter.submit("hello")
        assert res.accepted is False
        assert res.error is not None
        assert res.error.code == "EXECUTION_BUSY"
    finally:
        adapter.dispose()
