"""Усі правки проєкту: чисті функції, що беруть старий стан і повертають новий."""

from __future__ import annotations

import glob
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from .model import (
    OBJECT_COLORS,
    SETTING_NAMES,
    Alignment,
    Animation,
    Background,
    FileNaming,
    GameVersion,
    Layer,
    Location,
    Project,
    SortingRule,
    SpriteObject,
    TagGroup,
)
from .naming import parser

Objects = tuple[SpriteObject, ...]


class EditError(Exception):
    """Правка неможлива; текст показується користувачу."""


# --- Анімації ---


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def add_animation(project: Project, animation_id: str, animation: Animation) -> Project:
    animation = replace(animation, name=required_name(animation.name))
    return _checked(replace(project, animations={**project.animations, animation_id: animation}))


def rename_animation(project: Project, animation_id: str, name: str) -> Project:
    return _checked(update_animation(project, animation_id, name=required_name(name)))


def update_animation(project: Project, animation_id: str, **changes: Any) -> Project:
    animation = replace(project.animations[animation_id], **changes)
    last_frame = max(0, animation.frames_count - 1)
    if animation.target_frame > last_frame:
        animation = replace(animation, target_frame=last_frame)
    return replace(project, animations={**project.animations, animation_id: animation})


def set_background(project: Project, ids: Iterable[str], background: Background) -> Project:
    changed = {id: replace(project.animations[id], background=background) for id in ids}
    return replace(project, animations={**project.animations, **changed})


# --- Папки ---


@dataclass(frozen=True)
class Items:
    """Вибрані в списку анімації (за id) та папки."""

    animations: tuple[str, ...] = ()
    folders: tuple[Location, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.animations or self.folders)

    def outermost(self, project: Project) -> Items:
        """Без того, що й так лежить в інших вибраних папках."""
        folders = [
            f for f in self.folders if not any(o != f and o.contains(f) for o in self.folders)
        ]
        animations = [
            id
            for id in self.animations
            if not any(f.contains(project.animations[id].location) for f in folders)
        ]
        return Items(tuple(animations), tuple(folders))

    def all_animations(self, project: Project) -> list[str]:
        """Id усіх охоплених анімацій, зокрема вкладених у папки."""
        inside = [id for folder in self.folders for id in project.animations_in(folder)]
        return list(dict.fromkeys((*self.animations, *inside)))


def add_folder(project: Project, folder: Location) -> Project:
    folder = folder.parent.child(required_name(folder.name))
    if folder in project.folders:
        raise EditError(f"Папка «{folder.name}» тут уже є.")
    return _checked(replace(project, folders=project.folders | {folder}))


def rename_folder(project: Project, folder: Location, name: str) -> Project:
    """Перейменовує папку разом з її головною анімацією (див. `Animation.is_main`)."""
    renamed = folder.parent.child(required_name(name))
    if renamed == folder:
        return project
    if renamed in project.folders:
        raise EditError(f"Папка «{renamed.name}» тут уже є.")
    main = [id for id, a in project.animations.items() if a.location == folder and a.is_main]
    project = _relocate(project, folder, renamed)
    for animation_id in main:
        project = update_animation(project, animation_id, name=renamed.name)
    return _checked(project)


def move_items(project: Project, items: Items, target: Location) -> Project:
    """Переносить вибране в `target`. Папки з однаковою назвою об'єднуються."""
    items = items.outermost(project)
    for folder in items.folders:
        if folder.contains(target):
            raise EditError(f"Папку «{folder.name}» не можна перенести в неї саму.")
        project = _relocate(project, folder, target.child(folder.name))
    for animation_id in items.animations:
        project = update_animation(project, animation_id, location=target)
    return _checked(project)


def delete_items(project: Project, items: Items) -> Project:
    """Видаляє вибране; папки – разом з усім вмістом."""
    doomed = set(items.all_animations(project))
    return replace(
        project,
        folders=frozenset(
            f for f in project.folders if not any(d.contains(f) for d in items.folders)
        ),
        animations={id: anim for id, anim in project.animations.items() if id not in doomed},
    )


