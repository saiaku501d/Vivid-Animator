"""Живе прев'ю вибраної анімації."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import chain

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.rendering import Area
from ..core.scene import scene_of
from ..services.preview import PreviewFrame, PreviewRequest, PreviewService
from ..services.workspace import Workspace
from .fullscreen import FullscreenPreview
from .helpers import make_button
from .outline import Outline, draw_outline

_PREVIEW_SIZE = 350


class PreviewPanel(QWidget):
    # Розмір намальованих кадрів без збільшення (None – показати нічого) та їхня кількість.
    frames_changed = pyqtSignal(object, int)

    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        self._preview = preview
        self._selected_key: str | None = None
        self._selected_in_background = False
        self._shown_animation: str | None = None
        self._frames: list[QPixmap | None] = []
        self._outlines: list[Outline] = []
        self._frame_numbers: Sequence[int] = ()
        self._index = 0
        self._playback = QTimer(self)
        self._playback.timeout.connect(self._show_next)
        self._fullscreen = FullscreenPreview(self)

        self._counter = QLabel()
        self._counter.setStyleSheet("color: #4CAF50; font-weight: bold; padding-left: 15px;")
        self._open_fullscreen = make_button("🔲 На весь екран", self._show_fullscreen)
        header = QHBoxLayout()
        header.addWidget(QLabel("<b>Попередній перегляд (Live):</b>"))
        header.addWidget(self._counter)
        header.addStretch()
        header.addWidget(self._open_fullscreen)

        self._highlight = QCheckBox("🔍 Виділяти вибраний шар")
        self._highlight.setToolTip(
            "Червона рамка довкола непорожніх пікселів шару: її видно, навіть якщо сам шар\n"
            "крихітний, майже прозорий або закритий іншими. Пунктирна – на цьому кадрі шару\n"
            "немає, а рамка показує, де він з'являється на інших."
        )
        self._highlight.setStyleSheet("font-weight: bold; color: #D32F2F;")
        self._highlight.setChecked(True)
        self._highlight.toggled.connect(lambda: self.refresh())
        self._appearance = QLabel()
        highlight_row = QHBoxLayout()
        highlight_row.addWidget(self._highlight)
        highlight_row.addWidget(self._appearance, 1)

        self._picture = QLabel()
        self._picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._picture.setMinimumSize(_PREVIEW_SIZE, _PREVIEW_SIZE)
        self._picture.setStyleSheet("background-color: #333; color: white; border: 1px solid #555;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addLayout(highlight_row)
        layout.addWidget(self._picture, 1)

        workspace.changed.connect(self.refresh)
        preview.ready.connect(self._on_ready)

    def set_selected_layer(self, key: str | None, in_background: bool) -> None:
        self._selected_key = key
        self._selected_in_background = in_background
        self.refresh()

    def refresh(self) -> None:
        workspace = self._workspace
        animation, catalog = workspace.animation, workspace.catalog
        if animation is None:
            self._clear("Оберіть анімацію")
            return
        if catalog is None:
            self._clear("Індексація файлів…" if workspace.is_scanning else "Немає файлів гри")
            return

        if workspace.animation_id != self._shown_animation:
            self._clear("Малюю…")
            self._shown_animation = workspace.animation_id
        self._playback.setInterval(animation.duration_ms)
        self._preview.request(
            PreviewRequest(
                animation_id=workspace.animation_id,
                scene=scene_of(
                    animation,
                    catalog,
                    workspace.backgrounds,
                    alignment=workspace.version.alignment,
                    trimming=workspace.session.trimming,
                ),
                frames=(animation.target_frame,)
                if animation.single_frame
                else range(animation.frames_count),
                highlight_key=self._selected_key if self._highlight.isChecked() else None,
                highlight_background=self._selected_in_background,
            )
        )

    def _clear(self, text: str) -> None:
        self._preview.cancel()
        self._playback.stop()
        self._shown_animation = None
        self._frames = []
        self._outlines = []
        self._index = 0
        self._counter.clear()
        self._appearance.clear()
        self._picture.setText(text)
        self._open_fullscreen.setEnabled(False)
        self.frames_changed.emit(None, 0)

    def _on_ready(self, request: PreviewRequest, frames: list[PreviewFrame]) -> None:
        self._frames = [QPixmap.fromImage(frame.image) if frame.image else None for frame in frames]
        self._frame_numbers = request.frames
        size = next((pixmap.size() for pixmap in self._frames if pixmap), None)
        self._outlines = make_outlines([frame.highlighted for frame in frames], size)
        self._appearance.setText(self._describe_appearance(request))
        self._index %= len(self._frames)
        has_picture = any(self._frames)
        self._open_fullscreen.setEnabled(has_picture)
        if has_picture and len(self._frames) > 1:
            if not self._playback.isActive():
                self._playback.start()
        else:
            self._playback.stop()
        if has_picture:
            self._show_current()
        else:
            self._counter.clear()
            self._picture.setText("Порожньо або кадри приховані.")
        self.frames_changed.emit(size, len(self._frames))

    def _describe_appearance(self, request: PreviewRequest) -> str:
        """Коли видно виділений шар."""
        if request.highlight_key is None:
            return ""
        scene = request.scene
        source = scene.backdrop if request.highlight_background else scene
        if source is None or request.highlight_key not in {layer.key for layer in source.layers}:
            return "приховано"
        numbers = [
            number
            for number, outline in zip(request.frames, self._outlines, strict=True)
            if outline.areas and outline.present
        ]
        if not numbers:
            return "не видно на цьому кадрі" if len(request.frames) == 1 else "не видно ніде"
        if len(numbers) == len(request.frames):
            return "" if len(numbers) == 1 else "на всіх кадрах"
        return f"на кадрах {describe_numbers(numbers)}"

    def _show_next(self) -> None:
        self._index = (self._index + 1) % len(self._frames)
        self._show_current()

    def _show_current(self) -> None:
        number = self._frame_numbers[self._index]
        animation = self._workspace.animation
        paused = " (Пауза)" if animation.single_frame else ""
        self._counter.setText(f"Кадр: {number} / {animation.frames_count - 1}{paused}")

        pixmap = self._frames[self._index]
        outline = self._outlines[self._index]
        if pixmap:
            picture = pixmap.scaled(
                _PREVIEW_SIZE, _PREVIEW_SIZE, Qt.AspectRatioMode.KeepAspectRatio
            )
            painter = QPainter(picture)
            scale = picture.width() / pixmap.width()
            draw_outline(painter, outline, QRectF(picture.rect()), scale)
            painter.end()
            self._picture.setPixmap(picture)
        else:
            self._picture.setText(f"Кадр {number} порожній")
        if self._fullscreen.isVisible():
            self._fullscreen.show_frame(pixmap, outline)

    def _show_fullscreen(self) -> None:
        self._fullscreen.showMaximized()
        self._fullscreen.show_frame(self._frames[self._index], self._outlines[self._index])


def make_outlines(found: Sequence[Sequence[Area]], size: QSize | None) -> list[Outline]:
    """Рамка для кожного кадру. `found` – межі виділеного шару на кадрах розміру `size`."""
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


def describe_numbers(numbers: Sequence[int], most: int = 3) -> str:
    """[0, 3, 4, 5] → «0, 3–5». Проміжки понад `most` замінює «…»."""
    ranges: list[list[int]] = []
    for number in numbers:
        if ranges and ranges[-1][1] == number - 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    texts = [str(first) if first == last else f"{first}–{last}" for first, last in ranges]
    return ", ".join(texts[:most]) + ("…" if len(texts) > most else "")
