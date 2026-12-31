"""Фонове малювання прев'ю."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QImage

from ..core.model import Animation
from ..core.rendering import NO_HIGHLIGHT, Area, Cancelled, Highlight, ImageCache
from ..core.scene import Scene, render_scene, scene_of
from .background import BackgroundRunner
from .workspace import Workspace

_DEBOUNCE_MS = 30


@dataclass(frozen=True)
class PreviewRequest:
    """Усе, від чого залежить картинка. Рівні запити дають однаковий результат."""

    animation_id: str
    scene: Scene
    frames: Sequence[int]
    highlight: Highlight = NO_HIGHLIGHT


@dataclass(frozen=True)
class PreviewFrame:
    image: QImage | None  # None – на кадрі нічого не видно
    outlined: Sequence[Area]  # межі шару `highlight.outlined`; порожньо – на кадрі його немає


def preview_request(
    workspace: Workspace, animation: Animation, highlight: Highlight = NO_HIGHLIGHT
) -> PreviewRequest | None:
    """`animation` – вибрана анімація, можливо, з іще не збереженими змінами.

    None – файли гри ще не прочитано або їх немає.
    """
    if workspace.catalog is None:
        return None
    return PreviewRequest(
        animation_id=workspace.animation_id,
        scene=scene_of(
            animation,
            workspace.catalog,
            workspace.backgrounds,
            alignment=workspace.version.alignment,
            trimming=workspace.session.trimming,
        ),
        frames=(animation.target_frame,)
        if animation.single_frame
        else range(animation.frames_count),
        highlight=highlight,
    )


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

    def independent(self) -> PreviewService:
        """Ще одне прев'ю з тими самими зображеннями в пам'яті, що не заважає цьому."""
        return PreviewService(self._runner, self._cache)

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
            outlined: list[list[Area]] = [[] for _ in request.frames]
            images = render_scene(
                request.scene,
                request.frames,
                self._cache,
                highlight=request.highlight,
                on_outlined=lambda index, area: outlined[index].append(area),
                is_cancelled=cancel.is_set,
                on_warning=warnings.append,
            )
            return [
                PreviewFrame(_to_qimage(image) if image else None, areas)
                for image, areas in zip(images, outlined, strict=True)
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
