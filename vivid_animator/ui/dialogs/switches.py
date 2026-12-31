"""Перемикачі шарів: список, умови вибраного й шари анімації, яких він стосується."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import count

from PyQt6.QtCore import QPoint, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.model import FileNaming, Layer, LayerSwitch, SpriteObject
from ...core.switches import matches, matching_rule, suggested_rules
from ..dialog_preview import main_column
from ..helpers import dialog_buttons, make_button
from ..setting_text import describe_rule
from .name_rules import NameRulesEditor

_ID = Qt.ItemDataRole.UserRole
_EMPTY = LayerSwitch("", ())
_MATCHED = QColor("#FFCDD2")  # той самий червоний, яким шари підфарбовано в прев'ю


class SwitchesDialog(QDialog):
    changed = pyqtSignal()  # інший перемикач, інші умови або інший вибраний шар

    def __init__(
        self,
        parent: QWidget,
        switches: Sequence[LayerSwitch],
        objects: Sequence[SpriteObject],
        naming: FileNaming,
        naming_rules: Mapping[str, str] | None = None,
    ):
        """`objects` – вибрана анімація: на ній видно, кого стосуються умови."""
        super().__init__(parent)
        self.setWindowTitle("Перемикачі шарів")
        self.resize(1080, 620)
        self._naming = naming
        self._naming_rules = naming_rules or {}
        self._switches: dict[int, LayerSwitch] = {}
        self._new_id = count()

        columns = QHBoxLayout()
        columns.addLayout(self._build_list(), 2)
        columns.addLayout(self._build_details(), 5)
        layout = main_column(self)
        layout.addLayout(columns, 1)
        layout.addWidget(dialog_buttons(self))

        self._show_layers(objects)
        for switch in switches or [_EMPTY]:
            self._insert(switch)
        self._list.currentItemChanged.connect(self._show_current)
        self._list.setCurrentRow(0)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _build_list(self) -> QVBoxLayout:
        self._list = QListWidget()
        self._list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._list.setToolTip("Перетягніть, щоб змінити порядок кнопок")
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Новий", self._add))
        buttons.addWidget(make_button("❌ Видалити", self._delete))
        layout = QVBoxLayout()
        layout.addWidget(QLabel("<b>Кнопки над деревом шарів:</b>"))
        layout.addWidget(self._list)
        layout.addLayout(buttons)
        return layout

    def _build_details(self) -> QVBoxLayout:
        self._name = QLineEdit()
        self._name.setPlaceholderText("напр. Куртки")
        self._name.textEdited.connect(self._on_edited)
        form = QFormLayout()
        form.addRow("Назва кнопки:", self._name)

        self._rules = NameRulesEditor()
        self._rules.changed.connect(self._on_edited)
        self._layers = QTreeWidget()
        self._layers.setHeaderLabels(["Шар анімації", "Підходить, бо"])
        self._layers.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._layers.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._layers.header().setStretchLastSection(False)
        self._layers.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._layers.customContextMenuRequested.connect(self._show_suggestions)
        self._layers.itemSelectionChanged.connect(self._on_layer_selected)
        self._summary = QLabel()

        self._suggestions = QMenu(self)
        self._suggest = make_button("➕ Умова за вибраним шаром", lambda: None)
        self._suggest.setToolTip("Готові умови з назви шару, щоб не набирати її")
        self._suggest.setMenu(self._suggestions)
        self._suggestions.aboutToShow.connect(self._fill_suggestions)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Додати умову", lambda: self._rules.add()))
        buttons.addWidget(self._suggest)

        self._details = QWidget()
        layout = QVBoxLayout(self._details)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addWidget(QLabel("<b>Ховає й показує шари, назва яких</b> (досить однієї умови):"))
        layout.addWidget(self._rules, 2)
        layout.addLayout(buttons)
        layout.addWidget(self._summary)
        layout.addWidget(self._layers, 3)
        wrapper = QVBoxLayout()
        wrapper.addWidget(self._details)
        return wrapper

    # --- Стан ---

    @property
    def current(self) -> LayerSwitch:
        """Вибраний перемикач з усіма змінами."""
        item = self._list.currentItem()
        return self._switches[item.data(_ID)] if item else _EMPTY

    @property
    def selected_key(self) -> str | None:
        """Шар, вибраний у переліку, – малими літерами."""
        layer = self._selected_layer()
        return layer.key.lower() if layer else None

    def switches(self) -> tuple[LayerSwitch, ...]:
        """У порядку на екрані, без порожніх. Без назви – зветься як його умови."""
        found = (self._switch(row) for row in range(self._list.count()))
        return tuple(
            LayerSwitch(switch.name or ", ".join(rule.text for rule in switch.rules), switch.rules)
            for switch in found
            if switch.rules
        )

    def accept(self) -> None:
        for row in range(self._list.count()):
            switch = self._switch(row)
            if switch.name and not switch.rules:
                self._list.setCurrentRow(row)
                text = f"Додайте умову для «{switch.name}» або видаліть цей перемикач."
                QMessageBox.warning(self, "Увага", text)
                return
        super().accept()

    def _switch(self, row: int) -> LayerSwitch:
        return self._switches[self._list.item(row).data(_ID)]

    # --- Список перемикачів ---

    def _insert(self, switch: LayerSwitch) -> QListWidgetItem:
        item = QListWidgetItem()
        item.setData(_ID, next(self._new_id))
        self._list.addItem(item)
        self._store(item, switch)
        return item

    def _store(self, item: QListWidgetItem, switch: LayerSwitch) -> None:
        self._switches[item.data(_ID)] = switch
        item.setText(switch.name or "(без назви)")

    def _add(self) -> None:
        self._list.setCurrentItem(self._insert(_EMPTY))
        self._name.setFocus()

    def _delete(self) -> None:
        self._list.takeItem(self._list.currentRow())

    def _show_current(self) -> None:
        self._details.setEnabled(self._list.currentItem() is not None)
        self._name.setText(self.current.name)
        self._rules.show_rules(self.current.rules)
        self._show_matches()

    def _on_edited(self) -> None:
        item = self._list.currentItem()
        self._store(item, LayerSwitch(self._name.text().strip(), self._rules.rules()))
        self._show_matches()

    # --- Шари анімації ---

    def _show_layers(self, objects: Sequence[SpriteObject]) -> None:
        self._rows: list[tuple[QTreeWidgetItem, Layer]] = []
        for obj in objects:
            top = QTreeWidgetItem([f"📦 {obj.name}"])
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self._layers.addTopLevelItem(top)
            for layer in obj.layers:
                labels = [text for part, text in self._naming_rules.items() if part in layer.name]
                label = f"   —— {', '.join(labels)}" if labels else ""
                row = QTreeWidgetItem([layer.name + label])
                top.addChild(row)
                self._rows.append((row, layer))
            top.setExpanded(True)
        self._on_layer_selected()

    def _show_matches(self) -> None:
        switch = self.current
        matched = 0
        with QSignalBlocker(self._layers):
            for row, layer in self._rows:
                rule = matching_rule(layer.key, switch, self._naming)
                matched += rule is not None
                row.setText(1, describe_rule(rule) if rule else "")
                for column in (0, 1):
                    row.setBackground(column, QBrush(_MATCHED) if rule else QBrush())
                    row.setForeground(column, QBrush(QColor("black")) if rule else QBrush())
        self._rules.show_counts(
            {rule: self._count(rule) for rule in switch.rules},
        )
        self._summary.setText(f"<b>Задіяно шарів: {matched}</b> з {len(self._rows)}")
        self.changed.emit()

    def _count(self, rule) -> int:
        return sum(matches(layer.key, rule, self._naming) for _, layer in self._rows)

    def _selected_layer(self) -> Layer | None:
        selected = self._layers.selectedItems()
        return next((layer for row, layer in self._rows if row in selected), None)

    def _on_layer_selected(self) -> None:
        self._suggest.setEnabled(self._selected_layer() is not None)
        self.changed.emit()

    def _fill_suggestions(self) -> None:
        self._suggestions.clear()
        layer = self._selected_layer()
        for rule in suggested_rules(layer.key, self._naming) if layer else ():
            action = self._suggestions.addAction(
                f"{describe_rule(rule)}   (шарів: {self._count(rule)})".replace("&", "&&")
            )
            action.triggered.connect(lambda _, rule=rule: self._rules.add(rule))

    def _show_suggestions(self, position: QPoint) -> None:
        if self._selected_layer() is not None:
            self._suggestions.popup(self._layers.viewport().mapToGlobal(position))
