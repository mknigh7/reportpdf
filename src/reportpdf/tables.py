"""Stages 7.3 (rules and grids) and 7.8 (tables)."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

from . import tuning
from .geometry import Box, union
from .lines import Char, Line, make_line
from .load import FontInfo, PageObject
from .order import rows as line_rows

TABLE_CAPTION = re.compile(r"^table\s*(\d+|[ivxlc]+\b|:)", re.IGNORECASE)


@dataclass(slots=True)
class Table:
    """A table on one page: cells as lists of lines, row by row."""

    page: int
    box: Box
    cells: list[list[list[Line]]]
    lines: list[Line] = field(default_factory=list)
    col_edges: list[float] = field(default_factory=list)
    merged: bool = False
    header_rows: int = 0
    # Later pages of a table continued across page breaks.
    continuation: list[Table] = field(default_factory=list)
    # A first row that is one cell across the table: its title, written as a
    # paragraph before it.
    title: list[Line] = field(default_factory=list)

    @property
    def top(self) -> float:
        return self.box[1]


# ---------------------------------------------------------------------------
# Rules and grids (7.3)
# ---------------------------------------------------------------------------


def _merge_fills(objects: list[PageObject]) -> list[tuple[Box, bool, float]]:
    """Rectangles as (box, stroked only, stroke width), with touching filled
    boxes of one colour merged: the edge between them is not drawn."""
    out: list[tuple[Box, bool, float]] = []
    fills: dict[int, list[Box]] = {}
    for obj in objects:
        if obj.kind != "path" or not obj.rect:
            continue
        if obj.fill is not None and obj.stroke is None:
            if min((obj.fill >> 24) & 255, (obj.fill >> 16) & 255, (obj.fill >> 8) & 255) >= (
                tuning.WHITE_LEVEL
            ):
                continue  # a white fill draws no edge on a white page
            fills.setdefault(obj.fill, []).append(obj.box)
        else:
            out.append((obj.box, obj.fill is None, obj.stroke_width))
    tol = tuning.FILL_MERGE
    for boxes in fills.values():
        for axis in (0, 1):
            # Merge along y (axis 0: same x-extent) then along x (axis 1).
            if axis == 0:
                boxes.sort(key=lambda b: (round(b[0]), round(b[2]), b[1]))
            else:
                boxes.sort(key=lambda b: (round(b[1]), round(b[3]), b[0]))
            merged: list[Box] = []
            for b in boxes:
                if merged:
                    m = merged[-1]
                    if axis == 0:
                        same = abs(m[0] - b[0]) <= tol and abs(m[2] - b[2]) <= tol
                        touch = -tol <= b[1] - m[3] <= tol
                    else:
                        same = abs(m[1] - b[1]) <= tol and abs(m[3] - b[3]) <= tol
                        touch = -tol <= b[0] - m[2] <= tol
                    if same and touch:
                        merged[-1] = union(m, b)
                        continue
                merged.append(b)
            boxes = merged
        # A box inside another of the same colour draws no edge of its own.
        if len(boxes) <= tuning.CLUSTER_MAX_MERGE:
            boxes = [
                b
                for i, b in enumerate(boxes)
                if not any(
                    j != i
                    and o[0] - tol <= b[0]
                    and o[1] - tol <= b[1]
                    and b[2] <= o[2] + tol
                    and b[3] <= o[3] + tol
                    and (o != b or j < i)
                    for j, o in enumerate(boxes)
                )
            ]
        out.extend((b, False, 0.0) for b in boxes)
    return out


def _hugs_words(box: Box, lines: list[Line]) -> bool:
    """A shade hugging words on one line: an inline highlight, not a cell."""
    x0, y0, x1, y1 = box
    inside = [
        ln
        for ln in lines
        if y0 - 1 <= (ln.top + ln.bottom) / 2 <= y1 + 1 and ln.right > x0 and ln.left < x1
    ]
    rows = {round(ln.baseline) for ln in inside}
    if len(rows) != 1:
        return False
    size = max(ln.size for ln in inside)
    if y1 - y0 > tuning.HIGHLIGHT_MAX_LINES * size * 1.2:
        return False
    chars = [ch for ln in inside for ch in ln.chars if x0 <= (ch.x0 + ch.x1) / 2 <= x1]
    if not chars:
        return False
    span = max(ch.x1 for ch in chars) - min(ch.x0 for ch in chars)
    return span >= tuning.HIGHLIGHT_HUG * (x1 - x0)


def segments(
    objects: list[PageObject], lines: list[Line] | None = None
) -> tuple[list[tuple], list[tuple]]:
    """Horizontal (y, x0, x1) and vertical (x, y0, y1) ruling segments."""
    hs: list[tuple[float, float, float]] = []
    vs: list[tuple[float, float, float]] = []
    if objects:
        # A box covering most of the page (a background, a page border) is
        # not part of any table.
        page_w = max(o.box[2] for o in objects)
        page_h = max(o.box[3] for o in objects)
        objects = [
            o
            for o in objects
            if (o.box[2] - o.box[0]) * (o.box[3] - o.box[1])
            < tuning.CLUSTER_MAX_PAGE_SHARE * page_w * page_h
        ]
    thick = tuning.RULE_MAX_THICKNESS
    lines = lines or []
    by_top = sorted(lines, key=lambda ln: ln.top)
    tops = [ln.top for ln in by_top]
    for box, stroked, width in _merge_fills(objects):
        x0, y0, x1, y1 = box
        if not stroked and lines:
            lo = bisect.bisect_left(tops, y0 - tuning.MAX_PLAUSIBLE_SIZE)
            hi = bisect.bisect_right(tops, y1)
            if hi - lo <= tuning.HOLDS_TEXT_SCAN and _hugs_words(box, by_top[lo:hi]):
                continue
        w, h = x1 - x0, y1 - y0
        pad = width if stroked else 0.0
        if h - pad < thick and w >= tuning.RULE_MIN_LENGTH:
            hs.append(((y0 + y1) / 2, x0, x1))
        elif w - pad < thick and h >= tuning.RULE_MIN_LENGTH:
            vs.append(((x0 + x1) / 2, y0, y1))
        elif w >= tuning.RULE_MIN_LENGTH and h >= tuning.RULE_MIN_LENGTH:
            # A stroked or filled box: its edges bound cells.
            hs.extend([(y0, x0, x1), (y1, x0, x1)])
            vs.extend([(x0, y0, y1), (x1, y0, y1)])
        if len(hs) > tuning.MAX_RULE_SEGMENTS or len(vs) > tuning.MAX_RULE_SEGMENTS:
            return [], []
    return hs, vs


def _cluster(values: list[float], tol: float) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if out and v - out[-1] <= tol:
            continue
        out.append(v)
    return out


def grids(
    objects: list[PageObject], lines: list[Line] | None = None
) -> list[tuple[list[float], list[float], list, list]]:
    """Connected sets of crossing segments that form at least 2 by 2 cells.

    Each grid is (row edges ys, column edges xs, horizontal segments,
    vertical segments).
    """
    hs, vs = segments(objects, lines)
    if not hs:
        return []
    tol = tuning.GRID_TOLERANCE
    n_h = len(hs)
    parent = list(range(n_h + len(vs)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    order = sorted(range(len(vs)), key=lambda k: vs[k][0])
    xs_sorted = [vs[k][0] for k in order]
    work = 0
    for i, (y, x0, x1) in enumerate(hs):
        lo = bisect.bisect_left(xs_sorted, x0 - tol)
        hi = bisect.bisect_right(xs_sorted, x1 + tol)
        work += hi - lo
        if work > tuning.MAX_GRID_WORK:
            return []
        for k in order[lo:hi]:
            _, v0, v1 = vs[k]
            if v0 - tol <= y <= v1 + tol:
                ra, rb = find(i), find(n_h + k)
                if ra != rb:
                    parent[ra] = rb
    comps: dict[int, tuple[list, list]] = {}
    for i, h in enumerate(hs):
        comps.setdefault(find(i), ([], []))[0].append(h)
    for k, v in enumerate(vs):
        comps.setdefault(find(n_h + k), ([], []))[1].append(v)
    out = []
    for comp_h, comp_v in comps.values():
        if not comp_h or not comp_v:
            continue
        left = min(min(h[1] for h in comp_h), min(v[0] for v in comp_v))
        right = max(max(h[2] for h in comp_h), max(v[0] for v in comp_v))
        top = min(min(h[0] for h in comp_h), min(v[1] for v in comp_v))
        bottom = max(max(h[0] for h in comp_h), max(v[2] for v in comp_v))
        ys = _cluster([top, bottom] + [h[0] for h in comp_h], tuning.GRID_EDGE_MERGE)
        xs = _cluster([left, right] + [v[0] for v in comp_v], tuning.GRID_EDGE_MERGE)
        if len(ys) >= 3 and len(xs) >= 3:
            out.append((ys, xs, comp_h, comp_v))
    # Stacks of horizontal rules with no verticals: rows from the rules,
    # columns found later from the text (xs is None).
    in_grid = {id(h) for _, _, comp_h, _ in out for h in comp_h}
    out.extend(_rule_stacks([h for h in hs if id(h) not in in_grid]))
    return out


def _rule_stacks(hs: list[tuple]) -> list[tuple]:
    """Runs of horizontal rules of the same extent.

    A run of at least three is a stack of rows. A run of one or two is a
    separator stack: rules drawn only between rows, so the first and last
    rows lie outside it (a key/value table of two or three rows); its rows
    are decided in ruled_tables, from the text.
    """
    tol = tuning.BORDERLESS_ALIGN
    groups: dict[tuple[int, int], list[tuple]] = {}
    for h in hs:
        groups.setdefault((round(h[1] / tol), round(h[2] / tol)), []).append(h)
    out = []
    for members in groups.values():
        members.sort()
        run = [members[0]]
        for h in members[1:]:
            if h[0] - run[-1][0] <= tuning.MAX_ROW_HEIGHT:
                if h[0] - run[-1][0] > tuning.GRID_EDGE_MERGE:
                    run.append(h)
                continue
            out.append(_stack(run))
            run = [h]
        out.append(_stack(run))
    return out


def _stack(run: list[tuple]) -> tuple:
    ys = [h[0] for h in run]
    x0 = min(h[1] for h in run)
    x1 = max(h[2] for h in run)
    separators = len(run) < 3
    return (ys, None, run, [(x0, ys[0], ys[-1]), (x1, ys[0], ys[-1])], (x0, x1), separators)


def _separator_rows(ys: list[float], x0: float, x1: float, lines: list[Line]) -> list[float] | None:
    """Row edges for a separator stack: one row above its first rule and one
    below its last, each holding text printed right against the rule."""
    near = [ln for ln in lines if not ln.role and x0 - 1 <= ln.left and ln.right <= x1 + 1]
    above = [ln for ln in near if ys[0] - 2 * ln.size <= ln.bottom <= ys[0]]
    below = [ln for ln in near if ys[-1] <= ln.top <= ys[-1] + 2 * ln.size]
    if not above or not below:
        return None
    if len(ys) >= 2:
        pitch = ys[1] - ys[0]
    else:
        pitch = max(ys[0] - min(ln.top for ln in above), max(ln.bottom for ln in below) - ys[0])
    pitch += 1
    # The table stands apart: a line just a leading away from its outer rows
    # means the rule crosses running text (prose), not a table.
    first = min(ln.top for ln in above)
    last = max(ln.bottom for ln in below)
    for ln in near:
        gap = tuning.SEPARATOR_MIN_GAP * ln.size
        if first - gap < ln.bottom <= first or last <= ln.top < last + gap:
            return None
    return [ys[0] - pitch, *ys, ys[-1] + pitch]


def text_columns(region: Box, ys: list[float], lines: list[Line]) -> list[float] | None:
    """Column edges of a region from where its rows' text segments start.

    Segments split at gaps over TEXT_COLUMN_GAP sizes; a start recurring
    (within BORDERLESS_ALIGN points) in at least half the rows is a column.
    """
    x0, y0, x1, y1 = region
    inside = [
        ln
        for ln in lines
        if x0 - 1 <= (ln.left + ln.right) / 2 <= x1 + 1
        and y0 - 1 <= (ln.top + ln.bottom) / 2 <= y1 + 1
    ]
    if not inside:
        return None
    starts: list[tuple[float, int]] = []
    rows_with_text = set()
    for ln in inside:
        r = _locate(ys, (ln.top + ln.bottom) / 2)
        rows_with_text.add(r)
        chars = sorted(ln.chars, key=lambda ch: ch.x0)
        starts.append((chars[0].x0, r))
        for prev, ch in zip(chars, chars[1:], strict=False):
            if ch.x0 - prev.x1 > tuning.TEXT_COLUMN_GAP * ln.size:
                starts.append((ch.x0, r))
    starts.sort()
    clusters: list[list[tuple[float, int]]] = []
    for x, r in starts:
        if clusters and x - clusters[-1][0][0] <= tuning.BORDERLESS_ALIGN:
            clusters[-1].append((x, r))
        else:
            clusters.append([(x, r)])
    needed = max(2, (len(rows_with_text) + 1) // 2)
    edges = [x0]
    for cl in clusters:
        position = min(x for x, _ in cl) - 1
        if len({r for _, r in cl}) >= needed and position > edges[-1] + tuning.GRID_SLIVER:
            edges.append(position)
    edges.append(x1)
    return edges if len(edges) >= 3 else None


class _SegIndex:
    """Segments sorted by position, for coverage queries near one position."""

    def __init__(self, segs: list[tuple]) -> None:
        self.segs = sorted(segs)
        self.keys = [s[0] for s in self.segs]

    def covered(self, pos: float, a: float, b: float) -> bool:
        """Whether segments at ``pos`` cover most of the span [a, b]."""
        tol = tuning.GRID_EDGE_MERGE
        lo = bisect.bisect_left(self.keys, pos - tol)
        hi = bisect.bisect_right(self.keys, pos + tol)
        total = 0.0
        for _, s0, s1 in self.segs[lo:hi]:
            if s1 > a and s0 < b:
                total += min(b, s1) - max(a, s0)
                if total >= tuning.GRID_COVER * (b - a):
                    return True
        return False


# ---------------------------------------------------------------------------
# Building tables
# ---------------------------------------------------------------------------


def _locate(edges: list[float], v: float) -> int:
    k = bisect.bisect_right(edges, v) - 1
    return min(max(k, 0), len(edges) - 2)


def _fill_cells(
    page: int,
    lines: list[Line],
    ys: list[float],
    xs: list[float],
    root,
    fonts: list[FontInfo],
    by_segment: bool = False,
) -> list[list[list[Line]]]:
    """Assign every character of ``lines`` to a cell by its centre.

    ``root((r, c))`` maps a cell to the cell holding a merged span's text.
    Characters outside the edges go to the nearest cell, so none is lost.
    With ``by_segment`` (columns found from text, not drawn), each run of
    characters between wide gaps goes whole to the column where it starts,
    so no word is cut.
    """
    n_rows, n_cols = len(ys) - 1, len(xs) - 1
    cells: list[list[list[Line]]] = [[[] for _ in range(n_cols)] for _ in range(n_rows)]
    for line in sorted(lines, key=lambda ln: (ln.baseline, ln.left)):
        parts: dict[tuple[int, int], list[Char]] = {}
        if by_segment:
            r = _locate(ys, (line.top + line.bottom) / 2)
            for seg in text_segments(line):
                c = _locate(xs, seg[0].x0 + 0.5)
                parts.setdefault(root((r, c)), []).extend(seg)
        for ch in line.chars if not by_segment else ():
            r = _locate(ys, (ch.y0 + ch.y1) / 2)
            c = _locate(xs, (ch.x0 + ch.x1) / 2)
            parts.setdefault(root((r, c)), []).append(ch)
        for (r, c), chars in parts.items():
            part = make_line(page, chars, fonts, line.upright)
            part.shade = line.shade  # a filled header stays filled
            cells[r][c].append(part)
    return cells


def text_segments(line: Line) -> list[list[Char]]:
    """Runs of a line's characters between gaps over TEXT_COLUMN_GAP sizes."""
    chars = sorted(line.chars, key=lambda ch: (ch.x0, ch.index))
    segs = [[chars[0]]] if chars else []
    for prev, ch in zip(chars, chars[1:], strict=False):
        if ch.x0 - prev.x1 > tuning.TEXT_COLUMN_GAP * line.size:
            segs.append([ch])
        else:
            segs[-1].append(ch)
    return segs


