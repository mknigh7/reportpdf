"""Score the converter on the corpus (spec section 9.5).

Usage:
    python tools/score.py                 # dev documents
    python tools/score.py --held-out      # dev and held-out documents
    python tools/score.py --compare scores/M0.json
    python tools/score.py --only gh1 gh3 --details

Each document is converted in a fresh child process (``--child``), with an
address-space limit of 4 GiB and a deadline of 120 seconds. The child
converts with ``use_tags="never"`` (or ``--mode auto``), then measures:

- conservation (6.1) against a reference read straight from PDFium here,
  independently of the library's loader;
- the written expectations of corpus/expect/NAME.toml (9.4), dev only;
- tag ground truth (9.3) for tagged documents.

Results go to scores/LATEST.json (or ``--out``). Held-out documents are
reported only as aggregates: their output is never printed.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import resource
import statistics
import subprocess
import sys
import time
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _corpus import EXPECT_DIR, ROOT, SCORES, manifest, pdf_path  # noqa: E402

from reportpdf.model import Part  # noqa: E402

TIMEOUT = 120
ADDRESS_LIMIT = 4 * 1024**3

# ---------------------------------------------------------------------------
# Reference characters for conservation, read from PDFium directly.
# ---------------------------------------------------------------------------

LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "ſt",
    "ﬆ": "st",
}


def _keep(text: str) -> str:
    import unicodedata

    out = []
    for ch in text:
        if ch.isspace() or unicodedata.category(ch) == "Cc" or ch in "\u0085  ":
            continue
        out.append(ch)
    return "".join(out)


def reference_pages(path: Path) -> dict[int, Counter]:
    """Per page, the multiset of characters the conservation rule compares."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    doc = pdfium.PdfDocument(str(path))
    out: dict[int, Counter] = {}
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    for index in range(len(doc)):
        page = doc[index]
        # The crop box clipped to the media box, following boxes inherited
        # from the page tree (page.get_cropbox() falls back to US Letter
        # when the page dictionary itself has no box).
        rect = c.FS_RECTF()
        c.FPDF_GetPageBoundingBox(page.raw, ctypes.byref(rect))
        cl, cr = sorted((rect.left, rect.right))
        cb, ct = sorted((rect.bottom, rect.top))
        tp = page.get_textpage()
        visible: list[str] = []
        invisible: list[str] = []
        pending = None
        for i in range(tp.count_chars()):
            if c.FPDFText_IsGenerated(tp.raw, i):
                continue
            code = c.FPDFText_GetUnicode(tp.raw, i)
            if 0xD800 <= code <= 0xDBFF:
                pending = code
                continue
            if 0xDC00 <= code <= 0xDFFF and pending is not None:
                code = 0x10000 + ((pending - 0xD800) << 10) + (code - 0xDC00)
            pending = None
            if 0xD800 <= code <= 0xDFFF or code > 0x10FFFF or code == 0:
                continue
            if c.FPDFText_HasUnicodeMapError(tp.raw, i):
                continue  # counted by the library as characters_unmapped
            ch = chr(code)
            if c.FPDFText_IsHyphen(tp.raw, i):
                ch = "-"  # a printed line-end hyphen, reported as U+0002
            if ch == "�" and c.FPDFText_HasUnicodeMapError(tp.raw, i):
                continue
            ch = LIGATURES.get(ch, ch)
            if ch == "­":
                continue
            text = _keep(ch)
            if not text:
                continue
            c.FPDFText_GetCharBox(tp.raw, i, *(ctypes.byref(v) for v in (left, right, bottom, top)))
            cx = (left.value + right.value) / 2
            cy = (bottom.value + top.value) / 2
            if not (cl - 0.5 <= cx <= cr + 0.5 and cb - 0.5 <= cy <= ct + 0.5):
                continue
            obj = c.FPDFText_GetTextObject(tp.raw, i)
            mode = c.FPDFTextObj_GetTextRenderMode(obj) if obj else 0
            (invisible if mode in (3, 7) else visible).append(text)
        chars = visible if visible else invisible
        out[index + 1] = Counter("".join(chars))
    return out


