"""Запуск програми: збирає всі частини докупи."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from types import TracebackType

from PyQt6.QtWidgets import QApplication, QMessageBox

from .core.model import Document
from .core.rendering import ImageCache
from .services.background import BackgroundRunner
from .services.export import EXPORT_DIR_NAME, ExportService
from .services.preview import PreviewService
from .services.workspace import Workspace
from .storage.repository import LoadError, ProjectRepository
from .ui.main_window import MainWindow


def main(data_dir: Path) -> int:
    """`data_dir` – папка з базою; туди ж потрапляють експорт і резервні копії."""
    app = QApplication(sys.argv)
    sys.excepthook = _show_unexpected_error

    repository = ProjectRepository(data_dir)
    document = _load(repository)
    if document is None:
        return 1

    runner = BackgroundRunner()
    cache = ImageCache()
    workspace = Workspace(repository, document, runner)
    preview = PreviewService(runner, cache)
    exporter = ExportService(runner, workspace.catalogs, cache, data_dir / EXPORT_DIR_NAME)
    window = MainWindow(workspace, preview, exporter)
    workspace.start()
    window.show()

    exit_code = app.exec()
    runner.shutdown()
    return exit_code


def _load(repository: ProjectRepository) -> Document | None:
    """Читає базу. Якщо вона пошкоджена, рішення лишається за користувачем."""
    try:
        return repository.load()
    except LoadError as error:
        backup = repository.latest_valid_backup()
        box = QMessageBox(
            QMessageBox.Icon.Critical,
            "Не вдалося відкрити базу",
            f"{repository.path}\n\n{error}\n\n"
            "Файл не змінено. Якщо продовжити, його буде перейменовано, а не видалено.",
        )
        action = f"Відновити копію {backup.name}" if backup else "Почати з порожньої бази"
        proceed = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("Вийти", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return repository.restore(backup) if box.clickedButton() is proceed else None


def _show_unexpected_error(
    kind: type[BaseException], error: BaseException, trace: TracebackType | None
) -> None:
    """Без цього PyQt6 аварійно завершує програму на будь-якому винятку в обробнику."""
    details = "".join(traceback.format_exception(kind, error, trace))
    print(details, file=sys.stderr)
    box = QMessageBox(
        QMessageBox.Icon.Critical,
        "Неочікувана помилка",
        f"{kind.__name__}: {error}\n\nПрограма продовжує працювати.",
    )
    box.setDetailedText(details)
    box.exec()
