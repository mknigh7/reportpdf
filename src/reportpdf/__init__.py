"""reportpdf: born-digital report PDFs to structured Markdown with figure regions.

PDFium is not thread-safe. reportpdf holds one module-level lock around every
call it makes into PDFium, so it may be called from several threads, but no
other code in the process may call PDFium at the same time.
"""

from __future__ import annotations

from .convert import convert
from .errors import Damaged, Encrypted, Error, LimitExceeded, NotAPdf
from .limits import Limits
from .model import Block, Document, Metadata, Page, Part
from .render import FigureReference, parse_figure_reference, render_region

__all__ = [
    "Block",
    "Damaged",
    "Document",
    "Encrypted",
    "Error",
    "FigureReference",
    "LimitExceeded",
    "Limits",
    "Metadata",
    "NotAPdf",
    "Page",
    "Part",
    "convert",
    "parse_figure_reference",
    "render_region",
]

__version__ = "0.3.0"
