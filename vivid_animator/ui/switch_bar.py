"""Кнопки-перемикачі: ховають і показують шари анімації за переліком назв."""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QHBoxLayout, QToolBar, QWidget

from ..core.model import LayerSwitch
from ..core.rendering import Highlight
from ..core.switches import any_enabled, set_enabled, switched_layers
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .dialog_preview import DialogPreview, attach_preview
from .dialogs.switches import SwitchesDialog
from .helpers import make_button
from .setting_text import describe_rule

_MAX_LISTED = 20


class SwitchBar(QWidget):
    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        self._preview = preview
        # Кнопки, що не вміщуються, панель сама ховає під «»», тож вікно вони не розширюють.
        self._toolbar = QToolBar()
        self._toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._actions: list[QAction] = []
        self._manage = make_button(
            "",
            self._edit_switches,
            tooltip="Кнопки, що одним натисканням ховають або показують шари з певними назвами",
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._toolbar, 1)
        layout.addWidget(self._manage)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        switches = self._workspace.project.switches
        self._toolbar.setVisible(bool(switches))
        self._manage.setText("⚙️ Змінити…" if switches else "👁️ Перемикачі шарів…")
        # Кнопки не створюються заново: одна з них може саме зараз обробляти натискання.
        while len(self._actions) > len(switches):
            action = self._actions.pop()
            self._toolbar.removeAction(action)
            action.deleteLater()
        while len(self._actions) < len(switches):
            action = self._toolbar.addAction("")
            action.triggered.connect(partial(self._flip, len(self._actions)))
            self._toolbar.widgetForAction(action).setAutoRaise(False)  # з рамкою, як кнопка
            self._actions.append(action)
        for action, switch in zip(self._actions, switches, strict=True):
            self._show_state(action, switch)

    def _show_state(self, action: QAction, switch: LayerSwitch) -> None:
        animation = self._workspace.animation
        objects = animation.objects if animation else ()
        paths = switched_layers(objects, switch, self._workspace.naming)
        visible = any_enabled(objects, paths)
        name = switch.name.replace("&", "&&")
        action.setText(f"{'👁️' if visible or not paths else '🚫'} {name}")
        action.setEnabled(bool(paths))
        if not paths:
            rules = "\n".join(f"• {describe_rule(rule)}" for rule in switch.rules)
            action.setToolTip(f"В анімації немає шарів, назва яких:\n{rules}")
            return
        names = [objects[path.object].layers[path.layer].name for path in paths]
        hidden = len(names) - _MAX_LISTED
        more = [f"…і ще {hidden}"] if hidden > 0 else []
        title = "Приховати шари:" if visible else "Показати шари:"
        action.setToolTip("\n".join([title, *names[:_MAX_LISTED], *more]))

    def _flip(self, index: int, _checked: bool) -> None:
        self._workspace.flip_switch(self._workspace.project.switches[index])

    def _edit_switches(self) -> None:
        workspace = self._workspace
        animation, naming, project = workspace.animation, workspace.naming, workspace.project
        dialog = SwitchesDialog(
            self, project.switches, animation.objects, naming, project.naming_rules
        )
        preview = DialogPreview(workspace, self._preview, "🚫 Показати, як буде без них")

        def show() -> None:
            objects = animation.objects
            paths = switched_layers(objects, dialog.current, naming)
            hide = preview.option.isChecked()
            keys = (objects[path.object].layers[path.layer].key.lower() for path in paths)
            preview.show_animation(
                # Приховані зараз теж показуються, інакше їх не було б видно серед задіяних.
                replace(animation, objects=set_enabled(objects, paths, not hide)),
                Highlight(frozenset(keys), dialog.selected_key),
                "" if hide else "Червоним підфарбовано шари, які перемикає ця кнопка.",
            )

        attach_preview(dialog, preview, show)
        if dialog.exec():
            workspace.set_switches(dialog.switches())
