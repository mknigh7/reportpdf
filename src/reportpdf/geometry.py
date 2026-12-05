"""Coordinates and boxes.

Every box in the library is ``(x0, y0, x1, y1)`` in PDF points on the page
as displayed: the crop box after the page's rotation, origin at the top left,
x growing right and y growing down. PDFium reports positions in PDF user
space (origin bottom left, before rotation); :class:`PageTransform` is the
one place that converts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class PageTransform:
    """Maps PDF user space to display space for one page.

    ``crop`` is the crop box in user space ``(left, bottom, right, top)``;
    ``rotation`` is the page's /Rotate in degrees clockwise (0, 90, 180, 270).
    """

    left: float
    bottom: float
    right: float
    top: float
    rotation: int

    @classmethod
    def create(cls, crop: tuple[float, float, float, float], rotation: int) -> PageTransform:
        left, bottom, right, top = crop
        if left > right:
            left, right = right, left
        if bottom > top:
            bottom, top = top, bottom
        return cls(left, bottom, right, top, rotation % 360)

    @property
    def width(self) -> float:
        """Displayed width in points."""
        if self.rotation in (90, 270):
            return self.top - self.bottom
        return self.right - self.left

    @property
    def height(self) -> float:
        """Displayed height in points."""
        if self.rotation in (90, 270):
            return self.right - self.left
        return self.top - self.bottom

    def point(self, x: float, y: float) -> tuple[float, float]:
        """Convert one point from user space to display space."""
        u = x - self.left
        v = self.top - y
        w = self.right - self.left
        h = self.top - self.bottom
        r = self.rotation
        if r == 0:
            return u, v
        if r == 90:
            return h - v, u
        if r == 180:
            return w - u, h - v
        return v, w - u  # 270

    def vector(self, dx: float, dy: float) -> tuple[float, float]:
        """Convert a direction from user space to display space."""
        u, v = dx, -dy
        r = self.rotation
        if r == 0:
            return u, v
        if r == 90:
            return -v, u
        if r == 180:
            return -u, -v
        return v, -u

    def box(self, left: float, bottom: float, right: float, top: float) -> Box:
        """Convert a user-space rectangle to a display-space box."""
        ax, ay = self.point(left, bottom)
        bx, by = self.point(right, top)
        return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    def inverse_box(self, box: Box) -> tuple[float, float, float, float]:
        """Convert a display-space box back to user space (left, bottom, right, top)."""
        x0, y0, x1, y1 = box
        w = self.right - self.left
        h = self.top - self.bottom
        r = self.rotation
        corners = []
        for px, py in ((x0, y0), (x1, y1)):
            if r == 0:
                u, v = px, py
            elif r == 90:
                u, v = py, h - px
            elif r == 180:
                u, v = w - px, h - py
            else:
                u, v = w - py, px
            corners.append((u + self.left, self.top - v))
        (ax, ay), (bx, by) = corners
        return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def union_all(boxes) -> Box:
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for b in boxes:
        if b[0] < x0:
            x0 = b[0]
        if b[1] < y0:
            y0 = b[1]
        if b[2] > x1:
            x1 = b[2]
        if b[3] > y1:
            y1 = b[3]
    return (x0, y0, x1, y1)


def area(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def intersection(a: Box, b: Box) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h


def iou(a: Box, b: Box) -> float:
    inter = intersection(a, b)
    if inter <= 0:
        return 0.0
    return inter / (area(a) + area(b) - inter)


def contains_point(b: Box, x: float, y: float, tolerance: float = 0.0) -> bool:
    return b[0] - tolerance <= x <= b[2] + tolerance and b[1] - tolerance <= y <= b[3] + tolerance


def center(b: Box) -> tuple[float, float]:
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def gap(a: Box, b: Box) -> float:
    """Distance between two boxes (0 when they touch or overlap)."""
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def round_box(b: Box, digits: int = 1) -> Box:
    return tuple(round(v, digits) + 0.0 for v in b)  # type: ignore[return-value]
