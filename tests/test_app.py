"""Сценарії користувача у справжньому (невидимому) вікні."""

import json
import threading
import time

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPushButton

from vivid_animator import bootstrap
from vivid_animator.core.edits import NodePath
from vivid_animator.core.model import SortingRule, SpriteObject
from vivid_animator.core.rendering import ImageCache
from vivid_animator.services.background import BackgroundRunner
from vivid_animator.services.export import ExportService
from vivid_animator.services.preview import PreviewService
from vivid_animator.services.workspace import Workspace
from vivid_animator.storage.repository import ProjectRepository
from vivid_animator.ui import animations_panel, helpers
from vivid_animator.ui.layer_tree import LayerTree, Where, plan_drop
from vivid_animator.ui.main_window import MainWindow
from vivid_animator.ui.preview_panel import PreviewPanel


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "не дочекалися"
        QTest.qWait(5)


class App:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.repository = ProjectRepository(data_dir)
        self.runner = BackgroundRunner()
        cache = ImageCache()
        self.workspace = Workspace(self.repository, self.repository.load(), self.runner)
        self.exporter = ExportService(
            self.runner, self.workspace.catalogs, cache, data_dir / "export"
        )
        self.messages = []
        for source in (self.workspace, self.exporter):
            source.message.connect(self.messages.append)
        self.window = MainWindow(self.workspace, PreviewService(self.runner, cache), self.exporter)
        self.tree = self.window.findChild(LayerTree)
        self.preview = self.window.findChild(PreviewPanel)
        self.workspace.start()
        self.window.show()

    def click(self, text):
        buttons = [b for b in self.window.findChildren(QPushButton) if text in b.text()]
        assert len(buttons) == 1, f"{text}: {len(buttons)}"
        QTest.mouseClick(buttons[0], Qt.MouseButton.LeftButton)

    def add_ready_animation(self, name="hero", pattern="hero*"):
        self.workspace.add_animation(name)
        self.workspace.add_object(SpriteObject(name, pattern))
        self.workspace.find_layers()
        wait_until(lambda: any(o.layers for o in self.workspace.animation.objects))

    def layers(self):
        return [[layer.key for layer in o.layers] for o in self.workspace.animation.objects]

    def tree_rows(self):
        tops = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        return [[top.child(j).text(0) for j in range(top.childCount())] for top in tops]


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def app(qt, tmp_path, game, monkeypatch):
    def unexpected(kind, error, trace):
        errors.append(error)

    errors = []
    monkeypatch.setattr("sys.excepthook", unexpected)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    game("hero_B", 4)
    game("hero_J", 4, color=(0, 0, 255, 255))
    app = App(tmp_path)
    app.workspace.add_version("Тест", str(game.root))
    yield app
    app.window.close()
    app.runner.shutdown()
    assert errors == []


@pytest.fixture
def answer(monkeypatch):
    """Відповідає на наступне вікно введення назви."""

    def set_answer(text):
        monkeypatch.setattr(animations_panel, "ask_text", lambda *args, **kwargs: text)

    return set_answer


def test_from_empty_project_to_exported_file(app, answer):
    answer("Ходьба")
    app.click("Нова")
    app.workspace.add_object(SpriteObject("hero", "hero*"))
    app.click("Знайти файли")
    wait_until(lambda: app.tree_rows() == [["hero_B", "hero_J"]])
    assert app.workspace.animation.frames_count == 4
    wait_until(lambda: len(app.preview._frames) == 4)

    app.click("Зібрати ПОТОЧНУ")
    wait_until(lambda: not app.exporter.is_running)
    assert (app.data_dir / "export" / "Ходьба.webp").exists()

    app.window.close()
    saved = json.loads((app.data_dir / "animations_db.json").read_text("utf-8"))
    assert saved["animations"]["Ходьба"]["frames_count"] == 4


