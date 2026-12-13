"""Bundled SVG icon loader (Lucide-compatible ISC SVG paths) rendered via QtSvg."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


class IconName:
    HOME = "home"
    WORKSPACE = "workspace"
    CHAT = "chat"
    CAPABILITIES = "capabilities"
    AUTOMATIONS = "automations"
    WORKFLOWS = "workflows"
    ARTIFACTS = "artifacts"
    ACTIVITY = "activity"
    SETTINGS = "settings"
    TRASH = "trash"
    CHEVRON_LEFT = "chevron_left"
    CHEVRON_RIGHT = "chevron_right"
    CHEVRON_DOWN = "chevron_down"
    CHEVRON_UP = "chevron_up"
    REFRESH = "refresh"
    PLUS = "plus"
    FOLDER = "folder"
    ALERT = "alert"
    SEARCH = "search"
    PAPERCLIP = "paperclip"
    SEND = "send"
    STOP = "stop"
    INSPECTOR = "inspector"
    CHECK = "check"
    CLOSE = "close"
    COPY = "copy"
    EXTERNAL_LINK = "external_link"
    SHIELD = "shield"
    CPU = "cpu"
    INFO = "info"
    LOCK = "lock"


_SVG_PATHS: dict[str, str] = {
    IconName.CHAT: (
        '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'
    ),
    IconName.WORKFLOWS: (
        '<rect x="3" y="3" width="6" height="6" rx="1"/>'
        '<rect x="15" y="3" width="6" height="6" rx="1"/>'
        '<rect x="9" y="15" width="6" height="6" rx="1"/>'
        '<path d="M6 9v3a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V9"/>'
        '<path d="M12 12v3"/>'
    ),
    IconName.ARTIFACTS: (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<line x1="16" y1="13" x2="8" y2="13"/>'
        '<line x1="16" y1="17" x2="8" y2="17"/>'
    ),
    IconName.ACTIVITY: (
        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>'
    ),
    IconName.SETTINGS: (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
        'a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09'
        'A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06'
        'a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09'
        'A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06'
        'a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06'
        'a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09'
        'a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    IconName.TRASH: (
        '<polyline points="3 6 5 6 21 6"/>'
        '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
    ),
    IconName.CHEVRON_LEFT: '<polyline points="15 18 9 12 15 6"/>',
    IconName.CHEVRON_RIGHT: '<polyline points="9 18 15 12 9 6"/>',
    IconName.REFRESH: (
        '<polyline points="23 4 23 10 17 10"/>'
        '<polyline points="1 20 1 14 7 14"/>'
        '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>'
    ),
    IconName.PLUS: (
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
    ),
    IconName.FOLDER: (
        '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>'
    ),
    IconName.ALERT: (
        '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
        '<line x1="12" y1="9" x2="12" y2="13"/>'
        '<line x1="12" y1="17" x2="12.01" y2="17"/>'
    ),
    IconName.HOME: (
        '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
        '<polyline points="9 22 9 12 15 12 15 22"/>'
    ),
    IconName.WORKSPACE: (
        '<rect x="3" y="3" width="7" height="7" rx="1"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1"/>'
    ),
    IconName.CAPABILITIES: (
        '<polygon points="12 2 2 7 12 12 22 7 12 2"/>'
        '<polyline points="2 17 12 22 22 17"/>'
        '<polyline points="2 12 12 17 22 12"/>'
    ),
    IconName.AUTOMATIONS: (
        '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>'
    ),
    IconName.CHEVRON_DOWN: '<polyline points="6 9 12 15 18 9"/>',
    IconName.CHEVRON_UP: '<polyline points="18 15 12 9 6 15"/>',
    IconName.SEARCH: (
        '<circle cx="11" cy="11" r="8"/>'
        '<line x1="21" y1="21" x2="16.65" y2="16.65"/>'
    ),
    IconName.PAPERCLIP: (
        '<path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>'
    ),
    IconName.SEND: (
        '<line x1="12" y1="19" x2="12" y2="5"/>'
        '<polyline points="5 12 12 5 19 12"/>'
    ),
    IconName.STOP: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    IconName.INSPECTOR: (
        '<rect x="3" y="3" width="18" height="18" rx="2"/>'
        '<line x1="15" y1="3" x2="15" y2="21"/>'
    ),
    IconName.CHECK: '<polyline points="20 6 9 17 4 12"/>',
    IconName.CLOSE: (
        '<line x1="18" y1="6" x2="6" y2="18"/>'
        '<line x1="6" y1="6" x2="18" y2="18"/>'
    ),
    IconName.COPY: (
        '<rect x="9" y="9" width="13" height="13" rx="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    IconName.EXTERNAL_LINK: (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
        '<polyline points="15 3 21 3 21 9"/>'
        '<line x1="10" y1="14" x2="21" y2="3"/>'
    ),
    IconName.SHIELD: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    IconName.CPU: (
        '<rect x="4" y="4" width="16" height="16" rx="2"/>'
        '<rect x="9" y="9" width="6" height="6"/>'
        '<line x1="9" y1="1" x2="9" y2="4"/>'
        '<line x1="15" y1="1" x2="15" y2="4"/>'
        '<line x1="9" y1="20" x2="9" y2="23"/>'
        '<line x1="15" y1="20" x2="15" y2="23"/>'
        '<line x1="20" y1="9" x2="23" y2="9"/>'
        '<line x1="20" y1="14" x2="23" y2="14"/>'
        '<line x1="1" y1="9" x2="4" y2="9"/>'
        '<line x1="1" y1="14" x2="4" y2="14"/>'
    ),
    IconName.INFO: (
        '<circle cx="12" cy="12" r="10"/>'
        '<line x1="12" y1="16" x2="12" y2="12"/>'
        '<line x1="12" y1="8" x2="12.01" y2="8"/>'
    ),
    IconName.LOCK: (
        '<rect x="3" y="11" width="18" height="11" rx="2"/>'
        '<path d="M7 11V7a5 5 0 0 1 10 0v4"/>'
    ),
}


@lru_cache(maxsize=128)
def _render_svg_pixmap(name: str, color: str, size: int) -> QPixmap:
    inner = _SVG_PATHS.get(name, _SVG_PATHS[IconName.CHAT])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round">{inner}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def load_svg_icon(name: str, color: str = "#cbd5e1", size: int = 16) -> QIcon:
    """Return a crisp QIcon rendered from bundled Lucide SVG paths."""
    return QIcon(_render_svg_pixmap(name, color, size))
