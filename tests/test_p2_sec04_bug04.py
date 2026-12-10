"""Regression test suite for P2 Stage 1: SEC-04 and BUG-04.

Verifies:
1. SEC-04: BLOCKED_PATTERNS in config.py is the canonical blocklist.
2. SEC-04: _SYSTEM_ROOT_BLOCKLIST in sandbox.py references BLOCKED_PATTERNS without divergence.
3. SEC-04: SandboxConfig deduplicates patterns when extra blocked patterns are supplied.
4. SEC-04: System directories including 'programdata' and 'appdata' are blocked.
5. BUG-04: normalize_drive is defined canonically in config.py.
6. BUG-04: validator.py and sandbox.py import the identical normalize_drive implementation.
7. BUG-04: normalize_drive correctly uppercases Windows drive letters and leaves non-drive paths intact.
"""

from __future__ import annotations

import sys
from pathlib import Path
import pytest

from app.tools.filesystem.config import (
    BLOCKED_PATTERNS,
    normalize_drive,
    _normalize_drive as config_normalize_drive,
)
import app.tools.filesystem.validator as validator_module
import app.tools.filesystem.sandbox as sandbox_module
from app.tools.filesystem.sandbox import (
    SandboxConfig,
    SandboxValidationError,
    _SYSTEM_ROOT_BLOCKLIST,
)


class TestSEC04BlocklistDeduplication:
    """SEC-04: Canonical blocklist single source of truth and deduplication."""

    def test_canonical_blocklist_contains_all_system_patterns(self) -> None:
        """Verify BLOCKED_PATTERNS includes Windows, Program Files, AppData, and ProgramData."""
        expected_patterns = {
            "windows",
            "program files",
            "program files (x86)",
            "programdata",
            "$recycle.bin",
            "system volume information",
            "appdata",
        }
        assert expected_patterns.issubset(set(BLOCKED_PATTERNS))

    def test_sandbox_blocklist_references_canonical_blocklist(self) -> None:
        """Verify _SYSTEM_ROOT_BLOCKLIST in sandbox.py aliases BLOCKED_PATTERNS."""
        assert _SYSTEM_ROOT_BLOCKLIST is BLOCKED_PATTERNS

    def test_sandbox_config_deduplicates_extra_patterns(self) -> None:
        """Verify SandboxConfig deduplicates built-in and extra blocked patterns."""
        sandbox = SandboxConfig(
            persistence_path=None,
            blocked_patterns=("windows", "program files", "custom_secret"),
        )
        # Count of 'windows' must be exactly 1 in _blocked
        assert sandbox._blocked.count("windows") == 1
        assert "custom_secret" in sandbox._blocked

    def test_programdata_rejected_by_sandbox(self) -> None:
        """Verify 'ProgramData' is rejected as a sandbox root."""
        sandbox = SandboxConfig(persistence_path=None)
        with pytest.raises(SandboxValidationError) as exc_info:
            sandbox.add_root(Path("C:/ProgramData"))
        assert "restricted system directory" in str(exc_info.value)


class TestBUG04NormalizeDriveDeduplication:
    """BUG-04: Drive normalization deduplication and behavior verification."""

    def test_single_source_of_truth_for_normalize_drive(self) -> None:
        """Verify validator and sandbox use the identical function from config."""
        assert validator_module._normalize_drive is normalize_drive
        assert sandbox_module._normalize_drive is normalize_drive
        assert config_normalize_drive is normalize_drive

    @pytest.mark.parametrize(
        ("input_path", "expected"),
        [
            (Path("c:/Users/test"), Path("C:/Users/test")),
            (Path("c:\\Users\\test"), Path("C:\\Users\\test")),
            (Path("d:/projects"), Path("D:/projects")),
            (Path("D:/projects"), Path("D:/projects")),
            (Path("Z:/data"), Path("Z:/data")),
        ],
    )
    def test_normalize_drive_uppercases_drive_letter(
        self, input_path: Path, expected: Path
    ) -> None:
        """Verify Windows drive letter is uppercased."""
        assert normalize_drive(input_path) == expected

    @pytest.mark.parametrize(
        "non_drive_path",
        [
            Path("/home/user/docs"),
            Path("/var/log"),
            Path("relative/path/to/file"),
            Path("\\\\server\\share\\data"),
            Path(""),
            Path("."),
        ],
    )
    def test_normalize_drive_preserves_non_drive_paths(
        self, non_drive_path: Path
    ) -> None:
        """Verify non-Windows-drive paths are returned unmodified."""
        assert normalize_drive(non_drive_path) == non_drive_path
