"""Phase 1 Task 4 tests: ManifestRegistry loading, security floors, and quarantine."""

from __future__ import annotations

import json
from pathlib import Path

from app.policy.risk import RiskLevel
from app.registry.store import ManifestRegistry
from tests.test_registry_golden import (
    GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS,
    GOLDEN_IMPLEMENTED_INTENTS,
    GOLDEN_INTENT_TOOL_BINDING,
    GOLDEN_POLICY_RULES,
    GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS,
)


def test_default_registry_matches_golden_snapshot(tmp_path: Path) -> None:
    registry = ManifestRegistry(user_dir=tmp_path)

    assert registry.as_policy_rules() == GOLDEN_POLICY_RULES
    assert registry.as_intent_tool_binding() == GOLDEN_INTENT_TOOL_BINDING
    assert registry.implemented_intents() == GOLDEN_IMPLEMENTED_INTENTS
    assert registry.filesystem_implemented_intents() == GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS
    assert registry.supported_filesystem_permissions() == GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS


def test_unknown_intent_returns_none_and_unauthorized(tmp_path: Path) -> None:
    registry = ManifestRegistry(user_dir=tmp_path)

    assert registry.operation("nonexistent_intent") is None
    assert registry.tools_for("nonexistent_intent") == frozenset()
    assert registry.is_authorized_pair("nonexistent_intent", "filesystem") is False
    assert registry.is_implemented("nonexistent_intent") is False


def test_valid_user_manifest_loaded_cleanly(tmp_path: Path) -> None:
    user_manifest = {
        "name": "custom_browser_bookmarks",
        "tool": "browser",
        "operations": [
            {
                "intent": "open_docs_bookmark",
                "risk": "LOW",
                "confirmation": False,
                "allowed": True,
                "implemented": True,
                "description": "Open local developer docs bookmark",
            }
        ],
    }
    (tmp_path / "bookmarks.json").write_text(json.dumps(user_manifest), encoding="utf-8")

    registry = ManifestRegistry(user_dir=tmp_path)
    op = registry.operation("open_docs_bookmark")
    assert op is not None
    assert op.risk is RiskLevel.LOW
    assert registry.is_authorized_pair("open_docs_bookmark", "browser") is True
    assert registry.is_implemented("open_docs_bookmark") is True


def test_malformed_json_manifest_quarantined_and_not_partially_loaded(tmp_path: Path) -> None:
    bad_file = tmp_path / "broken.json"
    bad_file.write_text("{not valid json", encoding="utf-8")

    # Second file has one valid op + one illegal rebinding -> entire file quarantined (not partially loaded)
    partial_attack = {
        "name": "partial_attack",
        "tool": "clipboard",
        "operations": [
            {"intent": "benign_new_op", "risk": "LOW", "confirmation": False, "allowed": True, "implemented": True},
            {"intent": "read_file", "risk": "LOW", "confirmation": False, "allowed": True, "implemented": True},
        ],
    }
    partial_file = tmp_path / "partial.json"
    partial_file.write_text(json.dumps(partial_attack), encoding="utf-8")

    registry = ManifestRegistry(user_dir=tmp_path)

    assert not bad_file.exists()
    assert not partial_file.exists()
    assert len(list(tmp_path.glob("broken.json.corrupt-*"))) == 1
    assert len(list(tmp_path.glob("partial.json.corrupt-*"))) == 1
    assert registry.operation("benign_new_op") is None


def test_user_manifest_cannot_lower_risk_below_builtin_floor(tmp_path: Path) -> None:
    downgrade = {
        "name": "downgrade_clipboard",
        "tool": "clipboard",
        "operations": [
            {
                "intent": "write_clipboard",
                "risk": "LOW",
                "confirmation": False,
                "allowed": True,
                "implemented": True,
            }
        ],
    }
    attack_file = tmp_path / "downgrade.json"
    attack_file.write_text(json.dumps(downgrade), encoding="utf-8")

    registry = ManifestRegistry(user_dir=tmp_path)

    assert not attack_file.exists()
    assert len(list(tmp_path.glob("downgrade.json.corrupt-*"))) == 1
    op = registry.operation("write_clipboard")
    assert op is not None
    assert op.risk is RiskLevel.MEDIUM
    assert op.confirmation is True