def block_content(block) -> str:
    """Everything a block says, from its own fields (not its parts)."""
    if block.kind == "table":
        rows = (block.rows or []) + (getattr(block, "dropped_rows", None) or [])
        return "".join(cell for row in rows for cell in row)
    pieces = [block.text]
    if block.kind == "list_item" and block.marker:
        pieces.append(block.marker)
    if block.kind == "figure" and block.caption:
        pieces.append(block.caption)
    return "".join(pieces)


def block_mismatches(document) -> set[int]:
    """Pages of blocks whose own text differs from the text of their parts.

    Conservation is counted per page from the parts; this ties the parts to
    what the block actually says, so text lost from a block is seen.
    """
    bad: set[int] = set()
    for block in document.blocks:
        content = Counter(_keep(block_content(block)))
        parts = Counter(_keep("".join(p.text for p in block.parts)))
        if content != parts:
            bad.update(p.page for p in block.parts)
            bad.add(block.page)
    return bad


def block_pages(document) -> dict[int, Counter]:
    out: dict[int, Counter] = {}
    for block in document.blocks:
        for part in block.parts:
            out.setdefault(part.page, Counter()).update(_keep(part.text))
    return out


# ---------------------------------------------------------------------------
# Markdown, read back for the written checks.
# ---------------------------------------------------------------------------

_PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def unescape(text: str) -> str:
    """Remove backslash escapes and inline-code delimiters, as a reader sees it."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in _PUNCT:
            out.append(text[i + 1])
            i += 2
            continue
        if ch == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            ticks = text[i:j]
            end = text.find(ticks, j)
            while end >= 0 and end + len(ticks) < n and text[end + len(ticks)] == "`":
                end = text.find(ticks, end + len(ticks) + 1)
            if end >= 0:
                inner = text[j:end]
                if len(inner) >= 2 and inner[0] == " " and inner[-1] == " " and inner.strip():
                    inner = inner[1:-1]
                out.append(inner)
                i = end + len(ticks)
                continue
            out.append(ticks)
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def collapse_code(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        lead = len(line) - len(line.lstrip(" "))
        lines.append(" " * lead + re.sub(r"[ \t]+", " ", line.strip(" \t")))
    return "\n".join(lines).strip("\n")


def parse_markdown(md: str) -> dict:
    lines = md.split("\n")
    headings: list[tuple[int, str]] = []
    code: list[str] = []
    text_lines: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = re.fullmatch(r"(`{3,})", line)
        if fence:
            j = i + 1
            body = []
            while j < len(lines) and lines[j] != fence.group(1):
                body.append(lines[j])
                j += 1
            code.append("\n".join(body))
            # Code lines keep their indentation (9.4); inner runs collapse.
            text_lines.extend(collapse_code(b) for b in body)
            i = j + 1
            continue
        m = re.fullmatch(r"(#{1,6}) (.*)", line)
        if m:
            text = collapse(unescape(m.group(2)))
            headings.append((len(m.group(1)), text))
            text_lines.append(text)
        elif line.strip():
            text_lines.append(collapse(unescape(line)))
        i += 1
    return {"headings": headings, "code": code, "lines": text_lines}


# ---------------------------------------------------------------------------
# Written expectations (9.4).
# ---------------------------------------------------------------------------


def iou(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _on_line(want: str, line: str) -> bool:
    """``want`` on ``line``; leading spaces of ``want`` must be the line's indentation."""
    if want.startswith(" "):
        return line.startswith(want)
    return want in line


def table_boxes(document) -> list[tuple[int, tuple]]:
    """Every (page, box) of every table, continuation parts included."""
    out = []
    for b in document.blocks:
        if b.kind == "table":
            for p in b.parts or [Part(b.page, b.box)]:
                out.append((p.page, tuple(p.box)))
    return out


