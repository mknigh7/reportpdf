# PDF-to-Markdown library: requirements and specification

Status: written 2026-11-11. Not started. Not reviewed by Codex.

This document is the whole brief for building a standalone Python library
that turns born-digital report PDFs into structured Markdown with figure
regions. It is written to be handed to an agent that implements it without
further direction. Everything the agent needs is here.

`reportpdf` is a working name. Section 13 lists the decisions the owner may
want to change, each with a default, so no decision blocks the work.

## 1. Instructions to the implementing agent

1. Read the whole document before writing code.
2. Work through the milestones of section 10 in order. A milestone is
   finished when every acceptance criterion in it passes, and its review
   loop (section 11) has returned nothing that meets the bar.
3. Never weaken a test, an expectation, or a threshold to make a milestone
   pass. Section 9.6 says how an expectation that is really wrong gets
   changed.
4. Keep `PROGRESS.md` in the repository root up to date (section 11.4). It
   is how the owner, and you after a context reset, see where the work is.
5. Commit on a feature branch per milestone. Do not push, publish to a
   package index, or create a public repository; those are the owner's.
6. Stop and report, instead of pressing on, only in the cases of section
   11.5.

## 2. Purpose

Threat intelligence reports are often distributed as PDF. The user of this
library needs each one as Markdown that a person reviews and that is then
cited by line number, so the output must be:

- complete: no text silently lost;
- faithful: command lines, file paths, hashes, and registry keys exactly
  as printed;
- structured: headings, lists, tables, and code blocks marked as such;
- aware of figures: each figure located as a region of a page, so it can
  be rendered later.

