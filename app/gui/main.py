"""Application launcher for Sentinel Command Center GUI.

Entry point:
    python -m app.gui.main
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from app.gui.views.main_window import MainWindow
from app.utils.logger import setup_logger


def main() -> None:
    """Initialize logging, Qt application, and launch Sentinel Command Center."""
    # Ensure full terminal and file logging remain active
    logger = setup_logger()
    logger.info("Launching SentinelAI Command Center GUI...")

    app = QApplication(sys.argv)
    app.setApplicationName("SentinelAI Command Center")
    app.setOrganizationName("SentinelAI")

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
