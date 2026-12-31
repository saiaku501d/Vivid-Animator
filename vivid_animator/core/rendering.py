"""Склейка шарів одного каталогу в кадри. Фон під них підкладає `scene.py`."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .catalog import SpriteCatalog
from .model import Alignment
from .timeline import RenderLayer, source_file

Size = tuple[int, int]
Area = tuple[int, int, int, int]  # ліва, верхня, права, нижня межі
_HIGHLIGHT_COLOR = (255, 50, 50)
_HIGHLIGHT_STRENGTH = 0.6
# Частка вільного місця ліворуч і вгорі, у половинах: 0 – край, 1 – центр, 2 – інший край.
FREE_SPACE = {
    Alignment.TOP_LEFT: (0, 0),
    Alignment.TOP: (1, 0),
    Alignment.TOP_RIGHT: (2, 0),
    Alignment.LEFT: (0, 1),
    Alignment.CENTER: (1, 1),
    Alignment.RIGHT: (2, 1),
    Alignment.BOTTOM_LEFT: (0, 2),
    Alignment.BOTTOM: (1, 2),
    Alignment.BOTTOM_RIGHT: (2, 2),
}
# Pillow повідомляє про пошкоджені файли різними типами винятків.
READ_ERRORS = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


@dataclass(frozen=True)
class Highlight:
    """Які шари виділити. Ключі – малими літерами, як у `RenderLayer`."""

    tinted: frozenset[str] = frozenset()  # підфарбувати
    outlined: str | None = None  # повідомити межі шару, щоб довкола намалювали рамку
    background: bool = False  # йдеться про шари фону, а не самої анімації


NO_HIGHLIGHT = Highlight()


class Cancelled(Exception):
    """Роботу скасовано, результат більше не потрібен."""


class ImageCache:
    """Розкодовані PNG в пам'яті. Витісняє найдавніші, потокобезпечний.

    До ключа входять час зміни й розмір файлу, тому перемальований спрайт
    буде прочитано заново. Повернуті зображення спільні – змінювати їх не можна.
    """

    def __init__(self, max_bytes: int = 512 * 1024 * 1024):
        self._max_bytes = max_bytes
        self._used_bytes = 0
        self._images: OrderedDict[tuple, Image.Image] = OrderedDict()
        self._lock = threading.Lock()

    def load(self, path: Path) -> Image.Image:
        key = self._key(path)
        with self._lock:
            if key in self._images:
                self._images.move_to_end(key)
                return self._images[key]
        with Image.open(path) as file:
            image = file.convert("RGBA")
        with self._lock:
            if key not in self._images:
                self._images[key] = image
                self._used_bytes += _byte_size(image)
            while self._used_bytes > self._max_bytes and len(self._images) > 1:
                _, evicted = self._images.popitem(last=False)
                self._used_bytes -= _byte_size(evicted)
        return image

    def size(self, path: Path) -> Size:
        """Розмір без розкодування всього файлу."""
        key = self._key(path)
        with self._lock:
            if key in self._images:
                return self._images[key].size
        with Image.open(path) as file:
            return file.size

    @staticmethod
    def _key(path: Path) -> tuple:
        stat = path.stat()
        return path, stat.st_mtime_ns, stat.st_size


def render_frames(
    layers: Sequence[RenderLayer],
    frames: Sequence[int],
    catalog: SpriteCatalog,
    cache: ImageCache,
    *,
    alignment: Alignment = Alignment.BOTTOM,
    highlight: Highlight = NO_HIGHLIGHT,
    on_outlined: Callable[[int, Area], None] = lambda index, area: None,
    is_cancelled: Callable[[], bool] = lambda: False,
    on_warning: Callable[[str], None] = lambda text: None,
) -> list[Image.Image | None]:
    """Малює кадри `frames`. Кадр, на якому нічого не видно, повертається як None.

    Полотно спільне для всіх кадрів і вміщує найбільший шар. Шари
    розміщуються за `alignment`, а зміщення відраховується від цього положення.

    `on_outlined` отримує місце кадру в `frames` і межі шару `highlight.outlined` на
    полотні щоразу, коли його намальовано; вони можуть виходити за полотно.
    """
    broken: set[Path] = set()
    left, top = FREE_SPACE[alignment]

    def report_broken(path: Path, error: Exception) -> None:
        if path not in broken:
            broken.add(path)
            on_warning(f"⚠️ Не вдалося прочитати {path.name}: {error}")

    width = height = 0
    plan: list[list[tuple[RenderLayer, Path]]] = []
    for frame in frames:
        sources = []
        for layer in layers:
            path = source_file(layer, frame, catalog)
            if path is None or path in broken:
                continue
            try:
                layer_width, layer_height = cache.size(path)
            except READ_ERRORS as error:
                report_broken(path, error)
                continue
            width, height = max(width, layer_width), max(height, layer_height)
            sources.append((layer, path))
        plan.append(sources)
        if is_cancelled():
            raise Cancelled

    result: list[Image.Image | None] = []
    for index, sources in enumerate(plan):
        canvas = None
        for layer, path in sources:
            if is_cancelled():
                raise Cancelled
            if path in broken:
                continue
            try:
                image = cache.load(path)
            except READ_ERRORS as error:
                report_broken(path, error)
                continue
            if canvas is None:
                canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            area = drawn_area(image, layer) if layer.key == highlight.outlined else None
            image = prepare(image, layer, tinted=layer.key in highlight.tinted)
            x = (width - image.width) * left // 2 + layer.settings.offset_x
            y = (height - image.height) * top // 2 + layer.settings.offset_y
            _composite(canvas, image, x, y)
            if area is not None:
                on_outlined(index, shifted(area, x, y))
        result.append(canvas)
    return result


def drawn_area(image: Image.Image, layer: RenderLayer) -> Area | None:
    """Межі малюнка без порожніх країв. Непрозорість шару на них не впливає."""
    area = image.getbbox()
    if area is not None and layer.settings.mirrored:
        area = (image.width - area[2], area[1], image.width - area[0], area[3])
    return area


def shifted(area: Area, x: int, y: int) -> Area:
    return area[0] + x, area[1] + y, area[2] + x, area[3] + y


def prepare(image: Image.Image, layer: RenderLayer, *, tinted: bool) -> Image.Image:
    """Застосовує налаштування шару, крім зміщення. Саме `image` не змінюється."""
    opacity = layer.settings.opacity
    if opacity < 100:
        alpha = image.getchannel("A").point(lambda value: int(value * (opacity / 100.0)))
        image = image.copy()
        image.putalpha(alpha)
    if layer.settings.mirrored:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if tinted:
        tint = Image.new("RGB", image.size, _HIGHLIGHT_COLOR)
        tint.putalpha(image.getchannel("A"))
        image = Image.blend(image, tint, _HIGHLIGHT_STRENGTH)
    return image


def _composite(canvas: Image.Image, image: Image.Image, x: int, y: int) -> None:
    """Накладає `image`, обрізаючи те, що виходить за межі полотна."""
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(image.width, canvas.width - x), min(image.height, canvas.height - y)
    if left < right and top < bottom:
        canvas.alpha_composite(image, (x + left, y + top), (left, top, right, bottom))


def _byte_size(image: Image.Image) -> int:
    return image.width * image.height * 4
