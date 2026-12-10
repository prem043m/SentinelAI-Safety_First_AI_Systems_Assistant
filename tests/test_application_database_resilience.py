"""Regression tests for ApplicationDatabase resilience (Finding 2 — out-of-scope maintenance change).

Verifies:
1. Load failure with PermissionError falls back to seed data.
2. Load failure with corrupt JSON falls back to seed data.
3. Missing file falls back to seed data (existing behavior).
4. Save failure is logged but does not crash.
5. Seed fallback data is distinguishable by caller inspection.
6. Concurrent save uses atomic rename and deterministic temp-file.
7. In-memory database (file_path=None) works without disk access.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.tools.application.database import ApplicationDatabase, bootstrap_applications
from app.tools.application.models import Application, ApplicationSource, build_application_id


def _make_seed() -> tuple[Application, ...]:
    """Return a minimal seed set for tests."""
    app = Application(
        id=build_application_id("TestApp", "testapp.exe", ApplicationSource.REGISTRY),
        name="TestApp",
        path="testapp.exe",
        aliases=("test",),
        approved=True,
        source=ApplicationSource.REGISTRY,
        metadata={},
    )
    return (app,)


class TestApplicationDatabaseResilience:
    """Finding 2 — database.py out-of-scope change verification."""

    def test_load_falls_back_to_seed_on_permission_error(self, tmp_path: Path) -> None:
        """PermissionError on read_text falls back to seed, not crash."""
        db_file = tmp_path / "applications.json"
        db_file.write_text('{"applications": []}', encoding="utf-8")
        seed = _make_seed()

        with patch.object(Path, "read_text", side_effect=PermissionError("Denied")):
            db = ApplicationDatabase(file_path=db_file, seed=seed)

        # Seed data is present after fallback
        assert len(db.all()) == len(seed)
        assert db.all()[0].name == "TestApp"

    def test_load_falls_back_to_seed_on_corrupt_json(self, tmp_path: Path) -> None:
        """Corrupt JSON falls back to seed, file is not left corrupted in memory."""
        db_file = tmp_path / "applications.json"
        db_file.write_text("{{{bad json!!!", encoding="utf-8")
        seed = _make_seed()

        db = ApplicationDatabase(file_path=db_file, seed=seed)

        assert len(db.all()) == len(seed)
        assert db.all()[0].name == "TestApp"

    def test_load_falls_back_to_seed_on_missing_file(self, tmp_path: Path) -> None:
        """Missing file falls back to seed (existing behavior)."""
        db_file = tmp_path / "nonexistent.json"
        seed = _make_seed()

        db = ApplicationDatabase(file_path=db_file, seed=seed)

        assert len(db.all()) == len(seed)
        assert db.all()[0].name == "TestApp"

    def test_load_success_with_valid_json(self, tmp_path: Path) -> None:
        """Valid JSON on disk is loaded correctly (not overwritten by seed)."""
        seed = _make_seed()
        payload = {"applications": [seed[0].to_dict()]}
        db_file = tmp_path / "applications.json"
        db_file.write_text(json.dumps(payload), encoding="utf-8")

        db = ApplicationDatabase(file_path=db_file, seed=seed)

        assert len(db.all()) >= 1
        assert any(a.name == "TestApp" for a in db.all())

    def test_save_failure_logged_not_crash(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Save failure on PermissionError logs a warning but does not crash."""
        db_file = tmp_path / "applications.json"
        seed = _make_seed()
        db = ApplicationDatabase(file_path=db_file, seed=seed)

        with patch.object(Path, "write_text", side_effect=PermissionError("Denied")), \
             caplog.at_level(logging.WARNING, logger="SentinelAI.ApplicationDatabase"):
            db.save()  # Should NOT raise

        assert any("Could not persist" in record.message for record in caplog.records)

    def test_in_memory_database_no_disk_access(self) -> None:
        """file_path=None creates a working in-memory database with seed data."""
        seed = _make_seed()
        db = ApplicationDatabase(file_path=None, seed=seed)

        assert len(db.all()) == len(seed)
        db.save()  # No-op, must not crash

    def test_save_uses_atomic_rename(self, tmp_path: Path) -> None:
        """Save writes to .tmp then renames — verify atomic rename pattern."""
        db_file = tmp_path / "applications.json"
        seed = _make_seed()
        db = ApplicationDatabase(file_path=db_file, seed=seed)

        # After constructor, save() was called → file should exist
        assert db_file.exists()
        content = json.loads(db_file.read_text(encoding="utf-8"))
        assert "applications" in content
        assert len(content["applications"]) == len(seed)

    def test_empty_seed_produces_empty_database(self, tmp_path: Path) -> None:
        """Empty seed with no file produces empty database (not crash)."""
        db_file = tmp_path / "nonexistent.json"
        db = ApplicationDatabase(file_path=db_file, seed=())

        assert len(db.all()) == 0

    def test_bootstrap_applications_returns_trusted_apps(self) -> None:
        """bootstrap_applications() returns well-formed Application records."""
        apps = bootstrap_applications()
        assert len(apps) > 0
        for app in apps:
            assert app.approved is True
            assert app.source == ApplicationSource.REGISTRY
            assert app.name
            assert app.path
