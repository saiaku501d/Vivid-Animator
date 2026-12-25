import sys

import av
import pytest
from av.video.reformatter import ColorRange, Colorspace
from PIL import Image, ImageSequence

from vivid_animator.core.catalog import SpriteCatalog
from vivid_animator.core.exporting import (
    ExportError,
    export_animation,
    export_file_name,
    safe_file_names,
)
from vivid_animator.core.formats import EXPORTERS
from vivid_animator.core.model import FULL_SIZE, Animation, Layer, SpriteObject, Trimming
from vivid_animator.core.rendering import ImageCache


def export(game, tmp_path, *, still=False, keys=("x",), trimming=FULL_SIZE, **settings):
    layers = tuple(Layer(key, key) for key in keys)
    animation = Animation(name="a", objects=(SpriteObject("o", "*", layers=layers),), **settings)
    path = tmp_path / export_file_name("v1.5", animation, still=still, trimming=trimming)
    catalog = SpriteCatalog.scan(game.root)
    export_animation(animation, path, catalog, ImageCache(), still=still, trimming=trimming)
    return path


def total_duration(path):
    with Image.open(path) as image:
        total = 0
        for frame in ImageSequence.Iterator(image):
            frame.load()
            total += frame.info["duration"]
        return total


@pytest.mark.parametrize("export_format", ["webp", "gif"])
def test_empty_frames_keep_animation_length(game, tmp_path, export_format):
    game("x", [1, 4])
    path = export(game, tmp_path, frames_count=6, duration_ms=50, export_format=export_format)
    assert path.name == f"v1.5.{export_format}"
    assert total_duration(path) == 6 * 50


def test_frames_of_different_size_are_exported(game, tmp_path):
    game("x", 3, size=(4, 4))
    game("late", [2], size=(9, 9))
    path = export(game, tmp_path, keys=("x", "late"), frames_count=3)
    with Image.open(path) as image:
        assert image.size == (9, 9)


def test_still_exports_exactly_the_chosen_frame(game, tmp_path):
    game("x", [0], color=(255, 0, 0, 255))
    game("x", [2], color=(0, 0, 255, 255))
    path = export(game, tmp_path, still=True, frames_count=3, target_frame=2)
    assert path.name == "v1.5_frame2.webp"
    with Image.open(path) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == (0, 0, 255, 255)


@pytest.mark.parametrize("export_format", ["webp", "gif"])
def test_minimal_size(game, tmp_path, export_format):
    game("wide", 2, size=(40, 60), color=(0, 0, 0, 0))  # порожнє полотно, як у готових асетів
    game("x", 2, size=(10, 12))
    settings = {"keys": ("wide", "x"), "frames_count": 3, "export_format": export_format}
    full = export(game, tmp_path, **settings)
    small = export(game, tmp_path, trimming=Trimming(True), **settings)
    assert (full.stem, small.stem) == ("v1.5", "v1.5_min")
    with Image.open(full) as before, Image.open(small) as after:
        assert (before.size, after.size) == ((40, 60), (12, 12))
    assert total_duration(small) == total_duration(full) == 300


def test_extension_defines_the_format(game, tmp_path):
    game("x", 1)
    animation = Animation(name="a", objects=(SpriteObject("o", "*", layers=(Layer("x", "x"),)),))
    catalog = SpriteCatalog.scan(game.root)
    export_animation(animation, tmp_path / "a.GIF", catalog, ImageCache(), still=False)
    with Image.open(tmp_path / "a.GIF") as image:
        assert image.format == "GIF"
    with pytest.raises(ExportError):
        export_animation(animation, tmp_path / "a.txt", catalog, ImageCache(), still=False)


def read_video(path):
    """Кадри в RGB і тривалість у мілісекундах."""
    with av.open(str(path)) as container:
        assert not container.streams.audio  # інакше Telegram покаже відео, а не «гіфку»
        (stream,) = container.streams.video
        codec = stream.codec_context
        assert (codec.name, codec.pix_fmt) == ("h264", "yuv420p")
        assert (codec.colorspace, codec.color_range) == (Colorspace.ITU709, ColorRange.MPEG)
        rgb = {
            "format": "rgb24",
            "src_colorspace": Colorspace.ITU709,
            "dst_colorspace": Colorspace.ITU709,
            "src_color_range": ColorRange.MPEG,
            "dst_color_range": ColorRange.JPEG,
        }
        frames = [frame.reformat(**rgb).to_image() for frame in container.decode(stream)]
        return frames, round(stream.duration * stream.time_base * 1000)


def is_close(color, expected):
    return all(abs(a - b) <= 4 for a, b in zip(color, expected, strict=True))


def test_mp4_for_telegram(game, tmp_path):
    game("canvas", 1, size=(65, 41), color=(0, 0, 0, 0))
    game("x", [0, 2], size=(21, 20), color=(200, 40, 60, 255))
    animation = Animation(
        name="a",
        frames_count=4,
        duration_ms=70,
        objects=(SpriteObject("o", "*", layers=(Layer("canvas", "canvas"), Layer("x", "x"))),),
    )
    path = tmp_path / "а.mp4"
    catalog = SpriteCatalog.scan(game.root)
    export_animation(animation, path, catalog, ImageCache(), still=False, background="#2040C0")

    frames, duration = read_video(path)
    assert (len(frames), duration) == (4, 4 * 70)
    assert frames[0].size == (66, 42)  # парні сторони
    background, sprite = (32, 64, 192), (200, 40, 60)
    for index, center in enumerate((sprite, background, sprite, background)):
        assert is_close(frames[index].getpixel((32, 32)), center), index
        assert is_close(frames[index].getpixel((5, 5)), background)
        assert is_close(frames[index].getpixel((65, 41)), background)

    with pytest.raises(ExportError):
        export_animation(animation, path, catalog, ImageCache(), still=True)


