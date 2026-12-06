"""Arithmetic checks. They only *check*: no value is ever changed to make a total agree.

Main rule (brief):  sum(line_total) + adjustment_1 + adjustment_2 + total_tax_amount (+ adjustment_3)
                    = declared_total, within one minor unit of the base currency,
counting a component only if it is in the base currency and part of the amount due.

Supporting checks (each failure adds a review reason, but only the main rule decides
is_arithmetic_valid):
  - line:        quantity x unit_value = line_total
  - checkpoint:  the running sum of lines = a printed "carried forward" / "current charges"
  - tax_rate:    taxable base x printed rate = tax amount
  - tax_total:   sum of tax lines = a printed "total taxes"
No re-rounding anywhere: comparisons use the tolerance, so a bill that rounds half-up
(76.365 -> 76.37) and one that rounds half-even both pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.normalise.currency import minor_units
from app.pipeline.assemble import Assembled


@dataclass
class Check:
    name: str
    passed: bool
    expected: Decimal | None
    actual: Decimal | None
    fields: list[str]  # field keys this check covers (for corroboration)
    note: str | None = None

    @property
    def diff(self) -> Decimal | None:
        if self.expected is None or self.actual is None:
            return None
        return self.actual - self.expected

    def as_json(self) -> dict:
        return {
            "name": self.name,
            "passed": self.passed,
            "expected": None if self.expected is None else str(self.expected),
            "actual": None if self.actual is None else str(self.actual),
            "diff": None if self.diff is None else str(self.diff),
            "note": self.note,
        }


@dataclass
class Reconciliation:
    is_valid: bool
    tolerance: Decimal
    components: dict[str, dict]
    expected_total: Decimal | None
    declared_total: Decimal | None
    checks: list[Check] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        diff = (
            None if self.expected_total is None or self.declared_total is None
            else str(self.declared_total - self.expected_total)
        )
        return {
            "is_valid": self.is_valid,
            "tolerance": str(self.tolerance),
            "components": self.components,
            # The computed total is shown for the reviewer; it is never written to declared_total.
            "expected_total": None if self.expected_total is None else str(self.expected_total),
            "declared_total": None if self.declared_total is None else str(self.declared_total),
            "diff": diff,
            "checks": [c.as_json() for c in self.checks],
        }


def _line_key(n: int, col: str) -> str:
    return f"line_items[{n}].{col}"


def reconcile(asm: Assembled) -> Reconciliation:
    h = asm.header
    base = h.base_unit
    tol = Decimal(1).scaleb(-minor_units(base))
    checks: list[Check] = []
    reasons: list[str] = []
    line_total_keys = [_line_key(li.line_number, "line_total") for li in asm.lines]

    # --- line checks: qty x rate = total -------------------------------------------
    for li in asm.lines:
        if li.quantity is None or li.unit_value is None or li.line_total is None:
            continue
        product = li.quantity * li.unit_value
        ok = abs(product - li.line_total) <= tol
        note = None
        if not ok and li.line_total < 0 and abs(product + li.line_total) <= tol:
            ok, note = True, "credit printed negative with a positive rate"
        keys = [_line_key(li.line_number, c) for c in ("quantity", "unit_value", "line_total")]
        checks.append(Check(f"line[{li.line_number}]", ok, product, li.line_total, keys, note))
        if not ok:
            reasons.append(f"line_arithmetic_mismatch:line {li.line_number}: {li.quantity} x {li.unit_value} "
                           f"= {product}, printed {li.line_total}")

    # --- running and section subtotals ----------------------------------------------
    for cp in asm.checkpoints:
        if not 0 <= cp.from_line <= cp.after_line <= len(asm.lines):
            continue
        prior = asm.lines[cp.from_line: cp.after_line]
        if cp.value is None:
            reasons.append(f"unreadable:{cp.kind}")
            continue
        if cp.currency is not None and base is not None and cp.currency != base:
            reasons.append(f"subtotal_in_other_currency:{cp.kind} {cp.currency}")
            continue
        if any(li.line_total is None for li in prior):
            continue
        running = sum((li.line_total for li in prior), Decimal("0"))
        keys = line_total_keys[cp.from_line: cp.after_line]
        ok = abs(running - cp.value) <= tol
        note = None
        # a section total ('Your new charges') may include the taxes printed in that section;
        # a document-level one (from line 0 to the end) includes every tax
        in_section = [t for t in asm.taxes if t.value is not None and (
            (t.after_line is not None and cp.from_line < t.after_line <= cp.after_line)
            or (t.after_line is None and cp.from_line == 0 and cp.after_line == len(asm.lines)))]
        if not ok and in_section:
            with_tax = running + sum((t.value for t in in_section), Decimal("0"))
            if abs(with_tax - cp.value) <= tol:
                ok, running, note = True, with_tax, "lines plus the taxes printed in this section"
                keys = keys + ["header.total_tax_amount"]
        name = f"{cp.kind}_lines_{cp.from_line + 1}_to_{cp.after_line}"
        checks.append(Check(name, ok, running, cp.value, keys, note))
        if not ok:
            reasons.append(f"subtotal_mismatch:{cp.kind} lines {cp.from_line + 1}-{cp.after_line}: "
                           f"sum to {running}, printed {cp.value}")

    # no lines at all is not "all lines known": a bill with zero extracted lines can't reconcile
    lines_known = bool(asm.lines) and all(li.line_total is not None for li in asm.lines)
    lines_sum = sum((li.line_total for li in asm.lines if li.line_total is not None), Decimal("0"))

    # --- taxes -----------------------------------------------------------------------
    for i, tax in enumerate(asm.taxes):
        if tax.rate is None or tax.value is None:
            continue
        if tax.base is not None:  # the bill prints the taxable amount: check against it
            taxable = tax.base
        elif lines_known:
            taxable = lines_sum
        else:
            continue
        expected = taxable * tax.rate / Decimal(100)
        ok = abs(expected - tax.value) <= tol
        checks.append(Check(f"tax_rate[{i}]", ok, expected, tax.value, ["header.total_tax_amount"],
                            f"{tax.rate}% of {taxable}"))
        if not ok:
            reasons.append(f"tax_rate_mismatch:{tax.label}: {tax.rate}% of {taxable} = {expected}, printed {tax.value}")
    if asm.tax_total_printed is not None and h.total_tax_amount is not None:
        ok = abs(h.total_tax_amount - asm.tax_total_printed) <= tol
        checks.append(Check("tax_total", ok, h.total_tax_amount, asm.tax_total_printed, ["header.total_tax_amount"]))
        if not ok:
            reasons.append(f"tax_total_mismatch: tax lines sum to {h.total_tax_amount}, printed {asm.tax_total_printed}")

    # --- balance forward = previous balance + payments ---------------------------------
    for bf in asm.balance_forward:
        if bf.value is None or h.adjustment_1 is None or h.adjustment_2 is None:
            continue
        carried = h.adjustment_1 + h.adjustment_2
        ok = abs(carried - bf.value) <= tol
        checks.append(Check("balance_forward", ok, carried, bf.value, ["header.adjustment_1", "header.adjustment_2"]))
        if not ok:
            reasons.append(f"balance_forward_mismatch: previous balance + payments = {carried}, printed {bf.value}")

    # --- every printed amount due agrees -----------------------------------------------
    if h.declared_total is not None:
        differing = sorted({str(v) for v in asm.declared_totals_seen if abs(v - h.declared_total) > tol})
        if differing:
            checks.append(Check("amount_due_printed_consistently", False, h.declared_total,
                                Decimal(differing[0]), ["header.declared_total"]))
            reasons.append(f"amount_due_printed_differently: {h.declared_total} vs {', '.join(differing)}")

    # --- main rule -------------------------------------------------------------------
    components: dict[str, dict] = {}
    missing: list[str] = []
    expected = Decimal("0")
    main_keys = list(line_total_keys)

    def add(name: str, value: Decimal | None, unit: str | None, key: str, absent: bool,
            in_due: bool | None = True) -> None:
        nonlocal expected
        if absent:
            components[name] = {"value": "0", "unit": base, "counted": True, "note": "not printed on the bill"}
            return
        if value is None:
            components[name] = {"value": None, "unit": unit, "counted": False, "note": "unreadable"}
            missing.append(name)
            return
        if unit is not None and base is not None and unit != base:
            components[name] = {"value": str(value), "unit": unit, "counted": False, "note": "not in the base currency"}
            if in_due is not False:  # silently leaving out a balance or payment could hide an error
                reasons.append(f"excluded_other_currency:{name}={value} {unit}")
            return
        if in_due is False:
            components[name] = {"value": str(value), "unit": unit, "counted": False,
                                "note": "the bill says it is not part of the amount due"}
            return
        components[name] = {"value": str(value), "unit": unit or base, "counted": True}
        expected += value
        main_keys.append(key)

    if not asm.lines:
        missing.append("line_items")
    elif not lines_known:
        missing.append("line_total")
    components["line_items"] = {"value": str(lines_sum), "unit": base, "counted": lines_known, "count": len(asm.lines)}
    expected += lines_sum
    add("adjustment_1", h.adjustment_1, h.adjustment_1_unit, "header.adjustment_1", "adjustment_1" in asm.absent)
    add("adjustment_2", h.adjustment_2, h.adjustment_2_unit, "header.adjustment_2", "adjustment_2" in asm.absent)
    add("total_tax_amount", h.total_tax_amount, base, "header.total_tax_amount", "total_tax_amount" in asm.absent)
    adj3_absent = "adjustment_3" in asm.absent
    add("adjustment_3", h.adjustment_3, h.adjustment_3_unit, "header.adjustment_3", adj3_absent,
        in_due=asm.adjustment_3_in_amount_due)
    if (not adj3_absent and components["adjustment_3"].get("counted")
            and asm.adjustment_3_in_amount_due is None):
        reasons.append("adjustment_3_counted_without_explicit_statement")

    declared = h.declared_total
    # base_unit null (e.g. a bare '$'): the sum still runs as single-currency; review flags missing:base_unit
    if declared is None:
        missing.append("declared_total")
    if missing:
        reasons.append("reconciliation_incomplete:" + ",".join(missing))
        valid = False
        exp_out = None  # an incomplete sum would look like a real expected total
    else:
        valid = abs(declared - expected) <= tol
        exp_out = expected
        if not valid:
            reasons.append(f"arithmetic_mismatch: components sum to {expected}, amount due printed {declared} "
                           f"(diff {declared - expected})")
    # An incomplete check is no evidence either way: it covers no fields.
    covered = [] if missing else main_keys + ["header.declared_total"]
    checks.append(Check("amount_due", valid, exp_out, declared, covered, "incomplete" if missing else None))
    return Reconciliation(valid, tol, components, exp_out, declared, checks, reasons)


def corroboration(rec: Reconciliation) -> dict[str, float]:
    """Per field: 1.0 only passing checks cover it; 0.5 only failing ones; 0.75 both
    (e.g. a line whose qty x rate holds on a bill whose total does not). Uncovered
    fields are left to the default (0.85) in score.apply_scores."""
    passed: dict[str, int] = {}
    failed: dict[str, int] = {}
    for c in rec.checks:
        target = passed if c.passed else failed
        for k in c.fields:
            target[k] = target.get(k, 0) + 1
    out: dict[str, float] = {}
    for k in set(passed) | set(failed):
        if k in passed and k in failed:
            out[k] = 0.75
        elif k in passed:
            out[k] = 1.0
        else:
            out[k] = 0.5
    return out
