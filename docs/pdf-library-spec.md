# reportpdf: design specification

## 1. About this document

This is the design of reportpdf: what it guarantees, how the pipeline
works, and how its quality is measured. `README.md` is the reference for
using the library; where the two overlap they agree, and this document
adds the reasoning and the layout rules.

Most numeric thresholds are named constants in `src/reportpdf/tuning.py`,
which also records what each value was tuned on. The numbers in section 7
are their current values.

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
Both were ruled out. This library fills that gap for one kind of
document.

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
| Licence of the library | Apache-2.0 |
| Licences of dependencies | Permissive only: MIT, BSD, Apache-2.0, HPND, ISC, PSF. No GPL, AGPL, or LGPL, at run time or in the development and test tools |
| Machine learning | None. No `onnxruntime`, `torch`, `numpy`-based models, model files, or remote inference |
| Run-time dependencies | `pypdfium2` 5.0 or later (PDFium bindings, Apache-2.0 or BSD-3) and `pillow` (HPND). Nothing else |
| Network and processes | The library opens no socket and starts no process |
| Python | 3.12 and later; CI runs the tests on 3.12, 3.13 and 3.14 |
| Determinism | The same bytes and options give byte-identical output on every run |
| Source of truth | No code copied or translated from GPL or AGPL projects (PyMuPDF, MuPDF, Poppler, pdftotext). Reading their documentation is fine |

A test (`tests/test_licences.py`) reads the installed distributions'
metadata and fails on any licence outside the allowed list.

## 4. Observations from PDFium

These shaped the design. Measured on 2026-11-11 with
`pypdfium2` 5.14.0 (PDFium 156.0.8076.0) on Python 3.14, on the six seed
reports of appendix A.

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
  Both are handled and covered by synthetic tests.
- Page object counts per sample run from 414 to 31,521 text objects and up
  to 2,590 paths, so per-page work must be near-linear.

## 5. Public interface

```python
import reportpdf

document = reportpdf.convert(
    source,                 # bytes, or a path
    password=None,
    max_pages=500,          # the lower of this and limits.max_pages applies
    use_tags="auto",        # "auto" or "never"
    limits=reportpdf.Limits(),
)
document.markdown()         # str; escape="structure" for verbatim prose (6.2)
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

The command line, `reportpdf` or `python -m reportpdf`, is
`reportpdf FILE [--json] [--no-tags] [--escape all|structure] [--render PAGE:X0,Y0,X1,Y1 OUT.png]`.
It exits with 0 on success and 2 on any error, with the error on stderr.

### 5.1 The document model

```
Page:   number (from 1), width, height (points, as displayed), rotation
Block:  kind, page, box, text, source, parts, plus fields by kind
  kind = heading    level 1..6
       | paragraph
       | list_item  ordered: bool, depth: 0.., marker: str | None
       | code       (text keeps line breaks and leading spaces)
       | table      rows: list[list[str]], header_rows: int,
                    merged: bool, dropped_rows: list[list[str]]
       | figure     caption: str | None, alt: str | None
       | furniture  role: "header" | "footer" | "page_number"
  source = "rules" | "tags"   (what decided the kind)
