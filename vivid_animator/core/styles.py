"""Стилі: які об'єкти й шари з ними пов'язані, хто розходиться, і правки цього.

Стиль нічого не змінює сам. Об'єкт або шар лише посилається на нього (`style_id`), а
розбіжність обчислюється щоразу, коли її треба показати. Виправляє її користувач.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from .edits import EditError, NodePath, Objects, required_name, update_node
from .model import (
    DEFAULT_NAMING,
    SETTING_NAMES,
    Animation,
    FileNaming,
    Layer,
    LayerSettings,
    Project,
    SpriteObject,
    Style,
)
from .naming import background_naming, suffix_position


@dataclass(frozen=True)
class NodeRef:
    """Адреса об'єкта або шару в усьому проєкті."""

    animation_id: str
    path: NodePath
    background: bool = False  # чи це фон анімації


@dataclass(frozen=True)
class StyledNode:
    """Об'єкт або шар, пов'язаний зі стилем."""

    ref: NodeRef
    node: SpriteObject | Layer
    style: Style
    deviations: Mapping[str, tuple[Any, Any]]  # налаштування → (є зараз, має бути)


# --- Пошук ---


def deviations(settings: LayerSettings, style: Style | None) -> dict[str, tuple[Any, Any]]:
    """Налаштування, які не збігаються зі стилем: назва → (є зараз, має бути).

    Для шару `settings` – те, з чим його малюють, а не лише власні значення.
    """
    if style is None:
        return {}
    return {
        name: (getattr(settings, name), value)
        for name, value in style.settings.items()
        if getattr(settings, name) != value
    }


def styled_nodes(
    project: Project, animation_ids: Iterable[str] | None = None
) -> Iterator[StyledNode]:
    """Пов'язані зі стилями об'єкти й шари вказаних анімацій (None – усіх)."""
    for ref, owner, node in _all_nodes(project, animation_ids):
        style = project.style(node.style_id)
        if style:
            settings = owner.settings
            if node is not owner:
                settings = node.effective_settings(settings)
            yield StyledNode(ref, node, style, deviations(settings, style))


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


def layers_to_link(project: Project, style_id: str) -> list[NodeRef]:
    """Шари без стилю, до назв яких підходить суфікс цього."""
    if not project.style(style_id).suffixes:
        return []
    found = []
    for ref, _, layer in _all_nodes(project):
        if ref.path.layer is None or project.style(layer.style_id):
            continue
        version = project.version(project.animations[ref.animation_id].version_id)
        naming = version.naming if version else DEFAULT_NAMING
        if ref.background:
            naming = background_naming(naming)
        style = matching_style(layer.key, project.styles, naming)
        if style and style.id == style_id:
            found.append(ref)
    return found


def _all_nodes(
    project: Project, animation_ids: Iterable[str] | None = None
) -> Iterator[tuple[NodeRef, SpriteObject, SpriteObject | Layer]]:
    """Адреса, об'єкт і вузол: сам цей об'єкт або його шар."""
    for animation_id in project.animations if animation_ids is None else animation_ids:
        for background in (False, True):
            objects = project.animations[animation_id].objects_of(background)
            for i, obj in enumerate(objects):
                yield NodeRef(animation_id, NodePath(i), background), obj, obj
                for j, layer in enumerate(obj.layers):
                    yield NodeRef(animation_id, NodePath(i, j), background), obj, layer


# --- Правки ---


def set_style(project: Project, style: Style) -> Project:
    """Додає стиль або замінює той, що має такий самий id. Пов'язане з ним не змінюється."""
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
    """Видаляє стиль. Пов'язані об'єкти й шари зберігають вигляд, але стають звичайними."""
    linked = [styled.ref for styled in styled_nodes(project) if styled.style.id == style_id]
    project = link_nodes(project, linked, None)
    return replace(project, styles=tuple(s for s in project.styles if s.id != style_id))


def link_nodes(project: Project, refs: Iterable[NodeRef], style_id: str | None) -> Project:
    """Пов'язує об'єкти й шари зі стилем, не змінюючи їхніх налаштувань."""
    return _update_nodes(project, refs, lambda node: replace(node, style_id=style_id))


def restore_styles(project: Project, refs: Iterable[NodeRef]) -> Project:
    """Повертає об'єктам і шарам значення їхніх стилів."""
    return _update_nodes(project, refs, lambda node: with_style(node, project.style(node.style_id)))


def linked_nodes(project: Project, style: Style, animation_id: str) -> list[NodeRef]:
    """Об'єкти й шари анімації, пов'язані зі стилем."""
    known = replace(project, styles=(style,))
    return [styled.ref for styled in styled_nodes(known, [animation_id])]


def with_changed_style(project: Project, style: Style, animation_id: str) -> Animation:
    """Анімація, у якій усе пов'язане зі стилем уже відповідає його новим значенням."""
    refs = linked_nodes(project, style, animation_id)
    return restore_styles(replace(project, styles=(style,)), refs).animations[animation_id]


def apply_style(
    objects: Objects, paths: Iterable[NodePath], style_id: str | None, styles: Iterable[Style]
) -> Objects:
    """Замінює стиль указаних об'єктів і шарів. None – знімає стиль."""
    known = {style.id: style for style in styles}
    for path in paths:
        objects = update_node(
            objects,
            path,
            lambda node: with_style(node, known.get(style_id), known.get(node.style_id)),
        )
    return objects


def with_style(
    node: SpriteObject | Layer, style: Style | None, previous: Style | None = None
) -> Any:
    """Надає об'єкту або шару стиль і його значення. None – лишає без стилю."""
    style_id = style.id if style else None
    if isinstance(node, Layer):
        overrides = restyled(node.overrides, style, previous)
        return replace(node, style_id=style_id, overrides=overrides)
    values = {name: getattr(node.settings, name) for name in SETTING_NAMES}
    settings = LayerSettings(**restyled(values, style, previous))
    return replace(node, style_id=style_id, settings=settings)


def restyled(
    values: Mapping[str, Any], style: Style | None, previous: Style | None = None
) -> dict[str, Any]:
    """Власні значення об'єкта чи шару після заміни стилю `previous` на `style`.

    Значення попереднього стилю зникають: шар знову успадковує їх від об'єкта, а об'єкт
    отримує типові. Ті, що після надання стилю змінили вручну, лишаються.
    """
    given = previous.settings if previous else {}
    kept = {
        name: value for name, value in values.items() if name not in given or given[name] != value
    }
    return {**kept, **(style.settings if style else {})}


def _update_nodes(
    project: Project, refs: Iterable[NodeRef], update: Callable[[Any], Any]
) -> Project:
    animations = dict(project.animations)
    for ref in refs:
        animation = animations[ref.animation_id]
        objects = update_node(animation.objects_of(ref.background), ref.path, update)
        animations[ref.animation_id] = animation.with_objects(objects, ref.background)
    return replace(project, animations=animations)
