"""Який файл показує шар на певному кадрі анімації."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from .catalog import SpriteCatalog
from .model import Animation, LayerSettings, SpriteObject


@dataclass(frozen=True)
class RenderLayer:
    """Шар з остаточними налаштуваннями, готовий до малювання."""

    key: str
    settings: LayerSettings


def visible_layers(animation: Animation) -> tuple[RenderLayer, ...]:
    """Увімкнені шари від заднього плану до переднього."""
    return _enabled_layers(animation.objects)


def background_layers(animation: Animation) -> tuple[RenderLayer, ...]:
    """Те саме для фону. Його зображення нерухомі, тож єдиний кадр видно весь час."""
    return tuple(
        replace(layer, settings=replace(layer.settings, freeze_last=True, frame_range=""))
        for layer in _enabled_layers(animation.background.objects)
    )


def _enabled_layers(objects: tuple[SpriteObject, ...]) -> tuple[RenderLayer, ...]:
    return tuple(
        RenderLayer(layer.key.lower(), layer.effective_settings(obj.settings))
        for obj in objects
        if obj.enabled
        for layer in obj.layers
        if layer.enabled
    )


def parse_frame_range(text: str) -> tuple[int, int] | None:
    """ "3-5" → (3, 5), "3" → (3, 3). Порожній чи хибний текст → None."""
    parts = [part.strip() for part in text.split("-")]
    if not parts[0]:
        return None
    try:
        first = int(parts[0])
        last = int(parts[1]) if len(parts) > 1 and parts[1] else first
    except ValueError:
        return None
    return first, last


def source_file(layer: RenderLayer, frame: int, catalog: SpriteCatalog) -> Path | None:
    settings = layer.settings
    if frame < settings.start_frame:
        return None
    if settings.end_frame > 0 and frame >= settings.end_frame:
        return None

    source = frame - settings.start_frame
    frame_range = parse_frame_range(settings.frame_range)
    if frame_range:
        first, last = frame_range
        source += first
        if source > last:
            if not settings.freeze_last:
                return None
            source = last

    if settings.freeze_last:
        return catalog.find_at_or_before(layer.key, source)
    return catalog.find(layer.key, source)


def object_frame_count(obj: SpriteObject, catalog: SpriteCatalog) -> int:
    return max((catalog.frame_count(layer.key) for layer in obj.layers), default=0)


def detected_frame_count(animation: Animation, catalog: SpriteCatalog) -> int:
    """Довжина найдовшого з увімкнених шарів."""
    return max((catalog.frame_count(layer.key) for layer in visible_layers(animation)), default=0)
