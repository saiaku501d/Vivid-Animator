"""Файл бази: безпечний запис, резервні копії, відновлення."""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..core.model import Document
from .migrations import SCHEMA_VERSION, migrate, schema_version
from .schema import decode, encode

DATABASE_NAME = "animations_db.json"
BACKUP_DIR_NAME = "backups"
_BACKUP_PREFIX = "animations_db_"
_TIME_FORMAT = "%Y-%m-%d_%H-%M-%S"


class LoadError(Exception):
    """Базу не вдалося прочитати. Файл на диску при цьому не змінено."""


class ProjectRepository:
    def __init__(
        self,
        data_dir: Path,
        *,
        backup_interval: timedelta = timedelta(minutes=10),
        max_backups: int = 30,
    ):
        self.path = data_dir / DATABASE_NAME
        self.backup_dir = data_dir / BACKUP_DIR_NAME
        self._backup_interval = backup_interval
        self._max_backups = max_backups

    def load(self) -> Document:
        if not self.path.exists():
            return Document()
        raw = _read_raw(self.path)
        document = _to_document(raw)
        if schema_version(raw) != SCHEMA_VERSION:
            self._upgrade_file(document)
        return document

    def save(self, document: Document) -> None:
        """Записує базу так, щоб збій посеред запису не зіпсував наявний файл."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._backup_if_due()
        temporary = self.path.with_name(self.path.name + ".tmp")
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(encode(document), file, indent=2, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        replace_file(temporary, self.path)

    def backups(self) -> list[Path]:
        """Автоматичні копії, від найновішої."""
        files = self.backup_dir.glob(f"{_BACKUP_PREFIX}*.json")
        # Час у назві записано так, що сортування за назвою є сортуванням за часом.
        return sorted((path for path in files if _backup_time(path)), reverse=True)

    def latest_valid_backup(self) -> Path | None:
        candidates = sorted(
            self.backup_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for backup in candidates:
            try:
                _to_document(_read_raw(backup))
            except LoadError:
                continue
            return backup
        return None

    def restore(self, backup: Path | None) -> Document:
        """Повертає базу з копії (None – починає з порожньої).

        Пошкоджений файл не видаляється, а перейменовується.
        """
        document = _to_document(_read_raw(backup)) if backup else Document()
        if self.path.exists():
            replace_file(
                self.path, self.path.with_name(f"animations_db_broken_{_timestamp()}.json")
            )
        self.save(document)
        return document

    def _upgrade_file(self, document: Document) -> None:
        """Переписує базу в новому форматі, відклавши копію старої.

        Ця копія не ротується: вона потрібна, щоб повернутися до попередньої версії програми.
        """
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            name = f"before_format_{SCHEMA_VERSION}_{_timestamp()}.json"
            shutil.copy2(self.path, self.backup_dir / name)
            self.save(document)
        except OSError as error:
            raise LoadError(f"не вдалося оновити формат бази: {error}") from error

    def _backup_if_due(self) -> None:
        if not self.path.exists():
            return
        backups = self.backups()
        if backups and abs(datetime.now() - _backup_time(backups[0])) < self._backup_interval:
            return
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, self.backup_dir / f"{_BACKUP_PREFIX}{_timestamp()}.json")
        for outdated in self.backups()[self._max_backups :]:
            outdated.unlink(missing_ok=True)


def _read_raw(path: Path) -> dict:
    try:
        # utf-8-sig: файл могли зберегти в Блокноті з міткою BOM.
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise LoadError(f"{path.name}: {error}") from error
    if not isinstance(raw, dict):
        raise LoadError(f"{path.name}: неочікуваний вміст")
    return raw


def _to_document(raw: dict) -> Document:
    try:
        return decode(migrate(raw))
    except KeyError as error:
        raise LoadError(f"у базі бракує поля {error}") from error
    except Exception as error:  # будь-який інший збій означає ту саму непридатну базу
        raise LoadError(str(error)) from error


def replace_file(source: Path, target: Path) -> None:
    """`os.replace` з повторами: у Windows антивірус може на мить зайняти файл."""
    for delay in (0.05, 0.1, 0.2, 0.4):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(source, target)


def _timestamp() -> str:
    return datetime.now().strftime(_TIME_FORMAT)


def _backup_time(path: Path) -> datetime | None:
    """Час копії з її назви; None – файл поклала не програма."""
    try:
        return datetime.strptime(path.stem.removeprefix(_BACKUP_PREFIX), _TIME_FORMAT)
    except ValueError:
        return None
