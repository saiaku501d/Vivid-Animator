"""Дерево об'єктів і шарів.

Дерево лише показує проєкт і повідомляє про наміри користувача сигналами.
Перетягування теж не рухає рядки саме: воно обчислює правку, а дерево
перебудовується вже з нового стану.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QContextMenuEvent
from PyQt6.QtWidgets import QAbstractItemView, QMenu, QTreeWidgetItem

from ..core.catalog import SpriteCatalog
from ..core.edits import NodePath
from ..core.model import Layer, SpriteObject
from ..core.timeline import object_frame_count
from .drop_tree import DropTree, Where

_SETTING_LABELS = {
    "mirrored": "відзеркалення",
    "freeze_last": "заморозка",
    "start_frame": "з кадру",
    "end_frame": "до кадру",
    "frame_range": "діапазон",
    "offset_x": "зсув X",
    "offset_y": "зсув Y",
    "opacity": "прозорість",
}


class LayerTree(DropTree):
    node_toggled = pyqtSignal(object, bool)  # NodePath
    object_moved = pyqtSignal(int, int)
    layer_moved = pyqtSignal(object, int, int)  # NodePath, об'єкт, позиція
    layer_detached = pyqtSignal(object, int)  # NodePath, позиція
    overrides_cleared = pyqtSignal(object)  # NodePath
    settings_requested = pyqtSignal(object)  # NodePath об'єкта або шару

    def __init__(self, *, background: bool = False) -> None:
        super().__init__()
        self._is_background = background
        self._objects: tuple[SpriteObject, ...] = ()
        self._shown: tuple | None = None
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setExpandsOnDoubleClick(False)
        self.itemChanged.connect(self._on_item_changed)

    # --- Відображення ---

    def show_objects(
        self,
        owner: str | None,
        objects: tuple[SpriteObject, ...],
        naming_rules: Mapping[str, str],
        catalog: SpriteCatalog | None,
    ) -> None:
        """`owner` – id анімації; за її зміни згорнутість і вибір скидаються."""
        shown = (owner, objects, naming_rules, catalog)
        if shown == self._shown:
            return
        same_owner = self._shown is not None and self._shown[0] == owner
        collapsed = self._collapsed_objects() if same_owner else []
        selected = self._find_again(self.selected_path(), objects) if same_owner else None
        scroll = self.verticalScrollBar().value() if same_owner else 0

        self._shown = shown
        self._objects = objects
        with QSignalBlocker(self):
            self.clear()
            for obj in objects:
                count = object_frame_count(obj, catalog) if catalog else None
                label = object_label(obj, count, background=self._is_background)
                item = _object_item(obj, label)
                item.addChildren([_layer_item(layer, naming_rules) for layer in obj.layers])
                self.addTopLevelItem(item)
                item.setExpanded(not any(obj is c or obj.name == c.name for c in collapsed))
            if selected is not None:
                self.setCurrentItem(self._item(selected))
        self.verticalScrollBar().setValue(scroll)
        self.itemSelectionChanged.emit()

    def selected_path(self) -> NodePath | None:
        items = self.selectedItems()
        return self._path(items[0]) if items else None

    def _collapsed_objects(self) -> list[SpriteObject]:
        return [
            obj
            for index, obj in enumerate(self._objects)
            if obj.layers and not self.topLevelItem(index).isExpanded()
        ]

    def _find_again(
        self, path: NodePath | None, objects: Sequence[SpriteObject]
    ) -> NodePath | None:
        """Де тепер вибраний вузол.

        Перенесений шукаємо за тотожністю, змінений – на його місці. Шар, перенесений в
        інший об'єкт, міг ще й отримати власні налаштування – тоді за назвою файлів.
        """
        if path is None:
            return None
        node = _node(self._objects, path)
        same_place = None
        same_files = []
        for i, obj in enumerate(objects):
            candidates = [(NodePath(i), obj)]
            candidates += [(NodePath(i, j), layer) for j, layer in enumerate(obj.layers)]
            for candidate_path, candidate in candidates:
                if candidate is node:
                    return candidate_path
                if candidate_path == path and candidate.name == node.name:
                    same_place = candidate_path
                if path.layer is not None and getattr(candidate, "key", None) == node.key:
                    same_files.append(candidate_path)
        if same_place is None and len(same_files) == 1:
            return same_files[0]
        return same_place

    def _path(self, item: QTreeWidgetItem) -> NodePath:
        parent = item.parent()
        if parent is None:
            return NodePath(self.indexOfTopLevelItem(item))
        return NodePath(self.indexOfTopLevelItem(parent), parent.indexOfChild(item))

    def _item(self, path: NodePath) -> QTreeWidgetItem:
        item = self.topLevelItem(path.object)
        return item if path.layer is None else item.child(path.layer)

    # --- Дії користувача ---
    # Правка перебудовує дерево, тому сигнали надсилаються вже після того,
    # як Qt закінчить обробку події над рядком, якого може не стати.

    def _on_item_changed(self, item: QTreeWidgetItem) -> None:
        path = self._path(item)
        enabled = item.checkState(0) == Qt.CheckState.Checked
        if enabled != _node(self._objects, path).enabled:
            QTimer.singleShot(0, lambda: self.node_toggled.emit(path, enabled))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        item = self.itemAt(event.pos())
        path = self._path(item) if item else None
        if path is None:
            return
        menu = QMenu(self)
        for text, action, enabled in self.context_actions(path):
            entry = menu.addAction(text)
            entry.setEnabled(enabled)
            entry.triggered.connect(lambda checked, action=action: action())
        menu.exec(event.globalPos())

    def context_actions(self, path: NodePath) -> list[tuple[str, Callable[[], None], bool]]:
        """(текст, дія, чи доступна) для меню вузла."""
        owner = NodePath(path.object)
        actions = [("📦 Налаштування об'єкта…", lambda: self.settings_requested.emit(owner), True)]
        if path.layer is not None:
            has_own = bool(_node(self._objects, path).overrides)
            actions = [
                ("✏️ Налаштування шару…", lambda: self.settings_requested.emit(path), True),
                (
                    "↩️ Успадкувати все від об'єкта",
                    lambda: self.overrides_cleared.emit(path),
                    has_own,
                ),
                *actions,
            ]
        return actions

    def plan_drop(self, item: QTreeWidgetItem | None, where: Where) -> Callable[[], None] | None:
        source = self.selected_path()
        if source is None:
            return None
        plan = plan_drop(
            self._objects,
            source,
            self._path(item) if item else None,
            where,
            target_expanded=item.isExpanded() if item else False,
        )
        if plan is None:
            return None
        signal_name, *arguments = plan
        return lambda: getattr(self, signal_name).emit(*arguments)


def plan_drop(
    objects: Sequence[SpriteObject],
    source: NodePath,
    target: NodePath | None,
    where: Where,
    *,
    target_expanded: bool,
) -> tuple | None:
    """Що означає кинути `source` на `target`: (назва сигналу, аргументи). None – не можна."""
    if target is None or where is Where.EMPTY_SPACE:
        if source.layer is None:
            return "object_moved", source.object, len(objects)
        return "layer_detached", source, len(objects)

    if source.layer is None:  # об'єкт можна лише переставити між іншими об'єктами
        if target.layer is not None or where is Where.ON:
            return None
        return "object_moved", source.object, target.object + (where is Where.BELOW)

    if target.layer is not None:
        position = target.layer + (where is not Where.ABOVE)
        return "layer_moved", source, target.object, position
    if where is Where.ON:
        return "layer_moved", source, target.object, len(objects[target.object].layers)
    if where is Where.BELOW and target_expanded and objects[target.object].layers:
        return "layer_moved", source, target.object, 0  # між заголовком і першим шаром
    return "layer_detached", source, target.object + (where is Where.BELOW)


def _node(objects: Sequence[SpriteObject], path: NodePath) -> SpriteObject | Layer:
    obj = objects[path.object]
    return obj if path.layer is None else obj.layers[path.layer]


def object_label(obj: SpriteObject, frame_count: int | None, *, background: bool = False) -> str:
    """Для фону кількість кадрів не показується: він нерухомий."""
    settings = obj.settings
    parts = [f"📦 {obj.name}"]
    parts += [
        icon
        for icon, shown in (
            ("🪞", settings.mirrored),
            ("❄️", settings.freeze_last),
            ("🔄", obj.allow_duplicates),
        )
        if shown
    ]
    if not background:
        parts.append(f"({'…' if frame_count is None else frame_count} кадр.)")
    elif frame_count == 0:
        parts.append("(⚠️ немає файлів)")
    if settings.start_frame > 0:
        parts.append(f"[▶️ з {settings.start_frame}]")
    if settings.end_frame > 0:
        parts.append(f"[🛑 до {settings.end_frame}]")
    if settings.frame_range:
        parts.append(f"[🎞️ {settings.frame_range}]")
    return f"{' '.join(parts)}  [{obj.pattern}]"


def layer_label(layer: Layer, naming_rules: Mapping[str, str]) -> str:
    text = layer.name
    labels = [label for part, label in naming_rules.items() if part in layer.name]
    if labels:
        text += f"   ——  {', '.join(labels)}"
    if layer.overrides:
        own = (
            f"{_SETTING_LABELS[name]} {_format_value(value)}"
            for name, value in layer.overrides.items()
        )
        text += f"   ⚙️ власні: {', '.join(own)}"
    return text


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "увімк." if value else "вимк."
    return str(value) or "—"


def _object_item(obj: SpriteObject, label: str) -> QTreeWidgetItem:
    item = _checkable_item(label, obj.color, obj.enabled)
    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsDropEnabled)
    font = item.font(0)
    font.setBold(True)
    item.setFont(0, font)
    return item


def _layer_item(layer: Layer, naming_rules: Mapping[str, str]) -> QTreeWidgetItem:
    return _checkable_item(layer_label(layer, naming_rules), layer.color, layer.enabled)


def _checkable_item(text: str, color: str, checked: bool) -> QTreeWidgetItem:
    item = QTreeWidgetItem([text])
    item.setFlags(
        Qt.ItemFlag.ItemIsEnabled
        | Qt.ItemFlag.ItemIsSelectable
        | Qt.ItemFlag.ItemIsUserCheckable
        | Qt.ItemFlag.ItemIsDragEnabled
    )
    item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    item.setBackground(0, QBrush(QColor(color)))
    item.setForeground(0, QBrush(QColor("#000000")))
    return item
