"""Дерево об'єктів і шарів.

Дерево лише показує проєкт і повідомляє про наміри користувача сигналами.
Перетягування теж не рухає рядки саме: воно обчислює правку, а дерево
перебудовується вже з нового стану.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QContextMenuEvent
from PyQt6.QtWidgets import QAbstractItemView, QMenu, QTreeWidgetItem

from ..core.catalog import SpriteCatalog
from ..core.edits import NodePath
from ..core.model import Layer, LayerSettings, SpriteObject, Style
from ..core.styles import deviations
from ..core.timeline import Coverage, RenderLayer, coverage, object_frame_count
from .drop_tree import DropTree, Where
from .setting_text import describe_deviations, describe_numbers, describe_settings

_SHORT_LAYER_COLOR = QColor("#1A3E9C")


@dataclass(frozen=True)
class MenuEntry:
    text: str
    action: Callable[[], None] | None = None
    enabled: bool = True
    checked: bool = False
    children: tuple[MenuEntry, ...] = ()  # непорожньо – це підменю


class LayerTree(DropTree):
    node_toggled = pyqtSignal(object, bool)  # NodePath
    object_moved = pyqtSignal(int, int)
    layer_moved = pyqtSignal(object, int, int)  # NodePath, об'єкт, позиція
    layer_detached = pyqtSignal(object, int)  # NodePath, позиція
    overrides_cleared = pyqtSignal(object)  # NodePath
    settings_requested = pyqtSignal(object)  # NodePath об'єкта або шару
    style_chosen = pyqtSignal(object, object)  # список NodePath, id стилю або None
    styles_requested = pyqtSignal()

    def __init__(self, *, background: bool = False) -> None:
        super().__init__()
        self._is_background = background
        self._objects: tuple[SpriteObject, ...] = ()
        self._styles: tuple[Style, ...] = ()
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
        styles: tuple[Style, ...] = (),
        frames_count: int = 0,
    ) -> None:
        """`owner` – id анімації; за її зміни згорнутість і вибір скидаються.

        `frames_count` – на скільки кадрів має вистачати шарів; 0 – не перевіряти.
        """
        shown = (owner, objects, naming_rules, catalog, styles, frames_count)
        if shown == self._shown:
            return
        same_owner = self._shown is not None and self._shown[0] == owner
        collapsed = self._collapsed_objects() if same_owner else []
        selected = self._find_again(self.selected_path(), objects) if same_owner else None
        scroll = self.verticalScrollBar().value() if same_owner else 0

        self._shown = shown
        self._objects = objects
        self._styles = styles
        styles_by_id = {style.id: style for style in styles}
        with QSignalBlocker(self):
            self.clear()
            for obj in objects:
                count = object_frame_count(obj, catalog) if catalog else None
                style = styles_by_id.get(obj.style_id)
                short = _short_layers(obj, frames_count, catalog) if catalog else {}
                label = object_label(
                    obj, count, style, short=len(short), background=self._is_background
                )
                item = _object_item(obj, label)
                for index, layer in enumerate(obj.layers):
                    label = layer_label(
                        layer,
                        obj,
                        naming_rules,
                        styles_by_id.get(layer.style_id),
                        short.get(index),
                    )
                    row = _checkable_item(label, layer.color, layer.enabled)
                    if index in short:
                        _mark_as_short(row, short[index])
                    item.addChild(row)
                self.addTopLevelItem(item)
                item.setExpanded(not any(obj is c or obj.name == c.name for c in collapsed))
            if selected is not None:
                self.setCurrentItem(self._item(selected))
        self.verticalScrollBar().setValue(scroll)
        self.itemSelectionChanged.emit()

    def selected_path(self) -> NodePath | None:
        items = self.selectedItems()
        return self._path(items[0]) if items else None

    def selected_layer(self) -> Layer | None:
        """Вибраний шар із тих, що показано: проєкт міг уже змінитися."""
        path = self.selected_path()
        if path is None or path.layer is None:
            return None
        return _node(self._objects, path)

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
        _fill_menu(menu, self.menu_entries(path))
        menu.exec(event.globalPos())

    def menu_entries(self, path: NodePath) -> list[MenuEntry]:
        owner = NodePath(path.object)
        object_settings = MenuEntry(
            "📦 Налаштування об'єкта…", lambda: self.settings_requested.emit(owner)
        )
        obj = self._objects[path.object]
        if path.layer is None:
            layers = [NodePath(path.object, index) for index in range(len(obj.layers))]
            return [
                *self._restore_entry(path, obj.settings),
                object_settings,
                MenuEntry("🎨 Стиль об'єкта", children=self._style_entries([path])),
                MenuEntry(
                    "🎨 Надати стиль кожному шару",
                    enabled=bool(layers),
                    children=self._style_entries(layers),
                ),
            ]
        layer = obj.layers[path.layer]
        return [
            *self._restore_entry(path, layer.effective_settings(obj.settings)),
            MenuEntry("✏️ Налаштування шару…", lambda: self.settings_requested.emit(path)),
            MenuEntry(
                "↩️ Успадкувати все від об'єкта",
                lambda: self.overrides_cleared.emit(path),
                enabled=bool(layer.overrides),
            ),
            MenuEntry("🎨 Стиль", children=self._style_entries([path])),
            object_settings,
        ]

    def _restore_entry(self, path: NodePath, settings: LayerSettings) -> list[MenuEntry]:
        """Перший пункт меню, якщо об'єкт або шар розходиться зі своїм стилем."""
        style_id = _node(self._objects, path).style_id
        style = next((style for style in self._styles if style.id == style_id), None)
        if not deviations(settings, style):
            return []
        return [
            MenuEntry(
                f"🎨 Виправити за стилем «{style.name}»",
                lambda: self.style_chosen.emit([path], style.id),
            )
        ]

    def _style_entries(self, paths: Sequence[NodePath]) -> tuple[MenuEntry, ...]:
        """Стилі для вказаних вузлів. Позначено той, що вже є в кожного з них."""
        current = {_node(self._objects, path).style_id for path in paths}

        def entry(text: str, style_id: str | None) -> MenuEntry:
            return MenuEntry(
                text,
                lambda: self.style_chosen.emit(paths, style_id),
                checked=current == {style_id},
            )

        return (
            entry("Без стилю", None),
            *(entry(style.name, style.id) for style in self._styles),
            MenuEntry("Керувати стилями…", self.styles_requested.emit),
        )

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


