"""Фоновий експорт однієї або кількох анімацій."""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from ..core.catalog import CatalogCache, background_source, sprite_source
from ..core.exporting import export_animation, export_file_name, safe_file_names
from ..core.formats import ExportError, exporter_for
from ..core.model import FULL_SIZE, Project, Trimming
from ..core.rendering import Cancelled, ImageCache
from .background import BackgroundRunner

EXPORT_DIR_NAME = "animations_export"


class ExportService(QObject):
    running_changed = pyqtSignal(bool)
    progress = pyqtSignal(int, int)  # готово, всього
    message = pyqtSignal(str)

    def __init__(
        self,
        runner: BackgroundRunner,
        catalogs: CatalogCache,
        cache: ImageCache,
        output_dir: Path,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._runner = runner
        self._catalogs = catalogs
        self._cache = cache
        self._output_dir = output_dir
        self._cancel = threading.Event()
        self.is_running = False

    def start(
        self,
        project: Project,
        animation_ids: Sequence[str],
        *,
        allow_still: bool,
        trimming: Trimming = FULL_SIZE,
        scale: int = 1,
        files: Mapping[str, Path] | None = None,
        matte: str = "#FFFFFF",
    ) -> None:
        """Експортує анімації проєкту з указаними id.

        `allow_still` – чи зважати на «Режим одного кадру». Масовий експорт
        завжди зберігає анімації повністю.
        `files` – куди зберегти кожну анімацію (за id) замість звичайного місця, `matte` –
        колір, що замінить прозорість, якщо тип файлу її не має.
        """
        if self.is_running or not animation_ids:
            return
        self._cancel = threading.Event()
        self._set_running(True)
        self.progress.emit(0, len(animation_ids))
        self._runner.submit(
            lambda: self._export_all(
                project,
                tuple(animation_ids),
                allow_still,
                trimming,
                scale,
                files,
                matte,
                self._cancel,
            ),
            on_done=self._on_done,
            on_error=self._on_error,
        )

    def cancel(self) -> None:
        self._cancel.set()

    def _export_all(
        self,
        project: Project,
        animation_ids: Sequence[str],
        allow_still: bool,
        trimming: Trimming,
        scale: int,
        files: Mapping[str, Path] | None,
        matte: str,
        cancel: threading.Event,
    ) -> tuple[int, int]:
        """Працює у фоновому потоці. Повертає (збережено, пропущено)."""
        if files is None:
            self._output_dir.mkdir(parents=True, exist_ok=True)
        names = {id: project.full_name(project.animations[id]) for id in animation_ids}
        file_names = safe_file_names(list(names.values()))
        saved = 0
        next_steps: dict[str, None] = {}  # однакові поради досить показати один раз
        for index, (id, name) in enumerate(names.items(), 1):
            animation = project.animations[id]
            try:
                version = project.version(animation.version_id)
                if version is None:
                    raise ExportError("не вибрано версію гри")
                still = allow_still and animation.single_frame
                if files is not None:
                    path = files[id]
                else:
                    path = self._output_dir / export_file_name(
                        file_names[name], animation, still=still, trimming=trimming, scale=scale
                    )
                backgrounds = background_source(version) if animation.background.objects else None
                export_animation(
                    animation,
                    path,
                    self._catalogs.get_or_scan(*sprite_source(version)),
                    self._cache,
                    still=still,
                    alignment=version.alignment,
                    trimming=trimming,
                    scale=scale,
                    backgrounds=self._catalogs.get_or_scan(*backgrounds) if backgrounds else None,
                    matte=matte,
                    is_cancelled=cancel.is_set,
                    on_warning=lambda text, name=name: self.message.emit(f"{text} [{name}]"),
                )
            except Cancelled:
                raise
            except ExportError as error:
                self.message.emit(f"❌ Пропущено {name}: {error}")
            except Exception as error:  # збій однієї анімації не має зривати решту
                self.message.emit(f"🛑 Помилка збереження {name}: {error}")
            else:
                saved += 1
                self.message.emit(f"✅ Збережено: {path}")
                if next_step := exporter_for(path).next_step:
                    next_steps[next_step] = None
            self.progress.emit(index, len(names))
        for next_step in next_steps:
            self.message.emit(f"ℹ️ {next_step}")
        return saved, len(names) - saved

    def _on_done(self, result: tuple[int, int]) -> None:
        saved, skipped = result
        summary = f"--- Експорт завершено: збережено {saved}"
        self.message.emit(f"{summary}, пропущено {skipped} ---" if skipped else f"{summary} ---")
        self._set_running(False)

    def _on_error(self, error: BaseException) -> None:
        if isinstance(error, Cancelled):
            self.message.emit("⚠️ Експорт скасовано.")
        else:
            self.message.emit(f"❌ Експорт не вдався: {error}")
        self._set_running(False)

    def _set_running(self, running: bool) -> None:
        self.is_running = running
        self.running_changed.emit(running)
