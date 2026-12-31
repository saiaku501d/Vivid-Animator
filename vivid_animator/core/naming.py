"""Розбір назв файлів за правилами версії гри (`FileNaming`)."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from dataclasses import replace
from functools import lru_cache

from .model import FileNaming, FramePosition

_OPENING, _CLOSING = "([{", ")]}"
BACKGROUND_TYPES = ("png", "jpg", "jpeg", "webp", "bmp", "tga")


class NameParser:
    """Ділить назву файлу на назву шару й номер кадру.

    Якщо папки входять до назви, приймає шлях відносно папки гри з "/" між частинами.
    """

    def __init__(self, naming: FileNaming):
        self._naming = naming
        self._suffixes = tuple(f".{extension.lower()}" for extension in naming.extensions)
        self._opening = tuple(char for char in _OPENING if char in naming.separators)
        self._closing = tuple(char for char in _CLOSING if char in naming.separators)

        separators = _char_class(naming.separators)
        closing = f"{_char_class(''.join(self._closing))}?" if self._closing else ""
        opening = f"{_char_class(''.join(self._opening))}?" if self._opening else ""
        self._number_at_end = re.compile(rf"\d+(?={closing}\Z)")
        self._number_at_start = re.compile(rf"(?:\A|(?<=/)){opening}(\d+)(?=[^/]*\Z)")
        not_separator = f"[^{re.escape(naming.separators)}/]"
        self._separate_number = re.compile(rf"(?<!{not_separator})\d+(?!{not_separator})")

        # Пробіли навколо іншого розділювача належать до нього: "hero - 01".
        spaces = " *" if " " in naming.separators else ""
        self._last_separator = re.compile(rf"{spaces}{separators}?{spaces}\Z")
        self._first_separator = re.compile(
            rf"\A{spaces}{_char_class(naming.separators + '/')}?{spaces}"
        )

    def accepts(self, name: str) -> bool:
        """Чи підходить тип файлу."""
        return name.lower().endswith(self._suffixes)

    def parse(self, name: str) -> tuple[str, int] | None:
        """(назва шару, кадр від нуля) або None, якщо файл не схожий на кадр."""
        stem = name.rpartition(".")[0]
        number = self._find_number(stem)
        if number is None:
            has_name = stem.rpartition("/")[2]
            return (stem, 0) if self._naming.allow_unnumbered and has_name else None
        start, end = number
        frame = int(stem[start:end]) - self._naming.first_frame
        return (self._join(stem[:start], stem[end:]), frame) if frame >= 0 else None

    def _find_number(self, stem: str) -> tuple[int, int] | None:
        position = self._naming.frame_position
        if position is FramePosition.NONE:
            return None
        if position is FramePosition.START:
            match = self._number_at_start.search(stem)
            return match.span(1) if match else None
        if position is FramePosition.ANYWHERE:
            separate = list(self._separate_number.finditer(stem))
            if separate:
                return separate[-1].span()
        match = self._number_at_end.search(stem)
        return match.span() if match else None

    def _join(self, before: str, after: str) -> str:
        """Складає назву з того, що було до й після номера, без одного зайвого розділювача."""
        if before.endswith(self._opening):
            before = before[:-1].rstrip(" ")
        if after.startswith(self._closing):
            after = after[1:]
        before = self._last_separator.sub("", before)
        if not before or before.endswith("/"):
            after = self._first_separator.sub("", after)
        return (before + after).rstrip("/")


def background_naming(naming: FileNaming) -> FileNaming:
    """Правила для папки фонів: кожен файл – окремий нерухомий шар.

    Числа належать до назви, а однаково названі файли з різних папок – це різні фони.
    """
    return replace(
        naming,
        frame_position=FramePosition.NONE,
        allow_unnumbered=True,
        use_folders=True,
        extensions=tuple(dict.fromkeys((*naming.extensions, *BACKGROUND_TYPES))),
    )


@lru_cache(maxsize=16)
def parser(naming: FileNaming) -> NameParser:
    return NameParser(naming)


def is_part_end(name: str, position: int, naming: FileNaming) -> bool:
    """Чи закінчується частина назви перед символом `position`."""
    char = name[position : position + 1]
    if not char or char.isdigit() or char == "/" or char in naming.separators:
        return True
    return naming.split_camel_case and char.isupper() and not name[position - 1].isupper()


def suffix_position(name: str, suffix: str, naming: FileNaming) -> int | None:
    """Де в назві шару стоїть суфікс; None – його там немає. Регістр не важить.

    Суфіксом вважається текст у кінці назви або перед розділювачем чи цифрою:
    "_B" є в "hero_B", "hero_B_over" і "hero_B2", але не в "hero_Body".
    """
    position = name.lower().rfind(suffix.lower())
    if not suffix or position < 0 or not is_part_end(name, position + len(suffix), naming):
        return None
    return position


@lru_cache(maxsize=512)
def pattern_matcher(pattern: str) -> Callable[[str], bool]:
    """Шаблон без `*`, `?` чи `[` – це початок назви, напр. скопійований з Vivid Inspector.

    Назву треба передавати малими літерами. Коли вона містить папки, шаблон може
    описувати і весь шлях, і саму назву файлу.
    """
    pattern = pattern.lower()
    if not any(char in pattern for char in "*?["):
        pattern += "*"
    match = re.compile(fnmatch.translate(pattern)).match
    return lambda name: bool(match(name) or match(name.rpartition("/")[2]))


def _char_class(chars: str) -> str:
    return f"[{re.escape(chars)}]" if chars else "(?:)"
