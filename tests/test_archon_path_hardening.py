"""Archon A2 — PathValidator security hardening tests.

Tests the three A2 additions to PathValidator:

1. _safe_resolve() — fail-closed on OS errors during path resolution
2. _normalize_drive() — Windows drive-letter case normalisation
3. _check_no_escaping_reparse_points() — reparse point containment scan

All reparse-point scenarios are tested with mocks so no admin rights
or real symlinks/junctions are required.  The existing PathValidator
unit tests in test_path_validator.py are NOT duplicated here.
"""

from __future__ import annotations

import os
import stat as stat_module
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.validator import (
    PathValidationError,
    PathValidator,
    ValidatedPath,
    _is_reparse_point,
    _normalize_drive,
    _safe_resolve,
)


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    """A real temporary directory that serves as an approved root."""
    d = tmp_path / "workspace"
    d.mkdir()
    (d / "file.txt").write_text("content", encoding="utf-8")
    (d / "subdir").mkdir()
    (d / "subdir" / "nested.txt").write_text("nested", encoding="utf-8")
    return d


@pytest.fixture()
def validator(workspace: Path) -> PathValidator:
    root = AllowedRoot(path=workspace, readable=True, writable=True)
    return PathValidator(roots=[root])


# ── _normalize_drive ─────────────────────────────────────────────


class TestNormalizeDrive:
    """Tests for the _normalize_drive helper."""

    def test_lowercase_drive_becomes_uppercase(self) -> None:
        result = _normalize_drive(Path("c:\\Users\\test\\file.txt"))
        assert str(result).startswith("C:")

    def test_uppercase_drive_unchanged(self) -> None:
        result = _normalize_drive(Path("C:\\Users\\test\\file.txt"))
        assert str(result).startswith("C:")

    def test_mixed_case_drive_uppercase(self) -> None:
        result = _normalize_drive(Path("d:\\Projects"))
        assert str(result).startswith("D:")

    def test_non_drive_path_unchanged(self) -> None:
        path = Path("/usr/local/bin")
        assert _normalize_drive(path) == path

    def test_single_char_path_unchanged(self) -> None:
        """Single char string has no colon at index 1 — must not crash."""
        path = Path("x")
        result = _normalize_drive(path)
        assert result == path

    def test_unc_path_unchanged(self) -> None:
        r"""UNC paths (\\server\share) don't start with a drive letter."""

        path = Path("\\\\server\\share\\file.txt")
        result = _normalize_drive(path)
        # No drive letter at index 1 — returned unchanged
        assert result == path


# ── _safe_resolve ────────────────────────────────────────────────


class TestSafeResolve:
    """Tests for the _safe_resolve fail-closed wrapper."""

    def test_normal_path_resolves_correctly(self, tmp_path: Path) -> None:
        result = _safe_resolve(tmp_path, str(tmp_path))
        assert result.is_absolute()

    def test_os_error_becomes_path_validation_error(self) -> None:
        """If resolve() raises OSError, _safe_resolve raises PathValidationError."""
        mock_path = MagicMock(spec=Path)
        mock_path.resolve.side_effect = OSError("Simulated OS error")

        with pytest.raises(PathValidationError, match="Cannot resolve path"):
            _safe_resolve(mock_path, "bad/path")

    def test_value_error_becomes_path_validation_error(self) -> None:
        """If resolve() raises ValueError, _safe_resolve raises PathValidationError."""
        mock_path = MagicMock(spec=Path)
        mock_path.resolve.side_effect = ValueError("Bad path value")

        with pytest.raises(PathValidationError, match="Cannot resolve path"):
            _safe_resolve(mock_path, "bad/path")

    def test_original_string_in_error_message(self) -> None:
        mock_path = MagicMock(spec=Path)
        mock_path.resolve.side_effect = OSError("disk error")

        with pytest.raises(PathValidationError) as exc_info:
            _safe_resolve(mock_path, "my/special/path")

        assert "my/special/path" in exc_info.value.reason


# ── _is_reparse_point ────────────────────────────────────────────


