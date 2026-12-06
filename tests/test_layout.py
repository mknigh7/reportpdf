"""Regressions for layout stages (review findings on M1-M3)."""

from __future__ import annotations

import io
import time

import pytest
from reportlab.pdfgen import canvas

import reportpdf


def _pdf(draw, pages=1, size=(612, 792)) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size, invariant=1)
    for k in range(pages):
        c.setFont("Helvetica", 10)
        draw(c, k)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_many_lines_is_not_quadratic():
    n = 30_000

    def draw(c, _):
        t = c.beginText(72, 14 * n + 72)
        t.setFont("Helvetica", 10)
        t.setLeading(14)
        for _ in range(n):
            t.textLine("a")
        c.drawText(t)

    data = _pdf(draw, size=(612, 14 * n + 144))
    start = time.perf_counter()
    document = reportpdf.convert(data)
    assert time.perf_counter() - start < 15
    assert document.counts["characters"] == n


def test_numbered_items_with_helvetica_dot():
    def draw(c, _):
        c.drawString(72, 700, "1. First item")
        c.drawString(72, 680, "2. Second item")

    blocks = reportpdf.convert(_pdf(draw)).blocks
    assert [(b.kind, b.marker, b.text) for b in blocks] == [
        ("list_item", "1.", "First item"),
        ("list_item", "2.", "Second item"),
    ]


def test_list_item_after_page_break_is_not_joined():
    def draw(c, k):
        if k == 0:
            c.drawString(72, 72, "a) first item")
        else:
            c.drawString(72, 720, "b) second item")

    blocks = reportpdf.convert(_pdf(draw, pages=2)).blocks
    assert [(b.kind, b.marker, b.text) for b in blocks] == [
        ("list_item", "a)", "first item"),
        ("list_item", "b)", "second item"),
    ]


def test_ruled_table_keeps_dates_and_counts_near_page_edge():
    def draw(c, k):
        for y in (782, 762, 742, 722):
            c.line(72, y, 360, y)
        for x in (72, 180, 290, 360):
            c.line(x, 722, x, 782)
        rows = [
            ("Location", "Date", "Count"),
            ("Rosemead", f"07/0{k + 1}/2015", "38"),
            ("San Diego", "08/12/2015", "129"),
        ]
        for y, row in zip((769, 749, 729), rows, strict=True):
            for x, value in zip((77, 185, 295), row, strict=True):
                c.drawString(x, y, value)
        c.drawCentredString(306, 25, str(k + 1))

    document = reportpdf.convert(_pdf(draw, pages=3))
    assert "| Rosemead | 07/01/2015 | 38 |" in document.markdown()
    assert [b.text for b in document.blocks if b.kind == "furniture"] == ["1", "2", "3"]


def _code_blocks(data: bytes) -> list[str]:
    return [b.text for b in reportpdf.convert(data).blocks if b.kind == "code"]


def test_horizontal_scaling_keeps_monospace_spacing():
    def draw(c, _):
        for k, scale in enumerate((200, 80)):
            t = c.beginText(72, 720 - 100 * k)
            t.setFont("Courier", 10)
            t.setHorizScale(scale)
            t.textLine("whoami /all")
            t.textLine("    indented")
            c.drawText(t)

    assert _code_blocks(_pdf(draw)) == ["whoami /all\n    indented"] * 2


def test_wide_spaces_stay_on_one_code_line():
    def draw(c, _):
        t = c.beginText(72, 720)
        t.setFont("Courier", 10)
        t.textLine("cp        source        destination")
        t.textLine("ls")
        c.drawText(t)

    assert _code_blocks(_pdf(draw)) == ["cp        source        destination\nls"]


def test_indented_code_line_joins_with_indentation():
    def draw(c, _):
        t = c.beginText(72, 720)
        t.setFont("Courier", 10)
        t.setLeading(12)
        t.textLine("try:")
        t.textLine("    run()")
        c.drawText(t)

    assert _code_blocks(_pdf(draw)) == ["try:\n    run()"]


