from app.models.plan import Plan
from app.policy.engine import PolicyEngine
from app.policy.rules import POLICY_RULES
from app.policy.risk import RiskLevel


def test_chat_allowed():
    engine = PolicyEngine()

    plan = Plan(
        intent="chat",
        tool="llm",
        parameters={}
    )

    decision = engine.evaluate(plan)

    assert decision.allowed
    assert decision.risk == RiskLevel.LOW


def test_open_browser_is_defined_but_not_implemented():
    """open_browser has a risk tier but no tool implements it, so policy refuses it as unsupported."""
    decision = PolicyEngine().evaluate(Plan(intent="open_browser", tool="browser", parameters={}))

    assert POLICY_RULES["open_browser"]["allowed"] is True  # the defined risk tier
    assert not decision.allowed
    assert decision.unsupported


def test_open_url_allowed():
    engine = PolicyEngine()
    plan = Plan(intent="open_url", tool="browser", parameters={})
    decision = engine.evaluate(plan)
    assert decision.allowed
    assert decision.risk == RiskLevel.LOW
    assert not decision.confirmation_required


def test_search_web_allowed():
    engine = PolicyEngine()
    plan = Plan(intent="search_web", tool="browser", parameters={})
    decision = engine.evaluate(plan)
    assert decision.allowed
    assert decision.risk == RiskLevel.LOW
    assert not decision.confirmation_required


def test_create_folder_is_defined_but_not_implemented():
    decision = PolicyEngine().evaluate(Plan(intent="create_folder", tool="filesystem", parameters={}))

    assert POLICY_RULES["create_folder"]["allowed"] is True  # the defined risk tier
    assert not decision.allowed
    assert decision.unsupported


def test_delete_folder_tier_is_high_but_operation_is_not_implemented():
    decision = PolicyEngine().evaluate(Plan(intent="delete_folder", tool="filesystem", parameters={}))

    # Defined risk tier (used once the operation is implemented):
    assert POLICY_RULES["delete_folder"]["risk"] == RiskLevel.HIGH
    assert POLICY_RULES["delete_folder"]["confirmation"] is True
    # Today nothing can perform it, so it is refused as unsupported:
    assert not decision.allowed
    assert decision.unsupported
    assert not decision.confirmation_required


def test_shutdown_system_tier_is_critical_but_operation_is_not_implemented():
    decision = PolicyEngine().evaluate(Plan(intent="shutdown_system", tool="system", parameters={}))

    assert POLICY_RULES["shutdown_system"]["risk"] == RiskLevel.CRITICAL
    assert POLICY_RULES["shutdown_system"]["confirmation"] is True
    assert not decision.allowed
    assert decision.unsupported