"""Composer widget for message input and execution control."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.gui.state import AppState
from app.gui.theme import Theme


class ComposerInput(QPlainTextEdit):
    """Multi-line text edit that captures Enter to submit and Shift+Enter for newline."""

    return_pressed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerInput")
        self.setPlaceholderText("Ask SentinelAI or enter a command... (Enter to send, Shift+Enter for newline)")
        self.setFixedHeight(56)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if event.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(event)
            else:
                event.accept()
                self.return_pressed.emit()
        else:
            super().keyPressEvent(event)


class Composer(QWidget):
    """Input area with multi-line text edit and dynamic Send/Stop button."""

    message_submitted = Signal(str)
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerContainer")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._current_state = AppState.IDLE
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)

        self.input_edit = ComposerInput(self)
        self.input_edit.return_pressed.connect(self._handle_submit)
        layout.addWidget(self.input_edit, 1)

        # Dynamic Action Button
        self.action_btn = QPushButton("Send", self)
        self.action_btn.setObjectName("PrimaryButton")
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.setFixedSize(90, 42)
        self.action_btn.clicked.connect(self._on_action_clicked)
        layout.addWidget(self.action_btn)

    def _handle_submit(self) -> None:
        if self._current_state in (AppState.PROCESSING, AppState.STREAMING, AppState.CANCEL_REQUESTED):
            return
        text = self.input_edit.toPlainText().strip()
        if text:
            self.input_edit.clear()
            self.message_submitted.emit(text)

    def _on_action_clicked(self) -> None:
        if self._current_state in (AppState.PROCESSING, AppState.STREAMING):
            self.stop_requested.emit()
        elif self._current_state == AppState.CANCEL_REQUESTED:
            # Already cancelling; ignore repeated clicks
            return
        else:
            self._handle_submit()

    def update_state(self, state: AppState) -> None:
        """Update button appearance and input state based on AppState."""
        self._current_state = state

        if state in (AppState.PROCESSING, AppState.STREAMING):
            self.action_btn.setText("Stop")
            self.action_btn.setObjectName("StopButton")
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("")  # Re-trigger QSS
        elif state == AppState.CANCEL_REQUESTED:
            self.action_btn.setText("Cancelling...")
            self.action_btn.setObjectName("StopButton")
            self.action_btn.setEnabled(False)
        else:  # IDLE, COMPLETED, CANCELLED, FAILED, WAITING_CONFIRMATION
            self.action_btn.setText("Send")
            self.action_btn.setObjectName("PrimaryButton")
            self.action_btn.setEnabled(True)
            self.action_btn.setStyleSheet("")
