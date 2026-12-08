"""Running text with a map back to word boxes, for regex rules over paragraphs (contracts)."""

from __future__ import annotations

from dataclasses import dataclass

from idp.documents.model import Box, Document, union


@dataclass
class Span:
    """Where a regex match sits on the page."""

    page: int
    box: Box
    conf: float


class TextIndex:
    """All words of a document joined by spaces, with character offsets per word."""

    def __init__(self, doc: Document) -> None:
        parts: list[str] = []
        self._spans: list[tuple[int, int, int, Box, float]] = []
        pos = 0
        for page in doc.pages:
            for line in page.lines:
                for word in line.words:
                    parts.append(word.text)
                    self._spans.append(
                        (pos, pos + len(word.text), page.number, word.box, word.conf)
                    )
                    pos += len(word.text) + 1
        self.text = " ".join(parts)

    def locate(self, start: int, end: int) -> Span | None:
        """Page, box and lowest confidence of the words covering text[start:end]."""
        hit = [s for s in self._spans if s[1] > start and s[0] < end]
        if not hit:
            return None
        page = hit[0][2]
        same = [s for s in hit if s[2] == page]
        return Span(page, union([s[3] for s in same]), min(s[4] for s in same))
