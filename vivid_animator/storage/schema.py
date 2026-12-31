"""Перетворення між моделлю та вмістом JSON-файлу (поточний формат)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
from typing import Any

from ..core.edits import with_all_folders
from ..core.model import (
    SETTING_NAMES,
    Alignment,
    Animation,
    Background,
    Document,
    FileNaming,
    FramePosition,
    GameVersion,
    Layer,
    LayerSettings,
    LayerSwitch,
    Location,
    NameMatch,
    NameRule,
    Project,
    Session,
    SortingRule,
    SpriteObject,
    Style,
    TagGroup,
    Trimming,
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
        "styles": [asdict(style) for style in project.styles],
        "switches": [asdict(switch) for switch in project.switches],
        "name_separator": project.name_separator,
        "folders": _encode_locations(project.folders),
        "tag_groups": [asdict(group) for group in project.tag_groups],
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
    versions = tuple(_version(version) for version in raw["versions"])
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
        tag_groups=_tag_groups(raw["tag_groups"], animations.values()),
        naming_rules=dict(raw["naming_rules"]),
        sorting_rules=tuple(SortingRule(**rule) for rule in raw["sorting_rules"]),
        styles=tuple(_style(style) for style in raw["styles"]),
        switches=tuple(_switch(switch) for switch in raw["switches"]),
    )
    return Document(
        project=with_all_folders(project),
        session=Session(
            profile,
            version_id,
            frozenset(_location(folder) for folder in session["expanded"]),
            Trimming(**session["trimming"]),
            session["export_scale"],
        ),
    )


def _version(raw: Raw) -> GameVersion:
    naming = raw["naming"]
    return GameVersion(
        **{
            **raw,
            "naming": FileNaming(
                **{
                    **naming,
                    "frame_position": FramePosition(naming["frame_position"]),
                    "extensions": tuple(naming["extensions"]),
                }
            ),
            "alignment": Alignment(raw["alignment"]),
        }
    )


def _tag_groups(raw: list[Raw], animations: Iterable[Animation]) -> tuple[TagGroup, ...]:
    groups = [TagGroup(group["name"], tuple(group["tags"])) for group in raw]
    known = {tag for group in groups for tag in group.tags}
    unknown = {tag for animation in animations for tag in animation.tags} - known
    loose = [tag for group in groups if not group.name for tag in group.tags]
    named = (group for group in groups if group.name)
    return (*named, TagGroup("", (*loose, *sorted(unknown))))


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
            "objects": _objects(raw["objects"]),
            "background": Background(
                **{**raw["background"], "objects": _objects(raw["background"]["objects"])}
            ),
        }
    )


def _objects(raw: list[Raw]) -> tuple[SpriteObject, ...]:
    return tuple(_object(obj) for obj in raw)


def _object(raw: Raw) -> SpriteObject:
    return SpriteObject(
        **{
            **raw,
            "settings": LayerSettings(**raw["settings"]),
            "layers": tuple(_layer(layer) for layer in raw["layers"]),
        }
    )


def _layer(raw: Raw) -> Layer:
    _check_settings(raw["overrides"])
    return Layer(**raw)


def _style(raw: Raw) -> Style:
    _check_settings(raw["settings"])
    return Style(**{**raw, "suffixes": tuple(raw["suffixes"])})


def _switch(raw: Raw) -> LayerSwitch:
    rules = (NameRule(NameMatch(rule["match"]), rule["text"]) for rule in raw["rules"])
    return LayerSwitch(raw["name"], tuple(rules))


def _check_settings(settings: Raw) -> None:
    unknown = set(settings) - set(SETTING_NAMES)
    if unknown:
        raise ValueError(f"невідомі налаштування шару: {', '.join(sorted(unknown))}")
