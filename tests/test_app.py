"""Сценарії користувача у справжньому (невидимому) вікні."""

import json
import re
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
)

from vivid_animator import bootstrap
from vivid_animator.core.edits import EditError, Items, NodePath
from vivid_animator.core.model import (
    MAX_FRAMES,
    Alignment,
    FileNaming,
    FramePosition,
    LayerSettings,
    LayerSwitch,
    Location,
    NameMatch,
    NameRule,
    SortingRule,
    SpriteObject,
    Style,
    TagGroup,
    Trimming,
)
from vivid_animator.core.rendering import ImageCache
from vivid_animator.core.styles import NodeRef, layers_to_link, styled_nodes
from vivid_animator.services.background import BackgroundRunner
from vivid_animator.services.export import ExportService
from vivid_animator.services.preview import PreviewService
from vivid_animator.services.workspace import Workspace
from vivid_animator.storage.repository import ProjectRepository
from vivid_animator.ui import animations_panel, helpers
from vivid_animator.ui.animation_tree import AnimationTree
from vivid_animator.ui.animations_panel import AnimationsPanel
from vivid_animator.ui.counter_box import CounterBox
from vivid_animator.ui.dialog_preview import DialogPreview
from vivid_animator.ui.dialogs import tags
from vivid_animator.ui.dialogs.assign_tags import AssignTagsDialog
from vivid_animator.ui.dialogs.distribute import DistributeDialog
from vivid_animator.ui.dialogs.layer import LayerDialog
from vivid_animator.ui.dialogs.move import MoveDialog
from vivid_animator.ui.dialogs.name_rules import NameRulesEditor
from vivid_animator.ui.dialogs.save_animation import with_extension
from vivid_animator.ui.dialogs.save_animations import SaveAnimationsDialog
from vivid_animator.ui.dialogs.sprite_object import SpriteObjectDialog
from vivid_animator.ui.dialogs.style import StyleDialog
from vivid_animator.ui.dialogs.styles import StylesDialog
from vivid_animator.ui.dialogs.switches import SwitchesDialog
from vivid_animator.ui.dialogs.tags import TagsDialog
from vivid_animator.ui.dialogs.version_rules import VersionRulesDialog
from vivid_animator.ui.drop_tree import Where
from vivid_animator.ui.edit_menu import EditMenu
from vivid_animator.ui.export_bar import ExportBar
from vivid_animator.ui.layer_tree import LayerTree, plan_drop
from vivid_animator.ui.layers_panel import LayersPanel
from vivid_animator.ui.main_window import MainWindow
from vivid_animator.ui.mass_export import MassExport
from vivid_animator.ui.objects_tabs import ObjectsTabs
from vivid_animator.ui.outline import Outline, draw_outline
from vivid_animator.ui.player import Player
from vivid_animator.ui.preview_panel import PreviewPanel
from vivid_animator.ui.setting_text import describe_numbers
from vivid_animator.ui.switch_bar import SwitchBar
from vivid_animator.ui.tag_filter import TagFilter
from vivid_animator.ui.tag_tree import group_drop_index, tag_drop_place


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
        self.tabs = self.window.findChild(ObjectsTabs)
        self.tree, self.background_tree = (
            self.tabs.widget(index).findChild(LayerTree) for index in (0, 1)
        )
        self.animations = self.window.findChild(AnimationTree)
        self.preview = self.window.findChild(PreviewPanel)
        self.player = self.preview._player
        self.workspace.start()
        self.window.show()

    def click(self, text, within=MainWindow):
        panel = self.window if within is MainWindow else self.window.findChild(within)
        buttons = [
            b for b in panel.findChildren(QPushButton) if text in b.text() and b.isVisibleTo(panel)
        ]
        assert len(buttons) == 1, f"{text}: {len(buttons)}"
        QTest.mouseClick(buttons[0], Qt.MouseButton.LeftButton)

    def add_ready_animation(self, name="hero", pattern="hero*"):
        self.workspace.add_animation(name)
        self.workspace.add_object(SpriteObject(name, pattern))
        self.workspace.find_layers()
        wait_until(lambda: any(o.layers for o in self.workspace.animation.objects))

    def find_layers(self, **where):
        self.workspace.find_layers(**where)
        wait_until(lambda: not self.workspace.is_scanning)

    def select_and_delete(self, name):
        self.workspace.select_animation(self.id_of(name))
        self.workspace.delete_items(Items((self.workspace.animation_id,)))

    def id_of(self, name):
        (found,) = (id for id, a in self.workspace.project.animations.items() if a.name == name)
        return found

    def names(self):
        return sorted(
            self.workspace.project.full_name(a) for a in self.workspace.project.animations.values()
        )

    def rows(self):
        """Видимі рядки списку анімацій з відступами."""
        tree, result = self.animations, []
        item = tree.topLevelItem(0)
        while item is not None:
            depth, parent = 0, item.parent()
            while parent is not None:
                depth, parent = depth + 1, parent.parent()
            result.append("  " * depth + item.text(0))
            item = tree.itemBelow(item)
        return result

    def add_animations(self, *names):
        for name in names:
            self.workspace.add_animation(name)
        self.workspace.select_animation(None)

    def check_consistent(self):
        """Вікно показує саме те, що є в проєкті."""
        workspace, animation = self.workspace, self.workspace.animation
        assert workspace.session.profile in workspace.project.profiles
        assert workspace.version is None or workspace.version in workspace.project.versions
        rows = [len(row) for row in self.tree_rows()]
        assert rows == [len(o.layers) for o in (animation.objects if animation else ())]
        rows = [len(row) for row in self.tree_rows(self.background_tree)]
        backgrounds = animation.background.objects if animation else ()
        assert rows == [len(o.layers) for o in backgrounds]

    def layers(self):
        return [[layer.key for layer in o.layers] for o in self.workspace.animation.objects]

    def tree_rows(self, tree=None):
        tree = tree or self.tree
        tops = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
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
        for module in (animations_panel, tags):
            monkeypatch.setattr(module, "ask_text", lambda *args, **kwargs: text)

    return set_answer


def test_from_empty_project_to_exported_file(app, answer):
    answer("Ходьба")
    app.click("Нова")
    app.workspace.add_object(SpriteObject("hero", "hero*"))
    app.click("Знайти файли")
    wait_until(lambda: app.tree_rows() == [["hero_B", "hero_J"]])
    assert app.workspace.animation.frames_count == 4
    wait_until(lambda: len(app.player.frames) == 4)

    app.click("Зібрати ПОТОЧНУ")
    wait_until(lambda: not app.exporter.is_running)
    assert (app.data_dir / "export" / "Ходьба.webp").exists()

    app.window.close()
    saved = json.loads((app.data_dir / "animations_db.json").read_text("utf-8"))
    (animation,) = saved["animations"].values()
    assert (animation["name"], animation["frames_count"]) == ("Ходьба", 4)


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
    app.workspace.select_animation(app.id_of("hero"))
    app.workspace.rename_profile("Головний")
    assert app.workspace.animation.name == "hero"
    QTest.mouseClick(delete, Qt.MouseButton.LeftButton)
    assert app.workspace.project.profiles == ("Інший",)
    assert dict(app.workspace.project.animations) == {}


def test_duplicate_name_shows_warning(app, answer, monkeypatch):
    warnings = []
    monkeypatch.setattr(helpers.QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    app.workspace.add_animation("a")
    answer("a")
    app.click("Нова")
    assert warnings == ["Анімація «a» уже існує (профіль «Дефолтний»)."]


def test_checkbox_toggles_layer_and_preview_follows(app):
    app.add_ready_animation()
    wait_until(lambda: app.player.frames)
    before = app.player.frames
    app.tree.topLevelItem(0).child(1).setCheckState(0, Qt.CheckState.Unchecked)
    wait_until(lambda: not app.workspace.animation.objects[0].layers[1].enabled)
    wait_until(lambda: app.player.frames is not before)
    assert app.player.frames[0].toImage().pixelColor(0, 0).name() == "#ff0000"


def test_selected_layer_is_highlighted_and_selection_survives_edits(app):
    app.add_ready_animation()
    wait_until(lambda: app.player.frames)
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(1))
    wait_until(lambda: app.player.frames[0].toImage().pixelColor(0, 0).red() > 100)

    app.workspace.set_node_enabled(NodePath(0, 0), False)
    assert app.tree.selected_path() == NodePath(0, 1)
    app.workspace.move_layer(NodePath(0, 1), 0, 0)
    assert app.tree.selected_path() == NodePath(0, 0)
    app.workspace.remove_node(NodePath(0, 0))
    assert app.tree.selected_path() is None


def test_leaving_an_animation_with_a_selected_layer(app, game):
    """Назву вибраного шару шукали в новій анімації, хоча дерево ще показувало стару."""
    game("mob_A", 2)
    app.add_ready_animation("mob", "mob*")
    app.add_ready_animation("hero", "hero*")
    selected = []
    app.tabs.layer_selected.connect(lambda key, in_background: selected.append(key))
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(1))
    assert selected == ["hero_j"]

    app.workspace.select_animation(app.id_of("mob"))  # другого шару там немає
    app.workspace.select_animation(app.id_of("hero"))
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(0))
    app.workspace.select_animation(app.id_of("mob"))  # а перший є, але інший
    app.workspace.select_animation(None)
    assert selected == ["hero_j", None, None, "hero_b", None, None]


def test_selected_layer_is_outlined_where_it_appears(app, game):
    """Іскра: один піксель на двох кадрах із шести, до того ж закритий іншим шаром."""
    game("hero_A", 6, size=(8, 8))
    game("hero_spark", [2, 3], size=(8, 8), color=(0, 0, 0, 0))
    for file in game_root(app).glob("hero_spark_*.png"):
        image = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        image.putpixel((5, 4), (255, 255, 255, 9))
        image.save(file)
    app.add_ready_animation()
    workspace, preview, player = app.workspace, app.preview, app.player
    names = app.layers()[0]
    workspace.move_layer(NodePath(0, names.index("hero_spark")), 0, 0)
    assert preview._appearance.text() == ""

    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(0))
    wait_until(lambda: preview._appearance.text() == "на кадрах 2–3")
    player._playback.stop()
    assert [outline.present for outline in player.outlines] == [
        False,
        False,
        True,
        True,
        False,
        False,
    ]
    assert all(outline.areas[0].getRect() == (5, 4, 1, 1) for outline in player.outlines)

    def red_line_near_spark():
        picture = player.pixmap().toImage()
        side = picture.width() / 8
        row = round(4.5 * side)
        colors = {
            picture.pixelColor(x, row).name() for x in range(round(4 * side), picture.width())
        }
        return "#ff1744" in colors

    player.show_frame(2)
    assert red_line_near_spark()
    preview._highlight.setChecked(False)
    wait_until(lambda: preview._appearance.text() == "")
    player._playback.stop()
    assert not red_line_near_spark()

    preview._highlight.setChecked(True)
    workspace.set_node_enabled(NodePath(0, 0), False)
    wait_until(lambda: preview._appearance.text() == "приховано")
    workspace.set_node_enabled(NodePath(0, 0), True)
    own_settings(workspace, NodePath(0, 0), offset_x=50)
    wait_until(lambda: preview._appearance.text() == "не видно ніде")
    own_settings(workspace, NodePath(0, 0))
    workspace.update_animation(single_frame=True, target_frame=0)
    wait_until(lambda: preview._appearance.text() == "не видно на цьому кадрі")


def test_outline_is_visible_around_a_pixel_and_at_the_edge():
    def drawn(area, scale=1.0):
        image = QImage(100, 100, QImage.Format.Format_RGB32)
        image.fill(QColor("black"))
        painter = QPainter(image)
        draw_outline(painter, Outline([QRectF(*area)]), QRectF(0, 0, 100, 100), scale)
        painter.end()
        points = [(x, y) for x in range(100) for y in range(100)]
        red = [point for point in points if image.pixelColor(*point).name() == "#ff1744"]
        columns, rows = {x for x, _ in red}, {y for _, y in red}
        return min(columns), min(rows), max(columns), max(rows)

    for pixel in ((50, 50, 1, 1), (0, 0, 1, 1), (99, 99, 1, 1)):
        left, top, right, bottom = drawn(pixel)
        assert right - left >= 20 and bottom - top >= 20  # помітна довкола одного пікселя
    assert drawn((5, 5, 1, 1), scale=10) == drawn((50, 50, 10, 10))
    left, top, right, bottom = drawn((0, 0, 100, 100))
    assert left >= 0 and top >= 0 and right <= 99 and bottom <= 99  # видно всі чотири боки


