"""Параметри вибраної анімації: тривалість, кадри, формат."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QSignalBlocker, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QSpinBox

from ..core.model import MAX_FRAMES
from ..core.timeline import detected_frame_count
from ..services.workspace import Workspace
from .dialogs.assign_tags import edit_tags
from .helpers import make_button


class CounterBox(QSpinBox):
    """Лічильник, що не заважає Ctrl+Z скасовувати дії в проєкті."""

    def __init__(self, minimum: int, maximum: int):
        super().__init__()
        self.setRange(minimum, maximum)
        # Під час набору "120" не застосовувати проміжні "1" та "12".
        self.setKeyboardTracking(False)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and not self._is_typing():
            keys = QKeySequence.StandardKey
            if event.matches(keys.Undo) or event.matches(keys.Redo):
                # Інакше поле забере сполучення собі, хоч скасовувати в ньому нічого.
                event.ignore()
                return False
        return super().event(event)

    def _is_typing(self) -> bool:
        """Чи є в полі набраний, але ще не застосований текст."""
        return self.cleanText() != self.textFromValue(self.value())


class AnimationSettingsPanel(QGroupBox):
    def __init__(self, workspace: Workspace):
        super().__init__("Параметри анімації")
        self._workspace = workspace
        update = workspace.update_animation

        self._duration = CounterBox(10, 5000)
        self._duration.setSuffix(" мс")
        self._duration.valueChanged.connect(lambda value: update(duration_ms=value))

        self._frames = CounterBox(1, MAX_FRAMES)
        self._frames.valueChanged.connect(lambda value: update(frames_count=value))
        self._detected = QLabel()
        self._detected.setStyleSheet("color: gray; font-style: italic;")

        self._single = QCheckBox("Режим одного кадру")
        self._single.toggled.connect(lambda on: update(single_frame=on))
        self._target = CounterBox(0, 0)
        self._target.setPrefix("Кадр: ")
        self._target.valueChanged.connect(lambda value: update(target_frame=value))

        self._gif = QCheckBox("Експортувати у .GIF (замість .webp)")
        self._gif.toggled.connect(lambda on: update(export_format="gif" if on else "webp"))

        self._tags = QLabel()
        self._tags.setTextFormat(Qt.TextFormat.PlainText)
        self._tags.setWordWrap(True)
        tags_row = QHBoxLayout()
        tags_row.addWidget(self._tags, 1)
        tags_row.addWidget(make_button("🏷️ Змінити", self._edit_tags))

        frames_row = QHBoxLayout()
        frames_row.addWidget(self._frames)
        frames_row.addWidget(self._detected)
        frames_row.addStretch()

        form = QFormLayout(self)
        form.addRow("Тривалість кадру:", self._duration)
        form.addRow("Кількість кадрів:", frames_row)
        form.addRow(self._single, self._target)
        form.addRow("", self._gif)
        form.addRow("Теґи:", tags_row)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        animation = self._workspace.animation
        self.setEnabled(animation is not None)
        if animation is None:
            self._detected.clear()
            self._tags.clear()
            return

        with QSignalBlocker(self._target):
            self._target.setMaximum(max(0, animation.frames_count - 1))
        _show_value(self._duration, animation.duration_ms)
        _show_value(self._frames, animation.frames_count)
        _show_value(self._target, animation.target_frame)
        self._target.setEnabled(animation.single_frame)
        for box, checked in (
            (self._single, animation.single_frame),
            (self._gif, animation.export_format == "gif"),
        ):
            with QSignalBlocker(box):
                box.setChecked(checked)

        tags = self._workspace.project.tags_of(animation)
        self._tags.setText(", ".join(tags) or "немає")

        catalog = self._workspace.catalog
        found = detected_frame_count(animation, catalog) if catalog else "…"
        self._detected.setText(f"(Знайдено кадрів: {found})")

    def _edit_tags(self) -> None:
        edit_tags(self, self._workspace, [self._workspace.animation_id])


def _show_value(spin: QSpinBox, value: int) -> None:
    if spin.value() != value:  # не чіпати поле, у якому саме набирають текст
        with QSignalBlocker(spin):
            spin.setValue(value)
