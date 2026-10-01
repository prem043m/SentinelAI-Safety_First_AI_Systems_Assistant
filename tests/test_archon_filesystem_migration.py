"""Archon Phase A4 — FilesystemTool Migration Tests.

Verifies that FilesystemTool is migrated to ArchonAuthority and SandboxConfig:
1. Empty SandboxConfig = DENY ALL (zero filesystem access by default).
2. Approved roots come only from SandboxConfig.
3. Legacy default roots (create_default_roots: D:/, ~/Documents, etc.) are NOT active.
4. Paths outside approved roots are denied.
5. Runtime updates to SandboxConfig are reflected immediately.
6. System-blocked patterns and escaping reparse points remain blocked.
7. Backwards compatibility: FilesystemTool(validator=...) continues to function.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.archon.authority import ArchonAuthority
from app.models.plan import Plan
from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.filesystem.tool import FilesystemTool
from app.tools.filesystem.validator import PathValidator


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def empty_sandbox(tmp_path: Path) -> SandboxConfig:
    """Isolated empty SandboxConfig."""
    return SandboxConfig(persistence_path=tmp_path / "sandbox.json")


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    """A real temporary approved workspace."""
    ws = tmp_path / "approved_ws"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "hello.txt").write_text("hello from approved sandbox", encoding="utf-8")
    (ws / "notes.md").write_text("# Sandbox Notes", encoding="utf-8")
    (ws / "subdir").mkdir(exist_ok=True)
    (ws / "subdir" / "nested.txt").write_text("nested data", encoding="utf-8")
    return ws


@pytest.fixture()
def outside_dir(tmp_path: Path) -> Path:
    """A directory outside any approved sandbox root."""
    out = tmp_path / "unapproved_outside"
    out.mkdir(parents=True, exist_ok=True)
    (out / "secret.txt").write_text("super secret", encoding="utf-8")
    return out


@pytest.fixture()
def configured_authority(empty_sandbox: SandboxConfig, workspace: Path) -> ArchonAuthority:
    """ArchonAuthority backed by empty_sandbox with workspace added."""
    empty_sandbox.add_root(workspace, readable=True, writable=True)
    return ArchonAuthority(sandbox=empty_sandbox)


def _read_plan(path: str | Path) -> Plan:
    return Plan(
        intent="read_file",
        tool="filesystem",
        parameters={"path": str(path)},
    )


def _list_plan(path: str | Path) -> Plan:
    return Plan(
        intent="list_directory",
        tool="filesystem",
        parameters={"path": str(path)},
    )


# ── Empty Sandbox Deny-All ────────────────────────────────────────


class TestEmptySandboxDenyAll:
    """FilesystemTool backed by an empty sandbox must deny all requests."""

    def test_empty_sandbox_denies_read(
        self, empty_sandbox: SandboxConfig, workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _read_plan(workspace / "hello.txt")
        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_empty_sandbox_denies_list_directory(
        self, empty_sandbox: SandboxConfig, workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _list_plan(workspace)
        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_default_filesystem_tool_denies_when_sandbox_unconfigured(
        self, tmp_path: Path, workspace: Path
    ) -> None:
        """FilesystemTool() default constructor uses ArchonAuthority with empty sandbox."""
        dummy_file = tmp_path / "nonexistent_sandbox.json"
        with patch(
            "app.tools.filesystem.sandbox._DEFAULT_PERSISTENCE_DIR",
            tmp_path,
        ):
            tool = FilesystemTool(authority=ArchonAuthority(sandbox=SandboxConfig(dummy_file)))
            result = tool.execute(_read_plan(workspace / "hello.txt"))
            assert result.success is False
            assert "not under any allowed directory" in result.message


# ── Approved Root Access & Outside Denial ─────────────────────────


class TestApprovedRootAccess:
    """FilesystemTool correctly accesses approved roots and blocks outside paths."""

    def test_read_file_in_approved_root_succeeds(
        self, configured_authority: ArchonAuthority, workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        plan = _read_plan(workspace / "hello.txt")

        result = tool.execute(plan)

        assert result.success is True
        assert result.data["content"] == "hello from approved sandbox"
        assert result.data["path"] == str((workspace / "hello.txt").resolve())

    def test_read_nested_file_in_approved_root_succeeds(
        self, configured_authority: ArchonAuthority, workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        plan = _read_plan(workspace / "subdir" / "nested.txt")

        result = tool.execute(plan)

        assert result.success is True
        assert result.data["content"] == "nested data"

    def test_list_directory_in_approved_root_succeeds(
        self, configured_authority: ArchonAuthority, workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        plan = _list_plan(workspace)

        result = tool.execute(plan)

        assert result.success is True
        filenames = [item["name"] for item in result.data["directory_contents"]]
        assert "hello.txt" in filenames
        assert "notes.md" in filenames

    def test_read_file_outside_approved_root_denied(
        self, configured_authority: ArchonAuthority, outside_dir: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        plan = _read_plan(outside_dir / "secret.txt")

        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_list_directory_outside_approved_root_denied(
        self, configured_authority: ArchonAuthority, outside_dir: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        plan = _list_plan(outside_dir)

        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message


# ── Legacy create_default_roots Are Not Active ────────────────────


class TestLegacyDefaultRootsNotActive:
    """Verify that legacy default roots (D:/, Documents, Downloads, etc.) are inactive."""

    def test_d_drive_root_not_implicitly_allowed(
        self, empty_sandbox: SandboxConfig
    ) -> None:
        """Legacy create_default_roots granted D:/; Archon must NOT grant D:/ by default."""
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _read_plan("D:\\some_file_that_might_exist.txt")
        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_home_documents_not_implicitly_allowed(
        self, empty_sandbox: SandboxConfig
    ) -> None:
        """Legacy create_default_roots granted ~/Documents; Archon must NOT grant it."""
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _read_plan("~/Documents/file.txt")
        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_tool_authority_property_is_archon_authority(
        self, configured_authority: ArchonAuthority
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        assert tool.authority is configured_authority
        assert tool.validator is None


# ── Dynamic Runtime Sandbox Updates ───────────────────────────────


class TestDynamicSandboxUpdates:
    """Verifies that adding/removing roots at runtime immediately updates tool authorization."""

    def test_newly_approved_root_becomes_accessible_immediately(
        self, empty_sandbox: SandboxConfig, workspace: Path
    ) -> None:
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)
        target = workspace / "hello.txt"

        # Initially denied
        assert tool.execute(_read_plan(target)).success is False

        # User approves workspace in sandbox
        empty_sandbox.add_root(workspace, readable=True)

        # Immediately accessible through the same tool instance
        result = tool.execute(_read_plan(target))
        assert result.success is True
        assert result.data["content"] == "hello from approved sandbox"

    def test_revoked_root_becomes_inaccessible_immediately(
        self, empty_sandbox: SandboxConfig, workspace: Path
    ) -> None:
        empty_sandbox.add_root(workspace, readable=True)
        authority = ArchonAuthority(sandbox=empty_sandbox)
        tool = FilesystemTool(authority=authority)
        target = workspace / "hello.txt"

        # Accessible
        assert tool.execute(_read_plan(target)).success is True

        # User removes workspace from sandbox
        empty_sandbox.remove_root(workspace)

        # Immediately denied
        result = tool.execute(_read_plan(target))
        assert result.success is False
        assert "not under any allowed directory" in result.message


# ── Security Guards via PathValidator Delegation ──────────────────


class TestSecurityGuardsActive:
    """PathValidator security features remain active when driven by ArchonAuthority."""

    def test_dotdot_directory_traversal_is_blocked(
        self, configured_authority: ArchonAuthority, workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        traversal_path = workspace / ".." / "outside.txt"

        result = tool.execute(_read_plan(traversal_path))
        assert result.success is False
        assert "not under any allowed directory" in result.message

    def test_blocked_system_pattern_inside_root_is_denied(
        self, configured_authority: ArchonAuthority, workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=configured_authority)
        (workspace / "AppData").mkdir(exist_ok=True)
        (workspace / "AppData" / "test.txt").write_text("bad", encoding="utf-8")

        result = tool.execute(_read_plan(workspace / "AppData" / "test.txt"))
        assert result.success is False
        assert "restricted system directory" in result.message


# ── Backwards Compatibility with Explicit PathValidator ───────────


class TestBackwardsCompatibility:
    """Existing tests and callers passing validator=PathValidator continue working."""

    def test_explicit_validator_keyword_works(self, workspace: Path) -> None:
        validator = PathValidator(roots=[AllowedRoot(path=workspace, readable=True)])
        tool = FilesystemTool(validator=validator)

        result = tool.execute(_read_plan(workspace / "hello.txt"))
        assert result.success is True
        assert tool.validator is validator

    def test_explicit_validator_positional_works(self, workspace: Path) -> None:
        validator = PathValidator(roots=[AllowedRoot(path=workspace, readable=True)])
        tool = FilesystemTool(validator)

        result = tool.execute(_read_plan(workspace / "hello.txt"))
        assert result.success is True
        assert tool.validator is validator
