"""Three invoice layouts (classic, sidebar, compact) in English, German and French."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from idp.schema import InvoiceData, LineItem
from idp.synth import fonts
from idp.synth.data import BUYER, CATALOG, FOOTER, Supplier
from idp.synth.locale import (
    HELD_OUT_LABELS,
    INVOICE_LABELS,
    TAX_RATES,
    fmt_amount,
    fmt_date,
    fmt_money,
    fmt_qty,
)

W, H = A4
CENT = Decimal("0.01")
LAYOUTS = ("classic", "sidebar", "compact")
NUMBER_STYLES = ("INV-{y}-{n:04d}", "RE-{y}-{n:04d}", "F{y}-{n:04d}", "{n:06d}")


@dataclass
class InvoiceSpec:
    """Everything needed to draw one invoice; `truth` is what a perfect extractor returns."""

    truth: InvoiceData
    supplier: Supplier
    lang: str
    layout: str
    labels: dict[str, str]
    terms_days: int
    date_style: int
    arithmetic_error: bool = False


def make_spec(
    rng: random.Random, supplier: Supplier, layout: str, *, error: bool = False
) -> InvoiceSpec:
    """Draw random but plausible invoice contents for a supplier."""
    lang = supplier.language
    items_pool = CATALOG[supplier.category].get(lang) or next(
        iter(CATALOG[supplier.category].values())
    )
    lines: list[LineItem] = []
    for desc, price in rng.sample(items_pool, k=rng.randint(1, min(5, len(items_pool)))):
        hourly = any(w in desc.lower() for w in ("hour", "stunde", "jour", "zeit", "call"))
        qty = (
            Decimal(rng.choice(["1.5", "2", "2.5", "3"])) if hourly else Decimal(rng.randint(1, 12))
        )
        lines.append(
            LineItem(
                description=desc,
                quantity=qty,
                unit_price=price,
                amount=(qty * price).quantize(CENT, ROUND_HALF_UP),
            )
        )
    if error:  # the supplier's own mistake: one line total does not match qty x price
        bad = lines[0]
        lines[0] = bad.model_copy(update={"amount": bad.amount + Decimal("10.00")})
    subtotal = sum((li.amount for li in lines), Decimal(0))
    rate = TAX_RATES[supplier.country]
    tax = (subtotal * rate / 100).quantize(CENT, ROUND_HALF_UP)
    issue = date(2026, 1, 5) + timedelta(days=rng.randint(0, 290))
    terms = rng.choice([14, 30, 45])
    number = rng.choice(NUMBER_STYLES).format(y=issue.year, n=rng.randint(12, 9800))
    truth = InvoiceData(
        invoice_number=number,
        supplier_name=supplier.name,
        supplier_vat_id=supplier.vat_id,
        issue_date=issue,
        due_date=issue + timedelta(days=terms),
        currency=supplier.currency,
        line_items=lines,
        subtotal=subtotal,
        tax_rate=rate,
        tax_amount=tax,
        total=subtotal + tax,
    )
    return InvoiceSpec(
        truth=truth,
        supplier=supplier,
        lang=lang,
        layout=layout,
        labels=HELD_OUT_LABELS[lang] if layout == "letter" else rng.choice(INVOICE_LABELS[lang]),
        terms_days=terms,
        date_style=rng.randint(0, 1),
        arithmetic_error=error,
    )


def render(spec: InvoiceSpec, path: Path) -> None:
    """Draw the invoice as a text PDF."""
    fonts.register()
    canvas = Canvas(str(path), pagesize=A4, invariant=1)
    canvas.setTitle(f"Invoice {spec.truth.invoice_number}")
    canvas.setAuthor(spec.supplier.name)
    {"classic": _classic, "sidebar": _sidebar, "compact": _compact, "letter": _letter}[spec.layout](
        canvas, spec
    )
    canvas.setFont("Sans", 6.5)
    canvas.setFillColor(HexColor("#8a8a8a"))
    canvas.drawCentredString(W / 2, 22, FOOTER)
    canvas.showPage()
    canvas.save()


def _d(spec: InvoiceSpec, value: date | None) -> str:
    return fmt_date(value, spec.lang, spec.date_style) if value else ""


def _m(spec: InvoiceSpec, value: Decimal) -> str:
    return fmt_money(value, spec.truth.currency, spec.lang)


def _tax_label(spec: InvoiceSpec) -> str:
    rate = spec.truth.tax_rate or Decimal(0)
    return spec.labels["tax"].format(rate=fmt_qty(rate, spec.lang))


def _classic(c: Canvas, spec: InvoiceSpec) -> None:
    t, lb, s = spec.truth, spec.labels, spec.supplier
    c.setFont("Serif-Bold", 17)
    c.drawString(50, 785, s.name)
    c.setFont("Serif", 10)
    for i, line in enumerate(s.address):
        c.drawString(50, 768 - i * 13, line)
    c.setFont("Serif-Bold", 22)
    c.drawRightString(545, 785, lb["title"])
    c.setFont("Serif", 10)
    for i, (label, value) in enumerate(
        [
            (lb["number"], t.invoice_number),
            (lb["date"], _d(spec, t.issue_date)),
            (lb["due"], _d(spec, t.due_date)),
        ]
    ):
        c.drawString(360, 745 - i * 15, label)
        c.drawRightString(545, 745 - i * 15, value)
    c.setFont("Serif-Bold", 10)
    c.drawString(50, 690, lb["bill_to"])
    c.setFont("Serif", 10)
    for i, line in enumerate(BUYER["lines"]):
        c.drawString(50, 675 - i * 13, line)
    y = _table(c, spec, top=590, left=50, right=545, font="Serif", zebra=False)
    _totals(c, spec, y - 22, label_x=360, right=545, font="Serif")
    c.setFont("Serif", 9)
    c.drawString(50, 110, lb["terms"].format(days=spec.terms_days))
    c.drawString(50, 95, f"{lb['vat_id']} {s.vat_id}   ·   {lb['iban']} {s.iban}")


def _sidebar(c: Canvas, spec: InvoiceSpec) -> None:
    t, lb, s = spec.truth, spec.labels, spec.supplier
    c.setFillColor(HexColor("#e8eef3"))
    c.rect(0, 0, 175, H, stroke=0, fill=1)
    c.setFillColor(HexColor("#1b2a35"))
    c.setFont("Arial-Bold", 13)
    words, line, y = s.name.split(), "", 790
    for w in words:  # wrap the name inside the sidebar
        if c.stringWidth(f"{line} {w}".strip(), "Arial-Bold", 13) > 140:
            c.drawString(22, y, line)
            line, y = w, y - 16
        else:
            line = f"{line} {w}".strip()
    c.drawString(22, y, line)
    c.setFont("Arial", 9)
    for i, text in enumerate([*s.address, "", lb["vat_id"], s.vat_id, "", lb["iban"], s.iban[:22]]):
        c.drawString(22, y - 22 - i * 12, text)
    c.setFont("Arial-Bold", 26)
    c.drawString(200, 775, lb["title"])
    for i, (label, value) in enumerate(
        [
            (lb["number"], t.invoice_number),
            (lb["date"], _d(spec, t.issue_date)),
            (lb["due"], _d(spec, t.due_date)),
        ]
    ):
        x = 200 + i * 125
        c.setFont("Arial", 8.5)
        c.setFillColor(HexColor("#5b6670"))
        c.drawString(x, 742, label.upper())
        c.setFillColor(HexColor("#1b2a35"))
        c.setFont("Arial-Bold", 11)
        c.drawString(x, 727, value)
    c.setFont("Arial", 8.5)
    c.setFillColor(HexColor("#5b6670"))
    c.drawString(200, 690, lb["bill_to"].upper())
    c.setFillColor(HexColor("#1b2a35"))
    c.setFont("Arial", 10)
    for i, line in enumerate(BUYER["lines"]):
        c.drawString(200, 675 - i * 13, line)
    end = _table(c, spec, top=590, left=200, right=560, font="Arial", zebra=True)
    _totals(c, spec, end - 22, label_x=390, right=560, font="Arial")
    c.setFont("Arial", 9)
    c.drawString(200, 100, lb["terms"].format(days=spec.terms_days))


def _compact(c: Canvas, spec: InvoiceSpec) -> None:
    t, lb, s = spec.truth, spec.labels, spec.supplier
    c.setFont("Sans-Bold", 14)
    c.drawString(45, 790, s.name)
    c.setFont("Sans", 9)
    c.drawString(45, 776, " · ".join(s.address))
    c.drawString(45, 764, f"{lb['vat_id']}: {s.vat_id}")
    c.setFont("Sans-Bold", 18)
    c.drawRightString(550, 788, lb["title"])
    c.setStrokeColor(HexColor("#222222"))
    c.line(45, 752, 550, 752)
    c.setFont("Sans", 9.5)
    meta = [
        (lb["number"], t.invoice_number),
        (lb["date"], _d(spec, t.issue_date)),
        (lb["due"], _d(spec, t.due_date)),
    ]
    x = 45.0
    for label, value in meta:
        text = f"{label}: {value}"
        c.drawString(x, 736, text)
        x += c.stringWidth(text, "Sans", 9.5) + 26
    c.setFont("Sans-Bold", 9.5)
    c.drawString(360, 712, lb["bill_to"] + ":")
    c.setFont("Sans", 9.5)
    for i, line in enumerate(BUYER["lines"]):
        c.drawString(360, 698 - i * 12, line)
    y = _table(c, spec, top=620, left=45, right=550, font="Sans", zebra=False, money=True)
    c.setFont("Sans", 10)
    rows = [(lb["subtotal"], t.subtotal), (_tax_label(spec), t.tax_amount), (lb["total"], t.total)]
    for i, (label, amount) in enumerate(rows):
        c.setFont("Sans-Bold" if i == 2 else "Sans", 10)
        c.drawString(45, y - 25 - i * 15, f"{label}: {_m(spec, amount)}")
    c.setFont("Sans", 9)
    c.drawString(45, 95, f"{lb['iban']}: {s.iban}")
    c.drawString(45, 82, lb["terms"].format(days=spec.terms_days))


def _letter(c: Canvas, spec: InvoiceSpec) -> None:
    """Held-out layout: a letter with a sender line, a key/value box and unseen wording."""
    t, lb, s = spec.truth, spec.labels, spec.supplier
    c.setFont("Serif", 8)
    c.drawString(60, 800, f"{s.name} · {' · '.join(s.address)}")
    c.setFont("Serif", 10.5)
    for i, line in enumerate(BUYER["lines"]):
        c.drawString(60, 760 - i * 14, line)
    c.setFont("Serif-Bold", 15)
    c.drawString(60, 670, f"{lb['title']} — {s.name}")
    c.setStrokeColor(HexColor("#999999"))
    c.rect(330, 700, 220, 72, stroke=1, fill=0)
    c.setFont("Serif", 9.5)
    for i, (label, value) in enumerate(
        [
            (lb["number"], t.invoice_number),
            (lb["date"], _d(spec, t.issue_date)),
            (lb["due"], _d(spec, t.due_date)),
        ]
    ):
        c.drawString(340, 752 - i * 19, label)
        c.drawRightString(540, 752 - i * 19, value)
    y = _table(c, spec, top=620, left=60, right=550, font="Serif", zebra=False)
    _totals(c, spec, y - 22, label_x=370, right=550, font="Serif")
    c.setFont("Serif", 9)
    c.drawString(60, 110, lb["terms"].format(days=spec.terms_days))
    c.drawString(60, 96, f"{lb['vat_id']}: {s.vat_id}  ·  {lb['iban']}: {s.iban}")


def _table(
    c: Canvas,
    spec: InvoiceSpec,
    *,
    top: float,
    left: float,
    right: float,
    font: str,
    zebra: bool,
    money: bool = False,
) -> float:
    lb, lang = spec.labels, spec.lang
    qty_x, unit_x = right - 205, right - 105
    c.setFillColor(HexColor("#1b1b1b"))
    c.setFont(f"{font}-Bold", 9.5)
    c.drawString(left, top, lb["desc"])
    c.drawRightString(qty_x, top, lb["qty"])
    c.drawRightString(unit_x, top, lb["unit"])
    c.drawRightString(right, top, lb["amount"])
    c.setStrokeColor(HexColor("#444444"))
    c.line(left, top - 6, right, top - 6)
    y = top - 22

    def fmt(v: Decimal) -> str:
        return _m(spec, v) if money else fmt_amount(v, lang)

    for i, li in enumerate(spec.truth.line_items):
        if zebra and i % 2 == 0:
            c.setFillColor(HexColor("#f2f5f8"))
            c.rect(left - 4, y - 5, right - left + 8, 17, stroke=0, fill=1)
            c.setFillColor(HexColor("#1b1b1b"))
        c.setFont(font, 9.5)
        c.drawString(left, y, li.description)
        c.drawRightString(qty_x, y, fmt_qty(li.quantity, lang))
        c.drawRightString(unit_x, y, fmt(li.unit_price))
        c.drawRightString(right, y, fmt(li.amount))
        y -= 18
    c.line(left, y + 8, right, y + 8)
    return y


def _totals(
    c: Canvas, spec: InvoiceSpec, y: float, *, label_x: float, right: float, font: str
) -> None:
    t, lb = spec.truth, spec.labels
    rows = [(lb["subtotal"], t.subtotal), (_tax_label(spec), t.tax_amount), (lb["total"], t.total)]
    for i, (label, value) in enumerate(rows):
        c.setFont(f"{font}-Bold" if i == 2 else font, 10.5 if i == 2 else 10)
        c.drawString(label_x, y - i * 16, label)
        c.drawRightString(right, y - i * 16, _m(spec, value))
