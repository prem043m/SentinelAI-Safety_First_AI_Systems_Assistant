"""Phase 1 Task 7 tests: projecting approved applications & Archon roots into ManifestRegistry."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.policy.risk import RiskLevel
from app.registry.manifest import (
    CapabilityManifest,
    ManifestSource,
    ManifestValidationError,
    OperationSpec,
)
from app.registry.projections import (
    default_seed_applications,
    project_applications_manifest,
    project_sandbox_folders_manifest,
)
from app.registry.store import ManifestRegistry
from app.tools.application.database import ApplicationDatabase, bootstrap_applications
from app.tools.application.models import Application, ApplicationSource
from app.tools.filesystem.config import AllowedRoot


def test_only_approved_applications_appear_in_projected_manifest() -> None:
    approved_app = Application(
        id="app-1",
        name="Calculator",
        path="calc.exe",
        aliases=("calculator",),
        approved=True,
        source=ApplicationSource.REGISTRY,
    )
    unapproved_app = Application(
        id="app-2",
        name="UntrustedTool",
        path="C:\\Temp\\evil.exe",
        aliases=("evil",),
        approved=False,
        source=ApplicationSource.DESKTOP,
    )

    manifest = project_applications_manifest([approved_app, unapproved_app])
    assert manifest is not None
    assert manifest.source is ManifestSource.APP
    assert manifest.tool == "application"
    assert "Calculator" in manifest.scopes
    assert "UntrustedTool" not in manifest.scopes
    assert {op.intent for op in manifest.operations} == {"open_application"}

    assert project_applications_manifest([unapproved_app]) is None


def test_projected_folders_respect_empty_sandbox_and_supported_permissions(tmp_path: Path) -> None:
    assert project_sandbox_folders_manifest([]) is None

    ro_dir = tmp_path / "readonly"
    rw_dir = tmp_path / "readwrite"
    ro_dir.mkdir()
    rw_dir.mkdir()

    ro_only = [AllowedRoot(path=ro_dir, readable=True, writable=False, deletable=False)]
    ro_manifest = project_sandbox_folders_manifest(
        ro_only,
        supported_permissions={"read": True, "write": False, "delete": False},
    )
    assert ro_manifest is not None
    assert ro_manifest.source is ManifestSource.FOLDER
    assert ro_manifest.tool == "filesystem"
    assert str(ro_dir) in ro_manifest.scopes
    assert {op.intent for op in ro_manifest.operations} == {
        "read_file",
        "list_directory",
        "search_files",
        "file_info",
    }

    # Even if a root is writable/deletable, unsupported write/delete intents are not emitted.
    rw_manifest = project_sandbox_folders_manifest(
        [
            AllowedRoot(path=ro_dir, readable=True, writable=False, deletable=False),
            AllowedRoot(path=rw_dir, readable=True, writable=True, deletable=True),
        ],
        supported_permissions={"read": True, "write": False, "delete": False},
    )
    assert rw_manifest is not None
    assert {op.intent for op in rw_manifest.operations} == {
        "read_file",
        "list_directory",
        "search_files",
        "file_info",
    }

    # A root with no readable permission when only read is supported yields zero effective ops.
    write_only = [AllowedRoot(path=rw_dir, readable=False, writable=True, deletable=True)]
    assert (
        project_sandbox_folders_manifest(
            write_only,
            supported_permissions={"read": True, "write": False, "delete": False},
        )
        is None
    )


def test_projected_app_or_folder_cannot_bypass_policy_floor_or_rebind_tool(tmp_path: Path) -> None:
    reg = ManifestRegistry(load_user_manifests=False)

    lowered_folder_manifest = CapabilityManifest(
        name="projected.filesystem",
        tool="filesystem",
        source=ManifestSource.FOLDER,
        operations=(
            OperationSpec(
                intent="read_file",
                risk=RiskLevel.LOW,  # built-in is MEDIUM
                confirmation=False,
                allowed=True,
                implemented=True,
            ),
        ),
        scopes=(str(tmp_path),),
    )
    with pytest.raises(ManifestValidationError, match="lower risk"):
        reg.register_manifest(lowered_folder_manifest)

    rebound_app_manifest = CapabilityManifest(
        name="projected.applications",
        tool="terminal",  # built-in open_application is bound to 'application'
        source=ManifestSource.APP,
        operations=(
            OperationSpec(
                intent="open_application",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
            ),
        ),
        scopes=("Calculator",),
    )
    with pytest.raises(ManifestValidationError, match="rebind"):
        reg.register_manifest(rebound_app_manifest)

    unimplemented_folder_manifest = CapabilityManifest(
        name="projected.filesystem",
        tool="filesystem",
        source=ManifestSource.FOLDER,
        operations=(
            OperationSpec(
                intent="delete_file",  # built-in is implemented=False
                risk=RiskLevel.HIGH,
                confirmation=True,
                allowed=True,
                implemented=True,
            ),
        ),
        scopes=(str(tmp_path),),
    )
    with pytest.raises(ManifestValidationError, match="unimplemented built-in intent"):
        reg.register_manifest(unimplemented_folder_manifest)


def test_application_database_remains_authoritative_store(tmp_path: Path) -> None:
    seed = default_seed_applications()
    boot = tuple(bootstrap_applications())
    assert [(a.id, a.name, a.path, a.aliases, a.approved, a.source, dict(a.metadata)) for a in boot] == [
        (a.id, a.name, a.path, a.aliases, a.approved, a.source, dict(a.metadata)) for a in seed
    ]

    db_path = tmp_path / "applications.json"
    db = ApplicationDatabase(file_path=db_path, seed=bootstrap_applications())
    assert db_path.exists()
    assert len(db.all()) == len(seed)

    reg = ManifestRegistry(load_user_manifests=False)
    folder = tmp_path / "docs"
    folder.mkdir()
    reg.sync_user_scopes(
        applications=db.all(),
        roots=[AllowedRoot(path=folder, readable=True, writable=False, deletable=False)],
    )

    assert reg.manifest_for("projected.applications") is not None
    assert reg.manifest_for("projected.filesystem") is not None

    # Clearing user scopes removes projected manifests without mutating built-in policy floors.
    reg.sync_user_scopes(applications=[], roots=[])
    assert reg.manifest_for("projected.applications") is None
    assert reg.manifest_for("projected.filesystem") is None
    assert reg.operation("open_application") is not None
    assert reg.operation("read_file") is not None
