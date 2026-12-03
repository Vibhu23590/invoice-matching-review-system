from time import monotonic
from uuid import uuid4

from reader import inspect_pdf, extract, InputError, ReadError


def process(
    store,
    workspace,
    name,
    raw,
    key,
    model,
    notify=lambda stage: None,
    extractor=extract,
    on_event=None,
):
    run_id = uuid4().hex
    started = monotonic()
    events = []

    def emit(phase, title, detail="", status="Started"):
        event = {
            "Seconds": round(monotonic() - started, 2),
            "Phase": phase,
            "Stage": title,
            "Detail": detail,
            "Status": status,
        }
        events.append(event)
        notify(title)
        if on_event is not None:
            on_event(event)

    def record_check(check):
        emit("Checks", check["Check"], check["Detail"], check["Result"])

    def storage_stage(title):
        phase = "Record" if title == "Saving decision and audit trail" else "Checks"
        emit(phase, title)

    pages, invoice, failure = 0, None, None
    phase = "Intake"
    try:
        emit(phase, "Validating document", f"{name} · {len(raw):,} bytes")
        pages = inspect_pdf(raw)
        emit(phase, "PDF accepted", f"{pages} readable page(s).", "Complete")
        phase = "Extraction"
        emit(
            phase,
            "Reading invoice with Gemini",
            f"{model} · awaiting structured fields and source references",
        )
        invoice = extractor(raw, key, model)
        emit(
            phase,
            "Invoice fields received",
            f"{invoice.vendor or 'Supplier missing'} · {invoice.number or 'Invoice number missing'} · "
            f"{invoice.currency or 'Currency missing'} {invoice.total or 'Total missing'} · "
            f"{len(invoice.items)} item(s) · {len(invoice.evidence)} source reference(s)",
            "Complete",
        )
    except (InputError, ReadError) as exc:
        failure = str(exc)
        emit(phase, "Processing interrupted", failure, "Failed")
    result = store.save(
        workspace,
        run_id,
        name,
        raw,
        pages,
        invoice,
        {"model": model, "pages": pages, "events": events},
        failure,
        stage=storage_stage,
        on_check=record_check,
    )
    # Only publish completion to the live view after the transaction has committed.
    emit(
        "Record",
        "Decision recorded",
        result["decision"] + " · " + result["reason"],
        "Saved",
    )
    return run_id
