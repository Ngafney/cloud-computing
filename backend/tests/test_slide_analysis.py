"""The deck pre-analysis: slide kinds and animation builds, on PDFs made with PyMuPDF.

The heuristics must be conservative: every "must NOT be flagged" case below is
a slide that would lose its explanation if it were misread.
"""
import json

import pymupdf
import pytest

from conftest import make_pdf
from decks import BULLETS, WIDTH, Deck, kinds, picture, state_diagram
from studypartner import slide_analysis
from studypartner.config import Config


# --- title, section and filler slides ------------------------------------------------------

def test_title_section_and_closing_slides_are_recognised():
    deck = Deck()
    deck.title()
    deck.content("What is a Markov chain?", BULLETS)
    deck.heading("Part 2: Stationary Distributions")
    deck.content("Long-run behaviour", BULLETS[::-1])
    deck.heading("Questions?")
    deck.heading("Thank you!", "jane.doe@example.edu")
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "section", "content", "filler", "filler"]
    assert all(entry["builds_on"] is None for entry in entries)

    title, section, closing = entries[0], entries[2], entries[4]
    assert title["heading"] == "Introduction to Markov Chains"
    assert title["lines"] == ["Stochastic Modeling, Lecture 12", "Prof. Jane Doe", "Fall 2026"]
    assert section["heading"] == "Part 2: Stationary Distributions" and section["lines"] == []
    assert closing["reason"] == "closing slide" and closing["heading"] == "Questions?"
    assert entries[5]["heading"] == "Thank you!"


def test_accent_lines_are_decoration_but_a_sketch_is_not():
    deck = Deck()
    deck.title().draw_line((120, 240), (840, 240), width=2)                      # a rule under the title
    deck.content("Topic", BULLETS)
    deck.heading("Part 2: Stationary Distributions").draw_rect(pymupdf.Rect(120, 290, 400, 296), fill=(0.2, 0.3, 0.8))
    deck.heading("Demand").draw_bezier((500, 120), (560, 330), (700, 400), (880, 420), width=2)   # a curve
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "section", "content"]
    assert entries[3]["signals"]["own_ink"] > Config().lowcontent_max_ink >= entries[2]["signals"]["own_ink"]


def test_a_template_drawn_on_every_slide_does_not_count_as_content():
    deck = Deck(footer="STAT 310")

    def branded(page):
        page.draw_rect(pymupdf.Rect(0, 0, WIDTH, 36), fill=(0.1, 0.2, 0.5))     # a coloured bar on every slide
        page.draw_circle((910, 18), 12, fill=(1, 1, 1))                         # with a logo in it
        page.draw_circle((910, 18), 6, fill=(0.9, 0.4, 0.1))
        return page

    branded(deck.title())
    branded(deck.content("What is a Markov chain?", BULLETS[:2]))
    branded(deck.heading("Markov Chains"))
    branded(deck.content("Transition matrix", BULLETS[2:]))
    branded(deck.blank())
    branded(deck.heading("Questions?"))
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "section", "content", "filler", "filler"]
    assert entries[4]["reason"] == "blank"


def test_agenda_and_blank_slides_are_filler():
    deck = Deck()
    deck.title()
    deck.content("Outline", ["- Markov chains", "- Transition matrices", "- Stationary distributions", "- Examples"])
    deck.blank()
    deck.content("Today's agenda", ["1. Recap", "2. New material", "3. Exercises"])
    entries = deck.analyse()
    assert kinds(entries) == ["title", "filler", "filler", "filler"]
    assert [entry["reason"] for entry in entries[1:]] == ["agenda", "blank", "agenda"]
    assert entries[1]["heading"] == "Outline" and "- Transition matrices" in entries[1]["lines"]


@pytest.mark.parametrize("words", [
    "Questions?", "Any questions?", "Q&A", "Q & A", "Thank you", "Thanks for your attention!", "The End",
    "Questions and Discussion", "10 minute break", "Vielen Dank",
])
def test_closing_phrases(words):
    deck = Deck()
    deck.content("Topic", BULLETS)
    deck.heading(words)
    assert kinds(deck.analyse()) == ["content", "filler"]


