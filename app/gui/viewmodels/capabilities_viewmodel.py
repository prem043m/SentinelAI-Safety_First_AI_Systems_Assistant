"""CapabilitiesViewModel for searching and filtering ManifestRegistry capabilities."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.gui.adapters.ports import (
    AdapterMode,
    CapabilityAdapter,
    CapabilityPresentationDTO,
    ReadinessState,
)
from app.gui.viewmodels.base import BaseViewModel


class CapabilitiesViewModel(BaseViewModel):
    """Presentation ViewModel for discovering and filtering capabilities."""

    capabilities_updated = Signal(list)

    def __init__(
        self,
        adapter: CapabilityAdapter,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=(adapter.mode == AdapterMode.MOCK), parent=parent)
        self._adapter = adapter
        self._all_items: list[CapabilityPresentationDTO] = []
        self._filtered_items: list[CapabilityPresentationDTO] = []
        self._search_query = ""
        self._category_filter: str | None = None
        self._readiness_filter: ReadinessState | None = None

    @property
    def items(self) -> list[CapabilityPresentationDTO]:
        return list(self._filtered_items)

    def refresh(self) -> list[CapabilityPresentationDTO]:
        self._all_items = self._adapter.list_capabilities()
        return self._apply_filters()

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

    def _apply_filters(self) -> list[CapabilityPresentationDTO]:
        filtered: list[CapabilityPresentationDTO] = []
        for item in self._all_items:
            if self._category_filter and item.category != self._category_filter:
                continue
            if self._readiness_filter and item.readiness != self._readiness_filter:
                continue
            if self._search_query:
                haystack = f"{item.display_name} {item.description} {item.slash_command or ''}".lower()
                if self._search_query not in haystack:
                    continue
            filtered.append(item)
        self._filtered_items = filtered
        self.capabilities_updated.emit(filtered)
        return list(filtered)
