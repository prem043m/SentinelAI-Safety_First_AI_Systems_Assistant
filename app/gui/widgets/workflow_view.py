"""Workflow Visualizer widget.

Implements User Recommendation 3:
- Visual step progression (✓, ●, ○, ■)
- Cooperative [ STOP WORKFLOW ] button
- Truthful step status tracking
"""

from __future__ import annotations

from typing import Any, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.gui.theme import Theme
from app.workflows.workflow_executor import WorkflowResult, WorkflowStepResult, WorkflowStepStatus


class WorkflowStepCard(QFrame):
    """Card representing an individual workflow step."""

    def __init__(self, step: WorkflowStepResult, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ContentCard")
        self._init_ui(step)

    def _init_ui(self, step: WorkflowStepResult) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        # Status icon & color
        status_colors = {
            WorkflowStepStatus.SUCCESS: (Theme.STATUS_ONLINE, "✓"),
            WorkflowStepStatus.BLOCKED: (Theme.ACCENT_PRIMARY, "●"),
            WorkflowStepStatus.WAITING_CONFIRMATION: (Theme.STATUS_WARNING, "⚠"),
            WorkflowStepStatus.FAILED: (Theme.STATUS_ERROR, "✕"),
            WorkflowStepStatus.CANCELLED: (Theme.TEXT_MUTED, "■"),
            WorkflowStepStatus.SKIPPED: (Theme.TEXT_MUTED, "○"),
        }
        color, icon_text = status_colors.get(step.status, (Theme.TEXT_MUTED, "○"))

        icon_lbl = QLabel(icon_text)
        icon_lbl.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: bold;")
        icon_lbl.setFixedWidth(20)
        layout.addWidget(icon_lbl)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)

        title_lbl = QLabel(f"<b>{step.step_id}</b>: {step.intent}")
        title_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 12px;")
        info_layout.addWidget(title_lbl)

        meta_text = f"Tool: <code>{step.tool}</code>"
        if step.reason:
            meta_text += f" · <i>{step.reason}</i>"
        elif step.tool_result and step.tool_result.message:
            meta_text += f" · <i>{step.tool_result.message[:80]}</i>"

        meta_lbl = QLabel(meta_text)
        meta_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px;")
        info_layout.addWidget(meta_lbl)

        layout.addLayout(info_layout, 1)

        status_lbl = QLabel(step.status.value)
        status_lbl.setStyleSheet(
            f"color: {color}; border: 1px solid {color}; border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 600;"
        )
        layout.addWidget(status_lbl)


class WorkflowView(QWidget):
    """View dedicated to visualizing multi-step execution workflows."""

    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards: list[QWidget] = []
        self._active_plan_id: str | None = None
        self._step_results: dict[str, WorkflowStepResult] = {}
        self._init_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        # Header
        hdr_layout = QHBoxLayout()
        title_lbl = QLabel("Workflow Orchestrator")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        hdr_layout.addWidget(title_lbl)

        hdr_layout.addStretch()

        self.stop_btn = QPushButton("Stop Workflow")
        self.stop_btn.setObjectName("StopButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        hdr_layout.addWidget(self.stop_btn)

        main_layout.addLayout(hdr_layout)

        # Steps Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("ChatScroll")

        self.container = QWidget()
        self.steps_layout = QVBoxLayout(self.container)
        self.steps_layout.setContentsMargins(0, 0, 0, 0)
        self.steps_layout.setSpacing(10)

        # Default empty placeholder
        self.empty_lbl = QLabel("No active workflows. Workflows are automatically triggered when complex multi-step goals are requested.")
        self.empty_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 13px; padding: 40px;")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.steps_layout.addWidget(self.empty_lbl)
        self.steps_layout.addStretch()

        self.scroll.setWidget(self.container)
        main_layout.addWidget(self.scroll, 1)

    def clear_workflow(self) -> None:
        """Clear all workflow step cards and show empty state."""
        for card in self._cards:
            self.steps_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()
        self._step_results.clear()
        self._active_plan_id = None
        self.empty_lbl.setVisible(True)
        self.stop_btn.setEnabled(False)

    def update_workflow(self, wf_result: WorkflowResult, is_running: bool = False) -> None:
        """Render workflow steps from a WorkflowResult, preserving prior steps for resumed plans."""
        for card in self._cards:
            self.steps_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        steps = getattr(wf_result, "step_results", [])
        if not steps:
            self._step_results.clear()
            self._active_plan_id = None
            self.empty_lbl.setVisible(True)
            self.stop_btn.setEnabled(False)
            return

        plan_id = getattr(wf_result, "plan_id", None)
        if plan_id != self._active_plan_id:
            self._step_results.clear()
            self._active_plan_id = plan_id

        for step_res in steps:
            self._step_results[step_res.step_id] = step_res

        self.empty_lbl.setVisible(False)
        self.stop_btn.setEnabled(is_running)

        for step_res in self._step_results.values():
            card = WorkflowStepCard(step_res, parent=self.container)
            self._cards.append(card)
            self.steps_layout.insertWidget(self.steps_layout.count() - 1, card)
