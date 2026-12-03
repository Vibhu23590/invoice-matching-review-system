"""Accessible presentation of invoice decisions. All document text is escaped."""

from html import escape

import streamlit as st
from policy import minor, rupees

STATES = {
    "Approved": "green",
    "Needs review": "amber",
    "Blocked as duplicate": "purple",
    "Processing failed": "red",
    "Rejected": "red",
    "Pass": "green",
    "Review": "amber",
    "Duplicate": "purple",
    "Failed": "red",
    "Saved": "green",
    "Complete": "green",
}
PHASES = ("Intake", "Extraction", "Checks", "Record")


def safe(value):
    return escape(str(value))


def badge(label):
    return f'<span class="ap-badge {STATES.get(label, "blue")}">{safe(label)}</span>'


def heading(title, detail):
    st.html(
        f'<div class="ap-heading"><div class="ap-path">Meridian Operations <span>/</span> Accounts payable</div>'
        f"<h1>{safe(title)}</h1><p>{safe(detail)}</p></div>"
    )


def metrics(counts):
    items = [
        ("Total runs", sum(counts.values()), "slate"),
        ("Awaiting review", counts.get("Needs review", 0), "amber"),
        ("Approved", counts.get("Approved", 0), "green"),
        ("Duplicate blocks", counts.get("Blocked as duplicate", 0), "purple"),
    ]
    return (
        '<div class="ap-metrics">'
        + "".join(
            f'<div class="ap-stat"><span class="ap-dot {tone}"></span>{safe(label)}'
            f"<strong>{value}</strong></div>"
            for label, value, tone in items
        )
        + "</div>"
    )


def trace_rows(events):
    return "".join(
        f'<div class="ap-trace-row"><time>+{float(e["Seconds"]):.2f}s</time>'
        f"<div><strong>{safe(e['Stage'])}</strong><p>{safe(e.get('Detail', ''))}</p></div>"
        f"{badge(e.get('Status', 'Logged'))}</div>"
        for e in events
    )


def live_panel(events):
    current = events[-1]
    seen = {e["Phase"] for e in events}
    failed = {e["Phase"] for e in events if e["Status"] == "Failed"}
    chips = []
    for phase in PHASES:
        cls = (
            "failed"
            if phase in failed
            else "active"
            if phase == current["Phase"]
            else "done"
            if phase in seen
            else ""
        )
        chips.append(f'<span class="{cls}">{phase}</span>')
    return (
        f'<section class="ap-live" aria-label="Live processing"><div class="ap-live-head">'
        f"<strong>Processing activity</strong><time>+{current['Seconds']:.2f}s</time></div>"
        f'<div class="ap-phases">{"".join(chips)}</div>{trace_rows(events[-3:])}</section>'
    )


def decision_header(row, inv, out, target=st):
    status = row["status"]
    tone = STATES.get(status, "blue")
    title = inv.get("vendor") or row["filename"]
    ids = [inv.get("number"), out.get("po") or inv.get("po"), inv.get("date")]
    ref = " · ".join(str(v) for v in ids if v) or "Run " + row["run_id"][:8]
    amount = minor(inv.get("total"))
    gross = (
        rupees(amount)
        if amount is not None and inv.get("currency") == "INR"
        else " ".join(str(v) for v in (inv.get("currency"), inv.get("total")) if v)
    )
    amount_html = f'<strong class="ap-amount">{safe(gross)}</strong>' if gross else ""
    target.html(
        f'<section class="ap-decision {tone}"><div class="ap-split">'
        f'<div><div class="ap-path">{safe(ref)}</div><h2>{safe(title)}</h2></div><div class="ap-money">{amount_html}{badge(status)}</div></div>'
        f'<p>{safe(out["reason"])}</p><div class="ap-next"><b>Next action</b> {safe(out["next"])}</div></section>'
    )


def check_list(findings):
    return (
        '<div class="ap-checks">'
        + "".join(
            f'<div class="ap-check"><div>{badge(c["Result"])}</div><div><strong>{safe(c["Check"])}</strong>'
            f"<p>{safe(c['Detail'])}</p></div></div>"
            for c in findings
        )
        + "</div>"
    )
