"""ShellViewModel managing navigation, inspector state, and adapter mode."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.gui.adapters.registry import AdapterBundle
from app.gui.state import ViewMode
from app.gui.viewmodels.base import BaseViewModel


class ShellViewModel(BaseViewModel):
    """Coordinates top-level shell state (active view, inspector, DEMO MODE)."""

    view_changed = Signal(ViewMode)
    inspector_toggled = Signal(bool)
    inspector_width_changed = Signal(int)

    def __init__(
        self,
        adapters: AdapterBundle,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(is_demo_mode=adapters.is_demo_mode, parent=parent)
        self._adapters = adapters
        self._active_view = ViewMode.CHAT
        self._inspector_visible = True
        self._inspector_width = 320

    @property
    def active_view(self) -> ViewMode:
        return self._active_view

    @property
    def inspector_visible(self) -> bool:
        return self._inspector_visible

    @property
    def inspector_width(self) -> int:
        return self._inspector_width

    def set_active_view(self, view: ViewMode) -> None:
        if self._active_view != view:
            self._active_view = view
            self.view_changed.emit(view)

    def toggle_inspector(self) -> bool:
        self._inspector_visible = not self._inspector_visible
        self.inspector_toggled.emit(self._inspector_visible)
        return self._inspector_visible

    def set_inspector_width(self, width: int) -> None:
        clamped = max(240, min(520, int(width)))
        if self._inspector_width != clamped:
            self._inspector_width = clamped
            self.inspector_width_changed.emit(clamped)
