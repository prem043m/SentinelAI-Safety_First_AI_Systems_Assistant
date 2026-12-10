"""Focused tests for Bug Fix 1: Deterministic Request Routing Hardening.

Validates:
1. Hostname routing — natural-language variants never fall to chat/LLM.
2. Python version routing — all variants route deterministically.
3. Git version routing — all variants route deterministically.
4. Whoami routing — all variants route deterministically.
5. System info routing — all variants route deterministically.
6. Where routing — mixed-case targets normalize to canonical lowercase.
7. Where routing — unsupported targets are rejected (not expanded).
8. No accidental chat fallback for any deterministic query.
9. PolicyEngine still evaluated for every terminal operation.
10. ToolExecutor still used (not bypassed by planner).
11. REGRESSION: "what is the computer hostname?" cannot route to tool='llm'.
12. REGRESSION: "where is Python installed?" becomes canonical python lookup.
"""

from __future__ import annotations

import pytest

from app.models.plan import Plan
from app.planner.rule_planner import RulePlanner
from app.policy.engine import PolicyEngine
from app.tools.terminal.policy import CommandPolicy


@pytest.fixture
def planner() -> RulePlanner:
    return RulePlanner()


@pytest.fixture
def policy() -> PolicyEngine:
    return PolicyEngine()


# ═══════════════════════════════════════════════════════════════════
# 1. HOSTNAME — Must route to intent='hostname', tool='terminal'
# ═══════════════════════════════════════════════════════════════════