def _short_layers(
    obj: SpriteObject, frames_count: int, catalog: SpriteCatalog
) -> dict[int, Coverage]:
    """Шари об'єкта, яким бракує файлів на всю анімацію, за їхніми номерами."""
    found = {}
    for index, layer in enumerate(obj.layers):
        ready = RenderLayer(layer.key, layer.effective_settings(obj.settings))
        layer_coverage = coverage(ready, frames_count, catalog)
        if layer_coverage.missing:
            found[index] = layer_coverage
    return found


def _mark_as_short(item: QTreeWidgetItem, layer_coverage: Coverage) -> None:
    """Помітно, але спокійно: коротший шар буває і задумом, а не помилкою."""
    font = item.font(0)
    font.setItalic(True)
    item.setFont(0, font)
    item.setForeground(0, QBrush(_SHORT_LAYER_COLOR))
    missing = layer_coverage.missing
    hint = (
        f"{item.toolTip(0)}\n\nШару немає на кадрах: {describe_numbers(missing, most=10)}.\n"
        "Можливо, він потрапив сюди помилково, а можливо, так і задумано."
    )
    if layer_coverage.ends_early:
        hint += (
            f"\nЯкщо задумано, позначку прибере налаштування шару «Зникає на кадрі: {missing[0]}»"
            "\nабо «Заморожувати останній кадр»."
        )
    item.setToolTip(0, hint)


def object_label(
    obj: SpriteObject,
    frame_count: int | None,
    style: Style | None,
    *,
    short: int = 0,
    background: bool = False,
) -> str:
    """`short` – скільком шарам бракує кадрів. Для фону кадри не показуються: він нерухомий."""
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
        shorter = f", коротших шарів: {short}" if short else ""
        parts.append(f"({'…' if frame_count is None else frame_count} кадр.{shorter})")
    elif frame_count == 0:
        parts.append("(⚠️ немає файлів)")
    if settings.start_frame > 0:
        parts.append(f"[▶️ з {settings.start_frame}]")
    if settings.end_frame > 0:
        parts.append(f"[🛑 до {settings.end_frame}]")
    if settings.frame_range:
        parts.append(f"[🎞️ {settings.frame_range}]")
    return f"{' '.join(parts)}  [{obj.pattern}]{_style_label(style, settings)}"


def _fill_menu(menu: QMenu, entries: Iterable[MenuEntry]) -> None:
    for entry in entries:
        if entry.children:
            submenu = menu.addMenu(entry.text)
            submenu.setEnabled(entry.enabled)
            _fill_menu(submenu, entry.children)
            continue
        item = menu.addAction(entry.text)
        item.setEnabled(entry.enabled)
        item.setCheckable(entry.checked)
        item.setChecked(entry.checked)
        item.triggered.connect(lambda _, action=entry.action: action())


def layer_label(
    layer: Layer,
    owner: SpriteObject,
    naming_rules: Mapping[str, str],
    style: Style | None,
    short: Coverage | None = None,
) -> str:
    """`short` – якщо шару бракує файлів на всю анімацію."""
    text = layer.name
    if short:
        expected = len(short.expected)
        text += f"   🎞️ {expected - len(short.missing)} з {expected} кадр."
    labels = [label for part, label in naming_rules.items() if part in layer.name]
    if labels:
        text += f"   ——  {', '.join(labels)}"
    text += _style_label(style, layer.effective_settings(owner.settings))
    own = {
        name: value
        for name, value in layer.overrides.items()
        if style is None or name not in style.settings
    }
    if own:
        text += f"   ⚙️ власні: {describe_settings(own)}"
    return text


def _style_label(style: Style | None, settings: LayerSettings) -> str:
    if style is None:
        return ""
    wrong = deviations(settings, style)
    warning = f"   ⚠️ не за стилем: {describe_deviations(wrong)}" if wrong else ""
    return f"   🎨 {style.name}{warning}"


def _object_item(obj: SpriteObject, label: str) -> QTreeWidgetItem:
    item = _checkable_item(label, obj.color, obj.enabled)
    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsDropEnabled)
    font = item.font(0)
    font.setBold(True)
    item.setFont(0, font)
    return item


def _checkable_item(text: str, color: str, checked: bool) -> QTreeWidgetItem:
    item = QTreeWidgetItem([text])
    item.setToolTip(0, text)  # довгий підпис у вузькій колонці обрізається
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
