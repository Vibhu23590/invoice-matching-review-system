import csv
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
BUYER = "Meridian Operations Pvt Ltd"


def load_rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


VENDORS = load_rows("vendors.csv")
ORDERS = load_rows("orders.csv")


def norm(value):
    return " ".join((value or "").upper().split())


def minor(value):
    if not value or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", value):
        return None
    return int(Decimal(value) * 100)


def rupees(paise):
    return f"₹{Decimal(paise) / 100:,.2f}"


def cited(inv, field, value, pages):
    for evidence in inv.evidence:
        if evidence.field != field or not 1 <= evidence.page <= pages:
            continue
        q = norm(evidence.quote)
        if field in ("total", "tax", "subtotal"):
            nums = re.findall(r"(?<![\w.])[\d,]+(?:\.\d{1,2})?(?![\w.])", q)
            if minor(value) in [minor(n.replace(",", "")) for n in nums]:
                return True
        elif field == "currency" and value == "INR":
            if re.search(r"\bINR\b|₹|\bRS\.?(?:\s|$)", q):
                return True
        elif field == "date":
            try:
                d = date.fromisoformat(value)
            except (ValueError, TypeError):
                continue
            if any(
                norm(d.strftime(fmt)) in q
                for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y")
            ):
                return True
        elif value and norm(value) in q:
            return True
    return False


