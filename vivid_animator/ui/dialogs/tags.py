"""Керування теґами: створення (зокрема з частин назв), перейменування, видалення."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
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
from ..helpers import ask_text, confirm, make_button, name_order, showing_edit_errors


class TagsDialog(QDialog):
    """Кожна дія застосовується одразу і є окремим кроком Ctrl+Z."""

    def __init__(self, parent: QWidget, workspace: Workspace):
        super().__init__(parent)
        self.setWindowTitle("Теґи")
        self.resize(560, 680)
        self._workspace = workspace

        self._tags = _table("Теґ", "Анімацій")
        self._tags.itemSelectionChanged.connect(self._update_buttons)
        self._rename_button = make_button("✏️ Перейменувати", self._rename)
        self._delete_button = make_button("❌ Видалити", self._delete)
        tag_buttons = QHBoxLayout()
        tag_buttons.addWidget(make_button("➕ Новий", self._add))
        tag_buttons.addWidget(self._rename_button)
        tag_buttons.addWidget(self._delete_button)
        tags_group = QGroupBox("Теґи")
        tags_layout = QVBoxLayout(tags_group)
        tags_layout.addWidget(self._tags)
        tags_layout.addLayout(tag_buttons)

        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍 Знайти частину назви")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._filter_parts)
        self._parts = _table("Частина назви", "Анімацій", "Профілів")
        self._parts.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self._parts.itemSelectionChanged.connect(self._update_buttons)
        self._convert_button = make_button("🏷️ Зробити теґами вибране", self._convert_parts)
        parts_group = QGroupBox("Частини назв, які ще не є теґами")
        parts_layout = QVBoxLayout(parts_group)
        parts_layout.addWidget(self._search)
        parts_layout.addWidget(self._parts)
        parts_layout.addWidget(self._convert_button)

        hint = QLabel(
            "Теґ сам позначає всі анімації, у повній назві яких є така частина, зокрема й "
            "майбутні. Решту можна позначити вручну: виберіть їх у списку і натисніть "
            "«Теґи…» в меню правої кнопки миші."
        )
        hint.setWordWrap(True)
        buttons = QDialogButtonBox()
        buttons.addButton("Закрити", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(tags_group, 2)
        layout.addWidget(parts_group, 3)
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)  # Enter у полі пошуку не має нічого натискати
        self._refresh()

    def _refresh(self) -> None:
        project = self._workspace.project
        usage = tag_usage(project)
        self._tags.clear()
        for tag in sorted(usage, key=name_order()):
            self._tags.addTopLevelItem(_row(tag, usage[tag]))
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
        self._rename_button.setEnabled(bool(self._tags.selectedItems()))
        self._delete_button.setEnabled(bool(self._tags.selectedItems()))
        self._convert_button.setEnabled(bool(self._selected_parts()))

    def _selected_tag(self) -> str:
        return self._tags.selectedItems()[0].text(0)

    def _selected_parts(self) -> list[str]:
        return [row.text(0) for row in self._parts.selectedItems() if not row.isHidden()]

    def _add(self) -> None:
        tag = ask_text(self, "Новий теґ", "Назва теґу:")
        if tag:
            with showing_edit_errors(self):
                self._workspace.add_tags([tag])
            self._refresh()

    def _convert_parts(self) -> None:
        with showing_edit_errors(self):
            self._workspace.add_tags(self._selected_parts())
        self._refresh()

    def _rename(self) -> None:
        old = self._selected_tag()
        new = ask_text(self, "Перейменувати теґ", "Нова назва:", old)
        if new:
            with showing_edit_errors(self):
                self._workspace.rename_tag(old, new)
            self._refresh()

    def _delete(self) -> None:
        tag = self._selected_tag()
        if confirm(self, f"Видалити теґ «{tag}»? Самі анімації лишаться."):
            self._workspace.delete_tag(tag)
            self._refresh()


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
