"""Перемикачі: одна дія, що ховає або показує всі шари зі свого переліку.

Перемикач нічого не пам'ятає про шари, які змінив: він щоразу шукає їх за назвами, тому
працює в будь-якій анімації, зокрема з шарами, доданими пізніше.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from .edits import NodePath, Objects
from .model import DEFAULT_NAMING, FileNaming, LayerSwitch, Project
from .naming import pattern_matcher, suffix_position


def matches(key: str, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING) -> bool:
    """Чи є в переліку початок назви шару, її суфікс або шаблон з `*`."""
    return any(_matches(key, pattern, naming) for pattern in switch.patterns)


def _matches(key: str, pattern: str, naming: FileNaming) -> bool:
    if pattern_matcher(pattern)(key.lower()):
        return True
    # Суфіксом є лише те, що починається з розділювача: інакше "fx" як початок назви
    # знаходив би й "hero_sfx".
    is_suffix = pattern[0] in naming.separators
    return is_suffix and suffix_position(key, pattern, naming) is not None


def switched_layers(
    objects: Objects, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING
) -> list[NodePath]:
    return [
        NodePath(i, j)
        for i, obj in enumerate(objects)
        for j, layer in enumerate(obj.layers)
        if matches(layer.key, switch, naming)
    ]


def any_enabled(objects: Objects, paths: Iterable[NodePath]) -> bool:
    return any(objects[path.object].layers[path.layer].enabled for path in paths)


def flip(objects: Objects, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING) -> Objects:
    """Ховає шари з переліку, а якщо всі вони вже приховані – показує.

    Стан у всіх стає однаковим: якби кожен шар змінював свій на протилежний, приховане
    раніше вручну з'являлося б саме тоді, коли решту ховають.
    """
    found = set(switched_layers(objects, switch, naming))
    enabled = not any_enabled(objects, found)
    return tuple(
        replace(
            obj,
            layers=tuple(
                replace(layer, enabled=enabled) if NodePath(i, j) in found else layer
                for j, layer in enumerate(obj.layers)
            ),
        )
        for i, obj in enumerate(objects)
    )


def set_switches(project: Project, switches: Iterable[LayerSwitch]) -> Project:
    return replace(project, switches=tuple(switches))
