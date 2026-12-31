"""Налаштування об'єкта: шаблон пошуку файлів і параметри малювання."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QWidget,
)

from ...core.model import SpriteObject, Style
from ..dialog_preview import main_column
from ..helpers import dialog_buttons
from .settings_form import SettingsForm
from .style_picker import StylePicker


class SpriteObjectDialog(QDialog):
    changed = pyqtSignal()

    def __init__(
        self,
        parent: QWidget,
        obj: SpriteObject | None = None,
        styles: Sequence[Style] = (),
        *,
        background: bool = False,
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
        self._style = StylePicker(
            styles,
            self._original.style_id,
            self._settings,
            "Без стилю об'єкт отримує типові значення, крім змінених вручну.",
        )

        layout = main_column(self)
        layout.addLayout(form)
        layout.addWidget(self._style)
        layout.addWidget(self._settings)
        layout.addStretch()
        layout.addWidget(dialog_buttons(self))
        for signal in (
            self._pattern.textChanged,
            self._exclusions.textChanged,
            self._duplicates.toggled,
            self._settings.changed,
        ):
            signal.connect(lambda *_: self.changed.emit())

    def result_object(self) -> SpriteObject:
        """Об'єкт з новими налаштуваннями; шари й колір лишаються попередніми."""
        return replace(
            self._original,
            name=self._name.text().strip(),
            pattern=self._pattern.text().strip(),
            exclusions=self._exclusions.text().strip(),
            allow_duplicates=self._duplicates.isChecked(),
            settings=self._settings.settings(),
            style_id=self._style.style_id,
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
