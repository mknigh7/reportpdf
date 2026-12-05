"""The scorer grades correctly (review findings on M0)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import score  # noqa: E402

from reportpdf.model import Block, Part  # noqa: E402


def _doc(*blocks):
    return SimpleNamespace(blocks=list(blocks))


def test_conservation_sees_text_lost_from_blocks():
    good = Block("paragraph", 1, (0, 0, 1, 1), "abc", parts=[Part(1, (0, 0, 1, 1), "abc")])
    assert score.block_mismatches(_doc(good)) == set()
    emptied = Block("paragraph", 1, (0, 0, 1, 1), "", parts=[Part(1, (0, 0, 1, 1), "abc")])
    assert score.block_mismatches(_doc(emptied)) == {1}
    item = Block(
        "list_item", 2, (0, 0, 1, 1), "item", marker="•", parts=[Part(2, (0, 0, 1, 1), "•item")]
    )
    assert score.block_mismatches(_doc(item)) == set()
    table = Block(
        "table",
        3,
        (0, 0, 1, 1),
        "",
        rows=[["a", "b"]],
        header_rows=1,
        parts=[Part(3, (0, 0, 1, 1), "ab")],
    )
    assert score.block_mismatches(_doc(table)) == set()


def test_verbatim_and_absent_collapse_code_lines():
    md = score.parse_markdown("```\na  b\n```\n")
    results = score.run_checks(
        {"verbatim": [{"text": "a b"}], "absent": [{"text": "a b"}]}, md, _doc()
    )
    assert [r["pass"] for r in results] == [True, False]


def test_code_check_keeps_indentation():
    md = score.parse_markdown("```\n        run()\n```\n")
    results = score.run_checks({"code": [{"text": "    run()"}, {"text": "run()"}]}, md, _doc())
    assert [r["pass"] for r in results] == [False, True]
    md = score.parse_markdown("```\nx\n    run()\n```\n")
    assert score.run_checks({"code": [{"text": "    run()"}]}, md, _doc())[0]["pass"]


def test_table_check_needs_a_header_row():
    rows = [["IP address", "First seen"]]
    expect = {"table": [{"page": 1, "header": ["IP address", "First seen"]}]}
    no_header = Block(
        "table", 1, (0, 0, 1, 1), "", rows=rows, header_rows=0, parts=[Part(1, (0, 0, 1, 1), "")]
    )
    assert not score.run_checks(expect, score.parse_markdown(""), _doc(no_header))[0]["pass"]
    no_header.header_rows = 1
    assert score.run_checks(expect, score.parse_markdown(""), _doc(no_header))[0]["pass"]


def test_block_without_parts_is_caught():
    invented = Block("paragraph", 1, (0, 0, 10, 10), "INVENTED CONTENT")
    assert score.block_mismatches(_doc(invented)) == {1}


def test_verbatim_keeps_leading_indentation():
    md = score.parse_markdown("```\nrun()\n        go()\n```\n")
    checks = {
        "verbatim": [
            {"text": "    run()"},
            {"text": "run()"},
            {"text": "        go()"},
            {"text": "    go()"},
        ]
    }
    results = score.run_checks(checks, md, _doc())
    assert [r["pass"] for r in results] == [False, True, True, False]


def test_table_parts_on_later_pages_count():
    table = Block(
        "table",
        1,
        (0, 0, 10, 10),
        "",
        rows=[["a"]],
        header_rows=1,
        parts=[Part(1, (0, 0, 10, 10), "a"), Part(2, (0, 0, 10, 10), "")],
    )
    assert score.table_boxes(_doc(table)) == [(1, (0, 0, 10, 10)), (2, (0, 0, 10, 10))]
