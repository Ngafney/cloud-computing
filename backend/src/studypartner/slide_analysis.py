"""Deck pre-analysis: which slides need a full explanation, and which are "builds"?

This runs once per lecture, before any model call (handlers/process.py stores
the result as `analysis.json` next to the slides). Every page gets a
`slide_kind`:

    title        the first slide, when it only carries a title, names, a date
    section      a short heading and nothing else (a section divider)
    filler       "Questions?", "Thank you", an agenda / outline, a blank page
    incremental  an "animation build": the previous slide again, plus a little
    content      everything else, and everything we are not sure about

title / section / filler slides get a fixed one-line note instead of a model
call, and incremental slides get a short "what is new" explanation. Both lose
something when the guess is wrong, so every rule here is conservative: a slide
with a picture, a diagram, math, bullets or full sentences is never treated as
low-content, and a build must keep the previous slide's heading and (almost)
all of its words.

Two cheap sources are combined:

  * text      lines with their font size and position (PyMuPDF "dict" text)
  * a visual  each page rendered as a tiny grayscale image (about 96 px), so
    a build that only adds a drawn shape, a highlight or a picture is caught
    too, and two slides that merely share words are not mistaken for a build.

The thresholds live in config.py. The `reason` and `signals` of a slide are
labels and numbers only (never slide text), so they are safe to log.
"""
from __future__ import annotations

import math
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Set, Tuple

import pymupdf

from . import pdf as pdf_tools
from .config import Config

ANALYSIS_VERSION = 1

SLIDE_KINDS = ("title", "section", "filler", "content", "incremental")
LOW_CONTENT_KINDS = ("title", "section", "filler")

# Fixed parts of the heuristics (the tunable thresholds are in Config).
TOP_MARGIN = 0.08                 # header zone: top 8 % of the page height
BOTTOM_MARGIN = 0.88              # footer zone: bottom 12 %
BOILERPLATE_SHARE = 0.6           # a margin line on this share of the pages is a header/footer
BOILERPLATE_MIN_PAGES = 3
BASELINE_EXTRA_DRAWINGS = 2       # vector shapes allowed on top of what every page has
TOP_HEADING_BAND = 0.22           # a heading this high up is a content slide's title line
RULE_MAX_THICKNESS = 0.025        # a vector shape this slim (share of the page height) is a rule
TITLE_MAX_LINES = 8
TITLE_MAX_LINE_WORDS = 12
SECTION_MAX_LINES = 3
SECTION_MAX_LINE_WORDS = 8
SUBTITLE_MAX_WORDS = 6            # a line under a section heading: "Chapter 4", a name, a date
AGENDA_MAX_LINES = 14
AGENDA_MAX_LINE_WORDS = 10
SENTENCE_MIN_WORDS = 4            # a line this long that ends with "." is a sentence, not a heading
SAME_TEXT_ENOUGH_WORDS = 8        # identical text this long: a small visual change is a build
MIN_INK_PIXELS = 8
MAX_LINES_PER_PAGE = 400
BUDGET_SECONDS = 20.0             # a normal deck takes well under a second; see analyse_deck
MAX_STORED_LINES = 12
MAX_STORED_LINE_CHARS = 200
MAX_NEW_TEXT_CHARS = 2000

