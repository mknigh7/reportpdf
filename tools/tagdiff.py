"""Compare a dev document's output with its tags: headings and list items.

Usage: python tools/tagdiff.py NAME [--kind heading|list_item] [--limit N]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import manifest, pdf_path  # noqa: E402

import reportpdf  # noqa: E402
from reportpdf import _pdfium, load, tags  # noqa: E402
from reportpdf.limits import Limits  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--kind", default="heading")
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    if {d["name"]: d["split"] for d in manifest()}[args.name] != "dev":
        print("held-out documents are not inspected")
        return 1
    path = pdf_path(args.name)
    document = reportpdf.convert(path, use_tags="never")
    ref: dict[tuple[int, int], int] = {}
    text: dict[tuple[int, int], str] = {}
    with _pdfium.open_document(path.read_bytes(), None) as doc:
        registry = load.FontRegistry()
        for i in range(doc.page_count()):
            page = load.load_page(doc, i, registry, Limits(), True)
            if page is None:
                continue
            for ch, tag in zip(page.chars, tags.char_tags(page), strict=True):
                el = tag.heading if args.kind == "heading" else tag.list_item
                if tag.heading >= 0 and args.kind == "list_item":
                    el = -1
                if el >= 0:
                    ref[(page.number, ch.index)] = el
                    text[(page.number, el)] = text.get((page.number, el), "") + ch.text
    out_ids = set()
    print(f"== output {args.kind} blocks not tagged as such")
    shown = 0
    for b in document.blocks:
        ids = [tuple(c) for c in b.chars]
        if b.kind == args.kind:
            out_ids |= set(ids)
            share = sum(1 for c in ids if c in ref) / max(1, len(ids))
            if share < 0.5 and shown < args.limit:
                shown += 1
                print(f"  p{b.page} L{b.level} {share:.2f} {b.text[:90]!r}")
    print(f"== tagged {args.kind} elements missed")
    missed: dict[tuple[int, int], int] = {}
    total: dict[tuple[int, int], int] = {}
    for cid, el in ref.items():
        key = (cid[0], el)
        total[key] = total.get(key, 0) + 1
        if cid not in out_ids:
            missed[key] = missed.get(key, 0) + 1
    shown = 0
    for key, n in missed.items():
        if n * 2 > total[key] and shown < args.limit:
            shown += 1
            kind = next(
                (
                    b.kind
                    for b in document.blocks
                    if any(tuple(c)[0] == key[0] and ref.get(tuple(c)) == key[1] for c in b.chars)
                ),
                "?",
            )
            print(f"  p{key[0]} as {kind}: {text[key][:90]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
