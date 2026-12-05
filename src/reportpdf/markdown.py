"""The Markdown contract (spec section 6)."""

from __future__ import annotations

import math
import re

from . import tuning
from .errors import LimitExceeded
from .model import Block
from .text import LIGATURES, NBSP, SOFT_HYPHEN, is_control

_START_NUMBER = re.compile(r"^(\d+)([.)])")
_ANYWHERE = set("`*_[]<\\")
_START = set("#-+*>")
# Mode "structure": only what CommonMark would read as the start of a block.
_BLOCK_START = re.compile(
    r"""^(?:
        \#{1,6}(?:[ \t]|$)          # ATX heading
      | [-+*](?:[ \t]|$)            # bullet
      | \d{1,9}[.)](?:[ \t]|$)      # numbered item
      | >                          # block quote
      | (?:([-*_])[ \t]*){3,}$       # thematic break (approximate: any run of three)
      | `{3,} | ~{3,}                # fence
      | <[A-Za-z/!?]                 # HTML block
      | \[[^\]]*\]:                    # link reference definition
    )""",
    re.VERBOSE,
)
ESCAPE_MODES = ("all", "structure")


def clean_inline(text: str) -> str:
    """Apply rules 1 and 11 to text that must stay on one line."""
    out = []
    for ch in text:
        if ch in LIGATURES:
            out.append(LIGATURES[ch])
        elif ch == SOFT_HYPHEN:
            continue
        elif ch == NBSP or ch == "\t" or ch == "\n" or is_control(ch):
            out.append(" ")
        else:
            out.append(ch)
    return " ".join("".join(out).split(" ")).strip()


def collapse_spaces(text: str) -> str:
    return re.sub(r" {2,}", " ", text)


def clean_code(text: str) -> str:
    """Apply rules 1 and 11 inside a code block: tab and line feed are kept."""
    out = []
    for ch in text:
        if ch in LIGATURES:
            out.append(LIGATURES[ch])
        elif ch == SOFT_HYPHEN:
            continue
        elif ch == NBSP:
            out.append(" ")
        elif ch in "\n\t":
            out.append(ch)
        elif is_control(ch):
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def escape(text: str, mode: str = "all") -> str:
    """Rule 10: escape Markdown structure in inline text.

    Mode ``"structure"`` leaves the text verbatim except for a backslash
    before what would start a block at the start of the line: a heading,
    list, quote, thematic break, fence, HTML block or numbered item.
    """
    if mode == "verbatim":
        return text  # heading text in structure mode: nothing starts a block there
    if mode == "structure":
        return _escape_start(text)
    out = []
    for ch in text:
        if ch in _ANYWHERE:
            out.append("\\" + ch)
        else:
            out.append(ch)
    result = "".join(out)
    if result and result[0] in _START:
        result = "\\" + result
    elif result.startswith("~~~"):
        result = "\\" + result
    else:
        result = _START_NUMBER.sub(lambda m: m.group(1) + "\\" + m.group(2), result, count=1)
    return result


def _escape_start(text: str) -> str:
    if not text or not _BLOCK_START.match(text):
        return text
    number = _START_NUMBER.match(text)
    if number:
        return number.group(1) + "\\" + text[len(number.group(1)) :]
    return "\\" + text


def fence_for(text: str) -> str:
    """Rule 6: the shortest run of backticks, at least three, longer than any inside."""
    longest = 0
    for run in re.findall(r"`+", text):
        longest = max(longest, len(run))
    return "`" * max(3, longest + 1)


def inline_code(text: str) -> str:
    longest = max((len(r) for r in re.findall(r"`+", text)), default=0)
    ticks = "`" * (longest + 1)
    if text.startswith("`") or text.endswith("`") or (text.startswith(" ") and text.endswith(" ")):
        text = f" {text} "
    return f"{ticks}{text}{ticks}"


def inline_text(block: Block, mode: str = "all") -> str:
    """The escaped one-line text of a paragraph-like block, with inline code."""
    runs = block.runs or []
    has_mono = any(mono and run.strip() for run, mono in runs)
    has_plain = any(not mono and run.strip() for run, mono in runs)
    if not (has_mono and has_plain):
        return escape(clean_inline(block.text), mode)
    out: list[str] = []
    first = True
    for run, mono in runs:
        cleaned = clean_inline(run)
        if not cleaned:
            out.append(" ")
            continue
        if run[:1].isspace():
            out.append(" ")
        if mono:
            out.append(inline_code(cleaned))
        else:
            if mode == "verbatim":
                out.append(cleaned)
            elif mode == "structure":
                out.append(_escape_start(cleaned) if first else cleaned)
            else:
                out.append(escape(cleaned) if first else _escape_inner(cleaned))
        if run[-1:].isspace():
            out.append(" ")
        first = False
    return collapse_spaces("".join(out)).strip()