def distribute_by_name(
    project: Project,
    separator: str,
    profile: str | None = None,
    max_depth: int | None = None,
) -> Project:
    """Розкладає анімації в папки за частинами назви: "А.Б.В" → папка А / Б, назва "В".

    `profile` None – в усіх профілях. Глибше за `max_depth` папок не буде: решта частин
    лишається в назві, а наявні глибші папки згортаються в назви так само.
    Анімація, що називається як папка, стає в ній головною (див. `Animation.is_main`).
    Назви з порожніми частинами ("А..Б") не діляться.
    """
    if not separator:
        raise EditError("Вкажіть роздільник.")
    if not project.folders:
        # Повні назви, а отже й імена файлів експорту, лишаться такими, як були.
        project = replace(project, name_separator=separator)

    def in_scope(location: Location) -> bool:
        return profile is None or location.profile == profile

    def split(animation: Animation) -> tuple[tuple[str, ...], list[str]]:
        """Папки, у яких анімація лежить зараз, і частини її назви."""
        path = animation.location.path
        parts = animation.name.split(separator)
        if animation.is_main or not all(part.strip() for part in parts):
            parts = [animation.name]
        return (path[:-1] if animation.is_main else path), parts

    def place(animation: Animation) -> Animation:
        if not in_scope(animation.location):
            return animation
        folders, parts = split(animation)
        path = (*folders, *parts[:-1])[:max_depth]
        while True:
            if len(path) >= len(folders):
                name = separator.join(parts[len(path) - len(folders) :])
            else:
                name = project.name_separator.join((*folders[len(path) :], animation.name))
            placed = replace(animation, name=name, location=replace(animation.location, path=path))
            if not placed.is_main:
                return placed
            path = path[:-1]  # "А.А" – не головна анімація папки "А", а окрема назва

    folders = frozenset(
        folder
        for folder in project.folders
        if not in_scope(folder) or folder.path == folder.path[:max_depth]
    )
    placed = with_all_folders(
        replace(project, folders=folders, animations=_map_animations(project, place))
    )

    def put_into_own_folder(animation_id: str, animation: Animation) -> Animation:
        path, parts = split(project.animations[animation_id])
        own = replace(animation.location, path=(*path, *parts))
        if not in_scope(own) or own not in placed.folders:
            return animation
        return replace(animation, name=own.name, location=own)

    animations = {id: put_into_own_folder(id, anim) for id, anim in placed.animations.items()}
    return _checked(replace(placed, animations=animations))


# --- Теґи ---


def add_tags(project: Project, tags: Iterable[str], group: str = "") -> Project:
    """Додає нові теґи в кінець папки `group`; порожня назва – поза папками."""
    for tag in tags:
        new = _new_tag(project, tag)
        project = _map_tag_groups(
            project, lambda g, new=new: (*g.tags, new) if g.name == group else g.tags
        )
    return project


def rename_tag(project: Project, old: str, new: str) -> Project:
    """Перейменовує теґ; анімації, що його мали, матимуть і новий."""
    new = _new_tag(project, new, instead_of=old)
    tagged = [id for id, anim in project.animations.items() if old in project.tags_of(anim)]
    project = _map_tag_groups(project, lambda g: [new if tag == old else tag for tag in g.tags])
    return change_tags(_without_manual_tags(project, {old}), tagged, add=[new])


def delete_tags(project: Project, tags: Collection[str]) -> Project:
    project = _map_tag_groups(project, lambda g: [tag for tag in g.tags if tag not in tags])
    return _without_manual_tags(project, tags)


def change_tags(
    project: Project,
    animation_ids: Iterable[str],
    add: Collection[str] = (),
    remove: Collection[str] = (),
) -> Project:
    """Призначає і знімає теґи вручну. Теґ, що є в самій назві, зняти не можна."""
    known = project.tags
    project = add_tags(project, [tag for tag in add if tag not in known])
    animations = dict(project.animations)
    for animation_id in animation_ids:
        animation = animations[animation_id]
        animation = replace(animation, tags=animation.tags.difference(remove))
        missing = frozenset(add).difference(project.tags_of(animation))
        animations[animation_id] = replace(animation, tags=animation.tags | missing)
    return replace(project, animations=animations)


def _without_manual_tags(project: Project, tags: Collection[str]) -> Project:
    animations = _map_animations(
        project,
        lambda a: a if a.tags.isdisjoint(tags) else replace(a, tags=a.tags.difference(tags)),
    )
    return replace(project, animations=animations)


def _new_tag(project: Project, tag: str, instead_of: str | None = None) -> str:
    tag = required_name(tag)
    taken = {known.casefold() for known in project.tags if known != instead_of}
    if tag.casefold() in taken:
        raise EditError(f"Теґ «{tag}» уже є.")
    return tag


# --- Папки й порядок теґів ---


def add_tag_group(project: Project, name: str, tags: Collection[str] = ()) -> Project:
    """Нова папка теґів, у яку одразу потрапляють `tags`."""
    name = _new_tag_group(project, name)
    *named, loose = project.tag_groups
    project = replace(project, tag_groups=(*named, TagGroup(name), loose))
    return move_tags(project, tags, name)


