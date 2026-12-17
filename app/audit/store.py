"""SQLite-backed persistent audit log for SentinelAI execution traces."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.core.history import ExecutionRecord
from app.utils.error_sanitizer import sanitize_text

logger = logging.getLogger("SentinelAI.AuditStore")

_MAX_MESSAGE_CHARS = 500
_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    ts REAL NOT NULL,
    intent TEXT NOT NULL,
    tool TEXT NOT NULL,
    outcome TEXT NOT NULL,
    risk TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    parent_request_id TEXT,
    duration_ms REAL NOT NULL,
    message TEXT NOT NULL
)
"""


def default_audit_db_path() -> Path:
    """Return the default persistent SQLite audit log location."""
    return Path.home() / ".sentinelai" / "audit.db"


class AuditStore:
    """Thread-safe SQLite audit store with quarantine-on-corruption and fail-safe writes."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path is not None else default_audit_db_path()
        self._lock = threading.Lock()
        self._warned_failure = False
        with self._lock:
            self._ensure_initialized_locked()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def append(self, record: ExecutionRecord) -> None:
        """Persist a single ExecutionRecord cleanly. Never raises."""
        intent = ""
        tool = ""
        plan = getattr(record, "plan", None)
        if plan is not None:
            try:
                intent = str(getattr(plan, "intent", "") or "")
            except Exception:
                intent = ""
            try:
                tool = str(getattr(plan, "tool", "") or "")
            except Exception:
                tool = ""

        decision = getattr(record, "policy_decision", None)
        risk_obj = getattr(decision, "risk", None) if decision is not None else None
        risk = risk_obj.value if hasattr(risk_obj, "value") else str(risk_obj or "N/A")

        outcome = record.effective_outcome.value
        duration_ms = float((record.timings or {}).get("total") or 0.0)

        raw_msg = getattr(record, "raw_message", "") or ""
        if not raw_msg and getattr(record, "tool_result", None) is not None:
            raw_msg = getattr(record.tool_result, "message", "") or ""
        clean_msg = sanitize_text(str(raw_msg))[:_MAX_MESSAGE_CHARS]

        with self._lock:
            try:
                if not self._ensure_initialized_locked():
                    return
                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO audit_log (
                            request_id, ts, intent, tool, outcome, risk,
                            policy_version, parent_request_id, duration_ms, message
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(record.request_id),
                            float(record.timestamp),
                            intent,
                            tool,
                            outcome,
                            risk,
                            str(record.policy_version or ""),
                            record.parent_request_id,
                            duration_ms,
                            clean_msg,
                        ),
                    )
                    conn.commit()
            except sqlite3.DatabaseError as exc:
                self._quarantine_and_reset_locked(exc)
            except Exception as exc:
                self._log_warning_once("Failed to append audit record: %s", exc)

    def list_recent(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return up to *limit* most recent audit entries as dictionaries."""
        safe_limit = max(0, int(limit))
        if safe_limit == 0:
            return []

        with self._lock:
            try:
                if not self._db_path.exists():
                    return []
                with self._connect() as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(
                        """
                        SELECT request_id, ts, intent, tool, outcome, risk,
                               policy_version, parent_request_id, duration_ms, message
                        FROM audit_log
                        ORDER BY id DESC
                        LIMIT ?
                        """,
                        (safe_limit,),
                    ).fetchall()
                    return [dict(row) for row in rows]
            except sqlite3.DatabaseError as exc:
                self._quarantine_and_reset_locked(exc)
                return []
            except Exception as exc:
                self._log_warning_once("Failed to read audit records: %s", exc)
                return []

    def list_for_execution(self, execution_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Return up to *limit* audit entries correlated to *execution_id* (read-only)."""
        clean_id = (execution_id or "").strip()
        safe_limit = max(0, int(limit))
        if not clean_id or safe_limit == 0:
            return []

        with self._lock:
            if not self._db_path.exists():
                return []
            with self._connect() as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT request_id, ts, intent, tool, outcome, risk,
                           policy_version, parent_request_id, duration_ms, message
                    FROM audit_log
                    WHERE request_id = ? OR parent_request_id = ?
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (clean_id, clean_id, safe_limit),
                ).fetchall()
                return [dict(row) for row in rows]

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        try:
            yield conn
        finally:
            conn.close()

    def _ensure_initialized_locked(self) -> bool:
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute(_CREATE_TABLE_SQL)
                conn.commit()
            return True
        except sqlite3.DatabaseError as exc:
            return self._quarantine_and_reset_locked(exc)
        except Exception as exc:
            self._log_warning_once("Audit database unavailable at '%s': %s", self._db_path, exc)
            return False

    def _quarantine_and_reset_locked(self, exc: Exception) -> bool:
        try:
            if self._db_path.exists():
                target = self._db_path.with_name(f"{self._db_path.name}.corrupt-{int(time.time())}")
                if target.exists():
                    target = self._db_path.with_name(f"{self._db_path.name}.corrupt-{time.time_ns()}")
                self._db_path.replace(target)
                self._log_warning_once(
                    "Corrupt audit database quarantined to '%s' (%s); recreating fresh DB.",
                    target,
                    exc,
                )
            with self._connect() as conn:
                conn.execute(_CREATE_TABLE_SQL)
                conn.commit()
            return True
        except Exception as inner_exc:
            self._log_warning_once("Failed to recreate audit database '%s': %s", self._db_path, inner_exc)
            return False

    def _log_warning_once(self, msg: str, *args: Any) -> None:
        if not self._warned_failure:
            self._warned_failure = True
            logger.warning(msg, *args)
