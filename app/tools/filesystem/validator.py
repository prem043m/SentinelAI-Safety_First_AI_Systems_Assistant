"""Filesystem path validation.

Provides the security gate between raw path strings (from Plans)
and filesystem operations.  Every path must pass through the
``PathValidator`` before any OS-level file access occurs.

This module is **completely independent** of the PolicyEngine.
It validates paths and their accessibility for specific operation
types — it does not make intent-level policy decisions.

Security guarantees (Archon A2 hardened):

- Only paths under an explicitly allowed root are accepted.
- Directory traversal via ``..`` is neutralised by canonical
  path resolution.
- Blocked directory patterns are denied regardless of root
  configuration.
- Root-level permissions (readable / writable / deletable) are
  checked against the requested operation type.
- Path resolution failures (unusual paths, OS errors) fail closed
  rather than raising unhandled exceptions.
- Windows drive letters are normalised to uppercase before
  containment checks to prevent case-mismatch escapes.
- Reparse points (symlinks, junctions, mount points) that lie
  inside an approved root but target a location outside that root
  are detected and denied, including dangling (dead) reparse points
  whose targets do not exist.
"""

import logging
import os
import stat as stat_module
from dataclasses import dataclass
from pathlib import Path

from app.tools.filesystem.config import (
    BLOCKED_PATTERNS,
    AllowedRoot,
    FileOperation,
    _normalize_drive,
)

logger = logging.getLogger("SentinelAI.PathValidator")


# ── Module-level security helpers (A2) ───────────────────────────


def _is_reparse_point(lstat_result: os.stat_result) -> bool:
    """Return True if *lstat_result* describes a Windows reparse point.

    A reparse point is a filesystem object with an attached reparse
    tag — this includes symlinks, junctions, and mount points.
    On Windows, ``os.lstat()`` sets ``st_file_attributes``; on other
    platforms, symlinks are detected via ``stat.S_ISLNK``.

    Args:
        lstat_result: The result of ``os.lstat()`` on a path.

    Returns:
        ``True`` if the path is a reparse point or symlink.
    """
    if hasattr(lstat_result, "st_file_attributes"):
        # Windows-native: check FILE_ATTRIBUTE_REPARSE_POINT bit
        return bool(
            lstat_result.st_file_attributes
            & stat_module.FILE_ATTRIBUTE_REPARSE_POINT
        )
    # POSIX fallback: check the symlink mode bit
    return stat_module.S_ISLNK(lstat_result.st_mode)


def _safe_resolve(path: Path, original: str) -> Path:
    """Resolve *path* to its canonical form, failing closed on any OS error.

    Wraps ``Path.resolve(strict=False)`` so that unusual inputs
    (very long paths, paths containing null bytes, UNC paths that
    trigger unexpected OS errors, etc.) produce a ``PathValidationError``
    instead of an unhandled exception.

    Args:
        path: A ``Path`` object after ``expanduser()`` has been applied.
        original: The raw input string, used only for error messages.

    Returns:
        The canonical, absolute path.

    Raises:
        PathValidationError: If OS path resolution raises any exception.
    """
    try:
        return path.resolve(strict=False)
    except (OSError, ValueError) as exc:
        logger.warning(
            "Path validation failed: cannot resolve '%s': %s",
            original,
            exc,
        )
        raise PathValidationError(
            f"Cannot resolve path '{original}': {exc}"
        ) from exc


