"""Every numeric threshold of the layout rules, named in one place.

Each value starts at the figure given in the specification
(docs/pdf-library-spec.md, section 7). A value changed after measurement
says what it was tuned on.
"""

# --- 7.1 Loading -----------------------------------------------------------
# Effective sizes outside this range fall back to the loose box height (7.2).
MIN_PLAUSIBLE_SIZE = 2.0
MAX_PLAUSIBLE_SIZE = 200.0
# Cosine of the largest angle from horizontal at which text counts as upright
# (cos 10 degrees).
UPRIGHT_COSINE = 0.985
# Paths with more segments than this are never tested for being rectangles.
MAX_RECT_SEGMENTS = 12
# Advance widths cached per font (distinct characters).
MAX_ADVANCES_PER_FONT = 2000
# Bounds on walking a structure tree (hostile input).
MAX_TAG_ELEMENTS = 200_000
MAX_TAG_DEPTH = 64

# --- 7.2 Lines -------------------------------------------------------------
# Characters share a line when their baselines differ by under this share of
# the font size.
BASELINE_TOLERANCE = 0.3
# A horizontal gap wider than this many font sizes splits a line.
LINE_SPLIT_GAP = 2.5
# A smaller gap also splits a line when the characters on either side are not
# neighbours in content order: two columns or table cells, not one sentence.
# Tuned on ic3 page 2, whose callout column sits 28 points from the body.
LINE_SPLIT_GAP_UNORDERED = 1.0
# A line of at most this many characters, smaller than a neighbouring line
# by this ratio and inside its height, is a superscript or subscript of it.
SCRIPT_MAX_CHARS = 6
SCRIPT_SIZE_RATIO = 0.85
# A gap wider than this share of the size becomes a space.
SPACE_GAP = 0.25
# A space PDFium reports counts only when the glyphs around it are at least
# this share of the size apart (zero-width spaces are not printed).
REPORTED_SPACE_MIN_GAP = 0.03
# Monospace by widths: letters and digits differ by under this share...
MONO_WIDTH_SPREAD = 0.02
# ...over at least this many distinct characters.
MONO_MIN_DISTINCT = 20
# Font names that are monospace whatever their flags say (case-insensitive).
MONO_NAME_PATTERNS = (
    "courier",
    "consolas",
    "menlo",
    "monaco",
    "mono",
    "lucida console",
    "lucidaconsole",
    "lucida sans typewriter",
    "lucidasanstypewriter",
    "source code",
    "sourcecode",
    "fira code",
    "firacode",
    "cascadia",
    "inconsolata",
    "andale",
    "hack-",
    "roboto mono",
    "robotomono",
    "jetbrains",
    "ibmplexmono",
    "ibm plex mono",
    "sfmono",
    "sf mono",
    "ocr-a",
    "ocra",
    "fixedsys",
    "terminal",
    "typewriter",
    "pt mono",
    "ptmono",
    "ubuntu mono",
    "ubuntumono",
    "liberationmono",
    "nimbusmono",
    "freemono",
    "letter gothic",
    "lettergothic",
    "prestige",
    "anonymous pro",
)

