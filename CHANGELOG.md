# Changelog

## 0.3.0 (2026-12-05)

Changed
- Requires `pypdfium2` 5.0 or later; the text extraction uses bindings
  added there.
- Columns: two or more gutters can establish columns with gaps as narrow
  as 8 points (three-column layouts). Two-column layouts keep the
  12-point gutter rule.
- Figures: two raster images that overlap only at a corner are separate
  figures.

Fixed
- Tables: dates and counts in ruled table cells near the top or bottom
  page margin are no longer taken for page furniture. Only cells inside a
  drawn grid are protected this way.
- A PDF with no characters on any page converts to an empty result
  without running layout.

Documentation
- README restructured and corrected: the `reportpdf` command and its exit
  status, figure caption escaping and the fallback to alt text, and the
  conservation exceptions (hidden text is left out, not counted).
- `docs/pdf-library-spec.md` rewritten from the original build brief into
  a design specification checked against the implementation.
- Added `SECURITY.md`.

Project
- CI runs ruff and the tests on Python 3.12, 3.13 and 3.14.
- Package metadata: authors, keywords, classifiers and project URLs.
- `exclude-newer = "7 days"` is set in `pyproject.toml`, so the lockfile
  resolves the same way everywhere.

## 0.2.0 (2026-11-11)

Added
- `Document.markdown(escape="structure")` and `--escape structure`: prose,
  headings, list items and table cells are written as printed. Only a
  line-start block marker in a paragraph or list item and `|` in a cell are
  escaped; README, "What `escape="structure"` still escapes", lists exactly
  what. The default (`"all"`, rule 10) is unchanged.
- README sections "Integration" (error-to-outcome mapping, running in a
  child process) and "Building the wheel".

Changed
- Tables: a ruled row holding several records is split where every filled
  cell starts a line at least 1.8 font sizes below its previous line.
- Tables: key/value tables ruled only between their rows (one or two
  rules) are found.
- Code: a line led by a list marker in a proportional font (a numbered
  procedure in a shaded box) is a list item, not code.
- Paragraphs: a hanging indent (a bibliography entry) no longer splits the
  paragraph.
- Headings: a heading that is not bold must be larger than every size
  carrying a tenth of the prose; a style found only on the title page no
  longer pushes the sections down a level.

Fixed
- Pages whose MediaBox or CropBox is inherited from the page tree: a
  rotated page reported its unrotated size and lost text outside the
  wrong box.
- Pipe tables: a backslash directly before `|` in a cell no longer ends
  the cell.

Evaluation
- The first held-out set was retired into dev and ten new documents drawn;
  the split is now assigned in the manifest (`corpus/manifest.toml`).

## 0.1.0

First release candidate.

- `convert`: born-digital PDFs to a document model and Markdown: lines
  from PDFium characters, columns and reading order, page furniture,
  paragraphs, headings with levels, lists, code blocks, ruled, shaded and
  borderless tables, figures with captions, and use of the structure tree
  of tagged PDFs.
- `render_region` and `parse_figure_reference` for figure regions.
- Command line: `python -m reportpdf FILE [--json] [--no-tags] [--render
  PAGE:X0,Y0,X1,Y1 OUT.png]`.
- Limits on pages, bytes, characters and objects per page, form depth,
  table cells and output size; errors `NotAPdf`, `Encrypted`,
  `LimitExceeded`, `Damaged`.
