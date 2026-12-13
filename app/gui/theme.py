"""Sentinel Command Center Visual Theme and QSS Stylesheet.

Provides a dark-first, premium technical/security aesthetic with restrained accents,
clean card layouts, high-contrast typography, and explicit status states.
"""

from __future__ import annotations


class ColorTokens:
    """Authoritative v5.1 dark enterprise desktop color tokens."""

    BG_APP = "#0B0F17"
    BG_SIDEBAR = "#101722"
    BG_SURFACE = "#151E2B"
    BG_ELEVATED = "#1B2635"
    BG_HOVER = "#202D3F"

    BORDER_DEFAULT = "#263344"
    BORDER_SUBTLE = "#1D2938"
    BORDER_FOCUS = "#3B82F6"

    TEXT_PRIMARY = "#E8EDF5"
    TEXT_SECONDARY = "#94A3B8"
    TEXT_MUTED = "#64748B"

    ACCENT_PRIMARY = "#3B82F6"
    ACCENT_PRIMARY_HOVER = "#60A5FA"
    ACCENT_SECONDARY = "#22D3EE"

    STATUS_SUCCESS = "#22C55E"
    STATUS_WARNING = "#F59E0B"
    STATUS_ERROR = "#EF4444"


class TypeScale:
    """Typography scale and font families (v5.1 Section 3)."""

    UI_FONT = (
        "'Segoe UI', 'Segoe UI Variable', 'Inter', -apple-system, "
        "BlinkMacSystemFont, 'Helvetica Neue', sans-serif"
    )
    MONO_FONT = "'JetBrains Mono', 'Cascadia Code', 'Consolas', 'Courier New', monospace"

    PAGE_TITLE_PX = 18
    SECTION_HEADER_PX = 13
    CARD_TITLE_PX = 13
    BODY_PX = 13
    CAPTION_PX = 11


class Spacing:
    """Consistent 4px-grid spacing tokens."""

    XS = 4
    SM = 8
    MD = 12
    LG = 16
    XL = 24
    XXL = 32


class Radii:
    """Corner radius tokens (v5.1 Section 3)."""

    PILL = 4
    BUTTON = 6
    ITEM = 6
    CARD = 8
    POPOVER = 8
    COMPOSER = 12
    BUBBLE = 12


class Theme:
    """Color palette and layout constants for Sentinel Command Center."""

    # Surfaces (mapped to v5.1 tokens while preserving existing attribute names)
    BG_BASE = ColorTokens.BG_APP
    BG_SIDEBAR = ColorTokens.BG_SIDEBAR
    BG_SURFACE = ColorTokens.BG_SURFACE
    BG_CARD = ColorTokens.BG_SURFACE
    BG_CARD_HOVER = ColorTokens.BG_HOVER
    BG_ELEVATED = ColorTokens.BG_ELEVATED
    BG_INPUT = ColorTokens.BG_APP
    BORDER_DEFAULT = ColorTokens.BORDER_DEFAULT
    BORDER_SUBTLE = ColorTokens.BORDER_SUBTLE
    BORDER_FOCUS = ColorTokens.BORDER_FOCUS

    # Text
    TEXT_PRIMARY = ColorTokens.TEXT_PRIMARY
    TEXT_SECONDARY = ColorTokens.TEXT_SECONDARY
    TEXT_MUTED = ColorTokens.TEXT_MUTED

    # Accents & Semantics
    ACCENT_PRIMARY = ColorTokens.ACCENT_PRIMARY
    ACCENT_HOVER = ColorTokens.ACCENT_PRIMARY_HOVER
    ACCENT_SECONDARY = ColorTokens.ACCENT_SECONDARY
    STATUS_ONLINE = ColorTokens.STATUS_SUCCESS
    STATUS_WARNING = ColorTokens.STATUS_WARNING
    STATUS_ERROR = ColorTokens.STATUS_ERROR
    STATUS_PURPLE = "#8b5cf6"        # Workflow Purple

    # Typography
    FONT_FAMILY = TypeScale.UI_FONT
    MONO_FONT = TypeScale.MONO_FONT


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

/* ── Tooltips & Focus Rings ──────────────────────────────────── */
QToolTip {{
    background-color: {ColorTokens.BG_ELEVATED};
    color: {ColorTokens.TEXT_PRIMARY};
    border: 1px solid {ColorTokens.BORDER_DEFAULT};
    border-radius: {Radii.BUTTON}px;
    padding: 6px 10px;
    font-size: 12px;
}}

QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus {{
    outline: none;
    border: 1px solid {ColorTokens.BORDER_FOCUS};
}}
"""
