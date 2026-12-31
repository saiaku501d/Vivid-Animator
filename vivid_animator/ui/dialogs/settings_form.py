"""Поля для `LayerSettings`: спільні для об'єкта, окремого шару та стилю."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QWidget,
)

from ...core.model import SETTING_NAMES, LayerSettings
from ...core.timeline import parse_frame_range
from ..helpers import make_button

# Фон нерухомий, тож вибирати кадри нема з чого.
_ANIMATED_ONLY = {"frame_range", "freeze_last"}


@dataclass(frozen=True)
class _Field:
    label: QLabel | None  # у прапорця підпис власний
    editor: QWidget
    value: Callable[[], Any]
    show: Callable[[Any], None]
    changed: Any  # сигнал


class SettingsForm(QWidget):
    changed = pyqtSignal()

    """Без `inherited` це налаштування об'єкта: усі значення – його.

    З `inherited` (налаштування об'єкта) – налаштування шару. Змінене поле стає
    власним значенням шару, а кнопка поруч повертає успадковане.
    """

    def __init__(
        self,
        settings: LayerSettings,
        *,
        background: bool = False,
        inherited: LayerSettings | None = None,
        overrides: Mapping[str, Any] | None = None,
    ):
        super().__init__()
        self._initial = settings
        # Об'єкту успадковувати нема від кого: без власного значення він має типове.
        self._inherited = inherited or LayerSettings()
        self._own = set(SETTING_NAMES if inherited is None else overrides or ())
        self._resets: dict[str, QWidget] = {}
        self._fields = _make_fields()
        if background:
            self._fields = {
                name: field for name, field in self._fields.items() if name not in _ANIMATED_ONLY
            }

        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        for name, field in self._fields.items():
            if name in ("offset_x", "mirrored"):
                form.addRow(_line())
            field.show(getattr(settings, name))
            field.changed.connect(lambda *_, name=name: self._make_own(name))
            row = field.editor if inherited is None else self._with_reset(name, field.editor)
            form.addRow(field.label or "", row)
            self._mark(name)

    def settings(self) -> LayerSettings:
        """Чого у формі немає, те лишається таким, як було."""
        return replace(
            self._initial, **{name: field.value() for name, field in self._fields.items()}
        )

    def own_values(self) -> dict[str, Any]:
        """Лише власні значення; в об'єкта власні всі."""
        settings = self.settings()
        return {name: getattr(settings, name) for name in SETTING_NAMES if name in self._own}

    def find_problem(self) -> str | None:
        if "frame_range" not in self._fields:
            return None
        return _find_range_problem(self.settings().frame_range)

    def set_own_values(self, values: Mapping[str, Any]) -> None:
        """Замінює всі власні значення; для яких немає поля, ті лише запам'ятовує."""
        for name in self._own - set(values):
            self.reset(name)
        self._initial = replace(self._initial, **values)
        for name, value in values.items():
            if name in self._fields:
                self._fields[name].show(value)
            self._make_own(name)

    def reset_all(self) -> None:
        for name in tuple(self._own):
            self.reset(name)

    def reset(self, name: str) -> None:
        """Повертає значення, успадковане від об'єкта, а для самого об'єкта – типове."""
        value = getattr(self._inherited, name)
        self._initial = replace(self._initial, **{name: value})
        if name in self._fields:
            self._fields[name].show(value)
        self._own.discard(name)  # саме після показу: зміна поля робить його власним
        self._mark(name)
        self.changed.emit()

    def _make_own(self, name: str) -> None:
        self._own.add(name)
        self._mark(name)
        self.changed.emit()

    def _with_reset(self, name: str, editor: QWidget) -> QWidget:
        reset = make_button("↩", lambda: self.reset(name), tooltip="Повернути значення від об'єкта")
        reset.setMaximumWidth(36)
        self._resets[name] = reset
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(editor, 1)
        layout.addWidget(reset)
        return row

    def _mark(self, name: str) -> None:
        """Власні значення шару – жирним, успадковані – звичайним."""
        if name not in self._resets:
            return
        own = name in self._own
        self._resets[name].setEnabled(own)
        field = self._fields[name]
        widget = field.label or field.editor
        font = widget.font()
        font.setBold(own)
        widget.setFont(font)


class StyleForm(QWidget):
    """Налаштування стилю: галочка ліворуч показує, чи визначає його стиль."""

    changed = pyqtSignal()

    def __init__(self, settings: Mapping[str, Any]):
        super().__init__()
        self._fields = _make_fields()
        self._included: dict[str, QCheckBox] = {}
        shown = replace(LayerSettings(), **settings)

        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        for name, field in self._fields.items():
            if name in ("offset_x", "mirrored"):
                form.addRow(_line())
            field.show(getattr(shown, name))
            box = QCheckBox(field.label.text() if field.label else _CHECK_TITLES[name])
            box.toggled.connect(field.editor.setEnabled)
            box.setChecked(name in settings)
            field.editor.setEnabled(name in settings)
            self._included[name] = box
            form.addRow(box, field.editor)
            for signal in (field.changed, box.toggled):
                signal.connect(lambda *_: self.changed.emit())

    def settings(self) -> dict[str, Any]:
        return {
            name: self._fields[name].value()
            for name in SETTING_NAMES
            if self._included[name].isChecked()
        }

    def find_problem(self) -> str | None:
        return _find_range_problem(self.settings().get("frame_range", ""))


# Прапорець має власний підпис; у стилі ж поруч стоїть ще й галочка «визначає».
_CHECK_TITLES = {"mirrored": "Відзеркалення:", "freeze_last": "Заморозка:"}


def _make_fields() -> dict[str, _Field]:
    return {
        "opacity": _spin("Прозорість:", 0, 100, suffix=" %"),
        "frame_range": _text("Діапазон кадрів:", "напр. 3-5 або 3"),
        "start_frame": _spin("З'являється на кадрі:", 0, 1000),
        "end_frame": _spin("Зникає на кадрі:", 0, 1000, zero="Не зникає (0)"),
        "offset_x": _spin("Зміщення X (вправо +, вліво -):", -5000, 5000),
        "offset_y": _spin("Зміщення Y (вниз +, вгору -):", -5000, 5000),
        "mirrored": _check("Відзеркалити по горизонталі 🪞"),
        "freeze_last": _check("Заморожувати останній кадр ❄️"),
    }


def _find_range_problem(text: str) -> str | None:
    if text:
        frame_range = parse_frame_range(text)
        if frame_range is None or frame_range[0] > frame_range[1]:
            return "Діапазон кадрів має вигляд «3-5» або «3»."
    return None


def _spin(label: str, minimum: int, maximum: int, *, suffix: str = "", zero: str = "") -> _Field:
    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    spin.setSuffix(suffix)
    spin.setSpecialValueText(zero)
    return _Field(QLabel(label), spin, spin.value, spin.setValue, spin.valueChanged)


def _text(label: str, placeholder: str) -> _Field:
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    return _Field(QLabel(label), edit, lambda: edit.text().strip(), edit.setText, edit.textChanged)


def _check(text: str) -> _Field:
    box = QCheckBox(text)
    return _Field(None, box, box.isChecked, box.setChecked, box.toggled)


def _line() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    return line
