"""Phase 1.5-A tests: internal artifact/request IDs never enter model-visible prompts."""

from __future__ import annotations

from app.artifacts.models import Artifact, ExecutionArtifactType
from app.context.formatter import ContextFormatter
from app.context.manager import ContextManager
from app.context.resolver import ResolvedContext


def test_resolved_prompt_hides_internal_artifact_and_request_ids() -> None:
    artifact = Artifact(
        id="ART-001",
        type=ExecutionArtifactType.TEXT,
        name="README.md",
        content="SentinelAI local agent documentation.",
        metadata={"tool": "filesystem", "request_id": "REQ-20261212-99999"},
        request_id="REQ-20261212-99999",
    )
    resolved = ResolvedContext(artifacts=[artifact], conversation_history=[])

    prompt = ContextFormatter().build_chat_prompt_resolved(
        resolved,
        current_user_request="summarize README.md",
    )

    assert "SentinelAI local agent documentation." in prompt
    assert "README.md" in prompt
    assert "ART-001" not in prompt
    assert "Artifact ID:" not in prompt
    assert "REQ-20261212-99999" not in prompt
    assert "Request ID:" not in prompt


def test_internal_artifact_id_still_resolves_in_code() -> None:
    from app.models.plan import Plan
    from app.tools.result import ExecutionResult

    cm = ContextManager()
    stored = cm.capture(
        ExecutionResult(
            success=True,
            message="Read README.md",
            data={"path": "README.md", "content": "Project overview text."},
        ),
        Plan(intent="read_file", tool="filesystem", parameters={"path": "README.md"}),
    )
    assert stored is not None
    assert stored.id == "ART-001"

    resolved = cm.resolve_context("summarize ART-001")
    assert [a.id for a in resolved.artifacts] == ["ART-001"]

    formatted = cm._formatter.build_resolved_context(resolved, current_user_request="summarize it")
    assert "Project overview text." in formatted
    assert "ART-001" not in formatted
