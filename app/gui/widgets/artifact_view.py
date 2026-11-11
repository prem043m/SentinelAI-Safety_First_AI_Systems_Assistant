"""Artifact Browser widget.

Implements Section 12 & User Recommendation 4:
- Artifact cards with ID, type, timestamp, size, summary
- [ View ] dialog for inspection
- [ Copy ] action to copy artifact content to system clipboard
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.artifacts.models import Artifact
from app.gui.theme import Theme


class ArtifactDetailDialog(QDialog):
    """Modal dialog displaying complete artifact content."""

    def __init__(self, artifact: Artifact, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Artifact: {artifact.id} ({artifact.name})")
        self.resize(600, 400)
        self._init_ui(artifact)

    def _init_ui(self, artifact: Artifact) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        meta_lbl = QLabel(f"<b>Type:</b> {artifact.type.value} | <b>Size:</b> {len(artifact.content)} bytes | <b>Request:</b> {artifact.request_id}")
        meta_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 11px;")
        layout.addWidget(meta_lbl)

        edit = QPlainTextEdit(artifact.content)
        edit.setReadOnly(True)
        edit.setStyleSheet(f"background-color: {Theme.BG_INPUT}; font-family: {Theme.MONO_FONT};")
        layout.addWidget(edit)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        copy_btn = QPushButton("Copy to Clipboard")
        copy_btn.setObjectName("SecondaryButton")
        copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(artifact.content))
        btn_layout.addWidget(copy_btn)

        close_btn = QPushButton("Close")
        close_btn.setObjectName("PrimaryButton")
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)


class ArtifactCard(QFrame):
    """Card displaying a single session artifact."""

    def __init__(self, artifact: Artifact, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.artifact = artifact
        self.setObjectName("ContentCard")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        # Header: ID and Type
        hdr_layout = QHBoxLayout()
        id_lbl = QLabel(self.artifact.id)
        id_lbl.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {Theme.ACCENT_PRIMARY};")
        hdr_layout.addWidget(id_lbl)

        type_lbl = QLabel(self.artifact.type.value.upper())
        type_lbl.setStyleSheet(
            f"background-color: {Theme.BG_INPUT}; color: {Theme.TEXT_SECONDARY}; border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 600;"
        )
        hdr_layout.addWidget(type_lbl)

        hdr_layout.addStretch()

        time_str = datetime.fromtimestamp(self.artifact.timestamp, tz=timezone.utc).strftime("%H:%M:%S")
        time_lbl = QLabel(f"{time_str} ({len(self.artifact.content)} B)")
        time_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
        hdr_layout.addWidget(time_lbl)
        layout.addLayout(hdr_layout)

        # Name / Title
        name_lbl = QLabel(self.artifact.name)
        name_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-weight: 600; font-size: 12px;")
        layout.addWidget(name_lbl)

        # Content Preview (bounded snippet)
        snippet = (self.artifact.content or "").strip().replace("\n", " ")
        if len(snippet) > 120:
            snippet = snippet[:117] + "..."
        prev_lbl = QLabel(f'"{snippet}"')
        prev_lbl.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-style: italic; font-size: 11px;")
        prev_lbl.setWordWrap(True)
        layout.addWidget(prev_lbl)

        # Action Buttons: [ View ] [ Copy ]
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        view_btn = QPushButton("View")
        view_btn.setObjectName("SecondaryButton")
        view_btn.clicked.connect(self._open_detail)
        btn_layout.addWidget(view_btn)

        copy_btn = QPushButton("Copy")
        copy_btn.setObjectName("SecondaryButton")
        copy_btn.clicked.connect(self._copy_content)
        btn_layout.addWidget(copy_btn)

        layout.addLayout(btn_layout)

    def _open_detail(self) -> None:
        dlg = ArtifactDetailDialog(self.artifact, self)
        dlg.exec()

    def _copy_content(self) -> None:
        QGuiApplication.clipboard().setText(self.artifact.content)


class ArtifactView(QWidget):
    """View displaying all session artifacts produced by tools."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cards: list[QWidget] = []
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        title_lbl = QLabel("Artifact Repository")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("ChatScroll")

        self.container = QWidget()
        self.cards_layout = QVBoxLayout(self.container)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(10)

        self.empty_lbl = QLabel("No artifacts produced in this session yet. Tools automatically generate artifacts during execution.")
        self.empty_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 13px; padding: 40px;")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.cards_layout.addWidget(self.empty_lbl)
        self.cards_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

    def load_artifacts(self, artifacts: Sequence[Artifact]) -> None:
        """Populate the artifact cards from the session ArtifactStore."""
        for card in self._cards:
            self.cards_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        if not artifacts:
            self.empty_lbl.setVisible(True)
            return

        self.empty_lbl.setVisible(False)
        for art in artifacts:
            card = ArtifactCard(art, parent=self.container)
            self._cards.append(card)
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
