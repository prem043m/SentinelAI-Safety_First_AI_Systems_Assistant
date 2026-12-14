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

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from app.config.settings import MODEL_NAME
from app.gui.branding import load_app_icon, load_brand_pixmap
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Theme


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

        icon_lbl = QLabel()
        brand_px = load_brand_pixmap("sentinelai-symbol.png", height=20)
        if brand_px.isNull():
            brand_px = load_app_icon().pixmap(20, 20)
        icon_lbl.setPixmap(brand_px)
        title_layout.addWidget(icon_lbl)

        brand_badge = QLabel(
            f'<span style="color:{ColorTokens.TEXT_SECONDARY};">SENTINEL</span>'
            f'<span style="color:{ColorTokens.TEXT_PRIMARY};">AI</span>'
        )
        brand_badge.setStyleSheet(
            "font-size: 13px; font-weight: 800; letter-spacing: 1.5px; background: transparent;"
        )
        title_layout.addWidget(brand_badge)

        sub_badge = QLabel("COMMAND CENTER")
        sub_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 600; letter-spacing: 1px; color: {Theme.TEXT_MUTED};"
        )
        title_layout.addWidget(sub_badge)
        layout.addWidget(title_box)

        layout.addStretch()

        # ── Simplified Status: Status Dot + Model Chip ──────────────
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(10, 10)
        self.status_dot.setStyleSheet(
            f"background-color: {Theme.TEXT_MUTED}; border-radius: 5px;"
        )
        self.status_dot.setToolTip("Local model connection status")
        layout.addWidget(self.status_dot)

        self.model_chip = QLabel(f"Model: {MODEL_NAME}")
        self.model_chip.setObjectName("StatusPill")
        self.model_chip.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {Theme.TEXT_PRIMARY}; "
            f"border: 1px solid {Theme.BORDER_SUBTLE}; border-radius: 10px; "
            f"padding: 3px 10px; font-size: 11px; font-weight: 600;"
        )
        self.model_chip.setToolTip("All computation and inference run locally on your machine.")
        layout.addWidget(self.model_chip)

        # Hidden compatibility status attributes (kept off primary bar)
        self.local_badge = QLabel("● LOCAL")
        self.local_badge.setVisible(False)
        self.ollama_status = QLabel(f"● Ollama: {MODEL_NAME}")
        self.ollama_status.setVisible(False)
        self.policy_status = QLabel("Policy: Active")
        self.policy_status.setVisible(False)
        self.tools_status = QLabel("Tools: Ready")
        self.tools_status.setVisible(False)
        self.workflow_status = QLabel("Workflow: Idle")
        self.workflow_status.setVisible(False)

        # Refresh Button
        self.refresh_btn = QPushButton()
        self.refresh_btn.setObjectName("SecondaryButton")
        self.refresh_btn.setIcon(load_svg_icon(IconName.REFRESH))
        self.refresh_btn.setIconSize(QSize(14, 14))
        self.refresh_btn.setToolTip("Check Ollama connection & refresh status")
        self.refresh_btn.setFixedSize(28, 28)
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.refresh_btn)

    def update_status(self, status: dict[str, Any]) -> None:
        """Update top bar indicators from backend status dictionary."""
        connected = status.get("ollama_connected", False)
        model = status.get("model_name", MODEL_NAME)
        if connected:
            self.status_dot.setStyleSheet(
                f"background-color: {Theme.STATUS_ONLINE}; border-radius: 5px;"
            )
            self.status_dot.setToolTip(f"Connected locally to {model}")
            self.model_chip.setText(f"{model}")
            self.ollama_status.setText(f"● Ollama: {model}")
        else:
            self.status_dot.setStyleSheet(
                f"background-color: {Theme.STATUS_ERROR}; border-radius: 5px;"
            )
            self.status_dot.setToolTip("Ollama disconnected (check Settings -> Models)")
            self.model_chip.setText(f"{model} (offline)")
            self.ollama_status.setText("○ Ollama: Disconnected")

        policy_ver = status.get("policy_version", "1.0")
        self.policy_status.setText(f"Policy: Active (v{policy_ver})")

        tools_ready = status.get("tools_ready", 0)
        self.tools_status.setText(f"Tools: {tools_ready} Ready")

        wf = status.get("workflow_status", "Idle")
        self.workflow_status.setText(f"Workflow: {wf}")
