"""Automations screen honestly distinguishing available vs planned functionality."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.gui.adapters.ports import AutomationAdapter
from app.gui.components import EmptyStateWidget, SentinelBadge, SentinelCard
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Spacing, TypeScale


class AutomationsView(QWidget):
    """Displays scheduled/triggered automations status honestly without fake controls."""

    def __init__(self, adapter: AutomationAdapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        layout.setSpacing(Spacing.LG)

        title = QLabel("Automations", self)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        layout.addWidget(title)

        reason = (
            self._adapter.unavailable_reason()
            or "Scheduled and event-driven automations are planned for a future phase."
        )
        layout.addWidget(
            EmptyStateWidget(
                "Scheduled Automations Not Yet Active",
                reason,
                icon_name=IconName.AUTOMATIONS,
                parent=self,
            )
        )

        available_card = SentinelCard(
            "Currently Available",
            "Multi-step sequential workflows can be executed interactively from Chat with PolicyEngine approval gates.",
            parent=self,
        )
        available_card.body_layout().addWidget(
            SentinelBadge("INTERACTIVE WORKFLOWS AVAILABLE IN CHAT", tone="info", parent=available_card)
        )
        layout.addWidget(available_card)
        layout.addStretch(1)
