"""ArchonAuthority — SentinelAI Filesystem Authority Facade.

Archon is SentinelAI's sole filesystem authority boundary.
This module provides a clean, application-level interface for:
- inspecting sandbox configuration and approved roots
- validating filesystem targets against approved roots
- checking filesystem authorization for operations (read/write/delete)
- producing audit and inspection information for Aegis / GUI layers

Architectural invariants:
- ArchonAuthority is a thin inspection and validation facade.
- It delegates all root persistence and storage to ``SandboxConfig``.
- It delegates all path canonicalization, containment, and reparse-point
  security to ``PathValidator``.
- It NEVER reads, writes, or deletes files.
- It NEVER executes shell commands or subprocesses.
- It NEVER provides an LLM-facing or planner-facing mechanism to add,
  remove, or clear approved roots.
- An unconfigured/empty sandbox has ZERO filesystem authority (deny all).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.tools.filesystem.config import AllowedRoot, FileOperation
from app.tools.filesystem.sandbox import SandboxConfig, create_default_sandbox
from app.tools.filesystem.validator import (
    PathValidationError,
    PathValidator,
    ValidatedPath,
)

logger = logging.getLogger("SentinelAI.Archon.Authority")


@dataclass(frozen=True, slots=True)
class ArchonAuthorizationResult:
    """Structured result of an Archon filesystem authorization check.

    Attributes:
        allowed: True if the operation is permitted under an approved root.
        reason: Human-readable explanation of authorization or denial.
        canonical_path: Resolved canonical Path when allowed, else None.
        root: The AllowedRoot granting permission when allowed, else None.
        operation: The requested FileOperation.
    """

    allowed: bool
    reason: str
    canonical_path: Path | None = None
    root: AllowedRoot | None = None
    operation: FileOperation | None = None


class ArchonAuthority:
    """Application-facing filesystem authority facade for SentinelAI.

    Provides a centralized, deterministic authority interface for Aegis,
    Controllers, and GUI components to inspect sandbox state and validate
    filesystem targets without performing any filesystem I/O operations.

    Args:
        sandbox: The backing ``SandboxConfig`` instance. If omitted,
            the default persistent sandbox configuration is loaded.
    """

    def __init__(self, sandbox: SandboxConfig | None = None) -> None:
        if sandbox is None:
            self._sandbox = create_default_sandbox()
        else:
            self._sandbox = sandbox

    @property
    def sandbox_config(self) -> SandboxConfig:
        """The underlying SandboxConfig instance."""
        return self._sandbox

    # ── Inspection API ─────────────────────────────────────────────

    def is_configured(self) -> bool:
        """Return True if at least one approved root is configured.

        If False, SentinelAI possesses zero filesystem authority and
        all filesystem operations will be denied.
        """
        return not self._sandbox.is_empty()

    def is_empty(self) -> bool:
        """Return True if no roots are approved (deny-all state)."""
        return self._sandbox.is_empty()

    def get_roots(self) -> list[AllowedRoot]:
        """Return a snapshot of the currently approved AllowedRoot instances.

        Returns an empty list if no roots are approved.
        """
        return self._sandbox.get_roots()

    def list_roots(self) -> list[dict[str, Any]]:
        """Return a serializable list of approved roots for GUI / audit.

        Each dictionary contains:
            - ``path`` (str)
            - ``readable`` (bool)
            - ``writable`` (bool)
            - ``deletable`` (bool)
        """
        return self._sandbox.list_roots()

    def inspect(self) -> dict[str, Any]:
        """Produce structured audit and configuration inspection information.

        Returns a dictionary summarizing:
            - ``configured`` (bool): Whether any roots are approved.
            - ``root_count`` (int): Total number of approved roots.
            - ``roots`` (list[dict]): Details of approved roots and permissions.
        """
        roots = self._sandbox.list_roots()
        return {
            "configured": len(roots) > 0,
            "root_count": len(roots),
            "roots": roots,
        }

    # ── Validation & Authorization API ────────────────────────────

    def validate_path(
        self,
        path: str | Path,
        operation: FileOperation | str = FileOperation.READ,
    ) -> ValidatedPath:
        """Validate a target path for a specific filesystem operation.

        Delegates completely to ``PathValidator`` using the current
        approved roots from ``SandboxConfig``.

        Args:
            path: Target path string or Path object.
            operation: Requested FileOperation (or string name).

        Returns:
            ValidatedPath: Canonical resolved path, matching root, and original string.

        Raises:
            PathValidationError: If the path fails security validation
                (outside approved roots, system-blocked path, reparse-point
                escape, permission denied, or invalid path syntax).
        """
        resolved_op = self._resolve_operation(operation)
        validator = PathValidator(roots=self._sandbox.get_roots())
        return validator.validate(str(path), resolved_op)

    def check_authorization(
        self,
        path: str | Path,
        operation: FileOperation | str = FileOperation.READ,
    ) -> ArchonAuthorizationResult:
        """Check whether a target path is authorized for an operation.

        Unlike ``validate_path``, this method does not raise
        ``PathValidationError`` on rejection. Instead, it returns a
        structured ``ArchonAuthorizationResult``.

        Args:
            path: Target path string or Path object.
            operation: Requested FileOperation (or string name).

        Returns:
            ArchonAuthorizationResult indicating whether access is allowed,
            with reason, canonical path, and root metadata.
        """
        try:
            resolved_op = self._resolve_operation(operation)
        except PathValidationError as exc:
            return ArchonAuthorizationResult(
                allowed=False,
                reason=exc.reason,
                canonical_path=None,
                root=None,
                operation=None,
            )

        try:
            validated = self.validate_path(path, resolved_op)
            return ArchonAuthorizationResult(
                allowed=True,
                reason="Path is authorized under approved sandbox root.",
                canonical_path=validated.canonical,
                root=validated.root,
                operation=resolved_op,
            )
        except PathValidationError as exc:
            return ArchonAuthorizationResult(
                allowed=False,
                reason=exc.reason,
                canonical_path=None,
                root=None,
                operation=resolved_op,
            )

    # ── Internal Helpers ───────────────────────────────────────────

    @staticmethod
    def _resolve_operation(operation: FileOperation | str) -> FileOperation:
        """Normalize operation input to a FileOperation enum."""
        if isinstance(operation, FileOperation):
            return operation
        if isinstance(operation, str):
            try:
                return FileOperation(operation.strip().lower())
            except ValueError:
                raise PathValidationError(
                    f"Invalid filesystem operation: '{operation}'."
                )
        raise PathValidationError(
            f"Expected FileOperation or str, got {type(operation).__name__}."
        )
