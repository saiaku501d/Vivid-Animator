import json
from datetime import timedelta

import pytest

from vivid_animator.core.edits import with_all_folders
from vivid_animator.core.model import (
    Alignment,
    Animation,
    Background,
    Document,
    FileNaming,
    FramePosition,
    GameVersion,
    Layer,
    LayerSettings,
    LayerSwitch,
    Location,
    NameMatch,
    NameRule,
    Project,
    Session,
    SpriteObject,
    Style,
    TagGroup,
    Trimming,
)
from vivid_animator.storage.migrations import SCHEMA_VERSION
from vivid_animator.storage.repository import LoadError, ProjectRepository
from vivid_animator.storage.schema import encode

DOCUMENT = Document(
    Project(
        versions=(
            GameVersion("v1", "Гра", "C:/гра"),
            GameVersion(
                "v2",
                "Інша гра",
                "D:/гра",
                backgrounds_path="D:/фони",
                naming=FileNaming(
                    "- ", True, FramePosition.ANYWHERE, 1, True, True, ("webp", "tga")
                ),
                alignment=Alignment.CENTER,
            ),
        ),
        profiles=("Дефолтний", "Інший"),
        folders=frozenset(
            {
                Location("Інший", ("А",)),
                Location("Інший", ("А", "Б")),
                Location("Дефолтний", ("В",)),
            }
        ),
        animations={
            "id1": Animation(
                name="Ходьба",
                tags=frozenset({"Герой"}),
                location=Location("Інший", ("А", "Б")),
                version_id="v1",
                export_format="gif",
                objects=(
                    SpriteObject(
                        "o",
                        "o*",
                        settings=LayerSettings(opacity=50),
                        layers=(Layer("o_B", "o_B", overrides={"offset_x": 3}, style_id="s1"),),
                        style_id="s1",
                    ),
                ),
                background=Background(
                    False,
                    "#112233",
                    80,
                    5,
                    -5,
                    (SpriteObject("f", "f", layers=(Layer("f", "f"),)),),
                ),
            )
        },
        name_separator="_",
        tag_groups=(TagGroup("Люди", ("Герой", "Аой")), TagGroup("", ("Ніде не вжитий",))),
        naming_rules={"_J": "куртка"},
        styles=(Style("s1", "Тіні", {"opacity": 60, "mirrored": False}, ("_S", "_shadow")),),
        switches=(
            LayerSwitch("Одяг", (NameRule(NameMatch.SUFFIX, "J"), NameRule(NameMatch.START, "a"))),
        ),
    ),
    Session("Інший", "v1", frozenset({Location("Інший", ("А",))}), Trimming(True, 2.0), 4),
)

OLD_SETTINGS = {
    "mirrored": False, "freeze_last": True, "start_frame": 1, "end_frame": 0,
    "frame_range": "", "offset_x": 5, "offset_y": 0, "opacity": 80,
}  # fmt: skip


def old_database(**changes):
    layer = {"name": "x_B", "key": "x_B", "color": "#111111", "enabled": False}
    return {
        "folders": [{"name": "A", "path": "/a"}, {"name": "B", "path": "/b"}],
        "current_folder_idx": 1,
        "animations": {
            "one": {
                "duration_ms": 70,
                "frames_count": 4,
                "export_gif": True,
                "folder_idx": 1,
                "profile": "Дефолтний",
                "objects": [
                    {
                        "name": "x",
                        "pattern": "x*",
                        "color": "#222222",
                        **OLD_SETTINGS,
                        "layers": [
                            {**layer, **OLD_SETTINGS},
                            {**layer, **OLD_SETTINGS, "opacity": 10},
                        ],
                    }
                ],
            }
        },
        "naming_rules": {"_J": "куртка"},
        "sorting_rules": [{"text": "[БАЗА]", "visible": True}],
        "profiles": ["Дефолтний"],
        "current_profile": "Дефолтний",
        **changes,
    }


def write(repository, content):
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    repository.path.write_text(text, encoding="utf-8")


@pytest.fixture
def repository(tmp_path):
    return ProjectRepository(tmp_path)


def test_round_trip(repository):
    repository.save(DOCUMENT)
    assert repository.load() == DOCUMENT


def test_no_file_means_empty_document(repository):
    assert repository.load() == Document()


def test_old_database_is_upgraded_and_original_kept(repository):
    write(repository, old_database())
    original = repository.path.read_bytes()

    document = repository.load()

    (animation,) = document.project.animations.values()
    assert (animation.name, animation.location) == ("one", Location("Дефолтний"))
    assert document.project.version(animation.version_id).path == "/b"
    assert (animation.duration_ms, animation.export_format) == (70, "gif")
    (obj,) = animation.objects
    assert obj.settings == LayerSettings(**OLD_SETTINGS)
    assert [layer.overrides for layer in obj.layers] == [{}, {"opacity": 10}]
    assert document.session.version_id == animation.version_id

    assert json.loads(repository.path.read_text("utf-8"))["schema_version"] == SCHEMA_VERSION
    (kept,) = repository.backup_dir.glob("before_format_*.json")
    assert kept.read_bytes() == original
    assert repository.load() == document