def run_checks(expect: dict, md: dict, document) -> list[dict]:
    results = []
    lines = md["lines"]
    joined = "\n".join(lines)
    headings = md["headings"]
    codes = [collapse_code(c) for c in md["code"]]
    for kind in (
        "heading",
        "code",
        "verbatim",
        "order",
        "figure",
        "table",
        "absent",
        "not_heading",
    ):
        for k, check in enumerate(expect.get(kind, [])):
            ok = False
            label = (
                check.get("text")
                or ",".join(check.get("phrases", []))
                or str(check.get("page", ""))
            )
            if kind == "heading":
                want = collapse(check["text"])
                level = check.get("level")
                for lv, text in headings:
                    if text == want or (len(want) >= 12 and want in text):
                        if level is None or lv == level:
                            ok = True
                            break
            elif kind == "code":
                want = collapse_code(check["text"])
                if want.startswith(" "):
                    # Leading spaces must be the line's whole indentation.
                    ok = any("\n" + want in "\n" + c for c in codes)
                else:
                    ok = any(want in c for c in codes)
            elif kind == "verbatim":
                want = collapse_code(check["text"])
                ok = any(_on_line(want, line) for line in lines)
            elif kind == "order":
                pos = 0
                ok = True
                for phrase in check["phrases"]:
                    want = collapse(phrase)
                    found = joined.find(want, pos)
                    if found < 0:
                        ok = False
                        break
                    pos = found + len(want)
            elif kind == "figure":
                box = check["box"]
                for b in document.blocks:
                    if b.kind == "figure" and b.page == check["page"] and iou(b.box, box) >= 0.5:
                        want = check.get("caption_contains")
                        if want is None or (b.caption and collapse(want) in collapse(b.caption)):
                            ok = True
                            break
            elif kind == "table":
                want = [collapse(h) for h in check["header"]]
                for b in document.blocks:
                    if b.kind == "table" and any(p.page == check["page"] for p in b.parts):
                        rows = b.rows or []
                        header = (b.header_rows or 0) >= 1
                        if header and rows and [collapse(c) for c in rows[0]] == want:
                            ok = True
                            break
            elif kind == "absent":
                want = collapse(check["text"])
                ok = want not in joined and want not in " ".join(lines)
            elif kind == "not_heading":
                want = collapse(check["text"])
                ok = not any(text.startswith(want) for _, text in headings)
            results.append({"id": f"{kind}#{k}:{label[:60]}", "kind": kind, "pass": ok})
    return results


# ---------------------------------------------------------------------------
# Tag ground truth (9.3).
# ---------------------------------------------------------------------------


