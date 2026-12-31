"""Налаштування й кадри об'єктів і шарів словами: «прозорість 60 %, зсув X 5»."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..core.model import Layer, NameMatch, NameRule, SpriteObject

_LABELS = {
    "mirrored": "відзеркалення",
    "freeze_last": "заморозка",
    "start_frame": "з кадру",
    "end_frame": "до кадру",
    "frame_range": "діапазон",
    "offset_x": "зсув X",
    "offset_y": "зсув Y",
    "opacity": "прозорість",
}


_RULES = {
    NameMatch.START: "починається з",
    NameMatch.SUFFIX: "має суфікс",
    NameMatch.CONTAINS: "містить",
    NameMatch.WILDCARD: "за шаблоном",
}


def match_title(match: NameMatch) -> str:
    """Початок фрази «шар, назва якого …»."""
    return _RULES[match]


def describe_rule(rule: NameRule) -> str:
    return f"{match_title(rule.match)} {rule.text}"


def node_title(node: SpriteObject | Layer) -> str:
    """Назва, з якої видно, об'єкт це чи шар."""
    return f"📦 {node.name}" if isinstance(node, SpriteObject) else node.name


def describe_settings(settings: Mapping[str, Any]) -> str:
    return ", ".join(f"{_LABELS[name]} {_format(name, value)}" for name, value in settings.items())


def describe_deviations(deviations: Mapping[str, tuple[Any, Any]]) -> str:
    """Що є і що має бути: «прозорість 45 % → 60 %»."""
    return ", ".join(
        f"{_LABELS[name]} {_format(name, actual)} → {_format(name, expected)}"
        for name, (actual, expected) in deviations.items()
    )


def describe_numbers(numbers: Sequence[int], most: int = 3) -> str:
    """[0, 3, 4, 5] → «0, 3–5». Проміжки понад `most` замінює «…»."""
    ranges: list[list[int]] = []
    for number in numbers:
        if ranges and ranges[-1][1] == number - 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    texts = [str(first) if first == last else f"{first}–{last}" for first, last in ranges]
    return ", ".join(texts[:most]) + ("…" if len(texts) > most else "")


def _format(name: str, value: Any) -> str:
    if isinstance(value, bool):
        return "увімк." if value else "вимк."
    if name == "opacity":
        return f"{value} %"
    return str(value) or "—"
