"""Reusable input primitives for the SentinelAI Design System."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget

from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


class SentinelLineEdit(QLineEdit):
    """Single-line input with dark enterprise styling and focus ring."""

    def __init__(
        self,
        placeholder: str = "",
        *,
        accessible_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if placeholder:
            self.setPlaceholderText(placeholder)
        self.setAccessibleName(accessible_name or placeholder or "Text input")
        self.setStyleSheet(
            f"QLineEdit {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; "
            f"padding: 7px 10px; font-size: {TypeScale.BODY_PX}px; }}"
            f"QLineEdit:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
            f"QLineEdit:disabled {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"color: {ColorTokens.TEXT_MUTED}; border-color: {ColorTokens.BORDER_SUBTLE}; }}"
        )


class SentinelSearchInput(QWidget):
    """Search input container with leading search icon and clear-on-empty behavior."""

    text_changed = Signal(str)
    submitted = Signal(str)

    def __init__(
        self,
        placeholder: str = "Search...",
        *,
        accessible_name: str = "Search",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SentinelSearchInput")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#SentinelSearchInput {{ background-color: {ColorTokens.BG_APP}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(Spacing.SM, 4, Spacing.SM, 4)
        layout.setSpacing(Spacing.SM)

        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(load_svg_icon(IconName.SEARCH, color=ColorTokens.TEXT_MUTED, size=16).pixmap(16, 16))
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(icon_lbl)

        self.line_edit = QLineEdit(self)
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setAccessibleName(accessible_name)
        self.line_edit.setClearButtonEnabled(True)
        self.line_edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {ColorTokens.TEXT_PRIMARY}; "
            f"font-size: {TypeScale.BODY_PX}px; padding: 3px 0px; }}"
        )
        self.line_edit.textChanged.connect(self.text_changed.emit)
        self.line_edit.returnPressed.connect(lambda: self.submitted.emit(self.line_edit.text()))
        layout.addWidget(self.line_edit, 1)

    def text(self) -> str:
        return self.line_edit.text()

    def setText(self, value: str) -> None:
        self.line_edit.setText(value)

    def clear(self) -> None:
        self.line_edit.clear()
