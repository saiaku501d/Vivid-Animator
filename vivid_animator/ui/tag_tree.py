"""Теґи по папках у порядку, який задав користувач."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import QAbstractItemView, QTreeWidgetItem

from ..core.model import Project, TagGroup
from .drop_tree import DropTree, Where


class TagRow(QTreeWidgetItem):
    """Рядок теґу або, якщо `tag` None, папки `group`."""

    def __init__(self, text: str, group: str, tag: str | None = None):
        super().__init__([text])
        self.group = group
        self.tag = tag


class TagTree(DropTree):
    def __init__(self) -> None:
        super().__init__()
        self.tag_rows: dict[str, TagRow] = {}
        self.group_rows: dict[str, TagRow] = {}
        self.setHeaderHidden(True)

    def show_tags(self, project: Project, usage: Mapping[str, int] | None = None) -> None:
        """`usage` – скільки анімацій має теґ. Згорнуті папки лишаються згорнутими."""
        folded = {name for name, row in self.group_rows.items() if not row.isExpanded()}
        self.clear()
        self.tag_rows, self.group_rows = {}, {}
        for group in project.tag_groups:
            for tag in group.tags:
                text = tag if usage is None else f"{tag}  ({usage[tag]})"
                self.tag_rows[tag] = TagRow(text, group.name, tag)
            rows = [self.tag_rows[tag] for tag in group.tags]
            if not group.name:
                self.addTopLevelItems(rows)
                continue
            folder = self.group_rows[group.name] = TagRow(f"📁 {group.name}", group.name)
            folder.addChildren(rows)
            self.addTopLevelItem(folder)
            folder.setExpanded(group.name not in folded)


class TagChecklist(TagTree):
    """Теґи з галочками. Клацати можна по всьому рядку, а не лише по галочці."""

    toggled = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.itemClicked.connect(self._on_clicked)

    def add_tag(self, tag: str) -> None:
        self.tag_rows[tag] = TagRow(tag, "", tag)
        self.addTopLevelItem(self.tag_rows[tag])

    def state(self, tag: str) -> Qt.CheckState:
        return self.tag_rows[tag].checkState(0)

    def set_state(self, tag: str, state: Qt.CheckState) -> None:
        row = self.tag_rows[tag]
        # Без ItemIsUserCheckable: інакше клацання по галочці спрацювало б двічі.
        row.setFlags(Qt.ItemFlag.ItemIsEnabled)
        row.setCheckState(0, state)

    def _on_clicked(self, row: TagRow) -> None:
        if row.tag is None or not row.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        checked = self.state(row.tag) == Qt.CheckState.Checked
        self.set_state(row.tag, Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
        self.toggled.emit(row.tag)


class TagOrganizer(TagTree):
    """Теґи й папки, які можна перетягувати."""

    tags_moved = pyqtSignal(list, str, int)  # теґи, папка, позиція
    groups_moved = pyqtSignal(list, int)  # папки, позиція

    def __init__(self) -> None:
        super().__init__()
        self._groups: tuple[TagGroup, ...] = ()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def refresh(self, project: Project, usage: Mapping[str, int]) -> None:
        tags, groups = self.selected_tags(), self.selected_groups()
        scroll = self.verticalScrollBar().value()
        with QSignalBlocker(self):
            self._groups = project.tag_groups
            self.show_tags(project, usage)
            self.select(tags, groups)
        self.verticalScrollBar().setValue(scroll)
        self.itemSelectionChanged.emit()

    def select(self, tags: Sequence[str] = (), groups: Sequence[str] = ()) -> None:
        self.clearSelection()
        rows = [self.group_rows.get(name) for name in groups]
        rows += [self.tag_rows.get(tag) for tag in tags]
        for row in filter(None, rows):
            row.setSelected(True)

    def selected_tags(self) -> list[str]:
        return [row.tag for row in self.selectedItems() if row.tag is not None]

    def selected_groups(self) -> list[str]:
        return [row.group for row in self.selectedItems() if row.tag is None]

    def plan_drop(self, item: TagRow | None, where: Where):
        target = (item.group, item.tag) if item else None
        expanded = item is not None and item.isExpanded()
        if groups := self.selected_groups():
            index = group_drop_index(self._groups, target, where)
            return None if index is None else lambda: self.groups_moved.emit(groups, index)
        place = tag_drop_place(self._groups, target, where, target_expanded=expanded)
        tags = self.selected_tags()
        return None if place is None else lambda: self.tags_moved.emit(tags, *place)


# Рядок під курсором: (папка, теґ); теґ None – сам рядок папки.
Target = tuple[str, str | None]


def group_drop_index(groups: Sequence[TagGroup], target: Target | None, where: Where) -> int | None:
    """Позиція, на яку стануть перетягнуті папки. None – сюди не можна."""
    last = len(groups) - 1  # теґи без папки завжди в кінці
    if target is None:
        return last
    group, tag = target
    if tag is None and where is Where.ON:
        return None  # папка в папку не вкладається
    index = [g.name for g in groups].index(group)
    return min(last, index + (tag is not None or where is Where.BELOW))


def tag_drop_place(
    groups: Sequence[TagGroup], target: Target | None, where: Where, *, target_expanded: bool
) -> tuple[str, int] | None:
    """Папка й позиція в ній, куди стануть перетягнуті теґи. None – сюди не можна."""
    if target is None:
        return "", len(groups[-1].tags)
    name, tag = target
    index = [g.name for g in groups].index(name)
    if tag is not None:
        return name, groups[index].tags.index(tag) + (where is not Where.ABOVE)
    if where is Where.ABOVE:  # проміжок між папками – це кінець попередньої
        return (groups[index - 1].name, len(groups[index - 1].tags)) if index else None
    if where is Where.BELOW and target_expanded:
        return name, 0
    return name, len(groups[index].tags)
