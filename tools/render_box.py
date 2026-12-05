"""Render one box of a corpus page with reportpdf.render_region, to check a box.

Usage: python tools/render_box.py NAME PAGE X0 Y0 X1 Y1 OUT.png
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import pdf_path  # noqa: E402

import reportpdf  # noqa: E402


def main() -> int:
    name, page, *coords, out = sys.argv[1:]
    image = reportpdf.render_region(pdf_path(name), int(page), tuple(float(v) for v in coords))
    image.save(out)
    print(out, image.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
