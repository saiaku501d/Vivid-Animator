"""Фонове малювання прев'ю."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QImage

from ..core.rendering import Area, Cancelled, ImageCache
from ..core.scene import Scene, render_scene
from .background import BackgroundRunner

_DEBOUNCE_MS = 30


@dataclass(frozen=True)
class PreviewRequest:
    """Усе, від чого залежить картинка. Рівні запити дають однаковий результат."""

    animation_id: str
    scene: Scene
    frames: Sequence[int]
    highlight_key: str | None = None
    highlight_background: bool = False


@dataclass(frozen=True)
class PreviewFrame:
    image: QImage | None  # None – на кадрі нічого не видно
    highlighted: Sequence[Area]  # межі виділеного шару; порожньо – на цьому кадрі його немає


class PreviewService(QObject):
    """Малює останній запит; попередній, якщо ще не готовий, скасовує."""

    ready = pyqtSignal(object, object)  # PreviewRequest, list[PreviewFrame]
    message = pyqtSignal(str)

    def __init__(self, runner: BackgroundRunner, cache: ImageCache, parent: QObject | None = None):
        super().__init__(parent)
        self._runner = runner
        self._cache = cache
        self._request: PreviewRequest | None = None
        self._cancel = threading.Event()
        # Коли швидко крутять лічильник, малюється лише останнє значення.
        self._debounce = QTimer(self, singleShot=True, interval=_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._start)

    def request(self, request: PreviewRequest | None) -> None:
        """None – прев'ю більше не потрібне."""
        if request == self._request:
            return
        self.cancel()
        self._request = request
        if request is not None:
            self._debounce.start()

    def cancel(self) -> None:
        self._cancel.set()
        self._debounce.stop()
        self._request = None

    def _start(self) -> None:
        request = self._request
        cancel = self._cancel = threading.Event()
        warnings: list[str] = []

        def work() -> list[PreviewFrame]:
            highlighted: list[list[Area]] = [[] for _ in request.frames]
            images = render_scene(
                request.scene,
                request.frames,
                self._cache,
                highlight_key=request.highlight_key,
                highlight_background=request.highlight_background,
                on_highlighted=lambda index, area: highlighted[index].append(area),
                is_cancelled=cancel.is_set,
                on_warning=warnings.append,
            )
            return [
                PreviewFrame(_to_qimage(image) if image else None, areas)
                for image, areas in zip(images, highlighted, strict=True)
            ]

        def done(frames: list[PreviewFrame]) -> None:
            if not cancel.is_set():
                for warning in warnings:
                    self.message.emit(warning)
                self.ready.emit(request, frames)

        def failed(error: BaseException) -> None:
            if not cancel.is_set() and not isinstance(error, Cancelled):
                self.message.emit(f"🛑 Критична помилка прев'ю: {error}")

        self._runner.submit(work, done, failed)


def _to_qimage(image: Image.Image) -> QImage:
    data = image.tobytes()
    view = QImage(data, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888)
    return view.copy()  # копія, бо `data` живе лише до кінця функції
