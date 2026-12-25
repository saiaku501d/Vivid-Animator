"""Запуск: `python app.py`. База, експорт і резервні копії лежать поруч із цим файлом."""

import sys
from pathlib import Path

from vivid_animator.bootstrap import main

if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