def test_creating_renaming_and_deleting_profiles(app, answer):
    """Створення й видалення профілю раніше аварійно закривали програму."""
    app.add_ready_animation()
    for button in app.window.findChildren(QPushButton):
        if button.toolTip() == "Новий профіль":
            add = button
        elif button.toolTip() == "Видалити профіль":
            delete = button
    answer("Інший")
    QTest.mouseClick(add, Qt.MouseButton.LeftButton)
    assert app.workspace.session.profile == "Інший"
    assert app.workspace.animation is None

    app.workspace.select_profile("Дефолтний")
    app.workspace.select_animation("hero")
    app.workspace.rename_profile("Головний")
    assert app.workspace.animation_name == "hero"
    QTest.mouseClick(delete, Qt.MouseButton.LeftButton)
    assert app.workspace.project.profiles == ("Інший",)
    assert dict(app.workspace.project.animations) == {}


def test_duplicate_name_shows_warning(app, answer, monkeypatch):
    warnings = []
    monkeypatch.setattr(helpers.QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    app.workspace.add_animation("a")
    answer("a")
    app.click("Нова")
    assert warnings == ["Така анімація вже існує!"]


def test_checkbox_toggles_layer_and_preview_follows(app):
    app.add_ready_animation()
    wait_until(lambda: app.preview._frames)
    before = app.preview._frames
    app.tree.topLevelItem(0).child(1).setCheckState(0, Qt.CheckState.Unchecked)
    wait_until(lambda: not app.workspace.animation.objects[0].layers[1].enabled)
    wait_until(lambda: app.preview._frames is not before)
    assert app.preview._frames[0].toImage().pixelColor(0, 0).name() == "#ff0000"


def test_selected_layer_is_highlighted_and_selection_survives_edits(app):
    app.add_ready_animation()
    wait_until(lambda: app.preview._frames)
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(1))
    wait_until(lambda: app.preview._frames[0].toImage().pixelColor(0, 0).red() > 100)

    app.workspace.set_node_enabled(NodePath(0, 0), False)
    assert app.tree.selected_path() == NodePath(0, 1)
    app.workspace.move_layer(NodePath(0, 1), 0, 0)
    assert app.tree.selected_path() == NodePath(0, 0)
    app.workspace.remove_node(NodePath(0, 0))
    assert app.tree.selected_path() is None


def test_switching_animations_restores_each_ones_settings(app):
    app.add_ready_animation("a")
    app.workspace.add_animation("b")
    app.workspace.update_animation(duration_ms=333, export_format="gif")
    app.workspace.select_animation("a")
    assert app.workspace.animation.duration_ms == 100
    app.workspace.select_animation("b")
    assert app.workspace.animation.duration_ms == 333
    assert app.workspace.project.animations["a"].export_format == "webp"


def test_new_files_are_found_without_restart(app, game):
    app.add_ready_animation()
    game("hero_H", 6)
    app.click("Знайти файли")
    wait_until(lambda: "hero_H" in app.layers()[0])
    assert app.workspace.animation.frames_count == 6


def test_rescan_requested_during_scan_is_not_lost(app, game, monkeypatch):
    app.add_ready_animation()
    release = threading.Event()
    scan = app.workspace.catalogs.scan

    def slow_scan(path):
        catalog = scan(path)
        release.wait(5)
        return catalog

    monkeypatch.setattr(app.workspace.catalogs, "scan", slow_scan)
    app.workspace.rescan()
    QTest.qWait(50)  # папку вже прочитано, але сканування ще не завершилося
    game("hero_H", 1)
    app.workspace.find_layers()
    release.set()
    wait_until(lambda: "hero_H" in app.layers()[0])


def test_sorting_rules_apply_to_detection(app):
    app.workspace.set_sorting_rules((SortingRule("_J", visible=False), SortingRule("[БАЗА]")))
    app.add_ready_animation()
    assert app.layers() == [["hero_J", "hero_B"]]
    assert not app.workspace.animation.objects[0].layers[0].enabled