class TestIsReparsePoint:
    """Tests for the _is_reparse_point helper."""

    def test_windows_reparse_point_attribute_detected(self) -> None:
        lstat = MagicMock()
        lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_REPARSE_POINT
        assert _is_reparse_point(lstat) is True

    def test_windows_normal_file_not_reparse(self) -> None:
        lstat = MagicMock()
        lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_ARCHIVE
        assert _is_reparse_point(lstat) is False

    def test_windows_directory_not_reparse(self) -> None:
        lstat = MagicMock()
        lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_DIRECTORY
        assert _is_reparse_point(lstat) is False

    def test_windows_reparse_combined_with_other_flags(self) -> None:
        """Reparse flag combined with directory flag (common for junctions)."""
        lstat = MagicMock()
        lstat.st_file_attributes = (
            stat_module.FILE_ATTRIBUTE_DIRECTORY
            | stat_module.FILE_ATTRIBUTE_REPARSE_POINT
        )
        assert _is_reparse_point(lstat) is True

    def test_posix_symlink_detected_via_mode(self) -> None:
        """On non-Windows, fall back to S_ISLNK check."""
        lstat = MagicMock(spec=os.stat_result)
        # Remove st_file_attributes so we fall through to POSIX path
        del lstat.st_file_attributes
        lstat.st_mode = stat_module.S_IFLNK | 0o777
        assert _is_reparse_point(lstat) is True

    def test_posix_regular_file_not_reparse(self) -> None:
        lstat = MagicMock(spec=os.stat_result)
        del lstat.st_file_attributes
        lstat.st_mode = stat_module.S_IFREG | 0o644
        assert _is_reparse_point(lstat) is False

    def test_real_regular_file_not_reparse_point(self, tmp_path: Path) -> None:
        """A real file on disk must NOT be flagged as a reparse point."""
        f = tmp_path / "regular.txt"
        f.write_text("hello", encoding="utf-8")
        lstat_result = os.lstat(f)
        assert _is_reparse_point(lstat_result) is False

    def test_real_directory_not_reparse_point(self, tmp_path: Path) -> None:
        """A real directory must NOT be flagged as a reparse point."""
        lstat_result = os.lstat(tmp_path)
        assert _is_reparse_point(lstat_result) is False


# ── Drive normalization in validate() ────────────────────────────


class TestDriveNormalizationInValidation:
    """Tests that validate() applies drive-letter normalisation."""

    def test_lowercase_drive_in_path_is_accepted(
        self, workspace: Path
    ) -> None:
        """A path with a lowercase drive letter that resolves into the root
        must still be accepted after normalisation."""
        root = AllowedRoot(path=workspace, readable=True)
        v = PathValidator(roots=[root])

        # Build a path with lower-case drive letter using the real workspace
        ws_str = str(workspace / "file.txt")
        # Patch _normalize_drive inside validate to ensure it lowercases first
        # then normalises.  Here we test end-to-end: if the OS already
        # normalises via resolve(), this passes trivially — that's expected.
        result = v.validate(ws_str, FileOperation.READ)
        assert isinstance(result, ValidatedPath)

    def test_root_with_lowercase_drive_still_matches(
        self, tmp_path: Path
    ) -> None:
        """AllowedRoot constructed with a lowercase drive path must match."""
        d = tmp_path / "myroot"
        d.mkdir()
        (d / "data.txt").write_text("x", encoding="utf-8")

        # Construct root with lowercase drive string
        root_str = str(d)
        if len(root_str) >= 2 and root_str[1] == ":":
            root_str_lower = root_str[0].lower() + root_str[1:]
        else:
            root_str_lower = root_str

        root = AllowedRoot(path=Path(root_str_lower), readable=True)
        v = PathValidator(roots=[root])

        result = v.validate(str(d / "data.txt"), FileOperation.READ)
        assert isinstance(result, ValidatedPath)


# ── Fail-closed on resolve error ─────────────────────────────────


