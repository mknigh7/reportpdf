"""Stage 7.7: code, headings and lists."""

from __future__ import annotations

import re
from collections import Counter

from . import tuning
from .paragraphs import BULLETS, Group, is_code, same_size, split_marker

_NUMBERING = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?(?=\s)")
_CAPTION = re.compile(
    r"^(figure|fig\.|image|table|chart|diagram|source|exhibit)\s*\d+", re.IGNORECASE
)


_LEADER = re.compile(r"\.{5,}|_{5,}|\u2026{2,}|(?:\. ){4,}")


def _style(group: Group) -> tuple[float, bool]:
    bold = sum(ln.bold * len(ln.chars) for ln in group.lines) / max(
        1, sum(len(ln.chars) for ln in group.lines)
    )
    return (round(group.size * 2) / 2, bold >= 0.9)


def numbering_depth(text: str) -> int:
    m = _NUMBERING.match(text)
    return m.group(1).count(".") + 1 if m else 0


def _is_bullet(marker: str) -> bool:
    return len(marker) == 1 and (marker in BULLETS or 0xE000 <= ord(marker) <= 0xF8FF)


def list_marker(group: Group) -> tuple[str, bool] | None:
    """The marker of a list item and whether it is ordered, or ``None``."""
    found = split_marker(group.first)
    if found is None:
        return None
    marker = found[0]
    if marker == "o" or marker == "§":
        # Word's second-level bullet ("o") and Wingdings' square ("§") are
        # bullets only when set apart in another font from the text.
        first = group.first.chars
        k = len(marker)
        if k >= len(first) or first[0].font == first[k].font:
            return None
    return marker, not _is_bullet(marker)


def _space_above_below(groups: list[Group]) -> dict[int, tuple[float, float]]:
    """Whitespace above and below each group within its page and column."""
    out: dict[int, tuple[float, float]] = {}
    for k, g in enumerate(groups):
        above = below = 1e9
        if (
            k
            and groups[k - 1].last.page == g.first.page
            and groups[k - 1].last.column == g.first.column
        ):
            above = g.first.top - groups[k - 1].last.bottom
        if (
            k + 1 < len(groups)
            and groups[k + 1].first.page == g.last.page
            and groups[k + 1].first.column == g.last.column
        ):
            below = groups[k + 1].first.top - g.last.bottom
        out[k] = (above, below)
    return out


def prose_size(groups: list[Group], body: float) -> float:
    """The largest size carrying BODY_SIZE_MIN_SHARE of the prose text.

    A report may set some pages or sections in a slightly larger body size
    (a bibliography at 11 points beside 10-point text): a line in that size
    is not a heading by its size alone.
    """
    counts: Counter = Counter()
    for g in groups:
        # Only blocks too long to be headings: certainly prose.
        if g.kind == "paragraph" and len(g.lines) > tuning.HEADING_MAX_LINES:
            for ln in g.lines:
                counts[round(ln.size * 2) / 2] += len(ln.chars)
    total = sum(counts.values())
    sizes = [s for s, n in counts.items() if total and n >= tuning.BODY_SIZE_MIN_SHARE * total]
    return max([body, *sizes])


def is_heading_candidate(
    group: Group, body: float, space: tuple[float, float], prose: float | None = None
) -> bool:
    text = group.text.strip()
    if not text or len(group.lines) > tuning.HEADING_MAX_LINES:
        return False
    if len(text) > tuning.HEADING_MAX_CHARS or text.endswith((".", ":")):
        return False  # a sentence, or a label introducing what follows
    if text[0] in "\"\u201c\u2018\u00ab\u201e'":
        return False  # a pull quote
    if _LEADER.search(text):
        return False  # a table-of-contents entry, or a rule drawn with text
    if not any(ch.isalpha() for ch in text):
        return False
    if _CAPTION.match(text):
        return False
    if any(ln.mono >= 0.5 for ln in group.lines) or not all(ln.upright for ln in group.lines):
        return False
    if not all(ln.alone for ln in group.lines):
        return False  # shares its row with other text: a cell or a label
    found = split_marker(group.first)
    if found is not None and _is_bullet(found[0]):
        return False
    size, bold = _style(group)
    floor = body if bold or prose is None else max(body, prose)
    if group.size >= floor * tuning.HEADING_SIZE_RATIO:
        return True
    above, below = space
    return same_size(group.size, body) and bold and above >= below - tuning.HEADING_SPACE_SLACK


