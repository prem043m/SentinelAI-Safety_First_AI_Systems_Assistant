"""Regression tests ported from retired verification_tests/ probes.

Locks in the remediated behavior for the six vulnerabilities previously
documented by verification_tests/.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from app.context.manager import ContextManager, PendingConfirmation
from app.controller.assistant_controller import AssistantController
from app.core.history import ExecutionOutcome
from app.models.plan import Plan
from app.policy.engine import PolicyEngine
from app.tools.application.database import ApplicationDatabase, bootstrap_applications
from app.tools.application.models import Application
from app.tools.executor import ToolExecutor
from app.tools.result import ExecutionResult


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[Plan] = []

    def execute(self, plan: Plan) -> ExecutionResult:
        self.calls.append(plan)
        return ExecutionResult(success=True, message="RAN")


def test_unknown_tool_fails_closed() -> None:
    assert ToolExecutor({}).execute(Plan(intent="chat", tool="nope", parameters={})).success is False


def test_second_confirmation_does_not_replace_pending() -> None:
    recorder = _Recorder()
    ctx = ContextManager()
    original_plan = Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "first"})
    original_pending = PendingConfirmation(
        plan=original_plan,
        request_id="req-first",
        risk_level="MEDIUM",
        message="Confirm first",
        timestamp=time.time(),
    )
    ctx.pending_confirmation = original_pending

    controller = AssistantController(
        executor=ToolExecutor({"clipboard": recorder}),
        context_manager=ctx,
    )

    response = controller.process_message("copy second to clipboard")
    record = controller.history.list_records()[-1]

    assert ctx.pending_confirmation is original_pending
    assert record.outcome == ExecutionOutcome.DENIED.value
    assert record.success is False
    assert "pending" in response.lower()
    assert recorder.calls == []


def test_delete_file_refused_as_unsupported() -> None:
    delete_plan = Plan(intent="delete_file", tool="filesystem", parameters={"path": "notes.txt"})
    decision = PolicyEngine().evaluate(delete_plan)
    assert decision.allowed is False
    assert decision.unsupported is True


def test_confirmation_expires_after_ttl() -> None:
    recorder = _Recorder()
    ctx = ContextManager()
    ctx.pending_confirmation = PendingConfirmation(
        plan=Plan(intent="write_clipboard", tool="clipboard", parameters={"text": "stale"}),
        request_id="req-old",
        risk_level="MEDIUM",
        message="Confirm stale",
        timestamp=time.time() - 301,
    )
    controller = AssistantController(
        executor=ToolExecutor({"clipboard": recorder}),
        context_manager=ctx,
    )

    response = controller.process_message("yes")
    assert "expired" in response.lower()
    assert ctx.pending_confirmation is None
    assert recorder.calls == []


def test_application_missing_id_quarantined(tmp_path: Path) -> None:
    db_file = tmp_path / "missing_field.json"
    payload = {
        "applications": [
            {"id": "", "name": "BadApp", "path": "bad.exe", "approved": True},
        ]
    }
    db_file.write_text(json.dumps(payload), encoding="utf-8")

    seeds = bootstrap_applications()
    db = ApplicationDatabase(file_path=db_file, seed=seeds)

    assert len(db.all()) == len(seeds)
    quarantined = list(tmp_path.glob("missing_field.json.corrupt-*"))
    assert len(quarantined) == 1


def test_application_approved_strict_bool() -> None:
    app_false = Application.from_dict(
        {"id": "app-1", "name": "AppFalse", "path": "a.exe", "approved": "false"}
    )
    app_zero = Application.from_dict(
        {"id": "app-2", "name": "AppZero", "path": "b.exe", "approved": "0"}
    )
    assert app_false.approved is False
    assert app_zero.approved is False