The existing permissive libraries give characters and positions but not
this structure. The libraries that give the structure are either AGPL
(PyMuPDF) or depend on trained models (PyMuPDF's layout engine, Docling).
Both are excluded for the owner. This library fills that gap for one kind
of document.

### 2.1 In scope

- Born-digital PDFs with a text layer: vendor reports, government
  advisories, pages printed to PDF by a browser, and Word or InDesign
  exports. Mostly one column, sometimes two.
- Text in reading order, as paragraphs.
- Headings with levels, bulleted and numbered lists, code blocks, tables,
  figure regions with captions, page headers and footers.
- Rendering a region of a page to an image.
- Document metadata: title, author, creation date.

### 2.2 Out of scope

- Scanned PDFs and any OCR. A PDF with no text layer gives an empty
  result, reported as such.
- Trained models of any kind, at build time or run time.
- Mathematics, forms, annotations, bookmarks, attachments, signatures.
- Right-to-left and vertical scripts. Text is extracted, but layout rules
  are written for left-to-right text.
- Writing or modifying PDFs.
- Being a general PDF converter. Quality on scientific papers, slides,
  invoices, and magazines is not a goal.

## 3. Hard constraints

| Constraint | Rule |
| --- | --- |
| Licence of the library | Permissive (default Apache-2.0, section 13) |
| Licences of dependencies | Permissive only: MIT, BSD, Apache-2.0, HPND, ISC, PSF. No GPL, AGPL, or LGPL, at run time or in the development and test tools |
| Machine learning | None. No `onnxruntime`, `torch`, `numpy`-based models, model files, or remote inference |
| Run-time dependencies | `pypdfium2` (PDFium bindings, Apache-2.0 or BSD-3) and `pillow` (HPND). Nothing else without the owner's agreement |
| Network and processes | The library opens no socket and starts no process |
| Python | 3.12 and later; the test suite runs on 3.14 |
| Determinism | The same bytes and options give byte-identical output on every run |
| Source of truth | No code copied or translated from GPL or AGPL projects (PyMuPDF, MuPDF, Poppler, pdftotext). Reading their documentation is fine |

A test (`tests/test_licences.py`) reads the installed distributions'
metadata and fails on any licence outside the allowed list.

## 4. What is already known

Measured on 2026-11-11 with `pypdfium2` 5.14.0 (PDFium 156.0.8076.0) on
Python 3.14, on the six sample reports of appendix A.

- All functions named in this document exist in `pypdfium2.raw`. The
  high-level helpers do not expose fonts or the structure tree, so the
  library calls the raw bindings for those.
- Three of the six samples are tagged (`FPDFCatalog_IsTagged`), and their
  structure trees name `P`, `H1` to `H4`, `L`, `LI`, `LBody`, `Table`,
  `TR`, `TH`, `TD`, `Figure`, `Link`, with many `Div` and `NonStruct`
  elements in browser-printed files.
- `FPDFText_GetFontSize` returned 1.0 for every character of one sample:
  that file sets size through the text matrix. The effective size must be
  computed (section 7.2).
- The fixed-pitch font flag was set for Menlo and Liberation Mono, and for
  one of two Courier New fonts, but not for Consolas. Monospace detection
  cannot rely on the flag alone.
- Characters with an empty font name are ones PDFium generated (spaces and
  line ends); `FPDFText_IsGenerated` identifies them.
- No sample had rotated pages or characters without a Unicode mapping.
  Both still need handling and synthetic tests.
- Page object counts per sample run from 414 to 31,521 text objects and up
  to 2,590 paths, so per-page work must be near-linear.
- A first attempt with about sixty lines of rules on another permissive
  library found 64 headings and no code blocks across the six samples and
  left one output line per printed line. PyMuPDF's model-based layout
  engine found 222 headings and 53 code blocks, in 3 to 14 seconds and
  about 400 MB per document. Appendix B has the per-document counts. They
  are a reference for scale, not ground truth: they have not been checked
  by a person.

## 5. Public interface

```python
import reportpdf

document = reportpdf.convert(
    source,                 # bytes, or a path
    password=None,
    max_pages=500,
    use_tags="auto",        # "auto" or "never"
    limits=reportpdf.Limits(),
)
document.markdown()         # str
document.pages              # list[Page]
document.blocks             # list[Block], in reading order
document.metadata           # Metadata(title, author, created)
document.counts             # dict[str, int], see 5.3
document.to_json()          # the whole model, for debugging and scoring

image = reportpdf.render_region(
    source, page=3, box=(72.0, 100.5, 523.0, 380.0),
    max_pixels=16_000_000, max_side=4096, password=None,
)                           # PIL.Image.Image, RGB

reportpdf.parse_figure_reference("pdf-figure:3:72.0,100.5,523.0,380.0")
                            # -> FigureReference(page, box), or raises
```

A command line entry point exists for people and for the scorer:
`python -m reportpdf FILE [--json] [--no-tags] [--render PAGE:X0,Y0,X1,Y1 OUT.png]`.

### 5.1 The document model

```
Page:   number (from 1), width, height (points, as displayed), rotation
Block:  kind, page, box, text, plus fields by kind
  kind = heading    level 1..6
       | paragraph
       | list_item  ordered: bool, depth: 0.., marker: str
       | code       (text keeps line breaks and leading spaces)
       | table      rows: list[list[str]], header_rows: int
       | figure     caption: str | None
       | furniture  role: "header" | "footer" | "page_number"
  source = "rules" | "tags"   (what decided the kind)
```

A block that continues across a page break is one block; `page` and `box`
are those of its first part, and `parts` lists every `(page, box)`.

### 5.2 Coordinates

One coordinate system everywhere, in the model, in figure references, and
in `render_region`:

- Units are PDF points (1/72 inch).
- The page is the crop box as displayed, after the page's rotation is
  applied.
- The origin is the top left corner; x grows right, y grows down.
- A box is `(x0, y0, x1, y1)` with `x0 < x1` and `y0 < y1`.
- Pages are numbered from 1.

PDFium reports positions with a bottom-left origin and before rotation.
The conversion lives in one function, tested on pages rotated by 0, 90,
180, and 270 degrees and on a page whose crop box is smaller than its
media box.

### 5.3 Counts

`document.counts` holds: `pages`, `characters`, `characters_unmapped`,
`headings`, `paragraphs`, `list_items`, `code_blocks`, `tables`, `figures`,
`furniture`, `pages_without_text`, `pages_skipped`. A caller uses them to
tell a scanned document from an empty one and to log a conversion without
logging its text.

### 5.4 Errors

The library raises only these, all subclasses of `reportpdf.Error`:

- `NotAPdf`: the bytes are not a PDF PDFium can open.
- `Encrypted`: a password is needed or the one given is wrong.
- `LimitExceeded(limit)`: a limit of section 8 was reached.
- `Damaged`: a page or object could not be read. Raised only when nothing
  usable can be returned; one unreadable page is skipped and counted.

Error messages never contain document text, file names, or passwords.

## 6. The Markdown contract

`Document.markdown()` produces text under these rules. They exist because
the first user cites lines by number and lets people copy commands.

1. **Lines.** The only line end is `\n`. No `\r`, form feed, vertical tab,
   U+0085, U+2028, U+2029, or other control character appears; each is
   replaced by a space or dropped. Tab is allowed inside code blocks only.
2. **Blocks.** Blocks are separated by one empty line. A paragraph, a
   heading, and a list item are each exactly one line, however many
   printed lines they covered.
3. **Joining printed lines.** Lines of a paragraph are joined with one
   space. If a line ends with a hyphen, it is joined to the next with no
   space and the hyphen is kept. Hyphens are never removed: a wrong guess
   would silently alter an identifier such as `living-off-the-land` or a
   command line switch.
4. **Headings.** `#` to `######`. The levels used in a document are
   contiguous from its highest level: a document never jumps from `#` to
   `###`.
5. **Lists.** `- ` for bulleted and `1. ` (the printed number kept) for
   numbered items, nested by four spaces per depth.
6. **Code.** A fenced block. The fence is the shortest run of backticks,
   at least three, that is longer than any run inside the block. Inside,
   each printed line is one line, leading spaces are kept, and nothing is
   escaped or joined. A command that the PDF wrapped over several printed
   lines stays wrapped; unwrapping is the reviewer's choice.
7. **Tables.** GitHub pipe tables. A cell's line breaks become spaces and
   `|` is written `\|`. A table with merged cells, nested tables, or more
   than 20 columns is written as a fenced block of its text in row order,
   so nothing is lost.
8. **Figures.** One line: `![CAPTION](pdf-figure:PAGE:X0,Y0,X1,Y1)`, with
   coordinates as decimal numbers with one digit after the point. Square
   brackets in the caption are escaped. The caption is also kept as the
   paragraph after the figure line if it is longer than 200 characters.
9. **Furniture.** Page headers, footers, and page numbers are left out of
   the Markdown. They stay in the model.
10. **Escaping.** In paragraphs, headings, list items, and cells, a
    character that would start Markdown structure at the start of a line
    (`#`, `-`, `+`, `*`, `>`, a number followed by `.` or `)`) is
    backslash-escaped, as are `` ` ``, `*`, `_`, `[`, `]`, `<` and `\`
    anywhere. Nothing in a code block is escaped.
11. **Characters.** The Latin ligatures U+FB00 to U+FB06 are written as
    their letters. Soft hyphens are dropped. Non-breaking spaces become
    spaces. No other character is changed, and no Unicode normalization is
    applied.
12. **Links.** Not written in version 1. Link text is kept as text.

### 6.1 The conservation rule

This is the library's main guarantee and its most useful test. For every
page, take the characters PDFium reports, leave out generated ones and
whitespace, and apply rule 11. Take the text of every block on that page
(furniture included, table cells included), and leave out whitespace. The
two multisets of characters are equal. Layout analysis may put text in the
wrong block; it may never lose or invent it.

The exceptions are counted, not silent: characters with no Unicode mapping
(`characters_unmapped`), and characters hidden on purpose (section 7.1).

## 7. How it is built

The pipeline is a sequence of stages, each a pure function from one data
structure to the next, each in its own module with its own tests. Every
numeric threshold is a named constant in `reportpdf/tuning.py` with a
comment saying what it was tuned on. The values below are starting points.

```
bytes -> load -> characters and objects per page      (7.1)
      -> lines and their properties                   (7.2)
      -> regions: figures, table grids, shaded boxes  (7.3)
      -> columns and reading order                    (7.4)
      -> furniture across pages                       (7.5)
      -> blocks: paragraphs                           (7.6)
      -> classification: heading, list, code          (7.7)
      -> tables                                       (7.8)
      -> figures and captions                         (7.9)
      -> tags, where present                          (7.10)
      -> Markdown                                     (section 6)
```

### 7.1 Loading

- Open with `pypdfium2.PdfDocument`. Pages are processed one at a time and
  closed, so memory does not grow with page count.
- Per character, from the text page: Unicode, box (`FPDFText_GetCharBox`
  and the loose box), origin, font name and flags
  (`FPDFText_GetFontInfo`), weight, nominal size, matrix
  (`FPDFText_GetMatrix`), angle, fill colour, generated flag, Unicode map
  error flag, and its text object.
- Per page object (recursing into forms to a depth of 8): type, bounds,
  and for paths the fill and stroke colours, draw mode, and segment count;
  for images the pixel size.
- Hidden text is dropped and counted: characters outside the crop box, and
  characters in text rendering mode 3 (invisible) **unless** the page has
  no visible text at all.
- PDFium is not thread-safe. The library holds one module-level lock
  around every PDFium call and says so in its documentation.

### 7.2 Lines

- The effective font size of a character is its nominal size multiplied by
  the vertical scale of its matrix. If that is under 2 or over 200 points,
  use the height of the loose character box. One file in the corpus needs
  this (section 4).
- Characters are grouped into lines by baseline (within 0.3 of the font
  size) and split at horizontal gaps wider than 2.5 times the size, so
  two columns do not merge into one line. Rotated text (angle not near 0)
  forms its own lines and is treated as figure content.
- A space is put between characters when the gap exceeds 0.25 of the
  size, unless PDFium already reports one. Runs of spaces inside a
  monospace line are reconstructed from the gap divided by the font's
  advance width, so column alignment in code survives.
- Each line records: box, dominant size, dominant font, bold and italic
  shares, monospace share, fill colour, and left edge.
- **Monospace** is true for a font if the fixed-pitch flag is set, or its
  name matches a list (Courier, Consolas, Menlo, Monaco, Mono, Lucida
  Console, Source Code, Fira Code, DejaVu Sans Mono, Cascadia, and so on,
  case-insensitive), or the advance widths of its letters and digits in
  this document differ by under 2 percent over at least 20 distinct
  characters.
- **Body size** is the size carrying the most characters in the document,
  outside monospace fonts.

### 7.3 Regions from graphics

Built before text is classified, from page objects only:

- **Rules:** paths that are thin (under 2 points) horizontal or vertical
  strokes or filled rectangles.
- **Shaded boxes:** filled rectangles larger than one text line with a
  fill that is not the page background. Candidates for code blocks, table
  cells, and callouts.
- **Grids:** sets of rules, or adjacent shaded boxes, whose intersections
  form at least 2 rows and 2 columns.
- **Graphic clusters:** image objects and non-rule paths, merged when
  their boxes are within 6 points of each other. A cluster under 40 by 40
  points, or one covering more than 90 percent of the page (a background),
  is dropped. One covering a text line's box by more than half without
  being a shaded box makes that line figure content.

### 7.4 Columns and reading order

- Find vertical gutters by projecting line boxes onto the x axis within
  horizontal bands of the page; a gutter is an empty strip at least 12
  points wide spanning at least 5 lines on both sides. Two or more gutters
  can establish columns with gaps as narrow as 8 points. Full-width elements
  (a title, a wide table, a wide figure) end one band and start the next.
- Order: bands top to bottom; inside a band, columns left to right; inside
  a column, lines top to bottom.
- A sidebar or callout in a shaded box is ordered as a unit at the
  position of its top edge.
- When no gutter is found, the page is one column. This must be the
  result for every page of the six samples that a person would call one
  column; false column splits are worse than missed ones.

### 7.5 Furniture

- Take the lines in the top 10 percent and bottom 10 percent of each
  page. Replace digits by `0`. A normalized text that appears at the same
  vertical position (within 3 points) on at least half the pages, with a
  minimum of 3, is a header or footer. A line there that is only a number,
  or `Page N` or `N of M` in common forms, is a page number.
- Documents of one or two pages have no furniture detection.

### 7.6 Paragraphs

Consecutive lines in a column join into one block when all hold: the same
size within 5 percent, the same monospace state, line spacing within 20
percent of the block's spacing so far, and left edges aligned or the first
line indented. A block ends at a gap larger than 1.4 times the line
spacing, at a region boundary, and at a line much shorter than the column
followed by a line starting with a capital or a list marker. A paragraph
cut by a page or column break is joined when the first part does not end
with sentence punctuation and the second starts in lower case.

### 7.7 Headings, lists, and code

- **Headings.** A block of at most 3 lines and 200 characters, not ending
  in a full stop, that is larger than body size by at least 8 percent, or
  is body size, wholly bold, and has more space above than below. Levels
  come from ranking the distinct heading styles (size, then bold) found in
  the whole document, largest first, capped at 6. Numbering such as `2.1`
  is kept in the text and, where the styles are equal, decides the level
  by its depth. The first page's title is level 1.
- **Lists.** A line starting with a bullet character (`•`, `●`, `○`,
  `▪`, `■`, `◦`, `‣`, `–`, `-`, `*`, and the private-use glyphs symbol
  fonts use for bullets) or with `1.`, `1)`, `(1)`, `a.`, `a)`, `i.` and
  the like, followed by a gap. Continuation lines aligned with the item's
  text belong to the item. Depth comes from the distinct left edges of
  markers. A numbered heading is not a list item: a list needs two or
  more items, or body-size text that is not bold.
- **Code.** A block is code when at least 90 percent of its characters
  are monospace and it is not inside a table grid; or it lies in a shaded
  box and at least half its characters are monospace. Adjacent code lines
  join into one block, even across the gaps that separate paragraphs, when
  they share a shaded box or are closer than 2 line heights. A monospace
  run inside an otherwise proportional paragraph is written as inline code
  with backticks.

### 7.8 Tables

In order of trust:

1. **Ruled tables.** A grid from 7.3 gives cells directly. Text is
   assigned to the cell containing its centre. A cell spanning several
   grid positions is a merged cell.
2. **Shaded tables.** Rows of alternating fill, or a filled header row
   over aligned text: rows from the fills, columns from the gaps as in 3.
3. **Borderless tables.** At least 3 consecutive lines that each split
   into the same number (2 or more) of segments at gaps wider than 1.5
   times the size, with segment left or right edges aligned within 3
   points. Deliberately conservative: a two-column page is not a table,
   and prose with one wide gap is not a table.

The first row is a header when its font is bold or its cells are filled
and the next row is not. A table continued on the next page with the same
column edges is one table, and a repeated header row is dropped once.

### 7.9 Figures and captions

- Each graphic cluster of 7.3 that survives is a figure, with the box of
  the cluster extended to include text lines that lie wholly inside it
  (labels in a diagram). Those lines are the figure's content: they are
  kept in the model for the conservation rule and left out of the
  Markdown.
- A caption is a block directly below, or failing that directly above,
  within 1.5 line heights, that starts with `Figure`, `Fig.`, `Image`,
  `Table`, `Chart`, `Diagram`, or `Source` followed by a number or colon,
  or is a single short line in a smaller or italic style. A `Table N`
  caption next to a detected table belongs to the table and is written as
  a paragraph before it.
- Small repeated images (logos, icons under 40 points, anything that is
  furniture by the rule of 7.5 applied to image boxes) are not figures.
- A full-page image on a page with no visible text is a figure, and the
  page counts in `pages_without_text`.
- The figure line is placed at the figure's position in reading order.

### 7.10 Tags

A tagged PDF states its own structure. It is used, but not trusted
blindly, since tags are often incomplete.

- The structure tree is read with `FPDF_StructTree_GetForPage` and the
  `FPDF_StructElement_*` functions; elements are tied to characters
  through marked content identifiers (`FPDFPageObj_GetMarkedContentID` on
  each character's text object).
- With `use_tags="auto"`, tags are used for a document when at least 80
  percent of its non-furniture characters belong to an element of type
  `P`, `H`, `H1` to `H6`, `L`, `LI`, `LBody`, `Table`, `TR`, `TH`, `TD`,
  `Code`, `Caption`, `Figure`, `BlockQuote`, `TOC`, or `TOCI`.
- When used, tags decide heading levels, list membership, table cells, and
  figure alternative text. The rules still decide everything tags do not
  say: code blocks (browsers tag them `P` or `Div`), furniture, figure
  regions, reading order where the tree's order contradicts the page by a
  wide margin, and all text outside tagged elements.
- With `use_tags="never"`, the tree is ignored. The scorer uses this mode
  to grade the rules against the tags (section 9.3).

### 7.11 Rendering a region

`render_region` validates the box against the page (finite, ordered,
nonempty, inside the page within 1 point), works out the scale that fits
`max_side` and `max_pixels` before allocating anything, renders with
PDFium at no more than 200 dots per inch on a white background, and
returns an RGB image. A box that would need more pixels than the limit at
36 dots per inch raises `LimitExceeded`.

## 8. Limits and safety

The input is untrusted. The first user runs the library in a child process
with a 4 GiB address-space limit and a wall-clock deadline, because PDFium
is native code and a bad file can crash it. The library still bounds
itself:

| Limit (`Limits` field) | Default | On reaching it |
| --- | --- | --- |
| `max_pages` | 500 | `LimitExceeded` before any page is read |
| `max_bytes` | 100 MiB | `LimitExceeded` |
| `max_characters_per_page` | 200,000 | page skipped and counted |
| `max_objects_per_page` | 100,000 | graphics ignored on that page; text kept |
| `max_form_depth` | 8 | deeper forms ignored |
| `max_table_cells` | 20,000 | table written as text |
| `max_output_bytes` | 8 MiB | `LimitExceeded` |

- No stage is worse than `O(n log n)` in characters or objects per page. A
  test builds a page with 100,000 small paths and one with 200,000
  characters and checks conversion finishes within 20 seconds.
- Nothing from the document is logged, printed, or put in an exception
  message. The library configures no logging and emits no warnings.
- The library never follows a link, loads an external resource, runs
  document JavaScript, or writes a file.

## 9. Evaluation

Progress is measured, not judged by eye. The scorer and its data are
built in milestone 0, before any layout rule, so that every later change
has a number attached.

### 9.1 The corpus

- **Seed set:** the six PDFs of appendix A, fetched by
  `tools/fetch_corpus.py` into `corpus/` and verified by SHA-256.
- **Growth:** in milestone 0, add at least 24 more public report PDFs:
  from the same GitHub collection across different years and publishers,
  and from government advisories (CISA, NCSC, FBI). Aim for at least 10
  tagged documents, at least 5 with two-column pages, and at least 10
  with code blocks. Record each URL and hash in `corpus/manifest.toml`.
- The PDFs are other people's copyrighted work. `corpus/` is in
  `.gitignore`; only the manifest, the expectations, and the scores are
  committed.
- **Split:** each document is `dev` or `held_out`, decided by its hash:
  held out when the first byte of the SHA-256 is under 0x55 (about one
  third). The six seed documents are all `dev`. Held-out documents are
  converted and scored only by `tools/score.py --held-out`, at the end of
  a milestone. Their output is not opened, and no rule or threshold is
  changed in response to one of them specifically. They exist to show
  whether the rules generalize.

### 9.2 Synthetic documents

`tests/synthetic/` generates PDFs with exactly known structure, at test
time, with `reportlab` (BSD, a development dependency only). They cover
what the corpus may not, and they are the regression tests:

- headings at three sizes; bold body-size headings; numbered headings;
- nested bulleted and numbered lists with wrapped items;
- code in a monospace font with and without a shaded box, with
  indentation, long lines, and blank lines inside;
- ruled, shaded, and borderless tables; a table across a page break; a
  merged cell;
- a raster image, a vector drawing with text labels, two adjacent images,
  each with and without a caption;
- headers, footers, and page numbers on ten pages;
- two-column pages with a full-width title and a full-width figure;
- pages rotated 90, 180, and 270 degrees; a crop box smaller than the
  media box;
- size set through the text matrix with a nominal size of 1;
- invisible text over an image; text outside the crop box;
- a paragraph and a table split across pages; a hyphenated line end;
- ligatures, soft hyphens, non-breaking spaces, and a font without a
  Unicode mapping.

Each generator returns the PDF bytes and the expected block list. The
test asserts the exact kinds, texts, and order of blocks, and figure boxes
within 3 points.

### 9.3 Tags as ground truth

For each tagged corpus document, the scorer reads the structure tree and
builds reference labels: which characters are heading text and at what
level, which are list items, which are in table cells, and where `Figure`
elements are. It then converts with `use_tags="never"` and compares. This
gives ground truth nobody had to write by hand, on real documents.

Tags are imperfect, so a document whose tags fail a sanity check (under
80 percent coverage, or no heading elements at all) is left out of this
measure and listed.

### 9.4 Written expectations

For every `dev` document, `corpus/expect/NAME.toml` holds checks a person
or agent wrote by reading the rendered pages (render them to PNG and look
at them; do not derive expectations from the converter's own output):

```toml
[[heading]]            # this text is a heading, at this level or any
text = "Initial Access"
level = 2              # optional