def evaluate(inv, pages, digest, approved, orders=ORDERS, on_check=None):
    """Evaluate against approved runs from the same workspace under a write lock."""
    checks = []
    result = {
        "decision": "Needs review",
        "reason": "",
        "next": "",
        "checks": checks,
        "po": inv.po,
        "related": None,
        "candidates": [],
        "balance": None,
    }

    def record(name, result, detail):
        finding = {"Check": name, "Result": result, "Detail": detail}
        checks.append(finding)
        if on_check is not None:
            on_check(finding)

    def check(name, ok, detail):
        record(name, "Pass" if ok else "Review", detail)
        return ok

    def finish(reason, action, decision="Needs review"):
        result.update(decision=decision, reason=reason, next=action)
        return result

    vendor = next(
        (
            v
            for v in VENDORS
            if norm(v["name"]) == norm(inv.vendor) and v["approved"] == "yes"
        ),
        None,
    )
    total = minor(inv.total)
    check(
        "Document and buyer",
        inv.document_type == "invoice" and norm(inv.buyer) == norm(BUYER),
        f"{inv.document_type} · billed to {inv.buyer or 'unspecified'}",
    )
    check(
        "Approved vendor",
        bool(vendor),
        f"{vendor['vendor_id']} · {vendor['name']} is approved in procurement records."
        if vendor
        else f"No approved supplier match for {inv.vendor or 'missing supplier'}.",
    )
    issues = []
    for field in ("vendor", "buyer", "number", "date", "currency", "total"):
        if not cited(inv, field, getattr(inv, field), pages) or not getattr(inv, field):
            issues.append(field)
    check(
        "Critical field evidence",
        not issues,
        "Missing or unsupported: " + ", ".join(issues)
        if issues
        else "Source references supplied for all required fields",
    )
    check(
        "Payable amount",
        total is not None and total > 0 and inv.currency == "INR",
        f"{inv.currency} {inv.total}",
    )
    # A corrected or re-scanned invoice can reuse its original invoice number.
    previous = next(
        (
            a
            for a in approved
            if a["digest"] == digest
            or (
                vendor
                and norm(a["vendor"]) == norm(inv.vendor)
                and inv.number
                and norm(a["number"]) == norm(inv.number)
            )
        ),
        None,
    )
    if previous:
        result["related"] = previous["run_id"]
        same = previous["digest"] == digest or (
            not issues
            and all(c["Result"] == "Pass" for c in checks)
            and previous["amount"] == total
            and previous["currency"] == inv.currency
            and previous["date"] == inv.date
            and norm(previous["po"]) == norm(inv.po)
            and minor(previous["subtotal"]) == minor(inv.subtotal)
            and minor(previous["tax"]) == minor(inv.tax)
            and previous["tax_basis"] == inv.tax_basis
            and not inv.concerns
            and sorted(norm(i["code"]) for i in previous["items"])
            == sorted(norm(i.code) for i in inv.items)
            and norm(previous["site"]) == norm(inv.site)
        )
        record(
            "Previous approval",
            "Duplicate" if same else "Review",
            f"Prior run {previous['run_id'][:8]} · {previous['number']} · "
            f"{previous['currency']} {previous['total']} · {previous['date']}. "
            + (
                "Identical PDF fingerprint."
                if previous["digest"] == digest
                else "Different PDF fingerprint. Compared supplier, invoice number and billing details."
            ),
        )
        if same:
            return finish(
                f"Invoice {inv.number} matches an earlier approval.",
                "Refer to the linked approval. No additional amount was recorded.",
                "Blocked as duplicate",
            )
        return finish(
            "This invoice number was approved earlier, but its details differ.",
            "Compare the revision with the linked original and obtain a credit or replacement authorization.",
        )
    check(
        "Duplicate lookup",
        True,
        "No earlier approval with this fingerprint or verified vendor and invoice number.",
    )
    net, tax = minor(inv.subtotal), minor(inv.tax)
    if inv.tax_basis == "separate":
        valid = (
            net is not None
            and tax is not None
            and total is not None
            and abs(net + tax - total) <= 1
        )
        valid = valid and all(
            cited(inv, f, getattr(inv, f), pages) for f in ("subtotal", "tax")
        )
        detail = f"Net {inv.subtotal} + tax {inv.tax} compared with gross {inv.total}."
        if None not in (net, tax, total):
            detail += f" Difference {rupees(abs(net + tax - total))}; allowed ₹0.01."
    else:
        valid = (
            inv.tax_basis == "inclusive" and inv.subtotal is None and inv.tax is None
        )
        detail = f"Tax basis: {inv.tax_basis}. Inclusive-only invoices must clearly identify a gross amount."
    check("Gross total and tax", valid, detail)
    codes = {norm(i.code) for i in inv.items}

    def scope(order):
        return (
            bool(codes)
            and codes <= set(order["codes"].split("|"))
            and all(cited(inv, "item_code", item.code, pages) for item in inv.items)
        )

    def spent(po):
        return sum(
            a["amount"] for a in approved if norm(a.get("approved_po", a["po"])) == po
        )

    order = next((o for o in orders if o["po"] == norm(inv.po)), None)
    if not inv.po:
        candidates = []
        for o in orders:
            available = minor(o["limit_rupees"]) - spent(o["po"])
            if (
                vendor
                and vendor["vendor_id"] == o["vendor_id"]
                and o["status"] == "Open"
                and inv.currency == o["currency"]
                and scope(o)
                and (not inv.site or norm(inv.site) == norm(o["site"]))
            ):
                candidates.append(
                    {
                        "PO": o["po"],
                        "Site": o["site"],
                        "Scope": o["scope"],
                        "Available": rupees(available),
                    }
                )
        result["candidates"] = candidates
        record(
            "PO reference",
            "Review",
            "No explicit PO. Candidates: "
            + (", ".join(f"{c['PO']} ({c['Site']})" for c in candidates) or "none"),
        )
        return finish(
            f"No PO reference appears on the invoice. {len(candidates)} candidate order(s) match.",
            "Ask the vendor to confirm the service site and purchase order.",
        )
    if not order:
        record(
            "PO reference", "Review", f"{inv.po} was not found in procurement records."
        )
        return finish(
            f"Purchase order {inv.po} is unknown.",
            "Ask procurement to verify the printed PO reference.",
        )
    check(
        "PO identity",
        bool(
            vendor
            and order["vendor_id"] == vendor["vendor_id"]
            and order["status"] == "Open"
            and order["currency"] == inv.currency
            and cited(inv, "po", inv.po, pages)
        ),
        f"{order['po']} · {order['vendor_id']} · {order['currency']} · {order['status']}",
    )
    check(
        "Authorized scope and site",
        scope(order) and (not inv.site or norm(inv.site) == norm(order["site"])),
        f"Allowed item codes: {order['codes']}. PO location: {order['site']}.",
    )
    check(
        "Extraction concerns",
        not inv.concerns,
        " / ".join(inv.concerns) or "None flagged.",
    )
    cap = minor(order["limit_rupees"])
    prior = spent(order["po"])
    tolerance = min(cap // 100, 50000)
    available = cap - prior
    result["balance"] = {
        "PO limit": cap,
        "Previously approved": prior,
        "Before": available,
        "Lifetime tolerance": tolerance,
        "After": available,
    }
    fits = total is not None and total <= available + tolerance
    check(
        "Cumulative PO limit",
        fits,
        f"PO {rupees(cap)} − prior approvals {rupees(prior)} = {rupees(available)} available. "
        f"Requested {inv.currency} {inv.total}. Lifetime tolerance {rupees(tolerance)}."
        + (
            f" Projected PO overage {rupees(total - available)}."
            if total is not None and total > available
            else ""
        ),
    )
    failed = [c for c in checks if c["Result"] == "Review"]
    if failed:
        first = failed[0]
        if first["Check"] == "Cumulative PO limit":
            return finish(
                f"This invoice would exceed the original PO by {rupees(total - available)}.",
                "Record a procurement-approved increase under Purchase orders or ask for a corrected invoice.",
            )
        return finish(
            first["Check"] + " needs review. " + first["Detail"],
            {
                "Gross total and tax": "Ask the vendor for a corrected gross total or tax breakdown.",
                "Critical field evidence": "Inspect the cited page and request a clearer or completed invoice.",
                "Authorized scope and site": "Confirm the purchased items and service location with procurement.",
            }.get(
                first["Check"],
                "Verify the flagged checks with accounts payable before approval.",
            ),
        )
    result["balance"]["After"] = available - total
    return finish(
        f"{inv.number} matches {order['po']}. Approved {rupees(total)}.",
        "Release to the next AP approval step.",
        "Approved",
    )
