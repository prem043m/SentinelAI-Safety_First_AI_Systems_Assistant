"""7-section grouped navigation sidebar for the SentinelAI four-layer shell."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.gui.animations import animate_int_property
from app.gui.components import SentinelDivider
from app.gui.icons import IconName, load_svg_icon
from app.gui.state import ViewMode
from app.gui.theme import ColorTokens, Radii, Spacing, TypeScale

_EXPANDED_WIDTH = 208
_COLLAPSED_WIDTH = 56


class ShellSidebar(QWidget):
    """Collapsible 7-section navigation sidebar (MAIN + MANAGEMENT)."""

    view_changed = Signal(ViewMode)
    clear_session_requested = Signal()
    new_chat_requested = Signal()
    session_selected = Signal(str)
    session_rename_requested = Signal(str, str)
    session_delete_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ShellSidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(_EXPANDED_WIDTH)
        self._is_collapsed = False
        self._nav_buttons: dict[ViewMode, tuple[QPushButton, str, str]] = {}
        self._section_labels: list[QLabel] = []
        self.setStyleSheet(
            f"#ShellSidebar {{ background-color: {ColorTokens.BG_SIDEBAR}; "
            f"border-right: 1px solid {ColorTokens.BORDER_SUBTLE}; }}"
        )
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.SM, Spacing.MD, Spacing.SM, Spacing.MD)
        root.setSpacing(Spacing.SM)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        nav_container = QWidget()
        nav_layout = QVBoxLayout(nav_container)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)

        self.btn_group = QButtonGroup(self)
        self.btn_group.setExclusive(True)

        # MAIN group
        self._add_section_header(nav_layout, "MAIN")
        self.home_btn = self._add_nav_button(nav_layout, ViewMode.HOME, "Home", IconName.HOME)
        self.workspace_btn = self._add_nav_button(
            nav_layout, ViewMode.WORKSPACE, "Workspace", IconName.WORKSPACE
        )
        self.chat_btn = self._add_nav_button(nav_layout, ViewMode.CHAT, "Chat", IconName.CHAT)

        nav_layout.addSpacing(Spacing.SM)

        # MANAGEMENT group
        self._add_section_header(nav_layout, "MANAGEMENT")
        self.capabilities_btn = self._add_nav_button(
            nav_layout, ViewMode.CAPABILITIES, "Capabilities", IconName.CAPABILITIES
        )
        self.automations_btn = self._add_nav_button(
            nav_layout, ViewMode.AUTOMATIONS, "Automations", IconName.AUTOMATIONS
        )
        self.activity_btn = self._add_nav_button(
            nav_layout, ViewMode.ACTIVITY, "Activity", IconName.ACTIVITY
        )
        self.artifacts_btn = self._add_nav_button(
            nav_layout, ViewMode.ARTIFACTS, "Artifacts", IconName.ARTIFACTS
        )

        nav_layout.addSpacing(Spacing.SM)

        # RECENT CHATS group (Phase 1.5-D ChatStore)
        self._add_section_header(nav_layout, "RECENT CHATS")
        self.new_chat_btn = QPushButton("+ New Chat", self)
        self.new_chat_btn.setAccessibleName("New Chat")
        self.new_chat_btn.setCursor(Qt.PointingHandCursor)
        self.new_chat_btn.setStyleSheet(
            f"QPushButton {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_ACTIVE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.ITEM}px; "
            f"padding: 6px 10px; font-size: {TypeScale.CAPTION_PX}px; font-weight: 600; text-align: left; }}"
            f"QPushButton:hover {{ border-color: {ColorTokens.ACCENT_PRIMARY}; background-color: {ColorTokens.BG_SURFACE}; }}"
        )
        self.new_chat_btn.clicked.connect(self.new_chat_requested.emit)
        nav_layout.addWidget(self.new_chat_btn)

        self._sessions_container = QWidget(nav_container)
        self._sessions_layout = QVBoxLayout(self._sessions_container)
        self._sessions_layout.setContentsMargins(0, 2, 0, 0)
        self._sessions_layout.setSpacing(2)
        nav_layout.addWidget(self._sessions_container)
        self._session_buttons: list[QPushButton] = []

        nav_layout.addStretch(1)
        scroll.setWidget(nav_container)
        root.addWidget(scroll, 1)

        root.addWidget(SentinelDivider(parent=self))

        # Bottom Utilities
        icon_size = QSize(16, 16)
        util_qss = (
            f"QPushButton {{ background: transparent; color: {ColorTokens.TEXT_SECONDARY}; "
            f"text-align: left; padding: 8px 10px; border: none; border-radius: {Radii.ITEM}px; "
            f"font-size: {TypeScale.BODY_PX}px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
        )

        self.clear_btn = QPushButton("Clear Session", self)
        self.clear_btn.setAccessibleName("Clear Session")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setIcon(load_svg_icon(IconName.TRASH, color=ColorTokens.TEXT_SECONDARY, size=16))
        self.clear_btn.setIconSize(icon_size)
        self.clear_btn.setToolTip("Clear current conversation and session history")
        self.clear_btn.setStyleSheet(util_qss)
        self.clear_btn.clicked.connect(self.clear_session_requested.emit)
        root.addWidget(self.clear_btn)

        self.collapse_btn = QPushButton("Collapse", self)
        self.collapse_btn.setAccessibleName("Collapse Sidebar")
        self.collapse_btn.setCursor(Qt.PointingHandCursor)
        self.collapse_btn.setIcon(
            load_svg_icon(IconName.CHEVRON_LEFT, color=ColorTokens.TEXT_SECONDARY, size=16)
        )
        self.collapse_btn.setIconSize(icon_size)
        self.collapse_btn.setToolTip("Collapse or expand navigation sidebar")
        self.collapse_btn.setStyleSheet(util_qss)
        self.collapse_btn.clicked.connect(self.toggle_collapse)
        root.addWidget(self.collapse_btn)

        self.chat_btn.setChecked(True)

    def _add_section_header(self, layout: QVBoxLayout, title: str) -> None:
        lbl = QLabel(title, self)
        lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: 700; letter-spacing: 0.8px; padding: 4px 10px; "
            f"background: transparent; border: none;"
        )
        self._section_labels.append(lbl)
        layout.addWidget(lbl)

    def _add_nav_button(
        self,
        layout: QVBoxLayout,
        mode: ViewMode,
        label: str,
        icon_name: str,
    ) -> QPushButton:
        btn = QPushButton(label, self)
        btn.setAccessibleName(label)
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setIcon(load_svg_icon(icon_name, color=ColorTokens.TEXT_SECONDARY, size=16))
        btn.setIconSize(QSize(16, 16))
        btn.setToolTip(label)
        btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {ColorTokens.TEXT_SECONDARY}; "
            f"text-align: left; padding: 8px 10px; border: none; border-radius: {Radii.ITEM}px; "
            f"font-size: {TypeScale.BODY_PX}px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QPushButton:checked {{ background-color: {ColorTokens.BG_ELEVATED}; "
            f"color: {ColorTokens.TEXT_ACTIVE}; font-weight: 600; "
            f"border-left: 3px solid {ColorTokens.ACCENT_PRIMARY}; }}"
            f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
        )
        btn.clicked.connect(lambda _checked=False, m=mode: self.view_changed.emit(m))
        self.btn_group.addButton(btn)
        self._nav_buttons[mode] = (btn, label, icon_name)
        layout.addWidget(btn)
        return btn

    @property
    def is_collapsed(self) -> bool:
        return self._is_collapsed

    def set_collapsed(self, collapsed: bool, *, animate: bool = True) -> None:
        if self._is_collapsed == collapsed:
            return
        self._is_collapsed = collapsed
        target_w = _COLLAPSED_WIDTH if collapsed else _EXPANDED_WIDTH
        if animate:
            animate_int_property(self, b"maximumWidth", self.width(), target_w, duration_ms=180)
            animate_int_property(self, b"minimumWidth", self.width(), target_w, duration_ms=180)
        else:
            self.setFixedWidth(target_w)

        for lbl in self._section_labels:
            lbl.setVisible(not collapsed)

        self.new_chat_btn.setVisible(not collapsed)
        self._sessions_container.setVisible(not collapsed)

        for btn, label, _icon_name in self._nav_buttons.values():
            btn.setText("" if collapsed else label)

        self.clear_btn.setText("" if collapsed else "Clear Session")
        self.collapse_btn.setText("" if collapsed else "Collapse")
        self.collapse_btn.setIcon(
            load_svg_icon(
                IconName.CHEVRON_RIGHT if collapsed else IconName.CHEVRON_LEFT,
                color=ColorTokens.TEXT_SECONDARY,
                size=16,
            )
        )

    def toggle_collapse(self) -> None:
        self.set_collapsed(not self._is_collapsed)

    def set_active_view(self, mode: ViewMode) -> None:
        if mode in self._nav_buttons:
            self._nav_buttons[mode][0].setChecked(True)
        else:
            # e.g. ViewMode.SETTINGS opened from top bar: uncheck nav rail buttons
            self.btn_group.setExclusive(False)
            for btn, _, _ in self._nav_buttons.values():
                btn.setChecked(False)
            self.btn_group.setExclusive(True)

        for m, (btn, _label, icon_name) in self._nav_buttons.items():
            color = ColorTokens.ACCENT_PRIMARY if m == mode else ColorTokens.TEXT_SECONDARY
            btn.setIcon(load_svg_icon(icon_name, color=color, size=16))

    def set_sessions(self, sessions: list[object], active_session_id: str | None = None) -> None:
        """Populate Recent Chats buttons with switch, rename, and delete actions."""
        for btn in self._session_buttons:
            self._sessions_layout.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        self._session_buttons.clear()

        for sess in sessions[:12]:
            sid = str(getattr(sess, "id", ""))
            title = str(getattr(sess, "title", "New Chat"))
            is_active = bool(active_session_id and sid == active_session_id)
            btn = QPushButton(title, self._sessions_container)
            btn.setToolTip(f"{title} (Right-click to rename or delete)")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setCheckable(True)
            btn.setChecked(is_active)
            btn.setStyleSheet(
                f"QPushButton {{ background: {'rgba(66, 217, 255, 0.12)' if is_active else 'transparent'}; "
                f"color: {ColorTokens.TEXT_ACTIVE if is_active else ColorTokens.TEXT_SECONDARY}; "
                f"text-align: left; padding: 5px 8px; border: none; border-radius: {Radii.ITEM}px; "
                f"font-size: {TypeScale.CAPTION_PX}px; }}"
                f"QPushButton:hover {{ background-color: {ColorTokens.BG_SURFACE}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            )
            btn.clicked.connect(lambda _c=False, x=sid: self.session_selected.emit(x))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, x=sid, t=title: self._show_session_menu(b, pos, x, t)
            )
            self._sessions_layout.addWidget(btn)
            self._session_buttons.append(btn)

    def _show_session_menu(self, btn: QPushButton, pos, session_id: str, current_title: str) -> None:
        menu = QMenu(btn)
        rename_act = menu.addAction("Rename")
        delete_act = menu.addAction("Delete")
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen == rename_act:
            new_title, ok = QInputDialog.getText(self, "Rename Chat", "Session title:", text=current_title)
            if ok and new_title.strip():
                self.session_rename_requested.emit(session_id, new_title.strip())
        elif chosen == delete_act:
            self.session_delete_requested.emit(session_id)
