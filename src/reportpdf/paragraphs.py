"""Stage 7.6: lines grouped into blocks of text (paragraphs)."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field

from . import tuning
from .lines import Line, char_gap

UNFINISHED_ENDINGS = frozenset(
    "a an the of to in on at by for from with and or but as into onto via than that".split()
)
SENTENCE_END = (".", "!", "?", ":", ";", "…", '"', "”", "'", "’", ")")
# Bullet characters (7.7), including the private-use glyphs symbol fonts use.
BULLETS = (
    "\u2022\u25cf\u25cb\u25aa\u25a0\u25e6\u2023\u2013\u2014-*\u00b7\u2219\u27a2\u2043"
    "\u25ba\u25b6\u25c6\u2756\u2192\u2212\u2713\u2714o\u00a7"
    "\uf0a7\uf0b7\uf076\uf0d8\uf0fc\uf06e\uf0a8"
)
_MARKER = re.compile(
    "^(["
    + re.escape(BULLETS)
    + r"]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|\(?(?:i{1,3}|iv|v|vi{1,3}|ix|x)[.)])$"
)


@dataclass(slots=True)
class Group:
    """A block in the making: lines in reading order and what they are."""

    kind: str
    lines: list[Line]
    level: int | None = None
    ordered: bool | None = None
    depth: int | None = None
    marker: str | None = None
    role: str | None = None
    source: str = "rules"
    extra: dict = field(default_factory=dict)

    @property
    def first(self) -> Line:
        return self.lines[0]

    @property
    def last(self) -> Line:
        return self.lines[-1]

    @property
    def size(self) -> float:
        return Counter(round(ln.size, 1) for ln in self.lines).most_common(1)[0][0]

    @property
    def text(self) -> str:
        return join_lines(self.lines)[0]


def ends_with_hyphen(line: Line) -> bool:
    if not line.chars:
        return False
    if line.chars[-1].soft_hyphen_after:
        return True
    return line.text.endswith(("-", "‐", "‑"))


def join_lines(lines: list[Line]) -> tuple[str, list[tuple[str, bool]]]:
    """Rule 3: lines joined with one space; after a hyphen, with none."""
    runs: list[tuple[str, bool]] = []
    for k, line in enumerate(lines):
        if k:
            prev = lines[k - 1]
            if not ends_with_hyphen(prev):
                runs.append((" ", runs[-1][1] if runs else False))
        for text, mono in line.runs:
            if runs and runs[-1][1] == mono:
                runs[-1] = (runs[-1][0] + text, mono)
            else:
                runs.append((text, mono))
    text = "".join(t for t, _ in runs)
    return text, runs


def split_marker(line: Line) -> tuple[str, float] | None:
    """The list marker that starts ``line`` and the x where its text begins."""
    chars = line.chars
    if len(chars) < 2:
        return None
    # The marker is the first word; it must be followed by a gap.
    end = 0
    while end < len(chars) - 1 and not chars[end].space_after:
        if char_gap(chars[end], chars[end + 1]) > tuning.SPACE_GAP * line.size:
            break
        end += 1
        if end > 5:
            return None
    if end + 1 >= len(chars):
        return None  # one word only: nothing follows a marker
    marker = "".join(ch.text for ch in chars[: end + 1])
    if not _MARKER.match(marker):
        return None
    return marker, chars[end + 1].x0


def first_word_width(line: Line) -> float:
    chars = line.chars
    end = 0
    while end < len(chars) - 1 and not chars[end].space_after:
        if char_gap(chars[end], chars[end + 1]) > tuning.SPACE_GAP * line.size:
            break
        end += 1
    return chars[end].x1 - chars[0].x0


def starts_like_new_block(line: Line) -> bool:
    text = line.text.lstrip()
    if not text:
        return False
    return text[0].isupper() or text[0].isdigit() or split_marker(line) is not None


def _style_break(a: Line, b: Line) -> bool:
    """A whole-line change of weight, slant or colour starts a new block."""
    if (a.bold >= 0.9) != (b.bold >= 0.9) and (a.bold <= 0.1 or b.bold <= 0.1):
        return True
    if (a.italic >= 0.9) != (b.italic >= 0.9) and (a.italic <= 0.1 or b.italic <= 0.1):
        return True
    return False


def same_size(a: float, b: float) -> bool:
    return abs(a - b) <= tuning.SAME_SIZE_TOLERANCE * max(a, b)


class Spacing:
    """Typical baseline-to-baseline spacing of each font size in a document."""

    def __init__(self, ordered_pages: list[list[Line]]) -> None:
        deltas: dict[float, Counter] = {}
        for lines in ordered_pages:
            for a, b in zip(lines, lines[1:], strict=False):
                if not same_size(a.size, b.size) or not (a.upright and b.upright):
                    continue
                d = b.baseline - a.baseline
                if a.size * 0.9 <= d <= a.size * 2.2 and abs(a.left - b.left) < 3 * a.size:
                    key = round(a.size * 2) / 2
                    deltas.setdefault(key, Counter())[round(d * 2) / 2] += 1
        self.by_size = {k: c.most_common(1)[0][0] for k, c in deltas.items()}

    def get(self, size: float) -> float:
        key = round(size * 2) / 2
        if key in self.by_size:
            return self.by_size[key]
        return size * 1.25


def continues(group: list[Line], line: Line, spacing: Spacing, col_right: float) -> bool:
    """Whether ``line`` continues the block made of ``group`` (7.6)."""
    return break_reason(group, line, spacing, col_right) is None


def break_reason(group: list[Line], line: Line, spacing: Spacing, col_right: float) -> str | None:
    """Why ``line`` does not continue ``group``, or ``None`` when it does."""
    prev = group[-1]
    # A paragraph carried over from another column or page is judged by its
    # lines in this column only (their spacing and left edge).
    start = len(group) - 1
    floor = max(0, len(group) - tuning.LOOKBACK_LINES)
    while (
        start > floor
        and group[start - 1].column == prev.column
        and group[start - 1].page == prev.page
    ):
        start -= 1
    group = group[start:]
    if line.role or prev.role or not line.upright or not prev.upright:
        return "role"
    code = code_reason(group, line, spacing)
    if code != "not code":
        return code
    if not same_size(prev.size, line.size):
        return "size"
    if mono_break(group, line, col_right):
        return "mono"
    delta = line.baseline - prev.baseline
    if delta <= tuning.BASELINE_TOLERANCE * line.size:
        return "not below"  # side by side, or above
    room = col_right - prev.right
    if _style_break(prev, line) and room > first_word_width(line) + line.size:
        # A change of weight or slant after a line that ended short (a bold
        # heading line); a bold lead-in running to the column edge continues.
        return "style"
    if len(group) >= 2:
        # The block's spacing so far, from its last few lines (bounded work).
        tail = group[-tuning.LOOKBACK_LINES :]
        deltas = [b.baseline - a.baseline for a, b in zip(tail, tail[1:], strict=False)] or [
            group[-1].baseline - group[-2].baseline
        ]
        block = statistics.median(deltas)
        if abs(delta - block) > tuning.SPACING_TOLERANCE * block:
            return "spacing"
    else:
        expected = spacing.get(line.size)
        if delta > tuning.PARAGRAPH_GAP_FACTOR * expected:
            return "gap"
    # Horizontal relation: aligned left edges, a first-line indent, or the
    # hanging indent of a list item.
    tol = tuning.LEFT_ALIGN_TOLERANCE
    if len(group) >= 2:
        body_left = group[1].left
        if abs(line.left - body_left) > tol:
            return "left edge"
    else:
        marker = split_marker(prev)
        aligned = abs(line.left - prev.left) <= tol
        indented = 0 < prev.left - line.left <= 4 * line.size and prev.left - line.left > tol
        hanging = marker is not None and abs(line.left - marker[1]) <= tol
        # A hanging indent without a marker (a bibliography entry): the
        # first line runs to the column edge, so the text wraps.
        outdented = (
            tol < line.left - prev.left <= 4 * line.size
            and col_right - prev.right <= first_word_width(line) + line.size
        )
        if not (aligned or indented or hanging or outdented):
            return "left edge"
        if marker is not None and not hanging and len(marker[0]) <= 3:
            return "marker line"
    if line.left > prev.right or line.right < prev.left:
        return "no overlap"
    # A line ending well short of the column, followed by one that starts
    # like a new block, ends the block: the next word would have fitted.
    if (
        room > first_word_width(line) + line.size
        and starts_like_new_block(line)
        and not ends_with_hyphen(prev)
    ):
        return "short line"
    if line.graphic_bullet:
        return "list marker"
    if split_marker(line) is not None and not ends_with_hyphen(prev):
        return "list marker"
    return None


def code_reason(group: list[Line], line: Line, spacing: Spacing) -> str | None:
    """Joining rule for code lines (7.7), or "not code" when it does not apply.

    Code lines join when they share a shaded box, or when both are
    monospace and less than CODE_JOIN_LINE_HEIGHTS line heights apart, even
    across gaps that would separate paragraphs and whatever their indents.
    """
    prev = group[-1]
    if line.baseline - prev.baseline <= tuning.BASELINE_TOLERANCE * line.size:
        return "not code"
    if prose_marker(line):
        return "list marker"
    half = 0.5
    if prev.shade >= 0 and prev.shade == line.shade and prev.mono >= half and line.mono >= half:
        return None
    pure = tuning.CODE_MONO_SHARE
    tail = group[-tuning.LOOKBACK_LINES :]
    if not (prev.mono >= pure and line.mono >= pure and all(ln.mono >= half for ln in tail)):
        return "not code"
    if typographic_bullet(line):
        return "list marker"
    if (prev.shade >= 0) != (line.shade >= 0):
        return "shade"  # into or out of a shaded box (stacked boxes are fine)
    gap = line.top - prev.bottom
    if gap > tuning.CODE_JOIN_LINE_HEIGHTS * spacing.get(line.size):
        return "code gap"
    # No horizontal condition: code indents freely, and both lines are in
    # the same column already.
    return None


def mono_break(group: list[Line], line: Line, col_right: float) -> bool:
    """A change between monospace and proportional text ends a block (7.6).

    Lines mixing both (inline code in a sentence) belong to neither state, so
    a sentence with a command in it is not cut.
    """
    prev = group[-1]
    pure_mono = tuning.CODE_MONO_SHARE
    pure_prose = 1 - tuning.CODE_MONO_SHARE
    tail = group[-tuning.LOOKBACK_LINES :]
    if all(ln.mono >= pure_mono for ln in tail) and line.mono < 0.5:
        return True
    if prev.mono >= pure_mono and line.mono <= pure_prose:
        return True
    if prev.mono <= pure_prose and line.mono >= pure_mono:
        room = col_right - prev.right
        return room > first_word_width(line) + line.size or prev.text.rstrip().endswith(":")
    return False


def column_right(lines: list[Line]) -> float:
    rights = sorted(ln.right for ln in lines if ln.upright and not ln.role)
    if not rights:
        return 0.0
    return rights[min(len(rights) - 1, int(len(rights) * 0.9))]


def column_rights(lines: list[Line]) -> dict[tuple[int, int], float]:
    """The right edge of each column's text (most lines end near it)."""
    by_column: dict[tuple[int, int], list[Line]] = {}
    for ln in lines:
        by_column.setdefault(ln.column, []).append(ln)
    return {key: column_right(members) for key, members in by_column.items()}


