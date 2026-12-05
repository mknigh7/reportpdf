"""Stage 7.1: characters and page objects, one page at a time."""

from __future__ import annotations

import ctypes
import math
import re
from dataclasses import dataclass, field

import pypdfium2.raw as c

from . import tuning
from ._pdfium import LOCK, OpenDocument, open_page, page_geometry
from .geometry import Box, PageTransform
from .limits import Limits
from .text import normalize_char

SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
BOLD_NAME = re.compile(r"bold|black|heavy|semibold|demibold|extrabold|ultrabold", re.I)
ITALIC_NAME = re.compile(r"italic|oblique|slanted", re.I)
FLAG_FIXED_PITCH = 1
FLAG_ITALIC = 64
FLAG_FORCE_BOLD = 1 << 18
INVISIBLE_MODES = (3, 7)


@dataclass(slots=True)
class FontInfo:
    """A font as seen across the document, keyed by its name without subset prefix."""

    id: int
    name: str
    fixed_flag: bool
    bold: bool
    italic: bool
    widths: dict[str, float] = field(default_factory=dict)
    # Advance width per character at size 1, for any character (bounded).
    advances: dict[str, float] = field(default_factory=dict)
    monospace: bool = False
    advance: float = 0.6


@dataclass(slots=True)
class Char:
    """One visible character in display coordinates."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    ox: float
    oy: float
    size: float
    font: int
    bold: bool
    italic: bool
    color: int
    upright: bool
    mcid: int
    obj: int
    index: int
    space_after: bool = False
    soft_hyphen_after: bool = False
    # Horizontal extent of the loose box (the font's box around the glyph).
    lx0: float = 0.0
    lx1: float = 0.0
    # Advance width in display points (origin to the next origin), 0 if unknown.
    adv: float = 0.0


@dataclass(slots=True)
class PageObject:
    """A graphic page object (path, image, or shading) in display coordinates."""

    kind: str
    box: Box
    fill: int | None = None
    stroke: int | None = None
    stroke_width: float = 0.0
    segments: int = 0
    rect: bool = False
    pixels: tuple[int, int] | None = None
    mcid: int = -1


@dataclass(slots=True)
class TagElement:
    """One structure element of a page's structure tree."""

    index: int
    type: str
    parent: int
    mcids: list[int]
    alt: str | None
    # The larger of a table cell's /ColSpan and /RowSpan attributes (1 if none).
    span: int = 1


@dataclass(slots=True)
class LoadedPage:
    number: int
    transform: PageTransform
    chars: list[Char] = field(default_factory=list)
    objects: list[PageObject] = field(default_factory=list)
    graphics_ignored: bool = False
    skipped: bool = False
    hidden: int = 0
    unmapped: int = 0
    generated: int = 0
    # False when the page's only text is invisible (an OCR layer kept).
    text_visible: bool = True
    tags: list[TagElement] | None = None

    @property
    def width(self) -> float:
        return self.transform.width

    @property
    def height(self) -> float:
        return self.transform.height

    @property
    def rotation(self) -> int:
        return self.transform.rotation


class FontRegistry:
    def __init__(self) -> None:
        self.fonts: list[FontInfo] = []
        self._by_name: dict[str, int] = {}

    def get(self, raw_name: str, flags: int, weight: int) -> FontInfo:
        name = SUBSET_PREFIX.sub("", raw_name)
        key = f"{name}\x00{flags & FLAG_FIXED_PITCH}"
        font_id = self._by_name.get(key)
        if font_id is not None:
            return self.fonts[font_id]
        bold = bool(BOLD_NAME.search(name)) or bool(flags & FLAG_FORCE_BOLD) or weight >= 700
        italic = bool(ITALIC_NAME.search(name)) or bool(flags & FLAG_ITALIC)
        info = FontInfo(len(self.fonts), name, bool(flags & FLAG_FIXED_PITCH), bold, italic)
        self.fonts.append(info)
        self._by_name[key] = info.id
        return info


def _color(r: int, g: int, b: int, a: int) -> int:
    return (r << 24) | (g << 16) | (b << 8) | a


