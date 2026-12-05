"""Rendering a region of a page (spec 7.11) and figure references."""

from __future__ import annotations

import ctypes
import math
import re
from dataclasses import dataclass

import pypdfium2.raw as c
from PIL import Image

from . import tuning
from ._pdfium import LOCK, Source, open_document, open_page, page_geometry, read_source
from .errors import Damaged, LimitExceeded
from .geometry import Box, PageTransform
from .limits import Limits

_NUMBER = r"(\d{1,6}(?:\.\d{1,6})?)"
_REFERENCE = re.compile(rf"pdf-figure:([1-9]\d{{0,5}}):{_NUMBER},{_NUMBER},{_NUMBER},{_NUMBER}")


@dataclass(frozen=True, slots=True)
class FigureReference:
    """A region of a page: ``page`` from 1, ``box`` in display points."""

    page: int
    box: Box

    def __str__(self) -> str:
        return f"pdf-figure:{self.page}:" + ",".join(f"{v:.1f}" for v in self.box)


def parse_figure_reference(text: str) -> FigureReference:
    """Parse ``pdf-figure:PAGE:X0,Y0,X1,Y1`` strictly.

    Raises:
        ValueError: the text is not exactly one well-formed reference with
            ``x0 < x1`` and ``y0 < y1``.
    """
    if not isinstance(text, str):
        raise ValueError("a figure reference must be text")
    m = _REFERENCE.fullmatch(text)
    if not m:
        raise ValueError("not a figure reference")
    page = int(m.group(1))
    box = tuple(float(m.group(i)) for i in range(2, 6))
    if not (box[0] < box[2] and box[1] < box[3]):
        raise ValueError("the box of a figure reference must be ordered and nonempty")
    return FigureReference(page, box)  # type: ignore[arg-type]


def render_region(
    source: Source,
    page: int,
    box: Box,
    max_pixels: int = 16_000_000,
    max_side: int = 4096,
    password: str | None = None,
) -> Image.Image:
    """Render ``box`` of page ``page`` (from 1) to an RGB image.

    The box is in display points (see the README). The scale is the largest
    that keeps both sides within ``max_side`` pixels and the area within
    ``max_pixels``, and no more than 200 dots per inch.

    Raises:
        ValueError: the page number or box is invalid for the document.
        LimitExceeded: the box needs more pixels than the limits allow even at
            36 dots per inch.
        NotAPdf, Encrypted, Damaged: as for :func:`reportpdf.convert`.
    """
    if not isinstance(page, int) or page < 1:
        raise ValueError("page numbers start at 1")
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        raise ValueError("a box is four numbers") from None
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        raise ValueError("box coordinates must be finite")
    if not (x0 < x1 and y0 < y1):
        raise ValueError("a box must be ordered and nonempty")
    if max_pixels < 1 or max_side < 1:
        raise ValueError("max_pixels and max_side must be positive")
    data = read_source(source, Limits())
    with open_document(data, password) as doc:
        if page > doc.page_count():
            raise ValueError("the document has no such page")
        with open_page(doc, page - 1) as handle:
            if handle is None:
                raise Damaged("the page could not be read")
            crop, rotation = page_geometry(handle)
            t = PageTransform.create(crop, rotation)
            slack = 1.0
            if x0 < -slack or y0 < -slack or x1 > t.width + slack or y1 > t.height + slack:
                raise ValueError("the box lies outside the page")
            x0, y0 = max(x0, 0.0), max(y0, 0.0)
            x1, y1 = min(x1, t.width), min(y1, t.height)
            if not (x0 < x1 and y0 < y1):
                raise ValueError("the box lies outside the page")
            w_pt, h_pt = x1 - x0, y1 - y0
            scale = min(
                tuning.MAX_RENDER_DPI / 72.0,
                max_side / w_pt,
                max_side / h_pt,
                math.sqrt(max_pixels / (w_pt * h_pt)),
            )
            if scale < tuning.MIN_RENDER_DPI / 72.0:
                raise LimitExceeded("max_pixels")
            width = max(1, min(max_side, math.floor(w_pt * scale)))
            height = max(1, min(max_side, math.floor(h_pt * scale)))
            if width * height > max_pixels:
                raise LimitExceeded("max_pixels")
            return _render(handle, t, x0, y0, scale, width, height)


def _render(handle, t: PageTransform, x0, y0, scale, width, height) -> Image.Image:
    with LOCK:
        bitmap = c.FPDFBitmap_Create(width, height, 0)
        if not bitmap:
            raise LimitExceeded("max_pixels")
        try:
            c.FPDFBitmap_FillRect(bitmap, 0, 0, width, height, 0xFFFFFFFF)
            page_w = round(t.width * scale)
            page_h = round(t.height * scale)
            c.FPDF_RenderPageBitmap(
                bitmap,
                handle,
                -round(x0 * scale),
                -round(y0 * scale),
                page_w,
                page_h,
                0,
                0,
            )
            stride = c.FPDFBitmap_GetStride(bitmap)
            pointer = c.FPDFBitmap_GetBuffer(bitmap)
            raw = ctypes.string_at(pointer, stride * height)
        finally:
            c.FPDFBitmap_Destroy(bitmap)
    return Image.frombuffer("RGB", (width, height), raw, "raw", "BGRX", stride, 1).copy()
