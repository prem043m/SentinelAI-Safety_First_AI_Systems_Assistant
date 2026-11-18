"""Collapsible execution trace and 'Explain What Happened' transparency widgets.

Implements User Recommendations 2 & 5:
- Collapsible latency metrics and correlation ID
- 'Explain what happened' transparency breakdown
"""

from __future__ import annotations

from app.core.history import describe_record

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.config.settings import MODEL_NAME
from app.core.history import ExecutionRecord
from app.gui.theme import Theme


class TraceWidget(QWidget):
    """Collapsible technical trace and 'Explain what happened' panel for assistant responses."""

    def __init__(self, record: ExecutionRecord | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.record = record
        self._is_trace_open = False
        self._is_explain_open = False
        self._init_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(4)

        # ── Compact Summary Bar ─────────────────────────────────────
        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(0, 0, 0, 0)
        bar_layout.setSpacing(8)

        total_latency = 0.0
        req_id = "N/A"
        if self.record and self.record.timings:
            val = self.record.timings.get("total")
            total_latency = float(val) if val is not None and isinstance(val, (int, float)) else 0.0
            req_id = self.record.request_id

        facts = describe_record(self.record) if self.record else {"icon": "…", "label": "Unknown", "kind": "warn", "policy": "Not evaluated", "tool": "none"}
        badge_text = f"{facts['icon']} {facts['label']} · {total_latency:.1f} ms" if total_latency > 0 else f"{facts['icon']} {facts['label']}"
        badge_color = {"ok": Theme.STATUS_ONLINE, "warn": Theme.STATUS_WARNING, "bad": Theme.STATUS_ERROR}[facts["kind"]]
        self.status_badge = QLabel(badge_text)
        self.status_badge.setStyleSheet(f"color: {badge_color}; font-size: 11px; font-weight: 600;")
        bar_layout.addWidget(self.status_badge)

        self.req_label = QLabel(f"ID: {req_id}")
        self.req_label.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        bar_layout.addWidget(self.req_label)

        bar_layout.addStretch()

        # Toggle Buttons
        self.explain_btn = QPushButton("Explain what happened ▾")
        self.explain_btn.setObjectName("SecondaryButton")
        self.explain_btn.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        self.explain_btn.clicked.connect(self._toggle_explain)
        bar_layout.addWidget(self.explain_btn)

        self.trace_btn = QPushButton("Execution Trace ▾")
        self.trace_btn.setObjectName("SecondaryButton")
        self.trace_btn.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        self.trace_btn.clicked.connect(self._toggle_trace)
        bar_layout.addWidget(self.trace_btn)

        main_layout.addWidget(bar)

        # ── Collapsible Section 1: Explain What Happened ────────────
        self.explain_box = QFrame()
        self.explain_box.setObjectName("TraceBox")
        self.explain_box.setVisible(False)
        exp_layout = QVBoxLayout(self.explain_box)
        exp_layout.setContentsMargins(10, 8, 10, 8)
        exp_layout.setSpacing(6)

        intent_val = "Chat conversation"
        policy_val = "LOW risk — Allowed"
        tool_val = "LLM Chat"
        result_val = "Response generated"
        artifact_val = "None"

        if self.record:
            if self.record.plan:
                intent_val = getattr(self.record.plan, "intent", "General request")
                tool_val = getattr(self.record.plan, "tool", "LLM Chat")
            if self.record.policy_decision:
                risk = getattr(self.record.policy_decision, "risk", None)
                risk_str = risk.value if hasattr(risk, "value") else str(risk or "LOW")
                decision = "Allowed" if getattr(self.record.policy_decision, "allowed", False) else "Denied"
                policy_val = f"{risk_str} risk — {decision}"
            if self.record.tool_result:
                msg = getattr(self.record.tool_result, "message", "")
                result_val = f"{len(msg)} chars returned" if msg else "Success"

        exp_layout.addWidget(QLabel(f"<b>Intent:</b> {intent_val}"))
        exp_layout.addWidget(QLabel(f"<b>Policy Engine:</b> {policy_val}"))
        exp_layout.addWidget(QLabel(f"<b>Tool:</b> {tool_val}"))
        exp_layout.addWidget(QLabel(f"<b>Result:</b> {result_val}"))
        exp_layout.addWidget(QLabel(f"<b>Execution:</b> Generated locally by {MODEL_NAME}"))
        main_layout.addWidget(self.explain_box)

        # ── Collapsible Section 2: Technical Execution Trace ────────
        self.trace_box = QFrame()
        self.trace_box.setObjectName("TraceBox")
        self.trace_box.setVisible(False)
        trace_layout = QVBoxLayout(self.trace_box)
        trace_layout.setContentsMargins(10, 8, 10, 8)
        trace_layout.setSpacing(4)

        timings = self.record.timings if self.record and self.record.timings else {}
        def _fmt_t(key: str) -> str:
            v = timings.get(key)
            num = float(v) if v is not None and isinstance(v, (int, float)) else 0.0
            return f"{num:.1f}"

        lines = [
            f"Planning:           {_fmt_t('planning')} ms",
            f"Policy Evaluation:  {_fmt_t('policy_evaluation')} ms",
            f"Tool Execution:     {_fmt_t('tool_execution')} ms",
            f"Context Resolving:  {_fmt_t('ContextResolver')} ms",
            f"LLM First Token:    {_fmt_t('llm_first_token')} ms",
            f"LLM Total Request:  {_fmt_t('llm_request')} ms",
            f"Total Latency:      {_fmt_t('total')} ms",
        ]
        for line in lines:
            lbl = QLabel(line)
            lbl.setStyleSheet(f"font-family: {Theme.MONO_FONT}; font-size: 11px; color: {Theme.TEXT_SECONDARY};")
            trace_layout.addWidget(lbl)

        main_layout.addWidget(self.trace_box)

    def _toggle_explain(self) -> None:
        self._is_explain_open = not self._is_explain_open
        self.explain_box.setVisible(self._is_explain_open)
        self.explain_btn.setText("Explain what happened ▴" if self._is_explain_open else "Explain what happened ▾")

    def _toggle_trace(self) -> None:
        self._is_trace_open = not self._is_trace_open
        self.trace_box.setVisible(self._is_trace_open)
        self.trace_btn.setText("Execution Trace ▴" if self._is_trace_open else "Execution Trace ▾")