def test_a_closing_slide_may_carry_a_decorative_picture():
    deck = Deck()
    deck.content("Topic", BULLETS)
    picture(deck.heading("Questions?"), pymupdf.Rect(500, 120, 860, 420), (240, 200, 60))
    assert kinds(deck.analyse()) == ["content", "filler"]


def test_headers_footers_and_page_numbers_are_not_slide_content():
    deck = Deck(footer="STAT 310 Stochastic Modeling - Jane Doe - Department of Statistics - Fall 2026")
    deck.title()
    deck.content("What is a Markov chain?", BULLETS[:2])
    deck.heading("Markov Chains")
    deck.content("Transition matrix", BULLETS[2:])
    deck.heading("Questions?")
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "section", "content", "filler"]
    assert entries[2]["heading"] == "Markov Chains" and entries[2]["lines"] == []
    assert all("STAT 310" not in line for entry in entries for line in entry.get("lines", []))
    assert entries[2]["signals"]["words"] == 2


# --- slides that must NOT be treated as low-content -----------------------------------------

def _formula(deck):
    deck.heading("E = mc^2")


def _heading_with_picture(deck):
    picture(deck.heading("The cell"), pymupdf.Rect(480, 120, 900, 440), (40, 160, 90))


def _heading_with_diagram(deck):
    state_diagram(deck.heading("Markov chain"))


def _short_bullets(deck):
    deck.content("Why Markov chains?", ["- Memoryless", "- Simple"])


def _one_sentence(deck):
    deck.heading("A graph is a set of nodes and edges.", fontsize=30)


def _long_statement(deck):
    deck.heading("Every finite irreducible aperiodic chain has one stationary distribution", fontsize=22)


def _heading_with_a_statement(deck):
    deck.content("Key idea", ["Markets clear when supply equals demand"])


def _heading_with_a_sketch(deck):
    deck.content("Demand curve").draw_bezier((200, 180), (300, 380), (500, 440), (760, 460), width=2)


def _questions_to_answer(deck):
    deck.content("Questions", ["What is the stationary distribution of P?"])


def _overview_with_sentences(deck):
    deck.content("Outline", ["A Markov chain is a process that forgets its past.",
                             "We study how such a process behaves in the long run."])


def _picture_only(deck):
    picture(deck.blank(), pymupdf.Rect(100, 60, 860, 480), (30, 60, 160))


@pytest.mark.parametrize("make", [
    _formula, _heading_with_picture, _heading_with_diagram, _short_bullets, _one_sentence, _long_statement,
    _questions_to_answer, _overview_with_sentences, _picture_only, _heading_with_a_statement,
    _heading_with_a_sketch,
])
def test_slides_with_something_to_teach_stay_content(make):
    deck = Deck()
    deck.content("Topic", BULLETS)
    make(deck)
    deck.content("Another topic", BULLETS[::-1])
    assert kinds(deck.analyse()) == ["content", "content", "content"]


@pytest.mark.parametrize("make", [
    lambda deck: deck.content("Supply and demand", ["- Markets match buyers and sellers", "- Prices carry information"]),
    lambda deck: state_diagram(deck.title()),
    lambda deck: picture(deck.title(), pymupdf.Rect(500, 300, 900, 500), (200, 30, 30)),
    lambda deck: deck.heading("In this lecture we derive the stationary distribution of a chain.", fontsize=24),
    lambda deck: deck.content("Example", ["Suppose the fair price is 40 dollars", "Then demand is 120 units"]),
])
def test_a_first_slide_with_content_is_not_a_title_slide(make):
    deck = Deck()
    make(deck)
    deck.content("Topic", BULLETS)
    assert kinds(deck.analyse())[0] == "content"


def test_the_existing_test_pdfs_are_all_content_except_the_blank_page():
    document = pymupdf.open(stream=make_pdf(["text", "math", "image", "blank", "text", "text"]), filetype="pdf")
    entries = slide_analysis.analyse_deck(document, Config())["slides"]
    assert kinds(entries) == ["content", "content", "content", "filler", "content", "content"]


# --- animation builds --------------------------------------------------------------------------

