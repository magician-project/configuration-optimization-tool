"""
ArtifactsTab — the "Artifacts" tab of the module detail dialog: the configuration files a module
generated, readable and copyable without touching the file system.

Every file is a block that unfolds to show its content read-only; Copy and Save as… sit on the
block. The tab only presents an ArtifactListing (app/engine/artifact_listing.py). Files are read
when a block unfolds or is copied, so a file that disappeared after the listing was made shows up
as "not found" instead of raising.
"""

from __future__ import annotations

import html
import re
import shutil
from typing import Dict, List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from app.engine.artifact_listing import ArtifactEntry, ArtifactListing, read_artifact

# Short artifacts that are meant to be pasted (shell arguments): their block starts unfolded.
_UNFOLDED_ARTIFACTS = {"launch_args"}

_NOT_FOUND = "Not found"
_NOT_FOUND_TEXT = "This file was not found: it was moved or deleted. Run Compute again to generate it."
_NOT_FOUND_RUNTIME_TEXT = "This file was not found: it was moved or deleted. Deploy the runtime again to write it."

_TEXT_HEIGHT = 90      # plain text (launch arguments) wraps and is short
_CODE_HEIGHT = 260     # YAML and JSON scroll inside the block


def _format(colour: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(colour))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    fmt.setFontItalic(italic)
    return fmt


_NUMBER = (re.compile(r"(?<![\w.])-?\d+(\.\d+)?([eE][-+]?\d+)?(?![\w.])"), _format("#b45309"))
_LITERAL = (re.compile(r"\b(true|false|null|yes|no|True|False|None)\b"), _format("#7c3aed"))
_STRING = (re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\''), _format("#047857"))
_KEY_JSON = (re.compile(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), _format("#1d4ed8", bold=True))
_KEY_YAML = (re.compile(r"^\s*(?:-\s+)?[\w.\-/]+(?=\s*:)", re.MULTILINE), _format("#1d4ed8", bold=True))
_COMMENT = (re.compile(r"#.*$"), _format("#6b7280", italic=True))

# Later rules override earlier ones, so keys and comments win over the values they contain.
_RULES: Dict[str, List[Tuple[re.Pattern, QTextCharFormat]]] = {
    "yaml": [_NUMBER, _LITERAL, _STRING, _KEY_YAML, _COMMENT],
    "json": [_NUMBER, _LITERAL, _STRING, _KEY_JSON],
    "text": [],
}


class ArtifactHighlighter(QSyntaxHighlighter):
    """Light YAML and JSON colouring, per line; other kinds are left uncoloured."""

    def __init__(self, document, kind: str = "text") -> None:
        super().__init__(document)
        self._kind = kind if kind in _RULES else "text"

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in _RULES[self._kind]:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


