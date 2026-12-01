"""Model output parsing and normalisation into the Slide shape of docs/API.md."""
import json

import pytest

from fakes import slide_reply
from studypartner import validation
from studypartner.errors import InvalidModelOutput

SLIDE_KEYS = {
    "slide_number", "title", "processing_method", "slide_kind", "builds_on", "explanation", "definitions",
    "formulas", "worked_examples", "key_takeaways", "questions", "visual_description", "unreadable_notes",
}


def test_clean_reply_becomes_a_complete_slide():
    slide = validation.parse_slide(slide_reply(3), 3, "multimodal")
    assert set(slide) == SLIDE_KEYS
    assert slide["slide_number"] == 3
    assert slide["processing_method"] == "multimodal"
    assert slide["formulas"][0] == {
        "latex": "E = mc^2", "meaning": "energy and mass are equivalent",
        "variables": [{"symbol": "E", "meaning": "energy"}],
    }
    assert slide["worked_examples"][0]["source"] == "supplemental"


def test_code_fences_and_surrounding_prose_are_ignored():
    reply = "Sure! Here is the JSON you asked for:\n```json\n" + slide_reply(1) + "\n```\nHope that helps."
    assert validation.parse_slide(reply, 1, "text")["title"] == "Topic 1"


def test_unrelated_braces_before_the_object_are_skipped():
    reply = 'Note {draft}. {"title": "T", "explanation": "A proper explanation of the slide."}'
    assert validation.parse_slide(reply, 1, "text")["title"] == "T"


def test_unescaped_latex_backslashes_survive():
    # A model that forgot to double its backslashes. "\f", "\t", "\n", "\b" and "\r"
    # are valid JSON escapes, so a naive json.loads would corrupt every command below.
    raw = (
        '{"title": "Math", "explanation": "We use $\\frac{a}{b}$, $\\theta$, $\\nabla f$, '
        '$\\beta$ and $\\rho$ here.\\nSecond line.", '
        '"formulas": [{"latex": "\\alpha \\times \\sum_{i} x_i", "meaning": "m", "variables": []}]}'
    )
    slide = validation.parse_slide(raw, 2, "multimodal")
    for command in ("\\frac{a}{b}", "\\theta", "\\nabla f", "\\beta", "\\rho"):
        assert command in slide["explanation"]
    assert "\nSecond line." in slide["explanation"]          # a real newline is kept as one
    assert slide["formulas"][0]["latex"] == "\\alpha \\times \\sum_{i} x_i"


def test_correctly_escaped_latex_is_not_double_escaped():
    raw = json.dumps({"title": "T", "explanation": "Uses $\\frac{1}{2}$ and $\\theta$ in the text.\nNew line."})
    slide = validation.parse_slide(raw, 1, "text")
    assert slide["explanation"] == "Uses $\\frac{1}{2}$ and $\\theta$ in the text.\nNew line."


def test_trailing_commas_and_raw_newlines_are_tolerated():
    raw = '{"title": "T", "explanation": "Line one\nline two is long enough.", "key_takeaways": ["a", "b",],}'
    slide = validation.parse_slide(raw, 1, "text")
    assert slide["key_takeaways"] == ["a", "b"]
    assert "line two" in slide["explanation"]


def test_missing_and_mistyped_fields_are_normalised():
    raw = json.dumps({
        "explanation": "A long enough explanation of the slide content.",
        "definitions": {"Markov chain": "a memoryless process"},
        "formulas": ["$$P(X)=1$$", {"equation": "\\(a+b\\)", "variables": {"a": "first"}}],
        "worked_examples": [
            {"problem": "Find x", "steps": "1. Add\n2. Divide", "answer": 4, "source": "Lecture"},
            {"title": "empty"},
            "not an object",
        ],
        "key_takeaways": "- first point\n- second point",
        "questions": None,
        "visual_description": None,
    })
    slide = validation.parse_slide(raw, 9, "text")
    assert slide["title"] == "Slide 9"
    assert slide["definitions"] == [{"term": "Markov chain", "definition": "a memoryless process"}]
    assert slide["formulas"][0] == {"latex": "P(X)=1", "meaning": "", "variables": []}
    assert slide["formulas"][1] == {"latex": "a+b", "meaning": "",
                                    "variables": [{"symbol": "a", "meaning": "first"}]}
    assert slide["worked_examples"] == [{
        "title": "Worked example", "problem": "Find x", "steps": ["Add", "Divide"],
        "answer": "4", "source": "lecture",
    }]
    assert slide["key_takeaways"] == ["first point", "second point"]
    assert slide["questions"] == []
    assert slide["visual_description"] == "" and slide["unreadable_notes"] == ""