def _split_spaced_rows(cells: list[list[list[Line]]]) -> list[list[list[Line]]]:
    """Split a ruled row into the records printed in it, by geometry only.

    A key and value frame with no rules between its records (Filename, MD5,
    SHA256 in one box) is one grid row. It is split at a baseline only when
    every filled cell of the row starts a line there, and each of those
    lines is at least ROW_SPLIT_PITCH font sizes below the line before it in
    its cell: wider than the leading of a wrapped cell, whose lines stay
    joined (rule 7). A cell's lines between two split baselines stay
    together. The wording of the text plays no part.
    """
    out: list[list[list[Line]]] = []
    for row in cells:
        filled = [sorted(cell, key=lambda ln: ln.baseline) for cell in row if cell]
        # Records fill most of their columns. Requiring half bounds the cells
        # a split makes to twice the row's lines (no quadratic blow-up in a
        # sparse wide row).
        if len(filled) < 2 or 2 * len(filled) < len(row) or all(len(cell) == 1 for cell in filled):
            out.append(row)
            continue
        bases = [[ln.baseline for ln in cell] for cell in filled]
        splits: list[float] = []
        for ln in filled[0][1:]:
            b = ln.baseline
            tol = tuning.BASELINE_TOLERANCE * ln.size
            ok = True
            for cell, base in zip(filled, bases, strict=True):
                lo = bisect.bisect_left(base, b - tol)
                hi = bisect.bisect_right(base, b + tol)
                if hi - lo != 1 or lo == 0:
                    ok = False
                    break
                here, before = cell[lo], cell[lo - 1]
                if here.baseline - before.baseline < tuning.ROW_SPLIT_PITCH * max(
                    here.size, before.size
                ):
                    ok = False
                    break
            if ok:
                splits.append(b - tol)
        if not splits:
            out.append(row)
            continue
        pieces: list[list[list[Line]]] = [[[] for _ in row] for _ in range(len(splits) + 1)]
        for c, cell in enumerate(row):
            for ln in cell:
                pieces[bisect.bisect_right(splits, ln.baseline)][c].append(ln)
        out.extend(pieces)
    return out


