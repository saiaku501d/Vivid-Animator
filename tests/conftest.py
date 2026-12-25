import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image


@pytest.fixture
def game(tmp_path):
    """Створює папку гри. Виклик `game("hero_B", 3)` додає кадри hero_B_00..02."""

    class Game:
        root = tmp_path / "game"

        def __call__(self, key, frames, *, size=(8, 8), color=(255, 0, 0, 255), folder=""):
            numbers = range(frames) if isinstance(frames, int) else frames
            target = self.root / folder
            target.mkdir(parents=True, exist_ok=True)
            for number in numbers:
                Image.new("RGBA", size, color).save(target / f"{key}_{number:02}.png")

    game = Game()
    game.root.mkdir()
    return game
