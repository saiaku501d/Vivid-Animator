"""Де лежать файли збереження відносно папки програми."""

from __future__ import annotations

from pathlib import Path

from .repository import BACKUP_DIR_NAME, DATABASE_NAME, replace_file

DATA_DIR_NAME = "data"
_OLD_BACKUP_DIR_NAME = "animations_backups"


def data_dir(root: Path) -> Path:
    return root / DATA_DIR_NAME


def find_database(root: Path) -> Path | None:
    """Наявна база: у папці даних або, якщо її ще не перенесено, у корені."""
    candidates = (data_dir(root) / DATABASE_NAME, root / DATABASE_NAME)
    return next((path for path in candidates if path.exists()), None)


def move_old_files(root: Path) -> list[str]:
    """Переносить збереження з кореня, де вони лежали раніше, у папку даних.

    Нічого не перезаписує й не видаляє. Якщо перенесення перервалося, наступний
    виклик його завершить. Повертає повідомлення для користувача.
    """
    database = data_dir(root) / DATABASE_NAME
    backups = data_dir(root) / BACKUP_DIR_NAME
    messages = []

    old_database = root / DATABASE_NAME
    if old_database.exists():
        if database.exists():
            messages.append(
                f"⚠️ У корені є ще одна база {old_database}. Програма її не використовує: "
                f"відкрито {database}."
            )
        else:
            _move(old_database, database)
            messages.append(f"📁 Базу перенесено до {database}")

    old_backup_dir = root / _OLD_BACKUP_DIR_NAME
    copies = [p for p in root.glob("animations_db*.json") if p != old_database]
    copies += old_backup_dir.glob("*.json")
    for copy in copies:
        _move(copy, _free_path(backups / copy.name))
    if copies:
        messages.append(f"📁 Копії бази ({len(copies)}) перенесено до {backups}")
    if old_backup_dir.is_dir() and not any(old_backup_dir.iterdir()):
        old_backup_dir.rmdir()
    return messages


def _move(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    replace_file(source, target)


def _free_path(path: Path) -> Path:
    """Той самий шлях або, якщо він зайнятий, з номером у кінці назви."""
    candidate, number = path, 2
    while candidate.exists():
        candidate, number = path.with_stem(f"{path.stem} ({number})"), number + 1
    return candidate
