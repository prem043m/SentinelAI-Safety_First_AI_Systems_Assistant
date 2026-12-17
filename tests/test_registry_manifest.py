"""Phase 1 Task 2 tests: CapabilityManifest, OperationSpec, and strict JSON validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.policy.risk import RiskLevel
from app.registry.manifest import (
    CapabilityManifest,
    ManifestSource,
    ManifestValidationError,
    OperationSpec,
    load_manifest_file,
    load_manifest_from_dict,
)


def test_valid_manifest_roundtrip_from_json(tmp_path: Path) -> None:
    payload = {
        "name": "sample_tool",
        "tool": "clipboard",
        "version": "1.2.0",
        "description": "Sample clipboard manifest",
        "operations": [
            {
                "intent": "read_clipboard",
                "risk": "LOW",
                "confirmation": False,
                "allowed": True,
                "implemented": True,
                "params_schema": {"max_chars": {"type": "integer"}},
                "description": "Read text from clipboard",
            }
        ],
    }
    manifest_file = tmp_path / "sample.json"
    manifest_file.write_text(json.dumps(payload), encoding="utf-8")

    manifest = load_manifest_file(manifest_file, source=ManifestSource.USER)
    assert isinstance(manifest, CapabilityManifest)
    assert manifest.name == "sample_tool"
    assert manifest.tool == "clipboard"
    assert manifest.source is ManifestSource.USER
    assert manifest.version == "1.2.0"
    assert len(manifest.operations) == 1
    op = manifest.operations[0]
    assert isinstance(op, OperationSpec)
    assert op.intent == "read_clipboard"
    assert op.risk is RiskLevel.LOW
    assert op.confirmation is False
    assert op.allowed is True
    assert op.implemented is True
    assert dict(op.params_schema) == {"max_chars": {"type": "integer"}}


def test_unknown_top_level_field_rejected() -> None:
    payload = {
        "name": "bad",
        "tool": "clipboard",
        "unexpected_flag": True,
        "operations": [
            {"intent": "read_clipboard", "risk": "LOW", "confirmation": False}
        ],
    }
    with pytest.raises(ManifestValidationError, match="unexpected_flag"):
        load_manifest_from_dict(payload)


def test_unknown_operation_field_rejected() -> None:
    payload = {
        "name": "bad_op",
        "tool": "clipboard",
        "operations": [
            {
                "intent": "read_clipboard",
                "risk": "LOW",
                "confirmation": False,
                "bypass_policy": True,
            }
        ],
    }
    with pytest.raises(ManifestValidationError, match="bypass_policy"):
        load_manifest_from_dict(payload)


@pytest.mark.parametrize("field,bad_val", [("confirmation", "false"), ("allowed", "0"), ("implemented", 1)])
def test_non_boolean_confirmation_or_allowed_rejected(field: str, bad_val: object) -> None:
    op = {"intent": "read_clipboard", "risk": "LOW", "confirmation": False, "allowed": True, "implemented": True}
    op[field] = bad_val
    payload = {"name": "bad_bool", "tool": "clipboard", "operations": [op]}
    with pytest.raises(ManifestValidationError, match="boolean"):
        load_manifest_from_dict(payload)


def test_duplicate_intent_within_manifest_rejected() -> None:
    payload = {
        "name": "dup",
        "tool": "clipboard",
        "operations": [
            {"intent": "read_clipboard", "risk": "LOW", "confirmation": False},
            {"intent": "read_clipboard", "risk": "LOW", "confirmation": False},
        ],
    }
    with pytest.raises(ManifestValidationError, match="duplicate"):
        load_manifest_from_dict(payload)


def test_invalid_risk_level_rejected() -> None:
    payload = {
        "name": "bad_risk",
        "tool": "clipboard",
        "operations": [
            {"intent": "read_clipboard", "risk": "EXTREME", "confirmation": False}
        ],
    }
    with pytest.raises(ManifestValidationError, match="risk"):
        load_manifest_from_dict(payload)


def test_empty_operations_or_tool_rejected() -> None:
    with pytest.raises(ManifestValidationError):
        load_manifest_from_dict({"name": "empty_ops", "tool": "clipboard", "operations": []})

    with pytest.raises(ManifestValidationError):
        load_manifest_from_dict(
            {
                "name": "empty_tool",
                "tool": "   ",
                "operations": [{"intent": "x", "risk": "LOW", "confirmation": False}],
            }
        )


def test_operation_spec_accepts_slash_and_ui_metadata_from_json() -> None:
    payload = {
        "name": "clip_ui",
        "tool": "clipboard",
        "operations": [
            {
                "intent": "read_clipboard",
                "risk": "LOW",
                "confirmation": False,
                "slash_name": "/Clip",
                "ui_group": "Clipboard",
                "ui_label": "Read Clipboard",
                "ui_aliases": ["/paste", "getclip"],
            }
        ],
    }
    manifest = load_manifest_from_dict(payload)
    op = manifest.operations[0]
    assert op.slash_name == "clip"
    assert op.ui_group == "Clipboard"
    assert op.ui_label == "Read Clipboard"
    assert op.ui_aliases == ("paste", "getclip")


def test_operation_spec_rejects_invalid_slash_or_duplicate_alias() -> None:
    with pytest.raises(ManifestValidationError):
        load_manifest_from_dict(
            {
                "name": "bad_slash",
                "tool": "clipboard",
                "operations": [
                    {
                        "intent": "read_clipboard",
                        "risk": "LOW",
                        "confirmation": False,
                        "slash_name": "/bad space",
                    }
                ],
            }
        )

    with pytest.raises(ManifestValidationError):
        load_manifest_from_dict(
            {
                "name": "self_dup_alias",
                "tool": "clipboard",
                "operations": [
                    {
                        "intent": "read_clipboard",
                        "risk": "LOW",
                        "confirmation": False,
                        "slash_name": "clip",
                        "ui_aliases": ["clip"],
                    }
                ],
            }
        )