def classify(groups: list[Group], body: float, first_page: int) -> None:
    """Mark headings (with levels) and list items among paragraph groups."""
    space = _space_above_below(groups)
    for g in groups:
        if g.kind == "paragraph" and is_code(g.lines):
            g.kind = "code"
    prose = prose_size(groups, body)
    # Lists first: a run of marker-led groups.
    markers: dict[int, tuple[str, bool]] = {}
    graphic: set[int] = set()
    for k, g in enumerate(groups):
        if g.kind == "paragraph":
            found = list_marker(g)
            if found is not None:
                markers[k] = found
            elif g.first.graphic_bullet:
                graphic.add(k)
    for k in graphic:
        g = groups[k]
        g.kind = "list_item"
        g.marker = None
        g.ordered = False
    for k, (marker, ordered) in markers.items():
        g = groups[k]
        # Numbered items far apart are a list only if none could be a
        # heading: numbered section headings are not list items (7.7).
        neighbours = (k - 1 in markers) or (k + 1 in markers)
        if not neighbours and not is_heading_candidate(g, body, space[k], prose):
            neighbours = _numbered_sibling(groups, markers, k)
        plain = same_size(g.size, body) and _style(g)[1] is False
        if neighbours or plain or not ordered:
            g.kind = "list_item"
            g.marker = marker
            g.ordered = ordered
    list_depths(groups)
    # Headings.
    for k, g in enumerate(groups):
        if g.kind == "paragraph" and is_heading_candidate(g, body, space[k], prose):
            g.kind = "heading"
    _merge_titles(groups, body)
    _heading_levels(groups, first_page)


def _number(marker: str) -> int | None:
    m = re.fullmatch(r"\(?(\d{1,3})[.)]", marker)
    return int(m.group(1)) if m else None


def _numbered_sibling(groups: list[Group], markers: dict[int, tuple[str, bool]], k: int) -> bool:
    """An ordered item whose next or previous number appears nearby, at its indent."""
    value = _number(markers[k][0])
    if value is None:
        return False
    left = groups[k].first.left
    window = tuning.LIST_SIBLING_WINDOW
    for j in range(max(0, k - window), min(len(groups), k + window + 1)):
        if j == k or j not in markers:
            continue
        other = _number(markers[j][0])
        if other is None or abs(groups[j].first.left - left) > tuning.LIST_DEPTH_TOLERANCE:
            continue
        if (j > k and other == value + 1) or (j < k and other == value - 1):
            return True
    return False


def list_depths(groups: list[Group]) -> None:
    run: list[Group] = []
    for g in [*groups, None]:
        if g is not None and g.kind == "list_item":
            run.append(g)
            continue
        if run:
            lefts: list[float] = []
            for item in run:
                x = item.first.left
                if not any(abs(x - v) <= tuning.LIST_DEPTH_TOLERANCE for v in lefts):
                    lefts.append(x)
            lefts.sort()
            for item in run:
                x = item.first.left
                item.depth = next(
                    i for i, v in enumerate(lefts) if abs(x - v) <= tuning.LIST_DEPTH_TOLERANCE
                )
            run = []


def _merge_titles(groups: list[Group], body: float) -> None:
    """Join a large heading printed over two blocks (a title set loosely)."""
    k = 0
    while k + 1 < len(groups):
        a, b = groups[k], groups[k + 1]
        if (
            a.kind == "heading"
            and b.kind == "heading"
            and a.size >= body * tuning.TITLE_SIZE_RATIO
            and _style(a) == _style(b)
            and a.last.page == b.first.page
            and a.last.column == b.first.column
            and 0 <= b.first.top - a.last.bottom <= a.size
            and len(a.lines) + len(b.lines) <= tuning.HEADING_MAX_LINES
        ):
            a.lines.extend(b.lines)
            del groups[k + 1]
            continue
        k += 1


