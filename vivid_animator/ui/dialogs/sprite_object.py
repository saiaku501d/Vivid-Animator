"""Налаштування об'єкта: шаблон пошуку файлів і параметри малювання."""

from __future__ import annotations

from dataclasses import replace

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ...core.model import SpriteObject
from ..helpers import dialog_buttons
from .settings_form import SettingsForm


class SpriteObjectDialog(QDialog):
    def __init__(
        self, parent: QWidget, obj: SpriteObject | None = None, *, background: bool = False
    ):
        """`background` – об'єкт фону: його зображення нерухомі, тож кадрів не вибирають."""
        super().__init__(parent)
        self.setWindowTitle("Налаштування об'єкта")
        self.setMinimumWidth(380)
        self._original = obj or SpriteObject(name="", pattern="")

        self._name = QLineEdit(self._original.name)
        self._pattern = QLineEdit(self._original.pattern)
        self._pattern.setPlaceholderText(
            "напр. forest або Forest/*" if background else "напр. hero_idle або *hero*_B*"
        )
        self._pattern.setToolTip(
            "* – будь-який текст. Без зірочки це початок назви,\n"
            "напр. група, скопійована з Vivid Inspector (Ctrl+C)."
        )
        self._exclusions = QLineEdit(self._original.exclusions)
        self._exclusions.setPlaceholderText("через кому")
        self._duplicates = QCheckBox("Дозволити дублювання файлів 🔄")
        self._duplicates.setChecked(self._original.allow_duplicates)

        form = QFormLayout()
        form.addRow("Назва:", self._name)
        form.addRow("Шаблон назви:", self._pattern)
        form.addRow("Виключення:", self._exclusions)
        form.addRow("", self._duplicates)
        self._settings = SettingsForm(self._original.settings, background=background)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self._settings)
        layout.addWidget(dialog_buttons(self))

    def result_object(self) -> SpriteObject:
        """Об'єкт з новими налаштуваннями; шари й колір лишаються попередніми."""
        return replace(
            self._original,
            name=self._name.text().strip(),
            pattern=self._pattern.text().strip(),
            exclusions=self._exclusions.text().strip(),
            allow_duplicates=self._duplicates.isChecked(),
            settings=self._settings.settings(),
        )

    def accept(self) -> None:
        problem = self._find_problem()
        if problem:
            QMessageBox.warning(self, "Увага", problem)
        else:
            super().accept()

    def _find_problem(self) -> str | None:
        if not self._name.text().strip() or not self._pattern.text().strip():
            return "Вкажіть назву та шаблон."
        return self._settings.find_problem()
