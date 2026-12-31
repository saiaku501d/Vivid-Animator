"""Керування стилями: створення, зміна й виправлення об'єктів і шарів, що розходяться."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.edits import NodePath, new_id
from ...core.model import Layer, SpriteObject, Style
from ...core.rendering import Highlight
from ...core.styles import (
    NodeRef,
    StyledNode,
    layers_to_link,
    linked_nodes,
    styled_nodes,
    with_changed_style,
)
from ...services.preview import PreviewService
from ...services.workspace import Workspace
from ..dialog_preview import DialogPreview, attach_preview
from ..helpers import confirm, make_button, showing_edit_errors
from ..setting_text import describe_deviations, describe_settings, node_title
from .style import StyleDialog

_CHECKED, _UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


class StylesDialog(QDialog):
    """Кожна дія застосовується одразу і є окремим кроком Ctrl+Z."""

    def __init__(self, parent: QWidget, workspace: Workspace, preview: PreviewService):
        super().__init__(parent)
        self._preview = preview
        self.setWindowTitle("Стилі")
        self.resize(900, 640)
        self._workspace = workspace
        self._linked: list[StyledNode] = []
        # Позначені для виправлення. Після зміни стилю це ті, хто йому відповідав; решта
        # розходилася й раніше, можливо, навмисно, тож її позначає лише користувач.
        self._marked: set[NodeRef] = set()

        hint = QLabel(
            "Стиль – єдине місце, де записано затверджені значення для категорії шарів "
            "чи об'єктів. Його зміна сама нічого не перезаписує: усе, що розходиться зі "
            "стилем, з'являється нижче, а ви вирішуєте, що виправити."
        )
        hint.setWordWrap(True)
        buttons = QDialogButtonBox()
        buttons.addButton("Закрити", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._build_styles_group(), 2)
        layout.addWidget(self._build_nodes_group(), 3)
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self._refresh()

    def _build_styles_group(self) -> QGroupBox:
        self._styles = _table("Стиль", "Значення", "Суфікси", "Пов'язано", "Розходяться")
        self._styles.itemSelectionChanged.connect(self._show_nodes)
        self._styles.itemDoubleClicked.connect(self._edit)
        self._edit_button = make_button("✏️ Змінити", self._edit)
        self._delete_button = make_button("❌ Видалити", self._delete)
        self._link_button = make_button(
            "",
            self._link,
            tooltip="Пов'язує зі стилем наявні шари з його суфіксом, які ще не мають стилю.\n"
            "Їхні налаштування не змінюються: розбіжності з'являться в списку нижче.",
        )

        buttons = QHBoxLayout()
        buttons.addWidget(make_button("➕ Новий стиль", self._add))
        buttons.addWidget(self._edit_button)
        buttons.addWidget(self._delete_button)
        buttons.addWidget(self._link_button)
        group = QGroupBox("Стилі")
        layout = QVBoxLayout(group)
        layout.addWidget(self._styles)
        layout.addLayout(buttons)
        return group

    def _build_nodes_group(self) -> QGroupBox:
        self._nodes = _table("Анімація", "Об'єкт або шар", "Зараз → за стилем")
        self._nodes.itemChanged.connect(self._on_mark_changed)
        self._nodes.itemDoubleClicked.connect(self._open_animation)
        self._summary = QLabel()
        self._summary.setWordWrap(True)
        self._check_all = make_button("☑️ Позначити всі", self._toggle_all)
        self._restore_button = make_button("", self._restore, color="#4CAF50")

        buttons = QHBoxLayout()
        buttons.addWidget(self._check_all)
        buttons.addWidget(self._restore_button, 1)
        group = QGroupBox("Розходяться зі стилем")
        layout = QVBoxLayout(group)
        layout.addWidget(self._summary)
        layout.addWidget(self._nodes)
        layout.addLayout(buttons)
        return group

    # --- Відображення ---

    def _refresh(self, select: str | None = None) -> None:
        project = self._workspace.project
        selected = select or self._selected_id()
        self._linked = list(styled_nodes(project))
        with QSignalBlocker(self._styles):
            self._styles.clear()
            for style in project.styles:
                linked = [styled for styled in self._linked if styled.style.id == style.id]
                outdated = sum(bool(styled.deviations) for styled in linked)
                row = QTreeWidgetItem(
                    [
                        style.name,
                        describe_settings(style.settings),
                        ", ".join(style.suffixes),
                        str(len(linked)),
                        f"⚠️ {outdated}" if outdated else "",
                    ]
                )
                row.setData(0, Qt.ItemDataRole.UserRole, style.id)
                self._styles.addTopLevelItem(row)
                if style.id == selected or self._styles.currentItem() is None:
                    self._styles.setCurrentItem(row)
        self._show_nodes()

    def _show_nodes(self) -> None:
        project, style_id = self._workspace.project, self._selected_id()
        linked = [styled for styled in self._linked if styled.style.id == style_id]
        with QSignalBlocker(self._nodes):
            self._nodes.clear()
            for styled in linked:
                if styled.deviations:
                    animation = project.full_name(project.animations[styled.ref.animation_id])
                    where = " (фон)" if styled.ref.background else ""
                    row = QTreeWidgetItem(
                        [animation, node_title(styled.node) + where]
                        + [describe_deviations(styled.deviations)]
                    )
                    row.setData(0, Qt.ItemDataRole.UserRole, styled.ref)
                    marked = styled.ref in self._marked
                    row.setCheckState(0, _CHECKED if marked else _UNCHECKED)
                    self._nodes.addTopLevelItem(row)

        rows = self._nodes.topLevelItemCount()
        if style_id is None:
            self._summary.setText("Створіть перший стиль, напр. «Тіні» з прозорістю 60 %.")
        elif not linked:
            self._summary.setText(
                "Зі стилем ще нічого не пов'язано. Виберіть стиль у налаштуваннях об'єкта чи "
                "шару, у меню правої кнопки миші або вкажіть у стилі суфікси шарів."
            )
        elif not rows:
            self._summary.setText(f"✅ Усе пов'язане зі стилем ({len(linked)}) йому відповідає.")
        else:
            self._summary.setText(
                "Після зміни стилю позначено все, що йому відповідало; решта розходилася й "
                "раніше. Подвійне клацання по рядку відкриває анімацію за цим вікном."
            )
        to_link = len(layers_to_link(project, style_id)) if style_id else 0
        self._link_button.setText(f"🔗 Пов'язати за суфіксом ({to_link})")
        self._link_button.setEnabled(to_link > 0)
        self._edit_button.setEnabled(style_id is not None)
        self._delete_button.setEnabled(style_id is not None)
        self._update_buttons()

    def _update_buttons(self) -> None:
        rows, checked = _rows(self._nodes), len(self._checked())
        self._check_all.setText(
            "◻️ Зняти позначки" if rows and checked == len(rows) else "☑️ Позначити всі"
        )
        self._check_all.setEnabled(bool(rows))
        self._restore_button.setText(f"🎨 Виправити позначені ({checked})")
        self._restore_button.setEnabled(checked > 0)

    def _selected_id(self) -> str | None:
        item = self._styles.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def _checked(self) -> list[NodeRef]:
        return [
            row.data(0, Qt.ItemDataRole.UserRole)
            for row in _rows(self._nodes)
            if row.checkState(0) == _CHECKED
        ]

    # --- Дії ---

    @contextmanager
    def _editing(self, select: str | None = None) -> Iterator[None]:
        with showing_edit_errors(self):
            yield
        self._refresh(select)

    def _add(self) -> None:
        self._ask(Style(new_id(), "", {"opacity": 100}))

    def _edit(self) -> None:
        style = self._workspace.project.style(self._selected_id())
        if style:
            self._ask(style)

    def _ask(self, style: Style) -> None:
        others = [s.name for s in self._workspace.project.styles if s.id != style.id]
        dialog = StyleDialog(self, style, taken=others)
        if self._workspace.animation is not None:
            self._attach_preview(dialog)
        if not dialog.exec():
            return
        self._marked |= {
            styled.ref
            for styled in self._linked
            if styled.style.id == style.id and not styled.deviations
        }
        with self._editing(select=style.id):
            self._workspace.set_style(dialog.result_style())

    def _attach_preview(self, dialog: StyleDialog) -> None:
        """Вибрана анімація такою, якою стане після виправлення за стилем."""
        workspace = self._workspace
        project, animation_id = workspace.project, workspace.animation_id
        preview = DialogPreview(workspace, self._preview, "🔍 Підфарбувати пов'язане зі стилем")

        def show() -> None:
            style = dialog.result_style()
            refs = linked_nodes(project, style, animation_id)
            in_background = all(ref.background for ref in refs)
            keys = {
                layer.key.lower()
                for ref in refs
                if ref.background == in_background
                for layer in _layers_of(workspace.animation.objects_of(in_background), ref.path)
            }
            note = f"Анімація «{project.full_name(workspace.animation)}». "
            note += (
                "Вигляд після виправлення за стилем."
                if refs
                else "Зі стилем у ній ще нічого не пов'язано."
            )
            tinted = frozenset(keys) if preview.option.isChecked() else frozenset()
            preview.show_animation(
                with_changed_style(project, style, animation_id),
                Highlight(tinted, background=in_background),
                note,
            )

        attach_preview(dialog, preview, show)

    def _delete(self) -> None:
        style = self._workspace.project.style(self._selected_id())
        question = f"Видалити стиль «{style.name}»? Об'єкти й шари збережуть свій вигляд."
        if confirm(self, question):
            with self._editing():
                self._workspace.delete_style(style.id)

    def _link(self) -> None:
        style_id = self._selected_id()
        with self._editing():
            refs = layers_to_link(self._workspace.project, style_id)
            self._workspace.link_nodes(refs, style_id)

    def _restore(self) -> None:
        refs = self._checked()
        self._marked.difference_update(refs)
        with self._editing():
            self._workspace.restore_styles(refs)

    def _on_mark_changed(self, row: QTreeWidgetItem) -> None:
        ref = row.data(0, Qt.ItemDataRole.UserRole)
        if row.checkState(0) == _CHECKED:
            self._marked.add(ref)
        else:
            self._marked.discard(ref)
        self._update_buttons()

    def _toggle_all(self) -> None:
        rows = _rows(self._nodes)
        refs = {row.data(0, Qt.ItemDataRole.UserRole) for row in rows}
        if refs <= self._marked:
            self._marked -= refs
        else:
            self._marked |= refs
        self._show_nodes()

    def _open_animation(self, row: QTreeWidgetItem) -> None:
        self._workspace.select_animation(row.data(0, Qt.ItemDataRole.UserRole).animation_id)


def _layers_of(objects: Sequence[SpriteObject], path: NodePath) -> Sequence[Layer]:
    layers = objects[path.object].layers
    return layers if path.layer is None else (layers[path.layer],)


def _table(*headers: str) -> QTreeWidget:
    table = QTreeWidget()
    table.setRootIsDecorated(False)
    table.setUniformRowHeights(True)
    table.setHeaderLabels(headers)
    table.header().setStretchLastSection(False)
    table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    return table


def _rows(table: QTreeWidget) -> list[QTreeWidgetItem]:
    return [table.topLevelItem(i) for i in range(table.topLevelItemCount())]
