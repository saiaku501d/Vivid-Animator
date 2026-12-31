import itertools
import random
from dataclasses import replace

import pytest

from vivid_animator.core import edits
from vivid_animator.core.edits import EditError, Items, NodePath
from vivid_animator.core.filtering import AnimationFilter, NamePart, possible_tags, tag_usage
from vivid_animator.core.model import (
    Alignment,
    Animation,
    FileNaming,
    GameVersion,
    Layer,
    LayerSettings,
    Location,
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


def test_layer_moved_to_another_object_keeps_its_look():
    """І власні значення, і успадковані від старого об'єкта лишаються з шаром."""
    old = obj("a", "x", opacity=80, offset_x=5, offset_y=3)
    own = replace(old.layers[0], overrides={"offset_x": 99, "mirrored": False})
    objects = (replace(old, layers=(own,)), obj("b", opacity=20, offset_x=7, offset_y=3))

    moved = edits.move_layer(objects, NodePath(0, 0), 1, 0)

    assert shape(moved) == [("a", []), ("b", ["x"])]
    layer = moved[1].layers[0]
    assert layer.effective_settings(moved[1].settings) == own.effective_settings(old.settings)
    # Однакове в обох об'єктах (зсув Y) шар успадковує й далі – тепер від нового.
    assert layer.overrides == {"offset_x": 99, "mirrored": False, "opacity": 80}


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


def animation(name="x", folder="", profile="p", **fields):
    path = tuple(folder.split("/")) if folder else ()
    return Animation(name=name, location=Location(profile, path), **fields)


def project_with(*animations, folders=(), **fields):
    fields.setdefault("profiles", ("p", "q"))
    project = Project(
        animations={str(i): a for i, a in enumerate(animations)},
        folders=frozenset(Location("p", tuple(f.split("/"))) for f in folders),
        **fields,
    )
    return edits.with_all_folders(project)


def places(project):
    """Де що лежить, напр. {"p:А/Б/назва"}; порожні папки – з косою рискою в кінці."""
    used = {f for a in project.animations.values() for f in a.location.with_parents()}
    empty = {f"{f.profile}:{'/'.join(f.path)}/" for f in project.folders - used}
    return empty | {
        f"{a.location.profile}:{'/'.join((*a.location.path, a.name))}"
        for a in project.animations.values()
    }


def test_edits_do_not_touch_previous_state():
    before = project_with(animation(objects=OBJECTS))
    after = edits.update_animation(before, "0", frames_count=9)
    assert before.animations["0"].frames_count == 1
    assert after.animations["0"].objects is OBJECTS


def test_target_frame_stays_within_animation():
    project = project_with(animation(frames_count=10, target_frame=9))
    assert edits.update_animation(project, "0", frames_count=4).animations["0"].target_frame == 3


@pytest.mark.parametrize("name", ["x", " x ", "", "   "])
def test_animation_name_must_be_new_and_not_empty(name):
    with pytest.raises(EditError):
        edits.add_animation(project_with(animation("x")), "new", animation(name))


def test_same_short_name_is_allowed_in_another_folder_only():
    project = project_with(animation("Сон", "Дім"))
    project = edits.add_animation(project, "a", animation("Сон", "Ліс"))
    assert places(project) == {"p:Дім/Сон", "p:Ліс/Сон"}
    # Повні назви – це імена файлів експорту, тому не повторюються навіть між профілями.
    for taken in (animation("Сон", "Дім", profile="q"), animation("Дім.Сон")):
        with pytest.raises(EditError, match="Дім.Сон"):
            edits.add_animation(project, "b", taken)


def test_folder_operations():
    project = project_with(animation("1", "А/Б"), animation("2", "А"), animation("3"))

    renamed = edits.rename_folder(project, Location("p", ("А",)), " Я ")
    assert places(renamed) == {"p:Я/Б/1", "p:Я/2", "p:3"}

    project = edits.add_folder(project, Location("p", ("В",)))
    moved = edits.move_items(
        project, Items(("1",), (Location("p", ("А", "Б")),)), Location("p", ("В",))
    )
    assert places(moved) == {"p:В/Б/1", "p:В/2", "p:3", "p:А/"}

    to_profile = edits.move_items(project, Items(("2",), (Location("p", ("А",)),)), Location("q"))
    assert places(to_profile) == {"q:А/Б/1", "q:А/2", "q:3", "p:В/"}

    deleted = edits.delete_items(project, Items(folders=(Location("p", ("А",)),)))
    assert places(deleted) == {"p:3", "p:В/"}


def test_folder_and_its_content_selected_together_move_as_one():
    project = project_with(animation("1", "А/Б"), folders=["В"])
    a, b = Location("p", ("А",)), Location("p", ("А", "Б"))
    moved = edits.move_items(project, Items(("0",), (b, a)), Location("p", ("В",)))
    assert places(moved) == {"p:В/А/Б/1"}


def test_folders_with_same_name_merge_when_moved():
    project = project_with(animation("1", "А/Б"), animation("2", "Б"))
    moved = edits.move_items(project, Items(folders=(Location("p", ("А", "Б")),)), Location("p"))
    assert places(moved) == {"p:Б/1", "p:Б/2", "p:А/"}


def test_impossible_folder_operations():
    project = project_with(animation("1", "А/Б"), animation("1", "В"), animation("В.1", "Г"))
    a = Location("p", ("А",))
    for action in (
        lambda: edits.move_items(project, Items(folders=(a,)), a),
        lambda: edits.move_items(project, Items(folders=(a,)), a.child("Б")),
        lambda: edits.move_items(project, Items(("2",)), Location("p")),  # стане ще одна "В.1"
        lambda: edits.rename_folder(project, a, "В"),
        lambda: edits.rename_folder(project, a, "  "),
        lambda: edits.add_folder(project, a),
    ):
        with pytest.raises(EditError):
            action()


def test_distribute_by_name_keeps_full_names():
    names = ["Анімація.Сайомі.Відпочинок", "Анімація.Сайомі.Дім.Сон", "Анімація.Сайомі", "Інше"]
    odd = [".початок", "кінець.", "а..б", " . "]
    project = project_with(*(animation(name) for name in names + odd))

    result = edits.distribute_by_name(project, ".")

    assert places(result) == {
        "p:Анімація/Сайомі/Відпочинок",
        "p:Анімація/Сайомі/Дім/Сон",
        "p:Анімація/Сайомі/Сайомі",  # називається як папка, тому лежить у ній
        "p:Інше",
        *(f"p:{name}" for name in odd),
    }
    full_names = [result.full_name(a) for a in result.animations.values()]
    assert full_names == names + odd
    assert edits.distribute_by_name(result, ".") == result


VARIANTS = ("Анім.Перс.Дія", "Анім.Перс.Дія.1", "Анім.Перс.Дія.2", "Анім.Перс.Дім.Сон.Ніч")


@pytest.mark.parametrize(
    ("depth", "expected"),
    [
        (1, {"Анім/Перс.Дія", "Анім/Перс.Дія.1", "Анім/Перс.Дія.2", "Анім/Перс.Дім.Сон.Ніч"}),
        (2, {"Анім/Перс/Дія", "Анім/Перс/Дія.1", "Анім/Перс/Дія.2", "Анім/Перс/Дім.Сон.Ніч"}),
        (
            3,
            {
                "Анім/Перс/Дія/Дія",
                "Анім/Перс/Дія/1",
                "Анім/Перс/Дія/2",
                "Анім/Перс/Дім/Сон.Ніч",
            },
        ),
    ],
)
def test_distribution_depth(depth, expected):
    project = project_with(*(animation(name) for name in VARIANTS))
    result = edits.distribute_by_name(project, ".", max_depth=depth)
    assert places(result) == {f"p:{place}" for place in expected}
    assert [result.full_name(a) for a in result.animations.values()] == list(VARIANTS)
    # Глибину можна змінити й пізніше, вже з розкладеного.
    for earlier in (None, 1, 2, 3):
        other = edits.distribute_by_name(project, ".", max_depth=earlier)
        assert edits.distribute_by_name(other, ".", max_depth=depth) == result


def test_distribution_keeps_every_full_name_at_any_depth():
    """Перебір коротких назв, зокрема з повторами частин на зразок "А.А.Б"."""
    parts = ("А", "Б")
    names = [".".join(n) for size in range(1, 5) for n in itertools.product(parts, repeat=size)]
    rng = random.Random(1)
    for _ in range(300):
        chosen = rng.sample(names, rng.randint(1, 8))
        project = project_with(*(animation(name) for name in chosen))
        for depth in (rng.choice([None, 1, 2, 3]), rng.choice([None, 1, 2, 3])):
            project = edits.distribute_by_name(project, ".", max_depth=depth)
            assert [project.full_name(a) for a in project.animations.values()] == chosen
            assert all(depth is None or len(f.path) <= depth for f in project.folders)
            assert edits.distribute_by_name(project, ".", max_depth=depth) == project
            for a in project.animations.values():  # ніхто не лежить поруч зі своєю папкою
                assert a.is_main or a.location.child(a.name) not in project.folders


def test_distribution_leaves_shallow_and_other_profiles_folders():
    project = project_with(
        animation("1", "А/Б/В"), animation("2", "А/Б/В", profile="q"), folders=["Порожня"]
    )
    result = edits.distribute_by_name(project, ".", "p", max_depth=1)
    assert places(result) == {"p:А/Б.В.1", "p:Порожня/", "q:А/Б/В/2"}


def test_main_animation_is_renamed_with_its_folder():
    project = project_with(
        animation("Дія", "Дія"), animation("1", "Дія"), animation("Дія", "Дія/Б")
    )
    renamed = edits.rename_folder(project, Location("p", ("Дія",)), "Рух")
    assert [renamed.full_name(a) for a in renamed.animations.values()] == [
        "Рух",
        "Рух.1",
        "Рух.Б.Дія",
    ]
    # Поза папкою повна назва була б та сама, тому така анімація може бути лише одна.
    with pytest.raises(EditError, match="«Дія»"):
        edits.add_animation(project, "new", animation("Дія"))


def test_distribute_within_one_profile_and_with_other_separator():
    project = project_with(animation("а_б"), animation("в_г", profile="q"))
    result = edits.distribute_by_name(project, "_", "q")
    assert places(result) == {"p:а_б", "q:в/г"}
    assert result.full_name(result.animations["1"]) == "в_г"
    # Папки вже є, тож новий роздільник не перейменовує те, що розкладено раніше.
    again = edits.distribute_by_name(edits.rename_animation(result, "0", "д-е"), "-")
    assert again.full_name(again.animations["1"]) == "в_г"
    with pytest.raises(EditError):
        edits.distribute_by_name(project, "")


# --- Теґи ---


def tagged(project):
    return {project.full_name(a): sorted(project.tags_of(a)) for a in project.animations.values()}


def test_tag_covers_every_animation_with_it_in_the_name():
    project = project_with(
        animation("Аой.Сайомі.Сон"),
        animation("Танець", "Сайомі", profile="q"),
        animation("Сайомі", "Сайомі"),
        animation("Гурт.сайомі "),
        animation("Сайомісон"),
    )
    project = edits.add_tags(project, ["Сайомі", "Аой"])
    assert tagged(project) == {
        "Аой.Сайомі.Сон": ["Аой", "Сайомі"],
        "Сайомі.Танець": ["Сайомі"],
        "Сайомі": ["Сайомі"],
        "Гурт.сайомі ": ["Сайомі"],
        "Сайомісон": [],
    }
    project = edits.add_animation(project, "new", animation("Аой.Ліс"))
    assert project.tags_of(project.animations["new"]) == ("Аой",)


def test_tags_are_assigned_and_removed_by_hand():
    project = edits.add_tags(project_with(animation("А.Б"), animation("В")), ["А"])
    project = edits.change_tags(project, ["0", "1"], add=["А", "Г"])
    assert tagged(project) == {"А.Б": ["А", "Г"], "В": ["А", "Г"]}
    assert project.tags == ("А", "Г")

    renamed = edits.rename_animation(project, "0", "Д.Б")
    assert tagged(renamed)["Д.Б"] == ["Г"]  # "А" було лише з назви

    project = edits.change_tags(project, ["0", "1"], remove=["А"])
    assert tagged(project) == {"А.Б": ["А", "Г"], "В": ["Г"]}
    assert tagged(edits.delete_tags(project, ["Г"])) == {"А.Б": ["А"], "В": []}


def test_renamed_tag_stays_on_the_same_animations():
    project = edits.add_tags(project_with(animation("А.Б"), animation("В"), animation("Г")), ["А"])
    project = edits.change_tags(project, ["1"], add=["А"])
    renamed = edits.rename_tag(project, "А", "Аой")
    assert tagged(renamed) == {"А.Б": ["Аой"], "В": ["Аой"], "Г": []}
    assert renamed.tags == ("Аой",)
    case_only = edits.rename_tag(project, "А", "а")
    assert tagged(case_only) == {"А.Б": ["а"], "В": ["а"], "Г": []}
    assert not case_only.animations["0"].tags  # і далі береться з назви


@pytest.mark.parametrize("name", ["", "  ", "аой", " Аой "])
def test_tag_name_must_be_new_and_not_empty(name):
    project = edits.add_tags(Project(), ["Аой", "Сайомі"])
    with pytest.raises(EditError):
        edits.add_tags(project, [name])
    with pytest.raises(EditError):
        edits.rename_tag(project, "Сайомі", name)


def test_filter_needs_all_tags_and_all_words():
    project = project_with(animation("Аой.Сайомі.Сон"), animation("Сайомі.Сон"), animation("Ліс"))
    project = edits.add_tags(project, ["Аой", "Сайомі"])
    project = edits.change_tags(project, ["2"], add=["Аой"])

    def found(text="", *tags):
        shown = AnimationFilter(text, frozenset(tags))
        return [id for id, a in project.animations.items() if shown.matches(project, a)]

    assert found() == ["0", "1", "2"]
    assert found("", "Сайомі") == ["0", "1"]
    assert found("", "Сайомі", "Аой") == ["0"]
    assert found("сон", "Аой") == ["0"]
    assert found("аой") == ["0", "2"]  # слово може бути й у теґу

    either = AnimationFilter("", frozenset({"Аой", "Сайомі"}), any_tag=True)
    assert all(either.matches(project, a) for a in project.animations.values())
    assert not either.matches(project, animation("Інше"))


def groups(project):
    return [(g.name, "".join(g.tags)) for g in project.tag_groups]


def test_tag_folders_and_order():
    project = edits.add_tags(Project(), "абвгд")
    project = edits.add_tag_group(project, "П", ["д", "б"])
    project = edits.add_tag_group(project, "Р")
    assert groups(project) == [("П", "бд"), ("Р", ""), ("", "авг")]

    project = edits.move_tags(project, ["г", "б"], "Р")
    assert groups(project) == [("П", "д"), ("Р", "бг"), ("", "ав")]
    project = edits.add_tags(project, ["е"], "Р")
    assert project.tags == tuple("дбгеав")
    assert edits.rename_tag(project, "г", "ж").tags == tuple("дбжеав")  # місце те саме

    project = edits.move_tag_groups(project, ["Р"], 0)
    assert groups(project) == [("Р", "бге"), ("П", "д"), ("", "ав")]
    project = edits.rename_tag_group(project, "Р", "С")
    project = edits.delete_tag_groups(project, ["С"])
    assert groups(project) == [("П", "д"), ("", "авбге")]
    for name in ("п", " "):
        with pytest.raises(EditError):
            edits.add_tag_group(project, name)


@pytest.mark.parametrize(
    ("tags", "index", "expected"),
    [("а", 3, "бваг"), ("г", 0, "габв"), ("ав", 2, "бавг"), ("бг", 4, "авбг"), ("б", 1, "абвг")],
)
def test_tags_are_placed_where_they_were_dropped(tags, index, expected):
    project = edits.move_tags(edits.add_tags(Project(), "абвг"), tags, "", index)
    assert "".join(project.tags) == expected


def test_possible_tags_come_from_repeated_name_parts():
    names = ("Анім.Аой.Сон.1", "Анім.аой.Ліс.1", "Анім.Сайомі.Сон.1")
    project = project_with(*map(animation, names), animation("Аой.Х", profile="q"))
    project = edits.add_tags(project, ["Сон"])
    assert possible_tags(project) == [NamePart("Анім", 3, 1), NamePart("Аой", 3, 2)]
    assert tag_usage(project) == {"Сон": 2}


def test_deleting_version_moves_only_its_animations():
    versions = tuple(GameVersion(v, v, v) for v in ("v1", "v2", "v3"))
    project = project_with(*(animation(v.id, version_id=v.id) for v in versions), versions=versions)
    after = edits.delete_version(project, "v2")
    assert [a.version_id for a in after.animations.values()] == ["v1", "v1", "v3"]


def test_version_rules():
    naming = FileNaming(separators="-")
    project = project_with(versions=tuple(GameVersion(v, v, v) for v in ("v1", "v2", "v3")))
    project = edits.set_version_rules(project, ["v1", "v3"], naming, Alignment.CENTER)
    assert [v.naming == naming for v in project.versions] == [True, False, True]

    project = edits.update_version(project, "v1", name="Нова назва", path="/new")
    first = project.version("v1")
    assert first == GameVersion("v1", "Нова назва", "/new", naming, Alignment.CENTER)
    new = edits.new_version("v4", "/v4", like=first)
    assert (new.path, new.naming, new.alignment) == ("/v4", naming, Alignment.CENTER)


def test_profile_operations_affect_folders():
    project = project_with(animation("1", "А"), animation("2", "А", profile="q"), folders=["Б"])
    assert places(edits.rename_profile(project, "p", "r")) == {"r:А/1", "r:Б/", "q:А/2"}
    left = edits.delete_profile(project, "p")
    assert places(left) == {"q:А/2"}
    with pytest.raises(EditError):
        edits.delete_profile(left, "q")
