"""Ліва панель: профілі, список анімацій, глобальні дії."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker
from PyQt6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..services.export import ExportService
from ..services.workspace import Workspace
from .dialogs.dictionary import DictionaryDialog
from .dialogs.sorting import SortingDialog
from .helpers import ask_text, confirm, make_button, showing_edit_errors


class AnimationsPanel(QWidget):
    def __init__(self, workspace: Workspace, exporter: ExportService):
        super().__init__()
        self._workspace = workspace
        self._exporter = exporter

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_animations_group(), 1)
        layout.addWidget(self._build_global_group())

        workspace.changed.connect(self.refresh)
        exporter.running_changed.connect(self._export_all.setDisabled)

    def _build_animations_group(self) -> QGroupBox:
        self._profiles = QComboBox()
        self._profiles.currentTextChanged.connect(self._workspace.select_profile)

        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Профіль:"))
        profile_row.addWidget(self._profiles, 1)
        profile_row.addWidget(make_button("➕", self._add_profile, tooltip="Новий профіль"))
        profile_row.addWidget(
            make_button("✏️", self._rename_profile, tooltip="Перейменувати профіль")
        )
        profile_row.addWidget(make_button("❌", self._delete_profile, tooltip="Видалити профіль"))

        self._list = QListWidget()
        self._list.currentItemChanged.connect(self._on_current_changed)
        self._list.itemDoubleClicked.connect(lambda item: self._rename())

        duplicate = make_button("🔂 Дублювати", self._duplicate)
        rename = make_button("✏️ Перейменувати", self._rename)
        move = make_button("🚚 Перенести", self._move, tooltip="Перемістити в інший профіль")
        delete = make_button("❌ Видалити", self._delete)
        self._animation_buttons = (duplicate, rename, move, delete)

        top_row = QHBoxLayout()
        top_row.addWidget(make_button("➕ Нова", self._add))
        top_row.addWidget(duplicate)
        bottom_row = QHBoxLayout()
        for button in (rename, move, delete):
            bottom_row.addWidget(button)

        group = QGroupBox("Анімації")
        layout = QVBoxLayout(group)
        layout.addLayout(profile_row)
        layout.addWidget(self._list)
        layout.addLayout(top_row)
        layout.addLayout(bottom_row)
        return group

    def _build_global_group(self) -> QGroupBox:
        self._export_all = make_button(
            "Зібрати всі (поточний профіль)", self._start_export_all, color="#D81B60", padding=10
        )
        group = QGroupBox("Глобальні дії")
        layout = QVBoxLayout(group)
        layout.addWidget(make_button("📖 Словник підписів", self._edit_dictionary, color="#2196F3"))
        layout.addWidget(
            make_button("↕️ Правила сортування шарів", self._edit_sorting, color="#9C27B0")
        )
        layout.addWidget(QLabel("<hr>"))
        layout.addWidget(self._export_all)
        return group

    # --- Відображення ---

    def refresh(self) -> None:
        workspace = self._workspace
        profiles = list(workspace.project.profiles)
        with QSignalBlocker(self._profiles):
            if [self._profiles.itemText(i) for i in range(self._profiles.count())] != profiles:
                self._profiles.clear()
                self._profiles.addItems(profiles)
            self._profiles.setCurrentText(workspace.session.profile)

        names = workspace.project.animation_names(workspace.session.profile)
        with QSignalBlocker(self._list):
            if [self._list.item(i).text() for i in range(self._list.count())] != names:
                self._list.clear()
                self._list.addItems(names)
            selected = workspace.animation_name
            self._list.setCurrentRow(names.index(selected) if selected in names else -1)

        for button in self._animation_buttons:
            button.setEnabled(workspace.animation is not None)

    def _on_current_changed(self, current: QListWidgetItem | None) -> None:
        self._workspace.select_animation(current.text() if current else None)

    # --- Анімації ---

    def _add(self) -> None:
        name = ask_text(self, "Нова анімація", "Введіть назву:")
        if name:
            with showing_edit_errors(self):
                self._workspace.add_animation(name)

    def _duplicate(self) -> None:
        suggestion = f"{self._workspace.animation_name} (копія)"
        name = ask_text(self, "Дублювання", "Назва нової анімації:", suggestion)
        if name:
            with showing_edit_errors(self):
                self._workspace.duplicate_animation(name)

    def _rename(self) -> None:
        name = ask_text(self, "Перейменування", "Нова назва:", self._workspace.animation_name or "")
        if name:
            with showing_edit_errors(self):
                self._workspace.rename_animation(name)

    def _delete(self) -> None:
        if confirm(self, f"Точно видалити '{self._workspace.animation_name}'?"):
            self._workspace.delete_animation()

    def _move(self) -> None:
        workspace = self._workspace
        others = [p for p in workspace.project.profiles if p != workspace.session.profile]
        if not others:
            QMessageBox.information(
                self,
                "Інформація",
                "Немає інших профілів для переміщення.\nСтворіть новий профіль спочатку.",
            )
            return
        profile, accepted = QInputDialog.getItem(
            self,
            "Переміщення анімації",
            f"Оберіть профіль, куди перенести '{workspace.animation_name}':",
            others,
            0,
            False,
        )
        if accepted:
            workspace.move_animation(profile)

    # --- Профілі ---

    def _add_profile(self) -> None:
        name = ask_text(self, "Новий профіль", "Введіть назву профілю:")
        if name:
            with showing_edit_errors(self):
                self._workspace.add_profile(name)

    def _rename_profile(self) -> None:
        current = self._workspace.session.profile
        name = ask_text(self, "Перейменувати профіль", "Нова назва:", current)
        if name:
            with showing_edit_errors(self):
                self._workspace.rename_profile(name)

    def _delete_profile(self) -> None:
        name = self._workspace.session.profile
        with showing_edit_errors(self):
            if confirm(self, f"Видалити профіль '{name}' та ВСІ його анімації?"):
                self._workspace.delete_profile()

    # --- Глобальні дії ---

    def _edit_dictionary(self) -> None:
        dialog = DictionaryDialog(self, self._workspace.project.naming_rules)
        if dialog.exec():
            self._workspace.set_naming_rules(dialog.rules())

    def _edit_sorting(self) -> None:
        dialog = SortingDialog(self, self._workspace.project.sorting_rules)
        if dialog.exec():
            self._workspace.set_sorting_rules(dialog.rules())

    def _start_export_all(self) -> None:
        project = self._workspace.project
        names = project.animation_names(self._workspace.session.profile)
        animations = {name: project.animations[name] for name in names}
        self._exporter.start(project, animations, allow_still=False)
