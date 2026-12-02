"""Rebuild synthetic PDFs and the independent rule-test inputs. Optional: pip install reportlab."""

import json
from io import BytesIO
from pathlib import Path
from decimal import Decimal
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
BUYER = "Meridian Operations Pvt Ltd"
cases = [
    (
        "A1_Northstar_milestone",
        "Northstar IT Services",
        "NS-1042",
        "PO-2401",
        "Delhi",
        ["NET-SET"],
        None,
        None,
        "60000.00",
    ),
    (
        "A2_Cedar_maintenance",
        "Cedar Facilities",
        "CF-852",
        "PO-2402",
        "Delhi",
        ["FAC-QTR"],
        None,
        None,
        "24000.00",
    ),
    (
        "A3_Atlas_calibration",
        "Atlas Instruments",
        "AT-309",
        "PO-2404",
        "Pune",
        ["CAL-BENCH"],
        "20000.00",
        "3600.00",
        "23600.00",
    ),
    (
        "A4_Paperlane_stationery",
        "Paperlane Supply",
        "PS-118",
        "PO-2405",
        "Delhi",
        ["PAP-A4", "PEN-BOX"],
        "10000.00",
        "1800.00",
        "11800.00",
    ),
    (
        "A5_Harbor_design",
        "Harbor Studio",
        "HS-712",
        "PO-2406",
        "Mumbai",
        ["DES-KIT"],
        None,
        None,
        "42000.00",
    ),
    (
        "E1_Northstar_scan",
        "Northstar IT Services",
        "NS-1042",
        "PO-2401",
        "Delhi",
        ["NET-SET"],
        None,
        None,
        "60000.00",
    ),
    (
        "E2_Northstar_installment",
        "Northstar IT Services",
        "NS-1043",
        "PO-2401",
        "Delhi",
        ["NET-OPS"],
        None,
        None,
        "45000.00",
    ),
    (
        "E3_Cedar_missing_reference",
        "Cedar Facilities",
        "CF-864",
        None,
        None,
        ["FAC-QTR"],
        None,
        None,
        "24000.00",
    ),
    (
        "E4_Atlas_tax_discrepancy",
        "Atlas Instruments",
        "AT-326",
        "PO-2404",
        "Pune",
        ["CAL-BENCH"],
        "20000.00",
        "3600.00",
        "24600.00",
    ),
    (
        "E5_Northstar_revision",
        "Northstar IT Services",
        "NS-1042",
        "PO-2401",
        "Delhi",
        ["NET-SET"],
        None,
        None,
        "58000.00",
    ),
]
descs = {
    "NET-SET": "Network rollout / installation milestone",
    "NET-OPS": "Network rollout / operations milestone",
    "FAC-QTR": "Quarterly facilities maintenance",
    "CAL-BENCH": "Calibration of bench instruments",
    "PAP-A4": "A4 paper cartons",
    "PEN-BOX": "Pen box sets",
    "DES-KIT": "Brand design kit",
}
brands = {
    "Northstar IT Services": ("#164E50", "Services invoice"),
    "Cedar Facilities": ("#3E5C39", "Maintenance billing"),
    "Atlas Instruments": ("#233E72", "Tax invoice"),
    "Paperlane Supply": ("#834024", "Sales invoice"),
    "Harbor Studio": ("#583F68", "Creative services invoice"),
}


def money(v):
    return f"INR {Decimal(v):,.2f}"


