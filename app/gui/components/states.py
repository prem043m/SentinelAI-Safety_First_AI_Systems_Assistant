"""Reusable Empty, Loading Skeleton, and Error state components."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.gui.components.buttons import SentinelButton
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


class EmptyStateWidget(QFrame):
    """Centered empty-state presentation with icon, title, description, and optional CTA."""

    action_triggered = Signal()

    def __init__(
        self,
        title: str,
        description: str,
        *,
        icon_name: str = IconName.INFO,
        action_label: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyStateWidget")
        self.setStyleSheet(
            f"#EmptyStateWidget {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px dashed {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        layout.setSpacing(Spacing.SM)
        layout.setAlignment(Qt.AlignCenter)

        icon_lbl = QLabel(self)
        icon_lbl.setAlignment(Qt.AlignCenter)
        icon_lbl.setPixmap(load_svg_icon(icon_name, color=ColorTokens.TEXT_MUTED, size=24).pixmap(24, 24))
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(icon_lbl)

        title_lbl = QLabel(title, self)
        title_lbl.setAlignment(Qt.AlignCenter)
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        layout.addWidget(title_lbl)

        desc_lbl = QLabel(description, self)
        desc_lbl.setAlignment(Qt.AlignCenter)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(desc_lbl)

        self.action_button: SentinelButton | None = None
        if action_label:
            self.action_button = SentinelButton(action_label, variant="primary", parent=self)
            self.action_button.clicked.connect(self.action_triggered.emit)
            layout.addWidget(self.action_button, alignment=Qt.AlignCenter)


class SkeletonBlock(QFrame):
    """Lightweight static skeleton placeholder block (CPU-friendly, zero heavy blur)."""

    def __init__(
        self,
        height: int = 16,
        *,
        width: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setFixedHeight(height)
        if width is not None:
            self.setFixedWidth(width)
        self.setStyleSheet(
            f"background-color: {ColorTokens.BG_ELEVATED}; border: none; "
            f"border-radius: {Radii.PILL}px;"
        )


class SkeletonCard(QFrame):
    """Composite loading skeleton card with 3 placeholder rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SkeletonCard")
        self.setStyleSheet(
            f"#SkeletonCard {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_SUBTLE}; border-radius: {Radii.CARD}px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.LG, Spacing.MD, Spacing.LG, Spacing.MD)
        layout.setSpacing(Spacing.SM)
        layout.addWidget(SkeletonBlock(14, width=160, parent=self))
        layout.addWidget(SkeletonBlock(12, parent=self))
        layout.addWidget(SkeletonBlock(12, width=220, parent=self))


class ErrorCardWidget(QFrame):
    """Plain-English error presentation card with optional recovery CTA."""

    recovery_requested = Signal()

    def __init__(
        self,
        title: str,
        message: str,
        *,
        action_label: str | None = "Retry",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ErrorCardWidget")
        self.setStyleSheet(
            f"#ErrorCardWidget {{ background-color: #241217; "
            f"border: 1px solid #7F1D1D; border-left: 3px solid {ColorTokens.STATUS_ERROR}; "
            f"border-radius: {Radii.CARD}px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.LG, Spacing.MD, Spacing.LG, Spacing.MD)
        layout.setSpacing(Spacing.SM)

        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(load_svg_icon(IconName.ALERT, color=ColorTokens.STATUS_ERROR, size=18).pixmap(18, 18))
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(icon_lbl)

        title_lbl = QLabel(title, self)
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.CARD_TITLE_PX}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        hdr.addWidget(title_lbl, 1)
        layout.addLayout(hdr)

        msg_lbl = QLabel(message, self)
        msg_lbl.setWordWrap(True)
        msg_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(msg_lbl)

        self.action_button: SentinelButton | None = None
        if action_label:
            self.action_button = SentinelButton(action_label, variant="secondary", parent=self)
            self.action_button.clicked.connect(self.recovery_requested.emit)
            layout.addWidget(self.action_button, alignment=Qt.AlignLeft)
