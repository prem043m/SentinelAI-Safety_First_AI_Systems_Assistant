"""Projections from authoritative user stores (apps, Archon roots) into ManifestRegistry."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, Mapping

from app.policy.risk import RiskLevel
from app.registry.manifest import CapabilityManifest, ManifestSource, OperationSpec

if TYPE_CHECKING:
    from app.tools.application.models import Application
    from app.tools.filesystem.config import AllowedRoot

PROJECTED_APPLICATIONS_MANIFEST = "projected.applications"
PROJECTED_FILESYSTEM_MANIFEST = "projected.filesystem"


def default_seed_applications() -> tuple[Application, ...]:
    """Return the canonical built-in seed applications for initial database creation."""
    from app.tools.application.database import build_application_id
    from app.tools.application.models import Application, ApplicationSource

    seeded = [
        ("Calculator", "calc.exe", ("calculator",), None),
        ("Notepad", "notepad.exe", ("notepad",), None),
        (
            "Google Chrome",
            "chrome.exe",
            ("chrome", "google chrome"),
            {
                "fallback_paths": [
                    r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
                    r"C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
                ]
            },
        ),
        (
            "Microsoft Edge",
            "msedge.exe",
            ("edge", "microsoft edge"),
            {
                "fallback_paths": [
                    r"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
                    r"C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
                ]
            },
        ),
        (
            "File Explorer",
            "explorer.exe",
            ("explorer", "file explorer", "files"),
            {"fallback_paths": [r"C:\\Windows\\explorer.exe"]},
        ),
        (
            "Visual Studio Code",
            "code.cmd",
            ("vs code", "vscode", "visual studio code"),
            {
                "fallback_paths": [
                    r"C:\\Users\\%USERNAME%\\AppData\\Local\\Programs\\Microsoft VS Code\\Code.exe",
                    r"C:\\Program Files\\Microsoft VS Code\\Code.exe",
                    r"C:\\Program Files (x86)\\Microsoft VS Code\\Code.exe",
                ]
            },
        ),
    ]

    return tuple(
        Application(
            id=build_application_id(name, path, ApplicationSource.REGISTRY),
            name=name,
            path=path,
            aliases=aliases,
            approved=True,
            source=ApplicationSource.REGISTRY,
            metadata=metadata or {},
        )
        for name, path, aliases, metadata in seeded
    )


def project_applications_manifest(
    applications: Iterable[Application],
) -> CapabilityManifest | None:
    """Project currently approved applications into a ManifestSource.APP manifest.

    Returns ``None`` when no applications are approved. Projected manifests obey
    built-in policy floors and are metadata/scope projections over ``applications.json``.
    """
    approved = [app for app in applications if app.approved]
    if not approved:
        return None

    scopes = tuple(dict.fromkeys(app.name for app in approved if app.name.strip()))
    operations = (
        OperationSpec(
            intent="open_application",
            risk=RiskLevel.LOW,
            confirmation=False,
            allowed=True,
            implemented=True,
            description="Launch an approved desktop application.",
        ),
    )
    return CapabilityManifest(
        name=PROJECTED_APPLICATIONS_MANIFEST,
        tool="application",
        source=ManifestSource.APP,
        version="1.0.0",
        description="Projected capability scopes for user-approved applications.",
        operations=operations,
        scopes=scopes,
    )


def project_sandbox_folders_manifest(
    roots: Iterable[AllowedRoot],
    supported_permissions: Mapping[str, bool] | None = None,
) -> CapabilityManifest | None:
    """Project Archon-approved filesystem roots into a ManifestSource.FOLDER manifest.

    Returns ``None`` if no roots are configured (empty sandbox = zero authority)
    or if none of the configured roots grant any implemented filesystem operation.
    """
    root_list = list(roots)
    if not root_list:
        return None

    perms = (
        dict(supported_permissions)
        if supported_permissions is not None
        else {"read": True, "write": False, "delete": False}
    )

    ops: list[OperationSpec] = []
    if perms.get("read", False) and any(root.readable for root in root_list):
        ops.extend(
            (
                OperationSpec(
                    intent="read_file",
                    risk=RiskLevel.MEDIUM,
                    confirmation=False,
                    allowed=True,
                    implemented=True,
                    description="Read file contents within Archon-approved roots.",
                ),
                OperationSpec(
                    intent="list_directory",
                    risk=RiskLevel.MEDIUM,
                    confirmation=False,
                    allowed=True,
                    implemented=True,
                    description="List directory entries within Archon-approved roots.",
                ),
                OperationSpec(
                    intent="search_files",
                    risk=RiskLevel.LOW,
                    confirmation=False,
                    allowed=True,
                    implemented=True,
                    description="Search files within Archon-approved roots.",
                ),
                OperationSpec(
                    intent="file_info",
                    risk=RiskLevel.LOW,
                    confirmation=False,
                    allowed=True,
                    implemented=True,
                    description="Inspect file metadata within Archon-approved roots.",
                ),
            )
        )

    if not ops:
        return None

    scopes = tuple(dict.fromkeys(str(root.path) for root in root_list))
    return CapabilityManifest(
        name=PROJECTED_FILESYSTEM_MANIFEST,
        tool="filesystem",
        source=ManifestSource.FOLDER,
        version="1.0.0",
        description="Projected capability scopes for Archon-approved filesystem roots.",
        operations=tuple(ops),
        scopes=scopes,
    )
