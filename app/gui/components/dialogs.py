"""Reusable modal dialog primitive for the SentinelAI Design System."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.gui.components.buttons import SentinelButton
from app.gui.components.cards import SentinelDivider
from app.gui.theme import ColorTokens, Spacing, TypeScale


class SentinelDialog(QDialog):
    """Dark enterprise modal dialog with consistent header, body, and footer actions."""

    def __init__(
        self,
        title: str,
        *,
        confirm_label: str = "Confirm",
        cancel_label: str = "Cancel",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(400)
        self.setStyleSheet(
            f"QDialog {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        root.setSpacing(Spacing.MD)

        title_lbl = QLabel(title, self)
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; font-weight: 600;"
        )
        root.addWidget(title_lbl)
        root.addWidget(SentinelDivider(parent=self))

        self._body_layout = QVBoxLayout()
        self._body_layout.setSpacing(Spacing.SM)
        root.addLayout(self._body_layout, 1)

        root.addWidget(SentinelDivider(parent=self))
        footer = QHBoxLayout()
        footer.addStretch(1)

        self.cancel_btn = SentinelButton(cancel_label, variant="ghost", parent=self)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.confirm_btn = SentinelButton(confirm_label, variant="primary", parent=self)
        self.confirm_btn.clicked.connect(self.accept)
        footer.addWidget(self.confirm_btn)

        root.addLayout(footer)

    def body_layout(self) -> QVBoxLayout:
        return self._body_layout