_SPACES_RE = re.compile(r"\s+")
_DIGITS_RE = re.compile(r"\d+")
_NOT_PLAIN_RE = re.compile(r"[^a-z0-9& ]+")
_BULLET_CHARS = "•◦▪▫■□●○‣⁃∙·➢➤►▶▸✓✔❖§*-–—"
_BULLET_RE = re.compile(
    r"^\s*(?:[" + re.escape(_BULLET_CHARS) + r"\uf000-\uf8ff]|o(?=\s)|\(?\d{1,2}[.)]|\(?[a-zA-Z]\))(?:\s+|$)"
)
_EDGE_PUNCTUATION = " \t.,;:!?()[]{}\"'“”‘’«»…" + _BULLET_CHARS
_PAGE_NUMBER_RE = re.compile(
    r"^(?:slide|page|folie|seite|p|s)?[\s.#]*\d{1,3}(?:\s*(?:/|of|von|de|sur)\s*\d{1,3})?$"
)
_CLOSING_RE = re.compile(
    r"^(?:"
    r"(?:any |more |further |your )?questions(?: (?:and|&|or) (?:answers|comments|discussion))?"
    r"|q ?(?:&|and) ?a"
    r"|thank you(?: very much| all| everyone)?(?: for (?:your |the )?(?:attention|listening|time|coming))?"
    r"|thanks(?: a lot| everyone| all)?(?: for (?:your |the )?(?:attention|listening|time|coming))?"
    r"|many thanks"
    r"|the end|end|fin"
    r"|that s all(?: folks)?|thats all(?: folks)?"
    r"|see you next (?:week|time|lecture|class)"
    r"|(?:\d+ ?(?:min|mins|minute|minutes) )?(?:coffee |short |lunch )?break"
    r"|fragen|vielen dank(?: f[uü]r ihre aufmerksamkeit)?|danke(?: sch[oö]n)?"
    r"|merci(?: beaucoup)?|gracias|preguntas"
    r")$"
)
_AGENDA_RE = re.compile(
    r"^(?:"
    r"(?:lecture |course |talk |presentation |class |today s |todays )?(?:agenda|outline)(?: for today)?"
    r"|contents|table of contents|plan for today|today s plan|todays plan|roadmap|road map"
    r")$"
)
_REGION_ROWS = ("upper", "middle", "lower")
_REGION_COLUMNS = ("left", "centre", "right")


@dataclass
class _Line:
    text: str          # as on the slide, whitespace tidied
    key: str           # normalised for comparing two slides
    size: float        # largest font size on the line
    y: float           # vertical centre: 0 = top of the page, 1 = bottom
    x: float
    words: int         # tokens that contain a letter or a digit
    bullet: bool
    box: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)   # x0, y0, x1, y1 as page fractions


@dataclass
class _Page:
    number: int
    readable: bool = True                                  # False when the text could not be extracted
    lines: List[_Line] = field(default_factory=list)      # everything, top to bottom
    core: List[_Line] = field(default_factory=list)       # without page numbers, headers, footers
    images: List[Tuple[Any, ...]] = field(default_factory=list)   # (key, area fraction)
    large_images: int = 0
    drawings: int = 0
    rules: List[Tuple[float, float, float, float]] = field(default_factory=list)   # slim lines and bars
    thumb: bytes = b""
    thumb_size: Tuple[int, int] = (0, 0)
    own_ink: Optional[float] = None    # share of pixels drawn by this slide, text and template aside
    tokens: List[Tuple[str, str]] = field(default_factory=list)   # (normalised, original)
    heading_key: str = ""


# --- reading one page --------------------------------------------------------

def _tidy(text: str) -> str:
    return _SPACES_RE.sub(" ", text.replace("\x00", "")).strip()


def _line_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = _BULLET_RE.sub("", text, count=1)
    return _SPACES_RE.sub(" ", text).strip()


def _plain(key: str) -> str:
    """Letters, digits and '&' only: 'Questions?!' -> 'questions'."""
    return _SPACES_RE.sub(" ", _NOT_PLAIN_RE.sub(" ", key.replace("’", "'").replace("'", " "))).strip()


def _line_tokens(text: str) -> List[Tuple[str, str]]:
    """(normalised, original) word tokens of one line; bullet markers are dropped."""
    tokens = []
    for original in unicodedata.normalize("NFKC", text).split():
        stripped = original.lower().strip(_EDGE_PUNCTUATION)
        if stripped:
            tokens.append((stripped, original))
        elif original.strip(_BULLET_CHARS + " \t") and not all(0xF000 <= ord(c) <= 0xF8FF for c in original):
            tokens.append((original, original))          # a symbol such as "=" or "+"
    return tokens


