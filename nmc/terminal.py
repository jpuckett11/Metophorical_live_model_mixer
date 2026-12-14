# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""term panel: type a prompt at the bottom, watch the model's ans stream in above"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QTextEdit, QVBoxLayout, QWidget

MONO = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace"]
#text colors: the ans, your prompt, notes, run headings, errors
C_OUT = QColor("#d9c2ff")
C_PROMPT = QColor("#ffffff")
C_DIM = QColor("#7d6e9e")
C_HEAD = QColor("#e05cf5")
C_ERR = QColor("#ff5c7a")


class PromptLine(QLineEdit):
    """the prompt box. The Up & Down arrow keys step thru prompts typed b4"""

    def __init__(self):
        super().__init__()
        self.history: list[str] = []
        self._at = 0

    def remember(self, text: str):
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self._at = len(self.history)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Up and self.history:
            self._at = max(0, self._at - 1)
            self.setText(self.history[self._at])
        elif ev.key() == Qt.Key.Key_Down and self.history:
            self._at = min(len(self.history), self._at + 1)
            self.setText(self.history[self._at] if self._at < len(self.history) else "")
        else:
            super().keyPressEvent(ev)


class Terminal(QWidget):
    """the whole panel. 'submitted' fires when Enter is pressed on a prompt"""
    submitted = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("terminal")
        font = QFont()
        font.setFamilies(MONO)
        font.setPixelSize(14)
        self.out = QTextEdit()
        self.out.setReadOnly(True)
        self.out.setFont(font)
        self.out.setObjectName("termOut")
        self.out.document().setMaximumBlockCount(6000)      # keep the last 6,000 lines; older ones drop off the top
        self._mid_line = False # True while the last thing written didnt end its line
        self.line = PromptLine()
        self.line.setFont(font)
        self.line.setObjectName("termIn")
        self.line.setPlaceholderText("type a prompt, press Enter")
        self.line.returnPressed.connect(self._submit)
        caret = QLabel(">")
        caret.setFont(font)
        caret.setObjectName("termCaret")
        row = QHBoxLayout()
        row.setContentsMargins(10, 6, 10, 8)
        row.setSpacing(8)
        row.addWidget(caret)
        row.addWidget(self.line, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.out, 1)
        lay.addLayout(row)

    def _submit(self):
        text = self.line.text().strip()
        if text:
            self.line.remember(text)
            self.line.clear()
            self.submitted.emit(text)

    def _write(self, text: str, color: QColor, bold: bool = False):
        """Add text in a color. The view only follows along to the bottom if it was already there,
        so you can scroll back mid-run without being yanked down."""
        bar = self.out.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 4
        cur = self.out.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        fmt.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
        cur.insertText(text, fmt)
        if text:
            self._mid_line = not text.endswith("\n")
        if stick:
            bar.setValue(bar.maximum())


    def _fresh_line(self):
        """make sure the next thing written starts on a new line"""
        if self._mid_line:
            self._write("\n", C_DIM)

    def log(self, text: str, error: bool = False):
        """A gray note from the program, or a red one for an error"""
        self._fresh_line()
        self._write(text + "\n", C_ERR if error else C_DIM)

    def begin_run(self, header: str, prompt: str, settings: str):
        """the heading for a run: its num & mode, where the faders were, and the prompt"""
        self._fresh_line()
        self._write("\n" + header + "\n", C_HEAD, bold=True)
        if settings:
            self._write(settings + "\n", C_DIM)
        self._write("> " + prompt + "\n", C_PROMPT, bold=True)

    def stream(self, piece: str):
        """add a piece of the model's answer as it arrives."""
        self._write(piece, C_OUT)

    def end_run(self, summary: str):
        """the summary line after a run"""
        self._fresh_line()
        self._write(summary + "\n", C_DIM)
