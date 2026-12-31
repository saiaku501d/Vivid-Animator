"""Фон вибраної анімації: заливка й зображення з папки фонів."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.model import NO_BACKGROUND
from ..core.naming import BACKGROUND_TYPES
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .counter_box import CounterBox
from .helpers import make_button, showing_edit_errors
from .layers_panel import LayersPanel


class BackgroundPanel(QWidget):
    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        update = workspace.update_background

        self._enabled = QCheckBox("Показувати фон")
        self._enabled.setToolTip("Вимкнений фон не потрапляє і в експорт, але не губиться")
        self._enabled.toggled.connect(lambda on: update(enabled=on))
        self._copy = make_button(
            "📋 Копіювати фон",
            workspace.copy_background,
            tooltip="Далі виберіть анімації чи папки й у меню правої кнопки – «Вставити фон»",
        )
        header = QHBoxLayout()
        header.addWidget(self._enabled, 1)
        header.addWidget(self._copy)

        self._color = make_button("", self._choose_color, tooltip="Вибрати колір заливки")
        self._no_color = make_button("Прибрати", lambda: update(color=""))
        color_row = QHBoxLayout()
        color_row.addWidget(self._color, 1)
        color_row.addWidget(self._no_color)

        self._folder = QLabel()
        self._folder.setTextFormat(Qt.TextFormat.PlainText)
        # Довгий шлях не має розширювати вікно; цілком він є в підказці.
        self._folder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._choose_folder_button = make_button("📁 Вказати…", self._choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self._folder, 1)
        folder_row.addWidget(self._choose_folder_button)

        self._scale = CounterBox(1, 1000)
        self._scale.setSuffix(" %")
        self._scale.setSingleStep(5)
        self._scale.setToolTip("Усіх зображень фону разом; заливка завжди на весь кадр")
        self._scale.valueChanged.connect(lambda value: update(scale=value))
        self._offset_x = CounterBox(-5000, 5000)
        self._offset_x.setPrefix("X: ")
        self._offset_x.valueChanged.connect(lambda value: update(offset_x=value))
        self._offset_y = CounterBox(-5000, 5000)
        self._offset_y.setPrefix("Y: ")
        self._offset_y.valueChanged.connect(lambda value: update(offset_y=value))
        place_row = QHBoxLayout()
        for box in (self._scale, self._offset_x, self._offset_y):
            place_row.addWidget(box, 1)

        form = QFormLayout()
        form.addRow("Заливка:", color_row)
        form.addRow("Папка фонів:", folder_row)
        form.addRow("Масштаб і зсув:", place_row)

        self.layers = LayersPanel(workspace, preview, background=True)
        self._add_files = make_button(
            "🖼️ Файли…",
            self._choose_files,
            tooltip="Кожне зображення стане окремим об'єктом фону",
        )
        self.layers.buttons.insertWidget(0, self._add_files)

        layout = QVBoxLayout(self)
        top = QVBoxLayout()
        top.addLayout(header)
        top.addLayout(form)
        layout.addLayout(top)
        layout.addWidget(self.layers, 1)
        self.layers.layout().setContentsMargins(0, 0, 0, 0)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        workspace = self._workspace
        animation, version = workspace.animation, workspace.version
        background = animation.background if animation else NO_BACKGROUND
        self.setEnabled(animation is not None)

        with QSignalBlocker(self._enabled):
            self._enabled.setChecked(background.enabled)
        self._copy.setEnabled(not background.is_empty)
        self._no_color.setEnabled(bool(background.color))
        self._color.setText(background.color or "немає")
        text = "black" if QColor(background.color).lightness() > 127 else "white"
        self._color.setStyleSheet(
            f"background-color: {background.color}; color: {text};" if background.color else ""
        )
        self._scale.show_value(background.scale)
        self._offset_x.show_value(background.offset_x)
        self._offset_y.show_value(background.offset_y)

        folder = version.backgrounds_path if version else ""
        self._folder.setText(Path(folder).name or folder if folder else "не вказано")
        self._folder.setToolTip(folder)
        self._choose_folder_button.setEnabled(version is not None)
        self._choose_folder_button.setText("📁 Змінити…" if folder else "📁 Вказати…")
        self._add_files.setEnabled(bool(folder))

    def _choose_color(self) -> None:
        current = QColor(self._workspace.animation.background.color or "#FFFFFF")
        color = QColorDialog.getColor(current, self, "Колір фону")
        if color.isValid():
            self._workspace.update_background(color=color.name())

    def _choose_folder(self) -> None:
        version = self._workspace.version
        folder = QFileDialog.getExistingDirectory(
            self,
            f"Папка фонів версії «{version.name}»",
            version.backgrounds_path or version.path,
        )
        if folder:
            self._workspace.update_version(backgrounds_path=folder)

    def _choose_files(self) -> None:
        types = " ".join(f"*.{extension}" for extension in BACKGROUND_TYPES)
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Зображення фону",
            self._workspace.version.backgrounds_path,
            f"Зображення ({types})",
        )
        if files:
            with showing_edit_errors(self):
                self._workspace.add_background_files([Path(file) for file in files])
