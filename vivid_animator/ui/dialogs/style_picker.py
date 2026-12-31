"""Вибір стилю для налаштувань об'єкта чи шару та звірка з ним."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core.model import Style
from ...core.styles import deviations, restyled
from ..helpers import make_button
from ..setting_text import describe_deviations, describe_settings
from .settings_form import SettingsForm


class StylePicker(QWidget):
    """Вибраний стиль одразу змінює поля форми, а розбіжність із ним видно під списком."""

    def __init__(
        self, styles: Sequence[Style], style_id: str | None, form: SettingsForm, removal_hint: str
    ):
        """`removal_hint` – що станеться без стилю."""
        super().__init__()
        self._form = form
        self._style = next((style for style in styles if style.id == style_id), None)

        self._choice = QComboBox()
        # Довгий опис стилю не має розширювати вікно.
        self._choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._choice.addItem("Без стилю", None)
        for style in styles:
            self._choice.addItem(f"{style.name}  ({describe_settings(style.settings)})", style)
            if style is self._style:
                self._choice.setCurrentIndex(self._choice.count() - 1)
        self._choice.setEnabled(bool(styles))
        self._choice.setToolTip(
            f"{removal_hint}\nСтилі створюються кнопкою «🎨 Стилі» у головному вікні."
        )
        self._choice.activated.connect(self._apply)
        choice_row = QHBoxLayout()
        choice_row.addWidget(QLabel("Стиль:"))
        choice_row.addWidget(self._choice, 1)

        self._warning = QLabel()
        self._warning.setWordWrap(True)
        self._restore = make_button("🎨 Виправити", self._apply)
        warning_row = QHBoxLayout()
        warning_row.addWidget(self._warning, 1)
        warning_row.addWidget(self._restore)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(choice_row)
        layout.addLayout(warning_row)
        form.changed.connect(self._check)
        self._check()

    @property
    def style_id(self) -> str | None:
        return self._style.id if self._style else None

    def _apply(self) -> None:
        previous, self._style = self._style, self._choice.currentData()
        self._form.set_own_values(restyled(self._form.own_values(), self._style, previous))
        self._check()

    def _check(self) -> None:
        found = deviations(self._form.settings(), self._style)
        self._warning.setText(f"⚠️ Не за стилем: {describe_deviations(found)}")
        self._warning.setVisible(bool(found))
        self._restore.setVisible(bool(found))
