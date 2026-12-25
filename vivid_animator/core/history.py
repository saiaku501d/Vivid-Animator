"""Історія правок для скасування й повернення.

Стан проєкту незмінний, тому історія зберігає посилання на попередні стани,
а не описи зворотних дій. Незачеплені частини проєкту в них спільні.
"""

from __future__ import annotations

import time
from collections.abc import Hashable
from dataclasses import dataclass, replace

from .model import Project, Session

_MERGE_WINDOW_S = 1.0


@dataclass(frozen=True)
class Snapshot:
    """Проєкт і те, що було відкрито: скасування повертає до місця правки."""

    project: Project
    session: Session
    animation_name: str | None


@dataclass(frozen=True)
class Entry:
    label: str
    before: Snapshot
    after: Snapshot


class History:
    def __init__(self, limit: int = 200):
        self._limit = limit
        self._done: list[Entry] = []
        self._undone: list[Entry] = []
        self._merge_key: Hashable | None = None
        self._merge_deadline = 0.0

    @property
    def undo_label(self) -> str | None:
        return self._done[-1].label if self._done else None

    @property
    def redo_label(self) -> str | None:
        return self._undone[-1].label if self._undone else None

    def record(self, entry: Entry, *, merge_key: Hashable | None = None) -> None:
        """Додає правку. Швидкі правки поспіль з однаковим `merge_key` стають однією."""
        now = time.monotonic()
        if merge_key is not None and merge_key == self._merge_key and now < self._merge_deadline:
            entry = replace(entry, before=self._done.pop().before)
        self._merge_key = merge_key
        self._merge_deadline = now + _MERGE_WINDOW_S

        if entry.before.project == entry.after.project:  # нічого не змінилося
            self._merge_key = None
            return
        self._undone.clear()
        self._done.append(entry)
        del self._done[: -self._limit]

    def undo(self) -> Entry | None:
        return self._move(self._done, self._undone)

    def redo(self) -> Entry | None:
        return self._move(self._undone, self._done)

    def _move(self, source: list[Entry], target: list[Entry]) -> Entry | None:
        self._merge_key = None
        if not source:
            return None
        target.append(source.pop())
        return target[-1]