def test_a_three_step_text_build_points_at_the_slide_before_each_step():
    deck = Deck()
    deck.title()
    deck.content("Transition matrix", BULLETS[:1])
    deck.content("Transition matrix", BULLETS[:2])
    deck.content("Transition matrix", BULLETS[:3])
    deck.content("Transition matrix", BULLETS[:4])
    deck.content("A different topic", ["- Nothing to do with the slides before"])
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "incremental", "incremental", "incremental", "content"]
    assert [entry["builds_on"] for entry in entries] == [None, None, 2, 3, 4, None]
    assert [entry["new_text"] for entry in entries[2:5]] == BULLETS[1:4]       # only what was added
    for entry in entries[2:5]:
        assert entry["reason"] == "text build" and not entry["visual_only"] and not entry["duplicate"]
        assert entry["signals"]["kept"] == 1.0 and entry["signals"]["removed_words"] == 0


def test_a_derivation_that_grows_line_by_line_is_a_build():
    deck = Deck()
    steps = ["x^2 + 2x + 1 = 0", "(x + 1)^2 = 0", "x = -1"]
    deck.content("Solving the equation", steps[:1])
    deck.content("Solving the equation", steps[:2])
    deck.content("Solving the equation", steps[:3])
    entries = deck.analyse()
    assert kinds(entries) == ["content", "incremental", "incremental"]
    assert [entry["new_text"] for entry in entries[1:]] == steps[1:]


def test_a_build_that_only_adds_a_drawn_shape_is_caught_by_the_visual_check():
    deck = Deck()
    state_diagram(deck.content("States of the chain", BULLETS[:2]))
    highlighted = deck.content("States of the chain", BULLETS[:2])
    state_diagram(highlighted)
    highlighted.draw_rect(pymupdf.Rect(650, 280, 750, 380), color=(0.9, 0.1, 0.1), width=3)   # "look here"
    entries = deck.analyse()
    assert kinds(entries) == ["content", "incremental"]
    build = entries[1]
    assert build["builds_on"] == 1 and build["reason"] == "visual build"
    assert build["visual_only"] and build["new_text"] == "" and not build["duplicate"]
    assert build["change_region"] == "middle right"
    assert 0 < build["signals"]["changed"] < 0.1 and build["signals"]["preserved"] > 0.85


def test_a_build_that_adds_a_picture_and_a_caption():
    deck = Deck()
    deck.content("Photosynthesis", BULLETS)
    with_picture = deck.content("Photosynthesis", BULLETS + ["Figure: a chloroplast"])
    picture(with_picture, pymupdf.Rect(640, 300, 900, 480), (40, 160, 90))
    entries = deck.analyse()
    assert kinds(entries) == ["content", "incremental"]
    assert entries[1]["new_text"] == "Figure: a chloroplast"


def test_an_identical_slide_is_a_build_with_nothing_new():
    deck = Deck()
    deck.content("Transition matrix", BULLETS)
    deck.content("Transition matrix", BULLETS)
    entries = deck.analyse()
    assert kinds(entries) == ["content", "incremental"]
    assert entries[1]["duplicate"] and entries[1]["builds_on"] == 1 and entries[1]["new_text"] == ""


def test_builds_are_found_despite_footers_and_changing_page_numbers():
    deck = Deck(footer="STAT 310 Stochastic Modeling - Jane Doe")
    deck.title()
    deck.content("Transition matrix", BULLETS[:2])
    deck.content("Transition matrix", BULLETS[:3])
    deck.content("Something else", BULLETS[::-1])
    entries = deck.analyse()
    assert kinds(entries) == ["title", "content", "incremental", "content"]
    assert entries[2]["new_text"] == BULLETS[2]                   # no footer, no page number


def test_unrelated_content_slides_are_not_builds():
    deck = Deck()
    deck.content("Supply", ["- Producers offer more when the price rises", "- The supply curve slopes upward"])
    deck.content("Demand", ["- Buyers want less when the price rises", "- The demand curve slopes downward"])
    deck.content("Demand", ["- Substitutes and complements shift the curve", "- So does income"])
    deck.content("Topic 1: supply and demand", BULLETS)
    deck.content("Topic 2: supply and demand", BULLETS)          # same body, another heading
    entries = deck.analyse()
    assert kinds(entries) == ["content"] * 5
    assert all(entry["builds_on"] is None and "new_text" not in entry for entry in entries)