# --- 7.3 Regions -----------------------------------------------------------
# A rule is a path thinner than this, horizontal or vertical.
RULE_MAX_THICKNESS = 2.0
# A fill with every channel at or above this (0-255) is white: the page.
WHITE_LEVEL = 250
# Shaded boxes narrower than this are not regions; at most this many per page.
SHADE_MIN_WIDTH = 40.0
MAX_SHADED_BOXES = 2000
# Graphic objects closer than this merge into one cluster.
CLUSTER_MERGE_DISTANCE = 6.0
# Clusters smaller than this on both sides are dropped (icons, bullets).
CLUSTER_MIN_SIDE = 40.0
# Two large raster images sharing less than this fraction along both axes
# meet only at a corner; edge-aligned tiles still form a single figure.
RASTER_CORNER_SHARE = 0.15
# Clusters covering more than this share of the page are backgrounds.
CLUSTER_MAX_PAGE_SHARE = 0.9
# A cluster covering a text line's box by more than this share makes the
# line figure content (unless the cluster is a shaded box).
FIGURE_LINE_COVER = 0.5
# Clustering works on a grid of cells this many points wide; a box spanning
# more cells than CLUSTER_MAX_CELLS is compared with every box; a cell with
# more than CLUSTER_MAX_PER_CELL boxes chains them; at most
# CLUSTER_MAX_MERGE clusters are merged pairwise afterwards.
CLUSTER_CELL = 50.0
CLUSTER_MAX_CELLS = 400
CLUSTER_MAX_PER_CELL = 200
CLUSTER_MAX_MERGE = 2000
# In a crowded cell, each box is compared with this many next boxes in x order.
CLUSTER_NEIGHBOURS = 8
# A cluster thinner than this in either direction is a bar, a border or a
# button-like decoration, not a figure (tuned on ic3 page 7: 48 by 13 point
# boxes behind links).
FIGURE_MIN_THICKNESS = 20.0
# A body-size line at least this long over a picture is prose on a background,
# not a label of the figure.
FIGURE_LABEL_MAX_CHARS = 60
# A figure holding more body-size lines than this is a background (tuned on
# eset-apt-activity-q2-2023 page 23, a slide drawn over a large shape).
FIGURE_MAX_BODY_LINES = 8
# A filled path with at most this many segments holding text is a box behind
# it (rounded boxes behind inline code in gh5 page 8 have 53).
BOXLIKE_MAX_SEGMENTS = 64
# One plain filled rectangle under CLUSTER_MIN_SIDE thick and at least this
# many times longer is a coloured bar (ncsc-svr-ttps pages 9 and 10).
BAR_MIN_RATIO = 8.0
# A filled box whose text spans at least this share of its width is a box
# behind text; so is one within CELL_TOUCH points of another text-holding box.
# 0 until table grids (M6) can be set apart: at 0.5, diagram nodes holding a
# short label became pictures, but so did shaded table cells (precision on
# dev fell from 0.77 to 0.71, on held_out from 0.88 to 0.54).
TEXT_BOX_SPAN = 0.0
CELL_TOUCH = 2.0
# A filled box holding at least this many lines (or monospace text) is a box
# behind text, however little of its width the text spans.
TEXT_BOX_MIN_LINES = 3
# Attaching rules to pictures compares at most this many pairs per page.
# 0 (off) until table borders (M6) can be told from diagram connectors.
RULE_ATTACH_WORK = 0
# Checking whether a box holds text scans at most this many line centres.
HOLDS_TEXT_SCAN = 400

# --- 7.4 Columns -----------------------------------------------------------
GUTTER_MIN_WIDTH = 12.0
NARROW_GUTTER_MIN_WIDTH = 8.0
GUTTER_MIN_LINES = 5
# A figure or table at least this share of the text's width ends a band.
WIDE_BLOCK_SHARE = 0.5
# Each column of a split is at least this share of the band's width...
COLUMN_MIN_SHARE = 0.25
# ...and holds at least GUTTER_MIN_LINES lines filling this share of it.
COLUMN_FILL = 0.6
# Bands are searched over at most this many rows from each start.
MAX_BAND_ROWS = 300

# --- 7.5 Furniture ---------------------------------------------------------
FURNITURE_BAND = 0.10
FURNITURE_Y_TOLERANCE = 3.0
FURNITURE_MIN_SHARE = 0.5
FURNITURE_MIN_PAGES = 3

# --- 7.6 Paragraphs --------------------------------------------------------
SAME_SIZE_TOLERANCE = 0.05
SPACING_TOLERANCE = 0.20
PARAGRAPH_GAP_FACTOR = 1.4
# Left edges within this many points count as aligned.
LEFT_ALIGN_TOLERANCE = 2.0
# A line shorter than this share of the column is "much shorter".
SHORT_LINE_SHARE = 0.8
# Decisions about a block look back over at most this many of its lines, so
# grouping stays linear in the number of lines.
LOOKBACK_LINES = 8
# After a column or band break, a paragraph cut short may continue from any of
# this many recent blocks (a sidebar can sit between its two parts).
REJOIN_WINDOW = 6

# --- 7.7 Headings, lists, code ---------------------------------------------
HEADING_MAX_LINES = 3
HEADING_MAX_CHARS = 200
HEADING_SIZE_RATIO = 1.08
# A size carrying at least this share of the paragraph text is a body size;
# a heading that is not bold must be larger than every body size.
BODY_SIZE_MIN_SHARE = 0.1
# A bold body-size heading has more space above than below; browser prints
# space blocks evenly, so equal within this many points counts (tuned on
# blackberry-costaricto and asert-donot, both browser prints).
HEADING_SPACE_SLACK = 1.0
MAX_HEADING_LEVEL = 6
# A heading style used fewer times than this, larger than the first style used
# this often, takes that style's level (one-off front matter headings).
HEADING_STYLE_MIN_USES = 3
# Consecutive headings this much larger than body size and of one style, less
# than a line apart, are one title printed over two blocks.
TITLE_SIZE_RATIO = 1.5
# List markers whose left edges differ by less than this share a depth.
LIST_DEPTH_TOLERANCE = 3.0
# A bullet drawn as a shape: at most this many points on a side, at most this
# share of the line's size, its centre at most this many sizes left of the text.
BULLET_MAX_SIDE = 8.0
BULLET_MAX_SHARE = 0.8
BULLET_MAX_GAP = 2.5
# Shapes are bucketed in cells this wide; at most this many kept per cell, and
# a line looks at most at BULLET_MAX_CELLS cells.
BULLET_CELL = 10.0
BULLET_MAX_PER_CELL = 64
BULLET_MAX_CELLS = 64
# Numbered items with consecutive numbers within this many blocks are a list.
LIST_SIBLING_WINDOW = 15
CODE_MONO_SHARE = 0.9
CODE_MONO_SHARE_SHADED = 0.5
CODE_JOIN_LINE_HEIGHTS = 2.0
# Bounds on reconstructed blank lines and indentation inside a code block.
MAX_CODE_BLANK_LINES = 3
MAX_CODE_INDENT = 80

