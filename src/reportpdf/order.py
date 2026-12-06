"""Stage 7.4: columns and reading order.

Lines are grouped into rows (shared baseline). Rows are then grouped into
bands: a band is a run of rows that a vertical gutter crosses without
touching any line. A gutter is an empty strip with at least 5 lines on each
side. A full-width element ends one band and starts the next. Reading order:
bands top to bottom; inside a band, columns left to right; inside a column,
lines top to bottom.

False splits are worse than missed ones, so a band only counts as columns
when each column is a reasonable share of the band's width and holds lines
that fill it like prose (a table's cells do not).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import tuning
from .lines import Line


def rows(lines: list[Line]) -> list[list[Line]]:
    """Group upright lines into rows of shared baseline, each sorted left to right."""
    ordered = sorted(lines, key=lambda ln: (ln.baseline, ln.left))
    out: list[list[Line]] = []
    for line in ordered:
        if out:
            anchor = out[-1][0]
            tol = tuning.BASELINE_TOLERANCE * max(anchor.size, line.size)
            if abs(line.baseline - anchor.baseline) <= tol:
                out[-1].append(line)
                continue
        out.append([line])
    for row in out:
        row.sort(key=lambda ln: (ln.left, ln.baseline))
    return out


def _gaps(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Empty strips wide enough to consider between merged intervals."""
    out = []
    for (_, a1), (b0, _) in zip(intervals, intervals[1:], strict=False):
        if b0 - a1 >= tuning.NARROW_GUTTER_MIN_WIDTH:
            out.append((a1, b0))
    return out


def _add(intervals: list[tuple[float, float]], x0: float, x1: float) -> list[tuple[float, float]]:
    """Merge [x0, x1] into a sorted list of disjoint intervals."""
    out: list[tuple[float, float]] = []
    placed = False
    for a0, a1 in intervals:
        if a1 < x0:
            out.append((a0, a1))
        elif a0 > x1:
            if not placed:
                out.append((x0, x1))
                placed = True
            out.append((a0, a1))
        else:
            x0, x1 = min(x0, a0), max(x1, a1)
    if not placed:
        out.append((x0, x1))
    return out


@dataclass(slots=True)
class Band:
    rows: list[list[Line]]
    gutters: list[tuple[float, float]]


def _columns_ok(band_rows: list[list[Line]], gutters: list[tuple[float, float]]) -> bool:
    lines = [ln for row in band_rows for ln in row]
    left = min(ln.left for ln in lines)
    right = max(ln.right for ln in lines)
    width = right - left
    edges = [left, *[g for gutter in gutters for g in gutter], right]
    for k in range(0, len(edges), 2):
        c0, c1 = edges[k], edges[k + 1]
        members = [ln for ln in lines if ln.left >= c0 - 0.5 and ln.right <= c1 + 0.5]
        if len(members) < tuning.GUTTER_MIN_LINES:
            return False
        col_width = c1 - c0
        if col_width < tuning.COLUMN_MIN_SHARE * width:
            return False
        full = sum(1 for ln in members if ln.right - ln.left >= tuning.COLUMN_FILL * col_width)
        if full < tuning.GUTTER_MIN_LINES:
            return False
    return True


