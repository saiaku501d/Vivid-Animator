"""Дерево папок та анімацій одного чи всіх профілів.

Як і `LayerTree`, лише показує проєкт і повідомляє сигналами про наміри користувача.
"""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from ..core.edits import Items
from ..core.filtering import AnimationFilter
from ..core.model import Animation, Location, Project
from ..services.workspace import Workspace
from .helpers import name_order

# Вузол дерева: id анімації або розташування папки чи профілю.
Node = str | Location

_EVERYTHING = AnimationFilter()


class NodeItem(QTreeWidgetItem):
    def __init__(self, text: str, node: Node):
        super().__init__([text])
        self.node = node
        flags = self.flags() | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        self.setFlags(flags)


def build_items(
    project: Project,
    profiles: Sequence[str],
    shown: AnimationFilter = _EVERYTHING,
    *,
    with_profiles: bool = False,
) -> tuple[list[NodeItem], dict[Node, NodeItem]]:
    """Рядки списку: головна анімація папки, вкладені папки, решта анімацій – за абеткою.

    `shown` лишає анімації, що йому відповідають, та їхні папки. `with_profiles` –
    верхній рівень складається з профілів. Повертає рядки верхнього рівня і всі за вузлами.
    """
    roots = [Location(profile) for profile in profiles]
    animations = [
        id
        for root in roots
        for id in project.animations_in(root)
        if not shown or shown.matches(project, project.animations[id])
    ]
    counts: dict[Location, int] = {}
    if not shown:
        counts = {place: 0 for place in project.locations if place.profile in profiles}
    for id in animations:
        location = project.animations[id].location
        for place in (Location(location.profile), *location.with_parents()):
            counts[place] = counts.get(place, 0) + 1

    top_level: list[NodeItem] = []
    items: dict[Node, NodeItem] = {}

    def add(item: NodeItem, parent: Location) -> None:
        items[item.node] = item
        if parent not in items:
            top_level.append(item)
        elif isinstance(item.node, str) and project.animations[item.node].is_main:
            items[parent].insertChild(0, item)
        else:
            items[parent].addChild(item)

    if with_profiles:
        for root in roots:
            if root in counts:
                item = NodeItem(f"👤 {root.name}  ({counts[root]})", root)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
                items[root] = item
                top_level.append(item)

    # Батьківська папка завжди має коротший шлях, тому додається раніше за вкладені.
    by_name = name_order()
    folders = [place for place in counts if place.path]
    for folder in sorted(folders, key=lambda f: (len(f.path), by_name(f.name))):
        add(NodeItem(f"📁 {folder.name}  ({counts[folder]})", folder), folder.parent)
    for id in sorted(animations, key=lambda id: by_name(project.animations[id].name)):
        animation = project.animations[id]
        item = NodeItem(animation.name, id)
        item.setToolTip(0, _tooltip(project, animation))
        add(item, animation.location)
    return top_level, items


def _tooltip(project: Project, animation: Animation) -> str:
    tags = sorted(project.tags_of(animation), key=name_order())
    name = project.full_name(animation)
    return f"{name}\n🏷️ {', '.join(tags)}" if tags else name


class AnimationTree(QTreeWidget):
    selection_changed = pyqtSignal()
    folder_toggled = pyqtSignal(object, bool)  # Location, чи розгорнуто
    items_dropped = pyqtSignal(object, object)  # Items, Location

    def __init__(self) -> None:
        super().__init__()
        self._items: dict[Node, NodeItem] = {}
        self._shown: tuple | None = None
        self._root = Location()  # поточний профіль
        self._filter = _EVERYTHING
        self._with_profiles = False
        self._opened: str | None = None  # анімація, відкрита під час останнього оновлення
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.itemSelectionChanged.connect(self.selection_changed)
        self.itemExpanded.connect(lambda item: self._on_toggled(item, True))
        self.itemCollapsed.connect(lambda item: self._on_toggled(item, False))

    # --- Відображення ---

    def refresh(
        self,
        workspace: Workspace,
        shown_only: AnimationFilter = _EVERYTHING,
        *,
        all_profiles: bool = False,
    ) -> None:
        project, session = workspace.project, workspace.session
        self._root = Location(session.profile)
        self._filter = shown_only
        self._with_profiles = all_profiles and len(project.profiles) > 1
        profiles = project.profiles if self._with_profiles else (session.profile,)
        shown = (profiles, shown_only, _outline(project))
        rebuild = shown != self._shown
        selected = self._selected_nodes()
        with QSignalBlocker(self):
            if rebuild:
                scroll = self.verticalScrollBar().value()
                self._shown = shown
                self.clear()
                top_level, self._items = build_items(
                    project, profiles, shown_only, with_profiles=self._with_profiles
                )
                self.addTopLevelItems(top_level)
            for node, item in self._items.items():
                if isinstance(node, Location):
                    # Під час пошуку все знайдене видно одразу.
                    expanded = bool(shown_only) or node in session.expanded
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
        """Вибрані анімації та папки. Самі профілі не враховуються: з ними діють інакше."""
        nodes = self._selected_nodes()
        return Items(
            animations=tuple(node for node in nodes if isinstance(node, str)),
            folders=tuple(node for node in nodes if isinstance(node, Location) and node.path),
        )

    def selected_animations(self, project: Project) -> list[str]:
        """Id вибраних анімацій, зокрема у вибраних папках і профілях.

        Те, що приховав пошук, не враховується.
        """
        nodes = self._selected_nodes()
        places = tuple(node for node in nodes if isinstance(node, Location))
        chosen = Items(self.selected_items().animations, places).all_animations(project)
        return [id for id in chosen if id in self._items]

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
        if not self._filter:  # під час пошуку стан папок не запам'ятовується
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

    def _drop_target(self, event: QDropEvent) -> Location | None:
        """Порядок у дереві завжди абетковий, тож важить лише папка під курсором."""
        item = self.itemAt(event.position().toPoint())
        while item is not None and not isinstance(item.node, Location):
            item = item.parent()
        if item is None:  # порожнє місце – корінь профілю, якщо він у списку один
            return None if self._with_profiles else self._root
        return item.node

    def _can_drop(self, target: Location | None) -> bool:
        items = self.selected_items()
        if target is None or not items:
            return False
        return not any(folder.contains(target) for folder in items.folders)


def _is_revealed(item: QTreeWidgetItem) -> bool:
    parent = item.parent()
    return parent is None or (parent.isExpanded() and _is_revealed(parent))


def _outline(project: Project) -> tuple:
    """Те в проєкті, від чого залежить дерево."""
    return (
        project.name_separator,
        project.tags,
        project.locations,
        tuple((id, anim.name, anim.location, anim.tags) for id, anim in project.animations.items()),
    )
