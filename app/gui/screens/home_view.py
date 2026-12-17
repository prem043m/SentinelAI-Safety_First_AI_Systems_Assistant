"""Home Command-Center operational dashboard backed by real SentinelAI services."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config.settings import MODEL_NAME
from app.core.history import describe_record
from app.core.lifecycle import ExecutionLifecycleRecord, LifecycleState
from app.gui.adapters.ports import ReadinessState
from app.gui.adapters.registry import AdapterBundle
from app.gui.branding import load_app_icon, load_brand_pixmap
from app.gui.components import SentinelBadge, SentinelButton, SentinelCard, SentinelDivider
from app.gui.icons import IconName
from app.gui.state import AppState, ViewMode
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale

if TYPE_CHECKING:
    from app.gui.controllers.gui_controller import GuiController

_ACTIVE_LIFECYCLE_STATES = frozenset(
    {
        LifecycleState.PLANNING,
        LifecycleState.VALIDATING,
        LifecycleState.AWAITING_APPROVAL,
        LifecycleState.AUTHORIZED,
        LifecycleState.EXECUTING,
        LifecycleState.OBSERVING,
        LifecycleState.RECOVERING,
    }
)


class HomeView(QWidget):
    """Operational overview screen reflecting real provider, execution, session, and capability state."""

    navigate_requested = Signal(ViewMode)
    new_chat_requested = Signal()
    open_session_requested = Signal(str)
    open_execution_requested = Signal(str)
    refresh_requested = Signal()

    def __init__(
        self,
        adapters: AdapterBundle,
        controller: GuiController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapters = adapters
        self._controller = controller
        self._app_state: AppState = getattr(controller, "state", AppState.IDLE) if controller else AppState.IDLE
        self._last_status: dict[str, Any] = {}
        self._active_lifecycle: ExecutionLifecycleRecord | None = None
        self._incomplete_count: int = 0
        self._roots_count: int = 0
        self._caps_available: int = 0
        self._caps_setup: int = 0
        self._caps_total: int = 0
        self._session_count: int = 0
        self._is_narrow_cards: bool | None = None
        self._quick_cols: int | None = None
        self._quick_buttons: list[SentinelButton] = []
        self._init_ui()
        self.refresh()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        layout.setSpacing(Spacing.MD)

        # ── 1. Header / Welcome Area ────────────────────────────────
        self._hdr_grid = QGridLayout()
        self._hdr_grid.setSpacing(Spacing.SM)

        title_wrap = QWidget(container)
        title_wrap.setStyleSheet("background: transparent; border: none;")
        hdr_left = QHBoxLayout(title_wrap)
        hdr_left.setContentsMargins(0, 0, 0, 0)
        hdr_left.setSpacing(Spacing.MD)

        logo = QLabel(title_wrap)
        px = load_brand_pixmap("sentinelai-symbol.png", height=36)
        if px.isNull():
            px = load_app_icon().pixmap(36, 36)
        logo.setPixmap(px)
        logo.setStyleSheet("background: transparent; border: none;")
        hdr_left.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("SentinelAI Command Center", title_wrap)
        title.setWordWrap(True)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title)
        sub = QLabel(
            "Local-first desktop assistant governed by Archon sandboxing and PolicyEngine.",
            title_wrap,
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        title_col.addWidget(sub)
        hdr_left.addLayout(title_col, 1)

        self._hdr_title_wrap = title_wrap

        badges_wrap = QWidget(container)
        badges_wrap.setStyleSheet("background: transparent; border: none;")
        badges_row = QHBoxLayout(badges_wrap)
        badges_row.setContentsMargins(0, 0, 0, 0)
        badges_row.setSpacing(Spacing.SM)

        self.operational_badge = SentinelBadge("Unavailable", tone="warning", parent=badges_wrap)
        badges_row.addWidget(self.operational_badge)

        mode_text = "DEMO MODE" if self._adapters.is_demo_mode else "LOCAL BACKEND"
        mode_tone = "demo" if self._adapters.is_demo_mode else "info"
        badges_row.addWidget(SentinelBadge(mode_text, tone=mode_tone, parent=badges_wrap))

        self.refresh_btn = SentinelButton(
            "Refresh", variant="secondary", icon_name=IconName.REFRESH, parent=badges_wrap
        )
        self.refresh_btn.clicked.connect(self._on_refresh_clicked)
        badges_row.addWidget(self.refresh_btn)
        badges_row.addStretch(1)
        self._hdr_badges_wrap = badges_wrap

        self._hdr_grid.addWidget(self._hdr_title_wrap, 0, 0)
        self._hdr_grid.addWidget(self._hdr_badges_wrap, 0, 1, Qt.AlignRight | Qt.AlignVCenter)
        self._hdr_grid.setColumnStretch(0, 1)
        layout.addLayout(self._hdr_grid)

        # ── 2. System & Provider Status + Current Execution ─────────
        self.top_grid = QGridLayout()
        self.top_grid.setSpacing(Spacing.MD)

        self.health_card = SentinelCard("System & Provider Status", f"Model: {MODEL_NAME}", parent=container)
        self.health_status_lbl = QLabel("Checking provider readiness...", self.health_card)
        self.health_status_lbl.setWordWrap(True)
        self.health_status_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-weight: 600; background: transparent; border: none;"
        )
        self.health_card.body_layout().addWidget(self.health_status_lbl)

        self.system_meta_lbl = QLabel("", self.health_card)
        self.system_meta_lbl.setWordWrap(True)
        self.system_meta_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        self.health_card.body_layout().addWidget(self.system_meta_lbl)
        self.top_grid.addWidget(self.health_card, 0, 0)

        self.exec_card = SentinelCard("Current Execution", "No active execution", parent=container)
        self.exec_summary_lbl = QLabel(
            "Idle — start a task in Chat or select a recent conversation below.",
            self.exec_card,
        )
        self.exec_summary_lbl.setWordWrap(True)
        self.exec_summary_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; background: transparent; border: none;"
        )
        self.exec_card.body_layout().addWidget(self.exec_summary_lbl)

        exec_btn_row = QHBoxLayout()
        self.exec_open_btn = SentinelButton(
            "Open in Chat", variant="secondary", icon_name=IconName.CHAT, parent=self.exec_card
        )
        self.exec_open_btn.setVisible(False)
        self.exec_open_btn.clicked.connect(lambda: self.navigate_requested.emit(ViewMode.CHAT))
        exec_btn_row.addWidget(self.exec_open_btn)
        exec_btn_row.addStretch(1)
        self.exec_card.body_layout().addLayout(exec_btn_row)
        self.top_grid.addWidget(self.exec_card, 0, 1)

        self.top_grid.setColumnStretch(0, 1)
        self.top_grid.setColumnStretch(1, 1)
        layout.addLayout(self.top_grid)

        # Compatibility summary labels (updated on refresh)
        self.workspace_count_lbl = QLabel("0 approved root(s)", self)
        self.workspace_count_lbl.setVisible(False)
        self.cap_count_lbl = QLabel("0 registered capabilities", self)
        self.cap_count_lbl.setVisible(False)
        self.activity_count_lbl = QLabel("0 execution(s) in current session", self)
        self.activity_count_lbl.setVisible(False)

        # ── 3. Recent Conversations + Recent Executions ─────────────
        self.mid_grid = QGridLayout()
        self.mid_grid.setSpacing(Spacing.MD)

        self.convs_card = SentinelCard("Recent Conversations", "Persisted in ChatStore", parent=container)
        conv_hdr_row = QHBoxLayout()
        self.new_chat_btn = SentinelButton(
            "New Chat", variant="primary", icon_name=IconName.CHAT, parent=self.convs_card
        )
        self.new_chat_btn.clicked.connect(self.new_chat_requested.emit)
        conv_hdr_row.addWidget(self.new_chat_btn)
        conv_hdr_row.addStretch(1)
        self.convs_card.body_layout().addLayout(conv_hdr_row)

        self.convs_list_widget = QWidget(self.convs_card)
        self.convs_list_widget.setStyleSheet("background: transparent; border: none;")
        self.convs_list_layout = QVBoxLayout(self.convs_list_widget)
        self.convs_list_layout.setContentsMargins(0, 4, 0, 0)
        self.convs_list_layout.setSpacing(4)
        self.convs_card.body_layout().addWidget(self.convs_list_widget)
        self.mid_grid.addWidget(self.convs_card, 0, 0)

        self.activity_card = SentinelCard("Recent Activity", "Authoritative execution records", parent=container)
        self.activity_list_widget = QWidget(self.activity_card)
        self.activity_list_widget.setStyleSheet("background: transparent; border: none;")
        self.activity_list_layout = QVBoxLayout(self.activity_list_widget)
        self.activity_list_layout.setContentsMargins(0, 4, 0, 0)
        self.activity_list_layout.setSpacing(4)
        self.activity_card.body_layout().addWidget(self.activity_list_widget)

        act_footer = QHBoxLayout()
        self.view_activity_btn = SentinelButton(
            "Open Activity", variant="secondary", icon_name=IconName.ACTIVITY, parent=self.activity_card
        )
        self.view_activity_btn.clicked.connect(lambda: self.navigate_requested.emit(ViewMode.ACTIVITY))
        act_footer.addWidget(self.view_activity_btn)
        act_footer.addStretch(1)
        self.activity_card.body_layout().addLayout(act_footer)
        self.mid_grid.addWidget(self.activity_card, 0, 1)

        self.mid_grid.setColumnStretch(0, 1)
        self.mid_grid.setColumnStretch(1, 1)
        layout.addLayout(self.mid_grid)

        # ── 4. Suggested Actions (State-Derived) & Quick Actions ────
        self.suggestions_card = SentinelCard(
            "Suggested Actions",
            "Derived from current system, provider, and execution state",
            parent=container,
        )
        self.suggestions_layout = QVBoxLayout()
        self.suggestions_layout.setContentsMargins(0, 0, 0, 0)
        self.suggestions_layout.setSpacing(6)
        self.suggestions_card.body_layout().addLayout(self.suggestions_layout)
        layout.addWidget(self.suggestions_card)

        actions_card = SentinelCard(
            "Quick Actions", "Navigate directly to core SentinelAI workflows", elevated=True, parent=container
        )
        self._quick_actions_grid = QGridLayout()
        self._quick_actions_grid.setSpacing(Spacing.SM)

        new_chat_quick = SentinelButton("New Chat", variant="primary", icon_name=IconName.CHAT, parent=actions_card)
        new_chat_quick.clicked.connect(self.new_chat_requested.emit)
        self._quick_buttons = [new_chat_quick]

        for label, mode, icon_name in (
            ("Open Chat", ViewMode.CHAT, IconName.CHAT),
            ("Browse Workspace", ViewMode.WORKSPACE, IconName.WORKSPACE),
            ("Capabilities", ViewMode.CAPABILITIES, IconName.CAPABILITIES),
            ("Activity", ViewMode.ACTIVITY, IconName.ACTIVITY),
            ("Settings", ViewMode.SETTINGS, IconName.SETTINGS),
        ):
            btn = SentinelButton(label, variant="secondary", icon_name=icon_name, parent=actions_card)
            btn.clicked.connect(lambda _checked=False, m=mode: self.navigate_requested.emit(m))
            self._quick_buttons.append(btn)

        actions_card.body_layout().addLayout(self._quick_actions_grid)
        layout.addWidget(actions_card)

        layout.addStretch(1)
        self.scroll.setWidget(container)
        root.addWidget(self.scroll)
        self._apply_responsive_layout(self.width() or 960)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout(event.size().width())

    def _apply_responsive_layout(self, width: int) -> None:
        """Adapt 2-column grids and Quick Actions cleanly for narrow viewports."""
        narrow_cards = width < 680
        if narrow_cards != self._is_narrow_cards:
            self._is_narrow_cards = narrow_cards
            self._hdr_grid.removeWidget(self._hdr_title_wrap)
            self._hdr_grid.removeWidget(self._hdr_badges_wrap)
            self.top_grid.removeWidget(self.health_card)
            self.top_grid.removeWidget(self.exec_card)
            self.mid_grid.removeWidget(self.convs_card)
            self.mid_grid.removeWidget(self.activity_card)

            if narrow_cards:
                self._hdr_grid.addWidget(self._hdr_title_wrap, 0, 0)
                self._hdr_grid.addWidget(self._hdr_badges_wrap, 1, 0, Qt.AlignLeft | Qt.AlignVCenter)
                self.top_grid.addWidget(self.health_card, 0, 0)
                self.top_grid.addWidget(self.exec_card, 1, 0)
                self.top_grid.setColumnStretch(0, 1)
                self.top_grid.setColumnStretch(1, 0)
                self.mid_grid.addWidget(self.convs_card, 0, 0)
                self.mid_grid.addWidget(self.activity_card, 1, 0)
                self.mid_grid.setColumnStretch(0, 1)
                self.mid_grid.setColumnStretch(1, 0)
            else:
                self._hdr_grid.addWidget(self._hdr_title_wrap, 0, 0)
                self._hdr_grid.addWidget(self._hdr_badges_wrap, 0, 1, Qt.AlignRight | Qt.AlignVCenter)
                self.top_grid.addWidget(self.health_card, 0, 0)
                self.top_grid.addWidget(self.exec_card, 0, 1)
                self.top_grid.setColumnStretch(0, 1)
                self.top_grid.setColumnStretch(1, 1)
                self.mid_grid.addWidget(self.convs_card, 0, 0)
                self.mid_grid.addWidget(self.activity_card, 0, 1)
                self.mid_grid.setColumnStretch(0, 1)
                self.mid_grid.setColumnStretch(1, 1)

        if width < 480:
            cols = 2
        elif width < 760:
            cols = 3
        else:
            cols = 6
        if cols != self._quick_cols and self._quick_buttons:
            self._quick_cols = cols
            for btn in self._quick_buttons:
                self._quick_actions_grid.removeWidget(btn)
            for idx, btn in enumerate(self._quick_buttons):
                self._quick_actions_grid.addWidget(btn, idx // cols, idx % cols)

    # ── Public Slots / Updates ──────────────────────────────────────

    def _on_refresh_clicked(self) -> None:
        self.refresh_requested.emit()
        self.refresh()

    def update_status(self, status: dict[str, Any]) -> None:
        self._last_status = dict(status or {})
        self._render_operational_status()
        self._render_suggestions()

    def update_execution_state(self, state: AppState) -> None:
        self._app_state = state
        self._render_operational_status()
        self._render_current_execution()

    def update_lifecycle(self, record: ExecutionLifecycleRecord | None) -> None:
        self._active_lifecycle = record
        self._render_operational_status()
        self._render_current_execution()
        self._render_suggestions()

    def refresh_conversations(self, *_args: object) -> None:
        self._render_conversations()
        self._render_suggestions()

    def refresh(self) -> None:
        # 1. Workspaces & Capabilities
        try:
            roots = self._adapters.workspace.get_approved_roots()
            self._roots_count = len(roots)
            ws_text = f"{self._roots_count} approved root(s)"
            if self._controller is not None and hasattr(self._controller, "get_active_workspace_state"):
                ws_st = self._controller.get_active_workspace_state()
                if ws_st.get("valid") and ws_st.get("name"):
                    ws_text += f" · Active: {ws_st['name']}"
                elif ws_st.get("status") not in ("no_workspace", "ready", None):
                    ws_text += " · Active unavailable"
            self.workspace_count_lbl.setText(ws_text)
        except Exception as exc:
            self._roots_count = 0
            self.workspace_count_lbl.setText(f"Workspace check failed: {exc}")

        try:
            caps = self._adapters.capabilities.list_capabilities()
            self._caps_total = len(caps)
            self._caps_available = sum(1 for c in caps if c.readiness == ReadinessState.AVAILABLE)
            self._caps_setup = sum(1 for c in caps if c.readiness == ReadinessState.NEEDS_SETUP)
            self.cap_count_lbl.setText(f"{self._caps_available}/{self._caps_total} available")
        except Exception as exc:
            self._caps_total = 0
            self._caps_available = 0
            self._caps_setup = 0
            self.cap_count_lbl.setText(f"Capabilities check failed: {exc}")

        # 2. Incomplete / interrupted L6 executions
        self._incomplete_count = 0
        if self._controller is not None and hasattr(self._controller, "get_incomplete_executions"):
            try:
                incomplete = self._controller.get_incomplete_executions()
                if isinstance(incomplete, list):
                    self._incomplete_count = len(incomplete)
                    if incomplete and self._active_lifecycle is None:
                        self._active_lifecycle = incomplete[0]
            except Exception:
                self._incomplete_count = 0

        # 3. Pull active LLM info if no status push yet
        if not self._last_status and self._controller is not None and hasattr(self._controller, "get_active_llm_info"):
            try:
                info = self._controller.get_active_llm_info()
                if isinstance(info, dict):
                    self._last_status = {
                        "provider_id": info.get("provider_id", "ollama"),
                        "provider_name": info.get("provider_name", "Ollama"),
                        "classification": info.get("classification", "Local"),
                        "model_name": info.get("model_name", MODEL_NAME),
                        "credential_configured": info.get("credential_configured", True),
                        "ollama_connected": False,
                    }
            except Exception:
                pass

        self._render_operational_status()
        self._render_current_execution()
        self._render_conversations()
        self._render_recent_activity()
        self._render_suggestions()

    # ── Internal Renderers ──────────────────────────────────────────

    def _compute_operational_badge(self) -> tuple[str, str]:
        if self._app_state in (AppState.PROCESSING, AppState.STREAMING, AppState.CANCEL_REQUESTED):
            return "Working", "info"
        if self._app_state == AppState.WAITING_CONFIRMATION or (
            self._active_lifecycle is not None and self._active_lifecycle.state == LifecycleState.AWAITING_APPROVAL
        ):
            return "Waiting for approval", "warning"
        if self._incomplete_count > 0 or (
            self._active_lifecycle is not None and self._active_lifecycle.state == LifecycleState.INTERRUPTED
        ):
            return "Interrupted", "warning"
        if self._last_status.get("credential_configured") is False:
            return "Not configured", "warning"
        if self._adapters.is_demo_mode:
            return "Demo Mode", "demo"
        if not self._last_status.get("ollama_connected", False):
            return "Unavailable", "error"
        return "Ready", "success"

    def _render_operational_status(self) -> None:
        badge_text, badge_tone = self._compute_operational_badge()
        self.operational_badge.setText(badge_text)
        self.operational_badge.set_tone(badge_tone)

        model = self._last_status.get("model_name") or MODEL_NAME
        provider_name = self._last_status.get("provider_name") or "Ollama"
        classification = self._last_status.get("classification") or "Local"
        connected = bool(self._last_status.get("ollama_connected", False))
        cred_ok = self._last_status.get("credential_configured", True)
        err = str(self._last_status.get("error") or "").strip()

        self.health_card.subtitle_label.setText(f"Active: {provider_name} · {model} · {classification}")

        if not cred_ok:
            status_line = f"● Not configured ({provider_name} credentials missing)"
            color = ColorTokens.STATUS_WARNING
        elif connected:
            status_line = f"● Connected ({provider_name} · {model})"
            color = ColorTokens.STATUS_SUCCESS
        elif err:
            status_line = f"● Unavailable ({provider_name}: {err})"
            color = ColorTokens.STATUS_ERROR
        else:
            status_line = f"● Unavailable ({provider_name} · {model} offline)"
            color = ColorTokens.STATUS_WARNING

        self.health_status_lbl.setText(status_line)
        self.health_status_lbl.setStyleSheet(
            f"color: {color}; font-weight: 600; background: transparent; border: none;"
        )

        self.system_meta_lbl.setText(
            f"Execution State: {self._app_state.value} · "
            f"Capabilities: {self._caps_available}/{self._caps_total} ready · "
            f"Approved Roots: {self._roots_count}"
        )

    def _render_current_execution(self) -> None:
        rec = self._active_lifecycle
        is_busy = self._app_state in (
            AppState.PROCESSING,
            AppState.STREAMING,
            AppState.WAITING_CONFIRMATION,
            AppState.CANCEL_REQUESTED,
        )
        if rec is not None and (rec.state in _ACTIVE_LIFECYCLE_STATES or rec.state == LifecycleState.INTERRUPTED):
            self.exec_card.subtitle_label.setText(f"{rec.execution_id} · {rec.state.value}")
            active_step = next((s.name for s in rec.steps if s.state == "active"), "")
            stage_note = f"Stage: {active_step}" if active_step else f"Intent: {rec.intent or 'chat'}"
            approval_note = (
                " · Approval required before execution."
                if rec.state == LifecycleState.AWAITING_APPROVAL
                else ""
            )
            self.exec_summary_lbl.setText(f"{rec.user_request}\n{stage_note}{approval_note}")
            self.exec_open_btn.setVisible(True)
            return

        if is_busy:
            self.exec_card.subtitle_label.setText(self._app_state.value)
            self.exec_summary_lbl.setText("Execution in progress — inspect live stream in Chat.")
            self.exec_open_btn.setVisible(True)
            return

        self.exec_card.subtitle_label.setText("Idle")
        self.exec_summary_lbl.setText("No active execution. Start a task in Chat or open a recent session.")
        self.exec_open_btn.setVisible(False)

    def _render_conversations(self) -> None:
        self._clear_layout(self.convs_list_layout)
        self._session_count = 0

        if self._controller is None or not hasattr(self._controller, "list_sessions"):
            self._add_muted_label(self.convs_list_layout, "Session store unavailable in current mode.")
            return

        try:
            sessions = self._controller.list_sessions(limit=5)
            if not isinstance(sessions, list):
                sessions = []
        except Exception as exc:
            self._add_error_label(self.convs_list_layout, f"Could not load conversations: {exc}")
            return

        self._session_count = len(sessions)
        if not sessions:
            self._add_muted_label(self.convs_list_layout, "No saved conversations yet.")
            return

        for sess in sessions[:5]:
            sid = str(getattr(sess, "id", ""))
            title = str(getattr(sess, "title", "New Chat"))
            updated = getattr(sess, "updated_at", None)
            ts = self._format_timestamp(updated)
            btn = QPushButton(f"{title}   ({ts})" if ts else title, self.convs_list_widget)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; "
                f"border: 1px solid {ColorTokens.BORDER_SUBTLE}; border-radius: {Radii.BUTTON}px; "
                f"padding: 6px 10px; text-align: left; font-size: {TypeScale.BODY_PX}px; }}"
                f"QPushButton:hover {{ border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_ACTIVE}; }}"
            )
            btn.clicked.connect(lambda _c=False, x=sid: self.open_session_requested.emit(x))
            self.convs_list_layout.addWidget(btn)

    def _render_recent_activity(self) -> None:
        self._clear_layout(self.activity_list_layout)

        # Prefer authoritative controller ExecutionHistory when available, else adapter
        records: list[Any] = []
        try:
            if self._controller is not None and hasattr(self._controller, "get_history_records"):
                raw = self._controller.get_history_records()
                if isinstance(raw, (list, tuple)):
                    records = list(raw)
            if not records:
                dto_list = self._adapters.activity.list_executions()
                self.activity_count_lbl.setText(f"{len(dto_list)} execution(s) in current session")
                if not dto_list:
                    self._add_muted_label(self.activity_list_layout, "No executions recorded yet in this session.")
                    return
                for dto in list(reversed(dto_list))[:5]:
                    row_lbl = QLabel(
                        f"<b>{dto.capability_id}</b> · {dto.state.value} · {dto.result_summary}",
                        self.activity_list_widget,
                    )
                    row_lbl.setWordWrap(True)
                    row_lbl.setStyleSheet(
                        f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                        f"padding: 4px 0px; background: transparent; border: none;"
                    )
                    self.activity_list_layout.addWidget(row_lbl)
                return
        except Exception as exc:
            self._add_error_label(self.activity_list_layout, f"Could not load executions: {exc}")
            return

        self.activity_count_lbl.setText(f"{len(records)} execution(s) in current session")
        if not records:
            self._add_muted_label(self.activity_list_layout, "No executions recorded yet in this session.")
            return

        for rec in list(reversed(records))[:5]:
            facts = describe_record(rec)
            ts = self._format_timestamp(getattr(rec, "timestamp", None))
            latency = (rec.timings.get("total") or 0.0) if getattr(rec, "timings", None) else 0.0
            dur = f" · {latency:.1f} ms" if latency > 0 else ""
            raw_msg = str(getattr(rec, "raw_message", "") or "")
            snippet = (raw_msg[:44] + "...") if len(raw_msg) > 44 else raw_msg
            row_btn = QPushButton(
                f"{facts['icon']} {facts['label']}{dur} · {snippet} ({ts})",
                self.activity_list_widget,
            )
            row_btn.setCursor(Qt.PointingHandCursor)
            row_btn.setStyleSheet(
                f"QPushButton {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_SECONDARY}; "
                f"border: 1px solid {ColorTokens.BORDER_SUBTLE}; border-radius: {Radii.BUTTON}px; "
                f"padding: 6px 10px; text-align: left; font-size: {TypeScale.CAPTION_PX}px; }}"
                f"QPushButton:hover {{ border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            )
            eid = str(getattr(rec, "request_id", "") or "")
            if eid:
                row_btn.clicked.connect(lambda _c=False, x=eid: self.open_execution_requested.emit(x))
            else:
                row_btn.clicked.connect(lambda: self.navigate_requested.emit(ViewMode.ACTIVITY))
            self.activity_list_layout.addWidget(row_btn)

    def _render_suggestions(self) -> None:
        self._clear_layout(self.suggestions_layout)
        suggestions: list[tuple[str, Any]] = []

        if self._last_status.get("credential_configured") is False:
            suggestions.append(
                ("Provider credentials missing — configure API key in Settings.", lambda: self.navigate_requested.emit(ViewMode.SETTINGS))
            )
        elif not self._last_status.get("ollama_connected", False) and not self._adapters.is_demo_mode:
            suggestions.append(
                ("LLM provider is currently offline — check connection in Settings.", lambda: self.navigate_requested.emit(ViewMode.SETTINGS))
            )

        if self._incomplete_count > 0:
            suggestions.append(
                (f"{self._incomplete_count} interrupted execution(s) require attention in Activity.", lambda: self.navigate_requested.emit(ViewMode.ACTIVITY))
            )

        if self._roots_count == 0:
            suggestions.append(
                ("No workspace folder approved yet — add a folder in Settings to enable file tools.", lambda: self.navigate_requested.emit(ViewMode.SETTINGS))
            )

        if self._caps_setup > 0:
            suggestions.append(
                (f"{self._caps_setup} capability(s) require configuration — inspect in Capabilities.", lambda: self.navigate_requested.emit(ViewMode.CAPABILITIES))
            )

        if self._session_count == 0:
            suggestions.append(
                ("No recent conversations — start a new chat session.", self.new_chat_requested.emit)
            )

        if not suggestions:
            self._add_muted_label(self.suggestions_layout, "All checked systems are ready. No pending setup actions.")
            return

        for text, callback in suggestions:
            row = QHBoxLayout()
            lbl = QLabel(f"• {text}", self.suggestions_card)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
            row.addWidget(lbl, 1)
            btn = SentinelButton("Open", variant="secondary", parent=self.suggestions_card)
            btn.clicked.connect(callback)
            row.addWidget(btn)
            wrap = QWidget(self.suggestions_card)
            wrap.setStyleSheet("background: transparent; border: none;")
            wrap.setLayout(row)
            self.suggestions_layout.addWidget(wrap)

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _add_muted_label(self, layout: QVBoxLayout, text: str) -> None:
        lbl = QLabel(text, self)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(lbl)

    def _add_error_label(self, layout: QVBoxLayout, text: str) -> None:
        lbl = QLabel(text, self)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {ColorTokens.STATUS_ERROR}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(lbl)

    @staticmethod
    def _format_timestamp(ts: Any) -> str:
        if isinstance(ts, (int, float)) and ts > 0:
            return datetime.fromtimestamp(float(ts)).strftime("%H:%M")
        return ""
