import pytest

from vivid_animator.core import edits
from vivid_animator.core.edits import EditError, NodePath
from vivid_animator.core.model import (
    Animation,
    GameVersion,
    Layer,
    LayerSettings,
    Project,
    SpriteObject,
)


def obj(name, *layers, **settings):
    return SpriteObject(
        name=name,
        pattern=f"{name}*",
        settings=LayerSettings(**settings),
        layers=tuple(Layer(key=key, name=key) for key in layers),
    )


def shape(objects):
    return [(o.name, [layer.key for layer in o.layers]) for o in objects]


OBJECTS = (obj("a", "a1", "a2", "a3"), obj("b", "b1"), obj("c"))


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [(0, 3, "bca"), (0, 2, "bac"), (0, 0, "abc"), (0, 1, "abc"), (2, 0, "cab"), (2, 1, "acb")],
)
def test_move_object(source, target, expected):
    assert "".join(o.name for o in edits.move_object(OBJECTS, source, target)) == expected


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        (0, ["a1", "a2", "a3"]),
        (1, ["a1", "a2", "a3"]),
        (2, ["a2", "a1", "a3"]),
        (3, ["a2", "a3", "a1"]),
    ],
)
def test_move_layer_within_object(position, expected):
    moved = edits.move_layer(OBJECTS, NodePath(0, 0), 0, position)
    assert [layer.key for layer in moved[0].layers] == expected


def test_layer_moved_to_another_object_inherits_its_settings_but_keeps_own():
    objects = (obj("a", "x", opacity=80, offset_x=5), obj("b", opacity=20, offset_x=7))
    own = Layer(key="x", name="x", overrides={"offset_x": 99})
    objects = edits.replace_object(objects, 0, SpriteObject("a", "a*", layers=(own,)))

    moved = edits.move_layer(objects, NodePath(0, 0), 1, 0)

    assert shape(moved) == [("a", []), ("b", ["x"])]
    settings = moved[1].layers[0].effective_settings(moved[1].settings)
    assert (settings.opacity, settings.offset_x) == (20, 99)


def test_detached_layer_keeps_its_look_including_opacity():
    objects = (obj("a", "a1", "a2", opacity=40, mirrored=True),)
    detached = edits.detach_layer(objects, NodePath(0, 1), 1)
    assert shape(detached) == [("a", ["a1"]), ("[Окремий шар] a2", ["a2"])]
    assert detached[1].settings == LayerSettings(opacity=40, mirrored=True)


def test_remove_node():
    assert shape(edits.remove_node(OBJECTS, NodePath(1))) == [
        ("a", ["a1", "a2", "a3"]),
        ("c", []),
    ]
    assert shape(edits.remove_node(OBJECTS, NodePath(0, 1)))[0] == ("a", ["a1", "a3"])


def test_edits_do_not_touch_previous_state():
    before = Project(animations={"x": Animation(objects=OBJECTS)})
    after = edits.update_animation(before, "x", frames_count=9)
    assert before.animations["x"].frames_count == 1
    assert after.animations["x"].objects is OBJECTS


def test_target_frame_stays_within_animation():
    project = Project(animations={"x": Animation(frames_count=10, target_frame=9)})
    assert edits.update_animation(project, "x", frames_count=4).animations["x"].target_frame == 3


@pytest.mark.parametrize("name", ["x", " x ", "", "   "])
def test_animation_name_must_be_new_and_not_empty(name):
    with pytest.raises(EditError):
        edits.add_animation(Project(animations={"x": Animation()}), name, Animation())


def test_deleting_version_moves_only_its_animations():
    versions = tuple(GameVersion(v, v, v) for v in ("v1", "v2", "v3"))
    project = Project(
        versions=versions,
        animations={v.id: Animation(version_id=v.id) for v in versions},
    )
    after = edits.delete_version(project, "v2")
    assert [a.version_id for a in after.animations.values()] == ["v1", "v1", "v3"]


def test_deleting_profile_deletes_its_animations():
    project = Project(
        profiles=("p", "q"),
        animations={"1": Animation(profile="p"), "2": Animation(profile="q")},
    )
    assert list(edits.delete_profile(project, "p").animations) == ["2"]
    with pytest.raises(EditError):
        edits.delete_profile(edits.delete_profile(project, "p"), "q")
