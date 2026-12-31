"""Ліва панель: профілі, дерево анімацій, глобальні дії."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QSignalBlocker, Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from ..core.edits import Items
from ..core.filtering import AnimationFilter
from ..core.model import Location
from ..services.export import ExportService
from ..services.preview import PreviewService
from ..services.workspace import Workspace
from .animation_tree import AnimationTree, NodeItem
from .dialogs.assign_tags import edit_tags
from .dialogs.dictionary import DictionaryDialog
from .dialogs.distribute import DistributeDialog
from .dialogs.move import MoveDialog
from .dialogs.sorting import SortingDialog
from .dialogs.styles import StylesDialog
from .dialogs.tags import TagsDialog
from .helpers import ask_text, confirm, make_button, showing_edit_errors
from .tag_filter import TagFilter


class AnimationsPanel(QWidget):
    def __init__(self, workspace: Workspace, exporter: ExportService, preview: PreviewService):
        super().__init__()
        self._preview = preview
        self._workspace = workspace
        self._exporter = exporter
        self._opened: str | None = None  # анімація, відкрита під час останнього оновлення
        self._browse_all = False  # показувати всі профілі, навіть коли нічого не шукають

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_animations_group(), 1)
        layout.addWidget(self._build_global_group())

        workspace.changed.connect(self.refresh)
        exporter.running_changed.connect(self._export_all.setDisabled)

    def _build_animations_group(self) -> QGroupBox:
        self._profiles = QComboBox()
        self._profiles.currentTextChanged.connect(self._select_profile)

        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Профіль:"))
        profile_row.addWidget(self._profiles, 1)
        for icon, action, tooltip in (
            ("➕", self._add_profile, "Новий профіль"),
            ("✏️", self._rename_profile, "Перейменувати профіль"),
            ("❌", self._delete_profile, "Видалити профіль"),
        ):
            button = make_button(icon, action, tooltip=tooltip)
            button.setMaximumWidth(36)  # місце потрібне назві профілю
            profile_row.addWidget(button)

        self._search = QLineEdit()
        self._search.setObjectName("search")
        self._search.setPlaceholderText("🔍 Пошук у всіх профілях: назва, папка, теґ")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._refresh_tree)

        self._tag_filter = TagFilter()
        self._tag_filter.changed.connect(self._refresh_tree)
        self._tag_filter.manage_requested.connect(self._manage_tags)
        self._everywhere = QCheckBox("Усі профілі")
        self._everywhere.setObjectName("everywhere")
        self._everywhere.toggled.connect(self._on_everywhere_toggled)
        filter_row = QHBoxLayout()
        filter_row.addWidget(self._tag_filter, 1)
        filter_row.addWidget(self._everywhere)

        self._tree = AnimationTree()
        self._tree.selection_changed.connect(self._on_selection_changed)
        self._tree.folder_toggled.connect(self._workspace.set_folder_expanded)
        self._tree.items_dropped.connect(self._move_to)
        self._tree.itemDoubleClicked.connect(self._on_double_clicked)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)

        self._duplicate_button = make_button("🔂 Дублювати", self._duplicate)
        self._rename_button = make_button("✏️ Перейменувати", self._rename)
        self._move_button = make_button(
            "🚚 Перенести", self._move, tooltip="Перемістити в іншу папку або профіль"
        )
        self._delete_button = make_button("❌ Видалити", self._delete)

        top_row = QHBoxLayout()
        top_row.addWidget(make_button("➕ Нова", self._add))
        top_row.addWidget(make_button("📁 Папка", self._add_folder, tooltip="Нова папка"))
        top_row.addWidget(self._duplicate_button)
        bottom_row = QHBoxLayout()
        for button in (self._rename_button, self._move_button, self._delete_button):
            bottom_row.addWidget(button)

        group = QGroupBox("Анімації")
        layout = QVBoxLayout(group)
        layout.addLayout(profile_row)
        layout.addWidget(self._search)
        layout.addLayout(filter_row)
        layout.addWidget(self._tree)
        layout.addLayout(top_row)
        layout.addLayout(bottom_row)
        return group

    def _build_global_group(self) -> QGroupBox:
        self._export_all = make_button(
            "Зібрати всі (поточний профіль)", self._start_export_all, color="#D81B60", padding=10
        )
        group = QGroupBox("Глобальні дії")
        layout = QVBoxLayout(group)
        layout.addWidget(make_button("🗂️ Розкласти за назвою", self._distribute, color="#607D8B"))
        layout.addWidget(make_button("📖 Словник підписів", self._edit_dictionary, color="#2196F3"))
        layout.addWidget(
            make_button("↕️ Правила сортування шарів", self._edit_sorting, color="#9C27B0")
        )
        layout.addWidget(make_button("🎨 Стилі", self._edit_styles, color="#009688"))
        layout.addWidget(QLabel("<hr>"))
        layout.addWidget(self._export_all)
        return group

    # --- Відображення ---

    def refresh(self) -> None:
        workspace = self._workspace
        profiles = list(workspace.project.profiles)
        with QSignalBlocker(self._profiles):
            if [self._profiles.itemText(i) for i in range(self._profiles.count())] != profiles:
                self._profiles.clear()
                self._profiles.addItems(profiles)
            self._profiles.setCurrentText(workspace.session.profile)

        self._tag_filter.refresh(workspace.project)  # видалені теґи більше не фільтрують
        opened, self._opened = self._opened, workspace.animation_id
        if (
            workspace.animation
            and workspace.animation_id != opened
            and not self._filter().matches(workspace.project, workspace.animation)
        ):
            self._reset_filter()  # щойно відкриту анімацію має бути видно
        self._refresh_tree()

    def _filter(self) -> AnimationFilter:
        tags = self._tag_filter
        return AnimationFilter(self._search.text().strip(), tags.tags, tags.any_tag)

    def _reset_filter(self) -> None:
        self._tag_filter.clear()
        with QSignalBlocker(self._search):
            self._search.clear()

    def _refresh_tree(self) -> None:
        self._tag_filter.refresh(self._workspace.project)
        shown = self._filter()
        everywhere = self._browse_all or bool(shown)  # пошук завжди в усіх профілях
        with QSignalBlocker(self._everywhere):
            self._everywhere.setChecked(everywhere)
        self._everywhere.setEnabled(not shown)
        self._tree.refresh(self._workspace, shown, all_profiles=everywhere)
        self._update_buttons()

    def _on_everywhere_toggled(self, on: bool) -> None:
        self._browse_all = on
        if on:
            current = Location(self._workspace.session.profile)
            self._workspace.set_folder_expanded(current, True)
        self._refresh_tree()

    def _select_profile(self, profile: str) -> None:
        """Користувач хоче бачити саме цей профіль."""
        self._browse_all = False
        self._reset_filter()
        self._workspace.select_profile(profile)

    def _update_buttons(self) -> None:
        items, single = self._tree.selected_items(), self._tree.single_selected()
        self._rename_button.setEnabled(single is not None)
        self._duplicate_button.setEnabled(isinstance(single, str))
        self._move_button.setEnabled(bool(items))
        self._delete_button.setEnabled(bool(items))

    def _on_selection_changed(self) -> None:
        self._update_buttons()
        single = self._tree.single_selected()
        # Коли вибрано кілька рядків, відкрита анімація не змінюється.
        if isinstance(single, str):
            self._workspace.select_animation(single)
        elif single is not None:
            self._workspace.select_profile(single.profile)
            self._workspace.select_animation(None)

    def _on_double_clicked(self, item: NodeItem) -> None:
        if isinstance(item.node, str):  # папку подвійне клацання розгортає
            QTimer.singleShot(0, self._rename)

    def _show_context_menu(self, position: QPoint) -> None:
        single, any_selected = self._tree.single_selected(), bool(self._tree.selected_items())
        animations = self._tree.selected_animations(self._workspace.project)
        menu = QMenu(self)
        for text, action, enabled in (
            ("➕ Нова анімація тут", self._add, True),
            ("📁 Нова папка тут", self._add_folder, True),
            (None, None, None),
            ("✏️ Перейменувати", self._rename, single is not None),
            ("🔂 Дублювати", self._duplicate, isinstance(single, str)),
            ("🚚 Перенести…", self._move, any_selected),
            ("🏷️ Теґи…", self._assign_tags, bool(animations)),
            (
                "🖼️ Вставити фон",
                self._paste_background,
                bool(animations) and self._workspace.copied_background is not None,
            ),
            (
                "🚀 Експортувати вибране",
                self._export_selected,
                bool(animations) and not self._exporter.is_running,
            ),
            (None, None, None),
            ("❌ Видалити", self._delete, any_selected),
        ):
            if text is None:
                menu.addSeparator()
            else:
                entry = menu.addAction(text)
                entry.setEnabled(enabled)
                entry.triggered.connect(lambda checked, action=action: action())
        menu.exec(self._tree.viewport().mapToGlobal(position))

    # --- Анімації та папки ---

    def _add(self) -> None:
        folder = self._tree.current_folder(self._workspace.project)
        name = ask_text(self, "Нова анімація", _where(folder, "Введіть назву"))
        if name:
            with showing_edit_errors(self):
                self._workspace.add_animation(name, folder)

    def _add_folder(self) -> None:
        parent = self._tree.current_folder(self._workspace.project)
        name = ask_text(self, "Нова папка", _where(parent, "Введіть назву папки"))
        if name:
            with showing_edit_errors(self):
                self._reset_filter()
                self._workspace.add_folder(parent.child(name))
                self._tree.select([parent.child(name)])

    def _duplicate(self) -> None:
        suggestion = f"{self._workspace.animation.name} (копія)"
        name = ask_text(self, "Дублювання", "Назва нової анімації:", suggestion)
        if name:
            with showing_edit_errors(self):
                self._workspace.duplicate_animation(name)

    def _rename(self) -> None:
        node = self._tree.single_selected()
        if node is None:
            return
        is_folder = isinstance(node, Location)
        if is_folder and not node.path:
            self._rename_profile()
            return
        current = node.name if is_folder else self._workspace.project.animations[node].name
        name = ask_text(self, "Перейменування", "Нова назва:", current)
        if not name:
            return
        with showing_edit_errors(self):
            if is_folder:
                self._workspace.rename_folder(node, name)
                self._tree.select([node.parent.child(name)])
            else:
                self._workspace.rename_animation(name)

    def _move(self) -> None:
        items = self._tree.selected_items()
        workspace = self._workspace
        dialog = MoveDialog(self, workspace.project, items, workspace.session.profile)
        if dialog.exec():
            self._move_to(items, dialog.target())

    def _move_to(self, items: Items, target: Location) -> None:
        with showing_edit_errors(self):
            self._workspace.move_items(items, target)

    def _delete(self) -> None:
        project = self._workspace.project
        items = self._tree.selected_items()
        everything = items.all_animations(project)
        visible = [id for id in self._tree.selected_animations(project) if id in everything]
        count = len(visible)
        single = self._tree.single_selected()
        if isinstance(single, str):
            question = f"Точно видалити '{project.full_name(project.animations[single])}'?"
        elif count < len(everything):
            items = Items(tuple(visible))
            question = f"Видалити знайдені анімації: {count}? Решта в цих папках лишиться."
        elif items.folders:
            question = f"Видалити папок: {len(items.folders)}, разом з анімаціями в них: {count}?"
        else:
            question = f"Видалити вибрані анімації: {count}?"
        if confirm(self, question):
            self._workspace.delete_items(items)

    def _distribute(self) -> None:
        workspace = self._workspace
        dialog = DistributeDialog(self, workspace.project, workspace.session.profile)
        if dialog.exec():
            with showing_edit_errors(self):
                workspace.distribute_by_name(dialog.separator, dialog.profile, dialog.max_depth)

    # --- Теґи ---

    def _assign_tags(self) -> None:
        workspace = self._workspace
        edit_tags(self, workspace, self._tree.selected_animations(workspace.project))

    def _paste_background(self) -> None:
        workspace = self._workspace
        workspace.paste_background(self._tree.selected_animations(workspace.project))

    def _manage_tags(self) -> None:
        TagsDialog(self, self._workspace).exec()

    # --- Профілі ---

    def _add_profile(self) -> None:
        name = ask_text(self, "Новий профіль", "Введіть назву профілю:")
        if name:
            with showing_edit_errors(self):
                self._workspace.add_profile(name)

    def _rename_profile(self) -> None:
        current = self._workspace.session.profile
        name = ask_text(self, "Перейменувати профіль", "Нова назва:", current)
        if name:
            with showing_edit_errors(self):
                self._workspace.rename_profile(name)

    def _delete_profile(self) -> None:
        name = self._workspace.session.profile
        with showing_edit_errors(self):
            if confirm(self, f"Видалити профіль '{name}' та ВСІ його анімації?"):
                self._workspace.delete_profile()

    # --- Глобальні дії ---

    def _edit_dictionary(self) -> None:
        dialog = DictionaryDialog(self, self._workspace.project.naming_rules)
        if dialog.exec():
            self._workspace.set_naming_rules(dialog.rules())

    def _edit_sorting(self) -> None:
        dialog = SortingDialog(self, self._workspace.project.sorting_rules)
        if dialog.exec():
            self._workspace.set_sorting_rules(dialog.rules())

    def _edit_styles(self) -> None:
        StylesDialog(self, self._workspace, self._preview).exec()

    # --- Експорт ---

    def _start_export_all(self) -> None:
        project = self._workspace.project
        everything = project.animations_in(Location(self._workspace.session.profile))
        self._start_export(everything)

    def _export_selected(self) -> None:
        project = self._workspace.project
        selected = self._tree.selected_animations(project)
        self._start_export(selected)

    def _start_export(self, animation_ids: list[str]) -> None:
        workspace = self._workspace
        self._exporter.start(
            workspace.project,
            animation_ids,
            allow_still=False,
            trimming=workspace.session.trimming,
            scale=workspace.session.export_scale,
        )


def _where(folder: Location, prompt: str) -> str:
    return f"{prompt} (папка «{' / '.join(folder.path)}»):" if folder.path else f"{prompt}:"
