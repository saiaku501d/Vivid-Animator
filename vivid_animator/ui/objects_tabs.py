"""Вкладки з шарами анімації та її фоном."""

from __future__ import annotations

from functools import partial

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QTabWidget

from ..core.model import NO_BACKGROUND
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .background_panel import BackgroundPanel
from .layers_panel import LayersPanel


class ObjectsTabs(QTabWidget):
    layer_selected = pyqtSignal(object, bool)  # ключ шару або None, чи це шар фону

    def __init__(self, workspace: Workspace, preview: PreviewService):
        super().__init__()
        self._workspace = workspace
        background = BackgroundPanel(workspace, preview)
        self._panels = (LayersPanel(workspace, preview), background.layers)
        self.addTab(self._panels[0], "📦 Об'єкти та шари")
        self.addTab(background, "")
        for index, panel in enumerate(self._panels):
            panel.layer_selected.connect(partial(self._on_layer_selected, index))
        self.currentChanged.connect(self._emit_selected)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        animation = self._workspace.animation
        background = animation.background if animation else NO_BACKGROUND
        state = "" if background.is_empty else " (є)" if background.enabled else " (вимкнено)"
        self.setTabText(1, f"🖼️ Фон{state}")

    def _on_layer_selected(self, index: int, _key: str | None) -> None:
        """Важить лише вибір на відкритій вкладці.

        Вкладки оновлюються по черзі, тож на сигнал закритої відкрита ще може показувати
        попередню анімацію.
        """
        if index == self.currentIndex():
            self._emit_selected(index)

    def _emit_selected(self, index: int) -> None:
        self.layer_selected.emit(self._panels[index].selected_key, index == 1)
