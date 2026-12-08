"""Group words into lines and phrases from their positions alone (works for text and OCR)."""

from __future__ import annotations

import itertools

from idp.documents.model import Line, Page, Phrase, Word


def build_lines(words: list[Word]) -> list[Line]:
    """Cluster words into lines by vertical overlap, then split lines at wide gaps."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.box[1] + w.box[3]) / 2):
        mid = (word.box[1] + word.box[3]) / 2
        if rows:
            row = rows[-1]
            top = min(w.box[1] for w in row)
            bottom = max(w.box[3] for w in row)
            if top - word.height * 0.15 <= mid <= bottom + word.height * 0.15:
                row.append(word)
                continue
        rows.append([word])
    return [Line(_phrases(sorted(row, key=lambda w: w.box[0]))) for row in rows]


def _phrases(row: list[Word]) -> list[Phrase]:
    # A gap wider than ~1.6 average character widths starts a new phrase (column, label/value).
    chars = sum(len(w.text) for w in row) or 1
    char_w = sum(w.box[2] - w.box[0] for w in row) / chars
    gap_limit = max(char_w * 1.6, 0.012)
    out: list[Phrase] = [Phrase([row[0]])]
    for prev, word in itertools.pairwise(row):
        if word.box[0] - prev.box[2] > gap_limit:
            out.append(Phrase([word]))
        else:
            out[-1].words.append(word)
    return out


def finish(page: Page) -> Page:
    """Fill in the page's lines."""
    page.lines = build_lines(page.words) if page.words else []
    return page
