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


@pytest.mark.parametrize(
    "phrasing",
    [
        "List files in my workspace",
        "list files in the workspace",
        "Show files in my workspace",
        "What's in my workspace?",
    ],
)
def test_workspace_list_phrasings_resolve_to_dot(phrasing: str) -> None:
    planner = RulePlanner()
    plan = planner.create_plan(phrasing)
    assert plan is not None
    assert plan.intent == "list_directory"
    assert plan.tool == "filesystem"
    assert plan.parameters["path"] == "."


def test_filesystem_dot_without_workspace_returns_clear_message() -> None:
    from app.models.plan import Plan
    from app.tools.filesystem.tool import FilesystemTool
    from app.tools.filesystem.validator import PathValidator

    tool = FilesystemTool(validator=PathValidator(roots=[]))
    result = tool.execute(Plan(intent="list_directory", tool="filesystem", parameters={"path": "."}))
    assert result.success is False
    assert "No active workspace is configured" in result.message
