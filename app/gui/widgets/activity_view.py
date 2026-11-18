"""Activity View widget showing a clean audit history of operations.

Implements Section 14:
- Chronological list of past requests
- Request correlation IDs
- Plan intent, policy status, and duration
"""

from __future__ import annotations

from app.core.history import describe_record

from datetime import datetime, timezone
from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord
from app.gui.theme import Theme


class ActivityCard(QFrame):
    """Card summarizing a single past execution trace."""

    def __init__(self, record: ExecutionRecord, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.record = record
        self.setObjectName("ContentCard")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        # Header
        hdr_layout = QHBoxLayout()
        time_str = datetime.fromtimestamp(self.record.timestamp, tz=timezone.utc).strftime("%H:%M:%S")
        time_lbl = QLabel(time_str)
        time_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        hdr_layout.addWidget(time_lbl)

        req_lbl = QLabel(self.record.request_id)
        req_lbl.setStyleSheet(f"color: {Theme.ACCENT_PRIMARY}; font-size: 11px; font-weight: 700;")
        hdr_layout.addWidget(req_lbl)

        hdr_layout.addStretch()

        latency = (self.record.timings.get("total") or 0.0) if self.record.timings else 0.0
        lat_lbl = QLabel(f"{latency:.1f} ms")
        lat_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        hdr_layout.addWidget(lat_lbl)
        layout.addLayout(hdr_layout)

        # Query
        query_lbl = QLabel(f'"{self.record.raw_message}"')
        query_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-weight: 600; font-size: 12px;")
        layout.addWidget(query_lbl)

        # Execution meta
        tool_name = "LLM Chat"
        if self.record.plan:
            tool_name = getattr(self.record.plan, "tool", "LLM Chat")

        facts = describe_record(self.record)
        policy_text = facts["policy"]
        tool_name = facts["tool"]

        details = (
            f"Outcome: <b>{facts['icon']} {facts['label']}</b> · "
            f"Tool: <code>{tool_name}</code> · Policy: <b>{policy_text}</b>"
        )
        det_lbl = QLabel(details)
        det_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px;")
        layout.addWidget(det_lbl)


class ActivityView(QWidget):
    """View displaying historical execution activity in chronological order."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards: list[QWidget] = []
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        title_lbl = QLabel("Activity Audit Log")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("ChatScroll")

        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(10)

        self.empty_lbl = QLabel("No activity recorded yet in this session.")
        self.empty_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 13px; padding: 40px;")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.list_layout.addWidget(self.empty_lbl)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

    def load_activity(self, records: Sequence[ExecutionRecord]) -> None:
        """Populate activity cards from ExecutionHistory."""
        for card in self._cards:
            self.list_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        if not records:
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        # Show most recent first
        for rec in reversed(records):
            card = ActivityCard(rec, parent=self.container)
            self._cards.append(card)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)