def test_frame_numbers_are_described_briefly():
    assert describe_numbers([4]) == "4"
    assert describe_numbers([0, 3, 4, 5]) == "0, 3–5"
    assert describe_numbers([0, 2, 4, 6, 8]) == "0, 2, 4…"


def test_layers_with_too_few_frames_are_marked(app, game):
    game("hero_K", 2)
    app.add_ready_animation()
    workspace, short = app.workspace, NodePath(0, 2)
    assert app.tree_rows() == [["hero_B", "hero_J", "hero_K   🎞️ 2 з 4 кадр."]]
    item = app.tree.topLevelItem(0)
    assert "коротших шарів: 1" in item.text(0)
    assert item.child(2).font(0).italic() and not item.child(1).font(0).italic()
    assert "2–3" in item.child(2).toolTip(0) and "Зникає на кадрі: 2" in item.child(2).toolTip(0)

    workspace.update_animation(frames_count=5)  # більше, ніж має будь-який шар
    assert [("🎞️" in row) for row in app.tree_rows()[0]] == [True, True, True]
    workspace.update_animation(frames_count=2)
    assert app.tree_rows() == [["hero_B", "hero_J", "hero_K"]]
    assert "коротших" not in app.tree.topLevelItem(0).text(0)

    workspace.update_animation(frames_count=4)
    own_settings(workspace, short, end_frame=2)
    assert "🎞️" not in app.tree_rows()[0][2]
    own_settings(workspace, short, freeze_last=True)
    assert "🎞️" not in app.tree_rows()[0][2]


def switch_button(app, index):
    toolbar = app.window.findChild(SwitchBar)._toolbar
    return toolbar.widgetForAction(toolbar.actions()[index])


def suffix_switch(name, *suffixes):
    return LayerSwitch(name, tuple(NameRule(NameMatch.SUFFIX, text) for text in suffixes))


def enabled_layers(app):
    objects = app.workspace.animation.objects
    return [layer.key for obj in objects for layer in obj.layers if layer.enabled]


def test_switch_hides_and_shows_its_layers(app, game):
    game("hero_J2", 4)
    app.add_ready_animation()
    workspace = app.workspace
    workspace.set_switches([suffix_switch("Куртки", "J"), suffix_switch("Ефекти", "fx")])
    jackets, effects = switch_button(app, 0), switch_button(app, 1)
    assert "👁" in jackets.text() and "hero_J2" in jackets.toolTip()
    assert not effects.isEnabled()  # таких шарів в анімації немає

    QTest.mouseClick(jackets, Qt.MouseButton.LeftButton)
    assert enabled_layers(app) == ["hero_B"]
    assert "🚫" in jackets.text()
    assert "Куртки" in workspace.undo_label
    wait_until(lambda: len(app.player.frames) == 4)

    QTest.mouseClick(jackets, Qt.MouseButton.LeftButton)
    assert enabled_layers(app) == ["hero_B", "hero_J", "hero_J2"]
    workspace.set_node_enabled(NodePath(0, 1), False)
    QTest.mouseClick(jackets, Qt.MouseButton.LeftButton)
    assert enabled_layers(app) == ["hero_B"]
    workspace.undo()  # повертає саме те, що було, а не показує все
    assert enabled_layers(app) == ["hero_B", "hero_J2"]

    workspace.add_animation("порожня")
    assert not jackets.isEnabled()
    workspace.set_switches([])
    assert app.window.findChild(SwitchBar)._toolbar.actions() == []


def rule_rows(dialog):
    return dialog.findChild(NameRulesEditor)._rows


def drawn_in(dialog):
    """Прев'ю діалогу, коли воно намалює поточний стан вікна."""
    player = dialog.findChild(Player)
    QTest.qWait(120)  # довше за затримку між зміною у вікні й запитом
    wait_until(lambda: player.frames)
    return player


def test_switches_are_edited_rule_by_rule(app, monkeypatch):
    app.add_ready_animation()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))

    def fill(dialog):
        dialog._name.setText("Куртки")
        dialog._name.textEdited.emit("Куртки")
        dialog.accept()
        assert len(warnings) == 1 and dialog.result() == 0  # умови ще немає

        (row,) = rule_rows(dialog)
        row._match.setCurrentIndex(list(NameMatch).index(NameMatch.SUFFIX))
        row.text.setText(" J ")
        assert row._count.text() == "шарів: 1"
        assert [r.text(1) for r, _ in dialog._rows] == ["", "має суфікс J"]
        QTest.keyClick(row.text, Qt.Key.Key_Return)  # не закриває вікно, а додає рядок
        assert len(rule_rows(dialog)) == 2 and dialog.result() == 0

        # Умова з назви вибраного шару стає на місце порожнього рядка.
        dialog._add()
        assert dialog.current.rules == ()
        dialog._layers.setCurrentItem(dialog._rows[0][0])
        dialog._fill_suggestions()
        texts = [action.text() for action in dialog._suggestions.actions()]
        assert texts[0] == "має суфікс _B   (шарів: 1)"
        assert texts[-1] == "починається з hero   (шарів: 2)"
        dialog._suggestions.actions()[-1].trigger()
        assert len(rule_rows(dialog)) == 1
        dialog._add()  # перемикач без назви й умов просто зникне

        dialog._list.setCurrentRow(0)  # повернення показує введене раніше
        assert [r.rule().text for r in rule_rows(dialog)] == ["J"]
        dialog._list.insertItem(0, dialog._list.takeItem(1))
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(SwitchesDialog, "exec", fill)
    app.click("Перемикачі шарів")
    named = LayerSwitch("hero", (NameRule(NameMatch.START, "hero"),))
    assert app.workspace.project.switches == (named, suffix_switch("Куртки", "J"))

    def delete_first(dialog):
        dialog._list.setCurrentRow(0)
        dialog._delete()
        assert dialog.current == suffix_switch("Куртки", "J")
        rule_rows(dialog)[0].removed.emit()
        assert dialog.current.rules == () and len(rule_rows(dialog)) == 1
        dialog._delete()
        assert not dialog._details.isEnabled()
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(SwitchesDialog, "exec", delete_first)
    app.click("Змінити…")
    assert app.workspace.project.switches == ()


def test_switches_preview_tints_their_layers(app, monkeypatch):
    app.add_ready_animation()  # синій hero_J повністю закриває червоний hero_B
    app.workspace.set_switches([suffix_switch("Куртки", "J")])
    app.workspace.flip_switch(app.workspace.project.switches[0])

    def look(dialog):
        player = drawn_in(dialog)
        pixel = player.frames[0].toImage().pixelColor(0, 0)
        assert pixel.red() > 100 and pixel.blue() > 60  # підфарбований, хоч зараз і прихований
        assert player.outlines[0].areas == ()

        dialog._layers.setCurrentItem(dialog._rows[1][0])
        before = player.frames
        wait_until(lambda: player.frames is not before)
        assert player.outlines[0].areas

        preview = dialog.findChild(DialogPreview)
        before = player.frames
        preview.option.setChecked(True)  # як буде без них
        wait_until(lambda: player.frames is not before)
        assert player.frames[0].toImage().pixelColor(0, 0).name() == "#ff0000"
        dialog.reject()
        assert player.frames == [] and not player._playback.isActive()
        return 0

    monkeypatch.setattr(SwitchesDialog, "exec", look)
    app.click("Змінити…")
    assert app.workspace.undo_label == "Видимість «Куртки»"  # прев'ю нічого не змінює


def test_layer_and_object_dialogs_show_the_result(app, game, monkeypatch):
    app.add_ready_animation()
    before = app.workspace.project

    def change_opacity(dialog):
        player = drawn_in(dialog)
        assert player.outlines[0].areas
        assert player.frames[0].toImage().pixelColor(0, 0).name() == "#0000ff"
        old = player.frames
        dialog._form._fields["opacity"].show(0)
        wait_until(lambda: player.frames is not old)
        assert player.frames[0].toImage().pixelColor(0, 0).name() == "#ff0000"
        dialog.reject()
        return 0

    monkeypatch.setattr(LayerDialog, "exec", change_opacity)
    app.tree.settings_requested.emit(NodePath(0, 1))

    game("mob_A", 6, color=(0, 128, 0, 255))
    app.find_layers()
    before = app.workspace.project

    def add_object(dialog):
        player, note = drawn_in(dialog), dialog.findChild(DialogPreview)._note
        assert len(player.frames) == 4 and "Шарів в об'єкті: 0" in note.text()
        dialog._pattern.setText("nothing")
        wait_until(lambda: "нічого не знайдено" in note.text())
        old = player.frames
        dialog._pattern.setText("mob")
        wait_until(lambda: player.frames is not old and len(player.frames) == 6)
        assert "нових: 1" in note.text()
        assert player.frames[0].toImage().pixelColor(0, 0).red() > 100  # новий підфарбовано
        dialog.reject()
        return 0

    monkeypatch.setattr(SpriteObjectDialog, "exec", add_object)
    app.click("Додати", within=LayersPanel)
    assert app.workspace.project == before


def test_style_dialog_shows_the_corrected_animation(app, monkeypatch):
    app.add_ready_animation()
    style = Style("s", "Тіні", {"opacity": 100})
    app.workspace.set_style(style)
    app.workspace.apply_style([NodePath(0, 1)], "s")

    def change(dialog):
        player, note = drawn_in(dialog), dialog.findChild(DialogPreview)._note
        assert "Вигляд після виправлення" in note.text()
        old = player.frames
        dialog._form._fields["opacity"].show(0)
        wait_until(lambda: player.frames is not old)
        assert player.frames[0].toImage().pixelColor(0, 0).name() == "#ff0000"
        dialog.reject()
        return 0

    monkeypatch.setattr(StyleDialog, "exec", change)
    dialog = StylesDialog(app.window, app.workspace, PreviewService(app.runner, ImageCache()))
    dialog._edit()
    notes = []

    def read_note(dialog):
        notes.append(dialog.findChild(DialogPreview)._note.text())
        return 0

    monkeypatch.setattr(StyleDialog, "exec", read_note)
    dialog._add()
    assert "ще нічого не пов'язано" in notes[0]


def test_switching_animations_restores_each_ones_settings(app):
    app.add_ready_animation("a")
    app.workspace.add_animation("b")
    app.workspace.update_animation(duration_ms=333, export_format="gif")
    app.workspace.select_animation(app.id_of("a"))
    assert app.workspace.animation.duration_ms == 100
    assert app.workspace.animation.export_format == "webp"
    app.workspace.select_animation(app.id_of("b"))
    assert app.workspace.animation.duration_ms == 333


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

    def slow_scan(*source):
        catalog = scan(*source)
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
    assert [a.name for a in app.repository.load().project.animations.values()] == ["x"]


# --- Вид і місце експорту ---


@pytest.fixture
def save_dialog(monkeypatch):
    """Відповідає на вікно збереження й записує, що воно пропонувало."""

    class SaveDialog:
        path, chosen_filter = "", None

        def __call__(self, parent, title, suggested, filters, initial_filter):
            self.suggested, self.initial_filter = Path(suggested), initial_filter
            return str(self.path), self.chosen_filter or initial_filter

    dialog = SaveDialog()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)
    return dialog


def exported(app):
    wait_until(lambda: not app.exporter.is_running)
    folder = app.data_dir / "export"
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def test_export_to_a_chosen_place_happens_once(app, save_dialog, tmp_path):
    desktop = tmp_path / "Робочий стіл"
    desktop.mkdir()
    app.add_ready_animation("Анім.Дія")
    app.workspace.update_animation(export_format="gif")
    project = app.workspace.project

    save_dialog.path = desktop / "моя.gif"
    app.click("Зберегти як")
    assert exported(app) == []
    assert [path.name for path in desktop.iterdir()] == ["моя.gif"]
    assert save_dialog.suggested.name == "Анім.Дія.gif"
    assert save_dialog.initial_filter == "GIF (*.gif)"

    save_dialog.path = desktop / "для чату"  # без розширення, з іншим типом файлу
    save_dialog.chosen_filter = "WebP (*.webp)"
    app.click("Зберегти як")
    assert exported(app) == []
    assert (desktop / "для чату.webp").exists()
    assert save_dialog.suggested == desktop / "Анім.Дія.gif"  # та сама папка

    save_dialog.path = ""  # скасовано
    app.click("Зберегти як")
    assert not app.exporter.is_running
    assert save_dialog.suggested == desktop / "Анім.Дія.webp"  # і той самий тип файлу

    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["Анім.Дія.gif"]
    assert app.workspace.project == project


