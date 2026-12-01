"""Ranking code for the AI tutor. Pure functions: no AWS, no I/O, easy to test.

Two ways to find the slides that matter for a question:

  semantic  cosine similarity between the question's embedding and each
            slide's embedding (Amazon Titan Text Embeddings V2). Primary path.
  keyword   BM25 over the same slide text. Used for a lecture that has no
            embeddings yet, or when the embedding model cannot be reached.

There is no vector database: a course is at most 20 lectures x 50 slides =
1,000 vectors of 512 numbers. Plain Python ranks those in about 15 ms on a
laptop (measured); a Lambda core is slower, but that stays far below the
seconds the chat model needs.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from operator import mul
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SEMANTIC = "semantic"
KEYWORD = "keyword"
HYBRID = "hybrid"       # some lectures ranked by embeddings, others by keywords


@dataclass(frozen=True)
class Hit:
    """One slide and how well it matches the question."""
    lecture_id: str
    slide_number: int
    score: float
    method: str     # SEMANTIC or KEYWORD


# --- semantic ranking -------------------------------------------------------------

def vector_norm(vector: Sequence[float]) -> float:
    return math.sqrt(sum(map(mul, vector, vector)))


def cosine(a: Sequence[float], b: Sequence[float], a_norm: Optional[float] = None,
           b_norm: Optional[float] = None) -> float:
    """Cosine similarity; 0.0 for empty, mismatched or all-zero vectors."""
    if not a or len(a) != len(b):
        return 0.0
    a_norm = vector_norm(a) if a_norm is None else a_norm
    b_norm = vector_norm(b) if b_norm is None else b_norm
    if a_norm <= 0.0 or b_norm <= 0.0:
        return 0.0
    return sum(map(mul, a, b)) / (a_norm * b_norm)


def rank_semantic(query: Sequence[float],
                  items: Iterable[Tuple[str, int, Sequence[float], Optional[float]]]) -> List[Hit]:
    """Rank (lecture_id, slide_number, vector, norm) entries, best first."""
    query_norm = vector_norm(query)
    hits = [Hit(lecture_id, int(number), cosine(query, vector, query_norm, norm), SEMANTIC)
            for lecture_id, number, vector, norm in items]
    hits.sort(key=lambda hit: -hit.score)       # stable: ties keep the given order
    return hits


# --- keyword ranking (BM25) ---------------------------------------------------------

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset("""
    a about above after again all also am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has
    have having he her here hers him his how i if in into is it its just me more most my no nor not
    now of off on once only or other our ours out over own same she should so some such than that
    the their theirs them then there these they this those through to too under until up very was
    we were what when where which while who whom why will with would you your yours
    please explain tell give show describe slide slides lecture lectures
""".split())
_BM25_K1 = 1.5
_BM25_B = 0.75


def _stem(token: str) -> str:
    """Tiny plural stripper so "chains" finds "chain". Deliberately not a real stemmer."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def tokenize(text: str) -> List[str]:
    """Lower-case words without stop words, lightly stemmed."""
    return [_stem(token) for token in _TOKEN_RE.findall((text or "").lower())
            if token not in _STOPWORDS and (len(token) > 1 or token.isdigit())]


def rank_keyword(question: str, documents: Sequence[Tuple[str, int, str]]) -> List[Hit]:
    """BM25 scores for (lecture_id, slide_number, text) documents, best first.

    Every document is returned (score 0.0 when no word matches), in a stable
    order: score, then the order given.
    """
    terms = set(tokenize(question))
    tokenized = [tokenize(text) for _, _, text in documents]
    count = len(documents)
    average_length = (sum(len(tokens) for tokens in tokenized) / count) if count else 0.0
    document_frequency: Dict[str, int] = {}
    for tokens in tokenized:
        for term in terms.intersection(tokens):
            document_frequency[term] = document_frequency.get(term, 0) + 1

    hits = []
    for (lecture_id, number, _), tokens in zip(documents, tokenized):
        score = 0.0
        if tokens and terms:
            length_factor = 1 - _BM25_B + _BM25_B * (len(tokens) / average_length)
            for term in terms:
                frequency = tokens.count(term)
                if not frequency:
                    continue
                matching = document_frequency[term]
                idf = math.log(1 + (count - matching + 0.5) / (matching + 0.5))
                score += idf * frequency * (_BM25_K1 + 1) / (frequency + _BM25_K1 * length_factor)
        hits.append(Hit(lecture_id, int(number), score, KEYWORD))
    hits.sort(key=lambda hit: -hit.score)
    return hits


