"""Меню «Правка»: скасування й повернення дій."""

from __future__ import annotations

from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QMenu, QWidget

from ..services.workspace import Workspace


class EditMenu(QMenu):
    def __init__(self, workspace: Workspace, parent: QWidget):
        super().__init__("Правка", parent)
        self._workspace = workspace
        self._undo = self.addAction("")
        self._undo.setShortcut(QKeySequence("Ctrl+Z"))
        self._undo.triggered.connect(lambda: workspace.undo())
        self._redo = self.addAction("")
        self._redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self._redo.triggered.connect(lambda: workspace.redo())
        workspace.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        for action, verb, label in (
            (self._undo, "Скасувати", self._workspace.undo_label),
            (self._redo, "Повернути", self._workspace.redo_label),
        ):
            action.setText(f"{verb}: {label}" if label else verb)
            action.setEnabled(label is not None)
