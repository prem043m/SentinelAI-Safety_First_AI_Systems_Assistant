"""Read-only Activity & Execution History view with L6 lifecycle timeline and AuditStore correlation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.config.env import redact_secrets
from app.core.history import ExecutionOutcome, ExecutionRecord, describe_record, normalize_outcome
from app.core.lifecycle import ExecutionLifecycleRecord, LifecycleState
from app.gui.components import SentinelBadge, SentinelButton, SentinelDivider, SentinelSearchInput
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale

if TYPE_CHECKING:
    from app.gui.controllers.gui_controller import GuiController


@dataclass(slots=True)
class _ActivityEntry:
    """Normalized view projection combining ExecutionRecord and optional L6 lifecycle."""

    execution_id: str
    title: str
    status_label: str
    status_key: str  # COMPLETED | FAILED | DENIED | CANCELLED | RUNNING | AWAITING_APPROVAL | INTERRUPTED | RECOVERING
    intent: str
    tool: str
    timestamp: float
    duration_ms: float | None
    summary: str
    risk_level: str
    record: ExecutionRecord | None = None
    lifecycle: ExecutionLifecycleRecord | None = None


def _map_status_from_lifecycle(state: LifecycleState) -> tuple[str, str]:
    mapping = {
        LifecycleState.SUCCEEDED: ("Completed", "COMPLETED"),
        LifecycleState.FAILED: ("Failed", "FAILED"),
        LifecycleState.REJECTED: ("Denied", "DENIED"),
        LifecycleState.CANCELLED: ("Cancelled", "CANCELLED"),
        LifecycleState.AWAITING_APPROVAL: ("Waiting for approval", "AWAITING_APPROVAL"),
        LifecycleState.INTERRUPTED: ("Interrupted", "INTERRUPTED"),
        LifecycleState.RECOVERING: ("Recovering", "RECOVERING"),
        LifecycleState.PLANNING: ("Running", "RUNNING"),
        LifecycleState.VALIDATING: ("Running", "RUNNING"),
        LifecycleState.AUTHORIZED: ("Running", "RUNNING"),
        LifecycleState.EXECUTING: ("Running", "RUNNING"),
        LifecycleState.OBSERVING: ("Running", "RUNNING"),
        LifecycleState.PAUSED: ("Interrupted", "INTERRUPTED"),
    }
    return mapping.get(state, (state.value.title(), "RUNNING"))


def _map_status_from_record(rec: ExecutionRecord) -> tuple[str, str]:
    eff = rec.effective_outcome
    if eff in (ExecutionOutcome.SUCCEEDED, ExecutionOutcome.ANSWERED, ExecutionOutcome.PARTIALLY_SUCCEEDED):
        return "Completed", "COMPLETED"
    if eff == ExecutionOutcome.AWAITING_CONFIRMATION:
        return "Waiting for approval", "AWAITING_APPROVAL"
    if eff == ExecutionOutcome.CANCELLED:
        return "Cancelled", "CANCELLED"
    if eff in (ExecutionOutcome.DENIED, ExecutionOutcome.UNSUPPORTED):
        return "Denied", "DENIED"
    return "Failed", "FAILED"


def _status_badge_tone(status_key: str) -> str:
    if status_key == "COMPLETED":
        return "success"
    if status_key in ("FAILED", "DENIED"):
        return "error"
    if status_key in ("AWAITING_APPROVAL", "INTERRUPTED", "CANCELLED", "RECOVERING"):
        return "warning"
    return "info"


class ActivityCard(QFrame):
    """Selectable summary card for a single execution entry."""

    clicked = Signal(str)

    def __init__(
        self,
        record_or_entry: ExecutionRecord | _ActivityEntry,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if isinstance(record_or_entry, _ActivityEntry):
            self.entry = record_or_entry
            self.record = record_or_entry.record
        else:
            self.record = record_or_entry
            facts = describe_record(record_or_entry)
            st_label, st_key = _map_status_from_record(record_or_entry)
            lat = (
                float(record_or_entry.timings["total"])
                if record_or_entry.timings and isinstance(record_or_entry.timings.get("total"), (int, float))
                else None
            )
            self.entry = _ActivityEntry(
                execution_id=record_or_entry.request_id,
                title=record_or_entry.raw_message,
                status_label=st_label,
                status_key=st_key,
                intent=getattr(record_or_entry.plan, "intent", "") if record_or_entry.plan else "",
                tool=facts["tool"],
                timestamp=float(getattr(record_or_entry, "timestamp", 0.0) or 0.0),
                duration_ms=lat if lat and lat > 0 else None,
                summary=f"{facts['label']} · {facts['policy']}",
                risk_level="LOW",
                record=record_or_entry,
            )
        self._selected = False
        self.setObjectName("ActivityCard")
        self.setCursor(Qt.PointingHandCursor)
        self._init_ui()
        self.set_selected(False)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        ts = self.entry.timestamp
        time_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ts > 0 else "—"
        time_lbl = QLabel(time_str, self)
        time_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        hdr.addWidget(time_lbl)

        req_lbl = QLabel(self.entry.execution_id, self)
        req_lbl.setStyleSheet(f"color: {ColorTokens.ACCENT_PRIMARY}; font-size: 11px; font-weight: 700; background: transparent; border: none;")
        hdr.addWidget(req_lbl)
        hdr.addStretch(1)

        if self.entry.duration_ms is not None:
            lat_lbl = QLabel(f"{self.entry.duration_ms:.1f} ms", self)
            lat_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
            hdr.addWidget(lat_lbl)

        badge = SentinelBadge(self.entry.status_label, tone=_status_badge_tone(self.entry.status_key), parent=self)
        hdr.addWidget(badge)
        layout.addLayout(hdr)

        query_lbl = QLabel(self.entry.title or "(no request text)", self)
        query_lbl.setWordWrap(True)
        query_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-weight: 600; font-size: 12px; background: transparent; border: none;")
        layout.addWidget(query_lbl)

        type_part = self.entry.intent or self.entry.tool or "request"
        meta_lbl = QLabel(f"Type: {type_part} · Tool: {self.entry.tool or 'none'}", self)
        meta_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;")
        layout.addWidget(meta_lbl)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        border = ColorTokens.BORDER_ACTIVE if selected else ColorTokens.BORDER_SUBTLE
        bg = ColorTokens.BG_ELEVATED if selected else ColorTokens.BG_SURFACE
        self.setStyleSheet(
            f"#ActivityCard {{ background-color: {bg}; border: 1px solid {border}; border-radius: {Radii.CARD}px; }}"
        )

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        super().mousePressEvent(event)
        self.clicked.emit(self.entry.execution_id)


class ActivityView(QWidget):
    """Read-only Activity view with filtering, L6 lifecycle timeline, and AuditStore detail panel."""

    refresh_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        controller: GuiController | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._cards: list[ActivityCard] = []
        self._all_records: list[ExecutionRecord] = []
        self._entries: list[_ActivityEntry] = []
        self._selected_execution_id: str | None = None
        self._load_error: str | None = None
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        layout.setSpacing(Spacing.MD)

        # ── Header ──────────────────────────────────────────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Activity & Execution History", self)
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title_lbl)

        self.summary_lbl = QLabel("0 executions recorded", self)
        self.summary_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; background: transparent; border: none;"
        )
        title_col.addWidget(self.summary_lbl)
        hdr.addLayout(title_col, 1)

        self.refresh_btn = SentinelButton("Refresh", variant="secondary", icon_name=IconName.REFRESH, parent=self)
        self.refresh_btn.clicked.connect(self.refresh_from_controller)
        hdr.addWidget(self.refresh_btn)
        layout.addLayout(hdr)

        # ── Filter Bar ──────────────────────────────────────────────
        filter_row = QHBoxLayout()
        filter_row.setSpacing(Spacing.SM)

        self.search_input = SentinelSearchInput("Search ID, request, intent, tool...", parent=self)
        self.search_input.text_changed.connect(self._apply_filters)
        filter_row.addWidget(self.search_input, 1)

        combo_qss = (
            f"QComboBox {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 5px 10px; }}"
        )

        self.outcome_combo = QComboBox(self)
        self.outcome_combo.setAccessibleName("Status Filter")
        self.outcome_combo.addItems(
            [
                "All",
                "Completed",
                "Failed",
                "Denied",
                "Cancelled",
                "Running",
                "Waiting for approval",
                "Interrupted",
                "Recovering",
            ]
        )
        self.outcome_combo.setStyleSheet(combo_qss)
        self.outcome_combo.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.outcome_combo)

        self.type_combo = QComboBox(self)
        self.type_combo.setAccessibleName("Execution Type Filter")
        self.type_combo.addItem("All Types")
        self.type_combo.setStyleSheet(combo_qss)
        self.type_combo.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.type_combo)

        self.date_combo = QComboBox(self)
        self.date_combo.setAccessibleName("Date Filter")
        self.date_combo.addItems(["All Dates", "Today", "Last 7 Days"])
        self.date_combo.setStyleSheet(combo_qss)
        self.date_combo.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.date_combo)

        self.clear_filters_btn = SentinelButton("Clear Filters", variant="secondary", parent=self)
        self.clear_filters_btn.clicked.connect(self.clear_filters)
        filter_row.addWidget(self.clear_filters_btn)
        layout.addLayout(filter_row)

        self.active_filters_lbl = QLabel("", self)
        self.active_filters_lbl.setVisible(False)
        self.active_filters_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_ACTIVE}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(self.active_filters_lbl)

        # ── Master-Detail Splitter ──────────────────────────────────
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)

        self.scroll = QScrollArea(self.splitter)
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("ChatScroll")

        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(8)

        self.empty_lbl = QLabel("No activity recorded yet in this session.", self.container)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: 13px; padding: 32px; background: transparent; border: none;"
        )
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.list_layout.addWidget(self.empty_lbl)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.container)
        self.splitter.addWidget(self.scroll)

        # ── Read-Only Execution Detail Panel ────────────────────────
        self.detail_scroll = QScrollArea(self.splitter)
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self.detail_panel = QFrame(self.detail_scroll)
        self.detail_panel.setObjectName("ActivityDetailPanel")
        self.detail_panel.setStyleSheet(
            f"#ActivityDetailPanel {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_SUBTLE}; border-radius: {Radii.CARD}px; }}"
        )
        self.detail_layout = QVBoxLayout(self.detail_panel)
        self.detail_layout.setContentsMargins(Spacing.MD, Spacing.MD, Spacing.MD, Spacing.MD)
        self.detail_layout.setSpacing(Spacing.SM)
        self._render_empty_detail("Select an execution to inspect its lifecycle timeline and audit events.")

        self.detail_scroll.setWidget(self.detail_panel)
        self.splitter.addWidget(self.detail_scroll)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        layout.addWidget(self.splitter, 1)

    # ── Data Loading & Controller Refresh ───────────────────────────

    def refresh_from_controller(self) -> None:
        """Pull authoritative ExecutionHistory and L6 checkpoints from GuiController."""
        self.refresh_requested.emit()
        if self._controller is None:
            return
        self._load_error = None
        try:
            records = list(self._controller.get_history_records())
        except Exception as exc:
            self._load_error = f"Could not load execution history: {exc}"
            self._entries = []
            self._apply_filters()
            return
        self.load_activity(records)

    def load_activity(self, records: Sequence[ExecutionRecord]) -> None:
        """Populate activity cards from authoritative ExecutionHistory + optional L6 records."""
        self._load_error = None
        self._all_records = list(records)
        entries: list[_ActivityEntry] = []
        seen_ids: set[str] = set()

        for rec in self._all_records:
            seen_ids.add(rec.request_id)
            facts = describe_record(rec)
            lc = (
                self._controller.get_lifecycle_record(rec.request_id)
                if self._controller is not None and hasattr(self._controller, "get_lifecycle_record")
                else None
            )
            if lc is not None:
                st_label, st_key = _map_status_from_lifecycle(lc.state)
                risk = lc.risk_level
            else:
                st_label, st_key = _map_status_from_record(rec)
                risk = (
                    getattr(getattr(rec.policy_decision, "risk", None), "value", None)
                    or str(getattr(rec.policy_decision, "risk", "LOW") or "LOW")
                ).upper()

            lat = (
                float(rec.timings["total"])
                if rec.timings and isinstance(rec.timings.get("total"), (int, float))
                else None
            )
            intent = (
                (lc.intent if lc and lc.intent else "")
                or (getattr(rec.plan, "intent", "") if rec.plan else "")
            )
            entries.append(
                _ActivityEntry(
                    execution_id=rec.request_id,
                    title=rec.raw_message,
                    status_label=st_label,
                    status_key=st_key,
                    intent=intent,
                    tool=facts["tool"],
                    timestamp=float(getattr(rec, "timestamp", 0.0) or 0.0),
                    duration_ms=lat if lat and lat > 0 else None,
                    summary=f"{facts['label']} · {facts['policy']}",
                    risk_level=risk,
                    record=rec,
                    lifecycle=lc,
                )
            )

        # Include persisted interrupted/incomplete L6 executions not in current session history
        if self._controller is not None and hasattr(self._controller, "get_incomplete_executions"):
            try:
                incomplete = self._controller.get_incomplete_executions()
                if isinstance(incomplete, list):
                    for lc in incomplete:
                        if lc.execution_id in seen_ids:
                            continue
                        seen_ids.add(lc.execution_id)
                        st_label, st_key = _map_status_from_lifecycle(lc.state)
                        entries.append(
                            _ActivityEntry(
                                execution_id=lc.execution_id,
                                title=lc.user_request,
                                status_label=st_label,
                                status_key=st_key,
                                intent=lc.intent,
                                tool=lc.tool or "none",
                                timestamp=float(lc.updated_at or lc.created_at or 0.0),
                                duration_ms=None,
                                summary=lc.failure_explanation or lc.result_summary or lc.state.value,
                                risk_level=lc.risk_level,
                                record=None,
                                lifecycle=lc,
                            )
                        )
            except Exception:
                pass

        self._entries = entries
        self._refresh_type_combo()
        self._apply_filters()

    def _refresh_type_combo(self) -> None:
        current = self.type_combo.currentText()
        types = sorted({e.intent for e in self._entries if e.intent})
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        self.type_combo.addItem("All Types")
        for t in types:
            self.type_combo.addItem(t)
        idx = self.type_combo.findText(current)
        self.type_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.type_combo.blockSignals(False)

    def clear_filters(self) -> None:
        self.search_input.clear()
        self.outcome_combo.setCurrentIndex(0)
        self.type_combo.setCurrentIndex(0)
        self.date_combo.setCurrentIndex(0)
        self._apply_filters()

    def _apply_filters(self, *_args: object) -> None:
        for card in self._cards:
            self.list_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()

        if self._load_error:
            self.empty_lbl.setText(self._load_error)
            self.empty_lbl.setStyleSheet(
                f"color: {ColorTokens.STATUS_ERROR}; font-size: 13px; padding: 32px; background: transparent; border: none;"
            )
            self.empty_lbl.setVisible(True)
            self.summary_lbl.setText("Execution history unavailable")
            return

        query = self.search_input.text().strip().lower()
        status_sel = self.outcome_combo.currentText().strip().upper()
        type_sel = self.type_combo.currentText().strip()
        date_sel = self.date_combo.currentText().strip()

        active_parts: list[str] = []
        if query:
            active_parts.append(f'Search="{query}"')
        if status_sel != "ALL":
            active_parts.append(f"Status={self.outcome_combo.currentText()}")
        if type_sel and type_sel != "All Types":
            active_parts.append(f"Type={type_sel}")
        if date_sel and date_sel != "All Dates":
            active_parts.append(f"Date={date_sel}")

        if active_parts:
            self.active_filters_lbl.setText("Active filters: " + " · ".join(active_parts))
            self.active_filters_lbl.setVisible(True)
        else:
            self.active_filters_lbl.setVisible(False)

        now_dt = datetime.now(tz=timezone.utc)
        today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        week_start = (now_dt - timedelta(days=7)).timestamp()

        status_map = {
            "COMPLETED": "COMPLETED",
            "SUCCEEDED": "COMPLETED",
            "FAILED": "FAILED",
            "DENIED": "DENIED",
            "CANCELLED": "CANCELLED",
            "RUNNING": "RUNNING",
            "WAITING FOR APPROVAL": "AWAITING_APPROVAL",
            "INTERRUPTED": "INTERRUPTED",
            "RECOVERING": "RECOVERING",
        }
        target_status_key = status_map.get(status_sel)

        filtered: list[_ActivityEntry] = []
        for entry in self._entries:
            if target_status_key and entry.status_key != target_status_key:
                continue
            if type_sel and type_sel != "All Types" and entry.intent != type_sel:
                continue
            if date_sel == "Today":
                if entry.timestamp <= 0 or entry.timestamp < today_start:
                    continue
            elif date_sel == "Last 7 Days":
                if entry.timestamp <= 0 or entry.timestamp < week_start:
                    continue
            if query:
                haystack = " ".join(
                    str(v or "")
                    for v in (entry.execution_id, entry.title, entry.intent, entry.tool, entry.status_label, entry.summary)
                ).lower()
                if query not in haystack:
                    continue
            filtered.append(entry)

        self.summary_lbl.setText(f"{len(self._entries)} execution(s) · {len(filtered)} shown")

        if not filtered:
            msg = (
                "No executions match the active filters."
                if self._entries
                else "No activity recorded yet in this session."
            )
            self.empty_lbl.setText(msg)
            self.empty_lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_MUTED}; font-size: 13px; padding: 32px; background: transparent; border: none;"
            )
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        for entry in reversed(filtered):
            card = ActivityCard(entry, parent=self.container)
            card.set_selected(entry.execution_id == self._selected_execution_id)
            card.clicked.connect(self.select_execution)
            self._cards.append(card)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    # ── Selection & Deep Linking ────────────────────────────────────

    def focus_execution(self, execution_id: str) -> bool:
        """Locate *execution_id*, clear obstructing filters if needed, and open its detail panel."""
        if not execution_id:
            self._render_empty_detail("No execution identifier was provided.")
            return False

        # Ensure target is visible even if filters were active
        if not any(c.entry.execution_id == execution_id for c in self._cards):
            self.clear_filters()

        if any(e.execution_id == execution_id for e in self._entries):
            self.select_execution(execution_id)
            return True

        # Fallback: check controller checkpoint store directly
        lc = (
            self._controller.get_lifecycle_record(execution_id)
            if self._controller is not None and hasattr(self._controller, "get_lifecycle_record")
            else None
        )
        if lc is not None:
            st_label, st_key = _map_status_from_lifecycle(lc.state)
            entry = _ActivityEntry(
                execution_id=lc.execution_id,
                title=lc.user_request,
                status_label=st_label,
                status_key=st_key,
                intent=lc.intent,
                tool=lc.tool or "none",
                timestamp=float(lc.updated_at or lc.created_at or 0.0),
                duration_ms=None,
                summary=lc.failure_explanation or lc.result_summary or lc.state.value,
                risk_level=lc.risk_level,
                record=None,
                lifecycle=lc,
            )
            self._entries.append(entry)
            self._apply_filters()
            self.select_execution(execution_id)
            return True

        self._selected_execution_id = None
        for card in self._cards:
            card.set_selected(False)
        self._render_empty_detail(
            f"Execution '{execution_id}' could not be found or is no longer accessible."
        )
        return False

    def select_execution(self, execution_id: str) -> None:
        self._selected_execution_id = execution_id
        selected_entry: _ActivityEntry | None = None
        for card in self._cards:
            is_match = card.entry.execution_id == execution_id
            card.set_selected(is_match)
            if is_match:
                selected_entry = card.entry

        if selected_entry is None:
            for e in self._entries:
                if e.execution_id == execution_id:
                    selected_entry = e
                    break

        if selected_entry is None:
            self._render_empty_detail(f"Execution '{execution_id}' is unavailable.")
            return

        self._render_detail_panel(selected_entry)

    # ── Detail Panel Rendering (Read-Only) ──────────────────────────

    def _clear_detail_layout(self) -> None:
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _render_empty_detail(self, message: str) -> None:
        self._clear_detail_layout()
        lbl = QLabel(message, self.detail_panel)
        lbl.setWordWrap(True)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.BODY_PX}px; "
            f"padding: 24px; background: transparent; border: none;"
        )
        self.detail_layout.addWidget(lbl)
        self.detail_layout.addStretch(1)

    def _render_detail_panel(self, entry: _ActivityEntry) -> None:
        self._clear_detail_layout()

        # 1. Identity & Status Header
        hdr = QHBoxLayout()
        id_lbl = QLabel(entry.execution_id, self.detail_panel)
        id_lbl.setStyleSheet(
            f"color: {ColorTokens.ACCENT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        hdr.addWidget(id_lbl)
        hdr.addStretch(1)
        hdr.addWidget(
            SentinelBadge(entry.status_label, tone=_status_badge_tone(entry.status_key), parent=self.detail_panel)
        )
        if entry.risk_level in ("MEDIUM", "HIGH", "CRITICAL"):
            tone = "error" if entry.risk_level in ("HIGH", "CRITICAL") else "warning"
            hdr.addWidget(SentinelBadge(f"RISK: {entry.risk_level}", tone=tone, parent=self.detail_panel))

        hdr_wrap = QWidget(self.detail_panel)
        hdr_wrap.setStyleSheet("background: transparent; border: none;")
        hdr_wrap.setLayout(hdr)
        self.detail_layout.addWidget(hdr_wrap)

        # 2. Task & Metadata
        self._add_detail_line("Request", redact_secrets(entry.title or "(no request text)"))
        if entry.record and entry.record.parent_request_id:
            self._add_detail_line("Parent Request", entry.record.parent_request_id)
        self._add_detail_line("Intent / Type", entry.intent or "Unavailable")
        self._add_detail_line("Tool", entry.tool or "none")

        start_ts = (
            entry.lifecycle.created_at
            if entry.lifecycle is not None
            else entry.timestamp
        )
        if start_ts and start_ts > 0:
            self._add_detail_line(
                "Recorded",
                datetime.fromtimestamp(start_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            )
        if entry.duration_ms is not None:
            self._add_detail_line("Duration", f"{entry.duration_ms:.1f} ms")

        # Result or Failure
        if entry.lifecycle is not None and (entry.lifecycle.failure_category or entry.lifecycle.failure_explanation):
            cat = entry.lifecycle.failure_category.value if entry.lifecycle.failure_category else "failure"
            self._add_detail_line(
                "Failure",
                redact_secrets(f"[{cat}] {entry.lifecycle.failure_explanation}"),
                color=ColorTokens.STATUS_WARNING,
            )
        elif entry.record is not None and entry.record.tool_result is not None:
            msg = redact_secrets(str(getattr(entry.record.tool_result, "message", "") or ""))
            if msg:
                preview = (msg[:300] + "...") if len(msg) > 300 else msg
                self._add_detail_line("Result", preview)
        elif entry.lifecycle is not None and entry.lifecycle.result_summary:
            self._add_detail_line("Result", redact_secrets(entry.lifecycle.result_summary))

        if entry.lifecycle is not None and entry.lifecycle.recovery_attempts > 0:
            self._add_detail_line("Recovery Attempts", str(entry.lifecycle.recovery_attempts))

        # 3. L6 Lifecycle Timeline
        self.detail_layout.addWidget(SentinelDivider(parent=self.detail_panel))
        tl_hdr = QLabel("<b>L6 Lifecycle Timeline</b>", self.detail_panel)
        tl_hdr.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.BODY_PX}px; background: transparent; border: none;")
        self.detail_layout.addWidget(tl_hdr)

        lc = entry.lifecycle
        if lc is None and self._controller is not None and hasattr(self._controller, "get_lifecycle_record"):
            lc = self._controller.get_lifecycle_record(entry.execution_id)

        if lc is not None and lc.steps:
            icon_map = {
                "completed": ("✓", ColorTokens.STATUS_SUCCESS),
                "active": ("●", ColorTokens.ACCENT_PRIMARY),
                "failed": ("✕", ColorTokens.STATUS_ERROR),
                "skipped": ("○", ColorTokens.TEXT_MUTED),
                "pending": ("○", ColorTokens.TEXT_MUTED),
            }
            for step in lc.steps:
                sym, col = icon_map.get(step.state, ("○", ColorTokens.TEXT_MUTED))
                dur = ""
                if step.started_at is not None and step.completed_at is not None:
                    ms = (step.completed_at - step.started_at) * 1000.0
                    if ms >= 0.05:
                        dur = f" ({ms:.0f} ms)"
                detail = redact_secrets(step.error_message or step.result_summary or "")
                txt = (
                    f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur}: {detail}"
                    if detail
                    else f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur} [{step.state}]"
                )
                lbl = QLabel(txt, self.detail_panel)
                lbl.setWordWrap(True)
                lbl.setStyleSheet(
                    f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                    f"background: transparent; border: none;"
                )
                self.detail_layout.addWidget(lbl)
        else:
            self._add_muted_detail("Historical lifecycle events unavailable for this record.")

        # 4. Correlated AuditStore Events
        self.detail_layout.addWidget(SentinelDivider(parent=self.detail_panel))
        au_hdr = QLabel("<b>AuditStore Events</b>", self.detail_panel)
        au_hdr.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.BODY_PX}px; background: transparent; border: none;")
        self.detail_layout.addWidget(au_hdr)

        if self._controller is None or not hasattr(self._controller, "get_audit_events_for_execution"):
            self._add_muted_detail("Audit correlation unavailable in current mode.")
        else:
            try:
                events = self._controller.get_audit_events_for_execution(entry.execution_id)
                if not events:
                    self._add_muted_detail("No correlated audit events found for this execution.")
                else:
                    for ev in events:
                        ts_ev = ev.get("ts", "")
                        out = ev.get("outcome", "")
                        risk = ev.get("risk", "")
                        pver = ev.get("policy_version", "")
                        msg = redact_secrets(str(ev.get("message") or ""))
                        line = f"<b>{out}</b> · Risk: {risk} · Policy v{pver} · {ts_ev}"
                        if msg:
                            line += f"<br/>{msg}"
                        lbl = QLabel(line, self.detail_panel)
                        lbl.setWordWrap(True)
                        lbl.setStyleSheet(
                            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                            f"background: transparent; border: none;"
                        )
                        self.detail_layout.addWidget(lbl)
            except Exception as exc:
                self._add_detail_line("Audit Error", f"Audit information unavailable: {exc}", color=ColorTokens.STATUS_ERROR)

        self.detail_layout.addStretch(1)

    def _add_detail_line(self, key: str, value: str, *, color: str | None = None) -> None:
        lbl = QLabel(f"<b>{key}:</b> {value}", self.detail_panel)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {color or ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        self.detail_layout.addWidget(lbl)

    def _add_muted_detail(self, text: str) -> None:
        lbl = QLabel(text, self.detail_panel)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        self.detail_layout.addWidget(lbl)
