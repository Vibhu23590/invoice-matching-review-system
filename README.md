# Invoice Matching & Review System

A Streamlit accounts-payable workbench for Zamp's PS-1 case study. Upload a vendor PDF and trace the route from source evidence to an AP decision. The sample picker sends the same PDF bytes through the same Gemini endpoint and decision engine as an upload. Every new extraction uses the configured API key.

## Run locally on Windows

1. Extract the ZIP. Open the **invoice-desk** folder containing `app.py` in File Explorer. Type `powershell` in the address bar and press Enter. Use Python 3.12.
2. Create an environment and install dependencies.

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
   notepad .streamlit\secrets.toml
   ```

3. Replace the placeholder between the quotation marks on the `GEMINI_API_KEY` line with your AI Studio key. Save the file. Leave `DATABASE_URL` commented for the local demo. The app creates a SQLite database in `.local`. Secrets must be plain TOML at the top level.

   ```toml
   GEMINI_API_KEY = "your-actual-key"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ```

4. Check the full digital and scanned path with your real key. This consumes two API requests if both calls complete. It uses a temporary database, so the interactive demo starts fresh.

   ```powershell
   .\.venv\Scripts\python.exe check_live.py
   .\.venv\Scripts\python.exe -m streamlit run app.py
   ```

5. Open the local URL printed in the terminal. Select **A1**, click **Process invoice**, then select **E1** and click again. Expand the source panel and open the original approval. **Run history** contains the saved outcomes. Stop the server with Ctrl+C.

Use your AI Studio project's active free-tier quota for a PDF-capable model that supports structured output and the Interactions API. The model ID is configurable in secrets. For this public demo use synthetic documents. Google's free tier may use submitted content to improve its products. An invalid key, unavailable model, invalid response, exhausted quota, or network failure appears as **Processing failed** with a retry action. No amount is booked. A blank key disables the process button.

## Data and demo order

The procurement CSVs contain five approved vendors and six open POs. The five A-series invoices can each be the first live input in a fresh workspace. Each E-series file is a real test document and is downloadable inside the app.

| PDF | Invoice | Key evidence | Expected result |
| --- | --- | --- | --- |
| A1 Northstar milestone | NS-1042 | INR 60,000 against PO-2401 for INR 100,000 | Approved, remaining INR 40,000 |
| A2 Cedar maintenance | CF-852 | Delhi service, explicit PO-2402, INR 24,000 | Approved, remaining INR 24,000 |
| A3 Atlas calibration | AT-309 | INR 20,000 net + INR 3,600 tax | Approved, remaining INR 51,400 |
| A4 Paperlane stationery | PS-118 | Two allowed SKUs plus separate tax, INR 11,800 | Approved, remaining INR 18,200 |
| A5 Harbor design | HS-712 | Two-page invoice, bundled design kit, tax-inclusive INR 42,000 | Approved, remaining INR 23,000 |
| E1 Northstar scan | NS-1042 | Grayscale image-only copy of A1 with different PDF bytes | After A1, blocked as duplicate, remaining INR 40,000 |
| E2 Northstar installment | NS-1043 | New INR 45,000 invoice on PO-2401 | After A1, needs review, projected overage INR 5,000, allowed INR 500 |
| E3 Cedar missing reference | CF-864 | Same service for two open orders, missing PO and service site | Needs review. Ask which site and PO. Both PO numbers appear |
| E4 Atlas tax discrepancy | AT-326 | INR 20,000 + INR 3,600 tax with INR 24,600 printed payable | Needs review. Request a corrected tax breakdown or total. The discrepancy is INR 1,000 |
| E5 Northstar revision | NS-1042 | Same invoice number as A1, replacement total INR 58,000 | After A1, needs review. Compare with the linked original. No new booking |

Use **E1–E4** as the four formal edge cases requested by the guide. Use **E5** as an additional robustness test or an alternative to E4 in conversation. E1, E2 and E5 depend on A1 being approved first. In isolation E1 represents a legitimate scanned invoice, and E2 represents an installment the order can still cover. A repeated click that starts a new run produces a new audit record while the original approval remains the only booking.

## How a decision is made

1. Validate size, page count, PDF readability and encryption status. Create a unique run ID.
2. Send the original PDF to Gemini with a schema and extraction instructions. A small digital invoice and an image-only scan use the same VLM call. Missing values stay null. The fixed contract includes source snippets and 1-based page references.
3. Resolve supplier and billed-to company. Check invoice type, date, currency, positive gross total, and critical field references. The source pane lets AP compare extracted fields with the rendered original. Quotes are model-transcribed. A matching quote and page number support inspection and do not independently prove scan accuracy.
4. Check the fingerprint and earlier approved invoices in this workspace. A verified repeat links back to its approval. Changed details under an approved vendor/number pair trigger review.
5. Match the explicit PO, supplier, currency, open status and billed item codes. If no PO is present, suggest matching orders with their site, service and available balance. Human confirmation is required even with a single suggestion.
6. Compare gross against the original authorization less earlier approvals. Only approving a run changes cumulative spend. The SQLite write transaction or PostgreSQL workspace row lock protects the duplicate check and balance calculation from concurrent uploads.
7. Persist the PDF, extracted fields, checks, timestamps, historical balance snapshot and action. The dashboard reopens the saved decision without a new Gemini call. A technical failure can be retried.

### Company policy assumptions

- Meridian Operations Pvt Ltd is the buyer. The dataset covers one INR invoice per file, up to 6 MB and 12 pages. A PDF upload represents an attachment already received by AP.
- An active supplier and an explicit open PO with matching service or SKU codes are necessary for automatic approval. Missing codes on an otherwise plausible free-text invoice require human review. Site, when present, must match the order.
- POs in this exercise authorize gross spend on listed codes. The engine checks source-supported item codes and cumulative gross value. Quantity received, contractual unit pricing and goods-receipt matching would require additional procurement records.
- For separately stated tax, net plus tax must reconcile to gross within INR 0.01. A clearly labeled all-inclusive charge may omit the breakdown. Complex discounts, withholding, freight and unreadable documents require AP review.
- Lifetime PO tolerance is the lower of 1% of the original PO or INR 500. On PO-2401 an installment of INR 40,500 after A1 is within tolerance. INR 40,500.01 requires review. A negative remaining balance shows the approved overage explicitly.
- Only approvals count against an order. The handoff ends at approval for the next AP step. A reviewer can approve or reject exceptions in the app. The app does not issue payments.
- Each workspace is isolated using an unguessable token in its URL. Anyone holding that workspace URL can open its history and documents. Use synthetic inputs for a shared demo. **Start fresh workspace** creates a new ledger and preserves previous workspaces.

## Resolve an invoice manually

Open a **Needs review** result after processing or from **Run history**. Enter a review note and click **Approve** or **Reject**. For approval, confirm the open purchase order that should be charged. The app verifies the vendor, invoice identity, INR amount, duplicate history and current PO balance before booking the approval. A rejection records the reason without booking spend. The saved result includes the manual decision and original automated assessment.

To try both actions, approve **E3** after confirming the correct site and choosing its PO, then reject **E4** and record the tax discrepancy in the review note.

## Amend a purchase order

In **Purchase orders**, select an open PO under **Amend purchase order**. Enter the new authorized total in INR and a reason, then click **Save amendment**. The workspace stores the increase and its history. Prior invoice decisions retain the amounts they were based on. Future matches and manual approvals use the current limit.

To resolve **E2**, process A1 and E2 first. Once procurement confirms the increase, amend **PO-2401** from INR 100,000 to **INR 105,000**. Return to **Run history → Needs review**, open the existing E2 result, and approve it with a note referencing the amendment. The remaining PO balance will be INR 0. A fresh demo workspace starts with the original procurement data.

## GitHub and Streamlit Community Cloud

1. Create an empty GitHub repository, for example `invoice-desk`. In the folder containing `app.py`, run the following after replacing the remote URL. Git must be installed and authenticated.

   ```powershell
   git init
   git add .
   git status --short
   git check-ignore .streamlit/secrets.toml
   git commit -m "Build invoice processing demo"
   git branch -M main
   git remote add origin https://github.com/YOUR-USERNAME/invoice-desk.git
   git push -u origin main
   ```

   The ignore check should print the local secrets path. Only the example secrets file and config belong in the commit. If you upload through the GitHub website, select the project files explicitly and omit local secrets, .venv and .local.

2. For durable hosted history, create a PostgreSQL database, e.g. a Neon project. Copy its PostgreSQL connection string including the password and TLS options. The database user needs permission to create tables and indexes. The app creates its schema on startup.

3. In [Streamlit Community Cloud](https://share.streamlit.io), create an app from the GitHub repository, branch `main`, and entry point `app.py`. Under **Advanced settings**, select Python 3.12 and put the following in **Secrets**. Replace the example values privately. Cloud secrets are configured separately from your local file.

   ```toml
   GEMINI_API_KEY = "your-actual-key"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require"
   ```

4. Deploy. Confirm **PostgreSQL** appears in the sidebar. Local SQLite also runs on a host, but local disk can reset on redeployment. Open the app's **base URL** in a private browser window and run A1 then E1. Bookmark the workspace URL and reopen it to confirm the results persist. For submission, share the base URL without the workspace query so the reviewer starts fresh. Set viewer access so the coordinator can open the app.

## Verification

From the extracted directory on Windows:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe check_live.py --all
```