def test_earliest_database_variants(repository):
    write(
        repository,
        {
            "game_folder": "/g",
            "sorting_rules": ["_B"],
            "animations": {"a": {"objects": [{"name": "o", "pattern": "o*"}]}},
        },
    )
    project = repository.load().project
    assert [v.path for v in project.versions] == ["/g"]
    assert [rule.text for rule in project.sorting_rules] == ["_B", "[БАЗА]"]
    (animation,) = project.animations.values()
    assert animation.version_id == project.versions[0].id


def test_animation_of_missing_profile_becomes_visible(repository):
    old = old_database(profiles=["", "Головний"], current_profile="")
    write(repository, old)
    document = repository.load()
    assert document.project.profiles == ("Головний",)
    (animation,) = document.project.animations.values()
    assert animation.location.profile == document.session.profile == "Головний"


def test_second_format_is_upgraded(repository):
    """Формат, що був у програмі до появи папок."""
    settings = {**OLD_SETTINGS}
    layer = {"key": "x", "name": "x", "color": "#1", "enabled": True, "overrides": {"opacity": 5}}
    obj = {
        "name": "o", "pattern": "o*", "exclusions": "", "color": "#2", "enabled": True,
        "allow_duplicates": False, "settings": settings, "layers": [layer],
    }  # fmt: skip
    animation = {
        "profile": "Інший", "version_id": "v1", "duration_ms": 70, "frames_count": 4,
        "single_frame": False, "target_frame": 0, "export_format": "gif", "objects": [obj],
    }  # fmt: skip
    write(
        repository,
        {
            "schema_version": 2,
            "versions": [{"id": "v1", "name": "Гра", "path": "/g"}],
            "profiles": ["Дефолтний", "Інший"],
            "naming_rules": {},
            "sorting_rules": [{"text": "[БАЗА]", "visible": True}],
            "animations": {"А.Б": animation, "В": {**animation, "profile": "Дефолтний"}},
            "session": {"profile": "Інший", "version_id": "v1"},
        },
    )
    original = repository.path.read_bytes()

    document = repository.load()

    first, second = document.project.animations.values()
    assert (first.name, first.location) == ("А.Б", Location("Інший"))
    assert (second.name, second.location) == ("В", Location("Дефолтний"))
    assert first.objects[0].layers[0].overrides == {"opacity": 5}
    assert document.project.folders == frozenset()
    (kept,) = repository.backup_dir.glob(f"before_format_{SCHEMA_VERSION}_*.json")
    assert kept.read_bytes() == original
    assert repository.load() == document


def test_third_format_is_upgraded(repository):
    """Формат, що був у програмі до появи теґів."""
    project = Project(animations={"a": Animation("Б", Location("Дефолтний", ("А",)))})
    raw = encode(Document(project))
    del raw["tag_groups"], raw["animations"]["a"]["tags"]
    write(repository, {**raw, "schema_version": 3})
    assert repository.load().project == with_all_folders(project)


def test_fourth_format_is_upgraded(repository):
    """Формат, у якому теґи не мали порядку."""
    raw = encode(Document(Project(animations={"a": Animation("Б", tags=frozenset({"Ім'я"}))})))
    del raw["tag_groups"]
    tags = ["Аой", "Докі", "Дім", "Ім'я", "Ґава", "Гора", "Яма"]
    write(repository, {**raw, "schema_version": 4, "tags": sorted(tags)})
    project = repository.load().project
    assert project.tags == ("Аой", "Гора", "Ґава", "Дім", "Докі", "Ім'я", "Яма")
    assert project.tags_of(project.animations["a"]) == ("Ім'я",)


def test_tag_groups_are_repaired_when_loaded(repository):
    raw = encode(Document(Project(animations={"a": Animation("Б", tags=frozenset({"т"}))})))
    raw["tag_groups"] = [{"name": "", "tags": ["у"]}, {"name": "П", "tags": ["ф"]}]
    write(repository, raw)
    groups = (TagGroup("П", ("ф",)), TagGroup("", ("у", "т")))
    assert repository.load().project.tag_groups == groups


@pytest.mark.parametrize(
    "content",
    [
        "",
        '{"animations": {"a"',
        "[]",
        {"schema_version": 999},
        {"schema_version": 2},
        {"schema_version": 3},
        {"schema_version": 4},
        {"schema_version": 5},
    ],
)
def test_unreadable_database_is_never_modified(repository, content):
    write(repository, content)
    before = repository.path.read_bytes()
    with pytest.raises(LoadError):
        repository.load()
    assert repository.path.read_bytes() == before


def test_restore_from_backup_keeps_broken_file(repository):
    repository.save(DOCUMENT)
    repository.save(Document())  # перед цим записом DOCUMENT потрапляє в копії
    write(repository, "{broken")

    backup = repository.latest_valid_backup()
    assert repository.restore(backup) == DOCUMENT
    assert repository.load() == DOCUMENT
    (broken,) = repository.path.parent.glob("animations_db_broken_*.json")
    assert broken.read_text() == "{broken"


