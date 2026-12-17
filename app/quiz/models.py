"""Structured interactive quiz session, question, and evaluation models."""

from __future__ import annotations

from dataclasses import dataclass, field
import uuid


class QuizSessionError(ValueError):
    """Raised on invalid quiz state, duplicate answer, or expired session."""


@dataclass(frozen=True, slots=True)
class QuizQuestion:
    """Immutable single-select quiz question with validated options."""

    question_id: str
    prompt: str
    options: tuple[str, ...]
    correct_index: int
    explanation: str

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("QuizQuestion prompt must be non-empty.")
        if len(self.options) < 2:
            raise ValueError("QuizQuestion must have at least 2 options.")
        if not (0 <= self.correct_index < len(self.options)):
            raise ValueError("QuizQuestion correct_index out of range.")
        if not self.explanation.strip():
            raise ValueError("QuizQuestion explanation must be non-empty.")


@dataclass(frozen=True, slots=True)
class AnswerEvaluation:
    """Result of evaluating one submitted answer for a quiz question."""

    session_id: str
    question_id: str
    selected_index: int
    is_correct: bool
    correct_index: int
    explanation: str


@dataclass(frozen=True, slots=True)
class QuizScoreSummary:
    """Final performance summary for a completed quiz session."""

    session_id: str
    title: str
    source_label: str
    correct_count: int
    total_count: int
    percentage: float
    performance_label: str


@dataclass
class QuizSession:
    """Stateful interactive quiz session isolated by unique session_id."""

    title: str
    source_type: str  # "topic" | "document"
    source_label: str
    questions: tuple[QuizQuestion, ...]
    session_id: str = field(default_factory=lambda: f"quiz-{uuid.uuid4().hex[:12]}")
    current_index: int = 0
    answers: dict[str, int] = field(default_factory=dict)
    completed: bool = False
    expired: bool = False
    coverage_note: str | None = None

    def __post_init__(self) -> None:
        if not self.questions:
            raise ValueError("QuizSession must contain at least one question.")

    @property
    def total_questions(self) -> int:
        return len(self.questions)

    @property
    def current_question(self) -> QuizQuestion | None:
        if self.completed or self.expired or not (0 <= self.current_index < len(self.questions)):
            return None
        return self.questions[self.current_index]

    def submit_answer(self, question_id: str, selected_index: int) -> AnswerEvaluation:
        if self.expired:
            raise QuizSessionError("This quiz session has expired.")
        if self.completed:
            raise QuizSessionError("This quiz session is already completed.")
        q = self.current_question
        if q is None or q.question_id != question_id:
            raise QuizSessionError(f"Question '{question_id}' is not the active question.")
        if question_id in self.answers:
            raise QuizSessionError(f"Answer already submitted for question '{question_id}'.")
        if not (0 <= selected_index < len(q.options)):
            raise QuizSessionError("Selected answer index is out of range.")

        self.answers[question_id] = selected_index
        return AnswerEvaluation(
            session_id=self.session_id,
            question_id=question_id,
            selected_index=selected_index,
            is_correct=(selected_index == q.correct_index),
            correct_index=q.correct_index,
            explanation=q.explanation,
        )

    def next_question(self) -> QuizQuestion | None:
        if self.expired:
            raise QuizSessionError("This quiz session has expired.")
        if self.current_index + 1 < len(self.questions):
            self.current_index += 1
            return self.questions[self.current_index]
        self.completed = True
        return None

    def score_summary(self) -> QuizScoreSummary:
        correct = sum(
            1
            for q in self.questions
            if self.answers.get(q.question_id) == q.correct_index
        )
        total = len(self.questions)
        pct = round((correct / total) * 100.0, 1) if total else 0.0
        if pct >= 85.0:
            label = "Excellent mastery"
        elif pct >= 60.0:
            label = "Solid understanding"
        else:
            label = "Keep reviewing"
        return QuizScoreSummary(
            session_id=self.session_id,
            title=self.title,
            source_label=self.source_label,
            correct_count=correct,
            total_count=total,
            percentage=pct,
            performance_label=label,
        )
