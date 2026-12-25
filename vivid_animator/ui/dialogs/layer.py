"""Власні налаштування одного шару, що мають перевагу над налаштуваннями об'єкта."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

from ...core.model import Layer, SpriteObject
from ..helpers import dialog_buttons, make_button
from .settings_form import SettingsForm


class LayerDialog(QDialog):
    def __init__(
        self, parent: QWidget, layer: Layer, owner: SpriteObject, *, background: bool = False
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Налаштування шару «{layer.name}»")
        self.setMinimumWidth(420)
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

        bottom = QHBoxLayout()
        bottom.addWidget(make_button("↩️ Успадкувати все", self._form.reset_all))
        bottom.addStretch()
        bottom.addWidget(dialog_buttons(self))

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._form)
        layout.addLayout(bottom)

    def overrides(self) -> dict[str, Any]:
        return self._form.overrides()

    def accept(self) -> None:
        problem = self._form.find_problem()
        if problem:
            QMessageBox.warning(self, "Увага", problem)
        else:
            super().accept()
