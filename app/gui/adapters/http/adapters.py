"""HTTP presentation adapters delegating to HttpBackendClient (/api/v1)."""

from __future__ import annotations

from typing import Callable, Sequence

from app.gui.adapters.http.client import HttpBackendClient, HttpBackendError
from app.gui.adapters.ports import (
    AdapterMode,
    ApprovalAck,
    ApprovalPresentationDTO,
    ApprovedRootPresentationDTO,
    ArtifactActionResult,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
    CapabilityPresentationDTO,
    CommandPresentationDTO,
    ExecutionEventDTO,
    ExecutionPresentationDTO,
    FileNodePresentationDTO,
    ReadinessState,
    SubmissionResult,
    SubscriptionHandle,
    TimelineStepDTO,
    UIErrorDTO,
    WorkspacePresentationDTO,
    WorkspaceValidationResult,
)
from app.gui.contracts.models import ApprovalDecisionEnum
from app.gui.icons import IconName
from app.gui.state import ExecutionState


class _NoopSubscription:
    def __init__(self, on_unsubscribe: Callable[[], None]) -> None:
        self._on_unsubscribe = on_unsubscribe
        self._active = True

    def unsubscribe(self) -> None:
        if self._active:
            self._active = False
            self._on_unsubscribe()


class HttpExecutionAdapter:
    """ExecutionAdapter backed by HttpBackendClient."""

    mode = AdapterMode.LIVE

    def __init__(self, client: HttpBackendClient) -> None:
        self._client = client
        self._subscribers: dict[str, Callable[[ExecutionEventDTO], None]] = {}

    def submit(self, request_text: str, workspace_id: str | None = None) -> SubmissionResult:
        try:
            resp = self._client.submit_chat(request_text, workspace_id=workspace_id)
            return SubmissionResult(accepted=True, execution_id=resp.execution_id)
        except HttpBackendError as exc:
            return SubmissionResult(accepted=False, error=exc.error)

    def cancel(self, execution_id: str):
        from app.gui.adapters.ports import CancelResult

        try:
            self._client.cancel_execution(execution_id)
            return CancelResult(requested=True, confirmed=True)
        except HttpBackendError as exc:
            return CancelResult(requested=False, confirmed=False, reason=exc.error.message)

    def subscribe(self, execution_id: str, callback: Callable[[ExecutionEventDTO], None]) -> SubscriptionHandle:
        self._subscribers[execution_id] = callback
        return _NoopSubscription(lambda: self._subscribers.pop(execution_id, None))


class HttpApprovalAdapter:
    """ApprovalAdapter forwarding decisions to /api/v1/approvals/{id}/decision."""

    mode = AdapterMode.LIVE

    def __init__(self, client: HttpBackendClient) -> None:
        self._client = client

    def submit_decision(
        self,
        approval_reference: str,
        decision: str,
        *,
        comment: str | None = None,
    ) -> ApprovalAck:
        try:
            enum_dec = (
                ApprovalDecisionEnum.APPROVE
                if decision.strip().lower() in ("approve", "approved", "yes")
                else ApprovalDecisionEnum.DENY
            )
            self._client.submit_approval(approval_reference, enum_dec, comment=comment)
            return ApprovalAck(accepted=True)
        except HttpBackendError as exc:
            return ApprovalAck(accepted=False, error=exc.error)


