"""Налаштування об'єкта: шаблон пошуку файлів і параметри малювання."""

from __future__ import annotations

from dataclasses import replace

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.model import LayerSettings, SpriteObject
from ...core.timeline import parse_frame_range
from ..helpers import dialog_buttons


class SpriteObjectDialog(QDialog):
    def __init__(
        self, parent: QWidget, obj: SpriteObject | None = None, *, background: bool = False
    ):
        """`background` – об'єкт фону: його зображення нерухомі, тож кадрів не вибирають."""
        super().__init__(parent)
        self.setWindowTitle("Налаштування об'єкта")
        self.setMinimumWidth(380)
        self._original = obj or SpriteObject(name="", pattern="")
        settings = self._original.settings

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

        self._opacity = _spin(settings.opacity, 0, 100)
        self._opacity.setSuffix(" %")
        self._range = QLineEdit(settings.frame_range)
        self._range.setPlaceholderText("напр. 3-5 або 3")
        self._start = _spin(settings.start_frame, 0, 1000)
        self._end = _spin(settings.end_frame, 0, 1000)
        self._end.setSpecialValueText("Не зникає (0)")
        self._offset_x = _spin(settings.offset_x, -5000, 5000)
        self._offset_y = _spin(settings.offset_y, -5000, 5000)

        self._mirrored = _check("Відзеркалити по горизонталі 🪞", settings.mirrored)
        self._freeze = _check("Заморожувати останній кадр ❄️", settings.freeze_last)
        self._duplicates = _check("Дозволити дублювання файлів 🔄", self._original.allow_duplicates)

        form = QFormLayout()
        form.addRow("Назва:", self._name)
        form.addRow("Шаблон назви:", self._pattern)
        form.addRow("Виключення:", self._exclusions)
        form.addRow(QLabel("<hr>"))
        form.addRow("Прозорість:", self._opacity)
        if not background:
            form.addRow("Діапазон кадрів:", self._range)
        form.addRow("З'являється на кадрі:", self._start)
        form.addRow("Зникає на кадрі:", self._end)
        form.addRow(QLabel("<hr>"))
        form.addRow("Зміщення X (вправо +, вліво -):", self._offset_x)
        form.addRow("Зміщення Y (вниз +, вгору -):", self._offset_y)
        form.addRow(QLabel("<hr>"))
        form.addRow("", self._mirrored)
        if not background:
            form.addRow("", self._freeze)
        form.addRow("", self._duplicates)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(dialog_buttons(self))

    def result_object(self) -> SpriteObject:
        """Об'єкт з новими налаштуваннями; шари й колір лишаються попередніми."""
        return replace(
            self._original,
            name=self._name.text().strip(),
            pattern=self._pattern.text().strip(),
            exclusions=self._exclusions.text().strip(),
            allow_duplicates=self._duplicates.isChecked(),
            settings=LayerSettings(
                mirrored=self._mirrored.isChecked(),
                freeze_last=self._freeze.isChecked(),
                start_frame=self._start.value(),
                end_frame=self._end.value(),
                frame_range=self._range.text().strip(),
                offset_x=self._offset_x.value(),
                offset_y=self._offset_y.value(),
                opacity=self._opacity.value(),
            ),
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
        text = self._range.text().strip()
        if text:
            frame_range = parse_frame_range(text)
            if frame_range is None or frame_range[0] > frame_range[1]:
                return "Діапазон кадрів має вигляд «3-5» або «3»."
        return None


def _spin(value: int, minimum: int, maximum: int) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setValue(value)
    return spin


def _check(text: str, checked: bool) -> QCheckBox:
    box = QCheckBox(text)
    box.setChecked(checked)
    return box
