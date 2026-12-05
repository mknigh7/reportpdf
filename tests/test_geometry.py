"""The one coordinate conversion (spec 5.2)."""

from __future__ import annotations

import pytest

from reportpdf.geometry import PageTransform

CROP = (10.0, 20.0, 210.0, 320.0)  # 200 wide, 300 tall in user space


@pytest.mark.parametrize(
    ("rotation", "size", "point", "expected"),
    [
        (0, (200, 300), (10, 320), (0, 0)),
        (0, (200, 300), (210, 20), (200, 300)),
        (90, (300, 200), (10, 20), (0, 0)),  # user bottom-left shows top-left
        (90, (300, 200), (210, 320), (300, 200)),
        (180, (200, 300), (210, 20), (0, 0)),
        (270, (300, 200), (210, 320), (0, 0)),
        (270, (300, 200), (10, 20), (300, 200)),
    ],
)
def test_corners(rotation, size, point, expected):
    t = PageTransform.create(CROP, rotation)
    assert (t.width, t.height) == size
    assert t.point(*point) == pytest.approx(expected)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_box_round_trip(rotation):
    t = PageTransform.create(CROP, rotation)
    user = (30.0, 50.0, 80.0, 70.0)
    box = t.box(*user)
    assert box[0] < box[2] and box[1] < box[3]
    assert t.inverse_box(box) == pytest.approx(user)


def test_crop_smaller_than_media():
    t = PageTransform.create((50, 100, 545, 742), 0)
    assert (t.width, t.height) == (495, 642)
    assert t.point(100, 700) == pytest.approx((50, 42))


def test_inverted_crop_box_is_normalized():
    t = PageTransform.create((210, 320, 10, 20), 0)
    assert (t.width, t.height) == (200, 300)
