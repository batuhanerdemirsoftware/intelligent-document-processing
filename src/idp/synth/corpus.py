"""The evaluation corpus: 58 documents with ground truth, fully determined by one seed."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from idp.synth import contracts, invoices, receipts
from idp.synth.data import UNKNOWN, load_suppliers
from idp.synth.scan import scan

SEED = 2026


@dataclass
class Item:
    """One document of the corpus."""

    doc_id: str
    file: str
    doc_type: str
    lang: str
    layout: str
    scanned: bool
    truth: dict[str, Any]
    expect: dict[str, Any] = field(default_factory=dict)


def build(out: Path, seed: int = SEED, demo: bool = False) -> list[Item]:
    """Generate the corpus into `out` (documents + manifest.json) and return the manifest."""
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    suppliers = load_suppliers()
    items: list[Item] = []
    specs: dict[str, invoices.InvoiceSpec] = {}

    def add_invoice(
        n: int, supplier: Any, layout: str, *, scan_as: str | None = None, error: bool = False
    ) -> Item:
        spec = invoices.make_spec(rng, supplier, layout, error=error)
        doc_id = f"inv-{n:02d}"
        specs[doc_id] = spec
        pdf = out / f"{doc_id}.pdf"
        invoices.render(spec, pdf)
        file = pdf.name
        if scan_as:
            file = f"{doc_id}-scan.{scan_as}"
            scan(pdf, out / file, rng)
            pdf.unlink()
        item = Item(
            doc_id,
            file,
            "invoice",
            spec.lang,
            layout,
            scan_as is not None,
            spec.truth.model_dump(mode="json"),
            {
                "arithmetic_error": error,
                "unknown_supplier": not supplier.known,
                "duplicate_of": None,
            },
        )
        items.append(item)
        return item

    n = 1
    for i in range(24):  # text invoices: every supplier, every layout
        add_invoice(n, suppliers[i % len(suppliers)], invoices.LAYOUTS[i % 3])
        n += 1
    for supplier in UNKNOWN:
        add_invoice(n, supplier, invoices.LAYOUTS[n % 3])
        n += 1
    for i in range(2):
        add_invoice(n, suppliers[(i * 3 + 1) % len(suppliers)], invoices.LAYOUTS[i], error=True)
        n += 1
    formats = ["pdf", "png", "jpg", "pdf", "png"]
    for i in range(10):  # scanned invoices
        add_invoice(
            n,
            suppliers[(i * 7 + 2) % len(suppliers)],
            invoices.LAYOUTS[(i + 1) % 3],
            scan_as=formats[i % len(formats)],
        )
        n += 1
    for i in range(6):  # held-out layout: wording the rules were never written for
        add_invoice(
            n, suppliers[(i * 3 + 2) % len(suppliers)], "letter", scan_as="pdf" if i >= 4 else None
        )
        n += 1
    for original in (items[3], items[10]):  # the same invoice sent again, this time scanned
        doc_id = f"inv-{n:02d}"
        spec_pdf = out / f"{doc_id}.pdf"
        invoices.render(specs[original.doc_id], spec_pdf)  # the very same document, re-sent
        file = f"{doc_id}-scan.pdf"
        scan(spec_pdf, out / file, rng)
        spec_pdf.unlink()
        items.append(
            Item(
                doc_id,
                file,
                "invoice",
                original.lang,
                original.layout,
                True,
                original.truth,
                {
                    "arithmetic_error": False,
                    "unknown_supplier": False,
                    "duplicate_of": original.doc_id,
                },
            )
        )
        n += 1
    for i in range(6):
        spec_r = receipts.make_spec(rng, i)
        doc_id = f"rcp-{i + 1:02d}"
        pdf = out / f"{doc_id}.pdf"
        receipts.render(spec_r, pdf)
        file = pdf.name
        if i >= 3:
            file = f"{doc_id}-photo.jpg"
            scan(pdf, out / file, rng, dpi=220)
            pdf.unlink()
        items.append(
            Item(
                doc_id,
                file,
                "receipt",
                spec_r.lang,
                "thermal",
                i >= 3,
                spec_r.truth.model_dump(mode="json"),
            )
        )
    for i in range(6):
        spec_c = contracts.make_spec(rng, suppliers[(i * 3) % len(suppliers)])
        doc_id = f"ctr-{i + 1:02d}"
        pdf = out / f"{doc_id}.pdf"
        contracts.render(spec_c, pdf)
        file = pdf.name
        if i >= 4:
            file = f"{doc_id}-scan.pdf"
            scan(pdf, out / file, rng)
            pdf.unlink()
        items.append(
            Item(
                doc_id,
                file,
                "contract",
                spec_c.lang,
                "running-text",
                i >= 4,
                spec_c.truth.model_dump(mode="json"),
            )
        )
    if demo:
        # text, scanned, held-out layout, unknown supplier, arithmetic error, a duplicate
        # (inv-45 re-sends inv-04), a photographed receipt and a scanned contract
        keep = {
            "inv-01",
            "inv-02",
            "inv-04",
            "inv-25",
            "inv-27",
            "inv-29",
            "inv-30",
            "inv-39",
            "inv-43",
            "inv-45",
            "rcp-01",
            "rcp-04",
            "ctr-01",
            "ctr-05",
        }
        for item in items:
            if item.doc_id not in keep:
                (out / item.file).unlink()
        items = [i for i in items if i.doc_id in keep]
    (out / "manifest.json").write_text(
        json.dumps([i.__dict__ for i in items], indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return items
