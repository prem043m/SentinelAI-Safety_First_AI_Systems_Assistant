"""Shared pytest configuration and headless Qt fixture for SentinelAI tests."""

from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    """Ensure a singleton offscreen QApplication for GUI tests."""
    existing = QApplication.instance()
    if existing is not None:
        return existing
    return QApplication(sys.argv)
