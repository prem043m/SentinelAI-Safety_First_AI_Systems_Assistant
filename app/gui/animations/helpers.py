"""Lightweight QPropertyAnimation helpers with Windows reduced-motion support."""

from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtCore import QByteArray, QEasingCurve, QObject, QPropertyAnimation


def prefers_reduced_motion() -> bool:
    """Return True if reduced motion is requested via env or Windows system settings."""
    if os.environ.get("SENTINELAI_REDUCED_MOTION", "").strip() in ("1", "true", "yes"):
        return True
    if sys.platform == "win32":
        try:
            enabled = ctypes.c_int(1)
            # SPI_GETCLIENTAREAANIMATION = 0x1042
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):  # type: ignore[attr-defined]
                return enabled.value == 0
        except Exception:
            pass
    return False


def animate_int_property(
    target: QObject,
    property_name: bytes,
    start_val: int,
    end_val: int,
    duration_ms: int = 180,
) -> QPropertyAnimation:
    """Animate an integer QObject property smoothly (0ms if reduced motion is active)."""
    effective_ms = 0 if prefers_reduced_motion() else max(0, duration_ms)
    anim = QPropertyAnimation(target, QByteArray(property_name), target)
    anim.setDuration(effective_ms)
    anim.setStartValue(start_val)
    anim.setEndValue(end_val)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.start(QPropertyAnimation.DeleteWhenStopped)
    return anim
