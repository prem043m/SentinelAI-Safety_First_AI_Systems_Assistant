"""Explicit adapter bundle and factory for MOCK vs LIVE GUI modes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.gui.adapters.ports import (
    ActivityAdapter,
    AdapterMode,
    ApprovalAdapter,
    ArtifactAdapter,
    AutomationAdapter,
    CapabilityAdapter,
    ExecutionAdapter,
    SearchAdapter,
    WorkspaceAdapter,
)
from app.registry.store import ManifestRegistry

if TYPE_CHECKING:
    from app.gui.controllers.gui_controller import GuiController


@dataclass(frozen=True, slots=True)
class AdapterBundle:
    """Cohesive set of presentation adapters for one explicit GUI mode."""

    mode: AdapterMode
    capabilities: CapabilityAdapter
    execution: ExecutionAdapter
    approval: ApprovalAdapter
    workspace: WorkspaceAdapter
    activity: ActivityAdapter
    artifacts: ArtifactAdapter
    automations: AutomationAdapter
    search: SearchAdapter | None = None

    @property
    def is_demo_mode(self) -> bool:
        return self.mode == AdapterMode.MOCK

    def dispose(self) -> None:
        """Release any adapter signal connections or resources."""
        dispose_fn = getattr(self.execution, "dispose", None)
        if callable(dispose_fn):
            dispose_fn()


def create_adapter_bundle(
    mode: AdapterMode = AdapterMode.LIVE,
    gui_controller: GuiController | None = None,
    manifest_registry: ManifestRegistry | None = None,
) -> AdapterBundle:
    """Create an explicit MOCK or LIVE AdapterBundle.

    LIVE mode never silently falls back to MOCK.
    """
    if mode == AdapterMode.MOCK:
        from app.gui.adapters.mock import (
            MockActivityAdapter,
            MockApprovalAdapter,
            MockArtifactAdapter,
            MockAutomationAdapter,
            MockCapabilityAdapter,
            MockExecutionAdapter,
            MockSearchAdapter,
            MockWorkspaceAdapter,
        )

        return AdapterBundle(
            mode=AdapterMode.MOCK,
            capabilities=MockCapabilityAdapter(),
            execution=MockExecutionAdapter(),
            approval=MockApprovalAdapter(),
            workspace=MockWorkspaceAdapter(),
            activity=MockActivityAdapter(),
            artifacts=MockArtifactAdapter(),
            automations=MockAutomationAdapter(),
            search=MockSearchAdapter(),
        )

    if mode == AdapterMode.LIVE:
        from app.gui.adapters.live import (
            LiveActivityAdapter,
            LiveApprovalAdapter,
            LiveArtifactAdapter,
            LiveCapabilityAdapter,
            LiveExecutionAdapter,
            LiveSearchAdapter,
            LiveWorkspaceAdapter,
        )
        from app.gui.adapters.unavailable import UnavailableAutomationAdapter
        from app.gui.controllers.gui_controller import GuiController as _GuiController

        ctrl = gui_controller if gui_controller is not None else _GuiController()
        caps_adapter = LiveCapabilityAdapter(registry=manifest_registry)
        return AdapterBundle(
            mode=AdapterMode.LIVE,
            capabilities=caps_adapter,
            execution=LiveExecutionAdapter(ctrl),
            approval=LiveApprovalAdapter(ctrl),
            workspace=LiveWorkspaceAdapter(ctrl.controller.authority, gui_controller=ctrl),
            activity=LiveActivityAdapter(ctrl),
            artifacts=LiveArtifactAdapter(ctrl),
            automations=UnavailableAutomationAdapter(),
            search=LiveSearchAdapter(ctrl, capability_adapter=caps_adapter),
        )

    raise ValueError(f"Unsupported bundle mode: {mode!r}. Choose MOCK or LIVE.")
