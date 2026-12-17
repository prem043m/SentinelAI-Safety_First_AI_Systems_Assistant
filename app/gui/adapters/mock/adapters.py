"""Deterministic MOCK presentation adapters for DEMO MODE.

Rules:
- Deterministic presentation fixtures only.
- Never performs real filesystem, tool, network, or backend operations.
- Every DTO/adapter explicitly identifies ``AdapterMode.MOCK``.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.gui.adapters.ports import (
    AdapterMode,
    ApprovalAck,
    ApprovalPresentationDTO,
    ApprovalStatus,
    ApprovedRootPresentationDTO,
    ArtifactActionResult,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
    AutomationRecipeDTO,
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
from app.gui.state import ExecutionState


@dataclass(slots=True)
class _MockSubscriptionHandle:
    _unsubscribe_fn: callable

    def unsubscribe(self) -> None:
        self._unsubscribe_fn()


_MOCK_CAPABILITIES: tuple[CapabilityPresentationDTO, ...] = (
    CapabilityPresentationDTO(
        capability_id="filesystem.read_file",
        display_name="Read File",
        description="Read UTF-8 text files inside approved folders.",
        icon_name="file-text",
        category="Filesystem",
        readiness=ReadinessState.AVAILABLE,
        supported_entry_points=("chat", "slash", "workspace"),
        slash_command="/read",
        risk_level="MEDIUM",
        requires_confirmation=False,
    ),
    CapabilityPresentationDTO(
        capability_id="clipboard.write_clipboard",
        display_name="Copy to Clipboard",
        description="Write plain text to the Windows clipboard (requires approval).",
        icon_name="clipboard",
        category="Clipboard",
        readiness=ReadinessState.AVAILABLE,
        supported_entry_points=("chat", "slash"),
        slash_command="/copy",
        risk_level="MEDIUM",
        requires_confirmation=True,
    ),
    CapabilityPresentationDTO(
        capability_id="filesystem.write_file",
        display_name="Write File",
        description="Create or edit files inside approved folders.",
        icon_name="edit",
        category="Filesystem",
        readiness=ReadinessState.COMING_LATER,
        unavailable_reason="Safe file write & undo arrive in Phase 3.",
        supported_entry_points=("slash",),
        slash_command="/edit",
        risk_level="HIGH",
        requires_confirmation=True,
    ),
)


class MockCapabilityAdapter:
    """Deterministic fixture capability adapter."""

    mode: AdapterMode = AdapterMode.MOCK

    def list_capabilities(self) -> list[CapabilityPresentationDTO]:
        return list(_MOCK_CAPABILITIES)

    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None:
        for cap in _MOCK_CAPABILITIES:
            if cap.capability_id == capability_id:
                return cap
        return None

    def list_commands(self) -> list[CommandPresentationDTO]:
        return [
            CommandPresentationDTO(
                command=c.slash_command,
                description=c.description,
                capability_id=c.capability_id,
                usage=c.slash_command,
                readiness=c.readiness,
                unavailable_reason=c.unavailable_reason,
                requires_confirmation=c.requires_confirmation,
            )
            for c in _MOCK_CAPABILITIES
            if c.slash_command
        ]


class MockExecutionAdapter:
    """Deterministic fixture execution adapter with zero backend side effects."""

    mode: AdapterMode = AdapterMode.MOCK

    def __init__(self) -> None:
        self._counter = 0
        self._listeners: dict[str, list[ExecutionEventListener]] = {}
        self._cancelled: set[str] = set()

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
        exec_id = f"demo-exec-{self._counter}"
        return SubmissionResult(accepted=True, execution_id=exec_id)

    def emit_demo_completion(self, execution_id: str, response_text: str) -> None:
        """Deterministically emit a demo completion event to active subscribers."""
        if execution_id in self._cancelled:
            return
        listeners = list(self._listeners.get(execution_id, ()))
        event = ExecutionEventDTO(
            execution_id=execution_id,
            event_type="completed",
            sequence=100,
            state=ExecutionState.COMPLETED,
            response_text=response_text,
            execution=ExecutionPresentationDTO(
                execution_id=execution_id,
                capability_id="chat",
                state=ExecutionState.COMPLETED,
                current_operation="Demo response completed",
                completed_steps=1,
                total_steps=1,
                elapsed_ms=42.0,
                result_summary=response_text,
                outcome=OutcomeCategory.COMPLETED,
                source_mode=AdapterMode.MOCK,
            ),
        )
        for listener in listeners:
            listener(event)

    def cancel(self, execution_id: str) -> CancelResult:
        self._cancelled.add(execution_id)
        listeners = list(self._listeners.get(execution_id, ()))
        event = ExecutionEventDTO(
            execution_id=execution_id,
            event_type="state",
            sequence=99,
            state=ExecutionState.CANCELLED,
            execution=ExecutionPresentationDTO(
                execution_id=execution_id,
                capability_id="chat",
                state=ExecutionState.CANCELLED,
                current_operation="Stopped by user",
                outcome=OutcomeCategory.USER_CANCELLED,
                source_mode=AdapterMode.MOCK,
            ),
        )
        for listener in listeners:
            listener(event)
        return CancelResult(requested=True, confirmed=True, reason="Stopped by user (DEMO MODE).")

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

        return _MockSubscriptionHandle(_unsub)


class MockApprovalAdapter:
    """Deterministic fixture approval adapter."""

    mode: AdapterMode = AdapterMode.MOCK

    def submit_decision(self, approval_reference: str, decision: str) -> ApprovalAck:
        if decision not in ("approve", "deny"):
            return ApprovalAck(
                accepted=False,
                approval_reference=approval_reference,
                decision=decision,
                error=UIErrorDTO(
                    code="INVALID_DECISION",
                    title="Invalid approval decision",
                    message=f"Unsupported decision: {decision}",
                ),
            )
        if not approval_reference:
            return ApprovalAck(
                accepted=False,
                approval_reference=approval_reference,
                decision=decision,
                error=UIErrorDTO(
                    code="MISSING_REFERENCE",
                    title="Missing approval reference",
                    message="No backend approval reference was provided.",
                ),
            )
        return ApprovalAck(
            accepted=True,
            approval_reference=approval_reference,
            decision=decision,
        )


class MockWorkspaceAdapter:
    """Deterministic fixture workspace adapter (no real filesystem access)."""

    mode: AdapterMode = AdapterMode.MOCK

    _ROOTS = (
        ApprovedRootPresentationDTO(
            path="C:\\DemoWorkspace\\Documents",
            readable=True,
            writable=False,
            deletable=False,
        ),
    )

    _WORKSPACES = (
        WorkspacePresentationDTO(
            workspace_id="demo-ws-1",
            name="Documents (Demo)",
            root_path="C:\\DemoWorkspace\\Documents",
            access_summary="Read-only",
            is_active=True,
        ),
    )

    def list_workspaces(self) -> list[WorkspacePresentationDTO]:
        return list(self._WORKSPACES)

    def list_directory(self, path: str) -> list[FileNodePresentationDTO]:
        if path != "C:\\DemoWorkspace\\Documents":
            return []
        return [
            FileNodePresentationDTO(
                name="README.md",
                path="C:\\DemoWorkspace\\Documents\\README.md",
                is_dir=False,
                size_bytes=1240,
                access_scope="Read-only",
            ),
            FileNodePresentationDTO(
                name="notes",
                path="C:\\DemoWorkspace\\Documents\\notes",
                is_dir=True,
                access_scope="Read-only",
            ),
        ]

    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]:
        return list(self._ROOTS)

    def validate_workspace_path(self, path: str) -> WorkspaceValidationResult:
        for r in self._ROOTS:
            if path == r.path or path.startswith(r.path + "\\"):
                return WorkspaceValidationResult(
                    valid=True,
                    path=path,
                    root_path=r.path,
                    status="ready",
                    reason="Demo workspace ready.",
                )
        return WorkspaceValidationResult(
            valid=False,
            path=path,
            status="access_denied",
            reason="Path is outside demo approved roots.",
        )


class MockActivityAdapter:
    """Deterministic fixture activity adapter."""

    mode: AdapterMode = AdapterMode.MOCK

    _EXECUTIONS = (
        ExecutionPresentationDTO(
            execution_id="demo-exec-0",
            capability_id="filesystem.read_file",
            state=ExecutionState.COMPLETED,
            current_operation="Read README.md (Demo)",
            completed_steps=1,
            total_steps=1,
            elapsed_ms=18.5,
            result_summary="Summarized README.md",
            outcome=OutcomeCategory.COMPLETED,
            source_mode=AdapterMode.MOCK,
            created_at_iso="2026-12-13T10:00:00Z",
        ),
    )

    def list_executions(
        self, filter_state: str | None = None
    ) -> list[ExecutionPresentationDTO]:
        if not filter_state:
            return list(self._EXECUTIONS)
        return [e for e in self._EXECUTIONS if e.state.value == filter_state]

    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]:
        if execution_id != "demo-exec-0":
            return []
        return [
            TimelineStepDTO(
                step_id="step-1",
                label="Checking folder access",
                status="COMPLETED",
                detail="Verified demo workspace root",
                duration_ms=2.1,
            ),
            TimelineStepDTO(
                step_id="step-2",
                label="Reading README.md",
                status="COMPLETED",
                detail="1,240 bytes read (DEMO MODE)",
                duration_ms=16.4,
            ),
        ]


class MockArtifactAdapter:
    """Deterministic fixture artifact adapter."""

    mode: AdapterMode = AdapterMode.MOCK

    _ARTIFACTS = (
        ArtifactPresentationDTO(
            artifact_id="demo-art-1",
            name="README_summary.md",
            artifact_type="TEXT_SUMMARY",
            size_bytes=342,
            created_at_iso="2026-12-13T10:00:01Z",
            summary="Demo summary artifact",
            originating_execution_id="demo-exec-0",
        ),
    )

    def list_artifacts(self) -> list[ArtifactPresentationDTO]:
        return list(self._ARTIFACTS)

    def get_artifact_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None:
        if artifact_id != "demo-art-1":
            return None
        return ArtifactPreviewDTO(
            artifact_id="demo-art-1",
            name="README_summary.md",
            content_preview="# Demo Summary\n\nThis is a deterministic DEMO MODE artifact preview.",
            truncated=False,
            mime_hint="text/markdown",
        )

    def authorize_artifact_path(self, artifact_id: str) -> ArtifactActionResult:
        return ArtifactActionResult(
            allowed=False,
            status="unavailable",
            reason="Demo artifact has no real file on disk.",
        )


class MockAutomationAdapter:
    """Deterministic fixture automation adapter (still marked COMING_LATER)."""

    mode: AdapterMode = AdapterMode.MOCK

    def list_recipes(self) -> list[AutomationRecipeDTO]:
        return [
            AutomationRecipeDTO(
                recipe_id="demo-recipe-1",
                name="Morning Folder Digest (Demo)",
                description="Preview of Phase 5 scheduled summary recipes.",
                trigger_summary="Manual / Scheduled (Phase 5)",
                readiness=ReadinessState.COMING_LATER,
                unavailable_reason="Automations arrive in Phase 5.",
            )
        ]

    def unavailable_reason(self) -> str | None:
        return "DEMO MODE preview — Automations arrive in Phase 5."


class MockSearchAdapter:
    """Deterministic fixture search adapter for DEMO MODE."""

    mode: AdapterMode = AdapterMode.MOCK

    def supported_sources(self) -> tuple[str, ...]:
        return ("conversations", "activity", "artifacts", "capabilities")

    def unavailable_sources(self) -> dict[str, str]:
        return {
            "workspace_files": "Workspace file-content indexing is not implemented in this milestone."
        }

    def search(self, request: GlobalSearchRequest) -> GlobalSearchResponseDTO:
        q = (request.query or "").strip().lower()
        if not q:
            return GlobalSearchResponseDTO(
                query="",
                results=[],
                source_errors={},
                unavailable_sources=self.unavailable_sources(),
                total_count=0,
            )
        allowed = set(request.source_types) if request.source_types else set(self.supported_sources())
        candidates: list[GlobalSearchResultDTO] = []
        if "artifacts" in allowed and ("readme" in q or "demo" in q or "summary" in q):
            candidates.append(
                GlobalSearchResultDTO(
                    result_id="art:demo-art-1",
                    source_type="artifacts",
                    title="README_summary.md",
                    excerpt="Demo summary artifact",
                    timestamp_iso="2026-12-13T10:00:01Z",
                    resource_id="demo-art-1",
                    subtitle="TEXT_SUMMARY · 342 B",
                )
            )
        return GlobalSearchResponseDTO(
            query=request.query.strip(),
            results=candidates[: request.limit],
            source_errors={},
            unavailable_sources=self.unavailable_sources(),
            total_count=len(candidates),
        )
