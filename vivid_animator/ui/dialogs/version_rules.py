"""Правила версії гри: як читати назви файлів і вирівнювати шари. З переглядом на її файлах."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.catalog import SpriteCatalog, SpriteFile
from ...core.detection import lost_layers
from ...core.model import DEFAULT_NAMING, Alignment, FileNaming, FramePosition, GameVersion, Project
from ...core.naming import parser
from ..helpers import dialog_buttons, make_button, name_order

_PREVIEW_DELAY_MS = 150
_MAX_ROWS = 1000

# Ті самі розділювачі, що й у правилах іменування Vivid Inspector, і дужки.
_COMMON_SEPARATORS = {"_": "«_»", "-": "«-»", ".": "«.»", " ": "пробіл", "()": "( )"}
_POSITIONS = {
    FramePosition.END: "у кінці: hero_01",
    FramePosition.START: "на початку: 01_hero",
    FramePosition.ANYWHERE: "будь-де: hero_01_B",
}
_ALIGNMENTS = {
    Alignment.TOP_LEFT: "ліворуч угорі",
    Alignment.TOP: "угорі по центру",
    Alignment.TOP_RIGHT: "праворуч угорі",
    Alignment.LEFT: "ліворуч посередині",
    Alignment.CENTER: "по центру",
    Alignment.RIGHT: "праворуч посередині",
    Alignment.BOTTOM_LEFT: "ліворуч унизу",
    Alignment.BOTTOM: "унизу по центру",
    Alignment.BOTTOM_RIGHT: "праворуч унизу",
}


class VersionRulesDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        project: Project,
        version: GameVersion,
        catalog: SpriteCatalog | None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Назви файлів і вирівнювання – версія «{version.name}»")
        self.resize(1000, 620)
        self._project = project
        self._version = version
        self._catalog = catalog
        self._same_rules = [
            other
            for other in project.versions
            if other.id != version.id
            and (other.naming, other.alignment) == (version.naming, version.alignment)
        ]
        self._preview_timer = QTimer(self, singleShot=True, interval=_PREVIEW_DELAY_MS)
        self._preview_timer.timeout.connect(self._update_preview)

        self._buttons = dialog_buttons(self)
        self._ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._reset = make_button("Типові правила", self._show_defaults)
        self._buttons.addButton(self._reset, QDialogButtonBox.ButtonRole.ResetRole)

        columns = QHBoxLayout()
        columns.addLayout(self._build_rules())
        columns.addLayout(self._build_preview(), 1)
        layout = QVBoxLayout(self)
        layout.addLayout(columns, 1)
        layout.addWidget(self._buttons)

        self._show_rules(version.naming, version.alignment)
        self._update_preview()

    # --- Результат ---

    def naming(self) -> FileNaming:
        chosen = [chars for chars, box in self._separators.items() if box.isChecked()]
        extensions = self._extensions.text().replace(",", " ").split()
        return FileNaming(
            separators="".join(dict.fromkeys("".join(chosen) + self._other_separators.text())),
            split_camel_case=self._camel_case.isChecked(),
            frame_position=self._position.currentData(),
            first_frame=self._first_frame.value(),
            allow_unnumbered=self._unnumbered.isChecked(),
            use_folders=self._folders.isChecked(),
            extensions=tuple(
                dict.fromkeys(cleaned for e in extensions if (cleaned := e.lstrip("*.").lower()))
            ),
        )

    def alignment(self) -> Alignment:
        return self._alignment.currentData()

    def version_ids(self) -> list[str]:
        """Версії, для яких призначено правила."""
        others = self._same_rules if self._for_others.isChecked() else []
        return [self._version.id, *(other.id for other in others)]

    # --- Побудова ---

    def _build_rules(self) -> QVBoxLayout:
        self._separators = {chars: QCheckBox(text) for chars, text in _COMMON_SEPARATORS.items()}
        self._other_separators = QLineEdit()
        self._other_separators.setMaximumWidth(60)
        self._other_separators.setPlaceholderText("інші")
        self._other_separators.setToolTip("Кожен символ – окремий розділювач")
        separators = QHBoxLayout()
        for box in self._separators.values():
            separators.addWidget(box)
        separators.addWidget(self._other_separators)
        separators.addStretch()

        self._camel_case = QCheckBox("Ділити за великими літерами")
        self._camel_case.setToolTip(
            "heroArmLeft → hero / Arm / Left. Важливо для правил сортування:\n"
            "правило «Arm» підійде до цієї назви."
        )
        self._position = QComboBox()
        for position, text in _POSITIONS.items():
            self._position.addItem(text, position)
        self._first_frame = QSpinBox()
        self._first_frame.setRange(0, 1_000_000)
        self._first_frame.setToolTip("Якщо гра рахує кадри від 1, поставте 1")
        self._unnumbered = QCheckBox("Файл без номера – шар з одного кадру")
        self._folders = QCheckBox("Папки – частина назви шару")
        self._folders.setToolTip(
            "Hero/Run/01.png → шар Hero/Run.\n"
            "Без цього файли з однаковою назвою в різних папках заважають один одному."
        )
        self._extensions = QLineEdit()
        self._extensions.setPlaceholderText("png, webp, tga")
        self._alignment = QComboBox()
        for alignment, text in _ALIGNMENTS.items():
            self._alignment.addItem(text, alignment)
        self._alignment.setToolTip("Як суміщати шари різного розміру")

        names = ", ".join(other.name for other in self._same_rules)
        self._for_others = QCheckBox("Змінити й для інших версій з такими самими правилами")
        self._for_others.setToolTip(names)
        self._for_others.setChecked(bool(self._same_rules))
        self._for_others.setVisible(bool(self._same_rules))

        for box in (*self._separators.values(), self._camel_case, self._unnumbered, self._folders):
            box.toggled.connect(self._schedule_preview)
        for edit in (self._other_separators, self._extensions):
            edit.textChanged.connect(self._schedule_preview)
        self._position.currentIndexChanged.connect(self._schedule_preview)
        self._first_frame.valueChanged.connect(self._schedule_preview)

        form = QFormLayout()
        form.addRow("Розділювачі:", separators)
        form.addRow("", self._camel_case)
        form.addRow("Номер кадру:", self._position)
        form.addRow("Номер першого кадру:", self._first_frame)
        form.addRow("", self._unnumbered)
        form.addRow("", self._folders)
        form.addRow("Типи файлів:", self._extensions)
        form.addRow("Вирівнювання шарів:", self._alignment)
        form.addRow(self._for_others)
        column = QVBoxLayout()
        column.addLayout(form)
        column.addStretch()
        return column

    def _build_preview(self) -> QVBoxLayout:
        self._sample = QLineEdit()
        self._sample.setPlaceholderText("hero_run_01.png")
        self._sample.textChanged.connect(self._schedule_preview)
        self._sample_result = QLabel()
        self._sample_result.setTextFormat(Qt.TextFormat.PlainText)
        sample = QHBoxLayout()
        sample.addWidget(QLabel("Перевірити назву:"))
        sample.addWidget(self._sample, 1)
        sample.addWidget(self._sample_result, 1)

        self._summary = QLabel()
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setWordWrap(True)
        self._files = QTreeWidget()
        self._files.setHeaderLabels(["Шар", "Кадри (від 0)", "Файл"])
        self._files.setUniformRowHeights(True)
        self._files.setColumnWidth(0, 260)
        self._files.setColumnWidth(1, 120)

        column = QVBoxLayout()
        column.addLayout(sample)
        column.addWidget(self._summary)
        column.addWidget(self._files, 1)
        return column

    def _show_rules(self, naming: FileNaming, alignment: Alignment) -> None:
        others = naming.separators
        for chars, box in self._separators.items():
            present = all(char in naming.separators for char in chars)
            box.setChecked(present)
            if present:
                others = "".join(char for char in others if char not in chars)
        self._other_separators.setText(others)
        self._camel_case.setChecked(naming.split_camel_case)
        self._position.setCurrentIndex(self._position.findData(naming.frame_position))
        self._first_frame.setValue(naming.first_frame)
        self._unnumbered.setChecked(naming.allow_unnumbered)
        self._folders.setChecked(naming.use_folders)
        self._extensions.setText(", ".join(naming.extensions))
        self._alignment.setCurrentIndex(self._alignment.findData(alignment))

    def _show_defaults(self) -> None:
        self._show_rules(DEFAULT_NAMING, Alignment.BOTTOM)

    # --- Перегляд ---

    def _schedule_preview(self) -> None:
        self._preview_timer.start()

    def _update_preview(self) -> None:
        naming = self.naming()
        self._ok.setEnabled(bool(naming.extensions))
        self._show_sample(naming)
        self._files.clear()
        if not naming.extensions:
            self._summary.setText("⚠️ Вкажіть хоча б один тип файлів.")
            return
        if self._catalog is None or not self._catalog.exists:
            self._summary.setText("Папку версії не прочитано, тож показати її файли не можна.")
            return

        catalog = self._catalog.with_naming(naming)
        self._summary.setText(self._describe(catalog))
        order = name_order()
        if catalog.unrecognized:
            self._add_unrecognized(sorted(catalog.unrecognized, key=order))
        layers = sorted(catalog.layers(), key=lambda files: order(files[0].key))
        rows = [_layer_item(files, catalog) for files in layers[:_MAX_ROWS]]
        if len(layers) > _MAX_ROWS:
            rows.append(QTreeWidgetItem([f"… і ще {len(layers) - _MAX_ROWS}"]))
        self._files.addTopLevelItems(rows)
        if not layers:
            self._files.expandAll()  # видно, які назви треба описати

    def _add_unrecognized(self, names: Sequence[str]) -> None:
        group = QTreeWidgetItem(self._files, [f"⚠️ Не розпізнано: {len(names)}"])
        for name in names[:_MAX_ROWS]:
            QTreeWidgetItem(group, [name]).setFirstColumnSpanned(True)

    def _show_sample(self, naming: FileNaming) -> None:
        name = self._sample.text().strip()
        if not name:
            self._sample_result.clear()
            return
        rules = parser(naming)
        if not rules.accepts(name):
            name += ".png"  # тип файлу тут не важливий, його могли не вписати
        parsed = rules.parse(name.replace("\\", "/") if naming.use_folders else name)
        text = f"→ шар «{parsed[0]}», кадр {parsed[1]}" if parsed else "→ не схоже на кадр"
        self._sample_result.setText(text)

    def _describe(self, catalog: SpriteCatalog) -> str:
        lines = [f"Файлів: {catalog.total_files}, шарів: {catalog.layer_count}."]
        if catalog.unrecognized:
            lines[0] += f" Не розпізнано: {len(catalog.unrecognized)}."
        if catalog.conflicts:
            conflict = catalog.conflicts[0]
            names = " і ".join(
                path.relative_to(catalog.root).as_posix()
                for path in (conflict.used, conflict.ignored[0])
            )
            lines.append(
                f"⚠️ Той самий шар і кадр у різних файлів: {len(catalog.conflicts)}, напр. {names}."
            )
        lost = lost_layers(self._project, self._version.id, self._catalog, catalog)
        if lost:
            examples = ", ".join(sorted(lost)[:3]) + ("…" if len(lost) > 3 else "")
            lines.append(
                f"⚠️ Готові анімації цієї версії втратять шарів: {len(lost)} ({examples}). "
                "Ці шари доведеться знайти заново."
            )
        return "\n".join(lines)


def _layer_item(files: Sequence[SpriteFile], catalog: SpriteCatalog) -> QTreeWidgetItem:
    first = files[0]
    path = first.path.relative_to(catalog.root).as_posix()
    return QTreeWidgetItem([first.key or "(без назви)", _describe_frames(files), path])


def _describe_frames(files: Sequence[SpriteFile]) -> str:
    first, last = files[0].frame, files[-1].frame
    if first == last:
        return str(first)
    missing = last - first + 1 - len(files)
    return f"{first}–{last}" + (f", бракує {missing}" if missing else "")