def _drop_slivers(cells, ys: list[float], xs: list[float]):
    """Remove empty rows and columns narrower than GRID_SLIVER: the gap
    between a cell's border and its inset shading, not a column."""
    n_rows, n_cols = len(cells), len(cells[0]) if cells else 0
    keep_cols = [
        c
        for c in range(n_cols)
        if xs[c + 1] - xs[c] >= tuning.GRID_SLIVER or any(cells[r][c] for r in range(n_rows))
    ]
    keep_rows = [
        r
        for r in range(n_rows)
        if ys[r + 1] - ys[r] >= tuning.GRID_SLIVER or any(cells[r][c] for c in range(n_cols))
    ]
    cells = [[cells[r][c] for c in keep_cols] for r in keep_rows]
    edges = [xs[c] for c in keep_cols] + [xs[keep_cols[-1] + 1]] if keep_cols else xs
    return cells, edges


def _segments_fit(
    lines: list[Line], xs: list[float], share: float = tuning.TEXT_COLUMN_CROSSING
) -> bool:
    """Text columns hold when few text segments run across a column edge.

    Prose lines are one long segment each and cross every edge.
    """
    total = crossing = 0
    for ln in lines:
        for seg in text_segments(ln):
            total += 1
            inner = [x for x in xs[1:-1] if seg[0].x0 + 0.5 < x < max(c.x1 for c in seg) - 0.5]
            crossing += bool(inner)
    return total > 0 and crossing <= share * total


