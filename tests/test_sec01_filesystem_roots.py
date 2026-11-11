"""Regression tests for SEC-01: Removal of hardcoded D: drive default approval.

Verifies:
1. D:/ is not automatically approved in create_default_roots or SandboxConfig.
2. An explicit subfolder (e.g. D:/testing or any specific path) can be approved explicitly.
3. A file inside an approved root can be read when READ is granted.
4. A file outside approved roots is denied.
5. WRITE and DELETE permissions are independently enforced.
6. Empty or missing configuration fails closed and does not grant unrestricted access.
7. Existing valid user configurations continue to work.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from app.archon.authority import ArchonAuthority
from app.models.plan import Plan
from app.tools.filesystem.config import (
    AllowedRoot,
    FileOperation,
    create_default_roots,
)
from app.tools.filesystem.sandbox import SandboxConfig
from app.tools.filesystem.tool import FilesystemTool
from app.tools.filesystem.validator import PathValidationError, PathValidator


def _read_plan(path_str: str) -> Plan:
    return Plan(
        intent="read_file",
        tool="filesystem",
        parameters={"path": path_str},
    )


class TestSEC01FilesystemRoots:
    """SEC-01 Regression Suite: Root approval and boundary checks."""

    def test_d_drive_not_automatically_approved_in_default_roots(self) -> None:
        """Requirement: D:/ is not automatically approved in create_default_roots()."""
        roots = create_default_roots()
        for root in roots:
            assert root.path != Path("D:/")
            assert root.path != Path("D:\\")
            assert len(root.path.parts) > 1 or root.path.parts[0] not in ("D:\\", "D:/")

    def test_d_drive_not_automatically_approved_in_sandbox(self, tmp_path: Path) -> None:
        """Requirement: D:/ is not implicitly approved by SandboxConfig."""
        cfg_file = tmp_path / "sandbox.json"
        sandbox = SandboxConfig(persistence_path=cfg_file)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _read_plan("D:\\some_arbitrary_file.txt")
        result = tool.execute(plan)

        assert result.success is False
        assert "not under any allowed directory" in result.message.lower()

    def test_specific_subfolder_can_be_approved_explicitly(self, tmp_path: Path) -> None:
        """Requirement: Specific subfolder (e.g. D:/testing or tmp_path) can be approved explicitly."""
        custom_dir = tmp_path / "testing"
        custom_dir.mkdir()
        sample_file = custom_dir / "sample.txt"
        sample_file.write_text("Explicit Approval Content", encoding="utf-8")

        cfg_file = tmp_path / "sandbox.json"
        sandbox = SandboxConfig(persistence_path=cfg_file)
        sandbox.add_root(path=custom_dir, readable=True, writable=False, deletable=False)

        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        plan = _read_plan(str(sample_file))
        result = tool.execute(plan)

        assert result.success is True
        assert result.data is not None
        assert result.data["content"] == "Explicit Approval Content"

    def test_file_inside_approved_root_can_be_read_when_read_granted(self, tmp_path: Path) -> None:
        """Requirement: A file inside an approved root can be read when READ is granted."""
        docs_dir = tmp_path / "docs"
        docs_dir.mkdir()
        doc_file = docs_dir / "notes.txt"
        doc_file.write_text("Authorized notes", encoding="utf-8")

        validator = PathValidator(
            roots=[AllowedRoot(path=docs_dir, readable=True, writable=False, deletable=False)]
        )
        tool = FilesystemTool(validator=validator)

        result = tool.execute(_read_plan(str(doc_file)))
        assert result.success is True
        assert result.data is not None
        assert result.data["content"] == "Authorized notes"

    def test_file_outside_approved_roots_is_denied(self, tmp_path: Path) -> None:
        """Requirement: A file outside approved roots is denied access."""
        approved_dir = tmp_path / "approved"
        approved_dir.mkdir()

        secret_dir = tmp_path / "secrets"
        secret_dir.mkdir()
        secret_file = secret_dir / "passwords.txt"
        secret_file.write_text("supersecret", encoding="utf-8")

        validator = PathValidator(
            roots=[AllowedRoot(path=approved_dir, readable=True, writable=False, deletable=False)]
        )
        tool = FilesystemTool(validator=validator)

        result = tool.execute(_read_plan(str(secret_file)))
        assert result.success is False
        assert "not under any allowed directory" in result.message.lower()

    def test_write_and_delete_permissions_are_independently_enforced(self, tmp_path: Path) -> None:
        """Requirement: WRITE and DELETE permissions are independently enforced."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        test_file = work_dir / "data.txt"
        test_file.write_text("data", encoding="utf-8")

        # 1. Read-only root denies write and delete
        readonly_root = AllowedRoot(path=work_dir, readable=True, writable=False, deletable=False)
        val_readonly = PathValidator(roots=[readonly_root])

        # Read succeeds
        val_readonly.validate(str(test_file), FileOperation.READ)

        # Write is denied
        with pytest.raises(PathValidationError) as exc_write:
            val_readonly.validate(str(test_file), FileOperation.WRITE)
        assert "Write access is not permitted" in str(exc_write.value)

        # Delete is denied
        with pytest.raises(PathValidationError) as exc_del:
            val_readonly.validate(str(test_file), FileOperation.DELETE)
        assert "Delete access is not permitted" in str(exc_del.value)

        # 2. Read-Write (no delete) allows write, denies delete
        rw_root = AllowedRoot(path=work_dir, readable=True, writable=True, deletable=False)
        val_rw = PathValidator(roots=[rw_root])

        val_rw.validate(str(test_file), FileOperation.READ)
        val_rw.validate(str(test_file), FileOperation.WRITE)

        with pytest.raises(PathValidationError) as exc_del2:
            val_rw.validate(str(test_file), FileOperation.DELETE)
        assert "Delete access is not permitted" in str(exc_del2.value)

    def test_empty_or_missing_configuration_does_not_grant_unrestricted_access(
        self, tmp_path: Path
    ) -> None:
        """Requirement: Empty or missing configuration does not grant unrestricted access."""
        missing_cfg = tmp_path / "does_not_exist.json"
        sandbox = SandboxConfig(persistence_path=missing_cfg)
        authority = ArchonAuthority(sandbox=sandbox)

        assert not authority.is_configured()
        assert len(authority.list_roots()) == 0

        tool = FilesystemTool(authority=authority)
        result = tool.execute(_read_plan(str(tmp_path / "anyfile.txt")))

        assert result.success is False
        assert "not under any allowed directory" in result.message.lower()

    def test_existing_valid_user_configurations_continue_to_work(self, tmp_path: Path) -> None:
        """Requirement: Existing valid user configurations persist and continue to work."""
        cfg_file = tmp_path / "sandbox.json"
        saved_dir = tmp_path / "user_project"
        saved_dir.mkdir()
        project_file = saved_dir / "main.py"
        project_file.write_text("print('hello')", encoding="utf-8")

        # Simulate existing serialized config
        raw_config = {
            "version": 1,
            "approved_roots": [
                {
                    "path": str(saved_dir),
                    "readable": True,
                    "writable": True,
                    "deletable": False,
                }
            ],
        }
        cfg_file.write_text(json.dumps(raw_config), encoding="utf-8")

        # Load existing sandbox config
        sandbox = SandboxConfig(persistence_path=cfg_file)
        authority = ArchonAuthority(sandbox=sandbox)
        tool = FilesystemTool(authority=authority)

        assert authority.is_configured()
        roots = authority.list_roots()
        assert len(roots) == 1
        assert roots[0]["path"] == str(saved_dir.resolve())

        # Operation on file in existing config succeeds
        result = tool.execute(_read_plan(str(project_file)))
        assert result.success is True
        assert result.data is not None
        assert result.data["content"] == "print('hello')"