def _heading_levels(groups: list[Group], first_page: int) -> None:
    headings = [g for g in groups if g.kind == "heading"]
    if not headings:
        return
    keys: dict[int, tuple[float, bool, int]] = {}
    styles_depths: dict[tuple[float, bool], set[int]] = {}
    for g in headings:
        style = _style(g)
        depth = numbering_depth(g.text.strip())
        styles_depths.setdefault(style, set()).add(depth)
    for g in headings:
        style = _style(g)
        depth = numbering_depth(g.text.strip())
        # Numbering decides between headings of one style (2 above 2.1).
        # An unnumbered heading in a style that also has numbered ones is a
        # peer of the shallowest numbering (Appendix beside 1. Overview).
        numbered = sorted(d for d in styles_depths[style] if d > 0)
        if len(styles_depths[style]) > 1:
            key_depth = depth if depth > 0 else (numbered[0] if numbered else 0)
        else:
            key_depth = 0
        keys[id(g)] = (style[0], style[1], key_depth)
    # The first page's title: its largest heading.
    title = None
    # The title page is the first page with a heading, if that is within the
    # first two pages (a cover may carry only a picture).
    title_page = min(g.first.page for g in headings)
    if title_page > first_page + 1:
        title_page = first_page
    on_first = [g for g in headings if g.first.page == title_page]
    if on_first:
        title = max(on_first, key=lambda g: (g.size, -groups.index(g)))
    distinct = sorted(set(keys.values()), key=lambda k: (-k[0], not k[1], k[2]))
    if title is not None:
        distinct.remove(keys[id(title)])
        distinct.insert(0, keys[id(title)])
    # A style used rarely and larger than the first style used frequently
    # ("Table of Contents", "About the authors") shares that style's level
    # instead of pushing every section heading one level down.
    uses = Counter(keys[id(g)] for g in headings)
    # A style found only on the title page (the publisher, a date, a
    # document number on a cover) is front matter: as rare as a one-off.
    pages_of: dict[tuple[float, bool, int], set[int]] = {}
    for g in headings:
        pages_of.setdefault(keys[id(g)], set()).add(g.first.page)
    for key, pages in pages_of.items():
        if pages == {title_page} and title is not None and key != keys[id(title)]:
            uses[key] = 1
    rank: dict[tuple[float, bool, int], int] = {}
    level = 0
    start = 0
    if title is not None:
        rank[distinct[0]] = 0
        level = 1
        start = 1
    pending: list[tuple[float, bool, int]] = []
    for key in distinct[start:]:
        frequent = tuning.HEADING_STYLE_MIN_USES
        later_repeated = any(uses[k] >= frequent for k in distinct[distinct.index(key) + 1 :])
        if uses[key] < frequent and later_repeated:
            pending.append(key)
            continue
        for p in pending:
            rank[p] = level
        pending = []
        rank[key] = level
        level += 1
    for p in pending:
        rank[p] = level
    for g in headings:
        g.level = min(rank[keys[id(g)]] + 1, tuning.MAX_HEADING_LEVEL)
    _levels_from_numbering(headings)


def _levels_from_numbering(headings: list[Group]) -> None:
    """Where sections are numbered, depth decides: 5 above 5.1 above 5.1.1."""
    depths = {id(g): numbering_depth(g.text.strip()) for g in headings}
    top = [g for g in headings if depths[id(g)] == 1]
    if len(top) < 2 or not any(depths[id(g)] >= 2 for g in headings):
        return
    base = Counter(g.level for g in top).most_common(1)[0][0]
    for g in headings:
        depth = depths[id(g)]
        if depth >= 1:
            g.level = min(base + depth - 1, tuning.MAX_HEADING_LEVEL)


def strip_marker(text: str, marker: str) -> str:
    stripped = text.lstrip()
    if stripped.startswith(marker):
        return stripped[len(marker) :].lstrip()
    return stripped
