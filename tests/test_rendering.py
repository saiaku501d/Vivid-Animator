import pytest
from PIL import Image

from vivid_animator.core import timeline
from vivid_animator.core.catalog import SpriteCatalog
from vivid_animator.core.model import Alignment, Animation, Layer, LayerSettings, SpriteObject
from vivid_animator.core.rendering import Cancelled, Highlight, ImageCache, render_frames
from vivid_animator.core.timeline import RenderLayer, coverage, parse_frame_range, source_file

RED, BLUE, EMPTY = (255, 0, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)
X = Highlight(frozenset({"x"}), "x")


def render(game, layers, frames=(0,), **options):
    catalog = SpriteCatalog.scan(game.root)
    return render_frames(layers, frames, catalog, ImageCache(), **options)


def layer(key, **settings):
    return RenderLayer(key, LayerSettings(**settings))


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3-5", (3, 5)), (" 3 - 5 ", (3, 5)), ("3", (3, 3)), ("3-", (3, 3)), ("", None), ("a", None)],
)
def test_parse_frame_range(text, expected):
    assert parse_frame_range(text) == expected


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, [0, 1, 2, None, None, None]),
        ({"freeze_last": True}, [0, 1, 2, 2, 2, 2]),
        ({"start_frame": 2}, [None, None, 0, 1, 2, None]),
        ({"end_frame": 2}, [0, 1, None, None, None, None]),
        ({"frame_range": "1-2"}, [1, 2, None, None, None, None]),
        ({"frame_range": "0-1", "freeze_last": True}, [0, 1, 1, 1, 1, 1]),
        ({"frame_range": "1", "start_frame": 3}, [None, None, None, 1, None, None]),
        ({"freeze_last": True, "start_frame": 1, "end_frame": 5}, [None, 0, 1, 2, 2, None]),
    ],
)
def test_source_frames(game, settings, expected):
    game("x", 3)
    catalog = SpriteCatalog.scan(game.root)
    files = [source_file(layer("x", **settings), frame, catalog) for frame in range(6)]
    assert [f and int(f.stem[-2:]) for f in files] == expected


@pytest.mark.parametrize(
    ("settings", "expected", "missing", "ends_early"),
    [
        ({}, range(6), (3, 4, 5), True),
        # Сховане чи продовжене налаштуваннями – не нестача.
        ({"freeze_last": True}, range(6), (), False),
        ({"end_frame": 3}, range(3), (), False),
        ({"frame_range": "1-2"}, range(2), (), False),
        ({"start_frame": 3}, range(3, 6), (), False),
        ({"start_frame": 2}, range(2, 6), (5,), True),
        ({"frame_range": "2-9"}, range(6), (1, 2, 3, 4, 5), True),
        ({"frame_range": "7-9"}, range(3), (0, 1, 2), False),  # шару не видно зовсім
    ],
)
def test_coverage_counts_only_unintended_gaps(game, settings, expected, missing, ends_early):
    game("x", 3)
    found = coverage(layer("x", **settings), 6, SpriteCatalog.scan(game.root))
    assert (found.expected, found.missing) == (tuple(expected), missing)
    assert found.ends_early == ends_early


def test_coverage_finds_gaps_inside_and_at_the_beginning(game):
    game("x", [1, 3])
    catalog = SpriteCatalog.scan(game.root)
    found = coverage(layer("x"), 4, catalog)
    assert found.missing == (0, 2) and not found.ends_early
    assert coverage(layer("x", freeze_last=True), 4, catalog).missing == (0,)
    assert coverage(layer("lost"), 2, catalog).missing == (0, 1)


def test_only_enabled_layers_of_enabled_objects_are_drawn():
    layers = (
        Layer("A", "A"),
        Layer("b", "b", enabled=False),
        Layer("c", "c", overrides={"opacity": 9}),
    )
    animation = Animation(
        name="a",
        objects=(
            SpriteObject("on", "*", layers=layers, settings=LayerSettings(offset_x=3)),
            SpriteObject("off", "*", layers=layers, enabled=False),
        ),
    )
    assert timeline.visible_layers(animation) == (
        layer("a", offset_x=3),
        layer("c", offset_x=3, opacity=9),
    )


def test_layers_are_stacked_and_aligned_to_bottom_center(game):
    game("big", 1, size=(8, 8), color=RED)
    game("small", 1, size=(2, 2), color=BLUE)
    (image,) = render(game, [layer("big"), layer("small", offset_x=1, offset_y=-1)])
    assert image.size == (8, 8)
    blue = [(x, y) for x in range(8) for y in range(8) if image.getpixel((x, y)) == BLUE]
    assert blue == [(4, 5), (4, 6), (5, 5), (5, 6)]


