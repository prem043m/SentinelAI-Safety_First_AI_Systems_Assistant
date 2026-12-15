"""Milestone L7b.1 tests: Workspace Explorer, Archon-scoped navigation, persistence, and security."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QApplication, QPushButton

from app.archon.authority import ArchonAuthority
from app.core.chat_store import ChatStore
from app.gui.adapters.live.adapters import LiveWorkspaceAdapter
from app.gui.adapters.ports import FileNodePresentationDTO
from app.gui.controllers.gui_controller import GuiController
from app.gui.screens.workspace_view import WorkspaceView
from app.gui.shell.main_window import ShellMainWindow, ViewMode
from app.gui.adapters import AdapterMode
from app.tools.filesystem.sandbox import SandboxConfig


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _make_isolated_controller(tmp_path: Path, roots: list[Path], *, writable: bool = False) -> tuple[GuiController, ArchonAuthority, QSettings]:
    sandbox_file = tmp_path / "sandbox.json"
    sandbox = SandboxConfig(persistence_path=sandbox_file)
    for r in roots:
        sandbox.add_root(r, readable=True, writable=writable, deletable=False)
    authority = ArchonAuthority(sandbox=sandbox)

    assistant = MagicMock()
    assistant.authority = authority
    assistant.history.list_records.return_value = []
    assistant.executor.registry.get.return_value = MagicMock()

    qs = QSettings(str(tmp_path / "ws_settings.ini"), QSettings.IniFormat)
    chat_db = ChatStore(db_path=tmp_path / "chats.db")
    ctrl = GuiController(controller=assistant, chat_store=chat_db, settings=qs)
    return ctrl, authority, qs


# ---------------------------------------------------------------------------
# 1. Unit & Persistence Tests
# ---------------------------------------------------------------------------


def test_workspace_listing_validation_persistence_and_restart(tmp_path: Path) -> None:
    root_dir = tmp_path / "approved_root"
    sub_dir = root_dir / "src"
    empty_dir = root_dir / "empty_sub"
    sub_dir.mkdir(parents=True)
    empty_dir.mkdir(parents=True)
    sample_file = root_dir / "README.md"
    sample_file.write_bytes(b"# SentinelAI\n")

    ctrl, authority, qs = _make_isolated_controller(tmp_path, [root_dir])
    adapter = LiveWorkspaceAdapter(authority)

    # Initial state: no active workspace
    assert ctrl.get_active_workspace_state()["status"] == "no_workspace"
    assert len(adapter.get_approved_roots()) == 1

    # Lazy single-level listing returns real entries with mtime and size
    entries = adapter.list_directory(str(root_dir))
    names = {e.name: e for e in entries}
    assert set(names.keys()) == {"empty_sub", "src", "README.md"}
    assert names["src"].is_dir is True
    assert names["src"].size_bytes is None
    assert names["README.md"].is_dir is False
    assert names["README.md"].size_bytes == len("# SentinelAI\n")
    assert names["README.md"].modified_ts is not None

    # Empty directory returns empty list cleanly
    assert adapter.list_directory(str(empty_dir)) == []

    # Select subfolder as active workspace -> persisted without expanding roots
    roots_before = ctrl.get_sandbox_roots()
    res = ctrl.set_active_workspace(str(sub_dir))
    assert res.valid is True
    assert res.status == "ready"
    assert Path(res.path) == sub_dir.resolve()
    assert ctrl.get_sandbox_roots() == roots_before

    # Simulate application restart with new GuiController reading same QSettings
    assistant2 = MagicMock()
    assistant2.authority = authority
    assistant2.history.list_records.return_value = []
    fs_tool2 = MagicMock()
    assistant2.executor.registry.get.return_value = fs_tool2
    ctrl2 = GuiController(
        controller=assistant2,
        chat_store=ChatStore(db_path=tmp_path / "chats.db"),
        settings=qs,
    )
    st2 = ctrl2.get_active_workspace_state()
    assert st2["valid"] is True
    assert st2["status"] == "ready"
    assert Path(st2["path"]) == sub_dir.resolve()
    fs_tool2.set_workspace.assert_called_once_with(str(sub_dir.resolve()))

    # Remove the active directory and verify restart surfaces unavailable state without silent fallback
    sub_dir.rmdir()
    assistant3 = MagicMock()
    assistant3.authority = authority
    assistant3.history.list_records.return_value = []
    fs_tool3 = MagicMock()
    assistant3.executor.registry.get.return_value = fs_tool3
    ctrl3 = GuiController(
        controller=assistant3,
        chat_store=ChatStore(db_path=tmp_path / "chats.db"),
        settings=qs,
    )
    st3 = ctrl3.get_active_workspace_state()
    assert st3["valid"] is False
    assert st3["status"] == "not_found"
    assert str(sub_dir.resolve()) in st3["path"]
    fs_tool3.set_workspace.assert_called_once_with(None)


# ---------------------------------------------------------------------------
# 2. Security Tests (Archon boundary, traversal, symlink/junction escapes)
# ---------------------------------------------------------------------------


def test_workspace_security_rejects_traversal_outside_root_and_reparse_escapes(tmp_path: Path) -> None:
    approved = tmp_path / "approved"
    outside = tmp_path / "outside_secret"
    approved.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("top-secret", encoding="utf-8")

    ctrl, authority, _qs = _make_isolated_controller(tmp_path, [approved])
    adapter = LiveWorkspaceAdapter(authority)

    # First set a valid active workspace
    ok = ctrl.set_active_workspace(str(approved))
    assert ok.valid is True

    # 1) .. traversal rejected; previous active workspace preserved
    trav_res = ctrl.set_active_workspace(str(approved / ".." / "outside_secret"))
    assert trav_res.valid is False
    assert trav_res.status == "access_denied"
    assert Path(ctrl.get_active_workspace_state()["path"]) == approved.resolve()

    # 2) Unauthorized absolute path rejected; sandbox roots unchanged
    roots_before = ctrl.get_sandbox_roots()
    abs_res = ctrl.set_active_workspace(str(outside))
    assert abs_res.valid is False
    assert abs_res.status == "access_denied"
    assert ctrl.get_sandbox_roots() == roots_before
    assert Path(ctrl.get_active_workspace_state()["path"]) == approved.resolve()

    # 3) Direct list_directory rejects outside path
    with pytest.raises(PermissionError):
        adapter.list_directory(str(outside))

    # 4) Symlink / junction escape rejected by PathValidator / ArchonAuthority
    escape_link = approved / "escape_link"
    created_symlink = False
    try:
        os.symlink(outside, escape_link, target_is_directory=True)
        created_symlink = True
    except OSError:
        created_symlink = False

    if created_symlink:
        link_res = ctrl.set_active_workspace(str(escape_link))
        assert link_res.valid is False
        assert link_res.status == "access_denied"
        with pytest.raises(PermissionError):
            adapter.list_directory(str(escape_link))
    else:
        # Unprivileged Windows fallback: verify PathValidator reparse-point escape rejection deterministically
        fake_sub = approved / "rep_sub"
        fake_sub.mkdir()
        with patch("app.tools.filesystem.validator._is_reparse_point", return_value=True), patch.object(
            Path, "resolve", autospec=True, side_effect=lambda p, strict=False: outside if p == fake_sub else Path.__dict__["resolve"](p, strict=strict)
        ):
            rep_res = ctrl.set_active_workspace(str(fake_sub))
            assert rep_res.valid is False
            assert rep_res.status == "access_denied"


# ---------------------------------------------------------------------------
# 3. GUI & Navigation Integration Tests
# ---------------------------------------------------------------------------


def test_workspace_view_navigation_breadcrumbs_details_sorting_and_responsive(tmp_path: Path) -> None:
    _ensure_qapp()
    root_dir = tmp_path / "ws_root"
    nested = root_dir / "alpha" / "beta"
    nested.mkdir(parents=True)
    (root_dir / "zeta.txt").write_text("z", encoding="utf-8")
    (nested / "notes.md").write_text("hello", encoding="utf-8")

    ctrl, authority, _qs = _make_isolated_controller(tmp_path, [root_dir])
    adapter = LiveWorkspaceAdapter(authority)

    view = WorkspaceView(adapter, controller=ctrl)
    assert view.empty_state.isHidden() is True
    assert view.status_badge.text() == "NO WORKSPACE"
    assert view.entry_tree.topLevelItemCount() == 2  # alpha, zeta.txt

    # Single-click entry updates Details panel
    first_item = view.entry_tree.topLevelItem(0)
    view.entry_tree.setCurrentItem(first_item)
    assert view.detail_name_lbl.text() == "alpha"
    assert view.detail_open_btn.isEnabled() is True
    assert view.detail_set_active_btn.isEnabled() is True

    # Double-click navigates into alpha -> then into beta
    view._on_entry_activated(first_item, 0)
    assert Path(view._current_path) == root_dir / "alpha"
    beta_item = view.entry_tree.topLevelItem(0)
    view._on_entry_activated(beta_item, 0)
    assert Path(view._current_path) == nested
    assert view.entry_tree.topLevelItemCount() == 1

    # Breadcrumbs contain ws_root, alpha, beta
    crumb_btns = [w for w in view.breadcrumbs_widget.findChildren(QPushButton)]
    assert [b.text() for b in crumb_btns] == ["ws_root", "alpha", "beta"]

    # Activate nested folder as workspace
    res = view.activate_workspace_path(str(nested))
    assert res.valid is True
    assert view.status_badge.text() == "READY"
    assert "beta" in view.active_ws_lbl.text()

    # Unauthorized navigation shows Access Denied banner and preserves active workspace
    assert view.navigate_to(str(tmp_path / "forbidden")) is False
    assert view.state_banner.isHidden() is False
    assert view.status_badge.text() == "ACCESS DENIED"
    assert Path(ctrl.get_active_workspace_state()["path"]) == nested.resolve()

    # Breadcrumb click navigates back to alpha
    crumb_btns = [w for w in view.breadcrumbs_widget.findChildren(QPushButton)]
    crumb_btns[1].click()
    assert Path(view._current_path) == root_dir / "alpha"

    # Navigate up returns to root_dir
    view.navigate_up()
    assert Path(view._current_path) == root_dir

    # Responsive layout switches splitter orientation on narrow width (< 680px)
    view.resize(620, 620)
    QApplication.sendEvent(view, QResizeEvent(QSize(620, 620), view.size()))
    assert view.splitter.orientation() == Qt.Vertical
    view.resize(900, 720)
    QApplication.sendEvent(view, QResizeEvent(QSize(900, 720), view.size()))
    assert view.splitter.orientation() == Qt.Horizontal

    # Manage Roots button triggers configure_roots_requested
    triggered = []
    view.configure_roots_requested.connect(lambda: triggered.append(True))
    view.manage_roots_btn.click()
    assert triggered == [True]


def test_workspace_view_no_roots_empty_state_and_home_sync(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl, authority, _qs = _make_isolated_controller(tmp_path, [])
    adapter = LiveWorkspaceAdapter(authority)
    view = WorkspaceView(adapter, controller=ctrl)
    assert view.empty_state.isHidden() is False
    assert view.body_widget.isHidden() is True

    # Add root via SandboxConfig and refresh -> HomeView & WorkspaceView sync
    new_root = tmp_path / "project_x"
    new_root.mkdir()
    ctrl.add_sandbox_root(new_root)
    view.refresh()
    assert view.empty_state.isHidden() is True
    assert view.body_widget.isHidden() is False
    assert view.state_banner.isHidden() is False
    assert view.status_badge.text() == "EMPTY"
