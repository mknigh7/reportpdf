# reportpdf

Convert born-digital report PDFs (threat intelligence reports, government
advisories, browser prints, Word and InDesign exports) into structured
Markdown with figure regions.

- Rules only: no machine learning, no OCR, no network, no subprocesses.
- Permissive dependencies only: `pypdfium2` (PDFium) and `pillow`.
- Deterministic: the same bytes and options give byte-identical output.
- Nothing lost: every printed character ends up in exactly one block (see
  [Conservation](#conservation)).

Scanned PDFs without a text layer are out of scope: they convert to an
empty result, reported by `counts["pages_without_text"]`.

## Installation

Requires Python 3.12 or later.

```bash
pip install reportpdf
```

To install the latest development version instead:

```bash
pip install git+https://github.com/mknigh7/reportpdf
```

## Command line

```bash
reportpdf report.pdf                       # Markdown to stdout
reportpdf report.pdf --json --no-tags      # document model as JSON, ignoring PDF tags
reportpdf report.pdf --escape structure    # prose written as printed
reportpdf report.pdf --render 3:72,100.5,523,380 figure.png   # render a page region
```

`python -m reportpdf` works the same way. The exit status is 0 on success
and 2 on any error, with the error written to stderr.

## Python

```python
import reportpdf

document = reportpdf.convert(
    "report.pdf",           # a path, or the PDF as bytes
    password=None,
    max_pages=500,
    use_tags="auto",        # "auto" or "never"
    limits=reportpdf.Limits(),
)

document.markdown()                     # str, fully escaped (rule 10)
document.markdown(escape="structure")   # prose and cells as printed
document.pages                          # list[Page]
document.blocks                         # list[Block], in reading order
document.metadata                       # Metadata(title, author, created)
document.counts                         # dict[str, int]
document.to_json()                      # the whole model, for debugging

image = reportpdf.render_region(
    "report.pdf", page=3, box=(72.0, 100.5, 523.0, 380.0),
    max_pixels=16_000_000, max_side=4096, password=None,
)                                       # PIL.Image.Image, RGB, at most 200 dpi

reference = reportpdf.parse_figure_reference("pdf-figure:3:72.0,100.5,523.0,380.0")
reference.page, reference.box           # 3, (72.0, 100.5, 523.0, 380.0)
```

With `use_tags="auto"`, a tagged PDF's structure tree is used when it covers
the document well enough; otherwise layout rules decide.

### The model

- `Page`: `number` (from 1), `width`, `height` (points, as displayed),
  `rotation`.
- `Block`: `kind`, `page`, `box`, `text`, `source` (`"rules"` or `"tags"`:
  what decided the kind), `parts` (every piece of a block continued across
  a page break, with its page and box), and by kind:
  - `heading`: `level` 1 to 6;
  - `paragraph`;
  - `list_item`: `ordered`, `depth` (from 0), `marker` (`None` for a bullet
    drawn as a shape);
  - `code`: `text` keeps line breaks and leading spaces;
  - `table`: `rows` (cells as strings), `header_rows`, `merged` (written as
    text), `dropped_rows` (a header repeated on a continuation page);
  - `figure`: `caption`, `alt` (a tagged figure's alternative text); `text`
    is the text printed inside the figure (labels), left out of Markdown;
  - `furniture`: `role` is `header`, `footer` or `page_number`; left out of
    Markdown.
- `counts`: `pages`, `characters`, `characters_unmapped`, `headings`,
  `paragraphs`, `list_items`, `code_blocks`, `tables`, `figures`,
  `furniture`, `pages_without_text`, `pages_skipped`.

### Coordinates

The model, figure references and `render_region` share one coordinate
system:

- Units are PDF points (1/72 inch).
- The page is the crop box as displayed, after the page's rotation.
- The origin is the top-left corner; x grows right, y grows down.
- A box is `(x0, y0, x1, y1)` with `x0 < x1` and `y0 < y1`.
- Pages are numbered from 1.

## Markdown output

1. **Lines.** The only line end is `\n`. No `\r`, form feed, vertical tab,
   U+0085, U+2028, U+2029 or other control character appears; tab appears
   only inside code blocks.
2. **Blocks** are separated by one empty line. A paragraph, a heading and a
   list item are each one line, however many printed lines they covered.
3. **Joining printed lines**: with one space; after a line-end hyphen, with
   none, and the hyphen is kept. Hyphens are never removed.
4. **Headings**: `#` to `######`; the levels used are contiguous from the
   highest.
5. **Lists**: `- ` for bullets and `1. ` (the printed number) for numbered
   items, nested by four spaces per depth.
6. **Code**: a fenced block whose fence is the shortest run of backticks, at
   least three, longer than any run inside. Each printed line is one line;
   leading spaces are kept; nothing is escaped or joined. A command the PDF
   wrapped stays wrapped.
7. **Tables**: GitHub pipe tables; a cell's line breaks become spaces and
   `|` is written `\|`. A table with merged cells, nested tables, more than
   20 columns or more than `Limits.max_table_cells` cells is written as a
   fenced block of its text in row order.
8. **Figures**: one line, `![CAPTION](pdf-figure:PAGE:X0,Y0,X1,Y1)`, with one
   digit after the point. The caption falls back to the figure's `alt`
   text; `\`, `[` and `]` in it are escaped. A caption longer than 200
   characters is also written as the paragraph after.
9. **Furniture** (page headers, footers, page numbers) is left out.
10. **Escaping**: in paragraphs, headings, list items and cells, a character
    that would start Markdown structure at the start of a line is
    backslash-escaped, as are `` ` ``, `*`, `_`, `[`, `]`, `<` and `\`
    anywhere. Nothing in a code block is escaped. A monospace run inside a
    sentence is written as inline code. Structure mode escapes much less;
    see [below](#structure-mode).
11. **Characters**: the Latin ligatures U+FB00 to U+FB06 are written as their
    letters; soft hyphens are dropped; non-breaking spaces become spaces.
    Nothing else is changed and no Unicode normalization is applied.
12. **Links** are not written; link text is kept as text.

### Structure mode

`markdown(escape="structure")` (`--escape structure` on the command line)
writes text as printed, after rule 11, except in these places:

1. **Paragraphs and list items**: if the text (after the `- ` or `1. `
   that the writer puts before a list item) begins with what CommonMark
   reads as the start of a block, one backslash is inserted:
   - before the first character when the text begins with `#` to
     `######` followed by a space, a tab or the end of the text; with
     `-`, `+` or `*` followed by a space, a tab or the end; with `>`;
     with three or more `-`, `*` or `_` (spaces and tabs between them
     allowed) and nothing else; with three or more `` ` `` or `~`; with
     `<` followed by a letter, `/`, `!` or `?`; or with `[`, any
     characters except `]`, then `]:`;
   - between the digits and the `.` or `)` when the text begins with one
     to nine digits, then `.` or `)`, then a space, a tab or the end
     (`2024.` is written `2024\.`, `1) a` is written `1\) a`).

   Only that one position is touched; nothing later in the text is
   escaped.
2. **Headings**: nothing is escaped; the text follows `#` to `######` and
   a space exactly as printed.
