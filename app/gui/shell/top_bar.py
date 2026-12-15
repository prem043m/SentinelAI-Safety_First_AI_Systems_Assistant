"""Global Top Bar for the SentinelAI four-layer application shell."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from app.gui.adapters.ports import WorkspacePresentationDTO
from app.gui.branding import load_app_icon, load_brand_pixmap
from app.gui.components import SentinelBadge, SentinelButton, SentinelSearchInput
from app.gui.icons import IconName
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale


class ShellTopBar(QWidget):
    """Global Top Bar with identity, workspace switcher, Ctrl+K search, status, and settings."""

    refresh_requested = Signal()
    settings_requested = Signal()
    inspector_toggle_requested = Signal()
    workspace_selected = Signal(str)
    search_changed = Signal(str)
    search_submitted = Signal(str)

    def __init__(self, *, is_demo_mode: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ShellTopBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(48)
        self.setStyleSheet(
            f"#ShellTopBar {{ background-color: {ColorTokens.BG_SIDEBAR}; "
            f"border-bottom: 1px solid {ColorTokens.BORDER_SUBTLE}; }}"
        )
        self._init_ui(is_demo_mode=is_demo_mode)

    def _init_ui(self, *, is_demo_mode: bool) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(Spacing.LG, 0, Spacing.LG, 0)
        layout.setSpacing(Spacing.MD)

        # 1. SentinelAI Identity (Official Guardian Symbol + Two-Tone Wordmark)
        icon_lbl = QLabel(self)
        brand_px = load_brand_pixmap("sentinelai-symbol.png", height=24)
        if brand_px.isNull():
            brand_px = load_app_icon().pixmap(24, 24)
        icon_lbl.setPixmap(brand_px)
        icon_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(icon_lbl)

        brand_lbl = QLabel(
            f'<span style="color:{ColorTokens.TEXT_SECONDARY};">SENTINEL</span>'
            f'<span style="color:{ColorTokens.TEXT_PRIMARY};">AI</span>',
            self,
        )
        brand_lbl.setStyleSheet(
            f"font-size: {TypeScale.SECTION_HEADER_PX + 1}px; "
            f"font-weight: 800; letter-spacing: 1.4px; background: transparent; border: none;"
        )
        layout.addWidget(brand_lbl)

        self.demo_badge = SentinelBadge("DEMO MODE", tone="demo", parent=self)
        self.demo_badge.setVisible(is_demo_mode)
        layout.addWidget(self.demo_badge)

        # 2. Workspace Switcher
        self.workspace_combo = QComboBox(self)
        self.workspace_combo.setAccessibleName("Workspace Switcher")
        self.workspace_combo.setMinimumWidth(160)
        self.workspace_combo.setMaximumWidth(220)
        self.workspace_combo.addItem("No approved folders", "")
        self.workspace_combo.setStyleSheet(
            f"QComboBox {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; "
            f"padding: 4px 10px; font-size: {TypeScale.BODY_PX}px; }}"
            f"QComboBox:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
        )
        self.workspace_combo.currentIndexChanged.connect(
            lambda idx: self.workspace_selected.emit(str(self.workspace_combo.itemData(idx) or ""))
        )
        layout.addWidget(self.workspace_combo)

        # 3. Global Search (Ctrl+K)
        self.search_input = SentinelSearchInput(
            placeholder="Search... (Ctrl+K)",
            accessible_name="Global Search",
            parent=self,
        )
        self.search_input.setMinimumWidth(220)
        self.search_input.setMaximumWidth(360)
        self.search_input.text_changed.connect(self.search_changed.emit)
        self.search_input.submitted.connect(self.search_submitted.emit)
        layout.addWidget(self.search_input, 1)

        layout.addStretch(1)

        # 4. Local Status & Refresh
        self.local_badge = SentinelBadge("● LOCAL", tone="info", parent=self)
        self.local_badge.setToolTip("All processing stays local on this machine.")
        layout.addWidget(self.local_badge)

        self.refresh_btn = SentinelButton(
            "",
            variant="icon",
            icon_name=IconName.REFRESH,
            accessible_name="Refresh Status",
            parent=self,
        )
        self.refresh_btn.setToolTip("Refresh local model & system status")
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.refresh_btn)

        # 5. Inspector Toggle & Settings
        self.inspector_btn = SentinelButton(
            "",
            variant="icon",
            icon_name=IconName.INSPECTOR,
            accessible_name="Toggle Inspector",
            parent=self,
        )
        self.inspector_btn.setToolTip("Toggle Contextual Inspector (Ctrl+I)")
        self.inspector_btn.clicked.connect(self.inspector_toggle_requested.emit)
        layout.addWidget(self.inspector_btn)

        self.settings_btn = SentinelButton(
            "",
            variant="icon",
            icon_name=IconName.SETTINGS,
            accessible_name="Settings",
            parent=self,
        )
        self.settings_btn.setToolTip("Settings (Ctrl+,)")
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        layout.addWidget(self.settings_btn)

    def set_workspaces(self, workspaces: Sequence[WorkspacePresentationDTO]) -> None:
        self.workspace_combo.blockSignals(True)
        self.workspace_combo.clear()
        if not workspaces:
            self.workspace_combo.addItem("No approved folders", "")
        else:
            active_idx = next((i for i, ws in enumerate(workspaces) if ws.is_active), -1)
            if active_idx < 0:
                self.workspace_combo.addItem("Select workspace...", "")
                for ws in workspaces:
                    self.workspace_combo.addItem(ws.name, ws.workspace_id)
                self.workspace_combo.setCurrentIndex(0)
            else:
                for ws in workspaces:
                    self.workspace_combo.addItem(ws.name, ws.workspace_id)
                self.workspace_combo.setCurrentIndex(active_idx)
        self.workspace_combo.blockSignals(False)

    def focus_search(self) -> None:
        self.search_input.line_edit.setFocus()
        self.search_input.line_edit.selectAll()

    def update_status(self, status: dict) -> None:
        connected = bool(status.get("ollama_connected", False))
        provider_name = status.get("provider_name") or "Ollama"
        model_name = status.get("model_name") or ""
        classification = status.get("classification") or "Local"
        self.local_badge.set_tone("success" if connected else "warning")
        if model_name:
            state_suffix = "" if connected else " (OFFLINE)"
            self.local_badge.setText(f"● {provider_name} · {model_name} · {classification}{state_suffix}")
        else:
            self.local_badge.setText("● LOCAL" if connected else "● LOCAL (OFFLINE)")
