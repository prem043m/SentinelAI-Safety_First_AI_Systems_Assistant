"""Workflow executor for SentinelAI multi-step tool execution.

Orchestrates sequential execution of plan steps while enforcing strict architectural invariants:
PLAN -> AUTHORIZE -> EXECUTE -> CAPTURE -> RESOLVE -> RESPOND
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from app.config.settings import MAX_WORKFLOW_STEPS
from app.models.plan import Plan, PlanOutcome, PlanStep
from app.models.policy_decision import PolicyDecision
from app.policy.engine import PolicyEngine
from app.tools.executor import ToolExecutor
from app.tools.result import ExecutionResult

if TYPE_CHECKING:
    from app.context.manager import ContextManager

logger = logging.getLogger("SentinelAI.WorkflowExecutor")


class WorkflowStepStatus(str, Enum):
    """Execution status of an individual workflow step."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


@dataclass(slots=True)
class WorkflowStepResult:
    """The outcome of executing a single workflow step."""

    step_id: str
    intent: str
    tool: str
    status: WorkflowStepStatus
    policy_decision: PolicyDecision | None = None
    tool_result: ExecutionResult | None = None
    artifact_id: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class WorkflowResult:
    """The aggregate outcome of an entire workflow execution."""

    plan_id: str
    status: str
    step_results: list[WorkflowStepResult] = field(default_factory=list)
    pending_step: PlanStep | None = None
    remaining_steps: list[PlanStep] = field(default_factory=list)
    message: str = ""


