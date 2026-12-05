"""Synthetic documents with known structure (spec 9.2).

A case belonging to a milestone that is not finished yet is marked
expected-to-fail; ``DONE`` lists the finished milestones.
"""

from __future__ import annotations

import pytest

import reportpdf
from synthetic.generators import ALL, Case

DONE = {"M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7"}
BOX_TOLERANCE = 3.0
CASES: list[Case] = [make() for make in ALL]


def actual_blocks(case: Case) -> list:
    document = reportpdf.convert(case.pdf)
    return [b for b in document.blocks if case.furniture or b.kind != "furniture"]


def describe(block, want: dict) -> dict:
    out = {"kind": block.kind}
    for key in want:
        if key == "kind":
            continue
        if key == "box":
            continue
        out[key] = getattr(block, key)
    return out


def check(case: Case) -> None:
    blocks = actual_blocks(case)
    got = [describe(b, w) for b, w in zip(blocks, case.expected, strict=False)]
    want = [{k: v for k, v in w.items() if k != "box"} for w in case.expected]
    assert len(blocks) == len(case.expected), (
        f"{len(blocks)} blocks, expected {len(case.expected)}: "
        f"{[(b.kind, b.text[:40]) for b in blocks]}"
    )
    assert got == want
    for block, w in zip(blocks, case.expected, strict=True):
        if "box" in w:
            for a, b in zip(block.box, w["box"], strict=True):
                assert abs(a - b) <= BOX_TOLERANCE, (block.box, w["box"])


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_synthetic(case: Case) -> None:
    if case.milestone not in DONE:
        pytest.xfail(f"milestone {case.milestone} not finished")
    check(case)
