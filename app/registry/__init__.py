"""Manifest-driven capability registry package for SentinelAI."""

from app.registry.builtins import build_builtin_manifests
from app.registry.manifest import (
    CapabilityManifest,
    ManifestSource,
    ManifestValidationError,
    OperationSpec,
    load_manifest_file,
    load_manifest_from_dict,
)
from app.registry.store import ManifestRegistry, default_capabilities_dir

__all__ = [
    "CapabilityManifest",
    "ManifestRegistry",
    "ManifestSource",
    "ManifestValidationError",
    "OperationSpec",
    "build_builtin_manifests",
    "default_capabilities_dir",
    "load_manifest_file",
    "load_manifest_from_dict",
]