class _Buffers:
    """ctypes scratch values reused for every call on a page."""

    def __init__(self) -> None:
        self.d = [ctypes.c_double() for _ in range(4)]
        self.f = [ctypes.c_float() for _ in range(4)]
        self.u = [ctypes.c_uint() for _ in range(4)]
        self.i = ctypes.c_int()
        self.i2 = ctypes.c_int()
        self.rect = c.FS_RECTF()
        self.matrix = c.FS_MATRIX()
        self.name = ctypes.create_string_buffer(256)


def _matrix_mul(m1, m2):
    """Compose two affine matrices given as (a, b, c, d, e, f); m1 then m2."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _apply(m, x: float, y: float) -> tuple[float, float]:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def load_page(
    doc: OpenDocument,
    index: int,
    fonts: FontRegistry,
    limits: Limits,
    read_tags: bool,
) -> LoadedPage | None:
    """Load page ``index`` (0-based). Returns ``None`` when PDFium cannot load it."""
    with open_page(doc, index) as page:
        if page is None:
            return None
        crop, rotation = page_geometry(page)
        transform = PageTransform.create(crop, rotation)
        if transform.width <= 0 or transform.height <= 0:
            return None
        result = LoadedPage(index + 1, transform)
        with LOCK:
            _load_text(page, result, fonts, limits)
            if not result.skipped:
                _load_objects(page, result, limits)
            if read_tags and not result.skipped:
                result.tags = _load_tags(page)
        return result


def _load_text(page, result: LoadedPage, fonts: FontRegistry, limits: Limits) -> None:
    tp = c.FPDFText_LoadPage(page)
    if not tp:
        return
    try:
        count = c.FPDFText_CountChars(tp)
        if count > limits.max_characters_per_page:
            result.skipped = True
            return
        _read_chars(tp, count, result, fonts)
    finally:
        c.FPDFText_ClosePage(tp)


def _read_chars(tp, count: int, result: LoadedPage, fonts: FontRegistry) -> None:
    buf = _Buffers()
    t = result.transform
    d0, d1, d2, d3 = buf.d
    rd0, rd1, rd2, rd3 = (ctypes.byref(v) for v in buf.d)
    rrect = ctypes.byref(buf.rect)
    rmatrix = ctypes.byref(buf.matrix)
    objects: dict[int, tuple] = {}
    glyph_width = ctypes.c_float()
    ref_width = ctypes.byref(glyph_width)
    crop_w, crop_h = t.width, t.height
    chars: list[Char] = []
    invisible: list[Char] = []
    last: Char | None = None  # the character processed just before
    pending_high: int | None = None
    for i in range(count):
        code = c.FPDFText_GetUnicode(tp, i)
        if c.FPDFText_IsGenerated(tp, i):
            result.generated += 1
            # PDFium reports word breaks and line ends as generated characters.
            if last is not None:
                last.space_after = True
            continue
        if 0xD800 <= code <= 0xDBFF:
            pending_high = code
            continue
        if 0xDC00 <= code <= 0xDFFF and pending_high is not None:
            code = 0x10000 + ((pending_high - 0xD800) << 10) + (code - 0xDC00)
        pending_high = None
        unmapped = bool(c.FPDFText_HasUnicodeMapError(tp, i))
        if 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
            ch = " "
        else:
            ch = chr(code)
        if unmapped:
            # PDFium has no Unicode for the glyph and returns its raw code,
            # which is not what is printed. Dropped and counted (6.1).
            result.unmapped += 1
            continue
        if c.FPDFText_IsHyphen(tp, i):
            # PDFium reports a hyphen printed at a line end as U+0002 (or a
            # soft hyphen) and flags it; the printed character is a hyphen.
            ch = "-"
        text = normalize_char(ch)
        if ch == "\u00ad":
            if last is not None:
                last.soft_hyphen_after = True
            continue
        if text.isspace():
            if last is not None:
                last.space_after = True
            continue
        obj_ptr = c.FPDFText_GetTextObject(tp, i)
        key = ctypes.cast(obj_ptr, ctypes.c_void_p).value or 0
        info = objects.get(key)
        if info is None:
            info = _object_info(tp, i, obj_ptr, len(objects), fonts, buf)
            objects[key] = info
        obj_id, font, bold, italic, color, mode, mcid, font_handle = info
        c.FPDFText_GetCharBox(tp, i, rd0, rd1, rd2, rd3)  # left, right, bottom, top
        box = t.box(d0.value, d2.value, d1.value, d3.value)
        c.FPDFText_GetCharOrigin(tp, i, rd0, rd1)
        ox, oy = t.point(d0.value, d1.value)
        c.FPDFText_GetMatrix(tp, i, rmatrix)
        m = buf.matrix
        nominal = c.FPDFText_GetFontSize(tp, i)
        size = nominal * math.hypot(m.c, m.d)
        c.FPDFText_GetLooseCharBox(tp, i, rrect)
        lb = t.box(buf.rect.left, buf.rect.bottom, buf.rect.right, buf.rect.top)
        if not (tuning.MIN_PLAUSIBLE_SIZE <= size <= tuning.MAX_PLAUSIBLE_SIZE):
            size = min(max(lb[3] - lb[1], tuning.MIN_PLAUSIBLE_SIZE), tuning.MAX_PLAUSIBLE_SIZE)
        if not all(math.isfinite(v) for v in (*box, ox, oy, size)):
            box = (0.0, 0.0, 0.0, 0.0)
            ox = oy = 0.0
            size = tuning.MIN_PLAUSIBLE_SIZE
        vx, vy = t.vector(m.a, m.b)
        norm = math.hypot(vx, vy)
        upright = norm > 0 and vx / norm > tuning.UPRIGHT_COSINE
        advance = 0.0
        if font_handle and len(ch) == 1:
            fi = fonts.fonts[font]
            width = fi.advances.get(ch)
            if width is None and len(fi.advances) < tuning.MAX_ADVANCES_PER_FONT:
                width = 0.0
                if c.FPDFFont_GetGlyphWidth(font_handle, ord(ch), 1.0, ref_width):
                    width = glyph_width.value
                fi.advances[ch] = width
                if text.isascii() and text.isalnum() and len(text) == 1:
                    fi.widths[text] = width
            if width and math.isfinite(width):
                advance = width * nominal * math.hypot(m.a, m.b)
        char = Char(
            text,
            box[0],
            box[1],
            box[2],
            box[3],
            ox,
            oy,
            size,
            font,
            bold,
            italic,
            color,
            upright,
            mcid,
            obj_id,
            i,
        )
        if 0 < advance < tuning.MAX_PLAUSIBLE_SIZE * 4:
            char.adv = advance
        if all(math.isfinite(v) for v in lb) and lb[2] >= lb[0]:
            char.lx0, char.lx1 = lb[0], lb[2]
        else:
            char.lx0, char.lx1 = box[0], box[2]
        cx = (box[0] + box[2]) / 2
        cy = (box[1] + box[3]) / 2
        if not (-0.5 <= cx <= crop_w + 0.5 and -0.5 <= cy <= crop_h + 0.5):
            result.hidden += 1
            last = None
            continue
        if mode in INVISIBLE_MODES:
            invisible.append(char)
            last = char
            continue
        chars.append(char)
        last = char
    if chars:
        result.hidden += len(invisible)
        result.chars = chars
    else:
        # A page with no visible text keeps its invisible text (an OCR layer).
        result.chars = sorted(invisible, key=lambda ch: ch.index)
        result.text_visible = False


def _object_info(tp, i: int, obj_ptr, obj_id: int, fonts: FontRegistry, buf: _Buffers):
    flags = buf.i
    length = c.FPDFText_GetFontInfo(tp, i, buf.name, 256, ctypes.byref(flags))
    raw = buf.name.raw[: max(0, min(length, 256) - 1)].decode("utf-8", "replace")
    weight = c.FPDFText_GetFontWeight(tp, i)
    font = fonts.get(raw, flags.value, weight)
    r, g, b, a = buf.u
    if c.FPDFText_GetFillColor(tp, i, *(ctypes.byref(v) for v in (r, g, b, a))):
        color = _color(r.value, g.value, b.value, a.value)
    else:
        color = 0x000000FF
    mode = -1
    mcid = -1
    font_handle = None
    if obj_ptr:
        mode = c.FPDFTextObj_GetTextRenderMode(obj_ptr)
        mcid = c.FPDFPageObj_GetMarkedContentID(obj_ptr)
        font_handle = c.FPDFTextObj_GetFont(obj_ptr) or None
    return (obj_id, font.id, font.bold, font.italic, color, mode, mcid, font_handle)


def _load_objects(page, result: LoadedPage, limits: Limits) -> None:
    buf = _Buffers()
    out: list[PageObject] = []
    budget = [limits.max_objects_per_page]
    t = result.transform

    def walk(container, is_form: bool, matrix, depth: int, parent_mcid: int) -> bool:
        n = c.FPDFFormObj_CountObjects(container) if is_form else c.FPDFPage_CountObjects(container)
        for k in range(max(n, 0)):
            budget[0] -= 1
            if budget[0] < 0:
                return False
            obj = (
                c.FPDFFormObj_GetObject(container, k)
                if is_form
                else c.FPDFPage_GetObject(container, k)
            )
            if not obj:
                continue
            kind = c.FPDFPageObj_GetType(obj)
            if kind == c.FPDF_PAGEOBJ_TEXT:
                continue
            if kind == c.FPDF_PAGEOBJ_FORM:
                if depth + 1 > limits.max_form_depth:
                    continue
                c.FPDFPageObj_GetMatrix(obj, ctypes.byref(buf.matrix))
                fm = buf.matrix
                inner = _matrix_mul((fm.a, fm.b, fm.c, fm.d, fm.e, fm.f), matrix)
                mcid = c.FPDFPageObj_GetMarkedContentID(obj)
                if not walk(obj, True, inner, depth + 1, mcid if mcid >= 0 else parent_mcid):
                    return False
                continue
            item = _graphic(obj, kind, matrix, t, buf)
            if item is not None:
                mcid = c.FPDFPageObj_GetMarkedContentID(obj)
                item.mcid = mcid if mcid >= 0 else parent_mcid
                out.append(item)
        return True

    complete = walk(page, False, IDENTITY, 0, -1)
    if complete:
        result.objects = out
    else:
        result.graphics_ignored = True


def _graphic(obj, kind: int, matrix, t: PageTransform, buf: _Buffers) -> PageObject | None:
    f = buf.f
    if not c.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in f)):
        return None
    left, bottom, right, top = (v.value for v in f)
    if matrix is not IDENTITY:
        pts = [
            _apply(matrix, x, y)
            for x, y in ((left, bottom), (right, top), (left, top), (right, bottom))
        ]
        left = min(p[0] for p in pts)
        right = max(p[0] for p in pts)
        bottom = min(p[1] for p in pts)
        top = max(p[1] for p in pts)
    if not all(math.isfinite(v) for v in (left, bottom, right, top)):
        return None
    box = t.box(left, bottom, right, top)
    # Clip to the page.
    box = (max(box[0], 0.0), max(box[1], 0.0), min(box[2], t.width), min(box[3], t.height))
    if box[0] >= box[2] or box[1] >= box[3]:
        if not (box[0] <= box[2] and box[1] <= box[3]):
            return None
    if kind == c.FPDF_PAGEOBJ_IMAGE:
        w, h = buf.u[0], buf.u[1]
        pixels = None
        if c.FPDFImageObj_GetImagePixelSize(obj, ctypes.byref(w), ctypes.byref(h)):
            pixels = (w.value, h.value)
        return PageObject("image", box, pixels=pixels)
    if kind == c.FPDF_PAGEOBJ_SHADING:
        return PageObject("shading", box, fill=0x808080FF)
    if kind != c.FPDF_PAGEOBJ_PATH:
        return None
    fillmode, stroke = buf.i, buf.i2
    c.FPDFPath_GetDrawMode(obj, ctypes.byref(fillmode), ctypes.byref(stroke))
    r, g, b, a = buf.u
    rgba = tuple(ctypes.byref(v) for v in (r, g, b, a))
    fill = None
    if fillmode.value and c.FPDFPageObj_GetFillColor(obj, *rgba):
        fill = _color(r.value, g.value, b.value, a.value)
        if a.value == 0:
            fill = None
    stroke_color = None
    width = 0.0
    if stroke.value and c.FPDFPageObj_GetStrokeColor(obj, *rgba):
        stroke_color = _color(r.value, g.value, b.value, a.value)
        if a.value == 0:
            stroke_color = None
        sw = buf.f[0]
        if c.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(sw)):
            width = sw.value
    if fill is None and stroke_color is None:
        return None
    segments = c.FPDFPath_CountSegments(obj)
    rect = segments <= tuning.MAX_RECT_SEGMENTS and _is_axis_aligned(obj, segments, matrix, buf)
    return PageObject("path", box, fill, stroke_color, width, segments, rect)


def _is_axis_aligned(obj, segments: int, matrix, buf: _Buffers) -> bool:
    """True when every point of the path lies on a corner of its bounding box."""
    c.FPDFPageObj_GetMatrix(obj, ctypes.byref(buf.matrix))
    m = buf.matrix
    om = _matrix_mul((m.a, m.b, m.c, m.d, m.e, m.f), matrix)
    x, y = buf.f[0], buf.f[1]
    pts = []
    for k in range(segments):
        seg = c.FPDFPath_GetPathSegment(obj, k)
        if not seg:
            return False
        if c.FPDFPathSegment_GetType(seg) == c.FPDF_SEGMENT_BEZIERTO:
            return False
        if not c.FPDFPathSegment_GetPoint(seg, ctypes.byref(x), ctypes.byref(y)):
            return False
        pts.append(_apply(om, x.value, y.value))
    if len(pts) < 2:
        return False
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    tol = 0.5
    for px, py in pts:
        if not (
            (abs(px - x0) < tol or abs(px - x1) < tol)
            and (abs(py - y0) < tol or abs(py - y1) < tol)
        ):
            return False
    return True


def _utf16(fn, *args) -> str:
    needed = fn(*args, None, 0)
    if needed <= 2:
        return ""
    buf = ctypes.create_string_buffer(needed)
    fn(*args, buf, needed)
    return buf.raw[: needed - 2].decode("utf-16-le", errors="replace")


def _span(elem) -> int:
    """The larger of a cell's ColSpan and RowSpan attributes."""
    span = 1
    name_buf = ctypes.create_string_buffer(64)
    out_len = ctypes.c_ulong()
    number = ctypes.c_float()
    count = min(max(c.FPDF_StructElement_GetAttributeCount(elem), 0), 16)
    for k in range(count):
        attr = c.FPDF_StructElement_GetAttributeAtIndex(elem, k)
        if not attr:
            continue
        for j in range(min(max(c.FPDF_StructElement_Attr_GetCount(attr), 0), 64)):
            if not c.FPDF_StructElement_Attr_GetName(
                attr, j, name_buf, ctypes.sizeof(name_buf), ctypes.byref(out_len)
            ):
                continue
            name = name_buf.value
            if name not in (b"ColSpan", b"RowSpan"):
                continue
            value = c.FPDF_StructElement_Attr_GetValue(attr, name_buf)
            if value and c.FPDF_StructElement_Attr_GetNumberValue(value, ctypes.byref(number)):
                if math.isfinite(number.value):
                    span = max(span, min(int(number.value), 10_000))
    return span