3. **Table cells** (pipe tables): every `|` is written `\|`, and a run of
   backslashes directly before a `|` is doubled (`a\|b` is written
   `a\\\|b`), so the pipe stays inside its cell. Nothing else.
4. **Figure captions**: escaped as in rule 8.
5. **Monospace runs inside a sentence** are wrapped in backticks as inline
   code, with as many backticks as needed. Strip the backticks to get the
   printed text.
6. **Code blocks**, and tables written as a fenced block, are never
   escaped.

So a quoted indicator such as `C:\Windows\NTDS\ntds.dit`, `example[.]org`
or `ins_asi` appears verbatim in the Markdown unless it begins a paragraph
or list item (item 1), contains `|` inside a table cell (item 3), sits in a
figure caption (item 4), or is split by the backticks around a monospace
run (item 5).

The trade-off: `*`, `_`, `[`, `` ` `` and `<` in prose may render as
emphasis, links, code or HTML in a Markdown viewer. Use the default mode
for display and structure mode for search and indexing.

### Conservation

For every page, the characters PDFium reports (leaving out generated ones
and whitespace, after rule 11) are exactly the characters of the blocks on
that page, furniture and figure labels included. Layout may put text in the
wrong block; it never loses or invents text. The exceptions: characters
with no Unicode mapping (counted in `counts["characters_unmapped"]`);
hidden text (outside the crop box, or invisible when the page has visible
text), which is left out and not counted; and the text of pages skipped
for `max_characters_per_page` (counted in `counts["pages_skipped"]`). A
figure's `alt` text comes from the structure tree, not the page, and is
outside this rule.

## Errors

The library raises only subclasses of `reportpdf.Error`:

- `NotAPdf`: the file cannot be read, or is not a PDF PDFium can open.
- `Encrypted`: a password is needed, or the one given is wrong.
- `LimitExceeded`: a limit was reached; its `limit` attribute names it.
- `Damaged`: nothing usable could be read. A single unreadable page is
  skipped and counted in `counts["pages_skipped"]` instead.

Invalid arguments (a page or box outside the document, a malformed figure
reference, an unknown `use_tags` or `escape` value) raise `ValueError`,
and a source that is neither bytes nor a path raises `TypeError`. Exception
messages never contain document text, file names or passwords, so they are
safe to log.

## Limits

| `Limits` field | Default | On reaching it |
| --- | --- | --- |
| `max_pages` | 500 | `LimitExceeded` before any page is read |
| `max_bytes` | 100 MiB | `LimitExceeded` |
| `max_characters_per_page` | 200,000 | page skipped and counted |
| `max_objects_per_page` | 100,000 | graphics ignored on that page; text kept |
| `max_form_depth` | 8 | deeper forms ignored |
| `max_table_cells` | 20,000 | table written as text |
| `max_output_bytes` | 8 MiB | `LimitExceeded` |

`convert(max_pages=...)` and `Limits.max_pages` both apply; the lower wins.

## Untrusted input

PDFium is native code: a crafted file can crash the process or exhaust
memory. reportpdf bounds its own work (no stage is worse than O(n log n)
in characters or objects per page, and the limits above apply), but it
cannot protect the process from PDFium itself. For untrusted input, run
each conversion in a child process, for example
`concurrent.futures.ProcessPoolExecutor` with `max_tasks_per_child=1`, or
`subprocess` running `reportpdf FILE --escape structure`. Give the child:

- an address-space limit (`resource.setrlimit(resource.RLIMIT_AS, ...)`);
  4 GiB is ample, as the test corpus peaks under 130 MB;
- a wall-clock deadline; 60 seconds is ample, as the slowest corpus
  document takes under 3 seconds.

Treat a crash or timeout of the child as a failed conversion.

A typical worker function:

```python
import reportpdf