class PathValidationError(Exception):
    """Raised when a path fails security validation.

    The ``reason`` attribute contains a human-readable explanation
    suitable for inclusion in an ``ExecutionResult.message``.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


@dataclass(frozen=True, slots=True)
class ValidatedPath:
    """A path that has passed all security validation checks.

    Attributes:
        canonical: The resolved, absolute canonical path.
        root: The ``AllowedRoot`` this path falls under.
        original: The raw path string before validation,
                  preserved for logging and error messages.
    """

    canonical: Path
    root: AllowedRoot
    original: str


class PathValidator:
    """Validates filesystem paths against the security configuration.

    The validator performs the following checks in order:

    1. The raw path is non-empty.
    2. ``~`` is expanded to the user's home directory.
    3. The path is resolved to its canonical absolute form
       (eliminates ``..``, ``.``, and symlinks).
    4. No component of the canonical path matches a blocked
       directory pattern.
    5. The canonical path falls under an allowed root.
    6. The allowed root grants permission for the requested
       operation type (read / write / delete).

    If any check fails, ``PathValidationError`` is raised with a
    descriptive reason.  The validator never performs OS operations
    (no file reads, no writes, no deletes).
    """

    def __init__(
        self,
        roots: list[AllowedRoot],
        blocked_patterns: tuple[str, ...] = BLOCKED_PATTERNS,
    ) -> None:
        self._roots = list(roots)
        self._blocked_patterns = blocked_patterns

    def validate(
        self,
        raw_path: str,
        operation: FileOperation,
    ) -> ValidatedPath:
        """Validate a raw path string for a specific operation.

        Args:
            raw_path: The untrusted path string from the Plan.
            operation: The type of filesystem operation requested.

        Returns:
            A ``ValidatedPath`` containing the canonical path and
            the matching allowed root.

        Raises:
            PathValidationError: If the path fails any security
                check.  The ``reason`` attribute describes why.
        """
        # 1. Non-empty check
        stripped = raw_path.strip() if raw_path else ""
        if not stripped:
            logger.warning("Path validation failed: empty path provided.")
            raise PathValidationError("No file path provided.")

        if "\x00" in stripped:
            logger.warning("Path validation failed: null byte in path '%r'.", stripped)
            raise PathValidationError("Null bytes are not permitted in file paths.")

        # 2. Expand ~ then resolve to canonical absolute path.
        #    _safe_resolve() wraps resolve(strict=False) to fail closed
        #    on any unexpected OS error (null bytes, overly long paths, etc.)
        try:
            expanded = Path(stripped).expanduser()
        except RuntimeError as exc:
            logger.warning(
                "Path validation failed: cannot expand '%s': %s",
                stripped,
                exc,
            )
            raise PathValidationError(
                f"Cannot expand path '{stripped}': {exc}"
            ) from exc

        canonical = _safe_resolve(expanded, stripped)

        # Normalise drive letter casing (Windows: c:\ == C:\).
        # resolve() already goes through the OS but defence-in-depth
        # ensures the comparison in _find_matching_root is never tripped
        # by case mismatches introduced at AllowedRoot construction time.
        canonical = _normalize_drive(canonical)

        # 3. Find matching allowed root
        root = self._find_matching_root(canonical)
        if root is None:
            logger.warning(
                "Path validation failed: '%s' is not under any allowed root.",
                canonical,
            )
            raise PathValidationError(
                f"Path '{stripped}' is not under any allowed directory."
            )

        # 4. Blocked pattern check (on relative path within root)
        root_resolved = _normalize_drive(root.path.resolve(strict=False))
        relative = canonical.relative_to(root_resolved)
        if self._contains_blocked_pattern(relative):
            logger.warning(
                "Path validation failed: '%s' contains a blocked directory.",
                canonical,
            )
            raise PathValidationError(
                f"Path '{stripped}' targets a restricted system directory."
            )
        if self.is_sensitive_path(relative):
            logger.warning("Path validation failed: '%s' is a sensitive file.", canonical)
            raise PathValidationError(
                f"Path '{stripped}' looks like a credentials/secrets file and is not accessible."
            )

        # 5. Reparse-point containment check (A2).
        #    Walk each existing directory component of the relative path
        #    and verify that no reparse point (symlink / junction / mount)
        #    leads outside the approved root.
        self._check_no_escaping_reparse_points(
            canonical, root_resolved, stripped
        )

        # 6. Root permission check for the requested operation
        self._check_root_permission(root, operation, stripped)

        logger.debug(
            "Path validated: '%s' → '%s' (root: %s, operation: %s).",
            stripped,
            canonical,
            root.path,
            operation.value,
        )

        return ValidatedPath(
            canonical=canonical,
            root=root,
            original=stripped,
        )


    _SENSITIVE_DIR_NAMES = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".azure", ".docker"})
    _SENSITIVE_FILE_PATTERNS = (
        ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx", "*.ppk",
        "id_rsa*", "id_ed25519*", "id_ecdsa*", ".netrc", ".npmrc", ".pypirc",
        "credentials", "credentials.json", "secrets.json", "secrets.yml", "secrets.yaml",
    )

    @classmethod
    def is_sensitive_path(cls, path: Path) -> bool:
        """True for files that commonly hold credentials, keys or tokens.

        An approved root does not make secrets inside it safe to hand to an LLM.
        """
        from fnmatch import fnmatch

        parts_lower = [part.lower() for part in path.parts]
        if any(part in cls._SENSITIVE_DIR_NAMES for part in parts_lower):
            return True
        name = path.name.lower()
        return any(fnmatch(name, pattern) for pattern in cls._SENSITIVE_FILE_PATTERNS)

    def _contains_blocked_pattern(self, path: Path) -> bool:
        """Check if any path component matches a blocked pattern."""
        parts_lower = [part.lower() for part in path.parts]
        return any(pattern in parts_lower for pattern in self._blocked_patterns)

    def _find_matching_root(self, canonical: Path) -> AllowedRoot | None:
        """Find the allowed root that contains the canonical path.

        Both the candidate canonical path and each root are normalised
        for drive letter casing before the containment check so that
        ``c:\\Users`` and ``C:\\Users`` are treated as equal.
        """
        for root in self._roots:
            root_resolved = _normalize_drive(root.path.resolve(strict=False))
            try:
                canonical.relative_to(root_resolved)
                return root
            except ValueError:
                continue
        return None

    def _check_no_escaping_reparse_points(
        self,
        canonical: Path,
        root_resolved: Path,
        original: str,
    ) -> None:
        """Verify no intermediate directory component is an escaping reparse point.

        A reparse point (Windows symlink, junction, or mount point) inside
        an approved root could, if it points outside that root, grant access
        to an unauthorised location.  This check walks every existing
        directory component between the root and the target, and for each
        one that is a reparse point, verifies that following it stays within
        the approved root.

        Fail-closed behaviour:
        - If ``os.lstat()`` raises on an existing path → deny.
        - If a reparse point cannot be resolved with ``strict=True`` (dangling
          / dead reparse point) → deny.
        - If the resolved reparse target escapes the root → deny.
        - If any intermediate stat call raises unexpectedly → deny.

        Non-existent path components (e.g. the filename of a new file to be
        written) are silently skipped — the scan stops at the first component
        that does not exist.

        Args:
            canonical: The already-resolved canonical path to validate.
            root_resolved: The canonical root path (drive-letter normalised).
            original: Raw input string for error messages.
        """
        try:
            relative = canonical.relative_to(root_resolved)
        except ValueError:
            # Should never happen here (already checked), but fail closed
            raise PathValidationError(
                f"Path '{original}' is not under any allowed directory."
            )

        # Walk each component of the relative path incrementally
        current = root_resolved
        for part in relative.parts:
            current = current / part

            # Stop scanning at the first non-existent component.
            # Non-existent = a new file to be created, not yet on disk.
            try:
                exists = current.exists()
            except OSError as exc:
                logger.warning(
                    "Path validation failed: cannot stat '%s' during "
                    "reparse-point scan: %s",
                    current,
                    exc,
                )
                raise PathValidationError(
                    f"Cannot determine status of path component '{current}': "
                    f"{exc}"
                ) from exc

            if not exists:
                break

            # Check whether this component is a reparse point (symlink /
            # junction / mount point) without following the reparse data.
            try:
                lstat_result = os.lstat(current)
            except OSError as exc:
                logger.warning(
                    "Path validation failed: lstat failed on '%s': %s",
                    current,
                    exc,
                )
                raise PathValidationError(
                    f"Cannot inspect path component '{current}': {exc}"
                ) from exc

            if not _is_reparse_point(lstat_result):
                continue  # Normal directory or file — safe to proceed

            # This component is a reparse point.  Resolve it with strict=True
            # so Python follows the reparse data to its target.
            logger.debug(
                "Reparse point detected inside root at '%s' — verifying target.",
                current,
            )
            try:
                resolved_target = current.resolve(strict=True)
            except (OSError, FileNotFoundError) as exc:
                # Dangling / dead reparse point — target does not exist.
                # Fail closed: we cannot confirm safety.
                logger.warning(
                    "Path validation failed: dangling reparse point at "
                    "'%s' (target unresolvable): %s",
                    current,
                    exc,
                )
                raise PathValidationError(
                    f"Path '{original}' passes through a dangling reparse "
                    f"point at '{current}' whose target cannot be verified. "
                    f"Access denied."
                ) from exc

            resolved_target = _normalize_drive(resolved_target)

            # Verify the resolved target is still within the approved root.
            try:
                resolved_target.relative_to(root_resolved)
            except ValueError:
                logger.warning(
                    "Path validation failed: reparse point at '%s' targets "
                    "'%s' which escapes root '%s'.",
                    current,
                    resolved_target,
                    root_resolved,
                )
                raise PathValidationError(
                    f"Path '{original}' passes through a reparse point at "
                    f"'{current}' that escapes the approved directory. "
                    f"Access denied."
                )


    def _check_root_permission(
        self,
        root: AllowedRoot,
        operation: FileOperation,
        original_path: str,
    ) -> None:
        """Verify the root grants permission for the operation.

        Raises:
            PathValidationError: If the root does not permit the
                requested operation.
        """
        if operation is FileOperation.READ and not root.readable:
            logger.warning(
                "Path validation failed: root '%s' is not readable.",
                root.path,
            )
            raise PathValidationError(
                f"Read access is not permitted under '{root.path}'."
            )

        if operation is FileOperation.WRITE and not root.writable:
            logger.warning(
                "Path validation failed: root '%s' is not writable.",
                root.path,
            )
            raise PathValidationError(
                f"Write access is not permitted under '{root.path}'."
            )

        if operation is FileOperation.DELETE and not root.deletable:
            logger.warning(
                "Path validation failed: root '%s' is not deletable.",
                root.path,
            )
            raise PathValidationError(
                f"Delete access is not permitted under '{root.path}'."
            )
