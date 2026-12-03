import copy
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch, Mock
from uuid import uuid4
import pymupdf
from flow import process
from model import Invoice
from store import Store
from reader import extract, ReadError, DEFAULT_MODEL

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = json.loads((ROOT / "tests/expected_fields.json").read_text())


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(
            os.getenv("TEST_DATABASE_URL", ""), Path(self.temp.name) / "test.sqlite3"
        )
        self.space = uuid4().hex

    def submit(self, prefix, fields=None, raw=None, space=None, extractor=None):
        name = next(n for n in EXPECTED if n.startswith(prefix))
        data = (ROOT / "samples" / (name + ".pdf")).read_bytes() if raw is None else raw
        invoice = Invoice.model_validate(EXPECTED[name] if fields is None else fields)
        sid = space or self.space
        rid = process(
            self.store,
            sid,
            name + ".pdf",
            data,
            "test",
            DEFAULT_MODEL,
            extractor=extractor or (lambda *_: invoice),
        )
        return json.loads(self.store.detail(sid, rid)["outcome"])

    def test_five_happy_paths(self):
        for i in range(1, 6):
            self.assertEqual(self.submit(f"A{i}")["decision"], "Approved")

    def test_four_edge_cases_and_revision(self):
        self.assertEqual(self.submit("A1")["balance"]["After"], 4000000)
        duplicate = self.submit("E1")
        self.assertEqual(duplicate["decision"], "Blocked as duplicate")
        self.assertTrue(duplicate["related"])
        self.assertEqual(duplicate["balance"]["After"], 4000000)
        self.assertIn("5,000.00", self.submit("E2")["reason"])
        self.assertEqual(len(self.submit("E3")["candidates"]), 2)
        self.assertIn("tax", self.submit("E4")["reason"])
        revision = self.submit("E5")
        self.assertTrue(revision["related"])
        self.assertEqual(revision["decision"], "Needs review")
        self.assertEqual(revision["balance"]["After"], 4000000)

    def test_scan_really_is_image_only(self):
        with pymupdf.open(ROOT / "samples/E1_Northstar_scan.pdf") as doc:
            self.assertFalse(doc[0].get_text().strip())
            self.assertTrue(doc[0].get_images())

    def test_tolerance_boundary(self):
        for amount, decision in [
            ("40500.00", "Approved"),
            ("40500.01", "Needs review"),
        ]:
            space = uuid4().hex
            self.submit("A1", space=space)
            f = copy.deepcopy(EXPECTED["E2_Northstar_installment"])
            f["total"] = amount
            next(e for e in f["evidence"] if e["field"] == "total")["quote"] = (
                "INR " + amount
            )
            self.assertEqual(self.submit("E2", f, space=space)["decision"], decision)

    def test_unreadable_field_and_wrong_scope(self):
        for field, value in [
            ("buyer", "Other buyer"),
            ("date", None),
            ("po", "PO-2404"),
            ("currency", "USD"),
        ]:
            f = dict(EXPECTED["A1_Northstar_milestone"], **{field: value})
            self.assertEqual(self.submit("A1", f)["decision"], "Needs review")

    def test_missing_and_out_of_range_evidence(self):
        f = copy.deepcopy(EXPECTED["A1_Northstar_milestone"])
        f["evidence"][0]["page"] = 8
        self.assertIn("evidence", self.submit("A1", f)["reason"])

    def test_new_workspace_starts_clean(self):
        self.submit("A1")
        self.assertEqual(self.submit("A1", space=uuid4().hex)["decision"], "Approved")

    def test_current_balance_does_not_rewrite_history(self):
        self.submit("A1")
        self.submit("E2")
        self.assertEqual(
            json.loads(self.store.history(self.space)[-1]["outcome"])["balance"][
                "Previously approved"
            ],
            0,
        )

    def test_concurrent_uploads(self):
        with ThreadPoolExecutor(2) as pool:
            decisions = list(
                pool.map(lambda _: self.submit("A1")["decision"], range(2))
            )
        self.assertCountEqual(decisions, ["Approved", "Blocked as duplicate"])

    def test_failure_can_retry(self):
        def outage(*_):
            raise ReadError("Temporary service failure")

        self.assertEqual(
            self.submit("A1", extractor=outage)["decision"], "Processing failed"
        )
        self.assertEqual(self.submit("A1")["decision"], "Approved")

    def test_invalid_document(self):
        self.assertEqual(
            self.submit("A1", raw=b"broken")["decision"], "Processing failed"
        )

    def test_po_amendment_updates_existing_review_and_keeps_history(self):
        self.submit("A1")
        self.assertEqual(self.submit("E2")["decision"], "Needs review")
        review, initial_approval = self.store.history(self.space)
        with self.assertRaisesRegex(ValueError, "current PO balance"):
            self.store.review(
                self.space, review["run_id"], "Approved", "Pending amendment", "PO-2401"
            )

        self.store.amend_order(
            self.space, "PO-2401", "105000.00", "Procurement approved the increase."
        )
        amendment = self.store.amendment_history(self.space)[0]
        self.assertEqual(amendment["previous_limit"], 10000000)
        self.assertEqual(amendment["new_limit"], 10500000)

        result = self.store.review(
            self.space, review["run_id"], "Approved", "Amendment confirmed", "PO-2401"
        )
        self.assertEqual(result["balance"]["Before"], 4500000)
        self.assertEqual(result["balance"]["After"], 0)
        self.assertEqual(result["review"]["original"]["balance"]["Before"], 4000000)
        first = self.store.detail(self.space, initial_approval["run_id"])
        self.assertEqual(json.loads(first["outcome"])["balance"]["PO limit"], 10000000)

        duplicate = self.submit("E1")
        self.assertEqual(duplicate["decision"], "Blocked as duplicate")
        self.assertEqual(duplicate["balance"]["After"], 0)

    def test_po_amendments_are_isolated_and_validate_amounts(self):
        with self.assertRaisesRegex(ValueError, "reason"):
            self.store.amend_order(self.space, "PO-2401", "105000", " ")
        with self.assertRaisesRegex(ValueError, "two decimal places"):
            self.store.amend_order(self.space, "PO-2401", "105000.001", "Approved")
        self.store.amend_order(self.space, "PO-2401", "105000.25", "Approved")
        with self.assertRaisesRegex(ValueError, "exceed"):
            self.store.amend_order(self.space, "PO-2401", "104000", "Approved")
        self.assertEqual(len(self.store.amendment_history(self.space)), 1)
        other_space = uuid4().hex
        self.assertEqual(self.store.amendment_history(other_space), [])
        self.submit("A1", space=other_space)
        self.assertEqual(
            self.submit("E2", space=other_space)["decision"], "Needs review"
        )

        # The automated decision path uses the same amended amount as manual review.
        self.submit("A1")
        result = self.submit("E2")
        self.assertEqual(result["decision"], "Approved")
        self.assertEqual(result["balance"]["After"], 25)

    def test_live_checks_and_saved_audit_match_the_held_invoice(self):
        self.submit("A1")
        name = "E2_Northstar_installment"
        pdf = (ROOT / "samples" / (name + ".pdf")).read_bytes()
        events = []
        rid = process(
            self.store,
            self.space,
            name,
            pdf,
            "test",
            DEFAULT_MODEL,
            extractor=lambda *_: Invoice.model_validate(EXPECTED[name]),
            on_event=events.append,
        )
        row = self.store.detail(self.space, rid)
        outcome = json.loads(row["outcome"])
        audit = json.loads(row["audit"])
        self.assertEqual(audit["events"], events[:-1])
        self.assertEqual(events[-1]["Status"], "Saved")
        self.assertTrue(events[-1]["Detail"].startswith("Needs review"))
        checks = [e for e in events if e["Status"] in ("Pass", "Review", "Duplicate")]
        self.assertEqual(
            [e["Stage"] for e in checks], [c["Check"] for c in outcome["checks"]]
        )
        self.assertIn("₹40,000.00 available", checks[-1]["Detail"])
        self.assertIn("₹5,000.00", checks[-1]["Detail"])

    def test_invalid_pdf_trace_stops_before_extraction_and_checks(self):
        events = []
        rid = process(
            self.store,
            self.space,
            "invalid.pdf",
            b"invalid",
            "test",
            DEFAULT_MODEL,
            on_event=events.append,
        )
        self.assertEqual(
            self.store.detail(self.space, rid)["status"], "Processing failed"
        )
        self.assertIn("Failed", [e["Status"] for e in events])
        self.assertEqual({e["Phase"] for e in events}, {"Intake", "Record"})

    def test_provider_contract(self):
        answer = Mock(status_code=200)
        answer.json.return_value = {
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(EXPECTED["A1_Northstar_milestone"]),
                        }
                    ],
                }
            ],
        }
        with patch("reader.requests.post", return_value=answer) as send:
            self.assertEqual(extract(b"pdf", "test").number, "NS-1042")
            payload = send.call_args.kwargs["json"]
            self.assertEqual(payload["input"][0]["mime_type"], "application/pdf")
            self.assertEqual(payload["response_format"]["type"], "text")
        for response in (
            Mock(status_code=429),
            Mock(status_code=200, json=lambda: {"steps": []}),
        ):
            with (
                patch("reader.requests.post", return_value=response),
                self.assertRaises(ReadError),
            ):
                extract(b"pdf", "test")
