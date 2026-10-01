"""Plan model definition for SentinelAI workflow execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.config.settings import MAX_WORKFLOW_STEPS


class PlanOutcome(str, Enum):
    """The outcome status of the planning phase."""

    KNOWN = "known"
    CHAT = "chat"
    UNSUPPORTED = "unsupported"


@dataclass(slots=True)
class PlanStep:
    """A single atomic step in an execution plan."""

    id: str
    intent: str
    tool: str
    parameters: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_plan(self, outcome: PlanOutcome = PlanOutcome.KNOWN) -> "Plan":
        """Convert a single step into an executable single-step Plan for PolicyEngine evaluation.

        Produces a clean single-operation Plan suitable for PolicyEngine.evaluate().
        Does NOT inject self into Plan.steps to avoid any self-referential structure.
        The adapter Plan is single-step, containing only intent/tool/parameters.
        """
        return Plan(
            intent=self.intent,
            tool=self.tool,
            parameters=dict(self.parameters),
            outcome=outcome,
        )


class Plan:
    """Represents a structured multi-step or single-step action produced by the Planner."""

    def __init__(
        self,
        intent: str | None = None,
        tool: str | None = None,
        parameters: dict[str, Any] | None = None,
        outcome: PlanOutcome = PlanOutcome.KNOWN,
        steps: list[PlanStep] | None = None,
        plan_id: str | None = None,
    ) -> None:
        self.outcome = outcome
        self.plan_id = plan_id or "plan-001"

        if steps is not None:
            self._steps = list(steps)
        elif intent is not None and tool is not None:
            self._steps = [
                PlanStep(
                    id="step-1",
                    intent=intent,
                    tool=tool,
                    parameters=dict(parameters or {}),
                )
            ]
        else:
            self._steps = []

    @property
    def steps(self) -> list[PlanStep]:
        return list(self._steps)

    @property
    def intent(self) -> str:
        if not self._steps:
            raise ValueError("ExecutionPlan contains no steps.")
        return self._steps[0].intent

    @intent.setter
    def intent(self, value: str) -> None:
        if not self._steps:
            self._steps.append(PlanStep(id="step-1", intent=value, tool="llm"))
        else:
            first = self._steps[0]
            self._steps[0] = PlanStep(
                id=first.id,
                intent=value,
                tool=first.tool,
                parameters=first.parameters,
                depends_on=first.depends_on,
                metadata=first.metadata,
            )

    @property
    def tool(self) -> str:
        if not self._steps:
            raise ValueError("ExecutionPlan contains no steps.")
        return self._steps[0].tool

    @tool.setter
    def tool(self, value: str) -> None:
        if not self._steps:
            self._steps.append(PlanStep(id="step-1", intent="chat", tool=value))
        else:
            first = self._steps[0]
            self._steps[0] = PlanStep(
                id=first.id,
                intent=first.intent,
                tool=value,
                parameters=first.parameters,
                depends_on=first.depends_on,
                metadata=first.metadata,
            )

    @property
    def parameters(self) -> dict[str, Any]:
        if not self._steps:
            raise ValueError("ExecutionPlan contains no steps.")
        return self._steps[0].parameters

    @parameters.setter
    def parameters(self, value: dict[str, Any]) -> None:
        if not self._steps:
            self._steps.append(PlanStep(id="step-1", intent="chat", tool="llm", parameters=dict(value)))
        else:
            first = self._steps[0]
            self._steps[0] = PlanStep(
                id=first.id,
                intent=first.intent,
                tool=first.tool,
                parameters=dict(value),
                depends_on=first.depends_on,
                metadata=first.metadata,
            )

    def validate(self, max_steps: int = MAX_WORKFLOW_STEPS, allow_external_deps: bool = False) -> None:
        """Validate workflow structure, step limits, IDs, and dependency DAG properties."""
        if not self._steps:
            raise ValueError("ExecutionPlan validation error: plan must contain at least 1 step.")
        if len(self._steps) > max_steps:
            raise ValueError(f"ExecutionPlan validation error: workflow contains {len(self._steps)} steps, exceeding limit of {max_steps}.")

        step_ids = set()
        for step in self._steps:
            if not step.id:
                raise ValueError("ExecutionPlan validation error: step must have a non-empty id.")
            if step.id in step_ids:
                raise ValueError(f"ExecutionPlan validation error: duplicate step id '{step.id}' detected.")
            step_ids.add(step.id)

        # Validate depends_on references and self-dependencies
        for step in self._steps:
            for dep_id in step.depends_on:
                if dep_id == step.id:
                    raise ValueError(f"ExecutionPlan validation error: step '{step.id}' cannot depend on itself.")
                if not allow_external_deps and dep_id not in step_ids:
                    raise ValueError(f"ExecutionPlan validation error: step '{step.id}' depends on unknown step '{dep_id}'.")

        # Validate no dependency cycles via Kahn's algorithm / Topological sort
        in_degree = {s.id: 0 for s in self._steps}
        adj = {s.id: [] for s in self._steps}

        for step in self._steps:
            for dep_id in step.depends_on:
                if dep_id in adj:
                    adj[dep_id].append(step.id)
                    in_degree[step.id] += 1

        queue = [s_id for s_id, deg in in_degree.items() if deg == 0]
        visited_count = 0

        while queue:
            node = queue.pop(0)
            visited_count += 1
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited_count < len(self._steps):
            raise ValueError("ExecutionPlan validation error: dependency cycle detected in workflow steps.")

    def __repr__(self) -> str:
        if len(self._steps) == 1:
            return f"Plan(intent='{self.intent}', tool='{self.tool}', parameters={self.parameters}, outcome={self.outcome})"
        return f"Plan(steps={self._steps}, outcome={self.outcome})"