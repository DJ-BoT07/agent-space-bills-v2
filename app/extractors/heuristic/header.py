"""Header fields: label -> value on the same segment (or the next segment of that line).

Values are cited, never composed: an id is the single word printed after its label;
a name is the run of words after its label (or salutation) up to the next label.
"""

from __future__ import annotations

import re

from app.extractors.heuristic.lexicon import Lexicon, TextRun, load_lexicon, strip_separators
from app.extractors.types import Cited
from app.layout.lines import segments
from app.layout.types import DocLayout, Line, Word
from app.normalise.currency import iso_codes_in
from app.normalise.dates import find_dates
from app.normalise.text import fold

HAS_DIGIT = re.compile(r"\d")
HAS_LETTER = re.compile(r"[A-Za-zÀ-ÿ]")


def _segment_runs(lines: list[Line], page_width: float) -> list[tuple[Line, list[TextRun]]]:
    return [(ln, [TextRun(s) for s in segments(ln, page_width)]) for ln in lines]


def _all_label_patterns(lex: Lexicon) -> list[re.Pattern]:
    pats: list[re.Pattern] = []
    for key in lex.raw["header"]:
        pats.extend(lex.patterns("header", key))
    return pats


_ALL_LABELS = _all_label_patterns(load_lexicon())


def _value_after(runs: list[TextRun], i: int, patterns: list[re.Pattern],
                 below: list[Line] | None = None) -> list[Word] | None:
    """Words after the furthest label match in runs[i]; falls back to the next segment,
    unless that segment opens with a label of its own (then it is another field), and then
    to the words printed directly under the label (a label stacked over its value)."""
    end = runs[i].label_end(patterns)
    if end is None:
        return None
    words = strip_separators(runs[i].words_between(end))
    if not words and i + 1 < len(runs):
        nxt = runs[i + 1]
        if nxt.first_start(_ALL_LABELS) != 0:
            words = strip_separators(nxt.words)
    if not words and below:
        label = _label_words(runs[i], patterns)
        words = _value_below(label, below)
    return words


def _label_words(run: TextRun, patterns: list[re.Pattern]) -> list[Word]:
    m = max(run.search(patterns), key=lambda m: m.end())
    return run.words_between(m.start(), m.end())


def _value_below(label: list[Word], below: list[Line]) -> list[Word]:
    """The words on the next line(s) that sit under the label's span."""
    if not label:
        return []
    x0, x1 = min(w.x0 for w in label), max(w.x1 for w in label)
    bottom = max(w.bottom for w in label)
    h = max(w.height for w in label) or 1.0
    for k, ln in enumerate(below[:3]):
        # the first line under a label may sit lower: a table header row over its value row
        # has cell padding between them ('Issue date' / 18 pt / '02 Dec 2026' at 8 pt text)
        if ln.top - bottom > (3.0 if k == 0 else 1.5) * h:
            break
        ws = [w for w in ln.words if w.x0 < x1 and w.x1 > x0]
        if ws:
            return _whole_cell(ln.words, ws, h)
    return []


def _whole_cell(words: list[Word], under: list[Word], h: float) -> list[Word]:
    """A value can be wider than its label ('Billing period' over '01 Nov 2026 – 30 Nov 2026'):
    extend the words under the label to their neighbours on the line, up to a column gap."""
    i, j = words.index(under[0]), words.index(under[-1])
    while i > 0 and words[i].x0 - words[i - 1].x1 < 2 * h:
        i -= 1
    while j + 1 < len(words) and words[j + 1].x0 - words[j].x1 < 2 * h:
        j += 1
    return words[i:j + 1]


def _below(lines: list[Line], ln: Line) -> list[Line]:
    """Lines after `ln` on its page, top-down."""
    # by top, not bottom: a larger font elsewhere on the label's line ('Amount due' at 16 pt)
    # can reach below the top of the value line under a 9 pt label
    return sorted((x for x in lines if x.page == ln.page and x.top > ln.top + 0.5 and x is not ln),
                  key=lambda x: x.top)


def _clean_id(word: Word) -> str:
    return word.text.rstrip(",;.").lstrip(":")


