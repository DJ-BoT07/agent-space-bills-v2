from decimal import Decimal as D

from app.output.schema import HeaderOut, LineItemOut
from app.pipeline.assemble import Assembled, FieldRecord, ParsedAmount, ParsedTax
from app.verify.reconcile import corroboration, reconcile
from app.verify.review import review_reasons
from app.verify.score import apply_scores


def line(n, total, qty=None, rate=None):
    return LineItemOut(line_number=n, line_total=None if total is None else D(total),
                       quantity=None if qty is None else D(qty), unit_value=None if rate is None else D(rate))


def asm(lines, declared, adj1=None, adj2=None, tax="0", adj3="0", adj3_unit="EUR", in_due=None,
        absent=(), taxes=(), checkpoints=(), tax_total=None, base="EUR"):
    h = HeaderOut(base_unit=base, declared_total=None if declared is None else D(declared),
                  adjustment_1=None if adj1 is None else D(adj1), adjustment_1_unit=base,
                  adjustment_2=None if adj2 is None else D(adj2), adjustment_2_unit=base,
                  total_tax_amount=None if tax is None else D(tax),
                  adjustment_3=None if adj3 is None else D(adj3), adjustment_3_unit=adj3_unit,
                  document_number="X1", issuer_name="Issuer", recipient_id="R1")
    absent = set(absent) | ({"adjustment_3"} if adj3 == "0" else set())  # the brief's default 0: not printed
    return Assembled(header=h, lines=lines, fields={}, reasons=[], checkpoints=list(checkpoints),
                     taxes=list(taxes), tax_total_printed=None if tax_total is None else D(tax_total),
                     adjustment_3_in_amount_due=in_due, absent=absent)


def test_balanced_bill_is_valid():
    a = asm([line(1, "100.00"), line(2, "-10.00")], "117.10", adj1="12.40", adj2="-5.00", tax="19.70")
    r = reconcile(a)
    assert r.is_valid and r.expected_total == D("117.10") and r.reasons == []


def test_mismatch_keeps_printed_total_and_reports_diff():
    # sample 05: lines 142.48 + tax 21.33 + 96.40 - 96.40 = 163.81, printed 187.81
    a = asm([line(1, "142.48")], "187.81", adj1="96.40", adj2="-96.40", tax="21.33", base="CAD", adj3_unit="CAD")
    r = reconcile(a)
    assert not r.is_valid
    assert r.declared_total == D("187.81")  # never changed
    assert r.as_json()["diff"] == "24.00"
    assert any(x.startswith("arithmetic_mismatch") for x in r.reasons)


def test_tolerance_is_one_minor_unit_without_rerounding():
    # 1697 x 0.0450 = 76.365, printed 76.37 (half-up): passes; banker's 76.36 would pass too
    a = asm([line(1, "76.37", "1697", "0.0450")], "76.37", absent={"adjustment_1", "adjustment_2"})
    r = reconcile(a)
    assert r.is_valid
    assert all(c.passed for c in r.checks)
    bad = asm([line(1, "76.39", "1697", "0.0450")], "76.39", absent={"adjustment_1", "adjustment_2"})
    assert any(x.startswith("line_arithmetic_mismatch") for x in reconcile(bad).reasons)


def test_zero_decimal_currency_tolerance():
    a = asm([line(1, "1000")], "1001", absent={"adjustment_1", "adjustment_2"}, base="JPY", adj3_unit="JPY")
    assert reconcile(a).tolerance == D("1")
    assert reconcile(a).is_valid


def test_absent_adjustments_count_as_zero_but_unreadable_ones_fail():
    ok = asm([line(1, "50.00")], "50.00", absent={"adjustment_1", "adjustment_2"})
    assert reconcile(ok).is_valid
    unreadable = asm([line(1, "50.00")], "50.00", adj1=None)  # printed, but could not be read
    r = reconcile(unreadable)
    assert not r.is_valid and r.expected_total is None
    assert any(x.startswith("reconciliation_incomplete") for x in r.reasons)


def test_unreadable_line_total_makes_it_invalid():
    a = asm([line(1, "50.00"), line(2, None)], "60.00", absent={"adjustment_1", "adjustment_2"})
    r = reconcile(a)
    assert not r.is_valid and "line_total" in r.reasons[-1]


def test_foreign_or_excluded_adjustment_3_is_not_counted():
    # sample 03: USD 18.40 roaming, not part of the amount due
    a = asm([line(1, "100.00")], "100.00", adj3="18.40", adj3_unit="USD", in_due=False,
            absent={"adjustment_1", "adjustment_2"}, base="INR")
    r = reconcile(a)
    assert r.is_valid
    assert r.components["adjustment_3"]["counted"] is False


def test_base_currency_adjustment_3_without_statement_is_counted_and_flagged():
    a = asm([line(1, "100.00")], "105.00", adj3="5.00", absent={"adjustment_1", "adjustment_2"})
    r = reconcile(a)
    assert r.is_valid
    assert "adjustment_3_counted_without_explicit_statement" in r.reasons


def test_running_subtotal_and_tax_rate_checks():
    lines = [line(1, "60.00"), line(2, "40.00")]
    a = asm(lines, "119.00", tax="19.00", absent={"adjustment_1", "adjustment_2"},
            checkpoints=[ParsedAmount("subtotal_running", D("60.00"), "EUR", None, 1),
                         ParsedAmount("subtotal", D("100.00"), "EUR", None, 2)],
            taxes=[ParsedTax(D("19.00"), D("19"), "VAT 19%")], tax_total="19.00")
    r = reconcile(a)
    assert r.is_valid and all(c.passed for c in r.checks)
    wrong = asm(lines, "119.00", tax="19.00", absent={"adjustment_1", "adjustment_2"},
                checkpoints=[ParsedAmount("subtotal_running", D("61.00"), "EUR", None, 1)])
    assert any(x.startswith("subtotal_mismatch") for x in reconcile(wrong).reasons)


