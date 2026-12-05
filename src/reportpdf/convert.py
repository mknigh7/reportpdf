"""The conversion pipeline (spec section 7)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import tuning
from ._pdfium import OpenDocument, Source, open_document, read_source
from .classify import classify, list_depths, strip_marker
from .errors import Damaged, LimitExceeded
from .figures import Figure, caption_like, drop_repeated, find_figures
from .furniture import mark_furniture
from .geometry import union
from .limits import Limits
from .lines import Line, build_lines, decide_monospace
from .load import FontInfo, FontRegistry, LoadedPage, load_page
from .model import COUNT_KEYS, Block, Document, Metadata, Page, Part
from .order import reading_order
from .paragraphs import Group, Spacing, can_join_across, group_lines, join_lines
from .regions import mark_graphic_bullets, mark_shades, shaded_boxes
from .tables import (
    TABLE_CAPTION,
    Table,
    borderless_tables,
    cell_texts,
    header_rows,
    ruled_tables,
    same_columns,
)
from .tagged import (
    apply_to_groups,
    coverage,
    figure_alt,
    page_labels,
    replace_overlapping,
    tag_tables,
)
from .text import clean_metadata


@dataclass(slots=True)
class PageData:
    """Everything the layout stages know about one page."""

    loaded: LoadedPage
    lines: list[Line] = field(default_factory=list)

    @property
    def number(self) -> int:
        return self.loaded.number


@dataclass(slots=True)
class Context:
    """Document-wide facts shared by the layout stages."""

    pages: list[PageData]
    fonts: list[FontInfo]
    tagged: bool
    use_tags: str
    limits: Limits
    body_size: float = 10.0


def convert(
    source: Source,
    password: str | None = None,
    max_pages: int = 500,
    use_tags: str = "auto",
    limits: Limits | None = None,
) -> Document:
    """Convert a born-digital PDF into a :class:`Document`.

    Args:
        source: the PDF as bytes, or a path to it.
        password: the password of an encrypted document.
        max_pages: documents with more pages raise ``LimitExceeded``. The
            lower of this and ``limits.max_pages`` applies.
        use_tags: ``"auto"`` uses a tagged PDF's structure tree when it covers
            the document well enough; ``"never"`` ignores it.
        limits: resource limits; see :class:`Limits`.

    Raises:
        NotAPdf, Encrypted, LimitExceeded, Damaged: see :mod:`reportpdf.errors`.
    """
    limits = limits or Limits()
    if use_tags not in ("auto", "never"):
        raise ValueError('use_tags must be "auto" or "never"')
    data = read_source(source, limits)
    with open_document(data, password) as doc:
        return _convert_open(doc, min(max_pages, limits.max_pages), use_tags, limits)


def _convert_open(doc: OpenDocument, max_pages: int, use_tags: str, limits: Limits) -> Document:
    count = doc.page_count()
    if count > max_pages:
        raise LimitExceeded("max_pages")
    metadata = read_metadata(doc)
    tagged = doc.is_tagged()
    read_tags = tagged and use_tags == "auto"
    fonts = FontRegistry()
    loaded: list[LoadedPage] = []
    pages: list[Page] = []
    unreadable = 0
    for index in range(count):
        page = load_page(doc, index, fonts, limits, read_tags)
        if page is None:
            unreadable += 1
            continue
        loaded.append(page)
        pages.append(Page(page.number, page.width, page.height, page.rotation))
    if count and unreadable == count:
        raise Damaged("no page of the document could be read")
    decide_monospace(fonts.fonts)
    ctx = Context(
        [PageData(p) for p in loaded], fonts.fonts, tagged, use_tags if tagged else "never", limits
    )
    for pd in ctx.pages:
        if not pd.loaded.skipped:
            pd.lines = build_lines(pd.number, pd.loaded.chars, ctx.fonts)
    blocks = layout(ctx)
    counts = make_counts(ctx, blocks, count, unreadable)
    return Document(pages, blocks, metadata, counts, limits.max_output_bytes)


def layout(ctx: Context) -> list[Block]:
    """Run the layout stages over every page and return blocks in reading order."""
    if not any(pd.loaded.chars for pd in ctx.pages):
        return []
    ctx.body_size = body_size(ctx)
    for pd in ctx.pages:
        mark_graphic_bullets(pd.lines, pd.loaded.objects)
        boxes = shaded_boxes(
            pd.loaded.objects, pd.loaded.width, pd.loaded.height, ctx.body_size * 1.2
        )
        mark_shades(pd.lines, boxes)
    # A ruled grid establishes which lines are cells, including dates and
    # numbers that would otherwise look like furniture near the page edge.
    tables = [
        ruled_tables(
            pd.number,
            [] if pd.loaded.graphics_ignored else pd.loaded.objects,
            pd.lines,
            ctx.fonts,
            pd.loaded.width,
            pd.loaded.height,
        )
        for pd in ctx.pages
    ]
    mark_furniture([(pd.loaded.height, pd.lines) for pd in ctx.pages])
    labels: dict = {}
    if ctx.use_tags == "auto":
        for pd in ctx.pages:
            if pd.loaded.tags:
                labels.update(page_labels(pd.loaded))
        pages_lines = [(pd.number, pd.lines) for pd in ctx.pages]
        if not labels or coverage(labels, pages_lines) < tuning.TAG_COVERAGE:
            labels = {}
    # Tagged tables also claim their lines before finding page columns.
    if labels:
        tables = [
            replace_overlapping(
                page_tables,
                tag_tables(pd.loaded, labels, pd.lines, ctx.fonts, ctx.limits.max_table_cells),
            )
            for pd, page_tables in zip(ctx.pages, tables, strict=True)
        ]
    figures = [
        find_figures(
            pd.number,
            pd.loaded.width,
            pd.loaded.height,
            pd.loaded.objects,
            pd.lines,
            pd.loaded.text_visible,
            ctx.body_size,
            [t.box for t in page_tables],
        )
        for pd, page_tables in zip(ctx.pages, tables, strict=True)
    ]
    drop_repeated(figures, [pd.loaded.height for pd in ctx.pages])
    obstacles = [
        [f.box for f in figs] + [t.box for t in page_tables]
        for figs, page_tables in zip(figures, tables, strict=True)
    ]
    for pd, page_tables, blocks in zip(ctx.pages, tables, obstacles, strict=True):
        reading_order(pd.lines, blocks)  # sets each line's band and columns
        page_tables.extend(borderless_tables(pd.number, pd.lines, ctx.fonts))
        for t in page_tables:
            if not t.header_rows:
                t.header_rows = header_rows(t)
    ordered = [
        [ln for ln in reading_order(pd.lines, blocks) if ln.role not in ("figure", "table")]
        for pd, blocks in zip(ctx.pages, obstacles, strict=True)
    ]
    spacing = Spacing([[ln for ln in lines if not ln.role] for lines in ordered])
    page_groups = [group_lines(lines, spacing) for lines in ordered]
    groups = join_across_pages(page_groups)
    first_page = ctx.pages[0].number if ctx.pages else 1
    classify(groups, ctx.body_size, first_page)
    if labels:
        apply_to_groups(groups, labels)
        list_depths(groups)
        for pd, figs in zip(ctx.pages, figures, strict=True):
            for fig in figs:
                fig.alt = figure_alt(pd.loaded, fig.box)
    all_figures = [fig for figs in figures for fig in figs]
    attach_captions(all_figures, groups, ctx.body_size)
    groups = place_figures(groups, all_figures)
    groups = place_tables(
        groups, join_tables(tables, [pd.lines for pd in ctx.pages]), ctx.limits.max_table_cells
    )
    return [to_block(g, ctx.fonts) for g in groups]


def join_tables(
    tables_by_page: list[list[Table]], lines_by_page: list[list[Line]] | None = None
) -> list[Table]:
    """7.8: a table continued on the next page with the same column edges.

    Only a table that ends its page (nothing but furniture below it) joins
    one that starts the next page (nothing but furniture above it).
    """
    out: list[Table] = []
    last: Table | None = None  # the table that ended the previous page
    lines_by_page = lines_by_page or [[] for _ in tables_by_page]
    for page_tables, page_lines in zip(tables_by_page, lines_by_page, strict=True):
        ordered = sorted(page_tables, key=lambda t: t.top)
        # The page's text outside its tables and furniture, measured once.
        in_tables = {id(ln) for t in ordered for ln in t.lines}
        body = [
            ln
            for ln in page_lines
            if ln.role not in ("header", "footer", "page_number") and id(ln) not in in_tables
        ]
        body_top = min((ln.bottom for ln in body), default=float("inf"))
        body_bottom = max((ln.top for ln in body), default=float("-inf"))
        for k, table in enumerate(ordered):
            end = last.continuation[-1] if last and last.continuation else last
            if (
                k == 0
                and body_top > table.top + 1  # nothing above it: it starts the page
                and end is not None
                and not table.title  # a table with its own title is a new table
                and table.page == end.page + 1
                and same_columns(end, table)
            ):
                last.continuation.append(table)
                continue
            out.append(table)
        if ordered:
            final = ordered[-1]
            owner = out[-1] if out[-1].page == final.page else last
            ends_page = owner is not None and body_bottom < final.box[3] - 1
            last = owner if ends_page else None
        else:
            last = None
    return out


def place_tables(groups: list[Group], tables: list[Table], max_cells: int) -> list[Group]:
    """Insert tables at their position; a "Table N" caption goes before."""
    pending = sorted(tables, key=lambda t: (t.page, t.top, t.box[0]))
    out: list[Group] = []

    def emit(table: Table) -> None:
        if table.title:
            out.append(Group("paragraph", table.title))
        g = Group("table", table.lines + [ln for t in table.continuation for ln in t.lines])
        g.extra["table"] = table
        g.extra["max_cells"] = max_cells
        out.append(g)

    for g in groups:
        if g.kind == "figure":
            fig = g.extra["figure"]
            page, top, left, right, cols = fig.page, fig.box[1], fig.box[0], fig.box[2], 1
        elif g.lines:
            page, top, left, right = g.first.page, g.first.top, g.first.left, g.first.right
            cols = g.first.columns
        else:
            out.append(g)
            continue
        due = [
            t
            for t in pending
            if t.page < page
            or (
                t.page == page
                and t.top <= top
                and (cols == 1 or (t.box[0] < right and t.box[2] > left))
            )
        ]
        for table in due:
            emit(table)
        if due:
            taken = {id(t) for t in due}
            pending = [t for t in pending if id(t) not in taken]
        out.append(g)
    for table in pending:
        emit(table)
    # A "Table 3" caption printed under its table is written before it.
    for i in range(len(out) - 1):
        if out[i].kind == "table" and out[i + 1].kind == "paragraph" and out[i + 1].lines:
            text = out[i + 1].text.strip()
            if TABLE_CAPTION.match(text) and out[i + 1].first.page == out[i].first.page:
                out[i], out[i + 1] = out[i + 1], out[i]
    return out


def attach_captions(figures: list[Figure], groups: list[Group], body: float) -> None:
    """7.9: a caption directly below a figure, or failing that above it."""
    by_page: dict[int, list[Group]] = {}
    for g in groups:
        if g.kind in ("paragraph", "heading") and g.lines:
            by_page.setdefault(g.first.page, []).append(g)
    taken: set[int] = set()
    for fig in figures:
        x0, y0, x1, y1 = fig.box
        below = above = None
        for g in by_page.get(fig.page, []):
            if id(g) in taken or not _is_caption(g, body):
                continue
            if g.first.right < x0 or g.first.left > x1:
                continue
            # An explicit "Figure 3" caption may sit under a short source
            # line; an unmarked one must be directly next to the figure.
            lines = (
                tuning.CAPTION_FAR_LINES if caption_like(g.text) else tuning.CAPTION_DISTANCE_LINES
            )
            reach = lines * g.first.size * 1.25
            if y1 - 1 <= g.first.top <= y1 + reach and below is None:
                below = g
            if g.last.page == fig.page and y0 - reach <= g.last.bottom <= y0 + 1:
                above = g
        caption = below or above
        if caption is not None:
            taken.add(id(caption))
            fig.caption = caption
    for g in groups:
        if id(g) in taken:
            g.kind = "caption"


def _is_caption(g: Group, body: float) -> bool:
    text = g.text.strip()
    if caption_like(text):
        return True
    line = g.first
    short = len(g.lines) == 1 and len(text) <= tuning.CAPTION_SHORT_CHARS
    return short and (line.size < body * 0.95 or line.italic >= 0.9)


def place_figures(groups: list[Group], figures: list[Figure]) -> list[Group]:
    """Insert each figure at its position in reading order (7.9)."""
    pending = sorted(figures, key=lambda f: (f.page, f.box[1], f.box[0]))
    out: list[Group] = []

    def figure_group(fig: Figure) -> Group:
        g = Group("figure", fig.lines)
        g.extra["figure"] = fig
        return g

    for g in groups:
        if g.kind == "caption":
            continue
        if g.lines and pending:
            page, top = g.first.page, g.first.top
            left, right = g.first.left, g.first.right
            # Every pending figure that comes before this block, not just the
            # first: a figure in another column must not hold back this one.
            due = [
                fig
                for fig in pending
                if fig.page < page
                or (
                    fig.page == page
                    and fig.box[1] <= top
                    and (g.first.columns == 1 or (fig.box[0] < right and fig.box[2] > left))
                )
            ]
            for fig in due:
                out.append(figure_group(fig))
            if due:
                taken = {id(f) for f in due}
                pending = [f for f in pending if id(f) not in taken]
        out.append(g)
    out.extend(figure_group(fig) for fig in pending)
    return out


def body_size(ctx: Context) -> float:
    """The size carrying the most characters, outside monospace fonts (7.2)."""
    counts: Counter = Counter()
    for pd in ctx.pages:
        for ch in pd.loaded.chars:
            if not ctx.fonts[ch.font].monospace:
                counts[round(ch.size * 2) / 2] += 1
    return counts.most_common(1)[0][0] if counts else 10.0


def join_across_pages(page_groups: list[list[Group]]) -> list[Group]:
    """Join a paragraph cut by a page break with its continuation."""
    out: list[Group] = []
    last_body: Group | None = None
    for groups in page_groups:
        first = True
        for group in groups:
            if group.kind == "furniture":
                out.append(group)
                continue
            if first and last_body is not None and can_join_across(last_body, group):
                last_body.lines.extend(group.lines)
                first = False
                continue
            first = False
            out.append(group)
            last_body = group
    return out


def code_text(lines: list[Line], fonts: list[FontInfo]) -> str:
    """Rule 6: one line per printed line, leading spaces kept, blank lines kept."""
    left = min(ln.left for ln in lines)
    deltas = sorted(
        b.baseline - a.baseline
        for a, b in zip(lines, lines[1:], strict=False)
        if a.page == b.page and 0 < b.baseline - a.baseline < 1.6 * a.size
    )
    out: list[str] = []
    for k, line in enumerate(lines):
        if k:
            prev = lines[k - 1]
            step = deltas[len(deltas) // 2] if deltas else line.size * 1.2
            delta = line.baseline - prev.baseline
            if prev.page == line.page and step > 0 and delta > 0:
                blanks = min(round(delta / step) - 1, tuning.MAX_CODE_BLANK_LINES)
                out.extend([""] * max(0, blanks))
        advance = 0.0
        if fonts[line.font].monospace:
            advances = sorted(ch.adv for ch in line.chars if ch.adv > 0)
            advance = (
                advances[len(advances) // 2] if advances else fonts[line.font].advance * line.size
            )
        indent = round((line.left - left) / advance) if advance > 0 else 0
        out.append(" " * max(0, min(indent, tuning.MAX_CODE_INDENT)) + line.text)
    return "\n".join(out)


def figure_block(group: Group) -> Block:
    fig: Figure = group.extra["figure"]
    text, _ = join_lines(group.lines) if group.lines else ("", [])
    caption = None
    lines = list(group.lines)
    if fig.caption is not None:
        caption, _ = join_lines(fig.caption.lines)
        lines += fig.caption.lines
    part_text = "".join(ln.text for ln in lines if ln.page == fig.page)
    parts = [Part(fig.page, fig.box, part_text)]
    for ln in lines:
        if ln.page != fig.page:
            parts.append(Part(ln.page, ln.box, ln.text))
    return Block(
        "figure",
        fig.page,
        fig.box,
        text,
        caption=caption,
        alt=fig.alt,
        parts=parts,
        chars=[(ln.page, ch.index) for ln in lines for ch in ln.chars],
    )


def table_block(group: Group) -> Block:
    table: Table = group.extra["table"]
    rows = cell_texts(table)
    header = table.header_rows
    merged = table.merged
    dropped: list[list[str]] = []
    parts = [Part(table.page, table.box, "".join("".join(r) for r in rows))]
    for cont in table.continuation:
        more = cell_texts(cont)
        merged = merged or cont.merged
        parts.append(Part(cont.page, cont.box, "".join("".join(r) for r in more)))
        if header and more and rows and more[0] == rows[0]:
            dropped.append(more[0])
            more = more[1:]  # the header repeated on the next page, dropped once
        rows.extend(more)
    if sum(len(r) for r in rows) > group.extra["max_cells"]:
        merged = True  # Limits.max_table_cells: written as text
    return Block(
        "table",
        table.page,
        table.box,
        "",
        rows=rows,
        header_rows=header,
        merged=merged,
        dropped_rows=dropped,
        parts=parts,
        chars=[(ln.page, ch.index) for ln in group.lines for ch in ln.chars],
    )


def to_block(group: Group, fonts: list[FontInfo]) -> Block:
    if group.kind == "figure":
        return figure_block(group)
    if group.kind == "table":
        return table_block(group)
    text, runs = join_lines(group.lines)
    if group.kind == "code":
        text = code_text(group.lines, fonts)
        runs = None
    if group.kind == "list_item" and group.marker:
        stripped = strip_marker(text, group.marker)
        runs = drop_prefix(runs, len(text) - len(stripped))
        text = stripped
    parts: list[Part] = []
    for line in group.lines:
        if parts and parts[-1].page == line.page:
            parts[-1].box = union(parts[-1].box, line.box)
            parts[-1].text += line.text
        else:
            parts.append(Part(line.page, line.box, line.text))
    return Block(
        group.kind,
        parts[0].page,
        parts[0].box,
        text,
        source=group.source,
        level=group.level,
        ordered=group.ordered,
        depth=group.depth,
        marker=group.marker,
        role=group.role,
        parts=parts,
        runs=runs,
        chars=[(ln.page, ch.index) for ln in group.lines for ch in ln.chars],
    )


def drop_prefix(runs: list[tuple[str, bool]], count: int) -> list[tuple[str, bool]]:
    """Remove the first ``count`` characters from text runs."""
    out = []
    for text, mono in runs:
        if count >= len(text):
            count -= len(text)
            continue
        out.append((text[count:], mono))
        count = 0
    return out


def make_counts(ctx: Context, blocks: list[Block], count: int, unreadable: int) -> dict[str, int]:
    counts = dict.fromkeys(COUNT_KEYS, 0)
    counts["pages"] = count
    counts["pages_skipped"] = unreadable + sum(1 for pd in ctx.pages if pd.loaded.skipped)
    for pd in ctx.pages:
        counts["characters"] += sum(len(ch.text) for ch in pd.loaded.chars)
        counts["characters_unmapped"] += pd.loaded.unmapped
        if not pd.loaded.skipped and (not pd.loaded.chars or not pd.loaded.text_visible):
            counts["pages_without_text"] += 1
    names = {
        "heading": "headings",
        "paragraph": "paragraphs",
        "list_item": "list_items",
        "code": "code_blocks",
        "table": "tables",
        "figure": "figures",
        "furniture": "furniture",
    }
    for block in blocks:
        counts[names[block.kind]] += 1
    return counts


_PDF_DATE = re.compile(
    r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?'?"
)


def parse_pdf_date(value: str | None) -> str | None:
    """Turn a PDF date string into ISO 8601 text, or ``None``."""
    if not value:
        return None
    m = _PDF_DATE.match(value.strip())
    if not m:
        return None
    year, month, day, hour, minute, second, tz, tzh, tzm = m.groups()
    month = month or "01"
    day = day or "01"
    if not (1 <= int(month) <= 12 and 1 <= int(day) <= 31):
        return None
    if hour is None:
        return f"{year}-{month}-{day}"
    if int(hour) > 23 or int(minute or 0) > 59 or int(second or 0) > 59:
        return f"{year}-{month}-{day}"
    out = f"{year}-{month}-{day}T{hour}:{minute or '00'}:{second or '00'}"
    if tz in ("Z", "z"):
        out += "Z"
    elif tz in ("+", "-") and tzh is not None and int(tzh) <= 23:
        out += f"{tz}{tzh}:{tzm or '00'}"
    return out


def read_metadata(doc: OpenDocument) -> Metadata:
    return Metadata(
        title=clean_metadata(doc.meta_text("Title")),
        author=clean_metadata(doc.meta_text("Author")),
        created=parse_pdf_date(doc.meta_text("CreationDate")),
    )