def generate():
    expected = {}
    for name, vendor, num, po, site, codes, net, tax, gross in cases:
        path = ROOT / "samples" / (name + ".pdf")
        col, title = brands[vendor]
        issued = "2026-11-24" if name.startswith("E2") else "2026-11-12"
        doc = Canvas(str(path), pagesize=A4, invariant=1)

        def label(x, y, s, size=11, bold=False):
            doc.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            doc.drawString(x, y, s)

        doc.setTitle(f"{vendor} | {num}")
        doc.setFillColor(HexColor(col))
        if vendor in ("Atlas Instruments", "Paperlane Supply"):
            doc.rect(0, 744, 596, 100, fill=1, stroke=0)
            doc.setFillColorRGB(1, 1, 1)
            label(40, 790, title.upper(), 12)
            label(40, 760, vendor, 25, True)
        else:
            label(40, 787, vendor, 25, True)
            label(40, 755, title.upper(), 13)
            doc.rect(40, 731, 510, 3, fill=1, stroke=0)
        doc.setFillColor(HexColor("#192D38"))
        label(40, 690, "BILL TO", 9, True)
        label(40, 670, BUYER, 14)
        label(323, 690, "INVOICE DETAILS", 9, True)
        label(323, 668, "Invoice no.  " + num)
        label(323, 648, "Invoice date  " + issued)
        if po:
            label(323, 628, "Purchase order  " + po)
        if site:
            label(40, 640, "Service / delivery site: " + site)
        if name.startswith("E5"):
            label(40, 603, "Revised invoice - price adjustment")
        doc.setFillColor(HexColor("#EDF1F1"))
        doc.rect(40, 546, 510, 29, stroke=0, fill=1)
        doc.setFillColor(HexColor("#192D38"))
        label(48, 556, "Item code", 10, True)
        label(155, 556, "Description", 10, True)
        label(455, 556, "Amount (INR)", 10, True)
        for idx, code in enumerate(codes):
            y = 519 - idx * 34
            label(48, y, code)
            label(155, y, descs[code], 10)
            amount = ["8000.00", "2000.00"][idx] if len(codes) > 1 else net or gross
            label(458, y, f"{Decimal(amount):,.2f}")
        if name.startswith("A5"):
            label(40, 237, "Billing summary continues on page 2.", 10)
            doc.showPage()
            doc.setFillColor(HexColor(col))
            label(40, 785, vendor, 24, True)
            label(40, 745, "Billing summary  /  " + num, 14)
            label(40, 710, "Currency: INR", 11)
            label(40, 421, "All amounts are inclusive of applicable taxes.")
        if net:
            label(312, 410, "Subtotal   " + money(net))
            label(312, 386, "Tax (18%)   " + money(tax))
        else:
            label(40, 421, "All amounts are inclusive of applicable taxes.")
        doc.setStrokeColor(HexColor(col))
        doc.line(40, 350, 550, 350)
        label(40, 317, "Total payable", 15, True)
        label(314, 317, money(gross), 17, True)
        label(40, 237, "Payment terms: 30 days from invoice date", 10)
        label(40, 64, "Supplier copy   /   Fictional training document", 9)
        doc.save()
        if name.startswith("E1"):
            # Rasterize the actual A1 invoice. This PDF has no text layer.
            with pymupdf.open(ROOT / "samples/A1_Northstar_milestone.pdf") as original:
                png = (
                    original[0]
                    .get_pixmap(
                        matrix=pymupdf.Matrix(1.8, 1.8), colorspace=pymupdf.csGRAY
                    )
                    .tobytes("png")
                )
            scan = Canvas(str(path), pagesize=A4, invariant=1)
            scan.drawImage(ImageReader(BytesIO(png)), 0, 0, width=A4[0], height=A4[1])
            scan.save()
        fields = dict(
            document_type="invoice",
            vendor=vendor,
            buyer=BUYER,
            number=num,
            date=issued,
            po=po,
            site=site,
            currency="INR",
            total=gross,
            subtotal=net,
            tax=tax,
            tax_basis="separate" if net else "inclusive",
            items=[{"description": descs[c], "code": c} for c in codes],
            concerns=[],
        )
        quotes = {
            k: fields[k]
            for k in ("vendor", "buyer", "number", "date", "po", "currency")
            if fields[k]
        }
        quotes["total"] = "Total payable " + money(gross)
        for field in ("subtotal", "tax"):
            if fields[field]:
                quotes[field] = field + " " + money(fields[field])
        fields["evidence"] = [
            dict(field=k, page=1, quote=v) for k, v in quotes.items()
        ] + [dict(field="item_code", page=1, quote=c) for c in codes]
        if name.startswith("A5"):
            for ref in fields["evidence"]:
                if ref["field"] in ("total", "currency"):
                    ref["page"] = 2
        expected[name] = fields
    (ROOT / "tests" / "expected_fields.json").write_text(
        json.dumps(expected, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    generate()
