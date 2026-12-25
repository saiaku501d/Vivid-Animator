"""Повноекранний перегляд з масштабуванням."""

from __future__ import annotations

from PyQt6.QtGui import QPainter, QPixmap, QWheelEvent
from PyQt6.QtWidgets import (
    QDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QVBoxLayout,
    QWidget,
)

_ZOOM_STEP = 1.25


class ZoomableView(QGraphicsView):
    def __init__(self) -> None:
        super().__init__()
        scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        scene.addItem(self._pixmap_item)
        self.setScene(scene)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # Без згладжування, щоб піксель-арт лишався чітким.
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._pixmap_item.setPixmap(pixmap)
        self.setSceneRect(self._pixmap_item.boundingRect())

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = _ZOOM_STEP if event.angleDelta().y() > 0 else 1 / _ZOOM_STEP
        self.scale(factor, factor)


class FullscreenPreview(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Повноекранний перегляд (Коліщатко - зум, ЛКМ - перетягування)")
        self.resize(1000, 800)
        self._view = ZoomableView()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._view)

    def show_frame(self, pixmap: QPixmap | None) -> None:
        self._view.set_pixmap(pixmap or QPixmap())