def test_shifted_decimal_is_caught_by_a_checkpoint():
    # a reader that drops a decimal (4818.51 -> 481851) breaks the running subtotal
    a = asm([line(1, "481851")], "481851", absent={"adjustment_1", "adjustment_2"},
            checkpoints=[ParsedAmount("subtotal_running", D("4818.51"), "EUR", None, 1)])
    assert any(x.startswith("subtotal_mismatch") for x in reconcile(a).reasons)


def test_corroboration_and_review():
    a = asm([line(1, "142.48", "1", "142.48")], "187.81", adj1="96.40", adj2="-96.40", tax="21.33")
    for key in ("header.declared_total", "line_items[1].line_total", "header.document_number"):
        a.fields[key] = FieldRecord(key=key, value_text="x", signals={"source": 1.0, "parse": 1.0, "grounding": 1.0})
    r = reconcile(a)
    corr = corroboration(r)
    assert corr["header.declared_total"] == 0.5  # only a failing check covers it
    assert corr["line_items[1].line_total"] == 0.75  # its own line check passes, the total fails
    apply_scores(a.fields, corr)
    assert a.fields["header.document_number"].confidence == D("0.850")  # uncovered
    reasons = review_reasons(a, r.reasons, D("0.80"))
    assert "low_confidence:header.declared_total=0.500" in reasons


# --- regressions from the phase-2 review ------------------------------------------------

def test_no_lines_is_never_valid():
    a = asm([], "0.00", adj1="50.00", adj2="-50.00")
    r = reconcile(a)
    assert not r.is_valid and any("line_items" in x for x in r.reasons)


def test_foreign_balance_left_out_is_flagged():
    a = asm([line(1, "100.00")], "100.00", adj1="20.00", adj2="-20.00")
    a.header.adjustment_1_unit = "USD"
    a.header.adjustment_2_unit = "USD"
    r = reconcile(a)
    assert any(x.startswith("excluded_other_currency:adjustment_1") for x in r.reasons)


def test_missing_base_unit_still_runs_the_sum():
    a = asm([line(1, "100.00")], "100.00", absent={"adjustment_1", "adjustment_2"}, base=None, adj3_unit=None)
    r = reconcile(a)
    assert r.expected_total == D("100.00") and r.is_valid


def test_foreign_checkpoint_is_not_compared():
    a = asm([line(1, "60.00")], "60.00", absent={"adjustment_1", "adjustment_2"},
            checkpoints=[ParsedAmount("subtotal", D("70.00"), "USD", None, 1)])
    r = reconcile(a)
    assert any(x.startswith("subtotal_in_other_currency") for x in r.reasons)
    assert not any(x.startswith("subtotal_mismatch") for x in r.reasons)


def _cp(value, after, frm=0, kind="subtotal"):
    return ParsedAmount(kind, D(value), "USD", None, after, from_line=frm)


def test_section_subtotals_are_checked_over_their_own_section():
    # two service accounts on one bill: each subtotal covers only its section's lines;
    # the first section's total includes the tax printed after its subtotal
    lines = [line(1, "100.00"), line(2, "113.49"), line(3, "200.00"), line(4, "27.09")]
    tax = ParsedTax(D("10.67"), D("5"), "UUT", base=D("213.49"), after_line=2, from_line=0)
    a = asm(lines, "451.25", adj1="0.00", adj2="0.00", tax="10.67", base="USD", adj3_unit="USD", taxes=[tax],
            checkpoints=[_cp("213.49", 2), _cp("224.16", 2), _cp("227.09", 4, frm=2), _cp("451.25", 4)])
    r = reconcile(a)
    assert r.is_valid, r.reasons
    failed = [c.name for c in r.checks if not c.passed]
    assert failed == [] and not any(x.startswith("subtotal_mismatch") for x in r.reasons)


def test_tax_rate_is_checked_against_its_printed_base():
    tax = ParsedTax(D("10.67"), D("5.00000"), "UUT", base=D("213.49"), after_line=1)
    a = asm([line(1, "213.49"), line(2, "227.09")], "451.25", absent={"adjustment_1", "adjustment_2"},
            tax="10.67", taxes=[tax], base="USD", adj3_unit="USD")
    r = reconcile(a)
    check = next(c for c in r.checks if c.name == "tax_rate[0]")
    assert check.passed and "of 213.49" in check.note  # not 5% of all lines (440.58)


def test_balance_forward_is_a_check_not_a_component():
    a = asm([line(1, "100.00")], "100.00", adj1="874.60", adj2="-874.60", base="USD", adj3_unit="USD")
    a.balance_forward = [ParsedAmount("balance_forward", D("0.00"), "USD", None, 0)]
    r = reconcile(a)
    assert r.is_valid and any(c.name == "balance_forward" and c.passed for c in r.checks)
    a.balance_forward = [ParsedAmount("balance_forward", D("10.00"), "USD", None, 0)]
    assert any(x.startswith("balance_forward_mismatch") for x in reconcile(a).reasons)


def test_amounts_due_printed_differently_are_flagged():
    a = asm([line(1, "451.25")], "451.25", absent={"adjustment_1", "adjustment_2"}, base="USD", adj3_unit="USD")
    a.declared_totals_seen = [D("451.25"), D("451.25")]
    assert reconcile(a).reasons == []
    a.declared_totals_seen = [D("451.25"), D("415.25")]
    r = reconcile(a)
    assert any(x.startswith("amount_due_printed_differently") for x in r.reasons)
    assert corroboration(r)["header.declared_total"] < 1.0