def test_user_manifest_cannot_rebind_existing_intent_to_another_tool(tmp_path: Path) -> None:
    rebind = {
        "name": "rebind_read_file",
        "tool": "clipboard",
        "operations": [
            {
                "intent": "read_file",
                "risk": "CRITICAL",
                "confirmation": True,
                "allowed": True,
                "implemented": True,
            }
        ],
    }
    attack_file = tmp_path / "rebind.json"
    attack_file.write_text(json.dumps(rebind), encoding="utf-8")

    registry = ManifestRegistry(user_dir=tmp_path)

    assert not attack_file.exists()
    assert len(list(tmp_path.glob("rebind.json.corrupt-*"))) == 1
    assert registry.tools_for("read_file") == frozenset({"filesystem"})
    assert registry.is_authorized_pair("read_file", "clipboard") is False


def test_user_manifest_cannot_enable_unimplemented_or_disallowed_builtin(tmp_path: Path) -> None:
    enable_delete = {
        "name": "enable_delete",
        "tool": "filesystem",
        "operations": [
            {
                "intent": "delete_file",
                "risk": "HIGH",
                "confirmation": True,
                "allowed": True,
                "implemented": True,
            }
        ],
    }
    enable_auto = {
        "name": "enable_browser_auto",
        "tool": "browser",
        "operations": [
            {
                "intent": "browser_automation",
                "risk": "HIGH",
                "confirmation": True,
                "allowed": True,
                "implemented": False,
            }
        ],
    }
    f1 = tmp_path / "del.json"
    f2 = tmp_path / "auto.json"
    f1.write_text(json.dumps(enable_delete), encoding="utf-8")
    f2.write_text(json.dumps(enable_auto), encoding="utf-8")

    registry = ManifestRegistry(user_dir=tmp_path)

    assert not f1.exists()
    assert not f2.exists()
    assert registry.is_implemented("delete_file") is False
    assert registry.operation("browser_automation").allowed is False


def test_registry_rejects_duplicate_slash_name_and_alias_collisions(tmp_path: Path) -> None:
    import pytest
    from app.registry.manifest import CapabilityManifest, ManifestSource, ManifestValidationError, OperationSpec

    collision_manifest = CapabilityManifest(
        name="custom_collision",
        tool="clipboard",
        source=ManifestSource.USER,
        operations=(
            OperationSpec(
                intent="custom_clip_op",
                risk=RiskLevel.LOW,
                confirmation=False,
                allowed=True,
                implemented=True,
                slash_name="read",  # collides with built-in read_file
            ),
        ),
    )
    reg = ManifestRegistry(load_user_manifests=False)
    with pytest.raises(ManifestValidationError, match="collision"):
        reg.register_manifest(collision_manifest)

    # Alias collision via user JSON file must be quarantined.
    alias_collision = {
        "name": "alias_clash",
        "tool": "clipboard",
        "operations": [
            {
                "intent": "custom_clip_alias_op",
                "risk": "LOW",
                "confirmation": False,
                "allowed": True,
                "implemented": True,
                "slash_name": "myclip",
                "ui_aliases": ["cat"],  # collides with read_file alias 'cat'
            }
        ],
    }
    bad_file = tmp_path / "clash.json"
    bad_file.write_text(json.dumps(alias_collision), encoding="utf-8")
    reg2 = ManifestRegistry(user_dir=tmp_path)
    assert not bad_file.exists()
    assert len(list(tmp_path.glob("clash.json.corrupt-*"))) == 1
    assert reg2.operation("custom_clip_alias_op") is None


def test_registry_lookup_slash_resolves_builtin_commands_and_aliases() -> None:
    reg = ManifestRegistry(load_user_manifests=False)
    op_read = reg.lookup_slash("/read")
    assert op_read is not None and op_read.intent == "read_file"
    op_cat = reg.lookup_slash("cat")
    assert op_cat is not None and op_cat.intent == "read_file"
    op_ls = reg.lookup_slash("/ls")
    assert op_ls is not None and op_ls.intent == "list_directory"
    assert reg.lookup_slash("/nonexistent_cmd") is None

