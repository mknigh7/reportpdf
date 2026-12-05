"""Section 8: no stage worse than O(n log n); big pages finish in 20 seconds."""

from __future__ import annotations

import io
import time

import pytest
from reportlab.pdfgen import canvas

import reportpdf

LIMIT = 20.0


def _timed(data: bytes) -> tuple[float, reportpdf.Document]:
    start = time.perf_counter()
    document = reportpdf.convert(data)
    return time.perf_counter() - start, document


@pytest.mark.slow
def test_page_with_100000_small_paths():
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 10)
    c.drawString(72, 750, "A page of very many small shapes.")
    for k in range(100_000):
        x = 20 + (k % 300) * 1.9
        y = 20 + (k // 300) * 2.1
        c.rect(x, y, 1.2, 1.2, fill=1, stroke=0)
    c.save()
    seconds, document = _timed(buf.getvalue())
    assert seconds < LIMIT, seconds
    assert "A page of very many small shapes." in document.markdown()


@pytest.mark.slow
def test_page_with_200000_characters():
    buf = io.BytesIO()
    size = (2000, 2300)
    c = canvas.Canvas(buf, pagesize=size, invariant=1)
    t = c.beginText(10, 2290)
    t.setFont("Courier", 2.5)
    t.setLeading(3)
    # No spaces: PDFium counts spaces and generated line ends towards the
    # page's characters, and the page must stay within the 200,000 limit.
    line = "abcdefghijklmnopqrst0123456789uvwxyzABCDEFGHIJKLMNOPQRST" * 5
    written = 0
    while written + len(line) <= 198_000:
        t.textLine(line)
        written += len(line)
    c.drawText(t)
    c.save()
    seconds, document = _timed(buf.getvalue())
    assert seconds < LIMIT, seconds
    assert document.counts["pages_skipped"] == 0
    assert document.counts["characters"] == written