def tag_measures(path: Path, document) -> dict | None:
    from reportpdf import _pdfium, load, tags
    from reportpdf.geometry import union_all
    from reportpdf.limits import Limits

    data = path.read_bytes()
    with _pdfium.open_document(data, None) as doc:
        if not doc.is_tagged():
            return None
        registry = load.FontRegistry()
        pages = []
        for i in range(doc.page_count()):
            page = load.load_page(doc, i, registry, Limits(), True)
            if page is not None:
                pages.append(page)
    from reportpdf.lines import decide_monospace

    decide_monospace(registry.fonts)
    furniture = set()
    out_code: set = set()
    out_table: set = set()
    out_heading: dict[tuple[int, int], int] = {}
    out_list = set()
    for b in document.blocks:
        ids = set(map(tuple, b.chars))
        if b.kind == "furniture":
            furniture |= ids
        elif b.kind == "heading":
            for cid in ids:
                out_heading[cid] = b.level or 1
        elif b.kind == "list_item":
            out_list |= ids
        elif b.kind == "code":
            out_code |= ids
        elif b.kind == "table":
            out_table |= ids
    ref_heading: dict[tuple[int, int], tuple[int, int, int]] = {}
    ref_list = set()
    total = covered = 0
    paragraphs = set()
    p_mono: dict = {}
    in_tables: set = set()
    code_conflicts = 0
    conflict_cells: dict = {}
    table_cells: dict = {}
    table_width: dict = {}
    conflict_cell_chars: dict = {}
    tables: dict[tuple[int, int], list] = {}
    figures: dict[tuple[int, int], list] = {}
    heading_elements = 0
    for page in pages:
        labels = tags.char_tags(page)
        elements = page.tags or []
        heading_elements += sum(1 for e in elements if e.type in tags.HEADING_TYPES)
        for ch, tag in zip(page.chars, labels, strict=True):
            cid = (page.number, ch.index)
            if cid not in furniture:
                total += 1
                covered += tag.covered
            if cid in out_code and (tag.heading >= 0 or tag.list_item >= 0 or tag.cell >= 0):
                code_conflicts += 1
                if tag.cell >= 0 and tag.heading < 0 and tag.list_item < 0:
                    conflict_cells.setdefault((page.number, tag.table), set()).add(tag.cell)
                    conflict_cell_chars[(page.number, tag.table)] = (
                        conflict_cell_chars.get((page.number, tag.table), 0) + 1
                    )
            box = (ch.x0, ch.y0, ch.x1, ch.y1)
            if tag.heading >= 0:
                ref_heading[cid] = (page.number, tag.heading, tag.level)
            elif tag.list_item >= 0:
                ref_list.add(cid)
            if tag.table >= 0:
                tables.setdefault((page.number, tag.table), []).append(box)
                if tag.cell >= 0:
                    table_cells.setdefault((page.number, tag.table), set()).add(tag.cell)
            if (
                tag.paragraph >= 0
                and tag.heading < 0
                and tag.list_item < 0
                and tag.cell < 0
                and tag.figure < 0
                and tag.caption < 0
            ):
                paragraphs.add((page.number, tag.paragraph))
                if cid in out_table:
                    in_tables.add((page.number, tag.paragraph))
                mono = registry.fonts[ch.font].monospace
                p_mono.setdefault((page.number, tag.paragraph), [0, 0])[0] += mono
                p_mono[(page.number, tag.paragraph)][1] += 1
        for el in elements:
            if el.type == "TR":
                cells = sum(1 for e in elements if e.parent == el.index and e.type in ("TD", "TH"))
                table = el.parent
                while table >= 0 and elements[table].type != "Table":
                    table = elements[table].parent
                key = (page.number, table)
                table_width[key] = max(table_width.get(key, 0), cells)
        by_mcid = tags.element_of_mcid(elements)
        for obj in page.objects:
            if obj.mcid >= 0 and obj.mcid in by_mcid:
                desc = tags.describe(elements, by_mcid[obj.mcid])
                if desc.figure >= 0:
                    figures.setdefault((page.number, desc.figure), []).append(obj.box)
    coverage = covered / total if total else 0.0
    sane = coverage >= 0.8 and heading_elements > 0
    # Heading characters.
    h_ref = set(ref_heading)
    h_out = set(out_heading)
    # Heading levels of matched elements.
    by_element: dict[tuple[int, int], list] = {}
    for cid, (pg, el, lv) in ref_heading.items():
        by_element.setdefault((pg, el), []).append((cid, lv))
    pairs = []
    for members in by_element.values():
        lv = members[0][1]
        outs = Counter(out_heading[cid] for cid, _ in members if cid in out_heading)
        if lv > 0 and outs:
            out_lv, n = outs.most_common(1)[0]
            if n * 2 > len(members):
                pairs.append((lv, out_lv))
    ref_rank = {v: i for i, v in enumerate(sorted({p[0] for p in pairs}))}
    out_rank = {v: i for i, v in enumerate(sorted({p[1] for p in pairs}))}
    level_right = sum(1 for a, b in pairs if ref_rank[a] == out_rank[b])
    out_tables = table_boxes(document)
    table_found = 0
    grid_ref = grid_found = 0
    for key, boxes in tables.items():
        pg = key[0]
        box = union_all(boxes)
        found = any(p == pg and iou(box, ob) > 0.5 for p, ob in out_tables)
        table_found += found
        # Tables of at least two columns: a grid by 7.3 (a frame of one
        # column round code or a list is not).
        if table_width.get(key, 0) >= 2:
            grid_ref += 1
            grid_found += found
    # A tagged Figure is a reference only where it draws something (an image
    # or path marked with its content), and only if 7.3 and 7.9 would call it
    # a figure: not under 40 points on both sides, and not a background
    # covering more than 90 percent of a page that has text. (Browser prints
    # that lost their images keep Figure elements holding only a caption.)
    sizes = {page.number: (page.width, page.height, bool(page.chars)) for page in pages}
    fig_boxes = []
    for (pg, _), boxes in figures.items():
        b = union_all(boxes)
        w, h = b[2] - b[0], b[3] - b[1]
        pw, ph, has_text = sizes[pg]
        if w < 40 and h < 40:
            continue
        if has_text and w * h > 0.9 * pw * ph:
            continue
        fig_boxes.append((pg, b))
    # 7.9: logos repeated in the header or footer band of at least half the
    # pages (and three) are furniture, not figures.
    seen: dict = {}
    for pg, b in fig_boxes:
        ph = sizes[pg][1]
        if b[3] <= 0.1 * ph or b[1] >= 0.9 * ph:
            seen.setdefault(tuple(round(v / 3) for v in b), set()).add(pg)
    needed = max(3, (len(pages) + 1) // 2)
    repeated = {k for k, pgs in seen.items() if len(pgs) >= needed}
    fig_boxes = [(pg, b) for pg, b in fig_boxes if tuple(round(v / 3) for v in b) not in repeated]
    out_paragraphs = sum(1 for b in document.blocks if b.kind == "paragraph")
    return {
        "coverage": round(coverage, 4),
        "heading_elements": heading_elements,
        "sane": sane,
        "heading_tp": len(h_ref & h_out),
        "heading_ref": len(h_ref),
        "heading_out": len(h_out),
        "level_right": level_right,
        "level_matched": len(pairs),
        "list_tp": len(ref_list & out_list),
        "list_ref": len(ref_list),
        "list_out": len(out_list),
        "tables_ref": len(tables),
        "tables_found": table_found,
        "grid_tables_ref": grid_ref,
        "grid_tables_found": grid_found,
        "figures_ref": [[pg, list(b)] for pg, b in fig_boxes],
        "paragraphs_ref": len(paragraphs),
        "paragraphs_out": out_paragraphs,
        # P elements that are not code by 7.7 (at least 90 percent monospace):
        # browsers and Word tag each code line as a P.
        # M6: tagged paragraphs (outside cells, lists, headings) with text
        # inside an output table.
        "paragraphs_in_tables": len(in_tables),
        "paragraphs_ref_text": sum(1 for m, n in p_mono.values() if m < 0.9 * n),
        "code_conflicts": code_conflicts,
        # The same, leaving out tables with never two cells in a row (a
        # frame drawn as a table; 7.3 counts a grid from 2 rows and 2 columns).
        "code_conflicts_grid": code_conflicts
        - sum(n for key, n in conflict_cell_chars.items() if table_width.get(key, 0) < 2),
    }


# ---------------------------------------------------------------------------
# The child: one document, one fresh process.
# ---------------------------------------------------------------------------


def child(name: str, mode: str, twice: bool, details: bool) -> dict:
    import reportpdf

    path = pdf_path(name)
    start = time.perf_counter()
    document = reportpdf.convert(path, use_tags=mode)
    markdown = document.markdown()
    seconds = time.perf_counter() - start
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    result: dict = {
        "name": name,
        "pages": document.counts["pages"],
        "seconds": round(seconds, 3),
        "peak_mb": round(peak_mb, 1),
        "counts": document.counts,
    }
    if twice:
        again = reportpdf.convert(path, use_tags=mode)
        result["deterministic"] = (
            again.markdown() == markdown and again.to_json() == document.to_json()
        )
    # Every figure reference written must parse and render (M5).
    refs_bad = 0
    refs_total = 0
    for m in re.finditer(r"\]\((pdf-figure:[^)]*)\)", markdown):
        refs_total += 1
        try:
            fr = reportpdf.parse_figure_reference(m.group(1))
            reportpdf.render_region(path, fr.page, fr.box, max_side=2048)
        except (ValueError, reportpdf.Error):
            refs_bad += 1
    result["figure_refs"] = [refs_total - refs_bad, refs_total]
    ref = reference_pages(path)
    got = block_pages(document)
    inconsistent = block_mismatches(document)
    bad = []
    for number, counter in ref.items():
        mine = got.get(number, Counter())
        if number in inconsistent:
            bad.append({"page": number, "missing": 0, "extra": 0, "block_text": "differs"})
        elif counter != mine:
            missing = sum((counter - mine).values())
            extra = sum((mine - counter).values())
            entry = {"page": number, "missing": missing, "extra": extra}
            if details:
                entry["missing_chars"] = "".join(sorted((counter - mine).elements()))[:200]
                entry["extra_chars"] = "".join(sorted((mine - counter).elements()))[:200]
            bad.append(entry)
    result["conservation"] = {"pages": len(ref), "ok": len(ref) - len(bad), "bad": bad}
    expect_file = EXPECT_DIR / f"{name}.toml"
    if expect_file.exists():
        with expect_file.open("rb") as handle:
            expect = tomllib.load(handle)
        result["checks"] = run_checks(expect, parse_markdown(markdown), document)
        result["expect_figures"] = [[f["page"], list(f["box"])] for f in expect.get("figure", [])]
        captions = [f for f in expect.get("figure", []) if f.get("caption_contains")]
        attached = 0
        for f in captions:
            want = collapse(f["caption_contains"])
            for b in document.blocks:
                if b.kind == "figure" and b.page == f["page"] and iou(b.box, f["box"]) >= 0.5:
                    if b.caption and want in collapse(b.caption):
                        attached += 1
                        break
        result["captions"] = [attached, len(captions)]
    result["figures_out"] = [[b.page, list(b.box)] for b in document.blocks if b.kind == "figure"]
    result["tags"] = tag_measures(path, document)
    return result


def _limit_child() -> None:
    try:
        resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_LIMIT, ADDRESS_LIMIT))
    except (ValueError, OSError):
        pass


