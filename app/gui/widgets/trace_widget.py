"""Unified execution status line and merged Details drawer for Chat request blocks."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord, describe_record
from app.core.lifecycle import ExecutionLifecycleRecord, LifecycleState
from app.gui.components import SentinelBadge, SentinelButton, SentinelDivider
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale

_ACTIVE_LIFECYCLE_STATES = frozenset(
    {
        LifecycleState.PLANNING,
        LifecycleState.VALIDATING,
        LifecycleState.AUTHORIZED,
        LifecycleState.EXECUTING,
        LifecycleState.OBSERVING,
        LifecycleState.RECOVERING,
    }
)
_FAILURE_LIFECYCLE_STATES = frozenset(
    {
        LifecycleState.FAILED,
        LifecycleState.REJECTED,
        LifecycleState.INTERRUPTED,
    }
)


class TraceWidget(QWidget):
    """Single-line muted status + merged Details toggle (timeline & trace) for one request."""

    retry_requested = Signal(str)  # execution_id

    def __init__(
        self,
        record: ExecutionRecord | None = None,
        lifecycle: ExecutionLifecycleRecord | None = None,
        *,
        approval_note: str | None = None,
        details_mode: str = "Auto",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self.lifecycle = lifecycle
        self.approval_note = approval_note
        self._details_mode = details_mode if details_mode in ("Auto", "Always", "Never") else "Auto"
        self._is_details_open = False
        self._user_toggled = False
        self.retry_btn: SentinelButton | None = None
        self._init_ui()
        self._rebuild_content()
        self._apply_auto_expand()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 0)
        main_layout.setSpacing(6)

        # ── One-Line Muted Status Bar ───────────────────────────────
        bar = QWidget(self)
        bar.setStyleSheet("background: transparent; border: none;")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(8)

        self.status_badge = QLabel("", bar)
        self.status_badge.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: 500; background: transparent; border: none;"
        )
        bar_layout.addWidget(self.status_badge)

        self.risk_badge = SentinelBadge("", tone="warning", parent=bar)
        self.risk_badge.setVisible(False)
        bar_layout.addWidget(self.risk_badge)

        self.approval_chip = QLabel("", bar)
        self.approval_chip.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        self.approval_chip.setVisible(False)
        bar_layout.addWidget(self.approval_chip)

        # Hidden correlation label retained for programmatic inspection (Details box shows Request ID)
        req_id = record.request_id if (record := getattr(self, "record", None)) else "N/A"
        self.req_label = QLabel(f"ID: {req_id}", bar)
        self.req_label.setVisible(False)

        bar_layout.addStretch(1)

        self.details_btn = QPushButton("Details ▸", bar)
        self.details_btn.setObjectName("DetailsToggleButton")
        self.details_btn.setCursor(Qt.PointingHandCursor)
        self.details_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {ColorTokens.TEXT_MUTED}; "
            f"border: none; font-size: {TypeScale.CAPTION_PX}px; padding: 2px 4px; }}"
            f"QPushButton:hover {{ color: {ColorTokens.TEXT_ACTIVE}; }}"
        )
        self.details_btn.clicked.connect(self._toggle_details)
        bar_layout.addWidget(self.details_btn)

        main_layout.addWidget(bar)

        # ── Merged Collapsible Details Box (Timeline + Trace) ───────
        self.details_box = QFrame(self)
        self.details_box.setObjectName("TraceBox")
        self.details_box.setVisible(False)
        self.details_box.setStyleSheet(
            f"#TraceBox {{ background-color: {ColorTokens.BG_APP}; "
            f"border: 1px solid {ColorTokens.BORDER_SUBTLE}; border-radius: {Radii.BUTTON}px; }}"
        )
        self._details_layout = QVBoxLayout(self.details_box)
        self._details_layout.setContentsMargins(10, 8, 10, 8)
        self._details_layout.setSpacing(6)
        main_layout.addWidget(self.details_box)

    def set_record(self, record: ExecutionRecord | None) -> None:
        self.record = record
        self._rebuild_content()
        self._apply_auto_expand()

    def attach_lifecycle(self, lifecycle: ExecutionLifecycleRecord) -> None:
        self.lifecycle = lifecycle
        self._rebuild_content()
        self._apply_auto_expand()

    def set_approval_note(self, note: str | None) -> None:
        self.approval_note = note
        self._rebuild_content()

    def set_details_mode(self, mode: str) -> None:
        if mode not in ("Auto", "Always", "Never"):
            return
        self._details_mode = mode
        self._user_toggled = False
        self._apply_auto_expand()

    def should_auto_expand(self) -> bool:
        """Return True when Auto mode should expand Details."""
        if self.lifecycle is not None:
            st = self.lifecycle.state
            if st == LifecycleState.AWAITING_APPROVAL:
                return True
            if st in _FAILURE_LIFECYCLE_STATES or self.lifecycle.failure_category is not None:
                return True
            if st in _ACTIVE_LIFECYCLE_STATES:
                active_steps = [
                    s for s in self.lifecycle.steps if s.state in ("active", "completed", "failed")
                ]
                if len(active_steps) > 1:
                    return True
            return False

        if self.record is not None:
            facts = describe_record(self.record)
            if facts.get("kind") in ("warn", "bad"):
                return True
        return False

    def _apply_auto_expand(self) -> None:
        if self._user_toggled:
            return
        if self._details_mode == "Always":
            expanded = True
        elif self._details_mode == "Never":
            expanded = False
        else:
            expanded = self.should_auto_expand()
        self._set_details_open(expanded)

    def _set_details_open(self, opened: bool) -> None:
        self._is_details_open = opened
        self.details_box.setVisible(opened)
        self.details_btn.setText("Details ▾" if opened else "Details ▸")

    def _toggle_details(self) -> None:
        self._user_toggled = True
        self._set_details_open(not self._is_details_open)

    def _clear_details_layout(self) -> None:
        self.retry_btn = None
        while self._details_layout.count():
            item = self._details_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _rebuild_content(self) -> None:
        self._clear_details_layout()

        # ── 1. One-line muted summary text ──────────────────────────
        status_text = self._build_status_text()
        self.status_badge.setText(status_text)

        # Highlight status only on failure/warning; keep muted on success
        is_error = self._is_failure_state()
        status_color = ColorTokens.STATUS_ERROR if is_error else ColorTokens.TEXT_MUTED
        self.status_badge.setStyleSheet(
            f"color: {status_color}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: {'600' if is_error else '500'}; background: transparent; border: none;"
        )

        # Risk badge ONLY for MEDIUM / HIGH / CRITICAL
        risk_str = self._extract_risk_level()
        if risk_str in ("MEDIUM", "HIGH", "CRITICAL"):
            tone = "error" if risk_str in ("HIGH", "CRITICAL") else "warning"
            self.risk_badge.setText(f"RISK: {risk_str}")
            self.risk_badge.set_tone(tone)
            self.risk_badge.setVisible(True)
        else:
            self.risk_badge.setVisible(False)

        if self.approval_note:
            self.approval_chip.setText(f"· {self.approval_note}")
            self.approval_chip.setVisible(True)
        else:
            self.approval_chip.setVisible(False)

        # ── 2. Details Box: Summary + Timeline + Measured Trace ─────
        if self.approval_note:
            app_lbl = QLabel(f"<b>Approval:</b> {self.approval_note}", self.details_box)
            app_lbl.setWordWrap(True)
            app_lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._details_layout.addWidget(app_lbl)

        if self.lifecycle is not None and (
            self.lifecycle.failure_category is not None or self.lifecycle.failure_explanation
        ):
            cat = self.lifecycle.failure_category.value if self.lifecycle.failure_category else "failure"
            err_lbl = QLabel(f"[{cat}] {self.lifecycle.failure_explanation}", self.details_box)
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._details_layout.addWidget(err_lbl)

        # Summary metadata from real ExecutionRecord / Lifecycle
        summary_lines = self._build_summary_lines()
        for line in summary_lines:
            lbl = QLabel(line, self.details_box)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._details_layout.addWidget(lbl)

        # Lifecycle timeline steps (only measured durations, no fixed template descriptions)
        if self.lifecycle is not None and self.lifecycle.steps:
            self._details_layout.addWidget(SentinelDivider(parent=self.details_box))
            icon_map = {
                "completed": ("✓", ColorTokens.STATUS_SUCCESS),
                "active": ("●", ColorTokens.ACCENT_PRIMARY),
                "failed": ("✕", ColorTokens.STATUS_ERROR),
                "skipped": ("○", ColorTokens.TEXT_MUTED),
                "pending": ("○", ColorTokens.TEXT_MUTED),
            }
            for step in self.lifecycle.steps:
                sym, col = icon_map.get(step.state, ("○", ColorTokens.TEXT_MUTED))
                dur = ""
                if step.started_at is not None and step.completed_at is not None:
                    ms = (step.completed_at - step.started_at) * 1000.0
                    if ms >= 0.05:
                        dur = f" ({ms:.0f} ms)"
                detail = step.error_message or step.result_summary
                txt = (
                    f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur}: {detail}"
                    if detail
                    else f"<span style='color:{col}; font-weight:700;'>{sym}</span> <b>{step.name}</b>{dur}"
                )
                lbl = QLabel(txt, self.details_box)
                lbl.setWordWrap(True)
                lbl.setStyleSheet(
                    f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                    f"background: transparent; border: none;"
                )
                self._details_layout.addWidget(lbl)

        # Measured timings from ExecutionRecord (omit unmeasured / 0 ms)
        timing_lines = self._build_measured_timing_lines()
        if timing_lines:
            self._details_layout.addWidget(SentinelDivider(parent=self.details_box))
            for tline in timing_lines:
                tlbl = QLabel(tline, self.details_box)
                tlbl.setStyleSheet(
                    f"font-family: {Theme.MONO_FONT}; font-size: {TypeScale.CAPTION_PX}px; "
                    f"color: {ColorTokens.TEXT_MUTED}; background: transparent; border: none;"
                )
                self._details_layout.addWidget(tlbl)

        if self.lifecycle is not None and self.lifecycle.is_safe_to_retry:
            self.retry_btn = SentinelButton(
                "Safe Retry",
                variant="secondary",
                icon_name=IconName.REFRESH,
                parent=self.details_box,
            )
            eid = self.lifecycle.execution_id
            self.retry_btn.clicked.connect(lambda _c=False, x=eid: self.retry_requested.emit(x))
            self._details_layout.addWidget(self.retry_btn, alignment=Qt.AlignLeft)

    def _build_status_text(self) -> str:
        total_ms = 0.0
        if self.record and self.record.timings:
            val = self.record.timings.get("total")
            if isinstance(val, (int, float)) and val > 0:
                total_ms = float(val)

        if self.lifecycle is not None:
            st = self.lifecycle.state
            label_map = {
                LifecycleState.SUCCEEDED: "✓ Succeeded",
                LifecycleState.FAILED: "✕ Failed",
                LifecycleState.REJECTED: "✕ Rejected",
                LifecycleState.CANCELLED: "■ Cancelled",
                LifecycleState.AWAITING_APPROVAL: "⏳ Awaiting approval",
                LifecycleState.INTERRUPTED: "⚠ Interrupted",
                LifecycleState.EXECUTING: "● Executing",
                LifecycleState.PLANNING: "● Planning",
            }
            label = label_map.get(st, st.value.replace("_", " ").title())
            if self.lifecycle.intent and self.lifecycle.intent != "chat":
                label = f"{label} · {self.lifecycle.intent}"
            return f"{label} · {total_ms:.1f} ms" if total_ms > 0 else label

        if self.record is not None:
            facts = describe_record(self.record)
            label = f"{facts['icon']} {facts['label']}"
            return f"{label} · {total_ms:.1f} ms" if total_ms > 0 else label

        return "✓ Completed"

    def _is_failure_state(self) -> bool:
        if self.lifecycle is not None:
            return self.lifecycle.state in _FAILURE_LIFECYCLE_STATES
        if self.record is not None:
            return describe_record(self.record).get("kind") == "bad"
        return False

    def _extract_risk_level(self) -> str:
        if self.lifecycle is not None and self.lifecycle.risk_level:
            return self.lifecycle.risk_level.upper()
        if self.record is not None and self.record.policy_decision is not None:
            risk = getattr(self.record.policy_decision, "risk", None)
            val = risk.value if hasattr(risk, "value") else str(risk or "LOW")
            return val.upper()
        return "LOW"

    def _build_summary_lines(self) -> list[str]:
        lines: list[str] = []
        if self.record is not None:
            if self.record.request_id:
                lines.append(f"<b>Request ID:</b> {self.record.request_id}")
            if self.record.plan is not None:
                intent = getattr(self.record.plan, "intent", "")
                tool = getattr(self.record.plan, "tool", "")
                if intent:
                    lines.append(f"<b>Intent:</b> {intent}")
                if tool:
                    lines.append(f"<b>Tool:</b> {tool}")
            if self.record.policy_decision is not None:
                decision = "Allowed" if getattr(self.record.policy_decision, "allowed", False) else "Denied"
                risk = self._extract_risk_level()
                lines.append(f"<b>Policy:</b> {risk} risk — {decision}")
            if self.record.tool_result is not None:
                msg = getattr(self.record.tool_result, "message", "")
                if msg:
                    lines.append(f"<b>Result:</b> {len(msg)} chars returned")
        elif self.lifecycle is not None:
            lines.append(f"<b>Execution ID:</b> {self.lifecycle.execution_id}")
            if self.lifecycle.intent:
                lines.append(f"<b>Intent:</b> {self.lifecycle.intent}")
            if self.lifecycle.tool:
                lines.append(f"<b>Tool:</b> {self.lifecycle.tool}")
            if self.lifecycle.result_summary:
                lines.append(f"<b>Result:</b> {self.lifecycle.result_summary}")
        return lines

    def _build_measured_timing_lines(self) -> list[str]:
        timings = self.record.timings if self.record and self.record.timings else {}
        labels = [
            ("planning", "Planning"),
            ("policy_evaluation", "Policy Evaluation"),
            ("tool_execution", "Tool Execution"),
            ("ContextResolver", "Context Resolving"),
            ("llm_first_token", "LLM First Token"),
            ("llm_request", "LLM Request"),
            ("total", "Total Latency"),
        ]
        out: list[str] = []
        for key, title in labels:
            val = timings.get(key)
            if isinstance(val, (int, float)) and val > 0:
                out.append(f"{title}: {float(val):.1f} ms")
        return out
