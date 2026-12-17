"""Golden snapshot test locking down existing policy & capability tables before Phase 1 migration."""

from __future__ import annotations

from app.policy import rules
from app.policy.risk import RiskLevel

GOLDEN_POLICY_RULES: dict[str, dict[str, object]] = {
    "chat": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "read_clipboard": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "write_clipboard": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": True},
    "open_browser": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "open_url": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "search_web": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "browser_download": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": True},
    "browser_automation": {"allowed": False, "risk": RiskLevel.HIGH, "confirmation": True},
    "open_application": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "create_folder": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": False},
    "read_file": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": False},
    "list_directory": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": False},
    "search_files": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "file_info": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "delete_file": {"allowed": True, "risk": RiskLevel.HIGH, "confirmation": True},
    "delete_folder": {"allowed": True, "risk": RiskLevel.HIGH, "confirmation": True},
    "shutdown": {"allowed": True, "risk": RiskLevel.CRITICAL, "confirmation": True},
    "shutdown_system": {"allowed": True, "risk": RiskLevel.CRITICAL, "confirmation": True},
    "python_version": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "git_version": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "whoami": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "hostname": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "system_info": {"allowed": True, "risk": RiskLevel.MEDIUM, "confirmation": False},
    "where": {"allowed": True, "risk": RiskLevel.LOW, "confirmation": False},
    "unsupported_operation": {"allowed": False, "risk": RiskLevel.HIGH, "confirmation": False},
}

GOLDEN_INTENT_TOOL_BINDING: dict[str, frozenset[str]] = {
    "chat": frozenset({"llm", "chat"}),
    "read_clipboard": frozenset({"clipboard"}),
    "write_clipboard": frozenset({"clipboard"}),
    "open_browser": frozenset({"browser"}),
    "open_url": frozenset({"browser"}),
    "search_web": frozenset({"browser"}),
    "browser_download": frozenset({"browser"}),
    "browser_automation": frozenset({"browser"}),
    "open_application": frozenset({"application"}),
    "create_folder": frozenset({"filesystem"}),
    "read_file": frozenset({"filesystem"}),
    "list_directory": frozenset({"filesystem"}),
    "search_files": frozenset({"filesystem"}),
    "file_info": frozenset({"filesystem"}),
    "delete_file": frozenset({"filesystem"}),
    "delete_folder": frozenset({"filesystem"}),
    "shutdown": frozenset({"system"}),
    "shutdown_system": frozenset({"system"}),
    "python_version": frozenset({"terminal"}),
    "git_version": frozenset({"terminal"}),
    "whoami": frozenset({"terminal"}),
    "hostname": frozenset({"terminal"}),
    "system_info": frozenset({"terminal"}),
    "where": frozenset({"terminal"}),
    "unsupported_operation": frozenset({"unknown"}),
}

GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS: frozenset[str] = frozenset(
    {"read_file", "list_directory", "search_files", "file_info"}
)

GOLDEN_IMPLEMENTED_INTENTS: frozenset[str] = frozenset(
    {
        "chat",
        "read_clipboard",
        "write_clipboard",
        "open_url",
        "search_web",
        "open_application",
        "python_version",
        "git_version",
        "whoami",
        "hostname",
        "system_info",
        "where",
    }
) | GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS

GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS: dict[str, bool] = {
    "read": True,
    "write": False,
    "delete": False,
}


def test_rules_match_golden_snapshot() -> None:
    assert dict(rules.POLICY_RULES) == GOLDEN_POLICY_RULES
    assert dict(rules.INTENT_TOOL_BINDING) == GOLDEN_INTENT_TOOL_BINDING
    assert rules.FILESYSTEM_IMPLEMENTED_INTENTS == GOLDEN_FILESYSTEM_IMPLEMENTED_INTENTS
    assert rules.IMPLEMENTED_INTENTS == GOLDEN_IMPLEMENTED_INTENTS
    assert dict(rules.SUPPORTED_FILESYSTEM_PERMISSIONS) == GOLDEN_SUPPORTED_FILESYSTEM_PERMISSIONS


def test_every_policy_rule_has_intent_tool_binding() -> None:
    assert set(rules.POLICY_RULES) == set(rules.INTENT_TOOL_BINDING)
    for intent in GOLDEN_POLICY_RULES:
        for tool in GOLDEN_INTENT_TOOL_BINDING[intent]:
            assert rules.is_authorized_pair(intent, tool) is True
        assert rules.is_implemented(intent) is (intent in GOLDEN_IMPLEMENTED_INTENTS)
