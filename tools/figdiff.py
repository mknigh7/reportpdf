"""List missed and extra figures of dev documents against the references.

Usage: python tools/figdiff.py [NAME ...]
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import EXPECT_DIR, manifest, pdf_path  # noqa: E402
from score import iou, tag_measures  # noqa: E402

import reportpdf  # noqa: E402


def main() -> int:
    names = sys.argv[1:]
    for d in manifest():
        if d["split"] != "dev" or (names and d["name"] not in names):
            continue
        path = pdf_path(d["name"])
        document = reportpdf.convert(path, use_tags="never")
        outs = [(b.page, b.box, b.caption) for b in document.blocks if b.kind == "figure"]
        expect = tomllib.loads((EXPECT_DIR / f"{d['name']}.toml").read_text())
        refs = [(f["page"], tuple(f["box"]), "expect") for f in expect.get("figure", [])]
        tags = tag_measures(path, document)
        complete = d.get("seed", False)
        if tags and tags["sane"]:
            refs += [(pg, tuple(b), "tag") for pg, b in tags["figures_ref"]]
            complete = True
        miss = [r for r in refs if not any(p == r[0] and iou(b, r[1]) >= 0.5 for p, b, _ in outs)]
        extra = [o for o in outs if not any(p == o[0] and iou(o[1], b) >= 0.5 for p, b, _ in refs)]
        print(
            f"== {d['name']}: refs {len(refs)} out {len(outs)} miss {len(miss)} "
            f"extra {len(extra) if complete else '-'}"
        )
        for pg, box, src in miss[:12]:
            near = max((iou(b, box) for p, b, _ in outs if p == pg), default=0)
            print(f"   miss p{pg} {[round(v) for v in box]} {src} best iou {near:.2f}")
        if complete:
            for pg, box, cap in extra[:12]:
                print(f"   extra p{pg} {[round(v) for v in box]} {cap!r:.40}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
