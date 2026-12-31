"""Пошук шарів за шаблонами об'єктів та їх сортування за суфіксами."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from .catalog import SpriteCatalog, SpriteFile
from .model import (
    BASE_RULE,
    DEFAULT_NAMING,
    FileNaming,
    Layer,
    Project,
    SortingRule,
    SpriteObject,
    Style,
)
from .naming import suffix_position
from .styles import matching_style, with_style


@dataclass(frozen=True)
class DetectionResult:
    objects: tuple[SpriteObject, ...]
    changed: bool
    frames_count: int | None  # None – жодного файлу за шаблонами не знайдено


def detect_layers(
    objects: tuple[SpriteObject, ...],
    catalog: SpriteCatalog,
    rules: tuple[SortingRule, ...],
    styles: tuple[Style, ...] = (),
) -> DetectionResult:
    """Додає нові шари, прибирає виключені й розставляє всі за правилами.

    Новий шар з суфіксом стилю одразу отримує цей стиль; наявні не змінюються.

    Файл дістається першому об'єкту, чий шаблон підійшов. Наступні отримають
    його лише за увімкненого `allow_duplicates`.
    """
    files = catalog.files()
    naming = catalog.naming
    assigned: set[SpriteFile] = set()
    last_frame = -1
    result = []

    for obj in objects:
        excluded = [part.strip().lower() for part in obj.exclusions.split(",") if part.strip()]
        matches_pattern = _pattern_matcher(obj.pattern)
        layers = [
            layer for layer in obj.layers if not any(e in layer.key.lower() for e in excluded)
        ]
        known = {layer.key.lower() for layer in layers}
        found: dict[str, str] = {}

        for file in files:
            if file in assigned and not obj.allow_duplicates:
                continue
            filename = file.name.lower()
            if not matches_pattern(filename) or any(e in filename for e in excluded):
                continue
            assigned.add(file)
            last_frame = max(last_frame, file.frame)
            found.setdefault(file.key.lower(), file.key)

        layers += [
            with_style(
                Layer(
                    key=key,
                    name=key,
                    color=obj.color,
                    enabled=is_visible_by_default(key, rules, naming),
                ),
                matching_style(key, styles, naming),
            )
            for lowered, key in found.items()
            if lowered not in known
        ]
        layers.sort(key=lambda layer: _sort_key(layer.key, rules, naming))
        result.append(replace(obj, layers=tuple(layers)))

    detected = tuple(result)
    return DetectionResult(
        objects=detected,
        changed=detected != objects,
        frames_count=last_frame + 1 if last_frame >= 0 else None,
    )


def lost_layers(
    project: Project, version_id: str, before: SpriteCatalog, after: SpriteCatalog
) -> set[str]:
    """Шари анімацій версії, які мають файли в `before`, але не матимуть в `after`."""
    used = {
        layer.key
        for animation in project.animations.values()
        if animation.version_id == version_id
        for obj in animation.objects
        for layer in obj.layers
    }
    return {key for key in used if before.frame_count(key) and not after.frame_count(key)}


def is_visible_by_default(
    key: str, rules: tuple[SortingRule, ...], naming: FileNaming = DEFAULT_NAMING
) -> bool:
    index = _matching_rule(key, rules, naming)
    return True if index is None else rules[index].visible


def _pattern_matcher(pattern: str) -> Callable[[str], bool]:
    """Шаблон без `*`, `?` чи `[` – це початок назви, напр. скопійований з Vivid Inspector.

    Коли назва містить папки, шаблон може описувати і весь шлях, і саму назву файлу.
    """
    pattern = pattern.lower()
    if not any(char in pattern for char in "*?["):
        pattern += "*"
    match = re.compile(fnmatch.translate(pattern)).match
    return lambda name: bool(match(name) or match(name.rpartition("/")[2]))


def _sort_key(
    key: str, rules: tuple[SortingRule, ...], naming: FileNaming
) -> tuple[float, int, str]:
    index: float | None = _matching_rule(key, rules, naming)
    if index is None:
        base = next((i for i, rule in enumerate(rules) if rule.text == BASE_RULE), -1)
        index = base + 0.5
    return (index, len(key), key.lower())


def _matching_rule(key: str, rules: tuple[SortingRule, ...], naming: FileNaming) -> int | None:
    """Індекс правила з найдовшим суфіксом (за рівності – найближчим до кінця)."""
    best: tuple[int, int] | None = None
    best_index = None
    for index, rule in enumerate(rules):
        position = suffix_position(key, rule.text, naming)
        if position is None or rule.text == BASE_RULE:
            continue
        if best is None or (len(rule.text), position) > best:
            best = (len(rule.text), position)
            best_index = index
    return best_index