# --- choosing what goes into the prompt ---------------------------------------------

def _interleave(first: Sequence[Hit], second: Sequence[Hit]) -> List[Hit]:
    """Alternate two ranked lists. Cosine and BM25 scores are not comparable, ranks are."""
    merged: List[Hit] = []
    for index in range(max(len(first), len(second))):
        if index < len(first):
            merged.append(first[index])
        if index < len(second):
            merged.append(second[index])
    return merged


def select_hits(semantic: Sequence[Hit], keyword: Sequence[Hit], *, top_k: int,
                min_similarity: float, fallback_k: int, has_anchor: bool = False) -> List[Hit]:
    """The slides to retrieve for one question.

    Up to `top_k` slides that really match: cosine similarity of at least
    `min_similarity`, or at least one matching keyword. A broad question such
    as "what should I focus on?" matches no single slide well, so when nothing
    qualifies (and the question names no slide itself: `has_anchor`), the
    `fallback_k` best slides are used instead of leaving the tutor empty-handed.
    """
    good = _interleave([hit for hit in semantic if hit.score >= min_similarity],
                       [hit for hit in keyword if hit.score > 0])
    if good:
        return good[:max(0, top_k)]
    if has_anchor or fallback_k <= 0:
        return []
    return _interleave(semantic, keyword)[:fallback_k]


def lecture_order(semantic: Sequence[Hit], keyword: Sequence[Hit]) -> List[str]:
    """Lecture ids, the one with the best-matching slide first."""
    order: List[str] = []
    for hit in _interleave(semantic, keyword):
        if hit.lecture_id not in order:
            order.append(hit.lecture_id)
    return order


def retrieval_mode(semantic_lectures: int, keyword_lectures: int) -> str:
    """How the lectures in scope were searched: 'semantic', 'keyword' or 'hybrid'."""
    if semantic_lectures and keyword_lectures:
        return HYBRID
    return SEMANTIC if semantic_lectures else KEYWORD


# --- "slide 14", "slides 3-5", "lecture 2 slide 4" ------------------------------------

@dataclass(frozen=True)
class SlideRef:
    """Slides the student named in the question."""
    slide_numbers: Tuple[int, ...]
    lecture_label: Optional[str] = None     # "lecture", "week", ... when the lecture was named too
    lecture_number: Optional[int] = None


_NUMBER = r"\d{1,3}(?!\d)(?!\.\d)(?!\s*%)"
_SLIDE_RE = re.compile(
    rf"\b(?:slides?|pages?)\s*(?:#\s*|no\.?\s*|number\s+)?"
    rf"({_NUMBER}(?:\s*(?:-|–|—|to|through|thru|and|&|,)\s*{_NUMBER})*)",
    re.IGNORECASE)
_LIST_ITEM_RE = re.compile(r"(-|–|—|to|through|thru|and|&|,)?\s*(\d{1,3})", re.IGNORECASE)
_RANGE_WORDS = frozenset({"-", "–", "—", "to", "through", "thru"})
_LECTURE_LABELS = r"lectures?|lec|lect|weeks?|chapters?|units?|modules?|sessions?|class|decks?"
_LECTURE_BEFORE_RE = re.compile(
    rf"\b({_LECTURE_LABELS})\.?\s*#?\s*(\d{{1,3}})\s*(?:'s|’s)?\s*[,:;\-–—]?\s*(?:on|at|in)?\s*(?:the\s+)?$",
    re.IGNORECASE)
_LECTURE_AFTER_RE = re.compile(
    rf"^\s*,?\s*(?:of|in|from|for)\s+(?:the\s+)?({_LECTURE_LABELS})\.?\s*#?\s*(\d{{1,3}})\b",
    re.IGNORECASE)
