"""Reusable card, badge, and divider primitives for the SentinelAI Design System."""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale

BadgeTone = Literal["neutral", "info", "success", "warning", "error", "demo"]


class SentinelDivider(QFrame):
    """Subtle 1px horizontal or vertical hairline divider."""

    def __init__(
        self,
        orientation: Qt.Orientation = Qt.Horizontal,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if orientation == Qt.Horizontal:
            self.setFixedHeight(1)
        else:
            self.setFixedWidth(1)
        self.setStyleSheet(f"background-color: {ColorTokens.BORDER_SUBTLE}; border: none;")


class SentinelBadge(QLabel):
    """Compact status pill with 4px corner radius and semantic tone."""

    _TONES: dict[BadgeTone, tuple[str, str, str]] = {
        "neutral": (ColorTokens.BG_ELEVATED, ColorTokens.TEXT_SECONDARY, ColorTokens.BORDER_DEFAULT),
        "info": (ColorTokens.BG_SURFACE, ColorTokens.TEXT_ACTIVE, ColorTokens.ACCENT_PRIMARY),
        "success": ("#052E16", "#86EFAC", "#166534"),
        "warning": ("#451A03", "#FCD34D", "#92400E"),
        "error": ("#450A0A", "#FCA5A5", "#991B1B"),
        "demo": (ColorTokens.BG_ELEVATED, ColorTokens.ACCENT_PRIMARY, ColorTokens.ACCENT_SECONDARY),
    }

    def __init__(
        self,
        text: str,
        *,
        tone: BadgeTone = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._tone: BadgeTone = tone
        self.setAlignment(Qt.AlignCenter)
        self.set_tone(tone)

    @property
    def tone(self) -> BadgeTone:
        return self._tone

    def set_tone(self, tone: BadgeTone) -> None:
        self._tone = tone
        bg, fg, border = self._TONES.get(tone, self._TONES["neutral"])
        self.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            f"border-radius: {Radii.PILL}px; padding: 2px 8px; "
            f"font-size: {TypeScale.CAPTION_PX}px; font-weight: 600;"
        )


class SentinelCard(QFrame):
    """Container card with restrained 1px border and optional title/subtitle header."""

    def __init__(
        self,
        title: str | None = None,
        subtitle: str | None = None,
        *,
        elevated: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SentinelCard")
        bg = ColorTokens.BG_ELEVATED if elevated else ColorTokens.BG_SURFACE
        self.setStyleSheet(
            f"#SentinelCard {{ background-color: {bg}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(Spacing.LG, Spacing.MD, Spacing.LG, Spacing.MD)
        self._layout.setSpacing(Spacing.SM)

        self.title_label: QLabel | None = None
        self.subtitle_label: QLabel | None = None

        if title:
            self.title_label = QLabel(title, self)
            self.title_label.setStyleSheet(
                f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.CARD_TITLE_PX}px; "
                f"font-weight: 600; background: transparent; border: none;"
            )
            self._layout.addWidget(self.title_label)

        if subtitle:
            self.subtitle_label = QLabel(subtitle, self)
            self.subtitle_label.setWordWrap(True)
            self.subtitle_label.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
                f"background: transparent; border: none;"
            )
            self._layout.addWidget(self.subtitle_label)

    def body_layout(self) -> QVBoxLayout:
        return self._layout
