"""LIVE presentation adapters delegating to existing SentinelAI backend services.

Non-negotiable invariants:
- Never create a second registry, policy engine, executor, or filesystem boundary.
- Never silently fall back to MOCK mode on backend failure.
- Never manufacture confirmation nonces, plan hashes, or fabricated progress states.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.archon.authority import ArchonAuthority
from app.core.history import ExecutionOutcome, ExecutionRecord, describe_record
from app.gui.adapters.ports import (
    AdapterMode,
    ApprovalAck,
    ApprovalPresentationDTO,
    ApprovalStatus,
    ApprovedRootPresentationDTO,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
    CancelResult,
    CapabilityPresentationDTO,
    CommandPresentationDTO,
    ExecutionEventDTO,
    ExecutionEventListener,
    ExecutionPresentationDTO,
    FileNodePresentationDTO,
    OutcomeCategory,
    ReadinessState,
    SubmissionResult,
    SubscriptionHandle,
    TimelineStepDTO,
    UIErrorDTO,
    WorkspacePresentationDTO,
)
from app.gui.state import AppState, ExecutionState
from app.policy.rules import get_default_registry
from app.registry.store import ManifestRegistry
from app.tools.filesystem.config import FileOperation

if TYPE_CHECKING:
    from app.gui.controllers.gui_controller import GuiController


_MAX_DIRECTORY_ENTRIES = 500
_MAX_PREVIEW_CHARS = 8000


@dataclass(slots=True)
class _LiveSubscriptionHandle:
    _unsubscribe_fn: Any

    def unsubscribe(self) -> None:
        self._unsubscribe_fn()


def _map_outcome(outcome: ExecutionOutcome) -> OutcomeCategory:
    mapping = {
        ExecutionOutcome.SUCCEEDED: OutcomeCategory.COMPLETED,
        ExecutionOutcome.PARTIALLY_SUCCEEDED: OutcomeCategory.COMPLETED,
        ExecutionOutcome.ANSWERED: OutcomeCategory.COMPLETED,
        ExecutionOutcome.CANCELLED: OutcomeCategory.USER_CANCELLED,
        ExecutionOutcome.DENIED: OutcomeCategory.POLICY_REJECTED,
        ExecutionOutcome.FAILED: OutcomeCategory.EXECUTION_FAILED,
        ExecutionOutcome.ERROR: OutcomeCategory.EXECUTION_FAILED,
        ExecutionOutcome.UNSUPPORTED: OutcomeCategory.POLICY_REJECTED,
        ExecutionOutcome.UNKNOWN: OutcomeCategory.UNKNOWN,
    }
    return mapping.get(outcome, OutcomeCategory.UNKNOWN)


def _map_outcome_to_execution_state(outcome: ExecutionOutcome) -> ExecutionState:
    if outcome in (
        ExecutionOutcome.SUCCEEDED,
        ExecutionOutcome.PARTIALLY_SUCCEEDED,
        ExecutionOutcome.ANSWERED,
    ):
        return ExecutionState.COMPLETED
    if outcome == ExecutionOutcome.CANCELLED:
        return ExecutionState.CANCELLED
    if outcome == ExecutionOutcome.AWAITING_CONFIRMATION:
        return ExecutionState.AWAITING_APPROVAL
    return ExecutionState.FAILED


class LiveCapabilityAdapter:
    """Projects capabilities directly from the authoritative ManifestRegistry."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, registry: ManifestRegistry | None = None) -> None:
        self._registry = registry

    def _get_registry(self) -> ManifestRegistry:
        return self._registry if self._registry is not None else get_default_registry()

    def list_capabilities(self) -> list[CapabilityPresentationDTO]:
        reg = self._get_registry()
        results: list[CapabilityPresentationDTO] = []
        for manifest in reg.all_manifests():
            for op in manifest.operations:
                if op.allowed and op.implemented:
                    readiness = ReadinessState.AVAILABLE
                    reason = None
                    config_req = None
                elif not op.implemented:
                    readiness = ReadinessState.COMING_LATER
                    reason = "This capability is not yet implemented in the backend."
                    config_req = None
                else:
                    readiness = ReadinessState.NEEDS_SETUP
                    reason = "Capability is currently disabled by policy."
                    config_req = "Enable in policy configuration"

                cap_id = f"{manifest.name}.{op.intent}"
                display_name = op.ui_label or op.intent.replace("_", " ").title()
                category = op.ui_group or manifest.name.title()
                slash = f"/{op.slash_name}" if op.slash_name else None
                entry_points = ("chat", "slash") if slash else ("chat",)
                schema_pairs = tuple(
                    (str(k), str(v.get("type", "any")) if isinstance(v, dict) else str(v))
                    for k, v in op.params_schema.items()
                )
                arg_hint = " ".join(f"<{k}>" for k, _ in schema_pairs)
                example = f"{slash} {arg_hint}".strip() if slash else ""
                results.append(
                    CapabilityPresentationDTO(
                        capability_id=cap_id,
                        display_name=display_name,
                        description=op.description or manifest.description or "",
                        icon_name=manifest.name,
                        category=category,
                        readiness=readiness,
                        unavailable_reason=reason,
                        configuration_required=config_req,
                        supported_entry_points=entry_points,
                        input_schema=schema_pairs,
                        slash_command=slash,
                        risk_level=op.risk.value,
                        requires_confirmation=bool(op.confirmation),
                        tool_name=manifest.tool,
                        implemented=op.implemented,
                        allowed=op.allowed,
                        aliases=tuple(op.ui_aliases),
                        example_usage=example,
                        limitations=reason,
                    )
                )
        return results

    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None:
        for cap in self.list_capabilities():
            if cap.capability_id == capability_id:
                return cap
        return None

    def list_commands(self) -> list[CommandPresentationDTO]:
        """Project slash commands from ManifestRegistry plus session/workflow meta-commands."""
        cmds: list[CommandPresentationDTO] = []
        seen: set[str] = set()
        for cap in self.list_capabilities():
            if cap.slash_command and cap.slash_command not in seen:
                seen.add(cap.slash_command)
                cmds.append(
                    CommandPresentationDTO(
                        command=cap.slash_command,
                        description=cap.description,
                        capability_id=cap.capability_id,
                        usage=cap.example_usage or cap.slash_command,
                        aliases=tuple(f"/{a.lstrip('/')}" for a in cap.aliases),
                        readiness=cap.readiness,
                        unavailable_reason=cap.unavailable_reason,
                        requires_confirmation=cap.requires_confirmation,
                    )
                )
        for cmd, desc, cap_id, usage in (
            ("/help", "Show available commands and usage", "session.help", "/help"),
            ("/recent", "Show recent session executions", "session.recent", "/recent"),
            ("/reset", "Reset current session context", "session.reset", "/reset"),
            ("/workspace remove", "Clear active workspace selection", "session.workspace", "/workspace remove"),
            ("/summarize", "Summarize a file or text via workflow", "workflow.summarize", "/summarize <path>"),
            ("/quiz", "Start an interactive quiz on a topic or document", "workflow.quiz", "/quiz <topic|path>"),
        ):
            if cmd not in seen:
                seen.add(cmd)
                cmds.append(
                    CommandPresentationDTO(
                        command=cmd,
                        description=desc,
                        capability_id=cap_id,
                        usage=usage,
                        readiness=ReadinessState.AVAILABLE,
                    )
                )
        return cmds


