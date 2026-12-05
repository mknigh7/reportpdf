"""Render corpus pages to PNG for reading, with an optional point grid.

The grid lines are every 50 points in the library's coordinate system (top
left origin, page as displayed), labelled in points, so a box can be read off
the image. This uses PDFium rendering only, never the converter.

Usage: python tools/render_pages.py NAME [--pages 1-3,7] [--scale 1.5] [--grid] --out DIR
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import parse_pages, pdf_path  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--pages", default=None)
    parser.add_argument("--scale", type=float, default=1.5)
    parser.add_argument("--grid", action="store_true")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf_path(args.name)))
    for number in parse_pages(args.pages, len(doc)):
        page = doc[number - 1]
        image = page.render(scale=args.scale).to_pil().convert("RGB")
        if args.grid:
            draw = ImageDraw.Draw(image)
            w, h = image.size
            step = 50 * args.scale
            k = 0
            while k * step < max(w, h):
                v = k * step
                color = (255, 0, 0) if k % 2 == 0 else (255, 160, 160)
                draw.line([(v, 0), (v, h)], fill=color, width=1)
                draw.line([(0, v), (w, v)], fill=color, width=1)
                draw.text((v + 2, 2), str(k * 50), fill=(200, 0, 0))
                draw.text((2, v + 2), str(k * 50), fill=(200, 0, 0))
                k += 1
        target = out / f"{args.name}-p{number:03d}.png"
        image.save(target)
        print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
