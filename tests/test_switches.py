"""Перемикачі: які шари охоплює перелік і що з ними стає."""

import pytest

from vivid_animator.core.edits import NodePath
from vivid_animator.core.model import (
    FileNaming,
    Layer,
    LayerSwitch,
    NameMatch,
    NameRule,
    SpriteObject,
)
from vivid_animator.core.switches import (
    flip,
    matches,
    matching_rule,
    suggested_rules,
    switched_layers,
)

START, SUFFIX, CONTAINS, WILDCARD = NameMatch


def switch(*suffixes):
    return LayerSwitch("Перемикач", tuple(NameRule(SUFFIX, text) for text in suffixes))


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
    ("match", "text", "key", "expected"),
    [
        (START, "hero_fx", "hero_fx_spark", True),
        (START, "HERO_FX", "hero_fxSmoke", True),
        (START, "hero_fx", "old_hero_fx_spark", False),
        (START, "fx", "effects/fx_spark", True),  # папка – частина назви
        (SUFFIX, "_J", "hero_J", True),
        (SUFFIX, "J", "hero_J", True),  # розділювач можна не писати
        (SUFFIX, "J", "hero_J2_over", True),
        (SUFFIX, "J", "hero_Jump", False),
        (SUFFIX, "fx", "hero_sfx", False),
        (CONTAINS, "fx", "hero_sfx_1", True),
        (CONTAINS, "*", "hero", False),  # тут зірочка – звичайний символ
        (WILDCARD, "hero*_B?", "hero_run_B2", True),
        (WILDCARD, "*fx", "hero_fx_spark", False),
        (WILDCARD, "*", "anything", True),
    ],
)
def test_kinds_of_rules(match, text, key, expected):
    assert matches(key, NameRule(match, text)) == expected


def test_suffix_follows_naming_rules_of_the_version():
    hyphens = FileNaming(separators="-")
    assert matches("hero-J-over", NameRule(SUFFIX, "J"), hyphens)
    assert not matches("hero_J_over", NameRule(SUFFIX, "J"), hyphens)
    camel = FileNaming(split_camel_case=True)
    assert matches("heroArmLeft", NameRule(SUFFIX, "Arm"), camel)
    assert not matches("charmLeft", NameRule(SUFFIX, "Arm"), camel)


def test_one_matching_rule_is_enough():
    rules = NameRule(START, "mob"), NameRule(SUFFIX, "J")
    both = LayerSwitch("", rules)
    assert matching_rule("hero_J", both) == rules[1]
    assert matching_rule("mob_J", both) == rules[0]
    assert matching_rule("hero_B", both) is None


def test_suggested_rules_match_their_layer():
    rules = suggested_rules("hero_run_J")
    assert rules == [
        NameRule(SUFFIX, "_J"),
        NameRule(START, "hero_run_J"),
        NameRule(START, "hero_run"),
        NameRule(START, "hero"),
    ]
    assert all(matches("hero_run_J", rule) for rule in rules)
    assert suggested_rules("hero") == [NameRule(START, "hero")]
    assert suggested_rules("hero_") == [NameRule(START, "hero_"), NameRule(START, "hero")]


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
