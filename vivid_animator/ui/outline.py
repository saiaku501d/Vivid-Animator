"""Рамка довкола вибраного шару поверх готового кадру."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen

_COLOR, _CONTOUR = QColor("#FF1744"), QColor("#FFFFFF")
_LINE_WIDTH = 2
_PADDING = 3  # щоб лінія не закривала самого малюнка
_SMALLEST_SIDE = 24  # навіть довкола одного пікселя рамку має бути добре видно


@dataclass(frozen=True)
class Outline:
    """Межі шару в пікселях кадру."""

    areas: Sequence[QRectF] = ()
    # Чи є шар саме на цьому кадрі. Якщо ні, межі показують, де він з'являється на інших.
    present: bool = True


def draw_outline(painter: QPainter, outline: Outline, frame: QRectF, scale: float) -> None:
    """`frame` – де на екрані намальовано кадр, `scale` – у скільки разів його збільшено.

    Товщина лінії від масштабу не залежить.
    """
    painter.setBrush(Qt.BrushStyle.NoBrush)
    line = Qt.PenStyle.SolidLine if outline.present else Qt.PenStyle.DashLine
    # Світлий контур відділяє червону лінію від червоного ж малюнка.
    contour = QPen(_CONTOUR, _LINE_WIDTH + 2)
    for area in outline.areas:
        rect = _rect_on_screen(area, frame, scale)
        for pen in (contour, QPen(_COLOR, _LINE_WIDTH, line)):
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawRect(rect)


def _rect_on_screen(area: QRectF, frame: QRectF, scale: float) -> QRectF:
    left, right = _span(area.left(), area.right(), scale, frame.left(), frame.right())
    top, bottom = _span(area.top(), area.bottom(), scale, frame.top(), frame.bottom())
    return QRectF(left, top, right - left, bottom - top)


def _span(
    start: float, end: float, scale: float, frame_start: float, frame_end: float
) -> tuple[float, float]:
    """Два протилежні боки рамки.

    Вони лишаються всередині кадру: інакше біля краю одного з них не було б видно.
    """
    margin = max(_PADDING, (_SMALLEST_SIDE - (end - start) * scale) / 2)
    lowest, highest = frame_start + _LINE_WIDTH, frame_end - _LINE_WIDTH
    first = max(lowest, frame_start + start * scale - margin)
    last = min(highest, frame_start + end * scale + margin)
    first = max(lowest, min(first, last - _SMALLEST_SIDE))
    return first, min(highest, max(last, first + _SMALLEST_SIDE))
