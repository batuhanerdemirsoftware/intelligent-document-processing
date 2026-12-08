"""Decide invoice / receipt / contract from words and page shape (rules; the LLM only if unsure)."""

from __future__ import annotations

import re

from idp.documents.model import Document
from idp.extraction.parse import find_vat_id, fold

SIGNALS = {
    "invoice": [
        r"\binvoice\b",
        r"\brechnung",
        r"\bfacture\b",
        r"\biban\b",
        r"\bdue\b",
        r"\bfallig|zahlungsziel",
        r"\bech[eé]ance",
        r"\bbill to\b|\binvoice to\b",
        r"\bvat (?:no|reg)|ust-id|tva intracom|no tva",
    ],
    "receipt": [
        r"\bthank you\b|vielen dank|merci",
        r"\bpaid\b|kartenzahlung|bar bezahlt|pay[eé] ",
        r"\bsumme\b",
        r"\bincl\. vat|enth\. mwst|dont tva",
        r"\b\d{1,2}:\d{2}\b",
    ],
    "contract": [
        r"\bagreement\b|\bvertrag\b|\bcontrat\b",
        r"\bparty\b|\bparties\b|\bparteien\b",
        r"\bgoverned by\b|anwendbares recht|\bunterliegt\b",
        r"\bterm\b|\blaufzeit\b",
        r"\bnotice\b|\bkundigung",
        r"§\s?\d",
    ],
}
LANG_WORDS = {
    "en": r"\b(the|and|invoice|total|date|due|thank|agreement|of)\b",
    "de": r"\b(und|der|die|rechnung|datum|betrag|summe|vertrag|zwischen|mit)\b",
    "fr": r"\b(et|le|la|facture|total|date|merci|montant|des|du)\b",
}


def classify(doc: Document, buyer_name: str = "") -> tuple[str, float]:
    """Return (doc_type, confidence); confidence is the winner's share of all signals.

    Besides keywords, two layout-independent hints count for an invoice: the document is
    addressed to the buyer by name (till receipts never are), and it prints a VAT number.
    """
    text = fold(doc.text)
    scores = {t: sum(1 for p in pats if re.search(p, text)) for t, pats in SIGNALS.items()}
    if buyer_name and fold(buyer_name) in text:
        scores["invoice"] += 2
    if find_vat_id(doc.text):
        scores["invoice"] += 1
    page = doc.pages[0]
    if page.height / max(page.width, 1) > 1.6 and len(doc.pages) == 1:
        scores["receipt"] += 3  # long narrow page: till roll
    if len(doc.pages) > 1:
        scores["contract"] += 1
    best = max(scores, key=lambda k: scores[k])
    total = sum(scores.values()) or 1
    return best, scores[best] / total


def language(doc: Document) -> str:
    """Return the language with the most common-word hits."""
    text = fold(doc.text)
    counts = {lang: len(re.findall(p, text)) for lang, p in LANG_WORDS.items()}
    return max(counts, key=lambda k: counts[k])
