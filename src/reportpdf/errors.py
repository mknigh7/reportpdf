"""Exceptions raised by reportpdf.

The library raises only these. Messages never contain document text, file
names, or passwords.
"""

from __future__ import annotations


class Error(Exception):
    """Base class of every exception the library raises."""


class NotAPdf(Error):
    """The bytes are not a PDF that PDFium can open."""


class Encrypted(Error):
    """A password is needed, or the one given is wrong."""


class LimitExceeded(Error):
    """A limit of :class:`reportpdf.Limits` was reached.

    ``limit`` names the field of ``Limits`` (or the argument) that was hit.
    """

    def __init__(self, limit: str) -> None:
        super().__init__(f"limit exceeded: {limit}")
        self.limit = limit


class Damaged(Error):
    """A page or object could not be read and nothing usable remains."""
