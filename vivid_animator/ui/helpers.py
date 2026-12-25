"""Дрібні спільні засоби інтерфейсу."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from PyQt6.QtCore import QCollator, QLocale, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QWidget,
)

from ..core.edits import EditError


def make_button(
    text: str,
    on_click: Callable[[], None],
    *,
    tooltip: str = "",
    color: str = "",
    text_color: str = "white",
    padding: int = 6,
) -> QPushButton:
    button = QPushButton(text)
    button.clicked.connect(lambda: on_click())
    if tooltip:
        button.setToolTip(tooltip)
    if color:
        button.setStyleSheet(
            f"QPushButton {{ background-color: {color}; color: {text_color};"
            f" font-weight: bold; padding: {padding}px; }}"
            "QPushButton:disabled { background-color: #9E9E9E; color: #E0E0E0; }"
        )
    return button


def name_order() -> Callable[[str], Any]:
    """Ключ сортування за українською абеткою і числами за величиною ("2" перед "10")."""
    collator = QCollator(QLocale(QLocale.Language.Ukrainian))
    collator.setNumericMode(True)
    collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    return collator.sortKey


def dialog_buttons(dialog: QDialog) -> QDialogButtonBox:
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


def ask_text(parent: QWidget, title: str, label: str, text: str = "") -> str | None:
    """Запитує рядок. None – користувач скасував або нічого не ввів."""
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    dialog.setTextValue(text)
    dialog.setMinimumWidth(500)  # назви анімацій довгі
    if not dialog.exec():
        return None
    return dialog.textValue().strip() or None


def confirm(parent: QWidget, question: str) -> bool:
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(parent, "Підтвердження", question, buttons.Yes | buttons.No)
    return answer == buttons.Yes


@contextmanager
def showing_edit_errors(parent: QWidget) -> Iterator[None]:
    """Показує неможливу правку (напр. зайняту назву) як попередження."""
    try:
        yield
    except EditError as error:
        QMessageBox.warning(parent, "Помилка", str(error))
