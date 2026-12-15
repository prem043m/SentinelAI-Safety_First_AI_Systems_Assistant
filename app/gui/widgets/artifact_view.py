"""Artifact Repository view for inspecting session-scoped execution artifacts."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.artifacts.models import Artifact
from app.gui.adapters.ports import (
    ArtifactAdapter,
    ArtifactPresentationDTO,
    ArtifactPreviewDTO,
)
from app.gui.components import SentinelBadge, SentinelButton, SentinelCard
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def _format_iso_short(iso_str: str) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso_str


class _ElidedMetaLabel(QLabel):
    """Single-line / compact metadata label that never inflates narrow splitter width."""

    def minimumSizeHint(self) -> QSize:
        return QSize(100, super().minimumSizeHint().height())


class ArtifactDetailDialog(QDialog):
    """Modal dialog displaying complete bounded artifact content."""

    def __init__(
        self,
        title_or_artifact: str | Artifact,
        meta_html: str = "",
        content: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if isinstance(title_or_artifact, Artifact):
            art = title_or_artifact
            title = f"{art.id} ({art.name})"
            meta_html = f"<b>Type:</b> {art.type.value} | <b>Size:</b> {len(art.content)} bytes | <b>Request:</b> {art.request_id}"
            content = art.content
        else:
            title = title_or_artifact
        self.setWindowTitle(f"Artifact: {title}")
        self.resize(640, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        meta_lbl = QLabel(meta_html, self)
        meta_lbl.setWordWrap(True)
        meta_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px;")
        layout.addWidget(meta_lbl)

        edit = QPlainTextEdit(content, self)
        edit.setReadOnly(True)
        edit.setStyleSheet(f"background-color: {Theme.BG_INPUT}; font-family: {Theme.MONO_FONT};")
        layout.addWidget(edit)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        copy_btn = QPushButton("Copy to Clipboard", self)
        copy_btn.setObjectName("SecondaryButton")
        copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(content))
        btn_layout.addWidget(copy_btn)

        close_btn = QPushButton("Close", self)
        close_btn.setObjectName("PrimaryButton")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)


class ArtifactCard(QFrame):
    """Backwards-compatible summary card for a single Artifact."""

    def __init__(self, artifact: Artifact, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.artifact = artifact
        self.setObjectName("ContentCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)
        lbl = QLabel(f"<b>{artifact.id}</b> · {artifact.name} ({artifact.type.value})", self)
        layout.addWidget(lbl)


class ArtifactView(QWidget):
    """Artifact Repository screen backed by ArtifactAdapter and Archon authorization."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        adapter: ArtifactAdapter | None = None,
        controller: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter = adapter
        self._controller = controller
        self._all_items: list[ArtifactPresentationDTO] = []
        self._raw_cache: dict[str, Artifact] = {}
        self._selected_dto: ArtifactPresentationDTO | None = None
        self._selected_preview: ArtifactPreviewDTO | None = None
        self._cards: list[QWidget] = []
        self._init_ui()
        if self._adapter is not None:
            self.refresh()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.XL, Spacing.LG, Spacing.XL, Spacing.LG)
        layout.setSpacing(Spacing.MD)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.SM)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Artifact Repository", self)
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title_lbl)

        sub_lbl = QLabel(
            "Session-scoped outputs captured from tool executions (in-memory; ordinary workspace files are not listed automatically).",
            self,
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        title_col.addWidget(sub_lbl)
        hdr.addLayout(title_col, 1)

        self.count_badge = SentinelBadge("0 ARTIFACTS", tone="neutral", parent=self)
        hdr.addWidget(self.count_badge)

        self.refresh_btn = SentinelButton("Refresh", variant="secondary", icon_name=IconName.REFRESH, parent=self)
        self.refresh_btn.clicked.connect(self.refresh)
        hdr.addWidget(self.refresh_btn)
        layout.addLayout(hdr)

        # Filter & Sort Toolbar
        filter_frame = QFrame(self)
        filter_frame.setStyleSheet(
            f"QFrame {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )
        f_row = QHBoxLayout(filter_frame)
        f_row.setContentsMargins(Spacing.MD, Spacing.SM, Spacing.MD, Spacing.SM)
        f_row.setSpacing(Spacing.SM)

        self.search_input = QLineEdit(filter_frame)
        self.search_input.setPlaceholderText("Filter by name, ID, or originating task...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setStyleSheet(
            f"QLineEdit {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 5px 10px; }}"
        )
        self.search_input.textChanged.connect(lambda _t: self._apply_filters_and_sort())
        f_row.addWidget(self.search_input, 1)

        self.type_combo = QComboBox(filter_frame)
        self.type_combo.addItem("All Types", "")
        self.type_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 4px 10px; }}"
        )
        self.type_combo.currentIndexChanged.connect(lambda _i: self._apply_filters_and_sort())
        f_row.addWidget(self.type_combo)

        self.sort_combo = QComboBox(filter_frame)
        self.sort_combo.addItem("Newest First", "newest")
        self.sort_combo.addItem("Oldest First", "oldest")
        self.sort_combo.addItem("Name (A–Z)", "name")
        self.sort_combo.addItem("Size (Largest)", "size")
        self.sort_combo.addItem("Type", "type")
        self.sort_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; padding: 4px 10px; }}"
        )
        self.sort_combo.currentIndexChanged.connect(lambda _i: self._apply_filters_and_sort())
        f_row.addWidget(self.sort_combo)
        layout.addWidget(filter_frame)

        # Error / Status Banner
        self.state_banner = SentinelCard("", "", parent=self)
        self.state_banner.setVisible(False)
        self.state_banner_title = QLabel("", self.state_banner)
        self.state_banner_title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        self.state_banner.body_layout().addWidget(self.state_banner_title)
        self.state_banner_lbl = _ElidedMetaLabel("", self.state_banner)
        self.state_banner_lbl.setWordWrap(True)
        self.state_banner_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        self.state_banner.body_layout().addWidget(self.state_banner_lbl)
        layout.addWidget(self.state_banner)

        # Empty State Label (preserved as self.empty_lbl for backwards test compatibility)
        self.empty_lbl = QLabel(
            "No artifacts produced in this session yet. Tools automatically capture artifacts during execution.",
            self,
        )
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setStyleSheet(
            f"color: {Theme.TEXT_MUTED}; font-size: 13px; padding: 32px; "
            f"background-color: {ColorTokens.BG_SURFACE}; border: 1px solid {ColorTokens.BORDER_DEFAULT}; "
            f"border-radius: {Radii.CARD}px;"
        )
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty_lbl)

        # Splitter: Artifact List (left) + Details & Preview (right)
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)

        self.artifact_tree = QTreeWidget(self.splitter)
        self.artifact_tree.setColumnCount(5)
        self.artifact_tree.setHeaderLabels(["ID", "Name", "Type", "Size", "Created"])
        self.artifact_tree.setRootIsDecorated(False)
        self.artifact_tree.setAlternatingRowColors(True)
        self.artifact_tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.artifact_tree.setUniformRowHeights(True)
        self.artifact_tree.setMinimumHeight(140)
        header = self.artifact_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.artifact_tree.setStyleSheet(
            f"QTreeWidget {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"alternate-background-color: {ColorTokens.BG_ELEVATED}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; outline: none; }}"
            f"QTreeWidget::item {{ padding: 6px 8px; }}"
            f"QTreeWidget::item:selected {{ background-color: {ColorTokens.BG_HOVER}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QHeaderView::section {{ background-color: {ColorTokens.BG_SIDEBAR}; color: {ColorTokens.TEXT_SECONDARY}; "
            f"border: none; border-bottom: 1px solid {ColorTokens.BORDER_DEFAULT}; padding: 6px 8px; font-weight: 600; }}"
        )
        self.artifact_tree.currentItemChanged.connect(self._on_item_selected)
        self.splitter.addWidget(self.artifact_tree)

        # Right: Details & Preview Card (scrollable when stacked vertically on narrow windows)
        self.details_scroll = QScrollArea(self.splitter)
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.NoFrame)
        self.details_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.details_card = SentinelCard("Artifact Details & Preview", "Select an artifact", parent=self.details_scroll)
        self.details_card.setMinimumWidth(240)
        d_layout = self.details_card.body_layout()
        d_layout.setSpacing(Spacing.SM)

        d_hdr = QHBoxLayout()
        self.detail_name_lbl = _ElidedMetaLabel("No artifact selected", self.details_card)
        self.detail_name_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        d_hdr.addWidget(self.detail_name_lbl, 1)
        self.detail_status_badge = SentinelBadge("IN-MEMORY", tone="neutral", parent=self.details_card)
        self.detail_status_badge.setVisible(False)
        d_hdr.addWidget(self.detail_status_badge)
        d_layout.addLayout(d_hdr)

        self._detail_fields: dict[str, QLabel] = {}
        for key, label in (
            ("id", "Artifact ID"),
            ("type", "Type"),
            ("location", "Location"),
            ("size", "Size"),
            ("created", "Created"),
            ("execution", "Originating Execution"),
            ("task", "Originating Task"),
        ):
            lbl = _ElidedMetaLabel(f"{label}: —", self.details_card)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            self._detail_fields[key] = lbl
            d_layout.addWidget(lbl)

        self.preview_notice_lbl = _ElidedMetaLabel("", self.details_card)
        self.preview_notice_lbl.setWordWrap(True)
        self.preview_notice_lbl.setVisible(False)
        self.preview_notice_lbl.setStyleSheet(
            f"color: {Theme.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        d_layout.addWidget(self.preview_notice_lbl)

        self.preview_edit = QPlainTextEdit(self.details_card)
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setMinimumHeight(120)
        self.preview_edit.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; "
            f"font-family: {Theme.MONO_FONT}; font-size: 12px; padding: 6px; }}"
        )
        d_layout.addWidget(self.preview_edit, 1)

        action_row = QHBoxLayout()
        action_row.setSpacing(Spacing.SM)
        self.open_btn = SentinelButton("Open File", variant="primary", parent=self.details_card)
        self.open_btn.clicked.connect(self._open_selected)
        self.open_btn.setEnabled(False)
        action_row.addWidget(self.open_btn)

        self.reveal_btn = SentinelButton("Reveal", variant="secondary", parent=self.details_card)
        self.reveal_btn.clicked.connect(self._reveal_selected)
        self.reveal_btn.setEnabled(False)
        action_row.addWidget(self.reveal_btn)

        self.copy_btn = SentinelButton("Copy", variant="secondary", parent=self.details_card)
        self.copy_btn.clicked.connect(self._copy_selected)
        self.copy_btn.setEnabled(False)
        action_row.addWidget(self.copy_btn)

        self.popout_btn = SentinelButton("View Full", variant="ghost", parent=self.details_card)
        self.popout_btn.clicked.connect(self._open_detail_dialog)
        self.popout_btn.setEnabled(False)
        action_row.addWidget(self.popout_btn)
        d_layout.addLayout(action_row)

        self.action_feedback_lbl = _ElidedMetaLabel("", self.details_card)
        self.action_feedback_lbl.setWordWrap(True)
        self.action_feedback_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        d_layout.addWidget(self.action_feedback_lbl)

        self.details_scroll.setWidget(self.details_card)
        self.splitter.addWidget(self.details_scroll)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        layout.addWidget(self.splitter, 1)

        self.splitter.setVisible(False)
        self.empty_lbl.setVisible(True)

    # ── Responsive Layout ───────────────────────────────────────────

    def _sync_splitter_orientation(self, width: int) -> None:
        target = Qt.Vertical if width < 680 else Qt.Horizontal
        if self.splitter.orientation() != target:
            self.splitter.setOrientation(target)

    def showEvent(self, event: object) -> None:
        super().showEvent(event)
        self._sync_splitter_orientation(self.width())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_splitter_orientation(event.size().width())

    # ── Data Loading & Refresh ──────────────────────────────────────

    def refresh(self) -> None:
        """Reload artifacts from the authoritative ArtifactAdapter."""
        if self._adapter is None:
            return
        self.count_badge.setText("LOADING")
        self.count_badge.set_tone("neutral")
        try:
            items = self._adapter.list_artifacts()
        except Exception as exc:
            self._show_banner("Artifact Service Error", str(exc), tone="error")
            self.count_badge.setText("ERROR")
            self.count_badge.set_tone("error")
            return

        self.state_banner.setVisible(False)
        self._raw_cache.clear()
        self._all_items = list(items)
        self._sync_type_filter_options()
        self._apply_filters_and_sort()

    def load_artifacts(self, artifacts: Sequence[Artifact]) -> None:
        """Populate view from raw Artifact objects using consistent Archon path validation."""
        self.state_banner.setVisible(False)
        self._raw_cache = {a.id: a for a in artifacts}
        authority = getattr(getattr(self._controller, "controller", None), "authority", None)
        dtos: list[ArtifactPresentationDTO] = []
        for art in artifacts:
            meta = getattr(art, "metadata", {}) or {}
            raw_path = meta.get("path") or meta.get("file_path") or meta.get("target_path")
            content_str = art.content or ""
            created_iso = ""
            try:
                created_iso = datetime.fromtimestamp(float(art.timestamp), tz=timezone.utc).isoformat()
            except Exception:
                pass

            disk_path: str | None = None
            loc_label = "Session Store (In-Memory)"
            disk_ok = False
            access_status = "in_memory"
            access_reason = ""

            if raw_path and isinstance(raw_path, str):
                if authority is None:
                    loc_label = "File reference (authorization unavailable)"
                    access_status = "unavailable"
                    access_reason = "Archon authority unavailable in standalone view."
                else:
                    from app.tools.filesystem.config import FileOperation

                    auth = authority.check_authorization(raw_path, FileOperation.READ)
                    if not auth.allowed or auth.canonical_path is None:
                        loc_label = "Unauthorized path (blocked by Archon)"
                        access_status = "access_denied"
                        access_reason = "Access denied: artifact path is outside approved Archon roots."
                    elif not auth.canonical_path.exists():
                        disk_path = str(auth.canonical_path)
                        loc_label = f"Missing on disk ({auth.canonical_path.name})"
                        access_status = "missing"
                        access_reason = f"Artifact file no longer exists on disk: '{auth.canonical_path.name}'."
                    else:
                        disk_path = str(auth.canonical_path)
                        loc_label = disk_path
                        disk_ok = True
                        access_status = "ready"

            is_denied = access_status == "access_denied"
            dtos.append(
                ArtifactPresentationDTO(
                    artifact_id=art.id,
                    name=art.name,
                    artifact_type=art.type.value,
                    size_bytes=0 if is_denied else len(content_str.encode("utf-8")),
                    created_at_iso=created_iso,
                    summary="" if is_denied else content_str[:120].replace("\n", " "),
                    originating_execution_id=art.request_id or None,
                    disk_path=disk_path,
                    request_id=art.request_id,
                    location_label=loc_label,
                    disk_accessible=disk_ok,
                    access_status=access_status,
                    access_reason=access_reason,
                )
            )
        self._all_items = dtos
        self._sync_type_filter_options()
        self._apply_filters_and_sort()

    def _sync_type_filter_options(self) -> None:
        current_type = str(self.type_combo.currentData() or "")
        types = sorted({item.artifact_type for item in self._all_items if item.artifact_type})
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        self.type_combo.addItem("All Types", "")
        for t in types:
            self.type_combo.addItem(t.upper(), t)
        idx = self.type_combo.findData(current_type)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.type_combo.blockSignals(False)

    def _apply_filters_and_sort(self) -> None:
        query = self.search_input.text().strip().lower()
        type_filter = str(self.type_combo.currentData() or "").lower()
        sort_mode = str(self.sort_combo.currentData() or "newest")

        filtered = [
            item
            for item in self._all_items
            if (not type_filter or item.artifact_type.lower() == type_filter)
            and (
                not query
                or query in item.name.lower()
                or query in item.artifact_id.lower()
                or query in item.originating_task.lower()
                or query in (item.originating_execution_id or "").lower()
            )
        ]

        if sort_mode == "oldest":
            filtered.sort(key=lambda a: a.created_at_iso)
        elif sort_mode == "name":
            filtered.sort(key=lambda a: a.name.lower())
        elif sort_mode == "size":
            filtered.sort(key=lambda a: a.size_bytes, reverse=True)
        elif sort_mode == "type":
            filtered.sort(key=lambda a: (a.artifact_type.lower(), a.name.lower()))
        else:
            filtered.sort(key=lambda a: a.created_at_iso, reverse=True)

        total = len(self._all_items)
        shown = len(filtered)
        self.count_badge.setText(f"{shown} ARTIFACT{'S' if shown != 1 else ''}" if shown == total else f"{shown}/{total} SHOWN")
        self.count_badge.set_tone("neutral")

        self.artifact_tree.clear()
        self._cards.clear()

        if total == 0:
            self.empty_lbl.setText(
                "No artifacts produced in this session yet. Tools automatically capture artifacts during execution."
            )
            self.empty_lbl.setVisible(True)
            self.splitter.setVisible(False)
            self._clear_details()
            return

        if shown == 0:
            self.empty_lbl.setText("No artifacts match the active search or type filter.")
            self.empty_lbl.setVisible(True)
            self.splitter.setVisible(False)
            self._clear_details()
            return

        self.empty_lbl.setVisible(False)
        self.splitter.setVisible(True)

        for dto in filtered:
            item = QTreeWidgetItem(
                [
                    dto.artifact_id,
                    dto.name,
                    dto.artifact_type.upper(),
                    _format_size(dto.size_bytes),
                    _format_iso_short(dto.created_at_iso),
                ]
            )
            icon_name = IconName.FOLDER if dto.artifact_type == "directory" else IconName.ARTIFACTS
            item.setIcon(0, load_svg_icon(icon_name))
            item.setData(0, Qt.UserRole, dto)
            self.artifact_tree.addTopLevelItem(item)
            self._cards.append(item)

        if self.artifact_tree.topLevelItemCount() > 0:
            self.artifact_tree.setCurrentItem(self.artifact_tree.topLevelItem(0))

    def select_artifact_by_id(self, artifact_id: str) -> bool:
        """Select *artifact_id* in the repository tree, resetting filters if needed."""
        for i in range(self.artifact_tree.topLevelItemCount()):
            it = self.artifact_tree.topLevelItem(i)
            if it.text(0) == artifact_id:
                self.artifact_tree.setCurrentItem(it)
                return True
        if self.search_input.text() or self.type_combo.currentIndex() != 0:
            self.search_input.clear()
            self.type_combo.setCurrentIndex(0)
            for i in range(self.artifact_tree.topLevelItemCount()):
                it = self.artifact_tree.topLevelItem(i)
                if it.text(0) == artifact_id:
                    self.artifact_tree.setCurrentItem(it)
                    return True
        return False

    # ── Selection & Preview ─────────────────────────────────────────

    def _show_banner(self, title: str, message: str, *, tone: str = "warning") -> None:
        self.state_banner_title.setText(title)
        self.state_banner_lbl.setText(message)
        self.state_banner.setVisible(True)
        self.count_badge.set_tone(tone)

    def _clear_details(self) -> None:
        self._selected_dto = None
        self._selected_preview = None
        self.detail_name_lbl.setText("No artifact selected")
        self.detail_status_badge.setVisible(False)
        for key, lbl in self._detail_fields.items():
            title = lbl.text().split(":")[0]
            lbl.setText(f"{title}: —")
        self.preview_notice_lbl.setVisible(False)
        self.preview_edit.clear()
        self.open_btn.setEnabled(False)
        self.reveal_btn.setEnabled(False)
        self.copy_btn.setEnabled(False)
        self.popout_btn.setEnabled(False)
        self.action_feedback_lbl.setText("")

    def _on_item_selected(self, current: QTreeWidgetItem | None, _prev: QTreeWidgetItem | None) -> None:
        if current is None:
            self._clear_details()
            return
        dto = current.data(0, Qt.UserRole)
        if not isinstance(dto, ArtifactPresentationDTO):
            self._clear_details()
            return
        self._selected_dto = dto
        self.action_feedback_lbl.setText("")

        self.detail_name_lbl.setText(dto.name)
        self.detail_name_lbl.setToolTip(dto.name)

        status_map = {
            "ready": ("FILE READY", "success"),
            "in_memory": ("IN-MEMORY", "neutral"),
            "missing": ("MISSING ON DISK", "warning"),
            "access_denied": ("ACCESS DENIED", "error"),
            "unavailable": ("UNAVAILABLE", "warning"),
        }
        badge_txt, badge_tone = status_map.get(dto.access_status, ("IN-MEMORY", "neutral"))
        self.detail_status_badge.setText(badge_txt)
        self.detail_status_badge.set_tone(badge_tone)
        self.detail_status_badge.setVisible(True)

        self._detail_fields["id"].setText(f"Artifact ID: {dto.artifact_id}")
        self._detail_fields["type"].setText(f"Type: {dto.artifact_type.upper()}")
        self._detail_fields["location"].setText(f"Location: {dto.location_label}")
        self._detail_fields["location"].setToolTip(dto.location_label)
        self._detail_fields["size"].setText(f"Size: {_format_size(dto.size_bytes)}")
        self._detail_fields["created"].setText(f"Created: {_format_iso_short(dto.created_at_iso)}")
        self._detail_fields["execution"].setText(
            f"Originating Execution: {dto.originating_execution_id or dto.request_id or 'Unknown'}"
        )
        self._detail_fields["task"].setText(f"Originating Task: {dto.originating_task or 'Not recorded'}")

        preview: ArtifactPreviewDTO | None = None
        if self._adapter is not None:
            preview = self._adapter.get_artifact_preview(dto.artifact_id)
        elif dto.artifact_id in self._raw_cache:
            raw = self._raw_cache[dto.artifact_id]
            if dto.access_status == "access_denied":
                preview = ArtifactPreviewDTO(
                    artifact_id=raw.id,
                    name=raw.name,
                    content_preview="",
                    truncated=False,
                    preview_available=False,
                    unavailable_reason=dto.access_reason or "Access denied: artifact path is outside approved Archon roots.",
                    disk_path=None,
                    access_status="access_denied",
                )
            else:
                preview = ArtifactPreviewDTO(
                    artifact_id=raw.id,
                    name=raw.name,
                    content_preview=raw.content[:4000],
                    truncated=len(raw.content) > 4000,
                    preview_available=True,
                    disk_path=dto.disk_path,
                    access_status=dto.access_status,
                )

        self._selected_preview = preview
        if preview is None:
            self.preview_edit.clear()
            self.preview_notice_lbl.setText("Preview unavailable for this artifact.")
            self.preview_notice_lbl.setVisible(True)
            self.copy_btn.setEnabled(False)
            self.popout_btn.setEnabled(False)
        elif not preview.preview_available:
            self.preview_edit.clear()
            self.preview_notice_lbl.setText(preview.unavailable_reason or "Preview unavailable.")
            self.preview_notice_lbl.setVisible(True)
            self.copy_btn.setEnabled(False)
            self.popout_btn.setEnabled(False)
        else:
            self.preview_edit.setPlainText(preview.content_preview)
            if preview.truncated:
                self.preview_notice_lbl.setText("Preview truncated to bounded size.")
                self.preview_notice_lbl.setVisible(True)
            elif dto.access_reason:
                self.preview_notice_lbl.setText(dto.access_reason)
                self.preview_notice_lbl.setVisible(True)
            else:
                self.preview_notice_lbl.setVisible(False)
            self.copy_btn.setEnabled(bool(preview.content_preview))
            self.popout_btn.setEnabled(True)

        can_disk = bool(dto.disk_accessible and self._controller is not None)
        self.open_btn.setEnabled(can_disk)
        self.reveal_btn.setEnabled(can_disk)
        if not dto.disk_accessible:
            self.action_feedback_lbl.setText(
                dto.access_reason or "In-memory session artifact — open/reveal on disk is unavailable."
            )

    # ── Actions ─────────────────────────────────────────────────────

    def _open_selected(self) -> None:
        if self._selected_dto is None or self._controller is None:
            return
        res = self._controller.open_artifact_file(self._selected_dto.artifact_id, adapter=self._adapter)
        self.action_feedback_lbl.setText(res.reason)
        if not res.allowed:
            self._show_banner("Open Artifact Rejected", res.reason, tone="error" if res.status == "access_denied" else "warning")

    def _reveal_selected(self) -> None:
        if self._selected_dto is None or self._controller is None:
            return
        res = self._controller.reveal_artifact_file(self._selected_dto.artifact_id, adapter=self._adapter)
        self.action_feedback_lbl.setText(res.reason)
        if not res.allowed:
            self._show_banner("Reveal Artifact Rejected", res.reason, tone="error" if res.status == "access_denied" else "warning")

    def _copy_selected(self) -> None:
        if self._selected_preview and self._selected_preview.content_preview:
            QGuiApplication.clipboard().setText(self._selected_preview.content_preview)
            self.action_feedback_lbl.setText("Copied artifact preview content to clipboard.")

    def _open_detail_dialog(self) -> None:
        if self._selected_dto is None or self._selected_preview is None:
            return
        dto = self._selected_dto
        meta_html = (
            f"<b>ID:</b> {dto.artifact_id} | <b>Type:</b> {dto.artifact_type.upper()} | "
            f"<b>Size:</b> {_format_size(dto.size_bytes)} | "
            f"<b>Execution:</b> {dto.originating_execution_id or 'Unknown'}"
        )
        dlg = ArtifactDetailDialog(
            f"{dto.artifact_id} ({dto.name})",
            meta_html,
            self._selected_preview.content_preview,
            parent=self,
        )
        dlg.exec()
