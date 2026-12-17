"""Policy rule facade backed by the authoritative ManifestRegistry.

All policy metadata, intent-to-tool bindings, and implemented capability flags
are derived from ``app.registry.ManifestRegistry``. No duplicated rule tables
are maintained here.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, Mapping

from app.registry.store import ManifestRegistry

_DEFAULT_REGISTRY: ManifestRegistry | None = None


def get_default_registry() -> ManifestRegistry:
    """Return the process-wide default ManifestRegistry instance."""
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = ManifestRegistry()
    return _DEFAULT_REGISTRY


def get_policy_rule(intent: str) -> dict[str, Any] | None:
    """Return the policy rule dictionary for *intent*, or None if undefined."""
    op = get_default_registry().operation(intent)
    if op is None:
        return None
    return {
        "allowed": op.allowed,
        "risk": op.risk,
        "confirmation": op.confirmation,
    }


def is_authorized_pair(intent: str, tool: str) -> bool:
    """Return True only if *tool* is a bound executor for *intent*."""
    return get_default_registry().is_authorized_pair(intent, tool)


def is_implemented(intent: str) -> bool:
    """Return True if a runtime tool implements *intent*."""
    return get_default_registry().is_implemented(intent)


# Read-only compatibility views derived from the default ManifestRegistry.
_reg = get_default_registry()
POLICY_RULES: Mapping[str, dict[str, Any]] = MappingProxyType(_reg.as_policy_rules())
INTENT_TOOL_BINDING: Mapping[str, frozenset[str]] = MappingProxyType(_reg.as_intent_tool_binding())
FILESYSTEM_IMPLEMENTED_INTENTS: frozenset[str] = _reg.filesystem_implemented_intents()
IMPLEMENTED_INTENTS: frozenset[str] = _reg.implemented_intents()
SUPPORTED_FILESYSTEM_PERMISSIONS: Mapping[str, bool] = MappingProxyType(
    _reg.supported_filesystem_permissions()
)
