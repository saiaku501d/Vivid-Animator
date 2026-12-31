"""Кнопки-перемикачі: ховають і показують шари анімації за переліком назв."""

from __future__ import annotations

from functools import partial

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QHBoxLayout, QToolBar, QWidget

from ..core.model import LayerSwitch
from ..core.switches import any_enabled, switched_layers
from ..services.workspace import Workspace
from .dialogs.switches import SwitchesDialog
from .helpers import make_button

_MAX_LISTED = 20


class SwitchBar(QWidget):
    def __init__(self, workspace: Workspace):
        super().__init__()
        self._workspace = workspace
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
            action.setToolTip(f"В анімації немає шарів: {', '.join(switch.patterns)}")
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
        animation = workspace.animation
        keys = [layer.key for obj in animation.objects for layer in obj.layers]
        dialog = SwitchesDialog(self, workspace.project.switches, keys, workspace.naming)
        if dialog.exec():
            workspace.set_switches(dialog.switches())
