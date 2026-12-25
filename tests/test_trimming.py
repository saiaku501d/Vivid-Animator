import pytest
from PIL import Image

from vivid_animator.core.model import Trimming
from vivid_animator.core.trimming import trim

RED = (255, 0, 0, 255)


def frame(*boxes, size=(100, 200)):
    image = Image.new("RGBA", size)
    for box in boxes:
        image.paste(RED, box)
    return image


def boxes(images):
    return [image and image.getbbox() for image in images]


def test_disabled_changes_nothing():
    images = [frame((10, 10, 20, 20)), None]
    assert trim(images, Trimming()) == images


def test_all_frames_are_cut_by_the_same_area():
    images = trim(
        [frame((10, 100, 30, 120)), None, frame((40, 150, 50, 160)), frame()], Trimming(True, 1.0)
    )
    assert [image and image.size for image in images] == [(40, 60), None, (40, 60), (40, 60)]
    assert boxes(images) == [(0, 0, 20, 20), None, (30, 50, 40, 60), None]


@pytest.mark.parametrize(
    ("content", "ratio", "size", "position"),
    [
        ((20, 80), 1.5, (20, 80), (0, 0)),  # надто витягнуто
        ((40, 60), 1.5, (60, 60), (10, 0)),  # рівно на межі
        ((40, 61), 1.5, (40, 61), (0, 0)),
        ((60, 40), 1.5, (60, 60), (0, 10)),
        ((90, 80), 2.0, (90, 90), (0, 5)),  # ширше за вільне місце довкола
        ((40, 60), 1.0, (40, 60), (0, 0)),  # без квадрата
        ((41, 60), 1.5, (60, 60), (9, 0)),
        ((50, 50), 1.0, (50, 50), (0, 0)),
    ],
)
def test_square(content, ratio, size, position):
    width, height = content
    for left, top in ((0, 0), (100 - width, 200 - height), (5, 90)):  # зокрема впритул до краю
        (image,) = trim([frame((left, top, left + width, top + height))], Trimming(True, ratio))
        x, y = position
        assert image.size == size
        assert image.getbbox() == (x, y, x + width, y + height)


def test_empty_animation_keeps_its_size():
    (image, nothing) = trim([frame(), None], Trimming(True))
    assert image.size == (100, 200) and nothing is None
