"""Порядок шарів і їхня початкова видимість залежно від суфікса."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ...core.model import BASE_RULE, SortingRule
from ..helpers import ask_text, dialog_buttons, make_button


class SortingDialog(QDialog):
    def __init__(self, parent: QWidget, rules: Sequence[SortingRule]):
        super().__init__(parent)
        self.setWindowTitle("Правила автоматичного сортування")
        self.resize(400, 500)

        self._list = QListWidget()
        self._list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        for rule in rules:
            self._add(rule)
        if not any(rule.text == BASE_RULE for rule in rules):
            self._add(SortingRule(BASE_RULE))

        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Додати", self._ask_new))
        buttons.addWidget(make_button("❌ Видалити", self._delete_selected))

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Додайте суфікси та розташуйте їх від заднього плану до переднього.\n\n"
                "Суфікс – це кінець назви або текст перед розділювачем чи цифрою.\n"
                "Розділювачі задано в «⚙️ Назви файлів» версії гри.\n\n"
                "Знята галочка означає, що знайдені шари з цим суфіксом\n"
                "будуть вимкнені за замовчуванням.\n\n"
                f"Тег {BASE_RULE} визначає місце для файлів без суфіксів."
            )
        )
        layout.addWidget(self._list)
        layout.addLayout(buttons)
        layout.addWidget(dialog_buttons(self))

    def rules(self) -> tuple[SortingRule, ...]:
        items = (self._list.item(row) for row in range(self._list.count()))
        return tuple(
            SortingRule(item.text(), item.checkState() == Qt.CheckState.Checked) for item in items
        )

    def _add(self, rule: SortingRule) -> None:
        item = QListWidgetItem(rule.text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if rule.visible else Qt.CheckState.Unchecked)
        self._list.addItem(item)

    def _ask_new(self) -> None:
        text = ask_text(self, "Нове правило", "Частина назви (напр. _B2):")
        if text:
            self._add(SortingRule(text))

    def _delete_selected(self) -> None:
        for item in self._list.selectedItems():
            if item.text() == BASE_RULE:
                QMessageBox.warning(self, "Увага", f"Тег {BASE_RULE} не можна видаляти.")
            else:
                self._list.takeItem(self._list.row(item))
