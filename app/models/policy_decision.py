from dataclasses import dataclass

from app.policy.risk import RiskLevel
from app.policy.version import POLICY_VERSION


@dataclass(slots=True, frozen=True)
class PolicyDecision:

    allowed: bool

    risk: RiskLevel

    confirmation_required: bool

    reason: str | None = None

    policy_version: str = POLICY_VERSION

    # True when the operation is refused because it is not implemented (not a policy violation).
    unsupported: bool = False