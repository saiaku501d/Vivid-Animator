import itertools
import re

import pytest

from vivid_animator.core.model import FileNaming, FramePosition
from vivid_animator.core.naming import parser

ANYWHERE, START = FramePosition.ANYWHERE, FramePosition.START
TOKENS = [
    "spr", "heroB", "Idle2", "a", "0", "01", "x1", "_", "-", " ", ".", "(1)", "ґ", "007", "B_",
]  # fmt: skip


def parse(name, **naming):
    return parser(FileNaming(**naming)).parse(name)


def test_defaults_read_names_as_before_the_rules_existed():
    """Інакше шари готових анімацій загубили б свої файли."""
    old_pattern = re.compile(r"(.*?)_?(\d+)\.png$", re.IGNORECASE)
    names = [
        separator.join(parts) + extension
        for count in range(1, 5)
        for parts in itertools.product(TOKENS, repeat=count)
        for separator, extension in (("_", ".png"), ("", ".PNG"))
    ]
    assert len(names) > 100_000
    rules = parser(FileNaming())
    for name in names:
        match = old_pattern.match(name)
        assert rules.parse(name) == ((match[1], int(match[2])) if match else None), name


@pytest.mark.parametrize(
    ("name", "naming", "expected"),
    [
        # розділювачі перед номером
        ("hero-run-01.png", {"separators": "-"}, ("hero-run", 1)),
        ("hero-run-01.png", {}, ("hero-run-", 1)),
        ("hero.run.0012.png", {"separators": "."}, ("hero.run", 12)),
        ("hero run 3.png", {"separators": " "}, ("hero run", 3)),
        ("hero_a-3.png", {"separators": "_-"}, ("hero_a", 3)),
        ("hero - 01.png", {"separators": "- "}, ("hero", 1)),
        ("hero01.png", {"separators": ""}, ("hero", 1)),
        ("hero^]01.png", {"separators": "]^"}, ("hero^", 1)),
        # дужки
        ("hero (12).png", {"separators": "()"}, ("hero", 12)),
        ("hero_[3].png", {"separators": "_[]"}, ("hero", 3)),
        ("hero (12).png", {}, None),
        ("(2) hero.png", {"separators": "() ", "frame_position": START}, ("hero", 2)),
        # місце номера
        ("01_hero_B2.png", {"frame_position": START}, ("hero_B2", 1)),
        ("hero_01.png", {"frame_position": START}, None),
        ("hero_01_B2.png", {"frame_position": ANYWHERE}, ("hero_B2", 1)),
        ("hero_1_run_02_B.png", {"frame_position": ANYWHERE}, ("hero_1_run_B", 2)),
        ("7_hero.png", {"frame_position": ANYWHERE}, ("hero", 7)),
        ("hero_7.png", {"frame_position": ANYWHERE}, ("hero", 7)),
        ("hero7.png", {"frame_position": ANYWHERE}, ("hero", 7)),
        ("he7ro.png", {"frame_position": ANYWHERE}, None),
        # відлік кадрів
        ("hero_01.png", {"first_frame": 1}, ("hero", 0)),
        ("hero_00.png", {"first_frame": 1}, None),
        # файли без номера
        ("hero.png", {}, None),
        ("hero.png", {"allow_unnumbered": True, "first_frame": 1}, ("hero", 0)),
        (".png", {"allow_unnumbered": True}, None),
        # папки
        ("Hero/Run/01.png", {"use_folders": True}, ("Hero/Run", 1)),
        ("Hero/Run/body_01.png", {"use_folders": True}, ("Hero/Run/body", 1)),
        ("Hero/01_body.png", {"use_folders": True, "frame_position": START}, ("Hero/body", 1)),
        ("01_a/body.png", {"use_folders": True, "frame_position": START}, None),
        ("Run/01/body.png", {"use_folders": True, "frame_position": ANYWHERE}, ("Run/body", 1)),
        ("Hero.v2/01.png", {"use_folders": True}, ("Hero.v2", 1)),
        ("a/hero.png", {"use_folders": True, "allow_unnumbered": True}, ("a/hero", 0)),
    ],
)
def test_names_of_other_games(name, naming, expected):
    assert parse(name, **naming) == expected


def test_file_types():
    rules = parser(FileNaming(extensions=("png", "WebP")))
    names = ("a_1.PNG", "a_1.webp", "a_1.gif", "a_1.png.meta", "png")
    assert [name for name in names if rules.accepts(name)] == ["a_1.PNG", "a_1.webp"]
