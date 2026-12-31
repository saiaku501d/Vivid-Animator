"""Власні налаштування одного шару, що мають перевагу над налаштуваннями об'єкта."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QWidget,
)

from ...core.model import Layer, SpriteObject, Style
from ..dialog_preview import main_column
from ..helpers import dialog_buttons, make_button
from .settings_form import SettingsForm
from .style_picker import StylePicker


class LayerDialog(QDialog):
    changed = pyqtSignal()

    def __init__(
        self,
        parent: QWidget,
        layer: Layer,
        owner: SpriteObject,
        styles: Sequence[Style] = (),
        *,
        background: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Налаштування шару «{layer.name}»")
        self.setMinimumWidth(420)
        self._layer = layer
        self._form = SettingsForm(
            layer.effective_settings(owner.settings),
            background=background,
            inherited=owner.settings,
            overrides=layer.overrides,
        )

        hint = QLabel(
            f"Шар успадковує налаштування об'єкта «{owner.name}». Змінене тут значення стає "
            "власним (жирний підпис) і не залежить від об'єкта. ↩ повертає успадковане."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")

        self._style = StylePicker(
            styles,
            layer.style_id,
            self._form,
            "Без стилю шар повертається до значень об'єкта, крім змінених вручну.",
        )

        bottom = QHBoxLayout()
        bottom.addWidget(make_button("↩️ Успадкувати все", self._form.reset_all))
        bottom.addStretch()
        bottom.addWidget(dialog_buttons(self))

        layout = main_column(self)
        layout.addWidget(hint)
        layout.addWidget(self._style)
        layout.addWidget(self._form)
        layout.addStretch()
        layout.addLayout(bottom)
        self._form.changed.connect(self.changed)

    def result_layer(self) -> Layer:
        return replace(
            self._layer, overrides=self._form.own_values(), style_id=self._style.style_id
        )

    def accept(self) -> None:
        problem = self._form.find_problem()
        if problem:
            QMessageBox.warning(self, "Увага", problem)
        else:
            super().accept()