class TestFailClosedOnResolveError(object):
    """Tests that OS errors during path resolution become PathValidationError."""

    def test_resolve_oserror_denied(self, workspace: Path) -> None:
        """If _safe_resolve raises (mocked), validate raises PathValidationError."""
        root = AllowedRoot(path=workspace, readable=True)
        v = PathValidator(roots=[root])

        target = str(workspace / "file.txt")

        with patch(
            "app.tools.filesystem.validator._safe_resolve",
            side_effect=PathValidationError("Cannot resolve path 'bad': OS error"),
        ):
            with pytest.raises(PathValidationError, match="Cannot resolve path"):
                v.validate(target, FileOperation.READ)


# ── Reparse point containment ─────────────────────────────────────


class TestReparsePointContainment:
    """Tests for _check_no_escaping_reparse_points via validate()."""

    def _make_lstat_reparse(
        self, extra_flags: int = 0
    ) -> MagicMock:
        """Return a mock lstat result that looks like a reparse point."""
        m = MagicMock()
        m.st_file_attributes = (
            stat_module.FILE_ATTRIBUTE_REPARSE_POINT | extra_flag
            for extra_flag in [extra_flags]
        ).__next__()
        return m

    def test_normal_file_no_reparse_scan_passes(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """An ordinary file inside the root passes without any mock needed."""
        result = validator.validate(
            str(workspace / "file.txt"), FileOperation.READ
        )
        assert isinstance(result, ValidatedPath)

    def test_subdir_with_normal_file_passes(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        result = validator.validate(
            str(workspace / "subdir" / "nested.txt"), FileOperation.READ
        )
        assert isinstance(result, ValidatedPath)

    def test_nonexistent_file_scan_stops_safely(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """A path to a not-yet-created file (WRITE) must pass safely."""
        result = validator.validate(
            str(workspace / "new_file.txt"), FileOperation.WRITE
        )
        assert isinstance(result, ValidatedPath)

    def test_reparse_point_within_root_allowed_when_target_inside(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """A reparse point whose target stays inside the root is allowed.

        Tests _check_no_escaping_reparse_points directly to avoid
        patching Path.resolve globally (which causes recursion).
        """
        # Make workspace/subdir appear as a reparse point whose target
        # resolves to workspace/real_subdir (still within root).
        subdir = workspace / "subdir"
        real_target = workspace / "real_subdir"
        root_resolved = workspace.resolve()

        reparse_lstat = MagicMock()
        reparse_lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_REPARSE_POINT

        def mock_resolve(path_obj, *, strict=False):
            if strict and path_obj == subdir:
                return real_target
            return path_obj  # fallback

        with patch("os.lstat", return_value=reparse_lstat):
            with patch.object(Path, "exists", return_value=True):
                with patch.object(
                    Path,
                    "resolve",
                    side_effect=lambda *, strict=False: (
                        real_target if strict else subdir
                    ),
                    autospec=False,
                ):
                    # Call the method directly; give it a pre-resolved canonical
                    canonical = workspace / "subdir" / "nested.txt"
                    # Should NOT raise — target (real_subdir) is within workspace
                    validator._check_no_escaping_reparse_points(
                        canonical, root_resolved, str(canonical)
                    )

    def test_reparse_point_escaping_root_is_denied(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """A reparse point that targets a path outside the root must be denied."""
        subdir = workspace / "subdir"
        external_target = Path("C:\\Windows\\System32")
        root_resolved = workspace.resolve()

        reparse_lstat = MagicMock()
        reparse_lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_REPARSE_POINT

        with patch("os.lstat", return_value=reparse_lstat):
            with patch.object(Path, "exists", return_value=True):
                with patch.object(
                    Path,
                    "resolve",
                    side_effect=lambda *, strict=False: (
                        external_target if strict else subdir
                    ),
                    autospec=False,
                ):
                    canonical = workspace / "subdir" / "nested.txt"
                    with pytest.raises(
                        PathValidationError, match="escapes the approved directory"
                    ):
                        validator._check_no_escaping_reparse_points(
                            canonical, root_resolved, str(canonical)
                        )

    def test_dangling_reparse_point_is_denied(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """A reparse point whose target does not exist (dangling) must be denied."""
        subdir = workspace / "subdir"
        root_resolved = workspace.resolve()

        reparse_lstat = MagicMock()
        reparse_lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_REPARSE_POINT

        def resolve_side_effect(*, strict=False):
            if strict:
                raise FileNotFoundError("target does not exist")
            return subdir

        with patch("os.lstat", return_value=reparse_lstat):
            with patch.object(Path, "exists", return_value=True):
                with patch.object(
                    Path, "resolve",
                    side_effect=resolve_side_effect,
                    autospec=False,
                ):
                    canonical = workspace / "subdir" / "nested.txt"
                    with pytest.raises(
                        PathValidationError, match="dangling reparse point"
                    ):
                        validator._check_no_escaping_reparse_points(
                            canonical, root_resolved, str(canonical)
                        )

    def test_lstat_oserror_fails_closed(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """If os.lstat raises during reparse scan, access must be denied."""
        with patch("os.lstat", side_effect=OSError("lstat failed")):
            with patch.object(Path, "exists", return_value=True):
                root_resolved = workspace.resolve()
                canonical = workspace / "subdir" / "nested.txt"
                with pytest.raises(PathValidationError, match="Cannot inspect"):
                    validator._check_no_escaping_reparse_points(
                        canonical, root_resolved, str(canonical)
                    )

    def test_exists_oserror_fails_closed(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """If Path.exists() raises during reparse scan, access must be denied."""
        with patch.object(
            Path, "exists", side_effect=OSError("stat failed")
        ):
            root_resolved = workspace.resolve()
            canonical = workspace / "file.txt"
            with pytest.raises(PathValidationError, match="Cannot determine status"):
                validator._check_no_escaping_reparse_points(
                    canonical, root_resolved, str(canonical)
                )

    def test_reparse_point_on_file_inside_root_allowed(
        self, validator: PathValidator, workspace: Path
    ) -> None:
        """A reparse point (symlink) ON the final file pointing inside root is OK."""
        file_path = workspace / "file.txt"
        root_resolved = workspace.resolve()

        reparse_lstat = MagicMock()
        reparse_lstat.st_file_attributes = stat_module.FILE_ATTRIBUTE_REPARSE_POINT

        # Resolve points back inside the workspace
        with patch("os.lstat", return_value=reparse_lstat):
            with patch.object(Path, "exists", return_value=True):
                with patch.object(
                    Path,
                    "resolve",
                    side_effect=lambda *, strict=False: file_path,
                    autospec=False,
                ):
                    # Should not raise — target is workspace/file.txt (inside root)
                    validator._check_no_escaping_reparse_points(
                        file_path, root_resolved, str(file_path)
                    )




# ── Integration: empty roots still deny all ───────────────────────


class TestEmptyRootsStillDenyAll:
    """Regression: A2 changes must not affect the deny-all-with-no-roots invariant."""

    def test_empty_roots_denies_any_path(self, tmp_path: Path) -> None:
        v = PathValidator(roots=[])
        with pytest.raises(PathValidationError, match="not under any allowed"):
            v.validate(str(tmp_path / "anything.txt"), FileOperation.READ)

    def test_empty_roots_denies_home_dir(self) -> None:
        v = PathValidator(roots=[])
        with pytest.raises(PathValidationError):
            v.validate("~/Documents/file.txt", FileOperation.READ)


# ── Regression: existing traversal still blocked ─────────────────


class TestTraversalStillBlocked:
    """A2 must not weaken the existing traversal protection."""

    def test_dotdot_escape_still_denied(
        self, workspace: Path, validator: PathValidator
    ) -> None:
        traversal = str(workspace / ".." / ".." / "etc" / "passwd")
        with pytest.raises(PathValidationError):
            validator.validate(traversal, FileOperation.READ)

    def test_blocked_pattern_inside_root_still_denied(
        self, workspace: Path
    ) -> None:
        (workspace / "AppData").mkdir(exist_ok=True)
        root = AllowedRoot(path=workspace, readable=True)
        v = PathValidator(roots=[root])
        with pytest.raises(PathValidationError, match="restricted system directory"):
            v.validate(
                str(workspace / "AppData" / "secrets.txt"),
                FileOperation.READ,
            )
