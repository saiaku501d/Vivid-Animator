"""Прев'ю праворуч у діалозі: анімація такою, якою її зробить зміна в цьому вікні.

Діалог про прев'ю не знає: він лише повідомляє сигналом `changed`, що щось змінено, а що
саме показати, вирішує той, хто його відкриває.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.model import Animation
from ..core.rendering import NO_HIGHLIGHT, Highlight
from ..services.preview import PreviewService, preview_request
from ..services.workspace import Workspace
from .player import Player

_SIDE = 320
_DELAY_MS = 80  # поки набирають текст, перемальовувати після кожної літери зайве


def main_column(dialog: QDialog) -> QVBoxLayout:
    """Місце для вмісту вікна, праворуч від якого може стати прев'ю."""
    row = QHBoxLayout(dialog)
    column = QVBoxLayout()
    row.addLayout(column, 1)
    return column


class DialogPreview(QWidget):
    def __init__(
        self, workspace: Workspace, preview: PreviewService, option: str, *, checked: bool = False
    ):
        """`option` – підпис галочки, зміст якої залежить від призначення вікна."""
        super().__init__()
        self._workspace = workspace
        self._player = Player(preview.independent(), _SIDE)
        self._player.drawn.connect(self._show_note)
        self._player.frame_shown.connect(self._show_number)
        self._counter = QLabel()
        self._counter.setStyleSheet("color: gray;")
        self.option = QCheckBox(option)
        self.option.setChecked(checked)
        self._note = QLabel()
        self._note.setWordWrap(True)
        self._text = ""

        header = QHBoxLayout()
        header.addWidget(QLabel("<b>Як це виглядатиме:</b>"))
        header.addStretch()
        header.addWidget(self._counter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self._player)
        layout.addWidget(self.option)
        layout.addWidget(self._note)
        layout.addStretch()

    def show_animation(
        self, animation: Animation, highlight: Highlight = NO_HIGHLIGHT, note: str = ""
    ) -> None:
        self._text = note
        self._show_note()
        request = preview_request(self._workspace, animation, highlight)
        if request is None:
            self._player.clear_frames("Немає файлів гри")
        else:
            self._player.play(request, animation.duration_ms)

    def stop(self) -> None:
        self._player.clear_frames()

    def _show_note(self) -> None:
        appearance = self._player.appearance
        lines = [self._text, f"Обведений шар: {appearance}." if appearance else ""]
        self._note.setText("\n".join(line for line in lines if line))

    def _show_number(self) -> None:
        self._counter.setText(f"Кадр: {self._player.number}")


def attach_preview(dialog: QDialog, preview: DialogPreview, show: Callable[[], None]) -> None:
    """Додає прев'ю до вікна, створеного з `main_column`.

    `show` показує в ньому поточний стан вікна; викликається після кожної зміни.
    """
    delay = QTimer(dialog, singleShot=True, interval=_DELAY_MS)
    delay.timeout.connect(show)
    dialog.changed.connect(delay.start)
    dialog.finished.connect(delay.stop)
    dialog.finished.connect(preview.stop)
    preview.option.toggled.connect(show)
    dialog.layout().addWidget(preview)
    show()
