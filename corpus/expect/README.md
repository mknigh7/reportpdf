# Written expectations

One TOML file per `dev` document, `NAME.toml`, holding checks written by a
person or agent **by reading the rendered pages** (spec section 9.4). Never
derive a check from the converter's output (`python -m reportpdf`, the
scorer's dumps, `scores/`): the checks exist to grade that output.

## Tools

All run from the repository root with `uv run python ...`:

- `tools/render_pages.py NAME --pages 1-4 --grid --out DIR` renders pages to
  PNG with a red grid every 50 points, labelled in points. Coordinates are
  the library's: points, top-left origin of the page as displayed, x right,
  y down. At the default scale 1.5, one point is 1.5 pixels.
- `tools/page_text.py NAME PAGE [--images]` prints PDFium's raw text layer
  of the page (not the converter's output) so exact strings can be copied,
  and with `--images` the boxes of the page's raster images in points.
- `tools/render_box.py NAME PAGE X0 Y0 X1 Y1 OUT.png` renders a box, to
  confirm that a figure box you wrote really frames the figure.

## Check kinds

```toml
[[heading]]            # this text is a heading, at this level or any
text = "Initial Access"
level = 2              # optional; 1 = document title, 2 = top sections, ...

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

How each is matched (tools/score.py):

- Text is compared after collapsing runs of spaces (leading spaces of code
  lines are kept). Markdown escapes and inline-code backticks are removed
  outside code blocks before matching, so write text as printed.
- `heading`: some heading's text equals the check text, or contains it when
  the check text is at least 12 characters. Give the heading's full printed
  text, including any numbering such as `2.1`.
- `code`: the text is a substring of one code block. Use one printed line,
  or a distinctive part of one.
- `verbatim`: the text is a substring of one Markdown line. A paragraph is
  one line, so a phrase inside one paragraph qualifies; a phrase spanning
  two paragraphs, list items or table cells does not.
- `order`: each phrase occurs (as for `verbatim`) after the previous one.
- `figure`: some figure on that page has IoU >= 0.5 with the box. A figure
  is a picture: screenshot, photo, diagram, chart, drawn illustration. Not a
  logo in a header or footer, not an icon, not a decorative background or
  rule, not a table of text.
- `table`: some table on the page has a header row whose cells equal the
  given cells (after collapsing spaces).
- `absent`: the text does not occur anywhere in the Markdown. Use page
  headers, footers, page numbers, and running titles; choose a string that
  does not also occur in the body text.
- `not_heading`: no heading's text starts with this text.

## Quantity

- Seed documents (`gh1` to `gh5`, `ic3`): at least 25 checks, spread over
  every kind the document contains, including **every code block and every
  figure** in the document.
- Other `dev` documents: at least 10 checks, spread over the kinds present.
- Prefer checks that a careless converter would fail: wrapped paragraphs,
  hyphenated words at line ends, headings with numbers, commands with odd
  characters, figures with captions, tables whose header is bold.