def test_replacing_a_file_the_save_dialog_did_not_ask_about(app, save_dialog, monkeypatch):
    app.add_ready_animation()
    existing = app.data_dir / "x.webp"
    existing.write_text("важливе")
    save_dialog.path = app.data_dir / "x"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    app.click("Зберегти як")
    assert not app.exporter.is_running and existing.read_text() == "важливе"


def test_impossible_place_is_reported(app, save_dialog):
    app.add_ready_animation()
    save_dialog.path = app.data_dir / "немає" / "x.webp"
    app.click("Зберегти як")
    wait_until(lambda: any("Помилка збереження hero" in message for message in app.messages))


@pytest.mark.parametrize(
    ("name", "picked", "expected"),
    [
        ("a.webp", "webp", "a.webp"),
        ("a.webp", "gif", "a.gif"),  # вибрали інший тип, а назва лишилася старою
        ("a.gif", "webp", "a.gif"),  # вписали розширення вручну
        ("a.GIF", "webp", "a.GIF"),
        ("Анім.Дія", "gif", "Анім.Дія.gif"),
        ("v1.5", "webp", "v1.5.webp"),
    ],
)
def test_file_type_in_the_save_dialog(name, picked, expected):
    assert with_extension(Path(name), "webp", picked, ("webp", "gif")) == Path(expected)


def test_video_asks_for_a_background(app, save_dialog, monkeypatch):
    colors = [QColor("#112233"), QColor()]  # другий – вікно закрили без вибору
    asked = []

    def choose(initial, parent, title):
        asked.append(initial.name())
        return colors[len(asked) - 1]

    monkeypatch.setattr(QColorDialog, "getColor", choose)
    app.add_ready_animation()
    messages = []
    app.exporter.message.connect(messages.append)
    save_dialog.path = app.data_dir / "відео.mp4"
    app.click("Зберегти як")
    wait_until(lambda: not app.exporter.is_running)
    assert save_dialog.path.exists() and not any("@Stickers" in message for message in messages)

    save_dialog.path = app.data_dir / "друге.mp4"
    app.click("Зберегти як")
    assert asked == ["#ffffff", "#112233"]
    assert not app.exporter.is_running and not save_dialog.path.exists()
    assert save_dialog.suggested.name == "hero.mp4"

    save_dialog.path = app.data_dir / "наліпка.webm"  # прозора, тож тло не потрібне
    app.click("Зберегти як")
    wait_until(lambda: not app.exporter.is_running)
    assert save_dialog.path.exists() and len(asked) == 2
    assert any("@Stickers" in message for message in messages)  # що робити з файлом далі

    app.workspace.update_animation(single_frame=True)  # один кадр – це вже не відео
    save_dialog.path = ""
    app.click("Зберегти як")
    assert save_dialog.suggested.name == "hero_frame0.webp"


@pytest.fixture
def save_many(monkeypatch):
    """Заповнює вікно масового збереження: `steps` – дії з діалогом по черзі."""

    def install(*steps):
        def run(dialog):
            for step in steps:
                step(dialog)
            return dialog.result()

        monkeypatch.setattr(SaveAnimationsDialog, "exec", run)

    return install


def pick_format(dialog, key):
    dialog._format.setCurrentIndex(dialog._format.findData(key))


def test_all_animations_are_saved_to_a_chosen_folder_once(app, save_many, monkeypatch, tmp_path):
    folder = tmp_path / "Для чату"
    folder.mkdir()
    app.add_ready_animation("a")
    app.workspace.update_animation(single_frame=True, target_frame=2)  # масовий бере всю
    app.workspace.duplicate_animation("a:b")
    app.workspace.update_animation(export_format="gif")
    app.workspace.add_animation("порожня")
    app.workspace.set_trimming(Trimming(True))
    project = app.workspace.project
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(folder))
    questions, answers = [], []
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: questions.append(args[2]) or answers.pop()
    )

    save_many(lambda d: d._browse(), lambda d: d.accept())
    app.click("Зберегти всі як")
    assert exported(app) == []
    assert sorted(path.name for path in folder.iterdir()) == ["a.webp", "a_b.gif"]
    assert any("Пропущено порожня" in message for message in app.messages)
    assert questions == []

    # Папку запам'ятано. Відмова замінити файли лишає вікно відкритим.
    seen = []

    def refuse(dialog):
        seen.append(dialog.choice.folder)
        answers.append(QMessageBox.StandardButton.No)
        dialog.accept()
        seen.append(dialog.result())

    def choose_gif(dialog):
        pick_format(dialog, "gif")
        answers.append(QMessageBox.StandardButton.Yes)
        dialog.accept()

    save_many(refuse, choose_gif)
    app.click("Зберегти всі як")
    assert exported(app) == []
    assert seen == [str(folder), 0]
    assert "a.webp" in questions[0] and "a_b.gif" in questions[0]
    assert "a.webp" not in questions[1] and "a_b.gif" in questions[1]
    assert sorted(path.name for path in folder.iterdir()) == ["a.gif", "a.webp", "a_b.gif"]

    app.click("Зібрати всі")  # звичайне місце й формати не змінилися
    assert exported(app) == ["a_b_min.gif", "a_min.webp"]
    assert app.workspace.project == project


def test_mass_saving_needs_an_existing_folder(app, save_many, monkeypatch, tmp_path):
    app.add_ready_animation()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    for text in ("", "відносна", str(tmp_path / "немає")):
        save_many(lambda d, text=text: d._folder.setText(text), lambda d: d.accept())
        app.click("Зберегти всі як")
        assert not app.exporter.is_running
    assert len(warnings) == 3

    save_many(lambda d: d._folder.setText(f'"{tmp_path}"'), lambda d: d.accept())
    app.click("Зберегти всі як")  # шлях із Провідника буває в лапках
    exported(app)
    assert (tmp_path / "hero.webp").exists() and len(warnings) == 3


def test_mass_saving_to_other_formats(app, save_many, monkeypatch, tmp_path):
    app.add_ready_animation("a")
    app.workspace.update_background(color="#FF0000")
    app.workspace.duplicate_animation("b")
    app.workspace.set_export_scale(3)
    colors, asked = [QColor("#112233"), QColor()], []

    def choose(initial, parent, title):
        asked.append(initial.name())
        return colors.pop()

    monkeypatch.setattr(QColorDialog, "getColor", choose)

    def save(key):
        save_many(
            lambda d: d._folder.setText(str(tmp_path)),
            lambda d: pick_format(d, key),
            lambda d: sizes.append(d._size.text()),
            lambda d: d.accept(),
        )
        app.click("Зберегти всі як")
        exported(app)

    sizes = []
    save("mp4")
    assert asked == []  # заливка закриває кадр, тож колір тла не потрібен
    app.workspace.update_background(color="")
    for path in tmp_path.glob("*.mp4"):
        path.unlink()
    save("mp4")  # колір не вибрали
    assert asked == ["#ffffff"] and not list(tmp_path.glob("*.mp4"))
    save("mp4")
    assert sorted(path.name for path in tmp_path.glob("*.mp4")) == ["a.mp4", "b.mp4"]

    save("sticker")
    assert sorted(path.name for path in tmp_path.glob("*.webm")) == ["a.webm", "b.webm"]
    assert sum("@Stickers" in message for message in app.messages) == 1
    assert sizes == ["повний, збільшення ×3"] * 3 + ["за вимогами Telegram"]


def test_only_selected_animations_are_saved_elsewhere(app, save_many, tmp_path):
    app.add_ready_animation("a")
    app.workspace.duplicate_animation("b")
    app.workspace.select_animation(app.id_of("a"))
    save_many(lambda d: d._folder.setText(str(tmp_path)), lambda d: d.accept())
    app.window.findChild(AnimationsPanel)._save_selected()
    exported(app)
    assert [path.name for path in tmp_path.glob("*.webp")] == ["a.webp"]


def test_mass_export_waits_for_animations_and_for_the_running_export(app):
    buttons = app.window.findChild(MassExport).findChildren(QPushButton)
    assert [button.isEnabled() for button in buttons] == [False, False]
    app.add_ready_animation()
    assert [button.isEnabled() for button in buttons] == [True, True]
    app.click("Зібрати всі")
    assert [button.isEnabled() for button in buttons] == [False, False]
    exported(app)
    assert [button.isEnabled() for button in buttons] == [True, True]


def shown_size(app):
    """Розмір майбутнього файлу, показаний біля поля збільшення (без оформлення)."""
    return re.sub("<[^>]*>", "", app.window.findChild(ExportBar)._size_hint.text())


def test_minimal_size_is_shown_exported_and_remembered(app, game):
    game("hero_canvas", 4, size=(60, 100), color=(0, 0, 0, 0))
    app.add_ready_animation()
    wait_until(lambda: any(app.player.frames))

    def shown():
        return {(f.width(), f.height()) for f in app.player.frames if f}

    assert shown() == {(60, 100)}
    assert shown_size(app) == "60×100"
    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["hero.webp"]

    box = app.window.findChild(ExportBar).findChild(QCheckBox)
    box.click()
    wait_until(lambda: shown() == {(8, 8)})
    assert shown_size(app) == "8×8"
    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["hero.webp", "hero_min.webp"]
    app.click("Зібрати всі")
    assert exported(app) == ["hero.webp", "hero_min.webp"]

    app.workspace.undo()  # скасовує правку, а не вид експорту
    assert box.isChecked()
    assert app.workspace.save()
    assert app.repository.load().session.trimming == Trimming(True)


def test_export_scale_is_typed_shown_and_remembered(app):
    app.add_ready_animation()
    app.workspace.update_animation(single_frame=True)  # без програвання розмір теж оновлюється
    wait_until(lambda: any(app.player.frames))
    assert shown_size(app) == "8×8"
    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["hero_frame0.webp"]

    field = app.window.findChild(ExportBar)._scale
    field.selectAll()
    QTest.keyClicks(field, "12")
    assert app.workspace.session.export_scale == 1  # набране наполовину не застосовується
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert shown_size(app) == "8×8 → 96×96"
    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["hero_frame0.webp", "hero_frame0_x12.webp"]
    app.click("Зібрати всі")
    assert exported(app) == ["hero_frame0.webp", "hero_frame0_x12.webp", "hero_x12.webp"]
    with Image.open(app.data_dir / "export" / "hero_x12.webp") as image:
        assert image.size == (96, 96)

    app.workspace.undo()  # скасовує правку, а не вид експорту
    assert field.value() == 12
    assert app.workspace.save()
    assert app.repository.load().session.export_scale == 12


def test_shown_size_follows_the_animation_and_warns_about_the_limit(app, monkeypatch):
    assert shown_size(app) == ""  # анімації ще немає
    app.add_ready_animation()
    wait_until(lambda: shown_size(app) == "8×8")

    monkeypatch.setattr("vivid_animator.core.exporting._MAX_ENLARGED_PIXELS", 8 * 8 * 4 * 25)
    app.workspace.set_export_scale(5)
    assert shown_size(app) == "8×8 → 40×40"
    app.workspace.set_export_scale(6)
    assert shown_size(app) == "48×48 завелике, можна до ×5"
    app.workspace.update_animation(single_frame=True)  # один кадр можна збільшити сильніше
    wait_until(lambda: shown_size(app) == "8×8 → 48×48")

    app.workspace.add_animation("порожня")
    wait_until(lambda: shown_size(app) == "")


# --- Правила версії гри ---


def rules_dialog(app):
    workspace = app.workspace
    return VersionRulesDialog(None, workspace.project, workspace.version, workspace.catalog)


def preview_rows(dialog):
    dialog._update_preview()
    items = [dialog._files.topLevelItem(i) for i in range(dialog._files.topLevelItemCount())]
    return [tuple(item.text(column) for column in range(3)) for item in items]


def test_rules_dialog_keeps_every_rule(app):
    naming = FileNaming("_ ()~", True, FramePosition.ANYWHERE, 1, True, True, ("png", "tga"))
    app.workspace.set_version_rules([app.workspace.version.id], naming, Alignment.TOP_LEFT)
    wait_until(lambda: app.workspace.catalog)
    dialog = rules_dialog(app)
    assert (dialog.naming(), dialog.alignment()) == (naming, Alignment.TOP_LEFT)
    dialog._extensions.setText(" .PNG, *.webp png")
    assert dialog.naming().extensions == ("png", "webp")
    dialog._reset.click()
    assert (dialog.naming(), dialog.alignment()) == (FileNaming(), Alignment.BOTTOM)
    dialog._separators["_"].setChecked(False)
    dialog._other_separators.setText("(")  # половина пари
    assert dialog.naming().separators == "("