def group_lines(lines: list[Line], spacing: Spacing) -> list[Group]:
    """Group a page's lines (in reading order) into blocks."""
    rights = column_rights(lines)
    groups: list[Group] = []
    current: Group | None = None
    for line in lines:
        if current is not None:
            last = current.lines[-1]
            if line.column == last.column:
                if continues(current.lines, line, spacing, rights.get(line.column, line.right)):
                    current.lines.append(line)
                    continue
            else:
                # A paragraph cut by a column or band break, possibly with a
                # sidebar between the two parts.
                target = _interrupted(groups, current, line)
                if target is not None:
                    target.lines.append(line)
                    current = target
                    continue
        current = _make([line])
        groups.append(current)
    return groups


def _interrupted(groups: list[Group], current: Group, line: Line) -> Group | None:
    candidates = [current] + [
        g for g in reversed(groups[-tuning.REJOIN_WINDOW :]) if g is not current
    ]
    for g in candidates:
        last = g.lines[-1]
        same_x = last.column[1] == line.column[1]
        if g is not current and same_x and abs(last.left - line.left) > tuning.LEFT_ALIGN_TOLERANCE:
            continue  # within one column, the continuation keeps its left edge
        if g.kind == "paragraph" and can_join_lines(g.lines, line):
            return g
    return None