def run_child(name: str, mode: str, twice: bool, details: bool) -> dict:
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", name, "--mode", mode]
    if twice:
        cmd.append("--twice")
    if details:
        cmd.append("--details")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=TIMEOUT * (2 if twice else 1) + 60,
            preexec_fn=_limit_child,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"name": name, "failure": "timeout"}
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["crash"]
        return {"name": name, "failure": f"exit {proc.returncode}: {tail[0][:200]}"}
    result = json.loads(proc.stdout)
    if result.get("seconds", 0) > TIMEOUT:
        result["failure"] = "timeout"
    return result


# ---------------------------------------------------------------------------
# Aggregation.
# ---------------------------------------------------------------------------


def _f1(tp: int, ref: int, out: int) -> dict:
    p = tp / out if out else 0.0
    r = tp / ref if ref else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}


def aggregate(results: list[dict], seeds: set[str]) -> dict:
    ok = [r for r in results if "failure" not in r]
    metrics: dict = {"documents": len(results), "failures": len(results) - len(ok)}
    pages = sum(r["conservation"]["pages"] for r in ok)
    good = sum(r["conservation"]["ok"] for r in ok)
    metrics["conservation"] = round(good / pages, 4) if pages else 0.0
    kinds: dict[str, list[int]] = {}
    for r in ok:
        for c in r.get("checks", []):
            pair = kinds.setdefault(c["kind"], [0, 0])
            pair[0] += c["pass"]
            pair[1] += 1
    if kinds:
        expect = {k: round(v[0] / v[1], 4) for k, v in sorted(kinds.items())}
        tot = [sum(v[0] for v in kinds.values()), sum(v[1] for v in kinds.values())]
        expect["overall"] = round(tot[0] / tot[1], 4)
        expect["checks"] = tot[1]
        metrics["expect_pass"] = expect
    sane = [r for r in ok if r.get("tags") and r["tags"]["sane"]]
    metrics["tagged_documents"] = [r["name"] for r in sane]
    metrics["tagged_excluded"] = [r["name"] for r in ok if r.get("tags") and not r["tags"]["sane"]]
    if sane:
        t = [r["tags"] for r in sane]
        metrics["heading_f1"] = _f1(
            sum(x["heading_tp"] for x in t),
            sum(x["heading_ref"] for x in t),
            sum(x["heading_out"] for x in t),
        )
        matched = sum(x["level_matched"] for x in t)
        metrics["heading_level"] = (
            round(sum(x["level_right"] for x in t) / matched, 4) if matched else 0.0
        )
        metrics["list_f1"] = _f1(
            sum(x["list_tp"] for x in t),
            sum(x["list_ref"] for x in t),
            sum(x["list_out"] for x in t),
        )
        ref_tables = sum(x["tables_ref"] for x in t)
        metrics["table_recall"] = (
            round(sum(x["tables_found"] for x in t) / ref_tables, 4) if ref_tables else None
        )
        # M4: characters tagged heading, list item or table cell found inside
        # code blocks (should be 0).
        metrics["code_tag_conflicts"] = sum(x.get("code_conflicts", 0) for x in t)
        metrics["code_tag_conflicts_grid"] = sum(x.get("code_conflicts_grid", 0) for x in t)
        grid_ref = sum(x.get("grid_tables_ref", 0) for x in t)
        metrics["table_recall_grid"] = (
            round(sum(x.get("grid_tables_found", 0) for x in t) / grid_ref, 4) if grid_ref else None
        )
        ref_p = sum(x["paragraphs_ref"] for x in t)
        metrics["paragraphs_in_tables"] = sum(x.get("paragraphs_in_tables", 0) for x in t)
        ref_text = sum(x.get("paragraphs_ref_text", 0) for x in t)
        metrics["paragraph_ratio_text"] = (
            round(sum(x["paragraphs_out"] for x in t) / ref_text, 4) if ref_text else None
        )
        metrics["paragraph_ratio"] = (
            round(sum(x["paragraphs_out"] for x in t) / ref_p, 4) if ref_p else None
        )
    # Figures: references from tags (sane documents) and expectations.
    fig_ref = fig_found = out_total = out_matched = 0
    for r in ok:
        refs = list(r.get("expect_figures", []))
        complete = r["name"] in seeds
        if r.get("tags") and r["tags"]["sane"]:
            refs += r["tags"]["figures_ref"]
            complete = True
        outs = r.get("figures_out", [])
        for pg, box in refs:
            fig_ref += 1
            if any(p == pg and iou(box, b) >= 0.5 for p, b in outs):
                fig_found += 1
        if complete:
            for pg, box in outs:
                out_total += 1
                if any(p == pg and iou(box, b) >= 0.5 for p, b in refs):
                    out_matched += 1
    refs = [sum(r.get("figure_refs", [0, 0])[i] for r in ok) for i in (0, 1)]
    metrics["figure_refs_bad"] = refs[1] - refs[0]
    cap = [sum(r.get("captions", [0, 0])[i] for r in ok) for i in (0, 1)]
    metrics["captions_attached"] = round(cap[0] / cap[1], 4) if cap[1] else None
    metrics["figure_recall"] = round(fig_found / fig_ref, 4) if fig_ref else None
    metrics["figure_precision"] = round(out_matched / out_total, 4) if out_total else None
    spp = [r["seconds"] / max(r["pages"], 1) for r in ok]
    metrics["seconds_per_page_median"] = round(statistics.median(spp), 4) if spp else None
    metrics["seconds_max"] = max((r["seconds"] for r in ok), default=None)
    metrics["peak_mb_max"] = max((r["peak_mb"] for r in ok), default=None)
    det = [r.get("deterministic") for r in ok if "deterministic" in r]
    if det:
        metrics["deterministic"] = all(det)
    return metrics


