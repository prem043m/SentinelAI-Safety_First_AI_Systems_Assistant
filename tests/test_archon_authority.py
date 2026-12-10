"""Archon A3 — ArchonAuthority unit and integration tests.

Tests the ArchonAuthority facade:
- Initialization with explicit / default SandboxConfig
- Empty vs configured sandbox inspection
- get_roots, list_roots, inspect API behaviors
- Delegation of validate_path to PathValidator
- Structured check_authorization results
- Absence of root-mutation mechanisms on ArchonAuthority
- Fail-closed behavior on unconfigured sandboxes, outside paths, and invalid operations
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from app.archon.authority import ArchonAuthority, ArchonAuthorizationResult
from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.filesystem.validator import PathValidationError, ValidatedPath


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def empty_sandbox(tmp_path: Path) -> SandboxConfig:
    """An empty sandbox backed by an isolated temporary JSON path."""
    return SandboxConfig(persistence_path=tmp_path / "sandbox.json")


@pytest.fixture()
def in_memory_empty_sandbox() -> SandboxConfig:
    """An in-memory empty sandbox."""
    return SandboxConfig(persistence_path=None)


@pytest.fixture()
def approved_workspace(tmp_path: Path) -> Path:
    """A real temporary directory with a test file."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "sample.txt").write_text("hello archon", encoding="utf-8")
    (ws / "nested").mkdir()
    (ws / "nested" / "doc.md").write_text("# doc", encoding="utf-8")
    return ws


@pytest.fixture()
def configured_sandbox(
    tmp_path: Path, approved_workspace: Path
) -> SandboxConfig:
    """A sandbox with one approved root (read+write)."""
    cfg = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
    cfg.add_root(approved_workspace, readable=True, writable=True)
    return cfg


# ── Initialization & Basic Inspection ────────────────────────────


