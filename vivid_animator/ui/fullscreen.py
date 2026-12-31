"""Повноекранний перегляд з масштабуванням."""

from __future__ import annotations

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainter, QPixmap, QWheelEvent
from PyQt6.QtWidgets import (
    QDialog,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QVBoxLayout,
    QWidget,
)

from .outline import Outline, draw_outline

_ZOOM_STEP = 1.25


class ZoomableView(QGraphicsView):
    def __init__(self) -> None:
        super().__init__()
        scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        scene.addItem(self._pixmap_item)
        self.setScene(scene)
        self._outline = Outline()
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # Без згладжування, щоб піксель-арт лишався чітким.
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

    def show_frame(self, pixmap: QPixmap, outline: Outline) -> None:
        self._outline = outline
        self._pixmap_item.setPixmap(pixmap)
        self.setSceneRect(self._pixmap_item.boundingRect())
        self.viewport().update()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        frame = self.mapFromScene(self._pixmap_item.boundingRect()).boundingRect()
        painter.save()
        painter.resetTransform()  # рамка має сталу товщину за будь-якого масштабу
        draw_outline(painter, self._outline, QRectF(frame), self.transform().m11())
        painter.restore()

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

    def show_frame(self, pixmap: QPixmap | None, outline: Outline) -> None:
        self._view.show_frame(pixmap or QPixmap(), outline if pixmap else Outline())