class LiveExecutionAdapter:
    """Bridges ViewModels to GuiController / AssistantController without blocking UI."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, gui_controller: GuiController) -> None:
        self._gui = gui_controller
        self._counter = 0
        self._seq = 0
        self._active_execution_id: str | None = None
        self._listeners: dict[str, list[ExecutionEventListener]] = {}
        self._connected = False
        self._connect_signals()

    def _connect_signals(self) -> None:
        if self._connected:
            return
        self._gui.state_changed.connect(self._on_state_changed)
        self._gui.token_received.connect(self._on_token)
        self._gui.response_completed.connect(self._on_completed)
        self._gui.confirmation_requested.connect(self._on_confirmation_requested)
        self._gui.error_occurred.connect(self._on_error)
        self._connected = True

    def dispose(self) -> None:
        """Disconnect from GuiController signals and clear listeners."""
        if self._connected:
            try:
                self._gui.state_changed.disconnect(self._on_state_changed)
                self._gui.token_received.disconnect(self._on_token)
                self._gui.response_completed.disconnect(self._on_completed)
                self._gui.confirmation_requested.disconnect(self._on_confirmation_requested)
                self._gui.error_occurred.disconnect(self._on_error)
            except (RuntimeError, TypeError):
                pass
            self._connected = False
        self._listeners.clear()
        self._active_execution_id = None

    def submit(self, request_text: str, workspace_id: str | None = None) -> SubmissionResult:
        trimmed = (request_text or "").strip()
        if not trimmed:
            return SubmissionResult(
                accepted=False,
                error=UIErrorDTO(
                    code="EMPTY_REQUEST",
                    title="Empty request",
                    message="Enter a message or command before sending.",
                ),
            )
        self._counter += 1
        exec_id = f"live-exec-{self._counter}"
        self._active_execution_id = exec_id
        self._seq = 0

        accepted = self._gui.submit_message(trimmed)
        if not accepted:
            self._active_execution_id = None
            return SubmissionResult(
                accepted=False,
                error=UIErrorDTO(
                    code="EXECUTION_BUSY",
                    title="Request in progress",
                    message="Wait for the current request to finish or stop it first.",
                ),
            )
        return SubmissionResult(accepted=True, execution_id=exec_id)

    def cancel(self, execution_id: str) -> CancelResult:
        if self._active_execution_id != execution_id:
            return CancelResult(
                requested=False,
                confirmed=False,
                reason="Execution is no longer active.",
            )
        self._gui.request_stop()
        return CancelResult(
            requested=True,
            confirmed=False,
            reason="Stop requested; awaiting backend confirmation.",
        )

    def subscribe(
        self,
        execution_id: str,
        listener: ExecutionEventListener,
    ) -> SubscriptionHandle:
        bucket = self._listeners.setdefault(execution_id, [])
        bucket.append(listener)

        def _unsub() -> None:
            if execution_id in self._listeners and listener in self._listeners[execution_id]:
                self._listeners[execution_id].remove(listener)

        return _LiveSubscriptionHandle(_unsub)

    def _emit(self, event: ExecutionEventDTO) -> None:
        for listener in list(self._listeners.get(event.execution_id, ())):
            listener(event)

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _on_state_changed(self, app_state: AppState) -> None:
        exec_id = self._active_execution_id
        if not exec_id:
            return
        mapped: ExecutionState | None = None
        inferred = False
        if app_state == AppState.PROCESSING:
            # AssistantController does not emit granular ROUTING/THINKING/DOING events yet.
            mapped = ExecutionState.SUBMITTING
            inferred = True
        elif app_state == AppState.STREAMING:
            mapped = ExecutionState.STREAMING
        elif app_state == AppState.WAITING_CONFIRMATION:
            mapped = ExecutionState.AWAITING_APPROVAL
        elif app_state == AppState.CANCELLED:
            mapped = ExecutionState.CANCELLED
        elif app_state == AppState.FAILED:
            mapped = ExecutionState.FAILED

        if mapped is not None:
            self._emit(
                ExecutionEventDTO(
                    execution_id=exec_id,
                    event_type="state",
                    sequence=self._next_seq(),
                    state=mapped,
                    is_state_inferred=inferred,
                )
            )

    def _on_token(self, token: str) -> None:
        exec_id = self._active_execution_id
        if not exec_id:
            return
        self._emit(
            ExecutionEventDTO(
                execution_id=exec_id,
                event_type="token",
                sequence=self._next_seq(),
                state=ExecutionState.STREAMING,
                token=token,
            )
        )

    def _on_confirmation_requested(self, intent: str, risk: str, message: str) -> None:
        exec_id = self._active_execution_id
        if not exec_id:
            return
        pending = getattr(self._gui.controller.context_manager, "pending_confirmation", None)
        ref = pending.nonce if pending is not None else ""
        approval = ApprovalPresentationDTO(
            approval_reference=ref,
            target_description=intent,
            operation_description=intent.replace("_", " ").title(),
            reason=message,
            scope_description="Single-step approval",
            consequences=message,
            allowed_decisions=("approve", "deny"),
            status=ApprovalStatus.PENDING,
            risk_level=risk,
        )
        self._emit(
            ExecutionEventDTO(
                execution_id=exec_id,
                event_type="approval",
                sequence=self._next_seq(),
                state=ExecutionState.AWAITING_APPROVAL,
                approval=approval,
            )
        )

    def _on_completed(self, response: str, record: Any) -> None:
        exec_id = self._active_execution_id
        if not exec_id:
            return
        outcome = OutcomeCategory.COMPLETED
        state = ExecutionState.COMPLETED
        if record is not None and hasattr(record, "outcome"):
            outcome = _map_outcome(record.outcome)
            state = _map_outcome_to_execution_state(record.outcome)

        dto = ExecutionPresentationDTO(
            execution_id=exec_id,
            capability_id=getattr(getattr(record, "plan", None), "intent", "chat") if record else "chat",
            state=state,
            current_operation="Completed" if state == ExecutionState.COMPLETED else state.value,
            result_summary=response,
            outcome=outcome,
            source_mode=AdapterMode.LIVE,
        )
        self._emit(
            ExecutionEventDTO(
                execution_id=exec_id,
                event_type="completed",
                sequence=self._next_seq(),
                state=state,
                response_text=response,
                execution=dto,
            )
        )
        self._active_execution_id = None

    def _on_error(self, message: str, request_id: str) -> None:
        exec_id = self._active_execution_id
        if not exec_id:
            return
        err = UIErrorDTO(
            code="BACKEND_ERROR",
            title="Execution failed",
            message=message,
            recoverable=True,
            action_label="Retry",
            request_id=request_id,
        )
        self._emit(
            ExecutionEventDTO(
                execution_id=exec_id,
                event_type="error",
                sequence=self._next_seq(),
                state=ExecutionState.FAILED,
                error=err,
            )
        )
        self._active_execution_id = None


class LiveApprovalAdapter:
    """Forwards user approval decisions to GuiController using backend-issued nonces."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, gui_controller: GuiController) -> None:
        self._gui = gui_controller

    def submit_decision(self, approval_reference: str, decision: str) -> ApprovalAck:
        if decision not in ("approve", "deny"):
            return ApprovalAck(
                accepted=False,
                approval_reference=approval_reference,
                decision=decision,
                error=UIErrorDTO(
                    code="INVALID_DECISION",
                    title="Invalid decision",
                    message=f"Unsupported decision '{decision}'.",
                ),
            )

        pending = getattr(self._gui.controller.context_manager, "pending_confirmation", None)
        if pending is None or not approval_reference or not hmac.compare_digest(
            pending.nonce, approval_reference
        ):
            return ApprovalAck(
                accepted=False,
                approval_reference=approval_reference,
                decision=decision,
                error=UIErrorDTO(
                    code="INVALID_OR_EXPIRED_CONFIRMATION",
                    title="Confirmation expired",
                    message="No matching pending confirmation exists on the backend.",
                ),
            )

        accepted = (
            self._gui.approve_confirmation()
            if decision == "approve"
            else self._gui.cancel_confirmation()
        )
        if not accepted:
            return ApprovalAck(
                accepted=False,
                approval_reference=approval_reference,
                decision=decision,
                error=UIErrorDTO(
                    code="CONFIRMATION_REJECTED",
                    title="Could not submit decision",
                    message="Backend did not accept the confirmation decision.",
                ),
            )
        return ApprovalAck(
            accepted=True,
            approval_reference=approval_reference,
            decision=decision,
        )