@pytest.mark.parametrize(
    ("alignment", "corner"),
    [
        (Alignment.TOP_LEFT, (0, 0)), (Alignment.TOP, (3, 0)), (Alignment.TOP_RIGHT, (6, 0)),
        (Alignment.LEFT, (0, 2)), (Alignment.CENTER, (3, 2)), (Alignment.RIGHT, (6, 2)),
        (Alignment.BOTTOM_LEFT, (0, 4)), (Alignment.BOTTOM, (3, 4)),
        (Alignment.BOTTOM_RIGHT, (6, 4)),
    ],
)  # fmt: skip
def test_alignment(game, alignment, corner):
    game("big", 1, size=(8, 6), color=RED)
    game("small", 1, size=(2, 2), color=BLUE)
    (image,) = render(game, [layer("big"), layer("small")], alignment=alignment)
    blue = [(x, y) for x in range(8) for y in range(6) if image.getpixel((x, y)) == BLUE]
    assert (blue[0], len(blue)) == (corner, 4)


def test_offset_outside_canvas_is_clipped(game):
    game("x", 1, size=(4, 4), color=RED)
    for offset, visible in ((3, 1), (-3, 1), (50, 0), (-50, 0)):
        (image,) = render(game, [layer("x", offset_x=offset)])
        assert sum(image.getpixel((x, 0)) == RED for x in range(4)) == visible


def test_all_frames_share_one_canvas_size(game):
    game("x", 2, size=(4, 4))
    game("late", [1], size=(10, 6))
    images = render(game, [layer("x"), layer("late")], frames=range(2))
    assert [image.size for image in images] == [(10, 6), (10, 6)]


def test_opacity_mirror_and_highlight(game):
    game("x", 1, size=(2, 1))
    path = next(game.root.iterdir())
    source = Image.new("RGBA", (2, 1), EMPTY)
    source.putpixel((0, 0), BLUE)
    source.save(path)

    (image,) = render(game, [layer("x", opacity=50, mirrored=True)])
    assert [image.getpixel((x, 0)) for x in (0, 1)] == [EMPTY, (0, 0, 255, 127)]
    (image,) = render(game, [layer("x")], highlight=X)
    assert image.getpixel((0, 0))[0] > 100


def test_outlined_area_ignores_empty_edges_and_opacity(game):
    game("x", 1, size=(10, 10), color=EMPTY)
    path = next(game.root.iterdir())
    source = Image.new("RGBA", (10, 10), EMPTY)
    source.putpixel((2, 7), BLUE)
    source.save(path)

    def areas(**settings):
        found = []
        render(
            game,
            [layer("x", **settings)],
            highlight=X,
            on_outlined=lambda index, area: found.append((index, area)),
        )
        return found

    assert areas() == [(0, (2, 7, 3, 8))]
    assert areas(opacity=0) == [(0, (2, 7, 3, 8))]
    # Межі можуть виходити за полотно.
    assert areas(mirrored=True, offset_x=5) == [(0, (12, 7, 13, 8))]


def test_empty_frame_is_none(game):
    game("x", [0, 2])
    assert [image is None for image in render(game, [layer("x")], range(3))] == [False, True, False]


def test_broken_file_is_reported_once_and_skipped(game):
    game("x", 2)
    game("bad", 1)
    (game.root / "bad_00.png").write_bytes((game.root / "bad_00.png").read_bytes()[:45])
    warnings = []
    frozen = layer("bad", freeze_last=True)
    images = render(game, [layer("x"), frozen], range(2), on_warning=warnings.append)
    assert all(images)
    assert len(warnings) == 1 and "bad_00.png" in warnings[0]


def test_cancellation(game):
    game("x", 1)
    with pytest.raises(Cancelled):
        render(game, [layer("x")], is_cancelled=lambda: True)


def test_cache_rereads_changed_file_and_respects_limit(game):
    game("x", 5, size=(10, 10))
    cache = ImageCache(max_bytes=2 * 10 * 10 * 4)
    paths = sorted(game.root.iterdir())
    for path in paths:
        cache.load(path)
    assert len(cache._images) == 2
    assert cache.load(paths[-1]) is cache.load(paths[-1])

    Image.new("RGBA", (3, 3), BLUE).save(paths[-1])
    assert cache.load(paths[-1]).size == cache.size(paths[-1]) == (3, 3)
