"""Перемикачі: одна дія, що ховає або показує всі шари зі свого переліку.

Перемикач нічого не пам'ятає про шари, які змінив: він щоразу шукає їх за назвами, тому
працює в будь-якій анімації, зокрема з шарами, доданими пізніше.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from .edits import NodePath, Objects
from .model import DEFAULT_NAMING, FileNaming, LayerSwitch, NameMatch, NameRule, Project
from .naming import pattern_matcher, suffix_position


def matches(key: str, rule: NameRule, naming: FileNaming = DEFAULT_NAMING) -> bool:
    """Чи відповідає назва шару умові. Регістр не важить."""
    name, text = key.lower(), rule.text.lower()
    if rule.match is NameMatch.START:
        return name.startswith(text) or name.rpartition("/")[2].startswith(text)
    if rule.match is NameMatch.CONTAINS:
        return text in name
    if rule.match is NameMatch.WILDCARD:
        return pattern_matcher(text)(name)
    return _has_suffix(key, rule.text, naming)


def _has_suffix(key: str, text: str, naming: FileNaming) -> bool:
    """Розділювач на початку тексту можна не писати: "J" – це те саме, що "_J"."""
    separators = f"{naming.separators}/"
    if text[0] in separators:
        return suffix_position(key, text, naming) is not None
    if any(suffix_position(key, char + text, naming) is not None for char in separators):
        return True
    position = suffix_position(key, text, naming)
    return naming.split_camel_case and position is not None and key[position].isupper()


def matching_rule(
    key: str, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING
) -> NameRule | None:
    """Перша з умов перемикача, якій відповідає шар; None – перемикач його не стосується."""
    return next((rule for rule in switch.rules if matches(key, rule, naming)), None)


def switched_layers(
    objects: Objects, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING
) -> list[NodePath]:
    return [
        NodePath(i, j)
        for i, obj in enumerate(objects)
        for j, layer in enumerate(obj.layers)
        if matching_rule(layer.key, switch, naming)
    ]


def suggested_rules(key: str, naming: FileNaming = DEFAULT_NAMING) -> list[NameRule]:
    """Умови, під які підходить шар, щоб не набирати їх: його суфікс і початки назви."""
    borders = [i for i in range(1, len(key)) if key[i] in naming.separators]
    starts = [key[:border] for border in borders] + [key]
    suffixes = [key[borders[-1] :]] if borders and len(key) > borders[-1] + 1 else []
    return [
        *(NameRule(NameMatch.SUFFIX, suffix) for suffix in suffixes),
        *(NameRule(NameMatch.START, start) for start in reversed(starts)),
    ]


def any_enabled(objects: Objects, paths: Iterable[NodePath]) -> bool:
    return any(objects[path.object].layers[path.layer].enabled for path in paths)


def flip(objects: Objects, switch: LayerSwitch, naming: FileNaming = DEFAULT_NAMING) -> Objects:
    """Ховає шари з переліку, а якщо всі вони вже приховані – показує.

    Стан у всіх стає однаковим: якби кожен шар змінював свій на протилежний, приховане
    раніше вручну з'являлося б саме тоді, коли решту ховають.
    """
    found = switched_layers(objects, switch, naming)
    return set_enabled(objects, found, not any_enabled(objects, found))


def set_enabled(objects: Objects, paths: Iterable[NodePath], enabled: bool) -> Objects:
    changed = set(paths)
    return tuple(
        replace(
            obj,
            layers=tuple(
                replace(layer, enabled=enabled) if NodePath(i, j) in changed else layer
                for j, layer in enumerate(obj.layers)
            ),
        )
        for i, obj in enumerate(objects)
    )


def set_switches(project: Project, switches: Iterable[LayerSwitch]) -> Project:
    return replace(project, switches=tuple(switches))
