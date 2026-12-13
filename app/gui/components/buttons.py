"""Reusable button primitives for the SentinelAI Design System."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QPushButton, QWidget

from app.gui.icons import load_svg_icon
from app.gui.theme import ColorTokens, Radii, TypeScale

ButtonVariant = Literal["primary", "secondary", "ghost", "danger", "icon"]


class SentinelButton(QPushButton):
    """Consistent button primitive supporting primary, secondary, ghost, danger, and icon variants."""

    def __init__(
        self,
        text: str = "",
        *,
        variant: ButtonVariant = "secondary",
        icon_name: str | None = None,
        accessible_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant: ButtonVariant = variant
        self._icon_name = icon_name
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        elif text:
            self.setAccessibleName(text)
        self.set_variant(variant)

    @property
    def variant(self) -> ButtonVariant:
        return self._variant

    def set_variant(self, variant: ButtonVariant) -> None:
        self._variant = variant
        r = Radii.BUTTON

        if variant == "primary":
            icon_color = ColorTokens.BG_APP
            qss = (
                f"QPushButton {{ background-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.BG_APP}; "
                f"border: 1px solid {ColorTokens.ACCENT_PRIMARY}; border-radius: {r}px; "
                f"padding: 7px 14px; font-size: {TypeScale.BODY_PX}px; font-weight: 700; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.ACCENT_PRIMARY_HOVER}; "
                f"border-color: {ColorTokens.ACCENT_PRIMARY_HOVER}; }}"
                f"QPushButton:disabled {{ background-color: {ColorTokens.BG_ELEVATED}; "
                f"color: {ColorTokens.TEXT_MUTED}; border-color: {ColorTokens.BORDER_SUBTLE}; }}"
                f"QPushButton:focus {{ border: 2px solid {ColorTokens.TEXT_PRIMARY}; }}"
            )
        elif variant == "danger":
            icon_color = "#FFFFFF"
            qss = (
                f"QPushButton {{ background-color: {ColorTokens.STATUS_ERROR}; color: #FFFFFF; "
                f"border: 1px solid {ColorTokens.STATUS_ERROR}; border-radius: {r}px; "
                f"padding: 7px 14px; font-size: {TypeScale.BODY_PX}px; font-weight: 600; }}"
                f"QPushButton:hover {{ background-color: #DC2626; border-color: #DC2626; }}"
                f"QPushButton:disabled {{ background-color: {ColorTokens.BG_ELEVATED}; "
                f"color: {ColorTokens.TEXT_MUTED}; border-color: {ColorTokens.BORDER_SUBTLE}; }}"
                f"QPushButton:focus {{ border: 2px solid {ColorTokens.BORDER_FOCUS}; }}"
            )
        elif variant == "ghost":
            icon_color = ColorTokens.TEXT_SECONDARY
            qss = (
                f"QPushButton {{ background-color: transparent; color: {ColorTokens.TEXT_SECONDARY}; "
                f"border: 1px solid transparent; border-radius: {r}px; "
                f"padding: 6px 10px; font-size: {TypeScale.BODY_PX}px; font-weight: 500; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.BG_ELEVATED}; "
                f"color: {ColorTokens.TEXT_PRIMARY}; }}"
                f"QPushButton:disabled {{ color: {ColorTokens.TEXT_MUTED}; }}"
                f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
            )
        elif variant == "icon":
            icon_color = ColorTokens.TEXT_SECONDARY
            self.setFixedSize(32, 32)
            qss = (
                f"QPushButton {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_SECONDARY}; "
                f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {r}px; padding: 4px; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.BG_ELEVATED}; "
                f"color: {ColorTokens.TEXT_PRIMARY}; border-color: {ColorTokens.TEXT_MUTED}; }}"
                f"QPushButton:disabled {{ color: {ColorTokens.TEXT_MUTED}; "
                f"border-color: {ColorTokens.BORDER_SUBTLE}; }}"
                f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
            )
        else:  # secondary
            icon_color = ColorTokens.TEXT_PRIMARY
            qss = (
                f"QPushButton {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_PRIMARY}; "
                f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {r}px; "
                f"padding: 7px 14px; font-size: {TypeScale.BODY_PX}px; font-weight: 500; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.BG_HOVER}; "
                f"border-color: {ColorTokens.TEXT_MUTED}; }}"
                f"QPushButton:disabled {{ background-color: {ColorTokens.BG_SURFACE}; "
                f"color: {ColorTokens.TEXT_MUTED}; border-color: {ColorTokens.BORDER_SUBTLE}; }}"
                f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
            )

        self.setStyleSheet(qss)
        if self._icon_name:
            self.setIcon(load_svg_icon(self._icon_name, color=icon_color, size=16))
            self.setIconSize(QSize(16, 16))
