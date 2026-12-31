"""Фон за анімацією: розміри, масштаб, обрізання, кадри."""

from dataclasses import replace

import pytest
from PIL import Image

from vivid_animator.core.catalog import SpriteCatalog
from vivid_animator.core.model import (
    DEFAULT_NAMING,
    Alignment,
    Animation,
    Background,
    Layer,
    LayerSettings,
    SpriteObject,
    Trimming,
)
from vivid_animator.core.naming import background_naming
from vivid_animator.core.rendering import ImageCache
from vivid_animator.core.scene import render_scene, scene_of

RED, BLUE, GREEN = (255, 0, 0, 255), (0, 0, 255, 255), (0, 128, 0, 255)
CLEAR = (0, 0, 0, 0)


@pytest.fixture
def backgrounds(tmp_path):
    """Папка фонів. Виклик `backgrounds("forest", image)` додає файл."""
    root = tmp_path / "backgrounds"
    root.mkdir()

    def add(name, image):
        image.save(root / f"{name}.png")

    add.root = root
    return add


def layer(key, **settings):
    return SpriteObject(key, key, layers=(Layer(key, key),), settings=LayerSettings(**settings))


def render(game, backgrounds, background, *, keys=("hero",), frames=1, warnings=None, **options):
    animation = Animation("a", objects=tuple(layer(key) for key in keys), background=background)
    scene = scene_of(
        animation,
        SpriteCatalog.scan(game.root),
        SpriteCatalog.scan(backgrounds.root, background_naming(DEFAULT_NAMING)),
        **options,
    )
    report = warnings.append if warnings is not None else lambda text: None
    return render_scene(scene, range(frames), ImageCache(), on_warning=report)


def striped(width, height):
    """Кожен стовпець і рядок має свій колір, тож видно, яку частину взято."""
    image = Image.new("RGBA", (width, height))
    image.putdata([(x, y, 200, 255) for y in range(height) for x in range(width)])
    return image


def test_background_does_not_change_the_frame(game, backgrounds):
    game("hero", 1, size=(10, 20), color=CLEAR)
    backgrounds("wide_02", striped(100, 60))
    (image,) = render(game, backgrounds, Background(objects=(layer("wide_02"),)))
    assert image.size == (10, 20)
    # Як і спрайти, фон вирівняно за серединою низу.
    assert image.getpixel((0, 0)) == (45, 40, 200, 255)
    assert image.getpixel((9, 19)) == (54, 59, 200, 255)

    background = Background(objects=(layer("wide_02", offset_x=5),), offset_x=-2, offset_y=3)
    (image,) = render(game, backgrounds, background, alignment=Alignment.TOP_LEFT)
    assert image.getpixel((0, 5)) == CLEAR  # фон зсунуто, тут його вже немає
    assert image.getpixel((3, 3)) == (0, 0, 200, 255)


def test_scale_keeps_layers_together(game, backgrounds):
    """Зображення й відстані між ними змінюються однаково, навколо точки вирівнювання."""
    game("hero", 1, size=(80, 80), color=CLEAR)
    backgrounds("sky", Image.new("RGBA", (40, 40), BLUE))
    backgrounds("tree", Image.new("RGBA", (10, 10), GREEN))
    objects = (layer("sky"), layer("tree", offset_x=10, offset_y=-10))
    (image,) = render(game, backgrounds, Background(objects=objects, scale=200))
    assert image.getchannel("A").getextrema() == (255, 255)
    # 20×20 посередині низу (30..50, 60..80), зсунуте на 20 праворуч і вгору.
    assert image.getchannel("B").point(lambda value: 255 - value).getbbox() == (50, 40, 70, 60)

    (image,) = render(game, backgrounds, Background(objects=objects[:1], scale=25))
    assert image.getbbox() == (35, 70, 45, 80)


def test_huge_scale_draws_only_the_visible_part(game, backgrounds):
    game("hero", 1, size=(50, 50), color=CLEAR)
    backgrounds("big", Image.new("RGBA", (4000, 3000), BLUE))
    (image,) = render(game, backgrounds, Background(objects=(layer("big"),), scale=1000))
    assert image.getcolors() == [(50 * 50, BLUE)]


def test_minimal_size_ignores_the_background(game, backgrounds):
    game("canvas", 1, size=(60, 60), color=CLEAR)
    game("hero", 1, size=(10, 12), color=RED)
    backgrounds("wide", striped(100, 60))
    background = Background(objects=(layer("wide"),))
    keys = ("canvas", "hero")
    (full,) = render(game, backgrounds, background, keys=keys)
    (small,) = render(game, backgrounds, background, keys=keys, trimming=Trimming(True))
    assert (full.size, small.size) == ((60, 60), (12, 12))
    assert small.tobytes() == full.crop((24, 48, 36, 60)).tobytes()
    assert small.getpixel((0, 0)) == (44, 48, 200, 255)  # доповнення до квадрата – теж фон


def test_color_lies_under_images(game, backgrounds):
    game("hero", 1, size=(4, 4), color=CLEAR)
    backgrounds("half", Image.new("RGBA", (2, 4), (0, 0, 0, 128)))
    background = Background(color="#FF0000", objects=(layer("half"),))
    (image,) = render(game, backgrounds, background)
    assert image.getpixel((0, 0)) == RED
    assert image.getpixel((1, 0)) == (127, 0, 0, 255)
    (off,) = render(game, backgrounds, replace(background, enabled=False))
    assert off.getbbox() is None


def test_static_background_is_visible_on_every_frame(game, backgrounds):
    game("hero", [0, 2], size=(4, 4), color=RED)
    backgrounds("sky", Image.new("RGBA", (6, 6), BLUE))
    backgrounds("sun", Image.new("RGBA", (6, 6), GREEN))
    # Діапазон міг лишитися від шару, колись перенесеного з анімації.
    objects = (layer("sky", frame_range="3-5"), layer("sun", start_frame=3))
    images = render(game, backgrounds, Background(objects=objects), frames=4)
    assert [image.getpixel((0, 0)) for image in images] == [RED, BLUE, RED, GREEN]


def test_without_sprites_the_frame_is_the_background(game, backgrounds):
    backgrounds("sky", Image.new("RGBA", (30, 20), BLUE))
    (image,) = render(game, backgrounds, Background(objects=(layer("sky"),), scale=50), keys=())
    assert image.size == (30, 20)
    assert render(game, backgrounds, Background(color="#FFFFFF"), keys=()) == [None]


def test_unreadable_background_is_reported_once(game, backgrounds):
    game("hero", 3, size=(4, 4), color=RED)
    (backgrounds.root / "bad.png").write_bytes(b"not an image")
    warnings = []
    background = Background(objects=(layer("bad"), layer("missing")))
    images = render(game, backgrounds, background, frames=3, warnings=warnings)
    assert [image.getpixel((0, 0)) for image in images] == [RED] * 3
    assert len(warnings) == 1 and "bad.png" in warnings[0]


def test_numbers_and_folders_belong_to_the_background_name(tmp_path):
    names = ["forest_01.png", "forest_02.JPG", "City/sky.png", "Sea/sky.png", "notes.txt"]
    catalog = SpriteCatalog(tmp_path, names, background_naming(DEFAULT_NAMING))
    keys = {file.key for file in catalog.files()}
    assert keys == {"forest_01", "forest_02", "City/sky", "Sea/sky"}
    assert not catalog.conflicts
    assert catalog.find("sea/SKY", 0) == tmp_path / "Sea/sky.png"