def _escape_inner(text: str) -> str:
    return "".join("\\" + ch if ch in _ANYWHERE else ch for ch in text)


def figure_line(block: Block) -> str:
    caption = clean_inline(block.caption or block.alt or "")
    caption = caption.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    x0, y0, x1, y1 = block.box
    coords = ",".join(
        f"{v:.1f}"
        for v in (
            math.floor(x0 * 10) / 10,
            math.floor(y0 * 10) / 10,
            math.ceil(x1 * 10) / 10,
            math.ceil(y1 * 10) / 10,
        )
    )
    return f"![{caption}](pdf-figure:{block.page}:{coords})"


def heading_levels(blocks: list[Block]) -> dict[int, int]:
    """Rule 4: map the levels used onto a contiguous run from the highest."""
    used = sorted({b.level or 1 for b in blocks if b.kind == "heading"})
    if not used:
        return {}
    start = used[0]
    return {level: min(start + i, 6) for i, level in enumerate(used)}


def table_lines(block: Block, mode: str = "all") -> list[str]:
    rows = block.rows or []
    width = max((len(r) for r in rows), default=0)
    cells = sum(len(r) for r in rows)
    if (
        block.merged
        or width == 0
        or width > tuning.MAX_PIPE_TABLE_COLUMNS
        or any(len(r) != width for r in rows)
    ):
        return code_lines("\n".join(" | ".join(clean_inline(c) for c in r) for r in rows))
    del cells

    def cell(text: str) -> str:
        if mode == "structure":
            # A backslash run before a pipe is doubled, so the pipe's own
            # escape stays odd and the pipe stays inside the cell.
            return re.sub(r"(\\*)\|", lambda m: m.group(1) * 2 + "\\|", clean_inline(text))
        return escape(clean_inline(text)).replace("|", "\\|")

    header_rows = block.header_rows or 0
    if header_rows:
        header = rows[0]
        body = rows[1:]
    else:
        header = [""] * width
        body = rows
    out = ["| " + " | ".join(cell(c) for c in header) + " |"]
    out.append("| " + " | ".join("---" for _ in range(width)) + " |")
    for row in body:
        out.append("| " + " | ".join(cell(c) for c in row) + " |")
    return [line.replace("|  |", "| |") for line in out]


def code_lines(text: str) -> list[str]:
    body = clean_code(text)
    fence = fence_for(body)
    return [fence, *body.split("\n"), fence]


def list_line(block: Block, mode: str = "all") -> str:
    indent = "    " * (block.depth or 0)
    text = inline_text(block, mode)
    marker = block.marker or ""
    if block.ordered:
        m = re.fullmatch(r"\(?(\d{1,9})[.)]?", marker)
        if m:
            return f"{indent}{m.group(1)}. {text}".rstrip()
        return f"{indent}- {escape(clean_inline(marker), mode)} {text}".rstrip()
    return f"{indent}- {text}".rstrip()


def to_markdown(blocks: list[Block], max_output_bytes: int, escape_mode: str = "all") -> str:
    """Write blocks as Markdown under the contract of section 6.

    ``escape_mode`` ``"all"`` follows rule 10; ``"structure"`` writes prose
    and cells verbatim apart from line-start structure (and ``|`` in cells).
    """
    if escape_mode not in ESCAPE_MODES:
        raise ValueError('escape must be "all" or "structure"')
    mode = escape_mode
    levels = heading_levels(blocks)
    chunks: list[str] = []
    size = 0
    for block in blocks:
        kind = block.kind
        if kind == "furniture":
            continue
        if kind == "heading":
            # After "## " nothing can start a block, so structure mode writes
            # heading text exactly as printed ("## 1. Introduction").
            text = inline_text(block, "verbatim" if mode == "structure" else mode)
            if not text:
                continue
            chunk = "#" * levels.get(block.level or 1, 1) + " " + text
        elif kind == "paragraph":
            chunk = inline_text(block, mode)
        elif kind == "list_item":
            chunk = list_line(block, mode)
        elif kind == "code":
            chunk = "\n".join(code_lines(block.text))
        elif kind == "table":
            chunk = "\n".join(table_lines(block, mode))
        elif kind == "figure":
            chunk = figure_line(block)
            caption = clean_inline(block.caption or "")
            if len(caption) > tuning.FIGURE_CAPTION_INLINE_MAX:
                chunk += "\n\n" + escape(caption, mode)
        else:
            chunk = escape(clean_inline(block.text), mode)
        if not chunk.strip():
            continue
        chunks.append(chunk)
        size += len(chunk.encode("utf-8")) + 2
        if size > max_output_bytes:
            raise LimitExceeded("max_output_bytes")
    text = "\n\n".join(chunks)
    if text:
        text += "\n"
    if len(text.encode("utf-8")) > max_output_bytes:
        raise LimitExceeded("max_output_bytes")
    return text
