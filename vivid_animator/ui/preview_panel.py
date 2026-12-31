"""Живе прев'ю вибраної анімації."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.rendering import NO_HIGHLIGHT, Highlight
from ..services.preview import PreviewService, preview_request
from ..services.workspace import Workspace
from .fullscreen import FullscreenPreview
from .helpers import make_button
from .player import Player

_PREVIEW_SIZE = 350


class PreviewPanel(QWidget):
    # Розмір намальованих кадрів без збільшення (None – показати нічого) та їхня кількість.
    frames_changed = pyqtSignal(object, int)

    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        self._selected_key: str | None = None
        self._selected_in_background = False
        self._shown_animation: str | None = None
        self._player = Player(preview, _PREVIEW_SIZE)
        self._player.drawn.connect(self._on_drawn)
        self._player.frame_shown.connect(self._on_frame_shown)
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addLayout(highlight_row)
        layout.addWidget(self._player, 1)
        workspace.changed.connect(self.refresh)

    def set_selected_layer(self, key: str | None, in_background: bool) -> None:
        self._selected_key = key
        self._selected_in_background = in_background
        self.refresh()

    def refresh(self) -> None:
        workspace = self._workspace
        if workspace.animation is None:
            self._clear("Оберіть анімацію")
            return
        request = preview_request(workspace, workspace.animation, self._current_highlight())
        if request is None:
            self._clear("Індексація файлів…" if workspace.is_scanning else "Немає файлів гри")
            return
        if workspace.animation_id != self._shown_animation:
            self._clear("Малюю…")
            self._shown_animation = workspace.animation_id
        self._player.play(request, workspace.animation.duration_ms)

    def _current_highlight(self) -> Highlight:
        key = self._selected_key
        if key is None or not self._highlight.isChecked():
            return NO_HIGHLIGHT
        return Highlight(frozenset({key}), key, self._selected_in_background)

    def _clear(self, text: str) -> None:
        self._player.clear_frames(text)
        self._shown_animation = None
        self._counter.clear()
        self._appearance.clear()
        self._open_fullscreen.setEnabled(False)
        self.frames_changed.emit(None, 0)

    def _on_drawn(self) -> None:
        self._appearance.setText(self._player.appearance)
        self._open_fullscreen.setEnabled(self._player.has_picture)
        if not self._player.has_picture:
            self._counter.clear()
        self.frames_changed.emit(self._player.frame_size, len(self._player.frames))

    def _on_frame_shown(self) -> None:
        animation = self._workspace.animation
        paused = " (Пауза)" if animation.single_frame else ""
        self._counter.setText(f"Кадр: {self._player.number} / {animation.frames_count - 1}{paused}")
        if self._fullscreen.isVisible():
            self._fullscreen.show_frame(*self._player.current)

    def _show_fullscreen(self) -> None:
        self._fullscreen.showMaximized()
        self._fullscreen.show_frame(*self._player.current)