class HttpCapabilityAdapter:
    """CapabilityAdapter backed by /api/v1/capabilities."""

    mode = AdapterMode.LIVE

    def __init__(self, client: HttpBackendClient) -> None:
        self._client = client

    def list_capabilities(self) -> list[CapabilityPresentationDTO]:
        caps = self._client.list_capabilities()
        return [
            CapabilityPresentationDTO(
                capability_id=c.capability_id,
                display_name=c.display_name,
                description=c.description,
                icon_name=IconName.CAPABILITIES,
                category=c.category,
                readiness=ReadinessState(c.readiness),
                unavailable_reason=c.restrictions,
                slash_command=c.slash_command,
                risk_level=c.risk_level,
                requires_confirmation=c.requires_confirmation,
            )
            for c in caps
        ]

    def get_capability(self, capability_id: str) -> CapabilityPresentationDTO | None:
        for cap in self.list_capabilities():
            if cap.capability_id == capability_id:
                return cap
    def authorize_artifact_path(self, artifact_id: str) -> ArtifactActionResult:
        return ArtifactActionResult(
            allowed=False,
            status="unavailable",
            reason="Direct file reveal is not supported in HTTP mode.",
        )

    def list_commands(self) -> list[CommandPresentationDTO]:
        return [
            CommandPresentationDTO(
                command=c.command,
                description=c.description,
                capability_id=c.capability_id,
                usage=c.usage,
                aliases=tuple(c.aliases),
                readiness=ReadinessState(c.readiness),
                unavailable_reason=c.unavailable_reason,
                requires_confirmation=c.requires_confirmation,
            )
            for c in self._client.list_commands()
        ]


class HttpWorkspaceAdapter:
    """WorkspaceAdapter backed by /api/v1/workspaces."""

    mode = AdapterMode.LIVE

    def __init__(self, client: HttpBackendClient) -> None:
        self._client = client

    def get_approved_roots(self) -> list[ApprovedRootPresentationDTO]:
        return [
            ApprovedRootPresentationDTO(
                path=w.root_path,
                readable=w.readable,
                writable=w.writable,
                deletable=w.deletable,
            )
            for w in self._client.list_workspaces()
        ]

    def list_workspaces(self) -> list[WorkspacePresentationDTO]:
        result: list[WorkspacePresentationDTO] = []
        for w in self._client.list_workspaces():
            perms = ["Read"]
            if w.writable:
                perms.append("Write")
            if w.deletable:
                perms.append("Delete")
            result.append(
                WorkspacePresentationDTO(
                    workspace_id=w.workspace_id,
                    name=w.name,
                    root_path=w.root_path,
                    access_summary=" / ".join(perms),
                    is_active=w.is_active,
                )
            )
        return result

    def list_directory(self, path: str) -> list[FileNodePresentationDTO]:
        return []

    def validate_workspace_path(self, path: str) -> WorkspaceValidationResult:
        for w in self._client.list_workspaces():
            if path == w.root_path:
                return WorkspaceValidationResult(
                    valid=True,
                    path=path,
                    root_path=w.root_path,
                    status="ready",
                    reason="Workspace ready.",
                )
        return WorkspaceValidationResult(
            valid=False,
            path=path,
            status="unavailable",
            reason="Remote directory validation is not supported in HTTP mode.",
        )


class HttpActivityAdapter:
    """ActivityAdapter stub for HTTP mode."""

    mode = AdapterMode.LIVE

    def list_executions(self, *, filter_state: str | None = None) -> list[ExecutionPresentationDTO]:
        return []

    def get_timeline(self, execution_id: str) -> list[TimelineStepDTO]:
        return []


class HttpArtifactAdapter:
    """ArtifactAdapter backed by /api/v1/artifacts."""

    mode = AdapterMode.LIVE

    def __init__(self, client: HttpBackendClient) -> None:
        self._client = client

    def list_artifacts(self) -> list[ArtifactPresentationDTO]:
        return [
            ArtifactPresentationDTO(
                artifact_id=a.artifact_id,
                name=a.name,
                artifact_type=a.artifact_type,
                created_at_iso=a.created_at,
                size_bytes=a.size_bytes,
                preview=a.preview,
            )
            for a in self._client.list_artifacts()
        ]

    def get_preview(self, artifact_id: str) -> ArtifactPreviewDTO | None:
        for a in self._client.list_artifacts():
            if a.artifact_id == artifact_id:
                return ArtifactPreviewDTO(
                    artifact_id=a.artifact_id,
                    name=a.name,
                    artifact_type=a.artifact_type,
                    content=a.content or a.preview,
                    size_bytes=a.size_bytes,
                )
        return None

    def authorize_artifact_path(self, artifact_id: str) -> ArtifactActionResult:
        return ArtifactActionResult(
            allowed=False,
            status="unavailable",
            reason="Direct file reveal is not supported in HTTP mode.",
        )
