"""Show where failing text checks of a dev document stand in the output.

For each failing verbatim/order/absent/code check, prints the Markdown lines
(read back as the scorer reads them) that share the longest prefix with it.
Dev documents only: never use this on held-out documents.

Usage: python tools/why.py NAME [KIND ...]
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import EXPECT_DIR, manifest, pdf_path  # noqa: E402
from score import collapse, parse_markdown, run_checks  # noqa: E402

import reportpdf  # noqa: E402


def main() -> int:
    name, *kinds = sys.argv[1:]
    split = {d["name"]: d["split"] for d in manifest()}[name]
    if split != "dev":
        print("held-out documents are not inspected")
        return 1
    expect = tomllib.loads((EXPECT_DIR / f"{name}.toml").read_text())
    document = reportpdf.convert(pdf_path(name), use_tags="never")
    md = parse_markdown(document.markdown())
    results = run_checks(expect, md, document)
    counters: dict[str, int] = {}
    for kind_checks in [(k, c) for k in expect for c in expect[k]]:
        kind, check = kind_checks
        index = counters.get(kind, 0)
        counters[kind] = index + 1
        result = next(r for r in results if r["id"].startswith(f"{kind}#{index}:"))
        if result["pass"] or (kinds and kind not in kinds):
            continue
        texts = check.get("phrases") or [check.get("text") or ""]
        print(f"FAIL {result['id']}")
        for text in texts:
            want = collapse(text)
            if any(want in line for line in md["lines"]):
                print(f"   found: {want[:70]}")
                continue
            best, score = None, 0
            for line in md["lines"]:
                for n in range(min(len(want), 60), 4, -1):
                    if want[:n] in line:
                        if n > score:
                            best, score = line, n
                        break
            if best is None:
                print(f"   missing: {want[:80]}")
                continue
            at = best.find(want[:score])
            print(f"   want: {want[:100]}")
            print(f"   have: {best[at : at + 100]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
