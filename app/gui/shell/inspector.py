"""Contextual Right Inspector panel for the SentinelAI four-layer shell."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.gui.components import SentinelButton, SentinelCard, SentinelDivider
from app.gui.icons import IconName
from app.gui.state import ViewMode
from app.gui.theme import ColorTokens, Spacing, TypeScale

_INSPECTOR_CONTEXT_COPY: dict[ViewMode, tuple[str, str]] = {
    ViewMode.HOME: (
        "Workspace Overview",
        "Shows active workspace roots, local model readiness, and recent activity summaries.",
    ),
    ViewMode.WORKSPACE: (
        "Selected File Details",
        "Select a file inside an approved folder to inspect its size, path, and access scope (Read-only / Read-Write).",
    ),
    ViewMode.CHAT: (
        "Request & Execution Trace",
        "Displays current request details, step-by-step execution trace, and attached context.",
    ),
    ViewMode.CAPABILITIES: (
        "Capability Permissions",
        "Select a capability to view required permissions, availability status, and configuration.",
    ),
    ViewMode.AUTOMATIONS: (
        "Automation Details",
        "Saved recipes, triggers, and schedules arrive in Phase 5.",
    ),
    ViewMode.ACTIVITY: (
        "Execution Timeline",
        "Select an execution row to inspect step timings and permission decisions.",
    ),
    ViewMode.ARTIFACTS: (
        "Artifact Preview",
        "Select an artifact to view its inline preview, metadata, and originating task.",
    ),
    ViewMode.SETTINGS: (
        "Security & Configuration",
        "Folder permissions and policy controls are enforced by the local security authority.",
    ),
}


class ContextualInspector(QWidget):
    """Collapsible, independently scrollable right-hand contextual inspector."""

    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ContextualInspector")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumWidth(240)
        self.setMaximumWidth(520)
        self.setStyleSheet(
            f"#ContextualInspector {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border-left: 1px solid {ColorTokens.BORDER_SUBTLE}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QWidget(self)
        header.setFixedHeight(42)
        hdr_layout = QHBoxLayout(header)
        hdr_layout.setContentsMargins(Spacing.MD, 0, Spacing.SM, 0)
        hdr_layout.setSpacing(Spacing.SM)

        self.header_title = QLabel("CONTEXT INSPECTOR", header)
        self.header_title.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: 700; letter-spacing: 0.8px; background: transparent; border: none;"
        )
        hdr_layout.addWidget(self.header_title, 1)

        self.close_btn = SentinelButton(
            "",
            variant="ghost",
            icon_name=IconName.CLOSE,
            accessible_name="Close Inspector",
            parent=header,
        )
        self.close_btn.setToolTip("Toggle Inspector (Ctrl+I)")
        self.close_btn.clicked.connect(self.close_requested.emit)
        hdr_layout.addWidget(self.close_btn)
        root.addWidget(header)
        root.addWidget(SentinelDivider(parent=self))

        # Independent Scroll Area
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._content_widget = QWidget()
        self._content_layout = QVBoxLayout(self._content_widget)
        self._content_layout.setContentsMargins(Spacing.MD, Spacing.MD, Spacing.MD, Spacing.MD)
        self._content_layout.setSpacing(Spacing.MD)

        self.context_card = SentinelCard("Request & Execution Trace", "", parent=self._content_widget)
        self._content_layout.addWidget(self.context_card)
        self._content_layout.addStretch(1)

        self.scroll_area.setWidget(self._content_widget)
        root.addWidget(self.scroll_area, 1)

        self.set_context(ViewMode.CHAT)

    def set_context(self, mode: ViewMode, details: str | None = None) -> None:
        title, default_desc = _INSPECTOR_CONTEXT_COPY.get(
            mode,
            ("Context Inspector", "Select an item to inspect details."),
        )
        if self.context_card.title_label is not None:
            self.context_card.title_label.setText(title)
        if self.context_card.subtitle_label is not None:
            self.context_card.subtitle_label.setText(details or default_desc)
        else:
            lbl = QLabel(details or default_desc, self.context_card)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
                f"background: transparent; border: none;"
            )
            self.context_card.subtitle_label = lbl
            self.context_card.body_layout().addWidget(lbl)
