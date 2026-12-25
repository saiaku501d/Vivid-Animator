"""Призначення теґів вибраним анімаціям."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.model import Project
from ...services.workspace import Workspace
from ..helpers import dialog_buttons, make_button, name_order

_NONE, _SOME, _ALL = (
    Qt.CheckState.Unchecked,
    Qt.CheckState.PartiallyChecked,
    Qt.CheckState.Checked,
)


def edit_tags(parent: QWidget, workspace: Workspace, animation_ids: Sequence[str]) -> None:
    dialog = AssignTagsDialog(parent, workspace.project, animation_ids)
    if dialog.exec():
        workspace.change_tags(animation_ids, *dialog.changes())


class AssignTagsDialog(QDialog):
    def __init__(self, parent: QWidget, project: Project, animation_ids: Sequence[str]):
        super().__init__(parent)
        self.setWindowTitle("Теґи анімацій")
        self.resize(420, 480)
        self._list = QListWidget()
        self._before: dict[str, Qt.CheckState] = {}
        self._rows: dict[str, QListWidgetItem] = {}

        animations = [project.animations[id] for id in animation_ids]
        for tag in sorted(project.tags, key=name_order()):
            having = [anim for anim in animations if tag in project.tags_of(anim)]
            by_name = all(tag not in anim.tags for anim in having)
            self._before[tag] = _ALL if len(having) == len(animations) else _SOME
            if not having:
                self._before[tag] = _NONE
            self._add_row(tag, self._before[tag])
            if by_name and self._before[tag] == _ALL:
                self._rows[tag].setText(f"{tag}  (з назви)")
                self._rows[tag].setFlags(Qt.ItemFlag.NoItemFlags)

        self._new = QLineEdit()
        self._new.setPlaceholderText("Новий теґ")
        new_row = QHBoxLayout()
        new_row.addWidget(self._new)
        new_row.addWidget(make_button("➕ Додати", self._add_typed))

        if len(animations) == 1:
            title = project.full_name(animations[0])
        else:
            title = f"Вибрано анімацій: {len(animations)}"
        hint = QLabel(f"{title}\n\nТеґи «з назви» зникають, лише якщо змінити назву чи папку.")
        hint.setTextFormat(Qt.TextFormat.PlainText)
        hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._list)
        layout.addLayout(new_row)
        layout.addWidget(dialog_buttons(self))

    def changes(self) -> tuple[list[str], list[str]]:
        """Теґи, які слід додати всім вибраним анімаціям, і ті, які слід зняти."""
        changed = {
            tag: row.checkState()
            for tag, row in self._rows.items()
            if row.checkState() != self._before.get(tag, _NONE)
        }
        return (
            [tag for tag, state in changed.items() if state == _ALL],
            [tag for tag, state in changed.items() if state == _NONE],
        )

    def accept(self) -> None:
        self._add_typed()  # набране, але не додане кнопкою, теж враховується
        super().accept()

    def _add_row(self, tag: str, state: Qt.CheckState) -> None:
        row = QListWidgetItem(tag)
        row.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        row.setCheckState(state)
        self._list.addItem(row)
        self._rows[tag] = row

    def _add_typed(self) -> None:
        typed = self._new.text().strip()
        self._new.clear()
        if not typed:
            return
        known = {tag.casefold(): tag for tag in self._rows}
        tag = known.get(typed.casefold())
        if tag is None:
            self._add_row(typed, _ALL)
        else:
            self._rows[tag].setCheckState(_ALL)
        self._list.scrollToItem(self._rows[tag or typed])