def _read_lines(page: "pymupdf.Page") -> Optional[List[_Line]]:
    """The text lines of a page, top to bottom; None when the text cannot be extracted."""
    width = max(1.0, float(page.rect.width))
    height = max(1.0, float(page.rect.height))
    left, top = float(page.rect.x0), float(page.rect.y0)
    try:
        # TEXTFLAGS_TEXT: text only. The default for "dict" would also copy every picture.
        blocks = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT).get("blocks", [])
    except Exception:
        return None
    lines: List[_Line] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for raw in block.get("lines", []):
            spans = raw.get("spans") or []
            text = _tidy("".join(str(span.get("text") or "") for span in spans))
            if not text:
                continue
            x0, y0, x1, y1 = raw.get("bbox", (0.0, 0.0, 0.0, 0.0))
            tokens = _line_tokens(text)
            lines.append(_Line(
                text=text,
                key=_line_key(text),
                size=max((float(span.get("size") or 0.0) for span in spans), default=0.0),
                y=min(1.0, max(0.0, ((y0 + y1) / 2.0 - top) / height)),
                x=float(x0),
                words=sum(1 for norm, _ in tokens if any(c.isalnum() for c in norm)),
                bullet=bool(_BULLET_RE.match(text)),
                box=((x0 - left) / width, (y0 - top) / height, (x1 - left) / width, (y1 - top) / height),
            ))
        if len(lines) >= MAX_LINES_PER_PAGE:
            break
    lines.sort(key=lambda line: (round(line.y, 3), line.x))
    return lines


def _read_images(page: "pymupdf.Page") -> List[Tuple[Any, ...]]:
    """(identity, area fraction) of every image that is big enough to matter."""
    area = max(1.0, abs(page.rect.width * page.rect.height))
    found = []
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception:
        return found
    for info in infos:
        x0, y0, x1, y1 = info.get("bbox", (0, 0, 0, 0))
        fraction = abs((x1 - x0) * (y1 - y0)) / area
        if fraction >= pdf_tools.MIN_IMAGE_AREA_FRACTION:
            identity = (int(info.get("xref") or 0), round(x0), round(y0), round(x1), round(y1))
            found.append((identity, fraction))
    return found


def _thumbnail(page: "pymupdf.Page", max_px: int) -> Tuple[bytes, Tuple[int, int]]:
    """The page as a tiny grayscale image: one byte per pixel, row by row."""
    try:
        zoom = max_px / max(page.rect.width, page.rect.height, 1.0)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
        samples = bytes(pixmap.samples)
        if pixmap.stride != pixmap.width:      # padded rows: keep the pixels only
            samples = b"".join(samples[row * pixmap.stride: row * pixmap.stride + pixmap.width]
                               for row in range(pixmap.height))
        return samples, (pixmap.width, pixmap.height)
    except Exception:
        return b"", (0, 0)


def _read_page(page: "pymupdf.Page", number: int, cfg: Config, text_only: bool = False) -> _Page:
    """Everything the rules need to know about one page.

    `text_only` skips the vector shapes and the tiny picture. Without them the
    page can be neither "plain" nor part of a build, so it stays `content`.
    """
    result = _Page(number=number)
    lines = _read_lines(page)
    result.readable = lines is not None       # an unreadable page is never called "blank"
    result.lines = lines or []
    if text_only:
        return result
    result.images = _read_images(page)
    result.drawings, result.rules = _read_drawings(page)
    result.thumb, result.thumb_size = _thumbnail(page, cfg.analysis_thumb_px)
    return result


def _read_drawings(page: "pymupdf.Page") -> Tuple[int, List[Tuple[float, float, float, float]]]:
    """(number of vector shapes, boxes of the slim ones).

    A slim horizontal or vertical shape is a rule: an accent line under a
    heading, a separator, a thin bar. Templates use them for decoration, so
    they do not count as a diagram. Their boxes are page fractions.
    """
    try:
        paths = page.get_cdrawings()
    except Exception:
        return 0, []
    width = max(1.0, float(page.rect.width))
    height = max(1.0, float(page.rect.height))
    left, top = float(page.rect.x0), float(page.rect.y0)
    rules = []
    for path in paths:
        try:
            x0, y0, x1, y1 = path["rect"]
        except (KeyError, TypeError, ValueError):
            continue
        if min(abs(x1 - x0), abs(y1 - y0)) <= RULE_MAX_THICKNESS * height:
            rules.append(((min(x0, x1) - left) / width, (min(y0, y1) - top) / height,
                          (max(x0, x1) - left) / width, (max(y0, y1) - top) / height))
    return len(paths), rules


# --- deck-level clean-up -------------------------------------------------------

