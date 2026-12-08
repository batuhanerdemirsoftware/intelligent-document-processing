"""Offline stand-in for an LLM: reads the plain text (no layout) with simple patterns.

It is deliberately weaker than the layout rules, so it behaves like a second opinion that is
sometimes wrong: its answers only count when they can be found in the document (grounding).
"""

from __future__ import annotations

import json
import re

from idp.extraction.parse import find_amounts, find_dates, find_vat_id
from idp.llm.base import Completion, Prompt, estimate_tokens

_FENCE = re.compile(r"<document>\n(.*)\n</document>", re.DOTALL)


class MockProvider:
    """Deterministic and offline; answers in the same JSON shape a real model is asked for."""

    name = "mock"
    model = "mock-reader-v1"

    def complete(self, prompt: Prompt) -> Completion:
        """Answer the extraction prompt from the fenced text."""
        m = _FENCE.search(prompt.user)
        text = m.group(1) if m else ""
        wanted = re.findall(r"^- (\w+):", prompt.system, re.MULTILINE)
        answer: dict[str, object] = {}
        if "doc_type" in wanted:
            lowered = text.lower()
            answer["doc_type"] = (
                "contract"
                if "agreement" in lowered or "vertrag" in lowered
                else "receipt"
                if "thank" in lowered or "danke" in lowered
                else "invoice"
            )
        dates = [d.isoformat() for d, _ in find_dates(text)]
        amounts = [str(a) for a, _ in find_amounts(text)]
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        guesses: dict[str, object] = {
            "invoice_number": _number(text),
            "supplier_name": lines[0].split("   ")[0] if lines else None,
            "supplier_vat_id": find_vat_id(text),
            "issue_date": dates[0] if dates else None,
            "due_date": dates[1] if len(dates) > 1 else None,
            "total": max(amounts, key=lambda a: float(a)) if amounts else None,
            "merchant_name": lines[0] if lines else None,
            "receipt_date": dates[0] if dates else None,
            "effective_date": dates[0] if dates else None,
        }
        for name in wanted:
            if name in guesses and name not in answer:
                answer[name] = guesses[name]
        body = json.dumps(answer)
        return Completion(
            body, estimate_tokens(prompt.system + prompt.user), estimate_tokens(body), self.model
        )


def _number(text: str) -> str | None:
    m = re.search(
        r"(?:invoice|rechnung|facture)\D{0,20}?([A-Z]{0,3}-?\d{4}-\d{3,4}|\d{6})",
        text,
        re.IGNORECASE,
    )
    return m.group(1) if m else None
