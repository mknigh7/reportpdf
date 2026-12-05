"""Structure-tree labels for characters (used by stage 7.10 and the scorer)."""

from __future__ import annotations

from dataclasses import dataclass

from .load import LoadedPage, TagElement

# Element types whose characters count as covered by tags (7.10).
CONTENT_TYPES = frozenset(
    {
        "P",
        "H",
        "H1",
        "H2",
        "H3",
        "H4",
        "H5",
        "H6",
        "L",
        "LI",
        "LBody",
        "Table",
        "TR",
        "TH",
        "TD",
        "Code",
        "Caption",
        "Figure",
        "BlockQuote",
        "TOC",
        "TOCI",
    }
)
HEADING_TYPES = {"H": 0, "H1": 1, "H2": 2, "H3": 3, "H4": 4, "H5": 5, "H6": 6}


@dataclass(frozen=True, slots=True)
class CharTag:
    """What the structure tree says about one character.

    Element indexes refer to ``LoadedPage.tags``; -1 means none.
    """

    covered: bool
    heading: int  # element index of the nearest heading ancestor
    level: int  # 1..6, or 0 for "H" without a level
    list_item: int  # nearest LI
    cell: int  # nearest TD or TH
    table: int  # nearest Table
    paragraph: int  # nearest P
    code: bool
    caption: int  # nearest Caption
    figure: int  # nearest Figure


NO_TAG = CharTag(False, -1, 0, -1, -1, -1, -1, False, -1, -1)


def element_of_mcid(elements: list[TagElement]) -> dict[int, int]:
    out: dict[int, int] = {}
    for el in elements:
        for mcid in el.mcids:
            out.setdefault(mcid, el.index)
    return out


def describe(elements: list[TagElement], index: int) -> CharTag:
    """The labels of an element, from its ancestors (nearest first)."""
    covered = False
    heading = list_item = cell = table = paragraph = caption = figure = -1
    level = 0
    code = False
    seen = 0
    while index >= 0 and seen < 128:
        el = elements[index]
        kind = el.type
        if kind in CONTENT_TYPES:
            covered = True
        if kind in HEADING_TYPES and heading < 0:
            heading = el.index
            level = HEADING_TYPES[kind]
        elif kind in ("LI", "LBody", "Lbl") and list_item < 0:
            list_item = el.index if kind == "LI" else _ancestor(elements, el.index, "LI")
        elif kind in ("TD", "TH") and cell < 0:
            cell = el.index
        elif kind == "Table" and table < 0:
            table = el.index
        elif kind == "P" and paragraph < 0:
            paragraph = el.index
        elif kind == "Code":
            code = True
        elif kind == "Caption" and caption < 0:
            caption = el.index
        elif kind == "Figure" and figure < 0:
            figure = el.index
        index = el.parent
        seen += 1
    return CharTag(
        covered, heading, level, list_item, cell, table, paragraph, code, caption, figure
    )


def _ancestor(elements: list[TagElement], index: int, kind: str) -> int:
    seen = 0
    while index >= 0 and seen < 128:
        if elements[index].type == kind:
            return index
        index = elements[index].parent
        seen += 1
    return -1


def char_tags(page: LoadedPage) -> list[CharTag]:
    """One :class:`CharTag` per character of ``page.chars``."""
    elements = page.tags or []
    if not elements:
        return [NO_TAG] * len(page.chars)
    by_mcid = element_of_mcid(elements)
    cache: dict[int, CharTag] = {}
    out = []
    for ch in page.chars:
        index = by_mcid.get(ch.mcid, -1) if ch.mcid >= 0 else -1
        if index < 0:
            out.append(NO_TAG)
            continue
        tag = cache.get(index)
        if tag is None:
            tag = describe(elements, index)
            cache[index] = tag
        out.append(tag)
    return out
