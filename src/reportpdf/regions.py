"""Stage 7.3: regions from graphics.

Milestone M3 needs one piece of it: bullets drawn as small shapes rather
than as characters (browser prints do this).
"""

from __future__ import annotations

import bisect

from . import tuning
from .lines import Line
from .load import PageObject


def mark_graphic_bullets(lines: list[Line], objects: list[PageObject]) -> None:
    """Set ``line.graphic_bullet`` where a small shape sits just left of a line.

    Small shapes are put in a grid of BULLET_CELL-point cells, so each line
    looks only at the cells just left of its start.
    """
    cell = tuning.BULLET_CELL
    grid: dict[tuple[int, int], list[tuple[float, float, float, float]]] = {}
    for obj in objects:
        x0, y0, x1, y1 = obj.box
        w, h = x1 - x0, y1 - y0
        if obj.kind not in ("path", "image"):
            continue
        if not (0.5 < w <= tuning.BULLET_MAX_SIDE and 0.5 < h <= tuning.BULLET_MAX_SIDE):
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        bucket = grid.setdefault((int(cx // cell), int(cy // cell)), [])
        if len(bucket) < tuning.BULLET_MAX_PER_CELL:
            bucket.append((cx, cy, w, h))
    if not grid:
        return
    for line in lines:
        if not line.upright:
            continue
        reach = tuning.BULLET_MAX_GAP * line.size
        gx0, gx1 = int((line.left - reach) // cell), int(line.left // cell)
        gy0, gy1 = int(line.top // cell), int(line.bottom // cell)
        if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > tuning.BULLET_MAX_CELLS:
            continue
        found = False
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                for cx, cy, w, h in grid.get((gx, gy), ()):
                    if not (line.top <= cy <= line.bottom):
                        continue
                    if max(w, h) > line.size * tuning.BULLET_MAX_SHARE:
                        continue
                    if 0 < line.left - cx <= reach:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        if found:
            line.graphic_bullet = True


def shaded_boxes(objects: list[PageObject], page_w: float, page_h: float, min_height: float):
    """Filled rectangles larger than a text line, in a colour other than white.

    Candidates for code blocks, table cells and callouts (7.3).
    """
    out = []
    page_area = page_w * page_h
    for obj in objects:
        if obj.kind != "path" or obj.fill is None or not obj.rect:
            continue
        r, g, b = (obj.fill >> 24) & 255, (obj.fill >> 16) & 255, (obj.fill >> 8) & 255
        if min(r, g, b) >= tuning.WHITE_LEVEL:
            continue
        x0, y0, x1, y1 = obj.box
        w, h = x1 - x0, y1 - y0
        if h < min_height or w < tuning.SHADE_MIN_WIDTH:
            continue
        if w * h > tuning.CLUSTER_MAX_PAGE_SHARE * page_area:
            continue
        out.append(obj.box)
        if len(out) >= tuning.MAX_SHADED_BOXES:
            break
    return out


def mark_shades(lines: list[Line], boxes) -> None:
    """Set ``line.shade`` to the index of the smallest shaded box holding it."""
    if not boxes:
        return
    order = sorted(range(len(boxes)), key=lambda k: boxes[k][1])
    tops = [boxes[k][1] for k in order]
    for line in lines:
        cx = (line.left + line.right) / 2
        cy = (line.top + line.bottom) / 2
        best = None
        best_area = 0.0
        for k in order[: bisect.bisect_right(tops, cy)]:
            x0, y0, x1, y1 = boxes[k]
            if x0 - 1 <= line.left and line.right <= x1 + 1 and y0 <= cy <= y1 and x0 <= cx <= x1:
                area = (x1 - x0) * (y1 - y0)
                if best is None or area < best_area:
                    best, best_area = k, area
        line.shade = -1 if best is None else best
