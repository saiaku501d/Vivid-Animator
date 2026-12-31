"""Стилі об'єктів і шарів: порівняння, пошук за суфіксом і правки."""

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
from vivid_animator.core.styles import NodeRef

SHADOW = Style("s", "Тіні", {"opacity": 60, "mirrored": False}, ("_S",))


def obj(*layers, **settings):
    return SpriteObject("o", "o*", settings=LayerSettings(**settings), layers=layers)


def layer(key="x", style_id="s", **overrides):
    return Layer(key, key, overrides=overrides, style_id=style_id)


def project_with(*objects, background=(), **changes):
    animation = Animation("a", objects=objects, background=Background(objects=background))
    return Project(animations={"a": animation}, styles=(SHADOW,), **changes)


def deviations(node, owner, style=SHADOW):
    return styles.deviations(node.effective_settings(owner.settings), style)


def test_deviation_compares_what_is_drawn_not_only_own_values():
    assert deviations(layer(), obj(opacity=60)) == {}
    assert deviations(layer(opacity=60), obj(opacity=5)) == {}
    assert deviations(layer(offset_x=9), obj(opacity=60)) == {}  # стиль про це мовчить
    assert deviations(layer(), obj(opacity=60, mirrored=True)) == {"mirrored": (True, False)}
    assert deviations(layer(opacity=1), obj(), None) == {}


def test_restoring_changes_only_given_layers_and_only_style_values():
    project = project_with(
        obj(layer("a", opacity=1, offset_x=9), layer("b", opacity=2)),
        background=(obj(layer("c", opacity=3)),),
    )
    refs = [NodeRef("a", NodePath(0, 0)), NodeRef("a", NodePath(0, 0), background=True)]
    assert [s.ref in refs for s in styles.styled_nodes(project)] == [True, False, True]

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
    (deviation,) = deviations(objects[0].layers[0], objects[0])
    assert deviation == "opacity"
    objects = styles.apply_style(objects, [NodePath(0, 0)], "s", (SHADOW,))
    for after in (
        edits.move_layer(objects, NodePath(0, 0), 1, 0),
        edits.detach_layer(objects, NodePath(0, 0), 1),
    ):
        owner = after[1]
        assert owner.layers[0].style_id == "s"
        assert deviations(owner.layers[0], owner) == {}


def test_removed_style_takes_its_values_away_but_not_manual_ones():
    moved = Style("m", "Зсунуті", {"offset_x": 5})
    known = (SHADOW, moved)
    styled = layer("a", style_id=None, opacity=80, offset_y=7)
    objects = styles.apply_style((obj(styled, opacity=30),), [NodePath(0, 0)], "s", known)
    assert objects[0].layers[0].overrides == {"opacity": 60, "mirrored": False, "offset_y": 7}

    def after(objects, style_id):
        changed = styles.apply_style(objects, [NodePath(0, 0)], style_id, known)[0].layers[0]
        assert changed.style_id == style_id
        return changed.overrides

    # Прозорість знову від об'єкта (30), а не та, що була власною до стилю (80).
    assert after(objects, None) == {"offset_y": 7}
    assert after(objects, "m") == {"offset_x": 5, "offset_y": 7}
    assert after(objects, "s") == objects[0].layers[0].overrides

    manual = edits.update_node(
        objects, NodePath(0, 0), lambda la: replace(la, overrides={**la.overrides, "opacity": 45})
    )
    assert after(manual, None) == {"opacity": 45, "offset_y": 7}
    assert after(manual, "m") == {"opacity": 45, "offset_x": 5, "offset_y": 7}


def test_object_style_reaches_layers_without_own_values():
    ghost = Style("g", "Привид", {"opacity": 50, "offset_x": 3})
    known = (SHADOW, ghost)
    before = (obj(layer("a", None), layer("b", "s", opacity=60), offset_y=7),)

    (styled,) = styles.apply_style(before, [NodePath(0)], "g", known)
    assert (styled.style_id, styled.settings) == (
        "g", LayerSettings(opacity=50, offset_x=3, offset_y=7),
    )  # fmt: skip
    assert styled.layers == before[0].layers  # власне значення шару важливіше
    assert [la.effective_settings(styled.settings).opacity for la in styled.layers] == [50, 60]

    # Успадковувати об'єкту нема від кого, тож без стилю значення типові; змінене – лишається.
    assert styles.apply_style((styled,), [NodePath(0)], None, known) == before
    manual = replace(styled, settings=replace(styled.settings, opacity=45))
    assert styles.deviations(manual.settings, ghost) == {"opacity": (45, 50)}
    (after,) = styles.apply_style((manual,), [NodePath(0)], "s", known)
    assert after.settings == LayerSettings(opacity=60, offset_y=7)
    (after,) = styles.apply_style((manual,), [NodePath(0)], None, known)
    assert after.settings == LayerSettings(opacity=45, offset_y=7)


def test_objects_are_found_fixed_and_unlinked_together_with_layers():
    styled = replace(obj(layer("a_S", None), layer("b"), opacity=10), style_id="s")
    project = project_with(styled, background=(styled,))
    refs = [
        NodeRef("a", path, back) for back in (False, True) for path in (NodePath(0), NodePath(0, 1))
    ]
    found = list(styles.styled_nodes(project))
    assert [s.ref for s in found] == refs
    assert all(s.deviations == {"opacity": (10, 60)} for s in found)
    # Суфікс – це частина назви файлу, тому об'єктів він не стосується.
    assert [ref.path for ref in styles.layers_to_link(project, "s")] == [NodePath(0, 0)] * 2

    fixed = styles.restore_styles(project, refs[:1])
    assert fixed.animations["a"].objects[0].settings.opacity == 60
    assert not any(s.deviations for s in styles.styled_nodes(fixed) if not s.ref.background)
    assert fixed.animations["a"].background == project.animations["a"].background

    deleted = styles.delete_style(project, "s")
    assert list(styles.styled_nodes(deleted)) == []
    assert deleted.animations["a"].objects[0].settings == styled.settings


def test_detached_layer_keeps_object_style_while_it_matches():
    styled = replace(obj(layer("a", None), layer("b", None, opacity=5), opacity=60), style_id="s")
    same, other = (edits.detach_layer((styled,), NodePath(0, i), 1)[1] for i in (0, 1))
    assert (same.style_id, same.settings.opacity) == ("s", 60)
    assert (other.style_id, other.settings.opacity) == (None, 5)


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
    linked = styles.link_nodes(project, refs, "s")
    assert linked.animations["a"].objects[0].layers[0] == layer("x_S", "s")
