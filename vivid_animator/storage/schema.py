"""Перетворення між моделлю та вмістом JSON-файлу (поточний формат)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
from typing import Any

from ..core.edits import with_all_folders
from ..core.model import (
    SETTING_NAMES,
    Animation,
    Document,
    GameVersion,
    Layer,
    LayerSettings,
    Location,
    Project,
    Session,
    SortingRule,
    SpriteObject,
)
from .migrations import SCHEMA_VERSION

Raw = dict[str, Any]


def encode(document: Document) -> Raw:
    project = document.project
    return {
        "schema_version": SCHEMA_VERSION,
        "versions": [asdict(version) for version in project.versions],
        "profiles": list(project.profiles),
        "naming_rules": dict(project.naming_rules),
        "sorting_rules": [asdict(rule) for rule in project.sorting_rules],
        "name_separator": project.name_separator,
        "folders": _encode_locations(project.folders),
        "tags": sorted(project.tags),
        "animations": {
            id: {**asdict(anim), "tags": sorted(anim.tags)}
            for id, anim in project.animations.items()
        },
        "session": {
            **asdict(document.session),
            "expanded": _encode_locations(document.session.expanded),
        },
    }


def decode(raw: Raw) -> Document:
    versions = tuple(GameVersion(**version) for version in raw["versions"])
    profiles = tuple(raw["profiles"])
    if not profiles:
        raise ValueError("у базі немає жодного профілю")

    session = raw["session"]
    profile, version_id = session["profile"], session["version_id"]
    if profile not in profiles:
        profile = profiles[0]
    if version_id not in {v.id for v in versions}:
        version_id = versions[0].id if versions else None

    animations = {id: _animation(anim) for id, anim in raw["animations"].items()}
    project = Project(
        versions=versions,
        profiles=profiles,
        folders=frozenset(_location(folder) for folder in raw["folders"]),
        animations=animations,
        name_separator=raw["name_separator"],
        tags=frozenset(raw["tags"]).union(*(anim.tags for anim in animations.values())),
        naming_rules=dict(raw["naming_rules"]),
        sorting_rules=tuple(SortingRule(**rule) for rule in raw["sorting_rules"]),
    )
    return Document(
        project=with_all_folders(project),
        session=Session(
            profile, version_id, frozenset(_location(folder) for folder in session["expanded"])
        ),
    )


def _encode_locations(locations: Iterable[Location]) -> list[Raw]:
    ordered = sorted(locations, key=lambda location: (location.profile, location.path))
    return [asdict(location) for location in ordered]


def _location(raw: Raw) -> Location:
    return Location(raw["profile"], tuple(raw["path"]))


def _animation(raw: Raw) -> Animation:
    return Animation(
        **{
            **raw,
            "location": _location(raw["location"]),
            "tags": frozenset(raw["tags"]),
            "objects": tuple(_object(obj) for obj in raw["objects"]),
        }
    )


def _object(raw: Raw) -> SpriteObject:
    return SpriteObject(
        **{
            **raw,
            "settings": LayerSettings(**raw["settings"]),
            "layers": tuple(_layer(layer) for layer in raw["layers"]),
        }
    )


def _layer(raw: Raw) -> Layer:
    unknown = set(raw["overrides"]) - set(SETTING_NAMES)
    if unknown:
        raise ValueError(f"невідомі налаштування шару: {', '.join(sorted(unknown))}")
    return Layer(**raw)
