import subprocess
import sys
from pathlib import Path

import pytest

import backup
from vivid_animator import bootstrap
from vivid_animator.core.model import Document, Project
from vivid_animator.storage.location import data_dir, move_old_files
from vivid_animator.storage.repository import ProjectRepository

DOCUMENT = Document(Project(naming_rules={"_J": "куртка"}))


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}


def write(root, **files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


OLD_LAYOUT = {
    "animations_db.json": "база",
    "animations_db – копія.json": "к1",
    "animations_db – копія (2).json": "к2",
    "animations_backups/animations_db_2026-01-01_00-00-00.json": "авто",
    "animations_backups/before_format_2_2026-01-01_00-00-00.json": "старий формат",
    "app.py": "код",
    "animations_export/x.webp": "експорт",
}
NEW_LAYOUT = {
    "data/animations_db.json": "база",
    "data/backups/animations_db – копія.json": "к1",
    "data/backups/animations_db – копія (2).json": "к2",
    "data/backups/animations_db_2026-01-01_00-00-00.json": "авто",
    "data/backups/before_format_2_2026-01-01_00-00-00.json": "старий формат",
    "app.py": "код",
    "animations_export/x.webp": "експорт",
}


def test_old_files_are_moved_once(tmp_path):
    write(tmp_path, **OLD_LAYOUT)
    assert len(move_old_files(tmp_path)) == 2
    assert tree(tmp_path) == NEW_LAYOUT
    assert not (tmp_path / "animations_backups").exists()
    assert move_old_files(tmp_path) == []
    assert tree(tmp_path) == NEW_LAYOUT


def test_nothing_is_overwritten(tmp_path):
    write(
        tmp_path,
        **{
            "animations_db.json": "зайва",
            "animations_db – копія.json": "нова",
            "data/animations_db.json": "основна",
            "data/backups/animations_db – копія.json": "стара",
        },
    )
    messages = move_old_files(tmp_path)
    assert "ще одна база" in messages[0]
    assert tree(tmp_path) == {
        "animations_db.json": "зайва",
        "data/animations_db.json": "основна",
        "data/backups/animations_db – копія.json": "стара",
        "data/backups/animations_db – копія (2).json": "нова",
    }


def test_interrupted_move_is_finished_later(tmp_path, monkeypatch):
    write(tmp_path, **OLD_LAYOUT)
    calls = []

    def failing(source, target):
        calls.append(source)
        if len(calls) == 3:
            raise PermissionError("файл зайнято")
        source.replace(target)

    with monkeypatch.context() as patch:
        patch.setattr("vivid_animator.storage.location.replace_file", failing)
        with pytest.raises(PermissionError):
            move_old_files(tmp_path)
    assert sorted(tree(tmp_path).values()) == sorted(OLD_LAYOUT.values())
    move_old_files(tmp_path)
    assert tree(tmp_path) == NEW_LAYOUT


def test_app_does_not_open_empty_project_when_move_fails(tmp_path, monkeypatch):
    class FakeApp:
        def __init__(self, *args):
            pass

    shown = []
    monkeypatch.setattr(bootstrap, "QApplication", FakeApp)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(bootstrap.QMessageBox, "critical", lambda *args: shown.append(args[2]))
    monkeypatch.setattr(
        bootstrap, "move_old_files", lambda root: (_ for _ in ()).throw(PermissionError("зайнято"))
    )
    assert bootstrap.main(tmp_path) == 1
    assert "зайнято" in shown[0]
    assert tree(tmp_path) == {}


def test_save_creates_missing_data_folder(tmp_path):
    repository = ProjectRepository(data_dir(tmp_path))
    repository.save(DOCUMENT)
    assert repository.load() == DOCUMENT


@pytest.mark.parametrize("place", ["animations_db.json", "data/animations_db.json"])
def test_backup_script_copies_database_and_touches_nothing_else(tmp_path, capsys, place):
    write(tmp_path, **{place: "база"})
    assert backup.main(tmp_path) == 0
    (copy,) = (tmp_path / "data" / "backups").glob("manual_*.json")
    assert tree(tmp_path) == {place: "база", copy.relative_to(tmp_path).as_posix(): "база"}
    assert str(copy) in capsys.readouterr().out


def test_backup_script_without_database(tmp_path):
    assert backup.main(tmp_path) == 1
    assert tree(tmp_path) == {}


def test_manual_backup_survives_rotation(tmp_path):
    repository = ProjectRepository(data_dir(tmp_path), max_backups=0)
    repository.save(DOCUMENT)
    backup.main(tmp_path)
    repository.save(Document())
    assert repository.latest_valid_backup().name.startswith("manual_")
    assert repository.backups() == []


def test_backup_script_does_not_need_qt():
    code = "import sys, backup; sys.exit(any(name.startswith('PyQt6') for name in sys.modules))"
    root = Path(backup.__file__).parent
    assert subprocess.run([sys.executable, "-c", code], cwd=root).returncode == 0
