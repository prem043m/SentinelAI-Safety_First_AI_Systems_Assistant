"""Regression test suite for P2 Stage 3: BUG-06.

Verifies:
1. PolicyEngine.evaluate type annotation does not use bare Any.
2. PolicyEngine.evaluate accepts Plan and returns expected PolicyDecision.
3. PolicyEngine.evaluate accepts PlanStep and returns expected PolicyDecision.
4. PolicyEngine.evaluate fails closed safely if plan is None or missing intent.
"""

from __future__ import annotations

import inspect
from typing import Any, get_type_hints
import pytest

from app.models.plan import Plan, PlanStep
from app.models.policy_decision import PolicyDecision
from app.policy.engine import PolicyEngine
from app.policy.risk import RiskLevel


class TestBUG06PolicyEngineTyping:
    """BUG-06: Strict typing and safe boundary enforcement in PolicyEngine."""

    def test_evaluate_signature_does_not_use_any(self) -> None:
        """Verify PolicyEngine.evaluate annotation does not accept bare Any."""
        sig = inspect.signature(PolicyEngine.evaluate)
        plan_param = sig.parameters["plan"]

        # Ensure 'Any' is not the literal annotation
        assert plan_param.annotation is not Any
        assert "Any" not in str(plan_param.annotation)
        assert "Plan" in str(plan_param.annotation)

    def test_evaluate_plan_object(self) -> None:
        """Verify normal Plan evaluation succeeds with expected risk decision."""
        engine = PolicyEngine()
        plan = Plan(intent="read_file", tool="filesystem", parameters={"path": "test.txt"})
        decision = engine.evaluate(plan)

        assert isinstance(decision, PolicyDecision)
        assert decision.allowed is True
        assert decision.risk == RiskLevel.MEDIUM

    def test_evaluate_plan_step_object(self) -> None:
        """Verify PlanStep evaluation succeeds with expected risk decision."""
        engine = PolicyEngine()
        step = PlanStep(id="s1", intent="read_file", tool="filesystem", parameters={"path": "test.txt"})
        decision = engine.evaluate(step)

        assert isinstance(decision, PolicyDecision)
        assert decision.allowed is True
        assert decision.risk == RiskLevel.MEDIUM

    def test_evaluate_none_fails_closed(self) -> None:
        """Verify passing None fails closed with CRITICAL risk instead of AttributeError."""
        engine = PolicyEngine()
        decision = engine.evaluate(None)  # type: ignore[arg-type]

        assert isinstance(decision, PolicyDecision)
        assert decision.allowed is False
        assert decision.risk == RiskLevel.CRITICAL
        assert "Invalid plan" in decision.reason

    def test_evaluate_invalid_object_fails_closed(self) -> None:
        """Verify passing an object without intent fails closed cleanly."""
        engine = PolicyEngine()
        decision = engine.evaluate("not a plan")  # type: ignore[arg-type]

        assert isinstance(decision, PolicyDecision)
        assert decision.allowed is False
        assert decision.risk == RiskLevel.CRITICAL
