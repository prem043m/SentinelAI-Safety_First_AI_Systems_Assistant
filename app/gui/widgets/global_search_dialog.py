"""Global Search overlay dialog integrated with SentinelAI TopBar (Ctrl+K)."""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.gui.adapters.ports import (
    GlobalSearchRequest,
    GlobalSearchResponseDTO,
    GlobalSearchResultDTO,
    SearchAdapter,
)
from app.gui.components import SentinelBadge, SentinelButton, SentinelCard
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale

_SOURCE_LABELS = {
    "conversations": "Conversations",
    "activity": "Activity",
    "artifacts": "Artifacts",
    "capabilities": "Capabilities",
}

_SOURCE_ICONS = {
    "conversations": IconName.CHAT,
    "activity": IconName.ACTIVITY,
    "artifacts": IconName.ARTIFACTS,
    "capabilities": IconName.CAPABILITIES,
}


def _fmt_ts(iso_str: str) -> str:
    if not iso_str:
        return "—"
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso_str


class GlobalSearchDialog(QDialog):
    """Non-blocking Global Search modal/overlay grouped by authoritative source."""

    result_activated = Signal(object)  # GlobalSearchResultDTO

    def __init__(self, adapter: SearchAdapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._active_filter: str = ""
        self._last_query_key: tuple[str, str] | None = None
        self._last_response: GlobalSearchResponseDTO | None = None

        self.setWindowTitle("Global Search")
        self.setMinimumSize(460, 380)
        self.resize(740, 540)
        self.setStyleSheet(
            f"QDialog {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; }}"
        )
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        root.setSpacing(Spacing.MD)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)
        title = QLabel("Global Search", self)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX + 2}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        hdr.addWidget(title)
        hdr.addStretch(1)
        self.status_badge = SentinelBadge("READY", tone="neutral", parent=self)
        hdr.addWidget(self.status_badge)
        root.addLayout(hdr)

        # Search Bar
        bar = QHBoxLayout()
        bar.setSpacing(Spacing.SM)
        self.query_input = QLineEdit(self)
        self.query_input.setPlaceholderText("Search conversations, activity, artifacts, capabilities...")
        self.query_input.setClearButtonEnabled(True)
        self.query_input.setStyleSheet(
            f"QLineEdit {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_ACTIVE}; border-radius: {Radii.BUTTON}px; "
            f"padding: 7px 12px; font-size: 13px; }}"
        )
        self.query_input.returnPressed.connect(self.run_search)
        bar.addWidget(self.query_input, 1)

        self.search_btn = SentinelButton("Search", variant="primary", icon_name=IconName.SEARCH, parent=self)
        self.search_btn.clicked.connect(self.run_search)
        bar.addWidget(self.search_btn)

        self.clear_btn = SentinelButton("Clear", variant="secondary", parent=self)
        self.clear_btn.clicked.connect(self.clear_search)
        bar.addWidget(self.clear_btn)
        root.addLayout(bar)

        # Source Filters + Explicit Unavailable Indicator
        filter_row = QHBoxLayout()
        filter_row.setSpacing(Spacing.XS)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self._filter_buttons: dict[str, QPushButton] = {}

        pill_qss = (
            f"QPushButton {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_SECONDARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: 12px; padding: 4px 10px; font-size: 11px; }}"
            f"QPushButton:checked {{ background-color: {ColorTokens.BG_HOVER}; color: {ColorTokens.ACCENT_PRIMARY}; "
            f"border-color: {ColorTokens.ACCENT_PRIMARY}; font-weight: 600; }}"
        )

        for key, label in (
            ("", "All"),
            ("conversations", "Conversations"),
            ("activity", "Activity"),
            ("artifacts", "Artifacts"),
            ("capabilities", "Capabilities"),
        ):
            btn = QPushButton(label, self)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(pill_qss)
            if key == "":
                btn.setChecked(True)
            btn.clicked.connect(lambda _c=False, k=key: self._set_filter(k))
            self._filter_group.addButton(btn)
            self._filter_buttons[key] = btn
            filter_row.addWidget(btn)

        filter_row.addStretch(1)
        root.addLayout(filter_row)

        self.ws_unavail_lbl = QLabel("Workspace Files: Not Indexed (browse in Workspace Explorer)", self)
        self.ws_unavail_lbl.setWordWrap(True)
        self.ws_unavail_lbl.setToolTip(
            self._adapter.unavailable_sources().get(
                "workspace_files",
                "Workspace file-content indexing is not implemented in this milestone.",
            )
        )
        self.ws_unavail_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;"
        )
        root.addWidget(self.ws_unavail_lbl)

        # Status / Partial Error Banner
        self.banner = SentinelCard("", "", parent=self)
        self.banner.setVisible(False)
        self.banner_lbl = QLabel("", self.banner)
        self.banner_lbl.setWordWrap(True)
        self.banner_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        self.banner.body_layout().addWidget(self.banner_lbl)
        root.addWidget(self.banner)

        # Empty / Prompt State Label
        self.empty_lbl = QLabel(
            "Enter a keyword to search across Conversations, Activity, Artifacts, and Capabilities.",
            self,
        )
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: 13px; padding: 36px; "
            f"background-color: {ColorTokens.BG_SURFACE}; border: 1px solid {ColorTokens.BORDER_DEFAULT}; "
            f"border-radius: {Radii.CARD}px;"
        )
        root.addWidget(self.empty_lbl, 1)

        # Grouped Result Tree
        self.result_tree = QTreeWidget(self)
        self.result_tree.setColumnCount(3)
        self.result_tree.setHeaderLabels(["Result", "Excerpt / Context", "Time"])
        self.result_tree.setRootIsDecorated(True)
        self.result_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.result_tree.setAlternatingRowColors(True)
        header = self.result_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.result_tree.setColumnWidth(0, 230)
        self.result_tree.setStyleSheet(
            f"QTreeWidget {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"alternate-background-color: {ColorTokens.BG_ELEVATED}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; outline: none; }}"
            f"QTreeWidget::item {{ padding: 6px 8px; }}"
            f"QTreeWidget::item:selected {{ background-color: {ColorTokens.BG_HOVER}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QHeaderView::section {{ background-color: {ColorTokens.BG_SIDEBAR}; color: {ColorTokens.TEXT_SECONDARY}; "
            f"border: none; border-bottom: 1px solid {ColorTokens.BORDER_DEFAULT}; padding: 6px 8px; font-weight: 600; }}"
        )
        self.result_tree.itemActivated.connect(self._on_item_activated)
        self.result_tree.itemDoubleClicked.connect(self._on_item_activated)
        self.result_tree.setVisible(False)
        root.addWidget(self.result_tree, 1)

        # Footer hint
        foot = QHBoxLayout()
        hint = QLabel("Enter: open selected · Esc: close", self)
        hint.setStyleSheet(f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        foot.addWidget(hint)
        foot.addStretch(1)
        close_btn = SentinelButton("Close", variant="ghost", parent=self)
        close_btn.clicked.connect(self.hide)
        foot.addWidget(close_btn)
        root.addLayout(foot)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.hide()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.result_tree.hasFocus():
            item = self.result_tree.currentItem()
            if item is not None:
                self._on_item_activated(item, 0)
                return
        super().keyPressEvent(event)

    def open_with_query(self, query: str = "") -> None:
        if query:
            self.query_input.setText(query)
        self.show()
        self.raise_()
        self.activateWindow()
        self.query_input.setFocus()
        if query.strip():
            self.run_search()

    def clear_search(self) -> None:
        self.query_input.clear()
        self._last_query_key = None
        self._last_response = None
        self.result_tree.clear()
        self.result_tree.setVisible(False)
        self.banner.setVisible(False)
        self.empty_lbl.setText(
            "Enter a keyword to search across Conversations, Activity, Artifacts, and Capabilities."
        )
        self.empty_lbl.setVisible(True)
        self.status_badge.setText("READY")
        self.status_badge.set_tone("neutral")

    def _set_filter(self, source_key: str) -> None:
        self._active_filter = source_key
        if self.query_input.text().strip():
            self.run_search(force=True)

    def run_search(self, force: bool = False) -> None:
        query = self.query_input.text().strip()
        if not query:
            self.clear_search()
            return

        key = (query, self._active_filter)
        if not force and self._last_query_key == key and self._last_response is not None:
            return

        self.status_badge.setText("SEARCHING")
        self.status_badge.set_tone("neutral")
        self.banner.setVisible(False)

        sources = (self._active_filter,) if self._active_filter else ()
        try:
            resp = self._adapter.search(GlobalSearchRequest(query=query, source_types=sources, limit=50))
        except Exception as exc:
            self.result_tree.setVisible(False)
            self.empty_lbl.setVisible(False)
            self.banner_lbl.setText(f"Global Search failed: {exc}")
            self.banner.setVisible(True)
            self.status_badge.setText("ERROR")
            self.status_badge.set_tone("error")
            return

        self._last_query_key = key
        self._last_response = resp
        self._render_response(resp)

    def _render_response(self, resp: GlobalSearchResponseDTO) -> None:
        self.result_tree.clear()

        if resp.source_errors:
            err_lines = "; ".join(f"{_SOURCE_LABELS.get(k, k)}: {v}" for k, v in resp.source_errors.items())
            self.banner_lbl.setText(f"Partial source error — {err_lines}")
            self.banner.setVisible(True)
        else:
            self.banner.setVisible(False)

        if not resp.results:
            self.result_tree.setVisible(False)
            if resp.source_errors and len(resp.source_errors) >= len(self._adapter.supported_sources()):
                self.empty_lbl.setText("All search sources are currently unavailable.")
                self.status_badge.setText("UNAVAILABLE")
                self.status_badge.set_tone("error")
            else:
                self.empty_lbl.setText(f"No matching results for '{resp.query}'.")
                self.status_badge.setText("0 RESULTS")
                self.status_badge.set_tone("warning" if resp.source_errors else "neutral")
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        self.result_tree.setVisible(True)
        self.status_badge.setText(f"{resp.total_count} RESULT{'S' if resp.total_count != 1 else ''}")
        self.status_badge.set_tone("warning" if resp.source_errors else "success")

        grouped: dict[str, list[GlobalSearchResultDTO]] = {}
        for r in resp.results:
            grouped.setdefault(r.source_type, []).append(r)

        first_selectable: QTreeWidgetItem | None = None
        for src_key in ("conversations", "activity", "artifacts", "capabilities"):
            items = grouped.get(src_key)
            if not items:
                continue
            group_item = QTreeWidgetItem([f"{_SOURCE_LABELS.get(src_key, src_key)} ({len(items)})", "", ""])
            group_item.setFlags(Qt.ItemIsEnabled)
            group_item.setIcon(0, load_svg_icon(_SOURCE_ICONS.get(src_key, IconName.SEARCH)))
            font = group_item.font(0)
            font.setBold(True)
            group_item.setFont(0, font)
            self.result_tree.addTopLevelItem(group_item)

            for dto in items:
                child = QTreeWidgetItem(
                    [
                        f"{dto.title}  ({dto.subtitle})" if dto.subtitle else dto.title,
                        dto.excerpt,
                        _fmt_ts(dto.timestamp_iso),
                    ]
                )
                child.setData(0, Qt.UserRole, dto)
                group_item.addChild(child)
                if first_selectable is None:
                    first_selectable = child

            group_item.setExpanded(True)

        if first_selectable is not None:
            self.result_tree.setCurrentItem(first_selectable)

    def show_navigation_error(self, message: str) -> None:
        self.banner_lbl.setText(message)
        self.banner.setVisible(True)
        self.status_badge.setText("UNAVAILABLE")
        self.status_badge.set_tone("warning")

    def _on_item_activated(self, item: QTreeWidgetItem, _col: int) -> None:
        dto = item.data(0, Qt.UserRole)
        if isinstance(dto, GlobalSearchResultDTO):
            self.result_activated.emit(dto)