def test_changed_values_and_removed_lines_are_not_builds():
    deck = Deck()
    deck.content("Example", ["Suppose the fair price is 40 dollars", "Then demand is 120 units",
                             "and the market clears at once"])
    deck.content("Example", ["Suppose the fair price is 55 dollars", "Then demand is 120 units",
                             "and the market clears at once"])  # a value was swapped, nothing added
    deck.content("Example", ["Suppose the fair price is 55 dollars", "Then demand is 120 units"])   # a line less
    assert kinds(deck.analyse()) == ["content", "content", "content"]


def test_a_slide_that_is_mostly_new_is_explained_on_its_own():
    deck = Deck()
    deck.content("Markov property", ["- The future depends only on the present"])
    deck.content("Markov property", ["- The future depends only on the present"] + BULLETS)
    entries = deck.analyse()
    assert kinds(entries) == ["content", "content"]              # more than 60 % of the words are new
    assert kinds(deck.analyse(incremental_max_added_ratio=0.9)) == ["content", "incremental"]


def test_same_words_with_a_different_picture_is_not_a_build():
    deck = Deck()
    picture(deck.content("Example"), pymupdf.Rect(120, 130, 840, 480), (200, 30, 30))
    picture(deck.content("Example"), pymupdf.Rect(120, 130, 840, 480), (170, 230, 170))
    triangle = deck.content("Graph types")
    triangle.draw_polyline([(300, 400), (480, 180), (660, 400), (300, 400)], width=3)
    square = deck.content("Graph types")
    square.draw_rect(pymupdf.Rect(520, 200, 760, 440), width=3)
    # ... and a new caption does not turn another sketch into a build either.
    pentagon = deck.content("Graph types", ["A cycle"])
    pentagon.draw_polyline([(300, 300), (420, 200), (540, 300), (500, 440), (340, 440), (300, 300)], width=3)
    entries = deck.analyse()
    assert kinds(entries) == ["content"] * 5
    # The same sketch again with a caption added is one, though.
    labelled = deck.content("Graph types", ["A cycle", "with five nodes"])
    labelled.draw_polyline([(300, 300), (420, 200), (540, 300), (500, 440), (340, 440), (300, 300)], width=3)
    assert kinds(deck.analyse()) == ["content"] * 5 + ["incremental"]


def test_a_build_never_starts_from_a_title_section_or_filler_slide():
    deck = Deck()
    deck.heading("Markov Chains")
    deck.content("Markov Chains", BULLETS[:1])                   # the heading again, plus a first bullet
    deck.heading("Questions?")
    deck.heading("Questions?", "Office hours on Friday")
    assert kinds(deck.analyse()) == ["title", "content", "filler", "filler"]


def test_pages_of_different_sizes_are_never_builds():
    document = pymupdf.open()
    for width in (960, 720):
        page = document.new_page(width=width, height=540)
        page.insert_text((60, 90), "Transition matrix", fontsize=28)
        page.insert_text((60, 150), BULLETS[0], fontsize=18)
        page.insert_text((60, 182), BULLETS[1], fontsize=18)
    assert kinds(slide_analysis.analyse_deck(document, Config())["slides"]) == ["content", "content"]


def test_rewrapped_text_still_yields_only_the_new_words():
    deck = Deck()
    deck.content("Markov property", ["The future state of the process depends", "only on its present state"])
    deck.content("Markov property", ["The future state of the process", "depends only on its present state",
                                     "and not on the path"])
    entries = deck.analyse()
    assert kinds(entries) == ["content", "incremental"]
    assert entries[1]["new_text"] == "and not on the path"


# --- configuration and safety ---------------------------------------------------------------------

