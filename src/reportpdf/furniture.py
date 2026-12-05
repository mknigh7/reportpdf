"""Stage 7.5: page headers, footers, and page numbers across pages."""

from __future__ import annotations

import math
import re
from collections import defaultdict

from . import tuning
from .lines import Line

_PAGE_NUMBER = re.compile(
    r"""^(
        [-–—]?\s*\d{1,4}\s*[-–—]?            # 7, - 7 -
      | (page|p\.|pg\.?)\s*\d{1,4}(\s*(of|/)\s*\d{1,4})?       # Page 7, Page 7 of 9
      | \d{1,4}\s*(of|/)\s*\d{1,4}                              # 7 of 9, 7/9
      | [ivxlc]{1,7}                                            # roman numerals
    )$""",
    re.I | re.X,
)


def normalize(text: str) -> str:
    return re.sub(r"\d+", "0", " ".join(text.split()))


def is_page_number(text: str) -> bool:
    return bool(_PAGE_NUMBER.match(" ".join(text.split())))


def mark_furniture(pages: list[tuple[float, list[Line]]]) -> None:
    """Set ``line.role`` on the furniture lines of a document.

    ``pages`` holds each page's height and lines. Documents of one or two
    pages have no furniture detection.
    """
    if len(pages) < 3:
        return
    candidates: dict[str, list[tuple[int, float, Line, str]]] = defaultdict(list)
    for index, (height, lines) in enumerate(pages):
        top_band = height * tuning.FURNITURE_BAND
        bottom_band = height * (1 - tuning.FURNITURE_BAND)
        for line in lines:
            if line.role == "table":
                continue
            mid = (line.top + line.bottom) / 2
            if mid <= top_band:
                band = "header"
            elif mid >= bottom_band:
                band = "footer"
            else:
                continue
            if not line.text.strip():
                continue
            candidates[normalize(line.text)].append((index, line.top, line, band))
    needed = max(tuning.FURNITURE_MIN_PAGES, math.ceil(tuning.FURNITURE_MIN_SHARE * len(pages)))
    for key, items in candidates.items():
        page_number = is_page_number(key)
        items.sort(key=lambda it: (it[1], it[0]))
        clusters: list[list[tuple[int, float, Line, str]]] = []
        for item in items:
            if clusters and item[1] - clusters[-1][0][1] <= tuning.FURNITURE_Y_TOLERANCE:
                clusters[-1].append(item)
            else:
                clusters.append([item])
        confirmed = [c for c in clusters if len({it[0] for it in c}) >= needed]
        if confirmed:
            # The text is furniture; where it sits a little higher or lower
            # on some page, inside the band and at the same size, it is still
            # furniture there (a title that repeats the running header is not).
            sizes = [it[2].size for c in confirmed for it in c]
            low, high = min(sizes), max(sizes)
            for _, _, line, band in items:
                if low * 0.95 <= line.size <= high * 1.05:
                    line.role = "page_number" if page_number else band
        if page_number:
            # A line in the band that is only a page number is one, wherever
            # it sits and however often it repeats.
            for _, _, line, _ in items:
                line.role = "page_number"