def test_damaged_backups_are_not_offered(repository):
    repository.backup_dir.mkdir()
    (repository.backup_dir / "animations_db_2026-01-01_00-00-00.json").write_text("{")
    assert repository.latest_valid_backup() is None


def test_failed_write_leaves_database_intact(repository, monkeypatch):
    repository.save(DOCUMENT)

    def fail(*args, **kwargs):
        raise OSError("диск заповнено")

    monkeypatch.setattr("vivid_animator.storage.repository.json.dump", fail)
    with pytest.raises(OSError):
        repository.save(Document())
    assert repository.load() == DOCUMENT


def test_backups_are_spaced_out_and_rotated(tmp_path):
    spaced = ProjectRepository(tmp_path, backup_interval=timedelta(minutes=10))
    for _ in range(4):
        spaced.save(DOCUMENT)
    assert len(spaced.backups()) == 1

    for day in range(1, 9):
        (spaced.backup_dir / f"animations_db_2025-01-0{day}_00-00-00.json").write_text("{}")
    foreign = spaced.backup_dir / "animations_db_моя копія.json"
    foreign.write_text("{}")
    ProjectRepository(tmp_path, backup_interval=timedelta(0), max_backups=3).save(DOCUMENT)
    assert len(spaced.backups()) == 3
    assert foreign.exists()


def test_fifth_format_is_upgraded(repository):
    """Формат, у якому правила назв файлів були однакові для всіх ігор."""
    raw = encode(Document(Project(versions=(GameVersion("v1", "Гра", "/g"),))))
    del raw["versions"][0]["naming"], raw["versions"][0]["alignment"]
    write(repository, {**raw, "schema_version": 5})
    assert repository.load().project.versions == (GameVersion("v1", "Гра", "/g"),)


def test_sixth_format_is_upgraded(repository):
    """Формат, що був до експорту мінімального розміру."""
    raw = encode(Document())
    del raw["session"]["trimming"]
    write(repository, {**raw, "schema_version": 6})
    assert repository.load() == Document()


def test_seventh_format_is_upgraded(repository):
    """Формат, що був до фонів."""
    document = Document(
        Project(versions=(GameVersion("v1", "Гра", "/g"),), animations={"a": Animation("a")})
    )
    raw = encode(document)
    del raw["versions"][0]["backgrounds_path"]
    del raw["animations"]["a"]["background"]
    write(repository, {**raw, "schema_version": 7})
    loaded = repository.load().project
    assert (loaded.versions, loaded.animations) == (
        document.project.versions,
        document.project.animations,
    )


def test_eighth_format_is_upgraded(repository):
    """Формат, що був до стилів шарів."""
    objects = (SpriteObject("o", "o", layers=(Layer("o_B", "o_B", overrides={"opacity": 5}),)),)
    animation = Animation("a", objects=objects, background=Background(objects=objects))
    document = Document(Project(animations={"a": animation}))
    raw = encode(document)
    del raw["styles"]
    for owner in (raw["animations"]["a"], raw["animations"]["a"]["background"]):
        del owner["objects"][0]["layers"][0]["style_id"]
    write(repository, {**raw, "schema_version": 8})
    assert repository.load() == document


def test_ninth_format_is_upgraded(repository):
    """Формат, що був до збільшення під час експорту."""
    raw = encode(Document())
    del raw["session"]["export_scale"]
    write(repository, {**raw, "schema_version": 9})
    assert repository.load() == Document()


def test_tenth_format_is_upgraded(repository):
    """Формат, що був до стилів об'єктів."""
    objects = (SpriteObject("o", "o", layers=(Layer("o_B", "o_B", style_id="s"),)),)
    animation = Animation("a", objects=objects, background=Background(objects=objects))
    document = Document(Project(animations={"a": animation}))
    raw = encode(document)
    for owner in (raw["animations"]["a"], raw["animations"]["a"]["background"]):
        del owner["objects"][0]["style_id"]
    write(repository, {**raw, "schema_version": 10})
    assert repository.load() == document


def test_eleventh_format_is_upgraded(repository):
    """Формат, що був до перемикачів шарів."""
    raw = encode(Document())
    del raw["switches"]
    write(repository, {**raw, "schema_version": 11})
    assert repository.load() == Document()


def test_twelfth_format_is_upgraded(repository):
    """Формат, у якому тип умови перемикача визначали зірочки й розділювач."""
    raw = encode(Document())
    patterns = ["hero_fx", "_J", "*fx*", "mob*", "*", "hero*_B", "*_B"]
    raw["switches"] = [{"name": "Усе", "patterns": patterns}]
    write(repository, {**raw, "schema_version": 12})
    (switch,) = repository.load().project.switches
    assert switch.name == "Усе"
    assert [(rule.match.name, rule.text) for rule in switch.rules] == [
        ("START", "hero_fx"),
        ("SUFFIX", "_J"),
        ("CONTAINS", "fx"),
        ("START", "mob"),
        ("WILDCARD", "*"),
        ("WILDCARD", "hero*_B"),
        ("WILDCARD", "*_B"),
    ]
