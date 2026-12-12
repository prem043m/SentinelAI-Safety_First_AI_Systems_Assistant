"""Navigation Sidebar for Sentinel Command Center."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.gui.icons import IconName, load_svg_icon
from app.gui.state import ViewMode
from app.gui.theme import Theme


class Sidebar(QWidget):
    """Collapsible navigation sidebar with view switching."""

    view_changed = Signal(ViewMode)
    clear_session_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(180)
        self._is_collapsed = False
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 14)
        layout.setSpacing(6)

        self.btn_group = QButtonGroup(self)
        self.btn_group.setExclusive(True)

        # Navigation buttons
        icon_size = QSize(16, 16)

        self.chat_btn = QPushButton("Chat")
        self.chat_btn.setObjectName("NavButton")
        self.chat_btn.setIcon(load_svg_icon(IconName.CHAT))
        self.chat_btn.setIconSize(icon_size)
        self.chat_btn.setCheckable(True)
        self.chat_btn.setChecked(True)
        self.chat_btn.clicked.connect(lambda: self.view_changed.emit(ViewMode.CHAT))
        self.btn_group.addButton(self.chat_btn)
        layout.addWidget(self.chat_btn)

        self.workflows_btn = QPushButton("Workflows")
        self.workflows_btn.setObjectName("NavButton")
        self.workflows_btn.setIcon(load_svg_icon(IconName.WORKFLOWS))
        self.workflows_btn.setIconSize(icon_size)
        self.workflows_btn.setCheckable(True)
        self.workflows_btn.clicked.connect(lambda: self.view_changed.emit(ViewMode.WORKFLOWS))
        self.btn_group.addButton(self.workflows_btn)
        layout.addWidget(self.workflows_btn)

        self.artifacts_btn = QPushButton("Artifacts")
        self.artifacts_btn.setObjectName("NavButton")
        self.artifacts_btn.setIcon(load_svg_icon(IconName.ARTIFACTS))
        self.artifacts_btn.setIconSize(icon_size)
        self.artifacts_btn.setCheckable(True)
        self.artifacts_btn.clicked.connect(lambda: self.view_changed.emit(ViewMode.ARTIFACTS))
        self.btn_group.addButton(self.artifacts_btn)
        layout.addWidget(self.artifacts_btn)

        self.activity_btn = QPushButton("Activity")
        self.activity_btn.setObjectName("NavButton")
        self.activity_btn.setIcon(load_svg_icon(IconName.ACTIVITY))
        self.activity_btn.setIconSize(icon_size)
        self.activity_btn.setCheckable(True)
        self.activity_btn.clicked.connect(lambda: self.view_changed.emit(ViewMode.ACTIVITY))
        self.btn_group.addButton(self.activity_btn)
        layout.addWidget(self.activity_btn)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setObjectName("NavButton")
        self.settings_btn.setIcon(load_svg_icon(IconName.SETTINGS))
        self.settings_btn.setIconSize(icon_size)
        self.settings_btn.setCheckable(True)
        self.settings_btn.clicked.connect(lambda: self.view_changed.emit(ViewMode.SETTINGS))
        self.btn_group.addButton(self.settings_btn)
        layout.addWidget(self.settings_btn)

        layout.addStretch()

        # Bottom Utilities
        self.clear_btn = QPushButton("Clear Session")
        self.clear_btn.setObjectName("SecondaryButton")
        self.clear_btn.setIcon(load_svg_icon(IconName.TRASH))
        self.clear_btn.setIconSize(icon_size)
        self.clear_btn.setToolTip("Clear conversation context and session history")
        self.clear_btn.clicked.connect(self.clear_session_requested.emit)
        layout.addWidget(self.clear_btn)

        self.collapse_btn = QPushButton("Collapse")
        self.collapse_btn.setObjectName("SecondaryButton")
        self.collapse_btn.setIcon(load_svg_icon(IconName.CHEVRON_LEFT))
        self.collapse_btn.setIconSize(icon_size)
        self.collapse_btn.clicked.connect(self._toggle_collapse)
        layout.addWidget(self.collapse_btn)

    def _toggle_collapse(self) -> None:
        if self._is_collapsed:
            self.setFixedWidth(180)
            self.chat_btn.setText("Chat")
            self.workflows_btn.setText("Workflows")
            self.artifacts_btn.setText("Artifacts")
            self.activity_btn.setText("Activity")
            self.settings_btn.setText("Settings")
            self.clear_btn.setText("Clear Session")
            self.collapse_btn.setText("Collapse")
            self.collapse_btn.setIcon(load_svg_icon(IconName.CHEVRON_LEFT))
            self._is_collapsed = False
        else:
            self.setFixedWidth(56)
            self.chat_btn.setText("")
            self.workflows_btn.setText("")
            self.artifacts_btn.setText("")
            self.activity_btn.setText("")
            self.settings_btn.setText("")
            self.clear_btn.setText("")
            self.collapse_btn.setText("")
            self.collapse_btn.setIcon(load_svg_icon(IconName.CHEVRON_RIGHT))
            self._is_collapsed = True

    def set_active_view(self, mode: ViewMode) -> None:
        """Synchronize checked button with the active ViewMode."""
        mapping = {
            ViewMode.CHAT: self.chat_btn,
            ViewMode.WORKFLOWS: self.workflows_btn,
            ViewMode.ARTIFACTS: self.artifacts_btn,
            ViewMode.ACTIVITY: self.activity_btn,
            ViewMode.SETTINGS: self.settings_btn,
        }
        btn = mapping.get(mode)
        if btn is not None:
            btn.setChecked(True)
