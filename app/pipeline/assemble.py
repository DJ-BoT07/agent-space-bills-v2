"""Turn an extractor's cited, as-printed proposal into normalised brief columns.

Every value written here is either parsed from cited words or a documented default
(adjustment_3 = 0, total_tax_amount = 0 when the bill shows none). Nothing is computed
to make totals agree; the reconciler only *checks*.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.config import get_settings
from app.extractors.types import CandidateAmount, CandidateDocument, Cited
from app.layout.types import DocLayout, union_bbox
from app.normalise.currency import currency_from_text
from app.normalise.dates import day_first_evidence, find_dates
from app.normalise.numbers import detect_locale, parse_number, parse_percent
from app.normalise.units import normalise_unit
from app.output.schema import HeaderOut, LineItemOut
from app.verify.grounding import ground

# A value chosen only by where it sits on the page (no label names it). 0.75 x the 0.85
# "uncovered" corroboration = 0.64: below REVIEW_THRESHOLD, so a person always looks at it.
POSITIONAL_PARSE = 0.75


@dataclass
class FieldRecord:
    key: str  # "header.declared_total" | "line_items[3].unit_value"
    value_text: str | None
    signals: dict[str, float]
    page: int | None = None
    bbox: list[float] | None = None
    text_span: str | None = None
    extractor: str | None = None
    line_number: int | None = None
    confidence: Decimal = Decimal("0")
    word_ids: list[str] = field(default_factory=list)  # the printed words the value was read from


@dataclass
class ParsedAmount:
    kind: str
    value: Decimal | None
    currency: str | None
    in_amount_due: bool | None
    after_line: int
    key: str | None = None
    ambiguous: bool = False
    from_line: int = 0


@dataclass
class ParsedTax:
    value: Decimal | None
    rate: Decimal | None
    label: str | None
    base: Decimal | None = None
    after_line: int | None = None
    from_line: int = 0


@dataclass
class Assembled:
    header: HeaderOut
    lines: list[LineItemOut]
    fields: dict[str, FieldRecord]
    reasons: list[str]
    checkpoints: list[ParsedAmount] = field(default_factory=list)
    taxes: list[ParsedTax] = field(default_factory=list)
    tax_total_printed: Decimal | None = None
    adjustment_3_in_amount_due: bool | None = None
    balance_forward: list[ParsedAmount] = field(default_factory=list)  # check: previous + payments
    declared_totals_seen: list[Decimal] = field(default_factory=list)  # check: all amounts due agree
    absent: set[str] = field(default_factory=set)  # brief columns the bill does not print
    unreadable: set[str] = field(default_factory=set)  # printed but could not be read


class Assembler:
    def __init__(self, doc: DocLayout, cand: CandidateDocument):
        self.doc = doc
        self.cand = cand
        self.locale, self.locale_decided = detect_locale([w.text for w in doc.all_words()])
        self.day_first = day_first_evidence([ln.text for ln in doc.all_lines()])
        self.min_ocr_conf = get_settings().ocr_min_numeric_conf
        self.reasons: list[str] = list(cand.notes)
        self.fields: dict[str, FieldRecord] = {}
        self.absent: set[str] = set()
        self.unreadable: set[str] = set()

    # -- recording -------------------------------------------------------------------
    def _record(self, key: str, cited: Cited | list[Cited], value_text: str | None, parse: float,
                line_number: int | None = None, allow_part: bool = False) -> None:
        citeds = cited if isinstance(cited, list) else [cited]
        words, grounding = [], 1.0
        for c in citeds:
            ws, g = ground(c, self.doc, allow_part=allow_part)
            words.extend(ws)
            grounding = min(grounding, g)
        source = min((w.conf for w in words), default=1.0)
        signals = {"source": round(source, 3), "parse": parse, "grounding": grounding}
        ocr = [w for w in words if w.source == "ocr"]
        if ocr:
            if any(w.ocr_check == "disagree" for w in ocr):
                signals["ocr_engines"] = 0.0
                signals["source"] = round(min(source, 0.6), 3)  # the engines read different text here
            elif all(w.ocr_check == "agree" for w in ocr):
                signals["ocr_engines"] = 1.0
        self.fields[key] = FieldRecord(
            key=key,
            value_text=value_text,
            signals=signals,
            page=words[0].page if words else None,
            bbox=list(union_bbox(words)) if words else None,
            text_span=" | ".join(c.value for c in citeds if c.value) or None,
            extractor=self.cand.extractor,
            line_number=line_number,
            word_ids=[w.id for w in words],
        )

    def _grounded(self, key: str, cited: Cited, allow_part: bool = False) -> bool:
        if not cited:
            return False
        _, g = ground(cited, self.doc, allow_part=allow_part)
        if g == 0.0:
            self.reasons.append(f"ungrounded:{key}")
            return False
        return True

    # -- typed readers ---------------------------------------------------------------
    def text(self, key: str, cited: Cited) -> str | None:
        if not self._grounded(key, cited):
            return None
        self._record(key, cited, cited.value, POSITIONAL_PARSE if cited.positional else 1.0)
        return cited.value

    def _ocr_unsafe(self, key: str, cited: Cited) -> bool:
        """An OCR'd number below OCR_MIN_NUMERIC_CONF becomes null + reason, never a guess."""
        words = self.doc.words(cited.word_ids)
        ocr = [w for w in words if w.source == "ocr"]
        if any(w.ocr_check == "disagree" for w in ocr):
            self.reasons.append(f"ocr_engines_disagree:{key}={cited.value}")
            self.unreadable.add(key)
            return True
        if ocr and all(w.ocr_check == "agree" for w in ocr):
            return False  # two OCR engines read the same characters: trusted even if one was unsure
        low = [w for w in ocr if w.conf * 100 < self.min_ocr_conf]
        if low:
            self.reasons.append(f"unreadable_low_ocr_confidence:{key}={cited.value}"
                                f"@{int(min(w.conf for w in low) * 100)}")
            self.unreadable.add(key)
            return True
        return False

    def number(self, key: str, cited: Cited, line_number: int | None = None) -> Decimal | None:
        if not self._grounded(key, cited):
            return None
        if self._ocr_unsafe(key, cited):
            self._record(key, cited, None, 0.0, line_number)
            return None
        parsed = parse_number(cited.value, self.locale, self.locale_decided)
        if parsed is None:
            self.reasons.append(f"unreadable:{key}")
            self.unreadable.add(key)
            self._record(key, cited, None, 0.0, line_number)
            return None
        parse = 1.0
        if parsed.ambiguous:
            parse = 0.7
            self.reasons.append(f"ambiguous_number_locale:{key}")
        self._record(key, cited, str(parsed.value), parse, line_number)
        return parsed.value

    def currency(self, key: str, cited: Cited) -> str | None:
        """ISO 4217 from the printed currency ('Rs.' -> INR). A bare '$' stays null, unless the
        extractor resolved it from the parties' addresses (both the '$' and the address cited)."""
        inferred = self.cand.currency_inferred
        if not cited and inferred:
            code, dollar, evidence = inferred
            if self._grounded(key, dollar) and self._grounded(key, evidence):
                self._record(key, [dollar, evidence], code, 1.0)
                self.fields[key].signals["inferred_from"] = "address"
                return code
            return None
        if not self._grounded(key, cited):
            return None
        code = currency_from_text(cited.value)
        self._record(key, cited, code, 1.0 if code else 0.0)
        if code is None:
            self.reasons.append(f"ambiguous_currency:{cited.value}")
        return code

    def date_(self, key: str, cited: Cited):
        # a date may be a delimited part of one printed word: 01.08.2026-31.10.2026
        if not self._grounded(key, cited, allow_part=True):
            return None
        found = find_dates(cited.value)
        if not found:
            self.reasons.append(f"unreadable:{key}")
            self._record(key, cited, None, 0.0, allow_part=True)
            return None
        d = found[0]
        flags = [f for f in d.flags if f not in ("day_first_proven", "month_first", "slash_date")]  # proven / informational
        if "ambiguous_day_month" in flags and self.day_first is not None:
            flags.remove("ambiguous_day_month")  # another date on this bill proves the order
            if self.day_first is False:
                d.value = d.value.replace(day=d.value.month, month=d.value.day)
                self.reasons.append(f"date_order_inferred_month_first:{key}")
        self._record(key, cited, d.value.isoformat(), 0.7 if flags else 1.0, allow_part=True)
        return d.value

    # -- amounts ---------------------------------------------------------------------
    def _parse_amount(self, a: CandidateAmount, key: str | None, base: str | None) -> ParsedAmount:
        cur = currency_from_text(a.currency.value) if a.currency else None
        if a.currency and not self._grounded(f"{key or a.kind}.currency", a.currency):
            if key:
                self.unreadable.add(key)
            return ParsedAmount(a.kind, None, None, a.in_amount_due, a.after_line, key)
        if not self._grounded(key or f"amount:{a.kind}", a.amount) or self._ocr_unsafe(key or f"amount:{a.kind}", a.amount):
            if key:
                self.unreadable.add(key)
            return ParsedAmount(a.kind, None, cur or base, a.in_amount_due, a.after_line, key)
        parsed = parse_number(a.amount.value, self.locale, self.locale_decided)
        if parsed is None:
            if key:
                self.reasons.append(f"unreadable:{key}")
                self.unreadable.add(key)
            return ParsedAmount(a.kind, None, cur or base, a.in_amount_due, a.after_line, key)
        return ParsedAmount(a.kind, parsed.value, cur or base, a.in_amount_due, a.after_line, key, parsed.ambiguous,
                            a.from_line)

    def _sum_kind(self, kind: str, column: str, base: str | None) -> tuple[Decimal | None, str | None, list[ParsedAmount]]:
        items = [a for a in self.cand.amounts if a.kind == kind]
        if not items:
            self.absent.add(column)
            return None, None, []
        key = f"header.{column}"
        parsed = [self._parse_amount(a, key, base) for a in items]
        if len(items) > 1:
            self.reasons.append(f"multiple_{kind}_amounts_summed")
        if len({p.currency for p in parsed}) > 1:
            self.reasons.append(f"{column}_multi_currency")
            self._record(key, [a.amount for a in items], None, 0.0)
            return None, parsed[0].currency, parsed
        if any(p.value is None for p in parsed):
            self._record(key, [a.amount for a in items], None, 0.0)
            return None, parsed[0].currency, parsed
        total = sum((p.value for p in parsed), Decimal("0"))
        ambiguous = any(p.ambiguous for p in parsed)
        self._record(key, [a.amount for a in items], str(total), 0.7 if ambiguous else 1.0)
        return total, parsed[0].currency, parsed

    def _all_amounts_due(self) -> list[Decimal]:
        out = []
        for cited in self.cand.declared_totals_seen:
            if not self._grounded("declared_total_repeat", cited) or self._ocr_unsafe("declared_total_repeat", cited):
                continue
            p = parse_number(cited.value, self.locale, self.locale_decided)
            if p is not None:
                out.append(p.value)
        return out

    # -- main ------------------------------------------------------------------------
    def assemble(self) -> Assembled:
        c, h = self.cand, self.cand.header
        get = lambda k: h.get(k) or Cited()  # noqa: E731
        header = HeaderOut(
            document_number=self.text("header.document_number", get("document_number")),
            document_date=self.date_("header.document_date", get("document_date")),
            issuer_name=self.text("header.issuer_name", get("issuer_name")),
            issuer_id=self.text("header.issuer_id", get("issuer_id")),
            recipient_name=self.text("header.recipient_name", get("recipient_name")),
            recipient_id=self.text("header.recipient_id", get("recipient_id")),
            base_unit=self.currency("header.base_unit", get("currency")),
            billing_period_start=self.date_("header.billing_period_start", get("billing_period_start")),
            billing_period_end=self.date_("header.billing_period_end", get("billing_period_end")),
            due_date=self.date_("header.due_date", get("due_date")),
        )
        base = header.base_unit
        if base is None:
            self.reasons.append("missing:base_unit")

        header.declared_total = self.number("header.declared_total", c.declared_total)
        if not c.declared_total:
            self.reasons.append("missing:declared_total")
            self.unreadable.add("header.declared_total")

        # 'Balance forward' is previous balance less payments when those are printed too (a check,
        # never counted again); printed alone, it is the balance brought into this bill.
        forwards = [a for a in c.amounts if a.kind == "balance_forward"]
        balance_checks: list[ParsedAmount] = []
        if forwards and not any(a.kind in ("previous_balance", "payment") for a in c.amounts):
            for a in forwards:
                a.kind = "previous_balance"
        elif forwards:
            balance_checks = [self._parse_amount(a, None, base) for a in forwards]
        header.adjustment_1, header.adjustment_1_unit, _ = self._sum_kind("previous_balance", "adjustment_1", base)

        adj2, unit2, _ = self._sum_kind("payment", "adjustment_2", base)
        if adj2 is not None and adj2 > 0:
            adj2 = -adj2  # payments are stored negative (brief); the printed sign is recorded
            self.reasons.append("payment_sign_inferred")
            self.fields["header.adjustment_2"].value_text = str(adj2)
        header.adjustment_2, header.adjustment_2_unit = adj2, unit2

        others = [a for a in c.amounts if a.kind == "other_billed"]
        in_due: bool | None = None
        if others:
            parsed = [self._parse_amount(a, "header.adjustment_3", base) for a in others]
            cur = parsed[0].currency
            in_due = False if any(p.in_amount_due is False for p in parsed) else None
            multi = len({p.currency for p in parsed}) > 1
            if multi:
                self.reasons.append("adjustment_3_multi_currency")
            if multi or any(p.value is None for p in parsed):
                header.adjustment_3, header.adjustment_3_unit = None, cur
                self._record("header.adjustment_3", [a.amount for a in others], None, 0.0)
            else:
                header.adjustment_3 = sum((p.value for p in parsed), Decimal("0"))
                header.adjustment_3_unit = cur
                amb = any(p.ambiguous for p in parsed)
                if amb:
                    self.reasons.append("ambiguous_number_locale:header.adjustment_3")
                self._record("header.adjustment_3", [a.amount for a in others], str(header.adjustment_3),
                             0.7 if amb else 1.0)
            # 4. one excluded and one included amount summed together cannot be trusted
            if len({p.in_amount_due for p in parsed}) > 1:
                self.reasons.append("adjustment_3_mixed_inclusion")
        else:
            header.adjustment_3, header.adjustment_3_unit = Decimal("0"), base
            self.absent.add("adjustment_3")

        taxes: list[ParsedTax] = []
        for i, t in enumerate(c.taxes):
            ok = self._grounded(f"header.total_tax_amount[{i}]", t.amount) and not self._ocr_unsafe(
                f"header.total_tax_amount[{i}]", t.amount)
            p = parse_number(t.amount.value, self.locale, self.locale_decided) if ok else None
            if p is None:
                self.reasons.append(f"unreadable:header.total_tax_amount[{i}]")
            if p is not None and p.ambiguous:
                self.reasons.append(f"ambiguous_number_locale:header.total_tax_amount[{i}]")
            rate = None
            if t.rate and self._grounded(f"tax_rate[{i}]", t.rate) and not self._ocr_unsafe(f"tax_rate[{i}]", t.rate):
                rate = parse_percent(t.rate.value)
            tax_base = None
            if t.base and self._grounded(f"tax_base[{i}]", t.base) and not self._ocr_unsafe(f"tax_base[{i}]", t.base):
                parsed_base = parse_number(t.base.value, self.locale, self.locale_decided)
                tax_base = parsed_base.value if parsed_base else None
            taxes.append(ParsedTax(p.value if p else None, rate, t.label.value, tax_base, t.after_line, t.from_line))
        if not taxes:
            header.total_tax_amount = Decimal("0")
            self.absent.add("total_tax_amount")
        elif any(t.value is None for t in taxes):
            header.total_tax_amount = None
            self.unreadable.add("header.total_tax_amount")
            self._record("header.total_tax_amount", [t.amount for t in c.taxes], None, 0.0)
        else:
            header.total_tax_amount = sum((t.value for t in taxes), Decimal("0"))
            amb = any(r.startswith("ambiguous_number_locale:header.total_tax_amount") for r in self.reasons)
            self._record("header.total_tax_amount", [t.amount for t in c.taxes], str(header.total_tax_amount),
                         0.7 if amb else 1.0)

        lines: list[LineItemOut] = []
        for n, cl in enumerate(c.lines, start=1):
            pre = f"line_items[{n}]"
            qty = self.number(f"{pre}.quantity", cl.quantity, n) if cl.quantity else None
            uom_printed = self.text(f"{pre}.uom_as_printed", cl.uom) if cl.uom else None
            uom = normalise_unit(uom_printed) if qty is not None else None
            if uom_printed and uom is None and qty is not None:
                self.reasons.append(f"unknown_unit:{pre}.uom_as_printed={uom_printed}")
            if uom is not None:
                self._record(f"{pre}.unit_of_measure", cl.uom, uom, 1.0, n)
            total = self.number(f"{pre}.line_total", cl.total, n)
            if total is None and cl.total:
                self.unreadable.add(f"{pre}.line_total")
            lines.append(LineItemOut(
                line_number=n,
                line_description=self.text(f"{pre}.line_description", cl.description) if cl.description else None,
                classification_code=self.text(f"{pre}.classification_code", cl.code) if cl.code else None,
                quantity=qty,
                unit_of_measure=uom,
                uom_as_printed=uom_printed,
                unit_value=self.number(f"{pre}.unit_value", cl.rate, n) if cl.rate else None,
                line_total=total,
            ))
        for rec in self.fields.values():
            if rec.key.startswith("line_items[") and rec.line_number is None:
                rec.line_number = int(rec.key[11:rec.key.index("]")])

        checkpoints = [self._parse_amount(a, None, base) for a in c.amounts if a.kind in ("subtotal", "subtotal_running")]
        tax_total = None
        if (c.tax_total_printed and self._grounded("tax_total_printed", c.tax_total_printed)
                and not self._ocr_unsafe("tax_total_printed", c.tax_total_printed)):
            tax_total = parse_number(c.tax_total_printed.value, self.locale, self.locale_decided)
            if tax_total is None:
                self.reasons.append("unreadable:tax_total_printed")

        return Assembled(
            header=header, lines=lines, fields=self.fields, reasons=self.reasons,
            checkpoints=checkpoints, taxes=taxes, tax_total_printed=tax_total.value if tax_total else None,
            adjustment_3_in_amount_due=in_due, absent=self.absent, unreadable=self.unreadable,
            balance_forward=balance_checks, declared_totals_seen=self._all_amounts_due(),
        )
