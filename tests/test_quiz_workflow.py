"""Comprehensive unit, security, E2E, and GUI tests for the /quiz workflow."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.archon.authority import ArchonAuthority
from app.audit.store import AuditStore
from app.controller.assistant_controller import AssistantController
from app.gui.widgets.quiz_card import InteractiveQuizCard
from app.interaction.router import InteractionMode, InteractionRouter
from app.quiz import (
    QuizGenerationError,
    QuizQuestion,
    QuizSession,
    QuizSessionError,
    extract_natural_language_quiz_request,
    generate_document_quiz,
    generate_topic_quiz,
    is_document_target,
)
from app.tools.filesystem.sandbox import SandboxConfig


def _make_controller(tmp_path: Path, approved_dir: Path | None = None) -> AssistantController:
    sb = SandboxConfig(tmp_path / "sandbox.json")
    if approved_dir is not None:
        sb.add_root(approved_dir, readable=True)
    auth = ArchonAuthority(sb)
    return AssistantController(authority=auth, audit=AuditStore(tmp_path / "audit.db"))


def test_classifier_distinguishes_topics_from_documents() -> None:
    assert is_document_target("python") is False
    assert is_document_target("operating systems") is False
    assert is_document_target("readme.md") is True
    assert is_document_target("docs/architecture.txt") is True
    assert is_document_target(r"D:\testing\notes.md") is True

    assert extract_natural_language_quiz_request("Read README.md and quiz me on it.") == (True, "README.md")
    assert extract_natural_language_quiz_request("Give me a Python quiz.") == (True, "Python")
    assert extract_natural_language_quiz_request("Quiz me") == (True, None)


def test_quiz_no_arg_asks_and_maintains_pending_intent(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    resp1 = ctrl.process_message("/quiz")
    assert "What would you like to be quizzed on?" in resp1
    assert ctrl.last_quiz_session is None

    # Follow-up message completes the pending quiz as a topic
    resp2 = ctrl.process_message("python")
    assert ctrl.last_quiz_session is not None
    assert ctrl.last_quiz_session.source_type == "topic"
    assert "Python" in resp2


def test_quiz_python_does_not_touch_filesystem(tmp_path: Path) -> None:
    ctrl = _make_controller(tmp_path)
    fs_tool = ctrl.executor._registry.get("filesystem")
    fs_tool.execute = MagicMock(side_effect=AssertionError("FilesystemTool must not be called for topic quiz"))

    resp = ctrl.process_message("/quiz python")
    assert "File not found" not in resp
    session = ctrl.last_quiz_session
    assert session is not None
    assert session.source_type == "topic"
    assert session.total_questions >= 3
    for q in session.questions:
        assert len(q.options) >= 2
        assert 0 <= q.correct_index < len(q.options)
        assert "def test_" not in q.prompt


def test_quiz_readme_reads_grounded_document_without_code_generation(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    readme = ws / "README.md"
    readme.write_text(
        "# SentinelAI Architecture\n"
        "- ArchonAuthority enforces approved filesystem roots.\n"
        "- PolicyEngine evaluates every plan before ToolExecutor.\n"
        "- Planners are inert and never touch the OS.\n"
        "- Unknown capabilities are denied by default.\n",
        encoding="utf-8",
    )

    ctrl = _make_controller(tmp_path, approved_dir=ws)
    resp = ctrl.process_message("/quiz README.md")
    session = ctrl.last_quiz_session
    assert session is not None
    assert session.source_type == "document"
    assert "Document Quiz" in session.title
    combined = " ".join(q.prompt + " " + " ".join(q.options) for q in session.questions)
    assert "ArchonAuthority" in combined or "PolicyEngine" in combined or "Planners" in combined
    assert "import pytest" not in combined
    assert "Started" in resp


def test_quiz_unreadable_empty_and_outside_sandbox_rejected(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    empty_doc = ws / "empty.md"
    empty_doc.write_text("   \n", encoding="utf-8")

    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "secret.md").write_text("# Secret\n- Top secret line\n", encoding="utf-8")

    ctrl = _make_controller(tmp_path, approved_dir=ws)

    # Missing file
    resp_missing = ctrl.process_message("/quiz missing.md")
    assert ctrl.last_quiz_session is None
    assert "not found" in resp_missing.lower() or "does not exist" in resp_missing.lower()

    # Empty file
    resp_empty = ctrl.process_message("/quiz empty.md")
    assert ctrl.last_quiz_session is None
    assert "empty" in resp_empty.lower()

    # Outside approved roots
    resp_outside = ctrl.process_message(f"/quiz {outside / 'secret.md'}")
    assert ctrl.last_quiz_session is None
    assert "allowed" in resp_outside.lower() or "approved" in resp_outside.lower() or "denied" in resp_outside.lower()


def test_quiz_session_evaluation_progress_scoring_and_isolation() -> None:
    q1 = QuizQuestion("q-1", "Q1?", ("A", "B", "C", "D"), 1, "B is correct.")
    q2 = QuizQuestion("q-2", "Q2?", ("X", "Y", "Z", "W"), 0, "X is correct.")
    s1 = QuizSession(title="T1", source_type="topic", source_label="Test", questions=(q1, q2))

    ev1 = s1.submit_answer("q-1", 1)
    assert ev1.is_correct is True
    with pytest.raises(QuizSessionError):
        s1.submit_answer("q-1", 0)  # duplicate blocked

    assert s1.next_question() == q2
    ev2 = s1.submit_answer("q-2", 2)
    assert ev2.is_correct is False
    assert s1.next_question() is None
    assert s1.completed is True

    summary = s1.score_summary()
    assert summary.correct_count == 1
    assert summary.total_count == 2
    assert summary.percentage == 50.0

    # Second session is completely isolated
    s2 = QuizSession(title="T2", source_type="topic", source_label="Test", questions=(q1, q2))
    assert s2.session_id != s1.session_id
    assert s2.answers == {}
    assert s2.current_index == 0


def test_natural_language_quiz_requests_reach_workflow(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "README.md").write_text(
        "# Desktop Cat\n- Walks across the Windows taskbar.\n- Naps when idle.\n- Built with PySide6.\n",
        encoding="utf-8",
    )
    ctrl = _make_controller(tmp_path, approved_dir=ws)

    ctrl.process_message("Read README.md and quiz me on it.")
    assert ctrl.last_quiz_session is not None
    assert ctrl.last_quiz_session.source_type == "document"

    ctrl.process_message("Give me a Python quiz.")
    assert ctrl.last_quiz_session is not None
    assert ctrl.last_quiz_session.source_type == "topic"


def test_interactive_quiz_card_gui_lifecycle(qapp) -> None:
    session = generate_topic_quiz("python")
    card = InteractiveQuizCard(session)
    card.show()
    qapp.processEvents()

    try:
        assert "Question 1 of" in card.progress_badge.text()
        assert not card.submit_btn.isEnabled()

        # Select an option and submit
        card._option_buttons[session.questions[0].correct_index].click()
        assert card.submit_btn.isEnabled()
        card.submit_btn.click()
        qapp.processEvents()

        assert card.feedback_lbl.isVisible()
        assert "Correct" in card.feedback_lbl.text()
        assert not card._option_buttons[0].isEnabled()
        assert card.next_btn.isVisible()

        # Complete remaining questions
        for idx in range(1, session.total_questions):
            card.next_btn.click()
            qapp.processEvents()
            card._option_buttons[session.questions[idx].correct_index].click()
            card.submit_btn.click()
            qapp.processEvents()

        card.next_btn.click()  # View Final Score
        qapp.processEvents()
        assert "Final Score:" in card.question_lbl.text()
        assert card.restart_btn.isVisible()
    finally:
        card.close()
