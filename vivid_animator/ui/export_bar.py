"""Експорт поточної анімації та перебіг будь-якого експорту."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, QSize, QStandardPaths
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ..core.exporting import export_file_name, largest_scale, safe_file_names
from ..core.formats import EXPORTERS, exporter_for
from ..core.model import FULL_SIZE, Trimming
from ..services.export import ExportService
from ..services.workspace import Workspace
from .counter_box import CounterBox
from .dialogs.save_animation import ask_save_path
from .helpers import make_button

_SQUARE_RATIOS = {
    1.0: "не робити квадратним",
    1.25: "квадрат, якщо різниця до 1,25×",
    1.5: "квадрат, якщо різниця до 1,5×",
    2.0: "квадрат, якщо різниця до 2×",
    3.0: "квадрат, якщо різниця до 3×",
}


class ExportBar(QWidget):
    def __init__(self, workspace: Workspace, exporter: ExportService):
        super().__init__()
        self._workspace = workspace
        self._exporter = exporter
        # Як востаннє зберігали в обране місце; звичайного експорту це не стосується.
        self._last_folder = Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        )
        self._last_extension: str | None = None
        self._matte = "#FFFFFF"
        self._frame_size: QSize | None = None
        self._frames_count = 0

        self._trim = QCheckBox("✂️ Мінімальний розмір")
        self._trim.setToolTip(
            "Обрізати порожні краї. Діє на будь-який експорт і на перегляд.\n"
            "У звичайній папці такі файли мають у назві «_min» і не замінюють повнорозмірних."
        )
        self._square = QComboBox()
        self._square.setToolTip(
            "Доповнювати до квадрата, якщо довша сторона більша за коротшу\n"
            "щонайбільше в стільки разів. Решту картинок буде лише обрізано."
        )
        for ratio, text in _SQUARE_RATIOS.items():
            self._square.addItem(text, ratio)
        self._trim.toggled.connect(self._on_trimming_changed)
        self._square.currentIndexChanged.connect(self._on_trimming_changed)
        size = QHBoxLayout()
        size.addWidget(self._trim)
        size.addWidget(self._square, 1)

        self._scale = CounterBox(1, 100)
        self._scale.setPrefix("×")
        self._scale.setToolTip(
            "Кожен піксель стає квадратом, напр. 4×4.\n"
            "Програми перегляду розмивають дрібну піксельну графіку, коли її збільшують.\n"
            "Збільшена під час збереження лишається чіткою. Діє на будь-який експорт, крім\n"
            "наліпки: її розмір задає Telegram. У звичайній папці такі файли мають у назві «_x4»."
        )
        self._scale.valueChanged.connect(workspace.set_export_scale)
        self._size_hint = QLabel()
        self._size_hint.setToolTip("Ширина й висота майбутнього файлу в пікселях")
        scale = QHBoxLayout()
        scale.addWidget(QLabel("🔎 Збільшення:"))
        scale.addWidget(self._scale)
        scale.addWidget(self._size_hint, 1)

        self._export = make_button("🚀 Зібрати ПОТОЧНУ", self._start, color="#4CAF50", padding=10)
        self._export_to = make_button(
            "💾 Зберегти як…",
            self._start_elsewhere,
            tooltip="Один раз зберегти поточну анімацію в обране місце",
            color="#4CAF50",
            padding=10,
        )
        buttons = QHBoxLayout()
        buttons.addWidget(self._export, 1)
        buttons.addWidget(self._export_to)

        self._progress = QProgressBar()
        self._progress.setFormat("%v / %m")
        self._running = QWidget()
        row = QHBoxLayout(self._running)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._progress, 1)
        row.addWidget(make_button("Скасувати", exporter.cancel))
        self._running.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(size)
        layout.addLayout(scale)
        layout.addLayout(buttons)
        layout.addWidget(self._running)

        workspace.changed.connect(self.refresh)
        exporter.running_changed.connect(self.refresh)
        exporter.progress.connect(self._on_progress)

    def refresh(self) -> None:
        self._running.setVisible(self._exporter.is_running)
        ready = self._workspace.animation is not None and not self._exporter.is_running
        self._export.setEnabled(ready)
        self._export_to.setEnabled(ready)

        trimming = self._workspace.session.trimming
        with QSignalBlocker(self._trim), QSignalBlocker(self._square):
            self._trim.setChecked(trimming.enabled)
            self._square.setCurrentIndex(self._square.findData(trimming.square_ratio))
        self._square.setEnabled(trimming.enabled)

        self._scale.show_value(self._workspace.session.export_scale)
        self._show_size()

    def set_frames(self, size: QSize | None, count: int) -> None:
        """`size` – розмір кадрів без збільшення; None, поки їх немає."""
        self._frame_size = size
        self._frames_count = count
        self._show_size()

    def _show_size(self) -> None:
        animation, frame = self._workspace.animation, self._frame_size
        if animation is None or frame is None:
            self._size_hint.clear()
            return
        size = f"{frame.width()}×{frame.height()}"
        scale = self._workspace.session.export_scale
        if scale == 1:
            self._size_hint.setText(size)
            return
        enlarged = f"<b>{frame.width() * scale}×{frame.height() * scale}</b>"
        exporter = EXPORTERS.get(animation.export_format)
        if exporter is not None and exporter.max_side is not None:
            frame_size = (frame.width(), frame.height())
            largest = largest_scale(frame_size, self._frames_count, exporter.max_side)
            if scale > largest:
                # Без розміру кадру: довгий рядок розсунув би колонку.
                warning = f'<span style="color: #D32F2F;">завелике, можна до ×{largest}</span>'
                self._size_hint.setText(f"{enlarged} {warning}")
                return
        self._size_hint.setText(f"{size} → {enlarged}")

    def _on_trimming_changed(self) -> None:
        trimming = Trimming(self._trim.isChecked(), self._square.currentData())
        self._workspace.set_trimming(trimming)

    def _on_progress(self, done: int, total: int) -> None:
        self._progress.setMaximum(total)
        self._progress.setValue(done)

    def _start(self, target: Path | None = None) -> None:
        workspace = self._workspace
        self._exporter.start(
            workspace.project,
            [workspace.animation_id],
            allow_still=True,
            trimming=workspace.session.trimming,
            scale=workspace.session.export_scale,
            target=target,
            matte=self._matte,
        )

    def _start_elsewhere(self) -> None:
        animation = self._workspace.animation
        name = self._workspace.project.full_name(animation)
        # Без «_min» і «_x4»: в обраному місці плутати анімацію нема з чим.
        file_name = export_file_name(
            safe_file_names([name])[name],
            animation,
            still=animation.single_frame,
            trimming=FULL_SIZE,
        )
        types = {
            exporter.extension: exporter.title
            for exporter in EXPORTERS.values()
            if exporter.has_stills or not animation.single_frame
        }
        suggested = self._last_folder / file_name
        if self._last_extension in types:
            suggested = suggested.with_suffix(f".{self._last_extension}")
        target = ask_save_path(self, suggested, types)
        if target is None:
            return
        if not exporter_for(target).transparent and not animation.background.is_opaque:
            color = QColorDialog.getColor(
                QColor(self._matte), self, "Колір тла: у цьому форматі немає прозорості"
            )
            if not color.isValid():
                return
            self._matte = color.name()
        self._last_folder = target.parent
        self._last_extension = target.suffix[1:].lower()
        self._start(target)
