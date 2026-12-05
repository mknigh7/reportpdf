"""Stage 7.2: characters grouped into printed lines with their properties."""

from __future__ import annotations

import bisect
from collections import Counter
from dataclasses import dataclass, field

from . import tuning
from .geometry import Box
from .load import Char, FontInfo


@dataclass(slots=True)
class Line:
    """One printed line (or one segment of it, split at a wide gap)."""

    page: int
    chars: list[Char]
    text: str
    runs: list[tuple[str, bool]]
    box: Box
    size: float
    font: int
    bold: float
    italic: float
    mono: float
    color: int
    upright: bool
    baseline: float
    # Assigned by later stages.
    role: str | None = None
    column: tuple[int, int] = (0, 0)
    # Number of columns in the line's band.
    columns: int = 1
    # True when no other line of the same column shares this line's row.
    alone: bool = True
    # A small shape drawn just left of the line: a bullet that is not text.
    graphic_bullet: bool = False
    # Index of the shaded box holding the line on its page, or -1.
    shade: int = -1
    tags: dict = field(default_factory=dict)

    @property
    def left(self) -> float:
        return self.box[0]

    @property
    def right(self) -> float:
        return self.box[2]

    @property
    def top(self) -> float:
        return self.box[1]

    @property
    def bottom(self) -> float:
        return self.box[3]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


