"""Top Bar widget providing real-time Sentinel Status indicators.

Communicates:
● LOCAL
Ollama       Connected / Offline
Policy       Active (v1.0)
Tools        Ready
Workflow     Idle / Running
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from app.config.settings import MODEL_NAME
from app.gui.theme import Theme


class TopBar(QWidget):
    """Header bar with branding and real-time security & system status indicators."""

    refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(14)

        # ── Branding ───────────────────────────────────────────────
        title_box = QWidget()
        title_layout = QHBoxLayout(title_box)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(8)

        brand_badge = QLabel("SENTINEL")
        brand_badge.setStyleSheet(
            f"font-size: 13px; font-weight: 800; letter-spacing: 1.5px; color: {Theme.ACCENT_PRIMARY};"
        )
        title_layout.addWidget(brand_badge)

        sub_badge = QLabel("COMMAND CENTER")
        sub_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 600; letter-spacing: 1px; color: {Theme.TEXT_SECONDARY};"
        )
        title_layout.addWidget(sub_badge)
        layout.addWidget(title_box)

        layout.addStretch()

        # ── Status Indicators ───────────────────────────────────────
        # 1. Local-Only Privacy Badge
        self.local_badge = QLabel("● LOCAL")
        self.local_badge.setObjectName("StatusPill")
        self.local_badge.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.STATUS_ONLINE}; border: 1px solid #065f46; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 600;"
        )
        self.local_badge.setToolTip("All computation, planning, and inference runs locally. Zero telemetry/cloud.")
        layout.addWidget(self.local_badge)

        # 2. Ollama Status
        self.ollama_status = QLabel(f"● Ollama: {MODEL_NAME}")
        self.ollama_status.setObjectName("StatusPill")
        self.ollama_status.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.TEXT_SECONDARY}; border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
        )
        layout.addWidget(self.ollama_status)

        # 3. Policy Engine Status
        self.policy_status = QLabel("Policy: Active")
        self.policy_status.setObjectName("StatusPill")
        self.policy_status.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.STATUS_ONLINE}; border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
        )
        layout.addWidget(self.policy_status)

        # 4. Tools Status
        self.tools_status = QLabel("Tools: Ready")
        self.tools_status.setObjectName("StatusPill")
        self.tools_status.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.TEXT_SECONDARY}; border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
        )
        layout.addWidget(self.tools_status)

        # 5. Workflow Status
        self.workflow_status = QLabel("Workflow: Idle")
        self.workflow_status.setObjectName("StatusPill")
        self.workflow_status.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.TEXT_MUTED}; border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
        )
        layout.addWidget(self.workflow_status)

        # Refresh Button
        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setObjectName("SecondaryButton")
        self.refresh_btn.setToolTip("Check Ollama connection & refresh status")
        self.refresh_btn.setFixedSize(28, 28)
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.refresh_btn)

    def update_status(self, status: dict[str, Any]) -> None:
        """Update top bar indicators from backend status dictionary."""
        connected = status.get("ollama_connected", False)
        model = status.get("model_name", MODEL_NAME)
        if connected:
            self.ollama_status.setText(f"● Ollama: {model}")
            self.ollama_status.setStyleSheet(
                f"background-color: {Theme.BG_CARD}; color: {Theme.STATUS_ONLINE}; border: 1px solid #065f46; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
            )
        else:
            self.ollama_status.setText("○ Ollama: Disconnected")
            self.ollama_status.setStyleSheet(
                f"background-color: {Theme.BG_CARD}; color: {Theme.STATUS_ERROR}; border: 1px solid #7f1d1d; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
            )

        policy_ver = status.get("policy_version", "1.0")
        self.policy_status.setText(f"Policy: Active (v{policy_ver})")

        tools_ready = status.get("tools_ready", 0)
        self.tools_status.setText(f"Tools: {tools_ready} Ready")

        wf = status.get("workflow_status", "Idle")
        self.workflow_status.setText(f"Workflow: {wf}")
        if wf == "Running":
            self.workflow_status.setStyleSheet(
                f"background-color: {Theme.BG_CARD}; color: {Theme.STATUS_PURPLE}; border: 1px solid #6b21a8; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 600;"
            )
        else:
            self.workflow_status.setStyleSheet(
                f"background-color: {Theme.BG_CARD}; color: {Theme.TEXT_MUTED}; border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; padding: 3px 8px; font-size: 11px; font-weight: 500;"
            )
