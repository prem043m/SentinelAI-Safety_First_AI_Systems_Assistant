"""Application launcher for Sentinel Command Center GUI.

Entry point:
    python -m app.gui.main
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from app.gui.adapters import AdapterMode
from app.gui.branding import (
    APP_USER_MODEL_ID,
    apply_windows_taskbar_icon,
    configure_windows_app_id,
    load_app_icon,
)
from app.gui.shell.main_window import ShellMainWindow as MainWindow
from app.utils.logger import setup_logger


def main() -> None:
    """Initialize logging, Qt application, and launch Sentinel Command Center."""
    # Ensure full terminal and file logging remain active
    logger = setup_logger()
    logger.info("Launching SentinelAI Command Center GUI...")

    # Set Windows taskbar AppUserModelID before creating QApplication or any HWND
    configure_windows_app_id(APP_USER_MODEL_ID)

    app_icon = load_app_icon()

    app = QApplication(sys.argv)
    app.setApplicationName("SentinelAI")
    app.setOrganizationName("SentinelAI")
    app.setDesktopFileName(APP_USER_MODEL_ID)
    app.setWindowIcon(app_icon)

    demo_mode = "--demo" in sys.argv[1:]
    window = MainWindow(adapter_mode=AdapterMode.MOCK if demo_mode else AdapterMode.LIVE)
    window.setWindowIcon(app_icon)
    window.show()
    apply_windows_taskbar_icon(window)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