def read_sticker(path):
    """Кадри з прозорістю (її віддає лише libvpx) і тривалість у мілісекундах."""
    with av.open(str(path)) as container:
        assert not container.streams.audio
        (stream,) = container.streams.video
        assert stream.codec_context.name == "vp9"
        decoder = av.CodecContext.create("libvpx-vp9", "r")
        frames = []
        for packet in container.demux(stream):
            for frame in decoder.decode(packet):
                plane = frame.reformat(format="rgba", src_colorspace=Colorspace.ITU709).planes[0]
                size, stride = (frame.width, frame.height), plane.line_size
                frames.append(Image.frombytes("RGBA", size, bytes(plane), "raw", "RGBA", stride))
        return frames, round(container.duration / 1000)


def test_sticker_keeps_transparency(game, tmp_path):
    game("canvas", 1, size=(300, 200), color=(0, 0, 0, 0))
    game("x", [0, 2], size=(60, 80), color=(200, 40, 60, 255))
    game("glass", 4, size=(30, 100), color=(40, 90, 220, 128))
    keys = ("canvas", "glass", "x")
    animation = Animation(
        name="a",
        frames_count=4,
        duration_ms=100,
        objects=(SpriteObject("o", "*", layers=tuple(Layer(key, key) for key in keys)),),
    )
    path = tmp_path / "наліпка.webm"
    export_animation(animation, path, SpriteCatalog.scan(game.root), ImageCache(), still=False)

    frames, duration = read_sticker(path)
    assert (len(frames), duration) == (4, 400)
    assert path.stat().st_size <= 256_000
    # Малюнок 60×100 без порожніх країв збільшено до 512 за довшою стороною.
    assert {frame.size for frame in frames} == {(308, 512)}
    assert is_close(frames[0].getpixel((20, 300)), (200, 40, 60, 255))
    assert frames[0].getpixel((20, 30))[3] <= 2
    assert is_close(frames[1].getpixel((154, 50)), (40, 90, 220, 128))
    assert frames[1].getpixel((20, 300))[3] <= 2

    with pytest.raises(ExportError):
        export_animation(animation, path, SpriteCatalog.scan(game.root), ImageCache(), still=True)


@pytest.mark.parametrize(
    ("count", "duration_ms", "expected_count", "expected_duration", "warned"),
    [
        (60, 33, 60, 2000, False),  # 30,3 к/с: лише сповільнено до 30
        (40, 20, 24, 800, False),  # 50 к/с: частину кадрів пропущено
        (45, 100, 45, 3000, True),  # 4,5 с: пришвидшено
        (200, 50, 90, 3000, True),
        (1, 100, 1, 100, False),
    ],
)
def test_sticker_time_limits(
    tmp_path, count, duration_ms, expected_count, expected_duration, warned
):
    warnings = []
    frames = [Image.new("RGBA", (8, 8), (index, 0, 0, 255)) for index in range(count)]
    path = tmp_path / "x.webm"
    EXPORTERS["sticker"].save_animation(frames, path, duration_ms, warnings.append)
    saved, duration = read_sticker(path)
    assert len(saved) == expected_count
    assert abs(duration - expected_duration) <= 1 and duration <= 3000
    assert bool(warnings) == warned


def test_sticker_size_limit(tmp_path, monkeypatch):
    """Якість знижується, доки файл не вміститься; якщо не вийде – зрозуміла помилка."""
    sticker = EXPORTERS["sticker"]
    noise = Image.effect_noise((128, 128), 90).convert("RGBA")
    frames = [noise.rotate(angle) for angle in (0, 90, 180)]
    path, warnings = tmp_path / "x.webm", []
    sticker.save_animation(frames, path, 100, warnings.append)
    monkeypatch.setattr(type(sticker), "MAX_BYTES", path.stat().st_size // 4)
    sticker.save_animation(frames, path, 100, warnings.append)
    assert path.stat().st_size <= sticker.MAX_BYTES
    assert len(warnings) == 1

    path.unlink()
    monkeypatch.setattr(type(sticker), "MAX_BYTES", 100)
    with pytest.raises(ExportError, match="заскладна"):
        sticker.save_animation(frames, path, 100, warnings.append)
    assert not path.exists()


def test_missing_video_package_is_explained(game, tmp_path, monkeypatch):
    """Після оновлення програми пакета ще може не бути; решта форматів має працювати."""
    monkeypatch.setitem(sys.modules, "av", None)
    game("x", 1)
    assert export(game, tmp_path).exists()
    for export_format in ("mp4", "sticker"):
        with pytest.raises(ExportError, match="pip install"):
            export(game, tmp_path, export_format=export_format)


def test_nothing_to_export(game, tmp_path):
    game("x", [0])
    with pytest.raises(ExportError):
        export(game, tmp_path, keys=("absent",))
    with pytest.raises(ExportError):
        export(game, tmp_path, still=True, frames_count=2, target_frame=1)
    with pytest.raises(ExportError):
        export(game, tmp_path, export_format="bmp")


def test_safe_file_names():
    names = ["Ходьба (копія)", "a/b", "a:b", "A?B", "CON", "крапка.", "..."]
    assert list(safe_file_names(names).values()) == [
        "Ходьба (копія)", "a_b", "a_b (2)", "A_B (3)", "_CON", "крапка", "_",
    ]  # fmt: skip