def test_many_small_shapes_beside_lines_are_fast():
    def draw(c, _):
        for i in range(3000):
            c.drawString(72 + 40 * i, 700, "a")
        for _ in range(30_000):
            c.rect(120500, 702, 2, 2, fill=1, stroke=0)

    data = _pdf(draw, size=(121000, 792))
    start = time.perf_counter()
    reportpdf.convert(data)
    assert time.perf_counter() - start < 10


def _figures(data: bytes):
    return [b for b in reportpdf.convert(data).blocks if b.kind == "figure"]


def _img():
    from PIL import Image
    from reportlab.lib.utils import ImageReader

    return ImageReader(Image.new("RGB", (8, 8), (200, 30, 30)))


def test_pdf_without_text_layer_has_empty_conversion():
    def draw(c, _):
        c.drawImage(_img(), 0, 0, 612, 792)

    document = reportpdf.convert(_pdf(draw))
    assert document.counts["pages_without_text"] == 1
    assert document.blocks == []
    assert document.markdown() == ""


def test_many_large_boxes_cluster_fast():
    def draw(c, _):
        c.drawString(72, 1450, "Graphic clustering stress test.")
        c.setFillColorRGB(0.1, 0.2, 0.8)
        for _ in range(12_000):
            c.rect(100, 100, 1200, 1200, fill=1, stroke=0)

    start = time.perf_counter()
    reportpdf.convert(_pdf(draw, size=(1500, 1500)))
    assert time.perf_counter() - start < 10


def test_crowded_cell_does_not_merge_distant_figures():
    def draw(c, _):
        c.drawString(72, 700, "Two illustrations on this page.")
        c.drawImage(_img(), 72, 400, 100, 100)
        c.drawImage(_img(), 187, 400, 100, 100)
        c.setFillColorRGB(0, 0, 0)
        for _ in range(201):
            c.rect(165, 450, 2, 2, fill=1, stroke=0)

    assert len(_figures(_pdf(draw))) == 2


@pytest.mark.parametrize(("offset_y", "figure_count"), [(90, 2), (0, 1)])
def test_raster_images_at_corners_separate_but_edge_aligned_tiles_join(offset_y, figure_count):
    def draw(c, _):
        c.drawString(72, 700, "Two illustrations on this page.")
        c.drawImage(_img(), 72, 400, 100, 100)
        c.drawImage(_img(), 162, 400 - offset_y, 100, 100)

    assert len(_figures(_pdf(draw))) == figure_count


def test_left_column_figure_keeps_its_place():
    def draw(c, _):
        for x in (72, 330):
            for k in range(5):
                c.drawString(x, 700 - 14 * k, f"intro line {k} of the column")
                c.drawString(x, 430 - 14 * k, f"closing line {k} of the column")
        c.drawImage(_img(), 72, 450, 180, 100)
        c.drawImage(_img(), 330, 540, 180, 80)

    kinds = [(b.kind, round(b.box[0])) for b in reportpdf.convert(_pdf(draw)).blocks]
    left_figure = kinds.index(("figure", 72))
    right_text = [i for i, (k, x) in enumerate(kinds) if k == "paragraph" and x >= 300]
    assert left_figure < right_text[0]


def test_narrow_gutters_keep_three_prose_columns_in_order():
    def draw(c, _):
        for column, x in zip(("Alpha", "Bravo", "Charlie"), (45, 222, 399), strict=True):
            for k in range(8):
                text = f"{column} line {k} continues in this column."
                line = c.beginText(x, 700 - 13 * k)
                line.setHorizScale(100 * 168 / c.stringWidth(text, "Helvetica", 10))
                line.textLine(text)
                c.drawText(line)

    document = reportpdf.convert(_pdf(draw))
    assert document.counts["tables"] == 0
    markdown = document.markdown()
    assert markdown.index("Alpha line 7") < markdown.index("Bravo line 0")
    assert markdown.index("Bravo line 7") < markdown.index("Charlie line 0")


def test_label_outside_page_keeps_reference_valid():
    def draw(c, _):
        c.drawImage(_img(), 0, 300, 200, 200)
        c.setFont("Helvetica", 9)
        c.drawString(-3, 400, "Wide label")
        c.setFont("Helvetica", 10)
        c.drawString(300, 700, "A normal sentence of body text sits elsewhere on the page.")

    document = reportpdf.convert(_pdf(draw))
    import re

    for ref in re.findall(r"\]\((pdf-figure:[^)]*)\)", document.markdown()):
        figure = reportpdf.parse_figure_reference(ref)
        reportpdf.render_region(_pdf(draw), figure.page, figure.box)


