import json
import os
import re
import secrets
from pathlib import Path

import streamlit as st
from flow import process
from policy import VENDORS, minor, norm, rupees
from reader import preview, inspect_pdf, InputError, DEFAULT_MODEL
from store import Store
from presentation import (
    check_list,
    heading,
    decision_header,
    metrics,
    live_panel,
    trace_rows,
)

APP_TITLE = "Invoice Matching & Review System"
st.set_page_config(page_title=APP_TITLE, page_icon="🧾", layout="wide")
ROOT = Path(__file__).resolve().parent
st.html(ROOT / "ap.css")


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


def show_run(run_id, target=st):
    row = db.detail(space, run_id)
    if not row:
        return
    out = json.loads(row["outcome"])
    inv = json.loads(row["invoice"])
    audit = json.loads(row["audit"])
    status = row["status"]
    decision_header(row, inv, out, target)
    st.caption(row["filename"] + " · Run " + run_id[:8])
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
    labels = ["Decision checks", "Source evidence", "Run activity"]
    if status == "Needs review":
        labels.insert(1, "Resolve invoice")
    tabs = dict(zip(labels, st.tabs(labels)))
    if "Resolve invoice" in tabs:
        with tabs["Resolve invoice"]:
            review_form(run_id, inv)
    with tabs["Decision checks"]:
        if out["checks"]:
            st.caption(
                "Checks from the original automated assessment"
                if out.get("review")
                else "Checks evaluated for this decision"
            )
            findings = sorted(
                out["checks"], key=lambda check: check["Result"] == "Pass"
            )
            st.html(check_list(findings))
        else:
            st.info("Processing stopped before business checks could run.")
    with tabs["Source evidence"]:
        if row["pdf"]:
            with st.container():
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
        else:
            st.caption("No readable PDF was saved for this run.")
    with tabs["Run activity"]:
        st.caption(f"{run_id} · {row['created']} UTC · {audit['model']}")
        st.html(trace_rows(audit["events"]))
        original = out.get("review", {}).get("original", out)
        st.caption(f"Saved automated decision · {original['decision']}")
        if review := out.get("review"):
            st.caption(f"Manual review · {review['decision']} · {review['time']}")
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
    st.html(
        '<div class="ap-brand"><small>Accounts payable</small>'
        f"<h2>{APP_TITLE.replace('&', '&amp;')}</h2></div>"
    )
    view = st.radio(
        "Workspace",
        ["Process invoice", "Review queue", "Run history", "Purchase orders"],
        key="nav",
        index=0,
        format_func=lambda name: {
            "Process invoice": "Invoice intake",
            "Run history": "Run history",
        }.get(name, name),
    )
    st.divider()
    st.caption(f"Workspace {space[:8]} · " + ("PostgreSQL" if url else "Local SQLite"))
    st.caption(
        "Bookmark this workspace to return to its invoices and purchase orders."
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


def open_run(run_id):
    st.session_state["last_run"] = run_id
    st.session_state["nav"] = "Process invoice"


if view == "Process invoice":
    heading(
        "Invoice intake",
        "Process a supplier PDF against purchase orders and earlier approvals.",
    )
    summary_slot = st.empty()
    summary_slot.html(metrics(db.overview(space)))
    if not key:
        st.info("Add GEMINI_API_KEY in Streamlit secrets to enable live extraction.")
    live_slot = st.empty()
    intake, queue = st.columns([1.35, 1], gap="medium")
    with intake, st.container(border=True, key="intake_card"):
        st.subheader("Invoice document")
        mode = st.radio(
            "Document source",
            ["Sample invoice", "Upload PDF"],
            horizontal=True,
            label_visibility="collapsed",
        )
        raw, name = None, None
        if mode == "Sample invoice":
            sample = st.selectbox(
                "Sample invoice",
                samples,
                format_func=lambda p: p.stem.replace("_", " "),
            )
            if sample:
                raw, name = sample.read_bytes(), sample.name
        else:
            up = st.file_uploader("Invoice PDF · up to 6 MB and 12 pages", type=["pdf"])
            if up:
                raw, name = up.getvalue(), up.name
        st.caption("Use synthetic invoices. Processing sends the document to Gemini.")
        buttons = st.columns(2)
        submit = buttons[0].button(
            "Process invoice",
            icon=":material/play_arrow:",
            type="primary",
            disabled=not raw or not key,
            width="stretch",
        )
        if mode == "Sample invoice" and raw:
            buttons[1].download_button(
                "Download PDF", raw, name, "application/pdf", width="stretch"
            )
    with queue, st.container(border=True, key="pending_card"):
        queue_slot = st.empty()

    if submit:
        timeline = live_slot
        events = []

        def update(event):
            events.append(event)
            timeline.html(live_panel(events))

        try:
            run_id = process(db, space, name, raw, key, model, on_event=update)
            st.session_state["last_run"] = run_id
        except Exception:
            st.error(
                "Could not confirm the saved decision. Check database connectivity and run history before retrying."
            )
            st.stop()
        timeline.empty()
        summary_slot.html(metrics(db.overview(space)))

    with queue_slot.container():
        pending = db.review_queue(space)
        if pending:
            st.subheader("Review queue")
            st.caption("Oldest outstanding invoices")
            for row in pending:
                i = json.loads(row["invoice"])
                col, action = st.columns([2.3, 1], vertical_alignment="center")
                col.text(i.get("vendor") or row["filename"])
                col.caption(
                    f"{i.get('number') or 'No invoice number'} · {i.get('currency') or ''} {i.get('total') or '—'}"
                )
                action.button(
                    "Inspect",
                    key="jump" + row["run_id"],
                    on_click=open_run,
                    args=(row["run_id"],),
                )
        elif raw:
            st.subheader("Document preview")
            try:
                page_count = inspect_pdf(raw)
                image_col, file_col = st.columns([1, 1.3])
                image_col.image(preview(raw, 1), width="stretch")
                file_col.text(name)
                file_col.caption(f"Page 1 of {page_count} · {len(raw) / 1024:.1f} KB")
            except (InputError, RuntimeError, ValueError):
                st.info("A preview is unavailable for this document.")
        else:
            st.subheader("Review queue")
            st.info("No invoices awaiting review.", icon=":material/task_alt:")
    if st.session_state.get("last_run"):
        show_run(st.session_state["last_run"], live_slot)
elif view in ("Review queue", "Run history"):
    queue_only = view == "Review queue"
    heading(
        view,
        "Investigate exceptions and record a resolution."
        if queue_only
        else "Find a previous decision and inspect its evidence.",
    )
    rows = db.history(space)
    counts = db.overview(space)
    st.html(metrics(counts))
    search_col, filter_col = st.columns([2, 1])
    term = (
        search_col.text_input(
            "Search invoices", placeholder="Supplier, invoice number, PO or filename"
        )
        .casefold()
        .strip()
    )
    if queue_only:
        filt = "Needs review"
        rows.reverse()
        filter_col.caption("Outstanding invoices · oldest first")
    else:
        filt = filter_col.selectbox(
            "Decision filter",
            [
                "All decisions",
                "Approved",
                "Needs review",
                "Blocked as duplicate",
                "Processing failed",
                "Rejected",
            ],
        )
    matches = [r for r in rows if filt == "All decisions" or r["status"] == filt]
    if term:

        def contains(row):
            invoice, outcome = json.loads(row["invoice"]), json.loads(row["outcome"])
            values = [
                row["filename"],
                row["run_id"],
                invoice.get("number"),
                invoice.get("vendor"),
                outcome.get("po"),
            ]
            return any(term in str(value).casefold() for value in values if value)

        matches = [row for row in matches if contains(row)]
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
    heading(
        "Purchase orders",
        "Inspect current authorizations, approved spend and remaining balances.",
    )
    orders = db.purchase_orders(space)
    with db.connection() as conn:
        approvals = db.approvals(conn, space)
    spend = {}
    for approval in approvals:
        po_key = norm(approval["approved_po"])
        spend[po_key] = spend.get(po_key, 0) + approval["amount"]
    vendors = {v["vendor_id"]: v["name"] for v in VENDORS}
    st.dataframe(
        [
            {
                "Order": o["po"],
                "Supplier": vendors.get(o["vendor_id"], o["vendor_id"]),
                "Site": o["site"],
                "Scope": o["scope"],
                "Authorized": rupees(minor(o["limit_rupees"])),
                "Approved spend": rupees(spend.get(o["po"], 0)),
                "Available": rupees(minor(o["limit_rupees"]) - spend.get(o["po"], 0)),
                "Allowed item codes": o["codes"],
                "Status": o["status"],
            }
            for o in orders
        ],
        hide_index=True,
        width="stretch",
    )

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
