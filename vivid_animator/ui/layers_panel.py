"""Панель об'єктів і шарів вибраної анімації."""

from __future__ import annotations

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QHBoxLayout, QVBoxLayout

from ..services.workspace import Workspace
from .dialogs.sprite_object import SpriteObjectDialog
from .helpers import make_button
from .layer_tree import LayerTree


class LayersPanel(QGroupBox):
    layer_selected = pyqtSignal(object)  # ключ вибраного шару або None

    def __init__(self, workspace: Workspace):
        super().__init__("Об'єкти та Шари (Z-Order: від заднього плану до переднього)")
        self._workspace = workspace

        self._tree = LayerTree()
        self._tree.node_toggled.connect(workspace.set_node_enabled)
        self._tree.object_moved.connect(workspace.move_object)
        self._tree.layer_moved.connect(workspace.move_layer)
        self._tree.layer_detached.connect(workspace.detach_layer)
        self._tree.overrides_cleared.connect(workspace.clear_overrides)
        self._tree.itemSelectionChanged.connect(self._on_selection_changed)
        self._tree.itemDoubleClicked.connect(lambda: QTimer.singleShot(0, self._edit))

        self._edit_button = make_button("✏️ Редагувати", self._edit)
        self._delete_button = make_button("❌ Видалити", self._delete)
        buttons = QHBoxLayout()
        buttons.addWidget(make_button("📦 Додати", self._add))
        buttons.addWidget(self._edit_button)
        buttons.addWidget(self._delete_button)

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(
            make_button(
                "✨ Знайти файли за шаблонами",
                workspace.find_layers,
                color="#FF9800",
                text_color="black",
            )
        )
        layout.addWidget(self._tree)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        workspace = self._workspace
        animation = workspace.animation
        self.setEnabled(animation is not None)
        self._tree.show_objects(
            workspace.animation_name,
            animation.objects if animation else (),
            workspace.project.naming_rules,
            workspace.catalog,
        )

    def _on_selection_changed(self) -> None:
        path = self._tree.selected_path()
        self._edit_button.setEnabled(path is not None)
        self._delete_button.setEnabled(path is not None)
        animation = self._workspace.animation
        key = None
        if animation and path and path.layer is not None:
            key = animation.objects[path.object].layers[path.layer].key.lower()
        self.layer_selected.emit(key)

    def _add(self) -> None:
        dialog = SpriteObjectDialog(self)
        if dialog.exec():
            self._workspace.add_object(dialog.result_object())

    def _edit(self) -> None:
        """Для шару відкриває налаштування його об'єкта."""
        path = self._tree.selected_path()
        if path is None:
            return
        dialog = SpriteObjectDialog(self, self._workspace.animation.objects[path.object])
        if dialog.exec():
            self._workspace.replace_object(path.object, dialog.result_object())

    def _delete(self) -> None:
        path = self._tree.selected_path()
        if path is not None:
            self._workspace.remove_node(path)