def rename_tag_group(project: Project, old: str, new: str) -> Project:
    new = _new_tag_group(project, new, instead_of=old)
    groups = (replace(g, name=new) if g.name == old else g for g in project.tag_groups)
    return replace(project, tag_groups=tuple(groups))


def delete_tag_groups(project: Project, names: Collection[str]) -> Project:
    """Видаляє папки; теґи з них лишаються поза папками."""
    freed = [tag for g in project.tag_groups if g.name in names for tag in g.tags]
    project = move_tags(project, freed, "")
    return replace(project, tag_groups=tuple(g for g in project.tag_groups if g.name not in names))


def move_tags(
    project: Project, tags: Collection[str], group: str, index: int | None = None
) -> Project:
    """Ставить теґи в папку `group` перед тим, що зараз на позиції `index` (None – в кінець)."""
    moved = [tag for tag in project.tags if tag in tags]

    def rearrange(g: TagGroup) -> list[str]:
        if g.name != group:
            return _without(g.tags, moved)
        position = len(g.tags) if index is None else index
        return [*_without(g.tags[:position], moved), *moved, *_without(g.tags[position:], moved)]

    return _map_tag_groups(project, rearrange)


def move_tag_groups(project: Project, names: Collection[str], index: int) -> Project:
    """Ставить папки теґів перед тією, що зараз на позиції `index`."""
    *named, loose = project.tag_groups
    moved = [g for g in named if g.name in names]
    before, after = _without(named[:index], moved), _without(named[index:], moved)
    return replace(project, tag_groups=(*before, *moved, *after, loose))


def _map_tag_groups(project: Project, tags_of: Callable[[TagGroup], Iterable[str]]) -> Project:
    groups = (replace(group, tags=tuple(tags_of(group))) for group in project.tag_groups)
    return replace(project, tag_groups=tuple(groups))


def _new_tag_group(project: Project, name: str, instead_of: str | None = None) -> str:
    name = required_name(name)
    taken = {g.name.casefold() for g in project.tag_groups if g.name != instead_of}
    if name.casefold() in taken:
        raise EditError(f"Папка теґів «{name}» уже є.")
    return name


def _without(items: Iterable[Any], excluded: Collection[Any]) -> list[Any]:
    return [item for item in items if item not in excluded]


# --- Спільне для папок і назв ---


def _relocate(project: Project, source: Location, target: Location) -> Project:
    return replace(
        project,
        folders=frozenset(folder.moved(source, target) for folder in project.folders),
        animations=_map_animations(
            project, lambda a: replace(a, location=a.location.moved(source, target))
        ),
    )


def _checked(project: Project) -> Project:
    """Додає папки, яких бракує, і стежить, щоб повні назви не повторювалися."""
    seen: dict[str, Animation] = {}
    for animation in project.animations.values():
        name = project.full_name(animation)
        if name in seen:
            raise EditError(
                f"Анімація «{name}» уже існує (профіль «{seen[name].location.profile}»)."
            )
        seen[name] = animation
    return with_all_folders(project)


def with_all_folders(project: Project) -> Project:
    used = (*project.folders, *{anim.location for anim in project.animations.values()})
    folders = frozenset(folder for location in used for folder in location.with_parents())
    return replace(project, folders=folders)


def required_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise EditError("Назва не може бути порожньою.")
    return name


# --- Профілі ---


def add_profile(project: Project, name: str) -> Project:
    return replace(project, profiles=(*project.profiles, _new_profile_name(project, name)))


def rename_profile(project: Project, old: str, new: str) -> Project:
    if new.strip() == old:
        return project
    new = _new_profile_name(project, new)
    project = replace(project, profiles=tuple(new if p == old else p for p in project.profiles))
    return _relocate(project, Location(old), Location(new))


def delete_profile(project: Project, name: str) -> Project:
    """Видаляє профіль разом з усіма його папками й анімаціями."""
    if len(project.profiles) <= 1:
        raise EditError("Не можна видалити єдиний існуючий профіль!")
    project = delete_items(project, Items(folders=(Location(name),)))
    return replace(project, profiles=tuple(p for p in project.profiles if p != name))


def _new_profile_name(project: Project, name: str) -> str:
    name = required_name(name)
    if name in project.profiles:
        raise EditError("Такий профіль вже існує!")
    return name


# --- Версії гри ---


def new_version(
    name: str, path: str, like: GameVersion | None = None, *, backgrounds_path: str = ""
) -> GameVersion:
    """Нова версія з правилами `like`: здебільшого це та сама гра."""
    version = GameVersion(new_id(), name, path, backgrounds_path=backgrounds_path)
    return replace(version, naming=like.naming, alignment=like.alignment) if like else version