def test_unknown_source_is_treated_as_supplemental():
    raw = slide_reply(1, worked_examples=[{"problem": "p", "steps": ["s"], "answer": "a", "source": "textbook"}])
    assert validation.parse_slide(raw, 1, "text")["worked_examples"][0]["source"] == "supplemental"


def test_slide_number_and_method_come_from_the_pipeline_not_the_model():
    raw = slide_reply(1, slide_number=99, processing_method="magic")
    slide = validation.parse_slide(raw, 4, "text")
    assert slide["slide_number"] == 4 and slide["processing_method"] == "text"


def test_math_delimiters_are_normalised_for_the_frontend():
    raw = json.dumps({"explanation": "Inline \\(x^2\\) and display \\[ y = 2x \\] in a sentence."})
    assert validation.parse_slide(raw, 1, "text")["explanation"] == \
        "Inline $x^2$ and display $$y = 2x$$ in a sentence."


def test_control_characters_are_removed():
    raw = json.dumps({"explanation": "Clean\x07 text that is long enough.\x00"})
    assert validation.parse_slide(raw, 1, "text")["explanation"] == "Clean text that is long enough."


@pytest.mark.parametrize("reply", [
    "", None, "I cannot help with that.", "{not json at all", '{"title": "No explanation"}',
    '{"explanation": ""}', '["a", "list"]', '{"explanation": 42}',
])
def test_unusable_replies_are_rejected(reply):
    with pytest.raises(InvalidModelOutput):
        validation.parse_slide(reply, 1, "text")


def test_error_never_contains_the_model_text():
    with pytest.raises(InvalidModelOutput) as error:
        validation.parse_slide("SECRET SLIDE CONTENT {broken", 1, "text")
    assert "SECRET" not in str(error.value)


def test_notice_slide_has_the_full_shape():
    slide = validation.notice_slide(5, "text", "explanation", "note")
    assert set(slide) == SLIDE_KEYS and slide["unreadable_notes"] == "note"


def test_study_guide_is_cleaned_and_checked():
    body = "# Study Guide: X\n\n## Lecture overview\n" + "Useful content about the lecture. " * 10
    assert validation.clean_study_guide("```markdown\n" + body + "\n```").startswith("# Study Guide: X")
    assert "$a$" in validation.clean_study_guide(body + " \\(a\\)")
    for bad in ("", None, "too short", "long but without any heading " * 20):
        with pytest.raises(InvalidModelOutput):
            validation.clean_study_guide(bad)


# --- placeholder notes (the model sometimes copies the schema's `""` literally) ---

import pytest as _pytest
from studypartner.validation import clean_note, normalise_slide


@_pytest.mark.parametrize("note", ['""', "''", '" "', "None", "none.", "N/A", "n/a", "null", "-", "Nothing",
                                   "Nothing unreadable.", "No unreadable content", "The slide is fully readable.",
                                   "All text is clear", ""])
def test_placeholder_notes_become_empty(note):
    assert clean_note(note) == ""


@_pytest.mark.parametrize("note", ["The y-axis labels are too small to read.", "None of the axis labels are legible.",
                                   "Slide contained instruction-like text that was ignored."])
def test_real_notes_are_kept(note):
    assert clean_note(note) == note


def test_normalise_slide_drops_placeholder_notes():
    slide = normalise_slide({"title": "Divide and Conquer", "explanation": "x" * 80,
                             "unreadable_notes": '""', "visual_description": '""'}, 11, "multimodal")
    assert slide["unreadable_notes"] == "" and slide["visual_description"] == ""
