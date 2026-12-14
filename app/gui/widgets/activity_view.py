"""Activity View widget showing a clean audit history of operations.

Implements Section 14:
- Chronological list of past requests
- Request correlation IDs
- Plan intent, policy status, and duration
"""

from __future__ import annotations

from app.core.history import ExecutionRecord, describe_record, normalize_outcome

from datetime import datetime, timezone
from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.gui.components import SentinelSearchInput
from app.gui.theme import ColorTokens, Radii, Theme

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
        self._all_records: list[ExecutionRecord] = []
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        title_lbl = QLabel("Activity Audit Log")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        hdr.addWidget(title_lbl)
        hdr.addStretch(1)

        self.search_input = SentinelSearchInput("Filter by request ID, intent, tool...", parent=self)
        self.search_input.text_changed.connect(self._apply_filters)
        hdr.addWidget(self.search_input)

        self.outcome_combo = QComboBox(self)
        self.outcome_combo.addItems(["All", "Succeeded", "Failed", "Denied", "Cancelled"])
        self.outcome_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 5px 10px; }}"
        )
        self.outcome_combo.currentIndexChanged.connect(self._apply_filters)
        hdr.addWidget(self.outcome_combo)
        layout.addLayout(hdr)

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
        self._all_records = list(records)
        self._apply_filters()

    def _apply_filters(self, *_args: object) -> None:
        for card in self._cards:
            self.list_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        query = self.search_input.text().strip().lower()
        selected_outcome = self.outcome_combo.currentText().upper()

        filtered: list[ExecutionRecord] = []
        for rec in self._all_records:
            norm = normalize_outcome(rec.outcome).value
            if selected_outcome == "SUCCEEDED" and norm != "SUCCESS":
                continue
            elif selected_outcome == "FAILED" and norm != "FAILED":
                continue
            elif selected_outcome == "DENIED" and norm != "DENIED":
                continue
            elif selected_outcome == "CANCELLED" and norm != "CANCELLED":
                continue
            if query:
                plan_intent = getattr(rec.plan, "intent", "") if rec.plan is not None else ""
                plan_tool = getattr(rec.plan, "tool", "") if rec.plan is not None else ""
                res_msg = getattr(rec.tool_result, "message", "") if rec.tool_result is not None else ""
                haystack = " ".join(
                    str(v or "")
                    for v in (rec.request_id, rec.raw_message, plan_intent, plan_tool, res_msg, rec.outcome)
                ).lower()
                if query not in haystack:
                    continue
            filtered.append(rec)

        if not filtered:
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        # Show most recent first
        for rec in reversed(filtered):
            card = ActivityCard(rec, parent=self.container)
            self._cards.append(card)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)