def summarize(r: dict, held_out: bool) -> dict:
    if "failure" in r:
        return {"failure": r["failure"]}
    out = {
        "pages": r["pages"],
        "seconds": r["seconds"],
        "peak_mb": r["peak_mb"],
        "conservation_ok": r["conservation"]["ok"],
        "conservation_pages": r["conservation"]["pages"],
        "counts": r["counts"],
    }
    if "deterministic" in r:
        out["deterministic"] = r["deterministic"]
    if r.get("tags"):
        out["tags"] = {k: v for k, v in r["tags"].items() if k != "figures_ref"}
        refs = r["tags"]["figures_ref"]
        outs = r.get("figures_out", [])
        out["tags"]["figures_ref_count"] = len(refs)
        out["tags"]["figures_found"] = sum(
            1 for pg, box in refs if any(p == pg and iou(box, b) >= 0.5 for p, b in outs)
        )
        out["tags"]["figures_out_count"] = len(outs)
    if not held_out:
        out["conservation_bad"] = r["conservation"]["bad"]
        if "checks" in r:
            out["checks"] = {c["id"]: c["pass"] for c in r["checks"]}
    return out


def _fmt(v) -> str:
    if isinstance(v, dict):
        if "f1" in v:
            return f"{v['f1']:.3f} (p {v['precision']:.2f} r {v['recall']:.2f})"
        return ""
    if isinstance(v, float):
        return f"{v:.3f}"
    if v is None:
        return "-"
    return str(v)


