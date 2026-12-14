"""Application controller — coordinates the SentinelAI pipeline with observability.

Every user request flows through this single, unified pipeline:

    ContextManager → Planner → PolicyEngine → ToolExecutor → Response

No intent receives special treatment.  Chat, filesystem, browser, and application
requests all follow the same path. In addition, latency metrics and correlation request
IDs are tracked across all execution layers.
"""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.archon.authority import ArchonAuthority

from app.audit.store import AuditStore
from app.context.manager import ContextManager, PendingConfirmation
from app.core.history import ExecutionHistory, ExecutionOutcome, ExecutionRecord, normalize_outcome
from app.core.lifecycle import (
    ExecutionLifecycleRecord,
    FailureCategory,
    LifecycleState,
    classify_failure,
)
from app.core.recovery import ExecutionCheckpointStore, RecoveryEngine
from app.core.logger import RequestLogger
from app.core.request_context import generate_request_id, request_id_scope
from app.core.timing import clear_timings, get_timings, record_timing, timer_scope, get_metadata, record_metadata
from app.models.plan import Plan, PlanOutcome
from app.planner.planner import Planner
from app.policy.confirmation import compute_plan_hash, format_confirmation_message
from app.policy.engine import PolicyEngine
from app.policy.version import POLICY_VERSION
from app.interaction.router import InteractionMode, InteractionRouter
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

    # Seconds a confirmation prompt stays valid.
    CONFIRMATION_TTL_SECONDS = 300

    def __init__(
        self,
        planner: Planner | None = None,
        policy: PolicyEngine | None = None,
        executor: ToolExecutor | None = None,
        context_manager: ContextManager | None = None,
        history: ExecutionHistory | None = None,
        authority: ArchonAuthority | None = None,
        audit: AuditStore | None = None,
        checkpoint_store: ExecutionCheckpointStore | None = None,
    ) -> None:
        self.context_manager = context_manager or ContextManager()
        self.planner = planner or Planner()
        self.policy = policy or PolicyEngine()
        self.interaction_router = InteractionRouter(
            registry=getattr(self.policy, "_registry", None),
            planner=self.planner,
        )
        self.last_interaction_mode = InteractionMode.CHAT
        self.executor = executor or ToolExecutor(
            create_default_registry(
                context_manager=self.context_manager,
                authority=authority,
            )
        )
        self.history = history or ExecutionHistory()
        self.audit = audit if audit is not None else AuditStore()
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
        self._workflow_outcome_override: str | None = None
        self._confirmation_lock = threading.Lock()
        self._pending_quiz: bool = False
        self._last_quiz_session: Any = None
        self.recovery_engine = RecoveryEngine(checkpoint_store)
        self._lifecycle_records: dict[str, ExecutionLifecycleRecord] = {}
        self._last_lifecycle_record: ExecutionLifecycleRecord | None = None

    @property
    def last_quiz_session(self) -> Any:
        """The QuizSession created during the most recent request, if any."""
        return self._last_quiz_session

    @property
    def last_lifecycle_record(self) -> ExecutionLifecycleRecord | None:
        """The ExecutionLifecycleRecord finalized for the most recent request."""
        return self._last_lifecycle_record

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
        # 1. Delegate explicit confirmation replies ("yes" / "no") through the
        # nonce- and hash-bound confirmation resolver so CLI and GUI share one gate.
        pending = self.context_manager.pending_confirmation
        if pending is not None:
            normalized = message.strip().lower()
            if normalized in ("yes", "y", "confirm", "confirmed", "continue", "proceed", "do it"):
                return self.resolve_confirmation(pending.nonce, True, _user_message=message)
            if normalized in ("no", "n", "cancel", "cancel it", "stop", "don't"):
                return self.resolve_confirmation(pending.nonce, False, _user_message=message)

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
            parent_request_id = None

            try:
                pending = self.context_manager.pending_confirmation
                unrelated_request = False

                if pending is not None:
                    # Expired confirmations are cleared on unrelated input so they never linger.
                    if (time.time() - pending.timestamp) > self.CONFIRMATION_TTL_SECONDS:
                        expired_intent = pending.plan.intent
                        with self._confirmation_lock:
                            if self.context_manager.pending_confirmation is pending:
                                self.context_manager.pending_confirmation = None
                        pending = None
                        logger.info("Pending confirmation for '%s' expired.", expired_intent)
                    else:
                        unrelated_request = True
                        logger.info("Processing unrelated request during pending confirmation.")

                # Normal pipeline flow
                if True:
                    if self.is_cancellation_requested():
                        outcome = "CANCELLED"
                        success = False
                        response = "Operation cancelled."
                        with timer_scope("context_entry"):
                            self.context_manager.add_user_message(message)
                            self.context_manager.add_notice(response)
                        return response

                    # 2. Add user message
                    with timer_scope("context_entry"):
                        self.context_manager.add_user_message(message)

                    # 3. Interaction Routing & Planning
                    with timer_scope("planning"):
                        self._last_quiz_session = None
                        if self._pending_quiz and not message.lstrip().startswith("/"):
                            self._pending_quiz = False
                            response, success, outcome = self._execute_quiz_target(message.strip())
                            with timer_scope("context_entry"):
                                self.context_manager.add_notice(response)
                            return response

                        if message.lstrip().startswith("/"):
                            routed = self.interaction_router.route(message)
                            self.last_interaction_mode = routed.mode
                            if routed.error is not None:
                                outcome = "UNSUPPORTED"
                                success = False
                                response = routed.error.message
                                with timer_scope("context_entry"):
                                    self.context_manager.add_notice(response)
                                return response
                            if routed.mode is InteractionMode.SESSION:
                                if routed.session_action == "quiz":
                                    if routed.parsed and routed.parsed.args:
                                        response, success, outcome = self._execute_quiz_target(routed.parsed.args[0])
                                    else:
                                        self._pending_quiz = True
                                        outcome = "ANSWERED"
                                        success = True
                                        response = (
                                            "What would you like to be quizzed on? "
                                            "You can give me a topic, such as Python, or a document, such as README.md."
                                        )
                                else:
                                    outcome = "ANSWERED"
                                    success = True
                                    response = self._handle_session_command(routed.session_action or "help")
                                with timer_scope("context_entry"):
                                    self.context_manager.add_notice(response)
                                return response
                            if routed.parsed and routed.parsed.name == "quiz" and routed.parsed.args:
                                response, success, outcome = self._execute_quiz_target(routed.parsed.args[0])
                                with timer_scope("context_entry"):
                                    self.context_manager.add_notice(response)
                                return response
                            assert routed.plan is not None
                            plan = routed.plan
                        else:
                            from app.quiz import extract_natural_language_quiz_request

                            is_quiz, quiz_target = extract_natural_language_quiz_request(message)
                            if is_quiz:
                                self.last_interaction_mode = InteractionMode.RULE
                                if quiz_target is None:
                                    self._pending_quiz = True
                                    outcome = "ANSWERED"
                                    success = True
                                    response = (
                                        "What would you like to be quizzed on? "
                                        "You can give me a topic, such as Python, or a document, such as README.md."
                                    )
                                else:
                                    response, success, outcome = self._execute_quiz_target(quiz_target)
                                with timer_scope("context_entry"):
                                    self.context_manager.add_notice(response)
                                return response

                            plan = self.planner.create_plan(message)
                            self.last_interaction_mode = (
                                InteractionMode.CHAT
                                if getattr(plan, "intent", None) == "chat"
                                and len(getattr(plan, "steps", ()) or ()) <= 1
                                else InteractionMode.RULE
                            )

                    if plan.outcome == PlanOutcome.UNSUPPORTED:
                        outcome = "UNSUPPORTED"
                        success = False
                        response = (
                            f"Unsupported operation.\n"
                            f"Reason: {plan.parameters.get('reason', 'This operation is not supported.')}"
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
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
                        outcome = self._workflow_outcome_override or wf_result.status
                        success = (outcome == "SUCCESS")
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

                        if pending is not None and unrelated_request:
                            response += (
                                f"\n\nConfirmation still pending for:\n{pending.plan.intent}\n\n"
                                f"Reply \"yes\" to execute it or \"no\" to cancel."
                            )

                        with timer_scope("context_entry"):
                            if outcome == "SUCCESS":
                                self.context_manager.add_assistant_message(response)
                            else:
                                self.context_manager.add_notice(response)

                        return response

                    # 4. Policy Evaluation
                    with timer_scope("policy_evaluation"):
                        decision = self.policy.evaluate(plan)

                    if not decision.allowed:
                        outcome = "UNSUPPORTED" if getattr(decision, "unsupported", False) is True else "BLOCKED"
                        success = False
                        response = (
                            ("Unsupported operation.\n" if outcome == "UNSUPPORTED" else "Blocked by Policy Engine.\n")
                            + f"Reason: {decision.reason}"
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    if decision.confirmation_required:
                        # If another confirmation is already pending, refuse to overwrite it
                        if pending is not None:
                            outcome = "DENIED"
                            success = False
                            response = (
                                "Cannot request confirmation. An operation is already pending confirmation.\n\n"
                                f"Confirmation still pending for:\n{pending.plan.intent}\n\n"
                                "Reply \"yes\" to execute it or \"no\" to cancel."
                            )
                            with timer_scope("context_entry"):
                                self.context_manager.add_notice(response)
                            return response

                        outcome = "CONFIRMATION_REQUIRED"
                        confirmation_status = "REQUIRED"
                        risk_status = decision.risk.value

                        # Generate the confirmation message
                        response = format_confirmation_message(plan, decision.risk.value)

                        self.context_manager.pending_confirmation = PendingConfirmation(
                            plan=plan,
                            request_id=request_id,
                            risk_level=decision.risk.value,
                            message=response,
                            timestamp=time.time(),
                            plan_hash=compute_plan_hash(plan),
                            nonce=secrets.token_hex(16),
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                if self.is_cancellation_requested():
                    outcome = "CANCELLED"
                    success = False
                    response = "Operation cancelled."
                    with timer_scope("context_entry"):
                        self.context_manager.add_notice(response)
                    return response

                # 5. Tool Execution
                with timer_scope("tool_execution"):
                    result = self.executor.execute(plan)

                if plan and plan.tool == "llm" and self.is_streaming_active():
                    self._was_last_request_streamed = True

                if result is not None:
                    result_data = getattr(result, "data", None) or {}
                    if isinstance(result_data, dict) and result_data.get("cancelled"):
                        success = False
                        outcome = "CANCELLED"
                    else:
                        success = result.success
                        outcome = "SUCCESS" if result.success else "FAILED"
                    response = result.message if result.message is not None else ""
                else:
                    success = False
                    outcome = "FAILED"
                    response = "Tool execution produced no result."

                # 6. Capture Tool Results
                with timer_scope("context_entry"):
                    # Workflow steps were already recorded individually by the WorkflowExecutor;
                    # the synthesized summary result must not create a second, bogus artifact.
                    is_workflow_summary = bool((getattr(result, "data", None) or {}).get("is_workflow"))
                    if result is not None and not is_workflow_summary and outcome != "CANCELLED":
                        self.context_manager.add_tool_result(result, plan)

                # History keeps the real reply; the pending-confirmation reminder is a
                # notice shown to the user only and never enters the model's context.
                stored_response = response
                if pending is not None and unrelated_request:
                    response += (
                        f"\n\nConfirmation still pending for:\n{pending.plan.intent}\n\n"
                        f"Reply \"yes\" to execute it or \"no\" to cancel."
                    )

                with timer_scope("context_entry"):
                    if outcome == "CANCELLED":
                        self.context_manager.add_notice(stored_response)
                    else:
                        self.context_manager.add_assistant_message(stored_response)

                return response

            except Exception as exc:
                success = False
                outcome = "ERROR"
                logger.error("Error processing request [%s]: %s", request_id, exc, exc_info=True)
                from app.utils.error_sanitizer import format_user_error

                response = format_user_error(exc, request_id=request_id)
                return response

            finally:
                self._finalize_request(
                    request_id=request_id,
                    raw_message=message,
                    start_time=start_time,
                    plan=plan,
                    decision=decision,
                    result=result,
                    success=success,
                    outcome=outcome,
                    confirmation_status=confirmation_status,
                    risk_status=risk_status,
                    parent_request_id=parent_request_id,
                )

    def resolve_confirmation(
        self,
        nonce: str,
        approve: bool,
        *,
        _user_message: str | None = None,
    ) -> str:
        """Resolve a pending confirmation using its single-use nonce and plan hash."""
        clear_timings()
        self.reset_cancellation()
        self._was_last_request_streamed = False
        request_id = generate_request_id()
        raw_message = _user_message if _user_message is not None else (
            "confirmation:approve" if approve else "confirmation:cancel"
        )

        with request_id_scope(request_id):
            start_time = time.perf_counter()
            plan = None
            decision = None
            result = None
            success = False
            response = ""
            outcome = "DENIED"
            confirmation_status = "N/A"
            risk_status = "N/A"
            parent_request_id = None

            try:
                with self._confirmation_lock:
                    pending = self.context_manager.pending_confirmation
                    if pending is None:
                        outcome = "DENIED"
                        success = False
                        response = "No operation is pending confirmation (it may have already been used or cancelled)."
                        if _user_message is not None:
                            with timer_scope("context_entry"):
                                self.context_manager.add_user_message(_user_message)
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    if not hmac.compare_digest(str(nonce or ""), str(pending.nonce or "")):
                        outcome = "DENIED"
                        success = False
                        response = "Blocked: confirmation nonce does not match the active pending operation."
                        logger.warning("Confirmation rejected: nonce mismatch for request_id=%s", pending.request_id)
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    if (time.time() - pending.timestamp) > self.CONFIRMATION_TTL_SECONDS:
                        expired_intent = pending.plan.intent
                        self.context_manager.pending_confirmation = None
                        outcome = "CANCELLED"
                        success = False
                        confirmation_status = "EXPIRED"
                        response = (
                            f"The confirmation for '{expired_intent}' expired after "
                            f"{self.CONFIRMATION_TTL_SECONDS // 60} minutes and was cancelled. "
                            "Please repeat the request if you still want it."
                        )
                        if _user_message is not None:
                            with timer_scope("context_entry"):
                                self.context_manager.add_user_message(_user_message)
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    if not approve:
                        self.context_manager.pending_confirmation = None
                        parent_request_id = pending.request_id
                        confirmation_status = "DECLINED"
                        outcome = "CANCELLED"
                        success = False
                        response = "Operation cancelled."
                        if _user_message is not None:
                            with timer_scope("context_entry"):
                                self.context_manager.add_user_message(_user_message)
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    expected_hash = compute_plan_hash(pending.plan)
                    if not hmac.compare_digest(expected_hash, str(pending.plan_hash or "")):
                        self.context_manager.pending_confirmation = None
                        parent_request_id = pending.request_id
                        confirmation_status = "HASH_MISMATCH"
                        outcome = "BLOCKED"
                        success = False
                        response = (
                            "Blocked by Policy Engine.\n"
                            "Reason: Pending confirmation plan hash mismatch."
                        )
                        logger.error(
                            "Confirmation rejected: plan hash mismatch for parent_request_id=%s",
                            parent_request_id,
                        )
                        with timer_scope("context_entry"):
                            self.context_manager.add_notice(response)
                        return response

                    # Single-use claim: clear BEFORE releasing lock and BEFORE execution.
                    self.context_manager.pending_confirmation = None
                    plan = pending.plan
                    parent_request_id = pending.request_id

                logger.info("Confirmation received. parent_request_id=%s", parent_request_id)
                record_metadata("parent_request_id", parent_request_id)
                record_metadata("confirmation_for", parent_request_id)
                confirmation_status = "ACCEPTED"

                if _user_message is not None:
                    with timer_scope("context_entry"):
                        self.context_manager.add_user_message(_user_message)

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
                    outcome = self._workflow_outcome_override or wf_result.status
                    success = (outcome == "SUCCESS")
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
                        if outcome == "SUCCESS":
                            self.context_manager.add_assistant_message(response)
                        else:
                            self.context_manager.add_notice(response)
                    return response

                # Re-evaluate policy for confirmed single-step execution
                with timer_scope("policy_evaluation"):
                    decision = self.policy.evaluate(plan)
                if not decision.allowed:
                    outcome = "UNSUPPORTED" if getattr(decision, "unsupported", False) is True else "BLOCKED"
                    success = False
                    response = (
                        ("Unsupported operation.\n" if outcome == "UNSUPPORTED" else "Blocked by Policy Engine.\n")
                        + f"Reason: {decision.reason}"
                    )
                    with timer_scope("context_entry"):
                        self.context_manager.add_notice(response)
                    return response
                risk_status = decision.risk.value

                if self.is_cancellation_requested():
                    outcome = "CANCELLED"
                    success = False
                    response = "Operation cancelled."
                    with timer_scope("context_entry"):
                        self.context_manager.add_notice(response)
                    return response

                with timer_scope("tool_execution"):
                    result = self.executor.execute(plan)

                if plan and plan.tool == "llm" and self.is_streaming_active():
                    self._was_last_request_streamed = True

                if result is not None:
                    result_data = getattr(result, "data", None) or {}
                    if isinstance(result_data, dict) and result_data.get("cancelled"):
                        success = False
                        outcome = "CANCELLED"
                    else:
                        success = result.success
                        outcome = "SUCCESS" if result.success else "FAILED"
                    response = result.message if result.message is not None else ""
                else:
                    success = False
                    outcome = "FAILED"
                    response = "Tool execution produced no result."

                with timer_scope("context_entry"):
                    is_workflow_summary = bool((getattr(result, "data", None) or {}).get("is_workflow"))
                    if result is not None and not is_workflow_summary and outcome != "CANCELLED":
                        self.context_manager.add_tool_result(result, plan)
                    if outcome == "CANCELLED":
                        self.context_manager.add_notice(response)
                    else:
                        self.context_manager.add_assistant_message(response)
                return response

            except Exception as exc:
                success = False
                outcome = "ERROR"
                logger.error("Error resolving confirmation [%s]: %s", request_id, exc, exc_info=True)
                from app.utils.error_sanitizer import format_user_error

                response = format_user_error(exc, request_id=request_id)
                return response

            finally:
                self._finalize_request(
                    request_id=request_id,
                    raw_message=raw_message,
                    start_time=start_time,
                    plan=plan,
                    decision=decision,
                    result=result,
                    success=success,
                    outcome=outcome,
                    confirmation_status=confirmation_status,
                    risk_status=risk_status,
                    parent_request_id=parent_request_id,
                )

    def _finalize_request(
        self,
        *,
        request_id: str,
        raw_message: str,
        start_time: float,
        plan: Any,
        decision: Any,
        result: Any,
        success: bool,
        outcome: str,
        confirmation_status: str,
        risk_status: str,
        parent_request_id: str | None,
    ) -> None:
        """Record total latency, structured summary log, and ExecutionHistory trace."""
        total_latency_ms = (time.perf_counter() - start_time) * 1000.0
        record_timing("total", total_latency_ms)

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
            "=================================================",
        ])
        logger.info("\n".join(summary_lines))

        record = ExecutionRecord(
            request_id=request_id,
            raw_message=raw_message,
            plan=plan,
            policy_decision=decision,
            tool_result=result,
            timings=timings,
            success=success,
            policy_version=pol_ver,
            parent_request_id=parent_request_id,
            outcome=normalize_outcome(outcome, plan, success).value,
        )
        self.history.add_record(record)
        if self.audit is not None:
            self.audit.append(record)
        self._record_lifecycle_snapshot(record, result=result, confirmation_status=confirmation_status, risk_status=risk_status)

    def _record_lifecycle_snapshot(
        self,
        record: ExecutionRecord,
        *,
        result: Any,
        confirmation_status: str,
        risk_status: str,
    ) -> None:
        lc = ExecutionLifecycleRecord.create_default(record.request_id, record.raw_message)
        if record.plan is not None:
            lc.intent = str(getattr(record.plan, "intent", "") or "")
            lc.tool = str(getattr(record.plan, "tool", "") or "")
        lc.risk_level = risk_status if risk_status and risk_status != "N/A" else "LOW"

        eff = record.effective_outcome
        lc.set_step_state("planning", "completed", result_summary=f"Intent: {lc.intent or 'chat'}")
        lc.set_step_state("validation", "completed" if eff != ExecutionOutcome.UNSUPPORTED else "failed")

        if record.policy_decision is not None:
            allowed = bool(getattr(record.policy_decision, "allowed", False))
            lc.set_step_state(
                "authorization",
                "completed" if allowed else "failed",
                result_summary=str(getattr(record.policy_decision, "reason", "") or ""),
            )
        else:
            lc.set_step_state("authorization", "skipped")

        if eff == ExecutionOutcome.AWAITING_CONFIRMATION:
            lc.set_step_state("approval", "active", result_summary="Awaiting user decision")
            lc.state = LifecycleState.AWAITING_APPROVAL
            pending = self.context_manager.pending_confirmation
            if pending is not None:
                lc.approval_nonce = pending.nonce
                lc.approval_expires_at = pending.timestamp + self.CONFIRMATION_TTL_SECONDS
                lc.plan_hash = pending.plan_hash
        elif confirmation_status in ("ACCEPTED", "REJECTED", "EXPIRED"):
            lc.set_step_state(
                "approval",
                "completed" if confirmation_status == "ACCEPTED" else "failed",
                result_summary=f"Approval {confirmation_status.lower()}",
            )
        else:
            lc.set_step_state("approval", "skipped")

        res_msg = str(getattr(result, "message", "") or "")
        if eff in (ExecutionOutcome.SUCCEEDED, ExecutionOutcome.ANSWERED, ExecutionOutcome.PARTIALLY_SUCCEEDED):
            lc.set_step_state("execution", "completed", result_summary=res_msg)
            lc.set_step_state("observation", "completed")
            lc.set_step_state("completion", "completed")
            lc.state = LifecycleState.SUCCEEDED
            lc.result_summary = res_msg[:300]
        elif eff == ExecutionOutcome.CANCELLED:
            lc.set_step_state("execution", "failed", error_message="Cancelled")
            lc.set_step_state("completion", "failed", error_message="Cancelled")
            lc.state = LifecycleState.CANCELLED
            if confirmation_status == "EXPIRED":
                lc.failure_category = FailureCategory.APPROVAL_EXPIRED
                lc.failure_explanation = "Approval expired before execution."
        elif eff == ExecutionOutcome.DENIED:
            lc.set_step_state("completion", "failed", error_message=res_msg or "Denied")
            lc.state = LifecycleState.REJECTED
            lc.failure_category = (
                FailureCategory.APPROVAL_REJECTED
                if confirmation_status == "REJECTED"
                else classify_failure(res_msg, outcome=eff.value)
            )
            lc.failure_explanation = res_msg or "Operation was denied."
        elif eff != ExecutionOutcome.AWAITING_CONFIRMATION:
            lc.set_step_state("execution", "failed", error_message=res_msg)
            lc.set_step_state("completion", "failed", error_message=res_msg)
            lc.state = LifecycleState.FAILED
            lc.failure_category = classify_failure(res_msg, outcome=eff.value)
            lc.failure_explanation = res_msg or "Execution failed."

        self._lifecycle_records[lc.execution_id] = lc
        self._last_lifecycle_record = lc
        self.recovery_engine.store.save(lc)

    def get_lifecycle_record(self, execution_id: str) -> ExecutionLifecycleRecord | None:
        return self._lifecycle_records.get(execution_id) or self.recovery_engine.store.get(execution_id)

    def get_incomplete_executions(self) -> list[ExecutionLifecycleRecord]:
        return self.recovery_engine.store.mark_interrupted_on_startup()

    def retry_execution(self, execution_id: str) -> str:
        """Safely retry an eligible idempotent execution after revalidating policy."""
        rec = self.get_lifecycle_record(execution_id)
        if rec is None:
            return f"Execution '{execution_id}' was not found."
        assessment = self.recovery_engine.begin_recovery(rec)
        if not assessment.eligible:
            return f"Recovery blocked: {assessment.reason}"
        return self.process_message(rec.user_request)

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

    @contextmanager
    def streaming(self, callback: Any):
        """Register a streaming callback for exactly one request.

        The callback is restored to its previous value on EVERY exit path
        (success, exception before or during streaming, cancellation), so a
        finished request can never leave a stale callback on the ChatTool.
        """
        chat_tool = None
        if hasattr(self.executor, "_registry"):
            chat_tool = self.executor._registry.get("llm")
        previous = getattr(chat_tool, "_streaming_callback", None)
        self.set_streaming_callback(callback)
        try:
            yield
        finally:
            self.set_streaming_callback(previous)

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

    def _handle_session_command(self, action: str) -> str:
        """Format deterministic responses for built-in slash session commands."""
        if action == "help":
            return (
                "Available commands:\n"
                "- /ls [path] — List files in an approved folder\n"
                "- /read <path> — Read a UTF-8 file\n"
                "- /find <pattern> [path] — Search files in an approved folder\n"
                "- /info <path> — Show file metadata\n"
                "- /app <name> — Launch an approved application\n"
                "- /summarize <path> — Read and summarize a file\n"
                "- /quiz [topic|path] — Start an interactive quiz on a topic or document\n"
                "- /clip | /copy <text> — Read or write clipboard\n"
                "- /sysinfo | /pyver | /gitver — System diagnostics\n"
                "- /recent | /reset | /workspace remove — Session & workspace controls"
            )
        if action == "reset":
            self.context_manager.clear()
            return "Session context reset."
        if action == "recent":
            return "Use the sidebar Recent Chats list to switch or restore sessions."
        if action == "workspace":
            return "Workspace cleared from active selection (approved folders unchanged)."
        return "Done."

    def _get_llm_client(self) -> Any:
        if hasattr(self.executor, "_registry"):
            chat_tool = self.executor._registry.get("llm")
            return getattr(chat_tool, "_llm", None) or getattr(chat_tool, "llm_client", None)
        return None

    def _execute_quiz_target(self, target: str) -> tuple[str, bool, str]:
        """Execute a topic or document-grounded quiz through existing security gates."""
        from app.quiz import (
            QuizGenerationError,
            generate_document_quiz,
            generate_topic_quiz,
            is_document_target,
        )

        clean_target = (target or "").strip().strip("'\"")
        if not clean_target:
            self._pending_quiz = True
            return (
                "What would you like to be quizzed on? "
                "You can give me a topic, such as Python, or a document, such as README.md.",
                True,
                "ANSWERED",
            )

        llm_client = self._get_llm_client()

        if is_document_target(clean_target):
            read_plan = Plan(intent="read_file", tool="filesystem", parameters={"path": clean_target})
            decision = self.policy.evaluate(read_plan)
            if not decision.allowed:
                return (decision.reason or f"Access denied for '{clean_target}'.", False, "DENIED")

            read_result = self.executor.execute(read_plan)
            if not read_result or not read_result.success:
                err_msg = read_result.message if read_result else f"Could not read '{clean_target}'."
                return (err_msg, False, "FAILED")

            content = (getattr(read_result, "data", None) or {}).get("content", "")
            try:
                session = generate_document_quiz(clean_target, content, llm_client=llm_client)
            except QuizGenerationError as exc:
                return (str(exc), False, "FAILED")

            self._last_quiz_session = session
            note = f"\n\n{session.coverage_note}" if session.coverage_note else ""
            return (
                f"Started **{session.title}** ({session.total_questions} questions grounded in `{clean_target}`).{note}",
                True,
                "SUCCESS",
            )

        # Topic quiz — never touches FilesystemTool
        try:
            session = generate_topic_quiz(clean_target, llm_client=llm_client)
        except QuizGenerationError as exc:
            return (str(exc), False, "FAILED")

        self._last_quiz_session = session
        return (
            f"Started **{session.title}** ({session.total_questions} questions on {clean_target}).",
            True,
            "SUCCESS",
        )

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
        # Set when the controller must record a different outcome than the workflow's own status
        # (e.g. the confirmation request itself was refused). Read by the caller.
        self._workflow_outcome_override = None

        if wf_result.status == "WAITING_CONFIRMATION":
            pending_step = wf_result.pending_step
            remaining_steps = wf_result.remaining_steps

            if pending_step is None or not remaining_steps:
                logger.error("WorkflowExecutor returned WAITING_CONFIRMATION but steps are missing.")
                self._workflow_outcome_override = "ERROR"
                return "Workflow error: confirmation state is inconsistent."

            step_decision = wf_result.step_results[-1].policy_decision if wf_result.step_results else None
            risk = step_decision.risk.value if step_decision and hasattr(step_decision, "risk") else "MEDIUM"

            existing = self.context_manager.pending_confirmation
            if existing is not None:
                # Never silently displace a confirmation the user has not answered yet.
                logger.warning("Workflow confirmation refused: another confirmation is pending.")
                self._workflow_outcome_override = "DENIED"
                return (
                    "Another confirmation is still pending for:\n"
                    f"{existing.plan.intent}\n\n"
                    'Reply "yes" to execute it or "no" to cancel before starting another confirmed operation.'
                )

            for s in remaining_steps:
                s.metadata["is_workflow"] = True

            resumption_plan = Plan(steps=remaining_steps, plan_id=original_plan.plan_id)
            resumption_plan.outcome = original_plan.outcome

            response = format_confirmation_message(pending_step, risk)

            self.context_manager.pending_confirmation = PendingConfirmation(
                plan=resumption_plan,
                request_id=request_id,
                risk_level=risk,
                message=response,
                timestamp=time.time(),
                plan_hash=compute_plan_hash(resumption_plan),
                nonce=secrets.token_hex(16),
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

