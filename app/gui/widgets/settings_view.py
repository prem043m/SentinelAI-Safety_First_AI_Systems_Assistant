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

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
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
from app.gui.theme import ColorTokens, Theme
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
        path_lbl.setStyleSheet(f"font-family: {Theme.MONO_FONT}; font-size: 12px; color: {Theme.TEXT_PRIMARY};")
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
    """View displaying active system configuration, security policies, sandbox roots, and diagnostics."""

    def __init__(
        self,
        controller: GuiController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller or getattr(parent, "controller", None)
        self._root_rows: list[QWidget] = []
        self._init_ui()

        if self.controller is not None and hasattr(self.controller, "sandbox_updated"):
            self.controller.sandbox_updated.connect(self.refresh_sandbox)

        self.refresh_sandbox()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        title_lbl = QLabel("System Settings & Diagnostics")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        main_layout.addWidget(title_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("ChatScroll")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        # ── Section 1: Archon Filesystem Sandbox Authority (A7) ─────
        sandbox_card = QFrame()
        sandbox_card.setObjectName("ContentCard")
        self.sandbox_layout = QVBoxLayout(sandbox_card)
        self.sandbox_layout.setSpacing(10)

        sb_header_layout = QHBoxLayout()
        sb_hdr = QLabel("<b>Archon Filesystem Authority & Sandbox</b>")
        sb_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.ACCENT_PRIMARY};")
        sb_header_layout.addWidget(sb_hdr)

        sb_header_layout.addStretch()

        self.sb_status_pill = QLabel("● Initializing...")
        self.sb_status_pill.setStyleSheet(
            f"background-color: {Theme.BG_INPUT}; color: {Theme.TEXT_MUTED}; border-radius: 8px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )
        sb_header_layout.addWidget(self.sb_status_pill)
        self.sandbox_layout.addLayout(sb_header_layout)

        sb_desc = QLabel(
            "User-controlled filesystem authority. An empty sandbox enforces zero filesystem access across SentinelAI. "
            "Tools cannot access any file or directory outside approved roots."
        )
        sb_desc.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        sb_desc.setWordWrap(True)
        self.sandbox_layout.addWidget(sb_desc)

        # Container for roots list
        self.roots_container = QWidget()
        self.roots_layout = QVBoxLayout(self.roots_container)
        self.roots_layout.setContentsMargins(0, 4, 0, 4)
        self.roots_layout.setSpacing(6)

        self.sb_empty_lbl = QLabel("No approved roots. All filesystem access is strictly denied (Deny All).")
        self.sb_empty_lbl.setStyleSheet(f"color: {Theme.STATUS_WARNING}; font-style: italic; font-size: 12px; padding: 12px;")
        self.sb_empty_lbl.setAlignment(Qt.AlignCenter)
        self.roots_layout.addWidget(self.sb_empty_lbl)

        self.sandbox_layout.addWidget(self.roots_container)

        # Sandbox Action Buttons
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

        layout.addWidget(sandbox_card)

        # ── Section 2: AI Model Configuration ───────────────────────
        ai_card = QFrame()
        ai_card.setObjectName("ContentCard")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setSpacing(8)

        ai_hdr = QLabel("<b>AI & Inference Model</b>")
        ai_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.ACCENT_PRIMARY};")
        ai_layout.addWidget(ai_hdr)

        ai_layout.addWidget(QLabel(f"Ollama Endpoint: <code>{OLLAMA_URL}</code>"))
        ai_layout.addWidget(QLabel(f"Default Local Model: <code>{MODEL_NAME}</code>"))
        ai_layout.addWidget(QLabel(f"Request Timeout: <code>{REQUEST_TIMEOUT}s</code>"))
        layout.addWidget(ai_card)

        # ── Section 3: Security & Policy Engine ─────────────────────
        sec_card = QFrame()
        sec_card.setObjectName("ContentCard")
        sec_layout = QVBoxLayout(sec_card)
        sec_layout.setSpacing(8)

        sec_hdr = QLabel("<b>Security & Authorization Engine</b>")
        sec_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.STATUS_ONLINE};")
        sec_layout.addWidget(sec_hdr)

        sec_layout.addWidget(QLabel("Policy Engine Status: <b>ACTIVE</b>"))
        sec_layout.addWidget(QLabel(f"Policy Rule Version: <code>v{POLICY_VERSION}</code>"))
        sec_layout.addWidget(QLabel(f"Maximum Workflow Steps: <code>{MAX_WORKFLOW_STEPS}</code>"))
        sec_layout.addWidget(QLabel("Authorization Spine: <i>Strict (PolicyEngine authoritative over all steps)</i>"))
        layout.addWidget(sec_card)

        # ── Section 4: Context Budget ───────────────────────────────
        ctx_card = QFrame()
        ctx_card.setObjectName("ContentCard")
        ctx_layout = QVBoxLayout(ctx_card)
        ctx_layout.setSpacing(8)

        ctx_hdr = QLabel("<b>Context Window Budget</b>")
        ctx_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.TEXT_PRIMARY};")
        ctx_layout.addWidget(ctx_hdr)

        ctx_layout.addWidget(QLabel(f"Max History Messages: <code>{MAX_HISTORY_MESSAGES}</code>"))
        ctx_layout.addWidget(QLabel(f"Max Artifact Characters: <code>{MAX_ARTIFACT_CHARS}</code>"))
        ctx_layout.addWidget(QLabel(f"Total Context Budget: <code>{MAX_TOTAL_CONTEXT_CHARS} characters</code>"))
        layout.addWidget(ctx_card)

        # ── Section 5: Diagnostics & Logging ────────────────────────
        diag_card = QFrame()
        diag_card.setObjectName("ContentCard")
        diag_layout = QVBoxLayout(diag_card)
        diag_layout.setSpacing(10)

        diag_hdr = QLabel("<b>Engineering Diagnostics & Logs</b>")
        diag_hdr.setStyleSheet(f"font-size: 13px; color: {Theme.TEXT_SECONDARY};")
        diag_layout.addWidget(diag_hdr)

        diag_desc = QLabel("Detailed diagnostic traces, correlation IDs, and timings continue to stream to the terminal and to the log files.")
        diag_desc.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        diag_desc.setWordWrap(True)
        diag_layout.addWidget(diag_desc)

        btn_row = QHBoxLayout()
        open_logs_btn = QPushButton("Open Logs Folder")
        open_logs_btn.setObjectName("SecondaryButton")
        open_logs_btn.clicked.connect(self._open_logs_folder)
        btn_row.addWidget(open_logs_btn)
        btn_row.addStretch()
        diag_layout.addLayout(btn_row)

        layout.addWidget(diag_card)
        layout.addStretch()

        scroll.setWidget(container)
        main_layout.addWidget(scroll, 1)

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