def find_id(lines, page_width, lex: Lexicon, key: str) -> Cited:
    patterns = lex.patterns("header", key)
    for pat in patterns:  # label priority order, then document order
        for ln, runs in _segment_runs(lines, page_width):
            for i, run in enumerate(runs):
                words = _value_after(runs, i, [pat], _below(lines, ln))
                if words and not any(HAS_DIGIT.search(w.text) for w in words):
                    # 'Customer Account  Date bill prepared' with the id printed under the label
                    # (not 'Compte / Account 5530-2217': the id follows the bilingual label)
                    words = _value_below(_label_words(run, [pat]), _below(lines, ln)) or words
                if words:
                    w = words[0]
                    text = _clean_id(w)
                    if HAS_DIGIT.search(text):
                        return Cited(text, [w.id])
    return Cited()


def find_date(lines, page_width, lex: Lexicon, key: str, n: int = 1) -> list[Cited]:
    patterns = lex.patterns("header", key)
    for pat in patterns:
        for ln, runs in _segment_runs(lines, page_width):
            for i, run in enumerate(runs):
                words = _value_after(runs, i, [pat], _below(lines, ln))
                if not words:
                    continue
                text = " ".join(w.text for w in words)
                dates = find_dates(text)
                if len(dates) < n:  # 'Date bill prepared' with the date printed under the label
                    under = _value_below(_label_words(run, [pat]), _below(lines, ln))
                    if under:
                        words, text = under, " ".join(w.text for w in under)
                        dates = find_dates(text)
                if len(dates) >= n:
                    return [_cite_span(words, text, d.start, d.end) for d in dates[:n]]
    return [Cited() for _ in range(n)]


def _cite_span(words: list[Word], text: str, start: int, end: int) -> Cited:
    """Cite the words that cover folded-text span [start, end)."""
    run = TextRun(words)
    chosen = [w for w, s in zip(run.words, run.starts) if s < end and s + len(fold(w.text)) > start]
    printed = " ".join(w.text for w in chosen).rstrip(".,;")
    if len(chosen) == 1 and len(run.folded[start:end]) < len(fold(printed)):
        # one word holding more than this date ('01.08.2026-31.10.2026'): cite the part
        offset = run.starts[run.words.index(chosen[0])]
        printed = chosen[0].text[start - offset:end - offset]
    return Cited(printed, [w.id for w in chosen])


def find_currency(lines, page_width, lex: Lexicon) -> Cited:
    patterns = lex.patterns("header", "currency")
    for _, runs in _segment_runs(lines, page_width):
        for i, run in enumerate(runs):
            words = _value_after(runs, i, patterns)
            if words:
                for w in words[:2]:
                    codes = iso_codes_in(w.text)
                    if codes:
                        return Cited(codes[0], [w.id])
    return Cited()


def _cut_at_next_label(run: TextRun, start: int, lex: Lexicon) -> list[Word]:
    stop = run.first_start(_all_label_patterns(lex), after=start + 1)
    words = strip_separators(run.words_between(start, stop))
    return [w for w in words if w.text not in {"·", "|"}]


PAGE_LABEL = re.compile(r"(?<![a-z])(page|seite|p\.)\s*\d+\s*(of|/|von|de|sur)\s*\d+")
MONEY_WORD = re.compile(r"^[(\-−+]?(?:[$€£₹]|rs\.?|[a-z]{3})?\s*\d[\d.,' ]*[.,]\d{2}\)?$", re.I)
_NOT_NAME_KINDS = ("declared_total", "previous_balance", "payment", "tax_total", "subtotal", "subtotal_running")
_FIELD_LABEL_KEYS = ("document_number", "document_date", "due_date", "issuer_id", "recipient_id")


def name_rejection(words: list[Word], lex: Lexicon) -> str | None:
    """Why `words` cannot be a party's name, or None if they can. A name has letters, and is
    not a page label, an amount, a date or a summary label such as 'Amount due'."""
    text = " ".join(w.text for w in words)
    folded = fold(text)
    letters = sum(ch.isalpha() for ch in text)
    digits = sum(ch.isdigit() for ch in text)
    if letters < 2:
        return "no_letters"
    if PAGE_LABEL.search(folded):
        return "page_label"
    if any(MONEY_WORD.match(w.text) or ("$" in w.text and HAS_DIGIT.search(w.text)) for w in words):
        return "amount"
    if find_dates(text):
        return "date"
    run = TextRun(words)
    if any(run.search(lex.patterns("amounts", k)) for k in _NOT_NAME_KINDS):
        return "summary_label"
    if any(run.search(lex.patterns("header", k)) for k in _FIELD_LABEL_KEYS):
        return "field_label"  # 'Account 123-456', 'Bill date ...'
    rest = folded
    for pat in _all_label_patterns(lex):  # 'Customer', 'Customer name:', 'Bill to'
        rest = pat.sub(" ", rest)
    if not HAS_LETTER.search(rest):
        return "label_only"

    if digits > letters:
        return "mostly_digits"
    return None