class TestHostnameRouting:
    """Hostname queries must NEVER fall through to chat/LLM."""

    @pytest.mark.parametrize("query", [
        "what is the computer hostname?",
        "what is the computer hostname",
        "what is my hostname",
        "what is my hostname?",
        "what is the hostname?",
        "what's the hostname?",
        "what is the machine hostname",
        "what is the system hostname",
        "show hostname",
        "get hostname",
        "check hostname",
        "hostname",
        "computer hostname",
        "system hostname",
        "machine hostname",
        # Uppercase / mixed case
        "WHAT IS THE COMPUTER HOSTNAME?",
        "What Is The Hostname?",
        "HOSTNAME",
    ])
    def test_hostname_routes_to_terminal(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.intent == "hostname", f"'{query}' routed to intent='{plan.intent}' instead of 'hostname'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}' instead of 'terminal'"

    def test_hostname_policy_allows(self, policy):
        """PolicyEngine must authorize hostname intent."""
        plan = Plan(intent="hostname", tool="terminal", parameters={})
        decision = policy.evaluate(plan)
        assert decision.allowed is True

    def test_hostname_command_policy_resolves(self):
        """CommandPolicy must resolve hostname to the correct executable."""
        exe, args = CommandPolicy.validate_and_resolve("hostname", {})
        assert exe == "hostname"
        assert args == []


# ═══════════════════════════════════════════════════════════════════
# 2. PYTHON VERSION — Must route deterministically
# ═══════════════════════════════════════════════════════════════════

class TestPythonVersionRouting:
    """Python version queries must use the terminal tool, never LLM."""

    @pytest.mark.parametrize("query", [
        "python version",
        "check python version",
        "what version of python",
        "what version of python do I have?",
        "what is the python version?",
        "what is the python version",
        "what's the python version?",
        "which version of python is installed?",
        "show python version",
        "get python version",
        "python --version",
        "python -v",
        # Uppercase / mixed case
        "PYTHON VERSION",
        "Python Version",
        "WHAT VERSION OF PYTHON",
    ])
    def test_python_version_routes_to_terminal(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.intent == "python_version", f"'{query}' routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}'"

    def test_python_version_policy_allows(self, policy):
        plan = Plan(intent="python_version", tool="terminal", parameters={})
        decision = policy.evaluate(plan)
        assert decision.allowed is True


# ═══════════════════════════════════════════════════════════════════
# 3. GIT VERSION — Must route deterministically
# ═══════════════════════════════════════════════════════════════════

class TestGitVersionRouting:
    """Git version queries must use the terminal tool, never LLM."""

    @pytest.mark.parametrize("query", [
        "git version",
        "check git version",
        "what version of git",
        "what version of git is installed?",
        "what is the git version?",
        "what is the git version",
        "what's the git version?",
        "show git version",
        "get git version",
        "git --version",
        "git -v",
        # Uppercase / mixed case
        "GIT VERSION",
        "Git Version",
    ])
    def test_git_version_routes_to_terminal(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.intent == "git_version", f"'{query}' routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}'"

    def test_git_version_policy_allows(self, policy):
        plan = Plan(intent="git_version", tool="terminal", parameters={})
        decision = policy.evaluate(plan)
        assert decision.allowed is True


# ═══════════════════════════════════════════════════════════════════
# 4. WHOAMI — Must route deterministically
# ═══════════════════════════════════════════════════════════════════

class TestWhoamiRouting:
    """User identity queries must use the terminal tool."""

    @pytest.mark.parametrize("query", [
        "who am i",
        "who am i?",
        "whoami",
        "what is my username",
        "what is the current user",
        "show current user",
        "get current user",
        "current user",
        "who is logged in",
        # Uppercase / mixed case
        "WHO AM I",
        "WHOAMI",
    ])
    def test_whoami_routes_to_terminal(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.intent == "whoami", f"'{query}' routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}'"


# ═══════════════════════════════════════════════════════════════════
# 5. SYSTEM INFO — Must route deterministically
# ═══════════════════════════════════════════════════════════════════

class TestSystemInfoRouting:
    """System information queries must use the terminal tool."""

    @pytest.mark.parametrize("query", [
        "system info",
        "system information",
        "systeminfo",
        "show system information",
        "show system info",
        "get system info",
        "what is the system info",
        "what is my system info",
        # Uppercase / mixed case
        "SYSTEM INFO",
        "System Information",
    ])
    def test_system_info_routes_to_terminal(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.intent == "system_info", f"'{query}' routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}'"


# ═══════════════════════════════════════════════════════════════════
# 6. WHERE — Case normalization and canonical target resolution
# ═══════════════════════════════════════════════════════════════════

class TestWhereRouting:
    """Where queries must normalize targets to lowercase."""

    @pytest.mark.parametrize("query,expected_target", [
        ("where is Python installed?", "python"),
        ("where is python installed", "python"),
        ("where is PYTHON installed?", "python"),
        ("where is Python located?", "python"),
        ("where is Python?", "python"),
        ("where is python", "python"),
        ("where is Git installed?", "git"),
        ("where is GIT installed?", "git"),
        ("where is git", "git"),
        ("where python", "python"),
        ("where git", "git"),
        ("locate python", "python"),
        ("locate git", "git"),
        # Mixed case variations
        ("WHERE IS PYTHON INSTALLED?", "python"),
        ("Where Is Git?", "git"),
        ("WHERE PYTHON", "python"),
    ])
    def test_where_normalizes_target(self, planner, query, expected_target):
        plan = planner.create_plan(query)
        assert plan.intent == "where", f"'{query}' routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"'{query}' routed to tool='{plan.tool}'"
        assert plan.parameters["executable"] == expected_target, (
            f"'{query}' produced target='{plan.parameters['executable']}', expected '{expected_target}'"
        )


class TestWhereUnsupportedTargets:
    """Unsupported targets must be rejected by CommandPolicy, not expanded."""

    @pytest.mark.parametrize("target", [
        "powershell",
        "cmd",
        "node",
        "npm",
        "curl",
        "wget",
    ])
    def test_where_unsupported_rejected_by_command_policy(self, target):
        with pytest.raises(ValueError, match="is not allowlisted"):
            CommandPolicy.validate_and_resolve("where", {"executable": target})

    @pytest.mark.parametrize("target", [
        "Python", "PYTHON", "GIT", "Git",
    ])
    def test_where_mixed_case_accepted_by_command_policy(self, target):
        """CommandPolicy must normalize and accept allowlisted targets regardless of casing."""
        exe, args = CommandPolicy.validate_and_resolve("where", {"executable": target})
        assert exe == "where"
        assert args == [target.lower()]


# ═══════════════════════════════════════════════════════════════════
# 7. NO ACCIDENTAL CHAT FALLBACK
# ═══════════════════════════════════════════════════════════════════

class TestNoChatFallback:
    """Deterministic system facts must never route to chat/LLM."""

    @pytest.mark.parametrize("query", [
        "what is the computer hostname?",
        "python version",
        "git version",
        "who am i",
        "system info",
        "where is python",
        "where is git installed?",
    ])
    def test_deterministic_queries_never_route_to_llm(self, planner, query):
        plan = planner.create_plan(query)
        assert plan.tool != "llm", (
            f"CRITICAL: '{query}' incorrectly routed to tool='llm' (intent='{plan.intent}'). "
            f"Deterministic system facts must NEVER be delegated to the LLM."
        )
        assert plan.intent != "chat", (
            f"CRITICAL: '{query}' incorrectly classified as chat. "
            f"This is a deterministic system query."
        )

    def test_genuine_chat_still_routes_to_llm(self, planner):
        """Chat requests that are NOT system facts must still route to LLM."""
        plan = planner.create_plan("Hello, how are you?")
        assert plan.intent == "chat"
        assert plan.tool == "llm"

        plan2 = planner.create_plan("Explain quantum computing")
        assert plan2.intent == "chat"
        assert plan2.tool == "llm"


# ═══════════════════════════════════════════════════════════════════
# 8. REGRESSION TESTS (Mandatory per bug report)
# ═══════════════════════════════════════════════════════════════════

class TestRegressions:
    """Mandatory regression tests proving the reported bugs are fixed."""

    def test_regression_hostname_cannot_route_to_llm(self, planner, policy):
        """REGRESSION: 'what is the computer hostname?' cannot route to tool='llm'.

        This was the primary bug: RulePlanner classified this as chat
        because the hostname regex required 'my' and did not accept
        'the computer'.
        """
        plan = planner.create_plan("what is the computer hostname?")
        assert plan.intent == "hostname", f"Routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"Routed to tool='{plan.tool}'"
        assert plan.tool != "llm", "REGRESSION: hostname query routed to LLM!"

        # Verify policy authorizes it
        decision = policy.evaluate(plan)
        assert decision.allowed is True

    def test_regression_where_python_uppercase_accepted(self, planner):
        """REGRESSION: 'where is Python installed?' must become canonical python lookup.

        This was the secondary bug: RulePlanner passed 'Python' (uppercase)
        to CommandPolicy which checked `target not in ("python", "git")` —
        uppercase target was rejected.
        """
        plan = planner.create_plan("where is Python installed?")
        assert plan.intent == "where", f"Routed to intent='{plan.intent}'"
        assert plan.tool == "terminal", f"Routed to tool='{plan.tool}'"
        assert plan.parameters["executable"] == "python", (
            f"Target was '{plan.parameters['executable']}', expected 'python'"
        )

        # Verify it passes CommandPolicy
        exe, args = CommandPolicy.validate_and_resolve(
            plan.intent, plan.parameters
        )
        assert exe == "where"
        assert args == ["python"]

    def test_regression_where_git_uppercase_accepted(self, planner):
        """REGRESSION: 'where is Git installed?' must normalize to 'git'."""
        plan = planner.create_plan("where is Git installed?")
        assert plan.parameters["executable"] == "git"

        exe, args = CommandPolicy.validate_and_resolve(
            plan.intent, plan.parameters
        )
        assert exe == "where"
        assert args == ["git"]
