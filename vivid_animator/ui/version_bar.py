"""Вибір версії гри (папки зі спрайтами)."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker
from PyQt6.QtWidgets import QComboBox, QGroupBox, QHBoxLayout

from ..core.model import GameVersion
from ..services.workspace import Workspace
from .dialogs.version import VersionDialog
from .dialogs.version_rules import VersionRulesDialog
from .helpers import confirm, make_button


class VersionBar(QGroupBox):
    def __init__(self, workspace: Workspace):
        super().__init__("Версія спрайтів (Папка гри)")
        self._workspace = workspace
        self._shown: tuple[GameVersion, ...] = ()

        self._versions = QComboBox()
        self._versions.currentIndexChanged.connect(self._on_selected)
        rescan = make_button("🔄", workspace.rescan, tooltip="Перечитати файли з диска")
        add = make_button("➕", self._add, tooltip="Нова версія")
        edit = make_button("✏️", self._edit, tooltip="Назва й папки версії")
        delete = make_button("❌", self._delete, tooltip="Видалити версію")
        for button in (rescan, add, edit, delete):
            button.setMaximumWidth(36)  # місце потрібне назві версії
        rules = make_button(
            "⚙️ Назви файлів",
            self._edit_rules,
            tooltip="Як читати файли гри: розділювачі, номер кадру, типи файлів, вирівнювання",
        )
        self._version_buttons = (rescan, edit, delete, rules)

        layout = QHBoxLayout(self)
        layout.addWidget(self._versions, 1)
        for button in (rescan, add, edit, delete, rules):
            layout.addWidget(button)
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
            self._workspace.add_version(dialog.name, dialog.path, dialog.backgrounds_path)

    def _edit(self) -> None:
        version = self._workspace.version
        dialog = VersionDialog(self, version.name, version.path, version.backgrounds_path)
        if dialog.exec():
            self._workspace.update_version(
                name=dialog.name, path=dialog.path, backgrounds_path=dialog.backgrounds_path
            )

    def _edit_rules(self) -> None:
        workspace = self._workspace
        dialog = VersionRulesDialog(self, workspace.project, workspace.version, workspace.catalog)
        if dialog.exec():
            workspace.set_version_rules(dialog.version_ids(), dialog.naming(), dialog.alignment())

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