def _banner(text: str, background: str, colour: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(
        f"background: {background}; color: {colour}; padding: 6px 10px; border-radius: 4px;"
    )
    return label


def _tag(text: str, background: str, colour: str) -> QLabel:
    tag = QLabel(text)
    tag.setStyleSheet(
        f"background: {background}; color: {colour}; border: none; border-radius: 3px; "
        "padding: 1px 6px; font-size: 10px; font-weight: bold;"
    )
    return tag


class _ArtifactBlock(QFrame):
    """One file: a clickable header that unfolds the read-only content, with Copy and Save as…."""

    def __init__(self, entry: ArtifactEntry, parent=None) -> None:
        super().__init__(parent)
        self._entry = entry
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("_ArtifactBlock { border: 1px solid #e5e7eb; border-radius: 6px; }")
        box = QVBoxLayout(self)
        box.setSpacing(4)

        top = QHBoxLayout()
        self._toggle = QToolButton()
        self._toggle.setObjectName(f"toggle_{entry.name}")
        self._toggle.setCheckable(True)
        self._toggle.setArrowType(Qt.ArrowType.RightArrow)
        self._toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._toggle.setText(entry.filename)
        self._toggle.setEnabled(entry.exists)
        self._toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle.setStyleSheet("QToolButton { border: none; font-weight: bold; font-size: 13px; }")
        self._toggle.toggled.connect(self._on_toggled)
        top.addWidget(self._toggle)
        kind = QLabel(f"<small>{html.escape(entry.name)} · {entry.kind}</small>")
        top.addWidget(kind)
        if not entry.exists:
            top.addWidget(_tag(_NOT_FOUND, "#fee2e2", "#991b1b"))
        if entry.out_of_date:
            action = "compute and deploy again" if entry.shared_runtime else "compute again"
            top.addWidget(_tag(f"Out of date: {action}", "#fef3c7", "#92400e"))
        top.addStretch()
        for text, name, handler in (("Copy", "copy", self._copy), ("Save as…", "save", self._save_as)):
            button = QPushButton(text)
            button.setObjectName(f"{name}_{entry.name}")
            button.setEnabled(entry.exists)
            button.clicked.connect(handler)
            top.addWidget(button)
        box.addLayout(top)

        path = QLabel(entry.path)
        path.setStyleSheet("color: #6b7280; font-size: 11px;")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        box.addWidget(path)

        self._viewer = QPlainTextEdit()
        self._viewer.setObjectName(f"viewer_{entry.name}")
        self._viewer.setReadOnly(True)
        self._viewer.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        if entry.kind == "text":
            self._viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            self._viewer.setFixedHeight(_TEXT_HEIGHT)
        else:
            self._viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self._viewer.setFixedHeight(_CODE_HEIGHT)
        self._highlighter = ArtifactHighlighter(self._viewer.document(), entry.kind)
        self._viewer.hide()
        box.addWidget(self._viewer)

        if entry.exists and entry.name in _UNFOLDED_ARTIFACTS:
            self._toggle.setChecked(True)

    def _on_toggled(self, unfolded: bool) -> None:
        self._toggle.setArrowType(Qt.ArrowType.DownArrow if unfolded else Qt.ArrowType.RightArrow)
        if unfolded:
            self._load()
        self._viewer.setVisible(unfolded)

    def _load(self) -> None:
        text = read_artifact(self._entry)
        if text is None:
            text = _NOT_FOUND_RUNTIME_TEXT if self._entry.shared_runtime else _NOT_FOUND_TEXT
        self._viewer.setPlainText(text.strip("\n"))

    def _copy(self) -> None:
        text = read_artifact(self._entry)
        if text is None:
            self._toggle.setChecked(True)
            self._load()
            return
        QApplication.clipboard().setText(text)

    def _save_as(self) -> None:
        target, _filter = QFileDialog.getSaveFileName(self, "Save artifact as", self._entry.filename)
        if not target:
            return
        try:
            shutil.copyfile(self._entry.path, target)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", f"{self._entry.filename} could not be saved: {exc}")


class ArtifactsTab(QWidget):
    def __init__(self, listing: ArtifactListing, parent=None) -> None:
        super().__init__(parent)
        self._listing = listing
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        root.setSpacing(8)
        listing = self._listing

        if listing.retrain_required:
            banner = _banner(f"Retraining required. {listing.retrain_hint}", "#ede9fe", "#5b21b6")
            banner.setObjectName("retrain_banner")
            root.addWidget(banner)
        if listing.runtime_note:
            root.addWidget(_banner(listing.runtime_note, "#f3f4f6", "#374151"))

        if not listing.entries:
            root.addWidget(QLabel(self._empty_text()))
            root.addStretch()
            return

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        blocks = QVBoxLayout(inner)
        blocks.setContentsMargins(0, 0, 0, 0)
        blocks.setSpacing(8)
        for entry in listing.entries:
            blocks.addWidget(_ArtifactBlock(entry))
        blocks.addStretch()
        scroll.setWidget(inner)
        root.addWidget(scroll, stretch=1)

    def _empty_text(self) -> str:
        if self._listing.runtime_note:
            return "The runtime params.yaml is available here after a successful Deploy."
        return "This module did not generate configuration files."
