import json
import os
import re
import secrets
from pathlib import Path

import streamlit as st
from flow import process
from policy import VENDORS, minor, norm, rupees
from reader import preview, DEFAULT_MODEL
from store import Store

APP_TITLE = "Invoice Matching & Review System"
st.set_page_config(page_title=APP_TITLE, page_icon="🧾", layout="wide")
ROOT = Path(__file__).resolve().parent


def setting(name, default=""):
    if os.getenv(name):
        return os.environ[name]
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default


@st.cache_resource
def database(url):
    return Store(url, ROOT / ".local" / "desk.sqlite3")


def fresh():
    token = secrets.token_hex(20)
    st.query_params["workspace"] = token
    st.session_state.pop("last_run", None)
    return token


space = st.query_params.get("workspace", "")
if not re.fullmatch("[a-f0-9]{40}", space):
    space = fresh()
url = setting("DATABASE_URL")
try:
    db = database(url)
except Exception:
    st.error(
        "Could not open the database. Check DATABASE_URL, database permissions and connectivity."
    )
    st.stop()
key = setting("GEMINI_API_KEY")
model = setting("GEMINI_MODEL", DEFAULT_MODEL)
samples = sorted((ROOT / "samples").glob("*.pdf"))
if message := st.session_state.pop("review_message", None):
    st.toast(message)


def review_form(run_id, invoice):
    st.write("Manual review")
    vendor_ids = {
        v["vendor_id"]
        for v in VENDORS
        if v["approved"] == "yes" and norm(v["name"]) == norm(invoice["vendor"])
    }
    orders = {
        o["po"]: o
        for o in db.purchase_orders(space)
        if o["vendor_id"] in vendor_ids
        and o["status"] == "Open"
        and o["currency"] == invoice["currency"]
    }
    options = list(orders)
    extracted_po = norm(invoice["po"])
    with st.form("review_" + run_id, enter_to_submit=False):
        po = st.selectbox(
            "Purchase order for approval",
            options,
            index=options.index(extracted_po) if extracted_po in orders else None,
            format_func=lambda ref: f"{ref} · {orders[ref]['site']}",
            placeholder="Select a confirmed purchase order",
        )
        note = st.text_area(
            "Review note",
            placeholder="Explain the decision and any information you verified.",
        )
        approve_col, reject_col = st.columns(2)
        approve = approve_col.form_submit_button("Approve", type="primary")
        reject = reject_col.form_submit_button("Reject")
    if approve or reject:
        decision = "Approved" if approve else "Rejected"
        try:
            db.review(space, run_id, decision, note, po)
        except ValueError as exc:
            st.error(str(exc))
        except Exception:
            st.error(
                "Could not confirm the review decision. Check run history before retrying."
            )
        else:
            st.session_state["review_message"] = f"Invoice {decision.lower()}."
            st.rerun()


