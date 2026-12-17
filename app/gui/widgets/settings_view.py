"""Settings and Diagnostics View for Sentinel Command Center.

Implements Section 18 & Archon Phase A7:
- Archon Filesystem Sandbox Management (view, add, remove, clear approved roots)
- Real configuration readouts from app.config.settings
- Policy engine status and version
- Context budget parameters
- Diagnostics and log folder access
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.config.settings import (
    MAX_ARTIFACT_CHARS,
    MAX_HISTORY_MESSAGES,
    MAX_TOTAL_CONTEXT_CHARS,
    MAX_WORKFLOW_STEPS,
    MODEL_NAME,
    OLLAMA_URL,
    REQUEST_TIMEOUT,
)
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale
from app.policy.version import POLICY_VERSION
from app.tools.filesystem.sandbox import SandboxValidationError

if TYPE_CHECKING:
    from app.gui.controllers.gui_controller import GuiController

logger = logging.getLogger("SentinelAI.SettingsView")


class AddSandboxRootDialog(QDialog):
    """Dialog allowing user to configure permissions for a proposed sandbox root."""

    def __init__(self, folder_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.folder_path = folder_path
        self.setWindowTitle("Configure Sandbox Root Permissions")
        self.resize(460, 220)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hdr = QLabel("<b>Authorize Filesystem Root</b>")
        hdr.setStyleSheet(f"font-size: 13px; color: {Theme.ACCENT_PRIMARY};")
        layout.addWidget(hdr)

        path_lbl = QLabel(f"Selected Directory:<br><code>{self.folder_path}</code>")
        path_lbl.setWordWrap(True)
        path_lbl.setStyleSheet(f"background-color: {Theme.BG_INPUT}; padding: 8px; border-radius: 4px; font-family: {Theme.MONO_FONT}; font-size: 11px;")
        layout.addWidget(path_lbl)

        perm_hdr = QLabel("Permissions:")
        perm_hdr.setStyleSheet("font-weight: 600; font-size: 12px;")
        layout.addWidget(perm_hdr)

        self.read_chk = QCheckBox("Read Access (Required)")
        self.read_chk.setChecked(True)
        self.read_chk.setEnabled(False)
        layout.addWidget(self.read_chk)

        self.write_chk = QCheckBox("Write Access (Allows tools to create and modify files)")
        self.write_chk.setChecked(False)
        self._apply_capability_gate(self.write_chk, "write")
        layout.addWidget(self.write_chk)

        self.delete_chk = QCheckBox("Delete Access (Allows tools to remove files — High Risk)")
        self.delete_chk.setChecked(False)
        self._apply_capability_gate(self.delete_chk, "delete")
        layout.addWidget(self.delete_chk)

        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.button(QDialogButtonBox.Ok).setText("Authorize Root")
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    @staticmethod
    def _apply_capability_gate(checkbox: "QCheckBox", permission: str) -> None:
        """Disable permissions that no tool can exercise yet (single source: ManifestRegistry)."""
        from app.policy.rules import get_default_registry

        supported = get_default_registry().supported_filesystem_permissions()
        if not supported.get(permission, False):
            checkbox.setChecked(False)
            checkbox.setEnabled(False)
            checkbox.setText(checkbox.text().split(" (")[0] + " — not yet supported")
            checkbox.setToolTip(
                "SentinelAI's filesystem tool currently supports read and list only. "
                "This permission will be available when the operation is implemented."
            )

    @property
    def permissions(self) -> tuple[bool, bool, bool]:
        """Return (readable, writable, deletable)."""
        return (
            True,
            self.write_chk.isChecked(),
            self.delete_chk.isChecked(),
        )


class SandboxRootRow(QFrame):
    """Row widget representing an approved sandbox root in the Settings panel."""

    def __init__(
        self,
        root_data: dict[str, Any],
        on_remove: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.root_data = root_data
        self.on_remove = on_remove
        self.setObjectName("ContentCard")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        path_str = self.root_data.get("path", "")
        path_lbl = QLabel(path_str)
        path_lbl.setMinimumHeight(20)
        path_lbl.setStyleSheet(f"font-family: {Theme.MONO_FONT}; font-size: 12px; color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
        path_lbl.setWordWrap(True)
        layout.addWidget(path_lbl, 1)

        # Permission badges
        if self.root_data.get("readable", True):
            r_badge = QLabel("READ")
            r_badge.setStyleSheet(f"background-color: #064e3b; color: {Theme.STATUS_ONLINE}; border-radius: 3px; padding: 2px 6px; font-size: 10px; font-weight: 700;")
            layout.addWidget(r_badge)

        if self.root_data.get("writable", False):
            w_badge = QLabel("WRITE")
            w_badge.setStyleSheet(
                f"background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_ACTIVE}; "
                f"border: 1px solid {ColorTokens.ACCENT_PRIMARY}; border-radius: 3px; "
                f"padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )
            layout.addWidget(w_badge)

        if self.root_data.get("deletable", False):
            d_badge = QLabel("DELETE")
            d_badge.setStyleSheet(f"background-color: #7f1d1d; color: {Theme.STATUS_ERROR}; border-radius: 3px; padding: 2px 6px; font-size: 10px; font-weight: 700;")
            layout.addWidget(d_badge)

        # Remove button
        remove_btn = QPushButton("Remove")
        remove_btn.setObjectName("SecondaryButton")
        remove_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        remove_btn.clicked.connect(lambda: self.on_remove(path_str))
        layout.addWidget(remove_btn)


class SettingsView(QWidget):
    """6-section configuration center for General, Models, Appearance, Privacy & Security, Performance, and Diagnostics."""

    details_mode_changed = Signal(str)
    appearance_changed = Signal(str, str)  # accent_hex, density
    landing_page_changed = Signal(str)

    _KEY_EXECUTION_DETAILS_MODE = "chat/execution_details_mode"
    _KEY_LANDING_PAGE = "app/default_landing_page"
    _KEY_ACCENT_COLOR = "appearance/accent_color"
    _KEY_DENSITY = "appearance/density"

    _SECTION_NAMES = (
        "General",
        "Models & Providers",
        "Appearance",
        "Privacy & Security",
        "Performance",
        "Diagnostics",
    )

    def __init__(
        self,
        controller: GuiController | None = None,
        parent: QWidget | None = None,
        *,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller or getattr(parent, "controller", None)
        self._qsettings = settings or QSettings("SentinelAI", "Desktop")
        self._root_rows: list[QWidget] = []
        self._section_buttons: dict[str, QPushButton] = {}
        self._section_indices: dict[str, int] = {}
        self._perf_labels: dict[str, QLabel] = {}
        self._diag_labels: dict[str, QLabel] = {}
        self._init_ui()

        if self.controller is not None and hasattr(self.controller, "sandbox_updated"):
            self.controller.sandbox_updated.connect(self.refresh_sandbox)

        self.refresh_sandbox()
        self.refresh_credential_status()
        self.refresh_performance()
        self.refresh_diagnostics()

    def switch_section(self, name: str) -> None:
        idx = self._section_indices.get(name)
        if idx is None:
            return
        self.section_stack.setCurrentIndex(idx)
        btn = self._section_buttons.get(name)
        if btn is not None:
            btn.setChecked(True)
        if name == "Performance":
            self.refresh_performance()
        elif name == "Diagnostics":
            self.refresh_diagnostics()
        elif name == "Models & Providers":
            self._refresh_models_for_selected_provider()
        elif name == "Privacy & Security":
            self.refresh_sandbox()
            self.refresh_credential_status()

    @staticmethod
    def _wrap_page(widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("ChatScroll")
        scroll.setWidget(widget)
        return scroll

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(Spacing.LG, Spacing.LG, Spacing.LG, Spacing.LG)
        main_layout.setSpacing(Spacing.MD)

        title_lbl = QLabel("Settings & Configuration")
        title_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.PAGE_TITLE_PX}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        main_layout.addWidget(title_lbl)

        body = QHBoxLayout()
        body.setSpacing(Spacing.MD)

        # Left 6-section navigation rail
        nav_frame = QFrame(self)
        nav_frame.setFixedWidth(180)
        nav_frame.setStyleSheet(
            f"QFrame {{ background-color: {ColorTokens.BG_SURFACE}; border: 1px solid {ColorTokens.BORDER_SUBTLE}; "
            f"border-radius: {Radii.CARD}px; }}"
        )
        nav_layout = QVBoxLayout(nav_frame)
        nav_layout.setContentsMargins(Spacing.SM, Spacing.SM, Spacing.SM, Spacing.SM)
        nav_layout.setSpacing(4)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        nav_btn_qss = (
            f"QPushButton {{ background: transparent; color: {ColorTokens.TEXT_SECONDARY}; "
            f"text-align: left; padding: 8px 10px; border: none; border-radius: {Radii.BUTTON}px; "
            f"font-size: {TypeScale.BODY_PX}px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {ColorTokens.BG_HOVER}; color: {ColorTokens.TEXT_PRIMARY}; }}"
            f"QPushButton:checked {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_ACTIVE}; "
            f"border-left: 3px solid {ColorTokens.ACCENT_PRIMARY}; font-weight: 600; }}"
            f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
        )

        self.section_stack = QStackedWidget(self)

        combo_qss = (
            f"QComboBox {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: 6px; padding: 5px 10px; }}"
        )

        # ── 1. General ──────────────────────────────────────────────
        gen_page, gen_layout = self._make_section_page("General", "Supported application and chat preferences.")

        gen_card = QFrame()
        gen_card.setObjectName("ContentCard")
        gc_layout = QVBoxLayout(gen_card)
        gc_layout.setSpacing(10)

        det_row = QHBoxLayout()
        det_lbl = QLabel("Chat Execution Details:")
        det_lbl.setStyleSheet("background: transparent; border: none;")
        det_row.addWidget(det_lbl)
        self.details_mode_combo = QComboBox()
        self.details_mode_combo.setAccessibleName("Execution Details Mode")
        self.details_mode_combo.addItems(["Auto", "Always", "Never"])
        saved_mode = str(self._qsettings.value(self._KEY_EXECUTION_DETAILS_MODE, "Auto"))
        if saved_mode not in ("Auto", "Always", "Never"):
            saved_mode = "Auto"
        self.details_mode_combo.setCurrentText(saved_mode)
        self.details_mode_combo.setStyleSheet(combo_qss)
        self.details_mode_combo.currentTextChanged.connect(self._on_details_mode_changed)
        det_row.addWidget(self.details_mode_combo)
        det_row.addStretch(1)
        gc_layout.addLayout(det_row)

        land_row = QHBoxLayout()
        land_lbl = QLabel("Default Landing View:")
        land_lbl.setStyleSheet("background: transparent; border: none;")
        land_row.addWidget(land_lbl)
        self.landing_page_combo = QComboBox()
        self.landing_page_combo.setAccessibleName("Default Landing View")
        self.landing_page_combo.addItems(["Chat", "Home", "Workspace", "Activity"])
        saved_land = str(self._qsettings.value(self._KEY_LANDING_PAGE, "Chat"))
        if saved_land not in ("Chat", "Home", "Workspace", "Activity"):
            saved_land = "Chat"
        self.landing_page_combo.setCurrentText(saved_land)
        self.landing_page_combo.setStyleSheet(combo_qss)
        self.landing_page_combo.currentTextChanged.connect(self._on_landing_page_changed)
        land_row.addWidget(self.landing_page_combo)
        land_row.addStretch(1)
        gc_layout.addLayout(land_row)
        gen_layout.addWidget(gen_card)

        ctx_card = QFrame()
        ctx_card.setObjectName("ContentCard")
        ctx_layout = QVBoxLayout(ctx_card)
        ctx_layout.setSpacing(6)
        ctx_hdr = QLabel("<b>Context & Runtime Limits (Read-Only)</b>")
        ctx_hdr.setStyleSheet(f"font-size: 13px; color: {ColorTokens.TEXT_PRIMARY}; background: transparent; border: none;")
        ctx_layout.addWidget(ctx_hdr)
        ctx_layout.addWidget(QLabel(f"Max History Messages: <code>{MAX_HISTORY_MESSAGES}</code>"))
        ctx_layout.addWidget(QLabel(f"Max Artifact Characters: <code>{MAX_ARTIFACT_CHARS}</code>"))
        ctx_layout.addWidget(QLabel(f"Total Context Budget: <code>{MAX_TOTAL_CONTEXT_CHARS} characters</code>"))
        ctx_layout.addWidget(QLabel(f"Ollama Base URL: <code>{OLLAMA_URL}</code> · Timeout: <code>{REQUEST_TIMEOUT}s</code>"))
        gen_layout.addWidget(ctx_card)
        gen_layout.addStretch(1)
        self._register_section("General", self._wrap_page(gen_page), nav_layout, nav_btn_qss)

        # ── 2. Models & Providers ───────────────────────────────────
        mod_page, mod_layout = self._make_section_page(
            "Models & Providers",
            "Discover and switch providers. Only verified text-generation models are selectable for Chat & Planner.",
        )

        ai_card = QFrame()
        ai_card.setObjectName("ContentCard")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setSpacing(10)

        prov_row = QHBoxLayout()
        prov_lbl = QLabel("Provider:")
        prov_lbl.setStyleSheet("background: transparent; border: none;")
        prov_row.addWidget(prov_lbl)
        self.provider_combo = QComboBox()
        self.provider_combo.setAccessibleName("LLM Provider")
        self.provider_combo.setMinimumWidth(220)
        self.provider_combo.setStyleSheet(combo_qss)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_selected)
        prov_row.addWidget(self.provider_combo, 1)
        ai_layout.addLayout(prov_row)

        self.provider_status_lbl = QLabel("")
        self.provider_status_lbl.setWordWrap(True)
        self.provider_status_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;"
        )
        ai_layout.addWidget(self.provider_status_lbl)

        model_row = QHBoxLayout()
        model_lbl = QLabel("Text Model:")
        model_lbl.setStyleSheet("background: transparent; border: none;")
        model_row.addWidget(model_lbl)
        self.model_combo = QComboBox()
        self.model_combo.setAccessibleName("LLM Model")
        self.model_combo.setMinimumWidth(220)
        self.model_combo.setStyleSheet(combo_qss)
        model_row.addWidget(self.model_combo, 1)

        self.refresh_models_btn = QPushButton("Refresh Models")
        self.refresh_models_btn.setObjectName("SecondaryButton")
        self.refresh_models_btn.clicked.connect(self._refresh_models_for_selected_provider)
        model_row.addWidget(self.refresh_models_btn)
        ai_layout.addLayout(model_row)

        ai_btn_row = QHBoxLayout()
        self.apply_model_btn = QPushButton("Apply Model")
        self.apply_model_btn.setObjectName("PrimaryButton")
        self.apply_model_btn.setStyleSheet(
            f"background-color: {Theme.ACCENT_PRIMARY}; color: {ColorTokens.BG_APP}; font-weight: 700;"
        )
        self.apply_model_btn.clicked.connect(self._apply_selected_model)
        ai_btn_row.addWidget(self.apply_model_btn)

        self.test_conn_btn = QPushButton("Test Connection")
        self.test_conn_btn.setObjectName("SecondaryButton")
        self.test_conn_btn.clicked.connect(self._test_provider_connection)
        ai_btn_row.addWidget(self.test_conn_btn)

        self.reload_env_btn = QPushButton("Reload .env")
        self.reload_env_btn.setObjectName("SecondaryButton")
        self.reload_env_btn.clicked.connect(self._reload_env_config)
        ai_btn_row.addWidget(self.reload_env_btn)
        ai_btn_row.addStretch()
        ai_layout.addLayout(ai_btn_row)

        self.model_feedback_lbl = QLabel("")
        self.model_feedback_lbl.setWordWrap(True)
        self.model_feedback_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;"
        )
        ai_layout.addWidget(self.model_feedback_lbl)

        self.excluded_models_lbl = QLabel("")
        self.excluded_models_lbl.setWordWrap(True)
        self.excluded_models_lbl.setVisible(False)
        self.excluded_models_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;"
        )
        ai_layout.addWidget(self.excluded_models_lbl)

        mod_layout.addWidget(ai_card)
        mod_layout.addStretch(1)
        self._init_provider_selector()
        self._register_section("Models & Providers", self._wrap_page(mod_page), nav_layout, nav_btn_qss)

        # ── 3. Appearance ───────────────────────────────────────────
        app_page, app_layout = self._make_section_page(
            "Appearance",
            "Mercury theme tokens and supported density preferences.",
        )
        app_card = QFrame()
        app_card.setObjectName("ContentCard")
        ac_layout = QVBoxLayout(app_card)
        ac_layout.setSpacing(10)

        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.setAccessibleName("Theme Selector")
        self.theme_combo.addItems(["Mercury Dark (Active)", "Light Theme (Planned — Unavailable)", "System (Planned — Unavailable)"])
        self.theme_combo.model().item(1).setEnabled(False)
        self.theme_combo.model().item(2).setEnabled(False)
        self.theme_combo.setStyleSheet(combo_qss)
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch(1)
        ac_layout.addLayout(theme_row)

        acc_row = QHBoxLayout()
        acc_row.addWidget(QLabel("Accent Token:"))
        self.accent_combo = QComboBox()
        self.accent_combo.setAccessibleName("Accent Color")
        self.accent_combo.addItem("Electric Cyan (#42D9FF)", ColorTokens.ACCENT_PRIMARY)
        self.accent_combo.addItem("Ice Blue (#B5F3FF)", ColorTokens.ACCENT_SECONDARY)
        self.accent_combo.addItem("Titanium Silver (#AAB8C8)", ColorTokens.TEXT_SECONDARY)
        saved_accent = str(self._qsettings.value(self._KEY_ACCENT_COLOR, ColorTokens.ACCENT_PRIMARY))
        a_idx = self.accent_combo.findData(saved_accent)
        self.accent_combo.setCurrentIndex(a_idx if a_idx >= 0 else 0)
        self.accent_combo.setStyleSheet(combo_qss)
        self.accent_combo.currentIndexChanged.connect(self._on_appearance_changed)
        acc_row.addWidget(self.accent_combo)
        acc_row.addStretch(1)
        ac_layout.addLayout(acc_row)

        den_row = QHBoxLayout()
        den_row.addWidget(QLabel("Interface Density:"))
        self.density_combo = QComboBox()
        self.density_combo.setAccessibleName("Interface Density")
        self.density_combo.addItems(["Standard", "Compact"])
        saved_density = str(self._qsettings.value(self._KEY_DENSITY, "Standard"))
        if saved_density not in ("Standard", "Compact"):
            saved_density = "Standard"
        self.density_combo.setCurrentText(saved_density)
        self.density_combo.setStyleSheet(combo_qss)
        self.density_combo.currentTextChanged.connect(self._on_appearance_changed)
        den_row.addWidget(self.density_combo)
        den_row.addStretch(1)
        ac_layout.addLayout(den_row)

        app_layout.addWidget(app_card)
        app_layout.addStretch(1)
        self._register_section("Appearance", self._wrap_page(app_page), nav_layout, nav_btn_qss)

        # ── 4. Privacy & Security ───────────────────────────────────
        sec_page, sec_layout = self._make_section_page(
            "Privacy & Security",
            "Mandatory security enforcement, Archon sandbox roots, and Windows Credential Manager.",
        )

        # 4a. Locked Mandatory Enforcement
        enf_card = QFrame()
        enf_card.setObjectName("ContentCard")
        enf_layout = QVBoxLayout(enf_card)
        enf_layout.setSpacing(6)
        enf_hdr = QLabel("<b>Mandatory Security Controls (Enforced / Locked)</b>")
        enf_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.STATUS_ONLINE}; background: transparent; border: none;")
        enf_layout.addWidget(enf_hdr)
        enf_layout.addWidget(QLabel(f"Policy Engine: <b>ACTIVE & LOCKED</b> (<code>v{POLICY_VERSION}</code>, max {MAX_WORKFLOW_STEPS} steps)"))
        enf_layout.addWidget(QLabel("Archon Filesystem Authority: <b>ENFORCED (Deny-by-Default)</b>"))
        enf_layout.addWidget(QLabel("Confirmation & Consent Nonces: <b>ENFORCED (Single-use, 300s TTL)</b>"))
        enf_layout.addWidget(QLabel("Audit & Secret Redaction: <b>ACTIVE</b>"))
        sec_layout.addWidget(enf_card)

        # 4b. Archon Sandbox Roots
        sandbox_card = QFrame()
        sandbox_card.setObjectName("ContentCard")
        self.sandbox_layout = QVBoxLayout(sandbox_card)
        self.sandbox_layout.setSpacing(10)

        sb_header_layout = QHBoxLayout()
        sb_hdr = QLabel("<b>Archon Approved Sandbox Roots</b>")
        sb_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.ACCENT_PRIMARY}; background: transparent; border: none;")
        sb_header_layout.addWidget(sb_hdr)
        sb_header_layout.addStretch()
        self.sb_status_pill = QLabel("● Initializing...")
        self.sb_status_pill.setStyleSheet(
            f"background-color: {Theme.BG_INPUT}; color: {Theme.TEXT_MUTED}; border-radius: 8px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )
        sb_header_layout.addWidget(self.sb_status_pill)
        self.sandbox_layout.addLayout(sb_header_layout)

        self.roots_container = QWidget()
        self.roots_layout = QVBoxLayout(self.roots_container)
        self.roots_layout.setContentsMargins(0, 4, 0, 4)
        self.roots_layout.setSpacing(6)
        self.sb_empty_lbl = QLabel("No approved roots. All filesystem access is strictly denied (Deny All).")
        self.sb_empty_lbl.setStyleSheet(f"color: {Theme.STATUS_WARNING}; font-style: italic; font-size: 12px; padding: 12px;")
        self.sb_empty_lbl.setAlignment(Qt.AlignCenter)
        self.roots_layout.addWidget(self.sb_empty_lbl)
        self.sandbox_layout.addWidget(self.roots_container)

        sb_btn_row = QHBoxLayout()
        self.add_root_btn = QPushButton("+ Add Approved Root")
        self.add_root_btn.setObjectName("PrimaryButton")
        self.add_root_btn.setStyleSheet(
            f"background-color: {Theme.ACCENT_PRIMARY}; color: {ColorTokens.BG_APP}; font-weight: 700;"
        )
        self.add_root_btn.clicked.connect(self._add_root_dialog)
        sb_btn_row.addWidget(self.add_root_btn)

        self.clear_roots_btn = QPushButton("Clear All Roots")
        self.clear_roots_btn.setObjectName("SecondaryButton")
        self.clear_roots_btn.clicked.connect(self._clear_all_roots)
        sb_btn_row.addWidget(self.clear_roots_btn)
        sb_btn_row.addStretch()
        self.sandbox_layout.addLayout(sb_btn_row)
        sec_layout.addWidget(sandbox_card)

        # 4c. Windows Credential Manager (Gemini API Key)
        cred_card = QFrame()
        cred_card.setObjectName("ContentCard")
        cred_layout = QVBoxLayout(cred_card)
        cred_layout.setSpacing(8)
        cred_hdr = QLabel("<b>Cloud Provider Credentials (Windows Credential Manager)</b>")
        cred_hdr.setStyleSheet(f"font-size: 13px; color: {ColorTokens.TEXT_PRIMARY}; background: transparent; border: none;")
        cred_layout.addWidget(cred_hdr)

        self.cred_status_lbl = QLabel("Checking credential status...")
        self.cred_status_lbl.setWordWrap(True)
        self.cred_status_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;")
        cred_layout.addWidget(self.cred_status_lbl)

        cred_input_row = QHBoxLayout()
        self.cred_input = QLineEdit()
        self.cred_input.setAccessibleName("Gemini API Key Input")
        self.cred_input.setEchoMode(QLineEdit.Password)
        self.cred_input.setPlaceholderText("Enter GEMINI_API_KEY (stored masked in Windows Credential Manager)")
        self.cred_input.setStyleSheet(
            f"QLineEdit {{ background-color: {ColorTokens.BG_APP}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: 6px; padding: 6px 10px; }}"
        )
        cred_input_row.addWidget(self.cred_input, 1)

        self.save_cred_btn = QPushButton("Save to Credential Manager")
        self.save_cred_btn.setObjectName("PrimaryButton")
        self.save_cred_btn.setStyleSheet(
            f"background-color: {Theme.ACCENT_PRIMARY}; color: {ColorTokens.BG_APP}; font-weight: 700;"
        )
        self.save_cred_btn.clicked.connect(self._save_gemini_credential)
        cred_input_row.addWidget(self.save_cred_btn)
        cred_layout.addLayout(cred_input_row)

        cred_action_row = QHBoxLayout()
        self.migrate_cred_btn = QPushButton("Migrate .env Key to Credential Manager")
        self.migrate_cred_btn.setObjectName("SecondaryButton")
        self.migrate_cred_btn.clicked.connect(self._migrate_gemini_credential)
        cred_action_row.addWidget(self.migrate_cred_btn)

        self.delete_cred_btn = QPushButton("Delete Stored Credential")
        self.delete_cred_btn.setObjectName("SecondaryButton")
        self.delete_cred_btn.clicked.connect(self._delete_gemini_credential)
        cred_action_row.addWidget(self.delete_cred_btn)
        cred_action_row.addStretch()
        cred_layout.addLayout(cred_action_row)

        self.cred_feedback_lbl = QLabel("")
        self.cred_feedback_lbl.setWordWrap(True)
        self.cred_feedback_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
        cred_layout.addWidget(self.cred_feedback_lbl)

        sec_layout.addWidget(cred_card)
        sec_layout.addStretch(1)
        self._register_section("Privacy & Security", self._wrap_page(sec_page), nav_layout, nav_btn_qss)

        # ── 5. Performance ──────────────────────────────────────────
        perf_page, perf_layout = self._make_section_page(
            "Performance",
            "On-demand real system and active model telemetry (no background polling).",
        )
        perf_card = QFrame()
        perf_card.setObjectName("ContentCard")
        pc_layout = QVBoxLayout(perf_card)
        pc_layout.setSpacing(6)

        for key, label in (
            ("provider_name", "Provider"),
            ("model_name", "Active Model"),
            ("ram_usage", "System Memory"),
            ("cpu_cores", "CPU"),
            ("gpu_usage", "GPU Telemetry"),
            ("token_throughput", "Token Throughput"),
        ):
            lbl = QLabel(f"<b>{label}:</b> Loading...")
            lbl.setWordWrap(True)
            self._perf_labels[key] = lbl
            pc_layout.addWidget(lbl)

        self.refresh_perf_btn = QPushButton("Refresh Metrics")
        self.refresh_perf_btn.setObjectName("SecondaryButton")
        self.refresh_perf_btn.clicked.connect(self.refresh_performance)
        pc_layout.addWidget(self.refresh_perf_btn, alignment=Qt.AlignLeft)
        perf_layout.addWidget(perf_card)
        perf_layout.addStretch(1)
        self._register_section("Performance", self._wrap_page(perf_page), nav_layout, nav_btn_qss)

        # ── 6. Diagnostics ──────────────────────────────────────────
        diag_page, diag_layout = self._make_section_page(
            "Diagnostics",
            "Redacted runtime diagnostics, environment metadata, and log directory access.",
        )
        diag_card = QFrame()
        diag_card.setObjectName("ContentCard")
        dc_layout = QVBoxLayout(diag_card)
        dc_layout.setSpacing(6)

        for key, label in (
            ("app_version", "SentinelAI Version"),
            ("python_version", "Python"),
            ("os_platform", "Operating System"),
            ("provider", "Active Provider"),
            ("model", "Active Model"),
            ("provider_ready", "Provider Readiness"),
            ("sandbox_roots_count", "Approved Sandbox Roots"),
            ("data_dir", "Data Directory"),
            ("last_error", "Last Diagnostic Error"),
        ):
            lbl = QLabel(f"<b>{label}:</b> Loading...")
            lbl.setWordWrap(True)
            self._diag_labels[key] = lbl
            dc_layout.addWidget(lbl)

        btn_row = QHBoxLayout()
        self.refresh_diag_btn = QPushButton("Refresh Diagnostics")
        self.refresh_diag_btn.setObjectName("SecondaryButton")
        self.refresh_diag_btn.clicked.connect(self.refresh_diagnostics)
        btn_row.addWidget(self.refresh_diag_btn)

        open_logs_btn = QPushButton("Open Logs Folder")
        open_logs_btn.setObjectName("SecondaryButton")
        open_logs_btn.clicked.connect(self._open_logs_folder)
        btn_row.addWidget(open_logs_btn)
        btn_row.addStretch()
        dc_layout.addLayout(btn_row)
        diag_layout.addWidget(diag_card)
        diag_layout.addStretch(1)
        self._register_section("Diagnostics", self._wrap_page(diag_page), nav_layout, nav_btn_qss)

        nav_layout.addStretch(1)
        body.addWidget(nav_frame)
        body.addWidget(self.section_stack, 1)
        main_layout.addLayout(body, 1)

        self.switch_section("General")

    @staticmethod
    def _make_section_page(title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, Spacing.SM, 0)
        layout.setSpacing(Spacing.MD)
        hdr = QLabel(title, page)
        hdr.setStyleSheet(
            f"color: {ColorTokens.TEXT_PRIMARY}; font-size: {TypeScale.SECTION_HEADER_PX + 2}px; "
            f"font-weight: 700; background: transparent; border: none;"
        )
        layout.addWidget(hdr)
        sub = QLabel(subtitle, page)
        sub.setWordWrap(True)
        sub.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(sub)
        return page, layout

    def _register_section(
        self,
        name: str,
        page_widget: QWidget,
        nav_layout: QVBoxLayout,
        btn_qss: str,
    ) -> None:
        idx = self.section_stack.addWidget(page_widget)
        self._section_indices[name] = idx
        btn = QPushButton(name.replace("&", "&&"), self)
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(btn_qss)
        btn.clicked.connect(lambda _c=False, n=name: self.switch_section(n))
        self._nav_group.addButton(btn)
        self._section_buttons[name] = btn
        nav_layout.addWidget(btn)

    def _on_details_mode_changed(self, mode: str) -> None:
        if mode in ("Auto", "Always", "Never"):
            self._qsettings.setValue(self._KEY_EXECUTION_DETAILS_MODE, mode)
            self.details_mode_changed.emit(mode)

    def _on_landing_page_changed(self, page: str) -> None:
        if page in ("Chat", "Home", "Workspace", "Activity"):
            self._qsettings.setValue(self._KEY_LANDING_PAGE, page)
            self.landing_page_changed.emit(page)

    def _on_appearance_changed(self, *_args: object) -> None:
        accent = str(self.accent_combo.currentData() or ColorTokens.ACCENT_PRIMARY)
        density = self.density_combo.currentText()
        self._qsettings.setValue(self._KEY_ACCENT_COLOR, accent)
        self._qsettings.setValue(self._KEY_DENSITY, density)
        self.appearance_changed.emit(accent, density)

    def refresh_credential_status(self) -> None:
        if self.controller is None or not hasattr(self.controller, "get_credential_status"):
            self.cred_status_lbl.setText("Credential status unavailable.")
            return
        try:
            st = self.controller.get_credential_status("gemini")
            if not isinstance(st, dict):
                return
        except Exception as exc:
            self.cred_status_lbl.setText(f"Could not read credential status: {exc}")
            return

        src = st.get("source", "none")
        supported = bool(st.get("credential_manager_supported", False))
        conflict = bool(st.get("conflict", False))
        in_env = bool(st.get("in_env", False))
        in_wcm = bool(st.get("in_credential_manager", False))

        if src == "credential_manager":
            msg = "GEMINI_API_KEY: Configured in Windows Credential Manager (value hidden)."
            if conflict:
                msg += " Also present in .env/environment; Windows Credential Manager takes precedence."
        elif src == "env":
            msg = "GEMINI_API_KEY: Configured in .env / environment (value hidden)."
        else:
            msg = "GEMINI_API_KEY: Not configured."

        if not supported:
            msg += " [Windows Credential Manager unsupported on this platform]"

        self.cred_status_lbl.setText(msg)
        self.save_cred_btn.setEnabled(supported)
        self.delete_cred_btn.setEnabled(supported and in_wcm)
        self.migrate_cred_btn.setEnabled(supported and in_env and not in_wcm)

    def _save_gemini_credential(self) -> None:
        secret = self.cred_input.text().strip()
        if not secret:
            self.cred_feedback_lbl.setText("Enter a non-empty API key before saving.")
            return
        if self.controller is None or not hasattr(self.controller, "save_provider_credential"):
            return
        try:
            self.controller.save_provider_credential("gemini", secret)
            self.cred_input.clear()
            self.cred_feedback_lbl.setText("Saved GEMINI_API_KEY securely to Windows Credential Manager.")
            self.refresh_credential_status()
            self._update_provider_status_label()
        except Exception as exc:
            self.cred_feedback_lbl.setText(f"Credential save failed: {exc}")

    def _migrate_gemini_credential(self) -> None:
        if self.controller is None or not hasattr(self.controller, "migrate_provider_credential"):
            return
        confirm = QMessageBox.question(
            self,
            "Migrate Credential to Windows Credential Manager",
            "Copy GEMINI_API_KEY from .env/environment into Windows Credential Manager?\n\n"
            "Your existing .env file will NOT be modified or deleted.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            self.controller.migrate_provider_credential("gemini")
            self.cred_feedback_lbl.setText("Migrated GEMINI_API_KEY to Windows Credential Manager (.env preserved).")
            self.refresh_credential_status()
            self._update_provider_status_label()
        except Exception as exc:
            self.cred_feedback_lbl.setText(f"Migration failed: {exc}")

    def _delete_gemini_credential(self) -> None:
        if self.controller is None or not hasattr(self.controller, "delete_provider_credential"):
            return
        confirm = QMessageBox.question(
            self,
            "Delete Stored Credential",
            "Delete GEMINI_API_KEY from Windows Credential Manager?\n\n"
            "If present in .env, SentinelAI will fall back to .env.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            deleted = self.controller.delete_provider_credential("gemini")
            self.cred_feedback_lbl.setText(
                "Deleted stored credential from Windows Credential Manager."
                if deleted
                else "No stored credential was found in Windows Credential Manager."
            )
            self.refresh_credential_status()
            self._update_provider_status_label()
        except Exception as exc:
            self.cred_feedback_lbl.setText(f"Delete failed: {exc}")

    def refresh_performance(self) -> None:
        if self.controller is None or not hasattr(self.controller, "get_performance_snapshot"):
            return
        try:
            snap = self.controller.get_performance_snapshot()
            if not isinstance(snap, dict):
                return
        except Exception:
            return
        titles = {
            "provider_name": "Provider",
            "model_name": "Active Model",
            "ram_usage": "System Memory",
            "cpu_cores": "CPU",
            "gpu_usage": "GPU Telemetry",
            "token_throughput": "Token Throughput",
        }
        for key, lbl in self._perf_labels.items():
            lbl.setText(f"<b>{titles[key]}:</b> {snap.get(key, 'Unavailable')}")

    def refresh_diagnostics(self) -> None:
        if self.controller is None or not hasattr(self.controller, "get_diagnostics_snapshot"):
            return
        try:
            snap = self.controller.get_diagnostics_snapshot()
            if not isinstance(snap, dict):
                return
        except Exception:
            return
        titles = {
            "app_version": "SentinelAI Version",
            "python_version": "Python",
            "os_platform": "Operating System",
            "provider": "Active Provider",
            "model": "Active Model",
            "provider_ready": "Provider Readiness",
            "sandbox_roots_count": "Approved Sandbox Roots",
            "data_dir": "Data Directory",
            "last_error": "Last Diagnostic Error",
        }
        for key, lbl in self._diag_labels.items():
            val = snap.get(key, "Unavailable")
            if key == "provider_ready":
                val = "Ready" if val else "Not ready / Offline"
            lbl.setText(f"<b>{titles[key]}:</b> {val}")

    # ── Archon Sandbox Management Operations ────────────────────────

    def refresh_sandbox(self) -> None:
        """Reload and render the current approved roots from SandboxConfig."""
        for row in self._root_rows:
            self.roots_layout.removeWidget(row)
            row.deleteLater()
        self._root_rows.clear()

        roots = []
        if self.controller is not None and hasattr(self.controller, "get_sandbox_roots"):
            try:
                roots = self.controller.get_sandbox_roots()
            except Exception as exc:
                logger.error("Failed to query sandbox roots: %s", exc)

        if not roots:
            self.sb_empty_lbl.setVisible(True)
            self.sb_status_pill.setText("○ DENY ALL (0 roots)")
            self.sb_status_pill.setStyleSheet(
                f"background-color: #3b1114; color: {Theme.STATUS_ERROR}; border: 1px solid #7f1d1d; border-radius: 8px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
            self.clear_roots_btn.setEnabled(False)
            return

        self.sb_empty_lbl.setVisible(False)
        self.clear_roots_btn.setEnabled(True)
        root_count = len(roots)
        self.sb_status_pill.setText(f"● CONFIGURED ({root_count} root{'s' if root_count > 1 else ''})")
        self.sb_status_pill.setStyleSheet(
            f"background-color: #064e3b; color: {Theme.STATUS_ONLINE}; border: 1px solid #065f46; border-radius: 8px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )

        for r_data in roots:
            row = SandboxRootRow(r_data, on_remove=self._remove_root, parent=self.roots_container)
            row.setMinimumHeight(48)
            self._root_rows.append(row)
            self.roots_layout.addWidget(row)

    def _add_root_dialog(self) -> None:
        """Prompt user with folder picker and permission dialog to approve a new root."""
        chosen = QFileDialog.getExistingDirectory(self, "Select Directory to Authorize in Sandbox")
        if not chosen:
            return

        dlg = AddSandboxRootDialog(chosen, self)
        if dlg.exec() == QDialog.Accepted:
            readable, writable, deletable = dlg.permissions
            if self.controller is not None and hasattr(self.controller, "add_sandbox_root"):
                try:
                    self.controller.add_sandbox_root(
                        path=chosen,
                        readable=readable,
                        writable=writable,
                        deletable=deletable,
                    )
                    self.refresh_sandbox()
                except SandboxValidationError as exc:
                    logger.warning("Sandbox admission rejected: %s", exc.reason)
                    QMessageBox.warning(
                        self,
                        "Sandbox Admission Rejected",
                        f"The selected path could not be approved:\n\n{exc.reason}",
                    )
                except Exception as exc:
                    logger.error("Failed to add sandbox root: %s", exc)
                    QMessageBox.critical(
                        self,
                        "Sandbox Error",
                        f"An error occurred while approving root:\n{exc}",
                    )

    def _remove_root(self, path: str) -> None:
        """Remove an approved root from the sandbox."""
        if self.controller is not None and hasattr(self.controller, "remove_sandbox_root"):
            confirm = QMessageBox.question(
                self,
                "Revoke Root Access",
                f"Are you sure you want to remove this root from the sandbox?\n\n{path}",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if confirm == QMessageBox.Yes:
                self.controller.remove_sandbox_root(path)
                self.refresh_sandbox()

    def _clear_all_roots(self) -> None:
        """Clear all approved roots, returning to pure deny-all."""
        if self.controller is not None and hasattr(self.controller, "clear_sandbox_roots"):
            confirm = QMessageBox.question(
                self,
                "Clear Sandbox",
                "Revoke ALL approved roots?\n\nThis will enforce immediate DENY ALL filesystem access across SentinelAI.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if confirm == QMessageBox.Yes:
                self.controller.clear_sandbox_roots()
                self.refresh_sandbox()

    def _open_logs_folder(self) -> None:
        """Open the logs folder in a safe cross-platform manner."""
        log_dir = Path("logs").resolve()
        log_dir.mkdir(exist_ok=True)
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir)))
        except Exception:
            if hasattr(os, "startfile"):
                os.startfile(str(log_dir))
            else:
                subprocess.Popen(["xdg-open", str(log_dir)])

    # ── Multi-Provider Model Selection ─────────────────────────────

    def _init_provider_selector(self) -> None:
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        providers = []
        if self.controller is not None and hasattr(self.controller, "get_llm_providers"):
            try:
                raw = self.controller.get_llm_providers()
                if isinstance(raw, list):
                    providers = raw
            except Exception:
                providers = []

        if not providers:
            self.provider_combo.addItem("Ollama — Local", "ollama")
        else:
            for info in providers:
                self.provider_combo.addItem(f"{info.display_name} — {info.classification}", info.provider_id)

        active_pid = "ollama"
        if self.controller is not None and hasattr(self.controller, "get_active_llm_info"):
            try:
                active_info = self.controller.get_active_llm_info()
                if isinstance(active_info, dict) and active_info.get("provider_id"):
                    active_pid = str(active_info["provider_id"])
            except Exception:
                pass
        idx = self.provider_combo.findData(active_pid)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.blockSignals(False)
        self._update_provider_status_label()

    def _selected_provider_id(self) -> str:
        data = self.provider_combo.currentData()
        return str(data or "ollama")

    def _update_provider_status_label(self) -> None:
        pid = self._selected_provider_id()
        if pid == "gemini":
            configured = (
                bool(self.controller.is_provider_configured("gemini"))
                if self.controller is not None and hasattr(self.controller, "is_provider_configured")
                else False
            )
            if configured:
                self.provider_status_lbl.setText(
                    "Cloud provider · GEMINI_API_KEY is configured (value hidden)."
                )
                self.provider_status_lbl.setStyleSheet(
                    f"color: {Theme.STATUS_ONLINE}; font-size: 11px; background: transparent; border: none;"
                )
            else:
                self.provider_status_lbl.setText(
                    "Cloud provider · GEMINI_API_KEY is not set. Add GEMINI_API_KEY=... to .env and click Reload .env."
                )
                self.provider_status_lbl.setStyleSheet(
                    f"color: {Theme.STATUS_WARNING}; font-size: 11px; background: transparent; border: none;"
                )
        else:
            self.provider_status_lbl.setText(
                f"Local provider · Queries installed models at {OLLAMA_URL}."
            )
            self.provider_status_lbl.setStyleSheet(
                f"color: {ColorTokens.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;"
            )

    def _on_provider_selected(self, _idx: int) -> None:
        self._update_provider_status_label()
        self._refresh_models_for_selected_provider()

    def _refresh_models_for_selected_provider(self) -> None:
        pid = self._selected_provider_id()
        self.model_combo.clear()
        if self.controller is None or not hasattr(self.controller, "discover_models"):
            self.model_combo.addItem("No provider connected", "")
            return
        try:
            models = self.controller.discover_models(pid)
        except Exception as exc:
            self.model_combo.addItem("Unavailable (see status below)", "")
            self.model_feedback_lbl.setText(str(exc))
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_WARNING}; font-size: 11px; background: transparent; border: none;"
            )
            return

        self.excluded_models_lbl.setVisible(False)
        if not isinstance(models, list) or not models:
            self.model_combo.addItem("No models installed / available", "")
            self.model_feedback_lbl.setText(f"No models found for provider '{pid}'.")
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_WARNING}; font-size: 11px; background: transparent; border: none;"
            )
            return

        compatible = [m for m in models if getattr(m, "supports_text_generation", True)]
        excluded = [m for m in models if not getattr(m, "supports_text_generation", True)]

        if not compatible:
            self.model_combo.addItem("No text-generation compatible models", "")
        else:
            for m in compatible:
                ctx_note = f" ({m.context_window:,} ctx)" if m.context_window else ""
                self.model_combo.addItem(f"{m.display_name}{ctx_note}", m.model_id)

        if excluded:
            names = ", ".join(
                f"{m.model_id} [{getattr(getattr(m, 'capability_category', None), 'value', 'unsupported')}]"
                for m in excluded[:6]
            )
            self.excluded_models_lbl.setText(
                f"Excluded {len(excluded)} non-text model(s) from Chat & Planner selection: {names}"
            )
            self.excluded_models_lbl.setVisible(True)

        active_model = ""
        if hasattr(self.controller, "get_active_llm_info"):
            info = self.controller.get_active_llm_info()
            if isinstance(info, dict) and info.get("provider_id") == pid:
                active_model = str(info.get("model_name") or "")
        idx = self.model_combo.findData(active_model)
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)

        self.model_feedback_lbl.setText(
            f"Discovered {len(compatible)} text-generation model(s) for {pid}."
        )
        self.model_feedback_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: 11px; background: transparent; border: none;"
        )

    def _apply_selected_model(self) -> None:
        pid = self._selected_provider_id()
        model_id = str(self.model_combo.currentData() or "").strip()
        if not model_id:
            self.model_feedback_lbl.setText("Select or refresh an available model first.")
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_WARNING}; font-size: 11px; background: transparent; border: none;"
            )
            return
        if self.controller is None or not hasattr(self.controller, "switch_llm"):
            return
        try:
            self.controller.switch_llm(pid, model_id)
            self.model_feedback_lbl.setText(f"Active model switched to {pid}: {model_id}")
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_ONLINE}; font-size: 11px; background: transparent; border: none;"
            )
        except Exception as exc:
            self.model_feedback_lbl.setText(str(exc))
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_ERROR}; font-size: 11px; background: transparent; border: none;"
            )

    def _test_provider_connection(self) -> None:
        pid = self._selected_provider_id()
        model_id = str(self.model_combo.currentData() or "").strip() or None
        if self.controller is None or not hasattr(self.controller, "test_provider_connection"):
            return
        try:
            res = self.controller.test_provider_connection(pid, model_id=model_id)
            if res.get("connected"):
                self.model_feedback_lbl.setText(f"Connection OK for '{pid}'.")
                self.model_feedback_lbl.setStyleSheet(
                    f"color: {Theme.STATUS_ONLINE}; font-size: 11px; background: transparent; border: none;"
                )
            else:
                self.model_feedback_lbl.setText(str(res.get("error") or f"Could not connect to '{pid}'."))
                self.model_feedback_lbl.setStyleSheet(
                    f"color: {Theme.STATUS_WARNING}; font-size: 11px; background: transparent; border: none;"
                )
        except Exception as exc:
            self.model_feedback_lbl.setText(str(exc))
            self.model_feedback_lbl.setStyleSheet(
                f"color: {Theme.STATUS_ERROR}; font-size: 11px; background: transparent; border: none;"
            )

    def _reload_env_config(self) -> None:
        if self.controller is not None and hasattr(self.controller, "reload_llm_env"):
            self.controller.reload_llm_env()
        self._update_provider_status_label()
        self._refresh_models_for_selected_provider()
