"""Stage 7.10: using a tagged PDF's structure tree.

Tags are used for a document when at least TAG_COVERAGE of its
non-furniture characters belong to a structural element. They then decide
heading levels, list membership, table cells and figure alternative text.
The rules still decide code blocks, furniture, figure regions, reading order
and everything outside tagged elements.
"""

from __future__ import annotations

from collections import Counter

from . import tuning
from .geometry import Box, iou
from .lines import Char, Line, make_line
from .load import FontInfo, LoadedPage
from .paragraphs import Group, split_marker
from .tables import Table, header_rows
from .tags import CharTag, char_tags

Labels = dict[tuple[int, int], CharTag]


def page_labels(page: LoadedPage) -> Labels:
    return {
        (page.number, ch.index): tag for ch, tag in zip(page.chars, char_tags(page), strict=True)
    }


def coverage(labels: Labels, pages: list[tuple[int, list[Line]]]) -> float:
    total = covered = 0
    for number, lines in pages:
        for ln in lines:
            if ln.role in ("header", "footer", "page_number"):
                continue
            for ch in ln.chars:
                total += 1
                tag = labels.get((number, ch.index))
                covered += bool(tag and tag.covered)
    return covered / total if total else 0.0


def _shares(group: Group, labels: Labels) -> tuple[float, float, float, int]:
    """Shares of the group's characters tagged heading, list item and
    paragraph, and the most common heading level."""
    n = heading = listed = para = 0
    levels: Counter = Counter()
    for ln in group.lines:
        for ch in ln.chars:
            tag = labels.get((ln.page, ch.index))
            n += 1
            if tag is None:
                continue
            if tag.heading >= 0:
                heading += 1
                levels[tag.level] += 1
            elif tag.list_item >= 0:
                listed += 1
            elif tag.paragraph >= 0 and tag.cell < 0:
                para += 1
    if not n:
        return 0.0, 0.0, 0.0, 0
    level = levels.most_common(1)[0][0] if levels else 0
    return heading / n, listed / n, para / n, level


def apply_to_groups(groups: list[Group], labels: Labels) -> None:
    """Headings and list items as the tags say (code is left to the rules).

    Tags promote blocks to headings and list items and set heading levels.
    They do not demote: a tree often tags printed headings as P, and a
    heading lost is worse than one gained. The document title found by the
    rules (level 1) stays the top level; tag levels that collide with it
    move down by one.
    """
    half = tuning.TAG_MAJORITY
    title = next((g for g in groups if g.kind == "heading" and g.level == 1), None)
    tagged_levels: dict[int, int] = {}
    for g in groups:
        if g.kind not in ("paragraph", "heading", "list_item") or not g.lines:
            continue
        heading, listed, para, level = _shares(g, labels)
        if heading >= half:
            if g is not title and level:
                tagged_levels[id(g)] = level
            if g.kind != "heading":
                g.kind = "heading"
                g.level = level or 2
                g.source = "tags"
        elif listed >= half:
            if g.kind != "list_item":
                g.kind = "list_item"
                found = split_marker(g.first)
                g.marker = found[0] if found else None
                g.ordered = bool(found and found[0][:1] not in "•-*●▪◦")
                g.depth = g.depth or 0
                g.source = "tags"
    if not tagged_levels:
        return
    shift = 1 if title is not None and min(tagged_levels.values()) <= 1 else 0
    # Each rule level (a printed style) maps to the tag level most of its
    # tagged headings carry; headings the tags leave out follow it too.
    by_rule: dict[int, Counter] = {}
    for g in groups:
        level = tagged_levels.get(id(g))
        if level is not None and g.level is not None:
            by_rule.setdefault(g.level, Counter())[level + shift] += 1
    mapping = {rule: c.most_common(1)[0][0] for rule, c in by_rule.items()}
    for g in groups:
        if g.kind != "heading" or g is title:
            continue
        level = tagged_levels.get(id(g))
        # Headings of one printed style share one level: the one most of
        # them are tagged with (a lone different tag is noise).
        new = mapping.get(g.level or 0)
        if new is None and level is not None:
            new = level + shift
        if new is None:
            continue
        new = min(new, tuning.MAX_HEADING_LEVEL)
        if g.level != new:
            g.level = new
            g.source = "tags"


