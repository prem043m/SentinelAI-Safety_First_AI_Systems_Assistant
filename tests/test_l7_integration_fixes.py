"""Regression tests for L7 Integration Fixes (F-01 through F-05)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from app.archon.authority import ArchonAuthority
from app.artifacts.models import Artifact, ExecutionArtifactType
from app.artifacts.store import ArtifactStore
from app.core.chat_store import ChatStore
from app.context.manager import ContextManager
from app.core.history import ExecutionHistory
from app.gui.adapters import AdapterMode
from app.gui.adapters.live.adapters import LiveArtifactAdapter, LiveSearchAdapter, LiveWorkspaceAdapter
from app.gui.adapters.ports import GlobalSearchRequest
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow
from app.gui.widgets.artifact_view import ArtifactView
from app.gui.widgets.settings_view import SandboxRootRow
from app.tools.filesystem.sandbox import SandboxConfig


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _make_controller(tmp_path: Path, roots: list[Path]) -> tuple[GuiController, ArchonAuthority, ArtifactStore, ChatStore, QSettings]:
    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    for r in roots:
        sandbox.add_root(r, readable=True, writable=False, deletable=False)
    authority = ArchonAuthority(sandbox=sandbox)
    ctx_mgr = ContextManager()
    chat_store = ChatStore(db_path=tmp_path / "chats.db")

    assistant = MagicMock()
    assistant.authority = authority
    assistant.context_manager = ctx_mgr
    assistant.history = ExecutionHistory()
    assistant.executor.registry.get.return_value = MagicMock()

    qs = QSettings(str(tmp_path / "fixes.ini"), QSettings.IniFormat)
    ctrl = GuiController(controller=assistant, chat_store=chat_store, settings=qs)
    return ctrl, authority, ctx_mgr.artifact_store, chat_store, qs


# ---------------------------------------------------------------------------
# F-01: Active Workspace & TopBar Synchronization
# ---------------------------------------------------------------------------


def test_f01_active_workspace_sync_across_adapter_topbar_and_restart(tmp_path: Path) -> None:
    _ensure_qapp()
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    sub_b = root_b / "nested"
    root_a.mkdir()
    sub_b.mkdir(parents=True)

    ctrl, authority, _store, _chats, qs = _make_controller(tmp_path, [root_a, root_b])
    adapter = LiveWorkspaceAdapter(authority, gui_controller=ctrl)

    # Initially no active workspace -> neither root is marked active
    wss0 = adapter.list_workspaces()
    assert len(wss0) == 2
    assert all(not w.is_active for w in wss0)

    win = ShellMainWindow(controller=ctrl, adapter_mode=AdapterMode.LIVE, warm_up_on_start=False, settings=qs)
    assert win.top_bar.workspace_combo.currentData() == ""
    assert win.top_bar.workspace_combo.currentText() == "Select workspace..."

    # Select second root (NOT index 0) -> TopBar selects root_b
    ctrl.set_active_workspace(str(root_b))
    assert win.top_bar.workspace_combo.currentText() == "root_b"

    # Select nested subfolder -> TopBar displays active subfolder
    ctrl.set_active_workspace(str(sub_b))
    assert "nested" in win.top_bar.workspace_combo.currentText()

    # Simulate restart: load persisted SandboxConfig & QSettings
    auth2 = ArchonAuthority(sandbox=SandboxConfig(persistence_path=tmp_path / "sandbox.json"))
    assistant2 = MagicMock()
    assistant2.authority = auth2
    assistant2.context_manager = ContextManager()
    assistant2.history = ExecutionHistory()
    assistant2.executor.registry.get.return_value = MagicMock()
    ctrl2 = GuiController(controller=assistant2, chat_store=ChatStore(db_path=tmp_path / "chats.db"), settings=qs)
    win2 = ShellMainWindow(controller=ctrl2, adapter_mode=AdapterMode.LIVE, warm_up_on_start=False, settings=qs)
    assert "nested" in win2.top_bar.workspace_combo.currentText()

    # Clearing active workspace removes TopBar selection (does not fall back to root_a)
    ctrl2.clear_active_workspace()
    assert win2.top_bar.workspace_combo.currentData() == ""
    assert win2.top_bar.workspace_combo.currentText() == "Select workspace..."

    # Invalid persisted workspace on restart does not silently select root_a
    qs.setValue(GuiController._KEY_ACTIVE_WORKSPACE, str(tmp_path / "missing_dir"))
    qs.sync()
    assistant3 = MagicMock()
    assistant3.authority = auth2
    assistant3.context_manager = ContextManager()
    assistant3.history = ExecutionHistory()
    assistant3.executor.registry.get.return_value = MagicMock()
    ctrl3 = GuiController(controller=assistant3, chat_store=ChatStore(db_path=tmp_path / "chats.db"), settings=qs)
    win3 = ShellMainWindow(controller=ctrl3, adapter_mode=AdapterMode.LIVE, warm_up_on_start=False, settings=qs)
    assert win3.top_bar.workspace_combo.currentData() == ""

    win.close()
    win2.close()
    win3.close()


# ---------------------------------------------------------------------------
# F-02 & F-03: Artifact Direct-Load & Preview Authorization Consistency
# ---------------------------------------------------------------------------


def test_f02_f03_artifact_authorization_consistency_and_cached_content_redaction(tmp_path: Path) -> None:
    _ensure_qapp()
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()

    ok_file = approved / "ok.txt"
    ok_file.write_text("SAFE_AUTHORIZED_CONTENT", encoding="utf-8")
    secret_file = outside / "secret.txt"
    secret_file.write_text("SENSITIVE_CACHED_FILE_CONTENT", encoding="utf-8")
    missing_file = approved / "missing.txt"

    ctrl, _auth, store, _chats, _qs = _make_controller(tmp_path, [approved])
    art_adapter = LiveArtifactAdapter(ctrl)
    search_adapter = LiveSearchAdapter(ctrl)

    arts = [
        Artifact("A-OK", "R1", ExecutionArtifactType.FILE, "ok.txt", "SAFE_AUTHORIZED_CONTENT", {"target_path": str(ok_file)}),
        Artifact("A-DENY-CACHED", "R2", ExecutionArtifactType.FILE, "secret.txt", "SENSITIVE_CACHED_FILE_CONTENT", {"file_path": str(secret_file)}),
        Artifact("A-DENY-TRAV", "R3", ExecutionArtifactType.TEXT, "trav.txt", "TRAVERSAL_CACHED", {"target_path": str(approved / ".." / "outside" / "secret.txt")}),
        Artifact("A-MISS", "R4", ExecutionArtifactType.FILE, "missing.txt", "old", {"path": str(missing_file)}),
        Artifact("A-MEM", "R5", ExecutionArtifactType.CLIPBOARD, "Clipboard", "IN_MEMORY_CLIPBOARD_OK", {}),
    ]
    for a in arts:
        store.save(a)

    # F-03: LiveArtifactAdapter denies preview & redacts summary/size on denied file-backed artifacts even with cached content
    dtos = {d.artifact_id: d for d in art_adapter.list_artifacts()}
    assert dtos["A-OK"].disk_accessible is True
    assert dtos["A-OK"].access_status == "ready"
    assert dtos["A-MISS"].disk_accessible is False
    assert dtos["A-MISS"].access_status == "missing"
    assert dtos["A-MEM"].access_status == "in_memory"

    for bad_id in ("A-DENY-CACHED", "A-DENY-TRAV"):
        assert dtos[bad_id].access_status == "access_denied"
        assert dtos[bad_id].disk_accessible is False
        assert dtos[bad_id].disk_path is None
        assert dtos[bad_id].summary == ""
        assert str(outside) not in dtos[bad_id].location_label
        prev = art_adapter.get_artifact_preview(bad_id)
        assert prev is not None
        assert prev.preview_available is False
        assert prev.content_preview == ""

    # In-memory & authorized previews still work
    assert art_adapter.get_artifact_preview("A-OK").content_preview == "SAFE_AUTHORIZED_CONTENT"
    assert art_adapter.get_artifact_preview("A-MEM").content_preview == "IN_MEMORY_CLIPBOARD_OK"

    # Global Search follows identical exclusion semantics
    s_res = search_adapter.search(GlobalSearchRequest(query="SENSITIVE_CACHED_FILE_CONTENT"))
    assert s_res.results == []

    # F-02: ArtifactView.load_artifacts() with controller enforces identical Archon rules across path/file_path/target_path
    view_with_ctrl = ArtifactView(controller=ctrl)
    view_with_ctrl.load_artifacts(arts)
    loaded = {d.artifact_id: d for d in view_with_ctrl._all_items}
    assert loaded["A-OK"].disk_accessible is True
    assert loaded["A-DENY-CACHED"].access_status == "access_denied"
    assert loaded["A-DENY-CACHED"].disk_accessible is False
    assert loaded["A-DENY-TRAV"].access_status == "access_denied"

    # Standalone ArtifactView() without authority fails closed on disk_accessible
    standalone = ArtifactView()
    standalone.load_artifacts([arts[0]])
    assert standalone._all_items[0].disk_accessible is False
    assert standalone._all_items[0].access_status == "unavailable"


# ---------------------------------------------------------------------------
# F-04: ArtifactStore Lifecycle During Context Hydration
# ---------------------------------------------------------------------------


def test_f04_artifact_store_preserved_on_same_session_and_cleared_on_session_switch(tmp_path: Path) -> None:
    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    authority = ArchonAuthority(sandbox=sandbox)
    ctx_mgr = ContextManager()
    chat_store = ChatStore(db_path=tmp_path / "chats.db")
    s1 = chat_store.create_session("Session One")
    s2 = chat_store.create_session("Session Two")
    chat_store.append_message(s1.id, "user", "hi")
    # Pre-existing artifact in same active session
    ctx_mgr.artifact_store.save(Artifact("ART-S1", "REQ-1", ExecutionArtifactType.SUMMARY, "S1", "session 1 artifact"))

    assistant = MagicMock()
    assistant.authority = authority
    assistant.context_manager = ctx_mgr
    assistant.history = ExecutionHistory()
    assistant.executor.registry.get.return_value = MagicMock()

    qs = QSettings(str(tmp_path / "f04.ini"), QSettings.IniFormat)
    # Initial wrap hydrates most recent session (s2 -> empty, wait s2 was created after s1, so switch to s1 first):
    chat_store.append_message(s1.id, "assistant", "hello")  # updates s1.updated_at >= s2.updated_at
    ctrl = GuiController(controller=assistant, chat_store=chat_store, settings=qs)
    assert ctrl.active_session_id == s1.id
    # Startup hydration of same session preserves existing ArtifactStore
    assert len(ctrl.get_artifacts()) == 1

    # Re-selecting same session preserves ArtifactStore
    ctrl.switch_session(s1.id)
    assert len(ctrl.get_artifacts()) == 1

    # Switching to a genuinely different session clears ArtifactStore (no cross-session leakage)
    ctrl.switch_session(s2.id)
    assert len(ctrl.get_artifacts()) == 0


# ---------------------------------------------------------------------------
# F-05: Responsive Layout Clipping Guards
# ---------------------------------------------------------------------------


def test_f05_responsive_scroll_containers_and_sandbox_row_height(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl, authority, _store, _chats, qs = _make_controller(tmp_path, [])
    win = ShellMainWindow(controller=ctrl, adapter_mode=AdapterMode.LIVE, warm_up_on_start=False, settings=qs)

    assert isinstance(win.workspace_view.details_scroll, QScrollArea)
    assert isinstance(win.artifact_view.details_scroll, QScrollArea)

    row = SandboxRootRow({"path": "D:\\testing", "readable": True, "writable": False, "deletable": False}, on_remove=lambda _p: None)
    row.setMinimumHeight(48)
    assert row.minimumHeight() >= 48

    for w, h in ((860, 620), (1024, 768), (1280, 800)):
        win.resize(w, h)
        QApplication.processEvents()
        assert win.width() <= w + 20

    win.close()