def test_export_all_skips_failures_and_ignores_still_mode(app):
    app.add_ready_animation("good")
    app.workspace.update_animation(single_frame=True, target_frame=2)
    app.workspace.duplicate_animation("a/b")
    app.workspace.add_animation("empty")
    app.click("Зібрати всі")
    wait_until(lambda: not app.exporter.is_running)
    assert sorted(p.name for p in (app.data_dir / "export").iterdir()) == ["a_b.webp", "good.webp"]
    assert any("Пропущено empty" in message for message in app.messages)


def test_conflicting_names_are_reported(app, game):
    game("hero_B", 1, folder="copy")
    app.workspace.rescan()
    wait_until(lambda: any("однаковою назвою: 1" in message for message in app.messages))


def test_missing_game_folder_is_not_fatal(app):
    app.workspace.add_version("Зникла", str(app.data_dir / "nope"))
    app.workspace.add_animation("x")
    app.workspace.add_object(SpriteObject("o", "*"))
    app.workspace.find_layers()
    wait_until(lambda: any("Папку не знайдено" in message for message in app.messages))
    app.workspace.delete_version()
    assert app.workspace.version.name == "Тест"


def test_save_failure_is_reported_and_retried(app, monkeypatch):
    app.workspace.add_animation("x")
    with monkeypatch.context() as patch:
        patch.setattr(app.repository, "save", lambda document: (_ for _ in ()).throw(OSError("!")))
        assert not app.workspace.save()
    assert app.workspace.save()
    assert "x" in app.repository.load().project.animations


OBJECTS = tuple(
    SpriteObject(name, name, layers=layers)
    for name, layers in (("a", (1, 2)), ("b", (3,)), ("c", ()))
)


@pytest.mark.parametrize(
    ("source", "target", "where", "expected"),
    [
        # об'єкти
        (NodePath(0), NodePath(1), Where.BELOW, ("object_moved", 0, 2)),
        (NodePath(2), NodePath(0), Where.ABOVE, ("object_moved", 2, 0)),
        (NodePath(0), None, Where.EMPTY_SPACE, ("object_moved", 0, 3)),
        (NodePath(0), NodePath(1), Where.ON, None),  # раніше це псувало дерево і закривало програму
        (NodePath(0), NodePath(1, 0), Where.BELOW, None),
        # шари
        (NodePath(0, 0), NodePath(1, 0), Where.ABOVE, ("layer_moved", NodePath(0, 0), 1, 0)),
        (NodePath(0, 0), NodePath(1, 0), Where.BELOW, ("layer_moved", NodePath(0, 0), 1, 1)),
        (NodePath(0, 0), NodePath(1), Where.ON, ("layer_moved", NodePath(0, 0), 1, 1)),
        (NodePath(0, 0), NodePath(1), Where.BELOW, ("layer_moved", NodePath(0, 0), 1, 0)),
        (NodePath(0, 0), NodePath(1), Where.ABOVE, ("layer_detached", NodePath(0, 0), 1)),
        (NodePath(0, 0), NodePath(2), Where.BELOW, ("layer_detached", NodePath(0, 0), 3)),
        (NodePath(0, 0), None, Where.EMPTY_SPACE, ("layer_detached", NodePath(0, 0), 3)),
    ],
)
def test_drop_rules(source, target, where, expected):
    assert plan_drop(OBJECTS, source, target, where, target_expanded=True) == expected


@pytest.mark.parametrize("proceed", [True, False])
def test_broken_database_is_replaced_only_with_consent(qt, tmp_path, monkeypatch, proceed):
    """Раніше пошкоджена база затиралася порожньою просто при закритті програми."""
    path = tmp_path / "animations_db.json"
    path.write_text("{broken", encoding="utf-8")

    class Box(QMessageBox):
        def exec(self):
            wanted = "порожньої" if proceed else "Вийти"
            next(b for b in self.buttons() if wanted in b.text()).click()

    monkeypatch.setattr(bootstrap, "QMessageBox", Box)
    document = bootstrap._load(ProjectRepository(tmp_path))
    broken = list(tmp_path.glob("animations_db_broken_*.json"))
    if proceed:
        assert document is not None and broken[0].read_text() == "{broken"
    else:
        assert document is None and path.read_text() == "{broken" and not broken
