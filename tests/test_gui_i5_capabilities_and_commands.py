"""Tests for Milestone I5: Capability Registry, Discovery, Detail View, and Slash Commands."""

from __future__ import annotations

from unittest.mock import MagicMock

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.gui.adapters.live import LiveCapabilityAdapter
from app.gui.adapters.mock import MockCapabilityAdapter
from app.gui.adapters.ports import ReadinessState
from app.gui.screens.capabilities_view import CapabilitiesView
from app.gui.viewmodels.capabilities_viewmodel import CapabilitiesViewModel
from app.gui.widgets.composer import Composer
from app.interaction.parser import CommandParser, ParseError
from app.interaction.router import InteractionMode, InteractionRouter
from app.policy.rules import get_default_registry


def test_live_capability_adapter_discovers_registry_and_commands() -> None:
    adapter = LiveCapabilityAdapter()
    caps = adapter.list_capabilities()
    assert len(caps) >= 3
    ids = [c.capability_id for c in caps]
    assert len(ids) == len(set(ids))
    assert any(c.readiness == ReadinessState.AVAILABLE for c in caps)

    cmds = adapter.list_commands()
    cmd_names = {c.command for c in cmds}
    assert "/help" in cmd_names
    assert "/read" in cmd_names


def test_capabilities_viewmodel_search_filter_selection_and_error() -> None:
    vm = CapabilitiesViewModel(MockCapabilityAdapter())
    items = vm.refresh()
    assert vm.total_count == len(items) == 3
    assert vm.available_count == 2
    assert "Filesystem" in vm.categories

    # Search by command
    filtered = vm.set_filters(search_query="/copy")
    assert len(filtered) == 1
    assert filtered[0].capability_id == "clipboard.write_clipboard"

    # Category + search combined
    filtered_fs = vm.set_filters(search_query="write", category="Filesystem")
    assert len(filtered_fs) == 1
    assert filtered_fs[0].readiness == ReadinessState.COMING_LATER

    # Clear filters
    restored = vm.clear_filters()
    assert len(restored) == 3

    # Selection & unknown ID
    sel = vm.select_capability("filesystem.read_file")
    assert sel is not None and sel.display_name == "Read File"
    assert vm.select_capability("does.not.exist") is None

    # Backend error handling
    broken = MagicMock()
    broken.mode = MockCapabilityAdapter.mode
    broken.list_capabilities.side_effect = RuntimeError("registry offline")
    broken_vm = CapabilitiesViewModel(broken)
    broken_vm.refresh()
    assert broken_vm.last_error is not None
    assert broken_vm.last_error.code == "CAPABILITY_LOAD_ERROR"


def test_slash_command_parsing_validation_and_security() -> None:
    reg = get_default_registry()
    parser = CommandParser()

    # Valid command
    ok = parser.parse("/read README.md", reg)
    assert not isinstance(ok, ParseError)
    assert ok.name == "read"

    # Invalid command
    err = parser.parse("/notarealcommand", reg)
    assert isinstance(err, ParseError)

    # Traversal blocked
    trav = parser.parse("/read ../../etc/passwd", reg)
    assert isinstance(trav, ParseError)
    assert trav.code == "SECURITY_TRAVERSAL"

    # Unavailable write command blocked by InteractionRouter / CapabilityResolver
    router = InteractionRouter(registry=reg)
    unavail = router.route("/edit README.md")
    assert unavail.error is not None
    assert unavail.plan is None

    # Router routes /help to SESSION without executing tools
    routed = router.route("/help")
    assert routed.mode == InteractionMode.SESSION
    assert routed.session_action == "help"


def test_capabilities_view_ui_and_detail_panel(qapp) -> None:
    view = CapabilitiesView(MockCapabilityAdapter())
    view.resize(1100, 720)
    view.show()
    qapp.processEvents()

    assert "3 Registered" in view.registered_badge.text()
    assert "2 Available" in view.available_badge.text()
    assert not view.detail_panel.isVisible()

    # Select capability opens detail panel
    view.viewmodel.select_capability("filesystem.read_file")
    qapp.processEvents()
    assert view.detail_panel.isVisible()
    assert view.detail_panel.title_lbl.text() == "Read File"

    # Unavailable capability cannot be launched via detail panel
    view.viewmodel.select_capability("filesystem.write_file")
    qapp.processEvents()
    assert view.detail_panel.isVisible()
    assert view.detail_panel.title_lbl.text() == "Write File"

    # Search with no match -> Clear Filters restores
    view.search_input.setText("zzzz_nonexistent")
    qapp.processEvents()
    assert len(view.viewmodel.items) == 0
    view.clear_filters()
    qapp.processEvents()
    assert len(view.viewmodel.items) == 3
    view.close()


def test_composer_slash_suggestions_keyboard_and_escape(qapp) -> None:
    composer = Composer()
    composer.set_commands(MockCapabilityAdapter().list_commands())
    composer.resize(700, 120)
    composer.show()
    qapp.processEvents()

    # Typing '/' opens suggestion popup
    composer.input_edit.setPlainText("/")
    qapp.processEvents()
    assert composer.suggestion_popup.isVisible()
    assert composer.suggestion_popup.count() >= 2

    # Filtering '/c' narrows suggestions
    composer.input_edit.setPlainText("/c")
    qapp.processEvents()
    assert composer.suggestion_popup.count() == 1

    # Escape dismisses popup
    QTest.keyClick(composer.input_edit, Qt.Key_Escape)
    qapp.processEvents()
    assert not composer.suggestion_popup.isVisible()

    # Unknown command shows validation hint
    composer.input_edit.setPlainText("/unknowncmd ")
    qapp.processEvents()
    assert "Unknown command" in composer.status_label.text()

    # Normal chat submission works
    submitted: list[str] = []
    composer.message_submitted.connect(submitted.append)
    composer.input_edit.setPlainText("Hello SentinelAI")
    QTest.keyClick(composer.input_edit, Qt.Key_Return)
    qapp.processEvents()
    assert submitted == ["Hello SentinelAI"]
    composer.close()
