"""Оновлення баз старих версій до поточного формату.

Щоб змінити формат: збільште `SCHEMA_VERSION`, напишіть функцію переходу з
попередньої версії й додайте її в `_MIGRATIONS`. Старі функції не змінюйте.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Raw = dict[str, Any]

SCHEMA_VERSION = 13


class UnsupportedSchemaError(Exception):
    pass


def schema_version(raw: Raw) -> int:
    return raw.get("schema_version", 1)


def migrate(raw: Raw) -> Raw:
    version = schema_version(raw)
    if version > SCHEMA_VERSION:
        raise UnsupportedSchemaError(
            f"Базу створено новішою версією програми (формат {version}, "
            f"підтримується до {SCHEMA_VERSION})."
        )
    while version < SCHEMA_VERSION:
        raw = _MIGRATIONS[version](raw)
        version = schema_version(raw)
    return raw


def _from_1_to_2(old: Raw) -> Raw:
    """Формат першої програми (один файл `app.py`) → формат зі сталими id версій.

    У старій базі кожен шар містив копію налаштувань об'єкта. Тепер шар
    зберігає лише те, чим відрізняється, тож однакові значення відкидаються.
    """
    default_profile = "Дефолтний"
    base_rule = "[БАЗА]"
    setting_names = (
        "mirrored", "freeze_last", "start_frame", "end_frame",
        "frame_range", "offset_x", "offset_y", "opacity",
    )  # fmt: skip
    defaults = dict(zip(setting_names, (False, False, 0, 0, "", 0, 0, 100), strict=True))

    folders = old.get("folders")
    if folders is None:  # найперший варіант бази знав лише одну папку
        game_folder = old.get("game_folder", "")
        folders = [{"name": "Базова версія", "path": game_folder}] if game_folder else []

    def version_id(index: int) -> str | None:
        return f"v{index + 1}" if 0 <= index < len(folders) else None

    current_index = old.get("current_folder_idx", 0)
    if version_id(current_index) is None:
        current_index = 0

    profiles = [p for p in old.get("profiles", []) if p and p.strip()] or [default_profile]
    current_profile = old.get("current_profile")
    if current_profile not in profiles:
        current_profile = profiles[0]

    def convert_layer(layer: Raw, inherited: Raw, color: str) -> Raw:
        return {
            "key": layer["key"],
            "name": layer.get("name", layer["key"]),
            "color": layer.get("color", color),
            "enabled": layer.get("enabled", True),
            "overrides": {
                name: layer[name]
                for name in setting_names
                if name in layer and layer[name] != inherited[name]
            },
        }

    def convert_object(obj: Raw) -> Raw:
        settings = {name: obj.get(name, defaults[name]) for name in setting_names}
        color = obj.get("color", "#FFFFFF")
        return {
            "name": obj["name"],
            "pattern": obj["pattern"],
            "exclusions": obj.get("exclusions", ""),
            "color": color,
            "enabled": obj.get("enabled", True),
            "allow_duplicates": obj.get("allow_duplicates", False),
            "settings": settings,
            "layers": [convert_layer(lyr, settings, color) for lyr in obj.get("layers", [])],
        }

    def convert_animation(anim: Raw) -> Raw:
        profile = anim.get("profile", "")
        return {
            # Анімації з неіснуючим профілем стара програма не показувала ніде.
            "profile": profile if profile in profiles else profiles[0],
            "version_id": version_id(anim.get("folder_idx", current_index)),
            "duration_ms": anim.get("duration_ms", 100),
            "frames_count": anim.get("frames_count", 1),
            "single_frame": anim.get("single_frame", False),
            "target_frame": anim.get("target_frame", 0),
            "export_format": "gif" if anim.get("export_gif", False) else "webp",
            "objects": [convert_object(obj) for obj in anim.get("objects", [])],
        }

    rules = [
        {"text": rule, "visible": True} if isinstance(rule, str) else rule
        for rule in old.get("sorting_rules", [])
    ]
    if not any(rule.get("text") == base_rule for rule in rules):
        rules.append({"text": base_rule, "visible": True})

    return {
        "schema_version": 2,
        "versions": [
            {"id": version_id(i), "name": f["name"], "path": f["path"]}
            for i, f in enumerate(folders)
        ],
        "profiles": profiles,
        "naming_rules": old.get("naming_rules", {}),
        "sorting_rules": rules,
        "animations": {
            name: convert_animation(anim) for name, anim in old.get("animations", {}).items()
        },
        "session": {"profile": current_profile, "version_id": version_id(current_index)},
    }


def _from_2_to_3(old: Raw) -> Raw:
    """Анімації отримують сталі id, а профіль стає частиною розташування в папках."""

    def convert(name: str, animation: Raw) -> Raw:
        rest = {key: value for key, value in animation.items() if key != "profile"}
        return {"name": name, "location": {"profile": animation["profile"], "path": []}, **rest}

    return {
        **old,
        "schema_version": 3,
        "folders": [],
        "name_separator": ".",
        "animations": {
            f"a{number}": convert(name, animation)
            for number, (name, animation) in enumerate(old["animations"].items(), 1)
        },
        "session": {**old["session"], "expanded": []},
    }


def _from_3_to_4(old: Raw) -> Raw:
    """З'являються теґи."""
    return {
        **old,
        "schema_version": 4,
        "tags": [],
        "animations": {id: {**anim, "tags": []} for id, anim in old["animations"].items()},
    }


