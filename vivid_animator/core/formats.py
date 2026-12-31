"""Формати, у яких зберігаються анімації.

Щоб додати формат, напишіть клас з методами `Exporter` і додайте його в `EXPORTERS`.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable, Sequence
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from PIL import Image

from .model import Trimming
from .trimming import trim

Warn = Callable[[str], None]


class ExportError(Exception):
    """Анімацію не експортовано; текст показується користувачу."""


class Exporter(Protocol):
    key: str  # значення `Animation.export_format`
    extension: str
    title: str
    next_step: str  # що зробити з файлом далі, якщо це не очевидно
    has_stills: bool  # чи можна зберегти окремий кадр
    transparent: bool  # якщо ні, отримує кадри вже на тлі й з парними сторонами
    max_side: int | None  # до скількох пікселів можна збільшити; None – розмір задає сам формат

    def save_still(self, frame: Image.Image, path: Path) -> None: ...

    def save_animation(
        self, frames: Sequence[Image.Image], path: Path, duration_ms: int, warn: Warn
    ) -> None: ...


class WebpExporter:
    key = "webp"
    extension = "webp"
    title = "WebP"
    next_step = ""
    has_stills = True
    transparent = True
    max_side = 16383  # більше формат не вміє

    _LARGE_FRAME = 1_000_000  # пікселів

    def save_still(self, frame: Image.Image, path: Path) -> None:
        frame.save(path, format="WEBP", lossless=True)

    def save_animation(
        self, frames: Sequence[Image.Image], path: Path, duration_ms: int, warn: Warn
    ) -> None:
        frames[0].save(
            path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            lossless=True,
            # Великі кадри типовий режим (0) стискає вдесятеро, а то й у сто разів гірше.
            # Старші режими повільніші, а файл від них буває навіть більшим, ніж від 1.
            method=1 if frames[0].width * frames[0].height > self._LARGE_FRAME else 0,
        )


class GifExporter:
    key = "gif"
    extension = "gif"
    title = "GIF"
    next_step = ""
    has_stills = True
    transparent = True
    max_side = 16383

    def save_still(self, frame: Image.Image, path: Path) -> None:
        frame.save(path, format="GIF")

    def save_animation(
        self, frames: Sequence[Image.Image], path: Path, duration_ms: int, warn: Warn
    ) -> None:
        # optimize=False – інакше стиснення дає помітні артефакти між кадрами.
        frames[0].save(
            path,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            disposal=2,
            optimize=False,
        )


class Mp4Exporter:
    """H.264 без звуку: саме так Telegram зберігає й показує «гіфки»."""

    key = "mp4"
    extension = "mp4"
    title = "MP4 для Telegram, без прозорості"
    next_step = ""
    has_stills = False
    transparent = False
    max_side = 4096  # більші відео відтворюють не всі пристрої

    def save_still(self, frame: Image.Image, path: Path) -> None:
        raise ExportError("MP4 підходить лише для анімацій, а не для одного кадру")

    def save_animation(
        self, frames: Sequence[Image.Image], path: Path, duration_ms: int, warn: Warn
    ) -> None:
        data = _encode_video(
            frames,
            Fraction(1000, duration_ms),
            container="mp4",
            codec="libx264",
            pixels="yuv420p",  # інших не розуміють поширені програвачі
            options={"crf": "16", "preset": "slow", "tune": "animation"},
        )
        path.write_bytes(data)


class StickerExporter:
    """Рухома наліпка – єдиний вид анімації, у якому Telegram зберігає прозорість.

    Вимоги: https://core.telegram.org/stickers/webm-vp9-encoding
    """

    key = "sticker"
    extension = "webm"
    title = "Наліпка Telegram для бота @Stickers, прозора"
    # Надісланий просто в чат файл Telegram показує як звичайне відео.
    next_step = (
        "Наліпкою файл зробить бот @Stickers: надішліть йому /newvideo, "
        "а потім цей файл саме як файл, а не як відео."
    )
    has_stills = False
    transparent = True
    max_side = None

    SIDE = 512  # довша сторона рівно така, інша – не більша
    MAX_FPS = 30
    MAX_DURATION_MS = 3000
    MAX_BYTES = 256 * 1000  # обережно: межа – «256 КБ» без уточнення, яких саме
    _BEST_QUALITY, _WORST_QUALITY = 18, 63  # CRF: що менше, то краще

    def save_still(self, frame: Image.Image, path: Path) -> None:
        raise ExportError("рухома наліпка підходить лише для анімацій, а не для одного кадру")

    def save_animation(
        self, frames: Sequence[Image.Image], path: Path, duration_ms: int, warn: Warn
    ) -> None:
        # Порожні краї лише зменшили б малюнок, бо розмір наліпки сталий.
        frames = [self._scaled(image) for image in trim(frames, Trimming(True, square_ratio=1))]
        frames, rate = self._fit_time(frames, duration_ms, warn)
        path.write_bytes(self._fit_size(frames, rate, warn))

    def _scaled(self, image: Image.Image) -> Image.Image:
        scale = self.SIDE / max(image.size)
        # Парні сторони: колір у відео зберігається для квадратів 2×2.
        size = tuple(max(2, round(side * scale / 2) * 2) for side in image.size)
        if scale <= 1:
            return image.resize(size, Image.Resampling.LANCZOS)
        # Плавне збільшення розмило б піксельну графіку. Тому кожен піксель спершу стає
        # квадратом, а до точного розміру зводяться вже квадрати: змішуються лише їхні межі.
        return enlarge(image, math.ceil(scale)).resize(size, Image.Resampling.BOX)

    def _fit_time(
        self, frames: Sequence[Image.Image], duration_ms: int, warn: Warn
    ) -> tuple[list[Image.Image], Fraction]:
        """Кадри й частота, що вкладаються в межі. Довшу анімацію пришвидшує, а не обрізає:
        інакше вона не повторювалася б плавно."""
        total = len(frames) * duration_ms
        if total > self.MAX_DURATION_MS:
            warn(
                f"⚠️ Наліпка триває щонайбільше {self.MAX_DURATION_MS // 1000} с, "
                f"тому анімацію ({total / 1000:g} с) пришвидшено."
            )
            total = self.MAX_DURATION_MS
        count = len(frames)
        # Трохи частіші кадри (33 мс – це 30,3 к/с) досить сповільнити; пропуск був би помітний.
        if count * 1000 > total * self.MAX_FPS * 1.05:
            count = max(1, total * self.MAX_FPS // 1000)
        count = min(count, self.MAX_DURATION_MS * self.MAX_FPS // 1000)
        chosen = [frames[index * len(frames) // count] for index in range(count)]
        return chosen, min(Fraction(count * 1000, total), Fraction(self.MAX_FPS))

    def _fit_size(self, frames: Sequence[Image.Image], rate: Fraction, warn: Warn) -> bytes:
        quality = self._BEST_QUALITY
        halving = 12.0  # на скільки CRF файл стає вдвічі меншим; далі уточнюється
        previous: tuple[int, int] | None = None
        while True:
            data = _encode_video(
                frames,
                rate,
                container="webm",
                codec="libvpx-vp9",
                pixels="yuva420p",
                options={
                    "crf": str(quality),
                    "b": "0",  # якість задає лише CRF
                    "auto-alt-ref": "0",  # несумісне з прозорістю
                    "cpu-used": "4",
                    "row-mt": "1",
                },
            )
            if len(data) <= self.MAX_BYTES:
                if quality > 40:
                    warn("⚠️ Якість наліпки помітно знижено, щоб уміститися у 256 КБ.")
                return data
            if quality == self._WORST_QUALITY:
                raise ExportError(
                    "анімація заскладна для наліпки: не вміщується у 256 КБ навіть з найнижчою "
                    "якістю. Спробуйте менше кадрів"
                )
            if previous is not None and len(data) < previous[1]:
                measured = (quality - previous[0]) / math.log2(previous[1] / len(data))
                halving = min(30.0, max(8.0, measured))
            previous = quality, len(data)
            step = math.ceil(halving * math.log2(len(data) / (self.MAX_BYTES * 0.97)))
            quality = min(self._WORST_QUALITY, quality + max(1, step))


EXPORTERS: dict[str, Exporter] = {
    exporter.key: exporter
    for exporter in (WebpExporter(), GifExporter(), StickerExporter(), Mp4Exporter())
}


def enlarge(image: Image.Image, scale: int) -> Image.Image:
    """Кожен піксель стає квадратом `scale` × `scale`, без згладжування."""
    if scale == 1:
        return image
    return image.resize((image.width * scale, image.height * scale), Image.Resampling.NEAREST)


def exporter_for(path: Path) -> Exporter:
    extension = path.suffix[1:].lower()
    for exporter in EXPORTERS.values():
        if exporter.extension == extension:
            return exporter
    raise ExportError(f"невідомий тип файлу «{path.suffix}»")


def _encode_video(
    frames: Sequence[Image.Image],
    rate: Fraction,
    *,
    container: str,
    codec: str,
    pixels: str,
    options: dict[str, str],
) -> bytes:
    """Відео без звуку. Прозорість зберігається, якщо її має формат `pixels`."""
    av, colors = _video_package()
    # Без позначки BT.709 програвачі вгадують, і кольори можуть змінитися.
    space, levels = colors.Colorspace.ITU709, colors.ColorRange.MPEG
    output = io.BytesIO()
    with av.open(output, "w", format=container) as file:
        stream = file.add_stream(codec, rate=rate, options=options)
        context = stream.codec_context
        context.width, context.height = frames[0].size
        context.pix_fmt = pixels
        context.colorspace = context.color_primaries = context.color_trc = space
        context.color_range = levels
        for image in frames:
            source = av.VideoFrame.from_bytes(
                image.convert("RGBA").tobytes(), image.width, image.height
            )
            frame = source.reformat(format=pixels, dst_colorspace=space, dst_color_range=levels)
            file.mux(stream.encode(frame))
        file.mux(stream.encode())
    return output.getvalue()


def _video_package() -> tuple[ModuleType, Any]:
    """PyAV. Після оновлення програми його ще може не бути, а решта форматів має працювати."""
    try:
        import av
        from av.video import reformatter
    except ImportError as error:
        raise ExportError(
            "для відео бракує пакета av. Виконайте в папці програми: pip install -e ."
        ) from error
    return av, reformatter