def _in_margin(line: _Line) -> bool:
    return line.y <= TOP_MARGIN or line.y >= BOTTOM_MARGIN


def _repeated(counts: Counter, pages: int) -> Set[Any]:
    if pages < BOILERPLATE_MIN_PAGES:
        return set()
    need = max(BOILERPLATE_MIN_PAGES, math.ceil(BOILERPLATE_SHARE * pages))
    return {key for key, count in counts.items() if count >= need}


def _ink(thumb: bytes, delta: int) -> Set[int]:
    """Indexes of the thumbnail pixels that differ from the page's background colour."""
    if not thumb:
        return set()
    background = Counter(thumb).most_common(1)[0][0]
    return {index for index, value in enumerate(thumb) if abs(value - background) > delta}


def _template(pages: List[_Page]) -> List[Optional[int]]:
    """Per thumbnail pixel: the grey value that most pages share there, or None.

    A template (background, bars, a logo) is drawn identically on every page,
    so its pixels have exactly the same value on most pages. Content that only
    happens to sit at the same spot on several slides does not.
    """
    thumbs = [page.thumb for page in pages if page.thumb]
    if len(thumbs) < BOILERPLATE_MIN_PAGES or len({page.thumb_size for page in pages}) != 1:
        return []
    need = max(BOILERPLATE_MIN_PAGES, math.ceil(BOILERPLATE_SHARE * len(pages)))
    template: List[Optional[int]] = []
    for column in zip(*thumbs):
        if column.count(column[0]) >= need:          # the usual case: (almost) every page agrees
            template.append(column[0])
            continue
        value, count = Counter(column).most_common(1)[0]
        template.append(value if count >= need else None)
    return template


def _text_pixels(page: _Page) -> Set[int]:
    """Thumbnail pixels covered by text lines and by rules (with one pixel of slack all round)."""
    width, height = page.thumb_size
    covered: Set[int] = set()
    for x0, y0, x1, y1 in [line.box for line in page.lines] + page.rules:
        for y in range(max(0, int(y0 * height) - 1), min(height, int(math.ceil(y1 * height)) + 1)):
            row = y * width
            covered.update(range(row + max(0, int(x0 * width) - 1),
                                 row + min(width, int(math.ceil(x1 * width)) + 1)))
    return covered


def _strip_boilerplate(pages: List[_Page], cfg: Config) -> None:
    """Fill `core`, `tokens`, `heading_key`, `large_images` and `own_ink` for every page.

    Headers and footers (a margin line that repeats on most pages, page numbers
    aside) and page numbers are not slide content. Neither is a picture that
    sits at the same place on most pages, nor anything most pages draw in
    exactly the same way at the same spot: that is the template. What a slide
    draws beyond its text, its rules (slim lines) and the template is its
    `own_ink`: a diagram, a sketch, a logo of its own.
    """
    line_counts: Counter = Counter()
    image_counts: Counter = Counter()
    for page in pages:
        line_counts.update({_DIGITS_RE.sub("#", line.key) for line in page.lines if _in_margin(line)})
        image_counts.update({identity for identity, _ in page.images if identity[0] > 0})
    boilerplate = _repeated(line_counts, len(pages))
    template_images = _repeated(image_counts, len(pages))
    template = _template(pages)
    delta = cfg.analysis_pixel_delta

    for page in pages:
        page.core = [
            line for line in page.lines
            if not (_in_margin(line) and (
                _PAGE_NUMBER_RE.match(line.key) or _DIGITS_RE.sub("#", line.key) in boilerplate))
        ]
        page.tokens = [token for line in page.core for token in _line_tokens(line.text)]
        page.large_images = sum(1 for identity, _ in page.images if identity not in template_images)
        top = _top_heading(page.core)
        page.heading_key = top.key if top else ""
        if page.thumb:
            own = _ink(page.thumb, delta) - _text_pixels(page)
            if template:
                own = {i for i in own if template[i] is None or abs(page.thumb[i] - template[i]) > delta}
            page.own_ink = len(own) / len(page.thumb)


def _top_heading(core: List[_Line]) -> Optional[_Line]:
    """The top-most line in the largest font: the slide's heading."""
    if not core:
        return None
    largest = max(line.size for line in core)
    return next(line for line in core if line.size >= largest - 0.5)


