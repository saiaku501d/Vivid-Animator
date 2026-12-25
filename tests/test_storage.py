import json
from datetime import timedelta

import pytest

from vivid_animator.core.model import (
    Animation,
    Document,
    GameVersion,
    Layer,
    LayerSettings,
    Project,
    Session,
    SpriteObject,
)
from vivid_animator.storage.migrations import SCHEMA_VERSION
from vivid_animator.storage.repository import LoadError, ProjectRepository

DOCUMENT = Document(
    Project(
        versions=(GameVersion("v1", "Гра", "C:/гра"),),
        profiles=("Дефолтний", "Інший"),
        animations={
            "Ходьба": Animation(
                profile="Інший",
                version_id="v1",
                export_format="gif",
                objects=(
                    SpriteObject(
                        "o",
                        "o*",
                        settings=LayerSettings(opacity=50),
                        layers=(Layer("o_B", "o_B", overrides={"offset_x": 3}),),
                    ),
                ),
            )
        },
        naming_rules={"_J": "куртка"},
    ),
    Session("Інший", "v1"),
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

    animation = document.project.animations["one"]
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
    assert project.animations["a"].version_id == project.versions[0].id


def test_animation_of_missing_profile_becomes_visible(repository):
    old = old_database(profiles=["", "Головний"], current_profile="")
    write(repository, old)
    document = repository.load()
    assert document.project.profiles == ("Головний",)
    assert document.project.animations["one"].profile == document.session.profile == "Головний"


@pytest.mark.parametrize(
    "content",
    ["", '{"animations": {"a"', "[]", {"schema_version": 999}, {"schema_version": 2}],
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
