"""Stages 7.3 (graphic clusters) and 7.9 (figures and captions)."""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import tuning
from .geometry import Box, intersection, union
from .lines import Line
from .load import PageObject

CAPTION_START = re.compile(
    r"^(figure|fig\.|image|table|chart|diagram|source|exhibit)\s*(\d+|[ivxlc]+\b|:)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class Figure:
    """A figure region on one page, and the text lines printed inside it."""

    page: int
    box: Box
    lines: list[Line] = field(default_factory=list)
    caption: object | None = None  # a paragraphs.Group, attached later
    alt: str | None = None  # from a tagged Figure element (7.10)


def _is_rule(obj: PageObject) -> bool:
    """A thin horizontal or vertical stroke or filled bar (7.3).

    A stroked path's bounds include its line width, which is not part of
    how thin the drawn line is.
    """
    x0, y0, x1, y1 = obj.box
    side = min(x1 - x0, y1 - y0)
    if obj.stroke is not None and obj.fill is None:
        side -= obj.stroke_width
    return obj.kind == "path" and obj.rect and side < tuning.RULE_MAX_THICKNESS


def _white(color: int | None) -> bool:
    if color is None:
        return True
    r, g, b = (color >> 24) & 255, (color >> 16) & 255, (color >> 8) & 255
    return min(r, g, b) >= tuning.WHITE_LEVEL


def _text_in(box: Box, centers, ys: list[float]) -> tuple[int, float]:
    """Characters whose centre lies in ``box``, and how much the box looks
    like a box behind text: 1.0 when it holds monospace text or several
    lines, else the share of its width the text spans.

    ``centers`` holds (cy, cx, x0, x1, line id, monospace), sorted.
    """
    x0, y0, x1, y1 = box
    lo = bisect.bisect_left(ys, y0)
    hi = bisect.bisect_right(ys, y1)
    if hi - lo > tuning.HOLDS_TEXT_SCAN:
        return hi - lo, 1.0  # very many characters: a box behind text
    left = right = None
    count = mono = 0
    line_ids = set()
    for _, cx, cx0, cx1, line_id, is_mono in centers[lo:hi]:
        if x0 <= cx <= x1:
            count += 1
            mono += is_mono
            line_ids.add(line_id)
            left = cx0 if left is None else min(left, cx0)
            right = cx1 if right is None else max(right, cx1)
    if not count or x1 <= x0:
        return 0, 0.0
    if mono * 2 >= count or len(line_ids) >= tuning.TEXT_BOX_MIN_LINES:
        return count, 1.0  # code, or a paragraph: not a diagram label
    return count, (right - left) / (x1 - x0)


def graphic_objects(
    objects: list[PageObject], lines: list[Line]
) -> tuple[list[Box], set[int], set[int], list[Box]]:
    """Split page objects into graphics and rules (7.3).

    Returns the graphic boxes (images, shadings, paths that draw a picture),
    the indexes of plain filled rectangles and raster images, and the rule
    boxes. A box behind text is neither: one whose text spans at least
    half its width (code, a callout, inline code), or one flush against
    another such box (shaded table cells). A box holding a short label and
    standing apart is a diagram node, and part of a picture.
    """
    # Character centres, not line centres: a box behind one word of a line
    # (inline code) holds that word's characters but not the line's centre.
    centers = sorted(
        ((ch.y0 + ch.y1) / 2, (ch.x0 + ch.x1) / 2, ch.x0, ch.x1, k, ln.mono >= 0.5)
        for k, ln in enumerate(lines)
        for ch in ln.chars
    )
    ys = [c[0] for c in centers]
    holders: list[tuple[PageObject, float]] = []
    others: list[PageObject] = []
    rules: list[Box] = []
    for obj in objects:
        if obj.kind == "path":
            if _is_rule(obj):
                rules.append(obj.box)
                continue
            if _white(obj.fill) and _white(obj.stroke):
                continue  # draws nothing visible on a white page
            boxlike = obj.rect or obj.segments <= tuning.BOXLIKE_MAX_SEGMENTS
            if boxlike:
                count, share = _text_in(obj.box, centers, ys)
                if count:
                    holders.append((obj, share))
                    continue
        others.append(obj)
    behind = _boxes_behind_text(holders)
    out: list[Box] = []
    plain_rects: set[int] = set()
    images: set[int] = set()
    for obj in others + [h for h, _ in holders if id(h) not in behind]:
        if obj.kind == "path" and obj.rect and obj.fill is not None:
            plain_rects.add(len(out))
        if obj.kind == "image":
            images.add(len(out))
        out.append(obj.box)
    return out, plain_rects, images, rules


def _boxes_behind_text(holders: list[tuple[PageObject, float]]) -> set[int]:
    behind = {id(obj) for obj, share in holders if share >= tuning.TEXT_BOX_SPAN}
    if len(holders) > tuning.CLUSTER_MAX_MERGE:
        return {id(obj) for obj, _ in holders}
    touch = tuning.CELL_TOUCH
    boxes = [obj.box for obj, _ in holders]
    order = sorted(range(len(boxes)), key=lambda k: boxes[k][0])
    for i, a in enumerate(order):
        ax0, ay0, ax1, ay1 = boxes[a]
        for b in order[i + 1 :]:
            bx0, by0, bx1, by1 = boxes[b]
            if bx0 > ax1 + touch:
                break
            dx = max(ax0, bx0) - min(ax1, bx1)
            dy = max(ay0, by0) - min(ay1, by1)
            if dx <= touch and dy <= touch:
                behind.add(id(holders[a][0]))
                behind.add(id(holders[b][0]))
    return behind


def cluster_boxes(boxes: list[Box], distance: float) -> list[tuple[Box, list[int]]]:
    """Connected components of boxes closer than ``distance``: union box and members.

    A grid of cells of side CLUSTER_CELL keeps the work near linear; boxes
    spanning very many cells are compared with every other such box.
    """
    n = len(boxes)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    cell = tuning.CLUSTER_CELL
    grid: dict[tuple[int, int], list[int]] = {}
    large: list[int] = []
    large_set: set[int] = set()
    for k, (x0, y0, x1, y1) in enumerate(boxes):
        cx0, cy0 = int((x0 - distance) // cell), int((y0 - distance) // cell)
        cx1, cy1 = int((x1 + distance) // cell), int((y1 + distance) // cell)
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > tuning.CLUSTER_MAX_CELLS:
            large.append(k)
            large_set.add(k)
            continue
        for gx in range(cx0, cx1 + 1):
            for gy in range(cy0, cy1 + 1):
                grid.setdefault((gx, gy), []).append(k)

    def near(a: Box, b: Box) -> bool:
        dx = max(a[0], b[0]) - min(a[2], b[2])
        dy = max(a[1], b[1]) - min(a[3], b[3])
        return dx <= distance and dy <= distance

    for members in grid.values():
        if len(members) > tuning.CLUSTER_MAX_PER_CELL:
            # Very many objects in one cell (a hatched area, a dense chart):
            # compare each only with its neighbours in x order. That may
            # miss a join, never makes a wrong one, and stays near linear.
            ordered = sorted(members, key=lambda k: (boxes[k][0], boxes[k][1]))
            for i, a in enumerate(ordered):
                for b in ordered[i + 1 : i + 1 + tuning.CLUSTER_NEIGHBOURS]:
                    if find(a) != find(b) and near(boxes[a], boxes[b]):
                        join(a, b)
            continue
        for i, a in enumerate(members):
            for b in members[i + 1 :]:
                if find(a) != find(b) and near(boxes[a], boxes[b]):
                    join(a, b)
    # Boxes spanning very many cells: compare with the clusters formed so
    # far (one union box each) rather than with every object.
    if large:
        clusters: dict[int, Box] = {}
        for k in range(n):
            if k in large_set:
                continue
            r = find(k)
            clusters[r] = union(clusters[r], boxes[k]) if r in clusters else boxes[k]
        large_clusters: list[tuple[int, Box]] = []
        for a in large:
            hit = None
            for idx, (rep, box) in enumerate(large_clusters):
                if near(boxes[a], box):
                    join(a, rep)
                    large_clusters[idx] = (rep, union(box, boxes[a]))
                    hit = idx
                    break
            if hit is None:
                if len(large_clusters) >= tuning.CLUSTER_MAX_MERGE:
                    continue
                large_clusters.append((a, boxes[a]))
        for rep, box in large_clusters:
            for r, cbox in clusters.items():
                if near(box, cbox):
                    join(rep, r)
    groups: dict[int, Box] = {}
    members: dict[int, list[int]] = {}
    for k in range(n):
        r = find(k)
        groups[r] = union(groups[r], boxes[k]) if r in groups else boxes[k]
        members.setdefault(r, []).append(k)
    return _merge_overlapping([(groups[r], members[r]) for r in groups], distance)


def _merge_overlapping(clusters: list[tuple[Box, list[int]]], distance: float):
    """Merge cluster boxes that overlap or touch (their members may not)."""
    if len(clusters) > tuning.CLUSTER_MAX_MERGE:
        return clusters
    changed = True
    while changed:
        changed = False
        out: list[tuple[Box, list[int]]] = []
        for box, members in sorted(clusters):
            for k, (other, other_members) in enumerate(out):
                dx = max(box[0], other[0]) - min(box[2], other[2])
                dy = max(box[1], other[1]) - min(box[3], other[3])
                if dx <= distance and dy <= distance:
                    out[k] = (union(other, box), other_members + members)
                    changed = True
                    break
            else:
                out.append((box, members))
        clusters = out
    return clusters


def _attach_rules(clusters, rules: list[Box], distance: float):
    """A rule touching a picture is part of it (a connector, an axis)."""
    if not clusters or not rules or len(clusters) * len(rules) > tuning.RULE_ATTACH_WORK:
        return clusters
    out = []
    for box, members in clusters:
        grown = box
        for r in rules:
            dx = max(r[0], box[0]) - min(r[2], box[2])
            dy = max(r[1], box[1]) - min(r[3], box[3])
            if dx <= distance and dy <= distance:
                grown = union(grown, r)
        out.append((grown, members))
    return _merge_overlapping(out, distance)


def _inside_any(box: Box, regions: list[Box]) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1 for r in regions)


def _split_corner_images(
    clusters: list[tuple[Box, list[int]]], boxes: list[Box], images: set[int]
) -> Iterator[tuple[Box, list[int]]]:
    """Keep two large raster images separate when only their corners meet."""
    for box, members in clusters:
        if len(members) == 2 and all(k in images for k in members):
            a, b = (boxes[k] for k in members)
            width = min(a[2] - a[0], b[2] - b[0])
            height = min(a[3] - a[1], b[3] - b[1])
            overlap_x = min(a[2], b[2]) - max(a[0], b[0])
            overlap_y = min(a[3], b[3]) - max(a[1], b[1])
            if (
                min(width, height) >= tuning.CLUSTER_MIN_SIDE
                and overlap_x < tuning.RASTER_CORNER_SHARE * width
                and overlap_y < tuning.RASTER_CORNER_SHARE * height
            ):
                yield a, [members[0]]
                yield b, [members[1]]
                continue
        yield box, members


def find_figures(
    page: int,
    width: float,
    height: float,
    objects: list[PageObject],
    lines: list[Line],
    text_visible: bool = True,
    body: float = 10.0,
    tables: list[Box] | None = None,
) -> list[Figure]:
    """Figure regions of one page; marks the text lines inside them.

    Objects inside a table (its rules and shaded cells) are not graphics.
    """
    body_lines = [ln for ln in lines if not ln.role]
    if tables:
        objects = [o for o in objects if not _inside_any(o.box, tables)]
    boxes, plain_rects, images, rules = graphic_objects(objects, body_lines)
    if not boxes:
        return []
    page_area = width * height
    visible_text = text_visible and any(ln.chars for ln in lines)
    figures: list[Figure] = []
    clusters = cluster_boxes(boxes, tuning.CLUSTER_MERGE_DISTANCE)
    clusters = _attach_rules(clusters, rules, tuning.CLUSTER_MERGE_DISTANCE)
    for box, members in _split_corner_images(clusters, boxes, images):
        x0, y0, x1, y1 = box
        thin, long = sorted((x1 - x0, y1 - y0))
        if (
            len(members) == 1
            and members[0] in plain_rects
            and thin < tuning.CLUSTER_MIN_SIDE
            and long >= tuning.BAR_MIN_RATIO * thin
        ):
            continue  # one coloured bar (a band across the page), not a picture
        w, h = x1 - x0, y1 - y0
        if w < tuning.CLUSTER_MIN_SIDE and h < tuning.CLUSTER_MIN_SIDE:
            continue
        if w < tuning.FIGURE_MIN_THICKNESS or h < tuning.FIGURE_MIN_THICKNESS:
            continue
        if w * h > tuning.CLUSTER_MAX_PAGE_SHARE * page_area and visible_text:
            continue
        figures.append(Figure(page, box))
    # Text lines printed over a figure are its content (labels). Invisible
    # text kept on a page without visible text (an OCR layer over a scan)
    # stays readable text instead.
    for line in body_lines if text_visible else []:
        if line.size >= body * tuning.HEADING_SIZE_RATIO or (
            len(line.text) >= tuning.FIGURE_LABEL_MAX_CHARS and line.size >= body * 0.95
        ):
            # A heading or a line of prose printed over a picture uses the
            # picture as a background; it is not a label of the figure.
            continue
        area = max(1e-6, (line.right - line.left) * (line.bottom - line.top))
        best = None
        best_cover = tuning.FIGURE_LINE_COVER
        for fig in figures:
            cover = intersection(fig.box, line.box) / area
            if cover > best_cover:
                best, best_cover = fig, cover
        if best is not None:
            best.lines.append(line)
            line.role = "figure"
    for fig in figures:
        prose = [ln for ln in fig.lines if ln.size >= body * 0.95]
        if len(prose) > tuning.FIGURE_MAX_BODY_LINES:
            # Many lines of body text: the graphic is a background behind
            # text, and that text is not a set of labels.
            for line in prose:
                line.role = None
            fig.lines = [ln for ln in fig.lines if ln.role == "figure"]
        for line in fig.lines:
            fig.box = union(fig.box, line.box)
        # Labels may hang off the page; a figure box stays on it.
        x0, y0, x1, y1 = fig.box
        fig.box = (max(x0, 0.0), max(y0, 0.0), min(x1, width), min(y1, height))
    return figures


def drop_repeated(figures_by_page: list[list[Figure]], heights: list[float]) -> None:
    """Logos and banners repeated in the header or footer band are not figures (7.9)."""
    count = len(figures_by_page)
    if count < 3:
        return
    needed = max(tuning.FURNITURE_MIN_PAGES, round(tuning.FURNITURE_MIN_SHARE * count + 0.49))
    seen: dict[tuple[int, int, int, int], set[int]] = {}
    for k, figs in enumerate(figures_by_page):
        band = heights[k] * tuning.FURNITURE_BAND
        for fig in figs:
            x0, y0, x1, y1 = fig.box
            if y1 <= band or y0 >= heights[k] - band:
                key = tuple(round(v / tuning.FURNITURE_Y_TOLERANCE) for v in fig.box)
                seen.setdefault(key, set()).add(k)  # type: ignore[arg-type]
    repeated = {key for key, pages in seen.items() if len(pages) >= needed}
    if not repeated:
        return
    for figs in figures_by_page:
        keep = []
        for fig in figs:
            key = tuple(round(v / tuning.FURNITURE_Y_TOLERANCE) for v in fig.box)
            if key in repeated:
                for line in fig.lines:
                    line.role = None
                continue
            keep.append(fig)
        figs[:] = keep


def caption_like(text: str) -> bool:
    return bool(CAPTION_START.match(text.strip()))
