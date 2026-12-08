"""Arithmetic, tax and date checks; they raise or lower field confidence and add issues."""

from __future__ import annotations

from decimal import Decimal

from idp.extraction.result import Extraction, Field, Issue

TOLERANCE = Decimal("0.02")


def _near(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCE


def _boost(f: Field | None, to: float = 0.98) -> None:
    if f is not None and f.value is not None:
        f.confidence = max(f.confidence, to)


def _cap(f: Field | None, to: float = 0.5) -> None:
    if f is not None:
        f.confidence = min(f.confidence, to)


def line_items(ex: Extraction) -> None:
    """Each line: quantity x unit price = amount; repair an unreadable quantity if it is exact."""
    for i, item in enumerate(ex.items, start=1):
        q, u, a = item.quantity.value, item.unit_price.value, item.amount.value
        if a is None or u is None or u == 0:
            continue
        if q is None or not _near(q * u, a):
            derived = a / u
            if (
                derived == derived.to_integral_value()
                or (derived * 2) == (derived * 2).to_integral_value()
            ):
                old = q
                item.quantity = Field(
                    derived.normalize(),
                    0.6,
                    "derived",
                    item.quantity.page,
                    item.quantity.box,
                    item.quantity.raw,
                )
                ex.issues.append(
                    Issue(
                        "quantity_derived",
                        "warning",
                        f"Line {i}: quantity read as {old if old is not None else 'unreadable'}; "
                        f"{derived.normalize()} makes the line add up (amount ÷ unit price).",
                        [f"items.{i - 1}.quantity"],
                    )
                )
            else:
                _cap(item.amount)
                ex.issues.append(
                    Issue(
                        "line_mismatch",
                        "error",
                        f"Line {i}: {q} × {u} ≠ {a}.",
                        [f"items.{i - 1}.amount"],
                    )
                )
        else:
            for f in item.fields().values():
                _boost(f, 0.97)


def invoice_totals(ex: Extraction) -> None:
    """Lines add up to the subtotal; subtotal x rate = tax; subtotal + tax = total."""
    f = ex.fields
    sub, tax, total = (f.get(k) for k in ("subtotal", "tax_amount", "total"))
    rate = f.get("tax_rate")
    ok_sum = ok_tax = ok_total = None
    if ex.items and sub and sub.value is not None:
        lines = sum((it.amount.value for it in ex.items if it.amount.value is not None), Decimal(0))
        ok_sum = _near(lines, sub.value)
        if not ok_sum:
            ex.issues.append(
                Issue(
                    "lines_vs_subtotal",
                    "error",
                    f"Line items add up to {lines}, the subtotal says {sub.value}.",
                    ["subtotal"],
                )
            )
    if sub and tax and rate and None not in (sub.value, tax.value, rate.value):
        expected = (sub.value * rate.value / 100).quantize(Decimal("0.01"))
        ok_tax = _near(expected, tax.value)
        if not ok_tax:
            ex.issues.append(
                Issue(
                    "tax_mismatch",
                    "error",
                    f"{rate.value}% of {sub.value} is {expected}, the tax says {tax.value}.",
                    ["tax_amount", "tax_rate"],
                )
            )
    if sub and tax and total and None not in (sub.value, tax.value, total.value):
        ok_total = _near(sub.value + tax.value, total.value)
        if not ok_total:
            ex.issues.append(
                Issue(
                    "total_mismatch",
                    "error",
                    f"{sub.value} + {tax.value} ≠ total {total.value}.",
                    ["total"],
                )
            )
    if ok_total:
        for x in (sub, tax, total):
            _boost(x)
        if ok_tax:
            _boost(rate)
    elif ok_total is False:
        for x in (sub, tax, total):
            _cap(x)


def receipt_totals(ex: Extraction) -> None:
    """Receipt lines add up to the total."""
    total = ex.fields.get("total")
    if not ex.items or total is None or total.value is None:
        return
    lines = sum((it.amount.value for it in ex.items if it.amount.value is not None), Decimal(0))
    if _near(lines, total.value):
        _boost(total)
    else:
        _cap(total)
        ex.issues.append(
            Issue(
                "lines_vs_total",
                "error",
                f"Items add up to {lines}, the receipt total is {total.value}.",
                ["total"],
            )
        )


def dates(ex: Extraction) -> None:
    """Due date not before the issue date; contract end after its start."""
    pairs = [("issue_date", "due_date"), ("effective_date", "end_date")]
    for start, end in pairs:
        a, b = ex.fields.get(start), ex.fields.get(end)
        if a and b and a.value and b.value and b.value < a.value:
            _cap(b, 0.4)
            ex.issues.append(
                Issue(
                    "date_order",
                    "error",
                    f"{end.replace('_', ' ')} {b.value} is before "
                    f"{start.replace('_', ' ')} {a.value}.",
                    [end],
                )
            )
