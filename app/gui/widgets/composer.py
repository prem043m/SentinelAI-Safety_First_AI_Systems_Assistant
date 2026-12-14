"""Composer widget for message input, slash-command discovery, and execution control."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.gui.adapters.ports import CommandPresentationDTO, ReadinessState
from app.gui.state import AppState
from app.gui.theme import ColorTokens, Radii, Theme, TypeScale


class ComposerInput(QPlainTextEdit):
    """Multi-line text edit capturing Enter to submit, Shift+Enter for newline, and popup nav."""

    return_pressed = Signal()
    escape_pressed = Signal()
    navigate_popup = Signal(int)
    accept_popup = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerInput")
        self.setPlaceholderText("Ask SentinelAI or type / for commands... (Enter to send, Shift+Enter for newline)")
        self.setFixedHeight(56)
        self._popup_open = False

    def set_popup_open(self, is_open: bool) -> None:
        self._popup_open = is_open

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if self._popup_open:
            if key == Qt.Key_Down:
                event.accept()
                self.navigate_popup.emit(1)
                return
            if key == Qt.Key_Up:
                event.accept()
                self.navigate_popup.emit(-1)
                return
            if key == Qt.Key_Escape:
                event.accept()
                self.escape_pressed.emit()
                return
            if key in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
                event.accept()
                self.accept_popup.emit()
                return

        if key in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
            else:
                event.accept()
                self.return_pressed.emit()
        else:
            super().keyPressEvent(event)


class CommandSuggestionPopup(QListWidget):
    """Floating suggestion list for slash commands discovered from the backend registry."""

    command_chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.ToolTip)
        self.setObjectName("CommandSuggestionPopup")
        self.setFocusPolicy(Qt.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumWidth(420)
        self.setMaximumHeight(220)
        self.setStyleSheet(
            f"#CommandSuggestionPopup {{ background-color: {ColorTokens.BG_ELEVATED}; "
            f"color: {ColorTokens.TEXT_PRIMARY}; border: 1px solid {ColorTokens.BORDER_DEFAULT}; "
            f"border-radius: {Radii.POPOVER}px; padding: 4px; font-size: {TypeScale.BODY_PX}px; }}"
            f"#CommandSuggestionPopup::item {{ padding: 6px 10px; border-radius: {Radii.PILL}px; }}"
            f"#CommandSuggestionPopup::item:selected {{ background-color: {ColorTokens.BG_HOVER}; "
            f"color: {ColorTokens.TEXT_ACTIVE}; }}"
            f"#CommandSuggestionPopup::item:hover {{ background-color: {ColorTokens.BG_HOVER}; }}"
        )
        self.itemClicked.connect(self._on_item_clicked)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        cmd = item.data(Qt.UserRole)
        if cmd:
            self.command_chosen.emit(str(cmd))

    def move_selection(self, delta: int) -> None:
        if self.count() == 0:
            return
        row = self.currentRow()
        if row < 0:
            row = 0
        else:
            row = (row + delta) % self.count()
        self.setCurrentRow(row)

    def accept_current(self) -> str | None:
        item = self.currentItem()
        if item is None:
            return None
        cmd = item.data(Qt.UserRole)
        return str(cmd) if cmd else None


class Composer(QWidget):
    """Input area with slash-command discovery, multi-line edit, and Send/Stop button."""

    message_submitted = Signal(str)
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerContainer")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._current_state = AppState.IDLE
        self._commands: list[CommandPresentationDTO] = []
        self._dismissed_for_prefix: str | None = None
        self._init_ui()

    def _init_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 6, 16, 10)
        outer.setSpacing(6)

        self.status_label = QLabel("State: Idle", self)
        self.status_label.setStyleSheet(
            f"color: {ColorTokens.TEXT_MUTED}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )
        outer.addWidget(self.status_label)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.input_edit = ComposerInput(self)
        self.input_edit.return_pressed.connect(self._handle_submit)
        self.input_edit.textChanged.connect(self._on_text_changed)
        self.input_edit.navigate_popup.connect(self._on_navigate_popup)
        self.input_edit.accept_popup.connect(self._on_accept_popup)
        self.input_edit.escape_pressed.connect(self.dismiss_suggestions)
        row.addWidget(self.input_edit, 1)

        self.action_btn = QPushButton("Send", self)
        self.action_btn.setObjectName("PrimaryButton")
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.setFixedSize(90, 42)
        self.action_btn.clicked.connect(self._on_action_clicked)
        row.addWidget(self.action_btn)
        outer.addLayout(row)

        self.suggestion_popup = CommandSuggestionPopup(self)
        self.suggestion_popup.command_chosen.connect(self._insert_command)
        self.suggestion_popup.hide()

    def set_commands(self, commands: Sequence[CommandPresentationDTO]) -> None:
        """Populate authoritative slash command definitions."""
        self._commands = list(commands)

    def _on_text_changed(self) -> None:
        text = self.input_edit.toPlainText()
        stripped = text.lstrip()
        if not stripped.startswith("/") or "\n" in text:
            self._dismissed_for_prefix = None
            self.dismiss_suggestions()
            self._refresh_idle_status()
            return

        # Only show autocomplete popup while typing the command token (before first space)
        if " " in stripped:
            self.dismiss_suggestions()
            self._update_command_validation_hint(stripped)
            return

        if self._dismissed_for_prefix == stripped:
            return

        self._dismissed_for_prefix = None
        query = stripped.lower()
        matches = [
            cmd
            for cmd in self._commands
            if cmd.command.lower().startswith(query)
            or any(a.lower().startswith(query) for a in cmd.aliases)
        ]
        if not matches:
            self.dismiss_suggestions()
            self._update_command_validation_hint(stripped)
            return

        self.suggestion_popup.clear()
        for cmd in matches:
            tag = "" if cmd.readiness == ReadinessState.AVAILABLE else f" [{cmd.readiness.value}]"
            usage = cmd.usage or cmd.command
            label = f"{usage}{tag} — {cmd.description}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, cmd.command)
            self.suggestion_popup.addItem(item)

        self.suggestion_popup.setCurrentRow(0)
        self._position_popup()
        self.suggestion_popup.show()
        self.input_edit.set_popup_open(True)
        self._refresh_idle_status()

    def _update_command_validation_hint(self, stripped: str) -> None:
        if self._current_state not in (AppState.IDLE, AppState.COMPLETED, AppState.CANCELLED, AppState.FAILED):
            return
        cmd_token = stripped.split()[0].lower()
        known = {c.command.lower(): c for c in self._commands}
        for c in self._commands:
            for a in c.aliases:
                known[a.lower()] = c
        matched = known.get(cmd_token)
        if matched is None and self._commands:
            self.status_label.setText(f"Unknown command '{cmd_token}' — type /help for available commands")
            self.status_label.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
        elif matched is not None and matched.readiness != ReadinessState.AVAILABLE:
            reason = matched.unavailable_reason or matched.readiness.value
            self.status_label.setText(f"Command '{matched.command}' unavailable: {reason}")
            self.status_label.setStyleSheet(
                f"color: {ColorTokens.STATUS_WARNING}; font-size: {TypeScale.CAPTION_PX}px; "
                f"background: transparent; border: none;"
            )
        else:
            self._refresh_idle_status()

    def _refresh_idle_status(self) -> None:
        if self._current_state in (AppState.IDLE, AppState.COMPLETED, AppState.CANCELLED, AppState.FAILED):
            text, color = self._STATE_LABELS.get(self._current_state, ("State: Idle", ColorTokens.TEXT_MUTED))
            self.status_label.setText(text)
            self.status_label.setStyleSheet(
                f"color: {color}; font-size: {TypeScale.CAPTION_PX}px; background: transparent; border: none;"
            )

    def _position_popup(self) -> None:
        pos = self.input_edit.mapToGlobal(QPoint(0, 0))
        popup_h = min(220, max(44, self.suggestion_popup.count() * 32 + 12))
        self.suggestion_popup.setFixedWidth(max(420, min(680, self.input_edit.width())))
        self.suggestion_popup.setFixedHeight(popup_h)
        self.suggestion_popup.move(pos.x(), pos.y() - popup_h - 6)

    def _on_navigate_popup(self, delta: int) -> None:
        self.suggestion_popup.move_selection(delta)

    def _on_accept_popup(self) -> None:
        cmd = self.suggestion_popup.accept_current()
        if cmd:
            self._insert_command(cmd)

    def _insert_command(self, cmd: str) -> None:
        self.dismiss_suggestions()
        self.input_edit.setPlainText(f"{cmd} ")
        cursor = self.input_edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.input_edit.setTextCursor(cursor)
        self.input_edit.setFocus()

    def dismiss_suggestions(self) -> None:
        stripped = self.input_edit.toPlainText().lstrip()
        if stripped.startswith("/"):
            self._dismissed_for_prefix = stripped
        self.suggestion_popup.hide()
        self.input_edit.set_popup_open(False)

    def _handle_submit(self) -> None:
        if self._current_state in (AppState.PROCESSING, AppState.STREAMING, AppState.CANCEL_REQUESTED):
            return
        self.dismiss_suggestions()
        text = self.input_edit.toPlainText().strip()
        if text:
            self.input_edit.clear()
            self.message_submitted.emit(text)

    def _on_action_clicked(self) -> None:
        if self._current_state in (AppState.PROCESSING, AppState.STREAMING):
            self.stop_requested.emit()
        elif self._current_state == AppState.CANCEL_REQUESTED:
            return
        else:
            self._handle_submit()

    _STATE_LABELS = {
        AppState.IDLE: ("State: Idle", ColorTokens.TEXT_MUTED),
        AppState.PROCESSING: ("State: Execution started...", ColorTokens.ACCENT_PRIMARY),
        AppState.STREAMING: ("State: Streaming response...", ColorTokens.ACCENT_PRIMARY),
        AppState.WAITING_CONFIRMATION: ("State: Waiting for an approval decision", ColorTokens.STATUS_WARNING),
        AppState.CANCEL_REQUESTED: ("State: Cancelling...", ColorTokens.STATUS_WARNING),
        AppState.CANCELLED: ("State: Cancelled", ColorTokens.TEXT_MUTED),
        AppState.COMPLETED: ("State: Completed", ColorTokens.STATUS_SUCCESS),
        AppState.FAILED: ("State: Failed", ColorTokens.STATUS_ERROR),
    }

    def update_state(self, state: AppState) -> None:
        """Update button appearance and input state based on AppState."""
        self._current_state = state
        label_text, label_color = self._STATE_LABELS.get(state, ("State: Idle", ColorTokens.TEXT_MUTED))
        self.status_label.setText(label_text)
        self.status_label.setStyleSheet(
            f"color: {label_color}; font-size: {TypeScale.CAPTION_PX}px; "
            f"background: transparent; border: none;"
        )

        if state in (AppState.PROCESSING, AppState.STREAMING):
            self.action_btn.setText("Stop")
            self.action_btn.setObjectName("StopButton")
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("")
        elif state == AppState.CANCEL_REQUESTED:
            self.action_btn.setText("Cancelling...")
            self.action_btn.setObjectName("StopButton")
            self.action_btn.setEnabled(False)
        else:
            self.action_btn.setText("Send")
            self.action_btn.setObjectName("PrimaryButton")
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("")
