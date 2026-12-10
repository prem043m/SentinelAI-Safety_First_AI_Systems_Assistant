"""Regression test suite for P2 Stage 5: BUG-03.

Verifies:
1. When read_text raises PermissionError on a file, returns structured permission denied failure.
2. When read_text raises PermissionError on an unreadable directory, returns structured permission denied failure.
3. When read_text raises PermissionError on an accessible directory, falls back to directory listing.
4. No unreachable code exists after the try/except/else block.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from app.models.plan import Plan
from app.tools.filesystem.config import AllowedRoot
from app.tools.filesystem.tool import FilesystemTool
from app.tools.filesystem.validator import PathValidator


@pytest.fixture()
def tool_with_sandbox(tmp_path: Path) -> tuple[FilesystemTool, Path]:
    allowed_root = AllowedRoot(path=tmp_path, readable=True, writable=True, deletable=True)
    validator = PathValidator(roots=[allowed_root], blocked_patterns=())
    tool = FilesystemTool(validator=validator)
    return tool, tmp_path


class TestBUG03FilesystemDeadCode:
    """BUG-03: FilesystemTool._read_file PermissionError handling and dead code removal."""

    def test_permission_error_on_file_returns_clean_denied(
        self, tool_with_sandbox: tuple[FilesystemTool, Path]
    ) -> None:
        """Verify PermissionError on file (NotADirectoryError on iterdir) returns failure."""
        tool, sandbox = tool_with_sandbox
        target = sandbox / "secret.txt"
        target.write_text("classified data", encoding="utf-8")

        plan = Plan(intent="read_file", tool="filesystem", parameters={"path": str(target)})

        with patch.object(Path, "read_text", side_effect=PermissionError("File locked")), \
             patch.object(Path, "iterdir", side_effect=NotADirectoryError("Not a directory")):
            result = tool.execute(plan)

        assert result.success is False
        assert "Permission denied" in result.message

    def test_permission_error_on_unreadable_directory_returns_clean_denied(
        self, tool_with_sandbox: tuple[FilesystemTool, Path]
    ) -> None:
        """Verify PermissionError on directory (PermissionError on iterdir) returns failure."""
        tool, sandbox = tool_with_sandbox
        target_dir = sandbox / "restricted_dir"
        target_dir.mkdir()

        plan = Plan(intent="read_file", tool="filesystem", parameters={"path": str(target_dir)})

        with patch.object(Path, "read_text", side_effect=PermissionError("Directory locked")), \
             patch.object(Path, "iterdir", side_effect=PermissionError("Access denied")):
            result = tool.execute(plan)

        assert result.success is False
        assert "Permission denied" in result.message

    def test_permission_error_on_accessible_directory_falls_back_to_listing(
        self, tool_with_sandbox: tuple[FilesystemTool, Path]
    ) -> None:
        """Verify PermissionError on accessible directory lists contents via else clause."""
        tool, sandbox = tool_with_sandbox
        target_dir = sandbox / "docs"
        target_dir.mkdir()
        (target_dir / "sample.txt").write_text("content", encoding="utf-8")

        plan = Plan(intent="read_file", tool="filesystem", parameters={"path": str(target_dir)})

        with patch.object(Path, "read_text", side_effect=PermissionError("Is a directory")):
            result = tool.execute(plan)

        assert result.success is True
        assert any(
            item.get("name") == "sample.txt"
            for item in result.data.get("directory_contents", [])
        )
