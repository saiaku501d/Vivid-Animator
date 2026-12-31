"""Власні налаштування одного шару, що мають перевагу над налаштуваннями об'єкта."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ...core.model import Layer, SpriteObject, Style
from ...core.styles import deviations, with_style
from ..helpers import dialog_buttons, make_button
from ..setting_text import describe_deviations, describe_settings
from .settings_form import SettingsForm


class LayerDialog(QDialog):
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
        self._owner = owner
        self._style = next((style for style in styles if style.id == layer.style_id), None)
        self._form = SettingsForm(
            layer.effective_settings(owner.settings),
            background=background,
            inherited=owner.settings,
            overrides=layer.overrides,
        )
        self._form.changed.connect(self._check_style)

        hint = QLabel(
            f"Шар успадковує налаштування об'єкта «{owner.name}». Змінене тут значення стає "
            "власним (жирний підпис) і не залежить від об'єкта. ↩ повертає успадковане."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")

        self._styles = QComboBox()
        # Довгий опис стилю не має розширювати вікно.
        self._styles.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._styles.addItem("Без стилю", None)
        for style in styles:
            self._styles.addItem(f"{style.name}  ({describe_settings(style.settings)})", style)
            if style.id == layer.style_id:
                self._styles.setCurrentIndex(self._styles.count() - 1)
        self._styles.setEnabled(bool(styles))
        self._styles.setToolTip(
            "Без стилю шар повертається до значень об'єкта, крім змінених вручну.\n"
            "Стилі створюються кнопкою «🎨 Стилі шарів» у головному вікні."
        )
        self._styles.activated.connect(self._apply_style)
        style_row = QHBoxLayout()
        style_row.addWidget(QLabel("Стиль:"))
        style_row.addWidget(self._styles, 1)

        self._warning = QLabel()
        self._warning.setWordWrap(True)
        self._restore = make_button("🎨 Виправити", self._apply_style)
        warning_row = QHBoxLayout()
        warning_row.addWidget(self._warning, 1)
        warning_row.addWidget(self._restore)

        bottom = QHBoxLayout()
        bottom.addWidget(make_button("↩️ Успадкувати все", self._form.reset_all))
        bottom.addStretch()
        bottom.addWidget(dialog_buttons(self))

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(style_row)
        layout.addLayout(warning_row)
        layout.addWidget(self._form)
        layout.addLayout(bottom)
        self._check_style()

    def result_layer(self) -> Layer:
        return replace(
            self._layer,
            overrides=self._form.overrides(),
            style_id=self._style.id if self._style else None,
        )

    def accept(self) -> None:
        problem = self._form.find_problem()
        if problem:
            QMessageBox.warning(self, "Увага", problem)
        else:
            super().accept()

    def _apply_style(self) -> None:
        previous, self._style = self._style, self._styles.currentData()
        layer = with_style(self.result_layer(), self._style, previous)
        self._form.set_overrides(layer.overrides)
        self._check_style()

    def _check_style(self) -> None:
        found = deviations(self.result_layer(), self._owner, self._style)
        self._warning.setText(f"⚠️ Не за стилем: {describe_deviations(found)}")
        self._warning.setVisible(bool(found))
        self._restore.setVisible(bool(found))
