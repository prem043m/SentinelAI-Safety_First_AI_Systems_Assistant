"""CapabilitiesViewModel for searching, filtering, and inspecting capabilities and commands."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.gui.adapters.ports import (
    AdapterMode,
    CapabilityAdapter,
    CapabilityPresentationDTO,
    CommandPresentationDTO,
    ReadinessState,
    UIErrorDTO,
)
from app.gui.viewmodels.base import BaseViewModel


class CapabilitiesViewModel(BaseViewModel):
    """Presentation ViewModel for discovering, filtering, and inspecting capabilities."""

    capabilities_updated = Signal(list)
    selection_changed = Signal(object)  # CapabilityPresentationDTO | None

    def __init__(
        self,
        adapter: CapabilityAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._all_items: list[CapabilityPresentationDTO] = []
        self._filtered_items: list[CapabilityPresentationDTO] = []
        self._selected: CapabilityPresentationDTO | None = None
        self._search_query = ""
        self._category_filter: str | None = None
        self._readiness_filter: ReadinessState | None = None

    @property
    def items(self) -> list[CapabilityPresentationDTO]:
        return list(self._filtered_items)

    @property
    def total_count(self) -> int:
        return len(self._all_items)

    @property
    def available_count(self) -> int:
        return sum(1 for item in self._all_items if item.readiness == ReadinessState.AVAILABLE)

    @property
    def categories(self) -> list[str]:
        seen: list[str] = []
        for item in self._all_items:
            if item.category and item.category not in seen:
                seen.append(item.category)
        return seen

    @property
    def selected_capability(self) -> CapabilityPresentationDTO | None:
        return self._selected

    def refresh(self) -> list[CapabilityPresentationDTO]:
        self._set_loading(True)
        try:
            items = self._adapter.list_capabilities()
            self._all_items = list(items)
            self._set_error(None)
            return self._apply_filters()
        except Exception as exc:
            self._set_error(
                UIErrorDTO(
                    code="CAPABILITY_LOAD_ERROR",
                    title="Unable to load capabilities",
                    message=str(exc) or "Capability registry is currently unavailable.",
                    recoverable=True,
                    action_label="Retry",
                )
            )
            return list(self._filtered_items)
        finally:
            self._set_loading(False)

    def set_filters(
        self,
        *,
        search_query: str | None = None,
        category: str | None = None,
        readiness: ReadinessState | None = None,
    ) -> list[CapabilityPresentationDTO]:
        if search_query is not None:
            self._search_query = search_query.strip().lower()
        self._category_filter = category
        self._readiness_filter = readiness
        return self._apply_filters()

    def clear_filters(self) -> list[CapabilityPresentationDTO]:
        self._search_query = ""
        self._category_filter = None
        self._readiness_filter = None
        return self._apply_filters()

    def select_capability(self, capability_id: str | None) -> CapabilityPresentationDTO | None:
        if not capability_id:
            self._selected = None
            self.selection_changed.emit(None)
            return None
        for item in self._all_items:
            if item.capability_id == capability_id:
                self._selected = item
                self.selection_changed.emit(item)
                return item
        self._selected = self._adapter.get_capability(capability_id)
        self.selection_changed.emit(self._selected)
        return self._selected

    def list_commands(self) -> list[CommandPresentationDTO]:
        try:
            return list(self._adapter.list_commands())
        except Exception:
            return []

    def _apply_filters(self) -> list[CapabilityPresentationDTO]:
        filtered: list[CapabilityPresentationDTO] = []
        for item in self._all_items:
            if self._category_filter and item.category != self._category_filter:
                continue
            if self._readiness_filter and item.readiness != self._readiness_filter:
                continue
            if self._search_query:
                aliases = " ".join(item.aliases)
                haystack = (
                    f"{item.display_name} {item.description} {item.category} "
                    f"{item.slash_command or ''} {aliases}"
                ).lower()
                if self._search_query not in haystack:
                    continue
            filtered.append(item)
        self._filtered_items = filtered
        self.capabilities_updated.emit(filtered)
        return list(filtered)