class LiveWorkspaceAdapter:
    """Delegates all workspace and folder access to ArchonAuthority."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, authority: ArchonAuthority) -> None:
        self._authority = authority

    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]:
        return [
            ApprovedRootPresentationDTO(
                path=str(r["path"]),
                readable=bool(r.get("readable", True)),
                writable=bool(r.get("writable", False)),
                deletable=bool(r.get("deletable", False)),
            )
            for r in self._authority.list_roots()
        ]

    def list_workspaces(self) -> list[WorkspacePresentationDTO]:
        roots = self.get_approved_roots()
        workspaces: list[WorkspacePresentationDTO] = []
        for idx, root in enumerate(roots):
            perms = ["Read"]
            if root.writable:
                perms.append("Write")
            if root.deletable:
                perms.append("Delete")
            name = Path(root.path).name or root.path
            workspaces.append(
                WorkspacePresentationDTO(
                    workspace_id=f"root-{idx}",
                    name=name,
                    root_path=root.path,
                    access_summary=" / ".join(perms),
                    is_active=(idx == 0),
                )
            )
        return workspaces

    def list_directory(self, path: str) -> list[FileNodePresentationDTO]:
        auth = self._authority.check_authorization(path, FileOperation.READ)
        if not auth.allowed or auth.canonical_path is None:
            raise PermissionError(auth.reason)

        target = auth.canonical_path
        if not target.is_dir():
            return []

        scope = "Read-Write" if (auth.root and auth.root.writable) else "Read-only"
        nodes: list[FileNodePresentationDTO] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as exc:
            raise PermissionError(f"Unable to read folder: {exc}") from exc

        for entry in entries[:_MAX_DIRECTORY_ENTRIES]:
            try:
                is_dir = entry.is_dir()
                size = None if is_dir else entry.stat().st_size
            except OSError:
                continue
            nodes.append(
                FileNodePresentationDTO(
                    name=entry.name,
                    path=str(entry),
                    is_dir=is_dir,
                    size_bytes=size,
                    access_scope=scope,
                )
            )
        return nodes


class LiveActivityAdapter:
    """Projects authoritative ExecutionHistory records without fabricating entries."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, gui_controller: GuiController) -> None:
        self._gui = gui_controller

    def list_executions(
        self, filter_state: str | None = None
    ) -> list[ExecutionPresentationDTO]:
        records = self._gui.get_history_records()
        results: list[ExecutionPresentationDTO] = []
        for idx, rec in enumerate(records):
            state = _map_outcome_to_execution_state(rec.outcome)
            if filter_state and state.value != filter_state:
                continue
            intent = getattr(rec.plan, "intent", None) or "request"
            summary = describe_record(rec)
            results.append(
                ExecutionPresentationDTO(
                    execution_id=rec.request_id or f"rec-{idx}",
                    capability_id=intent,
                    state=state,
                    current_operation=summary,
                    elapsed_ms=rec.total_ms,
                    result_summary=summary,
                    outcome=_map_outcome(rec.outcome),
                    source_mode=AdapterMode.LIVE,
                    created_at_iso=rec.timestamp.isoformat() if hasattr(rec.timestamp, "isoformat") else "",
                )
            )
        return results

    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]:
        for rec in self._gui.get_history_records():
            if rec.request_id == execution_id:
                return self._record_to_timeline(rec)
        return []

    @staticmethod
    def _record_to_timeline(rec: ExecutionRecord) -> list[TimelineStepDTO]:
        steps: list[TimelineStepDTO] = [
            TimelineStepDTO(
                step_id="policy",
                label="Checking permissions",
                status="COMPLETED" if rec.policy_decision.allowed else "DENIED",
                detail=rec.policy_decision.reason,
                policy_note=f"Risk: {rec.policy_decision.risk.value}",
            )
        ]
        if rec.tool_result is not None:
            steps.append(
                TimelineStepDTO(
                    step_id="tool",
                    label="Working through your request",
                    status="COMPLETED" if rec.tool_result.success else "FAILED",
                    detail=rec.tool_result.message,
                    duration_ms=rec.total_ms,
                )
            )
        return steps


class LiveArtifactAdapter:
    """Projects session artifacts from the authoritative ArtifactStore."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, gui_controller: GuiController) -> None:
        self._gui = gui_controller

    def list_artifacts(self) -> list[ArtifactPresentationDTO]:
        results: list[ArtifactPresentationDTO] = []
        for art in self._gui.get_artifacts():
            results.append(
                ArtifactPresentationDTO(
                    artifact_id=art.id,
                    name=art.name,
                    artifact_type=art.type.value,
                    size_bytes=len(art.content.encode("utf-8")),
                    created_at_iso=art.created_at.isoformat() if hasattr(art.created_at, "isoformat") else "",
                    summary=art.content[:120].replace("\n", " "),
                )
            )
        return results

    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None:
        for art in self._gui.get_artifacts():
            if art.id == artifact_id:
                truncated = len(art.content) > _MAX_PREVIEW_CHARS
                return ArtifactPreviewDTO(
                    artifact_id=art.id,
                    name=art.name,
                    content_preview=art.content[:_MAX_PREVIEW_CHARS],
                    truncated=truncated,
                )
        return None