def _split_heading(core: List[_Line]) -> Tuple[str, List[str]]:
    """(heading, other lines) for display.

    The heading is the top-most line in the largest font, plus the next line
    when a long heading was wrapped onto it.
    """
    top = _top_heading(core)
    if top is None:
        return "", []
    index = core.index(top)
    taken = {index}
    if index + 1 < len(core) and abs(core[index + 1].size - top.size) <= 0.5 and len(core) > 2:
        taken.add(index + 1)
    heading = " ".join(core[i].text for i in sorted(taken))[:MAX_STORED_LINE_CHARS]
    others = [line.text[:MAX_STORED_LINE_CHARS] for i, line in enumerate(core) if i not in taken]
    return heading, others[:MAX_STORED_LINES]


# --- low-content slides --------------------------------------------------------

def _is_sentence(line: _Line) -> bool:
    return line.words >= SENTENCE_MIN_WORDS and line.text.rstrip().endswith((".", ";"))


def _is_subtitle(line: _Line) -> bool:
    """A short line that may sit under a heading without being content of its own."""
    return line.words <= SUBTITLE_MAX_WORDS and not line.text.rstrip().endswith("?")


def _has_math(text: str) -> bool:
    """Any sign of a formula. '|' and '~' are left out: headings use them as separators."""
    signals = pdf_tools.analyse_text(text)
    return signals["math_symbols"] - text.count("|") - text.count("~") > 0


def _low_content(page: _Page, is_first: bool, baseline_drawings: int,
                 cfg: Config) -> Optional[Tuple[str, str]]:
    """(slide_kind, reason) when the page clearly carries nothing to teach, else None."""
    core = page.core
    words = sum(line.words for line in core)
    max_drawings = max(cfg.lowcontent_max_drawings, baseline_drawings + BASELINE_EXTRA_DRAWINGS)
    # "Plain": no picture, no diagram, nothing drawn beyond the words and the deck's template.
    plain = (page.large_images == 0 and page.drawings <= max_drawings
             and page.own_ink is not None and page.own_ink <= cfg.lowcontent_max_ink)

    if not page.readable:
        return None
    if not core:
        return ("filler", "blank") if plain else None
    text = "\n".join(line.text for line in core)
    if words == 0 or _has_math(text) or pdf_tools.analyse_text(text)["garbled_ratio"] >= pdf_tools.GARBLED_RATIO:
        return None

    has_bullets = any(line.bullet for line in core)
    longest = max(line.words for line in core)

    # "Questions?", "Thank you": the words say it all, a decorative picture does not matter.
    if words <= cfg.section_max_words and len(core) <= SECTION_MAX_LINES and not has_bullets:
        closing = [bool(_CLOSING_RE.match(_plain(line.key))) for line in core]
        if any(closing) and all(is_closing or _is_subtitle(line) for line, is_closing in zip(core, closing)):
            return "filler", "closing slide"

    if not plain:
        return None

    top = _top_heading(core)
    if top is not None and _AGENDA_RE.match(_plain(top.key)) and words <= cfg.agenda_max_words \
            and len(core) <= AGENDA_MAX_LINES and longest <= AGENDA_MAX_LINE_WORDS \
            and not any(_is_sentence(line) for line in core):
        return "filler", "agenda"

    if has_bullets or top is None or any(_is_sentence(line) for line in core):
        return None
    # A heading at the very top with more lines under it is the layout of a content slide.
    # Title and section slides put their heading in the middle, or carry nothing else.
    heading_layout = len(core) == 1 or top.y >= TOP_HEADING_BAND
    if not heading_layout:
        return None
    if is_first:
        if words <= cfg.title_max_words and len(core) <= TITLE_MAX_LINES \
                and longest <= TITLE_MAX_LINE_WORDS:
            return "title", "first slide with little text"
        return None
    smaller = [line for line in core if line.size < top.size - 0.5]
    if words <= cfg.section_max_words and len(core) <= SECTION_MAX_LINES \
            and longest <= SECTION_MAX_LINE_WORDS and all(_is_subtitle(line) for line in smaller):
        return "section", "short heading only"
    return None


# --- animation builds ----------------------------------------------------------

