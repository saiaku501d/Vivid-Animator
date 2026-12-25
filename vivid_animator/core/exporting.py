"""Збереження готових анімацій у файли. Самі формати – у `formats.py`."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path

from PIL import Image

from .catalog import SpriteCatalog
from .formats import EXPORTERS, ExportError, exporter_for
from .model import FULL_SIZE, Alignment, Animation, Trimming
from .rendering import ImageCache, render_frames
from .timeline import visible_layers
from .trimming import trim


def export_file_name(base: str, animation: Animation, *, still: bool, trimming: Trimming) -> str:
    """Ім'я файлу у звичайному місці. Різні види експорту не перезаписують один одного."""
    exporter = EXPORTERS.get(animation.export_format)
    if exporter is None:
        raise ExportError(f"невідомий формат «{animation.export_format}»")
    frame = f"_frame{animation.target_frame}" if still else ""
    size = "_min" if trimming.enabled else ""
    return f"{base}{frame}{size}.{exporter.extension}"


def export_animation(
    animation: Animation,
    path: Path,
    catalog: SpriteCatalog,
    cache: ImageCache,
    *,
    still: bool,
    alignment: Alignment = Alignment.BOTTOM,
    trimming: Trimming = FULL_SIZE,
    background: str = "#FFFFFF",
    is_cancelled: Callable[[], bool] = lambda: False,
    on_warning: Callable[[str], None] = lambda text: None,
) -> None:
    """Експортує анімацію (або її вибраний кадр, якщо `still`) у файл `path`.

    Формат визначає розширення; `background` – колір тла, якщо він не має прозорості.
    Кадри без жодного видимого шару лишаються в анімації порожніми, щоб тривалість
    і нумерація збігалися з прев'ю.
    """
    exporter = exporter_for(path)

    frames = [animation.target_frame] if still else range(animation.frames_count)
    images = render_frames(
        visible_layers(animation),
        frames,
        catalog,
        cache,
        alignment=alignment,
        is_cancelled=is_cancelled,
        on_warning=on_warning,
    )
    images = trim(images, trimming)
    drawn = [image for image in images if image is not None]
    if not drawn:
        if still:
            raise ExportError(f"кадр {animation.target_frame} порожній")
        raise ExportError("немає кадрів")

    if still:
        exporter.save_still(drawn[0], path)
        return

    if len(drawn) < len(images):
        on_warning(f"ℹ️ Порожніх кадрів: {len(images) - len(drawn)} з {len(images)}.")
    size = drawn[0].size
    filled = [image or Image.new("RGBA", size, (0, 0, 0, 0)) for image in images]
    if not exporter.transparent:
        filled = [_on_background(image, background) for image in filled]
    exporter.save_animation(filled, path, animation.duration_ms, on_warning)


def _on_background(image: Image.Image, color: str) -> Image.Image:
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
