"""Відкритий проєкт: єдине місце, де живе й змінюється стан програми.

Потік даних односторонній: віджет викликає метод `Workspace` → той замінює
незмінний `Project` новим → сигнал `changed` → віджети перемальовують себе.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Hashable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..core import edits, styles, switches
from ..core.catalog import (
    CatalogCache,
    Source,
    SpriteCatalog,
    background_source,
    sprite_source,
)
from ..core.detection import detect_layers
from ..core.edits import EditError, Items, NodePath
from ..core.history import Entry, History, Snapshot
from ..core.model import (
    DEFAULT_NAMING,
    MAX_FRAMES,
    Alignment,
    Animation,
    Background,
    Document,
    FileNaming,
    GameVersion,
    Layer,
    LayerSwitch,
    Location,
    Project,
    Session,
    SortingRule,
    SpriteObject,
    Style,
    Trimming,
)
from ..core.styles import NodeRef
from ..storage.repository import ProjectRepository
from .background import BackgroundRunner

_SAVE_DELAY_MS = 400
_MAX_LISTED_CONFLICTS = 5

_ANIMATION_FIELD_LABELS = {
    "duration_ms": "Тривалість кадру",
    "frames_count": "Кількість кадрів",
    "single_frame": "Режим одного кадру",
    "target_frame": "Вибір кадру",
    "export_format": "Формат експорту",
}
_BACKGROUND_FIELD_LABELS = {
    "enabled": "Показ фону",
    "color": "Заливка фону",
    "scale": "Масштаб фону",
    "offset_x": "Положення фону",
    "offset_y": "Положення фону",
}
# Лічильники змінюють по одиниці, тож серія швидких змін – це одна дія.
_COUNTER_FIELDS = {"duration_ms", "frames_count", "target_frame", "scale", "offset_x", "offset_y"}


class Workspace(QObject):
    changed = pyqtSignal()
    message = pyqtSignal(str)

    def __init__(
        self,
        repository: ProjectRepository,
        document: Document,
        runner: BackgroundRunner,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.catalogs = CatalogCache()
        self._repository = repository
        self._runner = runner
        self._project = document.project
        self._session = document.session
        self._animation_id: str | None = None
        self._copied_background: Background | None = None
        self._history = History()
        self._scans_in_progress: set[Source] = set()
        self._scans_to_repeat: set[Source] = set()
        self._detect_after_scan: tuple[Source, str] | None = None  # (що читати, анімація)

        self._saved = document
        self._save_timer = QTimer(self, singleShot=True, interval=_SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save)

    def start(self) -> None:
        """Викликається один раз, коли віджети вже підписані на сигнали."""
        self._notify()

    # --- Читання стану ---

    @property
    def project(self) -> Project:
        return self._project

    @property
    def session(self) -> Session:
        return self._session

    @property
    def animation_id(self) -> str | None:
        return self._animation_id

    @property
    def animation(self) -> Animation | None:
        if self._animation_id is None:
            return None
        return self._project.animations[self._animation_id]

    @property
    def version(self) -> GameVersion | None:
        """Версія вибраної анімації або, якщо нічого не вибрано, остання відкрита."""
        animation = self.animation
        version_id = animation.version_id if animation else self._session.version_id
        return self._project.version(version_id)

    @property
    def catalog(self) -> SpriteCatalog | None:
        """Файли поточної версії; None – версії немає або її ще індексують."""
        return self.catalogs.get(*sprite_source(self.version)) if self.version else None

    @property
    def backgrounds(self) -> SpriteCatalog | None:
        """Фони поточної версії; None – папку не вказано або її ще індексують."""
        source = background_source(self.version) if self.version else None
        return self.catalogs.get(*source) if source else None

    @property
    def is_scanning(self) -> bool:
        return any(source in self._scans_in_progress for source in self._sources())

    def _sources(self) -> list[Source]:
        """Папки поточної версії: спрайти й, якщо вказано, фони."""
        if self.version is None:
            return []
        backgrounds = background_source(self.version)
        return [sprite_source(self.version), *([backgrounds] if backgrounds else [])]

    # --- Скасування дій ---

    @property
    def undo_label(self) -> str | None:
        """Назва дії, яку скасує `undo`; None – скасовувати нічого."""
        return self._history.undo_label

    @property
    def redo_label(self) -> str | None:
        return self._history.redo_label

    def undo(self) -> None:
        entry = self._history.undo()
        if entry:
            self._restore(entry.before)
            self.message.emit(f"↩️ Скасовано: {entry.label}")

    def redo(self) -> None:
        entry = self._history.redo()
        if entry:
            self._restore(entry.after)
            self.message.emit(f"↪️ Повернуто: {entry.label}")

    # --- Збереження ---

    def save(self) -> bool:
        self._save_timer.stop()
        document = Document(self._project, self._session)
        if document == self._saved:
            return True
        try:
            self._repository.save(document)
        except OSError as error:
            self.message.emit(f"❌ Не вдалося зберегти базу: {error}")
            return False
        self._saved = document
        return True

    # --- Навігація (не є правками) ---

    def select_animation(self, animation_id: str | None) -> None:
        """Відкриває анімацію разом з її профілем."""
        if animation_id == self._animation_id:
            return
        self._animation_id = animation_id
        if self.animation:
            self._session = replace(self._session, profile=self.animation.location.profile)
        if self.version:
            self._session = replace(self._session, version_id=self.version.id)
        self._reveal_animation()
        self._notify()

    def select_profile(self, profile: str) -> None:
        if profile == self._session.profile:
            return
        self._session = replace(self._session, profile=profile)
        self._animation_id = None
        self._notify()

    def set_folder_expanded(self, folder: Location, expanded: bool) -> None:
        folders = self._session.expanded
        folders = folders | {folder} if expanded else folders - {folder}
        if folders != self._session.expanded:
            self._session = replace(self._session, expanded=folders)
            self._notify()

    def set_trimming(self, trimming: Trimming) -> None:
        self._session = replace(self._session, trimming=trimming)
        self._notify()

    def set_export_scale(self, scale: int) -> None:
        self._session = replace(self._session, export_scale=scale)
        self._notify()

    # --- Анімації ---

    def add_animation(self, name: str, folder: Location | None = None) -> None:
        """`folder` None – корінь поточного профілю."""
        version = self.version
        animation = Animation(
            name=name,
            location=folder or Location(self._session.profile),
            version_id=version.id if version else None,
        )
        self._add_animation("Нова анімація", animation)

    def duplicate_animation(self, name: str) -> None:
        """Копія з'являється в тій самій папці."""
        self._add_animation("Дублювання анімації", replace(self._require_animation(), name=name))

    def _add_animation(self, label: str, animation: Animation) -> None:
        animation_id = edits.new_id()
        project = edits.add_animation(self._project, animation_id, animation)
        session = replace(self._session, profile=animation.location.profile)
        self._commit(label, project, select=animation_id, session=session)

    def rename_animation(self, name: str) -> None:
        self._require_animation()
        self._commit(
            "Перейменування анімації",
            edits.rename_animation(self._project, self._animation_id, name),
        )

    def update_animation(self, **changes: Any) -> None:
        """Змінює поля анімації, напр. `update_animation(duration_ms=80)`."""
        self._require_animation()
        is_counter = changes.keys() <= _COUNTER_FIELDS
        self._commit(
            ", ".join(_ANIMATION_FIELD_LABELS[field] for field in changes),
            edits.update_animation(self._project, self._animation_id, **changes),
            merge_key=(self._animation_id, *changes) if is_counter else None,
        )

    # --- Фон анімації ---
    # Його об'єкти й шари змінюють ті самі методи, що й звичайні, з `background=True`.

    def update_background(self, **changes: Any) -> None:
        """Змінює поля фону, напр. `update_background(color="#112233")`."""
        background = replace(self._require_animation().background, **changes)
        is_counter = changes.keys() <= _COUNTER_FIELDS
        self._commit(
            ", ".join(_BACKGROUND_FIELD_LABELS[field] for field in changes),
            edits.set_background(self._project, [self._animation_id], background),
            merge_key=(self._animation_id, "background", *changes) if is_counter else None,
        )

    def add_background_files(self, files: Sequence[Path]) -> None:
        """Додає зображення з папки фонів, кожне – окремим об'єктом."""
        self._require_animation()
        source = background_source(self.version) if self.version else None
        if source is None:
            raise EditError("Спочатку вкажіть папку фонів.")
        folder, naming = source
        try:
            names = [file.relative_to(folder).as_posix() for file in files]
        except ValueError:
            raise EditError(f"Вибирайте файли з папки фонів цієї версії:\n{folder}") from None
        self._edit_objects(
            "Новий фон",
            lambda objects: edits.add_background_files(objects, names, naming),
            background=True,
        )
        self._rescan(source)  # файл могли покласти в папку вже після її читання

    @property
    def copied_background(self) -> Background | None:
        return self._copied_background

    def copy_background(self) -> None:
        self._copied_background = self._require_animation().background
        self.message.emit(
            "📋 Фон скопійовано. Виберіть анімації чи папки та натисніть "
            "«Вставити фон» у меню правої кнопки миші."
        )

    def paste_background(self, animation_ids: Sequence[str]) -> None:
        """Замінює фон указаних анімацій скопійованим. Далі їхні фони незалежні."""
        if self._copied_background is None:
            raise EditError("Спочатку скопіюйте фон на вкладці «Фон».")
        project = edits.set_background(self._project, animation_ids, self._copied_background)
        self._commit("Вставлення фону", project)
        self.message.emit(f"✅ Фон вставлено в анімації: {len(animation_ids)}")

    # --- Папки ---

    def add_folder(self, folder: Location) -> None:
        self._commit(
            "Нова папка",
            edits.add_folder(self._project, folder),
            session=self._with_expanded(folder.parent),
        )

    def rename_folder(self, folder: Location, name: str) -> None:
        self._commit(
            "Перейменування папки",
            edits.rename_folder(self._project, folder, name),
            session=self._with_moved_folders({folder: folder.parent.child(name.strip())}),
        )

    def move_items(self, items: Items, target: Location) -> None:
        """Переносить анімації та папки в іншу папку, зокрема іншого профілю."""
        items = items.outermost(self._project)
        project = edits.move_items(self._project, items, target)
        if project == self._project:
            return
        moved = {folder: target.child(folder.name) for folder in items.folders}
        self._commit("Перенесення", project, session=self._with_moved_folders(moved))
        self.message.emit(f"✅ Перенесено до {' / '.join((target.profile, *target.path))}")

    def delete_items(self, items: Items) -> None:
        label = "Видалення папок" if items.folders else "Видалення анімацій"
        self._commit(label, edits.delete_items(self._project, items))

    def distribute_by_name(
        self, separator: str, profile: str | None = None, max_depth: int | None = None
    ) -> None:
        """Розкладає анімації в папки за назвами (див. `edits.distribute_by_name`)."""
        project = edits.distribute_by_name(self._project, separator, profile, max_depth)
        top_level = {f for f in project.folders - self._project.folders if len(f.path) == 1}
        self._commit("Розкладання за назвою", project, session=self._with_expanded(*top_level))

    def _with_expanded(self, *folders: Location) -> Session:
        return replace(self._session, expanded=self._session.expanded.union(folders))

    def _with_moved_folders(self, moved: dict[Location, Location]) -> Session:
        """Перенесені папки лишаються розгорнутими чи згорнутими, як були."""
        expanded = self._session.expanded
        for source, target in moved.items():
            expanded = frozenset(folder.moved(source, target) for folder in expanded)
        return replace(self._session, expanded=expanded)

    # --- Теґи ---

    def add_tags(self, tags: Sequence[str], group: str = "") -> None:
        label = "Новий теґ" if len(tags) == 1 else "Нові теґи"
        self._commit(label, edits.add_tags(self._project, tags, group))

    def rename_tag(self, old: str, new: str) -> None:
        self._commit("Перейменування теґу", edits.rename_tag(self._project, old, new))

    def delete_tags(self, tags: Sequence[str], groups: Sequence[str] = ()) -> None:
        """Видаляє теґи й папки; невибрані теґи з цих папок лишаються."""
        project = edits.delete_tag_groups(edits.delete_tags(self._project, tags), groups)
        self._commit("Видалення теґів" if tags else "Видалення папки теґів", project)

    def add_tag_group(self, name: str, tags: Sequence[str] = ()) -> None:
        self._commit("Нова папка теґів", edits.add_tag_group(self._project, name, tags))

    def rename_tag_group(self, old: str, new: str) -> None:
        project = edits.rename_tag_group(self._project, old, new)
        self._commit("Перейменування папки теґів", project)

    def move_tags(self, tags: Sequence[str], group: str, index: int) -> None:
        self._commit("Порядок теґів", edits.move_tags(self._project, tags, group, index))

    def move_tag_groups(self, names: Sequence[str], index: int) -> None:
        self._commit("Порядок теґів", edits.move_tag_groups(self._project, names, index))

    def change_tags(
        self, animation_ids: Sequence[str], add: Sequence[str], remove: Sequence[str]
    ) -> None:
        project = edits.change_tags(self._project, animation_ids, add, remove)
        self._commit("Теґи анімацій", project)

    # --- Профілі ---

    def add_profile(self, name: str) -> None:
        self._commit(
            "Новий профіль",
            edits.add_profile(self._project, name),
            session=replace(self._session, profile=name.strip()),
        )

    def rename_profile(self, new_name: str) -> None:
        self._commit(
            "Перейменування профілю",
            edits.rename_profile(self._project, self._session.profile, new_name),
            session=replace(
                self._with_moved_folders(
                    {Location(self._session.profile): Location(new_name.strip())}
                ),
                profile=new_name.strip(),
            ),
        )

    def delete_profile(self) -> None:
        self._commit(
            "Видалення профілю", edits.delete_profile(self._project, self._session.profile)
        )

    # --- Версії гри ---

    def select_version(self, version_id: str) -> None:
        """Перемикає версію: у вибраної анімації – це правка, інакше лише навігація."""
        session = replace(self._session, version_id=version_id)
        if self._animation_id is None:
            self._session = session
            self._notify()
        else:
            self._commit(
                "Версія анімації",
                edits.update_animation(self._project, self._animation_id, version_id=version_id),
                session=session,
            )

    def add_version(self, name: str, path: str, backgrounds_path: str = "") -> None:
        """Додає версію з правилами поточної й одразу перемикає на неї вибрану анімацію."""
        version = edits.new_version(
            name, path, like=self.version, backgrounds_path=backgrounds_path
        )
        project = edits.add_version(self._project, version)
        if self._animation_id is not None:
            project = edits.update_animation(project, self._animation_id, version_id=version.id)
        self._commit(
            "Нова версія гри", project, session=replace(self._session, version_id=version.id)
        )

    def update_version(self, **changes: str) -> None:
        """Змінює `name`, `path` або `backgrounds_path` поточної версії."""
        if self.version:
            label = "Папка фонів" if changes.keys() == {"backgrounds_path"} else "Зміна версії гри"
            self._commit(label, edits.update_version(self._project, self.version.id, **changes))

    def set_version_rules(
        self, version_ids: Collection[str], naming: FileNaming, alignment: Alignment
    ) -> None:
        self._commit(
            "Назви файлів гри",
            edits.set_version_rules(self._project, version_ids, naming, alignment),
        )

    def delete_version(self) -> None:
        if self.version:
            self._commit(
                "Видалення версії гри", edits.delete_version(self._project, self.version.id)
            )

    # --- Правила ---

    def set_naming_rules(self, rules: dict[str, str]) -> None:
        self._commit("Словник підписів", edits.set_naming_rules(self._project, rules))

    def set_sorting_rules(self, rules: tuple[SortingRule, ...]) -> None:
        self._commit("Правила сортування", edits.set_sorting_rules(self._project, rules))

    # --- Перемикачі шарів ---

    @property
    def naming(self) -> FileNaming:
        """За якими правилами читати назви шарів вибраної анімації."""
        return self.version.naming if self.version else DEFAULT_NAMING

    def set_switches(self, new: Sequence[LayerSwitch]) -> None:
        self._commit("Перелік перемикачів", switches.set_switches(self._project, new))

    def flip_switch(self, switch: LayerSwitch) -> None:
        """Ховає або показує шари анімації з переліку."""
        self._edit_objects(
            f"Видимість «{switch.name}»",
            lambda objects: switches.flip(objects, switch, self.naming),
            background=False,
        )

    # --- Стилі ---

    def set_style(self, style: Style) -> None:
        """Додає або змінює стиль. Пов'язане з ним не змінюється (див. `core/styles.py`)."""
        label = "Зміна стилю" if self._project.style(style.id) else "Новий стиль"
        self._commit(label, styles.set_style(self._project, style))

    def delete_style(self, style_id: str) -> None:
        self._commit("Видалення стилю", styles.delete_style(self._project, style_id))

    def link_nodes(self, refs: Sequence[NodeRef], style_id: str) -> None:
        """Пов'язує зі стилем; розбіжності лишаються, доки їх не виправлять."""
        project = styles.link_nodes(self._project, refs, style_id)
        self._commit("Пов'язування зі стилем", project)

    def restore_styles(self, refs: Sequence[NodeRef]) -> None:
        """Повертає вказаним об'єктам і шарам значення їхніх стилів."""
        self._commit("Виправлення за стилем", styles.restore_styles(self._project, refs))
        self.message.emit(f"✅ Виправлено за стилем: {len(refs)}")

    def apply_style(
        self, paths: Sequence[NodePath], style_id: str | None, *, background: bool = False
    ) -> None:
        """Замінює стиль указаних об'єктів і шарів. None – знімає стиль."""
        one = "Стиль об'єкта" if paths[0].layer is None else "Стиль шару"
        self._edit_objects(
            one if len(paths) == 1 else "Стиль шарів",
            lambda objects: styles.apply_style(objects, paths, style_id, self._project.styles),
            background,
        )

    # --- Об'єкти й шари ---

    # `background` – чи йдеться про фон анімації, а не про неї саму.

    def add_object(self, new: SpriteObject, *, background: bool = False) -> None:
        self._edit_objects(
            "Новий об'єкт", lambda objects: edits.add_object(objects, new), background
        )

    def replace_object(self, index: int, new: SpriteObject, *, background: bool = False) -> None:
        self._edit_objects(
            "Зміна об'єкта", lambda objects: edits.replace_object(objects, index, new), background
        )

    def set_node_enabled(self, path: NodePath, enabled: bool, *, background: bool = False) -> None:
        self._edit_objects(
            "Видимість",
            lambda objects: edits.set_node_enabled(objects, path, enabled),
            background,
        )

    def remove_node(self, path: NodePath, *, background: bool = False) -> None:
        self._edit_objects(
            "Видалення", lambda objects: edits.remove_node(objects, path), background
        )

    def replace_layer(self, path: NodePath, new: Layer, *, background: bool = False) -> None:
        self._edit_objects(
            "Налаштування шару",
            lambda objects: edits.update_node(objects, path, lambda _: new),
            background,
        )

    def clear_overrides(self, path: NodePath, *, background: bool = False) -> None:
        self._edit_objects(
            "Скидання налаштувань шару",
            lambda objects: edits.clear_overrides(objects, path),
            background,
        )

    def move_object(self, source: int, target: int, *, background: bool = False) -> None:
        self._edit_objects(
            "Переміщення", lambda objects: edits.move_object(objects, source, target), background
        )

    def move_layer(
        self, source: NodePath, target_object: int, position: int, *, background: bool = False
    ) -> None:
        self._edit_objects(
            "Переміщення",
            lambda objects: edits.move_layer(objects, source, target_object, position),
            background,
        )

    def detach_layer(self, source: NodePath, target: int, *, background: bool = False) -> None:
        self._edit_objects(
            "Відокремлення шару",
            lambda objects: edits.detach_layer(objects, source, target),
            background,
        )

    def _edit_objects(
        self,
        label: str,
        edit: Callable[[tuple[SpriteObject, ...]], tuple[SpriteObject, ...]],
        background: bool,
    ) -> None:
        animation = self._require_animation()
        objects = edit(animation.objects_of(background))
        self._commit(label, self._with_objects(objects, background))

    def _with_objects(
        self, objects: tuple[SpriteObject, ...], background: bool, **changes: Any
    ) -> Project:
        changed = self.animation.with_objects(objects, background)
        changes |= {"objects": changed.objects, "background": changed.background}
        return edits.update_animation(self._project, self._animation_id, **changes)

    # --- Файли гри ---

    def rescan(self) -> None:
        """Перечитує папки поточної версії з диска."""
        for source in self._sources():
            self._rescan(source)

    def find_layers(self, *, background: bool = False) -> None:
        """Оновлює список файлів і шукає шари за шаблонами об'єктів."""
        self._require_animation()
        if self.version is None:
            self.message.emit("⚠️ Спочатку оберіть версію гри.")
            return
        source = background_source(self.version) if background else sprite_source(self.version)
        if source is None:
            self.message.emit("⚠️ Спочатку вкажіть папку фонів.")
            return
        self._detect_after_scan = (source, self._animation_id)
        self._rescan(source)

    def _rescan(self, source: Source) -> None:
        if source in self._scans_in_progress:
            # Поточне сканування могло вже проминути щойно додані файли.
            self._scans_to_repeat.add(source)
        else:
            self._scan(source)
        self.changed.emit()

    def _scan(self, source: Source) -> None:
        """`source` – одна з папок поточної версії."""
        if source in self._scans_in_progress:
            return
        self._scans_in_progress.add(source)
        what = "фонів" if self._is_background(source) else "файлів"
        self.message.emit(f"Індексація {what} з версії '{self.version.name}'...")
        self._start_scan(source)

    def _is_background(self, source: Source) -> bool:
        return self.version is not None and source == background_source(self.version)

    def _start_scan(self, source: Source) -> None:
        self._runner.submit(
            lambda: self.catalogs.scan(*source),
            on_done=lambda catalog: self._on_scanned(source, catalog),
            on_error=lambda error: self._on_scan_failed(source, error),
        )

    def _on_scanned(self, source: Source, catalog: SpriteCatalog) -> None:
        if source in self._scans_to_repeat:
            self._scans_to_repeat.discard(source)
            self._start_scan(source)
            return
        self._scans_in_progress.discard(source)
        if not catalog.exists:
            self.message.emit(f"⚠️ Папку не знайдено: {source[0]}")
        elif self._is_background(source):
            self.message.emit(f"✅ Проіндексовано фонів: {catalog.layer_count}.")
        else:
            text = f"✅ Проіндексовано файлів: {catalog.total_files}, шарів: {catalog.layer_count}"
            if catalog.unrecognized:
                text += f", без номера кадру: {len(catalog.unrecognized)}"
            self.message.emit(f"{text}.")
        self._report_conflicts(catalog)

        if self._take_detection(source) and catalog.exists:
            self._apply_detection(catalog, self._is_background(source))
        self._notify()

    def _on_scan_failed(self, source: Source, error: BaseException) -> None:
        self._scans_in_progress.discard(source)
        self._scans_to_repeat.discard(source)
        self._take_detection(source)
        self.message.emit(f"❌ Не вдалося прочитати папку {source[0]}: {error}")
        self.changed.emit()

    def _take_detection(self, source: Source) -> bool:
        """Чи чекала вибрана анімація на читання `source`, щоб знайти шари. Далі вже не чекає."""
        if self._detect_after_scan is None or self._detect_after_scan[0] != source:
            return False
        _, animation_id = self._detect_after_scan
        self._detect_after_scan = None
        # Поки файли читалися, могли вибрати іншу анімацію, версію або правила.
        return animation_id == self._animation_id and source in self._sources()

    def _report_conflicts(self, catalog: SpriteCatalog) -> None:
        if not catalog.conflicts:
            return
        lines = [
            f"⚠️ Файли з однаковою назвою: {len(catalog.conflicts)}. "
            "Програма бере лише один з кожної групи:"
        ]
        for conflict in catalog.conflicts[:_MAX_LISTED_CONFLICTS]:
            ignored = ", ".join(str(p.relative_to(catalog.root)) for p in conflict.ignored)
            lines.append(
                f"   • використано {conflict.used.relative_to(catalog.root)}, пропущено {ignored}"
            )
        if len(catalog.conflicts) > _MAX_LISTED_CONFLICTS:
            lines.append(f"   … та ще {len(catalog.conflicts) - _MAX_LISTED_CONFLICTS}")
        self.message.emit("\n".join(lines))

    def _apply_detection(self, catalog: SpriteCatalog, background: bool) -> None:
        animation = self.animation
        project = self._project
        result = detect_layers(
            animation.objects_of(background), catalog, project.sorting_rules, project.styles
        )
        if not result.changed:
            self.message.emit("⚠️ Змін не виявлено (нові файли не знайдено або відфільтровано).")
            return
        if background:  # на тривалість анімації фон не впливає
            self._commit("Пошук шарів фону", self._with_objects(result.objects, background))
            self.message.emit("✅ Шари фону знайдено та відсортовано!")
            return
        changes = {}
        if result.frames_count:
            changes["frames_count"] = min(result.frames_count, MAX_FRAMES)
        self._commit("Пошук шарів", self._with_objects(result.objects, background, **changes))
        self.message.emit(
            f"✅ Шари знайдено та відсортовано! Кадрів у системі: {result.frames_count or 0}."
        )
        if (result.frames_count or 0) > MAX_FRAMES:
            self.message.emit(
                f"⚠️ Анімацію обмежено до {MAX_FRAMES} кадрів. Схоже, кадром стало інше число "
                "з назви: перевірте «⚙️ Назви файлів» версії гри."
            )

    # --- Внутрішнє ---

    def _require_animation(self) -> Animation:
        if self.animation is None:
            raise EditError("Спочатку оберіть анімацію.")
        return self.animation

    def _commit(
        self,
        label: str,
        project: Project,
        *,
        select: str | None = None,
        session: Session | None = None,
        merge_key: Hashable | None = None,
    ) -> None:
        """Єдина точка, через яку змінюється проєкт. Один виклик – один крок Ctrl+Z.

        `select` і `session` – що відкрити після правки. Їх не можна міняти
        до виклику, інакше скасування поверне не туди, де була правка.
        """
        before = self._snapshot()
        location = self.animation.location if self.animation else None
        self._project = project
        if select is not None:
            self._animation_id = select
        if session is not None:
            self._session = session
        self._fix_session()
        if self.animation and self.animation.location != location:
            self._reveal_animation()
        self._history.record(Entry(label, before, self._snapshot()), merge_key=merge_key)
        self._notify()

    def _snapshot(self) -> Snapshot:
        return Snapshot(self._project, self._session, self._animation_id)

    def _restore(self, snapshot: Snapshot) -> None:
        # Згорнутість папок і вид експорту – не правка: лишаються поточними. Зі знімка
        # береться лише стан тих папок, яких зараз немає і які от-от повернуться.
        returning = snapshot.session.expanded - self._project.locations
        self._project = snapshot.project
        self._session = replace(
            snapshot.session,
            expanded=self._session.expanded | returning,
            trimming=self._session.trimming,
            export_scale=self._session.export_scale,
        )
        self._animation_id = snapshot.animation_id
        self._fix_session()
        self._reveal_animation()
        self._notify()

    def _reveal_animation(self) -> None:
        """Розгортає папки, у яких лежить вибрана анімація."""
        if self.animation:
            location = self.animation.location
            self._session = self._with_expanded(
                Location(location.profile), *location.with_parents()
            )

    def _fix_session(self) -> None:
        """Прибирає посилання на те, чого в проєкті вже немає."""
        project, session = self._project, self._session
        if session.profile not in project.profiles:
            session = replace(session, profile=project.profiles[0])
        if project.version(session.version_id) is None:
            first = project.versions[0].id if project.versions else None
            session = replace(session, version_id=first)
        self._session = replace(session, expanded=session.expanded & project.locations)

        animation = project.animations.get(self._animation_id)
        if animation is None or animation.location.profile != session.profile:
            self._animation_id = None

    def _notify(self) -> None:
        for source in self._sources():
            if self.catalogs.get(*source) is None:
                self._scan(source)
        self._save_timer.start()
        self.changed.emit()
