"""Готові кадри анімації: спрайти поверх фону. Спільне для прев'ю та експорту.

Розмір кадру визначають лише спрайти (і обрізання порожніх країв), тому фон будь-якого
розміру не змінює пропорцій анімації: видно ту його частину, що опинилася за нею.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .catalog import SpriteCatalog
from .model import FULL_SIZE, Alignment, Animation, Trimming
from .rendering import (
    FREE_SPACE,
    READ_ERRORS,
    Area,
    Cancelled,
    ImageCache,
    Size,
    drawn_area,
    prepare,
    render_frames,
    shifted,
)
from .timeline import RenderLayer, background_layers, source_file, visible_layers
from .trimming import trim_area


@dataclass(frozen=True)
class Backdrop:
    """Увімкнений фон, готовий до малювання."""

    color: str  # порожньо – без заливки
    layers: tuple[RenderLayer, ...]
    catalog: SpriteCatalog | None  # None – папку фонів не вказано або ще не прочитано
    scale: int
    offset: tuple[int, int]


@dataclass(frozen=True)
class Scene:
    """Усе, від чого залежить вигляд анімації. Рівні сцени виглядають однаково."""

    layers: tuple[RenderLayer, ...]
    catalog: SpriteCatalog
    backdrop: Backdrop | None = None
    alignment: Alignment = Alignment.BOTTOM
    trimming: Trimming = FULL_SIZE


def scene_of(
    animation: Animation,
    catalog: SpriteCatalog,
    backgrounds: SpriteCatalog | None,
    *,
    alignment: Alignment = Alignment.BOTTOM,
    trimming: Trimming = FULL_SIZE,
) -> Scene:
    background, layers = animation.background, background_layers(animation)
    backdrop = None
    if background.enabled and (background.color or layers):
        offset = background.offset_x, background.offset_y
        backdrop = Backdrop(background.color, layers, backgrounds, background.scale, offset)
    return Scene(visible_layers(animation), catalog, backdrop, alignment, trimming)


def render_scene(
    scene: Scene,
    frames: Sequence[int],
    cache: ImageCache,
    *,
    highlight_key: str | None = None,
    highlight_background: bool = False,
    on_highlighted: Callable[[int, Area], None] = lambda index, area: None,
    is_cancelled: Callable[[], bool] = lambda: False,
    on_warning: Callable[[str], None] = lambda text: None,
) -> list[Image.Image | None]:
    """Малює кадри `frames`. Кадр, на якому нічого не видно, повертається як None.

    Виділяється шар `highlight_key` анімації або, якщо `highlight_background`, її фону.
    `on_highlighted` отримує місце кадру в `frames` і межі цього шару на готовому кадрі.
    """
    highlighted: list[tuple[int, Area]] = []
    images = render_frames(
        scene.layers,
        frames,
        scene.catalog,
        cache,
        alignment=scene.alignment,
        highlight_key=None if highlight_background else highlight_key,
        on_highlighted=lambda index, area: highlighted.append((index, area)),
        is_cancelled=is_cancelled,
        on_warning=on_warning,
    )
    area = trim_area(images, scene.trimming)
    left, top = area[:2] if area else (0, 0)
    for index, found in highlighted:
        on_highlighted(index, shifted(found, -left, -top))
    painter = None
    if scene.backdrop is not None:
        painter = _BackdropPainter(scene.backdrop, scene.alignment, cache, on_warning)
        painter.highlight_key = highlight_key if highlight_background else None
        canvas = next((image.size for image in images if image is not None), None)
        canvas = canvas or painter.own_size(frames)
        if canvas is None:
            return images
        painter.set_area(canvas, area or (0, 0, *canvas))

    result = []
    for index, (frame, image) in enumerate(zip(frames, images, strict=True)):
        if is_cancelled():
            raise Cancelled
        if image is not None and area is not None:
            image = image.crop(area)
        backdrop = None
        if painter:
            backdrop, found_areas = painter.paint(frame)
            for found in found_areas:
                on_highlighted(index, found)
        if image is not None and backdrop is not None:
            image = Image.alpha_composite(backdrop, image)
        result.append(image or backdrop)
    return result


class _BackdropPainter:
    """Малює фон під область `area` полотна анімації.

    Шари фону вирівнюються за полотном так само, як спрайти, і масштабуються разом
    навколо тієї самої точки.
    """

    highlight_key: str | None = None

    def __init__(
        self,
        backdrop: Backdrop,
        alignment: Alignment,
        cache: ImageCache,
        on_warning: Callable[[str], None],
    ):
        self._backdrop = backdrop
        self._free_space = FREE_SPACE[alignment]
        self._cache = cache
        self._on_warning = on_warning
        self._broken: set[Path] = set()
        self._canvas: Size = (0, 0)
        self._area: Area = (0, 0, 0, 0)
        # Фон здебільшого однаковий на всіх кадрах.
        self._painted: dict[tuple, tuple[Image.Image | None, list[Area]]] = {}

    def set_area(self, canvas: Size, area: Area) -> None:
        self._canvas, self._area = canvas, area

    def own_size(self, frames: Sequence[int]) -> Size | None:
        """Розмір кадру, коли спрайтів немає: найбільше зображення фону без масштабу."""
        paths = {path for frame in frames for _, path in self._visible(frame)}
        sizes = [size for path in paths if (size := self._read(self._cache.size, path))]
        return (max(s[0] for s in sizes), max(s[1] for s in sizes)) if sizes else None

    def paint(self, frame: int) -> tuple[Image.Image | None, list[Area]]:
        """Зображення (None – на кадрі фону немає) і межі виділеного шару на ньому.

        Зображення спільне для кадрів: змінювати його не можна.
        """
        visible = self._visible(frame)
        if visible not in self._painted:
            self._painted[visible] = self._paint(visible)
        return self._painted[visible]

    def _visible(self, frame: int) -> tuple[tuple[RenderLayer, Path], ...]:
        catalog = self._backdrop.catalog
        if catalog is None:
            return ()
        sources = ((layer, source_file(layer, frame, catalog)) for layer in self._backdrop.layers)
        return tuple((layer, path) for layer, path in sources if path is not None)

    def _paint(
        self, visible: tuple[tuple[RenderLayer, Path], ...]
    ) -> tuple[Image.Image | None, list[Area]]:
        color = self._backdrop.color
        images = [(layer, self._read(self._cache.load, path)) for layer, path in visible]
        if not color and not any(image for _, image in images):
            return None, []
        left, top, right, bottom = self._area
        highlighted_areas = []
        result = Image.new("RGBA", (right - left, bottom - top), color or (0, 0, 0, 0))
        for layer, image in images:
            if image is not None:
                highlighted = layer.key == self.highlight_key
                place = self._place(image, layer)
                self._draw(result, prepare(image, layer, highlighted=highlighted), place)
                if highlighted and (drawn := drawn_area(image, layer)):
                    highlighted_areas.append(_scaled_area(drawn, image.size, place))
        return result, highlighted_areas

    def _place(self, image: Image.Image, layer: RenderLayer) -> Area:
        """Де на готовому кадрі має бути все зображення шару."""
        scale = self._backdrop.scale / 100
        offsets = layer.settings.offset_x, layer.settings.offset_y
        size, position = [], []
        for axis in (0, 1):
            side = max(1, round(image.size[axis] * scale))
            aligned = (self._canvas[axis] - side) * self._free_space[axis] // 2
            shift = round(offsets[axis] * scale) + self._backdrop.offset[axis]
            size.append(side)
            position.append(aligned + shift - self._area[axis])
        (width, height), (x, y) = size, position
        return x, y, x + width, y + height

    @staticmethod
    def _draw(result: Image.Image, image: Image.Image, place: Area) -> None:
        # Збільшується лише видима частина: фон у повному розмірі міг би не вміститися в пам'ять.
        x, y = place[:2]
        width, height = place[2] - x, place[3] - y
        box = (max(0, -x), max(0, -y), min(width, result.width - x), min(height, result.height - y))
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        if (width, height) == image.size:
            part = image.crop(box)
        else:
            ratio_x, ratio_y = image.width / width, image.height / height
            part = image.resize(
                (box[2] - box[0], box[3] - box[1]),
                Image.Resampling.LANCZOS,
                box=(box[0] * ratio_x, box[1] * ratio_y, box[2] * ratio_x, box[3] * ratio_y),
            )
        result.alpha_composite(part, (x + box[0], y + box[1]))

    def _read(self, read: Callable, path: Path):
        """Результат `read(path)` або None, якщо файл пошкоджено."""
        try:
            return read(path)
        except READ_ERRORS as error:
            if path not in self._broken:
                self._broken.add(path)
                self._on_warning(f"⚠️ Не вдалося прочитати {path.name}: {error}")
            return None


def _scaled_area(area: Area, size: Size, place: Area) -> Area:
    """Межі `area` зображення розміром `size`, коли його вписано в `place`."""
    ratio_x, ratio_y = (place[2] - place[0]) / size[0], (place[3] - place[1]) / size[1]
    return (
        place[0] + math.floor(area[0] * ratio_x),
        place[1] + math.floor(area[1] * ratio_y),
        place[0] + math.ceil(area[2] * ratio_x),
        place[1] + math.ceil(area[3] * ratio_y),
    )