def _load_tags(page) -> list[TagElement]:
    tree = c.FPDF_StructTree_GetForPage(page)
    if not tree:
        return []
    out: list[TagElement] = []
    try:
        stack = []
        n = c.FPDF_StructTree_CountChildren(tree)
        for k in reversed(range(max(n, 0))):
            child = c.FPDF_StructTree_GetChildAtIndex(tree, k)
            if child:
                stack.append((child, -1, 0))
        visited = 0
        while stack:
            elem, parent, depth = stack.pop()
            visited += 1
            if visited > tuning.MAX_TAG_ELEMENTS or depth > tuning.MAX_TAG_DEPTH:
                break
            kind = _utf16(c.FPDF_StructElement_GetType, elem)
            mcids = []
            for k in range(max(c.FPDF_StructElement_GetMarkedContentIdCount(elem), 0)):
                mcid = c.FPDF_StructElement_GetMarkedContentIdAtIndex(elem, k)
                if mcid >= 0:
                    mcids.append(mcid)
            alt = _utf16(c.FPDF_StructElement_GetAltText, elem) or None
            index = len(out)
            span = _span(elem) if kind in ("TD", "TH") else 1
            out.append(TagElement(index, kind, parent, mcids, alt, span))
            kids = c.FPDF_StructElement_CountChildren(elem)
            for k in reversed(range(max(kids, 0))):
                child = c.FPDF_StructElement_GetChildAtIndex(elem, k)
                if child:
                    stack.append((child, index, depth + 1))
    finally:
        c.FPDF_StructTree_Close(tree)
    return out