def add_version(project: Project, version: GameVersion) -> Project:
    return replace(project, versions=(*project.versions, version))


def update_version(project: Project, version_id: str, **changes: Any) -> Project:
    return _update_versions(project, {version_id}, **changes)


def set_version_rules(
    project: Project, version_ids: Collection[str], naming: FileNaming, alignment: Alignment
) -> Project:
    return _update_versions(project, version_ids, naming=naming, alignment=alignment)


def _update_versions(project: Project, ids: Collection[str], **changes: Any) -> Project:
    return replace(
        project,
        versions=tuple(replace(v, **changes) if v.id in ids else v for v in project.versions),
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


def add_background_files(objects: Objects, files: Iterable[str], naming: FileNaming) -> Objects:
    """Кожен файл стає окремим об'єктом. `files` – шляхи відносно папки фонів."""
    for file in files:
        parsed = parser(naming).parse(file) if parser(naming).accepts(file) else None
        if parsed is None:
            raise EditError(f"«{file}» – не зображення або тип, який програма не читає.")
        key = parsed[0]
        # Шаблон описує лише цей файл, тож пошук за шаблонами не додасть схожих.
        new = SpriteObject(name=key.rpartition("/")[2], pattern=glob.escape(file))
        *objects, added = add_object(tuple(objects), new)
        objects = (*objects, replace(added, layers=(Layer(key, key, added.color),)))
    return objects


def replace_object(objects: Objects, index: int, new: SpriteObject) -> Objects:
    return (*objects[:index], new, *objects[index + 1 :])


def set_node_enabled(objects: Objects, path: NodePath, enabled: bool) -> Objects:
    return update_node(objects, path, lambda node: replace(node, enabled=enabled))


def clear_overrides(objects: Objects, path: NodePath) -> Objects:
    """Скидає власні налаштування шару: далі він повністю успадковує об'єкт."""
    return update_node(objects, path, lambda layer: replace(layer, overrides={}))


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
    """Переносить шар у `target_object` перед шаром, що стояв на місці `position`.

    Вигляд шару не змінюється: успадковане від старого об'єкта, що в новому інше,
    стає власним.
    """
    if target_object == source.object and source.layer < position:
        position -= 1
    old_settings = objects[source.object].settings
    objects, layer = _take_layer(objects, source)
    target = objects[target_object]
    settings = layer.effective_settings(old_settings)
    own = {
        name: value
        for name in SETTING_NAMES
        if (value := getattr(settings, name)) != getattr(target.settings, name)
        or name in layer.overrides
    }
    if own != layer.overrides:
        layer = replace(layer, overrides=own)
    layers = (*target.layers[:position], layer, *target.layers[position:])
    return replace_object(objects, target_object, replace(target, layers=layers))


def detach_layer(objects: Objects, source: NodePath, target: int) -> Objects:
    """Робить із шару окремий об'єкт. Вигляд шару при цьому не змінюється."""
    owner = objects[source.object]
    settings = _layer(objects, source).effective_settings(owner.settings)
    objects, layer = _take_layer(objects, source)
    detached = SpriteObject(
        name=f"[Окремий шар] {layer.name}",
        pattern=layer.key,
        color=layer.color,
        allow_duplicates=True,
        settings=settings,
        layers=(replace(layer, overrides={}),),
        # З іншими налаштуваннями новий об'єкт одразу розходився б зі стилем старого.
        style_id=owner.style_id if settings == owner.settings else None,
    )
    return (*objects[:target], detached, *objects[target:])


def _layer(objects: Objects, path: NodePath) -> Layer:
    return objects[path.object].layers[path.layer]


def update_node(objects: Objects, path: NodePath, update: Callable[[Any], Any]) -> Objects:
    """Замінює об'єкт або шар на те, що поверне для нього `update`."""
    obj = objects[path.object]
    if path.layer is None:
        return replace_object(objects, path.object, update(obj))
    layers = tuple(update(lyr) if i == path.layer else lyr for i, lyr in enumerate(obj.layers))
    return replace_object(objects, path.object, replace(obj, layers=layers))


def _take_layer(objects: Objects, path: NodePath) -> tuple[Objects, Layer]:
    obj = objects[path.object]
    layers = (*obj.layers[: path.layer], *obj.layers[path.layer + 1 :])
    return replace_object(objects, path.object, replace(obj, layers=layers)), _layer(objects, path)


def _map_animations(
    project: Project, update: Callable[[Animation], Animation]
) -> dict[str, Animation]:
    return {id: update(animation) for id, animation in project.animations.items()}
