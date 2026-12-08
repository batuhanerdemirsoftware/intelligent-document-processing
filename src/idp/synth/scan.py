"""Turn a text PDF into a "scanned" one: rendered pixels, slight skew, noise, blur, JPEG."""

from __future__ import annotations

import io
import random
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter


def degrade(img: Image.Image, rng: random.Random) -> Image.Image:
    """Make a clean page look scanned (grey paper, skew up to about 1 degree, noise, blur)."""
    gray = img.convert("L")
    angle = rng.uniform(-1.0, 1.0)
    gray = gray.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    noise = Image.effect_noise(gray.size, rng.uniform(14, 26)).point(lambda p: 128 + (p - 128) // 3)
    gray = ImageChops.add(ImageChops.subtract(gray, Image.new("L", gray.size, 18)), noise, 1, -110)
    gray = gray.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.7)))
    buf = io.BytesIO()
    gray.save(buf, "JPEG", quality=rng.randint(55, 75))
    buf.seek(0)
    return Image.open(buf).convert("L")


def pdf_pages(pdf: Path, dpi: int) -> list[Image.Image]:
    """Render every page of a PDF to a PIL image."""
    doc = pdfium.PdfDocument(str(pdf))
    try:
        return [page.render(scale=dpi / 72).to_pil() for page in doc]
    finally:
        doc.close()


def scan(pdf: Path, out: Path, rng: random.Random, dpi: int = 200) -> None:
    """Write a scanned copy as an image PDF (`.pdf`) or a single image (`.png` / `.jpg`)."""
    pages = [degrade(p, rng) for p in pdf_pages(pdf, dpi)]
    if out.suffix == ".pdf":
        pages[0].save(out, "PDF", resolution=dpi, save_all=True, append_images=pages[1:])
    elif out.suffix == ".jpg":
        pages[0].save(out, "JPEG", quality=80, dpi=(dpi, dpi))
    else:
        pages[0].save(out, "PNG", dpi=(dpi, dpi), optimize=True)