def to_markdown(data: bytes) -> tuple[str, str | None]:
    """Return (outcome, markdown)."""
    try:
        document = reportpdf.convert(data, use_tags="auto")
    except reportpdf.NotAPdf:
        return "not_a_pdf", None
    except reportpdf.Encrypted:
        return "encrypted", None
    except reportpdf.LimitExceeded as exc:
        return f"too_large:{exc.limit}", None
    except reportpdf.Damaged:
        return "damaged", None
    counts = document.counts
    if counts["pages"] and counts["pages_without_text"] == counts["pages"]:
        return "no_text_layer", None    # a scan: nothing to index
    return "ok", document.markdown(escape="structure")
```

| What happens | Meaning | Retry? |
| --- | --- | --- |
| returns with text | success; check `counts["pages_skipped"]` for pages dropped as unreadable or over `max_characters_per_page` | - |
| returns, every page without text | a scan (out of scope) | no |
| `NotAPdf` | not a PDF | no |
| `Encrypted` | needs a password, or the one given is wrong | only with a password |
| `LimitExceeded` | too large for the limits set | only with higher limits |
| `Damaged` | nothing usable could be read | no |
| `ValueError` | bad argument from the caller | fix the caller |
| any other exception | a bug in reportpdf; please report it | no |
| child dies or passes its deadline | treat the file as hostile or damaged | no |

### Threads

PDFium is not thread-safe. reportpdf holds one module-level lock around
every call it makes into PDFium, so it may be called from several threads,
but no other code in the same process may call PDFium at the same time.

### Side effects

The library opens no socket, starts no process, writes no file, follows no
link, runs no document JavaScript, configures no logging and emits no
warnings.

## Development

The project uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                     # install with dev dependencies
uv run pytest -q                            # tests
uv run ruff check                           # lint
uv run python tools/fetch_corpus.py         # download the evaluation corpus
uv run python tools/score.py --held-out     # score dev and held-out documents
uv build                                    # wheel and sdist in dist/
```

The specification is [`docs/pdf-library-spec.md`](docs/pdf-library-spec.md);
evaluation scores for each milestone are in [`scores/`](scores/), and
changes are listed in [`CHANGELOG.md`](CHANGELOG.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
