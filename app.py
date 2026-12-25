"""Запуск: `python app.py`. Збереження – у папці `data`, експорт – в `animations_export`."""

import sys
from pathlib import Path

from vivid_animator.bootstrap import main

if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
