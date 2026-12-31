"""Збереження готових анімацій у файли. Самі формати – у `formats.py`."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from PIL import Image

from .catalog import SpriteCatalog
from .formats import EXPORTERS, ExportError, enlarge, exporter_for
from .model import FULL_SIZE, Alignment, Animation, Project, Trimming
from .rendering import Cancelled, ImageCache
from .scene import render_scene, scene_of

# Разом пікселів у всіх кадрах після збільшення. Це 1,6 ГБ пам'яті й близько хвилини роботи.
_MAX_ENLARGED_PIXELS = 400_000_000


def export_file_name(
    base: str, animation: Animation, *, still: bool, trimming: Trimming, scale: int = 1
) -> str:
    """Ім'я файлу у звичайному місці. Різні види експорту не перезаписують один одного."""
    exporter = EXPORTERS.get(animation.export_format)
    if exporter is None:
        raise ExportError(f"невідомий формат «{animation.export_format}»")
    frame = f"_frame{animation.target_frame}" if still else ""
    size = "_min" if trimming.enabled else ""
    enlarged = f"_x{scale}" if scale > 1 else ""
    return f"{base}{frame}{size}{enlarged}.{exporter.extension}"


def files_in_folder(
    folder: Path, project: Project, animation_ids: Sequence[str], export_format: str | None = None
) -> dict[str, Path]:
    """Файли в обраному місці для кожної анімації за її id.

    `export_format` замінює формати самих анімацій. На відміну від звичайного місця, назви
    не містять виду експорту.
    """
    names = {id: project.full_name(project.animations[id]) for id in animation_ids}
    file_names = safe_file_names(list(names.values()))
    files = {}
    for id, name in names.items():
        key = export_format or project.animations[id].export_format
        exporter = EXPORTERS.get(key)
        # Невідомий формат відхилить сам експорт: решта анімацій має зберегтися.
        extension = exporter.extension if exporter else key
        files[id] = folder / f"{file_names[name]}.{extension}"
    return files


def export_animation(
    animation: Animation,
    path: Path,
    catalog: SpriteCatalog,
    cache: ImageCache,
    *,
    still: bool,
    alignment: Alignment = Alignment.BOTTOM,
    trimming: Trimming = FULL_SIZE,
    scale: int = 1,
    backgrounds: SpriteCatalog | None = None,
    matte: str = "#FFFFFF",
    is_cancelled: Callable[[], bool] = lambda: False,
    on_warning: Callable[[str], None] = lambda text: None,
) -> None:
    """Експортує анімацію (або її вибраний кадр, якщо `still`) у файл `path`.

    Формат визначає розширення. `backgrounds` – файли з папки фонів, а `matte` – колір,
    що замінить прозорість, якщо формат її не має. `scale` – у скільки разів збільшити
    готову картинку; формати зі сталим розміром його не враховують.
    Кадри без жодного видимого шару лишаються в анімації порожніми, щоб тривалість
    і нумерація збігалися з прев'ю.
    """
    exporter = exporter_for(path)

    frames = [animation.target_frame] if still else range(animation.frames_count)
    scene = scene_of(animation, catalog, backgrounds, alignment=alignment, trimming=trimming)
    images = render_scene(scene, frames, cache, is_cancelled=is_cancelled, on_warning=on_warning)
    drawn = [image for image in images if image is not None]
    if not drawn:
        if still:
            raise ExportError(f"кадр {animation.target_frame} порожній")
        raise ExportError("немає кадрів")

    size = drawn[0].size
    if exporter.max_side is None:
        scale = 1
    elif scale > (largest := largest_scale(size, len(images), exporter.max_side)):
        raise ExportError(
            f"збільшення ×{scale} завелике для цієї анімації (кадр {size[0]}×{size[1]}, "
            f"кадрів: {len(images)}). Можна щонайбільше ×{largest}"
        )

    if still:
        exporter.save_still(enlarge(drawn[0], scale), path)
        return

    if len(drawn) < len(images):
        on_warning(f"ℹ️ Порожніх кадрів: {len(images) - len(drawn)} з {len(images)}.")
    empty = Image.new("RGBA", size, (0, 0, 0, 0))
    ready = []
    for image in images:
        if is_cancelled():
            raise Cancelled
        image = enlarge(image or empty, scale)
        ready.append(image if exporter.transparent else _on_matte(image, matte))
    exporter.save_animation(ready, path, animation.duration_ms, on_warning)


def largest_scale(size: tuple[int, int], frames_count: int, max_side: int) -> int:
    """У скільки разів щонайбільше можна збільшити анімацію з такими кадрами."""
    width, height = size
    by_memory = math.isqrt(_MAX_ENLARGED_PIXELS // (width * height * frames_count))
    return max(1, min(max_side // max(size), by_memory))


def _on_matte(image: Image.Image, color: str) -> Image.Image:
    """Непрозора картинка з парними сторонами, яких потребує відеокодек."""
    canvas = Image.new(
        "RGBA", (image.width + image.width % 2, image.height + image.height % 2), color
    )
    canvas.alpha_composite(image)
    return canvas.convert("RGB")


_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


def safe_file_names(names: Sequence[str]) -> dict[str, str]:
    """Перетворює назви анімацій на унікальні імена файлів, допустимі у Windows."""
    result: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        base = _FORBIDDEN.sub("_", name).rstrip(". ") or "_"
        if _RESERVED.fullmatch(base):
            base = f"_{base}"
        candidate, number = base, 2
        while candidate.lower() in used:
            candidate, number = f"{base} ({number})", number + 1
        used.add(candidate.lower())
        result[name] = candidate
    return result
