"""Application controller — coordinates the SentinelAI pipeline with observability.

Every user request flows through this single, unified pipeline:

    ContextManager → Planner → PolicyEngine → ToolExecutor → Response

No intent receives special treatment.  Chat, filesystem, browser, and application
requests all follow the same path. In addition, latency metrics and correlation request
IDs are tracked across all execution layers.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.archon.authority import ArchonAuthority

from app.context.manager import ContextManager, PendingConfirmation
from app.core.history import ExecutionHistory, ExecutionRecord
from app.core.logger import RequestLogger
from app.core.request_context import generate_request_id, request_id_scope
from app.core.timing import clear_timings, get_timings, record_timing, timer_scope, get_metadata, record_metadata
from app.models.plan import Plan, PlanOutcome
from app.planner.planner import Planner
from app.policy.engine import PolicyEngine
from app.policy.version import POLICY_VERSION
from app.tools.executor import ToolExecutor
from app.tools.registry import create_default_registry
from app.workflows.workflow_executor import WorkflowExecutor

logger = RequestLogger("SentinelAI.AssistantController")


class AssistantController:
    """Coordinates the application's workflow.

    The controller is a pure pipeline coordinator.  It does not contain business
    logic, LLM calls, or tool-specific code. Every executable action flows through
    :class:`ToolExecutor`.

    Args:
        planner: Planning facade (defaults to :class:`Planner`
            backed by :class:`PlannerOrchestrator`).
        policy: Policy evaluation engine.
        executor: Tool dispatch engine.
        context_manager: Session-scoped conversation context.
        history: Session-scoped execution history registry.
    """

    def __init__(
        self,
        planner: Planner | None = None,
        policy: PolicyEngine | None = None,
        executor: ToolExecutor | None = None,
        context_manager: ContextManager | None = None,
        history: ExecutionHistory | None = None,
        authority: ArchonAuthority | None = None,
    ) -> None:
        self.context_manager = context_manager or ContextManager()
        self.planner = planner or Planner()
        self.policy = policy or PolicyEngine()
        self.executor = executor or ToolExecutor(
            create_default_registry(
                context_manager=self.context_manager,
                authority=authority,
            )
        )
        self.history = history or ExecutionHistory()
        self._cancellation_requested = False
        self.workflow_executor = WorkflowExecutor(
            policy_engine=self.policy,
            tool_executor=self.executor,
            context_manager=self.context_manager,
            cancel_checker=self.is_cancellation_requested,
        )
        if hasattr(self.executor, "_registry"):
            chat_tool = self.executor._registry.get("llm")
            if chat_tool and hasattr(chat_tool, "_cancel_checker"):
                chat_tool._cancel_checker = self.is_cancellation_requested

        # Initialize or resolve ArchonAuthority facade
        if authority is not None:
            self._authority = authority
        elif hasattr(self.executor, "_registry"):
            fs_tool = self.executor._registry.get("filesystem")
            self._authority = getattr(fs_tool, "authority", None)
            if self._authority is None:
                from app.archon.authority import ArchonAuthority

                self._authority = ArchonAuthority()
        else:
            from app.archon.authority import ArchonAuthority

            self._authority = ArchonAuthority()

        self._was_last_request_streamed = False

    @property
    def authority(self) -> ArchonAuthority:
        """The authoritative ArchonAuthority facade."""
        return self._authority


    def process_message(self, message: str) -> str:
        """Process a user message through the full pipeline.

        Pipeline stages:
        1. Start request timing and generate request correlation ID.
        2. Record user input in context.
        3. Create a plan via the planner.
        4. Evaluate the plan against security policies.
        5. Execute the plan via the appropriate tool.
        6. Record tool results and assistant response in context.
        7. Save execution record to history database and log timing metrics.

        Args:
            message: The raw text entered by the user.

        Returns:
            The response string to display to the user.
        """
        clear_timings()
        self.reset_cancellation()
        self._was_last_request_streamed = False
        request_id = generate_request_id()

        with request_id_scope(request_id):
            logger.info("Request received: '%s'", message[:100])
            start_time = time.perf_counter()

            plan = None
            decision = None
            result = None
            success = True
            response = ""

            outcome = "EXECUTED"
            confirmation_status = "N/A"
            risk_status = "N/A"
            is_confirmed_execution = False
            parent_request_id = None

            try:
                # 1. Check if confirmation is pending
                pending = self.context_manager.pending_confirmation
                unrelated_request = False

                if pending is not None:
                    normalized = message.strip().lower()
                    if normalized in ("yes", "y", "confirm", "confirmed", "continue", "proceed", "do it"):
                        plan = pending.plan
                        parent_request_id = pending.request_id
                        logger.info("Confirmation received. parent_request_id=%s", parent_request_id)
                        record_metadata("parent_request_id", parent_request_id)
                        record_metadata("confirmation_for", parent_request_id)

                        # Clear pending confirmation BEFORE execution to prevent replay
                        self.context_manager.pending_confirmation = None
                        is_confirmed_execution = True
                        confirmation_status = "ACCEPTED"

                        # Add message to context manager history
                        with timer_scope("context_entry"):
                            self.context_manager.add_user_message(message)

                        # Check if this is a workflow resumption
                        steps = getattr(plan, "steps", None)
                        is_workflow = bool(
                            steps and (len(steps) > 1 or getattr(steps[0], "metadata", {}).get("is_workflow"))
                            or getattr(plan, "plan_id", "").startswith("wf-")
                        )

                        if is_workflow:
                            logger.info("Resuming workflow via WorkflowExecutor. plan_id=%s", getattr(plan, "plan_id", ""))
                            with timer_scope("tool_execution"):
                                wf_result = self.workflow_executor.resume(plan)

                            response = self._handle_workflow_result(
                                wf_result=wf_result,
                                original_plan=plan,
                                request_id=request_id,
                            )
                            outcome = wf_result.status
                            success = (wf_result.status == "SUCCESS")
                            from app.tools.result import ExecutionResult

                            result = ExecutionResult(
                                success=success,
                                message=response,
                                data={
                                    "is_workflow": True,
                                    "workflow_result": wf_result,
                                    "status": wf_result.status,
                                    "step_results": getattr(wf_result, "step_results", []),
                                },
                            )

                            with timer_scope("context_entry"):
                                self.context_manager.add_tool_result(result, plan)
                                self.context_manager.add_assistant_message(response)

                            return response
                    elif normalized in ("no", "n", "cancel", "cancel it", "stop", "don't"):
                        # Clear pending confirmation
                        self.context_manager.pending_confirmation = None
                        confirmation_status = "DECLINED"
                        outcome = "CANCELLED"
                        success = False
                        response = "Operation cancelled."

                        # Add user and assistant messages
                        with timer_scope("context_entry"):
                            self.context_manager.add_user_message(message)
                            self.context_manager.add_assistant_message(response)
                        return response
                    else:
                        # Unrelated request: process the input normally but don't clear the pending confirmation
                        unrelated_request = True
                        logger.info("Processing unrelated request during pending confirmation.")

                # Normal pipeline flow
                if not is_confirmed_execution and outcome != "CANCELLED":
                    if self.is_cancellation_requested():
                        outcome = "CANCELLED"
                        response = "Operation cancelled."
                        with timer_scope("context_entry"):
                            self.context_manager.add_user_message(message)
                            self.context_manager.add_assistant_message(response)
                        return response

                    # 2. Add user message
                    with timer_scope("context_entry"):
                        self.context_manager.add_user_message(message)

                    # 3. Planning
                    with timer_scope("planning"):
                        plan = self.planner.create_plan(message)

                    if plan.outcome == PlanOutcome.UNSUPPORTED:
                        outcome = "UNSUPPORTED"
                        success = False
                        response = (
                            f"Unsupported operation.\n"
                            f"Reason: {plan.parameters.get('reason', 'This operation is not supported.')}"
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_assistant_message(response)
                        return response

                    # Check for multi-step workflow
                    steps = getattr(plan, "steps", None)
                    is_workflow = bool(steps and (len(steps) > 1 or getattr(steps[0], "metadata", {}).get("is_workflow")))
                    if is_workflow:
                        logger.info("Multi-step plan detected (%d steps). Routing to WorkflowExecutor.", len(steps))
                        outcome = "WORKFLOW"
                        for s in steps:
                            s.metadata["is_workflow"] = True

                        with timer_scope("tool_execution"):
                            wf_result = self.workflow_executor.execute(plan)

                        response = self._handle_workflow_result(
                            wf_result=wf_result,
                            original_plan=plan,
                            request_id=request_id,
                        )
                        outcome = wf_result.status
                        from app.tools.result import ExecutionResult

                        result = ExecutionResult(
                            success=(wf_result.status == "SUCCESS"),
                            message=response,
                            data={
                                "is_workflow": True,
                                "workflow_result": wf_result,
                                "status": wf_result.status,
                                "step_results": getattr(wf_result, "step_results", []),
                            },
                        )

                        if pending is not None and unrelated_request:
                            response += (
                                f"\n\nConfirmation still pending for:\n{pending.plan.intent}\n\n"
                                f"Reply \"yes\" to execute it or \"no\" to cancel."
                            )

                        with timer_scope("context_entry"):
                            self.context_manager.add_tool_result(result, plan)
                            self.context_manager.add_assistant_message(response)

                        return response

                    # 4. Policy Evaluation
                    with timer_scope("policy_evaluation"):
                        decision = self.policy.evaluate(plan)

                    if not decision.allowed:
                        outcome = "BLOCKED"
                        success = False
                        response = (
                            f"Blocked by Policy Engine.\n"
                            f"Reason: {decision.reason}"
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_assistant_message(response)
                        return response

                    if decision.confirmation_required:
                        # If another confirmation is already pending, refuse to overwrite it
                        if pending is not None:
                            response = (
                                "Cannot request confirmation. An operation is already pending confirmation.\n\n"
                                f"Confirmation still pending for:\n{pending.plan.intent}\n\n"
                                "Reply \"yes\" to execute it or \"no\" to cancel."
                            )
                            with timer_scope("context_entry"):
                                self.context_manager.add_assistant_message(response)
                            return response

                        outcome = "CONFIRMATION_REQUIRED"
                        confirmation_status = "REQUIRED"
                        risk_status = decision.risk.value

                        # Generate the confirmation message
                        response = (
                            f"Confirmation required.\n\n"
                            f"This will replace the current clipboard contents.\n\n"
                            f"Risk: {decision.risk.value}\n\n"
                            f"Continue? [yes/no]"
                        )

                        self.context_manager.pending_confirmation = PendingConfirmation(
                            plan=plan,
                            request_id=request_id,
                            risk_level=decision.risk.value,
                            message=response,
                            timestamp=time.time(),
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_assistant_message(response)
                        return response

                # Re-evaluate policy for confirmed execution
                if is_confirmed_execution:
                    with timer_scope("policy_evaluation"):
                        decision = self.policy.evaluate(plan)
                    if not decision.allowed:
                        outcome = "BLOCKED"
                        success = False
                        response = (
                            f"Blocked by Policy Engine.\n"
                            f"Reason: {decision.reason}"
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_assistant_message(response)
                        return response
                    risk_status = decision.risk.value

                if self.is_cancellation_requested():
                    outcome = "CANCELLED"
                    success = False
                    response = "Operation cancelled."
                    with timer_scope("context_entry"):
                        self.context_manager.add_assistant_message(response)
                    return response

                # 5. Tool Execution
                with timer_scope("tool_execution"):
                    result = self.executor.execute(plan)

                if plan and plan.tool == "llm" and self.is_streaming_active():
                    self._was_last_request_streamed = True

                if result is not None:
                    success = result.success
                    outcome = "SUCCESS" if result.success else "FAILED"
                    response = result.message if result.message is not None else ""
                else:
                    success = False
                    outcome = "FAILED"
                    response = "Tool execution produced no result."

                # 6. Capture Tool Results
                with timer_scope("context_entry"):
                    if result is not None:
                        self.context_manager.add_tool_result(result, plan)

                # For unrelated request, if confirmation is still pending, append reminder
                if pending is not None and unrelated_request:
                    response += (
                        f"\n\nConfirmation still pending for:\n{pending.plan.intent}\n\n"
                        f"Reply \"yes\" to execute it or \"no\" to cancel."
                    )

                with timer_scope("context_entry"):
                    self.context_manager.add_assistant_message(response)

                return response

            except Exception as exc:
                success = False
                logger.error("Error processing request: %s", exc, exc_info=True)
                response = f"An internal error occurred: {exc}"
                return response

            finally:
                # 7. Record total request latency
                total_latency_ms = (time.perf_counter() - start_time) * 1000.0
                record_timing("total", total_latency_ms)

                # Fetch and format timing and metrics summary
                timings = get_timings()
                meta = get_metadata()

                def format_ms(val):
                    return f"{val:.1f} ms" if val is not None and isinstance(val, (int, float)) else "N/A"

                def format_tokens_sec(val):
                    return f"{val:.1f}" if isinstance(val, (int, float)) else str(val)

                summary_lines = [
                    "",
                    "================ REQUEST SUMMARY ================",
                    f"Request ID       : {request_id}",
                ]
                if parent_request_id:
                    summary_lines.append(f"Parent Request ID: {parent_request_id}")

                pol_ver = getattr(decision, "policy_version", POLICY_VERSION)
                summary_lines.extend([
                    f"Policy Version   : {pol_ver}",
                    f"Outcome          : {outcome}",
                    f"Confirmation     : {confirmation_status}",
                ])
                if risk_status != "N/A":
                    summary_lines.append(f"Risk             : {risk_status}")

                summary_lines.extend([
                    f"Planner          : {format_ms(timings.get('planning'))}",
                    f"Policy           : {format_ms(timings.get('policy_evaluation'))}",
                    f"Executor         : {format_ms(timings.get('tool_execution'))}",
                    f"ContextResolver  : {format_ms(timings.get('ContextResolver'))}",
                    f"PromptBuilder    : {format_ms(timings.get('PromptBuilder'))}",
                    "",
                ])

                # Check if LLM tool was run
                is_llm = plan and plan.tool == "llm"
                if is_llm:
                    summary_lines.extend([
                        f"Model            : {meta.get('model_name', 'N/A')}",
                        f"Prompt Tokens    : {meta.get('input_tokens', 'N/A')}",
                        f"Output Tokens    : {meta.get('output_tokens', 'N/A')}",
                        f"Tokens/sec       : {format_tokens_sec(meta.get('tokens_per_second', 'N/A'))}",
                        f"Load Duration    : {format_ms(meta.get('load_duration_ms'))}",
                        f"LLM First Token  : {format_ms(timings.get('llm_first_token'))}",
                        f"LLM Generation   : {format_ms(meta.get('generation_duration_ms'))}",
                        f"LLM Total        : {format_ms(timings.get('LLMRequest') or timings.get('llm_request'))}",
                    ])
                else:
                    summary_lines.extend([
                        "Model            : N/A",
                        "LLM Total        : N/A",
                    ])

                summary_lines.extend([
                    "",
                    f"Prompt Size      : {meta.get('prompt_chars', 0):,} chars",
                    f"Response Length  : {meta.get('response_length', 0):,} chars",
                    "",
                    f"Artifacts Used   : {meta.get('artifacts_used', 'None')}",
                    f"History Messages : {meta.get('prompt_history', 'N/A')}",
                    "",
                    f"Total            : {format_ms(timings.get('total'))}",
                    "================================================="
                ])
                logger.info("\n".join(summary_lines))

                # Save execution record trace to history
                record = ExecutionRecord(
                    request_id=request_id,
                    raw_message=message,
                    plan=plan,
                    policy_decision=decision,
                    tool_result=result,
                    timings=timings,
                    success=success,
                    policy_version=pol_ver,
                    parent_request_id=parent_request_id,
                )
                self.history.add_record(record)

    def warm_up(self) -> dict[str, Any]:
        """Verify LLM connection status and warm/load the model.

        Returns:
            A dictionary containing status metadata.
        """
        if not hasattr(self.executor, "_registry"):
            return {}
        chat_tool = self.executor._registry.get("llm")
        if chat_tool and hasattr(chat_tool, "_llm") and hasattr(chat_tool._llm, "warm_up"):
            return chat_tool._llm.warm_up()
        return {}

    def set_streaming_callback(self, callback: Any | None) -> None:
        """Register a streaming callback on the ChatTool.

        When set, chat responses are displayed token-by-token via the callback
        instead of being returned as a single string.

        Args:
            callback: A callable accepting a single str token, or None to disable.
        """
        if not hasattr(self.executor, "_registry"):
            return
        chat_tool = self.executor._registry.get("llm")
        if chat_tool and hasattr(chat_tool, "_streaming_callback"):
            chat_tool._streaming_callback = callback

    def is_streaming_active(self) -> bool:
        """Return True if the ChatTool has a streaming callback registered."""
        if not hasattr(self.executor, "_registry"):
            return False
        chat_tool = self.executor._registry.get("llm")
        if chat_tool and hasattr(chat_tool, "_streaming_callback"):
            return chat_tool._streaming_callback is not None
        return False

    def was_last_request_streamed(self) -> bool:
        """Return True if the last processed request actually streamed tokens."""
        return self._was_last_request_streamed

    def request_cancellation(self) -> None:
        """Signal cooperative cancellation for active streaming or workflow execution."""
        self._cancellation_requested = True
        logger.info("Cancellation requested via controller.")
        if hasattr(self.executor, "_registry"):
            chat_tool = self.executor._registry.get("llm")
            if chat_tool and hasattr(chat_tool, "abort"):
                chat_tool.abort()

    def reset_cancellation(self) -> None:
        """Reset cancellation request state."""
        self._cancellation_requested = False

    def is_cancellation_requested(self) -> bool:
        """Return True if cancellation has been requested."""
        return getattr(self, "_cancellation_requested", False)

    def _handle_workflow_result(
        self,
        wf_result: Any,
        original_plan: Plan,
        request_id: str,
    ) -> str:
        """Process a WorkflowResult and persist confirmation state if needed.

        AssistantController owns confirmation state. When WorkflowExecutor reports
        WAITING_CONFIRMATION, this method creates and stores a PendingConfirmation
        holding a resumption Plan where steps[0] is the exact pending step.
        """
        if wf_result.status == "WAITING_CONFIRMATION":
            pending_step = wf_result.pending_step
            remaining_steps = wf_result.remaining_steps

            if pending_step is None or not remaining_steps:
                logger.error("WorkflowExecutor returned WAITING_CONFIRMATION but steps are missing.")
                return "Workflow error: confirmation state is inconsistent."

            step_decision = wf_result.step_results[-1].policy_decision if wf_result.step_results else None
            risk = step_decision.risk.value if step_decision and hasattr(step_decision, "risk") else "MEDIUM"

            for s in remaining_steps:
                s.metadata["is_workflow"] = True

            resumption_plan = Plan(steps=remaining_steps, plan_id=original_plan.plan_id)
            resumption_plan.outcome = original_plan.outcome

            response = (
                f"Confirmation required.\n\n"
                f"Workflow step: {pending_step.intent}\n\n"
                f"Risk: {risk}\n\n"
                f"Continue? [yes/no]"
            )

            self.context_manager.pending_confirmation = PendingConfirmation(
                plan=resumption_plan,
                request_id=request_id,
                risk_level=risk,
                message=response,
                timestamp=time.time(),
            )
            logger.info("Workflow paused for confirmation. step='%s', remaining=%d", pending_step.id, len(remaining_steps))
            return response

        # Format summary of step results
        step_summaries = []
        for sr in wf_result.step_results:
            if sr.tool_result and sr.tool_result.message:
                step_summaries.append(sr.tool_result.message)
            elif sr.reason:
                step_summaries.append(f"Step '{sr.step_id}' ({sr.status.value}): {sr.reason}")

        if step_summaries:
            return "\n\n".join(step_summaries)
        return wf_result.message or "Workflow completed."