def _from_4_to_5(old: Raw) -> Raw:
    """Теґи отримують папки й порядок. Спочатку він той, що й був у списку: за абеткою."""
    alphabet = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"

    def order(tag: str) -> list[int]:
        return [
            ord("а") + alphabet.index(char) if char in alphabet else ord(char)
            for char in tag.lower()
        ]

    rest = {key: value for key, value in old.items() if key != "tags"}
    return {
        **rest,
        "schema_version": 5,
        "tag_groups": [{"name": "", "tags": sorted(old["tags"], key=order)}],
    }


def _from_5_to_6(old: Raw) -> Raw:
    """Правила назв файлів і вирівнювання стають налаштуваннями версії гри."""
    rules = {
        "naming": {
            "separators": "_",
            "split_camel_case": False,
            "frame_position": "end",
            "first_frame": 0,
            "allow_unnumbered": False,
            "use_folders": False,
            "extensions": ["png"],
        },
        "alignment": "bottom",
    }
    return {
        **old,
        "schema_version": 6,
        "versions": [{**version, **rules} for version in old["versions"]],
    }


def _from_6_to_7(old: Raw) -> Raw:
    """З'являється експорт мінімального розміру."""
    trimming = {"enabled": False, "square_ratio": 1.5}
    return {**old, "schema_version": 7, "session": {**old["session"], "trimming": trimming}}


def _from_7_to_8(old: Raw) -> Raw:
    """З'являються фони."""
    background = {
        "enabled": True, "color": "", "scale": 100, "offset_x": 0, "offset_y": 0, "objects": [],
    }  # fmt: skip
    return {
        **old,
        "schema_version": 8,
        "versions": [{**version, "backgrounds_path": ""} for version in old["versions"]],
        "animations": {
            id: {**anim, "background": background} for id, anim in old["animations"].items()
        },
    }


def _from_8_to_9(old: Raw) -> Raw:
    """З'являються стилі шарів."""

    def convert(obj: Raw) -> Raw:
        return {**obj, "layers": [{**layer, "style_id": None} for layer in obj["layers"]]}

    return {**_convert_objects(old, convert), "schema_version": 9, "styles": []}


def _from_9_to_10(old: Raw) -> Raw:
    """З'являється збільшення під час експорту."""
    return {**old, "schema_version": 10, "session": {**old["session"], "export_scale": 1}}


def _from_10_to_11(old: Raw) -> Raw:
    """З'являються стилі об'єктів."""
    converted = _convert_objects(old, lambda obj: {**obj, "style_id": None})
    return {**converted, "schema_version": 11}


def _from_11_to_12(old: Raw) -> Raw:
    """З'являються перемикачі шарів."""
    return {**old, "schema_version": 12, "switches": []}


def _from_12_to_13(old: Raw) -> Raw:
    """Умови перемикачів отримують явний тип; раніше його визначали зірочки й розділювач."""

    def convert(pattern: str) -> Raw:
        inner = pattern.strip("*")
        if inner and not any(char in inner for char in "*?["):
            if pattern == f"*{inner}*":
                return {"match": "contains", "text": inner}
            if pattern == f"{inner}*":
                return {"match": "start", "text": inner}
            if pattern == inner:
                return {"match": "start" if inner[0].isalnum() else "suffix", "text": inner}
        return {"match": "wildcard", "text": pattern}

    return {
        **old,
        "schema_version": 13,
        "switches": [
            {"name": switch["name"], "rules": [convert(p) for p in switch["patterns"]]}
            for switch in old["switches"]
        ],
    }


def _convert_objects(old: Raw, convert: Callable[[Raw], Raw]) -> Raw:
    """Перетворює об'єкти всіх анімацій та їхніх фонів (фони є з формату 8)."""

    def convert_animation(animation: Raw) -> Raw:
        background = animation["background"]
        return {
            **animation,
            "objects": [convert(obj) for obj in animation["objects"]],
            "background": {**background, "objects": [convert(o) for o in background["objects"]]},
        }

    animations = {id: convert_animation(anim) for id, anim in old["animations"].items()}
    return {**old, "animations": animations}


_MIGRATIONS = {
    1: _from_1_to_2,
    2: _from_2_to_3,
    3: _from_3_to_4,
    4: _from_4_to_5,
    5: _from_5_to_6,
    6: _from_6_to_7,
    7: _from_7_to_8,
    8: _from_8_to_9,
    9: _from_9_to_10,
    10: _from_10_to_11,
    11: _from_11_to_12,
    12: _from_12_to_13,
}
