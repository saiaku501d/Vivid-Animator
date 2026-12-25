"""Усі правки проєкту: чисті функції, що беруть старий стан і повертають новий."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from .model import (
    OBJECT_COLORS,
    Animation,
    GameVersion,
    Layer,
    LayerSettings,
    Project,
    SortingRule,
    SpriteObject,
)

Objects = tuple[SpriteObject, ...]


class EditError(Exception):
    """Правка неможлива; текст показується користувачу."""


# --- Анімації ---


def add_animation(project: Project, name: str, animation: Animation) -> Project:
    name = _new_animation_name(project, name)
    return replace(project, animations={**project.animations, name: animation})


def rename_animation(project: Project, old: str, new: str) -> Project:
    if new.strip() == old:
        return project
    new = _new_animation_name(project, new)
    animations = {new if n == old else n: anim for n, anim in project.animations.items()}
    return replace(project, animations=animations)


def delete_animation(project: Project, name: str) -> Project:
    animations = {n: anim for n, anim in project.animations.items() if n != name}
    return replace(project, animations=animations)


def update_animation(project: Project, name: str, **changes: Any) -> Project:
    animation = replace(project.animations[name], **changes)
    last_frame = max(0, animation.frames_count - 1)
    if animation.target_frame > last_frame:
        animation = replace(animation, target_frame=last_frame)
    return replace(project, animations={**project.animations, name: animation})


def _new_animation_name(project: Project, name: str) -> str:
    name = name.strip()
    if not name:
        raise EditError("Назва не може бути порожньою.")
    if name in project.animations:
        raise EditError("Така анімація вже існує!")
    return name


# --- Профілі ---


def add_profile(project: Project, name: str) -> Project:
    return replace(project, profiles=(*project.profiles, _new_profile_name(project, name)))


def rename_profile(project: Project, old: str, new: str) -> Project:
    if new.strip() == old:
        return project
    new = _new_profile_name(project, new)
    return replace(
        project,
        profiles=tuple(new if p == old else p for p in project.profiles),
        animations=_map_animations(
            project, lambda a: replace(a, profile=new) if a.profile == old else a
        ),
    )


def delete_profile(project: Project, name: str) -> Project:
    """Видаляє профіль разом з усіма його анімаціями."""
    if len(project.profiles) <= 1:
        raise EditError("Не можна видалити єдиний існуючий профіль!")
    return replace(
        project,
        profiles=tuple(p for p in project.profiles if p != name),
        animations={n: a for n, a in project.animations.items() if a.profile != name},
    )


def _new_profile_name(project: Project, name: str) -> str:
    name = name.strip()
    if not name:
        raise EditError("Назва не може бути порожньою.")
    if name in project.profiles:
        raise EditError("Такий профіль вже існує!")
    return name


# --- Версії гри ---


def new_version(name: str, path: str) -> GameVersion:
    return GameVersion(uuid.uuid4().hex[:8], name, path)


def add_version(project: Project, version: GameVersion) -> Project:
    return replace(project, versions=(*project.versions, version))


def update_version(project: Project, version_id: str, name: str, path: str) -> Project:
    updated = GameVersion(version_id, name, path)
    return replace(
        project, versions=tuple(updated if v.id == version_id else v for v in project.versions)
    )


def delete_version(project: Project, version_id: str) -> Project:
    """Видаляє версію. Її анімації переходять на першу з решти."""
    versions = tuple(v for v in project.versions if v.id != version_id)
    fallback = versions[0].id if versions else None
    return replace(
        project,
        versions=versions,
        animations=_map_animations(
            project, lambda a: replace(a, version_id=fallback) if a.version_id == version_id else a
        ),
    )


# --- Правила ---


def set_naming_rules(project: Project, rules: Mapping[str, str]) -> Project:
    return replace(project, naming_rules=dict(rules))


def set_sorting_rules(project: Project, rules: tuple[SortingRule, ...]) -> Project:
    return replace(project, sorting_rules=tuple(rules))


# --- Об'єкти й шари всередині анімації ---


@dataclass(frozen=True)
class NodePath:
    """Адреса вузла дерева: об'єкт або (якщо задано `layer`) шар у ньому."""

    object: int
    layer: int | None = None


def add_object(objects: Objects, new: SpriteObject) -> Objects:
    color = OBJECT_COLORS[len(objects) % len(OBJECT_COLORS)]
    return (*objects, replace(new, color=color))


def replace_object(objects: Objects, index: int, new: SpriteObject) -> Objects:
    return (*objects[:index], new, *objects[index + 1 :])


def set_node_enabled(objects: Objects, path: NodePath, enabled: bool) -> Objects:
    if path.layer is None:
        return replace_object(objects, path.object, replace(objects[path.object], enabled=enabled))
    return _update_layer(objects, path, lambda layer: replace(layer, enabled=enabled))


def clear_overrides(objects: Objects, path: NodePath) -> Objects:
    """Скидає власні налаштування шару: далі він повністю успадковує об'єкт."""
    return _update_layer(objects, path, lambda layer: replace(layer, overrides={}))


def remove_node(objects: Objects, path: NodePath) -> Objects:
    if path.layer is None:
        return (*objects[: path.object], *objects[path.object + 1 :])
    return _take_layer(objects, path)[0]


def move_object(objects: Objects, source: int, target: int) -> Objects:
    """Переставляє об'єкт перед тим, що стояв на місці `target`."""
    rest = [obj for i, obj in enumerate(objects) if i != source]
    rest.insert(target - (source < target), objects[source])
    return tuple(rest)


def move_layer(objects: Objects, source: NodePath, target_object: int, position: int) -> Objects:
    """Переносить шар у `target_object` перед шаром, що стояв на місці `position`."""
    if target_object == source.object and source.layer < position:
        position -= 1
    objects, layer = _take_layer(objects, source)
    target = objects[target_object]
    layers = (*target.layers[:position], layer, *target.layers[position:])
    return replace_object(objects, target_object, replace(target, layers=layers))


def detach_layer(objects: Objects, source: NodePath, target: int) -> Objects:
    """Робить із шару окремий об'єкт. Вигляд шару при цьому не змінюється."""
    settings: LayerSettings = _layer(objects, source).effective_settings(
        objects[source.object].settings
    )
    objects, layer = _take_layer(objects, source)
    detached = SpriteObject(
        name=f"[Окремий шар] {layer.name}",
        pattern=layer.key,
        color=layer.color,
        allow_duplicates=True,
        settings=settings,
        layers=(replace(layer, overrides={}),),
    )
    return (*objects[:target], detached, *objects[target:])


def _layer(objects: Objects, path: NodePath) -> Layer:
    return objects[path.object].layers[path.layer]


def _update_layer(objects: Objects, path: NodePath, update: Callable[[Layer], Layer]) -> Objects:
    obj = objects[path.object]
    layers = tuple(update(lyr) if i == path.layer else lyr for i, lyr in enumerate(obj.layers))
    return replace_object(objects, path.object, replace(obj, layers=layers))


def _take_layer(objects: Objects, path: NodePath) -> tuple[Objects, Layer]:
    obj = objects[path.object]
    layers = (*obj.layers[: path.layer], *obj.layers[path.layer + 1 :])
    return replace_object(objects, path.object, replace(obj, layers=layers)), _layer(objects, path)


def _map_animations(
    project: Project, update: Callable[[Animation], Animation]
) -> dict[str, Animation]:
    return {name: update(animation) for name, animation in project.animations.items()}
