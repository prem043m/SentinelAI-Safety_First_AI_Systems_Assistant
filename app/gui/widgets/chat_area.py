"""Chat Area widget providing conversation flow, streaming rendering, and traces."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.history import ExecutionRecord
from app.gui.branding import load_app_icon, load_brand_pixmap
from app.gui.components import SentinelBadge, SentinelButton
from app.gui.icons import IconName
from app.gui.state import AppState
from app.gui.theme import ColorTokens, Radii, Spacing, Theme, TypeScale
from app.gui.widgets.confirmation_dialog import ConfirmationBanner
from app.gui.widgets.execution_card import ExecutionLifecycleCard
from app.gui.widgets.quiz_card import InteractiveQuizCard
from app.gui.widgets.trace_widget import TraceWidget


class MessageCard(QFrame):
    """Base card for conversation messages."""

    def __init__(self, is_user: bool, content: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.is_user = is_user
        self._raw_content = content
        self.setObjectName("UserMessageCard" if is_user else "AssistantMessageCard")
        self._init_ui(content)

    def _init_ui(self, content: str) -> None:
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)

        # Sender header + Copy button
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        hdr_row.setSpacing(6)

        sender_txt = "You" if self.is_user else "SentinelAI"
        hdr = QLabel(sender_txt, self)
        hdr.setStyleSheet(
            f"font-size: 11px; font-weight: 700; background: transparent; border: none; "
            f"color: {ColorTokens.TEXT_ACTIVE if self.is_user else Theme.ACCENT_PRIMARY};"
        )
        hdr_row.addWidget(hdr)
        hdr_row.addStretch(1)

        self.copy_btn = SentinelButton(
            "",
            variant="ghost",
            icon_name=IconName.COPY,
            accessible_name="Copy message",
            parent=self,
        )
        self.copy_btn.setFixedSize(24, 24)
        self.copy_btn.setToolTip("Copy message text")
        self.copy_btn.clicked.connect(self._copy_content)
        hdr_row.addWidget(self.copy_btn)
        layout.addLayout(hdr_row)

        # Content browser (supports Markdown & plain text)
        self.browser = QTextBrowser(self)
        self.browser.setOpenExternalLinks(False)
        self.browser.setFrameShape(QFrame.NoFrame)
        self.browser.setStyleSheet("QTextBrowser { background: transparent; border: none; padding: 0px; }")
        self.browser.viewport().setAutoFillBackground(False)
        self.browser.viewport().setStyleSheet("background: transparent;")
        self.browser.document().setDocumentMargin(2)
        self.browser.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.browser.setMarkdown(content)
        self.browser.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.browser.document().contentsChanged.connect(self._adjust_height)
        layout.addWidget(self.browser)
        QTimer.singleShot(0, self._adjust_height)

    def set_content(self, text: str) -> None:
        self._raw_content = text
        self.browser.setMarkdown(text)
        self._adjust_height()

    def _copy_content(self) -> None:
        text = self._raw_content or self.browser.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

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
        if viewport_width <= 40:
            viewport_width = max(320, self.width() - 28)
        doc.setTextWidth(float(viewport_width))
        height = int(doc.size().height()) + 6
        self.browser.setFixedHeight(max(24, height))


class ChatWelcomeWidget(QFrame):
    """Lightweight Mercury-themed welcome screen shown when the chat stream is empty."""

    prompt_selected = Signal(str)

    _EXAMPLE_PROMPTS = (
        "What capabilities do you have?",
        "List files in my workspace",
        "Summarize README.md",
        "Read my clipboard",
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatWelcomeWidget")
        self.setStyleSheet(
            f"#ChatWelcomeWidget {{ background-color: {ColorTokens.BG_SURFACE}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.CARD}px; }}"
        )
        self.setMaximumWidth(640)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.XL)
        layout.setSpacing(Spacing.MD)
        layout.setAlignment(Qt.AlignCenter)

        logo_lbl = QLabel(self)
        logo_lbl.setAlignment(Qt.AlignCenter)
        px = load_brand_pixmap("sentinelai-symbol.png", height=56)
        if px.isNull():
            px = load_app_icon().pixmap(56, 56)
        logo_lbl.setPixmap(px)
        logo_lbl.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(logo_lbl)

        title_lbl = QLabel(
            f'<span style="color:{ColorTokens.TEXT_SECONDARY};">SENTINEL</span>'
            f'<span style="color:{ColorTokens.TEXT_PRIMARY};">AI</span>',
            self,
        )
        title_lbl.setAlignment(Qt.AlignCenter)
        title_lbl.setStyleSheet(
            f"font-size: {TypeScale.PAGE_TITLE_PX}px; font-weight: 800; "
            f"letter-spacing: 1.5px; background: transparent; border: none;"
        )
        layout.addWidget(title_lbl)

        desc_lbl = QLabel(
            "Local-first desktop assistant with Archon filesystem sandboxing "
            "and policy-gated tool execution. Ask a question or choose a prompt below.",
            self,
        )
        desc_lbl.setAlignment(Qt.AlignCenter)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(
            f"color: {ColorTokens.TEXT_SECONDARY}; font-size: {TypeScale.BODY_PX}px; "
            f"background: transparent; border: none;"
        )
        layout.addWidget(desc_lbl)

        prompts_wrap = QWidget(self)
        prompts_wrap.setStyleSheet("background: transparent; border: none;")
        prompts_layout = QVBoxLayout(prompts_wrap)
        prompts_layout.setContentsMargins(0, Spacing.SM, 0, 0)
        prompts_layout.setSpacing(Spacing.SM)

        chip_qss = (
            f"QPushButton {{ background-color: {ColorTokens.BG_ELEVATED}; color: {ColorTokens.TEXT_PRIMARY}; "
            f"border: 1px solid {ColorTokens.BORDER_DEFAULT}; border-radius: {Radii.BUTTON}px; "
            f"padding: 10px 14px; font-size: {TypeScale.BODY_PX}px; text-align: left; }}"
            f"QPushButton:hover {{ background-color: {ColorTokens.BG_HOVER}; "
            f"border-color: {ColorTokens.ACCENT_PRIMARY}; color: {ColorTokens.TEXT_ACTIVE}; }}"
            f"QPushButton:focus {{ border: 1px solid {ColorTokens.BORDER_FOCUS}; }}"
        )
        for prompt_text in self._EXAMPLE_PROMPTS:
            btn = QPushButton(f"→  {prompt_text}", prompts_wrap)
            btn.setMinimumHeight(38)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAccessibleName(f"Example prompt: {prompt_text}")
            btn.setStyleSheet(chip_qss)
            btn.clicked.connect(lambda _checked=False, p=prompt_text: self.prompt_selected.emit(p))
            prompts_layout.addWidget(btn)

        layout.addWidget(prompts_wrap)


class ChatArea(QScrollArea):
    """Scrollable conversation container supporting streaming and trace cards."""

    approval_submitted = Signal()
    cancellation_submitted = Signal()
    prompt_selected = Signal(str)
    retry_requested = Signal(str)
    lifecycle_retry_requested = Signal(str)
    quiz_restart_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(20, 16, 20, 16)
        self._layout.setSpacing(16)

        self._welcome_widget = ChatWelcomeWidget(self._container)
        self._welcome_widget.prompt_selected.connect(self.prompt_selected.emit)
        self._layout.addWidget(self._welcome_widget, 0, Qt.AlignHCenter)
        self._layout.addStretch()

        self.setWidget(self._container)
        self._active_assistant_card: MessageCard | None = None
        self._current_request_card: MessageCard | None = None
        self._active_confirmation_banner: ConfirmationBanner | None = None
        self._pending_approval_note: str | None = None
        self._details_mode: str = "Auto"
        self._last_user_row: QWidget | None = None
        self._last_user_text: str = ""

    def set_details_mode(self, mode: str) -> None:
        """Set execution details expansion mode ('Auto', 'Always', 'Never')."""
        if mode not in ("Auto", "Always", "Never"):
            return
        self._details_mode = mode
        for tw in self._container.findChildren(TraceWidget):
            tw.set_details_mode(mode)

    def details_mode(self) -> str:
        return self._details_mode

    def add_user_message(self, text: str) -> None:
        """Add a user message card right-aligned."""
        self._current_request_card = None
        self._pending_approval_note = None
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addStretch(1)

        card = MessageCard(is_user=True, content=text, parent=row)
        card.setMaximumWidth(750)
        row_layout.addWidget(card, 3)

        self._last_user_text = text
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
        self._current_request_card = card
        self._insert_widget(row)
        self._scroll_to_bottom()

    def discard_active_assistant_card(self) -> None:
        """Remove an unused active assistant card from the conversation layout."""
        card = self._active_assistant_card
        self._active_assistant_card = None
        if self._current_request_card is card:
            self._current_request_card = None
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
        """Finalize the active message or add a completed card, and attach the unified Details widget."""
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

        self._current_request_card = card
        trace = self._ensure_trace_widget(card)
        if self._pending_approval_note:
            trace.set_approval_note(self._pending_approval_note)
            self._pending_approval_note = None
        trace.set_record(record)
        self._scroll_to_bottom()

    def _ensure_trace_widget(self, card: MessageCard) -> TraceWidget:
        existing = getattr(card, "_trace_widget", None)
        if isinstance(existing, TraceWidget):
            return existing
        trace = TraceWidget(details_mode=self._details_mode, parent=card)
        trace.retry_requested.connect(self.lifecycle_retry_requested.emit)
        card.layout().addWidget(trace)
        card._trace_widget = trace  # type: ignore[attr-defined]
        return trace

    def show_lifecycle_card(self, record) -> TraceWidget | None:
        """Fold ExecutionLifecycleRecord into the current request's single message block."""
        if self._current_request_card is not None:
            trace = self._ensure_trace_widget(self._current_request_card)
            trace.attach_lifecycle(record)
            self._scroll_to_bottom()
            return trace

        # If an approval banner is currently pending without a message card yet,
        # avoid adding a second standalone card below the banner.
        from app.core.lifecycle import LifecycleState
        if getattr(record, "state", None) == LifecycleState.AWAITING_APPROVAL and self._active_confirmation_banner is not None:
            return None

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        summary = getattr(record, "failure_explanation", "") or getattr(record, "result_summary", "") or ""
        card = MessageCard(is_user=False, content=summary, parent=row)
        card.setMaximumWidth(850)
        row_layout.addWidget(card, 4)
        row_layout.addStretch(1)
        self._current_request_card = card
        trace = self._ensure_trace_widget(card)
        if self._pending_approval_note:
            trace.set_approval_note(self._pending_approval_note)
            self._pending_approval_note = None
        trace.attach_lifecycle(record)
        self._insert_widget(row)
        self._scroll_to_bottom()
        return trace

    def show_quiz_card(self, session) -> InteractiveQuizCard:
        """Render an interactive QuizCard in the conversation stream."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        card = InteractiveQuizCard(session, parent=row)
        card.start_another_requested.connect(self.quiz_restart_requested.emit)
        row_layout.addWidget(card, 4)
        row_layout.addStretch(1)
        self._insert_widget(row)
        self._scroll_to_bottom()
        return card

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
        err_card.setStyleSheet(
            f"background-color: #241217; border: 1px solid #7F1D1D; border-left: 4px solid {Theme.STATUS_ERROR};"
        )
        err_layout = QVBoxLayout(err_card)

        hdr = QLabel(f"<b>Error</b> (Request ID: {request_id})")
        hdr.setStyleSheet(f"color: {Theme.STATUS_ERROR};")
        err_layout.addWidget(hdr)

        msg_lbl = QLabel(message)
        msg_lbl.setWordWrap(True)
        msg_lbl.setStyleSheet(f"color: {ColorTokens.TEXT_PRIMARY}; background: transparent; border: none;")
        err_layout.addWidget(msg_lbl)

        if self._last_user_text:
            retry_btn = SentinelButton("Retry", variant="secondary", icon_name=IconName.REFRESH, parent=err_card)
            last_prompt = self._last_user_text
            retry_btn.clicked.connect(lambda _checked=False, p=last_prompt: self.retry_requested.emit(p))
            err_layout.addWidget(retry_btn, alignment=Qt.AlignLeft)

        row_layout.addWidget(err_card)
        self._insert_widget(row)
        self._scroll_to_bottom()

    def clear_chat(self) -> None:
        """Clear all conversation cards from the view and restore the welcome card."""
        for idx in range(self._layout.count() - 1, -1, -1):
            item = self._layout.itemAt(idx)
            widget = item.widget() if item is not None else None
            if widget is not None and widget is not self._welcome_widget:
                self._layout.takeAt(idx)
                widget.setParent(None)
                widget.deleteLater()
        self._active_assistant_card = None
        self._current_request_card = None
        self._active_confirmation_banner = None
        self._pending_approval_note = None
        self._last_user_row = None
        self._welcome_widget.setVisible(True)

    def load_session_messages(self, messages: list[Any]) -> None:
        """Restore a persisted ChatStore session into the conversation view."""
        self.clear_chat()
        if not messages:
            return
        for msg in messages:
            role = getattr(msg, "role", "")
            content = getattr(msg, "content", "")
            if role == "user":
                self.add_user_message(content)
            elif role == "assistant":
                self.finish_assistant_message(content, record=None)
        self._scroll_to_bottom()

    def _insert_widget(self, widget: QWidget) -> None:
        self._welcome_widget.setVisible(False)
        # Insert above the bottom stretch spacer
        idx = max(0, self._layout.count() - 1)
        self._layout.insertWidget(idx, widget)

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(20, lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().maximum()))

    def _handle_approved(self) -> None:
        banner = self._active_confirmation_banner
        if banner is not None:
            banner.collapse_as_resolved("Approved")
            self._pending_approval_note = f"Approved: {banner.intent}"
            self._active_confirmation_banner = None
            self._remove_row(banner)
        self.approval_submitted.emit()

    def _handle_cancelled(self) -> None:
        banner = self._active_confirmation_banner
        if banner is not None:
            banner.collapse_as_resolved("Cancelled")
            self._pending_approval_note = f"Cancelled: {banner.intent}"
            self._active_confirmation_banner = None
            self._remove_row(banner)
        self.cancellation_submitted.emit()
