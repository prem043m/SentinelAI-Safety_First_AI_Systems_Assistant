"""Milestone L7b.2 tests: Artifact Repository discovery, Archon security, filtering, preview, and GUI."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QApplication

from app.archon.authority import ArchonAuthority
from app.artifacts.models import Artifact, ExecutionArtifactType
from app.artifacts.store import ArtifactStore
from app.core.chat_store import ChatStore
from app.core.history import ExecutionRecord
from app.models.plan import Plan
from app.gui.adapters import AdapterMode
from app.gui.adapters.live.adapters import LiveArtifactAdapter
from app.gui.controllers.gui_controller import GuiController
from app.gui.shell.main_window import ShellMainWindow, ViewMode
from app.gui.widgets.artifact_view import ArtifactView
from app.tools.filesystem.sandbox import SandboxConfig


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _make_isolated_env(tmp_path: Path, roots: list[Path]) -> tuple[GuiController, ArtifactStore, LiveArtifactAdapter]:
    sandbox = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    for r in roots:
        sandbox.add_root(r, readable=True, writable=False, deletable=False)
    authority = ArchonAuthority(sandbox=sandbox)

    store = ArtifactStore()
    rec = ExecutionRecord(
        request_id="REQ-100",
        raw_message="read README.md",
        plan=Plan(intent="read_file", tool="filesystem"),
        success=True,
    )

    assistant = MagicMock()
    assistant.authority = authority
    assistant.context_manager.artifact_store = store
    assistant.history.list_records.return_value = [rec]
    assistant.executor.registry.get.return_value = MagicMock()

    qs = QSettings(str(tmp_path / "art_settings.ini"), QSettings.IniFormat)
    ctrl = GuiController(
        controller=assistant,
        chat_store=ChatStore(db_path=tmp_path / "chats.db"),
        settings=qs,
    )
    adapter = LiveArtifactAdapter(ctrl)
    return ctrl, store, adapter


# ---------------------------------------------------------------------------
# 1. Discovery, DTO Mapping & Security Boundary Tests
# ---------------------------------------------------------------------------


def test_artifact_discovery_history_correlation_and_archon_authorization(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()

    ok_file = approved / "report.md"
    ok_file.write_text("# Report\nAll good.\n", encoding="utf-8")
    missing_file = approved / "deleted.txt"
    secret_file = outside / "secret.txt"
    secret_file.write_text("SECRET_CONTENT", encoding="utf-8")

    ctrl, store, adapter = _make_isolated_env(tmp_path, [approved])

    # Authorized disk-backed artifact
    store.save(
        Artifact(
            id="ART-001",
            request_id="REQ-100",
            type=ExecutionArtifactType.FILE,
            name="report.md",
            content="# Report\nAll good.\n",
            metadata={"path": str(ok_file), "tool": "filesystem"},
            timestamp=1700000100.0,
        )
    )
    # Missing file inside approved root
    store.save(
        Artifact(
            id="ART-002",
            request_id="REQ-101",
            type=ExecutionArtifactType.TEXT,
            name="deleted.txt",
            content="old cached text",
            metadata={"path": str(missing_file)},
            timestamp=1700000200.0,
        )
    )
    # Unauthorized path outside approved root (must NOT leak path or allow open/reveal)
    store.save(
        Artifact(
            id="ART-003",
            request_id="REQ-102",
            type=ExecutionArtifactType.FILE,
            name="secret.txt",
            content="",
            metadata={"path": str(secret_file)},
            timestamp=1700000300.0,
        )
    )
    # Path traversal attempt
    store.save(
        Artifact(
            id="ART-004",
            request_id="REQ-103",
            type=ExecutionArtifactType.FILE,
            name="traversal.txt",
            content="",
            metadata={"path": str(approved / ".." / "outside" / "secret.txt")},
            timestamp=1700000400.0,
        )
    )
    # In-memory clipboard artifact & binary image artifact
    store.save(
        Artifact(
            id="ART-005",
            request_id="REQ-104",
            type=ExecutionArtifactType.CLIPBOARD,
            name="Clipboard snapshot",
            content="hello world",
            metadata={},
            timestamp=1700000500.0,
        )
    )
    store.save(
        Artifact(
            id="ART-006",
            request_id="REQ-105",
            type=ExecutionArtifactType.IMAGE,
            name="diagram.png",
            content="",
            metadata={},
            timestamp=1700000600.0,
        )
    )

    dtos = {d.artifact_id: d for d in adapter.list_artifacts()}
    assert len(dtos) == 6

    # Authorized file
    d1 = dtos["ART-001"]
    assert d1.disk_accessible is True
    assert d1.access_status == "ready"
    assert d1.created_at_iso.startswith("2023-11-14")
    assert d1.originating_execution_id == "REQ-100"
    assert d1.originating_task == "read README.md"
    assert adapter.authorize_artifact_path("ART-001").allowed is True
    with patch("PySide6.QtGui.QDesktopServices.openUrl", return_value=True) as mock_open:
        open_res = ctrl.open_artifact_file("ART-001", adapter=adapter)
        assert open_res.allowed is True
        assert mock_open.called

    # Missing file
    d2 = dtos["ART-002"]
    assert d2.disk_accessible is False
    assert d2.access_status == "missing"
    assert adapter.authorize_artifact_path("ART-002").allowed is False

    # Unauthorized & traversal paths
    for bad_id in ("ART-003", "ART-004"):
        bad = dtos[bad_id]
        assert bad.disk_path is None
        assert str(secret_file) not in bad.location_label
        assert bad.disk_accessible is False
        assert bad.access_status == "access_denied"
        prev = adapter.get_artifact_preview(bad_id)
        assert prev is not None and prev.preview_available is False
        assert prev.content_preview == ""
        with patch("PySide6.QtGui.QDesktopServices.openUrl") as mock_open:
            res = ctrl.open_artifact_file(bad_id, adapter=adapter)
            assert res.allowed is False
            assert res.status == "access_denied"
            mock_open.assert_not_called()

    # In-memory clipboard artifact cannot open/reveal on disk
    assert dtos["ART-005"].access_status == "in_memory"
    assert adapter.authorize_artifact_path("ART-005").status == "unavailable"

    # Binary image without text content shows explicit unavailable preview
    img_prev = adapter.get_artifact_preview("ART-006")
    assert img_prev is not None and img_prev.preview_available is False


def test_artifact_symlink_escape_rejected(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir()
    outside.mkdir()
    target_file = outside / "escape.txt"
    target_file.write_text("escape", encoding="utf-8")

    ctrl, store, adapter = _make_isolated_env(tmp_path, [approved])
    link_path = approved / "escape_link.txt"

    created = False
    try:
        os.symlink(target_file, link_path)
        created = True
    except OSError:
        created = False

    store.save(
        Artifact(
            id="ART-SYM",
            request_id="REQ-SYM",
            type=ExecutionArtifactType.FILE,
            name="escape_link.txt",
            content="",
            metadata={"path": str(link_path)},
        )
    )

    if created:
        act = adapter.authorize_artifact_path("ART-SYM")
        assert act.allowed is False
        assert act.status == "access_denied"
    else:
        with patch("app.tools.filesystem.validator._is_reparse_point", return_value=True), patch.object(
            Path, "resolve", autospec=True, side_effect=lambda p, strict=False: target_file if p == link_path else Path.__dict__["resolve"](p, strict=strict)
        ):
            act = adapter.authorize_artifact_path("ART-SYM")
            assert act.allowed is False
            assert act.status == "access_denied"


# ---------------------------------------------------------------------------
# 2. GUI Filtering, Sorting, Error States & Responsive Tests
# ---------------------------------------------------------------------------


def test_artifact_view_filtering_sorting_preview_errors_and_responsive(tmp_path: Path) -> None:
    _ensure_qapp()
    approved = tmp_path / "approved"
    approved.mkdir()
    f_path = approved / "notes.txt"
    f_path.write_text("alpha notes", encoding="utf-8")

    ctrl, store, adapter = _make_isolated_env(tmp_path, [approved])
    view = ArtifactView(adapter=adapter, controller=ctrl)
    assert view.empty_lbl.isHidden() is False
    assert view.splitter.isHidden() is True

    store.save(
        Artifact(
            id="ART-001",
            request_id="REQ-100",
            type=ExecutionArtifactType.FILE,
            name="notes.txt",
            content="alpha notes",
            metadata={"path": str(f_path)},
            timestamp=1700000100.0,
        )
    )
    store.save(
        Artifact(
            id="ART-002",
            request_id="REQ-200",
            type=ExecutionArtifactType.TERMINAL,
            name="Terminal: status",
            content="git status output " * 5,
            metadata={},
            timestamp=1700000200.0,
        )
    )
    view.refresh()

    assert view.empty_lbl.isHidden() is True
    assert view.splitter.isHidden() is False
    assert view.artifact_tree.topLevelItemCount() == 2

    # Default sort is newest first -> ART-002 first
    assert view.artifact_tree.topLevelItem(0).text(0) == "ART-002"
    assert view.open_btn.isEnabled() is False  # in-memory terminal artifact

    # Filter by type FILE -> shows ART-001 and enables Open/Reveal
    idx_file = view.type_combo.findData("file")
    assert idx_file >= 0
    view.type_combo.setCurrentIndex(idx_file)
    assert view.artifact_tree.topLevelItemCount() == 1
    assert view.artifact_tree.topLevelItem(0).text(0) == "ART-001"
    assert "alpha notes" in view.preview_edit.toPlainText()
    assert view.open_btn.isEnabled() is True
    assert view.reveal_btn.isEnabled() is True

    # Search filter with no matches shows filter empty message
    view.search_input.setText("nonexistent-xyz")
    assert view.empty_lbl.isHidden() is False
    assert "match" in view.empty_lbl.text().lower()
    view.search_input.clear()
    view.type_combo.setCurrentIndex(0)
    assert view.artifact_tree.topLevelItemCount() == 2

    # Failed refresh preserves existing items and displays error banner
    with patch.object(adapter, "list_artifacts", side_effect=RuntimeError("Store read error")):
        view.refresh()
        assert view.state_banner.isHidden() is False
        assert view.count_badge.text() == "ERROR"
        assert view.artifact_tree.topLevelItemCount() == 2

    # Responsive layout switches splitter orientation < 680px
    view.resize(620, 620)
    QApplication.sendEvent(view, QResizeEvent(QSize(620, 620), view.size()))
    assert view.splitter.orientation() == Qt.Vertical
    view.resize(900, 720)
    QApplication.sendEvent(view, QResizeEvent(QSize(900, 720), view.size()))
    assert view.splitter.orientation() == Qt.Horizontal


def test_main_window_artifacts_navigation_integration(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl, store, _adapter = _make_isolated_env(tmp_path, [])
    store.save(
        Artifact(
            id="ART-010",
            request_id="REQ-100",
            type=ExecutionArtifactType.SUMMARY,
            name="Session Summary",
            content="Summary text",
        )
    )
    qs = QSettings(str(tmp_path / "mw.ini"), QSettings.IniFormat)
    win = ShellMainWindow(
        controller=ctrl,
        adapter_mode=AdapterMode.LIVE,
        warm_up_on_start=False,
        settings=qs,
    )
    win.switch_view(ViewMode.ARTIFACTS)
    assert win.artifact_view.artifact_tree.topLevelItemCount() == 1
    assert win.artifact_view.artifact_tree.topLevelItem(0).text(0) == "ART-010"
    win.close()
