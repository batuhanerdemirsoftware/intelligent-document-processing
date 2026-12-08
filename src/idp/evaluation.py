"""Field-level precision/recall and the "auto-approved but wrong" rate on the synthetic corpus."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from idp.documents.reader import check, read
from idp.llm.base import Provider
from idp.pipeline import Outcome, Policy, process
from idp.validation.suppliers import SupplierMaster

BUYER = "Alder & Finch Studio GmbH"
SKIP = {"line_items", "clauses"}


def same(a: Any, b: Any) -> bool:
    """Compare an extracted value with the truth (numbers numerically, text exactly)."""
    if a is None or b is None:
        return a is b
    if isinstance(b, bool) or isinstance(a, bool):
        return bool(a == b)
    if isinstance(b, int | float) or isinstance(a, Decimal):
        try:
            return bool(Decimal(str(a)) == Decimal(str(b)))
        except ArithmeticError:
            return False
    return " ".join(str(a).split()) == " ".join(str(b).split())


@dataclass
class Counts:
    """Precision/recall counters for one field."""

    predicted: int = 0
    expected: int = 0
    correct: int = 0

    def row(self) -> dict[str, Any]:
        """Return the counts plus precision and recall."""
        p = self.correct / self.predicted if self.predicted else None
        r = self.correct / self.expected if self.expected else None
        return {
            "predicted": self.predicted,
            "expected": self.expected,
            "correct": self.correct,
            "precision": None if p is None else round(p, 3),
            "recall": None if r is None else round(r, 3),
        }


@dataclass
class Report:
    """Everything the eval measures."""

    provider: str
    documents: int = 0
    type_correct: int = 0
    fields: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    by_group: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    auto_approved: int = 0
    auto_approved_wrong: list[str] = field(default_factory=list)
    flags: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    docs: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        """Serialise."""
        rate = len(self.auto_approved_wrong) / self.auto_approved if self.auto_approved else 0.0
        total = Counts(
            sum(c.predicted for c in self.fields.values()),
            sum(c.expected for c in self.fields.values()),
            sum(c.correct for c in self.fields.values()),
        )
        return {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "provider": self.provider,
            "documents": self.documents,
            "doc_type_accuracy": f"{self.type_correct}/{self.documents}",
            "auto_approved": self.auto_approved,
            "auto_approved_but_wrong": len(self.auto_approved_wrong),
            "auto_approved_but_wrong_rate": round(rate, 3),
            "auto_approved_but_wrong_docs": self.auto_approved_wrong,
            "overall": total.row(),
            "flags_caught": {k: f"{v[0]}/{v[1]}" for k, v in sorted(self.flags.items())},
            "fields": {k: v.row() for k, v in sorted(self.fields.items())},
            "groups": {k: v.row() for k, v in sorted(self.by_group.items())},
            "documents_detail": self.docs,
        }


def _items_match(outcome: Outcome, truth: list[dict[str, Any]]) -> tuple[int, int, int]:
    got = [{k: f.value for k, f in it.fields().items()} for it in outcome.extraction.items]
    left = list(truth)
    correct = 0
    for g in got:
        for t in left:
            if fuzz.ratio(str(g["description"]), t["description"]) >= 90 and all(
                same(g[k], t[k]) for k in ("quantity", "unit_price", "amount")
            ):
                correct += 1
                left.remove(t)
                break
    return len(got), len(truth), correct


def run(
    corpus: Path, provider: Provider | None, master_csv: Path, policy: Policy | None = None
) -> Report:
    """Process every corpus document in order (duplicates see the earlier ones)."""
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    master = SupplierMaster.from_csv(master_csv)
    seen: dict[tuple[str, str], str] = {}
    report = Report(provider.name if provider else "rules only")
    for item in manifest:
        doc = read(check((corpus / item["file"]).read_bytes()))

        def dup(key: dict[str, Any], doc_id: str = item["doc_id"]) -> str | None:
            k = (str(key["supplier_name"]), str(key["invoice_number"]))
            if None in (key["supplier_name"], key["invoice_number"]):
                return None
            if k in seen and seen[k] != doc_id:
                return seen[k]
            seen.setdefault(k, doc_id)
            return None

        out = process(
            doc, master=master, buyer_name=BUYER, llm=provider, duplicate_of=dup, policy=policy
        )
        report.documents += 1
        report.type_correct += out.extraction.doc_type == item["doc_type"]
        truth = item["truth"]
        wrong: list[str] = []
        group = f"{item['doc_type']}/{'scanned' if item['scanned'] else 'text'}"
        if item["layout"] == "letter":
            group = "invoice/held-out layout"
        for name, expected in truth.items():
            if name in SKIP:
                continue
            got = (
                out.extraction.value(name) if out.extraction.doc_type == item["doc_type"] else None
            )
            c, g = report.fields[f"{item['doc_type']}.{name}"], report.by_group[group]
            for counter in (c, g):
                counter.expected += expected is not None
                counter.predicted += got is not None
                counter.correct += expected is not None and same(got, expected)
            if expected is not None and not same(got, expected):
                wrong.append(name)
        if "clauses" in truth:
            got_c = set(out.extraction.value("clauses") or [])
            c = report.fields["contract.clauses"]
            c.predicted += len(got_c)
            c.expected += len(truth["clauses"])
            c.correct += len(got_c & set(truth["clauses"]))
            if got_c != set(truth["clauses"]):
                wrong.append("clauses")
        if "line_items" in truth:
            p, e, k = _items_match(out, truth["line_items"])
            c = report.fields[f"{item['doc_type']}.line_items"]
            c.predicted, c.expected, c.correct = c.predicted + p, c.expected + e, c.correct + k
            if k != e or p != e:
                wrong.append("line_items")
        expect = item.get("expect") or {}
        codes = {i.code for i in out.extraction.issues}
        for flag, code in (
            ("duplicate_of", "duplicate"),
            ("unknown_supplier", "unknown_supplier"),
            ("arithmetic_error", "line_mismatch"),
        ):
            if expect.get(flag):
                report.flags[code][1] += 1
                report.flags[code][0] += code in codes
                if out.decision == "auto_approved":
                    wrong.append(f"missed {code}")
        if out.decision == "auto_approved":
            report.auto_approved += 1
            if wrong:
                report.auto_approved_wrong.append(item["doc_id"])
        report.docs.append(
            {
                "doc_id": item["doc_id"],
                "group": group,
                "lang": item["lang"],
                "decision": out.decision,
                "wrong": wrong,
            }
        )
    return report


def write(report: Report, out: Path) -> None:
    """Write report.json and a readable report.md."""
    out.mkdir(parents=True, exist_ok=True)
    data = report.to_json()
    (out / "report.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    lines = [
        f"# Extraction eval ({data['provider']})",
        "",
        f"- Documents: {data['documents']} (document type correct: {data['doc_type_accuracy']})",
        f"- Auto-approved: {data['auto_approved']}; auto-approved but wrong: "
        f"{data['auto_approved_but_wrong']} (rate {data['auto_approved_but_wrong_rate']})",
        f"- All fields: precision {data['overall']['precision']}, "
        f"recall {data['overall']['recall']}",
        "- Planted problems caught: "
        + ", ".join(f"{k} {v}" for k, v in data["flags_caught"].items()),
        "",
        "| Field | Precision | Recall | Correct / expected |",
        "|---|---|---|---|",
    ]
    for name, row in data["fields"].items():
        lines.append(
            f"| {name} | {row['precision']} | {row['recall']} | "
            f"{row['correct']}/{row['expected']} |"
        )
    lines += ["", "| Group | Precision | Recall |", "|---|---|---|"]
    for name, row in data["groups"].items():
        lines.append(f"| {name} | {row['precision']} | {row['recall']} |")
    lines += ["", "| Document | Group | Decision | Wrong fields |", "|---|---|---|---|"]
    for d in data["documents_detail"]:
        lines.append(
            f"| {d['doc_id']} | {d['group']} | {d['decision']} | {', '.join(d['wrong']) or '-'} |"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
