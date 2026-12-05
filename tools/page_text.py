"""Print PDFium's raw text of a corpus page, and its image objects' boxes.

This is the text layer as PDFium reports it, not the converter's output; use
it to copy exact strings (commands, hashes, paths) into expectations after
reading them on the rendered page. Image boxes are in display points.

Usage: python tools/page_text.py NAME PAGE [--images]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as c

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import pdf_path  # noqa: E402

from reportpdf import _pdfium  # noqa: E402
from reportpdf.geometry import PageTransform  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("page", type=int)
    parser.add_argument("--images", action="store_true")
    args = parser.parse_args()
    doc = pdfium.PdfDocument(str(pdf_path(args.name)))
    page = doc[args.page - 1]
    text = page.get_textpage().get_text_bounded()
    print(text.replace("\r\n", "\n"))
    if args.images:
        # The library's page box (inherited boxes included), not
        # page.get_cropbox(), which falls back to US Letter.
        crop, rotation = _pdfium.page_geometry(page.raw)
        t = PageTransform.create(crop, rotation)
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_IMAGE], max_depth=8):
            left, bottom, right, top = obj.get_bounds()
            box = t.box(left, bottom, right, top)
            print("IMAGE", ",".join(f"{v:.0f}" for v in box))
    return 0


if __name__ == "__main__":
    sys.exit(main())