def test_rules_dialog_shows_the_effect_on_real_files(app, game):
    app.add_ready_animation()
    game("bat-fly", [1, 2, 4])
    for path in game.root.glob("bat*"):
        path.rename(path.with_name(path.name.replace("_", "-")))
    game("hero_B", 1, folder="copy")
    (game.root / "background.png").touch()
    app.workspace.rescan()
    wait_until(lambda: not app.workspace.is_scanning)

    dialog = rules_dialog(app)
    assert preview_rows(dialog) == [
        ("⚠️ Не розпізнано: 1", "", ""),
        ("bat-fly-", "1–4, бракує 1", "bat-fly-01.png"),
        ("hero_B", "0–3", dialog._files.topLevelItem(2).text(2)),
        ("hero_J", "0–3", "hero_J_00.png"),
    ]
    assert "Не розпізнано: 1" in dialog._summary.text()
    assert "Той самий шар і кадр у різних файлів: 1" in dialog._summary.text()
    assert "втратять" not in dialog._summary.text()

    dialog._separators["_"].setChecked(False)
    dialog._separators["-"].setChecked(True)
    dialog._unnumbered.setChecked(True)
    assert [row[0] for row in preview_rows(dialog)] == [
        "background",
        "bat-fly",
        "hero_B_",
        "hero_J_",
    ]
    assert "втратять шарів: 2 (hero_B, hero_J)" in dialog._summary.text()

    dialog._sample.setText("bat-fly-07")
    dialog._update_preview()
    assert dialog._sample_result.text() == "→ шар «bat-fly», кадр 7"
    dialog._extensions.clear()
    assert preview_rows(dialog) == [] and not dialog._ok.isEnabled()


def test_changed_rules_apply_to_files_preview_and_similar_versions(app, game, monkeypatch):
    game("bat-fly", [1, 2], size=(2, 2))
    for path in game.root.glob("bat*"):
        path.rename(path.with_name(path.name.replace("_", "-")))
    workspace = app.workspace
    first = workspace.version.id
    workspace.add_version("Друга", str(game.root))
    workspace.add_version("Третя", str(game.root))
    third = workspace.version.id
    workspace.set_version_rules([third], FileNaming(first_frame=5), Alignment.TOP)
    workspace.select_version(first)
    wait_until(lambda: workspace.catalog and not workspace.is_scanning)

    def edit(dialog):
        dialog._separators["-"].setChecked(True)
        dialog._first_frame.setValue(1)
        return True

    monkeypatch.setattr(VersionRulesDialog, "exec", edit)
    app.click("Назви файлів")
    changed = [v.naming == FileNaming("_-", first_frame=1) for v in workspace.project.versions]
    assert changed == [True, True, False]
    app.add_ready_animation("bat", "bat-fly")
    assert app.layers() == [["bat-fly"]]
    assert workspace.animation.frames_count == 2
    wait_until(lambda: len(app.player.frames) == 2 and all(app.player.frames))

    workspace.add_version("Четверта", str(game.root))
    assert workspace.version.naming == FileNaming("_-", first_frame=1)


def test_file_number_that_is_not_a_frame_does_not_hang_the_program(app, game):
    game("hero_photo", [20240101])
    app.add_ready_animation()
    assert app.workspace.animation.frames_count == MAX_FRAMES
    assert any("Анімацію обмежено" in message for message in app.messages)


# --- Скасування дій ---


def game_root(app):
    return app.data_dir / "game"


def copy_background_to(app, animation_id):
    app.workspace.copy_background()
    app.workspace.paste_background([animation_id])


def own_settings(workspace, path, **overrides):
    layer = workspace.animation.objects[path.object].layers[path.layer]
    workspace.replace_layer(path, replace(layer, overrides=overrides))


def linked(workspace):
    return [styled.ref for styled in styled_nodes(workspace.project)]


def undoable_actions(app):
    """Кожна дія, що змінює проєкт, з її очікуваною назвою в меню."""
    workspace = app.workspace
    first = workspace.project.versions[0].id

    def folder(*path):
        return Location(workspace.session.profile, path)

    return [
        ("Нова анімація", lambda: workspace.add_animation("a")),
        ("Новий об'єкт", lambda: workspace.add_object(SpriteObject("hero", "hero*"))),
        ("Пошук шарів", lambda: app.find_layers()),
        ("Зміна об'єкта", lambda: workspace.replace_object(0, SpriteObject("x", "hero*"))),
        ("Новий об'єкт", lambda: workspace.add_object(SpriteObject("hero", "hero*"))),
        ("Пошук шарів", lambda: app.find_layers()),
        ("Видимість", lambda: workspace.set_node_enabled(NodePath(0, 1), False)),
        ("Переміщення", lambda: workspace.move_layer(NodePath(0, 1), 0, 0)),
        ("Налаштування шару", lambda: own_settings(workspace, NodePath(0, 0), opacity=5)),
        ("Скидання налаштувань шару", lambda: workspace.clear_overrides(NodePath(0, 0))),
        ("Новий стиль", lambda: workspace.set_style(Style("s", "Тіні", {"opacity": 60}, ("_B",)))),
        ("Стиль шару", lambda: workspace.apply_style([NodePath(0, 0)], "s")),
        ("Зміна стилю", lambda: workspace.set_style(Style("s", "Тіні", {"opacity": 40}, ("_B",)))),
        ("Виправлення за стилем", lambda: workspace.restore_styles(linked(workspace))),
        (
            "Стиль шарів",
            lambda: workspace.apply_style([NodePath(0, 0), NodePath(0, 1)], None),
        ),
        ("Стиль об'єкта", lambda: workspace.apply_style([NodePath(0)], "s")),
        (
            "Пов'язування зі стилем",
            lambda: workspace.link_nodes(layers_to_link(workspace.project, "s"), "s"),
        ),
        ("Видалення стилю", lambda: workspace.delete_style("s")),
        ("Відокремлення шару", lambda: workspace.detach_layer(NodePath(0, 0), 2)),
        ("Переміщення", lambda: workspace.move_object(2, 0)),
        ("Видалення", lambda: workspace.remove_node(NodePath(0, 0))),
        ("Тривалість кадру", lambda: workspace.update_animation(duration_ms=55)),
        ("Формат експорту", lambda: workspace.update_animation(export_format="gif")),
        ("Нова версія гри", lambda: workspace.add_version("Друга", str(app.data_dir))),
        ("Версія анімації", lambda: workspace.select_version(first)),
        ("Зміна версії гри", lambda: workspace.update_version(name="Т")),
        ("Видалення версії гри", lambda: workspace.delete_version()),
        ("Папка фонів", lambda: workspace.update_version(backgrounds_path=str(game_root(app)))),
        ("Новий фон", lambda: workspace.add_background_files([game_root(app) / "hero_B_01.png"])),
        (
            "Новий об'єкт",
            lambda: workspace.add_object(SpriteObject("j", "hero_J*"), background=True),
        ),
        ("Пошук шарів фону", lambda: app.find_layers(background=True)),
        ("Видимість", lambda: workspace.set_node_enabled(NodePath(1), False, background=True)),
        (
            "Відокремлення шару",
            lambda: workspace.detach_layer(NodePath(1, 0), 0, background=True),
        ),
        ("Переміщення", lambda: workspace.move_object(0, 2, background=True)),
        ("Видалення", lambda: workspace.remove_node(NodePath(1, 0), background=True)),
        ("Заливка фону", lambda: workspace.update_background(color="#112233")),
        ("Масштаб фону", lambda: workspace.update_background(scale=50)),
        ("Показ фону", lambda: workspace.update_background(enabled=False)),
        ("Дублювання анімації", lambda: workspace.duplicate_animation("b")),
        ("Положення фону", lambda: workspace.update_background(offset_x=7)),
        ("Вставлення фону", lambda: copy_background_to(app, app.id_of("a"))),
        ("Перейменування анімації", lambda: workspace.rename_animation("c")),
        ("Нова папка", lambda: workspace.add_folder(folder("П"))),
        ("Перенесення", lambda: workspace.move_items(Items((app.id_of("c"),)), folder("П"))),
        ("Перейменування папки", lambda: workspace.rename_folder(folder("П"), "Р")),
        ("Нова анімація", lambda: workspace.add_animation("x.y", folder("Р"))),
        ("Розкладання за назвою", lambda: workspace.distribute_by_name(".", None)),
        ("Видалення папок", lambda: workspace.delete_items(Items(folders=(folder("Р"),)))),
        ("Новий теґ", lambda: workspace.add_tags(["т"])),
        ("Нові теґи", lambda: workspace.add_tags(["у", "ф"])),
        ("Перейменування теґу", lambda: workspace.rename_tag("т", "т2")),
        ("Теґи анімацій", lambda: workspace.change_tags([app.id_of("a")], ["т2", "н"], [])),
        ("Нова папка теґів", lambda: workspace.add_tag_group("П", ["ф"])),
        ("Перейменування папки теґів", lambda: workspace.rename_tag_group("П", "Р")),
        ("Порядок теґів", lambda: workspace.move_tags(["у"], "Р", 0)),
        ("Нова папка теґів", lambda: workspace.add_tag_group("С")),
        ("Порядок теґів", lambda: workspace.move_tag_groups(["С"], 0)),
        ("Видалення папки теґів", lambda: workspace.delete_tags([], ["С"])),
        ("Видалення теґів", lambda: workspace.delete_tags(["т2"], ["Р"])),
        ("Новий профіль", lambda: workspace.add_profile("Другий")),
        ("Перейменування профілю", lambda: workspace.rename_profile("Третій")),
        (
            "Назви файлів гри",
            lambda: workspace.set_version_rules(
                [workspace.version.id], FileNaming("-"), Alignment.CENTER
            ),
        ),
        ("Словник підписів", lambda: workspace.set_naming_rules({"_J": "куртка"})),
        ("Правила сортування", lambda: workspace.set_sorting_rules((SortingRule("_J"),))),
        ("Видалення профілю", lambda: workspace.delete_profile()),
        ("Видалення анімацій", lambda: app.select_and_delete("a")),
    ]


def test_every_action_is_one_undo_step(app):
    workspace = app.workspace
    history = []
    for label, action in undoable_actions(app):
        before = workspace.project
        action()
        assert workspace.undo_label == label
        assert workspace.project != before, label
        history.append((label, before, workspace.project))

    for label, before, _ in reversed(history):
        assert workspace.undo_label == label
        workspace.undo()
        assert workspace.project == before, label
        assert workspace.redo_label == label
        app.check_consistent()

    for label, _, after in history:
        workspace.redo()
        assert workspace.project == after, label
        app.check_consistent()
    assert workspace.redo_label is None


# --- Папки ---

NAMES = ("А.Сайомі.Відпочинок", "А.Сайомі.Дім.Сон", "А.Сайомі.Дім.Їжа", "Б.Ліс", "Окрема")


def folder(*path, profile="Дефолтний"):
    return Location(profile, path)


def test_distribute_dialog_shows_result_before_applying(app, monkeypatch):
    app.add_animations(*NAMES)
    shown = {}

    def accept(dialog):
        shown["summary"] = dialog._summary.text()
        dialog._separator.setText("")
        shown["ok without separator"] = dialog._ok.isEnabled()
        dialog._separator.setText(".")
        shown["ok"] = dialog._ok.isEnabled()
        return True

    monkeypatch.setattr(DistributeDialog, "exec", accept)
    app.click("Розкласти за назвою")

    assert "розкладено: 4, нових папок: 4." in shown["summary"]
    assert "не зміняться" in shown["summary"]
    assert (shown["ok without separator"], shown["ok"]) == (False, True)
    assert app.names() == sorted(NAMES)
    assert app.rows() == ["📁 А  (3)", "  📁 Сайомі  (3)", "📁 Б  (1)", "  Ліс", "Окрема"]


def test_list_is_sorted_by_ukrainian_alphabet_and_numbers(app):
    app.add_animations("Дія.10", "дія.2", "Ящик", "Їжа", "Дім", "Докі", "Зима", "Ґава", "Гора")
    expected = ["Гора", "Ґава", "Дім", "дія.2", "Дія.10", "Докі", "Зима", "Їжа", "Ящик"]
    assert app.rows() == expected


