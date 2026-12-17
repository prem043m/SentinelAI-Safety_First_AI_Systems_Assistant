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

from app.gui.theme import ColorTokens, Theme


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
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(14, 12, 14, 12)
        self._main_layout.setSpacing(10)

        self.resolved_label = QLabel()
        self.resolved_label.setTextFormat(Qt.PlainText)
        self.resolved_label.setVisible(False)
        self._main_layout.addWidget(self.resolved_label)

        # Header with Security Warning
        self._hdr_widget = QWidget()
        hdr_layout = QHBoxLayout(self._hdr_widget)
        hdr_layout.setContentsMargins(0, 0, 0, 0)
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
        self._main_layout.addWidget(self._hdr_widget)

        # Operation details
        self._op_lbl = QLabel(f"<b>Requested Operation:</b> {self.intent}")
        self._op_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 13px; background: transparent; border: none;")
        self._main_layout.addWidget(self._op_lbl)

        self._reason_lbl = QLabel(
            "Reason: PolicyEngine requires explicit user confirmation before this operation executes. "
            "Approval is bound to this exact request and expires after 300s."
        )
        self._reason_lbl.setWordWrap(True)
        self._reason_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        self._main_layout.addWidget(self._reason_lbl)

        self._desc_lbl = QLabel(self._format_details_text(self.prompt_message))
        self._desc_lbl.setTextFormat(Qt.PlainText)
        self._desc_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;")
        self._desc_lbl.setWordWrap(True)
        self._main_layout.addWidget(self._desc_lbl)

        # Buttons
        self._btn_widget = QWidget()
        self._btn_widget.setStyleSheet("background: transparent; border: none;")
        btn_layout = QHBoxLayout(self._btn_widget)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.cancel_btn = QPushButton("Deny")
        self.cancel_btn.setObjectName("SecondaryButton")
        self.cancel_btn.setAccessibleName("Deny Operation")
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_layout.addWidget(self.cancel_btn)

        self.approve_btn = QPushButton("Approve && Continue")
        self.approve_btn.setObjectName("PrimaryButton")
        self.approve_btn.setAccessibleName("Approve Operation")
        self.approve_btn.setStyleSheet(
            f"background-color: {Theme.STATUS_WARNING}; color: {ColorTokens.BG_APP}; font-weight: 700;"
        )
        self.approve_btn.clicked.connect(self._on_approve)
        btn_layout.addWidget(self.approve_btn)

        self._main_layout.addWidget(self._btn_widget)

    @staticmethod
    def _format_details_text(raw_message: str) -> str:
        lines = (raw_message or "").splitlines()
        cleaned = [line for line in lines if line.strip().lower() != "continue? [yes/no]"]
        text = "\n".join(cleaned).strip()
        if not text:
            return "SentinelAI policy requires explicit user confirmation before this tool operation can be executed."
        return text

    def collapse_as_resolved(self, status_text: str) -> None:
        """Collapse the banner into a compact one-line resolved record."""
        self._hdr_widget.setVisible(False)
        self._op_lbl.setVisible(False)
        self._reason_lbl.setVisible(False)
        self._desc_lbl.setVisible(False)
        self._btn_widget.setVisible(False)
        self.approve_btn.setVisible(False)
        self.cancel_btn.setVisible(False)

        is_approved = status_text.strip().lower().startswith("approved")
        color = Theme.STATUS_ONLINE if is_approved else Theme.TEXT_MUTED
        self.resolved_label.setText(f"{status_text}: {self.intent}")
        self.resolved_label.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 600;")
        self.resolved_label.setVisible(True)
        self._main_layout.setContentsMargins(12, 6, 12, 6)
        self._main_layout.setSpacing(0)

    def _on_approve(self) -> None:
        self.approve_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.approved.emit()

    def _on_cancel(self) -> None:
        self.approve_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.cancelled.emit()
