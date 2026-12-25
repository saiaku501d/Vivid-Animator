"""Керування теґами: створення (зокрема з частин назв), папки, порядок, назви."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.filtering import possible_tags, tag_usage
from ...services.workspace import Workspace
from ..helpers import ask_text, confirm, make_button, showing_edit_errors
from ..tag_tree import TagOrganizer


class TagsDialog(QDialog):
    """Кожна дія застосовується одразу і є окремим кроком Ctrl+Z."""

    def __init__(self, parent: QWidget, workspace: Workspace):
        super().__init__(parent)
        self.setWindowTitle("Теґи")
        self.resize(900, 640)
        self._workspace = workspace

        hint = QLabel(
            "Теґ сам позначає всі анімації, у повній назві яких є така частина, зокрема й "
            "майбутні. Решту можна позначити вручну: виберіть їх у списку і натисніть "
            "«Теґи…» в меню правої кнопки миші."
        )
        hint.setWordWrap(True)
        columns = QHBoxLayout()
        columns.addWidget(self._build_tags_group(), 1)
        columns.addWidget(self._build_parts_group(), 1)
        buttons = QDialogButtonBox()
        buttons.addButton("Закрити", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(columns)
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)  # Enter у полі пошуку не має нічого натискати
        self._refresh()

    def _build_tags_group(self) -> QGroupBox:
        self._tags = TagOrganizer()
        self._tags.itemSelectionChanged.connect(self._update_buttons)
        self._tags.tags_moved.connect(self._move_tags)
        self._tags.groups_moved.connect(self._move_groups)
        self._rename_button = make_button("✏️ Перейменувати", self._rename)
        self._delete_button = make_button("❌ Видалити", self._delete)

        buttons = QGridLayout()
        buttons.addWidget(make_button("➕ Новий теґ", self._add), 0, 0)
        buttons.addWidget(
            make_button(
                "📁 Нова папка", self._add_group, tooltip="Вибрані теґи одразу потраплять у неї"
            ),
            0,
            1,
        )
        buttons.addWidget(self._rename_button, 1, 0)
        buttons.addWidget(self._delete_button, 1, 1)
        hint = QLabel("Перетягуйте теґи й папки, щоб змінити порядок.")
        hint.setStyleSheet("color: gray; font-style: italic;")

        group = QGroupBox("Теґи")
        layout = QVBoxLayout(group)
        layout.addWidget(self._tags)
        layout.addWidget(hint)
        layout.addLayout(buttons)
        return group

    def _build_parts_group(self) -> QGroupBox:
        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍 Знайти частину назви")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._filter_parts)
        self._parts = _table("Частина назви", "Анімацій", "Профілів")
        self._parts.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self._parts.itemSelectionChanged.connect(self._update_buttons)
        self._convert_button = make_button("🏷️ Зробити теґами вибране", self._convert_parts)

        group = QGroupBox("Частини назв, які ще не є теґами")
        layout = QVBoxLayout(group)
        layout.addWidget(self._search)
        layout.addWidget(self._parts)
        layout.addWidget(self._convert_button)
        return group

    # --- Відображення ---

    def _refresh(self) -> None:
        project = self._workspace.project
        self._tags.refresh(project, tag_usage(project))
        self._parts.clear()
        for part in possible_tags(project):
            self._parts.addTopLevelItem(_row(part.text, part.animations, part.profiles))
        self._filter_parts()
        self._update_buttons()

    def _filter_parts(self) -> None:
        query = self._search.text().strip().lower()
        for row in _rows(self._parts):
            row.setHidden(query not in row.text(0).lower())

    def _update_buttons(self) -> None:
        selected = len(self._tags.selectedItems())
        self._rename_button.setEnabled(selected == 1)
        self._delete_button.setEnabled(selected > 0)
        self._convert_button.setEnabled(bool(self._selected_parts()))

    def _selected_parts(self) -> list[str]:
        return [row.text(0) for row in self._parts.selectedItems() if not row.isHidden()]

    def _selected_group(self) -> str:
        """Папка для нових теґів: вибрана, якщо вибрано лише її."""
        groups = self._tags.selected_groups()
        return groups[0] if len(self._tags.selectedItems()) == len(groups) == 1 else ""

    # --- Дії ---

    @contextmanager
    def _editing(self) -> Iterator[None]:
        with showing_edit_errors(self):
            yield
        self._refresh()

    def _add(self) -> None:
        group = self._selected_group()
        tag = ask_text(self, "Новий теґ", f"Назва теґу (папка «{group}»):" if group else "Назва:")
        if tag:
            with self._editing():
                self._workspace.add_tags([tag], group)

    def _convert_parts(self) -> None:
        with self._editing():
            self._workspace.add_tags(self._selected_parts(), self._selected_group())

    def _add_group(self) -> None:
        tags = self._tags.selected_tags()
        note = f" (у неї потраплять вибрані теґи: {len(tags)})" if tags else ""
        name = ask_text(self, "Нова папка теґів", f"Назва папки{note}:")
        if name:
            with self._editing():
                self._workspace.add_tag_group(name, tags)

    def _rename(self) -> None:
        tags, groups = self._tags.selected_tags(), self._tags.selected_groups()
        old = (tags or groups)[0]
        new = ask_text(self, "Перейменування", "Нова назва:", old)
        if not new:
            return
        with self._editing():
            if tags:
                self._workspace.rename_tag(old, new)
            else:
                self._workspace.rename_tag_group(old, new)

    def _delete(self) -> None:
        tags, groups = self._tags.selected_tags(), self._tags.selected_groups()
        parts = []
        if tags:
            parts.append(f"Видалити теґи: {', '.join(tags)}? Самі анімації лишаться.")
        if groups:
            parts.append(f"Видалити папки: {', '.join(groups)}? Теґи з них лишаться.")
        if confirm(self, "\n".join(parts)):
            with self._editing():
                self._workspace.delete_tags(tags, groups)

    def _move_tags(self, tags: list[str], group: str, index: int) -> None:
        with self._editing():
            self._workspace.move_tags(tags, group, index)

    def _move_groups(self, names: list[str], index: int) -> None:
        with self._editing():
            self._workspace.move_tag_groups(names, index)


def _table(*headers: str) -> QTreeWidget:
    table = QTreeWidget()
    table.setRootIsDecorated(False)
    table.setHeaderLabels(headers)
    table.header().setStretchLastSection(False)
    table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    return table


def _row(text: str, *counts: int) -> QTreeWidgetItem:
    row = QTreeWidgetItem([text, *map(str, counts)])
    for column in range(1, len(counts) + 1):
        row.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return row


def _rows(table: QTreeWidget) -> list[QTreeWidgetItem]:
    return [table.topLevelItem(i) for i in range(table.topLevelItemCount())]
