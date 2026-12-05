"""Escape modes of the Markdown writer: "all" (rule 10) and "structure"."""

from __future__ import annotations

import subprocess
import sys

import pytest
from test_api import simple_pdf

import reportpdf
from reportpdf.markdown import escape, to_markdown
from reportpdf.model import Block

BOX = (0.0, 0.0, 10.0, 10.0)
INDICATORS = [
    "C:\\Windows\\NTDS\\ntds.dit",
    "combinedresidency[.]org",
    "ins_asi",
    "hxxp://evil[.]com/a*b",
    "<SID> value",
    "`whoami`",
]


def _md(blocks, mode):
    return to_markdown(blocks, 1 << 20, mode)


@pytest.mark.parametrize("text", INDICATORS)
def test_structure_mode_keeps_indicators_verbatim(text):
    para = _md([Block("paragraph", 1, BOX, f"Seen at {text} today")], "structure")
    assert para == f"Seen at {text} today\n"
    cell = _md(
        [Block("table", 1, BOX, "", rows=[["Kind", "Value"], ["path", text]], header_rows=1)],
        "structure",
    )
    assert f"| path | {text} |" in cell
    item = _md([Block("list_item", 1, BOX, f"- {text}", ordered=False, marker="-")], "structure")
    assert text in item


def test_all_mode_is_unchanged():
    out = _md([Block("paragraph", 1, BOX, "ins_asi C:\\x a[.]b")], "all")
    assert out == "ins\\_asi C:\\\\x a\\[.\\]b\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# not a heading", "\\# not a heading"),
        ("###### six", "\\###### six"),
        ("#hashtag", "#hashtag"),
        ("####### seven", "####### seven"),
        ("- dash item", "\\- dash item"),
        ("-v flag", "-v flag"),
        ("+ plus", "\\+ plus"),
        ("+1 555 0100", "+1 555 0100"),
        ("* star", "\\* star"),
        ("*.exe files", "*.exe files"),
        ("1. one", "1\\. one"),
        ("2024.", "2024\\."),
        ("3) three", "3\\) three"),
        ("1.5 GB", "1.5 GB"),
        ("> quote", "\\> quote"),
        ("---", "\\---"),
        ("* * *", "\\* * *"),
        ("___", "\\___"),
        ("```py", "\\```py"),
        ("~~~", "\\~~~"),
        ("<div>", "\\<div>"),
        ("<!-- c -->", "\\<!-- c -->"),
        ("< 5 ms", "< 5 ms"),
        ("[x]: http://example.com", "\\[x]: http://example.com"),
        ("[^1]: a note", "\\[^1]: a note"),
        ("[T1010] and more", "[T1010] and more"),
        ("plain", "plain"),
        ("", ""),
    ],
)
def test_structure_mode_escapes_only_block_starts(text, expected):
    assert escape(text, "structure") == expected


def test_structure_mode_pipes_in_cells():
    out = _md(
        [Block("table", 1, BOX, "", rows=[["a|b", "c"], ["d", "e"]], header_rows=1)], "structure"
    )
    assert "| a\\|b | c |" in out


def test_structure_mode_heading_and_inline_code():
    blocks = [
        Block("heading", 1, BOX, "Use of ins_asi", level=2),
        Block(
            "paragraph",
            1,
            BOX,
            "Run net use now",
            runs=[("Run ", False), ("net use", True), (" with a_b now", False)],
        ),
    ]
    out = _md(blocks, "structure")
    assert out == "## Use of ins_asi\n\nRun `net use` with a_b now\n"


def test_code_blocks_identical_in_both_modes():
    block = [Block("code", 1, BOX, "C:\\a\\b_c [x]\n  *y*")]
    assert _md(block, "all") == _md(block, "structure")


def test_bad_mode():
    with pytest.raises(ValueError):
        _md([], "none")


def test_document_markdown_modes_cached_separately():
    doc = reportpdf.convert(simple_pdf(text="Path C:\\Temp\\a_b"))
    assert "C:\\Temp\\a_b" in doc.markdown(escape="structure")
    assert "C:\\\\Temp\\\\a\\_b" in doc.markdown()
    assert doc.markdown(escape="structure") != doc.markdown(escape="all")


def test_cli_escape_flag(tmp_path):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(simple_pdf(text="ins_asi"))
    out = subprocess.run(
        [sys.executable, "-m", "reportpdf", str(pdf), "--escape", "structure"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "ins_asi" in out and "\\_" not in out


@pytest.mark.parametrize("mode", ["all", "structure"])
def test_backslash_before_pipe_stays_in_cell(mode):
    out = _md(
        [Block("table", 1, BOX, "", rows=[["a\\|b", "c"], ["d", "e\\\\|f"]], header_rows=1)],
        mode,
    )
    # Each pipe inside a cell is preceded by an odd run of backslashes.
    assert "| a\\\\\\|b | c |" in out
    assert "| d | e\\\\\\\\\\|f |" in out


def test_structure_mode_heading_text_is_verbatim():
    blocks = [
        Block("heading", 1, BOX, "1. Introduction", level=2),
        Block("heading", 1, BOX, "- dash title", level=2),
        Block("paragraph", 1, BOX, "1. not a list"),
    ]
    out = _md(blocks, "structure")
    assert out == "## 1. Introduction\n\n## - dash title\n\n1\\. not a list\n"
    assert _md(blocks[:1], "all") == "## 1\\. Introduction\n"
