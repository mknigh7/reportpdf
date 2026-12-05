"""Shared helpers for the corpus tools."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus"
PDF_DIR = CORPUS / "pdf"
EXPECT_DIR = CORPUS / "expect"
SCORES = ROOT / "scores"


def manifest() -> list[dict]:
    with (CORPUS / "manifest.toml").open("rb") as handle:
        return tomllib.load(handle)["document"]


def pdf_path(name: str) -> Path:
    return PDF_DIR / f"{name}.pdf"


def parse_pages(spec: str | None, count: int) -> list[int]:
    if not spec:
        return list(range(1, count + 1))
    out: list[int] = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return [p for p in out if 1 <= p <= count]