def _touches(a: Box, b: Box) -> bool:
    return a[0] <= b[2] + 1 and b[0] <= a[2] + 1 and a[1] <= b[3] + 1 and b[1] <= a[3] + 1


def _contains(outer: Box, box: Box) -> bool:
    return (
        outer[0] - 1 <= box[0]
        and outer[1] - 1 <= box[1]
        and box[2] <= outer[2] + 1
        and box[3] <= outer[3] + 1
    )


def _grid_box(grid) -> Box:
    ys, xs = grid[0], grid[1]
    if xs is None:
        x0, x1 = grid[4]
        return (x0, ys[0], x1, ys[-1])
    return (xs[0], ys[0], xs[-1], ys[-1])


def ruled_tables(
    page: int,
    objects: list[PageObject],
    lines: list[Line],
    fonts: list[FontInfo],
    page_w: float = 1e9,
    page_h: float = 1e9,
) -> list[Table]:
    """7.8.1: tables from ruled grids."""
    out: list[Table] = []
    upright = [ln for ln in lines if ln.upright]
    found = grids(objects, upright)
    boxes = [_grid_box(g) for g in found]
    # A grid inside another grid's area is a nested table: the outer table is
    # written as text (rule 7), with the inner grid's text in its cell.
    if len(boxes) > tuning.MAX_GRIDS_PER_PAGE:
        return []
    # Separator stacks (one or two rules, not yet checked against the text)
    # take no part in nesting: decorative rules round a grid, or an
    # underline in a cell, are not tables. One touching a grid is dropped.
    sep = {k for k, g in enumerate(found) if len(g) > 5 and g[5]}
    inner = {
        i
        for i, a in enumerate(boxes)
        for j, b in enumerate(boxes)
        if i != j and i not in sep and j not in sep and a != b and _contains(b, a)
    }
    nested = {
        j
        for j, b in enumerate(boxes)
        if j not in sep
        and any(i in inner and i != j and _contains(b, boxes[i]) for i in range(len(boxes)))
    }
    for k, grid in enumerate(found):
        if k in inner:
            continue
        if k in sep and any(
            _touches(boxes[k], boxes[j]) for j in range(len(boxes)) if j not in sep
        ):
            continue
        ys, xs, hs, vs = grid[:4]
        separators = len(grid) > 5 and grid[5]
        if xs is None:
            x0, x1 = grid[4]
            if separators:
                ys = _separator_rows(ys, x0, x1, upright)
                if ys is None:
                    continue
            region = (x0, ys[0], x1, ys[-1])
            xs = text_columns(region, ys, [ln for ln in upright if not ln.role])
            if xs is None:
                continue
            # Columns from text have no drawn edges; nothing is merged.
            vs = [(x, ys[0], ys[-1]) for x in xs]
            from_text = True
        else:
            from_text = False
        n_rows, n_cols = len(ys) - 1, len(xs) - 1
        box = (xs[0], ys[0], xs[-1], ys[-1])
        inside = [
            ln
            for ln in lines
            if (
                not ln.role
                # A date or number wholly within a drawn grid can be a cell
                # even when the furniture pass marked it at the page edge.
                or (
                    not from_text
                    and ln.role in ("header", "footer", "page_number")
                    and _contains(box, ln.box)
                )
            )
            and box[0] - 1 <= (ln.left + ln.right) / 2 <= box[2] + 1
            and box[1] - 1 <= (ln.top + ln.bottom) / 2 <= box[3] + 1
        ]
        if not inside or n_rows * n_cols > tuning.MAX_GRID_CELLS:
            continue
        # In a table each printed line sits in one cell; prose with shaded
        # words (inline code) runs across the edges those shades make.
        if not from_text and not _segments_fit(inside, xs, tuning.GRID_MAX_CROSSING):
            continue
        if from_text:
            # Prose under the top rule (an introducing sentence) runs across
            # the columns; it is not part of the table.
            top_rows = sorted(inside, key=lambda ln: ln.top)
            lead = []
            for ln in top_rows:
                segs = text_segments(ln)
                if len(segs) == 1 and any(
                    segs[0][0].x0 + 0.5 < x < max(c.x1 for c in segs[0]) - 0.5 for x in xs[1:-1]
                ):
                    lead.append(ln)
                    continue
                break
            if lead:
                cut = max(ln.bottom for ln in lead)
                inside = [ln for ln in inside if ln not in lead]
                ys = [cut] + [y for y in ys if y > cut + 1]
                if len(ys) < 3:
                    continue
                n_rows = len(ys) - 1
                box = (box[0], ys[0], box[2], box[3])
        if from_text and not _segments_fit(inside, xs):
            continue
        if from_text:
            # A row in heading-size text ends the table: rules running on
            # below it belong to the next section's table.
            sizes = sorted(ln.size for ln in inside)
            usual = sizes[len(sizes) // 2]
            first_bottom = ys[1]
            cut = min(
                (
                    ln.top
                    for ln in inside
                    if ln.size >= usual * tuning.HEADING_SIZE_RATIO and ln.top > first_bottom
                ),
                default=None,
            )
            if cut is not None:
                ys = [y for y in ys if y <= cut + 1]
                if len(ys) < 3:
                    continue
                inside = [ln for ln in inside if (ln.top + ln.bottom) / 2 < ys[-1]]
                n_rows = len(ys) - 1
                box = (box[0], ys[0], box[2], ys[-1])
        h_index, v_index = _SegIndex(hs), _SegIndex(vs)
        # Merged cells: an inner edge with no rule along it joins two cells.
        parent = {(r, c): (r, c) for r in range(n_rows) for c in range(n_cols)}

        def find(cell, parent=parent):
            while parent[cell] != cell:
                cell = parent[cell]
            return cell

        merged = False
        for r in range(n_rows):
            for c in range(1, n_cols):
                if not v_index.covered(xs[c], ys[r], ys[r + 1]):
                    a, b = find((r, c - 1)), find((r, c))
                    if a != b:
                        parent[max(a, b)] = min(a, b)
                        merged = True
        for r in range(1, n_rows):
            for c in range(n_cols):
                if not h_index.covered(ys[r], xs[c], xs[c + 1]):
                    a, b = find((r - 1, c)), find((r, c))
                    if a != b:
                        parent[max(a, b)] = min(a, b)
                        merged = True
        cells = _fill_cells(page, inside, ys, xs, find, fonts, by_segment=from_text)
        text_cols = sum(
            1 for c in range(n_cols) if sum(1 for r in range(n_rows) if cells[r][c]) >= 2
        )
        if text_cols < 2:
            # Rules across but no column edges drawn (or only a frame): the
            # columns come from the text.
            columns = text_columns(box, ys, [ln for ln in upright if not ln.role])
            if columns is None:
                continue
            xs = columns
            n_cols = len(xs) - 1
            if not _segments_fit(inside, columns):
                continue
            parent.clear()
            parent.update({(r, c): (r, c) for r in range(n_rows) for c in range(n_cols)})
            merged = False
            from_text = True
            cells = _fill_cells(page, inside, ys, xs, find, fonts, by_segment=True)
        rows_idx = list(range(n_rows))
        title: list[Line] = []
        spans_row = n_rows > 1 and len({find((0, c)) for c in range(n_cols)}) == 1
        if from_text and n_rows > 1:
            # Without drawn edges, a first row holding one cell's text above
            # a fuller row is the table's title.
            first = sum(1 for cell in cells[0] if cell)
            second = sum(1 for cell in cells[1] if cell)
            spans_row = first == 1 and second >= 2
        if spans_row and n_cols > 1:
            # A first row that is one cell across the table is its title.
            title = [ln for cell in cells[0] for ln in cell]
            rows_idx = rows_idx[1:]
        # Rows and columns with no text at all carry nothing (the strip
        # between a border and inset shading, an empty margin column).
        keep_rows = [r for r in rows_idx if any(cells[r][c] for c in range(n_cols))]
        keep_cols = [c for c in range(n_cols) if any(cells[r][c] for r in keep_rows)]
        kept = {(r, c) for r in keep_rows for c in keep_cols}
        roots = [find(cell) for cell in kept]
        merged = len(roots) != len(set(roots)) or any(root not in kept for root in roots)
        cells = [[cells[r][c] for c in keep_cols] for r in keep_rows]
        edges = [xs[c] for c in keep_cols]
        # A ruled row is one row: its cells' printed lines join (rule 7),
        # even when every column wraps alike.
        filled_rows = sum(1 for row in cells if sum(1 for cell in row if cell) >= 2)
        if filled_rows < tuning.TABLE_MIN_FILLED_ROWS:
            continue  # boxes drawn round text are not a table
        if separators and (filled_rows < len(cells) or len(cells) != len(ys) - 1):
            continue  # with rules only between rows, every row must be full
        filled = [cell for row in cells for cell in row if cell]
        long_cells = sum(1 for cell in filled if len(cell) >= tuning.LAYOUT_CELL_LINES)
        page_sized = (
            box[2] - box[0] >= tuning.LAYOUT_PAGE_SHARE * page_w
            and box[3] - box[1] >= tuning.LAYOUT_PAGE_SHARE * page_h
        )
        if page_sized or (len(cells) <= 3 and long_cells * 2 >= len(filled)):
            continue  # boxes laying out a page or prose (slides, web pages)
        xs = edges
        for ln in inside:
            ln.role = "table"
        if k in nested:
            merged = True
        if not merged:
            cells = _split_spaced_rows(cells)
            box = _extend_down(page, box, ys, xs, cells, inside, upright, fonts)
        out.append(Table(page, box, cells, inside, xs, merged, title=title))
    return out


def _extend_down(page, box, ys, xs, cells, inside, lines, fonts) -> Box:
    """Add rows printed just under a table, in its columns (an unshaded last
    row of a table whose rows are told apart by alternate shading)."""
    heights = [b - a for a, b in zip(ys, ys[1:], strict=False)]
    row_h = sorted(heights)[len(heights) // 2] if heights else 0
    edges = xs + [box[2]]
    bottom = box[3]
    free = sorted((ln for ln in lines if not ln.role), key=lambda ln: ln.top)
    while True:
        below = [ln for ln in free if not ln.role and bottom - 1 <= ln.top <= bottom + row_h]
        if not below:
            return box
        row_lines = [ln for ln in free if not ln.role and abs(ln.baseline - below[0].baseline) <= 2]
        if any(ln.left < box[0] - 2 or ln.right > box[2] + 2 for ln in row_lines):
            return box
        cols: dict[int, list[Char]] = {}
        for ln in row_lines:
            spans = {_locate(edges, (ch.x0 + ch.x1) / 2) for ch in ln.chars}
            if len(spans) != 1:
                return box  # a line across columns: prose, not a row
            cols.setdefault(spans.pop(), []).extend(ln.chars)
        if len(cols) < 2:
            return box
        cells.append(
            [[make_line(page, cols[c], fonts, True)] if c in cols else [] for c in range(len(xs))]
        )
        for ln in row_lines:
            ln.role = "table"
            inside.append(ln)
        bottom = max(ln.bottom for ln in row_lines)
        box = (box[0], box[1], box[2], bottom)


def _row_segments(row: list[Line], fonts: list[FontInfo]) -> list[list[Char]]:
    chars = sorted((ch for ln in row for ch in ln.chars), key=lambda ch: (ch.x0, ch.index))
    if not chars:
        return []
    segs = [[chars[0]]]
    for prev, ch in zip(chars, chars[1:], strict=False):
        size = max(prev.size, ch.size)
        if ch.x0 - max(c.x1 for c in segs[-1][-3:]) > tuning.BORDERLESS_GAP * size:
            segs.append([ch])
        else:
            segs[-1].append(ch)
    return segs


def _aligned(a: list[list[Char]], b: list[list[Char]]) -> bool:
    tol = tuning.BORDERLESS_ALIGN
    for sa, sb in zip(a, b, strict=True):
        left = abs(sa[0].x0 - sb[0].x0) <= tol
        right = abs(max(c.x1 for c in sa) - max(c.x1 for c in sb)) <= tol
        if not (left or right):
            return False
    return True


def borderless_tables(page: int, lines: list[Line], fonts: list[FontInfo]) -> list[Table]:
    """7.8.3 (and 7.8.2 by its columns): rows splitting alike at wide gaps."""
    # Monospace lines are code (7.7 comes first: aligned columns in a hex
    # dump or a listing are code); a line led by a list marker is a list item.
    from .paragraphs import split_marker

    body = [
        ln
        for ln in lines
        if not ln.role
        and ln.upright
        and ln.columns == 1
        and ln.mono < tuning.CODE_MONO_SHARE
        and split_marker(ln) is None
        and not ln.graphic_bullet
    ]
    page_rows = line_rows(body)
    segs = [_row_segments(row, fonts) for row in page_rows]
    out: list[Table] = []
    k = 0
    while k < len(page_rows):
        n = len(segs[k])
        if n < 2:
            k += 1
            continue
        j = k + 1
        while j < len(page_rows) and len(segs[j]) == n and _aligned(segs[j - 1], segs[j]):
            gap = page_rows[j][0].top - max(ln.bottom for ln in page_rows[j - 1])
            if gap > tuning.BORDERLESS_ROW_GAP * page_rows[j][0].size:
                break
            j += 1
        if j - k >= tuning.BORDERLESS_MIN_ROWS:
            run_rows = page_rows[k:j]
            run_segs = segs[k:j]
            cells = [
                [[make_line(page, seg, fonts, True)] for seg in row_segs] for row_segs in run_segs
            ]
            run_lines = [ln for row in run_rows for ln in row]
            for ln in run_lines:
                ln.role = "table"
            box = (
                min(ln.left for ln in run_lines),
                min(ln.top for ln in run_lines),
                max(ln.right for ln in run_lines),
                max(ln.bottom for ln in run_lines),
            )
            edges = [seg[0].x0 for seg in run_segs[0]]
            out.append(Table(page, box, cells, run_lines, edges, False))
            k = j
        else:
            k += 1
    return out


def header_rows(table: Table) -> int:
    """7.8: the first row is a header when bold or filled and the next is not."""
    if len(table.cells) < 2:
        return 0

    def style(row: list[list[Line]]) -> tuple[bool, bool]:
        lines = [ln for cell in row for ln in cell]
        chars = sum(len(ln.chars) for ln in lines)
        if not chars:
            return False, False
        bold = sum(ln.bold * len(ln.chars) for ln in lines) / chars >= 0.9
        filled = all(ln.shade >= 0 for ln in lines)
        return bold, filled

    b0, f0 = style(table.cells[0])
    b1, f1 = style(table.cells[1])
    return 1 if (b0 and not b1) or (f0 and not f1) else 0


def cell_texts(table: Table) -> list[list[str]]:
    from .paragraphs import join_lines

    return [[join_lines(cell)[0] if cell else "" for cell in row] for row in table.cells]


def same_columns(a: Table, b: Table) -> bool:
    if len(a.col_edges) != len(b.col_edges):
        return False
    return all(
        abs(x - y) <= tuning.BORDERLESS_ALIGN for x, y in zip(a.col_edges, b.col_edges, strict=True)
    )


def find_tables(
    page: int,
    objects: list[PageObject],
    lines: list[Line],
    fonts: list[FontInfo],
    page_w: float = 1e9,
    page_h: float = 1e9,
) -> list[Table]:
    tables = ruled_tables(page, objects, lines, fonts, page_w, page_h)
    tables += borderless_tables(page, lines, fonts)
    for t in tables:
        t.header_rows = header_rows(t)
        t.box = union(t.box, t.box)
    return tables