[[code]]               # this exact text appears inside one code block
text = 'cmd.exe /c "wmic process call create ..."'

[[verbatim]]           # this exact text appears on one line, anywhere
text = "HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run"

[[order]]              # these phrases appear in this order
phrases = ["Executive Summary", "Technical Analysis", "Indicators of Compromise"]

[[figure]]             # a figure exists overlapping this box by IoU >= 0.5
page = 4
box = [72, 120, 523, 410]
caption_contains = "Figure 3"   # optional

[[table]]              # a table on this page with these header cells
page = 9
header = ["Indicator", "Type", "Description"]

[[absent]]             # furniture: this text is not in the Markdown
text = "TLP:CLEAR"

[[not_heading]]        # a known trap
text = "Note: the actor was observed using"
```

At least 25 checks per seed document and 10 per added `dev` document,
spread over every kind above that the document contains, and including
every code block and every figure in the seed documents. Whitespace in
`code` and `verbatim` texts is compared after collapsing runs of spaces,
except leading spaces.

### 9.5 Metrics

`tools/score.py` prints one table and writes `scores/LATEST.json`:

| Metric | Definition | Source |
| --- | --- | --- |
| `conservation` | share of pages meeting the rule of 6.1 | all documents |
| `expect_pass` | share of written checks that pass, per kind and overall | 9.4 |
| `heading_f1` | precision and recall of heading characters | 9.3 |
| `heading_level` | share of matched headings with the right relative level | 9.3 |
| `list_f1` | precision and recall of list item characters | 9.3 |
| `table_recall` | share of tagged tables found, by box overlap over 0.5 | 9.3 |
| `figure_recall`, `figure_precision` | by box IoU of at least 0.5 | 9.3 and 9.4 |
| `paragraph_ratio` | output paragraphs per tagged `P` element; 1.0 is ideal | 9.3 |
| `seconds_per_page`, `peak_mb` | each conversion in a fresh child process | all documents |
| `failures` | documents that raise or time out at 120 seconds | all documents |

`tools/score.py --compare OLD.json` lists every check and document whose
result changed. A change that makes any `dev` metric worse by more than
one point is not committed without an entry in `PROGRESS.md` saying why
the trade is right.

### 9.6 Changing an expectation

An expectation is changed only when the rendered page shows it is wrong.
The change is its own commit, with the page number and the reason in the
message, and is listed for the next review. Thresholds in section 10 are
changed only by the owner.

## 10. Milestones

Each milestone ends with: all tests passing, `ruff check` and `ruff
format --check` clean, the scorer run on `dev` and on `held_out`, the
scores committed as `scores/M<n>.json`, `PROGRESS.md` updated, and the
review loop of section 11 finished.

Targets are on `dev` unless stated. `held_out` scores are recorded and may
be up to 10 points lower; a larger gap is a finding to investigate, as it
means the rules were fitted to the documents instead of the kind of
document.

### M0. Foundations

Build: repository layout (`src/reportpdf/`, `tests/`, `tools/`, `corpus/`),
`pyproject.toml` with `uv`, the licence test, the corpus fetcher and
manifest, the corpus growth of 9.1, the synthetic generators of 9.2
(tests marked expected-to-fail until their milestone), the scorer of 9.5
with the tag reader it needs, the written expectations of 9.4, and a
trivial converter that emits every line as a paragraph.

Accept when:
- the corpus has at least 30 documents with the mix of 9.1;
- every `dev` document has its expectation file, and the review has
  spot-checked at least 5 of them against rendered pages;
- the scorer runs end to end on the trivial converter and the baseline is
  committed as `scores/M0.json`;
- the licence test passes.

### M1. Characters, lines, coordinates, conservation

Build 7.1, 7.2, the coordinate conversion of 5.2, the model, `to_json`,
the command line, the errors of 5.4, and the limits of section 8.

Accept when:
- `conservation` is 1.00 on every document, `dev` and `held_out`;
- synthetic tests pass for rotation, crop box, matrix-set sizes, invisible
  text, ligatures, and unmapped fonts;
- monospace detection is right for every font in the seed documents (a
  table of font names and verdicts is checked into the tests);
- `failures` is 0.

### M2. Paragraphs, reading order, furniture

Build 7.4 (one column only), 7.5, 7.6, and Markdown rules 1 to 3, 9, 10,
and 11.

Accept when:
- `paragraph_ratio` is between 0.85 and 1.20 on tagged documents;
- `expect_pass` is at least 0.95 for `order`, `verbatim`, and `absent`
  checks;
- no `verbatim` check fails because of a join or an escape;
- output is byte-identical over two runs of every document.

### M3. Headings and lists

Build 7.7 for headings and lists, and Markdown rules 4 and 5.

Accept when:
- `heading_f1` is at least 0.85 and `heading_level` at least 0.80;
- `list_f1` is at least 0.85;
- `expect_pass` is at least 0.90 for `heading` and 1.00 for `not_heading`.

### M4. Code

Build 7.7 for code, the space reconstruction of 7.2, and rule 6.

Accept when:
- `expect_pass` for `code` is at least 0.90, and every failing check has
  its text present verbatim somewhere in the output;
- no heading, list item, or table cell in a tagged document is inside a
  code block;
- synthetic code tests pass, including indentation and blank lines.

### M5. Figures and rendering

Build 7.3 (graphic clusters), 7.9, 7.11, rule 8, and
`parse_figure_reference`.

Accept when:
- `figure_recall` is at least 0.85 and `figure_precision` at least 0.75;
- at least 0.80 of expected captions are attached;
- `render_region` output for 10 expected figures in the seed documents is
  saved under `scores/figures/` and each is visibly the figure (the agent
  looks at each image; the review looks at 3);
- every figure reference the library writes is accepted by
  `parse_figure_reference` and renders.

### M6. Tables

Build the rest of 7.3, 7.8, and rule 7.

Accept when:
- `table_recall` is at least 0.80, and `expect_pass` for `table` is at
  least 0.85;
- no paragraph of a one-column tagged document is inside a table (false
  tables are worse than missed ones);
- synthetic ruled, shaded, borderless, split, and merged-cell tests pass.

### M7. Tags and columns

Build 7.10 and the multi-column part of 7.4.

Accept when:
- with `use_tags="auto"`, no metric on tagged documents is lower than
  with `use_tags="never"`, and `expect_pass` overall is higher or equal;
- synthetic two-column tests pass, and `order` checks pass on every
  two-column `dev` document;
- no one-column page in the seed documents is split into columns.

### M8. Hardening and release candidate

Build: the performance tests of section 8; a mutation fuzz run
(`tools/fuzz.py`: 2,000 mutated copies of corpus files, each converted in
a child process with a 4 GiB limit and a 60 second deadline); the README
with the contract of section 6, the coordinate system, the threading
note, and the child-process advice; a changelog; version `0.1.0`.

Accept when:
- the fuzz run has no Python exception other than those of 5.4, and no
  hang; child crashes inside PDFium are counted and reported, not fixed;
- the median of `seconds_per_page` is under 0.15 and no document takes
  over 30 seconds; `peak_mb` is under 500 for every document;
- overall `expect_pass` is at least 0.90 on `dev`;
- section 12 holds.

## 11. The work loop

### 11.1 Inside a milestone

1. Run the scorer; pick the failing checks or the weakest metric the
   milestone covers.
2. Look at the cause on the page: render it, dump the model with
   `--json`. Find the general reason, not the document's quirk.
3. Change one rule or threshold. Add or extend a synthetic test that
   fails before and passes after.
4. Run the tests and the scorer with `--compare`. Keep the change only if
   the target improves and nothing else drops (9.5).
5. Commit. Repeat until the acceptance criteria hold.

A rule that names a document, a publisher, or a specific string from a
corpus file is not allowed. If only such a rule would pass a check, the
check stays failing and is listed as a known gap.

### 11.2 The review loop

When a milestone's criteria hold, ask Codex to review the milestone's
diff. Codex reviews read-only. With the Claude Code Codex plugin this is
the `codex:codex-rescue` agent, and the prompt must:

- begin with `PROCEED IMMEDIATELY; this message is the go-ahead`;
- tell it to run in the foreground and return its final answer verbatim;
- name the branch and the commit range, and point to this document;
- state the bar, in these words: "Report only material defects that you
  have reproduced, or for which you can give a concrete and likely
  sequence of inputs. Give the reproduction. Do not report style,
  naming, hypothetical edge cases, or improvements."
- ask specifically for: text lost or altered (breaks of 6.1 and of the
  Markdown contract), wrong coordinates, rules fitted to one document,
  tests or expectations weakened to pass, unbounded time or memory on
  hostile input, document content leaking into errors or logs, and
  licence violations.

If no Codex is available, use a fresh reviewing agent that has not seen
the implementation discussion, with the same prompt.

### 11.3 Handling findings

- Reproduce each finding first. Fix it only if it is valid and you
  reproduced it easily. Add a test with the fix.
- A finding that is valid but unlikely, minor, or not reproducible goes
  in `PROGRESS.md` under "Known gaps", unfixed.
- A finding that is wrong is noted with one line of why.
- After fixing, review again, giving Codex the previous findings and the
  fixing commits. The loop ends when a round returns nothing that meets
  the bar. If a third round on one milestone still finds new material
  defects, stop and report (11.5): the design of that stage is probably
  at fault, not its details.

### 11.4 `PROGRESS.md`

Kept current at every commit that changes it:

- the current milestone and what is left in it;
- a table of milestones with date finished, commit, and headline scores
  on `dev` and `held_out`;
- known gaps, each with the document or test that shows it;
- expectations changed, with reasons;
- review rounds: findings fixed, declined, and why;
- anything waiting on the owner.

### 11.5 When to stop and report

- A milestone target is not met after 15 keep-or-discard iterations with
  no improvement in its metric over the last 5. Report the scores, the
  failing checks grouped by cause, and what would be needed; then carry
  on with the next milestone if it does not depend on the missed one.
- A constraint of section 3 cannot be kept.
- A needed PDFium function is missing or wrong in `pypdfium2`.
- Fewer than 30 suitable public documents can be found.
- Three review rounds on one milestone keep finding material defects.

Missing a target is an acceptable outcome when it is reported with
evidence. Passing it by fitting rules to documents, or by loosening the
measure, is not.

## 12. Definition of done

- Milestones 0 to 8 are finished or reported under 11.5.
- `uv run pytest` passes on Python 3.12 and 3.14; ruff is clean.
- `conservation` is 1.00 and `failures` is 0 on the whole corpus.
- The public interface of section 5 exists as written, with type hints
  and docstrings, and `README.md` documents it.
- `scores/M8.json` and `PROGRESS.md` are committed.
- `uv build` produces a wheel that installs into an empty environment and
  converts a seed document with only `pypdfium2` and `pillow` present.
- Nothing has been pushed or published.

## 13. Decisions the owner may change

| Decision | Default used unless told otherwise |
| --- | --- |
| Name | `reportpdf` (check the package index for a clash before publishing) |
| Licence | Apache-2.0 |
| Where it lives | A new git repository beside the first user's, not inside it |
| Hyphens at line ends | Kept (section 6, rule 3) |
| Wrapped command lines | Left wrapped inside code blocks (rule 6) |
| Links | Not written in version 1 |
| `pillow` as a required dependency | Yes; rendering needs an image type |
| Targets in section 10 | As written; they are estimates made before any rule was built |

## Appendix A. Seed corpus

| File | SHA-256 | Pages | Tagged | Notes |
| --- | --- | --- | --- | --- |
| `gh1.pdf` | `df335727fd43f9a33acac859ec6a8b7d1c0c4a719e0ab0df68aadfc99a616b90` | 9 | yes | Browser print of a vendor blog; Georgia body |
| `gh2.pdf` | `c2dca642d74c4a4fe889d472218d70f6ea467179fc1e5186eb94978c60c1ccc6` | 62 | no | Long research report; much Courier New code; 31,521 text objects |
| `gh3.pdf` | `b831f4b371343d0cdae3088ec0b88c733d87b261b4c8df98ba7b68a04cf04e44` | 12 | yes | Browser print; Menlo code blocks; tables |
| `gh4.pdf` | `7a16d6d2939c86b7a8d191209125ce5e1f3f5c8e84af3812e9e0f9dbbed0210a` | 13 | no | Designed vendor report; US Letter |
| `gh5.pdf` | `bbb83691a988feadcc73e33c1a60a5aa5c8659ae6105080aa68405a2cdf3b222` | 21 | no | Browser print; Liberation Mono code |
| `ic3.pdf` | `cc52cb97e7623e4cec977858b36ac64014e2321c6fe6a56506249fca59ce7b61` | 45 | yes | Government advisory; nominal font size 1.0 throughout; many tables; Consolas without the fixed-pitch flag |

Sources:

- `gh1.pdf`: `https://raw.githubusercontent.com/CyberMonitor/APT_CyberCriminal_Campagin_Collections/master/2022/2022.11.02.RomCom_Ukraine_UK/RomCom%20Threat%20Actor%20Abuses%20KeePass%20and%20SolarWinds%20to%20Target%20Ukraine%20and%20Potentially%20the%20United%20Kingdom.pdf`
- `gh2.pdf`: `https://raw.githubusercontent.com/CyberMonitor/APT_CyberCriminal_Campagin_Collections/master/2022/2022.03.23.Kazakhstan_APT/telecom_research_en.pdf`
- `gh3.pdf`: `https://raw.githubusercontent.com/CyberMonitor/APT_CyberCriminal_Campagin_Collections/master/2023/2023.08.24_Flax_Typhoon/Flax%20Typhoon%20using%20legitimate%20software%20to%20quietly%20access%20Taiwanese%20organizations%20_%20Microsoft%20Security%20Blog.pdf`
- `gh4.pdf`: `https://raw.githubusercontent.com/CyberMonitor/APT_CyberCriminal_Campagin_Collections/master/2024/2024.06.24_Chinese_State-Sponsored_Taiwanese/cta-cn-2024-0624.pdf`
- `gh5.pdf`: `https://raw.githubusercontent.com/CyberMonitor/APT_CyberCriminal_Campagin_Collections/master/2022/2022.01.27.APT29_StellarParticle/APT29_StellarParticle-Campaing_CrowdStrike.pdf`
- `ic3.pdf`: `https://www.ic3.gov/Media/News/2024/240207.pdf`

If a file's hash no longer matches, record the new hash in the manifest
and say so in `PROGRESS.md`; do not drop the document.

## Appendix B. Reference counts from the earlier trial

Counted in the Markdown each converter produced. "First attempt" is sixty
lines of rules on `pdfplumber`; "PyMuPDF" is its model-based layout
engine. Neither was checked by a person. PyMuPDF's output must not be
used as an expectation or copied; these numbers only show the scale of
structure present.

| File | Headings (first attempt / PyMuPDF) | List items | Code blocks | Figures |
| --- | --- | --- | --- | --- |
| `gh1.pdf` | 3 / 11 | 0 / 7 | 0 / 0 | 11 / 12 |
| `gh2.pdf` | 16 / 56 | 0 / 32 | 0 / 30 | 116 / 117 |
| `gh3.pdf` | 2 / 31 | 0 / 50 | 0 / 18 | 1 / 1 |
| `gh4.pdf` | 13 / 19 | 8 / 11 | 0 / 3 | 5 / 16 |
| `gh5.pdf` | 0 / 29 | 0 / 59 | 0 / 2 | 7 / 11 |
| `ic3.pdf` | 30 / 76 | 89 / 154 | 0 / 0 | 59 / 13 |
