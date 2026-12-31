"""Куди й у якому форматі один раз зберегти кілька анімацій."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ...core.exporting import files_in_folder
from ...core.formats import EXPORTERS
from ...core.model import Project, Trimming
from ..helpers import confirm, dialog_buttons, make_button
from .save_animation import ask_matte

_NAMES_IN_QUESTION = 5


@dataclass(frozen=True)
class SaveChoice:
    """Відповідь у вікні; з неї ж воно починає наступного разу."""

    folder: str = ""
    export_format: str | None = None  # None – у кожної анімації свій
    matte: str = "#FFFFFF"


class SaveAnimationsDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        project: Project,
        animation_ids: Sequence[str],
        choice: SaveChoice,
        *,
        trimming: Trimming,
        scale: int,
    ):
        super().__init__(parent)
        self.setWindowTitle("Зберегти кілька анімацій")
        self.setMinimumWidth(520)
        self._project = project
        self._animation_ids = animation_ids
        self._matte = choice.matte
        self._size_text = _describe_size(trimming, scale)

        self._folder = QLineEdit(choice.folder)
        self._folder.setPlaceholderText("куди зберегти")
        folder_row = QHBoxLayout()
        folder_row.addWidget(self._folder)
        folder_row.addWidget(make_button("Огляд...", self._browse))

        self._format = QComboBox()
        self._format.addItem("Як задано в кожній анімації", None)
        for key, exporter in EXPORTERS.items():
            self._format.addItem(exporter.title, key)
        self._format.setCurrentIndex(max(0, self._format.findData(choice.export_format)))
        self._format.currentIndexChanged.connect(self._show_size)

        self._size = QLabel()
        self._size.setToolTip("Задається в головному вікні, біля кнопки «Зібрати ПОТОЧНУ»")

        form = QFormLayout()
        form.addRow("Анімацій:", QLabel(f"<b>{len(animation_ids)}</b>"))
        form.addRow("Папка:", folder_row)
        form.addRow("Тип файлів:", self._format)
        form.addRow("Розмір:", self._size)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(dialog_buttons(self))
        self._show_size()

    @property
    def choice(self) -> SaveChoice:
        # «Копіювати як шлях» у Windows додає лапки.
        folder = self._folder.text().strip().strip('"')
        return SaveChoice(folder, self._format.currentData(), self._matte)

    @property
    def files(self) -> dict[str, Path]:
        """Файл для кожної анімації за її id."""
        choice = self.choice
        return files_in_folder(
            Path(choice.folder), self._project, self._animation_ids, choice.export_format
        )

    def accept(self) -> None:
        # Після відмови на будь-якому кроці вікно лишається, щоб вибрати інше.
        folder = Path(self.choice.folder)
        if not folder.is_absolute() or not folder.is_dir():
            QMessageBox.warning(self, "Увага", "Оберіть папку, яка вже існує.")
            return
        existing = [path.name for path in self.files.values() if path.exists()]
        if existing and not confirm(self, _replace_question(folder, existing)):
            return
        if self._needs_matte():
            matte = ask_matte(self, self._matte)
            if matte is None:
                return
            self._matte = matte
        super().accept()

    def _needs_matte(self) -> bool:
        for id in self._animation_ids:
            animation = self._project.animations[id]
            exporter = EXPORTERS.get(self.choice.export_format or animation.export_format)
            if exporter and not exporter.transparent and not animation.background.is_opaque:
                return True
        return False

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Куди зберегти", self.choice.folder)
        if folder:
            self._folder.setText(folder)

    def _show_size(self) -> None:
        exporter = EXPORTERS.get(self._format.currentData())
        fixed = exporter is not None and exporter.max_side is None
        self._size.setText("за вимогами Telegram" if fixed else self._size_text)


def _describe_size(trimming: Trimming, scale: int) -> str:
    size = "мінімальний" if trimming.enabled else "повний"
    return f"{size}, збільшення ×{scale}" if scale > 1 else f"{size}, без збільшення"


def _replace_question(folder: Path, names: Sequence[str]) -> str:
    listed = "\n".join(names[:_NAMES_IN_QUESTION])
    rest = len(names) - _NAMES_IN_QUESTION
    if rest > 0:
        listed += f"\n… і ще {rest}"
    return f"У папці «{folder.name}» вже є такі файли ({len(names)}):\n\n{listed}\n\nЗамінити їх?"
