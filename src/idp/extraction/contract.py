"""Deterministic contract extraction: regex rules over the running text, mapped back to boxes."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from idp.documents.model import Document
from idp.extraction.parse import find_amounts, find_dates
from idp.extraction.result import Extraction, Field
from idp.extraction.textindex import TextIndex

F = re.IGNORECASE | re.DOTALL
LAWS = {
    "deutschem": "Germany",
    "österreichischem": "Austria",
    "schweizerischem": "Switzerland",
    "englischem": "England and Wales",
    "französischem": "France",
}
CLAUSE_HEADINGS = {
    "confidentiality": r"confidentiality|vertraulichkeit|confidentialit[ée]",
    "limitation_of_liability": (
        r"limitation of liability|haftungsbegrenzung|limitation de responsabilit"
    ),
    "termination_for_convenience": r"termination for convenience|ordentliche k(?:ü|u)ndigung",
    "data_protection": r"data protection|datenschutz|protection des donn",
    "non_solicitation": r"non-solicitation|abwerbeverbot|non-sollicitation",
}


def extract(doc: Document, ex: Extraction) -> None:
    """Fill `ex` with the key terms of a contract."""
    idx = TextIndex(doc)
    text = idx.text

    def put(name: str, value: Any, start: int, end: int, base: float = 0.92) -> None:
        span = idx.locate(start, end)
        ex.fields[name] = Field(
            value,
            base * (span.conf if span else 1.0),
            "rule",
            span.page if span else None,
            span.box if span else None,
            text[start:end],
        )

    page = doc.pages[0]
    top = [p for line in page.lines[:6] for p in line.phrases]
    if top:
        title = max(top, key=lambda p: p.height)
        ex.fields["title"] = Field(title.text, 0.85 * title.conf, "rule", 1, title.box, title.text)

    if m := re.search(
        r"\b(?:between|zwischen)\s+(?P<a>[^,]{3,120}),.*?\)\W{0,3}\s*(?:and|und)\s+"
        r"(?P<b>[^,]{3,120}),",
        text,
        F,
    ):
        put("party_a", m.group("a").strip(), m.start("a"), m.end("a"))
        put("party_b", m.group("b").strip(), m.start("b"), m.end("b"))

    _date_after(
        r"takes effect on|tritt am|effective (?:date|from|as of)|prend effet le",
        "effective_date",
        text,
        put,
    )
    _date_after(r"ending on|bis zum|expires on|endet am", "end_date", text, put)

    if m := re.search(
        r"does not renew automatically|verlängert sich nicht automatisch|no automatic renewal",
        text,
        F,
    ):
        put("auto_renewal", False, m.start(), m.end(), 0.95)
    elif m := re.search(
        r"renews? automatically|automatically renew|verlängert sich .{0,60}?automatisch", text, F
    ):
        put("auto_renewal", True, m.start(), m.end(), 0.95)
    else:
        ex.fields["auto_renewal"] = Field(False, 0.6, "rule")

    _int(
        r"periods? of (\d{1,3}) months|um jeweils (\d{1,3}) monate",
        "renewal_period_months",
        text,
        put,
    )
    _int(
        r"at least (\d{1,3}) days'? (?:written |prior )?notice|frist von (\d{1,3}) tagen|"
        r"(\d{1,3}) days'? (?:prior )?written notice",
        "notice_period_days",
        text,
        put,
    )
    _int(
        r"within (\d{1,3}) days of (?:receipt|invoice)|payable within (\d{1,3}) days|"
        r"innerhalb von (\d{1,3}) tagen",
        "payment_terms_days",
        text,
        put,
    )

    if m := re.search(r"governed by (?:the laws? of )?(?P<law>[^,.;]{3,60})", text, F):
        put("governing_law", m.group("law").strip(), m.start("law"), m.end("law"))
    elif m := re.search(r"unterliegt\s+(?P<law>\w+)\s+recht", text, F):
        put(
            "governing_law",
            LAWS.get(m.group("law").lower(), m.group("law")),
            m.start("law"),
            m.end("law"),
        )

    if m := re.search(r"limited to|begrenzt|plafonnée? à", text, F):
        window_start = max(0, m.start() - 40) if "begrenzt" in m.group(0) else m.end()
        window = text[window_start : window_start + 45]
        amounts = find_amounts(window)
        if amounts:
            raw = amounts[-1][1] if "begrenzt" in m.group(0) else amounts[0][1]
            value = amounts[-1][0] if "begrenzt" in m.group(0) else amounts[0][0]
            s = window_start + window.find(raw)
            put("liability_cap", value, s, s + len(raw))

    clauses = []
    for key, pattern in CLAUSE_HEADINGS.items():
        if re.search(rf"(?:\d+\.|§\s?\d+)\s+(?:{pattern})", text, F):
            clauses.append(key)
    ex.fields["clauses"] = Field(sorted(clauses), 0.85, "rule")


Put = Callable[..., None]


def _date_after(pattern: str, name: str, text: str, put: Put) -> None:
    if m := re.search(pattern, text, F):
        window = text[m.end() : m.end() + 40]
        dates = find_dates(window)
        if dates:
            s = m.end() + window.find(dates[0][1])
            put(name, dates[0][0], s, s + len(dates[0][1]))


def _int(pattern: str, name: str, text: str, put: Put) -> None:
    if m := re.search(pattern, text, F):
        group = next(i for i in range(1, (m.lastindex or 0) + 1) if m.group(i))
        put(name, int(m.group(group)), m.start(group), m.end(group))
