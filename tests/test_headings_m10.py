"""Regressions for the held-out rotation gaps (6b): heading levels."""

from __future__ import annotations

import io

from reportlab.pdfgen import canvas

import reportpdf

FILLER = (
    "The quick brown fox jumps over the lazy dog while the report goes on to "
    "describe the intrusion in some detail."
)


def _pdf(pages) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=1)
    for draw in pages:
        draw(c)
        c.showPage()
    c.save()
    return buf.getvalue()


def _body(c, y, n=6, size=10):
    c.setFont("Helvetica", size)
    for _ in range(n):
        c.drawString(72, y, FILLER)
        y -= size * 1.4
    return y - 10


def _headings(data: bytes) -> list[tuple[int, str]]:
    doc = reportpdf.convert(data, use_tags="never")
    return [(b.level, b.text) for b in doc.blocks if b.kind == "heading"]


def _bibliography(c):
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, 720, "Works Cited")
    y = 696
    c.setFont("Helvetica", 11)
    entries = [
        (
            "Agency. (2018). Top Ten Cybersecurity Mitigation Strategies. Retrieved 2020, from",
            ["https://example.org/documents/what-we-do/top10-mitigation-", "strategies.pdf"],
        ),
        (
            "Fette & Melnikov. (2011). RFC 6455 The WebSocket Protocol. Retrieved from https://",
            ["www.rfc-editor.org/rfc/rfc6455.txt"],
        ),
    ]
    for first, rest in entries:
        c.drawString(72, y, first)
        y -= 13.7
        for line in rest:
            c.drawString(108, y, line)
            y -= 13.7
        y -= 8
    _body(c, y - 10, n=4, size=11)


def _section(title, sub):
    def draw(c):
        c.setFont("Helvetica-Bold", 14)
        c.drawString(72, 720, title)
        y = _body(c, 700)
        c.setFont("Helvetica-BoldOblique", 12)
        c.drawString(72, y, sub)
        _body(c, y - 18)

    return draw


def _cover(c):
    c.setFont("Helvetica", 16)
    c.drawString(300, 700, "National Agency")
    c.drawString(300, 650, "Cybersecurity Advisory")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(200, 500, "A Title for the Advisory")
    c.setFont("Helvetica", 16)
    c.drawString(350, 200, "August 2020 Rev 1.0")


def test_hanging_indent_entries_are_paragraphs_not_headings():
    data = _pdf([_section("Introduction", "Background"), _bibliography])
    texts = [t for _, t in _headings(data)]
    assert "Works Cited" in texts
    assert not any("RFC 6455" in t or "strategies.pdf" in t or "rfc6455" in t for t in texts)
    doc = reportpdf.convert(data, use_tags="never")
    entry = next(b.text for b in doc.blocks if "RFC 6455" in b.text)
    assert entry.endswith("rfc6455.txt")


def test_cover_styles_do_not_push_sections_down():
    data = _pdf(
        [
            _cover,
            _section("Introduction", "Background"),
            _section("Details", "More"),
            _section("Mitigations", "Patching"),
        ]
    )
    levels = dict((t, lv) for lv, t in _headings(data))
    assert levels["A Title for the Advisory"] == 1
    assert levels["Introduction"] == 2 and levels["Details"] == 2
    assert levels["Mitigations"] == 2
    assert levels["Background"] == 3 and levels["More"] == 3 and levels["Patching"] == 3
