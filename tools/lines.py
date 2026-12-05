"""Print a dev page's lines in reading order with the paragraph decisions.

Usage: python tools/lines.py NAME PAGE [--grep TEXT]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import manifest, pdf_path  # noqa: E402

from reportpdf import _pdfium  # noqa: E402
from reportpdf.convert import Context, PageData, body_size  # noqa: E402
from reportpdf.furniture import mark_furniture  # noqa: E402
from reportpdf.limits import Limits  # noqa: E402
from reportpdf.lines import build_lines, decide_monospace  # noqa: E402
from reportpdf.load import FontRegistry, load_page  # noqa: E402
from reportpdf.order import reading_order  # noqa: E402
from reportpdf.paragraphs import Spacing, break_reason, column_rights  # noqa: E402
from reportpdf.regions import mark_graphic_bullets, mark_shades, shaded_boxes  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("page", type=int)
    parser.add_argument("--grep", default=None)
    args = parser.parse_args()
    if {d["name"]: d["split"] for d in manifest()}[args.name] != "dev":
        print("held-out documents are not inspected")
        return 1
    registry = FontRegistry()
    pages = []
    with _pdfium.open_document(pdf_path(args.name).read_bytes(), None) as doc:
        for i in range(doc.page_count()):
            page = load_page(doc, i, registry, Limits(), False)
            if page is not None:
                pages.append(PageData(page))
    decide_monospace(registry.fonts)
    ctx = Context(pages, registry.fonts, False, "never", Limits())
    for pd in ctx.pages:
        pd.lines = build_lines(pd.number, pd.loaded.chars, ctx.fonts)
    mark_furniture([(pd.loaded.height, pd.lines) for pd in ctx.pages])
    ctx.body_size = body_size(ctx)
    for pd in ctx.pages:
        mark_graphic_bullets(pd.lines, pd.loaded.objects)
        boxes = shaded_boxes(
            pd.loaded.objects, pd.loaded.width, pd.loaded.height, ctx.body_size * 1.2
        )
        mark_shades(pd.lines, boxes)
    ordered = [reading_order(pd.lines) for pd in ctx.pages]
    spacing = Spacing([[ln for ln in lines if not ln.role] for lines in ordered])
    lines = ordered[args.page - 1]
    rights = column_rights(lines)
    group = []
    for line in lines:
        reason = break_reason(group, line, spacing, rights[line.column]) if group else "start"
        if group and line.column != group[-1].column:
            reason = f"column {line.column}"
        if reason is not None:
            group = []
        group.append(line)
        if args.grep and args.grep not in line.text and reason is None:
            continue
        b = line.box
        print(
            f"{reason or '':12} {b[0]:6.1f} {b[1]:6.1f} {b[2]:6.1f} {b[3]:6.1f} "
            f"s={line.size:4.1f} bl={line.baseline:6.1f} B={line.bold:.1f} M={line.mono:.1f} "
            f"S={line.shade:<3} {line.role or '':8} {line.text[:70]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
