"""Footer Status Bar for the SentinelAI four-layer application shell."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from app.config.settings import MODEL_NAME
from app.gui.theme import ColorTokens, Spacing, TypeScale


def _read_memory_usage_text() -> str:
    """Return compact RAM usage string on Windows without external dependencies."""
    if sys.platform != "win32":
        return "RAM: N/A"
    try:
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
            used_gb = (stat.ullTotalPhys - stat.ullAvailPhys) / (1024**3)
            total_gb = stat.ullTotalPhys / (1024**3)
            return f"RAM: {used_gb:.1f}/{total_gb:.0f} GB"
    except Exception:
        pass
    return "RAM: N/A"


class FooterStatusBar(QWidget):
    """Bottom status bar displaying system health, model, hardware, and version."""

    def __init__(self, version: str = "0.2.0", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FooterStatusBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(28)
        self.setStyleSheet(
            f"#FooterStatusBar {{ background-color: {ColorTokens.BG_SIDEBAR}; "
            f"border-top: 1px solid {ColorTokens.BORDER_SUBTLE}; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(Spacing.LG, 0, Spacing.LG, 0)
        layout.setSpacing(Spacing.LG)

        label_style = (
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )

        self.system_status_label = QLabel("● System operational", self)
        self.system_status_label.setStyleSheet(
            f"color: {ColorTokens.STATUS_SUCCESS}; font-size: {TypeScale.CAPTION_PX}px; "
            f"font-weight: 600; background: transparent; border: none;"
        )
        layout.addWidget(self.system_status_label)

        self.model_label = QLabel(f"Model: {MODEL_NAME}", self)
        self.model_label.setStyleSheet(label_style)
        layout.addWidget(self.model_label)

        layout.addStretch(1)

        self.cpu_label = QLabel("CPU: Local", self)
        self.cpu_label.setStyleSheet(label_style)
        layout.addWidget(self.cpu_label)

        self.ram_label = QLabel(_read_memory_usage_text(), self)
        self.ram_label.setStyleSheet(label_style)
        layout.addWidget(self.ram_label)

        self.version_label = QLabel(f"v{version}", self)
        self.version_label.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(self.version_label)

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(5000)
        self._telemetry_timer.timeout.connect(self.refresh_telemetry)
        self._telemetry_timer.start()

    def refresh_telemetry(self) -> None:
        self.ram_label.setText(_read_memory_usage_text())

    def update_status(self, status: dict) -> None:
        model_name = status.get("model_name") or MODEL_NAME
        provider_name = status.get("provider_name") or "Ollama"
        classification = status.get("classification") or "Local"
        self.model_label.setText(f"Model: {provider_name} · {model_name} · {classification}")
        connected = bool(status.get("ollama_connected", False))
        if connected:
            self.system_status_label.setText("● System operational")
            self.system_status_label.setStyleSheet(
                f"color: {ColorTokens.STATUS_SUCCESS}; font-size: {TypeScale.CAPTION_PX}px; "
                f"font-weight: 600; background: transparent; border: none;"
            )
        else:
            self.system_status_label.setText(f"● {provider_name} offline")
            self.system_status_label.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"font-weight: 600; background: transparent; border: none;"
            )

    def stop_timers(self) -> None:
        self._telemetry_timer.stop()
