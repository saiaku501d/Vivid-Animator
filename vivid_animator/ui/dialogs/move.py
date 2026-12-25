"""Вибір папки, куди перенести анімації."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.edits import Items
from ...core.model import Location, Project
from ..helpers import dialog_buttons


class MoveDialog(QDialog):
    def __init__(self, parent: QWidget, project: Project, items: Items, profile: str):
        super().__init__(parent)
        self.setWindowTitle("Перенесення")
        self.resize(420, 480)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        rows: dict[Location, QTreeWidgetItem] = {}
        for name in project.profiles:
            rows[Location(name)] = QTreeWidgetItem([f"👤 {name}"])
        self._tree.addTopLevelItems(list(rows.values()))
        for folder in sorted(project.folders, key=lambda f: (len(f.path), f.name.lower())):
            if any(moved.contains(folder) for moved in items.folders):
                continue  # папку не можна перенести в неї саму
            rows[folder] = QTreeWidgetItem([f"📁 {folder.name}"])
            rows[folder.parent].addChild(rows[folder])
        self._rows = rows
        rows[Location(profile)].setExpanded(True)

        self._buttons = dialog_buttons(self)
        self._ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText("Перенести")
        self._ok.setEnabled(False)
        self._tree.itemSelectionChanged.connect(
            lambda: self._ok.setEnabled(self.target() is not None)
        )
        self._tree.itemDoubleClicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Оберіть профіль або папку:"))
        layout.addWidget(self._tree)
        layout.addWidget(self._buttons)

    def target(self) -> Location | None:
        selected = self._tree.selectedItems()
        return next((loc for loc, row in self._rows.items() if row in selected), None)
