"""Searchable Capabilities catalog and detail inspection screen (Milestone I5)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.gui.adapters.ports import CapabilityAdapter, CapabilityPresentationDTO, ReadinessState
from app.gui.components import (
    EmptyStateWidget,
    ErrorCardWidget,
    SentinelBadge,
    SentinelButton,
    SentinelCard,
    SentinelDivider,
    SentinelSearchInput,
    SkeletonCard,
)
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale
from app.gui.viewmodels.capabilities_viewmodel import CapabilitiesViewModel


class CapabilityDetailPanel(QFrame):
    """Side detail panel displaying full metadata, parameters, permissions, and limitations."""

    close_requested = Signal()
    open_settings_requested = Signal()
    use_command_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CapabilityDetailPanel")
        self.setMinimumWidth(300)
        self.setMaximumWidth(460)
        self.setStyleSheet(
            f"#CapabilityDetailPanel {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        root.setSpacing(Spacing.MD)

        hdr = QHBoxLayout()
        self.title_lbl = QLabel("Capability Details", self)
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX + 2}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        hdr.addWidget(self.title_lbl, 1)

        close_btn = SentinelButton("", variant="ghost", icon_name=IconName.CLOSE, accessible_name="Close details", parent=self)
        close_btn.clicked.connect(self.close_requested.emit)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)
        root.addWidget(SentinelDivider(parent=self))

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._body = QWidget()
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(Spacing.SM)
        self._body_layout.addStretch(1)
        scroll.setWidget(self._body)
        root.addWidget(scroll, 1)

    def set_capability(self, cap: CapabilityPresentationDTO | None) -> None:
        while self._body_layout.count() > 1:
            item = self._body_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if cap is None:
            self.setVisible(False)
            return

        self.setVisible(True)
        self.title_lbl.setText(cap.display_name)

        def add_field(label: str, value: str) -> None:
            lbl = QLabel(label, self._body)
            lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
                f"font-weight: 700; letter-spacing: 0.6px; background: transparent; border: none;"
            )
            val = QLabel(value, self._body)
            val.setWordWrap(True)
            val.setStyleSheet(
                f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.BODY_PX}px; "
                f"background: transparent; border: none;"
            )
            self._body_layout.insertWidget(self._body_layout.count() - 1, lbl)
            self._body_layout.insertWidget(self._body_layout.count() - 1, val)

        badges = QWidget(self._body)
        badges.setStyleSheet("background: transparent; border: none;")
        b_row = QHBoxLayout(badges)
        b_row.setContentsMargins(0, 0, 0, 0)
        b_row.setSpacing(Spacing.XS)
        tone = (
            "success"
            if cap.readiness == ReadinessState.AVAILABLE
            else ("warning" if cap.readiness == ReadinessState.NEEDS_SETUP else "neutral")
        )
        b_row.addWidget(SentinelBadge(cap.readiness.value, tone=tone, parent=badges))
        b_row.addWidget(SentinelBadge(f"RISK: {cap.risk_level}", tone="neutral", parent=badges))
        if cap.requires_confirmation:
            b_row.addWidget(SentinelBadge("APPROVAL REQUIRED", tone="warning", parent=badges))
        b_row.addStretch(1)
        self._body_layout.insertWidget(self._body_layout.count() - 1, badges)

        add_field("DESCRIPTION", cap.description or "No description provided.")
        add_field("CATEGORY", cap.category)
        add_field("BACKEND TOOL", cap.tool_name or "Built-in / Registry")
        add_field(
            "STATUS & IMPLEMENTATION",
            f"Implemented: {'Yes' if cap.implemented else 'No'} | Policy Allowed: {'Yes' if cap.allowed else 'No'}",
        )
        add_field(
            "PERMISSIONS & CONSENT",
            "Explicit user confirmation required via PolicyEngine."
            if cap.requires_confirmation
            else "Evaluated by PolicyEngine & Archon on each invocation.",
        )

        if cap.configuration_required:
            add_field("CONFIGURATION REQUIRED", cap.configuration_required)
        if cap.slash_command:
            alias_str = f" (aliases: {', '.join(cap.aliases)})" if cap.aliases else ""
            add_field("SLASH COMMAND", f"{cap.slash_command}{alias_str}")
        if cap.input_schema:
            params_txt = "\n".join(f"• {name}: {ptype}" for name, ptype in cap.input_schema)
        else:
            params_txt = "No parameters required."
        add_field("SUPPORTED PARAMETERS", params_txt)

        if cap.example_usage:
            add_field("EXAMPLE USAGE", cap.example_usage)
        if cap.limitations or cap.unavailable_reason:
            add_field("LIMITATIONS", cap.limitations or cap.unavailable_reason or "")

        actions = QWidget(self._body)
        actions.setStyleSheet("background: transparent; border: none;")
        a_row = QHBoxLayout(actions)
        a_row.setContentsMargins(0, Spacing.SM, 0, 0)
        a_row.setSpacing(Spacing.SM)
        if cap.slash_command and cap.readiness == ReadinessState.AVAILABLE:
            cmd = cap.slash_command
            try_btn = SentinelButton("Use Command in Chat", variant="primary", icon_name=IconName.CHAT, parent=actions)
            try_btn.clicked.connect(lambda _c=False, c=cmd: self.use_command_requested.emit(c))
            a_row.addWidget(try_btn)
        if cap.configuration_required:
            cfg_btn = SentinelButton("Open Settings", variant="secondary", icon_name=IconName.SETTINGS, parent=actions)
            cfg_btn.clicked.connect(self.open_settings_requested.emit)
            a_row.addWidget(cfg_btn)
        a_row.addStretch(1)
        self._body_layout.insertWidget(self._body_layout.count() - 1, actions)


class CapabilitiesView(QWidget):
    """Displays registered capabilities, category/readiness filters, and detail panel."""

    open_settings_requested = Signal()
    use_command_requested = Signal(str)

    def __init__(self, adapter: CapabilityAdapter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.viewmodel = CapabilitiesViewModel(adapter, parent=self)
        self._category_buttons: dict[str | None, QPushButton] = {}
        self._active_category: str | None = None
        self._active_readiness: ReadinessState | None = None
        self._init_ui()

        self.viewmodel.capabilities_updated.connect(self._render_cards)
        self.viewmodel.selection_changed.connect(self.detail_panel.set_capability)
        self.viewmodel.error_occurred.connect(self._on_error_changed)
        self.viewmodel.loading_changed.connect(self._on_loading_changed)
        self.refresh()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        root.setSpacing(Spacing.MD)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(Spacing.MD)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Capabilities", self)
        title.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(title)
        sub = QLabel(
            "Discover registered SentinelAI tools, risk levels, readiness, and slash commands.",
            self,
        )
        sub.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        self.registered_badge = SentinelBadge("0 Registered", tone="neutral", parent=self)
        hdr.addWidget(self.registered_badge)
        self.available_badge = SentinelBadge("0 Available", tone="success", parent=self)
        hdr.addWidget(self.available_badge)

        self.search_input = SentinelSearchInput("Search capabilities or /commands...", parent=self)
        self.search_input.setMaximumWidth(280)
        self.search_input.text_changed.connect(self._on_search_changed)
        hdr.addWidget(self.search_input)

        self.refresh_btn = SentinelButton("Refresh", variant="secondary", icon_name=IconName.REFRESH, parent=self)
        self.refresh_btn.clicked.connect(self.refresh)
        hdr.addWidget(self.refresh_btn)
        root.addLayout(hdr)

        # Category Filter Bar
        self._filter_bar = QWidget(self)
        self._filter_bar.setStyleSheet("background: transparent; border: none;")
        self._filter_layout = QHBoxLayout(self._filter_bar)
        self._filter_layout.setContentsMargins(0, 0, 0, 0)
        self._filter_layout.setSpacing(Spacing.XS)
        self._filter_layout.addStretch(1)
        root.addWidget(self._filter_bar)

        # Error / Loading banners
        self._error_holder = QVBoxLayout()
        self._error_holder.setSpacing(Spacing.SM)
        root.addLayout(self._error_holder)

        self._loading_card = SkeletonCard(self)
        self._loading_card.setVisible(False)
        root.addWidget(self._loading_card)

        # Main Splitter: Catalog List + Detail Panel
        splitter = QSplitter(Qt.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        splitter.setStyleSheet(f"QSplitter::handle {{ background-color: {ColorTokens.BORDER_SUBTLE}; }}")

        scroll = QScrollArea(splitter)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, Spacing.SM, 0)
        self._layout.setSpacing(Spacing.SM)
        self._layout.addStretch(1)
        scroll.setWidget(self._container)
        splitter.addWidget(scroll)

        self.detail_panel = CapabilityDetailPanel(splitter)
        self.detail_panel.setVisible(False)
        self.detail_panel.close_requested.connect(lambda: self.viewmodel.select_capability(None))
        self.detail_panel.open_settings_requested.connect(self.open_settings_requested.emit)
        self.detail_panel.use_command_requested.connect(self.use_command_requested.emit)
        splitter.addWidget(self.detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        root.addWidget(splitter, 1)

    def refresh(self) -> None:
        self._on_error_changed(None)
        self.viewmodel.refresh()
        self.registered_badge.setText(f"{self.viewmodel.total_count} Registered")
        self.available_badge.setText(f"{self.viewmodel.available_count} Available")
        self._rebuild_category_pills()

    def _rebuild_category_pills(self) -> None:
        while self._filter_layout.count() > 1:
            item = self._filter_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._category_buttons.clear()

        categories: list[str | None] = [None, *self.viewmodel.categories]
        for cat in categories:
            label = "All" if cat is None else cat
            btn = QPushButton(label, self._filter_bar)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setChecked(self._active_category == cat)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_SECONDARY}; "
                f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.PILL}px; "
                f"padding: 4px 10px; font-size: {TypeScale.CAPTION_PX}px; font-weight: 600; }}"
                f"QPushButton:hover {{ border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_PRIMARY}; }}"
                f"QPushButton:checked {{ background-color: {ColorTokens.BG_ELEVATED}; "
                f"border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_ACTIVE}; }}"
            )
            btn.clicked.connect(lambda _checked=False, c=cat: self._select_category(c))
            self._category_buttons[cat] = btn
            self._filter_layout.insertWidget(self._filter_layout.count() - 1, btn)

    def _select_category(self, category: str | None) -> None:
        self._active_category = category
        for cat, btn in self._category_buttons.items():
            btn.setChecked(cat == category)
        self.viewmodel.set_filters(category=category, readiness=self._active_readiness)

    def _on_search_changed(self, query: str) -> None:
        self.viewmodel.set_filters(
            search_query=query,
            category=self._active_category,
            readiness=self._active_readiness,
        )

    def clear_filters(self) -> None:
        self._active_category = None
        self._active_readiness = None
        self.search_input.clear()
        for cat, btn in self._category_buttons.items():
            btn.setChecked(cat is None)
        self.viewmodel.clear_filters()

    def _on_loading_changed(self, loading: bool) -> None:
        self._loading_card.setVisible(loading)
        self.refresh_btn.setEnabled(not loading)

    def _on_error_changed(self, error) -> None:
        while self._error_holder.count():
            item = self._error_holder.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if error is not None:
            err_card = ErrorCardWidget(error.title, error.message, action_label="Retry", parent=self)
            err_card.recovery_requested.connect(self.refresh)
            self._error_holder.addWidget(err_card)

    def _render_cards(self, items: list[CapabilityPresentationDTO]) -> None:
        while self._layout.count() > 1:
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not items:
            if self.viewmodel.total_count == 0:
                empty = EmptyStateWidget(
                    "No Capabilities Registered",
                    "No capabilities were returned by the backend registry.",
                    icon_name=IconName.CAPABILITIES,
                    action_label="Refresh",
                    parent=self._container,
                )
                empty.action_triggered.connect(self.refresh)
            else:
                empty = EmptyStateWidget(
                    "No Matching Capabilities",
                    "No capabilities match your current search or category filter.",
                    icon_name=IconName.SEARCH,
                    action_label="Clear Filters",
                    parent=self._container,
                )
                empty.action_triggered.connect(self.clear_filters)
            self._layout.insertWidget(0, empty)
            return

        for cap in items:
            card = SentinelCard(cap.display_name, cap.description, parent=self._container)
            meta = QHBoxLayout()
            meta.setSpacing(Spacing.SM)

            icon_lbl = QLabel(card)
            icon_lbl.setPixmap(load_svg_icon(IconName.CAPABILITIES, color=ColorTokens.TEXT_SECONDARY, size=14).pixmap(14, 14))
            icon_lbl.setStyleSheet("background: transparent; border: none;")
            meta.addWidget(icon_lbl)

            tone = (
                "success"
                if cap.readiness == ReadinessState.AVAILABLE
                else ("warning" if cap.readiness == ReadinessState.NEEDS_SETUP else "neutral")
            )
            meta.addWidget(SentinelBadge(cap.readiness.value, tone=tone, parent=card))
            meta.addWidget(SentinelBadge(cap.category, tone="neutral", parent=card))
            meta.addWidget(SentinelBadge(f"RISK: {cap.risk_level}", tone="neutral", parent=card))
            if cap.slash_command:
                meta.addWidget(SentinelBadge(cap.slash_command, tone="info", parent=card))
            if cap.configuration_required:
                meta.addWidget(SentinelBadge("NEEDS CONFIG", tone="warning", parent=card))
            meta.addStretch(1)

            inspect_btn = SentinelButton("Inspect Details", variant="ghost", parent=card)
            cap_id = cap.capability_id
            inspect_btn.clicked.connect(lambda _c=False, cid=cap_id: self.viewmodel.select_capability(cid))
            meta.addWidget(inspect_btn)

            card.body_layout().addLayout(meta)
            self._layout.insertWidget(self._layout.count() - 1, card)
