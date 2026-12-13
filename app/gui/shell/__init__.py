"""Four-layer application shell for SentinelAI Desktop."""

from __future__ import annotations

from app.gui.shell.inspector import ContextualInspector
from app.gui.shell.main_window import ShellMainWindow
from app.gui.shell.sidebar import ShellSidebar
from app.gui.shell.status_bar import FooterStatusBar
from app.gui.shell.top_bar import ShellTopBar

__all__ = [
    "ContextualInspector",
    "FooterStatusBar",
    "ShellMainWindow",
    "ShellSidebar",
    "ShellTopBar",
]
