"""Application branding resource resolution, icon loading, and Windows taskbar identity."""

from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

logger = logging.getLogger("SentinelAI.Branding")

APP_USER_MODEL_ID = "Prem.SentinelAI.Desktop"


def get_branding_dir() -> Path:
    """Return the absolute path to the branding asset directory, independent of CWD."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        frozen_dir = Path(getattr(sys, "_MEIPASS")) / "app" / "gui" / "assets" / "branding"
        if frozen_dir.exists():
            return frozen_dir
    return Path(__file__).resolve().parent / "assets" / "branding"


def get_branding_asset_path(filename: str) -> Path:
    """Resolve a branding asset file path regardless of current working directory."""
    return get_branding_dir() / filename


def load_app_icon() -> QIcon:
    """Load the multi-resolution SentinelAI application icon."""
    for filename in ("sentinelai.ico", "sentinelai-symbol.png", "sentinelai.png", "sentinelai.svg"):
        path = get_branding_asset_path(filename)
        if path.exists():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def load_brand_pixmap(filename: str = "sentinelai-symbol.png", *, height: int | None = None) -> QPixmap:
    """Load a branding asset as a QPixmap, optionally scaled smoothly to a target height."""
    path = get_branding_asset_path(filename)
    if not path.exists():
        return QPixmap()
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return pixmap
    if height is not None and height > 0 and pixmap.height() != height:
        return pixmap.scaledToHeight(height, Qt.SmoothTransformation)
    return pixmap


def configure_windows_app_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Set the Windows AppUserModelID so the taskbar groups SentinelAI under its own icon."""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
        rc = shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        return rc == 0
    except Exception as exc:  # pragma: no cover - defensive on restricted hosts
        logger.debug("Could not set Windows AppUserModelID: %s", exc)
        return False


def apply_windows_taskbar_icon(window: QWidget) -> None:
    """Send native Win32 WM_SETICON messages so the Windows taskbar displays the .ico icon."""
    if sys.platform != "win32":
        return
    ico_path = get_branding_asset_path("sentinelai.ico")
    if not ico_path.exists():
        return
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        hwnd = wintypes.HWND(int(window.winId()))
        ico_str = str(ico_path)

        hicon_small = user32.LoadImageW(None, ico_str, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        hicon_big = user32.LoadImageW(None, ico_str, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)

        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
    except Exception as exc:  # pragma: no cover - defensive on restricted hosts
        logger.debug("Could not apply Windows taskbar icon: %s", exc)
