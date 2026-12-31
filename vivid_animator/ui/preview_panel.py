"""Живе прев'ю вибраної анімації."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.scene import scene_of
from ..services.preview import PreviewRequest, PreviewService
from ..services.workspace import Workspace
from .fullscreen import FullscreenPreview
from .helpers import make_button

_PREVIEW_SIZE = 350


class PreviewPanel(QWidget):
    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        self._preview = preview
        self._selected_key: str | None = None
        self._selected_in_background = False
        self._shown_animation: str | None = None
        self._frames: list[QPixmap | None] = []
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

        self._highlight = QCheckBox("🔍 Підсвічувати вибраний шар червоним")
        self._highlight.setStyleSheet("font-weight: bold; color: #D32F2F;")
        self._highlight.setChecked(True)
        self._highlight.toggled.connect(lambda: self.refresh())

        self._picture = QLabel()
        self._picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._picture.setMinimumSize(_PREVIEW_SIZE, _PREVIEW_SIZE)
        self._picture.setStyleSheet("background-color: #333; color: white; border: 1px solid #555;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self._highlight)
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
        if any(self._frames):
            self._update_counter()  # на розмір впливає й збільшення, а кадри від нього не залежать

    def _clear(self, text: str) -> None:
        self._preview.cancel()
        self._playback.stop()
        self._shown_animation = None
        self._frames = []
        self._index = 0
        self._counter.clear()
        self._picture.setText(text)
        self._open_fullscreen.setEnabled(False)

    def _on_ready(self, request: PreviewRequest, images: list[QImage | None]) -> None:
        self._frames = [QPixmap.fromImage(image) if image else None for image in images]
        self._frame_numbers = request.frames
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

    def _show_next(self) -> None:
        self._index = (self._index + 1) % len(self._frames)
        self._show_current()

    def _update_counter(self) -> None:
        """Номер кадру й розмір, який матиме збережений файл."""
        animation = self._workspace.animation
        paused = " (Пауза)" if animation.single_frame else ""
        size = next(pixmap.size() for pixmap in self._frames if pixmap)
        size *= self._workspace.session.export_scale
        self._counter.setText(
            f"Кадр: {self._frame_numbers[self._index]} / {animation.frames_count - 1}{paused}"
            f"   {size.width()}×{size.height()}"
        )

    def _show_current(self) -> None:
        self._update_counter()
        number = self._frame_numbers[self._index]
        pixmap = self._frames[self._index]
        if pixmap:
            self._picture.setPixmap(
                pixmap.scaled(_PREVIEW_SIZE, _PREVIEW_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
            )
        else:
            self._picture.setText(f"Кадр {number} порожній")
        if self._fullscreen.isVisible():
            self._fullscreen.show_frame(pixmap)

    def _show_fullscreen(self) -> None:
        self._fullscreen.showMaximized()
        self._fullscreen.show_frame(self._frames[self._index])
