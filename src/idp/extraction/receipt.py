"""Deterministic receipt extraction: merchant, date, items, total, VAT, payment method."""

from __future__ import annotations

import re

from idp.documents.model import Document
from idp.extraction.anchors import find_labels, norm, value_near
from idp.extraction.parse import (
    find_amounts,
    find_currency,
    find_dates,
    parse_amount,
    parse_quantity,
)
from idp.extraction.result import Extraction, Field, Item

LABELS = {
    "total": ["total", "summe", "total ttc", "gesamt", "zu zahlen", "betrag"],
    "tax_amount": ["incl. vat", "incl vat", "vat", "enth. mwst.", "mwst.", "dont tva", "tva"],
}
_QTY_LINE = re.compile(r"^\s*(\d{1,3})\s*[xX×]\s*(\d+[.,]\d{2})\s*$")


def extract(doc: Document, ex: Extraction) -> None:
    """Fill `ex` from a receipt."""
    page = doc.pages[0]
    for line in page.lines:
        if any(c.isalpha() for c in line.text):
            p = line.phrases[0]
            ex.fields["merchant_name"] = Field(
                line.text.replace("   ", " "),
                0.92 * p.conf,
                "rule",
                page.number,
                line.box,
                line.text,
            )
            break
    for line in page.lines:
        if dates := find_dates(line.text):
            ex.fields["receipt_date"] = Field(
                dates[0][0],
                0.9 * min(w.conf for w in line.words),
                "rule",
                page.number,
                line.box,
                dates[0][1],
            )
            break
    labels = find_labels(doc, LABELS)
    total_line = None
    for m in labels["total"]:
        if hit := value_near(doc, m, parse_amount, below=False):
            ex.fields["total"] = Field(
                hit.value, 0.95 * hit.conf, "rule", hit.page, hit.box, hit.raw
            )
            if cur := find_currency(hit.raw):
                ex.fields["currency"] = Field(cur, 0.9, "rule", hit.page, hit.box, hit.raw)
            total_line = m.line_index
            break
    for m in labels["tax_amount"]:
        amounts = find_amounts(page.lines[m.line_index].text)
        if amounts:
            p = page.lines[m.line_index].phrases[-1]
            ex.fields["tax_amount"] = Field(
                amounts[-1][0], 0.9 * p.conf, "rule", page.number, p.box, amounts[-1][1]
            )
            break
    folded = norm(doc.text)
    method = (
        "card"
        if re.search(r"\b(card|karte|carte)", folded)
        else ("cash" if re.search(r"\b(cash|bar|especes)\b", folded) else None)
    )
    if method:
        ex.fields["payment_method"] = Field(method, 0.9, "rule")
    ex.items = _items(doc, total_line)


def _items(doc: Document, total_line: int | None) -> list[Item]:
    page = doc.pages[0]
    start = next((i for i, ln in enumerate(page.lines) if find_dates(ln.text)), 0) + 1
    end = total_line if total_line is not None else len(page.lines)
    items: list[Item] = []
    pending: tuple[str, str] | None = None
    for line in page.lines[start:end]:
        if m := _QTY_LINE.match(line.text.replace("   ", " ")):
            pending = (m.group(1), m.group(2))
            continue
        if len(line.phrases) < 2:
            continue
        amount = parse_amount(line.phrases[-1].text)
        desc = " ".join(p.text for p in line.phrases[:-1])
        if amount is None or not any(c.isalpha() for c in desc):
            continue
        conf = min(w.conf for w in line.words)
        qty = parse_quantity(pending[0]) if pending else parse_quantity("1")
        unit = parse_amount(pending[1]) if pending else amount
        p_amount = line.phrases[-1]
        items.append(
            Item(
                description=Field(desc, 0.9 * conf, "rule", page.number, line.phrases[0].box, desc),
                quantity=Field(
                    qty, 0.9 * conf, "rule", page.number, line.box, pending[0] if pending else ""
                ),
                unit_price=Field(
                    unit, 0.9 * conf, "rule", page.number, line.box, pending[1] if pending else ""
                ),
                amount=Field(
                    amount, 0.95 * p_amount.conf, "rule", page.number, p_amount.box, p_amount.text
                ),
            )
        )
        pending = None
    return items
