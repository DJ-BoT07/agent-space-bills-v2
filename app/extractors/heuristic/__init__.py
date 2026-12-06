"""Generic rule-based extractor. Works on any layout the lexicon and geometry rules cover;
it never looks at provider names. Always available: no network, no model."""

from __future__ import annotations

from app.extractors.heuristic.cards import extract_cards
from app.extractors.heuristic.header import extract_header
from app.extractors.heuristic.ledger import extract_ledger
from app.extractors.heuristic.lexicon import TextRun, load_lexicon
from app.extractors.heuristic.summary import extract_summary
from app.extractors.heuristic.table import extract_tables
from app.extractors.types import CandidateDocument, Cited
from app.layout.types import DocLayout
from app.normalise.currency import BARE_DOLLAR, currency_from_text, dollar_country, iso_codes_in
from app.normalise.numbers import Locale, detect_locale, parse_number


class HeuristicExtractor:
    name = "heuristic"

    def extract(self, doc: DocLayout) -> CandidateDocument:
        lex = load_lexicon()
        out = CandidateDocument(extractor=self.name)
        if not any(p.words for p in doc.pages):
            out.layout_kind = "none"
            out.notes.append("no_readable_text")
            return out
        locale, _ = detect_locale([w.text for w in doc.all_words()])
        out.header = extract_header(doc, lex, out.notes)

        rows, checkpoints, consumed, found = extract_tables(doc.pages, lex, locale)
        lines_for_summary = [ln for ln in doc.all_lines() if ln.id not in consumed]
        section_taxes = []
        if found:
            out.layout_kind = "table"
        else:
            card_rows, card_consumed, regrouped = extract_cards(doc.pages, lex, locale)
            l_rows, l_checks, l_taxes, l_consumed, l_notes = extract_ledger(doc.pages, lex, locale)
            # Two readings of a page without a table header. The bill's own arithmetic picks:
            # the one with more rows whose qty x rate (and subtotals) it confirms; cards on a tie.
            if l_rows and (_confirmed(l_rows, l_checks, locale) > _confirmed(card_rows, [], locale) or not card_rows):
                rows, checkpoints, section_taxes, consumed = l_rows, l_checks, l_taxes, l_consumed
                out.layout_kind = "ledger"
                out.notes.extend(l_notes)
                lines_for_summary = [ln for ln in doc.all_lines() if ln.id not in consumed]
            else:
                rows, consumed = card_rows, card_consumed
                out.layout_kind = "cards" if rows else "none"
                lines_for_summary = [ln for p in doc.pages for ln in regrouped[p.page] if ln.id not in consumed]
        out.lines = rows
        had_label = bool(out.header.get("currency"))
        extract_summary(lines_for_summary, out, lex, locale, n_lines=len(rows))
        self._base_currency(doc, out)
        if not had_label and (out.header.get("currency") or out.currency_inferred):
            # foreign-currency amounts can only be told apart once the base currency is
            # known: classify the summary again with it
            out.amounts, out.taxes, out.notes = [], [], [n for n in out.notes
                                                if not n.startswith(("unclassified_amount", "ambiguous_currency:"))]
            out.declared_total, out.tax_total_printed, out.declared_totals_seen = Cited(), Cited(), []
            extract_summary(lines_for_summary, out, lex, locale, n_lines=len(rows))
        out.amounts = checkpoints + out.amounts
        out.taxes = section_taxes + out.taxes
        if not rows:
            out.notes.append("no_line_items_found")
        return out

    @staticmethod
    def _base_currency(doc: DocLayout, out: CandidateDocument) -> None:
        """Currency label > currency on the amount-due line > amount column header > most common ISO code."""
        if out.header.get("currency"):
            return
        found = out.header.pop("currency_from_total", None)
        if found:
            out.header["currency"] = found
            return
        if out.declared_total:
            total_word = doc.word(out.declared_total.word_ids[0])
            line = next((ln for ln in doc.all_lines() if total_word in ln.words), None)
            if line:
                for w in line.words:
                    if currency_from_text(w.text):
                        out.header["currency"] = Cited(w.text.strip("():"), [w.id])
                        return
        lex = load_lexicon()
        amount_labels = lex.patterns("columns", "amount")
        for line in doc.all_lines():  # e.g. "Amount (Rs.)" / "Betrag EUR" column header
            if TextRun(line.words).search(amount_labels):
                for w in line.words:
                    if currency_from_text(w.text):
                        out.header["currency"] = Cited(w.text.strip("():"), [w.id])
                        return
        counts: dict[str, list[str]] = {}
        for w in doc.all_words():  # last resort: the most frequent ISO code
            for code in iso_codes_in(w.text):
                counts.setdefault(code, []).append(w.id)
        if counts:
            code, ids = max(counts.items(), key=lambda kv: len(kv[1]))
            out.header["currency"] = Cited(code, ids[:1])
            out.notes.append("base_unit_from_frequency")
            return
        HeuristicExtractor._dollar_from_addresses(doc, out)
        if not out.currency_inferred:
            out.header["currency"] = Cited()

    @staticmethod
    def _dollar_from_addresses(doc: DocLayout, out: CandidateDocument) -> None:
        """Amounts printed with a bare '$' and no currency named anywhere: the parties'
        addresses decide between USD, CAD and AUD. Two countries, or none: stays null."""
        dollar_ids: list[str] = []
        if out.declared_total:
            total_word = doc.word(out.declared_total.word_ids[0])
            if BARE_DOLLAR.search(total_word.text):
                dollar_ids = [total_word.id]
            else:
                line = next((ln for ln in doc.all_lines() if total_word in ln.words), None)
                dollar_ids = [w.id for w in (line.words if line else []) if w.text == "$"][:1]
        if not dollar_ids:
            return
        lines = doc.all_lines()
        found = dollar_country([ln.text for ln in lines])
        if len(found) != 1:
            if len(found) > 1:
                out.notes.append("ambiguous_currency_evidence:" + ",".join(sorted(found)))
            return
        code, idx = next(iter(found.items()))
        evidence = lines[idx[0]]
        dollar = doc.word(dollar_ids[0])
        out.currency_inferred = (code, Cited(dollar.text, [dollar.id]), Cited.of(evidence.words))


def _confirmed(rows, checkpoints, locale: Locale) -> int:
    """How many rows and subtotals the printed arithmetic confirms (within 0.01)."""
    def num(c):
        p = parse_number(c.value, locale) if c else None
        return p.value if p else None

    totals = [num(r.total) for r in rows]
    n = 0
    for r, total in zip(rows, totals):
        q, rate = num(r.quantity), num(r.rate)
        if None not in (q, rate, total) and abs(abs(q * rate) - abs(total)) <= 0.01:
            n += 1
    for cp in checkpoints:
        part = totals[cp.from_line: cp.after_line]
        v = num(cp.amount)
        if part and None not in part and v is not None and abs(sum(part) - v) <= 0.01:
            n += 2
    return n
