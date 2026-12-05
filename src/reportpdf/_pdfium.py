"""Thin, locked access to PDFium through ``pypdfium2.raw``.

PDFium is not thread-safe. Every call into it made by this library happens
while holding :data:`LOCK`, a module-level re-entrant lock. Callers using
PDFium elsewhere in the same process must not call it concurrently with
reportpdf.
"""

from __future__ import annotations

import ctypes
import math
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pypdfium2  # noqa: F401  (initializes the PDFium library)
import pypdfium2.raw as pdfium_c

from .errors import Encrypted, LimitExceeded, NotAPdf
from .limits import Limits

LOCK = threading.RLock()

Source = bytes | bytearray | memoryview | str | os.PathLike


def read_source(source: Source, limits: Limits) -> bytes:
    """Return the bytes of ``source``, enforcing ``max_bytes`` before reading."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
        if len(data) > limits.max_bytes:
            raise LimitExceeded("max_bytes")
        return data
    if isinstance(source, (str, os.PathLike)):
        path = Path(source)
        try:
            size = path.stat().st_size
        except OSError:
            raise NotAPdf("the source could not be read") from None
        if size > limits.max_bytes:
            raise LimitExceeded("max_bytes")
        try:
            with path.open("rb") as handle:
                data = handle.read(limits.max_bytes + 1)
        except OSError:
            raise NotAPdf("the source could not be read") from None
        if len(data) > limits.max_bytes:
            raise LimitExceeded("max_bytes")
        return data
    raise TypeError("source must be bytes or a path")


class OpenDocument:
    """A PDFium document handle and the buffer it reads from."""

    def __init__(self, data: bytes, password: str | None) -> None:
        self._buffer = ctypes.create_string_buffer(data, len(data))
        pw = None if password is None else password.encode("utf-8")
        with LOCK:
            handle = pdfium_c.FPDF_LoadMemDocument64(self._buffer, len(data), pw)
            if not handle:
                code = pdfium_c.FPDF_GetLastError()
                if code in (pdfium_c.FPDF_ERR_PASSWORD, pdfium_c.FPDF_ERR_SECURITY):
                    raise Encrypted("the document needs a password, or the password is wrong")
                raise NotAPdf("the data is not a PDF that can be opened")
        self.handle = handle

    def close(self) -> None:
        with LOCK:
            if self.handle:
                pdfium_c.FPDF_CloseDocument(self.handle)
                self.handle = None

    def page_count(self) -> int:
        with LOCK:
            return pdfium_c.FPDF_GetPageCount(self.handle)

    def is_tagged(self) -> bool:
        with LOCK:
            return bool(pdfium_c.FPDFCatalog_IsTagged(self.handle))

    def meta_text(self, key: str) -> str | None:
        with LOCK:
            needed = pdfium_c.FPDF_GetMetaText(self.handle, key.encode("ascii"), None, 0)
            if needed <= 2:
                return None
            buf = ctypes.create_string_buffer(needed)
            pdfium_c.FPDF_GetMetaText(self.handle, key.encode("ascii"), buf, needed)
        return buf.raw[: needed - 2].decode("utf-16-le", errors="replace")


@contextmanager
def open_document(data: bytes, password: str | None) -> Iterator[OpenDocument]:
    doc = OpenDocument(data, password)
    try:
        yield doc
    finally:
        doc.close()


@contextmanager
def open_page(doc: OpenDocument, index: int):
    """Load one page; yields the handle or ``None`` if PDFium cannot load it."""
    with LOCK:
        page = pdfium_c.FPDF_LoadPage(doc.handle, index)
    try:
        yield page or None
    finally:
        if page:
            with LOCK:
                pdfium_c.FPDF_ClosePage(page)


def page_geometry(page) -> tuple[tuple[float, float, float, float], int]:
    """Return the crop box (left, bottom, right, top) in user space and rotation.

    FPDF_GetPageBoundingBox gives the crop box clipped to the media box and
    follows boxes inherited from the page tree; FPDFPage_GetCropBox and
    FPDFPage_GetMediaBox read only the page's own dictionary.
    """
    with LOCK:
        rotation = pdfium_c.FPDFPage_GetRotation(page) % 4 * 90
        rect = pdfium_c.FS_RECTF()
        if pdfium_c.FPDF_GetPageBoundingBox(page, ctypes.byref(rect)):
            x0, x1 = sorted((rect.left, rect.right))
            y0, y1 = sorted((rect.bottom, rect.top))
            if all(math.isfinite(v) for v in (x0, y0, x1, y1)) and x0 < x1 and y0 < y1:
                return (x0, y0, x1, y1), rotation
        left, bottom, right, top = (ctypes.c_float() for _ in range(4))
        refs = [ctypes.byref(v) for v in (left, bottom, right, top)]
        ok = pdfium_c.FPDFPage_GetCropBox(page, *refs)
        if not ok:
            ok = pdfium_c.FPDFPage_GetMediaBox(page, *refs)
        if ok:
            crop = (left.value, bottom.value, right.value, top.value)
        else:
            crop = (
                0.0,
                0.0,
                pdfium_c.FPDF_GetPageWidthF(page),
                pdfium_c.FPDF_GetPageHeightF(page),
            )
        media = (ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float())
        if pdfium_c.FPDFPage_GetMediaBox(page, *(ctypes.byref(v) for v in media)):
            mb = tuple(v.value for v in media)
            # PDFium clips the crop box to the media box when rendering.
            crop = (
                max(min(crop[0], crop[2]), min(mb[0], mb[2])),
                max(min(crop[1], crop[3]), min(mb[1], mb[3])),
                min(max(crop[0], crop[2]), max(mb[0], mb[2])),
                min(max(crop[1], crop[3]), max(mb[1], mb[3])),
            )
        rotation = pdfium_c.FPDFPage_GetRotation(page) % 4 * 90
    return crop, rotation
