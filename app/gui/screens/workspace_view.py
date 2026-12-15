"""Workspace Explorer screen scoped strictly to Archon-approved roots."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.gui.adapters.ports import (
    ApprovedRootPresentationDTO,
    FileNodePresentationDTO,
    WorkspaceAdapter,
    WorkspaceValidationResult,
)
from app.gui.components import EmptyStateWidget, SentinelBadge, SentinelButton, SentinelCard
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


def _format_size(size_bytes: int | None) -> str:
    if size_bytes is None:
        return "—"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _format_mtime(ts: float | None) -> str:
    if ts is None:
        return "—"
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "—"


def _norm_path(path: str) -> str:
    return path.rstrip("\\/").lower()


class _ElidedLabel(QLabel):
    """Single-line label that elides long paths without inflating layout minimum width."""

    def minimumSizeHint(self) -> QSize:
        return QSize(100, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(min(360, super().sizeHint().width()), super().sizeHint().height())

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        elided = self.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, max(0, self.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), int(self.alignment() | Qt.AlignVCenter), elided)


class _CompactWrapLabel(QLabel):
    """Word-wrapping label whose minimumSizeHint never balloons on long unbroken paths."""

    def minimumSizeHint(self) -> QSize:
        return QSize(120, super().minimumSizeHint().height())


class WorkspaceView(QWidget):
    """Archon-scoped workspace browser, breadcrumb navigator, and active-workspace selector."""

    configure_roots_requested = Signal()
    workspace_activated = Signal(str)

    def __init__(
        self,
        adapter: WorkspaceAdapter,
        controller: Any | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._controller = controller
        self._roots: list[ApprovedRootPresentationDTO] = []
        self._current_root: str = ""
        self._current_path: str = ""
        self._entries: list[FileNodePresentationDTO] = []
        self._sort_descending: bool = False
        self._active_ws_path: str = ""
        self._active_ws_status: str = "no_workspace"
        self._init_ui()
        self.refresh()

    # ── UI Construction ─────────────────────────────────────────────

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.XL, Spacing.LG, Spacing.XL, Spacing.LG)
        root.setSpacing(Spacing.MD)

        # A. Header (2-row responsive header so actions never overlap on narrow windows)
        hdr_wrap = QVBoxLayout()
        hdr_wrap.setSpacing(Spacing.XS)

        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Workspace Explorer", self)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title)

        self.active_ws_lbl = _ElidedLabel("No active workspace selected", self)
        self.active_ws_lbl.setMinimumWidth(100)
        self.active_ws_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        title_col.addWidget(self.active_ws_lbl)
        hdr.addLayout(title_col, 1)

        self.status_badge = SentinelBadge("NO WORKSPACE", tone="neutral", parent=self)
        hdr.addWidget(self.status_badge)
        hdr_wrap.addLayout(hdr)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(Spacing.SM)
        self.set_active_btn = SentinelButton(
            "Set Active",
            variant="primary",
            icon_name=IconName.CHECK,
            parent=self,
        )
        self.set_active_btn.clicked.connect(self._activate_current_directory)
        hdr_actions.addWidget(self.set_active_btn)

        self.refresh_btn = SentinelButton(
            "Refresh",
            variant="secondary",
            icon_name=IconName.REFRESH,
            parent=self,
        )
        self.refresh_btn.clicked.connect(self.refresh)
        hdr_actions.addWidget(self.refresh_btn)

        self.manage_roots_btn = SentinelButton(
            "Manage Roots",
            variant="ghost",
            icon_name=IconName.SETTINGS,
            parent=self,
        )
        self.manage_roots_btn.clicked.connect(self.configure_roots_requested.emit)
        hdr_actions.addWidget(self.manage_roots_btn)
        hdr_actions.addStretch(1)
        hdr_wrap.addLayout(hdr_actions)
        root.addLayout(hdr_wrap)

        # Active Execution Context banner (shown when L6 execution is active)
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

        # No-roots empty state
        self.empty_state = EmptyStateWidget(
            "No Approved Workspace Roots",
            "Add an approved folder in Settings to browse files and set an active workspace under Archon enforcement.",
            icon_name=IconName.FOLDER,
            action_label="Open Settings",
            parent=self,
        )
        self.empty_state.action_triggered.connect(self.configure_roots_requested.emit)
        root.addWidget(self.empty_state)

        # Main workspace body (B: Navigation + Listing | C: Context / Details)
        self.body_widget = QWidget(self)
        body_layout = QVBoxLayout(self.body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(Spacing.SM)

        # Navigation & Root Toolbar
        nav_frame = QFrame(self.body_widget)
        nav_frame.setStyleSheet(
            f"QFrame {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )
        nav_v = QVBoxLayout(nav_frame)
        nav_v.setContentsMargins(Spacing.MD, Spacing.SM, Spacing.MD, Spacing.SM)
        nav_v.setSpacing(Spacing.SM)

        top_nav = QHBoxLayout()
        top_nav.setSpacing(Spacing.SM)
        root_lbl = QLabel("Approved Root:", nav_frame)
        root_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        top_nav.addWidget(root_lbl)

        self.root_combo = QComboBox(nav_frame)
        self.root_combo.setMinimumWidth(100)
        self.root_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.root_combo.setMinimumContentsLength(10)
        self.root_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 4px 10px; }}"
        )
        self.root_combo.currentIndexChanged.connect(self._on_root_changed)
        top_nav.addWidget(self.root_combo, 1)

        self.up_btn = SentinelButton("Up", variant="secondary", parent=nav_frame)
        self.up_btn.clicked.connect(self.navigate_up)
        top_nav.addWidget(self.up_btn)

        self.root_btn = SentinelButton("Root", variant="secondary", parent=nav_frame)
        self.root_btn.clicked.connect(self.navigate_to_root)
        top_nav.addWidget(self.root_btn)

        self.go_active_btn = SentinelButton("Active", variant="ghost", parent=nav_frame)
        self.go_active_btn.clicked.connect(self.navigate_to_active_workspace)
        top_nav.addWidget(self.go_active_btn)
        nav_v.addLayout(top_nav)

        # Breadcrumbs & Sort Row
        sub_nav = QHBoxLayout()
        sub_nav.setSpacing(Spacing.SM)
        self.breadcrumbs_widget = QWidget(nav_frame)
        self.breadcrumbs_widget.setStyleSheet("background: transparent; border: none;")
        self.breadcrumbs_layout = QHBoxLayout(self.breadcrumbs_widget)
        self.breadcrumbs_layout.setContentsMargins(0, 0, 0, 0)
        self.breadcrumbs_layout.setSpacing(4)
        self.breadcrumbs_layout.addStretch(1)
        sub_nav.addWidget(self.breadcrumbs_widget, 1)

        self.counts_lbl = QLabel("0 items", nav_frame)
        self.counts_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        sub_nav.addWidget(self.counts_lbl)

        self.sort_combo = QComboBox(nav_frame)
        self.sort_combo.addItem("Sort: Name", "name")
        self.sort_combo.addItem("Sort: Type", "type")
        self.sort_combo.addItem("Sort: Modified", "modified")
        self.sort_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 3px 8px; }}"
        )
        self.sort_combo.currentIndexChanged.connect(lambda _i: self._render_entries())
        sub_nav.addWidget(self.sort_combo)

        self.sort_dir_btn = SentinelButton("Asc", variant="ghost", parent=nav_frame)
        self.sort_dir_btn.clicked.connect(self._toggle_sort_order)
        sub_nav.addWidget(self.sort_dir_btn)
        nav_v.addLayout(sub_nav)
        body_layout.addWidget(nav_frame)

        # Splitter: Listing (left) + Context Details (right)
        self.splitter = QSplitter(Qt.Horizontal, self.body_widget)
        self.splitter.setChildrenCollapsible(False)

        # Left pane: State Banner + Directory Tree
        left_pane = QWidget(self.splitter)
        left_pane.setMinimumWidth(180)
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(Spacing.SM)

        self.state_banner = SentinelCard("", "", parent=left_pane)
        self.state_banner.setVisible(False)
        self.state_banner_title = QLabel("", self.state_banner)
        self.state_banner_title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        self.state_banner.body_layout().addWidget(self.state_banner_title)
        self.state_banner_lbl = _CompactWrapLabel("", self.state_banner)
        self.state_banner_lbl.setWordWrap(True)
        self.state_banner_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        self.state_banner.body_layout().addWidget(self.state_banner_lbl)
        banner_actions = QHBoxLayout()
        self.banner_action_btn = SentinelButton("Return to Root", variant="secondary", parent=self.state_banner)
        self.banner_action_btn.clicked.connect(self.navigate_to_root)
        banner_actions.addWidget(self.banner_action_btn)
        banner_actions.addStretch(1)
        self.state_banner.body_layout().addLayout(banner_actions)
        left_layout.addWidget(self.state_banner)

        self.entry_tree = QTreeWidget(left_pane)
        self.entry_tree.setMinimumHeight(140)
        self.entry_tree.setColumnCount(5)
        self.entry_tree.setHeaderLabels(["Name", "Type", "Size", "Modified", "Scope"])
        self.entry_tree.setRootIsDecorated(False)
        self.entry_tree.setAlternatingRowColors(True)
        self.entry_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.entry_tree.setUniformRowHeights(True)
        header = self.entry_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.entry_tree.setStyleSheet(
            f"QTreeWidget {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"alternate-background-color: {ColorTokens.BG_ELEVATED}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; outline: none; }}"
            f"QTreeWidget::item {{ padding: 6px 8px; }}"
            f"QTreeWidget::item:selected {{ background-color: {ColorTokens.BG_HOVER}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QHeaderView::section {{ background-color: {ColorTokens.BG_SIDEBAR}; color: {ColorTokens.TEXT_SECONDARY}; "
            f"border: none; border-bottom: 1px solid {ColorTokens.BORDER_DEFAULT}; padding: 6px 8px; font-weight: 600; }}"
        )
        self.entry_tree.currentItemChanged.connect(self._on_entry_selected)
        self.entry_tree.itemDoubleClicked.connect(self._on_entry_activated)
        left_layout.addWidget(self.entry_tree, 1)
        self.splitter.addWidget(left_pane)

        # Right pane: Context / Details Panel (scrollable when stacked vertically on narrow windows)
        self.details_scroll = QScrollArea(self.splitter)
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.NoFrame)
        self.details_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.details_card = SentinelCard("Details & Context", "Select a file or folder", parent=self.details_scroll)
        self.details_card.setMinimumWidth(200)
        d_layout = self.details_card.body_layout()
        d_layout.setSpacing(Spacing.SM)

        self.detail_name_lbl = QLabel("No entry selected", self.details_card)
        self.detail_name_lbl.setWordWrap(True)
        self.detail_name_lbl.setMinimumWidth(0)
        self.detail_name_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.detail_name_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        d_layout.addWidget(self.detail_name_lbl)

        self.detail_active_badge = SentinelBadge("NOT ACTIVE", tone="neutral", parent=self.details_card)
        self.detail_active_badge.setVisible(False)
        d_layout.addWidget(self.detail_active_badge)

        self._detail_fields: dict[str, QLabel] = {}
        for key, title_txt in (
            ("type", "Type"),
            ("path", "Path"),
            ("size", "Size"),
            ("modified", "Modified"),
            ("scope", "Access Scope"),
        ):
            if key == "path":
                lbl = _ElidedLabel(f"{title_txt}: —", self.details_card)
                lbl.setMinimumWidth(100)
            else:
                lbl = QLabel(f"<b>{title_txt}:</b> —", self.details_card)
                lbl.setWordWrap(True)
                lbl.setMinimumWidth(0)
                lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._detail_fields[key] = lbl
            d_layout.addWidget(lbl)

        d_layout.addSpacing(Spacing.SM)

        self.detail_open_btn = SentinelButton("Open Folder", variant="secondary", parent=self.details_card)
        self.detail_open_btn.clicked.connect(self._open_selected_folder)
        self.detail_open_btn.setEnabled(False)
        d_layout.addWidget(self.detail_open_btn)

        self.detail_set_active_btn = SentinelButton(
            "Set as Active Workspace",
            variant="primary",
            icon_name=IconName.CHECK,
            parent=self.details_card,
        )
        self.detail_set_active_btn.clicked.connect(self._activate_selected_folder)
        self.detail_set_active_btn.setEnabled(False)
        d_layout.addWidget(self.detail_set_active_btn)

        d_layout.addStretch(1)
        self.details_scroll.setWidget(self.details_card)
        self.splitter.addWidget(self.details_scroll)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)

        body_layout.addWidget(self.splitter, 1)
        root.addWidget(self.body_widget, 1)

    # ── Events & Responsive Behavior ────────────────────────────────

    def _sync_splitter_orientation(self, width: int) -> None:
        target_orient = Qt.Vertical if width < 680 else Qt.Horizontal
        if self.splitter.orientation() != target_orient:
            self.splitter.setOrientation(target_orient)

    def showEvent(self, event: object) -> None:
        super().showEvent(event)
        self._sync_splitter_orientation(self.width())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_splitter_orientation(event.size().width())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.entry_tree.hasFocus():
            item = self.entry_tree.currentItem()
            if item is not None:
                self._on_entry_activated(item, 0)
                return
        if event.key() == Qt.Key_Backspace and self.entry_tree.hasFocus():
            self.navigate_up()
            return
        super().keyPressEvent(event)

    # ── Execution Context Banner ────────────────────────────────────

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

    # ── State & Refresh ─────────────────────────────────────────────

    def _sync_active_workspace_state(self) -> None:
        if self._controller is not None and hasattr(self._controller, "get_active_workspace_state"):
            st = self._controller.get_active_workspace_state()
            self._active_ws_path = str(st.get("path") or "")
            self._active_ws_status = str(st.get("status") or "no_workspace")
            reason = str(st.get("reason") or "")
            if self._active_ws_status == "ready" and self._active_ws_path:
                name = Path(self._active_ws_path).name or self._active_ws_path
                txt = f"Active Workspace: {name} ({self._active_ws_path})"
                self.active_ws_lbl.setText(txt)
                self.active_ws_lbl.setToolTip(txt)
                self.status_badge.setText("READY")
                self.status_badge.set_tone("success")
            elif self._active_ws_status == "no_workspace":
                txt = "No active workspace selected — browse an approved root below."
                self.active_ws_lbl.setText(txt)
                self.active_ws_lbl.setToolTip(txt)
                self.status_badge.setText("NO WORKSPACE")
                self.status_badge.set_tone("neutral")
            else:
                txt = f"Active Workspace Unavailable: {self._active_ws_path} ({reason})"
                self.active_ws_lbl.setText(txt)
                self.active_ws_lbl.setToolTip(txt)
                self.status_badge.setText("UNAVAILABLE")
                self.status_badge.set_tone("warning")
            self.go_active_btn.setEnabled(self._active_ws_status == "ready" and bool(self._active_ws_path))
            return

        # Fallback when constructed with adapter only (e.g. Mock mode)
        wss = self._adapter.list_workspaces()
        active = next((w for w in wss if w.is_active), None)
        if active is not None:
            self._active_ws_path = active.root_path
            self._active_ws_status = "ready"
            self.active_ws_lbl.setText(f"Active Workspace: {active.name} ({active.root_path})")
            self.status_badge.setText("READY")
            self.status_badge.set_tone("success")
            self.go_active_btn.setEnabled(True)
        else:
            self._active_ws_path = ""
            self._active_ws_status = "no_workspace"
            self.active_ws_lbl.setText("No active workspace selected")
            self.status_badge.setText("NO WORKSPACE")
            self.status_badge.set_tone("neutral")
            self.go_active_btn.setEnabled(False)

    def refresh(self) -> None:
        self._roots = self._adapter.get_approved_roots()
        self._sync_active_workspace_state()

        self.root_combo.blockSignals(True)
        self.root_combo.clear()
        for r in self._roots:
            perms = "Read-Write" if r.writable else "Read-only"
            label = f"{Path(r.path).name or r.path}  ({r.path}) · {perms}"
            self.root_combo.addItem(label, r.path)
        self.root_combo.blockSignals(False)

        has_roots = bool(self._roots)
        self.empty_state.setVisible(not has_roots)
        self.body_widget.setVisible(has_roots)
        self.set_active_btn.setEnabled(has_roots)
        if not has_roots:
            self._current_root = ""
            self._current_path = ""
            self._entries = []
            self.entry_tree.clear()
            self._update_details(None)
            return

        # Determine initial target: keep current valid path, else valid active workspace, else first root
        target = self._current_path
        if not target:
            if self._active_ws_status == "ready" and self._active_ws_path:
                target = self._active_ws_path
            else:
                target = self._roots[0].path

        matching_root = self._find_containing_root(target) or self._roots[0].path
        self._current_root = matching_root
        idx = self.root_combo.findData(matching_root)
        if idx >= 0:
            self.root_combo.blockSignals(True)
            self.root_combo.setCurrentIndex(idx)
            self.root_combo.blockSignals(False)

        if self._active_ws_status not in ("ready", "no_workspace") and not self._current_path:
            # Saved active workspace became unavailable: surface the error without silently falling back
            self._current_path = self._active_ws_path
            self._show_state_banner(
                "Workspace Unavailable",
                self.active_ws_lbl.text(),
                tone="warning",
                badge_text="UNAVAILABLE",
                show_return_btn=True,
            )
            self._update_breadcrumbs()
            self.entry_tree.clear()
            self.counts_lbl.setText("0 items")
            self.set_active_btn.setEnabled(False)
            return

        self.navigate_to(target)

    # ── Navigation ──────────────────────────────────────────────────

    def _find_containing_root(self, path: str) -> str | None:
        norm_p = _norm_path(path)
        best: str | None = None
        for r in self._roots:
            norm_r = _norm_path(r.path)
            if norm_p == norm_r or norm_p.startswith(norm_r + "\\") or norm_p.startswith(norm_r + "/"):
                if best is None or len(r.path) > len(best):
                    best = r.path
        return best

    def _on_root_changed(self, idx: int) -> None:
        path = self.root_combo.itemData(idx)
        if path:
            self._current_root = str(path)
            self.navigate_to(str(path))

    def navigate_to_root(self) -> None:
        if self._current_root:
            self.navigate_to(self._current_root)
        elif self._roots:
            self._current_root = self._roots[0].path
            self.navigate_to(self._current_root)

    def navigate_to_active_workspace(self) -> None:
        if self._active_ws_status == "ready" and self._active_ws_path:
            self.navigate_to(self._active_ws_path)

    def navigate_up(self) -> None:
        if not self._current_path or not self._current_root:
            return
        if _norm_path(self._current_path) == _norm_path(self._current_root):
            return
        parent = str(Path(self._current_path).parent)
        if self._find_containing_root(parent) is not None:
            self.navigate_to(parent)
        else:
            self.navigate_to(self._current_root)

    def navigate_to(self, path: str) -> bool:
        """Navigate to *path* through backend Archon authorization and lazy directory listing."""
        self.status_badge.setText("LOADING")
        self.status_badge.set_tone("neutral")
        self.state_banner.setVisible(False)

        try:
            entries = self._adapter.list_directory(path)
        except PermissionError as exc:
            self._show_state_banner(
                "Access Denied",
                str(exc),
                tone="error",
                badge_text="ACCESS DENIED",
                show_return_btn=bool(self._current_root),
            )
            self.entry_tree.clear()
            self._entries = []
            self.counts_lbl.setText("0 items")
            self.set_active_btn.setEnabled(False)
            self._update_details(None)
            return False
        except FileNotFoundError as exc:
            self._show_state_banner(
                "Directory Not Found",
                str(exc),
                tone="warning",
                badge_text="NOT FOUND",
                show_return_btn=bool(self._current_root),
            )
            self.entry_tree.clear()
            self._entries = []
            self.counts_lbl.setText("0 items")
            self.set_active_btn.setEnabled(False)
            self._update_details(None)
            return False
        except Exception as exc:
            self._show_state_banner(
                "Filesystem Operation Failed",
                str(exc),
                tone="error",
                badge_text="ERROR",
                show_return_btn=bool(self._current_root),
            )
            self.entry_tree.clear()
            self._entries = []
            self.counts_lbl.setText("0 items")
            self.set_active_btn.setEnabled(False)
            self._update_details(None)
            return False

        self._current_path = path
        containing = self._find_containing_root(path)
        if containing:
            self._current_root = containing
        self._entries = entries
        self._update_breadcrumbs()
        self._update_nav_buttons()
        self._render_entries()
        self.set_active_btn.setEnabled(True)

        if not entries:
            self._show_state_banner(
                "Empty Directory",
                f"No files or folders in '{path}'.",
                tone="neutral",
                badge_text="EMPTY",
                show_return_btn=False,
            )
        else:
            self.state_banner.setVisible(False)
            self._sync_active_workspace_state()

        self._update_details(None)
        return True

    def _show_state_banner(
        self,
        title: str,
        message: str,
        *,
        tone: str,
        badge_text: str,
        show_return_btn: bool,
    ) -> None:
        self.state_banner_title.setText(title)
        self.state_banner_lbl.setText(message)
        self.banner_action_btn.setVisible(show_return_btn)
        self.state_banner.setVisible(True)
        self.status_badge.setText(badge_text)
        self.status_badge.set_tone(tone)

    def _update_nav_buttons(self) -> None:
        at_root = bool(
            self._current_path
            and self._current_root
            and _norm_path(self._current_path) == _norm_path(self._current_root)
        )
        self.up_btn.setEnabled(bool(self._current_path) and not at_root)
        self.root_btn.setEnabled(bool(self._current_root) and not at_root)

    def _update_breadcrumbs(self) -> None:
        while self.breadcrumbs_layout.count() > 1:
            item = self.breadcrumbs_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        if not self._current_path:
            return

        root_str = self._current_root or self._current_path
        root_p = Path(root_str)
        cur_p = Path(self._current_path)

        segments: list[tuple[str, str]] = [(root_p.name or root_str, str(root_p))]
        try:
            rel = cur_p.relative_to(root_p)
            acc = root_p
            for part in rel.parts:
                acc = acc / part
                segments.append((part, str(acc)))
        except ValueError:
            if _norm_path(str(cur_p)) != _norm_path(str(root_p)):
                segments.append((cur_p.name or str(cur_p), str(cur_p)))

        for idx, (label, seg_path) in enumerate(segments):
            if idx > 0:
                sep = QLabel("›", self.breadcrumbs_widget)
                sep.setStyleSheet(
                    f"color: {ColorTokens.TEXT_MUTED}; background: transparent; border: none; padding: 0 2px;"
                )
                self.breadcrumbs_layout.insertWidget(self.breadcrumbs_layout.count() - 1, sep)

            is_last = idx == len(segments) - 1
            btn = QPushButton(label, self.breadcrumbs_widget)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("crumbPath", seg_path)
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; padding: 2px 6px; "
                f"color: {ColorTokens.ACCENT_PRIMARY if is_last else ColorTokens.TEXT_SECONDARY}; "
                f"font-weight: {'700' if is_last else '500'}; border-radius: 4px; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            )
            btn.clicked.connect(lambda _c=False, p=seg_path: self.navigate_to(p))
            self.breadcrumbs_layout.insertWidget(self.breadcrumbs_layout.count() - 1, btn)

    # ── Sorting & Listing ───────────────────────────────────────────

    def _toggle_sort_order(self) -> None:
        self._sort_descending = not self._sort_descending
        self.sort_dir_btn.setText("Desc" if self._sort_descending else "Asc")
        self._render_entries()

    def _sorted_entries(self) -> list[FileNodePresentationDTO]:
        mode = str(self.sort_combo.currentData() or "name")
        reverse = self._sort_descending
        if mode == "type":
            return sorted(
                self._entries,
                key=lambda e: (
                    0 if e.is_dir else 1,
                    "" if e.is_dir else Path(e.name).suffix.lower(),
                    e.name.lower(),
                ),
                reverse=reverse,
            )
        if mode == "modified":
            return sorted(
                self._entries,
                key=lambda e: (0 if e.is_dir else 1, -(e.modified_ts or 0.0) if not reverse else (e.modified_ts or 0.0), e.name.lower()),
            )
        return sorted(
            self._entries,
            key=lambda e: (0 if e.is_dir else 1, e.name.lower()),
            reverse=reverse,
        )

    def _render_entries(self) -> None:
        self.entry_tree.clear()
        sorted_items = self._sorted_entries()
        dir_count = sum(1 for e in sorted_items if e.is_dir)
        file_count = len(sorted_items) - dir_count
        self.counts_lbl.setText(f"{dir_count} folder(s) · {file_count} file(s)")

        active_norm = _norm_path(self._active_ws_path) if self._active_ws_path else ""
        for entry in sorted_items:
            is_active = bool(entry.is_dir and active_norm and _norm_path(entry.path) == active_norm)
            display_name = f"{entry.name}  [Active Workspace]" if is_active else entry.name
            type_label = "Folder" if entry.is_dir else (Path(entry.name).suffix.lstrip(".").upper() + " File" if Path(entry.name).suffix else "File")
            size_label = _format_size(entry.size_bytes)
            mtime_label = _format_mtime(entry.modified_ts)

            item = QTreeWidgetItem([display_name, type_label, size_label, mtime_label, entry.access_scope])
            item.setIcon(0, load_svg_icon(IconName.FOLDER if entry.is_dir else IconName.ARTIFACTS))
            item.setData(0, Qt.UserRole, entry)
            self.entry_tree.addTopLevelItem(item)

    # ── Selection & Activation ──────────────────────────────────────

    def _on_entry_selected(self, current: QTreeWidgetItem | None, _prev: QTreeWidgetItem | None) -> None:
        entry = current.data(0, Qt.UserRole) if current is not None else None
        self._update_details(entry)

    def _on_entry_activated(self, item: QTreeWidgetItem, _col: int) -> None:
        entry = item.data(0, Qt.UserRole)
        if isinstance(entry, FileNodePresentationDTO) and entry.is_dir:
            self.navigate_to(entry.path)

    def _update_details(self, entry: FileNodePresentationDTO | None) -> None:
        active_norm = _norm_path(self._active_ws_path) if self._active_ws_path else ""
        if entry is None:
            if not self._current_path:
                self.detail_name_lbl.setText("No directory selected")
                for lbl in self._detail_fields.values():
                    lbl.setText(lbl.text().split(":")[0] + ":</b> —")
                self.detail_active_badge.setVisible(False)
                self.detail_open_btn.setEnabled(False)
                self.detail_set_active_btn.setEnabled(False)
                return

            cur_name = Path(self._current_path).name or self._current_path
            is_active = bool(active_norm and _norm_path(self._current_path) == active_norm)
            self.detail_name_lbl.setText(cur_name)
            self._detail_fields["type"].setText("<b>Type:</b> Current Directory")
            self._detail_fields["path"].setText(f"Path: {self._current_path}")
            self._detail_fields["path"].setToolTip(self._current_path)
            self._detail_fields["size"].setText(f"<b>Size:</b> {len(self._entries)} item(s)")
            self._detail_fields["modified"].setText("<b>Modified:</b> —")
            self._detail_fields["scope"].setText("<b>Access Scope:</b> Archon-approved")
            self.detail_active_badge.setVisible(is_active)
            if is_active:
                self.detail_active_badge.setText("ACTIVE WORKSPACE")
                self.detail_active_badge.set_tone("success")
            self.detail_open_btn.setEnabled(False)
            self.detail_set_active_btn.setEnabled(self.set_active_btn.isEnabled())
            return

        is_active = bool(entry.is_dir and active_norm and _norm_path(entry.path) == active_norm)
        self.detail_name_lbl.setText(entry.name)
        self._detail_fields["type"].setText(f"<b>Type:</b> {'Folder' if entry.is_dir else 'File'}")
        self._detail_fields["path"].setText(f"Path: {entry.path}")
        self._detail_fields["path"].setToolTip(entry.path)
        self._detail_fields["size"].setText(f"<b>Size:</b> {_format_size(entry.size_bytes)}")
        self._detail_fields["modified"].setText(f"<b>Modified:</b> {_format_mtime(entry.modified_ts)}")
        self._detail_fields["scope"].setText(f"<b>Access Scope:</b> {entry.access_scope}")
        self.detail_active_badge.setVisible(is_active)
        if is_active:
            self.detail_active_badge.setText("ACTIVE WORKSPACE")
            self.detail_active_badge.set_tone("success")
        self.detail_open_btn.setEnabled(entry.is_dir)
        self.detail_set_active_btn.setEnabled(entry.is_dir)

    def _open_selected_folder(self) -> None:
        item = self.entry_tree.currentItem()
        if item is None:
            return
        entry = item.data(0, Qt.UserRole)
        if isinstance(entry, FileNodePresentationDTO) and entry.is_dir:
            self.navigate_to(entry.path)

    def _activate_selected_folder(self) -> None:
        item = self.entry_tree.currentItem()
        entry = item.data(0, Qt.UserRole) if item is not None else None
        if isinstance(entry, FileNodePresentationDTO) and entry.is_dir:
            self.activate_workspace_path(entry.path)
        elif self._current_path:
            self.activate_workspace_path(self._current_path)

    def _activate_current_directory(self) -> None:
        if self._current_path:
            self.activate_workspace_path(self._current_path)

    def activate_workspace_path(self, path: str) -> WorkspaceValidationResult:
        """Validate and set *path* as active workspace via GuiController (never widens sandbox)."""
        if self._controller is not None and hasattr(self._controller, "set_active_workspace"):
            res = self._controller.set_active_workspace(path)
        else:
            res = self._adapter.validate_workspace_path(path)

        if not res.valid:
            self._show_state_banner(
                "Workspace Selection Rejected",
                res.reason,
                tone="error",
                badge_text="ACCESS DENIED" if res.status == "access_denied" else "ERROR",
                show_return_btn=bool(self._current_root),
            )
            return res

        self._active_ws_path = res.path
        self._active_ws_status = "ready"
        self._sync_active_workspace_state()
        self._render_entries()
        item = self.entry_tree.currentItem()
        entry = item.data(0, Qt.UserRole) if item is not None else None
        self._update_details(entry)
        self.workspace_activated.emit(res.path)
        return res