def _visual_diff(previous: bytes, current: bytes, width: int, delta: int) -> Tuple[float, float, str]:
    """Compare two thumbnails of the same size.

    Returns (changed, preserved, region): the share of pixels that differ, the
    share of the previous slide's "ink" (pixels that are not its background
    colour) that is still unchanged, and where the change is, in words.
    """
    total = len(previous)
    if not total or total != len(current) or width < 1:
        return 1.0, 0.0, ""
    background = Counter(previous).most_common(1)[0][0]
    changed = ink = ink_kept = 0
    x_min = y_min = total
    x_max = y_max = -1
    for index, (before, after) in enumerate(zip(previous, current)):
        differs = abs(before - after) > delta
        if differs:
            changed += 1
            x, y = index % width, index // width
            x_min, x_max = min(x_min, x), max(x_max, x)
            y_min, y_max = min(y_min, y), max(y_max, y)
        if abs(before - background) > delta:
            ink += 1
            if not differs:
                ink_kept += 1
    preserved = ink_kept / ink if ink >= MIN_INK_PIXELS else 1.0
    region = ""
    if changed:
        height = max(1, total // width)
        if (x_max - x_min + 1) > 0.6 * width and (y_max - y_min + 1) > 0.6 * height:
            region = "across most of the slide"
        else:
            column = min(2, int(3 * ((x_min + x_max) / 2.0) / width))
            row = min(2, int(3 * ((y_min + y_max) / 2.0) / height))
            region = "centre" if (row, column) == (1, 1) else f"{_REGION_ROWS[row]} {_REGION_COLUMNS[column]}"
    return changed / total, preserved, region


def _new_text(previous: _Page, current: _Page, added: int) -> str:
    """The text that the current slide adds to the previous one."""
    remaining = Counter(line.key for line in previous.core)
    new_lines = []
    for line in current.core:
        if remaining[line.key] > 0:
            remaining[line.key] -= 1
        else:
            new_lines.append(line.text)
    if sum(len(_line_tokens(line)) for line in new_lines) > added + 2 + added // 4:
        # Existing lines were re-wrapped or extended, so they look new as a whole.
        # Compare word by word instead and keep only what was inserted.
        before = [norm for norm, _ in previous.tokens]
        after = [norm for norm, _ in current.tokens]
        runs = []
        matcher = SequenceMatcher(None, before, after, autojunk=False)
        for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
            if tag in ("insert", "replace"):
                runs.append(" ".join(original for _, original in current.tokens[j1:j2]))
        new_lines = runs
    return "\n".join(new_lines)[:MAX_NEW_TEXT_CHARS].strip()


def _build(previous: _Page, current: _Page, cfg: Config) -> Optional[Dict[str, Any]]:
    """Details of the build if `current` is `previous` plus something new, else None."""
    if not previous.thumb or previous.thumb_size != current.thumb_size:
        return None
    if not (previous.readable and current.readable):
        return None
    before = Counter(norm for norm, _ in previous.tokens)
    after = Counter(norm for norm, _ in current.tokens)
    words_before, words_after = sum(before.values()), sum(after.values())
    common = sum((before & after).values())
    removed, added = words_before - common, words_after - common
    if words_before == 0 and words_after > 0:
        return None                                   # text appears from nothing: a new slide
    kept = common / words_before if words_before else 1.0
    if kept < cfg.incremental_min_kept:
        return None
    if words_before and previous.heading_key != current.heading_key:
        return None                                   # a build keeps its heading

    changed, preserved, region = _visual_diff(
        previous.thumb, current.thumb, current.thumb_size[0], cfg.analysis_pixel_delta)
    signals = {
        "kept": round(kept, 3), "added_words": added, "removed_words": removed,
        "changed": round(changed, 4), "preserved": round(preserved, 3),
    }
    result = {"new_text": "", "visual_only": False, "duplicate": False, "change_region": region,
              "signals": signals}

    if added == 0 and removed == 0 and changed < cfg.incremental_min_change:
        result.update(reason="same as previous slide", duplicate=True, change_region="")
        return result
    if changed > cfg.incremental_max_changed:
        return None                                   # (almost) the same words, but it looks different
    # What the previous slide showed must still be there. Plenty of shared text proves that
    # by itself (and survives the text being re-wrapped); with only a few words, the picture
    # has to prove it, or two sketches under the same heading would pass for a build.
    if preserved < cfg.incremental_min_preserved and words_before < SAME_TEXT_ENOUGH_WORDS:
        return None
    if added > 0:
        if added <= removed:                          # words were swapped, not added
            return None
        if added / words_after > cfg.incremental_max_added_ratio:
            return None                               # mostly new: explain it as its own slide
        result.update(reason="text build", new_text=_new_text(previous, current, added))
        return result
    if removed > 0:
        return None
    result.update(reason="visual build", visual_only=True)
    return result


# --- public API ----------------------------------------------------------------

def content_entry(slide_number: int) -> Dict[str, Any]:
    """The analysis entry of an ordinary slide (also the fallback when nothing is known)."""
    return {"slide_number": int(slide_number), "slide_kind": "content", "builds_on": None, "reason": ""}


def default_analysis(slide_count: int) -> Dict[str, Any]:
    """Every slide is ordinary content: what the pipeline did before slide awareness."""
    return {"version": ANALYSIS_VERSION, "slide_count": int(slide_count),
            "slides": [content_entry(number) for number in range(1, int(slide_count) + 1)]}


def analyse_deck(document: "pymupdf.Document", cfg: Optional[Config] = None) -> Dict[str, Any]:
    """Classify every page of an opened PDF. The result is plain JSON (see module docstring).

    Per slide: slide_number, slide_kind, builds_on, reason, signals; for
    low-content slides also `heading` and `lines` (the heading and the other
    lines of the slide, without headers and footers); for incremental slides
    also `new_text`, `visual_only`, `duplicate` and `change_region`.
    """
    cfg = cfg or Config()
    count = document.page_count
    if not cfg.slide_analysis_enabled:
        return default_analysis(count)

    # A page with tens of thousands of vector shapes (a detailed plot, a map) can take
    # seconds to walk through. The analysis must never eat the time the lecture needs,
    # so once the budget is used up the remaining pages are read as text only, which
    # leaves them as ordinary content.
    deadline = time.monotonic() + BUDGET_SECONDS
    pages = [_read_page(document[index], index + 1, cfg, text_only=time.monotonic() > deadline)
             for index in range(count)]
    _strip_boilerplate(pages, cfg)
    baseline = min((page.drawings for page in pages), default=0)

    entries: List[Dict[str, Any]] = []
    for index, page in enumerate(pages):
        entry = content_entry(page.number)
        entry["signals"] = {
            "words": sum(line.words for line in page.core), "lines": len(page.core),
            "large_images": page.large_images, "drawings": page.drawings,
            "own_ink": round(page.own_ink, 4) if page.own_ink is not None else -1,
        }
        low = _low_content(page, index == 0, baseline, cfg)
        if low is not None:
            entry["slide_kind"], entry["reason"] = low
            entry["heading"], entry["lines"] = _split_heading(page.core)
        elif index > 0 and entries[index - 1]["slide_kind"] not in LOW_CONTENT_KINDS:
            build = _build(pages[index - 1], page, cfg)
            if build is not None:
                entry["slide_kind"] = "incremental"
                entry["builds_on"] = page.number - 1
                entry["signals"].update(build.pop("signals"))
                entry.update(build)
        entries.append(entry)
    return {"version": ANALYSIS_VERSION, "slide_count": count, "slides": entries}


def is_usable(analysis: Any, slide_count: int) -> bool:
    """True when a stored analysis.json matches this code version and this PDF."""
    return (
        isinstance(analysis, dict)
        and analysis.get("version") == ANALYSIS_VERSION
        and analysis.get("slide_count") == slide_count
        and isinstance(analysis.get("slides"), list)
        and len(analysis["slides"]) == slide_count
    )


def entry_for(analysis: Any, slide_number: int) -> Dict[str, Any]:
    """The entry of one slide; an ordinary content slide when anything is missing or odd."""
    try:
        entry = analysis["slides"][slide_number - 1]
    except (TypeError, KeyError, IndexError):
        return content_entry(slide_number)
    if not isinstance(entry, dict) or entry.get("slide_number") != slide_number \
            or entry.get("slide_kind") not in SLIDE_KINDS:
        return content_entry(slide_number)
    return entry
