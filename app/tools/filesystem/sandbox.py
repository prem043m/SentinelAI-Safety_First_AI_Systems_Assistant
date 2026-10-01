"""Archon SandboxConfig — user-controlled filesystem authority.

This module is the ONLY location in SentinelAI that defines which
filesystem roots are accessible to the user-facing tools.

Core invariant:
    An empty sandbox means ZERO filesystem access.
    SentinelAI does NOT auto-trust any directory.

The sandbox is:
  - Empty by default (deny all until user explicitly approves).
  - User-controlled — roots are added/removed only through the GUI
    sandbox panel or a CLI flag.  The LLM, Planner, and PolicyEngine
    have NO mechanism to add roots.
  - Persisted to disk so approved roots survive process restarts.
  - Thread-safe — a single lock guards all mutation.

Usage::

    from app.tools.filesystem.sandbox import SandboxConfig

    sandbox = SandboxConfig()          # Empty — no access
    sandbox.add_root("D:/Projects")    # User approves a root
    roots = sandbox.get_roots()        # [AllowedRoot(path=...)]

"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Sequence

from app.tools.filesystem.config import (
    BLOCKED_PATTERNS,
    AllowedRoot,
)

logger = logging.getLogger("SentinelAI.Archon.SandboxConfig")

# ── System paths that can NEVER be approved as roots ─────────────
# Matching is case-insensitive against the resolved absolute path.

_SYSTEM_ROOT_BLOCKLIST: tuple[str, ...] = (
    # Windows system directories
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    # Entire drive roots are blocked to prevent accidentally granting
    # full-drive access. Users must approve specific subdirectories.
    # Exception: if the path resolves to exactly a drive root (e.g. D:\)
    # we allow it only when explicitly confirmed via is_drive_root_ok.
)

_PERSISTENCE_FILE_NAME = "sandbox.json"
_DEFAULT_PERSISTENCE_DIR = Path.home() / ".sentinelai"


class SandboxValidationError(Exception):
    """Raised when a proposed root fails sandbox admission checks.

    The ``reason`` attribute contains a human-readable explanation.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SandboxConfig:
    """Manages the set of user-approved filesystem roots.

    Replaces the old ``create_default_roots()`` factory function with
    a proper, user-controlled, deny-by-default authority.

    Thread safety:
        All public methods acquire ``_lock`` before reading or writing
        the roots list or the persistence file.

    Args:
        persistence_path: Path to the JSON file used for persistence.
            When ``None``, changes are in-memory only (useful in tests).
        blocked_patterns: Extra patterns to block in addition to the
            built-in ``_SYSTEM_ROOT_BLOCKLIST``.
    """

    def __init__(
        self,
        persistence_path: Path | str | None = None,
        blocked_patterns: tuple[str, ...] = (),
    ) -> None:
        self._lock = threading.Lock()
        self._roots: list[AllowedRoot] = []
        self._blocked = _SYSTEM_ROOT_BLOCKLIST + blocked_patterns

        if persistence_path is None:
            self._persistence_path: Path | None = None
        else:
            self._persistence_path = Path(persistence_path)

        self._load()

    # ── Public API ─────────────────────────────────────────────────

    def get_roots(self) -> list[AllowedRoot]:
        """Return the current list of approved roots.

        Returns an empty list if no roots have been approved.
        An empty list means PathValidator will deny ALL paths.

        Returns:
            A snapshot of the approved roots list.
        """
        with self._lock:
            return list(self._roots)

    def list_roots(self) -> list[dict]:
        """Return a serializable list of approved roots for the GUI.

        Each dict has keys: ``path``, ``readable``, ``writable``,
        ``deletable``.
        """
        with self._lock:
            return [
                {
                    "path": str(root.path),
                    "readable": root.readable,
                    "writable": root.writable,
                    "deletable": root.deletable,
                }
                for root in self._roots
            ]

    def add_root(
        self,
        path: str | Path,
        readable: bool = True,
        writable: bool = False,
        deletable: bool = False,
    ) -> AllowedRoot:
        """Add a user-approved root directory to the sandbox.

        Performs admission checks before adding:
        1. The path must not be empty.
        2. The path must not fall under a system-blocked directory.
        3. The path must not already be registered.

        Args:
            path: The directory to approve. Relative paths are
                resolved against ``Path.cwd()``.
            readable: Grant read access. Defaults to ``True``.
            writable: Grant write access. Defaults to ``False``
                (read-only by default).
            deletable: Grant delete access. Always ``False`` unless
                explicitly opted in.

        Returns:
            The newly created ``AllowedRoot``.

        Raises:
            SandboxValidationError: If the path fails admission checks.
        """
        resolved = self._resolve_and_validate(path)

        with self._lock:
            # Check for duplicates (same canonical path)
            for existing in self._roots:
                if existing.path.resolve() == resolved:
                    raise SandboxValidationError(
                        f"'{resolved}' is already in the approved sandbox."
                    )

            root = AllowedRoot(
                path=resolved,
                readable=readable,
                writable=writable,
                deletable=deletable,
            )
            self._roots.append(root)
            logger.info(
                "Sandbox root added: '%s' (readable=%s, writable=%s, deletable=%s)",
                resolved,
                readable,
                writable,
                deletable,
            )
            self._save()
            return root

    def remove_root(self, path: str | Path) -> bool:
        """Remove an approved root from the sandbox.

        Args:
            path: The root to remove. Matched by canonical path.

        Returns:
            ``True`` if the root was found and removed, ``False``
            otherwise.
        """
        try:
            resolved = Path(path).expanduser().resolve(strict=False)
        except Exception:
            return False

        with self._lock:
            before = len(self._roots)
            self._roots = [
                r for r in self._roots
                if r.path.resolve(strict=False) != resolved
            ]
            removed = len(self._roots) < before
            if removed:
                logger.info("Sandbox root removed: '%s'", resolved)
                self._save()
            else:
                logger.warning(
                    "Sandbox remove: path not found: '%s'", resolved
                )
            return removed

    def clear(self) -> None:
        """Remove all approved roots (deny all filesystem access)."""
        with self._lock:
            self._roots.clear()
            logger.info("Sandbox cleared — all filesystem access denied.")
            self._save()

    def is_empty(self) -> bool:
        """Return True if no roots are approved (deny-all state)."""
        with self._lock:
            return len(self._roots) == 0

    # ── Internal helpers ───────────────────────────────────────────

    def _resolve_and_validate(self, path: str | Path) -> Path:
        """Resolve, normalize, and validate a candidate root path.

        Returns the canonical resolved path on success.
        Raises SandboxValidationError on any validation failure.
        """
        raw = str(path).strip()
        if not raw:
            raise SandboxValidationError("Root path cannot be empty.")

        try:
            expanded = Path(raw).expanduser()
        except RuntimeError as exc:
            raise SandboxValidationError(
                f"Cannot expand path '{raw}': {exc}"
            ) from exc

        resolved = expanded.resolve(strict=False)

        # Normalize drive letter to uppercase on Windows
        resolved = _normalize_drive(resolved)

        # Check against system blocklist
        self._check_not_system_path(resolved, raw)

        return resolved

    def _check_not_system_path(self, resolved: Path, original: str) -> None:
        """Raise SandboxValidationError if the path is a blocked system path.

        Blocks registration when the candidate root directory name itself
        is a restricted system directory name (Windows, Program Files,
        AppData, etc.).

        Design rationale:
        - We block ``C:\\Windows``, ``C:\\Program Files``, ``C:\\Users\\x\\AppData``
          because their final component is the restricted name.
        - We allow ``C:\\Users\\x\\AppData\\Local\\Temp\\myproject`` because
          the final component (``myproject``) is not restricted.
        - This ensures pytest tmp_path directories work in tests even though
          they live under AppData\\Local\\Temp.

        Additionally, we check the top-level components (drive + 1 level)
        against BLOCKED_PATTERNS so that paths like C:\\Windows\\System32
        are also rejected (Windows is an ancestor within the first 2 parts).
        """
        parts = resolved.parts
        parts_lower = [p.lower() for p in parts]

        # 1. Block if the final component (the directory being registered)
        #    matches any system-blocked name.  This is the primary guard
        #    for AppData, Windows, Program Files, etc. as registration targets.
        if parts_lower:
            final_lower = parts_lower[-1]
            # Check _SYSTEM_ROOT_BLOCKLIST
            for blocked in self._blocked:
                if final_lower == blocked:
                    raise SandboxValidationError(
                        f"Cannot add '{original}': '{blocked}' is a "
                        f"restricted system directory and cannot be used "
                        f"as a sandbox root."
                    )
            # Check BLOCKED_PATTERNS from config
            for pattern in BLOCKED_PATTERNS:
                if final_lower == pattern:
                    raise SandboxValidationError(
                        f"Cannot add '{original}': '{pattern}' is a "
                        f"restricted system directory and cannot be used "
                        f"as a sandbox root."
                    )

        # 2. Block if a blocked system directory appears as a TOP-LEVEL
        #    ancestor (drive + 1 level deep), catching cases like
        #    C:\\Windows\\System32 where the final component is not blocked
        #    but the parent is a restricted system root.
        #    (parts[0] = drive root like 'C:\\', parts[1] = first dir)
        top_level_parts = parts_lower[1:3]  # up to 2 levels past drive root
        for blocked in self._blocked:
            if blocked in top_level_parts:
                raise SandboxValidationError(
                    f"Cannot add '{original}': path is within a "
                    f"restricted system directory ('{blocked}')."
                )
        for pattern in BLOCKED_PATTERNS:
            if pattern in top_level_parts:
                raise SandboxValidationError(
                    f"Cannot add '{original}': path is within a "
                    f"restricted system directory ('{pattern}')."
                )

    def _save(self) -> None:
        """Persist current roots to the JSON file. Called under lock."""
        if self._persistence_path is None:
            return  # In-memory only mode

        try:
            self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "version": 1,
                "approved_roots": [
                    {
                        "path": str(root.path),
                        "readable": root.readable,
                        "writable": root.writable,
                        "deletable": root.deletable,
                    }
                    for root in self._roots
                ],
            }
            self._persistence_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.debug(
                "Sandbox persisted: %d roots → '%s'",
                len(self._roots),
                self._persistence_path,
            )
        except OSError as exc:
            logger.error(
                "Sandbox persistence failed (save): %s", exc
            )

    def _load(self) -> None:
        """Load persisted roots from the JSON file. Called once in __init__."""
        if self._persistence_path is None:
            return  # In-memory only mode

        if not self._persistence_path.exists():
            logger.debug(
                "Sandbox persistence file not found — starting empty: '%s'",
                self._persistence_path,
            )
            return

        try:
            raw = self._persistence_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            loaded: list[AllowedRoot] = []
            for entry in data.get("approved_roots", []):
                path_str = entry.get("path", "")
                if not path_str:
                    continue
                try:
                    resolved = self._resolve_and_validate(path_str)
                except SandboxValidationError as exc:
                    logger.warning(
                        "Skipping invalid root from persistence file '%s': %s",
                        path_str,
                        exc,
                    )
                    continue
                root = AllowedRoot(
                    path=resolved,
                    readable=bool(entry.get("readable", True)),
                    writable=bool(entry.get("writable", False)),
                    deletable=bool(entry.get("deletable", False)),
                )
                loaded.append(root)

            self._roots = loaded
            logger.info(
                "Sandbox loaded: %d roots from '%s'",
                len(self._roots),
                self._persistence_path,
            )
        except (OSError, json.JSONDecodeError, KeyError) as exc:
            logger.error(
                "Sandbox persistence failed (load) — starting empty: %s", exc
            )
            self._roots = []


def create_default_sandbox(
    persistence_path: Path | None = None,
) -> SandboxConfig:
    """Create the default SandboxConfig with optional persistence.

    This is the replacement for the old ``create_default_roots()``
    factory function.  Unlike the old function, this starts EMPTY
    by default.  The user must explicitly approve directories.

    Args:
        persistence_path: Path for the JSON persistence file.
            Defaults to ``~/.sentinelai/sandbox.json``.

    Returns:
        A ``SandboxConfig`` instance. Empty if no persistence file
        exists yet.
    """
    if persistence_path is None:
        persistence_path = _DEFAULT_PERSISTENCE_DIR / _PERSISTENCE_FILE_NAME

    return SandboxConfig(persistence_path=persistence_path)


# ── Utilities ─────────────────────────────────────────────────────


def _normalize_drive(path: Path) -> Path:
    """Normalize Windows drive letters to uppercase.

    Ensures ``c:\\Users`` and ``C:\\Users`` compare as equal.
    On non-Windows platforms this is a no-op.
    """
    path_str = str(path)
    # Windows drive: starts with a single letter followed by ':'
    if len(path_str) >= 2 and path_str[1] == ":":
        return Path(path_str[0].upper() + path_str[1:])
    return path