_LECTURE_LIKE = frozenset({"lecture", "lec", "lect", "deck"})
MAX_REFERENCED_SLIDES = 8


def _singular(label: str) -> str:
    label = label.lower()
    return label[:-1] if label.endswith("s") and label != "class" else label


def _expand_numbers(text: str) -> List[int]:
    numbers: List[int] = []
    for separator, raw in _LIST_ITEM_RE.findall(text):
        value = int(raw)
        if separator.lower() in _RANGE_WORDS and numbers:
            start = numbers[-1]
            step = 1 if value >= start else -1
            numbers.extend(range(start + step, value + step, step))
        else:
            numbers.append(value)
    return numbers


def parse_slide_references(question: str, max_slides: int = MAX_REFERENCED_SLIDES) -> List[SlideRef]:
    """Find explicit slide references, in the order they appear.

    "slide 14" -> (14), "slides 3-5" -> (3, 4, 5), "slides 2, 4 and 7" -> (2, 4, 7),
    "lecture 2 slide 4" / "slide 4 of lecture 2" -> (4) with lecture number 2.
    At most `max_slides` slide numbers are returned in total.
    """
    references: List[SlideRef] = []
    budget = max_slides
    for match in _SLIDE_RE.finditer(question or ""):
        if budget <= 0:
            break
        seen = set()
        numbers = []
        for number in _expand_numbers(match.group(1)):
            if number >= 1 and number not in seen:
                seen.add(number)
                numbers.append(number)
        numbers = numbers[:budget]
        if not numbers:
            continue
        budget -= len(numbers)
        lecture = _LECTURE_BEFORE_RE.search(question[:match.start()]) \
            or _LECTURE_AFTER_RE.search(question[match.end():])
        if lecture:
            references.append(SlideRef(tuple(numbers), _singular(lecture.group(1)), int(lecture.group(2))))
        else:
            references.append(SlideRef(tuple(numbers)))
    return references


def lectures_for_reference(reference: SlideRef, lectures: Sequence[dict]) -> List[dict]:
    """Which of the lectures in scope "lecture 2" (or "week 2") means.

    `lectures` must be ordered oldest first. A lecture whose title or file name
    says "Lecture 2" wins; otherwise "lecture 2" is the second lecture uploaded
    to the course. Returns [] when the question named no lecture or nothing fits.
    """
    number, label = reference.lecture_number, reference.lecture_label
    if number is None or not label:
        return []
    words = "lectures?|lec|lect" if label in _LECTURE_LIKE else re.escape(label) + "s?"
    pattern = re.compile(rf"\b(?:{words})\.?\s*#?\s*0*{number}\b", re.IGNORECASE)
    matches = []
    for lecture in lectures:
        names = f"{lecture.get('title') or ''} | {lecture.get('original_filename') or ''}"
        if pattern.search(re.sub(r"[_\-]+", " ", names)):
            matches.append(lecture)
    if matches:
        return matches[:2]
    if label in _LECTURE_LIKE and 1 <= number <= len(lectures):
        return [lectures[number - 1]]
    return []


# --- does the question need the picture? ----------------------------------------------

_VISUAL_RE = re.compile(
    r"\b(diagrams?|graphs?|charts?|plots?|plotted|figures?|figs?|images?|pictures?|illustrations?|drawings?|"
    r"sketch(?:es)?|tables?|flowcharts?|flow\s+charts?|curves?|axis|axes|histograms?|equations?|formulas?|"
    r"formulae|visual(?:ly|s)?|drawn|depict(?:s|ed)?|looks?\s+like|shown)\b",
    re.IGNORECASE)


def is_visual_question(question: str) -> bool:
    """True when the question is about something you have to look at: a diagram, graph, figure, equation."""
    return bool(_VISUAL_RE.search(question or ""))


def should_attach_image(question: str, *, explicit_slide: bool, top_hit_method: Optional[str]) -> bool:
    """Send the original slide image along with the question?

    Only for questions about a visual, and only when we know which slide is
    meant: either the student named it, or the best match is a slide that was
    originally processed from its image ("multimodal"), i.e. one that has
    meaningful visual content.
    """
    if not is_visual_question(question):
        return False
    return explicit_slide or top_hit_method == "multimodal"
