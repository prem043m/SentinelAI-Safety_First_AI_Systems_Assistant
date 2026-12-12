"""Authoritative ManifestRegistry loading built-in and user capability manifests."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from app.policy.risk import RiskLevel
from app.registry.builtins import build_builtin_manifests
from app.registry.manifest import (
    CapabilityManifest,
    ManifestSource,
    ManifestValidationError,
    OperationSpec,
    load_manifest_file,
)

if TYPE_CHECKING:
    from app.tools.application.models import Application
    from app.tools.filesystem.config import AllowedRoot

logger = logging.getLogger("SentinelAI.ManifestRegistry")

_UNSET = object()

_RISK_ORDER: dict[RiskLevel, int] = {
    RiskLevel.LOW: 1,
    RiskLevel.MEDIUM: 2,
    RiskLevel.HIGH: 3,
    RiskLevel.CRITICAL: 4,
}

# User JSON manifests may only reference real runtime tools (never reserved system/unknown domains).
_RESERVED_USER_TOOLS: frozenset[str] = frozenset({"system", "unknown"})
_RUNTIME_TOOLS: frozenset[str] = frozenset(
    {"llm", "clipboard", "filesystem", "application", "browser", "terminal"}
)


def default_capabilities_dir() -> Path:
    """Return the default directory for user-supplied capability manifest JSON files."""
    return Path.home() / ".sentinelai" / "capabilities"


class ManifestRegistry:
    """Single source of truth for SentinelAI capabilities, policy rules, and tool bindings."""

    def __init__(
        self,
        *,
        builtins: Iterable[CapabilityManifest] | None = None,
        user_dir: Path | str | None | object = _UNSET,
        load_user_manifests: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._manifests: dict[str, CapabilityManifest] = {}
        self._builtin_operations: dict[str, OperationSpec] = {}
        self._operations: dict[str, OperationSpec] = {}
        self._bindings: dict[str, frozenset[str]] = {}
        self._intent_manifest: dict[str, str] = {}
        self._slash_index: dict[str, str] = {}

        resolved_builtins = tuple(builtins) if builtins is not None else build_builtin_manifests()
        for manifest in resolved_builtins:
            self.register_manifest(manifest)

        if user_dir is _UNSET:
            self._user_dir: Path | None = default_capabilities_dir()
        elif user_dir is None:
            self._user_dir = None
        else:
            self._user_dir = Path(user_dir)

        if load_user_manifests and self._user_dir is not None:
            self._load_user_directory(self._user_dir)

    def register_manifest(self, manifest: CapabilityManifest) -> None:
        """Validate and atomically register a CapabilityManifest."""
        with self._lock:
            self._validate_manifest_against_policy_locked(manifest)

            if manifest.source is ManifestSource.BUILTIN:
                for op in manifest.operations:
                    self._builtin_operations[op.intent] = op

            # Commit all operations atomically after validation succeeds.
            self._manifests[manifest.name] = manifest
            for op in manifest.operations:
                self._operations[op.intent] = op
                self._bindings[op.intent] = frozenset({manifest.tool, *op.extra_tools})
                self._intent_manifest[op.intent] = manifest.name
                # Only update slash index when this registration specifies slash metadata
                # (projections omit slash metadata and preserve built-in slash bindings).
                if op.slash_name is not None or op.ui_aliases:
                    stale = [k for k, v in self._slash_index.items() if v == op.intent]
                    for k in stale:
                        del self._slash_index[k]
                    if op.slash_name is not None:
                        self._slash_index[op.slash_name] = op.intent
                    for alias in op.ui_aliases:
                        self._slash_index[alias] = op.intent

    def sync_user_scopes(
        self,
        *,
        applications: Iterable[Application] | None = None,
        roots: Iterable[AllowedRoot] | None = None,
    ) -> None:
        """Project approved applications and Archon roots into this registry."""
        from app.registry.projections import (
            PROJECTED_APPLICATIONS_MANIFEST,
            PROJECTED_FILESYSTEM_MANIFEST,
            project_applications_manifest,
            project_sandbox_folders_manifest,
        )

        if applications is not None:
            app_manifest = project_applications_manifest(applications)
            if app_manifest is not None:
                self.register_manifest(app_manifest)
            else:
                with self._lock:
                    self._manifests.pop(PROJECTED_APPLICATIONS_MANIFEST, None)

        if roots is not None:
            folder_manifest = project_sandbox_folders_manifest(
                roots,
                supported_permissions=self.supported_filesystem_permissions(),
            )
            if folder_manifest is not None:
                self.register_manifest(folder_manifest)
            else:
                with self._lock:
                    self._manifests.pop(PROJECTED_FILESYSTEM_MANIFEST, None)

    def _validate_manifest_against_policy_locked(self, manifest: CapabilityManifest) -> None:
        if manifest.source is ManifestSource.BUILTIN:
            seen_tokens: dict[str, str] = {}
            for op in manifest.operations:
                if op.intent in self._operations:
                    raise ManifestValidationError(
                        f"Duplicate built-in intent '{op.intent}' in manifest '{manifest.name}'."
                    )
                self._check_slash_collisions_locked(op, seen_tokens, manifest.name)
            return

        if manifest.source is ManifestSource.USER:
            if manifest.tool in _RESERVED_USER_TOOLS:
                raise ManifestValidationError(
                    f"User manifest '{manifest.name}' cannot target reserved tool '{manifest.tool}'."
                )
            if manifest.tool not in _RUNTIME_TOOLS:
                raise ManifestValidationError(
                    f"User manifest '{manifest.name}' references unknown tool '{manifest.tool}'."
                )

        seen_tokens = {}
        for op in manifest.operations:
            self._check_slash_collisions_locked(op, seen_tokens, manifest.name)
            proposed_tools = frozenset({manifest.tool, *op.extra_tools})

            existing_tools = self._bindings.get(op.intent)
            if existing_tools is not None and proposed_tools != existing_tools:
                raise ManifestValidationError(
                    f"Manifest '{manifest.name}' cannot rebind intent '{op.intent}' "
                    f"from {sorted(existing_tools)} to {sorted(proposed_tools)}."
                )

            builtin_op = self._builtin_operations.get(op.intent)
            if builtin_op is not None:
                if _RISK_ORDER[op.risk] < _RISK_ORDER[builtin_op.risk]:
                    raise ManifestValidationError(
                        f"Manifest '{manifest.name}' cannot lower risk of '{op.intent}' "
                        f"from {builtin_op.risk.value} to {op.risk.value}."
                    )
                if builtin_op.confirmation and not op.confirmation:
                    raise ManifestValidationError(
                        f"Manifest '{manifest.name}' cannot disable confirmation on '{op.intent}'."
                    )
                if not builtin_op.allowed and op.allowed:
                    raise ManifestValidationError(
                        f"Manifest '{manifest.name}' cannot allow blocked built-in intent '{op.intent}'."
                    )
                if not builtin_op.implemented and op.implemented:
                    raise ManifestValidationError(
                        f"Manifest '{manifest.name}' cannot mark unimplemented built-in intent "
                        f"'{op.intent}' as implemented."
                    )

    def _load_user_directory(self, directory: Path) -> None:
        if not directory.exists() or not directory.is_dir():
            return

        for json_file in sorted(directory.glob("*.json"), key=lambda p: p.name.casefold()):
            try:
                manifest = load_manifest_file(json_file, source=ManifestSource.USER)
                self.register_manifest(manifest)
                logger.info(
                    "Loaded user capability manifest '%s' (%d ops) from '%s'.",
                    manifest.name,
                    len(manifest.operations),
                    json_file,
                )
            except (ManifestValidationError, OSError) as exc:
                self._quarantine_file(json_file, exc)

    @staticmethod
    def _quarantine_file(path: Path, exc: Exception) -> None:
        try:
            target = path.with_name(f"{path.name}.corrupt-{int(time.time())}")
            if target.exists():
                target = path.with_name(f"{path.name}.corrupt-{time.time_ns()}")
            path.replace(target)
            logger.warning(
                "Quarantined invalid capability manifest '%s' -> '%s': %s",
                path,
                target,
                exc,
            )
        except OSError as move_exc:
            logger.warning("Failed to quarantine invalid manifest '%s': %s", path, move_exc)

    def _check_slash_collisions_locked(
        self,
        op: OperationSpec,
        seen_in_manifest: dict[str, str],
        manifest_name: str,
    ) -> None:
        tokens: list[str] = []
        if op.slash_name is not None:
            tokens.append(op.slash_name)
        tokens.extend(op.ui_aliases)
        for token in tokens:
            in_manifest_owner = seen_in_manifest.get(token)
            if in_manifest_owner is not None and in_manifest_owner != op.intent:
                raise ManifestValidationError(
                    f"Slash/alias collision for '/{token}' in manifest '{manifest_name}' "
                    f"between '{in_manifest_owner}' and '{op.intent}'."
                )
            existing_owner = self._slash_index.get(token)
            if existing_owner is not None and existing_owner != op.intent:
                raise ManifestValidationError(
                    f"Slash/alias collision for '/{token}' in manifest '{manifest_name}': "
                    f"already bound to intent '{existing_owner}'."
                )
            seen_in_manifest[token] = op.intent

    # ── Query API ─────────────────────────────────────────────────

    def operation(self, intent: str) -> OperationSpec | None:
        """Return the OperationSpec for *intent*, or None if unregistered."""
        with self._lock:
            return self._operations.get(intent)

    def lookup_slash(self, command: str) -> OperationSpec | None:
        """Resolve a slash command or alias (with or without leading '/') to OperationSpec."""
        if not isinstance(command, str):
            return None
        cleaned = command.strip().lstrip("/").lower()
        if not cleaned:
            return None
        with self._lock:
            intent = self._slash_index.get(cleaned)
            return self._operations.get(intent) if intent is not None else None

    def all_operations(self) -> tuple[OperationSpec, ...]:
        """Return all registered OperationSpec entries."""
        with self._lock:
            return tuple(self._operations.values())

    def tools_for(self, intent: str) -> frozenset[str]:
        """Return authorized tool names for *intent*, or empty frozenset if unknown."""
        with self._lock:
            return self._bindings.get(intent, frozenset())

    def is_authorized_pair(self, intent: str, tool: str) -> bool:
        """Return True only if *tool* is bound to *intent*."""
        with self._lock:
            allowed = self._bindings.get(intent)
            return allowed is not None and tool in allowed

    def is_implemented(self, intent: str) -> bool:
        """Return True only if *intent* is registered and marked implemented."""
        with self._lock:
            op = self._operations.get(intent)
            return bool(op is not None and op.implemented)

    def manifest_for(self, name: str) -> CapabilityManifest | None:
        """Return a registered CapabilityManifest by name."""
        with self._lock:
            return self._manifests.get(name)

    def all_manifests(self) -> tuple[CapabilityManifest, ...]:
        """Return all registered manifests."""
        with self._lock:
            return tuple(self._manifests.values())

    def implemented_intents(self) -> frozenset[str]:
        """Return the set of all implemented intent names."""
        with self._lock:
            return frozenset(
                intent for intent, op in self._operations.items() if op.implemented
            )

    def filesystem_implemented_intents(self) -> frozenset[str]:
        """Return implemented intents bound to the 'filesystem' tool."""
        with self._lock:
            return frozenset(
                intent
                for intent, op in self._operations.items()
                if op.implemented and "filesystem" in self._bindings.get(intent, frozenset())
            )

    def supported_filesystem_permissions(self) -> dict[str, bool]:
        """Return filesystem permission capabilities derived from implemented intents."""
        fs_impl = self.filesystem_implemented_intents()
        return {
            "read": bool({"read_file", "list_directory"} & fs_impl),
            "write": bool({"write_file", "create_folder"} & fs_impl),
            "delete": bool({"delete_file", "delete_folder"} & fs_impl),
        }

    def as_policy_rules(self) -> dict[str, dict[str, Any]]:
        """Project registered operations into the canonical POLICY_RULES dictionary shape."""
        with self._lock:
            return {
                intent: {
                    "allowed": op.allowed,
                    "risk": op.risk,
                    "confirmation": op.confirmation,
                }
                for intent, op in self._operations.items()
            }

    def as_intent_tool_binding(self) -> dict[str, frozenset[str]]:
        """Project registered bindings into the canonical INTENT_TOOL_BINDING mapping."""
        with self._lock:
            return dict(self._bindings)
