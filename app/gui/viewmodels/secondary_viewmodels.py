"""ViewModels for Workspace, Activity, Artifacts, and Automations screens."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.gui.adapters.ports import (
    ActivityAdapter,
    AdapterMode,
    ApprovedRootPresentationDTO,
    ArtifactAdapter,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
    AutomationAdapter,
    AutomationRecipeDTO,
    ExecutionPresentationDTO,
    FileNodePresentationDTO,
    TimelineStepDTO,
    WorkspaceAdapter,
    WorkspacePresentationDTO,
)
from app.gui.viewmodels.base import BaseViewModel


class WorkspaceViewModel(BaseViewModel):
    """Presentation ViewModel for Archon-scoped workspace and file browsing."""

    roots_loaded = Signal(list)
    directory_loaded = Signal(list)

    def __init__(
        self,
        adapter: WorkspaceAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._roots: list[ApprovedRootPresentationDTO] = []
        self._workspaces: list[WorkspacePresentationDTO] = []
        self._nodes: list[FileNodePresentationDTO] = []

    @property
    def roots(self) -> list[ApprovedRootPresentationDTO]:
        return list(self._roots)

    @property
    def workspaces(self) -> list[WorkspacePresentationDTO]:
        return list(self._workspaces)

    @property
    def nodes(self) -> list[FileNodePresentationDTO]:
        return list(self._nodes)

    def refresh_roots(self) -> list[ApprovedRootPresentationDTO]:
        self._roots = self._adapter.get_approved_roots()
        self._workspaces = self._adapter.list_workspaces()
        self.roots_loaded.emit(self._roots)
        return list(self._roots)

    def load_directory_async(self, path: str) -> None:
        """Load directory entries off the GUI thread via managed AdapterWorker."""

        def _on_ok(nodes: list[FileNodePresentationDTO]) -> None:
            self._nodes = nodes
            self.directory_loaded.emit(nodes)

        self._run_worker(
            lambda: self._adapter.list_directory(path),
            on_success=_on_ok,
            error_code="WORKSPACE_ACCESS_ERROR",
        )


class ActivityViewModel(BaseViewModel):
    """Presentation ViewModel for execution history and step timelines."""

    executions_loaded = Signal(list)
    timeline_loaded = Signal(list)

    def __init__(
        self,
        adapter: ActivityAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._executions: list[ExecutionPresentationDTO] = []
        self._timeline: list[TimelineStepDTO] = []

    def refresh(self, filter_state: str | None = None) -> list[ExecutionPresentationDTO]:
        self._executions = self._adapter.list_executions(filter_state=filter_state)
        self.executions_loaded.emit(self._executions)
        return list(self._executions)

    def select_execution(self, execution_id: str) -> list[TimelineStepDTO]:
        self._timeline = self._adapter.get_timeline(execution_id)
        self.timeline_loaded.emit(self._timeline)
        return list(self._timeline)


class ArtifactsViewModel(BaseViewModel):
    """Presentation ViewModel for session artifacts and previews."""

    artifacts_loaded = Signal(list)
    preview_loaded = Signal(object)

    def __init__(
        self,
        adapter: ArtifactAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._artifacts: list[ArtifactPresentationDTO] = []
        self._preview: ArtifactPreviewDTO | None = None

    def refresh(self) -> list[ArtifactPresentationDTO]:
        self._artifacts = self._adapter.list_artifacts()
        self.artifacts_loaded.emit(self._artifacts)
        return list(self._artifacts)

    def select_artifact(self, artifact_id: str) -> ArtifactPreviewDTO | None:
        self._preview = self._adapter.get_artifact_preview(artifact_id)
        self.preview_loaded.emit(self._preview)
        return self._preview


class AutomationsViewModel(BaseViewModel):
    """Presentation ViewModel for Phase 5 Automations (honest UNAVAILABLE state)."""

    recipes_loaded = Signal(list)

    def __init__(
        self,
        adapter: AutomationAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._recipes: list[AutomationRecipeDTO] = []

    @property
    def is_unavailable(self) -> bool:
        return self._adapter.mode == AdapterMode.UNAVAILABLE

    @property
    def unavailable_reason(self) -> str | None:
        return self._adapter.unavailable_reason()

    def refresh(self) -> list[AutomationRecipeDTO]:
        self._recipes = self._adapter.list_recipes()
        self.recipes_loaded.emit(self._recipes)
        return list(self._recipes)
