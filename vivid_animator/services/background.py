"""Запуск роботи у фонових потоках з поверненням результату в головний."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from ..core.rendering import Cancelled


class BackgroundRunner(QObject):
    _finished = pyqtSignal(object, object, object)

    def __init__(self, parent: QObject | None = None, max_workers: int = 3):
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers, thread_name_prefix="vivid")
        # Сигнал з іншого потоку Qt доставляє через чергу головного.
        self._finished.connect(self._deliver)

    def submit(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[BaseException], None],
    ) -> None:
        """Виконує `work` у фоні. `on_done` та `on_error` викликаються в головному потоці."""
        future = self._executor.submit(work)
        future.add_done_callback(lambda done: self._emit_finished(done, on_done, on_error))

    def shutdown(self) -> None:
        """Чекає завершення розпочатого; чергу й ще не доставлені результати відкидає."""
        self._finished.disconnect(self._deliver)
        self._executor.shutdown(wait=True, cancel_futures=True)

    def _emit_finished(self, future: Future, on_done: Callable, on_error: Callable) -> None:
        if not future.cancelled():
            self._finished.emit(future, on_done, on_error)

    def _deliver(self, future: Future, on_done: Callable, on_error: Callable) -> None:
        error = future.exception()
        if error is None:
            on_done(future.result())
            return
        if not isinstance(error, Cancelled):
            traceback.print_exception(error)
        on_error(error)
