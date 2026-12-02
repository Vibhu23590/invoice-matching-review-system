# Invoice Matching & Review System

An accounts-payable application for Zamp’s PS-1 case study, *Invoice processing — from PDF to decision*. Upload a vendor invoice to see what it bills for, which purchase order (PO) covers it, and how much of that order is still available. The app shows the source PDF, extracted fields, checks, and reason for each decision.

For example, a ₹45,000 invoice appears to fit a ₹1,00,000 order. If ₹60,000 has already been approved, only ₹40,000 remains. The app flags the proposed ₹5,000 overage, shows the earlier spend, and gives the reviewer a way to resolve the exception.

## How a decision is made

1. **Read the document.** Validate the PDF and send it to Gemini. Both uploaded files and built-in samples use the same extraction path. The interface shows each stage as it runs.
2. **Validate the fields.** Check the invoice number, date, supplier, buyer, currency, payable total, and supporting page references. When tax is stated separately, reconcile the printed subtotal and tax with the gross total.
3. **Check previous approvals.** A file fingerprint detects identical copies. Supplier identity, invoice number, and financial details help recognize a repeat even when the supplier sends a new scan. A changed amount under an approved invoice number triggers review.
4. **Match the PO.** Check the supplier, currency, order status, authorized item codes, and service site when supplied. If the PO reference is missing, show candidate orders and the details that distinguish them.
5. **Check the balance and record the decision.** Compare the invoice against the current PO authorization, earlier approvals, and the lifetime tolerance. The duplicate check and booking take place in one database transaction. Run history retains the evidence, checks, and balance at the time of the decision.

| Outcome | What happens |
| --- | --- |
| **Approved** | The invoice clears the next AP step. Its amount counts against the PO. |
| **Needs review** | The reviewer sees the failed checks, suggested action, and any candidate POs. The amount remains unbooked until approval. |
| **Blocked as duplicate** | The result links to the earlier approval. The PO is charged once. |
| **Rejected** | A reviewer closes the exception and records a reason. No spend is booked. |
| **Processing failed** | The app records a technical or input error and gives guidance for another attempt. |

## Why use Vision-Language Model for invoice extraction?

Invoice layouts vary in ways that affect the decision. A page can contain both an invoice date and a due date, or place a subtotal, tax amount, and final payable amount in adjacent rows. Optical character recognition (OCR) can transcribe those values. An OCR-based pipeline would still need a way to map each value to the correct field and associate item codes with their descriptions across vendor layouts.

