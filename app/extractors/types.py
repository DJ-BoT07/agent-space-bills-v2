"""What an extractor proposes. Every value is the text *as printed* plus the word ids it
came from, so the verifier can check it against the page and draw its box."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.layout.types import DocLayout, Word


@dataclass
class Cited:
    value: str | None = None  # as printed
    word_ids: list[str] = field(default_factory=list)
    # True when only the value's position chose it (largest font, a line above an address),
    # with no label or phrase naming it: the assembler scores it below the review threshold.
    positional: bool = False

    @classmethod
    def of(cls, words: list[Word], text: str | None = None, positional: bool = False) -> "Cited":
        if not words:
            return cls()
        return cls(text if text is not None else " ".join(w.text for w in words), [w.id for w in words], positional)

    def __bool__(self) -> bool:
        return self.value is not None


@dataclass
class CandidateLine:
    page: int
    description: Cited = field(default_factory=Cited)
    code: Cited = field(default_factory=Cited)
    quantity: Cited = field(default_factory=Cited)
    uom: Cited = field(default_factory=Cited)
    rate: Cited = field(default_factory=Cited)
    total: Cited = field(default_factory=Cited)
    printed_number: Cited = field(default_factory=Cited)  # "No." column, for checks only


AmountKind = Literal["previous_balance", "payment", "balance_forward", "other_billed", "subtotal", "subtotal_running"]


@dataclass
class CandidateAmount:
    kind: AmountKind
    label: Cited
    amount: Cited
    currency: Cited = field(default_factory=Cited)  # empty = the document's base currency
    in_amount_due: bool | None = None
    after_line: int = 0  # number of line items printed before it (for running subtotals)
    from_line: int = 0  # a section subtotal covers lines [from_line, after_line) only


@dataclass
class CandidateTax:
    label: Cited
    amount: Cited
    rate: Cited = field(default_factory=Cited)
    base: Cited = field(default_factory=Cited)  # the taxable amount, when printed ('$213.49 x 5%')
    after_line: int | None = None  # where it is printed among the lines (section totals include it)
    from_line: int = 0


@dataclass
class CandidateDocument:
    extractor: str
    header: dict[str, Cited] = field(default_factory=dict)
    lines: list[CandidateLine] = field(default_factory=list)
    taxes: list[CandidateTax] = field(default_factory=list)
    amounts: list[CandidateAmount] = field(default_factory=list)
    declared_total: Cited = field(default_factory=Cited)
    tax_total_printed: Cited = field(default_factory=Cited)  # a printed "Total taxes", check only
    declared_totals_seen: list[Cited] = field(default_factory=list)  # every printed amount due, check only
    # A bare '$' resolved from the parties' addresses: (ISO code, the '$' cited, the address cited)
    currency_inferred: tuple[str, "Cited", "Cited"] | None = None
    layout_kind: str = "unknown"  # table | cards | none
    notes: list[str] = field(default_factory=list)  # review reasons found while extracting


HEADER_KEYS = (
    "document_number", "document_date", "issuer_name", "issuer_id", "recipient_name",
    "recipient_id", "currency", "billing_period_start", "billing_period_end", "due_date",
)


class Extractor(Protocol):
    name: str

    def extract(self, doc: DocLayout) -> CandidateDocument: ...
