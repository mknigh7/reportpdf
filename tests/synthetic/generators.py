"""Synthetic PDFs with exactly known structure (spec 9.2), drawn with reportlab.

Each generator returns a :class:`Case`: the PDF bytes and the expected list of
blocks, in reading order. An expected block is a dict holding ``kind`` and
``text`` plus any kind-specific fields to compare (``level``, ``ordered``,
``depth``, ``marker``, ``rows``, ``header_rows``, ``caption``, ``box``,
``role``, ``page``). Furniture blocks are expected only where a case lists
them (``furniture=True``).
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass, field

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

A4 = (595.0, 842.0)
LETTER = (612.0, 792.0)
BODY = 10.0
LEADING = 13.0
MARGIN = 72.0

LOREM = (
    "Threat actors used legitimate remote administration software to keep access to the "
    "networks of the targeted organizations for many months, and they moved laterally with "
    "stolen credentials before collecting documents of interest from file servers."
)
LOREM2 = (
    "The intrusion set relied on living off the land: built-in tools such as the Windows "
    "Management Instrumentation command line, PowerShell and the remote desktop protocol "
    "carried most of the activity, which made it hard to tell from normal administration."
)
LOREM3 = (
    "Defenders should review accounts with administrative privileges, enable multifactor "
    "authentication for remote access, and monitor for new services and scheduled tasks "
    "created on servers that are exposed to the internet."
)

_FONTS_READY = False
DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _register_fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return
    import reportlab

    base = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    pdfmetrics.registerFont(TTFont("Vera", os.path.join(base, "Vera.ttf")))
    if os.path.exists(DEJAVU):
        pdfmetrics.registerFont(TTFont("DejaVu", DEJAVU))
    _FONTS_READY = True


@dataclass
class Case:
    name: str
    pdf: bytes
    expected: list[dict]
    furniture: bool = False
    milestone: str = "M2"
    notes: dict = field(default_factory=dict)


class Writer:
    """A thin layer over a reportlab canvas using top-left coordinates."""

    def __init__(self, size=A4) -> None:
        _register_fonts()
        self.buffer = io.BytesIO()
        self.size = size
        self.c = canvas.Canvas(self.buffer, pagesize=size, invariant=1)
        self.c.setAuthor("reportpdf tests")
        self.y = MARGIN

    @property
    def width(self) -> float:
        return self.size[0]

    @property
    def height(self) -> float:
        return self.size[1]

    def text(self, x: float, y: float, text: str, font="Helvetica", size=BODY, gray=0.0):
        """Draw ``text`` with its baseline at top-left coordinate ``y``."""
        self.c.setFillGray(gray)
        self.c.setFont(font, size)
        self.c.drawString(x, self.height - y, text)

    def wrap(self, text: str, width: float, font="Helvetica", size=BODY) -> list[str]:
        words = text.split(" ")
        lines: list[str] = []
        current = ""
        for word in words:
            trial = f"{current} {word}" if current else word
            if pdfmetrics.stringWidth(trial, font, size) <= width or not current:
                current = trial
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def para(
        self, text: str, x=MARGIN, width=None, font="Helvetica", size=BODY, leading=None, after=None
    ) -> list[str]:
        """Draw a wrapped paragraph from ``self.y`` (top of its first line)."""
        width = width or (self.width - 2 * MARGIN)
        leading = leading or size * 1.3
        lines = self.wrap(text, width, font, size)
        for line in lines:
            self.y += size
            self.text(x, self.y, line, font, size)
            self.y += leading - size
        self.y += after if after is not None else leading * 0.8
        return lines

    def heading(self, text: str, size: float, font="Helvetica-Bold", above=10.0, below=6.0):
        self.y += above + size
        self.text(MARGIN, self.y, text, font, size)
        self.y += below

    def rect(self, x0, y0, x1, y1, fill=None, stroke=None, width=0.5):
        if fill is not None:
            self.c.setFillColorRGB(*fill)
        if stroke is not None:
            self.c.setStrokeColorRGB(*stroke)
            self.c.setLineWidth(width)
        self.c.rect(
            x0,
            self.height - y1,
            x1 - x0,
            y1 - y0,
            fill=1 if fill is not None else 0,
            stroke=1 if stroke is not None else 0,
        )
        self.c.setFillGray(0)

    def line(self, x0, y0, x1, y1, width=0.75):
        self.c.setStrokeGray(0)
        self.c.setLineWidth(width)
        self.c.line(x0, self.height - y0, x1, self.height - y1)

    def image(self, x0, y0, x1, y1, seed=1):
        w, h = 64, 48
        img = Image.new("RGB", (w, h))
        px = img.load()
        for i in range(w):
            for j in range(h):
                px[i, j] = ((i * 4 * seed) % 256, (j * 5) % 256, ((i + j) * 3) % 256)
        self.c.drawImage(ImageReader(img), x0, self.height - y1, x1 - x0, y1 - y0)

    def page(self, size=None) -> None:
        self.c.showPage()
        if size:
            self.size = size
            self.c.setPageSize(size)
        self.y = MARGIN

    def done(self) -> bytes:
        self.c.save()
        return self.buffer.getvalue()


def P(text: str, **extra) -> dict:
    return {"kind": "paragraph", "text": text, **extra}


def H(text: str, level: int | None = None) -> dict:
    out = {"kind": "heading", "text": text}
    if level is not None:
        out["level"] = level
    return out


def LI(text: str, ordered=False, depth=0, marker=None) -> dict:
    out = {"kind": "list_item", "text": text, "ordered": ordered, "depth": depth}
    if marker is not None:
        out["marker"] = marker
    return out


def CODE(text: str) -> dict:
    return {"kind": "code", "text": text}


def FIG(page: int, box, caption=None) -> dict:
    return {"kind": "figure", "page": page, "box": box, "caption": caption}


def TABLE(rows, header_rows=1, merged=None) -> dict:
    out = {"kind": "table", "rows": rows, "header_rows": header_rows}
    if merged is not None:
        out["merged"] = merged
    return out


# ---------------------------------------------------------------------------
# Headings
# ---------------------------------------------------------------------------


def headings_sizes() -> Case:
    w = Writer()
    w.heading("Threat Report on a Fictional Actor", 24, above=0)
    w.y += 8
    w.para(LOREM)
    w.heading("Initial Access", 16)
    w.para(LOREM2)
    w.heading("Phishing Documents", 12.5)
    w.para(LOREM3)
    w.heading("Persistence", 16)
    w.para(LOREM)
    return Case(
        "headings_sizes",
        w.done(),
        [
            H("Threat Report on a Fictional Actor", 1),
            P(LOREM),
            H("Initial Access", 2),
            P(LOREM2),
            H("Phishing Documents", 3),
            P(LOREM3),
            H("Persistence", 2),
            P(LOREM),
        ],
        milestone="M3",
    )


def headings_bold_body() -> Case:
    w = Writer()
    w.heading("Annual Review", 20, above=0)
    w.y += 6
    w.para(LOREM)
    w.heading("Key Findings", BODY, above=12, below=3)
    w.para(LOREM2)
    w.heading("Recommendations", BODY, above=12, below=3)
    w.para(LOREM3)
    return Case(
        "headings_bold_body",
        w.done(),
        [
            H("Annual Review", 1),
            P(LOREM),
            H("Key Findings", 2),
            P(LOREM2),
            H("Recommendations", 2),
            P(LOREM3),
        ],
        milestone="M3",
    )


def headings_numbered() -> Case:
    w = Writer()
    w.heading("Analysis of a Campaign", 22, above=0)
    w.y += 6
    for number, title, text in (
        ("1", "Introduction", LOREM),
        ("1.1", "Scope", LOREM2),
        ("1.2", "Sources", LOREM3),
        ("2", "Findings", LOREM),
        ("2.1", "Tooling", LOREM2),
    ):
        w.heading(f"{number} {title}", 13)
        w.para(text)
    return Case(
        "headings_numbered",
        w.done(),
        [
            H("Analysis of a Campaign", 1),
            H("1 Introduction", 2),
            P(LOREM),
            H("1.1 Scope", 3),
            P(LOREM2),
            H("1.2 Sources", 3),
            P(LOREM3),
            H("2 Findings", 2),
            P(LOREM),
            H("2.1 Tooling", 3),
            P(LOREM2),
        ],
        milestone="M3",
    )


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------


def lists_nested() -> Case:
    w = Writer()
    w.para("The actor used the following tools during the intrusion:")
    items = [
        (
            0,
            "\u2022",
            "Remote administration software installed as a service on every compromised "
            "server, configured to start automatically after a reboot.",
        ),
        (1, "\u2013", "A renamed copy placed in the system folder."),
        (1, "\u2013", "A second copy kept as a fallback in a user profile directory."),
        (0, "\u2022", "A credential dumping utility."),
    ]
    expected = [P("The actor used the following tools during the intrusion:")]
    for depth, marker, text in items:
        x = MARGIN + 14 * depth
        lines = w.wrap(text, w.width - 2 * MARGIN - 14 * (depth + 1))
        for k, line in enumerate(lines):
            w.y += BODY
            if k == 0:
                w.text(x, w.y, marker)
            w.text(x + 12, w.y, line)
            w.y += 3
        w.y += 1
        expected.append(LI(text, False, depth, marker))
    w.y += 10
    w.para("The response team took these steps:")
    expected.append(P("The response team took these steps:"))
    steps = [
        "Isolated the affected servers from the network.",
        "Reset the passwords of every account that had logged on to the servers during the "
        "period of the intrusion, starting with administrators.",
        "Rebuilt the servers from known good images.",
    ]
    for k, text in enumerate(steps, 1):
        lines = w.wrap(text, w.width - 2 * MARGIN - 16)
        for j, line in enumerate(lines):
            w.y += BODY
            if j == 0:
                w.text(MARGIN, w.y, f"{k}.")
            w.text(MARGIN + 16, w.y, line)
            w.y += 3
        w.y += 1
        expected.append(LI(text, True, 0, f"{k}."))
    w.y += 10
    w.para(LOREM3)
    expected.append(P(LOREM3))
    return Case("lists_nested", w.done(), expected, milestone="M3")


# ---------------------------------------------------------------------------
# Code
# ---------------------------------------------------------------------------

CODE_LINES = [
    "function Invoke-Collect {",
    '    param([string]$Path = "C:\\Users\\Public\\Downloads")',
    "    Get-ChildItem -Path $Path -Recurse -Include *.docx,*.pdf |",
    "        Copy-Item -Destination \\\\10.0.0.5\\share$\\out",
    "",
    "    # exfiltrate with a long command line that runs well past the margin of the page",
    "}",
]


def _code(w: Writer, lines: list[str], shaded: bool, size=8.5, leading=11.0) -> None:
    top = w.y
    if shaded:
        height = len(lines) * leading + 10
        w.rect(MARGIN - 4, top, w.width - MARGIN + 4, top + height, fill=(0.93, 0.93, 0.93))
        w.y += 5
    for line in lines:
        w.y += size
        if line:
            w.text(MARGIN, w.y, line, "Courier", size)
        w.y += leading - size
    w.y += 14 if shaded else 10


def code_plain() -> Case:
    w = Writer()
    w.para(LOREM)
    _code(w, CODE_LINES, shaded=False)
    w.para(LOREM2)
    return Case(
        "code_plain", w.done(), [P(LOREM), CODE("\n".join(CODE_LINES)), P(LOREM2)], milestone="M4"
    )


def code_shaded() -> Case:
    w = Writer()
    w.para(LOREM)
    _code(w, CODE_LINES, shaded=True)
    w.para(LOREM2)
    lines = [
        "reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server /v",
        "fDenyTSConnections /t REG_DWORD /d 0 /f",
    ]
    _code(w, lines, shaded=True)
    w.para(LOREM3)
    return Case(
        "code_shaded",
        w.done(),
        [
            P(LOREM),
            CODE("\n".join(CODE_LINES)),
            P(LOREM2),
            CODE("\n".join(lines)),
            P(LOREM3),
        ],
        milestone="M4",
    )


def code_shaded_steps() -> Case:
    """A shaded box holding a numbered procedure: markers and labels in a
    proportional font, values and commands in a monospace one (7.7)."""
    w = Writer()
    w.para(LOREM)
    steps = [
        (0, "1.", [("Assume the token values are as follows:", "Helvetica")]),
        (1, "a.", [("server id (hex): ", "Helvetica"), ("e8424a4de6c57f238305c06a", "Courier")]),
        (1, "b.", [("client token (hex): ", "Helvetica"), ("d6c08982dc56bdb63d86", "Courier")]),
        (0, "2.", [("Generate the passphrase:", "Helvetica")]),
        (1, "a.", [('echo -n "e8424a4d" | xxd -r -p | openssl dgst -sha1', "Courier")]),
        (1, "b.", [("Key = 330af64e5df4bf442564910664a5fe8b", "Courier")]),
    ]
    top = w.y
    w.rect(MARGIN - 4, top, w.width - MARGIN + 4, top + len(steps) * 11 + 10, fill=(0.9, 0.9, 0.9))
    w.y += 5
    expected = [P(LOREM)]
    for depth, marker, runs in steps:
        w.y += 8.5
        x = MARGIN + 6 + 30 * depth
        w.text(x, w.y, marker, "Helvetica", 8.5)
        x += 16
        for text, font in runs:
            w.text(x, w.y, text, font, 8.5)
            x += pdfmetrics.stringWidth(text, font, 8.5)
        w.y += 2.5
        expected.append(LI("".join(t for t, _ in runs), True, depth, marker))
    w.y += 14
    w.para(LOREM2)
    expected.append(P(LOREM2))
    return Case("code_shaded_steps", w.done(), expected, milestone="M4")


def code_inline() -> Case:
    w = Writer()
    w.y += BODY
    x = MARGIN
    for text, font in (
        ("The actor ran ", "Helvetica"),
        ("whoami /all", "Courier"),
        (" to list the groups of the account.", "Helvetica"),
    ):
        w.text(x, w.y, text, font)
        x += pdfmetrics.stringWidth(text, font, BODY)
    return Case(
        "code_inline",
        w.done(),
        [
            P("The actor ran whoami /all to list the groups of the account."),
        ],
        milestone="M4",
        notes={"markdown": "The actor ran `whoami /all` to list the groups"},
    )


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

TABLE_ROWS = [
    ["Indicator", "Type", "Description"],
    ["45.32.10.4", "IPv4", "Command and control server"],
    ["update-check.example", "Domain", "Download site"],
    ["c0ffee00d3adbeef", "Hash", "Loader sample"],
]


def _table(
    w: Writer, rows, mode: str, col_x=(MARGIN, 230.0, 320.0), right=None, header_bold=True
) -> None:
    right = right or w.width - MARGIN
    row_h = 18.0
    top = w.y
    for r, row in enumerate(rows):
        y0 = top + r * row_h
        if mode == "shaded" and (r == 0 or r % 2 == 0):
            shade = (0.75, 0.82, 0.9) if r == 0 else (0.93, 0.93, 0.93)
            w.rect(col_x[0] - 4, y0, right, y0 + row_h, fill=shade)
        for k, cell in enumerate(row):
            font = "Helvetica-Bold" if (r == 0 and header_bold) else "Helvetica"
            w.text(col_x[k], y0 + 12.5, cell, font, 9)
    bottom = top + len(rows) * row_h
    if mode == "ruled":
        for r in range(len(rows) + 1):
            w.line(col_x[0] - 4, top + r * row_h, right, top + r * row_h)
        for x in (*[x - 4 for x in col_x], right):
            w.line(x, top, x, bottom)
    w.y = bottom + 14


def table_ruled() -> Case:
    w = Writer()
    w.para(LOREM)
    _table(w, TABLE_ROWS, "ruled")
    w.para(LOREM2)
    return Case("table_ruled", w.done(), [P(LOREM), TABLE(TABLE_ROWS), P(LOREM2)], milestone="M6")


def table_shaded() -> Case:
    w = Writer()
    w.para(LOREM)
    _table(w, TABLE_ROWS, "shaded")
    w.para(LOREM2)
    return Case("table_shaded", w.done(), [P(LOREM), TABLE(TABLE_ROWS), P(LOREM2)], milestone="M6")


def table_borderless() -> Case:
    w = Writer()
    w.para(LOREM)
    _table(w, TABLE_ROWS, "none")
    w.para(LOREM2)
    return Case(
        "table_borderless", w.done(), [P(LOREM), TABLE(TABLE_ROWS), P(LOREM2)], milestone="M6"
    )


def table_split() -> Case:
    w = Writer()
    rows = [TABLE_ROWS[0]] + [[f"10.0.{k}.{k * 3}", "IPv4", f"Relay node {k}"] for k in range(1, 9)]
    w.para(LOREM)
    w.y = w.height - MARGIN - 4 * 18.0
    _table(w, rows[:5], "ruled")
    w.page()
    _table(w, [rows[0]] + rows[5:], "ruled")
    w.para(LOREM2)
    return Case("table_split", w.done(), [P(LOREM), TABLE(rows), P(LOREM2)], milestone="M6")


def table_merged() -> Case:
    w = Writer()
    w.para(LOREM)
    top = w.y
    row_h = 18.0
    xs = (MARGIN - 4, 230.0, 320.0, w.width - MARGIN)
    rows = [
        ["Stage", "Tool", "Notes"],
        ["Access", "VPN client", "Stolen credentials"],
        ["", "Web shell", "On the mail server"],
    ]
    for r, row in enumerate(rows):
        for k, cell in enumerate(row):
            if cell:
                font = "Helvetica-Bold" if r == 0 else "Helvetica"
                y = top + r * row_h + 12.5
                if r == 1 and k == 0:
                    y = top + row_h * 2 + 3  # centred over the two merged rows
                w.text(xs[k] + 4, y, cell, font, 9)
    for r in range(4):
        x_start = xs[1] if r == 2 else xs[0]
        w.line(x_start, top + r * row_h, xs[3], top + r * row_h)
    for x in xs:
        w.line(x, top, x, top + 3 * row_h)
    w.y = top + 3 * row_h + 14
    w.para(LOREM2)
    return Case(
        "table_merged",
        w.done(),
        [
            P(LOREM),
            TABLE(
                [
                    ["Stage", "Tool", "Notes"],
                    ["Access", "VPN client", "Stolen credentials"],
                    ["", "Web shell", "On the mail server"],
                ],
                merged=True,
            ),
            P(LOREM2),
        ],
        milestone="M6",
    )


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def figure_raster() -> Case:
    w = Writer()
    w.para(LOREM)
    top = w.y + 4
    w.image(MARGIN, top, 450, top + 180)
    w.y = top + 180 + 6
    w.para(
        "Figure 1: Login page of the remote administration tool", font="Helvetica-Oblique", size=9
    )
    w.para(LOREM2)
    top2 = w.y + 4
    w.image(MARGIN, top2, 400, top2 + 150, seed=3)
    w.y = top2 + 156 + 6
    w.para(LOREM3)
    return Case(
        "figure_raster",
        w.done(),
        [
            P(LOREM),
            FIG(
                1,
                (MARGIN, top, 450, top + 180),
                "Figure 1: Login page of the remote administration tool",
            ),
            P(LOREM2),
            FIG(1, (MARGIN, top2, 400, top2 + 150), None),
            P(LOREM3),
        ],
        milestone="M5",
    )


def figure_vector() -> Case:
    w = Writer()
    w.para(LOREM)
    top = w.y + 6
    boxes = [
        (MARGIN, top, 200, top + 60),
        (300, top, 450, top + 60),
        (MARGIN, top + 120, 200, top + 180),
    ]
    for k, (x0, y0, x1, y1) in enumerate(boxes):
        w.rect(x0, y0, x1, y1, fill=(0.85, 0.9, 1.0), stroke=(0.1, 0.2, 0.5), width=1)
        w.text(x0 + 10, y0 + 34, ["Victim", "C2 server", "Exfil host"][k], size=9)
    w.line(200, top + 30, 300, top + 30, width=1.5)
    w.line(136, top + 60, 136, top + 120, width=1.5)
    w.y = top + 180 + 8
    w.para("Figure 2. Network diagram", font="Helvetica-Oblique", size=9)
    w.para(LOREM2)
    return Case(
        "figure_vector",
        w.done(),
        [
            P(LOREM),
            {
                **FIG(1, (MARGIN, top, 450, top + 180), "Figure 2. Network diagram"),
                "text": "Victim C2 server Exfil host",
            },
            P(LOREM2),
        ],
        milestone="gap",  # known gap: diagram nodes vs boxes behind text (PROGRESS.md)
    )


def figure_adjacent() -> Case:
    w = Writer()
    w.para(LOREM)
    top = w.y + 4
    w.image(MARGIN, top, 290, top + 150, seed=2)
    w.image(305, top, w.width - MARGIN, top + 150, seed=5)
    w.y = top + 150 + 8
    w.para(LOREM2)
    return Case(
        "figure_adjacent",
        w.done(),
        [
            P(LOREM),
            FIG(1, (MARGIN, top, 290, top + 150)),
            FIG(1, (305, top, w.width - MARGIN, top + 150)),
            P(LOREM2),
        ],
        milestone="M5",
    )


# ---------------------------------------------------------------------------
# Furniture, columns, page breaks
# ---------------------------------------------------------------------------


def furniture_pages() -> Case:
    w = Writer()
    expected: list[dict] = []
    texts = [LOREM, LOREM2, LOREM3]
    for page in range(1, 11):
        w.text(MARGIN, 40, "ACME Threat Research | TLP:CLEAR", size=8, gray=0.4)
        w.text(MARGIN, w.height - 30, "Copyright 2026 ACME Corporation", size=8, gray=0.4)
        w.text(w.width - MARGIN - 40, w.height - 30, f"Page {page} of 10", size=8, gray=0.4)
        expected.append(
            {
                "kind": "furniture",
                "text": "ACME Threat Research | TLP:CLEAR",
                "role": "header",
                "page": page,
            }
        )
        w.y = MARGIN + 10
        body = texts[page % 3]
        w.para(body)
        expected.append(P(body))
        expected.append(
            {
                "kind": "furniture",
                "text": "Copyright 2026 ACME Corporation",
                "role": "footer",
                "page": page,
            }
        )
        expected.append(
            {"kind": "furniture", "text": f"Page {page} of 10", "role": "page_number", "page": page}
        )
        if page < 10:
            w.page()
    return Case("furniture_pages", w.done(), expected, furniture=True, milestone="M2")


def two_columns() -> Case:
    w = Writer()
    w.heading("Two Column Report Title Spanning the Page", 20, above=0)
    w.y += 10
    col_w = (w.width - 2 * MARGIN - 24) / 2
    start = w.y
    left = [LOREM, LOREM2, LOREM3]
    right = [LOREM3, LOREM, LOREM2]
    for text in left:
        w.para(text, x=MARGIN, width=col_w)
    end_left = w.y
    w.y = start
    for text in right:
        w.para(text, x=MARGIN + col_w + 24, width=col_w)
    w.y = max(end_left, w.y) + 6
    top = w.y
    w.image(MARGIN, top, w.width - MARGIN, top + 140, seed=4)
    w.y = top + 146
    w.para("Figure 1: Overview of the campaign", font="Helvetica-Oblique", size=9)
    start = w.y
    w.para(LOREM, x=MARGIN, width=col_w)
    w.y = start
    w.para(LOREM2, x=MARGIN + col_w + 24, width=col_w)
    return Case(
        "two_columns",
        w.done(),
        [
            H("Two Column Report Title Spanning the Page", 1),
            *[P(t) for t in left],
            *[P(t) for t in right],
            FIG(
                1, (MARGIN, top, w.width - MARGIN, top + 140), "Figure 1: Overview of the campaign"
            ),
            P(LOREM),
            P(LOREM2),
        ],
        milestone="M7",
    )


def paragraph_split() -> Case:
    w = Writer()
    w.para(LOREM)
    long = LOREM2 + " " + LOREM3 + " " + LOREM
    lines = w.wrap(long, w.width - 2 * MARGIN)
    w.y = w.height - MARGIN - 3 * LEADING
    for k, line in enumerate(lines):
        if k == 3:
            w.page()
        w.y += BODY
        w.text(MARGIN, w.y, line)
        w.y += LEADING - BODY
    w.y += 10
    w.para(LOREM3)
    return Case(
        "paragraph_split", w.done(), [P(LOREM), P(" ".join(lines)), P(LOREM3)], milestone="M2"
    )


def hyphenation() -> Case:
    w = Writer()
    lines = [
        "The actor relied on living-off-the-land techniques and a custom loader. Its tooling was",
        "state-of-the-art for the period and evaded endpoint detection by using living-off-",
        "the-land binaries, signed drivers and the /NoProfile switch of the command inter-",
        "preter, which together left few traces on disk.",
    ]
    w.y += 0
    for line in lines:
        w.y += BODY
        w.text(MARGIN, w.y, line)
        w.y += LEADING - BODY
    joined = (
        "The actor relied on living-off-the-land techniques and a custom loader. Its tooling was "
        "state-of-the-art for the period and evaded endpoint detection by using living-off-"
        "the-land binaries, signed drivers and the /NoProfile switch of the command inter-"
        "preter, which together left few traces on disk."
    )
    return Case("hyphenation", w.done(), [P(joined)], milestone="M2")


# ---------------------------------------------------------------------------
# Coordinates, sizes, hidden text, characters (M1)
# ---------------------------------------------------------------------------

SINGLE_LINES = [
    "First line of text at the top of the page.",
    "Second line well separated from the first.",
    "Third line near the bottom of the text block.",
]


def _upright(c, rotation: int, w: float, h: float) -> None:
    """Make later drawing appear upright on a page displayed with ``rotation``."""
    if rotation == 90:
        c.transform(0, 1, -1, 0, w, 0)
    elif rotation == 180:
        c.transform(-1, 0, 0, -1, w, h)
    elif rotation == 270:
        c.transform(0, -1, 1, 0, 0, h)


def rotated(rotation: int) -> Case:
    _register_fonts()
    buffer = io.BytesIO()
    mw, mh = A4
    c = canvas.Canvas(buffer, pagesize=(mw, mh), invariant=1)
    c.setPageRotation(rotation)
    c.saveState()
    # reportlab swaps the media box of a page rotated by 90 or 270 degrees,
    # so user space is landscape and the page is displayed portrait.
    uw, uh = (mh, mw) if rotation in (90, 270) else (mw, mh)
    _upright(c, rotation, uw, uh)
    dw, dh = mw, mh
    c.setFont("Helvetica", BODY)
    boxes = []
    for k, line in enumerate(SINGLE_LINES):
        y = 100 + 120 * k  # baseline, top-left coordinates of the displayed page
        c.drawString(MARGIN, dh - y, line)
        boxes.append(
            (MARGIN, y - 7.5, MARGIN + pdfmetrics.stringWidth(line, "Helvetica", BODY), y + 2.5)
        )
    c.setFillColorRGB(0.2, 0.4, 0.8)
    c.rect(300, dh - 400, 100, 80, fill=1, stroke=0)
    c.restoreState()
    c.save()
    expected = [P(t, box=b) for t, b in zip(SINGLE_LINES, boxes, strict=True)]
    # The blue rectangle (300, 320)-(400, 400) is a figure (7.3, 7.9), placed
    # before the third line, whose top is below the figure's.
    expected.insert(2, FIG(1, (300, 320, 400, 400)))
    return Case(
        f"rotated_{rotation}",
        buffer.getvalue(),
        expected,
        milestone="M1",
        notes={"display": (dw, dh), "rect": (300, 320, 400, 400)},
    )


def cropped() -> Case:
    _register_fonts()
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    c.setCropBox((50, 100, 545, 742))
    c.setFont("Helvetica", BODY)
    c.drawString(20, 760, "Outside the crop box, above and to the left.")
    c.drawString(100, 700, SINGLE_LINES[0])
    c.drawString(100, 500, SINGLE_LINES[1])
    c.drawString(100, 50, "Outside the crop box, below it.")
    c.save()
    return Case(
        "cropped",
        buffer.getvalue(),
        [
            P(
                SINGLE_LINES[0],
                box=(
                    50.0,
                    34.5,
                    50 + pdfmetrics.stringWidth(SINGLE_LINES[0], "Helvetica", BODY),
                    44.5,
                ),
            ),
            P(SINGLE_LINES[1]),
        ],
        milestone="M1",
        notes={"display": (495.0, 642.0), "hidden": 2 * 30},
    )


def matrix_size() -> Case:
    _register_fonts()
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    for k, (size, text) in enumerate(
        (
            (20.0, "A heading set through the text matrix"),
            (10.0, SINGLE_LINES[0]),
            (10.0, SINGLE_LINES[1]),
        )
    ):
        t = c.beginText()
        t.setFont("Helvetica", 1)
        t.setTextTransform(size, 0, 0, size, MARGIN, 760 - 60 * k)
        t.textOut(text)
        c.drawText(t)
    c.save()
    return Case(
        "matrix_size",
        buffer.getvalue(),
        [
            H("A heading set through the text matrix", 1),  # only if size comes from the matrix
            P(SINGLE_LINES[0]),
            P(SINGLE_LINES[1]),
        ],
        milestone="M1",
        notes={"sizes": [20.0, 10.0, 10.0]},
    )


def invisible_text() -> Case:
    w = Writer()
    w.y += BODY
    w.text(MARGIN, w.y, SINGLE_LINES[0])
    w.image(MARGIN, 200, 400, 400)
    w.c.saveState()
    t = w.c.beginText()
    t.setTextRenderMode(3)
    t.setFont("Helvetica", 12)
    t.setTextOrigin(MARGIN + 10, w.height - 300)
    t.textOut("Hidden OCR text over the image")
    w.c.drawText(t)
    w.c.restoreState()
    w.y = 450
    w.text(MARGIN, w.y, SINGLE_LINES[1])
    w.page()
    # A page with only invisible text keeps it (an OCR layer).
    w.image(0, 0, w.width, w.height)
    t = w.c.beginText()
    t.setTextRenderMode(3)
    t.setFont("Helvetica", BODY)
    t.setTextOrigin(MARGIN, w.height - 100)
    t.textOut("Only invisible text here")
    w.c.drawText(t)
    return Case(
        "invisible_text",
        w.done(),
        [
            P(SINGLE_LINES[0]),
            # The image under the hidden text is a figure; the hidden text is
            # dropped (counted), not made figure content.
            FIG(1, (MARGIN, 200, 400, 400)),
            P(SINGLE_LINES[1]),
            # A full-page image on a page with no visible text is a figure
            # (7.9); the page's invisible OCR text stays as text.
            FIG(2, (0, 0, 595, 842)),
            P("Only invisible text here"),
        ],
        milestone="M1",
        notes={"hidden": len("HiddenOCRtextovertheimage")},
    )


def characters() -> Case:
    w = Writer()
    font = "DejaVu" if os.path.exists(DEJAVU) else "Vera"
    w.y += BODY
    w.text(MARGIN, w.y, "The \ufb01le was of\ufb02ine for \ufb00ty minutes.", font)
    w.y += 40
    w.text(MARGIN, w.y, "Non\u00a0breaking space and soft\u00adhyphen here.", font)
    return Case(
        "characters",
        w.done(),
        [
            P("The file was offline for ffty minutes."),
            P("Non breaking space and softhyphen here."),
        ],
        milestone="M1",
        notes={"font": font},
    )


def _raw_pdf(content: bytes, font: bytes) -> bytes:
    """A one-page PDF built by hand, for font set-ups reportlab cannot write."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        font,
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def unmapped_font() -> Case:
    # F2 maps its codes to glyph names no list knows, and has no ToUnicode.
    font = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding << /Type /Encoding /Differences [65 /qq1 /qq2 /qq3 /qq4] >> >>"
    )
    first = SINGLE_LINES[0].encode()
    content = b"BT /F1 10 Tf 72 760 Td (" + first + b") Tj ET\nBT /F2 10 Tf 72 700 Td (ABCD) Tj ET"
    return Case(
        "unmapped_font",
        _raw_pdf(content, font),
        [P(SINGLE_LINES[0])],
        milestone="M1",
        notes={"unmapped": 4},
    )


ALL = [
    headings_sizes,
    headings_bold_body,
    headings_numbered,
    lists_nested,
    code_plain,
    code_shaded,
    code_shaded_steps,
    code_inline,
    table_ruled,
    table_shaded,
    table_borderless,
    table_split,
    table_merged,
    figure_raster,
    figure_vector,
    figure_adjacent,
    furniture_pages,
    two_columns,
    paragraph_split,
    hyphenation,
    lambda: rotated(0),
    lambda: rotated(90),
    lambda: rotated(180),
    lambda: rotated(270),
    cropped,
    matrix_size,
    invisible_text,
    characters,
    unmapped_font,
]
