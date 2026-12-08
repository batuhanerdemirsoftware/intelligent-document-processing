"""One document in, a checked extraction and a decision (auto-approve or review) out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from idp.documents.model import Document
from idp.extraction import contract, invoice, receipt
from idp.extraction.classify import classify, language
from idp.extraction.result import Extraction, Field, Issue
from idp.extraction.textindex import TextIndex
from idp.llm.base import Provider
from idp.llm.extract import LlmCall, ask, fill
from idp.schema import ContractData, InvoiceData, ReceiptData
from idp.validation import checks
from idp.validation.suppliers import SupplierMaster

REQUIRED = {
    "invoice": [
        "invoice_number",
        "supplier_name",
        "issue_date",
        "currency",
        "subtotal",
        "tax_amount",
        "total",
    ],
    "receipt": ["merchant_name", "receipt_date", "currency", "total"],
    "contract": ["title", "party_a", "party_b", "effective_date", "auto_renewal"],
}
LLM_FIELDS = {
    "invoice": [
        "invoice_number",
        "supplier_name",
        "supplier_vat_id",
        "issue_date",
        "due_date",
        "currency",
        "subtotal",
        "tax_amount",
        "total",
    ],
    "receipt": ["merchant_name", "receipt_date", "currency", "total", "tax_amount"],
    "contract": ["party_a", "party_b", "effective_date", "end_date", "governing_law"],
}
SCHEMAS: dict[str, type[BaseModel]] = {
    "invoice": InvoiceData,
    "receipt": ReceiptData,
    "contract": ContractData,
}
# Duplicate lookup: (supplier, invoice number, total, issue date) -> id of an earlier document.
DuplicateCheck = Callable[[dict[str, Any]], str | None]


@dataclass
class Policy:
    """When a document may skip human review."""

    threshold: float = 0.9
    auto_types: tuple[str, ...] = ("invoice", "receipt")  # contracts always go to a person
    min_type_confidence: float = 0.6


@dataclass
class Outcome:
    """The result of processing one document."""

    extraction: Extraction
    data: dict[str, Any] | None
    decision: str  # auto_approved | needs_review
    reasons: list[str] = field(default_factory=list)
    llm_calls: list[LlmCall] = field(default_factory=list)
    duplicate_of: str | None = None


def process(
    doc: Document,
    *,
    master: SupplierMaster,
    buyer_name: str,
    llm: Provider | None = None,
    llm_allowed: Callable[[], bool] = lambda: True,
    duplicate_of: DuplicateCheck | None = None,
    policy: Policy | None = None,
) -> Outcome:
    """Classify, extract with rules, fill gaps with the LLM, validate, decide."""
    policy = policy or Policy()
    calls: list[LlmCall] = []
    doc_type, type_conf = classify(doc, buyer_name)
    idx = TextIndex(doc)
    if type_conf < policy.min_type_confidence and llm is not None and llm_allowed():
        answer, call = ask(llm, doc.text, ["doc_type"])
        calls.append(call)
        if answer and answer.doc_type in REQUIRED:
            doc_type, type_conf = answer.doc_type, max(type_conf, 0.7)
    ex = Extraction(doc_type, type_conf, language(doc))
    if doc_type == "invoice":
        invoice.extract(doc, ex, buyer_name)
    elif doc_type == "receipt":
        receipt.extract(doc, ex)
    else:
        contract.extract(doc, ex)

    missing = [
        f
        for f in LLM_FIELDS[doc_type]
        if f not in ex.fields or ex.fields[f].value is None or ex.fields[f].confidence < 0.5
    ]
    if missing and llm is not None and llm_allowed():
        answer, call = ask(llm, doc.text, missing)
        calls.append(call)
        if answer:
            for name in missing:
                if name in ex.fields and ex.fields[name].confidence < 0.5:
                    del ex.fields[name]
            fill(ex, answer, idx)
        else:
            ex.issues.append(
                Issue(
                    "llm_failed",
                    "warning",
                    f"The LLM could not help with {', '.join(missing)}: {call.error}.",
                    missing,
                )
            )

    if doc_type == "invoice":
        _supplier(ex, master)
        checks.line_items(ex)
        checks.invoice_totals(ex)
    elif doc_type == "receipt":
        checks.line_items(ex)
        checks.receipt_totals(ex)
    checks.dates(ex)
    earlier = None
    if doc_type == "invoice" and duplicate_of is not None:
        key = {k: ex.value(k) for k in ("supplier_name", "invoice_number", "total", "issue_date")}
        if (earlier := duplicate_of(key)) is not None:
            ex.issues.append(
                Issue(
                    "duplicate",
                    "error",
                    f"Same supplier and invoice number as document {earlier}.",
                    ["invoice_number"],
                )
            )
    data = _typed(ex)
    decision, reasons = _decide(ex, data, policy)
    return Outcome(ex, data, decision, reasons, calls, earlier)


def revalidate(
    ex: Extraction,
    *,
    master: SupplierMaster,
    duplicate_of: DuplicateCheck | None = None,
    policy: Policy | None = None,
) -> tuple[dict[str, Any] | None, str, list[str]]:
    """Re-run every check after a person edited fields (their edits count as certain)."""
    policy = policy or Policy()
    ex.issues = [
        i
        for i in ex.issues
        if i.code == "llm_ungrounded"
        and all(ex.fields.get(f) and ex.fields[f].source == "llm" for f in i.fields)
    ]
    if ex.doc_type == "invoice":
        ex.fields.pop("supplier_id", None)  # matched again below (the name may have changed)
        _supplier(ex, master)
        checks.line_items(ex)
        checks.invoice_totals(ex)
    elif ex.doc_type == "receipt":
        checks.line_items(ex)
        checks.receipt_totals(ex)
    checks.dates(ex)
    if ex.doc_type == "invoice" and duplicate_of is not None:
        key = {k: ex.value(k) for k in ("supplier_name", "invoice_number", "total", "issue_date")}
        if (earlier := duplicate_of(key)) is not None:
            ex.issues.append(
                Issue(
                    "duplicate",
                    "error",
                    f"Same supplier and invoice number as document {earlier}.",
                    ["invoice_number"],
                )
            )
    data = _typed(ex)
    decision, reasons = _decide(ex, data, policy)
    return data, decision, reasons


def _supplier(ex: Extraction, master: SupplierMaster) -> None:
    name, vat = ex.value("supplier_name"), ex.value("supplier_vat_id")
    match = master.match(name, vat)
    if match is None:
        ex.issues.append(
            Issue(
                "unknown_supplier",
                "error",
                f"Supplier {name or '(not found)'} is not in the master list.",
                ["supplier_name"],
            )
        )
        return
    s = match.supplier
    old = ex.fields.get("supplier_name")
    conf = 0.99 if match.by == "vat_id" else 0.95 * match.score / 100
    if old is not None and old.source == "human":
        conf = 1.0
    ex.fields["supplier_name"] = Field(
        s.name,
        conf,
        "master",
        old.page if old else None,
        old.box if old else None,
        old.raw if old else "",
    )
    ex.fields["supplier_id"] = Field(s.supplier_id, conf, "master")
    if vat is None:
        ex.fields["supplier_vat_id"] = Field(s.vat_id, conf, "master")
    elif vat.upper() != s.vat_id.upper():
        ex.issues.append(
            Issue(
                "vat_id_mismatch",
                "error",
                f"VAT ID {vat} differs from the master list ({s.vat_id}).",
                ["supplier_vat_id"],
            )
        )
    cur = ex.fields.get("currency")
    if cur is None or cur.value is None:
        ex.fields["currency"] = Field(s.currency, 0.8, "master")
    elif cur.value != s.currency:
        ex.issues.append(
            Issue(
                "currency_unusual",
                "warning",
                f"{s.name} usually bills in {s.currency}, this says {cur.value}.",
                ["currency"],
            )
        )


LABELS = {
    "supplier_vat_id": "Supplier VAT ID",
    "party_a": "Party A",
    "party_b": "Party B",
    "tax_rate": "Tax rate (%)",
    "auto_renewal": "Renews automatically",
}


def label_of(name: str) -> str:
    """Human label of a field name."""
    return LABELS.get(name) or name.replace("_", " ").replace(".", " ").capitalize()


def _typed(ex: Extraction) -> dict[str, Any] | None:
    schema = SCHEMAS[ex.doc_type]
    values: dict[str, Any] = {
        k: f.value for k, f in ex.fields.items() if k in schema.model_fields and f.value is not None
    }
    if "line_items" in schema.model_fields:
        values["line_items"] = [
            cells
            for it in ex.items
            if None not in (cells := {k: f.value for k, f in it.fields().items()}).values()
        ]
    try:  # line items are validated here too, so a bad line becomes an issue, not a crash
        return schema.model_validate(values).model_dump(mode="json")
    except ValidationError as exc:
        for err in exc.errors():
            name = ".".join(str(p) for p in err["loc"])
            label = label_of(name)
            text = f"{label} is missing." if err["type"] == "missing" else f"{label}: {err['msg']}."
            ex.issues.append(Issue("schema", "error", text, [name]))
        return None


def _decide(ex: Extraction, data: dict[str, Any] | None, policy: Policy) -> tuple[str, list[str]]:
    reasons = []
    if ex.doc_type not in policy.auto_types:
        reasons.append(f"{ex.doc_type}s are always reviewed")
    if ex.doc_type_confidence < policy.min_type_confidence:
        reasons.append("document type uncertain")
    if data is None:
        reasons.append("required fields missing")
    reasons += [i.message for i in ex.issues if i.severity == "error"]
    low = [
        n
        for n in REQUIRED[ex.doc_type]
        if n in ex.fields and ex.fields[n].confidence < policy.threshold
    ]
    if low:
        reasons.append("low confidence: " + ", ".join(n.replace("_", " ") for n in low))
    weak_items = [
        i + 1
        for i, it in enumerate(ex.items)
        if min(f.confidence for f in it.fields().values()) < policy.threshold
    ]
    if weak_items:
        reasons.append("low confidence on line " + ", ".join(map(str, weak_items)))
    return ("needs_review" if reasons else "auto_approved"), reasons
