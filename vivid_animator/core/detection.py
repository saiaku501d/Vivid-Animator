"""Пошук шарів за шаблонами об'єктів та їх сортування за суфіксами."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, replace

from .catalog import SpriteCatalog, SpriteFile
from .model import BASE_RULE, Layer, SortingRule, SpriteObject


@dataclass(frozen=True)
class DetectionResult:
    objects: tuple[SpriteObject, ...]
    changed: bool
    frames_count: int | None  # None – жодного файлу за шаблонами не знайдено


def detect_layers(
    objects: tuple[SpriteObject, ...],
    catalog: SpriteCatalog,
    rules: tuple[SortingRule, ...],
) -> DetectionResult:
    """Додає нові шари, прибирає виключені й розставляє всі за правилами.

    Файл дістається першому об'єкту, чий шаблон підійшов. Наступні отримають
    його лише за увімкненого `allow_duplicates`.
    """
    files = catalog.files()
    assigned: set[SpriteFile] = set()
    last_frame = -1
    result = []

    for obj in objects:
        excluded = [part.strip().lower() for part in obj.exclusions.split(",") if part.strip()]
        matches_pattern = re.compile(fnmatch.translate(obj.pattern.lower())).match
        layers = [
            layer for layer in obj.layers if not any(e in layer.key.lower() for e in excluded)
        ]
        known = {layer.key.lower() for layer in layers}
        found: dict[str, str] = {}

        for file in files:
            if file in assigned and not obj.allow_duplicates:
                continue
            filename = file.path.name.lower()
            if not matches_pattern(filename) or any(e in filename for e in excluded):
                continue
            assigned.add(file)
            last_frame = max(last_frame, file.frame)
            found.setdefault(file.key.lower(), file.key)

        layers += [
            Layer(key=key, name=key, color=obj.color, enabled=is_visible_by_default(key, rules))
            for lowered, key in found.items()
            if lowered not in known
        ]
        layers.sort(key=lambda layer: _sort_key(layer.key, rules))
        result.append(replace(obj, layers=tuple(layers)))

    detected = tuple(result)
    return DetectionResult(
        objects=detected,
        changed=detected != objects,
        frames_count=last_frame + 1 if last_frame >= 0 else None,
    )


def is_visible_by_default(key: str, rules: tuple[SortingRule, ...]) -> bool:
    index = _matching_rule(key, rules)
    return True if index is None else rules[index].visible


def _sort_key(key: str, rules: tuple[SortingRule, ...]) -> tuple[float, int, str]:
    index: float | None = _matching_rule(key, rules)
    if index is None:
        base = next((i for i, rule in enumerate(rules) if rule.text == BASE_RULE), -1)
        index = base + 0.5
    return (index, len(key), key.lower())


def _matching_rule(key: str, rules: tuple[SortingRule, ...]) -> int | None:
    """Індекс правила з найдовшим суфіксом (за рівності – найближчим до кінця).

    Суфіксом вважається текст у кінці назви або перед "_" чи цифрою:
    правило "_B" підходить до "hero_B", "hero_B_over" і "hero_B2", але не до "hero_Body".
    """
    key = key.lower()
    best: tuple[int, int] | None = None
    best_index = None
    for index, rule in enumerate(rules):
        suffix = rule.text.lower()
        if not suffix or rule.text == BASE_RULE:
            continue
        position = key.rfind(suffix)
        if position < 0:
            continue
        rest = key[position + len(suffix) :]
        if rest and rest[0] != "_" and not rest[0].isdigit():
            continue
        if best is None or (len(suffix), position) > best:
            best = (len(suffix), position)
            best_index = index
    return best_index