def decide_monospace(fonts: list[FontInfo]) -> None:
    """Set ``FontInfo.monospace`` and ``advance`` for every font (7.2)."""
    for font in fonts:
        lowered = font.name.lower()
        by_name = any(p in lowered for p in tuning.MONO_NAME_PATTERNS)
        widths = [w for w in font.widths.values() if w > 0]
        by_widths = False
        if len(widths) >= tuning.MONO_MIN_DISTINCT:
            hi, lo = max(widths), min(widths)
            by_widths = (hi - lo) / hi < tuning.MONO_WIDTH_SPREAD
        font.monospace = font.fixed_flag or by_name or by_widths
        if widths:
            ordered = sorted(widths)
            font.advance = ordered[len(ordered) // 2]
        if not (0.1 <= font.advance <= 2.0):
            font.advance = 0.6


def build_lines(page: int, chars: list[Char], fonts: list[FontInfo]) -> list[Line]:
    """Group a page's characters into lines.

    Upright characters are grouped by baseline and split at wide gaps;
    rotated characters form lines per text object in content order.
    """
    upright = [ch for ch in chars if ch.upright]
    rotated = [ch for ch in chars if not ch.upright]
    lines: list[Line] = []
    upright.sort(key=lambda ch: (ch.oy, ch.ox, ch.index))
    cluster: list[Char] = []
    anchor = 0.0
    tol = 0.0
    for ch in upright:
        if cluster and ch.oy - anchor <= tol:
            cluster.append(ch)
            continue
        if cluster:
            lines.extend(_split_cluster(page, cluster, fonts))
        cluster = [ch]
        anchor = ch.oy
        tol = tuning.BASELINE_TOLERANCE * ch.size
    if cluster:
        lines.extend(_split_cluster(page, cluster, fonts))
    lines = _merge_scripts(page, lines, fonts)
    if rotated:
        lines.extend(_rotated_lines(page, rotated, fonts))
    return lines


def _split_cluster(page: int, cluster: list[Char], fonts: list[FontInfo]) -> list[Line]:
    cluster.sort(key=lambda ch: (ch.x0, ch.index))
    out: list[Line] = []
    current: list[Char] = [cluster[0]]
    for prev, ch in zip(cluster, cluster[1:], strict=False):
        size = max(prev.size, ch.size)
        reach = max(current[-1].x1, prev.x1)
        gap = ch.x0 - reach
        follows = 0 < ch.index - prev.index <= 4
        # Wide spaces inside one monospace text object are spacing of one
        # printed line (aligned command arguments), not two columns.
        same_mono = (
            ch.obj == prev.obj
            and ch.index > prev.index
            and fonts[ch.font].monospace
            and fonts[prev.font].monospace
        )
        split = gap > tuning.LINE_SPLIT_GAP * size or (
            gap > tuning.LINE_SPLIT_GAP_UNORDERED * size and not follows
        )
        if split and not same_mono:
            out.append(make_line(page, current, fonts, True))
            current = [ch]
        else:
            current.append(ch)
    out.append(make_line(page, current, fonts, True))
    return out


def _merge_scripts(page: int, lines: list[Line], fonts: list[FontInfo]) -> list[Line]:
    """Merge superscripts and subscripts into the line they belong to.

    A line set smaller than its neighbour, lying within that line's height
    and horizontally inside or right next to it, is a raised or lowered
    piece of it (a footnote mark, "18th"), not a line of its own.
    """
    if len(lines) < 2:
        return lines
    by_top = sorted(range(len(lines)), key=lambda k: lines[k].top)
    tops = [lines[k].top for k in by_top]
    absorbed: dict[int, list[int]] = {}
    gone: set[int] = set()
    for k, small in enumerate(lines):
        if len(small.chars) > tuning.SCRIPT_MAX_CHARS:
            continue
        lo = bisect.bisect_left(tops, small.top - tuning.MAX_PLAUSIBLE_SIZE)
        best = None
        for idx in by_top[lo:]:
            big = lines[idx]
            if big.top > small.bottom:
                break
            if idx == k or idx in gone or big.size * tuning.SCRIPT_SIZE_RATIO < small.size:
                continue
            overlap = min(small.bottom, big.bottom) - max(small.top, big.top)
            if overlap < 0.5 * (small.bottom - small.top):
                continue
            reach = big.size
            if small.left < big.left - reach or small.right > big.right + reach:
                continue
            best = idx
            break
        if best is not None and k not in absorbed:
            absorbed.setdefault(best, []).append(k)
            gone.add(k)
    if not absorbed:
        return lines
    out = []
    for k, line in enumerate(lines):
        if k in gone:
            continue
        if k in absorbed:
            chars = list(line.chars)
            for j in absorbed[k]:
                chars.extend(lines[j].chars)
            chars.sort(key=lambda ch: (ch.x0, ch.index))
            line = make_line(page, chars, fonts, True)
        out.append(line)
    return out


def _rotated_lines(page: int, chars: list[Char], fonts: list[FontInfo]) -> list[Line]:
    chars = sorted(chars, key=lambda ch: ch.index)
    out: list[Line] = []
    current: list[Char] = []
    for ch in chars:
        if current and ch.obj != current[-1].obj and not _near(current[-1], ch):
            out.append(make_line(page, current, fonts, False))
            current = []
        current.append(ch)
    if current:
        out.append(make_line(page, current, fonts, False))
    return out


def _near(a: Char, b: Char) -> bool:
    size = max(a.size, b.size)
    dx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
    dy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
    return dx <= size and dy <= size


def make_line(page: int, chars: list[Char], fonts: list[FontInfo], upright: bool) -> Line:
    """Build a line from characters already in reading order."""
    pieces: list[tuple[str, bool]] = []
    prev: Char | None = None
    for ch in chars:
        mono = fonts[ch.font].monospace
        if prev is not None:
            spaces = _spaces_between(prev, ch, fonts, upright)
            if spaces:
                prev_mono = fonts[prev.font].monospace
                pieces.append((" " * spaces, prev_mono and mono))
        pieces.append((ch.text, mono))
        prev = ch
    runs: list[tuple[str, bool]] = []
    for text, mono in pieces:
        if runs and runs[-1][1] == mono:
            runs[-1] = (runs[-1][0] + text, mono)
        else:
            runs.append((text, mono))
    text = "".join(t for t, _ in runs)
    x0 = min(ch.x0 for ch in chars)
    y0 = min(ch.y0 for ch in chars)
    x1 = max(ch.x1 for ch in chars)
    y1 = max(ch.y1 for ch in chars)
    n = len(chars)
    sizes = Counter(round(ch.size, 1) for ch in chars)
    size = max(sizes.items(), key=lambda kv: (kv[1], kv[0]))[0]
    font_counts = Counter(ch.font for ch in chars)
    font = max(font_counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    colors = Counter(ch.color for ch in chars)
    color = max(colors.items(), key=lambda kv: (kv[1], kv[0]))[0]
    bold = sum(1 for ch in chars if ch.bold) / n
    italic = sum(1 for ch in chars if ch.italic) / n
    mono = sum(1 for ch in chars if fonts[ch.font].monospace) / n
    baselines = sorted(ch.oy for ch in chars)
    baseline = baselines[n // 2]
    # Characters of a degenerate box (height 0) still give the line a height.
    if y1 - y0 < 0.5:
        y0 = baseline - size * 0.8
        y1 = baseline + size * 0.2
    return Line(
        page,
        chars,
        text,
        runs,
        (x0, y0, x1, y1),
        size,
        font,
        bold,
        italic,
        mono,
        color,
        upright,
        baseline,
    )


def char_gap(a: Char, b: Char) -> float:
    """What the typesetter left between two neighbouring glyphs, in points.

    Tight boxes omit side bearings and overstate gaps after narrow glyphs
    ("1", "."); origin plus advance can be wrong for some ligature glyphs. A
    gap counts only when both measures show it.
    """
    gap = b.x0 - a.x1
    if a.adv > 0:
        gap = min(gap, b.ox - (a.ox + a.adv))
    return gap


def _spaces_between(a: Char, b: Char, fonts: list[FontInfo], upright: bool) -> int:
    size = max(a.size, b.size)
    if upright:
        # Origin to origin less the advance is what the typesetter left
        # between the glyphs; tight boxes omit side bearings and so overstate
        # gaps after narrow glyphs ("1"). A space needs both to agree, which
        # also guards against a wrong advance (some ligature glyphs).
        gap = char_gap(a, b)
    else:
        gap = 0.0
    # PDFium reported a word break between them: only spaces or generated
    # characters lie between the two in content order.
    follows = a.space_after and 0 < b.index - a.index <= 4
    if a.soft_hyphen_after and 0 < b.index - a.index <= 2 and not a.space_after:
        # A soft hyphen was dropped between the two (rule 11): no space.
        return 0
    fa, fb = fonts[a.font], fonts[b.font]
    if upright and fa.monospace and fb.monospace and fa.id == fb.id:
        # The glyph's real advance includes horizontal scaling (Tz); the
        # font's nominal advance times the size does not.
        advance = a.adv if a.adv > 0 else fa.advance * a.size
        if advance > 0:
            n = round((b.ox - a.ox) / advance) - 1
            if n >= 1:
                return min(n, 200)
    if follows and (not upright or gap >= tuning.REPORTED_SPACE_MIN_GAP * size):
        # PDFium's reported space, unless the glyphs touch: a zero-width
        # space is not printed (gh2 page 62 sets IP addresses that way).
        return 1
    if upright and gap > tuning.SPACE_GAP * size:
        return 1
    return 0
