"""Phase 1 Task 3 tests: built-in capability manifests matching golden rules and providers."""

from __future__ import annotations

from app.planner.capabilities.loader import CapabilityLoader
from app.registry.builtins import build_builtin_manifests
from tests.test_registry_golden import (
    GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS,
    GOLDEN_IMPLEMENTED_INTENTS,
    GOLDEN_INTENT_TOOL_BINDING,
    GOLDEN_POLICY_RULES,
)


def test_builtin_manifests_cover_all_eight_domains() -> None:
    manifests = build_builtin_manifests()
    tools = {m.tool for m in manifests}
    assert tools == {
        "llm",
        "clipboard",
        "filesystem",
        "application",
        "browser",
        "terminal",
        "system",
        "unknown",
    }


def test_builtin_manifests_match_golden_rules_and_bindings() -> None:
    manifests = build_builtin_manifests()

    derived_rules: dict[str, dict[str, object]] = {}
    derived_bindings: dict[str, frozenset[str]] = {}
    derived_implemented: set[str] = set()
    derived_fs_implemented: set[str] = set()

    for manifest in manifests:
        for op in manifest.operations:
            assert op.intent not in derived_rules, f"Duplicate intent {op.intent}"
            derived_rules[op.intent] = {
                "allowed": op.allowed,
                "risk": op.risk,
                "confirmation": op.confirmation,
            }
            derived_bindings[op.intent] = frozenset({manifest.tool, *op.extra_tools})
            if op.implemented:
                derived_implemented.add(op.intent)
                if manifest.tool == "filesystem":
                    derived_fs_implemented.add(op.intent)

    assert derived_rules == GOLDEN_POLICY_RULES
    assert derived_bindings == GOLDEN_INTENT_TOOL_BINDING
    assert frozenset(derived_implemented) == GOLDEN_IMPLEMENTED_INTENTS
    assert frozenset(derived_fs_implemented) == GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS


def test_builtin_implemented_intents_match_capability_providers() -> None:
    manifests = build_builtin_manifests()
    by_intent: dict[str, str] = {}
    for manifest in manifests:
        for op in manifest.operations:
            by_intent[op.intent] = manifest.tool

    provider_registry = CapabilityLoader().discover_and_load("app.tools")
    for intent_cap in provider_registry.all_intents():
        assert intent_cap.name in by_intent
        assert by_intent[intent_cap.name] == intent_cap.tool_name
