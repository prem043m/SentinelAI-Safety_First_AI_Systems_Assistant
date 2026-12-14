"""Automated unit tests for Phase 1.5-D SQLite ChatStore."""

from __future__ import annotations

from pathlib import Path
import time

from app.core.chat_store import ChatStore


def test_chat_store_crud_and_auto_title(tmp_path: Path) -> None:
    db_path = tmp_path / "chats.db"
    store = ChatStore(db_path=db_path)
    assert store.is_available is True

    s1 = store.create_session()
    assert s1.title == "New Chat"

    # Auto-title from first user message
    m1 = store.append_message(s1.id, "user", "List all Python files in my workspace")
    assert m1 is not None
    assert m1.role == "user"
    reloaded_s1 = store.get_session(s1.id)
    assert reloaded_s1 is not None
    assert reloaded_s1.title.startswith("List all Python files")

    m2 = store.append_message(s1.id, "assistant", "Found 4 files.", metadata={"request_id": "REQ-1"})
    assert m2 is not None
    assert m2.metadata == {"request_id": "REQ-1"}

    msgs = store.get_messages(s1.id)
    assert len(msgs) == 2
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert msgs[1].content == "Found 4 files."

    # Rename
    assert store.rename_session(s1.id, "Workspace Audit") is True
    assert store.get_session(s1.id).title == "Workspace Audit"
    assert store.rename_session(s1.id, "   ") is False
    assert store.rename_session("missing-id", "Nope") is False


def test_chat_store_multiple_sessions_persistence_and_delete(tmp_path: Path) -> None:
    db_path = tmp_path / "chats.db"
    store1 = ChatStore(db_path=db_path)

    s1 = store1.create_session("Alpha")
    store1.append_message(s1.id, "user", "alpha question")
    time.sleep(0.01)
    s2 = store1.create_session("Beta")
    store1.append_message(s2.id, "user", "beta question")

    # Simulate application restart with a fresh ChatStore instance
    store2 = ChatStore(db_path=db_path)
    sessions = store2.list_sessions()
    assert [s.id for s in sessions] == [s2.id, s1.id]
    assert [m.content for m in store2.get_messages(s1.id)] == ["alpha question"]
    assert [m.content for m in store2.get_messages(s2.id)] == ["beta question"]

    # Hard delete cascades messages
    assert store2.delete_session(s1.id) is True
    assert store2.get_session(s1.id) is None
    assert store2.get_messages(s1.id) == []
    assert [s.id for s in store2.list_sessions()] == [s2.id]

    store2.clear_all()
    assert store2.list_sessions() == []


def test_chat_store_failure_handling_unwritable_path(tmp_path: Path) -> None:
    # Passing a directory path as db_path triggers SQLite open error gracefully
    bad_path = tmp_path / "not_a_file"
    bad_path.mkdir()
    store = ChatStore(db_path=bad_path)
    assert store.is_available is False
    assert store.list_sessions() == []
    assert store.get_messages("any") == []
    assert store.rename_session("any", "title") is False
    assert store.delete_session("any") is False


def test_chat_store_foreign_key_cascade_concurrent_and_interrupted_write(tmp_path: Path) -> None:
    import sqlite3
    import threading

    db_path = tmp_path / "chats.db"
    store = ChatStore(db_path=db_path)
    sess = store.create_session("Concurrency")

    # Concurrent appends from multiple threads
    errors: list[Exception] = []

    def writer(idx: int) -> None:
        try:
            store.append_message(sess.id, "user", f"msg-{idx}")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert errors == []
    assert len(store.get_messages(sess.id)) == 10

    # Interrupted/non-existent session write leaves zero orphan rows
    assert store.append_message("non-existent-session", "user", "orphan") is None
    with sqlite3.connect(str(db_path)) as conn:
        orphan_count = conn.execute(
            "SELECT COUNT(*) FROM chat_messages WHERE session_id = ?", ("non-existent-session",)
        ).fetchone()[0]
        assert orphan_count == 0

    # SQLite foreign-key cascade deletion removes all child rows
    assert store.delete_session(sess.id) is True
    with sqlite3.connect(str(db_path)) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM chat_messages WHERE session_id = ?", (sess.id,)
        ).fetchone()[0]
        assert remaining == 0