class WorkflowExecutor:
    """Sequentially orchestrates steps in an ExecutionPlan.

    Enforces that:
    1. WorkflowExecutor NEVER authorizes operations itself (delegates to PolicyEngine).
    2. WorkflowExecutor NEVER executes tools directly (delegates to ToolExecutor).
    3. Every step passes PolicyEngine.evaluate() independently.
    4. Dependent steps are SKIPPED if their dependencies fail or block.
    5. Confirmations pause execution and return WAITING_CONFIRMATION for AssistantController to persist.
    """

    def __init__(
        self,
        policy_engine: PolicyEngine,
        tool_executor: ToolExecutor,
        context_manager: ContextManager,
        cancel_checker: Any | None = None,
    ) -> None:
        self.policy_engine = policy_engine
        self.tool_executor = tool_executor
        self.context_manager = context_manager
        self.cancel_checker = cancel_checker

    def execute(self, plan: Plan) -> WorkflowResult:
        """Execute a plan sequentially from the beginning."""
        return self._execute_internal(plan, is_resume=False)

    def resume(self, plan: Plan) -> WorkflowResult:
        """Resume execution of a paused workflow after user confirmation.

        The first step (plan.steps[0]) is the exact operation that was confirmed.
        It is re-evaluated by PolicyEngine. If allowed, it is executed via ToolExecutor.
        Subsequent steps (plan.steps[1:]) continue through the normal authorization pipeline.
        """
        return self._execute_internal(plan, is_resume=True)

    def _execute_internal(self, plan: Plan, is_resume: bool = False) -> WorkflowResult:
        """Internal sequential workflow execution loop."""
        try:
            plan.validate(max_steps=MAX_WORKFLOW_STEPS, allow_external_deps=is_resume)
        except ValueError as exc:
            logger.error("Workflow validation failed: %s", exc)
            return WorkflowResult(
                plan_id=getattr(plan, "plan_id", "plan-001"),
                status="FAILED",
                message=f"Workflow validation error: {exc}",
            )

        steps = plan.steps
        step_results_map: dict[str, WorkflowStepResult] = {}
        step_results_list: list[WorkflowStepResult] = []

        pending_step: PlanStep | None = None
        remaining_steps: list[PlanStep] = []

        for i in range(len(steps)):
            # Cooperative Cancellation Check
            if self.cancel_checker and self.cancel_checker():
                logger.info("Workflow execution cancelled by user request.")
                for rem_step in steps[i:]:
                    step_res = WorkflowStepResult(
                        step_id=rem_step.id,
                        intent=rem_step.intent,
                        tool=rem_step.tool,
                        status=WorkflowStepStatus.CANCELLED,
                        reason="Cancelled by user",
                    )
                    step_results_map[rem_step.id] = step_res
                    step_results_list.append(step_res)
                return WorkflowResult(
                    plan_id=getattr(plan, "plan_id", "plan-001"),
                    status="CANCELLED",
                    step_results=step_results_list,
                    message="Workflow cancelled by user.",
                )

            step = steps[i]
            logger.info("Processing workflow step: id='%s', intent='%s', tool='%s'", step.id, step.intent, step.tool)

            # 1. Dependency Check
            failed_dep = None
            for dep_id in step.depends_on:
                if dep_id in step_results_map:
                    if step_results_map[dep_id].status != WorkflowStepStatus.SUCCESS:
                        failed_dep = dep_id
                        break
                elif not is_resume:
                    failed_dep = dep_id
                    break

            if failed_dep is not None:
                logger.warning(
                    "Workflow step skipped due to dependency failure: step_id='%s', failed_dep='%s'",
                    step.id,
                    failed_dep,
                )
                step_res = WorkflowStepResult(
                    step_id=step.id,
                    intent=step.intent,
                    tool=step.tool,
                    status=WorkflowStepStatus.SKIPPED,
                    reason=f"Dependency step '{failed_dep}' did not succeed.",
                )
                step_results_map[step.id] = step_res
                step_results_list.append(step_res)
                continue

            # Resolve bounded artifact reference if specified in parameters
            resolved_parameters = dict(step.parameters)
            artifact_ref = resolved_parameters.get("artifact_id")
            if artifact_ref in ("$previous", "$latest", "$last"):
                for prev_res in reversed(step_results_list):
                    if prev_res.artifact_id:
                        resolved_parameters["artifact_id"] = prev_res.artifact_id
                        break
            elif isinstance(artifact_ref, str) and artifact_ref.startswith("$dep:"):
                target_dep = artifact_ref.split(":", 1)[1]
                dep_res = step_results_map.get(target_dep)
                if dep_res and dep_res.artifact_id:
                    resolved_parameters["artifact_id"] = dep_res.artifact_id

            # 2. Policy Authorization / Re-evaluation
            step_plan = step.to_plan(outcome=plan.outcome)
            step_plan.parameters = resolved_parameters
            decision = self.policy_engine.evaluate(step_plan)

            if not decision.allowed:
                logger.warning("Workflow step blocked by policy: step_id='%s', intent='%s'", step.id, step.intent)
                step_res = WorkflowStepResult(
                    step_id=step.id,
                    intent=step.intent,
                    tool=step.tool,
                    status=WorkflowStepStatus.BLOCKED,
                    policy_decision=decision,
                    reason=decision.reason or "Blocked by PolicyEngine",
                )
                step_results_map[step.id] = step_res
                step_results_list.append(step_res)
                continue

            is_confirmed_step = (i == 0 and is_resume)
            if decision.confirmation_required and not is_confirmed_step:
                logger.info("Workflow step requires confirmation: step_id='%s', intent='%s'", step.id, step.intent)
                step_res = WorkflowStepResult(
                    step_id=step.id,
                    intent=step.intent,
                    tool=step.tool,
                    status=WorkflowStepStatus.WAITING_CONFIRMATION,
                    policy_decision=decision,
                )
                step_results_map[step.id] = step_res
                step_results_list.append(step_res)

                pending_step = step
                remaining_steps = steps[i:]
                return WorkflowResult(
                    plan_id=getattr(plan, "plan_id", "plan-001"),
                    status="WAITING_CONFIRMATION",
                    step_results=step_results_list,
                    pending_step=pending_step,
                    remaining_steps=remaining_steps,
                    message=f"Confirmation required for step '{step.id}' ({step.intent}).",
                )

            # 3. Tool Execution
            result = self.tool_executor.execute(step_plan)

            # 4. Result & Artifact Capture
            self.context_manager.add_tool_result(result, step_plan)
            artifact = self.context_manager.capture(result, step_plan)
            artifact_id = artifact.id if artifact else None

            if result.success:
                status = WorkflowStepStatus.SUCCESS
            else:
                status = WorkflowStepStatus.FAILED

            step_res = WorkflowStepResult(
                step_id=step.id,
                intent=step.intent,
                tool=step.tool,
                status=status,
                policy_decision=decision,
                tool_result=result,
                artifact_id=artifact_id,
                reason=result.message if not result.success else None,
            )
            step_results_map[step.id] = step_res
            step_results_list.append(step_res)

            if not result.success:
                logger.warning("Workflow step failed: step_id='%s', message='%s'", step.id, result.message)

        # Compute aggregate workflow status
        has_success = any(r.status == WorkflowStepStatus.SUCCESS for r in step_results_list)
        has_fail = any(r.status in (WorkflowStepStatus.FAILED, WorkflowStepStatus.BLOCKED) for r in step_results_list)

        if not has_fail and all(r.status == WorkflowStepStatus.SUCCESS for r in step_results_list):
            overall_status = "SUCCESS"
        elif has_success and has_fail:
            overall_status = "PARTIAL_SUCCESS"
        elif has_fail:
            overall_status = "FAILED"
        else:
            overall_status = "SUCCESS"

        last_msg = step_results_list[-1].tool_result.message if (step_results_list and step_results_list[-1].tool_result) else "Workflow completed."

        return WorkflowResult(
            plan_id=getattr(plan, "plan_id", "plan-001"),
            status=overall_status,
            step_results=step_results_list,
            message=last_msg,
        )
