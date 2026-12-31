"""Програвач анімації: спільний для прев'ю в головному вікні та в діалогах."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import chain

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtWidgets import QLabel

from ..core.rendering import Area
from ..services.preview import PreviewFrame, PreviewRequest, PreviewService
from .outline import Outline, draw_outline
from .setting_text import describe_numbers


class Player(QLabel):
    """Показує по черзі кадри, намальовані `PreviewService`."""

    drawn = pyqtSignal()  # намальовано всі кадри нового запиту
    frame_shown = pyqtSignal()

    def __init__(self, preview: PreviewService, side: int):
        """`side` – найбільша сторона картинки на екрані."""
        super().__init__()
        self._preview = preview
        self._side = side
        self._playback = QTimer(self)
        self._playback.timeout.connect(self._show_next)
        self.frames: list[QPixmap | None] = []
        self.outlines: list[Outline] = []
        self.appearance = ""  # коли видно обведений шар
        self._numbers: Sequence[int] = ()
        self._index = 0
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(side, side)
        self.setStyleSheet("background-color: #333; color: white; border: 1px solid #555;")
        preview.ready.connect(self._on_ready)

    @property
    def has_picture(self) -> bool:
        return any(self.frames)

    @property
    def frame_size(self) -> QSize | None:
        """Справжній розмір кадрів; None – показати нічого."""
        return next((pixmap.size() for pixmap in self.frames if pixmap), None)

    @property
    def number(self) -> int:
        """Номер показаного кадру в анімації."""
        return self._numbers[self._index]

    @property
    def current(self) -> tuple[QPixmap | None, Outline]:
        return self.frames[self._index], self.outlines[self._index]

    def play(self, request: PreviewRequest, duration_ms: int) -> None:
        """Доки нові кадри малюються, на екрані лишаються попередні."""
        self._playback.setInterval(duration_ms)
        self._preview.request(request)

    def clear_frames(self, text: str = "") -> None:
        self._preview.cancel()
        self._playback.stop()
        self.frames, self.outlines, self.appearance = [], [], ""
        self._index = 0
        self.setText(text)

    def _on_ready(self, request: PreviewRequest, frames: list[PreviewFrame]) -> None:
        self.frames = [QPixmap.fromImage(frame.image) if frame.image else None for frame in frames]
        self.outlines = make_outlines([frame.outlined for frame in frames], self.frame_size)
        self.appearance = describe_appearance(request, self.outlines)
        self._numbers = request.frames
        self._index %= len(self.frames)
        if not self.has_picture or len(self.frames) == 1:
            self._playback.stop()
        elif not self._playback.isActive():
            self._playback.start()
        self.drawn.emit()
        if self.has_picture:
            self.show_frame(self._index)
        else:
            self.setText("Порожньо або кадри приховані.")

    def _show_next(self) -> None:
        self.show_frame((self._index + 1) % len(self.frames))

    def show_frame(self, index: int) -> None:
        self._index = index
        pixmap, outline = self.current
        if pixmap:
            picture = pixmap.scaled(self._side, self._side, Qt.AspectRatioMode.KeepAspectRatio)
            painter = QPainter(picture)
            scale = picture.width() / pixmap.width()
            draw_outline(painter, outline, QRectF(picture.rect()), scale)
            painter.end()
            self.setPixmap(picture)
        else:
            self.setText(f"Кадр {self.number} порожній")
        self.frame_shown.emit()


def describe_appearance(request: PreviewRequest, outlines: Sequence[Outline]) -> str:
    """На яких кадрах видно обведений шар."""
    highlight, scene = request.highlight, request.scene
    if highlight.outlined is None:
        return ""
    source = scene.backdrop if highlight.background else scene
    if source is None or highlight.outlined not in {layer.key for layer in source.layers}:
        return "приховано"
    numbers = [
        number
        for number, outline in zip(request.frames, outlines, strict=True)
        if outline.areas and outline.present
    ]
    if not numbers:
        return "не видно на цьому кадрі" if len(request.frames) == 1 else "не видно ніде"
    if len(numbers) == len(request.frames):
        return "" if len(numbers) == 1 else "на всіх кадрах"
    return f"на кадрах {describe_numbers(numbers)}"


def make_outlines(found: Sequence[Sequence[Area]], size: QSize | None) -> list[Outline]:
    """Рамка для кожного кадру. `found` – межі обведеного шару на кадрах розміру `size`."""
    if size is None:
        return [Outline() for _ in found]
    frame = QRectF(0, 0, size.width(), size.height())
    visible = [
        [
            rect
            for left, top, right, bottom in areas
            if not (rect := QRectF(left, top, right - left, bottom - top) & frame).isEmpty()
        ]
        for areas in found
    ]
    everywhere = QRectF()
    for rect in chain.from_iterable(visible):
        everywhere |= rect
    elsewhere = Outline(() if everywhere.isEmpty() else (everywhere,), present=False)
    return [Outline(areas) if areas else elsewhere for areas in visible]
