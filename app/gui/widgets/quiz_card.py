"""Interactive Mercury-themed QuizCard embedded in the SentinelAI ChatArea."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from app.gui.components import SentinelBadge, SentinelButton, SentinelDivider
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale
from app.quiz.models import QuizSession, QuizSessionError


class InteractiveQuizCard(QFrame):
    """Stateful single-select interactive quiz card backed by a QuizSession."""

    start_another_requested = Signal()

    def __init__(self, session: QuizSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session = session
        self.setObjectName("InteractiveQuizCard")
        self.setMaximumWidth(820)
        self.setStyleSheet(
            f"#InteractiveQuizCard {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; "
            f"border-left: 3px solid {ColorTokens.ACCENT_PRIMARY}; "
            f"border-radius: {Radii.CARD}px; }}"
        )
        self._option_group = QButtonGroup(self)
        self._option_buttons: list[QRadioButton] = []
        self._init_ui()
        self._render_current_state()

    def _init_ui(self) -> None:
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(Spacing.LG, Spacing.MD, Spacing.LG, Spacing.MD)
        self._layout.setSpacing(Spacing.SM)

        # Header row: Title + Source badge + Progress badge
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)
        self.title_lbl = QLabel(self._session.title, self)
        self.title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX + 1}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        hdr.addWidget(self.title_lbl, 1)

        src_tag = f"{self._session.source_type.upper()}: {self._session.source_label}"
        self.source_badge = SentinelBadge(src_tag, tone="info", parent=self)
        hdr.addWidget(self.source_badge)

        self.progress_badge = SentinelBadge("", tone="neutral", parent=self)
        hdr.addWidget(self.progress_badge)
        self._layout.addLayout(hdr)

        if self._session.coverage_note:
            note_lbl = QLabel(self._session.coverage_note, self)
            note_lbl.setWordWrap(True)
            note_lbl.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._layout.addWidget(note_lbl)

        self._layout.addWidget(SentinelDivider(parent=self))

        # Body container (question + options OR completion summary)
        self._body = QWidget(self)
        self._body.setStyleSheet("background: transparent; border: none;")
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(Spacing.SM)
        self._layout.addWidget(self._body)

        self.question_lbl = QLabel("", self._body)
        self.question_lbl.setWordWrap(True)
        self.question_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.BODY_PX + 1}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        self._body_layout.addWidget(self.question_lbl)

        self._options_container = QWidget(self._body)
        self._options_container.setStyleSheet("background: transparent; border: none;")
        self._options_layout = QVBoxLayout(self._options_container)
        self._options_layout.setContentsMargins(0, 0, 0, 0)
        self._options_layout.setSpacing(6)
        self._body_layout.addWidget(self._options_container)

        self.feedback_lbl = QLabel("", self._body)
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.setVisible(False)
        self._body_layout.addWidget(self.feedback_lbl)

        # Footer buttons
        footer = QHBoxLayout()
        footer.setSpacing(Spacing.SM)
        footer.addStretch(1)

        self.submit_btn = SentinelButton("Submit Answer", variant="primary", parent=self)
        self.submit_btn.setEnabled(False)
        self.submit_btn.clicked.connect(self._on_submit_answer)
        footer.addWidget(self.submit_btn)

        self.next_btn = SentinelButton("Next Question", variant="primary", parent=self)
        self.next_btn.setVisible(False)
        self.next_btn.clicked.connect(self._on_next_question)
        footer.addWidget(self.next_btn)

        self.restart_btn = SentinelButton(
            "Start Another Quiz",
            variant="secondary",
            icon_name=IconName.REFRESH,
            parent=self,
        )
        self.restart_btn.setVisible(False)
        self.restart_btn.clicked.connect(self.start_another_requested.emit)
        footer.addWidget(self.restart_btn)

        self._layout.addLayout(footer)
        self._option_group.idClicked.connect(lambda _id: self.submit_btn.setEnabled(True))

    def _clear_options(self) -> None:
        for btn in self._option_buttons:
            self._option_group.removeButton(btn)
            self._options_layout.removeWidget(btn)
            btn.deleteLater()
        self._option_buttons.clear()

    def _render_current_state(self) -> None:
        self._clear_options()
        self.feedback_lbl.setVisible(False)
        self.next_btn.setVisible(False)
        self.restart_btn.setVisible(False)

        if self._session.completed:
            self._render_summary()
            return

        q = self._session.current_question
        if q is None:
            self._render_summary()
            return

        self.progress_badge.setText(
            f"Question {self._session.current_index + 1} of {self._session.total_questions}"
        )
        self.question_lbl.setText(q.prompt)
        self.question_lbl.setVisible(True)
        self._options_container.setVisible(True)

        opt_qss = (
            f"QRadioButton {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; "
            f"padding: 8px 12px; font-size: {TypeScale.BODY_PX}px; }}"
            f"QRadioButton:hover {{ border-color: {ColorTokens.ACCENT_PRIMARY}; }}"
            f"QRadioButton:checked {{ border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_ACTIVE}; }}"
        )
        for idx, opt_text in enumerate(q.options):
            rb = QRadioButton(opt_text, self._options_container)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setStyleSheet(opt_qss)
            self._option_group.addButton(rb, idx)
            self._options_layout.addWidget(rb)
            self._option_buttons.append(rb)

        self.submit_btn.setVisible(True)
        self.submit_btn.setEnabled(False)

    def _on_submit_answer(self) -> None:
        q = self._session.current_question
        selected = self._option_group.checkedId()
        if q is None or selected < 0:
            return
        try:
            ev = self._session.submit_answer(q.question_id, selected)
        except QuizSessionError as exc:
            self.feedback_lbl.setText(str(exc))
            self.feedback_lbl.setStyleSheet(
                f"color: {ColorTokens.STATUS_ERROR}; background: transparent; border: none;"
            )
            self.feedback_lbl.setVisible(True)
            return

        for rb in self._option_buttons:
            rb.setEnabled(False)
        self.submit_btn.setVisible(False)

        if ev.is_correct:
            prefix = "✓ Correct"
            color = ColorTokens.STATUS_SUCCESS
            bg = "#052E16"
        else:
            correct_text = q.options[ev.correct_index]
            prefix = f"✕ Incorrect — Correct answer: {correct_text}"
            color = ColorTokens.STATUS_ERROR
            bg = "#241217"

        self.feedback_lbl.setText(f"{prefix}\n{ev.explanation}")
        self.feedback_lbl.setStyleSheet(
            f"background-color: {bg}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {color}; border-left: 3px solid {color}; "
            f"border-radius: {Radii.BUTTON}px; padding: 8px 12px;"
        )
        self.feedback_lbl.setVisible(True)

        is_last = self._session.current_index + 1 >= self._session.total_questions
        self.next_btn.setText("View Final Score" if is_last else "Next Question")
        self.next_btn.setVisible(True)

    def _on_next_question(self) -> None:
        self._session.next_question()
        self._render_current_state()

    def _render_summary(self) -> None:
        summary = self._session.score_summary()
        self.progress_badge.setText("Completed")
        self._options_container.setVisible(False)
        self.submit_btn.setVisible(False)
        self.next_btn.setVisible(False)

        self.question_lbl.setText(
            f"Final Score: {summary.correct_count} / {summary.total_count} ({summary.percentage}%)"
        )
        self.feedback_lbl.setText(
            f"{summary.performance_label} — {summary.title} ({summary.source_label})"
        )
        self.feedback_lbl.setStyleSheet(
            f"background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_ACTIVE}; "
            f"border: 1px solid {ColorTokens.ACCENT_PRIMARY}; border-radius: {Radii.BUTTON}px; "
            f"padding: 10px 14px; font-weight: 600;"
        )
        self.feedback_lbl.setVisible(True)
        self.restart_btn.setVisible(True)
