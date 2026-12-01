"""PDF validation, text extraction, rendering and the hybrid-mode heuristic."""
import pymupdf
import pytest

from conftest import make_pdf
from studypartner import pdf
from studypartner.errors import PdfError

MB = 1024 * 1024


@pytest.fixture(scope="module")
def document():
    doc = pdf.open_pdf(make_pdf(["text", "math", "image", "blank"]))
    yield doc
    doc.close()


def test_text_is_extracted_per_page(document):
    text = pdf.extract_text(document[0])
    assert text.startswith("Topic 1: supply and demand")
    assert "Prices carry information about scarcity" in text
    assert pdf.extract_text(document[3]) == ""


def test_render_is_a_jpeg_within_the_size_limit(document):
    for max_px in (1024, 512):
        jpeg = pdf.render_page_jpeg(document[1], max_px=max_px, quality=80)
        assert jpeg[:3] == b"\xff\xd8\xff"
        image = pymupdf.Pixmap(jpeg)
        assert max(image.width, image.height) <= max_px
        assert max(image.width, image.height) >= max_px - 2      # scaled to the limit, not tiny
        assert image.width > image.height                        # 16:9 slide keeps its shape


def test_render_scales_huge_pages_down():
    doc = pymupdf.open()
    doc.new_page(width=5000, height=3000)
    image = pymupdf.Pixmap(pdf.render_page_jpeg(doc[0], max_px=800))
    assert max(image.width, image.height) <= 800


def test_plain_text_slide_stays_text_only(document):
    result = pdf.analyse_page(document[0], pdf.extract_text(document[0]))
    assert result.score == 0 and result.reasons == ()
    assert not result.needs_multimodal(2)


def test_slide_with_chart_and_math_needs_the_image(document):
    result = pdf.analyse_page(document[1], pdf.extract_text(document[1]))
    assert "vector drawings" in result.reasons
    assert "math notation" in result.reasons
    assert result.needs_multimodal(2)
    assert result.signals["drawings"] >= pdf.MANY_DRAWINGS


def test_image_slide_and_blank_slide(document):
    image_page = pdf.analyse_page(document[2], pdf.extract_text(document[2]))
    assert "embedded image" in image_page.reasons and image_page.needs_multimodal(2)
    blank = pdf.analyse_page(document[3], "")
    assert blank.reasons == ("no extractable text",) and blank.needs_multimodal(2)


def test_reasons_never_contain_slide_text(document):
    text = pdf.extract_text(document[1])
    result = pdf.analyse_page(document[1], text)
    assert all(reason not in text for reason in result.reasons)


def test_text_signals():
    assert pdf.analyse_text("")["text_chars"] == 0
    plain = pdf.analyse_text("Revenue grew because prices rose while costs stayed flat.")
    assert plain["math_ratio"] < pdf.MATH_RATIO and plain["garbled_ratio"] == 0
    math = pdf.analyse_text("∑ x_i = ∫ f(x) dx, α + β ≤ γ")
    assert math["math_ratio"] >= pdf.MATH_RATIO and math["math_symbols"] >= pdf.MATH_MIN_SYMBOLS
    garbled = pdf.analyse_text("�� (cid:12)(cid:7) abc")
    assert garbled["garbled_ratio"] >= pdf.GARBLED_RATIO


def test_low_text_adds_one_point_only():
    doc = pymupdf.open()
    page = doc.new_page(width=960, height=540)
    page.insert_text((60, 80), "Questions?", fontsize=40)
    result = pdf.analyse_page(page, pdf.extract_text(page))
    assert result.reasons == ("low text density",) and result.score == 1
    assert not result.needs_multimodal(2)


def test_validate_accepts_a_normal_pdf():
    doc = pdf.validate_pdf(make_pdf(["text", "text"]), 25 * MB, 50)
    assert doc.page_count == 2


def test_validate_rejects_bad_input_with_friendly_messages():
    data = make_pdf(["text"] * 3)
    with pytest.raises(PdfError, match="limit is 2 slides"):
        pdf.validate_pdf(data, 25 * MB, 2)
    with pytest.raises(PdfError, match="larger than the 1 MB limit"):
        pdf.validate_pdf(b"%PDF-1.7" + b"0" * (MB + 1), 1 * MB, 50)
    with pytest.raises(PdfError, match="doesn't look like a PDF"):
        pdf.open_pdf(b"PK\x03\x04 this is a zip file")
    with pytest.raises(PdfError, match="doesn't look like a PDF"):
        pdf.open_pdf(b"")
    with pytest.raises(PdfError, match="couldn't open|no pages"):
        pdf.open_pdf(b"%PDF-1.7\nthis is not really a pdf")


def test_password_protected_pdf_is_rejected():
    doc = pymupdf.open(stream=make_pdf(["text"]), filetype="pdf")
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    with pytest.raises(PdfError, match="password-protected"):
        pdf.open_pdf(locked)


def test_sha256_is_stable():
    data = make_pdf(["text"])
    assert pdf.sha256_hex(data) == pdf.sha256_hex(bytes(data)) and len(pdf.sha256_hex(data)) == 64
