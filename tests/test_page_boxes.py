"""Page boxes inherited from the page tree (7.1, 5.2)."""

from __future__ import annotations

import pytest

import reportpdf


def inherited_box_pdf(rotate: int = 0) -> bytes:
    """A 400 x 600 page whose MediaBox is on the Pages node, not the page."""
    content = b"BT /F1 10 Tf 50 585 Td (Top line) Tj ET BT /F1 10 Tf 50 300 Td (Middle line) Tj ET"
    rot = f" /Rotate {rotate}" if rotate else ""
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 400 600]"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Type /Page /Parent 2 0 R /Contents 4 0 R{rot} >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % k + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


@pytest.mark.parametrize(("rotate", "size"), [(0, (400, 600)), (90, (600, 400)), (270, (600, 400))])
def test_inherited_media_box(rotate, size):
    document = reportpdf.convert(inherited_box_pdf(rotate))
    page = document.pages[0]
    assert (round(page.width), round(page.height)) == size
    text = " ".join(b.text for b in document.blocks)
    assert "Top line" in text and "Middle line" in text
    assert document.counts["characters"] == len("TopLineMiddleline")
