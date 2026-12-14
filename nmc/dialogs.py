# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""the one dialog: describe a new cncpt"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

class ConceptDialog(QDialog):
    """The NEW CONCEPT box: a name & two opposite instructions. The engine measures
    the difference btwn them inside the mdl & that becomes the cncpt."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("New concept")
        self.setMinimumWidth(460)
        self.name = QLineEdit()
        self.name.setMaxLength(10)
        self.name.setPlaceholderText("SPOOKY")
        self.pos = QLineEdit()
        self.pos.setPlaceholderText("Answer like a ghost telling a scary story.")
        self.neg = QLineEdit()
        self.neg.setPlaceholderText("Answer in a cheerful, ordinary way.")
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Fader up means", self.pos)
        form.addRow("Fader down means", self.neg)
        hint = QLabel("Write each as an instruction to the model. The console runs a few test "
                      "prompts both ways and measures the difference inside the model.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(buttons)

    def _ok(self):
        """only accept once all three boxes are filled in"""
        if self.name.text().strip() and self.pos.text().strip() and self.neg.text().strip():
            self.accept()

    def values(self):
        """what was typed: (NAME IN CAPITALS, fader-up instruction, fader-down instruction)."""
        return self.name.text().strip().upper(), self.pos.text().strip(), self.neg.text().strip()
