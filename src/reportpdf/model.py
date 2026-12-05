"""The document model returned by :func:`reportpdf.convert` (spec 5.1)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .geometry import Box

BLOCK_KINDS = ("heading", "paragraph", "list_item", "code", "table", "figure", "furniture")
COUNT_KEYS = (
    "pages",
    "characters",
    "characters_unmapped",
    "headings",
    "paragraphs",
    "list_items",
    "code_blocks",
    "tables",
    "figures",
    "furniture",
    "pages_without_text",
    "pages_skipped",
)


@dataclass(frozen=True, slots=True)
class Page:
    """A page as displayed: ``number`` from 1, size in points, rotation in degrees."""

    number: int
    width: float
    height: float
    rotation: int


@dataclass(slots=True)
class Part:
    """One piece of a block on one page. ``text`` is the part's own text."""

    page: int
    box: Box
    text: str = ""


@dataclass(slots=True)
class Block:
    """One structural element, in reading order.

    Fields used by kind:

    - ``heading``: ``level`` (1 to 6)
    - ``list_item``: ``ordered``, ``depth`` (from 0), ``marker``
    - ``code``: ``text`` keeps line breaks and leading spaces
    - ``table``: ``rows`` (cells as strings), ``header_rows``
    - ``figure``: ``caption`` (or ``None``); ``text`` is the text printed
      inside the figure (labels), which the Markdown leaves out
    - ``furniture``: ``role`` is ``"header"``, ``"footer"`` or ``"page_number"``

    ``source`` says what decided the kind: ``"rules"`` or ``"tags"``. A block
    continued across a page break is one block: ``page`` and ``box`` are those
    of its first part, and ``parts`` lists every part.
    """

    kind: str
    page: int
    box: Box
    text: str
    source: str = "rules"
    level: int | None = None
    ordered: bool | None = None
    depth: int | None = None
    marker: str | None = None
    rows: list[list[str]] | None = None
    header_rows: int | None = None
    caption: str | None = None
    # A tagged figure's alternative text (7.10): written when there is no
    # caption; not printed on the page, so not part of conservation.
    alt: str | None = None
    role: str | None = None
    parts: list[Part] = field(default_factory=list)
    # Text runs as (text, monospace) for inline code; not part of the model's
    # public contract.
    runs: list[tuple[str, bool]] | None = None
    # Set when a table cannot be written as a pipe table (merged cells).
    merged: bool = False
    # Header rows repeated on a continuation page, dropped from ``rows``
    # (7.8) but kept here: the page prints them (6.1).
    dropped_rows: list[list[str]] = field(default_factory=list)
    # The characters of the block as (page, PDFium character index); used by
    # the scorer, not part of the public contract.
    chars: list[tuple[int, int]] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        out: dict = {
            "kind": self.kind,
            "page": self.page,
            "box": [round(v, 2) for v in self.box],
            "text": self.text,
            "source": self.source,
        }
        if self.kind == "heading":
            out["level"] = self.level
        elif self.kind == "list_item":
            out["ordered"] = self.ordered
            out["depth"] = self.depth
            out["marker"] = self.marker
        elif self.kind == "table":
            out["rows"] = self.rows
            out["header_rows"] = self.header_rows
            out["merged"] = self.merged
            out["dropped_rows"] = self.dropped_rows
        elif self.kind == "figure":
            out["caption"] = self.caption
            out["alt"] = self.alt
        elif self.kind == "furniture":
            out["role"] = self.role
        out["parts"] = [
            {"page": p.page, "box": [round(v, 2) for v in p.box], "text": p.text}
            for p in self.parts
        ]
        return out


@dataclass(frozen=True, slots=True)
class Metadata:
    """Document information. ``created`` is ISO 8601 text when it could be read."""

    title: str | None = None
    author: str | None = None
    created: str | None = None


@dataclass(slots=True)
class Document:
    """The result of :func:`reportpdf.convert`."""

    pages: list[Page]
    blocks: list[Block]
    metadata: Metadata
    counts: dict[str, int]
    _max_output_bytes: int = 8 * 1024 * 1024
    _markdown: dict[str, str] = field(default_factory=dict)

    def markdown(self, escape: str = "all") -> str:
        """The document as Markdown under the contract of the specification, section 6.

        ``escape="all"`` (the default) backslash-escapes Markdown characters
        anywhere in prose and table cells (rule 10). ``escape="structure"``
        writes them verbatim, so indicators such as ``C:\\Windows``,
        ``example[.]org`` and ``ins_asi`` read as printed; it escapes only a
        character that would start a block at the start of a line, and ``|``
        in table cells. Code blocks are verbatim in both modes.
        """
        cached = self._markdown.get(escape)
        if cached is None:
            from .markdown import to_markdown

            cached = to_markdown(self.blocks, self._max_output_bytes, escape)
            self._markdown[escape] = cached
        return cached

    def to_dict(self) -> dict:
        return {
            "metadata": {
                "title": self.metadata.title,
                "author": self.metadata.author,
                "created": self.metadata.created,
            },
            "counts": dict(self.counts),
            "pages": [
                {
                    "number": p.number,
                    "width": round(p.width, 2),
                    "height": round(p.height, 2),
                    "rotation": p.rotation,
                }
                for p in self.pages
            ],
            "blocks": [b.to_dict() for b in self.blocks],
        }

    def to_json(self) -> str:
        """The whole model as JSON, for debugging and scoring."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=1, sort_keys=False)
