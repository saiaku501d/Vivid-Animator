from vivid_animator.core.catalog import SpriteCatalog
from vivid_animator.core.detection import detect_layers, is_visible_by_default
from vivid_animator.core.model import BASE_RULE, Layer, SortingRule, SpriteObject

RULES = (
    SortingRule("_B2", visible=False),
    SortingRule(BASE_RULE),
    SortingRule("_B"),
    SortingRule("_J"),
)


def detect(objects, game, rules=RULES):
    return detect_layers(tuple(objects), SpriteCatalog.scan(game.root), rules)


def keys(obj):
    return [layer.key for layer in obj.layers]


def test_file_names_are_split_into_key_and_frame(game):
    for name in ("hero_B_007.png", "Walk12.PNG", "abc12_3.png", "noframe.png"):
        (game.root / name).touch()
    catalog = SpriteCatalog(game.root, sorted(game.root.iterdir()))
    assert {(f.key, f.frame) for f in catalog.files()} == {
        ("hero_B", 7),
        ("Walk", 12),
        ("abc12", 3),
    }
    assert catalog.total_files == 4
    assert catalog.find("HERO_b", 7).name == "hero_B_007.png"
    assert catalog.frame_count("hero_B") == 8


def test_previous_frame_lookup(game):
    game("x", [1, 4])
    catalog = SpriteCatalog.scan(game.root)
    found = [catalog.find_at_or_before("x", frame) for frame in (0, 1, 3, 4, 99)]
    assert [p and p.name for p in found] == [None, "x_01.png", "x_01.png", "x_04.png", "x_04.png"]


def test_same_names_in_different_folders_are_reported(game):
    game("hero", 2, folder="a")
    game("hero", 1, folder="b")
    (conflict,) = SpriteCatalog.scan(game.root).conflicts
    assert (conflict.key, conflict.frame) == ("hero", 0)
    assert {conflict.used.parent.name, *(p.parent.name for p in conflict.ignored)} == {"a", "b"}


def test_missing_folder(tmp_path):
    catalog = SpriteCatalog.scan(tmp_path / "nope")
    assert not catalog.exists and catalog.files() == []


def test_layers_are_found_sorted_and_hidden_by_rules(game):
    for key in ("hero_J", "hero_B", "hero_B2", "hero", "hero_Body"):
        game(key, 3)
    result = detect([SpriteObject("hero", "hero*")], game)
    assert keys(result.objects[0]) == ["hero_B2", "hero", "hero_Body", "hero_B", "hero_J"]
    assert [layer.key for layer in result.objects[0].layers if not layer.enabled] == ["hero_B2"]
    assert (result.changed, result.frames_count) == (True, 3)


def test_rule_applies_to_suffix_only():
    rules = (SortingRule("_B", visible=False),)
    hidden = [
        k for k in ("x_B", "x_B2", "x_B_over", "x_Body") if not is_visible_by_default(k, rules)
    ]
    assert hidden == ["x_B", "x_B2", "x_B_over"]


def test_exclusions_and_duplicates(game):
    game("hero_B", 1)
    game("hero_fx", 1)
    objects = [
        SpriteObject("a", "hero*", exclusions="FX, other"),
        SpriteObject("b", "hero*"),
        SpriteObject("c", "hero*", allow_duplicates=True),
    ]
    result = detect(objects, game)
    assert [keys(o) for o in result.objects] == [["hero_B"], ["hero_fx"], ["hero_fx", "hero_B"]]


def test_known_layers_keep_user_changes_and_second_run_changes_nothing(game):
    game("hero_B", 2)
    custom = Layer(key="hero_B", name="Тіло", enabled=False, overrides={"opacity": 5})
    result = detect([SpriteObject("hero", "hero*", layers=(custom,))], game)
    assert result.objects[0].layers == (custom,)
    assert not result.changed