def _make(lines: list[Line]) -> Group:
    role = lines[0].role
    if role in ("header", "footer", "page_number"):
        return Group("furniture", lines, role=role)
    return Group("paragraph", lines)


def mono_share(lines: list[Line]) -> float:
    total = sum(len(ln.chars) for ln in lines)
    return sum(ln.mono * len(ln.chars) for ln in lines) / total if total else 0.0


def typographic_bullet(line: Line) -> bool:
    """The line starts with a bullet no code would use (not ASCII - or *)."""
    found = split_marker(line)
    return found is not None and len(found[0]) == 1 and not found[0].isascii()


def prose_marker(line: Line) -> bool:
    """The line starts with a list marker ("1.", "a)") set in a proportional
    font: a step of a procedure whose text is a command, not a code line
    (code numbers its lines, if at all, in its own font)."""
    if not line.runs or line.runs[0][1] or line.mono == 0:
        return False
    found = split_marker(line)
    return found is not None and line.runs[0][0].lstrip().startswith(found[0])


def is_code(lines: list[Line]) -> bool:
    """7.7: at least 90% monospace, or in one shaded box and at least half.

    A block led by a typographic bullet, or by a list marker in a
    proportional font, is a list item, not code.
    """
    if typographic_bullet(lines[0]) or prose_marker(lines[0]):
        return False
    share = mono_share(lines)
    if share >= tuning.CODE_MONO_SHARE:
        return True
    shade = lines[0].shade
    return (
        shade >= 0
        and all(ln.shade == shade for ln in lines)
        and (share >= tuning.CODE_MONO_SHARE_SHADED)
    )


