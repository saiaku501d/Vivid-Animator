"""Зведення готових кадрів до мінімального розміру."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import Image

from .model import Trimming


def trim(images: Sequence[Image.Image | None], trimming: Trimming) -> list[Image.Image | None]:
    """Обрізає порожні краї однаково для всіх кадрів, щоб рух не зсувався.

    Потім доповнює до квадрата з малюнком посередині, якщо сторони не надто різні.
    """
    boxes = [box for image in images if image is not None and (box := image.getbbox())]
    if not trimming.enabled or not boxes:
        return list(images)
    left, top = min(box[0] for box in boxes), min(box[1] for box in boxes)
    width = max(box[2] for box in boxes) - left
    height = max(box[3] for box in boxes) - top

    side = max(width, height)
    if side <= min(width, height) * trimming.square_ratio:
        left -= (side - width) // 2
        top -= (side - height) // 2
        width = height = side
    # Усе, що виходить за межі кадру, crop заповнює прозорим.
    area = (left, top, left + width, top + height)
    return [image.crop(area) if image is not None else None for image in images]