def test_distribute_dialog_limits_depth_and_can_change_it_later(app, monkeypatch):
    app.add_animations("А.Дія", "А.Дія.1", "А.Дія.2", "А.Дім.Сон.Ніч")
    names = app.names()

    def distribute(depth):
        def accept(dialog):
            dialog._depth.setValue(depth)
            summaries.append(dialog._summary.text())
            return dialog._ok.isEnabled()

        monkeypatch.setattr(DistributeDialog, "exec", accept)
        app.click("Розкласти за назвою")

    summaries = []
    distribute(0)
    app.animations._items[folder("А", "Дія")].setExpanded(True)
    assert app.rows() == [
        "📁 А  (4)",
        "  📁 Дім  (1)",
        "  📁 Дія  (3)",
        "    Дія",  # головна – перша в папці
        "    1",
        "    2",
    ]
    distribute(1)
    assert app.rows() == ["📁 А  (4)", "  Дім.Сон.Ніч", "  Дія", "  Дія.1", "  Дія.2"]
    assert "Зникне глибших папок: 3." in summaries[-1]
    assert "не зміняться" in summaries[-1]
    assert app.names() == names


def test_distribute_dialog_warns_about_changed_file_names(app, monkeypatch):
    app.add_animations("А.Б", "в-г")
    app.workspace.distribute_by_name(".", None)
    dialog = DistributeDialog(app.window, app.workspace.project, "Дефолтний")
    dialog._separator.setText("-")
    assert "в-г → в.г" in dialog._summary.text()


def test_expanded_folders_are_remembered(app):
    app.add_animations(*NAMES)
    app.workspace.distribute_by_name(".", None)
    app.animations._items[folder("Б")].setExpanded(False)
    app.animations._items[folder("А", "Сайомі")].setExpanded(True)
    expected = ["📁 А  (3)", "  📁 Сайомі  (3)", "    📁 Дім  (2)", "    Відпочинок"]
    assert app.rows() == [*expected, "📁 Б  (1)", "Окрема"]

    app.workspace.rename_folder(folder("А"), "Я")
    assert app.rows()[-5:-1] == ["📁 Я  (3)", *expected[1:]]
    app.workspace.undo()
    assert app.rows() == [*expected, "📁 Б  (1)", "Окрема"]

    app.workspace.save()
    assert app.repository.load().session.expanded == {
        folder(),
        folder("А"),
        folder("А", "Сайомі"),
    }


def test_opened_animation_is_revealed_but_its_folder_can_be_collapsed(app):
    app.add_animations(*NAMES)
    app.workspace.distribute_by_name(".", None)
    app.workspace.select_animation(app.id_of("Сон"))
    assert "      Сон" in app.rows()

    app.animations._items[folder("А")].setExpanded(False)
    app.workspace.update_animation(duration_ms=50)
    app.workspace.add_folder(folder("В"))  # перебудовує дерево
    assert app.workspace.animation.name == "Сон"
    assert app.rows() == ["📁 А  (3)", "📁 Б  (1)", "  Ліс", "📁 В  (0)", "Окрема"]


def test_search_finds_by_name_and_folder_without_changing_state(app):
    app.add_animations(*NAMES)
    app.workspace.distribute_by_name(".", None)
    before = app.rows()
    search = app.window.findChild(QLineEdit, "search")

    search.setText("сайомі їжа")
    assert app.rows() == ["📁 А  (1)", "  📁 Сайомі  (1)", "    📁 Дім  (1)", "      Їжа"]
    app.animations._items[folder("А")].setExpanded(False)
    search.setText("немає такого")
    assert app.rows() == []
    search.clear()
    assert app.rows() == before


def test_new_items_are_visible_even_during_search(app, answer):
    app.add_animations("Сон", "Їжа")
    search = app.window.findChild(QLineEdit, "search")
    search.setText("сон")
    app.workspace.select_animation(app.id_of("Сон"))

    app.workspace.update_animation(duration_ms=50)
    assert search.text() == "сон"  # звичайна правка пошук не скидає
    answer("Ліс")
    app.click("Нова")
    assert (app.workspace.animation.name, search.text()) == ("Ліс", "")
    assert app.animations.single_selected() == app.id_of("Ліс")

    search.setText("сон")
    assert app.workspace.animation.name == "Ліс"  # пошук не закриває відкриту
    answer("Дім")
    app.click("📁 Папка")
    assert app.animations.single_selected() == folder("Дім")


def test_renaming_folder_to_the_same_name_is_not_a_step(app):
    app.workspace.add_folder(folder("Дім"))
    app.workspace.rename_folder(folder("Дім"), " Дім ")
    assert app.workspace.undo_label == "Нова папка"


def test_several_rows_are_moved_and_deleted_together(app):
    app.add_animations(*NAMES)
    app.workspace.distribute_by_name(".", None)
    app.workspace.select_animation(app.id_of("Окрема"))
    app.animations.select([app.id_of("Ліс"), app.id_of("Окрема")])
    app.workspace.update_animation(duration_ms=50)  # правка відкритої не скидає вибір
    selected = app.animations.selected_items()
    assert set(selected.animations) == {app.id_of("Ліс"), app.id_of("Окрема")}

    app.animations.items_dropped.emit(selected, folder("А", "Сайомі"))
    assert app.names() == sorted([*NAMES[:3], "А.Сайомі.Ліс", "А.Сайомі.Окрема"])
    app.animations.select([folder("А", "Сайомі", "Дім"), app.id_of("Ліс")])
    app.click("❌ Видалити", within=AnimationsPanel)
    assert app.names() == ["А.Сайомі.Відпочинок", "А.Сайомі.Окрема"]
    app.workspace.undo()
    assert len(app.names()) == 5


def test_new_items_appear_in_selected_folder(app, answer):
    answer("Дім")
    app.click("📁 Папка")
    answer("Сон")
    app.click("Нова")
    assert app.workspace.animation.location == folder("Дім")
    answer("Їжа")
    app.click("Нова")  # вибрано анімацію – нова з'являється поруч
    assert app.names() == ["Дім.Їжа", "Дім.Сон"]

    app.animations.select([folder("Дім")])
    assert app.workspace.animation is None
    answer("Оселя")
    app.click("Перейменувати")
    assert app.animations.single_selected() == folder("Оселя")
    assert app.names() == ["Оселя.Їжа", "Оселя.Сон"]


def test_move_dialog_offers_other_profiles_but_not_the_folder_itself(app, monkeypatch):
    app.add_animations(*NAMES)
    app.workspace.distribute_by_name(".", None)
    app.workspace.add_profile("Інший")
    app.workspace.select_profile("Дефолтний")
    app.animations.select([folder("А", "Сайомі")])
    offered = []

    def accept(dialog):
        offered.extend(dialog._rows)
        dialog._rows[folder(profile="Інший")].setSelected(True)
        return True

    monkeypatch.setattr(MoveDialog, "exec", accept)
    app.click("Перенести")
    assert set(offered) == {folder(), folder("А"), folder("Б"), folder(profile="Інший")}
    assert app.rows() == ["📁 А  (0)", "📁 Б  (1)", "  Ліс", "Окрема"]
    app.workspace.select_profile("Інший")
    assert app.rows()[0] == "📁 Сайомі  (3)"


def test_folder_is_exported_with_full_names(app):
    app.add_ready_animation("А.Дім.Сон")
    app.workspace.duplicate_animation("А.Ліс")
    app.workspace.duplicate_animation("Б")
    app.workspace.distribute_by_name(".", None)
    app.animations.select([folder("А")])
    app.window.findChild(AnimationsPanel)._export_selected()
    wait_until(lambda: not app.exporter.is_running)
    files = sorted(p.name for p in (app.data_dir / "export").iterdir())
    assert files == ["А.Дім.Сон.webp", "А.Ліс.webp"]


# --- Теґи та всі профілі ---


def add_scattered_animations(app):
    """Сайомі є в обох профілях, але лише в одному – як папка верхнього рівня."""
    app.add_animations("Сайомі.Сон", "Аой.Сайомі.Танець", "Аой.Ліс")
    app.workspace.add_profile("Інший")
    app.add_animations("Гурт.Сайомі", "Гурт.Аой", "Безіменна")
    app.workspace.distribute_by_name(".", None)
    app.workspace.select_profile("Дефолтний")


