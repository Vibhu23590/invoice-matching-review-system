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
):
    run_id = uuid4().hex
    started = monotonic()
    events = []

    def stage(message):
        events.append({"Seconds": round(monotonic() - started, 2), "Stage": message})
        notify(message)

    pages, invoice, failure = 0, None, None
    try:
        stage("Validating PDF")
        pages = inspect_pdf(raw)
        stage(f"Reading {pages} page(s) with Gemini")
        invoice = extractor(raw, key, model)
        stage("Structured fields received from Gemini")
    except (InputError, ReadError) as exc:
        failure = str(exc)
    store.save(
        workspace,
        run_id,
        name,
        raw,
        pages,
        invoice,
        {"model": model, "pages": pages, "events": events},
        failure,
        stage,
    )
    return run_id
