"""Головне вікно: розставляє панелі й закриває програму."""

from __future__ import annotations

from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QMainWindow, QSplitter, QTextEdit, QVBoxLayout, QWidget

from ..services.export import ExportService
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .animation_settings import AnimationSettingsPanel
from .animations_panel import AnimationsPanel
from .edit_menu import EditMenu
from .export_bar import ExportBar
from .helpers import confirm
from .objects_tabs import ObjectsTabs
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

        objects = ObjectsTabs(workspace, preview)
        preview_panel = PreviewPanel(workspace, preview)
        objects.layer_selected.connect(preview_panel.set_selected_layer)
        export_bar = ExportBar(workspace, exporter)
        preview_panel.frames_changed.connect(export_bar.set_frames)

        center_column = QWidget()
        center = QVBoxLayout(center_column)
        center.setContentsMargins(0, 0, 0, 0)
        center.addWidget(VersionBar(workspace))
        center.addWidget(AnimationSettingsPanel(workspace))
        center.addWidget(objects, 1)

        right_column = QWidget()
        right = QVBoxLayout(right_column)
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(preview_panel, 1)
        right.addWidget(export_bar)
        right.addWidget(self._log, 1)

        columns = QSplitter()
        columns.setContentsMargins(9, 9, 9, 9)
        columns.setChildrenCollapsible(False)
        widths = {
            AnimationsPanel(workspace, exporter, preview): 3,
            center_column: 4,
            right_column: 4,
        }
        for index, (column, width) in enumerate(widths.items()):
            columns.addWidget(column)
            columns.setStretchFactor(index, width)
        columns.setSizes([width * 100 for width in widths.values()])
        self.setCentralWidget(columns)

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
