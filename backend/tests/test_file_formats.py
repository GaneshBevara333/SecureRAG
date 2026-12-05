import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.auth.rate_limit import rate_limiter
from app.ingestion.loaders import (
    DocumentLoadError,
    UnsupportedFileTypeError,
    load_file_content,
)

pytest.importorskip("rapidocr_onnxruntime")


def _text_image(lines, size=(900, 320)) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=44)
    for i, line in enumerate(lines):
        draw.text((30, 30 + i * 100), line, fill="black", font=font)
    return img


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_docx() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("Widget Handbook", level=1)
    doc.add_paragraph("The X200 widget has a warranty period of 24 months.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Model"
    table.cell(0, 1).text = "Price"
    table.cell(1, 0).text = "X200"
    table.cell(1, 1).text = "49 dollars"
    doc.add_paragraph("Returns are accepted within 30 days.", style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Warranty Overview"
    s1.placeholders[1].text = "X200 warranty lasts 24 months"
    s1.notes_slide.notes_text_frame.text = "Mention the extended plan"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Pricing"
    table = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1.5)).table
    table.cell(0, 0).text = "Model"
    table.cell(0, 1).text = "Price"
    table.cell(1, 0).text = "X200"
    table.cell(1, 1).text = "49 dollars"
    prs.slides.add_slide(prs.slide_layouts[6])  # blank slide: should be skipped
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ loaders

def test_docx_text_headings_and_tables():
    pages = load_file_content("handbook.docx", _make_docx())
    assert len(pages) == 1
    text = pages[0].text
    assert "# Widget Handbook" in text
    assert "warranty period of 24 months" in text
    assert "X200 | 49 dollars" in text
    assert "- Returns are accepted within 30 days." in text
    assert pages[0].page_number is None


def test_pptx_slides_notes_and_tables():
    pages = load_file_content("deck.pptx", _make_pptx())
    assert [p.page_number for p in pages] == [1, 2]  # blank slide 3 skipped
    assert "# Warranty Overview" in pages[0].text
    assert pages[0].text.count("Warranty Overview") == 1  # title is not repeated
    assert "24 months" in pages[0].text
    assert "Speaker notes: Mention the extended plan" in pages[0].text
    assert "X200 | 49 dollars" in pages[1].text


def test_image_is_read_with_ocr():
    img = _text_image(["Binary tree preorder 1 2 4", "Warranty is 24 months"])
    pages = load_file_content("scan.png", _png_bytes(img))
    assert len(pages) == 1
    text = pages[0].text.lower()
    assert "warranty" in text and "24 months" in text


def test_scanned_pdf_falls_back_to_ocr():
    pytest.importorskip("pypdfium2")
    img = _text_image(["Scanned page about warranty", "Period is 24 months"])
    buf = io.BytesIO()
    img.save(buf, format="PDF")  # an image-only PDF: no text layer
    pages = load_file_content("scanned.pdf", buf.getvalue())
    assert len(pages) == 1 and pages[0].page_number == 1
    assert "warranty" in pages[0].text.lower()


def test_blank_image_has_no_readable_text():
    blank = Image.new("RGB", (400, 200), "white")
    with pytest.raises(DocumentLoadError, match="No readable text"):
        load_file_content("blank.png", _png_bytes(blank))


def test_corrupt_docx_is_a_clear_error():
    with pytest.raises(DocumentLoadError, match="valid .docx"):
        load_file_content("broken.docx", b"this is not a zip file at all")


def test_legacy_and_binary_files_are_rejected():
    with pytest.raises(UnsupportedFileTypeError, match="docx"):
        load_file_content("old.doc", b"\xd0\xcf\x11\xe0")
    with pytest.raises(UnsupportedFileTypeError):
        load_file_content("program.exe", b"MZ\x90\x00\x03\x00\x00\x00")


def test_plain_text_still_works():
    pages = load_file_content("notes.txt", b"hello world")
    assert pages[0].text == "hello world" and pages[0].page_number == 1


# ------------------------------------------------------------------ upload API

def _headers(client, email):
    rate_limiter.reset()
    res = client.post(
        "/auth/register",
        json={"org_name": "Formats Corp", "email": email, "password": "password123"},
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _upload(client, headers, name, data, mime="application/octet-stream"):
    return client.post(
        "/documents",
        headers=headers,
        files={"file": (name, data, mime)},
        data={"visibility": "org"},
    )


def test_upload_and_search_docx_pptx_and_image(client):
    headers = _headers(client, "formats1@corp.local")
    for name, data in [
        ("handbook.docx", _make_docx()),
        ("deck.pptx", _make_pptx()),
        ("scan.png", _png_bytes(_text_image(["Refund window is 30 days", "Contact support"]))),
    ]:
        res = _upload(client, headers, name, data)
        assert res.status_code == 200, (name, res.text)
        assert res.json()["status"] == "processed"
        assert res.json()["chunk_count"] >= 1

    res = client.post("/query", headers=headers, json={"question": "What is the X200 warranty period?"})
    assert res.status_code == 200
    filenames = {c["filename"] for c in res.json()["citations"]}
    assert filenames & {"handbook.docx", "deck.pptx"}


def test_upload_error_status_codes(client):
    headers = _headers(client, "formats2@corp.local")
    assert _upload(client, headers, "old.doc", b"\xd0\xcf\x11\xe0").status_code == 415
    assert _upload(client, headers, "broken.docx", b"not a zip").status_code == 422
    blank = _png_bytes(Image.new("RGB", (300, 150), "white"))
    res = _upload(client, headers, "blank.png", blank)
    assert res.status_code == 422 and "No readable text" in res.json()["detail"]


def test_upload_size_limit(client, monkeypatch):
    from app.routers import documents as documents_router

    class Tiny:
        MAX_UPLOAD_MB = 0  # anything non-empty is too large

    monkeypatch.setattr(documents_router, "get_settings", lambda: Tiny())
    headers = _headers(client, "formats3@corp.local")
    res = _upload(client, headers, "a.txt", b"hello")
    assert res.status_code == 413