def choose_tags(app, *tags):
    """Клацає теґи в меню, не закриваючи його. Повертає рядки меню."""
    tag_filter = app.window.findChild(TagFilter)
    tag_filter._menu.popup(app.window.mapToGlobal(QPoint(0, 0)))
    checklist = tag_filter._list
    for tag in tags:
        place = checklist.visualItemRect(checklist.tag_rows[tag]).center()
        QTest.mouseClick(checklist.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert tag_filter._menu.isVisible()
    checked = [tag for tag in checklist.tag_rows if checklist.state(tag) == Qt.CheckState.Checked]
    assert set(checked) == tag_filter.tags
    tag_filter._menu.close()
    return tree_texts(checklist)


def tree_texts(tree):
    rows = []
    for item in (tree.topLevelItem(i) for i in range(tree.topLevelItemCount())):
        rows += [item.text(0), *(f"  {item.child(i).text(0)}" for i in range(item.childCount()))]
    return rows


def test_tag_shows_animations_from_all_profiles_in_one_place(app):
    add_scattered_animations(app)
    before = app.rows()
    app.workspace.add_tags(["Сайомі", "Аой"])

    assert choose_tags(app, "Сайомі") == ["Сайомі  (3)", "Аой  (3)"]
    assert app.rows() == [
        "👤 Дефолтний  (2)",
        "  📁 Аой  (1)",
        "    📁 Сайомі  (1)",
        "      Танець",
        "  📁 Сайомі  (1)",
        "    Сон",
        "👤 Інший  (1)",
        "  📁 Гурт  (1)",
        "    Сайомі",
    ]
    app.animations.select([app.id_of("Сайомі")])  # відкривається з іншого профілю
    assert app.workspace.animation.name == "Сайомі"
    assert app.workspace.session.profile == "Інший"
    assert len(app.rows()) == 9

    choose_tags(app, "Аой")  # обидва теґи разом
    assert app.rows()[-1].strip() == "Танець"
    assert app.workspace.animation.name == "Сайомі"  # фільтр не закриває відкриту
    tag_filter = app.window.findChild(TagFilter)
    assert tag_filter._button.text() == "🏷️ Сайомі + Аой"
    tag_filter._any.setChecked(True)  # досить одного з двох
    assert app.rows()[0] == "👤 Дефолтний  (3)"
    assert tag_filter._button.text() == "🏷️ Сайомі або Аой"

    app.workspace.delete_tags(["Аой"])  # видалений теґ більше не фільтрує
    assert tag_filter.tags == {"Сайомі"}
    tag_filter._reset_button.click()
    app.workspace.select_profile("Дефолтний")
    assert app.rows()[: len(before)] == before


def test_new_animation_is_visible_despite_tag_filter(app, answer):
    add_scattered_animations(app)
    app.workspace.add_tags(["Аой"])
    choose_tags(app, "Аой")
    app.animations.select([folder("Гурт", profile="Інший")])
    answer("Нова")
    app.click("➕ Нова")
    assert app.workspace.animation.location == folder("Гурт", profile="Інший")
    assert "    Нова" in app.rows() or "  Нова" in app.rows()


def test_all_profiles_in_one_tree(app, answer):
    add_scattered_animations(app)
    everywhere = app.window.findChild(QCheckBox, "everywhere")
    everywhere.setChecked(True)
    assert [row for row in app.rows() if row[0] != " "] == ["👤 Дефолтний  (3)", "👤 Інший  (3)"]
    assert "  📁 Сайомі  (1)" in app.rows()

    app.animations.select([folder(profile="Інший")])
    assert app.workspace.session.profile == "Інший"
    assert not app.animations.selected_items()  # профіль не можна перенести чи видалити як папку
    answer("Другий")
    app.click("Перейменувати", within=AnimationsPanel)
    assert app.workspace.project.profiles == ("Дефолтний", "Другий")

    app.animations.select([folder("Сайомі")])
    app.animations.items_dropped.emit(
        app.animations.selected_items(), folder("Гурт", profile="Другий")
    )
    assert "Гурт.Сайомі.Сон" in app.names()

    app.window.findChild(AnimationsPanel)._profiles.setCurrentText("Другий")
    assert not everywhere.isChecked()
    assert app.rows()[0].startswith("📁 Гурт")


def test_search_covers_all_profiles(app):
    add_scattered_animations(app)
    everywhere = app.window.findChild(QCheckBox, "everywhere")
    search = app.window.findChild(QLineEdit, "search")
    before = app.rows()

    search.setText("аой")
    assert [row for row in app.rows() if row[0] != " "] == ["👤 Дефолтний  (2)", "👤 Інший  (1)"]
    assert (everywhere.isChecked(), everywhere.isEnabled()) == (True, False)
    search.clear()
    assert app.rows() == before
    assert (everywhere.isChecked(), everywhere.isEnabled()) == (False, True)

    search.setText("аой")
    app.window.findChild(AnimationsPanel)._profiles.setCurrentText("Інший")
    assert search.text() == ""  # вибрано профіль – видно лише його
    assert app.rows()[0].startswith("📁 Гурт")


def test_only_found_animations_are_deleted_and_exported(app, monkeypatch):
    app.add_animations("Дім.Сон", "Дім.Їжа", "Дім.Сад.Сон", "Ліс")
    app.workspace.distribute_by_name(".", None)
    app.window.findChild(QLineEdit, "search").setText("сон")
    app.animations.select([folder("Дім")])
    exported = []
    monkeypatch.setattr(app.exporter, "start", lambda project, ids, **_: exported.extend(ids))
    app.window.findChild(AnimationsPanel)._export_selected()
    names = {app.workspace.project.full_name(app.workspace.project.animations[i]) for i in exported}
    assert names == {"Дім.Сон", "Дім.Сад.Сон"}

    app.click("❌ Видалити", within=AnimationsPanel)
    assert app.names() == ["Дім.Їжа", "Ліс"]


def test_assigning_tags_to_several_animations(app, monkeypatch):
    app.add_animations("Аой.Сон", "Ліс", "Поле")
    app.workspace.add_tags(["Аой", "Природа"])
    app.workspace.change_tags([app.id_of("Ліс")], ["Природа"], [])
    states = []

    def accept(dialog):
        tags = dialog._list
        states.append({tag: tags.state(tag).name for tag in tags.tag_rows})
        tags.itemClicked.emit(tags.tag_rows["Аой"], 0)
        dialog._new.setText("Різне")
        dialog.accept()
        return True

    monkeypatch.setattr(AssignTagsDialog, "exec", accept)
    ids = [app.id_of("Аой.Сон"), app.id_of("Ліс")]
    app.animations.select(ids)
    app.window.findChild(AnimationsPanel)._assign_tags()

    assert states == [{"Аой": "PartiallyChecked", "Природа": "PartiallyChecked"}]
    project = app.workspace.project
    assert [project.tags_of(project.animations[id]) for id in ids] == [
        ("Аой", "Різне"),
        ("Аой", "Природа", "Різне"),
    ]
    assert project.tags == ("Аой", "Природа", "Різне")


def test_tag_from_name_cannot_be_unchecked(app):
    app.add_animations("Аой.Сон")
    app.workspace.add_tags(["Аой"])
    dialog = AssignTagsDialog(app.window, app.workspace.project, [app.id_of("Аой.Сон")])
    row = dialog._list.tag_rows["Аой"]
    assert row.text(0) == "Аой  (з назви)"
    dialog._list.itemClicked.emit(row, 0)
    assert dialog._list.state("Аой") == Qt.CheckState.Checked
    dialog.accept()
    assert dialog.changes() == ([], [])


def test_tags_dialog_makes_tags_from_name_parts(app, answer):
    add_scattered_animations(app)
    dialog = TagsDialog(app.window, app.workspace)

    def rows(table):
        items = (table.topLevelItem(i) for i in range(table.topLevelItemCount()))
        return [[row.text(c) for c in range(table.columnCount())] for row in items]

    assert rows(dialog._parts) == [["Сайомі", "3", "2"], ["Аой", "3", "2"], ["Гурт", "2", "1"]]
    answer("зайвий")
    dialog.show()
    QTest.keyClick(dialog._search, Qt.Key.Key_Return)
    assert not app.workspace.project.tags

    dialog._parts.selectAll()
    dialog._search.setText("а")  # приховане пошуком не стає теґом
    dialog._convert_button.click()
    assert tree_texts(dialog._tags) == ["Сайомі  (3)", "Аой  (3)"]

    dialog._tags.select(["Аой"])
    answer("Аой-сан")
    dialog._rename_button.click()
    assert tree_texts(dialog._tags) == ["Сайомі  (3)", "Аой-сан  (3)"]
    dialog._tags.select(["Сайомі"])
    dialog._delete_button.click()
    assert app.workspace.project.tags == ("Аой-сан",)


def test_tags_are_organized_into_folders(app, answer):
    app.workspace.add_tags("абвг")
    dialog = TagsDialog(app.window, app.workspace)
    dialog._tags.select(["б", "г"])
    answer("Люди")
    app.click("Нова папка", within=TagsDialog)
    app.workspace.add_tag_group("Місця")
    dialog._refresh()
    dialog._tags.select(groups=["Місця"])
    answer("Дім")
    app.click("Новий теґ", within=TagsDialog)  # потрапляє у вибрану папку
    expected = ["📁 Люди", "  б  (0)", "  г  (0)", "📁 Місця", "  Дім  (0)", "а  (0)", "в  (0)"]
    assert tree_texts(dialog._tags) == expected
    assert choose_tags(app) == expected  # у фільтрі порядок той самий

    dialog._tags.group_rows["Люди"].setExpanded(False)
    dialog._tags.tags_moved.emit(["а"], "Люди", 1)
    dialog._tags.groups_moved.emit(["Місця"], 0)
    assert app.workspace.project.tags == ("Дім", "б", "а", "г", "в")
    assert not dialog._tags.group_rows["Люди"].isExpanded()

    dialog._tags.select(["в"], ["Люди"])
    dialog._delete_button.click()
    assert tree_texts(dialog._tags) == ["📁 Місця", "  Дім  (0)", "б  (0)", "а  (0)", "г  (0)"]
    app.workspace.undo()
    assert app.workspace.project.tags == ("Дім", "б", "а", "г", "в")


TAG_GROUPS = (TagGroup("П", ("а", "б")), TagGroup("Р"), TagGroup("", ("в", "г")))


@pytest.mark.parametrize(
    ("target", "where", "tag_place", "group_index"),
    [
        (None, Where.EMPTY_SPACE, ("", 2), 2),
        (("П", None), Where.ON, ("П", 2), None),
        (("П", None), Where.ABOVE, None, 0),
        (("П", None), Where.BELOW, ("П", 0), 1),
        (("Р", None), Where.ABOVE, ("П", 2), 1),
        (("П", "б"), Where.ABOVE, ("П", 1), 1),
        (("П", "б"), Where.BELOW, ("П", 2), 1),
        (("", "в"), Where.ABOVE, ("", 0), 2),
        (("", "г"), Where.ON, ("", 2), 2),
    ],
)
def test_where_dragged_tags_and_folders_land(target, where, tag_place, group_index):
    assert tag_drop_place(TAG_GROUPS, target, where, target_expanded=True) == tag_place
    assert group_drop_index(TAG_GROUPS, target, where) == group_index


def test_undo_returns_to_the_place_of_the_edit(app):
    workspace = app.workspace
    workspace.add_animation("a")
    workspace.rename_animation("b")
    workspace.add_profile("Інший")
    workspace.select_profile("Дефолтний")

    workspace.undo()  # профіль зникає, вибір повертається до моменту перед його створенням
    assert (workspace.animation.name, workspace.session.profile) == ("b", "Дефолтний")
    workspace.undo()
    assert workspace.animation.name == "a"
    workspace.redo()
    assert workspace.animation.name == "b"


def test_navigation_and_empty_edits_do_not_affect_history(app):
    workspace = app.workspace
    workspace.add_animation("a")
    workspace.add_animation("b")
    workspace.undo()
    workspace.select_animation(app.id_of("a"))
    workspace.set_naming_rules({})  # OK у діалозі без жодної зміни
    assert (workspace.undo_label, workspace.redo_label) == ("Нова анімація", "Нова анімація")
    workspace.update_animation(duration_ms=70)
    assert workspace.redo_label is None


def test_quick_counter_changes_are_one_step(app, monkeypatch):
    now = 0.0
    monkeypatch.setattr("vivid_animator.core.history.time.monotonic", lambda: now)
    workspace = app.workspace
    workspace.add_animation("a")
    for value in (101, 102, 103):
        now += 0.5
        workspace.update_animation(duration_ms=value)
    now += 5
    workspace.update_animation(duration_ms=200)
    workspace.update_animation(frames_count=3)

    seen = []
    while workspace.undo_label != "Нова анімація":
        workspace.undo()
        seen.append((workspace.animation.duration_ms, workspace.animation.frames_count))
    assert seen == [(200, 1), (103, 1), (100, 1)]


def test_undone_state_is_saved(app):
    app.workspace.add_animation("a")
    app.workspace.save()
    app.workspace.undo()
    app.workspace.save()
    assert dict(app.repository.load().project.animations) == {}


def test_shortcuts_work_even_with_counter_focused(app):
    """Лічильник Qt перехоплює Ctrl+Z, навіть коли скасовувати в ньому нічого."""
    app.workspace.add_animation("a")
    (spin,) = (s for s in app.window.findChildren(CounterBox) if s.suffix() == " мс")
    app.window.activateWindow()
    spin.setFocus()
    wait_until(lambda: app.window.isActiveWindow() and spin.hasFocus())
    QTest.keyClick(spin, Qt.Key.Key_Up)
    assert app.workspace.animation.duration_ms == 101

    control, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    QTest.keyClick(spin, Qt.Key.Key_Z, control)
    assert (app.workspace.animation.duration_ms, spin.value()) == (100, 100)
    QTest.keyClick(spin, Qt.Key.Key_Y, control)
    assert (app.workspace.animation.duration_ms, spin.value()) == (101, 101)
    QTest.keyClick(spin, Qt.Key.Key_Z, control)
    QTest.keyClick(spin, Qt.Key.Key_Z, control | shift)
    assert app.workspace.animation.duration_ms == 101

    spin.selectAll()
    QTest.keyClicks(spin, "77")  # ще не застосовано – Ctrl+Z стосується тексту в полі
    QTest.keyClick(spin, Qt.Key.Key_Z, control)
    assert app.workspace.animation.duration_ms == 101
    assert app.workspace.undo_label == "Тривалість кадру"


def test_menu_names_the_action(app):
    menu = app.window.findChild(EditMenu)
    app.workspace.add_animation("a")
    undo, redo = menu.actions()
    assert (undo.text(), undo.isEnabled()) == ("Скасувати: Нова анімація", True)
    assert (redo.text(), redo.isEnabled()) == ("Повернути", False)
    undo.trigger()
    assert redo.text() == "Повернути: Нова анімація"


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


def test_scan_of_another_version_does_not_cancel_layer_search(app, tmp_path, monkeypatch):
    """Пошук шарів чекає на свою папку, хоч би яка дочиталася раніше."""
    other = tmp_path / "other"
    other.mkdir()
    workspace = app.workspace
    first = workspace.version.id
    wait_until(lambda: workspace.catalog)
    release = {str(other): threading.Event(), workspace.version.path: threading.Event()}
    scan = workspace.catalogs.scan

    def slow_scan(path, *rest):
        release[path].wait(5)
        return scan(path, *rest)

    monkeypatch.setattr(workspace.catalogs, "scan", slow_scan)
    workspace.add_animation("hero")
    workspace.add_object(SpriteObject("hero", "hero*"))
    workspace.add_version("Інша", str(other))  # почалося читання іншої папки
    workspace.select_version(first)
    workspace.find_layers()
    release[str(other)].set()
    wait_until(lambda: any("Проіндексовано файлів: 0" in message for message in app.messages))
    release[workspace.version.path].set()
    wait_until(lambda: app.layers() == [["hero_B", "hero_J"]])


# --- Власні налаштування шарів ---


@pytest.fixture
def layer_dialog(monkeypatch):
    """Вікно налаштувань шару: дію `edit` виконує користувач, потім натискає OK."""

    class Shown:
        edit, dialog = None, None

        def exec(self, dialog):
            self.dialog = dialog
            self.edit(dialog._form)
            dialog.accept()
            return dialog.result()

    shown = Shown()
    monkeypatch.setattr(LayerDialog, "exec", lambda dialog: shown.exec(dialog))
    return shown


def test_layer_has_its_own_settings(app, layer_dialog):
    """Подвійне клацання по шару змінює лише цей шар, а не весь об'єкт."""
    app.add_ready_animation()
    workspace = app.workspace
    hero = workspace.animation.objects[0]
    workspace.replace_object(0, replace(hero, settings=LayerSettings(opacity=60, offset_y=2)))

    def move_right(form):
        assert form.settings() == LayerSettings(opacity=60, offset_y=2)  # успадковане видно
        form._fields["offset_x"].editor.setValue(5)

    layer_dialog.edit = move_right
    row = app.tree.visualItemRect(app.tree.topLevelItem(0).child(1)).center()
    for click in (QTest.mouseClick, QTest.mouseDClick):
        click(app.tree.viewport(), Qt.MouseButton.LeftButton, pos=row)
    wait_until(lambda: workspace.undo_label == "Налаштування шару")
    first, second = workspace.animation.objects[0].layers
    assert (first.overrides, second.overrides) == ({}, {"offset_x": 5})
    assert workspace.animation.objects[0].settings == LayerSettings(opacity=60, offset_y=2)
    assert "власні: зсув X 5" in app.tree_rows()[0][1]

    # Власне значення важливіше за нове значення об'єкта, решта змінюється разом з ним.
    hero = workspace.animation.objects[0]
    workspace.replace_object(0, replace(hero, settings=LayerSettings(opacity=30, offset_x=-9)))
    hero = workspace.animation.objects[0]
    assert hero.layers[1].effective_settings(hero.settings) == LayerSettings(opacity=30, offset_x=5)


def test_layer_settings_return_to_inherited(app, layer_dialog):
    app.add_ready_animation()
    workspace = app.workspace
    own_settings(workspace, NodePath(0, 0), offset_x=5, opacity=10, mirrored=True)
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(0))

    def reset_one(form):
        assert form._fields["offset_x"].label.font().bold()
        assert not form._fields["offset_y"].label.font().bold()
        form._resets["offset_x"].click()
        assert not form._resets["offset_x"].isEnabled()

    layer_dialog.edit = reset_one
    app.click("Редагувати")
    layer = workspace.animation.objects[0].layers[0]
    assert layer.overrides == {"opacity": 10, "mirrored": True}

    layer_dialog.edit = lambda form: form.reset_all()
    app.click("Редагувати")
    assert workspace.animation.objects[0].layers[0].overrides == {}

    # Значення, встановлене навмисно, лишається власним, навіть якщо в об'єкта таке саме.
    def set_same(form):
        form._fields["opacity"].editor.setValue(50)
        form._fields["opacity"].editor.setValue(100)

    layer_dialog.edit = set_same
    app.click("Редагувати")
    assert workspace.animation.objects[0].layers[0].overrides == {"opacity": 100}


