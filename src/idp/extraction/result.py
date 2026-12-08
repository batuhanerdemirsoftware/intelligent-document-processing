"""Extraction output: every field carries its value, confidence, source and page region."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from idp.documents.model import Box

Source = Literal["rule", "llm", "master", "derived", "human"]
Severity = Literal["error", "warning"]


@dataclass
class Field:
    """One extracted value and where it came from."""

    value: Any
    confidence: float
    source: Source
    page: int | None = None
    box: Box | None = None
    raw: str = ""

    def to_json(self) -> dict[str, Any]:
        """Serialise for storage and the review UI."""
        return {
            "value": None
            if self.value is None
            else str(self.value)
            if not isinstance(self.value, bool | int | list)
            else self.value,
            "confidence": round(self.confidence, 3),
            "source": self.source,
            "page": self.page,
            "box": [round(v, 4) for v in self.box] if self.box else None,
            "raw": self.raw,
        }


@dataclass
class Item:
    """One line item with its own confidence and row region."""

    description: Field
    quantity: Field
    unit_price: Field
    amount: Field

    def fields(self) -> dict[str, Field]:
        """Return the four cells by name."""
        return {
            "description": self.description,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "amount": self.amount,
        }


@dataclass
class Issue:
    """A validation finding shown to the reviewer."""

    code: str
    severity: Severity
    message: str
    fields: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        """Serialise."""
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "fields": self.fields,
        }


@dataclass
class Extraction:
    """Everything extracted from one document."""

    doc_type: str
    doc_type_confidence: float
    language: str
    fields: dict[str, Field] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    def value(self, name: str) -> Any:
        """Return a field's value, or None if it was not found."""
        f = self.fields.get(name)
        return f.value if f else None

    def to_json(self) -> dict[str, Any]:
        """Serialise for storage and the review UI."""
        return {
            "doc_type": self.doc_type,
            "doc_type_confidence": round(self.doc_type_confidence, 3),
            "language": self.language,
            "fields": {k: v.to_json() for k, v in self.fields.items()},
            "items": [{k: f.to_json() for k, f in it.fields().items()} for it in self.items],
            "issues": [i.to_json() for i in self.issues],
        }
