"""Експорт багатьох анімацій: усього профілю або вибраних у дереві."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.model import Location
from ..services.export import ExportService
from ..services.workspace import Workspace
from .dialogs.save_animations import SaveAnimationsDialog, SaveChoice
from .helpers import make_button


class MassExport(QWidget):
    """Кнопки для поточного профілю. `export` і `save_as` – для довільного переліку."""

    def __init__(self, workspace: Workspace, exporter: ExportService):
        super().__init__()
        self._workspace = workspace
        self._exporter = exporter
        self._last_choice = SaveChoice()  # звичайного експорту це не стосується

        self._export_all = make_button(
            "🚀 Зібрати всі",
            lambda: self.export(self._everything()),
            tooltip="Зібрати всі анімації поточного профілю у звичайну папку",
            color="#D81B60",
            padding=10,
        )
        self._save_all = make_button(
            "💾 Зберегти всі як…",
            lambda: self.save_as(self._everything()),
            tooltip="Один раз зберегти всі анімації поточного профілю в обрану папку",
            color="#D81B60",
            padding=10,
        )
        buttons = QHBoxLayout()
        buttons.addWidget(self._export_all, 1)
        buttons.addWidget(self._save_all)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Усі анімації поточного профілю:"))
        layout.addLayout(buttons)

        workspace.changed.connect(self.refresh)
        exporter.running_changed.connect(self.refresh)

    def refresh(self) -> None:
        ready = not self._exporter.is_running and bool(self._everything())
        self._export_all.setEnabled(ready)
        self._save_all.setEnabled(ready)

    def export(self, animation_ids: Sequence[str]) -> None:
        self._start(animation_ids)

    def save_as(self, animation_ids: Sequence[str]) -> None:
        session = self._workspace.session
        dialog = SaveAnimationsDialog(
            self,
            self._workspace.project,
            animation_ids,
            self._last_choice,
            trimming=session.trimming,
            scale=session.export_scale,
        )
        if dialog.exec():
            self._last_choice = dialog.choice
            self._start(animation_ids, dialog.files, dialog.choice.matte)

    def _everything(self) -> list[str]:
        workspace = self._workspace
        return workspace.project.animations_in(Location(workspace.session.profile))

    def _start(
        self,
        animation_ids: Sequence[str],
        files: Mapping[str, Path] | None = None,
        matte: str = "#FFFFFF",
    ) -> None:
        session = self._workspace.session
        self._exporter.start(
            self._workspace.project,
            animation_ids,
            allow_still=False,
            trimming=session.trimming,
            scale=session.export_scale,
            files=files,
            matte=matte,
        )
