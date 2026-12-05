"""Public interface: errors, limits, metadata, JSON, CLI, rendering (spec 5, 7.11, 8)."""

from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest
from reportlab.lib import pdfencrypt
from reportlab.pdfgen import canvas

import reportpdf
from reportpdf import Limits
from synthetic import generators as g


def simple_pdf(pages=1, text="Hello report", title=None, encrypt=None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=g.A4, invariant=1, encrypt=encrypt)
    if title:
        c.setTitle(title)
        c.setAuthor("A. Writer")
    for k in range(pages):
        c.setFont("Helvetica", 10)
        c.drawString(72, 700, f"{text} {k + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def test_not_a_pdf():
    for data in (b"", b"hello world", b"%PDF-1.7\n garbage"):
        with pytest.raises(reportpdf.NotAPdf):
            reportpdf.convert(data)


def test_missing_file_is_not_a_pdf(tmp_path):
    with pytest.raises(reportpdf.NotAPdf) as info:
        reportpdf.convert(tmp_path / "secret-name.pdf")
    assert "secret-name" not in str(info.value)


def test_encrypted():
    enc = pdfencrypt.StandardEncryption("s3cret-pw", ownerPassword="owner-pw", strength=128)
    data = simple_pdf(text="Classified words", encrypt=enc)
    with pytest.raises(reportpdf.Encrypted) as info:
        reportpdf.convert(data)
    with pytest.raises(reportpdf.Encrypted) as wrong:
        reportpdf.convert(data, password="nope-pw")
    assert "nope-pw" not in str(wrong.value) and "Classified" not in str(info.value)
    document = reportpdf.convert(data, password="s3cret-pw")
    assert "Classified words 1" in document.markdown()


def test_errors_are_subclasses():
    for cls in (reportpdf.NotAPdf, reportpdf.Encrypted, reportpdf.LimitExceeded, reportpdf.Damaged):
        assert issubclass(cls, reportpdf.Error)


def test_limits():
    data = simple_pdf(pages=3)
    with pytest.raises(reportpdf.LimitExceeded) as info:
        reportpdf.convert(data, max_pages=2)
    assert info.value.limit == "max_pages"
    with pytest.raises(reportpdf.LimitExceeded):
        reportpdf.convert(data, limits=Limits(max_pages=2))
    with pytest.raises(reportpdf.LimitExceeded) as info:
        reportpdf.convert(data, limits=Limits(max_bytes=100))
    assert info.value.limit == "max_bytes"
    with pytest.raises(reportpdf.LimitExceeded) as info:
        reportpdf.convert(data, limits=Limits(max_output_bytes=10)).markdown()
    assert info.value.limit == "max_output_bytes"
    document = reportpdf.convert(data, limits=Limits(max_characters_per_page=5))
    assert document.counts["pages_skipped"] == 3
    assert document.blocks == []


def test_max_objects_per_page_keeps_text():
    case = g.figure_raster()
    document = reportpdf.convert(case.pdf, limits=Limits(max_objects_per_page=1))
    assert document.counts["characters"] == reportpdf.convert(case.pdf).counts["characters"]


def test_metadata_counts_json():
    data = simple_pdf(pages=2, title="Report Title")
    document = reportpdf.convert(data)
    assert document.metadata.title == "Report Title"
    assert document.metadata.author == "A. Writer"
    assert document.metadata.created is None or document.metadata.created[:4].isdigit()
    assert document.counts["pages"] == 2
    assert document.counts["characters"] == 2 * len("Helloreport1")
    assert document.counts["pages_without_text"] == 0
    model = json.loads(document.to_json())
    assert model["counts"] == document.counts
    assert [p["number"] for p in model["pages"]] == [1, 2]


def test_pdf_date():
    from reportpdf.convert import parse_pdf_date

    assert parse_pdf_date("D:20240207093000-05'00'") == "2024-02-07T09:30:00-05:00"
    assert parse_pdf_date("D:2024") == "2024-01-01"
    assert parse_pdf_date("D:20241399") is None
    assert parse_pdf_date("garbage") is None


def test_deterministic():
    case = g.headings_sizes()
    a = reportpdf.convert(case.pdf)
    b = reportpdf.convert(case.pdf)
    assert a.markdown() == b.markdown() and a.to_json() == b.to_json()


def test_cli(tmp_path):
    path = tmp_path / "doc.pdf"
    path.write_bytes(simple_pdf())
    run = [sys.executable, "-m", "reportpdf"]
    out = subprocess.run([*run, str(path)], capture_output=True, text=True, check=True)
    assert "Hello report 1" in out.stdout
    out = subprocess.run(
        [*run, str(path), "--json", "--no-tags"], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout)["counts"]["pages"] == 1
    png = tmp_path / "region.png"
    subprocess.run([*run, str(path), "--render", "1:60,80,300,160", str(png)], check=True)
    assert png.stat().st_size > 0
    bad = subprocess.run([*run, str(tmp_path / "none.pdf")], capture_output=True, text=True)
    assert bad.returncode == 2


def test_parse_figure_reference():
    ref = reportpdf.parse_figure_reference("pdf-figure:3:72.0,100.5,523.0,380.0")
    assert ref.page == 3 and ref.box == (72.0, 100.5, 523.0, 380.0)
    assert str(ref) == "pdf-figure:3:72.0,100.5,523.0,380.0"
    for bad in (
        "pdf-figure:0:1,2,3,4",
        "pdf-figure:3:5,2,3,4",
        "pdf-figure:3:1,2,3",
        " pdf-figure:3:1,2,3,4",
        "pdf-figure:3:1,2,3,4\n",
        "pdf-figure:3:-1,2,3,4",
        "pdf-figure:03:1,2,3,4",
        "pdf-figure:3:1e3,2,3,4",
        "pdf-figure:3:nan,2,3,4",
    ):
        with pytest.raises(ValueError):
            reportpdf.parse_figure_reference(bad)


def _dark_share(image) -> float:
    histogram = image.convert("L").histogram()
    return sum(histogram[:128]) / sum(histogram)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_render_region_rotated(rotation):
    case = g.rotated(rotation)
    x0, y0, x1, y1 = case.notes["rect"]
    image = reportpdf.render_region(case.pdf, 1, (x0, y0, x1, y1))
    assert image.mode == "RGB"
    assert abs(image.size[0] - (x1 - x0) * 200 / 72) <= 1
    assert abs(image.size[1] - (y1 - y0) * 200 / 72) <= 1
    # The box frames the blue rectangle exactly, so the image is all blue.
    r, gch, b = image.convert("RGB").resize((1, 1)).getpixel((0, 0))
    assert b > 150 and r < 100
    # Text line box renders dark pixels; an empty area is white.
    line = case.expected[0]["box"]
    assert _dark_share(reportpdf.render_region(case.pdf, 1, line)) > 0.05
    assert _dark_share(reportpdf.render_region(case.pdf, 1, (450, 600, 550, 700))) == 0


def test_render_region_limits_and_validation():
    data = simple_pdf()
    image = reportpdf.render_region(data, 1, (0, 0, 595, 842), max_pixels=1_000_000)
    assert image.size[0] * image.size[1] <= 1_000_000
    image = reportpdf.render_region(data, 1, (0, 0, 595, 842), max_side=500)
    assert max(image.size) <= 500
    with pytest.raises(reportpdf.LimitExceeded):
        reportpdf.render_region(data, 1, (0, 0, 595, 842), max_pixels=1000)
    for box in ((10, 10, 5, 20), (0, 0, 700, 100), (float("nan"), 0, 1, 1), (0, 0, 0, 0)):
        with pytest.raises(ValueError):
            reportpdf.render_region(data, 1, box)
    with pytest.raises(ValueError):
        reportpdf.render_region(data, 2, (0, 0, 10, 10))
    assert reportpdf.render_region(data, 1, (-0.5, 0, 595.5, 10)).size[0] > 0


def test_ocr_page_counts_as_without_text():
    from synthetic.generators import invisible_text

    document = reportpdf.convert(invisible_text().pdf)
    assert document.counts["pages_without_text"] == 1
    assert document.counts["figures"] == 2
