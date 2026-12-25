"""Вибір місця для разового збереження анімації."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QWidget

from ...core.exporting import EXPORTERS
from ..helpers import confirm


def ask_save_path(parent: QWidget, suggested: Path) -> Path | None:
    """Запитує, куди зберегти. Формат результату визначає його розширення."""
    initial = suggested.suffix[1:]
    filters = {f"{e.extension.upper()} (*.{e.extension})": e.extension for e in EXPORTERS.values()}
    initial_filter = next(text for text, extension in filters.items() if extension == initial)
    chosen, chosen_filter = QFileDialog.getSaveFileName(
        parent, "Зберегти анімацію", str(suggested), ";;".join(filters), initial_filter
    )
    if not chosen:
        return None
    path = with_extension(Path(chosen), initial, filters.get(chosen_filter, initial))
    # Про заміну файлу з іншим іменем вікно вибору не питало.
    needs_question = path != Path(chosen) and path.exists()
    if needs_question and not confirm(parent, f"Файл «{path.name}» уже існує. Замінити?"):
        return None
    return path


def with_extension(path: Path, initial: str, picked: str) -> Path:
    """Узгоджує назву з типом файлу `picked`; `initial` – тип, запропонований спочатку.

    Розширення, яке ввели вручну, важливіше за вибраний тип.
    """
    typed = path.suffix[1:].lower()
    if typed not in {exporter.extension for exporter in EXPORTERS.values()}:
        return path.with_name(f"{path.name}.{picked}")  # крапка в назві – ще не розширення
    return path.with_suffix(f".{picked}") if typed == initial else path