def test_moved_layer_keeps_look_and_selection(app):
    app.add_ready_animation(pattern="hero_B")
    workspace = app.workspace
    workspace.replace_object(
        0, replace(workspace.animation.objects[0], settings=LayerSettings(opacity=40))
    )
    workspace.add_object(SpriteObject("інший", "hero_J"))
    app.find_layers()
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(0))
    workspace.move_layer(NodePath(0, 0), 1, 0)
    assert workspace.animation.objects[1].layers[0].overrides == {"opacity": 40}
    assert app.tree.selected_path() == NodePath(1, 0)


def test_layer_menu(app):
    app.add_ready_animation()
    workspace = app.workspace

    def available(path):
        entries = [entry for entry in app.tree.menu_entries(path) if entry.enabled]
        return [entry.text.partition(" ")[2] for entry in entries]

    assert available(NodePath(0)) == [
        "Налаштування об'єкта…",
        "Стиль об'єкта",
        "Надати стиль кожному шару",
    ]
    assert available(NodePath(0, 0)) == ["Налаштування шару…", "Стиль", "Налаштування об'єкта…"]
    own_settings(workspace, NodePath(0, 0), opacity=5)
    choose(app.tree.menu_entries(NodePath(0, 0)), "Успадкувати все")
    assert workspace.animation.objects[0].layers[0].overrides == {}


# --- Стилі ---


def choose(entries, *texts):
    """Вибирає пункт меню; кілька текстів – шлях крізь підменю."""
    (entry,) = (entry for entry in entries if texts[0] in entry.text)
    if texts[1:]:
        choose(entry.children, *texts[1:])
    else:
        entry.action()


def style_values(app):
    return [
        layer.effective_settings(obj.settings).opacity
        for obj in app.workspace.animation.objects
        for layer in obj.layers
    ]


def test_style_is_chosen_in_menu_and_deviation_is_shown_and_fixed(app):
    app.add_ready_animation()
    workspace, tree = app.workspace, app.tree
    workspace.set_style(Style("s", "Тіні", {"opacity": 60}))
    panel = app.tabs.widget(0)

    choose(tree.menu_entries(NodePath(0, 0)), "Стиль", "Тіні")
    assert style_values(app) == [60, 100]
    assert app.tree_rows()[0][0] == "hero_B   🎨 Тіні"
    assert not panel._warning.isVisible()

    # Змінений стиль нічого не перезаписує, лише повідомляє про розбіжність.
    workspace.set_style(Style("s", "Тіні", {"opacity": 45}))
    assert style_values(app) == [60, 100]
    assert app.tree_rows()[0][0].endswith("🎨 Тіні   ⚠️ не за стилем: прозорість 60 % → 45 %")
    assert panel._warning.isVisible() and panel._warning.text().endswith(": 1")
    app.click("Виправити")
    assert style_values(app) == [45, 100]
    assert not panel._warning.isVisible()

    # Розбіжність з'являється і тоді, коли змінили сам шар; виправити можна й з меню.
    own_settings(workspace, NodePath(0, 0), opacity=10)
    choose(tree.menu_entries(NodePath(0, 0)), "Виправити за стилем «Тіні»")
    assert style_values(app) == [45, 100]
    choose(tree.menu_entries(NodePath(0)), "Надати стиль кожному шару", "Тіні")
    assert style_values(app) == [45, 45]
    own_settings(workspace, NodePath(0, 1), opacity=10)
    choose(tree.menu_entries(NodePath(0)), "Надати стиль кожному шару", "Без стилю")
    assert style_values(app) == [100, 10]  # від об'єкта та змінене вручну
    assert linked(workspace) == []
    workspace.undo()
    assert style_values(app) == [45, 10]


def test_styles_of_background_layers(app):
    app.add_ready_animation()
    workspace = app.workspace
    workspace.update_version(backgrounds_path=str(game_root(app)))
    workspace.add_background_files([game_root(app) / "hero_B_01.png"])
    workspace.set_style(Style("s", "Далекий план", {"opacity": 30}, ("_B",)))
    assert len(layers_to_link(workspace.project, "s")) == 2  # шар анімації та її фону
    workspace.link_nodes(layers_to_link(workspace.project, "s"), "s")
    app.tabs.setCurrentIndex(1)
    app.click("Виправити")
    assert workspace.animation.background.objects[0].layers[0].overrides == {"opacity": 30}
    assert style_values(app) == [100, 100]  # шар самої анімації лишився як був


def test_style_in_layer_settings(app, layer_dialog):
    app.add_ready_animation()
    workspace = app.workspace
    workspace.set_style(Style("s", "Тіні", {"opacity": 60, "mirrored": True}))
    app.tree.setCurrentItem(app.tree.topLevelItem(0).child(0))

    def choose_style(form):
        dialog = layer_dialog.dialog
        dialog._style._choice.setCurrentIndex(1)
        dialog._style._choice.activated.emit(1)
        assert dialog._style._warning.isHidden()
        form._fields["opacity"].editor.setValue(50)
        assert dialog._style._warning.text().endswith("прозорість 50 % → 60 %")
        assert not dialog._style._warning.isHidden()

    layer_dialog.edit = choose_style
    app.click("Редагувати")
    layer = workspace.animation.objects[0].layers[0]
    assert (layer.style_id, layer.overrides) == ("s", {"opacity": 50, "mirrored": True})

    layer_dialog.edit = lambda form: layer_dialog.dialog._style._restore.click()
    app.click("Редагувати")
    layer = workspace.animation.objects[0].layers[0]
    assert layer.overrides == {"opacity": 60, "mirrored": True}

    def remove_style(form):
        form._fields["opacity"].editor.setValue(50)
        layer_dialog.dialog._style._choice.setCurrentIndex(0)
        layer_dialog.dialog._style._choice.activated.emit(0)
        assert form._fields["mirrored"].value() is False
        assert layer_dialog.dialog._style._warning.isHidden()

    layer_dialog.edit = remove_style
    app.click("Редагувати")
    layer = workspace.animation.objects[0].layers[0]
    assert (layer.style_id, layer.overrides) == (None, {"opacity": 50})


def test_object_style_is_chosen_followed_and_fixed(app, game):
    app.add_ready_animation()
    workspace, tree = app.workspace, app.tree
    workspace.set_style(Style("g", "Привид", {"opacity": 50}))
    workspace.set_style(Style("s", "Тіні", {"opacity": 60}))
    choose(tree.menu_entries(NodePath(0, 1)), "Стиль", "Тіні")
    choose(tree.menu_entries(NodePath(0)), "Стиль об'єкта", "Привид")
    assert style_values(app) == [50, 60]
    (menu,) = (entry for entry in tree.menu_entries(NodePath(0)) if "Стиль об" in entry.text)
    assert [entry.text for entry in menu.children if entry.checked] == ["Привид"]
    assert tree.topLevelItem(0).text(0).endswith("   🎨 Привид")

    # Новий шар успадковує стиль об'єкта, хоч у стилю й немає суфіксів.
    game("hero_X", 4)
    app.find_layers()
    assert sorted(style_values(app)) == [50, 50, 60]

    workspace.set_style(Style("g", "Привид", {"opacity": 40}))
    title = tree.topLevelItem(0).text(0)
    assert title.endswith("🎨 Привид   ⚠️ не за стилем: прозорість 50 % → 40 %")
    assert tree.topLevelItem(0).toolTip(0) == title
    panel = app.tabs.widget(0)
    assert panel._warning.text().endswith(": 1")
    assert panel._warning.toolTip().startswith("📦 ")
    app.click("Виправити")
    assert sorted(style_values(app)) == [40, 40, 60]

    choose(tree.menu_entries(NodePath(0)), "Стиль об'єкта", "Без стилю")
    assert sorted(style_values(app)) == [60, 100, 100]


def test_style_in_object_settings(app, monkeypatch):
    app.add_ready_animation()
    workspace = app.workspace
    workspace.set_style(Style("g", "Привид", {"opacity": 50, "frame_range": "0-1"}))

    def edit(steps, background=False):
        def fill(dialog):
            steps(dialog)
            return True

        monkeypatch.setattr(SpriteObjectDialog, "exec", fill)
        app.click("Редагувати")
        obj = workspace.animation.objects[0]
        return obj.style_id, obj.settings

    def pick(dialog, index):
        dialog._style._choice.setCurrentIndex(index)
        dialog._style._choice.activated.emit(index)

    def choose_and_change(dialog):
        pick(dialog, 1)
        assert dialog._settings._fields["opacity"].value() == 50
        assert dialog._style._warning.isHidden()
        dialog._settings._fields["opacity"].editor.setValue(45)
        assert "прозорість 45 % → 50 %" in dialog._style._warning.text()

    app.tree.setCurrentItem(app.tree.topLevelItem(0))
    assert edit(choose_and_change) == ("g", LayerSettings(opacity=45, frame_range="0-1"))
    assert edit(lambda dialog: dialog._style._restore.click())[1].opacity == 50
    assert edit(lambda dialog: pick(dialog, 0)) == (None, LayerSettings())


def test_removed_style_resets_values_that_the_form_does_not_show(app):
    """У фону немає полів для кадрів, але стиль міг їх задати."""
    style = Style("g", "Привид", {"opacity": 50, "frame_range": "0-1"})
    settings = LayerSettings(**style.settings)
    obj = SpriteObject("o", "o", settings=settings, style_id="g")
    dialog = SpriteObjectDialog(app.window, obj, [style], background=True)
    assert dialog._style._warning.isHidden()
    dialog._style._choice.setCurrentIndex(0)
    dialog._style._choice.activated.emit(0)
    assert dialog.result_object() == SpriteObject("o", "o")


