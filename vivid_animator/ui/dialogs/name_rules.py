"""Умови для назв шарів: кожна в окремому рядку, «тип – текст – скільки шарів підходить»."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.model import NameMatch, NameRule
from ..helpers import make_button
from ..setting_text import match_title

_HINTS = {
    NameMatch.START: ("напр. hero_fx", "hero_fx – це hero_fx, hero_fx_spark, hero_fxSmoke"),
    NameMatch.SUFFIX: (
        "напр. J",
        "Частина назви після розділювача: J – це hero_J, hero_J2, hero_J_over,\n"
        "але не hero_Jump. Сам розділювач можна не писати",
    ),
    NameMatch.CONTAINS: ("напр. fx", "fx – це hero_fx, hero_sfx_1, fxSmoke: будь-де в назві"),
    NameMatch.WILDCARD: (
        "напр. hero*_B?",
        "* – будь-який текст, ? – один символ; описує всю назву",
    ),
}


class _Row(QWidget):
    changed = pyqtSignal()
    removed = pyqtSignal()
    submitted = pyqtSignal()  # Enter

    def __init__(self, rule: NameRule):
        super().__init__()
        self._match = QComboBox()
        for match, (_, explanation) in _HINTS.items():
            self._match.addItem(match_title(match), match)
            self._match.setItemData(
                self._match.count() - 1, explanation, Qt.ItemDataRole.ToolTipRole
            )
        self._match.setCurrentIndex(list(_HINTS).index(rule.match))
        self.text = QLineEdit(rule.text)
        self._count = QLabel()
        self._count.setMinimumWidth(60)
        remove = make_button("✕", self.removed.emit, tooltip="Прибрати умову")
        remove.setMaximumWidth(32)
        remove.setAutoDefault(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._match)
        layout.addWidget(self.text, 1)
        layout.addWidget(self._count)
        layout.addWidget(remove)
        self._match.currentIndexChanged.connect(self._on_match_changed)
        self.text.textChanged.connect(self.changed)
        self._show_hint()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Далі Enter пішов би до діалогу й закрив його посеред введення.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submitted.emit()
        else:
            super().keyPressEvent(event)

    def rule(self) -> NameRule:
        return NameRule(self._match.currentData(), self.text.text().strip())

    def show_count(self, count: int) -> None:
        if not self.rule().text:
            self._count.clear()
            return
        self._count.setText(f"шарів: {count}")
        self._count.setStyleSheet("" if count else "color: gray;")

    def _on_match_changed(self) -> None:
        self._show_hint()
        self.changed.emit()

    def _show_hint(self) -> None:
        placeholder, explanation = _HINTS[self._match.currentData()]
        self.text.setPlaceholderText(placeholder)
        self._match.setToolTip(explanation)


class NameRulesEditor(QScrollArea):
    changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[_Row] = []
        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.addStretch()
        self.setWidget(content)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.StyledPanel)

    def rules(self) -> tuple[NameRule, ...]:
        """Без порожніх рядків і повторів."""
        rules = (row.rule() for row in self._rows)
        return tuple(dict.fromkeys(rule for rule in rules if rule.text))

    def show_rules(self, rules: Iterable[NameRule]) -> None:
        while self._rows:
            self._take(self._rows[-1])
        for rule in rules:
            self._insert(rule)
        if not self._rows:
            self._insert(NameRule(NameMatch.START, ""))  # щоб одразу було де писати

    def show_counts(self, count: Sequence[int] | dict[NameRule, int]) -> None:
        for row in self._rows:
            row.show_count(count.get(row.rule(), 0))

    def add(self, rule: NameRule | None = None) -> None:
        """Без `rule` – порожній рядок, у який одразу можна писати."""
        blank = next((row for row in self._rows if not row.rule().text), None)
        if rule is not None and blank is not None:
            self._take(blank)
        if rule is None and blank is not None:
            row = blank
        else:
            row = self._insert(rule or NameRule(NameMatch.START, ""))
        row.text.setFocus()
        self.changed.emit()

    def _insert(self, rule: NameRule) -> _Row:
        row = _Row(rule)
        row.changed.connect(self.changed)
        row.submitted.connect(lambda: self.add())
        row.removed.connect(lambda: self._remove(row))
        self._layout.insertWidget(len(self._rows), row)
        self._rows.append(row)
        return row

    def _remove(self, row: _Row) -> None:
        self._take(row)
        if not self._rows:
            self._insert(NameRule(NameMatch.START, ""))
        self.changed.emit()

    def _take(self, row: _Row) -> None:
        self._rows.remove(row)
        self._layout.removeWidget(row)
        row.hide()
        row.deleteLater()
