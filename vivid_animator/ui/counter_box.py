"""Числове поле для значень проєкту."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QSignalBlocker
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QSpinBox


class CounterBox(QSpinBox):
    """Лічильник, що не заважає Ctrl+Z скасовувати дії в проєкті."""

    def __init__(self, minimum: int, maximum: int):
        super().__init__()
        self.setRange(minimum, maximum)
        # Під час набору "120" не застосовувати проміжні "1" та "12".
        self.setKeyboardTracking(False)

    def show_value(self, value: int) -> None:
        """Показує стан проєкту, не зачіпаючи поле, у якому саме набирають текст."""
        if self.value() != value:
            with QSignalBlocker(self):
                self.setValue(value)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and not self._is_typing():
            keys = QKeySequence.StandardKey
            if event.matches(keys.Undo) or event.matches(keys.Redo):
                # Інакше поле забере сполучення собі, хоч скасовувати в ньому нічого.
                event.ignore()
                return False
        return super().event(event)

    def _is_typing(self) -> bool:
        """Чи є в полі набраний, але ще не застосований текст."""
        return self.cleanText() != self.textFromValue(self.value())
