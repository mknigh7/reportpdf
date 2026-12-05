"""Resource limits applied to untrusted input (spec section 8)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Limits:
    """Bounds on the work a conversion may do.

    Attributes:
        max_pages: documents with more pages raise ``LimitExceeded`` before
            any page is read.
        max_bytes: inputs larger than this raise ``LimitExceeded``.
        max_characters_per_page: a page with more characters is skipped and
            counted in ``counts["pages_skipped"]``.
        max_objects_per_page: on a page with more page objects (counted
            recursively through forms) graphics are ignored; text is kept.
        max_form_depth: form XObjects nested deeper than this are ignored.
        max_table_cells: a table with more cells is written as text.
        max_output_bytes: Markdown longer than this raises ``LimitExceeded``.
    """

    max_pages: int = 500
    max_bytes: int = 100 * 1024 * 1024
    max_characters_per_page: int = 200_000
    max_objects_per_page: int = 100_000
    max_form_depth: int = 8
    max_table_cells: int = 20_000
    max_output_bytes: int = 8 * 1024 * 1024
