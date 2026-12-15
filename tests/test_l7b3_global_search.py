"""Milestone L7b.3 tests: Global Search across Conversations, Activity, Artifacts, and Capabilities."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from app.archon.authority import ArchonAuthority
from app.artifacts.models import Artifact, ExecutionArtifactType
from app.artifacts.store import ArtifactStore
from app.core.chat_store import ChatStore
from app.core.history import ExecutionHistory, ExecutionRecord
from app.gui.adapters import AdapterMode
from app.gui.adapters.live.adapters import LiveSearchAdapter
from app.gui.adapters.ports import GlobalSearchRequest
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow, ViewMode
from app.gui.widgets.global_search_dialog import GlobalSearchDialog
from app.models.plan import Plan
from app.tools.filesystem.sandbox import SandboxConfig


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _make_search_env(tmp_path: Path, roots: list[Path]) -> tuple[GuiController, ChatStore, ExecutionHistory, ArtifactStore, LiveSearchAdapter]:
    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    for r in roots:
        sandbox.add_root(r, readable=True, writable=False, deletable=False)
    authority = ArchonAuthority(sandbox=sandbox)

    chat_store = ChatStore(db_path=tmp_path / "chats.db")
    history = ExecutionHistory()
    artifacts = ArtifactStore()

    assistant = MagicMock()
    assistant.authority = authority
    assistant.history = history
    assistant.context_manager.artifact_store = artifacts
    assistant.executor.registry.get.return_value = MagicMock()

    qs = QSettings(str(tmp_path / "search_settings.ini"), QSettings.IniFormat)
    ctrl = GuiController(controller=assistant, chat_store=chat_store, settings=qs)
    adapter = LiveSearchAdapter(ctrl)
    return ctrl, chat_store, history, artifacts, adapter


# ---------------------------------------------------------------------------
# 1. Backend Search, Filtering, Partial Failure & Security Tests
# ---------------------------------------------------------------------------


def test_global_search_multi_source_filtering_and_security(tmp_path: Path, monkeypatch) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()

    ok_file = approved / "architecture_notes.md"
    ok_file.write_text("SentinelAI architecture overview.", encoding="utf-8")
    secret_file = outside / "vault_token.txt"
    secret_file.write_text("SUPER_SECRET_SHOULD_NEVER_MATCH", encoding="utf-8")

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTEST_SECRET_VALUE_9999")

    ctrl, chat_store, history, artifacts, adapter = _make_search_env(tmp_path, [approved])

    # Empty & whitespace queries return 0 results and report workspace_files unavailable
    empty_resp = adapter.search(GlobalSearchRequest(query="   "))
    assert empty_resp.results == []
    assert "workspace_files" in empty_resp.unavailable_sources

    # Seed real data across sources
    s1 = chat_store.create_session("Architecture Discussion")
    chat_store.append_message(s1.id, "user", "Explain SentinelAI architecture")
    chat_store.append_message(s1.id, "assistant", "Key AIzaSyTEST_SECRET_VALUE_9999 architecture details")

    history.add_record(
        ExecutionRecord(
            request_id="REQ-ARCH-1",
            raw_message="read architecture_notes.md",
            plan=Plan(intent="read_file", tool="filesystem"),
            success=True,
        )
    )

    artifacts.save(
        Artifact(
            id="ART-ARCH-1",
            request_id="REQ-ARCH-1",
            type=ExecutionArtifactType.FILE,
            name="architecture_notes.md",
            content="SentinelAI architecture overview.",
            metadata={"path": str(ok_file)},
        )
    )
    # Unauthorized artifact MUST be excluded from results and snippets
    artifacts.save(
        Artifact(
            id="ART-SEC-1",
            request_id="REQ-SEC-1",
            type=ExecutionArtifactType.FILE,
            name="vault_token.txt",
            content="architecture_leak_attempt SUPER_SECRET_SHOULD_NEVER_MATCH",
            metadata={"path": str(secret_file)},
        )
    )
    # Traversal artifact MUST be excluded
    artifacts.save(
        Artifact(
            id="ART-TRAV-1",
            request_id="REQ-TRAV-1",
            type=ExecutionArtifactType.FILE,
            name="trav.txt",
            content="architecture traversal",
            metadata={"path": str(approved / ".." / "outside" / "vault_token.txt")},
        )
    )

    roots_before = ctrl.get_sandbox_roots()
    resp = adapter.search(GlobalSearchRequest(query="architecture"))
    assert ctrl.get_sandbox_roots() == roots_before
    assert resp.source_errors == {}

    sources_found = {r.source_type for r in resp.results}
    assert {"conversations", "activity", "artifacts"}.issubset(sources_found)

    result_ids = {r.resource_id for r in resp.results}
    assert "ART-ARCH-1" in result_ids
    assert "ART-SEC-1" not in result_ids
    assert "ART-TRAV-1" not in result_ids

    # Secret redaction verified on excerpts
    resp_key = adapter.search(GlobalSearchRequest(query="details"))
    for r in resp_key.results:
        assert "AIzaSyTEST_SECRET_VALUE_9999" not in r.excerpt

    # Source filter restricts results
    only_conv = adapter.search(GlobalSearchRequest(query="architecture", source_types=("conversations",)))
    assert all(r.source_type == "conversations" for r in only_conv.results)

    # Partial source failure preserves results from healthy sources
    with patch.object(chat_store, "list_sessions", side_effect=RuntimeError("DB locked")):
        partial = adapter.search(GlobalSearchRequest(query="architecture"))
        assert "conversations" in partial.source_errors
        assert any(r.source_type == "activity" for r in partial.results)


# ---------------------------------------------------------------------------
# 2. GUI Search Dialog & Navigation Integration Tests
# ---------------------------------------------------------------------------


def test_global_search_dialog_grouping_navigation_and_stale_handling(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl, chat_store, history, artifacts, _adapter = _make_search_env(tmp_path, [])

    s1 = chat_store.create_session("Python Quiz Notes")
    chat_store.append_message(s1.id, "user", "quiz me on decorators")

    history.add_record(
        ExecutionRecord(
            request_id="REQ-DEC-1",
            raw_message="explain decorators",
            plan=Plan(intent="chat", tool="llm"),
            success=True,
        )
    )
    artifacts.save(
        Artifact(
            id="ART-DEC-1",
            request_id="REQ-DEC-1",
            type=ExecutionArtifactType.SUMMARY,
            name="decorators_summary.txt",
            content="Summary of Python decorators",
        )
    )

    qs = QSettings(str(tmp_path / "mw_search.ini"), QSettings.IniFormat)
    win = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.LIVE,
        warm_up_on_start=False,
        settings=qs,
    )

    # Trigger search from TopBar signal
    win.top_bar.search_submitted.emit("decorators")
    dlg: GlobalSearchDialog = win.global_search_dialog
    assert dlg.isHidden() is False
    assert dlg.result_tree.topLevelItemCount() == 3  # Conversations, Activity, Artifacts

    # Navigate to Artifact result -> switches to Artifacts view and selects ART-DEC-1
    art_dto = None
    for i in range(dlg.result_tree.topLevelItemCount()):
        grp = dlg.result_tree.topLevelItem(i)
        for j in range(grp.childCount()):
            cand = grp.child(j).data(0, Qt.UserRole)
            if cand.source_type == "artifacts":
                art_dto = cand
    assert art_dto is not None
    win._handle_search_result_activated(art_dto)
    assert win.shell_vm.active_view == ViewMode.ARTIFACTS
    assert win.artifact_view.artifact_tree.currentItem().text(0) == "ART-DEC-1"

    # Delete conversation and verify stale navigation displays explicit unavailable banner
    conv_dto = None
    for i in range(dlg.result_tree.topLevelItemCount()):
        grp = dlg.result_tree.topLevelItem(i)
        for j in range(grp.childCount()):
            cand = grp.child(j).data(0, Qt.UserRole)
            if cand.source_type == "conversations":
                conv_dto = cand
    assert conv_dto is not None
    chat_store.delete_session(s1.id)
    win._handle_search_result_activated(conv_dto)
    assert dlg.banner.isHidden() is False
    assert "no longer exists" in dlg.banner_lbl.text().lower()

    # Narrow size remains usable
    dlg.show()
    QApplication.processEvents()
    dlg.resize(480, 400)
    QApplication.processEvents()
    assert dlg.width() <= 500
    dlg.close()
    win.close()
