"""Regressions for the held-out rotation gaps (6c): tables ruled only
between their rows."""

from __future__ import annotations

import io

from reportlab.pdfgen import canvas

import reportpdf

PROSE = "The quick brown fox jumps over the lazy dog and keeps on running."


def _pdf(draw) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 10)
    for k in range(8):
        c.drawString(72, 740 - 14 * k, PROSE)
    draw(c)
    c.showPage()
    c.save()
    return buf.getvalue()


def _key_values(c, rows, top=560, pitch=24):
    """Rows of a bold key and a value, a rule between each pair of rows."""
    y = top
    for k, (key, value) in enumerate(rows):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(72, y, key)
        c.setFont("Helvetica", 10)
        c.drawString(170, y, value)
        if k + 1 < len(rows):
            c.setLineWidth(0.5)
            c.line(66, y - 8, 330, y - 8)
        y -= pitch
    c.setFont("Helvetica", 10)
    c.drawString(72, y - 30, PROSE)


def _rows(data: bytes) -> list[list[list[str]]]:
    doc = reportpdf.convert(data)
    return [b.rows for b in doc.blocks if b.kind == "table"]


def test_two_rows_with_one_rule_between():
    rows = [("Compile Date", "2019-01-03 07:16:12-05:00"), ("Import Hash", "dbb469cb14550e60")]
    data = _pdf(lambda c: _key_values(c, rows))
    assert _rows(data) == [[[k, v] for k, v in rows]]


def test_three_rows_with_two_rules_between():
    rows = [("Name", "a.dll"), ("Size", "48128 bytes"), ("Type", "PE32 executable")]
    data = _pdf(lambda c: _key_values(c, rows))
    assert _rows(data) == [[[k, v] for k, v in rows]]


def test_rule_between_prose_columns_is_not_a_table():
    def draw(c):
        c.setFont("Helvetica", 10)
        for col in (72, 320):
            for k in range(4):
                c.drawString(col, 600 - 12 * k, "Words of the column above")
            for k in range(4):
                c.drawString(col, 536 - 12 * k, "Words of the column below")
        c.setLineWidth(0.5)
        c.line(66, 556, 546, 556)

    assert _rows(_pdf(draw)) == []


def test_rule_under_a_single_line_is_not_a_table():
    def draw(c):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(72, 560, "Relationships")
        c.setLineWidth(0.5)
        c.line(66, 552, 330, 552)
        c.setFont("Helvetica", 10)
        c.drawString(72, 536, PROSE)

    assert _rows(_pdf(draw)) == []


def _grid_with(extra) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=1)
    c.setFont("Helvetica", 10)
    for y in (560, 536, 512):
        c.line(66, y, 330, y)
    for x in (66, 170, 330):
        c.line(x, 512, x, 560)
    for y, left, right in ((545, "Name", "Value"), (521, "Alpha", "Beta")):
        c.drawString(72, y, left)
        c.drawString(180, y, right)
    extra(c)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_decorative_rules_round_a_grid_do_not_hide_it():
    data = _grid_with(lambda c: (c.line(50, 580, 550, 580), c.line(50, 490, 550, 490)))
    tables = [b for b in reportpdf.convert(data, use_tags="never").blocks if b.kind == "table"]
    assert [(t.rows, t.merged) for t in tables] == [([["Name", "Value"], ["Alpha", "Beta"]], False)]


def test_underline_in_a_cell_does_not_nest_the_grid():
    data = _grid_with(lambda c: c.line(72, 543, 98, 543))
    tables = [b for b in reportpdf.convert(data, use_tags="never").blocks if b.kind == "table"]
    assert [(t.rows, t.merged) for t in tables] == [([["Name", "Value"], ["Alpha", "Beta"]], False)]
