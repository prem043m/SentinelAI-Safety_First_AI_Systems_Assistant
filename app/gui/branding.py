"""Application branding resource resolution, icon loading, and Windows taskbar identity."""

from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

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
