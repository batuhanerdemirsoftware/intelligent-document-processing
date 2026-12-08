"""Register the TrueType fonts the generator draws with (installed in the Docker image)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT_FILES = {
    "Sans": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "Sans-Bold": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "Serif": "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "Serif-Bold": "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "Arial": "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "Arial-Bold": "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "Mono": "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "Mono-Bold": "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
}


@cache
def register() -> None:
    """Register every font once; fails loudly outside the Docker image."""
    for name, path in FONT_FILES.items():
        if not Path(path).exists():
            raise FileNotFoundError(f"{path} missing: run the generator inside the Docker image")
        pdfmetrics.registerFont(TTFont(name, path))
