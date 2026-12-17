"""Isolation guard tests verifying no test touches the real ~/.sentinelai or host settings."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

from app.audit.store import default_audit_db_path
from app.config.credentials import get_credential_backend
from app.core.chat_store import default_chat_db_path
from app.core.recovery import default_checkpoints_db_path
from app.tools.filesystem.sandbox import create_default_sandbox
from tests.conftest import INITIAL_REAL_SENTINELAI_SNAPSHOT, REAL_SENTINELAI_DIR, snapshot_dir


def test_all_app_paths_redirected_to_tmp_and_real_sentinelai_untouched(tmp_path: Path) -> None:
    """Fail if any config/data/credential/saved-workspace path points to or modifies real ~/.sentinelai."""
    resolved_tmp = tmp_path.resolve()

    # 1. Data & config paths must resolve inside per-test tmp_path
    for p in (
        Path.home() / ".sentinelai",
        default_chat_db_path(),
        default_audit_db_path(),
        default_checkpoints_db_path(),
        create_default_sandbox()._persistence_path,
    ):
        assert p is not None
        rp = Path(p).resolve()
        assert rp.is_relative_to(resolved_tmp), f"Path escaped tmp_path isolation: {rp}"
        assert not rp.is_relative_to(REAL_SENTINELAI_DIR.resolve()), f"Path pointed at real ~/.sentinelai: {rp}"

    # 2. Saved workspace / QSettings must resolve to per-test IniFormat file, never Windows Registry
    import PySide6.QtCore as _qt_core

    qs = _qt_core.QSettings("SentinelAI", "SentinelAI")
    qs_path = Path(qs.fileName()).resolve()
    assert qs_path.is_relative_to(resolved_tmp), f"QSettings not isolated to tmp_path: {qs_path}"

    # 3. Credential backend must be isolated in-memory
    backend = get_credential_backend()
    assert backend.__class__.__name__ == "_IsolatedInMemoryCredentialBackend"

    # 4. Real ~/.sentinelai directory must not have been modified by any test in this session
    current_snapshot = snapshot_dir(REAL_SENTINELAI_DIR)
    assert current_snapshot == INITIAL_REAL_SENTINELAI_SNAPSHOT, (
        "Real ~/.sentinelai was modified during the test session!"
    )


def test_restore_active_workspace_fails_closed_without_authority(tmp_path: Path) -> None:
    """_restore_active_workspace must fail closed when backend lacks authority."""
    from unittest.mock import MagicMock

    from app.gui.controllers.gui_controller import GuiController

    qs = QSettings("SentinelAI", "SentinelAI")
    qs.setValue(GuiController._KEY_ACTIVE_WORKSPACE, str(tmp_path))
    qs.sync()

    class _NoAuthorityBackend:
        context_manager = MagicMock()
        history = MagicMock()

    ctrl = GuiController(controller=_NoAuthorityBackend(), settings=qs)
    st = ctrl.get_active_workspace_state()
    assert st["valid"] is False
    assert st["status"] == "no_workspace"
    assert st["path"] == ""
