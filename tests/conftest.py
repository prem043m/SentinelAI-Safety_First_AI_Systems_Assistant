"""Shared pytest configuration, per-test data/config isolation, and headless Qt fixture."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import PySide6.QtCore as _qt_core
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import app.config.credentials as _cred_mod
import app.tools.filesystem.sandbox as _sandbox_mod

_REAL_QSETTINGS = QSettings
_ACTIVE_QSETTINGS_DIR: Path | None = None


class _IsolatedQSettings(_REAL_QSETTINGS):
    """Redirect organization/application QSettings calls to a per-test INI file."""

    def __init__(self, *args, **kwargs):
        if _ACTIVE_QSETTINGS_DIR is not None and len(args) >= 2 and isinstance(args[1], str):
            ini_path = _ACTIVE_QSETTINGS_DIR / f"{args[0]}_{args[1]}.ini"
            super().__init__(str(ini_path), _REAL_QSETTINGS.IniFormat)
        elif _ACTIVE_QSETTINGS_DIR is not None and not args and not kwargs:
            ini_path = _ACTIVE_QSETTINGS_DIR / "SentinelAI_default.ini"
            super().__init__(str(ini_path), _REAL_QSETTINGS.IniFormat)
        else:
            super().__init__(*args, **kwargs)


REAL_HOME_DIR: Path = Path.home()
REAL_SENTINELAI_DIR: Path = REAL_HOME_DIR / ".sentinelai"


def snapshot_dir(directory: Path) -> dict[str, int]:
    """Capture relative file paths and mtime_ns under *directory* without modifying it."""
    if not directory.exists():
        return {}
    snap: dict[str, int] = {}
    for entry in sorted(directory.rglob("*")):
        try:
            rel = str(entry.relative_to(directory))
            snap[rel] = entry.stat().st_mtime_ns
        except OSError:
            continue
    return snap


INITIAL_REAL_SENTINELAI_SNAPSHOT: dict[str, int] = snapshot_dir(REAL_SENTINELAI_DIR)


class _IsolatedInMemoryCredentialBackend:
    """Per-test in-memory credential backend preventing real Windows Credential Manager I/O."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def is_supported(self) -> bool:
        return True

    def read(self, target_name: str) -> str | None:
        return self._store.get(target_name)

    def write(self, target_name: str, _username: str, secret: str) -> None:
        self._store[target_name] = secret

    def delete(self, target_name: str) -> bool:
        return self._store.pop(target_name, None) is not None


@pytest.fixture(autouse=True)
def _isolate_sentinelai_test_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect all app config, data, credential, and saved-workspace paths to a per-test tmp dir."""
    fake_home = tmp_path / "home"
    fake_data = fake_home / ".sentinelai"
    fake_qsettings = tmp_path / "qsettings"
    fake_home.mkdir(parents=True, exist_ok=True)
    fake_qsettings.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(_sandbox_mod, "_DEFAULT_PERSISTENCE_DIR", fake_data)

    global _ACTIVE_QSETTINGS_DIR
    _ACTIVE_QSETTINGS_DIR = fake_qsettings
    monkeypatch.setattr(_qt_core, "QSettings", _IsolatedQSettings)
    for mod_name in (
        "app.gui.controllers.gui_controller",
        "app.gui.shell.main_window",
        "app.gui.widgets.settings_view",
        "tests.test_test_isolation",
    ):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "QSettings"):
            monkeypatch.setattr(mod, "QSettings", _IsolatedQSettings)

    prev_backend = _cred_mod.get_credential_backend()
    _cred_mod.set_credential_backend(_IsolatedInMemoryCredentialBackend())
    try:
        yield
    finally:
        _cred_mod.set_credential_backend(prev_backend)
        _ACTIVE_QSETTINGS_DIR = None


@pytest.fixture(scope="session")
def qapp():
    """Ensure a singleton offscreen QApplication for GUI tests."""
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)
