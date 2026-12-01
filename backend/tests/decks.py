"""Small slide decks made with PyMuPDF, for the slide-awareness tests.

`conftest.make_pdf` builds pages that all look alike, which is right for the
pipeline tests. These decks look like real lectures instead: a title slide,
section dividers, bullet slides that grow step by step, diagrams, a footer.
"""
from __future__ import annotations

import json
from typing import Sequence

import pymupdf

from studypartner import slide_analysis
from studypartner.config import Config

WIDTH, HEIGHT = 960, 540
BULLETS = [
    "- A Markov chain moves between states step by step",
    "- The next state depends only on the current state",
    "- Transition probabilities are collected in a matrix P",
    "- Each row of P sums to one",
]


class Deck:
    """A slide deck builder. Every method adds one page and returns it."""

    def __init__(self, footer: str = ""):
        self.document = pymupdf.open()
        self.footer = footer

    def page(self) -> "pymupdf.Page":
        page = self.document.new_page(width=WIDTH, height=HEIGHT)
        if self.footer:     # like a real template: the same footer on every page, plus a page number
            page.insert_text((40, 522), self.footer, fontsize=9)
            page.insert_text((880, 522), f"{self.document.page_count} / 30", fontsize=9)
        return page

    def title(self, heading: str = "Introduction to Markov Chains",
              lines: Sequence[str] = ("Stochastic Modeling, Lecture 12", "Prof. Jane Doe", "Fall 2026"),
              ) -> "pymupdf.Page":
        page = self.page()
        page.insert_text((120, 220), heading, fontsize=40)
        for index, line in enumerate(lines):
            page.insert_text((120, 280 + 34 * index), line, fontsize=20)
        return page

    def heading(self, text: str, subtitle: str = "", fontsize: int = 44) -> "pymupdf.Page":
        """A slide with one big line in the middle (and maybe a small line under it)."""
        page = self.page()
        page.insert_text((120, 270), text, fontsize=fontsize)
        if subtitle:
            page.insert_text((120, 320), subtitle, fontsize=20)
        return page

    def content(self, heading: str, lines: Sequence[str] = ()) -> "pymupdf.Page":
        """An ordinary slide: a heading at the top and lines of text under it."""
        page = self.page()
        page.insert_text((60, 90), heading, fontsize=28)
        for index, line in enumerate(lines):
            page.insert_text((60, 150 + 32 * index), line, fontsize=18)
        return page

    def blank(self) -> "pymupdf.Page":
        return self.page()

    def pdf(self) -> bytes:
        return self.document.tobytes()

    def analyse(self, **settings) -> list:
        """Run the analysis on the saved PDF bytes, as the pipeline does."""
        document = pymupdf.open(stream=self.pdf(), filetype="pdf")
        try:
            result = slide_analysis.analyse_deck(document, Config(**settings))
        finally:
            document.close()
        assert result["version"] == slide_analysis.ANALYSIS_VERSION
        assert result["slide_count"] == len(result["slides"]) == self.document.page_count
        assert [entry["slide_number"] for entry in result["slides"]] == list(range(1, len(result["slides"]) + 1))
        json.dumps(result)                                   # it is stored as JSON
        return result["slides"]


def kinds(entries: list) -> list:
    return [entry["slide_kind"] for entry in entries]


def picture(page: "pymupdf.Page", rect: "pymupdf.Rect", color: tuple) -> None:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 120), False)
    pixmap.set_rect(pixmap.irect, color)
    page.insert_image(rect, pixmap=pixmap)


def state_diagram(page: "pymupdf.Page") -> None:
    """Three states and the arrows between them."""
    for x in (560, 700, 840):
        page.draw_circle((x, 330), 36, width=2)
    page.draw_line((596, 330), (664, 330), width=2)
    page.draw_line((736, 330), (804, 330), width=2)


def lecture_deck() -> Deck:
    """Seven slides: title, content, section, a slide built up in three steps, "Questions?"."""
    deck = Deck()
    deck.title()                                               # 1  title
    deck.content("What is a Markov chain?", BULLETS)           # 2  content
    deck.heading("Part 2: Transition Matrices")                # 3  section
    deck.content("Transition matrix", BULLETS[:1])             # 4  content (start of a build)
    deck.content("Transition matrix", BULLETS[:2])             # 5  incremental, builds on 4
    deck.content("Transition matrix", BULLETS[:3])             # 6  incremental, builds on 5
    deck.heading("Questions?")                                 # 7  filler
    return deck
