"""Archon Phase A7 and GUI Hardening Tests.

Verifies:
1. Archon Sandbox Management API in GuiController (get, add, remove, clear).
2. SettingsView Sandbox Panel UI rendering, status pills, and root rows.
3. System blocked paths rejection via GuiController and SettingsView.
4. Immediate Stop Button & LLM cancellation unblocking / abort.
5. Tab stability: WorkflowView, ActivityView, ArtifactView card clearing preserves empty_lbl.
6. TraceWidget None-safety for timings.
7. Sidebar set_active_view synchronization.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.archon.authority import ArchonAuthority
from app.artifacts.models import Artifact, ExecutionArtifactType
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionRecord
from app.gui.controllers.gui_controller import GuiController
from app.gui.state import AppState, ViewMode
from app.gui.widgets.activity_view import ActivityView
from app.gui.widgets.artifact_view import ArtifactView
from app.gui.widgets.settings_view import AddSandboxRootDialog, SandboxRootRow, SettingsView
from app.gui.widgets.sidebar import Sidebar
from app.gui.widgets.trace_widget import TraceWidget
from app.gui.widgets.workflow_view import WorkflowView
from app.llm.client import LLMClient
from app.models.plan import Plan
from app.tools.filesystem.sandbox import SandboxConfig, SandboxValidationError
from app.workflows.workflow_executor import WorkflowResult, WorkflowStepResult, WorkflowStepStatus


@pytest.fixture(scope="session")
def qapp():
    """Ensure a singleton QApplication for GUI tests."""
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)


def _pump_events(timeout_s: float = 0.5) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.01)


# ── Test 1: GuiController Sandbox API ────────────────────────────────────────

def test_guicontroller_sandbox_management(tmp_path):
    """GuiController provides authoritative methods to add, remove, and clear sandbox roots."""
    persistence_file = tmp_path / "sandbox.json"
    sandbox = SandboxConfig(persistence_path=persistence_file)
    authority = ArchonAuthority(sandbox=sandbox)
    backend = AssistantController(authority=authority)
    gui_ctrl = GuiController(controller=backend)

    # Initial state is empty (deny all)
    assert gui_ctrl.get_sandbox_roots() == []

    signals_emitted = []
    gui_ctrl.sandbox_updated.connect(lambda: signals_emitted.append(True))

    # Add an approved root
    root1 = tmp_path / "project_alpha"
    root1.mkdir()
    gui_ctrl.add_sandbox_root(root1, readable=True, writable=True)

    assert len(signals_emitted) == 1
    roots = gui_ctrl.get_sandbox_roots()
    assert len(roots) == 1
    assert roots[0]["readable"] is True
    assert roots[0]["writable"] is True

    # Rejection of system directory
    with pytest.raises(SandboxValidationError):
        gui_ctrl.add_sandbox_root("C:/Windows")

    # Remove root
    removed = gui_ctrl.remove_sandbox_root(root1)
    assert removed is True
    assert len(signals_emitted) == 2
    assert gui_ctrl.get_sandbox_roots() == []

    # Clear roots
    gui_ctrl.add_sandbox_root(root1)
    assert len(gui_ctrl.get_sandbox_roots()) == 1
    gui_ctrl.clear_sandbox_roots()
    assert len(gui_ctrl.get_sandbox_roots()) == 0


# ── Test 2: SettingsView Sandbox UI Panel ────────────────────────────────────

def test_settings_view_sandbox_panel_rendering(qapp, tmp_path):
    """SettingsView renders approved roots and reflects empty vs configured states."""
    sandbox = SandboxConfig(persistence_path=tmp_path / "sb.json")
    authority = ArchonAuthority(sandbox=sandbox)
    backend = AssistantController(authority=authority)
    gui_ctrl = GuiController(controller=backend)

    view = SettingsView(controller=gui_ctrl)

    # Initially empty
    assert not view.sb_empty_lbl.isHidden()
    assert "DENY ALL" in view.sb_status_pill.text()
    assert len(view._root_rows) == 0

    # Add a root via controller
    approved_dir = tmp_path / "safe_dir"
    approved_dir.mkdir()
    gui_ctrl.add_sandbox_root(approved_dir, readable=True, writable=True, deletable=False)

    _pump_events(0.1)

    # Now configured
    assert view.sb_empty_lbl.isHidden()
    assert "CONFIGURED" in view.sb_status_pill.text()
    assert len(view._root_rows) == 1

    # Check row labels
    row = view._root_rows[0]
    assert isinstance(row, SandboxRootRow)
    assert str(approved_dir.resolve()) in row.root_data["path"]

    # Trigger remove from row
    from PySide6.QtWidgets import QMessageBox

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        row.on_remove(row.root_data["path"])
    _pump_events(0.1)


# ── Test 3: AddSandboxRootDialog Permissions ─────────────────────────────────

def test_add_sandbox_root_dialog(qapp, tmp_path):
    """AddSandboxRootDialog correctly exposes user permission selections."""
    folder = tmp_path / "my_folder"
    folder.mkdir()
    dlg = AddSandboxRootDialog(str(folder))

    # Defaults: read=True, write=False, delete=False
    assert dlg.permissions == (True, False, False)

    dlg.write_chk.setChecked(True)
    assert dlg.permissions == (True, True, False)

    dlg.delete_chk.setChecked(True)
    assert dlg.permissions == (True, True, True)


# ── Test 4: Immediate LLM Stop & Abort ───────────────────────────────────────

def test_llm_client_abort_closes_connection():
    """LLMClient.abort() immediately closes any active in-flight response without throwing."""
    client = LLMClient()
    mock_resp = MagicMock()
    client._active_response = mock_resp

    client.abort()

    mock_resp.close.assert_called_once()
    assert client._active_response is None


def test_immediate_stop_requested(qapp):
    """Calling request_stop() transitions state to CANCEL_REQUESTED and signals controller."""
    backend = MagicMock(spec=AssistantController)
    backend.is_cancellation_requested.return_value = True
    gui_ctrl = GuiController(controller=backend)

    gui_ctrl.set_state(AppState.PROCESSING)
    assert gui_ctrl.state == AppState.PROCESSING

    gui_ctrl.request_stop()

    assert gui_ctrl.state == AppState.CANCEL_REQUESTED
    backend.request_cancellation.assert_called_once()


def test_request_stop_ignored_when_idle(qapp):
    """request_stop() does nothing if GUI is already IDLE."""
    backend = MagicMock(spec=AssistantController)
    gui_ctrl = GuiController(controller=backend)

    assert gui_ctrl.state == AppState.IDLE
    gui_ctrl.request_stop()
    assert gui_ctrl.state == AppState.IDLE
    backend.request_cancellation.assert_not_called()


# ── Test 5: Tab Stability (No C++ Internal Object Deletions) ──────────────────

def test_workflow_view_multiple_updates_stability(qapp):
    """WorkflowView can be updated, cleared, and updated again without deleting empty_lbl."""
    view = WorkflowView()
    assert not view.empty_lbl.isHidden()

    # First update with 2 steps
    step1 = WorkflowStepResult(
        step_id="step-1",
        intent="Read file",
        tool="filesystem",
        status=WorkflowStepStatus.SUCCESS,
    )
    step2 = WorkflowStepResult(
        step_id="step-2",
        intent="Summarize",
        tool="llm",
        status=WorkflowStepStatus.SUCCESS,
    )
    wf_res = WorkflowResult(plan_id="wf-1", status="SUCCESS", step_results=[step1, step2])

    view.update_workflow(wf_res)
    assert view.empty_lbl.isHidden()
    assert len(view._cards) == 2

    # Update with empty steps
    empty_res = WorkflowResult(plan_id="wf-2", status="IDLE", step_results=[])
    view.update_workflow(empty_res)
    assert not view.empty_lbl.isHidden()
    assert len(view._cards) == 0

    # Clear workflow
    view.clear_workflow()
    assert not view.empty_lbl.isHidden()


def test_activity_view_multiple_loads_stability(qapp):
    """ActivityView can load records, be cleared, and reloaded without deleting empty_lbl."""
    view = ActivityView()
    assert not view.empty_lbl.isHidden()

    rec = ExecutionRecord(
        request_id="req-123",
        raw_message="Hello",
        timings={"total": 45.2, "planning": 1.2},
    )

    view.load_activity([rec])
    assert view.empty_lbl.isHidden()
    assert len(view._cards) == 1

    # Reload empty
    view.load_activity([])
    assert not view.empty_lbl.isHidden()
    assert len(view._cards) == 0


def test_artifact_view_multiple_loads_stability(qapp):
    """ArtifactView can load artifacts, be cleared, and reloaded without deleting empty_lbl."""
    view = ArtifactView()
    assert not view.empty_lbl.isHidden()

    art = Artifact(
        id="art-001",
        request_id="req-001",
        name="test.txt",
        type=ExecutionArtifactType.TEXT,
        content="Sample content",
        metadata={"step_id": "step-1", "intent": "test"},
    )

    view.load_artifacts([art])
    assert view.empty_lbl.isHidden()
    assert len(view._cards) == 1

    view.load_artifacts([])
    assert not view.empty_lbl.isHidden()
    assert len(view._cards) == 0


# ── Test 6: TraceWidget None-Safety ──────────────────────────────────────────

def test_trace_widget_none_timings_safe(qapp):
    """TraceWidget handles None in timings dictionary without raising TypeError."""
    rec = ExecutionRecord(
        request_id="req-none",
        raw_message="Test None timings",
        timings={
            "total": None,
            "planning": None,
            "policy_evaluation": None,
            "tool_execution": None,
            "ContextResolver": None,
            "llm_first_token": None,
            "llm_request": None,
        },
    )

    # Creating TraceWidget should not raise any TypeError
    widget = TraceWidget(record=rec)
    assert widget.status_badge is not None
    assert widget.req_label.text() == "ID: req-none"


# ── Test 7: Sidebar set_active_view Synchronization ──────────────────────────

def test_sidebar_set_active_view(qapp):
    """Sidebar.set_active_view() correctly checks the requested navigation button."""
    sidebar = Sidebar()

    assert sidebar.chat_btn.isChecked() is True

    sidebar.set_active_view(ViewMode.SETTINGS)
    assert sidebar.settings_btn.isChecked() is True
    assert sidebar.chat_btn.isChecked() is False

    sidebar.set_active_view(ViewMode.WORKFLOWS)
    assert sidebar.workflows_btn.isChecked() is True

    sidebar.set_active_view(ViewMode.ARTIFACTS)
    assert sidebar.artifacts_btn.isChecked() is True

    sidebar.set_active_view(ViewMode.ACTIVITY)
    assert sidebar.activity_btn.isChecked() is True