# --- 7.8 Tables ------------------------------------------------------------
# A segment at least this long can be a rule; a box with both sides this long
# contributes its edges as rules.
RULE_MIN_LENGTH = 4.0
# Segments closer than this cross; edges closer than GRID_EDGE_MERGE are one
# edge; an inner edge is drawn when rules cover GRID_COVER of it.
GRID_TOLERANCE = 2.0
GRID_EDGE_MERGE = 2.0
GRID_COVER = 0.5
# Filled boxes of one colour this close are merged before taking edges.
FILL_MERGE = 1.0
# Empty grid rows or columns narrower than this are slivers between a border
# and inset shading, and are dropped.
GRID_SLIVER = 12.0
# A drawn grid is not a table when more than this share of the text segments
# inside it (runs between wide gaps) cross a column edge: prose does.
GRID_MAX_CROSSING = 0.3
# Rules of one stack are at most this far apart (a tall row).
MAX_ROW_HEIGHT = 150.0
# In a table ruled only across, text segments split at gaps over this many
# sizes, and their recurring starts are the columns (gh3 page 11).
TEXT_COLUMN_GAP = 0.8
# Text columns are rejected when more than this share of text segments run
# across a column edge (prose under decorative rules, gh5 page 7).
TEXT_COLUMN_CROSSING = 0.1
# A grid of at most three rows where half the filled cells hold this many
# lines or more lays out prose (slide or web page boxes), not a table.
LAYOUT_CELL_LINES = 5
# A grid this large a share of the page both ways lays out the page.
LAYOUT_PAGE_SHARE = 0.9
# A shade on one line, at most this many lines tall, whose words span at
# least HIGHLIGHT_HUG of its width, is an inline highlight, not a cell.
HIGHLIGHT_MAX_LINES = 1.6
HIGHLIGHT_HUG = 0.8
# Bounds on grid work per page (hostile input).
MAX_RULE_SEGMENTS = 20_000
MAX_GRID_WORK = 2_000_000
MAX_GRID_CELLS = 100_000
# Pages with more separate grids than this get no ruled tables (hostile).
MAX_GRIDS_PER_PAGE = 500
# A grid is a table when at least this many rows have two filled cells.
TABLE_MIN_FILLED_ROWS = 2
# A table ruled only between its rows has no text within this many sizes
# above or below its outer rows (prose lines sit a leading apart).
SEPARATOR_MIN_GAP = 0.6
# A ruled row holds several records (key and value frames) when every filled
# cell starts a line on one baseline at least this many font sizes below the
# cell's line before it. Wrapped cell text sits at 1.2 to 1.5 sizes.
ROW_SPLIT_PITCH = 1.8
# Borderless rows of one table are at most this many sizes apart.
BORDERLESS_ROW_GAP = 2.5
BORDERLESS_MIN_ROWS = 3
BORDERLESS_GAP = 1.5
BORDERLESS_ALIGN = 3.0
MAX_PIPE_TABLE_COLUMNS = 20

# --- 7.9 Figures -----------------------------------------------------------
CAPTION_DISTANCE_LINES = 1.5
# A caption starting "Figure N" may be this many line heights away (a source
# line between figure and caption, as in asert-donot).
CAPTION_FAR_LINES = 4.0
# A caption without "Figure N" is one short line at most this long.
CAPTION_SHORT_CHARS = 160
FIGURE_CAPTION_INLINE_MAX = 200

# --- 7.10 Tags -------------------------------------------------------------
TAG_COVERAGE = 0.8
# A block takes a kind from its tags when this share of its characters agree.
TAG_MAJORITY = 0.5
# A tagged table replaces a rule table overlapping it by this IoU.
TAG_TABLE_OVERLAP = 0.3

# --- 7.11 Rendering --------------------------------------------------------
MAX_RENDER_DPI = 200.0
MIN_RENDER_DPI = 36.0
