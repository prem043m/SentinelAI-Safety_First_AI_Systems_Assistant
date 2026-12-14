"""Persistent SQLite ChatStore for Phase 1.5-D multi-session conversation history.

Strictly separated from:
- ExecutionHistory / AuditStore (execution & security audit logs)
- Any future semantic memory or RAG database
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Iterator
import uuid

logger = logging.getLogger("SentinelAI.ChatStore")

_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id
    ON chat_messages(session_id, id);
"""


def default_chat_db_path() -> Path:
    """Return the default SQLite path for persistent chat sessions."""
    return Path.home() / ".sentinelai" / "chats.db"


@dataclass(frozen=True, slots=True)
class ChatSession:
    """Metadata for a single persisted conversation session."""

    id: str
    title: str
    created_at: float
    updated_at: float


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """A single persisted user or assistant message in a session."""

    id: int
    session_id: str
    role: str
    content: str
    created_at: float
    metadata_json: str = "{}"

    @property
    def metadata(self) -> dict[str, Any]:
        try:
            parsed = json.loads(self.metadata_json or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}


class ChatStore:
    """Thread-safe SQLite store for chat sessions and messages."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path is not None else default_chat_db_path()
        self._lock = threading.Lock()
        self._warned = False
        self._available = False
        with self._lock:
            self._ensure_initialized_locked()

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def is_available(self) -> bool:
        return self._available

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _ensure_initialized_locked(self) -> None:
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript(_SCHEMA_SQL)
            self._available = True
        except Exception as exc:
            self._available = False
            if not self._warned:
                self._warned = True
                logger.warning("ChatStore unavailable (%s): %s", self._db_path, exc)

    def create_session(self, title: str = "New Chat") -> ChatSession:
        """Create and persist a new conversation session."""
        clean_title = (title or "New Chat").strip() or "New Chat"
        now = time.time()
        session = ChatSession(
            id=f"chat-{uuid.uuid4().hex[:12]}",
            title=clean_title[:80],
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._ensure_initialized_locked()
            if not self._available:
                return session
            try:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO chat_sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (session.id, session.title, session.created_at, session.updated_at),
                    )
            except Exception as exc:
                logger.warning("Failed to create chat session '%s': %s", session.id, exc)
        return session

    def get_session(self, session_id: str) -> ChatSession | None:
        """Return a single ChatSession by ID, or None if missing."""
        if not session_id:
            return None
        with self._lock:
            if not self._available:
                return None
            try:
                with self._connect() as conn:
                    row = conn.execute(
                        "SELECT id, title, created_at, updated_at FROM chat_sessions WHERE id = ?",
                        (session_id,),
                    ).fetchone()
                return self._row_to_session(row) if row is not None else None
            except Exception as exc:
                logger.warning("Failed to get chat session '%s': %s", session_id, exc)
                return None

    def list_sessions(self, limit: int = 30) -> list[ChatSession]:
        """List persisted sessions ordered by most recently updated first."""
        with self._lock:
            if not self._available:
                return []
            try:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT id, title, created_at, updated_at FROM chat_sessions "
                        "ORDER BY updated_at DESC LIMIT ?",
                        (max(1, int(limit)),),
                    ).fetchall()
                return [self._row_to_session(r) for r in rows]
            except Exception as exc:
                logger.warning("Failed to list chat sessions: %s", exc)
                return []

    def rename_session(self, session_id: str, title: str) -> bool:
        """Rename an existing session. Returns True if updated."""
        clean_title = (title or "").strip()
        if not session_id or not clean_title:
            return False
        now = time.time()
        with self._lock:
            if not self._available:
                return False
            try:
                with self._connect() as conn:
                    cur = conn.execute(
                        "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
                        (clean_title[:80], now, session_id),
                    )
                    return cur.rowcount > 0
            except Exception as exc:
                logger.warning("Failed to rename chat session '%s': %s", session_id, exc)
                return False

    def delete_session(self, session_id: str) -> bool:
        """Hard-delete a session and all its messages. Returns True if deleted."""
        if not session_id:
            return False
        with self._lock:
            if not self._available:
                return False
            try:
                with self._connect() as conn:
                    cur = conn.execute(
                        "DELETE FROM chat_sessions WHERE id = ?",
                        (session_id,),
                    )
                    return cur.rowcount > 0
            except Exception as exc:
                logger.warning("Failed to delete chat session '%s': %s", session_id, exc)
                return False

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ChatMessage | None:
        """Append a message to *session_id* and update session timestamp/auto-title."""
        if not session_id or not role:
            return None
        now = time.time()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            self._ensure_initialized_locked()
            if not self._available:
                return None
            try:
                with self._connect() as conn:
                    sess = conn.execute(
                        "SELECT id, title FROM chat_sessions WHERE id = ?",
                        (session_id,),
                    ).fetchone()
                    if sess is None:
                        return None
                    cur = conn.execute(
                        "INSERT INTO chat_messages (session_id, role, content, created_at, metadata_json) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (session_id, role, content, now, meta_json),
                    )
                    msg_id = int(cur.lastrowid or 0)
                    new_title = sess["title"]
                    if role == "user" and new_title == "New Chat":
                        snippet = " ".join((content or "").split()).strip()
                        if snippet:
                            new_title = (snippet[:45] + "...") if len(snippet) > 45 else snippet
                    conn.execute(
                        "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
                        (new_title, now, session_id),
                    )
                    return ChatMessage(
                        id=msg_id,
                        session_id=session_id,
                        role=role,
                        content=content,
                        created_at=now,
                        metadata_json=meta_json,
                    )
            except Exception as exc:
                logger.warning("Failed to append message to '%s': %s", session_id, exc)
                return None

    def get_messages(self, session_id: str) -> list[ChatMessage]:
        """Return all messages in *session_id* in chronological order."""
        if not session_id:
            return []
        with self._lock:
            if not self._available:
                return []
            try:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT id, session_id, role, content, created_at, metadata_json "
                        "FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
                        (session_id,),
                    ).fetchall()
                return [
                    ChatMessage(
                        id=int(r["id"]),
                        session_id=str(r["session_id"]),
                        role=str(r["role"]),
                        content=str(r["content"]),
                        created_at=float(r["created_at"]),
                        metadata_json=str(r["metadata_json"] or "{}"),
                    )
                    for r in rows
                ]
            except Exception as exc:
                logger.warning("Failed to read messages for '%s': %s", session_id, exc)
                return []

    def clear_all(self) -> None:
        """Delete all chat sessions and messages."""
        with self._lock:
            if not self._available:
                return
            try:
                with self._connect() as conn:
                    conn.execute("DELETE FROM chat_messages")
                    conn.execute("DELETE FROM chat_sessions")
            except Exception as exc:
                logger.warning("Failed to clear ChatStore: %s", exc)

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> ChatSession:
        return ChatSession(
            id=str(row["id"]),
            title=str(row["title"]),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
        )
