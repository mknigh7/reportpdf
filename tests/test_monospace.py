"""Monospace verdicts for every font of the seed documents (milestone M1).

The verdicts were decided by looking at the rendered pages: these are the
code fonts of the seed documents.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from reportpdf import _pdfium, lines, load
from reportpdf.limits import Limits

CORPUS = Path(__file__).resolve().parent.parent / "corpus" / "pdf"

VERDICTS = {
    "gh1": {
        "Times-Roman": False,
        "Arial-BoldMT": False,
        "ArialMT": False,
        "Georgia-BoldItalic": False,
        "Georgia-Italic": False,
        "Georgia": False,
        "Georgia-Bold": False,
    },
    "gh2": {
        "Tahoma,Bold": False,
        "SegoeUI": False,
        "SegoeUI,Bold": False,
        "SegoeUISemibold,Bold": False,
        "Symbol": False,
        "CourierNew": True,
    },
    "gh3": {
        "ArialMT": False,
        "Arial-BoldMT": False,
        "Times-Roman": False,
        "Arial-ItalicMT": False,
        "Menlo-Regular": True,
    },
    "gh4": {
        "Inter-Medium": False,
        "Inter-Regular": False,
        "Inter-SemiBold": False,
        "Inter-Bold": False,
        "Inter-Light": False,
        "ArialMT": False,
        "CourierNew": True,
        "MS-PGothic": False,
        "CourierNew-Bold": True,
    },
    "gh5": {
        "Ubuntu": False,
        "ArialMT": False,
        "Arial-BoldMT": False,
        "Arial-ItalicMT": False,
        "LiberationMono": True,
        "Arial-BoldItalicMT": False,
    },
    "ic3": {
        "Arial-ItalicMT": False,
        "Arial-BoldMT": False,
        "FranklinGothic-Book": False,
        "FranklinGothic-BookItalic": False,
        "FranklinGothic-Medium": False,
        "FranklinGothic-Demi": False,
        "ArialMT": False,
        "SymbolMT": False,
        "Consolas": True,
        "FranklinGothic-MediumItalic": False,
        "CourierNewPSMT": True,
        "Consolas-Bold": True,
        "Wingdings-Regular": False,
    },
}


@pytest.mark.parametrize("name", sorted(VERDICTS))
def test_seed_fonts(name: str) -> None:
    path = CORPUS / f"{name}.pdf"
    if not path.exists():
        pytest.skip("corpus not fetched (tools/fetch_corpus.py)")
    registry = load.FontRegistry()
    with _pdfium.open_document(path.read_bytes(), None) as doc:
        for index in range(doc.page_count()):
            load.load_page(doc, index, registry, Limits(), False)
    lines.decide_monospace(registry.fonts)
    got = {f.name: f.monospace for f in registry.fonts}
    assert got == VERDICTS[name]
