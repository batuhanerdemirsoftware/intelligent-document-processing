"""Safe intake: check the file, read its text layer, OCR the pages that have none."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Any

import pdfplumber
import pypdfium2 as pdfium
import pytesseract
from PIL import Image, UnidentifiedImageError

from idp.documents.layout import finish
from idp.documents.model import Document, Page, Word

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20
MAX_PIXELS = 60_000_000  # per page, images and rendered PDF pages alike
OCR_DPI = 300
OCR_LANGS = "eng+deu+fra"
MIN_TEXT_CHARS = 25  # fewer characters than this on a page means "scanned": OCR it
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

MAGIC = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"II*\x00": "image/tiff",
    b"MM\x00*": "image/tiff",
}


class RejectedError(ValueError):
    """The file is not something we read (type, size, encryption, page count)."""


@dataclass(frozen=True)
class Upload:
    """A checked upload: bytes, detected type and content hash."""

    data: bytes
    media_type: str
    sha256: str


def check(data: bytes) -> Upload:
    """Accept PDF, PNG, JPEG and TIFF by content (never by file name), up to 20 MB."""
    if not data:
        raise RejectedError("empty file")
    if len(data) > MAX_BYTES:
        raise RejectedError("file larger than 20 MB")
    media = next((m for magic, m in MAGIC.items() if data.startswith(magic)), None)
    if media is None:
        raise RejectedError("unsupported file type (PDF, PNG, JPEG or TIFF only)")
    return Upload(data, media, hashlib.sha256(data).hexdigest())


def read(upload: Upload) -> Document:
    """Turn an upload into pages of positioned words."""
    if upload.media_type == "application/pdf":
        return Document(_read_pdf(upload.data), upload.media_type)
    try:
        image = Image.open(io.BytesIO(upload.data))
        _check_pixels(image.width * image.height)
        frames = getattr(image, "n_frames", 1)
        if frames > MAX_PAGES:
            raise RejectedError(f"more than {MAX_PAGES} pages")
        pages = []
        for i in range(frames):
            image.seek(i)
            _check_pixels(image.width * image.height)
            pages.append(ocr_page(image.copy(), i + 1))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise RejectedError(f"unreadable image: {type(exc).__name__}") from exc
    return Document(pages, upload.media_type)


def _check_pixels(pixels: float) -> None:
    if pixels > MAX_PIXELS:
        raise RejectedError(
            f"page too large ({pixels / 1e6:.0f} M pixels, limit {MAX_PIXELS // 10**6} M)"
        )


def _render(page: Any, scale: float) -> Image.Image:
    """Render a PDF page, refusing sizes that would exhaust memory (pdfium has no own limit)."""
    width, height = page.get_size()
    _check_pixels(width * height * scale * scale)
    try:
        image: Image.Image = page.render(scale=scale).to_pil()
        return image
    except pdfium.PdfiumError as exc:
        raise RejectedError(f"cannot render page ({exc})") from exc


def _read_pdf(data: bytes) -> list[Page]:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise RejectedError(f"unreadable or encrypted PDF ({exc})") from exc
    try:
        if len(pdf) > MAX_PAGES:
            raise RejectedError(f"more than {MAX_PAGES} pages")
        if len(pdf) == 0:
            raise RejectedError("PDF has no pages")
        with pdfplumber.open(io.BytesIO(data)) as plumb:
            pages = []
            for i, ppage in enumerate(plumb.pages):
                words = _text_layer(ppage)
                if sum(len(w.text) for w in words) >= MIN_TEXT_CHARS:
                    pages.append(
                        finish(
                            Page(i + 1, float(ppage.width), float(ppage.height), words, ocr=False)
                        )
                    )
                else:
                    image = _render(pdf[i], OCR_DPI / 72)
                    pages.append(ocr_page(image, i + 1))
            return pages
    finally:
        pdf.close()


def _text_layer(page: Any) -> list[Word]:
    w, h = float(page.width), float(page.height)
    return [
        Word(str(x["text"]), (x["x0"] / w, x["top"] / h, x["x1"] / w, x["bottom"] / h))
        for x in page.extract_words(keep_blank_chars=False, x_tolerance=1.5, y_tolerance=2)
        if str(x["text"]).strip()
    ]


def skew_angle(gray: Image.Image) -> float:
    """Estimate page skew in degrees (projection profile: text rows are sharpest when level)."""
    small = gray.resize((500, max(1, int(gray.height * 500 / gray.width))))
    ink = small.point(lambda p: 255 if p < 140 else 0)

    def sharpness(angle: float) -> float:
        rows = ink.rotate(angle, resample=Image.Resampling.BILINEAR).resize((1, ink.height))
        values = list(rows.tobytes())  # mode "L": one byte per pixel
        mean = sum(values) / len(values)
        return float(sum((v - mean) ** 2 for v in values))

    best: float = max((a / 10 for a in range(-20, 21, 2)), key=sharpness)
    return max((best + d / 20 for d in (-1, 0, 1)), key=sharpness)


def ocr_page(image: Image.Image, number: int) -> Page:
    """Deskew, then OCR one page image with Tesseract (local, no network), keeping word boxes."""
    gray = image.convert("L")
    if gray.width < 1200:  # small photos: upscale so glyphs are ~30 px high
        factor = 1200 / gray.width
        gray = gray.resize((1200, int(gray.height * factor)), Image.Resampling.LANCZOS)
    angle = skew_angle(gray)
    if abs(angle) >= 0.1:
        gray = gray.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    data = pytesseract.image_to_data(
        gray, lang=OCR_LANGS, config="--oem 1 --psm 3", output_type=pytesseract.Output.DICT
    )
    W, H = gray.size  # noqa: N806
    words = []
    for text, conf, left, top, width, height in zip(
        data["text"],
        data["conf"],
        data["left"],
        data["top"],
        data["width"],
        data["height"],
        strict=True,
    ):
        if not str(text).strip() or float(conf) < 0:
            continue
        words.append(
            Word(
                str(text),
                (left / W, top / H, (left + width) / W, (top + height) / H),
                max(0.0, min(1.0, float(conf) / 100)),
            )
        )
    page = finish(Page(number, float(W), float(H), words, ocr=True))
    page.angle = angle if abs(angle) >= 0.1 else 0.0
    return page


def render_page(upload: Upload, number: int, angle: float = 0.0, width: int = 1100) -> bytes:
    """Render one page as PNG for the review screen, rotated like the OCR saw it."""
    if upload.media_type == "application/pdf":
        pdf = pdfium.PdfDocument(upload.data)
        try:
            if not 1 <= number <= len(pdf):
                raise RejectedError("no such page")
            page = pdf[number - 1]
            image = _render(page, width / page.get_width())
        finally:
            pdf.close()
    else:
        try:
            image = Image.open(io.BytesIO(upload.data))
            if number > getattr(image, "n_frames", 1) or number < 1:
                raise RejectedError("no such page")
            image.seek(number - 1)
            _check_pixels(image.width * image.height)
            image = image.convert("RGB")
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
            raise RejectedError(f"unreadable image: {type(exc).__name__}") from exc
        image = image.resize((width, max(1, int(image.height * width / image.width))))
    if angle:
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