class TestAuthorityInitialization:
    """Tests for ArchonAuthority initialization and basic inspection."""

    def test_init_with_explicit_sandbox(
        self, empty_sandbox: SandboxConfig
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        assert authority.sandbox_config is empty_sandbox

    def test_init_with_default_sandbox_isolated(self, tmp_path: Path) -> None:
        """Default init loads create_default_sandbox without crashing."""
        dummy_file = tmp_path / "dummy_sandbox.json"
        with patch(
            "app.archon.authority.create_default_sandbox",
            return_value=SandboxConfig(persistence_path=dummy_file),
        ) as mock_create:
            authority = ArchonAuthority()
            mock_create.assert_called_once()
            assert isinstance(authority.sandbox_config, SandboxConfig)

    def test_empty_sandbox_reports_not_configured(
        self, empty_sandbox: SandboxConfig
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        assert authority.is_configured() is False
        assert authority.is_empty() is True
        assert authority.get_roots() == []
        assert authority.list_roots() == []

    def test_configured_sandbox_reports_configured(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        assert authority.is_configured() is True
        assert authority.is_empty() is False

        roots = authority.get_roots()
        assert len(roots) == 1
        assert roots[0].path == approved_workspace.resolve()
        assert roots[0].readable is True
        assert roots[0].writable is True
        assert roots[0].deletable is False


# ── Inspect API ───────────────────────────────────────────────────


class TestAuthorityInspect:
    """Tests for the inspect() diagnostic and audit method."""

    def test_inspect_empty_sandbox(
        self, empty_sandbox: SandboxConfig
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        data = authority.inspect()

        assert data["configured"] is False
        assert data["root_count"] == 0
        assert data["roots"] == []

    def test_inspect_configured_sandbox(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        data = authority.inspect()

        assert data["configured"] is True
        assert data["root_count"] == 1
        assert len(data["roots"]) == 1

        root_info = data["roots"][0]
        assert root_info["path"] == str(approved_workspace.resolve())
        assert root_info["readable"] is True
        assert root_info["writable"] is True
        assert root_info["deletable"] is False

    def test_inspect_output_is_json_serializable(
        self, configured_sandbox: SandboxConfig
    ) -> None:
        import json

        authority = ArchonAuthority(sandbox=configured_sandbox)
        data = authority.inspect()
        serialized = json.dumps(data)
        assert isinstance(serialized, str)


# ── validate_path Delegation ──────────────────────────────────────


class TestAuthorityValidatePath:
    """Tests that validate_path delegates faithfully to PathValidator."""

    def test_allowed_path_returns_validated_path(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        target = approved_workspace / "sample.txt"

        validated = authority.validate_path(target, FileOperation.READ)
        assert isinstance(validated, ValidatedPath)
        assert validated.canonical == target.resolve()
        assert validated.root.path == approved_workspace.resolve()
        assert validated.original == str(target)

    def test_string_operation_converted_correctly(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        target = approved_workspace / "sample.txt"

        validated = authority.validate_path(str(target), "read")
        assert isinstance(validated, ValidatedPath)

        validated_write = authority.validate_path(str(target), "WRITE")
        assert isinstance(validated_write, ValidatedPath)

    def test_outside_path_raises_path_validation_error(
        self, configured_sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        outside_file = tmp_path / "outside.txt"
        outside_file.write_text("evil", encoding="utf-8")

        with pytest.raises(PathValidationError, match="not under any allowed directory"):
            authority.validate_path(outside_file, FileOperation.READ)

    def test_unconfigured_sandbox_denies_all_paths(
        self, empty_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        target = approved_workspace / "sample.txt"

        with pytest.raises(PathValidationError, match="not under any allowed directory"):
            authority.validate_path(target, FileOperation.READ)

    def test_permission_denied_raises(
        self, tmp_path: Path, approved_workspace: Path
    ) -> None:
        # Create a read-only root
        cfg = SandboxConfig(persistence_path=tmp_path / "sandbox.json")
        cfg.add_root(approved_workspace, readable=True, writable=False)
        authority = ArchonAuthority(sandbox=cfg)

        target = approved_workspace / "new_file.txt"
        with pytest.raises(PathValidationError, match="Write access is not permitted"):
            authority.validate_path(target, FileOperation.WRITE)

    def test_invalid_operation_string_raises(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        with pytest.raises(PathValidationError, match="Invalid filesystem operation"):
            authority.validate_path(approved_workspace / "sample.txt", "execute")

    def test_invalid_operation_type_raises(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        with pytest.raises(PathValidationError, match="Expected FileOperation or str"):
            authority.validate_path(approved_workspace / "sample.txt", 123)  # type: ignore


# ── check_authorization API ───────────────────────────────────────


class TestAuthorityCheckAuthorization:
    """Tests for the non-raising check_authorization method."""

    def test_allowed_path_returns_positive_result(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        target = approved_workspace / "sample.txt"

        res = authority.check_authorization(target, FileOperation.READ)
        assert isinstance(res, ArchonAuthorizationResult)
        assert res.allowed is True
        assert res.canonical_path == target.resolve()
        assert res.root is not None
        assert res.root.path == approved_workspace.resolve()
        assert res.operation == FileOperation.READ
        assert "authorized" in res.reason.lower()

    def test_outside_path_returns_denial_result(
        self, configured_sandbox: SandboxConfig, tmp_path: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        outside_file = tmp_path / "secret.txt"

        res = authority.check_authorization(outside_file, FileOperation.READ)
        assert isinstance(res, ArchonAuthorizationResult)
        assert res.allowed is False
        assert res.canonical_path is None
        assert res.root is None
        assert res.operation == FileOperation.READ
        assert "not under any allowed directory" in res.reason

    def test_empty_sandbox_returns_denial_result(
        self, empty_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        res = authority.check_authorization(
            approved_workspace / "sample.txt", FileOperation.READ
        )
        assert res.allowed is False
        assert "not under any allowed directory" in res.reason

    def test_invalid_operation_returns_denial_result(
        self, configured_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=configured_sandbox)
        res = authority.check_authorization(
            approved_workspace / "sample.txt", "unsupported_op"
        )
        assert res.allowed is False
        assert "Invalid filesystem operation" in res.reason


# ── Architectural Boundary Invariants ─────────────────────────────


class TestAuthoritySecurityInvariants:
    """Verify that ArchonAuthority adheres to the security architecture."""

    def test_no_direct_mutation_api_on_authority(self) -> None:
        """ArchonAuthority must NOT expose add_root, remove_root, or clear."""
        authority = ArchonAuthority(sandbox=SandboxConfig(persistence_path=None))
        assert not hasattr(authority, "add_root")
        assert not hasattr(authority, "remove_root")
        assert not hasattr(authority, "clear")

    def test_no_filesystem_io_methods_on_authority(self) -> None:
        """ArchonAuthority must NOT expose read_file, write_file, execute, etc."""
        authority = ArchonAuthority(sandbox=SandboxConfig(persistence_path=None))
        forbidden_methods = [
            "read_file",
            "write_file",
            "delete_file",
            "list_dir",
            "list_directory",
            "execute",
            "run",
        ]
        for name in forbidden_methods:
            assert not hasattr(authority, name), f"Authority must not have {name}"

    def test_dynamic_root_updates_reflected_immediately(
        self, in_memory_empty_sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        """Mutating the underlying SandboxConfig is reflected immediately in authority."""
        authority = ArchonAuthority(sandbox=in_memory_empty_sandbox)
        target = approved_workspace / "sample.txt"

        # Initially empty -> denied
        assert authority.is_configured() is False
        assert authority.check_authorization(target).allowed is False

        # Add root to backing config -> allowed immediately
        in_memory_empty_sandbox.add_root(approved_workspace, readable=True)
        assert authority.is_configured() is True
        assert authority.check_authorization(target).allowed is True
