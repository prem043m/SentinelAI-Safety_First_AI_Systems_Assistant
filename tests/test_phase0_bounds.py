"""Phase 0 Task 9 tests: opt-in debug prompt dumps and bounded session stores."""

from __future__ import annotations

import os
from pathlib import Path

from app.artifacts.models import Artifact, ExecutionArtifactType
from app.artifacts.store import ArtifactStore
from app.context.manager import ContextManager
from app.core.history import ExecutionHistory, ExecutionRecord
from app.llm.service import LLMService
from app.models.plan import Plan
from app.tools.chat.tool import ChatTool


class _DummyLLM(LLMService):
    def generate(self, prompt: str) -> str:
        return "ok"


def test_prompt_file_not_written_by_default(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "last_prompt.txt"
    monkeypatch.delenv("SENTINELAI_DEBUG_PROMPT", raising=False)
    monkeypatch.setenv("SENTINELAI_DEBUG_PROMPT_PATH", str(target))

    tool = ChatTool(llm=_DummyLLM(), context_manager=ContextManager())
    res = tool.execute(Plan(intent="chat", tool="llm", parameters={"prompt": "secret prompt"}))

    assert res.success is True
    assert not target.exists()


def test_prompt_file_written_when_flag_set(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "last_prompt.txt"
    monkeypatch.setenv("SENTINELAI_DEBUG_PROMPT", "1")
    monkeypatch.setenv("SENTINELAI_DEBUG_PROMPT_PATH", str(target))

    tool = ChatTool(llm=_DummyLLM(), context_manager=ContextManager())
    res = tool.execute(Plan(intent="chat", tool="llm", parameters={"prompt": "flag enabled prompt"}))

    assert res.success is True
    assert target.exists()
    assert "flag enabled prompt" in target.read_text(encoding="utf-8")


def test_history_evicts_oldest_beyond_max() -> None:
    history = ExecutionHistory(max_records=3)
    for i in range(5):
        history.add_record(
            ExecutionRecord(
                request_id=f"REQ-{i}",
                raw_message=f"msg-{i}",
                timestamp=float(i + 1),
            )
        )

    records = history.list_records()
    assert len(records) == 3
    assert [r.request_id for r in records] == ["REQ-2", "REQ-3", "REQ-4"]
    assert history.get_record("REQ-0") is None
    assert history.get_record("REQ-1") is None
    assert history.get_record("REQ-4") is not None


def test_artifact_store_evicts_oldest_beyond_max() -> None:
    store = ArtifactStore(max_artifacts=3)
    for i in range(5):
        store.save(
            Artifact(
                id=f"ART-{i:03d}",
                request_id=f"REQ-{i}",
                type=ExecutionArtifactType.TEXT,
                name=f"file-{i}.txt",
                content=f"content-{i}",
                timestamp=float(i + 1),
            )
        )

    items = store.list_all()
    assert len(items) == 3
    assert [a.id for a in items] == ["ART-002", "ART-003", "ART-004"]
    assert store.get("ART-000") is None
    assert store.get("ART-001") is None
    assert store.get("ART-004") is not None