def show_run(run_id):
    row = db.detail(space, run_id)
    if not row:
        return
    out = json.loads(row["outcome"])
    inv = json.loads(row["invoice"])
    audit = json.loads(row["audit"])
    status = row["status"]
    st.subheader(status)
    st.caption(row["filename"] + " · Run " + run_id[:8])
    getattr(
        st,
        {
            "Approved": "success",
            "Needs review": "warning",
            "Blocked as duplicate": "warning",
            "Processing failed": "error",
            "Rejected": "error",
        }[status],
    )(out["reason"])
    st.write(out["next"])
    if review := out.get("review"):
        if status == "Approved":
            st.write(f"Confirmed purchase order **{out['po']}**")
        st.caption(f"Manual decision recorded {review['time']}")
        st.caption(f"Original decision · {review['original']['reason']}")
    if out["balance"]:
        b = out["balance"]
        for col, field in zip(
            st.columns(3), ("Previously approved", "Before", "After")
        ):
            col.metric(
                {"Before": "Balance before", "After": "Balance after"}.get(
                    field, field
                ),
                rupees(b[field]),
            )
        st.caption(
            "Authorized "
            + rupees(b["PO limit"])
            + " · Lifetime tolerance "
            + rupees(b["Lifetime tolerance"])
        )
    if out["related"]:

        def open_original():
            st.session_state["last_run"] = out["related"]
            st.session_state["nav"] = "Process invoice"

        st.button(
            "Open original approval", key="original" + run_id, on_click=open_original
        )
    if out["candidates"]:
        st.write("Candidate purchase orders")
        st.dataframe(out["candidates"], hide_index=True)
    if out["checks"]:
        st.write("Decision checks")
        st.dataframe(out["checks"], hide_index=True, width="stretch")
    if row["pdf"]:
        with st.expander("Source document and extracted evidence", expanded=bool(inv)):
            left, right = st.columns([1, 1])
            with left:
                page = st.number_input(
                    "Source page", 1, max(1, audit["pages"]), 1, key="p" + run_id
                )
                st.image(preview(bytes(row["pdf"]), page), width="stretch")
            with right:
                if inv:
                    fields = (
                        "vendor",
                        "buyer",
                        "number",
                        "date",
                        "currency",
                        "po",
                        "site",
                        "subtotal",
                        "tax",
                        "total",
                    )
                    st.dataframe(
                        [{"Field": f, "Value": inv.get(f) or "—"} for f in fields],
                        hide_index=True,
                    )
                    st.write("Gemini source references")
                    st.dataframe(inv["evidence"], hide_index=True)
                    if inv["items"]:
                        st.dataframe(inv["items"], hide_index=True)
    if status == "Needs review":
        review_form(run_id, inv)
    with st.expander("Run details"):
        st.caption(f"{run_id} · {row['created']} UTC · {audit['model']}")
        st.dataframe(audit["events"], hide_index=True)
        st.download_button(
            "Download decision JSON",
            json.dumps(
                {"run": run_id, "invoice": inv, "outcome": out, "audit": audit},
                ensure_ascii=False,
                indent=2,
            ),
            f"decision-{run_id[:8]}.json",
            "application/json",
        )


with st.sidebar:
    st.title(APP_TITLE)
    view = st.radio(
        "Workspace",
        ["Process invoice", "Run history", "Purchase orders"],
        key="nav",
        index=0,
    )
    st.caption(f"Workspace {space[:8]} · " + ("PostgreSQL" if url else "Local SQLite"))
    st.caption(
        "Bookmark this workspace URL to revisit its runs. Share the app's base URL for a fresh reviewer workspace."
    )
    if st.button("Start fresh workspace"):
        fresh()
        st.rerun()
    with st.expander("Decision policy"):
        st.write(
            "INR gross amounts. One Meridian Operations invoice per PDF. Auto-approval needs an approved supplier, explicit open PO, supported item codes and source evidence. Inferred orders require review."
        )
        st.write(
            "PO tolerance is the lower of 1% or ₹500 across all installments. Only approvals consume balance. A negative closing balance reports an approved overage. Tax arithmetic allows ₹0.01 rounding."
        )
        st.write(
            "An approval clears the invoice for the next AP step. Payment is outside this workflow."
        )

if view == "Process invoice":
    st.title("Process an invoice")
    st.write("Check a supplier invoice against its purchase order and prior approvals.")
    if not key:
        st.info("Add GEMINI_API_KEY in Streamlit secrets to enable live extraction.")
    mode = st.radio(
        "Document source", ["Sample invoice", "Upload PDF"], horizontal=True
    )
    raw, name = None, None
    if mode == "Sample invoice":
        sample = st.selectbox(
            "Demo invoice", samples, format_func=lambda p: p.stem.replace("_", " ")
        )
        if sample:
            raw, name = sample.read_bytes(), sample.name
            st.download_button("Download sample PDF", raw, name, "application/pdf")
        st.caption(
            "For the linked scenarios, process A1 first, then E1, E2 and E5 in any order. E3 and E4 run independently."
        )
    else:
        up = st.file_uploader("Invoice PDF · up to 6 MB and 12 pages", type=["pdf"])
        if up:
            raw, name = up.getvalue(), up.name
    st.caption(
        "Use synthetic documents. Processing sends the PDF to Google's Gemini API and stores the run in this workspace."
    )
    if st.button("Process invoice", type="primary", disabled=not raw or not key):
        with st.status("Processing invoice", expanded=True) as progress:
            try:
                run_id = process(db, space, name, raw, key, model, progress.write)
                st.session_state["last_run"] = run_id
                failed = db.detail(space, run_id)["status"] == "Processing failed"
                progress.update(
                    label="Processing failed" if failed else "Decision recorded",
                    state="error" if failed else "complete",
                    expanded=False,
                )
            except Exception:
                progress.update(
                    label="Could not confirm the saved decision", state="error"
                )
                st.error("Check database connectivity and run history before retrying.")
                st.stop()
    if st.session_state.get("last_run"):
        st.divider()
        show_run(st.session_state["last_run"])
