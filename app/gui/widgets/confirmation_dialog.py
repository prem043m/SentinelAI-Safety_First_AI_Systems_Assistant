"""Confirmation widget for Security Approvals (PendingConfirmation).

Strictly adheres to SentinelAI architecture:
- Displays risk level and pending operation intent.
- User clicking Approve calls gui_controller.approve_confirmation() -> AssistantController.
- User clicking Cancel calls gui_controller.cancel_confirmation() -> AssistantController.
- NEVER directly invokes ToolExecutor or bypasses PolicyEngine.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.gui.theme import Theme


class ConfirmationBanner(QFrame):
    """Inline confirmation banner embedded in conversation stream."""

    approved = Signal()
    cancelled = Signal()

    def __init__(
        self,
        intent: str,
        risk_level: str,
        message: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ApprovalBanner")
        self.intent = intent
        self.risk_level = risk_level
        self.prompt_message = message
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # Header with Security Warning
        hdr_layout = QHBoxLayout()
        hdr_layout.setSpacing(8)

        warn_icon = QLabel("⚠")
        warn_icon.setStyleSheet(f"font-size: 16px; color: {Theme.STATUS_WARNING}; font-weight: bold;")
        hdr_layout.addWidget(warn_icon)

        hdr_title = QLabel("SECURITY APPROVAL REQUIRED")
        hdr_title.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {Theme.STATUS_WARNING}; letter-spacing: 1px;")
        hdr_layout.addWidget(hdr_title)

        hdr_layout.addStretch()

        risk_badge = QLabel(f"RISK: {self.risk_level.upper()}")
        risk_color = Theme.STATUS_ERROR if self.risk_level.upper() in ("HIGH", "CRITICAL") else Theme.STATUS_WARNING
        risk_badge.setStyleSheet(
            f"background-color: {Theme.BG_CARD}; color: {risk_color}; border: 1px solid {risk_color}; border-radius: 4px; padding: 2px 8px; font-size: 10px; font-weight: 700;"
        )
        hdr_layout.addWidget(risk_badge)
        layout.addLayout(hdr_layout)

        # Operation details
        op_lbl = QLabel(f"<b>Requested Action:</b> {self.intent}")
        op_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 13px;")
        layout.addWidget(op_lbl)

        desc_lbl = QLabel(self._format_details_text(self.prompt_message))
        desc_lbl.setTextFormat(Qt.PlainText)
        desc_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px;")
        desc_lbl.setWordWrap(True)
        layout.addWidget(desc_lbl)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_layout.addWidget(self.cancel_btn)

        self.approve_btn = QPushButton("Approve & Continue")
        self.approve_btn.setObjectName("PrimaryButton")
        self.approve_btn.setStyleSheet(f"background-color: {Theme.STATUS_WARNING}; color: #000000; font-weight: 700;")
        self.approve_btn.clicked.connect(self._on_approve)
        btn_layout.addWidget(self.approve_btn)

        layout.addLayout(btn_layout)

    @staticmethod
    def _format_details_text(raw_message: str) -> str:
        lines = (raw_message or "").splitlines()
        cleaned = [line for line in lines if line.strip().lower() != "continue? [yes/no]"]
        text = "\n".join(cleaned).strip()
        if not text:
            return "SentinelAI policy requires explicit user confirmation before this tool operation can be executed."
        return text

    def _on_approve(self) -> None:
        self.approve_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.approved.emit()

    def _on_cancel(self) -> None:
        self.approve_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.cancelled.emit()
