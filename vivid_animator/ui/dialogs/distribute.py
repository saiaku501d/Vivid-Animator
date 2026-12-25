"""Розкладання анімацій у папки за частинами назви, з попереднім переглядом."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.edits import EditError, distribute_by_name
from ...core.model import Project
from ..animation_tree import build_items
from ..helpers import dialog_buttons


class DistributeDialog(QDialog):
    def __init__(self, parent: QWidget, project: Project, profile: str):
        super().__init__(parent)
        self.setWindowTitle("Розкласти за назвою")
        self.resize(520, 600)
        self._project = project
        self._profile = profile

        self._separator = QLineEdit(project.name_separator)
        self._separator.textChanged.connect(self._update_preview)
        self._depth = QSpinBox()
        self._depth.setRange(0, 20)
        self._depth.setSpecialValueText("без обмежень")  # для 0
        self._depth.setSuffix(" рівн.")
        self._depth.valueChanged.connect(self._update_preview)
        self._scope = QComboBox()
        self._scope.addItems([f"Лише профіль «{profile}»", "Усі профілі"])
        self._scope.currentIndexChanged.connect(self._update_preview)

        self._summary = QLabel()
        self._summary.setWordWrap(True)
        self._preview = QTreeWidget()
        self._preview.setHeaderHidden(True)
        self._buttons = dialog_buttons(self)
        self._ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText("Розкласти")

        form = QFormLayout()
        form.addRow("Роздільник у назвах:", self._separator)
        form.addRow("Найбільша глибина папок:", self._depth)
        form.addRow("Де:", self._scope)
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Кожна частина назви, крім останньої, стане папкою. Якщо папок уже досить, "
            "решта частин лишиться в назві. Анімація, що називається як папка, буде першою "
            "в цій папці.\nЦе разова дія: папки потім можна змінювати як завгодно."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addWidget(self._summary)
        layout.addWidget(self._preview)
        layout.addWidget(self._buttons)
        self._update_preview()

    @property
    def separator(self) -> str:
        return self._separator.text()

    @property
    def profile(self) -> str | None:
        """None – усі профілі."""
        return self._profile if self._scope.currentIndex() == 0 else None

    @property
    def max_depth(self) -> int | None:
        """None – без обмежень."""
        return self._depth.value() or None

    def _update_preview(self) -> None:
        self._preview.clear()
        self._ok.setEnabled(False)
        try:
            result = distribute_by_name(self._project, self.separator, self.profile, self.max_depth)
        except EditError as error:
            self._summary.setText(f"⚠️ {error}")
            return

        before, after = self._project, result
        moved = [id for id, anim in after.animations.items() if anim != before.animations[id]]
        text = (
            f"Анімацій буде розкладено: {len(moved)}, "
            f"нових папок: {len(after.folders - before.folders)}."
        )
        removed = before.folders - after.folders
        if removed:
            text += f" Зникне глибших папок: {len(removed)}."
        renamed = [
            (before.full_name(before.animations[id]), after.full_name(after.animations[id]))
            for id in moved
        ]
        example = next(((old, new) for old, new in renamed if old != new), None)
        if example:
            text += f"\n⚠️ Зміняться імена файлів експорту, напр. {example[0]} → {example[1]}"
        elif moved:
            text += " Імена файлів експорту не зміняться."
        self._summary.setText(text)
        self._ok.setEnabled(bool(moved or removed))

        for profile in [self.profile] if self.profile else after.profiles:
            rows, _ = build_items(after, profile)
            parent = QTreeWidgetItem([f"👤 {profile}"])
            parent.addChildren(rows)
            self._preview.addTopLevelItem(parent)
            parent.setExpanded(True)
            for row in rows:
                row.setExpanded(True)
