"""Кнопка, що показує лише анімації з вибраними теґами."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from ..core.filtering import tag_usage
from ..core.model import Project
from .helpers import make_button
from .tag_tree import TagChecklist

_MAX_LIST_HEIGHT = 520


class TagFilter(QWidget):
    """Меню лишається відкритим, поки користувач вибирає теґи."""

    changed = pyqtSignal()
    manage_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.tags: frozenset[str] = frozenset()
        self._project = Project()

        self._menu = QMenu(self)
        self._menu.aboutToShow.connect(self._fill)
        self._panel = QWidgetAction(self)
        self._panel.setDefaultWidget(self._build_panel())
        self._menu.addAction(self._panel)

        self._button = QPushButton()
        self._button.setMenu(self._menu)
        # Довгий перелік теґів не має розширювати панель.
        self._button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._reset_button = make_button("✖", self._reset, tooltip="Показати з будь-якими теґами")
        self._reset_button.setMaximumWidth(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._button, 1)
        layout.addWidget(self._reset_button)

    def _build_panel(self) -> QWidget:
        self._list = TagChecklist()
        self._list.setMinimumWidth(280)
        self._list.toggled.connect(lambda tag: self._set_tags(self.tags ^ {tag}))
        self._empty = QLabel("Теґів ще немає.")
        self._any = QCheckBox("Досить одного з вибраних")
        self._any.setToolTip("Інакше анімація мусить мати всі вибрані теґи")
        self._any.toggled.connect(self._on_any_toggled)

        buttons = QHBoxLayout()
        buttons.addWidget(make_button("✖ Скинути", self._reset))
        buttons.addWidget(make_button("⚙️ Керувати теґами…", self._manage))
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(self._empty)
        layout.addWidget(self._list)
        layout.addWidget(self._any)
        layout.addLayout(buttons)
        return panel

    @property
    def any_tag(self) -> bool:
        """Чи досить анімації мати хоч один з вибраних теґів."""
        return self._any.isChecked()

    def clear(self) -> None:
        """Скидає вибір, не повідомляючи про це."""
        self.tags = frozenset()

    def refresh(self, project: Project) -> None:
        self._project = project
        self.tags = self.tags.intersection(project.tags)
        names = [tag for tag in project.tags if tag in self.tags]
        text = (" або " if self.any_tag else " + ").join(names)
        self._button.setText(f"🏷️ {text or 'Теґи'}".replace("&", "&&"))
        self._button.setToolTip(text or "Показати лише анімації з певними теґами")
        self._reset_button.setVisible(bool(names))

    def _fill(self) -> None:
        tags = self._project.tags
        self._empty.setVisible(not tags)
        self._list.setVisible(bool(tags))
        self._list.show_tags(self._project, tag_usage(self._project))
        self._show_checks()
        rows = len(tags) + len(self._project.tag_groups)
        height = rows * max(self._list.sizeHintForRow(0), 1) + 2 * self._list.frameWidth()
        self._list.setFixedHeight(min(height, _MAX_LIST_HEIGHT))
        # Меню запам'ятовує розмір умісту; повторне додавання змушує виміряти його знову.
        self._menu.removeAction(self._panel)
        self._menu.addAction(self._panel)

    def _show_checks(self) -> None:
        with QSignalBlocker(self._list):
            for tag in self._list.tag_rows:
                chosen = tag in self.tags
                self._list.set_state(
                    tag, Qt.CheckState.Checked if chosen else Qt.CheckState.Unchecked
                )

    def _set_tags(self, tags: frozenset[str]) -> None:
        self.tags = tags
        self.changed.emit()

    def _on_any_toggled(self) -> None:
        self.changed.emit()

    def _reset(self) -> None:
        self._set_tags(frozenset())
        self._show_checks()

    def _manage(self) -> None:
        self._menu.close()
        QTimer.singleShot(0, self.manage_requested.emit)