elif view == "Run history":
    st.title("Run history")
    rows = db.history(space)
    statuses = [
        "Approved",
        "Needs review",
        "Blocked as duplicate",
        "Processing failed",
        "Rejected",
    ]
    for col, label in zip(st.columns(len(statuses)), statuses):
        col.metric(label, sum(r["status"] == label for r in rows))
    filt = st.selectbox("Decision filter", ["All decisions"] + statuses)
    matches = [r for r in rows if filt == "All decisions" or r["status"] == filt]
    if matches:
        summary = []
        for r in matches:
            i, o = json.loads(r["invoice"]), json.loads(r["outcome"])
            summary.append(
                {
                    "Run": r["run_id"][:8],
                    "Time (UTC)": r["created"][:19],
                    "File": r["filename"],
                    "Vendor": i.get("vendor"),
                    "Invoice": i.get("number"),
                    "PO": o.get("po") or i.get("po"),
                    "Amount": i.get("total"),
                    "Currency": i.get("currency"),
                    "Decision": r["status"],
                    "Reason": o["reason"],
                }
            )
        st.dataframe(summary, hide_index=True, width="stretch")
        selected = st.selectbox(
            "Inspect a run",
            matches,
            format_func=lambda r: r["filename"] + " · " + r["run_id"][:8],
        )
        show_run(selected["run_id"])
    else:
        st.info("No matching runs in this workspace.")
else:
    st.title("Purchase orders")
    orders = db.purchase_orders(space)
    st.caption("Procurement reference data · current authorized amounts in INR")
    st.dataframe(orders, hide_index=True, width="stretch")

    st.subheader("Amend purchase order")
    st.caption("Record a procurement-approved increase in this workspace.")
    open_orders = {order["po"]: order for order in orders if order["status"] == "Open"}
    po = st.selectbox("Purchase order to amend", list(open_orders), index=None)
    if po:
        limit = open_orders[po]["limit_rupees"]
        st.write(f"Current authorized amount **{rupees(minor(limit))}**")
        with st.form(f"amend_{po}_{limit}", enter_to_submit=False):
            amount = st.text_input(
                "New authorized amount (INR)", placeholder="105000.00"
            )
            reason = st.text_area("Amendment reason")
            amend = st.form_submit_button("Save amendment", type="primary")
        if amend:
            try:
                db.amend_order(space, po, amount, reason)
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.error(
                    "Could not confirm the amendment. Check amendment history before retrying."
                )
            else:
                st.session_state["review_message"] = f"{po} amendment saved."
                st.rerun()

    with st.expander("Amendment history"):
        amendments = db.amendment_history(space)
        if amendments:
            st.dataframe(
                [
                    {
                        "PO": entry["po"],
                        "Previous amount": rupees(entry["previous_limit"]),
                        "New amount": rupees(entry["new_limit"]),
                        "Reason": entry["reason"],
                        "Time (UTC)": entry["created"],
                    }
                    for entry in amendments
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.write("No amendments recorded in this workspace.")
    with st.expander("Vendor directory"):
        st.dataframe(VENDORS, hide_index=True, width="stretch")
