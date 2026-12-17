"""Safe execution checkpoint persistence and recovery engine (Milestone L6)."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Iterator

from app.core.lifecycle import (
    TERMINAL_LIFECYCLE_STATES,
    ExecutionLifecycleRecord,
    FailureCategory,
    LifecycleState,
    LifecycleStep,
    SAFE_IDEMPOTENT_INTENTS,
)

logger = logging.getLogger("SentinelAI.Recovery")

_CREATE_CHECKPOINTS_SQL = """
CREATE TABLE IF NOT EXISTS execution_checkpoints (
    execution_id TEXT PRIMARY KEY,
    user_request TEXT NOT NULL,
    state TEXT NOT NULL,
    intent TEXT NOT NULL,
    tool TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    steps_json TEXT NOT NULL,
    failure_category TEXT,
    failure_explanation TEXT NOT NULL,
    result_summary TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    approval_nonce TEXT,
    approval_expires_at REAL,
    plan_hash TEXT,
    recovery_attempts INTEGER NOT NULL DEFAULT 0
)
"""


def default_checkpoints_db_path() -> Path:
    return Path.home() / ".sentinelai" / "executions.db"


@dataclass(frozen=True, slots=True)
class RecoveryAssessment:
    """Result of evaluating whether an execution may be safely recovered or retried."""

    execution_id: str
    eligible: bool
    reason: str
    requires_revalidation: bool = True


class ExecutionCheckpointStore:
    """Thread-safe SQLite checkpoint store for incomplete and recovered executions."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path is not None else default_checkpoints_db_path()
        self._lock = threading.Lock()
        self._warned = False
        with self._lock:
            self._ensure_initialized_locked()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _ensure_initialized_locked(self) -> bool:
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute(_CREATE_CHECKPOINTS_SQL)
                conn.commit()
            return True
        except Exception as exc:
            if not self._warned:
                self._warned = True
                logger.warning("Checkpoint store unavailable (%s): %s", self._db_path, exc)
            return False

    def save(self, record: ExecutionLifecycleRecord) -> None:
        steps_json = json.dumps(
            [
                {
                    "step_id": s.step_id,
                    "name": s.name,
                    "description": s.description,
                    "state": s.state,
                    "started_at": s.started_at,
                    "completed_at": s.completed_at,
                    "result_summary": s.result_summary,
                    "error_message": s.error_message,
                }
                for s in record.steps
            ]
        )
        with self._lock:
            if not self._ensure_initialized_locked():
                return
            try:
                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO execution_checkpoints (
                            execution_id, user_request, state, intent, tool, risk_level,
                            steps_json, failure_category, failure_explanation, result_summary,
                            created_at, updated_at, approval_nonce, approval_expires_at,
                            plan_hash, recovery_attempts
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(execution_id) DO UPDATE SET
                            state=excluded.state,
                            intent=excluded.intent,
                            tool=excluded.tool,
                            risk_level=excluded.risk_level,
                            steps_json=excluded.steps_json,
                            failure_category=excluded.failure_category,
                            failure_explanation=excluded.failure_explanation,
                            result_summary=excluded.result_summary,
                            updated_at=excluded.updated_at,
                            approval_nonce=excluded.approval_nonce,
                            approval_expires_at=excluded.approval_expires_at,
                            plan_hash=excluded.plan_hash,
                            recovery_attempts=excluded.recovery_attempts
                        """,
                        (
                            record.execution_id,
                            record.user_request,
                            record.state.value,
                            record.intent,
                            record.tool,
                            record.risk_level,
                            steps_json,
                            record.failure_category.value if record.failure_category else None,
                            record.failure_explanation,
                            record.result_summary,
                            record.created_at,
                            record.updated_at,
                            record.approval_nonce,
                            record.approval_expires_at,
                            record.plan_hash,
                            record.recovery_attempts,
                        ),
                    )
                    conn.commit()
            except Exception as exc:
                if not self._warned:
                    self._warned = True
                    logger.warning("Failed to save execution checkpoint: %s", exc)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ExecutionLifecycleRecord:
        raw_steps = json.loads(row["steps_json"] or "[]")
        steps = [
            LifecycleStep(
                step_id=s["step_id"],
                name=s["name"],
                description=s["description"],
                state=s.get("state", "pending"),
                started_at=s.get("started_at"),
                completed_at=s.get("completed_at"),
                result_summary=s.get("result_summary", ""),
                error_message=s.get("error_message", ""),
            )
            for s in raw_steps
        ]
        fc_raw = row["failure_category"]
        return ExecutionLifecycleRecord(
            execution_id=row["execution_id"],
            user_request=row["user_request"],
            state=LifecycleState(row["state"]),
            intent=row["intent"],
            tool=row["tool"],
            risk_level=row["risk_level"],
            steps=steps,
            failure_category=FailureCategory(fc_raw) if fc_raw else None,
            failure_explanation=row["failure_explanation"],
            result_summary=row["result_summary"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            approval_nonce=row["approval_nonce"],
            approval_expires_at=row["approval_expires_at"],
            plan_hash=row["plan_hash"],
            recovery_attempts=row["recovery_attempts"],
        )

    def get(self, execution_id: str) -> ExecutionLifecycleRecord | None:
        with self._lock:
            if not self._ensure_initialized_locked():
                return None
            try:
                with self._connect() as conn:
                    row = conn.execute(
                        "SELECT * FROM execution_checkpoints WHERE execution_id = ?",
                        (execution_id,),
                    ).fetchone()
                return self._row_to_record(row) if row is not None else None
            except Exception:
                return None

    def list_incomplete(self) -> list[ExecutionLifecycleRecord]:
        terminal = tuple(s.value for s in TERMINAL_LIFECYCLE_STATES)
        placeholders = ",".join("?" for _ in terminal)
        with self._lock:
            if not self._ensure_initialized_locked():
                return []
            try:
                with self._connect() as conn:
                    rows = conn.execute(
                        f"SELECT * FROM execution_checkpoints WHERE state NOT IN ({placeholders}) "
                        "ORDER BY updated_at DESC",
                        terminal,
                    ).fetchall()
                return [self._row_to_record(r) for r in rows]
            except Exception:
                return []

    def mark_interrupted_on_startup(self, now: float | None = None) -> list[ExecutionLifecycleRecord]:
        """Mark stale in-flight executions from a prior process as INTERRUPTED or expired."""
        ts = now if now is not None else time.time()
        incomplete = self.list_incomplete()
        updated: list[ExecutionLifecycleRecord] = []
        for rec in incomplete:
            if rec.state == LifecycleState.AWAITING_APPROVAL:
                if rec.approval_expires_at is not None and ts > rec.approval_expires_at:
                    rec.state = LifecycleState.FAILED
                    rec.failure_category = FailureCategory.APPROVAL_EXPIRED
                    rec.failure_explanation = "Pending approval expired before completion."
                else:
                    rec.state = LifecycleState.INTERRUPTED
                    rec.failure_explanation = "Approval was interrupted by application restart."
            elif rec.state in (
                LifecycleState.PLANNING,
                LifecycleState.VALIDATING,
                LifecycleState.AUTHORIZED,
                LifecycleState.EXECUTING,
                LifecycleState.OBSERVING,
                LifecycleState.RECOVERING,
            ):
                rec.state = LifecycleState.INTERRUPTED
                rec.failure_explanation = "Execution was interrupted by application restart."
            rec.updated_at = ts
            self.save(rec)
            updated.append(rec)
        return updated


class RecoveryEngine:
    """Evaluates recovery eligibility and coordinates safe, re-authorized recovery."""

    def __init__(self, store: ExecutionCheckpointStore | None = None) -> None:
        self._store = store or ExecutionCheckpointStore()

    @property
    def store(self) -> ExecutionCheckpointStore:
        return self._store

    def assess_recovery(
        self,
        record: ExecutionLifecycleRecord,
        *,
        now: float | None = None,
    ) -> RecoveryAssessment:
        ts = now if now is not None else time.time()

        if record.state in TERMINAL_LIFECYCLE_STATES and record.state != LifecycleState.FAILED:
            return RecoveryAssessment(
                execution_id=record.execution_id,
                eligible=False,
                reason=f"Execution in terminal state '{record.state.value}' cannot be recovered.",
            )

        if record.failure_category == FailureCategory.APPROVAL_EXPIRED or (
            record.approval_expires_at is not None and ts > record.approval_expires_at
        ):
            return RecoveryAssessment(
                execution_id=record.execution_id,
                eligible=False,
                reason="Previous approval expired; user must re-submit and re-authorize.",
            )

        if record.failure_category in (
            FailureCategory.AUTHORIZATION_DENIED,
            FailureCategory.SANDBOX_VIOLATION,
            FailureCategory.APPROVAL_REJECTED,
        ):
            return RecoveryAssessment(
                execution_id=record.execution_id,
                eligible=False,
                reason="Policy or sandbox denied operations are not eligible for automatic recovery.",
            )

        if record.intent and record.intent not in SAFE_IDEMPOTENT_INTENTS:
            return RecoveryAssessment(
                execution_id=record.execution_id,
                eligible=False,
                reason=f"Operation '{record.intent}' is not idempotent and cannot be safely retried.",
            )

        return RecoveryAssessment(
            execution_id=record.execution_id,
            eligible=True,
            reason="Operation is safe to retry after PolicyEngine and Archon revalidation.",
            requires_revalidation=True,
        )

    def begin_recovery(self, record: ExecutionLifecycleRecord) -> RecoveryAssessment:
        assessment = self.assess_recovery(record)
        if not assessment.eligible:
            return assessment
        record.transition(LifecycleState.RECOVERING)
        record.recovery_attempts += 1
        self._store.save(record)
        return assessment
