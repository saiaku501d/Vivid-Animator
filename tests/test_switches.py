"""Перемикачі: які шари охоплює перелік і що з ними стає."""

import pytest

from vivid_animator.core.edits import NodePath
from vivid_animator.core.model import FileNaming, Layer, LayerSwitch, SpriteObject
from vivid_animator.core.switches import flip, matches, switched_layers


def switch(*patterns):
    return LayerSwitch("Перемикач", patterns)


def objects(*groups):
    """Групи шарів; назва з «-» спереду – прихований шар."""
    return tuple(
        SpriteObject(
            f"o{i}",
            "*",
            layers=tuple(
                Layer(key.lstrip("-"), key.lstrip("-"), enabled=not key.startswith("-"))
                for key in group
            ),
        )
        for i, group in enumerate(groups)
    )


@pytest.mark.parametrize(
    ("pattern", "key", "expected"),
    [
        ("hero_fx", "hero_fx_spark", True),  # початок назви
        ("HERO_FX", "hero_fxSmoke", True),
        ("hero_fx", "old_hero_fx_spark", False),
        ("_J", "hero_J", True),  # суфікс
        ("_J", "hero_J2_over", True),
        ("_J", "hero_Jump", False),
        ("fx", "hero_sfx", False),  # без розділювача – лише початок
        ("*fx*", "hero_fx_spark", True),
        ("*fx", "hero_fx_spark", False),
        ("fx", "effects/fx_spark", True),  # папка – частина назви
        ("*", "anything", True),
    ],
)
def test_pattern_is_a_beginning_a_suffix_or_a_wildcard(pattern, key, expected):
    assert matches(key, switch(pattern)) == expected
    assert matches(key, switch("nothing", pattern)) == expected


def test_suffix_starts_with_a_separator_of_the_version():
    hyphens = FileNaming(separators="-")
    assert matches("hero-J-over", switch("-J"), hyphens)
    assert not matches("hero_J_over", switch("_J"), hyphens)


def test_flip_hides_all_then_shows_all():
    before = objects(("a_B", "a_J"), ("b_J2", "b_K"))
    hidden = flip(before, switch("_J"))
    assert hidden == objects(("a_B", "-a_J"), ("-b_J2", "b_K"))
    assert flip(hidden, switch("_J")) == before
    assert switched_layers(before, switch("_J")) == [NodePath(0, 1), NodePath(1, 0)]


def test_flip_hides_the_rest_when_some_are_already_hidden():
    assert flip(objects(("-a_J", "b_J", "c")), switch("_J")) == objects(("-a_J", "-b_J", "c"))


def test_flip_without_matches_changes_nothing():
    before = objects(("a", "-b"))
    assert flip(before, switch("_J")) == before
