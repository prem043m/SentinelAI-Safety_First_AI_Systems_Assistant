"""Home Command-Center overview screen backed by real adapters."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config.settings import MODEL_NAME
from app.gui.adapters.registry import AdapterBundle
from app.gui.branding import load_app_icon, load_brand_pixmap
from app.gui.components import SentinelBadge, SentinelButton, SentinelCard
from app.gui.icons import IconName
from app.gui.state import ViewMode
from app.gui.theme import ColorTokens, Spacing, TypeScale


class HomeView(QWidget):
    """Overview screen displaying real system health, workspaces, capabilities, and quick actions."""

    navigate_requested = Signal(ViewMode)

    def __init__(self, adapters: AdapterBundle, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._adapters = adapters
        self._init_ui()
        self.refresh()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        layout.setSpacing(Spacing.LG)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.MD)
        logo = QLabel(container)
        px = load_brand_pixmap("sentinelai-symbol.png", height=36)
        if px.isNull():
            px = load_app_icon().pixmap(36, 36)
        logo.setPixmap(px)
        logo.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("SentinelAI Command Center", container)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title)
        sub = QLabel(
            "Local-first desktop assistant governed by Archon sandboxing and PolicyEngine.",
            container,
        )
        sub.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        mode_text = "DEMO MODE" if self._adapters.is_demo_mode else "LOCAL BACKEND"
        mode_tone = "demo" if self._adapters.is_demo_mode else "info"
        hdr.addWidget(SentinelBadge(mode_text, tone=mode_tone, parent=container))
        layout.addLayout(hdr)

        # Metrics Grid
        grid = QGridLayout()
        grid.setSpacing(Spacing.MD)

        self.health_card = SentinelCard("System & Model", f"Configured model: {MODEL_NAME}", parent=container)
        self.health_status_lbl = QLabel("Checking local service...", self.health_card)
        self.health_status_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_SECONDARY}; background: transparent; border: none;")
        self.health_card.body_layout().addWidget(self.health_status_lbl)
        grid.addWidget(self.health_card, 0, 0)

        self.workspace_card = SentinelCard("Approved Workspaces", "Archon filesystem roots", parent=container)
        self.workspace_count_lbl = QLabel("0 approved roots", self.workspace_card)
        self.workspace_count_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-weight: 600; background: transparent; border: none;")
        self.workspace_card.body_layout().addWidget(self.workspace_count_lbl)
        grid.addWidget(self.workspace_card, 0, 1)

        self.cap_card = SentinelCard("Capabilities", "Registered tools & intents", parent=container)
        self.cap_count_lbl = QLabel("0 discovered", self.cap_card)
        self.cap_count_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-weight: 600; background: transparent; border: none;")
        self.cap_card.body_layout().addWidget(self.cap_count_lbl)
        grid.addWidget(self.cap_card, 1, 0)

        self.activity_card = SentinelCard("Session Activity", "Current session executions", parent=container)
        self.activity_count_lbl = QLabel("0 executions recorded", self.activity_card)
        self.activity_count_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; font-weight: 600; background: transparent; border: none;")
        self.activity_card.body_layout().addWidget(self.activity_count_lbl)
        grid.addWidget(self.activity_card, 1, 1)

        layout.addLayout(grid)

        # Quick Actions
        actions_card = SentinelCard("Quick Actions", "Jump directly to core SentinelAI workflows", elevated=True, parent=container)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(Spacing.SM)
        for label, mode, icon_name, variant in (
            ("Open Chat", ViewMode.CHAT, IconName.CHAT, "primary"),
            ("Browse Workspace", ViewMode.WORKSPACE, IconName.WORKSPACE, "secondary"),
            ("View Capabilities", ViewMode.CAPABILITIES, IconName.CAPABILITIES, "secondary"),
            ("System Settings", ViewMode.SETTINGS, IconName.SETTINGS, "secondary"),
        ):
            btn = SentinelButton(label, variant=variant, icon_name=icon_name, parent=actions_card)
            btn.clicked.connect(lambda _checked=False, m=mode: self.navigate_requested.emit(m))
            btn_row.addWidget(btn)
        btn_row.addStretch(1)
        actions_card.body_layout().addLayout(btn_row)
        layout.addWidget(actions_card)

        layout.addStretch(1)
        scroll.setWidget(container)
        root.addWidget(scroll)

    def update_status(self, status: dict) -> None:
        connected = bool(status.get("ollama_connected", False))
        model = status.get("model_name") or MODEL_NAME
        provider_name = status.get("provider_name") or "Ollama"
        classification = status.get("classification") or "Local"
        self.health_card.subtitle_label.setText(f"Active: {provider_name} · {model} · {classification}")
        self.health_status_lbl.setText(
            f"● Connected ({provider_name} · {model})" if connected else f"● Offline ({provider_name} · {model})"
        )
        self.health_status_lbl.setStyleSheet(
            f"color: {ColorTokens.STATUS_SUCCESS if connected else ColorTokens.STATUS_WARNING}; "
            f"font-weight: 600; background: transparent; border: none;"
        )

    def refresh(self) -> None:
        roots = self._adapters.workspace.get_approved_roots()
        caps = self._adapters.capabilities.list_capabilities()
        execs = self._adapters.activity.list_executions()
        self.workspace_count_lbl.setText(f"{len(roots)} approved root(s)")
        self.cap_count_lbl.setText(f"{len(caps)} registered capabilities")
        self.activity_count_lbl.setText(f"{len(execs)} execution(s) in current session")
