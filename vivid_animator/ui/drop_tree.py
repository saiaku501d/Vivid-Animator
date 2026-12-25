"""Дерево, у якому перетягування не рухає рядки саме, а лише повідомляє про намір.

Правку робить `Workspace`, а дерево перебудовується вже з нового стану.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum, auto

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem


class Where(Enum):
    """Куди відносно рядка під курсором показує мітка перетягування."""

    ABOVE = auto()
    BELOW = auto()
    ON = auto()
    EMPTY_SPACE = auto()


_WHERE = {
    QAbstractItemView.DropIndicatorPosition.AboveItem: Where.ABOVE,
    QAbstractItemView.DropIndicatorPosition.BelowItem: Where.BELOW,
    QAbstractItemView.DropIndicatorPosition.OnItem: Where.ON,
    QAbstractItemView.DropIndicatorPosition.OnViewport: Where.EMPTY_SPACE,
}


class DropTree(QTreeWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def plan_drop(self, item: QTreeWidgetItem | None, where: Where) -> Callable[[], None] | None:
        """Що зробити, якщо кинути вибране на `item`. None – сюди не можна."""
        raise NotImplementedError

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        super().dragMoveEvent(event)
        if self._plan(event) is None:
            event.ignore()
        else:
            event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        action = self._plan(event)
        # IgnoreAction – щоб Qt не видалив перетягнуті рядки самостійно.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if action is not None:
            QTimer.singleShot(0, action)

    def _plan(self, event: QDropEvent) -> Callable[[], None] | None:
        if event.source() is not self:
            return None
        item = self.itemAt(event.position().toPoint())
        where = _WHERE[self.dropIndicatorPosition()] if item else Where.EMPTY_SPACE
        return self.plan_drop(item, where)
