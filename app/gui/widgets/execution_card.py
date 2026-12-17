"""Mercury-themed ExecutionLifecycleCard with expandable step-by-step timeline (L6)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.lifecycle import ExecutionLifecycleRecord, LifecycleState
from app.gui.components import SentinelBadge, SentinelButton, SentinelDivider
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


class ExecutionLifecycleCard(QFrame):
    """Displays authoritative backend ExecutionLifecycleRecord state, timeline, and safe retry."""

    retry_requested = Signal(str)  # execution_id

    def __init__(self, record: ExecutionLifecycleRecord, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._record = record
        self._timeline_visible = False
        self.setObjectName("ExecutionLifecycleCard")
        self.setStyleSheet(
            f"#ExecutionLifecycleCard {{ background-color: {ColorTokens.BG_ELEVATED}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.MD, Spacing.SM, Spacing.MD, Spacing.SM)
        root.setSpacing(Spacing.XS)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)

        title = self._record.intent or "chat"
        self.title_lbl = QLabel(f"Execution: {title}", self)
        self.title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.BODY_PX}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        hdr.addWidget(self.title_lbl)

        self.id_lbl = QLabel(self._record.execution_id, self)
        self.id_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        hdr.addWidget(self.id_lbl)
        hdr.addStretch(1)

        state_tone = self._state_tone(self._record.state)
        self.state_badge = SentinelBadge(self._record.state.value, tone=state_tone, parent=self)
        hdr.addWidget(self.state_badge)

        risk_upper = (self._record.risk_level or "LOW").upper()
        show_risk = risk_upper in ("MEDIUM", "HIGH", "CRITICAL")
        risk_tone = "error" if risk_upper in ("HIGH", "CRITICAL") else "warning"
        self.risk_badge = SentinelBadge(f"RISK: {risk_upper}", tone=risk_tone, parent=self)
        self.risk_badge.setVisible(show_risk)
        hdr.addWidget(self.risk_badge)
        root.addLayout(hdr)

        # Failure / Recovery info (if applicable)
        if self._record.failure_category is not None or self._record.failure_explanation:
            cat = self._record.failure_category.value if self._record.failure_category else "failure"
            err_lbl = QLabel(f"[{cat}] {self._record.failure_explanation}", self)
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            root.addWidget(err_lbl)

        if self._record.recovery_attempts > 0:
            rec_lbl = QLabel(f"Recovery attempts: {self._record.recovery_attempts}", self)
            rec_lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_ACTIVE}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            root.addWidget(rec_lbl)

        # Actions row
        actions = QHBoxLayout()
        actions.setSpacing(Spacing.SM)
        self.toggle_btn = QPushButton("▸ Execution Timeline", self)
        self.toggle_btn.setCursor(Qt.PointingHandCursor)
        self.toggle_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {ColorTokens.TEXT_SECONDARY}; "
            f"border: none; font-size: {TypeScale.CAPTION_PX}px; text-align: left; padding: 2px 0px; }}"
            f"QPushButton:hover {{ color: {ColorTokens.TEXT_ACTIVE}; }}"
        )
        self.toggle_btn.clicked.connect(self._toggle_timeline)
        actions.addWidget(self.toggle_btn)
        actions.addStretch(1)

        if self._record.is_safe_to_retry:
            self.retry_btn = SentinelButton(
                "Safe Retry",
                variant="secondary",
                icon_name=IconName.REFRESH,
                parent=self,
            )
            eid = self._record.execution_id
            self.retry_btn.clicked.connect(lambda _c=False, x=eid: self.retry_requested.emit(x))
            actions.addWidget(self.retry_btn)
        root.addLayout(actions)

        # Expandable Step-by-Step Timeline
        self.timeline_box = QWidget(self)
        self.timeline_box.setVisible(False)
        self.timeline_box.setStyleSheet("background: transparent; border: none;")
        tl_layout = QVBoxLayout(self.timeline_box)
        tl_layout.setContentsMargins(Spacing.SM, Spacing.XS, 0, Spacing.XS)
        tl_layout.setSpacing(4)
        tl_layout.addWidget(SentinelDivider(parent=self.timeline_box))

        icon_map = {
            "completed": ("✓", ColorTokens.STATUS_SUCCESS),
            "active": ("●", ColorTokens.ACCENT_PRIMARY),
            "failed": ("✕", ColorTokens.STATUS_ERROR),
            "skipped": ("○", ColorTokens.TEXT_MUTED),
            "pending": ("○", ColorTokens.TEXT_MUTED),
        }
        for step in self._record.steps:
            sym, col = icon_map.get(step.state, ("○", ColorTokens.TEXT_MUTED))
            dur = ""
            if step.started_at is not None and step.completed_at is not None:
                ms = (step.completed_at - step.started_at) * 1000.0
                if ms >= 0.05:
                    dur = f" ({ms:.0f} ms)"
            detail = step.error_message or step.result_summary
            text = (
                f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur}: {detail}"
                if detail
                else f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur}"
            )
            lbl = QLabel(text, self.timeline_box)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            tl_layout.addWidget(lbl)

        root.addWidget(self.timeline_box)

    @staticmethod
    def _state_tone(state: LifecycleState) -> str:
        if state == LifecycleState.SUCCEEDED:
            return "success"
        if state in (LifecycleState.FAILED, LifecycleState.REJECTED):
            return "error"
        if state in (LifecycleState.AWAITING_APPROVAL, LifecycleState.INTERRUPTED, LifecycleState.PAUSED, LifecycleState.CANCELLED):
            return "warning"
        return "info"

    def _toggle_timeline(self) -> None:
        self._timeline_visible = not self._timeline_visible
        self.timeline_box.setVisible(self._timeline_visible)
        self.toggle_btn.setText("▾ Execution Timeline" if self._timeline_visible else "▸ Execution Timeline")
