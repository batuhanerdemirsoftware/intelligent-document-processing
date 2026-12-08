"""Narrow till receipts (80 mm thermal paper look)."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas

from idp.schema import LineItem, ReceiptData
from idp.synth import fonts
from idp.synth.data import FOOTER, MERCHANT_ITEMS, MERCHANTS
from idp.synth.locale import fmt_amount, fmt_money, fmt_qty

WIDTH = 227.0  # 80 mm
CENT = Decimal("0.01")
WORDS = {
    "en": {
        "total": "TOTAL",
        "vat": "incl. VAT {rate}%",
        "card": "Paid by card",
        "cash": "Paid in cash",
        "thanks": "Thank you!",
        "vat_no": "VAT No.",
    },
    "de": {
        "total": "SUMME",
        "vat": "enth. MwSt. {rate} %",
        "card": "Kartenzahlung",
        "cash": "Bar bezahlt",
        "thanks": "Vielen Dank!",
        "vat_no": "USt-IdNr.",
    },
    "fr": {
        "total": "TOTAL TTC",
        "vat": "dont TVA {rate} %",
        "card": "Payé par carte",
        "cash": "Payé en espèces",
        "thanks": "Merci de votre visite !",
        "vat_no": "N° TVA",
    },
}


@dataclass
class ReceiptSpec:
    """A receipt and its ground truth."""

    truth: ReceiptData
    lang: str
    rate: Decimal
    time: str


def make_spec(rng: random.Random, merchant_index: int) -> ReceiptSpec:
    """Random items at one of the fictional merchants."""
    name, currency, lang, rate = MERCHANTS[merchant_index % len(MERCHANTS)]
    taxi = [("Taxi fare", Decimal("14.80")), ("Waiting time", Decimal("3.20"))]
    pool = taxi if "Taxi" in name else [i for i in MERCHANT_ITEMS[lang] if "Taxi" not in i[0]]
    lines = []
    for desc, price in rng.sample(pool, k=rng.randint(1, min(4, len(pool)))):
        qty = Decimal(rng.randint(1, 3))
        lines.append(
            LineItem(
                description=desc,
                quantity=qty,
                unit_price=price,
                amount=(qty * price).quantize(CENT),
            )
        )
    total = sum((li.amount for li in lines), Decimal(0))
    tax = (total * rate / (100 + rate)).quantize(CENT, ROUND_HALF_UP)
    truth = ReceiptData(
        merchant_name=name,
        receipt_date=date(2026, 2, 1) + timedelta(days=rng.randint(0, 240)),
        currency=currency,
        line_items=lines,
        tax_amount=tax,
        total=total,
        payment_method=rng.choice(["card", "cash"]),
    )
    return ReceiptSpec(
        truth=truth, lang=lang, rate=rate, time=f"{rng.randint(7, 21):02d}:{rng.randint(0, 59):02d}"
    )


def render(spec: ReceiptSpec, path: Path) -> None:
    """Draw the receipt as a narrow text PDF."""
    fonts.register()
    t, words, lang = spec.truth, WORDS[spec.lang], spec.lang
    extra = sum(1 for li in t.line_items if li.quantity > 1)
    height = 250.0 + 16 * (len(t.line_items) + extra)
    c = Canvas(str(path), pagesize=(WIDTH, height), invariant=1)
    y = height - 30
    c.setFont("Mono-Bold", 11)
    c.drawCentredString(WIDTH / 2, y, t.merchant_name)
    c.setFont("Mono", 8)
    c.drawCentredString(WIDTH / 2, y - 13, "Market Street 3 · fictional")
    c.drawCentredString(WIDTH / 2, y - 24, f"{words['vat_no']} XX000000000")
    day = t.receipt_date.strftime("%d.%m.%Y" if lang == "de" else "%d/%m/%Y")
    c.drawString(14, y - 44, f"{day}  {spec.time}")
    y -= 66
    c.setFont("Mono", 8.5)
    for li in t.line_items:
        if li.quantity > 1:
            c.drawString(14, y, f"{fmt_qty(li.quantity, lang)} x {fmt_amount(li.unit_price, lang)}")
            y -= 12
        c.drawString(14, y, li.description[:24])
        c.drawRightString(WIDTH - 14, y, fmt_amount(li.amount, lang))
        y -= 16
    c.setDash(2, 2)
    c.line(14, y + 6, WIDTH - 14, y + 6)
    c.setDash()
    c.setFont("Mono-Bold", 11)
    c.drawString(14, y - 10, words["total"])
    c.drawRightString(WIDTH - 14, y - 10, fmt_money(t.total, t.currency, lang))
    c.setFont("Mono", 8)
    c.drawString(14, y - 26, words["vat"].format(rate=fmt_qty(spec.rate, lang)))
    c.drawRightString(WIDTH - 14, y - 26, fmt_amount(t.tax_amount or Decimal(0), lang))
    c.drawString(14, y - 40, words[t.payment_method or "card"])
    c.drawCentredString(WIDTH / 2, y - 62, words["thanks"])
    c.setFont("Mono", 5.5)
    c.drawCentredString(WIDTH / 2, 12, FOOTER)
    c.showPage()
    c.save()
