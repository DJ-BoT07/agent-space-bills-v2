"""Synthetic bills in layouts none of the samples use, generated with reportlab.

They exist to show the extractor generalises: different column order (code after price),
'$' amounts with an ISO currency label, US sales tax, and one bill whose total is wrong.
"""

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROWS = [
    ("Basic service charge", "1", "Month", "24.5000", "BSC-1", "24.50"),
    ("Water usage, tier 1", "8", "KL", "3.2500", "W-T1", "26.00"),
    ("Water usage, tier 2", "4", "KL", "4.7500", "W-T2", "19.00"),
    ("Stormwater fee", "", "", "", "SWF", "6.25"),
    ("Autopay discount", "", "", "", "", "(2.00)"),
]


def make(path: Path, amount_due: str = "79.83") -> Path:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, 740, "Lakeview Utilities LLC")
    c.setFont("Helvetica", 9)
    c.drawString(50, 726, "Tax ID 84-1234567")
    c.drawString(380, 740, "Invoice No: LU-88-20931")
    c.drawString(380, 728, "Invoice date: 12/31/2026")
    c.drawString(380, 716, "Currency: USD")
    c.drawString(50, 700, "Bill to: Jordan Ellis")
    c.drawString(50, 688, "Account number: 7719-0042")
    c.setFont("Helvetica-Bold", 9)
    y = 650
    for x, label in [(50, "Item"), (80, "Description"), (260, "Qty"), (295, "Unit"), (340, "Unit price"), (420, "Code"), (500, "Total")]:
        c.drawString(x, y, label)
    c.setFont("Helvetica", 9)
    for i, (desc, qty, unit, rate, code, total) in enumerate(ROWS, start=1):
        y -= 16
        c.drawString(50, y, str(i))
        c.drawString(80, y, desc)
        c.drawRightString(280, y, qty)
        c.drawString(295, y, unit)
        c.drawRightString(390, y, rate)
        c.drawString(420, y, code)
        c.drawRightString(540, y, total)
    y -= 30
    for label, value in [("Previous balance", "$61.20"), ("Payment received - thank you", "($61.20)"),
                         ("Sales tax 8.25%", "$6.08"), ("Amount due", f"${amount_due}")]:
        c.drawString(340, y, label)
        c.drawRightString(540, y, value)
        y -= 14
    c.drawString(50, y - 20, "Projected next bill: $80.00 to $90.00 (estimate, not billed).")
    c.save()
    return path


# --- a ledger layout: rows state their own arithmetic, no column header -----------------------
LEDGER_ROWS = [
    # (indent, description, priced phrase or None, amount, wrapped line or None)
    (0, "Energy block 1", ("600", "kWh", "@", "$0.0850"), "$51.00", None),
    (0, "Energy block 2", ("250", "kWh", "@", "$0.1100"), "$27.50", "(use above 600 kWh)"),
    (0, "Basic charge", ("30", "days", "@", "$0.4000"), "$12.00", None),
    (0, "Rider credit", None, "-$1.50", None),
]


def make_ledger(path: Path, amount_due: str = "93.45") -> Path:
    """A Canadian bill with a bare '$', no table header, a sidebar beside the charges, the
    issuer named only in a 'payable to' sentence and 2-digit-year dates."""
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 740, "Your energy statement")
    c.setFont("Helvetica", 9)
    c.drawString(50, 722, "Statement date")
    c.drawString(50, 711, "03/15/26")
    c.drawString(200, 722, "Account")
    c.drawString(200, 711, "4410-778-21")
    c.drawString(50, 680, "Previous balance")
    c.drawRightString(300, 680, "$210.40")
    c.drawString(50, 668, "Payment received 02/27/26")
    c.drawRightString(300, 668, "-$210.40")
    c.drawString(50, 656, "Balance forward")
    c.drawRightString(300, 656, "$0.00")
    c.drawString(50, 644, "Total amount due by 04/05/26")
    c.drawRightString(300, 644, f"${amount_due}")

    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, 600, "Charges for this period")
    c.setFont("Helvetica", 9)
    y = 586
    side = ["Your charges include:", "• $40.00 delivery", "• $38.50 supply", "• $12.00 basic"]
    for k, (indent, desc, priced, amount, wrap) in enumerate(LEDGER_ROWS):
        c.drawString(60 + indent, y, desc)
        if priced:
            qty, unit, conn, rate = priced
            c.drawRightString(230, y, qty)
            c.drawString(234, y, f"{unit} {conn} {rate}")
        c.drawRightString(380, y, amount)
        if k < len(side):
            c.drawString(420, y - 5, side[k])  # a sidebar printed half a line lower
        y -= 10.5
        if wrap:
            c.drawString(60, y, wrap)
            y -= 10.5
    y -= 4
    c.drawString(50, y, "Sub-total")
    c.drawRightString(380, y, "$89.00")
    y -= 10.5
    c.drawString(50, y, "GST")
    c.drawString(190, y, "$89.00 x 5%")
    c.drawRightString(380, y, "$4.45")
    y -= 10.5
    c.drawString(50, y, "Current charges")
    c.drawRightString(380, y, "$93.45")

    c.drawString(50, 300, "Please make your cheque payable to Northern Lights Energy. Thank you.")
    c.drawString(60, 250, "ALEX MORGAN")
    c.drawString(60, 240, "88 BIRCH AVE")
    c.drawString(60, 230, "WINNIPEG MB R3C 4T3")
    c.save()
    return path
