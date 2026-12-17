"""Unit tests for Milestone I2 Design System tokens, icons, and components."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from app.gui.components import (
    EmptyStateWidget,
    ErrorCardWidget,
    SentinelBadge,
    SentinelButton,
    SentinelCard,
    SentinelDialog,
    SentinelDivider,
    SentinelLineEdit,
    SentinelSearchInput,
    SkeletonBlock,
    SkeletonCard,
)
from app.gui.icons import IconName, load_svg_icon
from app.gui.theme import (
    COMMAND_CENTER_STYLESHEET,
    ColorTokens,
    Radii,
    Spacing,
    Theme,
    TypeScale,
)


def test_v51_design_tokens_and_theme_compat() -> None:
    assert ColorTokens.BG_APP == "#090D14"
    assert ColorTokens.BG_SIDEBAR == "#0C111A"
    assert ColorTokens.BG_SURFACE == "#101B2D"
    assert ColorTokens.BG_ELEVATED == "#141F30"
    assert ColorTokens.TEXT_PRIMARY == "#E6EDF5"
    assert ColorTokens.TEXT_SECONDARY == "#AAB8C8"
    assert ColorTokens.TEXT_ACTIVE == "#B5F3FF"
    assert ColorTokens.ACCENT_PRIMARY == "#42D9FF"
    assert ColorTokens.ACCENT_SECONDARY == "#B5F3FF"
    assert ColorTokens.STATUS_SUCCESS == "#22C55E"
    assert ColorTokens.STATUS_WARNING == "#F59E0B"
    assert ColorTokens.STATUS_ERROR == "#EF4444"

    assert Radii.PILL == 4
    assert Radii.BUTTON == 6
    assert Radii.CARD == 8
    assert Radii.COMPOSER == 12
    assert Spacing.SM == 8
    assert Spacing.LG == 16
    assert TypeScale.PAGE_TITLE_PX == 18

    # Legacy Theme compatibility
    assert Theme.BG_BASE == ColorTokens.BG_APP
    assert Theme.ACCENT_PRIMARY == ColorTokens.ACCENT_PRIMARY
    assert "QMainWindow" in COMMAND_CENTER_STYLESHEET


def test_all_lucide_icons_render_non_null(qapp) -> None:
    icon_names = [
        value
        for key, value in vars(IconName).items()
        if not key.startswith("_") and isinstance(value, str)
    ]
    assert len(icon_names) >= 20
    for name in icon_names:
        icon_16 = load_svg_icon(name, color=ColorTokens.TEXT_PRIMARY, size=16)
        icon_18 = load_svg_icon(name, color=ColorTokens.ACCENT_PRIMARY, size=18)
        assert not icon_16.isNull(), f"16px icon null for {name}"
        assert not icon_18.isNull(), f"18px icon null for {name}"


def test_buttons_variants_and_accessibility(qapp) -> None:
    for variant in ("primary", "secondary", "ghost", "danger", "icon"):
        btn = SentinelButton("Action" if variant != "icon" else "", variant=variant, icon_name=IconName.PLUS)
        assert btn.variant == variant
        assert btn.focusPolicy() == Qt.StrongFocus
        if variant == "icon":
            assert btn.width() == 32 and btn.height() == 32
        btn.setEnabled(False)
        assert not btn.isEnabled()


def test_inputs_signals_and_accessibility(qapp) -> None:
    line = SentinelLineEdit("Enter name")
    assert line.accessibleName() == "Enter name"

    search = SentinelSearchInput("Search capabilities...")
    seen: list[str] = []
    search.text_changed.connect(seen.append)
    search.setText("read")
    assert search.text() == "read"
    assert seen == ["read"]
    search.clear()
    assert search.text() == ""


def test_cards_badges_and_dividers(qapp) -> None:
    card = SentinelCard("Folder Access", "Approved read-only root", elevated=True)
    assert card.title_label is not None
    assert card.title_label.text() == "Folder Access"
    card.body_layout().addWidget(QLabel("Body"))

    for tone in ("neutral", "info", "success", "warning", "error", "demo"):
        badge = SentinelBadge(tone.upper(), tone=tone)
        assert badge.tone == tone

    div = SentinelDivider()
    assert div.height() == 1


def test_empty_skeleton_error_and_dialog_components(qapp) -> None:
    empty_clicks: list[bool] = []
    empty = EmptyStateWidget(
        "No approved folders",
        "Add a folder to browse files safely.",
        icon_name=IconName.FOLDER,
        action_label="Configure Folders",
    )
    empty.action_triggered.connect(lambda: empty_clicks.append(True))
    assert empty.action_button is not None
    empty.action_button.click()
    assert empty_clicks == [True]

    skel_block = SkeletonBlock(14, width=120)
    assert skel_block.height() == 14
    skel_card = SkeletonCard()
    assert skel_card is not None

    retries: list[bool] = []
    err = ErrorCardWidget("Connection lost", "Local model service is offline.", action_label="Retry")
    err.recovery_requested.connect(lambda: retries.append(True))
    assert err.action_button is not None
    err.action_button.click()
    assert retries == [True]

    dlg = SentinelDialog("Confirm Action", confirm_label="Save", cancel_label="Close")
    dlg.body_layout().addWidget(QLabel("Settings body"))
    assert dlg.confirm_btn.text() == "Save"
    assert dlg.cancel_btn.text() == "Close"
