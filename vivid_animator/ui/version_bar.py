"""Вибір версії гри (папки зі спрайтами)."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker
from PyQt6.QtWidgets import QComboBox, QGroupBox, QHBoxLayout

from ..core.model import GameVersion
from ..services.workspace import Workspace
from .dialogs.version import VersionDialog
from .helpers import confirm, make_button


class VersionBar(QGroupBox):
    def __init__(self, workspace: Workspace):
        super().__init__("Версія спрайтів (Папка гри)")
        self._workspace = workspace
        self._shown: tuple[GameVersion, ...] = ()

        self._versions = QComboBox()
        self._versions.currentIndexChanged.connect(self._on_selected)
        rescan = make_button("🔄", workspace.rescan, tooltip="Перечитати файли з диска")
        edit = make_button("✏️ Редаг.", self._edit)
        delete = make_button("❌ Видалити", self._delete)
        self._version_buttons = (rescan, edit, delete)

        layout = QHBoxLayout(self)
        layout.addWidget(self._versions, 1)
        layout.addWidget(rescan)
        layout.addWidget(make_button("➕ Додати", self._add))
        layout.addWidget(edit)
        layout.addWidget(delete)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        versions = self._workspace.project.versions
        current = self._workspace.version
        with QSignalBlocker(self._versions):
            if versions != self._shown:  # не чіпати відкритий список без потреби
                self._versions.clear()
                for version in versions:
                    self._versions.addItem(version.name, version.id)
                self._shown = versions
            self._versions.setCurrentIndex(versions.index(current) if current else -1)
        for button in self._version_buttons:
            button.setEnabled(current is not None and not self._workspace.is_scanning)

    def _on_selected(self, index: int) -> None:
        if index >= 0:
            self._workspace.select_version(self._versions.itemData(index))

    def _add(self) -> None:
        dialog = VersionDialog(self)
        if dialog.exec():
            self._workspace.add_version(dialog.name, dialog.path)

    def _edit(self) -> None:
        version = self._workspace.version
        dialog = VersionDialog(self, version.name, version.path)
        if dialog.exec():
            self._workspace.update_version(dialog.name, dialog.path)

    def _delete(self) -> None:
        project, version = self._workspace.project, self._workspace.version
        question = f"Видалити версію '{version.name}' зі списку? Файли на диску залишаться."
        used = sum(a.version_id == version.id for a in project.animations.values())
        others = [v for v in project.versions if v != version]
        if used and others:
            question += (
                f"\n\nАнімації, що її використовують ({used}), перейдуть на '{others[0].name}'."
            )
        elif used:
            question += f"\n\nАнімації, що її використовують ({used}), залишаться без версії."
        if confirm(self, question):
            self._workspace.delete_version()
