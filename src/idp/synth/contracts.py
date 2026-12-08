"""Supplier contracts in English and German, two to three pages of running text."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from idp.schema import ContractData
from idp.synth import fonts
from idp.synth.data import BUYER, FOOTER, Supplier
from idp.synth.locale import fmt_date, fmt_money

TITLES = {
    "en": ["Services Agreement", "Software Subscription Agreement", "Maintenance Agreement"],
    "de": ["Dienstleistungsvertrag", "Wartungsvertrag", "Rahmenvertrag über Druckleistungen"],
}
LAW = {
    "en": ("England and Wales", "the laws of England and Wales"),
    "de": ("Germany", "deutschem Recht"),
}


def add_months(d: date, months: int) -> date:
    """Calendar month arithmetic (day clamped to the month's length)."""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


@dataclass
class ContractSpec:
    """A contract and its ground truth."""

    truth: ContractData
    supplier: Supplier
    lang: str
    term_months: int
    cap_text: str | None


def make_spec(rng: random.Random, supplier: Supplier) -> ContractSpec:
    """Random but consistent key terms."""
    lang = "de" if supplier.language == "de" else "en"
    eff = date(2025, 9, 1) + timedelta(days=rng.randint(0, 400))
    term = rng.choice([12, 24, 36])
    auto = rng.random() < 0.6
    clauses = sorted(
        rng.sample(
            [
                "confidentiality",
                "limitation_of_liability",
                "termination_for_convenience",
                "data_protection",
                "non_solicitation",
            ],
            k=rng.randint(2, 4),
        )
    )
    notice = rng.choice([30, 60, 90])
    has_notice = auto or "termination_for_convenience" in clauses
    cap = (
        Decimal(rng.choice([25000, 50000, 100000]))
        if "limitation_of_liability" in clauses
        else None
    )
    truth = ContractData(
        title=rng.choice(TITLES[lang]),
        party_a=supplier.name,
        party_b=BUYER["name"],
        effective_date=eff,
        end_date=add_months(eff, term) - timedelta(days=1),
        auto_renewal=auto,
        renewal_period_months=12 if auto else None,
        notice_period_days=notice if has_notice else None,
        governing_law=LAW[lang][0],
        liability_cap=cap,
        payment_terms_days=rng.choice([14, 30, 45]),
        clauses=clauses,
    )
    cap_text = fmt_money(cap, supplier.currency, lang if lang == "de" else "en") if cap else None
    return ContractSpec(
        truth=truth, supplier=supplier, lang=lang, term_months=term, cap_text=cap_text
    )


def _sections_en(s: ContractSpec) -> list[tuple[str, str]]:
    t = s.truth

    def d(v: date | None) -> str:
        return fmt_date(v, "en", 0) if v else ""

    out = [
        (
            "1. Term",
            f'This Agreement takes effect on {d(t.effective_date)} (the "Effective Date") '
            f"and continues for an initial term of {s.term_months} months, ending on {d(t.end_date)}.",
        ),
        (
            "2. Renewal",
            f"Thereafter this Agreement renews automatically for successive periods of 12 months "
            f"unless either party gives at least {t.notice_period_days} days' written notice before "
            f"the end of the then-current term."
            if t.auto_renewal
            else "This Agreement does not renew automatically. Any extension must be agreed in writing "
            "and signed by both parties.",
        ),
        (
            "3. Services",
            "The Supplier provides the services described in Schedule 1 with "
            "reasonable skill and care and in accordance with good industry practice. The Customer "
            "provides the information and access the Supplier reasonably needs.",
        ),
        (
            "4. Fees and payment",
            f"The Supplier invoices the fees monthly in arrears. Invoices are "
            f"payable within {t.payment_terms_days} days of receipt. Late payments bear interest at "
            "the statutory rate.",
        ),
    ]
    n = 5
    texts = {
        "confidentiality": (
            "Confidentiality",
            "Each party keeps the other party's confidential "
            "information secret and uses it only to perform this Agreement. This "
            "obligation survives termination for three years.",
        ),
        "limitation_of_liability": (
            "Limitation of liability",
            f"Each party's total liability "
            f"arising out of or in connection with this Agreement is limited "
            f"to {s.cap_text}. Nothing limits liability for fraud or death "
            "or personal injury caused by negligence.",
        ),
        "termination_for_convenience": (
            "Termination for convenience",
            f"Either party may terminate "
            f"this Agreement for convenience by giving at least "
            f"{t.notice_period_days} days' written notice.",
        ),
        "data_protection": (
            "Data protection",
            "Where the Supplier processes personal data on "
            "behalf of the Customer, the parties enter into the data processing "
            "terms in Schedule 2.",
        ),
        "non_solicitation": (
            "Non-solicitation",
            "During the term and for six months after it, "
            "neither party solicits the other party's staff involved in the "
            "services.",
        ),
    }
    for key in t.clauses:
        head, body = texts[key]
        out.append((f"{n}. {head}", body))
        n += 1
    out += [
        (
            f"{n}. Notices",
            "Notices must be in writing and sent to the addresses above or to "
            "another address a party notifies in writing.",
        ),
        (
            f"{n + 1}. Entire agreement",
            "This Agreement and its schedules are the entire agreement "
            "between the parties and replace any earlier arrangements on its subject matter.",
        ),
        (
            f"{n + 2}. Governing law",
            f"This Agreement is governed by {LAW['en'][1]}, and the courts "
            "of that jurisdiction have exclusive jurisdiction.",
        ),
    ]
    return out


def _sections_de(s: ContractSpec) -> list[tuple[str, str]]:
    t = s.truth

    def d(v: date | None) -> str:
        return fmt_date(v, "de", 0) if v else ""

    out = [
        (
            "§ 1 Laufzeit",
            f"Dieser Vertrag tritt am {d(t.effective_date)} in Kraft und hat eine "
            f"Mindestlaufzeit von {s.term_months} Monaten bis zum {d(t.end_date)}.",
        ),
        (
            "§ 2 Verlängerung",
            f"Der Vertrag verlängert sich danach automatisch um jeweils 12 Monate, wenn er nicht mit "
            f"einer Frist von {t.notice_period_days} Tagen zum Ende der jeweiligen Laufzeit schriftlich "
            f"gekündigt wird."
            if t.auto_renewal
            else "Der Vertrag verlängert sich nicht automatisch. Eine Verlängerung bedarf einer "
            "schriftlichen Vereinbarung beider Parteien.",
        ),
        (
            "§ 3 Leistungen",
            "Der Auftragnehmer erbringt die in Anlage 1 beschriebenen Leistungen "
            "sorgfältig und nach dem Stand der Technik. Der Auftraggeber stellt die erforderlichen "
            "Informationen rechtzeitig bereit.",
        ),
        (
            "§ 4 Vergütung und Zahlung",
            f"Der Auftragnehmer stellt die Vergütung monatlich in "
            f"Rechnung. Rechnungen sind innerhalb von {t.payment_terms_days} Tagen nach Zugang zahlbar.",
        ),
    ]
    n = 5
    texts = {
        "confidentiality": (
            "Vertraulichkeit",
            "Die Parteien behandeln alle vertraulichen "
            "Informationen der jeweils anderen Partei streng vertraulich. Diese "
            "Pflicht gilt drei Jahre über das Vertragsende hinaus.",
        ),
        "limitation_of_liability": (
            "Haftungsbegrenzung",
            f"Die Haftung jeder Partei aus diesem "
            f"Vertrag ist auf {s.cap_text} begrenzt. Dies gilt nicht bei "
            "Vorsatz, grober Fahrlässigkeit oder Verletzung von Leben, "
            "Körper oder Gesundheit.",
        ),
        "termination_for_convenience": (
            "Ordentliche Kündigung",
            f"Jede Partei kann diesen Vertrag "
            f"mit einer Frist von {t.notice_period_days} Tagen "
            "ordentlich kündigen.",
        ),
        "data_protection": (
            "Datenschutz",
            "Soweit der Auftragnehmer personenbezogene Daten im "
            "Auftrag verarbeitet, schließen die Parteien eine Vereinbarung zur "
            "Auftragsverarbeitung gemäß Anlage 2.",
        ),
        "non_solicitation": (
            "Abwerbeverbot",
            "Während der Laufzeit und sechs Monate danach wirbt "
            "keine Partei Mitarbeitende der anderen Partei ab.",
        ),
    }
    for key in t.clauses:
        head, body = texts[key]
        out.append((f"§ {n} {head}", body))
        n += 1
    out += [
        (
            f"§ {n} Schriftform",
            "Änderungen und Ergänzungen dieses Vertrags bedürfen der Schriftform.",
        ),
        (
            f"§ {n + 1} Anwendbares Recht",
            f"Dieser Vertrag unterliegt {LAW['de'][1]}. Gerichtsstand ist Berlin.",
        ),
    ]
    return out


def render(spec: ContractSpec, path: Path) -> None:
    """Typeset the contract as a multi-page text PDF."""
    fonts.register()
    t = spec.truth
    title = ParagraphStyle(
        "t", fontName="Serif-Bold", fontSize=17, leading=22, alignment=TA_CENTER, spaceAfter=14
    )
    head = ParagraphStyle(
        "h", fontName="Serif-Bold", fontSize=11, leading=15, spaceBefore=10, spaceAfter=3
    )
    body = ParagraphStyle("b", fontName="Serif", fontSize=10.5, leading=15)
    addr = ", ".join(spec.supplier.address)
    buyer = ", ".join(BUYER["lines"][1:])
    if spec.lang == "de":
        intro = (
            f'zwischen <b>{t.party_a}</b>, {addr} ("Auftragnehmer"), und '
            f'<b>{t.party_b}</b>, {buyer} ("Auftraggeber").'
        )
        sections, sign = _sections_de(spec), ("Für den Auftragnehmer", "Für den Auftraggeber")
    else:
        intro = (
            f'This {t.title} (the "Agreement") is made between <b>{t.party_a}</b>, {addr} '
            f'(the "Supplier"), and <b>{t.party_b}</b>, {buyer} (the "Customer").'
        )
        sections, sign = _sections_en(spec), ("For the Supplier", "For the Customer")
    story = [Paragraph(t.title, title), Paragraph(intro, body), Spacer(1, 8)]
    for heading, text in sections:
        story += [Paragraph(heading, head), Paragraph(text, body)]
    story += [
        Spacer(1, 40),
        Paragraph(
            f"{sign[0]}: ____________________ &nbsp;&nbsp;&nbsp; {sign[1]}: ____________________",
            body,
        ),
    ]

    def footer(canvas: object, doc: object) -> None:
        canvas.setFont("Serif", 7)  # type: ignore[attr-defined]
        canvas.drawCentredString(A4[0] / 2, 22, f"{FOOTER} · {doc.page}")  # type: ignore[attr-defined]

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=70,
        rightMargin=70,
        topMargin=70,
        bottomMargin=60,
        invariant=1,
        title=t.title,
        author=t.party_a,
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
