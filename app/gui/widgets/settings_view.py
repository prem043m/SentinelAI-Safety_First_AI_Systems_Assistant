"""Settings and Diagnostics View for Sentinel Command Center.

Implements Section 18:
- Real configuration readouts from app.config.settings
- Policy engine status and version
- Context budget parameters
- Diagnostics and log folder access
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config.settings import (
    MAX_ARTIFACT_CHARS,
    MAX_HISTORY_MESSAGES,
    MAX_TOTAL_CONTEXT_CHARS,
    MAX_WORKFLOW_STEPS,
    MODEL_NAME,
    OLLAMA_URL,
    REQUEST_TIMEOUT,
)
from app.gui.theme import Theme
from app.policy.version import POLICY_VERSION


class SettingsView(QWidget):
    """View displaying active system configuration, security policies, and diagnostics."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        title_lbl = QLabel("System Settings & Diagnostics")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        main_layout.addWidget(title_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("ChatScroll")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        # ── Section 1: AI Model Configuration ───────────────────────
        ai_card = QFrame()
        ai_card.setObjectName("ContentCard")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setSpacing(8)

        ai_hdr = QLabel("<b>AI & Inference Model</b>")
        ai_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.ACCENT_PRIMARY};")
        ai_layout.addWidget(ai_hdr)

        ai_layout.addWidget(QLabel(f"Ollama Endpoint: <code>{OLLAMA_URL}</code>"))
        ai_layout.addWidget(QLabel(f"Default Local Model: <code>{MODEL_NAME}</code>"))
        ai_layout.addWidget(QLabel(f"Request Timeout: <code>{REQUEST_TIMEOUT}s</code>"))
        layout.addWidget(ai_card)

        # ── Section 2: Security & Policy Engine ─────────────────────
        sec_card = QFrame()
        sec_card.setObjectName("ContentCard")
        sec_layout = QVBoxLayout(sec_card)
        sec_layout.setSpacing(8)

        sec_hdr = QLabel("<b>Security & Authorization Engine</b>")
        sec_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.STATUS_ONLINE};")
        sec_layout.addWidget(sec_hdr)

        sec_layout.addWidget(QLabel(f"Policy Engine Status: <b>ACTIVE</b>"))
        sec_layout.addWidget(QLabel(f"Policy Rule Version: <code>v{POLICY_VERSION}</code>"))
        sec_layout.addWidget(QLabel(f"Maximum Workflow Steps: <code>{MAX_WORKFLOW_STEPS}</code>"))
        sec_layout.addWidget(QLabel("Authorization Spine: <i>Strict (PolicyEngine authoritative over all steps)</i>"))
        layout.addWidget(sec_card)

        # ── Section 3: Context Budget ───────────────────────────────
        ctx_card = QFrame()
        ctx_card.setObjectName("ContentCard")
        ctx_layout = QVBoxLayout(ctx_card)
        ctx_layout.setSpacing(8)

        ctx_hdr = QLabel("<b>Context Window Budget</b>")
        ctx_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.TEXT_PRIMARY};")
        ctx_layout.addWidget(ctx_hdr)

        ctx_layout.addWidget(QLabel(f"Max History Messages: <code>{MAX_HISTORY_MESSAGES}</code>"))
        ctx_layout.addWidget(QLabel(f"Max Artifact Characters: <code>{MAX_ARTIFACT_CHARS}</code>"))
        ctx_layout.addWidget(QLabel(f"Total Context Budget: <code>{MAX_TOTAL_CONTEXT_CHARS} characters</code>"))
        layout.addWidget(ctx_card)

        # ── Section 4: Diagnostics & Logging ────────────────────────
        diag_card = QFrame()
        diag_card.setObjectName("ContentCard")
        diag_layout = QVBoxLayout(diag_card)
        diag_layout.setSpacing(10)

        diag_hdr = QLabel("<b>Engineering Diagnostics & Logs</b>")
        diag_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.TEXT_SECONDARY};")
        diag_layout.addWidget(diag_hdr)

        diag_desc = QLabel("Detailed diagnostic traces, correlation IDs, and timings continue to stream to the terminal and to the log files.")
        diag_desc.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        diag_desc.setWordWrap(True)
        diag_layout.addWidget(diag_desc)

        btn_row = QHBoxLayout()
        open_logs_btn = QPushButton("Open Logs Folder")
        open_logs_btn.setObjectName("SecondaryButton")
        open_logs_btn.clicked.connect(self._open_logs_folder)
        btn_row.addWidget(open_logs_btn)
        btn_row.addStretch()
        diag_layout.addLayout(btn_row)

        layout.addWidget(diag_card)
        layout.addStretch()

        scroll.setWidget(container)
        main_layout.addWidget(scroll, 1)

    def _open_logs_folder(self) -> None:
        log_dir = Path("logs").resolve()
        log_dir.mkdir(exist_ok=True)
        os.startfile(str(log_dir))
