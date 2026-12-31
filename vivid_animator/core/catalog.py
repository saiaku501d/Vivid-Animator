"""Індекс файлів версії гри: які шари й кадри в ній є."""

from __future__ import annotations

import os
import threading
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .model import DEFAULT_NAMING, FileNaming, FramePosition, GameVersion
from .naming import background_naming, parser

# Папка й правила, за якими її читають: разом вони визначають індекс файлів.
Source = tuple[str, FileNaming]


@dataclass(frozen=True)
class SpriteFile:
    path: Path
    name: str  # назва файлу; якщо папки входять до назви шару – шлях відносно папки гри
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

    def __init__(
        self,
        root: Path,
        names: Iterable[str],
        naming: FileNaming = DEFAULT_NAMING,
        *,
        exists: bool = True,
    ):
        """`names` – шляхи всіх файлів папки відносно `root`, з "/" між частинами."""
        self.root = root
        self.naming = naming
        self.exists = exists
        self._names = tuple(names)
        self._frames: dict[str, dict[int, SpriteFile]] = {}
        self.total_files = 0
        unrecognized: list[str] = []
        shadowed: dict[tuple[str, int], list[Path]] = {}

        rules = parser(naming)
        for relative in self._names:
            if not rules.accepts(relative):
                continue
            self.total_files += 1
            name = relative if naming.use_folders else relative.rpartition("/")[2]
            parsed = rules.parse(name)
            if parsed is None:
                unrecognized.append(relative)
                continue
            file = SpriteFile(root / relative, name, *parsed)
            frames = self._frames.setdefault(file.key.lower(), {})
            if file.frame in frames:
                shadowed.setdefault((file.key.lower(), file.frame), []).append(
                    frames[file.frame].path
                )
            frames[file.frame] = file

        self.unrecognized = tuple(unrecognized)
        self._sorted_frames = {key: sorted(frames) for key, frames in self._frames.items()}
        self.conflicts = tuple(
            Conflict(key, frame, self._frames[key][frame].path, tuple(ignored))
            for (key, frame), ignored in shadowed.items()
        )

    @classmethod
    def scan(cls, root: Path, naming: FileNaming = DEFAULT_NAMING) -> SpriteCatalog:
        if not root.is_dir():
            return cls(root, [], naming, exists=False)
        return cls(root, _file_names(root), naming)

    def with_naming(self, naming: FileNaming) -> SpriteCatalog:
        """Ті самі файли, прочитані за іншими правилами, без звертання до диска."""
        return SpriteCatalog(self.root, self._names, naming, exists=self.exists)

    @property
    def layer_count(self) -> int:
        return len(self._frames)

    def layers(self) -> list[list[SpriteFile]]:
        """Файли кожного шару за порядком кадрів."""
        return [
            [self._frames[key][frame] for frame in frames]
            for key, frames in self._sorted_frames.items()
        ]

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


def sprite_source(version: GameVersion) -> Source:
    return version.path, version.naming


def background_source(version: GameVersion) -> Source | None:
    """None – папку фонів не вказано."""
    if not version.backgrounds_path:
        return None
    return version.backgrounds_path, background_naming(version.naming)


class CatalogCache:
    """Пам'ятає проіндексовані папки, щоб не сканувати їх щоразу. Потокобезпечний.

    Для папки зберігається один індекс – за правилами, з якими її читали востаннє.
    Лише як фони вона індексується окремо: спрайти й фони можуть лежати разом.
    """

    def __init__(self) -> None:
        self._catalogs: dict[tuple[str, bool], SpriteCatalog] = {}
        self._lock = threading.Lock()

    def get(self, path: str, naming: FileNaming) -> SpriteCatalog | None:
        with self._lock:
            catalog = self._catalogs.get(_cache_key(path, naming))
        return catalog if catalog and catalog.naming == naming else None

    def scan(self, path: str, naming: FileNaming) -> SpriteCatalog:
        catalog = SpriteCatalog.scan(Path(path), naming)
        with self._lock:
            self._catalogs[_cache_key(path, naming)] = catalog
        return catalog

    def get_or_scan(self, path: str, naming: FileNaming) -> SpriteCatalog:
        return self.get(path, naming) or self.scan(path, naming)


def _cache_key(path: str, naming: FileNaming) -> tuple[str, bool]:
    return path, naming.frame_position is FramePosition.NONE


def _file_names(root: Path) -> Iterable[str]:
    """Файли папки та вкладених у неї: "Hero/Run/01.png"."""
    for folder, _, names in os.walk(root):
        relative = Path(folder).relative_to(root).as_posix()
        prefix = "" if relative == "." else f"{relative}/"
        for name in names:
            yield prefix + name
