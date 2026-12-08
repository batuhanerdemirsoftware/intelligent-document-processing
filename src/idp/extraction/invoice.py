"""Deterministic invoice extraction: labelled fields, the line-item table, the supplier block."""

from __future__ import annotations

from decimal import Decimal

from rapidfuzz import fuzz

from idp.documents.model import Box, Document, Line, Phrase, union
from idp.extraction.anchors import Hit, find_labels, first_hit, norm, value_near
from idp.extraction.parse import (
    find_amounts,
    find_currency,
    find_percent,
    find_vat_id,
    is_amount,
    parse_amount,
    parse_date,
    parse_quantity,
)
from idp.extraction.result import Extraction, Field, Item

LABELS: dict[str, list[str]] = {
    "invoice_number": [
        "invoice no.",
        "invoice number",
        "invoice #",
        "invoice nr",
        "rechnungsnr.",
        "rechnungsnummer",
        "rechnung nr.",
        "n° de facture",
        "facture n°",
        "numéro de facture",
    ],
    "issue_date": [
        "invoice date",
        "date of issue",
        "date",
        "rechnungsdatum",
        "datum",
        "date de facture",
        "date d'émission",
    ],
    "due_date": [
        "due date",
        "payment due",
        "due",
        "fällig am",
        "fälligkeit",
        "zahlungsziel",
        "échéance",
        "date d'échéance",
    ],
    "subtotal": [
        "subtotal",
        "net amount",
        "net total",
        "total net",
        "zwischensumme",
        "nettobetrag",
        "summe netto",
        "total ht",
        "montant ht",
        "sous-total",
    ],
    "tax_amount": ["vat", "tax", "mwst.", "umsatzsteuer", "ust.", "tva"],
    "total": [
        "total due",
        "amount due",
        "total",
        "balance due",
        "gesamtbetrag",
        "rechnungsbetrag",
        "gesamtsumme",
        "total ttc",
        "net à payer",
        "montant ttc",
    ],
    # Longer labels that must *not* be read as the fields above.
    "_vat_id": [
        "vat no.",
        "vat reg. no.",
        "vat id",
        "vat number",
        "tva intracom.",
        "n° tva",
        "ust-idnr.",
        "ust-id",
    ],
    "_header": ["total ligne", "line total", "unit price", "prix unitaire"],
}
HEADER = {
    "description": [
        "description",
        "item",
        "items",
        "leistung",
        "beschreibung",
        "bezeichnung",
        "artikel",
        "désignation",
        "designation",
    ],
    "quantity": ["qty", "quantity", "menge", "anzahl", "qté", "quantité", "qte"],
    "unit_price": [
        "unit price",
        "rate",
        "price",
        "einzelpreis",
        "preis",
        "prix unitaire",
        "pu ht",
        "unitaire",
    ],
    "amount": ["amount", "line total", "total", "betrag", "gesamt", "montant", "total ligne"],
}
LEGAL_FORMS = (
    "ltd",
    "limited",
    "gmbh",
    "sarl",
    "sas",
    "llp",
    "plc",
    "ag",
    "kg",
    "inc",
    "s.a.",
    "ug",
    "bv",
)
STOP = (
    "subtotal",
    "net amount",
    "zwischensumme",
    "nettobetrag",
    "total ht",
    "montant ht",
    "sous-total",
    "total",
)


def _field(hit: Hit | None, base: float = 0.95) -> Field | None:
    if hit is None:
        return None
    return Field(hit.value, base * hit.conf, "rule", hit.page, hit.box, hit.raw)


def extract(doc: Document, ex: Extraction, buyer_name: str) -> None:
    """Fill `ex` with everything the layout rules can read."""
    labels = find_labels(doc, LABELS)
    text_parsers = {
        "invoice_number": _invoice_number,
        "issue_date": parse_date,
        "due_date": parse_date,
    }
    for name, parser in text_parsers.items():
        if f := _field(first_hit(doc, labels[name], parser)):
            ex.fields[name] = f
    for name in ("subtotal", "tax_amount", "total"):
        # Totals sit beside their labels at the bottom: take the lowest labelled amount.
        hits = [h for m in reversed(labels[name]) if (h := value_near(doc, m, money, False))]
        if hits:
            ex.fields[name] = _field(hits[0])  # type: ignore[assignment]
    for m in labels["tax_amount"]:
        if (rate := find_percent(m.phrase.text)) is not None:
            ex.fields["tax_rate"] = Field(
                rate, 0.95 * m.phrase.conf, "rule", m.page, m.phrase.box, m.phrase.text
            )
            break
    _supplier(doc, ex, buyer_name)
    _currency(doc, ex)
    ex.items = _items(doc)


def _invoice_number(text: str) -> str | None:
    token = text.strip().split(" ")[0].strip(":#")
    if len(token) >= 3 and any(c.isdigit() for c in token) and parse_date(text) is None:
        return token
    return None