def can_join_across(a: Group, b: Group) -> bool:
    """A paragraph or code block cut by a page break continues (7.6, 7.7)."""
    if a.kind != "paragraph" or b.kind != "paragraph":
        return False
    if is_code(a.lines) and is_code(b.lines):
        return True
    return can_join_lines(a.lines, b.first)


def can_join_lines(lines: list[Line], line: Line) -> bool:
    """Whether ``line``, after a page or column break, continues ``lines``."""
    last = lines[-1]
    if last.role or line.role or not (last.upright and line.upright):
        return False
    if line.graphic_bullet or split_marker(line) is not None:
        return False  # the next list item, not a continuation
    if (last.mono >= 0.5) != (line.mono >= 0.5):
        return False
    end = last.text.rstrip()
    start = line.text.lstrip()
    if not end or not start:
        return False
    if end.endswith(SENTENCE_END) and not ends_with_hyphen(last):
        return False
    if start[0].islower():
        # An unfinished sentence going on in lower case: the strongest sign,
        # whatever the size or weight (a bold lead-in carried over a column).
        return True
    size = Counter(round(ln.size, 1) for ln in lines[-tuning.LOOKBACK_LINES :]).most_common(1)[0][0]
    if not same_size(size, line.size) or _style_break(last, line):
        return False
    # A sentence cannot end on an article, preposition or conjunction, so the
    # next part continues it even when it starts with a capital ("the C&C").
    last_word = end.split()[-1].lower() if end.split() else ""
    return last_word in UNFINISHED_ENDINGS