def _grid(c, xs, ys):
    for x in xs:
        c.line(x, ys[0], x, ys[-1])
    for y in ys:
        c.line(xs[0], y, xs[-1], y)


def _tables(data: bytes):
    return [b for b in reportpdf.convert(data).blocks if b.kind == "table"]


def test_two_line_cells_stay_in_their_row():
    def draw(c, _):
        _grid(c, (50, 250, 450), (600, 650, 700))
        for x in (60, 260):
            c.drawString(x, 680, "first line")
            c.drawString(x, 666, "second line")
            c.drawString(x, 630, "third line")
            c.drawString(x, 616, "fourth line")

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and len(tables[0].rows) == 2
    assert tables[0].rows[0] == ["first line second line"] * 2


def test_separate_tables_on_consecutive_pages_stay_apart():
    def draw(c, k):
        c.drawString(50, 740, f"Table {k + 1}: Separate experiment")
        _grid(c, (50, 250, 450), (600, 650, 700))
        c.setFont("Helvetica-Bold", 10)
        c.drawString(60, 680, "Key")
        c.drawString(260, 680, "Value")
        c.setFont("Helvetica", 10)
        c.drawString(60, 630, f"k{k}")
        c.drawString(260, 630, f"v{k}")
        c.drawString(50, 500, f"Conclusions of experiment {k + 1} follow here.")

    blocks = reportpdf.convert(_pdf(draw, pages=2)).blocks
    kinds = [b.kind for b in blocks]
    assert kinds.count("table") == 2
    assert kinds == ["paragraph", "table", "paragraph"] * 2


def test_nested_table_is_written_as_text():
    def draw(c, _):
        _grid(c, (50, 300, 550), (200, 450, 700))
        _grid(c, (70, 170, 270), (480, 580, 680))
        for x, y in ((80, 650), (180, 650), (80, 550), (180, 550)):
            c.drawString(x, y, "inner")
        for x, y in ((310, 650), (60, 400), (310, 400)):
            c.drawString(x, y, "outer")

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and tables[0].merged


def test_many_ruled_rows_are_fast():
    n = 8000

    def draw(c, _):
        c.setLineWidth(0.5)
        for r in range(n + 1):
            c.line(50, 100 + 3 * r, 450, 100 + 3 * r)
        for x in (50, 250, 450):
            c.line(x, 100, x, 100 + 3 * n)
        c.drawString(60, 101, "a")
        c.drawString(260, 101, "b")

    data = _pdf(draw, size=(612, 3 * n + 200))
    start = time.perf_counter()
    reportpdf.convert(data)
    assert time.perf_counter() - start < 4


def _table_rows(data: bytes, mode: str = "auto"):
    return [b for b in reportpdf.convert(data, use_tags=mode).blocks if b.kind == "table"]


def test_tagged_table_is_used():
    from synthetic.tagged import tagged_pdf

    rows = [
        [[(72, 700, 10, "Key")], [(300, 700, 10, "Value")]],
        [[(72, 680, 10, "alpha")], [(300, 680, 10, "one")]],
        [[(72, 660, 10, "beta")], [(300, 660, 10, "two")]],
    ]
    tables = _table_rows(tagged_pdf([rows]))
    assert len(tables) == 1
    assert tables[0].rows == [["Key", "Value"], ["alpha", "one"], ["beta", "two"]]


def test_tagged_spanning_cell_makes_table_merged():
    from synthetic.tagged import tagged_pdf

    rows = [
        [[(72, 700, 10, "Group")], [(400, 700, 10, "Status")]],
        [[(72, 680, 10, "Key")], [(250, 680, 10, "Value")], [(400, 680, 10, "OK")]],
        [[(72, 660, 10, "Key2")], [(250, 660, 10, "Value2")], [(400, 660, 10, "OK2")]],
    ]
    tables = _table_rows(tagged_pdf([rows]))
    assert len(tables) == 1 and tables[0].merged


