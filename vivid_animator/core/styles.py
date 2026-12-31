"""Стилі шарів: хто з ними пов'язаний, хто розходиться, і правки цього.

Стиль нічого не змінює сам. Шар лише посилається на нього (`Layer.style_id`), а
розбіжність обчислюється щоразу, коли її треба показати. Виправляє її користувач.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from .edits import EditError, NodePath, Objects, required_name, update_layer
from .model import DEFAULT_NAMING, FileNaming, Layer, Project, SpriteObject, Style
from .naming import background_naming, suffix_position


@dataclass(frozen=True)
class LayerRef:
    """Адреса шару в усьому проєкті."""

    animation_id: str
    path: NodePath
    background: bool = False  # чи це шар фону анімації


@dataclass(frozen=True)
class StyledLayer:
    """Шар, пов'язаний зі стилем."""

    ref: LayerRef
    layer: Layer
    style: Style
    deviations: Mapping[str, tuple[Any, Any]]  # налаштування → (є зараз, має бути)


# --- Пошук ---


def deviations(
    layer: Layer, owner: SpriteObject, style: Style | None
) -> dict[str, tuple[Any, Any]]:
    """Налаштування шару, які не збігаються зі стилем: назва → (є зараз, має бути)."""
    if style is None:
        return {}
    settings = layer.effective_settings(owner.settings)
    return {
        name: (getattr(settings, name), value)
        for name, value in style.settings.items()
        if getattr(settings, name) != value
    }


def styled_layers(
    project: Project, animation_ids: Iterable[str] | None = None
) -> Iterator[StyledLayer]:
    """Пов'язані зі стилями шари вказаних анімацій (None – усіх)."""
    for ref, owner, layer in _all_layers(project, animation_ids):
        style = project.style(layer.style_id)
        if style:
            yield StyledLayer(ref, layer, style, deviations(layer, owner, style))


def matching_style(
    key: str, styles: Iterable[Style], naming: FileNaming = DEFAULT_NAMING
) -> Style | None:
    """Стиль, чий суфікс підходить до назви шару найточніше, тобто найдовший."""
    best, best_match = None, (0, -1)
    for style in styles:
        for suffix in style.suffixes:
            position = suffix_position(key, suffix, naming)
            if position is not None and (len(suffix), position) > best_match:
                best, best_match = style, (len(suffix), position)
    return best


def layers_to_link(project: Project, style_id: str) -> list[LayerRef]:
    """Шари без стилю, до назв яких підходить суфікс цього."""
    if not project.style(style_id).suffixes:
        return []
    found = []
    for ref, _, layer in _all_layers(project):
        if project.style(layer.style_id):
            continue
        version = project.version(project.animations[ref.animation_id].version_id)
        naming = version.naming if version else DEFAULT_NAMING
        if ref.background:
            naming = background_naming(naming)
        style = matching_style(layer.key, project.styles, naming)
        if style and style.id == style_id:
            found.append(ref)
    return found


def _all_layers(
    project: Project, animation_ids: Iterable[str] | None = None
) -> Iterator[tuple[LayerRef, SpriteObject, Layer]]:
    for animation_id in project.animations if animation_ids is None else animation_ids:
        for background in (False, True):
            objects = project.animations[animation_id].objects_of(background)
            for i, obj in enumerate(objects):
                for j, layer in enumerate(obj.layers):
                    yield LayerRef(animation_id, NodePath(i, j), background), obj, layer


# --- Правки ---


def set_style(project: Project, style: Style) -> Project:
    """Додає стиль або замінює той, що має такий самий id. Шари лишаються як були."""
    style = replace(style, name=required_name(style.name))
    others = [known for known in project.styles if known.id != style.id]
    if style.name.casefold() in {known.name.casefold() for known in others}:
        raise EditError(f"Стиль «{style.name}» уже є.")
    if not style.settings:
        raise EditError("Стиль має визначати хоч одне налаштування.")
    if len(others) == len(project.styles):
        return replace(project, styles=(*project.styles, style))
    return replace(
        project,
        styles=tuple(style if known.id == style.id else known for known in project.styles),
    )


def delete_style(project: Project, style_id: str) -> Project:
    """Видаляє стиль. Пов'язані шари зберігають вигляд, але стають звичайними."""
    linked = [styled.ref for styled in styled_layers(project) if styled.style.id == style_id]
    project = link_layers(project, linked, None)
    return replace(project, styles=tuple(s for s in project.styles if s.id != style_id))


def link_layers(project: Project, refs: Iterable[LayerRef], style_id: str | None) -> Project:
    """Пов'язує шари зі стилем, не змінюючи їхніх налаштувань."""
    return _update_layers(project, refs, lambda layer: replace(layer, style_id=style_id))


def restore_styles(project: Project, refs: Iterable[LayerRef]) -> Project:
    """Повертає шарам значення їхніх стилів."""
    return _update_layers(
        project, refs, lambda layer: with_style(layer, project.style(layer.style_id))
    )


def apply_style(
    objects: Objects, path: NodePath, style_id: str | None, styles: Iterable[Style]
) -> Objects:
    """Замінює стиль шару або всіх шарів об'єкта. None – знімає стиль."""
    known = {style.id: style for style in styles}
    layers = range(len(objects[path.object].layers)) if path.layer is None else [path.layer]
    for index in layers:
        objects = update_layer(
            objects,
            NodePath(path.object, index),
            lambda layer: with_style(layer, known.get(style_id), known.get(layer.style_id)),
        )
    return objects


def with_style(layer: Layer, style: Style | None, previous: Style | None = None) -> Layer:
    """Надає шару стиль і його значення. None – лишає без стилю.

    Значення попереднього стилю `previous` зникають, і шар знову успадковує їх від
    об'єкта. Ті, що після надання стилю змінили вручну, лишаються.
    """
    given = previous.settings if previous else {}
    overrides = {
        name: value
        for name, value in layer.overrides.items()
        if name not in given or given[name] != value
    }
    if style is None:
        return replace(layer, style_id=None, overrides=overrides)
    return replace(layer, style_id=style.id, overrides={**overrides, **style.settings})


def _update_layers(
    project: Project, refs: Iterable[LayerRef], update: Callable[[Layer], Layer]
) -> Project:
    animations = dict(project.animations)
    for ref in refs:
        animation = animations[ref.animation_id]
        objects = update_layer(animation.objects_of(ref.background), ref.path, update)
        animations[ref.animation_id] = animation.with_objects(objects, ref.background)
    return replace(project, animations=animations)
