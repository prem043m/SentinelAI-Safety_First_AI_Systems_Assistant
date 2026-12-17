"""Tests for SentinelAI desktop branding assets, PySide6 icons, and Windows identity."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QApplication

from app.gui.branding import (
    APP_USER_MODEL_ID,
    apply_windows_taskbar_icon,
    configure_windows_app_id,
    get_branding_asset_path,
    load_app_icon,
    load_brand_pixmap,
)


@pytest.fixture(scope="session")
def qapp():
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)


def test_branding_assets_exist_and_have_transparency(qapp) -> None:
    required_assets = (
        "sentinelai.ico",
        "sentinelai.png",
        "sentinelai-symbol.png",
        "sentinelai-app-icon.png",
        "sentinelai-logo-dark.png",
        "sentinelai-logo-light.png",
        "sentinelai-monochrome-white.png",
        "sentinelai-monochrome-black.png",
        "favicon.png",
        "sentinelai.svg",
    )
    for filename in required_assets:
        path = get_branding_asset_path(filename)
        assert path.exists(), f"Missing branding asset: {path}"
        assert path.stat().st_size > 0

    for sym_name in ("sentinelai.png", "sentinelai-symbol.png", "favicon.png"):
        png = QImage(str(get_branding_asset_path(sym_name)))
        assert not png.isNull()
        assert png.hasAlphaChannel()
        # Top-left outer pixel must be transparent (alpha == 0), not a solid rectangle.
        assert png.pixelColor(0, 0).alpha() == 0

    scaled = load_brand_pixmap("sentinelai-symbol.png", height=24)
    assert not scaled.isNull()
    assert scaled.height() == 24


def test_ico_contains_all_required_resolutions(qapp) -> None:
    ico_path = get_branding_asset_path("sentinelai.ico")
    icon = QIcon(str(ico_path))
    assert not icon.isNull()

    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    expected = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    assert expected.issubset(sizes)


def test_resource_paths_independent_of_working_directory(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    ico_path = get_branding_asset_path("sentinelai.ico")
    assert ico_path.is_absolute()
    assert ico_path.exists()
    assert not load_app_icon().isNull()


def test_main_window_receives_branding_icon(qapp) -> None:
    from app.gui.views.main_window import MainWindow

    mock_ctrl = MagicMock()
    window = MainWindow(controller=mock_ctrl)
    try:
        assert not window.windowIcon().isNull()
        assert {(s.width(), s.height()) for s in window.windowIcon().availableSizes()} >= {
            (16, 16),
            (32, 32),
            (256, 256),
        }
    finally:
        window.close()


def test_entry_point_configures_app_identity_and_windows_app_id(qapp) -> None:
    from app.gui import main as gui_main

    if sys.platform == "win32":
        assert configure_windows_app_id(APP_USER_MODEL_ID) is True

    mock_window = MagicMock()
    with (
        patch.object(gui_main, "configure_windows_app_id") as mock_set_id,
        patch.object(gui_main, "apply_windows_taskbar_icon") as mock_taskbar_icon,
        patch.object(gui_main, "QApplication", return_value=qapp),
        patch.object(gui_main, "MainWindow", return_value=mock_window),
        patch.object(qapp, "exec", return_value=0),
        patch.object(sys, "exit") as mock_exit,
    ):
        gui_main.main()

    mock_set_id.assert_called_once_with(APP_USER_MODEL_ID)
    assert qapp.applicationName() == "SentinelAI"
    assert not qapp.windowIcon().isNull()
    mock_window.setWindowIcon.assert_called_once()
    mock_window.show.assert_called_once()
    mock_taskbar_icon.assert_called_once_with(mock_window)
    mock_exit.assert_called_once_with(0)


def test_apply_windows_taskbar_icon_on_widget(qapp) -> None:
    from PySide6.QtWidgets import QWidget

    widget = QWidget()
    widget.show()
    try:
        apply_windows_taskbar_icon(widget)
    finally:
        widget.close()
