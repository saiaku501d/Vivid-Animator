"""Перелік перемикачів шарів."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.model import FileNaming, LayerSwitch
from ...core.switches import matches
from ..helpers import dialog_buttons, make_button

_NAME, _PATTERNS, _FOUND = range(3)


class SwitchesDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        switches: Sequence[LayerSwitch],
        layer_keys: Sequence[str],
        naming: FileNaming,
    ):
        """`layer_keys` – шари вибраної анімації: на них видно, що охоплює перелік."""
        super().__init__(parent)
        self.setWindowTitle("Перемикачі шарів")
        self.resize(760, 420)
        self._layer_keys = tuple(dict.fromkeys(layer_keys))
        self._naming = naming

        hint = QLabel(
            "Кожен рядок – це кнопка над деревом шарів. Вона ховає всі шари з переліку, а "
            "наступне натискання їх показує.\n\n"
            "Перелік – це частини назв через кому: початок назви (hero_fx) або суфікс. Суфікс "
            "починається з розділювача і стоїть у кінці назви, перед іншим розділювачем чи "
            "цифрою (_J). Для складніших випадків є зірочка (*fx*). Регістр не важить."
        )
        hint.setWordWrap(True)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(
            ["Назва кнопки", "Початки назв або суфікси", "Шари цієї анімації"]
        )
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        rows = self._table.verticalHeader()
        rows.setSectionsMovable(True)
        rows.setToolTip("Перетягніть, щоб змінити порядок кнопок")
        self._table.itemChanged.connect(self._on_changed)
        for switch in switches:
            self._add_row(switch.name, ", ".join(switch.patterns))
        if not switches:
            self._add_row()

        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Додати рядок", self._add_and_edit))
        buttons.addWidget(make_button("❌ Видалити вибране", self._delete_selected))
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._table)
        layout.addLayout(buttons)
        layout.addWidget(dialog_buttons(self))

    def switches(self) -> tuple[LayerSwitch, ...]:
        """У порядку на екрані, без порожніх рядків."""
        header = self._table.verticalHeader()
        rows = (header.logicalIndex(place) for place in range(self._table.rowCount()))
        return tuple(switch for row in rows if (switch := self._switch(row)).patterns)

    def accept(self) -> None:
        for row in range(self._table.rowCount()):
            switch = self._switch(row)
            if switch.name and not switch.patterns:
                text = f"Вкажіть, які шари перемикає «{switch.name}», або видаліть рядок."
                QMessageBox.warning(self, "Увага", text)
                return
        super().accept()

    def _switch(self, row: int) -> LayerSwitch:
        parts = (part.strip() for part in self._table.item(row, _PATTERNS).text().split(","))
        patterns = tuple(dict.fromkeys(part for part in parts if part))
        return LayerSwitch(
            self._table.item(row, _NAME).text().strip() or ", ".join(patterns), patterns
        )

    def _add_row(self, name: str = "", patterns: str = "") -> None:
        row = self._table.rowCount()
        with QSignalBlocker(self._table):
            self._table.insertRow(row)
            self._table.setVerticalHeaderItem(row, QTableWidgetItem("↕"))
            self._table.setItem(row, _NAME, QTableWidgetItem(name))
            self._table.setItem(row, _PATTERNS, QTableWidgetItem(patterns))
            found = QTableWidgetItem()
            found.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._table.setItem(row, _FOUND, found)
        self._show_found(row)

    def _add_and_edit(self) -> None:
        self._add_row()
        item = self._table.item(self._table.rowCount() - 1, _NAME)
        self._table.setCurrentItem(item)
        self._table.editItem(item)

    def _delete_selected(self) -> None:
        for row in sorted({item.row() for item in self._table.selectedItems()}, reverse=True):
            self._table.removeRow(row)

    def _on_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == _PATTERNS:
            self._show_found(item.row())

    def _show_found(self, row: int) -> None:
        switch = self._switch(row)
        found = [key for key in self._layer_keys if matches(key, switch, self._naming)]
        item = self._table.item(row, _FOUND)
        if found:
            item.setText(f"{len(found)}: {', '.join(found)}")
        else:
            item.setText("немає" if switch.patterns else "")
        item.setToolTip("\n".join(found))
