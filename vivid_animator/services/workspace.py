"""Відкритий проєкт: єдине місце, де живе й змінюється стан програми.

Потік даних односторонній: віджет викликає метод `Workspace` → той замінює
незмінний `Project` новим → сигнал `changed` → віджети перемальовують себе.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import replace
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..core import edits
from ..core.catalog import CatalogCache, SpriteCatalog
from ..core.detection import detect_layers
from ..core.edits import EditError, NodePath
from ..core.history import Entry, History, Snapshot
from ..core.model import (
    Animation,
    Document,
    GameVersion,
    Project,
    Session,
    SortingRule,
    SpriteObject,
)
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
# Лічильники змінюють по одиниці, тож серія швидких змін – це одна дія.
_COUNTER_FIELDS = {"duration_ms", "frames_count", "target_frame"}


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
        self._animation_name: str | None = None
        self._history = History()
        self._scans_in_progress: set[str] = set()
        self._scans_to_repeat: set[str] = set()
        self._detect_after_scan: tuple[str, str] | None = None  # (шлях, анімація)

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
    def animation_name(self) -> str | None:
        return self._animation_name

    @property
    def animation(self) -> Animation | None:
        if self._animation_name is None:
            return None
        return self._project.animations[self._animation_name]

    @property
    def version(self) -> GameVersion | None:
        """Версія вибраної анімації або, якщо нічого не вибрано, остання відкрита."""
        animation = self.animation
        version_id = animation.version_id if animation else self._session.version_id
        return self._project.version(version_id)

    @property
    def catalog(self) -> SpriteCatalog | None:
        """Файли поточної версії; None – версії немає або її ще індексують."""
        return self.catalogs.get(self.version.path) if self.version else None

    @property
    def is_scanning(self) -> bool:
        return self.version is not None and self.version.path in self._scans_in_progress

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

    def select_animation(self, name: str | None) -> None:
        if name == self._animation_name:
            return
        self._animation_name = name
        if self.version:
            self._session = replace(self._session, version_id=self.version.id)
        self._notify()

    def select_profile(self, profile: str) -> None:
        if profile == self._session.profile:
            return
        self._session = replace(self._session, profile=profile)
        self._animation_name = None
        self._notify()

    # --- Анімації ---

    def add_animation(self, name: str) -> None:
        version = self.version
        animation = Animation(
            profile=self._session.profile, version_id=version.id if version else None
        )
        self._commit(
            "Нова анімація",
            edits.add_animation(self._project, name, animation),
            select=name.strip(),
        )

    def duplicate_animation(self, new_name: str) -> None:
        self._commit(
            "Дублювання анімації",
            edits.add_animation(self._project, new_name, self._require_animation()),
            select=new_name.strip(),
        )

    def rename_animation(self, new_name: str) -> None:
        self._require_animation()
        self._commit(
            "Перейменування анімації",
            edits.rename_animation(self._project, self._animation_name, new_name),
            select=new_name.strip(),
        )

    def delete_animation(self) -> None:
        self._require_animation()
        self._commit(
            "Видалення анімації", edits.delete_animation(self._project, self._animation_name)
        )

    def move_animation(self, profile: str) -> None:
        self._require_animation()
        name = self._animation_name
        project = edits.update_animation(self._project, name, profile=profile)
        self._commit("Перенесення анімації", project)
        self.message.emit(f"✅ Анімацію '{name}' переміщено до профілю '{profile}'.")

    def update_animation(self, **changes: Any) -> None:
        """Змінює поля анімації, напр. `update_animation(duration_ms=80)`."""
        self._require_animation()
        name = self._animation_name
        is_counter = changes.keys() <= _COUNTER_FIELDS
        self._commit(
            ", ".join(_ANIMATION_FIELD_LABELS[field] for field in changes),
            edits.update_animation(self._project, name, **changes),
            merge_key=(name, *changes) if is_counter else None,
        )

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
            session=replace(self._session, profile=new_name.strip()),
        )

    def delete_profile(self) -> None:
        self._commit(
            "Видалення профілю", edits.delete_profile(self._project, self._session.profile)
        )

    # --- Версії гри ---

    def select_version(self, version_id: str) -> None:
        """Перемикає версію: у вибраної анімації – це правка, інакше лише навігація."""
        session = replace(self._session, version_id=version_id)
        if self._animation_name is None:
            self._session = session
            self._notify()
        else:
            self._commit(
                "Версія анімації",
                edits.update_animation(self._project, self._animation_name, version_id=version_id),
                session=session,
            )

    def add_version(self, name: str, path: str) -> None:
        """Додає версію й одразу перемикає на неї вибрану анімацію."""
        version = edits.new_version(name, path)
        project = edits.add_version(self._project, version)
        if self._animation_name is not None:
            project = edits.update_animation(project, self._animation_name, version_id=version.id)
        self._commit(
            "Нова версія гри", project, session=replace(self._session, version_id=version.id)
        )

    def update_version(self, name: str, path: str) -> None:
        if self.version:
            self._commit(
                "Зміна версії гри",
                edits.update_version(self._project, self.version.id, name, path),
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

    # --- Об'єкти й шари ---

    def add_object(self, new: SpriteObject) -> None:
        self._edit_objects("Новий об'єкт", lambda objects: edits.add_object(objects, new))

    def replace_object(self, index: int, new: SpriteObject) -> None:
        self._edit_objects(
            "Зміна об'єкта", lambda objects: edits.replace_object(objects, index, new)
        )

    def set_node_enabled(self, path: NodePath, enabled: bool) -> None:
        self._edit_objects(
            "Видимість", lambda objects: edits.set_node_enabled(objects, path, enabled)
        )

    def remove_node(self, path: NodePath) -> None:
        self._edit_objects("Видалення", lambda objects: edits.remove_node(objects, path))

    def clear_overrides(self, path: NodePath) -> None:
        self._edit_objects(
            "Скидання налаштувань шару", lambda objects: edits.clear_overrides(objects, path)
        )

    def move_object(self, source: int, target: int) -> None:
        self._edit_objects(
            "Переміщення", lambda objects: edits.move_object(objects, source, target)
        )

    def move_layer(self, source: NodePath, target_object: int, position: int) -> None:
        self._edit_objects(
            "Переміщення",
            lambda objects: edits.move_layer(objects, source, target_object, position),
        )

    def detach_layer(self, source: NodePath, target: int) -> None:
        self._edit_objects(
            "Відокремлення шару", lambda objects: edits.detach_layer(objects, source, target)
        )

    def _edit_objects(
        self,
        label: str,
        edit: Callable[[tuple[SpriteObject, ...]], tuple[SpriteObject, ...]],
    ) -> None:
        objects = edit(self._require_animation().objects)
        project = edits.update_animation(self._project, self._animation_name, objects=objects)
        self._commit(label, project)

    # --- Файли гри ---

    def rescan(self) -> None:
        """Перечитує папку поточної версії з диска."""
        if self.version:
            if self.version.path in self._scans_in_progress:
                # Поточне сканування могло вже проминути щойно додані файли.
                self._scans_to_repeat.add(self.version.path)
            else:
                self._scan(self.version)
            self.changed.emit()

    def find_layers(self) -> None:
        """Оновлює список файлів і шукає шари за шаблонами об'єктів."""
        self._require_animation()
        if self.version is None:
            self.message.emit("⚠️ Спочатку оберіть версію гри.")
            return
        self._detect_after_scan = (self.version.path, self._animation_name)
        self.rescan()

    def _scan(self, version: GameVersion) -> None:
        path = version.path
        if path in self._scans_in_progress:
            return
        self._scans_in_progress.add(path)
        self.message.emit(f"Індексація файлів з версії '{version.name}'...")
        self._start_scan(path)

    def _start_scan(self, path: str) -> None:
        self._runner.submit(
            lambda: self.catalogs.scan(path),
            on_done=lambda catalog: self._on_scanned(path, catalog),
            on_error=lambda error: self._on_scan_failed(path, error),
        )

    def _on_scanned(self, path: str, catalog: SpriteCatalog) -> None:
        if path in self._scans_to_repeat:
            self._scans_to_repeat.discard(path)
            self._start_scan(path)
            return
        self._scans_in_progress.discard(path)
        if catalog.exists:
            self.message.emit(f"✅ Проіндексовано {catalog.total_files} .png файлів.")
        else:
            self.message.emit(f"⚠️ Папку не знайдено: {path}")
        self._report_conflicts(catalog)

        pending, self._detect_after_scan = self._detect_after_scan, None
        if pending == (path, self._animation_name) and catalog.exists:
            self._apply_detection(catalog)
        self._notify()

    def _on_scan_failed(self, path: str, error: BaseException) -> None:
        self._scans_in_progress.discard(path)
        self._scans_to_repeat.discard(path)
        self._detect_after_scan = None
        self.message.emit(f"❌ Не вдалося прочитати папку {path}: {error}")
        self.changed.emit()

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

    def _apply_detection(self, catalog: SpriteCatalog) -> None:
        result = detect_layers(self.animation.objects, catalog, self._project.sorting_rules)
        if not result.changed:
            self.message.emit("⚠️ Змін не виявлено (нові файли не знайдено або відфільтровано).")
            return
        changes: dict[str, Any] = {"objects": result.objects}
        if result.frames_count:
            changes["frames_count"] = result.frames_count
        self._commit(
            "Пошук шарів", edits.update_animation(self._project, self._animation_name, **changes)
        )
        self.message.emit(
            f"✅ Шари знайдено та відсортовано! Кадрів у системі: {result.frames_count or 0}."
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
        self._project = project
        if select is not None:
            self._animation_name = select
        if session is not None:
            self._session = session
        self._fix_session()
        self._history.record(Entry(label, before, self._snapshot()), merge_key=merge_key)
        self._notify()

    def _snapshot(self) -> Snapshot:
        return Snapshot(self._project, self._session, self._animation_name)

    def _restore(self, snapshot: Snapshot) -> None:
        self._project = snapshot.project
        self._session = snapshot.session
        self._animation_name = snapshot.animation_name
        self._fix_session()
        self._notify()

    def _fix_session(self) -> None:
        """Прибирає посилання на те, чого в проєкті вже немає."""
        project, session = self._project, self._session
        if session.profile not in project.profiles:
            session = replace(session, profile=project.profiles[0])
        if project.version(session.version_id) is None:
            first = project.versions[0].id if project.versions else None
            session = replace(session, version_id=first)
        self._session = session

        animation = project.animations.get(self._animation_name)
        if animation is None or animation.profile != session.profile:
            self._animation_name = None

    def _notify(self) -> None:
        if self.version and self.catalog is None:
            self._scan(self.version)
        self._save_timer.start()
        self.changed.emit()
