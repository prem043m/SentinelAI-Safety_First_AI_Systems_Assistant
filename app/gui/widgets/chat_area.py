"""Chat Area widget providing conversation flow, streaming rendering, and traces."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord
from app.gui.theme import Theme
from app.gui.widgets.confirmation_dialog import ConfirmationBanner
from app.gui.widgets.trace_widget import TraceWidget


class MessageCard(QFrame):
    """Base card for conversation messages."""

    def __init__(self, is_user: bool, content: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.is_user = is_user
        self.setObjectName("UserMessageCard" if is_user else "AssistantMessageCard")
        self._init_ui(content)

    def _init_ui(self, content: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # Sender header
        sender_txt = "You" if self.is_user else "SentinelAI"
        hdr = QLabel(sender_txt)
        hdr.setStyleSheet(
            f"font-size: 11px; font-weight: 700; color: {'#93c5fd' if self.is_user else Theme.ACCENT_PRIMARY};"
        )
        layout.addWidget(hdr)

        # Content browser (supports Markdown & plain text)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setMarkdown(content)
        self.browser.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.browser.document().contentsChanged.connect(self._adjust_height)
        layout.addWidget(self.browser)
        QTimer.singleShot(0, self._adjust_height)

    def set_content(self, text: str) -> None:
        self.browser.setMarkdown(text)
        self._adjust_height()

    def append_token(self, token: str) -> None:
        current = self.browser.toPlainText()
        self.set_content(current + token)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._adjust_height()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._adjust_height()

    def _adjust_height(self) -> None:
        doc = self.browser.document()
        viewport_width = self.browser.viewport().width()
        if viewport_width <= 0:
            viewport_width = max(160, self.width() - 24)
        doc.setTextWidth(float(viewport_width))
        height = int(doc.size().height()) + 12
        self.browser.setFixedHeight(max(32, height))


class ChatArea(QScrollArea):
    """Scrollable conversation container supporting streaming and trace cards."""

    approval_submitted = Signal()
    cancellation_submitted = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(20, 16, 20, 16)
        self._layout.setSpacing(16)
        self._layout.addStretch()

        self.setWidget(self._container)
        self._active_assistant_card: MessageCard | None = None
        self._active_confirmation_banner: ConfirmationBanner | None = None
        self._last_user_row: QWidget | None = None

    def add_user_message(self, text: str) -> None:
        """Add a user message card right-aligned."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addStretch(1)

        card = MessageCard(is_user=True, content=text, parent=row)
        card.setMaximumWidth(750)
        row_layout.addWidget(card, 3)

        self._last_user_row = row
        self._insert_widget(row)
        self._scroll_to_bottom()

    def start_streaming_assistant_message(self) -> None:
        """Begin an active streaming assistant card."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)

        card = MessageCard(is_user=False, content="", parent=row)
        card.setMaximumWidth(850)
        row_layout.addWidget(card, 4)
        row_layout.addStretch(1)

        self._active_assistant_card = card
        self._insert_widget(row)
        self._scroll_to_bottom()

    def discard_active_assistant_card(self) -> None:
        """Remove an unused active assistant card from the conversation layout."""
        card = self._active_assistant_card
        self._active_assistant_card = None
        if card is None:
            return
        row = card.parentWidget()
        if row is not None and row is not self._container:
            self._remove_row(row)
        else:
            self._remove_row(card)

    def discard_last_user_message(self) -> None:
        """Remove the most recently added user message row (used when submit is rejected)."""
        row = self._last_user_row
        self._last_user_row = None
        if row is not None:
            self._remove_row(row)

    def _remove_row(self, widget: QWidget) -> None:
        self._layout.removeWidget(widget)
        widget.setParent(None)
        widget.deleteLater()

    def append_stream_token(self, token: str) -> None:
        """Append a streamed token to the active assistant card."""
        if self._active_assistant_card is None:
            self.start_streaming_assistant_message()
        if self._active_assistant_card:
            self._active_assistant_card.append_token(token)
            self._scroll_to_bottom()

    def finish_assistant_message(self, full_text: str, record: ExecutionRecord | None = None) -> None:
        """Finalize the active message or add a completed card, and attach the trace widget."""
        if self._active_assistant_card:
            self._active_assistant_card.set_content(full_text)
            card = self._active_assistant_card
            self._active_assistant_card = None
        else:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            card = MessageCard(is_user=False, content=full_text, parent=row)
            card.setMaximumWidth(850)
            row_layout.addWidget(card, 4)
            row_layout.addStretch(1)
            self._insert_widget(row)

        # Attach collapsible trace and 'Explain What Happened' panel
        trace = TraceWidget(record=record, parent=card)
        card.layout().addWidget(trace)

        self._scroll_to_bottom()

    def show_confirmation_banner(self, intent: str, risk_level: str, message: str) -> None:
        """Render a security confirmation banner in the stream."""
        banner = ConfirmationBanner(intent, risk_level, message, parent=self._container)
        banner.approved.connect(self._handle_approved)
        banner.cancelled.connect(self._handle_cancelled)
        self._active_confirmation_banner = banner
        self._insert_widget(banner)
        self._scroll_to_bottom()

    def show_error(self, message: str, request_id: str) -> None:
        """Display a sanitized error card."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)

        err_card = QFrame()
        err_card.setObjectName("ContentCard")
        err_card.setStyleSheet(f"background-color: #261214; border-left: 4px solid {Theme.STATUS_ERROR};")
        err_layout = QVBoxLayout(err_card)

        hdr = QLabel(f"<b>Error</b> (Request ID: {request_id})")
        hdr.setStyleSheet(f"color: {Theme.STATUS_ERROR};")
        err_layout.addWidget(hdr)

        msg_lbl = QLabel(message)
        msg_lbl.setWordWrap(True)
        err_layout.addWidget(msg_lbl)

        row_layout.addWidget(err_card)
        self._insert_widget(row)
        self._scroll_to_bottom()

    def clear_chat(self) -> None:
        """Clear all conversation cards from the view."""
        while self._layout.count() > 1:
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._active_assistant_card = None
        self._active_confirmation_banner = None
        self._last_user_row = None

    def _insert_widget(self, widget: QWidget) -> None:
        # Insert above the bottom stretch spacer
        idx = max(0, self._layout.count() - 1)
        self._layout.insertWidget(idx, widget)

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(20, lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().maximum()))

    def _handle_approved(self) -> None:
        if self._active_confirmation_banner is not None:
            self._active_confirmation_banner.collapse_as_resolved("Approved")
            self._active_confirmation_banner = None
        self.approval_submitted.emit()

    def _handle_cancelled(self) -> None:
        if self._active_confirmation_banner is not None:
            self._active_confirmation_banner.collapse_as_resolved("Cancelled")
            self._active_confirmation_banner = None
        self.cancellation_submitted.emit()
