import sys
from pathlib import Path

import av
import pytest
from av.video.reformatter import ColorRange, Colorspace
from PIL import Image, ImageSequence

from vivid_animator.core.catalog import SpriteCatalog
from vivid_animator.core.exporting import (
    ExportError,
    export_animation,
    export_file_name,
    files_in_folder,
    safe_file_names,
)
from vivid_animator.core.formats import EXPORTERS, enlarge
from vivid_animator.core.model import FULL_SIZE, Animation, Layer, Project, SpriteObject, Trimming
from vivid_animator.core.rendering import ImageCache


def export(game, tmp_path, *, still=False, keys=("x",), trimming=FULL_SIZE, scale=1, **settings):
    layers = tuple(Layer(key, key) for key in keys)
    animation = Animation(name="a", objects=(SpriteObject("o", "*", layers=layers),), **settings)
    look = {"still": still, "trimming": trimming, "scale": scale}
    path = tmp_path / export_file_name("v1.5", animation, **look)
    export_animation(animation, path, SpriteCatalog.scan(game.root), ImageCache(), **look)
    return path


def test_files_in_a_chosen_folder():
    animations = {
        "1": Animation("x:y"),
        "2": Animation("x?y", export_format="gif"),
        "3": Animation("новий", export_format="apng"),  # формат з новішої програми
        "4": Animation("зайва"),
    }
    project = Project(animations=animations)
    ids = ["1", "2", "3"]

    def names(export_format=None):
        files = files_in_folder(Path("/f"), project, ids, export_format)
        assert list(files) == ids and {path.parent for path in files.values()} == {Path("/f")}
        return [path.name for path in files.values()]

    assert names() == ["x_y.webp", "x_y (2).gif", "новий.apng"]
    assert names("sticker") == ["x_y.webm", "x_y (2).webm", "новий.webm"]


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


def pixel_art():
    """Кожен піксель іншого кольору, тож будь-яке змішування помітне."""
    image = Image.new("RGBA", (6, 5))
    image.putdata([(i * 8, i * 97 % 256, i * 53 % 256, 255) for i in range(30)])
    return image


@pytest.mark.parametrize(
    ("export_format", "still"), [("webp", False), ("webp", True), ("gif", False)]
)
def test_enlarged_pixels_are_exact_squares(game, tmp_path, export_format, still):
    art = pixel_art()
    game("x", 2, size=art.size)
    for file in game.root.rglob("x_*.png"):
        art.save(file)
    settings = {"frames_count": 2, "export_format": export_format, "still": still}
    path = export(game, tmp_path, scale=3, **settings)
    assert path.stem == ("v1.5_frame0_x3" if still else "v1.5_x3")
    with Image.open(path) as image:
        saved = image.convert("RGBA")
    assert saved.size == (18, 15)
    pixels = [(x, y) for x in range(18) for y in range(15)]
    assert all(saved.getpixel(p) == art.getpixel((p[0] // 3, p[1] // 3)) for p in pixels)

    both = export(game, tmp_path, scale=3, trimming=Trimming(True), **settings)
    assert both.stem == path.stem.replace("_x3", "_min_x3")
    with Image.open(both) as image:
        assert image.size == (18, 18)


def test_too_large_scale_names_the_largest_possible(game, tmp_path, monkeypatch):
    game("x", 2, size=(100, 200))
    with pytest.raises(ExportError, match="щонайбільше ×81$"):  # сторона WebP – до 16383
        export(game, tmp_path, scale=82, frames_count=2)
    monkeypatch.setattr("vivid_animator.core.exporting._MAX_ENLARGED_PIXELS", 100 * 200 * 2 * 9)
    with pytest.raises(ExportError, match="щонайбільше ×3$"):
        export(game, tmp_path, scale=4, frames_count=2)
    assert list(tmp_path.glob("*.webp")) == []
    with Image.open(export(game, tmp_path, scale=3, frames_count=2)) as image:
        assert image.size == (300, 600)


def test_large_webp_stays_small(tmp_path):
    """Типовий режим стиснення роздуває великі кадри, хоч нових деталей у них немає."""
    art = Image.radial_gradient("L").resize((125, 225))
    art = Image.merge("RGB", (art, art.rotate(180), art.transpose(Image.Transpose.FLIP_TOP_BOTTOM)))
    frames = [enlarge(image.convert("RGBA"), 8) for image in (art, art.rotate(90))]
    path = tmp_path / "x.webp"
    EXPORTERS["webp"].save_animation(frames, path, 100, print)
    frames[0].save(
        fast := tmp_path / "fast.webp", save_all=True, append_images=frames[1:], lossless=True
    )
    assert path.stat().st_size * 2 < fast.stat().st_size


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
    export_animation(animation, path, catalog, ImageCache(), still=False, matte="#2040C0")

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


def test_enlarged_mp4_keeps_colors_of_single_pixels(game, tmp_path):
    """У відео один колір на квадрат 2×2, тому без збільшення сусідні пікселі змішуються."""
    colors = ((220, 30, 40, 255), (30, 60, 210, 255))
    game("x", 1, size=(7, 5))
    (file,) = game.root.rglob("x_*.png")
    art = Image.new("RGBA", (7, 5))
    art.putdata([colors[i % 2] for i in range(35)])
    art.save(file)
    animation = Animation(name="a", objects=(SpriteObject("o", "*", layers=(Layer("x", "x"),)),))
    path = tmp_path / "x.mp4"
    catalog = SpriteCatalog.scan(game.root)
    export_animation(animation, path, catalog, ImageCache(), still=False, scale=8)
    (frame,), _ = read_video(path)
    assert frame.size == (56, 40)
    for x, y in ((0, 0), (1, 0), (3, 2), (6, 4)):
        center = frame.getpixel((x * 8 + 4, y * 8 + 4))
        assert all(abs(a - b) <= 12 for a, b in zip(center, art.getpixel((x, y)), strict=False))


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


@pytest.mark.parametrize("side", [10, 180, 300])
def test_sticker_has_sharp_pixels_and_fills_its_size(tmp_path, side):
    """Між двома кольорами – чітка межа, а не плавний перехід."""
    art = Image.new("RGBA", (side, side), (220, 30, 40, 255))
    art.paste((30, 60, 210, 255), (side // 2, 0, side, side))
    path = tmp_path / "x.webm"
    EXPORTERS["sticker"].save_animation([art], path, 100, print)
    (frame,), _ = read_sticker(path)
    assert frame.size == (512, 512)
    row = [frame.getpixel((x, 256)) for x in range(512)]
    mixed = [p for p in row if not is_near(p, (220, 30, 40)) and not is_near(p, (30, 60, 210))]
    assert len(mixed) <= 4


def is_near(pixel, color):
    return all(abs(a - b) <= 16 for a, b in zip(pixel, color, strict=False))


def test_sticker_ignores_scale(game, tmp_path):
    game("x", 1, size=(10, 10))
    animation = Animation(name="a", objects=(SpriteObject("o", "*", layers=(Layer("x", "x"),)),))
    path = tmp_path / "x.webm"
    catalog = SpriteCatalog.scan(game.root)
    export_animation(animation, path, catalog, ImageCache(), still=False, scale=100_000)
    (frame,), _ = read_sticker(path)
    assert frame.size == (512, 512)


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