def test_objects_in_styles_dialog(app, styles_dialog):
    app.add_ready_animation()
    workspace, dialog = app.workspace, styles_dialog
    workspace.set_style(Style("g", "Привид", {"opacity": 50}))
    workspace.apply_style([NodePath(0)], "g")
    dialog._refresh()
    assert "(1)" in dialog._summary.text()
    dialog.answer(settings={"opacity": 40})
    dialog.press("Змінити")
    ((name, change, marked),) = dialog.layer_rows()
    assert (name[:2], change, marked) == ("📦 ", "прозорість 50 % → 40 %", True)
    dialog.press("Виправити позначені (1)")
    assert style_values(app) == [40, 40]
    dialog.press("Видалити")
    assert style_values(app) == [40, 40] and linked(workspace) == []


def test_found_layers_get_style_by_suffix(app, game):
    app.workspace.set_style(Style("s", "Тіні", {"opacity": 60}, ("_S",)))
    game("hero_S", 4)
    app.add_ready_animation()
    assert dict(zip(app.layers()[0], style_values(app), strict=True)) == {
        "hero_B": 100, "hero_J": 100, "hero_S": 60,
    }  # fmt: skip
    app.workspace.clear_overrides(NodePath(0, app.layers()[0].index("hero_S")))
    app.find_layers()
    assert style_values(app) == [100, 100, 100]  # відомий шар пошук не змінює


@pytest.fixture
def styles_dialog(app, monkeypatch):
    dialog = StylesDialog(app.window, app.workspace, PreviewService(app.runner, ImageCache()))

    def set_answer(**changes):
        def fill(asked):
            asked.result_style = lambda: replace(asked._style, **changes)
            return True

        monkeypatch.setattr(StyleDialog, "exec", fill)

    def press(text):
        (button,) = (b for b in dialog.findChildren(QPushButton) if text in b.text())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    dialog.answer, dialog.press = set_answer, press
    dialog.layer_rows = lambda: [
        (row.text(1), row.text(2), row.checkState(0) == Qt.CheckState.Checked)
        for row in map(dialog._nodes.topLevelItem, range(dialog._nodes.topLevelItemCount()))
    ]
    dialog.show()
    return dialog


def test_changed_style_offers_to_fix_only_layers_that_followed_it(app, styles_dialog):
    app.add_ready_animation()
    workspace, dialog = app.workspace, styles_dialog
    workspace.duplicate_animation("друга")

    dialog.answer(name="Тіні", settings={"opacity": 60}, suffixes=("_B", "_J"))
    dialog.press("Новий стиль")
    dialog.press("Пов'язати за суфіксом (4)")
    assert style_values(app) == [100, 100]  # пов'язування нічого не перезаписує
    assert [row[1:] for row in dialog.layer_rows()] == [("прозорість 100 % → 60 %", False)] * 4
    dialog.press("Позначити всі")
    dialog.press("Виправити позначені (4)")
    assert "Усе пов'язане зі стилем (4)" in dialog._summary.text()

    # Один шар навмисно інший: після зміни стилю його не позначено, а решту – так.
    own_settings(workspace, NodePath(0, 1), opacity=80)
    dialog._refresh()
    dialog.answer(settings={"opacity": 45})
    dialog.press("Змінити")
    changed = "прозорість 60 % → 45 %"
    assert sorted(dialog.layer_rows()) == [
        ("hero_B", changed, True),
        ("hero_B", changed, True),
        ("hero_J", changed, True),
        ("hero_J", "прозорість 80 % → 45 %", False),
    ]

    # Знята позначка не повертається після виправлення решти.
    dialog._nodes.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    dialog.press("Виправити позначені (2)")
    assert sorted(row[1:] for row in dialog.layer_rows()) == [
        (changed, False),
        ("прозорість 80 % → 45 %", False),
    ]
    dialog.press("Видалити")
    assert workspace.project.styles == () and linked(workspace) == []
    assert not dialog._link_button.isEnabled() and dialog.layer_rows() == []


def test_double_click_in_styles_dialog_opens_animation(app, styles_dialog):
    app.add_ready_animation()
    app.workspace.set_style(Style("s", "Тіні", {"opacity": 60}))
    app.workspace.link_nodes([NodeRef(app.id_of("hero"), NodePath(0, 0))], "s")
    app.workspace.select_animation(None)
    styles_dialog._refresh()
    styles_dialog._nodes.itemDoubleClicked.emit(styles_dialog._nodes.topLevelItem(0), 0)
    assert app.workspace.animation.name == "hero"


def test_style_dialog_validates_and_keeps_only_marked_settings(app, monkeypatch):
    warnings = []
    monkeypatch.setattr(helpers.QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    dialog = StyleDialog(app.window, Style("s", "", {"opacity": 100}), taken=["Тіні"])
    form = dialog._form
    dialog.accept()
    dialog._name.setText("тіні")
    dialog.accept()
    dialog._name.setText(" Світло ")
    form._included["opacity"].setChecked(False)
    dialog.accept()
    form._included["frame_range"].setChecked(True)
    form._fields["frame_range"].editor.setText("5-3")
    dialog.accept()
    assert [text.split()[0] for text in warnings] == ["Вкажіть", "Стиль", "Позначте", "Діапазон"]

    form._included["frame_range"].setChecked(False)
    form._included["mirrored"].setChecked(True)
    dialog._suffixes.setText("_S, , _shadow,_S")
    dialog.accept()
    assert dialog.result() and len(warnings) == 4
    # «Не відзеркалений» – теж вимога стилю.
    assert dialog.result_style() == Style("s", "Світло", {"mirrored": False}, ("_S", "_shadow"))


# --- Фон ---


@pytest.fixture
def backgrounds(app):
    """Папка фонів гри поруч зі спрайтами, більших за них."""
    folder = app.data_dir / "backgrounds"
    (folder / "Forest").mkdir(parents=True)
    Image.new("RGB", (40, 30), "#0000ff").save(folder / "Forest" / "sky_01.png")
    Image.new("RGBA", (40, 4), "#008000").save(folder / "Forest" / "grass_01.png")
    return folder


def shown_color(app, x, y):
    """Колір точки першого кадру прев'ю; порожній рядок – кадру ще немає."""
    frames = app.player.frames
    return frames[0].toImage().pixelColor(x, y).name() if frames and frames[0] else ""


def test_background_from_choosing_files_to_export(app, backgrounds, monkeypatch):
    app.add_ready_animation(pattern="hero_B")
    hero = app.workspace.animation.objects[0]
    settings = LayerSettings(offset_x=4, offset_y=4)
    app.workspace.replace_object(0, replace(hero, settings=settings))

    app.tabs.setCurrentIndex(1)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(backgrounds))
    app.click("Вказати")
    files = [str(backgrounds / "Forest" / f"{name}_01.png") for name in ("sky", "grass")]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: (files, ""))
    app.click("Файли…")
    wait_until(lambda: not app.workspace.is_scanning)

    assert app.tree_rows(app.background_tree) == [["Forest/sky_01"], ["Forest/grass_01"]]
    # Спрайт 8×8 зсунуто вниз і вправо; фон 40×30 видно лише за ним, а розмір той самий.
    wait_until(lambda: shown_color(app, 0, 0) == "#0000ff")
    assert app.player.frames[0].width() == 8
    assert (shown_color(app, 0, 7), shown_color(app, 7, 7)) == ("#008000", "#ff0000")
    assert app.tabs.tabText(1).endswith("(є)")

    app.click("Зібрати ПОТОЧНУ")
    assert exported(app) == ["hero.webp"]
    with Image.open(app.data_dir / "export" / "hero.webp") as image:
        assert image.size == (8, 8)
        assert image.convert("RGB").getpixel((0, 0)) == (0, 0, 255)

    QTest.mouseClick(find_box(app, "Показувати фон"), Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
    wait_until(lambda: app.player.frames[0].toImage().pixelColor(0, 0).alpha() == 0)
    assert app.tabs.tabText(1).endswith("(вимкнено)")


def find_box(app, text):
    (box,) = (box for box in app.window.findChildren(QCheckBox) if box.text() == text)
    return box


def test_background_layers_have_the_same_features(app, backgrounds):
    """Шаблони, правила сортування, вибір шару й порядок – як у звичайних шарів."""
    app.workspace.update_version(backgrounds_path=str(backgrounds))
    app.add_ready_animation()
    frames = app.workspace.animation.frames_count
    app.workspace.set_sorting_rules((SortingRule("sky_01"), SortingRule("grass_01")))
    app.workspace.add_object(SpriteObject("ліс", "forest/*"), background=True)
    app.tabs.setCurrentIndex(1)
    app.click("Знайти файли")
    wait_until(lambda: not app.workspace.is_scanning)
    assert app.tree_rows(app.background_tree) == [["Forest/sky_01", "Forest/grass_01"]]
    assert app.workspace.animation.frames_count == frames

    layer = app.background_tree.topLevelItem(0).child(0)
    app.background_tree.setCurrentItem(layer)
    app.workspace.update_animation(single_frame=True)
    app.workspace.set_node_enabled(NodePath(0), False)  # самі спрайти сховано
    wait_until(lambda: shown_color(app, 0, 0)[1:3] > "80")  # підсвічено червоним
    app.tabs.setCurrentIndex(0)  # вибір на закритій вкладці не підсвічується
    wait_until(lambda: shown_color(app, 0, 0) == "#0000ff")


def test_background_is_pasted_into_a_folder(app, backgrounds):
    workspace = app.workspace
    workspace.update_version(backgrounds_path=str(backgrounds))
    app.add_animations("А.1", "А.2", "Б")
    workspace.distribute_by_name(".", None)
    workspace.select_animation(app.id_of("Б"))
    workspace.update_background(color="#445566", scale=70)
    app.tabs.setCurrentIndex(1)
    app.click("Копіювати фон")

    folder_item = app.animations.topLevelItem(0)
    assert folder_item.childCount() == 2
    app.animations.setCurrentItem(folder_item)
    app.window.findChild(AnimationsPanel)._paste_background()
    colors = {a.name: a.background.color for a in workspace.project.animations.values()}
    assert colors == {"1": "#445566", "2": "#445566", "Б": "#445566"}

    workspace.select_animation(app.id_of("1"))
    workspace.update_background(color="#000000")  # копії незалежні
    assert workspace.project.animations[app.id_of("2")].background.color == "#445566"


def test_only_files_from_the_backgrounds_folder_are_accepted(app, backgrounds):
    app.workspace.add_animation("a")
    file = backgrounds / "Forest" / "sky_01.png"
    with pytest.raises(EditError, match="вкажіть папку"):
        app.workspace.add_background_files([file])
    app.workspace.update_version(backgrounds_path=str(backgrounds))
    with pytest.raises(EditError, match="з папки фонів"):
        app.workspace.add_background_files([app.data_dir / "інший.png"])
    with pytest.raises(EditError, match="не зображення"):
        app.workspace.add_background_files([backgrounds / "readme.txt"])
    assert app.workspace.animation.background.is_empty


def test_sprites_and_backgrounds_may_share_a_folder(app):
    """Одна папка читається двома способами, і читання не повторюється без кінця."""
    app.workspace.update_version(backgrounds_path=str(game_root(app)))
    app.add_ready_animation()
    wait_until(lambda: not app.workspace.is_scanning)
    app.messages.clear()
    QTest.qWait(50)
    assert app.messages == []
    assert app.workspace.catalog.frame_count("hero_b") == 4
    assert app.workspace.backgrounds.frame_count("hero_b_03") == 1


def test_filled_background_replaces_the_matte_question(app, save_dialog, monkeypatch):
    def unexpected(*args):
        raise AssertionError("тло вже є")

    monkeypatch.setattr(QColorDialog, "getColor", unexpected)
    app.add_ready_animation()
    app.workspace.update_background(color="#00ff00")
    save_dialog.path = app.data_dir / "відео.mp4"
    app.click("Зберегти як")
    wait_until(lambda: not app.exporter.is_running)
    assert save_dialog.path.exists()


def test_background_dialog_hides_frame_settings(app):
    dialog = SpriteObjectDialog(app.window, background=True)
    labels = {label.text() for label in dialog.findChildren(QLabel)}
    assert "Прозорість:" in labels and "Діапазон кадрів:" not in labels
    dialog._name.setText("ліс")
    dialog._pattern.setText("forest")
    dialog.accept()
    assert dialog.result_object() == SpriteObject("ліс", "forest")
