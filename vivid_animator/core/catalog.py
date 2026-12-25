"""Індекс PNG-файлів версії гри."""

from __future__ import annotations

import re
import threading
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

_FRAME_NAME = re.compile(r"(.*?)_?(\d+)\.png$", re.IGNORECASE)


@dataclass(frozen=True)
class SpriteFile:
    path: Path
    key: str  # з оригінальним регістром
    frame: int


@dataclass(frozen=True)
class Conflict:
    """Кілька файлів претендують на той самий кадр того самого шару."""

    key: str
    frame: int
    used: Path
    ignored: tuple[Path, ...]


class SpriteCatalog:
    """Незмінний після створення, тож його можна читати з різних потоків."""

    def __init__(self, root: Path, paths: list[Path], *, exists: bool = True):
        self.root = root
        self.exists = exists
        self.total_files = len(paths)
        self._frames: dict[str, dict[int, SpriteFile]] = {}
        shadowed: dict[tuple[str, int], list[Path]] = {}

        for path in paths:
            match = _FRAME_NAME.match(path.name)
            if not match:
                continue
            file = SpriteFile(path, match[1], int(match[2]))
            frames = self._frames.setdefault(file.key.lower(), {})
            if file.frame in frames:
                shadowed.setdefault((file.key.lower(), file.frame), []).append(
                    frames[file.frame].path
                )
            frames[file.frame] = file

        self._sorted_frames = {key: sorted(frames) for key, frames in self._frames.items()}
        self.conflicts = tuple(
            Conflict(key, frame, self._frames[key][frame].path, tuple(ignored))
            for (key, frame), ignored in shadowed.items()
        )

    @classmethod
    def scan(cls, root: Path) -> SpriteCatalog:
        if not root.is_dir():
            return cls(root, [], exists=False)
        return cls(root, list(root.rglob("*.png")))

    def files(self) -> list[SpriteFile]:
        return [file for frames in self._frames.values() for file in frames.values()]

    def find(self, key: str, frame: int) -> Path | None:
        file = self._frames.get(key.lower(), {}).get(frame)
        return file.path if file else None

    def find_at_or_before(self, key: str, frame: int) -> Path | None:
        """Кадр `frame` або найближчий наявний перед ним."""
        frames = self._sorted_frames.get(key.lower(), [])
        position = bisect_right(frames, frame)
        return self.find(key, frames[position - 1]) if position else None

    def frame_count(self, key: str) -> int:
        """Скільки кадрів охоплює шар: номер останнього + 1."""
        frames = self._sorted_frames.get(key.lower())
        return frames[-1] + 1 if frames else 0


class CatalogCache:
    """Пам'ятає проіндексовані папки, щоб не сканувати їх щоразу. Потокобезпечний."""

    def __init__(self) -> None:
        self._catalogs: dict[str, SpriteCatalog] = {}
        self._lock = threading.Lock()

    def get(self, path: str) -> SpriteCatalog | None:
        with self._lock:
            return self._catalogs.get(path)

    def scan(self, path: str) -> SpriteCatalog:
        catalog = SpriteCatalog.scan(Path(path))
        with self._lock:
            self._catalogs[path] = catalog
        return catalog

    def get_or_scan(self, path: str) -> SpriteCatalog:
        return self.get(path) or self.scan(path)