The offline suite injects known extraction responses into the same business workflow. It exercises all ten documents, isolation, concurrent duplicate uploads, technical failure and retry, image-only scan, tax mismatch, inclusive/exclusive tolerance boundary and missing evidence. To test an actual PostgreSQL instance, set `TEST_DATABASE_URL` to a disposable database before running the tests. The full live rehearsal uses up to ten Gemini requests, compares key fields and decisions with expected values, prints elapsed times, and never reads the test fields into the live extractor.

## Five-minute video and live interview

| Time | Action and narration |
| --- | --- |
| 0:00–0:25 | Open a fresh workspace. Explain that an AP analyst needs to verify who billed, what was ordered and how much is still authorized. |
| 0:25–1:35 | Process A1. Point to the original PDF, extracted amount, PO and change from INR 100,000 to INR 40,000. |
| 1:35–2:55 | Process E2. Explain that INR 45,000 appears below the original PO but would push cumulative approvals to INR 105,000. Point to the next action. |
| 2:55–4:00 | If rehearsed timing allows, process E1. Show the image-only document, original approval link and unchanged INR 40,000 balance. |
| 4:00–4:45 | Open history, filter by Needs review, and reopen the installment. Explain that Gemini reads the document and explicit company policy determines the outcome. |
| 4:45–4:55 | State one limitation: receiving records would let the workflow verify actual delivery before approval. |

Record your own screen with the live app and narration. No slides. Submit the runnable app URL and the recording URL. For the follow-up interview keep E3 and E4 ready, and E5 if asked about revisions. The Day 1 choice email subject is **ASA Case Study — Vibhu Shriwal — PS-1**. Follow the coordinator's deadline.

## File map

| File | Purpose |
| --- | --- |
| app.py | Live processing, source preview, procurement data, history and JSON export |
| reader.py / model.py | PDF validation, Gemini REST integration and invoice schema |
| policy.py | Vendor, duplicate, evidence, tax, scope and cumulative-spend rules |
| store.py / flow.py | Atomic decisions, persistence and stage reporting |
| data/ / samples/ | Editable procurement CSVs and the ten ready-to-run PDFs |
| tests/ / check_live.py | Offline regression suite and real-API rehearsal |
| tools/make_samples.py | Optional fixture generator. Regeneration needs ReportLab. Running the app uses the included files. |

Provider documentation: [Gemini document processing](https://ai.google.dev/gemini-api/docs/document-processing), [structured output](https://ai.google.dev/gemini-api/docs/structured-output), [model](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [Streamlit secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management).
