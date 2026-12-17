"""LIVE presentation adapters delegating to existing SentinelAI backend services.

Non-negotiable invariants:
- Never create a second registry, policy engine, executor, or filesystem boundary.
- Never silently fall back to MOCK mode on backend failure.
- Never manufacture confirmation nonces, plan hashes, or fabricated progress states.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.archon.authority import ArchonAuthority
from app.config.env import redact_secrets
from app.core.history import ExecutionOutcome, ExecutionRecord, describe_record
from app.gui.adapters.ports import (
    AdapterMode,
    ApprovalAck,
    ApprovalPresentationDTO,
    ApprovalStatus,
    ApprovedRootPresentationDTO,
    ArtifactActionResult,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
    CancelResult,
    CapabilityPresentationDTO,
    CommandPresentationDTO,
    ExecutionEventDTO,
    ExecutionEventListener,
    ExecutionPresentationDTO,
    FileNodePresentationDTO,
    GlobalSearchRequest,
    GlobalSearchResponseDTO,
    GlobalSearchResultDTO,
    OutcomeCategory,
    ReadinessState,
    SubmissionResult,
    SubscriptionHandle,
    TimelineStepDTO,
    UIErrorDTO,
    WorkspacePresentationDTO,
    WorkspaceValidationResult,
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

    def __init__(
        self,
        authority: ArchonAuthority,
        gui_controller: GuiController | None = None,
    ) -> None:
        self._authority = authority
        self._gui = gui_controller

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
        active_path = ""
        if self._gui is not None and hasattr(self._gui, "get_active_workspace_state"):
            st = self._gui.get_active_workspace_state()
            if st.get("valid") and st.get("path"):
                active_path = str(st["path"]).rstrip("\\/").lower()

        workspaces: list[WorkspacePresentationDTO] = []
        matched_exact = False
        for idx, root in enumerate(roots):
            perms = ["Read"]
            if root.writable:
                perms.append("Write")
            if root.deletable:
                perms.append("Delete")
            name = Path(root.path).name or root.path
            norm_root = root.path.rstrip("\\/").lower()
            is_active = bool(active_path and norm_root == active_path)
            if is_active:
                matched_exact = True
            workspaces.append(
                WorkspacePresentationDTO(
                    workspace_id=f"root-{idx}",
                    name=name,
                    root_path=root.path,
                    access_summary=" / ".join(perms),
                    is_active=is_active,
                )
            )

        if active_path and not matched_exact:
            raw_active = str(self._gui.get_active_workspace_state().get("path") or "")
            active_name = Path(raw_active).name or raw_active
            workspaces.insert(
                0,
                WorkspacePresentationDTO(
                    workspace_id=f"active:{raw_active}",
                    name=f"{active_name} (Active)",
                    root_path=raw_active,
                    access_summary="Active Folder",
                    is_active=True,
                ),
            )
        return workspaces

    def validate_workspace_path(self, path: str) -> WorkspaceValidationResult:
        """Validate a candidate workspace path through ArchonAuthority without modifying roots."""
        clean = (path or "").strip()
        if not clean:
            return WorkspaceValidationResult(
                valid=False,
                path="",
                status="no_workspace",
                reason="No workspace path provided.",
            )
        auth = self._authority.check_authorization(clean, FileOperation.READ)
        if not auth.allowed or auth.canonical_path is None:
            return WorkspaceValidationResult(
                valid=False,
                path=clean,
                status="access_denied",
                reason=auth.reason,
            )
        target = auth.canonical_path
        root_str = str(auth.root.path) if auth.root else None
        if not target.exists():
            return WorkspaceValidationResult(
                valid=False,
                path=str(target),
                root_path=root_str,
                status="not_found",
                reason=f"Directory not found: '{target}'.",
            )
        if not target.is_dir():
            return WorkspaceValidationResult(
                valid=False,
                path=str(target),
                root_path=root_str,
                status="unavailable",
                reason=f"Path is not a directory: '{target}'.",
            )
        try:
            with os.scandir(target):
                pass
        except PermissionError as exc:
            return WorkspaceValidationResult(
                valid=False,
                path=str(target),
                root_path=root_str,
                status="access_denied",
                reason=f"Access denied: {exc}",
            )
        except OSError as exc:
            return WorkspaceValidationResult(
                valid=False,
                path=str(target),
                root_path=root_str,
                status="unavailable",
                reason=f"Directory unavailable: {exc}",
            )
        return WorkspaceValidationResult(
            valid=True,
            path=str(target),
            root_path=root_str,
            status="ready",
            reason="Workspace is ready.",
        )

    def list_directory(self, path: str) -> list[FileNodePresentationDTO]:
        auth = self._authority.check_authorization(path, FileOperation.READ)
        if not auth.allowed or auth.canonical_path is None:
            raise PermissionError(auth.reason)

        target = auth.canonical_path
        if not target.exists():
            raise FileNotFoundError(f"Directory not found: '{target}'.")
        if not target.is_dir():
            raise NotADirectoryError(f"Path is not a directory: '{target}'.")

        scope = "Read-Write" if (auth.root and auth.root.writable) else "Read-only"
        nodes: list[FileNodePresentationDTO] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as exc:
            raise PermissionError(f"Unable to read folder: {exc}") from exc

        for entry in entries[:_MAX_DIRECTORY_ENTRIES]:
            try:
                is_dir = entry.is_dir()
                st = entry.stat()
                size = None if is_dir else st.st_size
                mtime = st.st_mtime
            except OSError:
                continue
            nodes.append(
                FileNodePresentationDTO(
                    name=entry.name,
                    path=str(entry),
                    is_dir=is_dir,
                    size_bytes=size,
                    access_scope=scope,
                    modified_ts=mtime,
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
    """Projects session artifacts from the authoritative ArtifactStore with Archon validation."""

    mode: AdapterMode = AdapterMode.LIVE

    def __init__(self, gui_controller: GuiController) -> None:
        self._gui = gui_controller

    def _history_by_request(self) -> dict[str, Any]:
        mapping: dict[str, Any] = {}
        try:
            ctrl = getattr(self._gui, "controller", None)
            history = getattr(ctrl, "history", None)
            if history is not None and hasattr(history, "list_records"):
                for rec in history.list_records():
                    rid = getattr(rec, "request_id", "")
                    if rid:
                        mapping[rid] = rec
        except Exception:
            pass
        return mapping

    def _validate_disk_path(self, raw_path: Any) -> tuple[str | None, str, bool, str, str]:
        if not raw_path or not isinstance(raw_path, str):
            return None, "Session Store (In-Memory)", False, "in_memory", ""
        authority = getattr(getattr(self._gui, "controller", None), "authority", None)
        if authority is None:
            return None, "Authorization service unavailable", False, "unavailable", "Archon authority is unavailable."
        auth = authority.check_authorization(raw_path, FileOperation.READ)
        if not auth.allowed or auth.canonical_path is None:
            return (
                None,
                "Unauthorized path (blocked by Archon)",
                False,
                "access_denied",
                "Access denied: artifact path is outside approved Archon roots.",
            )
        target = auth.canonical_path
        if not target.exists():
            return (
                str(target),
                f"Missing on disk ({target.name})",
                False,
                "missing",
                f"Artifact file no longer exists on disk: '{target.name}'.",
            )
        return str(target), str(target), True, "ready", ""

    @staticmethod
    def _format_timestamp(ts: float | None) -> str:
        if ts is None:
            return ""
        try:
            return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
        except (OSError, OverflowError, ValueError, TypeError):
            return ""

    @staticmethod
    def _mime_hint_for(art_type: str, name: str) -> str:
        t = art_type.lower()
        if t == "json" or name.lower().endswith(".json"):
            return "application/json"
        if t == "code" or name.lower().endswith((".py", ".js", ".ts")):
            return "text/x-code"
        if t == "image":
            return "image/*"
        return "text/plain"

    def list_artifacts(self) -> list[ArtifactPresentationDTO]:
        history_map = self._history_by_request()
        results: list[ArtifactPresentationDTO] = []
        for art in self._gui.get_artifacts():
            meta = getattr(art, "metadata", {}) or {}
            raw_path = meta.get("path") or meta.get("file_path") or meta.get("target_path")
            disk_path, loc_label, disk_ok, access_status, access_reason = self._validate_disk_path(raw_path)

            rec = history_map.get(getattr(art, "request_id", ""))
            exec_id = getattr(rec, "request_id", None) if rec is not None else (art.request_id or None)
            orig_task = ""
            if rec is not None:
                orig_task = (
                    getattr(rec, "raw_message", "")
                    or getattr(rec, "user_input", "")
                    or getattr(getattr(rec, "plan", None), "intent", "")
                    or getattr(rec, "intent", "")
                    or ""
                )
            elif meta.get("tool"):
                orig_task = f"Tool: {meta.get('tool')}"

            content_str = art.content or ""
            is_denied = access_status == "access_denied"
            results.append(
                ArtifactPresentationDTO(
                    artifact_id=art.id,
                    name=art.name,
                    artifact_type=art.type.value,
                    size_bytes=0 if is_denied else len(content_str.encode("utf-8")),
                    created_at_iso=self._format_timestamp(getattr(art, "timestamp", None)),
                    summary="" if is_denied else content_str[:120].replace("\n", " "),
                    originating_execution_id=exec_id,
                    disk_path=disk_path,
                    request_id=getattr(art, "request_id", ""),
                    originating_task=orig_task,
                    location_label=loc_label,
                    disk_accessible=disk_ok,
                    access_status=access_status,
                    access_reason=access_reason,
                )
            )
        return results

    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None:
        for art in self._gui.get_artifacts():
            if art.id == artifact_id:
                meta = getattr(art, "metadata", {}) or {}
                raw_path = meta.get("path") or meta.get("file_path") or meta.get("target_path")
                disk_path, _loc, _ok, access_status, access_reason = self._validate_disk_path(raw_path)
                art_type = art.type.value
                mime = self._mime_hint_for(art_type, art.name)

                if art_type == "image" and not (art.content or "").strip():
                    return ArtifactPreviewDTO(
                        artifact_id=art.id,
                        name=art.name,
                        content_preview="",
                        truncated=False,
                        mime_hint=mime,
                        preview_available=False,
                        unavailable_reason="Binary image preview is not supported in this view.",
                        disk_path=disk_path,
                        access_status=access_status,
                    )

                if access_status == "access_denied":
                    return ArtifactPreviewDTO(
                        artifact_id=art.id,
                        name=art.name,
                        content_preview="",
                        truncated=False,
                        mime_hint=mime,
                        preview_available=False,
                        unavailable_reason=access_reason or "Access denied: artifact path is outside approved Archon roots.",
                        disk_path=None,
                        access_status="access_denied",
                    )

                content_str = art.content or ""
                truncated = len(content_str) > _MAX_PREVIEW_CHARS
                return ArtifactPreviewDTO(
                    artifact_id=art.id,
                    name=art.name,
                    content_preview=content_str[:_MAX_PREVIEW_CHARS],
                    truncated=truncated,
                    mime_hint=mime,
                    preview_available=True,
                    disk_path=disk_path,
                    access_status=access_status,
                )
        return None

    def authorize_artifact_path(self, artifact_id: str) -> ArtifactActionResult:
        for art in self._gui.get_artifacts():
            if art.id == artifact_id:
                meta = getattr(art, "metadata", {}) or {}
                raw_path = meta.get("path") or meta.get("file_path") or meta.get("target_path")
                if not raw_path or not isinstance(raw_path, str):
                    return ArtifactActionResult(
                        allowed=False,
                        status="unavailable",
                        reason="In-memory session artifact has no file on disk.",
                    )
                disk_path, _loc, disk_ok, access_status, access_reason = self._validate_disk_path(raw_path)
                if not disk_ok or disk_path is None:
                    return ArtifactActionResult(
                        allowed=False,
                        status=access_status,
                        reason=access_reason or "Artifact path is not authorized.",
                    )
                return ArtifactActionResult(
                    allowed=True,
                    status="ready",
                    reason="Authorized by Archon.",
                    canonical_path=disk_path,
                )
        return ArtifactActionResult(
            allowed=False,
            status="not_found",
            reason="Artifact not found in session store.",
        )


def _make_excerpt(text: str, query_lower: str, max_len: int = 140) -> str:
    clean = redact_secrets((text or "").replace("\n", " ").strip())
    if len(clean) <= max_len:
        return clean
    idx = clean.lower().find(query_lower)
    if idx < 0:
        return clean[: max_len - 3] + "..."
    start = max(0, idx - 40)
    end = min(len(clean), start + max_len - 6)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


class LiveSearchAdapter:
    """Global Search adapter querying real ChatStore, ExecutionHistory, ArtifactStore, and Capabilities."""

    mode: AdapterMode = AdapterMode.LIVE

    _SUPPORTED_SOURCES: tuple[str, ...] = (
        "conversations",
        "activity",
        "artifacts",
        "capabilities",
    )

    def __init__(
        self,
        gui_controller: GuiController,
        capability_adapter: LiveCapabilityAdapter | None = None,
    ) -> None:
        self._gui = gui_controller
        self._caps = capability_adapter or LiveCapabilityAdapter()

    def supported_sources(self) -> tuple[str, ...]:
        return self._SUPPORTED_SOURCES

    def unavailable_sources(self) -> dict[str, str]:
        return {
            "workspace_files": (
                "Workspace file-content indexing is not implemented in this milestone; "
                "use Workspace Explorer to browse approved folders."
            )
        }

    def search(self, request: GlobalSearchRequest) -> GlobalSearchResponseDTO:
        raw_q = (request.query or "").strip()
        if not raw_q:
            return GlobalSearchResponseDTO(
                query="",
                results=[],
                source_errors={},
                unavailable_sources=self.unavailable_sources(),
                total_count=0,
            )

        q_lower = raw_q.lower()
        limit = max(1, min(int(request.limit or 50), 200))
        requested = set(request.source_types) if request.source_types else set(self._SUPPORTED_SOURCES)

        results: list[GlobalSearchResultDTO] = []
        source_errors: dict[str, str] = {}
        seen_ids: set[str] = set()

        for src in requested:
            if src not in self._SUPPORTED_SOURCES and src not in self.unavailable_sources():
                source_errors[src] = f"Unknown search source '{src}'."

        if "conversations" in requested:
            try:
                for item in self._search_conversations(q_lower):
                    if item.result_id not in seen_ids:
                        seen_ids.add(item.result_id)
                        results.append(item)
            except Exception as exc:
                source_errors["conversations"] = f"Conversation search unavailable: {exc}"

        if "activity" in requested:
            try:
                for item in self._search_activity(q_lower):
                    if item.result_id not in seen_ids:
                        seen_ids.add(item.result_id)
                        results.append(item)
            except Exception as exc:
                source_errors["activity"] = f"Activity search unavailable: {exc}"

        if "artifacts" in requested:
            try:
                for item in self._search_artifacts(q_lower):
                    if item.result_id not in seen_ids:
                        seen_ids.add(item.result_id)
                        results.append(item)
            except Exception as exc:
                source_errors["artifacts"] = f"Artifact search unavailable: {exc}"

        if "capabilities" in requested:
            try:
                for item in self._search_capabilities(q_lower):
                    if item.result_id not in seen_ids:
                        seen_ids.add(item.result_id)
                        results.append(item)
            except Exception as exc:
                source_errors["capabilities"] = f"Capability search unavailable: {exc}"

        total = len(results)
        return GlobalSearchResponseDTO(
            query=raw_q,
            results=results[:limit],
            source_errors=source_errors,
            unavailable_sources=self.unavailable_sources(),
            total_count=total,
        )

    def _search_conversations(self, q_lower: str) -> list[GlobalSearchResultDTO]:
        chat_store = getattr(self._gui, "chat_store", None)
        if chat_store is None or not chat_store.is_available:
            raise RuntimeError("ChatStore is unavailable.")

        matches: list[tuple[int, str, GlobalSearchResultDTO]] = []
        for sess in chat_store.list_sessions(limit=50):
            title_hit = q_lower in (sess.title or "").lower()
            msgs = chat_store.get_messages(sess.id)
            matched_msg = None
            if not title_hit:
                for msg in msgs:
                    if q_lower in (msg.content or "").lower():
                        matched_msg = msg
                        break
            if title_hit or matched_msg is not None:
                ts_iso = ""
                try:
                    ts_iso = datetime.fromtimestamp(float(sess.updated_at), tz=timezone.utc).isoformat()
                except Exception:
                    pass
                excerpt = (
                    f"Conversation title match ({len(msgs)} messages)"
                    if title_hit
                    else _make_excerpt(matched_msg.content, q_lower)
                )
                dto = GlobalSearchResultDTO(
                    result_id=f"conv:{sess.id}",
                    source_type="conversations",
                    title=redact_secrets(sess.title or "Untitled Chat"),
                    excerpt=excerpt,
                    timestamp_iso=ts_iso,
                    resource_id=sess.id,
                    subtitle=f"{len(msgs)} message(s)",
                )
                matches.append((0 if title_hit else 1, ts_iso, dto))

        matches.sort(key=lambda t: (t[0], t[1]), reverse=False)
        # Title hits first, then newest timestamp descending within same rank
        matches.sort(key=lambda t: (t[0], "" if not t[1] else t[1]), reverse=False)
        title_hits = sorted([m for m in matches if m[0] == 0], key=lambda x: x[1], reverse=True)
        msg_hits = sorted([m for m in matches if m[0] == 1], key=lambda x: x[1], reverse=True)
        return [m[2] for m in title_hits + msg_hits]

    def _search_activity(self, q_lower: str) -> list[GlobalSearchResultDTO]:
        records = self._gui.get_history_records()
        matches: list[tuple[str, GlobalSearchResultDTO]] = []
        for rec in records:
            facts = describe_record(rec)
            raw_msg = redact_secrets(getattr(rec, "raw_message", "") or "")
            req_id = getattr(rec, "request_id", "") or ""
            intent = getattr(getattr(rec, "plan", None), "intent", "") or ""
            tool = getattr(getattr(rec, "plan", None), "tool", "") or ""
            tool_msg = redact_secrets(getattr(getattr(rec, "tool_result", None), "message", "") or "")
            haystack = " ".join((raw_msg, req_id, intent, tool, tool_msg)).lower()
            if q_lower not in haystack:
                continue

            ts_iso = ""
            try:
                ts_iso = datetime.fromtimestamp(float(rec.timestamp), tz=timezone.utc).isoformat()
            except Exception:
                pass
            excerpt_source = tool_msg if q_lower in tool_msg.lower() else f"Intent: {intent or 'unknown'} · Tool: {tool or 'none'}"
            dto = GlobalSearchResultDTO(
                result_id=f"act:{req_id}",
                source_type="activity",
                title=raw_msg or req_id,
                excerpt=_make_excerpt(excerpt_source, q_lower),
                timestamp_iso=ts_iso,
                resource_id=req_id,
                subtitle=f"{facts['label']} · {req_id}",
            )
            matches.append((ts_iso, dto))

        matches.sort(key=lambda x: x[0], reverse=True)
        return [m[1] for m in matches]

    def _search_artifacts(self, q_lower: str) -> list[GlobalSearchResultDTO]:
        authority = getattr(getattr(self._gui, "controller", None), "authority", None)
        matches: list[tuple[str, GlobalSearchResultDTO]] = []
        for art in self._gui.get_artifacts():
            meta = getattr(art, "metadata", {}) or {}
            raw_path = meta.get("path") or meta.get("file_path") or meta.get("target_path")

            # Security invariant: never expose unauthorized file paths or snippets
            if raw_path and isinstance(raw_path, str):
                if authority is None:
                    continue
                auth = authority.check_authorization(raw_path, FileOperation.READ)
                if not auth.allowed:
                    continue

            name = redact_secrets(art.name or "")
            art_id = art.id or ""
            art_type = art.type.value if hasattr(art.type, "value") else str(art.type)
            content = redact_secrets(art.content or "")
            if q_lower not in name.lower() and q_lower not in art_id.lower() and q_lower not in content.lower():
                continue

            ts_iso = ""
            try:
                ts_iso = datetime.fromtimestamp(float(art.timestamp), tz=timezone.utc).isoformat()
            except Exception:
                pass
            dto = GlobalSearchResultDTO(
                result_id=f"art:{art_id}",
                source_type="artifacts",
                title=name,
                excerpt=_make_excerpt(content, q_lower) or f"{art_type.upper()} artifact",
                timestamp_iso=ts_iso,
                resource_id=art_id,
                subtitle=f"{art_type.upper()} · {art_id}",
            )
            matches.append((ts_iso, dto))

        matches.sort(key=lambda x: x[0], reverse=True)
        return [m[1] for m in matches]

    def _search_capabilities(self, q_lower: str) -> list[GlobalSearchResultDTO]:
        matches: list[GlobalSearchResultDTO] = []
        for cap in self._caps.list_capabilities():
            haystack = " ".join((cap.capability_id, cap.display_name, cap.description, cap.category)).lower()
            if q_lower not in haystack:
                continue
            matches.append(
                GlobalSearchResultDTO(
                    result_id=f"cap:{cap.capability_id}",
                    source_type="capabilities",
                    title=cap.display_name,
                    excerpt=_make_excerpt(cap.description, q_lower),
                    resource_id=cap.capability_id,
                    subtitle=f"{cap.category} · {cap.readiness.value}",
                )
            )
        matches.sort(key=lambda c: c.title.lower())
        return matches
