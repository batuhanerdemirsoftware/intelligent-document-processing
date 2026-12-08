"""Words with positions. Coordinates are fractions of the page (0..1, origin top left)."""

from __future__ import annotations

from dataclasses import dataclass, field

Box = tuple[float, float, float, float]  # x0, y0, x1, y1


def union(boxes: list[Box]) -> Box:
    """Smallest box around all boxes."""
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


@dataclass(frozen=True)
class Word:
    """One word on one page; `conf` is 1.0 for a text layer, Tesseract's confidence for OCR."""

    text: str
    box: Box
    conf: float = 1.0

    @property
    def height(self) -> float:
        """Height of the word box."""
        return self.box[3] - self.box[1]


@dataclass
class Phrase:
    """Words on one line with normal word spacing between them (a cell, a label, a value)."""

    words: list[Word]

    @property
    def text(self) -> str:
        """The phrase's text, words joined by spaces."""
        return " ".join(w.text for w in self.words)

    @property
    def box(self) -> Box:
        """Bounding box of the phrase."""
        return union([w.box for w in self.words])

    @property
    def conf(self) -> float:
        """Lowest word confidence (one bad character can change a number)."""
        return min(w.conf for w in self.words)

    @property
    def height(self) -> float:
        """Median word height, a proxy for font size."""
        hs = sorted(w.height for w in self.words)
        return hs[len(hs) // 2]


@dataclass
class Line:
    """A visual line: phrases left to right."""

    phrases: list[Phrase]

    @property
    def words(self) -> list[Word]:
        """All words of the line, left to right."""
        return [w for p in self.phrases for w in p.words]

    @property
    def text(self) -> str:
        """Phrases joined with a wide gap marker so columns stay visible."""
        return "   ".join(p.text for p in self.phrases)

    @property
    def box(self) -> Box:
        """Bounding box of the line."""
        return union([p.box for p in self.phrases])


@dataclass
class Page:
    """One page: its words, lines and whether OCR produced them."""

    number: int
    width: float  # points (PDF) or pixels (image)
    height: float
    words: list[Word]
    ocr: bool
    lines: list[Line] = field(default_factory=list)
    angle: float = 0.0  # deskew rotation applied before OCR (degrees; the viewer repeats it)

    @property
    def text(self) -> str:
        """Plain text of the page, one visual line per line."""
        return "\n".join(line.text for line in self.lines)


@dataclass
class Document:
    """A read document."""

    pages: list[Page]
    media_type: str

    @property
    def ocr(self) -> bool:
        """Whether any page needed OCR."""
        return any(p.ocr for p in self.pages)

    @property
    def text(self) -> str:
        """Plain text of all pages."""
        return "\n\n".join(p.text for p in self.pages)
