"""Перетворення між моделлю та вмістом JSON-файлу (поточний формат)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from ..core.model import (
    SETTING_NAMES,
    Animation,
    Document,
    GameVersion,
    Layer,
    LayerSettings,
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
        "animations": {name: asdict(anim) for name, anim in project.animations.items()},
        "session": asdict(document.session),
    }


def decode(raw: Raw) -> Document:
    versions = tuple(GameVersion(**version) for version in raw["versions"])
    profiles = tuple(raw["profiles"])
    if not profiles:
        raise ValueError("у базі немає жодного профілю")

    session = Session(**raw["session"])
    if session.profile not in profiles:
        session = Session(profiles[0], session.version_id)
    if session.version_id not in {v.id for v in versions}:
        session = Session(session.profile, versions[0].id if versions else None)

    return Document(
        project=Project(
            versions=versions,
            profiles=profiles,
            animations={name: _animation(anim) for name, anim in raw["animations"].items()},
            naming_rules=dict(raw["naming_rules"]),
            sorting_rules=tuple(SortingRule(**rule) for rule in raw["sorting_rules"]),
        ),
        session=session,
    )


def _animation(raw: Raw) -> Animation:
    return Animation(**{**raw, "objects": tuple(_object(obj) for obj in raw["objects"])})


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
