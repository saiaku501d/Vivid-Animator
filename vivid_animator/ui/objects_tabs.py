"""Вкладки з шарами анімації та її фоном."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QTabWidget

from ..core.model import NO_BACKGROUND
from ..services.workspace import Workspace
from .background_panel import BackgroundPanel
from .layers_panel import LayersPanel


class ObjectsTabs(QTabWidget):
    layer_selected = pyqtSignal(object, bool)  # ключ шару або None, чи це шар фону

    def __init__(self, workspace: Workspace):
        super().__init__()
        self._workspace = workspace
        background = BackgroundPanel(workspace)
        self._panels = (LayersPanel(workspace), background.layers)
        self.addTab(self._panels[0], "📦 Об'єкти та шари")
        self.addTab(background, "")
        for panel in self._panels:
            panel.layer_selected.connect(self._on_layer_selected)
        self.currentChanged.connect(self._on_layer_selected)
        workspace.changed.connect(self.refresh)

    def refresh(self) -> None:
        animation = self._workspace.animation
        background = animation.background if animation else NO_BACKGROUND
        state = "" if background.is_empty else " (є)" if background.enabled else " (вимкнено)"
        self.setTabText(1, f"🖼️ Фон{state}")

    def _on_layer_selected(self) -> None:
        """Важить лише вибір на відкритій вкладці."""
        index = self.currentIndex()
        self.layer_selected.emit(self._panels[index].selected_key, index == 1)