def test_tagged_cell_keeps_superscript_after_text():
    from synthetic.tagged import tagged_pdf

    rows = [
        [[(72, 700, 10, "Site")], [(300, 700, 10, "Note")]],
        [[(72, 680, 10, "example.com"), (132, 684, 6, "1")], [(300, 680, 10, "seen")]],
    ]
    data = tagged_pdf([rows])
    tables = _table_rows(data)
    plain = [b.text for b in reportpdf.convert(data, use_tags="never").blocks]
    # The superscript stays after its text, as the rules order it.
    assert tables[0].rows[1][0] == "example.com 1" and "example.com 1" in plain


def test_sparse_tagged_table_is_bounded():
    from synthetic.tagged import tagged_pdf

    # Letters 2 points apart: PDFium drops identical glyphs that overlap.
    first = [[(10 + 2 * k, 2990, 2, "A")] for k in range(1000)]
    rows = [first] + [[[(10, 2985 - 2.5 * r, 2, "A")]] for r in range(999)]
    start = time.perf_counter()
    document = reportpdf.convert(tagged_pdf([rows], size=(2100, 3000)))
    assert time.perf_counter() - start < 10
    assert document.counts["characters"] == 1999


def test_many_tagged_tables_are_fast():
    from synthetic.tagged import tagged_pdf

    tables = []
    for t in range(1500):
        y = 29990 - 20 * t
        tables.append(
            [
                [[(72, y, 4, "a")], [(300, y, 4, "b")]],
                [[(72, y - 6, 4, "c")], [(300, y - 6, 4, "d")]],
            ]
        )
    start = time.perf_counter()
    reportpdf.convert(tagged_pdf(tables, size=(612, 30000)))
    assert time.perf_counter() - start < 15


def test_wrapped_bold_labels_stay_in_their_row():
    def draw(c, _):
        _grid(c, (50, 250, 450), (600, 650, 700))
        c.setFont("Helvetica-Bold", 10)
        c.drawString(60, 680, "Initial")
        c.drawString(60, 666, "access")
        c.drawString(60, 630, "Credential")
        c.drawString(60, 616, "theft")
        c.setFont("Helvetica", 10)
        c.drawString(260, 680, "Phishing")
        c.drawString(260, 666, "email")
        c.drawString(260, 630, "Browser")
        c.drawString(260, 616, "passwords")

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and len(tables[0].rows) == 2


def test_tagged_colspan_with_equal_cell_counts_is_merged():
    from synthetic.tagged import tagged_pdf

    rows = [
        [{"runs": [(72, 700, 10, "Group")], "colspan": 2}, [(400, 700, 10, "Status")]],
        [[(72, 680, 10, "Name")], {"runs": [(250, 680, 10, "Details")], "colspan": 2}],
        [{"runs": [(72, 660, 10, "Other")], "colspan": 2}, [(400, 660, 10, "Done")]],
    ]
    tables = _table_rows(tagged_pdf([rows]))
    assert len(tables) == 1 and tables[0].merged


def test_title_case_wrapped_labels_stay_in_their_row():
    def draw(c, _):
        _grid(c, (50, 250, 450), (600, 650, 700))
        c.setFont("Helvetica-Bold", 10)
        for y, text in ((680, "Initial"), (666, "Access"), (630, "Credential"), (616, "Theft")):
            c.drawString(60, y, text)
        c.setFont("Helvetica", 10)
        for y, text in ((680, "Phishing"), (666, "Email"), (630, "Browser"), (616, "Passwords")):
            c.drawString(260, y, text)

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and tables[0].rows[0] == ["Initial Access", "Phishing Email"]


def test_many_tagged_tables_join_check_is_linear():
    from synthetic.tagged import tagged_pdf

    tables = []
    for t in range(6000):
        y = 120010 - 20 * t
        tables.append(
            [
                [[(72, y, 4, "a")], [(300, y, 4, "b")]],
                [[(72, y - 6, 4, "c")], [(300, y - 6, 4, "d")]],
            ]
        )
    start = time.perf_counter()
    reportpdf.convert(tagged_pdf(tables, size=(612, 120020)))
    assert time.perf_counter() - start < 30