def _accept(words: list[Word], lex: Lexicon, rejected: list[str], positional: bool = False) -> Cited:
    why = name_rejection(words, lex) if words else "empty"
    if why is None:
        return Cited.of(words, positional=positional)
    if words:
        rejected.append(f"{why}:{' '.join(w.text for w in words)[:40]}")
    return Cited()


def find_recipient_name(lines: list[Line], page_width: float, lex: Lexicon, rejected: list[str]) -> Cited:
    runs_by_line = _segment_runs(lines, page_width)
    # 1. explicit label: "Customer: M. Louis Tremblay"
    for pat in lex.patterns("header", "recipient_name"):
        for _, runs in runs_by_line:
            for run in runs:
                end = run.label_end([pat])
                if end is None:
                    continue
                words = _cut_at_next_label(run, end, lex)
                if words and HAS_LETTER.search(words[0].text) and not HAS_DIGIT.search(words[0].text):
                    found = _accept(words, lex, rejected)
                    if found:
                        return found
    # 2. salutation: "Mr. Sanjay Kulkarni", "Herr Jonas Albrecht"
    salutations = lex.words("salutations")
    for _, runs in runs_by_line:
        for run in runs:
            if run.words and fold(run.words[0].text).rstrip(".") in salutations and len(run.words) >= 2:
                words = _cut_at_next_label(run, 0, lex)
                if len(words) >= 2:
                    found = _accept(words, lex, rejected)
                    if found:
                        return found
    # 3. the line after a heading such as "CONSUMER" / "ACCOUNT"
    headings = lex.words("recipient_headings")
    for idx, (ln, runs) in enumerate(runs_by_line[:-1]):
        if fold(ln.text).strip(" :") in headings:
            nxt = runs_by_line[idx + 1][1]
            if nxt:
                words = _cut_at_next_label(nxt[0], 0, lex)
                if words and not HAS_DIGIT.search(words[0].text):
                    found = _accept(words, lex, rejected)
                    if found:
                        return found
    # 4. position only: the line above a postal address block (street, then a postcode)
    return _name_above_address(lines, page_width, lex, rejected)


STREET_START = re.compile(r"^\d+[a-z]?$", re.I)
POSTCODE = re.compile(r"(?<![\w-])(\d{5}(-\d{4})?|\d{6}|\d{4}|[a-z]\d[a-z]\s?\d[a-z]\d)(?![\w-])", re.I)


def _name_above_address(lines: list[Line], page_width: float, lex: Lexicon, rejected: list[str]) -> Cited:
    """A name line, then a street line starting with a house number, then a line holding a
    postcode, all left-aligned in one column (lines of other columns in between are skipped)."""
    for k, ln in enumerate(lines):
        segs = segments(ln, page_width)
        if not segs:  # nothing but separator marks ('|', '·'), common in OCR of screenshots
            continue
        name = segs[0]
        h = max(w.height for w in name) or 1.0
        col = [x for x in lines[k + 1:k + 6]
               if x.words and abs(x.words[0].x0 - name[0].x0) < 0.02 * page_width][:2]
        if len(col) < 2:
            continue
        street, city = col
        prev_bottom = name[0].bottom
        close = True
        for x in col:
            close &= x.top - prev_bottom < 1.5 * h
            prev_bottom = x.bottom
        if not (close and STREET_START.match(street.words[0].text) and len(street.words) >= 2):
            continue
        if not POSTCODE.search(city.text) or HAS_DIGIT.search(" ".join(w.text for w in name)) or len(name) > 6:
            continue
        found = _accept(name, lex, rejected, positional=True)
        if found:
            return found
    return Cited()