def test_thresholds_come_from_the_configuration():
    deck = Deck()
    deck.title()
    deck.heading("Part 2: Stationary Distributions")
    deck.content("Transition matrix", BULLETS[:2])
    deck.content("Transition matrix", BULLETS[:3])
    assert kinds(deck.analyse()) == ["title", "section", "content", "incremental"]
    assert kinds(deck.analyse(section_max_words=3, title_max_words=3)) == ["content", "content", "content", "incremental"]
    assert kinds(deck.analyse(incremental_min_kept=1.01)) == ["title", "section", "content", "content"]
    assert kinds(deck.analyse(slide_analysis_enabled=False)) == ["content"] * 4
    env = Config.from_env({"SLIDE_ANALYSIS_ENABLED": "false", "SECTION_MAX_WORDS": "5",
                           "INCREMENTAL_MIN_KEPT": "0.8", "ANALYSIS_THUMB_PX": "64"})
    assert (env.slide_analysis_enabled, env.section_max_words, env.incremental_min_kept,
            env.analysis_thumb_px) == (False, 5, 0.8, 64)
    assert Config.from_env({}).slide_analysis_enabled is True


def test_reasons_and_signals_never_contain_slide_text():
    deck = Deck()
    deck.title("Confidential Lecture")
    deck.heading("Secret Section")
    deck.content("Private heading", BULLETS[:2])
    deck.content("Private heading", BULLETS[:3])
    deck.heading("Questions?")
    for entry in deck.analyse():
        logged = json.dumps({"reason": entry["reason"], "signals": entry["signals"]})
        for private in ("Confidential", "Secret", "Private", "Markov", "Questions"):
            assert private not in logged
        assert all(isinstance(value, (int, float)) for value in entry["signals"].values())


def test_the_analysis_has_a_time_budget_and_falls_back_to_content(monkeypatch):
    deck = Deck()
    deck.title()
    deck.content("Transition matrix", BULLETS[:2])
    deck.content("Transition matrix", BULLETS[:3])
    deck.heading("Questions?")
    assert kinds(deck.analyse()) == ["title", "content", "incremental", "filler"]
    monkeypatch.setattr(slide_analysis, "BUDGET_SECONDS", -1.0)        # a deck that is far too slow to draw
    # No shapes and no picture were looked at, so nothing can be called plain or a build.
    # Only the closing slide is still recognised: its words alone say what it is.
    assert kinds(deck.analyse()) == ["content", "content", "content", "filler"]


def test_text_is_read_without_copying_the_pictures(monkeypatch):
    seen = []
    real = pymupdf.Page.get_text

    def spy(page, *args, **kwargs):
        seen.append(kwargs.get("flags"))
        return real(page, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "get_text", spy)
    deck = Deck()
    picture(deck.content("Topic", BULLETS), pymupdf.Rect(500, 300, 900, 500), (200, 30, 30))
    deck.analyse()
    assert seen and all(flags is not None and not flags & pymupdf.TEXT_PRESERVE_IMAGES for flags in seen)


def test_stored_analysis_is_checked_before_it_is_used():
    analysis = slide_analysis.default_analysis(3)
    assert slide_analysis.is_usable(analysis, 3)
    assert not slide_analysis.is_usable(analysis, 4)                                   # another PDF
    assert not slide_analysis.is_usable({**analysis, "version": -1}, 3)                # older code
    assert not slide_analysis.is_usable(None, 3) and not slide_analysis.is_usable({"slides": "x"}, 3)

    assert slide_analysis.entry_for(analysis, 2) == slide_analysis.content_entry(2)
    for broken in (None, {}, {"slides": [None, "x"]}, {"slides": [{"slide_number": 9, "slide_kind": "title"}]},
                   {"slides": [{"slide_number": 1, "slide_kind": "nonsense"}]}):
        assert slide_analysis.entry_for(broken, 1) == slide_analysis.content_entry(1)  # unsure = content


def test_a_page_that_cannot_be_read_is_ordinary_content(monkeypatch):
    deck = Deck()
    deck.title()
    deck.content("Topic", BULLETS)
    deck.content("Topic", BULLETS + ["- One more point"])

    def broken(*args, **kwargs):
        raise RuntimeError("damaged page")

    monkeypatch.setattr(pymupdf.Page, "get_text", broken)
    assert kinds(deck.analyse()) == ["content", "content", "content"]      # not "blank", not a build
    monkeypatch.setattr(pymupdf.Page, "get_pixmap", broken)
    monkeypatch.setattr(pymupdf.Page, "get_cdrawings", broken)
    monkeypatch.setattr(pymupdf.Page, "get_image_info", broken)
    assert kinds(deck.analyse()) == ["content", "content", "content"]
