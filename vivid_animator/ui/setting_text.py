"""Налаштування шару словами: «прозорість 60 %, зсув X 5»."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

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


def describe_settings(settings: Mapping[str, Any]) -> str:
    return ", ".join(f"{_LABELS[name]} {_format(name, value)}" for name, value in settings.items())


def describe_deviations(deviations: Mapping[str, tuple[Any, Any]]) -> str:
    """Що є і що має бути: «прозорість 45 % → 60 %»."""
    return ", ".join(
        f"{_LABELS[name]} {_format(name, actual)} → {_format(name, expected)}"
        for name, (actual, expected) in deviations.items()
    )


def _format(name: str, value: Any) -> str:
    if isinstance(value, bool):
        return "увімк." if value else "вимк."
    if name == "opacity":
        return f"{value} %"
    return str(value) or "—"