def _supplier(doc: Document, ex: Extraction, buyer_name: str) -> None:
    page = doc.pages[0]
    candidates: list[Phrase] = []
    for line in page.lines:
        for phrase in line.phrases:
            if phrase.box[1] > 0.35:
                continue
            words = norm(phrase.text).replace(",", " ").split()
            if not any(w in LEGAL_FORMS for w in words):
                continue
            if len(words) <= 2:  # a wrapped name: "Hafenblick Catering" / "GmbH"
                above = _phrase_above(page.lines, phrase)
                if above is not None:
                    phrase = Phrase([*above.words, *phrase.words])
            if fuzz.token_sort_ratio(phrase.text, buyer_name) < 85:
                candidates.append(phrase)
    if candidates:
        best = max(candidates, key=lambda p: (round(p.height, 3), -p.box[1]))
        ex.fields["supplier_name"] = Field(
            best.text, 0.85 * best.conf, "rule", page.number, best.box, best.text
        )
    for p in doc.pages:
        for line in p.lines:
            if vat := find_vat_id(line.text):
                word = next((w for w in line.words if vat[:4] in w.text.upper()), line.words[0])
                ex.fields["supplier_vat_id"] = Field(
                    vat, 0.95 * word.conf, "rule", p.number, word.box, line.text
                )
                return


def _phrase_above(lines: list[Line], phrase: Phrase) -> Phrase | None:
    x0, y0, _, _ = phrase.box
    best = None
    for line in lines:
        for p in line.phrases:
            gap = y0 - p.box[3]
            if (
                0 <= gap < phrase.height * 1.2
                and abs(p.box[0] - x0) < 0.01
                and p.height >= phrase.height * 0.9
            ):
                best = p
    return best


def _currency(doc: Document, ex: Extraction) -> None:
    for name in ("total", "subtotal", "tax_amount"):
        f = ex.fields.get(name)
        if f and (cur := find_currency(f.raw)):
            ex.fields["currency"] = Field(cur, 0.95, "rule", f.page, f.box, f.raw)
            return
    if cur := find_currency(doc.text):
        ex.fields["currency"] = Field(cur, 0.7, "rule")


def _header_columns(line: Line) -> dict[str, float] | None:
    """Right edges of the table's columns if this line is the header row."""
    words = line.words
    cols: dict[str, float] = {}
    for name, labels in HEADER.items():
        for label in sorted(labels, key=len, reverse=True):
            parts = norm(label).split()
            for i in range(len(words) - len(parts) + 1):
                if [norm(w.text).strip(":") for w in words[i : i + len(parts)]] == parts:
                    cols.setdefault(name, words[i + len(parts) - 1].box[2])
                    break
            if name in cols:
                break
    if "description" in cols and "amount" in cols and len(cols) >= 3:
        return cols
    return None


def _items(doc: Document) -> list[Item]:
    for page in doc.pages:
        for li, line in enumerate(page.lines):
            cols = _header_columns(line)
            if cols:
                return _rows(page.number, page.lines[li + 1 :], cols, line.box[3] - line.box[1])
    return []


def _rows(page_no: int, lines: list[Line], cols: dict[str, float], height: float) -> list[Item]:
    numeric = {k: v for k, v in cols.items() if k != "description"}
    first_numeric = min(numeric.values()) - 0.12
    items: list[Item] = []
    last_bottom = None
    for line in lines:
        if any(norm(line.text).startswith(s) for s in STOP):
            break
        if last_bottom is not None and line.box[1] - last_bottom > height * 4:
            break
        desc: list[Phrase] = []
        cells: dict[str, Phrase] = {}
        for phrase in line.phrases:
            is_number = parse_quantity(phrase.text) is not None or is_amount(phrase.text)
            if phrase.box[2] < first_numeric or not (is_number or _noise(phrase.text)):
                desc.append(phrase)
                continue
            name = min(numeric, key=lambda k: abs(numeric[k] - phrase.box[2]))
            cells.setdefault(name, phrase)
        amount_p = cells.get("amount")
        amount = parse_amount(amount_p.text) if amount_p and is_amount(amount_p.text) else None
        if not desc or amount is None or amount_p is None:
            continue
        last_bottom = line.box[3]
        d_text = " ".join(p.text for p in desc)
        conf = min(p.conf for p in [*desc, *cells.values()])
        row_box = union([p.box for p in [*desc, *cells.values()]])

        def cell(name: str, value: object, p: Phrase | None, row_box: Box = row_box) -> Field:
            if p is None or value is None:
                return Field(None, 0.0, "rule", page_no, row_box, "")
            return Field(value, 0.95 * p.conf, "rule", page_no, p.box, p.text)

        qp, up = cells.get("quantity"), cells.get("unit_price")
        items.append(
            Item(
                description=Field(
                    d_text, 0.95 * conf, "rule", page_no, union([p.box for p in desc]), d_text
                ),
                quantity=cell("quantity", parse_quantity(qp.text) if qp else None, qp),
                unit_price=cell("unit_price", parse_amount(up.text) if up else None, up),
                amount=Field(
                    amount, 0.95 * amount_p.conf, "rule", page_no, amount_p.box, amount_p.text
                ),
            )
        )
    return items


def _noise(text: str) -> bool:
    """Short OCR garbage in a number column ("a", "al", "I") still belongs to that column."""
    return len(text) <= 3


def money(text: str) -> Decimal | None:
    """Return the last amount with decimals or a currency sign (never "20" of "20 %")."""
    found = find_amounts(text)
    return found[-1][0] if found else None
