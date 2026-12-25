"""Назва й папка версії гри."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..helpers import dialog_buttons, make_button


class VersionDialog(QDialog):
    def __init__(self, parent: QWidget, name: str = "", path: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Налаштування версії гри")
        self.setMinimumWidth(400)
        self._name = QLineEdit(name)
        self._path = QLineEdit(path)

        path_row = QHBoxLayout()
        path_row.addWidget(self._path)
        path_row.addWidget(make_button("Огляд...", self._browse))

        form = QFormLayout()
        form.addRow("Власна назва:", self._name)
        form.addRow("Шлях до папки:", path_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(dialog_buttons(self))

    @property
    def name(self) -> str:
        return self._name.text().strip()

    @property
    def path(self) -> str:
        return self._path.text().strip()

    def accept(self) -> None:
        if self.name and self.path:
            super().accept()
        else:
            QMessageBox.warning(self, "Увага", "Вкажіть назву та папку.")

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Оберіть спільну папку гри", self.path)
        if folder:
            self._path.setText(folder)
            if not self.name:
                self._name.setText(Path(folder).name)