def tag_tables(
    page: LoadedPage,
    labels: Labels,
    lines: list[Line],
    fonts: list[FontInfo],
    max_cells: int = 20_000,
) -> list[Table]:
    """Tables built from Table, TR, TH and TD elements of one page.

    A table is built only when every character of every line it touches
    belongs to one of its cells, so no text can be lost or misplaced. Rows
    of unequal length (spanning cells) make the table merged, written as
    text (rule 7). A table larger than ``max_cells`` is left to the rules.
    """
    elements = page.tags or []
    if not elements:
        return []
    by_table: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.role or not ln.upright:
            continue
        tabs = {labels.get((ln.page, ch.index), None) for ch in ln.chars}
        table_ids = {t.table for t in tabs if t is not None}
        if len(table_ids) == 1:
            tid = table_ids.pop()
            if tid >= 0 and all(t is not None and t.cell >= 0 for t in tabs):
                by_table.setdefault(tid, []).append(ln)
    if not by_table:
        return []
    # One pass over the tree: each row's table, each table's rows in order,
    # each row's cells in order.
    rows_of: dict[int, list[int]] = {}
    cells_of: dict[int, list[int]] = {}
    for el in elements:
        if el.type == "TR":
            table = _ancestor_table(elements, el.index)
            if table in by_table:
                rows_of.setdefault(table, []).append(el.index)
        elif el.type in ("TD", "TH") and el.parent >= 0:
            cells_of.setdefault(el.parent, []).append(el.index)
    out: list[Table] = []
    for tid, members in by_table.items():
        rows = rows_of.get(tid, [])
        if len(rows) < 2:
            continue
        widths = [len(cells_of.get(r, [])) for r in rows]
        n_cols = max(widths)
        if n_cols < 2 or len(rows) * n_cols > max_cells:
            continue
        # Rows of unequal length, or a cell with a ColSpan or RowSpan, mean
        # spanning cells: the table is written as text (rule 7).
        merged = len(set(widths)) > 1 or any(
            elements[cell].span > 1 for row in rows for cell in cells_of.get(row, [])
        )
        position: dict[int, tuple[int, int]] = {}
        for r, row in enumerate(rows):
            for c, cell in enumerate(cells_of.get(row, [])):
                position[cell] = (r, c)
        found: dict[tuple[int, int], list[Line]] = {}
        ok = True
        for ln in sorted(members, key=lambda line: (line.baseline, line.left)):
            parts: dict[tuple[int, int], list[Char]] = {}
            for ch in ln.chars:  # in the line's own order (scripts included)
                where = position.get(labels[(ln.page, ch.index)].cell)
                if where is None:
                    ok = False
                    break
                parts.setdefault(where, []).append(ch)
            if not ok:
                break
            for where, chars in parts.items():
                found.setdefault(where, []).append(make_line(page.number, chars, fonts, True))
        if not ok:
            continue
        used_rows = sorted({r for r, _ in found})
        cells = [[found.get((r, c), []) for c in range(n_cols)] for r in used_rows]
        if len(cells) < 2:
            continue
        box = (
            min(ln.left for ln in members),
            min(ln.top for ln in members),
            max(ln.right for ln in members),
            max(ln.bottom for ln in members),
        )
        edges = [
            min(
                (ln.left for (_, col), lns in found.items() if col == c for ln in lns),
                default=box[0],
            )
            for c in range(n_cols)
        ]
        table = Table(page.number, box, cells, list(members), sorted(edges), merged)
        first = cells_of.get(rows[0], [])
        header_types = {elements[e].type for e in first}
        table.header_rows = 1 if header_types == {"TH"} else header_rows(table)
        for ln in members:
            ln.role = "table"
        out.append(table)
    return out


def _ancestor_table(elements, index: int) -> int:
    seen = 0
    while index >= 0 and seen < 128:
        if elements[index].type == "Table":
            return index
        index = elements[index].parent
        seen += 1
    return -1


def replace_overlapping(rule_tables: list[Table], tag_tables_: list[Table]) -> list[Table]:
    """Tagged tables win over rule tables they overlap; the rule tables'
    lines not taken by a tagged table go back to the text."""
    keep = []
    for t in rule_tables:
        if any(iou(t.box, tt.box) > tuning.TAG_TABLE_OVERLAP for tt in tag_tables_):
            for ln in t.lines:
                if ln.role == "table" and not any(ln in tt.lines for tt in tag_tables_):
                    ln.role = None
            continue
        keep.append(t)
    return keep + tag_tables_


def figure_alt(page: LoadedPage, box: Box) -> str | None:
    """Alternative text of a Figure element drawn in ``box``, if any."""
    elements = page.tags or []
    if not elements:
        return None
    by_mcid = {}
    for el in elements:
        for mcid in el.mcids:
            by_mcid.setdefault(mcid, el.index)
    for obj in page.objects:
        if obj.mcid < 0 or obj.mcid not in by_mcid or iou(obj.box, box) < 0.3:
            continue
        index = by_mcid[obj.mcid]
        seen = 0
        while index >= 0 and seen < 64:
            el = elements[index]
            if el.type == "Figure" and el.alt:
                return el.alt
            index = el.parent
            seen += 1
    return None
