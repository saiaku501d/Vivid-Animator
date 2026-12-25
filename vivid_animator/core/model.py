"""Модель даних проєкту.

Усі класи незмінні: правка не змінює об'єкт, а створює новий (див. `edits.py`).
Тому попередній стан проєкту завжди можна зберегти простим посиланням, і його
безпечно читати з фонових потоків.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from typing import Any

DEFAULT_PROFILE = "Дефолтний"
DEFAULT_COLOR = "#FFFFFF"
DEFAULT_EXPORT_FORMAT = "webp"

# Місце в правилах сортування для шарів, до яких не підійшов жоден суфікс.
BASE_RULE = "[БАЗА]"

OBJECT_COLORS = (
    "#FFB3B3", "#A8E6CF", "#AEC6CF", "#FFF0A5", "#FFD1BA",
    "#D4A5A5", "#B2EBF2", "#E6B3CC", "#CFCFCF", "#FDFD96",
)  # fmt: skip


@dataclass(frozen=True)
class LayerSettings:
    """Як саме малювати шар. Задається для об'єкта й успадковується шарами."""

    mirrored: bool = False
    freeze_last: bool = False
    start_frame: int = 0
    end_frame: int = 0  # 0 – не зникає; інакше перший кадр, на якому шару вже немає
    frame_range: str = ""  # "3-5" або "3"; порожньо – усі кадри
    offset_x: int = 0
    offset_y: int = 0
    opacity: int = 100


SETTING_NAMES = tuple(f.name for f in fields(LayerSettings))


@dataclass(frozen=True)
class Layer:
    key: str  # назва файлу без номера кадру, напр. "hero_B"
    name: str
    color: str = DEFAULT_COLOR
    enabled: bool = True
    # Власні значення шару. Чого тут немає, те успадковується від об'єкта.
    overrides: Mapping[str, Any] = field(default_factory=dict)

    def effective_settings(self, inherited: LayerSettings) -> LayerSettings:
        return replace(inherited, **self.overrides) if self.overrides else inherited


@dataclass(frozen=True)
class SpriteObject:
    name: str
    pattern: str
    exclusions: str = ""
    color: str = DEFAULT_COLOR
    enabled: bool = True
    allow_duplicates: bool = False
    settings: LayerSettings = LayerSettings()
    layers: tuple[Layer, ...] = ()


@dataclass(frozen=True)
class Animation:
    profile: str = DEFAULT_PROFILE
    version_id: str | None = None
    duration_ms: int = 100
    frames_count: int = 1
    single_frame: bool = False
    target_frame: int = 0
    export_format: str = DEFAULT_EXPORT_FORMAT
    objects: tuple[SpriteObject, ...] = ()


@dataclass(frozen=True)
class GameVersion:
    """Папка зі спрайтами певної версії гри."""

    id: str
    name: str
    path: str


@dataclass(frozen=True)
class SortingRule:
    text: str
    visible: bool = True


@dataclass(frozen=True)
class Project:
    """Усе, що створює користувач. Саме цей стан має відкочувати Ctrl+Z."""

    versions: tuple[GameVersion, ...] = ()
    profiles: tuple[str, ...] = (DEFAULT_PROFILE,)
    animations: Mapping[str, Animation] = field(default_factory=dict)
    naming_rules: Mapping[str, str] = field(default_factory=dict)
    sorting_rules: tuple[SortingRule, ...] = (SortingRule(BASE_RULE),)

    def version(self, version_id: str | None) -> GameVersion | None:
        return next((v for v in self.versions if v.id == version_id), None)

    def animation_names(self, profile: str) -> list[str]:
        names = (name for name, anim in self.animations.items() if anim.profile == profile)
        return sorted(names, key=str.lower)


@dataclass(frozen=True)
class Session:
    """Що зараз відкрито. Зберігається на диск, але не є частиною історії правок."""

    profile: str = DEFAULT_PROFILE
    version_id: str | None = None


@dataclass(frozen=True)
class Document:
    """Повний вміст файлу бази."""

    project: Project = Project()
    session: Session = Session()
