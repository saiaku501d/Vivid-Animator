"""Словник: підписи, які додаються до назв шарів у дереві."""

from __future__ import annotations

from collections.abc import Mapping

from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..helpers import dialog_buttons, make_button


class DictionaryDialog(QDialog):
    def __init__(self, parent: QWidget, rules: Mapping[str, str]):
        super().__init__(parent)
        self.setWindowTitle("Словник підписів шарів")
        self.resize(450, 400)

        self._table = QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels(["Текст у назві (напр. _J)", "Підпис (напр. куртка)"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for text, label in rules.items():
            self._add_row(text, label)

        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Додати рядок", self._add_row))
        buttons.addWidget(make_button("❌ Видалити вибране", self._delete_selected))

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Вкажіть точний текст (з урахуванням регістру) та підпис, який додасться до шару."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self._table)
        layout.addLayout(buttons)
        layout.addWidget(dialog_buttons(self))

    def rules(self) -> dict[str, str]:
        rows = ((self._cell(row, 0), self._cell(row, 1)) for row in range(self._table.rowCount()))
        return {text: label for text, label in rows if text}

    def _cell(self, row: int, column: int) -> str:
        item = self._table.item(row, column)
        return item.text().strip() if item else ""

    def _add_row(self, text: str = "", label: str = "") -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        self._table.setItem(row, 0, QTableWidgetItem(text))
        self._table.setItem(row, 1, QTableWidgetItem(label))

    def _delete_selected(self) -> None:
        for row in sorted({item.row() for item in self._table.selectedItems()}, reverse=True):
            self._table.removeRow(row)
