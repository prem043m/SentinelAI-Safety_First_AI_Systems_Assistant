"""Tests for Archon SandboxConfig — deny-by-default filesystem authority.

All tests use pytest's tmp_path fixture to create isolated temporary
directories.  No real user files or ~/.sentinelai are ever touched.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from app.tools.filesystem.sandbox import (
    SandboxConfig,
    SandboxValidationError,
    _normalize_drive,
    create_default_sandbox,
)
from app.tools.filesystem.config import AllowedRoot


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def sandbox(tmp_path: Path) -> SandboxConfig:
    """A SandboxConfig with no persistence (in-memory only)."""
    return SandboxConfig(persistence_path=None)


@pytest.fixture()
def persisted_sandbox(tmp_path: Path) -> SandboxConfig:
    """A SandboxConfig backed by a temporary JSON file."""
    return SandboxConfig(persistence_path=tmp_path / "sandbox.json")


@pytest.fixture()
def approved_dir(tmp_path: Path) -> Path:
    """A real directory that can be approved as a sandbox root."""
    d = tmp_path / "workspace"
    d.mkdir()
    return d


# ── Empty sandbox ─────────────────────────────────────────────────


class TestEmptySandbox:
    """Tests for the deny-by-default initial state."""

    def test_empty_by_default(self, sandbox: SandboxConfig) -> None:
        assert sandbox.get_roots() == []

    def test_is_empty_true_initially(self, sandbox: SandboxConfig) -> None:
        assert sandbox.is_empty() is True

    def test_list_roots_empty_initially(self, sandbox: SandboxConfig) -> None:
        assert sandbox.list_roots() == []

    def test_get_roots_returns_copy(self, sandbox: SandboxConfig) -> None:
        """Mutating the returned list must not affect the internal state."""
        roots = sandbox.get_roots()
        roots.append(AllowedRoot(path=Path("/fake")))
        assert sandbox.get_roots() == []


# ── add_root ─────────────────────────────────────────────────────


class TestAddRoot:
    """Tests for SandboxConfig.add_root()."""

    def test_add_root_returns_allowed_root(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        root = sandbox.add_root(approved_dir)
        assert isinstance(root, AllowedRoot)

    def test_add_root_appears_in_get_roots(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir)
        roots = sandbox.get_roots()
        assert len(roots) == 1

    def test_add_root_is_empty_becomes_false(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir)
        assert sandbox.is_empty() is False

    def test_default_permissions_read_only(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        root = sandbox.add_root(approved_dir)
        assert root.readable is True
        assert root.writable is False
        assert root.deletable is False

    def test_writable_opt_in(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        root = sandbox.add_root(approved_dir, writable=True)
        assert root.writable is True

    def test_deletable_opt_in(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        root = sandbox.add_root(approved_dir, deletable=True)
        assert root.deletable is True

    def test_add_multiple_roots(self, sandbox: SandboxConfig, tmp_path: Path) -> None:
        dir_a = tmp_path / "alpha"
        dir_b = tmp_path / "beta"
        dir_a.mkdir()
        dir_b.mkdir()
        sandbox.add_root(dir_a)
        sandbox.add_root(dir_b)
        assert len(sandbox.get_roots()) == 2

    def test_add_root_path_is_canonical(
        self, sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        """Path with .. components is resolved to canonical form."""
        d = tmp_path / "workspace"
        d.mkdir()
        non_canonical = str(d / ".." / "workspace")
        root = sandbox.add_root(non_canonical)
        assert root.path == d.resolve()

    def test_add_duplicate_root_raises(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir)
        with pytest.raises(SandboxValidationError, match="already in the approved sandbox"):
            sandbox.add_root(approved_dir)

    def test_add_empty_path_raises(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="empty"):
            sandbox.add_root("")

    def test_add_whitespace_path_raises(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="empty"):
            sandbox.add_root("   ")


# ── System path blocking ──────────────────────────────────────────


class TestSystemPathBlocking:
    """Tests that system-critical paths cannot be added as roots."""

    def test_windows_directory_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\Windows")

    def test_windows_system32_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\Windows\\System32")

    def test_program_files_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\Program Files")

    def test_program_files_x86_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\Program Files (x86)")

    def test_appdata_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\Users\\user\\AppData")

    def test_recycle_bin_rejected(self, sandbox: SandboxConfig) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root("C:\\$Recycle.Bin")

    def test_normal_user_dir_accepted(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        """A normal user workspace directory must be accepted."""
        root = sandbox.add_root(approved_dir)
        assert root is not None


# ── remove_root ───────────────────────────────────────────────────


class TestRemoveRoot:
    """Tests for SandboxConfig.remove_root()."""

    def test_remove_existing_root(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir)
        result = sandbox.remove_root(approved_dir)
        assert result is True
        assert sandbox.is_empty()

    def test_remove_nonexistent_root_returns_false(
        self, sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        result = sandbox.remove_root(tmp_path / "nonexistent")
        assert result is False

    def test_remove_one_of_two_roots(
        self, sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        dir_a = tmp_path / "alpha"
        dir_b = tmp_path / "beta"
        dir_a.mkdir()
        dir_b.mkdir()
        sandbox.add_root(dir_a)
        sandbox.add_root(dir_b)
        sandbox.remove_root(dir_a)
        roots = sandbox.get_roots()
        assert len(roots) == 1
        assert roots[0].path.resolve() == dir_b.resolve()


# ── clear ────────────────────────────────────────────────────────


class TestClear:
    """Tests for SandboxConfig.clear()."""

    def test_clear_removes_all_roots(
        self, sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        dir_a = tmp_path / "alpha"
        dir_b = tmp_path / "beta"
        dir_a.mkdir()
        dir_b.mkdir()
        sandbox.add_root(dir_a)
        sandbox.add_root(dir_b)
        sandbox.clear()
        assert sandbox.is_empty()

    def test_clear_empty_sandbox_is_noop(self, sandbox: SandboxConfig) -> None:
        sandbox.clear()  # Must not raise
        assert sandbox.is_empty()


# ── Persistence ───────────────────────────────────────────────────


class TestPersistence:
    """Tests that SandboxConfig correctly persists and reloads roots."""

    def test_add_root_creates_persistence_file(
        self, persisted_sandbox: SandboxConfig, approved_dir: Path, tmp_path: Path
    ) -> None:
        persisted_sandbox.add_root(approved_dir)
        persistence_file = tmp_path / "sandbox.json"
        assert persistence_file.exists()

    def test_persisted_roots_reload(
        self, approved_dir: Path, tmp_path: Path
    ) -> None:
        """Roots added in one instance are present after reloading."""
        persistence_file = tmp_path / "sandbox.json"
        config_a = SandboxConfig(persistence_path=persistence_file)
        config_a.add_root(approved_dir)

        # Create a new instance pointing to same file
        config_b = SandboxConfig(persistence_path=persistence_file)
        roots = config_b.get_roots()
        assert len(roots) == 1
        assert roots[0].path.resolve() == approved_dir.resolve()

    def test_persisted_permissions_reload(
        self, approved_dir: Path, tmp_path: Path
    ) -> None:
        persistence_file = tmp_path / "sandbox.json"
        config_a = SandboxConfig(persistence_path=persistence_file)
        config_a.add_root(approved_dir, readable=True, writable=True, deletable=False)

        config_b = SandboxConfig(persistence_path=persistence_file)
        root = config_b.get_roots()[0]
        assert root.readable is True
        assert root.writable is True
        assert root.deletable is False

    def test_remove_root_updates_persistence(
        self, approved_dir: Path, tmp_path: Path
    ) -> None:
        persistence_file = tmp_path / "sandbox.json"
        config_a = SandboxConfig(persistence_path=persistence_file)
        config_a.add_root(approved_dir)
        config_a.remove_root(approved_dir)

        config_b = SandboxConfig(persistence_path=persistence_file)
        assert config_b.is_empty()

    def test_clear_updates_persistence(
        self, approved_dir: Path, tmp_path: Path
    ) -> None:
        persistence_file = tmp_path / "sandbox.json"
        config_a = SandboxConfig(persistence_path=persistence_file)
        config_a.add_root(approved_dir)
        config_a.clear()

        config_b = SandboxConfig(persistence_path=persistence_file)
        assert config_b.is_empty()

    def test_missing_persistence_file_starts_empty(
        self, tmp_path: Path
    ) -> None:
        nonexistent = tmp_path / "does_not_exist" / "sandbox.json"
        config = SandboxConfig(persistence_path=nonexistent)
        assert config.is_empty()

    def test_corrupted_persistence_file_starts_empty(
        self, tmp_path: Path
    ) -> None:
        persistence_file = tmp_path / "sandbox.json"
        persistence_file.write_text("CORRUPTED JSON{{", encoding="utf-8")
        config = SandboxConfig(persistence_path=persistence_file)
        assert config.is_empty()

    def test_no_persistence_path_is_in_memory_only(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        """In-memory mode — no files touched."""
        sandbox.add_root(approved_dir)
        # No file should be created anywhere
        # (can't directly test, but ensure no exception raised)
        assert not sandbox.is_empty()


# ── list_roots ────────────────────────────────────────────────────


class TestListRoots:
    """Tests for the serializable list_roots() method (used by GUI)."""

    def test_list_roots_empty(self, sandbox: SandboxConfig) -> None:
        assert sandbox.list_roots() == []

    def test_list_roots_has_correct_keys(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir, readable=True, writable=True)
        entries = sandbox.list_roots()
        assert len(entries) == 1
        entry = entries[0]
        assert "path" in entry
        assert "readable" in entry
        assert "writable" in entry
        assert "deletable" in entry

    def test_list_roots_values(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir, readable=True, writable=False, deletable=False)
        entry = sandbox.list_roots()[0]
        assert entry["readable"] is True
        assert entry["writable"] is False
        assert entry["deletable"] is False

    def test_list_roots_path_is_string(
        self, sandbox: SandboxConfig, approved_dir: Path
    ) -> None:
        sandbox.add_root(approved_dir)
        entry = sandbox.list_roots()[0]
        assert isinstance(entry["path"], str)


# ── Thread safety ─────────────────────────────────────────────────


class TestThreadSafety:
    """Tests that concurrent add_root operations are safe."""

    def test_concurrent_add_root(self, tmp_path: Path) -> None:
        """100 threads each adding a distinct root must not corrupt state."""
        dirs = [tmp_path / f"dir_{i}" for i in range(100)]
        for d in dirs:
            d.mkdir()

        config = SandboxConfig(persistence_path=None)
        errors: list[Exception] = []

        def add(d: Path) -> None:
            try:
                config.add_root(d)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=add, args=(d,)) for d in dirs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert len(config.get_roots()) == 100


# ── Drive normalization ───────────────────────────────────────────


class TestDriveNormalization:
    """Tests for Windows drive letter case normalization."""

    def test_lowercase_drive_normalized_to_upper(self) -> None:
        result = _normalize_drive(Path("c:\\Users\\test"))
        assert str(result).startswith("C:")

    def test_uppercase_drive_unchanged(self) -> None:
        result = _normalize_drive(Path("C:\\Users\\test"))
        assert str(result).startswith("C:")

    def test_non_drive_path_unchanged(self) -> None:
        path = Path("/usr/local/bin")
        result = _normalize_drive(path)
        assert result == path


# ── create_default_sandbox ────────────────────────────────────────


class TestCreateDefaultSandbox:
    """Tests for the create_default_sandbox factory."""

    def test_factory_returns_sandbox_config(self, tmp_path: Path) -> None:
        config = create_default_sandbox(persistence_path=tmp_path / "sb.json")
        assert isinstance(config, SandboxConfig)

    def test_factory_starts_empty(self, tmp_path: Path) -> None:
        config = create_default_sandbox(persistence_path=tmp_path / "sb.json")
        assert config.is_empty()

    def test_factory_default_path_does_not_crash(self) -> None:
        """With no args, the factory must not raise (even if file doesn't exist)."""
        # We can't test with the real ~/.sentinelai path, so just check
        # that passing an explicit path works without error.
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".json", delete=True) as f:
            path = Path(f.name)
        # File doesn't exist now
        config = create_default_sandbox(persistence_path=path)
        assert isinstance(config, SandboxConfig)


# ── SandboxValidationError ────────────────────────────────────────


class TestSandboxValidationError:
    """Tests for the SandboxValidationError exception."""

    def test_reason_attribute(self) -> None:
        err = SandboxValidationError("test reason")
        assert err.reason == "test reason"
        assert str(err) == "test reason"

    def test_is_exception(self) -> None:
        assert issubclass(SandboxValidationError, Exception)