The app uses **Gemini 3.5 Flash-Lite** (`gemini-3.5-flash-lite`) as a vision-language model (VLM). It accepts the original PDF, uses text and visual layout together, and returns the requested fields as structured JSON in one API call. Digital PDFs and image-only scans share one implementation, which avoids maintaining a separate OCR installation and vendor-specific parsing templates. Each critical field includes a model-transcribed source excerpt and page number that an analyst can inspect alongside the original. [Gemini document processing](https://ai.google.dev/gemini-api/docs/document-processing) · [Structured output](https://ai.google.dev/gemini-api/docs/structured-output)

**Error handling.** The extraction prompt asks Gemini to return `null` for missing or illegible values and to preserve conflicting printed amounts. Pydantic validates the response structure. Python then verifies the business rules. For example, a PDF showing ₹20,000 subtotal, ₹3,600 tax, and ₹24,600 payable goes to review because the figures differ by ₹1,000. Source excerpts help a reviewer investigate possible transcription errors. Invalid API credentials, quota exhaustion, network failures, or malformed model output produce **Processing failed** and leave the PO balance available.

### Extraction cost

Google lists the following standard Gemini Developer API rates for the configured model, checked **3 December 2026**. PDF document tokens are billed at the image input rate. [Google’s Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)

| Billable usage | Free tier, within project quota | Standard paid tier (USD per 1 million tokens) |
| --- | ---: | ---: |
| Input, including the prompt and PDF | $0 | $0.30 |
| Output, including thinking tokens | $0 | $2.50 |

For an **illustrative** request with 2,000 billable input tokens and 800 billable output tokens, the paid extraction cost would be **$0.0026**: `(2,000 × $0.30 + 800 × $2.50) / 1,000,000`. Actual usage depends on the document and response. This example covers model inference only.

Each new extraction or retry can use API quota. Viewing history, checking PO balances, manually reviewing an invoice, and recording a PO amendment all use saved data and Python rules. These operations incur **zero additional model calls**. Local OCR can run without per-token charges. The cost advantage for this project is combining document reading and field extraction in one hosted request while keeping repeat lookups and decisions local to the application.

## Procurement data and policy

The repository includes [five synthetic vendors and six purchase orders](data/) and [ten synthetic invoice PDFs](samples/). The documents cover partial billing, a multipage invoice, an image-only duplicate, cumulative overbilling, ambiguous PO references, inconsistent tax arithmetic, and a revised invoice.

- Meridian Operations Pvt Ltd is the buyer. Each input represents one INR invoice in an unlocked PDF of up to 6 MB and 12 pages.
- Automatic approval requires an approved supplier and an explicit open PO with matching currency and authorized item codes. An inferred PO requires human confirmation. Receiving records and contractual unit prices would be needed for three-way matching.
- PO authorizations are tax-inclusive. Separately stated net and tax must reconcile to the gross total within ₹0.01. A clearly labeled tax-inclusive total may omit the breakdown.
- The cumulative tolerance is the lower of **1% of the current PO limit or ₹500**. All installments share that allowance. Negative remaining balances show approved overages explicitly.
- Approval clears the invoice for the next AP step. The app records decisions and spend. Payment execution is outside its scope.

## Manual review and PO amendments

Open a **Needs review** result after processing or from **Run history**. Enter a review note and choose **Approve** or **Reject**. For approval, confirm the open PO to charge. The app checks vendor and invoice identity, a positive INR amount, prior approvals, and the current balance before booking. The saved record includes the reviewer’s decision, note, timestamp, and original automated assessment.

Under **Purchase orders → Amend purchase order**, record a procurement-authorized increase by entering the new total and reason. **Amendment history** shows the old and new limits. An existing invoice awaiting review can use the amended limit immediately, without another upload or Gemini request. Earlier decisions retain their historical balance snapshots.

## Run locally on Windows

Use Python 3.12. From the repository directory containing `app.py`, open PowerShell and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .streamlit\secrets.toml)) {
    Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
}
notepad .streamlit\secrets.toml
```

Set these top-level entries in the local secrets file. Supply your own Google AI Studio key and keep the file out of version control.

```toml
GEMINI_API_KEY = "your-actual-key"
GEMINI_MODEL = "gemini-3.5-flash-lite"
```

Start the app and open the URL printed in the terminal:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Local runs use SQLite in `.local/desk.sqlite3` by default. Each workspace has its own history, approvals, and amendments. Bookmark its URL to return to it. Anyone with that workspace URL can access its invoices. Use synthetic documents in a publicly shared deployment. Google’s free tier may use submitted content to improve its products. [Gemini API terms](https://ai.google.dev/gemini-api/terms)

## Deploy on Streamlit Community Cloud

1. Connect the GitHub repository to Streamlit Community Cloud. Select the branch containing the app, choose `app.py` as the entry point, and use Python 3.12.
2. For durable hosted history, provision PostgreSQL and copy the connection string, including its TLS options. The database role needs permission to create tables and indexes.
3. In **Advanced settings → Secrets**, enter the Gemini settings above and add the PostgreSQL connection string. The app creates its schema on startup.
4. Deploy and confirm **PostgreSQL** appears in the sidebar. The base app URL opens a fresh workspace. The URL containing the workspace token reopens its saved history. [Streamlit deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require"
```

## Verification

Run the offline suite from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use controlled extraction responses to check decisions, cumulative tolerance boundaries, duplicate submissions, workspace isolation, PO amendments, and failure recovery. Set `TEST_DATABASE_URL` to a disposable PostgreSQL database to exercise that backend.

With a configured Gemini key, run an end-to-end check against the bundled PDFs:

```powershell
.\.venv\Scripts\python.exe check_live.py --all
```

The live check uses a temporary database and up to ten Gemini requests. It compares key fields and decisions with expected values and reports elapsed time per document.

## File map

| Files | Purpose |
| --- | --- |
| `app.py` | Streamlit interface for processing, source inspection, manual review, PO amendments, and history |
| `reader.py`, `model.py` | PDF validation, Gemini request, and extraction schema |
| `policy.py` | Vendor, duplicate, tax, scope, and cumulative-spend rules |
| `store.py`, `flow.py` | Transactional persistence, workspace isolation, and processing stages |
| `data/`, `samples/` | Procurement reference data and synthetic invoice PDFs |
| `tests/`, `check_live.py` | Offline regression tests and live API verification |
| `tools/make_samples.py` | Optional PDF fixture generator using ReportLab |