def bands(page_rows: list[list[Line]]) -> list[Band]:
    """Split rows into bands, each with the gutters that cross it.

    From each row, a window grows while a standard gutter or two narrower
    gutters survive. Keep the best window of each kind so an invalid narrow
    split cannot erase a valid standard split. Windows are capped at
    MAX_BAND_ROWS rows, so the work is linear in the rows times that cap.
    """
    out: list[Band] = []
    i = 0
    n = len(page_rows)
    while i < n:
        intervals: list[tuple[float, float]] = []
        wide_gaps: list[tuple[float, float]] = []
        narrow_gaps: list[tuple[float, float]] = []
        wide_end = narrow_end = i
        j = i
        while j < n and j - i < tuning.MAX_BAND_ROWS:
            for ln in page_rows[j]:
                intervals = _add(intervals, ln.left, ln.right)
            gaps = _gaps(intervals)
            wide = [g for g in gaps if g[1] - g[0] >= tuning.GUTTER_MIN_WIDTH]
            if not wide and len(gaps) < 2:
                break
            j += 1
            if wide:
                wide_gaps, wide_end = wide, j
            if len(gaps) >= 2:
                narrow_gaps, narrow_end = gaps, j
        narrow_rows = page_rows[i:narrow_end]
        wide_rows = page_rows[i:wide_end]
        if (
            len(narrow_rows) >= tuning.GUTTER_MIN_LINES
            and narrow_end >= wide_end
            and _columns_ok(narrow_rows, narrow_gaps)
        ):
            out.append(Band(narrow_rows, narrow_gaps))
            i = narrow_end
        elif len(wide_rows) >= tuning.GUTTER_MIN_LINES and _columns_ok(wide_rows, wide_gaps):
            out.append(Band(wide_rows, wide_gaps))
            i = wide_end
        else:
            out.append(Band([page_rows[i]], []))
            i += 1
    # Merge consecutive single-column bands.
    merged: list[Band] = []
    for band in out:
        if merged and not band.gutters and not merged[-1].gutters:
            merged[-1].rows.extend(band.rows)
        else:
            merged.append(band)
    return merged


# Lines already claimed by another stage take no part in finding columns.
_CLAIMED = ("table", "figure", "header", "footer", "page_number")


@dataclass(slots=True)
class _Block:
    """A figure or table box taking part in band finding as a row."""

    left: float
    top: float
    right: float
    bottom: float
    upright: bool = True

    @property
    def baseline(self) -> float:
        return self.bottom

    @property
    def size(self) -> float:
        return 0.0


def reading_order(lines: list[Line], blocks: list | None = None) -> list[Line]:
    """Lines of one page in reading order; sets ``line.column`` to (band, column).

    Lines already in a table, a figure or the furniture do not count when
    finding columns (a table's own columns are not page columns); they are
    listed after the others.
    """
    upright = [ln for ln in lines if ln.upright and ln.role not in _CLAIMED]
    claimed = [ln for ln in lines if ln.upright and ln.role in _CLAIMED]
    rotated = [ln for ln in lines if not ln.upright]
    out: list[Line] = []
    # Wide figures and tables are rows too: they end a band (7.4); one inside
    # a column does not.
    if upright and blocks:
        span = max(ln.right for ln in upright) - min(ln.left for ln in upright)
        wide = [b for b in blocks if b[2] - b[0] >= tuning.WIDE_BLOCK_SHARE * span]
    else:
        wide = []
    solids = [_Block(b[0], b[1], b[2], b[3]) for b in wide]
    for b, band in enumerate(bands(rows(upright + solids))):
        band.rows = [[ln for ln in row if not isinstance(ln, _Block)] for row in band.rows]
        band.rows = [row for row in band.rows if row]
        if not band.gutters:
            for row in band.rows:
                for ln in row:
                    ln.column = (b, 0)
                    ln.columns = 1
                    ln.alone = len(row) == 1
                    out.append(ln)
            continue
        edges = [g[1] for g in band.gutters]
        columns: list[list[Line]] = [[] for _ in range(len(edges) + 1)]
        for row in band.rows:
            for ln in row:
                k = sum(1 for e in edges if ln.left >= e - 0.5)
                ln.column = (b, k)
                ln.columns = len(edges) + 1
                columns[k].append(ln)
        for column in columns:
            out.extend(column)
        for row in band.rows:
            for ln in row:
                ln.alone = sum(1 for other in row if other.column == ln.column) == 1
    rotated.sort(key=lambda ln: (ln.top, ln.left))
    for ln in rotated:
        ln.column = (-1, 0)
    claimed.sort(key=lambda ln: (ln.top, ln.left))
    top = [ln for ln in claimed if ln.role == "header"]
    rest = [ln for ln in claimed if ln.role != "header"]
    return top + out + rotated + rest
