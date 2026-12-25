"""Експорт поточної анімації та перебіг будь-якого експорту."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from ..services.export import ExportService
from ..services.workspace import Workspace
from .helpers import make_button


class ExportBar(QWidget):
    def __init__(self, workspace: Workspace, exporter: ExportService):
        super().__init__()
        self._workspace = workspace
        self._exporter = exporter

        self._export = make_button("🚀 Зібрати ПОТОЧНУ", self._start, color="#4CAF50", padding=10)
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
        layout.addWidget(self._export)
        layout.addWidget(self._running)

        workspace.changed.connect(self.refresh)
        exporter.running_changed.connect(self.refresh)
        exporter.progress.connect(self._on_progress)

    def refresh(self) -> None:
        self._running.setVisible(self._exporter.is_running)
        self._export.setEnabled(
            self._workspace.animation is not None and not self._exporter.is_running
        )

    def _on_progress(self, done: int, total: int) -> None:
        self._progress.setMaximum(total)
        self._progress.setValue(done)

    def _start(self) -> None:
        workspace = self._workspace
        self._exporter.start(
            workspace.project,
            {workspace.animation_name: workspace.animation},
            allow_still=True,
        )