Part:   page, box, text       (one piece of a block on one page)
```

A block that continues across a page break is one block; `page` and `box`
are those of its first part, and `parts` lists every part. A list item's
`marker` is `None` when its bullet is drawn as a shape. A table's `merged`
means it is written as text (rule 7); `dropped_rows` holds header rows
repeated on a continuation page, left out of `rows` but kept for the
conservation rule. A figure's `text` is the text printed inside it (labels),
and `alt` is a tagged figure's alternative text.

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

A document with no characters on any page converts without error to no
blocks, and `markdown()` returns an empty string. A page whose only text
is invisible (an OCR layer over a scan) keeps that text and still counts
in `pages_without_text`.

### 5.4 Errors

For a problem with the document, the library raises only these, all
subclasses of `reportpdf.Error`:

- `NotAPdf`: the source cannot be read, or is not a PDF PDFium can open.
- `Encrypted`: a password is needed, the one given is wrong, or the
  security handler is not supported.
- `LimitExceeded(limit)`: a limit of section 8 was reached; `limit` names
  it.
- `Damaged`: no page could be read. One unreadable page is skipped and
  counted in `pages_skipped` instead.

Invalid arguments (a page or box outside the document, a malformed figure
reference, an unknown `use_tags` or `escape` value) raise `ValueError`; a
source that is neither bytes nor a path raises `TypeError`.

Error messages never contain document text, file names, or passwords.

## 6. The Markdown contract

`Document.markdown()` produces text under these rules. They exist because
readers cite the output by line number and copy commands from it.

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
   numbered items, nested by four spaces per depth. A number printed as
   `1)` or `(1)` is still written `1. `. An item whose marker is not a
   number (`a.`, `iv.`) is written `- ` followed by the marker as printed.
6. **Code.** A fenced block. The fence is the shortest run of backticks,
   at least three, that is longer than any run inside the block. Inside,
   each printed line is one line, leading spaces are kept, and nothing is
   escaped or joined. A command that the PDF wrapped over several printed
   lines stays wrapped; unwrapping is the reviewer's choice.
7. **Tables.** GitHub pipe tables. A cell's line breaks become spaces and
   `|` is written `\|`. A table with merged cells, nested tables, rows of
   unequal length, more than 20 columns, or more than
   `Limits.max_table_cells` cells is written as a fenced block of its text,
   one row per line with cells separated by ` | `, so nothing is lost.
8. **Figures.** One line: `![CAPTION](pdf-figure:PAGE:X0,Y0,X1,Y1)`, with
   coordinates rounded outward to one digit after the point. Without a
   caption, a tagged figure's alternative text is used. `\`, `[` and `]`
   in the caption are escaped. The caption is also kept as the paragraph
   after the figure line if it is longer than 200 characters.
9. **Furniture.** Page headers, footers, and page numbers are left out of
   the Markdown. They stay in the model.
10. **Escaping.** In paragraphs, headings, list items, and cells, a
    character that would start Markdown structure at the start of a line
    (`#`, `-`, `+`, `*`, `>`, `~~~`, a number followed by `.` or `)`) is
    backslash-escaped, as are `` ` ``, `*`, `_`, `[`, `]`, `<` and `\`
    anywhere. Nothing in a code block is escaped. A monospace run inside a
    sentence is written as inline code, with as many backticks as needed,
    and is not escaped. Section 6.2 describes the alternative mode.
11. **Characters.** The Latin ligatures U+FB00 to U+FB06 are written as
    their letters. Soft hyphens are dropped. Non-breaking spaces become
    spaces. No other character is changed, and no Unicode normalization is
    applied.
12. **Links.** Not written. Link text is kept as text.

The output ends with one `\n`, unless it is empty.

### 6.1 The conservation rule

This is the library's main guarantee and its most useful test. For every
page, take the characters PDFium reports, leave out generated ones and
whitespace, and apply rule 11. Take the text of every block on that page
(furniture included, table cells included), and leave out whitespace. The
two multisets of characters are equal. Layout analysis may put text in the
wrong block; it may never lose or invent it.

The exceptions:

- characters with no Unicode mapping, counted in `characters_unmapped`;
- characters hidden on purpose (section 7.1), which are left out and not
  reported in `counts`;
- every character of a page skipped for `max_characters_per_page`, which
  shows only as `pages_skipped`.

A figure's `alt` text comes from the structure tree, not the page, and is
outside this rule.

### 6.2 Structure mode

`markdown(escape="structure")` exists for callers that search the
Markdown for printed strings, such as indicators of compromise. It writes
text as printed, after rule 11, and escapes only:

- in a paragraph or list item, the one character that would make
  CommonMark start a block at the beginning of the text (a heading,
  bullet, quote, thematic break, fence, HTML block, link reference
  definition, or a number followed by `.` or `)`);
- in a table cell, `|`, with any backslashes directly before it doubled;
- in a figure caption, `\`, `[` and `]`, as in rule 8.

Heading text is written exactly as printed. Monospace runs are still
written as inline code. The cost is that `*`, `_`, `[`, `` ` `` and `<` in
prose may render as formatting in a Markdown viewer; the default mode is
for display.

## 7. How it is built

The pipeline is a sequence of stages, each in its own module with its own
tests. Stages run in order over the whole document and annotate shared
line objects (furniture, figure content, column, shading) for the stages
after them. The values below are the current thresholds; most are named
constants in `tuning.py`.

```
bytes -> load: characters and objects per page               (7.1)
      -> lines and their properties                          (7.2)
      -> furniture across pages                              (7.5)
      -> body size; drawn bullets and shaded boxes           (7.2, 7.3)
      -> ruled tables, and tagged tables where tags are used (7.8, 7.10)
      -> graphic clusters: figures                           (7.3, 7.9)
      -> columns and reading order                           (7.4)
      -> borderless tables                                   (7.8)
      -> paragraphs, joined across columns and pages         (7.6)
      -> classification: heading, list, code                 (7.7)
      -> tags applied, where used                            (7.10)
      -> captions; figures and tables placed in order        (7.9)
      -> Markdown                                            (section 6)
```

Ruled tables and figures are found before columns, so a table's columns
are never taken for page columns.

### 7.1 Loading

- Open with PDFium through `pypdfium2`. Each PDFium page is closed after
  it is read; the characters and objects of every page are kept for
  layout, which works over the whole document.
- Per character, from the text page: Unicode, box (`FPDFText_GetCharBox`
  and the loose box), origin, font name and flags
  (`FPDFText_GetFontInfo`), weight, nominal size, matrix
  (`FPDFText_GetMatrix`), angle, fill colour, generated flag, Unicode map
  error flag, and its text object.
- Per page object (recursing into forms to a depth of 8): type, bounds,
  and for paths the fill and stroke colours, draw mode, and segment count;
  for images the pixel size.
- Hidden text is dropped: characters whose centre is outside the crop box,
  and characters in text rendering mode 3 or 7 (invisible) **unless** the
  page has no visible text at all, in which case that text is kept (an
  OCR layer over a scan).
- PDFium is not thread-safe. The library holds one module-level lock
  around every PDFium call and says so in its documentation.

### 7.2 Lines

- The effective font size of a character is its nominal size multiplied by
  the vertical scale of its matrix. If that is under 2 or over 200 points,
  use the height of the loose character box. One file in the corpus needs
  this (section 4).
- Characters are grouped into lines by baseline (within 0.3 of the font
  size) and split at horizontal gaps wider than 2.5 times the size, so two
  columns do not merge into one line. A gap over 1 size also splits when
  the characters on either side are not neighbours in content order (two
  columns or table cells, not one sentence). Wide gaps inside one
  monospace text object never split.
- A piece of at most 6 characters, under 0.85 of a neighbouring line's
  size and inside its height, is a superscript or subscript and joins that
  line.
- Rotated characters (more than 10 degrees from horizontal) form their own
  lines, by text object. They become figure content when a figure covers
  them; otherwise they follow the page's upright text and are never
  headings.
- A space is put between characters when the gap exceeds 0.25 of the
  size. A space PDFium reports counts only when the glyphs around it are
  at least 0.03 sizes apart (a zero-width space is not printed). Runs of
  spaces inside a monospace line are reconstructed from the gap divided by
  the font's advance width, so column alignment in code survives.
- Each line records: box, dominant size, dominant font, bold and italic
  shares, monospace share, fill colour, and left edge.
- **Monospace** is true for a font if the fixed-pitch flag is set, or its
  name matches a list (Courier, Consolas, Menlo, Monaco, Mono, Lucida
  Console, Source Code, Fira Code, Cascadia, and so on, case-insensitive),
  or the advance widths of its letters and digits in this document differ
  by under 2 percent over at least 20 distinct characters.
- **Body size** is the size, rounded to half a point, carrying the most
  characters in the document, outside monospace fonts.

### 7.3 Regions from graphics

Built from page objects:

- **Rules:** paths that are thin (under 2 points) horizontal or vertical
  strokes or filled rectangles.
- **Shaded boxes:** axis-aligned filled rectangles at least 1.2 body sizes
  tall and 40 points wide, with a fill that is not white (any channel
  under 250) and covering at most 90 percent of the page. They decide
  which monospace lines join into one code block (7.7).
- **Drawn bullets:** a small shape (at most 8 points a side and 0.8 of the
  line's size) just left of a line's text makes that line a list item.
- **Grids:** sets of rules, or adjacent filled boxes of one colour, whose
  edges form at least 2 rows and 2 columns; also stacks of horizontal
  rules with no verticals, whose columns come from the text (7.8).
- **Graphic clusters:** image objects and non-rule paths, merged when
  their boxes are within 6 points of each other. Left out of clustering:
  paths that draw nothing visible, rules, objects inside tables, and a
  filled box-like path (a rectangle, or at most 64 segments) that holds
  text, which is a box behind text, not a picture. A cluster is dropped
  when it is under 40 points on both sides, under 20 points thick either
  way, a single coloured bar (under 40 points thick and at least 8 times
  as long), or covers more than 90 percent of a page that has visible
  text (a background). Two raster images at least 40 points a side that
  overlap by less than 15 percent on both axes (touching at a corner) stay
  separate.

### 7.4 Columns and reading order

- Lines already marked as furniture, figure content or table cells are
  left out of column finding.
- Find vertical gutters by projecting line boxes onto the x axis within
  horizontal bands of the page; a gutter is an empty strip at least 12
  points wide spanning at least 5 lines on both sides. Two or more gutters
  can establish columns with gaps as narrow as 8 points. Each column must
  be at least a quarter of the band's width and hold at least 5 lines
  lying wholly inside it that fill at least 60 percent of its width.
- A figure or table at least half as wide as the page's text ends one
  band and starts the next.
- Order: header furniture first; then bands top to bottom; inside a band,
  columns left to right; inside a column, lines top to bottom; then
  rotated text and footer furniture.
- When no gutter is found, the page is one column. False column splits
  are worse than missed ones.

### 7.5 Furniture

- Take the lines in the top 10 percent and bottom 10 percent of each
  page. Replace digits by `0`. A normalized text that appears at the same
  vertical position (within 3 points) on at least half the pages, with a
  minimum of 3, is a header or footer; every line in the band with that
  text and a size within 5 percent is then furniture.
- A line in the band that is only a page number is furniture on any page.
  Page numbers include a bare number or roman numeral, `Page N`,
  `N of M`, `N/M`, `- N -`, `p. N` and `pg N`.
- Documents of one or two pages have no header and footer detection.

### 7.6 Paragraphs

Consecutive lines in a column join into one block when all hold: the same
size within 5 percent, the same monospace state, horizontal overlap with
the line before, and left edges aligned (within 2 points) or the first
line indented by at most 4 sizes. A hanging indent continues after a list
marker, or without one when the first line reaches the column edge (a
bibliography entry). Once a block has two lines, later lines align with
the second.

A block ends:

- at its second line, when the gap is larger than 1.4 times the
  document's usual line spacing for that size;
- from its third line on, when the spacing departs by more than 20
  percent from the block's recent spacing;
- after a line that ended short, when the next line starts with a
  capital, a digit or a list marker, or changes weight or slant. "Short"
  means the next line's first word would have fitted in the room left;
- at a line that starts with a list marker or a drawn bullet;
- for monospace lines, at the edge of a shaded box.

A paragraph cut by a column or band break may continue in any of the last
6 blocks (a sidebar can sit between its two parts); across a page break,
only into the next page's first block. It is joined when the first part
does not end with sentence punctuation (`.`, `!`, `?`, `:`, `;`, a
closing quote or bracket) and the second starts in lower case, or when the
second starts with a capital in the same style and the first ends on an
article, preposition or conjunction. A part that starts with a list
marker never joins. Code blocks always join across a page break.

### 7.7 Headings, lists, and code

- **Headings.** A block of at most 3 lines and 200 characters, that
  - does not end in `.` or `:`, start with a quote mark, contain dot
    leaders, lack letters, start like a caption, or start with a bullet;
  - is not half monospace or rotated, and does not share its row with
    other text;
  - and is either at least 8 percent larger than the prose size (the
    largest size carrying a tenth of the text in blocks longer than 3
    lines), or bold and 8 percent larger than body size, or bold, body
    size, and with at least as much space above as below (within 1
    point).

  Levels come from ranking the distinct heading styles (size, then bold),
  largest first, capped at 6. The title is the largest heading on the
  first page with a heading, if that is page 1 or 2; its style is level 1,
  and two consecutive title-sized lines of one style (at least 1.5 body
  sizes, less than a line apart) are one title. A style used fewer than 3
  times that is larger than a frequent style takes that style's level, so
  one-off front-matter styles do not push the sections down; a style
  found only on the title page counts as one-off. Numbering such as `2.1`
  is kept in the text. Within one style, its depth splits the level; and
  when at least two headings are numbered at depth 1 and some deeper,
  numbering sets the level of every numbered heading, whatever its style.
- **Lists.** A line starting with a bullet character (`•`, `●`, `○`,
  `▪`, `■`, `◦`, `‣`, `–`, `—`, `-`, `*`, `·`, `►`, `➢`, `✓` and others,
  plus the private-use glyphs symbol fonts use for bullets; `o` and `§`
  only when set in a different font from the text), or with a number,
  letter or roman numeral (to `x`) followed by `.` or `)`, or in
  parentheses, followed by a gap; or a line with a drawn bullet (7.3).
  Continuation lines aligned with the item's text belong to the item.
  Depth comes from the distinct left edges of markers (within 3 points).
  A bulleted block is always a list item. A numbered block is a list item
  when it is one of two or more adjacent items, or is body size and not
  bold, or cannot be a heading and has the previous or next number within
  15 blocks at the same indent. A line led by a list marker in a
  proportional font is a list item, not code, even inside a shaded box.
- **Code.** A block is code when at least 90 percent of its characters
  are monospace and it is not inside a table grid; or all its lines lie in
  one shaded box and at least half its characters are monospace. Code
  lines join into one block, even across the gaps that separate
  paragraphs, when they share a shaded box, or when both are mostly
  monospace, closer than 2 line heights, and neither crosses into or out
  of a shaded box. A monospace run inside an otherwise proportional
  paragraph is written as inline code with backticks.

### 7.8 Tables

In order of trust:

1. **Ruled tables.** A grid from 7.3 gives cells directly. Text is
   assigned to the cell containing its centre. A cell spanning several
   grid positions is a merged cell. Filled boxes of one colour are merged
   and their edges join the rules, so a shaded table is a ruled table.
2. **Tables ruled only across.** A stack of horizontal rules with no
   verticals, or one or two rules drawn only between rows, gives the rows;
   the columns are text starts after gaps over 0.8 sizes that recur in at
   least half the rows (within 3 points). It is rejected when more than
   10 percent of text runs cross a column edge. A table ruled only between
   rows also needs text against each rule, every row full, and no other
   text within 0.6 sizes of its outer rows.
3. **Borderless tables.** At least 3 consecutive lines, at most 2.5 sizes
   apart, that each split into the same number (2 or more) of segments at
   gaps wider than 1.5 times the size, with segment left or right edges
   aligned within 3 points. Monospace lines, list items and lines in
   multi-column bands are left out. Deliberately conservative: a
   two-column page is not a table, and prose with one wide gap is not a
   table.

A drawn grid is not a table when more than 30 percent of its text runs
cross a column edge (prose in a box), when fewer than 2 rows have two
filled cells, when it covers 90 percent of the page both ways, or when it
has at most 3 rows and half its filled cells hold 5 lines or more (a page
laid out in boxes). A first row that is one cell across the table is its
title, written as a paragraph before it. A ruled row holding several
records is split where every filled cell starts a line at least 1.8 sizes
below its previous line. A grid inside another makes the outer one
merged.

The first row is a header when its font is bold or its cells are filled
and the next row is not. A table that ends its page joins the table that
starts the next page (furniture aside) when the column edges match and the
second has no title row; a repeated header row is dropped once and kept in
`dropped_rows`.

### 7.9 Figures and captions

- Each graphic cluster of 7.3 that survives is a figure. A text line the
  figure covers by more than half is a label: the figure's content, kept
  in the model for the conservation rule and left out of the Markdown.
  Heading-size lines, and body-size lines of 60 characters or more, are
  not labels; and a figure holding more than 8 body-size lines is a
  background, whose lines go back to the text.
- A caption is a block directly below, or failing that directly above,
  that overlaps the figure horizontally and either starts with `Figure`,
  `Fig.`, `Image`, `Table`, `Chart`, `Diagram`, `Source` or `Exhibit`
  followed by a number, a roman numeral or a colon, within 4 line heights;
  or is a single line of at most 160 characters, smaller than body size or
  italic, within 1.5 line heights.
- Tables take no caption. A `Table N` paragraph directly after its table
  on the same page is written before it.
- Figures in the top or bottom 10 percent of the page, repeated at the
  same position on at least half the pages (minimum 3), are furniture
  (logos), not figures.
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
- When used, tags promote a block to heading or list item when at least
  half its characters are tagged so; they never demote what the rules
  found. Each heading style takes the level most of its tagged headings
  carry, below the rules' title. List depth still comes from the rules.
- A tagged table is built when every character of the lines it touches is
  in one of its `TD` or `TH` cells and it has at least 2 rows and 2
  columns. Spanning cells make it merged. It replaces a rule table that
  overlaps it by more than 0.3 IoU.
- A figure takes the alternative text of a `Figure` element overlapping
  it by at least 0.3 IoU.
- The rules decide everything else: reading order, code blocks (browsers
  tag them `P` or `Div`), furniture, figure regions, and all text outside
  tagged elements.
- With `use_tags="never"`, the tree is ignored. The scorer uses this mode
  to grade the rules against the tags (section 9.3).

### 7.11 Rendering a region

`render_region` validates the box against the page (finite, ordered,
nonempty, inside the page within 1 point, and clipped to it), works out
the scale that fits `max_side` and `max_pixels` before allocating
anything, renders with PDFium at no more than 200 dots per inch on a white
background, and returns an RGB image. A box that would need more pixels
than the limit at 36 dots per inch raises `LimitExceeded`. It always
applies the default `max_bytes` limit to its source.

## 8. Limits and safety

The input is untrusted. PDFium is native code and a bad file can crash
it, so callers should run each conversion in a child process with an
address-space limit (4 GiB is ample) and a wall-clock deadline; the README
says how. The library still bounds itself:

| Limit (`Limits` field) | Default | On reaching it |
| --- | --- | --- |
| `max_pages` | 500 | `LimitExceeded` before any page is read |
| `max_bytes` | 100 MiB | `LimitExceeded` |
| `max_characters_per_page` | 200,000 | page skipped and counted |
| `max_objects_per_page` | 100,000 (counted through nested forms) | graphics ignored on that page; text kept |
| `max_form_depth` | 8 | deeper forms ignored |
| `max_table_cells` | 20,000 | table written as text |
| `max_output_bytes` | 8 MiB | `LimitExceeded` from `markdown()` |

`convert(max_pages=...)` and `Limits.max_pages` both apply; the lower
wins. In tagged mode, a tagged table over `max_table_cells` is left to the
rules instead.

- No stage is worse than `O(n log n)` in characters or objects per page. A
  test builds a page with 100,000 small paths and one with nearly 200,000
  characters and checks conversion finishes within 20 seconds.
- Nothing from the document is logged, printed, or put in an exception
  message. The library configures no logging and emits no warnings.
- The library never follows a link, loads an external resource, runs
  document JavaScript, or writes a file.

## 9. Evaluation

Quality is measured, not judged by eye. The scorer and its data were
built before any layout rule, so that every change has a number attached.

### 9.1 The corpus

- 43 public report PDFs: the six seed documents of appendix A, more from
  the same GitHub collection across different years and publishers, and
  government advisories (CISA, NCSC, NSA and FBI, ANSSI). They include
  tagged documents, two-column pages, and code blocks. Each URL and
  SHA-256 is recorded in `corpus/manifest.toml`; `tools/fetch_corpus.py`
  downloads them into `corpus/pdf/` and verifies each hash.
- The PDFs are other people's copyrighted work and are not committed; only
  the manifest, the expectations, and the scores are.
- **Split:** each document is `dev` (33) or `held_out` (10), as assigned
  in the manifest. The first held-out set was chosen by hash (first byte
  of the SHA-256 under 0x55); it was later moved to `dev` and ten new
  documents were chosen by hand. Held-out documents are scored only by
  `tools/score.py --held-out`, which reports them as aggregates. Their
  output is not opened, and no rule or threshold is changed in response
  to one of them specifically. They exist to show whether the rules
  generalize.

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

There are at least 25 checks per seed document and 10 per other `dev`
document (999 in all), spread over every kind above that the document
contains, and including every code block and every figure in the seed
documents. `corpus/expect/README.md` describes the tools for writing
them. Whitespace in
`code` and `verbatim` texts is compared after collapsing runs of spaces,
except leading spaces.

### 9.5 Metrics

`tools/score.py` converts each document in a fresh child process (4 GiB
address-space limit, 120-second deadline), prints one table, and writes
`scores/LATEST.json`:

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
result changed. `--twice` also checks that output is byte-identical over
two runs, and `--mode auto` scores with tags used. A change that makes any
`dev` metric worse by more than one point needs a stated reason.

### 9.6 Changing an expectation

An expectation is changed only when the rendered page shows it is wrong.
The change is its own commit, with the page number and the reason in the
message. A rule that names a document, a publisher, or a specific string
from a corpus file is not allowed: if only such a rule would pass a check,
the check stays failing as a known gap.

## 10. Development history

The library was built in milestones, each scored on `dev` and `held_out`
before it was accepted. The scores of each are in `scores/`.

| Milestone | Scope | Scores |
| --- | --- | --- |
| M0 | Corpus, expectations, scorer, a trivial converter as baseline | `M0.json` |
| M1 | Characters, lines, coordinates, conservation, errors, limits | `M1.json` |
| M2 | Paragraphs, one-column reading order, furniture | `M2.json` |
| M3 | Headings and lists | `M3.json` |
| M4 | Code blocks | `M4.json` |
| M5 | Figures, captions, rendering | `M5.json` |
| M6 | Tables | `M6.json` |
| M7 | Tags and multi-column pages | `M7.json`, `M7-auto.json` |
| M8 | Hardening: performance tests, fuzzing, README; version 0.1.0 | `M8.json`, `M8-auto.json`, `fuzz.json` |
| M9 | Fixes from a review of 0.1.0 | `M9.json` |
| M10 | New held-out set and the fixes it showed; version 0.2.0 | `heldout-v1-final.json`, `M10-baseline.json`, `M10.json` |

Every milestone kept `conservation` at 1.00 and `failures` at 0 on the
whole corpus. The fuzz run converted 2,000 mutated corpus files, each in a
child process with a 4 GiB limit and a 60-second deadline
(`tools/fuzz.py`), with no exception outside section 5.4 and no hang.
`render_region` crops made to check figures are kept out of the
repository (`scores/figures/` is ignored), as they are cut from other
people's reports.

## 11. Design decisions

| Decision | Choice |
| --- | --- |
| Licence | Apache-2.0 |
| Hyphens at line ends | Kept (section 6, rule 3); a wrong guess would alter identifiers |
| Wrapped command lines | Left wrapped inside code blocks (rule 6); unwrapping is the reader's choice |
| Links | Not written (rule 12) |
| `pillow` as a required dependency | Yes; rendering needs an image type |
| Reading order in tagged documents | Always from the rules (7.10); tag order is often wrong in browser prints |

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
rather than dropping the document.
