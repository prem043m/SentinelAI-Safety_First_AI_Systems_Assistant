"""Workspace file browser screen scoped strictly to Archon-approved roots."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.gui.adapters.ports import ApprovedRootPresentationDTO, FileNodePresentationDTO, WorkspaceAdapter
from app.gui.components import EmptyStateWidget, SentinelBadge, SentinelButton, SentinelCard
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


class WorkspaceView(QWidget):
    """Archon-scoped workspace root selector and directory listing view."""

    configure_roots_requested = Signal()

    def __init__(self, adapter: WorkspaceAdapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._roots: list[ApprovedRootPresentationDTO] = []
        self._init_ui()
        self.refresh()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        root.setSpacing(Spacing.MD)

        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.MD)
        title = QLabel("Workspace Explorer", self)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        hdr.addWidget(title)
        hdr.addStretch(1)

        self.root_combo = QComboBox(self)
        self.root_combo.setMinimumWidth(260)
        self.root_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 5px 10px; }}"
        )
        self.root_combo.currentIndexChanged.connect(self._on_root_changed)
        hdr.addWidget(self.root_combo)

        refresh_btn = SentinelButton("Refresh", variant="secondary", icon_name=IconName.REFRESH, parent=self)
        refresh_btn.clicked.connect(self.refresh)
        hdr.addWidget(refresh_btn)
        root.addLayout(hdr)

        self.active_exec_card = SentinelCard("Active Execution Context", "", parent=self)
        self.active_exec_card.setVisible(False)
        exec_row = QHBoxLayout()
        exec_row.setContentsMargins(0, 0, 0, 0)
        exec_row.setSpacing(8)
        self.active_exec_lbl = QLabel("", self.active_exec_card)
        self.active_exec_lbl.setWordWrap(True)
        self.active_exec_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        self.active_exec_badge = SentinelBadge("IDLE", tone="neutral", parent=self.active_exec_card)
        exec_row.addWidget(self.active_exec_lbl, 1)
        exec_row.addWidget(self.active_exec_badge)
        self.active_exec_card.body_layout().addLayout(exec_row)
        root.addWidget(self.active_exec_card)

        self.empty_state = EmptyStateWidget(
            "No Approved Workspace Roots",
            "Add a folder in Settings to browse files safely under Archon enforcement.",
            icon_name=IconName.FOLDER,
            action_label="Open Settings",
            parent=self,
        )
        self.empty_state.action_triggered.connect(self.configure_roots_requested.emit)
        root.addWidget(self.empty_state)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._list_container = QWidget()
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(Spacing.SM)
        self._list_layout.addStretch(1)
        self.scroll.setWidget(self._list_container)
        root.addWidget(self.scroll, 1)

    def update_execution_context(self, record: object | None) -> None:
        """Reflect the authoritative active/recent ExecutionLifecycleRecord."""
        if record is None:
            self.active_exec_card.setVisible(False)
            return
        exec_id = getattr(record, "execution_id", "")
        intent = getattr(record, "intent", "") or "execution"
        state = getattr(record, "state", None)
        state_val = state.value if hasattr(state, "value") else str(state or "IDLE")
        risk = getattr(record, "risk_level", "LOW")
        self.active_exec_lbl.setText(f"{exec_id} · {intent} · Risk: {risk}")
        self.active_exec_badge.setText(state_val)
        self.active_exec_card.setVisible(True)

    def refresh(self) -> None:
        self._roots = self._adapter.get_approved_roots()
        self.root_combo.blockSignals(True)
        self.root_combo.clear()
        for r in self._roots:
            self.root_combo.addItem(r.path, r.path)
        self.root_combo.blockSignals(False)

        has_roots = bool(self._roots)
        self.empty_state.setVisible(not has_roots)
        self.scroll.setVisible(has_roots)
        self.root_combo.setEnabled(has_roots)
        if has_roots:
            self._load_directory(self._roots[0].path)

    def _on_root_changed(self, idx: int) -> None:
        path = self.root_combo.itemData(idx)
        if path:
            self._load_directory(str(path))

    def _load_directory(self, path: str) -> None:
        while self._list_layout.count() > 1:
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        try:
            entries: list[FileNodePresentationDTO] = self._adapter.list_directory(path)
        except Exception as exc:
            err_card = SentinelCard("Directory Unavailable", str(exc), parent=self._list_container)
            self._list_layout.insertWidget(0, err_card)
            return

        if not entries:
            lbl = QLabel("This approved directory is empty.", self._list_container)
            lbl.setStyleSheet(f"color: {ColorTokens.TEXT_MUTED}; background: transparent; border: none;")
            self._list_layout.insertWidget(0, lbl)
            return

        for node in entries:
            row = SentinelCard(parent=self._list_container)
            h = QHBoxLayout()
            h.setSpacing(Spacing.SM)
            name_lbl = QLabel(f"{'[DIR] ' if node.is_dir else ''}{node.name}", row)
            name_lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_PRIMARY}; font-weight: 600; background: transparent; border: none;"
            )
            h.addWidget(name_lbl, 1)
            if not node.is_dir:
                size_lbl = QLabel(f"{node.size_bytes:,} B", row)
                size_lbl.setStyleSheet(
                    f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
                    f"background: transparent; border: none;"
                )
                h.addWidget(size_lbl)
            h.addWidget(SentinelBadge("DIR" if node.is_dir else "FILE", tone="info" if node.is_dir else "neutral", parent=row))
            row.body_layout().addLayout(h)
            self._list_layout.insertWidget(self._list_layout.count() - 1, row)
