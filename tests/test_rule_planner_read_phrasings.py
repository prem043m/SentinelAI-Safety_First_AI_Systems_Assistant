"""Phase 1.5-A regression tests for natural-language read & read-then-explain phrasings."""

from __future__ import annotations

import pytest

from app.planner.rule_planner import RulePlanner


@pytest.mark.parametrize(
    ("text", "expected_path"),
    [
        ("Read README.md and tell me what it contains.", "README.md"),
        ("Read ./notes.txt, then explain it", "./notes.txt"),
        ("Read docs/arch.md and tell me what's in it?", "docs/arch.md"),
        ("Tell me what is in README.md.", "README.md"),
    ],
)
def test_read_and_explain_phrasings_plan_as_read_then_chat(text: str, expected_path: str) -> None:
    planner = RulePlanner()
    plan = planner.create_plan(text)

    assert plan is not None
    assert len(plan.steps) == 2
    assert plan.steps[0].intent == "read_file"
    assert plan.steps[0].tool == "filesystem"
    assert plan.steps[0].parameters["path"] == expected_path
    assert plan.steps[1].intent == "chat"
    assert plan.steps[1].tool == "llm"
    assert plan.steps[1].depends_on == [plan.steps[0].id]


@pytest.mark.parametrize(
    ("text", "expected_path"),
    [
        ("read Rough-ML.md", "Rough-ML.md"),
        ("Read README.md.", "README.md"),
        ('read "My Notes.md" please!', "My Notes.md"),
        ('open file "My Notes.md"!', "My Notes.md"),
        ("read ./docs/guide.md please.", "./docs/guide.md"),
    ],
)
def test_single_read_phrasings_handle_punctuation_and_quotes(text: str, expected_path: str) -> None:
    planner = RulePlanner()
    plan = planner.create_plan(text)

    assert plan is not None
    assert len(plan.steps) == 1
    assert plan.intent == "read_file"
    assert plan.tool == "filesystem"
    assert plan.parameters["path"] == expected_path
