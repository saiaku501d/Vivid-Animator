"""Питання перед разовим збереженням анімації: місце й колір тла."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QColorDialog, QFileDialog, QWidget

from ..helpers import confirm


def ask_save_path(parent: QWidget, suggested: Path, types: Mapping[str, str]) -> Path | None:
    """Запитує, куди зберегти. `types` – дозволені розширення та їхні назви.

    Результат завжди має одне з цих розширень: воно визначає формат.
    """
    initial = suggested.suffix[1:]
    filters = {f"{title} (*.{extension})": extension for extension, title in types.items()}
    initial_filter = next(text for text, extension in filters.items() if extension == initial)
    chosen, chosen_filter = QFileDialog.getSaveFileName(
        parent, "Зберегти анімацію", str(suggested), ";;".join(filters), initial_filter
    )
    if not chosen:
        return None
    path = with_extension(Path(chosen), initial, filters.get(chosen_filter, initial), types)
    # Про заміну файлу з іншим іменем вікно вибору не питало.
    needs_question = path != Path(chosen) and path.exists()
    if needs_question and not confirm(parent, f"Файл «{path.name}» уже існує. Замінити?"):
        return None
    return path


def ask_matte(parent: QWidget, current: str) -> str | None:
    """Колір, що замінить прозорість у форматі, який її не має. None – користувач скасував."""
    color = QColorDialog.getColor(
        QColor(current), parent, "Колір тла: у цьому форматі немає прозорості"
    )
    return color.name() if color.isValid() else None


def with_extension(path: Path, initial: str, picked: str, known: Collection[str]) -> Path:
    """Узгоджує назву з типом файлу `picked`; `initial` – тип, запропонований спочатку.

    Розширення, яке ввели вручну, важливіше за вибраний тип.
    """
    typed = path.suffix[1:].lower()
    if typed not in known:
        return path.with_name(f"{path.name}.{picked}")  # крапка в назві – ще не розширення
    return path.with_suffix(f".{picked}") if typed == initial else path