def _records(c, rows, ys_text, pitch):
    """Two ruled boxes, each holding records spaced ``pitch`` apart."""
    _grid(c, (50, 150, 550), (480, 590, 700))
    for top, records in zip(ys_text, rows, strict=True):
        for k, (key, value) in enumerate(records):
            y = top - k * pitch
            if key:
                c.drawString(60, y, key)
            if value:
                c.drawString(160, y, value)


def test_spaced_key_value_records_split_into_rows():
    def draw(c, _):
        records = [
            [("Filename", "a.zip"), ("MD5", "0123abcd"), ("SHA256", "4567ef01")],
            [("Filename", "b.exe"), ("MD5", "89abcdef"), ("SHA256", "fedcba98")],
        ]
        _records(c, records, (680, 570), 24)

    tables = _tables(_pdf(draw))
    assert len(tables) == 1
    assert tables[0].rows == [
        ["Filename", "a.zip"],
        ["MD5", "0123abcd"],
        ["SHA256", "4567ef01"],
        ["Filename", "b.exe"],
        ["MD5", "89abcdef"],
        ["SHA256", "fedcba98"],
    ]


def test_tightly_leaded_records_stay_one_row():
    # The same layout at the leading of wrapped text: one row per box.
    def draw(c, _):
        records = [
            [("Filename", "a.zip"), ("MD5", "0123abcd")],
            [("Filename", "b.exe"), ("MD5", "89abcdef")],
        ]
        _records(c, records, (680, 570), 13)

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and tables[0].rows[0] == ["Filename MD5", "a.zip 0123abcd"]


def test_spaced_value_without_key_continues_the_record():
    # A value line with no key beside it joins the record above it, and a
    # key line with no value beside it joins the key above it.
    def draw(c, _):
        records = [
            [("Hashes", "0123abcd"), ("", "4567ef01"), ("Size", "10 bytes")],
            [("File", "b.exe"), ("Name", ""), ("Type", "PE")],
        ]
        _records(c, records, (680, 570), 24)

    tables = _tables(_pdf(draw))
    assert len(tables) == 1
    assert tables[0].rows == [
        ["Hashes", "0123abcd 4567ef01"],
        ["Size", "10 bytes"],
        ["File Name", "b.exe"],
        ["Type", "PE"],
    ]


def test_row_split_is_not_quadratic():
    # One ruled row holding 4,000 records on a tall page.
    def draw(c, _):
        _grid(c, (50, 100, 250), (20, 16100, 16200, 16300, 16400))
        for y in (16150, 16250, 16350):
            c.drawString(60, y, "key")
            c.drawString(110, y, "value")
        c.setFont("Helvetica", 2)
        for k in range(4000):
            y = 16090 - k * 4
            c.drawString(60, y, "k")
            c.drawString(110, y, "v")

    start = time.perf_counter()
    tables = _tables(_pdf(draw, size=(612, 16420)))
    assert time.perf_counter() - start < 30
    assert tables and len(tables[0].rows) > 3000


def test_sparse_wide_row_is_not_split():
    # Two filled cells in a 40-column row: records fill most columns, so this
    # row is not split (a split would allocate rows times columns cells).
    xs = tuple(50 + 12 * k for k in range(41))

    def draw(c, _):
        _grid(c, xs, (300, 600, 700))
        c.setFont("Helvetica", 2)
        for k in range(60):
            c.drawString(52, 590 - 4 * k, "k")
            c.drawString(64, 590 - 4 * k, "v")
        for x in xs[:-1]:
            c.drawString(x + 2, 680, "h")

    tables = _tables(_pdf(draw))
    assert tables and len(tables[0].rows) == 2


@pytest.mark.xfail(
    strict=True,
    reason="known gap: wrapped cells double-spaced in every column look like records",
)
def test_double_spaced_wrapped_cells_stay_joined():
    def draw(c, _):
        _grid(c, (50, 250, 450), (600, 650, 700))
        for x in (60, 260):
            c.drawString(x, 680, "This sentence continues")
            c.drawString(x, 660, "on the second printed line.")
            c.drawString(x, 630, "Another sentence that")
            c.drawString(x, 610, "wraps onto a second line.")

    tables = _tables(_pdf(draw))
    assert len(tables) == 1 and len(tables[0].rows) == 2
