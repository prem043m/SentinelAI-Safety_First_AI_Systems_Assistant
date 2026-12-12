"""Sentinel Command Center Visual Theme and QSS Stylesheet.

Provides a dark-first, premium technical/security aesthetic with restrained accents,
clean card layouts, high-contrast typography, and explicit status states.
"""

from __future__ import annotations


class Theme:
    """Color palette and layout constants for Sentinel Command Center."""

    # Surfaces
    BG_BASE = "#0b0e14"
    BG_SURFACE = "#111620"
    BG_CARD = "#171e2c"
    BG_CARD_HOVER = "#1c2536"
    BG_INPUT = "#0e131d"
    BORDER_SUBTLE = "#232d3f"
    BORDER_FOCUS = "#3b82f6"

    # Text
    TEXT_PRIMARY = "#f1f5f9"
    TEXT_SECONDARY = "#94a3b8"
    TEXT_MUTED = "#64748b"

    # Accents & Semantics
    ACCENT_PRIMARY = "#3b82f6"       # Sentinel Blue
    ACCENT_HOVER = "#60a5fa"
    STATUS_ONLINE = "#10b981"        # Emerald Green
    STATUS_WARNING = "#f59e0b"       # Amber
    STATUS_ERROR = "#ef4444"         # Ruby Red
    STATUS_PURPLE = "#8b5cf6"        # Workflow Purple

    # Typography
    FONT_FAMILY = "Segoe UI, -apple-system, BlinkMacSystemFont, 'Helvetica Neue', sans-serif"
    MONO_FONT = "'Cascadia Code', 'Consolas', 'Courier New', monospace"


COMMAND_CENTER_STYLESHEET = f"""
/* ── Global Styles ────────────────────────────────────────────── */
QMainWindow, QDialog, QWidget {{
    background-color: {Theme.BG_BASE};
    color: {Theme.TEXT_PRIMARY};
    font-family: {Theme.FONT_FAMILY};
    font-size: 13px;
}}

/* ── Scroll Bars ─────────────────────────────────────────────── */
QScrollBar:vertical {{
    border: none;
    background: {Theme.BG_BASE};
    width: 8px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {Theme.BORDER_SUBTLE};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: {Theme.TEXT_MUTED};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    border: none;
    background: {Theme.BG_BASE};
    height: 8px;
    margin: 0px;
}}
QScrollBar::handle:horizontal {{
    background: {Theme.BORDER_SUBTLE};
    min-width: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {Theme.TEXT_MUTED};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ── Navigation Sidebar ───────────────────────────────────────── */
#Sidebar {{
    background-color: {Theme.BG_SURFACE};
    border-right: 1px solid {Theme.BORDER_SUBTLE};
}}

#NavButton {{
    background: transparent;
    color: {Theme.TEXT_SECONDARY};
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 6px;
    font-weight: 500;
    font-size: 13px;
}}
#NavButton:hover {{
    background-color: {Theme.BG_CARD};
    color: {Theme.TEXT_PRIMARY};
}}
#NavButton:checked {{
    background-color: {Theme.BG_CARD};
    color: {Theme.ACCENT_PRIMARY};
    font-weight: 600;
    border-left: 3px solid {Theme.ACCENT_PRIMARY};
}}

/* ── Top Bar ─────────────────────────────────────────────────── */
#TopBar {{
    background-color: {Theme.BG_SURFACE};
    border-bottom: 1px solid {Theme.BORDER_SUBTLE};
    padding: 8px 16px;
}}

#StatusPill {{
    background-color: {Theme.BG_CARD};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 12px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}}

/* ── Message / Chat Area ─────────────────────────────────────── */
#ChatScroll {{
    background-color: {Theme.BG_BASE};
    border: none;
}}

#UserMessageCard {{
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
    padding: 12px 16px;
    color: {Theme.TEXT_PRIMARY};
}}

#AssistantMessageCard {{
    background-color: {Theme.BG_SURFACE};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 10px;
    padding: 14px 18px;
    color: {Theme.TEXT_PRIMARY};
}}

/* ── Text / Markdown Displays ────────────────────────────────── */
QTextBrowser {{
    background-color: transparent;
    border: none;
    color: {Theme.TEXT_PRIMARY};
    selection-background-color: {Theme.ACCENT_PRIMARY};
    selection-color: #ffffff;
}}

/* ── Input Composer ──────────────────────────────────────────── */
#ComposerContainer {{
    background-color: {Theme.BG_SURFACE};
    border-top: 1px solid {Theme.BORDER_SUBTLE};
    padding: 12px 16px;
}}

#ComposerInput {{
    background-color: {Theme.BG_INPUT};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 8px;
    color: {Theme.TEXT_PRIMARY};
    padding: 8px 12px;
    font-family: {Theme.FONT_FAMILY};
    font-size: 13px;
}}
#ComposerInput:focus {{
    border: 1px solid {Theme.BORDER_FOCUS};
}}

/* ── Buttons ─────────────────────────────────────────────────── */
#PrimaryButton {{
    background-color: {Theme.ACCENT_PRIMARY};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: 600;
    font-size: 13px;
}}
#PrimaryButton:hover {{
    background-color: {Theme.ACCENT_HOVER};
}}
#PrimaryButton:disabled {{
    background-color: #334155;
    color: #64748b;
}}

#StopButton {{
    background-color: #dc2626;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: 600;
    font-size: 13px;
}}
#StopButton:hover {{
    background-color: #ef4444;
}}
#StopButton:disabled {{
    background-color: {Theme.BG_CARD};
    color: {Theme.TEXT_MUTED};
    border: 1px solid {Theme.BORDER_SUBTLE};
}}

#SecondaryButton {{
    background-color: {Theme.BG_CARD};
    color: {Theme.TEXT_SECONDARY};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
    font-size: 12px;
}}
#SecondaryButton:hover {{
    background-color: {Theme.BG_CARD_HOVER};
    color: {Theme.TEXT_PRIMARY};
    border-color: {Theme.TEXT_MUTED};
}}

/* ── Cards & Panels ──────────────────────────────────────────── */
#ContentCard {{
    background-color: {Theme.BG_CARD};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 8px;
    padding: 14px;
}}
#ContentCard:hover {{
    border-color: #3b82f640;
}}

/* ── Trace / Transparency Tree ───────────────────────────────── */
#TraceBox {{
    background-color: {Theme.BG_INPUT};
    border: 1px solid {Theme.BORDER_SUBTLE};
    border-radius: 6px;
    padding: 8px 12px;
    font-family: {Theme.MONO_FONT};
    font-size: 11px;
    color: {Theme.TEXT_SECONDARY};
}}

/* ── Security Approval Banner ────────────────────────────────── */
#ApprovalBanner {{
    background-color: #2a1f0a;
    border: 1px solid #78350f;
    border-left: 4px solid {Theme.STATUS_WARNING};
    border-radius: 8px;
    padding: 12px 16px;
}}
"""
