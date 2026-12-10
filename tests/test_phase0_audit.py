"""Phase 0 Task 8 tests: persistent SQLite AuditStore and rotating file logger."""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from app.audit.store import AuditStore
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionRecord
from app.models.plan import Plan
from app.models.policy_decision import PolicyDecision
from app.policy.risk import RiskLevel
from app.tools.executor import ToolExecutor
from app.tools.result import ExecutionResult
from app.utils import logger as logger_mod


def test_append_and_list_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    store = AuditStore(db_path=db_path)

    rec = ExecutionRecord(
        request_id="REQ-AUDIT-1",
        raw_message="read notes.txt",
        plan=Plan(intent="read_file", tool="filesystem", parameters={"path": "notes.txt"}),
        policy_decision=PolicyDecision(allowed=True, risk=RiskLevel.MEDIUM, confirmation_required=False),
        tool_result=ExecutionResult(success=True, message="Read ok"),
        timings={"total": 12.5},
        success=True,
        policy_version="1.0",
        parent_request_id="REQ-PARENT-0",
        outcome="SUCCEEDED",
    )
    store.append(rec)

    rows = store.list_recent(limit=10)
    assert len(rows) == 1
    row = rows[0]
    assert row["request_id"] == "REQ-AUDIT-1"
    assert row["intent"] == "read_file"
    assert row["tool"] == "filesystem"
    assert row["outcome"] == "SUCCEEDED"
    assert row["risk"] == "MEDIUM"
    assert row["policy_version"] == "1.0"
    assert row["parent_request_id"] == "REQ-PARENT-0"
    assert row["duration_ms"] == 12.5
    assert "read notes.txt" in row["message"]


def test_secrets_sanitized_in_audit(tmp_path: Path) -> None:
    store = AuditStore(db_path=tmp_path / "audit.db")
    rec = ExecutionRecord(
        request_id="REQ-SEC-1",
        raw_message="send request with Bearer abc123 to server",
        outcome="SUCCEEDED",
    )
    store.append(rec)

    rows = store.list_recent()
    assert len(rows) == 1
    assert "abc123" not in rows[0]["message"]
    assert "[REDACTED_SECRET]" in rows[0]["message"]


def test_huge_unicode_message_truncated(tmp_path: Path) -> None:
    store = AuditStore(db_path=tmp_path / "audit.db")
    rec = ExecutionRecord(
        request_id="REQ-UNI-1",
        raw_message="é" * 100_000,
        outcome="ANSWERED",
    )
    store.append(rec)

    rows = store.list_recent()
    assert len(rows) == 1
    assert len(rows[0]["message"]) <= 500


def test_unwritable_path_does_not_break_controller(tmp_path: Path, caplog) -> None:
    # A regular file used as parent directory cannot have child files created on Windows/POSIX.
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    bad_db = blocker / "subdir" / "audit.db"

    class _StubChat:
        def execute(self, plan: Plan) -> ExecutionResult:
            return ExecutionResult(success=True, message="Hello back")

    with caplog.at_level(logging.WARNING):
        store = AuditStore(db_path=bad_db)
        controller = AssistantController(
            executor=ToolExecutor({"llm": _StubChat()}),
            audit=store,
        )
        reply = controller.process_message("hello")

    assert reply == "Hello back"
    assert store.list_recent() == []


def test_corrupt_db_is_quarantined_and_recreated(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    db_path.write_bytes(b"NOT A SQLITE DATABASE AT ALL!!!")

    store = AuditStore(db_path=db_path)
    store.append(ExecutionRecord(request_id="REQ-REC-1", raw_message="ok", outcome="SUCCEEDED"))

    quarantined = list(tmp_path.glob("audit.db.corrupt-*"))
    assert len(quarantined) == 1
    rows = store.list_recent()
    assert len(rows) == 1
    assert rows[0]["request_id"] == "REQ-REC-1"


def test_file_logger_is_rotating(tmp_path: Path, monkeypatch) -> None:
    root = logging.getLogger()
    old_handlers = list(root.handlers)
    for h in old_handlers:
        root.removeHandler(h)

    try:
        monkeypatch.setattr(logger_mod, "LOG_DIR", tmp_path)
        monkeypatch.setattr(logger_mod, "LOG_FILE", tmp_path / "sentinel.log")
        logger_mod.setup_logger()

        rotating = [h for h in root.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
        assert len(rotating) == 1
        assert rotating[0].maxBytes == 5_000_000
        assert rotating[0].backupCount == 3
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
        for h in old_handlers:
            root.addHandler(h)
