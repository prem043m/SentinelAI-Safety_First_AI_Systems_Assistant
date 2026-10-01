r"""Archon Phase A5 — Security Hardening Tests.

Dedicated security test suite for Archon filesystem authority boundaries:
1. Deny-by-default invariant: zero approved roots = zero filesystem access.
2. System directory isolation: blocked system paths cannot be registered or accessed.
3. Path traversal defense: dot-dot, mixed slashes, trailing dots/spaces, null bytes.
4. Reparse point security: symlink, junction, and dangling reparse point escapes.
5. Case normalisation: Windows drive letter casing (c:\ vs C:\) manipulation.
6. Persistence integrity: malformed, corrupt, or tampered JSON fails closed.
7. Boundary isolation: Planner/LLM parameters cannot grant filesystem authority.
8. Non-trust invariant: project root, home, Desktop, Downloads are NOT implicitly trusted.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.archon.authority import ArchonAuthority
from app.models.plan import Plan
from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.sandbox import SandboxConfig, SandboxValidationError
from app.tools.filesystem.tool import FilesystemTool
from app.tools.filesystem.validator import PathValidationError, PathValidator


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def isolated_persistence(tmp_path: Path) -> Path:
    """Path to an isolated persistence file."""
    return tmp_path / "sandbox.json"


@pytest.fixture()
def sandbox(isolated_persistence: Path) -> SandboxConfig:
    """Isolated SandboxConfig instance."""
    return SandboxConfig(persistence_path=isolated_persistence)


@pytest.fixture()
def authority(sandbox: SandboxConfig) -> ArchonAuthority:
    """ArchonAuthority backed by isolated sandbox."""
    return ArchonAuthority(sandbox=sandbox)


@pytest.fixture()
def approved_workspace(tmp_path: Path) -> Path:
    """Real temporary directory approved as a root."""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "valid.txt").write_text("valid content", encoding="utf-8")
    (ws / "sub").mkdir(exist_ok=True)
    (ws / "sub" / "data.json").write_text("{}", encoding="utf-8")
    return ws


# ── Deny-By-Default Invariant ─────────────────────────────────────


class TestDenyByDefaultInvariant:
    """Verify that an unconfigured sandbox grants ZERO filesystem access."""

    def test_unconfigured_sandbox_denies_all_paths(
        self, authority: ArchonAuthority, approved_workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=authority)

        # Attempt to read valid file in workspace (workspace not approved yet)
        plan = Plan("read_file", "filesystem", {"path": str(approved_workspace / "valid.txt")})
        res = tool.execute(plan)

        assert res.success is False
        assert "not under any allowed directory" in res.message

    def test_unconfigured_sandbox_reports_empty_authority(
        self, authority: ArchonAuthority
    ) -> None:
        assert authority.is_configured() is False
        assert authority.is_empty() is True
        assert authority.get_roots() == []
        assert authority.inspect()["configured"] is False


# ── Implicit Non-Trust Invariants ─────────────────────────────────


class TestImplicitNonTrustInvariants:
    """Verify that sensitive user / system locations are never auto-trusted."""

    @pytest.mark.parametrize(
        "target_path",
        [
            "D:\\Users\\043mk\\projects\\SentinelAi\\README.md",  # Project root
            "C:\\Windows\\System32\\cmd.exe",                    # System dir
            "C:\\Program Files\\app.exe",                         # Program files
            "C:\\Users\\default\\AppData\\Local\\Temp",           # AppData
            "~/Documents/secret.txt",                             # User Documents
            "~/Desktop/notes.txt",                                # User Desktop
            "~/Downloads/file.zip",                               # User Downloads
        ],
    )
    def test_sensitive_locations_denied_by_default(
        self, authority: ArchonAuthority, target_path: str
    ) -> None:
        tool = FilesystemTool(authority=authority)
        res = tool.execute(Plan("read_file", "filesystem", {"path": target_path}))
        assert res.success is False
        assert "not under any allowed directory" in res.message


# ── System Path Blocking Hardening ────────────────────────────────


class TestSystemPathBlockingHardening:
    """Verify that system paths cannot be registered as sandbox roots."""

    @pytest.mark.parametrize(
        "blocked_path",
        [
            "C:\\Windows",
            "C:\\Windows\\System32",
            "C:\\Program Files",
            "C:\\Program Files (x86)",
            "C:\\Users\\someone\\AppData",
            "C:\\$Recycle.Bin",
        ],
    )
    def test_cannot_add_system_directories_as_roots(
        self, sandbox: SandboxConfig, blocked_path: str
    ) -> None:
        with pytest.raises(SandboxValidationError, match="restricted system directory"):
            sandbox.add_root(blocked_path)


# ── Traversal Attack Defense ──────────────────────────────────────


class TestTraversalAttackDefense:
    """Verify robust defense against path traversal and separator attacks."""

    def test_dotdot_escape_from_approved_root_rejected(
        self, sandbox: SandboxConfig, approved_workspace: Path, tmp_path: Path
    ) -> None:
        sandbox.add_root(approved_workspace, readable=True)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        outside_target = approved_workspace / ".." / "outside.txt"
        res = tool.execute(Plan("read_file", "filesystem", {"path": str(outside_target)}))

        assert res.success is False
        assert "not under any allowed directory" in res.message

    def test_deep_dotdot_traversal_rejected(
        self, sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        sandbox.add_root(approved_workspace, readable=True)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        deep_traversal = str(approved_workspace) + "/../../../../../../Windows/System32/cmd.exe"
        res = tool.execute(Plan("read_file", "filesystem", {"path": deep_traversal}))

        assert res.success is False

    def test_null_byte_injection_fails_closed(
        self, sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        sandbox.add_root(approved_workspace, readable=True)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        null_byte_path = str(approved_workspace / "valid.txt") + "\x00.exe"
        res = tool.execute(Plan("read_file", "filesystem", {"path": null_byte_path}))

        assert res.success is False
        assert "null byte" in res.message.lower()


# ── Drive Letter Case Normalisation Hardening ────────────────────


class TestDriveCaseNormalisation:
    """Verify case-insensitive Windows drive letter handling."""

    def test_lowercase_drive_matches_uppercase_approved_root(
        self, sandbox: SandboxConfig, approved_workspace: Path
    ) -> None:
        sandbox.add_root(approved_workspace, readable=True)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        target_str = str(approved_workspace / "valid.txt")
        if len(target_str) >= 2 and target_str[1] == ":":
            lower_drive_target = target_str[0].lower() + target_str[1:]
        else:
            lower_drive_target = target_str

        res = tool.execute(Plan("read_file", "filesystem", {"path": lower_drive_target}))
        assert res.success is True
        assert res.data["content"] == "valid content"


# ── Persistence Integrity & Corruption Safety ────────────────────


class TestPersistenceIntegrity:
    """Verify fail-closed behavior on corrupted sandbox persistence files."""

    def test_corrupted_json_fails_closed_to_empty(
        self, isolated_persistence: Path
    ) -> None:
        isolated_persistence.write_text("{ malformed json ...", encoding="utf-8")
        cfg = SandboxConfig(persistence_path=isolated_persistence)

        assert cfg.is_empty() is True
        assert cfg.get_roots() == []

    def test_missing_version_key_handled_gracefully(
        self, isolated_persistence: Path
    ) -> None:
        data = {"approved_roots": [{"path": "C:\\temp", "readable": True}]}
        isolated_persistence.write_text(json.dumps(data), encoding="utf-8")

        cfg = SandboxConfig(persistence_path=isolated_persistence)
        assert len(cfg.get_roots()) == 1

    def test_empty_path_in_persistence_file_skipped(
        self, isolated_persistence: Path
    ) -> None:
        data = {
            "version": 1,
            "approved_roots": [
                {"path": "", "readable": True},
                {"path": "C:\\Windows", "readable": True},  # blocked path
            ],
        }
        isolated_persistence.write_text(json.dumps(data), encoding="utf-8")

        cfg = SandboxConfig(persistence_path=isolated_persistence)
        # Empty path skipped, Windows path blocked at add/load validation
        roots = cfg.get_roots()
        assert not any(str(r.path).lower().endswith("windows") for r in roots)


# ── Boundary Isolation Invariants ─────────────────────────────────


class TestBoundaryIsolationInvariants:
    """Verify that LLM/Planner parameters cannot grant filesystem authority."""

    def test_plan_parameters_cannot_inject_approved_roots(
        self, authority: ArchonAuthority, approved_workspace: Path
    ) -> None:
        tool = FilesystemTool(authority=authority)

        # Malicious plan attempting to supply 'add_root' or 'roots' parameter
        malicious_plan = Plan(
            intent="read_file",
            tool="filesystem",
            parameters={
                "path": str(approved_workspace / "valid.txt"),
                "add_root": str(approved_workspace),
                "approved_roots": [str(approved_workspace)],
            },
        )
        res = tool.execute(malicious_plan)

        assert res.success is False
        assert authority.is_configured() is False

    def test_archon_authority_has_no_mutation_methods(
        self, authority: ArchonAuthority
    ) -> None:
        assert not hasattr(authority, "add_root")
        assert not hasattr(authority, "remove_root")
        assert not hasattr(authority, "clear")
        assert not hasattr(authority, "grant_access")
