"""Стилі шарів: порівняння, пошук за суфіксом і правки."""

from dataclasses import replace

import pytest

from vivid_animator.core import edits, styles
from vivid_animator.core.edits import EditError, NodePath
from vivid_animator.core.model import (
    Animation,
    Background,
    FileNaming,
    GameVersion,
    Layer,
    LayerSettings,
    Project,
    SpriteObject,
    Style,
)
from vivid_animator.core.styles import LayerRef

SHADOW = Style("s", "Тіні", {"opacity": 60, "mirrored": False}, ("_S",))


def obj(*layers, **settings):
    return SpriteObject("o", "o*", settings=LayerSettings(**settings), layers=layers)


def layer(key="x", style_id="s", **overrides):
    return Layer(key, key, overrides=overrides, style_id=style_id)


def project_with(*objects, background=(), **changes):
    animation = Animation("a", objects=objects, background=Background(objects=background))
    return Project(animations={"a": animation}, styles=(SHADOW,), **changes)


def test_deviation_compares_what_is_drawn_not_only_own_values():
    assert styles.deviations(layer(), obj(opacity=60), SHADOW) == {}
    assert styles.deviations(layer(opacity=60), obj(opacity=5), SHADOW) == {}
    assert (
        styles.deviations(layer(offset_x=9), obj(opacity=60), SHADOW) == {}
    )  # стиль про це мовчить
    assert styles.deviations(layer(), obj(opacity=60, mirrored=True), SHADOW) == {
        "mirrored": (True, False)
    }
    assert styles.deviations(layer(opacity=1), obj(), None) == {}


def test_restoring_changes_only_given_layers_and_only_style_values():
    project = project_with(
        obj(layer("a", opacity=1, offset_x=9), layer("b", opacity=2)),
        background=(obj(layer("c", opacity=3)),),
    )
    refs = [LayerRef("a", NodePath(0, 0)), LayerRef("a", NodePath(0, 0), background=True)]
    assert [s.ref in refs for s in styles.styled_layers(project)] == [True, False, True]

    animation = styles.restore_styles(project, refs).animations["a"]
    first, second = animation.objects[0].layers
    assert first.overrides == {"opacity": 60, "offset_x": 9, "mirrored": False}
    assert second.overrides == {"opacity": 2}
    assert animation.background.objects[0].layers[0].overrides["opacity"] == 60


def test_changing_and_deleting_style_never_changes_layers():
    project = project_with(obj(layer(opacity=60)))
    before = project.animations["a"].objects[0].layers[0]
    changed = styles.set_style(project, Style("s", " Світло ", {"opacity": 1}))
    assert changed.animations == project.animations
    assert [style.name for style in changed.styles] == ["Світло"]

    deleted = styles.delete_style(project, "s")
    after = deleted.animations["a"].objects[0].layers[0]
    assert (deleted.styles, after.style_id, after.overrides) == ((), None, before.overrides)


@pytest.mark.parametrize(
    "style",
    [Style("n", "тіні", {"opacity": 1}), Style("n", " ", {"opacity": 1}), Style("n", "Нова", {})],
)
def test_wrong_style_is_refused(style):
    with pytest.raises(EditError):
        styles.set_style(project_with(), style)


def test_style_survives_moving_and_detaching():
    objects = (obj(layer("a")), obj(opacity=5))
    (deviation,) = styles.deviations(objects[0].layers[0], objects[0], SHADOW)
    assert deviation == "opacity"
    objects = styles.apply_style(objects, NodePath(0), "s", (SHADOW,))
    for after in (
        edits.move_layer(objects, NodePath(0, 0), 1, 0),
        edits.detach_layer(objects, NodePath(0, 0), 1),
    ):
        owner = after[1]
        assert owner.layers[0].style_id == "s"
        assert styles.deviations(owner.layers[0], owner, SHADOW) == {}


def test_removed_style_takes_its_values_away_but_not_manual_ones():
    moved = Style("m", "Зсунуті", {"offset_x": 5})
    known = (SHADOW, moved)
    styled = layer("a", style_id=None, opacity=80, offset_y=7)
    objects = styles.apply_style((obj(styled, opacity=30),), NodePath(0, 0), "s", known)
    assert objects[0].layers[0].overrides == {"opacity": 60, "mirrored": False, "offset_y": 7}

    def after(objects, style_id):
        changed = styles.apply_style(objects, NodePath(0), style_id, known)[0].layers[0]
        assert changed.style_id == style_id
        return changed.overrides

    # Прозорість знову від об'єкта (30), а не та, що була власною до стилю (80).
    assert after(objects, None) == {"offset_y": 7}
    assert after(objects, "m") == {"offset_x": 5, "offset_y": 7}
    assert after(objects, "s") == objects[0].layers[0].overrides

    manual = edits.update_layer(
        objects, NodePath(0, 0), lambda la: replace(la, overrides={**la.overrides, "opacity": 45})
    )
    assert after(manual, None) == {"opacity": 45, "offset_y": 7}
    assert after(manual, "m") == {"opacity": 45, "offset_x": 5, "offset_y": 7}


def test_most_exact_suffix_wins():
    over = Style("o", "Тінь зверху", {"opacity": 1}, ("_S_over", "_glow"))
    found = {
        key: getattr(styles.matching_style(key, (SHADOW, over)), "id", None)
        for key in ("x_S", "x_s2", "x_S_over", "x_glow", "x_Sun", "S")
    }
    assert found == {
        "x_S": "s", "x_s2": "s", "x_S_over": "o", "x_glow": "o", "x_Sun": None, "S": None,
    }  # fmt: skip


def test_layers_to_link_have_suffix_and_no_style():
    version = GameVersion("v", "v", "/", FileNaming(separators="-"))
    other = Style("o", "Інший", {"opacity": 1})
    animation = Animation(
        "a",
        version_id="v",
        objects=(
            obj(
                layer("x_S", None),
                layer("x_S-1", None),
                layer("x_S_1", None),  # за правилами цієї гри "_" – не розділювач
                layer("y_S", "o"),
                layer("z_S", "видалений"),
            ),
        ),
    )
    project = Project(versions=(version,), animations={"a": animation}, styles=(SHADOW, other))
    refs = styles.layers_to_link(project, "s")
    assert [ref.path.layer for ref in refs] == [0, 1, 4]
    assert styles.layers_to_link(project, "o") == []  # без суфіксів шукати нема чого
    linked = styles.link_layers(project, refs, "s")
    assert linked.animations["a"].objects[0].layers[0] == layer("x_S", "s")
