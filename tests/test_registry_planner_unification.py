"""Phase 1 Task 6 tests: unifying planner CapabilityRegistry & PromptBuilder with ManifestRegistry."""

from __future__ import annotations

from app.planner.capabilities.loader import CapabilityLoader
from app.planner.prompt_builder import DefaultPromptBuilder
from app.policy.risk import RiskLevel
from app.policy.rules import get_default_registry
from app.registry.manifest import CapabilityManifest, ManifestSource, OperationSpec
from app.registry.store import ManifestRegistry


def test_unified_capability_registry_excludes_unimplemented_and_disallowed_intents() -> None:
    manifest_reg = get_default_registry()
    cap_reg = CapabilityLoader().load_from_manifest_registry(manifest_reg)
    prompt = DefaultPromptBuilder(manifest_registry=manifest_reg).build("hello")

    for forbidden_intent in (
        "delete_file",
        "delete_folder",
        "create_folder",
        "shutdown",
        "shutdown_system",
        "open_browser",
        "browser_download",
        "browser_automation",
        "unsupported_operation",
    ):
        assert cap_reg.lookup_intent(forbidden_intent) is None
        assert forbidden_intent not in prompt


def test_unified_capability_registry_matches_policy_confirmation_and_tool_binding() -> None:
    manifest_reg = get_default_registry()
    cap_reg = CapabilityLoader().load_from_manifest_registry(manifest_reg)

    for intent_cap in cap_reg.all_intents():
        op = manifest_reg.operation(intent_cap.name)
        assert op is not None
        assert op.allowed is True
        assert op.implemented is True
        assert manifest_reg.is_authorized_pair(intent_cap.name, intent_cap.tool_name)
        assert intent_cap.requires_confirmation == op.confirmation
        assert intent_cap.risk_level == op.risk.value.lower()


def test_prompt_builder_reflects_custom_manifest_registry() -> None:
    custom = ManifestRegistry(
        builtins=[
            CapabilityManifest(
                name="clipboard",
                tool="clipboard",
                source=ManifestSource.BUILTIN,
                description="Clipboard subset",
                operations=(
                    OperationSpec(
                        intent="read_clipboard",
                        risk=RiskLevel.LOW,
                        confirmation=False,
                        allowed=True,
                        implemented=True,
                    ),
                ),
            )
        ],
        load_user_manifests=False,
    )

    builder = DefaultPromptBuilder(manifest_registry=custom)
    prompt = builder.build("show clipboard")

    assert "| clipboard |" in prompt
    assert "| read_clipboard |" in prompt
    assert "| write_clipboard |" not in prompt
    assert "| filesystem |" not in prompt
