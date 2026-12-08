"""Find a label on the page and read the value next to it (same phrase, to the right, below)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from idp.documents.model import Box, Document, Line, Phrase
from idp.extraction.parse import fold

T = TypeVar("T")


def norm(text: str) -> str:
    """Fold case and accents and unify "N°", "Nº", "No." and OCR's "N?" to "no "."""
    t = fold(text)
    t = re.sub(r"\bn\s?[°º?o]\.?(?=[\s:]|$)", "no", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


@dataclass
class Hit:
    """A value found next to a label."""

    value: object
    page: int
    box: Box
    raw: str
    conf: float  # OCR confidence of the words used (1.0 for a text layer)


@dataclass
class LabelMatch:
    """Where a label was found."""

    page: int
    line_index: int
    phrase_index: int
    phrase: Phrase
    remainder: str  # text after the label inside the same phrase


def find_labels(doc: Document, table: dict[str, list[str]]) -> dict[str, list[LabelMatch]]:
    """Match labels at the start of phrases; the longest label wins (so "Total HT" is not "Total")."""
    entries = sorted(((norm(lbl), name) for name, lbls in table.items() for lbl in lbls),
                     key=lambda e: -len(e[0]))
    found: dict[str, list[LabelMatch]] = {name: [] for name in table}
    for page in doc.pages:
        for li, line in enumerate(page.lines):
            for pi, phrase in enumerate(line.phrases):
                text = norm(phrase.text)
                for label, name in entries:
                    if text == label or (text.startswith(label) and not text[len(label)].isalpha()):
                        rest = _strip_label(phrase.text, len(label.split()))
                        found[name].append(LabelMatch(page.number, li, pi, phrase, rest))
                        break
    return found


def _strip_label(text: str, label_words: int) -> str:
    rest = " ".join(text.split()[label_words:])
    return rest.lstrip(" :#.-")


def value_near(
    doc: Document, match: LabelMatch, parse: Callable[[str], T | None], below: bool = True
) -> Hit | None:
    """Read the value of a label: after it in the phrase, then to its right, then just below."""
    page = doc.pages[match.page - 1]
    line = page.lines[match.line_index]
    if match.remainder:
        value = parse(match.remainder)
        if value is not None:
            return Hit(value, match.page, match.phrase.box, match.remainder, match.phrase.conf)
    for phrase in line.phrases[match.phrase_index + 1 : match.phrase_index + 3]:
        value = parse(phrase.text)
        if value is not None:
            return Hit(value, match.page, phrase.box, phrase.text, phrase.conf)
    if below:
        return _below(page.lines, match, parse)
    return None


def _below(lines: list[Line], match: LabelMatch, parse: Callable[[str], T | None]) -> Hit | None:
    lx0, _, lx1, ly1 = match.phrase.box
    height = match.phrase.height
    for line in lines[match.line_index + 1 : match.line_index + 3]:
        if line.box[1] - ly1 > height * 3:
            break
        for phrase in line.phrases:
            px0, _, px1, _ = phrase.box
            if px0 < lx1 + 0.02 and px1 > lx0 - 0.02:  # horizontally overlapping
                value = parse(phrase.text)
                if value is not None:
                    return Hit(value, match.page, phrase.box, phrase.text, phrase.conf)
    return None


def first_hit(
    doc: Document, matches: list[LabelMatch], parse: Callable[[str], T | None]
) -> Hit | None:
    """The first label occurrence that has a readable value."""
    for m in matches:
        hit = value_near(doc, m, parse)
        if hit:
            return hit
    return None