def find_issuer_by_phrase(lines: list[Line], page_width: float, lex: Lexicon, rejected: list[str]) -> Cited:
    """'Make your check payable to Southern California Edison.' The phrase names the party
    that is paid; the name runs to the end of the sentence (or onto the next line)."""
    phrases = lex.patterns("issuer_phrases")
    for idx, ln in enumerate(lines):
        for seg in segments(ln, page_width):
            run = TextRun(seg)
            end = run.label_end(phrases)
            if end is None:
                continue
            words = strip_separators(run.words_between(end))
            if not words:
                nxt = next((x for x in lines[idx + 1: idx + 3] if x.page == ln.page), None)
                words = next(iter(segments(nxt, page_width)), []) if nxt is not None else []
            name: list[Word] = []
            for w in words[:8]:
                name.append(w)
                if w.text.endswith((".", ",", ";", ":")) and not re.fullmatch(r"[A-Za-z]{1,4}\.", w.text):
                    break  # end of the sentence ('Edison.'), not an abbreviation ('Co.', 'Inc.')
            if not name or not name[0].text[:1].isupper():
                continue
            found = _accept(name, lex, rejected)
            if found:
                return Cited.of(name, text=" ".join(w.text for w in name).rstrip(".,;:"))
    return Cited()


def find_issuer_name(lines: list[Line], page_width: float, page_height: float, lex: Lexicon,
                     rejected: list[str], all_lines: list[Line] | None = None) -> Cited:
    top_lines = [ln for ln in lines if ln.top < 0.3 * page_height]
    suffix = re.compile(r"(?<![a-z])(" + "|".join(lex.raw["company_suffixes"]) + r")\.?(?![a-z])")
    titles = lex.words("doc_titles")
    segs = [s for ln in top_lines for s in segments(ln, page_width)]
    for seg in segs:
        if suffix.search(fold(" ".join(w.text for w in seg))):
            found = _accept(seg, lex, rejected)
            if found:
                return found
    found = find_issuer_by_phrase(lines, page_width, lex, rejected)
    if not found and all_lines is not None:
        found = find_issuer_by_phrase(all_lines, page_width, lex, rejected)
    if found:
        return found
    # position only: the largest text at the top that is not a document title
    sized = [s for s in segs if all(w.size for w in s)]
    candidates = [
        s for s in (sized or segs)
        if not any(t in fold(" ".join(w.text for w in s)).split() for t in titles)
    ]
    ordered = sorted(candidates, key=lambda s: (-(s[0].size or 0), s[0].top)) if sized else candidates
    for best in ordered:
        found = _accept(best, lex, rejected, positional=True)
        if found:
            return found
    return Cited()


def extract_header(doc: DocLayout, lex: Lexicon, notes: list[str] | None = None) -> dict[str, Cited]:
    first = doc.pages[0]
    lines, pw, ph = first.lines, first.width, first.height
    all_lines = doc.all_lines()
    rejected_recipient: list[str] = []
    rejected_issuer: list[str] = []
    header: dict[str, Cited] = {
        "document_number": find_id(lines, pw, lex, "document_number"),
        "issuer_id": find_id(lines, pw, lex, "issuer_id"),
        "recipient_id": find_id(lines, pw, lex, "recipient_id"),
        "document_date": find_date(lines, pw, lex, "document_date")[0],
        "due_date": find_date(all_lines, pw, lex, "due_date")[0],
        "currency": find_currency(lines, pw, lex),
        "recipient_name": find_recipient_name(lines, pw, lex, rejected_recipient),
        "issuer_name": find_issuer_name(lines, pw, ph, lex, rejected_issuer, all_lines),
    }
    # a value that looked like a name but was not one is only worth a reason if nothing better was found
    for key, rejected in (("recipient_name", rejected_recipient), ("issuer_name", rejected_issuer)):
        if not header[key] and notes is not None:
            notes.extend(f"rejected_header_value:{key}:{r}" for r in rejected)
    start, end = find_date(lines, pw, lex, "billing_period", n=2)
    if not start:  # the period is often printed only with the charge details, after page 1
        start, end = find_date(all_lines, pw, lex, "billing_period", n=2)
    header["billing_period_start"], header["billing_period_end"] = start, end
    return header
