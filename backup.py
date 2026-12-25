"""Створює копію бази: `python backup.py`. Програму при цьому можна не закривати."""

import shutil
import sys
from datetime import datetime
from pathlib import Path

from vivid_animator.storage.location import data_dir, find_database
from vivid_animator.storage.repository import BACKUP_DIR_NAME


def main(root: Path) -> int:
    database = find_database(root)
    if database is None:
        print("Бази ще немає, копіювати нічого.")
        return 1
    backup_dir = data_dir(root) / BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    # Назва не така, як в автоматичних копій, тому програма цю копію не видалить.
    backup = backup_dir / f"manual_{datetime.now():%Y-%m-%d_%H-%M-%S}.json"
    shutil.copy2(database, backup)
    print(f"Копію створено: {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
