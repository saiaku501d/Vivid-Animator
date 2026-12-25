"""Головне вікно: розставляє панелі й закриває програму."""

from __future__ import annotations

from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QHBoxLayout, QMainWindow, QTextEdit, QVBoxLayout, QWidget

from ..services.export import ExportService
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .animation_settings import AnimationSettingsPanel
from .animations_panel import AnimationsPanel
from .edit_menu import EditMenu
from .export_bar import ExportBar
from .helpers import confirm
from .layers_panel import LayersPanel
from .preview_panel import PreviewPanel
from .version_bar import VersionBar


class MainWindow(QMainWindow):
    def __init__(self, workspace: Workspace, preview: PreviewService, exporter: ExportService):
        super().__init__()
        self._workspace = workspace
        self._preview = preview
        self._exporter = exporter
        self.setWindowTitle("Менеджер Анімацій (Сортування та Експорт)")
        self.resize(1300, 800)

        self.menuBar().addMenu(EditMenu(workspace, self))

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        for source in (workspace, preview, exporter):
            source.message.connect(self._log.append)

        layers = LayersPanel(workspace)
        preview_panel = PreviewPanel(workspace, preview)
        layers.layer_selected.connect(preview_panel.set_selected_layer)

        center = QVBoxLayout()
        center.addWidget(VersionBar(workspace))
        center.addWidget(AnimationSettingsPanel(workspace))
        center.addWidget(layers, 1)

        right = QVBoxLayout()
        right.addWidget(preview_panel, 1)
        right.addWidget(ExportBar(workspace, exporter))
        right.addWidget(self._log, 1)

        root = QWidget()
        columns = QHBoxLayout(root)
        columns.addWidget(AnimationsPanel(workspace, exporter), 1)
        columns.addLayout(center, 2)
        columns.addLayout(right, 2)
        self.setCentralWidget(root)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Поле, у якому ще набирають число, застосовує його, коли втрачає фокус.
        focused = self.focusWidget()
        if focused is not None:
            focused.clearFocus()
        if self._exporter.is_running and not confirm(self, "Триває експорт. Перервати й вийти?"):
            event.ignore()
            return
        if not self._workspace.save() and not confirm(
            self, "Останні зміни не вдалося зберегти. Усе одно вийти?"
        ):
            event.ignore()
            return
        self._exporter.cancel()
        self._preview.cancel()
        event.accept()
