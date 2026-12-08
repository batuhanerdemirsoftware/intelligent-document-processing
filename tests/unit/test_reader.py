from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from idp.documents import reader
from idp.documents.reader import RejectedError, Upload, check, read, render_page
from tests.conftest import file_bytes


def _pdf(
    pages: int = 1, text: str = "Invoice 123 total 10.00 EUR due 2026-01-01", **kw: Any
) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, **kw)
    for _ in range(pages):
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_check_detects_type_by_content_not_name() -> None:
    assert check(_pdf()).media_type == "application/pdf"
    png = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(png, format="PNG")
    up = check(png.getvalue())
    assert up.media_type == "image/png"
    assert len(up.sha256) == 64


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"", "empty"), (b"MZ\x90\x00 not a document", "unsupported"), (b"<html>", "unsupported")],
)
def test_check_rejects(data: bytes, message: str) -> None:
    with pytest.raises(RejectedError, match=message):
        check(data)


def test_check_rejects_oversized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_BYTES", 10)
    with pytest.raises(RejectedError, match="larger"):
        check(b"%PDF-" + b"0" * 20)


def test_read_text_pdf_uses_the_text_layer() -> None:
    doc = read(check(_pdf()))
    assert not doc.ocr
    assert "Invoice 123" in doc.text


def test_read_rejects_broken_and_encrypted_pdfs() -> None:
    with pytest.raises(RejectedError, match="unreadable"):
        read(Upload(b"%PDF-1.4 garbage", "application/pdf", ""))
    encrypted = _pdf(encrypt="secret")
    with pytest.raises(RejectedError):
        read(check(encrypted))


def test_read_rejects_too_many_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reader, "MAX_PAGES", 2)
    with pytest.raises(RejectedError, match="more than 2 pages"):
        read(check(_pdf(pages=3)))


def test_read_rejects_unreadable_image() -> None:
    with pytest.raises(RejectedError, match="unreadable image"):
        read(Upload(b"\x89PNG\r\n\x1a\n broken", "image/png", ""))


def test_decompression_bomb_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    png = io.BytesIO()
    Image.new("L", (400, 400), 255).save(png, format="PNG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(RejectedError, match="unreadable image"):
        read(check(png.getvalue()))


def test_scanned_documents_are_ocred_and_deskewed(
    corpus: Path, manifest: dict[str, dict[str, Any]]
) -> None:
    doc = read(check(file_bytes(corpus, manifest, "inv-29")))
    assert doc.ocr
    assert manifest["inv-29"]["truth"]["invoice_number"] in doc.text.replace(" ", "")
    assert all(0 < w.conf <= 1 for w in doc.pages[0].words)


def test_render_page_pdf_and_image(corpus: Path, manifest: dict[str, dict[str, Any]]) -> None:
    pdf = check(file_bytes(corpus, manifest, "inv-01"))
    png = render_page(pdf, 1, width=300)
    assert Image.open(io.BytesIO(png)).width == 300
    img = check(file_bytes(corpus, manifest, "rcp-04"))
    rotated = render_page(img, 1, angle=0.7, width=200)
    assert Image.open(io.BytesIO(rotated)).width == 200
    with pytest.raises(RejectedError, match="no such page"):
        render_page(pdf, 2)
    with pytest.raises(RejectedError, match="no such page"):
        render_page(img, 3)


def test_oversized_pdf_page_is_rejected_before_rendering() -> None:
    # 200 x 200 inches without a text layer: rendering it for OCR would need ~3.6 G pixels
    huge = _pdf(text="", pagesize=(200 * 72, 200 * 72))
    with pytest.raises(RejectedError, match="page too large"):
        read(check(huge))
    with pytest.raises(RejectedError, match="page too large"):
        render_page(check(_pdf(pagesize=(72, 200 * 72))), 1)  # tall and narrow


def test_image_over_the_pixel_limit_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    png = io.BytesIO()
    Image.new("1", (300, 300), 1).save(png, format="PNG")
    monkeypatch.setattr(reader, "MAX_PIXELS", 50_000)  # Pillow itself only warns up to 2x
    with pytest.raises(RejectedError, match="page too large"):
        read(check(png.getvalue()))
    with pytest.raises(RejectedError, match="page too large"):
        render_page(check(png.getvalue()), 1)