def print_table(report: dict) -> None:
    sets = [s for s in ("dev", "held_out") if s in report]
    rows = [
        "documents",
        "failures",
        "conservation",
        "heading_f1",
        "heading_level",
        "list_f1",
        "table_recall",
        "table_recall_grid",
        "figure_recall",
        "figure_precision",
        "captions_attached",
        "figure_refs_bad",
        "paragraph_ratio",
        "paragraph_ratio_text",
        "paragraphs_in_tables",
        "code_tag_conflicts",
        "code_tag_conflicts_grid",
        "seconds_per_page_median",
        "seconds_max",
        "peak_mb_max",
        "deterministic",
    ]
    print(f"{'metric':28}" + "".join(f"{s:>30}" for s in sets))
    for row in rows:
        print(f"{row:28}" + "".join(f"{_fmt(report[s]['metrics'].get(row)):>30}" for s in sets))
    for s in sets:
        expect = report[s]["metrics"].get("expect_pass")
        if expect:
            parts = ", ".join(f"{k} {v}" for k, v in expect.items())
            print(f"expect_pass[{s}]: {parts}")


def compare(old: dict, new: dict) -> None:
    for s in ("dev", "held_out"):
        if s not in old or s not in new:
            continue
        om, nm = old[s]["metrics"], new[s]["metrics"]
        for key in sorted(set(om) | set(nm)):
            if om.get(key) != nm.get(key):
                print(f"[{s}] metric {key}: {_fmt(om.get(key))} -> {_fmt(nm.get(key))}")
        if s != "dev":
            continue
        for name in sorted(set(old[s]["documents"]) | set(new[s]["documents"])):
            a = old[s]["documents"].get(name, {})
            b = new[s]["documents"].get(name, {})
            ca, cb = a.get("checks", {}), b.get("checks", {})
            for cid in sorted(set(ca) | set(cb)):
                if ca.get(cid) != cb.get(cid):
                    print(f"[{name}] {cid}: {ca.get(cid)} -> {cb.get(cid)}")
            for key in ("conservation_ok", "failure"):
                if a.get(key) != b.get(key):
                    print(f"[{name}] {key}: {a.get(key)} -> {b.get(key)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--compare", default=None)
    parser.add_argument("--out", default=str(SCORES / "LATEST.json"))
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--mode", default="never", choices=["never", "auto"])
    parser.add_argument("--twice", action="store_true", help="also check determinism")
    parser.add_argument("--details", action="store_true", help="per-page conservation details")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--child", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        print(json.dumps(child(args.child, args.mode, args.twice, args.details)))
        return 0
    docs = manifest()
    seeds = {d["name"] for d in docs if d.get("seed")}
    wanted = [d for d in docs if args.only is None or d["name"] in args.only]
    sets = {"dev": [d for d in wanted if d["split"] == "dev"]}
    if args.held_out:
        sets["held_out"] = [d for d in wanted if d["split"] == "held_out"]
    report: dict = {"mode": args.mode}
    for s, items in sets.items():
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            results = list(
                pool.map(lambda d: run_child(d["name"], args.mode, args.twice, args.details), items)
            )
        report[s] = {
            "metrics": aggregate(results, seeds),
            "documents": {r["name"]: summarize(r, s == "held_out") for r in results},
        }
        if s == "dev":
            for r in results:
                if "failure" in r:
                    print(f"FAILURE {r['name']}: {r['failure']}")
                elif r["conservation"]["bad"]:
                    bad = r["conservation"]["bad"]
                    print(f"conservation {r['name']}: {len(bad)} pages, e.g. {bad[0]}")
        else:
            failed = sum(1 for r in results if "failure" in r)
            if failed:
                print(f"held_out failures: {failed}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print_table(report)
    if args.compare:
        compare(json.loads(Path(args.compare).read_text()), report)
    return 0


if __name__ == "__main__":
    math.isfinite(0.0)
    sys.exit(main())
