"""Phase 1.5-B tests for CapabilityResolver and InteractionRouter."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.interaction.parser import ParseError
from app.interaction.router import InteractionMode, InteractionRouter
from app.models.plan import Plan, PlanOutcome
from app.registry.store import ManifestRegistry


@pytest.fixture()
def registry() -> ManifestRegistry:
    return ManifestRegistry(load_user_manifests=False)


def test_router_routes_direct_commands_without_calling_planner_or_tools(registry: ManifestRegistry) -> None:
    planner = MagicMock()
    router = InteractionRouter(registry=registry, planner=planner)

    routed_ls = router.route("/ls docs")
    assert routed_ls.mode is InteractionMode.DIRECT
    assert routed_ls.error is None
    assert routed_ls.plan is not None
    assert routed_ls.plan.intent == "list_directory"
    assert routed_ls.plan.tool == "filesystem"
    assert routed_ls.plan.parameters == {"path": "docs"}
    planner.create_plan.assert_not_called()

    routed_sum = router.route("/summarize README.md")
    assert routed_sum.mode is InteractionMode.DIRECT
    assert routed_sum.plan is not None
    assert len(routed_sum.plan.steps) == 2
    assert routed_sum.plan.steps[0].intent == "read_file"
    assert routed_sum.plan.steps[1].intent == "chat"

    routed_quiz = router.route("/quiz notes.md")
    assert routed_quiz.mode is InteractionMode.DIRECT
    assert routed_quiz.plan is not None
    assert len(routed_quiz.plan.steps) == 2
    assert routed_quiz.plan.steps[0].intent == "read_file"
    assert routed_quiz.plan.steps[1].intent == "chat"


def test_router_refuses_unavailable_write_commands(registry: ManifestRegistry) -> None:
    router = InteractionRouter(registry=registry)
    for cmd in ("/create newdir", "/edit README.md", "/delete README.md"):
        routed = router.route(cmd)
        assert routed.mode is InteractionMode.DIRECT
        assert routed.plan is None
        assert isinstance(routed.error, ParseError)
        assert routed.error.code == "UNAVAILABLE"


def test_router_routes_session_rule_and_chat_modes(registry: ManifestRegistry) -> None:
    planner = MagicMock()
    planner.create_plan.side_effect = [
        Plan(intent="read_file", tool="filesystem", parameters={"path": "README.md"}, outcome=PlanOutcome.KNOWN),
        Plan(intent="chat", tool="llm", parameters={"prompt": "hello"}, outcome=PlanOutcome.CHAT),
    ]
    router = InteractionRouter(registry=registry, planner=planner)

    for session_cmd in ("/help", "/recent", "/reset", "/workspace remove"):
        r = router.route(session_cmd)
        assert r.mode is InteractionMode.SESSION
        assert r.error is None

    r_rule = router.route("read README.md")
    assert r_rule.mode is InteractionMode.RULE

    r_chat = router.route("hello")
    assert r_chat.mode is InteractionMode.CHAT
