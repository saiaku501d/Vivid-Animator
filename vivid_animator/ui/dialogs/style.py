"""Один стиль: назва, затверджені значення та суфікси шарів, яким він потрібен."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox

from ...core.model import Style
from ..dialog_preview import main_column
from ..helpers import dialog_buttons
from .settings_form import StyleForm


class StyleDialog(QDialog):
    changed = pyqtSignal()

    def __init__(self, parent, style: Style, *, taken: Collection[str] = ()):
        """`taken` – назви інших стилів."""
        super().__init__(parent)
        self.setWindowTitle("Стиль")
        self.setMinimumWidth(460)
        self._style = style
        self._taken = {name.casefold() for name in taken}

        self._name = QLineEdit(style.name)
        self._name.setPlaceholderText("напр. Тіні")
        self._suffixes = QLineEdit(", ".join(style.suffixes))
        self._suffixes.setPlaceholderText("необов'язково, через кому, напр. _S, _shadow")
        self._suffixes.setToolTip(
            "Шари з таким суфіксом, знайдені за шаблонами, одразу отримають стиль.\n"
            "Суфікс – це кінець назви або текст перед розділювачем чи цифрою."
        )
        form = QFormLayout()
        form.addRow("Назва:", self._name)
        form.addRow("Суфікси шарів:", self._suffixes)
        self._form = StyleForm(style.settings)

        hint = QLabel(
            "Позначте налаштування, які стиль визначає. Решта в кожного шару чи об'єкта своя."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")

        layout = main_column(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self._form)
        layout.addStretch()
        layout.addWidget(dialog_buttons(self))
        self._form.changed.connect(self.changed)

    def result_style(self) -> Style:
        suffixes = (part.strip() for part in self._suffixes.text().split(","))
        return replace(
            self._style,
            name=self._name.text().strip(),
            settings=self._form.settings(),
            suffixes=tuple(dict.fromkeys(suffix for suffix in suffixes if suffix)),
        )

    def accept(self) -> None:
        problem = self._find_problem()
        if problem:
            QMessageBox.warning(self, "Увага", problem)
        else:
            super().accept()

    def _find_problem(self) -> str | None:
        style = self.result_style()
        if not style.name:
            return "Вкажіть назву стилю."
        if style.name.casefold() in self._taken:
            return f"Стиль «{style.name}» уже є."
        if not style.settings:
            return "Позначте хоч одне налаштування, яке стиль визначає."
        return self._form.find_problem()
