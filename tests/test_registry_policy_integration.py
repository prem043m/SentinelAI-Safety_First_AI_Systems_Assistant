"""Phase 1 Task 5 tests: PolicyEngine, ToolExecutor, and rules.py backed by ManifestRegistry."""

from __future__ import annotations

from app.models.plan import Plan
from app.policy.engine import PolicyEngine
from app.policy.risk import RiskLevel
from app.policy.rules import get_default_registry, get_policy_rule, is_authorized_pair, is_implemented
from app.registry.manifest import CapabilityManifest, ManifestSource, OperationSpec
from app.registry.store import ManifestRegistry
from app.tools.executor import ToolExecutor
from app.tools.filesystem.tool import FilesystemTool
from app.tools.result import ExecutionResult
from tests.test_registry_golden import (
    GOLDEN_IMPLEMENTED_INTENTS,
    GOLDEN_INTENT_TOOL_BINDING,
    GOLDEN_POLICY_RULES,
    GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS,
)


class _StubTool:
    def __init__(self) -> None:
        self.calls: list[Plan] = []

    def execute(self, plan: Plan) -> ExecutionResult:
        self.calls.append(plan)
        return ExecutionResult(success=True, message="OK")


def test_policy_engine_uses_injected_manifest_registry() -> None:
    custom = ManifestRegistry(
        builtins=[
            CapabilityManifest(
                name="custom",
                tool="custom_tool",
                source=ManifestSource.BUILTIN,
                operations=(
                    OperationSpec(
                        intent="custom_op",
                        risk=RiskLevel.HIGH,
                        confirmation=True,
                        allowed=True,
                        implemented=True,
                    ),
                ),
            )
        ],
        load_user_manifests=False,
    )
    engine = PolicyEngine(registry=custom)

    dec_ok = engine.evaluate(Plan(intent="custom_op", tool="custom_tool", parameters={}))
    assert dec_ok.allowed is True
    assert dec_ok.risk is RiskLevel.HIGH
    assert dec_ok.confirmation_required is True

    # Built-in intents not in the injected registry must fail closed.
    dec_missing = engine.evaluate(Plan(intent="chat", tool="llm", parameters={}))
    assert dec_missing.allowed is False
    assert dec_missing.risk is RiskLevel.CRITICAL


def test_tool_executor_uses_injected_manifest_registry() -> None:
    custom = ManifestRegistry(
        builtins=[
            CapabilityManifest(
                name="custom",
                tool="alpha",
                source=ManifestSource.BUILTIN,
                operations=(
                    OperationSpec(
                        intent="do_alpha",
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
    alpha = _StubTool()
    beta = _StubTool()
    executor = ToolExecutor({"alpha": alpha, "beta": beta}, capability_registry=custom)

    res_ok = executor.execute(Plan(intent="do_alpha", tool="alpha", parameters={}))
    assert res_ok.success is True
    assert len(alpha.calls) == 1

    res_bad = executor.execute(Plan(intent="do_alpha", tool="beta", parameters={}))
    assert res_bad.success is False
    assert beta.calls == []


def test_rules_wrappers_match_golden_snapshot() -> None:
    reg = get_default_registry()
    assert isinstance(reg, ManifestRegistry)

    for intent, expected in GOLDEN_POLICY_RULES.items():
        rule = get_policy_rule(intent)
        assert rule == expected
        for tool in GOLDEN_INTENT_TOOL_BINDING[intent]:
            assert is_authorized_pair(intent, tool) is True
        assert is_implemented(intent) is (intent in GOLDEN_IMPLEMENTED_INTENTS)

    assert get_policy_rule("nonexistent") is None
    assert is_authorized_pair("nonexistent", "llm") is False
    assert is_implemented("nonexistent") is False


def test_filesystem_tool_and_settings_permissions_read_registry() -> None:
    reg = get_default_registry()
    assert FilesystemTool.SUPPORTED_INTENTS == reg.filesystem_implemented_intents()
    assert reg.supported_filesystem_permissions() == GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS
