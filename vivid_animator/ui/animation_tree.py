"""Дерево папок та анімацій профілю.

Як і `LayerTree`, лише показує проєкт і повідомляє сигналами про наміри користувача.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QCollator, QLocale, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from ..core.edits import Items
from ..core.model import Animation, Location, Project
from ..services.workspace import Workspace

# Вузол дерева: id анімації або розташування папки.
Node = str | Location


class NodeItem(QTreeWidgetItem):
    def __init__(self, text: str, node: Node):
        super().__init__([text])
        self.node = node
        flags = self.flags() | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        self.setFlags(flags)


def matches(project: Project, animation: Animation, query: str) -> bool:
    """Чи є в повній назві анімації всі слова запиту."""
    name = project.full_name(animation).lower()
    return all(word in name for word in query.lower().split())


def build_items(
    project: Project, profile: str, query: str = ""
) -> tuple[list[NodeItem], dict[Node, NodeItem]]:
    """Рядки профілю: головна анімація папки, вкладені папки, решта анімацій – за абеткою.

    `query` лишає анімації, що йому відповідають (див. `matches`), та їхні папки.
    Повертає рядки верхнього рівня і всі рядки за вузлами.
    """
    root = Location(profile)
    animations = [
        id for id in project.animations_in(root) if matches(project, project.animations[id], query)
    ]
    counts: dict[Location, int] = {}
    if not query.strip():
        counts = {folder: 0 for folder in project.folders if folder.profile == profile}
    for id in animations:
        for folder in project.animations[id].location.with_parents():
            counts[folder] = counts.get(folder, 0) + 1

    top_level: list[NodeItem] = []
    items: dict[Node, NodeItem] = {}

    def add(item: NodeItem, parent: Location) -> None:
        items[item.node] = item
        if parent == root:
            top_level.append(item)
        elif isinstance(item.node, str) and project.animations[item.node].is_main:
            items[parent].insertChild(0, item)
        else:
            items[parent].addChild(item)

    # Батьківська папка завжди має коротший шлях, тому додається раніше за вкладені.
    by_name = _name_order()
    for folder in sorted(counts, key=lambda f: (len(f.path), by_name(f.name))):
        add(NodeItem(f"📁 {folder.name}  ({counts[folder]})", folder), folder.parent)
    for id in sorted(animations, key=lambda id: by_name(project.animations[id].name)):
        animation = project.animations[id]
        item = NodeItem(animation.name, id)
        item.setToolTip(0, project.full_name(animation))
        add(item, animation.location)
    return top_level, items


def _name_order() -> Callable[[str], Any]:
    """Ключ сортування за українською абеткою і числами за величиною ("2" перед "10")."""
    collator = QCollator(QLocale(QLocale.Language.Ukrainian))
    collator.setNumericMode(True)
    collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    return collator.sortKey


class AnimationTree(QTreeWidget):
    selection_changed = pyqtSignal()
    folder_toggled = pyqtSignal(object, bool)  # Location, чи розгорнуто
    items_dropped = pyqtSignal(object, object)  # Items, Location

    def __init__(self) -> None:
        super().__init__()
        self._items: dict[Node, NodeItem] = {}
        self._shown: tuple | None = None
        self._root = Location()
        self._opened: str | None = None  # анімація, відкрита під час останнього оновлення
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.itemSelectionChanged.connect(self.selection_changed)
        self.itemExpanded.connect(lambda item: self._on_toggled(item, True))
        self.itemCollapsed.connect(lambda item: self._on_toggled(item, False))

    # --- Відображення ---

    def refresh(self, workspace: Workspace, query: str) -> None:
        project, session = workspace.project, workspace.session
        shown = (session.profile, project.folders, _outline(project), query.lower().split())
        rebuild = shown != self._shown
        selected = self._selected_nodes()
        with QSignalBlocker(self):
            if rebuild:
                scroll = self.verticalScrollBar().value()
                self._shown = shown
                self._root = Location(session.profile)
                self.clear()
                top_level, self._items = build_items(project, session.profile, query)
                self.addTopLevelItems(top_level)
            for node, item in self._items.items():
                if isinstance(node, Location):
                    # Під час пошуку все знайдене видно одразу.
                    expanded = bool(query.strip()) or node in session.expanded
                    if item.isExpanded() != expanded:
                        item.setExpanded(expanded)
            if rebuild:
                self.verticalScrollBar().setValue(scroll)
            self._restore_selection(selected, workspace.animation_id)

    def _restore_selection(self, selected: list[Node], animation_id: str | None) -> None:
        """Вибір лишається, доки програма не відкриє іншу анімацію (нову, повернуту тощо)."""
        opened_other = animation_id != self._opened
        self._opened = animation_id
        wanted = [node for node in selected if node in self._items]
        if (
            animation_id in self._items
            and animation_id not in wanted
            and (opened_other or not wanted)
        ):
            wanted = [animation_id]
        elif animation_id is None and len(wanted) == 1 and isinstance(wanted[0], str):
            wanted = []
        if set(wanted) != set(self._selected_nodes()):
            self.select(wanted)

    def select(self, nodes: list[Node]) -> None:
        items = [self._items[node] for node in nodes if node in self._items]
        with QSignalBlocker(self):
            # Прокручування до рядка розгортає його папки, навіть якщо їх згорнув користувач.
            self.setAutoScroll(False)
            self.clearSelection()
            if items:
                self.setCurrentItem(items[0])
            for item in items:
                item.setSelected(True)
            self.setAutoScroll(True)
            if items and _is_revealed(items[0]):
                self.scrollToItem(items[0])
        self.selection_changed.emit()

    # --- Вибір ---

    def _selected_nodes(self) -> list[Node]:
        return [item.node for item in self.selectedItems()]

    def selected_items(self) -> Items:
        nodes = self._selected_nodes()
        return Items(
            animations=tuple(node for node in nodes if isinstance(node, str)),
            folders=tuple(node for node in nodes if isinstance(node, Location)),
        )

    def single_selected(self) -> Node | None:
        nodes = self._selected_nodes()
        return nodes[0] if len(nodes) == 1 else None

    def current_folder(self, project: Project) -> Location:
        """Куди додавати нове: вибрана папка або та, де лежить вибрана анімація."""
        node = self.single_selected()
        if node is None:
            return self._root
        return node if isinstance(node, Location) else project.animations[node].location

    # --- Дії користувача ---

    def _on_toggled(self, item: NodeItem, expanded: bool) -> None:
        if self._shown and not self._shown[-1]:  # під час пошуку стан папок не запам'ятовується
            self.folder_toggled.emit(item.node, expanded)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        super().dragMoveEvent(event)
        if event.source() is self and self._can_drop(self._drop_target(event)):
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        items, target = self.selected_items(), self._drop_target(event)
        allowed = event.source() is self and self._can_drop(target)
        # IgnoreAction – щоб Qt не видалив перетягнуті рядки самостійно.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if allowed:
            QTimer.singleShot(0, lambda: self.items_dropped.emit(items, target))

    def _drop_target(self, event: QDropEvent) -> Location:
        """Порядок у дереві завжди абетковий, тож важить лише папка під курсором."""
        item = self.itemAt(event.position().toPoint())
        while item is not None and not isinstance(item.node, Location):
            item = item.parent()
        return item.node if item is not None else self._root

    def _can_drop(self, target: Location) -> bool:
        return not any(folder.contains(target) for folder in self.selected_items().folders)


def _is_revealed(item: QTreeWidgetItem) -> bool:
    parent = item.parent()
    return parent is None or (parent.isExpanded() and _is_revealed(parent))


def _outline(project: Project) -> tuple:
    """Те в проєкті, від чого залежить дерево."""
    return project.name_separator, tuple(
        (id, animation.name, animation.location) for id, animation in project.animations.items()
    )
