"""Панель об'єктів і шарів вибраної анімації або її фону."""

from __future__ import annotations

from functools import partial

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.edits import NodePath
from ..core.model import SpriteObject
from ..core.styles import StyledNode, styled_nodes
from ..services.workspace import Workspace
from .dialogs.layer import LayerDialog
from .dialogs.sprite_object import SpriteObjectDialog
from .dialogs.styles import StylesDialog
from .helpers import make_button
from .layer_tree import LayerTree
from .setting_text import describe_deviations, node_title
from .switch_bar import SwitchBar


class LayersPanel(QWidget):
    layer_selected = pyqtSignal(object)  # ключ вибраного шару або None

    def __init__(self, workspace: Workspace, *, background: bool = False):
        super().__init__()
        self._workspace = workspace
        self._is_background = background

        def edit(method):
            return partial(method, background=background)

        self._tree = LayerTree(background=background)
        self._tree.node_toggled.connect(edit(workspace.set_node_enabled))
        self._tree.object_moved.connect(edit(workspace.move_object))
        self._tree.layer_moved.connect(edit(workspace.move_layer))
        self._tree.layer_detached.connect(edit(workspace.detach_layer))
        self._tree.overrides_cleared.connect(edit(workspace.clear_overrides))
        self._tree.style_chosen.connect(edit(workspace.apply_style))
        self._tree.styles_requested.connect(lambda: StylesDialog(self, workspace).exec())
        self._tree.settings_requested.connect(self._edit_node)
        self._tree.itemSelectionChanged.connect(self._on_selection_changed)
        self._tree.itemDoubleClicked.connect(lambda: QTimer.singleShot(0, self._edit))

        self._edit_button = make_button("✏️ Редагувати", self._edit)
        self._delete_button = make_button("❌ Видалити", self._delete)
        self.buttons = QHBoxLayout()
        self.buttons.addWidget(make_button("📦 Шаблон…" if background else "📦 Додати", self._add))
        self.buttons.addWidget(self._edit_button)
        self.buttons.addWidget(self._delete_button)

        self._warning = QLabel()
        self._warning.setWordWrap(True)
        self._restore_button = make_button(
            "🎨 Виправити",
            lambda: workspace.restore_styles([styled.ref for styled in self._deviating()]),
            tooltip="Повернути об'єктам і шарам зі списку значення їхніх стилів",
        )
        warning_row = QHBoxLayout()
        warning_row.addWidget(self._warning, 1)
        warning_row.addWidget(self._restore_button)

        order = QLabel("Від заднього плану (вгорі) до переднього (внизу):")
        order.setStyleSheet("color: gray; font-style: italic;")

        layout = QVBoxLayout(self)
        layout.addLayout(self.buttons)
        layout.addWidget(
            make_button(
                "✨ Знайти файли за шаблонами",
                edit(workspace.find_layers),
                color="#FF9800",
                text_color="black",
            )
        )
        if not background:
            layout.addWidget(SwitchBar(workspace))
        layout.addLayout(warning_row)
        layout.addWidget(order)
        layout.addWidget(self._tree)
        workspace.changed.connect(self.refresh)

    @property
    def selected_key(self) -> str | None:
        path = self._tree.selected_path()
        if path is None or path.layer is None or self._workspace.animation is None:
            return None
        return self._objects()[path.object].layers[path.layer].key.lower()

    def refresh(self) -> None:
        workspace = self._workspace
        self.setEnabled(workspace.animation is not None)
        self._tree.show_objects(
            workspace.animation_id,
            self._objects(),
            workspace.project.naming_rules,
            workspace.backgrounds if self._is_background else workspace.catalog,
            workspace.project.styles,
            # Зображення фону нерухомі, тож кадрів їм вистачає завжди.
            workspace.animation.frames_count
            if workspace.animation and not self._is_background
            else 0,
        )
        deviating = self._deviating()
        self._warning.setText(f"⚠️ Розходяться зі стилем: {len(deviating)}")
        self._warning.setToolTip(
            "\n".join(
                f"{node_title(styled.node)} («{styled.style.name}»): "
                f"{describe_deviations(styled.deviations)}"
                for styled in deviating
            )
        )
        self._warning.setVisible(bool(deviating))
        self._restore_button.setVisible(bool(deviating))

    def _objects(self) -> tuple[SpriteObject, ...]:
        animation = self._workspace.animation
        return animation.objects_of(self._is_background) if animation else ()

    def _deviating(self) -> list[StyledNode]:
        """Об'єкти й шари цієї вкладки, що розходяться зі своїм стилем."""
        workspace = self._workspace
        if workspace.animation is None:
            return []
        return [
            styled
            for styled in styled_nodes(workspace.project, [workspace.animation_id])
            if styled.deviations and styled.ref.background == self._is_background
        ]

    def _on_selection_changed(self) -> None:
        path = self._tree.selected_path()
        self._edit_button.setEnabled(path is not None)
        self._delete_button.setEnabled(path is not None)
        self.layer_selected.emit(self.selected_key)

    def _add(self) -> None:
        styles = self._workspace.project.styles
        dialog = SpriteObjectDialog(self, styles=styles, background=self._is_background)
        if dialog.exec():
            self._workspace.add_object(dialog.result_object(), background=self._is_background)

    def _edit(self) -> None:
        path = self._tree.selected_path()
        if path is not None:
            self._edit_node(path)

    def _edit_node(self, path: NodePath) -> None:
        """Налаштування об'єкта або, якщо вибрано шар, лише цього шару."""
        obj, where = self._objects()[path.object], {"background": self._is_background}
        styles = self._workspace.project.styles
        if path.layer is None:
            dialog = SpriteObjectDialog(self, obj, styles, **where)
            if dialog.exec():
                self._workspace.replace_object(path.object, dialog.result_object(), **where)
            return
        dialog = LayerDialog(self, obj.layers[path.layer], obj, styles, **where)
        if dialog.exec():
            self._workspace.replace_layer(path, dialog.result_layer(), **where)

    def _delete(self) -> None:
        path = self._tree.selected_path()
        if path is not None:
            self._workspace.remove_node(path, background=self._is_background)
